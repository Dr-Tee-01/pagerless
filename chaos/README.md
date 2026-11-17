# chaos/: breaking things on purpose

- `chaos-mesh-values.yaml`: Chaos Mesh 2.8.8 settings (containerd runtime, **namespace fence**: only `shop`). Installed by `scripts/k8s-up.sh`.
- `experiments/`: one YAML per failure (step 3.1):
  - `01-pod-kill-catalog.yaml`: kill one catalog pod
  - `02-delay-catalog.yaml`: +300 ms on catalog's network for 2 min
  - `03-partition-cart-redis.yaml`: cut cart ↔ redis for 60 s
  - `04-cpu-stress-gateway.yaml`: burn CPU in one gateway pod for 90 s
  - `99-fence-test-grafana.yaml`: must select NOTHING (safety test)
- `observe.py`: peak vs baseline of the key Prometheus signals for a time window (an experiment's fingerprint).
- Next (step 3.2): the scenario runner that injects faults at random and records **ground truth**.

Run one: `kubectl apply -f chaos/experiments/02-delay-catalog.yaml`; stop/clean: `kubectl -n shop delete networkchaos delay-catalog`.
