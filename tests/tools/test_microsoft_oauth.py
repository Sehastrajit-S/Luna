import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse


class MicrosoftOAuthTests(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from server import config
        from server.routers import workspace_integrations

        self.config = config
        self.router_mod = workspace_integrations
        self.dir = tempfile.TemporaryDirectory()
        self.saved = {k: getattr(config.settings, k) for k in config.RUNTIME_SECRET_KEYS}
        self.patches = [
            mock.patch.object(config, "RUNTIME_SECRETS_PATH", Path(self.dir.name) / "runtime_secrets.json"),
            mock.patch.multiple(config.settings, microsoft_workspace_client_id="cid",
                                microsoft_workspace_client_secret="secret", microsoft_workspace_tenant_id="common"),
            mock.patch("server.config.reload_settings"),
            mock.patch.object(workspace_integrations, "record_audit"),
        ]
        for p in self.patches:
            p.start()
        app = FastAPI()
        app.include_router(workspace_integrations.router)
        self.client = TestClient(app)

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        for k, v in self.saved.items():
            setattr(self.config.settings, k, v)
        self.router_mod._MICROSOFT_STATES.clear()
        self.dir.cleanup()

    def _start(self):
        r = self.client.get("/api/integrations/workspace/microsoft/oauth/start", follow_redirects=False)
        self.assertEqual(r.status_code, 307)
        return urlparse(r.headers["location"]), parse_qs(urlparse(r.headers["location"]).query)

    def test_start_redirects_to_microsoft_with_state_and_offline_access(self):
        url, qs = self._start()
        self.assertEqual(url.netloc, "login.microsoftonline.com")
        self.assertEqual(url.path, "/common/oauth2/v2.0/authorize")
        self.assertIn("offline_access", qs["scope"][0])
        self.assertTrue(qs["state"][0])
        self.assertEqual(qs["redirect_uri"][0],
                         "http://127.0.0.1:8899/api/integrations/workspace/microsoft/oauth/callback")

    def test_start_without_app_registration_explains(self):
        with mock.patch.object(self.config.settings, "microsoft_workspace_client_id", ""):
            r = self.client.get("/api/integrations/workspace/microsoft/oauth/start", follow_redirects=False)
        self.assertEqual(r.status_code, 400)
        self.assertIn("Entra ID app registration", r.json()["error"])

    def test_callback_rejects_unknown_state(self):
        r = self.client.get("/api/integrations/workspace/microsoft/oauth/callback?code=x&state=forged")
        self.assertEqual(r.status_code, 400)
        self.assertIn("expired", r.text)

    def test_callback_saves_tokens_on_the_data_volume_and_state_is_single_use(self):
        import httpx
        _, qs = self._start()
        state = qs["state"][0]
        sent = []

        def handler(request):
            sent.append(request)
            return httpx.Response(200, json={"refresh_token": "r1", "access_token": "a1", "expires_in": 3600})

        real = httpx.AsyncClient
        with mock.patch.object(self.router_mod.httpx, "AsyncClient",
                               lambda **kw: real(transport=httpx.MockTransport(handler), **kw)):
            r = self.client.get(f"/api/integrations/workspace/microsoft/oauth/callback?code=abc&state={state}")
            again = self.client.get(f"/api/integrations/workspace/microsoft/oauth/callback?code=abc&state={state}")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Microsoft 365 connected", r.text)
        self.assertEqual(again.status_code, 400)
        self.assertIn(b"code=abc", sent[0].content)
        saved = json.loads(self.config.RUNTIME_SECRETS_PATH.read_text())
        self.assertEqual(saved["microsoft_workspace_refresh_token"], "r1")
        self.assertEqual(self.config.settings.microsoft_workspace_refresh_token, "r1")

    def test_microsoft_error_is_shown_escaped(self):
        r = self.client.get("/api/integrations/workspace/microsoft/oauth/callback"
                            "?error=access_denied&error_description=<script>x</script>")
        self.assertEqual(r.status_code, 400)
        self.assertIn("access_denied", r.text)
        self.assertNotIn("<script>", r.text)


if __name__ == "__main__":
    unittest.main()
