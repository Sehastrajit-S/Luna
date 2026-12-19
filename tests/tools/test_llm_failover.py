"""LLM routing: which model a call goes to, per-request failover, and native tool calling on every
provider that supports it."""
from __future__ import annotations

import asyncio
import json
import unittest
from unittest import mock

import httpx

from tests.tools import _bootstrap  # noqa: F401

from server.services.llm.targets import Target

LOCAL = Target("ollama", "qwen3:8b", "http://10.0.0.1:11434")
FRIEND = Target("ollama", "qwen3:14b", "http://10.0.0.2:11434")
CLOUD = Target("openai-compatible", "gpt-4o-mini", "https://api.example.com/v1", "sk-test")
CLAUDE = Target("anthropic", "claude-sonnet-4-5", "https://api.anthropic.com", "sk-ant")
TOOLS = [{"type": "function", "function": {"name": "web_search", "description": "Search the web",
                                           "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}}}]


class RoutingTestBase(unittest.TestCase):
    def setUp(self) -> None:
        from server.services.llm import targets
        targets._down_until.clear()
        self.addCleanup(targets._down_until.clear)

    def patch_settings(self, **values) -> None:
        from server.config import settings
        for name, value in values.items():
            p = mock.patch.object(settings, name, value)
            p.start()
            self.addCleanup(p.stop)


class ChainTests(RoutingTestBase):
    def test_no_cloud_fallback_unless_configured(self) -> None:
        from server.services.llm.targets import chain
        self.patch_settings(llm_provider="ollama", ollama_model="qwen3:8b", ollama_base_url="http://10.0.0.1:11434",
                            llm_auto_select=False, llm_fallback_chain="", openai_api_key="sk-test",
                            openai_base_url="https://api.example.com/v1", openai_model="gpt-4o-mini")
        self.assertEqual([t.provider for t in chain()], ["ollama"])       # chats stay local
        self.patch_settings(llm_fallback_chain="openai-compatible, google")
        self.patch_settings(google_api_key="")
        self.assertEqual([t.provider for t in chain()], ["ollama", "openai-compatible"])   # google has no key

    def test_recently_failed_targets_are_skipped_but_never_all(self) -> None:
        from server.services.llm import targets
        self.patch_settings(llm_provider="ollama", ollama_model="qwen3:8b", ollama_base_url="http://10.0.0.1:11434",
                            llm_auto_select=False, llm_fallback_chain="openai-compatible", openai_api_key="sk-test",
                            openai_base_url="https://api.example.com/v1", openai_model="gpt-4o-mini")
        local = targets.chain()[0]
        targets.mark_failed(local)
        self.assertEqual([t.provider for t in targets.chain()], ["openai-compatible"])
        targets.mark_failed(targets.chain()[0])
        self.assertEqual(len(targets.chain()), 2)                          # all down: try them all anyway
        targets.mark_ok(local)
        self.assertEqual(targets.chain()[0].provider, "ollama")

    def test_tool_chain_drops_providers_without_native_tools(self) -> None:
        from server.services.llm.targets import chain
        self.patch_settings(llm_provider="google", google_api_key="g", google_model="gemini-2.0-flash",
                            llm_auto_select=False, llm_fallback_chain="anthropic", anthropic_api_key="sk-ant")
        self.assertEqual([t.provider for t in chain(tools=True)], ["anthropic"])

    def test_selector_choice_comes_first_then_other_servers(self) -> None:
        from server.services.llm import selector, targets
        self.patch_settings(llm_auto_select=True, llm_fallback_chain="", llm_fallback_provider="",
                            llm_ollama_servers="http://10.0.0.1:11434,http://10.0.0.2:11434")
        old = selector.state
        self.addCleanup(setattr, selector, "state", old)
        selector.state = selector.SelectorState(
            source="ollama", provider="ollama", server=FRIEND.base_url, model=FRIEND.model,
            candidates=[selector.Candidate(LOCAL.base_url, LOCAL.model, 8.2, True),
                        selector.Candidate(FRIEND.base_url, FRIEND.model, 14.8, True)])
        self.assertEqual([t.base_url for t in targets.chain()], [FRIEND.base_url, LOCAL.base_url])
        self.assertEqual(targets.ollama_base_url(), FRIEND.base_url)


class FailoverTests(RoutingTestBase):
    def run_stream(self, behaviours: dict):
        from server.services.llm.client import LLMClient

        calls = []

        def stream_for(target, *_a, **_k):
            calls.append(target)
            return behaviours[target.key]()

        async def read():
            return "".join([t async for t in LLMClient().stream_chat([{"role": "user", "content": "hi"}], "sys")])

        with mock.patch("server.services.llm.client.chain", return_value=[LOCAL, CLOUD]), \
                mock.patch("server.services.llm.client.stream_for", side_effect=stream_for):
            return asyncio.run(read()), calls

    def test_switches_to_the_next_target_before_any_output(self) -> None:
        from server.services.llm import targets

        async def down():
            raise httpx.ConnectError("refused")
            yield  # pragma: no cover

        async def ok():
            yield "from the cloud"

        reply, calls = self.run_stream({LOCAL.key: down, CLOUD.key: ok})
        self.assertEqual(reply, "from the cloud")
        self.assertEqual(calls, [LOCAL, CLOUD])
        self.assertFalse(targets.is_healthy(LOCAL))
        self.assertTrue(targets.is_healthy(CLOUD))

    def test_never_switches_mid_answer(self) -> None:
        async def dies():
            yield "Half an ans"
            raise httpx.ReadTimeout("stalled")

        async def ok():  # pragma: no cover - must not be called
            yield "other"

        with self.assertRaises(httpx.ReadTimeout):
            self.run_stream({LOCAL.key: dies, CLOUD.key: ok})

    def test_complete_fails_over_and_raises_when_all_fail(self) -> None:
        from server.services.llm.client import LLMClient

        async def complete_for(target, *_a):
            if target is LOCAL:
                raise httpx.HTTPStatusError("busy", request=httpx.Request("POST", "http://x"),
                                            response=httpx.Response(503))
            return "answer"

        with mock.patch("server.services.llm.client.chain", return_value=[LOCAL, CLOUD]), \
                mock.patch("server.services.llm.client.complete_for", side_effect=complete_for):
            self.assertEqual(asyncio.run(LLMClient().complete("q")), "answer")
        with mock.patch("server.services.llm.client.chain", return_value=[LOCAL]), \
                mock.patch("server.services.llm.client.complete_for", side_effect=complete_for):
            with self.assertRaises(httpx.HTTPStatusError):
                asyncio.run(LLMClient().complete("q"))

    def test_nothing_configured_is_a_clear_error(self) -> None:
        from server.services.llm.client import LLMClient, NoModelAvailable
        self.patch_settings(llm_provider="anthropic", anthropic_api_key="", llm_auto_select=False,
                            llm_fallback_chain="")
        with self.assertRaisesRegex(NoModelAvailable, "anthropic"):
            asyncio.run(LLMClient().complete("q"))

    def test_failure_reasons_are_short_and_secret_free(self) -> None:
        from server.services.llm.client import describe_failure
        req = httpx.Request("POST", "https://api.example.com/v1/chat?key=SECRET")
        self.assertEqual(describe_failure(httpx.HTTPStatusError("x", request=req, response=httpx.Response(429))),
                         "rate limited (429)")
        self.assertEqual(describe_failure(httpx.ConnectError("x")), "unreachable")


def _sse(*events) -> bytes:
    return "".join(f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in events).encode()


class ToolCallingTests(RoutingTestBase):
    def step(self, targets_, handler):
        from server.services.llm import tool_calling

        tokens: list[str] = []

        async def on_token(t):
            tokens.append(t)

        real = httpx.AsyncClient
        with mock.patch("server.services.llm.tool_calling.chain", return_value=targets_), \
                mock.patch("httpx.AsyncClient", side_effect=lambda **kw: real(transport=httpx.MockTransport(handler), **kw)):
            turn = asyncio.run(tool_calling.chat_step(
                [{"role": "system", "content": "You are Luna."}, {"role": "user", "content": "weather in Porto?"}],
                TOOLS, on_token=on_token))
        return turn, tokens

    def test_openai_protocol_tool_calls_arrive_in_fragments(self) -> None:
        seen = {}

        def handler(request):
            seen.update(json.loads(request.content))
            return httpx.Response(200, content=_sse(
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1",
                                                        "function": {"name": "web_search", "arguments": "{\"que"}}]}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "ry\": \"Porto weather\"}"}}]}}]},
                "[DONE]"))

        turn, _ = self.step([CLOUD], handler)
        self.assertEqual([(c.id, c.name, c.args) for c in turn.tool_calls],
                         [("call_1", "web_search", {"query": "Porto weather"})])
        self.assertEqual(seen["tools"], TOOLS)
        self.assertEqual(turn.prompt_tokens, 0)          # cloud: no local-window bookkeeping

    def test_anthropic_tool_use_blocks(self) -> None:
        seen = {}

        def handler(request):
            seen.update(json.loads(request.content))
            return httpx.Response(200, content=_sse(
                {"type": "message_start", "message": {"usage": {"input_tokens": 120}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Checking."}},
                {"type": "content_block_start", "index": 1,
                 "content_block": {"type": "tool_use", "id": "toolu_1", "name": "web_search"}},
                {"type": "content_block_delta", "index": 1,
                 "delta": {"type": "input_json_delta", "partial_json": "{\"query\": \"Porto\"}"}},
                {"type": "message_delta", "usage": {"output_tokens": 30}},
                {"type": "message_stop"}))

        turn, tokens = self.step([CLAUDE], handler)
        self.assertEqual(tokens, ["Checking."])
        self.assertEqual([(c.id, c.name, c.args) for c in turn.tool_calls], [("toolu_1", "web_search", {"query": "Porto"})])
        self.assertEqual(seen["system"], "You are Luna.")
        self.assertEqual(seen["tools"][0]["input_schema"]["properties"], {"query": {"type": "string"}})

    def test_step_fails_over_when_the_local_server_is_down(self) -> None:
        def handler(request):
            if request.url.host == "10.0.0.1":
                raise httpx.ConnectError("refused", request=request)
            return httpx.Response(200, content=_sse({"choices": [{"delta": {"content": "Sunny."}}]}, "[DONE]"))

        turn, tokens = self.step([LOCAL, CLOUD], handler)
        self.assertEqual((turn.content, tokens), ("Sunny.", ["Sunny."]))


class MessageConversionTests(unittest.TestCase):
    CONVERSATION = [
        {"role": "system", "content": "You are Luna."},
        {"role": "user", "content": "weather?"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call.1", "type": "function", "function": {"name": "web_search", "arguments": {"query": "x"}}}]},
        {"role": "tool", "tool_call_id": "call.1", "tool_name": "web_search", "content": "Sunny"},
        {"role": "user", "content": "Use it."},
    ]

    def test_openai_shape(self) -> None:
        from server.services.llm.tool_calling import to_openai_messages
        out = to_openai_messages(self.CONVERSATION)
        self.assertEqual(out[2]["tool_calls"][0]["function"]["arguments"], '{"query": "x"}')   # a JSON string
        self.assertIsNone(out[2]["content"])
        self.assertEqual(out[3], {"role": "tool", "tool_call_id": "call.1", "content": "Sunny"})  # no tool_name

    def test_anthropic_shape(self) -> None:
        from server.services.llm.tool_calling import to_anthropic
        system, out = to_anthropic(self.CONVERSATION)
        self.assertEqual(system, "You are Luna.")
        self.assertEqual([m["role"] for m in out], ["user", "assistant", "user"])       # alternating
        self.assertEqual(out[1]["content"], [{"type": "tool_use", "id": "call_1", "name": "web_search",
                                              "input": {"query": "x"}}])
        self.assertEqual(out[2]["content"][0], {"type": "tool_result", "tool_use_id": "call_1", "content": "Sunny"})
        self.assertEqual(out[2]["content"][1], {"type": "text", "text": "Use it."})       # merged into one turn

    def test_agent_loop_runs_on_any_tool_capable_primary(self) -> None:
        from server.config import settings
        from server.services.llm.tool_calling import native_tools_supported
        with mock.patch.object(settings, "agent_loop_enabled", True), \
                mock.patch("server.services.llm.tool_calling.primary", return_value=CLAUDE):
            self.assertTrue(native_tools_supported())
        with mock.patch.object(settings, "agent_loop_enabled", True), \
                mock.patch("server.services.llm.tool_calling.primary",
                           return_value=Target("google", "gemini", "", "g", tools=False)):
            self.assertFalse(native_tools_supported())


if __name__ == "__main__":
    unittest.main()
