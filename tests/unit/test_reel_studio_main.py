"""The entrypoint's pre-flight: a busy port must explain itself, not raise EADDRINUSE."""

from __future__ import annotations

import socket

import pytest
from services.reel_studio import main as studio_main


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _listener(port: int) -> socket.socket:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", port))
    server.listen(1)
    return server


def test_wsl_kernels_are_recognised() -> None:
    assert studio_main._looks_like_wsl("Linux version 5.15.153.1-microsoft-standard-WSL2") is True
    assert studio_main._looks_like_wsl("Linux version 6.8.0-45-generic") is False


def test_a_free_port_is_reported_free() -> None:
    assert studio_main.is_port_open(_free_port()) is False


def test_a_listening_port_is_detected() -> None:
    port = _free_port()
    listener = _listener(port)
    try:
        assert studio_main.is_port_open(port) is True
    finally:
        listener.close()


def test_something_that_is_not_a_studio_is_not_mistaken_for_one() -> None:
    # Nothing listens on a free port: no healthz, so not a studio.
    assert studio_main.looks_like_a_studio(_free_port(), "http") is False


def test_busy_port_owned_by_a_studio_says_where_to_go(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Same scheme as requested: the running studio is the one this run would have started.
    monkeypatch.setattr(studio_main, "looks_like_a_studio", lambda port, scheme: scheme == "http")
    with pytest.raises(SystemExit) as exit_info:
        studio_main._explain_busy_port(8099, "http")
    assert exit_info.value.code == 0
    err = capsys.readouterr().err
    assert "already running on port 8099" in err
    assert "http://127.0.0.1:8099/" in err


def test_scheme_mismatch_is_named_as_the_phone_symptom(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A plain-HTTP studio on the port when HTTPS was asked for: the phone sees an empty response.
    monkeypatch.setattr(studio_main, "looks_like_a_studio", lambda port, scheme: scheme == "http")
    with pytest.raises(SystemExit) as exit_info:
        studio_main._explain_busy_port(8099, "https")
    assert exit_info.value.code == 1
    err = capsys.readouterr().err
    assert "plain-HTTP studio already holds port 8099" in err
    assert "ERR_EMPTY_RESPONSE" in err
    assert "pkill -f services.reel_studio.main" in err


def test_busy_port_owned_by_something_else_names_the_next_step(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        studio_main, "looks_like_a_studio", lambda port, scheme: False
    )  # nothing of ours
    with pytest.raises(SystemExit) as exit_info:
        studio_main._explain_busy_port(8099, "https")
    assert exit_info.value.code == 1
    err = capsys.readouterr().err
    assert "in use by another process" in err
    assert "ss -ltnp 'sport = :8099'" in err
    assert "REEL_STUDIO_PORT=8100" in err
