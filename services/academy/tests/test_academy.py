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
from academy.catalog import Catalog, ManifestError, load_manifest_file, validate_manifest  # noqa: E402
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
}
# PLAN.md section 10.2: the technique (an existing category) each REST API lab teaches.
EXPECTED_TECHNIQUES = {
    "REST-01": "basic", "REST-02": "basic", "REST-03": "basic", "REST-04": "context", "REST-05": "blind",
    "REST-06": "expression", "REST-07": "advanced", "REST-08": "expression", "REST-09": "scripting",
}
# PLAN.md section 10.3: the technique each SOAP API lab teaches, and the service its entry point names.
EXPECTED_SOAP = {
    "SOAP-01": ("basic", "DocumentService"), "SOAP-02": ("basic", "TemplateService"),
    "SOAP-03": ("basic", "DocumentService"), "SOAP-04": ("blind", "TemplateService"),
    "SOAP-05": ("context", "ReportService"), "SOAP-06": ("expression", "RatingService"),
    "SOAP-07": ("advanced", "ContractService"), "SOAP-08": ("scripting", "AutomationService"),
}
# PLAN.md section 10.2: the technique each GraphQL API lab teaches, and the endpoint its entry point names.
EXPECTED_GQL = {
    "GQL-01": ("basic", "/graphql"), "GQL-02": ("basic", "/graphql"), "GQL-03": ("blind", "/graphql"),
    "GQL-04": ("context", "/graphql/partner"), "GQL-05": ("expression", "/graphql"),
    "GQL-06": ("advanced", "/graphql"), "GQL-07": ("expression", "/graphql"), "GQL-08": ("scripting", "/graphql"),
}
# SHA-256 of the shared files in templates/ (they must be copied unchanged; checked in the image too).
SHARED_SHA256 = {
    "theme.js": "443aeeadded273b1423354d313604a8397be626fe6b0ea96abd7758477872afb",
    "brand/armour-infosec-on-dark-320.png": "c858b67ae695a13f9ccddf118b14d200fba6288a5b31fa4851037fb72d65822a",
    "brand/armour-infosec-shield-32.png": "61afef09126604281f5f6c8ec6664509dc75204077d96e71b345a0bda9db1be2",
    "brand/armour-infosec-shield-192.png": "2f1b6e6a5abbd967dd295373f2f1be8f5cc429423329004df544d22946590fbb",
}
SHARED_CSS_SHA256 = "ce69c82f6a81e00ced85bec0251179411dd5182bca961064816f0e28c9daf827"
SHARED_CSS_LENGTH = 13782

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
    assert len(catalog.labs) == 38
    assert [lab.number for lab in catalog.labs] == list(range(1, 39))
    assert {lab.id for lab in catalog.labs} == set(EXPECTED)
    for lab in catalog.labs:
        code, number, difficulty = EXPECTED[lab.id]
        assert (lab.lab_code, lab.number, lab.difficulty) == (code, number, difficulty), lab.id
        assert lab.walkthrough_md.strip(), f"{lab.id}: walkthrough missing"
    counts = {d: sum(1 for lab in catalog.labs if lab.difficulty == d) for d in ("beginner", "intermediate", "advanced")}
    assert counts == {"beginner": 10, "intermediate": 14, "advanced": 14}
    assert len({lab.worker for lab in catalog.labs}) == 38
    rest = [lab for lab in catalog.labs if lab.category == "rest-api"]
    assert {lab.lab_code: lab.data["technique"] for lab in rest} == EXPECTED_TECHNIQUES
    assert all(lab.data["api"] == "rest" and lab.entry_point == "/api/v2" for lab in rest)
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
        assert lab.worker.startswith("api-gql-") and lab.data["completion"]["operation"].startswith("api.gql."), lab.id
    assert all(lab.lab_code.startswith(("SSTI", "CI")) for lab in catalog.labs
               if lab.category not in ("rest-api", "soap-api", "graphql-api"))
    assert all(lab.lab_code.startswith("SOAP-") for lab in soap) and len(soap) == 8
    assert all(lab.lab_code.startswith("GQL-") for lab in gql) and len(gql) == 8
    api_labs = rest + soap + gql
    assert {lab.data["technique"] for lab in api_labs} == {"basic", "context", "blind", "advanced", "expression",
                                                           "scripting"}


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
        assert "SOAP API (8)" in index
        listed = client.get("/?category=soap-api").get_data(as_text=True)
        assert re.findall(r'<span class="lab-num">([^<]+)</span>', listed) == [f"SOAP-0{n}" for n in range(1, 9)]
        for lab in (lab for lab in catalog.labs if lab.category == "soap-api"):
            card = index.split(f'href="/labs/{lab.id}"', 1)[1].split("</a>", 1)[0]
            badges = re.findall(r'<span class="badge ([^"]+)">([^<]+)</span>', card.split('<div class="meta">', 1)[1])
            assert badges[:3] == [("b-cat", "SOAP API"), ("b-technique", lab.technique_title),
                                  (f"b-{lab.difficulty}", lab.difficulty.capitalize())], lab.id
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
        assert index.index("REST API (9)") < index.index("SOAP API (8)") < index.index("GraphQL API (8)")
        listed = client.get("/?category=graphql-api").get_data(as_text=True)
        assert re.findall(r'<span class="lab-num">([^<]+)</span>', listed) == [f"GQL-0{n}" for n in range(1, 9)]
        for lab in (lab for lab in catalog.labs if lab.category == "graphql-api"):
            card = index.split(f'href="/labs/{lab.id}"', 1)[1].split("</a>", 1)[0]
            badges = re.findall(r'<span class="badge ([^"]+)">([^<]+)</span>', card.split('<div class="meta">', 1)[1])
            assert badges[:3] == [("b-cat", "GraphQL API"), ("b-technique", lab.technique_title),
                                  (f"b-{lab.difficulty}", lab.difficulty.capitalize())], lab.id
            page = client.get(f"/labs/{lab.id}").get_data(as_text=True)
            details = page.split("<h2>Lab details</h2>", 1)[1].split("</dl>", 1)[0]
            assert "<dt>API</dt><dd>GraphQL API" in details, lab.id
            assert f"<code>{html.escape(lab.entry_point, quote=False)}</code>" in details, lab.id
            assert f"<dt>Technique</dt><dd>{lab.technique_title}</dd>" in details, lab.id
    finally:
        views._invalidate()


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
