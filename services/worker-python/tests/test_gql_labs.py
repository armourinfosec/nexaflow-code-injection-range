"""GraphQL API labs on the Python image: GQL-01 report preview titles, GQL-03 notification delivery checks and
GQL-04 partner report headers. Legitimate input behaves the same in both builds, the exploit works on the
vulnerable implementation and fails on the secure one."""
from __future__ import annotations

import html
import string

from conftest import run
from nexaflow_worker.labs import api_gql_title

ALPHABET = string.ascii_lowercase + string.digits

# ---------------------------------------------------------------- GQL-01 report preview title (Jinja2)
PREVIEW_REPORT = {"id": "7", "name": "Sales & margin by region", "description": "Invoiced sales and gross margin by "
                  "sales region", "dataset": "invoices", "period": "November 2026", "owner": "Leo Martins",
                  "generated_at": "03 Dec 2026 09:00", "row_count": 3}
PREVIEW_ORG = {"name": "Kestrel Ridge Distribution", "legal_name": "Kestrel Ridge Distribution Ltd",
               "website": "www.kestrelridge.example"}
COLUMNS = ["Region", "Invoices", "Sales (GBP)", "Margin"]
ROWS = [["North", 42, "48,210.00", "31%"], ["Scotland", 17, "21,940.50", "28%"],
        ["Midlands & Wales", 29, "35,002.10", None]]
TITLE_LEGIT = "Regional sales, November 2026"
TITLE_EXPLOIT = "{{4817*2903}}"


def preview(make_worker, mode, title, **params):
    request = {"report": PREVIEW_REPORT, "title": title, "columns": COLUMNS, "rows": ROWS, "org": PREVIEW_ORG,
               **params}
    return run(make_worker("api_gql_title", mode), "api.gql.title", request)


def test_gql01_layout_has_one_title_slot_and_product_wording():
    layout = (api_gql_title.TEMPLATES_DIR / api_gql_title.LAYOUT_FILE).read_text("utf-8")
    assert layout.count("{{ title }}") == 1
    for word in ("lab", "exploit", "vulnerab", "payload", "inject", "sandbox"):
        assert word not in layout.lower(), word


def test_gql01_legitimate_preview_is_identical_in_both_builds(make_worker):
    for title in (TITLE_LEGIT, "", "   "):
        vulnerable, secure = preview(make_worker, "vulnerable", title), preview(make_worker, "secure", title)
        assert vulnerable[0] == secure[0] == 200 and vulnerable[1]["result"] == secure[1]["result"], title
    page = preview(make_worker, "secure", TITLE_LEGIT)[1]["result"]["html"]
    assert f">{TITLE_LEGIT}</h1>" in page and "Kestrel Ridge Distribution Ltd" in page
    assert "November 2026 &middot; 3 rows &middot; Leo Martins &middot; generated 03 Dec 2026 09:00" in page
    assert page.count("<th ") == 4 and ">Sales (GBP)</th>" in page and ">Midlands &amp; Wales</td>" in page
    assert ">35,002.10</td><td" in page and ">42</td>" in page
    assert ">Sales &amp; margin by region</h1>" in preview(make_worker, "secure", "")[1]["result"]["html"]


def test_gql01_title_is_template_source_when_vulnerable(make_worker):
    status, body = preview(make_worker, "vulnerable", TITLE_EXPLOIT)
    assert status == 200 and "13983751" in body["result"]["html"] and TITLE_EXPLOIT not in body["result"]["html"]
    status, body = preview(make_worker, "vulnerable", "Revenue for {{ report.period }}")
    assert ">Revenue for November 2026</h1>" in body["result"]["html"]
    status, body = preview(make_worker, "vulnerable", "{{ 7*'7' }}")
    assert "7777777" in body["result"]["html"]
    status, body = preview(make_worker, "vulnerable", "{{ 7*7 }")
    assert status == 422 and body["error"].startswith("Template error:")


def test_gql01_report_data_is_never_template_source(make_worker):
    report = {**PREVIEW_REPORT, "name": TITLE_EXPLOIT, "description": TITLE_EXPLOIT}
    for mode in ("vulnerable", "secure"):
        status, body = preview(make_worker, mode, "", report=report, columns=[TITLE_EXPLOIT], rows=[[TITLE_EXPLOIT]])
        assert status == 200 and "13983751" not in body["result"]["html"], mode
        assert body["result"]["html"].count(TITLE_EXPLOIT) == 4, mode


def test_gql01_secure_prints_the_title_as_text(make_worker):
    status, body = preview(make_worker, "secure", TITLE_EXPLOIT)
    assert status == 200 and f">{TITLE_EXPLOIT}</h1>" in body["result"]["html"]
    assert "13983751" not in body["result"]["html"]
    status, body = preview(make_worker, "secure", "<b>{{ 7*7 }}</b>")
    assert ">&lt;b&gt;{{ 7*7 }}&lt;/b&gt;</h1>" in body["result"]["html"]
    status, body = preview(make_worker, "secure", "{{ 7*7 }")
    assert status == 200 and ">{{ 7*7 }</h1>" in body["result"]["html"]


