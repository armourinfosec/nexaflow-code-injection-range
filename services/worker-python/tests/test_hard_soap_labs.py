"""Very Hard and Insane SOAP API labs on the Python image: SOAP-VH-01 cover notes, SOAP-VH-02 report footers,
SOAP-VH-04 discount formulas (v2) and SOAP-INS-03 partner rate cards. Legitimate use behaves the same in both
builds; every injection step of the exploit or chain works on the vulnerable implementation and fails on the
secure one."""
from __future__ import annotations

import unicodedata

from conftest import STATE_DIR, TOKEN, run
from nexaflow_worker.labs import api_ins_rate_cards as rate_cards
from nexaflow_worker.labs import chain

HEX = sorted("0123456789abcdef")
ERP_KEY = "erp-6b1d0c2e9f4a7358a1c0e2d4"
TOKEN_FILE = "/srv/worker/secrets/node-token"
ORG = {"name": "Kestrel Ridge Distribution", "legal_name": "Kestrel Ridge Distribution Ltd",
       "address": "Unit 7, Harrowgate Business Park, Leeds LS12 6DP", "support_email": "support@kestrelridge.example",
       "vat_number": "GB 284 6631 09", "website": "www.kestrelridge.example"}


def _binary_search(alphabet: list[str], prefix: str, at_least) -> str:
    """The largest character c of the alphabet with secret >= prefix + c (the oracle answers that question)."""
    low, high = 0, len(alphabet) - 1
    while low < high:
        mid = (low + high + 1) // 2
        if at_least(prefix + alphabet[mid]):
            low = mid
        else:
            high = mid - 1
    return alphabet[low]


# ---------------------------------------------------------------- SOAP-VH-01 cover notes (Jinja2)
LETTER = {"date": "03 Dec 2026", "reference": "KRD-10053/C261203"}
CUSTOMER = {"name": "Alder & Finch Engineering", "contact_name": "Hannah Reid", "address_line1": "63 Albion Street",
            "city": "Edinburgh", "postcode": "EH24 1DB", "country": "GB"}
SENDER = {"full_name": "Aisha Khan", "title": "Customer Success Manager", "company": "Kestrel Ridge Distribution",
          "email": "aisha.khan@kestrelridge.example"}
NOTE = ("Please find enclosed your renewal pack for 2027.\nThe price list is on page 3.\n\n"
        "Return the signed order form by 19 December & we will deliver in January.")
NOTE_EXPLOIT = "{{ 4817*2903 }}"


def cover_note(worker, note, subject="Your 2027 renewal pack"):
    return run(worker, "cover_note.render", {"subject": subject, "note": note, "letter": LETTER,
                                             "customer": CUSTOMER, "sender": SENDER, "org": ORG})


def test_vh01_legitimate_cover_note_is_identical_in_both_builds(make_worker):
    results = []
    for mode in ("vulnerable", "secure"):
        status, body = cover_note(make_worker("api_vh_cover_note", mode), NOTE)
        assert status == 200, (mode, body)
        results.append(body["result"])
    assert results[0] == results[1]
    html = results[0]["html"]
    assert "Dear Hannah Reid," in html and "Alder &amp; Finch Engineering" in html
    assert "<p>Please find enclosed your renewal pack for 2027.<br>The price list is on page 3.</p>" in html
    assert "<p>Return the signed order form by 19 December &amp; we will deliver in January.</p>" in html
    assert "Your 2027 renewal pack" in html and "Aisha Khan" in html and "KRD-10053/C261203" in html


def test_vh01_note_is_template_source_when_vulnerable(make_worker):
    worker = make_worker("api_vh_cover_note", "vulnerable")
    status, body = cover_note(worker, NOTE_EXPLOIT)
    assert status == 200 and "<p>13983751</p>" in body["result"]["html"]
    assert cover_note(worker, "Dear {{ customer.contact_name }}")[1]["result"]["html"].count("Hannah Reid") >= 3
    status, body = cover_note(worker, "{{ 7*7 }")
    assert status == 422 and body["error"].startswith("Template error:")
    status, body = cover_note(worker, "<b>{{ 7*'7' }}</b>")             # the note's markup is escaped, not its tags
    assert "&lt;b&gt;7777777&lt;/b&gt;" in body["result"]["html"]
    status, body = cover_note(worker, NOTE, subject=NOTE_EXPLOIT)       # the subject is always data
    assert status == 200 and "13983751" not in body["result"]["html"]


