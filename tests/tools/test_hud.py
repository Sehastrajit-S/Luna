import asyncio
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock


def _run(coro):
    return asyncio.run(coro)


class GlanceTests(unittest.TestCase):
    def setUp(self):
        from server.services.hud import glance
        glance._cache = None

    def test_cards_come_from_the_briefing_sections(self):
        from server.services.work_integrations import work_briefing as wb
        from server.services.hud import glance
        now = datetime(2026, 12, 15, 9, 30)
        sections = [
            wb.Section("calendar", "ok", [wb.Item("Standup", "9:45 AM (in 15 min)", "https://c/1", 5, "meeting soon")]),
            wb.Section("tasks", "ok", [wb.Item("Pay rent", "overdue", rank=12, why="overdue"),
                                       wb.Item("Groceries", "due 6 PM", rank=30)]),
            wb.Section("gmail", "ok", [wb.Item("Dana", "3 unread · lunch?", rank=45), wb.Item("Bank", "statement", rank=45)]),
            wb.Section("taiga", "ok", [wb.Item("Luna #9 [analyze_data] KeyError", "self-health · Fix ready", "https://t/9",
                                               12, "Luna's fix is ready: approve to deploy")]),
            wb.Section("slack", "off", note="Slack isn't connected."),
            wb.Section("jira", "off"), wb.Section("github", "error", note="suspended"),
        ]
        with mock.patch.object(wb, "collect", mock.AsyncMock(return_value=(sections, now))), \
                mock.patch.object(glance, "_weather", mock.AsyncMock(return_value={"temp_f": 61, "condition": "Clear"})), \
                mock.patch.object(glance, "_music", mock.AsyncMock(return_value=None)):
            data = _run(glance.glance(None))
        self.assertEqual(data["greeting"], "Good morning")
        self.assertEqual(data["next_event"]["title"], "Standup")
        self.assertEqual([n["title"] for n in data["needs_you"]][:3],
                         ["Standup", "Pay rent", "Luna #9 [analyze_data] KeyError"])   # equal rank: section order
        self.assertEqual(data["needs_you"][2]["source"], "Taiga")
        self.assertEqual(data["tasks"]["count"], 2)
        self.assertEqual(data["mail"], {"count": 4, "senders": 2, "items": data["mail"]["items"]})
        self.assertEqual(data["sources"]["github"], {"status": "error", "note": "suspended"})
        self.assertEqual(data["weather"]["temp_f"], 61)
        json.dumps(data)                                          # the page gets it as JSON

    def test_cached_for_a_minute_unless_fresh(self):
        from server.services.work_integrations import work_briefing as wb
        from server.services.hud import glance
        collect = mock.AsyncMock(return_value=([], datetime(2026, 12, 15, 23, 0)))
        with mock.patch.object(wb, "collect", collect), \
                mock.patch.object(glance, "_weather", mock.AsyncMock(return_value=None)), \
                mock.patch.object(glance, "_music", mock.AsyncMock(return_value=None)):
            _run(glance.glance(None))
            _run(glance.glance(None))
            self.assertEqual(collect.await_count, 1)
            _run(glance.glance(None, fresh=True))
            self.assertEqual(collect.await_count, 2)


class _FakeStream:
    """httpx.AsyncClient stand-in that replays SSE lines from the chat pipeline."""

    def __init__(self, events, status=200):
        self.lines = [f"data: {json.dumps(e)}" for e in events]
        self.status_code = status

    def __call__(self, *a, **k):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def stream(self, *a, **k):
        return self

    async def aiter_lines(self):
        for line in self.lines:
            yield line
            await asyncio.sleep(0)


