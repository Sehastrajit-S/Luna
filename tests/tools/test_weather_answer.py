"""Instant weather answers (server/services/dashboard/weather.py fast_answer)."""
import asyncio
import unittest
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from server.services.dashboard import weather  # noqa: E402

WX = {"temp_f": 60, "feels_f": 55, "humidity": 43, "wind_mph": 3, "condition": "Overcast", "city": "Denver, AZ"}


class WeatherAnswerTests(unittest.TestCase):
    def ask(self, text):
        with mock.patch.object(weather, "get_weather", mock.AsyncMock(return_value=WX)), \
                mock.patch.object(weather, "get_forecast", mock.AsyncMock(return_value=None)), \
                mock.patch.object(weather.settings, "weather_city", "Denver, AZ"):
            return asyncio.run(weather.fast_answer(text))

    def test_current_weather(self):
        for q in ["what's the weather", "What's the weather like today?", "how's the weather outside", "is it cold outside",
                  "Luna, what's the temperature", "do I need a jacket", "what's the weather in Denver"]:
            self.assertEqual(self.ask(q), "60°F in Denver, feels like 55°F, overcast, wind 3 mph.", q)

    def test_forecast_rides_along_as_a_widget(self):
        forecast = {"city": "Denver", "now": {"temp": 60, "code": 3}, "hours": [], "days": []}
        with mock.patch.object(weather, "get_weather", mock.AsyncMock(return_value=WX)), \
                mock.patch.object(weather, "get_forecast", mock.AsyncMock(return_value=forecast)), \
                mock.patch.object(weather.settings, "weather_city", "Denver, AZ"):
            answer = asyncio.run(weather.fast_answer("what's the weather"))
        self.assertTrue(answer.startswith("60°F in Denver, feels like 55°F, overcast, wind 3 mph.\n<!--luna-weather:"))
        from server.services.conversation.response_formatter import strip_cards
        self.assertEqual(strip_cards(answer), "60°F in Denver, feels like 55°F, overcast, wind 3 mph.")

    def test_not_for_the_fast_path(self):
        for q in ["what's the weather tomorrow", "weather this weekend", "what's the weather in Tokyo",
                  "tell me about weather patterns in india", "is it raining in London", "what is the weather forecast"]:
            self.assertIsNone(self.ask(q), q)


if __name__ == "__main__":
    unittest.main()
