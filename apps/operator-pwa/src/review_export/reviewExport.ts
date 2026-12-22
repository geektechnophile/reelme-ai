/** Post-flight review, blur approval & explicit user-confirmed publish UX (S14-T1-ST4/ST5). */

export type SocialPlatform = "instagram_reels" | "youtube_shorts" | "tiktok";

export interface ReelDraftState {
  reelId: string;
  presetId: string;
  lutName: string;
  hookTitle: string;
  trimStartS: number;
  trimEndS: number;
  coverFrameIndex: number;
  bystanderBlurApproved: boolean;
  explicitPublishConfirmed: boolean;
}

export interface PublishResult {
  dispatched: boolean;
  channel: "native_share_sheet" | "oauth_draft";
  platform: SocialPlatform;
  reason: string;
}

export function applyDraftEdit(
  draft: ReelDraftState,
  patch: Partial<Omit<ReelDraftState, "reelId">>,
): ReelDraftState {
  const next = { ...draft, ...patch };
  if (next.trimEndS <= next.trimStartS) {
    throw new Error("trimEndS must exceed trimStartS");
  }
  return next;
}

/** Never silent auto-post: requires BOTH bystander blur approval AND explicit user confirmation. */
export function publishReelDraft(
  draft: ReelDraftState,
  platform: SocialPlatform,
  channel: "native_share_sheet" | "oauth_draft",
): PublishResult {
  if (!draft.bystanderBlurApproved) {
    return { dispatched: false, channel, platform, reason: "BLUR_APPROVAL_REQUIRED" };
  }
  if (!draft.explicitPublishConfirmed) {
    return { dispatched: false, channel, platform, reason: "EXPLICIT_CONFIRMATION_REQUIRED" };
  }
  return { dispatched: true, channel, platform, reason: "DRAFT_READY_FOR_PUBLISH" };
}
