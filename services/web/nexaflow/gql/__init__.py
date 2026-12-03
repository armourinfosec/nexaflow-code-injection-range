"""NexaFlow GraphQL APIs: the report builder API (/graphql), the partner API (/graphql/partner) and the
notifications API (/graphql/notifications).

All take the API key of the REST API (X-API-Key or Authorization: Bearer). A request is a JSON object
{"query", "variables", "operationName"} sent with POST, or the same as query-string parameters with GET (queries
only). The notifications API also takes a JSON array of such objects in one POST (bulk tools send their checks
that way) and answers an array. Errors are answered in the errors array with extensions.code. Documents are
limited in size, nesting depth and field count before they are validated or run; an endpoint's module can add
its own request checks (check_document, check_operation) and choose the schema a request sees (schema_for).
"""
from __future__ import annotations

import json
import logging

from dataclasses import dataclass

from flask import Blueprint, Response, g, request
from graphql import (GraphQLError, MaxIntrospectionDepthRule, NoSchemaIntrospectionCustomRule, execute_sync, parse,
                     specified_rules, validate)
from graphql.language import (FieldNode, FragmentDefinitionNode, FragmentSpreadNode, InlineFragmentNode,
                              OperationDefinitionNode, OperationType)
from graphql.utilities import get_operation_ast

from ..api.core import ApiError, ApiRequest, WWW_AUTHENTICATE, authenticate, rate_limit
from . import notifications, partner, workspace
from .common import ApiProblem, Context, RequestProblem

log = logging.getLogger("nexaflow.graphql")
bp = Blueprint("graphql", __name__)

MAX_QUERY_LENGTH = 20_000      # characters in the document
MAX_TOKENS = 4_000             # lexical tokens in the document
MAX_DEPTH = 8                  # nested selection sets in an operation (fragments expanded)
MAX_FIELDS = 250               # fields selected by an operation (fragments expanded)
ENDPOINTS = {"/graphql": (workspace, False), "/graphql/partner": (partner, True),   # path -> (schema module, closed)
             "/graphql/notifications": (notifications, False)}
RULES = tuple(specified_rules) + (() if MaxIntrospectionDepthRule in specified_rules else (MaxIntrospectionDepthRule,))
CLOSED_RULES = RULES + (NoSchemaIntrospectionCustomRule,)
METHODS = ["GET", "POST", "HEAD", "OPTIONS", "PUT", "PATCH", "DELETE"]


def is_graphql_path(path: str) -> bool:
    return path == "/graphql" or path.startswith("/graphql/")


def _response(body: dict | list, status: int = 200, headers: dict | None = None):
    # Keys stay in the order of the query's selections (and errors before data), as GraphQL clients expect.
    resp = Response(json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n", status=status,
                    mimetype="application/json")
    resp.headers.update(headers or {})
    return resp


def _problem_body(exc: RequestProblem) -> dict:
    return {"errors": [{"message": exc.message, "extensions": {"code": exc.code, **exc.extensions}}]}


def _problem_response(exc: RequestProblem, headers: dict | None = None):
    return _response(_problem_body(exc), exc.status, {**(headers or {}), **exc.headers})


# ---------------------------------------------------------------------------- the request
def _decode(raw: str, name: str):
    try:
        return json.loads(raw)
    except ValueError:
        raise RequestProblem(400, "BAD_REQUEST", f"The {name} parameter is not valid JSON.") from None


def _read_request(batch_limit: int = 0):
    """(query, variables, operation name), or for a batch (an endpoint with batch_limit) a list of them, each item
    either such a tuple or the RequestProblem that item has."""
    if request.method in ("GET", "HEAD"):
        query = request.args.get("query")
        variables = request.args.get("variables")
        variables = _decode(variables, "variables") if variables not in (None, "") else None
        operation = request.args.get("operationName") or None
        return _checked(query, variables, operation)
    kind = (request.mimetype or "").lower()
    if kind != "application/json" and not kind.endswith("+json"):
        raise RequestProblem(415, "BAD_REQUEST", "Send the request as application/json: "
                             '{"query": "...", "variables": {...}}.')
    try:
        body = json.loads(request.get_data(cache=True).decode("utf-8") or "null")
    except (UnicodeDecodeError, ValueError):
        raise RequestProblem(400, "BAD_REQUEST", "The request body is not valid JSON.") from None
    if isinstance(body, list):
        if not batch_limit:
            raise RequestProblem(400, "BAD_REQUEST", "Batched requests are not supported. Send one operation per "
                                 "request.")
        if not body or len(body) > batch_limit:
            raise RequestProblem(400, "BAD_REQUEST", f"A batch carries 1 to {batch_limit} operations.")
        items = []
        for item in body:
            try:
                items.append(_item(item))
            except RequestProblem as exc:
                items.append(exc)
        return items
    return _item(body)


def _item(body) -> tuple[str, dict | None, str | None]:
    if not isinstance(body, dict):
        raise RequestProblem(400, "BAD_REQUEST", 'The request body must be a JSON object: {"query": "..."}.')
    query, variables, operation = body.get("query"), body.get("variables"), body.get("operationName")
    if isinstance(variables, str) and variables.strip():
        variables = _decode(variables, "variables")
    return _checked(query, variables, operation)


