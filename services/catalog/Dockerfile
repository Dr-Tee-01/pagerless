# syntax=docker/dockerfile:1
#
# catalog image (same multi-stage pattern as services/hello, see that file for line-by-line notes).
# Multi-stage build:
#   Stage 1 "builder" has the tools needed to INSTALL dependencies (uv).
#   Stage 2 "runtime" gets only the finished result, so the final image is
#   smaller and has fewer things an attacker could use.

# ───────────────────────── Stage 1: builder ─────────────────────────
FROM python:3.12-slim AS builder

# Copy the uv binary out of the official uv image (pinned to the version on your Mac).
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /bin/uv

# UV_COMPILE_BYTECODE: pre-compile .py → .pyc so the container starts faster
# UV_LINK_MODE=copy:   copy files into the venv (the default hard-linking doesn't work across build layers)
# UV_PYTHON_DOWNLOADS=never: use the image's Python 3.12, never download another one
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# ⭐ Layer-caching trick: copy ONLY the dependency files first and install.
# This layer is reused from cache on every rebuild until pyproject.toml/uv.lock change,
# so editing your code doesn't re-download all the packages.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
#   --frozen: install exactly what uv.lock says; fail if it's out of date
#   --no-dev: skip pytest/httpx (only needed for testing)

# Now copy the code. Changing code only invalidates layers from here down.
COPY app ./app

# ───────────────────────── Stage 2: runtime ─────────────────────────
FROM python:3.12-slim AS runtime

# Step 3.3: bad-release images are built with --build-arg BUILD_VARIANT=<bug> (see app/pricing.py).
# Normal builds leave it empty, so no bug is active.
ARG BUILD_VARIANT=""
ENV BUILD_VARIANT=$BUILD_VARIANT

# Run as a normal user, not root: if someone breaks into the app,
# they don't get root inside the container.
RUN useradd --create-home --uid 10001 appuser

WORKDIR /app

# Take ONLY the finished virtual environment and the code from the builder.
# uv itself, and its download cache, stay behind in stage 1.
COPY --from=builder --chown=appuser:appuser /app/.venv /app/.venv
COPY --from=builder --chown=appuser:appuser /app/app /app/app

# Put the venv's binaries (python, uvicorn) first on PATH.
# PYTHONUNBUFFERED: print logs immediately (important: `docker logs` would otherwise lag)
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

USER appuser

# Documentation only: says the app listens on 8000. It does NOT publish the port.
EXPOSE 8000

# Docker checks this every 30 s and marks the container healthy or unhealthy.
# (Kubernetes ignores this and uses its own probes; we'll add those in step 1.5.)
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=2)"

# --host 0.0.0.0: listen on ALL network interfaces. The default (127.0.0.1) would only
# accept connections from inside the container itself, so nothing outside could reach it.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
