"""Typed, fail-fast runtime configuration shared by every service (12-factor).

Why this module exists
----------------------
Before this module, configuration was read with ad-hoc ``os.getenv`` calls in four
different modules, at import time, with silent fallbacks (CORS origins, STUN URL, FC
backend, timeouts). Nothing was validated: a typo in ``REELME_RATE_LIMIT_PER_S`` or a
missing JWT secret surfaced as a 500 on the first request instead of a boot failure.

This module is the single source of truth. It:

* declares every environment variable once, with a type, a bound and a default,
* validates the whole document and raises :class:`ConfigError` **at startup**,
* never echoes a secret value in an error message (only the variable name and the rule),
* exposes a redacted ``public_summary()`` safe to log.

The model is a plain Pydantic v2 model (already a first-class dependency) rather than
``pydantic-settings`` so the locked dependency set and ``uv.lock`` stay untouched.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from functools import lru_cache
from typing import Annotated, Any, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PositiveFloat,
    PositiveInt,
    ValidationError,
    field_validator,
    model_validator,
)

Environment = Literal["local", "dev", "staging", "production"]
LogFormat = Literal["json", "text"]
LogLevelName = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
FcBackend = Literal["mock", "mavsdk"]

DEFAULT_ALLOWED_ORIGINS: Final[tuple[str, ...]] = (
    "https://localhost:8443",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)
# JWT signing key floor. 16 bytes keeps local/dev ergonomic (and is the documented
# minimum for existing deployments); staging/production require 32 bytes.
MIN_JWT_SECRET_BYTES_LOCAL: Final[int] = 16
MIN_JWT_SECRET_BYTES_PROD: Final[int] = 32
MAVLINK_KEY_BYTES: Final[int] = 32
_MAX_ALLOWED_ORIGINS: Final[int] = 32
_WILDCARD_ORIGIN: Final[str] = "*"
_DEFAULT_MAX_TTL_S: Final[float] = 86_400.0


class ConfigError(ValueError):
    """Raised when the environment does not describe a valid configuration.

    Inherits :class:`ValueError` so existing callers that expect ``ValueError`` for an
    invalid JWT secret keep working unchanged.
    """

    def __init__(self, problems: list[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("Invalid configuration: " + "; ".join(self.problems))


class Settings(BaseModel):
    """Validated process configuration. Immutable after construction."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    # --- process / logging -----------------------------------------------------
    environment: Environment = "local"
    service_name: str = Field(default="reelme-gateway", min_length=1, max_length=64)
    log_level: LogLevelName = "INFO"
    log_format: LogFormat = "json"
    host: str = "0.0.0.0"
    port: Annotated[int, Field(ge=1, le=65_535)] = 8080
    shutdown_grace_s: PositiveFloat = 20.0

    # --- gateway security ------------------------------------------------------
    jwt_secret: str = ""
    jwt_ttl_s: PositiveFloat = 3600.0
    jwt_max_ttl_s: PositiveFloat = _DEFAULT_MAX_TTL_S
    # Clock-skew tolerance. Defaults to 0 so an expired token is always rejected;
    # raise it only when token issuers run on hosts with unsynchronised clocks.
    jwt_leeway_s: Annotated[float, Field(ge=0.0, le=300.0)] = 0.0
    jwt_max_token_bytes: Annotated[int, Field(ge=256, le=65_536)] = 8192
    allowed_origins: tuple[str, ...] = DEFAULT_ALLOWED_ORIGINS
    rate_limit_per_s: PositiveInt = 40
    rate_limit_max_keys: PositiveInt = 10_000
    max_payload_bytes: PositiveInt = 65_536
    request_timeout_s: PositiveFloat = 15.0
    ws_idle_timeout_s: PositiveFloat = 30.0
    ws_max_message_bytes: Annotated[int, Field(ge=1024, le=1_048_576)] = 16_384
    metrics_enabled: bool = True
    lease_audit_max_entries: PositiveInt = 1_000
    replay_nonce_max_entries: PositiveInt = 4096

    # --- outbound HTTP / upstreams --------------------------------------------
    http_max_connections: PositiveInt = 20
    http_max_keepalive: PositiveInt = 10
    http_connect_timeout_s: PositiveFloat = 3.0
    http_read_timeout_s: PositiveFloat = 10.0
    upstream_max_retries: Annotated[int, Field(ge=0, le=5)] = 2
    upstream_retry_backoff_s: PositiveFloat = 0.2
    circuit_failure_threshold: PositiveInt = 5
    circuit_reset_s: PositiveFloat = 15.0

    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    llm_timeout_s: PositiveFloat = 10.0

    stt_url: str = ""
    stt_api_key: str = ""
    stt_timeout_s: PositiveFloat = 15.0
    stt_max_audio_b64_chars: PositiveInt = 4_000_000

    # --- WebRTC ICE ------------------------------------------------------------
    stun_url: str = "stun:stun.local:3478"
    turn_url: str = ""
    turn_user: str = ""
    turn_password: str = ""
    signaling_max_sessions: PositiveInt = 500
    signaling_session_ttl_s: PositiveFloat = 900.0

    # --- companion / flight controller ----------------------------------------
    fc_backend: FcBackend = "mock"
    mavsdk_url: str = "udpin://0.0.0.0:14540"
    mavlink_key_hex: str = ""
    # Home datum is deployment data, never source code (see C3 in the audit). The AMSL
    # default matches the simulation worlds' field elevation so behaviour is unchanged
    # when the variable is unset; latitude/longitude stay unset (redaction-only mode).
    home_lat_deg: float | None = None
    home_lon_deg: float | None = None
    home_amsl_m: float = 160.0
    ledger_max_entries: PositiveInt = 100_000

    # --- cloud persistence / storage ------------------------------------------
    db_busy_timeout_ms: PositiveInt = 5_000
    db_page_size: Annotated[int, Field(ge=1, le=1000)] = 100
    pg_connect_timeout_s: PositiveFloat = 5.0
    pg_statement_timeout_ms: PositiveInt = 5_000
    s3_bucket: str = ""
    s3_endpoint_base: str = ""
    s3_kms_key_id: str = ""
    s3_presign_max_ttl_s: Annotated[int, Field(ge=60, le=43_200)] = 3_600
    # HMAC secret shared by every replica that mints/verifies presigned URLs. Without it each
    # replica derives an ephemeral secret and URLs cannot be verified by its peers.
    s3_signing_secret: str = ""

    # --- render worker ---------------------------------------------------------
    render_max_attempts: PositiveInt = 3
    render_attempt_timeout_s: PositiveFloat = 900.0
    render_max_tracked_jobs: PositiveInt = 10_000
    render_dlq_max_entries: PositiveInt = 1_000

    # --- policy studio ---------------------------------------------------------
    policy_max_document_bytes: PositiveInt = 262_144
    policy_history_max_entries: PositiveInt = 200

    # --- observers -------------------------------------------------------------
    @field_validator("jwt_secret")
    @classmethod
    def _validate_jwt_secret(cls, value: str) -> str:
        if not value:
            return value  # absence is validated by the model validator (env-dependent)
        encoded = value.encode("utf-8")
        if len(encoded) < MIN_JWT_SECRET_BYTES_LOCAL:
            raise ValueError(
                f"REELME_JWT_SECRET must be >= {MIN_JWT_SECRET_BYTES_LOCAL} bytes "
                f"(got {len(encoded)})"
            )
        if len(encoded) > 4096:
            raise ValueError("REELME_JWT_SECRET must be <= 4096 bytes")
        return value

    @field_validator("allowed_origins")
    @classmethod
    def _validate_origins(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("REELME_ALLOWED_ORIGINS must list at least one origin")
        if len(value) > _MAX_ALLOWED_ORIGINS:
            raise ValueError(f"REELME_ALLOWED_ORIGINS must list <= {_MAX_ALLOWED_ORIGINS} origins")
        cleaned: list[str] = []
        for origin in value:
            candidate = origin.strip()
            if candidate == _WILDCARD_ORIGIN:
                raise ValueError(
                    "REELME_ALLOWED_ORIGINS cannot contain '*' because credentialed CORS "
                    "requests are enabled; list explicit origins"
                )
            if not (candidate.startswith("https://") or candidate.startswith("http://")):
                raise ValueError(
                    f"REELME_ALLOWED_ORIGINS entry must be an http(s) origin, got {candidate!r}"
                )
            if candidate.endswith("/"):
                candidate = candidate.rstrip("/")
            cleaned.append(candidate)
        return tuple(dict.fromkeys(cleaned))

    @field_validator("mavlink_key_hex")
    @classmethod
    def _validate_mavlink_key(cls, value: str) -> str:
        if not value:
            return value
        try:
            raw = bytes.fromhex(value)
        except ValueError as exc:
            raise ValueError("REELME_MAVLINK_KEY_HEX must be hexadecimal") from exc
        if len(raw) != MAVLINK_KEY_BYTES:
            raise ValueError(f"REELME_MAVLINK_KEY_HEX must be {MAVLINK_KEY_BYTES} bytes of hex")
        return value

    @field_validator("home_lat_deg")
    @classmethod
    def _validate_lat(cls, value: float | None) -> float | None:
        if value is not None and not (-90.0 <= value <= 90.0):
            raise ValueError("REELME_HOME_LAT_DEG must be within [-90, 90]")
        return value

    @field_validator("home_lon_deg")
    @classmethod
    def _validate_lon(cls, value: float | None) -> float | None:
        if value is not None and not (-180.0 <= value <= 180.0):
            raise ValueError("REELME_HOME_LON_DEG must be within [-180, 180]")
        return value

    @field_validator("home_amsl_m")
    @classmethod
    def _validate_home_amsl(cls, value: float) -> float:
        if not (-500.0 <= value <= 9000.0):
            raise ValueError("REELME_HOME_AMSL_M must be within [-500, 9000]")
        return value

    @model_validator(mode="after")
    def _validate_cross_field(self) -> Settings:
        if (self.home_lat_deg is None) != (self.home_lon_deg is None):
            raise ValueError(
                "REELME_HOME_LAT_DEG and REELME_HOME_LON_DEG must be provided together"
            )
        if self.jwt_ttl_s > self.jwt_max_ttl_s:
            raise ValueError("REELME_JWT_TTL_S must be <= REELME_JWT_MAX_TTL_S")
        if self.environment in ("staging", "production"):
            if not self.jwt_secret:
                raise ValueError("REELME_JWT_SECRET is required in staging/production")
            if len(self.jwt_secret.encode("utf-8")) < MIN_JWT_SECRET_BYTES_PROD:
                raise ValueError(
                    f"REELME_JWT_SECRET must be >= {MIN_JWT_SECRET_BYTES_PROD} bytes in "
                    "staging/production"
                )
            if self.s3_bucket and not self.s3_signing_secret:
                raise ValueError(
                    "REELME_S3_SIGNING_SECRET is required in staging/production when "
                    "REELME_S3_BUCKET is set (presigned URLs must verify across replicas)"
                )
            if not self.turn_url:
                raise ValueError("REELME_TURN_URL is required in staging/production")
            if self.stun_url.startswith("stun:stun.local"):
                raise ValueError("REELME_STUN_URL must not use the local placeholder in production")
        if self.turn_url and not self.turn_user:
            raise ValueError("REELME_TURN_USER is required when REELME_TURN_URL is set")
        if self.llm_base_url and not self.llm_model:
            raise ValueError("REELME_LLM_MODEL is required when REELME_LLM_BASE_URL is set")
        if self.pg_statement_timeout_ms > 300_000:
            raise ValueError("REELME_PG_STATEMENT_TIMEOUT_MS must be <= 300000")
        return self

    # --- derived accessors -----------------------------------------------------
    @property
    def jwt_secret_bytes(self) -> bytes:
        return self.jwt_secret.encode("utf-8")

    @property
    def is_production(self) -> bool:
        return self.environment in ("staging", "production")

    @property
    def turn_credentials_configured(self) -> bool:
        return bool(self.turn_url and self.turn_user and self.turn_password)

    def public_summary(self) -> dict[str, Any]:
        """Return a log-safe view: secrets are replaced by a boolean presence flag."""
        return {
            "environment": self.environment,
            "service_name": self.service_name,
            "log_level": self.log_level,
            "port": self.port,
            "jwt_secret_configured": bool(self.jwt_secret),
            "allowed_origins": list(self.allowed_origins),
            "rate_limit_per_s": self.rate_limit_per_s,
            "max_payload_bytes": self.max_payload_bytes,
            "request_timeout_s": self.request_timeout_s,
            "fc_backend": self.fc_backend,
            "llm_provider_configured": bool(self.llm_base_url and self.llm_model),
            "stt_configured": bool(self.stt_url),
            "turn_configured": self.turn_credentials_configured,
            "home_datum_configured": self.home_lat_deg is not None,
            "ledger_max_entries": self.ledger_max_entries,
        }


def _read(env: Mapping[str, str], key: str, default: str = "") -> str:
    return env.get(key, default).strip()


def _read_int(env: Mapping[str, str], key: str, default: int, problems: list[str]) -> int:
    raw = _read(env, key)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        problems.append(f"{key} must be an integer")
        return default


def _read_float(env: Mapping[str, str], key: str, default: float, problems: list[str]) -> float:
    raw = _read(env, key)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        problems.append(f"{key} must be a number")
        return default


def _read_optional_float(env: Mapping[str, str], key: str, problems: list[str]) -> float | None:
    raw = _read(env, key)
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        problems.append(f"{key} must be a number")
        return None


def _read_bool(env: Mapping[str, str], key: str, default: bool, problems: list[str]) -> bool:
    raw = _read(env, key).lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    problems.append(f"{key} must be a boolean (true/false)")
    return default


def _read_origins(
    env: Mapping[str, str], key: str, default: tuple[str, ...], problems: list[str]
) -> tuple[str, ...]:
    raw = _read(env, key)
    if not raw:
        return default
    origins = tuple(part.strip() for part in raw.split(",") if part.strip())
    if not origins:
        problems.append(f"{key} must list at least one origin")
        return default
    return origins


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Parse and validate configuration from ``env`` (defaults to ``os.environ``).

    Raises:
        ConfigError: when any variable is malformed or the document is inconsistent.
            Messages name the variable and the rule; values are never echoed.
    """
    source: Mapping[str, str] = os.environ if env is None else env
    problems: list[str] = []

    environment = _read(source, "REELME_ENV", "local").lower() or "local"
    log_level = _read(source, "REELME_LOG_LEVEL", "INFO").upper() or "INFO"
    log_format = _read(source, "REELME_LOG_FORMAT", "json").lower() or "json"

    candidates: dict[str, Any] = {
        "environment": environment,
        "service_name": _read(source, "REELME_SERVICE_NAME", "reelme-gateway") or "reelme-gateway",
        "log_level": log_level,
        "log_format": log_format,
        "host": _read(source, "REELME_HOST", "0.0.0.0") or "0.0.0.0",
        "port": _read_int(source, "PORT", 8080, problems),
        "shutdown_grace_s": _read_float(source, "REELME_SHUTDOWN_GRACE_S", 20.0, problems),
        "jwt_secret": _read(source, "REELME_JWT_SECRET"),
        "jwt_ttl_s": _read_float(source, "REELME_JWT_TTL_S", 3600.0, problems),
        "jwt_max_ttl_s": _read_float(source, "REELME_JWT_MAX_TTL_S", _DEFAULT_MAX_TTL_S, problems),
        "jwt_leeway_s": _read_float(source, "REELME_JWT_LEEWAY_S", 0.0, problems),
        "jwt_max_token_bytes": _read_int(source, "REELME_JWT_MAX_TOKEN_BYTES", 8192, problems),
        "allowed_origins": _read_origins(
            source, "REELME_ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS, problems
        ),
        "rate_limit_per_s": _read_int(source, "REELME_RATE_LIMIT_PER_S", 40, problems),
        "rate_limit_max_keys": _read_int(source, "REELME_RATE_LIMIT_MAX_KEYS", 10_000, problems),
        "max_payload_bytes": _read_int(source, "REELME_MAX_PAYLOAD_BYTES", 65_536, problems),
        "request_timeout_s": _read_float(source, "REELME_REQUEST_TIMEOUT_S", 15.0, problems),
        "ws_idle_timeout_s": _read_float(source, "REELME_WS_IDLE_TIMEOUT_S", 30.0, problems),
        "ws_max_message_bytes": _read_int(source, "REELME_WS_MAX_MESSAGE_BYTES", 16_384, problems),
        "metrics_enabled": _read_bool(source, "REELME_METRICS_ENABLED", True, problems),
        "lease_audit_max_entries": _read_int(
            source, "REELME_LEASE_AUDIT_MAX_ENTRIES", 1_000, problems
        ),
        "replay_nonce_max_entries": _read_int(
            source, "REELME_REPLAY_NONCE_MAX_ENTRIES", 4096, problems
        ),
        "http_max_connections": _read_int(source, "REELME_HTTP_MAX_CONNECTIONS", 20, problems),
        "http_max_keepalive": _read_int(source, "REELME_HTTP_MAX_KEEPALIVE", 10, problems),
        "http_connect_timeout_s": _read_float(
            source, "REELME_HTTP_CONNECT_TIMEOUT_S", 3.0, problems
        ),
        "http_read_timeout_s": _read_float(source, "REELME_HTTP_READ_TIMEOUT_S", 10.0, problems),
        "upstream_max_retries": _read_int(source, "REELME_UPSTREAM_MAX_RETRIES", 2, problems),
        "upstream_retry_backoff_s": _read_float(
            source, "REELME_UPSTREAM_RETRY_BACKOFF_S", 0.2, problems
        ),
        "circuit_failure_threshold": _read_int(
            source, "REELME_CIRCUIT_FAILURE_THRESHOLD", 5, problems
        ),
        "circuit_reset_s": _read_float(source, "REELME_CIRCUIT_RESET_S", 15.0, problems),
        "llm_base_url": _read(source, "REELME_LLM_BASE_URL"),
        "llm_model": _read(source, "REELME_LLM_MODEL"),
        "llm_api_key": _read(source, "REELME_LLM_API_KEY"),
        "llm_timeout_s": _read_float(source, "REELME_LLM_TIMEOUT_S", 10.0, problems),
        "stt_url": _read(source, "REELME_STT_URL"),
        "stt_api_key": _read(source, "REELME_STT_API_KEY"),
        "stt_timeout_s": _read_float(source, "REELME_STT_TIMEOUT_S", 15.0, problems),
        "stt_max_audio_b64_chars": _read_int(
            source, "REELME_STT_MAX_AUDIO_B64_CHARS", 4_000_000, problems
        ),
        "stun_url": _read(source, "REELME_STUN_URL", "stun:stun.local:3478")
        or "stun:stun.local:3478",
        "turn_url": _read(source, "REELME_TURN_URL"),
        "turn_user": _read(source, "REELME_TURN_USER"),
        "turn_password": _read(source, "REELME_TURN_PASSWORD"),
        "signaling_max_sessions": _read_int(
            source, "REELME_SIGNALING_MAX_SESSIONS", 500, problems
        ),
        "signaling_session_ttl_s": _read_float(
            source, "REELME_SIGNALING_SESSION_TTL_S", 900.0, problems
        ),
        "fc_backend": (_read(source, "REELME_FC_BACKEND", "mock").lower() or "mock"),
        "mavsdk_url": _read(source, "REELME_MAVSDK_URL", "udpin://0.0.0.0:14540")
        or "udpin://0.0.0.0:14540",
        "mavlink_key_hex": _read(source, "REELME_MAVLINK_KEY_HEX"),
        "home_lat_deg": _read_optional_float(source, "REELME_HOME_LAT_DEG", problems),
        "home_lon_deg": _read_optional_float(source, "REELME_HOME_LON_DEG", problems),
        "home_amsl_m": _read_float(source, "REELME_HOME_AMSL_M", 160.0, problems),
        "ledger_max_entries": _read_int(source, "REELME_LEDGER_MAX_ENTRIES", 100_000, problems),
        "db_busy_timeout_ms": _read_int(source, "REELME_DB_BUSY_TIMEOUT_MS", 5_000, problems),
        "db_page_size": _read_int(source, "REELME_DB_PAGE_SIZE", 100, problems),
        "pg_connect_timeout_s": _read_float(source, "REELME_PG_CONNECT_TIMEOUT_S", 5.0, problems),
        "pg_statement_timeout_ms": _read_int(
            source, "REELME_PG_STATEMENT_TIMEOUT_MS", 5_000, problems
        ),
        "s3_bucket": _read(source, "REELME_S3_BUCKET"),
        "s3_endpoint_base": _read(source, "REELME_S3_ENDPOINT_BASE"),
        "s3_kms_key_id": _read(source, "REELME_S3_KMS_KEY_ID"),
        "s3_presign_max_ttl_s": _read_int(source, "REELME_S3_PRESIGN_MAX_TTL_S", 3_600, problems),
        "s3_signing_secret": _read(source, "REELME_S3_SIGNING_SECRET"),
        "render_max_attempts": _read_int(source, "REELME_RENDER_MAX_ATTEMPTS", 3, problems),
        "render_attempt_timeout_s": _read_float(
            source, "REELME_RENDER_ATTEMPT_TIMEOUT_S", 900.0, problems
        ),
        "render_max_tracked_jobs": _read_int(
            source, "REELME_RENDER_MAX_TRACKED_JOBS", 10_000, problems
        ),
        "render_dlq_max_entries": _read_int(
            source, "REELME_RENDER_DLQ_MAX_ENTRIES", 1_000, problems
        ),
        "policy_max_document_bytes": _read_int(
            source, "REELME_POLICY_MAX_DOCUMENT_BYTES", 262_144, problems
        ),
        "policy_history_max_entries": _read_int(
            source, "REELME_POLICY_HISTORY_MAX_ENTRIES", 200, problems
        ),
    }

    if problems:
        raise ConfigError(problems)
    try:
        return Settings(**candidates)
    except ValidationError as exc:
        details = [
            f"{'.'.join(str(part) for part in error['loc']) or 'settings'}: {error['msg']}"
            for error in exc.errors(include_url=False, include_input=False)
        ]
        raise ConfigError(details) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings singleton (validated once, at import)."""
    return load_settings()


def reset_settings_cache() -> None:
    """Clear the singleton — used by tests that exercise different environments."""
    get_settings.cache_clear()


def settings_for_service(*, service_name: str, env: Mapping[str, str] | None = None) -> Settings:
    """Load settings and override the service label (used by non-gateway entrypoints)."""
    loaded = load_settings(env)
    return loaded.model_copy(update={"service_name": service_name})
