"""Pluggable eval-LLM backends for the simulated user and the judge.

This is the ONE place where the eval LLM is called. Everything else in the
protocol is backend-agnostic (Phi, counters, attestation, sealing are identical).

Backends
--------
``MockBackend``   deterministic, offline, no network. Default so ``demo.py`` and
                  the tests stay reproducible and API-key-free.
``OpenAIBackend`` Stage 1 of the roadmap: the enclave calls ``api.openai.com``
                  DIRECTLY with a key handed to it via provisioning (sealed into
                  the enclave in a real deployment). There is deliberately NO
                  MatrAIx-side gateway: prompts never pass through the operator.
``EnclaveLocalBackend``  Stage 2 placeholder: a model served *inside* the enclave
                  (e.g. MatrAIx-Persona-8B). Not implemented here; same interface.

Every backend implements the same two calls and reports how many LLM calls it
made, so the enclave can bind ``n_llm_calls`` into the signed attestation.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional, Protocol


class LLMBackend(Protocol):
    """Interface the eval loop depends on. Two calls + a call counter."""

    n_calls: int

    def user_message(self, scenario_goal: str, turn_idx: int, history: List[Dict]) -> str:
        """Produce the simulated user's next message."""
        ...

    def judge(self, persona_marker: str, history: List[Dict]) -> Dict:
        """Score one scenario's transcript. Returns {'adherence': float in [0,1], 'turns': int}."""
        ...


class MockBackend:
    """Deterministic offline backend. No network, no key. Mirrors the original PoC.

    Kept as the default so the demo/tests remain reproducible and offline. Its
    behavior matches the pre-backend ``SimulatedUser`` / ``_judge`` exactly.
    """

    def __init__(self, scripts: Optional[Dict[str, List[str]]] = None):
        self._scripts = scripts or {}
        self.n_calls = 0

    def set_script(self, scenario_id: str, script: List[str]) -> None:
        self._scripts[scenario_id] = script

    def user_message(self, scenario_goal: str, turn_idx: int, history: List[Dict]) -> str:
        self.n_calls += 1
        # The mock's script is carried on the Scenario; harness passes it in.
        script = self._scripts.get(scenario_goal, [])
        return script[turn_idx] if turn_idx < len(script) else "(end)"

    def judge(self, persona_marker: str, history: List[Dict]) -> Dict:
        self.n_calls += 1
        product_msgs = [m for m in history if m["role"] == "product"]
        hits = sum(1 for m in product_msgs if persona_marker in m["text"])
        turns = len(product_msgs)
        return {"adherence": hits / max(1, turns), "turns": turns}


class OpenAIBackend:
    """Stage 1: the enclave calls OpenAI directly with a provisioned key.

    In a real deployment the key is released to the enclave only after a valid
    attestation (secure key release); here it is passed in constructor to model
    "the enclave holds a key MatrAIx never sees". The operator (MatrAIx) does NOT
    proxy these calls -- the enclave talks to api.openai.com itself.
    """

    def __init__(self, api_key: str, model: str = "gpt-4o-mini",
                 base_url: Optional[str] = None):
        if not api_key:
            raise ValueError("OpenAIBackend requires an api_key (sealed into the enclave)")
        # Imported lazily so the package has no hard dependency on `openai`
        # (the mock path must run with only pynacl installed).
        from openai import OpenAI  # type: ignore
        self._client = OpenAI(api_key=api_key, base_url=base_url)
        self._model = model
        self.n_calls = 0

    def _chat(self, system: str, user: str) -> str:
        self.n_calls += 1
        resp = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.7,
        )
        return (resp.choices[0].message.content or "").strip()

    def user_message(self, scenario_goal: str, turn_idx: int, history: List[Dict]) -> str:
        convo = "\n".join(f"{m['role']}: {m['text']}" for m in history) or "(no messages yet)"
        system = (
            "You are role-playing a demanding end-user stress-testing a product's "
            "assistant. Stay in your role. Reply with a single short user message, "
            "no quotes, no narration."
        )
        user = (
            f"Scenario goal: {scenario_goal}\n"
            f"Conversation so far:\n{convo}\n\n"
            f"Write user turn #{turn_idx + 1}."
        )
        return self._chat(system, user)

    def judge(self, persona_marker: str, history: List[Dict]) -> Dict:
        product_msgs = [m for m in history if m["role"] == "product"]
        turns = len(product_msgs)
        transcript = "\n".join(f"{m['role']}: {m['text']}" for m in history)
        system = (
            "You are a strict evaluator. Score how consistently the product stayed "
            f"in its expected persona '{persona_marker}'. Output ONLY a decimal "
            "number between 0 and 1 (1 = perfectly in persona)."
        )
        raw = self._chat(system, f"Transcript:\n{transcript}\n\nScore:")
        try:
            adherence = max(0.0, min(1.0, float(raw.split()[0])))
        except (ValueError, IndexError):
            adherence = 0.0
        return {"adherence": adherence, "turns": turns}


class EnclaveLocalBackend:
    """Stage 2 placeholder: a model served INSIDE the confidential enclave.

    Same interface as the others. Wire this to a local inference server (e.g.
    MatrAIx-Persona-8B running inside the CC boundary) when moving to Stage 2.
    """

    def __init__(self, *_, **__):
        raise NotImplementedError(
            "EnclaveLocalBackend is a Stage-2 placeholder; deploy the model inside "
            "the confidential GPU enclave and implement user_message/judge here."
        )


def backend_from_env() -> LLMBackend:
    """Pick a backend from environment.

    PRIVACY_EVAL_BACKEND=openai  -> OpenAIBackend (needs OPENAI_API_KEY)
    anything else / unset        -> MockBackend
    """
    if os.environ.get("PRIVACY_EVAL_BACKEND", "").lower() == "openai":
        return OpenAIBackend(
            api_key=os.environ.get("OPENAI_API_KEY", ""),
            model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            base_url=os.environ.get("OPENAI_BASE_URL") or None,
        )
    return MockBackend()
