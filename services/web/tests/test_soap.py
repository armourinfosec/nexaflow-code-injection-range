"""The SOAP services: WSDLs, envelopes, faults, authentication (API key and WS-Security), operation dispatch, and
how each operation hands the decoded request values to the service that owns it."""
from __future__ import annotations

import json
import pytest
from defusedxml import ElementTree as ET

from nexaflow.api import keys
from nexaflow.soap.services import SERVICES
from test_pages import TRAINING_WORDS

SOAP11 = "http://schemas.xmlsoap.org/soap/envelope/"
SOAP12 = "http://www.w3.org/2003/05/soap-envelope"
WSDL = "http://schemas.xmlsoap.org/wsdl/"
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
PASSWORD_TEXT = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordText"
NS = {"documents": "urn:nexaflow:documents", "templates": "urn:nexaflow:templates", "reports": "urn:nexaflow:reports",
      "rating": "urn:nexaflow:rating", "contracts": "urn:nexaflow:contracts", "automation": "urn:nexaflow:automation"}


def envelope(body: str, *, version: str = "1.1", header: str = "") -> str:
    ns = SOAP11 if version == "1.1" else SOAP12
    head = f"<s:Header>{header}</s:Header>" if header else ""
    return f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="{ns}">{head}<s:Body>{body}</s:Body></s:Envelope>'


def wsse(username: str, password: str, *, ptype: str = PASSWORD_TEXT) -> str:
    return (f'<wsse:Security xmlns:wsse="{WSSE}" s:mustUnderstand="1"><wsse:UsernameToken>'
            f'<wsse:Username>{username}</wsse:Username><wsse:Password Type="{ptype}">{password}</wsse:Password>'
            "</wsse:UsernameToken></wsse:Security>")


@pytest.fixture()
def soap(app):
    client = app.test_client()

    def call(service, body, *, user="marcus.lindqvist", action=None, version="1.1", header="", raw=None,
             content_type=None, headers=None):
        hdrs = dict(headers or {})
        if user is not None:
            hdrs.setdefault("X-API-Key", keys.api_key(user, app.config["SECRET_KEY"]))
        if version == "1.1":
            ctype = content_type or "text/xml; charset=utf-8"
            if action is not None:
                hdrs["SOAPAction"] = f'"{action}"'
        else:
            ctype = content_type or ("application/soap+xml; charset=utf-8" +
                                     (f'; action="{action}"' if action is not None else ""))
        data = raw if raw is not None else envelope(body, version=version, header=header)
        return client.post(f"/soap/{service}", data=data, headers=hdrs, content_type=ctype)

    return call


def parsed(resp):
    return ET.fromstring(resp.get_data())


def fault(resp) -> tuple[str, str]:
    """(code, message) of a SOAP 1.1 or 1.2 fault."""
    root = parsed(resp)
    f11 = root.find(f"{{{SOAP11}}}Body/{{{SOAP11}}}Fault")
    if f11 is not None:
        return f11.findtext("faultcode"), f11.findtext("faultstring")
    f12 = root.find(f"{{{SOAP12}}}Body/{{{SOAP12}}}Fault")
    assert f12 is not None, resp.get_data(as_text=True)[:500]
    sub = f12.findtext(f"{{{SOAP12}}}Code/{{{SOAP12}}}Subcode/{{{SOAP12}}}Value")
    code = f12.findtext(f"{{{SOAP12}}}Code/{{{SOAP12}}}Value")
    return (sub or code), f12.findtext(f"{{{SOAP12}}}Reason/{{{SOAP12}}}Text")


def result(resp, op: str, ns: str):
    assert resp.status_code == 200, resp.get_data(as_text=True)[:800]
    root = parsed(resp)
    node = root.find(f"{{{SOAP11}}}Body/{{{ns}}}{op}Response")
    if node is None:
        node = root.find(f"{{{SOAP12}}}Body/{{{ns}}}{op}Response")
    assert node is not None, resp.get_data(as_text=True)[:800]
    return node


