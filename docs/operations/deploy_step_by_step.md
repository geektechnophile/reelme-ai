# Build & deploy, step by step

The reel studio slice is **one Python process** (FastAPI + uvicorn) serving a **prebuilt React
bundle** plus a JSON API, with **ffmpeg** doing the render. There is no database, no Docker
requirement, no external service and no config server for this slice. That is why deployment is
short: build the bundle, start the process, open the URL.

Pick the path that matches what you are doing:

| Path | Use when | Camera works? | Time |
|---|---|---|---|
| **A. Laptop demo** | you are on the same machine you will film from | yes (`localhost` is a secure context) | 5 min |
| **B. Phone on Wi-Fi** | you film on a phone and watch on a laptop | yes, with a self-signed cert | 10 min |
| **C. Always-on server** | the studio must survive reboots / be reachable by name | yes, via Caddy + real cert | 30 min |

---

## 0. Prerequisites

| Need | Version | Why | Check |
|---|---|---|---|
| Python | ≥ 3.11 | the app target | `python3 -V` |
| Node.js + npm | 22.x | only to build the UI bundle | `node -v` |
| uv | ≥ 0.4 | locked dependency install (`make install`) | `uv --version` |
| ffmpeg | any | render. `imageio-ffmpeg` ships one, so no system install needed | `ffmpeg -version` (optional) |

