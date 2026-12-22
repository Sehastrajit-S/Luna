"""Factual questions are searched, read and answered from what was found, never guessed."""
import asyncio
import unittest
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401


class FactualLookupDetectionTests(unittest.TestCase):
    def test_questions_about_the_world_are_lookups(self) -> None:
        from server.services.command_parser.research import is_factual_lookup

        for message in (
            "Who won the 2015 Maine pumpkin weigh-off?",
            "In which year did the Ferris wheel at Navy Pier first open?",
            "How many seasons did the Phoenix Suns play in the Colorado Veterans Memorial Coliseum?",
            "What was the name of the dog in the film \"Arrival\"?",
            "who founded Signal messenger?",
            "what year did Slack launch?",
            "How many people live in the US today?",
            "Can you tell me the name of the first president of Botswana?",
            "On what day, month, and year was the 2nd ASEM Environment Ministers' Meeting held?",
        ):
            with self.subTest(message=message):
                self.assertTrue(is_factual_lookup(message))

    def test_personal_and_handled_elsewhere_questions_are_not(self) -> None:
        from server.services.command_parser.research import is_factual_lookup

        for message in (
            "what did Maya say in Slack?",
            "Did Arjun message on Telegram?",
            "what's on my calendar tomorrow?",
            "what is the weather in Phoenix today?",
            "can you tell us a joke about cats?",
            "what time is it in Tokyo?",
            "who is the meeting with at 3?",
            "what is 2+2?",
            "is the PDF about Kafka?",
            "how are you doing today?",
            "who are you",
            "/research history of Rome",
        ):
            with self.subTest(message=message):
                self.assertFalse(is_factual_lookup(message))


class PageExcerptTests(unittest.TestCase):
    PAGE = (
        "<html><head><script>var x = 1;</script></head><body><nav>Home | About</nav>"
        "<p>The festival began as a small fair.</p>"
        "<p>The 2015 Maine pumpkin weigh-off was won by Edward Smith with a pumpkin of 1,436 pounds.[3]</p>"
        "<p>Parking is available on the north side of the grounds.</p>"
        "<footer>Copyright</footer></body></html>"
    )

    def test_the_passage_that_answers_the_question_is_kept(self) -> None:
        from server.services.skill_runtime.sources import _page_text, best_excerpt, question_terms

        text = _page_text(self.PAGE)
        self.assertNotIn("var x", text)
        self.assertNotIn("[3]", text)
        excerpt, score = best_excerpt(text, question_terms("Who won the 2015 Maine pumpkin weigh-off?"))
        self.assertIn("Edward Smith", excerpt)
        self.assertGreater(score, 0.5)
        self.assertEqual(best_excerpt(text, question_terms("When was Kafka born?")), ("", 0.0))

    def test_excerpts_keep_their_result_numbers(self) -> None:
        from server.services.skill_runtime.sources import Result, add_page_excerpts, format_results

        results = [Result("q", "Fair news", "s1", "https://a.example/news"),
                   Result("q", "Weigh-off winners", "s2", "https://b.example/winners")]
        text = format_results(results, ["q"])
        out = add_page_excerpts(text, results, ["q"], {"https://b.example/winners": ("Won by Edward Smith.", 0.8)})
        self.assertIn("[2] Weigh-off winners (b.example):\nWon by Edward Smith.", out)
        self.assertLess(out.index("From the pages themselves"), out.index("References:"))
        self.assertTrue(out.rstrip().endswith("[2] Weigh-off winners - https://b.example/winners"))

    def test_skipped_pages_and_failures_are_not_fatal(self) -> None:
        from server.services.skill_runtime import sources

        results = [sources.Result("q", "Video", "s", "https://www.youtube.com/watch?v=1"),
                   sources.Result("q", "Paper", "s", "https://a.example/x.pdf")]
        self.assertEqual(asyncio.run(sources.read_pages(results, "who won the 2015 weigh-off")), {})


async def _no_dead(results, *a, **k):
    return results, 0


