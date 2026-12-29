"""거점 방어 모듈: 포탑 시야선(LOS) 검증, 함정, 문 토글 및 습격자 구조물 파괴.

Spec: spec.md §10, PROJECT.md §3 #13, ADR-009
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.types import StructureInstance, Vec3
from voxel_frontier.data.catalog import ENEMIES, EnemyDef, STRUCTURES, tr
from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity
from voxel_frontier.game.lifestyle import cleanup_crop_on_support_break
from voxel_frontier.game.status import apply_status
from voxel_frontier.world.physics import raycast_voxel

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import SimulationEngine


DESTRUCTIBLE_DEFENSE_TYPES: frozenset[str] = frozenset({
    "wood_door",
    "iron_door",
    "stone_door",
    "wood_wall",
    "stone_wall",
    "iron_wall",
    "obsidian_wall",
    "crystal_wall",
    "wood_fence",
    "stone_fence",
})
_MAX_STEP_DT: float = 0.25
_MAX_DEFENSE_COORD: float = 1e7


def _is_door_open(st: StructureInstance) -> bool:
    sdef = STRUCTURES.get(st.structure_type)
    if sdef is not None and sdef.is_door:
        return bool(st.is_open)
    return st.structure_type in ("wood_door", "iron_door", "stone_door") and bool(st.is_open)


def _is_finite_real(v: object) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError, OverflowError):
        return False


def _clamp_dt(dt: object) -> float | None:
    if not _is_finite_real(dt):
        return None
    dt_f = float(dt)  # type: ignore[arg-type]
    if dt_f <= 0.0:
        return None
    return min(dt_f, _MAX_STEP_DT)


def _is_finite_vec3(v: object) -> bool:
    return (
        isinstance(v, Vec3)
        and _is_finite_real(v.x)
        and _is_finite_real(v.y)
        and _is_finite_real(v.z)
        and max(abs(float(v.x)), abs(float(v.y)), abs(float(v.z))) <= _MAX_DEFENSE_COORD
    )


def _is_valid_struct_coords(st: StructureInstance) -> bool:
    return (
        _is_finite_real(st.x)
        and _is_finite_real(st.y)
        and _is_finite_real(st.z)
        and max(abs(float(st.x)), abs(float(st.y)), abs(float(st.z))) <= _MAX_DEFENSE_COORD
    )


def _is_in_safe_zone(sim: SimulationEngine, x: float, z: float) -> bool:
    if not (_is_finite_real(x) and _is_finite_real(z)):
        return False
    fx, fz = float(x), float(z)
    if max(abs(fx), abs(fz)) > _MAX_DEFENSE_COORD:
        return False
    fn = getattr(sim, "is_in_safe_zone", None)
    if callable(fn):
        return bool(fn(fx, fz))
    plan = getattr(getattr(sim, "world", None), "settlement_plan", None)
    if plan is not None:
        return bool(plan.is_in_safe_zone(fx, fz))
    return False


def _segment_hits_cell_xz(
    ax: float,
    az: float,
    bx: float,
    bz: float,
    cx: int,
    cz: int,
) -> bool:
    """XZ 평면 선분 (ax, az)->(bx, bz)가 단위 셀 [cx, cx+1] x [cz, cz+1]과 교차하는지 검사한다."""
    if not (math.isfinite(ax) and math.isfinite(az) and math.isfinite(bx) and math.isfinite(bz)):
        return False
    min_x, max_x = float(cx), float(cx + 1)
    min_z, max_z = float(cz), float(cz + 1)
    t_min, t_max = 0.0, 1.0
    for start, end, lo, hi in ((ax, bx, min_x, max_x), (az, bz, min_z, max_z)):
        delta = end - start
        if delta == 0.0:
            if start < lo or start > hi:
                return False
            continue
        t1 = (lo - start) / delta
        t2 = (hi - start) / delta
        if t1 > t2:
            t1, t2 = t2, t1
        if t1 > t_min:
            t_min = t1
        if t2 < t_max:
            t_max = t2
        if t_min > t_max:
            return False
    return True


def prune_proj_ignore_cells(sim: SimulationEngine) -> None:
    """이미 소멸하거나 외부에서 교체·제거된 투사체의 포탑 발사 칸 예외 기록을 정리한다."""
    ignore_map = getattr(sim, "_proj_ignore_cells", None)
    if not isinstance(ignore_map, dict) or not ignore_map:
        return
    active = {id(pr): pr for pr in sim.projectiles}
    stale_ids = [
        pid
        for pid, entry in ignore_map.items()
        if not (isinstance(entry, tuple) and len(entry) == 2 and active.get(pid) is entry[0])
    ]
    for pid in stale_ids:
        ignore_map.pop(pid, None)


def has_turret_los(
    sim: SimulationEngine,
    turret: StructureInstance,
    origin: Vec3,
    target: Vec3,
    los_blockers: set[tuple[int, int, int]],
) -> bool:
    """포탑에서 목표까지의 직선 시야선(지형 및 고체 구조물 차단 여부)을 검사한다."""
    is_loaded = getattr(sim.world, "is_chunk_loaded_at", None)
    if callable(is_loaded):
        if not is_loaded(origin.x, origin.z) or not is_loaded(target.x, target.z):
            return False
    dx = target.x - origin.x
    dy = target.y - origin.y
    dz = target.z - origin.z
    dist = math.hypot(dx, dy, dz)
    if dist <= 1e-4:
        return True
    direction = Vec3(dx / dist, dy / dist, dz / dist)
    hit = raycast_voxel(
        origin,
        direction,
        dist,
        sim.world,
        include_non_solid=False,
        extra_targets=los_blockers,
    )
    return hit is None or hit.distance >= dist - 0.15


def update_turrets(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """시야선이 확보된 가장 가까운 적에게 포탑(화살·서리·화염·수정) 투사체를 발사한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None:
        return
    prune_proj_ignore_cells(sim)
    blocked = sim._blocked_structure_cells()
    is_loaded = getattr(sim.world, "is_chunk_loaded_at", None)
    check_loaded = callable(is_loaded)
    play_now = float(getattr(sim, "play_seconds", 0.0)) if _is_finite_real(getattr(sim, "play_seconds", 0.0)) else 0.0
    for st in sim.structures.values():
        sdef = STRUCTURES.get(st.structure_type)
        if not sdef or not sdef.is_turret:
            continue
        cur_cd = float(st.cooldown) if _is_finite_real(st.cooldown) else 0.0
        st.cooldown = max(0.0, cur_cd - safe_dt)
        if st.cooldown > 0.0 or not sim.monsters:
            continue
        if not _is_valid_struct_coords(st):
            continue
        st_cx, st_cz = float(st.x) + 0.5, float(st.z) + 0.5
        if check_loaded and not is_loaded(st_cx, st_cz):
            continue
        if _is_in_safe_zone(sim, st_cx, st_cz):
            continue
        origin = Vec3(st_cx, float(st.y) + 1.15, st_cz)
        los_blockers = blocked - {(st.x, st.y, st.z)}
        nearest: MonsterEntity | None = None
        best_d = sdef.turret_range
        for mob in sim.monsters:
            if not _is_finite_vec3(mob.pos):
                continue
            if check_loaded and not is_loaded(mob.pos.x, mob.pos.z):
                continue
            if _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
                continue
            target = Vec3(float(mob.pos.x), float(mob.pos.y) + 0.6, float(mob.pos.z))
            d = math.hypot(target.x - origin.x, target.y - origin.y, target.z - origin.z)
            if d < best_d and has_turret_los(sim, st, origin, target, los_blockers):
                best_d = d
                nearest = mob
        if nearest is None:
            continue
        st.cooldown = sdef.turret_cooldown
        dx = nearest.pos.x - origin.x
        dy = (nearest.pos.y + 0.6) - origin.y
        dz = nearest.pos.z - origin.z
        ln = max(1e-5, math.hypot(dx, dy, dz))
        stype = st.structure_type
        if stype == "frost_turret":
            proj_kind, proj_color, spd = "frost_bolt", sdef.color_hex, 18.0
            edef_n = ENEMIES.get(nearest.enemy_id)
            apply_status(
                nearest,
                "chill",
                sdef.slow_duration if sdef.slow_duration > 0.0 else 2.5,
                is_boss=bool(edef_n and edef_n.is_boss),
                max_hp=float(nearest.max_hp),
                now=play_now,
                source="frost_turret",
            )
        elif stype == "flame_turret":
            proj_kind, proj_color, spd = "flame_bolt", sdef.color_hex, 18.5
            edef_n = ENEMIES.get(nearest.enemy_id)
            apply_status(
                nearest,
                "burn",
                4.0,
                6.0,
                is_boss=bool(edef_n and edef_n.is_boss),
                max_hp=float(nearest.max_hp),
                now=play_now,
                source="flame_turret",
            )
        elif stype == "crystal_turret":
            proj_kind, proj_color, spd = "crystal_bolt", sdef.color_hex, 22.0
        else:
            proj_kind, proj_color, spd = "arrow", "#38BDF8", 18.0
        sim._proj_seq += 1
        proj = ProjectileEntity(
            proj_id=f"t_{sim._proj_seq}",
            owner="turret",
            pos=origin.copy(),
            vel=Vec3(dx / ln * spd, dy / ln * spd, dz / ln * spd),
            damage=sdef.turret_damage,
            ttl=1.2,
            color_hex=proj_color,
            apply_defense=False,
            prev_pos=origin.copy(),
            gravity=0.0,
            drag=0.0,
            kind=proj_kind,
        )
        ignore_map = getattr(sim, "_proj_ignore_cells", None)
        if isinstance(ignore_map, dict):
            ignore_map[id(proj)] = (proj, (st.x, st.y, st.z))
        sim.projectiles.append(proj)
        events.append(make_event(EventKind.TURRET_SHOT, origin=origin.to_list(), target=nearest.pos.to_list(), turret_type=stype))


