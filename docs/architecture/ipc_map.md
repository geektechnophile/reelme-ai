# Digital-Twin IPC Port, Topic & Latency Budget Map (`S2-T1`)

**Companion Spec:** `ADR-003` (`docs/architecture/adr-003-ipc-mavlink2-ros2.md`)  
**Status:** Design & Compose Baseline Complete *(measured host p99 latency pending Docker/GPU execution on Profile A WSL2)*

## 1. Network Ports & Transport Map

| Endpoint / Port | Protocol | Producer → Consumer | Rate | Target Latency Budget |
|---|---|---|---|---|
| `14540/udp` | MAVLink2 (**Signed**) | PX4 SITL ↔ `drone-fc-bridge` (Offboard) | 50 Hz cmd / 50 Hz telem | `<10 ms` RTT |
| `14550/udp` | MAVLink2 | PX4 SITL → QGroundControl / Monitor (RO) | 10 Hz | `<25 ms` |
| `14580/udp` | MAVLink2 | PX4 SITL ↔ SDK / HIL Bridge | Event / 20 Hz | `<10 ms` |
| UDS / ring buffer | Fixed binary/JSON schema | Companion ↔ Isolated 50 Hz `ControlArbiter` | 50 Hz | **`<2 ms`** hop |
| `8443/tcp` | **HTTPS / WSS (TLS 1.3)** | Operator PWA ↔ Caddy ↔ Gateway (`:8000`) | `20 Hz` sticks / `10 Hz` HUD | `<30 ms` LAN RTT |
| `8080/tcp` (proxied) | WSS Signaling | Operator PWA ↔ WebRTC (`aiortc`/MediaMTX) | SDP/ICE | `<200 ms` LAN preview |
| `3478/udp,tcp` + `49152–49200/udp` | STUN / TURN (`coturn`) | Cellular/NAT PWA ↔ WebRTC media relay | Adaptive 500k–4M | `<600 ms` p95 TURN |

## 2. ROS 2 Jazzy ↔ Gazebo Harmonic Bridge Topics (`sim/configs/ros_gz_bridge.yaml`)

| ROS 2 Topic | Frame / Datum | Rate | Target p99 Bridge Delay | Consumer |
|---|---|---|---|---|
| `/clock` | Sim clock | 100 Hz | `<1 ms` | All sim nodes |
| `/drone/lidar/points` | `lidar_link` (`BODY_FLU`) | 10 Hz | `<15 ms` | `drone-obstacle-avoid` |
| `/drone/tof/points` | `tof_link` (`BODY_FLU`) | 20 Hz | `<8 ms` | `drone-obstacle-avoid` (thin wires) |
| `/drone/agl/range` | `agl_link` (`AGL_RANGEFINDER`) | 50 Hz | `<5 ms` | `drone-failsafe-monitor`, `guardrails` |
| `/drone/vio/left/image_raw`, `right` | `CAMERA_OPTICAL` | 30 Hz | `<15 ms` | `VIO_LOCAL_NAV` (`S9-T3`) |
| `/drone/imu/camera` | `camera_link` | 200 Hz | `<3 ms` | `ai-reframe-engine` horizon leveling |
| `/drone/beacon/pose` | `WORLD_ENU` | 10–30 Hz | `<10 ms` | `BeaconPoseProvider` (`S12-T3`) |
| `/sim/subject_gt` | `WORLD_ENU` | 30 Hz | `<5 ms` | Sprint 4 baseline ONLY (removed in `S12-T3`!) |

## 3. Resource & Memory Envelope (Profile A RTX 4070 8 GB)
- `gazebo`: capped `10 GB` RAM, `6` vCPUs, 1 GPU (`<8 GB VRAM` target headless or standard).
- `ros_gz_bridge`: capped `4 GB` RAM, `2` vCPUs.
- All model/world/config mounts are **read-only (`:ro`)**.
- Zero `:latest` tags allowed in `sim/docker-compose.yml`.

## 4. Host Verification Checklist (Run on WSL2 GPU Host)
1. `bash sim/scripts/gen_local_tls.sh <WINDOWS_PC_LAN_IP>`
2. `bash sim/scripts/launch_sim.sh --world park --profile micro_under_2kg --headless`
3. Assert healthy stack within `30 s`, record measured `ros2 topic delay` p99 values in this table, and confirm HTTPS `https://localhost:8443/healthz` returns `200 ok`.
