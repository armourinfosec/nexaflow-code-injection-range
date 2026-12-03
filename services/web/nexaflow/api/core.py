"""What every API route shares: JSON errors, routing, key authentication, request bodies and rate limits."""
from __future__ import annotations

import fcntl
import json
import os
import re
import time
from dataclasses import dataclass, field
from xml.etree.ElementTree import ParseError

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as SafeET
from flask import current_app, request
from werkzeug.datastructures import MultiDict

from . import keys

WWW_AUTHENTICATE = 'Bearer realm="NexaFlow API"'
XML_TYPES = ("application/xml", "text/xml")
FORM_TYPES = ("application/x-www-form-urlencoded", "multipart/form-data")


class ApiError(Exception):
    """An error answered as `{"error": {"code": ..., "message": ...}}` with an HTTP status."""

    def __init__(self, status: int, code: str, message: str, *, headers: dict | None = None, **extra):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.headers = headers or {}
        self.extra = extra

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, **self.extra}}


def bad_request(message: str, field_name: str | None = None) -> ApiError:
    extra = {"field": field_name} if field_name else {}
    return ApiError(400, "invalid_request", message, **extra)


def not_found(message: str) -> ApiError:
    return ApiError(404, "not_found", message)


@dataclass
class ApiRequest:
    method: str
    path: str
    args: MultiDict
    body: object = None              # the parsed body: a JSON value, or a dict for form and XML bodies
    body_format: str = "none"        # json | form | xml | none
    user: dict | None = None
    response_headers: dict = field(default_factory=dict)

    @property
    def actor(self) -> str:
        return self.user["username"] if self.user else "system"

    def require(self, permission: str) -> None:
        if self.user is None or permission not in self.user["perms"]:
            raise ApiError(403, "forbidden", "Your role does not include access to this resource.")

    def json_object(self) -> dict:
        if self.body_format == "none":
            return {}
        if not isinstance(self.body, dict):
            raise bad_request("The request body must be a JSON object.")
        return self.body


@dataclass
class Route:
    method: str
    pattern: str
    regex: re.Pattern
    handler: object
    public: bool = False
    batch: bool = True
    limit: str | None = None
    formats: tuple = ("json",)
    links: object = None             # OPTIONS: fn(path params) -> list of Link header values


class Router:
    """Matches `/v2/...` paths (relative to /api) to handler functions, for direct calls and batches alike."""

    def __init__(self):
        self.routes: list[Route] = []

    def route(self, method: str, pattern: str, *, public: bool = False, batch: bool = True, limit: str | None = None,
              formats: tuple = ("json",), links=None):
        regex = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern) + "/?$")

        def decorator(fn):
            self.routes.append(Route(method, pattern, regex, fn, public, batch, limit, formats, links))
            return fn
        return decorator

    def match(self, method: str, path: str) -> tuple[Route, dict]:
        method = "GET" if method == "HEAD" else method
        allowed = []
        for route in self.routes:
            m = route.regex.match(path)
            if m:
                if route.method == method:
                    return route, m.groupdict()
                allowed.append(route.method)
        if allowed:
            raise ApiError(405, "method_not_allowed", f"{method} is not supported on this resource.",
                           headers={"Allow": ", ".join(sorted(set(allowed)))})
        raise not_found("There is no such API resource.")

    def methods_for(self, path: str) -> list[str]:
        return sorted({r.method for r in self.routes if r.regex.match(path)})

    def links_for(self, path: str) -> list[str]:
        """Link header values the routes of this path announce to OPTIONS requests."""
        out: list[str] = []
        for r in self.routes:
            m = r.regex.match(path)
            if m and r.links is not None:
                out.extend(v for v in r.links(**m.groupdict()) if v not in out)
        return out


router = Router()


# ---------------------------------------------------------------------------- authentication
def presented_key() -> str:
    key = (request.headers.get("X-API-Key") or "").strip()
    if not key:
        auth = request.headers.get("Authorization") or ""
        if auth[:7].lower() == "bearer ":
            key = auth[7:].strip()
    return key


def authenticate() -> dict:
    key = presented_key()
    if not key:
        raise ApiError(401, "unauthorized", "Send your API key in the X-API-Key header or as an "
                       "Authorization: Bearer token.", headers={"WWW-Authenticate": WWW_AUTHENTICATE})
    user = keys.user_for_key(key)
    if user is None:
        raise ApiError(401, "unauthorized", "The API key is not valid.", headers={"WWW-Authenticate": WWW_AUTHENTICATE})
    return user