# ---------------------------------------------------------------------------- WSDLs and the directory
def test_every_service_publishes_a_wsdl(app):
    client = app.test_client()
    expected = {
        "DocumentService": {"ListDocuments", "GetDocument", "RenderLetter", "RenderStatement"},
        "TemplateService": {"ListTemplates", "PreviewTemplate", "PreviewEmail", "ValidateTemplate"},
        "ReportService": {"ListReports", "RenderHeader"},
        "RatingService": {"GetCustomerRating", "QuoteDiscount", "ValidateRateCard", "QuoteWithRateCard"},
        "ContractService": {"ListClauses", "RenderClause", "GetContractsOffice", "CheckApprovalCondition",
                            "RenderCountersigned"},
        "AutomationService": {"ListEvents", "RunTransforms", "DescribeTrigger", "FireTrigger"},
        "ApprovalService": {"ListApprovals", "PreviewNotice", "EvaluateRouting"},
        "v2/DocumentService": {"ListDocuments", "RenderCoverNote"},
        "v2/TemplateService": {"GetDigestSchedule", "QueueDigest"},
        "v2/ReportService": {"ListReports", "RenderFooter"},
        "v2/RatingService": {"GetCustomerRating", "QuoteDiscountV2"},
    }
    assert set(SERVICES) == set(expected)
    for name, ops in expected.items():
        for query in ("?wsdl", "?WSDL"):
            resp = client.get(f"/soap/{name}{query}")
            assert resp.status_code == 200 and resp.mimetype == "text/xml", name
        text = resp.get_data(as_text=True)
        doc = ET.fromstring(resp.get_data())
        assert doc.tag == f"{{{WSDL}}}definitions" and doc.get("name") == name.removeprefix("v2/")
        listed = {o.get("name") for o in doc.iter(f"{{{WSDL}}}operation")}
        assert listed == ops, name
        address = doc.find(f".//{{{WSDL}}}port/{{http://schemas.xmlsoap.org/wsdl/soap/}}address")
        assert address.get("location") == f"http://localhost/soap/{name}"
        hit = TRAINING_WORDS.search(text)
        assert hit is None, (name, text[max(hit.start() - 60, 0):hit.end() + 60])
    doc = ET.fromstring(client.get("/soap/DocumentService?wsdl").get_data())
    ports = {p.get("name"): p for p in doc.iter(f"{{{WSDL}}}portType")}
    assert set(ports) == {"DocumentServiceSoapPortType", "DocumentServiceSoap12PortType"}
    soap11_ops = {o.get("name") for o in ports["DocumentServiceSoapPortType"]}
    soap12_ops = {o.get("name") for o in ports["DocumentServiceSoap12PortType"]}
    assert "RenderStatement" not in soap11_ops and "RenderStatement" in soap12_ops and "RenderLetter" in soap11_ops
    contract = client.get("/soap/ContractService?wsdl").get_data(as_text=True)
    assert "UsernameToken" in contract and "PolicyReference" in contract
    templates = client.get("/soap/TemplateService?wsdl").get_data(as_text=True)
    assert 'soapAction="urn:nexaflow:templates#PreviewEmail"' in templates
    assert templates.count('<xsd:element name="MessageTemplate">') == 1


def test_imported_layout_schema_and_service_pages(app):
    client = app.test_client()
    wsdl = client.get("/soap/ReportService?wsdl").get_data(as_text=True)
    assert 'namespace="urn:nexaflow:reports:layout:2019"' in wsdl and "?xsd=layout-2019" in wsdl
    resp = client.get("/soap/ReportService?xsd=layout-2019")
    schema = ET.fromstring(resp.get_data())
    assert schema.get("targetNamespace") == "urn:nexaflow:reports:layout:2019"
    assert {e.get("name") for e in schema} >= {"headerTemplate"}
    assert client.get("/soap/ReportService?xsd=nothing").status_code == 404
    listing = client.get("/soap").get_data(as_text=True)
    for name in SERVICES:
        assert f"/soap/{name}?wsdl" in listing
    page = client.get("/soap/RatingService")
    assert page.status_code == 200 and "QuoteDiscount" in page.get_data(as_text=True)
    for path in ("/soap", "/soap/RatingService", "/soap/ReportService?xsd=layout-2019"):
        text = client.get(path).get_data(as_text=True)
        assert TRAINING_WORDS.search(text) is None, path


def test_unknown_services_and_methods_answer_faults(app, soap):
    client = app.test_client()
    resp = client.get("/soap/BillingService?wsdl")
    assert resp.status_code == 404 and fault(resp)[0] == "soap:Client"
    resp = client.put("/soap/DocumentService", data="x")
    assert resp.status_code == 405 and resp.headers["Allow"] == "GET, POST" and fault(resp)[0] == "soap:Client"
    resp = client.post("/soap/DocumentService", data="x" * (300 * 1024), content_type="text/xml")
    assert resp.status_code == 413 and fault(resp)[0] == "soap:Client"


