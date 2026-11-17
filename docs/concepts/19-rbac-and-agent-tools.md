# 19 — RBAC and agent tools: least privilege for an AI

## In one sentence
**RBAC** (role-based access control) decides what an identity may do in Kubernetes; a **ServiceAccount** is an identity for a program; and the agent's **tools** are a small, fixed menu of read-only functions with summarised results, because whatever the agent can reach, a mistake or a malicious log line can make it use.

## Analogy: a visitor badge and a phone menu
| Kubernetes / agent | Office building |
|---|---|
| ServiceAccount `pagerless-agent` | A visitor badge with a name on it |
| ClusterRole (list of permissions) | "This badge type opens: lobby, meeting rooms" |
| RoleBinding in `shop` | "…but only on floor 3" |
| ClusterRoleBinding (nodes) | "…and the building directory" |
| No rule for Secrets, exec, chaos-mesh.org | The vault and the exam-answers room aren't on the badge at all |
| `kubectl auth can-i --as=…` | Asking security "would this badge open that door?" without trying |
| Tools (`get_pods`, `search_logs`…) | The receptionist's phone menu: press 1 for pods, 2 for logs. No "press 9 to do anything" |
| Result caps / summaries | The receptionist reads you the summary, not the whole filing cabinet |

## How it works

### RBAC only allows
There is no "deny" rule. Permissions are the union of every binding; anything not granted is forbidden (HTTP 403). So least privilege = **list only what's needed**:

```yaml
kind: ClusterRole            # WHAT: verbs on resources (reusable)
rules:
  - apiGroups: [""]          # core API group
    resources: [pods, pods/log, events, services, endpoints, configmaps]
    verbs: [get, list, watch]
---
kind: RoleBinding            # WHERE + WHO: in namespace shop, for ServiceAccount pagerless/pagerless-agent
```
- **Subresources are separate:** `pods/log` (read logs) and `pods/exec` (run commands inside) are distinct; we grant the first, never the second.
- A **ClusterRole bound with a RoleBinding** applies in that one namespace: a common pattern to reuse one permission list in several namespaces.
- Check with `kubectl auth can-i <verb> <resource> -n <ns> --as=system:serviceaccount:<ns>:<name>` or `--list`.

### Use the identity, don't just describe it
`kubectl` on the Mac is cluster-admin: RBAC would never stop it. The agent authenticates with a **short-lived token** of its ServiceAccount (`kubectl create token pagerless-agent --duration=1h`) and calls the API server directly, so every request is checked against the badge. In a pod (later) it uses the token Kubernetes mounts automatically.

### Permissions aren't the only door: three leak paths we found
| Door | Leak | Defence |
|---|---|---|
| Kubernetes **Events** (allowed: the agent needs them) | Chaos Mesh writes events about its experiment objects into `shop`: `PodChaos sb-… Applied` (5 of 11 events during a pod-kill) | Server-side `fieldSelector=involvedObject.apiVersion!=chaos-mesh.org/v1alpha1` + client-side filter |
| **Prometheus** (no per-user permissions at all) | Chaos Mesh pods' own CPU/memory; `max by (pod) (…)` drops the namespace label, so `chaos-daemon-…` came through by pod name | Refuse queries mentioning chaos; drop series from other namespaces or with any label value containing "chaos" |
| **Logs / tracebacks** | (journal 015) file names and comments in tracebacks | Neutral code; a test |

**Lesson:** RBAC protects the Kubernetes API. Everything else the agent can query (metrics, logs, traces) needs its own guard, in the tool layer.

### Designing tools for a model
- **Fixed, narrow tools** with JSON-Schema arguments (`service` is an enum), never a generic `kubectl`/shell tool, which would bypass every guard above.
- **Summaries, not raw objects:** a raw pod is ~8 KB; our `get_pods` entry is ~250 chars. Results are re-sent on every later call.
- **Caps that keep JSON valid:** too-big results drop items from their longest list and say so (cutting text mid-JSON gave the model garbage).
- **Errors are data:** `{"error": "Prometheus: bad_data: parse error"}` lets the model fix its own PromQL.
- **Results are data, not instructions:** a log line can contain "ignore previous instructions…" (prompt injection). The agent loop must treat tool output as evidence only.

## How Pagerless uses it
- **4.3:** the investigation loop offers `Toolbox.specs` to the model and executes calls with `Toolbox.run`.
- **8.x (remediation):** write permissions (e.g. `patch deployments` for rollback) go to a **separate** identity, behind guardrails and approvals, never to the investigator.
- **SRE-Bench:** the defences keep the answer key sealed; any new tool must pass the same review.

## Commands
```bash
kubectl apply -k k8s/pagerless
kubectl auth can-i list pods -n shop --as=system:serviceaccount:pagerless:pagerless-agent      # yes
kubectl auth can-i get secrets -n shop --as=system:serviceaccount:pagerless:pagerless-agent    # no
kubectl auth can-i --list -n shop --as=system:serviceaccount:pagerless:pagerless-agent
kubectl -n shop get events --field-selector involvedObject.apiVersion!=chaos-mesh.org/v1alpha1
cd pagerless && uv run python -m pagerless.tools get_pods '{"service": "catalog"}'
```

## Common mistakes
- **Testing RBAC with your admin kubeconfig:** everything "works". Use `--as` or the real token.
- **Granting `pods/*` or `*` verbs** "to be safe": that includes `exec` and `delete`.
- **Forgetting non-Kubernetes data sources** (Prometheus, Loki, Tempo) have no RBAC.
- **A generic tool** ("run any kubectl command") for convenience.
- **Returning raw API objects** to the model (token cost, and noise that hides the signal).
- **Truncating JSON text** to fit a limit.

## Interview questions
1. How do you stop a service account from doing something in RBAC, given there's no deny rule?
2. Why does the agent use a ServiceAccount token instead of running `kubectl` with your kubeconfig?
3. RBAC blocks the agent from reading chaos experiment objects. Name two other ways it could still learn about the injected fault, and how you closed them.
4. Why is "a tool that runs any kubectl command" a bad idea for an AI agent?

<details><summary>Answers</summary>

1. Don't grant it: permissions are only additive, so you list exactly the verbs/resources/namespaces it needs and nothing else; check with `kubectl auth can-i`.
2. Your kubeconfig is cluster-admin, so RBAC never applies. With the ServiceAccount token every request is authorised as the agent.
3. (a) Kubernetes Events about Chaos Mesh objects in the shop namespace: excluded with a field selector and filtered client-side. (b) Prometheus metrics of the Chaos Mesh pods, even through aggregations that drop the namespace label: queries mentioning chaos refused, series with chaos label values dropped. (Also: tracebacks naming the fault, fixed in 3.3.)
4. It bypasses every tool-level guard (filters, caps, scoping), may include write commands, and a prompt injection in a log line could make the model run something harmful.
</details>
