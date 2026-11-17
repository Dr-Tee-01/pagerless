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


def secret_value(namespace: str, name: str, key: str) -> str:
    raw = kubectl("-n", namespace, "get", "secret", name, "-o", f"jsonpath={{.data.{key}}}")
    return base64.b64decode(raw).decode()


@contextmanager
def port_forward(target: str, local_port: int, remote_port: int, namespace: str):
    """`kubectl port-forward` for the duration of a `with` block."""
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
