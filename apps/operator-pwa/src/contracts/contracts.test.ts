import { describe, expect, it } from "vitest";
import {
  CONTRACT_SCHEMA_VERSION,
  FlightPlanSchema,
  TelemetryFrameSchema,
} from "./generated";

describe("generated drone-contracts Zod validators (S1-T6)", () => {
  it("exports v1.1.0 contract version", () => {
    expect(CONTRACT_SCHEMA_VERSION).toBe("1.1.0");
  });

  it("validates canonical mission_042 FlightPlan", () => {
    const sample = {
      schema_version: "1.1.0",
      plan_id: "mission_042",
      idempotency_key: "8f3c1b9e-2d1a-4c77-a201-5b9e0d3f7a11",
      mode: "AGENT_CHOREOGRAPHY",
      operating_mode: "SOLO_REC_HANDS_FREE",
      style_profile_id: "sty_cinematic_warm",
      policy_hash: `sha256:${"a".repeat(64)}`,
      config_version: 42,
      created_utc_ns: 1797937200000000000,
      context: {
        tenant_id: "tnt_creator_01",
        org_id: "org_default",
        user_id: "usr_pilot_07",
        pilot_rpl_id: null,
        drone_id: "drn_micro_01",
        uin: "UA00XXXXXXX",
        session_id: "ses_901",
        mission_id: "msn_042",
        command_id: "cmd_104",
        correlation_id: "cor_7e41",
      },
      steps: [
        {
          step_id: "step_1",
          skill_id: "follow_behind",
          skill_version: "1.0.0",
          params: { distance_m: 4.0, altitude_agl_m: 2.2 },
          duration_s: 8.0,
          max_speed_mps: 4.5,
          status: "PENDING",
        },
        {
          step_id: "step_2",
          skill_id: "orbit_subject",
          skill_version: "1.0.0",
          params: { direction: "right", angle_deg: 180.0, radius_m: 5.0 },
          duration_s: 10.0,
          max_speed_mps: 4.0,
          trigger: { when_event: "SUMMIT_STOP", min_confidence: 0.75 },
          status: "PENDING",
        },
      ],
      reel_hint: "sync_climb_with_audio_drop",
      fallback: "hover_and_follow",
    };

    expect(FlightPlanSchema.safeParse(sample).success).toBe(true);
    expect(FlightPlanSchema.safeParse({ ...sample, rogue: 123 }).success).toBe(false);
  });

  it("rejects TelemetryFrame with invalid battery_pct", () => {
    const parsed = TelemetryFrameSchema.safeParse({ battery_pct: 150 });
    expect(parsed.success).toBe(false);
  });
});
