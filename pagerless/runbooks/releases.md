# Releases and rollbacks

## Is a release the suspect?
`get_deploy_history` lists revisions newest first. A release is a suspect when it went out shortly before the symptoms (minutes, not hours) and the problem is in that service. `last_change_kind` tells a NEW IMAGE (a release) from the SAME IMAGE (a restart or config change): a restart is not a new version.

## Typical bad releases
Crash on start (the new pods never become ready; the rollout stalls while old pods keep serving), errors on some requests (5xx with an exception in the logs, often a new message), slower responses, or memory growth.

## Rolling back
`kubectl rollout undo deployment/<name>` returns to the previous revision (the deploy history's `previous_image`). Prefer rolling back first and debugging after, when the timing points at the release.
