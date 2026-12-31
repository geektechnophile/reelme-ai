"""End-to-end: phone chunks in → vertical reel out, over the real HTTP surface."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from services.reel_studio.app import create_studio_app
from services.reel_studio.settings import StudioSettings
from tests.unit._media_factory import ffmpeg_or_skip, make_source_webm, split_bytes


@pytest.fixture()
def studio(tmp_path: Path) -> TestClient:
    ffmpeg_or_skip()
    settings = StudioSettings(data_dir=tmp_path / "studio")
    return TestClient(create_studio_app(settings))


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("media") / "source.webm"
    return make_source_webm(path, seconds=6.0)


def upload_capture(client: TestClient, source: Path, *, parts: int = 3) -> str:
    created = client.post("/v1/sessions", json={"label": "test take"})
    assert created.status_code == 201
    session_id = created.json()["id"]
    for seq, blob in enumerate(split_bytes(source, parts)):
        ack = client.put(
            f"/v1/sessions/{session_id}/chunks/{seq}",
            content=blob,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert ack.status_code == 200, ack.text
    finalized = client.post(
        f"/v1/sessions/{session_id}/finalize",
        json={"track": [{"t": 0.0, "x": 0.35, "y": 0.5}, {"t": 5.0, "x": 0.65, "y": 0.5}]},
    )
    assert finalized.status_code == 200, finalized.text
    return session_id


def test_healthz_reports_the_ffmpeg_source(studio: TestClient) -> None:
    body = studio.get("/healthz").json()
    assert body["status"] == "ok"
    assert body["ffmpeg"] is True
    assert body["ffmpeg_source"] in {"PATH", "imageio-ffmpeg", "REEL_STUDIO_FFMPEG"}


def test_angles_expose_all_six_framings(studio: TestClient) -> None:
    angles = studio.get("/v1/angles").json()
    assert len(angles) == 6
    assert {angle["id"] for angle in angles} >= {"hero_tight", "wide_establish", "lead_room"}
    assert all(angle["description"] for angle in angles)


def test_ui_reports_a_missing_build_instead_of_a_blank_page(tmp_path: Path) -> None:
    client = TestClient(create_studio_app(StudioSettings(data_dir=tmp_path / "ui", ui_dist=tmp_path / "nobuild")))
    page = client.get("/")
    assert page.status_code == 200
    assert "UI is not built" in page.text
    assert "make ui" in page.text
    assert client.get("/capture").text == page.text


def _fake_build(root: Path) -> Path:
    dist = root / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        '<div id="root"></div><script src="/ui/assets/index-test.js"></script>', encoding="utf-8"
    )
    (dist / "assets" / "index-test.js").write_text("console.log('boot');", encoding="utf-8")
    return dist


def test_ui_serves_the_react_build_and_its_assets(tmp_path: Path) -> None:
    dist = _fake_build(tmp_path)
    client = TestClient(create_studio_app(StudioSettings(data_dir=tmp_path / "ui2", ui_dist=dist)))
    page = client.get("/")
    assert page.status_code == 200
    assert '<div id="root">' in page.text
    assert "/ui/assets/index-test.js" in page.text
    assert client.get("/capture").text == page.text  # phone URL opens the same app
    asset = client.get("/ui/assets/index-test.js")
    assert asset.status_code == 200
    assert "javascript" in asset.headers["content-type"]
    assert client.get("/favicon.ico").status_code == 204


def test_raw_capture_streams_seekably_and_can_be_deleted(
    studio: TestClient, source: Path
) -> None:
    session_id = upload_capture(studio, source)
    raw = studio.get(f"/v1/sessions/{session_id}/source")
    assert raw.status_code == 200
    assert raw.headers["content-type"] == "video/webm"
    assert len(raw.content) == len(source.read_bytes())
    ranged = studio.get(
        f"/v1/sessions/{session_id}/source", headers={"Range": "bytes=0-1023"}
    )
    assert ranged.status_code == 206
    assert ranged.headers["content-range"].startswith("bytes 0-1023/")

    assert studio.delete(f"/v1/sessions/{session_id}").status_code == 200
    assert studio.get(f"/v1/sessions/{session_id}").status_code == 404
    assert studio.get(f"/v1/sessions/{session_id}/source").status_code == 404
    assert studio.delete(f"/v1/sessions/{session_id}").status_code == 404


def test_unfinalized_capture_has_no_stream(studio: TestClient) -> None:
    session_id = studio.post("/v1/sessions", json={}).json()["id"]
    assert studio.get(f"/v1/sessions/{session_id}/source").status_code == 409


FRAME = b"\xff\xd8\xff\xe0fake-jpeg-payload\xff\xd9"


def test_live_frame_relay_round_trip(studio: TestClient) -> None:
    session_id = studio.post("/v1/sessions", json={"label": "live"}).json()["id"]
    assert studio.get(f"/v1/sessions/{session_id}/frame").status_code == 404

    pushed = studio.put(
        f"/v1/sessions/{session_id}/frame",
        content=FRAME,
        headers={"Content-Type": "image/jpeg"},
    )
    assert pushed.status_code == 200
    assert pushed.json()["bytes"] == len(FRAME)

    frame = studio.get(f"/v1/sessions/{session_id}/frame")
    assert frame.status_code == 200
    assert frame.headers["content-type"] == "image/jpeg"
    assert "no-store" in frame.headers["cache-control"]
    assert int(frame.headers["x-frame-age-ms"]) >= 0
    assert frame.content == FRAME


def test_frame_relay_is_replaced_not_appended(studio: TestClient) -> None:
    session_id = studio.post("/v1/sessions", json={}).json()["id"]
    studio.put(f"/v1/sessions/{session_id}/frame", content=b"first")
    studio.put(f"/v1/sessions/{session_id}/frame", content=b"second")
    assert studio.get(f"/v1/sessions/{session_id}/frame").content == b"second"


def test_frame_relay_limits_and_lifecycle(tmp_path: Path) -> None:
    client = TestClient(
        create_studio_app(
            StudioSettings(data_dir=tmp_path / "frames", max_frame_bytes=32)
        )
    )
    session_id = client.post("/v1/sessions", json={}).json()["id"]
    assert client.put(f"/v1/sessions/{session_id}/frame", content=b"").status_code == 400
    too_big = client.put(f"/v1/sessions/{session_id}/frame", content=b"x" * 64)
    assert too_big.status_code == 413
    assert client.put(f"/v1/sessions/{session_id}/frame", content=b"ok").status_code == 200
    assert client.get("/v1/sessions/cap_missing/frame").status_code == 404
    assert client.put("/v1/sessions/cap_missing/frame", content=b"ok").status_code == 404


def test_finalized_capture_refuses_live_frames(studio: TestClient, source: Path) -> None:
    session_id = upload_capture(studio, source)
    response = studio.put(f"/v1/sessions/{session_id}/frame", content=FRAME)
    assert response.status_code == 409


def test_capture_upload_flow_probes_the_source(studio: TestClient, source: Path) -> None:
    session_id = upload_capture(studio, source)
    session = studio.get(f"/v1/sessions/{session_id}").json()
    assert session["finalized"] is True
    assert len(session["received_seqs"]) == 3
    assert session["width"] == 1280 and session["height"] == 720
    assert session["duration_s"] == pytest.approx(6.0, abs=0.35)
    assert session["has_audio"] is True
    assert [point["x"] for point in session["track"]] == [0.35, 0.65]
    assert session_id in [item["id"] for item in studio.get("/v1/sessions").json()]


def test_render_flow_produces_a_downloadable_reel(studio: TestClient, source: Path) -> None:
    session_id = upload_capture(studio, source)
    created = studio.post(
        "/v1/reels",
        json={
            "session_id": session_id,
            "segments": [
                {"angle": "wide_establish", "start_s": 0.0, "duration_s": 2.0},
                {"angle": "hero_tight", "start_s": 2.0, "duration_s": 2.0},
                {"angle": "lead_room", "start_s": 4.0, "duration_s": 2.0},
            ],
            "caption": "tirupati · first light",
        },
    )
    assert created.status_code == 202, created.text
    reel_id = created.json()["id"]

    jobs = studio.app.state.jobs  # type: ignore[attr-defined]
    job = jobs.wait(reel_id, timeout_s=600)
    assert job is not None and job.status == "ready", job and job.error
    assert job.error is None

    reel = studio.get(f"/v1/reels/{reel_id}").json()
    assert reel["status"] == "ready"
    assert reel["duration_s"] == pytest.approx(6.0, abs=0.2)
    assert reel["segment_count"] == 3
    assert reel["caption"] == "tirupati · first light"

    video = studio.get(f"/v1/reels/{reel_id}/video")
    assert video.status_code == 200
    assert video.headers["content-type"] == "video/mp4"
    assert len(video.content) > 20_000
    poster = studio.get(f"/v1/reels/{reel_id}/poster")
    assert poster.status_code == 200
    assert poster.headers["content-type"] == "image/jpeg"

    assert reel_id in [item["id"] for item in studio.get("/v1/reels").json()]
    assert studio.delete(f"/v1/reels/{reel_id}").status_code == 200
    assert studio.get(f"/v1/reels/{reel_id}").status_code == 404


def test_unfinalized_capture_cannot_be_rendered(studio: TestClient) -> None:
    session_id = studio.post("/v1/sessions", json={"label": "open"}).json()["id"]
    response = studio.post(
        "/v1/reels",
        json={
            "session_id": session_id,
            "segments": [{"angle": "hero_tight", "start_s": 0.0, "duration_s": 2.0}],
        },
    )
    assert response.status_code == 409


def test_unknown_angle_is_a_client_error(studio: TestClient, source: Path) -> None:
    session_id = upload_capture(studio, source)
    response = studio.post(
        "/v1/reels",
        json={
            "session_id": session_id,
            "segments": [{"angle": "impossible", "start_s": 0.0, "duration_s": 2.0}],
        },
    )
    assert response.status_code == 400
    assert "known:" in response.text


def test_error_paths_are_explicit(studio: TestClient, source: Path) -> None:
    assert studio.get("/v1/sessions/cap_nope").status_code == 404
    assert studio.put("/v1/sessions/cap_nope/chunks/0", content=b"x").status_code == 404
    assert studio.get("/v1/reels/reel_nope").status_code == 404
    session_id = studio.post("/v1/sessions", json={}).json()["id"]
    assert studio.post(f"/v1/sessions/{session_id}/finalize").status_code == 409
    assert studio.put(f"/v1/sessions/{session_id}/chunks/0", content=b"").status_code == 400
    # A finalized capture rejects late chunks instead of corrupting the source.
    session_id = upload_capture(studio, source)
    late = studio.put(f"/v1/sessions/{session_id}/chunks/9", content=b"late")
    assert late.status_code == 409


def test_chunk_checksum_is_enforced(studio: TestClient) -> None:
    session_id = studio.post("/v1/sessions", json={}).json()["id"]
    bad = studio.put(
        f"/v1/sessions/{session_id}/chunks/0",
        content=b"payload",
        headers={"X-Chunk-Sha256": "0" * 64},
    )
    assert bad.status_code == 400
    good = studio.put(
        f"/v1/sessions/{session_id}/chunks/0",
        content=b"payload",
        headers={
            "X-Chunk-Sha256": "239f59ed55e737c77147cf55ad0c1b030b6d7ee748a7426952f9b852d5a935e5"
        },
    )
    assert good.status_code == 200
    assert good.json()["received_seqs"] == [0]


def test_shared_token_gates_the_write_surface(tmp_path: Path) -> None:
    client = TestClient(
        create_studio_app(StudioSettings(data_dir=tmp_path / "tok", token="s3cret"))
    )
    assert client.post("/v1/sessions", json={}).status_code == 401
    allowed = client.post("/v1/sessions", json={}, headers={"X-Reel-Token": "s3cret"})
    assert allowed.status_code == 201
    assert client.get("/").status_code == 200  # UI stays reachable; the API is what is gated
