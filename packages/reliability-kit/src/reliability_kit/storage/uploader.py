"""Resumable S3-compatible multipart uploader with SQLite offline queue (S11-T2, Gate 3)."""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class MultipartObjectStore(Protocol):
    def create_multipart_upload(self, *, key: str) -> str: ...
    def upload_part(self, *, upload_id: str, part_number: int, data: bytes, sha256_hex: str) -> str: ...
    def complete_multipart_upload(self, *, upload_id: str, parts: list[tuple[int, str]]) -> str: ...


class InMemoryS3MultipartStore:
    """Deterministic fault-injectable S3 multipart store for offline resume testing."""

    def __init__(self, *, fail_on_call_numbers: set[int] | None = None) -> None:
        self._fail_on = set(fail_on_call_numbers or set())
        self._calls = 0
        self._uploads: dict[str, dict[int, tuple[bytes, str]]] = {}
        self._keys: dict[str, str] = {}
        self.completed_objects: dict[str, bytes] = {}
        self.uploaded_part_history: list[tuple[str, int]] = []

    def create_multipart_upload(self, *, key: str) -> str:
        upload_id = f"mpu_{len(self._uploads) + 1:04d}"
        self._uploads[upload_id] = {}
        self._keys[upload_id] = key
        return upload_id

    def upload_part(self, *, upload_id: str, part_number: int, data: bytes, sha256_hex: str) -> str:
        self._calls += 1
        if self._calls in self._fail_on:
            raise ConnectionError(f"Simulated network drop on upload_part call #{self._calls}")
        actual = hashlib.sha256(data).hexdigest()
        if actual != sha256_hex:
            raise ValueError("Part SHA-256 mismatch")
        etag = f"etag_{part_number}_{actual[:12]}"
        self._uploads[upload_id][part_number] = (data, etag)
        self.uploaded_part_history.append((upload_id, part_number))
        return etag

    def complete_multipart_upload(self, *, upload_id: str, parts: list[tuple[int, str]]) -> str:
        ordered = sorted(parts, key=lambda p: p[0])
        buf = bytearray()
        for pn, etag in ordered:
            data, stored_etag = self._uploads[upload_id][pn]
            if etag != stored_etag:
                raise ValueError(f"ETag mismatch on part {pn}")
            buf.extend(data)
        key = self._keys[upload_id]
        self.completed_objects[key] = bytes(buf)
        return key


@dataclass(frozen=True, slots=True)
class UploadOutcome:
    bundle_id: str
    object_key: str | None
    completed: bool
    parts_uploaded_this_run: int
    parts_skipped_cached: int
    backoff_s: float


