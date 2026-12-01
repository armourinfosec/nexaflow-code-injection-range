"""HTTP clients for the lab workers' control API and NexaFlow's internal fixture API (stdlib only)."""
from __future__ import annotations

import json
import urllib.error
import urllib.request


class ServiceError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _request(method: str, url: str, headers: dict, body: dict | None, timeout: float) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={**headers, "Accept": "application/json",
                                          **({"Content-Type": "application/json"} if data else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = json.loads(exc.read() or b"{}").get("error", "")
        except ValueError:
            pass
        raise ServiceError(f"HTTP {exc.code}{': ' + detail if detail else ''}", exc.code) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ServiceError(f"unreachable ({reason})") from None
    try:
        return json.loads(raw or b"{}")
    except ValueError:
        raise ServiceError("invalid JSON response") from None


class WorkerClient:
    def __init__(self, name: str, base_url: str, key: str, timeout: float = 4.0, reset_timeout: float = 20.0):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.key = key
        self.timeout = timeout
        self.reset_timeout = reset_timeout

    def _call(self, method: str, path: str, body: dict | None = None, timeout: float | None = None) -> dict:
        return _request(method, self.base_url + path, {"X-Worker-Control-Key": self.key}, body,
                        timeout or self.timeout)

    def health(self) -> dict:
        return _request("GET", self.base_url + "/healthz", {}, None, self.timeout)

    def status(self) -> dict:
        return self._call("GET", "/v1/control/status")

    def info(self) -> dict:
        return self._call("GET", "/v1/control/info", timeout=max(self.timeout, 12))

    def reset(self, seed: dict) -> dict:
        return self._call("POST", "/v1/control/reset", {"seed": seed}, timeout=self.reset_timeout)

    def set_mode(self, mode: str) -> dict:
        return self._call("POST", "/v1/control/mode", {"mode": mode}, timeout=self.reset_timeout)


class WebClient:
    def __init__(self, internal_url: str, health_url: str, token: str, timeout: float = 60.0):
        self.internal_url = internal_url.rstrip("/")
        self.health_url = health_url
        self.token = token
        self.timeout = timeout

    def health(self) -> dict:
        return _request("GET", self.health_url, {}, None, 3)

    def restore(self, datasets) -> dict:
        return _request("POST", self.internal_url + "/internal/fixtures/restore",
                        {"X-Lab-Control-Token": self.token}, {"datasets": datasets}, self.timeout)
