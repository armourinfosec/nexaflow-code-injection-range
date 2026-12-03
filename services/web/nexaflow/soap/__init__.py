"""NexaFlow SOAP integration services (/soap/<Service>): WSDL 1.1, SOAP 1.1 and SOAP 1.2, document/literal.

Each service answers GET ?wsdl with its WSDL and POST with a SOAP envelope. The SOAP version comes from the content
type (text/xml is SOAP 1.1, application/soap+xml is SOAP 1.2); the operation from the SOAPAction header (SOAP 1.1)
or the action parameter of the content type (SOAP 1.2), and otherwise from the request element in the Body.
Envelopes are parsed with defusedxml: document type declarations and entities are refused with a fault.

Callers authenticate with their API key in the X-API-Key header, except on ContractService, which takes a
WS-Security UsernameToken whose PasswordText is the API key, and on the ApprovalService operations called by an
integration's service account (a UsernameToken with the account's password, checked by the approval service).

Version 2 of four services is served under /soap/v2/<Service>, behind the XML firewall (firewall.py);
DocumentService v2 also accepts MTOM messages (mtom.py).
"""
from __future__ import annotations

import logging

from flask import Blueprint, Response, g, request

from ..api.core import presented_key
from ..api.keys import user_for_key
from . import mtom, wsdl
from .envelope import (CONTENT_TYPES, ENV_NS, PASSWORD_TEXT, SOAP11, SOAP12, WSSE_NS, Raw, SoapFault, detail_code,
                       fault_response, must_understand, parse, response, split)
from .services import SERVICES, Call
from . import workflows, v2  # noqa: E402,F401 - register the workflow operations and the version 2 services

log = logging.getLogger("nexaflow.soap")
bp = Blueprint("soap", __name__)
METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
WWW_AUTHENTICATE = 'Bearer realm="NexaFlow integration services"'
USERNAME_LIMIT = 500


def is_soap_path(path: str) -> bool:
    return path == "/soap" or path.startswith("/soap/")


def base_url() -> str:
    return request.host_url.rstrip("/")


def request_version() -> str:
    """The SOAP version the client speaks, judged from the content type (SOAP 1.1 when it is not SOAP 1.2)."""
    return SOAP12 if (request.mimetype or "").lower() == CONTENT_TYPES[SOAP12] else SOAP11


def http_fault(status: int, message: str) -> Response:
    """A fault for a request that never reached a service: unknown address, method, size or server error."""
    code = "Server" if status >= 500 else "Client"
    names = {404: "not_found", 405: "method_not_allowed", 413: "too_large", 500: "server_error"}
    headers = {"Allow": "GET, POST"} if status == 405 else {}
    return fault_response(SoapFault(code, message, detail_code(names.get(status, "error")), status=status,
                                    headers=headers), request_version())


def _text(body: str, status: int = 200) -> Response:
    return Response(body, status=status, content_type="text/plain; charset=utf-8")


# ---------------------------------------------------------------------------- GET: directory, WSDL, schemas
@bp.route("/soap", methods=METHODS, strict_slashes=False, provide_automatic_options=False)
def directory():
    if request.method not in ("GET", "HEAD"):
        return http_fault(405, "Requests go to a service address, for example /soap/DocumentService.")
    base = base_url()
    lines = ["NexaFlow integration services", "", "SOAP 1.1 and SOAP 1.2, document/literal.", ""]
    for service in SERVICES.values():
        lines.append(f"{service.address:<20} {base}/soap/{service.address}?wsdl")
    return _text("\n".join(lines) + "\n")


def _describe(service) -> Response:
    base = base_url()
    versions = " and ".join(f"SOAP {v}" for v in service.versions)
    ops = "\n".join(f"  {op.name}" for op in service.operations_for(SOAP11))
    return _text(f"{service.name}\n\n{service.doc}\n\nAddress: {base}/soap/{service.address}\nProtocols: {versions}\n"
                 f"WSDL: {base}/soap/{service.address}?wsdl\n\nOperations (SOAP 1.1 binding):\n{ops}\n")


def _get(service) -> Response:
    args = {k.lower(): v for k, v in request.args.items()}
    if "wsdl" in args:
        return Response(wsdl.document(service, base_url()), content_type="text/xml; charset=utf-8")
    if "xsd" in args:
        schema = wsdl.schema(service, args["xsd"], base_url())
        if schema is None:
            return http_fault(404, "There is no such schema.")
        return Response(schema, content_type="text/xml; charset=utf-8")
    return _describe(service)