# ---------------------------------------------------------------------------- request bodies
def _content_type() -> str:
    return (request.mimetype or "").lower()


def xml_document(data: bytes):
    """Parse an XML request body. Document type declarations, entities and external references are refused."""
    try:
        return SafeET.fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException:
        raise ApiError(400, "invalid_xml", "Document type declarations and entities are not allowed.") from None
    except ParseError:
        raise ApiError(400, "invalid_xml", "The request body is not well-formed XML.") from None


def read_body(route: Route) -> tuple[object, str]:
    data = request.get_data(cache=True)
    if not data:
        return None, "none"
    kind = _content_type()
    if kind == "application/json" or kind.endswith("+json"):
        fmt = "json"
    elif kind in FORM_TYPES:
        fmt = "form"
    elif kind in XML_TYPES:
        fmt = "xml"
    else:
        fmt = "other"
    if fmt not in route.formats:
        accepted = {"json": "application/json", "form": "application/x-www-form-urlencoded",
                    "xml": "application/xml"}
        names = " or ".join(accepted[f] for f in route.formats)
        raise ApiError(415, "unsupported_media_type", f"Send the request body as {names}.")
    if fmt == "json":
        try:
            return json.loads(data.decode("utf-8")), "json"
        except (UnicodeDecodeError, ValueError):
            raise ApiError(400, "invalid_json", "The request body is not valid JSON.") from None
    if fmt == "form":
        return {k: request.form.get(k, "") for k in request.form.keys()}, "form"
    return xml_document(data), "xml"


# ---------------------------------------------------------------------------- rate limits
LIMITS = {"checks": (10, 60), "batch": (10, 60),          # name -> (requests, seconds), per API key
          "deliverability": (10, 60),                          # GraphQL notificationDeliverable
          "notification-checks": (10, 60),                     # /graphql/notifications delivery checks
          "dry-run": (120, 60)}                                # v3 notification dry runs


def rate_limit(name: str, req: ApiRequest) -> None:
    allowed, window = LIMITS[name]
    path = current_app.config.get("API_RATE_FILE") or "/tmp/nexaflow-api-rate.json"
    bucket = f"{name}:{req.actor}"
    now = time.time()
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    with os.fdopen(fd, "r+", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            state = json.loads(fh.read() or "{}")
        except ValueError:
            state = {}
        state = {k: [t for t in v if now - t < window] for k, v in state.items() if isinstance(v, list)}
        hits = state.get(bucket, [])
        if len(hits) >= allowed:
            retry = max(1, int(window - (now - min(hits))) + 1)
            fh.seek(0)
            fh.truncate()
            fh.write(json.dumps(state))
            raise ApiError(429, "rate_limited", f"Too many requests: at most {allowed} every {window} seconds. "
                           f"Try again in {retry} seconds.",
                           headers={"Retry-After": str(retry), "X-RateLimit-Limit": str(allowed),
                                    "X-RateLimit-Remaining": "0"})
        hits.append(now)
        state[bucket] = hits
        fh.seek(0)
        fh.truncate()
        fh.write(json.dumps(state))
    req.response_headers.update({"X-RateLimit-Limit": str(allowed),
                                 "X-RateLimit-Remaining": str(allowed - len(hits))})


# ---------------------------------------------------------------------------- helpers for handlers
def text_field(data: dict, name: str, limit: int, *, required: bool = False, default: str = "") -> str:
    value = data.get(name, default)
    if value is None:
        value = default
    if not isinstance(value, str):
        raise bad_request(f"{name} must be a string.", name)
    value = value.replace("\r\n", "\n")
    if required and not value.strip():
        raise bad_request(f"{name} is required.", name)
    if len(value) > limit:
        raise bad_request(f"{name} is longer than {limit:,} characters.", name)
    return value


def int_arg(args: MultiDict, name: str, default: int, low: int, high: int) -> int:
    raw = args.get(name)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except ValueError:
        raise bad_request(f"{name} must be a whole number.", name) from None
    if not low <= value <= high:
        raise bad_request(f"{name} must be between {low} and {high}.", name)
    return value


def service_failure(res, code: str = "render_failed") -> ApiError:
    """The error for a rendering or rules service call that did not succeed."""
    if res.status == "error":
        return ApiError(422, code, res.message)
    if res.status == "timeout":
        return ApiError(504, "timeout", res.message)
    return ApiError(503, "unavailable", res.message)
