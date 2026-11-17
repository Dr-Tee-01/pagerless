# k8s/ — Kubernetes configuration

- `kind-cluster.yaml`: the local 3-node cluster (step 0.3)
- `shop/`: ShopVerse (step 1.5). `kubectl apply -k k8s/shop`, or everything from nothing with `./scripts/k8s-up.sh`
- `playground/`: learning experiments from step 0.3 (not applied by default)
- Later: `observability/`, `chaos/`, `pagerless/`
- Helm charts later (Phase 10)
