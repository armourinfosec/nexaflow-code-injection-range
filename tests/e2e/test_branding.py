"""NexaFlow shows no training wording or branding; the Academy shows both, plus the shared layout."""
from __future__ import annotations

import re

import pytest
import requests

from conftest import ACADEMY, ACCOUNTS, TIMEOUT, App, csrf, manifests

TRAINING_WORDS = re.compile(
    r"\b(labs?|training|vulnerab\w*|inject\w*|ssti|hints?|armour|academy|exploit\w*|payloads?|"
    r"jinja2?|twig|freemarker|django|spel|sandbox\w*|walkthrough|cwe)\b", re.I)


def visible_text(page: str) -> str:
    page = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
    page = re.sub(r'\ssrcdoc="[^"]*"', " ", page)
    return re.sub(r"<[^>]+>", " ", page)


@pytest.mark.parametrize("user", ACCOUNTS)
def test_nexaflow_pages_carry_no_training_wording(user):
    app = App(user)
    dashboard = app.get("/dashboard").text
    links = sorted({h for h in re.findall(r'href="(/[a-z][^"#?]*)"', dashboard)
                    if not h.startswith(("/static", "/logout"))})
    assert len(links) >= 5, links
    seen = 0
    for link in links:
        r = app.get(link)
        if r.status_code != 200:
            continue
        seen += 1
        hits = sorted({m.group(0).lower() for m in TRAINING_WORDS.finditer(visible_text(r.text))})
        assert not hits, f"{user} {link}: {hits}"
        assert "armour" not in r.text.lower()
    assert seen >= 5


def test_academy_shared_layout_and_brand():
    page = requests.get(f"{ACADEMY}/", timeout=TIMEOUT).text
    assert 'class="warning-bar"' in page and "Intentionally vulnerable training environment." in page
    assert 'alt="Armour Infosec"' in page and "armour-infosec-on-dark-320.png" in page
    assert "Code Injection Range" in page and "NexaFlow Security Academy" in page
    assert "armour-infosec-shield-32.png" in page and "data-theme-toggle" in page
    assert page.index("theme.js") < page.index("academy.css")
    assert page.count('class="card lab-card') == 62
    assert "REST API (17)" in page and "SOAP API (16)" in page and "GraphQL API (16)" in page


def test_academy_lab_pages_and_difficulties():
    labs = manifests()
    expected = {"beginner": 10, "intermediate": 14, "advanced": 14, "very-hard": 12, "insane": 12}
    counts = {}
    for lab_id, data in labs.items():
        counts[data["difficulty"]] = counts.get(data["difficulty"], 0) + 1
        r = requests.get(f"{ACADEMY}/labs/{lab_id}", timeout=TIMEOUT)
        assert r.status_code == 200, lab_id
        assert data["code"] in r.text and data["title"].split(":")[0] in r.text
        assert "script-src 'self'" in r.headers.get("Content-Security-Policy", "")
    assert counts == expected, counts


def test_academy_launch_lands_on_the_lab_start_page():
    s = requests.Session()
    labs = manifests()
    lab_id = "ssti-basic-invoice-note"
    page = s.get(f"{ACADEMY}/labs/{lab_id}", timeout=TIMEOUT).text
    r = s.post(f"{ACADEMY}/labs/{lab_id}/launch", data={"csrf_token": csrf(page)}, timeout=TIMEOUT,
               allow_redirects=False)
    assert r.status_code in (302, 303)
    assert r.headers["Location"].endswith(labs[lab_id]["application"]["start_path"])


def test_academy_docs_render():
    index = requests.get(f"{ACADEMY}/docs", timeout=TIMEOUT)
    assert index.status_code == 200
    for slug in ("architecture", "security-model", "execution-isolation", "lab-catalog", "remediation"):
        assert requests.get(f"{ACADEMY}/docs/{slug}", timeout=TIMEOUT).status_code == 200, slug
