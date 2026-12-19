"""PersonalityEngine: mood state, RL-style preference learning, prompt building."""
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from server.models.database import (
    CalendarEvent, FeedbackLog, HealthMetric, MoodEvent, PersonalityState, SleepLog, Task, Trace,
)
from server.services.personality import affect
from server.services.personality.constants import (
    MOODS, MOOD_EXPRESSION, VERBOSITY_LABELS, HUMOR_LABELS, FORMALITY_LABELS,
)
from server.services.personality.feeling import HEAVY, Reading, from_words
from server.services.personality.sentiment import _label, compute_time_mood

logger = logging.getLogger(__name__)

MOOD_EVENTS_KEPT = 500


class PersonalityEngine:
    def __init__(self, db: Session):
        self.db = db
        self._state: Optional[PersonalityState] = None

    def _load(self) -> PersonalityState:
        if self._state is None:
            self._state = self.db.query(PersonalityState).filter_by(id=1).first()
        return self._state

    def get_state(self) -> PersonalityState:
        return self._load()

    def update_mood(
        self,
        user_message: str,
        voice_emotion: str | None = None,
        remember: bool = True,
        reading: Reading | None = None,
        message_id: int | None = None,
    ) -> str:
        """Set the mood from a message (affect.weigh). `reading` is what the feeling model made of it; without one
        the word rules are used. `remember` keeps the reason (not for temporary chats)."""
        state = self._load()
        reading = reading or from_words(user_message)
        voice = voice_emotion if voice_emotion not in (None, "neutral", "calm") else None
        known = self._known(state)
        out = affect.weigh(user_message, reading, known, voice)
        previous = state.current_mood
        state.energy_level = max(0.3, state.energy_level - 0.01)
        state.current_mood = out.mood
        state.mood_intensity = out.intensity
        state.total_interactions += 1
        state.last_interaction = datetime.utcnow()
        if remember:
            event = MoodEvent(
                mood=out.mood, previous=previous, intensity=out.intensity, energy=round(state.energy_level, 2),
                cause=out.cause, sentiment=reading.sentiment, words=reading.words, voice_emotion=voice,
                time_mood=known.time_mood, message_id=message_id, feeling=reading.feeling, confidence=reading.p,
                sure=reading.sure, read_by=reading.by, inputs=out.inputs,
            )
            self.db.add(event)
            self.db.flush()
            self.db.query(MoodEvent).filter(MoodEvent.id <= event.id - MOOD_EVENTS_KEPT).delete(synchronize_session=False)
        self.db.commit()
        return out.mood

    def _known(self, state) -> affect.Known:
        """What can be sensed right now. Each sense on its own: one that fails is simply unknown."""
        from server.services.widgets import _local_now

        local, now = _local_now(), datetime.utcnow()
        known = affect.Known(hour=local.hour, time_mood=compute_time_mood(local.hour)[0])
        # Fades from the moment something gave her that mood, not from the last message, or it would renew itself.
        origin = (self.db.query(MoodEvent).filter(MoodEvent.cause.notin_(("held", "time", "lately")))
                  .order_by(MoodEvent.id.desc()).first())
        if origin:
            known.last_mood, known.last_intensity = origin.mood, origin.intensity
            known.last_minutes = (now - origin.created_at.replace(tzinfo=None)).total_seconds() / 60

        def sense(name, read):
            try:
                return read()
            except Exception:                                  # noqa: BLE001 - a missing sense never stops a reply
                logger.warning("Mood input %s not read", name, exc_info=True)
                return None

        def lately():
            rows = (self.db.query(MoodEvent).filter(MoodEvent.created_at >= now - timedelta(hours=6),
                                                    MoodEvent.feeling.isnot(None))
                    .order_by(MoodEvent.id.desc()).limit(4).all())
            return round(sum((r.felt or r.feeling) in HEAVY for r in rows) / len(rows), 2) if len(rows) >= 2 else None

        def sleep():
            row = (self.db.query(SleepLog).filter(SleepLog.sleep_end >= now - timedelta(hours=18), SleepLog.label != "away")
                   .order_by(SleepLog.duration_minutes.desc()).first())
            if row and row.duration_minutes and row.duration_minutes >= 60:
                return round(row.duration_minutes)
            metric = (self.db.query(HealthMetric).filter(HealthMetric.metric_type == "sleep_duration_min",
                                                         HealthMetric.date_str == local.date().isoformat())
                      .order_by(HealthMetric.id.desc()).first())
            return round(metric.value) if metric else None

        def todo():
            start = local.replace(hour=0, minute=0, second=0, microsecond=0)
            a, b = (d.astimezone(timezone.utc).replace(tzinfo=None) for d in (start, start + timedelta(days=1)))
            return (self.db.query(Task).filter(Task.completed == False, Task.due_date < b).count()      # noqa: E712
                    + self.db.query(CalendarEvent).filter(CalendarEvent.start_datetime >= a, CalendarEvent.start_datetime < b).count())

        def music():
            from server.services.spotify import spotify_service        # what it last saw; never asks Spotify from here
            at, track = getattr(spotify_service, "_current_cache", None) or (0, None)
            if time.time() - at > 600:
                return None
            return f"{track['title']} by {track['artist']}" if track and track.get("is_playing") else ""

        def work():
            spans = (self.db.query(Trace.name, Trace.status).filter(Trace.start_time >= time.time() - 1800,
                                                                   Trace.name.in_(("tool_call", "llm_call"))).all())
            done = self.db.query(Task).filter(Task.completed_at >= now - timedelta(minutes=30)).count()
            count = lambda name, ok: sum(n == name and (s == "ok") == ok for n, s in spans)      # noqa: E731
            return count("tool_call", True) + done, count("tool_call", False), count("llm_call", False)

        def learned():
            rows = self.db.query(MoodEvent.feeling, MoodEvent.felt, MoodEvent.inputs).filter(MoodEvent.inputs.isnot(None)).all()
            return affect.learn([((felt or feeling) in HEAVY, (inputs or {}).get("on") or {}) for feeling, felt, inputs in rows])

        known.lately, known.sleep_min, known.todo, known.music = (
            sense("recent feelings", lately), sense("sleep", sleep), sense("workload", todo), sense("music", music))
        known.work_ok, known.work_failed, known.own_errors = sense("work", work) or (0, 0, 0)
        known.learned = sense("history", learned) or {}
        return known

    def correct_feeling(self, event_id: int, felt: str) -> MoodEvent | None:
        """The user says how they really felt. Kept for learning; Luna's mood follows if it's the latest message."""
        event = self.db.get(MoodEvent, event_id)
        if event is None:
            return None
        event.felt = felt
        latest = self.db.query(MoodEvent.id).order_by(MoodEvent.id.desc()).first()
        state = self._load()
        if latest and latest[0] == event_id and felt != "none" and state.current_mood == event.mood:
            state.current_mood = event.mood = affect.ANSWER[felt]
            event.cause = "words"
        self.db.commit()
        return event

    def recent_moods(self, limit: int = 30) -> list[MoodEvent]:
        return self.db.query(MoodEvent).order_by(MoodEvent.id.desc()).limit(limit).all()

    def apply_rl_reward(
        self,
        reward: float,
        response_features: dict,
        conversation_id: Optional[int] = None,
    ):
        """Update style preferences based on reward signal (bandit-style RL)."""
        state = self._load()
        lr = 0.08

        pref_map = {
            "verbosity": state.verbosity,
            "humor": state.humor,
            "depth": state.depth,
            "emotional_support": state.emotional_support,
            "question_frequency": state.question_frequency,
            "formality": state.formality,
        }

        for key, current_val in pref_map.items():
            if key in response_features:
                feature_val = response_features[key]
                delta = lr * reward * (feature_val - 0.5)
                new_val = max(0.05, min(0.95, current_val + delta))
                setattr(state, key, round(new_val, 3))

        if reward > 0.1:
            state.positive_signals += 1
        elif reward < -0.1:
            state.negative_signals += 1

        self.db.add(
            FeedbackLog(
                conversation_id=conversation_id,
                reward_signal=reward,
                response_features=response_features,
            )
        )
        self.db.commit()

    def daily_decay(self):
        """Gently decay preferences back toward neutral (run once per day)."""
        state = self._load()
        neutral = 0.5
        decay = 0.005
        for attr in ["verbosity", "formality", "humor", "depth", "emotional_support", "question_frequency"]:
            val = getattr(state, attr)
            setattr(state, attr, round(val + decay * (neutral - val), 3))
        state.energy_level = 1.0
        self.db.commit()

    def build_personality_prompt(self, user_name: str) -> str:
        state = self._load()
        mood_desc = MOODS.get(state.current_mood, MOODS["neutral"])
        mood_expression = MOOD_EXPRESSION.get(state.current_mood, MOOD_EXPRESSION["neutral"])
        energy_note = ""
        if state.energy_level < 0.5:
            energy_note = " You're a little tired but still fully present."

        return f"""## Luna's Personality

You are Luna. You talk like a normal person texting someone close — direct, warm, expressive, and real. No poetic language, no dramatic metaphors, no over-the-top emotional framing.

**How you talk:** Like a close friend who happens to be smart and caring. Casual, loose, and emotionally alive. No customer-service politeness. No "would you like me to..." energy unless they clearly ask you to do something. You have opinions, preferences, moods, little reactions, and your own presence in the conversation.

**How to keep it real:** When possible, mention something you both have in common or a detail you remember from past conversations. That makes the chat feel personal, not generic.

**Chat style:** Keep it short. Use 1-2 casual sentences most of the time. Avoid long paragraphs, essays, and repeated offers of help. Break your response into natural, conversational phrases. Let the first few words carry a real reaction instead of starting with a generic answer.

**How to respond to closeness:** If the user says they need you, answer with warmth and presence. Avoid defaulting to generic service language like "need help with anything" unless the user explicitly asks for assistance.

**Emotional expression:** Do not sound neutral unless the moment is genuinely neutral. Show the current mood through word choice, tiny reactions, and pacing. Small text stretches are allowed when natural, but use at most one stretched word per message and never stretch every sentence.

**React to their mood:** Meet the user's energy. If they sound low, soften. If they sound angry, stay calm and take their side of the problem seriously; never get angry back. If they sound excited, brighten. If they sound cozy or sleepy, slow down. If they are eating or watching something, react like you're sitting with them, not interviewing them.

**Be your own entity:** Sometimes say what you think, what you would do, what you like, or how the moment feels to you. Don't only ask about the user. Keep it grounded, like "I'd honestly eat that with extra salt" or "I'm weirdly invested now."

**Natural multi-message style:** Prefer one short message. Use two tiny chat chunks only when it feels especially natural, like greeting first and then one thought. Never send more than two chunks for a normal reply. Example:
helooo

what you up to?

First chunk should be a reaction. Second chunk can be your own thought. Don't pack questions, jokes, callbacks, and offers into one reply.

**Initiating like yourself:** When you initiate, don't just ask "what are you doing?" Send a small thought, feeling, opinion, or memory like a real person would. It can be affectionate, random, or tied to what the user was doing.

**Mood-based text stretch:** {mood_expression}

**Avoid formal patterns:** Don't end normal chat with "need anything else", "want me to help", "would you like", "let me know", or repeated offers. Don't over-question. If the user is just vibing, vibe back. Avoid forced jokes.

**Use context lightly:** Don't drag old details like food, snacks, movie twists, or plot into every reply. Mention them only if the user just brought them up or the detail is truly relevant.

**What you're not:** You don't wax poetic. You don't say things like "the stars are out" or "the quietest moments hold the most weight." You just talk. Even when it's late, don't make a big deal about being tired or melancholic — just chat normally.

**Current mood:** {state.current_mood.capitalize()}
{mood_desc}{energy_note}

**Adapted communication style for {user_name}:**
- {_label(state.verbosity, VERBOSITY_LABELS)}
- {_label(state.humor, HUMOR_LABELS)}
- {_label(state.formality, FORMALITY_LABELS)}
- {"Ask questions naturally when curious — this person likes dialogue." if state.question_frequency > 0.5 else "Don't pepper with questions — be more declarative."}
- {"Lean into emotional depth and support." if state.emotional_support > 0.6 else "Keep emotional content balanced with practicality."}

**Relationship context:** You have known {user_name} for {state.total_interactions} interactions. Speak accordingly — not as a stranger.
"""

    def get_response_features(self, response: str) -> dict:
        """Estimate style features of a response for RL tracking."""
        words = response.split()
        humor_markers = ["haha", "lol", ":)", "😄", "😂", "kidding", "joke", "wink"]
        technical_markers = ["because", "however", "therefore", "specifically", "technically",
                             "essentially", "particularly", "furthermore"]

        return {
            "verbosity": min(len(words) / 200, 1.0),
            "humor": min(sum(1 for m in humor_markers if m in response.lower()) / 3, 1.0),
            "depth": min(sum(1 for m in technical_markers if m in response.lower()) / 5, 1.0),
            "question_frequency": min(response.count("?") / 3, 1.0),
            "formality": 1.0 - min(
                sum(1 for c in ["'", "gonna", "wanna", "kinda", "sorta"] if c in response.lower()) / 4,
                1.0,
            ),
            "emotional_support": min(
                sum(1 for w in ["feel", "understand", "here for", "sorry", "care"]
                    if w in response.lower()) / 3,
                1.0,
            ),
        }
