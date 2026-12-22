"""Hardened Gateway AuthN (JWT/RBAC), Single-Pilot Lease Mutex & Replay Guard (S8-T1)."""

import base64
import hashlib
import hmac
import json
import time
import uuid
from collections import deque
from dataclasses import dataclass
from enum import StrEnum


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
    now = time.time() if now_s is None else now_s
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload = _b64url_encode(
        json.dumps(
            {"sub": sub, "tenant_id": tenant_id, "role": role.value, "iat": now, "exp": now + ttl_s},
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = _b64url_encode(hmac.new(secret, signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def verify_jwt(token: str, secret: bytes, *, now_s: float | None = None) -> JwtClaims:
    now = time.time() if now_s is None else now_s
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthError("Malformed JWT")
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
    except Exception as exc:
        raise AuthError("Invalid JWT payload") from exc
    if claims.exp_s <= now:
        raise AuthError("JWT expired")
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

    def __init__(self) -> None:
        self._lease: ControlLease | None = None
        self._epoch = 0
        self._audit_log: list[str] = []

    @property
    def current(self) -> ControlLease | None:
        return self._lease

    @property
    def audit_log(self) -> tuple[str, ...]:
        return tuple(self._audit_log)

    def acquire(self, claims: JwtClaims, *, force_takeover: bool = False) -> ControlLease:
        if claims.role not in (Role.PILOT, Role.SAFETY_SUPERVISOR, Role.ADMIN):
            raise AuthError(f"Role {claims.role.value} cannot acquire control lease (read-only)")
        if self._lease is not None and self._lease.holder_user_id != claims.sub:
            if not (force_takeover and claims.role == Role.SAFETY_SUPERVISOR):
                raise AuthError(
                    f"Control lease held by '{self._lease.holder_user_id}' (epoch {self._lease.epoch})"
                )
            self._audit_log.append(
                f"supervisor_force_takeover:from={self._lease.holder_user_id}:to={claims.sub}:prev_epoch={self._epoch}"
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

    def __init__(self, max_nonces: int = 4096) -> None:
        self._last_seq: dict[str, int] = {}
        self._seen_nonces: set[str] = set()
        self._order: deque[str] = deque(maxlen=max_nonces)

    def check(self, session_key: str, seq_num: int, nonce: str) -> None:
        if not nonce or len(nonce) < 8:
            raise AuthError("Control command nonce must be >= 8 characters")
        prev = self._last_seq.get(session_key, -1)
        if seq_num <= prev:
            raise AuthError(f"Non-monotonic seq_num {seq_num} <= {prev}")
        scoped_nonce = f"{session_key}:{nonce}"
        if scoped_nonce in self._seen_nonces:
            raise AuthError("Replayed command nonce rejected")
        if len(self._order) == self._order.maxlen:
            dropped = self._order.popleft()
            self._seen_nonces.discard(dropped)
        self._order.append(scoped_nonce)
        self._seen_nonces.add(scoped_nonce)
        self._last_seq[session_key] = seq_num


class RateLimiter:
    """Sliding-window per-client request rate limiter."""

    def __init__(self, max_requests: int, window_s: float = 1.0) -> None:
        self._max = max_requests
        self._window = window_s
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str, now_s: float | None = None) -> bool:
        now = time.monotonic() if now_s is None else now_s
        q = self._hits.setdefault(key, deque())
        while q and (now - q[0]) > self._window:
            q.popleft()
        if len(q) >= self._max:
            return False
        q.append(now)
        return True
