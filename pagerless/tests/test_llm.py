"""LLM client tests (step 4.1). A fake network (httpx2.MockTransport) stands in for Google: no quota spent.

Live checks against the real API are opt-in:  PAGERLESS_LIVE_LLM=1 uv run pytest -q -k live
"""

import json
import os

import httpx2
import pytest

from pagerless.llm import FallbackClient, LLMError, Message, RateLimited, ToolSpec, Unavailable, load_dotenv
from pagerless.llm.gemini import GeminiClient
from pagerless.llm.mock import MockClient, text, tool_call

KEY = "test-key-not-real-0123456789"
TOOL = ToolSpec("get_pods", "List pods.", {"type": "object", "properties": {"service": {"type": "string"}},
                                           "required": ["service"]})


def ok(parts, usage=None, finish="STOP"):
    return httpx2.Response(200, json={
        "candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": finish}],
        "usageMetadata": usage or {"promptTokenCount": 11, "candidatesTokenCount": 7},
        "modelVersion": "gemini-test"})


def error(status, code, retry_delay=None):
    details = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay}] if retry_delay else []
    return httpx2.Response(status, json={"error": {"code": status, "status": code, "message": "nope", "details": details}})


def client(handler, **kw):
    seen = []

    def record(request):
        seen.append(request)
        return handler(request) if callable(handler) else handler.pop(0)

    sleeps = []
    c = GeminiClient("gemini-test", api_key=KEY, transport=httpx2.MockTransport(record), sleep=sleeps.append, **kw)
    return c, seen, sleeps


# ---- request translation -------------------------------------------------------------------------

def test_request_shape_and_the_key_stays_out_of_the_url():
    c, seen, _ = client(lambda r: ok([{"text": "hi"}]))
    c.complete([Message.user("hello")], system="be brief", tools=[TOOL],
               response_schema={"type": "object"}, max_output_tokens=50)
    req = seen[0]
    assert req.url.path.endswith("/models/gemini-test:generateContent")
    assert KEY not in str(req.url) and req.headers["x-goog-api-key"] == KEY
    body = json.loads(req.content)
    assert body["contents"] == [{"role": "user", "parts": [{"text": "hello"}]}]
    assert body["systemInstruction"] == {"parts": [{"text": "be brief"}]}
    assert body["tools"][0]["functionDeclarations"][0]["name"] == "get_pods"
    assert body["generationConfig"] == {"maxOutputTokens": 50, "responseMimeType": "application/json",
                                        "responseJsonSchema": {"type": "object"}}


def test_parses_text_tool_calls_and_usage_and_skips_thoughts():
    sig = "opaque-signature"
    c, _, _ = client(lambda r: ok([{"text": "thinking...", "thought": True},
                                   {"functionCall": {"name": "get_pods", "args": {"service": "catalog"}},
                                    "thoughtSignature": sig}],
                                  usage={"promptTokenCount": 100, "candidatesTokenCount": 20, "thoughtsTokenCount": 30}))
    r = c.complete([Message.user("check catalog")], tools=[TOOL])
    assert r.text == ""                                          # the thought summary isn't the answer
    assert [(t.name, t.arguments) for t in r.tool_calls] == [("get_pods", {"service": "catalog"})]
    assert (r.usage.input_tokens, r.usage.output_tokens, r.usage.thinking_tokens, r.usage.total) == (100, 20, 30, 150)
    assert r.model == "gemini-test" and r.message.role == "assistant"


def test_follow_up_sends_the_models_own_turn_back_with_its_signature():
    """Gemini 3 rejects a follow-up whose functionCall lost its thoughtSignature."""
    turn = [{"functionCall": {"name": "get_pods", "args": {"service": "catalog"}}, "thoughtSignature": "sig-1"}]
    c, seen, _ = client([ok(turn), ok([{"text": "catalog 0.9.3 is crash-looping"}])])
    history = [Message.user("check catalog")]
    r1 = c.complete(history, tools=[TOOL])
    history += [r1.message, Message.tool_result(r1.tool_calls[0], {"pods": ["catalog-x"]})]
    r2 = c.complete(history, tools=[TOOL])
    sent = json.loads(seen[1].content)["contents"]
    assert sent[1] == {"role": "model", "parts": turn}                      # verbatim, signature included
    assert sent[2] == {"role": "user", "parts": [{"functionResponse": {"name": "get_pods",
                                                                       "response": {"result": {"pods": ["catalog-x"]}}}}]}
    assert r2.text == "catalog 0.9.3 is crash-looping"


def test_parallel_tool_results_go_in_one_user_turn():
    a = tool_call("get_pods", {"service": "cart"}, "c1").tool_calls[0]
    b = tool_call("get_pods", {"service": "catalog"}, "c2").tool_calls[0]
    contents = GeminiClient._contents([Message.user("x"), Message(role="assistant", tool_calls=(a, b)),
                                       Message.tool_result(a, "ok"), Message.tool_result(b, "ok")])
    assert len(contents) == 3 and len(contents[2]["parts"]) == 2


