"""Entry point: ``python -m nexaflow_worker`` (configuration from the environment)."""
from __future__ import annotations

import os


def main() -> None:
    from . import executor
    from .core import Worker
    from .server import configure_logging, make_server

    configure_logging()
    name = os.environ.get("WORKER_NAME", "render-worker")
    module = os.environ.get("LAB_MODULE", "")
    service_key = os.environ.get("SERVICE_KEY", "")
    control_key = os.environ.get("WORKER_CONTROL_KEY", "")
    if not service_key or not control_key:
        raise SystemExit("SERVICE_KEY and WORKER_CONTROL_KEY must be set")
    executor.start()                     # fork server first, while single-threaded
    worker = Worker(name, module, os.environ.get("WORKER_STATE_DIR", "/srv/worker"))
    server = make_server(worker, service_key, control_key, port=int(os.environ.get("WORKER_PORT", "8700")))
    server.serve_forever()


if __name__ == "__main__":
    main()
