"""The XML firewall in front of the version 2 integration services, the way an XML gateway sits in front of a
SOAP application.

Two kinds of rule set:

* Message rules (`MessageRules`) screen the parsed message: every element text, attribute value and tail of the
  envelope, after the XML parser has decoded character references and CDATA sections. Values can be normalised
  (Unicode NFKC) before they are matched. The message the firewall reads is the request body, or the root part
  of an MTOM message.
* Body rules (`BodyRules`) screen the raw request before it is parsed: the text outside the markup, with
  character references and CDATA sections decoded by the firewall itself. They run before anything else, so
  nothing the service would refuse reaches its parser.

A blocked request gets a Client fault naming the rule (also in the X-Firewall-Rule header); nothing is passed
on to the service behind the address.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from ..api.firewall import values_of
from .envelope import SoapFault, detail_code


def blocked(rule_id: str) -> SoapFault:
    return SoapFault("Client", f"The request was blocked by the XML firewall (rule {rule_id}).",
                     detail_code("request_blocked", rule=rule_id), headers={"X-Firewall-Rule": rule_id})


def _match(text: str, substrings: tuple, ignore_case: bool) -> None:
    text = text.lower() if ignore_case else text
    for rule_id, needle in substrings:
        if (needle.lower() if ignore_case else needle) in text:
            raise blocked(rule_id)


@dataclass(frozen=True)
class MessageRules:
    name: str                       # rule-set id, the prefix of its rule ids
    max_bytes: int                  # largest message (the body, or the root part of an MTOM message)
    max_length: int                 # longest value
    substrings: tuple = ()          # (rule id, text): refused anywhere in a value
    normalise: bool = True          # NFKC before matching
    ignore_case: bool = True

    def screen_size(self, message: bytes) -> None:
        if len(message) > self.max_bytes:
            raise blocked(f"{self.name}-SIZE")

    def screen(self, elements) -> None:
        """Raise a fault when a value of the parsed message breaks a rule of the set."""
        for element in elements:
            for raw in values_of(element):
                value = unicodedata.normalize("NFKC", raw) if self.normalise else raw
                if len(value) > self.max_length:
                    raise blocked(f"{self.name}-LEN")
                _match(value, self.substrings, self.ignore_case)


CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)
MARKUP = re.compile(r"<!--.*?-->|<\?.*?\?>", re.S)
TAG = re.compile(r"<[^>]*>")
REFERENCE = re.compile(r"&(#[0-9]+|#x[0-9a-fA-F]+|lt|gt|amp|quot|apos);")
NAMED = {"lt": "<", "gt": ">", "amp": "&", "quot": '"', "apos": "'"}


def _reference(match: re.Match) -> str:
    ref = match.group(1)
    if ref in NAMED:
        return NAMED[ref]
    try:
        return chr(int(ref[2:], 16) if ref[1] in "xX" else int(ref[1:]))
    except (ValueError, OverflowError):
        return ""


def _outside_cdata(text: str) -> str:
    # Comments and processing instructions disappear (the parser joins the text around them), tags separate.
    return REFERENCE.sub(_reference, TAG.sub(" ", MARKUP.sub("", text)))


def message_text(body: bytes) -> str:
    """The text content of a raw request, as the firewall reads it: UTF-8, markup removed, character references
    and CDATA sections decoded."""
    text = body.decode("utf-8", "replace")
    parts, pos = [], 0
    for match in CDATA.finditer(text):
        parts.append(_outside_cdata(text[pos:match.start()]))
        parts.append(match.group(1))
        pos = match.end()
    parts.append(_outside_cdata(text[pos:]))
    return "".join(parts)


@dataclass(frozen=True)
class BodyRules:
    name: str
    max_bytes: int                  # largest request body
    substrings: tuple = ()
    ignore_case: bool = True

    def __call__(self, body: bytes) -> None:
        """Raise a fault when the raw request is too large or its text breaks a rule of the set."""
        if len(body) > self.max_bytes:
            raise blocked(f"{self.name}-SIZE")
        _match(message_text(body), self.substrings, self.ignore_case)
