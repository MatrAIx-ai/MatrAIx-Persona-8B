"""The three parties and the vendor root.

  ManufacturerCA  - models the TEE hardware vendor root (Intel/NVIDIA).
  Client          - owns the product; commits its identity; reads sealed result.
  Enclave         - the confidential server = prover; runs E, attests, seals result.
  Verifier        - MatrAIx; publishes E, issues nonce, verifies. Learns nothing.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from typing import Dict, Optional

from . import crypto, zk
from .harness import ProgramSpec, Product, run_eval
from .protocol import Cert, ProofBundle, PublicInputs, Quote, RunOutput


class ManufacturerCA:
    """The hardware vendor root. Its public key anchors the Verifier's trust."""

    def __init__(self):
        self._root = crypto.gen_signing_key()
        self.root_vk = crypto.vk_hex(self._root)

    def certify(self, enclave_vk: str) -> Cert:
        return Cert(enclave_vk=enclave_vk, sig=crypto.sign_hex(self._root, enclave_vk.encode()))


class Client:
    """Owns the product. Commits to its API identity, receives the sealed result."""

    def __init__(self, product: Product):
        self.product = product
        self._box = crypto.gen_box_key()
        self.result_pk = crypto.box_pk_hex(self._box)
        self._salt_p = crypto.new_salt()
        self.c_p = crypto.commit(bytes.fromhex(product.identity_vk()), self._salt_p)

    def provisioning(self) -> Dict:
        # Secrets handed to the enclave over an attested channel. Never to MatrAIx.
        return {
            "product": self.product,
            "salt_p": self._salt_p,
            "c_p": self.c_p,
            "result_pk": self.result_pk,
        }

    def read_result(self, run: RunOutput) -> Dict:
        return json.loads(crypto.unseal(self._box, run.sealed_result).decode())


class Enclave:
    """The confidential server = prover. Runs E, attests completion, seals result."""

    def __init__(self, manufacturer: ManufacturerCA, spec: ProgramSpec):
        self.spec = spec
        self._att = crypto.gen_signing_key()
        self.att_vk = crypto.vk_hex(self._att)
        self.cert = manufacturer.certify(self.att_vk)  # attestation key certified by vendor root

    def run(self, provisioning: Dict, nonce: str, expected_h_e: str) -> RunOutput:
        h_e = self.spec.measurement()
        if h_e != expected_h_e:
            raise ValueError("loaded program measurement != expected H_E")

        product: Product = provisioning["product"]
        result, transcript, phi_ok, phi_detail = run_eval(
            self.spec, product.reply, product.identity_vk(),
            provisioning["c_p"], provisioning["salt_p"],
        )

        salt_r = crypto.new_salt()
        c_r = crypto.commit(crypto.canon(result), salt_r)

        # Results are sealed to the CLIENT. MatrAIx never receives them.
        sealed = crypto.seal_hex(
            provisioning["result_pk"],
            json.dumps({"result": result, "salt_r": salt_r}).encode(),
        )

        quote = Quote(
            h_e=h_e, c_p=provisioning["c_p"], c_r=c_r, nonce=nonce,
            phi_ok=phi_ok, phi_detail=phi_detail, enclave_vk=self.att_vk,
        )
        att_sig = crypto.sign_hex(self._att, crypto.canon(asdict(quote)))
        proof = zk.prove(
            PublicInputs(h_e, provisioning["c_p"], c_r, nonce),
            quote, att_sig, self.cert,
            witness={"result": result, "transcript": transcript},
        )
        return RunOutput(proof=proof, sealed_result=sealed)


class Verifier:
    """MatrAIx. Publishes E, issues the nonce, verifies. Learns nothing about product/result."""

    def __init__(self, spec: ProgramSpec, manufacturer_root_vk: str):
        self.spec = spec
        self.h_e = spec.measurement()
        self.root_vk = manufacturer_root_vk
        self._registered_c_p: Optional[str] = None
        self._nonce: Optional[str] = None

    def register_product_commitment(self, c_p: str) -> None:
        # Client registers the product commitment BEFORE the run, so it cannot be swapped.
        self._registered_c_p = c_p

    def issue_nonce(self) -> str:
        self._nonce = crypto.new_salt()
        return self._nonce

    def verify(self, proof: ProofBundle) -> Dict:
        pi = proof.public_inputs
        checks = {
            "h_e_matches_our_benchmark": pi.h_e == self.h_e,
            "c_p_matches_registered": pi.c_p == self._registered_c_p,
            "nonce_is_fresh": pi.nonce == self._nonce,
            "zk_proof_valid": zk.verify(proof, self.root_vk),
        }
        return {
            "accepted": all(checks.values()),
            "checks": checks,
            # The ONLY things MatrAIx ends up holding: four opaque hashes/nonce.
            "learned": {"h_e": pi.h_e, "c_p": pi.c_p, "c_r": pi.c_r, "nonce": pi.nonce},
        }
