/* jsdom has no 2D canvas. The overlay only paints; give it a stub so painting is exercised
 * without pulling a native canvas build into CI. */
const stubContext = {
  setTransform: () => undefined,
  clearRect: () => undefined,
  beginPath: () => undefined,
  arc: () => undefined,
  moveTo: () => undefined,
  lineTo: () => undefined,
  stroke: () => undefined,
  fillText: () => undefined,
  setLineDash: () => undefined,
  fillStyle: "",
  strokeStyle: "",
  lineWidth: 0,
  font: "",
};

if (typeof HTMLCanvasElement !== "undefined") {
  HTMLCanvasElement.prototype.getContext = (() => stubContext) as unknown as
    typeof HTMLCanvasElement.prototype.getContext;
}
