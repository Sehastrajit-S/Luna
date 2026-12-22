import asyncio
import json
import logging
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock


_SRC_DIR = Path(tempfile.mkdtemp()) / "app" / "server" / "services"


def _raise_in_luna(src: str, name: str = "boom"):
    """Raise from code whose frames look like Luna's own (a real file under .../server/)."""
    _SRC_DIR.mkdir(parents=True, exist_ok=True)
    path = _SRC_DIR / "fake_mod.py"
    path.write_text(src, encoding="utf-8")
    import linecache
    linecache.checkcache(str(path))
    ns: dict = {}
    exec(compile(src, str(path), "exec"), ns)
    try:
        ns[name]()
    except Exception as exc:  # noqa: BLE001
        return exc
    raise AssertionError("did not raise")


class _Base(unittest.TestCase):
    def setUp(self):
        from server.services.diagnostics import self_health
        self.sh = self_health
        self.tmp = tempfile.TemporaryDirectory()
        self_health.reset_for_tests(Path(self.tmp.name) / "sh.db")
        self.patches = [mock.patch.object(self_health.settings, "self_health_enabled", True),
                        mock.patch.object(self_health.settings, "self_health_project", "luna-self-health")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.sh.reset_for_tests()
        self.tmp.cleanup()


class ClassifyTests(unittest.TestCase):
    def test_outside_causes_go_to_the_user(self):
        from server.services.diagnostics.self_health import classify
        cases = {
            ("HTTPStatusError", "Server error '502 Bad Gateway' for url 'http://127.0.0.1:11434/api/chat'"): "Ollama",
            ("RuntimeError", "Google sign-in has expired or was revoked"): "sign-in",
            ("GitHubError", "The GitHub account this token belongs to is suspended"): "suspended",
            ("SlackNotConfiguredError", "Slack is not configured. Set slack_bot_token."): "isn't set up",
            ("ConnectError", "[Errno 111] Connection refused"): "wasn't reachable",
            ("OperationalError", "database or disk is full"): "disk is full",
        }
        for (exc_type, msg), advice in cases.items():
            category, text = classify(exc_type, msg, True)
            self.assertEqual(category, "external", msg)
            self.assertIn(advice, text, msg)

    def test_programming_errors_are_code(self):
        from server.services.diagnostics.self_health import classify
        self.assertEqual(classify("KeyError", "'region'", True)[0], "code")
        self.assertEqual(classify("AttributeError", "'NoneType' object has no attribute 'get'", False)[0], "code")
        self.assertEqual(classify("CustomError", "something odd", True)[0], "code")       # raised inside Luna
        self.assertEqual(classify("", "Fact extraction returned nothing", False)[0], "unknown")


class RedactTests(_Base):
    def test_tokens_passwords_and_emails_are_removed(self):
        text = ("Authorization: Bearer abcdefghijklmnop password=hunter22 xoxb-123456-abcdef "
                "ghp_ABCDEFGHIJ1234567890 mail me@example.com api_key: \"sk-live-123456789\"")
        out = self.sh.redact(text)
        for secret in ("abcdefghijklmnop", "hunter22", "xoxb-123456", "ghp_ABCDEF", "me@example.com", "sk-live"):
            self.assertNotIn(secret, out)

    def test_configured_secret_values_are_removed(self):
        with mock.patch.object(self.sh.settings, "taiga_password", "Sup3rS3cretValue"):
            self.assertNotIn("Sup3rS3cretValue", self.sh.redact("login failed for luna with Sup3rS3cretValue"))

    def test_fingerprint_ignores_numbers_and_ids(self):
        a = self.sh.fingerprint("tool", "KeyError", "row 12 id 0xdeadbeef 'abc'", "server/x.py:f")
        b = self.sh.fingerprint("tool", "KeyError", "row 99 id 0x1234 'zzz'", "server/x.py:f")
        c = self.sh.fingerprint("tool", "KeyError", "row 99", "server/y.py:f")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)


