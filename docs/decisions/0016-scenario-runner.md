# 0016 — Scenario runner with a sealed ground-truth record per run

**Date:** 2026-11-17 · **Status:** Accepted

## Context
To grade an AI's diagnoses we need, for every injected failure, a trustworthy record of *what was broken, where and when*, plus what it cost, collected automatically and kept away from the AI being graded.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Driver | **Python CLI on the Mac using `kubectl` (subprocess + JSON)** | Kubernetes Python client; an in-cluster Job; Chaos Mesh Workflows/Schedules | Transparent (the same commands you'd type), no extra RBAC yet; move in-cluster for SRE-Bench (Phase 9) |
| Answer key storage | **MongoDB `sre_bench.ground_truth`** via a temporary port-forward (27018) | Files; Prometheus annotations; Loki | Queryable, durable, already in the stack; the port avoids the Compose Mongo (27017) |
| Vocabulary | **Fixed `fault_type` + `root_cause_service` + free-text component** | Free text only | Exact grading |
| Timing | **Steady-state gate → random jitter → record → inject → observe → remove (in `finally`) → recover → impact → cool-down** | Fixed schedule | Correct answer keys, unpredictable timing, clean baselines |
| Object names | **Opaque `sb-<run id>`** | `sb-<scenario>-…` | A descriptive name would leak the answer to anything listing objects |

## Decision
`chaos/runner/` (`python -m runner list | validate | run | history | cleanup`), 7 scenarios (pod-kill catalog/cart, delay catalog, partition cart↔redis and catalog↔mongo, CPU stress gateway/catalog). Steady state = shoppers > 0.5 rps, gateway 5xx < 0.05/s (**30 s window**), 0 unready/pending pods, no chaos objects. Impact from Prometheus over [injected, recovered].

## Consequences
- ✅ Every run leaves a complete, timestamped record (even failed ones), and the fault is always removed.
- ✅ All scenario manifests are validated against the live API server in tests.
- ⚠️ Uses MongoDB root credentials to write the key; the agent must get a separate, restricted user (Phase 4).
- ⚠️ The agent's RBAC must exclude `chaos-mesh.org` resources (their spec reveals the fault).
- ⚠️ Impact depends on the time of day (traffic follows the day curve); record and compare with that in mind.
- ⚠️ p95 is capped at the histogram's top bucket (10 s).
