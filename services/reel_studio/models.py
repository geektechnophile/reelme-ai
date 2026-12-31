"""Request/response models for the reel studio HTTP API."""

from __future__ import annotations

from pydantic import BaseModel, Field
from services.reel_studio.angles import TrackPoint


class TrackPointModel(BaseModel):
    t: float = Field(ge=0.0)
    x: float = Field(default=0.5, ge=0.0, le=1.0)
    y: float = Field(default=0.5, ge=0.0, le=1.0)

    def to_domain(self) -> TrackPoint:
        return TrackPoint(t=self.t, x=self.x, y=self.y)


class CreateSessionRequest(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    track: list[TrackPointModel] = Field(default_factory=list, max_length=400)


class FinalizeRequest(BaseModel):
    track: list[TrackPointModel] = Field(default_factory=list, max_length=400)


class ChunkAck(BaseModel):
    session_id: str
    seq: int
    received_seqs: list[int]
    next_expected_seq: int
    bytes_received: int


class SessionResponse(BaseModel):
    id: str
    created_at: str
    label: str | None
    finalized: bool
    received_seqs: list[int]
    next_expected_seq: int
    bytes_received: int
    duration_s: float | None
    width: int | None
    height: int | None
    has_audio: bool | None
    track: list[TrackPointModel]


class AngleResponse(BaseModel):
    id: str
    label: str
    description: str


class SegmentSpec(BaseModel):
    angle: str
    start_s: float = Field(default=0.0, ge=0.0)
    duration_s: float = Field(default=2.5, ge=0.4, le=30.0)


class ReelRequest(BaseModel):
    session_id: str
    segments: list[SegmentSpec] = Field(min_length=1, max_length=8)
    caption: str | None = Field(default=None, max_length=180)


class ReelResponse(BaseModel):
    id: str
    session_id: str
    status: str
    progress: float
    error: str | None
    caption: str | None
    segment_count: int
    created_at: str
    duration_s: float | None
    video_url: str | None
    poster_url: str | None


class HealthResponse(BaseModel):
    status: str
    ffmpeg: bool
    ffmpeg_source: str | None
    data_dir: str
    sessions: int
    reels: int
