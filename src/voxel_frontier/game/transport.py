"""수송 수단(광산 수레/나룻배), 원자적 회수 및 웨이포인트 순간이동 모듈.

Spec: spec.md §10, PROJECT.md §3 #12, §5.5
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any
import uuid

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.math_utils import camera_to_world_move, clamp, lerp, normalize_2d
from voxel_frontier.core.types import (
    ActionResult,
    GameMode,
    InputState,
    LOAD_RADIUS,
    PhysicsCue,
    StructureInstance,
    Vec3,
    WORLD_HEIGHT,
)
from voxel_frontier.data.catalog import tr
from voxel_frontier.game.entities import VehicleEntity
from voxel_frontier.world.chunk import WATER_SURFACE_OFFSET
from voxel_frontier.world.physics import (
    collides_aabb,
    compute_submersion,
    default_solid_query,
    is_in_water,
    sample_water_wave,
)

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import SimulationEngine


VEHICLE_RECLAIM_RANGE: float = 6.0
# SimulationEngine의 플레이어 충돌체 크기와 동일한 값(순환 import 방지용 상수)
_PLAYER_HALF_W: float = 0.31
_PLAYER_HEIGHT: float = 1.75
_MAX_VEHICLE_COORD: float = 1e7

# 광산 수레 관성·경사 파라미터
MINECART_ACCEL: float = 58.0          # m/s² 전동 레일 가속도
MINECART_CRUISE_MAX: float = 12.5     # m/s 평지 최고 속도
MINECART_SLOPE_MAX: float = 15.0      # m/s 내리막 가속 상한
MINECART_UPHILL_MAX: float = 9.5      # m/s 오르막 속도 상한
MINECART_SLOPE_BOOST: float = 14.0    # m/s² 내리막 중력 가속
MINECART_UPHILL_DRAG: float = 10.0    # m/s² 오르막 중력 저항
MINECART_COAST_DRAG: float = 3.2      # 1/s 무입력 관성 감속률

# 나룻배 관성·수면 저항 파라미터
ROWBOAT_ACCEL: float = 56.0           # m/s² 노 젓기 추력
ROWBOAT_MAX_SPEED: float = 10.5       # m/s 수면 최고 속도
ROWBOAT_ACTIVE_DRAG: float = 1.0      # 1/s 가속 중 수면 저항(선회 드리프트 유도)
ROWBOAT_COAST_DRAG: float = 2.8       # 1/s 무입력 수면 감속률


def _is_finite_real(v: object) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError, OverflowError):
        return False


def _finite_or(v: object, default: float = 0.0) -> float:
    if not _is_finite_real(v):
        return default
    return float(v)  # type: ignore[arg-type]


_MAX_STEP_DT: float = 0.25


def _clamp_dt(dt: object) -> float | None:
    if not _is_finite_real(dt):
        return None
    dt_f = float(dt)  # type: ignore[arg-type]
    if dt_f <= 0.0:
        return None
    return min(dt_f, _MAX_STEP_DT)


def _is_valid_vehicle_pos(pos: Vec3) -> bool:
    return (
        isinstance(pos, Vec3)
        and _is_finite_real(pos.x)
        and _is_finite_real(pos.y)
        and _is_finite_real(pos.z)
        and max(abs(float(pos.x)), abs(float(pos.y)), abs(float(pos.z))) <= _MAX_VEHICLE_COORD
    )


def _wrap_angle_deg(delta: float) -> float:
    return ((delta + 180.0) % 360.0) - 180.0


def _emit_cue(sim: SimulationEngine, cue: PhysicsCue) -> None:
    emit = getattr(sim, "emit_physics_cue", None)
    if callable(emit):
        emit(cue)


def _find_rail_y(sim: SimulationEngine, bx: int, by: int, bz: int) -> int | None:
    for dy in (0, 1, -1):
        st = sim.structures.get((bx, by + dy, bz))
        if st is not None and st.structure_type == "rail_track":
            return by + dy
    return None


def _is_chunk_loaded(world: object, x: float, z: float) -> bool:
    checker = getattr(world, "is_chunk_loaded_at", None)
    if callable(checker):
        return bool(checker(x, z))
    return True


def _find_water_y(sim: SimulationEngine, bx: int, cur_y: float, bz: int) -> int | None:
    wy = math.floor(cur_y - 0.1)
    is_water_fn = getattr(sim.world, "is_water_if_loaded", None) or sim.world.is_water
    if is_water_fn(bx, wy, bz):
        return wy
    if is_water_fn(bx, wy - 1, bz):
        return wy - 1
    return None


def _step_minecart(
    sim: SimulationEngine,
    veh: VehicleEntity,
    dt: float,
    wx: float,
    wz: float,
    has_input: bool,
) -> None:
    """광산 수레의 관성 가감속, 경사 가속/저항, 뱅크각 및 마찰 불꽃을 갱신한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None or not _is_valid_vehicle_pos(veh.pos):
        veh.vel_x = 0.0
        veh.vel_z = 0.0
        veh.speed = 0.0
        veh.pitch_deg = 0.0
        veh.roll_deg = 0.0
        veh.bob_offset = 0.0
        return
    dt = safe_dt

    vx = clamp(_finite_or(veh.vel_x, 0.0), -32.0, 32.0)
    vz = clamp(_finite_or(veh.vel_z, 0.0), -32.0, 32.0)
    old_yaw = _finite_or(veh.yaw, 0.0)

    cur_bx = math.floor(veh.pos.x)
    cur_by = math.floor(veh.pos.y + 0.2)
    cur_bz = math.floor(veh.pos.z)
    cur_rail_y = _find_rail_y(sim, cur_bx, cur_by, cur_bz)

    pre_speed = math.hypot(vx, vz)
    if pre_speed > 0.1:
        dir_x, dir_z = normalize_2d(vx, vz)
    elif has_input:
        dir_x, dir_z = normalize_2d(wx, wz)
    else:
        dir_x, dir_z = 0.0, 0.0

    slope_dy = 0
    if cur_rail_y is not None and (dir_x != 0.0 or dir_z != 0.0):
        step_x = int(round(dir_x))
        step_z = int(round(dir_z))
        if step_x == 0 and step_z == 0:
            if abs(dir_x) >= abs(dir_z):
                step_x = 1 if dir_x > 0.0 else -1
            else:
                step_z = 1 if dir_z > 0.0 else -1
        ahead_bx = cur_bx + step_x
        ahead_bz = cur_bz + step_z
        ahead_rail_y = _find_rail_y(sim, ahead_bx, cur_rail_y, ahead_bz)
        if ahead_rail_y is None and step_x != 0 and step_z != 0:
            if abs(dir_x) >= abs(dir_z):
                ahead_rail_y = _find_rail_y(sim, cur_bx + step_x, cur_rail_y, cur_bz)
            else:
                ahead_rail_y = _find_rail_y(sim, cur_bx, cur_rail_y, cur_bz + step_z)
        if ahead_rail_y is not None:
            slope_dy = ahead_rail_y - cur_rail_y

    braking = False
    if has_input:
        in_x, in_z = normalize_2d(wx, wz)
        in_dot = vx * in_x + vz * in_z
        if pre_speed > 5.0 and in_dot < -0.3 * pre_speed:
            braking = True
            accel = MINECART_ACCEL * 1.4
        else:
            accel = MINECART_ACCEL
        vx += wx * accel * dt
        vz += wz * accel * dt
        # 입력 방향에 수직한 잔여 속도를 감쇠해 레일 곡선 전환을 안정화한다
        if in_x != 0.0 or in_z != 0.0:
            par = vx * in_x + vz * in_z
            perp_x = vx - in_x * par
            perp_z = vz - in_z * par
            lat_decay = math.exp(-6.0 * dt)
            vx = in_x * par + perp_x * lat_decay
            vz = in_z * par + perp_z * lat_decay
    else:
        decay = math.exp(-MINECART_COAST_DRAG * dt)
        vx *= decay
        vz *= decay

    if pre_speed >= 0.1 or has_input:
        if slope_dy < 0:
            vx += dir_x * MINECART_SLOPE_BOOST * dt
            vz += dir_z * MINECART_SLOPE_BOOST * dt
        elif slope_dy > 0:
            proj = vx * dir_x + vz * dir_z
            if proj > 0.0:
                cut = min(proj, MINECART_UPHILL_DRAG * dt)
                vx -= dir_x * cut
                vz -= dir_z * cut

    cap = (
        MINECART_SLOPE_MAX
        if slope_dy < 0
        else (MINECART_UPHILL_MAX if slope_dy > 0 else MINECART_CRUISE_MAX)
    )
    spd = math.hypot(vx, vz)
    if spd > cap:
        scale = cap / spd
        vx *= scale
        vz *= scale
        spd = cap
    if not has_input and spd < 0.05 and slope_dy >= 0:
        vx = 0.0
        vz = 0.0
        spd = 0.0

    nx = veh.pos.x + vx * dt
    nz = veh.pos.z + vz * dt
    nbx, nbz = math.floor(nx), math.floor(nz)
    rail_y = _find_rail_y(sim, nbx, cur_by, nbz)
    if rail_y is not None and not _has_minecart_clearance(sim, nbx, rail_y, nbz):
        rail_y = None
    derail_stop = False
    if rail_y is not None:
        veh.pos.x = nx
        veh.pos.z = nz
        veh.pos.y = float(rail_y) + 0.1
    else:
        moved_sub = False
        axes = ("x", "z") if abs(vx) >= abs(vz) else ("z", "x")
        for axis in axes:
            if axis == "x" and abs(vx) > 1e-4:
                sbx, sbz = math.floor(nx), math.floor(veh.pos.z)
                sub_ry = _find_rail_y(sim, sbx, cur_by, sbz)
                if sub_ry is not None and _has_minecart_clearance(sim, sbx, sub_ry, sbz):
                    veh.pos.x = nx
                    veh.pos.y = float(sub_ry) + 0.1
                    vz = 0.0
                    rail_y = sub_ry
                    moved_sub = True
                    break
            elif axis == "z" and abs(vz) > 1e-4:
                sbx, sbz = math.floor(veh.pos.x), math.floor(nz)
                sub_ry = _find_rail_y(sim, sbx, cur_by, sbz)
                if sub_ry is not None and _has_minecart_clearance(sim, sbx, sub_ry, sbz):
                    veh.pos.z = nz
                    veh.pos.y = float(sub_ry) + 0.1
                    vx = 0.0
                    rail_y = sub_ry
                    moved_sub = True
                    break
        if not moved_sub:
            if spd > 4.0:
                derail_stop = True
            vx = 0.0
            vz = 0.0

    spd = math.hypot(vx, vz)
    if abs(vx) > abs(vz) * 1.5 and abs(wz) < 0.05 and spd > 0.2:
        veh.pos.z = lerp(veh.pos.z, math.floor(veh.pos.z) + 0.5, 1.0 - math.exp(-8.0 * dt))
    elif abs(vz) > abs(vx) * 1.5 and abs(wx) < 0.05 and spd > 0.2:
        veh.pos.x = lerp(veh.pos.x, math.floor(veh.pos.x) + 0.5, 1.0 - math.exp(-8.0 * dt))

    new_yaw = math.degrees(math.atan2(vx, vz)) if spd > 0.2 else old_yaw
    yaw_delta = _wrap_angle_deg(new_yaw - old_yaw)
    veh.yaw = new_yaw

    if rail_y is not None and cur_rail_y is not None and rail_y != cur_rail_y:
        eff_slope = rail_y - cur_rail_y
    else:
        eff_slope = slope_dy
    target_pitch = 26.0 if eff_slope > 0 else (-26.0 if eff_slope < 0 else 0.0)
    veh.pitch_deg = lerp(_finite_or(veh.pitch_deg, 0.0), target_pitch, 1.0 - math.exp(-12.0 * dt))
    target_roll = clamp(-yaw_delta / max(dt, 1e-3) * 0.06, -16.0, 16.0)
    veh.roll_deg = lerp(_finite_or(veh.roll_deg, 0.0), target_roll, 1.0 - math.exp(-10.0 * dt))
    veh.bob_offset = 0.0
    veh.vel_x = vx
    veh.vel_z = vz
    veh.speed = spd

    if braking or derail_stop or (pre_speed > 5.5 and abs(yaw_delta) > 12.0):
        _emit_cue(
            sim,
            PhysicsCue(
                kind="rail_spark",
                pos=Vec3(veh.pos.x, veh.pos.y + 0.05, veh.pos.z),
                normal=Vec3(0.0, 1.0, 0.0),
                vel=Vec3(-vx * 0.3, 2.2, -vz * 0.3),
                intensity=clamp(max(pre_speed, spd) / MINECART_CRUISE_MAX, 0.3, 1.0),
                material="metal",
                color_hex="#FBBF24",
            ),
        )


