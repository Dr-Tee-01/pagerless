# 017 — Agent tools: a visitor badge and a phone menu

**Date:** 2026-11-17 · **Roadmap step:** 4.2 · **Branch:** `step/4.2-agent-tools` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
Phase 4: Agent v0, diagnose only → 🎯 M3 MVP
   ✅ 4.1 LLM fundamentals: talk to a model
   ✅ 4.2 agent tools: real evidence, read-only   ← this entry
      4.3 investigation loop
      4.4 first eval against the answer key
```
**Analogy:** in 4.1 the consultant on the phone asked for test results and we read out made-up ones. Now they get a **visitor badge** (a read-only Kubernetes identity) and a **phone menu** of five real lookups. The badge doesn't open the vault (Secrets), the machine room (exec, writes) or the exam-answers room (Chaos Mesh).

## 🎯 Goal
Tools `get_pods`, `get_deploy_history`, `get_events`, `query_metrics`, `search_logs` that work as a read-only ServiceAccount, return small summaries, and can't reveal the answer key. Done when: each tool returns correct data in isolation.

## 🧠 Concepts learned
- **ServiceAccounts, RBAC (allow-only), ClusterRole vs RoleBinding, subresources, `auth can-i`, short-lived tokens, tool design for models, leak paths RBAC doesn't cover** → [concepts/19-rbac-and-agent-tools.md](../concepts/19-rbac-and-agent-tools.md)
- **RBAC only protects the Kubernetes API.** Events in an allowed namespace and Prometheus both leaked the chaos tooling

## 🛠 What we built
| File | What it does |
|---|---|
| `k8s/pagerless/{namespace,rbac,kustomization}.yaml` | Namespace `pagerless`; ServiceAccount `pagerless-agent`; read-only ClusterRole bound in `shop`; nodes read cluster-wide |
| `scripts/k8s-up.sh` | Applies `k8s/pagerless` after the shop |
| `pagerless/src/pagerless/tools/kube.py` | Kubernetes REST client authenticated as the ServiceAccount (1 h token, kind CA), or in-cluster |
| `tools/k8s.py` | `get_pods`, `get_deploy_history` (ReplicaSets as releases; StatefulSets for mongo/redis), `get_events` (chaos events excluded twice) |
| `tools/observe.py` | `query_metrics` (instant or min/max/last; chaos guards), `search_logs` (scoped to shop; top messages + newest lines) |
| `tools/registry.py` | The 5 `ToolSpec`s, `Toolbox.run` (errors as data), `shrink` (cap without breaking JSON) |
| `tools/__main__.py` | `python -m pagerless.tools <tool> '<json args>'` |
| `tests/test_tools.py` | 10 offline + 2 live tests |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git switch -c step/4.2-agent-tools`; `kubectl get ns pagerless` | Branch; namespace? | NotFound |
| 2 | `kubectl -n shop get events -o json` (counted by source) | Do chaos tools write events here? | 0 events (Kubernetes deletes them after ~1 h) |
| 3 | `runner run pod-kill-cart --jitter 0 --cooldown 30` (background) | Generate real evidence | killed `cart-7f46879588-2phh2` at 15:22:46 |
| 4 | `kubectl apply -k k8s/pagerless` | Create the badge | namespace, SA, 2 ClusterRoles, RoleBinding, ClusterRoleBinding created |
| 5 | `kubectl auth can-i … --as=system:serviceaccount:pagerless:pagerless-agent` ×16 | Prove the rules | **6 yes** (pods, pods/log, events, deployments, replicasets in shop; nodes) / **10 no** (secrets, exec, delete, patch, podchaos, networkchaos, pods in chaos/observability/loadgen, namespaces) |
| 6 | Prometheus label values; Loki namespaces | Other doors? | 0 metric names with "chaos", but **`namespace="chaos"` series exist**; Loki only `loadgen`, `shop` |
| 7 | Events after the pod-kill, counted by source | 💥 | **5 of 11 events were Chaos Mesh's** (`PodChaos Updated ×3, FinalizerInited, Applied`) |
| 8 | `KubeAPI.for_agent()` + `get_pods(cart)`, `get_deploy_history(catalog)`, `get_events`; GET secrets/podchaos | First tools, as the agent | replacement cart pod **105 s old**; 6 catalog releases with change-causes; events only Pod/ReplicaSet; **403** for secrets and podchaos |
| 9 | `query_metrics(...)`, `search_logs(catalog, ERROR, 120 min)` | Metrics + logs tools | rps by app/status ✅; chaos query refused ✅; catalog errors: 832 tracebacks, 441 × `GET /products -> 500`, 9 startup failures; 1,242 chars |
| 10 | `max by (pod) (container_memory_working_set_bytes)` un-capped | 💥 | **`chaos-controller-manager`, `chaos-dns-server`, 2 × `chaos-daemon`** in the result: `by (pod)` dropped the namespace label |
| 11 | `_keep` also drops series with any label value containing "chaos"; rerun | 🔧 | 36 → 32 series, **0 chaos pods** |
| 12 | `uv run pytest -q` | Tests | 💥 1 failed: `search_logs(gateway)` came back `{"truncated": …, "partial": <half a JSON>}` (6,069 chars > 6,000) |
| 13 | `shrink()`: halve the longest list until it fits; SSL context for the CA (deprecation warning) | 🔧 | **28 passed, 1 skipped** (incl. 2 live tests: all tools return data; secrets/podchaos/chaos pods/namespaces → 403) |
| 14 | `python -m pagerless.tools get_events/query_metrics/search_logs` | By hand | pod-kill story `Killing → Scheduled → SuccessfulCreate` in **276 tokens**; catalog memory min/max/last per pod |
| 15 | `k8s-up.sh` applies `k8s/pagerless`; `bash -n` | Reproducible | syntax ok |

