"""MTOM (SOAP Message Transmission Optimization Mechanism) with XOP packaging.

An MTOM request is a `multipart/related; type="application/xop+xml"` MIME package: the root part holds the SOAP
envelope (`application/xop+xml; type="text/xml"`), and an element's content can be sent as another MIME part,
referenced from the envelope with `<xop:Include href="cid:..."/>`. Services whose WSDL policy advertises MTOM
accept such packages; `unpack` returns the root part, and `resolve` puts each referenced part back in place of its
xop:Include, as the element's text, once the envelope has been parsed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from email import policy
from email.parser import BytesParser
from urllib.parse import unquote

from .envelope import CONTENT_TYPES, SOAP11, SOAP12, SoapFault, detail_code

MULTIPART = "multipart/related"
XOP_TYPE = "application/xop+xml"
XOP_NS = "http://www.w3.org/2004/08/xop/include"
MAX_PARTS = 10


@dataclass
class Package:
    root: bytes                                     # the SOAP envelope
    version: str
    parts: dict = field(default_factory=dict)       # Content-ID (without <>) -> (content type, charset, bytes)


def _fault(message: str, code: str = "invalid_mime") -> SoapFault:
    return SoapFault("Client", message, detail_code(code))


def _content_id(value) -> str:
    return str(value or "").strip().strip("<>").strip()


def unpack(content_type: str, data: bytes, versions: tuple) -> Package:
    """Split an MTOM request into its root part and attachments."""
    header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1", "replace")
    message = BytesParser(policy=policy.HTTP).parsebytes(header + data)
    if not message.is_multipart() or (message.get_param("type") or "").lower() != XOP_TYPE:
        raise _fault(f'MTOM messages are sent as {MULTIPART}; type="{XOP_TYPE}".', "unsupported_media_type")
    parts = list(message.iter_parts())
    if not parts:
        raise _fault("The MIME package has no parts.")
    if len(parts) > MAX_PARTS:
        raise _fault(f"An MTOM message holds at most {MAX_PARTS} MIME parts.")
    start = _content_id(message.get_param("start"))
    root = next((p for p in parts if start and _content_id(p["Content-ID"]) == start), None)
    if start and root is None:
        raise _fault(f"The root part <{start}> named by the start parameter is not in the MIME package.")
    root = root or parts[0]
    if root.get_content_type() != XOP_TYPE:
        raise _fault(f"The root part of an MTOM message is {XOP_TYPE}, not {root.get_content_type()}.")
    inner = (root.get_param("type") or message.get_param("start-info") or "").lower()
    version = next((v for v, ctype in CONTENT_TYPES.items() if ctype == inner), None)
    if version is None or version not in versions:
        accepted = " or ".join(CONTENT_TYPES[v] for v in versions)
        raise _fault(f"The root part's type must be {accepted}.", "unsupported_media_type")
    package = Package(root.get_payload(decode=True) or b"", version)
    for part in parts:
        if part is root:
            continue
        cid = _content_id(part["Content-ID"])
        if not cid:
            raise _fault("Every attachment of an MTOM message needs a Content-ID header.")
        package.parts[cid] = (part.get_content_type(), part.get_content_charset() or "utf-8",
                              part.get_payload(decode=True) or b"")
    return package


def includes(element) -> list:
    return [node for node in element.iter() if node.tag == f"{{{XOP_NS}}}Include"]


def resolve(body, parts: dict) -> int:
    """Replace every xop:Include in the request element with the text of the part it references."""
    resolved = 0
    for parent in list(body.iter()):
        for node in list(parent):
            if node.tag != f"{{{XOP_NS}}}Include":
                continue
            href = (node.get("href") or "").strip()
            if not href.lower().startswith("cid:"):
                raise _fault("xop:Include references an attachment with a cid: URI.", "invalid_envelope")
            cid = unquote(href[4:])
            if cid not in parts:
                raise _fault(f"The attachment {href} is not part of this message.", "invalid_envelope")
            if len(parent) != 1 or (parent.text or "").strip():
                raise _fault("An xop:Include replaces the whole content of its element.", "invalid_envelope")
            _, charset, content = parts[cid]
            try:
                parent.text = content.decode(charset)
            except (LookupError, UnicodeDecodeError):
                raise _fault(f"The attachment {href} is not valid {charset} text.", "invalid_value") from None
            parent.remove(node)
            resolved += 1
    return resolved


__all__ = ["MULTIPART", "XOP_NS", "XOP_TYPE", "Package", "unpack", "resolve", "includes", "SOAP11", "SOAP12"]
