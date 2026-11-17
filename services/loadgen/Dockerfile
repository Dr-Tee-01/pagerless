# syntax=docker/dockerfile:1
# loadgen image: Locust + our locustfile (same multi-stage pattern as services/hello).

FROM python:3.12-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY locustfile.py ./

FROM python:3.12-slim AS runtime
RUN useradd --create-home --uid 10001 appuser
WORKDIR /app
COPY --from=builder --chown=appuser:appuser /app/.venv /app/.venv
COPY --from=builder --chown=appuser:appuser /app/locustfile.py /app/locustfile.py
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER appuser
EXPOSE 8089
# --autostart: start the test immediately AND keep the web UI (port 8089) for watching it live.
# The target (-H) comes from the LOCUST_HOST env var.
CMD ["locust", "--autostart"]
