"""What both GraphQL schemas share: the request context, errors with a code, global IDs and argument checks."""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal


class ApiProblem(Exception):
    """An error reported in the response's errors array, with extensions.code."""

    def __init__(self, code: str, message: str, **extensions):
        super().__init__(message)
        self.code, self.message, self.extensions = code, message, extensions


class RequestProblem(Exception):
    """A request that is answered with an HTTP error status and a single error."""

    def __init__(self, status: int, code: str, message: str, headers: dict | None = None, **extensions):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.headers = headers or {}
        self.extensions = extensions


def bad_input(message: str, argument: str | None = None) -> ApiProblem:
    return ApiProblem("BAD_USER_INPUT", message, **({"argument": argument} if argument else {}))


def not_found(message: str) -> ApiProblem:
    return ApiProblem("NOT_FOUND", message)


@dataclass
class Context:
    """The context of one GraphQL request: the account the API key belongs to."""

    user: dict
    endpoint: str

    @property
    def actor(self) -> str:
        return self.user["username"]

    def can(self, permission: str | None) -> bool:
        return permission is None or permission in self.user["perms"]

    def require(self, permission: str) -> None:
        if not self.can(permission):
            raise ApiProblem("FORBIDDEN", "Your role does not include access to this field.")


def text(value, name: str, limit: int, *, required: bool = False, default: str = "") -> str:
    """A string argument, with CRLF normalised and its length checked."""
    if value is None:
        value = default
    if not isinstance(value, str):
        raise bad_input(f"{name} must be a string.", name)
    value = value.replace("\r\n", "\n")
    if required and not value.strip():
        raise bad_input(f"{name} is required.", name)
    if len(value) > limit:
        raise bad_input(f"{name} is longer than {limit:,} characters.", name)
    return value


def service_result(res, code: str = "RENDER_FAILED", message: str | None = None) -> dict:
    """The rendering or rules service's result, or the error NexaFlow reports when it did not succeed."""
    if res.ok:
        return res.result
    if res.status == "error":
        raise ApiProblem(code, message or res.message)
    if res.status == "timeout":
        raise ApiProblem("TIMEOUT", res.message)
    raise ApiProblem("SERVICE_UNAVAILABLE", res.message)


# ---------------------------------------------------------------------------- global IDs (Relay object identification)
def to_global_id(type_name: str, pk) -> str:
    return base64.b64encode(f"{type_name}:{pk}".encode()).decode()


def from_global_id(global_id: str) -> tuple[str, str]:
    """(type name, key) of a global ID."""
    problem = bad_input("The ID is not a valid NexaFlow object ID.", "id")
    if not isinstance(global_id, str) or not global_id or len(global_id) > 200:
        raise problem
    try:
        raw = base64.b64decode(global_id + "=" * (-len(global_id) % 4), validate=True).decode("utf-8")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise problem from None
    type_name, sep, key = raw.partition(":")
    if not sep or not type_name or not key:
        raise problem
    return type_name, key


def pk_of(global_id: str, type_name: str, label: str) -> int:
    """The database key of a global ID of one type. Plain numeric keys are accepted as well."""
    if isinstance(global_id, str) and global_id.isdigit():
        return int(global_id)
    kind, key = from_global_id(global_id)
    if kind != type_name or not key.isdigit():
        raise not_found(f"Unknown {label}.")
    return int(key)


# ---------------------------------------------------------------------------- values
def num(value):
    if isinstance(value, Decimal):
        return float(value)
    return value


def iso(value):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, date):
        return value.isoformat()
    return value


def plain(value):
    return iso(num(value))
