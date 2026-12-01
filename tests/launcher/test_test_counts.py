"""The `./nexaflow test` summary: per-suite passed / failed / skipped counts, a TOTAL line, and a verdict that
passes only when nothing failed, crashed, could not be read or was skipped (standard library only).

    python3 -m unittest discover -s tests/launcher -v
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP / "tools"))

import test_counts as tc  # noqa: E402  (tools/test_counts.py)

# Summaries as the real runners print them (passing ones copied from a real `./nexaflow test` run).
PYTEST_PASS = "....................................... [ 86%]\n......                                   [100%]\n45 passed in 12.16s\n"
PYTEST_E2E = "........................................................................ [ 90%]\n........ [100%]\n80 passed in 70.40s (0:01:10)\n"
PYTEST_MIXED = "=========================== short test summary info ============================\nFAILED test_x.py::test_a - assert 1 == 2\n===== 1 failed, 40 passed, 2 skipped, 1 xfailed, 3 deselected, 1 error, 2 warnings in 3.10s =====\n"
PYTEST_SKIPPED = "....s.\n44 passed, 1 skipped in 2.01s\n"
PYTEST_NONE = "\nno tests ran in 0.01s\n"
UNITTEST_PASS = "...........\n----------------------------------------------------------------------\nRan 11 tests in 0.598s\n\nOK\n"
UNITTEST_SKIP = "....s......\n----------------------------------------------------------------------\nRan 11 tests in 0.6s\n\nOK (skipped=1)\n"
UNITTEST_FAIL = "..F.E..s...\n----------------------------------------------------------------------\nRan 11 tests in 0.6s\n\nFAILED (failures=1, errors=1, skipped=1)\n"
UNITTEST_NONE = "\n----------------------------------------------------------------------\nRan 0 tests in 0.000s\n\nNO TESTS RAN\n"
PHP_PASS = "NexaFlow PHP worker tests (PHP 8.3.37, Twig 3.31.1)\n  ok    SSTI-02 ...\n\nworker-php: 44 passed, 0 failed, 44 total\n"
PHP_FAIL = "  FAIL  SSTI-02 secure ...\n\nworker-php: 43 passed, 1 failed, 44 total\n"
JUNIT_PASS = """Test run finished after 31167 ms
[        12 containers found      ]
[         0 containers skipped    ]
[        12 containers started    ]
[         0 containers aborted    ]
[        12 containers successful ]
[         0 containers failed     ]
[        38 tests found           ]
[         0 tests skipped         ]
[        38 tests started         ]
[         0 tests aborted         ]
[        38 tests successful      ]
[         0 tests failed          ]
"""
JUNIT_MIXED = JUNIT_PASS.replace("[         0 tests skipped         ]", "[         2 tests skipped         ]") \
    .replace("[         0 tests aborted         ]", "[         1 tests aborted         ]") \
    .replace("[        38 tests successful      ]", "[        33 tests successful      ]") \
    .replace("[         0 tests failed          ]", "[         2 tests failed          ]") \
    .replace("[         0 containers failed     ]", "[         1 containers failed     ]")
NODE_PASS = "1..3\n# tests 31\n# suites 3\n# pass 31\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n# duration_ms 19346.69\n"
NODE_MIXED = "# tests 31\n# pass 26\n# fail 1\n# cancelled 1\n# skipped 2\n# todo 1\n"
ISOLATION_PASS = "260/260 isolation checks passed across 19 containers\n"
ISOLATION_FAIL = "FAIL  render-mail: root filesystem is writable\n259/260 isolation checks passed across 19 containers\n"


def counts(c: tc.Counts | None) -> tuple[int, int, int] | None:
    return None if c is None else (c.passed, c.failed, c.skipped)


class ParserTest(unittest.TestCase):
    def test_pytest(self):
        self.assertEqual(counts(tc.parse("pytest", PYTEST_PASS)), (45, 0, 0))
        self.assertEqual(counts(tc.parse("pytest", PYTEST_E2E)), (80, 0, 0))
        # failed + error count as failed; skipped + xfailed + deselected as skipped; warnings ignored
        self.assertEqual(counts(tc.parse("pytest", PYTEST_MIXED)), (40, 2, 6))
        self.assertEqual(counts(tc.parse("pytest", PYTEST_SKIPPED)), (44, 0, 1))
        self.assertEqual(counts(tc.parse("pytest", PYTEST_NONE)), (0, 0, 0))
        self.assertEqual(counts(tc.parse("pytest", "\x1b[32m45 passed\x1b[0m in 1.0s\n")), (45, 0, 0))

    def test_unittest(self):
        self.assertEqual(counts(tc.parse("unittest", UNITTEST_PASS)), (11, 0, 0))
        self.assertEqual(counts(tc.parse("unittest", UNITTEST_SKIP)), (10, 0, 1))
        self.assertEqual(counts(tc.parse("unittest", UNITTEST_FAIL)), (8, 2, 1))
        self.assertEqual(counts(tc.parse("unittest", UNITTEST_NONE)), (0, 0, 0))

    def test_php(self):
        self.assertEqual(counts(tc.parse("php", PHP_PASS)), (44, 0, 0))
        self.assertEqual(counts(tc.parse("php", PHP_FAIL)), (43, 1, 0))
        self.assertEqual(counts(tc.parse("php", "worker-php: 40 passed, 1 failed, 44 total\n")), (40, 1, 3))

    def test_junit(self):
        self.assertEqual(counts(tc.parse("junit", JUNIT_PASS)), (38, 0, 0))
        self.assertEqual(counts(tc.parse("junit", JUNIT_MIXED)), (33, 3, 3))

    def test_node(self):
        self.assertEqual(counts(tc.parse("node", NODE_PASS)), (31, 0, 0))
        self.assertEqual(counts(tc.parse("node", NODE_MIXED)), (26, 2, 3))

    def test_isolation(self):
        self.assertEqual(counts(tc.parse("isolation", ISOLATION_PASS)), (260, 0, 0))
        self.assertEqual(counts(tc.parse("isolation", ISOLATION_FAIL)), (259, 1, 0))

    def test_unreadable_output(self):
        for runner in tc.PARSERS:
            with self.subTest(runner=runner):
                self.assertIsNone(tc.parse(runner, "Traceback (most recent call last):\n  boom\n"))
        self.assertIsNone(tc.parse("no-such-runner", PYTEST_PASS))


class VerdictTest(unittest.TestCase):
    def write(self, rows: list[tuple[str, str, str, str | None]]) -> Path:
        d = Path(tempfile.mkdtemp(prefix="nexaflow-counts-"))
        self.addCleanup(shutil.rmtree, d, True)
        lines = []
        for i, (name, runner, code, text) in enumerate(rows):
            log = ""
            if text is not None:
                log = str(d / f"{i}.log")
                Path(log).write_text(text)
            lines.append(f"{name}\t{runner}\t{code}\t{log}")
        results = d / "results.tsv"
        results.write_text("\n".join(lines) + "\n")
        return results

    def summary(self, rows) -> tuple[str, int]:
        r = subprocess.run([sys.executable, str(APP / "tools" / "test_counts.py"), "summary", str(self.write(rows))],
                           capture_output=True, text=True)
        return r.stdout, r.returncode

    ALL_PASS = [("Launcher", "unittest", "0", UNITTEST_PASS), ("Python", "pytest", "0", PYTEST_PASS),
                ("PHP", "php", "0", PHP_PASS), ("Java", "junit", "0", JUNIT_PASS), ("Node", "node", "0", NODE_PASS),
                ("Isolation", "isolation", "0", ISOLATION_PASS), ("E2E", "pytest", "0", PYTEST_E2E)]

    def test_all_pass(self):
        out, code = self.summary(self.ALL_PASS)
        self.assertEqual(code, 0, out)
        self.assertIn("TOTAL: 509 passed, 0 failed, 0 skipped", out)
        self.assertTrue(out.rstrip().endswith("ALL TEST SUITES PASSED"))
        for name in ("Launcher", "Python", "PHP", "Java", "Node", "Isolation", "E2E"):
            self.assertRegex(out, rf"\n  {name}\s+\d+\s+0\s+0\s+passed\n")

    def test_a_skip_is_not_a_pass(self):
        rows = self.ALL_PASS[:1] + [("Python", "pytest", "0", PYTEST_SKIPPED)]
        out, code = self.summary(rows)
        self.assertEqual(code, 1)
        self.assertIn("TOTAL: 55 passed, 0 failed, 1 skipped", out)
        self.assertIn("SKIPPED (1 skipped)", out)
        self.assertNotIn("ALL TEST SUITES PASSED", out)

    def test_a_failure_fails(self):
        out, code = self.summary(self.ALL_PASS[:2] + [("PHP", "php", "1", PHP_FAIL)])
        self.assertEqual(code, 1)
        self.assertIn("TOTAL: 99 passed, 1 failed, 0 skipped", out)
        self.assertNotIn("ALL TEST SUITES PASSED", out)

    def test_a_crash_counts_as_a_failure(self):
        # exit code 137 with a summary that reports no failures, and a crash with no summary at all
        crashed_after_summary = self.summary(self.ALL_PASS[:1] + [("Java", "junit", "137", JUNIT_PASS)])
        self.assertEqual(crashed_after_summary[1], 1)
        self.assertIn("TOTAL: 49 passed, 1 failed, 0 skipped", crashed_after_summary[0])
        self.assertIn("FAILED (exited 137)", crashed_after_summary[0])
        crashed = self.summary(self.ALL_PASS[:1] + [("Java", "junit", "1", "Exception in thread main\n")])
        self.assertEqual(crashed[1], 1)
        self.assertIn("TOTAL: 11 passed, 1 failed, 0 skipped", crashed[0])
        self.assertIn("counts unreadable, exit 1", crashed[0])

    def test_unreadable_counts_fail_even_with_exit_0(self):
        out, code = self.summary([("Python", "pytest", "0", "everything is fine\n")])
        self.assertEqual(code, 1)
        self.assertIn("TOTAL: 0 passed, 1 failed, 0 skipped", out)
        self.assertIn("counts unreadable", out)

    def test_missing_log_and_not_run_fail(self):
        out, code = self.summary([("E2E", "pytest", "0", None), ("NexaFlow application", "pytest", "not-run", None)])
        self.assertEqual(code, 1)
        self.assertIn("TOTAL: 0 passed, 2 failed, 0 skipped", out)
        self.assertIn("FAILED (not run)", out)

    def test_no_tests_ran_fails(self):
        out, code = self.summary([("Launcher", "unittest", "0", UNITTEST_NONE), ("Python", "pytest", "0", PYTEST_NONE)])
        self.assertEqual(code, 1)
        self.assertIn("no tests ran", out)
        self.assertIn("TOTAL: 0 passed, 2 failed, 0 skipped", out)

    def test_empty_results_do_not_pass(self):
        out, code = self.summary([])
        self.assertEqual(code, 1)
        self.assertNotIn("ALL TEST SUITES PASSED", out)


# ----------------------------------------------------------------------------- the launcher end to end
STUB_DOCKER = r"""#!/usr/bin/env bash
printf 'docker %s\n' "$*" >> "$STUB_LOG"
s="${STUB_SCENARIO:-pass}"
case "$*" in
  "version --format"*) echo 28.5.2 ;;
  "compose version"*) echo "Docker Compose version v2.40.3" ;;
  *worker-python*)
    if [ "$s" = skip ]; then printf '44 passed, 1 skipped in 2.01s\n'; else printf '45 passed in 12.16s\n'; fi ;;
  *worker-php*) printf 'worker-php: 44 passed, 0 failed, 44 total\n' ;;
  *worker-java*)
    if [ "$s" = crash ]; then echo "Killed"; exit 137; fi
    printf '%s\n' "[         0 tests skipped         ]" "[         0 tests aborted         ]" \
      "[        38 tests successful      ]" "[         0 tests failed          ]" ;;
  *worker-node*)
    if [ "$s" = fail ]; then printf '# pass 30\n# fail 1\n# cancelled 0\n# skipped 0\n# todo 0\n'; exit 1; fi
    printf '# pass 31\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n' ;;
  *validator:1.0*) printf '30 passed in 0.90s\n' ;;
  *academy:1.0*) printf '23 passed in 1.72s\n' ;;
  *"run --rm -T web-tests"*) printf '52 passed in 17.34s\n' ;;
  *"run --rm -T e2e"*) printf '80 passed in 70.40s (0:01:10)\n' ;;
