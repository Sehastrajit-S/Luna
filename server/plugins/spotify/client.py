"""
Spotify integration — search, playback control, current track polling.
Credentials are read from data/integrations/.env.
"""
import logging
import re

from server.config import DATA_DIR
from server.plugins import manager, oauth
from server.plugins.definition import PluginError
from server.plugins.spotify import TOKEN_CACHE
from server.services.media.music_names import alike, artist_alike, learned_for, meant, played, remember_play, split_request, turned_down

logger = logging.getLogger(__name__)

CREDS_FILE   = DATA_DIR / "integrations" / ".env"
REDIRECT_URI = "http://127.0.0.1:8899/api/spotify/callback"
SCOPES       = (
    "user-read-playback-state "
    "user-modify-playback-state "
    "user-read-currently-playing"
)


_NON_ORIGINAL = re.compile(
    r'\b(remix|cover|karaoke|tribute|mashup|medley|acoustic|live|version|edit|'
    r'instrumental|lofi|lo-fi|slowed|sped up|nightcore|flip)\b'
    r'|\bx\b',   # "Song x Other Song" mashups
    re.IGNORECASE,
)


def _pick_original(items: list[dict], query: str = "") -> dict:
    """
    The track that was asked for: its name and artist first, then popularity, with
    covers/remixes/mashups below the original recording.
    """
    title_asked, artist_asked = split_request(query) if query else ("", "")

    def score(t: dict) -> float:
        title = t.get("name", "")
        pop   = t.get("popularity", 0)
        # Heavy penalty for each non-original marker in the title
        penalty = len(_NON_ORIGINAL.findall(title)) * 30
        if not title_asked:
            return pop - penalty
        plain = re.sub(r"\s*[\(\[].*$|\s+-\s+.*$", "", title) or title
        names = [a.get("name", "") for a in t.get("artists", [])]
        artist = max((artist_alike(artist_asked or title_asked, a) for a in names), default=0.0)
        by_title = alike(title_asked, plain)
        # "Play Kanye West" names only the artist: any of their songs fits.
        fits = by_title * 120 + artist * 60 if artist_asked else max(by_title, artist) * 120
        return fits + pop * 0.4 - penalty

    return max(items, key=score)


_DEFAULT_CLIENT_ID     = "43e39c11e46449359f5090ca9fc1e7ee"
_DEFAULT_CLIENT_SECRET = "884d7cfd25bb461ebeae3a26f0a475c7"


def _load_creds() -> dict[str, str]:
    from server.config import settings
    creds: dict[str, str] = {}
    # Primary: main .env via Settings
    if settings.spotify_client_id:
        creds["spotify_client_id"] = settings.spotify_client_id
    if settings.spotify_client_secret:
        creds["spotify_client_secret"] = settings.spotify_client_secret
    # Secondary: data/integrations/.env (legacy path)
    if not creds.get("spotify_client_id") and CREDS_FILE.exists():
        for line in CREDS_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, _, v = line.partition("=")
                creds[k.strip()] = v.strip()
    # Fallback: built-in credentials (users just click Connect)
    if not creds.get("spotify_client_id"):
        creds["spotify_client_id"] = _DEFAULT_CLIENT_ID
    if not creds.get("spotify_client_secret"):
        creds["spotify_client_secret"] = _DEFAULT_CLIENT_SECRET
    return creds


