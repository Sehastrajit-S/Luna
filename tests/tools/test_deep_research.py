import asyncio
import unittest


def _run(coro):
    return asyncio.run(coro)


class FakeWeb:
    """Search results per query and page text per URL; records what was asked."""

    def __init__(self, results: dict[str, list[dict]], pages: dict[str, str]):
        self.results, self.pages = results, pages
        self.searched: list[str] = []
        self.fetched: list[str] = []

    async def search(self, query, limit):
        self.searched.append(query)
        return self.results.get(query, [])[:limit]

    async def fetch(self, url):
        self.fetched.append(url)
        return self.pages.get(url, "")


class ScriptedLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts: list[str] = []

    async def __call__(self, prompt, system, temperature):
        self.prompts.append(prompt)
        return self.replies.pop(0)


def _hit(url, title="T", snippet="snippet text"):
    return {"url": url, "title": title, "snippet": snippet}


LONG = "Solid-state batteries use a solid electrolyte. " * 20


class ParseQueriesTests(unittest.TestCase):
    def test_json_array(self):
        from server.services.research.deep_research import parse_queries
        self.assertEqual(parse_queries('["a b c", "d e f"]', 4), ["a b c", "d e f"])

    def test_json_inside_prose_and_think_block(self):
        from server.services.research.deep_research import parse_queries
        reply = '<think>["ignored"]</think>Sure! Here you go: ["solid state battery cost", "ssb lifespan"]'
        self.assertEqual(parse_queries(reply, 4), ["solid state battery cost", "ssb lifespan"])

    def test_bulleted_fallback_dedupes_and_limits(self):
        from server.services.research.deep_research import parse_queries
        reply = "1. alpha query\n- beta query\n* Alpha Query\n2) gamma query"
        self.assertEqual(parse_queries(reply, 2), ["alpha query", "beta query"])

    def test_empty_list_means_no_queries(self):
        from server.services.research.deep_research import parse_queries
        self.assertEqual(parse_queries("[]", 2), [])


class ModelShapeTests(unittest.TestCase):
    def test_queries_given_as_objects_are_unwrapped(self):
        from server.services.research.deep_research import parse_queries
        self.assertEqual(parse_queries('[{"query": "gpu power draw"}, {"q": "gpu temps"}]', 4),
                         ["gpu power draw", "gpu temps"])

    def test_numbered_sections_are_unnumbered_and_spacing_kept(self):
        from server.services.research.deep_research import deep_research

        async def llm(prompt, system, temperature):
            if "Sources:" in prompt:
                return "1. It works well [1].\n\n2. **Key findings**:\n- 16GB fits 14B models [1]\n\n3. **Caveats**:\n- Old data"
            return '["card llm"]'

        async def search(q, n):
            return [{"title": "Bench", "url": "https://example.com/a", "snippet": "x" * 300}]

        async def fetch(url):
            return "Benchmarks show 16GB fits 14B models. " * 20

        out = asyncio.run(deep_research("is it good", rounds=1, llm=llm, search=search, fetch=fetch))
        self.assertTrue(out.startswith("It works well [1]."))
        self.assertIn("\n\n**Key findings**:", out)
        self.assertIn("\n\n**Caveats**:", out)


