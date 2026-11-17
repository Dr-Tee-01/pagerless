"""Try several models in order; move on when one is rate-limited or unavailable (step 4.1).

Why: Gemini's free tier counts quota PER MODEL (gemini-3.8-flash: 20 requests/day on 2026-11-17)
and popular models answer 503 "high demand" at busy times. A chain of free models keeps the agent
working. Real errors (bad request, bad key) are NOT retried on the next model: they'd fail there too.
"""

from pagerless.llm.base import LLMClient
from pagerless.llm.types import RateLimited, Response, Unavailable


class FallbackClient:
    def __init__(self, clients: list[LLMClient], log=None):
        if not clients:
            raise ValueError("FallbackClient needs at least one client")
        self.clients = clients
        self.name = "fallback(" + ", ".join(c.name for c in clients) + ")"
        self._log = log or (lambda msg: None)
        # STICKY: keep using the model that answered last. Gemini 3 signs its tool calls; a different
        # model may reject a conversation carrying another model's signatures (step 4.3).
        self.current = 0

    def complete(self, messages, **kwargs) -> Response:
        errors = []
        for i in range(self.current, len(self.clients)):
            client = self.clients[i]
            try:
                response = client.complete(messages, **kwargs)
                self.current = i
                return response
            except (RateLimited, Unavailable) as exc:
                errors.append(f"{client.name}: {type(exc).__name__}")
                self._log(f"{client.name} failed ({type(exc).__name__}); trying the next model")
                last = exc
        raise type(last)(f"all models failed: {'; '.join(errors)}") from last
