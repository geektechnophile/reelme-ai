# ADR-004: Dual Operating Modes (Mode A Solo Recreational vs. Mode B Supervised Commercial DaaS)

**Status:** Accepted (Primary Launch SKU Selection Tracked in Gate 0 Sign-Off)  
**Date:** December 22, 2026  
**Story:** `S0-T1`, `S0-T4` | **Requirements:** `BR-12`, `BR-20`, `BR-21`, `BR-27`

## Context
A hands-free solo athlete/traveler product conflicts legally with commercial Indian aviation requirements (under India Drone Rules 2021, commercial Micro/Small operations require a licensed Remote Pilot Licence holder, and heavier Small aircraft require Type Certification, UIN, and an independent physical RF TX kill-switch). Forcing a solo tourist to carry an RF TX and RPL kills product-market fit; ignoring Drone Rules 2021 creates illegal operations.

## Decision
Architect **two explicit, config-selected `operating_mode` values** enforced inside `ExecutionContext`, `FlightPlan`, `PreflightAttestation`, and `DynamicConfigLoader` (never hard-coded branches):
1. **`SOLO_REC_HANDS_FREE` (Mode A — Recreational Green Zone):**
   - Strictly restricted to **Nano (`≤250 g`)** or **non-commercial Micro (`>250 g–2 kg`)** aircraft in Green Zone airspace.
   - Enables hands-free Bluetooth earbud wake-word voice, wearable BLE/UWB/GPS beacon (1-button Land/RTH SOS), quick auto-launch/land, and 10-second smart pre-flight summary.
   - Server enforces: airspace Green Zone check, non-commercial attestation, UIN check if `>250 g`, DPDP bystander notice, weather/`IP54+` check, and beacon/link health.
2. **`SUPERVISED_COMMERCIAL` (Mode B — DaaS / Event / Tourism Operator):**
   - Covers commercial **Micro (`≤2 kg`)** and **Small (`>2–25 kg`)** aircraft (e.g., Profile B2 with Orin NX/AGX + LiDAR + Insta360).
   - Traveler wears beacon / taps subject once (zero piloting burden); a **licensed PIC operator holds the RF TX override, spotter protocol, RPL, Type Certificate (if Small), UIN, NPNT, and third-party liability insurance**.
   - Pre-Flight Gate blocks `arm()` unless `pilot_rpl_id`, insurance policy expiry, `uin`, and live physical RF TX link badge are all valid.

## Consequences
- **Positive:** Resolves the legal vs. UX contradiction cleanly; lets both SKUs share 100% of the core 16 packages and contracts.
- **Negative / Risk:** Requires maintaining separate signed org/jurisdiction policy bundles and pre-flight rule sets; **Gate 0 must lock which mode launches first** for MVP GTM focus (recommended: validate Mode A/Profile B1 digitally alongside Mode B commercial pilot compliance if hardware exceeds 250 g / 2 kg).
- **Alternatives Rejected:** Single undifferentiated mode (either illegally deploys commercial Small rigs without RPL/RF TX, or ruins solo traveler UX).
