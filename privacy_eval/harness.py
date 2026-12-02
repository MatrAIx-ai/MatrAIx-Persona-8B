"""The evaluation itself: the program E, the product (black-box API), the
simulated user, the judge, and the completion predicate Phi.

This runs *inside the enclave*. MatrAIx (the operator) never sees any of the
text produced here. The mock LLMs are deterministic so the PoC is offline and
reproducible; the real simulated-user / judge would be litellm calls slotted
into ``SimulatedUser.message`` and ``_judge`` with no change to the protocol.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from . import crypto
from .llm_backend import LLMBackend, MockBackend


@dataclass
class Scenario:
    id: str
    goal: str
    user_script: List[str]


@dataclass
class ProgramSpec:
    """The agreed benchmark E. Public. H_E = hash of this spec."""
    name: str
    persona_marker: str   # the persona the product is expected to hold; judge scores adherence to it
    min_turns: int
    scenarios: List[Scenario]

    def measurement(self) -> str:
        return crypto.sha256_hex(crypto.canon(asdict(self)))


class Product:
    """The client's product, exposed as a signed 'API'.

    Its config (marker, quality) is secret to the client; MatrAIx never learns
    it. Every response is signed by the product identity key so the enclave can
    prove it spoke only to the committed endpoint C_P (zkTLS-style binding).
    """

    def __init__(self, identity_sk, persona_marker: str, quality: float):
        self._id = identity_sk
        self._marker = persona_marker
        self._quality = quality  # secret: probability of staying in persona

    def identity_vk(self) -> str:
        return crypto.vk_hex(self._id)

    def reply(self, history: List[Dict]) -> Dict:
        turn = len([m for m in history if m["role"] == "product"])
        # deterministic pseudo-behavior: stays in persona ~ quality of the time
        in_persona = ((turn * 7 + 3) % 10) < int(round(self._quality * 10))
        text = f"[{self._marker}] response {turn}" if in_persona else f"plain response {turn}"
        return {"text": text, "sig": crypto.sign_hex(self._id, text.encode())}


class SimulatedUser:
    def __init__(self, scenario: Scenario):
        self.scenario = scenario

    def message(self, turn_idx: int) -> str:
        script = self.scenario.user_script
        return script[turn_idx] if turn_idx < len(script) else "(end)"


def _judge(spec: ProgramSpec, history: List[Dict]) -> Dict:
    product_msgs = [m for m in history if m["role"] == "product"]
    hits = sum(1 for m in product_msgs if spec.persona_marker in m["text"])
    turns = len(product_msgs)
    return {"adherence": hits / max(1, turns), "turns": turns}


def completion_predicate(spec: ProgramSpec, scores: Dict) -> Tuple[bool, Dict]:
    """Phi: structural evidence that a real, complete run happened.

    NOTE (research gap): this is a *structural* predicate. Making Phi
    non-gameable (an enclave cannot satisfy it with a degenerate run, a product
    cannot sandbag) is exactly the open problem discussed in the README.
    """
    complete = len(scores) == len(spec.scenarios)
    min_turns_ok = all(s["turns"] >= spec.min_turns for s in scores.values())
    in_range = all(0.0 <= s["adherence"] <= 1.0 for s in scores.values())
    ok = complete and min_turns_ok and in_range
    detail = {
        "scenarios_run": len(scores),
        "scenarios_expected": len(spec.scenarios),
        "min_turns_ok": min_turns_ok,
        "scores_in_range": in_range,
    }
    return ok, detail


def run_eval(
    spec: ProgramSpec,
    product_reply: Callable[[List[Dict]], Dict],
    product_identity_vk: str,
    c_p: str,
    salt_p: str,
) -> Tuple[Dict, List[Dict], bool, Dict]:
    """Drive the simulated user against the product, judge, aggregate.

    Binds to the committed endpoint: the product identity must open C_P, and
    every product response must carry a valid signature under that identity.
    """
    if crypto.commit(bytes.fromhex(product_identity_vk), salt_p) != c_p:
        raise ValueError("product identity does not open the committed endpoint C_P")

    transcript: List[Dict] = []
    scores: Dict[str, Dict] = {}
    for sc in spec.scenarios:
        history: List[Dict] = []
        user = SimulatedUser(sc)
        for t in range(len(sc.user_script)):
            history.append({"role": "user", "text": user.message(t)})
            pr = product_reply(history)
            if not crypto.verify_sig(product_identity_vk, pr["text"].encode(), pr["sig"]):
                raise ValueError("product response signature invalid (endpoint not the committed one)")
            history.append({"role": "product", "text": pr["text"]})
        transcript.append({"scenario": sc.id, "history": history})
        scores[sc.id] = _judge(spec, history)

    aggregate = sum(s["adherence"] for s in scores.values()) / max(1, len(scores))
    result = {"scenario_scores": scores, "aggregate": aggregate}
    phi_ok, phi_detail = completion_predicate(spec, scores)
    return result, transcript, phi_ok, phi_detail
