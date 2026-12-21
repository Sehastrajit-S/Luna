"""Channel bridge: strangers get plain chat; the owner gets the full Luna, with risky actions turned down."""
from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

from tests.tools import _bootstrap  # noqa: F401


def _sse(*events: dict) -> bytes:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode()


class StrangerTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.channels import bridge as channel_bridge
        channel_bridge._sessions.clear()
        for name, value in (("channel_owner_ids", "telegram:1"), ("channel_stranger_mode", "chat")):
            p = mock.patch.object(channel_bridge.settings, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_strangers_get_a_pairing_code_without_a_model_call_by_default(self) -> None:
        from server.services.channels import bridge as channel_bridge

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch("server.services.channels.pairing.PAIRING_FILE", Path(tmp.name) / "pairing.json"), \
                mock.patch.object(channel_bridge.settings, "channel_stranger_mode", "auto"), \
                mock.patch.object(channel_bridge.settings, "luna_variant", "personal"), \
                mock.patch.object(channel_bridge.llm, "stream_chat") as stream:
            reply = asyncio.run(channel_bridge.handle_channel_message("telegram", "999", "Bob", "hello"))
            with mock.patch.object(channel_bridge.settings, "channel_stranger_mode", "ignore"):
                ignored = asyncio.run(channel_bridge.handle_channel_message("telegram", "999", "Bob", "hello"))
        self.assertIn("send this code to its owner", reply)
        self.assertEqual(ignored, channel_bridge.PRIVATE_REPLY)
        stream.assert_not_called()
        with mock.patch.object(channel_bridge.settings, "channel_stranger_mode", "auto"), \
                mock.patch.object(channel_bridge.settings, "luna_variant", "business"):
            self.assertEqual(channel_bridge.stranger_mode(), "chat")      # a team bot answers its team

    def test_reply_streams_from_the_model(self) -> None:
        from server.services.channels import bridge as channel_bridge

        async def tokens(*_a, **_k):
            for t in ("Hi ", "there!"):
                yield t

        with mock.patch.object(channel_bridge.llm, "stream_chat", side_effect=tokens) as stream:
            reply = asyncio.run(channel_bridge.handle_channel_message("telegram", "999", "Bob", "hello"))
        self.assertEqual(reply, "Hi there!")
        self.assertEqual(stream.call_args.args[0][-1], {"role": "user", "content": "hello"})
        self.assertEqual(len(channel_bridge._get_session("telegram", "999").history), 2)

    def test_provider_errors_are_not_shown_to_the_sender(self) -> None:
        from server.services.channels import bridge as channel_bridge

        async def broken(*_a, **_k):
            raise httpx.ConnectError("connect to http://10.0.0.5:11434 refused")
            yield  # pragma: no cover

        with mock.patch.object(channel_bridge.llm, "stream_chat", side_effect=broken):
            reply = asyncio.run(channel_bridge.handle_channel_message("telegram", "999", "Bob", "hello"))
        self.assertNotIn("10.0.0.5", reply)
        self.assertIn("couldn't answer", reply)
        self.assertEqual(channel_bridge._get_session("telegram", "999").history, [])

    def test_owner_ids_match_channel_and_user(self) -> None:
        from server.services.channels import bridge as channel_bridge

        with mock.patch.object(channel_bridge.settings, "channel_owner_ids", " Telegram:1 , discord:22,junk"):
            self.assertTrue(channel_bridge.is_owner("telegram", 1))
            self.assertTrue(channel_bridge.is_owner("discord", "22"))
            self.assertFalse(channel_bridge.is_owner("discord", "1"))
            self.assertFalse(channel_bridge.is_owner("slack", "junk"))


class OwnerTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.channels import bridge as channel_bridge

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for target, value in ((channel_bridge, {"CONVERSATIONS_FILE": Path(tmp.name) / "conv.json"}),
                              (channel_bridge.settings, {"channel_owner_ids": "telegram:1", "port": 8899})):
            for name, v in value.items():
                p = mock.patch.object(target, name, v)
                p.start()
                self.addCleanup(p.stop)
        self.requests: list[tuple[str, dict]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content or b"{}")
            self.requests.append((request.url.path, body))
            if request.url.path.endswith("/stream"):
                return httpx.Response(200, content=_sse(
                    {"type": "meta", "conversation_id": 42},
                    {"type": "confirmation_required", "confirm_id": "c1", "message": "Close Spotify?"},
                    {"type": "message_part", "content": "I checked your calendar: you're free at 3."},
                    {"type": "done"}))
            return httpx.Response(200, json={"ok": True})

        real = httpx.AsyncClient
        p = mock.patch("httpx.AsyncClient", side_effect=lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
        p.start()
        self.addCleanup(p.stop)

    def test_owner_gets_the_full_pipeline_in_one_saved_conversation(self) -> None:
        from server.services.channels import bridge as channel_bridge

        first = asyncio.run(channel_bridge.handle_channel_message("telegram", "1", "Me", "am I free at 3?"))
        asyncio.run(channel_bridge.handle_channel_message("telegram", "1", "Me", "and at 4?"))

        self.assertIn("you're free at 3", first)
        self.assertIn("Skipped (needs approval in the Luna app): Close Spotify?", first)
        streams = [body for path, body in self.requests if path.endswith("/stream")]
        self.assertEqual(streams[0], {"message": "am I free at 3?", "standalone": True})
        self.assertEqual(streams[1]["conversation_id"], 42)            # same conversation next time
        self.assertIn(("/api/chat/confirm/c1", {"approved": False}), self.requests)


if __name__ == "__main__":
    unittest.main()