# ---------------------------------------------------------------------------- envelopes and faults
LIST_DOCUMENTS = '<d:ListDocuments xmlns:d="urn:nexaflow:documents"><customerAccount>KRD-10053</customerAccount></d:ListDocuments>'


def test_list_documents_by_body_element_and_by_action(soap):
    for action in (None, "", "urn:nexaflow:documents#ListDocuments"):
        node = result(soap("DocumentService", LIST_DOCUMENTS, user="aisha.khan", action=action), "ListDocuments",
                      NS["documents"])
        docs = node.findall("document")
        assert docs and all(d.findtext("id") and d.findtext("title") for d in docs)
    doc_id = docs[0].findtext("id")
    node = result(soap("DocumentService", f'<d:GetDocument xmlns:d="urn:nexaflow:documents"><documentId>{doc_id}'
                       "</documentId></d:GetDocument>", user="aisha.khan"), "GetDocument", NS["documents"])
    assert node.findtext("document/customerAccount") == "KRD-10053" and node.findtext("document/body")


@pytest.mark.parametrize("document", [
    '<?xml version="1.0"?><!DOCTYPE s:Envelope [<!ENTITY x "y">]><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>&x;</s:Body></s:Envelope>',
    '<?xml version="1.0"?><!DOCTYPE s:Envelope SYSTEM "http://example.com/a.dtd"><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body/></s:Envelope>',
    '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]><r>&b;</r>',
])
def test_dtds_and_entities_are_refused_with_a_fault(soap, stub, document):
    resp = soap("DocumentService", None, raw=document)
    code, message = fault(resp)
    assert resp.status_code == 500 and code == "soap:Client"
    assert message == "Document type declarations and entities are not allowed in SOAP messages."
    assert not stub.calls


def test_content_types_versions_and_actions(soap, stub):
    resp = soap("DocumentService", LIST_DOCUMENTS, content_type="application/json")
    assert resp.status_code == 415 and fault(resp)[0] == "soap:Client"
    resp = soap("RatingService", "<x/>", version="1.2")
    assert resp.status_code == 415 and "SOAP 1.1 messages only" in fault(resp)[1]
    resp = soap("DocumentService", LIST_DOCUMENTS, action="urn:nexaflow:documents#DeleteDocument")
    assert resp.status_code == 500
    assert fault(resp) == ("soap:Client", "Server did not recognize the value of HTTP Header SOAPAction: "
                                          "urn:nexaflow:documents#DeleteDocument.")
    resp = soap("DocumentService", '<d:Nothing xmlns:d="urn:nexaflow:documents"/>')
    assert fault(resp)[0] == "soap:Client" and "Unknown request element" in fault(resp)[1]
    resp = soap("DocumentService", "<ListDocuments><customerAccount>KRD-10053</customerAccount></ListDocuments>")
    assert "Unknown request element" in fault(resp)[1]
    resp = soap("DocumentService", LIST_DOCUMENTS, action="urn:nexaflow:documents#GetDocument")
    assert "does not match the operation GetDocument" in fault(resp)[1]
    # a SOAP 1.2 envelope sent as text/xml: VersionMismatch, answered in SOAP 1.2
    resp = soap("DocumentService", None, raw=envelope(LIST_DOCUMENTS, version="1.2"))
    assert fault(resp)[0] == "env:VersionMismatch"
    resp = soap("DocumentService", None, raw='<x:Envelope xmlns:x="urn:other"/>')
    assert fault(resp)[0] == "soap:VersionMismatch"
    for raw in ("<a><b></a>", "", "<Body/>", envelope(LIST_DOCUMENTS + LIST_DOCUMENTS)):
        resp = soap("DocumentService", None, raw=raw)
        assert resp.status_code == 500 and fault(resp)[0] == "soap:Client", raw
    resp = soap("DocumentService", LIST_DOCUMENTS, header='<t:Trace xmlns:t="urn:trace" s:mustUnderstand="1"/>')
    assert fault(resp)[0] == "soap:MustUnderstand"
    resp = soap("DocumentService", LIST_DOCUMENTS, user="aisha.khan", header='<t:Trace xmlns:t="urn:trace">1</t:Trace>')
    assert resp.status_code == 200
    assert not stub.calls


