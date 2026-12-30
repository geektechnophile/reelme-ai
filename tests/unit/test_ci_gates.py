"""Tests for S1-T1 & S1-T6 CI gates (import boundaries, zero hard-coding, protocol compat)."""

import json
from pathlib import Path

from check_import_boundaries import check_file as check_imports
from check_import_boundaries import scan_repo as scan_imports
from check_protocol_compat import check_compat
from check_zero_hardcoding import check_file as check_literals
from check_zero_hardcoding import scan_repo as scan_literals
from codegen_contracts import main as codegen_main


def test_repo_passes_boundaries_and_zero_hardcoding() -> None:
    root = Path.cwd()
    assert scan_imports(root) == []
    assert scan_literals(root) == []


def test_import_boundary_catches_violations(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text("import torch\nfrom apps.operator_pwa import x\nfrom foo._private import bar\n", encoding="utf-8")
    errs = check_imports(bad, "drone-control-arbiter")
    assert len(errs) == 3


def test_zero_hardcoding_catches_violations(tmp_path: Path) -> None:
    bad = tmp_path / "bad_cfg.py"
    bad.write_text(
        'MAX_SPEED_MPS = 5.0\nENDPOINT = "https://api.example.com/v1"\nMODEL = "gemini-2.5-pro"\nKEY = "sk-1234567890abcdefgh"\n',
        encoding="utf-8",
    )
    errs = check_literals(bad)
    assert len(errs) == 4


def test_codegen_check_and_compat_gate(tmp_path: Path) -> None:
    assert codegen_main(["--check"]) == 0
    assert check_compat() == []

    # Simulate breaking field removal against baseline manifest
    fake_dir = tmp_path / "schemas"
    fake_dir.mkdir()
    (fake_dir / "TelemetryFrame.schema.json").write_text(
        json.dumps({"type": "object", "properties": {"schema_version": {"type": "string"}}}),
        encoding="utf-8",
    )
    (fake_dir / "manifest.json").write_text(
        json.dumps({"required_fields": {"TelemetryFrame": ["schema_version", "armed"]}}),
        encoding="utf-8",
    )
    errs = check_compat(fake_dir)
    assert any("removed fields" in e for e in errs)


def test_rls_and_iac_gates_pass() -> None:
    """Misalignments #3 (no IaC) and #14 (unverified RLS) are gated, not documented."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "infra" / "ci"))
    import check_iac
    import check_rls_coverage

    assert check_rls_coverage.problems() == []
    assert check_iac.problems() == []
