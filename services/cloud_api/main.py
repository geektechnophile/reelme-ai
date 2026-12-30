"""Process entrypoint for the cloud control-plane API.

``uvicorn services.cloud_api.main:app`` — the ASGI app itself lives in
:mod:`services.cloud_api.app`; this module only owns process-level concerns
(typed settings validation, logging bootstrap, signal handling).
"""

from __future__ import annotations

import signal
import sys
from types import FrameType

from reliability_kit.logging import configure_logging, get_logger

from services.cloud_api.app import create_cloud_api_app
from services.platform.settings import ConfigError, load_settings

logger = get_logger("reelme.cloud_api.main")

try:
    settings = load_settings()
except ConfigError as exc:  # pragma: no cover - exercised by startup-validation tests
    print(f"cloud-api: invalid configuration: {exc}", file=sys.stderr)
    raise

configure_logging(
    level=settings.log_level,
    log_format=settings.log_format,
    # ``Settings.service_name`` defaults to the gateway name; the control plane must not
    # emit logs claiming to be another service.
    service=(
        "reelme-cloud-api"
        if settings.service_name in {"", "reelme-gateway"}
        else settings.service_name
    ),
)

app = create_cloud_api_app(settings=settings)


def _handle_signal(signum: int, _frame: FrameType | None) -> None:  # pragma: no cover
    logger.info("shutdown_signal_received", extra={"event": "shutdown", "status": signum})
    raise SystemExit(0)


def install_signal_handlers() -> None:  # pragma: no cover - signal wiring
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)


install_signal_handlers()
