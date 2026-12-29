"""Request/response models for the /v1/ gateway surface.

Field names and defaults are unchanged (the PWA and generated contracts depend on them);
only upper bounds were added so a hostile payload cannot force unbounded parsing work.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

MAX_PROMPT_CHARS = 4_000
MAX_LANGUAGE_CHARS = 16


class PromptRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT_CHARS)


class SttRequest(BaseModel):
    audio_b64: str = Field(min_length=1)
    language: str = Field(default="en-IN", max_length=MAX_LANGUAGE_CHARS)


class LeaseRequest(BaseModel):
    force_takeover: bool = False


class PlanControlRequest(BaseModel):
    # "pause" | "resume" | "skip_step" | "retry_shot" | "stop_recording" | "abort_salvage"
    # Kept as a free-form string so an unsupported action returns the historical 400 (a
    # Literal type would change the status code to 422).
    action: str = Field(min_length=1, max_length=64)
