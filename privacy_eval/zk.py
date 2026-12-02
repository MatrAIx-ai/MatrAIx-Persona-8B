"""MOCK zero-knowledge attestation layer.

Real deployment: a succinct proof (Groth16 / Halo2 / STARK) for the relation

    R( public = {H_E, C_P, C_R, nonce} ):
        exists (quote, att_sig, cert):
              verify(manufacturer_root_vk, cert.enclave_vk, cert.sig)   # vendor cert chain
            & verify(cert.enclave_vk, canon(quote), att_sig)            # enclave attested the quote
            & quote.{h_e,c_p,c_r,nonce} == public
            & quote.phi_ok == True                                      # completion predicate held

The Verifier would receive ONLY (public, pi) and check pi against a verification
key. It would learn nothing else: not the product, not the result, not WHICH
enclave signed (unlinkability).

What this mock does:
  * keeps every check above REAL (so soundness of the chain is demonstrated), but
  * ships the attestation objects in the clear inside the bundle.

The ONLY property the mock lacks vs a real SNARK: hiding ``enclave_vk``
(unlinkability). Product/result confidentiality IS fully preserved either way,
because the quote carries only commitments (C_P, C_R), never P / R / transcript.
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Dict

from . import crypto
from .protocol import Cert, ProofBundle, PublicInputs, Quote


def prove(public: PublicInputs, quote: Quote, att_sig: str, cert: Cert, witness: Dict) -> ProofBundle:
    # A real prover consumes `witness` (product, result, transcript) to build the
    # circuit assignment. Here we only assert public/quote consistency and emit.
    assert (quote.h_e, quote.c_p, quote.c_r, quote.nonce) == (
        public.h_e, public.c_p, public.c_r, public.nonce
    ), "public inputs inconsistent with quote"
    return ProofBundle(public_inputs=public, attestation=quote, attestation_sig=att_sig, cert=cert)


def verify(proof: ProofBundle, manufacturer_root_vk: str) -> bool:
    q = proof.attestation
    pi = proof.public_inputs
    # 1) vendor cert chain: enclave attestation key certified by the manufacturer root
    if not crypto.verify_sig(manufacturer_root_vk, proof.cert.enclave_vk.encode(), proof.cert.sig):
        return False
    if proof.cert.enclave_vk != q.enclave_vk:
        return False
    # 2) the enclave attested this exact quote
    if not crypto.verify_sig(q.enclave_vk, crypto.canon(asdict(q)), proof.attestation_sig):
        return False
    # 3) quote binds the public inputs
    if (q.h_e, q.c_p, q.c_r, q.nonce) != (pi.h_e, pi.c_p, pi.c_r, pi.nonce):
        return False
    # 4) completion predicate held
    return bool(q.phi_ok)
