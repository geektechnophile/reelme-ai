# STPA / FMEA Hazard Analysis & Initial Hazard Register

**Story:** `S0-T3` (`docs/safety_case/stpa_fmea_hazard_register.md`)  
**Status:** `In Review` (Drafted for Gate 0; **requires Safety Officer review & sign-off**)  
**Date:** December 22, 2026  
**Requirements:** `BR-07`, `BR-11`, `BR-14`, `BR-15`, `BR-16`, `BR-17`, `BR-19`, `BR-24`, `BR-28`

---

## 1. Scoring Scale (Severity × Likelihood)
- **Severity (`S`, 1–5):** `1` Negligible | `2` Minor property | `3` Major damage / minor injury | `4` Serious injury / major loss | `5` Catastrophic (fatality / third-party mass harm)
- **Likelihood (`L`, 1–5, unmitigated):** `1` Remote | `2` Unlikely | `3` Occasional | `4` Probable | `5` Frequent
- **Risk Score:** `R = S × L` (`≥15` Critical/P0 | `8–14` High | `≤7` Moderate/Low)
- **Hard Rule:** Every Critical/High hazard **must** have **at least one independent software mitigation AND one independent hardware/physical mitigation**.

---

## 2. STPA Unsafe Control Actions (UCAs) Summary

| Controller | Unsafe Control Action (UCA) | Type | Linked Hazard(s) |
|---|---|---|---|
| `AgenticFlightDirector` | Emits command exceeding speed, AGL floor, energy margin, or crossing NFZ | Provided incorrectly | `H-01`, `H-02`, `H-08` |
| `ControlArbiter` | Delays `MANUAL` or `OBSTACLE_BRAKE` preemption past `150 ms` / fails to yield to `HARDWARE_RC` | Too late | `H-02`, `H-06`, `H-07` |
| `ControlArbiter` | Triggers `ESTOP` motor-cut mid-air on single accidental tap instead of `HOLD/LAND/RTH` | Provided in wrong mode | `H-03` |
| `DroneSafetyGuardrails` | Computes RTH straight through NFZ/obstacle prism or evaluates WGS84 degrees as flat meters | Provided incorrectly | `H-01`, `H-02` |
| `VisionSubjectTracker` | Switches follow lock silently to bystander during crowd occlusion | Wrong target | `H-09` |
| `CompanionOS` | Hangs, OOMs, or crashes while streaming stale velocity vector to FC | Stopped / corrupted | `H-06` |
| `FailsafeMonitor` | Uses inverted NED `vz` sign or static battery `%` missing voltage sag / headwind | Not provided when needed | `H-03`, `H-04` |
| `Gateway` | Accepts unauthenticated, replayed, or second-pilot WS control frame | Unauthorized source | `H-07` |

---

## 3. Initial Hazard Register (FMEA)