esac
exit 0
"""
FAKE_ISOLATION = "print('260/260 isolation checks passed across 19 containers')\n"
FAKE_LAUNCHER_TEST = ("import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n")


class LauncherSummaryTest(unittest.TestCase):
    """`./nexaflow test` in a throwaway copy with stub Docker: what the summary prints and how it exits."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="nexaflow-summary-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        for name in ("nexaflow", "docker-compose.yml", ".env.example"):
            shutil.copy2(APP / name, self.dir / name)
        (self.dir / ".env").write_text("BIND_ADDRESS=127.0.0.1\n")
        (self.dir / "tools").mkdir()
        shutil.copy2(APP / "tools" / "test_counts.py", self.dir / "tools" / "test_counts.py")
        (self.dir / "tools" / "verify_isolation.py").write_text(FAKE_ISOLATION)
        (self.dir / "tests" / "launcher").mkdir(parents=True)
        (self.dir / "tests" / "launcher" / "test_ok.py").write_text(FAKE_LAUNCHER_TEST)
        self.bin = self.dir / "stub-bin"
        self.bin.mkdir()
        for name, text in (("docker", STUB_DOCKER), ("curl", "#!/usr/bin/env bash\nexit 0\n"),
                           ("ss", "#!/usr/bin/env bash\nexit 0\n")):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)

    def run_test(self, scenario: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k not in ("BIND_ADDRESS", "APP_PORT", "DASHBOARD_PORT")}
        env.update(PATH=f"{self.bin}:{os.environ['PATH']}", STUB_LOG=str(self.dir / "calls.log"), STUB_SCENARIO=scenario)
        return subprocess.run(["bash", str(self.dir / "nexaflow"), "test"], cwd=self.dir, env=env,
                              capture_output=True, text=True, timeout=180)

    def test_everything_passes(self):
        r = self.run_test("pass")
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-1000:])
        # 1 + 45 + 44 + 38 + 31 + 30 + 23 + 260 + 52 + 80
        self.assertIn("TOTAL: 604 passed, 0 failed, 0 skipped", r.stdout)
        self.assertIn("\nALL TEST SUITES PASSED\n", r.stdout, r.stdout[-600:])
        table = r.stdout[r.stdout.index("== Summary"):]
        self.assertEqual(len(re.findall(r"\s\d+\s+0\s+0\s+passed$", table, re.M)), 10, table)

    def test_a_skipped_test_fails_the_run(self):
        r = self.run_test("skip")
        self.assertEqual(r.returncode, 1)
        self.assertIn("TOTAL: 603 passed, 0 failed, 1 skipped", r.stdout)
        self.assertNotIn("ALL TEST SUITES PASSED", r.stdout)

    def test_a_failed_test_fails_the_run(self):
        r = self.run_test("fail")
        self.assertEqual(r.returncode, 1)
        self.assertIn("TOTAL: 603 passed, 1 failed, 0 skipped", r.stdout)
        self.assertNotIn("ALL TEST SUITES PASSED", r.stdout)

    def test_a_crashed_suite_fails_the_run(self):
        r = self.run_test("crash")
        self.assertEqual(r.returncode, 1)
        self.assertIn("TOTAL: 566 passed, 1 failed, 0 skipped", r.stdout)
        self.assertIn("counts unreadable, exit 137", r.stdout)
        self.assertNotIn("ALL TEST SUITES PASSED", r.stdout)


if __name__ == "__main__":
    unittest.main()
