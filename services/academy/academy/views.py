"""Routes of the Code Injection Range academy."""
from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from flask import (Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request,
                   url_for)
from markupsafe import Markup, escape

from . import mdrender
from .catalog import (ACCOUNTS, CATEGORIES, CATEGORY_ORDER, COMPLETION_LABELS, DIFFICULTIES, DIFFICULTY_LABELS,
                      ENGINE_CHOICES)
from .clients import ServiceError
from .codeview import render_region

bp = Blueprint("academy", __name__)

STATUS_LABELS = {"not_started": "Not started", "in_progress": "In progress", "solved": "Solved"}
DOC_TITLES = {
    "architecture": "Architecture",
    "installation": "Installation",
    "lab-catalog": "Lab catalogue",
    "ssti-fundamentals": "SSTI fundamentals",
    "template-engine-comparison": "Template engine comparison",
    "server-side-code-injection": "Server-side code injection",
    "execution-isolation": "Execution isolation",
    "remediation": "Remediation",
    "security-model": "Security model",
    "troubleshooting": "Troubleshooting",
}


def _catalog():
    return current_app.extensions["catalog"]


def _store():
    return current_app.extensions["store"]


def _settings():
    return current_app.extensions["settings"]


def _validator():
    return current_app.extensions["validator"]


def _lab_or_404(lab_id: str):
    lab = _catalog().get(lab_id)
    if lab is None:
        abort(404)
    return lab


@bp.app_template_filter("md")
def _md_filter(text: str) -> Markup:
    return Markup(mdrender.render(text or ""))


@bp.app_template_filter("inline")
def _inline_filter(text: str) -> Markup:
    """Render a single manifest line: `code` spans only, everything else escaped."""
    escaped = str(escape(text or ""))
    return Markup(re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped))


@bp.app_template_filter("difficulty")
def _difficulty_filter(value: str | None) -> str:
    """Display name of a difficulty level: very-hard -> Very Hard."""
    return DIFFICULTY_LABELS.get(str(value or ""), str(value or "").replace("-", " ").title())


@bp.app_template_filter("when")
def _when(value: str | None) -> str:
    if not value:
        return "—"
    return str(value).replace("T", " ").replace("+00:00", " UTC").replace("Z", " UTC")


def objective_text(lab, challenge: dict | None) -> str:
    """Replace {a} and {b} with the learner's current operands (designated-value labs)."""
    text = str(lab.objective)
    operands = (challenge or {}).get("operands")
    if operands and len(operands) == 2:
        return text.replace("{a}", f"**{operands[0]}**").replace("{b}", f"**{operands[1]}**")
    return text.replace("{a}", "*a*").replace("{b}", "*b*")


@bp.app_template_filter("objective")
def _objective_filter(text: str) -> Markup:
    escaped = str(escape(text or ""))
    escaped = re.sub(r"\*\*(\d+)\*\*", r'<span class="operands">\1</span>', escaped)
    escaped = re.sub(r"\*([ab])\*", r"<em>\1</em>", escaped)
    return Markup(re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped))


# ---------------------------------------------------------------------------
# Validator state (lab list cached briefly so every page stays fast)
# ---------------------------------------------------------------------------
_CACHE: dict = {"labs": (0.0, None), "env": (0.0, None)}
_CACHE_LOCK = threading.Lock()
CACHE_TTL = 4.0
ENV_TTL = 10.0


def _cached(key: str, ttl: float, loader):
    with _CACHE_LOCK:
        at, value = _CACHE[key]
        if value is not None and time.monotonic() - at < ttl:
            return value
    try:
        value = loader()
    except ServiceError:
        value = None
    with _CACHE_LOCK:
        _CACHE[key] = (time.monotonic(), value)
    return value


def _invalidate() -> None:
    with _CACHE_LOCK:
        _CACHE["labs"] = (0.0, None)
        _CACHE["env"] = (0.0, None)


def validator_labs() -> dict[str, dict] | None:
    labs = _cached("labs", CACHE_TTL, lambda: _validator().labs())
    if labs is None:
        return None
    return {lab["lab_id"]: lab for lab in labs}


