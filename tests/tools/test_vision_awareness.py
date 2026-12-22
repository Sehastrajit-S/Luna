"""Unprompted awareness: when Luna speaks up on its own (server/services/perception/vision_awareness.py)."""
import unittest
from datetime import datetime, timedelta, timezone

from tests.tools import _bootstrap  # noqa: F401

NIGHT = datetime(2026, 11, 29, 1, 20, tzinfo=timezone.utc)
DAY = datetime(2026, 11, 29, 15, 0, tzinfo=timezone.utc)
ME = {"person_id": "me", "name": "Alex", "label": "Alex"}
UNKNOWN = {"person_id": "p9", "name": None, "label": "Person 9"}


def snap(now=DAY, **kw):
    from server.services.perception.vision_awareness import Snapshot

    base = dict(now=now, owner="Alex", present=True, present_since=now - timedelta(minutes=30), body_state="sitting")
    base.update(kw)
    return Snapshot(**base)


def iso(dt):
    return dt.isoformat()


class RuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fresh()

    def fresh(self) -> None:
        from server.services.perception.vision_awareness import Awareness

        self.a = Awareness()

    def kinds(self, s):
        return [n.kind for n in self.a.evaluate(s)]

    def test_quiet_by_default(self) -> None:
        self.assertEqual(self.kinds(snap()), [])

    def test_welcome_back_mentions_what_moved_while_away(self) -> None:
        back = DAY - timedelta(seconds=20)
        moved = {"kind": "moved", "label": "jacket", "at": iso(back - timedelta(minutes=15))}
        old_move = {"kind": "moved", "label": "mug", "at": iso(back - timedelta(hours=3))}
        nudges = self.a.evaluate(snap(present_since=back, away_seconds_before=40 * 60, room_events=[moved, old_move]))
        self.assertEqual(nudges[0].kind, "welcome_back")
        self.assertIn("40 minutes", nudges[0].say)
        self.assertIn("jacket", nudges[0].say)
        self.assertNotIn("mug", nudges[0].say)

    def test_no_welcome_after_a_short_absence_or_long_after_arriving(self) -> None:
        self.assertEqual(self.kinds(snap(present_since=DAY - timedelta(seconds=10), away_seconds_before=120)), [])
        self.assertEqual(self.kinds(snap(present_since=DAY - timedelta(minutes=5), away_seconds_before=3600)), [])

    def test_still_here_after_saying_they_were_leaving(self) -> None:
        self.assertEqual(self.kinds(snap(leaving_said_at=DAY - timedelta(minutes=1))), [])
        n = self.a.evaluate(snap(leaving_said_at=DAY - timedelta(minutes=4)))
        self.assertEqual(n[0].kind, "still_here")
        self.assertIn("4 minutes", n[0].say)

    def test_forgotten_keys_when_heading_out(self) -> None:
        objs = [{"label": "keys", "occluded": False}, {"label": "chair", "occluded": False}]
        n = self.a.evaluate(snap(leaving_said_at=DAY - timedelta(seconds=20), objects=objs,
                                 where={"keys": "the bottom left of the view, near the desk"}))
        self.assertEqual(n[0].kind, "forgot_item")
        self.assertEqual(n[0].say, "Your keys are still here, the bottom left of the view, near the desk.")
        self.fresh()
        self.assertEqual(self.kinds(snap(leaving_said_at=DAY - timedelta(seconds=20), objects=objs[1:])), [])

    def test_sit_long_once_per_cooldown(self) -> None:
        hist = [{"kind": "sit_long", "minutes": 62, "at": iso(DAY - timedelta(seconds=30))}]
        self.assertEqual(self.kinds(snap(body_history=hist)), ["sit_long"])
        self.assertEqual(self.kinds(snap(now=DAY + timedelta(minutes=1), body_history=hist)), [])

    def test_late_night_once_per_night_and_not_in_bed(self) -> None:
        self.assertEqual(self.kinds(snap(now=NIGHT)), ["late_night"])
        self.assertEqual(self.kinds(snap(now=NIGHT + timedelta(minutes=30))), [])
        self.fresh()
        self.assertEqual(self.kinds(snap(now=NIGHT, body_state="lying")), [])

    def test_good_morning_after_real_sleep_not_a_short_nap(self) -> None:
        now = datetime(2026, 11, 29, 7, 30, tzinfo=timezone.utc)
        woke = [{"kind": "state", "from": "sleeping", "to": "sitting", "slept_minutes": 445, "at": iso(now)}]
        n = self.a.evaluate(snap(now=now, body_history=woke))
        self.assertEqual(n[0].say, "Morning. You slept 7 hours 25 minutes.")
        self.fresh()
        nap = [{"kind": "state", "from": "sleeping", "to": "sitting", "slept_minutes": 20, "at": iso(now)}]
        self.assertEqual(self.kinds(snap(now=now, body_history=nap)), [])

    def test_stranger_needs_15s_and_owner_away(self) -> None:
        self.assertEqual(self.kinds(snap(faces=[UNKNOWN])), [])
        self.assertEqual(self.kinds(snap(now=DAY + timedelta(seconds=20), faces=[UNKNOWN])), ["stranger"])

    def test_unknown_face_right_after_the_owner_is_not_a_stranger(self) -> None:
        self.kinds(snap(faces=[ME]))
        self.kinds(snap(now=DAY + timedelta(seconds=5), faces=[UNKNOWN]))      # the owner at an odd angle
        self.assertEqual(self.kinds(snap(now=DAY + timedelta(seconds=30), faces=[UNKNOWN])), [])

    def test_guest_offer_once_per_face(self) -> None:
        faces = [ME, {"person_id": "g1", "name": None, "label": "Person 3"}]
        self.kinds(snap(faces=faces))
        self.assertEqual(self.kinds(snap(now=DAY + timedelta(seconds=20), faces=faces)), ["guest"])
        self.assertEqual(self.kinds(snap(now=DAY + timedelta(hours=2), faces=faces)), [])

    def test_visitor_announced_then_not_again_while_they_stay(self) -> None:
        mum = [{"person_id": "m", "name": "Mum", "label": "Mum"}]
        n = self.a.evaluate(snap(faces=mum))
        self.assertEqual(n[0].say, "Mum is here.")
        self.assertEqual(self.kinds(snap(now=DAY + timedelta(minutes=10), faces=mum)), [])
        self.assertEqual(self.kinds(snap(now=DAY + timedelta(minutes=50), faces=[])), [])
        self.assertEqual(self.kinds(snap(now=DAY + timedelta(hours=2), faces=mum)), ["visitor"])

    def test_owner_is_never_a_visitor(self) -> None:
        self.assertEqual(self.kinds(snap(faces=[{"person_id": "me", "name": "alex", "label": "alex"}])), [])

    def test_fall_but_not_lying_down_on_a_bed_or_from_sitting(self) -> None:
        drop = [{"kind": "state", "from": "standing", "to": "lying", "seat": "", "at": iso(DAY - timedelta(seconds=2))}]
        self.assertEqual(self.kinds(snap(body_history=drop, body_state="lying")), ["fall"])
        self.fresh()
        self.assertEqual(self.kinds(snap(body_history=drop, body_state="lying", objects=[{"label": "bed", "occluded": False}])), [])
        self.fresh()
        slow = [{"kind": "state", "from": "sitting", "to": "lying", "seat": "", "at": iso(DAY - timedelta(seconds=2))}]
        self.assertEqual(self.kinds(snap(body_history=slow, body_state="lying")), [])

    def test_pause_music_when_asleep_but_keep_white_noise(self) -> None:
        song = {"title": "Pink Cloud Blanket", "artist": "Seismic Dolphin", "is_playing": True}
        n = self.a.evaluate(snap(body_state="sleeping", media=song))
        self.assertEqual([(x.kind, x.action, x.say) for x in n], [("sleep_media", "pause_media", "")])
        self.fresh()
        noise = {"title": "White Noise 3 Hour Long", "artist": "White Noise Therapy", "is_playing": True}
        self.assertEqual(self.kinds(snap(body_state="sleeping", media=noise)), [])

    def test_silent_while_asleep_except_for_a_fall(self) -> None:
        self.kinds(snap(body_state="sleeping", faces=[UNKNOWN], present=False))
        self.assertEqual(self.kinds(snap(now=DAY + timedelta(seconds=20), body_state="sleeping", faces=[UNKNOWN], present=False)), [])

    def test_only_one_spoken_nudge_at_a_time(self) -> None:
        objs = [{"label": "wallet", "occluded": False}]
        hist = [{"kind": "sit_long", "minutes": 70, "at": iso(DAY)}]
        n = self.a.evaluate(snap(leaving_said_at=DAY - timedelta(seconds=10), objects=objs, body_history=hist))
        self.assertEqual(len([x for x in n if x.say]), 1)
        self.assertEqual(n[0].kind, "forgot_item")   # the more urgent one wins


class ActionTests(unittest.TestCase):
    def test_pause_media_is_done_and_audited(self) -> None:
        from unittest import mock

        from server.routers import vision
        from server.services.perception.vision_awareness import Nudge

        for paused, status in ((True, "ok"), (False, "error")):
            with mock.patch("server.plugins.spotify.client.spotify_service.pause", return_value=paused) as pause, \
                 mock.patch.object(vision, "record_audit") as audit:
                vision._act(Nudge("sleep_media", action="pause_media"))
            pause.assert_called_once()
            self.assertEqual(audit.call_args.kwargs["status"], status)
            self.assertEqual(audit.call_args.args[0], "vision.pause_media")

    def test_spoken_nudges_take_no_action(self) -> None:
        from unittest import mock

        from server.routers import vision
        from server.services.perception.vision_awareness import Nudge

        with mock.patch("server.plugins.spotify.client.spotify_service.pause") as pause:
            vision._act(Nudge("welcome_back", "Welcome back."))
        pause.assert_not_called()


if __name__ == "__main__":
    unittest.main()
