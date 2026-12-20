import unittest

import httpx


def _status_error(status: int, body: dict | str) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://127.0.0.1:11434/api/chat")
    if isinstance(body, dict):
        response = httpx.Response(status, json=body, request=request)
    else:
        response = httpx.Response(status, text=body, request=request)
    return httpx.HTTPStatusError(f"Client error '{status}'", request=request, response=response)


class ModelErrorMessageTests(unittest.TestCase):
    def setUp(self):
        from server.services.agent_loop.loop import _model_error
        self.model_error = _model_error

    def test_missing_ollama_model_names_the_model_and_the_fix(self):
        text = self.model_error(_status_error(404, {"error": "model 'llama3.1:8b' not found"}))
        self.assertIn("“llama3.1:8b” isn't installed in Ollama", text)
        self.assertIn("ollama pull llama3.1:8b", text)
        self.assertNotIn("http", text)

    def test_missing_model_reported_mid_stream(self):
        text = self.model_error(RuntimeError("Ollama error: model \"qwen3:4b\" not found, try pulling it first"))
        self.assertIn("ollama pull qwen3:4b", text)

    def test_connection_refused_says_start_ollama(self):
        text = self.model_error(httpx.ConnectError("refused"))
        self.assertIn("start Ollama", text)

    def test_auth_and_rate_limit_are_distinguished(self):
        self.assertIn("API key", self.model_error(_status_error(401, {"error": {"message": "bad key"}})))
        self.assertIn("rate limiting", self.model_error(_status_error(429, {"error": "slow down"})))

    def test_timeout(self):
        self.assertIn("too long", self.model_error(httpx.ReadTimeout("timed out")))

    def test_other_status_shows_provider_detail_without_url(self):
        text = self.model_error(_status_error(500, {"error": "out of memory"}))
        self.assertEqual(text, "The AI model returned an error (500: out of memory).")

    def test_non_json_body(self):
        text = self.model_error(_status_error(502, "Bad Gateway"))
        self.assertEqual(text, "The AI model returned an error (502: Bad Gateway).")


if __name__ == "__main__":
    unittest.main()