Installing the two tools you may not have (the uv installer drops the binary in `~/.local/bin`,
which is **not** on `PATH` until you source it — the single most common first-run failure):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
. "$HOME/.local/bin/env"          # or: export PATH="$HOME/.local/bin:$PATH"
uv --version                      # → uv 0.14.x
node -v                           # → v22.x  (otherwise: nvm install 22 && nvm use 22)
```

Skipping the `PATH` line makes `make install` fail with `make: uv: No such file or directory`,
and every later step then fails on the missing `.venv/bin/python`. Both now say so explicitly.

No `uv` at all? See §8 — `fastapi`, `uvicorn[standard]` and `imageio-ffmpeg` are the only runtime
deps and a plain venv is verified to run the slice.

---

## 1. Get the code

```bash
git clone -b arena/08b3bb7a-reelme-ai https://github.com/geektechnophile/reelme-ai.git
cd reelme-ai
```

**Branch matters.** All of this lives on the branch that adds the reel studio slice; plain `main`
still carries an older Makefile without `install`, `ui`, `studio` or `check`. The giveaway is

```
make: *** No rule to make target 'install'.  Stop.
```

which means *wrong checkout*, not a broken repo. Confirm before building:

```bash
git branch --show-current                   # → arena/08b3bb7a-reelme-ai
make help | grep -E 'install|studio'        # → both listed
```

Already cloned `main`? Do not re-clone; just move the working tree:

```bash
git fetch origin && git checkout arena/08b3bb7a-reelme-ai
```

---

## 2. Build

```bash
make install               # uv sync --frozen --all-packages --dev --extra capture  → .venv
make ui                    # npm ci + vite build → apps/reel-studio-ui/dist
```

`make install` is reproducible: it resolves the lockfile, it does not resolve "latest". Point it at
a uv binary that is not on `PATH` with `make install UV_CMD=/opt/uv/bin/uv`.
`make ui` emits `dist/index.html` plus hashed assets under `dist/assets/`; the server mounts those
at `/ui/assets/*`. **The bundle is not committed** — if you forget `make ui`, the server still
starts and shows a page saying *"UI is not built — run `make ui`"* instead of a blank screen.

Optional but recommended before you trust a deployment:

```bash
make check                 # lint + mypy strict + 414 pytest + 16 PWA + 24 studio-UI tests
```

Sanity check that the build is where the server will look:

```bash
ls apps/reel-studio-ui/dist/index.html
```

---

## 3. Start and stop (all components)

Two scripts manage the whole slice — `.venv`, the React bundle, the dev certificate and the server
process — so a demo is one command in each direction:

```bash
./start.sh              # background; builds whatever is missing, waits for /healthz, prints URLs
./start.sh --status     # what is running, on which port, healthy or not
./stop.sh               # SIGTERM, waits for the process to exit, frees the port
./stop.sh --force       # SIGKILL if a render ignored SIGTERM
```

| Command | Effect |
|---|---|
| `./start.sh` | HTTPS on `0.0.0.0:8099` with `infra/tls/studio.{crt,key}` (issued if absent) |
| `./start.sh --http` | plain HTTP — camera works on **this machine only** |
| `./start.sh --port 8100` | another port |
| `./start.sh --foreground` | stay in the terminal (Ctrl-C to stop) |
| `./start.sh --status` / `./stop.sh --status` | running? healthy? which port? |
| `make serve` / `make halt` | same as `./start.sh` / `./stop.sh` |

State lives in `.run/` (gitignored): `studio.pid`, `studio.port`, `studio.log`. The pid file is
verified against `/proc/<pid>/cmdline` before it is trusted, so a recycled pid can never make the
scripts report a studio that does not exist. `./stop.sh` refuses to kill anything it did not start —
if the port is held by a server you launched by hand it tells you instead.

## 4. Path A — laptop demo (localhost)

```bash
./start.sh --http        # or make studio, which stays in the foreground
```

`make studio` rebuilds the bundle only when `dist/index.html` is missing, so re-running it is cheap.
It never re-runs `npm ci` behind your back.

```
reel studio: /home/you/reelme-ai/.reel_studio
  this machine : http://127.0.0.1:8099/
  phone / LAN  : http://192.168.1.42:8099/capture
```

Open **http://127.0.0.1:8099/** → Live tab → **Use camera** → **Start recording**. Stop, then the
Studio tab lists the take: play the raw file, mark cuts, **Render vertical reel**, download it.

`localhost` counts as a secure context, so the camera works over plain HTTP *on this machine only*.
That is Path A; it does **not** extend to your phone.

---

## 5. Path B — phone on Wi-Fi (the live setup)

Two extra commands over Path A. The certificate is not optional: browsers refuse `getUserMedia` on
`http://192.168.x.x`, so without it the phone shows a black box, not a camera.

```bash
make cert                  # self-signed cert, SANs = localhost, 127.0.0.1 + every LAN IP of this host
make studio-lan            # same process, HTTPS, on 0.0.0.0:8099
```

```
reel studio: /home/you/reelme-ai/.reel_studio
  this machine : https://127.0.0.1:8099/
  phone / LAN  : https://192.168.1.42:8099/capture
```

On the phone, on the **same Wi-Fi**:

1. Open `https://192.168.1.42:8099/capture` (the URL the banner printed — do not guess it).
2. Accept the warning once: iOS *Show Details → visit this website*; Android *Advanced → Proceed*.
3. Allow **camera** and **microphone**.
4. Live tab → **Use camera** → **Start recording**.

To stop seeing the warning, trust the cert on the device:

* **iOS** — send `infra/tls/studio.crt` to the phone (AirDrop/mail) → Settings → General → VPN &
  Device Management → install profile → Settings → General → About → Certificate Trust Settings →
  enable full trust.
* **Android** — Settings → Security → Encryption & credentials → Install a certificate → CA
  certificate → `studio.crt`. Restart Chrome afterwards.

**Live view on a second screen.** While the phone records, the Live tab relays a 720p JPEG every
250 ms and prints its own "watch on another device ↗" link — or open
`https://192.168.1.42:8099/?watch=<session-id>` on the laptop. It badges `live` and shows frame
age; it goes to `waiting for frames` if the phone stops. This is a 4 fps relay for checking
framing, **not** a video stream — the full-rate take is what appears under Raw captures.

### 5b. WSL2, Docker or any NAT between the phone and the app

The banner prints the address *this process* sees. Inside WSL2 that is a VM address
(`172.x.x.x`) that no phone on your Wi-Fi can dial, and the same applies to a container or a
bridged VM. Fix the path first, then the certificate — the cert must be valid for the address the
**phone** types, not the one the app prints.

**Find out which mode you are in:** compare `ip -4 addr` inside WSL with `ipconfig` in Windows. A
shared address (e.g. both show `192.168.1.42`) means mirrored networking is already on — the phone
can dial it, and the only thing that can still block it is the firewall. A different address, or a
`172.x` in WSL that does not appear in `ipconfig`, means NAT. `make lan-doctor` does this comparison
and prints the verdict.

**Cleanest (Windows 11 22H2+): mirrored networking.** `%UserProfile%\.wslconfig`:

```ini
[wsl2]
networkingMode=mirrored
```

then `wsl --shutdown` and reopen. WSL now shares the Windows address, so the banner prints the
real LAN IP and `make cert` covers it automatically. In this mode **Windows Firewall applies** to
the port, and mirrored WSL adds a Hyper-V firewall on top — allow both (admin PowerShell):

```powershell
New-NetFirewallRule -DisplayName reel-studio -Direction Inbound -Protocol TCP -LocalPort 8099 -Action Allow
Set-NetFirewallHyperVVMSetting -Name '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -DefaultInboundAction Allow
```

A mirrored setup that times out from the phone but answers on `localhost` is almost always this
firewall pair, not the app.

**Alternative: forward the port from Windows** (admin PowerShell), keeping WSL as-is:

```powershell
netsh interface portproxy add v4tov4 listenport=8099 listenaddress=0.0.0.0 `
      connectport=8099 connectaddress=<the 172.x address the banner printed>
New-NetFirewallRule -DisplayName "reel-studio" -Direction Inbound -LocalPort 8099 -Protocol TCP -Action Allow
```

The phone dials the **Windows** LAN IP (`ipconfig` → IPv4 of the Wi-Fi adapter), not the WSL one.
That Windows IP is invisible from inside WSL, so name it when issuing the certificate:

```bash
REEL_STUDIO_EXTRA_SANS=192.168.1.42 make cert     # IPv4 → IP:, hostname → DNS:
make studio-lan
```

Without that extra SAN the phone reaches the app but the certificate does not match the address,
giving `ERR_CERT_COMMON_NAME_INVALID` — proceedable on Android, effectively blocked on iOS.

Check the path before touching the browser:

```bash
# from another machine on the same Wi-Fi
curl -k https://<windows-lan-ip>:8099/healthz
```

**Not sure which URL to type?** `make lan-doctor` prints it: what is running on the port, every
IPv4 this machine has, the Windows host's addresses when it detects WSL, the SANs in your current
certificate, and the one command left to run.

**Firewall.** One port:

```bash
sudo ufw allow 8099/tcp        # ufw
sudo firewall-cmd --add-port=8099/tcp --permanent && sudo firewall-cmd --reload   # firewalld
```

If the phone cannot reach the host at all, `curl -k https://<lan-ip>:8099/healthz` from another
machine separates "host problem" from "network problem". Then check: same SSID/subnet, AP client
isolation off, no VPN on the phone.

---

## 6. Path C — always-on server (systemd, optional Caddy)

The studio binds `0.0.0.0:8099` by default. For a server, bind loopback and let a proxy own TLS.
`infra/reel_studio/Caddyfile` does exactly that and gets a **real** certificate, so no warning:

```bash
# 1. layout
sudo useradd --system --home /srv/reel-studio --shell /usr/sbin/nologin reelstudio
sudo mkdir -p /srv/reel-studio/{app,data} && sudo chown -R reelstudio: /srv/reel-studio
# 2. code + build (as the service user, so .venv and dist are owned correctly)
sudo -u reelstudio git clone https://github.com/geektechnophile/reelme-ai.git /srv/reel-studio/app
cd /srv/reel-studio/app && sudo -u reelstudio make install && sudo -u reelstudio make ui
# 3. config
sudo cp infra/reel_studio/env.example /srv/reel-studio/.env
sudo chmod 600 /srv/reel-studio/.env
sudo -e /srv/reel-studio/.env          # set REEL_STUDIO_TOKEN=$(openssl rand -hex 32)
# 4. service
sudo cp infra/reel_studio/reel-studio.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now reel-studio
sudo systemctl status reel-studio --no-pager
# 5. proxy (replace studio.example.com + email in the Caddyfile first)
sudo cp infra/reel_studio/Caddyfile /etc/caddy/Caddyfile
sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
```

Notes that bite in this path:

* The unit sets `REEL_STUDIO_HOST=127.0.0.1`, so **only** Caddy can reach it. That is the intent.
* `ReadWritePaths=/srv/reel-studio/data` — anything the app writes outside the data dir fails.
* `TimeoutStopSec=90`: a render in flight gets 90 s to finish before the unit is killed.
* nginx instead of Caddy? `client_max_body_size 64m;` and `proxy_read_timeout 60s+` — the defaults
  (1 MiB / 60 s) break the very first 2-second chunk.
* Put `REEL_STUDIO_DATA` on the large volume: raw capture is ≈ 60 MB/min at 8 Mbps, and the default
  per-session cap is 8 GiB (≈ 2¼ hours).

---

## 7. Verify the deployment

```bash
curl -fsS  http://127.0.0.1:8099/healthz          # → {"status":"ok","ffmpeg":true,...,"sessions":N}
curl -sI   http://127.0.0.1:8099/ | head -1       # → 200
curl -s    http://127.0.0.1:8099/ | grep -o '/ui/assets/[^"]*\.js'   # → the hashed bundle
```

Then the end-to-end acceptance run, in the UI:

1. **Live tab** — camera preview appears (not a black box); tapping the subject drops numbered
   marks on that person.
2. **Start recording**, film 20 s, **Stop**. The take appears under Raw captures with a duration.
3. **Studio tab** — play the raw take, scrub, add cuts, pick an angle/tempo.
4. **Render vertical reel** → poster + download. Expected output: **1080 × 1920**, H.264 MP4,
   source audio only (measured reference: 8 s in → 8.0 s out, 2.49 MB).

If steps 1–4 pass, the slice is deployed. Anything not in that list is not part of this slice:
no auto-publish, no bystander blur, no multi-user accounts.

---

## 8. No `uv`? Minimal runtime install

The slice imports only FastAPI, uvicorn and stdlib; ffmpeg comes from `imageio-ffmpeg`. Verified
working in a bare venv:

```bash
python3 -m venv .venv
.venv/bin/pip install fastapi 'uvicorn[standard]' imageio-ffmpeg
make ui                       # still needs node once, on any machine
REEL_STUDIO_DATA=$PWD/.reel_studio .venv/bin/python -m services.reel_studio.main
```

No node on the target host? Build `dist/` elsewhere and ship it:

```bash
rsync -a --delete apps/reel-studio-ui/dist/ host:/srv/reel-studio/app/apps/reel-studio-ui/dist/
# or point the server at wherever it landed:
REEL_STUDIO_UI_DIST=/var/www/reel-studio-dist
```

---

## 9. Operate

| Task | Command |
|---|---|
| Logs (Path A/B) | the terminal, or `REEL_STUDIO_LOG_LEVEL=debug` for detail |
| Logs (Path C) | `journalctl -u reel-studio -f` |
| Restart / upgrade | `git pull && make install && make ui && sudo systemctl restart reel-studio` |
| Roll back | `git checkout <good-tag> && make install && make ui && sudo systemctl restart reel-studio` |
| Disk usage | `du -sh /srv/reel-studio/data/*` |
| Prune old takes/reels | `bash infra/reel_studio/prune.sh /srv/reel-studio/data 14` (dry-run; add `apply` to delete) |
| Bind elsewhere | `REEL_STUDIO_PORT=9000 make studio` (env vars pass through `make`) |
| Who owns a busy port | `sudo ss -ltnp 'sport = :8099'` (or `lsof -i :8099`) |

State layout under `REEL_STUDIO_DATA`:

```
sessions/<id>/session.json      metadata: label, state, chunk count, bytes
sessions/<id>/parts/*.webm      raw capture, one file per uploaded 2 s chunk
sessions/<id>/frame.jpg         newest relayed preview frame (overwritten, never the artifact)
reels/<id>/{video.mp4,poster.jpg,reel.json}
```

Backups only need `sessions/*/parts` and `reels/*` — `frame.jpg` is disposable. The relayed
preview frame is capped at 1 MiB (`REEL_STUDIO_MAX_FRAME_BYTES`) and refused once a take is
finalized, so it can never grow into a second copy of the recording.

---

## 10. Every environment variable

| Variable | Default | Effect |
|---|---|---|
| `REEL_STUDIO_DATA` | `.reel_studio` | state root (raw parts, reels, preview frames) |
| `REEL_STUDIO_HOST` | `0.0.0.0` | bind address (`127.0.0.1` behind a proxy) |
| `REEL_STUDIO_PORT` | `8099` | listen port |
| `REEL_STUDIO_LOG_LEVEL` | `info` | uvicorn log level |
| `REEL_STUDIO_TOKEN` | unset | if set, every write endpoint requires `X-Reel-Token` |
| `REEL_STUDIO_TLS_CERT` / `_KEY` | unset | serve HTTPS directly (`make studio-lan`) |
| `REEL_STUDIO_UI_DIST` | `apps/reel-studio-ui/dist` | where the bundle lives |
| `REEL_STUDIO_FFMPEG` | unset | explicit ffmpeg binary; empty → PATH → bundled |
| `REEL_STUDIO_CHUNK_SECONDS` | `2.0` | chunk length the UI is told to use |
| `REEL_STUDIO_MAX_CHUNK_BYTES` | 48 MiB | reject a torn/oversized chunk |
| `REEL_STUDIO_MAX_SESSION_BYTES` | 8 GiB | stop a runaway recording |
| `REEL_STUDIO_MAX_FRAME_BYTES` | 1 MiB | cap for one relayed preview frame |
| `REEL_STUDIO_RENDER_TIMEOUT_S` | `900` | kill a render that hangs |

`REEL_STUDIO_TOKEN` protects writes only — reads (video, poster, frame) are unauthenticated. That
is fine on a trusted LAN; on the public internet, put the studio behind a proxy that authenticates
or keep it on a VPN.

---

## 11. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `make: *** No rule to make target 'install'` | you are on `main` (§1) | `git checkout arena/08b3bb7a-reelme-ai` |
| `make: uv: No such file or directory` | uv installed to `~/.local/bin`, not on `PATH` | `. "$HOME/.local/bin/env"` then re-run |
| `.venv/bin/python: No such file or directory` | `make install` never completed | fix the line above first, then `make install` |
| Page says "UI is not built" | `dist/` missing | `make ui`, or set `REEL_STUDIO_UI_DIST` |
| Phone camera black / "no camera" | opened over `http://<lan-ip>` | `make cert && make studio-lan` |
| Cert warning every visit | self-signed cert not trusted | install `infra/tls/studio.crt` (§4) |
| Phone cannot connect at all | firewall, client isolation, VPN | `curl -k https://<ip>:8099/healthz` from another host |
| `?watch=` stuck on "waiting for frames" | phone not recording, or frames > 3 s old | start recording; check the relay counter on the Live tab |
| `401` on any write | `REEL_STUDIO_TOKEN` set, token not in the browser | localStorage `reelStudio.token` = the same secret |
| `409` on chunk upload | take already finalized | start a new session |
| `ERROR: [Errno 98] address already in use` | port 8099 is held — often a studio you left running | the startup message names the owner; free it or `REEL_STUDIO_PORT=8100 make studio` |
| Render fails | ffmpeg missing or bad input | `curl /healthz` → `ffmpeg:true`; logs name the exit code |
| Upload dies on a chunk | proxy body/timeout limit | raise `client_max_body_size` / `proxy_read_timeout` |

Full operational detail (token rotation, retention, TLS internals): `reel_studio_runbook.md`.
