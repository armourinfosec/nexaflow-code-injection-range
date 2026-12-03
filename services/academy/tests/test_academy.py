"""Academy tests: catalogue and manifests, shared layout and themes, brand, lab actions, live status.

Run inside the image with the network disabled:
    docker run --rm --network none nexaflow-codeinj-range/academy:1.0 python -m pytest -q /srv/academy/tests
"""
from __future__ import annotations

import hashlib
import html
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from academy import create_app, mdrender  # noqa: E402
from academy.catalog import (API_CATEGORIES, DIFFICULTIES, DIFFICULTY_LABELS, Catalog, ManifestError,  # noqa: E402
                             load_manifest_file, validate_manifest)
from academy.clients import ServiceError  # noqa: E402
from academy.codeview import extract_region, render_region  # noqa: E402
from academy.config import load_settings  # noqa: E402

FIXTURES = HERE / "fixtures"
ACADEMY_PKG = HERE.parent / "academy"

# The user's answers: Beginner 2, Intermediate 5, Advanced 6, then the REST API labs (3, 3, 3), the SOAP API
# labs (3, 3, 2) and the GraphQL API labs (2, 3, 3).
EXPECTED = {
    "ssti-basic-invoice-note": ("SSTI-01", 1, "beginner"),
    "ssti-basic-email-preview": ("SSTI-02", 2, "beginner"),
    "ssti-context-report-layout": ("SSTI-03", 3, "intermediate"),
    "ssti-blind-workflow-notification": ("SSTI-04", 4, "intermediate"),
    "ssti-blind-document-export": ("SSTI-05", 5, "intermediate"),
    "ssti-adv-contract-layout": ("SSTI-06", 6, "advanced"),
    "ssti-adv-sandboxed-campaign": ("SSTI-07", 7, "advanced"),
    "ssti-adv-support-macros": ("SSTI-08", 8, "advanced"),
    "ci-python-pricing-rule": ("CI-01", 9, "advanced"),
    "ci-js-validation-rule": ("CI-02", 10, "intermediate"),
    "ci-php-report-formula": ("CI-03", 11, "intermediate"),
    "ci-java-approval-condition": ("CI-04", 12, "advanced"),
    "ci-js-automation-script": ("CI-05", 13, "advanced"),
    "api-rest-quote-notes": ("REST-01", 14, "beginner"),
    "api-rest-partner-message": ("REST-02", 15, "beginner"),
    "api-rest-legacy-statement": ("REST-03", 16, "beginner"),
    "api-rest-report-fields": ("REST-04", 17, "intermediate"),
    "api-rest-batch-notify": ("REST-05", 18, "intermediate"),
    "api-rest-ledger-cursor": ("REST-06", 19, "intermediate"),
    "api-rest-receipt-override": ("REST-07", 20, "advanced"),
    "api-rest-internal-rules": ("REST-08", 21, "advanced"),
    "api-rest-webhook-transform": ("REST-09", 22, "advanced"),
    "api-soap-letter-closing": ("SOAP-01", 23, "beginner"),
    "api-soap-email-action": ("SOAP-02", 24, "beginner"),
    "api-soap-statement-12": ("SOAP-03", 25, "beginner"),
    "api-soap-template-faults": ("SOAP-04", 26, "intermediate"),
    "api-soap-report-namespace": ("SOAP-05", 27, "intermediate"),
    "api-soap-rating-charrefs": ("SOAP-06", 28, "intermediate"),
    "api-soap-clause-wsse": ("SOAP-07", 29, "advanced"),
    "api-soap-transform-steps": ("SOAP-08", 30, "advanced"),
    "api-gql-report-title": ("GQL-01", 31, "beginner"),
    "api-gql-template-fragment": ("GQL-02", 32, "beginner"),
    "api-gql-alias-oracle": ("GQL-03", 33, "intermediate"),
    "api-gql-partner-suggestions": ("GQL-04", 34, "intermediate"),
    "api-gql-column-input": ("GQL-05", 35, "intermediate"),
    "api-gql-nested-layout": ("GQL-06", 36, "advanced"),
    "api-gql-approval-mutation": ("GQL-07", 37, "advanced"),
    "api-gql-transform-scalar": ("GQL-08", 38, "advanced"),
    # PLAN.md section 11.2: the Very Hard and Insane REST API labs.
    "api-rest-vh-legacy-dialect": ("REST-VH-01", 39, "very-hard"),
    "api-rest-vh-status-oracle": ("REST-VH-02", 40, "very-hard"),
    "api-rest-vh-routing-reflection": ("REST-VH-03", 41, "very-hard"),
    "api-rest-vh-automation-import": ("REST-VH-04", 42, "very-hard"),
    "api-rest-ins-partner-pricing": ("REST-INS-01", 43, "insane"),
    "api-rest-ins-signed-exports": ("REST-INS-02", 44, "insane"),
    "api-rest-ins-ledger-session": ("REST-INS-03", 45, "insane"),
    "api-rest-ins-signed-automation": ("REST-INS-04", 46, "insane"),
    # PLAN.md section 11.2: the Very Hard and Insane SOAP API labs.
    "api-soap-vh-mtom-cover-note": ("SOAP-VH-01", 47, "very-hard"),
    "api-soap-vh-utf16-footer": ("SOAP-VH-02", 48, "very-hard"),
    "api-soap-vh-digest-timing": ("SOAP-VH-03", 49, "very-hard"),
    "api-soap-vh-rating-nfkc": ("SOAP-VH-04", 50, "very-hard"),
    "api-soap-ins-countersigned": ("SOAP-INS-01", 51, "insane"),
    "api-soap-ins-approval-bridge": ("SOAP-INS-02", 52, "insane"),
    "api-soap-ins-rate-cards": ("SOAP-INS-03", 53, "insane"),
    "api-soap-ins-partner-triggers": ("SOAP-INS-04", 54, "insane"),
    "api-gql-vh-square-syntax": ("GQL-VH-01", 55, "very-hard"),
    "api-gql-vh-batched-oracle": ("GQL-VH-02", 56, "very-hard"),
    "api-gql-vh-literal-escapes": ("GQL-VH-03", 57, "very-hard"),
    "api-gql-vh-theme-snippets": ("GQL-VH-04", 58, "very-hard"),
    "api-gql-ins-shared-dashboards": ("GQL-INS-01", 59, "insane"),
    "api-gql-ins-helpdesk-integration": ("GQL-INS-02", 60, "insane"),
    "api-gql-ins-inbound-events": ("GQL-INS-03", 61, "insane"),
    "api-gql-ins-delegated-routing": ("GQL-INS-04", 62, "insane"),
}
# PLAN.md section 10.2: the technique (an existing category) each REST API lab teaches.
EXPECTED_TECHNIQUES = {
    "REST-01": "basic", "REST-02": "basic", "REST-03": "basic", "REST-04": "context", "REST-05": "blind",
    "REST-06": "expression", "REST-07": "advanced", "REST-08": "expression", "REST-09": "scripting",
    "REST-VH-01": "basic", "REST-VH-02": "blind", "REST-VH-03": "expression", "REST-VH-04": "scripting",
    "REST-INS-01": "expression", "REST-INS-02": "advanced", "REST-INS-03": "expression", "REST-INS-04": "scripting",
}
# PLAN.md section 11.4: every technique an Insane lab's chain uses (the key step's technique last).
EXPECTED_CHAIN_TECHNIQUES = {
    "REST-INS-01": ["context", "expression"], "REST-INS-02": ["blind", "advanced"],
    "REST-INS-03": ["context", "expression"], "REST-INS-04": ["blind", "scripting"],
    "SOAP-INS-01": ["blind", "advanced"], "SOAP-INS-02": ["context", "expression"],
    "SOAP-INS-03": ["blind", "expression"], "SOAP-INS-04": ["context", "scripting"],
    "GQL-INS-01": ["blind", "expression"], "GQL-INS-02": ["context", "advanced"],
    "GQL-INS-03": ["blind", "scripting"], "GQL-INS-04": ["blind", "expression"],
}
# PLAN.md section 10.3: the technique each SOAP API lab teaches, and the service its entry point names.
EXPECTED_SOAP = {
    "SOAP-01": ("basic", "DocumentService"), "SOAP-02": ("basic", "TemplateService"),
    "SOAP-03": ("basic", "DocumentService"), "SOAP-04": ("blind", "TemplateService"),
    "SOAP-05": ("context", "ReportService"), "SOAP-06": ("expression", "RatingService"),
    "SOAP-07": ("advanced", "ContractService"), "SOAP-08": ("scripting", "AutomationService"),
    # PLAN.md sections 11.3 and 11.4: the Very Hard labs use the version 2 services, the Insane labs the services
    # whose WSDL holds their way in.
    "SOAP-VH-01": ("basic", "v2/DocumentService"), "SOAP-VH-02": ("context", "v2/ReportService"),
    "SOAP-VH-03": ("blind", "v2/TemplateService"), "SOAP-VH-04": ("expression", "v2/RatingService"),
    "SOAP-INS-01": ("advanced", "ContractService"), "SOAP-INS-02": ("expression", "ApprovalService"),
    "SOAP-INS-03": ("expression", "RatingService"), "SOAP-INS-04": ("scripting", "AutomationService"),
}
# PLAN.md section 10.2: the technique each GraphQL API lab teaches, and the endpoint its entry point names.
EXPECTED_GQL = {
    "GQL-01": ("basic", "/graphql"), "GQL-02": ("basic", "/graphql"), "GQL-03": ("blind", "/graphql"),
    "GQL-04": ("context", "/graphql/partner"), "GQL-05": ("expression", "/graphql"),
    "GQL-06": ("advanced", "/graphql"), "GQL-07": ("expression", "/graphql"), "GQL-08": ("scripting", "/graphql"),
    # PLAN.md sections 11.3 and 11.4: the Very Hard and Insane GraphQL labs; GQL-VH-02 uses the notifications API.
    "GQL-VH-01": ("basic", "/graphql"), "GQL-VH-02": ("blind", "/graphql/notifications"),
    "GQL-VH-03": ("context", "/graphql"), "GQL-VH-04": ("advanced", "/graphql"),
    "GQL-INS-01": ("expression", "/graphql"), "GQL-INS-02": ("advanced", "/graphql"),
    "GQL-INS-03": ("scripting", "/graphql"), "GQL-INS-04": ("expression", "/graphql"),
}
# SHA-256 of the shared files in templates/ (they must be copied unchanged; checked in the image too).
SHARED_SHA256 = {
    "theme.js": "443aeeadded273b1423354d313604a8397be626fe6b0ea96abd7758477872afb",
    "brand/armour-infosec-on-dark-320.png": "c858b67ae695a13f9ccddf118b14d200fba6288a5b31fa4851037fb72d65822a",
    "brand/armour-infosec-shield-32.png": "61afef09126604281f5f6c8ec6664509dc75204077d96e71b345a0bda9db1be2",
    "brand/armour-infosec-shield-192.png": "2f1b6e6a5abbd967dd295373f2f1be8f5cc429423329004df544d22946590fbb",
}
SHARED_CSS_SHA256 = "681b5f38473207a95249ae240fc3c22694dc10376f6e610da6b096732e843e71"
SHARED_CSS_LENGTH = 13960

