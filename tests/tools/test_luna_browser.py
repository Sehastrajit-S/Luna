"""Luna's own browser (Playwright MCP): page compaction, URL checks, tool routing,
risk levels, and actionable errors. The MCP session is faked; no browser starts."""
from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from server.services.browser import luna_browser as LB

SNAPSHOT = """### Page
- Page URL: https://example.test/orders
- Page Title: Your orders
### Snapshot
```yaml
- generic [ref=e1]:
  - banner [ref=e2]:
    - link "Home" [ref=e3] [cursor=pointer]:
      - /url: /
  - main [ref=e4]:
    - rowgroup [ref=e5]:
      - row [ref=e6]:
        - cell [ref=e7]:
          - heading "Order #4417 from Demo Pizza" [level=2] [ref=e8]
          - text: "|"
          - text: Out for delivery, arriving 7:40 PM
          - button "Track order" [ref=e9] [cursor=pointer]
```
"""


class FakeSession:
    def __init__(self, replies=None, error=None):
        self.calls: list[tuple[str, dict, bool]] = []
        self.replies = replies or {}
        self.error = error

    async def call(self, tool, args, *, headed=False, timeout=90, touch=True):
        self.calls.append((tool, args, headed))
        if self.error and tool == self.error[0]:
            raise LB.BrowserError("failed", self.error[1])
        return self.replies.get(tool, SNAPSHOT if tool == "browser_snapshot" else "ok")


def run(coro):
    return asyncio.run(coro)


class CompactSnapshotTests(unittest.TestCase):
    def test_keeps_text_links_and_refs_and_drops_layout(self):
        page = LB.compact_snapshot(SNAPSHOT)
        lines = page.splitlines()
        self.assertEqual(lines[0], "Page: Your orders | https://example.test/orders")
        self.assertIn('- heading "Order #4417 from Demo Pizza" [level=2] [ref=e8]', lines)
        self.assertIn("- text: Out for delivery, arriving 7:40 PM", lines)
        self.assertIn('- button "Track order" [ref=e9]', lines)
        self.assertIn("  /url: /", lines)
        for noise in ("generic", "rowgroup", "row [", "cell [", "banner", "main [", "cursor=pointer", '"|"'):
            self.assertFalse(any(noise in line for line in lines), noise)

    def test_long_pages_are_cut_with_a_note(self):
        body = "\n".join(f'- link "Item {i}" [ref=e{i}]' for i in range(2000))
        page = LB.compact_snapshot(f"- Page URL: https://x.test\n- Page Title: Big\n```yaml\n{body}\n```")
        self.assertLessEqual(len(page), LB.MAX_PAGE_CHARS + 120)
        self.assertIn("more lines not shown", page.splitlines()[-1])

    def test_find_keeps_matching_lines_with_context(self):
        page = LB.compact_snapshot(SNAPSHOT)
        found = LB.find_in_page(page, "delivery")
        self.assertIn("Out for delivery", found)
        self.assertTrue(found.startswith("Page: Your orders"))
        self.assertNotIn('"Home"', found)                      # more than two lines away
        self.assertIn("Nothing on this page mentions “refund”", LB.find_in_page(page, "refund"))


class UrlTests(unittest.TestCase):
    def test_bare_domains_get_https(self):
        self.assertEqual(LB.normalise_url("doordash.com/orders"), "https://doordash.com/orders")
        self.assertEqual(LB.normalise_url("http://a.test"), "http://a.test")

    def test_rejects_non_web_schemes_and_words(self):
        for bad in ("file:///C:/secret.txt", "javascript:alert(1)", "my orders", ""):
            with self.assertRaises(LB.BrowserError) as ctx:
                LB.normalise_url(bad)
            self.assertEqual(ctx.exception.kind, "bad_request")


