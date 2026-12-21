"""Telemetry: LLM, tool and memory calls are recorded, and the time window survives a reboot."""
from __future__ import annotations

import asyncio
import time
import unittest
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from server.models.database import Base
from server.services.llm.targets import Target

ONE = Target("ollama", "qwen3:8b", "http://10.0.0.1:11434")


class TracerTestBase(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.diagnostics.telemetry import Tracer

        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.tracer = Tracer()
        self.tracer.init(self.Session)
        patcher = mock.patch("server.services.diagnostics.telemetry.tracer", self.tracer)
        patcher.start()
        self.addCleanup(patcher.stop)
        for module in ("server.services.llm.client", "server.services.llm.tool_calling"):
            p = mock.patch(f"{module}.tracer", self.tracer)
            p.start()
            self.addCleanup(p.stop)

    def spans(self) -> list[dict]:
        from server.services.diagnostics.telemetry import get_traces
        asyncio.run(self.tracer.flush())
        with self.Session() as db:
            return get_traces(db)


class TracerTests(TracerTestBase):
    def test_spans_are_stored_in_wall_clock_time_and_counted_in_the_window(self) -> None:
        from server.services.diagnostics.telemetry import get_metrics

        span = self.tracer.start("llm_call", provider="ollama", model="qwen3:8b", tokens_in=10)
        span.record(tokens_out=5)
        self.tracer.end(span)
        failed = self.tracer.start("llm_call", provider="ollama", model="qwen3:8b")
        self.tracer.end(failed, RuntimeError("Ollama returned 500"))
        asyncio.run(self.tracer.flush())

        self.assertAlmostEqual(span.start_time, time.time(), delta=5)
        with self.Session() as db:
            llm = get_metrics(db, since_hours=1)["llm"]
        self.assertEqual((llm["calls"], llm["errors"], llm["tokens_in"], llm["tokens_out"]), (2, 1, 10, 5))
        errors = [t["attrs"].get("error") for t in self.spans() if t["status"] == "error"]
        self.assertEqual(errors, ["RuntimeError: Ollama returned 500"])

    def test_unflushed_spans_are_capped_when_not_initialised(self) -> None:
        from server.services.diagnostics.telemetry import Tracer
        bare = Tracer()
        for _ in range(Tracer._MAX_UNFLUSHED + 50):
            bare.end(bare.start("tool_call"))
        self.assertEqual(len(bare._buffer), Tracer._MAX_UNFLUSHED)


class LLMTracingTests(TracerTestBase):
    def test_stream_is_traced_even_when_the_reader_stops_early(self) -> None:
        from server.services.llm.client import LLMClient

        async def tokens(*_a, **_k):
            for t in ("Hello", " there", " friend"):
                yield t

        async def read_one():
            gen = LLMClient().stream_chat([{"role": "user", "content": "hi"}], "be brief")
            async for token in gen:
                await gen.aclose()
                return token

        with mock.patch("server.services.llm.client.stream_for", side_effect=tokens), \
                mock.patch("server.services.llm.client.chain", return_value=[ONE]):
            self.assertEqual(asyncio.run(read_one()), "Hello")
        span = self.spans()[0]
        self.assertEqual((span["name"], span["status"], span["attrs"]["kind"]), ("llm_call", "ok", "stream"))
        self.assertGreater(span["attrs"]["tokens_in"], 0)

    def test_stream_failure_is_recorded_as_an_error(self) -> None:
        from server.services.llm.client import LLMClient

        async def broken(*_a, **_k):
            yield "partial"
            raise ConnectionError("server went away")

        async def read_all():
            return [t async for t in LLMClient().stream_chat([{"role": "user", "content": "hi"}], "")]

        with mock.patch("server.services.llm.client.stream_for", side_effect=broken), \
                mock.patch("server.services.llm.client.chain", return_value=[ONE]):
            with self.assertRaises(ConnectionError):
                asyncio.run(read_all())
        span = self.spans()[0]
        self.assertEqual(span["status"], "error")
        self.assertIn("server went away", span["attrs"]["error"])

    def test_complete_records_provider_model_and_tokens(self) -> None:
        from server.services.llm.client import LLMClient

        with mock.patch("server.services.llm.client.complete_for", new=mock.AsyncMock(return_value="four words in reply")), \
                mock.patch("server.services.llm.client.chain", return_value=[ONE]):
            self.assertEqual(asyncio.run(LLMClient().complete("what is 2+2")), "four words in reply")
        attrs = self.spans()[0]["attrs"]
        self.assertEqual((attrs["kind"], attrs["provider"]), ("complete", "ollama"))
        self.assertGreater(attrs["tokens_out"], 0)

    def test_tool_calls_are_traced(self) -> None:
        from server.services.tool_runner import execute_tool_call

        with mock.patch("server.services.diagnostics.telemetry.tracer", self.tracer):
            asyncio.run(execute_tool_call({"tool": "calculate", "args": {"expression": "2+2"}}, None, 1))
        span = self.spans()[0]
        self.assertEqual((span["name"], span["attrs"]["tool"]), ("tool_call", "calculate"))


if __name__ == "__main__":
    unittest.main()
