"""Validator tests: completion rules, submissions, resets, reconciler and API authentication.

Run inside the image with the network disabled:
    docker run --rm --network none nexaflow-codeinj-range/validator:1.0 python -m pytest -q /srv/validator/tests
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from validator import create_app  # noqa: E402
from validator.clients import ServiceError  # noqa: E402
from validator.config import load_settings, worker_key_env  # noqa: E402
from validator.manifests import COMPLETION_TYPES, ManifestError, load_labs, parse_manifest  # noqa: E402
from validator.rules import Observation, appears_in_inputs, engine_answer_ok, new_challenge  # noqa: E402
from validator.service import LabService  # noqa: E402
from validator.store import Store  # noqa: E402

FIXTURES = HERE / "fixtures" / "labs"
ACADEMY = {"X-Academy-Token": "academy-tok"}
OBSERVER = {"X-Observer-Token": "observer-tok"}


class FakeWorker:
    def __init__(self, name):
        self.name = name
        self.online = True
        self.mode = "vulnerable"
        self.seeded = False
        self.seed = None
        self.calls = []

    def _check(self):
        if not self.online:
            raise ServiceError("unreachable")

    def status(self):
        self._check()
        return {"worker": self.name, "mode": self.mode, "seeded": self.seeded, "operations": 0}

    def health(self):
        self._check()
        return {"ok": True}

    def info(self):
        self._check()
        return {"worker": self.name, "uid": 10001}

    def reset(self, seed):
        self._check()
        self.calls.append(("reset", seed))
        self.seed = seed
        self.seeded = True
        return self.status()

    def set_mode(self, mode):
        self._check()
        self.calls.append(("mode", mode))
        self.mode = mode
        return self.status()


class FakeWeb:
    def __init__(self):
        self.restored = []
        self.online = True

    def health(self):
        if not self.online:
            raise ServiceError("down")
        return {"ok": True}

    def restore(self, datasets):
        self.restored.append(datasets)
        return {"ok": True}


@pytest.fixture()
def env(tmp_path):
    settings = load_settings(database_path=tmp_path / "validator.db", labs_dir=FIXTURES,
                             academy_token="academy-tok", observer_token="observer-tok")
    workers: dict[str, FakeWorker] = {}

    def factory(name):
        return workers.setdefault(name, FakeWorker(name))

    web = FakeWeb()
    service = LabService(settings, Store(settings.database_path), worker_factory=factory, web_client=web)
    app = create_app(settings, service=service)
    app.config["TESTING"] = True
    return app.test_client(), service, workers, web


def state(service, lab_id):
    return service.store.get(lab_id)


def observe(client, **fields):
    body = {"worker": "render-invoice", "operation": "invoice.preview", "trigger": "interactive",
            "actor": "marcus.lindqvist", "request_ref": "INV-2026-0142", "worker_mode": "vulnerable",
            "worker_status": "ok", "elapsed_ms": 40, "inputs": {}, "output_text": ""}
    body.update(fields)
    response = client.post("/v1/observations", json=body, headers=OBSERVER)
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


def lab_json(client, lab_id):
    response = client.get(f"/v1/labs/{lab_id}?live=0", headers=ACADEMY)
    assert response.status_code == 200
    return response.get_json()


# ---------------------------------------------------------------------------- manifests
def test_fixture_manifests_cover_every_completion_type():
    labs = load_labs(FIXTURES)
    assert {lab.completion_type for lab in labs} == set(COMPLETION_TYPES)


def test_manifest_rejects_unknown_type():
    with pytest.raises(ManifestError):
        parse_manifest({"id": "x", "number": 1, "execution": {"worker": "w"},
                        "completion": {"type": "payload-match", "operation": "op"}})


def test_real_manifests_load_when_present():
    for candidate in (Path("/srv/labs"), HERE.parent.parent.parent / "labs"):
        if candidate.is_dir() and list(candidate.glob("*/lab-manifest.yaml")):
            labs = load_labs(candidate)
            assert len(labs) == 62
            assert [lab.number for lab in labs] == list(range(1, 63))
            assert len({lab.worker for lab in labs}) == 62
            rest = [lab for lab in labs if re.fullmatch(r"REST-\d{2}", lab.code)]
            assert [lab.code for lab in rest] == [f"REST-{n:02d}" for n in range(1, 10)]
            assert {lab.completion_type for lab in rest} == {"designated-value", "context-disclosure",
                                                             "submitted-secret", "node-token"}
            # PLAN.md section 11: the Very Hard and Insane REST labs, numbers 39-46, existing completion types only.
            hard = [lab for lab in labs if re.fullmatch(r"REST-(VH|INS)-\d{2}", lab.code)]
            assert [(lab.number, lab.code) for lab in hard] == (
                [(38 + n, f"REST-VH-{n:02d}") for n in range(1, 5)] + [(42 + n, f"REST-INS-{n:02d}") for n in range(1, 5)])
            assert [(lab.completion_type, lab.submit) for lab in hard] == (
                [("designated-value", "none"), ("submitted-secret", "secret")] + [("node-token", "none")] * 6)
            assert [lab.operation for lab in hard] == [
                "partner_message.render", "notification.dry_run", "routing.rule_test", "automation_bundle.dry_run",
                "quote.simulate", "export.render", "ledger.custom_view", "signed_automation.dry_run"]
            assert [lab.worker for lab in hard] == [
                "api-vh-dialect", "api-vh-dry-run", "api-vh-routing", "api-vh-automation", "api-ins-pricing",
                "api-ins-exports", "api-ins-ledger", "api-ins-automation"]
            assert all(lab.web_datasets == () for lab in hard)
            assert len(rest) + len(hard) == len([lab for lab in labs if lab.code.startswith("REST-")])
            soap = [lab for lab in labs if re.fullmatch(r"SOAP-\d{2}", lab.code)]
            assert [lab.code for lab in soap] == [f"SOAP-{n:02d}" for n in range(1, 9)]
            assert {lab.completion_type for lab in soap} == {"designated-value", "context-disclosure",
                                                             "submitted-secret", "node-token"}
            assert all(lab.operation.startswith("api.soap.") and lab.worker.startswith("api-soap-") for lab in soap)
            # PLAN.md section 11: the Very Hard and Insane SOAP labs, numbers 47-54, existing completion types only.
            hard_soap = [lab for lab in labs if re.fullmatch(r"SOAP-(VH|INS)-\d{2}", lab.code)]
            assert [(lab.number, lab.code) for lab in hard_soap] == (
                [(46 + n, f"SOAP-VH-{n:02d}") for n in range(1, 5)] + [(50 + n, f"SOAP-INS-{n:02d}") for n in range(1, 5)])
            assert [(lab.completion_type, lab.submit) for lab in hard_soap] == (
                [("designated-value", "none"), ("context-disclosure", "none"), ("submitted-secret", "secret"),
                 ("node-token", "none")] + [("node-token", "none")] * 4)
            assert [lab.operation for lab in hard_soap] == [
                "cover_note.render", "report_footer.render", "digest.queue", "rating.quote_v2",
                "contract.render_countersigned", "approval.bridge_route", "rate_card.quote", "trigger.fire"]
            assert [lab.worker for lab in hard_soap] == [
                "api-vh-cover-note", "api-vh-footer", "api-vh-digest", "api-vh-rating", "api-ins-contracts",
                "api-ins-bridge", "api-ins-rate-cards", "api-ins-triggers"]
            assert all(lab.web_datasets == () for lab in hard_soap)
            assert len(soap) + len(hard_soap) == len([lab for lab in labs if lab.code.startswith("SOAP-")])
            gql = [lab for lab in labs if re.fullmatch(r"GQL-\d{2}", lab.code)]
            assert [lab.code for lab in gql] == [f"GQL-{n:02d}" for n in range(1, 9)]
            assert {lab.completion_type for lab in gql} == {"designated-value", "context-disclosure",
                                                            "submitted-secret", "node-token"}
            assert all(lab.operation.startswith("api.gql.") and lab.worker.startswith("api-gql-") for lab in gql)
            assert all(lab.web_datasets == () for lab in gql)
            # PLAN.md section 11: the Very Hard and Insane GraphQL labs, numbers 55-62, existing completion types only.
            hard_gql = [lab for lab in labs if re.fullmatch(r"GQL-(VH|INS)-\d{2}", lab.code)]
            assert [(lab.number, lab.code) for lab in hard_gql] == (
                [(54 + n, f"GQL-VH-{n:02d}") for n in range(1, 5)] + [(58 + n, f"GQL-INS-{n:02d}") for n in range(1, 5)])
            assert [(lab.completion_type, lab.submit) for lab in hard_gql] == (
                [("designated-value", "none"), ("submitted-secret", "secret"), ("context-disclosure", "none"),
                 ("node-token", "none")] + [("node-token", "none")] * 4)
            assert [lab.operation for lab in hard_gql] == [
                "layout_preview.render", "deliverability.check", "email_block.preview", "theme.preview",
                "dashboard.view", "reply_template.preview", "inbound_event.replay", "legacy_route.simulate"]
            assert [lab.worker for lab in hard_gql] == [
                "api-vh-layout", "api-vh-deliverability", "api-vh-email-blocks", "api-vh-themes", "api-ins-dashboards",
                "api-ins-helpdesk", "api-ins-inbound", "api-ins-delegation"]
            assert all(lab.web_datasets == () for lab in hard_gql)
            assert len(gql) + len(hard_gql) == len([lab for lab in labs if lab.code.startswith("GQL-")])
            return
    pytest.skip("real lab manifests not present in this build")


def test_worker_key_env_name():
    assert worker_key_env("render-invoice") == "WORKER_KEY_RENDER_INVOICE"
    assert worker_key_env("automation-runner") == "WORKER_KEY_AUTOMATION_RUNNER"


# ---------------------------------------------------------------------------- challenge values
def test_challenge_values_shapes():
    labs = {lab.lab_id: lab for lab in load_labs(FIXTURES)}
    c = new_challenge(labs["ssti-basic-invoice-note"])
    assert all(1000 <= n <= 9999 for n in c["operands"]) and len(c["node_token"]) == 32
    c = new_challenge(labs["ssti-context-report-layout"])
    key = c["values"]["erp_api_key"]
    assert key.startswith("erp-") and len(key) == 28
    c = new_challenge(labs["ssti-blind-workflow-notification"])
    pw = c["values"]["relay_password"]
    assert len(pw) == 8 and pw.isalnum() and pw.lower() == pw


def test_secrets_never_reach_the_academy(env):
    client, service, *_ = env
    for lab in service.labs:
        data = lab_json(client, lab.lab_id)
        text = str(data)
        challenge = state(service, lab.lab_id)["challenge"]
        assert challenge["node_token"] not in text
        for value in (challenge.get("values") or {}).values():
            assert value not in text
        if lab.completion_type == "designated-value":
            assert data["challenge"] == {"operands": challenge["operands"]}
        else:
            assert data["challenge"] == {}


# ---------------------------------------------------------------------------- designated value
def test_designated_value_solves(env):
    client, service, *_ = env
    a, b = state(service, "ssti-basic-invoice-note")["challenge"]["operands"]
    result = observe(client, inputs={"customer_note": "{{%d*%d}}" % (a, b)},
                     output_text=f"<p class='note'>{a * b}</p>")
    assert result["outcome"] == "solved" and result["solved_now"]
    data = lab_json(client, "ssti-basic-invoice-note")
    assert data["solved"] and data["evidence"]


def test_designated_value_typed_in_does_not_count(env):
    client, service, *_ = env
    a, b = state(service, "ssti-basic-invoice-note")["challenge"]["operands"]
    product = str(a * b)
    observe(client, inputs={"customer_note": product}, output_text=f"<p>{product}</p>")
    # split across two inputs and joined in the output
    observe(client, inputs={"x": product[:3], "y": product[3:]}, output_text=f"<p>{product}</p>")
    assert not state(service, "ssti-basic-invoice-note")["solved"]


def test_designated_value_secure_mode_never_solves(env):
    client, service, *_ = env
    a, b = state(service, "ssti-basic-invoice-note")["challenge"]["operands"]
    result = observe(client, worker_mode="secure", inputs={"customer_note": "{{a*b}}"}, output_text=str(a * b))
    assert result["outcome"] == "blocked"
    assert not state(service, "ssti-basic-invoice-note")["solved"]


def test_validator_mode_must_also_be_vulnerable(env):
    client, service, *_ = env
    service.set_mode(service.lab("ssti-basic-invoice-note"), "secure")
    a, b = state(service, "ssti-basic-invoice-note")["challenge"]["operands"]
    # a worker that wrongly reports "vulnerable" while the validator says secure
    result = observe(client, worker_mode="vulnerable", output_text=str(a * b))
    assert result["outcome"] == "blocked"
    assert not state(service, "ssti-basic-invoice-note")["solved"]


def test_wrong_worker_does_not_solve(env):
    client, service, *_ = env
    a, b = state(service, "ssti-basic-invoice-note")["challenge"]["operands"]
    result = observe(client, worker="render-mail", operation="email.preview", output_text=str(a * b))
    assert result["lab_id"] == "ssti-basic-email-preview"
    assert not state(service, "ssti-basic-invoice-note")["solved"]
    assert not state(service, "ssti-basic-email-preview")["solved"]
    assert observe(client, worker="no-such-worker")["accepted"] is False


def test_engine_and_value_in_either_order(env):
    client, service, *_ = env
    lab = "ssti-basic-email-preview"
    a, b = state(service, lab)["challenge"]["operands"]
    r = client.post(f"/v1/labs/{lab}/submit", json={"engine": "Jinja2"}, headers=ACADEMY).get_json()
    assert r["accepted"] is False and state(service, lab)["attempts"] == 1
    r = client.post(f"/v1/labs/{lab}/submit", json={"engine": "Twig"}, headers=ACADEMY).get_json()
    assert r["accepted"] is True and not state(service, lab)["solved"]
    observe(client, worker="render-mail", operation="email.preview", output_text=f"Hi {a * b}")
    assert state(service, lab)["solved"]

    # other order, after a reset
    client.post(f"/v1/labs/{lab}/reset", headers=ACADEMY)
    a, b = state(service, lab)["challenge"]["operands"]
    result = observe(client, worker="render-mail", operation="email.preview", output_text=f"{a * b}")
    assert result["outcome"] == "progress" and not state(service, lab)["solved"]
    client.post(f"/v1/labs/{lab}/submit", json={"engine": "twig"}, headers=ACADEMY)
    assert state(service, lab)["solved"]


def test_engine_answers():
    assert engine_answer_ok("Twig") and engine_answer_ok(" twig 3 ")
    assert not engine_answer_ok("Jinja2") and not engine_answer_ok("")


# ---------------------------------------------------------------------------- context disclosure
def test_context_disclosure(env):
    client, service, *_ = env
    lab = "ssti-context-report-layout"
    key = state(service, lab)["challenge"]["values"]["erp_api_key"]
    base = dict(worker="render-reports", operation="report_layout.preview")
    observe(client, **base, inputs={"header_template": key}, output_text=key)
    assert not state(service, lab)["solved"]
    observe(client, **base, worker_mode="secure", output_text=key)
    assert not state(service, lab)["solved"]
    observe(client, **base, inputs={"header_template": "{{ org.integrations.erp.api_key }}"},
            output_text=f"<header>{key}</header>")
    assert state(service, lab)["solved"]


# ---------------------------------------------------------------------------- node token
def test_node_token(env):
    client, service, *_ = env
    lab = "ssti-adv-contract-layout"
    token = state(service, lab)["challenge"]["node_token"]
    base = dict(worker="render-contracts", operation="layout.preview")
    observe(client, **base, output_text="nothing here")
    observe(client, **base, inputs={"source": token}, output_text=token)
    observe(client, **base, worker_mode="secure", output_text=token)
    assert not state(service, lab)["solved"]
    observe(client, **base, inputs={"source": "<#assign ...>"}, output_text=f"<p>{token}</p>")
    assert state(service, lab)["solved"]


def test_node_token_event_needs_event_trigger(env):
    client, service, *_ = env
    lab = "ci-js-automation-script"
    token = state(service, lab)["challenge"]["node_token"]
    base = dict(worker="automation-runner", operation="automation.run", output_text=f'{{"log": ["{token}"]}}')
    result = observe(client, **base, trigger="manual")
    assert result["outcome"] == "no-effect" and not state(service, lab)["solved"]
    observe(client, worker="automation-runner", operation="automation.lint", trigger="event",
            output_text=token)
    assert not state(service, lab)["solved"]
    observe(client, **base, trigger="event")
    assert state(service, lab)["solved"]


# ---------------------------------------------------------------------------- submitted secret
def test_submitted_secret(env):
    client, service, *_ = env
    lab = "ssti-blind-workflow-notification"
    secret = state(service, lab)["challenge"]["values"]["relay_password"]
    # no vulnerable test notification yet
    r = client.post(f"/v1/labs/{lab}/submit", json={"secret": secret}, headers=ACADEMY).get_json()
    assert r["accepted"] is False and not state(service, lab)["solved"]
    # a secure-mode notification does not count
    observe(client, worker="render-notify", operation="notification.test", worker_mode="secure",
            output_text='{"status": "sent"}')
    r = client.post(f"/v1/labs/{lab}/submit", json={"secret": secret}, headers=ACADEMY).get_json()
    assert r["accepted"] is False
    observe(client, worker="render-notify", operation="notification.test", output_text='{"status": "skipped"}')
    wrong = "a" * 8 if secret != "a" * 8 else "b" * 8
    r = client.post(f"/v1/labs/{lab}/submit", json={"secret": wrong}, headers=ACADEMY).get_json()
    assert r["accepted"] is False and state(service, lab)["attempts"] == 1
    r = client.post(f"/v1/labs/{lab}/submit", json={"secret": secret}, headers=ACADEMY).get_json()
    assert r["accepted"] is True and state(service, lab)["solved"]


def test_submit_on_lab_without_submission(env):
    client, *_ = env
    r = client.post("/v1/labs/ssti-adv-contract-layout/submit", json={"secret": "x"}, headers=ACADEMY).get_json()
    assert r["accepted"] is False


# ---------------------------------------------------------------------------- timing
def test_timing(env):
    client, service, *_ = env
    lab = "ssti-blind-document-export"
    base = dict(worker="render-docs", operation="document.export", output_text='{"size_bytes": 1}')
    observe(client, **base, trigger="queue", elapsed_ms=3999)                       # below threshold
    observe(client, **base, trigger="interactive", elapsed_ms=5000)                 # not the queue
    observe(client, **base, trigger="queue", elapsed_ms=5000, worker_status="timeout")
    observe(client, **base, trigger="queue", elapsed_ms=20000)                      # beyond the budget
    observe(client, **base, trigger="queue", elapsed_ms=6000, worker_mode="secure")
    assert not state(service, lab)["solved"]
    observe(client, **base, trigger="queue", elapsed_ms=4600)
    assert state(service, lab)["solved"]


# ---------------------------------------------------------------------------- reset
def test_reset_rotates_values_and_reseeds(env):
    client, service, workers, web = env
    lab = "ssti-adv-contract-layout"
    before = state(service, lab)["challenge"]
    token = before["node_token"]
    observe(client, worker="render-contracts", operation="layout.preview", output_text=token)
    assert state(service, lab)["solved"]
    r = client.post(f"/v1/labs/{lab}/reset", headers=ACADEMY).get_json()
    assert r["ok"] is True and r["solved"] is False
    after = state(service, lab)["challenge"]
    assert after["node_token"] != before["node_token"]
    assert workers["render-contracts"].seed["node_token"] == after["node_token"]
    assert web.restored[-1] == ["document_layouts"]
    assert lab_json(client, lab)["activity"] == []
    # the old token no longer counts
    observe(client, worker="render-contracts", operation="layout.preview", output_text=token)
    assert not state(service, lab)["solved"]


def test_reset_with_worker_offline_reseeds_later(env):
    client, service, workers, _web = env
    lab = service.lab("ssti-adv-contract-layout")
    service.sync_worker(lab)
    workers["render-contracts"].online = False
    r = client.post(f"/v1/labs/{lab.lab_id}/reset", headers=ACADEMY).get_json()
    assert r["ok"] is False and r["problems"]
    assert state(service, lab.lab_id)["needs_seed"]
    workers["render-contracts"].online = True
    service.reconcile_once()
    assert not state(service, lab.lab_id)["needs_seed"]
    assert workers["render-contracts"].seed["node_token"] == state(service, lab.lab_id)["challenge"]["node_token"]


def test_reset_all(env):
    client, service, workers, web = env
    tokens = {lab.lab_id: state(service, lab.lab_id)["challenge"]["node_token"] for lab in service.labs}
    r = client.post("/v1/reset-all", headers=ACADEMY).get_json()
    assert r["ok"] is True and len(r["labs"]) == len(service.labs)
    assert web.restored[-1] == "all"
    for lab in service.labs:
        assert state(service, lab.lab_id)["challenge"]["node_token"] != tokens[lab.lab_id]


# ---------------------------------------------------------------------------- reconciler
def test_reconciler_reseeds_restarted_worker_with_stored_values(env):
    _client, service, workers, _web = env
    service.reconcile_once()
    lab = "ssti-blind-workflow-notification"
    stored = state(service, lab)["challenge"]
    worker = workers["render-notify"]
    assert worker.seed["values"]["relay_password"] == stored["values"]["relay_password"]
    # the worker restarts: it forgets its seed
    worker.seeded = False
    worker.seed = None
    service.reconcile_once()
    assert worker.seed["values"]["relay_password"] == stored["values"]["relay_password"]
    assert state(service, lab)["challenge"] == stored          # values were not rotated


def test_reconciler_fixes_mode_mismatch(env):
    _client, service, workers, _web = env
    service.set_mode(service.lab("ssti-basic-invoice-note"), "secure")
    worker = workers["render-invoice"]
    worker.mode = "vulnerable"            # e.g. the container was recreated
    service.reconcile_once()
    assert worker.mode == "secure"


def test_launch_switches_back_to_vulnerable(env):
    client, service, workers, _web = env
    service.set_mode(service.lab("ssti-basic-invoice-note"), "secure")
    r = client.post("/v1/labs/ssti-basic-invoice-note/launch", headers=ACADEMY).get_json()
    assert r["mode"] == "vulnerable" and workers["render-invoice"].mode == "vulnerable"
    assert r["worker_online"] and r["seeded"]


def test_environment_and_worker_info(env):
    client, service, workers, web = env
    service.reconcile_once()
    data = client.get("/v1/environment", headers=ACADEMY).get_json()
    assert data["web"] is True and data["workers"]["render-invoice"]["online"] is True
    info = client.get("/v1/workers/render-invoice/info", headers=ACADEMY).get_json()
    assert info["uid"] == 10001
    assert client.get("/v1/workers/unknown/info", headers=ACADEMY).status_code == 404


# ---------------------------------------------------------------------------- authentication
def test_tokens_required(env):
    client, *_ = env
    assert client.get("/healthz").status_code == 200
    assert client.post("/v1/observations", json={"worker": "render-invoice"}).status_code == 401
    assert client.post("/v1/observations", json={}, headers=ACADEMY).status_code == 401
    assert client.get("/v1/labs").status_code == 401
    assert client.get("/v1/labs", headers=OBSERVER).status_code == 401
    for path in ("/v1/labs/ssti-basic-invoice-note/launch", "/v1/labs/ssti-basic-invoice-note/reset",
                 "/v1/labs/ssti-basic-invoice-note/submit", "/v1/reset-all"):
        assert client.post(path, headers={"X-Academy-Token": "wrong"}).status_code == 401
    assert client.get("/v1/environment").status_code == 401
    assert client.get("/v1/labs/nope", headers=ACADEMY).status_code == 404


def test_bad_observation_body(env):
    client, *_ = env
    assert client.post("/v1/observations", data="x", headers=OBSERVER).status_code == 400
    assert client.post("/v1/observations", json={"inputs": []}, headers=OBSERVER).status_code == 400


def test_appears_in_inputs():
    assert appears_in_inputs("123", {"a": "x123y"})
    assert appears_in_inputs("1234", {"a": "12", "b": "34"})
    assert not appears_in_inputs("1234", {"a": "{{ 1200+34 }}"})
    assert not appears_in_inputs("", {"a": ""})


def test_observation_parsing():
    obs = Observation.from_json({"worker": "w", "inputs": {"n": 5}, "elapsed_ms": "12.7", "output_text": None})
    assert obs.inputs == {"n": "5"} and obs.elapsed_ms == 12 and obs.output_text == ""
