# Frozen Hardware BOM, Dual-Kill-Switch & RF Override Wiring (`S15-T5-ST1`)

## 1. Frozen Core Bill of Materials (Micro / Small Class)
| Subsystem | Specification | Notes |
|---|---|---|
| Airframe | Quad X 500 mm carbon (`IP54+` weather-sealed avionics bay) | Target AUW `1.28–1.95 kg` (Micro `<2 kg`) |
| Flight Controller | Pixhawk 6C/6X (dual/triple redundant IMU, baro, FMUv6) | Runs frozen `drone_reel_me.params` |
| Companion Compute | **Jetson Orin NX (16 GB) or AGX Orin** | Supports `hevc_nvenc`; Orin Nano **excluded** from NVENC! |
| RF Override TX/RX | ELRS 900 MHz or Herelink HD Link (independent of Wi-Fi/LTE) | Always preempts software arbiter (`<150 ms` spec) |
| Hardware Kill-Switch | Dedicated dual-redundant PWM/power relay on ESC rail | Bound to RF CH8; independent of companion OS |
| 360° Imaging | Dual-fisheye / 6-face common-trigger rig + damped gimbal IMU | AE/AWB/ISO locked |
| Hazard Sensors | 3D 360° LiDAR + short-range stereo/ToF (thin-wire layer) + downward AGL + optical flow | Feeds `drone-obstacle-avoid` & `VIO_LOCAL_NAV` |

## 2. Dual-Kill-Switch & RF Override Schematic (ASCII)
```text
  [LiPo 4S/6S] ──► [Primary Fuse] ──► [HW Motor-Cut Relay (CH8)] ──► [4x ESCs -> Motors]
                                             ▲
                                             │ Hardwired PWM/GPIO (bypasses Companion OS!)
  [ELRS/Herelink RF RX] ──► [CRSF/SBUS] ─────┴──► [Pixhawk RC_IN (Highest Priority)]
                                                         ▲
  [Orin NX/AGX Companion] ──► [MAVLink2 Signed UART] ────┘ (Preempted by RF TX anytime)
```
