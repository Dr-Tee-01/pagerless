"""The provider-neutral vocabulary every LLM backend speaks (ADR-0003, step 4.1).

The agent only ever sees these types. Each provider (Gemini, mock, later Anthropic/Ollama)
translates them to and from its own wire format, so swapping providers never touches agent code.

  Message    one turn of the conversation: user text, assistant text/tool calls, or a tool result
  ToolSpec   a tool the model may call: name, description, JSON-Schema parameters
  ToolCall   the model asking to run a tool with arguments
  Response   what came back: text and/or tool calls, token usage, latency, which model answered
"""

from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["user", "assistant", "tool"]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class Message:
    role: Role
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()       # role="assistant": tools the model asked for
    tool_call_id: str = ""                      # role="tool": which call this result answers
    tool_name: str = ""                         # role="tool": the tool's name (Gemini matches results by name)
    # Opaque provider data that must be sent back unchanged on the next request, e.g. Gemini 3's
    # "thought signatures" on function calls (without them the follow-up request is rejected).
    provider_state: Any = None

    @staticmethod
    def user(text: str) -> "Message":
        return Message(role="user", text=text)

    @staticmethod
    def tool_result(call: ToolCall, result: Any) -> "Message":
        import json

        return Message(role="tool", tool_call_id=call.id, tool_name=call.name,
                       text=result if isinstance(result, str) else json.dumps(result))


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]                  # JSON Schema of the arguments ({"type": "object", ...})


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0                    # "reasoning" tokens some models spend before answering

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens + self.thinking_tokens


@dataclass(frozen=True)
class Response:
    text: str
    tool_calls: tuple[ToolCall, ...]
    usage: Usage
    model: str
    finish_reason: str
    latency_s: float
    message: Message = field(repr=False, default=None)  # the assistant turn, ready to append to the history

    def json(self) -> Any:
        """Parse `text` as JSON (for structured output). Tolerates a ```json fence around it."""
        import json

        t = self.text.strip()
        if t.startswith("```"):
            t = t.split("\n", 1)[1].rsplit("```", 1)[0]
        return json.loads(t)


class LLMError(Exception):
    """Any failure talking to a model."""


class RateLimited(LLMError):
    """The provider refused because of a quota (HTTP 429). `retry_after_s` is its own estimate."""

    def __init__(self, message: str, retry_after_s: float | None = None):
        super().__init__(message)
        self.retry_after_s = retry_after_s


class Unavailable(LLMError):
    """The provider is overloaded or down (HTTP 500/503, timeouts): worth retrying later."""
