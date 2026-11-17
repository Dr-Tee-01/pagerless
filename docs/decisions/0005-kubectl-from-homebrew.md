# 0005 — Use kubectl from Homebrew, not OrbStack's bundled copy

**Date:** 2026-11-17 · **Status:** Accepted

## Context
OrbStack ships its own kubectl (v1.33.9, at `/usr/local/bin/kubectl`). kind 0.33 creates clusters running **Kubernetes 1.37**. kubectl is only supported within **±1 minor version** of the cluster, and kubectl itself printed a skew warning.

## Options considered
| Option | Pros | Cons |
|---|---|---|
| Keep OrbStack's kubectl | Nothing to install | 4 minor versions behind; unsupported; subtle bugs with newer API fields |
| Pin kind to an older Kubernetes image (1.33/1.34) | Matches the old kubectl | Learning on an old version; fights the tools' defaults |
| **`brew install kubectl`** | Current version (1.37.2); `brew upgrade` keeps it current; OrbStack untouched | Two kubectl binaries on the machine, so PATH order matters |

## Decision
Install kubectl with Homebrew. `/opt/homebrew/bin` comes before `/usr/local/bin` in PATH, so the Homebrew copy wins automatically.

## Consequences
- ✅ No skew warning; supported combination.
- ⚠️ If PATH order ever changes, OrbStack's old copy could be used again. Check with `command -v kubectl` (should print `/opt/homebrew/bin/kubectl`) and `kubectl version`.
- When kind is upgraded (newer Kubernetes), run `brew upgrade kubectl` too.