def test_soap12_faults_and_responses(soap):
    resp = soap("DocumentService", LIST_DOCUMENTS, user="aisha.khan", version="1.2")
    assert resp.mimetype == "application/soap+xml"
    result(resp, "ListDocuments", NS["documents"])
    resp = soap("DocumentService", LIST_DOCUMENTS, version="1.2", action="urn:nexaflow:documents#Nothing")
    assert resp.status_code == 400 and resp.mimetype == "application/soap+xml" and fault(resp)[0] == "env:Sender"
    resp = soap("DocumentService", LIST_DOCUMENTS, version="1.2", user=None)
    assert resp.status_code == 401 and fault(resp)[0] == "env:Sender"


def test_api_key_authentication(app, soap, stub):
    for headers in ({}, {"X-API-Key": "nfk_" + "0" * 32}, {"X-API-Key": "not-a-key"}):
        resp = soap("DocumentService", LIST_DOCUMENTS, user=None, headers=headers)
        assert resp.status_code == 401 and resp.headers["WWW-Authenticate"].startswith("Bearer")
        assert fault(resp)[0] == "soap:Client"
    bearer = keys.api_key("aisha.khan", app.config["SECRET_KEY"])
    resp = soap("DocumentService", LIST_DOCUMENTS, user=None, headers={"Authorization": f"Bearer {bearer}"})
    assert resp.status_code == 200
    resp = soap("DocumentService", LIST_DOCUMENTS, user="tom.becker")
    assert fault(resp) == ("soap:Client", "Your role does not include access to this operation.")
    assert not stub.calls


def test_service_failures_become_faults(soap, stub):
    body = ('<t:ValidateTemplate xmlns:t="urn:nexaflow:templates"><body>Hello</body></t:ValidateTemplate>')
    stub.overrides["api.soap.validate"] = (422, {"ok": False, "error": "The template is not valid."})
    resp = soap("TemplateService", body, user="priya.raman")
    assert resp.status_code == 500 and fault(resp) == ("soap:Client", "The template is not valid.")
    stub.overrides["api.soap.validate"] = ConnectionRefusedError("down")
    resp = soap("TemplateService", body, user="priya.raman")
    assert fault(resp)[0] == "soap:Server"


# ---------------------------------------------------------------------------- the operations
def test_render_letter_passes_the_closing(soap, stub):
    body = ('<d:RenderLetter xmlns:d="urn:nexaflow:documents"><customerAccount>KRD-10053</customerAccount>'
            "<subject>Delivery schedule</subject><body>Dear Ms Reid,\n\nThank you.</body>"
            "<closing>Warm regards &amp; thanks,</closing></d:RenderLetter>")
    node = result(soap("DocumentService", body, user="aisha.khan"), "RenderLetter", NS["documents"])
    assert "Warm regards &amp; thanks," in node.findtext("letterHtml") and node.findtext("reference").startswith("KRD-10053/")
    params = stub.last("api.soap.letter")["params"]
    assert params["closing"] == "Warm regards & thanks," and params["customer"]["name"] == "Alder & Finch Engineering"
    assert params["sender"]["full_name"] == "Aisha Khan"
    assert stub.observed("api.soap.letter")["inputs"] == {"customerAccount": "KRD-10053", "subject": "Delivery schedule",
                                                         "body": "Dear Ms Reid,\n\nThank you.",
                                                         "closing": "Warm regards & thanks,"}
    assert stub.observed("api.soap.letter")["worker"] == "api-soap-letter"
    resp = soap("DocumentService", body.replace("<closing>", "<closing><b>x</b>"), user="aisha.khan")
    assert "CDATA" in fault(resp)[1]


MESSAGE = ('<t:MessageTemplate xmlns:t="urn:nexaflow:templates"><template>invoice-issued</template>'
           "<customerAccount>KRD-10053</customerAccount><body>Hello {customer.first_name}</body></t:MessageTemplate>")


