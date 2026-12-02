"""gunicorn entry point: ``gunicorn academy.wsgi:app``."""
from . import create_app
from .solvefeed import start_poller

app = create_app()
# Announce solves without waiting for an academy request: one worker polls the validator every 3 s.
start_poller(app)
