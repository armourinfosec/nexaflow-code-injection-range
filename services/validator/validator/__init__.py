"""NexaFlow Code Injection Range validator: the one authority on lab state.

    POST /v1/observations            X-Observer-Token   (web, jobs)
    GET  /v1/labs, /v1/labs/<id>     X-Academy-Token    (academy)
    POST /v1/labs/<id>/{launch,mode,reset,submit}, /v1/reset-all
    GET  /v1/environment, /v1/workers/<name>/info
    GET  /healthz
"""
from __future__ import annotations

import hmac
import logging

from flask import Flask, jsonify, request

from .config import Settings, load_settings
from .rules import Observation
from .service import LabService, Reconciler
from .store import Store

__all__ = ["create_app"]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def _token_ok(header: str, expected: str) -> bool:
    supplied = request.headers.get(header, "")
    return bool(expected) and hmac.compare_digest(expected.encode(), supplied.encode())


def create_app(settings: Settings | None = None, service: LabService | None = None,
               start_reconciler: bool = False) -> Flask:
    settings = settings or load_settings()
    if service is None:
        service = LabService(settings, Store(settings.database_path))
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 512 * 1024
    app.extensions["service"] = service

    def fail(status: int, message: str):
        return jsonify({"ok": False, "error": message}), status

    def academy_guard():
        if not _token_ok("X-Academy-Token", settings.academy_token):
            return fail(401, "Unauthorized.")
        return None

    def lab_or_404(lab_id: str):
        lab = service.lab(lab_id)
        if lab is None:
            return None, fail(404, "Unknown lab.")
        return lab, None

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True, "service": "validator", "labs": len(service.labs)})

    @app.post("/v1/observations")
    def observations():
        if not _token_ok("X-Observer-Token", settings.observer_token):
            return fail(401, "Unauthorized.")
        try:
            obs = Observation.from_json(request.get_json(silent=True))
        except ValueError as exc:
            return fail(400, str(exc))
        return jsonify(service.observe(obs))

    @app.get("/v1/labs")
    def labs():
        return academy_guard() or jsonify({"labs": service.all_views()})

    @app.get("/v1/labs/<lab_id>")
    def lab_detail(lab_id: str):
        denied = academy_guard()
        if denied:
            return denied
        lab, missing = lab_or_404(lab_id)
        if missing:
            return missing
        live = request.args.get("live", "1") != "0"
        return jsonify(service.lab_view(lab, live=live, activity=True))

    @app.post("/v1/labs/<lab_id>/launch")
    def launch(lab_id: str):
        denied = academy_guard()
        if denied:
            return denied
        lab, missing = lab_or_404(lab_id)
        return missing or jsonify(service.launch(lab))

    @app.post("/v1/labs/<lab_id>/mode")
    def mode(lab_id: str):
        denied = academy_guard()
        if denied:
            return denied
        lab, missing = lab_or_404(lab_id)
        if missing:
            return missing
        body = request.get_json(silent=True) or {}
        try:
            return jsonify(service.set_mode(lab, str(body.get("mode", ""))))
        except ValueError as exc:
            return fail(400, str(exc))

    @app.post("/v1/labs/<lab_id>/reset")
    def reset(lab_id: str):
        denied = academy_guard()
        if denied:
            return denied
        lab, missing = lab_or_404(lab_id)
        if missing:
            return missing
        view, problems = service.reset(lab)
        return jsonify({**view, "ok": not problems, "problems": problems})

    @app.post("/v1/labs/<lab_id>/submit")
    def submit(lab_id: str):
        denied = academy_guard()
        if denied:
            return denied
        lab, missing = lab_or_404(lab_id)
        if missing:
            return missing
        body = request.get_json(silent=True) or {}
        accepted, message = service.submit(lab, body if isinstance(body, dict) else {})
        return jsonify({"accepted": accepted, "message": message, "lab": service.lab_view(lab)})

    @app.post("/v1/reset-all")
    def reset_all():
        denied = academy_guard()
        if denied:
            return denied
        views, problems = service.reset_all()
        return jsonify({"ok": not problems, "problems": problems, "labs": views})

    @app.get("/v1/environment")
    def environment():
        return academy_guard() or jsonify(service.environment())

    @app.get("/v1/workers/<name>/info")
    def worker_info(name: str):
        denied = academy_guard()
        if denied:
            return denied
        from .clients import ServiceError

        try:
            return jsonify(service.worker_info(name))
        except KeyError:
            return fail(404, "Unknown worker.")
        except ServiceError as exc:
            return fail(502, f"Worker did not answer: {exc}")

    @app.errorhandler(404)
    def not_found(_exc):
        return fail(404, "Not found.")

    @app.errorhandler(405)
    def not_allowed(_exc):
        return fail(405, "Method not allowed.")

    if start_reconciler:
        reconciler = Reconciler(service, settings.reconcile_interval)
        reconciler.start()
        app.extensions["reconciler"] = reconciler
    return app
