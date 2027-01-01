"""복셀 AABB 충돌 처리, 물 부력 판정 및 DDA 레이캐스트.

Spec: spec.md §10 물리/채집
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable

from voxel_frontier.core.types import BlockId, RaycastHit, Vec3, WORLD_HEIGHT
from voxel_frontier.data.catalog import BLOCKS
from voxel_frontier.world.chunk import WorldMap


SolidQuery = Callable[[int, int, int], bool]

_AABB_EPS: float = 1e-4
_FLUSH_EPS: float = 1e-3
_GROUND_PROBE_DIST: float = 0.04
_STEP_GROUND_PROBE_DIST: float = 0.08
_MAX_PHYSICS_COORD: float = 1e7
_MAX_AABB_DIM: float = 64.0
_MAX_RAYCAST_DIST: float = 1024.0
_MAX_SUBSTEPS: int = 64
_MIN_STEP_LIMIT: float = 0.05
_MAX_STEP_LIMIT: float = 0.50

# (amplitude, kx, kz, omega) — G3 GLSL 130 수면 셰이더와 동일 수식 공유
WATER_WAVE_PARAMS: tuple[tuple[float, float, float, float], ...] = (
    (0.045, 0.62, 0.36, 1.65),
    (0.028, -0.44, 0.78, 2.25),
)


@dataclass(frozen=True, slots=True)
class CollisionResult:
    """세부 축 분리 AABB 충돌 해석 결과."""

    on_ground: bool
    hit_x: bool = False
    hit_z: bool = False
    hit_ceiling: bool = False
    landed: bool = False
    land_speed: float = 0.0
    stepped_up: bool = False


def _is_finite_num(value: object) -> bool:
    t = type(value)
    if t is float:
        return math.isfinite(value)  # type: ignore[arg-type]
    if t is int and value.bit_length() <= 1000:  # type: ignore[attr-defined]
        return True
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _valid_aabb_args(pos: Vec3, half_w: float, height: float) -> bool:
    px, py, pz = pos.x, pos.y, pos.z
    if (
        type(px) is float
        and type(py) is float
        and type(pz) is float
        and type(half_w) is float
        and type(height) is float
    ):
        return (
            -_MAX_PHYSICS_COORD <= px <= _MAX_PHYSICS_COORD
            and -_MAX_PHYSICS_COORD <= py <= _MAX_PHYSICS_COORD
            and -_MAX_PHYSICS_COORD <= pz <= _MAX_PHYSICS_COORD
            and 0.0 <= half_w <= _MAX_AABB_DIM
            and 0.0 <= height <= _MAX_AABB_DIM
        )
    return (
        _is_finite_num(px)
        and _is_finite_num(py)
        and _is_finite_num(pz)
        and _is_finite_num(half_w)
        and _is_finite_num(height)
        and abs(px) <= _MAX_PHYSICS_COORD
        and abs(py) <= _MAX_PHYSICS_COORD
        and abs(pz) <= _MAX_PHYSICS_COORD
        and 0.0 <= half_w <= _MAX_AABB_DIM
        and 0.0 <= height <= _MAX_AABB_DIM
    )


def default_solid_query(world: WorldMap, blocked_structures: set[tuple[int, int, int]] | None = None) -> SolidQuery:
    def _is_solid(x: int, y: int, z: int) -> bool:
        if world.is_solid(x, y, z):
            return True
        if blocked_structures and (x, y, z) in blocked_structures:
            return True
        return False

    return _is_solid


def collides_aabb(
    pos: Vec3, half_w: float, height: float, is_solid: SolidQuery
) -> bool:
    if not _valid_aabb_args(pos, half_w, height):
        return True
    eps_xz = min(_AABB_EPS, half_w * 0.5) if half_w > 0.0 else 0.0
    eps_y = min(_AABB_EPS, height * 0.5) if height > 0.0 else 0.0
    x0 = math.floor(pos.x - half_w + eps_xz)
    x1 = math.floor(pos.x + half_w - eps_xz)
    y0 = math.floor(pos.y + eps_y)
    y1 = math.floor(pos.y + height - eps_y)
    z0 = math.floor(pos.z - half_w + eps_xz)
    z1 = math.floor(pos.z + half_w - eps_xz)

    for by in range(y0, y1 + 1):
        for bz in range(z0, z1 + 1):
            for bx in range(x0, x1 + 1):
                if is_solid(bx, by, bz):
                    return True
    return False


def _colliding_cells(
    pos: Vec3, half_w: float, height: float, is_solid: SolidQuery
) -> list[tuple[int, int, int]]:
    if not _valid_aabb_args(pos, half_w, height):
        return []
    eps_xz = min(_AABB_EPS, half_w * 0.5) if half_w > 0.0 else 0.0
    eps_y = min(_AABB_EPS, height * 0.5) if height > 0.0 else 0.0
    x0 = math.floor(pos.x - half_w + eps_xz)
    x1 = math.floor(pos.x + half_w - eps_xz)
    y0 = math.floor(pos.y + eps_y)
    y1 = math.floor(pos.y + height - eps_y)
    z0 = math.floor(pos.z - half_w + eps_xz)
    z1 = math.floor(pos.z + half_w - eps_xz)

    cells: list[tuple[int, int, int]] = []
    for by in range(y0, y1 + 1):
        for bz in range(z0, z1 + 1):
            for bx in range(x0, x1 + 1):
                if is_solid(bx, by, bz):
                    cells.append((bx, by, bz))
    return cells


def _try_step_up(
    pos: Vec3,
    vel: Vec3,
    next_x: float,
    next_z: float,
    half_width: float,
    height: float,
    is_solid: SolidQuery,
    step_query: SolidQuery | None,
    step_height: float,
    grounded_for_step: bool,
    blocking_cells: list[tuple[int, int, int]],
) -> bool:
    """step_query가 허용한 셀(wood_stairs 전용)에 대해서만 상향 단차 이동을 시도한다."""
    if (
        step_query is None
        or not grounded_for_step
        or not _is_finite_num(step_height)
        or step_height <= 0.0
        or not blocking_cells
    ):
        return False

    for bx, by, bz in blocking_cells:
        if not step_query(bx, by, bz):
            return False

    target_y = max(float(by + 1) for _, by, _ in blocking_cells)
    rise = target_y - pos.y
    if rise <= 0.0 or rise > step_height + 1e-6:
        return False

    if collides_aabb(Vec3(pos.x, target_y, pos.z), half_width, height, is_solid):
        return False
    if collides_aabb(Vec3(next_x, target_y, next_z), half_width, height, is_solid):
        return False

    pos.x = next_x
    pos.z = next_z
    pos.y = target_y
    if vel.y < 0.0:
        vel.y = 0.0
    return True


def move_and_collide_detailed(
    pos: Vec3,
    vel: Vec3,
    dt: float,
    half_width: float,
    height: float,
    is_solid: SolidQuery,
    *,
    was_on_ground: bool = False,
    step_query: SolidQuery | None = None,
    step_height: float = 1.05,
) -> CollisionResult:
    """서브스텝·선택적 계단 오르기·천장 밀착·착지 텔레메트리를 포함한 AABB 충돌 해석."""
    if not _valid_aabb_args(pos, half_width, height) or half_width <= 0.0 or height <= 0.0:
        return CollisionResult(on_ground=False)
    if not (_is_finite_num(vel.x) and _is_finite_num(vel.y) and _is_finite_num(vel.z) and _is_finite_num(dt)):
        return CollisionResult(on_ground=False)
    dt = float(dt)
    if dt < 0.0:
        return CollisionResult(on_ground=False)
    if dt == 0.0:
        on_ground = vel.y <= 0.0 and collides_aabb(
            Vec3(pos.x, pos.y - _GROUND_PROBE_DIST, pos.z), half_width, height, is_solid
        )
        return CollisionResult(on_ground=on_ground)

    raw_dx = float(vel.x) * dt
    raw_dy = float(vel.y) * dt
    raw_dz = float(vel.z) * dt
    if not (math.isfinite(raw_dx) and math.isfinite(raw_dy) and math.isfinite(raw_dz)):
        return CollisionResult(on_ground=False)
    if (
        abs(raw_dx) > _MAX_PHYSICS_COORD
        or abs(raw_dy) > _MAX_PHYSICS_COORD
        or abs(raw_dz) > _MAX_PHYSICS_COORD
        or abs(pos.x + raw_dx) > _MAX_PHYSICS_COORD
        or abs(pos.y + raw_dy) > _MAX_PHYSICS_COORD
        or abs(pos.z + raw_dz) > _MAX_PHYSICS_COORD
    ):
        return CollisionResult(on_ground=False)

    step_limit = max(_MIN_STEP_LIMIT, min(half_width, height * 0.5, _MAX_STEP_LIMIT))
    max_disp = max(abs(raw_dx), abs(raw_dy), abs(raw_dz))
    if max_disp <= step_limit:
        substeps = 1
        sub_dt = dt
    else:
        needed = math.ceil(max_disp / step_limit)
        if needed <= _MAX_SUBSTEPS:
            substeps = needed
            sub_dt = dt / substeps
        else:
            # 서브스텝 상한으로 과도한 연산을 방지하면서도 스텝당 최대 변위를 제한해 터널링을 막는다.
            substeps = _MAX_SUBSTEPS
            max_speed = max(abs(vel.x), abs(vel.y), abs(vel.z))
            sub_dt = step_limit / max_speed if max_speed > 0.0 else 0.0

    hit_x = False
    hit_z = False
    hit_ceiling = False
    landed = False
    land_speed = 0.0
    stepped_up = False
    step_on_ground = bool(was_on_ground)

    for _ in range(substeps):
        sub_hit_floor = False
        grounded_for_step = (
            vel.y <= 0.1
            and vel.y >= -3.0
            and (
                step_on_ground
                or collides_aabb(
                    Vec3(pos.x, pos.y - _STEP_GROUND_PROBE_DIST, pos.z),
                    half_width,
                    height,
                    is_solid,
                )
            )
        )

        # X 축
        if vel.x != 0.0:
            next_x = pos.x + vel.x * sub_dt
            cand_x = Vec3(next_x, pos.y, pos.z)
            if not collides_aabb(cand_x, half_width, height, is_solid):
                pos.x = next_x
            else:
                cells = _colliding_cells(cand_x, half_width, height, is_solid)
                if _try_step_up(
                    pos, vel, next_x, pos.z, half_width, height,
                    is_solid, step_query, step_height, grounded_for_step, cells,
                ):
                    stepped_up = True
                    grounded_for_step = True
                else:
                    if cells:
                        if vel.x > 0.0:
                            snap_x = float(min(bx for bx, _, _ in cells)) - half_width - _FLUSH_EPS
                            if pos.x < snap_x < next_x and not collides_aabb(
                                Vec3(snap_x, pos.y, pos.z), half_width, height, is_solid
                            ):
                                pos.x = snap_x
                        else:
                            snap_x = float(max(bx for bx, _, _ in cells) + 1) + half_width + _FLUSH_EPS
                            if next_x < snap_x < pos.x and not collides_aabb(
                                Vec3(snap_x, pos.y, pos.z), half_width, height, is_solid
                            ):
                                pos.x = snap_x
                    vel.x = 0.0
                    hit_x = True

        # Z 축
        if vel.z != 0.0:
            next_z = pos.z + vel.z * sub_dt
            cand_z = Vec3(pos.x, pos.y, next_z)
            if not collides_aabb(cand_z, half_width, height, is_solid):
                pos.z = next_z
            else:
                cells = _colliding_cells(cand_z, half_width, height, is_solid)
                if _try_step_up(
                    pos, vel, pos.x, next_z, half_width, height,
                    is_solid, step_query, step_height, grounded_for_step, cells,
                ):
                    stepped_up = True
                    grounded_for_step = True
                else:
                    if cells:
                        if vel.z > 0.0:
                            snap_z = float(min(bz for _, _, bz in cells)) - half_width - _FLUSH_EPS
                            if pos.z < snap_z < next_z and not collides_aabb(
                                Vec3(pos.x, pos.y, snap_z), half_width, height, is_solid
                            ):
                                pos.z = snap_z
                        else:
                            snap_z = float(max(bz for _, _, bz in cells) + 1) + half_width + _FLUSH_EPS
                            if next_z < snap_z < pos.z and not collides_aabb(
                                Vec3(pos.x, pos.y, snap_z), half_width, height, is_solid
                            ):
                                pos.z = snap_z
                    vel.z = 0.0
                    hit_z = True

        # Y 축
        if vel.y != 0.0:
            next_y = pos.y + vel.y * sub_dt
            cand_y = Vec3(pos.x, next_y, pos.z)
            if not collides_aabb(cand_y, half_width, height, is_solid):
                pos.y = next_y
            else:
                cells = _colliding_cells(cand_y, half_width, height, is_solid)
                if vel.y < 0.0:
                    impact_speed = -vel.y
                    aligned = False
                    if cells:
                        floor_top = float(max(by for _, by, _ in cells) + 1)
                        if floor_top <= pos.y + 1.0 + _FLUSH_EPS and not collides_aabb(
                            Vec3(pos.x, floor_top, pos.z), half_width, height, is_solid
                        ):
                            pos.y = floor_top
                            aligned = True
                    if not aligned:
                        pos.y = float(math.floor(pos.y + _FLUSH_EPS))
                        if collides_aabb(pos, half_width, height, is_solid):
                            pos.y += 1.0
                    vel.y = 0.0
                    sub_hit_floor = True
                    if not was_on_ground and not stepped_up:
                        landed = True
                        if impact_speed > land_speed:
                            land_speed = impact_speed
                else:
                    # 천장 밀착 정렬
                    if cells:
                        ceil_y = min(by for _, by, _ in cells)
                        flush_y = float(ceil_y) - height - _FLUSH_EPS
                        if flush_y >= pos.y and not collides_aabb(
                            Vec3(pos.x, flush_y, pos.z), half_width, height, is_solid
                        ):
                            pos.y = flush_y
                    vel.y = 0.0
                    hit_ceiling = True

        step_on_ground = sub_hit_floor
        if vel.x == 0.0 and vel.y == 0.0 and vel.z == 0.0:
            break

    # 미세 바닥 접지 보정 (상승 점프·천장 충돌 중에는 접지로 오인하지 않음)
    on_ground = step_on_ground
    if not on_ground and not hit_ceiling and vel.y <= 0.0:
        probe = Vec3(pos.x, pos.y - _GROUND_PROBE_DIST, pos.z)
        if collides_aabb(probe, half_width, height, is_solid):
            on_ground = True
            if vel.y < 0.0:
                impact_speed = -vel.y
                probe_cells = _colliding_cells(probe, half_width, height, is_solid)
                floor_candidates = [by for _, by, _ in probe_cells if float(by + 1) <= pos.y + _FLUSH_EPS]
                if floor_candidates:
                    floor_top = float(max(floor_candidates) + 1)
                else:
                    floor_top = float(math.floor(pos.y - _GROUND_PROBE_DIST) + 1)
                if floor_top <= pos.y + _FLUSH_EPS and not collides_aabb(
                    Vec3(pos.x, floor_top, pos.z), half_width, height, is_solid
                ):
                    pos.y = floor_top
                vel.y = 0.0
                if not was_on_ground and not stepped_up:
                    landed = True
                    if impact_speed > land_speed:
                        land_speed = impact_speed
            elif not was_on_ground and not stepped_up:
                landed = True

    return CollisionResult(
        on_ground=on_ground,
        hit_x=hit_x,
        hit_z=hit_z,
        hit_ceiling=hit_ceiling,
        landed=landed,
        land_speed=land_speed,
        stepped_up=stepped_up,
    )


def move_and_collide(
    pos: Vec3,
    vel: Vec3,
    dt: float,
    half_w: float,
    height: float,
    is_solid: SolidQuery,
) -> bool:
    """축 분리 이동으로 벽 끼임 없이 AABB 충돌을 해석한다. 바닥 착지 여부 반환."""
    return move_and_collide_detailed(pos, vel, dt, half_w, height, is_solid).on_ground


def is_in_water(pos: Vec3, height: float, world: WorldMap) -> bool:
    if (
        not _is_finite_num(pos.x)
        or not _is_finite_num(pos.y)
        or not _is_finite_num(pos.z)
        or not _is_finite_num(height)
        or abs(height) > _MAX_AABB_DIM
        or abs(pos.x) > _MAX_PHYSICS_COORD
        or abs(pos.y) > _MAX_PHYSICS_COORD
        or abs(pos.z) > _MAX_PHYSICS_COORD
    ):
        return False
    bx = math.floor(pos.x)
    bz = math.floor(pos.z)
    foot_y = math.floor(pos.y + 0.15)
    mid_y = math.floor(pos.y + height * 0.45)
    return world.is_water(bx, foot_y, bz) or world.is_water(bx, mid_y, bz)


def compute_submersion(pos: Vec3, height: float, world: WorldMap) -> tuple[float, float | None]:
    """엔티티의 수중 잠김 비율([0.0, 1.0])과 수면 높이(y + 0.84 | None)를 반환한다."""
    if (
        not _is_finite_num(pos.x)
        or not _is_finite_num(pos.y)
        or not _is_finite_num(pos.z)
        or not _is_finite_num(height)
        or height <= 0.0
        or height > _MAX_AABB_DIM
        or abs(pos.x) > _MAX_PHYSICS_COORD
        or abs(pos.y) > _MAX_PHYSICS_COORD
        or abs(pos.z) > _MAX_PHYSICS_COORD
    ):
        return 0.0, None

    bx = math.floor(pos.x)
    bz = math.floor(pos.z)
    eps_y = min(0.05, height * 0.1)
    y_lo = max(0, math.floor(pos.y + eps_y))
    y_hi = min(WORLD_HEIGHT - 1, math.floor(pos.y + height - eps_y))
    if y_lo > y_hi:
        return 0.0, None

    surface_y: float | None = None
    for by in range(y_lo, y_hi + 1):
        if world.is_water(bx, by, bz):
            cand = world.get_water_surface_y(bx, by, bz)
            if cand is not None and (surface_y is None or cand > surface_y):
                surface_y = cand

    if surface_y is None:
        return 0.0, None

    depth = surface_y - pos.y
    if depth <= 0.0:
        return 0.0, None

    ratio = 1.0 if depth >= height else (depth / height)
    return ratio, surface_y


def _wrap_phase_term(val: float, coeff: float) -> float:
    if coeff == 0.0:
        return 0.0
    period = math.tau / abs(coeff)
    return math.fmod(val, period) * coeff


def sample_water_wave(wx: float, wz: float, t: float) -> tuple[float, float, float]:
    """수면 파도 높이 오프셋과 해석적 기울기 (height_offset, slope_x, slope_z)를 반환한다."""
    if not (_is_finite_num(wx) and _is_finite_num(wz) and _is_finite_num(t)):
        return 0.0, 0.0, 0.0

    height_offset = 0.0
    slope_x = 0.0
    slope_z = 0.0
    for amp, kx, kz, omega in WATER_WAVE_PARAMS:
        phase = (
            _wrap_phase_term(wx, kx)
            + _wrap_phase_term(wz, kz)
            + _wrap_phase_term(t, omega)
        )
        if not math.isfinite(phase):
            return 0.0, 0.0, 0.0
        s = math.sin(phase)
        c = math.cos(phase)
        height_offset += amp * s
        slope_x += amp * kx * c
        slope_z += amp * kz * c

    return height_offset, slope_x, slope_z


def raycast_voxel(
    origin: Vec3,
    direction: Vec3,
    max_dist: float,
    world: WorldMap,
    include_non_solid: bool = True,
    extra_targets: set[tuple[int, int, int]] | dict[tuple[int, int, int], object] | None = None,
    include_water: bool = False,
    extra_targets_2: set[tuple[int, int, int]] | dict[tuple[int, int, int], object] | None = None,
) -> RaycastHit | None:
    """Amanatides & Woo DDA 기반 복셀 레이캐스트."""
    if not (
        _is_finite_num(origin.x)
        and _is_finite_num(origin.y)
        and _is_finite_num(origin.z)
        and _is_finite_num(direction.x)
        and _is_finite_num(direction.y)
        and _is_finite_num(direction.z)
        and _is_finite_num(max_dist)
    ):
        return None
    max_dist_f = float(max_dist)
    if max_dist_f <= 0.0 or max_dist_f > _MAX_RAYCAST_DIST:
        return None
    ox = float(origin.x)
    oy = float(origin.y)
    oz = float(origin.z)
    if (
        abs(ox) > _MAX_PHYSICS_COORD
        or abs(oy) > _MAX_PHYSICS_COORD
        or abs(oz) > _MAX_PHYSICS_COORD
    ):
        return None
    dir_x = float(direction.x)
    dir_y = float(direction.y)
    dir_z = float(direction.z)
    length = math.hypot(dir_x, dir_y, dir_z)
    if not math.isfinite(length) or length < 1e-6:
        return None
    dx = dir_x / length
    dy = dir_y / length
    dz = dir_z / length
    max_dist = max_dist_f

    bx = math.floor(ox)
    by = math.floor(oy)
    bz = math.floor(oz)

    step_x = 1 if dx > 0 else (-1 if dx < 0 else 0)
    step_y = 1 if dy > 0 else (-1 if dy < 0 else 0)
    step_z = 1 if dz > 0 else (-1 if dz < 0 else 0)

    def _init_t(orig: float, d: float, b: int, step: int) -> tuple[float, float]:
        if step == 0 or abs(d) < 1e-9:
            return float("inf"), float("inf")
        next_boundary = (b + 1) if step > 0 else b
        return (next_boundary - orig) / d, abs(1.0 / d)

    t_max_x, t_delta_x = _init_t(ox, dx, bx, step_x)
    t_max_y, t_delta_y = _init_t(oy, dy, by, step_y)
    t_max_z, t_delta_z = _init_t(oz, dz, bz, step_z)

    normal = (0, 0, 0)
    dist = 0.0
    max_steps = int(max_dist * 3) + 6
    # 로드 경계를 넘은 광선이 언로드 청크를 강제 생성하지 않도록 로드 전용 조회 사용
    get_block = getattr(world, "get_block_if_loaded", world.get_block)

    for _ in range(max_steps):
        cell = (bx, by, bz)
        if (extra_targets and cell in extra_targets) or (extra_targets_2 and cell in extra_targets_2):
            place_pos = (bx + normal[0], by + normal[1], bz + normal[2])
            return RaycastHit(
                block_pos=cell,
                place_pos=place_pos,
                normal=normal,
                distance=dist,
            )
        bid = get_block(bx, by, bz)
        if include_water and bid == BlockId.WATER and get_block(bx, by + 1, bz) == BlockId.AIR:
            place_pos = (bx, by + 1, bz)
            return RaycastHit(
                block_pos=cell,
                place_pos=place_pos,
                normal=(0, 1, 0),
                distance=dist,
            )
        if bid not in (BlockId.AIR, BlockId.WATER):
            if include_non_solid or BLOCKS[bid].solid:
                place_pos = (bx + normal[0], by + normal[1], bz + normal[2])
                return RaycastHit(
                    block_pos=cell,
                    place_pos=place_pos,
                    normal=normal,
                    distance=dist,
                )

        if t_max_x <= t_max_y and t_max_x <= t_max_z:
            dist = t_max_x
            if dist > max_dist:
                break
            bx += step_x
            t_max_x += t_delta_x
            normal = (-step_x, 0, 0)
        elif t_max_y <= t_max_z:
            dist = t_max_y
            if dist > max_dist:
                break
            by += step_y
            t_max_y += t_delta_y
            normal = (0, -step_y, 0)
        else:
            dist = t_max_z
            if dist > max_dist:
                break
            bz += step_z
            t_max_z += t_delta_z
            normal = (0, 0, -step_z)

    return None
