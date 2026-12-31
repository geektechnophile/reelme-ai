import { describe, expect, it } from "vitest";
import {
  DEFAULT_SEQUENCE,
  MAX_CUTS,
  MIN_CUT_S,
  appendCut,
  buildSegments,
  fitsSource,
  removeCut,
  setCutDuration,
  totalDuration,
} from "./cutter";

describe("cutter timeline", () => {
  it("lays cuts end to end from the trim start", () => {
    const segments = buildSegments(DEFAULT_SEQUENCE, 1.5);
    expect(segments).toEqual([
      { angle: "wide_establish", start_s: 1.5, duration_s: 2.0 },
      { angle: "hero_tight", start_s: 3.5, duration_s: 3.0 },
      { angle: "lead_room", start_s: 6.5, duration_s: 2.0 },
    ]);
    expect(totalDuration(DEFAULT_SEQUENCE)).toBe(7);
  });

  it("appends, clamps to the minimum and refuses more than eight cuts", () => {
    const one = appendCut([], "hero_tight", 0.1);
    expect(one).toEqual([{ angle: "hero_tight", duration_s: MIN_CUT_S }]);
    let many = one;
    for (let index = 0; index < 20; index += 1) many = appendCut(many, "wide_establish");
    expect(many).toHaveLength(MAX_CUTS);
  });

  it("removes by index and ignores an out-of-range duration", () => {
    expect(removeCut(DEFAULT_SEQUENCE, 1).map((cut) => cut.angle)).toEqual([
      "wide_establish",
      "lead_room",
    ]);
    expect(setCutDuration(DEFAULT_SEQUENCE, 0, Number.NaN)[0]?.duration_s).toBe(MIN_CUT_S);
    expect(setCutDuration(DEFAULT_SEQUENCE, 0, 4.25)[0]?.duration_s).toBe(4.25);
  });

  it("flags a plan that runs past the end of the take", () => {
    expect(fitsSource(DEFAULT_SEQUENCE, 0, 8)).toBe(true);
    expect(fitsSource(DEFAULT_SEQUENCE, 4, 8)).toBe(false);
    expect(fitsSource(DEFAULT_SEQUENCE, 4, null)).toBe(true);
  });
});
