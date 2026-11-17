"""Google Gemini over its REST API (generativelanguage.googleapis.com, v1beta), step 4.1.

Plain HTTP rather than Google's SDK: the translation between our types and Gemini's wire format is
the lesson (and it keeps the dependency list to httpx2). Gemini's vocabulary:

  ours                         Gemini
  role "user" / "assistant"    role "user" / "model"
  role "tool" (a result)       role "user" with a `functionResponse` part
  ToolSpec                     tools[].functionDeclarations[]
  ToolCall                     a `functionCall` part {name, args} (+ a `thoughtSignature` on Gemini 3)
  system                       systemInstruction
  response_schema              generationConfig.responseMimeType=application/json + responseJsonSchema

Failures: HTTP 429 → RateLimited (with Google's own retryDelay), 5xx/timeouts → Unavailable.
Short waits are retried here; long ones are raised so a FallbackClient can try another model.
"""

import json
import os
import time
import uuid
from typing import Any

import httpx2

from pagerless.llm.types import (LLMError, Message, RateLimited, Response, ToolCall, ToolSpec, Unavailable,
                                 Usage)

API = "https://generativelanguage.googleapis.com/v1beta"


class GeminiClient:
    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        *,
        timeout_s: float = 90.0,                # the free tier answered a 1-line prompt in ~20 s
        retries: int = 2,                       # for 503s / timeouts, with exponential backoff
        max_rate_limit_wait_s: float = 30.0,    # wait out a 429 only if Google says it's short
        transport: httpx2.BaseTransport | None = None,  # tests plug in httpx2.MockTransport
        sleep=time.sleep,
    ):
        key = api_key or os.getenv("GEMINI_API_KEY")
        if not key:
            raise LLMError("GEMINI_API_KEY is not set (put it in .env, never in code)")
        self.model = model
        self.name = f"gemini:{model}"
        self.retries, self.max_rate_limit_wait_s, self._sleep = retries, max_rate_limit_wait_s, sleep
        # The key goes in a header, never in the URL (URLs end up in logs and proxies).
        self._http = httpx2.Client(base_url=API, timeout=timeout_s, transport=transport,
                                   headers={"x-goog-api-key": key, "Content-Type": "application/json"})

    # ---------------------------------------------------------------- request building

    @staticmethod
    def _contents(messages: list[Message]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if m.role == "user":
                # Right after tool results (also a user turn), add the text to the same turn.
                if out and out[-1]["role"] == "user":
                    out[-1]["parts"].append({"text": m.text})
                else:
                    out.append({"role": "user", "parts": [{"text": m.text}]})
            elif m.role == "assistant":
                # Send Gemini's own content back verbatim when we have it: Gemini 3 rejects a
                # follow-up whose functionCall parts lost their thoughtSignature.
                if m.provider_state is not None:
                    out.append(m.provider_state)
                    continue
                parts: list[dict] = [{"text": m.text}] if m.text else []
                parts += [{"functionCall": {"name": c.name, "args": c.arguments}} for c in m.tool_calls]
                out.append({"role": "model", "parts": parts})
            elif m.role == "tool":
                try:
                    result = json.loads(m.text)
                except ValueError:
                    result = m.text
                part = {"functionResponse": {"name": m.tool_name, "response": {"result": result}}}
                # Several results for one turn of parallel calls go in ONE user content.
                if out and out[-1]["role"] == "user" and "functionResponse" in out[-1]["parts"][0]:
                    out[-1]["parts"].append(part)
                else:
                    out.append({"role": "user", "parts": [part]})
        return out

    def _body(self, messages, system, tools, response_schema, max_output_tokens, tool_choice="auto") -> dict:
        body: dict[str, Any] = {"contents": self._contents(messages),
                                "generationConfig": {"maxOutputTokens": max_output_tokens}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [{"functionDeclarations": [
                {"name": t.name, "description": t.description, "parameters": t.parameters} for t in tools]}]
            body["toolConfig"] = {"functionCallingConfig": {"mode": "NONE" if tool_choice == "none" else "AUTO"}}
        if response_schema:
            body["generationConfig"] |= {"responseMimeType": "application/json", "responseJsonSchema": response_schema}
        return body

    # ---------------------------------------------------------------- response parsing

    def _parse(self, data: dict, latency_s: float) -> Response:
        candidates = data.get("candidates") or []
        if not candidates:
            block = data.get("promptFeedback", {}).get("blockReason", "no candidates")
            raise LLMError(f"{self.name} returned no answer ({block})")
        content = candidates[0].get("content") or {"role": "model", "parts": []}
        parts = content.get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))   # skip thought summaries
        calls = tuple(
            ToolCall(id=p["functionCall"].get("id") or f"call_{uuid.uuid4().hex[:8]}",
                     name=p["functionCall"]["name"], arguments=p["functionCall"].get("args") or {})
            for p in parts if "functionCall" in p)
        u = data.get("usageMetadata", {})
        usage = Usage(input_tokens=u.get("promptTokenCount", 0), output_tokens=u.get("candidatesTokenCount", 0),
                      thinking_tokens=u.get("thoughtsTokenCount", 0))
        msg = Message(role="assistant", text=text, tool_calls=calls, provider_state=content)
        return Response(text=text, tool_calls=calls, usage=usage, model=data.get("modelVersion", self.model),
                        finish_reason=candidates[0].get("finishReason", ""), latency_s=round(latency_s, 2),
                        message=msg)

    @staticmethod
    def _retry_delay(error: dict) -> float | None:
        for d in error.get("details", []):
            if d.get("@type", "").endswith("RetryInfo") and d.get("retryDelay", "").endswith("s"):
                return float(d["retryDelay"][:-1])
        return None

    # ---------------------------------------------------------------- the call

    def _once(self, body: dict) -> Response:
        start = time.monotonic()
        try:
            r = self._http.post(f"/models/{self.model}:generateContent", json=body)
        except httpx2.TimeoutException as exc:
            raise Unavailable(f"{self.name} timed out") from exc
        except httpx2.HTTPError as exc:
            raise Unavailable(f"{self.name} unreachable: {type(exc).__name__}") from exc
        if r.status_code == 200:
            return self._parse(r.json(), time.monotonic() - start)
        try:
            error = r.json().get("error", {})
        except ValueError:
            error = {}
        message = f"{self.name}: HTTP {r.status_code} {error.get('status', '')}: {error.get('message', r.text)[:300]}"
        if r.status_code == 429:
            raise RateLimited(message, self._retry_delay(error))
        if r.status_code >= 500:
            raise Unavailable(message)
        raise LLMError(message)                  # 400/403/404: a bug or a bad key; retrying won't help

    def complete(self, messages, *, system=None, tools=None, response_schema=None, max_output_tokens=1024,
                 tool_choice="auto") -> Response:
        body = self._body(messages, system, tools, response_schema, max_output_tokens, tool_choice)
        attempt = 0
        while True:
            try:
                return self._once(body)
            except RateLimited as exc:
                wait = exc.retry_after_s
                if attempt >= self.retries or wait is None or wait > self.max_rate_limit_wait_s:
                    raise                        # e.g. the daily quota: "retry in 16h47m"
                self._sleep(wait)
            except Unavailable:
                if attempt >= self.retries:
                    raise
                self._sleep(2.0 * 2 ** attempt)  # 2 s, 4 s
            attempt += 1
