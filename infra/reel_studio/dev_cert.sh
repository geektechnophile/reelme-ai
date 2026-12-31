#!/usr/bin/env bash
# Self-signed TLS material so a phone on the LAN can open /capture.
#
# Browsers only expose getUserMedia in a secure context: https:// or http://localhost.
# A phone hitting http://192.168.x.x gets no camera, full stop. This script issues a cert whose
# SANs include localhost, 127.0.0.1 and every LAN IPv4 of this machine, so
# https://<lan-ip>:8099 works after accepting the one-time browser warning.
#
#   bash infra/reel_studio/dev_cert.sh         # writes infra/tls/studio.{crt,key}
#   make cert && make studio-lan               # same thing, then start HTTPS
#
# Behind a VM or a port forward (WSL2, Docker, NAT) the address the phone dials is not an address
# this machine can discover. Add it explicitly:
#   REEL_STUDIO_EXTRA_SANS=192.168.1.42,studio.local make cert
#
# For production use a real certificate (see infra/reel_studio/Caddyfile) — this is a dev aid.
set -euo pipefail

OUT_DIR="${1:-infra/tls}"
DAYS="${TLS_DAYS:-365}"
CERT="$OUT_DIR/studio.crt"
KEY="$OUT_DIR/studio.key"

mkdir -p "$OUT_DIR"

mapfile -t LAN_IPS < <(
	{
		ip -4 route get 192.0.2.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") print $(i + 1)}'
		hostname -I 2>/dev/null | tr ' ' '\n'
	} | grep -E '^[0-9]+(\.[0-9]+){3}$' | grep -v '^127\.' | sort -u
)

SANS="DNS:localhost,IP:127.0.0.1"
# Extra SANs: bare IPv4 becomes IP:, anything else becomes DNS:. Keeps `IP:1.2.3.4` passthrough.
if [[ -n "${REEL_STUDIO_EXTRA_SANS:-}" ]]; then
	IFS=',' read -r -a extra <<<"${REEL_STUDIO_EXTRA_SANS}"
	for entry in "${extra[@]}"; do
		entry="$(echo "$entry" | tr -d '[:space:]')"
		[[ -z "$entry" ]] && continue
		case "$entry" in
			*:*) SANS="$SANS,$entry" ;;                              # already typed, e.g. IP:10.0.0.2
			*[!0-9.]*) SANS="$SANS,DNS:$entry" ;;                    # a hostname
			*) SANS="$SANS,IP:$entry" ;;                             # a bare IPv4
		esac
	done
fi
for ip in "${LAN_IPS[@]:-}"; do
	[[ -n "$ip" ]] && SANS="$SANS,IP:$ip"
done

echo "issuing self-signed certificate"
echo "  subject : CN=reel-studio.local"
echo "  SANs    : $SANS"
echo "  validity: $DAYS days"

openssl req -x509 -nodes -newkey rsa:2048 -sha256 -days "$DAYS" \
	-keyout "$KEY" -out "$CERT" \
	-subj "/CN=reel-studio.local/O=Reel Studio dev" \
	-addext "subjectAltName=$SANS" 2>/dev/null

chmod 600 "$KEY"
chmod 644 "$CERT"

echo "wrote $CERT and $KEY"
echo
echo "start the studio with TLS:"
echo "  REEL_STUDIO_TLS_CERT=$CERT REEL_STUDIO_TLS_KEY=$KEY make studio-lan"
echo
if grep -qi microsoft /proc/version 2>/dev/null; then
	echo
	echo "WSL detected: check whether the address above is shared with Windows before assuming it"
	echo "is reachable. Run 'make lan-doctor' — it compares this VM against 'ipconfig' for you."
	echo "If it is NAT-only, the phone cannot dial it; mirror or forward the port:"
	echo "  Windows 11 22H2+: %UserProfile%\\.wslconfig → [wsl2] networkingMode=mirrored (then wsl --shutdown)"
	echo "  or (admin PowerShell): netsh interface portproxy add v4tov4 listenport=8099"
	echo "       listenaddress=0.0.0.0 connectport=8099 connectaddress=<wsl-ip-above>"
	echo "  and re-issue this cert with the Windows LAN IP:"
	echo "       REEL_STUDIO_EXTRA_SANS=<windows-lan-ip> make cert"
fi
echo
echo "on the phone (same Wi-Fi):"
for ip in "${LAN_IPS[@]:-}"; do
	[[ -n "$ip" ]] && echo "  https://$ip:8099/capture"
done
echo "accept the certificate warning once, then allow camera access."
