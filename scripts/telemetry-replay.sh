#!/usr/bin/env bash
# Replay the last N minutes of a telemetry topic from Kafka (step 5.3).
#
#   ./scripts/telemetry-replay.sh telemetry.logs 60 | python3 scripts/telemetry_summary.py
#
# How: a throwaway consumer group is created, its offsets are moved to "now - N minutes"
# (Kafka finds the first record at or after that time in every partition, by its timestamp index),
# then the records up to the end AS IT WAS AT THE START are read, one OTLP JSON message per line.
# Runs the Kafka tools in the kafka-client pod (never in the broker pod: journal 020).
set -euo pipefail
TOPIC=${1:?topic, e.g. telemetry.logs}
MINUTES=${2:-60}
GROUP="replay-$(date +%s)"
SINCE=$(date -u -v-"${MINUTES}"M +%Y-%m-%dT%H:%M:%S.000 2>/dev/null || date -u -d "-${MINUTES} min" +%Y-%m-%dT%H:%M:%S.000)
kc() { kubectl -n kafka exec kafka-client -- sh -c "$1"; }
echo "replaying $TOPIC since $SINCE UTC (group $GROUP)" >&2
kc "bin/kafka-consumer-groups.sh --bootstrap-server \$BOOTSTRAP --group $GROUP --topic $TOPIC --reset-offsets --to-datetime ${SINCE}Z --execute" >&2
# A live topic never goes quiet, so "read until idle" never ends: read exactly the records that existed
# when the replay started (the group's lag = log-end offset - start offset, summed over partitions).
COUNT=$(kc "bin/kafka-consumer-groups.sh --bootstrap-server \$BOOTSTRAP --describe --group $GROUP 2>/dev/null" | awk -v t="$TOPIC" '$2==t {s+=$6} END {print s+0}')
echo "$COUNT messages to replay" >&2
if [ "$COUNT" -gt 0 ]; then
  kc "bin/kafka-console-consumer.sh --bootstrap-server \$BOOTSTRAP --topic $TOPIC --group $GROUP --max-messages $COUNT --timeout-ms 30000 2>/dev/null" || true
fi
kc "bin/kafka-consumer-groups.sh --bootstrap-server \$BOOTSTRAP --delete --group $GROUP" >/dev/null 2>&1 || true
