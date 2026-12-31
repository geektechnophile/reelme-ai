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
	echo "== WSL detected: is the phone's address shared with Windows, or NAT-only?"
	win_ips="${REEL_STUDIO_FAKE_WIN_IPS:-}"
	if [[ -n "$win_ips" ]]; then
		win_ips="$(tr ' ' '\n' <<<"$win_ips" | grep -E '^[0-9]+(\.[0-9]+){3}$' | sort -u || true)"
	elif command -v ipconfig.exe >/dev/null 2>&1; then
		win_ips="$(ipconfig.exe 2>/dev/null | tr -d '\r' | awk '/IPv4/{print $NF}' | grep -E '^[0-9]+(\.[0-9]+){3}$' | sort -u || true)"
	fi
	local_ips="$(local_ipv4 | awk '{print $2}')"
	if [[ -n "$win_ips" ]]; then
		echo "   Windows IPv4 addresses:"
		echo "$win_ips" | sed 's/^/     /'
	fi
	shared=""
	for ip in $win_ips; do
		if grep -qx "$ip" <<<"$local_ips"; then shared="$shared $ip"; fi
	done
	if [[ -n "$shared" ]]; then
		echo
		echo "   MIRRORED networking looks active:$shared is also a Windows adapter,"
		echo "   so the phone CAN dial it directly. Nothing to forward."
		echo "   If the phone times out, Windows Firewall is dropping the port —"
		echo "   open an admin PowerShell and allow it:"
		echo "     New-NetFirewallRule -DisplayName reel-studio -Direction Inbound -Protocol TCP -LocalPort $PORT -Action Allow"
		echo "   (mirrored WSL also has a Hyper-V firewall):"
		echo "     Set-NetFirewallHyperVVMSetting -Name '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -DefaultInboundAction Allow"
	else
		echo
		echo "   NAT: these addresses are VM-only, so the phone cannot dial them directly."
		echo "     [wsl2] networkingMode=mirrored   in %UserProfile%\\.wslconfig (Windows 11 22H2+)"
		echo "     or (admin): netsh interface portproxy add v4tov4 listenport=$PORT listenaddress=0.0.0.0 connectport=$PORT connectaddress=<wsl-ip>"
		echo "   then name the Windows IP in the cert: REEL_STUDIO_EXTRA_SANS=<windows-ip> make cert"
	fi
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
echo "== what the phone will experience"
if [[ "$SCHEME" == http ]]; then
	echo "   the studio is serving http:// but the phone page you open is https://"
	echo "   → Chrome reports ERR_EMPTY_RESPONSE / ERR_SSL_PROTOCOL_ERROR. Fix: kill the plain-HTTP"
	echo "     instance and run 'make studio-lan'."
elif [[ "$SCHEME" == https ]]; then
	echo "   https:// — matching what the phone opens. If the phone still shows ERR_EMPTY_RESPONSE,"
	echo "   test from Windows next:  curl.exe -k https://<address>:$PORT/healthz"
	echo "   answers → Wi-Fi/firewall between phone and laptop; fails → WSL↔Windows path."
else
	echo "   nothing is listening yet, so the phone gets ERR_EMPTY_RESPONSE or a refusal."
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
	echo "   1. start HTTPS: make studio-lan    (nothing is listening on $PORT right now)"
else
	echo "   1. on the phone: https://<address above>:$PORT/capture"
	echo "      (do NOT type the studio to browse on the phone's own hotspot address range if the" 
	echo "       laptop is a client — the phone is the router, use the laptop address)"
	echo "   2. accept the warning once, allow camera + microphone, tap Use camera, Start recording"
	echo "   3. on a laptop: https://<same address>:$PORT/?watch=<session id>"
fi
