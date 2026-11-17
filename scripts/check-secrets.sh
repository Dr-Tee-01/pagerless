#!/usr/bin/env bash
# Refuse to commit if any LIVE password from the cluster appears in the staged changes.
# Run before every commit:   git add . && ./scripts/check-secrets.sh && git commit ...
#
# Why a script (journal 010): an inline zsh one-liner didn't split "ns name key" into words, read
# EMPTY values, and `grep -F ""` matches everything, so it printed false "leaked" alarms and,
# worse, didn't stop the commit. This version runs in bash, refuses empty values, and exits 1.
set -euo pipefail

SECRETS=(
  "shop mongo-credentials password"
  "shop redis-credentials password"
  "observability grafana-admin admin-password"
)

staged=$(git diff --cached)
status=0
for entry in "${SECRETS[@]}"; do
  read -r ns name key <<<"$entry"
  if ! value=$(kubectl -n "$ns" get secret "$name" -o jsonpath="{.data.$key}" 2>/dev/null | base64 -d) || [[ -z "$value" ]]; then
    echo "check-secrets: cannot read $ns/$name ($key); is the cluster up? Refusing to say 'safe'." >&2
    exit 2
  fi
  if grep -qF -- "$value" <<<"$staged"; then
    echo "check-secrets: ❌ $ns/$name is in the staged changes. Unstage it and rotate the password." >&2
    status=1
  fi
done
[[ $status -eq 0 ]] && echo "check-secrets: ✅ no live passwords in the staged changes (${#SECRETS[@]} checked)"
exit $status
