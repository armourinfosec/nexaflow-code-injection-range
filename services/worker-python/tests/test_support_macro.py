"""SSTI-08: a denylist in front of an unsandboxed Jinja2 environment versus the Jinja2 sandbox."""
from __future__ import annotations

from conftest import TOKEN, run
from payloads import MACRO_BLOCKED, MACRO_EXPLOIT, MACRO_LEGIT, MACRO_SAMPLE, localise

OP = "macro.preview"


def params(body: str) -> dict:
    return {"body": body, "sample": MACRO_SAMPLE}


def test_legitimate_macro_renders_the_same_in_both_modes(make_worker):
    vulnerable = run(make_worker("support_macro", "vulnerable"), OP, params(MACRO_LEGIT))
    secure = run(make_worker("support_macro", "secure"), OP, params(MACRO_LEGIT))
    assert vulnerable[0] == secure[0] == 200
    assert vulnerable[1]["result"] == secure[1]["result"]
    text = vulnerable[1]["result"]["text"]
    assert text.startswith("Hi Ingrid,") and "within 4 hours" in text and "Aisha Khan" in text


def test_denylist_blocks_the_obvious_payload(make_worker):
    status, body = run(make_worker("support_macro", "vulnerable"), OP, params(MACRO_BLOCKED))
    assert status == 422 and body["error"] == "This macro contains content that is not allowed."


def test_exploit_passes_the_denylist_and_reads_the_node_token(make_worker):
    assert "__" not in MACRO_EXPLOIT
    status, body = run(make_worker("support_macro", "vulnerable"), OP, params(localise(MACRO_EXPLOIT)))
    assert status == 200, body
    assert body["result"]["text"] == TOKEN


def test_sandbox_blocks_the_same_exploit(make_worker):
    status, body = run(make_worker("support_macro", "secure"), OP, params(localise(MACRO_EXPLOIT)))
    assert status == 422 and body["error"] == "The template could not be rendered."
    assert TOKEN not in str(body)
