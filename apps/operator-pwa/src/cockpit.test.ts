import { describe, expect, it } from "vitest";
import { chooseSttEngine, extractWakeWordCommand } from "./agent_chat/voice.js";
import {
  buildRfOverrideBadge,
  GuardedEstopController,
  Mode2JoystickController,
  resolveTapSelection,
  supportsWakeLock,
} from "./manual_pad/joystick.js";
import { buildPreflightSummaryCard, MID_FLIGHT_ACTIONS } from "./preflight_gate/gate.js";
import { formatHudBadges } from "./telemetry_hud/hudModel.js";
import { computePreviewStreamState } from "./video/webrtcClient.js";

describe("Operator PWA Cockpit Safety & UX (Sprint 8)", () => {
  it("applies deadzone and zeroes sticks on every OS/call interruption", () => {
    const joy = new Mode2JoystickController(0.1);
    expect(joy.setAxes({ throttle: 0.05, yaw: 0.55, pitch: -1, roll: 1 }).throttle).toBe(0);
    for (const evt of ["touchcancel", "pointercancel", "visibilitychange", "blur", "incoming_call"] as const) {
      joy.setAxes({ throttle: 0.8, yaw: 0.4, pitch: -0.6, roll: 0.2 });
      expect(joy.handleInterruption(evt)).toEqual({ throttle: 0, yaw: 0, pitch: 0, roll: 0 });
    }
  });

  it("guards MOTOR-CUT E-STOP behind 2s hold + slide confirmation", () => {
    const estop = new GuardedEstopController(2000);
    estop.beginHold(1000);
    expect(estop.evaluateReleaseOrTick(2500, true)).toBe(false); // too short
    expect(estop.evaluateReleaseOrTick(3200, false)).toBe(false); // slide not finished
    expect(estop.evaluateReleaseOrTick(3200, true)).toBe(true);
    expect(estop.isMotorCutConfirmed()).toBe(true);
    estop.cancelHold();
    expect(estop.isMotorCutConfirmed()).toBe(false);
  });

  it("renders color-blind-safe RF badge, wake lock & tap-to-select crowd ambiguity", () => {
    expect(buildRfOverrideBadge(true).shape).toBe("circle");
    expect(buildRfOverrideBadge(false).flashingAlert).toBe(true);
    expect(supportsWakeLock({ wakeLock: {} })).toBe(true);

    const boxes = [
      { trackId: "p1", bboxNorm: [0.1, 0.1, 0.5, 0.9] as [number, number, number, number], confidence: 0.9 },
      { trackId: "p2", bboxNorm: [0.4, 0.1, 0.8, 0.9] as [number, number, number, number], confidence: 0.88 },
    ];
    expect(resolveTapSelection(0.2, 0.5, boxes)).toEqual({ kind: "selected", trackId: "p1" });
    expect(resolveTapSelection(0.45, 0.5, boxes).kind).toBe("ambiguity");
    expect(resolveTapSelection(0.95, 0.95, boxes).kind).toBe("none");
  });

  it("builds smart Green/Fix-1-Item preflight cards & switches WebRTC to JPEG fallback", () => {
    expect(buildPreflightSummaryCard([]).armEnabled).toBe(true);
    expect(buildPreflightSummaryCard(["Waiver"]).status).toBe("FIX_1_ITEM");
    expect(buildPreflightSummaryCard(["Waiver", "Wind"]).status).toBe("NO_GO");
    expect(MID_FLIGHT_ACTIONS).toContain("abort_salvage");

    expect(computePreviewStreamState(0.5, 110).bitrateKbps).toBe(4000);
    expect(computePreviewStreamState(5, 150).bitrateKbps).toBe(1000);
    expect(computePreviewStreamState(18, 250).mode).toBe("jpeg_fallback");
  });

  it("routes iOS/offline STT to Whisper fallback & parses earbud wake word", () => {
    expect(chooseSttEngine({ wakeWord: "hey reel", webSpeechAvailable: true, isIosSafari: true, offlineMode: false })).toBe("whisper_server_fallback");
    expect(chooseSttEngine({ wakeWord: "hey reel", webSpeechAvailable: true, isIosSafari: false, offlineMode: false })).toBe("web_speech");
    expect(extractWakeWordCommand("Hey Reel, orbit right and climb", "hey reel")).toBe("orbit right and climb");
    expect(extractWakeWordCommand("random chatter", "hey reel")).toBeNull();

    const badges = formatHudBadges({
      batteryPct: 18,
      energyRemainingWh: 9.2,
      cellDeltaV: 0.19,
      aglM: 12.3,
      amslM: 172,
      vioConfidence: 0.88,
      windMps: 4.5,
      rcRssiPct: 90,
      beaconRssiDbm: -60,
      distanceHomeM: 25,
      remoteIdStatus: "OK",
      activeMode: "AUTO_FOLLOW",
      policyHash: "sha256:abcdef0123456789",
    });
    expect(badges[0]?.iconShape).toBe("stop_octagon");
  });
});

import { applyDraftEdit, publishReelDraft } from "./review_export/reviewExport";

describe("Post-flight review & explicit publish (S14-T1)", () => {
  it("blocks publish until both bystander blur AND explicit confirmation are approved", () => {
    const base = {
      reelId: "reel_1",
      presetId: "horizon_flip",
      lutName: "cinematic",
      hookTitle: "Wait for it",
      trimStartS: 0,
      trimEndS: 15,
      coverFrameIndex: 3,
      bystanderBlurApproved: false,
      explicitPublishConfirmed: false,
    };
    expect(publishReelDraft(base, "instagram_reels", "oauth_draft").reason).toBe("BLUR_APPROVAL_REQUIRED");
    const blurOk = applyDraftEdit(base, { bystanderBlurApproved: true, presetId: "beat_sync_cuts" });
    expect(publishReelDraft(blurOk, "youtube_shorts", "native_share_sheet").reason).toBe("EXPLICIT_CONFIRMATION_REQUIRED");
    const ready = applyDraftEdit(blurOk, { explicitPublishConfirmed: true });
    expect(publishReelDraft(ready, "tiktok", "oauth_draft").dispatched).toBe(true);
    expect(() => applyDraftEdit(ready, { trimStartS: 20, trimEndS: 10 })).toThrow();
  });
});
