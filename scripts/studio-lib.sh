#!/usr/bin/env bash
# Shared helpers for start.sh / stop.sh. Sourced, never executed.
#
# One studio instance is identified by a pid file plus the port it serves, so a stale pid file
# (WSL restart, crashed process) can never make the scripts lie about what is running.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="$REPO_ROOT/.run"
PID_FILE="$RUN_DIR/studio.pid"
LOG_FILE="$RUN_DIR/studio.log"
PORT_FILE="$RUN_DIR/studio.port"
CERT="${REEL_STUDIO_TLS_CERT:-$REPO_ROOT/infra/tls/studio.crt}"
KEY="${REEL_STUDIO_TLS_KEY:-$REPO_ROOT/infra/tls/studio.key}"
PY="$REPO_ROOT/.venv/bin/python"

c_ok() { printf '\033[32m%s\033[0m\n' "$*"; }
c_warn() { printf '\033[33m%s\033[0m\n' "$*"; }
c_err() { printf '\033[31m%s\033[0m\n' "$*" >&2; }
c_dim() { printf '\033[2m%s\033[0m\n' "$*"; }

pid_alive() {
	local pid="${1:-}"
	[[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

# Is the pid in the pid file a live studio process (not a recycled pid)?
studio_pid() {
	[[ -f "$PID_FILE" ]] || return 1
	local pid
	pid="$(tr -dc '0-9' <"$PID_FILE")"
	pid_alive "$pid" || return 1
	grep -qa "services.reel_studio.main" "/proc/$pid/cmdline" 2>/dev/null || return 1
	printf '%s' "$pid"
}

saved_port() {
	if [[ -f "$PORT_FILE" ]]; then tr -dc '0-9' <"$PORT_FILE"; else echo 8099; fi
}

port_of_pid() {
	local pid="$1"
	ss -ltnp 2>/dev/null | awk -v pid="$pid" 'index($0, "pid=" pid ",") {n = split($4, a, ":"); print a[n]; exit}'
}

health_url() {
	local scheme="$1" port="$2"
	printf '%s://127.0.0.1:%s/healthz' "$scheme" "$port"
}

# http_code <url> → 200 or 000; -k because a dev cert is expected.
http_code() {
	curl -sk -o /dev/null --max-time 3 -w '%{http_code}' "$1" 2>/dev/null || echo 000
}

wait_for_health() {
	local scheme="$1" port="$2" tries="${3:-40}"
	local url
	url="$(health_url "$scheme" "$port")"
	for _ in $(seq "$tries"); do
		[[ "$(http_code "$url")" == "200" ]] && return 0
		sleep 0.5
	done
	return 1
}

scheme_for_health() {
	# Whatever answers wins: a plain-HTTP instance must not be reported as HTTPS.
	local port="$1"
	[[ "$(http_code "https://127.0.0.1:$port/healthz")" == "200" ]] && { echo https; return 0; }
	[[ "$(http_code "http://127.0.0.1:$port/healthz")" == "200" ]] && { echo http; return 0; }
	return 1
}

lan_ips() {
	{
		ip -4 route get 192.0.2.1 2>/dev/null |
			awk '{for (i = 1; i < NF; i++) if ($i == "src") print $(i + 1)}'
		hostname -I 2>/dev/null | tr ' ' '\n'
	} | grep -E '^[0-9]+(\.[0-9]+){3}$' | grep -v '^127\.' | sort -u
}

tail_log() {
	[[ -f "$LOG_FILE" ]] && tail -n "${1:-15}" "$LOG_FILE"
}
