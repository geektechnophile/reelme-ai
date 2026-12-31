# syntax=docker/dockerfile:1.7
#
# Production image for the drone-reel-me gateway + wired companion runtime.
#
# Properties enforced by this file (see docs/architecture/production_hardening_audit.md):
#   * multi-stage build — compilers/wheels never reach the runtime layer,
#   * pinned base image *and* pinned uv version (override deliberately via build args;
#     for a fully immutable deploy pass a digest:
#       --build-arg PYTHON_IMAGE=python:3.11.10-slim-bookworm@sha256:<digest>),
#   * non-root runtime user (UID/GID 10001) with no shell-owned files,
#   * tini as PID 1 so SIGTERM is forwarded and the uvicorn graceful-shutdown path runs,
#   * HEALTHCHECK against /readyz (dependency readiness, not the deep ledger probe),
#   * no build toolchain, no pip cache, no source-control metadata in the final layer.

ARG PYTHON_IMAGE=python:3.11-slim-bookworm
ARG UV_VERSION=0.14.0

# ---------------------------------------------------------------------------
# Stage 1: resolve the locked dependency set into a self-contained virtualenv
# ---------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS builder

ARG UV_VERSION
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "uv==${UV_VERSION}"

# Manifests first: this layer is cached until the lockfile actually changes.
COPY pyproject.toml uv.lock ./
COPY packages ./packages

# `--frozen` fails the build when uv.lock is out of sync with pyproject.toml instead of
# silently resolving a different dependency set at build time.
RUN uv sync --frozen --no-dev --all-packages --no-install-project

COPY apps/drone_reel_me ./apps/drone_reel_me
COPY services ./services
COPY infra ./infra
COPY sim/models/x500_360cam ./sim/models/x500_360cam

# ---------------------------------------------------------------------------
# Stage 2: minimal runtime (no compilers, non-root, healthchecked)
# ---------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime

ARG PYTHON_IMAGE
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PORT=8080 \
    REELME_HOST=0.0.0.0 \
    REELME_LOG_FORMAT=json \
    VIRTUAL_ENV=/app/.venv \
    PATH="/app/.venv/bin:$PATH"

RUN apt-get update \
    && apt-get install -y --no-install-recommends tini \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 reelme \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin reelme

WORKDIR /app

COPY --from=builder --chown=root:root /app/.venv /app/.venv
COPY --chown=root:root pyproject.toml uv.lock ./
COPY --chown=root:root packages ./packages
COPY --chown=root:root apps/drone_reel_me ./apps/drone_reel_me
COPY --chown=root:root services ./services
COPY --chown=root:root infra ./infra
COPY --chown=root:root sim/models/x500_360cam ./sim/models/x500_360cam

USER 10001:10001

EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=5s --retries=3 --start-period=15s \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT','8080')}/readyz\", timeout=3)"

ENTRYPOINT ["/usr/bin/tini", "--"]
# Runs the same validated entrypoint used locally: config is checked before the socket
# opens, SIGTERM drains in-flight work bounded by REELME_SHUTDOWN_GRACE_S.
CMD ["python", "-m", "services.gateway.main"]
