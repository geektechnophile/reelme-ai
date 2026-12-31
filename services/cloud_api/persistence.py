"""Durable ACID persistence backends mirroring 0001_initial_schema.sql RLS & ledger semantics (P3).

- ``SqliteCloudStore``: zero-dependency disk-persisted WAL-mode ACID store executable everywhere.
- ``PostgresCloudStore``: lazy ``psycopg`` driver targeting PostGIS ``0001_initial_schema.sql`` with RLS.

Correctness fixes in this revision
----------------------------------
* **Atomic audit append.** The hash-chain append previously did a ``SELECT`` of the last
  hash and then an ``INSERT`` as two separate statements on an autocommit connection. Two
  concurrent writers could both read the same ``prev_hash`` and fork the chain — silently
  destroying the tamper-evidence guarantee the ledger exists for. The read and the write now
  happen inside one ``BEGIN IMMEDIATE`` transaction with a process-wide write lock.
* **Atomic DLQ + refund.** ``mark_dead_letter_with_refund`` performed an unconditional
  ``UPDATE`` followed by an ``INSERT OR IGNORE``; a crash in between left a dead-lettered job
  with no refund. Both now commit together.
* **Bounded reads.** ``list_refunds`` / ``fetch_tenant_reels`` returned every row for a
  tenant. They now take ``limit``/``offset`` (default 100, hard max 1000).
* **Connection hygiene.** ``busy_timeout``, ``synchronous=FULL``, thread-safe access and an
  idempotent ``close()`` (plus context-manager support) replace a bare ``sqlite3.connect``.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import sqlite3
import threading
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

GENESIS_HASH = "sha256:" + "0" * 64
JobState = Literal["QUEUED", "SUCCEEDED", "RETRYING", "DEAD_LETTER"]
_VALID_STATES: Final[frozenset[str]] = frozenset(
    {"QUEUED", "SUCCEEDED", "RETRYING", "DEAD_LETTER"}
)
DEFAULT_PAGE_SIZE: Final[int] = 100
MAX_PAGE_SIZE: Final[int] = 1_000
DEFAULT_BUSY_TIMEOUT_MS: Final[int] = 5_000


def _coerce_state(raw: Any) -> JobState:
    value = str(raw)
    if value not in _VALID_STATES:
        raise ValueError(f"Corrupt render job state in database: {value!r}")
    return value  # type: ignore[return-value]


def _row_to_job(row: sqlite3.Row) -> StoredReelJob:
    return StoredReelJob(
        idempotency_key=str(row["idempotency_key"]),
        tenant_id=str(row["tenant_id"]),
        bundle_id=str(row["bundle_id"]),
        preset_id=str(row["preset_id"]),
        platform_id=str(row["platform_id"]),
        state=_coerce_state(row["state"]),
        attempts=int(row["attempts"]),
        cost_usd=float(row["cost_usd"]),
        output_key=row["output_key"],
    )


@dataclass(frozen=True, slots=True)
class StoredReelJob:
    idempotency_key: str
    tenant_id: str
    bundle_id: str
    preset_id: str
    platform_id: str
    state: JobState
    attempts: int
    cost_usd: float
    output_key: str | None


# Single source of truth for the local/SQLite schema. ``_init_schema`` creates it and the
# tenant-scoping migration copies the same DDL, so a schema change lands in both paths.
_TABLE_DDL: Final[dict[str, str]] = {
    "render_jobs": """
        CREATE TABLE IF NOT EXISTS render_jobs (
            idempotency_key TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            bundle_id TEXT NOT NULL,
            preset_id TEXT NOT NULL,
            platform_id TEXT NOT NULL,
            state TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            cost_usd REAL NOT NULL,
            output_key TEXT,
            -- Composite key: one tenant can never squat another tenant's idempotency keys.
            PRIMARY KEY (tenant_id, idempotency_key)
        );
    """,
    "refund_credits": """
        CREATE TABLE IF NOT EXISTS refund_credits (
            idempotency_key TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            amount_usd REAL NOT NULL,
            reason TEXT NOT NULL,
            PRIMARY KEY (tenant_id, idempotency_key)
        );
    """,
}

_TENANT_SCOPED_TABLES: Final[dict[str, str]] = {
    "render_jobs": (
        "idempotency_key, tenant_id, bundle_id, preset_id, platform_id, state, attempts, "
        "cost_usd, output_key"
    ),
    "refund_credits": "idempotency_key, tenant_id, amount_usd, reason",
}

_SCHEMA_SQL: Final[str] = (
    "".join(_TABLE_DDL.values())
    + """
        CREATE TABLE IF NOT EXISTS audit_ledger (
            seq_id INTEGER PRIMARY KEY AUTOINCREMENT,
            tenant_id TEXT NOT NULL,
            prev_hash TEXT NOT NULL,
            record_hash TEXT UNIQUE NOT NULL,
            event_category TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_render_jobs_tenant ON render_jobs(tenant_id);
        CREATE INDEX IF NOT EXISTS idx_refunds_tenant ON refund_credits(tenant_id);
    """
)


class SqliteCloudStore(AbstractContextManager["SqliteCloudStore"]):
    """Disk-backed WAL SQLite store enforcing tenant isolation, idempotency & audit chain."""

    def __init__(
        self,
        db_path: Path,
        *,
        busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._page_size = max(1, min(page_size, MAX_PAGE_SIZE))
        self._busy_timeout_ms = max(1, busy_timeout_ms)
        self._lock = threading.RLock()
        self._closed = False
        self._conn = sqlite3.connect(
            str(self._db_path),
            timeout=self._busy_timeout_ms / 1000.0,
            check_same_thread=False,  # guarded by self._lock below
            isolation_level="DEFERRED",
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute(f"PRAGMA busy_timeout={self._busy_timeout_ms};")
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=FULL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._init_schema()

    # --- lifecycle -------------------------------------------------------------
    def _init_schema(self) -> None:
        self._conn.executescript(_SCHEMA_SQL)
        self._migrate_to_tenant_scoped_keys()
        self._conn.commit()

    def _migrate_to_tenant_scoped_keys(self) -> None:
        """Rebuild legacy single-column-key tables created before tenant scoping.

        An ``idempotency_key``-only primary key let one tenant block (or shadow) another
        tenant's retries. The rebuild is idempotent, preserves rows, and reuses the exact
        create-path DDL from ``_TABLE_DDL`` so the two can never drift.
        """
        for table, columns in _TENANT_SCOPED_TABLES.items():
            row = self._conn.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
            ).fetchone()
            if row is None or "PRIMARY KEY (tenant_id, idempotency_key)" in (row[0] or ""):
                continue
            scratch = f"{table}__migrating"
            self._conn.execute(f"DROP TABLE IF EXISTS {scratch}")
            self._conn.executescript(
                _TABLE_DDL[table].replace(f"CREATE TABLE IF NOT EXISTS {table}", 
                                          f"CREATE TABLE {scratch}")
            )
            self._conn.execute(
                f"INSERT OR IGNORE INTO {scratch} ({columns}) SELECT {columns} FROM {table}"
            )
            self._conn.execute(f"DROP TABLE {table}")
            self._conn.execute(f"ALTER TABLE {scratch} RENAME TO {table}")
            self._conn.execute(
                f"CREATE INDEX IF NOT EXISTS idx_{table}_tenant ON {table}(tenant_id)"
            )

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._conn.close()

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    @property
    def closed(self) -> bool:
        return self._closed

    def ping(self) -> bool:
        """Liveness check used by the ``/readyz`` probe (parity with the Postgres store)."""
        with self._lock:
            if self._closed:
                return False
            self._conn.execute("SELECT 1;").fetchone()
        return True

    # --- jobs ------------------------------------------------------------------
    def submit_job(
        self,
        *,
        idempotency_key: str,
        tenant_id: str,
        bundle_id: str,
        preset_id: str,
        platform_id: str,
        cost_usd: float = 0.25,
    ) -> tuple[StoredReelJob, bool]:
        """Idempotently submit a render job. Returns ``(job, created)``."""
        if not idempotency_key or not tenant_id:
            raise ValueError("idempotency_key and tenant_id are required")
        if cost_usd < 0:
            raise ValueError("cost_usd must be non-negative")
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT INTO render_jobs
                    (idempotency_key, tenant_id, bundle_id, preset_id, platform_id, state, attempts, cost_usd)
                VALUES (?, ?, ?, ?, ?, 'QUEUED', 0, ?)
                ON CONFLICT(tenant_id, idempotency_key) DO NOTHING
                """,
                (idempotency_key, tenant_id, bundle_id, preset_id, platform_id, cost_usd),
            )
            self._conn.commit()
            created = cursor.rowcount == 1
            job = self.get_job(tenant_id=tenant_id, idempotency_key=idempotency_key)
            if job is None:
                # The key exists but belongs to another tenant: do not leak its existence.
                raise PermissionError("Job not found for caller tenant")
            return job, created

    def get_job(self, *, tenant_id: str, idempotency_key: str) -> StoredReelJob | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM render_jobs WHERE idempotency_key = ? AND tenant_id = ?",
                (idempotency_key, tenant_id),
            ).fetchone()
        return None if row is None else _row_to_job(row)

    def list_jobs(
        self, *, tenant_id: str, limit: int | None = None, offset: int = 0
    ) -> list[StoredReelJob]:
        page = self._clamp_page(limit)
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM render_jobs WHERE tenant_id = ? "
                "ORDER BY rowid DESC LIMIT ? OFFSET ?",
                (tenant_id, page, max(0, offset)),
            ).fetchall()
        # Single query, no N+1: rows are mapped in place.
        return [_row_to_job(row) for row in rows]

    def mark_dead_letter_with_refund(
        self, *, tenant_id: str, idempotency_key: str, reason: str
    ) -> None:
        """Atomically dead-letter a job and issue its refund credit."""
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                row = self._conn.execute(
                    "SELECT cost_usd FROM render_jobs WHERE idempotency_key = ? AND tenant_id = ?",
                    (idempotency_key, tenant_id),
                ).fetchone()
                if row is None:
                    raise PermissionError("Job not found for caller tenant")
                self._conn.execute(
                    "UPDATE render_jobs SET state = 'DEAD_LETTER', attempts = attempts + 1 "
                    "WHERE idempotency_key = ? AND tenant_id = ?",
                    (idempotency_key, tenant_id),
                )
                self._conn.execute(
                    "INSERT OR IGNORE INTO refund_credits "
                    "(idempotency_key, tenant_id, amount_usd, reason) VALUES (?, ?, ?, ?)",
                    (idempotency_key, tenant_id, float(row["cost_usd"]), reason),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def list_refunds(
        self, *, tenant_id: str, limit: int | None = None, offset: int = 0
    ) -> list[dict[str, Any]]:
        page = self._clamp_page(limit)
        with self._lock:
            rows = self._conn.execute(
                "SELECT idempotency_key, amount_usd, reason FROM refund_credits "
                "WHERE tenant_id = ? ORDER BY rowid DESC LIMIT ? OFFSET ?",
                (tenant_id, page, max(0, offset)),
            ).fetchall()
        return [dict(row) for row in rows]

    # --- audit chain -----------------------------------------------------------
    def append_audit(self, *, tenant_id: str, event_category: str, payload: dict[str, Any]) -> str:
        """Append one record to the hash chain (single transaction, fork-safe)."""
        canonical_payload = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                prev_row = self._conn.execute(
                    "SELECT record_hash FROM audit_ledger ORDER BY seq_id DESC LIMIT 1"
                ).fetchone()
                prev_hash = str(prev_row["record_hash"]) if prev_row is not None else GENESIS_HASH
                digest = hashlib.sha256(
                    f"{prev_hash}|{tenant_id}|{event_category}|{canonical_payload}".encode()
                ).hexdigest()
                record_hash = f"sha256:{digest}"
                self._conn.execute(
                    "INSERT INTO audit_ledger "
                    "(tenant_id, prev_hash, record_hash, event_category, payload_json) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (tenant_id, prev_hash, record_hash, event_category, canonical_payload),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return record_hash

    def verify_audit_chain(self) -> tuple[bool, int | None]:
        """Verify the retained chain; returns ``(ok, first_bad_seq_id)``."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM audit_ledger ORDER BY seq_id ASC"
            ).fetchall()
        expected_prev = GENESIS_HASH
        for row in rows:
            if row["prev_hash"] != expected_prev:
                return False, int(row["seq_id"])
            digest = hashlib.sha256(
                f"{row['prev_hash']}|{row['tenant_id']}|{row['event_category']}|{row['payload_json']}".encode()
            ).hexdigest()
            if f"sha256:{digest}" != row["record_hash"]:
                return False, int(row["seq_id"])
            expected_prev = str(row["record_hash"])
        return True, None

    # --- helpers ---------------------------------------------------------------
    def _clamp_page(self, limit: int | None) -> int:
        if limit is None:
            return self._page_size
        if limit <= 0:
            raise ValueError("limit must be positive")
        return min(limit, MAX_PAGE_SIZE)


class PostgresCloudStore:
    """Lazy ``psycopg`` PostGIS store applying ``SET LOCAL app.tenant_id`` RLS per transaction.

    Connection and statement timeouts are mandatory: without them a stuck lock on the
    shared Postgres instance turns into unbounded request latency in the gateway.
    """

    def __init__(
        self,
        database_url: str,
        *,
        connect_timeout_s: float = 5.0,
        statement_timeout_ms: int = 5_000,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> None:
        self._database_url = database_url
        self._connect_timeout_s = connect_timeout_s
        self._statement_timeout_ms = statement_timeout_ms
        self._page_size = max(1, min(page_size, MAX_PAGE_SIZE))

    def _connect(self) -> Any:
        try:
            psycopg = importlib.import_module("psycopg")
        except ImportError as exc:
            raise RuntimeError(
                "psycopg is not installed; install `psycopg[binary]` on Profile C cloud hosts."
            ) from exc
        return psycopg.connect(
            self._database_url,
            connect_timeout=int(max(1.0, self._connect_timeout_s)),
            options=f"-c statement_timeout={int(self._statement_timeout_ms)}",
        )

    def ping(self) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            row = cur.fetchone()
            return bool(row and row[0] == 1)

    def fetch_tenant_reels(
        self, *, tenant_id: str, limit: int | None = None, offset: int = 0
    ) -> list[tuple[Any, ...]]:
        if not tenant_id:
            raise ValueError("tenant_id is required")
        page = self._page_size if limit is None else max(1, min(limit, MAX_PAGE_SIZE))
        with self._connect() as conn, conn.cursor() as cur:
            # RLS: the session variable is validated server-side by the row policies.
            cur.execute("SET LOCAL app.tenant_id = %s", (tenant_id,))
            cur.execute(
                "SELECT reel_id, preset_id, status FROM reels WHERE tenant_id = %s "
                "ORDER BY created_at DESC LIMIT %s OFFSET %s",
                (tenant_id, page, max(0, offset)),
            )
            return list(cur.fetchall())
