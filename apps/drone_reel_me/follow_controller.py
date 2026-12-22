"""Pluggable, sport-ready, wind-decoupled 6-state Kalman follow-me controller (S4-T2)."""

import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from drone_contracts.common import DualTimestamp
from drone_contracts.enums import ActivityProfile, CommandSource, CoordinateFrame
from drone_contracts.telemetry import TelemetryFrame, VelocityCommand
from drone_fc_bridge.transforms import enu_to_ned, velocity_to_ned


@dataclass(frozen=True)
class TargetPose:
    """Provider-agnostic tracked target pose (sim GT, wearable beacon, or live vision)."""

    timestamp: DualTimestamp
    frame_id: CoordinateFrame
    x_m: float
    y_m: float
    z_m: float
    confidence: float
    source: str


class TargetPoseProvider(ABC):
    """Abstract target pose feed — decouples FollowController from /sim/subject_gt."""

    @property
    @abstractmethod
    def provider_name(self) -> str: ...

    @abstractmethod
    def get_pose_at(self, now_monotonic_ns: int) -> TargetPose | None: ...


class SimGroundTruthProvider(TargetPoseProvider):
    """Sprint 4 adapter over deterministic Sprint 2 human_actor WORLD_ENU samples."""

    def __init__(self, samples: Sequence[object]) -> None:
        self._samples = list(samples)
        self._idx = 0

    @property
    def provider_name(self) -> str:
        return "sim_ground_truth"

    def get_pose_at(self, now_monotonic_ns: int) -> TargetPose | None:
        if not self._samples:
            return None
        while self._idx + 1 < len(self._samples):
            nxt = self._samples[self._idx + 1]
            nxt_ts: DualTimestamp = nxt.timestamp  # type: ignore[attr-defined]
            if nxt_ts.monotonic_ns <= now_monotonic_ns:
                self._idx += 1
            else:
                break
        cur = self._samples[self._idx]
        return TargetPose(
            timestamp=cur.timestamp,  # type: ignore[attr-defined]
            frame_id=cur.frame_id,  # type: ignore[attr-defined]
            x_m=float(cur.x_m),  # type: ignore[attr-defined]
            y_m=float(cur.y_m),  # type: ignore[attr-defined]
            z_m=float(cur.z_m),  # type: ignore[attr-defined]
            confidence=1.0,
            source=self.provider_name,
        )


def _pose_to_ned(pose: TargetPose) -> tuple[float, float, float]:
    if pose.frame_id == CoordinateFrame.WORLD_NED:
        return (pose.x_m, pose.y_m, pose.z_m)
    if pose.frame_id == CoordinateFrame.WORLD_ENU:
        return enu_to_ned(pose.x_m, pose.y_m, pose.z_m)
    raise ValueError(f"Unsupported TargetPose world frame: {pose.frame_id.value}")