def _checked(query, variables, operation) -> tuple[str, dict | None, str | None]:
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
class ItemFailed(Exception):
    """A document that is answered with its errors (parse or validation) and a status, without running."""

    def __init__(self, status: int, body: dict):
        super().__init__(status)
        self.status, self.body = status, body


@dataclass
class Prepared:
    document: object
    operation: OperationDefinitionNode
    variables: dict
    operation_name: str | None


def _prepare(module, closed: bool, schema, query: str, variables: dict, operation_name: str | None) -> Prepared:
    try:
        document = parse(query, max_tokens=MAX_TOKENS)
    except GraphQLError as exc:
        raise ItemFailed(400, {"errors": _with_code([exc], "GRAPHQL_PARSE_FAILED")}) from None
    _measure(document)
    check_document = getattr(module, "check_document", None)
    if check_document is not None:
        check_document(document, query, variables)
    errors = validate(schema, document, CLOSED_RULES if closed else RULES)
    if errors:
        raise ItemFailed(400, {"errors": _with_code(errors, "GRAPHQL_VALIDATION_FAILED")})
    operation = get_operation_ast(document, operation_name)
    if operation is None:
        message = (f"Unknown operation named '{operation_name}'." if operation_name else
                   "Must provide operation name if query contains multiple operations.")
        raise RequestProblem(400, "OPERATION_RESOLUTION_FAILURE", message)
    if request.method != "POST" and operation.operation != OperationType.QUERY:
        raise RequestProblem(405, "METHOD_NOT_ALLOWED", "Mutations are sent with POST.", {"Allow": "POST"})
    check_operation = getattr(module, "check_operation", None)
    if check_operation is not None:
        check_operation(document, operation)
    return Prepared(document, operation, variables, operation_name)


def _rate_limit(module, path: str, user: dict, prepared: list[Prepared], headers: dict) -> None:
    """Rate-limited fields are counted once per HTTP request, however many operations and aliases select them."""
    selected: set[str] = set()
    for item in prepared:
        selected |= _root_fields(item.document, item.operation)
    for name, bucket in module.RATE_LIMITED_FIELDS.items():
        if name in selected:
            req = ApiRequest(request.method, path, request.args, user=user)
            try:
                rate_limit(bucket, req)
            except ApiError as exc:
                raise RequestProblem(429, "RATE_LIMITED", exc.message, exc.headers,
                                     retryAfter=int(exc.headers.get("Retry-After", "60"))) from None
            headers.update(req.response_headers)


def _run(schema, path: str, user: dict, item: Prepared) -> tuple[int, dict]:
    result = execute_sync(schema, item.document, context_value=Context(user, path), variable_values=item.variables,
                          operation_name=item.operation_name)
    body: dict = {}
    if result.errors:
        body["errors"] = [_format(e) for e in result.errors]
    if result.data is None and result.errors and all(e.path is None for e in result.errors):
        return 400, body      # variable values that do not fit their types
    body["data"] = result.data
    return 200, body


def _schema(module, user: dict, query: str):
    schema_for = getattr(module, "schema_for", None)
    return module.SCHEMA if schema_for is None else schema_for(user, query, request.headers)


def _execute(path: str):
    module, closed = ENDPOINTS[path]
    headers: dict = {}
    user = authenticate_graphql()
    g.user = user
    g.perms = user["perms"]
    read = _read_request(getattr(module, "BATCH_LIMIT", 0))
    if isinstance(read, list):
        return _execute_batch(module, closed, path, user, read)
    query, variables, operation_name = read
    schema = _schema(module, user, query)
    try:
        item = _prepare(module, closed, schema, query, variables, operation_name)
    except ItemFailed as exc:
        return _response(exc.body, exc.status)
    _rate_limit(module, path, user, [item], headers)
    status, body = _run(schema, path, user, item)
    return _response(body, status, headers)


def _execute_batch(module, closed: bool, path: str, user: dict, items: list):
    """Several operations in one request: each is prepared and answered on its own, in order."""
    headers: dict = {}
    slots: list = []
    for item in items:
        if isinstance(item, RequestProblem):
            slots.append(_problem_body(item))
            continue
        query, variables, operation_name = item
        try:
            schema = _schema(module, user, query)
            slots.append((schema, _prepare(module, closed, schema, query, variables, operation_name)))
        except ItemFailed as exc:
            slots.append(exc.body)
        except RequestProblem as exc:
            slots.append(_problem_body(exc))
    _rate_limit(module, path, user, [slot[1] for slot in slots if isinstance(slot, tuple)], headers)
    answers = [_run(slot[0], path, user, slot[1])[1] if isinstance(slot, tuple) else slot for slot in slots]
    return _response(answers, 200, headers)


def authenticate_graphql() -> dict:
    try:
        return authenticate()
    except ApiError as exc:
        raise RequestProblem(401, "UNAUTHENTICATED", exc.message, {"WWW-Authenticate": WWW_AUTHENTICATE}) from None


@bp.route("/graphql", methods=METHODS, strict_slashes=False)
@bp.route("/graphql/partner", methods=METHODS, strict_slashes=False)
@bp.route("/graphql/notifications", methods=METHODS, strict_slashes=False)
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