| ID | Hazard | S | L | R | Independent Software Mitigation(s) | Independent Hardware / Physical Mitigation(s) | Owner | Verification Test IDs |
|---|---|---:|---:|---:|---|---|---|---|
| **H-01** | **Flyaway / NFZ / Airspace Breach** | 5 | 3 | **15** | `pyproj` metric ENU 3D geofence + DigitalSky/TFR/Tirupati police cache (fail-closed) + NFZ-aware A* RTH (`S5-T1/T3`) + MAVLink2 signing (`S3-T2`) | PX4 onboard geofence + `NAV_RCL_ACT` + physical RF RC override / kill switch (`<50 ms`) | Robotics / Safety | `S3-T2`, `S5-T1`, `S5-T3`, `S15-T1/T2` |
| **H-02** | **Mid-Air Collision (Static / Moving / Thin Wire / Bird)** | 5 | 4 | **20** | Hybrid 3D VFH/VO + escape replanner (`S9-T1`) + thin-wire speed cap + `OBSTACLE_BRAKE` priority 2 (`S4-T1`) | ToF/stereo + solid-state LiDAR sensor redundancy + prop guards (Stage 1–2 / indoor net) | Autonomy Lead | `S9-T1`, `S15-T1`, `S15-T2` (`force>0.1 N`) |
| **H-03** | **Uncontrolled Descent onto Bystanders** | 5 | 3 | **15** | `CROWD_DENSE` overflight hard block (`S5-T1`), guarded 2-step `ESTOP` vs 1-tap `LAND` (`S8-T3`), NED-safe descent check (`S3-T3`) | Physical RF kill-switch only via PIC + spotter clear-zone SOP (`S15-T3`) + parachute evaluation for Small >2 kg | Safety Officer | `S3-T3`, `S5-T1`, `S8-T3`, `S15-T3` |
| **H-04** | **Battery Thermal Runaway / Rapid Sag / Mid-Flight Exhaustion** | 4 | 3 | **12** | Shared dynamic Wh `energy_model.py` + `min_cell_voltage_v` floor + temp/SoH lock (`S3-T3`, `S5-T2`, `S8-T4`, `S15-T4`) | Smart BMS cell monitoring, fireproof LiPo charging bag SOP, cycle-life retirement lock | Hardware / QA | `S3-T3`, `S5-T2`, `S15-T1`, `S15-T4` |
| **H-05** | **GPS Spoofing, Multipath or Canopy Loss** | 4 | 4 | **16** | `EKF_UNHEALTHY`/`GPS_DEGRADED` detection (`S3-T3`), `VIO_LOCAL_NAV` optical-flow breadcrumb backtrack (`S9-T3`), dual GPS+VIO fail → `EMERGENCY_LAND` | Dual-band GNSS (Profile B2), downward AGL rangefinder, stereo VIO + optical-flow sensors | Robotics Lead | `S2-T2/T3`, `S9-T3`, `S15-T1/T2` |
| **H-06** | **Companion Computer Hang / OOM / Thermal Throttle** | 4 | 4 | **16** | Isolated 50 Hz Safety Kernel process (`ADR-001`), zero ML/Web imports, GC pause control, 24 h soak (`S14-T4`) | **PX4 onboard `COM_OF_LOSS_T`** autonomous hold/RTH + physical RF TX + active cooling (Profile B2) | Robotics / SRE | `S3-T2` (`SIGKILL`), `S4-T1/T3`, `S14-T4`, `S15-T1` |
| **H-07** | **Unauthorized Takeover / Hijack / Replay Attack** | 5 | 2 | **10** | TLS 1.3, OIDC/JWT + RBAC, single-pilot lease mutex, `seq_num`/nonce replay check, MAVLink2 signing (`S3-T2`, `S8-T1`), Ed25519 configs (`S1-T5`) | Hardware TPM/Secure Element pubkey root + dedicated physical RF link (CRSF/ELRS bound) | Security Lead | `S1-T5`, `S3-T2`, `S8-T1`, `S15-T4` |
| **H-08** | **Malicious / Hallucinated / Prompt-Injected LLM Plan** | 4 | 4 | **16** | Read-only config view, zero tool write access, strict `FlightPlan` schema, 100% `GuardrailValidator` gate (`S7-T2`), 50+ red-team suite (`S7-T3`) | Isolated non-RT process; cannot emit raw PWM or bypass `ControlArbiter` | AI / Security | `S1-T3/T5`, `S7-T2`, `S7-T3` |
| **H-09** | **Wrong-Subject Lock / Bystander Chase & Privacy Exposure** | 3 | 4 | **12** | Crowd-ambiguity `HOVER` + PWA prompt (`S12-T2`), ephemeral session-scoped Re-ID, `≥98%` DPDP face/plate blur (`S13-T2`) | Paired wearable BLE/UWB/GPS beacon disambiguation (`S12-T3`) + physical RF override | CV / Privacy | `S12-T2`, `S12-T3`, `S13-T2` |
| **H-10** | **Camera / Gimbal Failure or Corrupt Recording** | 2 | 4 | **8** | Missing-face warning (`S10-T2`), fMP4/MKV + WAL `fsync` recovery (`S11-T1`), `STORAGE_LOW` watchdog, camera IMU fallback | Damped gimbal mount + mechanical lens guard + industrial high-endurance microSD | Media Lead | `S10-T2`, `S11-T1` (`SIGKILL`) |
| **H-11** | **Unforecast Weather / Gust / Rain Beyond `IP54+` Rating** | 4 | 3 | **12** | Pre-flight wind/precip gate (`S8-T4`), `WIND_EXCEEDS_ENVELOPE` watchdog, ground-speed cap decoupled from wind margin (`S4-T2`) | `IP54+` sealing + conformal coating + PIC weather abort authority | Safety / HW | `S4-T2`, `S8-T4`, `S15-T1` |
| **H-12** | **Faulty OTA Firmware / Overdue Mechanical Wear** | 5 | 2 | **10** | Signed A/B OTA (`Mender/RAUC`), airborne/armed lock, auto-rollback on failed `BOOT` (`S15-T4`), prop/LiPo hour lock blocking `arm()` | Dual flash partition hardware + physical pre-flight prop/frame visual inspection | SRE / Ops | `S15-T4`, `S8-T4` |

## 4. Residual Risk Statement
Irreducible physical failures (e.g., catastrophic in-flight propeller snap, direct high-speed bird strike, severe lightning/microburst) cannot be eliminated in software alone. They are mitigated procedurally via **Mode B licensed PIC + spotter + clear-zone operations**, **third-party aviation insurance**, **component lifecycle retirement**, and **progressive field gating (`Gate 5B`)**.