def test_vh01_secure_prints_the_note_as_text(make_worker):
    worker = make_worker("api_vh_cover_note", "secure")
    status, body = cover_note(worker, NOTE_EXPLOIT)
    assert status == 200 and "<p>{{ 4817*2903 }}</p>" in body["result"]["html"] and "13983751" not in body["result"]["html"]
    status, body = cover_note(worker, "{{ 7*7 }")
    assert status == 200 and "{{ 7*7 }" in body["result"]["html"]
    status, body = cover_note(worker, "<script>x</script>{% for x in range(3) %}")
    assert status == 200 and "&lt;script&gt;x&lt;/script&gt;{% for x in range(3) %}" in body["result"]["html"]


def test_vh01_input_limits(make_worker):
    for mode in ("vulnerable", "secure"):
        worker = make_worker("api_vh_cover_note", mode)
        assert cover_note(worker, "x" * 4001)[0] == 422
        assert cover_note(worker, " ")[1]["error"] == "Enter a note."
        assert cover_note(worker, NOTE, subject="")[1]["error"] == "Enter a subject."


# ---------------------------------------------------------------- SOAP-VH-02 report footers (Django)
REPORT = {"id": "3", "title": "Accounts receivable ageing", "dataset": "invoices", "period": "November 2026",
          "row_count": "42", "generated_at": "03 Dec 2026 09:12", "owner": "Leo Martins"}
FOOTER = "{report.title} · {report.period} · {report.row_count} rows · Confidential"


def footer(worker, text):
    return run(worker, "report_footer.render", {"footer": text, "report": REPORT})


def test_vh02_legitimate_footer_is_identical_in_both_builds(make_worker):
    results = []
    for mode in ("vulnerable", "secure"):
        status, body = footer(make_worker("api_vh_footer", mode, {"erp_api_key": ERP_KEY}), FOOTER)
        assert status == 200, (mode, body)
        results.append(body["result"])
    assert results[0] == results[1]
    html = results[0]["footer_html"]
    assert "Accounts receivable ageing · November 2026 · 42 rows · Confidential" in html
    assert html.startswith('<div class="nf-report-footer"') and html.endswith("</div>")
    for mode in ("vulnerable", "secure"):
        worker = make_worker("api_vh_footer", mode, {"erp_api_key": ERP_KEY})
        assert "Kestrel Ridge Distribution Ltd" in footer(worker, "{org.name} · {report.owner}")[1]["result"][
            "footer_html"]
        # the footer's own markup is kept; the fields it prints are escaped
        assert "<b>Accounts receivable ageing</b>" in footer(worker, "<b>{report.title}</b>")[1]["result"]["footer_html"]
        escaped = run(worker, "report_footer.render", {"footer": "{report.title}",
                                                       "report": {**REPORT, "title": "<i>Ageing</i>"}})
        assert "&lt;i&gt;Ageing&lt;/i&gt;" in escaped[1]["result"]["footer_html"]
        assert footer(worker, "x" * 1001)[0] == 422


def test_vh02_organisation_object_leaks_the_erp_key_when_vulnerable(make_worker):
    worker = make_worker("api_vh_footer", "vulnerable", {"erp_api_key": ERP_KEY})
    for payload in ("{{ org.connectors.erp.credentials }}", "{org.connectors.erp.credentials.api_key}",
                    "{{ org.connectors }}{{ org.connectors.erp.credentials.api_key }}"):
        status, body = footer(worker, payload)
        assert status == 200 and ERP_KEY in body["result"]["footer_html"], payload
    status, body = footer(worker, "{% if %}")
    assert status == 422 and body["error"].startswith("Template error:")


