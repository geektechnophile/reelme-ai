/**
 * Policy Studio UI client module connecting YAML/JSON draft diff preview to /v1/admin/policies.
 */
import { computeTightestWinsDiff, type PolicyLockResult } from "./policyStudio.js";

export interface PolicyPreviewSummary {
  hasBlockedLoosening: boolean;
  results: PolicyLockResult[];
  canSignAndPublish: boolean;
}

export function evaluatePolicyDraft(
  draft: Record<string, number>,
  layer1Ceilings: Record<string, number>,
): PolicyPreviewSummary {
  const results = computeTightestWinsDiff(draft, layer1Ceilings);
  const hasBlockedLoosening = results.some((r) => r.locked);
  return {
    hasBlockedLoosening,
    results,
    canSignAndPublish: !hasBlockedLoosening,
  };
}
