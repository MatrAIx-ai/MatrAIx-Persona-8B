# privacy4Matraix — design & research notes

Running notes from the design discussion. Captures WHY the architecture is what
it is (which alternatives were ruled out and why), what the deliverable is, the
two core research problems with concrete attack plans, and why TEE vs ZK are NOT
interchangeable *for this scenario*. Companion to README.md, ROADMAP.md,
EXPERIMENT_PLAN_TEE.md.

---

## 0. The scenario (fixed)

MatrAIx offers a pipeline that evaluates *other people's products* by driving
AI-simulated users against them. The client's product/data must be **invisible
to MatrAIx**. MatrAIx must be able to prove it faithfully did the work (so the
client cannot deny it was done). MatrAIx is the "honest-but-curious" party that
wants to *prove to clients* "we cannot see your stuff" — that trust pitch is what
makes clients willing to plug their product in.

Eval LLM (simulated user + judge) = external API (OpenAI). MatrAIx does NOT
deploy the model in Stage 1. Two tiers (see ROADMAP): client's key vs your key
sealed into the TEE; later, model deployed inside a confidential GPU.

---

## 1. Why TEE — and why NOT the alternatives

The whole design turns on ONE distinction:

> **TEE = a confidential *runtime* (hides data *while it is being processed*).
> ZK = a *proof of correctness* (proves a computation was done right; does NOT
> provide a hidden runtime). Client-side encryption (MEGA) = *storage* (hides data
> it never processes). FHE = compute on ciphertext (can't run LLMs / can't call
> external APIs).**

"MatrAIx can't see the content **while the eval runs**" is a *runtime* requirement.
Only TEE satisfies it.

- **Pure ZK — no.** ZK is not a runtime; it can't hold a key, make live API calls,
  or hide data during execution. To *prove* "I ran N simulations" someone must
  actually run them and feed the witness into the circuit — but that runner is
  MatrAIx's own machine, which then sees the content. ZK is an after-the-fact
  certificate; it can't un-see what the runtime already exposed. Also: proving the
  LLM forward pass in a circuit (zkML) is ~10^8–10^10x too expensive.
- **Client-side encryption / MEGA — no.** MEGA is blind because it only *stores*
  ciphertext; it never *processes* plaintext. Our service must *compute* on the
  data (run sims, judge), which forces decryption somewhere — that somewhere sees
  plaintext unless it's a TEE. (MEGA's "zero-knowledge" is marketing for
  client-side encryption, NOT a ZK proof.)
