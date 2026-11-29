# 037 — Helm chart: the whole system as one installable package, generated from k8s/

**Date:** 2026-11-29 · **Roadmap step:** 10.1 · **Branch:** `step/10-polish` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
✅ Phases 0–9.2: the shop, observability, chaos, the agent, detection, safe remediation, SRE-Bench
▶ Phase 10: production polish & showcase → M7
   ✅ 10.1 Helm chart          ← this entry
      10.2 CI · 10.3 MCP server · 10.4 showcase
```
**Analogy:** an app installer instead of a 40-step README. `helm install` = double-click; `values.yaml` = the options screen; dependencies = "this app needs these libraries", fetched at pinned versions.

## 🎯 Goal
One Helm chart installs everything. Done when: `helm install pagerless` on a fresh cluster works.

## 🧠 Concepts learned
- **Helm charts: templates, values, pinned dependencies, CRD order, hooks, stable passwords** → [concepts/39-helm-charts.md](../concepts/39-helm-charts.md)

## 🛠 What we built
| File | What it does |
|---|---|
| `charts/pagerless/build.py` | Generates the chart from `k8s/`: `kubectl kustomize` per folder → templates; image tags → `images:` values; escapes `{{`; nests the platform values files; seed Job → post-install/upgrade hook; `--check` for drift |
| `charts/pagerless/Chart.yaml` (+ `Chart.lock`) | 6 pinned dependencies (kube-prometheus-stack 93.3.1, loki 7.6.0, alloy 1.16.0, tempo 1.24.4, chaos-mesh 2.8.8, strimzi 1.3.1), each with `condition: <name>.enabled` |
| `values.head.yaml` → `values.yaml` | switches per component (shop, pagerless, kafka, dashboards, loadgen), `secrets.create`; generated `images:` and platform blocks; `fullnameOverride` loki/alloy/tempo; Strimzi `watchNamespaces: [kafka]` |
| `templates/shop.yaml`, `pagerless.yaml`, `kafka.yaml`, `dashboards.yaml`, `loadgen.yaml` | generated, never hand-edited |
| `templates/secrets.yaml` | Mongo/Redis/Grafana passwords: random once, kept with `lookup`, `resource-policy: keep` |
| `templates/NOTES.txt` | what to open after install |
| `scripts/build-images.sh` | steps 2–3 of k8s-up.sh moved out (build + load images; `CLUSTER=` for another cluster); k8s-up.sh calls it |
| ADR-0039, concept 39 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `git checkout -b step/10.1-helm main` (later renamed `step/10-polish`) | | |
| 2 | `find k8s -name '*.yaml' \| xargs wc -l`; `grep -nE "helm (upgrade\|install)\|kubectl apply" scripts/k8s-up.sh` | What does an install consist of? | 5 kustomize folders (≈1,750 lines) + 6 Helm charts, in order |
| 3 | `helm version --short`; `helm repo list` | | Helm v4.3.2; the 4 repos are added |
| 4 | `helm pull <chart> --version <v> --untar` ×6 (first try failed: zsh doesn't split `$c` into words) | Where are their CRDs? | chaos-mesh 23 and strimzi 10 CRDs in `crds/`; kube-prometheus-stack's in a `crds` subchart: all installed by Helm before templates |
| 5 | `grep -rhoE "[a-z0-9-]+\.(observability\|kafka\|chaos)…"` | Which addresses must not change? | `loki.observability:3100`, `tempo.observability:3200/4318`, `pagerless-kafka-bootstrap.kafka:9092` |
| 6 | `kubectl kustomize k8s/observability \| grep -c "{{"` | Text Helm would execute? | 13 (the dashboard's `{{app}}` legends); 0 elsewhere |
| 7 | Write `scripts/build-images.sh`; edit k8s-up.sh; `bash -n` both | | syntax ok |
| 8 | Write build.py, Chart.yaml, values.head.yaml, secrets.yaml, NOTES.txt, .helmignore; `python3 charts/pagerless/build.py` | | wrote 6 files; `images:` = cart 0.8, catalog 0.10, gateway 0.8, loadgen 0.3, notifier 0.1, orders 0.1, payment 0.2 |
| 9 | `helm dependency build charts/pagerless` | Fetch the 6 charts (tgz git-ignored, Chart.lock committed) | downloaded |
| 10 | `helm lint charts/pagerless -n observability` | | 1 chart linted, 0 failed |
| 11 | `helm template … \| grep -c "^kind:"` | Render everything | **231 objects** |
| 12 | `helm template … --show-only templates/<t>.yaml \| kubectl apply --dry-run=server -f -` ×5 (Secrets left out) | Validate against the LIVE API server, change nothing | shop 20, pagerless 17, kafka 12, dashboards 2, loadgen 2: **all 53 accepted** |
| 13 | `… --show-only templates/shop.yaml \| grep -A6 "kind: Job"` | Seed hook present? | `helm.sh/hook: post-install,post-upgrade` |
| 14 | `python3 charts/pagerless/build.py --check` | Drift check | chart up to date |
| 15 | `gh workflow run ci.yml --ref main` → e2e on a GitHub runner (journal 038) | Fresh cluster, from nothing | 1st: `mktemp: too few X's` (macOS-only form) → portable mktemp; 2nd: install timed out, Chaos Mesh controller `CrashLoopBackOff`; diagnostics showed **"too many open files"** (Linux inotify limits too low for kind) → raise `fs.inotify.*`; 3rd: **`STATUS: deployed`, shop `{"catalog":"ready","cart":"ready"}`, pod-kill-catalog injected and recovered in 76 s: done** |

## 👀 What we observed, and what it means
- **One source of truth.** The chart is *generated* from `k8s/`, so the kustomize install (k8s-up.sh) and the Helm install can't drift; CI fails if someone edits one and forgets the other.
- **CRD ordering for free:** all three charts that define custom types keep them in `crds/`, which Helm applies before any template.
- **The namespace trade-off:** subcharts install into the release namespace, so in the Helm install Chaos Mesh and Strimzi run in `observability`; our own resources keep their namespaces, and the addresses other configs use stay identical thanks to `fullnameOverride`.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| `helm pull` ×6: "chart … not found" | zsh doesn't word-split `$c` (`set -- $c` got one argument) | One explicit `helm pull` per chart |
| Fresh-cluster install on Linux: `mktemp: too few X's in template` | `mktemp -t name` is macOS-only | `mktemp "${TMPDIR:-/tmp}/name.XXXXXX"` (works on both) |
| Fresh-cluster install: `chaos-controller-manager` CrashLoopBackOff, "too many open files" | Default inotify limits on Linux are too low for a kind cluster this size | `sysctl fs.inotify.max_user_watches=524288 max_user_instances=512` before creating the cluster |
| Runner test `test_bad_releases_are_the_ones_k8s_up_builds`: `'NoneType' object has no attribute 'group'` (found by `ci.sh unit`) | The bad-release list moved to build-images.sh | Test reads build-images.sh |

## 🤔 Decisions made
- [ADR-0039](../decisions/0039-helm-chart.md): chart generated from k8s/, 6 pinned dependencies, release in `observability`, random kept passwords, images built first.

## ✅ Check your understanding
1. Why is the chart generated rather than written by hand?
2. Why does the dashboard ConfigMap need escaping but the values files don't?
3. What would happen on `helm upgrade` if the passwords were `randAlphaNum` without `lookup`?

<details><summary>Answers</summary>

1. k8s/ is still applied by k8s-up.sh; two hand-maintained copies would drift. Generating plus a CI `--check` keeps exactly one source of truth.
2. Templates go through Helm's template engine, so `{{app}}` would be executed; values files are data and are never templated.
3. Every upgrade would write a new password into the Secret while MongoDB and Redis still expect the old one: the shop would lose its databases.
</details>

## 💼 Interview talking points
- "I packaged the whole platform (observability, Kafka, chaos, the app and the agent's identities) as one Helm chart with six pinned dependencies, generated from the kustomize manifests so the two install paths can't drift; CI fails on drift."
- "Passwords are generated on first install and read back with `lookup` on upgrades, with a keep policy, because the databases are initialised with them."

## ❓ Open questions / revisit later
- Switch k8s-up.sh to the chart (one install path).
- Publish the chart to an OCI registry.

## ⏭ Next step
10.2 — CI.
