# Troubleshooting Log

Every error we hit, why it happened, and the fix. Search this file first when something breaks.

| Date | Step | Symptom (exact error) | Root cause | Fix |
|---|---|---|---|---|
| 2026-11-16 | 0.1 | `brew install` still running after 10 min | Slow downloads of large bottles (k9s is ~140 MB) | Run long installs in the background; check progress with `ls -t ~/Library/Caches/Homebrew/downloads` |
| 2026-11-16 | 0.1 | `fatal: not a git repository (or any of the parent directories): .git` | (1) The terminal was in `~`, not the project folder. (2) After moving the project to `~/Desktop/projects/pagerless`, the hidden `.git` folder wasn't copied | `cd ~/Desktop/projects/pagerless` then `git init -b main`. Check with `git rev-parse --show-toplevel`, which prints the repo root if you're inside one |
| 2026-11-16 | 0.1 | uv: `warning: ~/.local/bin is not on your PATH` | uv can install Python launchers there, but the shell doesn't search that folder | Harmless if you always use `uv run`. Otherwise run `uv python update-shell` and open a new terminal |

## General debugging checklist (Kubernetes)
1. `kubectl get pods -A`: anything not `Running`/`Ready`?
2. `kubectl describe pod <name> -n <ns>`: read the **Events** section at the bottom.
3. `kubectl logs <pod> -n <ns> --previous`: logs from the *crashed* container.
4. `kubectl get events -n <ns> --sort-by=.lastTimestamp`: what happened recently?
5. Out of memory on the Mac? `docker stats` and check the OrbStack memory usage.
