"""Luna's dashboard on the server's screen: what asks for it, and that what it says is true."""
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from server.services.diagnostics import engine_status as es


class EngineStatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for target, value in ((es, ("SCREEN_FILE", self.tmp / "server_screen.json")),
                              (es, ("_wanted", None)),
                              (es, ("_seen", {"at": 0.0, "showing": ""}))):
            p = mock.patch.object(target, value[0], value[1])
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch("server.services.access.audit_log.AUDIT_PATH", self.tmp / "audit.log")
        p.start()
        self.addCleanup(p.stop)

    def patch(self, *args, **kwargs):
        p = mock.patch.object(*args, **kwargs) if not isinstance(args[0], str) else mock.patch(*args, **kwargs)
        value = p.start()
        self.addCleanup(p.stop)
        return value


class ParseTests(EngineStatusTest):
    def test_asks_for_lunas_dashboard(self):
        for text in ["pull up luna dashboard in server", "Pull up the Luna dashboard on the server.",
                     "Hey Luna, show me your dashboard", "can you switch the server screen to Luna's dashboard?",
                     "open your own dashboard on the server", "show the AI engine", "switch to the engine dashboard",
                     "bring up the dashboard on the server", "Okay, go back to Luna's dashboard please",
                     "put the brain dashboard on the big screen", "can you pull up Lunas dash board in server"]:
            self.assertEqual(es.parse(text), es.ENGINE, text)

    def test_asks_for_the_infra_hub(self):
        for text in ["show me infra hub in server", "Show me the infra hub on the server.", "switch back to the infra hub",
                     "go back to infrastructure hub", "can you pull up the infrared hub on the server?",
                     "open the infrastructure dashboard", "Luna, switch to infrahub", "switch the server to the infra hub",
                     "show me in for a hub in server"]:
            self.assertEqual(es.parse(text), es.INFRA, text)

    def test_everything_else_is_left_alone(self):
        for text in ["what is an infra hub?", "build me a dashboard on the server", "show me how to make a dashboard",
                     "open the garage", "show me the news", "how is the server doing?",
                     "show me the search engine results for cars", "show me engine oil prices", "open the budget",
                     "put on some music", "I like the Luna dashboard", "open Luna's dashboard on my phone", "",
                     "show me the engine of a car", "show me the infra hub and then play my favourite song"]:
            self.assertIsNone(es.parse(text), text)


class ScreenTests(EngineStatusTest):
    def test_a_switch_counts_only_when_the_screen_says_so(self):
        async def go():
            es.screen("infra")

            async def app():                                 # the app: asks, switches, says so on its next question
                await asyncio.sleep(0.2)
                es.screen(es.screen("infra")["screen"])
            task = asyncio.create_task(app())
            result = await es.show("engine")
            await task
            return result
        ok, said = asyncio.run(go())
        self.assertTrue(ok)
        self.assertEqual(said, "The Luna dashboard is on the server's screen.")
        self.assertEqual(es.screen()["screen"], "engine")
        self.assertEqual(json.loads(es.SCREEN_FILE.read_text())["rev"], 1)

    def test_it_admits_when_nothing_happened(self):
        self.patch(es, "SWITCH_WAIT", 0.2)
        ok, said = asyncio.run(es.show("engine"))
        self.assertFalse(ok)
        self.assertIn("isn't running", said)
        es.screen("infra")
        ok, said = asyncio.run(es.show("engine"))
        self.assertFalse(ok)
        self.assertIn("hasn't switched", said)
        es.screen("engine")
        self.assertEqual(asyncio.run(es.show("engine")), (True, "The Luna dashboard is already on the server's screen."))

    def test_what_is_wanted_survives_a_restart(self):
        es.want("engine")
        self.patch(es, "_wanted", None)
        self.assertEqual(es.screen(), {"screen": "engine", "rev": 1})


