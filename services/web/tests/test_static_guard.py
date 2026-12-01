"""NexaFlow never compiles or evaluates user-supplied templates or code in its own process.

Templates, formulas, rules and scripts are evaluated only by the separate rendering and rules services. This
test fails the build if a dynamic-evaluation primitive appears anywhere in the web application or job runner.
"""
from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "nexaflow"
BANNED_CALLS = {"eval", "exec", "compile", "__import__", "Template", "from_string", "render_template_string",
                "Environment", "system", "popen", "loads", "load", "load_module", "exec_module"}
BANNED_ATTRS = {("os", "system"), ("os", "popen"), ("pickle", "loads"), ("pickle", "load"), ("yaml", "load"),
                ("marshal", "loads"), ("subprocess", "run"), ("subprocess", "Popen"), ("subprocess", "call"),
                ("subprocess", "check_output")}
BANNED_IMPORTS = {"subprocess", "pickle", "yaml", "marshal", "importlib", "code", "codeop", "jinja2.sandbox"}
ALLOWED_ATTR_CALLS = {("json", "loads"), ("re", "compile")}


def _files():
    return sorted(SRC.rglob("*.py"))


def test_sources_found():
    assert len(_files()) > 10


def test_no_dynamic_evaluation():
    problems = []
    for path in _files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] + ([node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
                for name in names:
                    if name and name.split(".")[0] in BANNED_IMPORTS or name in BANNED_IMPORTS:
                        problems.append(f"{path.name}:{node.lineno} imports {name}")
            if isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Name) and fn.id in BANNED_CALLS:
                    problems.append(f"{path.name}:{node.lineno} calls {fn.id}()")
                if isinstance(fn, ast.Attribute):
                    owner = fn.value.id if isinstance(fn.value, ast.Name) else None
                    if (owner, fn.attr) in ALLOWED_ATTR_CALLS:
                        continue
                    if (owner, fn.attr) in BANNED_ATTRS or fn.attr in {"from_string", "render_template_string",
                                                                        "system", "popen", "exec_module"}:
                        problems.append(f"{path.name}:{node.lineno} calls {owner}.{fn.attr}()")
    assert not problems, "\n".join(problems)


def test_no_template_strings_rendered_from_requests():
    text = "\n".join(p.read_text(encoding="utf-8") for p in _files())
    for needle in ("render_template_string", "from_string(", "jinja2.Template", "Environment(", "eval(", "exec("):
        assert needle not in text, needle
