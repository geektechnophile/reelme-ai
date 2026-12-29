"""ASGI entrypoint for uvicorn (``services.gateway.main:app``) plus a programmatic runner.

Startup fails fast: configuration is validated before the first request, so a bad
``REELME_*`` value crashes the container at boot (visible in ``docker logs``) instead of
turning into 500s at traffic time.

Graceful shutdown: ``run()`` forwards ``SIGTERM``/``SIGINT`` to uvicorn, which runs the
FastAPI lifespan shutdown, where the shared HTTP client and the flight-controller adapter
are closed. ``timeout_graceful_shutdown`` bounds the drain so a wedged connection cannot
block a rolling deploy forever.
"""

from __future__ import annotations

import sys

import uvicorn
from fastapi import FastAPI

from services.gateway.app import create_gateway_app
from services.platform.logging import configure_logging, get_logger
from services.platform.settings import ConfigError, Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application (also usable as a uvicorn ``--factory`` target)."""
    app, _ = create_gateway_app(settings=settings)
    return app


app = create_app()


def run(settings: Settings | None = None) -> None:
    """Run the gateway with production server defaults."""
    resolved = settings or get_settings()
    configure_logging(
        level=resolved.log_level,
        log_format=resolved.log_format,
        service=resolved.service_name,
    )
    log = get_logger("gateway.bootstrap")
    log.info("gateway_bootstrap", extra={"event": "gateway_bootstrap", "status": resolved.port})
    uvicorn.run(
        app,
        host=resolved.host,
        port=resolved.port,
        proxy_headers=True,
        # Only trust forwarded headers from loopback/known proxies by default.
        forwarded_allow_ips="127.0.0.1",
        timeout_graceful_shutdown=int(resolved.shutdown_grace_s),
        access_log=False,
        log_config=None,
    )


def _main() -> int:
    try:
        run()
    except ConfigError as exc:
        # Configuration failures are a deployment error, not a crash: report them clearly
        # (variable names and rules only — never values) and exit non-zero.
        print(f"[gateway] configuration error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
