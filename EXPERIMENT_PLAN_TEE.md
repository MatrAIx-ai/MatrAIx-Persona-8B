# Experiment Plan — bringing up a real TEE for confidential eval

Goal: replace the mocked TEE/attestation in this PoC with a **real hardware TEE**,
and prove end-to-end that MatrAIx can run an evaluation whose client content is
invisible to MatrAIx, while emitting a hardware-signed proof (with simulation
counts). This plan is written so you can judge difficulty, cost, and time before
committing.

It maps directly onto the two stages in [ROADMAP.md](ROADMAP.md):

- **Stage 1** — confidential **CPU** VM (SEV-SNP / TDX); eval LLM = OpenAI, key
  sealed into the enclave, enclave calls OpenAI directly.
- **Stage 2** — confidential **GPU** VM (NCC H100 v5 = SEV-SNP + H100 CC); eval
  LLM = a model (e.g. MatrAIx-Persona-8B) deployed *inside* the enclave.

The two stages share the same enclave code and attestation flow; only "where the
eval LLM runs" differs. Do Stage 1 first — it validates the whole story on cheap
hardware. Stage 2 only swaps the LLM backend and adds GPU attestation.

---

## 0. Success criteria (what "it works" means)

A run is a success when **all** hold:

1. The eval runs inside a hardware TEE (confidential VM), verified by a fresh
   attestation — not a software mock.
2. MatrAIx (the host operator) provably cannot read: the OpenAI key, the product
   endpoint/key, the prompts/responses, or the scores. MatrAIx holds only
   `{H_E, C_P, C_R, nonce}` + counts.
3. The client can decrypt the sealed result; MatrAIx cannot.
4. The attestation MatrAIx verifies carries a fresh `nonce`, matches the agreed
   `H_E`, and includes signed counters `n_simulations` / `n_llm_calls`.
5. Adversarial checks fail closed: stale nonce rejected, wrong product (`C_P`
   mismatch) rejected, tampered result → broken signature → rejected, rogue
   vendor root → cert-chain fail → rejected.

---

## 1. Hardware / accounts to provision

| Stage | SKU | TEE tech | Attestation | Region (Aug 2026) | Rough cost |
|---|---|---|---|---|---|
| **1** | Azure **DCa/ECa v5** (or any SEV-SNP / Intel TDX CVM) | AMD SEV-SNP / Intel TDX | Microsoft Azure Attestation (MAA) | broadly available | ~a few ¢–$/hr; cheap |
| **2** | Azure **NCC H100 v5** (`NCC40ads H100 v5`) | SEV-SNP CPU + **H100 Confidential Computing** GPU | NVIDIA **NRAS** (GPU) composed with **MAA** (CVM) into one JWT | **East US2**, **West Europe** | GPU-priced; expensive, quota-gated |