def _record_solve(lab_id: str, state: dict) -> bool:
    """Record the validator's solve in the progress store, identified by its generation and time, so that a solve the
    learner cleared from their progress is never recorded again (clearing progress resets no lab)."""
    return _store().mark_solved(lab_id, (state.get("evidence") or [])[-3:], state.get("generation"),
                                state.get("solved_at"))


def _sync_solved(states: dict[str, dict] | None) -> None:
    """Record first solves reported by the validator in the academy's own progress store."""
    if not states:
        return
    for lab_id, state in states.items():
        if state.get("solved"):
            _record_solve(lab_id, state)


def _display_status(progress: dict) -> str:
    return progress.get("status", "not_started")


@bp.app_context_processor
def _inject_env_pills():
    env = _cached("env", ENV_TTL, lambda: _validator().environment())
    total = len(_catalog().labs)
    if env is None:
        pills = [{"state": "bad", "text": "Validator unreachable",
                  "title": "The validator tracks lab state; is the range running?"}]
    else:
        online = sum(1 for w in env.get("workers", {}).values() if w.get("online"))
        pills = [
            {"state": "ok" if env.get("web") else "bad",
             "text": "NexaFlow: " + ("online" if env.get("web") else "unreachable"),
             "title": "NexaFlow business application (the target)"},
            {"state": "ok" if online == total and total else ("warn" if online else "bad"),
             "text": f"{online}/{total} workers",
             "title": f"Lab workers: {online}/{total} online (isolated worker containers that evaluate "
                      "templates and expressions)"},
        ]
    return {"env_pills": pills}


# ---------------------------------------------------------------------------
# Labs page
# ---------------------------------------------------------------------------
def first_sentence(text: str) -> str:
    text = " ".join(str(text or "").split())
    match = re.search(r"^(.+?[.!?])(\s|$)", text)
    return match.group(1) if match else text


def _search_blob(lab) -> str:
    parts = [lab.title, lab.summary, lab.application["route"], lab.application["feature"], lab.category_title,
             lab.cwe["primary"], *(lab.cwe["related"] or []), lab.engine, lab.execution.get("runtime", ""),
             lab.lab_code, lab.id, lab.application["vulnerable_parameter"], lab.technique_title or "",
             lab.api_title or "", lab.entry_point or ""]
    return " ".join(str(p) for p in parts).lower()


@bp.get("/")
def catalog():
    catalog = _catalog()
    states = validator_labs()
    _sync_solved(states)
    progress = _store().all_progress()
    category = request.args.get("category", "")
    difficulty = request.args.get("difficulty", "")
    status_filter = request.args.get("status", "")
    engine = request.args.get("engine", "")
    query = request.args.get("q", "").strip()
    statuses = {lab.id: _display_status(progress.get(lab.id, {})) for lab in catalog.labs}
    labs = catalog.labs
    if category in CATEGORIES:
        labs = [lab for lab in labs if lab.category == category]
    if difficulty in DIFFICULTIES:
        labs = [lab for lab in labs if lab.difficulty == difficulty]
    if status_filter in STATUS_LABELS:
        labs = [lab for lab in labs if statuses[lab.id] == status_filter]
    if engine:
        labs = [lab for lab in labs if lab.engine == engine]
    if query:
        labs = [lab for lab in labs if query.lower() in _search_blob(lab)]
    solved = sum(1 for lab in catalog.labs if statuses[lab.id] == "solved")
    in_progress = sum(1 for lab in catalog.labs if statuses[lab.id] == "in_progress")

    def tally(members):
        return {"total": len(members), "solved": sum(1 for lab in members if statuses[lab.id] == "solved")}

    category_stats = [(key, CATEGORIES[key][0], tally([lab for lab in catalog.labs if lab.category == key]))
                      for key in CATEGORY_ORDER if any(lab.category == key for lab in catalog.labs)]
    difficulty_stats = [(d, tally([lab for lab in catalog.labs if lab.difficulty == d])) for d in DIFFICULTIES]
    cards = [{"lab": lab, "status": statuses[lab.id], "summary": first_sentence(lab.summary),
              "search": _search_blob(lab)} for lab in labs]
    total = len(catalog.labs)
    percent = round(100 * solved / total) if total else 0
    return render_template(
        "catalog.html", cards=cards, status_labels=STATUS_LABELS, category_stats=category_stats,
        difficulty_stats=difficulty_stats, difficulties=DIFFICULTIES, engines=catalog.engines(),
        active_category=category if category in CATEGORIES else "",
        active_difficulty=difficulty if difficulty in DIFFICULTIES else "", active_status=status_filter,
        active_engine=engine, query=query, total=total, solved=solved, in_progress=in_progress, percent=percent,
        validator_online=states is not None)


