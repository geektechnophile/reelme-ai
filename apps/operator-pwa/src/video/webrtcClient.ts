/**
 * WebRTC preview adaptive bitrate ladder & automatic JPEG snapshot fallback (S8-T2).
 */

export const BITRATE_LADDER_KBPS = [500, 1000, 2000, 4000] as const;

export interface PreviewStreamState {
  mode: "webrtc" | "jpeg_fallback";
  bitrateKbps: number;
  glassToGlassMs: number;
  latencyWarning: boolean;
}

export function computePreviewStreamState(
  packetLossPct: number,
  glassToGlassMs: number,
): PreviewStreamState {
  if (packetLossPct >= 15) {
    return {
      mode: "jpeg_fallback",
      bitrateKbps: 500,
      glassToGlassMs,
      latencyWarning: glassToGlassMs > 200,
    };
  }
  const bitrateKbps =
    packetLossPct >= 8 ? 500 : packetLossPct >= 4 ? 1000 : packetLossPct >= 1.5 ? 2000 : 4000;
  return {
    mode: "webrtc",
    bitrateKbps,
    glassToGlassMs,
    latencyWarning: glassToGlassMs > 200,
  };
}
