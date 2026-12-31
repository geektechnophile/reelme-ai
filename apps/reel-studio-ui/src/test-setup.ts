import { webcrypto } from "node:crypto";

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

/* jsdom ships no WebCrypto subtle API; the app hashes every chunk with it. */
if (!globalThis.crypto?.subtle) {
  Object.defineProperty(globalThis, "crypto", { value: webcrypto, configurable: true });
}

/* jsdom's Blob has no arrayBuffer(); read it through FileReader for the hashing tests. */
if (typeof Blob !== "undefined" && typeof Blob.prototype.arrayBuffer !== "function") {
  Blob.prototype.arrayBuffer = function arrayBuffer(): Promise<ArrayBuffer> {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as ArrayBuffer);
      reader.onerror = () => reject(reader.error);
      reader.readAsArrayBuffer(this);
    });
  };
}
