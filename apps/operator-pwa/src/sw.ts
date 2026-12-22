/**
 * Offline-first Service Worker cache policy (S8-T3).
 * Caches static app shell & manifest; NEVER caches live control, telemetry, arming, or WS routes.
 */

export const SHELL_CACHE_NAME = "reelme-cockpit-shell-v1";

export const APP_SHELL_ASSETS: readonly string[] = [
  "/",
  "/index.html",
  "/manifest.webmanifest",
];

const NEVER_CACHE_PREFIXES: readonly string[] = [
  "/v1/ws/",
  "/v1/arm",
  "/v1/telemetry",
  "/v1/plan/",
  "/v1/preflight/",
  "/v1/agent/",
  "/v1/stt/",
];

export function shouldCacheRequest(method: string, pathname: string): boolean {
  if (method.toUpperCase() !== "GET") return false;
  if (NEVER_CACHE_PREFIXES.some((prefix) => pathname.startsWith(prefix))) {
    return false;
  }
  return APP_SHELL_ASSETS.includes(pathname) || pathname.endsWith(".js") || pathname.endsWith(".css");
}
