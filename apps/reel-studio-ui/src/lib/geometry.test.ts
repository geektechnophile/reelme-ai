import { describe, expect, it } from "vitest";
import { clientToSource, coverGeometry, sourceToBox } from "./geometry";

describe("coverGeometry", () => {
  it("fills a 9:16 box from a landscape source by cropping the sides", () => {
    const geo = coverGeometry({ width: 360, height: 640 }, { width: 1920, height: 1080 });
    expect(geo.scale).toBeCloseTo(640 / 1080, 5);
    expect(geo.renderHeight).toBeCloseTo(640, 5);
    expect(geo.renderWidth).toBeCloseTo(1920 * (640 / 1080), 5);
    expect(geo.offsetX).toBeLessThan(0); // image overflows horizontally
    expect(geo.offsetY).toBeCloseTo(0, 5);
  });

  it("fills a landscape box from a portrait source by cropping top and bottom", () => {
    const geo = coverGeometry({ width: 1000, height: 500 }, { width: 1080, height: 1920 });
    expect(geo.renderWidth).toBeCloseTo(1000, 5);
    expect(geo.offsetY).toBeLessThan(0);
    expect(geo.offsetX).toBeCloseTo(0, 5);
  });

  it("survives a video element that has not reported dimensions yet", () => {
    const geo = coverGeometry({ width: 0, height: 0 }, { width: 0, height: 0 });
    expect(Number.isFinite(geo.scale)).toBe(true);
    expect(geo.renderWidth).toBeGreaterThan(0);
  });
});

describe("clientToSource", () => {
  const box = { width: 360, height: 640 };
  const source = { width: 1920, height: 1080 };
  const origin = { x: 100, y: 50 };

  it("maps the centre of the preview to the centre of the source", () => {
    const point = clientToSource(
      { x: origin.x + box.width / 2, y: origin.y + box.height / 2 },
      origin,
      box,
      source
    );
    expect(point.x).toBeCloseTo(0.5, 5);
    expect(point.y).toBeCloseTo(0.5, 5);
  });

  it("clamps taps outside the framed area instead of returning negative points", () => {
    const point = clientToSource({ x: origin.x - 500, y: origin.y - 500 }, origin, box, source);
    expect(point.x).toBe(0);
    expect(point.y).toBe(0);
    const far = clientToSource({ x: origin.x + 5000, y: origin.y + 5000 }, origin, box, source);
    expect(far.x).toBe(1);
    expect(far.y).toBe(1);
  });
});

describe("sourceToBox", () => {
  it("inverts clientToSource", () => {
    const box = { width: 400, height: 400 };
    const source = { width: 1920, height: 1080 };
    const geo = coverGeometry(box, source);
    const inside = sourceToBox({ x: 0.5, y: 0.5 }, box, source);
    expect(inside.x).toBeCloseTo(geo.offsetX + geo.renderWidth / 2, 5);
    expect(inside.y).toBeCloseTo(geo.offsetY + geo.renderHeight / 2, 5);
    const point = clientToSource(
      { x: inside.x, y: inside.y },
      { x: 0, y: 0 },
      box,
      source
    );
    expect(point.x).toBeCloseTo(0.5, 5);
    expect(point.y).toBeCloseTo(0.5, 5);
  });
});