class ThinSearchTests(unittest.TestCase):
    def test_a_thin_first_search_adds_a_search_on_the_question(self) -> None:
        from server.services.skill_runtime import runner, sources

        question = "Who won the 2015 Maine pumpkin weigh-off?"
        first = [sources.Result("pumpkin weigh-off", "Pumpkins", "about pumpkins", "https://a.example/p")]
        second = [sources.Result(question.rstrip("?"), "2015 Maine pumpkin weigh-off winners", "the winners",
                                 "https://b.example/w")]
        searched = []

        async def run_searches(queries, per_query=6, **_):
            searched.append(list(queries))
            return first if len(searched) == 1 else second

        async def read_pages(results, q, limit=3):
            return {"https://b.example/w": ("Won by Edward Smith.", 0.9)} if results[0].url.startswith("https://b") else {}

        async def no_dead(results, *a, **k):
            return results, 0

        with mock.patch("server.services.research.search_query.resolve_search_queries",
                        new=mock.AsyncMock(return_value=["pumpkin weigh-off"])), \
             mock.patch.object(sources, "run_searches", side_effect=run_searches), \
             mock.patch.object(sources, "read_pages", side_effect=read_pages), \
             mock.patch.object(sources, "drop_dead", side_effect=no_dead), \
             mock.patch.object(runner, "_answer", new=mock.AsyncMock(return_value="**Edward Smith**")):
            run = asyncio.run(runner.run_web_search(question))
        self.assertEqual(searched[1], [question.rstrip("?")])
        self.assertIn("Won by Edward Smith.", run.results_text)
        self.assertEqual(run.answer, "**Edward Smith**")

    def test_when_the_query_was_the_question_its_keywords_are_searched_then_further_results_read(self) -> None:
        from server.services.skill_runtime import runner, sources

        question = "Who won the 2015 Maine pumpkin weigh-off?"
        found = [sources.Result("q", f"r{i}", "s", f"https://a.example/{i}") for i in range(6)]
        reads = []

        async def read_pages(results, q, limit=3):
            reads.append([r.url for r in results])
            return {}

        with mock.patch("server.services.research.search_query.resolve_search_queries",
                        new=mock.AsyncMock(return_value=[question])), \
             mock.patch.object(sources, "run_searches", new=mock.AsyncMock(return_value=found)) as search, \
             mock.patch.object(sources, "read_pages", side_effect=read_pages), \
             mock.patch.object(sources, "drop_dead", new=mock.AsyncMock(return_value=(found, 0))), \
             mock.patch.object(runner, "_answer", new=mock.AsyncMock(return_value="I couldn't confirm that")):
            asyncio.run(runner.run_web_search(question))
        # The retry is a different query (not the question again); it found nothing new, so further results are read.
        self.assertEqual(search.await_count, 2)
        self.assertEqual(search.await_args_list[1].args[0], ["won 2015 Maine pumpkin weigh-off"])
        self.assertEqual(reads[1], [f"https://a.example/{i}" for i in range(3, 6)])

    def test_off_topic_results_are_dropped_and_trigger_a_new_search(self) -> None:
        from server.services.skill_runtime import runner, sources

        question = "What was the population of Spring Rock Township, Clinton County, Iowa, at the 2000 Census?"
        junk = [sources.Result(question, "Connections - The New York Times", "a word game", "https://nyt.example/c"),
                sources.Result(question, "Arena AI: LLM Leaderboard", "rankings", "https://arena.example/")]
        good = [sources.Result(sources.keyword_query(question), "Spring Rock Township, Clinton County, Iowa", "population was 1,142 at the "
                               "2000 census", "https://wiki.example/spring-rock")]
        answered_with = []

        async def first_then_good(queries, per_query=6, **_):
            first_then_good.n += 1
            return junk if first_then_good.n == 1 else good
        first_then_good.n = 0

        async def answer(request, queries, results_text, *a):
            answered_with.append(results_text)
            return "**1,142**"

        with mock.patch("server.services.research.search_query.resolve_search_queries",
                        new=mock.AsyncMock(return_value=[question])), \
             mock.patch.object(sources, "run_searches", side_effect=first_then_good), \
             mock.patch.object(sources, "read_pages", new=mock.AsyncMock(return_value={})), \
             mock.patch.object(sources, "drop_dead", side_effect=_no_dead), \
             mock.patch.object(runner, "_answer", side_effect=answer):
            run = asyncio.run(runner.run_web_search(question))
        self.assertEqual(first_then_good.n, 2)
        self.assertIn("wiki.example/spring-rock", answered_with[0])
        self.assertNotIn("nyt.example", answered_with[0])
        self.assertEqual(run.answer, "**1,142**")

    def test_keyword_query_and_on_topic(self) -> None:
        from server.services.skill_runtime import sources

        self.assertEqual(sources.keyword_query("Who won the 2015 Maine State Pumpkin Weigh-Off, at the Cumberland Fair?"),
                         "won 2015 Maine State Pumpkin Weigh-Off Cumberland Fair")
        q = "Who won the 2015 Maine State Pumpkin and Squash Weigh-Off?"
        results = [sources.Result("q", "Giant pumpkin takes top prize", "Maine weigh-off 2015", "https://a/1"),
                   sources.Result("q", "Connections - The New York Times", "daily puzzle", "https://a/2")]
        self.assertEqual([r.url for r in sources.on_topic(results, q)], ["https://a/1"])

    def test_requests_for_links_are_not_read_or_retried(self) -> None:
        from server.services.skill_runtime import runner, sources

        found = [sources.Result("ramen", "Ramen", "s", "https://a.example/r")]
        with mock.patch("server.services.research.search_query.resolve_search_queries",
                        new=mock.AsyncMock(return_value=["ramen phoenix"])), \
             mock.patch.object(sources, "run_searches", new=mock.AsyncMock(return_value=found)) as search, \
             mock.patch.object(sources, "read_pages", new=mock.AsyncMock()) as read, \
             mock.patch.object(sources, "drop_dead", new=mock.AsyncMock(return_value=(found, 0))), \
             mock.patch.object(runner, "_answer", new=mock.AsyncMock(return_value="ok")):
            asyncio.run(runner.run_web_search("find me good ramen in Phoenix"))
        self.assertEqual(search.await_count, 1)
        read.assert_not_awaited()


