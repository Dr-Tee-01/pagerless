# Scenario runner (step 3.2)

Injects a failure from the catalogue and records the **ground truth** (the answer key) in MongoDB
`sre_bench.ground_truth`. See `docs/concepts/16-ground-truth-and-scenarios.md`.

```bash
cd chaos/runner
uv run python -m runner list                       # the 7 scenarios and their correct answers
uv run python -m runner validate                   # server dry-run of every manifest
uv run python -m runner run delay-catalog          # one run (gate → jitter → record → inject → observe → remove → recover → impact → cool-down)
uv run python -m runner run --random --count 3     # random runs back to back
uv run python -m runner history --n 10             # the answer key
uv run python -m runner cleanup                    # delete any chaos object the runner left behind
uv run pytest -q                                   # tests (cluster dry-run tests skip without the cluster)
```

Needs: the kind cluster up (`./scripts/k8s-up.sh`), Prometheus on `localhost:8009`, shoppers running.
The answer key is reached via `kubectl port-forward pod/mongo-0 27018:27017` (opened and closed by the runner).
**Never give the Pagerless agent access to `sre_bench`** or to `chaos-mesh.org` objects.
