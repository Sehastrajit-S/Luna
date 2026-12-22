"""Strangers get a pairing code; approved guests get their own sandboxed agent; WhatsApp and Signal."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from fastapi import FastAPI
from fastapi.testclient import TestClient


class _TempState(unittest.TestCase):
    """Pairing file, guest folders and the audit log all go to a temp folder."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patches = [
            mock.patch("server.services.channels.pairing.PAIRING_FILE", self.tmp / "pairing.json"),
            mock.patch("server.services.channels.agents.AGENTS_DIR", self.tmp / "agents"),
            mock.patch("server.services.access.audit_log.AUDIT_PATH", self.tmp / "audit.jsonl"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def audit(self) -> list[dict]:
        path = self.tmp / "audit.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


class PairingTests(_TempState):
    def test_a_sender_keeps_one_code_until_it_is_approved(self) -> None:
        from server.services.channels import pairing as P

        code = P.request_code("telegram", 42, "Bob")
        self.assertRegex(code, r"^[A-Z2-9]{6}$")
        self.assertEqual(P.request_code("telegram", 42, "Bob"), code)
        self.assertFalse(P.is_approved("telegram", 42))

        self.assertEqual(P.approve(code.lower())["key"], "telegram:42")
        self.assertTrue(P.is_approved("telegram", "42"))
        self.assertEqual(P.status()["pending"], [])
        with self.assertRaises(P.PairingError):
            P.approve(code)                                  # one use only
        self.assertEqual(self.audit()[-1]["tool"], "approve")

    def test_codes_expire_and_strangers_cannot_grow_the_file(self) -> None:
        from server.services.channels import pairing as P

        code = P.request_code("signal", "+1555", "Ann")
        with mock.patch.object(P.time, "time", return_value=time.time() + P.CODE_TTL_SECONDS + 1):
            with self.assertRaises(P.PairingError):
                P.approve(code)
        for i in range(P.MAX_PENDING + 10):
            P.request_code("telegram", i, f"user {i}")
        self.assertEqual(len(P.status()["pending"]), P.MAX_PENDING)

    def test_owner_approves_from_a_channel_and_revoke_deletes_the_guest(self) -> None:
        from server.services.channels import agents as channel_agents, pairing as P

        code = P.request_code("whatsapp", "4479", "Cara")
        self.assertIsNone(P.owner_command("approve this please"))
        self.assertIn("No pending request", P.owner_command("deny ZZZZZZ"))
        self.assertIn("Approved Cara", P.owner_command(f"approve {code}"))

        channel_agents.add_note("whatsapp:4479", "Likes tennis")
        self.assertTrue(channel_agents.agent_dir("whatsapp:4479").exists())
        self.assertTrue(P.revoke("WhatsApp:4479"))
        self.assertFalse(P.is_approved("whatsapp", "4479"))
        self.assertFalse(channel_agents.agent_dir("whatsapp:4479").exists())


class BridgeRoutingTests(_TempState):
    def setUp(self) -> None:
        super().setUp()
        from server.services.channels import bridge as channel_bridge
        channel_bridge._told_owner.clear()
        for name, value in (("channel_owner_ids", "telegram:1"), ("channel_stranger_mode", "auto"),
                            ("luna_variant", "personal")):
            p = mock.patch.object(channel_bridge.settings, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_a_stranger_gets_a_code_and_the_owner_is_told_without_a_model_call(self) -> None:
        from server.services.channels import bridge as channel_bridge, pairing as channel_pairing

        sent = []

        async def fake_send(chat_id, text):
            sent.append((str(chat_id), text))
            return True

        with mock.patch.object(channel_bridge, "send_telegram", side_effect=fake_send), \
                mock.patch.object(channel_bridge.llm, "stream_chat") as stream:
            reply = asyncio.run(channel_bridge.handle_channel_message("discord", "77", "@dan", "hi"))
            again = asyncio.run(channel_bridge.handle_channel_message("discord", "77", "@dan", "hello?"))
        code = channel_pairing.status()["pending"][0]["code"]
        self.assertIn(code, reply)
        self.assertEqual(reply, again)
        stream.assert_not_called()
        self.assertEqual(len(sent), 1)                           # told once per code
        self.assertEqual(sent[0][0], "1")
        self.assertIn(f"approve {code}", sent[0][1])

    def test_owner_approval_then_the_guest_reaches_their_own_agent(self) -> None:
        from server.services.channels import agents as channel_agents, bridge as channel_bridge, pairing as channel_pairing

        code = channel_pairing.request_code("discord", "77", "@dan")
        with mock.patch.object(channel_bridge, "_owner_reply") as full_luna:
            answer = asyncio.run(channel_bridge.handle_channel_message("telegram", "1", "me", f"approve {code}"))
        full_luna.assert_not_called()
        self.assertIn("Approved @dan", answer)

        async def guest_reply(channel, user_id, display, text):
            return f"guest:{channel}:{user_id}:{text}"

        with mock.patch.object(channel_agents, "reply", side_effect=guest_reply), \
                mock.patch.object(channel_bridge, "_owner_reply") as full_luna:
            reply = asyncio.run(channel_bridge.handle_channel_message("discord", "77", "@dan", "what's up"))
        self.assertEqual(reply, "guest:discord:77:what's up")
        full_luna.assert_not_called()


class GuestAgentTests(_TempState):
    def turn(self, content="", calls=()):
        from server.services.llm.tool_calling import AssistantTurn, ToolCall
        return AssistantTurn(content=content, tool_calls=[ToolCall(f"c{i}", n, a) for i, (n, a) in enumerate(calls)])

    def run_reply(self, turns, text="hi", docker=False):
        from server.services.channels import agents as channel_agents
        from server.services.access import sandbox
        seen = []

        async def fake_step(messages, tools, **_k):
            seen.append(([dict(m) for m in messages], [t["function"]["name"] for t in tools or []]))
            return turns.pop(0)

        async def no_docker():
            return docker

        with mock.patch("server.services.llm.tool_calling.chat_step", side_effect=fake_step), \
                mock.patch("server.services.llm.targets.chain", return_value=["a-target"]), \
                mock.patch.object(sandbox, "docker_available", side_effect=no_docker):
            reply = asyncio.run(channel_agents.reply("telegram", "42", "Bob", text))
        return reply, seen

    def test_guest_has_own_notes_and_history_and_only_sandbox_tools(self) -> None:
        from server.services.channels import agents as channel_agents

        reply, seen = self.run_reply([
            self.turn(calls=[("remember", {"note": "Bob is training for a marathon"}),
                             ("message_contact", {"name": "Mum", "text": "hi"})]),
            self.turn("Nice to meet you, Bob."),
        ], text="I'm Bob, training for a marathon")
        self.assertEqual(reply, "Nice to meet you, Bob.")
        system, offered = seen[0][0][0]["content"], seen[0][1]
        self.assertIn("not your owner", system)
        self.assertEqual(offered, ["web_search", "read_page", "remember"])     # no Docker: no run_python
        results = [m["content"] for m in seen[1][0] if m["role"] == "tool"]
        self.assertEqual(results, ["Noted.", "message_contact isn't available here."])
        self.assertIn("marathon", channel_agents.load_notes("telegram:42"))
        self.assertEqual([e["status"] for e in self.audit()], ["ok", "denied"])

        _, seen = self.run_reply([self.turn("Yes, the marathon.")], text="remember me?")
        system, history = seen[0][0][0]["content"], seen[0][0][1:-1]
        self.assertIn("Bob is training for a marathon", system)
        self.assertEqual([m["content"] for m in history],
                         ["I'm Bob, training for a marathon", "Nice to meet you, Bob."])
        self.assertEqual(len(channel_agents.load_history("telegram:42")), 4)

    def test_run_python_is_offered_only_with_docker(self) -> None:
        _, seen = self.run_reply([self.turn("ok")], docker=True)
        self.assertIn("run_python", seen[0][1])

    def test_notes_stay_small(self) -> None:
        from server.services.channels import agents as channel_agents
        for i in range(200):
            channel_agents.add_note("telegram:9", f"fact number {i} " + "x" * 40)
        notes = channel_agents.load_notes("telegram:9")
        self.assertLessEqual(len(notes), channel_agents.MAX_NOTES)
        self.assertIn("fact number 199", notes)


class SandboxTests(unittest.TestCase):
    def test_docker_run_is_locked_down(self) -> None:
        from server.services.access.sandbox import docker_command
        cmd = " ".join(docker_command("python:3.12-alpine"))
        for flag in ("--network none", "--read-only", "--cap-drop ALL", "--memory 256m", "--pids-limit 64",
                     "--security-opt no-new-privileges", "--user 65534:65534", "--rm"):
            self.assertIn(flag, cmd)

    def test_read_page_refuses_private_addresses(self) -> None:
        from server.services.access.sandbox import read_page
        for url in ("http://127.0.0.1:8899/api/memory", "http://localhost/", "http://10.0.0.5/",
                    "http://169.254.169.254/latest/meta-data", "http://[::1]/", "file:///etc/passwd"):
            out = asyncio.run(read_page(url))
            self.assertTrue(out.startswith(("That address isn't", "Only http")), (url, out))

    def test_without_docker_code_is_not_run(self) -> None:
        from server.services.access import sandbox

        async def no():
            return False

        with mock.patch.object(sandbox, "docker_available", side_effect=no), \
                mock.patch("asyncio.create_subprocess_exec") as spawn:
            out = asyncio.run(sandbox.run_python("print(1)"))
        self.assertIn("isn't available", out)
        spawn.assert_not_called()

    def test_a_timed_out_run_removes_its_container(self) -> None:
        # Killing the docker client leaves the container running, so it must be removed by name.
        from server.services.access import sandbox

        async def yes(*_a, **_k):
            return True

        calls: list[tuple[str, ...]] = []

        class Hangs:
            returncode = None

            async def communicate(self, _data):
                await asyncio.sleep(60)

            def kill(self):
                self.returncode = -9

            async def wait(self):
                return self.returncode

        async def spawn(*args, **_k):
            calls.append(args)
            return Hangs()

        async def docker(*args, timeout):
            calls.append(("docker", *args))
            return 0

        with mock.patch.object(sandbox, "docker_available", side_effect=yes), \
                mock.patch.object(sandbox, "_docker", side_effect=docker), \
                mock.patch.object(sandbox.settings, "sandbox_timeout_seconds", 5), \
                mock.patch.object(sandbox.asyncio, "wait_for",
                                  side_effect=lambda aw, timeout: (aw.close(), (_ for _ in ()).throw(asyncio.TimeoutError()))[1]), \
                mock.patch("asyncio.create_subprocess_exec", side_effect=spawn):
            out = asyncio.run(sandbox.run_python("while True: pass"))
        self.assertIn("longer than 5 seconds", out)
        run = next(c for c in calls if "run" in c)
        name = run[run.index("--name") + 1]
        self.assertIn("--pull", run)                                    # the image is pulled before, not during
        self.assertIn(("docker", "rm", "-f", name), calls)


class WhatsAppRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.config import settings
        from server.routers import channels

        app = FastAPI()
        app.include_router(channels.router)
        self.client = TestClient(app)
        for name, value in (("whatsapp_access_token", "EAAG"), ("whatsapp_phone_number_id", "555"),
                            ("whatsapp_app_secret", "app-secret"), ("whatsapp_verify_token", "verify-me")):
            p = mock.patch.object(settings, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.handled, self.sent = [], []

        async def fake_handle(channel, user_id, display, text):
            self.handled.append((channel, user_id, display, text))
            return "reply"

        async def fake_send(to, text):
            self.sent.append((to, text))
            return True

        for name, fake in (("handle_channel_message", fake_handle), ("send_whatsapp", fake_send)):
            p = mock.patch.object(channels, name, side_effect=fake)
            p.start()
            self.addCleanup(p.stop)

    def post(self, body: dict, secret: str = "app-secret"):
        raw = json.dumps(body).encode()
        sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return self.client.post("/api/channels/whatsapp", content=raw,
                                headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})

    def test_verification_echoes_the_challenge_only_with_the_token(self) -> None:
        ok = self.client.get("/api/channels/whatsapp",
                             params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "123"})
        self.assertEqual((ok.status_code, ok.text), (200, "123"))
        bad = self.client.get("/api/channels/whatsapp",
                              params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "123"})
        self.assertEqual(bad.status_code, 401)

    def test_signed_text_messages_are_answered_and_forged_ones_refused(self) -> None:
        body = {"entry": [{"changes": [{"value": {
            "contacts": [{"wa_id": "447900", "profile": {"name": "Cara"}}],
            "messages": [{"from": "447900", "type": "text", "text": {"body": "hello"}},
                         {"from": "447900", "type": "image", "image": {}}],
        }}]}]}
        self.assertEqual(self.post(body, secret="wrong").status_code, 401)
        self.assertEqual(self.handled, [])
        self.assertEqual(self.post(body).status_code, 200)
        self.assertEqual(self.handled, [("whatsapp", "447900", "Cara", "hello")])
        self.assertEqual(self.sent, [("447900", "reply")])

    def test_off_until_configured(self) -> None:
        from server.config import settings
        with mock.patch.object(settings, "whatsapp_app_secret", ""):
            self.assertEqual(self.post({}).status_code, 503)


class SignalTests(unittest.TestCase):
    def test_parse_messages_keeps_text_from_others(self) -> None:
        from server.config import settings
        from server.services.channels.signal_poller import parse_messages
        payload = [
            {"envelope": {"sourceNumber": "+1555", "sourceName": "Ann", "dataMessage": {"message": "hi"}}},
            {"envelope": {"sourceNumber": "+1555", "receiptMessage": {}}},
            {"envelope": {"sourceNumber": "+1999", "dataMessage": {"message": "echo"}}},
        ]
        with mock.patch.object(settings, "signal_number", "+1999"):
            self.assertEqual(parse_messages(payload), [("+1555", "Ann", "hi")])
        self.assertEqual(parse_messages({"error": "x"}), [])


if __name__ == "__main__":
    unittest.main()
