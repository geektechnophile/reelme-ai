/** Geometry for `object-fit: cover`: maps between the CSS box and the source frame. */

export interface CoverGeometry {
  /** css px per source px */
  scale: number;
  /** rendered source size in css px (may overflow the box) */
  renderWidth: number;
  renderHeight: number;
  /** offsets of the rendered image inside the box (negative when it overflows) */
  offsetX: number;
  offsetY: number;
}

export interface BoxSize {
  width: number;
  height: number;
}

export interface Point {
  x: number;
  y: number;
}

export function coverGeometry(box: BoxSize, source: BoxSize): CoverGeometry {
  const sourceWidth = source.width > 0 ? source.width : 1;
  const sourceHeight = source.height > 0 ? source.height : 1;
  const width = box.width > 0 ? box.width : 1;
  const height = box.height > 0 ? box.height : 1;
  const scale = Math.max(width / sourceWidth, height / sourceHeight);
  const renderWidth = sourceWidth * scale;
  const renderHeight = sourceHeight * scale;
  return {
    scale,
    renderWidth,
    renderHeight,
    offsetX: (width - renderWidth) / 2,
    offsetY: (height - renderHeight) / 2,
  };
}

/** Client coordinates → normalised source point, clamped to the frame. */
export function clientToSource(
  client: Point,
  boxOrigin: Point,
  box: BoxSize,
  source: BoxSize
): Point {
  const geo = coverGeometry(box, source);
  const x = (client.x - boxOrigin.x - geo.offsetX) / geo.renderWidth;
  const y = (client.y - boxOrigin.y - geo.offsetY) / geo.renderHeight;
  return { x: clamp(x), y: clamp(y) };
}

/** Normalised source point → position inside the box, in css px. */
export function sourceToBox(point: Point, box: BoxSize, source: BoxSize): Point {
  const geo = coverGeometry(box, source);
  return {
    x: geo.offsetX + point.x * geo.renderWidth,
    y: geo.offsetY + point.y * geo.renderHeight,
  };
}

function clamp(value: number): number {
  return Math.min(1, Math.max(0, value));
}
