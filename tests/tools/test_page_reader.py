"""Web pages opened beside the conversation (server/services/browser/page_reader.py)."""
import asyncio
import unittest
from unittest import mock

import httpx

from tests.tools import _bootstrap  # noqa: F401

from server.services.browser import page_reader as pr

ARTICLE = """<html><head><title>T</title><meta property="og:title" content="Moon base opens &amp; more">
<meta property="og:site_name" content="Daily"><meta property="og:image" content="/a.jpg">
<meta name="description" content="The first crew has moved into the new moon base after ten years of work."></head><body><nav><p>%s</p></nav>
<article><h2>Arrival</h2><p>%s</p><p>Subscribe to our newsletter for more stories like this one today.</p><p>%s</p></article></body></html>""" % (
    "Menu text that is long enough to be a paragraph of its own.", "The crew landed on Monday and found everything working. " * 4, "Supplies follow in March, the agency said. " * 6)


class RequestTests(unittest.TestCase):
    def test_what_counts_as_asking_for_a_page(self) -> None:
        for text, want in {
            "pull up the wikipedia page on black holes": {"wiki": "black holes"},
            "open bbc.com": {"url": "https://bbc.com"},
            "Open this story: https://example.com/a-b": {"url": "https://example.com/a-b"},
            "pull up the article about the Artemis launch": {"search": "the Artemis launch"},
        }.items():
            self.assertEqual(pr.request(text), want, text)

    def test_leaves_the_rest_alone(self) -> None:
        for text in ("open spotify", "open github.com in chrome", "open youtube.com", "show me the latest AI news", "show me my calendar",
                     "what does it say about cost"):
            self.assertIsNone(pr.request(text), text)

    def test_a_website_by_name_is_the_official_one(self) -> None:
        self.assertEqual(pr.request("Can you open up the website of Open AI?"), {"site": "Open AI"})
        self.assertEqual(pr.request("Oh no, I want their official website."), {"site": ""})
        self.assertIsNone(pr.request("open my website"))
        found = ["https://en.wikipedia.org/wiki/OpenAI", "https://openaidemo.example.com/", "https://openai.com/about/"]
        self.assertEqual(pr._official("Open AI", found), "https://openai.com/")
        self.assertEqual(pr._official("Massachusetts Institute of Technology", ["https://www.usnews.com/x", "https://www.mit.edu/about"]), "https://www.mit.edu/")
        self.assertIsNone(pr._official("Hip Hop Tamizha", ["https://tamil-unity.com/"]))

    def test_the_live_browser_cannot_reach_this_network(self) -> None:
        from server.services.browser.site_view import _public_address
        for host in ("127.0.0.1", "localhost", "192.168.1.1", "100.64.0.1", "169.254.169.254", "::1"):
            self.assertIsNone(_public_address(host, 80), host)


class ReadingTests(unittest.TestCase):
    def _open(self, handler, url="https://news.example/x"):
        async def go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                return await pr.open_page(url, client)
        return asyncio.run(go())

    def test_reads_the_article_and_nothing_else(self) -> None:
        with mock.patch("server.services.access.sandbox._public_host", return_value=True):
            page = self._open(lambda r: httpx.Response(200, headers={"content-type": "text/html"}, text=ARTICLE))
        self.assertEqual((page.title, page.site, page.image), ("Moon base opens & more", "Daily", "https://news.example/a.jpg"))
        self.assertNotIn("Menu text", page.text)
        self.assertNotIn("newsletter", page.text)
        self.assertTrue(pr.opening(page).startswith("The first crew has moved"))

    def test_private_addresses_are_refused_even_after_a_redirect(self) -> None:
        with self.assertRaises(pr.PageError):
            self._open(lambda r: httpx.Response(200, text=ARTICLE), "http://127.0.0.1:8899/")

        def redirect(request):
            return httpx.Response(302, headers={"location": "http://192.168.1.1/"})
        with mock.patch("server.services.access.sandbox._public_host", side_effect=lambda h: h == "news.example"), self.assertRaises(pr.PageError):
            self._open(redirect)

    def test_a_refusal_is_said_plainly(self) -> None:
        with mock.patch("server.services.access.sandbox._public_host", return_value=True), self.assertRaises(pr.PageError) as e:
            self._open(lambda r: httpx.Response(403))
        self.assertIn("doesn't let me read", str(e.exception))

    def test_page_text_reaches_the_model_once(self) -> None:
        from server.services.conversation.response_formatter import strip_page
        page = pr.Page(url="https://a.example/", title="A", site="a", blocks=[{"kind": "p", "text": "long --> text " * 10}])
        kept = strip_page(pr.answer(page))
        self.assertNotIn("luna-widget", kept)
        self.assertIn("luna-speak", kept)


if __name__ == "__main__":
    unittest.main()
