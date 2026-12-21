"""Follow-ups: the conversation always reaches the model, and people don't speak in commands."""
import unittest

from tests.tools import _bootstrap  # noqa: F401

from server.services.chat_pipeline.app_context import again, plain_request
from server.services.llm.context_window import LIVE_HEADING, fit_context
from server.services.llm.tool_calling import _live_part_last

MUSIC = 'Playing.\n<!--luna-widget:{"type":"music","at":1}-->'


class PhrasingTests(unittest.TestCase):
    def test_warm_up_words_are_dropped(self) -> None:
        for said, meant in {
            "By the way, what devices can you see?": "what devices can you see?",
            "Okay, so that's fine. Can you open chrome in my PC?": "Can you open chrome in my PC?",
            "Wait, do you have, okay, just pull up the live stream of news?": "pull up the live stream of news?",
        }.items():
            self.assertEqual(plain_request(said), meant)

    def test_answers_and_ordinary_sentences_stay(self) -> None:
        for said in ("no, don't do that", "yes please", "now playing", "ok", "listen to everything"):
            self.assertEqual(plain_request(said), said)

    def test_again_repeats_what_she_just_did(self) -> None:
        song = [{"role": "user", "content": "play Raga of Revenge"}, {"role": "assistant", "content": MUSIC}]
        news = [{"role": "user", "content": "by the way, show me the news"}, {"role": "assistant", "content": "x<!--luna-news:{}-->"}]
        task = [{"role": "user", "content": "add a task to call mom"}, {"role": "assistant", "content": "Added."}]
        self.assertEqual(again("Again.", song), "play it again")
        self.assertEqual(again("one more time please", song), "play it again")
        self.assertEqual(again("again", news), "show me the news")
        self.assertEqual(again("again", task), "again")            # never a second task
        self.assertEqual(again("say it against the wall", song), "say it against the wall")


class FollowUpTests(unittest.TestCase):
    def test_which_messages_need_what_came_before(self) -> None:
        from server.services.chat_pipeline.followups import needs_writing_out
        for said in ("what about tomorrow?", "actually make it 6", "what's the second story about?", "tomorrow?", "move it to Friday"):
            self.assertTrue(needs_writing_out(said), said)
        for said in ("show me the latest AI news", "hi", "how about you?", "explain how memory works", "why?"):
            self.assertFalse(needs_writing_out(said), said)

    def test_a_plain_reminder_needs_no_model(self) -> None:
        from datetime import datetime

        from server.services.chat_pipeline.followups import plain_reminder
        now = datetime(2026, 12, 16, 19, 0)              # a Wednesday
        for said, want in {"remind me to buy groceries tomorrow at 5 pm": ("Buy groceries", "2026-12-17 17:00"),
                           "Can you remind me to call mom at 9": ("Call mom", "2026-12-17 09:00"),
                           "remind me tomorrow at 8:30 am to take the bins out.": ("Take the bins out", "2026-12-17 08:30"),
                           "remind me to pay rent on Friday at 6": ("Pay rent", "2026-12-18 18:00"),
                           "remind me to stretch at 9 pm today": ("Stretch", "2026-12-16 21:00")}.items():
            self.assertEqual(plain_reminder(said, now), want, said)
        for said in ("remind me to buy milk", "remind me what I said at 5", "remind me to call at 5 and then eat at 6", "remind me to run every day at 6",
                     "remind me to go today at 9 am", "remind me of the plan at 5"):
            self.assertIsNone(plain_reminder(said, now), said)

    def test_a_new_time_or_day_needs_no_model(self) -> None:
        from server.services.chat_pipeline.followups import known
        talk = [{"role": "user", "content": "remind me to buy groceries tomorrow at 5 pm"}, {"role": "assistant", "content": "Set."}]
        self.assertEqual(known("actually make it 6", talk), "remind me to buy groceries tomorrow at 6 pm")
        self.assertEqual(known("change it to 7:30 am", talk), "remind me to buy groceries tomorrow at 7:30 am")
        self.assertIsNone(known("make it 6", [{"role": "user", "content": "write a poem in 4 lines"}]))
        self.assertEqual(known("what about tomorrow?", [{"role": "user", "content": "How's the weather?"}]), "What's the weather tomorrow?")
        self.assertIsNone(known("what about tomorrow?", talk))

    def test_the_news_shown_is_a_numbered_list_for_the_model(self) -> None:
        import json

        from server.services.conversation.response_formatter import as_history
        marker = json.dumps({"stories": [{"title": "One", "source": "A", "summary": "s1"}, {"title": "Two", "source": "B"}]})
        kept = as_history(f"**AI**\n\nMore headlines:\n- x\n<!--luna-news:{marker}-->")
        self.assertIn("2. Two (B)", kept)
        self.assertNotIn("<!--", kept)

    def test_this_chat_is_not_whatsapp(self) -> None:
        from server.services.channels.messages_brief import parse_brief_request
        self.assertFalse(parse_brief_request("summarize everything we did in this chat"))


class RoomForTheConversationTests(unittest.TestCase):
    def test_notes_are_trimmed_before_the_conversation(self) -> None:
        live = "\n".join(f"## Notes {i}\n" + "n" * size for i, size in enumerate((300, 9000, 14000)))
        system = "RULES " + "r" * 22000 + f"\n{LIVE_HEADING}\n" + live
        talk = []
        for i in range(12):
            talk += [{"role": "user", "content": f"question {i}"}, {"role": "assistant", "content": f"answer {i} " + "a" * 500}]
        fitted = fit_context(system, talk + [{"role": "user", "content": "why?"}], context_window=16384, max_output_tokens=6000,
                             summary="They are building a chatbot.")
        self.assertGreaterEqual(len(fitted.messages), 9)
        self.assertLessEqual(fitted.prompt_tokens, fitted.budget_tokens)
        self.assertIn("RULES " + "r" * 22000, fitted.system_prompt)
        self.assertIn("## Notes 0\n" + "n" * 300, fitted.system_prompt)      # short notes stay whole
        self.assertIn("They are building a chatbot.", fitted.system_prompt)

    def test_changing_notes_move_next_to_the_question(self) -> None:
        out = _live_part_last([{"role": "system", "content": f"RULES\n{LIVE_HEADING}\nit is 6 pm"}, {"role": "user", "content": "hi"},
                               {"role": "assistant", "content": "hey"}, {"role": "user", "content": "time?"},
                               {"role": "tool", "content": "t"}])
        self.assertEqual(out[0]["content"], "RULES")
        self.assertEqual(out[1]["content"], "hi")
        self.assertIn("it is 6 pm", out[3]["content"])
        self.assertTrue(out[3]["content"].endswith("time?"))


class OnePieceTests(unittest.TestCase):
    def test_a_reply_with_its_own_spoken_version_is_not_split(self) -> None:
        """The news: she read the date and the list of other headlines before the first story."""
        from types import SimpleNamespace

        from server.services.chat_pipeline.stages import _build_visible_response_events
        text = 'A\n\nMore headlines:\n- b\n\n<!--luna-speak:"First story"-->'
        ctx = SimpleNamespace(full_response=text, full_response_parts=text.split("\n\n"), voice=False, cli=False)
        events = "".join(_build_visible_response_events(ctx))
        self.assertEqual(events.count('"message_part"'), 1)


if __name__ == "__main__":
    unittest.main()
