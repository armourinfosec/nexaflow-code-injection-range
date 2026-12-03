"""Shared helpers for the end-to-end suite.

Runs inside the `e2e` container of the (test) compose project: NexaFlow and the Academy are reached through the
gateway exactly as a learner's browser reaches them; the validator's Academy API (same token as the Academy) is
used to reset labs, switch modes and read completion state.
"""
from __future__ import annotations

import html
import os
import re
import time
from pathlib import Path

import pytest
import requests
import yaml

APP = os.environ.get("APP_URL", "http://gateway:8080").rstrip("/")
ACADEMY = os.environ.get("ACADEMY_URL", "http://gateway:8090").rstrip("/")
VALIDATOR = os.environ.get("VALIDATOR_URL", "http://validator:7100").rstrip("/")
ACADEMY_TOKEN = os.environ.get("ACADEMY_TOKEN", "nexaflow-local-academy-token")
SERVICE_KEY = os.environ.get("SERVICE_KEY", "nexaflow-local-service-key")
PASSWORD = os.environ.get("LAB_ACCOUNT_PASSWORD", "NexaFlow!2026")
LABS_DIR = Path(os.environ.get("LABS_DIR", "/srv/labs"))
TIMEOUT = 60

ACCOUNTS = ["marcus.lindqvist", "tom.becker", "leo.martins", "priya.raman", "aisha.khan", "elena.rossi",
            "dana.okafor"]
WORKERS = ["render-invoice", "render-mail", "render-reports", "render-notify", "render-docs", "render-contracts",
           "render-campaigns", "render-support", "rules-pricing", "rules-forms", "calc-reports", "rules-approvals",
           "automation-runner", "api-quote-notes", "api-partner-message", "api-legacy-statement", "api-report-fields",
           "api-batch-notify", "api-ledger-cursor", "api-receipt-template", "api-internal-rules",
           "api-webhook-transform", "api-soap-letter", "api-soap-email", "api-soap-statement", "api-soap-validate",
           "api-soap-report", "api-soap-rating", "api-soap-clause", "api-soap-transform", "api-gql-title",
           "api-gql-snippet", "api-gql-deliverable", "api-gql-layout", "api-gql-columns", "api-gql-document",
           "api-gql-routing", "api-gql-transform", "api-vh-dialect", "api-vh-dry-run", "api-vh-routing",
           "api-vh-automation", "api-ins-pricing", "api-ins-exports", "api-ins-ledger", "api-ins-automation",
           "api-vh-cover-note", "api-vh-footer", "api-vh-digest", "api-vh-rating", "api-ins-contracts",
           "api-ins-bridge", "api-ins-rate-cards", "api-ins-triggers", "api-vh-layout", "api-vh-deliverability",
           "api-vh-email-blocks", "api-vh-themes", "api-ins-dashboards", "api-ins-helpdesk", "api-ins-inbound",
           "api-ins-delegation"]

TOKEN_RE = re.compile(r"\b[0-9a-f]{32}\b")
ERP_KEY_RE = re.compile(r"\berp-[0-9a-f]{24}\b")


def worker_key(name: str) -> str:
    return os.environ.get("WORKER_KEY_" + name.upper().replace("-", "_"), f"nexaflow-local-wk-{name}")


