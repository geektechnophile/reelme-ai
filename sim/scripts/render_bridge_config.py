"""Render world-specific ros_gz_bridge.yaml substituting ${DRM_WORLD}."""

from __future__ import annotations

import argparse
from pathlib import Path

VALID_WORLDS = ("park", "alley", "beach", "obstacle_course")


def render_bridge_yaml(template_path: Path, world: str) -> str:
    if world not in VALID_WORLDS:
        raise ValueError(f"Unsupported world '{world}' (expected one of {VALID_WORLDS})")
    return template_path.read_text(encoding="utf-8").replace("${DRM_WORLD}", world)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--world", required=True, choices=VALID_WORLDS)
    parser.add_argument("--template", type=Path, default=Path("sim/configs/ros_gz_bridge.yaml"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_bridge_yaml(args.template, args.world), encoding="utf-8")
    print(f"[render_bridge_config] Wrote {args.out} for world={args.world}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
