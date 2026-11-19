# 0036 — SRE-Bench scenarios: 12 faults + red herrings (decoys) + negative tests, fingerprinted for reproducibility

**Date:** 2026-11-19 · **Status:** Accepted

## Context
Step 9.1: all 12 failure scenarios, plus red herrings and negative tests; each must be reproducible.

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| New faults | **delay-cart, partition-cart-catalog** (within the existing vocabulary) | Redis/Mongo/orders faults | The agent's vocabulary is gateway/cart/catalog (+ none); new services need a prompt + tool review first |
| Red herrings | **`Decoy` on any scenario**: same-image restart or scale of an innocent Deployment, 120 s before | Fake error logs in innocent services | Real-world-like, visible in deploy history/events, no code change |
| Negatives | **`NoFault`**: no injection, alert still fires (cold, or after a decoy); answer `none` | Skip | Agents that always blame something must lose points |
| Reproducibility | **Coarse fingerprints of impact, N runs, all equal** | Exact numbers; visual check | Noise-tolerant, failure-mode-sensitive, automatic |
| Runner | **Same runner, version 0.3**; decoy always undone in `finally` | A separate harness | One answer key, one code path |
| Results | **`bench/results/repro-*.json`** (git-ignored), written after every scenario | Mongo only | Survives a crash mid-batch; easy to chart in 9.2 |

## Consequences
- ✅ 16 scenarios validated against the API server (dry run); 40 runner tests.
- ⚠️ Decoys change deploy history: later scenarios see more "recent changes" (realistic, but spacing matters).
- ⚠️ Fingerprints are coarse: two different bugs with the same symptoms would look alike (fine for "same question every time").
