# Reel Studio — deploy and operate

> New to this? **`deploy_step_by_step.md`** is the copy-paste build-and-deploy path; this runbook is the reference.

From a fresh host to a reel in someone's hands. Every command below was run in this repository;
numbers quoted are measured on a 2 vCPU / 3 GB box with no GPU and no Docker.

---

## 0. What you are deploying

```
   phone (drone or hand)                     host
 ┌───────────────────────┐           ┌──────────────────────────────┐
 │ /capture page         │   HTTPS   │  TLS proxy (Caddy)           │
 │ getUserMedia          │ ────────► │        │                     │
 │ MediaRecorder, 2 s    │  PUT      │        ▼                     │
 │ chunks, 3 in flight   │  chunks   │  reel_studio  :8099          │
 └───────────────────────┘           │   ├─ sessions/  raw parts    │
                                     │   └─ reels/     mp4 + poster │
 ┌───────────────────────┐   HTTPS   │                              │
 │ laptop browser        │ ◄──────── │  /  studio (cut, render)     │
 └───────────────────────┘  download └──────────────────────────────┘
```

Two clients, one origin: the phone records against the same host the laptop downloads from. There
is **no drone involvement** — no flight control, no arm, no geofence. The drone (if any) only
matters as "the thing holding the phone and giving it internet".

---

## 1. Requirements

| Item | Minimum | Why |
| --- | --- | --- |
| Python | 3.11 | repo-wide `requires-python` |
| `uv` | 0.14 | lockfile-frozen installs |
| CPU | 2 vCPU per concurrent render | x264 `veryfast` uses ~2 cores |
| RAM | 1 GB + ~200 MB per render | ffmpeg process memory |
| Disk | see §9 | raw capture dominates |
| TLS certificate | **mandatory** | `getUserMedia` refuses to run outside a secure context |
| Upstream bandwidth at the phone | ≥ 10 Mbps sustained | capture is 8 Mbps; see §9.3 |

---

## 2. Host preparation

```bash
sudo useradd --system --create-home --shell /usr/sbin/nologin reelstudio
sudo mkdir -p /srv/reel-studio && sudo chown reelstudio:reelstudio /srv/reel-studio
sudo -u reelstudio git clone https://github.com/geektechnophile/reelme-ai /srv/reel-studio/app
sudo -u reelstudio bash -lc 'cd /srv/reel-studio/app && uv sync --frozen --all-packages --dev --extra capture'
# The UI is a compiled React bundle: build it on the host (node 22 needed for this step only).
sudo -u reelstudio bash -lc 'cd /srv/reel-studio/app && make ui'
```

`make ui` runs `npm ci` + `vite build` and writes `apps/reel-studio-ui/dist`. That directory is
what FastAPI serves; if it is missing the studio answers `/` with a "UI is not built" page rather
than a blank screen. Node is a **build-time** dependency — the running service needs only Python.

`--extra capture` installs `imageio-ffmpeg`, which ships a static ffmpeg binary — no distro package
needed. If the host has a system ffmpeg you prefer (hardware encoders, newer x264), skip the extra
and point `REEL_STUDIO_FFMPEG` at it; a system binary always wins over the bundled one.

Verify the binary the app will actually use:

```bash
sudo -u reelstudio bash -lc 'cd /srv/reel-studio/app && .venv/bin/python -c \
  "from services.reel_studio.ffmpeg import resolve_ffmpeg; print(resolve_ffmpeg())"'
# FfmpegBinary(path='/…/ffmpeg-linux-x86_64-v9.0.2', source='imageio-ffmpeg')
```

---

## 3. Configure

Copy `infra/reel_studio/env.example` to `.env` and set at minimum `REEL_STUDIO_DATA` and
`REEL_STUDIO_TOKEN`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `REEL_STUDIO_DATA` | `.reel_studio` | state root — put it on the big disk, not the code volume |
| `REEL_STUDIO_TOKEN` | unset (**open**) | shared secret required in `X-Reel-Token` for every write |
| `REEL_STUDIO_PORT` / `_HOST` | `8099` / `0.0.0.0` | bind address |
| `REEL_STUDIO_CHUNK_SECONDS` | `2.0` | advertised chunk length (client-side recorder uses 2 s) |
| `REEL_STUDIO_MAX_CHUNK_BYTES` | 48 MiB | per-chunk reject threshold |
| `REEL_STUDIO_MAX_SESSION_BYTES` | 8 GiB | per-capture reject threshold |
| `REEL_STUDIO_FFMPEG` | unset | explicit ffmpeg path |
| `REEL_STUDIO_RENDER_TIMEOUT_S` | `900` | per-ffmpeg-process timeout |
| `REEL_STUDIO_UI_DIST` | `apps/reel-studio-ui/dist` | where the compiled UI bundle lives |
| `REEL_STUDIO_TLS_CERT` / `_KEY` | unset (plain HTTP) | serve HTTPS directly, no reverse proxy needed |
| `REEL_STUDIO_MAX_FRAME_BYTES` | 1 MiB | cap for one relayed preview frame |