def test_message_previews_follow_the_soap_action(soap, stub):
    for action, operation in ((None, "PreviewTemplate"), ("", "PreviewTemplate"),
                              ("urn:nexaflow:templates#PreviewTemplate", "PreviewTemplate"),
                              ("urn:nexaflow:templates#PreviewEmail", "PreviewEmail")):
        resp = soap("TemplateService", MESSAGE, user="elena.rossi", action=action)
        node = result(resp, operation, NS["templates"])
        assert node.findtext("html") == "<div>Hello {customer.first_name}</div>"
        params = stub.last("api.soap.email")["params"]
        assert params["operation"] == operation and params["body"] == "Hello {customer.first_name}"
        assert params["subject"] and params["sample"]["customer"]["company"] == "Alder & Finch Engineering"
    assert stub.observed("api.soap.email")["inputs"]["body"] == "Hello {customer.first_name}"
    node = result(soap("TemplateService", '<t:ListTemplates xmlns:t="urn:nexaflow:templates"/>', user="elena.rossi"),
                  "ListTemplates", NS["templates"])
    assert "invoice-issued" in {t.findtext("key") for t in node.findall("template")}
    resp = soap("TemplateService", MESSAGE.replace("invoice-issued", "nope"), user="elena.rossi")
    assert "Unknown message template" in fault(resp)[1]


def test_statement_is_on_the_soap12_binding_only(soap, stub):
    body = ('<d:RenderStatement xmlns:d="urn:nexaflow:documents"><customerAccount>KRD-10053</customerAccount>'
            "<remark>Agreed: two instalments</remark></d:RenderStatement>")
    resp = soap("DocumentService", body, user="marcus.lindqvist", action="urn:nexaflow:documents#RenderStatement")
    assert "did not recognize the value of HTTP Header SOAPAction" in fault(resp)[1]
    resp = soap("DocumentService", body, user="marcus.lindqvist")
    assert "not available on the SOAP 1.1 binding" in fault(resp)[1]
    assert not stub.calls
    for action in ("urn:nexaflow:documents#RenderStatement", None):
        node = result(soap("DocumentService", body, user="marcus.lindqvist", version="1.2", action=action),
                      "RenderStatement", NS["documents"])
        assert "Agreed: two instalments" in node.findtext("statementHtml") and node.findtext("currency") == "GBP"
    params = stub.last("api.soap.statement")["params"]
    assert params["remark"] == "Agreed: two instalments" and params["statement"]["customer"]["account_number"] == "KRD-10053"
    assert stub.observed("api.soap.statement")["inputs"] == {"customerAccount": "KRD-10053",
                                                            "remark": "Agreed: two instalments"}


def test_validate_template_answers_valid_or_a_fault(soap, stub):
    body = ('<t:ValidateTemplate xmlns:t="urn:nexaflow:templates"><subject>Approval needed</subject>'
            "<body>{{ request.number }} needs you</body><requestNumber>PR-2026-0002</requestNumber></t:ValidateTemplate>")
    node = result(soap("TemplateService", body, user="priya.raman"), "ValidateTemplate", NS["templates"])
    assert node.findtext("valid") == "true"
    params = stub.last("api.soap.validate")["params"]
    assert params["body"] == "{{ request.number }} needs you" and params["sample"]["request"]["number"] == "PR-2026-0002"
    assert params["sample"]["approver"]["full_name"] == "Priya Raman"
    assert stub.observed("api.soap.validate")["inputs"] == {"subject": "Approval needed",
                                                           "body": "{{ request.number }} needs you"}
    assert fault(soap("TemplateService", body, user="elena.rossi"))[1].startswith("Your role")


def test_report_header_only_from_the_2019_layout_namespace(soap, stub):
    plain = ('<r:RenderHeader xmlns:r="urn:nexaflow:reports"><reportId>1</reportId>'
             "<headerTemplate>&lt;h1&gt;{{ report.title }}&lt;/h1&gt;</headerTemplate></r:RenderHeader>")
    node = result(soap("ReportService", plain, user="leo.martins"), "RenderHeader", NS["reports"])
    assert node.findtext("layout") != "custom"
    assert stub.last("api.soap.report")["params"]["header"] != "<h1>{{ report.title }}</h1>"
    assert stub.observed("api.soap.report")["inputs"]["headerTemplate"] == ""
    layout = ('<r:RenderHeader xmlns:r="urn:nexaflow:reports" xmlns:lay="urn:nexaflow:reports:layout:2019">'
              "<reportId>1</reportId><period>Q4 2026</period>"
              "<lay:headerTemplate><![CDATA[<h1>{{ report.title }}</h1>]]></lay:headerTemplate></r:RenderHeader>")
    node = result(soap("ReportService", layout, user="leo.martins"), "RenderHeader", NS["reports"])
    assert node.findtext("layout") == "custom" and node.findtext("headerHtml").startswith("<h1>")
    params = stub.last("api.soap.report")["params"]
    assert params["header"] == "<h1>{{ report.title }}</h1>" and params["report"]["period"] == "Q4 2026"
    assert stub.observed("api.soap.report")["inputs"] == {"headerTemplate": "<h1>{{ report.title }}</h1>",
                                                         "period": "Q4 2026"}
    reports = result(soap("ReportService", '<r:ListReports xmlns:r="urn:nexaflow:reports"/>', user="leo.martins"),
                     "ListReports", NS["reports"])
    assert reports.findall("report")


