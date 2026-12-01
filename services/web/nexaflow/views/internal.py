"""Internal fixture API (port 9000 only, never published through the gateway)."""
from __future__ import annotations

import hmac

from flask import Blueprint, current_app, jsonify, request

from .. import auth, db, fixtures

bp = Blueprint("internal", __name__, url_prefix="/internal")


@bp.post("/fixtures/restore")
def restore():
    expected = current_app.config["LAB_CONTROL_TOKEN"]
    supplied = request.headers.get("X-Lab-Control-Token", "")
    if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
        return jsonify({"ok": False, "error": "Unauthorized."}), 401
    body = request.get_json(silent=True) or {}
    datasets = body.get("datasets")
    if datasets != "all" and not (isinstance(datasets, list) and all(isinstance(d, str) for d in datasets)):
        return jsonify({"ok": False, "error": "datasets must be a list of names or \"all\"."}), 400
    try:
        with db.transaction() as conn:
            restored = fixtures.restore(conn, datasets)
    except fixtures.UnknownDataset as exc:
        return jsonify({"ok": False, "error": f"Unknown dataset: {exc}"}), 400
    if datasets == "all":
        auth.set_lab_passwords(current_app)
    return jsonify({"ok": True, "restored": restored})