def test_vh02_secure_footer_has_no_connectors(make_worker):
    worker = make_worker("api_vh_footer", "secure", {"erp_api_key": ERP_KEY})
    for payload in ("{{ org.connectors.erp.credentials }}", "{org.connectors.erp.credentials.api_key}", "{{ org }}",
                    "{{ org.settings }}"):
        status, body = footer(worker, payload)
        assert status == 200 and ERP_KEY not in body["result"]["footer_html"], payload
    status, body = footer(worker, "{% if %}")
    assert status == 422 and body["error"] == "The template could not be rendered."


# ---------------------------------------------------------------- SOAP-VH-04 discount formulas v2 (Python eval)
QUOTE = {"subtotal": 12500.0, "quantity": 50, "customer": {"segment": "Gold", "region": "North", "years": 6}}
LEGIT = "subtotal * 0.05 if customer.segment == 'Gold' else 0"
FIREWALL_WORDS = ("__", "import", "open", "eval", "exec", "getattr", "subclasses", "globals", "builtins")
# Fullwidth low lines (U+FF3F) after an ASCII underscore, and fullwidth letters: Python normalises identifiers
# with NFKC, so these name __class__, __base__, __subclasses__, __name__ and __builtins__.
NFKC_ESCAPE = ("[c for c in ()._＿class_＿._＿base_＿._＿ｓubclasses_＿() if c._＿name_＿ == 'catch_warnings'][0]()"
               f"._module._＿ｂuiltins_＿['op'+'en']('{TOKEN_FILE}').read()")


def quote_v2(worker, formula):
    return run(worker, "rating.quote_v2", {"formula": formula, "quote": QUOTE})


def test_vh04_legitimate_formulas_in_both_builds(make_worker):
    for mode in ("vulnerable", "secure"):
        worker = make_worker("api_vh_rating", mode)
        status, body = quote_v2(worker, LEGIT)
        assert status == 200 and body["mode"] == mode and body["result"] == {"value": 625.0, "numeric": True}
        assert quote_v2(worker, "quantity >= 50 and customer.years > 5")[1]["result"] == {"value": True,
                                                                                           "numeric": False}, mode
        assert quote_v2(worker, "max(100, round(subtotal * 0.02))")[1]["result"]["value"] == 250, mode
        assert quote_v2(worker, "x" * 401)[0] == 422, mode
        assert quote_v2(worker, "subtotal *")[0] == 422, mode


def test_vh04_payload_passes_the_firewall_words_and_reads_the_node_token_when_vulnerable(make_worker):
    assert len(NFKC_ESCAPE) <= 400
    for word in FIREWALL_WORDS:
        assert word not in NFKC_ESCAPE.lower(), word
    normalised = unicodedata.normalize("NFKC", NFKC_ESCAPE)
    assert "().__class__.__base__.__subclasses__()" in normalised        # what the parser reads
    status, body = quote_v2(make_worker("api_vh_rating", "vulnerable"), NFKC_ESCAPE)
    assert status == 200 and TOKEN in body["result"]["value"] and body["result"]["numeric"] is False


def test_vh04_secure_interpreter_refuses_the_object_graph(make_worker):
    worker = make_worker("api_vh_rating", "secure")
    for formula in (NFKC_ESCAPE, "()._＿class_＿", "().__class__", "[c for c in (1, 2)]"):
        status, body = quote_v2(worker, formula)
        assert status == 422 and TOKEN not in body["error"], formula


# ---------------------------------------------------------------- SOAP-INS-03 partner rate cards (Jinja2 sandbox + eval)
CARD = {"name": "Nordvik 2027", "tier": "Volume", "currency": "GBP"}
DESCRIPTION = "{{ partner.name }} {{ card.tier }} prices ({{ card.currency }}), valid from January 2027."
KEY_AT_LEAST = "{%% if partner.key >= '%s' %%}{{ 1 // 0 }}{%% endif %%}"
HAS_KEY = "{% if partner.key is defined %}{{ 1 // 0 }}{% endif %}"
ESCAPE = ("[c for c in ().__class__.__base__.__subclasses__() if c.__name__ == 'catch_warnings'][0]()"
          f"._module.__builtins__['open']('{TOKEN_FILE}').read()")
