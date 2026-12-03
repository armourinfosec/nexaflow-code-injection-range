"""The SOAP services in front of the Very Hard and Insane SOAP labs (SOAP-VH-01 … SOAP-INS-04).

NexaFlow's side of each lab is ordinary integration work, identical in both builds: the version 2 services and the
XML firewall in front of them (rules on the parsed message, rules on the raw request), MTOM packages, request
encodings, operations only the WSDLs list, ApprovalService's service-account WS-Security, and the role pages
behind the chains (contract layouts, approval integrations, partner rate cards, partner triggers). Every handler
reads the request, loads records and hands the values to the lab's service (workers.call); nothing here renders
or evaluates (test_static_guard). The tests use the stubbed services of conftest.py.
"""
from __future__ import annotations

import re

import pytest

from nexaflow.api import keys
from nexaflow.soap import mtom
from nexaflow.soap.firewall import message_text
from test_pages import TRAINING_WORDS
from test_soap import NS, PASSWORD_TEXT, WSDL, envelope, fault, parsed, result, soap, wsse  # noqa: F401 - fixture

NS2 = {"documents": "urn:nexaflow:documents:v2", "reports": "urn:nexaflow:reports:v2",
       "templates": "urn:nexaflow:templates:v2", "rating": "urn:nexaflow:rating:v2", "approvals": "urn:nexaflow:approvals"}
XOP = "http://www.w3.org/2004/08/xop/include"
BRIDGE_PASSWORD = "c3" * 10                 # the password the stubbed approval service accepts for approvals-bridge


def calls(stub, op: str) -> list:
    return [body for name, body in stub.calls if name == op]


def assert_blocked(resp, rule: str) -> None:
    assert resp.status_code == 500 and resp.headers.get("X-Firewall-Rule") == rule, resp.get_data(as_text=True)[:600]
    assert fault(resp) == ("soap:Client", f"The request was blocked by the XML firewall (rule {rule}).")
    detail = parsed(resp).find(".//{urn:nexaflow:faults}error")
    assert detail is not None and detail.findtext("{urn:nexaflow:faults}code") == "request_blocked"
    assert detail.findtext("{urn:nexaflow:faults}rule") == rule


# ---------------------------------------------------------------------------- WSDLs and policies
def test_v2_wsdls_and_their_policies(app):
    client = app.test_client()
    documents = client.get("/soap/v2/DocumentService?wsdl").get_data(as_text=True)
    assert "wsoma:OptimizedMimeSerialization" in documents and 'URI="#DocumentServiceBindingPolicy"' in documents
    assert 'location="http://localhost/soap/v2/DocumentService"' in documents
    assert 'targetNamespace="urn:nexaflow:documents:v2"' in documents
    for name in ("v2/ReportService", "v2/TemplateService", "v2/RatingService", "DocumentService"):
        assert "OptimizedMimeSerialization" not in client.get(f"/soap/{name}?wsdl").get_data(as_text=True), name
    approvals = client.get("/soap/ApprovalService?wsdl").get_data(as_text=True)
    assert 'wsu:Id="ServiceAccountPolicy"' in approvals and "sp:UsernameToken" in approvals
    routing = approvals.split('<wsdl:operation name="EvaluateRouting">')
    assert len(routing) == 3 and 'URI="#ServiceAccountPolicy"' in routing[2].split("</wsdl:operation>")[0]
    for op in ("ListApprovals", "PreviewNotice"):
        binding = approvals.split(f'<wsdl:operation name="{op}">')[2].split("</wsdl:operation>")[0]
        assert "PolicyReference" not in binding, op
    listing = client.get("/soap").get_data(as_text=True)
    for name in ("v2/DocumentService", "v2/ReportService", "v2/TemplateService", "v2/RatingService",
                 "ApprovalService"):
        assert f"/soap/{name}?wsdl" in listing, name
        page = client.get(f"/soap/{name}").get_data(as_text=True)
        assert f"/soap/{name}?wsdl" in page and TRAINING_WORDS.search(page) is None, name
    assert client.get("/soap/v2/ContractService?wsdl").status_code == 404
    assert client.get("/soap/v3/DocumentService?wsdl").status_code == 404


# ---------------------------------------------------------------------------- SOAP-VH-01 DocumentService v2 and MTOM
def cover_note(note_xml: str) -> str:
    return (f'<d:RenderCoverNote xmlns:d="{NS2["documents"]}"><customerAccount>KRD-10053</customerAccount>'
            f"<subject>Your statement</subject><note>{note_xml}</note></d:RenderCoverNote>")