def _has_minecart_clearance(sim: SimulationEngine, bx: int, rail_y: int, bz: int) -> bool:
    """광산 수레가 진입할 철로 셀과 두부(rail_y+1) 공간에 고체 블록·차단 구조물이 없는지 검증한다."""
    is_solid = getattr(sim.world, "is_solid_if_loaded", sim.world.is_solid)
    blocked = sim._blocked_structure_cells()
    for check_y in (rail_y, rail_y + 1):
        if is_solid(bx, check_y, bz) or (bx, check_y, bz) in blocked:
            return False
    return True


def _has_rowboat_clearance(
    sim: SimulationEngine,
    bx: int,
    water_y: int,
    bz: int,
    *,
    loaded_only: bool = True,
) -> bool:
    """나룻배 수면 바로 위(water_y+1, water_y+2)에 고체 블록·차단 구조물이 없는지 검증한다."""
    is_solid = getattr(sim.world, "is_solid_if_loaded", sim.world.is_solid) if loaded_only else sim.world.is_solid
    blocked = sim._blocked_structure_cells()
    for check_y in (water_y + 1, water_y + 2):
        if is_solid(bx, check_y, bz) or (bx, check_y, bz) in blocked:
            return False
    return True


def _step_rowboat(
    sim: SimulationEngine,
    veh: VehicleEntity,
    dt: float,
    wx: float,
    wz: float,
    has_input: bool,
) -> None:
    """나룻배의 추력·수면 저항·선회 드리프트·파도 부력 및 물결 꼬리 단서를 갱신한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None or not _is_valid_vehicle_pos(veh.pos):
        veh.vel_x = 0.0
        veh.vel_z = 0.0
        veh.speed = 0.0
        veh.pitch_deg = 0.0
        veh.roll_deg = 0.0
        veh.bob_offset = 0.0
        return
    dt = safe_dt

    vx = clamp(_finite_or(veh.vel_x, 0.0), -32.0, 32.0)
    vz = clamp(_finite_or(veh.vel_z, 0.0), -32.0, 32.0)
    old_yaw = _finite_or(veh.yaw, 0.0)

    cur_bx = math.floor(veh.pos.x)
    cur_bz = math.floor(veh.pos.z)
    cur_water_y = _find_water_y(sim, cur_bx, veh.pos.y, cur_bz)
    if cur_water_y is None:
        veh.vel_x = 0.0
        veh.vel_z = 0.0
        veh.speed = 0.0
        veh.bob_offset = 0.0
        damp = 1.0 - math.exp(-10.0 * dt)
        veh.pitch_deg = lerp(_finite_or(veh.pitch_deg, 0.0), 0.0, damp)
        veh.roll_deg = lerp(_finite_or(veh.roll_deg, 0.0), 0.0, damp)
        return

    if has_input:
        vx += wx * ROWBOAT_ACCEL * dt
        vz += wz * ROWBOAT_ACCEL * dt
        drag = math.exp(-ROWBOAT_ACTIVE_DRAG * dt)
        vx *= drag
        vz *= drag
    else:
        drag = math.exp(-ROWBOAT_COAST_DRAG * dt)
        vx *= drag
        vz *= drag

    spd = math.hypot(vx, vz)
    if spd > ROWBOAT_MAX_SPEED:
        scale = ROWBOAT_MAX_SPEED / spd
        vx *= scale
        vz *= scale
        spd = ROWBOAT_MAX_SPEED
    if not has_input and spd < 0.04:
        vx = 0.0
        vz = 0.0
        spd = 0.0

    nx = veh.pos.x + vx * dt
    nz = veh.pos.z + vz * dt
    nbx, nbz = math.floor(nx), math.floor(nz)
    next_wy = _find_water_y(sim, nbx, veh.pos.y, nbz)
    if next_wy is not None and not _has_rowboat_clearance(sim, nbx, next_wy, nbz, loaded_only=True):
        next_wy = None
    active_wy = cur_water_y
    if next_wy is not None:
        veh.pos.x = nx
        veh.pos.z = nz
        active_wy = next_wy
    else:
        moved_sub = False
        axes = ("x", "z") if abs(vx) >= abs(vz) else ("z", "x")
        for axis in axes:
            if axis == "x" and abs(vx) > 1e-4:
                sbx, sbz = math.floor(nx), math.floor(veh.pos.z)
                sub_wy = _find_water_y(sim, sbx, veh.pos.y, sbz)
                if sub_wy is not None and _has_rowboat_clearance(sim, sbx, sub_wy, sbz, loaded_only=True):
                    veh.pos.x = nx
                    vz = 0.0
                    active_wy = sub_wy
                    moved_sub = True
                    break
            elif axis == "z" and abs(vz) > 1e-4:
                sbx, sbz = math.floor(veh.pos.x), math.floor(nz)
                sub_wy = _find_water_y(sim, sbx, veh.pos.y, sbz)
                if sub_wy is not None and _has_rowboat_clearance(sim, sbx, sub_wy, sbz, loaded_only=True):
                    veh.pos.z = nz
                    vx = 0.0
                    active_wy = sub_wy
                    moved_sub = True
                    break
        if not moved_sub:
            vx = 0.0
            vz = 0.0

    get_water_surf = getattr(sim.world, "get_water_surface_y_if_loaded", None) or sim.world.get_water_surface_y
    surf_y = get_water_surf(math.floor(veh.pos.x), active_wy, math.floor(veh.pos.z))
    if surf_y is None:
        surf_y = float(active_wy) + WATER_SURFACE_OFFSET
    play_t = _finite_or(getattr(sim, "play_seconds", 0.0), 0.0)
    wave_h, slope_x, slope_z = sample_water_wave(veh.pos.x, veh.pos.z, play_t)
    veh.bob_offset = wave_h
    target_y = surf_y + 0.02 + wave_h
    veh.pos.y = lerp(veh.pos.y, target_y, 1.0 - math.exp(-12.0 * dt))

    spd = math.hypot(vx, vz)
    if spd > 0.2:
        target_yaw = math.degrees(math.atan2(vx, vz))
        yaw_step = _wrap_angle_deg(target_yaw - old_yaw) * (1.0 - math.exp(-10.0 * dt))
        veh.yaw = (old_yaw + yaw_step) % 360.0
    else:
        yaw_step = 0.0

    yaw_rad = math.radians(veh.yaw)
    fx, fz = math.sin(yaw_rad), math.cos(yaw_rad)
    rx, rz = math.cos(yaw_rad), -math.sin(yaw_rad)
    fwd_slope = slope_x * fx + slope_z * fz
    lat_slope = slope_x * rx + slope_z * rz
    target_pitch = clamp(
        math.degrees(math.atan(fwd_slope)) * 3.0 - min(spd, ROWBOAT_MAX_SPEED) * 0.55,
        -18.0,
        18.0,
    )
    turn_bank = clamp(-yaw_step / max(dt, 1e-3) * 0.07, -15.0, 15.0)
    target_roll = clamp(turn_bank + math.degrees(math.atan(lat_slope)) * 3.0, -20.0, 20.0)
    damp_att = 1.0 - math.exp(-10.0 * dt)
    veh.pitch_deg = lerp(_finite_or(veh.pitch_deg, 0.0), target_pitch, damp_att)
    veh.roll_deg = lerp(_finite_or(veh.roll_deg, 0.0), target_roll, damp_att)
    veh.vel_x = vx
    veh.vel_z = vz
    veh.speed = spd

    t_now = math.fmod(max(0.0, play_t), 1024.0)
    t_prev = math.fmod(max(0.0, play_t - dt), 1024.0)
    if spd > 1.5 and int(t_prev * 8.0) != int(t_now * 8.0):
        _emit_cue(
            sim,
            PhysicsCue(
                kind="water_wake",
                pos=Vec3(veh.pos.x - fx * 0.6, veh.pos.y, veh.pos.z - fz * 0.6),
                normal=Vec3(0.0, 1.0, 0.0),
                vel=Vec3(-vx * 0.25, 0.4, -vz * 0.25),
                intensity=clamp(spd / ROWBOAT_MAX_SPEED, 0.2, 1.0),
                material="water",
                color_hex="#93C5FD",
                radius=0.45,
            ),
        )


def can_place_vehicle_at(
    sim: SimulationEngine,
    kind: str,
    target_pos: tuple[int, int, int] | None,
) -> bool:
    """지정 좌표에 광산 수레(철로 위) 또는 나룻배(수면 위)를 배치할 수 있는지 검증한다."""
    if target_pos is None or not sim._in_reach(target_pos):
        return False
    tx, ty, tz = target_pos
    if kind == "minecart":
        return any(
            (tx, ty + dy, tz) in sim.structures
            and sim.structures[(tx, ty + dy, tz)].structure_type == "rail_track"
            and _has_minecart_clearance(sim, tx, ty + dy, tz)
            for dy in (0, -1, 1)
        )
    if kind == "rowboat":
        if sim.world.is_water(tx, ty, tz):
            wy = ty
        elif sim.world.is_water(tx, ty - 1, tz):
            wy = ty - 1
        else:
            return False
        return _has_rowboat_clearance(sim, tx, wy, tz, loaded_only=False)
    return False


def try_place_vehicle(
    sim: SimulationEngine,
    kind: str,
    target_pos: tuple[int, int, int] | None,
    events: list[GameEvent],
) -> bool:
    """철로 위 광산 수레 또는 물 위 나룻배를 배치한다."""
    if target_pos is None or not sim._in_reach(target_pos):
        events.append(make_event(EventKind.TOAST, text=tr("toast.out_of_range")))
        return False
    tx, ty, tz = target_pos
    if kind == "minecart":
        rail_y = next(
            (
                ty + dy
                for dy in (0, -1, 1)
                if (tx, ty + dy, tz) in sim.structures
                and sim.structures[(tx, ty + dy, tz)].structure_type == "rail_track"
                and _has_minecart_clearance(sim, tx, ty + dy, tz)
            ),
            None,
        )
        if rail_y is None:
            events.append(make_event(EventKind.TOAST, text=tr("toast.vehicle_need_rail")))
            return False
        pos = Vec3(tx + 0.5, float(rail_y) + 0.1, tz + 0.5)
    else:
        if not can_place_vehicle_at(sim, kind, target_pos):
            events.append(make_event(EventKind.TOAST, text=tr("toast.vehicle_need_water")))
            return False
        wy = ty if sim.world.is_water(tx, ty, tz) else ty - 1
        pos = Vec3(tx + 0.5, float(wy) + 0.85, tz + 0.5)

    if not sim.inventory.consume_slot("hotbar", sim.player.active_hotbar, 1):
        return False
    vid = f"{kind}_{uuid.uuid4().hex[:6]}"
    sim.vehicles[vid] = VehicleEntity(vehicle_id=vid, kind=kind, pos=pos)
    events.append(make_event(EventKind.BLOCK_PLACED, x=tx, y=ty, z=tz, vehicle=kind))
    return True


def dismount_vehicle(sim: SimulationEngine, events: list[GameEvent]) -> bool:
    """탑승 중인 탈것에서 하차하고 VEHICLE_TOGGLE 이벤트를 발행한다."""
    p = sim.player
    vid = p.riding_vehicle_id
    if vid is None:
        return False
    p.riding_vehicle_id = None
    veh = sim.vehicles.get(vid)
    if veh is not None:
        events.append(make_event(EventKind.VEHICLE_TOGGLE, kind=veh.kind, mounted=False))
        events.append(make_event(EventKind.TOAST, text=tr("toast.vehicle_dismount")))
        return True
    return False


def nearest_reclaimable_vehicle(
    sim: SimulationEngine,
    max_dist: float = VEHICLE_RECLAIM_RANGE,
) -> str | None:
    """탑승 중이거나 회수 반경 내에서 가장 가까운 탈것 ID를 반환한다."""
    if isinstance(max_dist, bool) or not isinstance(max_dist, (int, float)):
        return None
    try:
        lim_f = float(max_dist)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(lim_f) or lim_f <= 0.0:
        return None
    p = sim.player
    if p.riding_vehicle_id is not None and p.riding_vehicle_id in sim.vehicles:
        return p.riding_vehicle_id
    lim = min(VEHICLE_RECLAIM_RANGE, lim_f)
    best_id: str | None = None
    best_dist = lim
    for veh in sim.vehicles.values():
        if not _is_valid_vehicle_pos(veh.pos):
            continue
        try:
            dist = math.hypot(veh.pos.x - p.pos.x, veh.pos.y - p.pos.y, veh.pos.z - p.pos.z)
        except (TypeError, ValueError, OverflowError):
            continue
        if dist <= best_dist:
            best_dist = dist
            best_id = veh.vehicle_id
    return best_id


def reclaim_vehicle(
    sim: SimulationEngine,
    vehicle_id: str,
    events: list[GameEvent] | None = None,
) -> ActionResult:
    """배치된 탈것을 인벤토리로 원자적으로 회수한다(가득 찬 경우 엔티티 보존)."""
    veh = sim.vehicles.get(vehicle_id)
    if veh is None:
        return ActionResult(False, "toast.out_of_range")
    p = sim.player
    if p.riding_vehicle_id != vehicle_id:
        try:
            dist = math.hypot(veh.pos.x - p.pos.x, veh.pos.y - p.pos.y, veh.pos.z - p.pos.z)
        except (TypeError, ValueError, OverflowError):
            return ActionResult(False, "toast.out_of_range")
        if not (dist <= VEHICLE_RECLAIM_RANGE):
            return ActionResult(False, "toast.out_of_range")

    # 수량 1 추가는 완전 성공(0) 또는 완전 실패(1)이므로 회수 전 공간 검사로 원자성 보장
    leftover = sim.inventory.add_item(veh.kind, 1)
    if leftover > 0:
        return ActionResult(False, "toast.inv_full")

    sim.vehicles.pop(vehicle_id, None)
    if p.riding_vehicle_id == vehicle_id:
        p.riding_vehicle_id = None
        p.vel = Vec3(0.0, 0.0, 0.0)

    ev = make_event(EventKind.VEHICLE_RECLAIMED, vehicle_type=veh.kind, pos=veh.pos.to_list())
    if events is not None:
        events.append(ev)
    else:
        sim._pending_events.append(ev)
    return ActionResult(True, data={"vehicle_id": vehicle_id, "vehicle_type": veh.kind})


def update_vehicle_riding(
    sim: SimulationEngine,
    dt: float,
    inp: InputState,
    events: list[GameEvent],
) -> None:
    """광산 수레·나룻배 탑승 관성 이동, 경사/파도 물리 및 플레이어 좌석 동기화를 갱신한다."""
    del events
    p = sim.player
    veh = sim.vehicles.get(p.riding_vehicle_id or "")
    if veh is None or not _is_valid_vehicle_pos(veh.pos):
        if veh is not None:
            veh.vel_x = 0.0
            veh.vel_z = 0.0
            veh.speed = 0.0
            veh.pitch_deg = 0.0
            veh.roll_deg = 0.0
            veh.bob_offset = 0.0
        p.riding_vehicle_id = None
        p.in_water = False
        p.swim_submersion = 0.0
        p.dash_timer = 0.0
        p.dash_dir_x = 0.0
        p.dash_dir_z = 0.0
        return
    safe_dt = _clamp_dt(dt)
    if safe_dt is not None:
        fwd = clamp(_finite_or(inp.move_forward, 0.0), -1.0, 1.0)
        rgt = clamp(_finite_or(inp.move_right, 0.0), -1.0, 1.0)
        yaw_deg = _finite_or(inp.camera_yaw_deg, 45.0)
        wx, wz = camera_to_world_move(fwd, rgt, yaw_deg)
        has_input = abs(wx) > 0.05 or abs(wz) > 0.05
        if veh.kind == "minecart":
            _step_minecart(sim, veh, safe_dt, wx, wz, has_input=has_input)
        else:
            _step_rowboat(sim, veh, safe_dt, wx, wz, has_input=has_input)
    if not _is_valid_vehicle_pos(veh.pos):
        p.riding_vehicle_id = None
        p.in_water = False
        p.swim_submersion = 0.0
        p.dash_timer = 0.0
        p.dash_dir_x = 0.0
        p.dash_dir_z = 0.0
        return
    p.pos = Vec3(veh.pos.x, veh.pos.y + 0.35, veh.pos.z)
    p.vel = Vec3(0.0, 0.0, 0.0)
    p.on_ground = True
    p.was_on_ground = True
    p.air_time = 0.0
    p.in_water = False
    p.swim_submersion = 0.0
    p.dash_timer = 0.0
    p.dash_dir_x = 0.0
    p.dash_dir_z = 0.0
    p.impulse_x = 0.0
    p.impulse_z = 0.0
    if hasattr(sim, "_move_vel_x"):
        sim._move_vel_x = 0.0
        sim._move_vel_z = 0.0


def update_vehicles(sim: SimulationEngine, dt: float) -> None:
    """무인 광산 수레·나룻배의 잔여 관성 감속 및 수면 파도 출렁임을 갱신한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None:
        return
    riding_id = sim.player.riding_vehicle_id
    for veh in list(sim.vehicles.values()):
        if veh.vehicle_id == riding_id:
            continue
        if _is_valid_vehicle_pos(veh.pos) and not _is_chunk_loaded(sim.world, veh.pos.x, veh.pos.z):
            continue
        if veh.kind == "minecart":
            _step_minecart(sim, veh, safe_dt, 0.0, 0.0, has_input=False)
        else:
            _step_rowboat(sim, veh, safe_dt, 0.0, 0.0, has_input=False)


