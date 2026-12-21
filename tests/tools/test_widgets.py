"""Reply widgets: calendar/reminder/meeting phrasing and the agenda sentence (server/services/hud/widgets.py)."""
import json
import unittest

from tests.tools import _bootstrap  # noqa: F401

from server.services.hud import widgets  # noqa: E402


class AgendaPhrasingTests(unittest.TestCase):
    def test_calendar_questions(self):
        cases = {
            "what's on my calendar": "today", "do I have anything today": "today", "do i have anything tomorrow": "tomorrow",
            "Luna, check my calendar": "today", "how's my week look": "week", "any meetings today?": "today",
            "am I busy tomorrow": "tomorrow", "what do I have on friday": "friday", "what's on today": "today",
        }
        for q, want in cases.items():
            self.assertEqual(widgets.agenda_request(q), want, q)

    def test_not_calendar_questions(self):
        for q in ["what's on", "what's up", "am I free at 3", "do I have anything with Sam", "what's on TV",
                  "what's the weather today", "check my email"]:
            self.assertIsNone(widgets.agenda_request(q), q)

    def test_reminders_and_meetings(self):
        for q in ["what are my reminders", "show my reminders", "any reminders?"]:
            self.assertTrue(widgets._REMINDERS_RE.match(q), q)
        for q in ["start a meeting", "record this meeting", "take meeting notes"]:
            self.assertTrue(widgets._MEET_START_RE.match(q), q)
        self.assertTrue(widgets._MEET_STOP_RE.match("stop the meeting"))
        self.assertTrue(widgets._MEET_LAST_RE.match("notes from my last meeting"))
        self.assertFalse(widgets._MEET_START_RE.match("start the music"))


class MonthItemsTests(unittest.TestCase):
    """Home's calendar: one month of Google + Luna items."""

    def _month(self, google, luna, year=2026, month=12):
        import asyncio
        from unittest.mock import AsyncMock, patch

        with patch.object(widgets, "google_events", AsyncMock(return_value=google)) as g, \
                patch.object(widgets, "luna_items", return_value=luna):
            return asyncio.run(widgets.month_items(None, year, month)), g.call_args

    def test_merges_sorts_and_skips_done_reminders(self):
        google = [{"kind": "event", "source": "google", "title": "Dentist", "start": "2026-12-20T09:00:00-07:00"}]
        luna = [{"kind": "event", "source": "luna", "title": "Gym", "start": "2026-12-03T07:00:00-07:00"},
                {"kind": "reminder", "source": "luna", "title": "Paid", "start": "2026-12-04T07:00:00-07:00", "done": True}]
        data, call = self._month((google, "ok"), luna)
        self.assertEqual([i["title"] for i in data["items"]], ["Gym", "Dentist"])
        self.assertEqual(data["google"], "ok")
        start, end = call.args
        self.assertEqual((start.month, start.day, end.year, end.month, end.day), (12, 1, 2027, 1, 1))

    def test_google_needing_reconnect_keeps_luna_items(self):
        luna = [{"kind": "event", "source": "luna", "title": "Gym", "start": "2026-11-03T07:00:00-07:00"}]
        data, call = self._month(([], "reconnect"), luna, month=11)
        self.assertEqual((data["google"], len(data["items"])), ("reconnect", 1))
        self.assertEqual((call.args[1].year, call.args[1].month), (2026, 12))


class AgendaSentenceTests(unittest.TestCase):
    def data(self, items, google="ok", range_="tomorrow", label="Tomorrow"):
        return {"label": label, "range": range_, "now": "2026-12-14T09:00:00-07:00", "google": google, "items": items}

    def test_lists_items(self):
        items = [{"kind": "event", "title": "Standup", "start": "2026-12-15T10:00:00-07:00", "end": "2026-12-15T10:15:00-07:00"},
                 {"kind": "reminder", "title": "call mom", "start": "2026-12-15T17:30:00-07:00"}]
        self.assertEqual(widgets.describe_agenda(self.data(items)),
                         "You have 2 things tomorrow: Standup at 10am and reminder to call mom at 5:30pm.")

    def test_empty_and_reconnect(self):
        text = widgets.describe_agenda(self.data([], google="reconnect"))
        self.assertTrue(text.startswith("Nothing on your calendar tomorrow."))
        self.assertIn("reconnecting", text)

    def test_marker_is_safe_json(self):
        m = widgets.marker("agenda", items=[{"title": "a -- b"}])
        body = m.split("<!--luna-widget:")[1][:-3]
        self.assertNotIn("--", body)
        self.assertEqual(json.loads(body)["items"][0]["title"], "a -- b")


if __name__ == "__main__":
    unittest.main()