class RunToolTests(unittest.TestCase):
    def test_open_navigates_then_reads_the_page(self):
        fake = FakeSession()
        with mock.patch.object(LB, "_SESSION", fake):
            page = run(LB.run_tool("luna_browser_open", {"url": "example.test/orders"}))
        self.assertEqual([c[0] for c in fake.calls], ["browser_navigate", "browser_snapshot"])
        self.assertEqual(fake.calls[0][1], {"url": "https://example.test/orders"})
        self.assertFalse(fake.calls[0][2])                       # out of sight
        self.assertIn("arriving 7:40 PM", page)

    def test_open_with_find_filters(self):
        fake = FakeSession()
        with mock.patch.object(LB, "_SESSION", fake):
            page = run(LB.run_tool("luna_browser_open", {"url": "example.test", "find": "track"}))
        self.assertIn("Track order", page)
        self.assertNotIn("Home", page)

    def test_click_passes_the_ref_and_rereads(self):
        fake = FakeSession()
        with mock.patch.object(LB, "_SESSION", fake):
            run(LB.run_tool("luna_browser_click", {"ref": "e9", "element": "Track order"}))
        self.assertEqual(fake.calls[0], ("browser_click", {"element": "Track order", "target": "e9"}, False))
        self.assertEqual(fake.calls[1][0], "browser_snapshot")

    def test_type_sends_text_and_submit(self):
        fake = FakeSession()
        with mock.patch.object(LB, "_SESSION", fake):
            run(LB.run_tool("luna_browser_type", {"ref": "e4", "element": "search", "text": "pizza", "submit": True}))
        self.assertEqual(fake.calls[0][1], {"element": "search", "target": "e4", "text": "pizza", "submit": True})

    def test_click_needs_a_real_ref(self):
        fake = FakeSession()
        with mock.patch.object(LB, "_SESSION", fake):
            for ref in ("", "Track order", "e9; drop"):
                with self.assertRaises(LB.BrowserError):
                    run(LB.run_tool("luna_browser_click", {"ref": ref, "element": "x"}))
        self.assertEqual(fake.calls, [])

    def test_frame_refs_are_accepted(self):
        fake = FakeSession()
        with mock.patch.object(LB, "_SESSION", fake):
            run(LB.run_tool("luna_browser_click", {"ref": "f50e7", "element": "Orders"}))
        self.assertEqual(fake.calls[0][1]["target"], "f50e7")

    def test_login_opens_a_visible_window(self):
        fake = FakeSession()
        with mock.patch.object(LB, "_SESSION", fake):
            text = run(LB.run_tool("luna_browser_login", {"site": "doordash.com"}))
        self.assertEqual(fake.calls, [("browser_navigate", {"url": "https://doordash.com"}, True)])
        self.assertIn("log in there", text)


class ViewTests(unittest.TestCase):
    def test_view_shows_the_last_page_and_actions_without_typed_text(self):
        fake = FakeSession()
        LB._HISTORY.clear()
        with mock.patch.object(LB, "_SESSION", fake):
            run(LB.run_tool("luna_browser_open", {"url": "example.test/orders"}))
            run(LB.run_tool("luna_browser_type", {"ref": "e4", "element": "password", "text": "hunter2"}))
            with self.assertRaises(LB.BrowserError):
                run(LB.run_tool("luna_browser_click", {"ref": "nope", "element": "x"}))
        state = LB.view_state()
        self.assertIn("arriving 7:40 PM", state["last"]["page"])
        self.assertIn("```yaml", state["last"]["raw"])
        self.assertEqual([h["tool"] for h in state["history"]],
                         ["luna_browser_click", "luna_browser_type", "luna_browser_open"])
        self.assertTrue(state["history"][0]["result"].startswith("failed:"))
        self.assertNotIn("hunter2", str(state))

    def test_screenshot_never_starts_the_browser(self):
        idle = LB._Session()
        with mock.patch.object(LB, "_SESSION", idle), mock.patch.object(idle, "ensure") as ensure:
            self.assertIsNone(run(LB.screenshot()))
        ensure.assert_not_called()

    def test_viewer_routes_exist(self):
        from server.routers.agent import router
        paths = {r.path for r in router.routes}
        for p in ("/api/agent/luna-browser/view", "/api/agent/luna-browser/state", "/api/agent/luna-browser/screenshot.png"):
            self.assertIn(p, paths)


