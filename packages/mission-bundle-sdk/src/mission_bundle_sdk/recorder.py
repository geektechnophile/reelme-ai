"""Crash-safe segmented recorder with fsync'd WAL, storage watchdog & unclean recovery (S11-T1)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from drone_contracts.bundle import (
    BundleSegment,
    CameraCalibration,
    MissionBundleManifest,
    PrivacyFlags,
)
from drone_contracts.common import ExecutionContext
from drone_contracts.enums import BundleSourceType, ContainerFormat, WalRecoveryState


@dataclass(frozen=True, slots=True)
class StorageAlert:
    code: Literal["STORAGE_OK", "STORAGE_LOW", "THROUGHPUT_DEGRADED"]
    free_mb: float
    write_mbps: float
    message: str


class StorageWatchdog:
    """Monitors SD-card free space & live write throughput against SafetyProfile threshold."""

    def __init__(self, *, min_free_mb: float, min_write_mbps: float = 10.0) -> None:
        self._min_free_mb = min_free_mb
        self._min_write_mbps = min_write_mbps

    def check(self, path: Path, *, last_write_bytes: int, last_write_duration_s: float) -> StorageAlert:
        free_mb = shutil.disk_usage(path).free / (1024.0 * 1024.0)
        mbps = (
            (last_write_bytes / (1024.0 * 1024.0)) / max(last_write_duration_s, 1e-6)
            if last_write_bytes > 0
            else self._min_write_mbps
        )
        if free_mb < self._min_free_mb:
            return StorageAlert(
                code="STORAGE_LOW",
                free_mb=free_mb,
                write_mbps=mbps,
                message=f"Free storage {free_mb:.1f} MB below min {self._min_free_mb:.1f} MB",
            )
        if mbps < self._min_write_mbps:
            return StorageAlert(
                code="THROUGHPUT_DEGRADED",
                free_mb=free_mb,
                write_mbps=mbps,
                message=f"Write throughput {mbps:.1f} MB/s below min {self._min_write_mbps:.1f} MB/s",
            )
        return StorageAlert(code="STORAGE_OK", free_mb=free_mb, write_mbps=mbps, message="OK")


class CrashSafeBundleRecorder:
    """Records segmented fMP4/MKV chunks + append-only fsync'd WAL + 50 Hz dual-clock telemetry."""

    def __init__(
        self,
        bundle_dir: Path,
        *,
        bundle_id: str,
        context: ExecutionContext,
        camera_calibration: CameraCalibration,
        source_type: BundleSourceType = BundleSourceType.SIM_GAZEBO,
        container_format: ContainerFormat = ContainerFormat.FMP4_SEGMENTED,
        segment_duration_s: float = 2.0,
        min_free_storage_mb: float = 256.0,
        audio_consent_status: Literal["OPTED_IN", "STRIPPED_DEFAULT", "NONE"] = "STRIPPED_DEFAULT",
        retention_ttl_days: int = 30,
    ) -> None:
        self._dir = bundle_dir
        self._bundle_id = bundle_id
        self._context = context
        self._calibration = camera_calibration
        self._source_type = source_type
        self._container = container_format
        self._segment_duration_s = segment_duration_s
        self._audio_consent = audio_consent_status
        self._retention_ttl_days = retention_ttl_days
        self._watchdog = StorageWatchdog(min_free_mb=min_free_storage_mb)

        self._segments_dir = self._dir / "segments"
        self._segments_dir.mkdir(parents=True, exist_ok=True)
        self._wal_path = self._dir / "wal.jsonl"
        self._telemetry_path = self._dir / "telemetry.jsonl"
        self._imu_path = self._dir / "imu_track.jsonl"
        self._audio_path: Path | None = None
        self._segments: list[BundleSegment] = []
        self._next_idx = 0
        self._alerts: list[StorageAlert] = []
        self._closed = False

        header = {
            "event": "SESSION_START",
            "bundle_id": bundle_id,
            "context": context.model_dump(mode="json"),
            "source_type": source_type.value,
            "container_format": container_format.value,
            "camera_calibration": camera_calibration.model_dump(mode="json"),
            "audio_consent_status": audio_consent_status,
            "retention_ttl_days": retention_ttl_days,
            "created_at_utc": datetime.now(tz=UTC).isoformat(),
        }
        self._append_wal(header)
        self._telemetry_path.touch(exist_ok=True)
        self._imu_path.touch(exist_ok=True)

    @property
    def alerts(self) -> tuple[StorageAlert, ...]:
        return tuple(self._alerts)

    def write_segment(
        self,
        payload: bytes,
        *,
        start_utc_ns: int,
        end_utc_ns: int,
    ) -> BundleSegment:
        """Write one segment atomically via temp+replace, fsync data & append WAL record."""
        if self._closed:
            raise RuntimeError("Recorder already closed")
        t0 = time.perf_counter()
        ext = "mp4" if self._container == ContainerFormat.FMP4_SEGMENTED else "mkv"
        rel = f"segments/seg_{self._next_idx:05d}.{ext}"
        final_path = self._dir / rel
        tmp_path = final_path.with_suffix(f".{ext}.tmp")
        with open(tmp_path, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, final_path)

        sha = hashlib.sha256(payload).hexdigest()
        seg = BundleSegment(
            index=self._next_idx,
            path=rel,
            start_utc_ns=start_utc_ns,
            end_utc_ns=end_utc_ns,
            sha256=sha,
            byte_size=len(payload),
        )
        self._append_wal({"event": "SEGMENT_COMMITTED", "segment": seg.model_dump(mode="json")})
        self._segments.append(seg)
        self._next_idx += 1

        elapsed = time.perf_counter() - t0
        alert = self._watchdog.check(self._dir, last_write_bytes=len(payload), last_write_duration_s=elapsed)
        if alert.code != "STORAGE_OK":
            self._alerts.append(alert)
        return seg

    def append_telemetry(
        self,
        *,
        monotonic_ns: int,
        utc_wall_ns: int,
        frame_utc_ns: int | None = None,
        yaw_deg: float = 0.0,
        pitch_deg: float = 0.0,
        roll_deg: float = 0.0,
        x_m: float = 0.0,
        y_m: float = 0.0,
        z_m: float = 0.0,
        target_x_m: float = 0.0,
        target_y_m: float = 0.0,
        target_z_m: float = 0.0,
    ) -> None:
        rec = {
            "monotonic_ns": monotonic_ns,
            "utc_wall_ns": utc_wall_ns,
            "frame_utc_ns": frame_utc_ns if frame_utc_ns is not None else utc_wall_ns,
            "yaw_deg": yaw_deg,
            "pitch_deg": pitch_deg,
            "roll_deg": roll_deg,
            "pos_xyz_m": [x_m, y_m, z_m],
            "target_xyz_m": [target_x_m, target_y_m, target_z_m],
        }
        with open(self._telemetry_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, separators=(",", ":")) + "\n")

    def append_imu(
        self,
        *,
        monotonic_ns: int,
        utc_wall_ns: int,
        quat_wxyz: tuple[float, float, float, float],
    ) -> None:
        rec = {
            "monotonic_ns": monotonic_ns,
            "utc_wall_ns": utc_wall_ns,
            "quat_wxyz": list(quat_wxyz),
        }
        with open(self._imu_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, separators=(",", ":")) + "\n")

    def write_audio_track(self, audio_bytes: bytes, *, ext: str = "wav") -> str:
        """Optionally persist audio sidecar only when consent status is OPTED_IN."""
        if self._audio_consent != "OPTED_IN":
            raise PermissionError("Cannot persist ambient audio without OPTED_IN consent")
        self._audio_path = self._dir / f"audio.{ext}"
        with open(self._audio_path, "wb") as f:
            f.write(audio_bytes)
            f.flush()
            os.fsync(f.fileno())
        self._append_wal({"event": "AUDIO_COMMITTED", "path": self._audio_path.name})
        return self._audio_path.name

    def close(self, *, sync_offset_ms: float = 0.0, max_sync_skew_ms: float = 0.0) -> MissionBundleManifest:
        if not self._segments:
            raise ValueError("Cannot seal MissionBundleManifest with zero segments")
        now = datetime.now(tz=UTC)
        manifest = MissionBundleManifest(
            bundle_id=self._bundle_id,
            context=self._context,
            created_at_utc=now,
            source_type=self._source_type,
            container_format=self._container,
            segments=self._segments,
            wal_recovery_state=WalRecoveryState.CLEAN,
            telemetry_path="telemetry.jsonl",
            imu_track_path="imu_track.jsonl",
            audio_path=self._audio_path.name if self._audio_path else None,
            camera_calibration=self._calibration,
            sync_offset_ms=sync_offset_ms,
            max_sync_skew_ms=max_sync_skew_ms,
            privacy_flags=PrivacyFlags(
                bystander_blur_required=True,
                blur_applied=False,
                audio_consent_status=self._audio_consent,
                retention_expiry_utc=now + timedelta(days=self._retention_ttl_days),
            ),
        )
        manifest_path = self._dir / "manifest.json"
        tmp = manifest_path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(manifest.model_dump_json(indent=2))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, manifest_path)
        self._append_wal({"event": "SESSION_CLEAN_CLOSE"})
        self._closed = True
        return manifest

    def _append_wal(self, entry: dict[str, Any]) -> None:
        with open(self._wal_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, separators=(",", ":")) + "\n")
            f.flush()
            os.fsync(f.fileno())


