"""ASGI module entrypoint for uvicorn (`services.gateway.main:app`)."""

import os

from services.companion.runtime import CompanionRuntime
from services.gateway.app import create_gateway_app
from services.gateway.clients import create_llm_provider_from_env, create_stt_client_from_env


def _parse_origins() -> tuple[str, ...]:
    raw = os.getenv(
        "REELME_ALLOWED_ORIGINS",
        "https://localhost:8443,http://localhost:5173,http://127.0.0.1:5173",
    )
    return tuple(o.strip() for o in raw.split(",") if o.strip())


companion = CompanionRuntime(
    llm_provider=create_llm_provider_from_env(),
)
app, runtime = create_gateway_app(
    allowed_origins=_parse_origins(),
    companion=companion,
    stt_client=create_stt_client_from_env(),
)
