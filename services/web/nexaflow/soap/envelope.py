"""SOAP envelopes: versions, parsing (defusedxml: no DTDs, no entities), faults and responses."""
from __future__ import annotations

from dataclasses import dataclass, field
from xml.etree.ElementTree import ParseError
from xml.sax.saxutils import escape, quoteattr

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as SafeET
from flask import Response

SOAP11 = "1.1"
SOAP12 = "1.2"
ENV_NS = {SOAP11: "http://schemas.xmlsoap.org/soap/envelope/", SOAP12: "http://www.w3.org/2003/05/soap-envelope"}
CONTENT_TYPES = {SOAP11: "text/xml", SOAP12: "application/soap+xml"}
WSSE_NS = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
PASSWORD_TEXT = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordText"
FAULT_NS = "urn:nexaflow:faults"

# Fault codes: (SOAP 1.1 faultcode, SOAP 1.2 Code/Value, SOAP 1.2 HTTP status)
CODES = {
    "Client": ("soap:Client", "env:Sender", 400),
    "Server": ("soap:Server", "env:Receiver", 500),
    "VersionMismatch": ("soap:VersionMismatch", "env:VersionMismatch", 500),
    "MustUnderstand": ("soap:MustUnderstand", "env:MustUnderstand", 500),
}


class Raw(str):
    """An XML fragment that is already serialised (never escaped again)."""


def el(tag: str, content=None, /, **attrs) -> Raw:
    """`<tag attr="...">content</tag>`: text is escaped, a list holds child fragments, None is an empty element."""
    attributes = "".join(f" {k.rstrip('_')}={quoteattr(str(v))}" for k, v in attrs.items() if v is not None)
    if content is None:
        return Raw(f"<{tag}{attributes}/>")
    if isinstance(content, (list, tuple)):
        inner = "".join(content)
    elif isinstance(content, bool):
        inner = "true" if content else "false"
    else:
        inner = escape(str(content))
    return Raw(f"<{tag}{attributes}>{inner}</{tag}>")


@dataclass
class SoapFault(Exception):
    """A SOAP fault. `code` is Client, Server, VersionMismatch or MustUnderstand, or a qualified WS-Security code
    (`wsse:FailedAuthentication`), which counts as Client."""

    code: str
    message: str
    detail: list = field(default_factory=list)       # child fragments of <detail>
    status: int | None = None                        # HTTP status, when it is not the SOAP default
    headers: dict = field(default_factory=dict)
    version: str | None = None                       # the envelope version to answer with, when it differs

    def __str__(self) -> str:
        return self.message


def detail_code(code: str, **extra) -> list:
    """A <nf:error> detail block with a machine-readable code."""
    parts = [el("nf:code", code)] + [el(f"nf:{k}", v) for k, v in extra.items() if v is not None]
    return [Raw(f'<nf:error xmlns:nf="{FAULT_NS}">{"".join(parts)}</nf:error>')]


def _envelope(version: str, body: str, extra_ns: str = "") -> str:
    prefix = "soap" if version == SOAP11 else "env"
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<{prefix}:Envelope xmlns:{prefix}="{ENV_NS[version]}"{extra_ns}>'
            f"<{prefix}:Body>{body}</{prefix}:Body></{prefix}:Envelope>\n")


def response(version: str, body: str, status: int = 200, headers: dict | None = None) -> Response:
    resp = Response(_envelope(version, body), status=status,
                    content_type=f"{CONTENT_TYPES[version]}; charset=utf-8")
    resp.headers.update(headers or {})
    return resp


def fault_response(fault: SoapFault, version: str) -> Response:
    version = fault.version or version
    code = fault.code
    qualified = ":" in code and code.split(":", 1)[0] == "wsse"
    soap11, soap12, status12 = CODES.get(code, CODES["Client"])
    wsse_ns = f' xmlns:wsse="{WSSE_NS}"' if qualified else ""
    detail = "".join(fault.detail)
    if version == SOAP11:
        faultcode = code if qualified else soap11
        body = (f"<soap:Fault{wsse_ns}><faultcode>{faultcode}</faultcode>"
                f'<faultstring xml:lang="en">{escape(fault.message)}</faultstring>'
                + (f"<detail>{detail}</detail>" if detail else "") + "</soap:Fault>")
        status = fault.status or 500
    else:
        subcode = f"<env:Subcode><env:Value>{code}</env:Value></env:Subcode>" if qualified else ""
        body = (f"<env:Fault{wsse_ns}><env:Code><env:Value>{soap12}</env:Value>{subcode}</env:Code>"
                f'<env:Reason><env:Text xml:lang="en">{escape(fault.message)}</env:Text></env:Reason>'
                + (f"<env:Detail>{detail}</env:Detail>" if detail else "") + "</env:Fault>")
        status = fault.status or status12
    return response(version, body, status, fault.headers)


