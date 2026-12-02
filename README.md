# privacy4Matraix

A runnable PoC of **confidential + verifiable third-party evaluation** for MatrAIx.

Goal: MatrAIx evaluates a client's product by driving an AI-simulated user against
it (via API), but

1. MatrAIx does **not** learn what the product is,
2. MatrAIx does **not** learn the evaluation result,
3. MatrAIx **does** get a verifiable proof that the eval task was completed faithfully.

See [ROADMAP.md](ROADMAP.md) for the two-stage plan that turns this PoC into a
real pipeline (Stage 1: your key + TEE→OpenAI on a confidential CPU VM; Stage 2:
model deployed inside a confidential GPU), and
[EXPERIMENT_PLAN_TEE.md](EXPERIMENT_PLAN_TEE.md) for the concrete bring-up plan
(hardware, attestation, step-by-step, difficulty/cost) for a real TEE.

The scheme is **TEE + ZK**: the heavy LLM eval runs inside a confidential server
(TEE) that MatrAIx cannot see into; the TEE emits an attestation; a small ZK
proof turns that attestation into a portable, machine-hiding proof of completion.
Pure zkML (proving the whole LLM eval in a circuit) is left out on purpose: it is
~10^8-10^10x too expensive today. Here the circuit only verifies a signature.

## Run

```bash
cd privacy4Matraix
python3 demo.py           # end-to-end + adversarial + confidentiality checks
python3 -m pytest -q      # 8 tests
```

Only dependency: `pynacl` (real Ed25519 + X25519 sealed boxes + SHA-256).

## The parties (`privacy_eval/parties.py`)

| Party | Role | Sees |
|---|---|---|
| `ManufacturerCA` | TEE hardware vendor root (Intel/NVIDIA) | anchors trust |
| `Client` | owns the product; commits its API identity `C_P`; reads sealed result | product + its own scores |
| `Enclave` | confidential server = **prover**; runs `E`, attests, seals result | everything, but is opaque to its host |
| `Verifier` (MatrAIx) | publishes `E`, issues `nonce`, verifies | only `{H_E, C_P, C_R, nonce}` |

## Protocol (matches the design doc)

```
setup     Client commits product identity -> C_P (registered with MatrAIx before the run)
          MatrAIx publishes benchmark E   -> H_E = hash(E), issues fresh nonce
provision Client seals {product endpoint + key} into the Enclave (never to MatrAIx)
run       Enclave checks measured H_E == expected; drives simulated user <-> product;
          judge scores; checks completion predicate Phi; commits result -> C_R;
          seals result to the CLIENT's key
attest    Enclave signs Quote{H_E, C_P, C_R, nonce, phi_ok}; wraps it as a proof
verify    MatrAIx checks H_E, C_P, nonce, and the (mock) ZK proof -> ACCEPT/REJECT
read      Client (only) decrypts the scores
```

Endpoint binding: the product signs every response with its identity key; the
enclave checks that key opens `C_P`. Swapping in a fake/easy product breaks the
commitment. This is the "talked only to the committed real product" guarantee
(zkTLS-style).

## What is real vs mocked

| Piece | Status |
|---|---|
| Commitments `C_P`, `C_R` (SHA-256, hiding+binding) | **real** |
| Signatures / vendor cert chain (Ed25519) | **real** |
| Result encryption to the client (X25519 sealed box) | **real** |
| Nonce / replay protection, endpoint binding | **real** |
| Verifier learns only `{H_E,C_P,C_R,nonce}` | **real** (structural) |
| TEE attestation | **mock**: an Ed25519 signature stands in for a hardware DCAP/NRAS quote |
| ZK proof over the attestation | **mock**: `zk.verify` re-runs the real signature checks instead of verifying a SNARK |

The exact relation a real SNARK would prove is written out at the top of
`privacy_eval/zk.py`. The one property the mock does **not** provide that a real
SNARK would: hiding *which* enclave signed (unlinkability). Product/result
confidentiality holds either way, because the quote carries only commitments.

## Adversarial checks (all caught by the PoC)

- replay an old proof under a new nonce -> rejected
- swap in a different product than `C_P` -> rejected at run time
- tamper with the result commitment -> attestation signature breaks -> rejected
- enclave certified by a rogue vendor root -> cert chain fails -> rejected
- secrets (product identity, behavior text, scores, sealed blob) absent from the bundle

## Known limits / where the research is

This PoC proves the **plumbing** works. The open problems (engineering + research):

1. **Non-gameable completion predicate.** `Phi` here is structural ("all scenarios
   ran, scores in range"). Defining a `Phi` an enclave cannot satisfy with a
   degenerate run is open. See `harness.completion_predicate`.
2. **Adversarial remote product.** The attestation proves MatrAIx ran faithfully
   against the committed endpoint; it cannot prove the product did not *sandbag*
   (behave well only when it detects evaluation). This is inherent to black-box
   API eval and is the sharpest research question.
3. **Endpoint metadata.** A real "enclave calls out" setup leaks the destination
   to the host; production needs an oblivious proxy so MatrAIx sees only "traffic
   to a relay".
4. **Real primitives to swap in.** TEE: NVIDIA H100 CC + AMD SEV-SNP / Intel TDX
   confidential VM. Attestation: NRAS + CVM quote. ZK: Groth16/Halo2 circuit that
   verifies the attestation signature + Merkle set membership (zkTLS/zk-email
   style). Optional: TLSNotary/zkTLS to bind the product transcript.

## Layout

```
privacy_eval/
  crypto.py     real primitives (commit, sign, sealed box)
  protocol.py   wire formats (PublicInputs, Quote, Cert, ProofBundle, RunOutput)
  harness.py    the eval E: product, simulated user, judge, completion predicate
  parties.py    ManufacturerCA, Client, Enclave, Verifier
  zk.py         MOCK ZK-attestation layer (relation written out at top)
demo.py         end-to-end walk-through
tests/          pytest suite
```