def recover_unclean_bundle(bundle_dir: Path) -> MissionBundleManifest:
    """Recover an unsealed bundle left by SIGKILL/power cut from its fsync'd WAL index."""
    wal_path = bundle_dir / "wal.jsonl"
    if not wal_path.is_file():
        raise FileNotFoundError(f"WAL not found in {bundle_dir}")

    header: dict[str, Any] | None = None
    recovered_segments: list[BundleSegment] = []
    audio_path: str | None = None

    for line in wal_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            # Torn trailing WAL line after power cut -> skip cleanly
            continue
        ev = entry.get("event")
        if ev == "SESSION_START":
            header = entry
        elif ev == "SEGMENT_COMMITTED":
            seg = BundleSegment.model_validate(entry["segment"])
            seg_file = bundle_dir / seg.path
            if seg_file.is_file():
                digest = hashlib.sha256(seg_file.read_bytes()).hexdigest()
                if digest == seg.sha256:
                    recovered_segments.append(seg)
        elif ev == "AUDIO_COMMITTED":
            audio_path = str(entry["path"])

    if header is None or not recovered_segments:
        raise ValueError("Unable to recover bundle: missing header or valid committed segments")

    # Quarantine any leftover .tmp torn trailing files
    for tmp in (bundle_dir / "segments").glob("*.tmp"):
        tmp.unlink(missing_ok=True)

    # Re-index contiguously if a mid-stream corruption ever occurred
    recovered_segments.sort(key=lambda s: s.index)
    contiguous = [
        s.model_copy(update={"index": idx}) for idx, s in enumerate(recovered_segments)
    ]
    now = datetime.now(tz=UTC)
    manifest = MissionBundleManifest(
        bundle_id=str(header["bundle_id"]),
        context=ExecutionContext.model_validate(header["context"]),
        created_at_utc=datetime.fromisoformat(str(header["created_at_utc"])),
        source_type=BundleSourceType(str(header["source_type"])),
        container_format=ContainerFormat(str(header["container_format"])),
        segments=contiguous,
        wal_recovery_state=WalRecoveryState.RECOVERED,
        telemetry_path="telemetry.jsonl",
        imu_track_path="imu_track.jsonl",
        audio_path=audio_path,
        camera_calibration=CameraCalibration.model_validate(header["camera_calibration"]),
        sync_offset_ms=0.0,
        max_sync_skew_ms=0.0,
        privacy_flags=PrivacyFlags(
            bystander_blur_required=True,
            blur_applied=False,
            audio_consent_status=header["audio_consent_status"],
            retention_expiry_utc=now + timedelta(days=int(header["retention_ttl_days"])),
        ),
    )
    (bundle_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return manifest
