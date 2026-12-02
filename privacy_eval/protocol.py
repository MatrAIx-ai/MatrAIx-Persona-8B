"""Wire formats for the protocol.

Public inputs are what the Verifier (MatrAIx) is allowed to see. The ``Quote``
and ``Cert`` model the TEE attestation and the vendor certificate chain. In a
real deployment ``ProofBundle`` would carry only ``public_inputs`` plus an
opaque succinct proof ``pi``; here it also carries the attestation objects so
the mock ``zk.verify`` can re-run the (real) signature checks. See ``zk.py``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict


@dataclass
class PublicInputs:
    h_e: str      # code measurement: hash of the agreed eval program E
    c_p: str      # commitment to the product / API endpoint identity
    c_r: str      # commitment to the eval result
    nonce: str    # fresh challenge issued by the Verifier (replay protection)


@dataclass
class Cert:
    """Manufacturer-signed enclave attestation cert. Models the DCAP/NRAS chain."""
    enclave_vk: str   # enclave attestation verify key (hex)
    sig: str          # manufacturer root signature over enclave_vk (hex)


@dataclass
class Quote:
    """The (mock) TEE attestation payload, signed by the enclave attestation key."""
    h_e: str
    c_p: str
    c_r: str
    nonce: str
    phi_ok: bool          # did the completion predicate hold?
    phi_detail: Dict = field(default_factory=dict)
    enclave_vk: str = ""  # which enclave attested (a real SNARK hides this)


@dataclass
class ProofBundle:
    public_inputs: PublicInputs
    # --- below: MOCK stand-in for a succinct ZK proof pi (see zk.py) ---
    attestation: Quote
    attestation_sig: str
    cert: Cert


@dataclass
class RunOutput:
    proof: ProofBundle    # goes to the Verifier (MatrAIx)
    sealed_result: str    # sealed to the Client's key; MatrAIx never receives this
