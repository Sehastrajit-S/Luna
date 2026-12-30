"""Verify plugin lifecycle and enforcement with an isolated registry."""

import asyncio
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.routers import plugins
from server.plugins import manager as plugin_manager
from server.plugins import oauth
from server.plugins.definition import PluginError
from server.plugins.gmail import client as gmail
from server.plugins.github import client as github
from server.plugins.spotify.client import SpotifyService
from server.services.workspace_integrations import WorkspaceIntegrationError


class PluginManagerTests(unittest.TestCase):
    def test_github_connection_permissions_and_disconnect(self):
        async def verify(token):
            self.assertEqual(token, "test-secret")
            return "luna-tester"

        plugin = replace(plugin_manager.PLUGINS["github"], verify=verify, legacy_credential=lambda: "")
        api = FastAPI()
        api.include_router(plugins.router)
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(plugin_manager, "DATA_DIR", Path(directory)),
            patch.dict(plugin_manager.PLUGINS, {"github": plugin}),
            patch("server.core.access.token_ok", lambda token: token == "local-test-token"),
            TestClient(api) as client,
        ):
            path = "/api/plugins/github"
            headers = {"X-Luna-Token": "local-test-token"}
            self.assertFalse(client.get("/api/plugins").json()[0]["installed"])
            self.assertEqual(client.put(f"{path}/installation").status_code, 403)
            self.assertEqual(client.put(f"{path}/installation", headers=headers).status_code, 200)
            response = client.put(f"{path}/connection", headers=headers, json={"credential": "test-secret"})
            self.assertEqual(response.json()["account"], "luna-tester")
            self.assertNotIn("test-secret", client.get("/api/plugins").text)
            self.assertIn("Authorization", github._auth_headers())
            with self.assertRaisesRegex(github.GitHubError, "read-only"):
                github._auth_headers(write=True)
            response = client.put(f"{path}/permission", headers=headers, json={"permission": "read_write"})
            self.assertEqual(response.status_code, 200)
            self.assertIn("Authorization", github._auth_headers(write=True))
            disconnected = client.delete(f"{path}/connection", headers=headers).json()
            self.assertTrue(disconnected["installed"])
            self.assertFalse(disconnected["connected"])
            with self.assertRaisesRegex(github.GitHubError, "connect"):
                github._auth_headers()
            self.assertFalse(client.delete(f"{path}/installation", headers=headers).json()["installed"])

    def test_disconnecting_legacy_token_prevents_fallback(self):
        plugin = replace(plugin_manager.PLUGINS["github"], legacy_credential=lambda: "legacy-secret")
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(plugin_manager, "DATA_DIR", Path(directory)),
            patch.dict(plugin_manager.PLUGINS, {"github": plugin}),
        ):
            self.assertEqual(plugin_manager.credential_for("github", write=True), "legacy-secret")
            plugin_manager.disconnect(plugin)
            with self.assertRaisesRegex(github.GitHubError, "connect"):
                github._auth_headers()

    def test_gmail_oauth_permissions_and_stale_callback(self):
        saved = {}
        plugin = replace(plugin_manager.PLUGINS["gmail"], oauth_credentials_present=lambda: bool(saved))
        api = FastAPI()
        api.include_router(plugins.router)
        headers = {"X-Luna-Token": "local-test-token"}
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(plugin_manager, "DATA_DIR", Path(directory)),
            patch.dict(plugin_manager.PLUGINS, {"gmail": plugin}),
            patch("server.core.access.token_ok", lambda token: token == "local-test-token"),
            patch.object(gmail, "_request", new_callable=AsyncMock) as request,
            TestClient(api) as client,
        ):
            path = "/api/plugins/gmail"
            installed = client.put(f"{path}/installation", headers=headers).json()
            self.assertTrue(installed["installed"])
            self.assertTrue(installed["oauth_start"])
            self.assertFalse(installed["connected"])
            self.assertEqual(client.put(f"{path}/connection", headers=headers, json={"credential": "test"}).status_code, 400)
            state = oauth.begin("gmail")
            revision = oauth.consume("gmail", state)
            with self.assertRaises(PluginError):
                oauth.consume("gmail", state)
            plugin_manager.complete_oauth("gmail", revision, lambda: saved.update(configured=True))
            self.assertTrue(next(item for item in client.get("/api/plugins").json() if item["id"] == "gmail")["connected"])
            request.return_value = {"messages": []}
            asyncio.run(gmail.gmail_request("search_messages", {}))
            with self.assertRaisesRegex(WorkspaceIntegrationError, "read-only"):
                asyncio.run(gmail.gmail_request("send_message", {"to": "recipient@example.com"}))
            request.assert_awaited_once()
            self.assertEqual(client.put(f"{path}/permission", headers=headers, json={"permission": "read_write"}).status_code, 200)
            asyncio.run(gmail.gmail_request("send_message", {"to": "recipient@example.com"}))
            self.assertEqual(request.await_args.args[0], "POST")
            revision = oauth.consume("gmail", oauth.begin("gmail"))
            self.assertFalse(client.delete(f"{path}/connection", headers=headers).json()["connected"])
            persist = Mock()
            with self.assertRaisesRegex(PluginError, "changed"):
                plugin_manager.complete_oauth("gmail", revision, persist)
            persist.assert_not_called()
            with self.assertRaisesRegex(WorkspaceIntegrationError, "connect"):
                asyncio.run(gmail.gmail_request("search_messages", {}, token="explicit-token"))

    def test_spotify_preserves_legacy_playback_and_disables_cached_reads(self):
        plugin = replace(plugin_manager.PLUGINS["spotify"], oauth_credentials_present=lambda: True)
        service = SpotifyService.__new__(SpotifyService)
        service._ready = True
        service._oauth = Mock()
        service._oauth.get_cached_token.return_value = {"access_token": "test-token"}
        service._oauth.is_token_expired.return_value = False
        service._fetch_current = Mock(return_value={"title": "Test track"})
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(plugin_manager, "DATA_DIR", Path(directory)),
            patch.dict(plugin_manager.PLUGINS, {"spotify": plugin}),
        ):
            self.assertEqual(service.get_current(), {"title": "Test track"})
            self.assertTrue(service._get_token(write=True))
            plugin_manager.set_permission(plugin, "read_only")
            self.assertIsNone(service._get_token(write=True))
            self.assertTrue(service.is_connected)
            plugin_manager.disconnect(plugin, uninstall=True)
            plugin_manager.install(plugin)
            self.assertIsNone(service.cached_playback())
            self.assertIsNone(service.get_current())
            self.assertFalse(service.is_connected)
            service._fetch_current.assert_called_once()
