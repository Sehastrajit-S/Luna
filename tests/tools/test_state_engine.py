"""The user-state guess: no feelings from the clock, no loop that feeds on its own guesses, no PC it can't see,
and "near me" questions phrased the way people ask them."""
import unittest
from datetime import datetime
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401


def _db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from server.models.database import Base

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _events(db, state: str, hour: int, n: int) -> None:
    from server.models.database import StateEvent

    for _ in range(n):
        db.add(StateEvent(timestamp=datetime(2026, 12, 1, hour), hour=hour, day_of_week=1, inferred_state=state,
                          emotion="neutral", pc_active=True))
    db.commit()


class StateEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.state_engine.engine import StateEngine

        self.db = _db()
        self.engine = StateEngine()
        self.pc = mock.patch("server.services.state_engine.engine.get_pc_idle_seconds", return_value=None)
        self.app = mock.patch("server.services.state_engine.engine.get_active_app", return_value="")
        self.pc.start()
        self.app.start()

    def tearDown(self) -> None:
        self.pc.stop()
        self.app.stop()
        self.db.close()

    def _at(self, hour: int, **kw):
        with mock.patch("server.services.state_engine.engine.datetime") as dt:
            dt.now.return_value = datetime(2026, 12, 6, hour, 24)
            return self.engine.update(self.db, **kw)

    def test_a_typed_message_is_never_low_energy_from_the_clock(self) -> None:
        from server.services.state_engine.states import UserState

        _events(self.db, "LOW_ENERGY", 16, 394)                  # what the old loop left on the server
        state = self._at(16, transcript="i mean gentle")
        self.assertNotEqual(state, UserState.LOW_ENERGY)

    def test_guesses_from_the_hour_arent_logged_as_new_evidence(self) -> None:
        from server.models.database import StateEvent
        from server.services.state_engine.states import UserState

        _events(self.db, "FOCUS_MODE", 10, 6)
        before = self.db.query(StateEvent).count()
        self.assertEqual(self._at(10, transcript="what's the weather"), UserState.FOCUS_MODE)   # a routine: learned
        self.assertEqual(self.db.query(StateEvent).count(), before)                           # but not re-logged

    def test_a_routine_needs_five_sightings(self) -> None:
        from server.services.state_engine.states import UserState

        _events(self.db, "RELAXING", 15, 4)
        self.assertEqual(self._at(15, transcript="hey"), UserState.NORMAL)

    def test_low_energy_still_comes_from_the_voice(self) -> None:
        from server.services.state_engine.states import UserState

        self.assertEqual(self._at(16, transcript="hey", emotion="sad"), UserState.LOW_ENERGY)

    def test_an_unseen_pc_is_not_asleep_or_staying_up(self) -> None:
        from server.services.state_engine.states import UserState

        self.assertNotEqual(self._at(3, transcript=""), UserState.SLEEPING)        # no PC info: unknown, not idle
        self.assertNotEqual(self._at(23, transcript="hey"), UserState.STAYING_UP)  # nor "at the PC"

    def test_the_pc_reporter_is_the_pc(self) -> None:
        from server.services.state_engine import pc

        self.pc.stop()
        self.app.stop()
        try:
            with mock.patch("server.services.training.dataset_recorder.pc_state",
                            return_value={"app": "Code.exe", "idle_seconds": 12}):
                self.assertEqual((pc.get_pc_idle_seconds(), pc.get_active_app()), (12, "code.exe"))
        finally:
            self.pc.start()
            self.app.start()


class NearMeTests(unittest.TestCase):
    def _what(self, text: str):
        from server.services.location import geo

        with mock.patch.object(geo, "origin", return_value=({"lat": 33.4, "lon": -111.9}, "here")), \
                mock.patch.object(geo, "nearby", return_value=[]) as nearby:
            reply = geo.ask(text)
        return nearby.call_args.args[0] if nearby.called else None, reply

    def test_suggest_and_plurals(self) -> None:
        self.assertEqual(self._what("Suggest hotels near me")[0], "hotel")
        self.assertEqual(self._what("can you suggest some good hotels near me")[0], "hotel")
        self.assertEqual(self._what("coffee near me")[0], "cafe")
        self.assertEqual(self._what("Suggest hotels near me")[1]["say"], "I couldn't find any hotels near you.")


if __name__ == "__main__":
    unittest.main()
