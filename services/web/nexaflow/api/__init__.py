"""NexaFlow REST API (/api): key authentication, JSON in and out, OpenAPI documents.

Every route is a plain handler registered on the API router (core.router); this blueprint dispatches /api
requests to it. The gateway in front of the API accepts GET and POST: PUT, PATCH and DELETE arrive as POST
with an X-HTTP-Method-Override header.
"""
from __future__ import annotations

import logging

from flask import Blueprint, Response, g, jsonify, request

from . import automations, exports, inbound, ledger, openapi, partner, v1, v2, v3  # noqa: F401 - registers the routes
from .core import ApiError, ApiRequest, authenticate, rate_limit, read_body, router

log = logging.getLogger("nexaflow.api")
bp = Blueprint("api", __name__)
DIRECT_METHODS = ("GET", "POST", "HEAD", "OPTIONS")
OVERRIDABLE = ("PUT", "PATCH", "DELETE")
ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]


def is_api_path(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def error_response(exc: ApiError, headers: dict | None = None):
    resp = jsonify(exc.payload())
    resp.status_code = exc.status
    resp.headers.update(headers or {})
    resp.headers.update(exc.headers)
    return resp


def _effective_method() -> str:
    method = request.method
    if method not in DIRECT_METHODS:
        raise ApiError(405, "method_not_allowed", "The API accepts GET and POST. Send PUT, PATCH and DELETE as POST "
                       "with an X-HTTP-Method-Override header.", headers={"Allow": "GET, POST"})
    override = (request.headers.get("X-HTTP-Method-Override") or "").strip().upper()
    if override and override != method:
        if method != "POST" or override not in OVERRIDABLE:
            raise ApiError(400, "invalid_method_override", "X-HTTP-Method-Override can turn a POST into PUT, PATCH "
                           "or DELETE.")
        return override
    return "GET" if method == "HEAD" else method


@bp.route("/api", defaults={"subpath": ""}, methods=ALL_METHODS, strict_slashes=False)
@bp.route("/api/<path:subpath>", methods=ALL_METHODS)
def dispatch(subpath: str):
    path = "/" + subpath.strip("/")
    req = ApiRequest(request.method, path, request.args)
    try:
        req.method = _effective_method()
        if req.method == "OPTIONS":
            methods = router.methods_for(path)
            if not methods:
                raise ApiError(404, "not_found", "There is no such API resource.")
            headers = {"Allow": ", ".join(methods)}
            links = router.links_for(path)
            if links:
                headers["Link"] = ", ".join(links)
            return Response(status=204, headers=headers)
        route, params = router.match(req.method, path)
        if not route.public:
            req.user = authenticate()
            g.user = req.user
            g.perms = req.user["perms"]
        if route.limit:
            rate_limit(route.limit, req)
        if req.method in ("POST", "PUT", "PATCH", "DELETE"):
            req.body, req.body_format = read_body(route)
        payload = route.handler(req, **params)
    except ApiError as exc:
        return error_response(exc, req.response_headers)
    status = 200
    if isinstance(payload, tuple):
        status, payload = payload
    if payload is None:                      # a status-only answer (204, or an error the route leaves bodiless)
        return Response(status=status, headers=req.response_headers)
    resp = jsonify(payload)
    resp.status_code = status
    resp.headers.update(req.response_headers)
    return resp


def register(app) -> None:
    app.register_blueprint(bp)
