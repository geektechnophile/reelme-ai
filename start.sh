#!/usr/bin/env bash
# Start the reel studio (phone capture → vertical reel) in the background.
#
#   ./start.sh                 # HTTPS with infra/tls/studio.{crt,key}, port 8099
#   ./start.sh --http          # plain HTTP (camera works on this machine only)
#   ./start.sh --port 8100
#   ./start.sh --status        # what is running, where, and is it healthy
#   ./start.sh --foreground    # run in this terminal instead of backgrounding
#
# It builds what is missing (venv, React bundle, dev certificate), refuses to start twice, waits
# for /healthz, and prints the URL to open on the phone. Logs: .run/studio.log
set -euo pipefail
# shellcheck source=scripts/studio-lib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/studio-lib.sh"

PORT="${REEL_STUDIO_PORT:-8099}"
HOST="${REEL_STUDIO_HOST:-0.0.0.0}"
SCHEME="https"
MODE="start"

while [[ $# -gt 0 ]]; do
	case "$1" in
		--port) PORT="${2:?--port needs a number}"; shift 2 ;;
		--port=*) PORT="${1#*=}"; shift ;;
		--host) HOST="${2:?--host needs an address}"; shift 2 ;;
		--http) SCHEME="http"; shift ;;
		--https) SCHEME="https"; shift ;;
		--foreground|-f) MODE="foreground"; shift ;;
		--status) MODE="status"; shift ;;
		-h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
		*) c_err "unknown option: $1 (try --help)"; exit 2 ;;
	esac
done

[[ "$PORT" =~ ^[0-9]+$ ]] || { c_err "--port must be a number, got '$PORT'"; exit 2; }

status_report() {
	local pid running_scheme known_port
	# A pid file records the port it was started on, even if the process is now gone (stale file
	# after a crash or a WSL restart) — report that port, not the default one.
	known_port="$(saved_port)"
	if pid="$(studio_pid)"; then
		running_scheme="$(scheme_for_health "$known_port" || true)"
		c_ok "running: pid $pid, port $known_port, ${running_scheme:-not answering}"
		[[ -n "$running_scheme" ]] && echo "  $(health_url "$running_scheme" "$known_port")"
		echo "  log: ${LOG_FILE#"$REPO_ROOT"/}"
		return 0
	fi
	if [[ -f "$PID_FILE" ]]; then
		c_warn "stale pid file (process is gone) — the port it used was $known_port"
		c_dim "  ./stop.sh clears it; ./start.sh replaces it"
	fi
	if running_scheme="$(scheme_for_health "$known_port")"; then
		c_warn "something answers on port $known_port (${running_scheme}) but was not started by this script"
		return 1
	fi
	c_warn "stopped: nothing listening on port $known_port"
	return 1
}

if [[ "$MODE" == "status" ]]; then
	status_report && exit 0 || exit 1
fi

if pid="$(studio_pid)"; then
	c_ok "already running: pid $pid on port $(saved_port)"
	c_dim "  ./stop.sh   to stop it · ./start.sh --status  for detail"
	exit 0
fi

# ── prerequisites ────────────────────────────────────────────────────────────────────────────────
mkdir -p "$RUN_DIR"

if [[ ! -x "$PY" ]]; then
	c_dim "creating .venv (make install)"
	( cd "$REPO_ROOT" && make --no-print-directory install ) || {
		c_err "dependency install failed — see the output above"
		exit 1
	}
fi

if [[ ! -f "$REPO_ROOT/apps/reel-studio-ui/dist/index.html" ]]; then
	c_dim "building the React bundle (make ui)"
	( cd "$REPO_ROOT" && make --no-print-directory ui ) || {
		c_err "UI build failed — install node 22 and retry, or set REEL_STUDIO_UI_DIST"
		exit 1
	}
fi

if [[ "$SCHEME" == "https" ]]; then
	if [[ ! -f "$CERT" || ! -f "$KEY" ]]; then
		c_dim "issuing a dev certificate (make cert)"
		( cd "$REPO_ROOT" && make --no-print-directory cert ) || {
			c_err "certificate generation failed"
			exit 1
		}
	fi
	export REEL_STUDIO_TLS_CERT="$CERT" REEL_STUDIO_TLS_KEY="$KEY"
else
	unset REEL_STUDIO_TLS_CERT REEL_STUDIO_TLS_KEY
fi

# ── run ──────────────────────────────────────────────────────────────────────────────────────────
export REEL_STUDIO_PORT="$PORT" REEL_STUDIO_HOST="$HOST"

if [[ "$MODE" == "foreground" ]]; then
	echo "$PORT" >"$PORT_FILE"
	exec "$PY" -m services.reel_studio.main
fi

cd "$REPO_ROOT"
: >"$LOG_FILE"
nohup "$PY" -m services.reel_studio.main >>"$LOG_FILE" 2>&1 &
pid=$!
echo "$pid" >"$PID_FILE"
echo "$PORT" >"$PORT_FILE"

# Wait for /healthz, but stop waiting the moment the process itself dies: a pre-flight failure
# (port in use, bad TLS material) must be reported in its own words, not as a 20 s silence.
ready=0
for _ in $(seq 40); do
	if [[ "$(http_code "$(health_url "$SCHEME" "$PORT")")" == "200" ]]; then
		ready=1
		break
	fi
	if ! pid_alive "$pid"; then
		c_err "the server exited during startup — it says:"
		tail_log 15
		rm -f "$PID_FILE"
		exit 1
	fi
	sleep 0.5
done
if [[ "$ready" != 1 ]]; then
	c_err "pid $pid is alive but /healthz never answered after 20s — last log lines:"
	tail_log 15
	exit 1
fi

c_ok "reel studio up: pid $pid, ${SCHEME}://$HOST:$PORT"
echo "  this machine : ${SCHEME}://127.0.0.1:$PORT/"
if [[ "$SCHEME" == "https" ]]; then
	while read -r ip; do
		echo "  phone / LAN  : ${SCHEME}://$ip:$PORT/capture"
	done < <(lan_ips)
	echo
	c_dim "  phone must trust the dev cert once; still stuck? ./start.sh --status && make lan-doctor"
else
	echo
	c_warn "  plain HTTP: the camera only works on http://localhost — use --http only for laptop demos"
fi
echo "  log: ${LOG_FILE#"$REPO_ROOT"/}   stop: ./stop.sh"