**Always set the token on anything reachable beyond localhost.** Without it, anyone who can reach
the port can create captures and burn CPU with renders.

---

## 4. Phone on the same Wi-Fi (local live mode)

This is the fastest honest path to "phone films, I watch and cut":

```bash
./start.sh         # starts HTTPS on 0.0.0.0:8099, issuing infra/tls/studio.{crt,key} if missing
                   # (equivalent by hand: make cert && make studio-lan)
./stop.sh          # graceful stop; ./start.sh --status to inspect
```

`make studio-lan` prints the exact URLs, e.g.

```
reel studio: /srv/reel-studio/data
  this machine : https://127.0.0.1:8099/
  phone / LAN  : https://192.168.1.42:8099/capture
```

On the phone: open that URL, accept the certificate warning **once** (Advanced → Proceed), then
allow camera + microphone. Chrome and Safari both refuse `getUserMedia` on
`http://<lan-ip>` — the cert is not optional, it is the difference between a camera and a black
box. To avoid the warning entirely, install the cert as trusted:

* **iOS** — AirDrop/email `infra/tls/studio.crt`, then Settings → General → VPN & Device
  Management → install profile, then Settings → General → About → Certificate Trust Settings →
  enable full trust.
* **Android** — Settings → Security → Encryption & credentials → Install a certificate → CA
  certificate → pick `studio.crt`. Chrome still shows a warning for user-installed CAs until the
  app is restarted.

**Watch it live on a second screen.** While recording, the Live tab relays a 720p JPEG preview at
~4 fps to the server; open the link it prints (`/?watch=<session>`) on a laptop on the same
network. That viewer is a *relay*, not a video stream: it exists so a director can see framing,
and it never becomes the deliverable — the deliverable is the full-rate take under Raw captures.

**Firewall.** Only one port is needed:

```bash
sudo ufw allow 8099/tcp        # or keep it closed and use the Caddy path in §5
```

`make lan-doctor` answers "which URL do I type on the phone?" — it reports the listener, the local
IPv4s, the Windows host addresses under WSL, the certificate's SANs, and the next command.

If the phone cannot connect at all: same SSID/subnet, no "client isolation" on the AP, and no VPN
on the phone. `curl -k https://<lan-ip>:8099/healthz` from another machine proves the host side.

## 4b. TLS termination with a real certificate (do not skip in production)

`/capture` needs a secure context. `http://<host>:8099` works only on `localhost`.

```bash
sudo cp infra/reel_studio/Caddyfile /etc/caddy/Caddyfile     # edit the domain first
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
curl -sS -o /dev/null -w '%{http_code}\n' https://studio.example.com/healthz   # → 200
```

Two proxy settings decide whether uploads work at all:

* **body size** — each chunk is up to 48 MiB. nginx defaults to 1 MiB and will return
  `413` mid-take: set `client_max_body_size 64m;`. Caddy has no default limit.
* **timeouts** — a `PUT` of a 2 s chunk on mobile data can be slow; give it ≥60 s
  (`proxy_read_timeout`, `proxy_send_timeout`).

The bundled `Caddyfile` also proxies `/v1/*` with those settings already applied.

---

## 5. Run it

Smoke first, in the foreground, so configuration errors are visible:

```bash
cd /srv/reel-studio/app
set -a && . ./.env && set +a
.venv/bin/python -m services.reel_studio.main
# INFO: Uvicorn running on http://0.0.0.0:8099
curl -s localhost:8099/healthz
# {"status":"ok","ffmpeg":true,"ffmpeg_source":"imageio-ffmpeg","data_dir":"/srv/reel-studio/data","sessions":0,"reels":0}
```

Then as a service:

```bash
sudo cp infra/reel_studio/reel-studio.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now reel-studio
systemctl status reel-studio --no-pager
journalctl -u reel-studio -f
```

The unit runs as `reelstudio`, restarts on failure, and hardens the process
(`NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=strict` with only the data dir writable).

---

## 6. Verification checklist (do this after every deploy)

Run top to bottom; each line is what "working" looks like.

```bash
BASE=https://studio.example.com
curl -sf $BASE/healthz | grep -q '"ffmpeg":true'        # ffmpeg resolvable
curl -sf $BASE/v1/angles | jq 'length'                  # 6 (jq or: python3 -c 'import json,sys;print(len(json.load(sys.stdin)))')
curl -sfI $BASE/ | head -1                              # 200 on the studio UI
curl -sf $BASE/capture -o /dev/null -w '%{http_code}\n' # 200 on the phone page
```

