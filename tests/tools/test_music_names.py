"""Songs whose names the microphone gets wrong, and learning them from "yes, that's the one"."""
from tests.tools import _bootstrap  # noqa: F401

import unittest
from unittest import mock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from server.models.database import Base, HeardName
from server.services.media import music_names as names
from server.services.command_parser.intents import parse_user_spotify_request as parse
from server.plugins.spotify.client import SpotifyService

PLAYED = [names.Track("Raga of Revenge", ("Anirudh Ravichander",), 30), names.Track("Jujubee", ("Anirudh Ravichander", "Dhee"), 9),
          names.Track("Meesaya Murukku", ("Hiphop Tamizha",), 5), names.Track("Hello", ("Sushin Shyam",), 2),
          names.Track("One Name", ("Anirudh Ravichander",), 12), names.Track("Aaromale", ("Anirudha",), 1)]


def track(name: str, artist: str, pop: int = 50) -> dict:
    return {"name": name, "artists": [{"name": artist}], "popularity": pop, "uri": f"spotify:{name}", "album": {"name": name}}


class MeantTests(unittest.TestCase):
    def test_misheard_names_become_the_songs_the_user_plays(self) -> None:
        for said, title in {"Juzubi by under oath": "Jujubee", "Jujubi by Aniro Travi Chandra from the movie Jaylor": "Jujubee",
                            "Ju Jupi, J-U-J-U-J-U-B by Aniro Travi Chandra": "Jujubee", "raga for revenge": "Raga of Revenge",
                            "Raga of revenge by Adirut": "Raga of Revenge", "one name from Manerut": "One Name"}.items():
            self.assertEqual(names.meant(said, PLAYED).split(" by ")[0], title, said)

    def test_other_songs_are_left_alone(self) -> None:
        for said in ("my way", "roots", "bohemian rhapsody by queen"):
            self.assertEqual(names.meant(said, PLAYED), said)

    def test_a_first_name_is_the_artist_played_most(self) -> None:
        self.assertEqual(names.meant("GGP by Anirut", PLAYED), "GGP by Anirudh Ravichander")

    def test_a_misheard_artist_does_not_hide_a_song_played_often(self) -> None:
        played = PLAYED + [names.Track("Last Stop", ("Polo G",), 1)]
        self.assertEqual(names.meant("Misei Murke by Boctomelog", played), "Meesaya Murukku by Hiphop Tamizha")

    def test_another_artist_is_not_swapped_for_one_who_sounds_a_bit_alike(self) -> None:
        played = PLAYED + [names.Track("Roll in Peace", ("Kodak Black",), 1), names.Track("Baarish", ("Risk Music",), 2),
                           names.Track("my favourite song", ("Kairo X",), 2)]
        for said in ("Hymn for the Weekend by Coldplay", "Yellow by Coldplay", "Hello by Adele", "Barry by Kairo X"):
            self.assertEqual(names.meant(said, played), said)


class PlayOnDeviceTests(unittest.TestCase):
    def test_the_device_is_not_part_of_the_name(self) -> None:
        for said, query, device in (
                ("Can you play my favorite song in my phone?", "my favorite song", "phone"),
                ("play my favorite song on my iPhone", "my favorite song", "iphone"),
                ("Uh, can you play Jujubee by Anirudh? On my phone? My iPhone?", "jujubee by anirudh", "phone"),
                ("play music in my phone", None, "phone")):
            cmd = parse(said)
            self.assertEqual((cmd["query"], cmd.get("device")), (query, device), said)
        for said in ("play dancing in my room", "play telephone", "play phone down"):
            self.assertNotIn("device", parse(said))

    def test_it_plays_there_or_not_at_all(self) -> None:
        service, sp = SpotifyService(), mock.Mock()
        sp.devices.return_value = {"devices": [{"id": "pc", "name": "Desk", "type": "Computer", "is_active": True},
                                               {"id": "ph", "name": "iPhone", "type": "Smartphone", "is_active": False}]}
        with mock.patch.object(service, "_client", return_value=sp), mock.patch.object(service, "_find", return_value=track("Jujubee", "Anirudh")):
            self.assertTrue(service.play("jujubee", on="phone"))
            self.assertEqual((sp.start_playback.call_args.kwargs["device_id"], service.played_on), ("ph", "iPhone"))
            sp.start_playback.reset_mock()
            self.assertFalse(service.play("jujubee", on="tv"))
            sp.start_playback.side_effect = RuntimeError("Restricted device")
            self.assertFalse(service.play("jujubee", on="phone"))
            self.assertEqual(sp.start_playback.call_count, 1)
        names._plays.clear()