BRAND_LOGO = ('<img class="brand-logo" src="/static/brand/armour-infosec-on-dark-320.png" alt="Armour Infosec" '
              'width="157" height="24">')
SHIELD_LINKS = (
    '<link rel="icon" type="image/png" sizes="32x32" href="/static/brand/armour-infosec-shield-32.png">',
    '<link rel="icon" type="image/png" sizes="192x192" href="/static/brand/armour-infosec-shield-192.png">',
)
HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
FUNC_COLOUR = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(", re.I)
NAMED_COLOUR = re.compile(r"(?<![-\w])(?:white|black|red|green|blue|gray|grey|silver|orange|purple|yellow|"
                          r"transparent)(?![-\w])", re.I)


def real_labs_dir() -> Path | None:
    for candidate in (Path("/srv/labs"), HERE.parent.parent.parent / "labs"):
        if candidate.is_dir() and list(candidate.glob("*/lab-manifest.yaml")):
            return candidate
    return None


def real_sources_dir() -> Path | None:
    for candidate in (Path("/srv/sources"), HERE.parent.parent.parent):
        if (candidate / "services").is_dir():
            return candidate
    return None


class FakeValidator:
    def __init__(self, catalog: Catalog):
        self.online = True
        self.calls: list[tuple] = []
        self.states = {}
        for lab in catalog.labs:
            self.states[lab.id] = {
                "lab_id": lab.id, "worker": lab.worker, "mode": "vulnerable", "worker_online": True,
                "seeded": True, "solved": False, "solved_at": None, "evidence": [],
                "challenge": {"operands": [4817, 2903]} if lab.completion["type"] == "designated-value" else {},
                "submissions": {"kind": lab.submit_kind, "engine": False, "designated": False, "attempts": 0},
                "last_reset_at": "2026-12-01T10:00:00Z", "observations": 0,
                "activity": [{"at": "2026-12-01T10:01:00Z", "operation": lab.completion["operation"],
                              "mode": "vulnerable", "status": "ok", "elapsed_ms": 12, "outcome": "no-effect",
                              "summary": "x"}]}

    def _check(self):
        if not self.online:
            raise ServiceError("the validator is unreachable (connection refused)")

    def health(self):
        self._check()
        return {"ok": True}

    def labs(self):
        self._check()
        return list(self.states.values())

    def lab(self, lab_id):
        self._check()
        return dict(self.states[lab_id])

    def launch(self, lab_id):
        self._check()
        self.calls.append(("launch", lab_id))
        self.states[lab_id]["mode"] = "vulnerable"
        return self.states[lab_id]

    def set_mode(self, lab_id, mode):
        self._check()
        self.calls.append(("mode", lab_id, mode))
        self.states[lab_id]["mode"] = mode
        return self.states[lab_id]

    def reset(self, lab_id):
        self._check()
        self.calls.append(("reset", lab_id))
        self.states[lab_id]["solved"] = False
        return {**self.states[lab_id], "ok": True, "problems": []}

    def reset_all(self):
        self._check()
        self.calls.append(("reset-all",))
        return {"ok": True, "problems": [], "labs": list(self.states.values())}

    def submit(self, lab_id, body):
        self._check()
        self.calls.append(("submit", lab_id, body))
        ok = body.get("engine") == "Twig" or body.get("secret") == "k3y9a8b7"
        if ok:
            self.states[lab_id].update(solved=True, evidence=[{"at": "2026-12-01T10:05:00Z", "summary": "done"}])
        return {"accepted": ok, "message": "Correct." if ok else "Wrong.", "lab": self.states[lab_id]}

    def environment(self):
        self._check()
        return {"web": True, "workers": {s["worker"]: {"online": True, "mode": s["mode"], "seeded": True}
                                         for s in self.states.values()}}

    def worker_info(self, name):
        self._check()
        return {"worker": name, "runtime": "Python 3.12.8", "uid": 10001, "gid": 10001, "read_only_root": True,
                "cap_eff": "0000000000000000", "no_new_privs": True, "seccomp": "2", "pids_max": "64",
                "memory_max": "201326592", "cpu_max": "50000 100000", "docker_socket": False,
                "internet_reachable": False, "metadata_reachable": False, "host_reachable": False,
                "external_dns": False}


@pytest.fixture()
def env(tmp_path):
    from academy import views

    views._invalidate()
    settings = load_settings(database_path=tmp_path / "academy.db", labs_dir=FIXTURES / "labs",
                             sources_dir=FIXTURES / "sources", secret_key="test",
                             public_app_url="http://127.0.0.1:8580")
    catalog = Catalog(settings.labs_dir)
    validator = FakeValidator(catalog)
    app = create_app(settings, validator=validator)
    app.config["TESTING"] = True
    yield app, validator
    views._invalidate()


def _csrf(client, path="/"):
    html = client.get(path).get_data(as_text=True)
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if match:
        return match.group(1)
    with client.session_transaction() as sess:
        return sess["csrf_token"]


PAGES = ["/", "/labs/ssti-basic-invoice-note", "/labs/ssti-basic-email-preview",
         "/labs/ssti-blind-workflow-notification", "/labs/ci-js-automation-script", "/labs/api-rest-quote-notes",
         "/progress", "/accounts", "/environment", "/docs", "/no-such-page"]


# ---------------------------------------------------------------------------- manifests
def test_real_manifests_validate_with_the_agreed_difficulties():
    labs_dir = real_labs_dir()
    if labs_dir is None:
        pytest.skip("real lab manifests not present in this build")
    catalog = Catalog(labs_dir)
    assert len(catalog.labs) == 62
    assert [lab.number for lab in catalog.labs] == list(range(1, 63))
    assert {lab.id for lab in catalog.labs} == set(EXPECTED)
    for lab in catalog.labs:
        code, number, difficulty = EXPECTED[lab.id]
        assert (lab.lab_code, lab.number, lab.difficulty) == (code, number, difficulty), lab.id
        assert lab.walkthrough_md.strip(), f"{lab.id}: walkthrough missing"
    counts = {d: sum(1 for lab in catalog.labs if lab.difficulty == d) for d in DIFFICULTIES}
    assert counts == {"beginner": 10, "intermediate": 14, "advanced": 14, "very-hard": 12, "insane": 12}
    assert len({lab.worker for lab in catalog.labs}) == 62
    rest = [lab for lab in catalog.labs if lab.category == "rest-api"]
    assert {lab.lab_code: lab.data["technique"] for lab in rest} == EXPECTED_TECHNIQUES
    assert all(lab.data["api"] == "rest" and lab.entry_point in ("/api/v2", "/api/v3") for lab in rest)
    assert all(lab.entry_point == "/api/v2" for lab in rest if lab.difficulty not in ("very-hard", "insane"))
    soap = [lab for lab in catalog.labs if lab.category == "soap-api"]
    assert {lab.lab_code: lab.data["technique"] for lab in soap} == {c: t for c, (t, _) in EXPECTED_SOAP.items()}
    for lab in soap:
        service = EXPECTED_SOAP[lab.lab_code][1]
        assert lab.data["api"] == "soap" and lab.entry_point.startswith(f"/soap/{service}?wsdl"), lab.id
        assert lab.data["application"]["route"] == f"/soap/{service}", lab.id
    gql = [lab for lab in catalog.labs if lab.category == "graphql-api"]
    assert {lab.lab_code: lab.data["technique"] for lab in gql} == {c: t for c, (t, _) in EXPECTED_GQL.items()}
    for lab in gql:
        endpoint = EXPECTED_GQL[lab.lab_code][1]
        assert lab.data["api"] == "graphql" and lab.entry_point.split(" ")[0] == endpoint, lab.id
        assert lab.data["application"]["route"] == endpoint, lab.id
        if lab.difficulty not in ("very-hard", "insane"):
            assert lab.worker.startswith("api-gql-") and lab.data["completion"]["operation"].startswith("api.gql."), \
                lab.id
    assert all(lab.lab_code.startswith(("SSTI", "CI")) for lab in catalog.labs
               if lab.category not in ("rest-api", "soap-api", "graphql-api"))
    assert all(lab.lab_code.startswith("SOAP-") for lab in soap) and len(soap) == 16
    assert all(lab.lab_code.startswith("GQL-") for lab in gql) and len(gql) == 16
    api_labs = rest + soap + gql
    assert {lab.data["technique"] for lab in api_labs} == {"basic", "context", "blind", "advanced", "expression",
                                                           "scripting"}
    hard = [lab for lab in catalog.labs if lab.difficulty in ("very-hard", "insane")]
    assert all(lab.category in API_CATEGORIES for lab in hard)
    for lab in hard:
        techniques = lab.data.get("techniques")
        assert isinstance(techniques, list) and lab.data["technique"] in techniques, lab.id
        assert lab.data["completion"]["type"] in ("designated-value", "context-disclosure", "submitted-secret",
                                                  "node-token"), lab.id
        assert 3 <= len(lab.hints) <= 4, lab.id
    for lab in (lab for lab in hard if lab.difficulty == "insane"):
        assert lab.data["techniques"] == EXPECTED_CHAIN_TECHNIQUES[lab.lab_code], lab.id
        chain = lab.data.get("chain")
        assert isinstance(chain, list) and len(chain) >= 3, lab.id
        assert all({"step", "via"} <= set(step) for step in chain), lab.id
        assert {step["via"] for step in chain} - {lab.data["api"]}, f"{lab.id}: a chain also uses a page or another API"
        assert chain[-1]["via"] == lab.data["api"], f"{lab.id}: the key step is on the lab's own API"
    for lab in (lab for lab in hard if lab.difficulty == "very-hard"):
        assert "chain" not in lab.data and lab.data["techniques"] == [lab.data["technique"]], lab.id


TEMPLATE_ENGINES = ("Jinja2", "Django Templates", "Twig", "FreeMarker")
RANGE_CWES = {"CWE-1336", "CWE-94", "CWE-95", "CWE-917", "CWE-200"}


def test_real_manifests_name_the_cwes_of_their_sinks():
    """CWE-1336 only where a template engine is part of the lab or its chain; SpEL is CWE-917, eval-like sinks
    CWE-95, node:vm CWE-94 (with CWE-95); CWE-200 wherever a secret is extracted."""
    labs_dir = real_labs_dir()
    if labs_dir is None:
        pytest.skip("real lab manifests not present in this build")
    for lab in Catalog(labs_dir).labs:
        cwe = lab.data["cwe"]
        named = [cwe["primary"], *cwe["related"]]
        engine = lab.data["execution"]["engine"]
        assert set(named) <= RANGE_CWES and len(set(named)) == len(named), lab.id
        assert ("CWE-1336" in named) == any(e in engine for e in TEMPLATE_ENGINES), (lab.id, engine, named)
        assert ("CWE-917" in named) == ("SpEL" in engine or "Spring Expression Language" in engine), lab.id
        assert ("CWE-95" in named) == any(e in engine for e in ("eval()", "Function constructor", "node:vm")), lab.id
        if "node:vm" in engine:
            assert cwe["primary"] == "CWE-94", lab.id
        leaks = lab.data["completion"]["type"] in ("context-disclosure", "submitted-secret") or (
            lab.difficulty == "insane")
        assert ("CWE-200" in named) == leaks, lab.id
        reaches_code = lab.data["completion"]["type"] in ("node-token", "node-token-event")
        assert ("CWE-94" in named) == reaches_code, lab.id


def test_real_manifest_sources_resolve():
    labs_dir, sources = real_labs_dir(), real_sources_dir()
    if labs_dir is None or sources is None:
        pytest.skip("real manifests or worker sources not present")
    missing = []
    for lab in Catalog(labs_dir).labs:
        for kind in ("vulnerable", "secure"):
            entry = render_region(sources, lab.source[kind])
            if not entry["available"]:
                missing.append(f"{lab.id} {kind}: {entry['reason']}")
    assert not missing, missing


def test_fixture_manifest_with_duplicate_code_key():
    data = load_manifest_file(FIXTURES / "labs" / "ssti-basic-invoice-note" / "lab-manifest.yaml")
    assert data["code"] == "SSTI-01"
    assert data["code_refs"]["vulnerable"].endswith("invoice_note.py#vulnerable")


def test_manifest_validation_rejects_bad_data():
    good = load_manifest_file(FIXTURES / "labs" / "ssti-basic-invoice-note" / "lab-manifest.yaml")
    for mutate in (lambda d: d.pop("hints"), lambda d: d.update(difficulty="expert"),
                   lambda d: d["completion"].update(type="payload-match"),
                   lambda d: d["cwe"].update(primary="CWE-78"),
                   lambda d: d["application"].update(accounts=["root"]),
                   lambda d: d.update(hints=["only one"])):
        data = {**good, "completion": dict(good["completion"]), "cwe": dict(good["cwe"]),
                "application": dict(good["application"])}
        mutate(data)
        with pytest.raises(ManifestError):
            validate_manifest(data)


# ---------------------------------------------------------------------------- pages
def test_catalog_renders_labs_in_order(env):
    app, _ = env
    html = app.test_client().get("/").get_data(as_text=True)
    codes = re.findall(r'<span class="lab-num">([^<]+)</span>', html)
    assert codes == ["SSTI-01", "SSTI-02", "SSTI-04", "CI-05", "REST-01"]
    assert "b-beginner" in html and "b-intermediate" in html and "b-advanced" in html
    assert 'id="f-engine"' in html and "Basic SSTI (2)" in html and "REST API (1)" in html
    assert 'class="ring-track"' in html and 'class="ring-fill"' in html


def test_catalog_filters_server_side(env):
    app, _ = env
    client = app.test_client()
    html = client.get("/?difficulty=intermediate").get_data(as_text=True)
    assert re.findall(r'<span class="lab-num">([^<]+)</span>', html) == ["SSTI-04"]
    html = client.get("/?engine=Twig").get_data(as_text=True)
    assert re.findall(r'<span class="lab-num">([^<]+)</span>', html) == ["SSTI-02"]
    html = client.get("/?q=automation").get_data(as_text=True)
    assert re.findall(r'<span class="lab-num">([^<]+)</span>', html) == ["CI-05"]


def test_api_categories_follow_the_existing_ones():
    from academy.catalog import CATEGORY_ORDER, TECHNIQUES
    assert CATEGORY_ORDER[:6] == list(TECHNIQUES)
    assert CATEGORY_ORDER[6:] == ["rest-api", "soap-api", "graphql-api"]


# ---------------------------------------------------------------------------- difficulty levels
def _hard_labs_dir(tmp_path: Path) -> Path:
    """The fixture labs plus a Very Hard and an Insane copy of the REST fixture lab."""
    import shutil
    labs = tmp_path / "labs"
    shutil.copytree(FIXTURES / "labs", labs)
    source = (FIXTURES / "labs" / "api-rest-quote-notes" / "lab-manifest.yaml").read_text(encoding="utf-8")
    for lab_id, number, code, level in (("api-rest-vh-fixture", 39, "REST-VH-01", "very-hard"),
                                        ("api-rest-ins-fixture", 43, "REST-INS-01", "insane")):
        text = (source.replace("id: api-rest-quote-notes", f"id: {lab_id}")
                .replace("number: 14", f"number: {number}").replace("code: REST-01", f"code: {code}")
                .replace("difficulty: beginner", f"difficulty: {level}")
                .replace("worker: api-quote-notes", f"worker: {lab_id}-worker"))
        assert f"difficulty: {level}" in text and f"id: {lab_id}" in text
        (labs / lab_id).mkdir()
        (labs / lab_id / "lab-manifest.yaml").write_text(text, encoding="utf-8")
        (labs / lab_id / "walkthrough.md").write_text(f"# {code}\n\nSteps.\n", encoding="utf-8")
    return labs


@pytest.fixture()
def hard_env(tmp_path):
    from academy import views

    views._invalidate()
    settings = load_settings(database_path=tmp_path / "academy.db", labs_dir=_hard_labs_dir(tmp_path),
                             sources_dir=FIXTURES / "sources", secret_key="test",
                             public_app_url="http://127.0.0.1:8580")
    validator = FakeValidator(Catalog(settings.labs_dir))
    app = create_app(settings, validator=validator)
    app.config["TESTING"] = True
    yield app, validator
    views._invalidate()


def test_difficulty_levels_are_ordered_and_named():
    assert DIFFICULTIES == ("beginner", "intermediate", "advanced", "very-hard", "insane")
    assert [DIFFICULTY_LABELS[d] for d in DIFFICULTIES] == ["Beginner", "Intermediate", "Advanced", "Very Hard",
                                                            "Insane"]
    good = load_manifest_file(FIXTURES / "labs" / "api-rest-quote-notes" / "lab-manifest.yaml")
    for level in ("very-hard", "insane"):
        validate_manifest({**good, "difficulty": level})
    for level in ("Very Hard", "very_hard", "veryhard", "Insane", "expert"):
        with pytest.raises(ManifestError):
            validate_manifest({**good, "difficulty": level})


def test_catalog_bars_filter_and_badges_know_the_two_levels(hard_env):
    app, _ = hard_env
    client = app.test_client()
    html = client.get("/").get_data(as_text=True)
    hero = html.split('<div class="stat-row">', 1)[1].split("</section>", 1)[0]
    bars = re.findall(r'<div class="bar-line"><span>([^<]+)</span>.*?<span class="muted">(\d+)/(\d+)</span>', hero)
    assert bars == [("Beginner", "0", "3"), ("Intermediate", "0", "1"), ("Advanced", "0", "1"),
                    ("Very Hard", "0", "1"), ("Insane", "0", "1")]
    select = html.split('id="f-difficulty"', 1)[1].split("</select>", 1)[0]
    assert re.findall(r'<option value="([^"]*)"[^>]*>([^<]+)</option>', select) == [
        ("", "All difficulties"), ("beginner", "Beginner"), ("intermediate", "Intermediate"),
        ("advanced", "Advanced"), ("very-hard", "Very Hard"), ("insane", "Insane")]
    assert re.findall(r'<span class="lab-num">([^<]+)</span>', html) == [
        "SSTI-01", "SSTI-02", "SSTI-04", "CI-05", "REST-01", "REST-VH-01", "REST-INS-01"]
    for lab_id, badge in (("api-rest-vh-fixture", '<span class="badge b-very-hard">Very Hard</span>'),
                          ("api-rest-ins-fixture", '<span class="badge b-insane">Insane</span>')):
        card = html.split(f'href="/labs/{lab_id}"', 1)[1].split("</a>", 1)[0]
        assert badge in card, lab_id
        assert badge in client.get(f"/labs/{lab_id}").get_data(as_text=True), lab_id
    assert 'data-difficulty="very-hard"' in html and 'data-difficulty="insane"' in html
    assert "Very-hard" not in html and "Very-Hard" not in html
    for level, codes in (("very-hard", ["REST-VH-01"]), ("insane", ["REST-INS-01"])):
        page = client.get(f"/?difficulty={level}").get_data(as_text=True)
        assert re.findall(r'<span class="lab-num">([^<]+)</span>', page) == codes, level
        assert re.search(rf'<option value="{level}" selected>', page), level


def test_progress_page_and_totals_count_the_two_levels(hard_env):
    app, validator = hard_env
    client = app.test_client()
    html = client.get("/progress").get_data(as_text=True)
    assert "0 of 7 labs solved." in html
    # the small-screen badge and the table badge
    assert re.findall(r'<span class="badge b-very-hard( show-sm)?">Very Hard</span>', html) == [" show-sm", ""]
    assert re.findall(r'<span class="badge b-insane( show-sm)?">Insane</span>', html) == [" show-sm", ""]
    validator.states["api-rest-ins-fixture"].update(solved=True, evidence=[{"at": "2026-12-03T10:00:00Z",
                                                                            "summary": "done"}])
    from academy import views
    views._invalidate()
    html = client.get("/").get_data(as_text=True)
    hero = html.split('<div class="stat-row">', 1)[1].split("</section>", 1)[0]
    assert "<strong>1 / 7</strong>" in hero
    bars = re.findall(r'<div class="bar-line"><span>([^<]+)</span>.*?<span class="muted">(\d+)/(\d+)</span>', hero)
    assert bars[-2:] == [("Very Hard", "0", "1"), ("Insane", "1", "1")]
    assert "1 of 7 labs solved." in client.get("/progress").get_data(as_text=True)


def _theme_tokens(css: str) -> dict[str, dict[str, str]]:
    """Colour tokens of the light theme, the explicit dark theme and the system dark theme."""
    blocks = {"light": css.split(":root {", 1)[1].split("}", 1)[0],
              "dark": css.split(':root[data-theme="dark"] {', 1)[1].split("}", 1)[0],
              "system-dark": css.split(':root:not([data-theme="light"]) {', 1)[1].split("}", 1)[0]}
    return {name: dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})\b", block)) for name, block in blocks.items()}


