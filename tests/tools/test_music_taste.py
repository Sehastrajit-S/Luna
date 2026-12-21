from __future__ import annotations

import unittest
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from server.models.database import Base, Fact
from server.services.media import music_taste
from server.services.memory_manager import trust


def _db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


class FavouriteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _db()

    def add(self, content, **kw):
        fact = Fact(**{"category": "preference", "content": content, "is_active": True, **kw})
        self.db.add(fact)
        self.db.commit()
        return fact

    def test_favourite_is_the_remembered_song_not_the_words(self) -> None:
        self.add("User likes the song I'm so cool by Anirut")
        self.add("User's favorite song is Meesa Murruku by Hip Hop Tamizha", is_active=False, trust="candidate")
        for said in ("my favorite song", "my favourite song", "my fav song", "my favourite", "my favorite track again",
                     "the song I like the most"):
            with self.subTest(said=said):
                self.assertEqual(music_taste.resolve(said, self.db).query, "Meesa Murruku by Hip Hop Tamizha")

    def test_newest_favourite_wins_and_forgotten_ones_never_come_back(self) -> None:
        self.add("User's favorite song is Nights by Frank Ocean")
        self.add('User\'s favorite song is "Meesa Murru,ku" by Hip Hop Tamizha')
        self.assertEqual(music_taste.favourite(self.db), "Meesa Murruku by Hip Hop Tamizha")
        self.add("User's favorite song is Gone", is_active=False, trust="forgotten")
        self.assertEqual(music_taste.favourite(self.db), "Meesa Murruku by Hip Hop Tamizha")

    def test_unknown_favourite_asks_instead_of_guessing(self) -> None:
        pick = music_taste.resolve("my favorite artist", self.db)
        self.assertIsNone(pick.query)
        self.assertIn("favorite artist", music_taste.unknown_reply(pick))
        self.add("User has a favorite song that is not \"I'm so cool\" by Anirut")
        self.assertIsNone(music_taste.resolve("my favorite song", self.db).query)

    def test_real_titles_are_left_alone(self) -> None:
        for title in ("my favorite things", "my favourite song by kairo x", "shape of you", "that's so true",
                      "it ain't me", "this love", "something just like this", "the one that got away"):
            with self.subTest(title=title):
                self.assertIsNone(music_taste.resolve(title, self.db))

    def test_that_song_comes_from_the_conversation(self) -> None:
        history = [{"role": "user", "content": "No, it's a song from hip hop tamizha"},
                   {"role": "assistant", "content": 'Got it — playing "Meesa Murruku" by Hip Hop Tamizha. Enjoy!'}]
        for said in ("that", "it", "that song", "the song I said"):
            with self.subTest(said=said):
                self.assertEqual(music_taste.resolve(said, self.db, history).query, "Meesa Murruku by Hip Hop Tamizha")
        self.assertIsNone(music_taste.resolve("that", self.db, []).query)

    def test_something_i_like(self) -> None:
        self.add('User likes the song "One Name" by Anirudh')
        with mock.patch("server.services.media.music_names.played", return_value=[]):
            self.assertEqual(music_taste.resolve("something I like", self.db).query, "One Name by Anirudh")

    def test_agent_tool_uses_it_too(self) -> None:
        from server.services.command_parser import parse_user_spotify_request
        self.assertEqual(parse_user_spotify_request("Yeah? Play that?"), {"action": "play", "query": "that"})

    def test_named_favourites_are_kept_at_once(self) -> None:
        self.assertIsNone(trust.initial_trust("User's favorite song is Nights", "preference", "long", False))
        self.assertEqual(trust.initial_trust("User likes the song Nights", "preference", "long", False), "candidate")
        self.assertTrue(trust.is_stated("Now never forget that"))

    def test_new_favourite_retires_the_old_one(self) -> None:
        from server.services.memory_manager import MemoryManager
        old = self.add("User's favorite song is Misei Murke")
        liked = self.add("User likes the song One Name by Anirudh")
        artist = self.add("User's favorite artist is Anirudh")
        new = self.add("User's favorite song is Meesa Murruku by Hip Hop Tamizha")
        with mock.patch.object(MemoryManager, "_get_collection"):
            MemoryManager(self.db)._fill_slot(new)
        self.assertEqual([f.is_active for f in (old, liked, artist, new)], [False, True, True, True])


class FalseClaimTests(unittest.TestCase):
    def test_playing_claims_are_caught(self) -> None:
        from server.services.agent_loop.loop import _CLAIMS_DONE
        for text in ('Got it — playing "Meesa Murruku" by Hip Hop Tamizha. Enjoy!', "Okay, I'm playing it now.", "Playing."):
            with self.subTest(text=text):
                self.assertTrue(_CLAIMS_DONE.search(text))
        for text in ("Got it — what's the song called?", 'Got it — "Meesa Murruku" is your favorite.'):
            with self.subTest(text=text):
                self.assertFalse(_CLAIMS_DONE.search(text))


if __name__ == "__main__":
    unittest.main(verbosity=2)
