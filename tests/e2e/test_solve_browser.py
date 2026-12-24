"""The solve notification in a real browser (headless Chromium), through the gateway.

templates/solve-notification.md: in a fresh browser, NexaFlow's "Solve messages On | Off" pill shows on every
page of the first tab that opens the app (a reload, another page) and not in a tab opened after it, where a
solve with the switch On still shows the toast and the banner. Picking On or Off in the pill sets the switch and
removes the pill, which stays gone after a reload of that tab.

A solve whose progress was cleared on the Academy does not show in an app tab opened after the clear, even while
another app tab is open (the shared worker asks the server again instead of repeating its own memory), and a new
solve after a reset still reaches both tabs.
"""
from __future__ import annotations

import time

import pytest
import requests
from playwright.sync_api import sync_playwright

import payloads as P
from conftest import ACADEMY, APP, PASSWORD, TIMEOUT, App, manifests, srcdoc
from test_progress_clear import Academy, solve_invoice_note

LAB = "ssti-basic-invoice-note"

# What notify.js draws, read from its shadow roots (it draws nothing outside them).
PILL = """() => {
  const end = document.querySelector("solve-notify");
  if (!end || !end.shadowRoot || end.hidden) return null;
  const pill = end.shadowRoot.querySelector(".pill");
  if (!pill || pill.getClientRects().length === 0) return null;
  return [...pill.querySelectorAll(".pill-btn")].map((b) => b.textContent + "=" + b.getAttribute("aria-pressed")).join(" ");
}"""
READY = """() => { const end = document.querySelector("solve-notify");
  return !!(end && end.shadowRoot && !end.hidden); }"""
BANNER = """() => {
  const top = document.querySelector("solve-notify-banner");
  const b = top && top.shadowRoot && top.shadowRoot.querySelector(".banner");
  return b && !b.hidden && !top.hidden ? b.textContent.replace(/\\s+/g, " ").trim() : null;
}"""
TOAST_FOR = """(title) => {
  const end = document.querySelector("solve-notify");
  return !!(end && end.shadowRoot && [...end.shadowRoot.querySelectorAll(".toast")].some((t) => t.textContent.includes(title)));
}"""


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--disable-dev-shm-usage"])
        yield b
        b.close()


@pytest.fixture()
def context(browser):
    requests.post(f"{ACADEMY}/__solve/settings", json={"in_app": True}, timeout=TIMEOUT)
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})     # a fresh browser: empty storage
    yield ctx
    ctx.close()
    requests.post(f"{ACADEMY}/__solve/settings", json={"in_app": True}, timeout=TIMEOUT)


def in_app() -> bool:
    return requests.get(f"{APP}/__solve/settings", timeout=TIMEOUT).json()["in_app"]


def pick(page, choice: str) -> None:
    """Click On or Off in the pill, as the learner does (Playwright's locators reach into open shadow roots)."""
    page.locator("solve-notify .pill .pill-btn", has_text=choice).click()


def poll(page, js: str, arg=None, timeout: float = 15):
    """Wait until `js` returns something truthy. Polled from here with page.evaluate: Playwright's
    wait_for_function re-evaluates with eval(), which NexaFlow's CSP (script-src 'self') rightly refuses, and the
    test must not switch the CSP off."""
    deadline = time.time() + timeout
    while True:
        value = page.evaluate(js) if arg is None else page.evaluate(js, arg)
        if value or time.time() > deadline:
            return value
        time.sleep(0.25)


def open_app(page, path: str) -> None:
    page.goto(f"{APP}{path}")
    assert poll(page, READY), "the solve script did not start"            # its stylesheet is in


def sign_in(page) -> None:
    open_app(page, "/login")
    page.fill("input[name=username]", "marcus.lindqvist")
    page.fill("input[name=password]", PASSWORD)
    with page.expect_navigation():
        page.click("form button[type=submit], form input[type=submit]")
    assert poll(page, READY), "the solve script did not start"


def test_the_pill_shows_on_every_page_of_the_first_tab_only(context):
    first = context.new_page()
    open_app(first, "/login")
    assert first.evaluate(PILL) == "On=true Off=false"                     # the first page of the first launch
    first.reload()
    assert poll(first, READY)
    assert first.evaluate(PILL) == "On=true Off=false"                     # a reload of that tab
    sign_in(first)
    open_app(first, f"/invoices/{P.INVOICE}")
    assert first.evaluate(PILL) == "On=true Off=false"                     # another page of that tab
    assert first.evaluate("() => localStorage.getItem('solve-notify:launched')") == "1"
    assert first.evaluate("() => sessionStorage.getItem('solve-notify:first-launch')") == "1"

    later = context.new_page()                                             # a tab opened after it
    open_app(later, "/login")
    later.wait_for_timeout(1500)
    assert later.evaluate(PILL) is None
    open_app(later, "/register")
    assert later.evaluate(PILL) is None
    assert first.evaluate(PILL) == "On=true Off=false"                     # the first tab keeps it