CARD_QUOTE = {"subtotal": 2520.0, "quantity": 120, "customer": {"segment": "Gold", "region": "North", "years": 6}}


def validate(worker, description, partner="KRP-NORD"):
    return run(worker, "rate_card.validate", {"description": description, "partner": partner, "card": CARD})


def card_csv(key: str, formula: str = "subtotal * 0.06", code: str = "KRP-NORD") -> str:
    return ("partner_code,partner_key,tier,min_quantity,discount_formula\n"
            f"{code},{key},Standard,0,subtotal * 0.02\n"
            f"{code},{key},Volume,100,\"{formula}\"\n"
            f"{code},{key},Pallet,500,subtotal * 0.1\n")


def import_card(worker, csv_text: str, name: str = "Nordvik 2027"):
    return run(worker, "rate_card.import", {"name": name, "csv": csv_text, "imported_by": "Marcus Lindqvist"})


def test_ins03_legitimate_validation_import_list_and_quote_in_both_builds(make_worker):
    for mode in ("vulnerable", "secure"):
        worker = make_worker("api_ins_rate_cards", mode)
        key = rate_cards.partner_key(STATE_DIR, "KRP-NORD")
        assert len(key) == 16 and TOKEN not in key
        status, body = validate(worker, DESCRIPTION)
        assert status == 200 and body["result"] == {"valid": True}, mode
        status, body = validate(worker, "{{ partner.name ")
        assert status == 422 and body["error"] == "The description is not valid: TemplateSyntaxError", mode
        assert validate(worker, DESCRIPTION, partner="KRP-NOPE")[1]["error"] == "Unknown partner.", mode
        listed = run(worker, "rate_card.list", {})[1]["result"]
        assert listed == {"cards": [], "partners": rate_cards.PARTNERS}, mode
        status, body = import_card(worker, card_csv(key, "subtotal * 0.06 if quantity >= 100 else subtotal * 0.04"))
        assert status == 200 and body["result"]["id"].startswith("rc_") and body["result"]["tiers"] == 3, mode
        assert body["result"]["partner_code"] == "KRP-NORD"
        card_id = body["result"]["id"]
        cards = run(worker, "rate_card.list", {})[1]["result"]["cards"]
        assert [(c["id"], c["name"], c["tiers"], c["partner_name"]) for c in cards] == [
            (card_id, "Nordvik 2027", 3, "Nordvik Distribution")], mode
        status, body = run(worker, "rate_card.quote", {"id": card_id, "quote": CARD_QUOTE})
        assert status == 200 and body["result"] == {"card": card_id, "tier": "Volume", "value": 151.2,
                                                    "numeric": True}, mode
        small = {**CARD_QUOTE, "quantity": 10}
        assert run(worker, "rate_card.quote", {"id": card_id, "quote": small})[1]["result"]["tier"] == "Standard"
        large = {**CARD_QUOTE, "quantity": 900}
        assert run(worker, "rate_card.quote", {"id": card_id, "quote": large})[1]["result"]["value"] == 252.0
        status, body = run(worker, "rate_card.quote", {"id": "rc_00000000", "quote": CARD_QUOTE})
        assert status == 422 and body["error"] == "Unknown rate card.", mode


