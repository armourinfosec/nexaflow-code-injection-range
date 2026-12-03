"""Service descriptions: operations, their message types and the WSDL 1.1 documents built from them.

Every service is document/literal. Request and response elements live in the service's target namespace; their
child elements are unqualified (elementFormDefault="unqualified"). A service always has a SOAP 1.1 binding and may
also have a SOAP 1.2 binding; an operation names the bindings it belongs to.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr

from .envelope import SOAP11, SOAP12


@dataclass(frozen=True)
class Field:
    name: str
    type: str = "xsd:string"
    min: int = 1
    max: str = "1"
    doc: str = ""
    ref: bool = False            # a reference to a global element of an imported schema (type is its QName)


@dataclass(frozen=True)
class Operation:
    name: str
    handler: object
    doc: str
    inputs: tuple = ()
    outputs: tuple = ()
    element: str | None = None   # the request element; defaults to the operation name
    bindings: tuple = (SOAP11, SOAP12)
    permission: str | None = None
    auth: str = ""               # "" (the service's) | "account" (a WS-Security UsernameToken of a service account)
    policy: str = ""             # id of a WS-Policy of the service this operation's binding references

    @property
    def request_element(self) -> str:
        return self.element or self.name

    def action(self, namespace: str) -> str:
        return f"{namespace}#{self.name}"


@dataclass
class Service:
    name: str
    namespace: str
    doc: str
    operations: list
    versions: tuple = (SOAP11,)
    auth: str = "key"                     # key (X-API-Key) | wsse (WS-Security UsernameToken)
    types: str = ""                       # extra XSD (complex and simple types) for the service schema
    imports: tuple = ()                   # (namespace, prefix, xsd name) of schemas served at ?xsd=<name>
    schemas: dict = field(default_factory=dict)   # xsd name -> schema document (with $ADDRESS placeholders)
    body_policy: object = None            # a check of the raw request body, run before it is parsed
    policy: str = ""                      # WS-Policy for the bindings
    path: str = ""                        # address under /soap (default: the name)
    firewall: object = None               # message rules of the XML firewall (firewall.MessageRules)
    mtom: bool = False                    # accepts MTOM (multipart/related XOP) messages
    binding_policy: str = ""              # id of the policy every binding references
    namespaces: tuple = ()                # (prefix, uri) declared on the WSDL for the policies

    @property
    def address(self) -> str:
        return self.path or self.name

    def operations_for(self, version: str) -> list:
        return [op for op in self.operations if version in op.bindings and version in self.versions]

    def by_action(self, action: str):
        return next((op for op in self.operations if op.action(self.namespace) == action), None)


XSD = "http://www.w3.org/2001/XMLSchema"
NAMESPACES = {"wsdl": "http://schemas.xmlsoap.org/wsdl/", "soap": "http://schemas.xmlsoap.org/wsdl/soap/",
              "soap12": "http://schemas.xmlsoap.org/wsdl/soap12/", "xsd": XSD}
HTTP_TRANSPORT = "http://schemas.xmlsoap.org/soap/http"
WSP = "http://schemas.xmlsoap.org/ws/2004/09/policy"
SP = "http://docs.oasis-open.org/ws-sx/ws-securitypolicy/200702"
WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"


def _doc(text: str, indent: str) -> str:
    return f"{indent}<wsdl:documentation>{escape(text)}</wsdl:documentation>\n" if text else ""


def _annotation(text: str, indent: str) -> str:
    if not text:
        return ""
    return (f"{indent}<xsd:annotation><xsd:documentation>{escape(text)}</xsd:documentation></xsd:annotation>\n")


def _sequence(fields: tuple, indent: str) -> str:
    if not fields:
        return f"{indent}<xsd:complexType>\n{indent}  <xsd:sequence/>\n{indent}</xsd:complexType>\n"
    out = [f"{indent}<xsd:complexType>\n{indent}  <xsd:sequence>\n"]
    for f in fields:
        occurs = (f' minOccurs="{f.min}"' if f.min != 1 else "") + (f' maxOccurs="{f.max}"' if f.max != "1" else "")
        head = f'ref="{f.type}"' if f.ref else f'name="{f.name}" type="{f.type}"'
        if f.doc:
            out.append(f"{indent}    <xsd:element {head}{occurs}>\n{_annotation(f.doc, indent + '      ')}"
                       f"{indent}    </xsd:element>\n")
        else:
            out.append(f"{indent}    <xsd:element {head}{occurs}/>\n")
    out.append(f"{indent}  </xsd:sequence>\n{indent}</xsd:complexType>\n")
    return "".join(out)


def schema_url(base: str, service: Service, name: str) -> str:
    return f"{base}/soap/{service.address}?xsd={name}"


def document(service: Service, base: str) -> str:
    """The WSDL of `service`, with addresses under `base` (scheme://host:port)."""
    address = f"{base}/soap/{service.address}"
    ns = service.namespace
    extra_ns = "".join(f'\n    xmlns:{prefix}="{uri}"' for uri, prefix, _ in service.imports)
    if service.policy:
        extra_ns += f'\n    xmlns:wsp="{WSP}"\n    xmlns:sp="{SP}"\n    xmlns:wsu="{WSU}"'
    extra_ns += "".join(f'\n    xmlns:{prefix}="{uri}"' for prefix, uri in service.namespaces)
    binding_policy = service.binding_policy or ("UsernameTokenPolicy" if service.policy and service.auth == "wsse"
                                                else "")
    out = [f'<?xml version="1.0" encoding="utf-8"?>\n'
           f'<wsdl:definitions name="{service.name}" targetNamespace="{ns}"\n'
           + "".join(f'    xmlns:{p}="{u}"\n' for p, u in NAMESPACES.items())
           + f'    xmlns:tns="{ns}"{extra_ns}>\n',
           _doc(service.doc, "  ")]
    if service.policy:
        out.append(service.policy)

    # types
    out.append(f'  <wsdl:types>\n    <xsd:schema targetNamespace="{ns}" elementFormDefault="unqualified">\n')
    for uri, _, name in service.imports:
        out.append(f'      <xsd:import namespace="{uri}" schemaLocation={quoteattr(schema_url(base, service, name))}/>\n')
    seen = set()
    for op in service.operations:
        if op.request_element not in seen:
            seen.add(op.request_element)
            out.append(f'      <xsd:element name="{op.request_element}">\n{_sequence(op.inputs, "        ")}'
                       "      </xsd:element>\n")
        out.append(f'      <xsd:element name="{op.name}Response">\n{_sequence(op.outputs, "        ")}'
                   "      </xsd:element>\n")
    out.append(service.types)
    out.append("    </xsd:schema>\n  </wsdl:types>\n")

    # messages
    for op in service.operations:
        out.append(f'  <wsdl:message name="{op.name}Request">\n'
                   f'    <wsdl:part name="parameters" element="tns:{op.request_element}"/>\n  </wsdl:message>\n'
                   f'  <wsdl:message name="{op.name}Response">\n'
                   f'    <wsdl:part name="parameters" element="tns:{op.name}Response"/>\n  </wsdl:message>\n')

    # one port type and one binding per SOAP version
    bindings = [(SOAP11, f"{service.name}Soap", "soap")]
    if SOAP12 in service.versions:
        bindings.append((SOAP12, f"{service.name}Soap12", "soap12"))
    for version, binding, _ in bindings:
        out.append(f'  <wsdl:portType name="{binding}PortType">\n')
        for op in service.operations_for(version):
            out.append(f'    <wsdl:operation name="{op.name}">\n{_doc(op.doc, "      ")}'
                       f'      <wsdl:input message="tns:{op.name}Request"/>\n'
                       f'      <wsdl:output message="tns:{op.name}Response"/>\n    </wsdl:operation>\n')
        out.append("  </wsdl:portType>\n")
    for version, binding, prefix in bindings:
        out.append(f'  <wsdl:binding name="{binding}" type="tns:{binding}PortType">\n')
        if binding_policy:
            out.append(f'    <wsp:PolicyReference URI="#{binding_policy}"/>\n')
        out.append(f'    <{prefix}:binding transport="{HTTP_TRANSPORT}" style="document"/>\n')
        for op in service.operations_for(version):
            out.append(f'    <wsdl:operation name="{op.name}">\n'
                       + (f'      <wsp:PolicyReference URI="#{op.policy}"/>\n' if op.policy else "")
                       + f'      <{prefix}:operation soapAction="{op.action(ns)}" style="document"/>\n'
                       f'      <wsdl:input><{prefix}:body use="literal"/></wsdl:input>\n'
                       f'      <wsdl:output><{prefix}:body use="literal"/></wsdl:output>\n    </wsdl:operation>\n')
        out.append("  </wsdl:binding>\n")

    out.append(f'  <wsdl:service name="{service.name}">\n')
    for version, binding, prefix in bindings:
        out.append(f'    <wsdl:port name="{binding}" binding="tns:{binding}">\n'
                   f'      <{prefix}:address location={quoteattr(address)}/>\n    </wsdl:port>\n')
    out.append("  </wsdl:service>\n</wsdl:definitions>\n")
    return "".join(out)


def schema(service: Service, name: str, base: str) -> str | None:
    text = service.schemas.get(name)
    return None if text is None else text.replace("$ADDRESS", f"{base}/soap/{service.address}")
