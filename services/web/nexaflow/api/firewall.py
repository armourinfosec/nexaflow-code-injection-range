"""The API firewall: request rules applied in front of selected API routes, the way a web application firewall
sits in front of an application.

A rule set screens every value of a request (JSON strings at any depth, form fields, XML element text and
attributes after the parser has decoded character references and CDATA). Values are normalised (Unicode NFKC)
before they are matched, so look-alike characters do not slip through. A blocked request gets `403` with the
rule's id; nothing is passed on to the service behind the route.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .core import ApiError


@dataclass(frozen=True)
class RuleSet:
    name: str
    max_length: int                                        # longest value accepted
    substrings: tuple = ()                                 # (rule id, text): blocked anywhere in a value
    patterns: tuple = ()                                   # (rule id, regex): searched in a value
    squeeze: bool = False                                  # match substrings with whitespace removed
    ignore_case: bool = True
    _compiled: list = field(default_factory=list, compare=False, repr=False)

    def compiled(self) -> list:
        if not self._compiled:
            flags = re.I if self.ignore_case else 0
            self._compiled.extend((rid, re.compile(rx, flags)) for rid, rx in self.patterns)
        return self._compiled


def normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def values_of(data) -> list[str]:
    """Every string in a decoded request body: JSON values at any depth, form fields or an XML element tree."""
    out: list[str] = []
    if isinstance(data, str):
        out.append(data)
    elif isinstance(data, dict):
        for key, value in data.items():
            out.append(str(key))
            out.extend(values_of(value))
    elif isinstance(data, (list, tuple)):
        for item in data:
            out.extend(values_of(item))
    elif hasattr(data, "iter") and hasattr(data, "attrib"):          # an XML element
        for element in data.iter():
            out.extend(str(v) for v in element.attrib.values())
            if element.text:
                out.append(element.text)
            if element.tail:
                out.append(element.tail)
    return out


def blocked(rule_id: str, rules: RuleSet) -> ApiError:
    return ApiError(403, "request_blocked", f"The request was blocked by the API firewall (rule {rule_id}).",
                    headers={"X-Firewall-Rule": rule_id}, rule=rule_id)


def screen(data, rules: RuleSet) -> None:
    """Raise 403 when any value breaks a rule of the set."""
    for raw in values_of(data):
        value = normalise(raw)
        if len(value) > rules.max_length:
            raise blocked(f"{rules.name}-LEN", rules)
        text = value.lower() if rules.ignore_case else value
        squeezed = re.sub(r"\s+", "", text) if rules.squeeze else text
        for rule_id, needle in rules.substrings:
            needle = needle.lower() if rules.ignore_case else needle
            if needle in squeezed:
                raise blocked(rule_id, rules)
        for rule_id, rx in rules.compiled():
            if rx.search(value):
                raise blocked(rule_id, rules)