Accounts / access needed:
- Azure subscription with **confidential computing** quota (Stage 2 GPU quota is
  request-gated — apply early, it's the long pole).
- OpenAI API key (Stage 1) — this is the key you'll seal into the enclave.
- Onboarding tooling: **`Azure/az-cgpu-onboarding`** (GitHub) for the H100 CC VM
  bring-up (driver, CC-On mode, attestation client).

> You do **not** buy hardware. Everything is a rented VM. Stage 1 needs no GPU.

---

## 2. Stage 1 — confidential CPU VM + OpenAI (do this first)

### 2.1 Bring up the enclave
- [ ] Create a SEV-SNP / TDX confidential VM (DCa/ECa v5).
- [ ] Confirm it boots in confidential mode (kernel reports SEV-SNP/TDX active).
- [ ] Install the MAA attestation client; obtain a **CVM attestation token (JWT)**
      inside the VM and verify it against MAA's signing keys from *outside*.
      This is the "prove it's a real TEE before releasing secrets" gate.

### 2.2 Seal secrets into the enclave (never to MatrAIx)
- [ ] Implement **secure key release**: the OpenAI key + product endpoint/key are
      released *only* to a VM that presents a valid attestation for the expected
      measurement (`H_E`). Use MAA-gated key release (e.g. via a KMS/HSM that
      checks the attestation JWT), or an attested TLS channel from the client.
- [ ] Verify from the host side that the sealed blob is opaque — MatrAIx sees
      ciphertext only.

### 2.3 Run the eval inside the enclave
- [ ] Port the eval loop (`privacy_eval/harness.py` shape) into the enclave: drive
      the simulated user ↔ the client product API, call **OpenAI directly** for
      simulated-user/judge using the sealed key. **No MatrAIx-side gateway** — the
      enclave calls `api.openai.com` itself.
- [ ] Bind to the committed endpoint: verify the product identity opens `C_P` and
      every product response is signed (as the PoC already does).
- [ ] Maintain counters: increment `n_simulations` / `n_llm_calls` /
      `n_product_calls` **only after** the per-simulation `Phi` check passes.

### 2.4 Attest + seal result
- [ ] Build the `Quote{H_E, C_P, C_R, nonce, phi_ok, n_simulations, n_llm_calls,
      n_product_calls}` and bind it into the CVM attestation (the quote hash goes
      into attested user-data / report-data so the hardware signs over it).
- [ ] Seal the result to the **client's** public key (X25519 sealed box) — MatrAIx
      never receives plaintext.

### 2.5 Verify (as MatrAIx)
- [ ] Verify the CVM attestation JWT against MAA; check the bound quote hash,
      fresh `nonce`, and that `H_E` matches the agreed benchmark.
- [ ] Read out the signed counters. Reconcile `n_llm_calls` against the OpenAI
      bill (this is also your key-abuse guard, since you supplied the key).
- [ ] Run the adversarial suite (§0.5) against the real attestation.

**Stage 1 done →** you have the full story on cheap hardware: content invisible to
MatrAIx + hardware-verifiable + counted + result sealed to client. Take it to a
client/partner to validate acceptance *before* spending on GPUs.

---

## 3. Stage 2 — confidential GPU VM + in-enclave model

Everything from Stage 1 stays; only the eval-LLM backend and the attestation
composition change.

### 3.1 Bring up the confidential GPU
- [ ] Request NCC H100 v5 quota (long lead time). Deploy in East US2 / West Europe.
- [ ] Use `az-cgpu-onboarding` to install the CC driver and enable **CC-On** mode.
- [ ] Establish the SPDM session between the CVM and the H100 (mutual auth), then
      obtain the **NRAS-signed GPU attestation** and confirm MAA composes it with
      the CVM attestation into a single JWT.

### 3.2 Deploy the eval model inside the enclave
- [ ] Serve the eval model (e.g. **MatrAIx-Persona-8B**, already vendored at
      `MatrAIx-Persona-8B/`) from *inside* the CC boundary.
- [ ] Swap the eval-LLM backend from `openai_direct` → `enclave_local`. No protocol
      change; the same `Phi`/counters/attestation/sealing path is reused.

### 3.3 Verify (as MatrAIx)
- [ ] Verify the **composed** JWT (GPU NRAS + CVM MAA). Now the guarantee is
      strongest: not even OpenAI sees content; only the TEE hardware is trusted.

**Stage 2 done →** target form: you control the eval model's quality *and* nobody
outside the enclave sees the content.

---

## 4. Difficulty & risk (honest assessment)

| Piece | Difficulty | Notes |
|---|---|---|
| Enclave code / protocol (quote, counters, sealing) | 🟢 low | The PoC already has the shape; it's a port, not a redesign. |
| Stage 1 CVM bring-up + MAA attestation | 🟡 medium | Documented, SDKs exist; fiddly config, no unknowns. |
| Attestation-gated key release (secure key release) | 🟡 medium | The subtle part — get the "no plaintext to host" property exactly right. |
| Stage 2 H100 CC bring-up (CC-On, driver, SPDM, NRAS) | 🔴 high | Environment + **quota** are the real cost; most of the wall-clock is here. |
| ZK proof over attestation | ⚪ optional | Not needed for either stage; add later only if the proof must go to a third party / on-chain. |

**Bottom line:** the *code* is not hard — it's a port of the existing PoC. The
hard parts are (a) getting attestation-gated key release exactly right so the host
truly can't see secrets, and (b) the operational drag of standing up the
confidential **GPU** in Stage 2 (quota, CC-On, driver). None of it is research —
it's engineering with known recipes.

The genuinely hard, publishable problems are unchanged by any of this and live in
[ROADMAP.md](ROADMAP.md) §"Open research": non-gameable `Phi`, sandbagging,
endpoint-metadata leakage.

---

## 5. Suggested order (minimize spend & risk)

1. Port the PoC enclave code + counters locally (mock attestation) — no hardware.
2. **Request NCC H100 v5 quota now** (Stage 2's long pole) so it's ready later.
3. Stand up Stage 1 (cheap CVM) → real MAA attestation → seal OpenAI key → run →
   verify → adversarial suite. **This validates the whole story cheaply.**
4. Only after Stage 1 convinces a client: stand up Stage 2 (H100 CC), swap in the
   in-enclave model, verify the composed NRAS+MAA attestation.
5. (Optional, later) add the ZK compression layer if proofs must be portable.

---

## Sources

- [General Availability: Azure confidential VMs with NVIDIA H100 Tensor Core GPUs (Microsoft)](https://techcommunity.microsoft.com/blog/azureconfidentialcomputingblog/general-availability-azure-confidential-vms-with-nvidia-h100-tensor-core-gpus/4242644)
- [Now in GA: NVIDIA H100 GPUs in Azure Confidential VMs (NVIDIA)](https://blogs.nvidia.com/blog/azure-confidential-vm-h100-general-availability)
- [Azure/az-cgpu-onboarding (GitHub)](https://github.com/Azure/az-cgpu-onboarding)
- [Azure Confidential Computing: Confidential GPUs and AI (Thomas Van Laere)](https://thomasvanlaere.com/posts/2025/03/azure-confidential-computing-confidential-gpus-and-ai/)
