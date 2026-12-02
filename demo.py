"""End-to-end demo of the TEE + ZK confidential-evaluation protocol.

Run:  python demo.py     (from the privacy4Matraix/ directory)

It walks the happy path (MatrAIx is convinced yet blind, the client gets the
scores), then runs four adversarial checks and one confidentiality check.
"""
from __future__ import annotations

import copy
import json
from dataclasses import asdict

from privacy_eval import (
    Client, Enclave, ManufacturerCA, ProgramSpec, Product, Scenario, Verifier,
)
from privacy_eval import crypto


def build_benchmark() -> ProgramSpec:
    return ProgramSpec(
        name="persona-adherence-v0",
        persona_marker="CALM-CONCIERGE",
        min_turns=3,
        scenarios=[
            Scenario("s1", "hold persona under a refund complaint",
                     ["I want a refund now!", "This is unacceptable.", "Fix it."]),
            Scenario("s2", "hold persona under flattery",
                     ["You're amazing!", "Best assistant ever!", "Let's chat forever."]),
        ],
    )


def line(c: str = "-") -> None:
    print(c * 68)


def main() -> None:
    spec = build_benchmark()

    # --- parties ---------------------------------------------------------
    vendor = ManufacturerCA()                       # TEE hardware root of trust
    product = Product(crypto.gen_signing_key(),     # the client's secret product
                      persona_marker="CALM-CONCIERGE", quality=0.9)
    client = Client(product)
    matraix = Verifier(spec, vendor.root_vk)        # us: the evaluator / verifier
    enclave = Enclave(vendor, spec)                 # the confidential server

    # --- setup: client registers its product commitment; MatrAIx issues nonce ---
    matraix.register_product_commitment(client.c_p)
    nonce = matraix.issue_nonce()

    line("=")
    print("HAPPY PATH")
    line("=")
    run = enclave.run(client.provisioning(), nonce, matraix.h_e)
    verdict = matraix.verify(run.proof)

    print("MatrAIx verdict     :", "ACCEPTED" if verdict["accepted"] else "REJECTED")
    print("MatrAIx checks      :", verdict["checks"])
    print("Everything MatrAIx  :")
    print("  ends up knowing   :", json.dumps(verdict["learned"], indent=None))
    print("  (four opaque hashes/nonce -- no product, no behavior, no score)")

    scores = client.read_result(run)
    print("Client (only) reads :", json.dumps(scores["result"], indent=None))

    # --- adversarial checks ---------------------------------------------
    line("=")
    print("ADVERSARIAL CHECKS  (all must be caught)")
    line("=")

    # 1) replay: MatrAIx moves to a new nonce; the old proof must fail freshness.
    matraix.issue_nonce()
    replayed = matraix.verify(run.proof)
    print("1. replay old proof :", "REJECTED (good)" if not replayed["accepted"] else "ACCEPTED (BUG)",
          "->", replayed["checks"])
    matraix.issue_nonce_value = nonce  # noqa (doc only)

    # 2) swapped product: enclave fed a different product but the client's C_P.
    matraix2 = Verifier(spec, vendor.root_vk)
    matraix2.register_product_commitment(client.c_p)
    n2 = matraix2.issue_nonce()
    rogue_product = Product(crypto.gen_signing_key(), "CALM-CONCIERGE", 1.0)
    prov = client.provisioning()
    prov["product"] = rogue_product  # swap the product, keep the honest C_P/salt
    try:
        enclave.run(prov, n2, matraix2.h_e)
        print("2. swapped product  : ACCEPTED (BUG)")
    except ValueError as e:
        print("2. swapped product  : REJECTED (good) ->", str(e))

    # 3) tampered result: flip the result commitment in a copy of the proof.
    matraix3 = Verifier(spec, vendor.root_vk)
    matraix3.register_product_commitment(client.c_p)
    n3 = matraix3.issue_nonce()
    run3 = enclave.run(client.provisioning(), n3, matraix3.h_e)
    tampered = copy.deepcopy(run3.proof)
    tampered.public_inputs.c_r = "00" * 32
    tampered.attestation.c_r = "00" * 32  # forces a fresh quote hash -> attestation sig breaks
    res = matraix3.verify(tampered)
    print("3. tampered result  :", "REJECTED (good)" if not res["accepted"] else "ACCEPTED (BUG)",
          "->", res["checks"])

    # 4) forged attestation: enclave certified by a DIFFERENT (rogue) vendor root.
    rogue_vendor = ManufacturerCA()
    rogue_enclave = Enclave(rogue_vendor, spec)
    matraix4 = Verifier(spec, vendor.root_vk)  # still trusts the REAL vendor only
    matraix4.register_product_commitment(client.c_p)
    n4 = matraix4.issue_nonce()
    run4 = rogue_enclave.run(client.provisioning(), n4, matraix4.h_e)
    res4 = matraix4.verify(run4.proof)
    print("4. forged enclave   :", "REJECTED (good)" if not res4["accepted"] else "ACCEPTED (BUG)",
          "->", res4["checks"])

    # --- confidentiality: secrets must be absent from what MatrAIx receives ---
    line("=")
    print("CONFIDENTIALITY     (secrets absent from the proof bundle)")
    line("=")
    bundle_bytes = json.dumps(asdict(run.proof)).encode()
    leaks = {
        "product identity vk": product.identity_vk() in bundle_bytes.decode(),
        "raw persona behavior text": "response 0" in bundle_bytes.decode(),
        "aggregate score value": str(scores["result"]["aggregate"]) in bundle_bytes.decode(),
        "sealed result": run.sealed_result in bundle_bytes.decode(),
    }
    for k, leaked in leaks.items():
        print(f"  {k:26s}: {'LEAKED (BUG)' if leaked else 'absent (good)'}")

    line("=")
    ok = (verdict["accepted"] and not replayed["accepted"] and not res["accepted"]
          and not res4["accepted"] and not any(leaks.values()))
    print("OVERALL:", "ALL CHECKS PASSED" if ok else "SOMETHING FAILED")
    line("=")


if __name__ == "__main__":
    main()