# ---------------------------------------------------------------------------- POST: one SOAP request
def _version(service) -> str:
    kind = (request.mimetype or "").lower()
    if kind == mtom.MULTIPART and service.mtom:
        return SOAP11                      # an MTOM package: its root part says which SOAP version it carries
    if kind == CONTENT_TYPES[SOAP11]:
        return SOAP11
    if kind == CONTENT_TYPES[SOAP12]:
        if SOAP12 not in service.versions:
            raise SoapFault("Client", f"{service.name} accepts SOAP 1.1 messages only: send them as text/xml.",
                            detail_code("unsupported_media_type"), status=415, version=SOAP11)
        return SOAP12
    accepted = " or ".join(f"SOAP {v} as {CONTENT_TYPES[v]}" for v in service.versions)
    raise SoapFault("Client", f"Unsupported content type {kind or '(none)'}. Send {accepted}.",
                    detail_code("unsupported_media_type"), status=415, version=SOAP11)


def _key_user() -> dict:
    key = presented_key()
    if not key:
        raise SoapFault("Client", "Send your API key in the X-API-Key HTTP header.", detail_code("unauthorized"),
                        status=401, headers={"WWW-Authenticate": WWW_AUTHENTICATE})
    user = user_for_key(key)
    if user is None:
        raise SoapFault("Client", "The API key is not valid.", detail_code("unauthorized"), status=401,
                        headers={"WWW-Authenticate": WWW_AUTHENTICATE})
    return user


def _wsse_user(header: list) -> tuple[dict, str]:
    """The account and Username of the WS-Security UsernameToken (PasswordText is the API key)."""
    blocks = [b for b in header if b.tag == f"{{{WSSE_NS}}}Security"]
    if not blocks:
        raise SoapFault("wsse:InvalidSecurity", "A WS-Security header with a UsernameToken is required.")
    if len(blocks) > 1:
        raise SoapFault("wsse:InvalidSecurity", "The message has more than one WS-Security header.")
    token = blocks[0].find(f"{{{WSSE_NS}}}UsernameToken")
    if token is None:
        raise SoapFault("wsse:UnsupportedSecurityToken", "The WS-Security header must carry a UsernameToken.")
    name = token.find(f"{{{WSSE_NS}}}Username")
    password = token.find(f"{{{WSSE_NS}}}Password")
    if name is None or password is None:
        raise SoapFault("wsse:InvalidSecurityToken", "The UsernameToken needs a Username and a Password.")
    if (password.get("Type") or PASSWORD_TEXT).strip() != PASSWORD_TEXT:
        raise SoapFault("wsse:UnsupportedSecurityToken", "Only PasswordText passwords are supported.")
    if len(name) or len(password):
        raise SoapFault("wsse:InvalidSecurityToken", "Username and Password must contain text only.")
    username = (name.text or "").strip()
    if not username:
        raise SoapFault("wsse:InvalidSecurityToken", "The Username is empty.")
    if len(username) > USERNAME_LIMIT:
        raise SoapFault("wsse:InvalidSecurityToken", f"The Username is longer than {USERNAME_LIMIT} characters.")
    user = user_for_key((password.text or "").strip())
    if user is None:
        raise SoapFault("wsse:FailedAuthentication", "The security token could not be authenticated or authorized.")
    return user, username


def _account_token(header: list) -> tuple[str, str]:
    """Username and PasswordText of a service account's WS-Security UsernameToken. The service the account
    belongs to checks them; NexaFlow only reads the token."""
    blocks = [b for b in header if b.tag == f"{{{WSSE_NS}}}Security"]
    if not blocks:
        raise SoapFault("wsse:InvalidSecurity", "This operation needs a WS-Security header with the service "
                                                "account's UsernameToken.")
    if len(blocks) > 1:
        raise SoapFault("wsse:InvalidSecurity", "The message has more than one WS-Security header.")
    token = blocks[0].find(f"{{{WSSE_NS}}}UsernameToken")
    if token is None:
        raise SoapFault("wsse:UnsupportedSecurityToken", "The WS-Security header must carry a UsernameToken.")
    name = token.find(f"{{{WSSE_NS}}}Username")
    password = token.find(f"{{{WSSE_NS}}}Password")
    if name is None or password is None:
        raise SoapFault("wsse:InvalidSecurityToken", "The UsernameToken needs a Username and a Password.")
    if (password.get("Type") or PASSWORD_TEXT).strip() != PASSWORD_TEXT:
        raise SoapFault("wsse:UnsupportedSecurityToken", "Only PasswordText passwords are supported.")
    if len(name) or len(password):
        raise SoapFault("wsse:InvalidSecurityToken", "Username and Password must contain text only.")
    username, secret = (name.text or "").strip(), (password.text or "").strip()
    if not username or not secret or len(username) > 100 or len(secret) > 200:
        raise SoapFault("wsse:FailedAuthentication", "The security token could not be authenticated or authorized.")
    return username, secret