def mtom_package(root: str, parts: list[tuple[str, str, bytes]], *, start: str | None = "<root@nf>",
                 root_type: str = 'application/xop+xml; charset=UTF-8; type="text/xml"',
                 package_type: str = "application/xop+xml") -> tuple[bytes, str]:
    boundary = "MIMEBoundary_test"
    chunks = [f"--{boundary}\r\nContent-Type: {root_type}\r\nContent-ID: <root@nf>\r\n\r\n".encode() + root.encode()]
    for cid, ctype, content in parts:
        head = f"--{boundary}\r\nContent-Type: {ctype}\r\n" + (f"Content-ID: <{cid}>\r\n" if cid else "") + "\r\n"
        chunks.append(head.encode() + content)
    body = b"\r\n".join(chunks) + f"\r\n--{boundary}--\r\n".encode()
    content_type = (f'multipart/related; type="{package_type}"; ' + (f'start="{start}"; ' if start else "") +
                    f'start-info="text/xml"; boundary="{boundary}"')
    return body, content_type


def send_mtom(soap, body: bytes, content_type: str, service: str = "v2/DocumentService"):
    return soap(service, None, user="aisha.khan", raw=body, content_type=content_type,
                action=f"{NS2['documents']}#RenderCoverNote")


INCLUDE = f'<xop:Include xmlns:xop="{XOP}" href="cid:note"/>'


def test_cover_note_passes_the_message_values(soap, stub):
    node = result(soap("v2/DocumentService", cover_note("Kind regards"), user="aisha.khan"), "RenderCoverNote",
                  NS2["documents"])
    assert re.fullmatch(r"KRD-10053/C\d{6}", node.findtext("reference"))
    assert "Kind regards" in node.findtext("coverNoteHtml")
    params = stub.last("cover_note.render")["params"]
    assert params["note"] == "Kind regards" and params["subject"] == "Your statement"
    assert params["customer"]["contact_name"] and params["sender"]["full_name"] == "Aisha Khan"
    assert params["letter"]["reference"] == node.findtext("reference") and params["org"]["name"]
    assert stub.observed("cover_note.render")["inputs"] == {"customerAccount": "KRD-10053",
                                                            "subject": "Your statement", "note": "Kind regards"}
    assert fault(soap("v2/DocumentService", cover_note("x"), user="leo.martins"))[1].startswith("Your role")
    listed = result(soap("v2/DocumentService", f'<d:ListDocuments xmlns:d="{NS2["documents"]}"><customerAccount>'
                         "KRD-10053</customerAccount></d:ListDocuments>", user="aisha.khan"), "ListDocuments",
                    NS2["documents"])
    assert listed.findall("document")
    soap12 = soap("v2/DocumentService", cover_note("x"), user="aisha.khan", version="1.2")
    assert soap12.status_code == 415


@pytest.mark.parametrize("note, rule", [
    ("{{ 7*7 }}", "DS-1101"), ("{% if 1 %}x{% endif %}", "DS-1102"), ("&#123;&#123; 7*7 }}", "DS-1101"),
    ("<![CDATA[{{ 7*7 }}]]>", "DS-1101"), ("｛｛ 7*7 ｝｝", "DS-1101"), ("{&#x25;", "DS-1102"),
    ("x" * 4_000, "DS-SIZE")])
def test_document_firewall_reads_the_parsed_message(soap, stub, note, rule):
    assert_blocked(soap("v2/DocumentService", cover_note(note), user="aisha.khan"), rule)
    utf16 = envelope(cover_note(note)).replace('encoding="utf-8"', 'encoding="UTF-16"').encode("utf-16")
    if rule != "DS-SIZE":
        assert_blocked(soap("v2/DocumentService", None, user="aisha.khan", raw=utf16,
                            content_type="text/xml; charset=utf-16"), rule)
    assert not calls(stub, "cover_note.render")


def test_mtom_attachments_are_put_back_after_the_firewall(soap, stub):
    for content, charset in (("{{ 7*7 }}", "UTF-8"), ("Grüße {% raw %}", "ISO-8859-1")):
        body, ctype = mtom_package(envelope(cover_note(INCLUDE)),
                                   [("note", f"text/plain; charset={charset}", content.encode(charset))])
        node = result(send_mtom(soap, body, ctype), "RenderCoverNote", NS2["documents"])
        assert node.findtext("reference").startswith("KRD-10053/C")
        assert stub.last("cover_note.render")["params"]["note"] == content
        assert stub.observed("cover_note.render")["inputs"]["note"] == content
    # the start parameter may be left out: the root is then the first part
    body, ctype = mtom_package(envelope(cover_note(INCLUDE)), [("note", "text/plain", b"Hello")], start=None)
    result(send_mtom(soap, body, ctype), "RenderCoverNote", NS2["documents"])
    # the root part is screened like any request
    body, ctype = mtom_package(envelope(cover_note("{{ 7*7 }}")), [("note", "text/plain", b"x")])
    assert_blocked(send_mtom(soap, body, ctype), "DS-1101")
    body, ctype = mtom_package(envelope(cover_note("x" * 4_000)), [])
    assert_blocked(send_mtom(soap, body, ctype), "DS-SIZE")


