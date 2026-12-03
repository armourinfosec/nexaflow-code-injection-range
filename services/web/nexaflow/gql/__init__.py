"""NexaFlow GraphQL APIs: the report builder API (/graphql) and the partner API (/graphql/partner).

Both take the API key of the REST API (X-API-Key or Authorization: Bearer). A request is a JSON object
{"query", "variables", "operationName"} sent with POST, or the same as query-string parameters with GET (queries
only). Errors are answered in the errors array with extensions.code. Documents are limited in size, nesting
depth and field count before they are validated or run.
"""
from __future__ import annotations

import json
import logging

from flask import Blueprint, Response, g, request
from graphql import (GraphQLError, MaxIntrospectionDepthRule, NoSchemaIntrospectionCustomRule, execute_sync, parse,
                     specified_rules, validate)
from graphql.language import (FieldNode, FragmentDefinitionNode, FragmentSpreadNode, InlineFragmentNode,
                              OperationDefinitionNode, OperationType)
from graphql.utilities import get_operation_ast

from ..api.core import ApiError, ApiRequest, WWW_AUTHENTICATE, authenticate, rate_limit
from . import partner, public
from .common import ApiProblem, Context

log = logging.getLogger("nexaflow.graphql")
bp = Blueprint("graphql", __name__)

MAX_QUERY_LENGTH = 20_000      # characters in the document
MAX_TOKENS = 4_000             # lexical tokens in the document
MAX_DEPTH = 8                  # nested selection sets in an operation (fragments expanded)
MAX_FIELDS = 250               # fields selected by an operation (fragments expanded)
ENDPOINTS = {"/graphql": (public, False), "/graphql/partner": (partner, True)}   # path -> (schema module, closed)
RULES = tuple(specified_rules) + (() if MaxIntrospectionDepthRule in specified_rules else (MaxIntrospectionDepthRule,))
CLOSED_RULES = RULES + (NoSchemaIntrospectionCustomRule,)
METHODS = ["GET", "POST", "HEAD", "OPTIONS", "PUT", "PATCH", "DELETE"]


def is_graphql_path(path: str) -> bool:
    return path == "/graphql" or path.startswith("/graphql/")


class RequestProblem(Exception):
    """A request that is answered with an HTTP error status and a single error."""

    def __init__(self, status: int, code: str, message: str, headers: dict | None = None, **extensions):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.headers = headers or {}
        self.extensions = extensions


def _response(body: dict, status: int = 200, headers: dict | None = None):
    # Keys stay in the order of the query's selections (and errors before data), as GraphQL clients expect.
    resp = Response(json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n", status=status,
                    mimetype="application/json")
    resp.headers.update(headers or {})
    return resp


def _problem_response(exc: RequestProblem, headers: dict | None = None):
    error = {"message": exc.message, "extensions": {"code": exc.code, **exc.extensions}}
    return _response({"errors": [error]}, exc.status, {**(headers or {}), **exc.headers})


# ---------------------------------------------------------------------------- the request
def _decode(raw: str, name: str):
    try:
        return json.loads(raw)
    except ValueError:
        raise RequestProblem(400, "BAD_REQUEST", f"The {name} parameter is not valid JSON.") from None


