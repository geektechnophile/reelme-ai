/** Pure timelines for the cutter: a reel is an ordered list of (angle, seconds) cuts. */

export interface Angle {
  id: string;
  label: string;
  description: string;
}

export interface Cut {
  angle: string;
  duration_s: number;
}

export interface SegmentRequest {
  angle: string;
  start_s: number;
  duration_s: number;
}

export const MIN_CUT_S = 0.4;
export const MAX_CUTS = 8;

export const DEFAULT_SEQUENCE: Cut[] = [
  { angle: "wide_establish", duration_s: 2.0 },
  { angle: "hero_tight", duration_s: 3.0 },
  { angle: "lead_room", duration_s: 2.0 },
];

export function appendCut(sequence: Cut[], angle: string, seconds = 2.5): Cut[] {
  if (sequence.length >= MAX_CUTS) return sequence;
  return [...sequence, { angle, duration_s: Math.max(MIN_CUT_S, seconds) }];
}

export function removeCut(sequence: Cut[], index: number): Cut[] {
  return sequence.filter((_, position) => position !== index);
}

export function setCutDuration(sequence: Cut[], index: number, seconds: number): Cut[] {
  const safe = Number.isFinite(seconds) ? Math.max(MIN_CUT_S, seconds) : MIN_CUT_S;
  return sequence.map((cut, position) =>
    position === index ? { ...cut, duration_s: safe } : cut
  );
}

export function totalDuration(sequence: Cut[]): number {
  return sequence.reduce((sum, cut) => sum + cut.duration_s, 0);
}

/** Lay the cuts end to end from `startS`, which is what the render endpoint expects. */
export function buildSegments(sequence: Cut[], startS: number): SegmentRequest[] {
  let cursor = Math.max(0, startS);
  return sequence.map((cut) => {
    const segment: SegmentRequest = {
      angle: cut.angle,
      start_s: Number(cursor.toFixed(3)),
      duration_s: Number(cut.duration_s.toFixed(3)),
    };
    cursor += cut.duration_s;
    return segment;
  });
}

/** True when every cut fits inside a source of this length. */
export function fitsSource(sequence: Cut[], startS: number, sourceSeconds: number | null): boolean {
  if (sourceSeconds === null) return true;
  return startS + totalDuration(sequence) <= sourceSeconds + 1e-6;
}
