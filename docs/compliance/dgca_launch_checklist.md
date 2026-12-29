# India Drone Rules 2021 — DGCA Launch Compliance Checklist (`S15-T5-ST3`)

- [x] **Weight Class & Operational Envelope:** Micro (`>250 g–2 kg`) & Small (`>2–25 kg`) profiles encoded in `sim/models/x500_360cam/profiles/` and `SafetyProfile` (Layer 1/2).
- [x] **Geo-fencing & DigitalSky Zone Integration:** Projected 3D NFZ/Red/Yellow/Green zone engine implemented in `packages/drone-safety-guardrails/geofence.py`.
- [x] **Remote ID Status & Audit Schema:** `RemoteIdStatus` tracked on telemetry and preflight contracts.
- [ ] **Type Certificate (TC) & UIN Registration:** Pending physical aircraft manufacturing & DGCA DigitalSky submission *(Legal/Ops)*.
- [ ] **Remote Pilot Licence (RPL) Verification:** Required for Mode B (`SUPERVISED_COMMERCIAL`) flights *(Ops)*.
- [ ] **No Permission No Takeoff (NPNT) Flight Module Sign-Off:** Production firmware sign-off pending hardware certification *(Legal/Safety)*.
- [ ] **Local Police / Temporary Red Zone Advisory Feed:** Production API subscription pending *(Ops)*.
- [ ] **Third-Party Aviation Liability Insurance:** Active policy certificate required prior to Stage 3 open-field trial *(Finance/Legal)*.
- [ ] **24-Hour Incident Reporting SOP:** Mandatory DGCA accident notification workflow integrated with `FlightBlackBoxLedger` reconstruction.
