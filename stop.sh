#!/usr/bin/env bash
# Stop the reel studio started by ./start.sh.
#
#   ./stop.sh            # graceful SIGTERM, waits for the process to exit
#   ./stop.sh --status   # is it running?
#   ./stop.sh --force    # SIGKILL if SIGTERM was ignored, and clear a stale pid file
#
# Nothing else on the port is touched: if the pid file is gone but something still answers, the
# script says so and leaves it alone (it might be a studio you started by hand).
set -euo pipefail
# shellcheck source=scripts/studio-lib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/studio-lib.sh"

MODE="stop"
GRACE="${STOP_TIMEOUT_S:-20}"
while [[ $# -gt 0 ]]; do
	case "$1" in
		--force|-f) MODE="force"; shift ;;
		--status) MODE="status"; shift ;;
		-h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
		*) c_err "unknown option: $1 (try --help)"; exit 2 ;;
	esac
done

port="$(saved_port)"

if [[ "$MODE" == "status" ]]; then
	if pid="$(studio_pid)"; then
		c_ok "running: pid $pid, port $port"
		exit 0
	fi
	c_warn "stopped"
	exit 1
fi

if ! pid="$(studio_pid)"; then
	rm -f "$PID_FILE" "$PORT_FILE"
	if scheme="$(scheme_for_health "$port")"; then
		c_warn "no pid file, but something answers on port $port (${scheme})"
		c_dim "  it was not started by ./start.sh — stop it yourself if that is what you want:"
		c_dim "  ss -ltnp 'sport = :$port'"
		exit 1
	fi
	c_ok "already stopped (nothing on port $port)"
	exit 0
fi

echo "stopping pid $pid on port $port (SIGTERM, ${GRACE}s grace)"
kill -TERM "$pid" 2>/dev/null || true

for _ in $(seq $((GRACE * 2))); do
	pid_alive "$pid" || break
	sleep 0.5
done

if pid_alive "$pid"; then
	if [[ "$MODE" == "force" ]]; then
		c_warn "still alive after ${GRACE}s — SIGKILL"
		kill -KILL "$pid" 2>/dev/null || true
		sleep 1
	else
		c_err "pid $pid ignored SIGTERM for ${GRACE}s (a render in flight?)"
		c_dim "  wait for it, or: ./stop.sh --force"
		exit 1
	fi
fi

if pid_alive "$pid"; then
	c_err "pid $pid survived SIGKILL — giving up"
	exit 1
fi

rm -f "$PID_FILE" "$PORT_FILE"
if scheme="$(scheme_for_health "$port")"; then
	c_warn "process $pid exited but port $port still answers (${scheme}) — another instance is running"
	exit 1
fi
c_ok "stopped (port $port is free)"
