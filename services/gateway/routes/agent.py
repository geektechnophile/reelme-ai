"""Agentic prompt routing (LLM + guardrails) and speech-to-text."""

from __future__ import annotations

from fastapi import APIRouter

from services.gateway.deps import Claims, Runtime
from services.gateway.schemas import PromptRequest, SttRequest

router = APIRouter(prefix="/v1", tags=["agent"])


@router.post("/agent/prompt")
async def agent_prompt(body: PromptRequest, claims: Claims, runtime: Runtime) -> dict[str, object]:
    """Route a natural-language prompt through PII scrubbing, planner and guardrails."""
    result = await runtime.companion.submit_prompt(
        prompt=body.prompt,
        actor_id=claims.sub,
        tenant_id=claims.tenant_id,
    )
    return {
        "accepted": not result.injection_blocked,
        "plan_id": result.plan_id,
        "decision_status": result.decision_status,
        "operator_message": result.operator_message,
        "injection_blocked": result.injection_blocked,
        "provider_name": result.provider_name,
        "sanitized_length": len(body.prompt),
        "policy_hash": result.policy_hash,
        "black_box_seq_id": result.black_box_seq_id,
        "audit_integrity_ok": result.audit_integrity_ok,
        "status": "REJECTED_BY_GUARDRAILS" if result.injection_blocked else "GUARDRAIL_NEGOTIATED",
    }


@router.post("/stt/transcribe")
async def stt_transcribe(body: SttRequest, claims: Claims, runtime: Runtime) -> dict[str, object]:
    """Transcribe push-to-talk audio (honest ``available=false`` when no STT is wired)."""
    del claims
    result = await runtime.stt_client.transcribe(
        audio_b64=body.audio_b64, language=body.language
    )
    return {
        "engine": result.engine,
        "language": result.language,
        "transcript": result.transcript,
        "available": result.available,
        "bytes_received": result.bytes_received,
    }
