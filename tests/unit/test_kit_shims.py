"""Every compatibility shim must be a re-export, not a fork (extraction invariant).

During the kit extraction each moved module left a shim behind so no in-repo import path broke.
A shim is only safe while it stays a *pure* re-export: the moment someone "just fixes something
quick" in a shim, the repo runs a fork of the kit's logic and the two silently diverge — the
exact failure the extraction was meant to remove.

These tests assert identity, not equality: ``shim.Symbol is kit.Symbol``. That catches a copied
class even when its behaviour currently matches, and it catches a shim that re-implements a
function with ``==``-equivalent output.
"""

from __future__ import annotations

import importlib

import pytest

# module -> symbols that MUST be the kit's objects
SHIM_CONTRACT: dict[str, tuple[str, tuple[str, ...]]] = {
    "video_360_stitcher.encoder": ("reliability_kit.media.encoders", ()),
    "video_360_stitcher.pipeline": ("reliability_kit.media.ffmpeg", ()),
    "video_360_stitcher.cubemap": ("reliability_kit.media.cubemap", ()),
    "privacy_compliance.detector": ("reliability_kit.media.detector", ()),
    "ai_reframe_engine.polish": ("reliability_kit.media.polish", ()),
    "mission_bundle_sdk.uploader": ("reliability_kit.storage.uploader", ()),
    "dynamic_config_loader.signing": ("reliability_kit.crypto.signing", ()),
}

# Shims that must expose the same *names* as the kit module they wrap.
MIRRORED_MODULES: dict[str, str] = {
    "video_360_stitcher.encoder": "reliability_kit.media.encoders",
    "video_360_stitcher.pipeline": "reliability_kit.media.ffmpeg",
    "video_360_stitcher.cubemap": "reliability_kit.media.cubemap",
    "privacy_compliance.detector": "reliability_kit.media.detector",
    "ai_reframe_engine.polish": "reliability_kit.media.polish",
    "mission_bundle_sdk.uploader": "reliability_kit.storage.uploader",
    "dynamic_config_loader.signing": "reliability_kit.crypto.signing",
    "drone_control_arbiter.ipc": "reliability_kit.ipc",
    "sim.netem": "reliability_kit.chaos.netem",
}


@pytest.mark.parametrize("shim_name", sorted(MIRRORED_MODULES))
def test_shim_reexports_the_kit_objects(shim_name: str) -> None:
    shim = importlib.import_module(shim_name)
    kit = importlib.import_module(MIRRORED_MODULES[shim_name])

    shared = [name for name in dir(kit) if not name.startswith("_") and hasattr(shim, name)]
    assert shared, f"{shim_name} exposes none of {MIRRORED_MODULES[shim_name]}'s public names"

    for name in shared:
        assert getattr(shim, name) is getattr(kit, name), (
            f"{shim_name}.{name} is not the kit object — the shim has forked the implementation"
        )


@pytest.mark.parametrize("shim_name", sorted(SHIM_CONTRACT))
def test_shim_declares_all_its_exports(shim_name: str) -> None:
    shim = importlib.import_module(shim_name)
    kit = importlib.import_module(SHIM_CONTRACT[shim_name][0])
    declared = getattr(shim, "__all__", None)
    assert declared, f"{shim_name} should declare __all__ so its surface is explicit"
    for name in declared:
        assert hasattr(kit, name), f"{shim_name}.__all__ advertises {name}, absent from {kit.__name__}"
        assert getattr(shim, name) is getattr(kit, name)


def test_shims_carry_no_business_logic() -> None:
    """A shim module should be imports plus __all__; nothing executable beyond that."""
    import ast
    import inspect

    for shim_name in MIRRORED_MODULES:
        module = importlib.import_module(shim_name)
        tree = ast.parse(inspect.getsource(module))
        offenders = [
            node
            for node in tree.body
            if isinstance(
                node,
                (
                    ast.FunctionDef,
                    ast.AsyncFunctionDef,
                    ast.ClassDef,
                    ast.If,
                    ast.For,
                    ast.While,
                    ast.Try,
                ),
            )
        ]
        assert not offenders, (
            f"{shim_name} defines executable code "
            f"({[type(node).__name__ for node in offenders]}) — fix it in the kit instead"
        )
