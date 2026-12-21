"""News on any topic ("latest AI news"), live TV news, the devices widget, and readable paragraphs."""
import asyncio
import json
import re
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest import mock
from zoneinfo import ZoneInfo

import httpx

from tests.tools import _bootstrap  # noqa: F401

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.apps.news import feed as news_feed
from server.services.perception import known_devices
from server.apps.news.feed import live_request, news_category_request, topic_request

NOW = datetime.now(timezone.utc)


def bing(when: datetime) -> str:
    """As Bing writes it: Pacific time, labelled GMT."""
    return format_datetime(when.astimezone(ZoneInfo("America/Los_Angeles")).replace(tzinfo=timezone.utc))


def item(title: str, days: float, n: int) -> str:
    return (f"<item><title>{title}</title><link>http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fpaper.com%2f{n}&amp;c=1</link>"
            f"<description>About it.</description><pubDate>{bing(NOW - timedelta(days=days))}</pubDate>"
            f"<News:Source>Paper</News:Source><News:Image>http://www.bing.com/th?id=I{n}&amp;pid=News</News:Image></item>")


RSS = ('<rss xmlns:News="https://www.bing.com/news/search"><channel>' + item("New AI model released", 0.1, 1) + item("Repair of the pier begins", 0.2, 2)
       + item("AI chips in short supply", 1, 3) + item("AI in the old days", 40, 4) + "</channel></rss>")


class RequestTests(unittest.TestCase):
    def test_topics(self) -> None:
        for text, topic in {"latest AI news": "AI", "can i get the latest AI news": "AI", "news about Tesla": "Tesla", "live AI news": "AI",
                            "give me news on the Fed rate decision": "Fed rate decision", "Luna, show me SpaceX news today": "SpaceX"}.items():
            self.assertEqual(topic_request(text), topic, text)

    def test_the_rest_is_left_alone(self) -> None:
        for text in ("news", "what's the news today?", "tech news", "sports news", "good news", "is there any good news in my inbox", "i have some news",
                     "send the AI news to Sam", "summarize this news article for me please", "how did the news about Tesla affect the stock", "BBC news"):
            self.assertIsNone(topic_request(text), text)
        self.assertEqual(news_category_request("tech news"), "tech")

    def test_live(self) -> None:
        for text, channel in {"live news": "abc", "pull up the live news": "abc", "watch live news": "abc", "sky news live": "sky",
                              "live news on al jazeera": "aljazeera"}.items():
            self.assertEqual(live_request(text), channel, text)
        for text in ("latest news", "news about live music", "live AI news", "what's the news"):
            self.assertIsNone(live_request(text), text)


class TopicFeedTests(unittest.TestCase):
    def setUp(self) -> None:
        news_feed._cache.clear()

    def get(self, handler, **kw):
        async def go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                return await news_feed.get_topic("AI", client=client, **kw)
        return asyncio.run(go())

    def test_recent_relevant_and_linked_to_the_publisher(self) -> None:
        stories = self.get(lambda r: httpx.Response(200, text=RSS))
        self.assertEqual([s.title for s in stories], ["New AI model released", "AI chips in short supply"])     # no old one, no "Repair", no repeats
        self.assertEqual((stories[0].link, stories[0].source), ("https://paper.com/1", "Paper"))
        self.assertIn(news_feed.ago(stories[0].published), ("2h ago", "1h ago"))
        self.assertTrue(stories[0].image.startswith("https://"))

    def test_nothing_on_the_topic_is_not_other_news(self) -> None:
        other = '<rss xmlns:News="x"><channel>' + item("Pier repaired", 0.1, 9) + "</channel></rss>"
        self.assertEqual(self.get(lambda r: httpx.Response(200, text=other)), [])

    def test_source_down_keeps_the_last_good_set(self) -> None:
        self.assertEqual(self.get(lambda r: httpx.Response(503)), [])
        self.assertIn("couldn't find any recent news on AI", news_feed.render_answer("", [], category=news_feed.topic_category("ai")))
        self.get(lambda r: httpx.Response(200, text=RSS))
        self.assertEqual(len(self.get(lambda r: httpx.Response(503), refresh=True)), 2)

    def test_widget_refreshes_the_same_topic(self) -> None:
        from server.apps.deskspace import router as deskspace
        from server.apps.news import router as news
        app = FastAPI()
        app.include_router(news.router)
        app.include_router(deskspace.router)
        with mock.patch.object(news_feed, "get_topic", mock.AsyncMock(return_value=[])) as got, TestClient(app) as client:
            data = client.get("/api/news", params={"category": "topic:AI"}).json()
            self.assertEqual((data["category"], data["label"], got.await_args.args[0]), ("topic:AI", "AI", "AI"))
            self.assertIn("embed/abcdefghijk", client.get("/api/deskspace/player?v=abcdefghijk").text)
            self.assertEqual(client.get('/api/deskspace/player?v="><script>').status_code, 422)


class ReplyTests(unittest.TestCase):
    def test_devices_widget(self) -> None:
        groups = [("I can see 1 device online on your network: A.", {"title": "Network", "online": 1, "items": []}), ("", None), ("", None),
                  ("The camera is off.", {"title": "Camera", "items": []})]
        with mock.patch.multiple(known_devices, _network=lambda: groups[0], _screens=lambda: groups[1], _spotify=lambda: groups[2], _camera=lambda: groups[3]):
            reply = known_devices.answer()
        data = json.loads(re.search(r"<!--luna-widget:(.*?)-->", reply)[1])
        self.assertEqual((data["type"], [g["title"] for g in data["groups"]]), ("devices", ["Network", "Camera"]))
        self.assertIn('luna-speak:"1 device is online', reply)
        self.assertEqual([known_devices._kind(*k) for k in (("ipad-10th", "iOS"), ("CPH1803", "android"), ("homeserver", "linux"), ("Fire TV", ""), ("DESKTOP", "windows"))],
                         ["tablet", "phone", "server", "tv", "pc"])

    def test_paragraphs_are_not_chopped_up(self) -> None:
        from server.services.conversation.response_formatter import format_luna_response
        two = "The meeting moved to Thursday at three because the room was taken. I updated your calendar and told the others about the change."
        self.assertEqual(format_luna_response(two), two)
        numbered = "Do this:\n1. Open the app. Then wait a moment for it to load fully.\n2. Tap the settings button. It is in the corner of the screen."
        self.assertEqual(format_luna_response(numbered), numbered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
