"""Call one agent tool by hand, exactly as the agent would (as pagerless-agent). From `pagerless/`:

  uv run python -m pagerless.tools list
  uv run python -m pagerless.tools get_pods '{"service": "catalog"}'
  uv run python -m pagerless.tools query_metrics '{"promql": "sum by (app) (rate(http_requests_total[1m]))"}'
  uv run python -m pagerless.tools search_logs '{"service": "catalog", "level": "ERROR", "minutes": 60}'
"""

import json
import sys

from pagerless.llm import ToolCall
from pagerless.tools.registry import SPECS, Toolbox


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] == "list":
        for s in SPECS:
            print(f"  {s.name:<20} {s.description[:90]}…")
        return
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    result = Toolbox.for_agent().run(ToolCall("cli", sys.argv[1], args))
    text = json.dumps(result, indent=1, default=str)
    print(text)
    print(f"({len(json.dumps(result, default=str))} chars ≈ {len(json.dumps(result, default=str)) // 4} tokens)", file=sys.stderr)


if __name__ == "__main__":
    main()
