"""Static & reference validation tests for Sprint 2 digital-twin assets (S2-T1..S2-T4)."""

import importlib.util
import itertools
import math
import random
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from drone_contracts import ActionEventType, CoordinateFrame

ROOT = Path.cwd()
SIM = ROOT / "sim"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_compose_pinned_no_latest_and_scripts_valid() -> None:
    compose = yaml.safe_load((SIM / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    for req in ("px4_sitl", "gazebo", "ros_gz_bridge", "caddy_tls", "coturn"):
        assert req in services
        svc = services[req]
        assert ":latest" not in svc["image"], f"{req} uses :latest!"
        assert "healthcheck" in svc, f"{req} missing healthcheck!"
    for vol in services["gazebo"]["volumes"]:
        assert vol.endswith(":ro"), f"gazebo volume not read-only: {vol}"

    for script in ("sim/scripts/launch_sim.sh", "sim/scripts/gen_local_tls.sh"):
        res = subprocess.run(["bash", "-n", script], capture_output=True, text=True, check=False)
        assert res.returncode == 0, res.stderr

    dry = subprocess.run(
        ["bash", "sim/scripts/launch_sim.sh", "--world", "park", "--profile", "sport_action", "--headless", "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry.returncode == 0, dry.stdout + dry.stderr


def test_all_sdf_files_parse_cleanly() -> None:
    sdfs = sorted(SIM.rglob("*.sdf"))
    assert len(sdfs) >= 6  # x500, human_actor, park, alley, beach, obstacle_course
    for sdf in sdfs:
        root = ET.parse(sdf).getroot()
        assert root.tag == "sdf"
        assert root.attrib.get("version") == "1.9"

    # Verify 4 worlds have matching metadata YAMLs + WGS84 anchors + required features
    for w in ("park", "alley", "beach", "obstacle_course"):
        meta = yaml.safe_load((SIM / "worlds" / f"{w}.meta.yaml").read_text(encoding="utf-8"))
        assert meta["frame_id"] == "WORLD_ENU"
        assert "wgs84_anchor" in meta
    obs_meta = yaml.safe_load((SIM / "worlds" / "obstacle_course.meta.yaml").read_text(encoding="utf-8"))
    assert any(z["zone_id"] == "forest_canopy" for z in obs_meta["gps_denied_zones"])
    assert obs_meta["default_lighting"] == "backlit_golden_hour"


def test_airframe_profiles_battery_sag_and_noise() -> None:
    bat_mod = _load_module("battery_and_noise", SIM / "models/x500_360cam/battery_and_noise.py")
    expected_profiles = ("nano_lite", "micro_under_2kg", "small_over_2kg", "sport_action")
    for p in expected_profiles:
        prof = bat_mod.load_airframe_profile(SIM / f"models/x500_360cam/profiles/{p}.yaml")
        assert prof["ip_rating"] == "IP54"
        assert prof["sensors"]["vio_enabled"] is True
        assert prof["sensors"]["beacon_rx_enabled"] is True
        cap = float(prof["battery"]["capacity_wh"])
        s0 = bat_mod.simulate_battery_step(prof, remaining_wh=cap * 0.5, load_current_a=2.0, dt_s=1.0, ambient_temp_c=30.0)
        s_climb = bat_mod.simulate_battery_step(prof, remaining_wh=cap * 0.5, load_current_a=35.0, dt_s=1.0, ambient_temp_c=30.0)
        assert s_climb.terminal_voltage_v < s0.terminal_voltage_v
        assert s_climb.temp_c > s0.temp_c
        noisy = bat_mod.apply_sensor_noise(prof, rng=random.Random(7))
        assert "hdop" in noisy and "beacon_rssi_dbm" in noisy

    sport = bat_mod.load_airframe_profile(SIM / "models/x500_360cam/profiles/sport_action.yaml")
    assert float(sport["max_follow_speed_mps"]) == 15.0
    nano = bat_mod.load_airframe_profile(SIM / "models/x500_360cam/profiles/nano_lite.yaml")
    assert float(nano["mass_kg"]) <= 0.25


def test_human_actor_10_trajectories_smooth_deterministic_and_5min() -> None:
    ctrl = _load_module("human_actor_controller", SIM / "models/human_actor/controller.py")
    catalog = ctrl.load_trajectories(SIM / "models/human_actor/trajectories.yaml")
    required = {
        "walk_loop",
        "sprint_and_stop",
        "sprint_bike_15mps",
        "jump_and_wave",
        "summit_stop_pose",
        "zigzag_trees",
        "occlusion_behind_pillar",
        "crowd_crossing_ambiguity",
        "couple_side_by_side",
        "forest_canopy_gps_denied",
    }
    assert required.issubset(set(catalog["trajectories"].keys()))

    # Verify 5+ minute smooth motion on walk_loop (no teleports) & replay determinism
    run_a = ctrl.generate_trajectory(catalog, "walk_loop", duration_s=310.0, seed=123)
    run_b = ctrl.generate_trajectory(catalog, "walk_loop", duration_s=310.0, seed=123)
    assert len(run_a) == 310 * 30
    assert run_a[0].frame_id == CoordinateFrame.WORLD_ENU
    assert run_a[500].beacon == run_b[500].beacon
    max_step_m = max(
        math.hypot(b.x_m - a.x_m, b.y_m - a.y_m)
        for a, b in itertools.pairwise(run_a)
    )
    assert max_step_m < 0.2  # smooth walking pace at 30 Hz

    # Verify 15 m/s athlete sprint + beacon dropout
    sprint = ctrl.generate_trajectory(catalog, "sprint_bike_15mps", duration_s=50.0, seed=1)
    assert sprint[-1].x_m > 700.0
    assert any(s.beacon is None for s in sprint if 40.0 <= s.t_s <= 44.0)

    # Verify ActionEvents & GPS-denied pocket & crowd ambiguity bystanders
    jw = ctrl.generate_trajectory(catalog, "jump_and_wave", duration_s=35.0, seed=1)
    assert any(e.event_type == ActionEventType.JUMP for s in jw for e in s.action_events)
    summit = ctrl.generate_trajectory(catalog, "summit_stop_pose", duration_s=25.0, seed=1)
    assert any(e.event_type == ActionEventType.SUMMIT_STOP for s in summit for e in s.action_events)
    crowd = ctrl.generate_trajectory(catalog, "crowd_crossing_ambiguity", duration_s=20.0, seed=1)
    assert len(crowd[0].bystanders) >= 2
    forest = ctrl.generate_trajectory(catalog, "forest_canopy_gps_denied", duration_s=35.0, seed=1)
    assert any(s.gps_denied for s in forest)
