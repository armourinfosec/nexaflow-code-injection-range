"""Shows the vulnerable and secure implementations of a lab, in any of the four worker languages.

The manifest names a region (`services/worker-php/src/Labs/EmailPreview.php#vulnerable`). The lines between a
comment containing `@region <name>` and the next `@endregion` are shown, read as text (never imported or
executed), with a small regex highlighter. Lines that hand user input to an evaluator are marked as sinks.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

SINK_PATTERN = re.compile(
    r"(from_string\(|createTemplate\(|new\s+Template\(|\.process\(|\beval\s*\(|new\s+Function\s*\(|"
    r"runInNewContext\(|runInContext\(|parseExpression\(|\.getValue\(|StandardEvaluationContext|"
    r"Engine\([^)]*\)\.from_string|\$name\(|call_user_func|UNRESTRICTED_RESOLVER|setAPIBuiltinEnabled\(true\)|"
    r"Template\(source|\.render\(ctx|exec\()")

LANGUAGES = {
    ".py": "python", ".php": "php", ".java": "java", ".js": "javascript", ".mjs": "javascript",
    ".cjs": "javascript", ".twig": "twig", ".ftl": "freemarker", ".ftlh": "freemarker", ".html": "html",
}
KEYWORDS = {
    "python": "and as assert async await break class continue def del elif else except False finally for from "
              "global if import in is lambda None nonlocal not or pass raise return True try while with yield",
    "php": "abstract and array as break callable case catch class clone const continue declare default do echo "
           "else elseif empty extends final finally fn for foreach function global if implements include instanceof "
           "interface isset list match namespace new null or private protected public readonly require return "
           "static switch throw trait try use var while yield true false self",
    "java": "abstract assert boolean break byte case catch char class const continue default do double else enum "
            "extends final finally float for if implements import instanceof int interface long native new null "
            "package private protected public record return short static super switch synchronized this throw "
            "throws try var void volatile while true false",
    "javascript": "async await break case catch class const continue default delete do else export extends false "
                  "finally for function if import in instanceof let new null of return static super switch this "
                  "throw true try typeof undefined var void while yield",
}
_TOKEN = {
    "python": re.compile(r"(?P<c>#.*$)|(?P<s>[rbfu]{0,2}(\"\"\"|'''|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'))"
                         r"|(?P<n>\b\d[\d_]*(?:\.\d+)?\b)|(?P<w>[A-Za-z_]\w*)"),
    "php": re.compile(r"(?P<c>//.*$|#(?!\[).*$|/\*.*?\*/|^\s*\*.*$)|(?P<s>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')"
                      r"|(?P<n>\b\d+(?:\.\d+)?\b)|(?P<w>\$?[A-Za-z_]\w*)"),
    "java": re.compile(r"(?P<c>//.*$|/\*.*?\*/|^\s*\*.*$)|(?P<s>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')"
                       r"|(?P<n>\b\d+[lLfFdD]?\b)|(?P<w>[A-Za-z_]\w*)"),
    "javascript": re.compile(r"(?P<c>//.*$|/\*.*?\*/|^\s*\*.*$)|(?P<s>`(?:\\.|[^`\\])*`|\"(?:\\.|[^\"\\])*\"|"
                             r"'(?:\\.|[^'\\])*')|(?P<n>\b\d+(?:\.\d+)?\b)|(?P<w>[A-Za-z_$][\w$]*)"),
}


def language_of(path: str) -> str:
    return LANGUAGES.get(Path(path).suffix.lower(), "text")


def highlight_line(line: str, language: str) -> str:
    pattern = _TOKEN.get(language)
    if pattern is None:
        return html.escape(line)
    keywords = set(KEYWORDS.get(language, "").split())
    out: list[str] = []
    pos = 0
    for match in pattern.finditer(line):
        kind = match.lastgroup
        text = match.group(0)
        cls = None
        if kind == "c":
            cls = "c"
        elif kind == "s":
            cls = "s"
        elif kind == "n":
            cls = "n"
        elif kind == "w":
            if text in keywords:
                cls = "k"
            elif line[match.end():match.end() + 1] == "(":
                cls = "f"
        if cls is None:
            continue
        out.append(html.escape(line[pos:match.start()]))
        out.append(f'<span class="tok-{cls}">{html.escape(text)}</span>')
        pos = match.end()
    out.append(html.escape(line[pos:]))
    return "".join(out)


def extract_region(source: str, region: str) -> tuple[list[str], int] | None:
    """Return (lines, first line number) between `@region <region>` and the next `@endregion`."""
    lines = source.splitlines()
    start = None
    marker = re.compile(r"@region\s+" + re.escape(region) + r"\b")
    for index, line in enumerate(lines):
        if start is None:
            if marker.search(line):
                start = index + 1
        elif "@endregion" in line:
            return _dedent(lines[start:index]), start + 1
    return None


def _dedent(lines: list[str]) -> list[str]:
    indents = [len(line) - len(line.lstrip()) for line in lines if line.strip()]
    cut = min(indents) if indents else 0
    while lines and not lines[0].strip():
        lines = lines[1:]
    return [line[cut:] if len(line) >= cut else line.lstrip() for line in lines]


def render_region(sources_dir: Path, reference: str, mark_sinks: bool = True) -> dict:
    """Load `path#region` (relative to `sources_dir`) and return a render-ready dict."""
    path_text, _, region = str(reference).partition("#")
    entry = {"available": False, "reference": reference, "path": path_text, "region": region,
             "language": language_of(path_text)}
    path = (Path(sources_dir) / path_text).resolve()
    try:
        path.relative_to(Path(sources_dir).resolve())
    except ValueError:
        entry["reason"] = "The source reference points outside the worker sources."
        return entry
    if not path.is_file():
        entry["reason"] = f"{path_text} is not included in this build."
        return entry
    found = extract_region(path.read_text(encoding="utf-8", errors="replace"), region)
    if not found:
        entry["reason"] = f"Region @region {region} was not found in {path.name}."
        return entry
    lines, first = found
    # Leading blank lines removed by _dedent shift the numbering; recompute from the source.
    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    while first - 1 < len(raw_lines) and not raw_lines[first - 1].strip():
        first += 1
    rendered = []
    for offset, raw in enumerate(lines):
        stripped = raw.strip()
        is_comment = stripped.startswith(("#", "//", "*", "/*"))
        rendered.append({
            "number": first + offset,
            "html": highlight_line(raw, entry["language"]),
            "sink": mark_sinks and not is_comment and bool(SINK_PATTERN.search(raw)),
        })
    entry.update(available=True, lines=rendered, first_line=first, last_line=first + len(lines) - 1)
    return entry
