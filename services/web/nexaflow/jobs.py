"""NexaFlow background jobs: PDF exports to the customer portal and event-driven automation runs.

    python -m nexaflow.jobs
"""
from __future__ import annotations

import json
import logging
import os
import signal
import time

from . import db, workers
from .config import load_config

log = logging.getLogger("nexaflow.jobs")
POLL_SECONDS = 1.5
_running = True


def _stop(*_):
    global _running
    _running = False


def recover_stale() -> None:
    db.execute("UPDATE document_exports SET status = 'failed', completed_at = now(), error = 'Interrupted, please retry.' "
               "WHERE status = 'rendering' AND started_at < now() - interval '2 minutes'")
    db.execute("UPDATE automation_runs SET status = 'failed', finished_at = now(), log = log || 'Run interrupted.' "
               "WHERE status = 'running' AND started_at < now() - interval '2 minutes'")


def process_export() -> bool:
    with db.transaction() as conn:
        job = conn.execute(
            "UPDATE document_exports SET status = 'rendering', started_at = now() WHERE id = (SELECT id FROM "
            "document_exports WHERE status = 'queued' ORDER BY queued_at, id LIMIT 1 FOR UPDATE SKIP LOCKED) "
            "RETURNING *").fetchone()
    if job is None:
        return False
    doc = db.query("SELECT * FROM customer_documents WHERE id = %s", (job["document_id"],), one=True)
    cust = db.query("SELECT * FROM customers WHERE id = %s", (doc["customer_id"],), one=True)
    contact = db.query("SELECT full_name FROM contacts WHERE customer_id = %s ORDER BY is_primary DESC, id LIMIT 1",
                       (cust["id"],), one=True)
    user = db.query("SELECT * FROM users WHERE id = %s", (job["requested_by"],), one=True) or \
        {"username": "system", "full_name": "Kestrel Ridge Distribution", "title": "", "email": "noreply@kestrelridge.example"}
    profile = db.setting("company_profile", {}) or {}
    params = {
        "title": doc["title"], "body": doc["body"],
        "customer": {"name": cust["name"], "contact_name": contact["full_name"] if contact else "Accounts Team",
                     "address_line1": cust["address_line1"], "city": cust["city"], "postcode": cust["postcode"],
                     "country": cust["country"]},
        "sender": {"full_name": user["full_name"], "title": user.get("title") or "", "company": profile.get("name", ""),
                   "email": user.get("email", "")},
    }
    res = workers.call("document.export", params, inputs={"title": doc["title"], "body": doc["body"]},
                       actor=user["username"], request_ref=f"export-{job['id']}", trigger="queue")
    if res.ok:
        db.execute("UPDATE document_exports SET status = 'delivered', completed_at = now(), size_bytes = %s, page_count = %s "
                   "WHERE id = %s", (int(res.result.get("size_bytes") or 0), int(res.result.get("page_count") or 1), job["id"]))
        db.execute("UPDATE customer_documents SET status = 'delivered' WHERE id = %s", (doc["id"],))
    else:
        error = {"timeout": "The document took too long to produce.",
                 "unavailable": "The document service is unavailable."}.get(res.status, "The document could not be produced.")
        db.execute("UPDATE document_exports SET status = 'failed', completed_at = now(), error = %s WHERE id = %s",
                   (error, job["id"]))
    log.info("export %s: %s in %s ms", job["id"], res.status, res.elapsed_ms)
    return True


def _describe(action: dict) -> str:
    kind = action.get("type") or action.get("action") or "action"
    if kind == "notify":
        return f"action: notify {action.get('team') or action.get('role', '')} ({action.get('template', '')})"
    if kind == "tag":
        return f"action: tag {action.get('name') or action.get('tag', '')}"
    if kind == "set":
        return f"action: set {action.get('field', '')} = {action.get('value', '')}"
    return "action: " + json.dumps(action, ensure_ascii=False)


def process_automation_run() -> bool:
    with db.transaction() as conn:
        run = conn.execute(
            "UPDATE automation_runs SET status = 'running', started_at = now() WHERE id = (SELECT id FROM automation_runs "
            "WHERE status = 'queued' ORDER BY queued_at, id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *").fetchone()
    if run is None:
        return False
    auto = db.query("SELECT a.*, u.username AS creator FROM automations a LEFT JOIN users u ON u.id = a.created_by "
                    "WHERE a.id = %s", (run["automation_id"],), one=True)
    res = workers.call("automation.run", {"script": auto["script"], "event": run["trigger_event"], "record": run["payload"]},
                       inputs={"script": auto["script"]}, actor=auto["creator"] or "system",
                       request_ref=f"run-{run['id']}", trigger="event")
    if res.ok:
        lines = [str(l) for l in (res.result.get("log") or [])]
        lines += [_describe(a) for a in (res.result.get("actions") or []) if isinstance(a, dict)]
        status = "succeeded" if res.result.get("status") == "succeeded" else "failed"
    else:
        lines = [f"Script error: {res.message}"]
        status = "failed"
    db.execute("UPDATE automation_runs SET status = %s, finished_at = now(), duration_ms = %s, log = %s WHERE id = %s",
               (status, res.elapsed_ms, "\n".join(lines)[:64000], run["id"]))
    log.info("automation run %s (%s): %s", run["id"], auto["name"], status)
    return True


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    for key in ("SERVICE_KEY", "OBSERVER_TOKEN", "VALIDATOR_URL", "WORKER_URL_TEMPLATE"):
        os.environ.setdefault(key, cfg[key])
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    while _running:
        try:
            db.configure(cfg["DATABASE_URL"])
            recover_stale()
            break
        except Exception:
            log.warning("database not ready, retrying")
            time.sleep(2)
    log.info("job runner started")
    while _running:
        try:
            busy = process_export()
            busy = process_automation_run() or busy
        except Exception:
            log.exception("job failed")
            busy = False
        if not busy:
            time.sleep(POLL_SECONDS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
