import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from server.models.database import Base, Conversation, MoodEvent, PersonalityState, SleepLog, Task, Trace
from server.models.schemas import ConversationUpdate, MoodOut
from server.services.personality import affect, engine as mood_engine, feeling
from server.services.personality.feeling import Reading


class DbCase(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(engine.dispose)
        self.addCleanup(self.db.close)


class MoodEventTests(DbCase):
    def setUp(self) -> None:
        super().setUp()
        self.db.add(PersonalityState(id=1, current_mood="neutral"))
        self.db.commit()
        self.engine = mood_engine.PersonalityEngine(self.db)

    def last(self) -> MoodEvent:
        return self.engine.recent_moods(1)[0]

    def test_words_are_the_cause_and_the_message_is_not_kept(self) -> None:
        self.engine.update_mood("I am really stressed and tired about the Acme launch")
        event = self.last()
        self.assertEqual((event.mood, event.previous, event.cause), ("concerned", "neutral", "words"))
        self.assertEqual(event.words, ["stressed", "tired"])
        self.assertEqual(event.read_by, "words")
        self.assertLess(event.sentiment, 0)
        self.assertNotIn("Acme", str(event.inputs))

    def test_the_models_reading_sets_mood_and_strength(self) -> None:
        self.engine.update_mood("great, it crashed again", reading=Reading("angry", 0.9, True, -0.9, by="model"), message_id=7)
        event = self.last()
        self.assertEqual((event.mood, event.feeling, event.confidence, event.read_by, event.message_id),
                         ("concerned", "angry", 0.9, "model", 7))

    def test_unknown_inputs_stay_unknown(self) -> None:
        self.engine.update_mood("what is on my list")
        inputs = self.last().inputs
        self.assertIsNone(inputs["sleep_min"])
        self.assertIsNone(inputs["on"]["short_night"])

    def test_sleep_tasks_and_work_are_sensed(self) -> None:
        now = datetime.utcnow()
        self.db.add_all([SleepLog(sleep_start=now - timedelta(hours=7), sleep_end=now - timedelta(hours=2), duration_minutes=300, label="bedtime"),
                         Task(title="Late", due_date=now - timedelta(days=2)),
                         Trace(span_id="a", name="tool_call", start_time=time.time() - 60, status="ok"),
                         Trace(span_id="b", name="tool_call", start_time=time.time() - 7200, status="error")])
        self.db.commit()
        self.engine.update_mood("set a timer", reading=Reading(by="model"))
        inputs = self.last().inputs
        self.assertEqual((inputs["sleep_min"], inputs["todo"], inputs["work_ok"], inputs["work_failed"]), (300, 1, 1, 0))
        self.assertTrue(inputs["on"]["short_night"])

    def test_correction_is_kept_and_moves_the_mood(self) -> None:
        self.engine.update_mood("she said yes", reading=Reading("sad", 0.9, True, -0.9, by="model"))
        event = self.engine.correct_feeling(self.last().id, "excited")
        self.assertEqual((event.felt, event.mood, self.engine.get_state().current_mood), ("excited", "excited", "excited"))
        self.assertIsNone(self.engine.correct_feeling(999, "sad"))

    def test_corrections_leave_with_the_message(self) -> None:
        from server.models.database import Message
        from server.routers.memory import feeling_corrections

        self.db.add_all([Conversation(id=1), Message(id=5, conversation_id=1, role="user", content="she said yes")])
        self.db.commit()
        self.engine.update_mood("she said yes", reading=Reading("sad", 0.9, True, by="model"), message_id=5)
        self.engine.correct_feeling(self.last().id, "happy")
        self.assertEqual(feeling_corrections(db=self.db), {"corrections": [{"text": "she said yes", "feeling": "happy"}]})
        self.db.query(Message).delete()
        self.db.commit()
        self.assertEqual(feeling_corrections(db=self.db), {"corrections": []})

    def test_a_carried_mood_does_not_renew_itself(self) -> None:
        self.engine.update_mood("x", reading=Reading("sad", 0.9, True, -0.9, by="model"))
        first = self.last()
        first.created_at = datetime.utcnow() - timedelta(minutes=60)
        self.db.commit()
        pulls = []
        for _ in range(4):
            self.engine.update_mood("set a timer", reading=Reading(by="model"))
            pulls.append(self.last().inputs["push"]["held"]["by"])
        self.assertEqual(len(set(pulls)), 1)
        self.assertLess(pulls[0], 0.2)

    def test_temporary_chats_leave_nothing(self) -> None:
        self.engine.update_mood("I am so sad", remember=False)
        self.assertEqual(self.db.query(MoodEvent).count(), 0)

    def test_old_events_are_dropped(self) -> None:
        with patch.object(mood_engine, "MOOD_EVENTS_KEPT", 3):
            for _ in range(6):
                self.engine.update_mood("I am so sad")
        self.assertEqual(self.db.query(MoodEvent).count(), 3)

    def test_route(self) -> None:
        from server.routers.memory import get_mood

        self.engine.update_mood("this is awful and I hate it")
        out = MoodOut.model_validate(get_mood(limit=5, db=self.db), from_attributes=True)
        self.assertEqual(out.state.current_mood, "concerned")
        self.assertEqual(out.events[0].words, ["awful", "hate"])


class WeighTests(unittest.TestCase):
    def test_nothing_is_random(self) -> None:
        k = affect.Known(hour=15, time_mood="curious", last_mood="warm", last_intensity=0.6, last_minutes=10)
        self.assertEqual(len({str(affect.weigh("what next", Reading(), k)) for _ in range(20)}), 1)

    def test_anger_is_answered_not_copied(self) -> None:
        for f in ("angry", "sad", "afraid"):
            self.assertEqual(affect.weigh("x", Reading(f, 0.9, True, by="model"), affect.Known()).mood, "concerned")

    def test_strength_follows_how_sure_the_reading_is(self) -> None:
        strong, weak = (affect.weigh("x", Reading("happy", p, True, by="model"), affect.Known()).intensity for p in (0.95, 0.5))
        self.assertGreater(strong, weak)

    def test_the_old_mood_fades(self) -> None:
        k = lambda minutes: affect.Known(time_mood="neutral", last_mood="excited", last_intensity=0.9, last_minutes=minutes)  # noqa: E731
        self.assertEqual(affect.weigh("set a timer", Reading(), k(1)).mood, "excited")
        self.assertEqual(affect.weigh("set a timer", Reading(), k(120)).mood, "neutral")

    def test_a_short_night_makes_heavy_heavier_but_not_happy(self) -> None:
        by = lambda f, sleep: affect.weigh("x", Reading(f, 0.5, True, by="model"), affect.Known(sleep_min=sleep)).inputs["push"]["words"]["by"]  # noqa: E731
        self.assertGreater(by("sad", 240), by("sad", 480))
        self.assertEqual(by("happy", 240), by("happy", 480))

    def test_corrections_and_thanks(self) -> None:
        for text, want in [("no that's wrong", (True, False)), ("that's not what I asked", (True, False)), ("no that's fine", (False, False)),
                           ("no, I meant Friday", (True, False)), ("thanks Luna", (False, True)), ("what's wrong with my car", (False, False))]:
            i = affect.weigh(text, Reading(), affect.Known()).inputs
            self.assertEqual((i["corrected"], i["thanked"]), want, text)

    def test_a_new_feeling_pushes_the_old_mood_aside(self) -> None:
        k = affect.Known(time_mood="happy", last_mood="concerned", last_intensity=0.91, last_minutes=1, lately=0.67)
        self.assertEqual(affect.weigh("ok fixed it!! finally!!", Reading("happy", 0.56, False, by="model"), k).mood, "happy")
        self.assertEqual(affect.weigh("no that's wrong, I said Friday", Reading(by="model"), k).mood, "thoughtful")
        self.assertEqual(affect.weigh("set a timer", Reading(by="model"), k).mood, "concerned")

    def test_learning_needs_enough_of_your_own_data(self) -> None:
        self.assertEqual(affect.learn([(True, {"late": True})] * 10), {})
        rows = [(i % 2 == 0, {"late": True}) for i in range(40)] + [(i % 8 == 0, {"late": False}) for i in range(40)]
        self.assertEqual(affect.learn(rows), {"late": 1.4})


class ReadingTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_answer(self) -> None:
        got = {"feeling": "sad", "p": 0.92, "sure": True, "probabilities": {"sad": 0.92, "happy": 0.02, "none": 0.06}}
        with patch.object(feeling, "_ask", return_value=got):
            r = await feeling.read("I'm not happy")
        self.assertEqual((r.feeling, r.p, r.by, r.sentiment, r.words), ("sad", 0.92, "model", -0.9, ["not happy"]))

    async def test_word_rules_when_the_pc_is_off(self) -> None:
        with patch.object(feeling, "_ask", return_value=None):
            r = await feeling.read("I'm not happy")
        self.assertEqual((r.feeling, r.by, r.words), ("low", "words", ["not happy"]))

    async def test_a_dead_service_is_not_asked_again_for_a_while(self) -> None:
        with patch.dict("os.environ", {"LAYA_ROUTER_URL": "http://127.0.0.1:9"}), patch.object(feeling, "_resting_until", 0.0):
            self.assertIsNone(await feeling._ask("hi"))
            with patch.object(feeling.httpx, "AsyncClient") as client:
                self.assertIsNone(await feeling._ask("hi"))
            client.assert_not_called()

    async def test_one_slow_answer_does_not_stop_the_asking(self) -> None:
        slow = feeling.httpx.ReadTimeout("slow")
        with patch.dict("os.environ", {"LAYA_ROUTER_URL": "http://127.0.0.1:9"}), \
                patch.object(feeling, "_resting_until", 0.0), patch.object(feeling, "_slow", 0), \
                patch.object(feeling.httpx.AsyncClient, "post", side_effect=slow) as post:
            for _ in range(feeling.SLOW_LIMIT + 1):
                self.assertIsNone(await feeling._ask("hi"))
            self.assertEqual(post.call_count, feeling.SLOW_LIMIT)


class ChatRenamePinTests(DbCase):
    def test_rename_and_pin(self) -> None:
        from fastapi import HTTPException

        from server.routers.chat import list_conversations, update_conversation

        old = Conversation(title="Old", started_at=datetime(2026, 1, 1))
        self.db.add_all([old, Conversation(title="New", started_at=datetime(2026, 1, 2))])
        self.db.commit()
        self.assertEqual([c.title for c in list_conversations(db=self.db)], ["New", "Old"])
        update_conversation(old.id, ConversationUpdate(pinned=True), db=self.db)
        self.assertEqual([c.title for c in list_conversations(db=self.db)], ["Old", "New"])
        renamed = update_conversation(old.id, ConversationUpdate(title="  Trip   plans "), db=self.db)
        self.assertEqual((renamed.title, renamed.pinned), ("Trip plans", True))
        for conversation_id, body, status in ((old.id, ConversationUpdate(title="  "), 422), (99, ConversationUpdate(pinned=True), 404)):
            with self.assertRaises(HTTPException) as caught:
                update_conversation(conversation_id, body, db=self.db)
            self.assertEqual(caught.exception.status_code, status)


if __name__ == "__main__":
    unittest.main()
