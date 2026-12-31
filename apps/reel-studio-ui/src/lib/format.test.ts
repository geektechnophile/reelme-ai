import { describe, expect, it } from "vitest";
import { clamp01, fmtBytes, fmtPercent, fmtSeconds } from "./format";

describe("format helpers", () => {
  it("formats bytes below and above a megabyte", () => {
    expect(fmtBytes(0)).toBe("0 MB");
    expect(fmtBytes(2048)).toBe("2 KB");
    expect(fmtBytes(2_621_440)).toBe("2.5 MB");
  });

  it("formats seconds and percentages, with an em dash for unknowns", () => {
    expect(fmtSeconds(null)).toBe("—");
    expect(fmtSeconds(8)).toBe("8.0s");
    expect(fmtPercent(0.4213)).toBe("42.1%");
    expect(clamp01(-1)).toBe(0);
    expect(clamp01(2)).toBe(1);
  });
});
