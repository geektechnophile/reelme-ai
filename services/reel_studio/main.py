"""Process entrypoint for the reel studio slice.

Run: `python -m services.reel_studio.main` (or `uvicorn services.reel_studio.main:app`).
Binds 0.0.0.0 by default so a phone on the same LAN can reach `/capture`.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path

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


def lan_addresses() -> list[str]:
    """Best-effort LAN IPs so the operator knows what to type on the phone."""
    addresses: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # No packet is sent; connect() just asks the kernel which interface would be used.
            probe.connect(("192.0.2.1", 9))
            addresses.append(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            candidate = str(info[4][0])
            if candidate not in addresses and not candidate.startswith("127."):
                addresses.append(candidate)
    except OSError:
        pass
    return addresses


def _tls_material(settings: StudioSettings) -> tuple[str, str] | None:
    """Validate the cert/key pair, or None for plain HTTP."""
    if settings.tls_cert is None and settings.tls_key is None:
        return None
    if settings.tls_cert is None or settings.tls_key is None:
        print(
            "both REEL_STUDIO_TLS_CERT and REEL_STUDIO_TLS_KEY are required for HTTPS",
            file=sys.stderr,
        )
        raise SystemExit(2)
    if not settings.tls_cert.exists() or not settings.tls_key.exists():
        print(f"TLS material missing: {settings.tls_cert} / {settings.tls_key}", file=sys.stderr)
        raise SystemExit(2)
    return str(settings.tls_cert), str(settings.tls_key)


def _looks_like_wsl(proc_version: str) -> bool:
    """WSL kernels report themselves in /proc/version."""
    return "microsoft" in proc_version.lower()


def is_wsl() -> bool:
    try:
        return _looks_like_wsl(Path("/proc/version").read_text(errors="ignore"))
    except OSError:  # pragma: no cover - non-Linux or unreadable procfs
        return False


def is_port_open(port: int, host: str = "127.0.0.1") -> bool:
    """True when something is already listening — checked before binding so the failure is legible."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex((host, port)) == 0


def looks_like_a_studio(port: int, scheme: str) -> bool:
    """Is the listener on this port a reel studio? (healthz shape, not just any 200)."""
    url = f"{scheme}://127.0.0.1:{port}/healthz"
    try:
        with urllib.request.urlopen(url, timeout=1.5) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        return False
    return isinstance(payload, dict) and {"ffmpeg", "sessions"} <= payload.keys()


def _explain_busy_port(port: int, scheme: str) -> None:
    """One screen of guidance instead of 'address already in use' from deep inside uvicorn."""
    other = "http" if scheme == "https" else "https"
    if looks_like_a_studio(port, other):
        running = "plain-HTTP" if other == "http" else "HTTPS"
        print(
            f"reel studio: a {running} studio already holds port {port}, but this run asked for "
            f"{scheme.upper()}",
            file=sys.stderr,
        )
        print(
            "  a phone opening https:// against a plain-HTTP server shows ERR_EMPTY_RESPONSE — stop "
            "it first:",
            file=sys.stderr,
        )
        print(
            "    pkill -f services.reel_studio.main   # then re-run this command", file=sys.stderr
        )
        raise SystemExit(1)
    if looks_like_a_studio(port, scheme):
        print(
            f"reel studio: one is already running on port {port} — open {scheme}://127.0.0.1:{port}/",
            file=sys.stderr,
        )
        print(
            "  (restart it: stop that process first, or run this one elsewhere on a free port)",
            file=sys.stderr,
        )
        raise SystemExit(0)
    print(f"reel studio: port {port} is already in use by another process", file=sys.stderr)
    print(
        f"  see what holds it : sudo ss -ltnp 'sport = :{port}'   # or: lsof -i :{port}",
        file=sys.stderr,
    )
    print(f"  or use another    : REEL_STUDIO_PORT={port + 1} make studio", file=sys.stderr)
    raise SystemExit(1)


def main() -> None:
    settings: StudioSettings = app.state.settings
    host = os.environ.get("REEL_STUDIO_HOST", "0.0.0.0")
    port = _port()
    tls = _tls_material(settings)
    scheme = "https" if tls else "http"
    if host in {"0.0.0.0", "127.0.0.1", "::"} and is_port_open(port):
        _explain_busy_port(port, scheme)
    print(f"reel studio: {settings.data_dir.resolve()}", file=sys.stderr)
    print(f"  this machine : {scheme}://127.0.0.1:{port}/", file=sys.stderr)
    for address in lan_addresses():
        print(f"  phone / LAN  : {scheme}://{address}:{port}/capture", file=sys.stderr)
    if is_wsl():
        print(
            "  WSL note: reachable from a phone only if this address is also a Windows adapter\n"
            "            (mirrored networking). If it is NAT-only, forward it or switch to mirrored,\n"
            "            then name the Windows IP in the cert. Run `make lan-doctor` to see which.",
            file=sys.stderr,
        )
    if not tls:
        print(
            "  note: browsers only allow camera access on https:// or localhost — for a phone on "
            "the LAN add REEL_STUDIO_TLS_CERT/KEY (see `make cert`)",
            file=sys.stderr,
        )
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level=os.environ.get("REEL_STUDIO_LOG_LEVEL", "info"),
        proxy_headers=True,
        forwarded_allow_ips="*",
        ssl_certfile=tls[0] if tls else None,
        ssl_keyfile=tls[1] if tls else None,
    )
    print(f"reel studio stopping; data in {settings.data_dir.resolve()}", file=sys.stderr)


if __name__ == "__main__":
    main()
