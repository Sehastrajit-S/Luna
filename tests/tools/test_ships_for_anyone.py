"""The app is open source: what ships (server/ and the desktop app) must not carry one person's setup."""
import re
import unittest
from pathlib import Path

from server.config import Settings

ROOT = Path(__file__).resolve().parents[2]
SHIPPED = ("server", "interfaces/desktop/src", "interfaces/desktop/resources", "interfaces/desktop/build")
TEXT = {".py", ".js", ".html", ".css", ".json", ".md", ".yml", ".yaml", ".txt", ".svg"}
# Private network addresses (Tailscale 100.64.0.0/10) and real tailnet names; "my-pc.tailnet.ts.net" is an example.
PRIVATE = re.compile(r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b(?!/)|\btail[0-9a-f]{4,}\.ts\.net\b"
                     r"|[A-Z]:[\\/]+Users[\\/]+(?!you|me|name|user)\w+", re.IGNORECASE)


class ShipsForAnyoneTests(unittest.TestCase):
    def test_no_private_addresses_in_what_ships(self):
        found = []
        for folder in SHIPPED:
            for path in (ROOT / folder).rglob("*"):
                if path.suffix in TEXT and "node_modules" not in path.parts and path.is_file():
                    for n, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                        if PRIVATE.search(line):
                            found.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()[:120]}")
        self.assertEqual(found, [])

    def test_defaults_stay_on_this_computer(self):
        s = Settings(_env_file=None, public_url="", port=8899)
        self.assertEqual(s.public_base_url(), "http://127.0.0.1:8899")
        self.assertEqual(Settings.model_fields["tts_local_url"].default, "http://127.0.0.1:8880")
        self.assertEqual(Settings(_env_file=None, public_url="https://luna.example:8899/").public_base_url(),
                         "https://luna.example:8899")

    def test_a_missing_model_says_what_to_do(self):
        import httpx

        from server.services.agent_loop.loop import _model_error
        self.assertIn("start Ollama", _model_error(httpx.ConnectError("All connection attempts failed")))
        self.assertNotIn("start Ollama", _model_error(ValueError("bad request")))


if __name__ == "__main__":
    unittest.main()
