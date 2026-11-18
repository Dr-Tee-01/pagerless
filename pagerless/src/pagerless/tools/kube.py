"""Talk to the Kubernetes API AS THE AGENT (ServiceAccount pagerless-agent), never as the admin (step 4.2).

Why not just run `kubectl`? kubectl on the Mac uses the cluster-admin kubeconfig: RBAC would never
stop the agent. Here every request carries a short-lived token for pagerless/pagerless-agent, so the
API server enforces exactly k8s/pagerless/rbac.yaml.

  KubeAPI.for_agent()      on the Mac: mints a 1 h token with `kubectl create token` (the operator's
                           credentials are used ONLY for that) and reads the server + CA from the
                           kind-pagerless context
  KubeAPI.for_service_account("pagerless-remediator")   the same, for the remediator (step 8.1): a
                           SEPARATE identity, so the diagnosing agent never holds write permissions
  KubeAPI.in_cluster()     inside a pod: the mounted ServiceAccount token (Phase 4.3+)

The token is held in memory only: never printed, logged or written to disk.
"""

import base64
import json
import ssl
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import httpx2

SA_NAMESPACE, SA_NAME, CONTEXT = "pagerless", "pagerless-agent", "kind-pagerless"
IN_CLUSTER = Path("/var/run/secrets/kubernetes.io/serviceaccount")


class KubeError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"Kubernetes API {status}: {message}")
        self.status = status


class KubeAPI:
    def __init__(self, server: str, token: str, ca_file: str | None = None,
                 transport: httpx2.BaseTransport | None = None):
        self._http = httpx2.Client(base_url=server, timeout=10.0, transport=transport,
                                   verify=ssl.create_default_context(cafile=ca_file) if ca_file else True,
                                   headers={"Authorization": f"Bearer {token}"})

    @classmethod
    def for_agent(cls, duration: str = "1h") -> "KubeAPI":
        return cls.for_service_account(SA_NAME, duration)

    @classmethod
    def for_service_account(cls, name: str, duration: str = "1h") -> "KubeAPI":
        def kubectl(*args: str) -> str:
            r = subprocess.run(["kubectl", "--context", CONTEXT, *args], capture_output=True, text=True)
            if r.returncode != 0:
                raise KubeError(0, f"kubectl {args[0]} failed: {r.stderr.strip()[:200]}")
            return r.stdout

        cfg = json.loads(kubectl("config", "view", "--raw", "--minify", "-o", "json"))
        cluster = cfg["clusters"][0]["cluster"]
        ca = tempfile.NamedTemporaryFile("wb", prefix="kind-ca-", suffix=".crt", delete=False)
        ca.write(base64.b64decode(cluster["certificate-authority-data"]))   # public CA cert, not a secret
        ca.close()
        token = kubectl("-n", SA_NAMESPACE, "create", "token", name, f"--duration={duration}").strip()
        return cls(cluster["server"], token, ca.name)

    @classmethod
    def in_cluster(cls) -> "KubeAPI":
        import os

        server = f"https://{os.environ['KUBERNETES_SERVICE_HOST']}:{os.environ['KUBERNETES_SERVICE_PORT']}"
        return cls(server, (IN_CLUSTER / "token").read_text().strip(), str(IN_CLUSTER / "ca.crt"))

    def get(self, path: str, **params: Any) -> dict:
        r = self._http.get(path, params={k: v for k, v in params.items() if v is not None})
        return self._check(r)

    # Writes (step 8.1; only the remediator's identity is allowed to use them, RBAC decides).
    # dry_run=True → `?dryRun=All`: the API server runs authentication, RBAC, admission policies and
    # validation, then stores NOTHING. A free "would this be allowed, and what would it look like?"
    def patch(self, path: str, body: Any, kind: str = "strategic", dry_run: bool = False) -> dict:
        ctype = {"strategic": "application/strategic-merge-patch+json", "merge": "application/merge-patch+json",
                 "json": "application/json-patch+json"}[kind]
        r = self._http.patch(path, content=json.dumps(body), headers={"Content-Type": ctype},
                             params={"dryRun": "All"} if dry_run else None)
        return self._check(r)

    def post(self, path: str, body: Any, dry_run: bool = False) -> dict:
        r = self._http.post(path, json=body, params={"dryRun": "All"} if dry_run else None)
        return self._check(r, ok=(200, 201))

    @staticmethod
    def _check(r: httpx2.Response, ok: tuple[int, ...] = (200,)) -> dict:
        if r.status_code not in ok:
            try:
                message = r.json().get("message", r.text)
            except ValueError:
                message = r.text
            raise KubeError(r.status_code, message[:400])
        return r.json()
