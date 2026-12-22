"""Pluggable real HTTP LLM & Whisper STT clients loaded strictly from environment (P2)."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from agentic_flight_director.planner import (
    DeterministicTemplateProvider,
    LLMProvider,
    LLMResponse,
)


class HttpOpenAiCompatibleProvider(LLMProvider):
    """Real async HTTP client targeting any OpenAI-compatible ``/chat/completions`` endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model_name: str,
        timeout_s: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model_name
        self._timeout_s = timeout_s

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
        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            resp = await client.post(
                f"{self._base_url}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
        raw_text = str(data["choices"][0]["message"]["content"])
        usage = data.get("usage", {})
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
    """Real HTTP Whisper transcription client targeting ``${REELME_STT_URL}/transcribe``."""

    def __init__(self, *, base_url: str, api_key: str = "", timeout_s: float = 15.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout_s = timeout_s

    async def transcribe(self, *, audio_b64: str, language: str) -> SttResult:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            resp = await client.post(
                f"{self._base_url}/transcribe",
                headers=headers,
                json={"audio_b64": audio_b64, "language": language},
            )
            resp.raise_for_status()
            data = resp.json()
        return SttResult(
            engine=str(data.get("engine", "whisper_http")),
            language=language,
            transcript=str(data.get("transcript", "")),
            available=True,
            bytes_received=len(audio_b64),
        )


def create_llm_provider_from_env() -> LLMProvider:
    base_url = os.getenv("REELME_LLM_BASE_URL", "").strip()
    model_name = os.getenv("REELME_LLM_MODEL", "").strip()
    if base_url and model_name:
        return HttpOpenAiCompatibleProvider(
            base_url=base_url,
            api_key=os.getenv("REELME_LLM_API_KEY", "").strip(),
            model_name=model_name,
        )
    return DeterministicTemplateProvider(provider_name="local_template_fallback", model_version="template-v1")


def create_stt_client_from_env() -> SttClient:
    base_url = os.getenv("REELME_STT_URL", "").strip()
    if base_url:
        return WhisperHttpSttClient(
            base_url=base_url,
            api_key=os.getenv("REELME_STT_API_KEY", "").strip(),
        )
    return UnconfiguredSttClient()
