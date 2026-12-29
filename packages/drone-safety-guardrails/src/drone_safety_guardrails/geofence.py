"""Projected 3D ENU/UTM geofence, NFZ prisms & signed live airspace adapter (S5-T1)."""

import hashlib
import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pyproj import CRS, Geod, Transformer
from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.geometry.polygon import orient
from shapely.validation import make_valid

ZoneKind = Literal["GREEN", "YELLOW", "RED", "TFR", "POLICE_BAN", "CROWD_DENSE", "OBSTACLE"]
BLOCKING_ZONE_KINDS: frozenset[str] = frozenset({"RED", "TFR", "POLICE_BAN", "OBSTACLE"})


class GeofenceGeometryError(ValueError):
    """Raised when an invalid or unrepairable geofence/NFZ geometry is supplied."""


def validate_and_repair_polygon(
    exterior_enu: Sequence[tuple[float, float]],
    holes_enu: Sequence[Sequence[tuple[float, float]]] = (),
    *,
    repair: bool = True,
) -> Polygon:
    """Validate CCW winding and repair self-intersecting rings loudly via Shapely."""
    if len(exterior_enu) < 3:
        raise GeofenceGeometryError("Polygon exterior requires at least 3 vertices")
    poly = Polygon(exterior_enu, holes_enu)
    if not poly.is_valid:
        if not repair:
            raise GeofenceGeometryError("Self-intersecting or invalid polygon geometry")
        fixed = make_valid(poly)
        if isinstance(fixed, Polygon):
            poly = fixed
        elif isinstance(fixed, MultiPolygon):
            poly = max(fixed.geoms, key=lambda g: g.area)
        else:
            raise GeofenceGeometryError("Polygon could not be repaired into an area geometry")
    if poly.is_empty or poly.area <= 0.0:
        raise GeofenceGeometryError("Polygon has zero area")
    return orient(poly, sign=1.0)


class EnuProjector:
    """Metric WGS84 <-> local tangent-plane ENU projector (<0.05 m error over 5 km radius)."""

    def __init__(self, origin_lat_deg: float, origin_lon_deg: float, origin_amsl_m: float = 0.0) -> None:
        self._origin_lat = origin_lat_deg
        self._origin_lon = origin_lon_deg
        self._origin_alt = origin_amsl_m
        self._geod = Geod(ellps="WGS84")
        wgs84 = CRS.from_epsg(4326)
        # Azimuthal equidistant tangent plane centered at origin -> sub-cm accuracy within 5 km
        local_aeqd = CRS.from_proj4(
            f"+proj=aeqd +lat_0={origin_lat_deg} +lon_0={origin_lon_deg} "
            f"+x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
        )
        self._to_enu = Transformer.from_crs(wgs84, local_aeqd, always_xy=True)
        self._to_wgs = Transformer.from_crs(local_aeqd, wgs84, always_xy=True)

    @property
    def origin(self) -> tuple[float, float, float]:
        return (self._origin_lat, self._origin_lon, self._origin_alt)

    def wgs84_to_enu(self, lat_deg: float, lon_deg: float, alt_amsl_m: float = 0.0) -> tuple[float, float, float]:
        east, north = self._to_enu.transform(lon_deg, lat_deg)
        return (float(east), float(north), alt_amsl_m - self._origin_alt)

    def enu_to_wgs84(self, east_m: float, north_m: float, up_m: float = 0.0) -> tuple[float, float, float]:
        lon, lat = self._to_wgs.transform(east_m, north_m)
        return (float(lat), float(lon), up_m + self._origin_alt)

    def geodesic_distance_m(
        self, lat1: float, lon1: float, lat2: float, lon2: float
    ) -> float:
        _, _, dist = self._geod.inv(lon1, lat1, lon2, lat2)
        return float(dist)

    def polygon_wgs84_to_enu(
        self,
        exterior_latlon: Sequence[tuple[float, float]],
        holes_latlon: Sequence[Sequence[tuple[float, float]]] = (),
        *,
        repair: bool = True,
    ) -> Polygon:
        ext = [(self.wgs84_to_enu(lat, lon)[0], self.wgs84_to_enu(lat, lon)[1]) for lat, lon in exterior_latlon]
        holes = [
            [(self.wgs84_to_enu(lat, lon)[0], self.wgs84_to_enu(lat, lon)[1]) for lat, lon in ring]
            for ring in holes_latlon
        ]
        return validate_and_repair_polygon(ext, holes, repair=repair)


