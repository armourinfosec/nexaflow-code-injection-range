"""CI-01: discount formulas through eval() with empty builtins versus an AST interpreter."""
from __future__ import annotations

import pytest

from conftest import TOKEN, run
from payloads import PRICING_EXPLOIT, PRICING_LEGIT, PRICING_MEMORY, QUOTE, localise

OP = "pricing.test"


def params(formula: str) -> dict:
    return {"formula": formula, "quote": QUOTE}


@pytest.mark.parametrize("formula,expected", PRICING_LEGIT)
def test_legitimate_formulas_give_the_same_result_in_both_modes(make_worker, formula, expected):
    vulnerable = run(make_worker("pricing_rule", "vulnerable"), OP, params(formula))
    secure = run(make_worker("pricing_rule", "secure"), OP, params(formula))
    assert vulnerable[0] == secure[0] == 200
    assert vulnerable[1]["result"] == secure[1]["result"] == {"value": pytest.approx(expected), "numeric": True}


def test_exploit_reads_the_node_token_when_vulnerable(make_worker):
    status, body = run(make_worker("pricing_rule", "vulnerable"), OP, params(localise(PRICING_EXPLOIT)))
    assert status == 200, body
    assert body["result"] == {"value": repr(TOKEN), "numeric": False}


def test_exploit_is_rejected_by_the_secure_parser(make_worker):
    status, body = run(make_worker("pricing_rule", "secure"), OP, params(localise(PRICING_EXPLOIT)))
    assert status == 422 and body["error"] == "The rule is not valid: unsupported expression."
    assert TOKEN not in str(body)


@pytest.mark.parametrize("formula", [
    "__import__('os').getcwd()", "().__class__", "subtotal.__class__", "'a' * 10", "open('/etc/passwd')",
    "(lambda: 1)()", "[1 for x in (1,)]", "customer.__dict__", "round(subtotal, ndigits=2)", "2 ** 64",
])
def test_secure_parser_rejects_everything_outside_the_grammar(make_worker, formula):
    status, body = run(make_worker("pricing_rule", "secure"), OP, params(formula))
    assert status == 422 and body["error"] == "The rule is not valid: unsupported expression."


def test_syntax_errors(make_worker):
    status, body = run(make_worker("pricing_rule", "vulnerable"), OP, params("subtotal *"))
    assert status == 422 and body["error"].startswith("Rule error: invalid syntax")
    status, body = run(make_worker("pricing_rule", "secure"), OP, params("subtotal *"))
    assert status == 422 and body["error"] == "The rule is not valid: unsupported expression."


def test_memory_exhaustion_fails_and_the_worker_stays_healthy(make_worker):
    worker = make_worker("pricing_rule", "vulnerable")
    status, body = run(worker, OP, params(PRICING_MEMORY))
    assert status == 422 and "MemoryError" in body["error"]
    assert run(worker, OP, params(PRICING_LEGIT[0][0]))[0] == 200


def test_an_evaluation_that_kills_its_process_is_a_crash_not_a_timeout(make_worker):
    worker = make_worker("pricing_rule", "vulnerable")
    crash = ("[c for c in ().__class__.__base__.__subclasses__() if c.__name__ == 'catch_warnings'][0]()"
             "._module.__builtins__['__import__']('os')._exit(3)")
    status, body = run(worker, OP, params(crash))
    assert status == 500 and body["error"] == "The service could not complete the request."
    assert body["elapsed_ms"] < 2000
    assert run(worker, OP, params(PRICING_LEGIT[0][0]))[0] == 200
