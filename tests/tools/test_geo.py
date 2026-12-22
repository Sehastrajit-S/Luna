"""Location and travel (server/services/location/geo.py): phone fixes, home, questions, leaving on time. Network faked."""
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from server.services.location import geo  # noqa: E402

NOW = datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc)        # 11 am in Phoenix
HERE = {"lat": 33.4255, "lon": -111.94}
AIRPORT = {"name": "Phoenix Sky Harbor International Airport", "lat": 33.4328, "lon": -112.0068}


class Base(unittest.TestCase):
    def setUp(self):
        self.p = mock.patch.object(geo, "LOC_PATH", Path(tempfile.mkdtemp()) / "location.json")
        self.p.start()
        geo._cache.clear()

    def tearDown(self):
        self.p.stop()


class LocationTests(Base):
    def test_record_and_current(self):
        geo.record(33.4255, -111.94, 10, at=NOW - timedelta(minutes=5), tz="America/Phoenix")
        self.assertEqual(geo.current(NOW)["lat"], 33.4255)
        self.assertIsNone(geo.current(NOW + timedelta(hours=1)))           # stale: not "where you are"
        self.assertEqual(geo.user_tz().key, "America/Phoenix")

    def test_history_keeps_one_point_per_place(self):
        for i in range(5):                                                  # standing still for 4 minutes
            geo.record(33.4255, -111.94, at=NOW + timedelta(minutes=i))
        geo.record(33.44, -111.95, at=NOW + timedelta(minutes=6))            # moved ~1.8 km
        self.assertEqual(len(geo._load()["history"]), 2)

    def test_home_learned_from_nights(self):
        geo.set_tz("America/Phoenix")
        for night in range(2):
            for h in (8, 9, 10):                                            # 1–3 am in Phoenix (UTC-7)
                geo.record(33.4100 + 0.0001 * h, -111.9300, at=datetime(2026, 11, 27 + night, h, 0, tzinfo=timezone.utc))
        geo.record(33.4255, -111.94, at=datetime(2026, 11, 28, 18, 0, tzinfo=timezone.utc))   # daytime: not home
        h = geo.home()
        self.assertAlmostEqual(h["lat"], 33.4109, places=3)
        self.assertTrue(h["learned"])

    def test_no_home_from_one_night(self):
        for h in (8, 9, 10):
            geo.record(33.41, -111.93, at=datetime(2026, 11, 27, h, 0, tzinfo=timezone.utc))
        self.assertIsNone(geo.home())

    def test_pc_location(self):
        geo.record(33.43, -111.93, 83, at=NOW - timedelta(minutes=40), source="pc")
        self.assertIsNone(geo._load().get("latest"))                           # not mixed into your travels
        with mock.patch.object(geo, "_at_pc", return_value=True):
            self.assertEqual(geo.current(NOW)["source"], "pc")                 # at the desk: that's where you are
        with mock.patch.object(geo, "_at_pc", return_value=False):
            self.assertIsNone(geo.current(NOW))                                # PC idle: you might be anywhere
        self.assertEqual(geo.home()["from"], "pc")                             # no nights yet: the desk is home
        geo.record(33.50, -111.90, at=NOW - timedelta(minutes=5))                # the phone, recently
        with mock.patch.object(geo, "_at_pc", return_value=True):
            self.assertEqual(geo.current(NOW)["source"], "phone")              # the phone wins when it's fresh

    def test_set_home_here(self):
        geo.record(33.4255, -111.94, at=NOW)
        self.assertEqual(geo.set_home()["lat"], 33.4255)
        self.assertFalse(geo.home()["learned"])


