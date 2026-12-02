"""Lab orchestration: challenges, worker seeding and mode, observations, submissions and resets."""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import rules
from .clients import ServiceError, WebClient, WorkerClient
from .config import Settings
from .manifests import LabSpec, load_labs
from .rules import Observation
from .store import Store, now_iso

log = logging.getLogger("nexaflow.validator")
MODES = ("vulnerable", "secure")


class LabService:
    def __init__(self, settings: Settings, store: Store, labs: list[LabSpec] | None = None,
                 worker_factory=None, web_client=None):
        self.settings = settings
        self.store = store
        self.labs = labs if labs is not None else load_labs(settings.labs_dir)
        self.by_id = {lab.lab_id: lab for lab in self.labs}
        self.by_worker = {lab.worker: lab for lab in self.labs}
        self._worker_factory = worker_factory or self._default_worker
        self.web = web_client or WebClient(settings.web_internal_url, settings.web_health_url,
                                           settings.lab_control_token, settings.restore_timeout)
        self._locks = {lab.lab_id: threading.RLock() for lab in self.labs}
        self._status_cache: dict[str, dict] = {}
        self._cache_lock = threading.Lock()
        self._web_ok: tuple[float, bool] = (0.0, False)
        self.ensure_initialized()

    # ------------------------------------------------------------------ plumbing
    def _default_worker(self, name: str) -> WorkerClient:
        return WorkerClient(name, self.settings.worker_url(name), self.settings.worker_key(name),
                            timeout=self.settings.worker_timeout, reset_timeout=self.settings.reset_timeout)

    def worker(self, lab: LabSpec) -> WorkerClient:
        return self._worker_factory(lab.worker)

    def lab(self, lab_id: str) -> LabSpec | None:
        return self.by_id.get(lab_id)

    def ensure_initialized(self) -> None:
        for lab in self.labs:
            if self.store.get(lab.lab_id) is None:
                self.store.create(lab.lab_id, lab.worker, rules.new_challenge(lab))

    def _cache(self, lab: LabSpec, status: dict | None, error: str | None = None) -> None:
        with self._cache_lock:
            self._status_cache[lab.lab_id] = {"status": status, "error": error, "at": time.monotonic()}

    def cached_status(self, lab: LabSpec) -> dict:
        with self._cache_lock:
            return dict(self._status_cache.get(lab.lab_id) or {"status": None, "error": "not checked yet"})

    # ------------------------------------------------------------------ worker sync
    def _push_seed(self, lab: LabSpec, state: dict) -> dict:
        status = self.worker(lab).reset(rules.worker_seed(state["challenge"]))
        self.store.update(lab.lab_id, needs_seed=False, seeded_at=now_iso())
        return status

    def sync_worker(self, lab: LabSpec) -> dict | None:
        """Bring one worker in line with the stored state: seed it when it lost (or never had) its
        values, and correct its mode. Returns the worker's status, or None when it is offline."""
        with self._locks[lab.lab_id]:
            state = self.store.get(lab.lab_id)
            client = self.worker(lab)
            try:
                status = client.status()
                if state["needs_seed"] or not status.get("seeded"):
                    status = self._push_seed(lab, state)
                if status.get("mode") != state["mode"]:
                    status = client.set_mode(state["mode"])
            except ServiceError as exc:
                self._cache(lab, None, str(exc))
                return None
            self._cache(lab, status)
            return status

    def reconcile_once(self) -> None:
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(self._safe_sync, self.labs))
        self._refresh_web()

    def _safe_sync(self, lab: LabSpec) -> None:
        try:
            self.sync_worker(lab)
        except Exception:  # the reconciler must keep running
            log.exception("reconcile %s failed", lab.lab_id)

    def _refresh_web(self) -> bool:
        try:
            self.web.health()
            ok = True
        except ServiceError:
            ok = False
        self._web_ok = (time.monotonic(), ok)
        return ok

    def web_online(self) -> bool:
        at, ok = self._web_ok
        if time.monotonic() - at > 15:
            return self._refresh_web()
        return ok

    # ------------------------------------------------------------------ views
    def lab_view(self, lab: LabSpec, live: bool = False, activity: bool = False) -> dict:
        if live:
            self.sync_worker(lab)
        state = self.store.get(lab.lab_id)
        cached = self.cached_status(lab)
        status = cached.get("status") or {}
        view = {
            "lab_id": lab.lab_id,
            "code": lab.code,
            "worker": lab.worker,
            "mode": state["mode"],
            "worker_mode": status.get("mode"),
            "worker_online": cached.get("status") is not None,
            "worker_error": cached.get("error"),
            "seeded": bool(status.get("seeded")) and not state["needs_seed"],
            "solved": state["solved"],
            "solved_at": state["solved_at"],
            "evidence": state["evidence"],
            "challenge": rules.public_challenge(lab, state["challenge"]),
            "completion_type": lab.completion_type,
            "submissions": {"kind": lab.submit, "engine": state["engine_ok"],
                            "designated": state["designated_ok"], "attempts": state["attempts"]},
            "last_reset_at": state["last_reset_at"],
            "generation": state["generation"],          # bumps on every reset (read by the solve feed)
            "observations": self.store.count(lab.lab_id),
        }
        if activity:
            view["activity"] = self.store.activity(lab.lab_id)
        return view

    def all_views(self) -> list[dict]:
        return [self.lab_view(lab) for lab in self.labs]

    def environment(self) -> dict:
        workers = {}
        for lab in self.labs:
            cached = self.cached_status(lab)
            status = cached.get("status") or {}
            workers[lab.worker] = {"lab_id": lab.lab_id, "online": cached.get("status") is not None,
                                   "mode": status.get("mode"), "seeded": bool(status.get("seeded")),
                                   "error": cached.get("error")}
        return {"web": self.web_online(), "workers": workers}

    # ------------------------------------------------------------------ academy actions
    def launch(self, lab: LabSpec) -> dict:
        self.store.update(lab.lab_id, mode="vulnerable")
        self.sync_worker(lab)
        return self.lab_view(lab)

    def set_mode(self, lab: LabSpec, mode: str) -> dict:
        if mode not in MODES:
            raise ValueError("mode must be 'vulnerable' or 'secure'")
        self.store.update(lab.lab_id, mode=mode)
        self.sync_worker(lab)
        return self.lab_view(lab)

    def reset(self, lab: LabSpec, restore_web: bool = True) -> tuple[dict, list[str]]:
        problems: list[str] = []
        with self._locks[lab.lab_id]:
            self.store.rotate(lab.lab_id, rules.new_challenge(lab))
            state = self.store.get(lab.lab_id)
            try:
                status = self._push_seed(lab, state)
                if status.get("mode") != state["mode"]:
                    status = self.worker(lab).set_mode(state["mode"])
                self._cache(lab, status)
            except ServiceError as exc:
                self._cache(lab, None, str(exc))
                problems.append(f"lab worker {lab.worker}: {exc} (it is reseeded as soon as it answers)")
        if restore_web and lab.web_datasets:
            try:
                self.web.restore(list(lab.web_datasets))
            except ServiceError as exc:
                problems.append(f"NexaFlow data: {exc}")
        return self.lab_view(lab), problems

    def reset_all(self) -> tuple[list[dict], list[str]]:
        problems: list[str] = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda lab: self.reset(lab, restore_web=False), self.labs))
        for _view, lab_problems in results:
            problems.extend(lab_problems)
        try:
            self.web.restore("all")
        except ServiceError as exc:
            problems.append(f"NexaFlow data: {exc}")
        return [view for view, _ in results], problems

    def submit(self, lab: LabSpec, body: dict) -> tuple[bool, str]:
        with self._locks[lab.lab_id]:
            state = self.store.get(lab.lab_id)
            if lab.submit == "engine":
                answer = str(body.get("engine") or "")
                if not answer.strip():
                    return False, "Choose the template engine first."
                if not rules.engine_answer_ok(answer):
                    self.store.update(lab.lab_id, attempts=state["attempts"] + 1)
                    return False, f"{answer} is not the engine behind this preview. Compare how it treats {{{{7*'7'}}}}."
                self.store.update(lab.lab_id, engine_ok=True)
                if state["solved"]:
                    return True, "Correct: Twig (PHP). The lab is already solved."
                if state["designated_ok"]:
                    self.store.mark_solved(lab.lab_id, "Twig identified, after the server computed the "
                                                       "designated value in an email preview")
                    return True, "Correct: Twig (PHP). Both steps are done: the lab is solved."
                self.store.add_evidence(lab.lab_id, "Engine correctly identified as Twig")
                return True, ("Correct: Twig (PHP). Now make the email preview compute the product shown in "
                              "the objective.")
            if lab.submit == "secret":
                secret = str(body.get("secret") or "").strip()
                if not secret:
                    return False, "Enter the value you extracted."
                if self.store.count_vulnerable(lab.lab_id, lab.operation, state["generation"]) == 0:
                    return False, ("No test notification has been sent against the vulnerable build since the "
                                   "last reset. Extract the value through NexaFlow first.")
                expected = (state["challenge"].get("values") or {}).get("relay_password", "")
                if not rules.secret_matches(secret, expected):
                    self.store.update(lab.lab_id, attempts=state["attempts"] + 1)
                    return False, "That is not the current relay password. Check each character again."
                self.store.mark_solved(lab.lab_id, "The mail-relay password was extracted character by "
                                                   "character through the notification test and submitted")
                return True, "Correct. The relay password was extracted blind: the lab is solved."
            return False, "This lab has nothing to submit: it is checked from NexaFlow's behaviour."

    # ------------------------------------------------------------------ observations
    def observe(self, obs: Observation) -> dict:
        lab = self.by_worker.get(obs.worker)
        if lab is None:
            return {"accepted": False, "reason": "unknown worker"}
        with self._locks[lab.lab_id]:
            state = self.store.get(lab.lab_id)
            verdict = rules.evaluate(lab, state["challenge"], obs, state["mode"], engine_ok=state["engine_ok"])
            if verdict.designated and not state["designated_ok"]:
                self.store.update(lab.lab_id, designated_ok=True)
                if verdict.outcome == "progress":
                    self.store.add_evidence(lab.lab_id, verdict.summary)
            newly = False
            if verdict.solved:
                newly = self.store.mark_solved(lab.lab_id, verdict.summary)
            self.store.record(lab.lab_id, state["generation"], obs, verdict.outcome, verdict.summary)
        return {"accepted": True, "lab_id": lab.lab_id, "outcome": verdict.outcome, "solved_now": newly}

    def worker_info(self, name: str) -> dict:
        lab = self.by_worker.get(name)
        if lab is None:
            raise KeyError(name)
        return self.worker(lab).info()


class Reconciler(threading.Thread):
    def __init__(self, service: LabService, interval: float):
        super().__init__(name="reconciler", daemon=True)
        self.service = service
        self.interval = interval
        self.stopped = threading.Event()

    def run(self) -> None:
        while not self.stopped.is_set():
            try:
                self.service.reconcile_once()
            except Exception:
                log.exception("reconcile pass failed")
            self.stopped.wait(self.interval)

    def stop(self) -> None:
        self.stopped.set()
