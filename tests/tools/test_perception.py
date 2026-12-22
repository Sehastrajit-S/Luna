"""What Luna perceives from the PC and the server: media sessions, gaming / calls / work, sleep and room
boundaries, the reporter going quiet, overheard speech, the fused situation, and delivery emails."""
import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

from tests.tools import _bootstrap  # noqa: F401
from tests.tools.test_memory_life import _db

PHOENIX = ZoneInfo("America/Phoenix")
T0 = datetime(2026, 12, 6, 2, 0)                       # 7 pm in Phoenix

CHROME_NETFLIX = {"app": "netflix", "title": "Dune: Part Two", "status": "playing"}


def _pc(app="chrome.exe", title="New Tab - Google Chrome", idle=3, media=None, **kw):
    out = {"app": app, "title": title, "idle_seconds": idle, **kw}
    if media is not None:
        out["media"] = media
    return out


class ClassifyTests(unittest.TestCase):
    def test_media_session_is_watching_even_behind_another_window(self) -> None:
        from server.services.system_controls.pc_signals import classify

        sig = classify(_pc("Code.exe", "main.py - Visual Studio Code", media=[
            {"app": "4DF9E0F8.Netflix_mcm4njqhnhss8!Netflix.App", "title": "Dune: Part Two", "status": "playing"}]))
        self.assertEqual((sig["watching"]["label"], sig["watching"]["playing"], sig["watching"]["source"]),
                         ("Dune: Part Two", True, "Netflix"))
        self.assertTrue(sig["media_known"])

    def test_paused_and_music_and_nothing(self) -> None:
        from server.services.system_controls.pc_signals import classify

        paused = classify(_pc(media=[{"app": "Chrome", "title": "Some video", "status": "paused"}]))
        self.assertFalse(paused["watching"]["playing"])
        music = classify(_pc(media=[{"app": "Spotify.exe", "title": "Song", "status": "playing"}]))
        self.assertIsNone(music["watching"])
        self.assertTrue(music["media_known"])
        self.assertFalse(classify(_pc())["media_known"])        # an old reporter: no media key at all

    def test_gaming_call_and_working(self) -> None:
        from server.services.system_controls.pc_signals import classify

        game = classify(_pc("valorant-win64-shipping.exe", "VALORANT", idle=0))
        self.assertEqual(game["gaming"]["label"], "Valorant")
        self.assertIsNone(game["working"])
        call = classify(_pc(call=True, call_reason="Zoom microphone in use"))
        self.assertEqual(call["call"]["label"], "Zoom microphone in use")
        work = classify(_pc("Code.exe", "main.py - Luna - Visual Studio Code"))
        self.assertIsNotNone(work["working"])
        self.assertIsNone(classify(_pc("Code.exe", "main.py", idle=900))["working"])   # away from the desk