def _contrast(fg: str, bg: str) -> float:
    def luminance(colour: str) -> float:
        channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    high, low = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_very_hard_and_insane_badges_are_readable_in_both_themes():
    css = (ACADEMY_PKG / "static" / "academy.css").read_text(encoding="utf-8")
    shared = css[:SHARED_CSS_LENGTH]
    assert ".b-very-hard { background: var(--violet-bg); color: var(--violet); }" in shared
    assert ".b-insane { background: var(--insane-bg); color: var(--insane); }" in shared
    tokens = _theme_tokens(shared)
    for theme, values in tokens.items():
        assert _contrast(values["violet"], values["violet-bg"]) >= 4.5, theme
        insane, insane_bg = values.get("insane", tokens["light"]["insane"]), values.get("insane-bg",
                                                                                          tokens["light"]["insane-bg"])
        assert _contrast(insane, insane_bg) >= 4.5, theme
        assert _contrast(insane_bg, values.get("surface", tokens["light"].get("surface", "#ffffff"))) >= 1.5, theme
    assert tokens["dark"]["violet"] == tokens["system-dark"]["violet"]
    lab_css = css.split("/* lab-specific */", 1)[1]
    assert ".b-very-hard" not in lab_css and ".b-insane" not in lab_css


def test_api_category_chip_filters_the_api_labs(env):
    app, _ = env
    html = app.test_client().get("/?category=rest-api").get_data(as_text=True)
    assert re.findall(r'<span class="lab-num">([^<]+)</span>', html) == ["REST-01"]
    chips = re.findall(r'data-category="([^"]*)">([^<]+)</button>', html)
    assert [title for key, title in chips][-1] == "REST API (1)"


