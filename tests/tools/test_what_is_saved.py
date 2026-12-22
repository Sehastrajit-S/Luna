"""What goes on the "You" page: facts about the user, not what went on in the chat."""
from tests.tools import _bootstrap  # noqa: F401

import unittest
from datetime import datetime

from server.services.memory_manager.fact_extractor import _DOING_RE, _moment_date
from server.services.memory_manager.profile import slot_for
from server.services.memory_manager.trust import initial_trust, is_chatter, is_stated


class WhatIsSavedTests(unittest.TestCase):
    def test_the_chat_itself_is_not_a_fact(self) -> None:
        for fact in ("User greeted Luna with 'Hello' on 2026-12-16", "User asked Luna about away mode on 2026-12-16", "User thanked Luna for playing music",
                     "User had a conversation about their birthday on 2026-12-16", "User corrected their birthday to December 5th",
                     "User introduced Luna to someone", "User enjoys music played by Luna", "User felt neutral about the music request.",
                     "User had a song played again on Spotify", "User's voice agent is named Luna", "User asked to play 'Meesa Murruku' by Hip Hop Tamizha"):
            self.assertTrue(is_chatter(fact), fact)

    def test_facts_about_the_user_stay(self) -> None:
        for fact in ("User's birthday is on December 5th", "User had pasta for dinner on 2026-12-16", "User likes the song 'One Name' by Anirudh",
                     "User told their manager they are leaving", "User wants to create a perception node for Luna on an ESP32",
                     "User felt stressed about completing tasks.", "User's sister Maya is allergic to peanuts", "User has a conversation partner for Spanish"):
            self.assertFalse(is_chatter(fact), fact)

    def test_each_fact_lands_in_its_place(self) -> None:
        for fact, category, slot in (("User's birthday is on December 5th", "personal", "birthday"),
                                     ("User's workplace is at Paul Helmic Center", "location", "work"),
                                     ("User is looking into an internship and applying the process", "goal", "projects"),
                                     ("User is into photography", "preference", "interests"),
                                     ("User's sister's birthday is on May 2", "relationship", "people")):
            self.assertEqual(slot_for(fact, category), slot, fact)

    def test_putting_luna_right_counts_as_saying_it(self) -> None:
        self.assertTrue(is_stated("Wrong, it's December 5th"))
        self.assertIsNone(initial_trust("User's birthday is on December 5th", "personal", "long", True))
        self.assertFalse(is_stated("no idea, what's the weather"))

    def test_a_moment_is_dated_today(self) -> None:
        today = datetime.now().strftime("%Y-%m-%d")
        self.assertEqual(_moment_date("User went to sleep on 2020-12-06"), f"User went to sleep on {today}")
        self.assertEqual(_moment_date(f"User had pasta on {today}"), f"User had pasta on {today}")

    def test_a_song_is_not_a_project(self) -> None:
        self.assertFalse(_DOING_RE.search("No, I meant GDP by Anivot Travichund"))
        self.assertTrue(_DOING_RE.search("I want to create a perception node"))


if __name__ == "__main__":
    unittest.main()