Then the functional loop (this is exactly the sequence run against the live server in this repo):

| Step | Command / action | Expected |
| --- | --- | --- |
| 1 | `POST /v1/sessions` | `201`, `cap_…` id |
| 2 | `PUT /v1/sessions/{id}/chunks/0…n` | `200` per chunk, `received_seqs` grows |
| 3 | `POST /v1/sessions/{id}/finalize` | `200`, `duration_s`, `width`, `height`, `has_audio` |
| 4 | `POST /v1/reels` with 3 cuts | `202` + `reel_…` id |
| 5 | `GET /v1/reels/{id}` polled | `rendering` → `ready` in ~1× the reel duration |
| 6 | `GET /v1/sessions/{id}/source` | `200`, `video/webm`, `206` on a `Range:` request |
| `PUT`/`GET /v1/sessions/{id}/frame` | relayed preview frame: `200` `image/jpeg`, `no-store`, `X-Frame-Age-Ms` |
| `GET /v1/reels/{id}/video` | `200`, `video/mp4`, ~300 KB per second of reel |
| 7 | Open `$BASE/` on a laptop | the React bundle loads (Studio tab by default); **Studio** tab plays the seekable raw take and any rendered reel |
| 8 | Open `$BASE/capture` **on a phone** → **Live** tab | live preview, tap drops numbered marks with coordinates, REC badge, chunk counter climbs |

Steps 1–6 measured here: an 8 s 1280×720 source uploaded as 3 chunks, finalized at 8.01 s,
rendered in **8.05 s** to a **1080×1920, 8.0 s, 2.49 MB** reel with a burned-in caption.

---

## 7. Operating it

**Health.** `GET /healthz` is unauthenticated and cheap — point your monitor at it. It reports
`ffmpeg:false` if the binary vanished (e.g. someone replaced `.venv`), which is the failure that
otherwise only shows up as a failed render.

**Logs.** `journalctl -u reel-studio`. Requests are uvicorn's default access log; render failures
carry the ffmpeg stderr tail in the job's `error` field and in `reels/<id>/job.json`.

**There are no metrics or traces in this slice.** No Prometheus endpoint, no OTel. If you need
them, `infra/observability` and the kit's metrics registry exist in this repo — wiring them here is
a follow-up, not a shipped feature. Do not assume SLO reporting.

**Restarts.** Job state is persisted to `reels/<id>/job.json`. A render that was in flight when the
process died is marked `failed` with `render interrupted by a studio restart` on the next start —
it will not silently reappear as `ready`. Renders are therefore **not** resumable: the operator
re-renders. Restarting is safe for finished reels and finalized captures.

**Upgrade.**

```bash
sudo -u reelstudio bash -lc 'cd /srv/reel-studio/app && git pull && uv sync --frozen --all-packages --dev --extra capture'
sudo systemctl restart reel-studio
sudo -u reelstudio bash -lc 'cd /srv/reel-studio/app && .venv/bin/pytest tests/unit/test_reel_studio_*.py -q'
```

The last line is the pre-flight for the upgrade: 51 tests, including a real encode.

**Token rotation.** Change `REEL_STUDIO_TOKEN` in `.env`, `systemctl restart reel-studio`. Phones
holding an old token start getting `401` on the next chunk; they must reload `/capture`.

**Disk and retention.** Nothing is ever deleted automatically — there is no TTL in this slice.
Budget it yourself:

| Item | Size |
| --- | --- |
| raw capture | 8 Mbps ≈ **60 MB per minute** |
| rendered reel | ~2.5 Mbps ≈ **19 MB per minute** of finished reel |
| posters | ~100 KB each |

Use `infra/reel_studio/prune.sh` (dry-run by default):

```bash
sudo -u reelstudio bash infra/reel_studio/prune.sh /srv/reel-studio/data 14        # report
sudo -u reelstudio bash infra/reel_studio/prune.sh /srv/reel-studio/data 14 apply  # delete >14d
```

Pruning captures does **not** break already-rendered reels (they own their MP4) but re-rendering
an old reel fails with `capture is not finalized yet`-class errors, so prune captures only after
you are happy with the outputs.

**Backup.** The two directories are the whole state: `sessions/` (raw takes) and `reels/`
(deliverables). A `tar` of `reels/` is enough to keep the deliverable history; `sessions/` is
large and disposable once reels are approved.

---

## 8. Capacity, measured

| Fact | Value | Consequence |
| --- | --- | --- |
| render time | ~1× reel duration on 2 vCPU | a 30 s reel blocks ~30 s |
| concurrency | one thread per job, unbounded | 10 simultaneous renders on a 2-core box will thrash |
| output | 1080×1920, H.264 CRF 20, 30 fps, AAC −14 LUFS | ~2.5 Mbps, Instagram-safe |
| first generation | CRF 18 per cut | two encodes per cut, no mezzanine |
| storage | ~60 MB per minute captured | 1 hour of takes ≈ 3.6 GB |