class OfferInsteadOfSearchTests(unittest.TestCase):
    def test_offers_to_look_it_up_count_as_unkept_promises(self) -> None:
        from server.services.chat_pipeline.stage_tools import _PROMISE_RE

        for reply in ("I'm not sure. Would you like me to look that up?",
                      "I don't have real-time access to that. Want me to search the web?",
                      "I don't have information about that event.",
                      "I can look it up for you if you'd like."):
            with self.subTest(reply=reply):
                self.assertTrue(_PROMISE_RE.search(reply))
        self.assertFalse(_PROMISE_RE.search("The pumpkin weighed 1,436 pounds."))

    def test_factual_answers_get_the_no_guessing_rules(self) -> None:
        from server.services.tool_runner import verifier

        prompts = []

        async def stream_chat(messages, system):
            prompts.append(messages[0]["content"])
            yield "**Edward Smith**"

        with mock.patch("server.services.llm.ollama.stream_chat", new=stream_chat):
            asyncio.run(verifier.verify_tool_result("web_search", {"query": "q"}, "[1] r\nURL: https://a.example",
                                                    "Who won the 2015 Maine pumpkin weigh-off?"))
            asyncio.run(verifier.verify_tool_result("web_search", {"query": "q"}, "[1] r\nURL: https://a.example",
                                                    "find me good ramen in Phoenix"))
        self.assertIn("couldn't confirm", prompts[0])
        self.assertNotIn("couldn't confirm", prompts[1])


if __name__ == "__main__":
    unittest.main()


class LoggingLoopTests(unittest.TestCase):
    def test_a_failing_handler_does_not_feed_its_error_back_into_the_log(self) -> None:
        """A handler that can't write (cp1252 console vs a Tamil reply) reports through sys.stderr; with stderr
        routed into logging that report used to fail again, line after line, blocking the server for minutes."""
        import io
        import logging

        from server.core.logging import _StreamToLogger

        class Broken(logging.Handler):
            def emit(self, record):
                try:
                    raise UnicodeEncodeError("charmap", "x", 0, 1, "can't encode")
                except UnicodeEncodeError:
                    self.handleError(record)

        log = logging.getLogger("luna.test.loop")
        log.propagate = False
        log.setLevel(logging.INFO)
        broken = Broken()
        log.addHandler(broken)
        calls = []
        real_emit = broken.emit
        broken.emit = lambda r: (calls.append(r), real_emit(r))
        shim = _StreamToLogger(log, logging.INFO)
        raised = logging.raiseExceptions
        try:
            logging.raiseExceptions = True
            with mock.patch("sys.stderr", shim), mock.patch("sys.__stderr__", io.StringIO()) as real:
                shim.write("Antalya \u2013 2,426,356 \u0bb5\u0ba3\u0b95\u0bcd\u0b95\u0bae\u0bcd\n")
        finally:
            logging.raiseExceptions = raised
            log.removeHandler(broken)
        self.assertEqual(len(calls), 1)              # the report went to the real stream, not back into logging
        self.assertIn("Logging error", real.getvalue())