class ConstantVelocityKalmanFilter3D:
    """Decoupled 3-axis 6-state constant-velocity Kalman filter [n, e, d, vn, ve, vd] in WORLD_NED."""

    def __init__(self, process_noise_accel_mps2: float) -> None:
        self._q_accel = process_noise_accel_mps2
        self._initialized = False
        # State: [pos, vel] per axis (N, E, D)
        self._pos = [0.0, 0.0, 0.0]
        self._vel = [0.0, 0.0, 0.0]
        # 2x2 covariance per independent axis: [p_pp, p_pv, p_vv]
        self._cov = [[1.0, 0.0, 1.0], [1.0, 0.0, 1.0], [1.0, 0.0, 1.0]]

    @property
    def initialized(self) -> bool:
        return self._initialized

    @property
    def position_ned(self) -> tuple[float, float, float]:
        return (self._pos[0], self._pos[1], self._pos[2])

    @property
    def velocity_ned(self) -> tuple[float, float, float]:
        return (self._vel[0], self._vel[1], self._vel[2])

    def predict(self, dt_s: float) -> None:
        if not self._initialized or dt_s <= 0.0:
            return
        q_var = self._q_accel * self._q_accel
        dt2 = dt_s * dt_s
        dt3 = dt2 * dt_s
        dt4 = dt2 * dt2
        for ax in range(3):
            self._pos[ax] += self._vel[ax] * dt_s
            pp, pv, vv = self._cov[ax]
            self._cov[ax] = [
                pp + 2.0 * dt_s * pv + dt2 * vv + 0.25 * dt4 * q_var,
                pv + dt_s * vv + 0.5 * dt3 * q_var,
                vv + dt2 * q_var,
            ]

    def update(self, meas_ned: tuple[float, float, float], sigma_m: float) -> None:
        if not self._initialized:
            self._pos = [meas_ned[0], meas_ned[1], meas_ned[2]]
            self._vel = [0.0, 0.0, 0.0]
            var = max(1e-4, sigma_m * sigma_m)
            self._cov = [[var, 0.0, 4.0], [var, 0.0, 4.0], [var, 0.0, 4.0]]
            self._initialized = True
            return
        r = max(1e-4, sigma_m * sigma_m)
        for ax in range(3):
            pp, pv, vv = self._cov[ax]
            s = pp + r
            k_p = pp / s
            k_v = pv / s
            innov = meas_ned[ax] - self._pos[ax]
            self._pos[ax] += k_p * innov
            self._vel[ax] += k_v * innov
            self._cov[ax] = [
                (1.0 - k_p) * pp,
                (1.0 - k_p) * pv,
                max(1e-6, vv - k_v * pv),
            ]


@dataclass(frozen=True)
class FollowProfileConfig:
    """Explicit follow-me profile scalars loaded from DynamicConfigLoader (zero magic numbers)."""

    activity_profile: ActivityProfile
    max_ground_speed_mps: float
    max_air_speed_mps: float
    wind_reserve_mps: float
    max_vertical_speed_mps: float
    max_decel_mps2: float
    lookahead_m: float
    follow_standoff_ned_m: tuple[float, float, float]
    kp: float
    ki: float
    kd: float
    integral_clamp: float
    process_noise_accel_mps2: float
    measurement_sigma_m: float
    command_ttl_ms: int


@dataclass(frozen=True)
class FollowCommandResult:
    command: VelocityCommand
    estimated_target_ned_m: tuple[float, float, float]
    estimated_target_vel_ned_mps: tuple[float, float, float]
    desired_drone_ned_m: tuple[float, float, float]
    radial_error_m: float
    commanded_ground_speed_mps: float
    estimated_airspeed_mps: float
    wind_reserve_active: bool


def _clamp_vec2(x: float, y: float, limit: float) -> tuple[float, float]:
    mag = math.hypot(x, y)
    if mag <= limit or mag == 0.0:
        return (x, y)
    scale = limit / mag
    return (x * scale, y * scale)