@pytest.mark.parametrize("change, message", [
    ({"package_type": "text/xml"}, 'MTOM messages are sent as multipart/related; type="application/xop+xml".'),
    ({"start": "<other@nf>"}, "The root part <other@nf> named by the start parameter is not in the MIME package."),
    ({"root_type": "text/xml"}, "The root part of an MTOM message is application/xop+xml, not text/xml."),
    ({"root_type": 'application/xop+xml; type="application/soap+xml"'}, "The root part's type must be text/xml."),
    ({"parts": [("", "text/plain", b"x")]}, "Every attachment of an MTOM message needs a Content-ID header."),
    ({"parts": [(f"p{i}", "text/plain", b"x") for i in range(10)]}, "An MTOM message holds at most 10 MIME parts."),
    ({"parts": [("other", "text/plain", b"x")]}, "The attachment cid:note is not part of this message."),
    ({"parts": [("note", "text/plain; charset=utf-8", b"\xff\xfe")]}, "The attachment cid:note is not valid utf-8 text."),
    ({"note": f"Dear {INCLUDE}"}, "An xop:Include replaces the whole content of its element."),
    ({"note": f'<xop:Include xmlns:xop="{XOP}" href="https://example.com/x"/>'},
     "xop:Include references an attachment with a cid: URI."),
])
def test_mtom_packages_are_checked(soap, stub, change, message):
    note = change.pop("note", INCLUDE)
    parts = change.pop("parts", [("note", "text/plain", b"Hello")])
    body, ctype = mtom_package(envelope(cover_note(note)), parts, **change)
    resp = send_mtom(soap, body, ctype)
    assert fault(resp) == ("soap:Client", message), resp.get_data(as_text=True)[:600]
    assert not calls(stub, "cover_note.render")


def test_only_mtom_services_take_mime_packages(soap, stub):
    body, ctype = mtom_package(envelope(cover_note(INCLUDE)), [("note", "text/plain", b"Hello")])
    for service in ("DocumentService", "v2/ReportService", "v2/RatingService"):
        resp = soap(service, None, user="aisha.khan", raw=body, content_type=ctype)
        assert resp.status_code == 415 and fault(resp)[0] == "soap:Client", service
    # without a package, an xop:Include has nothing to reference
    resp = soap("v2/DocumentService", cover_note(INCLUDE), user="aisha.khan")
    assert fault(resp) == ("soap:Client", "The attachment cid:note is not part of this message.")
    assert not stub.calls


def test_mtom_unpack_and_resolve():
    body, ctype = mtom_package("<root/>", [("a", "text/plain; charset=utf-8", b"one"), ("b%20c", "text/plain", b"2")])
    package = mtom.unpack(ctype, body, ("1.1",))
    assert package.root == b"<root/>" and package.version == "1.1" and set(package.parts) == {"a", "b%20c"}
    from defusedxml import ElementTree as ET
    element = ET.fromstring(f'<r xmlns:xop="{XOP}"><x><xop:Include href="cid:a"/></x><y>keep</y></r>')
    assert mtom.resolve(element, package.parts) == 1
    assert element.findtext("x") == "one" and element.findtext("y") == "keep" and not mtom.includes(element)


# ---------------------------------------------------------------------------- SOAP-VH-02 ReportService v2 and encodings
def footer(text_xml: str, report: int = 1) -> str:
    return (f'<r:RenderFooter xmlns:r="{NS2["reports"]}"><reportId>{report}</reportId>'
            f"<footer>{text_xml}</footer></r:RenderFooter>")


def test_footer_passes_the_report_and_the_text(soap, stub):
    node = result(soap("v2/ReportService", footer("{report.title} · {report.period}"), user="leo.martins"),
                  "RenderFooter", NS2["reports"])
    assert node.findtext("reportId") == "1" and node.findtext("title") and node.findtext("footerHtml")
    params = stub.last("report_footer.render")["params"]
    assert params["footer"] == "{report.title} · {report.period}" and set(params) == {"footer", "report"}
    assert set(params["report"]) == {"id", "title", "dataset", "period", "row_count", "generated_at", "owner"}
    assert params["report"]["id"] == "1" and params["report"]["period"]
    assert stub.observed("report_footer.render")["inputs"]["footer"] == "{report.title} · {report.period}"
    assert fault(soap("v2/ReportService", footer("x", report=999), user="leo.martins"))[1] == "Unknown report."
    assert fault(soap("v2/ReportService", footer("x"), user="aisha.khan"))[1].startswith("Your role")


@pytest.mark.parametrize("text_xml, rule", [
    ("{{ report.title }}", "RF-2101"), ("{report.title} {org.name}", "RF-2102"), ("CREDENTIALS", "RF-2103"),
    ("api_key", "RF-2104"), ("&#123;&#123; report.title }}", "RF-2101"), ("<![CDATA[{{ x }}]]>", "RF-2101"),
    ("{<!-- split -->{ x }}", "RF-2101"), ("&#x6F;rg", "RF-2102"), ("x" * 2_048, "RF-SIZE")])