def test_a_later_tab_without_the_pill_still_shows_the_solve(context, validator):
    first = context.new_page()
    open_app(first, "/login")
    assert first.evaluate(PILL) is not None
    later = context.new_page()
    sign_in(later)
    open_app(later, f"/invoices/{P.INVOICE}")
    assert later.evaluate(PILL) is None
    assert requests.get(f"{APP}/__solve/settings", timeout=TIMEOUT).json() == {"in_app": True}

    state = validator.fresh(LAB)
    a, b = state["challenge"]["operands"]
    try:
        app = App("marcus.lindqvist")                                      # the solve, as the learner makes it
        r = app.post(f"/invoices/{P.INVOICE}/preview", {"customer_note": P.note_exploit(a, b)},
                     csrf_from=f"/invoices/{P.INVOICE}")
        assert str(a * b) in srcdoc(r.text)
        title = manifests()[LAB]["title"]
        assert poll(later, BANNER, timeout=20), "no banner in the later tab"
        assert title in later.evaluate(BANNER)
        assert "Congratulations, you solved the lab!" in later.evaluate(BANNER)
        assert poll(later, TOAST_FOR, arg=title, timeout=10), "no toast in the later tab"
        assert later.evaluate(PILL) is None                                # still no pill in that tab
    finally:
        validator.reset(LAB)


def test_picking_off_in_the_pill_sets_the_switch_and_the_pill_goes_for_good(context):
    page = context.new_page()
    open_app(page, "/login")
    assert page.evaluate(PILL) == "On=true Off=false"
    pick(page, "Off")
    deadline = time.time() + 5
    while in_app() and time.time() < deadline:
        time.sleep(0.2)
    assert in_app() is False                                               # the switch is Off for the range
    assert page.evaluate(PILL) is None                                     # the pill went at once
    assert page.evaluate("() => sessionStorage.getItem('solve-notify:first-launch')") is None
    page.reload()                                                          # a reload of that tab: no pill
    assert poll(page, READY)
    page.wait_for_timeout(1000)
    assert page.evaluate(PILL) is None
    open_app(page, "/register")                                            # nor on its other pages
    page.wait_for_timeout(1000)
    assert page.evaluate(PILL) is None
    assert in_app() is False


def test_picking_on_in_the_pill_removes_it_and_a_solve_still_shows(context, validator):
    assert requests.post(f"{ACADEMY}/__solve/settings", json={"in_app": False}, timeout=TIMEOUT).status_code == 204
    page = context.new_page()
    open_app(page, "/login")
    deadline = time.time() + 10                                            # the pill shows the switch as it is
    while page.evaluate(PILL) != "On=false Off=true" and time.time() < deadline:
        time.sleep(0.2)
    assert page.evaluate(PILL) == "On=false Off=true"
    pick(page, "On")
    deadline = time.time() + 5
    while not in_app() and time.time() < deadline:
        time.sleep(0.2)
    assert in_app() is True
    assert page.evaluate(PILL) is None
    sign_in(page)
    open_app(page, f"/invoices/{P.INVOICE}")
    page.wait_for_timeout(1000)
    assert page.evaluate(PILL) is None                                     # gone on that tab's other pages too

    state = validator.fresh(LAB)
    a, b = state["challenge"]["operands"]
    try:
        app = App("marcus.lindqvist")
        r = app.post(f"/invoices/{P.INVOICE}/preview", {"customer_note": P.note_exploit(a, b)},
                     csrf_from=f"/invoices/{P.INVOICE}")
        assert str(a * b) in srcdoc(r.text)
        title = manifests()[LAB]["title"]
        assert poll(page, BANNER, timeout=20), "no banner after picking On"
        assert title in page.evaluate(BANNER)
        assert poll(page, TOAST_FOR, arg=title, timeout=10), "no toast after picking On"
        assert page.evaluate(PILL) is None
    finally:
        validator.reset(LAB)


def test_a_tab_opened_after_progress_was_cleared_shows_no_cleared_solve(context, validator):
    academy = Academy()
    title = manifests()[LAB]["title"]
    validator.fresh(LAB)
    try:
        first = context.new_page()                                         # one app tab, open throughout
        sign_in(first)
        open_app(first, f"/invoices/{P.INVOICE}")
        solve_invoice_note(validator)
        assert poll(first, BANNER, timeout=20), "no banner in the open tab"
        assert title in first.evaluate(BANNER)
        assert poll(first, TOAST_FOR, arg=title, timeout=10), "no toast in the open tab"
        assert academy.wait_recorded(LAB)
        academy.clear(LAB)                                                 # the Progress page: Clear of that lab
        assert academy.status(LAB)["solve_cleared"] is True

        second = context.new_page()                                        # a new app tab in the same browser
        open_app(second, f"/invoices/{P.INVOICE}")
        shown = []
        end = time.time() + 6                                              # ample for the stream and its replay
        while time.time() < end:
            shown.append((second.evaluate(BANNER), second.evaluate(TOAST_FOR, title)))
            time.sleep(0.25)
        assert not any(banner for banner, _ in shown), "the cleared solve's banner showed in the new tab"
        assert not any(toast for _, toast in shown), "the cleared solve's toast showed in the new tab"

        # a new solve after a reset reaches both tabs
        validator.reset(LAB)
        deadline = time.time() + 15                                        # the first solve's toast has gone
        while first.evaluate(TOAST_FOR, title) and time.time() < deadline:
            time.sleep(0.25)
        assert not first.evaluate(TOAST_FOR, title)
        generation = solve_invoice_note(validator)
        for page in (first, second):
            assert poll(page, TOAST_FOR, arg=title, timeout=20), "the new solve did not reach every tab"
        assert poll(second, BANNER, timeout=5), "no banner for the new solve in the new tab"
        assert title in second.evaluate(BANNER)
        seen = first.evaluate("() => localStorage.getItem('solve-notify:seen')")
        assert f'"{LAB}:{generation}:' in seen
        assert academy.wait_recorded(LAB), "the new solve was not recorded"
    finally:
        validator.reset(LAB)
        academy.clear(LAB)
