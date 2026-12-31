"""Chunked capture storage: ordering, idempotency, resume and finalize."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from services.reel_studio.angles import TrackPoint
from services.reel_studio.store import (
    CaptureStore,
    ChecksumMismatch,
    IncompleteCapture,
    Probe,
    SessionFinalized,
    SessionNotFound,
    SizeLimitExceeded,
)


@pytest.fixture()
def store(tmp_path: Path) -> CaptureStore:
    return CaptureStore(tmp_path, max_chunk_bytes=1024, max_session_bytes=4096)


def test_create_session_starts_empty(store: CaptureStore) -> None:
    state = store.create_session(label="take 1")
    assert state.id.startswith("cap_")
    assert state.label == "take 1"
    assert state.received_seqs == []
    assert state.next_expected_seq() == 0
    assert store.list_sessions()[0].id == state.id


def test_chunks_land_out_of_order_and_report_the_next_expected_sequence(
    store: CaptureStore,
) -> None:
    session = store.create_session()
    store.put_chunk(session.id, 2, b"ccc")
    state = store.put_chunk(session.id, 0, b"aa")
    assert state.received_seqs == [0, 2]
    assert state.next_expected_seq() == 1
    state = store.put_chunk(session.id, 1, b"bb")
    assert state.received_seqs == [0, 1, 2]
    assert state.next_expected_seq() == 3
    assert state.bytes_received == 7


def test_resending_a_chunk_overwrites_it_instead_of_duplicating(store: CaptureStore) -> None:
    session = store.create_session()
    store.put_chunk(session.id, 0, b"first")
    state = store.put_chunk(session.id, 0, b"second")
    assert state.received_seqs == [0]
    assert state.bytes_received == len(b"second")


def test_checksum_mismatch_is_rejected_and_nothing_is_stored(store: CaptureStore) -> None:
    session = store.create_session()
    digest = hashlib.sha256(b"payload").hexdigest()
    store.put_chunk(session.id, 0, b"payload", sha256=digest)
    with pytest.raises(ChecksumMismatch):
        store.put_chunk(session.id, 1, b"payload", sha256="0" * 64)
    assert store.get(session.id).received_seqs == [0]


def test_assemble_refuses_a_gap_and_names_it(store: CaptureStore) -> None:
    session = store.create_session()
    store.put_chunk(session.id, 0, b"aa")
    store.put_chunk(session.id, 2, b"cc")
    with pytest.raises(IncompleteCapture) as error:
        store.assemble(session.id)
    assert "[1]" in str(error.value)


def test_assemble_concatenates_in_sequence_order(store: CaptureStore) -> None:
    session = store.create_session()
    for seq, payload in ((1, b"BB"), (0, b"AA"), (2, b"CC")):
        store.put_chunk(session.id, seq, payload)
    source = store.assemble(session.id)
    assert source.read_bytes() == b"AABBCC"


def test_finalize_freezes_the_session(store: CaptureStore) -> None:
    session = store.create_session()
    store.put_chunk(session.id, 0, b"aa")
    probe = Probe(duration_s=3.5, width=1280, height=720, has_audio=True)
    state = store.finalize(session.id, probe)
    assert state.finalized
    assert state.probe == probe
    with pytest.raises(SessionFinalized):
        store.put_chunk(session.id, 1, b"bb")
    with pytest.raises(SessionFinalized):
        store.update_track(session.id, [TrackPoint(t=0.0, x=0.5, y=0.5)])
    assert store.finalize(session.id, probe).finalized  # idempotent


def test_update_track_replaces_the_subject_path(store: CaptureStore) -> None:
    session = store.create_session(track=[TrackPoint(t=0.0, x=0.2, y=0.5)])
    state = store.update_track(
        session.id, [TrackPoint(t=0.0, x=0.2, y=0.5), TrackPoint(t=1.0, x=0.7, y=0.5)]
    )
    assert [point.x for point in state.track] == [0.2, 0.7]


def test_limits_are_enforced_per_chunk_and_per_session(store: CaptureStore) -> None:
    session = store.create_session()
    with pytest.raises(SizeLimitExceeded):
        store.put_chunk(session.id, 0, b"x" * 2048)
    for seq in range(4):  # 4 x 1000 bytes stays inside the 4096 byte session budget
        store.put_chunk(session.id, seq, b"y" * 1000)
    with pytest.raises(SizeLimitExceeded):
        store.put_chunk(session.id, 4, b"y" * 1000)


def test_unknown_or_unsafe_session_ids_are_not_found(store: CaptureStore) -> None:
    with pytest.raises(SessionNotFound):
        store.get("cap_missing")
    with pytest.raises(SessionNotFound):
        store.get("../etc/passwd")
