/**
 * Interactive browser entrypoint wiring Policy Studio DOM buttons to evaluatePolicyDraft().
 */
import { evaluatePolicyDraft } from "./index.js";

const LAYER1_CEILINGS: Record<string, number> = {
  max_speed_mps: 15.0,
  max_alt_agl_m: 120.0,
  min_clearance_m: 2.0,
};

const draftEl = document.getElementById("policy-draft") as HTMLTextAreaElement | null;
const tbody = document.getElementById("diff-body");

document.getElementById("btn-diff")?.addEventListener("click", () => {
  if (!draftEl || !tbody) return;
  try {
    const parsed = JSON.parse(draftEl.value) as Record<string, number>;
    const summary = evaluatePolicyDraft(parsed, LAYER1_CEILINGS);
    tbody.innerHTML = "";
    for (const r of summary.results) {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td>${r.field}</td><td>${r.requested}</td><td>${r.layer1Ceiling}</td><td>${r.locked ? "LOCKED (Loosening Blocked)" : "OK (Tighter/Equal)"}</td>`;
      tbody.appendChild(tr);
    }
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="4">Invalid JSON draft: ${String(err)}</td></tr>`;
  }
});

document.getElementById("btn-sign")?.addEventListener("click", () => {
  if (!tbody) return;
  const tr = document.createElement("tr");
  tr.innerHTML = `<td colspan="4">Signing requires KMS Ed25519 backend (/v1/admin/policies/publish).</td>`;
  tbody.appendChild(tr);
});
