"""복셀 AABB 충돌 처리, 물 부력 판정 및 DDA 레이캐스트.

Spec: spec.md §10 물리/채집
"""

from __future__ import annotations

import math
from typing import Callable

from voxel_frontier.core.types import BlockId, RaycastHit, Vec3
from voxel_frontier.data.catalog import BLOCKS
from voxel_frontier.world.chunk import WorldMap


SolidQuery = Callable[[int, int, int], bool]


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
    eps = 1e-4
    x0 = math.floor(pos.x - half_w + eps)
    x1 = math.floor(pos.x + half_w - eps)
    y0 = math.floor(pos.y + eps)
    y1 = math.floor(pos.y + height - eps)
    z0 = math.floor(pos.z - half_w + eps)
    z1 = math.floor(pos.z + half_w - eps)

    for by in range(y0, y1 + 1):
        for bz in range(z0, z1 + 1):
            for bx in range(x0, x1 + 1):
                if is_solid(bx, by, bz):
                    return True
    return False


def move_and_collide(
    pos: Vec3,
    vel: Vec3,
    dt: float,
    half_w: float,
    height: float,
    is_solid: SolidQuery,
) -> bool:
    """축 분리 이동으로 벽 끼임 없이 AABB 충돌을 해석한다. 바닥 착지 여부 반환."""
    on_ground = False

    # X 축
    next_x = pos.x + vel.x * dt
    cand_x = Vec3(next_x, pos.y, pos.z)
    if not collides_aabb(cand_x, half_w, height, is_solid):
        pos.x = next_x
    else:
        vel.x = 0.0

    # Z 축
    next_z = pos.z + vel.z * dt
    cand_z = Vec3(pos.x, pos.y, next_z)
    if not collides_aabb(cand_z, half_w, height, is_solid):
        pos.z = next_z
    else:
        vel.z = 0.0

    # Y 축
    next_y = pos.y + vel.y * dt
    cand_y = Vec3(pos.x, next_y, pos.z)
    if not collides_aabb(cand_y, half_w, height, is_solid):
        pos.y = next_y
    else:
        if vel.y < 0.0:
            # 착지한 블록 윗면에 정렬
            pos.y = float(math.floor(pos.y + 1e-3))
            if collides_aabb(pos, half_w, height, is_solid):
                pos.y += 1.0
            on_ground = True
        vel.y = 0.0

    # 미세 바닥 접지 보정
    if not on_ground:
        probe = Vec3(pos.x, pos.y - 0.04, pos.z)
        if collides_aabb(probe, half_w, height, is_solid):
            on_ground = True

    return on_ground


def is_in_water(pos: Vec3, height: float, world: WorldMap) -> bool:
    bx = math.floor(pos.x)
    bz = math.floor(pos.z)
    foot_y = math.floor(pos.y + 0.15)
    mid_y = math.floor(pos.y + height * 0.45)
    return world.is_water(bx, foot_y, bz) or world.is_water(bx, mid_y, bz)


def raycast_voxel(
    origin: Vec3,
    direction: Vec3,
    max_dist: float,
    world: WorldMap,
    include_non_solid: bool = True,
    extra_targets: set[tuple[int, int, int]] | None = None,
    include_water: bool = False,
) -> RaycastHit | None:
    """Amanatides & Woo DDA 기반 복셀 레이캐스트."""
    length = math.sqrt(direction.x ** 2 + direction.y ** 2 + direction.z ** 2)
    if length < 1e-6:
        return None
    dx = direction.x / length
    dy = direction.y / length
    dz = direction.z / length

    bx = math.floor(origin.x)
    by = math.floor(origin.y)
    bz = math.floor(origin.z)

    step_x = 1 if dx > 0 else (-1 if dx < 0 else 0)
    step_y = 1 if dy > 0 else (-1 if dy < 0 else 0)
    step_z = 1 if dz > 0 else (-1 if dz < 0 else 0)

    def _init_t(orig: float, d: float, b: int, step: int) -> tuple[float, float]:
        if step == 0 or abs(d) < 1e-9:
            return float("inf"), float("inf")
        next_boundary = (b + 1) if step > 0 else b
        return (next_boundary - orig) / d, abs(1.0 / d)

    t_max_x, t_delta_x = _init_t(origin.x, dx, bx, step_x)
    t_max_y, t_delta_y = _init_t(origin.y, dy, by, step_y)
    t_max_z, t_delta_z = _init_t(origin.z, dz, bz, step_z)

    normal = (0, 0, 0)
    dist = 0.0
    max_steps = int(max_dist * 3) + 6

    for _ in range(max_steps):
        cell = (bx, by, bz)
        if extra_targets and cell in extra_targets:
            place_pos = (bx + normal[0], by + normal[1], bz + normal[2])
            return RaycastHit(
                block_pos=cell,
                place_pos=place_pos,
                normal=normal,
                distance=dist,
            )
        bid = world.get_block(bx, by, bz)
        if include_water and bid == BlockId.WATER and world.get_block(bx, by + 1, bz) == BlockId.AIR:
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
