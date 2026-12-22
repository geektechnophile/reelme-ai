/**
 * Color-blind-safe compact telemetry HUD model (never color alone — S8-T3/S8-T5).
 */

export interface HudSnapshot {
  batteryPct: number;
  energyRemainingWh: number;
  cellDeltaV: number;
  aglM: number;
  amslM: number;
  vioConfidence: number | null;
  windMps: number;
  rcRssiPct: number | null;
  beaconRssiDbm: number | null;
  distanceHomeM: number;
  remoteIdStatus: string;
  activeMode: string;
  policyHash: string;
}

export interface HudBadge {
  label: string;
  value: string;
  iconShape: "check_circle" | "warn_triangle" | "stop_octagon";
}

export function formatHudBadges(s: HudSnapshot): HudBadge[] {
  const battShape = s.batteryPct <= 20 || s.cellDeltaV > 0.15 ? "stop_octagon" : s.batteryPct <= 35 ? "warn_triangle" : "check_circle";
  const vioShape = s.vioConfidence !== null && s.vioConfidence >= 0.5 ? "check_circle" : "warn_triangle";
  const rcShape = s.rcRssiPct !== null && s.rcRssiPct >= 30 ? "check_circle" : "stop_octagon";
  return [
    {
      label: "BAT",
      value: `${s.batteryPct.toFixed(0)}% · ${s.energyRemainingWh.toFixed(1)}Wh · Δ${s.cellDeltaV.toFixed(2)}V`,
      iconShape: battShape,
    },
    { label: "ALT", value: `AGL ${s.aglM.toFixed(1)}m / AMSL ${s.amslM.toFixed(0)}m`, iconShape: "check_circle" },
    { label: "VIO", value: s.vioConfidence === null ? "N/A" : `${(s.vioConfidence * 100).toFixed(0)}%`, iconShape: vioShape },
    { label: "WIND", value: `${s.windMps.toFixed(1)}m/s`, iconShape: s.windMps > 8 ? "warn_triangle" : "check_circle" },
    { label: "RC", value: s.rcRssiPct === null ? "NONE" : `${s.rcRssiPct.toFixed(0)}%`, iconShape: rcShape },
    { label: "MODE", value: `${s.activeMode} · ${s.policyHash.slice(0, 14)}`, iconShape: "check_circle" },
  ];
}