def update_traps(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """가시·감속·독·화염·곰 함정의 발동 범위·상태이상·쿨다운을 갱신한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None:
        return
    is_loaded = getattr(sim.world, "is_chunk_loaded_at", None)
    check_loaded = callable(is_loaded)
    play_now = float(getattr(sim, "play_seconds", 0.0)) if _is_finite_real(getattr(sim, "play_seconds", 0.0)) else 0.0
    for st in sim.structures.values():
        sdef = STRUCTURES.get(st.structure_type)
        if not sdef or (sdef.trap_damage <= 0 and sdef.slow_duration <= 0.0):
            continue
        cur_cd = float(st.cooldown) if _is_finite_real(st.cooldown) else 0.0
        st.cooldown = max(0.0, cur_cd - safe_dt)
        if st.cooldown > 0.0 or not sim.monsters:
            continue
        if not _is_valid_struct_coords(st):
            continue
        cx, cy, cz = float(st.x) + 0.5, float(st.y), float(st.z) + 0.5
        if check_loaded and not is_loaded(cx, cz):
            continue
        if _is_in_safe_zone(sim, cx, cz):
            continue
        triggered = False
        stype = st.structure_type
        for mob in list(sim.monsters):
            if not _is_finite_vec3(mob.pos):
                continue
            if check_loaded and not is_loaded(mob.pos.x, mob.pos.z):
                continue
            if _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
                continue
            if abs(float(mob.pos.y) - cy) > 1.4:
                continue
            if math.hypot(float(mob.pos.x) - cx, float(mob.pos.z) - cz) <= sdef.trap_range:
                triggered = True
                if sdef.trap_damage > 0:
                    sim._damage_monster(mob, sdef.trap_damage, 1.8, cx, cz, 0.0, False, events)
                    if mob.hp > 0.0:
                        mob.vel.y = max(mob.vel.y, 4.2)
                if sdef.slow_duration > 0.0:
                    mob.slow_timer = max(mob.slow_timer, sdef.slow_duration)
                if mob.hp > 0.0 and mob in sim.monsters:
                    edef_m = ENEMIES.get(mob.enemy_id)
                    is_boss = bool(edef_m and edef_m.is_boss)
                    if stype == "poison_trap":
                        apply_status(mob, "poison", 5.0, 5.0, is_boss=is_boss, max_hp=float(mob.max_hp), now=play_now, source="poison_trap")
                    elif stype == "flame_trap":
                        apply_status(mob, "burn", 4.5, 6.0, is_boss=is_boss, max_hp=float(mob.max_hp), now=play_now, source="flame_trap")
                    elif stype == "bear_trap":
                        apply_status(mob, "bleed", 5.0, 6.0, is_boss=is_boss, max_hp=float(mob.max_hp), now=play_now, source="bear_trap")
                        apply_status(mob, "stun", 1.2, 0.0, is_boss=is_boss, max_hp=float(mob.max_hp), now=play_now, source="bear_trap")
        if triggered:
            st.cooldown = sdef.trap_interval
            events.append(make_event(EventKind.TRAP_TRIGGER, x=st.x, y=st.y, z=st.z, kind=st.structure_type))


def toggle_door(sim: SimulationEngine, door: StructureInstance, events: list[GameEvent]) -> None:
    """문(목재/철제/석재)을 열거나 닫고 DOOR_TOGGLE 이벤트를 발행한다."""
    door.is_open = not door.is_open
    events.append(make_event(EventKind.DOOR_TOGGLE, x=door.x, y=door.y, z=door.z, is_open=door.is_open))
    events.append(make_event(EventKind.TOAST, text=tr("toast.door_toggle")))


def find_blocking_defense_structure(
    sim: SimulationEngine,
    mob: MonsterEntity,
    nx: float,
    nz: float,
    reach: float,
) -> StructureInstance | None:
    """습격자의 전방 이동 경로를 막는 닫힌 문·방어 성벽·울타리를 탐색한다."""
    if not (_is_finite_vec3(sim.player.pos) and _is_finite_vec3(mob.pos)):
        return None
    if not (_is_finite_real(nx) and _is_finite_real(nz) and _is_finite_real(reach)):
        return None
    if _is_in_safe_zone(sim, sim.player.pos.x, sim.player.pos.z) or _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
        return None
    dist_player = math.hypot(sim.player.pos.x - mob.pos.x, sim.player.pos.z - mob.pos.z)
    px = math.floor(mob.pos.x + float(nx) * 0.85)
    pz = math.floor(mob.pos.z + float(nz) * 0.85)
    py = math.floor(mob.pos.y + 0.3)
    for check_y in (py, py + 1):
        st = sim.structures.get((px, check_y, pz))
        if st is not None and st.structure_type in DESTRUCTIBLE_DEFENSE_TYPES:
            if not (_is_finite_real(st.x) and _is_finite_real(st.y) and _is_finite_real(st.z)):
                continue
            if _is_in_safe_zone(sim, st.x + 0.5, st.z + 0.5):
                continue
            if not _is_door_open(st):
                d_struct = math.hypot((st.x + 0.5) - mob.pos.x, (st.z + 0.5) - mob.pos.z)
                if d_struct < dist_player and _segment_hits_cell_xz(
                    mob.pos.x, mob.pos.z, sim.player.pos.x, sim.player.pos.z, px, pz
                ):
                    return st

    best: StructureInstance | None = None
    edef = ENEMIES.get(mob.enemy_id)
    best_d = min(float(reach), 1.9) if (edef is not None and edef.is_ranged) else max(float(reach), 1.9)
    for st in sim.structures.values():
        if st.structure_type not in DESTRUCTIBLE_DEFENSE_TYPES:
            continue
        if not (
            _is_finite_real(st.x)
            and _is_finite_real(st.y)
            and _is_finite_real(st.z)
            and max(abs(float(st.x)), abs(float(st.y)), abs(float(st.z))) <= _MAX_DEFENSE_COORD
        ):
            continue
        if _is_in_safe_zone(sim, st.x + 0.5, st.z + 0.5):
            continue
        if _is_door_open(st):
            continue
        if abs(st.y - mob.pos.y) > 1.6:
            continue
        vx = (st.x + 0.5) - mob.pos.x
        vz = (st.z + 0.5) - mob.pos.z
        d = math.hypot(vx, vz)
        if d > best_d or d >= dist_player:
            continue
        if (
            d > 1e-4
            and (vx * nx + vz * nz) / d > 0.3
            and _segment_hits_cell_xz(
                mob.pos.x, mob.pos.z, sim.player.pos.x, sim.player.pos.z, st.x, st.z
            )
        ):
            best_d = d
            best = st
    return best


def try_raider_attack_structure(
    sim: SimulationEngine,
    mob: MonsterEntity,
    edef: EnemyDef,
    target_struct: StructureInstance,
    blocked: set[tuple[int, int, int]],
    events: list[GameEvent],
) -> bool:
    """습격자가 가로막힌 방어 구조물의 HP를 깎고 파괴 시 제거·정리한다."""
    if _is_in_safe_zone(sim, target_struct.x + 0.5, target_struct.z + 0.5) or _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
        return False
    if mob.attack_cooldown <= 0.0:
        mob.attack_cooldown = edef.attack_cooldown
        dmg = max(1, int(edef.atk))
        target_struct.hp = max(0, target_struct.hp - dmg)
        events.append(
            make_event(
                EventKind.STRUCTURE_DAMAGED,
                structure_id=target_struct.struct_id,
                structure_type=target_struct.structure_type,
                pos=[target_struct.x, target_struct.y, target_struct.z],
                hp=target_struct.hp,
                max_hp=target_struct.max_hp,
            )
        )
        if target_struct.hp <= 0:
            key = (target_struct.x, target_struct.y, target_struct.z)
            sim.structures.pop(key, None)
            blocked.discard(key)
            cleanup_crop_on_support_break(sim, key, is_structure=True)
            events.append(
                make_event(
                    EventKind.BLOCK_BROKEN,
                    x=target_struct.x,
                    y=target_struct.y,
                    z=target_struct.z,
                    block_id=0,
                    structure=target_struct.structure_type,
                )
            )
    return True
