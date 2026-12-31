#!/usr/bin/env bash
# "Which URL do I type on the phone?" — answers it, including behind WSL/NAT.
#
#   bash infra/reel_studio/lan_doctor.sh [port]
#   make lan-doctor
#
# Prints: what the app is bound to, which IPv4s exist here, the addresses the phone can actually
# dial (including the Windows host when running inside WSL), and the exact commands left to run.
set -euo pipefail

PORT="${1:-8099}"
CERT="${REEL_STUDIO_TLS_CERT:-infra/tls/studio.crt}"
KEY="${REEL_STUDIO_TLS_KEY:-infra/tls/studio.key}"

is_wsl() { grep -qi microsoft /proc/version 2>/dev/null; }
# REEL_STUDIO_FORCE_WSL=1 exercises the WSL branch where /proc/version is not trustworthy.
WSL=0
if [[ "${REEL_STUDIO_FORCE_WSL:-0}" == 1 ]] || is_wsl; then WSL=1; fi

local_ipv4() {
	ip -4 -o addr show scope global 2>/dev/null |
		awk '{print $2, $4}' | sed 's|/[0-9]*$||' | grep -v '^lo' || true
}

echo "== studio on port $PORT"
if curl -sk --max-time 2 -o /dev/null "https://127.0.0.1:$PORT/healthz"; then
	echo "   running, HTTPS"
	SCHEME=https
elif curl -s --max-time 2 -o /dev/null "http://127.0.0.1:$PORT/healthz"; then
	echo "   running, plain HTTP"
	SCHEME=http
else
	echo "   not answering yet — start it with: make studio-lan (or make studio)"
	SCHEME=https
fi
curl -s --max-time 2 "http://127.0.0.1:$PORT/healthz" 2>/dev/null | head -c 160 && echo || true

echo
echo "== interfaces on this machine"
local_ipv4 | sed 's/^/   /'
if [[ -z "$(local_ipv4)" ]]; then echo "   (none found)"; fi

if [[ "$WSL" == 1 ]]; then
	echo
	echo "== WSL: these are VM addresses; the phone cannot dial them directly"
	win_ips=""
	if command -v ipconfig.exe >/dev/null 2>&1; then
		win_ips="$(ipconfig.exe 2>/dev/null | tr -d '\r' | awk '/IPv4/{print $NF}' | grep -E '^[0-9]+(\.[0-9]+){3}$' | sort -u || true)"
	fi
	if [[ -n "$win_ips" ]]; then
		echo "   Windows IPv4 addresses (these are the candidates for the phone):"
		echo "$win_ips" | sed 's/^/     /'
	else
		echo "   run this in Windows PowerShell to get them:  ipconfig"
	fi
	echo "   reachable only after a forward or mirrored networking:"
	echo "     [wsl2] networkingMode=mirrored   in %UserProfile%\\.wslconfig (Windows 11 22H2+)"
	echo "     or (admin): netsh interface portproxy add v4tov4 listenport=$PORT listenaddress=0.0.0.0 connectport=$PORT connectaddress=<wsl-ip>"
fi

echo
echo "== certificate"
if [[ -f "$CERT" && -f "$KEY" ]]; then
	echo "   $CERT"
	openssl x509 -in "$CERT" -noout -ext subjectAltName 2>/dev/null | tail -1 | sed 's/^ */   /'
else
	echo "   none yet — a phone needs HTTPS: make cert"
fi

echo
echo "== next"
if [[ ! -f "$CERT" || ! -f "$KEY" ]]; then
	echo "   1. make cert"
	if [[ -n "${win_ips:-}" ]]; then
		echo "      (append the Windows IP: REEL_STUDIO_EXTRA_SANS=<windows-ip> make cert)"
	fi
	echo "   2. make studio-lan"
elif [[ "$SCHEME" != https ]]; then
	echo "   1. stop the plain-HTTP studio, then: make studio-lan"
else
	echo "   1. on the phone: https://<address above>:$PORT/capture"
	echo "   2. accept the warning once, allow camera + microphone, tap Use camera, Start recording"
	echo "   3. on a laptop: https://<same address>:$PORT/?watch=<session id>"
fi
