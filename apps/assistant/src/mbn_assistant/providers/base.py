"""The small interface every model provider implements, and the messages the tool loop passes around.

A provider turns (system prompt, messages, tool specs) into one model message: some text and/or tool calls.
The app runs the tools itself, so swapping Gemini for Claude or a local model only changes this adapter.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Role = Literal["user", "model", "tool"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    """JSON schema of the arguments (an object)."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class ToolResultMessage:
    call: ToolCall
    payload: dict[str, Any]
    """What the model sees: ``data``, ``sources``, ``caveats`` and maybe ``error``."""


@dataclass
class Message:
    role: Role
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResultMessage] = field(default_factory=list)
    raw: Any = None
    """The provider's own form of a model turn (Gemini needs its thought signatures back unchanged)."""

    @classmethod
    def user(cls, text: str) -> Message:
        return cls("user", text)

    @classmethod
    def model(cls, text: str = "", tool_calls: list[ToolCall] | None = None, raw: Any = None) -> Message:
        return cls("model", text, list(tool_calls or []), raw=raw)

    @classmethod
    def tool(cls, results: list[ToolResultMessage]) -> Message:
        return cls("tool", tool_results=results)


class ChatModel(Protocol):
    def generate(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> Message: ...


class ProviderBusy(Exception):
    """Rate limited or temporarily unavailable: worth trying again later."""


def with_retries[T](
    fn: Callable[[], T], attempts: int = 3, base_delay: float = 2.0, sleep: Callable[[float], None] = time.sleep
) -> T:
    """Call ``fn``, waiting 2 s, 4 s, 8 s... between attempts while the provider is busy."""
    for i in range(attempts):
        try:
            return fn()
        except ProviderBusy:
            if i == attempts - 1:
                raise
            sleep(base_delay * 2**i)
    raise RuntimeError("unreachable")