def test_gql01_input_limits(make_worker):
    columns = [f"col{i:02d}" + "x" * 70 for i in range(14)]
    rows = [[f"row {i:02d}"] for i in range(30)]
    for mode in ("vulnerable", "secure"):
        status, body = preview(make_worker, mode, "x" * 1001)
        assert status == 422 and body["error"] == "The title is longer than 1,000 characters.", mode
        assert preview(make_worker, mode, "x" * 1000)[0] == 200
        status, body = preview(make_worker, mode, TITLE_LEGIT, columns=columns, rows=rows)
        page = body["result"]["html"]
        assert status == 200 and page.count("<th ") == 12 and "col11" + "x" * 55 + "</th>" in page, mode
        assert "col12" not in page and "x" * 56 not in page, mode
        assert ">row 24</td>" in page and "row 25" not in page, mode
        for bad in ({"rows": "North"}, {"rows": ["North"]}, {"columns": "Region"}):
            status, body = preview(make_worker, mode, TITLE_LEGIT, **bad)
            assert status == 422 and body["error"] == "The request contains an invalid value.", (mode, bad)


# ---------------------------------------------------------------- GQL-03 notification deliverable (Jinja2, blind)
PASSWORD = "h3w7c0pz"
SAMPLE = {"request": {"number": "PR-2026-0042", "amount": 32000, "currency": "GBP", "department": "Finance",
                      "vendor": "Northgate Audit LLP", "requester": "Grace Ito"},
          "approver": {"full_name": "Priya Raman", "email": "priya.raman@kestrelridge.example"},
          "workflow": {"name": "Purchase request approval", "step": "Finance review"}}
BODY_LEGIT = "Hello {{ approver.full_name }}, {{ request.number }} needs your approval."


def deliverable(w, body, subject="Approval needed: {{ request.number }}"):
    status, result = run(w, "api.gql.deliverable", {"subject": subject, "body": body, "sample": SAMPLE})
    return status, (result.get("result") or {}).get("deliverable"), result


def deliverable_worker(make_worker, mode):
    return make_worker("api_gql_deliverable", mode, {"relay_password": PASSWORD})


def bit_check(index: int, bit: int) -> str:
    """Deliverable when bit `bit` of password[index]'s position in ALPHABET is set: 6 checks a character."""
    chars = "".join(c for i, c in enumerate(ALPHABET) if i >> bit & 1)
    return "{%% if tenant.mail_relay.password[%d] in '%s' %%}x{%% endif %%}" % (index, chars)


def extract(w) -> str:
    out = ""
    for index in range(8):
        position = sum(1 << bit for bit in range(6) if deliverable(w, bit_check(index, bit))[1])
        out += ALPHABET[position] if position < len(ALPHABET) else "?"
    return out


def test_gql03_legitimate_message_is_deliverable_in_both_builds(make_worker):
    for mode in ("vulnerable", "secure"):
        w = deliverable_worker(make_worker, mode)
        status, answer, result = deliverable(w, BODY_LEGIT)
        assert status == 200 and answer is True and result["result"] == {"deliverable": True}, mode
        assert deliverable(w, "{% if false %}x{% endif %}")[:2] == (200, False), mode
        assert deliverable(w, "{% if approver.email %}x{% endif %}")[:2] == (200, True), mode
        status, _, result = deliverable(w, "{% if %}")
        assert status == 422 and result["error"] == "The template could not be rendered.", mode


def test_gql03_relay_password_extracted_with_deliverable_checks_when_vulnerable(make_worker):
    w = deliverable_worker(make_worker, "vulnerable")
    assert deliverable(w, "{% if tenant.mail_relay.password[0] == 'h' %}x{% endif %}")[1] is True
    assert deliverable(w, "{% if tenant.mail_relay.password[0] == 'a' %}x{% endif %}")[1] is False
    assert extract(w) == PASSWORD


def test_gql03_secure_context_has_no_relay_password(make_worker):
    w = deliverable_worker(make_worker, "secure")
    assert len({deliverable(w, bit_check(index, bit))[:2] for index in range(8) for bit in range(6)}) == 1
    assert extract(w) != PASSWORD
    assert deliverable(w, "{{ ''.__class__.__mro__ }}")[0] == 422


