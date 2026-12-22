"""Exercise the real renderer in Chromium with isolated, simulated model services."""
import functools
import json
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


class FirstLaunchUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(ROOT)))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.context = self.browser.new_context(viewport={"width": 1280, "height": 800})
        self.page = self.context.new_page()
        self.page.set_default_timeout(10000)
        self.state = {"ready": False, "ollama_available": True, "provider": "ollama"}
        self.error = False
        self.saved = []
        self.page.add_init_script("""window.electronAPI = {
          apiBase: location.origin, isWeb: true, getLocalToken: async () => 'test-token',
          openUrl: url => { window.openedSetupUrl = url }
        };""")
        self.page.route("**/api/**", self.api)

    def tearDown(self):
        self.context.close()

    def api(self, route):
        path = route.request.url.split("/api/", 1)[1].split("?", 1)[0]
        if path == "settings/setup":
            data = self.state
        elif path == "settings/setup/local-model":
            self.assertEqual(route.request.headers.get("x-luna-token"), "test-token")
            events = [{"error": "Download interrupted. Please try again."}] if self.error else [
                {"model": "qwen2.5:3b", "status": "downloading", "completed": 1, "total": 2}, {"done": True}]
            if not self.error:
                self.state["ready"] = True
            route.fulfill(status=200, content_type="application/x-ndjson",
                          body="".join(json.dumps(item) + "\n" for item in events))
            return
        elif path == "settings":
            if route.request.method == "PUT":
                self.saved.append(route.request.post_data_json)
                data = {"updated": list(self.saved[-1]), "restart_required": []}
            else:
                data = {"fields": [
                    {"key": "llm_provider", "label": "AI provider", "section": "AI model", "type": "select",
                     "options": ["ollama", "google", "anthropic"], "value": "ollama"},
                    {"key": "ollama_model", "label": "Chat model (Ollama)", "section": "AI model", "type": "select",
                     "options": ["qwen2.5:3b"], "value": "qwen2.5:3b"},
                    {"key": "anthropic_api_key", "label": "Anthropic API key", "section": "AI model", "type": "secret",
                     "value": "", "is_set": False},
                    {"key": "google_api_key", "label": "Google API key", "section": "AI model", "type": "secret",
                     "value": "", "is_set": False},
                    {"key": "github_token", "label": "GitHub token", "section": "Integrations", "type": "secret",
                     "value": "", "is_set": False},
                ]}
        elif path in ("conversations", "skills", "models", "library"):
            data = []
        else:
            data = {}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    def visit(self):
        self.page.goto(f"{self.base}/interfaces/desktop/src/renderer/index.html")

    def test_local_download_closes_setup_and_persists_across_launches(self):
        self.visit()
        self.page.get_by_role("dialog", name="Welcome to Luna").wait_for()
        screenshot = ROOT / ".tmp" / "first-launch-ui.png"
        screenshot.parent.mkdir(exist_ok=True)
        self.page.screenshot(path=str(screenshot))
        self.page.get_by_role("button", name="Download local model (about 2 GB)", exact=True).click()
        self.page.get_by_role("dialog", name="Welcome to Luna").wait_for(state="detached")
        self.page.get_by_placeholder("Message Luna...").wait_for()
        self.page.reload()
        self.page.wait_for_load_state("networkidle")
        self.assertEqual(self.page.get_by_role("dialog", name="Welcome to Luna").count(), 0)

    def test_download_failure_can_be_retried_without_commands(self):
        self.error = True
        self.visit()
        button = self.page.get_by_role("button", name="Download local model (about 2 GB)", exact=True)
        button.click()
        self.page.get_by_text("Download interrupted. Please try again.", exact=True).wait_for()
        self.assertTrue(button.is_enabled())
        self.error = False
        button.click()
        self.page.get_by_role("dialog", name="Welcome to Luna").wait_for(state="detached")

    def test_desktop_setup_uses_its_own_engine_and_opens_chat(self):
        self.state.update(ollama_available=False, managed_local_models=True)
        self.visit()
        self.page.get_by_role("button", name="Set up local chat", exact=True).click()
        self.page.get_by_placeholder("Message Luna...").wait_for()
        self.assertEqual(self.page.get_by_role("button", name="Get Ollama", exact=True).count(), 0)

    def test_missing_ollama_has_download_link_and_recheck(self):
        self.state["ollama_available"] = False
        self.visit()
        self.page.get_by_role("button", name="Get Ollama", exact=True).click()
        self.assertEqual(self.page.evaluate("window.openedSetupUrl"), "https://ollama.com/download")
        self.state["ollama_available"] = True
        self.page.get_by_role("button", name="Check for Ollama again", exact=True).click()
        self.page.get_by_role("button", name="Download local model (about 2 GB)", exact=True).wait_for()

    def test_cloud_provider_and_key_can_be_saved_in_app(self):
        self.visit()
        self.page.get_by_role("button", name="Use a cloud provider", exact=True).click()
        provider = self.page.get_by_label("AI provider", exact=True)
        self.page.locator("#setting-ollama_model").wait_for()
        self.page.locator("#setting-google_api_key").wait_for(state="hidden")
        provider.select_option("anthropic")
        self.page.locator("#setting-anthropic_api_key").fill("unsaved-other-provider")
        provider.select_option("google")
        self.page.locator("#setting-anthropic_api_key").wait_for(state="hidden")
        self.page.locator("#setting-ollama_model").wait_for(state="hidden")
        self.page.locator("#setting-google_api_key").fill("test-ui-key")
        self.page.locator("#settings-save").click()
        self.page.locator("#settings-status").get_by_text("Saved.", exact=True).wait_for()
        self.assertEqual(self.saved, [{"llm_provider": "google", "google_api_key": "test-ui-key"}])

    def test_github_plugin_install_connect_and_permissions(self):
        plugin = {
            "id": "github", "name": "GitHub", "description": "GitHub repositories and issues.",
            "credential_label": "Personal access token", "credential_help": "Choose repositories.",
            "credential_url": "https://github.com/settings/personal-access-tokens",
            "installed": False, "connected": False, "account": "", "permission": "read_only",
        }

        def plugins_api(route):
            request = route.request
            action = request.url.rsplit("/", 1)[-1]
            if request.method != "GET":
                self.assertEqual(request.headers.get("x-luna-token"), "test-token")
            if action == "installation" and request.method == "PUT":
                plugin["installed"] = True
            elif action == "connection" and request.method == "PUT":
                self.assertEqual(request.post_data_json, {"credential": "fake-token"})
                plugin.update(connected=True, account="test-account")
            elif action == "permission":
                plugin["permission"] = request.post_data_json["permission"]
            elif action == "connection" and request.method == "DELETE":
                plugin.update(connected=False, account="", permission="read_only")
            route.fulfill(json=[plugin] if request.method == "GET" else plugin)

        self.page.route("**/api/plugins**", plugins_api)
        self.page.route("**/api/plugins/**", plugins_api)
        self.visit()
        self.page.get_by_role("button", name="Use a cloud provider", exact=True).click()
        catalog = self.page.locator(".plugin-catalog")
        catalog.get_by_role("button", name="Install", exact=True).click()
        catalog.get_by_label("Personal access token").fill("fake-token")
        catalog.get_by_role("button", name="Connect", exact=True).click()
        catalog.get_by_text("Connected as test-account").wait_for()
        catalog.get_by_label("Permissions", exact=True).select_option("read_write")
        self.page.get_by_text("Permissions saved.", exact=True).wait_for()
        self.assertEqual(plugin["permission"], "read_write")
        catalog.get_by_role("button", name="Disconnect", exact=True).click()
        catalog.get_by_label("Personal access token").wait_for()
        self.assertEqual(catalog.get_by_label("Permissions", exact=True).input_value(), "read_only")


if __name__ == "__main__":
    unittest.main(verbosity=2)
