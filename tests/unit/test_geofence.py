"""Geodesic projection, 3D NFZ prism & signed live airspace adapter tests (S5-T1)."""

import math
import time

import pytest
from pyproj import Geod

from drone_safety_guardrails import (
    AirspaceCache,
    AirspaceZone,
    DigitalSkyProvider,
    EnuProjector,
    GeofenceEngine,
    GeofenceGeometryError,
    LocalPoliceBanProvider,
    TfrNotamProvider,
    make_cylinder_zone,
    validate_and_repair_polygon,
)


def test_enu_projection_geodesic_accuracy_under_0_05m_over_5km() -> None:
    lat0, lon0 = 13.6288, 79.4192  # Tirupati anchor
    proj = EnuProjector(lat0, lon0, origin_amsl_m=160.0)
    assert proj.origin == (lat0, lon0, 160.0)

    geod = Geod(ellps="WGS84")
    for az in (0.0, 45.0, 90.0, 135.0, 217.0, 315.0):
        lon2, lat2, _ = geod.fwd(lon0, lat0, az, 5000.0)
        e, n, u = proj.wgs84_to_enu(lat2, lon2, 185.0)
        err = abs(math.hypot(e, n) - 5000.0)
        assert err < 0.05, f"Azimuth {az} radial error {err:.5f} m exceeded 0.05 m"
        assert u == pytest.approx(25.0)
        rlat, rlon, ralt = proj.enu_to_wgs84(e, n, u)
        assert rlat == pytest.approx(lat2, abs=1e-7)
        assert rlon == pytest.approx(lon2, abs=1e-7)
        assert ralt == pytest.approx(185.0, abs=1e-6)
        assert proj.geodesic_distance_m(lat0, lon0, lat2, lon2) == pytest.approx(5000.0, abs=1e-3)


def test_polygon_winding_holes_self_intersection_repair_and_3d_latency() -> None:
    # Bowtie self-intersecting polygon repaired cleanly
    bowtie = [(0.0, 0.0), (10.0, 10.0), (10.0, 0.0), (0.0, 10.0)]
    with pytest.raises(GeofenceGeometryError):
        validate_and_repair_polygon(bowtie, repair=False)
    repaired = validate_and_repair_polygon(bowtie, repair=True)
    assert repaired.is_valid and repaired.area > 0.0

    with pytest.raises(GeofenceGeometryError):
        validate_and_repair_polygon([(0.0, 0.0), (1.0, 0.0)])
    with pytest.raises(GeofenceGeometryError):
        validate_and_repair_polygon([(0.0, 0.0), (1.0, 0.0), (2.0, 0.0)])

    # Concave polygon with a hole (donut) projected from WGS84
    proj = EnuProjector(13.6288, 79.4192, origin_amsl_m=160.0)
    ext_enu = [(-100.0, -100.0), (100.0, -100.0), (100.0, 100.0), (20.0, 100.0), (20.0, 20.0), (-20.0, 20.0), (-20.0, 100.0), (-100.0, 100.0)]
    hole_enu = [(-40.0, -40.0), (-20.0, -40.0), (-20.0, -20.0), (-40.0, -20.0)]
    ext_ll = [proj.enu_to_wgs84(x, y)[:2] for x, y in ext_enu]
    hole_ll = [[proj.enu_to_wgs84(x, y)[:2] for x, y in hole_enu]]
    op_poly = proj.polygon_wgs84_to_enu(ext_ll, hole_ll)
    assert op_poly.is_valid

    # Layered 3D NFZ cylinder (airport / heritage dome only from 180..250 m AMSL)
    cyl = make_cylinder_zone(
        zone_id="nfz_heritage_dome",
        kind="POLICE_BAN",
        center_enu=(50.0, 0.0),
        radius_m=15.0,
        min_alt_amsl_m=180.0,
        max_alt_amsl_m=250.0,
        description="Tirumala corridor restriction",
    )
    crowd = AirspaceZone(
        zone_id="crowd_plaza",
        kind="CROWD_DENSE",
        polygon_enu=validate_and_repair_polygon([(-80.0, -80.0), (-60.0, -80.0), (-60.0, -60.0), (-80.0, -60.0)]),
        min_alt_amsl_m=150.0,
        max_alt_amsl_m=260.0,
        requires_waiver=True,
    )
    with pytest.raises(GeofenceGeometryError):
        make_cylinder_zone(
            zone_id="bad", kind="RED", center_enu=(0.0, 0.0), radius_m=-1.0, min_alt_amsl_m=0.0, max_alt_amsl_m=10.0
        )

    engine = GeofenceEngine(
        operating_polygon_enu=op_poly,
        nfz_zones=(cyl, crowd),
        soft_buffer_m=5.0,
        hard_buffer_m=2.0,
        home_enu_m=(0.0, 0.0),
    )

    # Inside hole -> outside operating polygon!
    assert engine.evaluate_point(
        -30.0, -30.0, 175.0, vlos_max_range_m=300.0, allow_crowd_overflight=False, waiver_layer_present=False
    ).inside_operating_area is False

    # Below 3D NFZ altitude band -> NOT blocked!
    below = engine.evaluate_point(
        50.0, 0.0, 170.0, vlos_max_range_m=300.0, allow_crowd_overflight=False, waiver_layer_present=False
    )
    assert len(below.blocking_zones) == 0

    # Inside 3D NFZ altitude band -> BLOCKED in <1 ms!
    t0 = time.perf_counter_ns()
    for _ in range(100):
        hit = engine.evaluate_point(
            50.0, 0.0, 200.0, vlos_max_range_m=300.0, allow_crowd_overflight=False, waiver_layer_present=False
        )
    avg_ms = ((time.perf_counter_ns() - t0) / 100.0) / 1_000_000.0
    assert len(hit.blocking_zones) == 1 and hit.blocking_zones[0].zone_id == "nfz_heritage_dome"
    assert avg_ms < 1.0

    # CROWD_DENSE blocked unless waiver + allow_crowd_overflight both true
    c_no = engine.evaluate_point(
        -70.0, -70.0, 175.0, vlos_max_range_m=300.0, allow_crowd_overflight=False, waiver_layer_present=False
    )
    assert len(c_no.crowd_zones) == 1
    c_yes = engine.evaluate_point(
        -70.0, -70.0, 175.0, vlos_max_range_m=300.0, allow_crowd_overflight=True, waiver_layer_present=True
    )
    assert len(c_yes.crowd_zones) == 0

    # VLOS check
    far = engine.evaluate_point(
        50.0, 0.0, 170.0, vlos_max_range_m=20.0, allow_crowd_overflight=False, waiver_layer_present=False
    )
    assert far.within_vlos is False