class _Tracker(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.activity import activity_tracker

        activity_tracker._pc_pending.clear()
        self.patches = [mock.patch("server.services.location.geo.user_tz", return_value=PHOENIX),
                        mock.patch("server.services.training.dataset_recorder.pc_state", return_value=None)]
        self.room = mock.patch("server.services.activity.activity_tracker._room_state", return_value={})
        for p in [*self.patches, self.room]:
            p.start()
        self.db = _db()

    def tearDown(self) -> None:
        for p in [*self.patches, self.room]:
            p.stop()
        self.db.close()

    def _act(self, title, category, started=T0, **kw):
        from server.services.activity.activity_tracker import Activity

        act = Activity(title=title, status="in_progress", category=category, started_at=started,
                       last_updated=started, **kw)
        self.db.add(act)
        self.db.commit()
        return act

    def _current(self, now):
        from server.services.activity.activity_tracker import ActivityTracker

        with mock.patch("server.services.activity.activity_tracker.datetime") as dt:
            dt.utcnow.return_value = now
            return [a.id for a in ActivityTracker(self.db).get_current_activities()]


class PcBoundaryTests(_Tracker):
    def test_a_movie_playing_behind_vscode_stays_alive(self) -> None:
        from server.services.activity.activity_tracker import ActivityTracker

        act = self._act("Watching Dune: Part Two on Netflix", "entertainment")
        tracker = ActivityTracker(self.db)
        behind = _pc("Code.exe", "main.py - Luna - Visual Studio Code", media=[CHROME_NETFLIX])
        for minute in (1, 30, 60):
            self.assertEqual(tracker.sync_pc(behind, T0 + timedelta(minutes=minute)), [])
        self.assertEqual((act.status, act.pc_seen_at), ("in_progress", T0 + timedelta(minutes=60)))

    def test_paused_gets_a_snack_break_then_ends(self) -> None:
        from server.services.activity.activity_tracker import ActivityTracker

        act = self._act("Watching Dune: Part Two on Netflix", "entertainment")
        tracker = ActivityTracker(self.db)
        tracker.sync_pc(_pc(media=[CHROME_NETFLIX]), T0 + timedelta(minutes=10))
        paused = _pc(media=[{**CHROME_NETFLIX, "status": "paused"}])
        self.assertEqual(tracker.sync_pc(paused, T0 + timedelta(minutes=19)), [])     # 9 min: a snack
        ended = tracker.sync_pc(paused, T0 + timedelta(minutes=31))
        self.assertEqual([a.id for a in ended], [act.id])
        self.assertEqual(act.completed_at, T0 + timedelta(minutes=10))

    def test_session_closed_ends_after_the_short_grace_even_if_idle(self) -> None:
        from server.services.activity.activity_tracker import ActivityTracker

        act = self._act("Watching Dune: Part Two on Netflix", "entertainment")
        tracker = ActivityTracker(self.db)
        tracker.sync_pc(_pc(media=[CHROME_NETFLIX], idle=4000), T0 + timedelta(minutes=90))
        gone = _pc(media=[], idle=4200)                          # sessions known: closing is an answer
        self.assertEqual(tracker.sync_pc(gone, T0 + timedelta(minutes=92)), [])
        self.assertEqual([a.id for a in tracker.sync_pc(gone, T0 + timedelta(minutes=94))], [act.id])

    def test_gaming_starts_and_ends(self) -> None:
        from server.services.activity.activity_tracker import Activity, ActivityTracker

        tracker = ActivityTracker(self.db)
        game = _pc("valorant-win64-shipping.exe", "VALORANT", idle=0)
        tracker.sync_pc(game, T0)
        self.assertEqual(self.db.query(Activity).count(), 0)
        tracker.sync_pc(game, T0 + timedelta(minutes=2))
        act = self.db.query(Activity).one()
        self.assertEqual((act.title, act.category), ("Playing Valorant", "entertainment"))
        tracker.sync_pc(game, T0 + timedelta(minutes=40))
        tracker.sync_pc(_pc(), T0 + timedelta(minutes=42))
        self.assertEqual(tracker.sync_pc(_pc(), T0 + timedelta(minutes=46)), [act])
        self.assertEqual(act.completed_at, T0 + timedelta(minutes=40))

    def test_alt_tabbing_out_between_rounds_keeps_the_start_clock(self) -> None:
        from server.services.activity.activity_tracker import Activity, ActivityTracker

        tracker = ActivityTracker(self.db)
        game = _pc("valorant-win64-shipping.exe", "VALORANT", idle=0)
        code = _pc("Code.exe", "main.py - Luna - Visual Studio Code")
        tracker.sync_pc(game, T0)
        tracker.sync_pc(code, T0 + timedelta(seconds=40))
        tracker.sync_pc(game, T0 + timedelta(seconds=80))
        tracker.sync_pc(code, T0 + timedelta(seconds=100))
        tracker.sync_pc(game, T0 + timedelta(seconds=125))
        act = self.db.query(Activity).one()
        self.assertEqual((act.title, act.started_at), ("Playing Valorant", T0))
        tracker.sync_pc(code, T0 + timedelta(minutes=20))
        tracker.sync_pc(game, T0 + timedelta(minutes=30))           # back after 10 min: a new session clock
        tracker.sync_pc(game, T0 + timedelta(minutes=31))
        self.assertEqual(self.db.query(Activity).count(), 1)        # the first one ended; the new one isn't due

    def test_a_call_starts_fast_and_ends_fast(self) -> None:
        from server.services.activity.activity_tracker import Activity, ActivityTracker

        tracker = ActivityTracker(self.db)
        call = _pc(call=True, call_reason="Teams microphone in use")
        tracker.sync_pc(call, T0)
        tracker.sync_pc(call, T0 + timedelta(seconds=40))
        act = self.db.query(Activity).one()
        tracker.sync_pc(call, T0 + timedelta(minutes=20))
        self.assertEqual(tracker.sync_pc(_pc(), T0 + timedelta(minutes=21, seconds=5)), [act])

    def test_nobody_in_the_room_means_the_pc_doesnt_open_a_watching(self) -> None:
        from server.services.activity.activity_tracker import Activity, ActivityTracker

        tracker = ActivityTracker(self.db)
        video = _pc(media=[CHROME_NETFLIX], idle=900)
        tracker.sync_pc(video, T0, present=False)
        for minute in (2, 4, 6, 8):
            tracker.sync_pc(video, T0 + timedelta(minutes=minute), present=False)
        self.assertEqual(self.db.query(Activity).count(), 0)
        tracker.sync_pc(video, T0 + timedelta(minutes=10), present=True)
        self.assertEqual(self.db.query(Activity).count(), 1)


class TwoThingsAtOnceTests(_Tracker):
    def test_dinner_while_watching_a_movie_is_two_activities(self) -> None:
        from server.services.activity.activity_tracker import Activity, ActivityTracker

        reply = ('[{"title": "Eating dinner", "status": "in_progress", "category": "meal", "who": "user", '
                 '"estimated_duration_minutes": 40}, {"title": "Watching Dune: Part Two", "status": "in_progress", '
                 '"category": "entertainment", "who": "user", "estimated_duration_minutes": 166}]')
        with mock.patch("server.services.activity.activity_tracker.ollama.complete", new=mock.AsyncMock(return_value=reply)):
            got = asyncio.run(ActivityTracker(self.db).process_message("eating dinner while watching dune", 1))
        self.assertEqual(got.title, "Eating dinner")
        self.assertEqual(sorted((a.title, a.category) for a in self.db.query(Activity).all()),
                         [("Eating dinner", "meal"), ("Watching Dune: Part Two", "entertainment")])

    def test_a_single_object_answer_still_works(self) -> None:
        from server.services.activity.activity_tracker import _parse_activities

        self.assertEqual(_parse_activities('Sure: {"title": "Cooking"}'), [{"title": "Cooking"}])
        self.assertEqual(_parse_activities("null"), [])
        self.assertEqual(_parse_activities("[]"), [])
        self.assertEqual(_parse_activities("no idea"), [])

    def test_a_meal_that_mentions_a_movie_isnt_tied_to_the_pc(self) -> None:
        from server.services.activity.activity_tracker import Activity, ActivityTracker

        meal = self._act("Eating dinner while watching a movie", "meal", estimated_duration_minutes=40)
        tracker = ActivityTracker(self.db)
        video = _pc(media=[CHROME_NETFLIX])
        for minute in range(0, 151, 2):
            tracker.sync_pc(video, T0 + timedelta(minutes=minute))
        self.assertIsNone(meal.pc_seen_at)                       # the movie playing doesn't keep dinner alive
        movie = self.db.query(Activity).filter(Activity.id != meal.id).one()
        self.assertEqual(movie.title, "Watching Dune: Part Two")  # the PC tracks the movie on its own
        tracker.sync_pc(_pc(media=[]), T0 + timedelta(minutes=160))
        self.assertEqual((movie.status, meal.status), ("done", "in_progress"))   # closing it doesn't end dinner
        self.assertNotIn(meal.id, self._current(T0 + timedelta(minutes=161)))     # dinner's own timer did
        self.assertEqual(meal.completed_at, T0 + timedelta(minutes=40))


class RoomAndModeTests(_Tracker):
    def test_sleep_mode_ends_the_movie_but_out_spares_an_errand(self) -> None:
        movie = self._act("Watching a movie on TV", "entertainment")
        errand = self._act("Picking up groceries", "errands")
        self.room.stop()
        self.room = mock.patch("server.services.activity.activity_tracker._room_state",
                               return_value={"mode": "out", "mode_since": T0 + timedelta(minutes=30)})
        self.room.start()
        live = self._current(T0 + timedelta(minutes=40))
        self.assertNotIn(movie.id, live)
        self.assertIn(errand.id, live)
        self.assertEqual(movie.completed_at, T0 + timedelta(minutes=30))

    def test_leaving_the_camera_room_ends_a_tv_movie_after_twenty_minutes(self) -> None:
        movie = self._act("Watching a movie on TV", "entertainment")
        meal = self._act("Eating dinner", "meal")
        left = T0 + timedelta(minutes=50)
        self.room.stop()
        self.room = mock.patch("server.services.activity.activity_tracker._room_state", return_value={
            "camera_on": True, "present": False, "last_left": left})
        self.room.start()
        self.assertIn(movie.id, self._current(left + timedelta(minutes=10)))       # a bathroom break
        live = self._current(left + timedelta(minutes=25))
        self.assertNotIn(movie.id, live)
        self.assertIn(meal.id, live)                                                  # meals go elsewhere
        self.assertEqual(movie.completed_at, left)

    def test_reporter_quiet_ends_a_pc_activity_when_last_seen(self) -> None:
        act = self._act("Playing Valorant", "gaming", pc_seen_at=T0 + timedelta(minutes=30))
        self.assertIn(act.id, self._current(T0 + timedelta(minutes=35)))
        self.assertNotIn(act.id, self._current(T0 + timedelta(minutes=45)))
        self.assertEqual(act.completed_at, T0 + timedelta(minutes=30))


class OverheardAndSituationTests(unittest.TestCase):
    def test_overheard_speech_is_counted_for_ten_minutes(self) -> None:
        from server.services.state_engine import moment

        moment._overheard.clear()
        now = datetime(2026, 12, 6, 2, 0, tzinfo=timezone.utc)
        with mock.patch("server.services.state_engine.moment._now", return_value=now - timedelta(minutes=15)):
            moment.overheard("old chatter")
        with mock.patch("server.services.state_engine.moment._now", return_value=now - timedelta(minutes=2)):
            moment.overheard("and then he said")
            moment.overheard("   ")
        self.assertEqual(moment.overheard_recently(now=now), (1, now - timedelta(minutes=2)))
        moment._overheard.clear()

    def test_situation_fuses_the_pc_and_sound(self) -> None:
        from server.services.state_engine import moment, situation

        moment._overheard.clear()
        now = datetime(2026, 12, 6, 2, 0, tzinfo=timezone.utc)
        pc = _pc("Code.exe", "main.py - Visual Studio Code", idle=20, media=[
            CHROME_NETFLIX, {"app": "Spotify.exe", "title": "Song", "artist": "Band", "status": "playing"}])
        with mock.patch("server.services.training.dataset_recorder.pc_state", return_value=pc), \
                mock.patch("server.services.away.mode.status", return_value={}), \
                mock.patch("server.services.state_engine.moment.overheard_recently", return_value=(3, now)):
            s = situation.build(now)
        text = "\n".join(s["lines"])
        self.assertEqual(s["where"], "at the PC")
        self.assertIn("video playing: Dune: Part Two", text)
        self.assertIn("also playing: Song by Band", text)
        self.assertIn("heard 3 times", text)

    def test_situation_says_when_the_pc_is_silent(self) -> None:
        from server.services.state_engine import situation

        with mock.patch("server.services.training.dataset_recorder.pc_state", return_value=None), \
                mock.patch("server.services.away.mode.status", return_value={"mode": "sleep",
                                                                             "since": "2026-12-06T01:00:00+00:00"}):
            s = situation.build(datetime(2026, 12, 6, 2, 0, tzinfo=timezone.utc))
        self.assertEqual(s["where"], "asleep")
        self.assertTrue(any(line.startswith("PC: not reporting") for line in s["lines"]))


class DeliveryTests(_Tracker):
    def _pizza(self):
        return self._act("Waiting for a pizza delivery from Domino's", "errands", estimated_duration_minutes=35)

    def test_delivered_email_ends_it_at_the_email_time(self) -> None:
        from server.services.activity import delivery_watch

        act = self._pizza()
        msgs = [{"from": "Domino's <orders@dominos.com>", "subject": "Your order is on its way",
                 "snippet": "Arriving in 15 minutes", "date": "Sun, 06 Dec 2026 02:10:00 +0000"},
                {"from": "Domino's <orders@dominos.com>", "subject": "Your pizza has been delivered",
                 "snippet": "Enjoy your meal", "date": "Sun, 06 Dec 2026 02:28:00 +0000"},
                {"from": "friend@example.com", "subject": "is here?", "snippet": "the party is here",
                 "date": "Sun, 06 Dec 2026 02:05:00 +0000"}]
        self.assertEqual(delivery_watch.apply(act, msgs, T0 + timedelta(minutes=30)), "delivered")
        self.assertEqual((act.status, act.completed_at), ("done", T0 + timedelta(minutes=28)))

    def test_eta_updates_the_expected_length(self) -> None:
        from server.services.activity import delivery_watch

        act = self._pizza()
        at_time = [{"from": "DoorDash <no-reply@doordash.com>", "subject": "Order update",
                    "snippet": "Your order is now arriving at 7:50 pm", "date": "Sun, 06 Dec 2026 02:20:00 +0000"}]
        self.assertTrue(delivery_watch.apply(act, at_time, T0 + timedelta(minutes=21)).startswith("eta"))
        self.assertEqual(act.estimated_duration_minutes, 50)                       # 7 pm to 7:50 pm Phoenix
        old = [{"from": "DoorDash", "subject": "delivered", "snippet": "",
                "date": "Sat, 05 Dec 2026 20:00:00 +0000"}]                         # before this order
        self.assertIsNone(delivery_watch.apply(act, old, T0 + timedelta(minutes=22)))
        self.assertEqual(act.status, "in_progress")

    def test_check_skips_without_gmail_and_audits_errors(self) -> None:
        from server.services.activity import delivery_watch
        from server.services.workspace_integrations.base import WorkspaceIntegrationError

        self._pizza()
        now = T0 + timedelta(minutes=10)
        with mock.patch("server.config.settings.google_workspace_refresh_token", ""), \
                mock.patch("server.config.settings.google_workspace_access_token", ""), \
                mock.patch("server.plugins.gmail.client.gmail_request") as gw:
            self.assertEqual(asyncio.run(delivery_watch.check(self.db, now)), [])
            gw.assert_not_called()
        with mock.patch("server.config.settings.google_workspace_refresh_token", "x"), \
                mock.patch("server.plugins.gmail.client.gmail_request",
                           new=mock.AsyncMock(side_effect=WorkspaceIntegrationError("token expired"))), \
                mock.patch("server.services.access.audit_log.record_audit") as audit:
            self.assertEqual(asyncio.run(delivery_watch.check(self.db, now)), [])
        audit.assert_called_once()
        self.assertEqual((audit.call_args.args[0], audit.call_args.kwargs["status"]),
                         ("delivery.gmail_check", "error"))

    def test_no_delivery_means_no_mail_is_read(self) -> None:
        from server.services.activity import delivery_watch

        self._act("Watching a movie", "entertainment")
        with mock.patch("server.plugins.gmail.client.gmail_request") as gw:
            self.assertEqual(asyncio.run(delivery_watch.check(self.db, T0)), [])
        gw.assert_not_called()


if __name__ == "__main__":
    unittest.main()