def test_api_lab_shows_its_technique_after_the_api_badge(env):
    app, _ = env
    client = app.test_client()
    card = client.get("/").get_data(as_text=True).split('href="/labs/api-rest-quote-notes"', 1)[1].split("</a>", 1)[0]
    meta = card.split('<div class="meta">', 1)[1]
    badges = re.findall(r'<span class="badge ([^"]+)">([^<]+)</span>', meta)
    assert badges[:3] == [("b-cat", "REST API"), ("b-technique", "Basic SSTI"), ("b-beginner", "Beginner")]
    page = client.get("/labs/api-rest-quote-notes").get_data(as_text=True)
    head = page.split('<div class="lab-head">', 1)[1].split("</div>\n</div>", 1)[0]
    badges = re.findall(r'<span class="badge ([^"]+)">([^<]+)</span>', head)
    assert [b for b in badges if b[0] in ("b-cat", "b-technique")][:2] == [("b-cat", "REST API"),
                                                                           ("b-technique", "Basic SSTI")]
    for path in ("/", "/labs/ssti-basic-invoice-note"):
        html = client.get(path).get_data(as_text=True)
        other = html if path != "/" else html.split('href="/labs/api-rest-quote-notes"', 1)[0]
        assert "b-technique" not in other, path


def test_api_lab_details_name_the_api_and_its_entry_point(env):
    app, _ = env
    page = app.test_client().get("/labs/api-rest-quote-notes").get_data(as_text=True)
    details = page.split("<h2>Lab details</h2>", 1)[1].split("</dl>", 1)[0]
    assert "<dt>API</dt><dd>REST API" in details and "<code>/api/v2</code>" in details
    assert "<dt>Technique</dt><dd>Basic SSTI</dd>" in details
    assert "<code>/api/v2/quotes/preview</code>" in details
    assert "<dt>API</dt>" not in app.test_client().get("/labs/ssti-basic-invoice-note").get_data(as_text=True)


