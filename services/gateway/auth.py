"""Hardened Gateway AuthN (JWT/RBAC), Single-Pilot Lease Mutex & Replay Guard (S8-T1).

Security posture
----------------
The token format is an HS256 JWT issued by this service (``issue_jwt``). Verification
previously checked only the signature and ``exp``; it now also enforces the JOSE header
(``alg``/``typ``), the token size bound, ``iat``/``nbf`` sanity, clock-skew leeway and a
maximum token lifetime. Those checks close three realistic failure modes: an ``alg``
downgrade/confusion attempt against a hand-rolled verifier, a client holding a
never-expiring token because the issuer TTL was misconfigured, and a multi-megabyte token
forcing a large HMAC computation per request (a cheap CPU DoS).

State carrying per-caller data (rate-limit windows, replay bookkeeping, lease audit) is
bounded so a long-lived process cannot accumulate memory proportional to traffic.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from collections import deque
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from services.platform.bounded import BoundedList, TtlMap

_HASH_ALG = "HS256"
_MAX_TOKEN_BYTES_DEFAULT = 8192
_MAX_TTL_S_DEFAULT = 86_400.0
# Session bookkeeping is retained for an hour; after that both the sequence window and the
# nonce cache are dropped together, which is safe because a reconnect re-authenticates.
_SESSION_TTL_S = 3600.0


class Role(StrEnum):
    PILOT = "PILOT"
    VIEWER = "VIEWER"
    SAFETY_SUPERVISOR = "SAFETY_SUPERVISOR"
    ADMIN = "ADMIN"


class AuthError(PermissionError):
    """Raised on missing, expired, malformed, or unauthorized JWT credentials."""


@dataclass(frozen=True)
class JwtClaims:
    sub: str
    tenant_id: str
    role: Role
    exp_s: float
    iat_s: float


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * ((4 - len(data) % 4) % 4)
    return base64.urlsafe_b64decode(data + pad)


def issue_jwt(
    *,
    secret: bytes,
    sub: str,
    tenant_id: str,
    role: Role,
    ttl_s: float = 3600.0,
    now_s: float | None = None,
) -> str:
    """Issue an HS256 JWT. Unchanged wire format (three base64url segments)."""
    if not secret:
        raise AuthError("Refusing to issue a JWT with an empty signing secret")
    now = time.time() if now_s is None else now_s
    header = _b64url_encode(
        json.dumps({"alg": _HASH_ALG, "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
    )
    payload = _b64url_encode(
        json.dumps(
            {"sub": sub, "tenant_id": tenant_id, "role": role.value, "iat": now, "exp": now + ttl_s},
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = _b64url_encode(hmac.new(secret, signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def _decode_header(token: str) -> dict[str, Any]:
    try:
        header = json.loads(_b64url_decode(token.split(".")[0]).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise AuthError("Malformed JWT header") from exc
    if not isinstance(header, dict):
        raise AuthError("Malformed JWT header")
    return header


def verify_jwt(
    token: str,
    secret: bytes,
    *,
    now_s: float | None = None,
    leeway_s: float = 0.0,
    max_ttl_s: float = _MAX_TTL_S_DEFAULT,
    max_token_bytes: int = _MAX_TOKEN_BYTES_DEFAULT,
) -> JwtClaims:
    """Verify signature, JOSE header, lifetime bounds and claims. Raises ``AuthError``."""
    if not secret:
        raise AuthError("Server signing secret is not configured")
    if len(token) > max_token_bytes:
        raise AuthError("JWT exceeds the maximum accepted length")
    now = time.time() if now_s is None else now_s
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthError("Malformed JWT")
    if not all(parts):
        raise AuthError("Malformed JWT")

    header = _decode_header(token)
    if header.get("alg") != _HASH_ALG:
        # Reject "none" and any algorithm other than the one this service issues.
        raise AuthError("Unsupported JWT signing algorithm")
    if header.get("typ") not in (None, "JWT"):
        raise AuthError("Unsupported JWT type")

    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    expected_sig = _b64url_encode(hmac.new(secret, signing_input, hashlib.sha256).digest())
    if not hmac.compare_digest(expected_sig, parts[2]):
        raise AuthError("Invalid JWT signature")
    try:
        data = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
        claims = JwtClaims(
            sub=str(data["sub"]),
            tenant_id=str(data["tenant_id"]),
            role=Role(str(data["role"])),
            exp_s=float(data["exp"]),
            iat_s=float(data["iat"]),
        )
    except (ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
        raise AuthError("Invalid JWT payload") from exc
    if not claims.sub:
        raise AuthError("Invalid JWT payload")
    if claims.exp_s <= now - leeway_s:
        raise AuthError("JWT expired")
    if claims.iat_s > now + leeway_s:
        raise AuthError("JWT issued in the future")
    if claims.exp_s - claims.iat_s > max_ttl_s:
        raise AuthError("JWT lifetime exceeds the maximum allowed")
    nbf = data.get("nbf")
    if isinstance(nbf, (int, float)) and float(nbf) > now + leeway_s:
        raise AuthError("JWT not yet valid")
    return claims


@dataclass(frozen=True)
class ControlLease:
    pilot_lease_id: str
    holder_user_id: str
    holder_role: Role
    epoch: int
    acquired_monotonic_ns: int


class ControlLeaseManager:
    """Exclusive single-pilot mutex with epoch fencing & audited supervisor force-takeover."""

    def __init__(self, *, max_audit_entries: int = 1_000) -> None:
        self._lease: ControlLease | None = None
        self._epoch = 0
        self._audit: BoundedList[str] = BoundedList(max_entries=max_audit_entries)

    @property
    def current(self) -> ControlLease | None:
        return self._lease

    @property
    def audit_log(self) -> tuple[str, ...]:
        return tuple(self._audit.snapshot())

    def acquire(self, claims: JwtClaims, *, force_takeover: bool = False) -> ControlLease:
        if claims.role not in (Role.PILOT, Role.SAFETY_SUPERVISOR, Role.ADMIN):
            raise AuthError(f"Role {claims.role.value} cannot acquire control lease (read-only)")
        if self._lease is not None and self._lease.holder_user_id != claims.sub:
            if not (force_takeover and claims.role == Role.SAFETY_SUPERVISOR):
                raise AuthError(
                    f"Control lease held by '{self._lease.holder_user_id}' (epoch {self._lease.epoch})"
                )
            self._audit.append(
                "supervisor_force_takeover:"
                f"from={self._lease.holder_user_id}:to={claims.sub}:prev_epoch={self._epoch}"
            )
        self._epoch += 1
        self._lease = ControlLease(
            pilot_lease_id=f"lease_{uuid.uuid4().hex[:12]}",
            holder_user_id=claims.sub,
            holder_role=claims.role,
            epoch=self._epoch,
            acquired_monotonic_ns=time.monotonic_ns(),
        )
        return self._lease

    def validate_holder(self, user_id: str, pilot_lease_id: str, epoch: int) -> None:
        if self._lease is None:
            raise AuthError("No active pilot control lease")
        if (
            self._lease.holder_user_id != user_id
            or self._lease.pilot_lease_id != pilot_lease_id
            or self._lease.epoch != epoch
        ):
            raise AuthError("Stale or unauthorized control lease / epoch fencing token")

    def release(self, user_id: str) -> None:
        if self._lease is not None and self._lease.holder_user_id == user_id:
            self._lease = None


class ReplayGuard:
    """Rejects replayed nonces and non-monotonic seq_num values per session."""

    def __init__(self, max_nonces: int = 4096, *, max_sessions: int | None = None) -> None:
        self._max_sessions = max_sessions or max(max_nonces, 1_024)
        self._last_seq: TtlMap[str, int] = TtlMap(
            max_entries=self._max_sessions, ttl_s=_SESSION_TTL_S
        )
        self._seen_nonces: set[str] = set()
        self._order: deque[str] = deque(maxlen=max_nonces)

    def check(self, session_key: str, seq_num: int, nonce: str) -> None:
        if not nonce or len(nonce) < 8:
            raise AuthError("Control command nonce must be >= 8 characters")
        if len(nonce) > 256:
            raise AuthError("Control command nonce exceeds the maximum length")
        prev = self._last_seq.get(session_key)
        if prev is not None and seq_num <= prev:
            raise AuthError(f"Non-monotonic seq_num {seq_num} <= {prev}")
        scoped_nonce = f"{session_key}:{nonce}"
        if scoped_nonce in self._seen_nonces:
            raise AuthError("Replayed command nonce rejected")
        if len(self._order) == self._order.maxlen:
            dropped = self._order.popleft()
            self._seen_nonces.discard(dropped)
        self._order.append(scoped_nonce)
        self._seen_nonces.add(scoped_nonce)
        self._last_seq.set(session_key, seq_num)

    @property
    def tracked_sessions(self) -> int:
        return len(self._last_seq)


class RateLimiter:
    """Sliding-window per-client request rate limiter with bounded key cardinality."""

    def __init__(self, max_requests: int, window_s: float = 1.0, *, max_keys: int = 10_000) -> None:
        if max_requests <= 0:
            raise ValueError("max_requests must be positive")
        if window_s <= 0:
            raise ValueError("window_s must be positive")
        self._max = max_requests
        self._window = window_s
        # No TTL: the sliding window prunes itself on read, and the LRU cap bounds the
        # number of tracked callers (an evicted caller starts a fresh window, which is the
        # documented trade-off of a bounded limiter).
        self._hits: TtlMap[str, deque[float]] = TtlMap(max_entries=max_keys)

    def allow(self, key: str, now_s: float | None = None) -> bool:
        now = time.monotonic() if now_s is None else now_s
        q = self._hits.get(key)
        if q is None:
            q = deque()
            self._hits.set(key, q)
        while q and (now - q[0]) > self._window:
            q.popleft()
        if len(q) >= self._max:
            return False
        q.append(now)
        return True

    @property
    def tracked_keys(self) -> int:
        return len(self._hits)