class CaptureTests(_Base):
    SRC = "def boom():\n    data = {}\n    return data['region']\n"

    def test_repeats_are_counted_not_duplicated_and_become_due(self):
        for _ in range(2):
            self.sh.capture_exception(_raise_in_luna(self.SRC), kind="tool", source="analyze_data",
                                      context={"tool": "analyze_data"})
        rows = self.sh.problems()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row["count"], row["category"], row["exc_type"]), (2, "code", "KeyError"))
        self.assertEqual(row["location"], "server/services/fake_mod.py:boom")
        sample = json.loads(row["sample"])
        self.assertIn("fake_mod.py:3 in boom()", sample["context"]["location"])
        self.assertIn("data['region']", sample["traceback"])
        self.assertTrue(self.sh.due(row))

    def test_one_code_error_is_not_due_but_a_crash_is(self):
        self.sh.capture_exception(_raise_in_luna(self.SRC), kind="tool", source="t")
        self.assertFalse(self.sh.due(self.sh.problems()[0]))
        self.sh.capture_exception(_raise_in_luna(self.SRC), kind="http", source="uvicorn.error")
        http = [r for r in self.sh.problems() if r["kind"] == "http"][0]
        self.assertTrue(self.sh.due(http))

    def test_outside_problems_need_three(self):
        exc = _raise_in_luna("def boom():\n    raise ConnectionError('Connection refused 11434')\n")
        for i in range(3):
            self.sh.capture_exception(exc, kind="tool", source="web_search")
            self.assertEqual(self.sh.due(self.sh.problems()[0]), i == 2)

    def test_disabled_records_nothing(self):
        with mock.patch.object(self.sh.settings, "self_health_enabled", False):
            self.sh.capture_exception(_raise_in_luna(self.SRC), kind="tool", source="t")
        self.assertEqual(self.sh.problems(), [])

    def test_capture_never_raises(self):
        with mock.patch.object(self.sh, "_record", side_effect=RuntimeError("db gone")):
            self.assertIsNone(self.sh.capture_exception(ValueError("x"), kind="tool", source="t"))


class HandlerTests(_Base):
    def setUp(self):
        super().setUp()
        self.handler = self.sh.Handler()

    def _log(self, name, level, msg, exc_info=None):
        logger = logging.getLogger(name)
        record = logger.makeRecord(name, level, "/app/server/services/x.py", 10, msg, (), exc_info, func="work")
        self.handler.emit(record)

    def test_errors_from_luna_are_recorded_with_recent_log_lines(self):
        from server.core.logging import request_id_var
        token = request_id_var.set("req-1")
        try:
            self._log("server.services.x", logging.INFO, "fetching page 3")
            self._log("server.services.x", logging.ERROR, "Fact extraction failed for message 42")
        finally:
            request_id_var.reset(token)
        row = self.sh.problems()[0]
        self.assertEqual((row["kind"], row["category"]), ("log", "unknown"))
        sample = json.loads(row["sample"])
        self.assertEqual(sample["request_id"], "req-1")
        self.assertTrue(any("fetching page 3" in line for line in sample["log_tail"]))

    def test_logged_exceptions_keep_their_traceback(self):
        exc = _raise_in_luna(CaptureTests.SRC)
        self._log("apscheduler.executors.default", logging.ERROR, "Job raised", (type(exc), exc, exc.__traceback__))
        row = self.sh.problems()[0]
        self.assertEqual((row["kind"], row["exc_type"], row["category"]), ("job", "KeyError", "code"))

    def test_library_and_own_loggers_are_ignored(self):
        self._log("chromadb.telemetry.product.posthog", logging.ERROR, "Failed to send telemetry event")
        self._log("server.services.diagnostics.self_health", logging.ERROR, "reporting failed")
        self._log("luna.stderr", logging.ERROR, "some stderr line")
        self._log("server.services.x", logging.WARNING, "just a warning")
        self.assertEqual(self.sh.problems(), [])


class ExecutorHookTests(_Base):
    def test_a_tool_exception_is_captured_and_still_returned_as_error(self):
        from server.services.tool_runner.executor import _execute_tool_call

        def broken(*a, **k):
            raise KeyError("region")

        with mock.patch("server.services.research.data_analysis.analyze_data", side_effect=broken):
            out = asyncio.run(_execute_tool_call({"tool": "analyze_data", "args": {"file": "a.csv", "x": 1}}, None, 1))
        self.assertTrue(out.startswith("error:"))
        row = self.sh.problems()[0]
        self.assertEqual((row["kind"], row["source"], row["exc_type"]), ("tool", "analyze_data", "KeyError"))
        self.assertEqual(json.loads(row["sample"])["context"]["arg_names"], "file, x")


class FakeTaiga:
    def __init__(self):
        self.issues: dict[int, dict] = {}
        self.comments: list[tuple[int, str]] = []
        self.next = 1

    def is_configured(self):
        return True

    async def create_issue(self, subject, description, project, **kw):
        ref = self.next
        self.next += 1
        self.issues[ref] = {"subject": subject, "description": description, "status": kw["status"], **kw}
        return {"ok": True, "ref": ref, "url": f"https://t/{ref}"}

    async def open_items(self, project, max_results=20):
        return [{"kind": "issue", "ref": r, "status": i["status"]} for r, i in self.issues.items()
                if i["status"] not in ("Done", "Won't fix")]

    async def get_item(self, ref, project=""):
        return {"ref": ref, "status": self.issues[ref]["status"]}

    async def add_comment(self, ref, text, project=""):
        self.comments.append((ref, text))

    async def set_status(self, ref, status, project=""):
        self.issues[ref]["status"] = status

    async def update_issue(self, ref, project="", description=None, subject=None):
        self.issues[ref]["description"] = description