class ErrorTests(unittest.TestCase):
    def test_error_text_is_cleaned(self):
        self.assertEqual(LB._error_text("### Error\nError: Ref e99 not found"), "Ref e99 not found")

    def test_no_node_is_actionable(self):
        with mock.patch.object(LB.settings, "luna_browser_node", ""), \
             mock.patch.object(LB.shutil, "which", return_value=None), \
             mock.patch.object(LB.os.path, "isfile", return_value=False):
            with self.assertRaises(LB.BrowserError) as ctx:
                LB.find_node()
        self.assertEqual(ctx.exception.kind, "no_node")
        self.assertIn("Node.js", ctx.exception.message)

    def test_reason_unwraps_exception_groups(self):
        group = BaseExceptionGroup("tasks", [BaseExceptionGroup("inner", [RuntimeError("Connection closed")])])
        self.assertEqual(LB._reason(group), "Connection closed")

    def test_headless_unless_asked(self):
        self.assertIn("--headless", LB.server_args(headed=False))
        args = LB.server_args(headed=True)
        self.assertNotIn("--headless", args)
        self.assertIn(str(LB.PROFILE), args)


class ExecutorTests(unittest.TestCase):
    def test_failure_is_reported_and_audited(self):
        from server.services.tool_runner.executor import execute_tool_call
        fake = FakeSession(error=("browser_navigate", "net::ERR_NAME_NOT_RESOLVED"))
        with mock.patch.object(LB, "_SESSION", fake), \
             mock.patch("server.services.access.audit_log.record_audit") as audit:
            result = run(execute_tool_call({"tool": "luna_browser_open", "args": {"url": "nope.test"}}, None, 1))
        self.assertEqual(result, "failed: net::ERR_NAME_NOT_RESOLVED")
        self.assertEqual(audit.call_args.kwargs["status"], "error:failed")

    def test_typed_text_is_not_written_to_the_audit_log(self):
        from server.services.tool_runner.executor import execute_tool_call
        fake = FakeSession()
        with mock.patch.object(LB, "_SESSION", fake), \
             mock.patch("server.services.access.audit_log.record_audit") as audit:
            run(execute_tool_call({"tool": "luna_browser_type",
                                   "args": {"ref": "e4", "element": "password", "text": "hunter2"}}, None, 1))
        logged = audit.call_args.kwargs
        self.assertNotIn("hunter2", str(logged))
        self.assertEqual(logged["risk"], "risky")


class GroundingTests(unittest.TestCase):
    def test_a_domain_with_news_in_it_is_not_a_news_request(self):
        from server.services.agent_loop.grounding import required_calls
        names = [n for n, _ in required_calls("open news.ycombinator.com and tell me the top story")]
        self.assertNotIn("daily_news", names)
        self.assertIn("daily_news", [n for n, _ in required_calls("what's the top news today?")])

    def test_naming_lunas_browser_forces_no_other_lookup(self):
        from server.services.agent_loop.grounding import required_calls
        self.assertEqual(required_calls("use your own browser to check the latest news on cnn.com"), [])


class RegistryTests(unittest.TestCase):
    def test_click_and_type_need_approval(self):
        from server.services.tool_runner.tool_registry import RiskLevel, TOOL_REGISTRY
        self.assertEqual(TOOL_REGISTRY["luna_browser_click"].risk, RiskLevel.RISKY)
        self.assertEqual(TOOL_REGISTRY["luna_browser_type"].risk, RiskLevel.RISKY)
        self.assertEqual(TOOL_REGISTRY["luna_browser_open"].risk, RiskLevel.SAFE)

    def test_delivery_questions_load_the_tools(self):
        from server.services.agent_loop.tool_selection import select_tools
        for ask in ("where's my doordash order", "track my uber eats delivery", "log in to instacart"):
            self.assertIn("luna_browser_open", select_tools(ask), ask)
        self.assertNotIn("luna_browser_open", select_tools("play some jazz"))

    def test_naming_lunas_browser_hides_other_web_tools(self):
        from server.services.agent_loop.tool_selection import select_tools
        tools = select_tools("Use your own browser to open news.ycombinator.com and read the top story")
        self.assertIn("luna_browser_open", tools)
        for other in ("daily_news", "web_search", "web_fetch", "open_website", "browse_url"):
            self.assertNotIn(other, tools)
        self.assertIn("web_search", select_tools("open news.ycombinator.com and read the top story"))


if __name__ == "__main__":
    unittest.main()
