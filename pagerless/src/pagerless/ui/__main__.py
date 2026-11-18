"""    uv run python -m pagerless.ui                        # the live page on http://127.0.0.1:8012
    uv run python -m pagerless.ui replay reports/<file>.json   # re-publish a saved investigation (no LLM quota)
"""

import json
import sys
import time

if __name__ == "__main__":
    if sys.argv[1:2] == ["replay"]:
        from pagerless.ui.live import Publisher
        inv, pub = json.load(open(sys.argv[2])), Publisher()
        pub({"kind": "started", "t": time.time(), "alert": inv["alert"] + "  (replay)", "started_at": inv["started_at"]})
        for s in inv["steps"]:
            time.sleep(1.2)
            pub({"kind": "tool_call", "t": time.time(), "step": s["step"], "tool": s["tool"], "arguments": s["arguments"]})
            time.sleep(0.6)
            pub({"kind": "tool_result", "t": time.time(), "step": s["step"], "tool": s["tool"], "chars": s["result_chars"],
                 "error": s.get("error"), "preview": "(replay: results aren't stored in the trail)"})
        time.sleep(1.5)
        if inv.get("report"):
            pub({"kind": "report", "t": time.time(), "report": inv["report"]})
        pub({"kind": "finished", "t": time.time(), "stop_reason": inv.get("stop_reason"), "error": inv.get("error"),
             "duration_s": inv.get("duration_s"), "model_calls": inv.get("model_calls"), "input_tokens": inv.get("input_tokens")})
    else:
        import uvicorn
        uvicorn.run("pagerless.ui.server:app", host="127.0.0.1", port=8012, log_level="warning")