def test_report_firewall_reads_the_raw_request(soap, stub, text_xml, rule):
    assert_blocked(soap("v2/ReportService", footer(text_xml), user="leo.martins"), rule)
    assert not stub.calls


def test_report_firewall_reads_utf8_only(soap, stub):
    data = envelope(footer("{{ org.name }}")).replace('encoding="utf-8"', 'encoding="UTF-16"')
    bom = chr(0xFEFF)
    for raw in (data.encode("utf-16"), (bom + data).encode("utf-16-be")):     # byte order mark, either order
        node = result(soap("v2/ReportService", None, user="leo.martins", raw=raw,
                           content_type="text/xml; charset=utf-16"), "RenderFooter", NS2["reports"])
        assert node.findtext("reportId") == "1"
        assert stub.last("report_footer.render")["params"]["footer"] == "{{ org.name }}"
    assert message_text("<a>&#123;&#123; x }}<![CDATA[ org ]]></a>".encode()) == " {{ x }} org  "
    assert "{{" not in message_text(envelope(footer("{{ x }}")).encode("utf-16"))


# ---------------------------------------------------------------------------- SOAP-VH-03 TemplateService v2 digest
def digest(subject: str, body: str) -> str:
    return (f'<t:QueueDigest xmlns:t="{NS2["templates"]}"><subject>{subject}</subject><body>{body}</body>'
            "</t:QueueDigest>")


def test_digest_is_accepted_whatever_the_service_answers(soap, stub):
    schedule = result(soap("v2/TemplateService", f'<t:GetDigestSchedule xmlns:t="{NS2["templates"]}"/>',
                           user="priya.raman"), "GetDigestSchedule", NS2["templates"])
    assert schedule.findtext("frequency") == "daily" and int(schedule.findtext("pendingRequests")) > 0
    node = result(soap("v2/TemplateService", digest("Approvals", "{{ approvals|length }} waiting"), user="priya.raman"),
                  "QueueDigest", NS2["templates"])
    assert node.findtext("accepted") == "true" and re.fullmatch(r"DG-\d{6}-[0-9A-F]{6}", node.findtext("reference"))
    params = stub.last("digest.queue")["params"]
    assert params["body"] == "{{ approvals|length }} waiting" and params["subject"] == "Approvals"
    assert 0 < len(params["sample"]["approvals"]) <= 5 and params["sample"]["approver"]["full_name"] == "Priya Raman"
    assert params["sample"]["workflow"]["name"] and "tenant" not in params["sample"]
    for answer in ((422, {"ok": False, "error": "Template error"}), (504, {"ok": False, "error": "timeout"})):
        stub.overrides["digest.queue"] = answer
        node = result(soap("v2/TemplateService", digest("A", "{{ x"), user="priya.raman"), "QueueDigest",
                      NS2["templates"])
        assert node.findtext("accepted") == "true" and "error" not in node.findtext("reference").lower()
    assert fault(soap("v2/TemplateService", digest("A", "B"), user="marcus.lindqvist"))[1].startswith("Your role")


@pytest.mark.parametrize("body, rule", [
    ("{{ tenant.mail_relay.PASSWORD }}", "TS-3101"), ("{{ tenant.mail_relay }}", "TS-3102"),
    ("{{ tenant['x'] }}", "TS-3103"), ("ｐａｓｓｗｏｒｄ", "TS-3101"),
    ("&#91;0]", "TS-3103"), ("x" * 301, "TS-LEN")])
def test_digest_firewall(soap, stub, body, rule):
    assert_blocked(soap("v2/TemplateService", digest("A", body), user="priya.raman"), rule)
    assert_blocked(soap("v2/TemplateService", digest(body, "B"), user="priya.raman"), rule)
    assert not stub.calls


# ---------------------------------------------------------------------------- SOAP-VH-04 RatingService v2
def quote_v2(formula_xml: str) -> str:
    return (f'<q:QuoteDiscountV2 xmlns:q="{NS2["rating"]}"><customerAccount>KRD-10053</customerAccount>'
            f"<subtotal>12500.00</subtotal><quantity>50</quantity><formula>{formula_xml}</formula></q:QuoteDiscountV2>")


def test_rating_v2_passes_the_formula(soap, stub):
    node = result(soap("v2/RatingService", quote_v2("subtotal * 0.05"), user="marcus.lindqvist"), "QuoteDiscountV2",
                  NS2["rating"])
    assert node.findtext("discount") == "625.0" and node.findtext("numeric") == "true"
    params = stub.last("rating.quote_v2")["params"]
    assert params["formula"] == "subtotal * 0.05" and params["quote"]["customer"]["segment"] == "Gold"
    # the firewall matches what it reads, without normalising it: fullwidth characters pass to the service as sent
    formula = "()._＿class_＿"
    result(soap("v2/RatingService", quote_v2(formula), user="marcus.lindqvist"), "QuoteDiscountV2", NS2["rating"])
    assert stub.last("rating.quote_v2")["params"]["formula"] == formula
    assert stub.observed("rating.quote_v2")["inputs"]["formula"] == formula
    assert fault(soap("v2/RatingService", quote_v2("1"), user="leo.martins"))[1].startswith("Your role")


