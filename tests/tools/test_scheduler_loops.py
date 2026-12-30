"""Scheduler jobs must close their event loop when the LLM call fails (each leaked uvloop loop holds 5 files)."""
import asyncio
import unittest
from datetime import datetime
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from server.models.database import Base
from server.services.llm import ollama
from server.services.scheduler import jobs


class _Noon(datetime):
    """Outside the job's 1-7 am silence window, whenever the tests run."""

    @classmethod
    def now(cls, tz=None):
        return cls(2026, 1, 1, 12, 0, tzinfo=tz)


class FailedLlmCallTests(unittest.TestCase):
    def test_checkin_closes_its_loop_when_the_llm_fails(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        loops = []
        real_new_loop = asyncio.new_event_loop

        def tracked():
            loops.append(real_new_loop())
            return loops[-1]

        failing = mock.AsyncMock(side_effect=ConnectionError("model offline"))
        with mock.patch.object(jobs, "SessionLocal", sessionmaker(bind=engine)), \
                mock.patch.object(jobs, "datetime", _Noon), \
                mock.patch.object(jobs.gpu_priority, "pc_in_game", return_value=False), \
                mock.patch.object(ollama, "complete", failing), \
                mock.patch.object(asyncio, "new_event_loop", tracked), \
                mock.patch.object(asyncio.events, "new_event_loop", tracked):
            jobs.vision_aware_checkin()

        failing.assert_awaited_once()
        self.assertTrue(loops)
        self.assertTrue(all(loop.is_closed() for loop in loops), "the job left its event loop open")


if __name__ == "__main__":
    unittest.main()
