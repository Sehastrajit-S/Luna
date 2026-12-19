"""Channel webhooks: every route proves the sender, and is off until its secret is set."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import unittest
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from fastapi import FastAPI
from fastapi.testclient import TestClient


class ChannelRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        from server.config import settings
        from server.routers import channels

        app = FastAPI()
        app.include_router(channels.router)
        self.client = TestClient(app)
        self.settings = settings
        values = {
            "telegram_bot_token": "tg-token", "telegram_webhook_secret": "",
            "slack_bot_token": "xoxb", "slack_signing_secret": "",
            "discord_bot_token": "d", "discord_public_key": "",
            "github_token": "ghp", "github_webhook_secret": "",
            "channel_webhook_secret": "",
        }
        for name, value in values.items():
            p = mock.patch.object(settings, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.handled: list[tuple] = []

        async def fake_handle(channel, user_id, display, text):
            self.handled.append((channel, str(user_id), text))
            return "ok"

        for target in ("handle_channel_message",):
            p = mock.patch.object(channels, target, side_effect=fake_handle)
            p.start()
            self.addCleanup(p.stop)
        for sender in ("send_telegram", "send_slack", "send_discord"):
            p = mock.patch.object(channels, sender, new=mock.AsyncMock(return_value=True))
            p.start()
            self.addCleanup(p.stop)

    TG_UPDATE = {"message": {"text": "hi", "chat": {"id": 5}, "from": {"id": 5, "first_name": "A"}}}

    def test_telegram_needs_the_webhook_secret(self) -> None:
        r = self.client.post("/api/channels/telegram", json=self.TG_UPDATE)
        self.assertEqual(r.status_code, 503)
        self.assertIn("telegram_webhook_secret", r.json()["detail"])
        self.settings.telegram_webhook_secret = "s3cret"
        self.assertEqual(self.client.post("/api/channels/telegram", json=self.TG_UPDATE,
                                          headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"}).status_code, 401)
        self.assertEqual(self.handled, [])
        ok = self.client.post("/api/channels/telegram", json=self.TG_UPDATE,
                              headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.handled, [("telegram", "5", "hi")])

    def test_slack_is_off_without_a_signing_secret_and_checks_signatures(self) -> None:
        body = json.dumps({"type": "event_callback", "event": {"type": "message", "text": "hi", "user": "U1",
                                                              "channel": "C1"}}).encode()
        self.assertEqual(self.client.post("/api/channels/slack", content=body).status_code, 503)
        self.settings.slack_signing_secret = "sign"
        ts = str(int(time.time()))
        good = "v0=" + hmac.new(b"sign", f"v0:{ts}:{body.decode()}".encode(), hashlib.sha256).hexdigest()
        bad = self.client.post("/api/channels/slack", content=body,
                               headers={"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": "v0=00"})
        self.assertEqual(bad.status_code, 401)
        junk_ts = self.client.post("/api/channels/slack", content=body,
                                   headers={"X-Slack-Request-Timestamp": "soon", "X-Slack-Signature": good})
        self.assertEqual(junk_ts.status_code, 401)                       # was a 500 before
        ok = self.client.post("/api/channels/slack", content=body,
                              headers={"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": good})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.handled, [("slack", "U1", "hi")])

    def test_discord_and_github_are_off_without_their_keys(self) -> None:
        self.assertEqual(self.client.post("/api/channels/discord", json={"type": 1}).status_code, 503)
        self.assertEqual(self.client.post("/api/channels/github", json={"zen": "x"},
                                          headers={"X-GitHub-Event": "ping"}).status_code, 503)
        self.settings.github_webhook_secret = "gh"
        body = json.dumps({"zen": "x"}).encode()
        sig = "sha256=" + hmac.new(b"gh", body, hashlib.sha256).hexdigest()
        self.assertEqual(self.client.post("/api/channels/github", content=body,
                                          headers={"X-GitHub-Event": "ping", "X-Hub-Signature-256": "sha256=0"}
                                          ).status_code, 401)
        self.assertEqual(self.client.post("/api/channels/github", content=body,
                                          headers={"X-GitHub-Event": "ping", "X-Hub-Signature-256": sig}
                                          ).status_code, 200)

    def test_generic_webhook_needs_its_secret(self) -> None:
        payload = {"user_id": "1", "text": "hi"}
        self.assertEqual(self.client.post("/api/channels/webhook", json=payload).status_code, 503)
        self.settings.channel_webhook_secret = "hook"
        self.assertEqual(self.client.post("/api/channels/webhook", json=payload,
                                          headers={"X-Luna-Webhook-Secret": "nope"}).status_code, 401)
        ok = self.client.post("/api/channels/webhook", json=payload, headers={"X-Luna-Webhook-Secret": "hook"})
        self.assertEqual(ok.json()["reply"], "ok")


if __name__ == "__main__":
    unittest.main()
