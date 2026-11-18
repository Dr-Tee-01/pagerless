# CPU saturation

## Symptoms
One pod at its CPU limit (`container_cpu_usage_seconds_total` rate close to the limit) and throttled (`rate(container_cpu_cfs_throttled_periods_total[1m])` > 0), with higher latency on the requests it serves. Other replicas may look normal; compare pods, not just the service average.

## How much does it matter?
With two replicas behind a Service, one starved pod slows roughly half the requests to that service. If p95 barely moves, customers are hardly affected, but the starved pod is still a finding worth reporting.