def test_soap_labs_show_their_api_technique_and_entry_point(tmp_path):
    """The real SOAP lab manifests: catalogue cards carry the SOAP API and technique badges, lab pages name the API
    and its entry point (the service's WSDL and the operation)."""
    from academy import views

    labs_dir, sources = real_labs_dir(), real_sources_dir()
    if labs_dir is None or sources is None:
        pytest.skip("real manifests or worker sources not present")
    views._invalidate()
    settings = load_settings(database_path=tmp_path / "academy.db", labs_dir=labs_dir, sources_dir=sources,
                             secret_key="test", public_app_url="http://127.0.0.1:8580")
    catalog = Catalog(settings.labs_dir)
    app = create_app(settings, validator=FakeValidator(catalog))
    app.config["TESTING"] = True
    client = app.test_client()
    try:
        index = client.get("/").get_data(as_text=True)
        assert "SOAP API (16)" in index
        listed = client.get("/?category=soap-api").get_data(as_text=True)
        assert re.findall(r'<span class="lab-num">([^<]+)</span>', listed) == (
            [f"SOAP-0{n}" for n in range(1, 9)] + [f"SOAP-VH-0{n}" for n in range(1, 5)]
            + [f"SOAP-INS-0{n}" for n in range(1, 5)])
        for lab in (lab for lab in catalog.labs if lab.category == "soap-api"):
            card = index.split(f'href="/labs/{lab.id}"', 1)[1].split("</a>", 1)[0]
            badges = re.findall(r'<span class="badge ([^"]+)">([^<]+)</span>', card.split('<div class="meta">', 1)[1])
            assert badges[:3] == [("b-cat", "SOAP API"), ("b-technique", lab.technique_title),
                                  (f"b-{lab.difficulty}", DIFFICULTY_LABELS[lab.difficulty])], lab.id
            page = client.get(f"/labs/{lab.id}").get_data(as_text=True)
            details = page.split("<h2>Lab details</h2>", 1)[1].split("</dl>", 1)[0]
            assert "<dt>API</dt><dd>SOAP API" in details, lab.id
            assert f"<code>{html.escape(lab.entry_point, quote=False)}</code>" in details, lab.id
            assert f"<dt>Technique</dt><dd>{lab.technique_title}</dd>" in details, lab.id
    finally:
        views._invalidate()


