# 0002 — Container runtime: OrbStack (Colima as fallback)

**Date:** 2026-11-16 · **Status:** Accepted

## Context
Docker containers need Linux. On macOS, a "container runtime" runs a small Linux VM and exposes the `docker` command. kind runs its Kubernetes nodes as Docker containers, so this choice affects speed and RAM for the whole project.

The machine check found **OrbStack is already installed** and `docker` 29.8 works.

## Options considered
| Option | Pros | Cons |
|---|---|---|
| **OrbStack** | Already installed; fast on Apple Silicon; uses RAM dynamically (gives it back when idle) | Free for personal use; **commercial use needs a paid licence** |
| Colima | Free and open source for any use | Fixed VM size; slightly slower; manual setup |
| Docker Desktop | Most common | Paid licence for larger companies; heavier on RAM |

## Decision
Use **OrbStack**, since it's installed and fastest. **If this is a work laptop and OrbStack's licence doesn't cover you, switch to Colima** — nothing else in the project changes (the `docker` command works the same).

## Consequences
- ✅ No extra install; good performance for a heavy stack.
- ⚠️ Check the licence situation for your machine.
- Switching later: `brew install colima && colima start --cpu 6 --memory 10 --disk 60`.