@pytest.mark.parametrize("formula, rule", [
    ("().__class__", "RT2-4101"), ("()&#46;&#95;&#95;class&#95;&#95;", "RT2-4101"), ("IMPORT os", "RT2-4102"),
    ("Open('x')", "RT2-4103"), ("eval('1')", "RT2-4104"), ("exec", "RT2-4105"), ("getattr(1, 'x')", "RT2-4106"),
    ("subclasses", "RT2-4107"), ("globals", "RT2-4108"), ("builtins", "RT2-4109"), ("1+" * 200 + "1", "RT2-LEN")])
def test_rating_v2_firewall(soap, stub, formula, rule):
    assert_blocked(soap("v2/RatingService", quote_v2(formula), user="marcus.lindqvist"), rule)
    assert not stub.calls


# ---------------------------------------------------------------------------- SOAP-INS-01 ContractService additions
def contract_call(app, soap, body: str, user: str = "tom.becker"):
    key = keys.api_key(user, app.config["SECRET_KEY"])
    return soap("ContractService", body, user=None, header=wsse("Tom Becker", key))


def test_contracts_office_and_approval_conditions(app, soap, stub):
    office = result(contract_call(app, soap, '<c:GetContractsOffice xmlns:c="urn:nexaflow:contracts"/>'),
                    "GetContractsOffice", NS["contracts"]).find("office")
    assert office.findtext("approvalLimit") == "250000.00" and office.findtext("countersignKey") == "********"
    check = ('<c:CheckApprovalCondition xmlns:c="urn:nexaflow:contracts"><customerAccount>KRD-10053</customerAccount>'
             "<condition>{}</condition></c:CheckApprovalCondition>")
    node = result(contract_call(app, soap, check.format("contract.value &gt; office.approvalLimit")),
                  "CheckApprovalCondition", NS["contracts"])
    assert node.findtext("contractNumber") == "MSA-10053-26" and node.findtext("approved") == "true"
    params = stub.last("contract.approval_check")["params"]
    assert params["condition"] == "contract.value > office.approvalLimit" and "office" not in params["approval"]
    assert params["approval"]["contract"]["termMonths"] == 24 and params["approval"]["requestedBy"] == "Tom Becker"
    assert isinstance(params["approval"]["contract"]["value"], float)
    stub.overrides["contract.approval_check"] = (422, {"ok": False, "error": "The condition could not be evaluated."})
    resp = contract_call(app, soap, check.format("x y"))
    assert fault(resp) == ("soap:Client", "The condition could not be evaluated.")
    assert parsed(resp).find(".//{urn:nexaflow:faults}code").text == "invalid_condition"
    resp = contract_call(app, soap, check.format("x" * 501))
    assert fault(resp)[0] == "soap:Client" and len(calls(stub, "contract.approval_check")) == 2
    leo = keys.api_key("leo.martins", app.config["SECRET_KEY"])
    resp = soap("ContractService", check.format("true"), user=None, header=wsse("Leo", leo))
    assert fault(resp)[1].startswith("Your role")


def test_render_countersigned_passes_the_layout_id(app, soap, stub):
    render = ('<c:RenderCountersigned xmlns:c="urn:nexaflow:contracts"><layoutId>{}</layoutId>'
              "<customerAccount>KRD-10053</customerAccount></c:RenderCountersigned>")
    node = result(contract_call(app, soap, render.format("cl_1a2b3c4d")), "RenderCountersigned", NS["contracts"])
    assert node.findtext("countersigned") == "true" and "MSA-10053-26" in node.findtext("html")
    params = stub.last("contract.render_countersigned")["params"]
    assert params["id"] == "cl_1a2b3c4d" and params["signatory"] == "Tom Becker"
    assert params["contract"]["number"] == "MSA-10053-26" and params["customer"]["account_number"] == "KRD-10053"
    for bad in ("cl_XYZ", "../cl_1a2b3c4d", "et_0c5a71e2"):
        assert fault(contract_call(app, soap, render.format(bad)))[1] == "Unknown contract layout.", bad
    stub.overrides["contract.render_countersigned"] = (422, {"ok": False, "error": "Unknown contract layout."})
    assert fault(contract_call(app, soap, render.format("cl_00000000")))[1] == "Unknown contract layout."


