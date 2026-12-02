"""Protocol tests. Run:  python -m pytest -q   (from privacy4Matraix/)"""
from __future__ import annotations

import copy
import json
from dataclasses import asdict

import pytest

from privacy_eval import (
    Client, Enclave, ManufacturerCA, ProgramSpec, Product, Scenario, Verifier,
)
from privacy_eval import crypto


def _spec() -> ProgramSpec:
    return ProgramSpec(
        name="t", persona_marker="MARK", min_turns=2,
        scenarios=[
            Scenario("s1", "g1", ["a", "b"]),
            Scenario("s2", "g2", ["c", "d"]),
        ],
    )


def _setup(quality: float = 0.9):
    spec = _spec()
    vendor = ManufacturerCA()
    product = Product(crypto.gen_signing_key(), "MARK", quality)
    client = Client(product)
    matraix = Verifier(spec, vendor.root_vk)
    enclave = Enclave(vendor, spec)
    matraix.register_product_commitment(client.c_p)
    return spec, vendor, product, client, matraix, enclave


def test_happy_path_accepted_and_client_reads_scores():
    _, _, _, client, matraix, enclave = _setup()
    nonce = matraix.issue_nonce()
    run = enclave.run(client.provisioning(), nonce, matraix.h_e)
    verdict = matraix.verify(run.proof)
    assert verdict["accepted"] is True
    scores = client.read_result(run)
    assert "aggregate" in scores["result"]
    assert 0.0 <= scores["result"]["aggregate"] <= 1.0


def test_verifier_learns_only_public_inputs():
    _, _, _, client, matraix, enclave = _setup()
    nonce = matraix.issue_nonce()
    run = enclave.run(client.provisioning(), nonce, matraix.h_e)
    verdict = matraix.verify(run.proof)
    assert set(verdict["learned"].keys()) == {"h_e", "c_p", "c_r", "nonce"}


def test_replay_rejected():
    _, _, _, client, matraix, enclave = _setup()
    nonce = matraix.issue_nonce()
    run = enclave.run(client.provisioning(), nonce, matraix.h_e)
    assert matraix.verify(run.proof)["accepted"] is True
    matraix.issue_nonce()  # rotate challenge
    assert matraix.verify(run.proof)["accepted"] is False


def test_swapped_product_rejected():
    _, _, _, client, matraix, enclave = _setup()
    nonce = matraix.issue_nonce()
    prov = client.provisioning()
    prov["product"] = Product(crypto.gen_signing_key(), "MARK", 1.0)  # different identity
    with pytest.raises(ValueError):
        enclave.run(prov, nonce, matraix.h_e)


def test_tampered_result_rejected():
    _, _, _, client, matraix, enclave = _setup()
    nonce = matraix.issue_nonce()
    run = enclave.run(client.provisioning(), nonce, matraix.h_e)
    bad = copy.deepcopy(run.proof)
    bad.public_inputs.c_r = "11" * 32
    bad.attestation.c_r = "11" * 32
    assert matraix.verify(bad)["accepted"] is False


def test_forged_enclave_rejected():
    spec, vendor, _, client, matraix, _ = _setup()
    rogue = Enclave(ManufacturerCA(), spec)  # not certified by the trusted vendor
    nonce = matraix.issue_nonce()
    run = rogue.run(client.provisioning(), nonce, matraix.h_e)
    assert matraix.verify(run.proof)["accepted"] is False


def test_wrong_benchmark_measurement_rejected():
    _, vendor, _, client, matraix, enclave = _setup()
    nonce = matraix.issue_nonce()
    with pytest.raises(ValueError):
        enclave.run(client.provisioning(), nonce, "deadbeef")  # wrong H_E


def test_confidentiality_no_secret_leak_in_bundle():
    _, _, product, client, matraix, enclave = _setup()
    nonce = matraix.issue_nonce()
    run = enclave.run(client.provisioning(), nonce, matraix.h_e)
    blob = json.dumps(asdict(run.proof))
    assert product.identity_vk() not in blob       # raw product identity hidden behind C_P
    assert "response 0" not in blob                 # no behavior text
    assert run.sealed_result not in blob            # results never travel to the verifier