class MissionTests(unittest.TestCase):
    def setUp(self):
        from server.services.hud import missions
        self.m = missions
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(missions, "STORE", Path(self.tmp.name) / "missions.json"),
                        mock.patch.object(missions, "_missions", None),
                        mock.patch.object(missions, "_notify"),
                        mock.patch.object(missions, "_saved_reply", return_value="")]
        self.notify = None
        for p in self.patches:
            started = p.start()
            if p.attribute == "_notify":
                self.notify = started

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def _mission(self, events):
        async def go():
            with mock.patch("httpx.AsyncClient", _FakeStream(events)):
                started = self.m.start("find the cheapest flight to Denver")
                await self.m._tasks[started["id"]]
            return self.m.get(started["id"])
        return _run(go())

    def test_steps_confirmations_and_report_are_recorded(self):
        m = self._mission([
            {"type": "meta", "conversation_id": 42},
            {"type": "tool_call", "call_id": "a", "tool": "web_search", "args": {"query": "flights PHX DEN"}},
            {"type": "tool_result", "call_id": "a", "tool": "web_search", "ok": True, "summary": "5 results"},
            {"type": "confirmation_required", "confirm_id": "c1", "message": "Send email to Dana?"},
            {"type": "confirmation_resolved", "confirm_id": "c1", "approved": False},
            {"type": "message_part", "content": "Cheapest: "},
            {"type": "message_part", "content": "$89 on Frontier."},
            {"type": "done", "conversation_id": 42},
        ])
        self.assertEqual(m["status"], "done")
        self.assertEqual(m["conversation_id"], 42)
        self.assertEqual(m["result"], "Cheapest: $89 on Frontier.")
        tool, confirm = m["steps"]
        self.assertEqual((tool["label"], tool["state"], tool["summary"]), ("web search: flights PHX DEN", "ok", "5 results"))
        self.assertEqual((confirm["kind"], confirm["state"]), ("confirm", "declined"))
        self.assertIsNone(m["confirm"])
        texts = [c.args[0] for c in self.notify.call_args_list]
        self.assertTrue(any(t.startswith("Mission needs your OK") for t in texts))
        self.assertTrue(any(t.startswith("Mission done") for t in texts))
        saved = json.loads(self.m.STORE.read_text(encoding="utf-8"))
        self.assertEqual(saved[0]["status"], "done")

    def test_pipeline_error_fails_the_mission(self):
        m = self._mission([{"type": "error", "message": "The model request failed: 502"}])
        self.assertEqual(m["status"], "failed")
        self.assertIn("502", m["error"])

    def test_saved_reply_wins_over_streamed_tokens(self):
        with mock.patch.object(self.m, "_saved_reply", return_value="Full report."):
            m = self._mission([{"type": "meta", "conversation_id": 7}, {"type": "message_part", "content": "Ful"}])
        self.assertEqual(m["result"], "Full report.")

    def test_empty_goal_is_refused_and_restart_marks_running_as_failed(self):
        with self.assertRaises(ValueError):
            self.m.start("   ")
        self.m.STORE.write_text(json.dumps([{"id": "x", "goal": "g", "status": "running", "steps": []}]), encoding="utf-8")
        self.m._missions = None
        self.assertEqual(self.m.list_missions()[0]["status"], "failed")


class LabTests(unittest.TestCase):
    def test_tickets_are_sorted_by_what_waits_on_you_with_their_buttons(self):
        from server.services.work_integrations import taiga
        from server.services.hud import lab
        own = [{"ref": 1, "subject": "a", "status": "Watching"}, {"ref": 2, "subject": "b", "status": "Fix ready"},
               {"ref": 3, "subject": "[request] make it blue", "status": "Fixing"}, {"ref": 4, "subject": "d", "status": "Needs you"}]
        with mock.patch.object(taiga, "is_configured", return_value=True), \
                mock.patch.object(taiga, "default_project", return_value="luna-self-health"), \
                mock.patch.object(taiga, "open_items", mock.AsyncMock(return_value=own)), \
                mock.patch("server.services.work_integrations.jira.is_configured", return_value=False), \
                mock.patch.object(lab.settings, "github_token", ""):
            data = _run(lab.lab())
        self.assertEqual([t["ref"] for t in data["self_fix"]], [2, 4, 3, 1])
        self.assertEqual([a["label"] for a in data["self_fix"][0]["actions"]],
                         ["Approve & deploy", "Send to Claude Code", "Won't fix"])
        self.assertTrue(data["self_fix"][0]["waiting_on_you"])
        self.assertEqual(data["self_fix"][2]["actions"], [])
        # Your own Lab requests are marked, without the prefix; bugs Luna found are not.
        self.assertEqual((data["self_fix"][2]["subject"], data["self_fix"][2]["request"]), ("make it blue", True))
        self.assertFalse(data["self_fix"][0]["request"])

    def test_only_offered_moves_are_allowed(self):
        from server.services.work_integrations import taiga
        from server.services.hud import lab
        with mock.patch.object(taiga, "get_item", mock.AsyncMock(return_value={"status": "Fixing"})):
            with self.assertRaises(ValueError):
                _run(lab.move(3, "Approved"))
            with self.assertRaises(ValueError):
                _run(lab.move(3, "Done"))
        comment, set_status = mock.AsyncMock(), mock.AsyncMock(return_value={"ok": True})
        with mock.patch.object(taiga, "get_item", mock.AsyncMock(return_value={"status": "Fix ready"})), \
                mock.patch.object(taiga, "add_comment", comment), mock.patch.object(taiga, "set_status", set_status):
            _run(lab.move(2, "Approved"))
        set_status.assert_awaited_once_with(2, "Approved", lab.settings.self_health_project)
        self.assertIn("Approved from Luna's Lab", comment.await_args.args[1])

    def test_asking_claude_code_files_a_ready_for_fix_request(self):
        from server.services.work_integrations import taiga
        from server.services.hud import lab
        create = mock.AsyncMock(return_value={"ok": True, "ref": 5, "url": "u"})
        with mock.patch.object(taiga, "create_issue", create):
            _run(lab.ask_claude_code("Make the weather card show tomorrow's high too"))
            with self.assertRaises(ValueError):
                _run(lab.ask_claude_code("fix"))
        kw = create.await_args.kwargs
        self.assertEqual((kw["status"], kw["tags"]), ("Ready for fix", ["request", "auto-fix"]))
        self.assertTrue(create.await_args.args[0].startswith("[request] Make the weather card"))


