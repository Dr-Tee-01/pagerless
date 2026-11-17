"""Try the LLM client from the terminal (step 4.1). From the `pagerless/` folder:

  uv run python -m pagerless.llm ask "What is CrashLoopBackOff?"   # plain prompt → text + tokens
  uv run python -m pagerless.llm tools                             # tool calling, with CANNED tool data
  uv run python -m pagerless.llm json                              # structured output (JSON Schema)

Each call spends free-tier quota (gemini-3.8-flash: 20 requests/day), so these are demos, not tests.
The tools here return made-up data; real Kubernetes/Prometheus/Loki tools arrive in step 4.2.
"""

import json
import sys

from pagerless.llm import Message, ToolSpec, from_env

SYSTEM = "You are an SRE investigating a Kubernetes shop (services: gateway, cart, catalog). Be brief."

# --- canned tool data (a crash-on-start bad deploy, like journal 015) -----------------------------
FAKE = {
    "get_pods": {"pods": [
        {"name": "catalog-cfb48cbf4-cj5nz", "image": "pagerless/catalog:0.9", "ready": True, "restarts": 0},
        {"name": "catalog-cfb48cbf4-f2kvs", "image": "pagerless/catalog:0.9", "ready": True, "restarts": 0},
        {"name": "catalog-79c8f9bf8c-ckgwz", "image": "pagerless/catalog:0.9.3", "ready": False, "restarts": 4,
         "state": "CrashLoopBackOff"}]},
    "get_logs": {"lines": ["Application startup failed. Exiting.",
                           "KeyError: 'CATALOG_PRICING_SERVICE_URL'"]},
}
TOOLS = [
    ToolSpec("get_pods", "List the pods of one service with image, readiness, restarts and state.",
             {"type": "object", "properties": {"service": {"type": "string", "enum": ["gateway", "cart", "catalog"]}},
              "required": ["service"]}),
    ToolSpec("get_logs", "Last error log lines of one pod (from its previous container if it crashed).",
             {"type": "object", "properties": {"pod": {"type": "string"}}, "required": ["pod"]}),
]
DIAGNOSIS = {
    "type": "object",
    "properties": {
        "fault_type": {"type": "string", "enum": ["pod_crash", "network_latency", "network_partition",
                                                    "cpu_saturation", "bad_deploy", "unknown"]},
        "root_cause_service": {"type": "string", "enum": ["gateway", "cart", "catalog", "unknown"]},
        "summary": {"type": "string", "description": "One sentence: what broke and why."},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
    "required": ["fault_type", "root_cause_service", "summary", "confidence"],
}


def show(r) -> None:
    print(f"   ← {r.model} in {r.latency_s}s; tokens in={r.usage.input_tokens} out={r.usage.output_tokens}"
          f" thinking={r.usage.thinking_tokens}; finish={r.finish_reason}")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "ask"
    llm = from_env(log=lambda m: print(f"   ⚠️ {m}"))
    print(f"client: {llm.name}")

    if cmd == "ask":
        prompt = " ".join(sys.argv[2:]) or "In one sentence: what does CrashLoopBackOff mean in Kubernetes?"
        r = llm.complete([Message.user(prompt)], system=SYSTEM)
        show(r)
        print(r.text)

    elif cmd == "tools":
        history = [Message.user("Customers report nothing yet, but a catalog release went out a minute ago. "
                                "Use the tools to check catalog, then say what's wrong in two sentences.")]
        for step in range(1, 5):                          # a hard cap: never loop forever
            r = llm.complete(history, system=SYSTEM, tools=TOOLS)
            show(r)
            history.append(r.message)
            if not r.tool_calls:
                print(f"final answer (step {step}):\n{r.text}")
                break
            for call in r.tool_calls:
                print(f"   → model asks: {call.name}({json.dumps(call.arguments)})")
                history.append(Message.tool_result(call, FAKE[call.name]))
        else:
            print("stopped: step limit reached")

    elif cmd == "json":
        evidence = json.dumps({"pods": FAKE["get_pods"], "logs": FAKE["get_logs"]})
        r = llm.complete([Message.user(f"Diagnose from this evidence:\n{evidence}")], system=SYSTEM,
                         response_schema=DIAGNOSIS)
        show(r)
        print(json.dumps(r.json(), indent=2))

    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
