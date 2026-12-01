"""Command-line reset, used by ``./nexaflow reset``.

    python -m validator.reset <lab-id>     reset one lab (new values, worker reseeded, NexaFlow data restored)
    python -m validator.reset all          reset every lab and restore the whole NexaFlow dataset
"""
from __future__ import annotations

import sys

from .config import load_settings
from .service import LabService
from .store import Store


def main(argv: list[str]) -> int:
    target = argv[0] if argv else "all"
    settings = load_settings()
    service = LabService(settings, Store(settings.database_path))
    if target == "all":
        views, problems = service.reset_all()
        print(f"Reset {len(views)} labs.")
    else:
        lab = service.lab(target)
        if lab is None:
            known = ", ".join(lab.lab_id for lab in service.labs)
            print(f"Unknown lab {target!r}. Known labs: {known}", file=sys.stderr)
            return 2
        _view, problems = service.reset(lab)
        print(f"Reset {lab.code} {lab.lab_id}.")
    for problem in problems:
        print(f"  warning: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
