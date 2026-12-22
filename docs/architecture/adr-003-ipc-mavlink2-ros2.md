# ADR-003: IPC, MAVLink2 Signing & ROS 2 Jazzy Middleware Architecture

**Status:** Accepted (Pending Gate 0 Architecture Sign-Off)  
**Date:** December 22, 2026  
**Story:** `S0-T1` | **Requirements:** `BR-07`, `BR-18`, `BR-19`, `BR-24`, `BR-32`

## Context
v1.2 mixed ROS 2 Jazzy, Gazebo Transport, raw UDP MAVSDK, and FastAPI without defining transport boundaries, clock domains, signing, or coordinate-frame rules — risking frame-inversion bugs (e.g., NED `+vz` down vs. ENU `-vz` down), unsigned spoofed MAVLink commands, and cross-process stalls.

## Decision
Enforce strict transport boundaries and frame/clock contracts across four domains:
1. **FC Link (Safety Kernel ↔ PX4 SITL/Pixhawk):**
   - `MAVSDK-Python` over **MAVLink2 with packet signing enabled** (key sourced from TPM/Secure Element/secret store in `prod`; unsigned/replayed packets rejected). Optional future swap to `XRCE-DDS` sits cleanly inside `packages/drone-fc-bridge/adapters/`.
   - **Single source of truth for transforms:** `packages/drone-fc-bridge/transforms.py` converts between `WORLD_NED`, `WORLD_ENU`, `BODY_FRD`, `BODY_FLU`, and `CAMERA_OPTICAL`, plus `AltitudeDatum`.
   - **Dual timestamps:** `monotonic_ns` for local TTL/staleness/loop checks; `utc_wall_ns` + `clock_uncertainty_ms` for audit/media sync.
   - Multi-vendor extensibility via `DroneAdapter` ABC + `ArduPilotAdapter` / `DjiSdkAdapter` stubs sharing `test_drone_adapter_conformance.py`.
2. **Safety Kernel ↔ Companion / Gateway IPC:**
   - **Unix Domain Socket (UDS) / ZeroMQ or shared-memory non-blocking ring buffer**, fixed schema, `<2 ms` hop budget, dead-man watchdog. No ROS 2 DDS discovery or FastAPI event loop inside the 50 Hz Safety Kernel process.
3. **Simulation / Sensor Domain (Non-RT Companion):**
   - **Gazebo Harmonic Transport → `ros_gz_bridge` (ROS 2 Jazzy) → shared-memory / NumPy arrays** consumed by `drone-obstacle-avoid`, `scene-env-classifier`, `vision-subject-tracker`, and `video-360-stitcher`.
4. **Client & Cloud Domain:**
   - **TLS 1.3 HTTPS/WSS (`/v1/`)** with OIDC/JWT + RBAC + exclusive Pilot Mutex + `seq_num`/`nonce` replay protection; **WebRTC (`aiortc`/MediaMTX + `coturn` STUN/TURN)** for live video.

## Consequences
- **Positive:** Eliminates frame-sign drift, unsigned MAVLink injection, and ROS 2 DDS stalls affecting the 50 Hz arbiter; keeps core packages transport-agnostic.
- **Negative / Risk:** Adds slight IPC serialization overhead (`<2 ms` target) and requires local `mkcert` + Caddy TLS 1.3 setup for dev (`S2-T1`).
- **Alternatives Rejected:** Direct ROS 2 nodes in Safety Kernel + direct FastAPI→MAVSDK bypass (breaks process isolation and priority arbitration).
