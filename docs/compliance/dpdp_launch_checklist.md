# India DPDP Act 2023 & Rules 2025 — Privacy Launch Checklist (`S15-T5-ST4`)

- [x] **Automated Bystander Face & License-Plate Blur:** Implemented in `packages/privacy-compliance/dpdp.py` (100% synthetic recall verified; consented subject excluded).
- [x] **No-Capture / No-Retention Sensitive Polygon Masking:** Supported for schools, homes, and temple sanctums.
- [x] **Default Ambient Speech Strip:** Raw bystander audio stripped unless explicit `audio_consent_status = "OPTED_IN"`.
- [x] **Ephemeral Session-Scoped Biometric Re-ID:** XOR-encrypted in-memory `EphemeralReIdManager` purged immediately on session end or consent withdrawal.
- [x] **Consent Ledger & Minor/Guardian Verification:** Enforces verifiable guardian consent whenever `is_minor = True`.
- [x] **Cascading Right-to-Erasure API:** Deletes DB rows, raw S3 segments, derived reels, thumbnails, CDN cache & embeddings with PII-free SHA-256 audit receipt.
- [x] **Erasable Layer 5 Creator Style Memory:** `StyleMemoryStore.delete_user_style()` emits `StyleErasureTombstone`.
- [ ] **72-Hour Data Breach Notification Playbook Sign-Off:** Incident comms template ready; DPO & Legal table-top rehearsal pending *(Legal/DPO)*.
- [ ] **Published Privacy Notice (Multi-Language):** Product localization & external counsel approval pending *(Legal)*.