class SystemsTests(unittest.TestCase):
    def test_server_snapshot_is_summarised(self):
        from server.services.hud import systems
        providers = {
            "hardware": {"data": {"cpu_percent": 11.3, "mem_percent": 28.1, "disk_percent": 50.9, "temp_c": 49.5,
                                  "load_avg": [0.14, 0.3, 0.5]}},
            "network": {"data": {"internet": {"state": "online"},
                                 "tailscale": {"state": "Running", "online_peers": 2, "total_peers": 3}}},
            "containers": {"data": {"counts": {"total": 2, "running": 1}, "containers": [
                {"name": "home", "state": "running", "level": "ok", "mem_bytes": 10e6},
                {"name": "luna", "state": "exited", "level": "error", "mem_bytes": 0}]}},
            "diagnostics": {"data": {"overall": "critical", "issues": [{"problem": "Drive 95% full", "severity": "critical",
                                                                       "resolution": "Prune backups"}]}},
            "security": {"data": {"overall": "warning", "headline": "3 warnings"}},
            "apps": {"data": {"online": 7, "total": 8}},
        }
        s = systems._server(providers)
        self.assertEqual(s["containers"]["items"][0]["name"], "luna")          # problems first
        self.assertEqual(s["tailscale"], {"state": "Running", "online": 2, "total": 3})
        self.assertEqual(s["diagnostics"]["issues"][0]["problem"], "Drive 95% full")

    def test_pc_states(self):
        import httpx
        from server.services.hud import systems

        def client_for(handler):
            return httpx.AsyncClient(transport=httpx.MockTransport(handler))

        async def check(handler):
            async with client_for(handler) as c:
                return await systems._pc(c)

        asleep = _run(check(lambda r: httpx.Response(200, json={"ollama": "asleep", "loaded": []})))
        self.assertEqual((asleep["state"], asleep["ollama"]), ("online", "asleep"))
        off = _run(check(lambda r: httpx.Response(502)))
        self.assertEqual((off["state"], off["ollama"]), ("offline", "unreachable"))

        def boom(r):
            raise httpx.ConnectError("refused")
        self.assertEqual(_run(check(boom))["state"], "unknown")


if __name__ == "__main__":
    unittest.main()


