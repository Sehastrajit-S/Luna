"""Move what's playing to another device: "move the music to my phone" (Spotify Connect)."""
import unittest
from unittest import mock

from tests.tools import _bootstrap  # noqa: F401

DEVICES = [
    {"id": "pc1", "name": "DESKTOP-G86OCFM", "type": "Computer", "is_active": True},
    {"id": "ph1", "name": "iPhone", "type": "Smartphone", "is_active": False},
    {"id": "tv1", "name": "Sam's Fire TV Stick", "type": "TV", "is_active": False},
]


class FakeSpotify:
    def __init__(self, devices, moves=True):
        self._devices = [dict(d) for d in devices]
        self.moves = moves
        self.transferred = []

    def devices(self):
        return {"devices": self._devices}

    def transfer_playback(self, device_id, force_play=False):
        self.transferred.append((device_id, force_play))
        if self.moves:
            for d in self._devices:
                d["is_active"] = d["id"] == device_id

    def current_playback(self):
        active = next((d for d in self._devices if d["is_active"]), None)
        return {"device": active, "is_playing": True} if active else None


class ParseTests(unittest.TestCase):
    def test_move_phrases(self) -> None:
        from server.services.command_parser.intents import parse_user_spotify_request as parse

        for text, device in (("move the music to my phone", "phone"), ("switch spotify to the pc", "pc"),
                             ("play it on the tv", "tv"), ("Luna, move it to my iPhone please", "iphone"),
                             ("continue the music on my phone", "phone"), ("move to my phone", "phone")):
            self.assertEqual(parse(text), {"action": "transfer", "device": device}, text)

    def test_playing_a_song_somewhere_is_still_a_search(self) -> None:
        from server.services.command_parser.intents import parse_user_spotify_request as parse

        self.assertEqual(parse("play despacito on my phone")["action"], "play")
        self.assertEqual(parse("pause"), {"action": "pause"})


class TransferTests(unittest.TestCase):
    def service(self, sp):
        from server.plugins.spotify.client import SpotifyService

        svc = SpotifyService.__new__(SpotifyService)
        svc._client = lambda *, write: sp
        return svc

    def test_matches_by_type_and_by_name(self) -> None:
        from server.plugins.spotify.client import SpotifyService

        self.assertEqual(SpotifyService.match_device(DEVICES, "phone")["id"], "ph1")
        self.assertEqual(SpotifyService.match_device(DEVICES, "iphone")["id"], "ph1")
        self.assertEqual(SpotifyService.match_device(DEVICES, "pc")["id"], "pc1")
        self.assertEqual(SpotifyService.match_device(DEVICES, "sam's fire tv stick")["id"], "tv1")
        self.assertEqual(SpotifyService.match_device(DEVICES, "tv")["id"], "tv1")
        self.assertIsNone(SpotifyService.match_device(DEVICES, "car"))

    def test_moves_and_confirms(self) -> None:
        sp = FakeSpotify(DEVICES)
        with mock.patch("time.sleep"):
            result = self.service(sp).transfer("phone")
        self.assertEqual(result, {"ok": True, "device": "iPhone"})
        self.assertEqual(sp.transferred, [("ph1", True)])

    def test_already_there(self) -> None:
        sp = FakeSpotify(DEVICES)
        self.assertEqual(self.service(sp).transfer("pc"), {"ok": True, "device": "DESKTOP-G86OCFM", "already": True})
        self.assertEqual(sp.transferred, [])

    def test_device_not_visible(self) -> None:
        result = self.service(FakeSpotify(DEVICES[:1])).transfer("phone")
        self.assertEqual(result["error"], "no_device")

    def test_switch_not_confirmed(self) -> None:
        with mock.patch("time.sleep"):
            result = self.service(FakeSpotify(DEVICES, moves=False)).transfer("phone")
        self.assertEqual(result["error"], "not_confirmed")

    def test_next_play_stays_on_the_active_device(self) -> None:
        devices = [dict(DEVICES[0], is_active=False), dict(DEVICES[1], is_active=True)]
        self.assertEqual(self.service(None)._get_device_id(FakeSpotify(devices)), "ph1")   # not pulled back to the PC


if __name__ == "__main__":
    unittest.main()
