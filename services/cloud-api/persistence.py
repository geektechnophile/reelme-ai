"""Durable ACID persistence backends mirroring 0001_initial_schema.sql RLS & ledger semantics (P3).

- ``SqliteCloudStore``: zero-dependency disk-persisted WAL-mode ACID store executable everywhere.
- ``PostgresCloudStore``: lazy ``psycopg`` driver targeting PostGIS ``0001_initial_schema.sql`` with RLS.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

GENESIS_HASH = "sha256:" + "0" * 64
JobState = Literal["QUEUED", "SUCCEEDED", "RETRYING", "DEAD_LETTER"]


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


class SqliteCloudStore:
    """Disk-backed WAL SQLite store enforcing tenant isolation, single-billing idempotency & audit chain."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=FULL;")
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS render_jobs (
                idempotency_key TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                bundle_id TEXT NOT NULL,
                preset_id TEXT NOT NULL,
                platform_id TEXT NOT NULL,
                state TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                cost_usd REAL NOT NULL,
                output_key TEXT
            );
            CREATE TABLE IF NOT EXISTS refund_credits (
                idempotency_key TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                amount_usd REAL NOT NULL,
                reason TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit_ledger (
                seq_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                record_hash TEXT UNIQUE NOT NULL,
                event_category TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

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
        existing = self.get_job(tenant_id=tenant_id, idempotency_key=idempotency_key)
        if existing is not None:
            return existing, False
        self._conn.execute(
            """
            INSERT INTO render_jobs (idempotency_key, tenant_id, bundle_id, preset_id, platform_id, state, attempts, cost_usd)
            VALUES (?, ?, ?, ?, ?, 'QUEUED', 0, ?)
            """,
            (idempotency_key, tenant_id, bundle_id, preset_id, platform_id, cost_usd),
        )
        self._conn.commit()
        created = self.get_job(tenant_id=tenant_id, idempotency_key=idempotency_key)
        assert created is not None
        return created, True

    def get_job(self, *, tenant_id: str, idempotency_key: str) -> StoredReelJob | None:
        row = self._conn.execute(
            "SELECT * FROM render_jobs WHERE idempotency_key = ? AND tenant_id = ?",
            (idempotency_key, tenant_id),
        ).fetchone()
        if row is None:
            return None
        return StoredReelJob(
            idempotency_key=str(row["idempotency_key"]),
            tenant_id=str(row["tenant_id"]),
            bundle_id=str(row["bundle_id"]),
            preset_id=str(row["preset_id"]),
            platform_id=str(row["platform_id"]),
            state=row["state"],
            attempts=int(row["attempts"]),
            cost_usd=float(row["cost_usd"]),
            output_key=row["output_key"],
        )

    def mark_dead_letter_with_refund(self, *, tenant_id: str, idempotency_key: str, reason: str) -> None:
        job = self.get_job(tenant_id=tenant_id, idempotency_key=idempotency_key)
        if job is None:
            raise PermissionError("Job not found for caller tenant")
        self._conn.execute(
            "UPDATE render_jobs SET state = 'DEAD_LETTER', attempts = attempts + 1 WHERE idempotency_key = ? AND tenant_id = ?",
            (idempotency_key, tenant_id),
        )
        self._conn.execute(
            "INSERT OR IGNORE INTO refund_credits (idempotency_key, tenant_id, amount_usd, reason) VALUES (?, ?, ?, ?)",
            (idempotency_key, tenant_id, job.cost_usd, reason),
        )
        self._conn.commit()

    def list_refunds(self, *, tenant_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT idempotency_key, amount_usd, reason FROM refund_credits WHERE tenant_id = ?",
            (tenant_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def append_audit(self, *, tenant_id: str, event_category: str, payload: dict[str, Any]) -> str:
        prev_row = self._conn.execute(
            "SELECT record_hash FROM audit_ledger ORDER BY seq_id DESC LIMIT 1"
        ).fetchone()
        prev_hash = str(prev_row["record_hash"]) if prev_row is not None else GENESIS_HASH
        canonical_payload = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(
            f"{prev_hash}|{tenant_id}|{event_category}|{canonical_payload}".encode()
        ).hexdigest()
        rec_hash = f"sha256:{digest}"
        self._conn.execute(
            "INSERT INTO audit_ledger (tenant_id, prev_hash, record_hash, event_category, payload_json) VALUES (?, ?, ?, ?, ?)",
            (tenant_id, prev_hash, rec_hash, event_category, canonical_payload),
        )
        self._conn.commit()
        return rec_hash

    def verify_audit_chain(self) -> tuple[bool, int | None]:
        expected_prev = GENESIS_HASH
        rows = self._conn.execute("SELECT * FROM audit_ledger ORDER BY seq_id ASC").fetchall()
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


class PostgresCloudStore:
    """Lazy ``psycopg`` PostGIS store applying ``SET LOCAL app.tenant_id`` RLS per transaction."""

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def _connect(self) -> Any:
        try:
            psycopg = importlib.import_module("psycopg")
        except ImportError as exc:
            raise RuntimeError(
                "psycopg is not installed; install `psycopg[binary]` on Profile C cloud hosts."
            ) from exc
        return psycopg.connect(self._database_url)

    def ping(self) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            row = cur.fetchone()
            return bool(row and row[0] == 1)

    def fetch_tenant_reels(self, *, tenant_id: str) -> list[tuple[Any, ...]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SET LOCAL app.tenant_id = %s", (tenant_id,))
            cur.execute("SELECT reel_id, preset_id, status FROM reels WHERE tenant_id = %s", (tenant_id,))
            return list(cur.fetchall())