class HealthTests(EngineStatusTest):
    def test_a_part_is_judged_by_its_last_hour(self):
        now = time.time()

        def row(ago, ms=500, state="ok"):
            return (now - ago, ms, state, {})
        self.assertEqual(es._summary([], 1000, now)["state"], "idle")
        self.assertEqual(es._summary([row(7200, state="error")], 1000, now)["state"], "idle")
        self.assertEqual(es._summary([row(60), row(90)], 1000, now)["state"], "ok")
        self.assertEqual(es._summary([row(60, 5000)], 1000, now)["state"], "warning")
        self.assertEqual(es._summary([row(10, state="error"), row(60)], 1000, now)["state"], "error")
        rows = [row(60), *[row(100 + i) for i in range(20)], row(900, state="error")]
        self.assertEqual(es._summary(rows, 1000, now)["state"], "warning")

    def test_the_log_is_the_real_one_without_the_polling(self):
        log = self.tmp / "luna.log"
        log.write_text("""cut in half
2026-12-16 20:14:01 | INFO    | luna.http                      | [98-60a] GET /api/hud/recipes/active 200 (4.1ms) [98-60a1]
2026-12-16 20:14:02 | WARNING | luna.http                      | [98-60b] GET /api/hud/recipes/active 500 (4.1ms) [98-60b1]
2026-12-16 20:14:03 | INFO    | server.services.voice.stt            | [98-60c] STT 6.3s audio in 9230ms: 'Hello'
2026-12-16 20:14:04 | ERROR   | chromadb.telemetry.product.posthog | [-] Failed to send telemetry event
2026-12-16 20:14:04 | INFO    | apscheduler.executors.default  | [-] Running job "tick (trigger: interval[0:01:00], next run at: 2026-12-16 20:15:04 MST)" (scheduled at 2026-12-16 20:14:04.25-07:00)
2026-12-16 20:14:04 | INFO    | apscheduler.executors.default  | [-] Job "tick (trigger: interval[0:01:00], next run at: 2026-12-16 20:15:04 MST)" executed successfully
2026-12-16 20:14:05 | ERROR   | server.services.spotify        | [-] Play failed
Traceback (most recent call last):
""", "utf-8")
        self.patch("server.core.logging.LOG_FILE", log)
        self.assertEqual([(x["time"], x["level"], x["from"], x["text"]) for x in es.log_lines()], [
            ("20:14:02", "warning", "http", "GET /api/hud/recipes/active 500 (4.1ms)"),
            ("20:14:03", "info", "stt", "STT 6.3s audio in 9230ms: 'Hello'"),
            ("20:14:05", "error", "spotify", "Play failed"), ("20:14:05", "error", "", "Traceback (most recent call last):")])

    def test_devices_are_read_now_and_then(self):
        asked = []
        group = {"title": "Camera", "items": [{"name": "Camera", "detail": "Off", "kind": "camera", "on": False}]}
        self.patch("server.services.perception.known_devices.read", lambda: (asked.append(1) or "", [group]))
        self.patch(es, "_devices", {"at": 0.0, "groups": []})
        self.assertEqual(es.devices(), [group])
        self.assertEqual(es.devices(), [group])
        self.assertEqual(len(asked), 1)

    def test_a_failed_background_job_is_a_problem(self):
        from apscheduler.schedulers.background import BackgroundScheduler
        self.patch(es, "_results", {})
        s = BackgroundScheduler()
        es.watch_jobs(s)

        def bad():
            raise RuntimeError("no network")
        s.add_job(bad, id="sync")
        s.start()
        until = time.time() + 5
        while "sync" not in es._results and time.time() < until:
            time.sleep(0.05)
        s.shutdown()
        self.assertEqual(es._results["sync"]["note"], "RuntimeError: no network")
        self.patch("server.services.diagnostics.self_health.problems", lambda: [])
        wrong = es.problems([], [], {"jobs": [{"name": "sync", "state": "error", "note": "no network",
                                              "last_at": 1, "failed": 1}]}, time.time())
        self.assertEqual(wrong[0]["title"], "Background job failed: sync")

    def test_every_tool_has_its_place_in_the_tree(self):
        from server.services.tool_runner.tool_registry import TOOL_REGISTRY

        groups = es._tree(TOOL_REGISTRY, {"spotify_play": {"calls": 2, "failed": 1, "last_at": 5.0, "last_ok": False}})
        self.assertNotIn("Other", [g["name"] for g in groups])
        tools = [t for g in groups for t in g["tools"]]
        self.assertEqual(len(tools), len(TOOL_REGISTRY))
        played = next(t for t in tools if t["name"] == "spotify play")
        self.assertEqual((played["calls"], played["last_ok"]), (2, False))
        self.assertEqual({g["agent"] for g in groups}, {"chat", "coding", "research"})

    def test_a_problem_says_what_happens_next(self):
        now = time.time()
        row = {"title": "Bug", "location": "a.py:f", "recent": f"[{now - 60}]", "last_seen": now - 60, "watch_since": 0,
               "state": "filed", "taiga_ref": 4, "category": "code"}

        def shown(**changes):
            with mock.patch("server.services.diagnostics.self_health.problems", lambda: [{**row, **changes}]):
                return [p["detail"] for p in es.problems([], [], {"jobs": []}, now)]
        self.assertEqual(shown(), ["a.py:f · ticket #4, with the self-fixer"])
        self.assertEqual(shown(category="unknown"), ["a.py:f · ticket #4, waits on you"])
        self.assertEqual(shown(taiga_ref=None, state="open"), ["a.py:f · a ticket opens if it repeats"])
        self.assertEqual(shown(watch_since=now - 30), [])           # a fix went live after it last happened
        self.assertEqual(len(shown(watch_since=now - 90)), 1)       # and it came back


if __name__ == "__main__":
    unittest.main()
