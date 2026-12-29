# Gate 5B — Hardware-in-the-Loop (HIL) & Progressive Field-Test Protocol (`S15-T3`)

> **Status:** Protocol frozen; **physical bench execution & human Safety Officer sign-offs pending hardware rig** (`S15-T3-ST1`–`ST6` tracked honestly as `In Review` / `Blocked - Sign-Off`).

## 1. HIL Rig Architecture (`S15-T3-ST1`–`ST2`)
- **Flight Controller:** Pixhawk 6C/6X running frozen `docs/hardware_handoff/drone_reel_me.params`.
- **Companion Computer:** Jetson Orin NX/AGX (Profile B1/B2) connected via UART/Ethernet MAVLink2 **with SHA-256 packet signing enabled**.
- **Independent Safety Kill-Switch:** Physical hardware motor-cut MOSFET/relay wired directly inline on ESC power/PWM enable rail, commanded by ELRS 900 MHz / Herelink RF TX channel 8 (`<50 ms` measured latency requirement).
- **Simulator Loop:** Gazebo harmonic / PX4 HIL bridge streaming IMU/GPS/baro/LiDAR frames at real-time factor `1.0`.
- **Bench Acceptance Metrics:**
  - [ ] MAVLink2 signed throughput ≥50 Hz command / ≥10 Hz telemetry with 0 signature drops.
  - [ ] Thermal soak (30 min full compute): Orin NX/AGX junction `<85 °C`, zero unscheduled throttle.
  - [ ] Hardware motor-cut relay end-to-end latency **`<50 ms`** (oscilloscope capture attached).

## 2. Progressive 4-Stage Physical Flight Protocol (`S15-T3-ST3`–`ST6`)

### Stage 1 — Tethered Rig Bench Test
- Thrust/RPM linearity, roll/pitch/yaw sign checks, PID step response, artificial fan crosswind, physical kill-switch trip, and forced `EMERGENCY_LAND`.
- **Sign-Off:** `[ ] Pending Flight Test Engineer`

### Stage 2 — Net-Enclosed Indoor / Cage Test
- Low-altitude `AUTO_FOLLOW`, soft/hard `OBSTACLE_BRAKE`, vibration FFT (`gimbal_imu`), Wi-Fi blackout hover-hold → RTH, zero wall contact.
- **Sign-Off:** `[ ] Pending Safety Officer`

### Stage 3 — Open-Field Green Zone VLOS Trial
- Licensed Remote Pilot in Command (PIC) + dedicated visual observer (spotter), DigitalSky Green Zone check, geofence bounce-back, NFZ-aware A\* RTH, live 9:16 reel export check.
- **Sign-Off:** `[ ] Pending Chief Pilot / PIC`

### Stage 4 — Limited Controlled Pilot Beta Entry Criteria (`Gate 5B`)
- 100% Stage 1–3 passed with zero safety incidents.
- `Rule of Three` sim chaos scorecard signed (`0` failures in `N≥120`, nightly `N≥300` soak green).
- Hull + third-party aviation liability insurance bound and active.
- Emergency 24 h DGCA incident reporting SOP laminated in field kit.