class LearningTests(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.db = self.Session()
        names._plays.clear()
        self.addCleanup(names._plays.clear)
        self.addCleanup(self.db.close)

    def test_yes_teaches_what_was_heard(self) -> None:
        names.remember_play("missy murphy", "Meesaya Murukku", "Hiphop Tamizha")
        self.assertEqual(names.learn("Yes, that's the one!", self.db), [("missy murphy", "Meesaya Murukku")])
        self.assertEqual(names.learned_for("Missy Murphy", self.db), "Meesaya Murukku by Hiphop Tamizha")
        self.assertEqual(names.learned_for("missi murphy", self.db), "Meesaya Murukku by Hiphop Tamizha")
        self.assertIsNone(names.learned_for("mercy", self.db))

    def test_earlier_tries_at_the_same_song_are_learned_too(self) -> None:
        names.remember_play("juzu b", "Juju", "Chandrabindoo")
        self.assertEqual(names.learn("No, that's the wrong song", self.db), [])
        self.assertIn(("Juju", "Chandrabindoo"), names.turned_down())
        names.remember_play("you jubi by under oath", "Jujubee", "Anirudh Ravichander")
        self.assertEqual({h for h, _ in names.learn("Let's go, this is what I meant. Good song.", self.db)}, {"juzu b", "you jubi"})

    def test_another_song_turned_down_before_is_not_learned(self) -> None:
        names.remember_play("thunder", "Thunder", "Imagine Dragons")
        names.learn("not this song", self.db)
        names.remember_play("missy murphy", "Meesaya Murukku", "Hiphop Tamizha")
        self.assertEqual(names.learn("perfect", self.db), [("missy murphy", "Meesaya Murukku")])

    def test_wrong_after_learning_forgets_it(self) -> None:
        self.db.add(HeardName(sound=names.sound("missy"), heard="missy", title="Meesaya Murukku", artist="Hiphop Tamizha", times=1))
        self.db.commit()
        names.remember_play("missy", "Meesaya Murukku", "Hiphop Tamizha")
        names.learn("that's the wrong song", self.db)
        self.assertIsNone(names.learned_for("missy", self.db))

    def test_only_a_clear_yes_counts(self) -> None:
        for said in ("It's good, but I actually like another song. It's from...", "what's the weather?", "is this the right song?",
                     "remind me to call mom", "okay", "So this is a wrong song. Play the song I said."):
            self.assertIsNot(names.verdict(said), True, said)
        for said in ("what a day", "thanks", "I like pizza"):
            self.assertIsNone(names.verdict(said), said)
        for said in ("yes that's it", "good song", "perfect", "I love this song", "Fucking good song.", "yeah this is the one"):
            self.assertIs(names.verdict(said), True, said)
        self.assertEqual(names.learn("perfect", self.db), [])            # nothing was played


class FavouriteTests(unittest.IsolatedAsyncioTestCase):
    def test_a_misheard_favourite_is_saved_under_its_real_name(self) -> None:
        from server.services.media.music_taste import put_right
        with mock.patch.object(names, "played", return_value=PLAYED):
            self.assertEqual(put_right("User's favorite song is Misei Murke by Boctomelog"), "User's favorite song is Meesaya Murukku by Hiphop Tamizha")
            for same in ("User's favorite song is Yellow by Coldplay", "User likes the song Misei Murke", "User lives in Denver"):
                self.assertEqual(put_right(same), same)

    def test_a_complaint_is_not_a_favourite(self) -> None:
        from server.services.media.music_taste import named_by_user as named
        with mock.patch.object(names, "played", return_value=PLAYED):
            said = "Barry, I meant my favorite song, not literally"
            self.assertFalse(named("Barry by Kairo X", said, said))
            self.assertFalse(named("Barry by Kairo X", "Barry is my favorite song", "Barry is my favorite song"))     # whose? Luna's guess
            said = "My favorite song is Misei Murke by Boctomelog"
            self.assertTrue(named("Misei Murke by Boctomelog", said, said))
            self.assertTrue(named("Meesaya Murukku by Hiphop Tamizha", said, said))
            for said in ("That's my favorite song", "Yes, this is actually my favourite", "my favorite song is this one"):
                self.assertTrue(named("Jujubee by Anirudh Ravichander", said, said), said)
            for said in ("Play my favorite song.", "Tomsome, I actually don't like this.", "that's not my favorite song", "is that my song"):
                self.assertFalse(named("Baarish by Risk Music", said, said), said)

    def test_asking_for_a_song_does_not_make_it_the_favourite(self) -> None:
        from server.services.media.music_taste import called_favourite as said
        talk = ("User: No, my favorite song is actually Misei Murke. Assistant: Got it. User: I meant Jujubi by Anirudh. "
                "Assistant: Jujubi. User: play that")
        self.assertTrue(said("my favorite song is actually Misei Murke", talk))
        self.assertFalse(said("I meant Jujubi by Anirudh", talk))
        self.assertTrue(said("Meesaya Murukku", "Assistant: What's your favorite song? User: Meesaya Murukku"))

    async def test_not_my_favourite_puts_the_real_one_back(self) -> None:
        from server.models.database import Fact
        from server.services.media import music_taste
        from server.services.memory_manager import MemoryManager
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()
        self.addCleanup(db.close)
        new = Fact(category="preference", content="User's favorite song is Jujubi by Anirudh Ravichander", is_active=True)
        db.add(new)
        db.commit()
        old = Fact(category="preference", content='User\'s favorite song is "Meesa Murruku" by Hip Hop Tamizha', is_active=False, superseded_by=new.id)
        db.add(old)
        db.commit()
        names._plays.clear()
        self.addCleanup(names._plays.clear)
        with mock.patch.object(MemoryManager, "_embed", mock.AsyncMock(return_value=[])), mock.patch.object(MemoryManager, "_index_fact"), \
                mock.patch.object(MemoryManager, "_get_collection"):
            self.assertIsNone(await music_taste.not_favourite("That's not my favorite song", db))
            names.remember_play("Jujubi by Anirudh Ravichander", "Jujubee", "Anirudh Ravichander")
            reply = await music_taste.not_favourite("That's not my favorite song", db)
        self.assertIn("Meesa Murruku", reply)
        self.assertEqual(music_taste.favourite(db), "Meesa Murruku by Hip Hop Tamizha")
        db.refresh(new)
        self.assertEqual(new.content, "User likes the song Jujubi by Anirudh Ravichander")


class RequestTests(unittest.TestCase):
    def test_the_ways_it_was_asked_for(self) -> None:
        now = {"title": "Raga of Revenge", "artist": "Anirudh"}
        for said in ("Play it again", "Buddy, I meant play the song again.", "Run that shit again, bro"):
            self.assertEqual(parse(said, now)["query"], "Raga of Revenge Anirudh", said)
        self.assertEqual(parse("Oh, play another song.".replace("Oh, ", "")), {"action": "next"})
        self.assertEqual(parse("Can you play the album of Anirut Ravichandran, called as Miseyamurke?"),
                         {"action": "album", "query": "miseyamurke by anirut ravichandran"})
        self.assertEqual(parse("play the album of my favorite song")["action"], "album")

    def test_the_name_given_after_a_wrong_song_is_played(self) -> None:
        names._plays.clear()
        self.assertIsNone(names.name_given("the song is called Jujubi"))
        names.remember_play("ggp", "GDN", "x")
        self.addCleanup(names._plays.clear)
        self.assertEqual(names.name_given("buddy, the song is actually called as Jujubi by Aniro Travi Chandra."), "Jujubi by Aniro Travi Chandra")


class FindTests(unittest.TestCase):
    def find(self, query: str, results: dict, known: str | None = None) -> str:
        sp = mock.Mock()
        sp.search.side_effect = lambda q, type, limit: {"tracks": {"items": results.get(q, [])}}
        with mock.patch("server.plugins.spotify.client.learned_for", return_value=known), \
                mock.patch("server.plugins.spotify.client.played", return_value=PLAYED):
            return SpotifyService._find(mock.Mock(), sp, query)["name"]

    def test_a_song_spotify_knows_by_that_name_and_artist_wins(self) -> None:
        self.assertEqual(self.find("hello by adele", {"hello by adele": [track("Hello", "Adele", 80)]}), "Hello")

    def test_the_name_counts_more_than_popularity(self) -> None:
        self.assertEqual(self.find("roots", {"roots": [track("Something Famous", "X", 95), track("Roots", "Y", 40)]}), "Roots")

    def test_misheard_goes_to_the_song_played_before(self) -> None:
        found = {"juzubi by under oath": [track("Writing on the Walls", "Underoath", 60)],
                 "Jujubee by Anirudh Ravichander": [track("Jujubee", "Anirudh Ravichander", 70)]}
        self.assertEqual(self.find("juzubi by under oath", found), "Jujubee")

    def test_a_confirmed_name_is_used_first(self) -> None:
        self.assertEqual(self.find("missy", {"missy": [track("Missy", "Z", 99)], "Meesaya Murukku by Hiphop Tamizha":
                                             [track("Meesaya Murukku", "Hiphop Tamizha", 40)]}, "Meesaya Murukku by Hiphop Tamizha"), "Meesaya Murukku")


if __name__ == "__main__":
    unittest.main()