class RecipeTests(unittest.TestCase):
    ANSWER = """<think>planning</think>```json
{"title": "Butter Chicken", "servings": 4, "time": "45 min",
 "ingredients": ["500 g chicken thighs", "2 tbsp butter", "200 ml cream"],
 "steps": [{"text": "Marinate the chicken in yogurt and spices.", "minutes": 30},
           {"text": "Brown the chicken in butter.", "minutes": 0},
           {"text": "Simmer in the sauce for 15-20 minutes."}]}
```"""

    def setUp(self):
        from server.services.hud import recipes
        self.r = recipes
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(recipes, "STORE", Path(self.tmp.name) / "recipes.json"),
                        mock.patch.object(recipes, "_cache", None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def _make(self, answer=None):
        from server.services.hud import recipe_sources

        async def llm(prompt, system, temperature):
            return answer or self.ANSWER

        async def nothing(query):
            return []
        # No search results: the recipe is Luna's own, written by the model.
        finder = lambda dish, notes, url, llm: recipe_sources.find(dish, notes, url=url, llm=llm, searcher=nothing)  # noqa: E731
        return _run(self.r.create("butter chicken", llm=llm, finder=finder))

    def test_a_recipe_is_saved_and_cooked_with_waits_read_from_the_steps(self):
        rec = self._make()
        self.assertEqual((rec["title"], rec["status"], rec["step"]), ("Butter Chicken", "cooking", 0))
        self.assertEqual([s["minutes"] for s in rec["steps"]], [30, 0, 20])   # last one from "15-20 minutes"
        self.assertEqual(self.r.active()["id"], rec["id"])
        self.r.reset_for_tests()                                              # survives a restart
        with mock.patch.object(self.r, "_cache", None):
            self.assertEqual(self.r.list_recipes()[0]["ingredients"][0], {"text": "500 g chicken thighs", "done": False})

    def test_steps_move_and_the_last_next_finishes(self):
        rec = self._make()
        rid = rec["id"]
        self.assertEqual(self.r.move(rid, "next")["step"], 1)
        self.assertEqual(self.r.move(rid, "back")["step"], 0)
        self.assertEqual(self.r.move(rid, "goto", 3)["step"], 2)
        done = self.r.move(rid, "next")
        self.assertEqual((done["status"], done["cooked"]), ("done", 1))
        self.assertIsNone(self.r.active())
        self.assertEqual(self.r.cook(rid)["step"], 0)                         # cooking it again starts over

    def test_one_recipe_cooks_at_a_time_and_timers_use_the_steps_minutes(self):
        first = self._make()
        second = self._make()
        self.assertEqual(self.r.get(first["id"])["status"], "paused")
        t = self.r.timer(second["id"])["timer"]
        self.assertEqual((t["step"], t["minutes"]), (0, 30))
        self.r.move(second["id"], "next")
        with self.assertRaises(ValueError):                                   # step 2 has no wait of its own
            self.r.timer(second["id"])
        self.assertIsNone(self.r.timer(second["id"], cancel=True)["timer"])
        self.assertTrue(self.r.tick_ingredient(second["id"], 1)["ingredients"][1]["done"])
        with self.assertRaises(IndexError):
            self.r.tick_ingredient(second["id"], 9)

    def test_luna_knows_the_step_and_the_tools_move_it(self):
        self._make()
        block = self.r.prompt_block()
        self.assertIn("Butter Chicken", block)
        self.assertIn("step 1 of 3", block)
        self.assertIn("Marinate", block)
        self.assertIn("Written by Luna", block)                               # no source: it says so
        self.assertIn("Step 2: Brown", self.r.tool_control({"action": "next"}))
        self.assertIn("Timer set: 20 min", self.r.tool_control({"action": "goto", "step": 3}) + " " + self.r.tool_control({"action": "timer"}))
        self.assertIn("finished", self.r.tool_control({"action": "finish"}))
        self.assertEqual(self.r.prompt_block(), "")
        self.assertIn("No recipe", self.r.tool_control({"action": "next"}))

    def test_a_bad_answer_is_retried_then_refused(self):
        calls = []

        async def llm(prompt, system, temperature):
            calls.append(prompt)
            return "Sure! Here's a great recipe for you."

        async def nothing(query):
            return []
        from server.services.hud import recipe_sources
        with self.assertRaises(ValueError):
            _run(self.r.create("pancakes", llm=llm, finder=lambda d, n, url, llm: recipe_sources.find(d, n, url=url, llm=llm, searcher=nothing)))
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.r.list_recipes(), [])

    def test_cooking_requests_offer_the_recipe_tools(self):
        from server.services.agent_loop.tool_selection import select_tools
        for text in ("how do I make butter chicken", "give me a recipe for brownies", "next step", "set a timer"):
            self.assertIn("start_recipe", select_tools(text), text)



PAGE = """<html><head><script type="application/ld+json">
{"@context": "https://schema.org", "@graph": [
  {"@type": "WebPage", "name": "Butter chicken"},
  {"@type": ["Recipe"], "name": "Butter Chicken (Murgh Makhani)", "recipeYield": ["4", "4 servings"],
   "totalTime": "PT1H5M", "author": {"@type": "Person", "name": "Nagi"},
   "aggregateRating": {"ratingValue": "4.93", "ratingCount": "1204"},
   "image": ["https://img.example/bc.jpg"],
   "recipeIngredient": ["500 g chicken thighs", "1 cup yogurt", "2 tbsp butter &amp; ghee"],
   "recipeInstructions": [
     {"@type": "HowToSection", "name": "Marinade", "itemListElement": [
        {"@type": "HowToStep", "text": "Mix the yogurt and spices; marinate the chicken for 3 hours."}]},
     {"@type": "HowToSection", "name": "Sauce", "itemListElement": [
        {"@type": "HowToStep", "text": "Fry the chicken in butter."},
        {"@type": "HowToStep", "text": "Simmer in the <b>sauce</b> for 10 minutes."}]}]}
]}
</script></head><body>...</body></html>"""