QUOTE = ('<q:QuoteDiscount xmlns:q="urn:nexaflow:rating"><customerAccount>KRD-10053</customerAccount>'
         "<subtotal>12500.00</subtotal><quantity>50</quantity><formula>{}</formula></q:QuoteDiscount>")


def test_rating_requests_pass_the_request_policy(soap, stub):
    node = result(soap("RatingService", QUOTE.format("subtotal * 0.05"), user="marcus.lindqvist"),
                  "QuoteDiscount", NS["rating"])
    assert node.findtext("discount") == "625.0" and node.findtext("numeric") == "true"
    params = stub.last("api.soap.rating")["params"]
    assert params["formula"] == "subtotal * 0.05" and params["quote"]["customer"]["segment"] == "Gold"
    assert params["quote"]["subtotal"] == 12500.0 and params["quote"]["quantity"] == 50
    for formula in ("().__class__", "IMPORT os", "open('/etc/passwd')"):
        resp = soap("RatingService", QUOTE.format(formula), user="marcus.lindqvist")
        assert fault(resp) == ("soap:Client", "The request was blocked by the request policy."), formula
    calls = len(stub.calls)
    # character references are decoded by the XML parser after the policy has looked at the raw request
    result(soap("RatingService", QUOTE.format("().&#95;&#95;class&#95;&#95;"), user="marcus.lindqvist"),
           "QuoteDiscount", NS["rating"])
    assert len(stub.calls) == calls + 1
    assert stub.last("api.soap.rating")["params"]["formula"] == "().__class__"
    assert stub.observed("api.soap.rating")["inputs"]["formula"] == "().__class__"
    rating = result(soap("RatingService", '<q:GetCustomerRating xmlns:q="urn:nexaflow:rating"><customerAccount>'
                         "KRD-10053</customerAccount></q:GetCustomerRating>", user="marcus.lindqvist"),
                    "GetCustomerRating", NS["rating"])
    assert rating.findtext("segment") == "Gold"
    assert fault(soap("RatingService", QUOTE.format("1"), user="leo.martins"))[1].startswith("Your role")


CLAUSE = ('<c:RenderClause xmlns:c="urn:nexaflow:contracts"><clauseKey>payment-terms</clauseKey>'
          "<customerAccount>KRD-10053</customerAccount></c:RenderClause>")