**There is no job queue limit.** For more than a handful of users, put this behind a queue (the
repo's `render_worker` exists for that) or serialise with a systemd-socket/proxy concurrency limit.

### 8.3 The bandwidth trap (read before using mobile data)

Capture is 8 Mbps from the phone. If the uplink is slower than that, `MediaRecorder` keeps
producing chunks faster than they upload, and the browser's queue grows in **memory** — the take is
safe on the server only up to what has uploaded. Symptoms: upload counter falls behind the
recording clock; the tab eventually dies on a long take.

Mitigations, in order of preference:

1. Lower `videoBitsPerSecond` in `capture.js` (8 Mbps → 3 Mbps is fine for 1080p30 talking-head).
2. Keep takes short (≤2 min) and start a new one.
3. Verify the uplink before trusting it — create a throwaway session and time a 10 MB upload:

   ```bash
   SID=$(curl -s -X POST $BASE/v1/sessions -H 'Content-Type: application/json' -d '{}' \
        | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
   head -c 10000000 /dev/urandom > /tmp/10MB.bin
   curl -s -o /dev/null -w '%{speed_upload} B/s\n' -T /tmp/10MB.bin \
        -H "X-Reel-Token: $REEL_STUDIO_TOKEN" "$BASE/v1/sessions/$SID/chunks/0"
   # want >= 1_000_000 B/s (8 Mbps) with headroom; below that, drop videoBitsPerSecond
   ```
4. Do not promise "cloud-side building while the drone flies on 4G" without testing the uplink on
   site — that assumption is the whole risk of this topology.

---

## 9. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `/capture` shows "camera blocked" | page served over plain HTTP | put TLS in front (§4) or use `localhost` |
| `NotAllowedError` | permission denied / no HTTPS | allow camera, check the padlock |
| `413` on a chunk | proxy body limit | `client_max_body_size 64m` |
| `409 capture has gaps at sequence(s) [4]` | a chunk never arrived | the phone page retries 5×; on failure, restart the capture — the gap is real and will not be papered over |
| `409 capture already finalized` | late chunk after stop | expected; start a new take |
| `400 chunk … sha256 mismatch` | torn upload | automatic retry handles it; repeated means flaky storage |
| `503 ffmpeg is not available` on finalize | binary missing | `uv sync --extra capture` or set `REEL_STUDIO_FFMPEG` |
| reel stuck `rendering`, then `failed` | ffmpeg error | read `error` from `GET /v1/reels/{id}` — it carries the stderr tail |
| reel `failed: render interrupted by a studio restart` | process died mid-render | re-render |
| render succeeds but video is soft | tight framing from a 1080p source | record 4K on the phone |
| caption missing | no font found for `drawtext` | install `fonts-dejavu-core`; `resolve_font()` returns `None` silently otherwise |
| `/` says "UI is not built" | `dist/` absent or `REEL_STUDIO_UI_DIST` wrong | run `make ui` (needs node 22 on the build host) |
| phone shows "no camera" over LAN | page loaded over `http://<lan-ip>` | use `make cert && make studio-lan`, or the Caddy path |
| certificate warning every visit | self-signed cert not trusted on the device | install `infra/tls/studio.crt` as a trusted CA (§4) |
| `?watch=` view stays "waiting for frames" | the phone is not recording, or frames are older than 3 s | recording must be running; check the Live tab's relay counter |
| UI loads, every API call 401 | `REEL_STUDIO_TOKEN` set but the browser has no token | the app reads `localStorage.reelStudio.token`; set it once in the console: `localStorage.setItem("reelStudio.token", "…")` |

---

## 10. What this is not (gaps before "production")

* **No privacy redaction.** Bystander face/plate blur (BR-20) is implemented elsewhere in the repo
  but not in this path. Publishing reels without it is a conscious decision someone must own.
* **No licensed music, no OAuth publish.** "Publish" = download the MP4.
* **Single shared token**, no tenants, no per-user quotas, no audit trail.
* **No metrics/SLOs**, no queue, no GPU path, no HLS preview.
* **Framings, not viewpoints.** One lens cannot give parallax; a second phone is the fix.

Close those before putting this in front of customers; §6 proves the mechanics work, not the
product.

---

## 11. Rollback

```bash
sudo systemctl stop reel-studio
sudo -u reelstudio bash -lc 'cd /srv/reel-studio/app && git checkout <previous-tag> && uv sync --frozen --all-packages --dev --extra capture'
sudo systemctl start reel-studio
curl -sf localhost:8099/healthz
```

State is forward/backward compatible (JSON metadata + numbered part files); an older build ignores
unknown keys. Rendered MP4s are never touched by a rollback.