class DeepResearchTests(unittest.TestCase):
    def test_plans_reads_fills_gaps_and_cites_real_sources(self):
        from server.services.research.deep_research import deep_research
        q = "are solid state batteries ready for cars"
        web = FakeWeb(
            results={
                q: [_hit("https://a.com/1", "A one")],
                "ssb cost 2026": [_hit("https://b.com/cost", "B cost"), _hit("https://a.com/1#frag", "dup")],
                "ssb carmakers": [_hit("https://c.com/cars", "C cars")],
                "ssb lifespan": [_hit("https://d.com/life", "D life")],
            },
            pages={"https://a.com/1": LONG, "https://b.com/cost": LONG, "https://c.com/cars": LONG,
                   "https://d.com/life": LONG},
        )
        llm = ScriptedLLM(
            '["ssb cost 2026", "ssb carmakers"]',                       # plan
            '["ssb lifespan"]',                                         # gap round
            "Not yet at scale [1]. Costs are high [2][9]. Toyota plans 2027 [3] and life is fine [4].\n\n"
            "References:\n[1] made-up - https://fake.example",          # model's own refs: dropped
        )
        out = _run(deep_research(q, llm=llm, search=web.search, fetch=web.fetch))

        self.assertEqual(web.searched, [q, "ssb cost 2026", "ssb carmakers", "ssb lifespan"])
        self.assertEqual(web.fetched.count("https://a.com/1"), 1)         # #frag duplicate not refetched
        self.assertIn("[2]", out)
        self.assertNotIn("[9]", out)                                      # citation to a missing source removed
        self.assertNotIn("fake.example", out)
        self.assertIn("[1] A one - https://a.com/1", out)
        self.assertIn("[4] D life - https://d.com/life", out)
        self.assertIn("4 searches", out)
        self.assertIn("ssb lifespan", llm.prompts[1] + str(web.searched))

    def test_stops_after_one_round_when_gap_check_says_done(self):
        from server.services.research.deep_research import deep_research
        web = FakeWeb({"q one": [_hit("https://a.com", "A")]}, {"https://a.com": LONG})
        llm = ScriptedLLM("[]", "[]", "Answer [1].")
        out = _run(deep_research("q one", llm=llm, search=web.search, fetch=web.fetch))
        self.assertEqual(web.searched, ["q one"])
        self.assertTrue(out.startswith("Answer [1]."))

    def test_blocked_page_and_pdf_fall_back_to_snippet(self):
        from server.services.research.deep_research import deep_research
        web = FakeWeb(
            {"q two": [_hit("https://blocked.com", "Blocked", "useful snippet one"),
                       _hit("https://x.com/report.pdf", "Report", "pdf snippet")]},
            {"https://blocked.com": "Please enable cookies"},
        )
        llm = ScriptedLLM("[]", "[]", "Snippets say so [1][2].")
        out = _run(deep_research("q two", llm=llm, search=web.search, fetch=web.fetch))
        self.assertNotIn("https://x.com/report.pdf", web.fetched)        # PDFs aren't fetched as text
        self.assertIn("useful snippet one", llm.prompts[-1])
        self.assertIn("(search snippet only)", out)
        self.assertIn("read 0 of 2 sources in full", out)

    def test_no_sources_says_so_without_calling_writer(self):
        from server.services.research.deep_research import deep_research
        web = FakeWeb({}, {})
        llm = ScriptedLLM('["other query"]')
        out = _run(deep_research("nothing here", llm=llm, search=web.search, fetch=web.fetch))
        self.assertIn("couldn't find usable sources", out)
        self.assertEqual(len(llm.prompts), 1)

    def test_planning_failure_still_researches_the_question(self):
        from server.services.research.deep_research import deep_research

        class Boom(ScriptedLLM):
            async def __call__(self, prompt, system, temperature):
                if not self.prompts:
                    self.prompts.append(prompt)
                    raise RuntimeError("model down")
                return await super().__call__(prompt, system, temperature)

        web = FakeWeb({"the question": [_hit("https://a.com", "A")]}, {"https://a.com": LONG})
        out = _run(deep_research("the question", llm=Boom("[]", "Fine [1]."), search=web.search, fetch=web.fetch))
        self.assertEqual(web.searched, ["the question"])
        self.assertIn("Fine [1].", out)

    def test_caps_sources(self):
        from server.services.research.deep_research import deep_research
        hits = [_hit(f"https://s{i}.com", f"S{i}") for i in range(5)]
        web = FakeWeb({"main query": hits, "second query": [_hit(f"https://t{i}.com") for i in range(5)]},
                      {h["url"]: LONG for h in hits} | {f"https://t{i}.com": LONG for i in range(5)})
        llm = ScriptedLLM('["second query"]', "Done [1][2][3].")
        out = _run(deep_research("main query", max_sources=3, llm=llm, search=web.search, fetch=web.fetch))
        self.assertLessEqual(len(web.fetched), 3)
        self.assertNotIn("[4]", out)

    def test_empty_question(self):
        from server.services.research.deep_research import deep_research
        self.assertTrue(_run(deep_research("  ")).startswith("error"))


class ResearchCommandTests(unittest.TestCase):
    def test_spoken_forms_count_as_the_explicit_command(self):
        from server.services.command_parser import extract_direct_research_query as q
        cases = {
            "deep research on solid state batteries": "solid state batteries",
            "Luna, do some deep research about pool pump efficiency": "pool pump efficiency",
            "can you do research on the EU AI Act": "the EU AI Act",
            "do some research into NAIP imagery": "NAIP imagery",
            "Deep-research RTX 3060 for local LLMs": "RTX 3060 for local LLMs",
            "/research github copilot pricing": "github copilot pricing",
        }
        for prompt, expected in cases.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(q(prompt), expected)

    def test_ordinary_mentions_of_research_do_not_trigger(self):
        from server.services.command_parser import extract_direct_research_query as q
        for prompt in ("what does research say about coffee", "I did some research on this already",
                       "research what is SEC and cite the references", "deep research", "do research"):
            with self.subTest(prompt=prompt):
                self.assertIsNone(q(prompt))

    def test_slash_research_runs_deep_research_and_returns_its_report_unchanged(self):
        from types import SimpleNamespace
        from unittest import mock
        from server.services.chat_pipeline import stage_dispatch

        calls = []

        async def fake_exec(tc, db, conv_id):
            calls.append(tc)
            return "Report [1].\n\nReferences:\n[1] A - https://a.com"

        ctx = SimpleNamespace(user_message="/research solar microcracks", db=None, conv=SimpleNamespace(id=7),
                              attachment_ids=[], history=[], dispatched=False)
        with mock.patch.object(stage_dispatch, "execute_tool_call", fake_exec), \
                mock.patch.object(stage_dispatch, "verify_tool_result",
                                  side_effect=AssertionError("must not re-summarise")):
            _run(stage_dispatch.dispatch_direct_commands(ctx))
        self.assertEqual(calls, [{"tool": "deep_research", "args": {"question": "solar microcracks"}, "speak": ""}])
        self.assertTrue(ctx.dispatched and ctx.tool_succeeded)
        self.assertEqual(ctx.full_response, "Report [1].\n\nReferences:\n[1] A - https://a.com")


if __name__ == "__main__":
    unittest.main()