## 👀 What we observed, and what it means
| Observation | Meaning |
|---|---|
| `auth can-i`: 6 yes / 10 no, and real 403s | The API server enforces least privilege; our code doesn't have to be trusted for that |
| Chaos Mesh's own events in `shop` | Allowed doors can still carry the answer: filter by source |
| `by (pod)` aggregation smuggled chaos pods past a namespace filter | Guards must look at every label, and aggregates are a residual risk |
| A pod-kill is visible as `Killing` + a 105 s old pod, with no restart | The 3.2 fingerprint, now readable by the agent |
| Truncating JSON produced garbage | Shrink structured data structurally |

## 💥 What broke and how we fixed it
| Problem | Cause | Fix |
|---|---|---|
| Chaos Mesh events visible in `shop` | It records events on its experiment objects in the target namespace | `fieldSelector=involvedObject.apiVersion!=chaos-mesh.org/v1alpha1` + client filter |
| Chaos pods in metric results | `max by (pod)` removes `namespace` | Drop series whose label values mention chaos |
| Half-JSON tool result | Text truncation at 6,000 chars | `shrink()` drops list items, keeps JSON valid |
| `DeprecationWarning: verify=<str> is deprecated` | httpx2 wants an SSL context | `ssl.create_default_context(cafile=…)` |
| Text matched twice when editing `k8s-up.sh` | The step-6 comment ends with the same command | Anchor on two consecutive lines |

## 🤔 Decisions made
- Read-only ServiceAccount + five fixed tools + guards for Prometheus/Loki/events → [ADR-0019](../decisions/0019-agent-tools-and-access.md)

## ✅ Check your understanding
1. Why would testing the agent's permissions with your own `kubectl` prove nothing?
2. The agent may read events in `shop`. How did that leak the answer, and how is it closed?
3. Why does `shrink()` remove list items instead of cutting the text?

<details><summary>Answers</summary>

1. Your kubeconfig is cluster-admin: every request is allowed. Only requests made with the ServiceAccount's token (or `auth can-i --as=…`) show what the agent can do.
2. Chaos Mesh writes events about its experiment objects (e.g. `PodChaos sb-… Applied`) into the target namespace. The events tool asks the API server to exclude `chaos-mesh.org` objects and filters again on its side.
3. Cut text is broken JSON the model can't read reliably; dropping items keeps a valid, smaller result and says how much was left out, so the model can narrow its query.
</details>

## 💼 Interview talking points
- "My agent has its own ServiceAccount with a read-only role in one namespace; I verified it with `kubectl auth can-i` and with live tests that expect 403 for Secrets, exec and the chaos CRDs."
- "RBAC wasn't enough: Chaos Mesh writes events into the namespace the agent may read, and Prometheus has no RBAC at all. A `max by (pod)` query even smuggled chaos pods past my namespace filter. I closed each path in the tool layer and listed the residual risk."
- "Tools return summaries (a pod is ~250 chars instead of ~8 KB) and errors as data, so the model can fix its own PromQL."

## ❓ Open questions / revisit later
- prom-label-proxy (or recording rules) to enforce `namespace="shop"` on every PromQL query, closing the aggregate residual risk.
- A `get_trace` tool (Tempo) for slow-request evidence.
- Run the agent in-cluster with the mounted token (`KubeAPI.in_cluster()`).
- Fix the 3.3 open items before the loop relies on them: exception logs without `request_id`/`trace_id`, access-log messages with ids.

## ⏭ Next step
**4.3 Investigation loop:** the model gets the five tools and a hypothesis-driven loop (step cap, token budget, evidence log) and writes a structured root-cause report. **This needs live LLM calls**: on the free tier (~20 requests/day per model), each investigation may use 10+ calls.
