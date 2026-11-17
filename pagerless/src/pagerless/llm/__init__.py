"""Swappable LLM client (ADR-0003, ADR-0018). The agent imports only from here.

    from pagerless.llm import from_env, Message
    llm = from_env()                                   # reads LLM_PROVIDER etc. from the environment / .env
    r = llm.complete([Message.user("hello")])
    r.text, r.tool_calls, r.usage.total, r.latency_s

Settings (in the repo-root .env, git-ignored):
  LLM_PROVIDER   gemini | mock                        (anthropic / ollama can be added later)
  GEMINI_API_KEY the key (never commit, never print)
  GEMINI_MODELS  comma-separated, tried in order       (default below: free-tier Flash models)
"""

import os
from pathlib import Path

from pagerless.llm.base import LLMClient
from pagerless.llm.fallback import FallbackClient
from pagerless.llm.types import (LLMError, Message, RateLimited, Response, ToolCall, ToolSpec, Unavailable,
                                 Usage)

# Each free-tier model has its OWN daily quota, so a longer chain = more free requests per day.
DEFAULT_GEMINI_MODELS = "gemini-3.1-flash-lite,gemini-3.5-flash-lite,gemini-3.8-flash,gemini-3.5-flash,gemini-2.5-flash"

__all__ = ["LLMClient", "FallbackClient", "LLMError", "Message", "RateLimited", "Response", "ToolCall",
           "ToolSpec", "Unavailable", "Usage", "from_env", "load_dotenv"]


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=VALUE lines from the repo-root .env into os.environ (existing variables win)."""
    path = path or Path(__file__).resolve().parents[4] / ".env"
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #", 1)[0]                # allow "KEY=value   # comment" (as in .env.example)
        os.environ.setdefault(key.strip(), value.strip().strip('"'))


def from_env(log=None) -> LLMClient:
    load_dotenv()
    provider = os.getenv("LLM_PROVIDER", "gemini")
    if provider == "gemini":
        from pagerless.llm.gemini import GeminiClient

        models = [m.strip() for m in os.getenv("GEMINI_MODELS", DEFAULT_GEMINI_MODELS).split(",") if m.strip()]
        clients = [GeminiClient(m) for m in models]
        return clients[0] if len(clients) == 1 else FallbackClient(clients, log=log)
    if provider == "mock":
        from pagerless.llm.mock import MockClient

        return MockClient(["(mock answer)"] * 100)
    raise LLMError(f"unknown LLM_PROVIDER {provider!r} (gemini | mock)")
