# 0017 — Bad releases: same code, a build-arg per bug, neutral version tags

**Date:** 2026-11-17 · **Status:** Accepted

## Context
Bad deploys are the most common real cause of incidents, and the only failures where the right fix is "undo the release". SRE-Bench needs reproducible broken releases of a ShopVerse service that are rolled out the way real releases are (`kubectl set image`), with an answer key, and that don't reveal themselves to the agent being graded.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| How a release is "bad" | **Same code, `--build-arg BUILD_VARIANT=<bug>` baked into the image as an env var** | A git branch per bug; a runtime env var / ConfigMap flag set on the Deployment | One codebase and tests; the bug ships *inside the image* like a real one (nothing in the Deployment spec gives it away, unlike a pod env var) |
| Bugs | **memory-leak, error-spike (30% 500s), crash-on-start (missing setting)** | Slow queries, wrong prices, dependency version bump | The three classic shapes with three different rollout outcomes: completes-and-degrades, completes-and-errors, stalls |
| Tags | **Neutral semver: 0.9.1 / 0.9.2 / 0.9.3** (good: 0.9) | `0.9-leak` etc. | A tag naming the bug would leak the answer through `kubectl get deploy` |
| Code naming | **`app/pricing.py`, realistic function names, neutral line comments** | `app/faults.py` (first version) | Tracebacks print file, function and the failing line *with its comment*; the first version's logs gave the answer away |
| Injection / removal | **Runner `BadDeploy`: `set image` + change-cause; removal = `rollout undo --to-revision=<recorded>` in `finally`** | `kubectl apply` of the YAML; Argo Rollouts | The exact commands a human uses; the gate requires the known-good image fully rolled out first |

## Decision
`services/catalog/app/pricing.py` holds the three variants; `scripts/k8s-up.sh` builds and loads `BAD_RELEASES="0.9.1:memory-leak 0.9.2:error-spike 0.9.3:crash-on-start"`. The runner (v0.2) has scenarios `bad-deploy-catalog-{crash,errors,leak}` with `fault_type: bad_deploy`.

## Consequences
- ✅ Three new exam questions, each with a distinct fingerprint and a well-defined fix (rollback).
- ✅ The previous revision is recorded before injecting, so the runner always restores exactly what ran.
- ⚠️ `BUILD_VARIANT` is visible inside the container (`env`) and in the image config: the agent must get **no `pods/exec`** and no image-registry/node access (it shouldn't anyway: read-only tools).
- ⚠️ The repository itself documents the bugs; the agent must not be given the source tree as a tool (a "read the release diff" tool would need a sanitised diff).
- ⚠️ A test guards the traceback text (`test_tracebacks_do_not_give_the_answer_away`); any new variant needs the same check.
- ⚠️ Only catalog has bad releases so far; cart/gateway variants can follow the same pattern.