# ---------------------------------------------------------------------------
# Lab page and actions
# ---------------------------------------------------------------------------
def _lab_state(lab) -> dict:
    try:
        state = _validator().lab(lab.id)
        state["online"] = True
    except ServiceError as exc:
        state = {"online": False, "error": str(exc), "worker_online": False, "mode": None, "solved": False,
                 "evidence": [], "challenge": {}, "activity": [], "submissions": {}}
    return state


def _record_if_solved(lab, state: dict) -> bool:
    if state.get("online") and state.get("solved"):
        return _record_solve(lab.id, state)
    return False


def _solve_cleared(lab, state: dict) -> bool:
    """The validator still reports a solve of this lab that the learner cleared from their progress."""
    return bool(state.get("online") and state.get("solved")
                and _store().is_cleared(lab.id, state.get("generation"), state.get("solved_at")))


@bp.get("/labs/<lab_id>")
def lab_detail(lab_id: str):
    lab = _lab_or_404(lab_id)
    store = _store()
    state = _lab_state(lab)
    _record_if_solved(lab, state)
    progress = store.progress(lab.id)
    solve_cleared = _solve_cleared(lab, state)
    sources = _settings().sources_dir
    code = {"vulnerable": render_region(sources, lab.source.get("vulnerable", "")),
            "secure": render_region(sources, lab.source.get("secure", ""), mark_sinks=False)}
    revealed = lab.hints[: progress.get("hints_revealed", 0)]
    labs = _catalog().labs
    index = labs.index(lab)
    return render_template(
        "lab.html", lab=lab, state=state, progress=progress, solve_cleared=solve_cleared, code=code,
        revealed_hints=revealed,
        display_status=_display_status(progress), status_labels=STATUS_LABELS,
        completion_label=COMPLETION_LABELS.get(lab.completion["type"], lab.completion["type"]),
        objective=objective_text(lab, state.get("challenge")), engine_choices=ENGINE_CHOICES,
        activity=store.activity(limit=8, lab_id=lab.id),
        prev_lab=labs[index - 1] if index > 0 else None,
        next_lab=labs[index + 1] if index + 1 < len(labs) else None)


@bp.post("/labs/<lab_id>/launch")
def lab_launch(lab_id: str):
    lab = _lab_or_404(lab_id)
    try:
        _validator().launch(lab.id)
    except ServiceError as exc:
        flash(f"Could not prepare the lab: {exc}. Is the range running (./nexaflow status)?", "error")
        return redirect(url_for("academy.lab_detail", lab_id=lab.id))
    _invalidate()
    _store().mark_started(lab.id)
    _store().log(lab.id, "launched", f"Opened {lab.start_path} in NexaFlow")
    return redirect(_settings().public_app_url + lab.start_path)


@bp.post("/labs/<lab_id>/reset")
def lab_reset(lab_id: str):
    lab = _lab_or_404(lab_id)
    ok, message = _reset_lab(lab)
    flash(message, "success" if ok else "error")
    return redirect(url_for("academy.lab_detail", lab_id=lab.id))


def _reset_lab(lab) -> tuple[bool, str]:
    try:
        result = _validator().reset(lab.id)
    except ServiceError as exc:
        _store().log(lab.id, "reset-failed", str(exc))
        return False, f"Reset failed: {exc}"
    _invalidate()
    problems = result.get("problems") or []
    if problems:
        _store().log(lab.id, "reset-incomplete", "; ".join(problems))
        return False, "Reset incomplete: " + "; ".join(problems)
    _store().mark_reset(lab.id)
    datasets = ", ".join(lab.reset.get("web_datasets") or [])
    _store().log(lab.id, "reset", "Lab environment restored" + (f" ({datasets})" if datasets else ""))
    return True, "Lab reset: the worker was wiped and re-seeded with new values, and NexaFlow's data was restored."