def test_ins03_import_checks_every_row_in_both_builds(make_worker):
    for mode in ("vulnerable", "secure"):
        worker = make_worker("api_ins_rate_cards", mode)
        key = rate_cards.partner_key(STATE_DIR, "KRP-NORD")
        status, body = import_card(worker, card_csv("0" * 16))
        assert status == 422 and body["error"] == "Row 2: the partner key does not match KRP-NORD.", mode
        alba = rate_cards.partner_key(STATE_DIR, "KRP-ALBA")
        assert alba != key
        assert import_card(worker, card_csv(alba))[1]["error"] == "Row 2: the partner key does not match KRP-NORD."
        assert import_card(worker, card_csv(alba, code="KRP-ALBA"))[0] == 200
        mixed = card_csv(key) + f"KRP-ALBA,{alba},Extra,900,subtotal * 0.2\n"
        assert import_card(worker, mixed)[1]["error"] == "Row 5: a rate card holds the tiers of one partner."
        assert import_card(worker, "tier,formula\nA,1\n")[1]["error"].startswith("The first line must be the header")
        assert import_card(worker, "partner_code,partner_key,tier,min_quantity,discount_formula\n")[1]["error"] == \
            "The rate card has no tiers."
        assert import_card(worker, card_csv(key).replace(",100,", ",many,"))[1]["error"] == \
            "Row 3: min_quantity must be a whole number."
        assert import_card(worker, card_csv(key, "x" * 501))[0] == 422
        assert import_card(worker, card_csv(key, code="KRP-NOPE"))[1]["error"] == "Row 2: unknown partner KRP-NOPE."


def test_ins03_description_check_is_an_oracle_for_the_partner_key_when_vulnerable(make_worker):
    worker = make_worker("api_ins_rate_cards", "vulnerable")
    assert validate(worker, "{% if 1 == 2 %}{{ 1 // 0 }}{% endif %}")[0] == 200          # false: valid
    status, body = validate(worker, "{% if 1 == 1 %}{{ 1 // 0 }}{% endif %}")             # true: a fault
    assert status == 422 and body["error"] == "The description is not valid: ZeroDivisionError"
    assert validate(worker, HAS_KEY)[0] == 422
    found = ""
    for _ in range(16):
        found += _binary_search(HEX, found, lambda candidate: validate(worker, KEY_AT_LEAST % candidate)[0] == 422)
    key = rate_cards.partner_key(STATE_DIR, "KRP-NORD")
    assert found == key and TOKEN not in found
    assert validate(worker, "{%% if partner.key == '%s' %%}{{ 1 // 0 }}{%% endif %%}" % found)[0] == 422
    for word in ("__", "import", "open("):                  # the rating service's request policy
        assert word not in KEY_AT_LEAST
    # the sandbox itself holds
    status, body = validate(worker, "{{ ''.__class__.__mro__[1].__subclasses__() }}")
    assert status == 422 and body["error"] == "The description is not valid: SecurityError"


def test_ins03_chain_reaches_the_node_token_when_vulnerable(make_worker):
    worker = make_worker("api_ins_rate_cards", "vulnerable")
    key = rate_cards.partner_key(STATE_DIR, "KRP-NORD")
    status, body = import_card(worker, card_csv(key, ESCAPE.replace('"', '""')))
    assert status == 200, body
    status, body = run(worker, "rate_card.quote", {"id": body["result"]["id"], "quote": CARD_QUOTE})
    assert status == 200 and TOKEN in body["result"]["value"] and body["result"]["tier"] == "Volume"


def test_ins03_secure_build_blocks_both_injection_steps(make_worker):
    worker = make_worker("api_ins_rate_cards", "secure")
    assert validate(worker, HAS_KEY)[0] == 200
    key = rate_cards.partner_key(STATE_DIR, "KRP-NORD")
    assert validate(worker, "{%% if partner.key == '%s' %%}{{ 1 // 0 }}{%% endif %%}" % key)[0] == 200
    for candidate in ("0", "8", "f"):                        # no key to compare: every comparison faults
        assert validate(worker, KEY_AT_LEAST % candidate)[0] == 422
    # with the key a card imports (an ordinary feature), but its formulas are interpreted, never evaluated
    status, body = import_card(worker, card_csv(key, ESCAPE.replace('"', '""')))
    assert status == 200
    status, body = run(worker, "rate_card.quote", {"id": body["result"]["id"], "quote": CARD_QUOTE})
    assert status == 422 and TOKEN not in body["error"]
    assert chain.node_token(STATE_DIR) == TOKEN