# ---------------------------------------------------------------------------- requests
@dataclass
class Envelope:
    version: str
    header: list            # header block elements
    body: object            # the single element child of soap:Body


def parse(data: bytes, version: str) -> Envelope:
    """Parse a request envelope. Document type declarations, entities and external references are refused."""
    try:
        root = SafeET.fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException:
        raise SoapFault("Client", "Document type declarations and entities are not allowed in SOAP messages.",
                        detail_code("invalid_xml")) from None
    except ParseError as exc:
        raise SoapFault("Client", f"The request is not well-formed XML ({exc}).", detail_code("invalid_xml")) from None
    ns, local = split(root.tag)
    if local != "Envelope":
        raise SoapFault("Client", "The request is not a SOAP envelope.", detail_code("invalid_envelope"))
    if ns != ENV_NS[version]:
        other = next((v for v, uri in ENV_NS.items() if uri == ns), None)
        expected = "SOAP 1.1 (text/xml)" if version == SOAP11 else "SOAP 1.2 (application/soap+xml)"
        raise SoapFault("VersionMismatch", f"The envelope namespace {ns or '(none)'} does not match the content type: "
                        f"this request was sent as {expected}.", version=other or version)
    header, body = None, None
    for child in root:
        cns, clocal = split(child.tag)
        if cns == ns and clocal == "Header" and header is None and body is None:
            header = child
        elif cns == ns and clocal == "Body" and body is None:
            body = child
        else:
            raise SoapFault("Client", f"Unexpected element {clocal} in the SOAP envelope.",
                            detail_code("invalid_envelope"))
    if body is None:
        raise SoapFault("Client", "The SOAP envelope has no Body.", detail_code("invalid_envelope"))
    payload = list(body)
    if len(payload) != 1:
        raise SoapFault("Client", "The SOAP Body must contain exactly one request element.",
                        detail_code("invalid_envelope"))
    return Envelope(version, list(header) if header is not None else [], payload[0])


def split(tag: str) -> tuple[str, str]:
    if tag.startswith("{"):
        ns, _, local = tag[1:].partition("}")
        return ns, local
    return "", tag


def must_understand(block, version: str) -> bool:
    value = block.get(f"{{{ENV_NS[version]}}}mustUnderstand", "")
    return value.strip().lower() in ("1", "true")


# ---------------------------------------------------------------------------- reading request elements
def children(elem, name: str, ns: str) -> list:
    """Child elements called `name`, unqualified or in the service namespace."""
    return [c for c in elem if split(c.tag)[1] == name and split(c.tag)[0] in ("", ns)]


def child(elem, name: str, ns: str):
    found = children(elem, name, ns)
    return found[0] if found else None


def element_text(node, name: str) -> str:
    if len(node):
        raise SoapFault("Client", f"<{name}> must contain text only. Escape markup (&lt;) or put it in a CDATA section.",
                        detail_code("invalid_value", field=name))
    return node.text or ""


def text(elem, name: str, ns: str, limit: int, *, required: bool = False, default: str = "") -> str:
    node = child(elem, name, ns)
    if node is None:
        if required:
            raise SoapFault("Client", f"<{name}> is required.", detail_code("missing_value", field=name))
        return default
    value = element_text(node, name).replace("\r\n", "\n")
    if required and not value.strip():
        raise SoapFault("Client", f"<{name}> is required.", detail_code("missing_value", field=name))
    if len(value) > limit:
        raise SoapFault("Client", f"<{name}> is longer than {limit:,} characters.",
                        detail_code("invalid_value", field=name))
    return value


def integer(elem, name: str, ns: str, *, required: bool = True, default: int = 0, low: int = 0,
            high: int = 10**9) -> int:
    raw = text(elem, name, ns, 20, required=required).strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SoapFault("Client", f"<{name}> must be an xsd:int.", detail_code("invalid_value", field=name)) from None
    if not low <= value <= high:
        raise SoapFault("Client", f"<{name}> must be between {low} and {high}.", detail_code("invalid_value", field=name))
    return value


def decimal(elem, name: str, ns: str, *, low: float = 0, high: float = 10**9) -> float:
    raw = text(elem, name, ns, 30, required=True).strip()
    try:
        value = float(raw)
    except ValueError:
        raise SoapFault("Client", f"<{name}> must be an xsd:decimal.", detail_code("invalid_value", field=name)) from None
    if not low <= value <= high or value != value:
        raise SoapFault("Client", f"<{name}> must be between {low:,.0f} and {high:,.0f}.",
                        detail_code("invalid_value", field=name))
    return value
