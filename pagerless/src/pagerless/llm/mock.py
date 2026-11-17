"""A scripted fake LLM for tests: no network, no quota, fully predictable.

    mock = MockClient([Response(...), "plain text answer", ...])
    mock.complete([...])        # returns the next scripted answer and records the request

Scripted items can be a Response, a str (→ a text answer), or a callable(request) -> Response/str,
which lets a test check what the agent sent before deciding the answer.
"""

from dataclasses import dataclass
from typing import Any, Callable

from pagerless.llm.types import LLMError, Message, Response, ToolCall, Usage


@dataclass
class Request:
    messages: list[Message]
    system: str | None
    tools: list | None
    response_schema: dict | None
    tool_choice: str = "auto"


def text(t: str, model: str = "mock") -> Response:
    msg = Message(role="assistant", text=t)
    return Response(text=t, tool_calls=(), usage=Usage(len(t) // 4, len(t) // 4), model=model,
                    finish_reason="STOP", latency_s=0.0, message=msg)


def tool_call(name: str, arguments: dict[str, Any], call_id: str = "call_1") -> Response:
    call = ToolCall(id=call_id, name=name, arguments=arguments)
    msg = Message(role="assistant", tool_calls=(call,))
    return Response(text="", tool_calls=(call,), usage=Usage(10, 5), model="mock",
                    finish_reason="STOP", latency_s=0.0, message=msg)


class MockClient:
    name = "mock"

    def __init__(self, script: list[Response | str | Callable[[Request], Response | str]]):
        self.script = list(script)
        self.requests: list[Request] = []

    def complete(self, messages, *, system=None, tools=None, response_schema=None, max_output_tokens=1024,
                 tool_choice="auto") -> Response:
        req = Request(list(messages), system, tools, response_schema, tool_choice)
        self.requests.append(req)
        if not self.script:
            raise LLMError("MockClient: script exhausted (the code under test made more calls than expected)")
        item = self.script.pop(0)
        if callable(item):
            item = item(req)
        return text(item) if isinstance(item, str) else item
