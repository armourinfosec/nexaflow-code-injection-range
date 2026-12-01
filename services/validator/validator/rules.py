"""Completion rules: decide from an observed NexaFlow ↔ worker exchange whether a lab objective was met.

The rules look at what the server *did* (a value it computed, a secret it disclosed, how long it took,
which trigger ran it). They never look at the payload the learner typed, except to make sure a value
was not simply typed in (a value that appears in an input does not count).
"""
from __future__ import annotations

import hmac
import json
import secrets
import string
from dataclasses import dataclass

from .manifests import EXPECTED_ENGINE, TIMING_CEILING_MS, LabSpec

RELAY_ALPHABET = string.ascii_lowercase + string.digits


# ---------------------------------------------------------------------------- challenge values
def new_challenge(lab: LabSpec) -> dict:
    """Fresh per-reset values. Everything here stays inside the validator, except the seed sent to
    the lab's own worker and the operands of designated-value labs (shown to the learner)."""
    challenge: dict = {"node_token": secrets.token_hex(16), "values": {}}
    if lab.completion_type == "designated-value":
        challenge["operands"] = [1000 + secrets.randbelow(9000), 1000 + secrets.randbelow(9000)]
    elif lab.completion_type == "context-disclosure":
        challenge["values"]["erp_api_key"] = "erp-" + secrets.token_hex(12)
    elif lab.completion_type == "submitted-secret":
        challenge["values"]["relay_password"] = "".join(secrets.choice(RELAY_ALPHABET) for _ in range(8))
    return challenge


def worker_seed(challenge: dict) -> dict:
    return {"node_token": challenge["node_token"], "values": dict(challenge.get("values") or {})}


def public_challenge(lab: LabSpec, challenge: dict | None) -> dict:
    """What the learner may see. Never a secret."""
    if challenge and lab.completion_type == "designated-value" and challenge.get("operands"):
        a, b = challenge["operands"]
        return {"operands": [a, b]}
    return {}


# ---------------------------------------------------------------------------- observations
@dataclass
class Observation:
    worker: str
    operation: str
    trigger: str
    actor: str
    request_ref: str
    worker_mode: str
    worker_status: str
    elapsed_ms: int
    inputs: dict
    output_text: str

    @classmethod
    def from_json(cls, body: dict) -> "Observation":
        if not isinstance(body, dict):
            raise ValueError("observation must be an object")
        inputs = body.get("inputs")
        if inputs is None:
            inputs = {}
        if not isinstance(inputs, dict):
            raise ValueError("inputs must be an object")
        try:
            elapsed = int(float(body.get("elapsed_ms") or 0))
        except (TypeError, ValueError):
            raise ValueError("elapsed_ms must be a number") from None
        output = body.get("output_text")
        if output is None:
            output = ""
        if not isinstance(output, str):
            output = json.dumps(output)
        return cls(
            worker=str(body.get("worker") or ""),
            operation=str(body.get("operation") or ""),
            trigger=str(body.get("trigger") or "interactive"),
            actor=str(body.get("actor") or "")[:64],
            request_ref=str(body.get("request_ref") or "")[:64],
            worker_mode=str(body.get("worker_mode") or ""),
            worker_status=str(body.get("worker_status") or ""),
            elapsed_ms=max(0, elapsed),
            inputs={str(k): _as_text(v) for k, v in inputs.items()},
            output_text=output[:65536],
        )


def _as_text(value) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return json.dumps(value, sort_keys=True)


def appears_in_inputs(value: str, inputs: dict) -> bool:
    """True when the learner could simply have typed `value`: it is inside one input, or inside all
    inputs joined together."""
    if not value:
        return False
    texts = [str(v) for v in inputs.values()]
    return any(value in text for text in texts) or value in "".join(texts)


def disclosed(value: str, obs: Observation) -> bool:
    return bool(value) and value in obs.output_text and not appears_in_inputs(value, obs.inputs)


@dataclass
class Verdict:
    outcome: str          # solved | progress | no-effect | blocked | ignored
    summary: str
    solved: bool = False
    designated: bool = False


def evaluate(lab: LabSpec, challenge: dict, obs: Observation, validator_mode: str,
             engine_ok: bool = False) -> Verdict:
    """Evaluate one observation for `lab` (the caller has matched obs.worker to lab.worker)."""
    if obs.worker_mode != "vulnerable" or validator_mode != "vulnerable":
        return Verdict("blocked", f"{obs.operation} ran against the secure build; completion is not recorded")
    if lab.operation and obs.operation != lab.operation:
        return Verdict("no-effect", f"{obs.operation} is not the operation this lab checks")

    kind = lab.completion_type
    if kind == "designated-value":
        a, b = challenge["operands"]
        product = str(a * b)
        if not disclosed(product, obs):
            return Verdict("no-effect", f"{obs.operation} response did not contain a server-computed {a} × {b}")
        summary = f"The server computed {a} × {b} = {product} in the {obs.operation} response"
        if lab.submit == "engine" and not engine_ok:
            return Verdict("progress", summary + "; now name the template engine on the dashboard",
                           designated=True)
        return Verdict("solved", summary, solved=True, designated=True)

    if kind == "context-disclosure":
        key = (challenge.get("values") or {}).get("erp_api_key", "")
        if disclosed(key, obs):
            return Verdict("solved", f"The {obs.operation} output disclosed the ERP integration key held in the "
                                     "template context", solved=True)
        return Verdict("no-effect", f"{obs.operation} output did not contain the integration key")

    if kind in ("node-token", "node-token-event"):
        if kind == "node-token-event" and obs.trigger != "event":
            if disclosed(challenge["node_token"], obs):
                return Verdict("no-effect", f"The node token appeared in a {obs.trigger} run; only a run "
                                            "triggered by the business event counts")
            return Verdict("no-effect", f"{obs.operation} ({obs.trigger}) did not meet the objective")
        if disclosed(challenge["node_token"], obs):
            via = " in a run triggered by an invoice payment" if kind == "node-token-event" else ""
            return Verdict("solved", f"The rendering node's private token was read and returned by "
                                     f"{obs.operation}{via}", solved=True)
        return Verdict("no-effect", f"{obs.operation} output did not contain the node token")

    if kind == "submitted-secret":
        return Verdict("no-effect", f"{obs.operation} observed in the vulnerable build; submit the value you "
                                    "extracted on the dashboard")

    if kind == "timing":
        if obs.trigger != "queue":
            return Verdict("no-effect", f"{obs.operation} was not run by the export queue")
        if obs.worker_status != "ok":
            return Verdict("no-effect", f"The export did not finish normally ({obs.worker_status})")
        if lab.threshold_ms <= obs.elapsed_ms <= TIMING_CEILING_MS:
            return Verdict("solved", f"An export took {obs.elapsed_ms / 1000:.1f} s to render "
                                     f"(threshold {lab.threshold_ms / 1000:.0f} s): the document body was "
                                     "evaluated on the server", solved=True)
        return Verdict("no-effect", f"Export rendered in {obs.elapsed_ms / 1000:.2f} s")

    return Verdict("ignored", "unknown completion type")


def engine_answer_ok(answer: str) -> bool:
    normalized = " ".join(str(answer or "").lower().replace("-", " ").split())
    return normalized in (EXPECTED_ENGINE, "twig 3", "twig3", "twig (php)", "twig php")


def secret_matches(submitted: str, expected: str) -> bool:
    submitted = str(submitted or "").strip()
    return bool(expected) and hmac.compare_digest(submitted.encode(), expected.encode())