class AskTests(Base):
    def setUp(self):
        super().setUp()
        self.mocks = [
            mock.patch.object(geo, "origin", return_value=(HERE, "here")),
            mock.patch.object(geo, "current", return_value={**HERE, "at": NOW.isoformat()}),
            mock.patch.object(geo, "reverse", return_value="East 5th Street, Denver"),
            mock.patch.object(geo, "geocode", side_effect=lambda q, near=None: AIRPORT if "airport" in q.lower() else None),
            mock.patch.object(geo, "route", side_effect=lambda a, b, mode="car", geometry=True: {
                "car": {"mode": "car", "minutes": 13, "km": 9.8, "coords": [[1, 2]]},
                "bike": {"mode": "bike", "minutes": 59, "km": 13.7, "coords": None},
                "foot": {"mode": "foot", "minutes": 184, "km": 13.8, "coords": None},
                "transit": {"mode": "transit", "minutes": 33, "km": None, "lines": ["Tram A"], "coords": None}}[mode]),
            mock.patch.object(geo, "nearby", return_value=[{"name": "Bikini Beans Coffee", "lat": 33.426, "lon": -111.94, "m": 120},
                                                           {"name": "Regroup Coffee", "lat": 33.43, "lon": -111.94, "m": 800}]),
        ]
        for m in self.mocks:
            m.start()

    def tearDown(self):
        for m in reversed(self.mocks):
            m.stop()
        super().tearDown()

    def say(self, text):
        out = geo.ask(text, now=NOW)
        return out and out["say"]

    def test_where_am_i(self):
        self.assertEqual(self.say("where am I"), "You're near East 5th Street, Denver.")

    def test_routes_by_mode(self):
        self.assertEqual(self.say("how long to get to the airport"),
                         "13 minutes drive to Phoenix Sky Harbor International Airport, 6.1 miles. That's without live traffic.")
        self.assertIn("59 minutes bike ride", self.say("how long to the airport by bike"))
        self.assertIn("3 hours 4 min walk", self.say("how long does it take to walk to the airport"))
        self.assertEqual(self.say("how do I get to the airport by bus"),
                         "About 33 minutes by transit to Phoenix Sky Harbor International Airport — Tram A.")
        self.assertIn("13 minutes drive", self.say("how far is the airport"))
        out = geo.ask("directions to the airport", now=NOW)
        self.assertEqual(out["map"]["route"], [[1, 2]])

    def test_reach_and_abbreviations(self):
        with mock.patch.object(geo, "geocode", side_effect=lambda q, near=None: (
                {"name": "Denver Transportation Center", "lat": 33.4253, "lon": -111.9367} if "transportation center" in q.lower() else None)) as g:
            self.assertIn("Denver Transportation Center", self.say("how to reach denver tc"))
            self.assertEqual(g.call_args_list[0].args[0], "denver transportation center")
            self.assertIn("by transit", self.say("how do I reach Downtown TC by bus"))
            self.assertIn("Denver Transportation Center", self.say("best way to get to denver tc"))

    def test_loose_phrasing_only_counts_for_real_places(self):
        self.assertIsNone(geo.ask("how long to cook rice", now=NOW))         # not a place: Luna answers normally
        self.assertEqual(self.say("directions to nowhereville"), "I couldn't find “nowhereville”.")

    def test_nearby(self):
        self.assertEqual(self.say("any good coffee near me"),
                         "Nearest coffee: Bikini Beans Coffee, 400 ft; Regroup Coffee, 0.5 mi.")
        self.assertIn("Bikini Beans", self.say("where's the nearest coffee shop"))

    def test_ride_share(self):
        out = geo.ask("how much is an uber to the airport", now=NOW)
        self.assertIn("13-minute drive", out["say"])
        self.assertIn("can't see Uber or Lyft prices", out["say"])
        self.assertIn("dropoff[latitude]=33.4328", out["links"]["uber"])

    def test_not_travel(self):
        for t in ["what time is it", "play hot hits tamil", "how long is this song", "put chrome on the left monitor"]:
            self.assertIsNone(geo.ask(t, now=NOW), t)


class NoLocationTests(Base):
    def test_says_how_to_set_it_up(self):
        with mock.patch.object(geo, "origin", return_value=(None, "")):
            self.assertIn("shortcut", geo.ask("how long to get to the airport", now=NOW)["say"])
            self.assertIsNone(geo.ask("how long to cook rice", now=NOW))


class LeaveTests(Base):
    def test_alerts_once_each(self):
        start = NOW + timedelta(minutes=40)                                                       # leave at +17
        pushed = []
        with mock.patch.object(geo, "_upcoming", return_value=[(7, "Dentist", "Denver Dental", start)]),                 mock.patch.object(geo, "origin", return_value=(HERE, "here")),                 mock.patch.object(geo, "geocode", return_value={"name": "Denver Dental", "lat": 33.40, "lon": -111.92}),                 mock.patch.object(geo, "route", return_value={"mode": "car", "minutes": 18, "km": 8, "coords": None}):
            geo._alerted.clear()
            self.assertEqual(geo.leave_alerts(NOW, push=pushed.append), [])                     # 17 min left: not yet
            geo.leave_alerts(NOW + timedelta(minutes=8), push=pushed.append)                      # 9 left → soon
            geo.leave_alerts(NOW + timedelta(minutes=9), push=pushed.append)                      # not again
            geo.leave_alerts(NOW + timedelta(minutes=17), push=pushed.append)                     # time to leave
        self.assertEqual(pushed, ["Leave in 9 minutes for Dentist — 18 minutes drive to Denver Dental.",
                                  "Time to leave for Dentist — 18 minutes drive."])


class RankTests(unittest.TestCase):
    def test_notable_and_near_wins(self):
        hits = [
            {"name": "Helsinki Airport", "lat": "60.32", "lon": "24.95", "importance": 0.62},
            {"name": "Glendale Municipal Airport", "lat": "33.53", "lon": "-112.29", "importance": 0.25},
            {"name": "Phoenix Sky Harbor", "lat": "33.43", "lon": "-112.01", "importance": 0.55},
        ]
        self.assertEqual(geo.rank(hits, HERE)[0]["name"], "Phoenix Sky Harbor")
        city = [{"name": "East Tucson Road", "lat": "33.48", "lon": "-111.90", "importance": 0.05},
                {"name": "Tucson", "lat": "32.22", "lon": "-110.97", "importance": 0.68}]
        self.assertEqual(geo.rank(city, HERE)[0]["name"], "Tucson")


class PolylineTests(unittest.TestCase):
    def test_decode(self):
        self.assertEqual(geo._decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", 5),
                         [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]])


if __name__ == "__main__":
    unittest.main()