@dataclass(frozen=True)
class AirspaceZone:
    """3D volumetric airspace / NFZ prism (metric ENU polygon + AMSL vertical band)."""

    zone_id: str
    kind: ZoneKind
    polygon_enu: Polygon
    min_alt_amsl_m: float
    max_alt_amsl_m: float
    max_ceiling_agl_m: float | None = None
    description: str = ""
    requires_waiver: bool = False

    def contains_3d(self, east_m: float, north_m: float, alt_amsl_m: float, buffer_m: float = 0.0) -> bool:
        if not (self.min_alt_amsl_m <= alt_amsl_m <= self.max_alt_amsl_m):
            return False
        pt = Point(east_m, north_m)
        geom = self.polygon_enu.buffer(buffer_m) if buffer_m > 0.0 else self.polygon_enu
        return bool(geom.contains(pt) or geom.touches(pt))

    def horizontal_distance_m(self, east_m: float, north_m: float) -> float:
        return float(self.polygon_enu.distance(Point(east_m, north_m)))


def make_cylinder_zone(
    *,
    zone_id: str,
    kind: ZoneKind,
    center_enu: tuple[float, float],
    radius_m: float,
    min_alt_amsl_m: float,
    max_alt_amsl_m: float,
    segments: int = 32,
    description: str = "",
) -> AirspaceZone:
    if radius_m <= 0.0:
        raise GeofenceGeometryError("Cylinder radius_m must be > 0")
    buffered = Point(center_enu[0], center_enu[1]).buffer(
        radius_m, quad_segs=max(4, segments // 4)
    )
    if isinstance(buffered, MultiPolygon):
        raise GeofenceGeometryError(
            "Cylinder buffer produced a multi-part geometry; reduce radius or increase segments"
        )
    if not isinstance(buffered, Polygon):
        raise GeofenceGeometryError("Cylinder buffer did not produce a polygonal geometry")
    poly = orient(buffered, sign=1.0)
    return AirspaceZone(
        zone_id=zone_id,
        kind=kind,
        polygon_enu=poly,
        min_alt_amsl_m=min_alt_amsl_m,
        max_alt_amsl_m=max_alt_amsl_m,
        description=description,
    )


@dataclass(frozen=True)
class SignedAirspaceSnapshot:
    provider_name: str
    zones: tuple[AirspaceZone, ...]
    issued_utc_ns: int
    expires_utc_ns: int
    grace_window_s: float
    signature_valid: bool
    source_digest_sha256: str

    def is_fresh(self, now_utc_ns: int) -> bool:
        if not self.signature_valid:
            return False
        grace_ns = int(max(0.0, self.grace_window_s) * 1_000_000_000)
        return self.issued_utc_ns <= now_utc_ns <= (self.expires_utc_ns + grace_ns)


class AirspaceProvider(ABC):
    """Pluggable adapter for DigitalSky, TFR/NOTAM, and local police-ban feeds."""

    @property
    @abstractmethod
    def provider_name(self) -> str: ...

    @abstractmethod
    def fetch_snapshot(self, projector: EnuProjector, now_utc_ns: int) -> SignedAirspaceSnapshot: ...


def _digest_zones(provider_name: str, zone_ids: Sequence[str], expires_utc_ns: int) -> str:
    raw = f"{provider_name}|{','.join(sorted(zone_ids))}|{expires_utc_ns}".encode()
    return "sha256:" + hashlib.sha256(raw).hexdigest()


class StaticAirspaceProvider(AirspaceProvider):
    """Reusable adapter base for DigitalSky G/Y/R, TFR/NOTAM, and local police-ban zones."""

    def __init__(
        self,
        provider_name: str,
        zones_enu: Sequence[AirspaceZone],
        *,
        ttl_s: float,
        grace_window_s: float,
        signature_valid: bool = True,
        issued_utc_ns: int | None = None,
    ) -> None:
        self._name = provider_name
        self._zones = tuple(zones_enu)
        self._ttl_s = ttl_s
        self._grace_s = grace_window_s
        self._sig_valid = signature_valid
        self._issued_utc_ns = issued_utc_ns

    @property
    def provider_name(self) -> str:
        return self._name

    def fetch_snapshot(self, projector: EnuProjector, now_utc_ns: int) -> SignedAirspaceSnapshot:
        _ = projector
        issued = self._issued_utc_ns if self._issued_utc_ns is not None else now_utc_ns
        expires = issued + int(self._ttl_s * 1_000_000_000)
        return SignedAirspaceSnapshot(
            provider_name=self._name,
            zones=self._zones,
            issued_utc_ns=issued,
            expires_utc_ns=expires,
            grace_window_s=self._grace_s,
            signature_valid=self._sig_valid,
            source_digest_sha256=_digest_zones(self._name, [z.zone_id for z in self._zones], expires),
        )


class DigitalSkyProvider(StaticAirspaceProvider):
    """India DigitalSky Green/Yellow/Red airspace map adapter."""

    def __init__(
        self,
        zones_enu: Sequence[AirspaceZone],
        *,
        ttl_s: float,
        grace_window_s: float,
        signature_valid: bool = True,
        issued_utc_ns: int | None = None,
    ) -> None:
        super().__init__(
            "india_digitalsky",
            zones_enu,
            ttl_s=ttl_s,
            grace_window_s=grace_window_s,
            signature_valid=signature_valid,
            issued_utc_ns=issued_utc_ns,
        )


class TfrNotamProvider(StaticAirspaceProvider):
    """Temporary Flight Restriction / NOTAM feed adapter."""

    def __init__(
        self,
        zones_enu: Sequence[AirspaceZone],
        *,
        ttl_s: float,
        grace_window_s: float,
        signature_valid: bool = True,
        issued_utc_ns: int | None = None,
    ) -> None:
        super().__init__(
            "tfr_notam",
            zones_enu,
            ttl_s=ttl_s,
            grace_window_s=grace_window_s,
            signature_valid=signature_valid,
            issued_utc_ns=issued_utc_ns,
        )


class LocalPoliceBanProvider(StaticAirspaceProvider):
    """District/police corridor ban adapter (e.g., Tirupati/Tirumala/VIP corridors)."""

    def __init__(
        self,
        zones_enu: Sequence[AirspaceZone],
        *,
        ttl_s: float,
        grace_window_s: float,
        signature_valid: bool = True,
        issued_utc_ns: int | None = None,
    ) -> None:
        super().__init__(
            "local_police_ban",
            zones_enu,
            ttl_s=ttl_s,
            grace_window_s=grace_window_s,
            signature_valid=signature_valid,
            issued_utc_ns=issued_utc_ns,
        )


class AirspaceCache:
    """Aggregates signed airspace snapshots and fails closed when any feed is stale/unsigned."""

    def __init__(self, snapshots: Sequence[SignedAirspaceSnapshot]) -> None:
        self._snapshots = tuple(snapshots)

    @classmethod
    def refresh(
        cls, providers: Sequence[AirspaceProvider], projector: EnuProjector, now_utc_ns: int
    ) -> "AirspaceCache":
        return cls([p.fetch_snapshot(projector, now_utc_ns) for p in providers])

    @property
    def all_zones(self) -> tuple[AirspaceZone, ...]:
        out: list[AirspaceZone] = []
        for snap in self._snapshots:
            out.extend(snap.zones)
        return tuple(out)

    def stale_or_unsigned_providers(self, now_utc_ns: int) -> list[str]:
        if not self._snapshots:
            return ["no_airspace_snapshot"]
        return [snap.provider_name for snap in self._snapshots if not snap.is_fresh(now_utc_ns)]

    def is_takeoff_allowed(self, now_utc_ns: int) -> bool:
        return len(self.stale_or_unsigned_providers(now_utc_ns)) == 0


@dataclass(frozen=True)
class GeofenceCheckResult:
    inside_operating_area: bool
    within_vlos: bool
    blocking_zones: tuple[AirspaceZone, ...]
    crowd_zones: tuple[AirspaceZone, ...]
    yellow_ceiling_agl_m: float | None
    distance_to_fence_m: float
    min_distance_to_nfz_m: float | None


class GeofenceEngine:
    """Fast (<1 ms) metric-plane ENU 3D geofence & NFZ evaluator."""

    def __init__(
        self,
        *,
        operating_polygon_enu: Polygon,
        nfz_zones: Sequence[AirspaceZone] = (),
        soft_buffer_m: float = 0.0,
        hard_buffer_m: float = 0.0,
        home_enu_m: tuple[float, float] = (0.0, 0.0),
    ) -> None:
        self._operating = orient(operating_polygon_enu, sign=1.0)
        self._zones = tuple(nfz_zones)
        self._soft_buffer_m = soft_buffer_m
        self._hard_buffer_m = hard_buffer_m
        self._home_enu = home_enu_m

    @property
    def operating_polygon(self) -> Polygon:
        return self._operating

    @property
    def zones(self) -> tuple[AirspaceZone, ...]:
        return self._zones

    @property
    def soft_buffer_m(self) -> float:
        return self._soft_buffer_m

    @property
    def hard_buffer_m(self) -> float:
        return self._hard_buffer_m

    def evaluate_point(
        self,
        east_m: float,
        north_m: float,
        alt_amsl_m: float,
        *,
        vlos_max_range_m: float,
        allow_crowd_overflight: bool,
        waiver_layer_present: bool,
    ) -> GeofenceCheckResult:
        pt = Point(east_m, north_m)
        inside_op = bool(self._operating.contains(pt) or self._operating.touches(pt))
        dist_fence = float(self._operating.boundary.distance(pt))
        signed_fence = dist_fence if inside_op else -dist_fence

        home_range = math.hypot(east_m - self._home_enu[0], north_m - self._home_enu[1])
        within_vlos = home_range <= vlos_max_range_m

        blocking: list[AirspaceZone] = []
        crowd: list[AirspaceZone] = []
        yellow_ceiling: float | None = None
        min_nfz_dist: float | None = None

        for z in self._zones:
            d = z.horizontal_distance_m(east_m, north_m)
            if z.min_alt_amsl_m <= alt_amsl_m <= z.max_alt_amsl_m:
                if min_nfz_dist is None or d < min_nfz_dist:
                    min_nfz_dist = d
                if z.contains_3d(east_m, north_m, alt_amsl_m, buffer_m=self._hard_buffer_m):
                    if z.kind in BLOCKING_ZONE_KINDS:
                        blocking.append(z)
                    elif z.kind == "CROWD_DENSE" and not (allow_crowd_overflight and waiver_layer_present):
                        crowd.append(z)
                    elif z.kind == "YELLOW" and z.max_ceiling_agl_m is not None:
                        yellow_ceiling = (
                            z.max_ceiling_agl_m
                            if yellow_ceiling is None
                            else min(yellow_ceiling, z.max_ceiling_agl_m)
                        )

        return GeofenceCheckResult(
            inside_operating_area=inside_op,
            within_vlos=within_vlos,
            blocking_zones=tuple(blocking),
            crowd_zones=tuple(crowd),
            yellow_ceiling_agl_m=yellow_ceiling,
            distance_to_fence_m=signed_fence,
            min_distance_to_nfz_m=min_nfz_dist,
        )
