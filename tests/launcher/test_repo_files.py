"""Every file the range needs is in git, so a fresh clone builds and runs the same as this folder.

A file can be on disk here and still never reach a clone, because an ignore pattern that is too broad hides it
from git. An unanchored `reports/` in .gitignore once hid services/web/nexaflow/templates/reports/: SSTI-03 and
every /reports page answered 500 (TemplateNotFound) on a fresh clone while every test here passed. These tests ask
git itself, so they skip where git or this repository is not available (inside the containers, for example).

    python3 -m unittest discover -s tests/launcher -v
"""
from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
SOURCE_TREES = ("services", "labs", "tools")

# Output that tools write beside the sources, or that the images install for themselves. It is never committed.
GENERATED_ANYWHERE = {"__pycache__", ".pytest_cache", ".venv", "venv"}
GENERATED_BESIDE = {"node_modules": "package.json", "vendor": "composer.json", "target": "pom.xml"}
GENERATED_SUFFIXES = (".pyc", ".pyo", ".pyd")

RENDER_TEMPLATE = re.compile(r"""\brender_template\(\s*(["'])([^"']+)\1""")
JINJA_REFERENCE = re.compile(r"""\{%-?\s*(?:extends|include|import|from)\s+(["'])([^"']+)\1""")


def in_own_repository() -> bool:
    """True when git is installed and this folder is the top of its own work tree (not a parent repository's)."""
    if not shutil.which("git") or not (APP / ".git").exists():
        return False
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=APP, capture_output=True, text=True)
    return top.returncode == 0 and Path(top.stdout.strip()).resolve() == APP


def git_paths(*args: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", *args, "--", *SOURCE_TREES], cwd=APP, capture_output=True,
                         check=True).stdout
    return [path for path in out.decode("utf-8").split("\0") if path]


def generated(path: str) -> bool:
    parts = Path(path.rstrip("/")).parts
    for i, part in enumerate(parts):
        if part in GENERATED_ANYWHERE:
            return True
        beside = GENERATED_BESIDE.get(part)
        if beside and (APP.joinpath(*parts[:i]) / beside).is_file():
            return True
    return path.endswith(GENERATED_SUFFIXES)


def template_root(source: Path) -> Path | None:
    """The folder a template name in `source` is looked up in.

    A template's own references resolve from the `templates` folder that holds it; a Flask app's render_template
    names resolve from the `templates` folder beside its package, the nearest one up the tree.
    """
    for folder in source.parents:
        if folder.name == "templates":
            return folder
        if (folder / "templates").is_dir():
            return folder / "templates"
        if folder == APP / "services":
            return None
    return None


def template_references() -> dict[str, set[str]]:
    """Each template file the code names, as a path from the repository root, with the files that name it."""
    found: dict[str, set[str]] = {}
    for source in sorted((APP / "services").rglob("*")):
        rel = source.relative_to(APP).as_posix()
        if not source.is_file() or generated(rel):
            continue
        if source.suffix == ".py":
            pattern = RENDER_TEMPLATE
        elif "templates" in source.relative_to(APP).parts:
            pattern = JINJA_REFERENCE
        else:
            continue
        names = [m.group(2) for m in pattern.finditer(source.read_text(encoding="utf-8", errors="replace"))]
        root = template_root(source)
        if not names or root is None:
            continue
        for name in names:
            found.setdefault((root / name).relative_to(APP).as_posix(), set()).add(rel)
    return found


@unittest.skipUnless(in_own_repository(), "git or this folder's own repository is not available")
class RepositoryFilesTest(unittest.TestCase):
    def test_no_file_under_services_labs_or_tools_is_ignored(self):
        ignored = [p for p in git_paths("--others", "--ignored", "--exclude-standard", "--directory")
                   if not generated(p)]
        self.assertEqual(ignored, [], "git ignores these, so a fresh clone does not have them; anchor or narrow "
                                      "the .gitignore pattern that matches them (git check-ignore -v <path>)")

    def test_no_tracked_file_matches_an_ignore_pattern(self):
        # A pattern that matches a tracked file is too broad: the next file added beside it is silently left out.
        matched = git_paths("--cached", "--ignored", "--exclude-standard")
        self.assertEqual(matched, [], "these tracked files match a .gitignore pattern (git check-ignore -v --no-index)")

    def test_every_template_the_code_names_is_tracked(self):
        references = template_references()
        tracked = set(git_paths("--cached"))
        # The scan itself must work: it finds the templates of both Flask apps, including the Reports pages.
        for template in ("services/web/nexaflow/templates/base.html",
                         "services/web/nexaflow/templates/reports/index.html",
                         "services/web/nexaflow/templates/reports/generate.html",
                         "services/web/nexaflow/templates/reports/layout.html",
                         "services/web/nexaflow/templates/reports/run.html"):
            self.assertIn(template, references)
        self.assertTrue(any(t.startswith("services/academy/") for t in references), "no Academy template found")
        missing = {t: sorted(where) for t, where in sorted(references.items()) if t not in tracked}
        self.assertEqual(missing, {}, "these templates are named in the code but are not in git, so a fresh clone "
                                      "answers 500 (TemplateNotFound)")


if __name__ == "__main__":
    unittest.main()
