"""gunicorn entry point: ``gunicorn validator.wsgi:app`` (one worker process: it owns the reconciler)."""
from . import create_app

app = create_app(start_reconciler=True)
