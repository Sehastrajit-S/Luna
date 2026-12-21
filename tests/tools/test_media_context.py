"""Media is time-bound: the prompt says what's playing now and marks earlier tracks as ended."""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from tests.tools import _bootstrap  # noqa: F401


class FakeTracker:
    def __init__(self, recent):
        self._recent = recent

    def recent_media(self):
        return self._recent


class MediaContextTests(unittest.TestCase):
    def test_live_track_and_earlier_history(self) -> None:
        from server.services.conversation.prompt_builder import media_context

        now = datetime(2026, 11, 29, 22, 41)
        utc_start = datetime.utcnow() - timedelta(minutes=70)
        earlier = SimpleNamespace(title="Listening to White Noise 3 Hour Long by White Noise Therapy",
                                  started_at=utc_start, completed_at=utc_start + timedelta(minutes=2))
        track = {"title": "Pink Cloud Blanket", "artist": "Seismic Dolphin", "is_playing": True,
                 "progress_ms": 146_784, "duration_ms": 211_636}
        text = media_context(track, FakeTracker([earlier]), now)
        self.assertIn('"Pink Cloud Blanket" by Seismic Dolphin (playing, 2:26 of 3:31) (checked live at 10:41 PM)', text)
        self.assertIn("White Noise 3 Hour Long by White Noise Therapy (", text)
        self.assertIn("ended", text)
        self.assertIn("past events", text)

    def test_nothing_playing_still_warns_about_old_media(self) -> None:
        from server.services.conversation.prompt_builder import media_context

        text = media_context(None, FakeTracker([]), datetime(2026, 11, 29, 9, 5))
        self.assertTrue(text.startswith("nothing is playing (checked live at 9:05 AM)"))
        self.assertIn("Never say something is still playing from memory", text)

    def test_current_track_is_not_listed_as_earlier(self) -> None:
        from server.services.conversation.prompt_builder import media_context

        same = SimpleNamespace(title="Listening to Song by Band", started_at=datetime.utcnow(), completed_at=datetime.utcnow())
        text = media_context({"title": "Song", "artist": "Band", "is_playing": False}, FakeTracker([same]), datetime.now())
        self.assertNotIn("Earlier", text)
        self.assertIn("(paused)", text)

    def test_tracker_failure_is_harmless(self) -> None:
        from server.services.conversation.prompt_builder import media_context

        class Broken:
            def recent_media(self):
                raise RuntimeError("db down")

        self.assertIn("nothing is playing", media_context(None, Broken(), datetime.now()))


if __name__ == "__main__":
    unittest.main()