class RecipeSourceTests(unittest.TestCase):
    def setUp(self):
        from server.services.hud import recipe_sources
        self.s = recipe_sources

    async def _no_llm(self, *a):
        raise AssertionError("the model shouldn't be needed")

    def test_the_pages_own_recipe_data_is_used_as_written(self):
        r = self.s.from_html(PAGE, "https://www.recipetineats.com/butter-chicken/")
        self.assertEqual(r["title"], "Butter Chicken (Murgh Makhani)")
        self.assertEqual((r["servings"], r["time"]), (4, "1 h 5 min"))
        self.assertEqual(r["ingredients"][2], "2 tbsp butter & ghee")
        self.assertEqual([s["text"] for s in r["steps"]][2], "Simmer in the sauce for 10 minutes.")
        self.assertEqual([s["minutes"] for s in r["steps"]], [180, 0, 10])
        self.assertEqual({k: r["source"][k] for k in ("how", "site", "author", "rating", "votes")},
                         {"how": "recipe-data", "site": "recipetineats.com", "author": "Nagi", "rating": 4.9, "votes": 1204})
        self.assertIsNone(self.s.from_html("<html><body>no recipe here</body></html>", "https://x.com"))

    def test_video_and_social_results_are_skipped_and_recipe_sites_come_first(self):
        ranked = self.s.rank([
            {"title": "Butter chicken - YouTube", "url": "https://www.youtube.com/watch?v=1", "snippet": ""},
            {"title": "My butter chicken", "url": "https://someblog.net/bc", "snippet": ""},
            {"title": "Butter Chicken Recipe", "url": "https://www.bbcgoodfood.com/recipes/butter-chicken", "snippet": ""},
            {"title": "Butter chicken pin", "url": "https://www.pinterest.com/pin/1", "snippet": ""},
        ], "butter chicken")
        self.assertEqual([self.s.site_of(r["url"]) for r in ranked], ["bbcgoodfood.com", "someblog.net"])

    def test_an_unreadable_page_is_passed_over_for_one_with_recipe_data(self):
        async def searcher(q):
            self.assertIn("butter chicken", q)
            return [{"title": "Butter Chicken Recipe", "url": "https://www.allrecipes.com/bc", "snippet": ""},
                    {"title": "Butter chicken", "url": "https://www.recipetineats.com/butter-chicken/", "snippet": ""},
                    {"title": "Butter chicken", "url": "https://blog.example/bc", "snippet": ""}]

        async def fetcher(url):
            if "allrecipes" in url:
                raise RuntimeError("403 Forbidden")
            return PAGE if "recipetineats" in url else "<html><body>" + "words " * 200 + "</body></html>"
        r = _run(self.s.find("butter chicken", llm=self._no_llm, searcher=searcher, fetcher=fetcher))
        self.assertEqual(r["source"]["site"], "recipetineats.com")
        self.assertEqual([a["site"] for a in r["alternatives"]], ["allrecipes.com", "blog.example"])

    def test_without_recipe_data_the_model_reads_only_the_page(self):
        seen = {}

        async def searcher(q):
            return [{"title": "Grandma's dal", "url": "https://blog.example/dal", "snippet": ""}]

        async def fetcher(url):
            return "<html><body><p>" + "Rinse 1 cup of lentils. Boil 20 minutes. " * 30 + "</p></body></html>"

        async def llm(prompt, system, temperature):
            seen["prompt"] = prompt
            return '{"title": "Dal", "servings": 2, "ingredients": ["1 cup lentils"], "steps": [{"text": "Boil 20 minutes."}]}'
        r = _run(self.s.find("dal", llm=llm, searcher=searcher, fetcher=fetcher))
        self.assertIn("Use ONLY what the page says", seen["prompt"])
        self.assertIn("Rinse 1 cup of lentils", seen["prompt"])
        self.assertEqual((r["source"]["how"], r["source"]["url"], r["steps"][0]["minutes"]), ("page-text", "https://blog.example/dal", 20))

    def test_nothing_found_means_lunas_own_recipe_labelled_as_such(self):
        from server.services.hud import recipes

        async def searcher(q):
            return []

        async def llm(prompt, system, temperature):
            return '{"title": "Toast", "ingredients": ["bread", "butter"], "steps": ["Toast the bread.", "Butter it."]}'
        r = _run(self.s.find("toast", llm=llm, searcher=searcher))
        self.assertEqual(r["source"]["how"], "luna")
        self.assertIn("Written by Luna", recipes.source_line(r))
        r2 = self.s.from_html(PAGE, "https://www.recipetineats.com/butter-chicken/")
        self.assertEqual(recipes.source_line(r2), "From recipetineats.com (Nagi, 4.9★ from 1,204 ratings): https://www.recipetineats.com/butter-chicken/")
