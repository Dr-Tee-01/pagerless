# Scenario runner (steps 3.2, 3.3)

Injects a failure from the catalogue and records the **ground truth** (the answer key) in MongoDB
`sre_bench.ground_truth`. See `docs/concepts/16-ground-truth-and-scenarios.md`.

```bash
cd chaos/runner
uv run python -m runner list                       # the 10 scenarios and their correct answers
uv run python -m runner validate                   # server dry-run of every manifest; bad images on every worker?
uv run python -m runner run delay-catalog          # one run (gate → jitter → record → inject → observe → remove → recover → impact → cool-down)
uv run python -m runner run --random --count 3     # random runs back to back
uv run python -m runner run delay-catalog --observe 240   # keep the fault 240 s (also sets the chaos duration)
uv run python -m runner history --n 10             # the answer key
uv run python -m runner cleanup                    # delete leftover chaos objects; roll back a bad release left running
uv run python -m runner eval --runs 10 --seed 2    # the eval (step 4.4): inject → page the agent → grade → sre_bench.agent_results
uv run python -m runner eval-report --prompt <hash> # accuracy from stored results (one prompt version)
uv run pytest -q                                   # tests (cluster dry-run tests skip without the cluster)
```

Needs: the kind cluster up (`./scripts/k8s-up.sh`), Prometheus on `localhost:8009`, shoppers running.
The answer key is reached via `kubectl port-forward pod/mongo-0 27018:27017` (opened and closed by the runner).
**Never give the Pagerless agent access to `sre_bench`**, to `chaos-mesh.org` objects, or to `pods/exec`
(the bad releases carry `BUILD_VARIANT` in their environment).

Two kinds of scenario:
- **Chaos** (7): a Chaos Mesh object breaks healthy code (pod kill, delay, partition, CPU stress).
- **Bad deploy** (3, step 3.3): `bad-deploy-catalog-{crash,errors,leak}` roll out catalog `0.9.3` / `0.9.2` / `0.9.1`
  with `kubectl set image` + change-cause; removal is `kubectl rollout undo --to-revision=<the one recorded before>`.
  The gate requires catalog fully rolled out on the good `0.9` first. See `docs/concepts/17-rollouts-and-rollbacks.md`.
