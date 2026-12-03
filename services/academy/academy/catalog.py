"""Lab catalogue: loads and validates labs/<id>/lab-manifest.yaml and walkthrough.md."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

REQUIRED_KEYS = (
    "id", "number", "code", "title", "category", "difficulty", "summary", "objective", "application",
    "execution", "cwe", "learning_objectives", "prerequisites", "completion", "reset", "secure_implementation",
    "code", "source_to_sink", "root_cause", "remediation", "hints", "regression_test",
)
REQUIRED_NESTED = {
    "application": ("feature", "route", "endpoint", "method", "vulnerable_parameter", "other_parameters",
                    "accounts"),
    "execution": ("worker", "image", "engine", "engine_version", "runtime", "sandbox"),
    "cwe": ("primary", "related"),
    "completion": ("type", "operation", "condition", "evidence", "submit"),
    "reset": ("procedure", "web_datasets"),
    "secure_implementation": ("reference", "summary"),
    "code": ("vulnerable", "secure"),
}

CATEGORIES = {
    "basic": ("Basic SSTI", "Expression evaluation, syntax and engine identification."),
    "context": ("Template context", "What the objects handed to a template expose."),
    "blind": ("Blind SSTI", "Evaluation without output: conditions, timing and side effects."),
    "advanced": ("Advanced SSTI", "Object access, restricted environments and sandbox escapes."),
    "expression": ("Expression evaluation", "Business rules evaluated as Python, JavaScript, PHP or Java."),
    "scripting": ("Scripting interfaces", "Automation features that run user-written scripts."),
    "rest-api": ("REST API", "The same flaws reached through NexaFlow's REST API: typed JSON, content types, versions, "
                             "fields, cursors, batches and method override."),
    "soap-api": ("SOAP API", "The same flaws reached through NexaFlow's legacy SOAP services."),
    "graphql-api": ("GraphQL API", "The same flaws reached through NexaFlow's GraphQL endpoints."),
}
CATEGORY_ORDER = list(CATEGORIES)
# API labs: the category names the API, the manifest's `technique` names the injection category it teaches.
API_CATEGORIES = {"rest-api": "rest", "soap-api": "soap", "graphql-api": "graphql"}
API_NAMES = {"rest": "REST API", "soap": "SOAP API", "graphql": "GraphQL API"}
TECHNIQUES = ("basic", "context", "blind", "advanced", "expression", "scripting")
DIFFICULTIES = ("beginner", "intermediate", "advanced", "very-hard", "insane")
DIFFICULTY_LABELS = {"beginner": "Beginner", "intermediate": "Intermediate", "advanced": "Advanced",
                     "very-hard": "Very Hard", "insane": "Insane"}
COMPLETION_TYPES = ("designated-value", "context-disclosure", "node-token", "node-token-event",
                    "submitted-secret", "timing")
COMPLETION_LABELS = {
    "designated-value": "A value only the server could compute appears in the response",
    "context-disclosure": "A secret held by a template-context object appears in the output",
    "node-token": "The worker's private node token is read and returned",
    "node-token-event": "The node token appears in a run triggered by the business event",
    "submitted-secret": "The value you extracted blind is submitted and checked",
    "timing": "A measured, bounded delay in the server's processing",
}
SUBMIT_KINDS = ("none", "engine", "secret")
ENGINE_CHOICES = ("Jinja2", "Twig", "FreeMarker", "Django Templates", "Mako", "Smarty", "Velocity", "ERB",
                  "Handlebars", "Thymeleaf")

# The seven published NexaFlow accounts (synthetic): username -> NexaFlow role, role title.
ACCOUNTS = {
    "marcus.lindqvist": ("finance", "Finance manager"),
    "tom.becker": ("designer", "Document designer"),
    "leo.martins": ("analyst", "Reporting analyst"),
    "priya.raman": ("operations", "Operations lead"),
    "aisha.khan": ("support", "Customer success agent"),
    "elena.rossi": ("marketing", "Marketing manager"),
    "dana.okafor": ("admin", "Administrator"),
}
# What each account does in a multi-account lab.
ACCOUNT_NOTES = {
    "ci-js-automation-script": {
        "priya.raman": "Writes the automation and requests its activation",
        "dana.okafor": "Approves the automation (administrator)",
        "marcus.lindqvist": "Records the invoice payment that triggers it",
    },
}
_CODE_REF = re.compile(r"^[\w./-]+#[\w-]+$")


class ManifestError(ValueError):
    pass


@dataclass
class Lab:
    data: dict
    walkthrough_md: str
    path: Path

    def __getattr__(self, item):  # convenient template access: lab.title, lab.hints, ...
        try:
            return self.data[item]
        except KeyError as exc:
            raise AttributeError(item) from exc

    @property
    def lab_code(self) -> str:
        return str(self.data["code"])

    @property
    def source(self) -> dict:
        """The source references {vulnerable: path#region, secure: path#region}."""
        return _code_refs(self.data)

    @property
    def category_title(self) -> str:
        return CATEGORIES.get(self.data["category"], (self.data["category"], ""))[0]

    @property
    def technique_title(self) -> str | None:
        """API labs: the injection category the lab teaches (shown as a second category badge)."""
        technique = self.data.get("technique")
        return CATEGORIES[technique][0] if technique in TECHNIQUES else None

    @property
    def api_title(self) -> str | None:
        return API_NAMES.get(self.data.get("api") or "")

    @property
    def entry_point(self) -> str | None:
        return self.data["application"].get("entry_point")

    @property
    def worker(self) -> str:
        return self.data["execution"]["worker"]

    @property
    def engine(self) -> str:
        return self.data["execution"]["engine"]

    @property
    def start_path(self) -> str:
        app = self.data["application"]
        return app.get("start_path") or "/dashboard"

    @property
    def submit_kind(self) -> str:
        return self.data["completion"].get("submit") or "none"

    @property
    def account_rows(self) -> list[dict]:
        rows = []
        notes = ACCOUNT_NOTES.get(self.data["id"], {})
        for index, username in enumerate(self.data["application"]["accounts"]):
            role, title = ACCOUNTS.get(username, ("user", "NexaFlow user"))
            if username in notes:
                note = notes[username]
            elif index == 0:
                note = f"You: {title}"
            else:
                note = title
            rows.append({"username": username, "role": role, "note": note})
        return rows


def validate_manifest(data: dict, source: str = "manifest") -> None:
    if not isinstance(data, dict):
        raise ManifestError(f"{source}: not a mapping")
    missing = [key for key in REQUIRED_KEYS if key not in data]
    if missing:
        raise ManifestError(f"{source}: missing keys {missing}")
    for section, keys in REQUIRED_NESTED.items():
        value = data[section] if section != "code" else _code_refs(data)
        if not isinstance(value, dict):
            raise ManifestError(f"{source}: {section} must be a mapping")
        absent = [key for key in keys if key not in value]
        if absent:
            raise ManifestError(f"{source}: {section} missing {absent}")
    if data["category"] not in CATEGORIES:
        raise ManifestError(f"{source}: unknown category {data['category']!r}")
    _validate_api(data, source)
    if data["difficulty"] not in DIFFICULTIES:
        raise ManifestError(f"{source}: unknown difficulty {data['difficulty']!r}")
    if data["completion"]["type"] not in COMPLETION_TYPES:
        raise ManifestError(f"{source}: unknown completion type {data['completion']['type']!r}")
    if (data["completion"].get("submit") or "none") not in SUBMIT_KINDS:
        raise ManifestError(f"{source}: unknown completion.submit {data['completion']['submit']!r}")
    if not str(data["cwe"]["primary"]).startswith("CWE-"):
        raise ManifestError(f"{source}: cwe.primary must look like CWE-1336")
    if data["cwe"]["primary"] == "CWE-78" or "CWE-78" in [str(c) for c in data["cwe"]["related"] or []]:
        raise ManifestError(f"{source}: CWE-78 is reserved for OS command injection, which no lab here uses")
    for key in ("hints", "learning_objectives", "prerequisites", "source_to_sink", "remediation"):
        if not isinstance(data[key], list) or not data[key]:
            raise ManifestError(f"{source}: {key} must be a non-empty list")
    if len(data["hints"]) < 3:
        raise ManifestError(f"{source}: at least three hints are required")
    accounts = data["application"]["accounts"]
    if not isinstance(accounts, list) or not accounts:
        raise ManifestError(f"{source}: application.accounts must be a non-empty list")
    unknown = [a for a in accounts if a not in ACCOUNTS]
    if unknown:
        raise ManifestError(f"{source}: unknown accounts {unknown}")
    for kind in ("vulnerable", "secure"):
        ref = str(_code_refs(data)[kind])
        if not _CODE_REF.match(ref):
            raise ManifestError(f"{source}: code.{kind} must look like path/to/file#region")


def _validate_api(data: dict, source: str) -> None:
    """API labs name their API (`api`), the injection category they teach (`technique`) and the API's entry
    point (`application.entry_point`). Other labs carry none of these."""
    api_kind = API_CATEGORIES.get(data["category"])
    if api_kind is None:
        for key in ("api", "technique"):
            if key in data:
                raise ManifestError(f"{source}: {key} is only for API labs (category rest-api, soap-api or graphql-api)")
        return
    if data.get("api") != api_kind:
        raise ManifestError(f"{source}: a {data['category']} lab needs api: {api_kind}")
    if data.get("technique") not in TECHNIQUES:
        raise ManifestError(f"{source}: technique must be one of {', '.join(TECHNIQUES)}")
    entry = data["application"].get("entry_point")
    if not isinstance(entry, str) or not entry.strip():
        raise ManifestError(f"{source}: application.entry_point is required for API labs")


def _code_refs(data: dict) -> dict:
    """The source references (`code: {vulnerable: path#region, secure: path#region}`)."""
    refs = data.get("code_refs")
    if isinstance(refs, dict):
        return refs
    code = data.get("code")
    return code if isinstance(code, dict) else {}


class Catalog:
    def __init__(self, labs_dir: Path):
        self.labs_dir = Path(labs_dir)
        self.labs: list[Lab] = []
        self.by_id: dict[str, Lab] = {}
        self.reload()

    def reload(self) -> None:
        labs: list[Lab] = []
        if self.labs_dir.is_dir():
            for manifest in sorted(self.labs_dir.glob("*/lab-manifest.yaml")):
                data = load_manifest_file(manifest)
                walkthrough = manifest.parent / str(data.get("walkthrough") or "walkthrough.md")
                text = walkthrough.read_text(encoding="utf-8") if walkthrough.is_file() else ""
                labs.append(Lab(data=data, walkthrough_md=text, path=manifest.parent))
        labs.sort(key=lambda lab: lab.data["number"])
        self.labs = labs
        self.by_id = {lab.data["id"]: lab for lab in labs}

    def get(self, lab_id: str) -> Lab | None:
        return self.by_id.get(lab_id)

    def workers(self) -> list[str]:
        return [lab.worker for lab in self.labs]

    def engines(self) -> list[str]:
        seen: list[str] = []
        for lab in self.labs:
            if lab.engine not in seen:
                seen.append(lab.engine)
        return seen


_LAB_CODE_LINE = re.compile(r"""^code:\s*["']?([A-Z]+-\d+)["']?\s*$""", re.M)


def load_manifest_file(manifest: Path) -> dict:
    """Parse a manifest. The documented layout uses `code` twice (the lab code `code: SSTI-01` and the source
    references `code: {vulnerable, secure}`); YAML keeps only the last one, so the lab code is read from its
    own line, and the references are kept under `code_refs`. `lab_code:` is accepted as well."""
    text = manifest.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ManifestError(f"{manifest}: not a mapping")
    code = data.get("code")
    match = _LAB_CODE_LINE.search(text)
    lab_code = data.get("lab_code") or (match.group(1) if match else None) or (code if isinstance(code, str) else None)
    refs = code if isinstance(code, dict) else (data.get("code_refs") or data.get("source_code") or {})
    data["code"] = lab_code or f"LAB {int(data.get('number', 0)):02d}"
    data["code_refs"] = refs
    validate_manifest(data, str(manifest))
    if data["id"] != manifest.parent.name:
        raise ManifestError(f"{manifest}: id {data['id']!r} does not match its folder name")
    return data
