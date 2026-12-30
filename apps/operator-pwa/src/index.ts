/**
 * Headless Operator Cockpit PWA controller unifying joystick, E-STOP, pre-flight gate,
 * WebRTC adaptive preview, BT earbud voice, color-blind HUD & post-flight publish (S8, S14).
 */

import {
  type AgentChatMessage,
  chooseSttEngine,
  extractWakeWordCommand,
  type VoicePipelineConfig,
} from "./agent_chat/voice.js";
import {
  GuardedEstopController,
  type InterruptionEvent,
  Mode2JoystickController,
  type StickAxes,
} from "./manual_pad/joystick.js";
import {
  buildPreflightSummaryCard,
  MID_FLIGHT_ACTIONS,
  type PlanControlAction,
  type PreflightSummaryCard,
} from "./preflight_gate/gate.js";
import {
  applyDraftEdit,
  publishReelDraft,
  type PublishResult,
  type ReelDraftState,
  type SocialPlatform,
} from "./review_export/reviewExport.js";
import { formatHudBadges, type HudBadge, type HudSnapshot } from "./telemetry_hud/hudModel.js";
import { computePreviewStreamState, type PreviewStreamState } from "./video/webrtcClient.js";

export interface CockpitSnapshot {
  axes: StickAxes;
  estopConfirmed: boolean;
  preflight: PreflightSummaryCard;
  stream: PreviewStreamState;
  badges: HudBadge[];
  sttEngine: ReturnType<typeof chooseSttEngine>;
  chat: AgentChatMessage[];
  availableMidFlightActions: readonly PlanControlAction[];
}

export class CockpitController {
  private readonly joystick: Mode2JoystickController;
  private readonly estop: GuardedEstopController;
  private readonly chat: AgentChatMessage[] = [];
  private blockingItems: string[] = [];
  private stream: PreviewStreamState = computePreviewStreamState(0, 80);
  private hud: HudSnapshot;
  private readonly voiceCfg: VoicePipelineConfig;

  constructor(options: {
    deadzone?: number;
    estopHoldMs?: number;
    initialHud: HudSnapshot;
    voiceCfg: VoicePipelineConfig;
  }) {
    this.joystick = new Mode2JoystickController(options.deadzone ?? 0.08);
    this.estop = new GuardedEstopController(options.estopHoldMs ?? 2000);
    this.hud = options.initialHud;
    this.voiceCfg = options.voiceCfg;
  }

  setStickInput(raw: StickAxes): StickAxes {
    return this.joystick.setAxes(raw);
  }

  onOsInterruption(event: InterruptionEvent): StickAxes {
    this.estop.cancelHold();
    return this.joystick.handleInterruption(event);
  }

  beginEstop(nowMs: number): void {
    this.estop.beginHold(nowMs);
  }

  confirmEstop(nowMs: number, slideCompleted: boolean): boolean {
    return this.estop.evaluateReleaseOrTick(nowMs, slideCompleted);
  }

  updatePreflightBlockers(items: string[]): PreflightSummaryCard {
    this.blockingItems = [...items];
    return buildPreflightSummaryCard(this.blockingItems);
  }

  updateStreamHealth(packetLossPct: number, glassToGlassMs: number): PreviewStreamState {
    this.stream = computePreviewStreamState(packetLossPct, glassToGlassMs);
    return this.stream;
  }

  updateHud(snapshot: HudSnapshot): HudBadge[] {
    this.hud = snapshot;
    return formatHudBadges(this.hud);
  }

  handleVoiceTranscript(transcript: string): string | null {
    const cmd = extractWakeWordCommand(transcript, this.voiceCfg.wakeWord);
    if (cmd) {
      this.chat.push({ role: "operator", text: cmd, severity: "info" });
    }
    return cmd;
  }

  editAndPublishDraft(
    draft: ReelDraftState,
    patch: Partial<Omit<ReelDraftState, "reelId">>,
    platform: SocialPlatform,
    channel: "native_share_sheet" | "oauth_draft",
  ): PublishResult {
    const next = applyDraftEdit(draft, patch);
    return publishReelDraft(next, platform, channel);
  }

  getSnapshot(): CockpitSnapshot {
    return {
      axes: this.joystick.getAxes(),
      estopConfirmed: this.estop.isMotorCutConfirmed(),
      preflight: buildPreflightSummaryCard(this.blockingItems),
      stream: this.stream,
      badges: formatHudBadges(this.hud),
      sttEngine: chooseSttEngine(this.voiceCfg),
      chat: [...this.chat],
      availableMidFlightActions: MID_FLIGHT_ACTIONS,
    };
  }
}

export function createApiEndpointMap(): Readonly<Record<string, string>> {
  // Always use relative URLs so reverse-proxy / preview hosts never call localhost
  return {
    controlWs: "/v1/ws/control",
    telemetryWs: "/v1/ws/telemetry",
    signalingWs: "/v1/ws/signaling",
    preflightSubmit: "/v1/preflight/submit",
    arm: "/v1/arm",
    agentPrompt: "/v1/agent/prompt",
    sttTranscribe: "/v1/stt/transcribe",
    planControl: "/v1/plan/control",
    subjectSelect: "/v1/subject/select",
    // Built from the page origin so a reverse proxy/preview host works unchanged; the
    // legacy `/v1/ws/signaling` form remains the default path.
    signalingUrl: `${typeof window === "undefined" ? "" : window.location.origin.replace(/^http/, "ws")}/v1/ws/signaling`,
    stunUrl: "stun:stun.l.google.com:19302",
    turnUrl: "",
    turnUser: "",
    turnCredential: "",
  };
}