def list_waypoints(sim: SimulationEngine) -> list[StructureInstance]:
    """설치된 모든 웨이포인트 석상 목록을 반환한다."""
    return [
        st for st in sim.structures.values()
        if st.structure_type == "waypoint_obelisk"
    ]


def _teleport_player_to(
    sim: SimulationEngine,
    target_x: int,
    target_y: int,
    target_z: int,
    events: list[GameEvent],
    *,
    toast_text: str,
    extra_payload: dict[str, Any] | None = None,
    prefer_center: bool = False,
) -> Vec3:
    """목적지 청크를 선로드하고 AABB 충돌 자유 착지 지점을 찾아 플레이어를 순간이동시킨다."""
    origin = sim.player.pos.to_list()
    if sim.player.riding_vehicle_id is not None:
        veh = sim.vehicles.get(sim.player.riding_vehicle_id)
        if veh is not None:
            veh.vel_x = 0.0
            veh.vel_z = 0.0
            veh.speed = 0.0
            events.append(make_event(EventKind.VEHICLE_TOGGLE, kind=veh.kind, mounted=False))
        sim.player.riding_vehicle_id = None
    sim.player.dash_inv_timer = 0.0
    sim.player.mining_target = None
    sim.player.mining_progress = 0.0
    sim.player.mining_needed = 0.0
    sim.fishing.reset()

    # 착지 충돌 검사(ensure_chunk 호출) 이전에 목적지 청크를 먼저 로드해 랜드마크 생성 누락 방지
    added_pre, _ = sim.world.update_loaded_chunks(target_x + 0.5, target_z + 0.5, load_radius=LOAD_RADIUS)
    if added_pre:
        sim._populate_chunk_landmarks(added_pre, events)

    blocked = sim._blocked_structure_cells()
    is_solid = default_solid_query(sim.world, blocked)
    landing: Vec3 | None = None
    offsets = (
        ((0.0, 0.0), (0.0, 1.5), (0.0, -1.5), (1.5, 0.0), (-1.5, 0.0))
        if prefer_center
        else ((0.0, 1.5), (0.0, -1.5), (1.5, 0.0), (-1.5, 0.0))
    )
    for ox, oz in offsets:
        cand = Vec3(target_x + 0.5 + ox, float(target_y) + 0.05, target_z + 0.5 + oz)
        if not collides_aabb(cand, _PLAYER_HALF_W, _PLAYER_HEIGHT, is_solid):
            landing = cand
            break
    if landing is None:
        for y in range(target_y + 1, WORLD_HEIGHT):
            cand = Vec3(target_x + 0.5, float(y) + 0.05, target_z + 0.5)
            if not collides_aabb(cand, _PLAYER_HALF_W, _PLAYER_HEIGHT, is_solid):
                landing = cand
                break
    if landing is None:
        landing = Vec3(target_x + 0.5, float(WORLD_HEIGHT) + 0.05, target_z + 0.5)

    sim.player.pos = landing
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    reset_kin = getattr(sim, "_reset_player_kinematics", None)
    if callable(reset_kin):
        reset_kin()
    else:
        sim.player.impulse_x = 0.0
        sim.player.impulse_z = 0.0
        sim.player.jump_buffer_timer = 0.0
        sim.player.air_time = 0.0
        sim.player.last_land_speed = 0.0
        sim.player.land_impact = 0.0
        sim.player.step_distance = 0.0
        sim.player.was_on_ground = True
        sim.player.in_water = False
        sim.player.swim_submersion = 0.0
        sim.player.dash_timer = 0.0
        sim.player.dash_dir_x = 0.0
        sim.player.dash_dir_z = 0.0
        if hasattr(sim, "_move_vel_x"):
            sim._move_vel_x = 0.0
            sim._move_vel_z = 0.0
    added, _ = sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z, load_radius=LOAD_RADIUS)
    if added:
        sim._populate_chunk_landmarks(added, events)
    submersion, _ = compute_submersion(sim.player.pos, _PLAYER_HEIGHT, sim.world)
    sim.player.swim_submersion = submersion
    sim.player.in_water = (submersion > 0.08) or is_in_water(sim.player.pos, _PLAYER_HEIGHT, sim.world)
    sim.mode = GameMode.PLAYING
    if hasattr(sim, "active_settlement_id"):
        sim.active_settlement_id = None
    payload: dict[str, Any] = {"origin": origin, "target": sim.player.pos.to_list()}
    if extra_payload:
        payload.update(extra_payload)
    events.append(make_event(EventKind.TELEPORT, **payload))
    if toast_text:
        events.append(make_event(EventKind.TOAST, text=toast_text))
    return landing


def teleport_to_waypoint(sim: SimulationEngine, struct_id: str) -> tuple[ActionResult, list[GameEvent]]:
    """안전한 착지 지점을 찾아 웨이포인트 석상으로 순간이동한다."""
    events: list[GameEvent] = []
    if sim.mode not in (GameMode.PLAYING, GameMode.WAYPOINT):
        return ActionResult(False, "toast.out_of_range"), events
    if not _is_finite_real(sim.player.hp) or float(sim.player.hp) <= 0.0:
        return ActionResult(False, "toast.out_of_range"), events
    target = next((st for st in list_waypoints(sim) if st.struct_id == struct_id), None)
    if target is None:
        return ActionResult(False, "toast.out_of_range"), events
    if not (
        _is_finite_real(target.x)
        and _is_finite_real(target.y)
        and _is_finite_real(target.z)
        and max(abs(float(target.x)), abs(float(target.y)), abs(float(target.z))) <= _MAX_VEHICLE_COORD
    ):
        return ActionResult(False, "toast.out_of_range"), events
    _teleport_player_to(
        sim,
        int(target.x),
        int(target.y),
        int(target.z),
        events,
        toast_text=tr("toast.teleport_done"),
        prefer_center=False,
    )
    return ActionResult(True), events