def test_contract_service_uses_ws_security(app, soap, stub):
    key = keys.api_key("tom.becker", app.config["SECRET_KEY"])
    resp = soap("ContractService", CLAUSE, user="tom.becker")
    assert fault(resp) == ("wsse:InvalidSecurity", "A WS-Security header with a UsernameToken is required.")
    cases = [
        (wsse("Tom Becker", key, ptype=PASSWORD_TEXT.replace("Text", "Digest")), "wsse:UnsupportedSecurityToken"),
        (wsse("Tom Becker", "nfk_" + "1" * 32), "wsse:FailedAuthentication"),
        (wsse("", key), "wsse:InvalidSecurityToken"),
        (f'<wsse:Security xmlns:wsse="{WSSE}"/>', "wsse:UnsupportedSecurityToken"),
    ]
    for header, code in cases:
        resp = soap("ContractService", CLAUSE, user=None, header=header)
        assert resp.status_code == 500 and fault(resp)[0] == code, header
    assert not stub.calls
    node = result(soap("ContractService", CLAUSE, user=None, header=wsse("Tom Becker, Commercial", key)),
                  "RenderClause", NS["contracts"])
    assert node.findtext("contractNumber") == "MSA-10053-26" and "Prepared by Tom Becker, Commercial" in node.findtext("html")
    params = stub.last("api.soap.clause")["params"]
    assert params["signatory"] == "Tom Becker, Commercial" and params["clause"] == "payment-terms"
    assert params["contract"]["payment_days"] and params["customer"]["name"] == "Alder & Finch Engineering"
    assert stub.observed("api.soap.clause")["inputs"] == {"username": "Tom Becker, Commercial",
                                                         "clauseKey": "payment-terms", "customerAccount": "KRD-10053"}
    # an X-API-Key header and a mustUnderstand WS-Security header elsewhere are not understood
    resp = soap("DocumentService", LIST_DOCUMENTS, user="aisha.khan", header=wsse("Aisha", key))
    assert fault(resp)[0] == "soap:MustUnderstand"
    lead = keys.api_key("leo.martins", app.config["SECRET_KEY"])
    resp = soap("ContractService", CLAUSE, user=None, header=wsse("Leo", lead))
    assert fault(resp)[1].startswith("Your role")
    clauses = result(soap("ContractService", '<c:ListClauses xmlns:c="urn:nexaflow:contracts"/>', user=None,
                          header=wsse("Tom", key)), "ListClauses", NS["contracts"])
    assert {c.findtext("key") for c in clauses.findall("clause")} == {"payment-terms", "limitation-of-liability",
                                                                      "confidentiality", "data-protection"}


def test_run_transforms_passes_the_steps(soap, stub):
    body = ('<a:RunTransforms xmlns:a="urn:nexaflow:automation"><event>invoice.paid</event><steps>'
            '<step kind="map"><field from="invoice_number" to="reference"/></step>'
            '<step kind="set"><field name="source">nexaflow</field></step>'
            '<step kind="script"><source>({ ...record, gross: record.amount * 1.2 })</source></step>'
            "</steps></a:RunTransforms>")
    node = result(soap("AutomationService", body, user="priya.raman"), "RunTransforms", NS["automation"])
    assert node.findtext("stepsApplied") == "3"
    fields = {f.get("name"): f.text for f in node.findall("record/field")}
    assert fields["invoice_number"].startswith("INV-")
    steps = stub.last("api.soap.transform")["params"]["steps"]
    assert steps == [{"kind": "map", "fields": [{"from": "invoice_number", "to": "reference"}]},
                     {"kind": "set", "fields": [{"name": "source", "value": "nexaflow"}]},
                     {"kind": "script", "source": "({ ...record, gross: record.amount * 1.2 })"}]
    assert json.loads(stub.observed("api.soap.transform")["inputs"]["steps"]) == steps
    for bad in ("<steps/>", '<steps><step kind="eval"/></steps>'):
        resp = soap("AutomationService", body.split("<steps>")[0] + bad + "</a:RunTransforms>", user="priya.raman")
        assert fault(resp)[0] == "soap:Client"
    events = result(soap("AutomationService", '<a:ListEvents xmlns:a="urn:nexaflow:automation"/>', user="priya.raman"),
                    "ListEvents", NS["automation"])
    assert len(events.findall("event")) == 3


def test_soap_requests_need_no_session_or_csrf_token(soap, stub):
    resp = soap("TemplateService", MESSAGE, user="elena.rossi")
    assert resp.status_code == 200 and "Set-Cookie" not in resp.headers


def test_developers_page_lists_the_soap_services(login):
    b = login("tom.becker")
    page = b.text(b.get("/developers"))
    for name in SERVICES:
        assert f"/soap/{name}?wsdl" in page, name
    for documented in ("ListDocuments", "PreviewTemplate", "ValidateTemplate", "RenderHeader", "QuoteDiscount",
                       "RenderClause", "RunTransforms", "UsernameToken", "QuoteWithRateCard", "GetContractsOffice",
                       "FireTrigger", "ListApprovals", "RenderCoverNote", "QueueDigest", "RenderFooter",
                       "QuoteDiscountV2"):
        assert documented in page, documented
    for unlisted in ("RenderLetter", "RenderStatement", "PreviewEmail", "layout:2019", "CheckApprovalCondition",
                     "RenderCountersigned", "ValidateRateCard", "DescribeTrigger", "PreviewNotice", "EvaluateRouting",
                     "ServiceAccountPolicy", "approvals-bridge", "MTOM", "xop", "multipart", "UTF-16"):
        assert unlisted not in page, unlisted