def _read_request() -> tuple[str, dict | None, str | None]:
    if request.method in ("GET", "HEAD"):
        query = request.args.get("query")
        variables = request.args.get("variables")
        variables = _decode(variables, "variables") if variables not in (None, "") else None
        operation = request.args.get("operationName") or None
    else:
        kind = (request.mimetype or "").lower()
        if kind != "application/json" and not kind.endswith("+json"):
            raise RequestProblem(415, "BAD_REQUEST", "Send the request as application/json: "
                                 '{"query": "...", "variables": {...}}.')
        try:
            body = json.loads(request.get_data(cache=True).decode("utf-8") or "null")
        except (UnicodeDecodeError, ValueError):
            raise RequestProblem(400, "BAD_REQUEST", "The request body is not valid JSON.") from None
        if isinstance(body, list):
            raise RequestProblem(400, "BAD_REQUEST", "Batched requests are not supported. Send one operation per "
                                 "request.")
        if not isinstance(body, dict):
            raise RequestProblem(400, "BAD_REQUEST", 'The request body must be a JSON object: {"query": "..."}.')
        query, variables, operation = body.get("query"), body.get("variables"), body.get("operationName")
        if isinstance(variables, str) and variables.strip():
            variables = _decode(variables, "variables")
    if not isinstance(query, str) or not query.strip():
        raise RequestProblem(400, "BAD_REQUEST", "Send the GraphQL document in the query parameter.")
    if variables is not None and not isinstance(variables, dict):
        raise RequestProblem(400, "BAD_REQUEST", "variables must be a JSON object.")
    if operation is not None and not isinstance(operation, str):
        raise RequestProblem(400, "BAD_REQUEST", "operationName must be a string.")
    if len(query) > MAX_QUERY_LENGTH:
        raise RequestProblem(400, "QUERY_TOO_COMPLEX", f"The query is longer than {MAX_QUERY_LENGTH:,} characters.")
    return query, variables or {}, operation or None


# ---------------------------------------------------------------------------- size limits
def _measure(document) -> tuple[int, int]:
    """(deepest selection nesting, fields selected) over the document's operations, fragments expanded.

    Introspection selections (__schema, __type) and __typename are not counted: MaxIntrospectionDepthRule
    limits introspection queries.
    """
    fragments = {d.name.value: d for d in document.definitions if isinstance(d, FragmentDefinitionNode)}
    fields = 0

    def walk(selection_set, depth: int, path: frozenset) -> int:
        nonlocal fields
        deepest = depth
        for sel in selection_set.selections:
            if isinstance(sel, FieldNode):
                if sel.name.value.startswith("__"):
                    continue
                fields += 1
                if fields > MAX_FIELDS:
                    raise RequestProblem(400, "QUERY_TOO_COMPLEX",
                                         f"The query selects more than {MAX_FIELDS} fields.")
                if sel.selection_set is not None:
                    if depth + 1 > MAX_DEPTH:
                        raise RequestProblem(400, "QUERY_TOO_COMPLEX",
                                             f"The query is nested more than {MAX_DEPTH} levels deep.")
                    deepest = max(deepest, walk(sel.selection_set, depth + 1, path))
            elif isinstance(sel, InlineFragmentNode):
                deepest = max(deepest, walk(sel.selection_set, depth, path))
            elif isinstance(sel, FragmentSpreadNode):
                name = sel.name.value
                if name in path or name not in fragments:
                    continue      # cycles and unknown fragments are reported by validation
                deepest = max(deepest, walk(fragments[name].selection_set, depth, path | {name}))
        return deepest

    deepest = 0
    for d in document.definitions:
        if isinstance(d, OperationDefinitionNode):
            deepest = max(deepest, walk(d.selection_set, 1, frozenset()))
    return deepest, fields


def _root_fields(document, operation) -> set[str]:
    """Names of the fields an operation selects at its root."""
    fragments = {d.name.value: d for d in document.definitions if isinstance(d, FragmentDefinitionNode)}
    names: set[str] = set()

    def walk(selection_set, seen: frozenset):
        for sel in selection_set.selections:
            if isinstance(sel, FieldNode):
                names.add(sel.name.value)
            elif isinstance(sel, InlineFragmentNode):
                walk(sel.selection_set, seen)
            elif isinstance(sel, FragmentSpreadNode) and sel.name.value in fragments and sel.name.value not in seen:
                walk(fragments[sel.name.value].selection_set, seen | {sel.name.value})

    walk(operation.selection_set, frozenset())
    return names


# ---------------------------------------------------------------------------- errors
def _format(error: GraphQLError) -> dict:
    out = error.formatted
    original = error.original_error
    if isinstance(original, ApiProblem):
        out["message"] = original.message
        out["extensions"] = {"code": original.code, **original.extensions}
    elif original is not None and not isinstance(original, GraphQLError) and error.path is not None:
        log.error("GraphQL resolver failed at %s", error.path, exc_info=original)
        out["message"] = "Internal server error."
        out["extensions"] = {"code": "INTERNAL_SERVER_ERROR"}
    else:
        extensions = dict(out.get("extensions") or {})
        extensions.setdefault("code", "BAD_USER_INPUT")
        out["extensions"] = extensions
    return out


