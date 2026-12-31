import { useCallback, useEffect, useRef } from "react";
import type { Mark } from "../hooks/useCapture";
import { sourceToBox } from "../lib/geometry";

interface Props {
  marks: Mark[];
  videoRef: React.RefObject<HTMLVideoElement>;
}

/** Canvas overlay: numbered marks, a dashed trail, and a crosshair on the current target. */
export function MarkOverlay({ marks, videoRef }: Props) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    const video = videoRef.current;
    if (!canvas || !video) return;
    const box = canvas.getBoundingClientRect();
    const source = {
      width: video.videoWidth || box.width || 1,
      height: video.videoHeight || box.height || 1,
    };
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(box.width * dpr);
    canvas.height = Math.round(box.height * dpr);
    // jsdom (and any browser with canvas disabled) throws rather than returning null here.
    let ctx: CanvasRenderingContext2D | null = null;
    try {
      ctx = canvas.getContext("2d");
    } catch {
      return;
    }
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, box.width, box.height);
    if (marks.length === 0) return;

    const toBox = (mark: Mark) =>
      sourceToBox(mark, { width: box.width, height: box.height }, source);

    if (marks.length > 1) {
      ctx.strokeStyle = "rgba(56, 189, 248, 0.45)";
      ctx.lineWidth = 2;
      ctx.setLineDash([6, 6]);
      ctx.beginPath();
      marks.forEach((mark, index) => {
        const point = toBox(mark);
        if (index === 0) ctx.moveTo(point.x, point.y);
        else ctx.lineTo(point.x, point.y);
      });
      ctx.stroke();
      ctx.setLineDash([]);
    }

    marks.forEach((mark, index) => {
      const point = toBox(mark);
      const current = index === marks.length - 1;
      ctx.beginPath();
      ctx.arc(point.x, point.y, current ? 30 : 12, 0, Math.PI * 2);
      ctx.strokeStyle = current ? "#38bdf8" : "rgba(56, 189, 248, 0.35)";
      ctx.lineWidth = current ? 2.5 : 1.5;
      ctx.stroke();
      if (!current) return;
      ctx.beginPath();
      ctx.moveTo(point.x - 42, point.y);
      ctx.lineTo(point.x - 12, point.y);
      ctx.moveTo(point.x + 12, point.y);
      ctx.lineTo(point.x + 42, point.y);
      ctx.moveTo(point.x, point.y - 42);
      ctx.lineTo(point.x, point.y - 12);
      ctx.moveTo(point.x, point.y + 12);
      ctx.lineTo(point.x, point.y + 42);
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.fillStyle = "#38bdf8";
      ctx.font = "600 12px ui-monospace, monospace";
      ctx.fillText(`P1 #${mark.n}`, point.x + 36, point.y - 10);
    });
  }, [marks, videoRef]);

  useEffect(() => {
    draw();
  }, [draw]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const parent = canvas?.parentElement;
    if (!parent || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => draw());
    observer.observe(parent);
    return () => observer.disconnect();
  }, [draw]);

  return <canvas ref={canvasRef} className="marks-canvas" aria-label="subject marks" />;
}
