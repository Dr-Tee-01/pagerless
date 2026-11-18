"""    uv run python -m pagerless.kb index                    # (re)embed changed runbook sections
    uv run python -m pagerless.kb search "cart can't reach redis"
    uv run python -m pagerless.kb add-report pagerless/reports/<file>.json   # remember a past investigation
"""

import json
import sys

from pagerless.kb.store import add_report, index_runbooks, search

if __name__ == "__main__":
    if sys.argv[1:2] == ["index"]:
        index_runbooks()
    elif sys.argv[1:2] == ["search"]:
        for r in search(" ".join(sys.argv[2:])):
            print(f"{r['score']:.3f}  {r['title']}")
    elif sys.argv[1:2] == ["add-report"]:
        print(add_report(json.load(open(sys.argv[2]))))
    else:
        print(__doc__)