def _with_code(errors, code: str) -> list[dict]:
    out = []
    for e in errors:
        item = e.formatted
        item["extensions"] = {**(item.get("extensions") or {}), "code": code}
        out.append(item)
    return out


# ---------------------------------------------------------------------------- the endpoint
def _execute(path: str):
    module, closed = ENDPOINTS[path]
    headers: dict = {}
    user = authenticate_graphql()
    g.user = user
    g.perms = user["perms"]
    query, variables, operation_name = _read_request()
    try:
        document = parse(query, max_tokens=MAX_TOKENS)
    except GraphQLError as exc:
        return _response({"errors": _with_code([exc], "GRAPHQL_PARSE_FAILED")}, 400)
    _measure(document)
    errors = validate(module.SCHEMA, document, CLOSED_RULES if closed else RULES)
    if errors:
        return _response({"errors": _with_code(errors, "GRAPHQL_VALIDATION_FAILED")}, 400)
    operation = get_operation_ast(document, operation_name)
    if operation is None:
        message = (f"Unknown operation named '{operation_name}'." if operation_name else
                   "Must provide operation name if query contains multiple operations.")
        raise RequestProblem(400, "OPERATION_RESOLUTION_FAILURE", message)
    if request.method != "POST" and operation.operation != OperationType.QUERY:
        raise RequestProblem(405, "METHOD_NOT_ALLOWED", "Mutations are sent with POST.", {"Allow": "POST"})
    for name, bucket in module.RATE_LIMITED_FIELDS.items():
        if name in _root_fields(document, operation):
            req = ApiRequest(request.method, path, request.args, user=user)
            try:
                rate_limit(bucket, req)
            except ApiError as exc:
                raise RequestProblem(429, "RATE_LIMITED", exc.message, exc.headers,
                                     retryAfter=int(exc.headers.get("Retry-After", "60"))) from None
            headers.update(req.response_headers)
    result = execute_sync(module.SCHEMA, document, context_value=Context(user, path), variable_values=variables,
                          operation_name=operation_name)
    body: dict = {}
    if result.errors:
        body["errors"] = [_format(e) for e in result.errors]
    if result.data is None and result.errors and all(e.path is None for e in result.errors):
        return _response(body, 400, headers)      # variable values that do not fit their types
    body["data"] = result.data
    return _response(body, 200, headers)


def authenticate_graphql() -> dict:
    try:
        return authenticate()
    except ApiError as exc:
        raise RequestProblem(401, "UNAUTHENTICATED", exc.message, {"WWW-Authenticate": WWW_AUTHENTICATE}) from None


@bp.route("/graphql", methods=METHODS, strict_slashes=False)
@bp.route("/graphql/partner", methods=METHODS, strict_slashes=False)
def endpoint():
    path = request.path.rstrip("/") or "/graphql"
    if request.method == "OPTIONS":
        return Response(status=204, headers={"Allow": "GET, POST"})
    if request.method not in ("GET", "POST", "HEAD"):
        return _problem_response(RequestProblem(405, "METHOD_NOT_ALLOWED", "Send GraphQL requests with GET or POST.",
                                                {"Allow": "GET, POST"}))
    try:
        return _execute(path)
    except RequestProblem as exc:
        return _problem_response(exc)


def error_response(code: int, text: str):
    """Errors answered by Flask itself (an unknown path under /graphql, a body over the size limit, a crash)."""
    codes = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 413: "BAD_REQUEST", 500: "INTERNAL_SERVER_ERROR"}
    return _problem_response(RequestProblem(code, codes.get(code, "BAD_REQUEST"), text))


def register(app) -> None:
    app.register_blueprint(bp)


__all__ = ["bp", "register", "is_graphql_path", "error_response", "MAX_DEPTH", "MAX_FIELDS", "MAX_TOKENS"]
