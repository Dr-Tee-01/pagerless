"""Small kubectl helpers (subprocess + JSON: transparent, and the same commands you'd type)."""

import base64
import json
import socket
import subprocess
import time
from contextlib import contextmanager

CHAOS_KINDS = "podchaos,networkchaos,stresschaos"


def kubectl(*args: str, stdin: str | None = None) -> str:
    result = subprocess.run(["kubectl", *args], input=stdin, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def apply(manifest: dict, dry_run: bool = False) -> str:
    extra = ["--dry-run=server"] if dry_run else []
    return kubectl("apply", "-f", "-", *extra, stdin=json.dumps(manifest)).strip()


def get(kind: str, name: str, namespace: str) -> dict | None:
    try:
        return json.loads(kubectl("-n", namespace, "get", kind, name, "-o", "json"))
    except RuntimeError as exc:
        if "NotFound" in str(exc):
            return None
        raise


def delete(kind: str, name: str, namespace: str) -> None:
    kubectl("-n", namespace, "delete", kind, name, "--ignore-not-found", "--wait=true")


def runner_chaos_objects() -> list[dict]:
    """Chaos objects created by the runner (label app.kubernetes.io/managed-by=scenario-runner)."""
    out = kubectl("get", CHAOS_KINDS, "-A", "-l", "app.kubernetes.io/managed-by=scenario-runner", "-o", "json")
    return json.loads(out)["items"]


def any_chaos_objects() -> list[str]:
    out = kubectl("get", CHAOS_KINDS, "-A", "-o", "json")
    return [f'{i["kind"]}/{i["metadata"]["namespace"]}/{i["metadata"]["name"]}' for i in json.loads(out)["items"]]


REVISION = "deployment.kubernetes.io/revision"


def deployment_state(name: str, namespace: str, container: str) -> dict:
    """Image, revision number and whether the rollout has finished (all replicas updated and available)."""
    d = get("deployment", name, namespace)
    if d is None:
        raise RuntimeError(f"deployment {namespace}/{name} not found")
    image = next(c["image"] for c in d["spec"]["template"]["spec"]["containers"] if c["name"] == container)
    st, want = d.get("status", {}), d["spec"]["replicas"]
    done = (st.get("observedGeneration") == d["metadata"]["generation"] and st.get("updatedReplicas") == want
            and st.get("availableReplicas") == want and st.get("replicas") == want)
    return {"image": image, "revision": int(d["metadata"]["annotations"][REVISION]), "rollout_complete": done}


def release(name: str, namespace: str, container: str, image: str) -> None:
    """Roll out `image` the way a CI pipeline would: set the image, then record why (change-cause).

    Order matters: the Deployment controller copies the Deployment's annotations onto the ReplicaSet
    of the CURRENT template. Annotating before `set image` would relabel the good release's history
    entry; annotating after lands on the new ReplicaSet. `kubectl rollout history` shows it per
    revision. It names only the tag.
    """
    kubectl("-n", namespace, "set", "image", f"deployment/{name}", f"{container}={image}")
    kubectl("-n", namespace, "annotate", "deployment", name, "--overwrite",
            f"kubernetes.io/change-cause=release {image.rsplit(':', 1)[1]}")


def new_replicaset(name: str, namespace: str, revision: int, timeout: int = 30) -> str:
    """The ReplicaSet the Deployment created for `revision` (what a release actually is in Kubernetes)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for rs in json.loads(kubectl("-n", namespace, "get", "replicaset", "-o", "json"))["items"]:
            owners = [o["name"] for o in rs["metadata"].get("ownerReferences", [])]
            if name in owners and rs["metadata"].get("annotations", {}).get(REVISION) == str(revision):
                return rs["metadata"]["name"]
        time.sleep(1)
    raise TimeoutError(f"no ReplicaSet for {name} revision {revision}")


def rollback(name: str, namespace: str, to_revision: int, timeout: str = "180s") -> None:
    """`kubectl rollout undo` to a specific revision, then wait for the rollout to finish."""
    kubectl("-n", namespace, "rollout", "undo", f"deployment/{name}", f"--to-revision={to_revision}")
    kubectl("-n", namespace, "rollout", "status", f"deployment/{name}", f"--timeout={timeout}")


def nodes_missing_image(image: str) -> list[str]:
    """Worker nodes whose containerd doesn't have `image` (kind nodes are Docker containers)."""
    full = image if "/" in image.split(":")[0] and "." in image.split("/")[0] else f"docker.io/{image}"
    nodes = subprocess.run(["kind", "get", "nodes", "--name", "pagerless"], capture_output=True, text=True).stdout.split()
    return [n for n in nodes if not n.endswith("control-plane")
            and subprocess.run(["docker", "exec", n, "crictl", "inspecti", full], capture_output=True).returncode != 0]


def secret_value(namespace: str, name: str, key: str) -> str:
    raw = kubectl("-n", namespace, "get", "secret", name, "-o", f"jsonpath={{.data.{key}}}")
    return base64.b64decode(raw).decode()


@contextmanager
def port_forward(target: str, local_port: int, remote_port: int, namespace: str):
    """`kubectl port-forward` for the duration of a `with` block.

    The port must be FREE first. The readiness check below only tries to connect, so if another program
    already listens on the port (journal 035: another project's MongoDB on 27018), the check passes and
    the caller talks to the WRONG server, sending it our credentials. Refuse instead."""
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", local_port)) == 0:
            raise RuntimeError(f"local port {local_port} is already in use by another program: refusing to "
                               f"port-forward (see `lsof -nP -iTCP:{local_port} -sTCP:LISTEN`)")
    proc = subprocess.Popen(
        ["kubectl", "-n", namespace, "port-forward", target, f"{local_port}:{remote_port}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", local_port)) == 0:
                    break
            if proc.poll() is not None:
                raise RuntimeError(f"port-forward exited: {proc.stderr.read().strip()}")
            time.sleep(0.3)
        else:
            raise RuntimeError(f"port-forward to {target} not ready on :{local_port}")
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=5)
