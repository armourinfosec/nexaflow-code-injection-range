#!/usr/bin/env python3
"""Read each test suite's passed / failed / skipped counts and print the `./nexaflow test` summary.

Standard library only. The launcher runs every suite with its output captured to a log and appends one line
per suite to a results file (tab-separated: name, runner, exit code, log path). Then:

    python3 tools/test_counts.py summary RESULTS.tsv    # per-suite table, TOTAL line, verdict; exit 0 or 1
    python3 tools/test_counts.py parse RUNNER LOG       # one suite's counts (for debugging)

Runners: pytest, unittest, php (services/worker-php/tests/run.php), junit (JUnit Platform console launcher),
node (node --test), isolation (tools/verify_isolation.py).

The verdict is "ALL TEST SUITES PASSED" (exit 0) only when every suite exited 0, its counts could be read, it
ran at least one test, and nothing failed or was skipped anywhere. A suite that crashed, was not run, or whose
counts cannot be read counts as one failure (when its own output reports none). Tests that did not run count
as skipped (pytest skipped / xfailed / deselected, unittest skipped / expected failures, JUnit skipped /
aborted, node skipped / todo); errors, unexpected passes and cancellations count as failed.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\r")


@dataclass
class Counts:
    passed: int = 0
    failed: int = 0
    skipped: int = 0

    @property
    def total(self) -> int:
        return self.passed + self.failed + self.skipped


def _clean(text: str) -> str:
    return ANSI.sub("", text)


# ----------------------------------------------------------------------------- per-runner parsers
_PYTEST_LINE = re.compile(r"^[ =]*((?:\d+ \w+(?:, )?)+|no tests ran) in [\d.]+s\b.*$", re.M)
_PYTEST_ITEM = re.compile(r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed|deselected|warnings?|rerun)\b")


def parse_pytest(text: str) -> Counts | None:
    lines = _PYTEST_LINE.findall(text)
    if not lines:
        return None
    c = Counts()
    for number, kind in _PYTEST_ITEM.findall(lines[-1]):
        n = int(number)
        if kind == "passed":
            c.passed += n
        elif kind in ("failed", "error", "errors", "xpassed"):
            c.failed += n
        elif kind in ("skipped", "xfailed", "deselected"):
            c.skipped += n
    return c


def parse_unittest(text: str) -> Counts | None:
    ran = re.findall(r"^Ran (\d+) tests? in ", text, re.M)
    verdict = re.findall(r"^(OK|FAILED|NO TESTS RAN)(?: \(([^)]*)\))?\s*$", text, re.M)
    if not ran or not verdict:
        return None
    details = dict((k.strip(), int(v)) for k, v in re.findall(r"([a-z ]+)=(\d+)", verdict[-1][1] or ""))
    failed = details.get("failures", 0) + details.get("errors", 0) + details.get("unexpected successes", 0)
    skipped = details.get("skipped", 0) + details.get("expected failures", 0)
    passed = int(ran[-1]) - failed - skipped
    if verdict[-1][0] == "FAILED" and failed == 0:
        failed = 1
    return Counts(max(passed, 0), failed, skipped)


def parse_php(text: str) -> Counts | None:
    m = re.findall(r"worker-php: (\d+) passed, (\d+) failed, (\d+) total", text)
    if not m:
        return None
    passed, failed, total = (int(x) for x in m[-1])
    return Counts(passed, failed, max(total - passed - failed, 0))


def parse_junit(text: str) -> Counts | None:
    n = {label: int(number) for number, label in
         re.findall(r"^\[\s*(\d+) ((?:tests|containers) (?:found|skipped|started|aborted|successful|failed))\s*\]",
                    text, re.M)}
    if "tests successful" not in n or "tests failed" not in n:
        return None
    return Counts(passed=n["tests successful"],
                  failed=n["tests failed"] + n.get("containers failed", 0) + n.get("containers aborted", 0),
                  skipped=n.get("tests skipped", 0) + n.get("tests aborted", 0) + n.get("containers skipped", 0))


def parse_node(text: str) -> Counts | None:
    def last(key: str) -> int | None:
        m = re.findall(rf"^# {key} (\d+)\s*$", text, re.M)
        return int(m[-1]) if m else None

    passed, failed = last("pass"), last("fail")
    if passed is None or failed is None:
        return None
    return Counts(passed, failed + (last("cancelled") or 0), (last("skipped") or 0) + (last("todo") or 0))


def parse_isolation(text: str) -> Counts | None:
    m = re.findall(r"^(\d+)/(\d+) isolation checks passed", text, re.M)
    if not m:
        return None
    ok, total = (int(x) for x in m[-1])
    return Counts(ok, total - ok, 0)


PARSERS = {"pytest": parse_pytest, "unittest": parse_unittest, "php": parse_php, "junit": parse_junit,
           "node": parse_node, "isolation": parse_isolation}


def parse(runner: str, text: str) -> Counts | None:
    parser = PARSERS.get(runner)
    return parser(_clean(text)) if parser else None


# ----------------------------------------------------------------------------- summary
@dataclass
class SuiteResult:
    name: str
    counts: Counts | None
    exit_code: str
    status: str          # "passed", "FAILED", "SKIPPED"
    note: str = ""

    @property
    def failures(self) -> int:
        """Failures this suite adds to the total: its own, or 1 when it crashed / could not be read."""
        own = self.counts.failed if self.counts else 0
        return own if own or self.status != "FAILED" else 1


def judge(name: str, runner: str, exit_code: str, log_text: str | None) -> SuiteResult:
    if exit_code == "not-run":
        return SuiteResult(name, None, exit_code, "FAILED", "not run")
    counts = parse(runner, log_text) if log_text is not None else None
    if counts is None:
        return SuiteResult(name, None, exit_code, "FAILED", "counts unreadable" + (
            f", exit {exit_code}" if exit_code != "0" else ""))
    if counts.failed:
        return SuiteResult(name, counts, exit_code, "FAILED")
    if exit_code != "0":
        return SuiteResult(name, counts, exit_code, "FAILED", f"exited {exit_code}")
    if counts.total == 0:
        return SuiteResult(name, counts, exit_code, "FAILED", "no tests ran")
    if counts.skipped:
        return SuiteResult(name, counts, exit_code, "SKIPPED", f"{counts.skipped} skipped")
    return SuiteResult(name, counts, exit_code, "passed")


def read_results(path: Path) -> list[SuiteResult]:
    results = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        name, runner, exit_code, log = (line.split("\t") + ["", "", ""])[:4]
        log_path = Path(log) if log else None
        text = log_path.read_text(encoding="utf-8", errors="replace") if log_path and log_path.is_file() else None
        results.append(judge(name, runner, exit_code.strip(), text))
    return results


def render(results: list[SuiteResult]) -> tuple[str, bool]:
    width = max([len(r.name) for r in results] + [len("Suite")])
    rows = [f"  {'Suite':<{width}}  {'Passed':>6}  {'Failed':>6}  {'Skipped':>7}  Result"]
    for r in results:
        p = str(r.counts.passed) if r.counts else "-"
        f = str(r.failures)
        s = str(r.counts.skipped) if r.counts else "-"
        rows.append(f"  {r.name:<{width}}  {p:>6}  {f:>6}  {s:>7}  {r.status}{' (' + r.note + ')' if r.note else ''}")
    passed = sum(r.counts.passed for r in results if r.counts)
    failed = sum(r.failures for r in results)
    skipped = sum(r.counts.skipped for r in results if r.counts)
    ok = bool(results) and failed == 0 and skipped == 0 and all(r.status == "passed" for r in results)
    rows.append("")
    rows.append(f"TOTAL: {passed} passed, {failed} failed, {skipped} skipped")
    rows.append("ALL TEST SUITES PASSED" if ok else
                "SOME TESTS FAILED OR WERE SKIPPED" if results else "NO TEST SUITES RAN")
    return "\n".join(rows), ok


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "summary":
        text, ok = render(read_results(Path(argv[1])))
        print(text)
        return 0 if ok else 1
    if len(argv) == 3 and argv[0] == "parse":
        counts = parse(argv[1], Path(argv[2]).read_text(encoding="utf-8", errors="replace"))
        print("unreadable" if counts is None else f"{counts.passed} passed, {counts.failed} failed, {counts.skipped} skipped")
        return 0 if counts is not None else 1
    print(__doc__.split("\n\n")[1].strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
