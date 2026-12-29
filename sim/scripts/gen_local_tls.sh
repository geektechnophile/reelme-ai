#!/usr/bin/env bash
set -euo pipefail

LAN_IP="${1:-127.0.0.1}"
OUT_DIR="infra/tls"
mkdir -p "${OUT_DIR}"

if ! command -v mkcert >/dev/null 2>&1; then
  echo "ERROR: mkcert is not installed. Install mkcert and re-run." >&2
  exit 1
fi

mkcert -install
mkcert \
  -cert-file "${OUT_DIR}/dev.pem" \
  -key-file "${OUT_DIR}/dev-key.pem" \
  "${LAN_IP}" localhost 127.0.0.1 "*.local"

echo "Generated local TLS certs in ${OUT_DIR}/dev.pem (trust rootCA.pem once on test smartphone)."