def test_graphql_labs_show_their_api_technique_and_entry_point(tmp_path):
    """The real GraphQL lab manifests: catalogue cards carry the GraphQL API and technique badges, lab pages name
    the API and its entry point (the GraphQL endpoint), and the API chips come in the order REST, SOAP, GraphQL."""
    from academy import views

    labs_dir, sources = real_labs_dir(), real_sources_dir()
    if labs_dir is None or sources is None:
        pytest.skip("real manifests or worker sources not present")
    views._invalidate()
    settings = load_settings(database_path=tmp_path / "academy.db", labs_dir=labs_dir, sources_dir=sources,
                             secret_key="test", public_app_url="http://127.0.0.1:8580")
    catalog = Catalog(settings.labs_dir)
    app = create_app(settings, validator=FakeValidator(catalog))
    app.config["TESTING"] = True
    client = app.test_client()
    try:
        index = client.get("/").get_data(as_text=True)
        assert index.index("REST API (17)") < index.index("SOAP API (16)") < index.index("GraphQL API (16)")
        listed = client.get("/?category=graphql-api").get_data(as_text=True)
        assert re.findall(r'<span class="lab-num">([^<]+)</span>', listed) == (
            [f"GQL-0{n}" for n in range(1, 9)] + [f"GQL-VH-0{n}" for n in range(1, 5)]
            + [f"GQL-INS-0{n}" for n in range(1, 5)])
        for lab in (lab for lab in catalog.labs if lab.category == "graphql-api"):
            card = index.split(f'href="/labs/{lab.id}"', 1)[1].split("</a>", 1)[0]
            badges = re.findall(r'<span class="badge ([^"]+)">([^<]+)</span>', card.split('<div class="meta">', 1)[1])
            assert badges[:3] == [("b-cat", "GraphQL API"), ("b-technique", lab.technique_title),
                                  (f"b-{lab.difficulty}", DIFFICULTY_LABELS[lab.difficulty])], lab.id
            page = client.get(f"/labs/{lab.id}").get_data(as_text=True)
            details = page.split("<h2>Lab details</h2>", 1)[1].split("</dl>", 1)[0]
            assert "<dt>API</dt><dd>GraphQL API" in details, lab.id
            assert f"<code>{html.escape(lab.entry_point, quote=False)}</code>" in details, lab.id
            assert f"<dt>Technique</dt><dd>{lab.technique_title}</dd>" in details, lab.id
    finally:
        views._invalidate()


# The parts of each Very Hard and Insane API lab that finding is part of: none may show on the lab page outside
# the hint button and the collapsed walkthrough, source-to-sink and source sections.
HARD_WAY_IN = {
    "REST-VH-01": ("X-Template-Dialect", "[[", "/api/v1", "7*'7'"),
    "REST-VH-02": ("merge-patch", "mail_relay", "attr(", "'mail_re'"),
    "REST-VH-03": ("when.all", "when.any", "expr", "forName", "invoke", "TypeLocator("),
    "REST-VH-04": ("bundle", "steps[", "getPrototypeOf", "Proxy forwards"),
    "REST-INS-01": ("welcome_template", "client_secret", "discount_formula", "quotes:simulate", "/oauth/token",
                    "partner/openapi", "portal.oauth"),
    "REST-INS-02": ("patterns:validate", "signing_key", "Link:", "HMAC", "cycler"),
    "REST-INS-03": ("letter_template", "ledger_service", "service-sessions", "ledger/columns", "Method-Override",
                    "X-Service-Session", "views/custom", "svc-ledger", "getPassword"),
    "REST-INS-04": ("rules:test", "OPTIONS", "signingKey", "partner-automations", "HMAC", "log.constructor"),
    "SOAP-VH-01": ("xop", "MTOM", "multipart", "Include", "cid:"),
    "SOAP-VH-02": ("UTF-16", "encoding=", "credentials", "api_key", "connectors"),
    "SOAP-VH-03": ("mail_relay", "attribute(", "'pass'", "slice(", "1..40000"),
    "SOAP-VH-04": ("NFKC", "＿", "fullwidth", "subclasses", "catch_warnings"),
    "SOAP-INS-01": ("CheckApprovalCondition", "RenderCountersigned", "countersignKey", "ObjectConstructor", "HMAC"),
    "SOAP-INS-02": ("PreviewNotice", "EvaluateRouting", "approvals-bridge", "notice.bridge", "UsernameToken",
                    "StandardEvaluationContext"),
    "SOAP-INS-03": ("ValidateRateCard", "partner_key", "partner.key", "subclasses", "1 // 0"),
    "SOAP-INS-04": ("DescribeTrigger", "webhookSecret", "log.constructor", "mainModule"),
    "GQL-VH-01": ("layoutPreview", "LayoutSyntax", "SQUARE_BRACKET", "square-bracket", "square bracket"),
    "GQL-VH-02": ("deliverabilityCheck", "relay.password", "slice:", "JSON array", "operations per request"),
    "GQL-VH-03": ("emailBlockPreview", "\\u007b", "credentials", "api_key", "connectors", "Unicode escapes"),
    "GQL-VH-04": ("themePreview", "ThemeInput", "snippet(", "\\x5f", "lipsum", "attr("),
    "GQL-INS-01": ("templateLint", "sharedDashboard", "shareSecret", "tenant.sharing", "HMAC", "starts with",
                   "file_get_contents"),
    "GQL-INS-02": ("X-Integration-Token", "client_token", "helpdesk.integration", "upsertReplyTemplate",
                   "replyTemplatePreview", "lipsum"),
    "GQL-INS-03": ("automationGuard", "includeDeprecated", "replayInboundEvent", "signingSecret",
                   "X-NexaFlow-Signature", "webhooks/inbound", "log.constructor"),
    "GQL-INS-04": ("documentTemplateCheck", "simulateLegacyRoute", "approval.delegation", "starts_with",
                   "StandardEvaluationContext", "delegation.code"),
}
API_LABELS = {"rest": "REST API", "soap": "SOAP API", "graphql": "GraphQL API"}


def _check_hard_labs(tmp_path, api: str, standard: list[str], codes: list[str]) -> None:
    """The real Very Hard and Insane manifests of one API: cards and lab pages carry the API, technique and level
    badges; the lab page does not name the vulnerable input or the way in (no field names in the summary, the
    objective or the application details), and hints wait behind the hint button."""
    from academy import views

    labs_dir, sources = real_labs_dir(), real_sources_dir()
    if labs_dir is None or sources is None:
        pytest.skip("real manifests or worker sources not present")
    views._invalidate()
    settings = load_settings(database_path=tmp_path / "academy.db", labs_dir=labs_dir, sources_dir=sources,
                             secret_key="test", public_app_url="http://127.0.0.1:8580")
    catalog = Catalog(settings.labs_dir)
    app = create_app(settings, validator=FakeValidator(catalog))
    app.config["TESTING"] = True
    client = app.test_client()
    try:
        index = client.get("/").get_data(as_text=True)
        listed = client.get(f"/?category={api}-api").get_data(as_text=True)
        assert re.findall(r'<span class="lab-num">([^<]+)</span>', listed) == standard + codes
        hard = [lab for lab in catalog.labs if lab.difficulty in ("very-hard", "insane") and lab.data["api"] == api]
        assert [lab.lab_code for lab in hard] == codes
        assert all(code in HARD_WAY_IN for code in codes)
        for lab in hard:
            card = index.split(f'href="/labs/{lab.id}"', 1)[1].split("</a>", 1)[0]
            badges = re.findall(r'<span class="badge ([^"]+)">([^<]+)</span>', card.split('<div class="meta">', 1)[1])
            level = (f"b-{lab.difficulty}", DIFFICULTY_LABELS[lab.difficulty])
            assert badges[:3] == [("b-cat", API_LABELS[api]), ("b-technique", lab.technique_title), level], lab.id
            page = client.get(f"/labs/{lab.id}").get_data(as_text=True)
            details = page.split("<h2>Lab details</h2>", 1)[1].split("</dl>", 1)[0]
            assert f"<dt>API</dt><dd>{API_LABELS[api]}" in details, lab.id
            assert f"<code>{html.escape(lab.entry_point, quote=False)}</code>" in details, lab.id
            assert f'<span class="badge b-{lab.difficulty}">{DIFFICULTY_LABELS[lab.difficulty]}</span>' in page
            application = lab.data["application"]
            assert application["vulnerable_parameter"] == "Not named: finding it is part of this level", lab.id
            assert application["other_parameters"] == [], lab.id
            shown = " ".join([lab.data["summary"], lab.data["objective"], str(application)])
            visible = re.sub(r"<details.*?</details>", "", page, flags=re.S)
            assert "Hints (" in page and not any(hint in visible for hint in lab.hints), lab.id
            for word in HARD_WAY_IN[lab.lab_code]:
                mention = re.compile(rf"(?<!\w){re.escape(word)}(?!\w)")
                assert not mention.search(shown), (lab.id, word)
                assert not mention.search(visible), (lab.id, word)
    finally:
        views._invalidate()