class SqliteOfflineUploadQueue:
    """Crash-persistent SQLite queue storing completed multipart ETags & SHA-256s."""

    def __init__(self, db_path: Path) -> None:
        self._conn = sqlite3.connect(str(db_path))
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS uploads (
                bundle_id TEXT PRIMARY KEY,
                object_key TEXT NOT NULL,
                upload_id TEXT,
                completed INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS upload_parts (
                bundle_id TEXT NOT NULL,
                part_number INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                etag TEXT NOT NULL,
                PRIMARY KEY (bundle_id, part_number)
            )
            """
        )
        self._conn.commit()

    def get_or_create_job(self, bundle_id: str, object_key: str) -> tuple[str | None, bool, int]:
        row = self._conn.execute(
            "SELECT upload_id, completed, attempts FROM uploads WHERE bundle_id = ?",
            (bundle_id,),
        ).fetchone()
        if row is None:
            self._conn.execute(
                "INSERT INTO uploads (bundle_id, object_key, upload_id, completed, attempts) VALUES (?, ?, NULL, 0, 0)",
                (bundle_id, object_key),
            )
            self._conn.commit()
            return (None, False, 0)
        return (row[0], bool(row[1]), int(row[2]))

    def set_upload_id(self, bundle_id: str, upload_id: str) -> None:
        self._conn.execute("UPDATE uploads SET upload_id = ? WHERE bundle_id = ?", (upload_id, bundle_id))
        self._conn.commit()

    def record_part(self, bundle_id: str, part_number: int, sha256_hex: str, etag: str) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO upload_parts (bundle_id, part_number, sha256, etag) VALUES (?, ?, ?, ?)",
            (bundle_id, part_number, sha256_hex, etag),
        )
        self._conn.commit()

    def completed_parts(self, bundle_id: str) -> dict[int, tuple[str, str]]:
        rows = self._conn.execute(
            "SELECT part_number, sha256, etag FROM upload_parts WHERE bundle_id = ?",
            (bundle_id,),
        ).fetchall()
        return {int(r[0]): (str(r[1]), str(r[2])) for r in rows}

    def bump_attempts(self, bundle_id: str) -> int:
        self._conn.execute("UPDATE uploads SET attempts = attempts + 1 WHERE bundle_id = ?", (bundle_id,))
        self._conn.commit()
        row = self._conn.execute("SELECT attempts FROM uploads WHERE bundle_id = ?", (bundle_id,)).fetchone()
        return int(row[0]) if row else 1

    def mark_completed(self, bundle_id: str) -> None:
        self._conn.execute("UPDATE uploads SET completed = 1 WHERE bundle_id = ?", (bundle_id,))
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()


class BundleUploader:
    """Resumes multipart uploads cleanly across disconnects and Wi-Fi-only policies."""

    def __init__(
        self,
        store: MultipartObjectStore,
        queue: SqliteOfflineUploadQueue,
        *,
        part_size_bytes: int = 1024,
        base_backoff_s: float = 1.0,
        wifi_only: bool = False,
    ) -> None:
        self._store = store
        self._queue = queue
        self._part_size = part_size_bytes
        self._base_backoff_s = base_backoff_s
        self._wifi_only = wifi_only

    def upload_file(
        self,
        *,
        bundle_id: str,
        object_key: str,
        payload_path: Path,
        on_wifi: bool = True,
    ) -> UploadOutcome:
        if self._wifi_only and not on_wifi:
            return UploadOutcome(
                bundle_id=bundle_id,
                object_key=None,
                completed=False,
                parts_uploaded_this_run=0,
                parts_skipped_cached=0,
                backoff_s=0.0,
            )

        upload_id, already_done, _ = self._queue.get_or_create_job(bundle_id, object_key)
        if already_done:
            return UploadOutcome(
                bundle_id=bundle_id,
                object_key=object_key,
                completed=True,
                parts_uploaded_this_run=0,
                parts_skipped_cached=len(self._queue.completed_parts(bundle_id)),
                backoff_s=0.0,
            )

        if upload_id is None:
            upload_id = self._store.create_multipart_upload(key=object_key)
            self._queue.set_upload_id(bundle_id, upload_id)

        raw = payload_path.read_bytes()
        chunks = [raw[i : i + self._part_size] for i in range(0, len(raw), self._part_size)] or [b""]
        cached = self._queue.completed_parts(bundle_id)
        uploaded_now = 0
        skipped = 0
        parts_for_complete: list[tuple[int, str]] = []

        for idx, chunk in enumerate(chunks, start=1):
            sha = hashlib.sha256(chunk).hexdigest()
            prev = cached.get(idx)
            if prev is not None and prev[0] == sha:
                parts_for_complete.append((idx, prev[1]))
                skipped += 1
                continue
            try:
                etag = self._store.upload_part(
                    upload_id=upload_id,
                    part_number=idx,
                    data=chunk,
                    sha256_hex=sha,
                )
            except ConnectionError:
                attempts = self._queue.bump_attempts(bundle_id)
                return UploadOutcome(
                    bundle_id=bundle_id,
                    object_key=None,
                    completed=False,
                    parts_uploaded_this_run=uploaded_now,
                    parts_skipped_cached=skipped,
                    backoff_s=self._base_backoff_s * (2 ** (attempts - 1)),
                )
            self._queue.record_part(bundle_id, idx, sha, etag)
            parts_for_complete.append((idx, etag))
            uploaded_now += 1

        final_key = self._store.complete_multipart_upload(
            upload_id=upload_id,
            parts=parts_for_complete,
        )
        self._queue.mark_completed(bundle_id)
        return UploadOutcome(
            bundle_id=bundle_id,
            object_key=final_key,
            completed=True,
            parts_uploaded_this_run=uploaded_now,
            parts_skipped_cached=skipped,
            backoff_s=0.0,
        )
