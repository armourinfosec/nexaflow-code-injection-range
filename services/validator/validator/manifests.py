"""Loads the parts of labs/<id>/lab-manifest.yaml the validator needs."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

COMPLETION_TYPES = ("designated-value", "context-disclosure", "node-token", "node-token-event",
                    "submitted-secret", "timing")
SUBMIT_KINDS = ("none", "engine", "secret")
EXPECTED_ENGINE = "twig"           # SSTI-02: the engine behind the email preview
DEFAULT_TIMING_THRESHOLD_MS = 4000
TIMING_CEILING_MS = 14000


class ManifestError(ValueError):
    pass


@dataclass(frozen=True)
class LabSpec:
    lab_id: str
    number: int
    code: str
    worker: str
    completion_type: str
    operation: str
    submit: str
    threshold_ms: int
    web_datasets: tuple

    @property
    def uses_operands(self) -> bool:
        return self.completion_type == "designated-value"


def parse_manifest(data: dict, source: str = "manifest") -> LabSpec:
    if not isinstance(data, dict):
        raise ManifestError(f"{source}: not a mapping")
    try:
        completion = data["completion"]
        lab = LabSpec(
            lab_id=str(data["id"]),
            number=int(data["number"]),
            code=_lab_code(data),
            worker=str(data["execution"]["worker"]),
            completion_type=str(completion["type"]),
            operation=str(completion.get("operation") or ""),
            submit=str(completion.get("submit") or "none"),
            threshold_ms=int(completion.get("threshold_ms") or DEFAULT_TIMING_THRESHOLD_MS),
            web_datasets=tuple(str(d) for d in ((data.get("reset") or {}).get("web_datasets") or [])),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ManifestError(f"{source}: missing or invalid field ({exc})") from None
    if lab.completion_type not in COMPLETION_TYPES:
        raise ManifestError(f"{source}: unknown completion type {lab.completion_type!r}")
    if lab.submit not in SUBMIT_KINDS:
        raise ManifestError(f"{source}: unknown completion.submit {lab.submit!r}")
    if not lab.operation:
        raise ManifestError(f"{source}: completion.operation is required")
    return lab


_LAB_CODE_LINE = re.compile(r"""^code:\s*["']?([A-Z]+-\d+)["']?\s*$""", re.M)


def _lab_code(data: dict) -> str:
    code = data.get("lab_code") or data.get("code")
    return code if isinstance(code, str) else f"LAB {int(data.get('number', 0)):02d}"


def load_labs(labs_dir: Path) -> list[LabSpec]:
    labs: list[LabSpec] = []
    labs_dir = Path(labs_dir)
    if not labs_dir.is_dir():
        return labs
    for manifest in sorted(labs_dir.glob("*/lab-manifest.yaml")):
        text = manifest.read_text(encoding="utf-8")
        data = yaml.safe_load(text)
        match = _LAB_CODE_LINE.search(text)
        if isinstance(data, dict) and match and not isinstance(data.get("lab_code"), str):
            data["lab_code"] = match.group(1)   # the documented layout reuses `code` for the source refs
        lab = parse_manifest(data, str(manifest))
        if lab.lab_id != manifest.parent.name:
            raise ManifestError(f"{manifest}: id {lab.lab_id!r} does not match its folder")
        labs.append(lab)
    labs.sort(key=lambda lab: lab.number)
    workers = [lab.worker for lab in labs]
    if len(set(workers)) != len(workers):
        raise ManifestError("two labs share a worker; every lab needs its own worker container")
    return labs
