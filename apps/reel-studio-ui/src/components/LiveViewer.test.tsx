import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LiveViewer } from "./LiveViewer";

afterEach(() => {
  vi.useRealTimers();
});

describe("LiveViewer", () => {
  it("starts in a waiting state before any frame arrives", () => {
    render(<LiveViewer sessionId="cap_live" intervalMs={1000} />);
    expect(screen.getByText(/waiting for the first frame/)).toBeTruthy();
    expect(screen.getByText(/waiting for frames/)).toBeTruthy();
    expect(screen.getByText(/cap_live/)).toBeTruthy();
  });

  it("polls the frame endpoint with cache-busting URLs", async () => {
    vi.useFakeTimers();
    render(<LiveViewer sessionId="cap_live" intervalMs={1000} />);
    await vi.advanceTimersByTimeAsync(1100);
    const image = screen.getByTestId("live-frame") as HTMLImageElement;
    expect(image.getAttribute("src")).toContain("/v1/sessions/cap_live/frame?t=");
    await vi.advanceTimersByTimeAsync(1000);
    expect(image.getAttribute("src")).toContain("/v1/sessions/cap_live/frame?t=");
  });
});