@bp.post("/labs/<lab_id>/mode")
def lab_mode(lab_id: str):
    lab = _lab_or_404(lab_id)
    mode = request.form.get("mode", "")
    if mode not in ("vulnerable", "secure"):
        abort(400)
    try:
        _validator().set_mode(lab.id, mode)
    except ServiceError as exc:
        flash(f"Could not switch the implementation: {exc}", "error")
    else:
        _invalidate()
        _store().log(lab.id, "mode", f"Switched to the {mode} implementation")
        if mode == "secure":
            flash("Patched build active. Replay your payload: it should now fail while the feature keeps working. "
                  "Completion is never recorded against the secure implementation.", "info")
        else:
            flash("Vulnerable build active.", "info")
    return redirect(url_for("academy.lab_detail", lab_id=lab.id) + "#status")


@bp.post("/labs/<lab_id>/hints")
def lab_hint(lab_id: str):
    lab = _lab_or_404(lab_id)
    _store().reveal_hint(lab.id, len(lab.hints))
    return redirect(url_for("academy.lab_detail", lab_id=lab.id) + "#hints")


@bp.post("/labs/<lab_id>/submit")
def lab_submit(lab_id: str):
    lab = _lab_or_404(lab_id)
    kind = lab.submit_kind
    if kind == "engine":
        body = {"engine": request.form.get("engine", "")[:64]}
    elif kind == "secret":
        body = {"secret": request.form.get("secret", "")[:64]}
    else:
        abort(400)
    try:
        result = _validator().submit(lab.id, body)
    except ServiceError as exc:
        flash(f"Could not check your answer: {exc}", "error")
        return redirect(url_for("academy.lab_detail", lab_id=lab.id) + "#status")
    _invalidate()
    accepted = bool(result.get("accepted"))
    _store().log(lab.id, "submitted", ("accepted" if accepted else "rejected") + f" ({kind})")
    state = result.get("lab") or {}
    if state.get("solved"):
        _record_solve(lab.id, state)
    flash(result.get("message") or ("Accepted." if accepted else "Not accepted."), "success" if accepted else "warning")
    return redirect(url_for("academy.lab_detail", lab_id=lab.id) + "#status")


@bp.get("/api/labs/<lab_id>/status")
def api_status(lab_id: str):
    lab = _lab_or_404(lab_id)
    state = _lab_state(lab)
    newly_solved = _record_if_solved(lab, state)
    progress = _store().progress(lab.id)
    solve_cleared = _solve_cleared(lab, state)
    activity = [{"at": a.get("at"), "operation": a.get("operation"), "outcome": a.get("outcome"),
                 "mode": a.get("mode"), "elapsed_ms": a.get("elapsed_ms"), "summary": a.get("summary")}
                for a in (state.get("activity") or [])[:5]]
    return jsonify({
        "lab_id": lab.id,
        "validator_online": state.get("online", False),
        "error": state.get("error") or state.get("worker_error"),
        "worker_online": state.get("worker_online", False),
        "mode": state.get("mode"),
        # solved in the lab's current generation, unless the learner cleared that solve from their progress
        "solved": bool(state.get("solved")) and not solve_cleared,
        "solve_cleared": solve_cleared,
        "evidence": state.get("evidence") or [],
        # what the objective shows the learner (operands only; the validator never sends secrets)
        "challenge": state.get("challenge") or {},
        "submissions": state.get("submissions") or {},
        "observations": state.get("observations"),
        "last_reset_at": state.get("last_reset_at"),
        "activity": activity,
        "progress_status": progress["status"],
        "solved_at": progress.get("solved_at"),
        "newly_solved": newly_solved,
    })


# ---------------------------------------------------------------------------
# Progress
# ---------------------------------------------------------------------------
@bp.get("/progress")
def progress_page():
    catalog = _catalog()
    _sync_solved(validator_labs())
    progress = _store().all_progress()
    rows = []
    for lab in catalog.labs:
        p = progress.get(lab.id, {"status": "not_started"})
        rows.append({"lab": lab, "p": p, "status": _display_status(p)})
    solved = sum(1 for row in rows if row["status"] == "solved")
    return render_template("progress.html", rows=rows, solved=solved, total=len(rows),
                           status_labels=STATUS_LABELS, activity=_store().activity(limit=40))


