"""Verify shared app import through the real renderer and app API."""

import io
import socket
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import sync_playwright

from server.apps import builder as app_builder
from server.apps import registry as app_registry
from server.routers import apps

RENDERER = Path(__file__).resolve().parents[2] / "interfaces" / "desktop" / "src" / "renderer"


class AppImportTests(unittest.TestCase):
    def test_import_runs_on_a_second_device_and_can_be_removed(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(app_registry, "DATA_DIR", Path(directory)):
            api = FastAPI()
            api.include_router(apps.router)
            api.mount("/", StaticFiles(directory=RENDERER, html=True))
            server = uvicorn.Server(uvicorn.Config(api, log_level="error"))
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen()
                base = f"http://127.0.0.1:{listener.getsockname()[1]}"
                thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
                thread.start()
                try:
                    self.verify_devices(base)
                finally:
                    server.should_exit = True
                    thread.join(timeout=10)

    def verify_devices(self, base):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            desktop = browser.new_page(viewport={"width": 1280, "height": 800})
            phone = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            for page in (desktop, phone):
                page.set_default_timeout(8000)
                page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
            self.open_apps(desktop, base)
            sidebar_apps = desktop.locator("#view-apps")
            built_in_names = sidebar_apps.locator(".apps-built-in .app-tile-name").all_text_contents()
            self.assertNotIn("Voice", built_in_names)
            self.assertNotIn("Library", built_in_names)
            self.assertNotIn("Visual intelligence", built_in_names)
            desktop.get_by_role("button", name="Visual Intelligence", exact=True).wait_for()
            search = sidebar_apps.get_by_role("searchbox", name="Search apps")
            search.fill("monthly limits")
            sidebar_apps.get_by_role("button", name="Budget", exact=True).wait_for()
            sidebar_apps.get_by_role("button", name="Tasks", exact=True).wait_for(state="hidden")
            search.fill("no-app-like-this")
            sidebar_apps.get_by_text("No apps match your search.").wait_for()
            search.clear()
            sidebar_apps.get_by_role("button", name="Systems", exact=True).click()
            sidebar_apps.locator(".jx-sheet .jx-title").get_by_text("Systems").wait_for()
            sidebar_apps.locator(".jx-sheet").get_by_role("button", name="Back", exact=True).click()
            sidebar_apps.locator(".jx-sheet").wait_for(state="hidden")
            sidebar_apps.get_by_text("+ Add app", exact=True).click()
            with desktop.expect_download() as template_download:
                sidebar_apps.get_by_role("button", name="Download app template", exact=True).click()
            self.assertEqual(template_download.value.suggested_filename, "luna-app-template.zip")
            with zipfile.ZipFile(template_download.value.path()) as starter:
                self.assertIn(b"describe the app I want", starter.read("README.md"))
                self.assertIn(b"My New App", starter.read("app.json"))
            phone.goto(base, wait_until="domcontentloaded")
            template = desktop.request.get(f"{base}/api/apps/template").body()
            with zipfile.ZipFile(io.BytesIO(template)) as package:
                self.assertIn("Claude Code", package.read("README.md").decode())

            payload = {"name": "study-timer.luna-app.zip", "mimeType": "application/zip", "buffer": template}
            desktop.locator('#view-apps input[type="file"]').set_input_files(payload)
            desktop.get_by_text("Study Timer is available on this Luna server.").wait_for()
            desktop.goto(f"{base}/?view=apps", wait_until="domcontentloaded")
            desktop.locator("#view-apps").get_by_role("button", name="Study Timer", exact=True).wait_for()
            search.fill("focus timer")
            desktop.locator("#view-apps").get_by_role("button", name="Study Timer", exact=True).wait_for()
            sidebar_apps.get_by_role("button", name="Budget", exact=True).wait_for(state="hidden")
            search.clear()
            duplicate = desktop.request.post(
                f"{base}/api/apps/import", data=template, headers={"Content-Type": "application/zip"}
            )
            self.assertEqual(duplicate.status, 409)

            phone.evaluate("""() => {
                const voice = document.getElementById('voice-only')
                voice.hidden = false
                document.body.classList.add('voice-only-open')
                voice.querySelector('.vop-dots [data-p="right"]').click()
            }""")
            voice_apps = phone.locator(".vop-right")
            self.assertEqual(voice_apps.locator(".apps-built-in").count(), 0)
            self.assertEqual(voice_apps.get_by_role("heading", name="Apps", exact=True).count(), 0)
            voice_apps.get_by_role("heading", name="My apps", exact=True).wait_for()
            self.assertEqual(voice_apps.get_by_role("searchbox").count(), 0)
            voice_apps.get_by_role("button", name="Study Timer", exact=True).wait_for()
            columns = voice_apps.locator(".custom-apps .app-grid").evaluate(
                "(grid) => getComputedStyle(grid).gridTemplateColumns.split(' ').length"
            )
            self.assertEqual(columns, 4)
            voice_apps.get_by_text("+ Add app", exact=True).click()
            voice_apps.get_by_role("button", name="Create App", exact=True).wait_for()
            voice_apps.get_by_role("button", name="Import app ZIP", exact=True).wait_for()
            voice_apps.get_by_text("+ Add app", exact=True).click()
            voice_apps.get_by_role("button", name="Study Timer", exact=True).click()
            timer = phone.frame_locator('iframe[title="Study Timer"]')
            timer.get_by_role("button", name="Start", exact=True).click()
            timer.get_by_role("button", name="Pause", exact=True).click()
            timer.get_by_role("button", name="Resume", exact=True).wait_for()
            self.assertEqual(phone.locator('iframe[title="Study Timer"]').get_attribute("sandbox"), "allow-scripts")
            phone.get_by_role("button", name="Close", exact=True).click()
            phone.get_by_role("button", name="Remove Study Timer").click()
            with phone.expect_response(lambda response: response.request.method == "DELETE", timeout=8000) as removed:
                phone.get_by_role("button", name="Remove from server").click()
            self.assertEqual(removed.value.status, 204)
            phone.get_by_role("button", name="Remove Study Timer").wait_for(state="detached")
            self.assertEqual(desktop.request.get(f"{base}/api/apps").json(), [])

            async def model_reply(messages, *_args, **_kwargs):
                self.assertEqual(messages[0]["content"], "Make a counter")
                yield '<html><head><title>Desk Counter</title></head><body>'
                yield ('<button onclick="this.textContent=Number(this.textContent)+1">'
                       '0</button></body></html>')

            with patch.object(app_builder.ollama, "stream_chat", model_reply):
                desktop.bring_to_front()
                sidebar_apps.get_by_text("+ Add app", exact=True).click()
                sidebar_apps.get_by_role("button", name="Create App", exact=True).click()
                desktop.get_by_label("What should your app do?").fill("Make a counter")
                with desktop.expect_response("**/api/apps/draft", timeout=8000) as generated:
                    desktop.get_by_role("button", name="Generate preview").click()
                self.assertEqual(generated.value.status, 200, generated.value.text())
                draft = desktop.frame_locator('iframe[title="Desk Counter"]')
                draft.get_by_role("button", name="0", exact=True).click()
                draft.get_by_role("button", name="1", exact=True).wait_for()
                self.assertEqual(desktop.request.get(f"{base}/api/apps").json(), [])
                with desktop.expect_response(
                    lambda response: response.url == f"{base}/api/apps" and response.request.method == "POST",
                    timeout=8000,
                ) as saved:
                    desktop.get_by_role("button", name="Save to My apps").click()
                self.assertEqual(saved.value.status, 201, saved.value.text())
                desktop.get_by_role("dialog", name="Create App").wait_for(state="hidden")
                desktop.locator("#view-apps").get_by_role("button", name="Desk Counter", exact=True).wait_for()
                phone.goto(f"{base}/?view=apps", wait_until="domcontentloaded")
                phone.locator("#view-apps").get_by_role("button", name="Desk Counter", exact=True).click()
                phone.frame_locator('iframe[title="Desk Counter"]').get_by_role("button", name="0", exact=True).wait_for()
            browser.close()

    @staticmethod
    def open_apps(page, base):
        page.goto(base, wait_until="domcontentloaded")
        page.locator('[data-rail="apps"]').click()
        page.locator("#view-apps").get_by_text("+ Add app", exact=True).wait_for()
