# Business Model Lock & Cloud Unit-Economics Model (Gate 0)

**Story:** `S0-T4` (`docs/compliance/business_model_and_unit_economics.md`)  
**Status:** `In Review` (Decision recommendation complete; awaiting Product/Exec ratification)  
**Date:** December 22, 2026 | **Requirements:** `BR-22`, `BR-27`

## 1. Launch SKU Recommendation (Mode A vs. Mode B)
- **Digital Twin / MVP Validation (Sprints 1–14, Profile A):** Build the unified platform supporting **both** `SOLO_REC_HANDS_FREE` and `SUPERVISED_COMMERCIAL` contracts via config.
- **Commercial Pilot Launch Sequence (Gate 6):**
  1. **First Commercial Pilot (`Mode B — Supervised Tourism/Event DaaS`):** Lowest regulatory ambiguity for paid operations (licensed PIC + spotter + RF TX + insurance); predictable recurring venue revenue (heritage-adjacent viewpoints, adventure parks, marathons, cycling events — **outside** prohibited police/temple zones).
  2. **Consumer Self-Serve Rollout (`Mode A — Solo Recreational Micro/Nano`):** Launch once `Profile B1` bench weight/wind tests (`S0-T2`) lock a durable `IP54+` airframe under `2 kg` (or `≤250 g`).

## 2. Config-Driven Entitlement Tiers (Zero Hard-Coded Pricing!)
*(Actual prices, quotas & flags reside in signed org/billing config loaded by `services/cloud-api/`.)*

| Entitlement Flag | `FREE_TRIAL` | `CREATOR_PRO` | `STUDIO_TEAM` | `ENTERPRISE` |
|---|---|---|---|---|
| Active Drones / Org | 1 (Sim/Mode A) | 2 | 10 | Unlimited |
| Max Reels / Month | 3 (watermarked) | 40 (no watermark) | 200 (no watermark) | Contracted |
| Export Resolution | 1080×1920 30 fps | 1080×1920 60 fps | Up to 4K vertical | Custom |
| Raw 360° Retention TTL | 7 days | 30 days | 90 days | Custom (DPDP bound) |
| Cloud LLM Director Quota | 30 prompts/mo | 500 prompts/mo | 3,000 prompts/mo | Contracted / BYO LLM |
| Feature Flags (`enterprise_skills`, `enterprise_fleet`) | Off | Off | Optional | On |
| Payment Rails & Tax | — | UPI / Razorpay / Stripe + GST invoice | Same + PO | Net-30 + HSN/SAC |

## 3. Unit-Economics Model per 30 s Polished Reel (`[PLANNING ESTIMATE]`)
*Assumes 3-minute raw 360° mission bundle (~1.5 GB HEVC segmented) yielding 3 polished 30 s 9:16 reels (`stitch + DPDP blur + beat sync + polish + 3-platform export`). Replace rates with live cloud invoices in `S14-T2` metering.*

$$C_{\text{reel}} = C_{\text{stitch}} + C_{\text{blur+reframe}} + C_{\text{llm}} + C_{\text{storage}} + C_{\text{egress}} + C_{\text{turn}}$$

| Cost Line | Unit Assumption (`[EST]`) | Low Estimate (USD) | Base Estimate (USD) | High / Worst-Case (USD) |
|---|---|---:|---:|---:|
| Cloud GPU — 360° Stitch + DPDP Blur + Reframe/Polish | L4/T4/A10G class, `~45–90 s` GPU/reel (amortized over 3 reels) | $0.03 | $0.07 | $0.16 |
| Cloud LLM Director (`PIIScrubber` + JSON plan) | 4–10 calls/session, ~1.5k tokens/call (amortized /3) | $0.005 | $0.02 | $0.06 |
| S3 Object Storage (30-day TTL cold tier after day 3) | ~1.5 GB raw + 0.15 GB exports (amortized /3) | $0.01 | $0.02 | $0.04 |
| CDN / Egress (preview + downloads) | ~0.4–1.0 GB/reel | $0.01 | $0.04 | $0.09 |
| WebRTC `coturn` TURN relay (cellular users only) | ~20–40% sessions relayed | $0.00 | $0.02 | $0.05 |
| Whisper STT Fallback (iOS / offline) | ~10–30 s audio/reel amortized | $0.002 | $0.005 | $0.01 |
| **Total Variable COGS / Reel (`[EST]`)** | **Excludes hardware, PIC labor & support** | **$0.057** | **$0.175** | **$0.410** |
| **Equivalent INR (approx. @ ₹85/USD)** | Planning ref only | **~₹5** | **~₹15** | **~₹35** |

*Margin Sanity Check (Illustrative):* At a target `CREATOR_PRO` tier priced around ₹799–₹1,499/mo for up to 30–40 reels (assuming 15–20 active avg reels/mo → ₹225–₹300 base COGS), SaaS software gross margin stays **>70% before payment-gateway fees & support**. **Auto-Refund SLA Reserve:** Budget 2% of revenue for automated credit reversals on verified system-fault render/upload failures.

## 4. Open Commercial Decisions for Gate 0 Ratification
- Confirm primary paid pilot SKU (`Mode B DaaS` vs `Mode A Hardware+SaaS`).
- Confirm Razorpay/UPI merchant onboarding & GST HSN/SAC classification with Finance/CA.
