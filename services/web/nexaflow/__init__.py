"""NexaFlow: business process automation and document management."""
from __future__ import annotations

import logging

from flask import Flask, abort, g, jsonify, render_template, request

from . import auth, db, presentation
from .config import APP_BUILD, APP_VERSION, INTERNAL_PORT, load_config

log = logging.getLogger("nexaflow")


def _local_port() -> int:
    sock = request.environ.get("gunicorn.socket")
    if sock is not None:
        try:
            return int(sock.getsockname()[1])
        except (OSError, IndexError, TypeError):
            pass
    try:
        return int(request.environ.get("SERVER_PORT") or 0)
    except ValueError:
        return 0


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(load_config())
    if test_config:
        app.config.update(test_config)
    db.configure(app.config["DATABASE_URL"])
    presentation.register(app)
    app.jinja_env.globals.update(csrf_token=auth.csrf_token, can=auth.can, app_version=APP_VERSION,
                                 app_build=APP_BUILD)
    app.config.setdefault("_LAB_PASSWORDS_SET", False)

    from . import api, gql, soap
    from .views import (admin, agent_signature, approval_delegation, approval_integrations, approvals,
                        auth as auth_views, automation_imports, contract_layouts, customers, developers, documents,
                        dunning, export_templates, internal, invoices, main, mail, partner_portal, partner_triggers,
                        pricing, rate_cards, reports, shared_dashboards, support, workflows)

    for module in (auth_views, main, customers, invoices, documents, mail, reports, workflows, approvals, pricing,
                   support, admin, developers, internal, partner_portal, export_templates, dunning, automation_imports,
                   contract_layouts, approval_integrations, rate_cards, partner_triggers, shared_dashboards,
                   agent_signature, approval_delegation):
        app.register_blueprint(module.bp)
    api.register(app)
    soap.register(app)
    gql.register(app)

    def _ensure_passwords():
        if app.config["_LAB_PASSWORDS_SET"]:
            return
        try:
            auth.set_lab_passwords(app)
            app.config["_LAB_PASSWORDS_SET"] = True
        except Exception:  # database not reachable yet: try again on the next request
            log.warning("could not set account passwords yet", exc_info=True)

    with app.app_context():
        _ensure_passwords()

    @app.before_request
    def _before():
        port = _local_port()
        internal = request.path.startswith("/internal/")
        if internal and port != INTERNAL_PORT:
            abort(404)
        if port == INTERNAL_PORT and not internal and request.path != "/healthz":
            abort(404)
        g.user = None
        g.perms = frozenset()
        if internal or request.path.startswith("/static/") or request.path == "/healthz":
            return None
        if api.is_api_path(request.path):
            return None          # the API authenticates every request with its key (nexaflow.api)
        if soap.is_soap_path(request.path):
            return None          # so do the SOAP services, with the key or a WS-Security token (nexaflow.soap)
        if gql.is_graphql_path(request.path):
            return None          # and the GraphQL APIs, with the key (nexaflow.gql)
        _ensure_passwords()
        auth.load_user()
        return auth.check_csrf()

    @app.context_processor
    def _context():
        user = g.get("user")
        ctx = {"current_user": user, "org_name": "Kestrel Ridge Distribution", "nav_counts": {}}
        if user is not None:
            profile = db.setting("company_profile", {}) or {}
            ctx["org_name"] = profile.get("name", ctx["org_name"])
            counts = {}
            if auth.can("approvals.act"):
                counts["approvals"] = db.scalar("SELECT COUNT(*) FROM purchase_requests WHERE status = 'pending'")
            if auth.can("support.view"):
                counts["tickets"] = db.scalar("SELECT COUNT(*) FROM support_tickets WHERE status = 'open'")
            if auth.can("automation.approve"):
                counts["automation"] = db.scalar("SELECT COUNT(*) FROM automations WHERE status = 'pending_approval'")
            ctx["nav_counts"] = counts
        return ctx

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                                "script-src 'self'; frame-src 'self'; form-action 'self'; base-uri 'self'")
        if request.path.startswith("/static/"):
            resp.headers.setdefault("Cache-Control", "public, max-age=3600")
        else:
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    @app.get("/healthz")
    def healthz():
        try:
            db.scalar("SELECT 1")
        except Exception:
            return jsonify({"ok": False}), 503
        return jsonify({"ok": True})

    def _error(code: int, title: str, text: str):
        if request.path.startswith("/internal/"):
            return jsonify({"ok": False, "error": title}), code
        if api.is_api_path(request.path):
            codes = {403: "forbidden", 404: "not_found", 405: "method_not_allowed", 413: "too_large",
                     500: "server_error"}
            return jsonify({"error": {"code": codes.get(code, "error"), "message": text}}), code
        if soap.is_soap_path(request.path):
            return soap.http_fault(code, text)
        if gql.is_graphql_path(request.path):
            return gql.error_response(code, text)
        return render_template("error.html", code=code, title=title, text=text), code

    app.register_error_handler(403, lambda e: _error(403, "Access denied",
                                                     "Your role does not include access to this page."))
    app.register_error_handler(404, lambda e: _error(404, "Page not found",
                                                     "The page you were looking for does not exist or has moved."))
    app.register_error_handler(405, lambda e: _error(405, "Not allowed", "That action is not available here."))
    app.register_error_handler(413, lambda e: _error(413, "Too large", "The submitted content is too large."))
    app.register_error_handler(500, lambda e: _error(500, "Something went wrong",
                                                     "We could not complete your request. Please try again."))
    return app