def test_gql03_input_limits(make_worker):
    for mode in ("vulnerable", "secure"):
        w = deliverable_worker(make_worker, mode)
        status, _, result = deliverable(w, " ")
        assert status == 422 and result["error"] == "Enter a message body.", mode
        status, _, result = deliverable(w, "x" * 20_001)
        assert status == 422 and result["error"] == "The message body is longer than 20,000 characters.", mode
        assert deliverable(w, "x" * 20_000)[:2] == (200, True), mode
        status, _, result = deliverable(w, BODY_LEGIT, subject="x" * 501)
        assert status == 422 and result["error"] == "The subject is longer than 500 characters.", mode


# ---------------------------------------------------------------- GQL-04 partner report header (Django)
ERP_KEY = "erp-7c6b5a4938271605f4e3d2c1"
SETTINGS = {"locale": "en-GB", "timezone": "Europe/London", "currency": "GBP"}
LAYOUT_REPORT = {"id": "3", "name": "Partner sell-through", "title": "Partner sell-through, Q4 2026",
                 "description": "Units sold through reseller channels", "dataset": "orders", "period": "Q4 2026",
                 "row_count": "58", "generated_at": "03 Dec 2026 09:00", "owner": "Leo Martins"}
PARTNER_HEADER = ("<h1>{{ report.title }}</h1>\n<p class=\"meta\">{{ org.name }} &middot; {{ report.period }} "
                  "&middot; {{ report.row_count }} rows</p>")
LAYOUT_EXPLOIT = "{{ org.settings.connectors.erp.credentials.api_key }}"


def partner_header(make_worker, mode, template):
    w = make_worker("api_gql_layout", mode, {"erp_api_key": ERP_KEY})
    return run(w, "api.gql.layout", {"header": template, "report": LAYOUT_REPORT})


def test_gql04_partner_headers_are_identical_in_both_builds(make_worker):
    for template in (PARTNER_HEADER, "<h2>{{ report.name }}</h2><p>{{ org.legal_name }} · {{ org.website }} · "
                     "{{ org.settings.currency }} · {{ org.settings.locale }}</p>"):
        vulnerable, secure = partner_header(make_worker, "vulnerable", template), partner_header(make_worker, "secure", template)
        assert vulnerable[0] == secure[0] == 200 and vulnerable[1]["result"] == secure[1]["result"]
    page = partner_header(make_worker, "secure", PARTNER_HEADER)[1]["result"]["header_html"]
    assert "<h1>Partner sell-through, Q4 2026</h1>" in page
    assert "Kestrel Ridge Distribution Ltd &middot; Q4 2026 &middot; 58 rows" in page
    for mode in ("vulnerable", "secure"):
        assert partner_header(make_worker, mode, "{{ org.settings.timezone }}")[1]["result"]["header_html"] == "Europe/London"


def test_gql04_organisation_object_discloses_the_erp_key_when_vulnerable(make_worker):
    status, body = partner_header(make_worker, "vulnerable", "{{ org.settings.connectors }}")
    assert status == 200 and "&lt;Connector: SAP S/4HANA Cloud (connected)&gt;" in body["result"]["header_html"]
    status, body = partner_header(make_worker, "vulnerable", LAYOUT_EXPLOIT)
    assert status == 200 and body["result"]["header_html"] == ERP_KEY
    status, body = partner_header(make_worker, "vulnerable", "{{ org.settings.connectors.erp.credentials.client_id }}")
    assert body["result"]["header_html"] == "krd-partner-portal"
    status, body = partner_header(make_worker, "vulnerable", "{{ org.settings.connectors.crm.credentials.api_key }}")
    assert status == 200 and body["result"]["header_html"] == ""
    status, body = partner_header(make_worker, "vulnerable", "{% if %}")
    assert status == 422 and body["error"].startswith("Template error:")


def test_gql04_secure_view_model_holds_no_secret(make_worker):
    status, body = partner_header(make_worker, "secure", LAYOUT_EXPLOIT)
    assert status == 200 and body["result"]["header_html"] == ""
    status, body = partner_header(make_worker, "secure", "{{ org.settings }}")
    assert status == 200 and body["result"]["header_html"] == html.escape(str(SETTINGS))
    for template in ("{{ org }}", "{{ org.settings.connectors }}", "{{ org.settings.connectors.erp.credentials }}"):
        status, body = partner_header(make_worker, "secure", template)
        assert status == 200 and ERP_KEY not in str(body) and "Connector" not in str(body), template
    assert partner_header(make_worker, "secure", "{% if %}")[1]["error"] == "The template could not be rendered."


def test_gql04_input_limits(make_worker):
    for mode in ("vulnerable", "secure"):
        status, body = partner_header(make_worker, mode, " ")
        assert status == 422 and body["error"] == "Enter a header.", mode
        status, body = partner_header(make_worker, mode, "x" * 20_001)
        assert status == 422 and body["error"] == "The header is longer than 20,000 characters.", mode
        assert partner_header(make_worker, mode, "x" * 20_000)[0] == 200