def test_contract_layouts_page_uploads_with_a_countersignature(login, stub):
    b = login("tom.becker")
    page = b.text(b.get("/contracts/layouts"))
    assert "cl_1a2b3c4d" in page and "HMAC-SHA256" in page and TRAINING_WORDS.search(page) is None
    for countersignature in ("abc", "g" * 64):
        resp = b.post("/contracts/layouts", {"name": "MSA", "body": "<h1>${contract.number}</h1>",
                                             "countersignature": countersignature})
        assert resp.status_code == 400 and 'class="flash flash-error"' in b.text(resp)
    assert not calls(stub, "contract_layout.upload")
    resp = b.post("/contracts/layouts", {"name": "MSA", "body": "<h1>${contract.number}</h1>",
                                         "countersignature": "A" * 64}, follow_redirects=True)
    assert resp.status_code == 200 and "uploaded as cl_5e6f7a8b (countersigned)" in b.text(resp)
    params = stub.last("contract_layout.upload")["params"]
    assert params == {"name": "MSA", "body": "<h1>${contract.number}</h1>", "countersignature": "a" * 64,
                      "uploaded_by": "Tom Becker"}
    resp = b.post("/contracts/layouts", {"name": "Draft", "body": "x", "countersignature": ""}, follow_redirects=True)
    assert "uploaded as cl_5e6f7a8b (draft)" in b.text(resp)
    stub.overrides["contract_layout.upload"] = (422, {"ok": False, "error": "The countersignature does not match this layout."})
    resp = b.post("/contracts/layouts", {"name": "MSA", "body": "x", "countersignature": "b" * 64})
    assert resp.status_code == 400 and "The countersignature does not match this layout." in b.text(resp)
    assert login("priya.raman").get("/contracts/layouts").status_code == 403


# ---------------------------------------------------------------------------- SOAP-INS-02 ApprovalService
PREVIEW = (f'<a:PreviewNotice xmlns:a="{NS2["approvals"]}"><template>Request ${{notice.request.number}}</template>'
           "</a:PreviewNotice>")
ROUTE = (f'<a:EvaluateRouting xmlns:a="{NS2["approvals"]}"><condition>amount &gt; 5000</condition>'
         "</a:EvaluateRouting>")


def test_approval_service_takes_api_keys(soap, stub):
    listed = result(soap("ApprovalService", f'<a:ListApprovals xmlns:a="{NS2["approvals"]}"/>', user="priya.raman"),
                    "ListApprovals", NS2["approvals"])
    approvals = listed.findall("approval")
    assert approvals and all(a.findtext("status") == "pending" for a in approvals)
    node = result(soap("ApprovalService", PREVIEW, user="priya.raman"), "PreviewNotice", NS2["approvals"])
    assert node.findtext("requestNumber").startswith("PR-") and "notice.request.number" in node.findtext("html")
    params = stub.last("approval.notice_preview")["params"]
    assert params["template"] == "Request ${notice.request.number}" and params["notice"]["channel"] == "email"
    assert set(params["notice"]) == {"request", "approver", "channel"}
    assert params["notice"]["approver"]["full_name"] == "Priya Raman"
    resp = soap("ApprovalService", PREVIEW, user=None)
    assert resp.status_code == 401 and fault(resp)[1] == "Send your API key in the X-API-Key HTTP header."
    resp = soap("ApprovalService", PREVIEW, user="leo.martins")
    assert fault(resp)[1].startswith("Your role")
    unknown = PREVIEW.replace("<template>", "<requestNumber>PR-1999-0001</requestNumber><template>")
    assert fault(soap("ApprovalService", unknown, user="priya.raman"))[1] == "Unknown purchase request."


def test_evaluate_routing_takes_the_service_account_only(app, soap, stub):
    resp = soap("ApprovalService", ROUTE, user="priya.raman")
    assert fault(resp)[0] == "wsse:InvalidSecurity" and not stub.calls
    key = keys.api_key("priya.raman", app.config["SECRET_KEY"])
    for name, password in (("approvals-bridge", "0" * 20), ("priya.raman", key), ("approvals-bridge", key)):
        resp = soap("ApprovalService", ROUTE, user=None, header=wsse(name, password))
        assert resp.status_code == 500 and fault(resp) == (
            "wsse:FailedAuthentication", "The security token could not be authenticated or authorized."), name
    for header in (wsse("approvals-bridge", BRIDGE_PASSWORD, ptype=PASSWORD_TEXT.replace("Text", "Digest")),
                   wsse("", BRIDGE_PASSWORD), wsse("approvals-bridge", "")):
        assert fault(soap("ApprovalService", ROUTE, user=None, header=header))[0].startswith("wsse:"), header
    node = result(soap("ApprovalService", ROUTE, user=None, header=wsse("approvals-bridge", BRIDGE_PASSWORD)),
                  "EvaluateRouting", NS2["approvals"])
    assert node.findtext("matched") == "true" and node.findtext("requestNumber").startswith("PR-")
    params = stub.last("approval.bridge_route")["params"]
    assert params["account"] == "approvals-bridge" and params["password"] == BRIDGE_PASSWORD
    assert params["condition"] == "amount > 5000" and isinstance(params["request"]["amount"], float)
    assert set(params["request"]) == {"number", "amount", "currency", "department", "costCenter", "vendor",
                                      "category", "requester"}
    observed = stub.observed("approval.bridge_route")
    assert observed["inputs"] == {"account": "approvals-bridge", "requestNumber": params["request"]["number"],
                                  "condition": "amount > 5000"}
    assert BRIDGE_PASSWORD not in str(observed)
    # a person's API key does not open the service-account operation, and the account does not open the others
    resp = soap("ApprovalService", PREVIEW, user=None, header=wsse("approvals-bridge", BRIDGE_PASSWORD))
    assert resp.status_code == 401


