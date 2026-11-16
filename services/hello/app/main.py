"""hello: the smallest possible service, used to learn Docker and Kubernetes.

Endpoints:
  GET /        -> a greeting + which machine (container/pod) answered
  GET /health  -> {"status": "ok"}  (used by Docker/Kubernetes to check we're alive)
"""

import os
import socket

from fastapi import FastAPI

app = FastAPI(title="hello")  # the web application object uvicorn serves


@app.get("/")
def root() -> dict:
    # socket.gethostname() returns the container's ID inside Docker,
    # and the pod's name inside Kubernetes. Handy for seeing WHICH copy answered.
    return {
        "message": "Hello from Pagerless!",
        "hostname": socket.gethostname(),
        "greeting_from_env": os.getenv("GREETING", "(GREETING not set)"),
    }


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}

@app.get("/info")
def info() -> dict:
    return {"version": os.getenv("APP_VERSION", "dev")}
