# Roadmap — confidential + verifiable evaluation

The PoC (`demo.py`) proves the plumbing with mocked TEE/ZK. This roadmap turns it
into a real, deployable pipeline in **two stages**. The two stages share ~90% of
the same geodesic — TEE enclave, eval orchestration, completion predicate `Phi`,
counters, attestation, sealed result — and differ **only in where the eval LLM
runs**. Do Stage 1 first (cheap, validates the story); do Stage 2 second (heavy,
delivers the target form).

```
Shared foundation (built once, used by both stages):
  ├─ TEE-sealed environment      client content is invisible to MatrAIx
  ├─ eval orchestration          drive simulated user <-> product, judge scores
  ├─ Phi + counters              n_simulations / n_llm_calls / n_product_calls
  ├─ attestation                 the signed Quote{H_E, C_P, C_R, nonce, phi_ok, counts}
  └─ sealed result               result decryptable only by the client

         ↓ the ONLY fork is this one step ↓
  Stage 1  eval LLM = OpenAI (key sealed into the TEE, TEE calls out directly)   -> confidential CPU VM
  Stage 2  eval LLM = a model deployed *inside* the enclave                       -> confidential GPU
```

---

## Why TEE, and why ZK is only an optional add-on

The eval LLM is called via an external API (OpenAI); we do **not** prove the LLM
forward pass in a circuit. Pure zkML is ~10^8–10^10x too expensive today, and a
ZK circuit cannot hold an API key, make live network calls, or hide content it
processes. So:

- **TEE is the trunk.** It provides the confidential runtime (client key/content
  invisible to MatrAIx), orchestrates the eval, and emits a hardware attestation.
- **ZK is an optional tail.** It only compresses the TEE attestation into a
  smaller, portable, machine-hiding proof — useful *later* if the proof must be
  handed to a third party or put on-chain. **Not needed for either stage below.**
  For now MatrAIx (the verifier) checks the TEE signature directly.

---

## Stage 1 — your key + TEE calls OpenAI directly  ⭐ do this first

**Goal:** run the full story end-to-end on the cheapest confidential hardware and
take it to clients/partners to validate that they accept the scheme.

**Trust boundary**

```
client product  <-->  [ TEE: eval code holding the OpenAI key you sealed in ]  --direct-->  OpenAI
                            ^
                     MatrAIx host cannot see inside; the key is sealed
```

- **Who pays for the key:** you (MatrAIx provides it). Independent of who sees
  content — the key is a billing credential, nothing more.
- **Who sees client content:** **only OpenAI.** MatrAIx does **not**, because the
  TEE calls `api.openai.com` directly — there is **no MatrAIx forwarding gateway**.
  This one rule (`key sealed into TEE` + `TEE calls out directly` + `never proxy`)
  is what preserves the "MatrAIx cannot see content" guarantee while you supply
  the key.
- **What TEE does:** lightweight orchestration only — drive the product API, call
  OpenAI for simulated-user/judge, run `Phi`, count, seal result, attest. It does
  **not** run a large model.
- **Hardware:** a confidential **CPU** VM (AMD SEV-SNP / Intel TDX). No
  confidential GPU. Cheap, easy to stand up.

**Delivers:** client content invisible to MatrAIx + verifiable + counted
(`n_simulations`, `n_llm_calls`) + result sealed to the client.

**Limitation:** OpenAI sees the content, and you do not control the eval model's
version/behavior. Acceptable for clients who only need "MatrAIx can't see it."

**Key-abuse note.** Because you supply the key, guard against a TEE run quietly
burning it on unrelated work. `H_E` (the hash of the agreed eval code) already
constrains the enclave to run *the agreed eval*, and the `n_llm_calls` counter in
the signed Quote lets you reconcile calls against the OpenAI bill — the same
counter that answers "how many simulations ran" also caps the spend.

### Stage 1 work items

- [ ] `harness.py`: replace the mock `SimulatedUser.message` / `_judge` with real
      OpenAI calls (litellm), reading the sealed key from the enclave — **never**
      routing prompts through a MatrAIx-side gateway.
- [ ] Abstract the eval-LLM call behind a swappable `backend` so Stage 2 can slot
      in without touching the protocol (`openai_direct` now, `enclave_local` later).
- [ ] `protocol.py`: add `n_simulations` / `n_llm_calls` / `n_product_calls` to
      the signed `Quote`; increment a count only **after** the per-simulation `Phi`
      check passes (a real round-trip), not on dispatch.
- [ ] `parties.py`: sign the counters into the attestation; `Verifier` reads them
      back after verification.
- [ ] Real attestation: swap the mock Ed25519 quote for a real SEV-SNP / TDX CVM
      quote; verify the cert chain (NRAS-style) in the `Verifier`.
- [ ] `demo.py`: print "MatrAIx verified: N simulations, N eval-LLM calls, content
      never visible."

---

## Stage 2 — deploy the model inside a confidential GPU

**Goal:** the target form — you control the eval model's quality (version,
behavior, fine-tuning) **and** nobody, not even OpenAI, sees the content.

**Trust boundary**

```
client product  <-->  [ TEE: eval code + the eval model, both inside the enclave ]
                            ^
                     no external LLM API; MatrAIx host cannot see inside
```

- **Who sees client content:** **no one** — not MatrAIx, not any external API. The
  model runs inside the enclave.
- **What TEE does:** both orchestrates **and** runs the model (TEE now carries
  real weight).
- **Hardware:** confidential **GPU** (e.g. Azure NCC H100 v5 = H100 CC + SEV-SNP).
  Expensive, scarce quota, harder to stand up — the reason this is Stage 2.
- **Trust assumption:** only the TEE hardware vendor (no external API provider).

**Why it's just a swap after Stage 1:** the foundation is already validated; this
stage only replaces "call OpenAI" with "call the enclave-local model" behind the
same `backend` seam. Everything else — orchestration, `Phi`, counters,
attestation, sealed result — is unchanged.

### Stage 2 work items

- [ ] Implement the `enclave_local` backend: serve the eval model (e.g.
      MatrAIx-Persona-8B) from inside the enclave; point `harness` at it.
- [ ] Stand up a confidential GPU VM; put the eval model inside the CC boundary.
- [ ] Attestation covers the GPU CC quote (NVIDIA NRAS) in addition to the CPU CVM.
- [ ] Product-tier switch: let a client choose Stage-1 (OpenAI, cheap) vs Stage-2
      (enclave model, strongest privacy + your quality control).

---

## Open research (unchanged by the staging — this is where the paper is)

Staging is engineering. The hard, publishable problems remain (see README
"Known limits"):

1. **Non-gameable `Phi` / trustworthy counts.** The signed count proves "the code
   looped N times," but "each of the N was a *real* simulation, not a degenerate
   spin" rests on `H_E` defining a valid simulation tightly. `Phi` and the counter
   are one thing: `Phi` makes each count real; the counter totals them.
2. **Adversarial remote product (sandbagging).** The attestation proves MatrAIx
   evaluated the committed endpoint faithfully; it cannot prove the product did
   not behave well *only* when it detects evaluation. Inherent to black-box API
   eval — the sharpest research question.
3. **Endpoint metadata.** A "TEE calls out" setup leaks the destination to the
   host; production needs an oblivious proxy so MatrAIx sees only "traffic to a
   relay."