def _check_headers(service, envelope) -> None:
    for block in envelope.header:
        understood = service.auth in ("wsse", "mixed") and block.tag == f"{{{WSSE_NS}}}Security"
        if must_understand(block, envelope.version) and not understood:
            ns, local = split(block.tag)
            raise SoapFault("MustUnderstand", f"The header block {local} ({ns or 'no namespace'}) was not understood.")


def _action(version: str) -> str:
    if version == SOAP11:
        value = request.headers.get("SOAPAction")
    else:
        value = request.mimetype_params.get("action")
    return (value or "").strip().strip('"').strip()


def _operation(service, envelope):
    version = envelope.version
    ns, local = split(envelope.body.tag)
    action = _action(version)
    available = service.operations_for(version)
    if action:
        op = service.by_action(action)
        if op is None or op not in available:
            if version == SOAP11:
                message = f"Server did not recognize the value of HTTP Header SOAPAction: {action}."
            else:
                message = f"The action {action} is not supported by this endpoint."
            raise SoapFault("Client", message, detail_code("unknown_action"))
        if (ns, local) != (service.namespace, op.request_element):
            raise SoapFault("Client", f"The request element {local} does not match the operation {op.name}: it "
                            f"expects {{{service.namespace}}}{op.request_element}.", detail_code("invalid_envelope"))
        return op
    if ns == service.namespace:
        op = next((o for o in available if o.request_element == local), None)
        if op is not None:
            return op
        if any(o.request_element == local for o in service.operations):
            raise SoapFault("Client", f"The operation {local} is not available on the SOAP {version} binding of "
                            f"{service.name}.", detail_code("unknown_operation"))
    raise SoapFault("Client", f"Unknown request element {{{ns}}}{local}." if ns else
                    f"Unknown request element {local}: request elements are in the namespace {service.namespace}.",
                    detail_code("unknown_operation"))


def _call(service) -> Response:
    version = SOAP11
    try:
        version = _version(service)
        data = request.get_data(cache=True)
        if not data.strip():
            raise SoapFault("Client", "The request has no SOAP envelope.", detail_code("invalid_envelope"))
        package = None
        if service.mtom and (request.mimetype or "").lower() == mtom.MULTIPART:
            package = mtom.unpack(request.content_type or "", data, service.versions)
            version, data = package.version, package.root
        if service.body_policy is not None:
            service.body_policy(data)
        if service.firewall is not None:
            service.firewall.screen_size(data)
        user = _key_user() if service.auth == "key" else None
        envelope = parse(data, version)
        if service.firewall is not None:
            service.firewall.screen(envelope.header + [envelope.body])
        if service.mtom:
            mtom.resolve(envelope.body, package.parts if package else {})
        _check_headers(service, envelope)
        op = _operation(service, envelope)
        username = ""
        if service.auth == "wsse":
            user, username = _wsse_user(envelope.header)
        elif service.auth == "mixed":
            if op.auth == "account":
                username, secret = _account_token(envelope.header)
                user = {"username": username, "full_name": username, "perms": frozenset(), "account_secret": secret}
            else:
                user = _key_user()
        g.user, g.perms = user, user["perms"]
        if op.permission and op.permission not in user["perms"]:
            raise SoapFault("Client", "Your role does not include access to this operation.",
                            detail_code("forbidden"))
        children = op.handler(Call(service, op, version, user, envelope.body, username))
    except SoapFault as fault:
        return fault_response(fault, version)
    body = Raw(f'<tns:{op.name}Response xmlns:tns="{service.namespace}">{"".join(children)}</tns:{op.name}Response>')
    return response(version, body)


@bp.route("/soap/v2/<name>", methods=METHODS, provide_automatic_options=False)
def endpoint_v2(name: str):
    return endpoint(f"v2/{name}")


@bp.route("/soap/<name>", methods=METHODS, provide_automatic_options=False)
def endpoint(name: str):
    service = SERVICES.get(name) or next((s for s in SERVICES.values() if s.address.lower() == name.lower()), None)
    if service is None:
        return http_fault(404, "There is no service at this address. GET /soap lists the services.")
    if request.method in ("GET", "HEAD"):
        return _get(service)
    if request.method == "OPTIONS":
        return Response(status=204, headers={"Allow": "GET, POST"})
    if request.method != "POST":
        return http_fault(405, f"{request.method} is not supported: GET the WSDL, POST SOAP messages.")
    return _call(service)


def register(app) -> None:
    app.register_blueprint(bp)


__all__ = ["bp", "register", "is_soap_path", "http_fault", "SERVICES", "ENV_NS"]
