"""privacy_eval: PoC of confidential + verifiable third-party evaluation (TEE + ZK)."""
from .harness import ProgramSpec, Product, Scenario, run_eval
from .parties import Client, Enclave, ManufacturerCA, Verifier
from .protocol import Cert, ProofBundle, PublicInputs, Quote, RunOutput

__all__ = [
    "ProgramSpec", "Product", "Scenario", "run_eval",
    "Client", "Enclave", "ManufacturerCA", "Verifier",
    "Cert", "ProofBundle", "PublicInputs", "Quote", "RunOutput",
]