def test_airspace_providers_signed_ttl_grace_and_fail_closed() -> None:
    proj = EnuProjector(13.6288, 79.4192, origin_amsl_m=160.0)
    now = 1_800_000_000_000_000_000
    red = make_cylinder_zone(
        zone_id="ds_red_airport", kind="RED", center_enu=(400.0, 400.0), radius_m=100.0, min_alt_amsl_m=0.0, max_alt_amsl_m=500.0
    )
    tfr = make_cylinder_zone(
        zone_id="tfr_vip", kind="TFR", center_enu=(-400.0, 400.0), radius_m=50.0, min_alt_amsl_m=0.0, max_alt_amsl_m=500.0
    )
    ban = make_cylinder_zone(
        zone_id="tirupati_ban", kind="POLICE_BAN", center_enu=(0.0, 500.0), radius_m=60.0, min_alt_amsl_m=0.0, max_alt_amsl_m=500.0
    )

    cache = AirspaceCache.refresh(
        [
            DigitalSkyProvider([red], ttl_s=60.0, grace_window_s=30.0),
            TfrNotamProvider([tfr], ttl_s=60.0, grace_window_s=30.0),
            LocalPoliceBanProvider([ban], ttl_s=60.0, grace_window_s=30.0),
        ],
        proj,
        now,
    )
    assert len(cache.all_zones) == 3
    assert cache.is_takeoff_allowed(now + 80_000_000_000) is True  # inside grace window
    assert cache.is_takeoff_allowed(now + 100_000_000_000) is False  # expired beyond grace -> fail closed!

    # Unsigned feed fails closed immediately
    bad_cache = AirspaceCache.refresh(
        [DigitalSkyProvider([red], ttl_s=600.0, grace_window_s=60.0, signature_valid=False)],
        proj,
        now,
    )
    assert bad_cache.is_takeoff_allowed(now) is False
    assert bad_cache.stale_or_unsigned_providers(now) == ["india_digitalsky"]

    # Empty cache fails closed
    assert AirspaceCache([]).is_takeoff_allowed(now) is False
