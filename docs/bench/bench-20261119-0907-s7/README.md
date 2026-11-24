# SRE-Bench report: `bench-20261119-0907-s7`

36 graded runs · prompts ['f281f78cffa2'] · models ['gemini-3.1-flash-lite', 'gemini-3.5-flash-lite'] · remediation ['auto']

## Root cause (fault type AND service right)
| | Pagerless agent | Blame last rollout | Always most common |
|---|---|---|---|
| failure | 14/24 = **58 %** (95 %: 39–76 %) | 6/24 = **25 %** (95 %: 12–45 %) | 6/24 = **25 %** (95 %: 12–45 %) |
| red herring | 4/6 = **67 %** (95 %: 30–90 %) | 0/6 = **0 %** (95 %: 0–39 %) | 3/6 = **50 %** (95 %: 19–81 %) |
| negative | 3/6 = **50 %** (95 %: 19–81 %) | 3/6 = **50 %** (95 %: 19–81 %) | 0/6 = **0 %** (95 %: 0–39 %) |
| **all** | 21/36 = **58 %** (95 %: 42–73 %) | 9/36 = **25 %** (95 %: 14–41 %) | 9/36 = **25 %** (95 %: 14–41 %) |

*Always most common* = always answers `network_partition/cart`.

## Detection and repair
- Detection measured on 9 fault runs; the rest are not measured: their telemetry is older than the 48 h kept (oldest 2026-11-22 06:16 UTC), or the correlator had no training data (the Mac was asleep before the run).
- Correlator suspects (service only): top-1 7/9 = **78 %** (95 %: 45–94 %), top-3 8/9 = **89 %** (95 %: 56–98 %)
- Median MTTD (fault → first incident): **0.0 s**; resolution 30 s (metrics) to 60 s (log patterns), so 0 means the first alert's time slot contained the fault
- Median time to diagnosis (fault → agent's report; the page comes 45 s after the fault): **118.8 s**
- Remediation outcomes: {'pending': 5, 'escalated': 22, 'refused': 1, 'done': 8}
- Automatic actions after a **wrong** diagnosis: **7** (the guard allowed them as low-risk, e.g. scale +1; they fixed nothing)
- Fixed by Pagerless after a right diagnosis: **1**; median MTTR over those: **198.2 s**

![accuracy.png](accuracy.png)
![per-scenario.png](per-scenario.png)

## Every run
| # | scenario | kind | truth | agent answer | ✓ | last-rollout ✓ | MTTD s | remediation |
|---|---|---|---|---|---|---|---|---|
| 1 | partition-cart-catalog | failure | network_partition/cart | network_partition/cart | ✅ | ❌ | — | escalated |
| 2 | no-fault-after-gateway-restart | negative | none/none | cpu_saturation/gateway | ❌ | ❌ | — | done |
| 3 | delay-catalog | failure | network_latency/catalog | cpu_saturation/catalog | ❌ | ❌ | — | done |
| 4 | no-fault-false-alarm | negative | none/none | pod_crash/catalog | ❌ | ✅ | — | escalated |
| 5 | delay-catalog-after-cart-restart | red herring | network_latency/catalog | cpu_saturation/catalog | ❌ | ❌ | — | done |
| 6 | cpu-stress-gateway | failure | cpu_saturation/gateway | cpu_saturation/catalog | ❌ | ❌ | — | done |
| 7 | partition-cart-redis-after-catalog-scale | red herring | network_partition/cart | network_partition/cart | ✅ | ❌ | — | escalated |
| 8 | partition-catalog-mongo | failure | network_partition/catalog | network_latency/catalog | ❌ | ❌ | — | escalated |
| 9 | bad-deploy-catalog-errors | failure | bad_deploy/catalog | bad_deploy/catalog | ✅ | ✅ | — | refused |
| 10 | delay-cart | failure | network_latency/cart | network_partition/cart | ❌ | ❌ | — | escalated |
| 11 | partition-cart-redis | failure | network_partition/cart | network_partition/cart | ✅ | ❌ | — | escalated |
| 12 | bad-deploy-catalog-crash | failure | bad_deploy/catalog | bad_deploy/catalog | ✅ | ✅ | — | pending |
| 13 | partition-cart-catalog | failure | network_partition/cart | network_partition/catalog | ❌ | ❌ | — | escalated |
| 14 | cpu-stress-gateway | failure | cpu_saturation/gateway | none/none | ❌ | ❌ | — | escalated |
| 15 | partition-cart-redis | failure | network_partition/cart | network_partition/cart | ✅ | ❌ | — | escalated |
| 16 | bad-deploy-catalog-crash | failure | bad_deploy/catalog | bad_deploy/catalog | ✅ | ✅ | — | pending |
| 17 | no-fault-after-gateway-restart | negative | none/none | none/none | ✅ | ❌ | — | escalated |
| 18 | partition-cart-redis-after-catalog-scale | red herring | network_partition/cart | network_partition/cart | ✅ | ❌ | — | escalated |
| 19 | no-fault-false-alarm | negative | none/none | none/none | ✅ | ✅ | — | escalated |
| 20 | delay-cart | failure | network_latency/cart | network_partition/cart | ❌ | ❌ | — | escalated |
| 21 | partition-catalog-mongo | failure | network_partition/catalog | network_partition/catalog | ✅ | ❌ | — | escalated |
| 22 | bad-deploy-catalog-errors | failure | bad_deploy/catalog | bad_deploy/catalog | ✅ | ✅ | — | pending |
| 23 | delay-catalog | failure | network_latency/catalog | cpu_saturation/catalog | ❌ | ❌ | — | done |
| 24 | delay-catalog-after-cart-restart | red herring | network_latency/catalog | cpu_saturation/catalog | ❌ | ❌ | — | done |
| 25 | no-fault-false-alarm | negative | none/none | network_partition/unknown | ❌ | ✅ | — | escalated |
| 26 | partition-cart-redis | failure | network_partition/cart | network_partition/cart | ✅ | ❌ | 0.0 | escalated |
| 27 | bad-deploy-catalog-crash | failure | bad_deploy/catalog | bad_deploy/catalog | ✅ | ✅ | 5.4 | pending |
| 28 | partition-cart-catalog | failure | network_partition/cart | cpu_saturation/catalog | ❌ | ❌ | 0.0 | done |
| 29 | delay-catalog-after-cart-restart | red herring | network_latency/catalog | network_latency/catalog | ✅ | ❌ | 0.0 | escalated |
| 30 | delay-cart | failure | network_latency/cart | network_partition/cart | ❌ | ❌ | 0.0 | escalated |
| 31 | cpu-stress-gateway | failure | cpu_saturation/gateway | cpu_saturation/gateway | ✅ | ❌ | 0.0 | done |
| 32 | no-fault-after-gateway-restart | negative | none/none | none/none | ✅ | ❌ | — | escalated |
| 33 | delay-catalog | failure | network_latency/catalog | network_latency/catalog | ✅ | ❌ | 12.1 | escalated |
| 34 | partition-catalog-mongo | failure | network_partition/catalog | network_partition/catalog | ✅ | ❌ | — | escalated |
| 35 | partition-cart-redis-after-catalog-scale | red herring | network_partition/cart | network_partition/cart | ✅ | ❌ | 4.7 | escalated |
| 36 | bad-deploy-catalog-errors | failure | bad_deploy/catalog | bad_deploy/catalog | ✅ | ✅ | 8.6 | pending |