class FollowController:
    """PD/PID + feedforward tracker with decoupled ground-speed cap & wind-holding margin."""

    def __init__(self, config: FollowProfileConfig, provider: TargetPoseProvider) -> None:
        self._cfg = config
        self._provider = provider
        self._kf = ConstantVelocityKalmanFilter3D(config.process_noise_accel_mps2)
        self._integral = [0.0, 0.0, 0.0]
        self._prev_err = [0.0, 0.0, 0.0]
        self._last_monotonic_ns: int | None = None
        self._seq = 0

    @property
    def profile(self) -> FollowProfileConfig:
        return self._cfg

    @property
    def kalman_filter(self) -> ConstantVelocityKalmanFilter3D:
        return self._kf

    def compute(
        self,
        *,
        drone_pos_ned_m: tuple[float, float, float],
        telemetry: TelemetryFrame,
        now_monotonic_ns: int,
        now_timestamp: DualTimestamp,
    ) -> FollowCommandResult | None:
        pose = self._provider.get_pose_at(now_monotonic_ns)
        if pose is None:
            return None

        dt_s = 0.0
        if self._last_monotonic_ns is not None and now_monotonic_ns > self._last_monotonic_ns:
            dt_s = (now_monotonic_ns - self._last_monotonic_ns) / 1_000_000_000.0
        self._last_monotonic_ns = now_monotonic_ns

        self._kf.predict(dt_s)
        meas_ned = _pose_to_ned(pose)
        sigma = self._cfg.measurement_sigma_m / max(0.1, pose.confidence)
        self._kf.update(meas_ned, sigma)

        tn, te, td = self._kf.position_ned
        tvn, tve, tvd = self._kf.velocity_ned
        sn, se, sd = self._cfg.follow_standoff_ned_m
        desired_ned = (tn + sn, te + se, td + sd)

        err = (
            desired_ned[0] - drone_pos_ned_m[0],
            desired_ned[1] - drone_pos_ned_m[1],
            desired_ned[2] - drone_pos_ned_m[2],
        )
        radial_err = math.hypot(err[0], err[1])

        vel_ned = velocity_to_ned(
            telemetry.vx_mps, telemetry.vy_mps, telemetry.vz_mps, telemetry.frame_id, telemetry.yaw_deg
        )
        _ = vel_ned  # validated frame conversion

        out_v = [0.0, 0.0, 0.0]
        feedforward = (tvn, tve, tvd)
        for ax in range(3):
            if dt_s > 0.0:
                self._integral[ax] = max(
                    -self._cfg.integral_clamp,
                    min(self._cfg.integral_clamp, self._integral[ax] + err[ax] * dt_s),
                )
                deriv = (err[ax] - self._prev_err[ax]) / dt_s
            else:
                deriv = 0.0
            self._prev_err[ax] = err[ax]
            out_v[ax] = (
                feedforward[ax]
                + self._cfg.kp * err[ax]
                + self._cfg.ki * self._integral[ax]
                + self._cfg.kd * deriv
            )

        # Braking clamp to active sensor lookahead (sport_action safety envelope)
        braking_cap = math.sqrt(2.0 * self._cfg.max_decel_mps2 * self._cfg.lookahead_m)
        ground_cap = min(self._cfg.max_ground_speed_mps, braking_cap)
        vn_g, ve_g = _clamp_vec2(out_v[0], out_v[1], ground_cap)

        # Decouple ground-speed follow cap from wind-compensation airspeed & return reserve
        wind_n, wind_e = telemetry.wind_est_vx_vy_mps if telemetry.wind_est_vx_vy_mps else (0.0, 0.0)
        follow_air_budget = max(0.0, self._cfg.max_air_speed_mps - self._cfg.wind_reserve_mps)
        air_n = vn_g - wind_n
        air_e = ve_g - wind_e
        air_mag = math.hypot(air_n, air_e)
        wind_reserve_active = False
        if air_mag > self._cfg.max_air_speed_mps:
            # Preserve airspeed hold/RTH reserve by scaling follow ground vector down first
            wind_reserve_active = True
            target_air_n, target_air_e = _clamp_vec2(air_n, air_e, max(follow_air_budget, abs(math.hypot(wind_n, wind_e))))
            vn_g = target_air_n + wind_n
            ve_g = target_air_e + wind_e
            vn_g, ve_g = _clamp_vec2(vn_g, ve_g, ground_cap)
            air_mag = math.hypot(vn_g - wind_n, ve_g - wind_e)
        elif math.hypot(wind_n, wind_e) >= self._cfg.wind_reserve_mps * 0.8:
            wind_reserve_active = True

        vd_g = max(-self._cfg.max_vertical_speed_mps, min(self._cfg.max_vertical_speed_mps, out_v[2]))
        self._seq += 1
        cmd = VelocityCommand(
            timestamp=now_timestamp,
            seq_num=self._seq,
            source=CommandSource.AUTO_FOLLOW,
            priority=5,
            frame_id=CoordinateFrame.WORLD_NED,
            vx_mps=vn_g,
            vy_mps=ve_g,
            vz_mps=vd_g,
            yaw_rate_dps=0.0,
            ttl_ms=self._cfg.command_ttl_ms,
        )
        return FollowCommandResult(
            command=cmd,
            estimated_target_ned_m=(tn, te, td),
            estimated_target_vel_ned_mps=(tvn, tve, tvd),
            desired_drone_ned_m=desired_ned,
            radial_error_m=radial_err,
            commanded_ground_speed_mps=math.hypot(vn_g, ve_g),
            estimated_airspeed_mps=air_mag,
            wind_reserve_active=wind_reserve_active,
        )
