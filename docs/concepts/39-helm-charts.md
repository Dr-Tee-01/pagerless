# 39 — Helm charts: packaging a whole system as one installable thing

## In one sentence
A **Helm chart** is a package of Kubernetes templates plus a `values.yaml` of settings, with pinned **dependencies** (other charts); `helm install` renders it and creates everything, `helm upgrade` changes it, `helm uninstall` removes it, and Helm remembers each **release**.

## Analogy: an app installer vs a list of instructions
| Helm | Installing software |
|---|---|
| `k8s-up.sh` + 40 YAML files in order | A README with 40 steps |
| Chart | An installer package |
| `values.yaml` | The installer's options screen |
| Dependencies (Prometheus, Loki, Kafka operator…) | "This app needs these libraries", fetched at pinned versions |
| Release (`helm list`) | The entry in "installed programs", with its version history |

## How Pagerless does it (`charts/pagerless/`)
- **Generated, not hand-copied:** `build.py` renders each `k8s/` kustomize folder with `kubectl kustomize`, turns image tags into values, escapes text Helm would execute (`{{app}}` in the Grafana dashboard), and nests the existing platform values files. `build.py --check` (in CI) fails if the chart drifts from `k8s/`.
- **6 dependencies**, pinned to the same versions as `k8s-up.sh`, each switchable (`loki.enabled: false`). Their CRDs sit in `crds/` folders, which Helm installs before any template, so a `Kafka` or `PodMonitor` object never arrives before its type exists.
- **Names kept stable:** inside an umbrella chart, subcharts would be called `pagerless-loki`; `fullnameOverride` keeps `loki.observability`, which other configs point at.
- **Passwords:** random on first install, read back with `lookup` on upgrade (MongoDB was initialised with them), `helm.sh/resource-policy: keep` so `uninstall` doesn't orphan the data.
- **The seed Job is a hook** (`post-install,post-upgrade`, recreated each time): a Job's pod template can't be changed in place.
- **Images are not Helm's job:** `scripts/build-images.sh` builds and loads them first (a registry push in real life).

## Common mistakes
- Hand-maintaining a chart next to plain YAML: two sources of truth that drift.
- Unpinned dependencies (an upstream release changes your install).
- Random passwords regenerated on every upgrade (the database no longer matches).
- Forgetting subcharts install into the release namespace.

## Interview questions
1. Why do CRDs go in `crds/` rather than `templates/`?
2. Why does the seed Job need to be a hook?
3. What does `lookup` give you that `randAlphaNum` alone doesn't?

<details><summary>Answers</summary>

1. Helm installs `crds/` first and never templates or deletes them, so custom resources in templates can be validated, and uninstall doesn't delete everyone's data of that type.
2. A Job's pod template is immutable; upgrading with a new image would fail. A hook with `before-hook-creation` deletes and recreates it.
3. Stability: it reads the existing Secret, so upgrades keep the same password instead of generating a new one each time.
</details>