def test_hard_rest_labs_show_their_level_and_keep_the_way_in_hidden(tmp_path):
    _check_hard_labs(tmp_path, "rest", [f"REST-0{n}" for n in range(1, 10)],
                     [f"REST-VH-0{n}" for n in range(1, 5)] + [f"REST-INS-0{n}" for n in range(1, 5)])


def test_hard_soap_labs_show_their_level_and_keep_the_way_in_hidden(tmp_path):
    _check_hard_labs(tmp_path, "soap", [f"SOAP-0{n}" for n in range(1, 9)],
                     [f"SOAP-VH-0{n}" for n in range(1, 5)] + [f"SOAP-INS-0{n}" for n in range(1, 5)])


def test_hard_graphql_labs_show_their_level_and_keep_the_way_in_hidden(tmp_path):
    _check_hard_labs(tmp_path, "graphql", [f"GQL-0{n}" for n in range(1, 9)],
                     [f"GQL-VH-0{n}" for n in range(1, 5)] + [f"GQL-INS-0{n}" for n in range(1, 5)])


def test_every_hard_lab_has_its_hidden_words():
    labs_dir = real_labs_dir()
    if labs_dir is None:
        pytest.skip("real lab manifests not present in this build")
    hard = sorted(lab.lab_code for lab in Catalog(labs_dir).labs if lab.difficulty in ("very-hard", "insane"))
    assert hard == sorted(HARD_WAY_IN)


def test_manifest_validation_of_api_and_technique():
    good = load_manifest_file(FIXTURES / "labs" / "api-rest-quote-notes" / "lab-manifest.yaml")
    assert good["api"] == "rest" and good["technique"] == "basic"
    validate_manifest({**good, "application": dict(good["application"])})
    for mutate in (lambda d: d.update(technique="rest-api"), lambda d: d.pop("technique"),
                   lambda d: d.update(technique="sqli"), lambda d: d.update(api="soap"), lambda d: d.pop("api"),
                   lambda d: d["application"].pop("entry_point"), lambda d: d["application"].update(entry_point=""),
                   lambda d: d.update(category="soap-api")):
        data = {**good, "application": dict(good["application"])}
        mutate(data)
        with pytest.raises(ManifestError):
            validate_manifest(data)
    plain = load_manifest_file(FIXTURES / "labs" / "ssti-basic-invoice-note" / "lab-manifest.yaml")
    for extra in ({"technique": "basic"}, {"api": "rest"}):
        with pytest.raises(ManifestError):
            validate_manifest({**plain, **extra})


def test_all_pages_use_the_shared_shell(env):
    app, _ = env
    client = app.test_client()
    for path in PAGES:
        response = client.get(path)
        assert response.status_code == (404 if path == "/no-such-page" else 200), path
        html = response.get_data(as_text=True)
        assert '<div class="warning-bar" role="note">' in html and "Intentionally vulnerable training environment" in html
        topbar = html.split('<header class="topbar">', 1)[1].split("</header>", 1)[0]
        brand = topbar.split('<a class="brand"', 1)[1].split("</a>", 1)[0]
        assert BRAND_LOGO in brand and brand.index(BRAND_LOGO) < brand.index("brand-sep")
        assert "Code Injection Range<small>NexaFlow Security Academy</small>" in brand
        for label in ("Labs", "Progress", "Accounts", "Environment", "Docs"):
            assert f">{label}</a>" in topbar, (path, label)
        assert '<main class="container">' in html and '<footer class="footer container">' in html


def test_every_page_loads_theme_script_first_and_toggle_last(env):
    app, _ = env
    client = app.test_client()
    for path in PAGES:
        response = client.get(path)
        html = response.get_data(as_text=True)
        head = html.split("</head>", 1)[0]
        script = '<script src="/static/theme.js"></script>'
        assert script in head, path
        assert head.index(script) < head.index('rel="stylesheet" href="/static/academy.css"'), path
        assert not re.search(r"<script(?![^>]*\bsrc=)", html), f"inline script on {path}"
        assert not re.search(r"<script[^>]*theme\.js[^>]*\b(?:defer|async)\b", html), path
        env_block = html.split('<div class="env">', 1)[1].split("</header>", 1)[0]
        assert env_block.count("data-theme-toggle") == 1, path
        toggle = env_block.index('<button type="button" class="theme-toggle" data-theme-toggle aria-pressed="false"')
        assert toggle > env_block.index("Open NexaFlow ↗"), path
        assert re.search(r"</button>\s*</div>\s*$", env_block), f"toggle is not last in div.env on {path}"
        csp = response.headers.get("Content-Security-Policy", "")
        assert "script-src 'self'" in csp and "unsafe-inline" not in csp, path
        for link in SHIELD_LINKS:
            assert link in head, path
        assert head.count('rel="icon"') == 2, path


def test_pages_carry_no_inline_styles(env):
    app, _ = env
    client = app.test_client()
    for path in PAGES:
        html = client.get(path).get_data(as_text=True)
        assert " style=" not in html and "<style" not in html, f"inline style on {path}"


def test_lab_page_content(env):
    app, _ = env
    html = app.test_client().get("/labs/ssti-basic-invoice-note").get_data(as_text=True)
    assert '<span class="operands">4817</span>' in html and '<span class="operands">2903</span>' in html
    for heading in ("Scenario", "Lab details", "Learning objectives", "Prerequisites", "Accounts", "Hints (3)",
                    "Solution walkthrough", "Source-to-sink data flow", "Root cause and remediation",
                    "Vulnerable and secure implementation (source)", "Reset procedure and manifest",
                    "Lab environment", "Check your solution"):
        assert heading in html, heading
    for button in ("Launch lab", "Run against the patched build", "Reset lab", "Open NexaFlow ↗"):
        assert button in html, button
    assert "marcus.lindqvist" in html and "NexaFlow!2026" in html
    assert 'class="ln sink"' in html and "from_string" in html          # vulnerable region, sink marked
    assert "secure_preview" in html                                    # secure region shown
    assert "CWE-1336" in html and "CWE-94" in html
    assert 'data-status-url="/api/labs/ssti-basic-invoice-note/status"' in html
    assert 'class="align-center"' in html                              # walkthrough table rendered


def test_engine_and_secret_forms(env):
    app, validator = env
    client = app.test_client()
    html = client.get("/labs/ssti-basic-email-preview").get_data(as_text=True)
    assert 'name="engine"' in html and "<option value=\"Twig\">Twig</option>" in html
    token = _csrf(client, "/labs/ssti-basic-email-preview")
    r = client.post("/labs/ssti-basic-email-preview/submit", data={"csrf_token": token, "engine": "Jinja2"})
    assert r.status_code == 302
    r = client.post("/labs/ssti-basic-email-preview/submit", data={"csrf_token": token, "engine": "Twig"})
    assert ("submit", "ssti-basic-email-preview", {"engine": "Twig"}) in validator.calls
    assert app.extensions["store"].progress("ssti-basic-email-preview")["status"] == "solved"
    html = client.get("/labs/ssti-blind-workflow-notification").get_data(as_text=True)
    assert 'name="secret"' in html
    client.post("/labs/ssti-blind-workflow-notification/submit", data={"csrf_token": token, "secret": "k3y9a8b7"})
    assert app.extensions["store"].progress("ssti-blind-workflow-notification")["status"] == "solved"
    # a lab without a submission step refuses one
    assert client.post("/labs/ssti-basic-invoice-note/submit", data={"csrf_token": token, "secret": "x"}).status_code == 400


def test_multi_account_lab_lists_each_role(env):
    app, _ = env
    html = app.test_client().get("/labs/ci-js-automation-script").get_data(as_text=True)
    assert "Writes the automation" in html and "Approves the automation" in html and "Records the invoice payment" in html


def test_post_requires_csrf(env):
    app, validator = env
    client = app.test_client()
    assert client.post("/labs/ssti-basic-invoice-note/reset").status_code == 400
    assert not validator.calls


