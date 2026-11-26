"""LLM provider clients behind one interface: Groq (primary) and Gemini (fallback), D-031.

Both are called over plain HTTPS with httpx; no vendor SDK. Keys come from Settings (the
environment / .env) and are never logged, put in a URL, repr'd or included in an error
message. A `ProviderError` says only which provider failed and how (rate limited, server
error, timeout, ...). The runner (`analyst.runner`) moves to the next provider on any
`ProviderError`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol

import httpx

if TYPE_CHECKING:
    from app.settings import Settings

Role = Literal["system", "user", "assistant", "tool"]
ErrorKind = Literal[
    "rate_limited", "server_error", "timeout", "network", "auth", "bad_request", "malformed"
]

TIMEOUT_SECONDS = 60.0
# Output cap. Groq counts the requested output budget against its free-tier tokens-per-
# minute limit (8,000 for gpt-oss-120b), so the model default (far larger) is refused
# outright. The answer schema caps an analysis at about 1,000 tokens; the rest leaves room
# for the model's reasoning.
MAX_OUTPUT_TOKENS = 2500
_MODEL_NAME = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    # Provider-specific data that must be sent back unchanged (Gemini thought signatures).
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Message:
    role: Role
    content: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None  # role "tool": the call this answers
    name: str | None = None  # role "tool": the tool's name


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema object


@dataclass(frozen=True)
class Reply:
    provider: str
    model: str
    text: str | None
    tool_calls: tuple[ToolCall, ...] = ()
    tokens: int | None = None  # total tokens the provider billed for this call


class ProviderError(Exception):
    """A provider call failed. The message never contains a key or a response body."""

    def __init__(
        self,
        provider: str,
        kind: ErrorKind,
        status: int | None = None,
        retry_after: float | None = None,
        code: str | None = None,
    ) -> None:
        self.provider = provider
        self.kind = kind
        self.status = status
        self.retry_after = retry_after  # seconds, from a 429's Retry-After header
        self.code = code  # the provider's short error code, e.g. "tool_use_failed"
        detail = ", ".join(x for x in (f"HTTP {status}" if status else "", code or "") if x)
        super().__init__(f"{provider}: {kind}" + (f" ({detail})" if detail else ""))


class AnalystUnavailableError(Exception):
    """No provider could answer (none configured, or every one failed)."""

    def __init__(self, failures: Sequence[str]) -> None:
        self.failures = list(failures)
        detail = "; ".join(self.failures) or "no provider is configured"
        super().__init__(f"AI analyst unavailable: {detail}")


class Provider(Protocol):
    name: str
    model: str

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        response_schema: dict[str, Any] | None = None,
    ) -> Reply:
        """`response_schema`: the JSON Schema the final answer must follow, for providers
        with native structured output alongside tools (D-041)."""
        ...


def _retry_after(res: httpx.Response) -> float | None:
    try:
        value = float(res.headers.get("retry-after", ""))
    except ValueError:
        return None
    return value if value >= 0 else None


_ERROR_CODE = re.compile(r"^[A-Za-z_]{1,40}$")


def _error_code(res: httpx.Response) -> str | None:
    """The provider's error code identifier, and nothing else from the body: messages can
    echo request content. Only short [A-Za-z_] identifiers pass, so nothing else leaks."""
    try:
        err = res.json().get("error", {})
    except (ValueError, AttributeError):
        return None
    if not isinstance(err, dict):
        return None
    code = err.get("code") if isinstance(err.get("code"), str) else err.get("status")
    return code if isinstance(code, str) and _ERROR_CODE.match(code) else None


def _post(
    provider: str, client: httpx.Client, url: str, headers: dict[str, str], body: dict[str, Any]
) -> dict[str, Any]:
    try:
        res = client.post(url, headers=headers, json=body)
    except httpx.TimeoutException:
        raise ProviderError(provider, "timeout") from None
    except httpx.HTTPError:
        raise ProviderError(provider, "network") from None
    status = res.status_code
    if status == 429:
        raise ProviderError(provider, "rate_limited", status, _retry_after(res), _error_code(res))
    if status in (401, 403):
        raise ProviderError(provider, "auth", status)
    if status >= 500:
        raise ProviderError(provider, "server_error", status)
    if status >= 400:
        raise ProviderError(provider, "bad_request", status, code=_error_code(res))
    try:
        data = res.json()
    except ValueError:
        raise ProviderError(provider, "malformed", status) from None
    if not isinstance(data, dict):
        raise ProviderError(provider, "malformed", status)
    return data


class _HttpProvider:
    name = "base"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        if not api_key:
            raise ValueError(f"{self.name}: an API key is required")
        # The model name goes into Gemini's URL path: no traversal segments.
        if not _MODEL_NAME.match(model) or ".." in model or model.startswith("/"):
            raise ValueError(f"{self.name}: invalid model name")
        self._api_key = api_key
        self.model = model
        self._client = httpx.Client(transport=transport, timeout=timeout)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(model={self.model!r})"


# --- Groq (OpenAI-compatible chat completions) ------------------------------------------


def _openai_message(m: Message) -> dict[str, Any]:
    if m.role == "tool":
        return {"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content or ""}
    out: dict[str, Any] = {"role": m.role, "content": m.content}
    if m.tool_calls:
        out["tool_calls"] = [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
            }
            for c in m.tool_calls
        ]
    return out


class GroqProvider(_HttpProvider):
    name = "groq"
    url = "https://api.groq.com/openai/v1/chat/completions"

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        response_schema: dict[str, Any] | None = None,
    ) -> Reply:
        # Groq's structured outputs don't support tool use, and every analyst turn offers
        # tools, so `response_schema` is not sent: the answer's JSON is specified in the
        # prompt and validated in code instead (D-041).
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [_openai_message(m) for m in messages],
            "temperature": 0,
            "max_completion_tokens": MAX_OUTPUT_TOKENS,
        }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name, "description": t.description, "parameters": t.parameters,
                    },
                }
                for t in tools
            ]  # fmt: skip
        data = _post(
            self.name, self._client, self.url,
            {"Authorization": f"Bearer {self._api_key}"}, body,
        )  # fmt: skip
        try:
            msg = data["choices"][0]["message"]
            calls = tuple(
                ToolCall(
                    id=str(c["id"]),
                    name=str(c["function"]["name"]),
                    arguments=_arguments(c["function"].get("arguments")),
                )
                for c in (msg.get("tool_calls") or [])
            )
            text = msg.get("content")
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError(self.name, "malformed") from None
        if not calls and not (isinstance(text, str) and text.strip()):
            raise ProviderError(self.name, "malformed")
        tokens = _int((data.get("usage") or {}).get("total_tokens"))
        return Reply(self.name, self.model, text if isinstance(text, str) else None, calls,
                     tokens)  # fmt: skip


def _arguments(raw: Any) -> dict[str, Any]:
    if raw in (None, ""):
        return {}
    parsed = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(parsed, dict):
        raise ValueError("tool arguments must be an object")
    return parsed


# --- Gemini (generateContent with function declarations) --------------------------------


def _gemini_contents(messages: Sequence[Message]) -> tuple[str, list[dict[str, Any]]]:
    system = "\n\n".join(m.content or "" for m in messages if m.role == "system")
    contents: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        if m.role == "user":
            contents.append({"role": "user", "parts": [{"text": m.content or ""}]})
        elif m.role == "assistant":
            parts: list[dict[str, Any]] = [{"text": m.content}] if m.content else []
            for c in m.tool_calls:
                part: dict[str, Any] = {"functionCall": {"name": c.name, "args": c.arguments}}
                if "thought_signature" in c.meta:
                    part["thoughtSignature"] = c.meta["thought_signature"]
                parts.append(part)
            contents.append({"role": "model", "parts": parts})
        else:
            part = {
                "functionResponse": {
                    "name": m.name or "",
                    "response": {"content": json.loads(m.content or "null")},
                }
            }
            # Consecutive tool results go back as one user turn.
            if (
                contents
                and contents[-1]["role"] == "user"
                and "functionResponse" in (contents[-1]["parts"][0])
            ):
                contents[-1]["parts"].append(part)
            else:
                contents.append({"role": "user", "parts": [part]})
    return system, contents


def _gemini_declaration(t: ToolSpec) -> dict[str, Any]:
    out: dict[str, Any] = {"name": t.name, "description": t.description}
    if t.parameters.get("properties"):
        out["parameters"] = t.parameters
    return out


class GeminiProvider(_HttpProvider):
    name = "gemini"
    base = "https://generativelanguage.googleapis.com/v1beta/models"

    def complete(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        response_schema: dict[str, Any] | None = None,
    ) -> Reply:
        system, contents = _gemini_contents(messages)
        body: dict[str, Any] = {"contents": contents}
        if response_schema is not None:
            # Native structured output; Gemini accepts it together with function calling.
            body["generationConfig"] = {
                "responseMimeType": "application/json",
                "responseJsonSchema": response_schema,
            }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [{"functionDeclarations": [_gemini_declaration(t) for t in tools]}]
        # The key goes in a header, never the URL, so it can't end up in a log line.
        data = _post(
            self.name, self._client, f"{self.base}/{self.model}:generateContent",
            {"x-goog-api-key": self._api_key}, body,
        )  # fmt: skip
        try:
            parts = data["candidates"][0]["content"]["parts"]
            texts: list[str] = []
            calls: list[ToolCall] = []
            for i, p in enumerate(parts):
                if "functionCall" in p:
                    fc = p["functionCall"]
                    meta = (
                        {"thought_signature": p["thoughtSignature"]}
                        if ("thoughtSignature" in p)
                        else {}
                    )
                    calls.append(ToolCall(f"gemini-{i}", str(fc["name"]),
                                          _arguments(fc.get("args")), meta))  # fmt: skip
                elif isinstance(p.get("text"), str) and not p.get("thought"):
                    texts.append(p["text"])
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError(self.name, "malformed") from None
        text = "".join(texts)
        if not calls and not text.strip():
            raise ProviderError(self.name, "malformed")
        tokens = _int((data.get("usageMetadata") or {}).get("totalTokenCount"))
        return Reply(self.name, self.model, text or None, tuple(calls), tokens)


def _int(x: Any) -> int | None:
    return int(x) if isinstance(x, int) and not isinstance(x, bool) and x >= 0 else None


def build_providers(settings: Settings) -> list[Provider]:
    """Groq first, then Gemini; a provider without a key is left out."""
    out: list[Provider] = []
    if settings.groq_api_key:
        out.append(GroqProvider(settings.groq_api_key, settings.groq_model))
    if settings.gemini_api_key:
        out.append(GeminiProvider(settings.gemini_api_key, settings.gemini_model))
    return out