def test_structured_output_parses_json_even_inside_a_fence():
    c, _, _ = client(lambda r: ok([{"text": '```json\n{"fault_type": "bad_deploy"}\n```'}]))
    assert c.complete([Message.user("x")], response_schema={"type": "object"}).json() == {"fault_type": "bad_deploy"}


# ---- failures and retries ------------------------------------------------------------------------

def test_daily_quota_is_raised_immediately_not_waited_out():
    c, seen, sleeps = client(lambda r: error(429, "RESOURCE_EXHAUSTED", "60418s"))     # "retry in 16h47m"
    with pytest.raises(RateLimited) as info:
        c.complete([Message.user("x")])
    assert info.value.retry_after_s == 60418 and len(seen) == 1 and sleeps == []


def test_short_rate_limit_is_waited_out_then_retried():
    c, seen, sleeps = client([error(429, "RESOURCE_EXHAUSTED", "7s"), ok([{"text": "fine"}])])
    assert c.complete([Message.user("x")]).text == "fine"
    assert sleeps == [7.0] and len(seen) == 2


def test_overload_retries_with_backoff_then_gives_up():
    c, seen, sleeps = client(lambda r: error(503, "UNAVAILABLE"))
    with pytest.raises(Unavailable):
        c.complete([Message.user("x")])
    assert len(seen) == 3 and sleeps == [2.0, 4.0]


def test_bad_request_is_not_retried():
    c, seen, sleeps = client(lambda r: error(400, "INVALID_ARGUMENT"))
    with pytest.raises(LLMError) as info:
        c.complete([Message.user("x")])
    assert not isinstance(info.value, (RateLimited, Unavailable)) and len(seen) == 1 and sleeps == []


def test_timeout_becomes_unavailable():
    def boom(request):
        raise httpx2.ReadTimeout("slow", request=request)

    c, _, _ = client(boom, retries=0)
    with pytest.raises(Unavailable):
        c.complete([Message.user("x")])


# ---- fallback, mock, configuration ---------------------------------------------------------------

class Failing:
    def __init__(self, name, exc):
        self.name, self.exc, self.calls = name, exc, 0

    def complete(self, messages, **kw):
        self.calls += 1
        raise self.exc


def test_fallback_moves_on_for_quota_and_overload_only():
    a, b = Failing("a", RateLimited("quota")), Failing("b", Unavailable("busy"))
    good = MockClient(["from c"])
    assert FallbackClient([a, b, good]).complete([Message.user("x")]).text == "from c"
    bad_request = Failing("d", LLMError("400"))
    with pytest.raises(LLMError):
        FallbackClient([bad_request, MockClient(["never"])]).complete([Message.user("x")])


def test_fallback_reports_every_model_when_all_fail():
    with pytest.raises(Unavailable, match="all models failed: a: RateLimited; b: Unavailable"):
        FallbackClient([Failing("a", RateLimited("q")), Failing("b", Unavailable("u"))]).complete([Message.user("x")])


def test_mock_records_requests_and_refuses_extra_calls():
    m = MockClient([tool_call("get_pods", {"service": "catalog"}), lambda req: f"saw {len(req.messages)} messages"])
    assert m.complete([Message.user("a")], tools=[TOOL]).tool_calls[0].name == "get_pods"
    assert m.complete([Message.user("a"), Message.user("b")]).text == "saw 2 messages"
    assert m.requests[0].tools == [TOOL]
    with pytest.raises(LLMError, match="script exhausted"):
        m.complete([Message.user("c")])


def test_dotenv_never_overrides_the_real_environment(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('# comment\nLLM_PROVIDER=gemini\nPAGERLESS_TEST_X="from-file"\nPAGERLESS_TEST_Y=y1   # note\n')
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.delenv("PAGERLESS_TEST_X", raising=False)
    monkeypatch.delenv("PAGERLESS_TEST_Y", raising=False)
    load_dotenv(env)
    assert os.environ["LLM_PROVIDER"] == "mock" and os.environ["PAGERLESS_TEST_X"] == "from-file"
    assert os.environ["PAGERLESS_TEST_Y"] == "y1"                          # inline comment dropped


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(LLMError, match="GEMINI_API_KEY is not set"):
        GeminiClient("gemini-test")


def test_mock_text_helper():
    assert text("hi").message.text == "hi"


# ---- live (opt-in: spends free-tier quota) -------------------------------------------------------

@pytest.mark.skipif(os.getenv("PAGERLESS_LIVE_LLM") != "1", reason="set PAGERLESS_LIVE_LLM=1 to call the real API")
def test_live_same_prompt_works_on_gemini_and_mock():
    from pagerless.llm import from_env

    load_dotenv()
    prompt = [Message.user("Reply with exactly the word: pong")]
    real = from_env()
    assert "pong" in real.complete(prompt, max_output_tokens=20).text.lower()
    assert MockClient(["pong"]).complete(prompt).text == "pong"
