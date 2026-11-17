"""The one interface the agent depends on (ADR-0003). Every provider implements `complete`."""

from typing import Any, Protocol

from pagerless.llm.types import Message, Response, ToolSpec


class LLMClient(Protocol):
    name: str                                   # e.g. "gemini:gemini-3.1-flash-lite", shown in logs and reports

    def complete(
        self,
        messages: list[Message],
        *,
        system: str | None = None,              # standing instructions ("You are an SRE…")
        tools: list[ToolSpec] | None = None,    # tools the model MAY call (it decides)
        response_schema: dict[str, Any] | None = None,  # JSON Schema: force a JSON answer of this shape
        max_output_tokens: int = 1024,
        tool_choice: str = "auto",                # "auto": the model decides; "none": answer in text, no tool calls
    ) -> Response:
        """Send the conversation so far; get the model's next turn (text and/or tool calls)."""
        ...