def test_launch_mode_reset_and_hints(env):
    app, validator = env
    client = app.test_client()
    token = _csrf(client, "/labs/ssti-basic-invoice-note")
    r = client.post("/labs/ssti-basic-invoice-note/launch", data={"csrf_token": token})
    assert r.status_code == 302 and r.headers["Location"] == "http://127.0.0.1:8580/invoices/INV-2026-0142"
    assert app.extensions["store"].progress("ssti-basic-invoice-note")["status"] == "in_progress"
    client.post("/labs/ssti-basic-invoice-note/mode", data={"csrf_token": token, "mode": "secure"})
    assert ("mode", "ssti-basic-invoice-note", "secure") in validator.calls
    html = client.get("/labs/ssti-basic-invoice-note").get_data(as_text=True)
    assert "Run against the vulnerable build" in html and "Patched build running" in html
    assert client.post("/labs/ssti-basic-invoice-note/mode", data={"csrf_token": token, "mode": "x"}).status_code == 400
    client.post("/labs/ssti-basic-invoice-note/reset", data={"csrf_token": token})
    assert ("reset", "ssti-basic-invoice-note") in validator.calls
    for expected in (1, 2, 3, 3):
        client.post("/labs/ssti-basic-invoice-note/hints", data={"csrf_token": token})
        assert app.extensions["store"].progress("ssti-basic-invoice-note")["hints_revealed"] == expected
    client.post("/labs/reset-all", data={"csrf_token": token})
    assert ("reset-all",) in validator.calls


def test_live_status_records_solve(env):
    app, validator = env
    client = app.test_client()
    data = client.get("/api/labs/ssti-basic-invoice-note/status").get_json()
    assert data["validator_online"] and not data["solved"] and data["activity"]
    validator.states["ssti-basic-invoice-note"].update(
        solved=True, evidence=[{"at": "2026-12-01T10:02:00Z", "summary": "The server computed 4817 × 2903"}])
    data = client.get("/api/labs/ssti-basic-invoice-note/status").get_json()
    assert data["solved"] and data["newly_solved"] and data["progress_status"] == "solved"
    html = client.get("/progress").get_data(as_text=True)
    assert "Solved" in html


def test_validator_offline_is_graceful(env):
    app, validator = env
    validator.online = False
    client = app.test_client()
    for path in PAGES:
        assert client.get(path).status_code in (200, 404), path
    html = client.get("/labs/ssti-basic-invoice-note").get_data(as_text=True)
    assert "Not running" in html and "<em>a</em>" in html
    assert client.get("/api/labs/ssti-basic-invoice-note/status").get_json()["validator_online"] is False
    token = _csrf(client, "/labs/ssti-basic-invoice-note")
    r = client.post("/labs/ssti-basic-invoice-note/launch", data={"csrf_token": token})
    assert r.headers["Location"].endswith("/labs/ssti-basic-invoice-note")


def test_environment_accounts_and_docs(env, tmp_path):
    app, _ = env
    client = app.test_client()
    html = client.get("/environment").get_data(as_text=True)
    assert "render-invoice" in html and "blocked" in html and "0000000000000000" in html
    html = client.get("/accounts").get_data(as_text=True)
    for user in ("marcus.lindqvist", "tom.becker", "leo.martins", "priya.raman", "aisha.khan", "elena.rossi",
                 "dana.okafor"):
        assert user in html
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "architecture.md").write_text("# Architecture\n\nSee [security](security-model.md).\n")
    app.extensions["settings"].docs_dir = docs
    assert "/docs/architecture" in client.get("/docs").get_data(as_text=True)
    html = client.get("/docs/architecture").get_data(as_text=True)
    assert "<h1>Architecture</h1>" in html and 'href="/docs/security-model"' in html
    assert client.get("/docs/../../etc/passwd").status_code == 404
    assert client.get("/docs/unknown").status_code == 404


# ---------------------------------------------------------------------------- code view
def test_region_extraction(tmp_path):
    src = tmp_path / "services" / "x"
    src.mkdir(parents=True)
    (src / "lab.js").write_text("// header\n// @region vulnerable\nconst f = new Function('v', rule);\n"
                                "// @endregion\n")
    entry = render_region(tmp_path, "services/x/lab.js#vulnerable")
    assert entry["available"] and entry["first_line"] == 3 and entry["lines"][0]["sink"]
    assert not render_region(tmp_path, "services/x/lab.js#secure")["available"]
    assert not render_region(tmp_path, "services/x/missing.js#vulnerable")["available"]
    assert not render_region(tmp_path, "../../etc/passwd#x")["available"]
    assert extract_region("a\n# @region secure\n    x = 1\n# @endregion\n", "secure") == (["x = 1"], 3)


# ---------------------------------------------------------------------------- themes and brand
def test_shared_files_are_unchanged_copies():
    static = ACADEMY_PKG / "static"
    for name, digest in SHARED_SHA256.items():
        assert hashlib.sha256((static / name).read_bytes()).hexdigest() == digest, name
    css = (static / "academy.css").read_bytes()
    assert hashlib.sha256(css[:SHARED_CSS_LENGTH]).hexdigest() == SHARED_CSS_SHA256
    assert css[SHARED_CSS_LENGTH:].lstrip().startswith(b"/* lab-specific */")
    templates = next((p / "templates" for p in HERE.parents if (p / "templates" / "academy-layout").is_dir()), None)
    if templates is not None:                       # on the host, compare with the shared folder directly
        assert css.startswith((templates / "academy-layout" / "academy.css").read_bytes())
        assert (static / "theme.js").read_bytes() == (templates / "academy-layout" / "theme.js").read_bytes()
        for name in SHARED_SHA256:
            if name.startswith("brand/"):
                assert (static / name).read_bytes() == (templates / name).read_bytes(), name


def test_no_hard_coded_colours_outside_token_block():
    files = sorted((ACADEMY_PKG / "templates").glob("*.html")) + [ACADEMY_PKG / "static" / "academy.js"]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not HEX_COLOUR.search(text), f"hex colour in {path.name}: {HEX_COLOUR.search(text).group(0)}"
        assert not FUNC_COLOUR.search(text), f"colour function in {path.name}"
        assert not re.search(r'\b(?:fill|stroke|color)="(?!none"|currentColor")', text), f"colour attribute in {path.name}"
    css = (ACADEMY_PKG / "static" / "academy.css").read_text(encoding="utf-8")
    assert css.count("/* lab-specific */") == 1
    lab_css = css.split("/* lab-specific */", 1)[1]
    assert not HEX_COLOUR.search(lab_css) and not FUNC_COLOUR.search(lab_css.replace("color-mix(", "mix("))
    declarations = re.findall(r":\s*([^;{}]+);", re.sub(r"/\*.*?\*/", "", lab_css, flags=re.S))
    assert not any(NAMED_COLOUR.search(value) for value in declarations), "named colour in lab-specific CSS"
    catalog = (ACADEMY_PKG / "templates" / "catalog.html").read_text(encoding="utf-8")
    assert re.search(r"<text(?![^>]*\bfill=)[^>]*>", catalog)


def test_brand_files_served(env):
    app, _ = env
    client = app.test_client()
    for name in SHARED_SHA256:
        if name.startswith("brand/"):
            response = client.get(f"/static/{name}")
            assert response.status_code == 200 and response.get_data()[:8] == b"\x89PNG\r\n\x1a\n", name
            response.close()


def test_markdown_rendering():
    html = mdrender.render("| a | b |\n|:-:|--:|\n| 1 | 2 |\n")
    assert "style=" not in html
    fallback = mdrender.render_fallback("# T\n\n```\n{{7*7}}\n```\n\n- `x` and **y**\n")
    assert "<h1>T</h1>" in fallback and "{{7*7}}" in fallback and "<code>x</code>" in fallback


def test_healthz(env):
    app, _ = env
    assert app.test_client().get("/healthz").get_json()["ok"] is True