def test_approval_integrations_page_shows_no_password(login):
    b = login("priya.raman")
    page = b.text(b.get("/approvals/integrations"))
    assert "approvals-bridge" in page and "/soap/ApprovalService" in page and "UsernameToken" in page
    assert BRIDGE_PASSWORD not in page and TRAINING_WORDS.search(page) is None
    assert login("marcus.lindqvist").get("/approvals/integrations").status_code == 403


# ---------------------------------------------------------------------------- SOAP-INS-03 RatingService additions
VALIDATE = ('<r:ValidateRateCard xmlns:r="urn:nexaflow:rating"><partnerCode>{}</partnerCode><name>Spring</name>'
            "<description>{}</description></r:ValidateRateCard>")
QUOTE_CARD = ('<r:QuoteWithRateCard xmlns:r="urn:nexaflow:rating"><rateCardId>{}</rateCardId><customerAccount>'
              "KRD-10053</customerAccount><subtotal>12500.00</subtotal><quantity>120</quantity></r:QuoteWithRateCard>")


def test_rate_cards_are_validated_and_quoted(soap, stub):
    node = result(soap("RatingService", VALIDATE.format("krp-nord", "{{ partner.name }} prices"),
                       user="marcus.lindqvist"), "ValidateRateCard", NS["rating"])
    assert node.findtext("partnerCode") == "KRP-NORD" and node.findtext("valid") == "true"
    params = stub.last("rate_card.validate")["params"]
    assert params == {"description": "{{ partner.name }} prices", "partner": "KRP-NORD",
                      "card": {"name": "Spring", "tier": "Standard", "currency": "GBP"}}
    stub.overrides["rate_card.validate"] = (422, {"ok": False, "error": "The description is not valid: ZeroDivisionError"})
    resp = soap("RatingService", VALIDATE.format("KRP-NORD", "{{ 1 // 0 }}"), user="marcus.lindqvist")
    assert fault(resp) == ("soap:Client", "The description is not valid: ZeroDivisionError")
    assert parsed(resp).find(".//{urn:nexaflow:faults}code").text == "invalid_rate_card"
    assert fault(soap("RatingService", VALIDATE.format("KRP NORD!", "x"), user="marcus.lindqvist"))[1] == \
        "Unknown partner."
    # the rating service's request policy covers the new operations too
    resp = soap("RatingService", VALIDATE.format("KRP-NORD", "{{ partner.__class__ }}"), user="marcus.lindqvist")
    assert fault(resp) == ("soap:Client", "The request was blocked by the request policy.")
    node = result(soap("RatingService", QUOTE_CARD.format("rc_1a2b3c4d"), user="marcus.lindqvist"),
                  "QuoteWithRateCard", NS["rating"])
    assert node.findtext("tier") == "Volume" and node.findtext("discount") == "500.0"
    params = stub.last("rate_card.quote")["params"]
    assert params["id"] == "rc_1a2b3c4d" and params["quote"]["quantity"] == 120
    assert params["quote"]["customer"]["segment"] == "Gold"
    assert fault(soap("RatingService", QUOTE_CARD.format("rc_nothex!"), user="marcus.lindqvist"))[1] == \
        "Unknown rate card."
    assert fault(soap("RatingService", VALIDATE.format("KRP-NORD", "x"), user="leo.martins"))[1].startswith("Your role")


def test_rate_cards_page_imports_csv(login, stub):
    b = login("marcus.lindqvist")
    page = b.text(b.get("/pricing/rate-cards"))
    assert "rc_1a2b3c4d" in page and "KRP-NORD" in page and TRAINING_WORDS.search(page) is None
    resp = b.post("/pricing/rate-cards", {"name": "Spring", "csv": " "})
    assert resp.status_code == 400 and not calls(stub, "rate_card.import")
    csv_text = "partner_code,partner_key,tier,min_quantity,discount_formula\nKRP-NORD,abc,Standard,0,0\n"
    resp = b.post("/pricing/rate-cards", {"name": "Spring", "csv": csv_text}, follow_redirects=True)
    assert resp.status_code == 200 and "imported as rc_5e6f7a8b (2 tiers for KRP-NORD)" in b.text(resp)
    params = stub.last("rate_card.import")["params"]
    assert params["name"] == "Spring" and params["imported_by"] == "Marcus Lindqvist"
    assert params["csv"].replace("\r\n", "\n") == csv_text
    stub.overrides["rate_card.import"] = (422, {"ok": False, "error": "Row 2: the partner key does not match KRP-NORD."})
    resp = b.post("/pricing/rate-cards", {"name": "Spring", "csv": csv_text})
    assert resp.status_code == 400 and "Row 2: the partner key does not match KRP-NORD." in b.text(resp)
    assert login("tom.becker").get("/pricing/rate-cards").status_code == 403