@bp.post("/progress/reset")
def progress_reset():
    lab_id = request.form.get("lab_id") or None
    if lab_id and _catalog().get(lab_id) is None:
        abort(404)
    try:   # what the validator reports now identifies the solves this clear forgets (asked afresh, not cached)
        states = _validator().labs()
    except ServiceError:
        states = None
    _store().reset_progress(lab_id, states)   # resets no lab
    _invalidate()
    flash("Progress cleared." if not lab_id else "Progress for this lab cleared.", "success")
    return redirect(url_for("academy.progress_page"))


@bp.post("/labs/reset-all")
def reset_all():
    try:
        result = _validator().reset_all()
    except ServiceError as exc:
        flash(f"Could not reset the labs: {exc}", "error")
        return redirect(url_for("academy.progress_page"))
    _invalidate()
    problems = result.get("problems") or []
    _store().log(None, "reset-all", "Every lab environment reset" + (" with warnings" if problems else ""))
    if problems:
        flash("Some labs could not be fully reset: " + " | ".join(problems), "error")
    else:
        flash(f"All {len(_catalog().labs)} lab environments reset and NexaFlow's data restored. Progress is kept.",
              "success")
    return redirect(url_for("academy.progress_page"))


# ---------------------------------------------------------------------------
# Accounts and environment
# ---------------------------------------------------------------------------
@bp.get("/accounts")
def accounts_page():
    catalog = _catalog()
    rows = []
    for username, (role, title) in ACCOUNTS.items():
        labs = [lab for lab in catalog.labs if username in lab.application["accounts"]]
        rows.append({"username": username, "role": role, "title": title, "labs": labs})
    return render_template("accounts.html", rows=rows)


@bp.get("/environment")
def environment():
    catalog = _catalog()
    validator = _validator()
    env = _cached("env", ENV_TTL, lambda: validator.environment())
    workers_state = (env or {}).get("workers", {})

    def probe(lab):
        entry = {"lab": lab, "worker": lab.worker, "online": bool(workers_state.get(lab.worker, {}).get("online")),
                 "mode": workers_state.get(lab.worker, {}).get("mode"), "info": None, "error": None}
        if not entry["online"]:
            entry["error"] = workers_state.get(lab.worker, {}).get("error") or "Offline"
            return entry
        try:
            entry["info"] = validator.worker_info(lab.worker)
        except ServiceError as exc:
            entry["error"] = str(exc)
        return entry

    with ThreadPoolExecutor(max_workers=8) as pool:
        entries = list(pool.map(probe, catalog.labs))
    return render_template("environment.html", entries=entries, env=env)


# ---------------------------------------------------------------------------
# Documentation (repository docs copied into the image)
# ---------------------------------------------------------------------------
def _available_docs():
    docs_dir = _settings().docs_dir
    return [(slug, title) for slug, title in DOC_TITLES.items() if (docs_dir / f"{slug}.md").is_file()]


@bp.get("/docs")
def docs_index():
    return render_template("docs.html", docs=_available_docs(), doc=None)


@bp.get("/docs/<slug>")
def docs_page(slug: str):
    if slug not in DOC_TITLES:
        abort(404)
    path = _settings().docs_dir / f"{slug}.md"
    if not path.is_file():
        abort(404)
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"\]\((?:\./)?([a-z0-9-]+)\.md(#[^)]*)?\)",
                  lambda m: f"](/docs/{m.group(1)}{m.group(2) or ''})", text)
    return render_template("docs.html", docs=_available_docs(),
                           doc={"slug": slug, "title": DOC_TITLES[slug], "text": text})


@bp.get("/healthz")
def healthz():
    return jsonify({"ok": True, "service": "academy", "labs": len(_catalog().labs)})


@bp.app_errorhandler(404)
def not_found(_exc):
    return render_template("error.html", code=404, message="That page does not exist."), 404


@bp.app_errorhandler(400)
def bad_request(exc):
    return render_template("error.html", code=400, message=getattr(exc, "description", "Bad request")), 400
