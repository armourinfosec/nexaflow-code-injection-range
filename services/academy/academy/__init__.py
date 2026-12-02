"""Code Injection Range: the NexaFlow Security Academy training dashboard."""
from __future__ import annotations

import hmac
import secrets

from flask import Flask, abort, request, session

from .catalog import Catalog
from .clients import ValidatorClient
from .config import Settings, load_settings
from .solvefeed import SolveFeed
from .store import ProgressStore

__all__ = ["create_app"]


def create_app(settings: Settings | None = None, validator=None) -> Flask:
    settings = settings or load_settings()
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=settings.secret_key,
        SESSION_COOKIE_NAME="ci_range_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=64 * 1024,
        TEMPLATES_AUTO_RELOAD=False,
    )
    app.extensions["settings"] = settings
    app.extensions["catalog"] = Catalog(settings.labs_dir)
    app.extensions["store"] = ProgressStore(settings.database_path)
    app.extensions["validator"] = validator or ValidatorClient(
        settings.validator_url, settings.academy_token, timeout=settings.validator_timeout,
        reset_timeout=settings.reset_timeout)
    app.extensions["solvefeed"] = SolveFeed(settings.database_path, app.extensions["catalog"],
                                            app.extensions["validator"], settings.public_academy_port)

    @app.before_request
    def _csrf_protect():
        # /__solve/ has no session or token by design (templates/solve-notification.md): it changes nothing but
        # the solve messages, and its only write accepts JSON alone, which a plain cross-site form cannot send.
        if request.method == "POST" and not request.path.startswith("/__solve/"):
            expected = session.get("csrf_token", "")
            supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
            if not expected or not hmac.compare_digest(expected, supplied):
                abort(400, description="Your session expired. Reload the page and try again.")

    @app.context_processor
    def _inject_globals():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return {"csrf_token": session["csrf_token"], "settings": settings}

    @app.after_request
    def _security_headers(response):
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self' " + settings.public_app_url)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    from .solvefeed import bp as solve_bp
    from .views import bp

    app.register_blueprint(bp)
    app.register_blueprint(solve_bp)
    return app
