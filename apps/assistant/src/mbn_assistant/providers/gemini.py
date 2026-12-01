"""Google Gemini through the official ``google-genai`` SDK, with automatic function calling switched off.

The app runs its own tool loop, so this adapter only converts messages both ways:
- a model turn that came from Gemini is sent back as Gemini returned it (``Message.raw``), because Gemini 3
  models need their thought signatures back with each function call;
- tool results go back as ``function_response`` parts with the call's id;
- rate limits (429), server errors (5xx), requests over the time limit and network failures (no connection, DNS)
  become ``ProviderBusy`` after a retry, so the fallback model or a saved answer takes over.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from google import genai
from google.genai import errors, types

from mbn_assistant.providers.base import Message, ProviderBusy, ToolCall, ToolSpec, with_retries


@dataclass(frozen=True)
class ModelInfo:
    name: str
    display_name: str
    input_token_limit: int | None


class GeminiModel:
    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        client: Any = None,
        attempts: int = 2,
        sleep: Callable[[float], None] | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        """``timeout_s`` per request: under high demand Gemini can hold a request for minutes, so give up and say busy."""
        if client is None:
            client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_s * 1000)))
        self.client = client
        self.model = model
        self.name = model
        self.attempts = attempts
        self.sleep = sleep

    def generate(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> Message:
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=0.2,
            tools=[types.Tool(function_declarations=[_declaration(t) for t in tools])] if tools else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        contents = [_content(m) for m in messages]

        def call() -> types.GenerateContentResponse:
            try:
                r: types.GenerateContentResponse = self.client.models.generate_content(
                    model=self.model, contents=contents, config=config
                )
                return r
            except errors.ClientError as e:
                if e.code == 429:
                    raise ProviderBusy(f"rate limited ({e.code} {e.status}): {(e.message or '')[:200]}") from e
                raise
            except errors.ServerError as e:
                raise ProviderBusy(f"server error ({e.code} {e.status})") from e
            except Exception as e:
                if _is_a(e, "TimeoutException"):
                    raise ProviderBusy("no answer within the time limit") from e
                if _is_a(e, "TransportError"):  # no network, DNS failure, connection reset
                    raise ProviderBusy(f"network error ({type(e).__name__})") from e
                raise

        if self.sleep is None:
            response = with_retries(call, attempts=self.attempts)
        else:
            response = with_retries(call, attempts=self.attempts, sleep=self.sleep)
        return _message(response)


def _is_a(e: Exception, name: str) -> bool:
    """Is ``e`` an httpx or httpx2 error of this kind? The SDK may use either library: match by class name, not import."""
    return any(c.__name__ == name for c in type(e).__mro__)


def _declaration(t: ToolSpec) -> types.FunctionDeclaration:
    return types.FunctionDeclaration(name=t.name, description=t.description, parameters_json_schema=t.parameters)


def _content(m: Message) -> types.Content:
    if m.role == "user":
        return types.Content(role="user", parts=[types.Part.from_text(text=m.text)])
    if m.role == "tool":
        parts = []
        for r in m.tool_results:
            fr = types.FunctionResponse(id=r.call.id, name=r.call.name, response=r.payload)
            parts.append(types.Part(function_response=fr))
        return types.Content(role="user", parts=parts)
    if isinstance(m.raw, types.Content):
        return m.raw
    parts = [types.Part.from_text(text=m.text)] if m.text else []
    parts += [types.Part(function_call=types.FunctionCall(id=c.id, name=c.name, args=c.args)) for c in m.tool_calls]
    return types.Content(role="model", parts=parts)


def _message(response: types.GenerateContentResponse) -> Message:
    content = response.candidates[0].content if response.candidates else None
    parts = (content.parts if content else None) or []
    text = "".join(p.text for p in parts if p.text and not p.thought)
    calls = [
        ToolCall(fc.id or f"call-{i}", fc.name or "", dict(fc.args or {}))
        for i, p in enumerate(parts)
        if (fc := p.function_call) is not None
    ]
    return Message.model(text=text.strip(), tool_calls=calls, raw=content)


def list_models(api_key: str | None = None, client: Any = None) -> list[ModelInfo]:
    """Models this key can use for text generation, without the ``models/`` prefix."""
    c = client if client is not None else genai.Client(api_key=api_key)
    out = []
    for m in c.models.list():
        if "generateContent" in (m.supported_actions or []):
            out.append(ModelInfo((m.name or "").removeprefix("models/"), m.display_name or "", m.input_token_limit))
    return out
