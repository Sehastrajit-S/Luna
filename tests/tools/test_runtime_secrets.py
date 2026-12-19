import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class RuntimeSecretTests(unittest.TestCase):
    def setUp(self):
        from server import config
        self.config = config
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "runtime_secrets.json"
        self.saved = {k: getattr(config.settings, k) for k in config.RUNTIME_SECRET_KEYS}
        self.patch = mock.patch.object(config, "RUNTIME_SECRETS_PATH", self.path)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        for k, v in self.saved.items():
            setattr(self.config.settings, k, v)
        self.dir.cleanup()

    def test_saved_token_beats_stale_environment_variable_after_reload(self):
        with mock.patch.dict(os.environ, {"GOOGLE_WORKSPACE_REFRESH_TOKEN": "old-revoked"}):
            self.config.reload_settings()
            self.assertEqual(self.config.settings.google_workspace_refresh_token, "old-revoked")

            self.config.save_runtime_secret("google_workspace_refresh_token", "fresh")
            self.assertEqual(self.config.settings.google_workspace_refresh_token, "fresh")

            self.config.reload_settings()                      # what the OAuth callback does next
            self.assertEqual(self.config.settings.google_workspace_refresh_token, "fresh")
        self.assertEqual(json.loads(self.path.read_text())["google_workspace_refresh_token"], "fresh")

    def test_only_oauth_token_keys_are_accepted_or_applied(self):
        with self.assertRaises(ValueError):
            self.config.save_runtime_secret("github_token", "x")
        self.path.write_text(json.dumps({"github_token": "sneaky", "google_workspace_access_token": "a"}))
        before = self.config.settings.github_token
        self.config.reload_settings()
        self.assertEqual(self.config.settings.github_token, before)
        self.assertEqual(self.config.settings.google_workspace_access_token, "a")

    def test_missing_or_corrupt_file_is_ignored(self):
        self.path.write_text("{not json")
        self.config.reload_settings()                          # no exception
        self.path.unlink()
        self.config.reload_settings()


if __name__ == "__main__":
    unittest.main()
