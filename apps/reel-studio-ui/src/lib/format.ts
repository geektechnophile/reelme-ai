export function fmtBytes(bytes: number | null | undefined): string {
  if (!bytes) return "0 MB";
  if (bytes < 1048576) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1048576).toFixed(1)} MB`;
}

export function fmtSeconds(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${value.toFixed(1)}s`;
}

export function fmtPercent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

export function clamp01(value: number): number {
  return Math.min(1, Math.max(0, value));
}
