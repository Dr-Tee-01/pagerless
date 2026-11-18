# Pods crashing or restarting

## Read the reason
`get_pods` shows the last termination: OOMKilled (exit 137) = the container used more memory than its limit; Error with an exit code = the program crashed (read its logs, `--previous`); CrashLoopBackOff = it keeps crashing and Kubernetes waits longer each time. A pod deleted by someone (a kill) shows as a new pod with a new name, not as a restart.

## Memory growth
A memory leak shows as working-set memory rising steadily until OOMKilled, then dropping after the restart (a saw-tooth). Compare with the release history: a leak usually starts with a release.

## Readiness vs liveness
Not-ready pods get no new traffic but keep running; a failing liveness probe restarts the container. A service whose dependency is down usually goes not-ready (its /ready checks the dependency) without crashing.
