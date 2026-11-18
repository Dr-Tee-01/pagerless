"""Summarise OTLP JSON telemetry read from Kafka (step 5.3): one message per line on stdin.

    ./scripts/telemetry-replay.sh telemetry.logs 60 | python3 scripts/telemetry_summary.py

Logs/events: records per minute, per app and level (or per event reason).
Metrics: data points per minute, per metric name.  Standard library only.

    --since-minutes N   keep only records whose OWN time is within the last N minutes. A replay by Kafka
                        time returns everything that ARRIVED in the window, including old lines a
                        collector re-shipped after a restart (journal 022: "two clocks").
"""

from __future__ import annotations  # the Mac's python3 is 3.9

import argparse
import collections
import json
import sys
from datetime import datetime, timedelta, timezone

args = argparse.ArgumentParser()
args.add_argument("--since-minutes", type=float, default=None)
opts = args.parse_args()
cutoff = (datetime.now(timezone.utc) - timedelta(minutes=opts.since_minutes)).timestamp() * 1e9 if opts.since_minutes else None
excluded = 0

per_minute: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
totals: collections.Counter = collections.Counter()
messages = 0


def minute(ns: str | int) -> str:
    return datetime.fromtimestamp(int(ns) / 1e9, tz=timezone.utc).strftime("%m-%d %H:%M")


def keep(ns: str | int) -> bool:
    global excluded
    if cutoff is not None and int(ns) < cutoff:
        excluded += 1
        return False
    return True


for line in sys.stdin:
    line = line.strip()
    if not line.startswith("{"):
        continue
    messages += 1
    msg = json.loads(line)
    for rl in msg.get("resourceLogs", []):
        for sl in rl.get("scopeLogs", []):
            for rec in sl.get("logRecords", []):
                attrs = {a["key"]: next(iter(a["value"].values())) for a in rec.get("attributes", [])}
                ts = rec.get("timeUnixNano") or rec.get("observedTimeUnixNano") or 0
                if not keep(ts):
                    continue
                if "app" in attrs:
                    key = f"{attrs.get('app')}/{attrs.get('level', '-')}"
                else:
                    try:
                        key = "event/" + json.loads(rec["body"].get("stringValue", "{}")).get("reason", "?")
                    except ValueError:
                        key = "event/?"
                per_minute[minute(ts)][key] += 1
                totals[key] += 1
    for rm in msg.get("resourceMetrics", []):
        for sm in rm.get("scopeMetrics", []):
            for m in sm.get("metrics", []):
                for kind in ("sum", "gauge", "histogram"):
                    for dp in m.get(kind, {}).get("dataPoints", []):
                        if not keep(dp.get("timeUnixNano", 0)):
                            continue
                        per_minute[minute(dp.get("timeUnixNano", 0))][m["name"]] += 1
                        totals[m["name"]] += 1

if excluded:
    print(f"{excluded} records left out: their own time is older than the last {opts.since_minutes:g} minutes")
if not per_minute:
    print("no records")
    sys.exit(0)
mins = sorted(per_minute)
print(f"{messages} Kafka messages, {sum(totals.values())} records, {mins[0]} → {mins[-1]} UTC ({len(mins)} minutes with data)")
print("top keys:", ", ".join(f"{k} {v}" for k, v in totals.most_common(8)))
print("records per minute:", " ".join(f"{m[6:]}={sum(per_minute[m].values())}" for m in mins[-12:]), "(last 12 minutes)")
