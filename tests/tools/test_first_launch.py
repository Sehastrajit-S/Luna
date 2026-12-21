"""First-launch API tests; downloads and settings files are isolated from the user."""
import importlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient


class FirstLaunchTests(unittest.TestCase):
    def setUp(self):
        self.api = importlib.import_module("server.routers.settings")
        self.store = importlib.import_module("server.services.persistence.settings_store")
        self.temp = tempfile.TemporaryDirectory()
        self.env = Path(self.temp.name) / "luna.env"
        self.env.write_text("# preserve me\n", encoding="utf-8")
        self.stack = mock.patch.multiple(self.store, TOKEN_PATH=Path(self.temp.name) / "token")
        self.stack.start()
        self.addCleanup(self.stack.stop)
        self.addCleanup(self.temp.cleanup)
        for patch in [mock.patch.object(self.store, "_env_files", return_value=(str(self.env),)),
                      mock.patch.object(self.store, "reload_settings"),
                      mock.patch.object(self.api.settings, "llm_provider", "ollama"),
                      mock.patch.object(self.api.settings, "ollama_model", "qwen2.5:3b")]:
            patch.start()
            self.addCleanup(patch.stop)
        app = FastAPI()
        app.include_router(self.api.router)
        self.client = TestClient(app)
        self.headers = {"X-Luna-Token": self.store.local_api_token()}
        self.real_client = httpx.AsyncClient

    def transport(self, handler):
        patch = mock.patch.object(self.api.httpx, "AsyncClient", side_effect=lambda **kwargs:
                                  self.real_client(transport=httpx.MockTransport(handler), **kwargs))
        patch.start()
        self.addCleanup(patch.stop)

    def test_fresh_install_needs_setup(self):
        self.transport(lambda request: httpx.Response(200, json={"models": []}))
        data = self.client.get("/api/settings/setup").json()
        self.assertFalse(data["ready"])
        self.assertTrue(data["ollama_available"])
        self.assertNotIn("key", str(data))

    def test_installed_model_is_ready(self):
        self.transport(lambda request: httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]}))
        self.assertTrue(self.client.get("/api/settings/setup").json()["ready"])

    def test_missing_ollama_is_recoverable(self):
        def offline(request):
            raise httpx.ConnectError("offline", request=request)
        self.transport(offline)
        data = self.client.get("/api/settings/setup").json()
        self.assertFalse(data["ready"])
        self.assertFalse(data["ollama_available"])

    def test_desktop_setup_prepares_its_private_engine_before_pulling(self):
        calls = []

        async def prepare():
            calls.append("engine")
            yield {"model": "Local model engine", "status": "Starting"}

        def pull(request):
            calls.append(json.loads(request.content)["name"])
            return httpx.Response(200, text='{"status":"success"}\n')

        self.transport(pull)
        with mock.patch.object(self.api.local_models, "enabled", return_value=True), \
             mock.patch.object(self.api.local_models, "prepare", side_effect=prepare):
            setup = self.client.get("/api/settings/setup").json()
            self.assertTrue(setup["managed_local_models"])
            self.assertFalse(setup["ollama_available"])
            result = self.client.post("/api/settings/setup/local-model", headers=self.headers)
        self.assertEqual(calls, ["engine", "qwen2.5:3b", "nomic-embed-text"])
        self.assertEqual(json.loads(result.text.splitlines()[-1]), {"done": True})

    def test_download_requires_token(self):
        self.assertEqual(self.client.post("/api/settings/setup/local-model").status_code, 403)

    def test_download_configures_only_after_both_models_finish(self):
        models = []
        def pull(request):
            models.append(json.loads(request.content)["name"])
            return httpx.Response(200, text='{"status":"downloading","completed":1,"total":2}\n{"status":"success"}\n')
        self.transport(pull)
        result = self.client.post("/api/settings/setup/local-model", headers=self.headers)
        events = [json.loads(line) for line in result.text.splitlines()]
        self.assertEqual(models, ["qwen2.5:3b", "nomic-embed-text"])
        self.assertTrue(events[-1]["done"])
        config = self.env.read_text(encoding="utf-8")
        self.assertIn("# preserve me", config)
        self.assertIn("llm_provider=ollama", config)
        self.assertIn("ollama_model=qwen2.5:3b", config)
        self.assertIn("ollama_embed_model=nomic-embed-text", config)

    def test_interrupted_download_does_not_change_configuration(self):
        self.transport(lambda request: httpx.Response(200, text='{"status":"downloading"}\n'))
        result = self.client.post("/api/settings/setup/local-model", headers=self.headers)
        self.assertIn("error", json.loads(result.text.splitlines()[-1]))
        self.assertEqual(self.env.read_text(encoding="utf-8"), "# preserve me\n")

    def test_ollama_error_is_shown_without_configuring(self):
        self.transport(lambda request: httpx.Response(200, text='{"error":"Not enough disk space"}\n'))
        result = self.client.post("/api/settings/setup/local-model", headers=self.headers)
        self.assertIn("Not enough disk space", result.text)
        self.assertEqual(self.env.read_text(encoding="utf-8"), "# preserve me\n")

    def test_all_cloud_providers_can_be_configured_in_settings(self):
        for provider in ("openai", "anthropic", "google", "groq", "mistral", "cohere", "nvidia_nim"):
            response = self.client.put("/api/settings", headers=self.headers,
                                       json={f"{provider}_api_key": "test-key", f"{provider}_model": "test-model"})
            self.assertEqual(response.status_code, 200, response.text)
        response = self.client.put("/api/settings", headers=self.headers,
                                   json={"openai_base_url": "https://example.test/v1"})
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
