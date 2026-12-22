/**
 * Non-Developer Policy Studio client helpers (Layer 1-4 lock diff & rollback — S8-T6, BR-31).
 */

export interface PolicyLockResult {
  field: string;
  requested: number;
  layer1Ceiling: number;
  locked: boolean;
}

export function computeTightestWinsDiff(
  draft: Record<string, number>,
  layer1Ceilings: Record<string, number>,
): PolicyLockResult[] {
  return Object.entries(layer1Ceilings).map(([field, ceiling]) => {
    const requested = draft[field] ?? ceiling;
    return {
      field,
      requested,
      layer1Ceiling: ceiling,
      locked: requested > ceiling,
    };
  });
}