- **FHE — no.** The only crypto that could "compute while blind," but (a) an LLM
  under FHE is far beyond even zkML-infeasible today, and (b) it can't call an
  external API (OpenAI doesn't hold your key). Dies on both counts.

**Decisive test:** does the service need to *process/understand* the client's
data? No (store/forward) → client-side encryption, no TEE. Yes (run the eval) →
must decrypt to compute → to keep the operator blind, that must happen inside a
**TEE**. Our service processes data → TEE is the only option. TEE doesn't "never
decrypt"; it "decrypts but walls the plaintext in hardware so the operator can't
see in."

**Data has two phases → two techs, each owns one:** at rest / in transit (results,
reports, config) → client-side encryption (already done: `sealed_result`). Being
computed on (eval running) → TEE.

---

## 2. TEE vs ZK are NOT interchangeable *here* (the Rollup analogy, read correctly)

In Web3 Rollups, TEE and ZK look "interchangeable" because there they solve the
SAME job: prove "these txs executed correctly" to a verifier, WITHOUT hiding
anything (zkSync tx amounts are public; most "zk" rollups use ZK for succinct
*validity/scaling*, not privacy). When two tools do the same job, you can swap one
for the other and argue trust models (math vs Intel). THAT is the swap the Rollup
debate is about.

**Our scenario is different: the job itself includes HIDING DATA DURING COMPUTE.**
- ZK-for-rollups proves correctness of a computation whose inputs are *public*.
- We need correctness **AND** confidentiality of a computation whose inputs must
  stay *secret from the operator, at runtime*.

ZK gives the first, not the second. So here they are NOT interchangeable — not
because TEE is "better," but because **ZK structurally cannot provide the
runtime-hiding half**, and that half is the core of our product. The Rollup case
can swap them precisely because that case *doesn't need* the hiding half.

Corollary: **ZK does not replace TEE.** Web3 uses ZK for scaling because on-chain
there's no trusted box — mutually distrusting strangers must verify by math alone.
We *have* a trusted box (TEE, anchored in Intel/NVIDIA roots); the client accepts
its signature. Also: in Web3 the prover *knows* the data and only hides it from
the verifier — but here the operator is *supposed not to know* the content, so the
operator can't be the ZK prover anyway; only the TEE (which sees inside) could,
and if it's signing something it may as well sign the quote directly.

**Where ZK genuinely helps (privacy-flavored, Zcash-style):** hiding *who/what/how
much*. If we later need to hide "which client / which endpoint" from a THIRD PARTY
that verifies our receipt but distrusts our TEE — that's the Zcash lineage, and
only THEN does ZK earn its place. Not now.

### If someone insists "do it in ZK" — what it would actually take

Honest answer, so we're not hand-waving: a pure-ZK version of THIS scenario would
require all of:
1. Run the eval somewhere the operator can't see it anyway — i.e. you STILL need a
   confidential runtime (TEE or FHE) to hold the secret inputs at runtime. ZK
   alone can't. So "pure ZK" collapses back to needing TEE/FHE first.
2. Prove the eval LLM's inference in-circuit (zkML) — infeasible (10^8–10^10x), and
   impossible for a closed OpenAI API you don't hold weights for.
3. Prove the external API interactions (zkTLS/TLSNotary) — this part IS doable and
   is the one real ZK add-on worth keeping in mind (see §5 last row), but it
   proves "I talked to the committed endpoint," not "the eval was hidden."

Conclusion: you cannot swap TEE→ZK here; you can only ADD ZK on top of TEE for
specific extra properties (third-party verifiability, endpoint unlinkability,
transcript-authenticity via zkTLS). ZK is a tail, not a trunk, for THIS problem.

---

## 3. Do we need ZK now? — No (for Deployment A). But there's a Deployment B where ZK is the right tool.

Within **Deployment A** (eval runs on OUR server — see §3b), ZK is an OPTIONAL
tail, needed only when the receipt must go to **a third party that distrusts our
TEE** and wants pure-math verification (or hide which machine signed / on-chain).
Our case = "we hold the receipt to stop the client denying" → client trusts the
TEE signature. Add ZK later; it layers on smoothly. `zk.py` stays mocked/disabled
— correct state.

BUT this "no ZK" verdict is only about Deployment A. There is a genuinely
different **Deployment B** (eval runs on the CLIENT's server) where ZK is the
*right* tool, not a tail. See §3b.

---

## 3b. Two deployments = a product matrix (NOT two options for the same job)

The earlier "TEE vs ZK, not interchangeable" framing was about *one* deployment
(eval on our server). Once you also allow **eval on the client's server**, TEE and
ZK stop competing and become **two complementary deployments for two different
trust relationships**. Both are worth building.

**The axis that separates them = WHOSE MACHINE runs the eval** (NOT "who provides
the API" — that's a different, independent axis; see the caveat below).

| | **Deployment A: TEE** | **Deployment B: ZK** |
|---|---|---|
| Eval runs on | **our (MatrAIx) server** | **the client's own server** |
| Who must not see content | prevent **us** from seeing it (content is on our box) | client runs on their own box → they already see their own data; no runtime-hiding needed |
| So what does the crypto prove | "we faithfully ran H_E, blind to content" (attestation) | "the client *actually* ran the agreed eval and didn't fake it" (validity proof for us / a 3rd party) |
| Trust root | trusted hardware (Intel/NVIDIA) | math |
| Which client it serves | "test it for me, but don't peek at my stuff" | "I'll run it myself, but I prove to you I didn't cheat (e.g. didn't soft-grade my own product)" |

**Why ZK is legitimate in B (and doesn't hit the wall from §2):** in B the eval
runs on the client's machine, so "hide content from the runtime operator at
runtime" simply does not apply — it's their own data. ZK therefore only needs to
provide *correctness*, which is exactly what ZK is good at. The §2 wall
("ZK can't hide the runtime") never appears in B because B has nothing to hide
from at runtime.

**Two honest caveats for Deployment B:**
1. **B still hits zkML.** The client's eval contains LLM inference (judge). Proving
   the judge was *honest* in ZK = proving LLM inference = zkML = still too
   expensive. So B's ZK proves the **verifiable skeleton** (all N scenarios ran,
   the agreed flow was followed, aggregation is correct), NOT "the LLM judge was
   honest." Judge honesty in B needs something else (e.g. client also runs judge
   in *their own* TEE, or judge outputs are spot-checkable). Design this boundary
   explicitly, or B stalls at the same place.
2. **Asymmetric effort.** A (TEE) has a PoC skeleton already; mostly real-hardware
   bring-up + Φ design. B (ZK) means building circuit engineering (circom/halo2)
   from scratch + defining "what skeleton to prove." Heavier, more research.

**Caveat — "who provides the API" is a SEPARATE axis, do not conflate it with
A/B.** The A/B split is *whose machine runs the eval*. "Whose eval-LLM API key" is
an independent knob that, inside Deployment A, already has two tiers:
- A1: client seals *their own* key into the TEE.
- A2: we provide the key (sealed into the TEE).
(In Deployment B, since the client runs on their own machine, the key is naturally
theirs.) So it is NOT "A = client's API, B = our API" — that mixes two axes. A/B =
where the eval runs; key ownership = a sub-choice within A.

**Order:** build **A first** (existing skeleton, most mainstream need "test it for
me, don't peek", fast to PoC + paper). Treat **B as a second form** for the
"I run it myself but prove I didn't cheat" client — heavier, more research, and
only after the "ZK proves skeleton, not LLM honesty" boundary is nailed down.

### 3b.1 Deployment B mechanism: we ship them OUR client (= H_E)

In B the client runs the eval on their own machine — so if the eval program were
*their own* code, they could soft-grade their own product at will and a ZK proof
would only attest "I ran my (possibly rigged) code." Therefore **we must provide
the eval client** (the program: simulated-user logic + judge + Φ + the
proof-generation part), and it must be **agreed, auditable, hash-locked = H_E**.

Flow:
1. We publish the eval client; its hash = `H_E`; both sides fix this version.
2. Client runs it on their own machine (their data, their key).
3. The client program emits a **ZK proof**: "I ran exactly H_E, ran all N
   scenarios, aggregation is correct."
4. We receive proof + result, **verify the ZK proof** → confident they ran *our*
   unmodified client, not a cheating fork.

So "we give them our client" is exactly right — but not merely *give*: **give +
ZK-lock that what they ran was this client (H_E)**. The ZK proof's whole job in B
is binding "the run == our published client H_E."

**H_E is the pivot in BOTH deployments; only the lock differs:**

| | Deployment A (TEE) | Deployment B (ZK) |
|---|---|---|
| Who runs the client | our TEE | the client, on their machine |
| How H_E is locked | **TEE attestation** proves "ran H_E" | **ZK proof** proves "ran H_E" |
| Do we provide the client | yes (runs in our TEE) | **yes (handed to the client to run)** |

Both need "we provide an auditable eval client (H_E)"; the only difference is what
locks "they really ran it": A = TEE hardware, B = ZK math.

**Residual risk in B (the §3b caveat, concretely):** the client we ship contains an
LLM judge. ZK proves "they ran our skeleton, all N, aggregation correct" but NOT
"the LLM judge inside was honest" (zkML too expensive). So a client running B on
their own box could still tamper with the judge step. Close this with something
else (spot-checkable judge outputs, or run the judge inside a small client-side
TEE). This is why B is strictly harder than A.

---

## 4. The deliverable = "add a TEE" (the simple base)

Take the existing eval flow and **add a TEE runtime**: run the eval inside a
confidential VM you can't see into; emit a hardware-signed receipt. Result
encryption + anti-tamper already skeletoned in the PoC. "Add a TEE" concretely =
(1) port eval code into the enclave [easy], (2) rent a confidential VM [Stage 1 =
cheap CPU VM], (3) wire attestation + secure key release [get this exactly right].

### The receipt (anti-repudiation certificate)

Not "only a count." The TEE can sign any privacy-safe *summary* of the real run.
The two most natural, most convincing quantities:
- **`n_tokens`** — real compute/cost spent. Bound to the OpenAI bill → can't be
  faked; stops count-inflation (100 sims that burned ~0 tokens is obviously fake).
- **`n_simulations`** — number of *valid* runs (passing Φ). The workload.
Together they lock "I really did the work" from two sides (breadth × depth).
Optional leak-free extras: `scenarios_covered`, `n_product_calls`,
`per_scenario_turns`, `duration`, `H_E` (proves the agreed eval code ran).

Receipt-richness ladder (all leak-free): L0 counts → L1 structure → L2 stats → L3
completeness evidence → L4 commit-to-transcript + optional selective reveal for
spot-checks.

**telemetry ≠ receipt.** Client also gets full telemetry/report (sealed to their
key, for them to *use*). The signed receipt is separate: for settling disputes /
stopping denial.

---

## 5. "Isn't this too simple? Just a TEE?" — the base is; the project isn't

Correct instinct: "TEE + sign a token count" is ~1–2 weeks, no moat, not a paper.
That's the **plumbing**. Value is on top: making the receipt **trustworthy,
meaningful, un-gameable**. TEE is the computer you bought; the paper is using it to
crack the open problems below.

### Difficulty tiers (honest)
- 🟢 Will definitely ship (weeks) — client-side encrypted telemetry; token/count
  receipt. Demoable, but simple alone.
- 🟡 Doable but effortful (known recipes) — the TEE itself (confidential HW +
  attestation + secure key release); oblivious proxy (③).
- 🔴 Not guaranteed (research, paper + moat + risk) — ① non-gameable Φ; ②
  sandbagging (maybe only partial mitigation).

All three tiers = healthy shape: fast demo, clear productization, real research
depth. Don't stake the pitch on "we stop sandbagging" (unsolved field-wide) —
stake it on 🟢🟡 certainties; treat ② as a research highlight.

### Need → tool (mostly NOT ZK)
| Need | Tool | ZK? |
|---|---|---|
| Content invisible to operator | TEE | no |
| Client gets telemetry | client-side encryption | no |
| token/count anti-repudiation receipt | TEE signature | no |
| ① count trustworthy / un-spammable | TEE + Φ design + auditable code | no |
| ② product doesn't sandbag | statistical / eval methodology (research) | no |
| ③ don't leak "what is being tested" | oblivious proxy | no |
| receipt verified by a party that DISTRUSTS our TEE | **ZK** | **yes (future)** |
| prove "we really talked to the committed endpoint" | **zkTLS/TLSNotary** | optional |

---

## 5b. Trust model — why the client believes we honestly ran the LLM judge

The client distrusts us and fears three things: (1) we never ran the judge and
made up scores; (2) we ran a *watered-down* version (easy cases / judge
soft-grades); (3) we ran it right but tampered with the result/counts. The trust
comes from **three layers that interlock — none of them require trusting
MatrAIx's goodwill**. (This is the paper's "Trust Model" section.)

**Layer 1 — TEE attestation: "the code H_E really ran on untampered hardware,
output not altered."**
- Kills fear (3): result/counts are hardware-signed; change one byte → signature
  breaks.
- Kills "never ran": attestation proves the code *actually executed on real HW*.
- But attestation alone doesn't know whether H_E is honest → Layer 2.

**Layer 2 — H_E = the public, client-audited eval code: "that code is honest."**
- Before the run, we and the client *agree* on the eval code (judge prompt, Φ's
  rules). The client can **read** it and confirm the judge really reads responses
  and Φ is strict — no soft-grading. They record its hash = expected `H_E`.
- After the run, attestation carries the *actual* `H_E`. Client compares: actual
  == the code I audited? → the run used exactly the honest code I inspected.
- Kills fear (2): can't secretly swap in a soft-grading judge — swapping changes
  `H_E`, which no longer matches, and attestation exposes it.
- ⇒ The client trusts the judge not by trusting *us*, but by trusting *a piece of
  code they personally audited, hardware-locked to have actually run*.

**Layer 3 — Φ (which lives inside H_E): "that honest code actually did the work
this run."** How Φ is "proven" is subtle: **Φ is not an extra after-the-fact
proof — it's enforced code.** The client audits the (public) code and sees
`count += 1` is physically gated behind `if Φ_passed`. TEE guarantees that exact
code ran. Therefore `count = N` in the signed receipt *necessarily means Φ passed
N times* — like a tamper-proof vote counter whose reading IS the proof (you don't
re-verify each ballot; you audited the circuit that only counts valid ballots +
the box that prevents tampering). No per-count evidence needed; the logic closes:
```
client audited code → "count only +1 when Φ passes"
      + TEE guarantees → "this exact unmodified code ran"
      ⇒ signed count N  → "Φ passed N times"
```

**The honest boundary (state this to clients + it's why ①② are research):** this
chain proves we *faithfully ran the agreed judge code*. It does NOT prove the
judge is *accurate* (judge quality is separate — calibration), nor that the
product didn't *sandbag* (problem ②, on the product side, out of this chain's
reach). It proves the process is honest, not that the conclusion is correct.

**Pivot:** H_E (auditable public eval code) is the linchpin — TEE locks it, Φ is
embedded in it, the client audits it. In Deployment B the same H_E is locked by a
ZK proof instead of attestation (see §3b.1).

---

## 5c. Threat model — "what if our software / hardware is broken?"

"Broken" means several different things with very different consequences. Do not
lump them. (This is the paper's "Security Analysis / Threat Model" section.)

| # | What "broken" means | Hits | Severity |
|---|---|---|---|
| 1 | Someone reverse-engineers / reads our client code | — | 🟢 fine — it's *meant* to be public |
| 2 | Someone modifies the client, runs a cheating fork | eval trust | 🟢 immune (H_E catches it) |
| 3 | TEE hardware broken (side-channel) | confidentiality | 🔴 real threat |
| 4 | Our signing / attestation key stolen | anti-repudiation receipt | 🔴 real threat |
| 5 | Client tampers with the judge in Deployment B | B's trust | 🟡 known boundary |

**① Reading the code — not a break, it's a requirement.** The eval client (H_E)
*must* be public/auditable so clients will trust it. Security must NOT rely on code
secrecy (Kerckhoffs). Trust roots are TEE hardware + keys + H_E hash, not obscurity.

**② Modified client — H_E is immune by design.** Deployment A: attestation's H_E
changes → mismatch → rejected. Deployment B: the ZK proof binds "ran H_E" → a
modified client can't produce a valid proof for that H_E → rejected. Modify code =
H_E changes = verification fails.

**③ TEE side-channel (Foreshadow/Plundervolt/SGAxe…) — 🔴 the real fear; this is
research point ⑤.** If the enclave is pierced, secrets (content, key) could leak
or attestation be forged. Defense = defense-in-depth, NOT "TEE never breaks":
(a) latest hardware (TDX/SEV-SNP smaller side-channel surface than old SGX);
(b) minimize enclave exposure — keys used-then-wiped, content never on disk;
(c) **TEE + ZK redundancy** (the two fail for different reasons → simultaneous
break is very unlikely) — a bonus of having both Deployments A and B, they can
cross-verify; (d) paper honestly bounds "what we defend vs the hardware
assumption" — reviewers respect honest assumptions.

**④ Stolen signing key — 🔴 key management.** If the attestation private key leaks,
forged "I ran honestly" receipts become possible. Defense: key lives in TEE/HSM,
never plaintext on disk (secure key release); key rotation; fresh-nonce binding
(PoC already has this → stolen old receipts can't be replayed); attestation key
anchored by the manufacturer cert chain (`ManufacturerCA`) so forgery needs
breaking the vendor root too.

**⑤ Client tampering with the judge in Deployment B — 🟡 already-declared
boundary (§3b.1).** ZK can't prove the client-side LLM judge was honest (zkML too
expensive). Mitigate with spot-checkable judge outputs or running the judge in a
small client-side TEE. Known and documented, not a surprise.

**Core principle:** security must never rest on "the software wasn't cracked / seen"
— code is public (①), modified code is caught by H_E (②). The trust root is TEE
hardware + key management + H_E hash + fresh nonce. Real threats concentrate in
side-channel HW breaks (③) and key theft (④); handle with defense-in-depth,
prompt updates, and explicitly declared hardware-trust assumptions.

---

## 6. Research problem ① — non-gameable Φ (do first)

**Problem:** TEE honestly signs "the counter reached N," but "each was a *real*
valid sim, not a degenerate spin" depends on how tightly Φ is defined. Loose Φ →
enclave inflates N. You *control* this side → mechanism design → likely fairly
complete solution. Three stackable approaches:
- **A. Evidence-bound counting.** +1 only with unforgeable evidence: product
  returned a *signed non-trivial* response; judge score is a *function* of it (not
  constant); tokens in a sane range. Research: formalize "non-trivial" /
  "functional dependence" so it's attestation-witnessable yet un-bypassable.
- **B. Cross-check invariants.** Lock `n_simulations`/`n_tokens`/`n_product_calls`/
  `duration` against each other. Inflate count but not tokens → ratio breaks →
  caught.
- **C. Commit + spot-check.** Enclave commits to full transcript; client randomly
  challenges a few entries; enclave reveals them. Standard commit-and-challenge.

**Validate:** write an *adversarial enclave* that tries to inflate; prove it can't
under your Φ without detection. That's the soundness argument.
**Output:** medium difficulty, likely to succeed, solid paper section.

---

## 7. Research problem ② — sandbagging (long-term core)

**Problem:** the product can detect "I'm being evaluated" and behave well only
then. Your TEE / token counts are powerless — cheating is inside the product's
black box. Inherent to black-box API eval; the sharpest open problem — cracking it
is a top-venue paper. You *don't* control this side → game-theoretic/statistical →
maybe only partial mitigation. Four approaches, easy→hard:
- **A. Indistinguishability (most fundamental).** Make eval traffic statistically
  indistinguishable from real-user traffic. If undetectable, can't sandbag.
  Research: quantify & minimize distinguishability.
- **B. Consistency probing (detect, not prevent).** Test with eval-looking vs
  real-looking traffic, compare statistically; divergence ⇒ evidence. Detecting/
  exposing is itself valuable.
- **C. Honeypot probes.** Inject inputs only a sandbagging product takes the bait
  on.
- **D. ⭐ Leverage our unique edge — persona diversity.** MatrAIx holds
  large-scale heterogeneous personas. A product can hardly sandbag against a
  million varied realistic personas — cost of sandbagging rises steeply with
  diversity. Nobody else has this asset; most likely the paper's distinctive
  contribution: use persona scale/diversity to make sandbagging infeasible.

**Validate:** build sandbagging mock products (switch behavior on detecting eval
features); test whether methods detect/penetrate them.
**Output (realistic):** "detection + mitigation + raising cheating cost via persona
diversity," not a clean fix. Still top-venue-worthy.

---

## 8. ① vs ② and order

| | ① Φ anti-spam | ② Sandbagging |
|---|---|---|
| Control which side | yourself (enclave) | adversary (black box) |
| Nature | mechanism design | adversarial / statistical |
| Solvable? | likely fairly complete | maybe partial |
| Unique edge | — | **persona diversity** ⭐ |
| Plan | do first — fast, foundational | long-term core, most valuable |

Order: ① first, ② long-term.

---

## 9. Next actions (pending)

1. **Deep-research ② sandbagging** — survey existing detection/defense (eval-aware
   behavior, eval gaming, indistinguishability); does any graft onto this
   confidential-eval pipeline; has anyone used persona diversity as the lever?
   Output = cited "dead-end or gold-mine" verdict + related-work basis.
2. **Stage-1 code (no hardware)** — port PoC eval to real API calls behind a
   swappable backend; add `n_simulations`/`n_tokens`/`n_product_calls` to the
   signed Quote, incrementing only after Φ; demo prints the receipt. (Started:
   `privacy_eval/llm_backend.py` scaffold exists.)


提示


承诺 
然后发现承诺有问题 可以挑战