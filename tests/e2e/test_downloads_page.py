"""Browser checks for the built download page; release data is isolated."""
import json
import os
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("LUNA_DOCS_TEST_URL", "http://127.0.0.1:4317")
ROOT = Path(__file__).resolve().parents[2]
API = "https://api.github.com/repos/Sehastrajit-S/Luna/releases/latest"
FILES = ["Luna-Setup-0.3.0.exe", "Luna-0.3.0-macos-arm64.dmg", "Luna-0.3.0-macos-x64.dmg",
         "Luna-0.3.0-linux-x64.AppImage", "Luna-0.3.0-linux-arm64.AppImage", "Luna-0.3.0-android.apk"]
RELEASE = {"tag_name": "v0.3.0", "assets": [
    {"name": name, "size": 120_000_000,
     "browser_download_url": f"https://github.com/Sehastrajit-S/Luna/releases/download/v0.3.0/{name}"}
    for name in FILES]}


class DownloadsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.context = self.browser.new_context(viewport={"width": 1440, "height": 1100},
                                               permissions=["clipboard-read", "clipboard-write"])
        self.page = self.context.new_page()
        self.page.set_default_timeout(10000)
        self.page.route(API, lambda route: route.fulfill(json=RELEASE))

    def tearDown(self):
        self.context.close()

    def visit(self):
        self.page.goto(f"{BASE}/downloads?platform=windows")
        self.page.get_by_role("link", name="Download for Windows", exact=True).wait_for()

    def test_installer_and_terminal_are_alternatives(self):
        self.visit()
        self.assertIn("Luna-Setup-0.3.0.exe", self.page.get_by_role("link", name="Download for Windows").get_attribute("href"))
        self.assertEqual(self.page.locator(".dl-command").count(), 0)
        self.page.get_by_role("button", name="Terminal command", exact=True).click()
        self.assertEqual(self.page.get_by_role("link", name="Download for Windows").count(), 0)
        command = self.page.locator(".dl-command code").inner_text()
        self.assertEqual(command, "irm https://www.luna-ai-engine.com/install.ps1 | iex")
        self.page.get_by_role("button", name="Copy command", exact=True).click()
        self.page.get_by_text("Command copied to clipboard.", exact=True).wait_for()
        self.assertEqual(self.page.evaluate("navigator.clipboard.readText()"), command)

    def test_platform_and_architecture_choose_actual_release_files(self):
        self.visit()
        self.page.get_by_role("button", name="macOS", exact=True).click()
        link = self.page.get_by_role("link", name="Download for macOS", exact=True)
        self.assertIn("macos-arm64.dmg", link.get_attribute("href"))
        self.page.get_by_label("Mac chip").select_option("x64")
        self.assertIn("macos-x64.dmg", link.get_attribute("href"))
        self.page.get_by_role("button", name="Linux", exact=True).click()
        link = self.page.get_by_role("link", name="Download for Linux", exact=True)
        self.assertIn("linux-x64.AppImage", link.get_attribute("href"))
        self.page.get_by_label("Architecture").select_option("arm64")
        self.assertIn("linux-arm64.AppImage", link.get_attribute("href"))
        self.page.get_by_role("button", name="Android", exact=True).click()
        self.assertIn("android.apk", self.page.get_by_role("link", name="Download for Android").get_attribute("href"))
        self.assertEqual(self.page.get_by_role("button", name="Terminal command").count(), 0)
        self.page.get_by_role("button", name="iPhone / iPad", exact=True).click()
        self.page.get_by_role("link", name="Connect your iPhone or iPad").wait_for()
        self.assertEqual(self.page.get_by_role("button", name="Download installer").count(), 0)

    def test_release_failure_has_honest_fallback(self):
        self.page.unroute(API)
        self.page.route(API, lambda route: route.fulfill(status=503, body="unavailable"))
        self.page.goto(f"{BASE}/downloads?platform=windows")
        self.page.get_by_role("link", name="View releases on GitHub", exact=True).wait_for()
        self.assertEqual(self.page.get_by_role("link", name="Download for Windows").count(), 0)

    def test_download_ctas_and_navigation_order(self):
        for route in ("/", "/workflow", "/downloads"):
            self.page.goto(BASE + route)
            self.assertEqual(self.page.locator(".site-nav-brand img").get_attribute("src"), "/images/icon-512.png")
            nav = self.page.locator(".site-nav-links")
            links = nav.locator("a")
            self.assertEqual(links.nth(links.count() - 2).inner_text().strip(), "Docs")
            self.assertEqual(links.last.inner_text().strip(), "Downloads")
            self.assertEqual(nav.get_by_role("link", name="Docs", exact=True).get_attribute("class"), "site-nav-link")
        self.page.goto(BASE)
        for cta in self.page.get_by_role("link", name="Download Luna free", exact=True).all():
            self.assertEqual(cta.get_attribute("href"), "/downloads")
        self.assertEqual(self.page.get_by_text("Or install from a terminal", exact=True).count(), 0)

    def test_desktop_and_phone_layout(self):
        self.visit()
        scratch = ROOT / ".tmp"
        scratch.mkdir(exist_ok=True)
        self.page.screenshot(path=str(scratch / "downloads-desktop.png"), full_page=True)
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.get_by_role("button", name="Terminal command", exact=True).click()
        self.assertTrue(self.page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        self.page.screenshot(path=str(scratch / "downloads-mobile.png"), full_page=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
