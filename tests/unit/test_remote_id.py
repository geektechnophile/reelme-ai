"""Remote ID / NPNT transport seams (misalignments #9 and #13)."""

from __future__ import annotations

import asyncio

import pytest

from drone_contracts.common import ExecutionContext
from drone_contracts.enums import RemoteIdStatus
from drone_fc_bridge.adapters.ardupilot import ArduPilotAdapter
from drone_fc_bridge.adapters.dji import DjiSdkAdapter
from drone_fc_bridge.remote_id import (
    BroadcastIdentity,
    LoopbackRemoteIdTransport,
    NpntGate,
    NpntPermission,
    RemoteIdService,
    UdpRemoteIdTransport,
    evaluate_npnt,
    run_transport_conformance,
)


def _ctx() -> ExecutionContext:
    return ExecutionContext(
        tenant_id="tnt_9",
        org_id="org_9",
        user_id="usr_9",
        drone_id="drn_9",
        session_id="ses_9",
        mission_id="msn_9",
        command_id="cmd_9",
        correlation_id="cor_9",
    )


def _identity() -> BroadcastIdentity:
    return BroadcastIdentity(
        uas_id="UAS-0001",
        operator_id="OP-0001",
        latitude_deg=12.9716,
        longitude_deg=77.5946,
        altitude_agl_m=25.0,
        heading_deg=90.0,
        speed_mps=4.2,
        timestamp_ms=1_800_000_000_000,
    )


def test_udp_frame_encodes_identity() -> None:
    frame = _identity().to_odid_frame()
    assert frame[:2] == b"\x0d\x1d"
    assert b"UAS-0001" in frame and b"OP-0001" in frame


@pytest.mark.parametrize(
    ("field", "value"),
    [("uas_id", ""), ("uas_id", "X" * 21), ("latitude_deg", 91.0), ("longitude_deg", -181.0)],
)
def test_identity_validates_regulatory_bounds(field: str, value: object) -> None:
    kwargs = {
        "uas_id": "UAS-1",
        "operator_id": "OP-1",
        "latitude_deg": 10.0,
        "longitude_deg": 76.0,
        "altitude_agl_m": 5.0,
        "heading_deg": 0.0,
    }
    kwargs[field] = value
    with pytest.raises(ValueError):
        BroadcastIdentity(**kwargs)  # type: ignore[arg-type]


def test_status_is_derived_from_reality_not_hardcoded() -> None:
    clock = {"t": 0.0}
    service = RemoteIdService(
        transport=LoopbackRemoteIdTransport(),
        now=lambda: clock["t"],
        permission=NpntPermission("p", 0.0, 1_000.0, signature_verified=True),
    )
    assert service.status() is RemoteIdStatus.OFFLINE  # never transmitted yet
    assert service.publish(_identity()) is RemoteIdStatus.OK
    clock["t"] = 2.0
    assert service.status() is RemoteIdStatus.DEGRADED
    clock["t"] = 10.0
    assert service.status() is RemoteIdStatus.OFFLINE


def test_transport_failure_is_visible_not_ok() -> None:
    transport = LoopbackRemoteIdTransport(fail_next=1)
    service = RemoteIdService(
        transport=transport,
        now=lambda: 0.0,
        permission=NpntPermission("p", 0.0, 100.0, signature_verified=True),
    )
    assert service.publish(_identity()) is not RemoteIdStatus.OK
    assert service.last_error is not None


def test_expired_permission_blocks_broadcast() -> None:
    transport = LoopbackRemoteIdTransport()
    service = RemoteIdService(
        transport=transport,
        now=lambda: 50.0,
        permission=NpntPermission("p", 0.0, 10.0, signature_verified=True),
    )
    assert service.publish(_identity()) is RemoteIdStatus.OFFLINE
    assert transport.frames == []


def test_conformance_harness_requires_ok_then_degraded_and_failure_detection() -> None:
    result = run_transport_conformance(LoopbackRemoteIdTransport(), _identity())
    assert result.healthy is True
    assert result.failure_detected is True
    assert result.frames_transmitted == 1


def test_udp_transport_reports_its_target() -> None:
    assert UdpRemoteIdTransport().name == "udp:255.255.255.255:19043"


@pytest.mark.parametrize(
    ("permission", "requires", "expected"),
    [
        (None, False, NpntGate.ALLOWED),
        (None, True, NpntGate.NO_PERMISSION),
        (NpntPermission("p", 0.0, 10.0, signature_verified=False), True, NpntGate.SIGNATURE_INVALID),
        (NpntPermission("p", 100.0, 200.0, signature_verified=True), True, NpntGate.EXPIRED),
        (NpntPermission("p", 0.0, 200.0, signature_verified=True), True, NpntGate.ALLOWED),
    ],
)
def test_npnt_gate_verdicts(
    permission: NpntPermission | None, requires: bool, expected: NpntGate
) -> None:
    assert evaluate_npnt(permission, now_s=50.0, requires_npnt=requires) is expected


@pytest.mark.parametrize("adapter_cls", [ArduPilotAdapter, DjiSdkAdapter])
def test_adapters_report_transport_status_instead_of_constant_ok(adapter_cls: type) -> None:
    adapter = adapter_cls(_ctx())

    async def first_frame_status() -> str:
        await adapter.connect()
        async for frame in adapter.telemetry_stream():  # type: ignore[attr-defined]
            return str(frame.remote_id_status)
        raise AssertionError("adapter produced no telemetry frame")

    # No NPNT permission configured in sim -> the honest answer is NOT_REQUIRED, not OK.
    assert asyncio.run(first_frame_status()) == RemoteIdStatus.NOT_REQUIRED.value


@pytest.mark.parametrize("adapter_cls", [ArduPilotAdapter, DjiSdkAdapter])
def test_adapters_accept_an_injected_transport(adapter_cls: type) -> None:
    transport = LoopbackRemoteIdTransport()
    service = RemoteIdService(
        transport=transport,
        permission=NpntPermission("permit", 0.0, 10_000.0, signature_verified=True),
    )
    adapter = adapter_cls(_ctx(), remote_id=service, uas_id="TEST-UAS")

    async def first_frame_status() -> str:
        await adapter.connect()
        async for frame in adapter.telemetry_stream():  # type: ignore[attr-defined]
            return str(frame.remote_id_status)
        raise AssertionError("adapter produced no telemetry frame")

    assert asyncio.run(first_frame_status()) == RemoteIdStatus.OK.value
    assert transport.frames and transport.frames[0].uas_id == "TEST-UAS"
