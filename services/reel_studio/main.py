"""Process entrypoint for the reel studio slice.

Run: `python -m services.reel_studio.main` (or `uvicorn services.reel_studio.main:app`).
Binds 0.0.0.0 by default so a phone on the same LAN can reach `/capture`.
"""

from __future__ import annotations

import os
import sys

import uvicorn
from services.reel_studio.app import create_studio_app
from services.reel_studio.settings import DEFAULT_PORT, StudioSettings

app = create_studio_app()


def _port() -> int:
    raw = os.environ.get("REEL_STUDIO_PORT", "").strip()
    if not raw:
        return DEFAULT_PORT
    try:
        return int(raw)
    except ValueError:
        print(f"REEL_STUDIO_PORT must be an integer, got {raw!r}", file=sys.stderr)
        raise SystemExit(2) from None


def main() -> None:
    settings: StudioSettings = app.state.settings
    host = os.environ.get("REEL_STUDIO_HOST", "0.0.0.0")
    uvicorn.run(
        app,
        host=host,
        port=_port(),
        log_level=os.environ.get("REEL_STUDIO_LOG_LEVEL", "info"),
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
    print(f"reel studio stopping; data in {settings.data_dir.resolve()}", file=sys.stderr)


if __name__ == "__main__":
    main()