def manifests() -> dict[str, dict]:
    out = {}
    for path in sorted(LABS_DIR.glob("*/lab-manifest.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        out[data["id"]] = data
    return out


# ----------------------------------------------------------------------------- HTML helpers
_CSRF = [re.compile(r'name="csrf_token"\s+value="([^"]+)"'), re.compile(r'value="([^"]+)"\s+name="csrf_token"'),
         re.compile(r'<meta name="csrf-token" content="([^"]+)"')]


def csrf(page: str) -> str:
    for rx in _CSRF:
        m = rx.search(page)
        if m:
            return html.unescape(m.group(1))
    raise AssertionError("no CSRF token on page")


def srcdoc(page: str) -> str:
    """The rendered document NexaFlow shows in its preview frame (`iframe.doc-frame[srcdoc]`)."""
    m = re.search(r'<iframe class="doc-frame[^"]*"[^>]*\ssrcdoc="([^"]*)"', page)
    assert m, "no preview frame on the page:\n" + text_of(page)[:1500]
    return html.unescape(m.group(1))


def text_of(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", fragment))


def section(page: str, element_id: str) -> str:
    """Inner HTML of the element with this id (up to the end of the page if it cannot be balanced)."""
    m = re.search(rf'<(\w+)[^>]*\sid="{re.escape(element_id)}"[^>]*>', page)
    if not m:
        return ""
    tag, start = m.group(1), m.end()
    depth, pos = 1, start
    rx = re.compile(rf"<(/?){tag}\b[^>]*>")
    for t in rx.finditer(page, start):
        depth += -1 if t.group(1) else 1
        if depth == 0:
            return page[start:t.start()]
        pos = t.end()
    return page[start:]


def result_title(page: str) -> str:
    box = section(page, "rule-result")
    m = re.search(r'class="result-title[^"]*">(.*?)</div>', box, re.S)
    if m:
        return html.unescape(m.group(1))
    return text_of(box).strip()


def alerts(page: str) -> list[str]:
    return [text_of(m) .strip() for m in re.findall(r'<div class="alert alert-error"[^>]*>(.*?)</div>', page, re.S)]


# ----------------------------------------------------------------------------- clients
class App:
    """A NexaFlow browser session through the gateway."""

    def __init__(self, user: str | None = None):
        self.s = requests.Session()
        self.user = user
        if user:
            self.login(user)

    def login(self, user: str, password: str = PASSWORD) -> requests.Response:
        page = self.s.get(f"{APP}/login", timeout=TIMEOUT).text
        r = self.s.post(f"{APP}/login", data={"username": user, "password": password, "csrf_token": csrf(page)},
                        timeout=TIMEOUT, allow_redirects=False)
        assert r.status_code in (302, 303), f"login as {user} failed ({r.status_code})"
        return r

    def get(self, path: str, **kw) -> requests.Response:
        return self.s.get(APP + path, timeout=kw.pop("timeout", TIMEOUT), **kw)

    def post(self, path: str, data: dict, csrf_from: str | None = None, **kw) -> requests.Response:
        page = self.get(csrf_from or path).text
        body = {**data, "csrf_token": csrf(page)}
        return self.s.post(APP + path, data=body, timeout=kw.pop("timeout", TIMEOUT), **kw)


class Validator:
    """The validator's Academy API (what the dashboard uses)."""

    def __init__(self):
        self.s = requests.Session()
        self.s.headers["X-Academy-Token"] = ACADEMY_TOKEN

    def lab(self, lab_id: str) -> dict:
        r = self.s.get(f"{VALIDATOR}/v1/labs/{lab_id}", timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()

    def mode(self, lab_id: str, mode: str) -> dict:
        r = self.s.post(f"{VALIDATOR}/v1/labs/{lab_id}/mode", json={"mode": mode}, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()

    def reset(self, lab_id: str) -> dict:
        r = self.s.post(f"{VALIDATOR}/v1/labs/{lab_id}/reset", json={}, timeout=120)
        r.raise_for_status()
        return r.json()

    def submit(self, lab_id: str, **answer) -> dict:
        r = self.s.post(f"{VALIDATOR}/v1/labs/{lab_id}/submit", json=answer, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()

    def fresh(self, lab_id: str, mode: str = "vulnerable") -> dict:
        """The lab on the requested build, freshly reset (new secrets, NexaFlow data restored)."""
        self.mode(lab_id, mode)
        state = self.reset(lab_id)
        assert state.get("mode") == mode and not state.get("solved"), state
        return state

    def wait_solved(self, lab_id: str, timeout: float = 20) -> dict:
        deadline, state = time.time() + timeout, {}
        while time.time() < deadline:
            state = self.lab(lab_id)
            if state.get("solved"):
                return state
            time.sleep(0.5)
        return state

    def settle(self, lab_id: str, seconds: float = 2.5) -> dict:
        """Give fire-and-forget observations time to arrive, then read the state."""
        time.sleep(seconds)
        return self.lab(lab_id)


@pytest.fixture(scope="session")
def validator() -> Validator:
    return Validator()


@pytest.fixture(scope="session")
def labs() -> dict[str, dict]:
    return manifests()
