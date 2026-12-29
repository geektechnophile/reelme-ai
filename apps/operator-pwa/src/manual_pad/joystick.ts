/**
 * Mode-2 dual virtual joystick, guarded 2-step MOTOR-CUT E-STOP, RF RC badge & Tap-to-Select (S8-T3).
 */

export interface StickAxes {
  throttle: number; // -1..1
  yaw: number; // -1..1
  pitch: number; // -1..1
  roll: number; // -1..1
}

export interface EmergencyControlState {
  recoveryAction: "HOLD_LAND_RTH";
  estopHoldStartedMs: number | null;
  estopHoldRequiredMs: number;
  estopSlideConfirmed: boolean;
}

export type InterruptionEvent =
  | "touchcancel"
  | "pointercancel"
  | "visibilitychange"
  | "blur"
  | "incoming_call";

export function applyDeadzone(value: number, deadzone: number): number {
  const clamped = Math.max(-1, Math.min(1, value));
  if (Math.abs(clamped) <= deadzone) return 0;
  const sign = clamped >= 0 ? 1 : -1;
  return sign * ((Math.abs(clamped) - deadzone) / (1 - deadzone));
}

export class Mode2JoystickController {
  private axes: StickAxes = { throttle: 0, yaw: 0, pitch: 0, roll: 0 };
  constructor(private readonly deadzone: number) {}

  setAxes(raw: StickAxes): StickAxes {
    this.axes = {
      throttle: applyDeadzone(raw.throttle, this.deadzone),
      yaw: applyDeadzone(raw.yaw, this.deadzone),
      pitch: applyDeadzone(raw.pitch, this.deadzone),
      roll: applyDeadzone(raw.roll, this.deadzone),
    };
    return this.getAxes();
  }

  handleInterruption(event: InterruptionEvent): StickAxes {
    void event;
    this.axes = { throttle: 0, yaw: 0, pitch: 0, roll: 0 };
    return this.getAxes();
  }

  getAxes(): StickAxes {
    return { ...this.axes };
  }
}

export class GuardedEstopController {
  private holdStartedMs: number | null = null;
  private confirmed = false;

  constructor(private readonly requiredHoldMs = 2000) {}

  beginHold(nowMs: number): void {
    this.holdStartedMs = nowMs;
    this.confirmed = false;
  }

  cancelHold(): void {
    this.holdStartedMs = null;
    this.confirmed = false;
  }

  evaluateReleaseOrTick(nowMs: number, slideCompleted: boolean): boolean {
    if (this.holdStartedMs === null) return false;
    const heldMs = nowMs - this.holdStartedMs;
    if (heldMs >= this.requiredHoldMs && slideCompleted) {
      this.confirmed = true;
      return true;
    }
    return false;
  }

  isMotorCutConfirmed(): boolean {
    return this.confirmed;
  }
}

export interface RfBadge {
  linked: boolean;
  label: string;
  shape: "circle" | "triangle_warning";
  flashingAlert: boolean;
}

export function buildRfOverrideBadge(rcLinked: boolean): RfBadge {
  if (rcLinked) {
    return {
      linked: true,
      label: "RF Kill-Switch Linked",
      shape: "circle",
      flashingAlert: false,
    };
  }
  return {
    linked: false,
    label: "NO INDEPENDENT RF KILL-SWITCH",
    shape: "triangle_warning",
    flashingAlert: true,
  };
}

export interface SubjectBox {
  trackId: string;
  bboxNorm: [number, number, number, number];
  confidence: number;
}

export function resolveTapSelection(
  tapX: number,
  tapY: number,
  candidates: SubjectBox[],
): { kind: "selected"; trackId: string } | { kind: "ambiguity"; matches: SubjectBox[] } | { kind: "none" } {
  const hits = candidates.filter(
    ({ bboxNorm: [x1, y1, x2, y2] }) => tapX >= x1 && tapX <= x2 && tapY >= y1 && tapY <= y2,
  );
  if (hits.length === 0) return { kind: "none" };
  if (hits.length === 1 && hits[0]) return { kind: "selected", trackId: hits[0].trackId };
  return { kind: "ambiguity", matches: hits };
}

export function supportsWakeLock(nav: { wakeLock?: unknown }): boolean {
  return typeof nav.wakeLock !== "undefined";
}
