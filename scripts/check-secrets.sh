#!/usr/bin/env bash
# Refuse to commit if any LIVE password from the cluster, or any API key from .env, appears in the
# staged changes (or if a .env file itself is staged).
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
checked=${#SECRETS[@]}

# Step 4.1: API keys live in .env (git-ignored). Check every *_KEY / *_TOKEN / *_SECRET value in it.
if [[ -f .env ]]; then
  while IFS='=' read -r var value; do
    [[ "$var" =~ ^[A-Z0-9_]+_(KEY|TOKEN|SECRET)$ ]] || continue
    value="${value%\"}"; value="${value#\"}"
    [[ ${#value} -ge 12 ]] || continue          # empty/placeholder: nothing to leak (never grep for "")
    checked=$((checked + 1))
    if grep -qF -- "$value" <<<"$staged"; then
      echo "check-secrets: ❌ $var from .env is in the staged changes. Unstage it and rotate the key." >&2
      status=1
    fi
  done < .env
fi
# .env itself must never be staged, even if .gitignore is changed by mistake.
if git diff --cached --name-only | grep -qE '(^|/)\.env$'; then
  echo "check-secrets: ❌ a .env file is staged. Run: git restore --staged <path>" >&2
  status=1
fi
# Google API keys that aren't in .env (e.g. pasted into code): the well-known AIza… shape.
if grep -qE '^\+.*AIza[0-9A-Za-z_-]{35}' <<<"$staged"; then
  echo "check-secrets: ❌ something that looks like a Google API key (AIza…) is staged." >&2
  status=1
fi

[[ $status -eq 0 ]] && echo "check-secrets: ✅ no live passwords or keys in the staged changes ($checked checked)"
exit $status