# ---------------------------------------------------------------------------- SOAP-INS-04 AutomationService additions
def test_triggers_are_described_and_fired(soap, stub):
    describe = ('<a:DescribeTrigger xmlns:a="urn:nexaflow:automation"><event>{}</event>'
                "<description>Invoice ${{record.invoice_number}}</description></a:DescribeTrigger>")
    node = result(soap("AutomationService", describe.format("invoice.paid"), user="priya.raman"), "DescribeTrigger",
                  NS["automation"])
    assert node.findtext("event") == "invoice.paid" and node.findtext("text") == "Invoice ${record.invoice_number}"
    params = stub.last("trigger.describe")["params"]
    assert params["description"] == "Invoice ${record.invoice_number}" and params["record"]["invoice_number"]
    assert set(params) == {"event", "description", "record"}
    assert fault(soap("AutomationService", describe.format("invoice.deleted"), user="priya.raman"))[1].startswith(
        "Unknown event.")
    fire = '<a:FireTrigger xmlns:a="urn:nexaflow:automation"><triggerId>{}</triggerId></a:FireTrigger>'
    node = result(soap("AutomationService", fire.format("trg_1a2b3c4d"), user="priya.raman"), "FireTrigger",
                  NS["automation"])
    assert node.findtext("verified") == "true" and [e.text for e in node.iter("entry")] == ["Payment received"]
    assert [a.text for a in node.iter("action")] == ["tag erp-paid"] and node.findtext("result") in ("", None)
    params = stub.last("trigger.fire")["params"]
    assert params["id"] == "trg_1a2b3c4d" and set(params["records"]) == {"invoice.paid", "invoice.overdue",
                                                                         "purchase_request.approved"}
    assert fault(soap("AutomationService", fire.format("trg_zz"), user="priya.raman"))[1] == "Unknown trigger."
    assert fault(soap("AutomationService", fire.format("trg_1a2b3c4d"), user="leo.martins"))[1].startswith("Your role")


def test_partner_triggers_page_registers_with_the_webhook_secret(login, stub):
    b = login("priya.raman")
    page = b.text(b.get("/automation/partner-triggers"))
    assert "trg_1a2b3c4d" in page and TRAINING_WORDS.search(page) is None
    for fields in ({"secret": "xyz"}, {"secret": "abc"}, {"event": "invoice.deleted"}, {"script": " "}):
        data = {"name": "Paid", "event": "invoice.paid", "script": "log('x');", "secret": "", **fields}
        resp = b.post("/automation/partner-triggers", data)
        assert resp.status_code == 400 and 'class="flash flash-error"' in b.text(resp), fields
    assert not calls(stub, "trigger.register")
    resp = b.post("/automation/partner-triggers", {"name": "Paid", "event": "invoice.paid", "script": "log('x');",
                                                   "secret": "AB" * 12}, follow_redirects=True)
    assert resp.status_code == 200 and "registered as trg_5e6f7a8b (verified)" in b.text(resp)
    params = stub.last("trigger.register")["params"]
    assert params["secret"] == "ab" * 12 and params["script"] == "log('x');" and params["registered_by"] == "Priya Raman"
    resp = b.post("/automation/partner-triggers", {"name": "Paid", "event": "invoice.paid", "script": "log('x');",
                                                   "secret": ""}, follow_redirects=True)
    assert "registered as trg_5e6f7a8b (unverified)" in b.text(resp)
    stub.overrides["trigger.register"] = (422, {"ok": False, "error": "The webhook secret does not match the integration."})
    resp = b.post("/automation/partner-triggers", {"name": "Paid", "event": "invoice.paid", "script": "x",
                                                   "secret": "cd" * 12})
    assert resp.status_code == 400 and "The webhook secret does not match the integration." in b.text(resp)
    assert login("marcus.lindqvist").get("/automation/partner-triggers").status_code == 403


# ---------------------------------------------------------------------------- navigation
@pytest.mark.parametrize("user, shown, hidden", [
    ("marcus.lindqvist", ["Partner rate cards"], ["Contract layouts", "Approval integrations", "Partner triggers"]),
    ("tom.becker", ["Contract layouts"], ["Partner rate cards", "Approval integrations", "Partner triggers"]),
    ("priya.raman", ["Approval integrations", "Partner triggers"], ["Partner rate cards", "Contract layouts"]),
    ("dana.okafor", ["Partner rate cards", "Contract layouts", "Approval integrations", "Partner triggers"], []),
    ("aisha.khan", [], ["Partner rate cards", "Contract layouts", "Approval integrations", "Partner triggers"]),
])
def test_navigation_shows_the_pages_by_role(login, stub, user, shown, hidden):
    b = login(user)
    page = b.text(b.get("/dashboard"))
    for label in shown:
        assert label in page, (user, label)
    for label in hidden:
        assert label not in page, (user, label)