class ReportTests(_Base):
    SRC = CaptureTests.SRC

    def setUp(self):
        super().setUp()
        from server.services.work_integrations import taiga
        self.taiga = FakeTaiga()
        self.patches.append(mock.patch.multiple(taiga, **{n: getattr(self.taiga, n) for n in (
            "is_configured", "create_issue", "open_items", "get_item", "add_comment", "set_status", "update_issue")}))
        self.patches[-1].start()

    def _report(self):
        return asyncio.run(self.sh.report_once())

    def _code_bug(self, n=2):
        for _ in range(n):
            self.sh.capture_exception(_raise_in_luna(self.SRC), kind="tool", source="analyze_data",
                                      context={"tool": "analyze_data"})

    def test_a_code_bug_is_filed_ready_for_the_fixer_with_details(self):
        self._code_bug()
        self.assertEqual(self._report()["filed"], 1)
        issue = self.taiga.issues[1]
        self.assertEqual(issue["status"], "Ready for fix")
        self.assertIn("auto-fix", issue["tags"])
        self.assertIn("area:analyze_data", issue["tags"])
        self.assertEqual(issue["issue_type"], "Bug")
        self.assertTrue(issue["subject"].startswith("[analyze_data] KeyError"))
        for part in ("### Traceback", "data['region']", "**How often:** 2 time(s)", "Ready for fix", "Fingerprint"):
            self.assertIn(part, issue["description"])
        self.assertEqual(self._report()["filed"], 0)                     # filed once

    def test_outside_problem_is_filed_as_needs_you_with_advice(self):
        exc = _raise_in_luna("def boom():\n    raise ConnectionError('502 Bad Gateway from 127.0.0.1:11434')\n")
        for _ in range(3):
            self.sh.capture_exception(exc, kind="tool", source="web_research")
        self._report()
        issue = self.taiga.issues[1]
        self.assertEqual(issue["status"], "Needs you")
        self.assertNotIn("auto-fix", issue["tags"])
        self.assertIn("### What to do", issue["description"])
        self.assertIn("Ollama", issue["description"])

    def test_repeats_update_the_report_and_comment_at_most_every_few_hours(self):
        self._code_bug()
        self._report()
        self._code_bug(1)
        with mock.patch.object(self.sh, "COMMENT_EVERY_HOURS", 0):
            self.assertEqual(self._report()["updated"], 1)
        self.assertIn("Happened 1 more time(s) (total 3)", self.taiga.comments[-1][1])
        self.assertIn("**How often:** 3 time(s)", self.taiga.issues[1]["description"])
        self._code_bug(1)
        self._report()                                                  # within 6 h: no new comment
        self.assertEqual(len(self.taiga.comments), 1)

    def test_coming_back_after_a_deployed_fix_reopens_it(self):
        self._code_bug()
        self._report()
        self.taiga.issues[1]["status"] = "Watching"
        self._report()
        self._code_bug(1)
        self._report()
        self.assertEqual(self.taiga.issues[1]["status"], "Ready for fix")
        self.assertIn("after the fix was deployed", self.taiga.comments[-1][1])

    def test_coming_back_after_done_reopens_and_wont_fix_stays_closed(self):
        self._code_bug()
        self._report()
        self.taiga.issues[1]["status"] = "Done"
        self._code_bug(1)
        self._report()
        self.assertEqual(self.taiga.issues[1]["status"], "Ready for fix")
        self.taiga.issues[1]["status"] = "Won't fix"
        self._code_bug(1)
        self._report()
        self.assertEqual(self.taiga.issues[1]["status"], "Won't fix")

    def test_quiet_after_fix_closes_and_stopped_outside_problems_close(self):
        self._code_bug()
        self._report()
        self.taiga.issues[1]["status"] = "Watching"
        self._report()                                                  # starts the watch
        fp = self.sh.problems()[0]["fp"]
        self.sh._update(fp, watch_since=time.time() - 25 * 3600, last_seen=time.time() - 26 * 3600)
        self.assertEqual(self._report()["settled"], 1)
        self.assertEqual(self.taiga.issues[1]["status"], "Done")
        self.assertIn("No recurrence in 24 h", self.taiga.comments[-1][1])

        exc = _raise_in_luna("def boom():\n    raise ConnectionError('Connection refused')\n")
        for _ in range(3):
            self.sh.capture_exception(exc, kind="tool", source="web_search")
        self._report()
        ext = [p for p in self.sh.problems() if p["category"] == "external"][0]
        self.sh._update(ext["fp"], last_seen=time.time() - 25 * 3600)
        self._report()
        self.assertEqual(self.taiga.issues[ext["taiga_ref"]]["status"], "Done")

    def test_nothing_happens_without_taiga(self):
        self._code_bug()
        with mock.patch.object(self.taiga, "is_configured", return_value=False), \
                mock.patch("server.services.work_integrations.taiga.is_configured", return_value=False):
            self.assertEqual(self._report(), {"filed": 0, "updated": 0, "settled": 0})


if __name__ == "__main__":
    unittest.main()
