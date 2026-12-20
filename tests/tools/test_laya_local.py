"""Laya on any machine: the manager (server/services/laya.py) and the portable service (server/laya_service/serve.py).

Nothing here installs torch or downloads a model: the setup steps are checked by the commands they would run, and
the service's HTTP layer runs with a fake reader.
"""
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from server.services import laya  # noqa: E402

sys.path.insert(0, str(ROOT / "server" / "laya_service"))
import serve  # noqa: E402


class _Proc:
    def __init__(self, alive=True):
        self.alive = alive

    def poll(self):
        return None if self.alive else 1


class WhereLunaAsks(unittest.TestCase):
    def setUp(self):
        self.svc = laya._Service()
        patcher = patch.object(laya, "_service", self.svc)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_another_computer_wins(self):
        self.svc.state, self.svc.proc, self.svc.url, self.svc.token = "ready", _Proc(), "http://127.0.0.1:5", "local"
        with patch.dict("os.environ", {"LAYA_ROUTER_URL": "http://gpu-pc:8890/", "LAYA_ROUTER_TOKEN": "far"}):
            self.assertEqual(laya.endpoint(), ("http://gpu-pc:8890", "far"))
            self.assertEqual(laya.status()["state"], "remote")

    def test_nothing_until_the_local_service_is_ready(self):
        with patch.dict("os.environ", {"LAYA_ROUTER_URL": ""}):
            self.assertIsNone(laya.endpoint())
            self.svc.state, self.svc.proc, self.svc.url, self.svc.token = "starting", _Proc(), "http://127.0.0.1:5", "t"
            self.assertIsNone(laya.endpoint())
            self.svc.state = "ready"
            self.assertEqual(laya.endpoint(), ("http://127.0.0.1:5", "t"))

    def test_a_dead_process_is_not_ready(self):
        self.svc.state, self.svc.proc = "ready", _Proc(alive=False)
        with patch.dict("os.environ", {"LAYA_ROUTER_URL": ""}):
            self.assertIsNone(laya.endpoint())

    def test_turned_off(self):
        with patch.dict("os.environ", {"LAYA_ROUTER_URL": ""}), patch.object(laya.settings, "laya_enabled", False):
            self.assertEqual(laya.status()["state"], "off")
            with patch.object(self.svc, "start") as start:
                laya.start()
            start.assert_not_called()

    def test_start_skips_remote_and_small_machines(self):
        with patch.object(self.svc, "start") as start:
            with patch.dict("os.environ", {"LAYA_ROUTER_URL": "http://gpu-pc:8890"}):
                laya.start()
            with patch.dict("os.environ", {"LAYA_ROUTER_URL": ""}), patch.object(laya.settings, "laya_enabled", True), \
                    patch.object(laya, "enough_memory", return_value=False):
                laya.start()
                self.assertIn("memory", laya.status()["detail"])
            start.assert_not_called()
            with patch.dict("os.environ", {"LAYA_ROUTER_URL": ""}), patch.object(laya.settings, "laya_enabled", True), \
                    patch.object(laya, "enough_memory", return_value=True):
                laya.start()
            start.assert_called_once()


