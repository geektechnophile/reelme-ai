#!/usr/bin/env bash
set -euo pipefail

IFACE="${NETEM_IFACE:-eth0}"
DELAY_MS="${NETEM_DELAY_MS:-120}"
JITTER_MS="${NETEM_JITTER_MS:-40}"
LOSS_PCT="${NETEM_LOSS_PCT:-15}"

echo "[netem] Applying tc netem on ${IFACE}: delay=${DELAY_MS}ms jitter=${JITTER_MS}ms loss=${LOSS_PCT}%"
tc qdisc replace dev "${IFACE}" root netem delay "${DELAY_MS}ms" "${JITTER_MS}ms" distribution normal loss "${LOSS_PCT}%"
exec sleep infinity
