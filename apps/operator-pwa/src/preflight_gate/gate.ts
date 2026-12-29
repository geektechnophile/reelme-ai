/**
 * Smart 10-second Pre-Flight summary card & mid-flight plan controls (S8-T4).
 */

export type PlanControlAction =
  | "pause"
  | "resume"
  | "skip_step"
  | "retry_shot"
  | "stop_recording"
  | "abort_salvage";

export interface PreflightSummaryCard {
  status: "GREEN" | "FIX_1_ITEM" | "NO_GO";
  headline: string;
  blockingItems: string[];
  armEnabled: boolean;
}

export function buildPreflightSummaryCard(blockingItems: string[]): PreflightSummaryCard {
  if (blockingItems.length === 0) {
    return {
      status: "GREEN",
      headline: "Ready to Launch",
      blockingItems: [],
      armEnabled: true,
    };
  }
  if (blockingItems.length === 1) {
    return {
      status: "FIX_1_ITEM",
      headline: `Fix 1 Item: ${blockingItems[0]}`,
      blockingItems,
      armEnabled: false,
    };
  }
  return {
    status: "NO_GO",
    headline: `${blockingItems.length} Safety Checks Pending`,
    blockingItems,
    armEnabled: false,
  };
}

export const MID_FLIGHT_ACTIONS: readonly PlanControlAction[] = [
  "pause",
  "resume",
  "skip_step",
  "retry_shot",
  "stop_recording",
  "abort_salvage",
];
