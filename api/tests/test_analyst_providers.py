"""Groq and Gemini clients: wire format, error mapping, and key hygiene. Every HTTP call
goes to an httpx.MockTransport; no request leaves the machine and no real key is used."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest

from analyst.providers import (
    GeminiProvider,
    GroqProvider,
    Message,
    ProviderError,
    ToolCall,
    ToolSpec,
    build_providers,
)
from analyst.replay import RecordingProvider, load_recording, replay_providers
from app.settings import Settings

KEY = "sk-test-SECRET-KEY-should-never-appear-0123456789"
TOOLS = [
    ToolSpec("get_verdict", "Verdict.", {"type": "object", "properties": {}}),
    ToolSpec("get_primary_metric", "Primary.", {"type": "object", "properties": {
        "variant": {"type": "string", "enum": ["treatment"]}}}),
]  # fmt: skip
CONVERSATION = [
    Message("system", "You are a skeptic."),
    Message("user", "Analyze."),
    Message("assistant", None, tool_calls=(
        ToolCall("call_1", "get_verdict", {}, {"thought_signature": "sig-1"}),
        ToolCall("call_2", "get_primary_metric", {"variant": "treatment"}),
    )),
    Message("tool", json.dumps({"call_id": "c1", "result": {"x": 1}}), tool_call_id="call_1",
            name="get_verdict"),
    Message("tool", json.dumps({"call_id": "c2", "result": {"y": 2}}), tool_call_id="call_2",
            name="get_primary_metric"),
]  # fmt: skip


class Capture:
    def __init__(self, status: int = 200, body: Any = None, exc: Exception | None = None) -> None:
        self.status, self.body, self.exc = status, body, exc
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.exc:
            raise self.exc
        if isinstance(self.body, str):
            return httpx.Response(self.status, text=self.body)
        return httpx.Response(self.status, json=self.body)

    @property
    def sent(self) -> dict[str, Any]:
        return dict(json.loads(self.requests[-1].content))


def groq(cap: Capture) -> GroqProvider:
    return GroqProvider(KEY, "openai/gpt-oss-120b", transport=httpx.MockTransport(cap))


def gemini(cap: Capture) -> GeminiProvider:
    return GeminiProvider(KEY, "gemini-3.5-flash-lite", transport=httpx.MockTransport(cap))


GROQ_TOOL_REPLY = {"choices": [{"message": {"content": None, "tool_calls": [
    {"id": "call_9", "type": "function",
     "function": {"name": "get_primary_metric", "arguments": '{"variant": "treatment"}'}}]}}]}  # fmt: skip
GEMINI_TOOL_REPLY = {"candidates": [{"content": {"role": "model", "parts": [
    {"text": "thinking...", "thought": True},
    {"functionCall": {"name": "get_verdict"}, "thoughtSignature": "sig-9"},
    {"functionCall": {"name": "get_primary_metric", "args": {"variant": "treatment"}}}]}}]}  # fmt: skip


def test_groq_request_format() -> None:
    cap = Capture(body={"choices": [{"message": {"content": '{"ok": 1}'}}]})
    reply = groq(cap).complete(CONVERSATION, TOOLS)
    req = cap.requests[0]
    assert str(req.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    body = cap.sent
    assert body["model"] == "openai/gpt-oss-120b" and body["temperature"] == 0
    assert body["max_completion_tokens"] == 2500  # fits Groq's free tokens-per-minute budget
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "tool", "tool"]
    call = body["messages"][2]["tool_calls"][1]
    assert call == {"id": "call_2", "type": "function", "function": {
        "name": "get_primary_metric", "arguments": '{"variant": "treatment"}'}}  # fmt: skip
    assert body["messages"][3] == {"role": "tool", "tool_call_id": "call_1",
                                   "content": CONVERSATION[3].content}  # fmt: skip
    assert body["tools"][1]["function"]["parameters"]["properties"]["variant"]["enum"] == [
        "treatment"
    ]
    assert (reply.provider, reply.text, reply.tool_calls) == ("groq", '{"ok": 1}', ())


def test_groq_tool_call_reply() -> None:
    reply = groq(Capture(body=GROQ_TOOL_REPLY)).complete(CONVERSATION[:2], TOOLS)
    assert reply.tool_calls == (ToolCall("call_9", "get_primary_metric", {"variant": "treatment"}),)


def test_gemini_request_format() -> None:
    cap = Capture(body={"candidates": [{"content": {"parts": [{"text": '{"ok": 1}'}]}}]})
    reply = gemini(cap).complete(CONVERSATION, TOOLS)
    req = cap.requests[0]
    # The key is sent in a header, never in the URL.
    assert str(req.url) == ("https://generativelanguage.googleapis.com/v1beta/models/"
                            "gemini-3.5-flash-lite:generateContent")  # fmt: skip
    assert KEY not in str(req.url) and req.headers["x-goog-api-key"] == KEY
    body = cap.sent
    assert body["systemInstruction"] == {"parts": [{"text": "You are a skeptic."}]}
    assert [c["role"] for c in body["contents"]] == ["user", "model", "user"]
    model_turn = body["contents"][1]["parts"]
    assert model_turn[0] == {"functionCall": {"name": "get_verdict", "args": {}},
                             "thoughtSignature": "sig-1"}  # fmt: skip
    responses = body["contents"][2]["parts"]  # both tool results in one user turn
    assert [p["functionResponse"]["name"] for p in responses] == [
        "get_verdict",
        "get_primary_metric",
    ]
    assert responses[0]["functionResponse"]["response"] == {
        "content": {"call_id": "c1", "result": {"x": 1}}
    }
    decls = body["tools"][0]["functionDeclarations"]
    assert "parameters" not in decls[0] and decls[1]["parameters"]["type"] == "object"
    assert "temperature" not in json.dumps(body)
    assert reply.text == '{"ok": 1}'


def test_gemini_tool_call_reply_keeps_signature_and_skips_thoughts() -> None:
    reply = gemini(Capture(body=GEMINI_TOOL_REPLY)).complete(CONVERSATION[:2], TOOLS)
    assert reply.text is None
    a, b = reply.tool_calls
    assert (a.name, a.arguments, a.meta) == ("get_verdict", {}, {"thought_signature": "sig-9"})
    assert (b.name, b.arguments, b.meta) == ("get_primary_metric", {"variant": "treatment"}, {})


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (429, "rate_limited"),
        (500, "server_error"),
        (503, "server_error"),
        (401, "auth"),
        (403, "auth"),
        (400, "bad_request"),
        (404, "bad_request"),
    ],
)
@pytest.mark.parametrize("make", [groq, gemini])
def test_http_errors_map_to_kinds(make: Any, status: int, kind: str) -> None:
    cap = Capture(status=status, body={"error": {"message": f"bad key {KEY}"}})
    with pytest.raises(ProviderError) as e:
        make(cap).complete(CONVERSATION[:2], TOOLS)
    assert (e.value.kind, e.value.status) == (kind, status)
    assert KEY not in str(e.value) and KEY not in repr(e.value)


@pytest.mark.parametrize(
    ("exc", "kind"),
    [(httpx.ReadTimeout("slow"), "timeout"), (httpx.ConnectError("down"), "network")],
)
@pytest.mark.parametrize("make", [groq, gemini])
def test_transport_errors(make: Any, exc: Exception, kind: str) -> None:
    with pytest.raises(ProviderError) as e:
        make(Capture(exc=exc)).complete(CONVERSATION[:2], TOOLS)
    assert e.value.kind == kind and e.value.__cause__ is None


@pytest.mark.parametrize(
    "body",
    ["not json", [], {}, {"choices": []}, {"choices": [{"message": {"content": "  "}}]},
     {"choices": [{"message": {"tool_calls": [{"id": "x", "function": {"name": "t",
                                                                       "arguments": "{bad"}}]}}]},
     {"choices": [{"message": {"tool_calls": [{"id": "x", "function": {"name": "t",
                                                                       "arguments": "[1]"}}]}}]}],
)  # fmt: skip
def test_groq_malformed(body: Any) -> None:
    with pytest.raises(ProviderError) as e:
        groq(Capture(body=body)).complete(CONVERSATION[:2], TOOLS)
    assert e.value.kind == "malformed"


@pytest.mark.parametrize(
    "body",
    [{}, {"candidates": []}, {"candidates": [{"content": {"parts": []}}]},
     {"candidates": [{"finishReason": "SAFETY"}]},
     {"candidates": [{"content": {"parts": [{"text": "x", "thought": True}]}}]}],
)  # fmt: skip
def test_gemini_malformed(body: Any) -> None:
    with pytest.raises(ProviderError) as e:
        gemini(Capture(body=body)).complete(CONVERSATION[:2], TOOLS)
    assert e.value.kind == "malformed"


def test_keys_never_appear_in_repr_settings_or_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    p = groq(Capture(status=429, body={}))
    with pytest.raises(ProviderError):
        p.complete(CONVERSATION[:2], TOOLS)
    s = Settings(database_url="postgresql://x", groq_api_key=KEY, gemini_api_key=KEY)
    for text in (repr(p), repr(gemini(Capture())), repr(s), str(s), caplog.text):
        assert KEY not in text


def test_build_providers_order_and_missing_keys() -> None:
    base = {"database_url": "postgresql://x"}
    assert build_providers(Settings(**base)) == []
    both = build_providers(Settings(**base, groq_api_key=KEY, gemini_api_key=KEY))
    assert [p.name for p in both] == ["groq", "gemini"]
    assert [p.model for p in both] == ["openai/gpt-oss-120b", "gemini-3.5-flash-lite"]
    only = build_providers(Settings(**base, gemini_api_key=KEY, gemini_model="gemini-x"))
    assert [(p.name, p.model) for p in only] == [("gemini", "gemini-x")]


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    monkeypatch.setenv("GROQ_API_KEY", KEY)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_MODEL", "llama-x")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    s = Settings.from_env()
    assert s.groq_api_key == KEY and s.gemini_api_key is None
    assert s.groq_model == "llama-x" and s.gemini_model == "gemini-3.5-flash-lite"


@pytest.mark.parametrize(("key", "model"), [("", "m"), (KEY, "../../etc"), (KEY, "a b")])
def test_constructor_validation(key: str, model: str) -> None:
    with pytest.raises(ValueError) as e:
        GroqProvider(key, model)
    assert KEY not in str(e.value)


def test_recording_round_trips_through_replay(tmp_path: Any) -> None:
    log: list[dict[str, Any]] = []
    failing = RecordingProvider(groq(Capture(status=429, body={})), log)
    working = RecordingProvider(gemini(Capture(body=GEMINI_TOOL_REPLY)), log)
    with pytest.raises(ProviderError):
        failing.complete(CONVERSATION[:2], TOOLS)
    live = working.complete(CONVERSATION[:2], TOOLS)
    assert [e.get("error") for e in log] == ["rate_limited", None]
    path = tmp_path / "rec.json"
    path.write_text(json.dumps({"replies": log}))
    g, m = replay_providers(load_recording(path))
    with pytest.raises(ProviderError):
        g.complete([], [])
    assert m.complete([], []) == live
    assert m.model == "gemini-3.5-flash-lite"


def test_rate_limit_carries_retry_after() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "7"}, json={})

    with pytest.raises(ProviderError) as e:
        GroqProvider(KEY, "m", transport=httpx.MockTransport(handler)).complete([], [])
    assert e.value.retry_after == 7.0
    with pytest.raises(ProviderError) as e:
        groq(Capture(status=429, body={})).complete([], [])
    assert e.value.retry_after is None


def test_eval_retrying_provider_waits_out_rate_limits() -> None:
    from analyst.eval.harness import RetryingProvider

    waits: list[float] = []
    inner = replay_providers([
        {"provider": "groq", "error": "rate_limited", "status": 429},
        {"provider": "groq", "error": "rate_limited", "status": 429},
        {"provider": "groq", "model": "m", "text": "ok", "tool_calls": []},
        {"provider": "groq", "error": "server_error", "status": 503},
        {"provider": "groq", "model": "m", "text": "ok2", "tool_calls": []},
        {"provider": "groq", "error": "auth", "status": 401},
    ])[0]  # fmt: skip
    p = RetryingProvider(inner, retries=2, default_wait=3.0, sleep=waits.append)
    assert p.complete([], []).text == "ok" and waits == [3.0, 3.0]
    # A transient 5xx is retried too; then it succeeds.
    assert p.complete([], []).text == "ok2" and waits == [3.0, 3.0, 3.0]
    with pytest.raises(ProviderError) as e:  # anything else propagates at once
        p.complete([], [])
    assert e.value.kind == "auth" and waits == [3.0, 3.0, 3.0]

    class _Daily:
        name, model = "groq", "m"

        def complete(self, m: object, t: object, s: object = None) -> object:
            raise ProviderError("groq", "rate_limited", 429, retry_after=91.0)

    with pytest.raises(ProviderError):  # a daily quota: no waiting, fall back at once
        RetryingProvider(_Daily(), sleep=waits.append).complete([], [])  # type: ignore[arg-type]
    assert waits == [3.0, 3.0, 3.0]  # no wait added
    exhausted = RetryingProvider(
        replay_providers([{"provider": "groq", "error": "rate_limited", "status": 429}] * 2)[0],
        retries=1, sleep=waits.append,
    )  # fmt: skip
    with pytest.raises(ProviderError):
        exhausted.complete([], [])


def test_gemini_sends_the_response_schema_and_reports_tokens() -> None:
    from analyst.schema import response_schema

    body = {"candidates": [{"content": {"parts": [{"text": '{"ok": 1}'}]}}],
            "usageMetadata": {"totalTokenCount": 1234}}  # fmt: skip
    cap = Capture(body=body)
    reply = gemini(cap).complete(CONVERSATION, TOOLS, response_schema("analysis"))
    cfg = cap.sent["generationConfig"]
    assert cfg["responseMimeType"] == "application/json"
    assert cfg["responseJsonSchema"]["properties"]["verdict"]["enum"][0] == "Launch"
    assert "functionDeclarations" in cap.sent["tools"][0]  # together with function calling
    assert reply.tokens == 1234
    gemini(cap).complete(CONVERSATION, TOOLS)
    assert "generationConfig" not in cap.sent


def test_groq_never_sends_a_schema_with_tools_and_reports_tokens() -> None:
    from analyst.schema import response_schema

    cap = Capture(body={"choices": [{"message": {"content": "{}"}}],
                        "usage": {"total_tokens": 987}})  # fmt: skip
    reply = groq(cap).complete(CONVERSATION, TOOLS, response_schema("analysis"))
    assert "response_format" not in cap.sent  # Groq: structured outputs + tools unsupported
    assert reply.tokens == 987
    cap = Capture(
        body={"choices": [{"message": {"content": "{}"}}], "usage": {"total_tokens": True}}
    )
    assert groq(cap).complete(CONVERSATION, TOOLS).tokens is None


def test_response_schema_matches_the_validators() -> None:
    import json as _json

    from analyst.schema import AnalysisOutput, response_schema

    for job in ("analysis", "critique"):
        s = response_schema(job)
        assert "$ref" not in _json.dumps(s) and "$defs" not in s
        assert s["additionalProperties"] is False
    s = response_schema("analysis")
    claim = s["properties"]["claims"]["items"]
    assert claim["required"] == ["text", "basis", "evidence"]
    assert claim["properties"]["evidence"]["items"]["required"] == ["call_id", "path"]
    assert set(s["properties"]) == set(AnalysisOutput.model_fields)
    finding = response_schema("critique")["properties"]["findings"]["items"]
    assert set(finding["properties"]["category"]["enum"]) >= {"underpowered", "gameable_metric"}
