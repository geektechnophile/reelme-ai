"""Pluggable real HTTP LLM & Whisper STT clients loaded strictly from validated settings.

Both clients now share one pooled :class:`~services.platform.http.UpstreamClient`, which
adds connection reuse, split connect/read timeouts, bounded retries with jitter and a
circuit breaker. Failures surface as RFC 9457 problems (502/504) instead of leaking
``httpx`` exceptions — and neither client logs or returns the API key.
"""

from __future__ import annotations

import base64
import binascii
import time
from dataclasses import dataclass
from typing import Any, Protocol

from agentic_flight_director.planner import (
    DeterministicTemplateProvider,
    LLMProvider,
    LLMResponse,
)
from services.platform.errors import PayloadTooLargeError, ValidationFailedError
from services.platform.http import UpstreamClient
from services.platform.settings import Settings, get_settings


class HttpOpenAiCompatibleProvider(LLMProvider):
    """Async HTTP client targeting any OpenAI-compatible ``/chat/completions`` endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model_name: str,
        timeout_s: float = 10.0,
        http: UpstreamClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model_name
        self._timeout_s = timeout_s
        self._settings = settings or get_settings()
        self._http = http or UpstreamClient(self._settings)

    def __repr__(self) -> str:  # never expose the API key through repr/logging
        return f"HttpOpenAiCompatibleProvider(base_url={self._base_url!r}, model={self._model!r})"

    @property
    def provider_name(self) -> str:
        return "openai_compatible_http"

    @property
    def model_version(self) -> str:
        return self._model

    async def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        context_payload: dict[str, Any],
    ) -> LLMResponse:
        t0 = time.perf_counter()
        payload = {
            "model": self._model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"{user_prompt}\n{context_payload}"},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        data = await self._http.post_json(
            f"{self._base_url}/chat/completions",
            upstream="llm",
            payload=payload,
            headers=headers,
            timeout_s=self._timeout_s,
        )
        try:
            raw_text = str(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise ValidationFailedError(
                "LLM upstream returned a response without choices[0].message.content"
            ) from exc
        usage = data.get("usage") or {}
        tokens = int(usage.get("total_tokens", max(1, len(raw_text) // 4)))
        return LLMResponse(
            raw_text=raw_text,
            provider=self.provider_name,
            model_version=self._model,
            tokens_used=tokens,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
        )


@dataclass(frozen=True, slots=True)
class SttResult:
    engine: str
    language: str
    transcript: str
    available: bool
    bytes_received: int


class SttClient(Protocol):
    async def transcribe(self, *, audio_b64: str, language: str) -> SttResult: ...


class UnconfiguredSttClient:
    """Honest fallback when no Whisper STT server URL is configured."""

    async def transcribe(self, *, audio_b64: str, language: str) -> SttResult:
        return SttResult(
            engine="unconfigured_no_stt_backend",
            language=language,
            transcript="",
            available=False,
            bytes_received=len(audio_b64),
        )


class WhisperHttpSttClient:
    """Async HTTP Whisper transcription client targeting ``${REELME_STT_URL}/transcribe``."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str = "",
        timeout_s: float = 15.0,
        http: UpstreamClient | None = None,
        settings: Settings | None = None,
        max_audio_b64_chars: int | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout_s = timeout_s
        self._settings = settings or get_settings()
        self._http = http or UpstreamClient(self._settings)
        self._max_audio_chars = max_audio_b64_chars or self._settings.stt_max_audio_b64_chars

    def __repr__(self) -> str:
        return f"WhisperHttpSttClient(base_url={self._base_url!r})"

    def _validate_audio(self, audio_b64: str) -> int:
        if len(audio_b64) > self._max_audio_chars:
            raise PayloadTooLargeError(
                f"STT payload exceeds the {self._max_audio_chars}-character limit"
            )
        try:
            decoded = base64.b64decode(audio_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValidationFailedError("audio_b64 is not valid base64") from exc
        return len(decoded)

    async def transcribe(self, *, audio_b64: str, language: str) -> SttResult:
        decoded_bytes = self._validate_audio(audio_b64)
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        data = await self._http.post_json(
            f"{self._base_url}/transcribe",
            upstream="stt",
            payload={"audio_b64": audio_b64, "language": language},
            headers=headers,
            timeout_s=self._timeout_s,
        )
        return SttResult(
            engine=str(data.get("engine", "whisper_http")),
            language=language,
            transcript=str(data.get("transcript", "")),
            available=True,
            bytes_received=decoded_bytes,
        )


def create_llm_provider_from_env(
    settings: Settings | None = None, *, http: UpstreamClient | None = None
) -> LLMProvider:
    """Build the LLM provider from validated settings (template fallback when unset)."""
    resolved = settings or get_settings()
    if resolved.llm_base_url and resolved.llm_model:
        return HttpOpenAiCompatibleProvider(
            base_url=resolved.llm_base_url,
            api_key=resolved.llm_api_key,
            model_name=resolved.llm_model,
            timeout_s=resolved.llm_timeout_s,
            http=http or UpstreamClient(resolved),
            settings=resolved,
        )
    return DeterministicTemplateProvider(
        provider_name="local_template_fallback", model_version="template-v1"
    )


def create_stt_client_from_env(
    settings: Settings | None = None, *, http: UpstreamClient | None = None
) -> SttClient:
    """Build the STT client from validated settings (honest fallback when unset)."""
    resolved = settings or get_settings()
    if resolved.stt_url:
        return WhisperHttpSttClient(
            base_url=resolved.stt_url,
            api_key=resolved.stt_api_key,
            timeout_s=resolved.stt_timeout_s,
            http=http or UpstreamClient(resolved),
            settings=resolved,
        )
    return UnconfiguredSttClient()