class Setup(unittest.TestCase):
    def test_torch_build_per_machine(self):
        self.assertEqual(laya.torch_args("Darwin", "auto"), ["install", laya.TORCH])
        self.assertEqual(laya.torch_args("Windows", "auto")[-1], "https://download.pytorch.org/whl/cpu")
        self.assertEqual(laya.torch_args("Linux", "cpu")[-1], "https://download.pytorch.org/whl/cpu")
        self.assertEqual(laya.torch_args("Windows", "cuda")[-1], "https://download.pytorch.org/whl/cu128")

    def test_service_runs_local_only_with_the_published_heads(self):
        with patch.object(laya.settings, "laya_device", "auto"), \
                patch.object(laya.settings, "laya_models_repo", "someone/luna-laya"), \
                patch.object(laya.settings, "laya_models_revision", "main"):
            args = laya.service_args(Path("py"), 4321)
        self.assertEqual(args[args.index("--host") + 1], "127.0.0.1")
        self.assertEqual(args[args.index("--port") + 1], "4321")
        self.assertEqual(args[args.index("--device") + 1], "auto")
        self.assertEqual(args[args.index("--repo") + 1], "someone/luna-laya")
        self.assertEqual(args[args.index("--token-file") + 1], str(laya.TOKEN_FILE))
        self.assertIn("-I", args)                                   # isolated: nothing from the working folder

    def test_service_gets_none_of_lunas_secrets(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "sk-x", "LAYA_ROUTER_TOKEN": "t", "HF_HOME": ""}, clear=False):
            import os
            os.environ.pop("HF_HOME")
            env = laya.service_env()
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertNotIn("LAYA_ROUTER_TOKEN", env)
        self.assertEqual(env["HF_HOME"], str(laya.ROOT / "hf"))
        with patch.dict("os.environ", {"HF_HOME": "D:/models"}):
            self.assertEqual(laya.service_env()["HF_HOME"], "D:/models")   # a shared cache is reused

    def test_builds_its_environment_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / "env"
            python = env / ("Scripts/python.exe" if laya.os.name == "nt" else "bin/python")
            ran = []

            def fake_run(args, what):
                ran.append(what)
                if "venv" in args:
                    python.parent.mkdir(parents=True)
                    python.write_text("")

            with patch.object(laya, "ROOT", Path(tmp)), patch.object(laya, "ENV", env), \
                    patch.object(laya, "STAMP", env / ".luna-stamp.json"), patch.object(laya, "_run", fake_run), \
                    patch.object(laya.settings, "laya_python", ""), patch.object(laya.settings, "laya_device", "auto"):
                self.assertEqual(laya.ensure_env(), python)
                self.assertEqual(ran, ["Creating Laya's Python environment", "Updating pip", "Installing torch",
                                       "Installing Laya"])
                ran.clear()
                laya.ensure_env()
                self.assertEqual(ran, [])                           # stamp matches: nothing to do
                with patch.object(laya.settings, "laya_device", "cuda"):
                    laya.ensure_env()                               # asking for CUDA reinstalls torch, keeps the env
                self.assertEqual(ran, ["Updating pip", "Installing torch", "Installing Laya"])

    def test_missing_python_is_said_plainly(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(laya, "ENV", Path(tmp) / "env"), \
                patch.object(laya.settings, "laya_python", str(Path(tmp) / "nope.exe")):
            with self.assertRaises(laya.LayaError) as ctx:
                laya.ensure_env()
        self.assertEqual(ctx.exception.kind, "no_python")

    def test_ships_with_the_app(self):
        self.assertTrue(laya.SERVE.is_file())
        pins = [line for line in laya.REQUIREMENTS.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")]
        self.assertIn("laya==0.5.10", pins)
        self.assertIn("vegaml==0.20.5", pins)
        self.assertFalse([p for p in pins if p.startswith("torch")])   # torch comes first, from the right index
        builder = (ROOT / "interfaces" / "desktop" / "build" / "electron-builder.yml").read_text(encoding="utf-8")
        self.assertIn("from: ../../server", builder)                # server/laya_service rides along


class CallersUseTheManager(unittest.IsolatedAsyncioTestCase):
    async def test_word_rules_while_laya_sets_up(self):
        from server.services import router_shadow
        from server.services.personality import feeling

        with patch.object(laya, "endpoint", return_value=None):
            self.assertIsNone(await feeling._ask("I'm so happy"))
            self.assertIsNone(await router_shadow.ask("play music"))
            self.assertFalse(router_shadow.enabled())
            self.assertEqual((await feeling.read("I'm so happy today")).by, "words")


# ── The service's HTTP layer, with a fake reader ────────────────────────────

class _FakeBrains:
    names = {"router": "router", "feeling": "feeling"}
    device = "cpu"

    def route(self, text):
        return {"choice": "music", "p": 0.97, "abstain": False, "route": "auto"}

    def feel(self, text):
        return {"feeling": "sad", "p": 0.8, "sure": True, "probabilities": {"sad": 0.8, "none": 0.2}}

    def decide(self, text):
        return None

    def load(self):
        return {**self.names, "device": "cpu"}


class Service(unittest.TestCase):
    def setUp(self):
        self.status = serve.Status()
        handler = serve.make_handler(_FakeBrains(), self.status, "secret", threading.Lock())
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path, body=None, token="secret"):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, headers={"X-Router-Token": token})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_health_shows_progress_without_a_token(self):
        self.status.set("loading", "downloading the trained heads")
        code, body = self.call("/health", token="")
        self.assertEqual((code, body["ok"], body["state"]), (200, False, "loading"))

    def test_busy_until_ready(self):
        self.status.set("loading", "loading the Laya reader")
        code, body = self.call("/feeling", {"text": "hi"})
        self.assertEqual((code, body["state"]), (503, "loading"))

    def test_token_required(self):
        self.status.set("ready", "ok")
        self.assertEqual(self.call("/route", {"text": "play music"}, token="wrong")[0], 401)

    def test_answers_when_ready(self):
        self.status.set("ready", "ok")
        code, body = self.call("/route", {"text": "play some lofi"})
        self.assertEqual((code, body["group"], body["model"]), (200, "music", "router"))
        code, body = self.call("/feeling", {"text": "I miss home"})
        self.assertEqual((code, body["feeling"]), (200, "sad"))
        self.assertEqual(self.call("/decide", {"text": "Time: 9:00"})[0], 503)      # no moment head here

    def test_bad_bodies(self):
        self.status.set("ready", "ok")
        self.assertEqual(self.call("/route", {"text": "   "})[0], 400)
        self.assertEqual(self.call("/route", ["not", "an", "object"])[0], 400)
        self.assertEqual(self.call("/nope", {"text": "x"})[0], 404)


class ServiceFiles(unittest.TestCase):
    def test_knows_which_heads_are_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            models = Path(tmp)
            self.assertFalse(serve.have(models, "router"))
            (models / "router").mkdir()
            for f in serve.NEEDED["router"]:
                (models / "router" / f).write_text("{}")
            self.assertFalse(serve.have(models, "router"))          # no questions.json yet
            (models / serve.QUESTIONS).write_text("{}")
            self.assertTrue(serve.have(models, "router"))
            self.assertFalse(serve.have(models, "feeling"))
            self.assertNotIn("questions.json", serve.NEEDED["router"])  # Laya refuses files its manifest doesn't list

    def test_prepare_fails_cleanly_without_heads(self):
        with tempfile.TemporaryDirectory() as tmp:
            brains, status = serve.Brains(Path(tmp), "cpu"), serve.Status()
            serve.prepare(brains, status, repo="", revision="")
        self.assertEqual(status.state, "failed")
        self.assertIn("no trained heads", status.detail)

    def test_download_asks_for_data_files_only(self):
        seen = {}

        class Hub:
            @staticmethod
            def snapshot_download(repo, **kw):
                seen.update(kw, repo=repo)

        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {"huggingface_hub": Hub}):
            serve.download("someone/luna-laya", "main", Path(tmp) / "models")
        self.assertEqual(seen["repo"], "someone/luna-laya")
        self.assertTrue(all(p.endswith((".json", ".npz")) for p in seen["allow_patterns"]))
        self.assertIn("questions.json", seen["allow_patterns"])


if __name__ == "__main__":
    unittest.main()