class SpotifyService:
    def __init__(self):
        creds = _load_creds()
        self._client_id     = creds.get("spotify_client_id", "")
        self._client_secret = creds.get("spotify_client_secret", "")
        self._oauth         = None
        self._ready         = bool(self._client_id and self._client_secret)
        if self._ready:
            self._init_oauth()

    def _init_oauth(self):
        from spotipy.oauth2 import SpotifyOAuth
        self._oauth = SpotifyOAuth(
            client_id=self._client_id,
            client_secret=self._client_secret,
            redirect_uri=REDIRECT_URI,
            scope=SCOPES,
            cache_path=str(TOKEN_CACHE),
            open_browser=False,
        )

    # ── auth ──────────────────────────────────────────────────────────────────

    def get_auth_url(self) -> str:
        if not self._ready:
            return ""
        return self._oauth.get_authorize_url(state=oauth.begin("spotify"))

    def handle_callback(self, code: str, state: str):
        if not self._oauth:
            raise PluginError("Spotify sign-in is unavailable.")
        from spotipy.cache_handler import MemoryCacheHandler
        from spotipy.oauth2 import SpotifyOAuth

        revision = oauth.consume("spotify", state)
        exchange = SpotifyOAuth(
            client_id=self._client_id,
            client_secret=self._client_secret,
            redirect_uri=REDIRECT_URI,
            scope=SCOPES,
            cache_handler=MemoryCacheHandler(),
            open_browser=False,
            requests_timeout=15,
        )
        info = exchange.get_access_token(code, check_cache=False)
        manager.complete_oauth("spotify", revision, lambda: self._oauth.cache_handler.save_token_to_cache(info))
        self._current_cache = None

    def _get_token(self, *, write=False) -> str | None:
        if not self._ready or not self._oauth:
            return None
        try:
            manager.require_oauth_access("spotify", write=write)
            info = self._oauth.get_cached_token()
            if not info:
                return None
            if self._oauth.is_token_expired(info):
                info = self._oauth.refresh_access_token(info["refresh_token"])
            return info["access_token"]
        except Exception:
            return None

    # Spotify rate limit: after a 429 it says when to come back (once: 2295 s). spotipy obeyed by sleeping inside
    # the request, which froze every caller for 38 minutes (the Stats page, the camera's awareness, "what's
    # playing"). Now nothing retries or sleeps: the 429 is remembered and Spotify is left alone until then.
    _blocked_until: float = 0.0
    CURRENT_TTL = 4.0                      # one "what's playing" answer shared by every page and check for 4 s

    def _client(self, *, write=False):
        import time as _time

        import spotipy
        if _time.time() < SpotifyService._blocked_until:
            return None
        token = self._get_token(write=write)
        if not token:
            return None
        return spotipy.Spotify(auth=token, retries=0, status_retries=0, backoff_factor=0, requests_timeout=6)

    @staticmethod
    def _note_rate_limit(e: Exception) -> None:
        import time as _time

        if getattr(e, "http_status", None) == 429:
            try:
                headers = {str(k).lower(): v for k, v in (getattr(e, "headers", None) or {}).items()}
                wait = float(headers.get("retry-after") or 0)
            except (TypeError, ValueError):
                wait = 0.0
            # No wait time given (spotipy drops the header on this path): back off 2, 4, 8 … minutes, up to an hour.
            SpotifyService._strikes = getattr(SpotifyService, "_strikes", 0) + 1
            wait = wait or min(3600.0, 120.0 * 2 ** (SpotifyService._strikes - 1))
            SpotifyService._blocked_until = _time.time() + min(max(wait, 5.0), 3 * 3600)
            logger.warning("Spotify rate limit: leaving it alone for %d s", wait)

    @property
    def rate_limited_for(self) -> int:
        import time as _time

        return max(0, round(SpotifyService._blocked_until - _time.time()))

    @property
    def is_connected(self) -> bool:
        return self._get_token() is not None

    @property
    def needs_auth(self) -> bool:
        """Credentials are configured but OAuth has not been completed yet."""
        return self._ready and not self.is_connected

    # ── playback ──────────────────────────────────────────────────────────────

    def cached_playback(self) -> tuple[float, dict | None] | None:
        """Read the last observation without contacting Spotify."""
        try:
            manager.require_oauth_access("spotify")
        except PluginError:
            return None
        return getattr(self, "_current_cache", None)

    def get_current(self) -> dict | None:
        import time as _time

        try:
            manager.require_oauth_access("spotify")
        except PluginError:
            self._current_cache = None
            return None
        if _time.time() >= SpotifyService._blocked_until and getattr(SpotifyService, "_strikes", 0) and getattr(self, "_current_cache", None) and self._current_cache[1] is not None:
            SpotifyService._strikes = 0       # answered fine since: the limit is over
        cached = getattr(self, "_current_cache", None)
        if cached and _time.time() - cached[0] < self.CURRENT_TTL:
            return cached[1]
        value = self._fetch_current()
        self._current_cache = (_time.time(), value)
        return value

    def _fetch_current(self) -> dict | None:
        sp = self._client()
        if not sp:
            return None
        try:
            pb = sp.current_playback()
            if not pb or not pb.get("item"):
                return None
            item = pb["item"]
            images = item["album"]["images"]
            return {
                "title":       item["name"],
                "artist":      ", ".join(a["name"] for a in item["artists"]),
                "album":       item["album"]["name"],
                "cover":       images[0]["url"] if images else None,
                "progress_ms": pb["progress_ms"],
                "duration_ms": item["duration_ms"],
                "is_playing":  pb["is_playing"],
            }
        except Exception as e:
            self._note_rate_limit(e)
            return None

    def _get_device_id(self, sp) -> str | None:
        """Return a usable device ID: the one already playing, else a computer, else any."""
        try:
            devices = sp.devices().get("devices", [])
            if not devices:
                return None
            # Keep playing where the user moved it (e.g. their phone) instead of pulling it back to the PC.
            for d in devices:
                if d.get("is_active"):
                    return d["id"]
            for d in devices:
                if d.get("type", "").lower() in ("computer", "desktop"):
                    return d["id"]
            return devices[0]["id"]
        except Exception:
            return None

    def _wake_device(self, sp, device_id: str | None) -> bool:
        """Transfer playback to device to wake it, return True if succeeded."""
        if not device_id:
            return False
        try:
            sp.transfer_playback(device_id=device_id, force_play=False)
            import time; time.sleep(1.2)
            return True
        except Exception:
            return False

    played_on: str | None = None     # the device it was asked to play on, when one was named
    started: dict | None = None       # the song the last play() put on, and what was asked for

    def _find(self, sp, query: str) -> dict | None:
        """The track meant by a spoken request: one the user confirmed before, what it plainly says, or the closest
        sounding song they play."""
        known = learned_for(query)
        wrong = turned_down()

        def search(q: str) -> dict | None:
            items = [t for t in sp.search(q=q, type="track", limit=10)["tracks"]["items"] if t]
            fresh = [t for t in items if (t["name"], t["artists"][0]["name"] if t.get("artists") else "") not in wrong]
            return _pick_original(fresh or items, q) if items else None

        if known:
            return search(known)
        plain = search(query)
        title, artist = split_request(query)
        if plain:
            name = re.sub(r"\s*[\(\[].*$|\s+-\s+.*$", "", plain["name"]) or plain["name"]
            same_artist = max((artist_alike(artist, a["name"]) for a in plain.get("artists", [])), default=0.0)
            if artist and alike(title, name) >= 0.85 and same_artist >= 0.85:
                return plain
        likely = meant(query, [t for t in played() if not any(t.title == w[0].split(" (")[0] for w in wrong)])
        return (search(likely) if likely != query else None) or plain

    def play_album(self, query: str) -> dict | None:
        """Play a whole album. {"title", "artist"}, or None when it isn't found or nothing can play."""
        sp = self._client(write=True)
        if not sp:
            return None
        try:
            title, artist = split_request(query)
            items = [a for a in sp.search(q=query, type="album", limit=10)["albums"]["items"] if a]
            def fit(a: dict) -> float:
                plain = re.sub(r"\s*[\(\[].*$|\s+-\s+.*$", "", a["name"]) or a["name"]
                by = max((artist_alike(artist, x["name"]) for x in a["artists"]), default=0.0) if artist else 0.0
                return alike(title, plain) + by * 0.5 + (0.1 if a.get("album_type") == "album" else 0)
            best = max(items, key=fit, default=None)
            if best is None or fit(best) < 0.75:
                # Misheard, or the name of a song on it ("the album of my favourite song"): go by the song.
                track = self._find(sp, query)
                best = track["album"] if track else best
            if best is None:
                return None
            sp.start_playback(device_id=self._get_device_id(sp), context_uri=best["uri"])
            self._current_cache = None
            return {"title": best["name"], "artist": best["artists"][0]["name"] if best.get("artists") else ""}
        except Exception as e:  # noqa: BLE001 — no device, rate limit: the caller says it couldn't
            self._note_rate_limit(e)
            logger.warning("Album not played: %s", e)
            return None

    def play(self, query: str | None = None, on: str | None = None) -> bool:
        """on: what the user called the device ("phone"). It plays there or not at all, and played_on says where."""
        self.played_on = None
        sp = self._client(write=True)
        if not sp:
            return False
        try:
            devices = sp.devices().get("devices", [])
            if not devices:
                print("[spotify] No devices found — Spotify may not be open")
                return False

            target = self.match_device(devices, on) if on else None
            if on and target is None:
                return False
            device_id = target["id"] if target else self._get_device_id(sp)
            uris = None
            if query:
                track = self._find(sp, query)
                if not track:
                    return False
                uris = [track["uri"]]
                self.started = {"title": track["name"], "artist": track["artists"][0]["name"] if track.get("artists") else "",
                                "asked": query}

            try:
                sp.start_playback(device_id=device_id, uris=uris)
            except Exception as first_err:
                no_device = "NO_ACTIVE_DEVICE" in str(first_err) or "404" in str(first_err)
                if no_device and device_id:
                    # Wake the device then retry
                    self._wake_device(sp, device_id)
                    try:
                        sp.start_playback(device_id=device_id, uris=uris)
                    except Exception:
                        if on:
                            raise
                        sp.start_playback(uris=uris)
                elif on:
                    raise
                else:
                    sp.start_playback(uris=uris)
            self._current_cache = None
            self.played_on = target["name"] if target else None
            if query:
                remember_play(query, self.started["title"], self.started["artist"])
            return True
        except Exception as e:
            print(f"[spotify] Play error: {e}")
            return False

    def queue(self, query: str) -> bool:
        sp = self._client(write=True)
        if not sp or not query:
            return False
        try:
            devices = sp.devices().get("devices", [])
            if not devices:
                print("[spotify] No devices found — Spotify may not be open")
                return False
            device_id = self._get_device_id(sp)
            best = self._find(sp, query)
            if not best:
                return False
            try:
                sp.add_to_queue(best["uri"], device_id=device_id)
            except Exception as first_err:
                no_device = "NO_ACTIVE_DEVICE" in str(first_err) or "404" in str(first_err)
                if no_device and device_id:
                    self._wake_device(sp, device_id)
                    sp.add_to_queue(best["uri"], device_id=device_id)
                else:
                    sp.add_to_queue(best["uri"])
            return True
        except Exception as e:
            print(f"[spotify] Queue error: {e}")
            return False

    # What people call a device → Spotify Connect device types.
    _DEVICE_WORDS = {
        "smartphone": ("phone", "iphone", "mobile", "cell", "android"),
        "computer": ("pc", "computer", "desktop", "laptop", "mac", "windows"),
        "tv": ("tv", "television", "fire tv", "firestick", "fire stick", "chromecast"),
        "speaker": ("speaker", "echo", "alexa", "sonos", "homepod"),
        "tablet": ("tablet", "ipad"),
    }

    @staticmethod
    def match_device(devices: list[dict], target: str) -> dict | None:
        """The device the user means: a name match first ("Alex's Fire TV Stick"), then the type ("my phone")."""
        want = " ".join(target.lower().replace("'s", "").split())
        for d in devices:
            name = d.get("name", "").lower()
            if want and (want in name or name in want):
                return d
        for kind, words in SpotifyService._DEVICE_WORDS.items():
            if any(w in want.split() or w == want for w in words):
                same = [d for d in devices if d.get("type", "").lower() == kind]
                if same:
                    return next((d for d in same if not d.get("is_restricted")), same[0])
        return None

    def transfer(self, target: str) -> dict:
        """Move what's playing to another Spotify Connect device and confirm Spotify reports it there."""
        sp = self._client(write=True)
        if not sp:
            return {"ok": False, "error": "not_connected"}
        try:
            devices = sp.devices().get("devices", [])
        except Exception:
            return {"ok": False, "error": "upstream"}
        device = self.match_device(devices, target)
        if device is None:
            return {"ok": False, "error": "no_device", "devices": [d.get("name") for d in devices]}
        if device.get("is_active"):
            return {"ok": True, "device": device["name"], "already": True}
        try:
            sp.transfer_playback(device_id=device["id"], force_play=True)
            import time
            for _ in range(5):
                time.sleep(0.6)
                now = sp.current_playback()
                if now and now.get("device", {}).get("id") == device["id"]:
                    return {"ok": True, "device": device["name"]}
            return {"ok": False, "error": "not_confirmed", "device": device["name"]}
        except Exception:
            return {"ok": False, "error": "upstream", "device": device["name"]}

    def pause(self) -> bool:
        sp = self._client(write=True)
        if not sp:
            return False
        try:
            sp.pause_playback()
            return True
        except Exception:
            return False

    def next_track(self) -> bool:
        sp = self._client(write=True)
        if not sp:
            return False
        try:
            sp.next_track()
            return True
        except Exception:
            return False

    def prev_track(self) -> bool:
        sp = self._client(write=True)
        if not sp:
            return False
        try:
            sp.previous_track()
            return True
        except Exception:
            return False


spotify_service = SpotifyService()
