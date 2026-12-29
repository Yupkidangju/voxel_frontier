"""몬스터 스폰, 노을/습격/새벽 퇴각, 보스 AI·투사체 3D 조준 및 증표 제단 가호 모듈.

Spec: spec.md §9.3, §10, §13, PROJECT.md §3 #5, #13, §5.5
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.math_utils import clamp, normalize_2d
from voxel_frontier.core.types import BiomeId, BlockId, DayPhase, PhysicsCue, Vec3, WORLD_HEIGHT
from voxel_frontier.data.catalog import (
    ENEMIES,
    EnemyDef,
    ITEMS,
    SKILLS,
    STRUCTURES,
    get_mob_physics,
    get_surface_material,
    tr,
)
from voxel_frontier.game.combat import (
    COMBO_HIT_STOP,
    COMBO_KNOCKBACK,
    COMBO_MULTS,
    COMBO_WINDOW,
    HEAVY_ATTACK_MULT,
    HEAVY_STAMINA_COST,
    HIT_INV_DURATION,
    compute_damage,
    in_melee_arc,
)
from voxel_frontier.game.day_night import compute_raid_composition
from voxel_frontier.game.defense import (
    DESTRUCTIBLE_DEFENSE_TYPES,
    find_blocking_defense_structure,
    prune_proj_ignore_cells,
    try_raider_attack_structure,
)
from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity
from voxel_frontier.game.lifestyle import apply_timed_buff
from voxel_frontier.world.chunk import WATER_SURFACE_OFFSET
from voxel_frontier.world.physics import (
    collides_aabb,
    compute_submersion,
    default_solid_query,
    move_and_collide_detailed,
    raycast_voxel,
    sample_water_wave,
)

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import BossStatus, SimulationEngine


GRAVITY: float = 24.0
MAX_AMBIENT_MOBS: int = 12
PICKUP_RADIUS: float = 2.1
MAGNET_RADIUS: float = 4.2
MAGNET_SPEED: float = 7.5
BOSS_TELEGRAPH_LEAD: float = 0.85
_BOSS_AOE_RADIUS: dict[str, float] = {
    "forest_guardian": 4.5,
    "mountain_golem_boss": 4.2,
    "crystal_lord": 3.5,
}
DROP_GRAVITY: float = 18.0
DROP_HALF_W: float = 0.15
DROP_HEIGHT: float = 0.30
DROP_RESTITUTION: float = 0.42
DROP_GROUND_DAMP: float = 0.70
DROP_MIN_BOUNCE_VY: float = 1.1
DROP_CUE_BOUNCE_VY: float = 2.0
_MAX_ENTITY_COORD: float = 1e7


_MAX_STEP_DT: float = 0.25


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


def _clamp_dt(dt: object) -> float | None:
    if not _is_finite_real(dt):
        return None
    dt_f = float(dt)  # type: ignore[arg-type]
    if dt_f <= 0.0:
        return None
    return min(dt_f, _MAX_STEP_DT)


def _is_finite_vec3(v: Vec3) -> bool:
    return (
        isinstance(v, Vec3)
        and _is_finite_real(v.x)
        and _is_finite_real(v.y)
        and _is_finite_real(v.z)
        and max(abs(float(v.x)), abs(float(v.y)), abs(float(v.z))) <= _MAX_ENTITY_COORD
    )


def _emit_cue(sim: SimulationEngine, cue: PhysicsCue) -> None:
    emit = getattr(sim, "emit_physics_cue", None)
    if callable(emit):
        emit(cue)


SAFE_ZONE_TOAST_COOLDOWN: float = 1.5
_SAFE_ZONE_MOB_BUFFER: float = 0.5
_MOB_REGULAR_HALF_W: float = 0.36


def _safe_zone_at(sim: SimulationEngine, x: float, z: float) -> Any | None:
    if not (_is_finite_real(x) and _is_finite_real(z)):
        return None
    fx, fz = float(x), float(z)
    if max(abs(fx), abs(fz)) > _MAX_ENTITY_COORD:
        return None
    fn = getattr(sim, "safe_zone_at", None)
    if callable(fn):
        return fn(fx, fz)
    plan = getattr(getattr(sim, "world", None), "settlement_plan", None)
    if plan is not None:
        return plan.safe_zone_at(fx, fz)
    return None


def _is_in_safe_zone(sim: SimulationEngine, x: float, z: float) -> bool:
    return _safe_zone_at(sim, x, z) is not None


def _safe_zone_with_margin(sim: SimulationEngine, x: float, z: float, margin: float = 0.0) -> Any | None:
    if not (_is_finite_real(x) and _is_finite_real(z)):
        return None
    fx, fz = float(x), float(z)
    if max(abs(fx), abs(fz)) > _MAX_ENTITY_COORD:
        return None
    m = max(0.0, float(margin)) if _is_finite_real(margin) else 0.0
    plan = getattr(getattr(sim, "world", None), "settlement_plan", None)
    if plan is None:
        return _safe_zone_at(sim, fx, fz)
    for rec in plan.settlements:
        if math.hypot(fx - rec.center_x, fz - rec.center_z) <= rec.safe_radius + m:
            return rec
    return None


def _segment_enters_safe_zone(
    sim: SimulationEngine,
    x0: float,
    z0: float,
    x1: float,
    z1: float,
) -> bool:
    """선분 (x0, z0)->(x1, z1)이 어떤 거점의 안전지대 원과 교차하는지 터널링 없이 검사한다."""
    if not (_is_finite_real(x0) and _is_finite_real(z0) and _is_finite_real(x1) and _is_finite_real(z1)):
        return False
    fx0, fz0, fx1, fz1 = float(x0), float(z0), float(x1), float(z1)
    if max(abs(fx0), abs(fz0), abs(fx1), abs(fz1)) > _MAX_ENTITY_COORD:
        return False
    plan = getattr(getattr(sim, "world", None), "settlement_plan", None)
    if plan is None:
        return _is_in_safe_zone(sim, fx0, fz0) or _is_in_safe_zone(sim, fx1, fz1)
    dx = fx1 - fx0
    dz = fz1 - fz0
    seg_len2 = dx * dx + dz * dz
    for rec in plan.settlements:
        r = rec.safe_radius
        if seg_len2 <= 1e-12:
            if math.hypot(fx0 - rec.center_x, fz0 - rec.center_z) <= r:
                return True
            continue
        t = clamp(((rec.center_x - fx0) * dx + (rec.center_z - fz0) * dz) / seg_len2, 0.0, 1.0)
        cx = fx0 + dx * t
        cz = fz0 + dz * t
        if math.hypot(cx - rec.center_x, cz - rec.center_z) <= r:
            return True
    return False


def _emit_safe_zone_no_combat_toast(sim: SimulationEngine, events: list[GameEvent], *, force: bool = False) -> None:
    cd = _finite_or(getattr(sim, "_safe_zone_toast_cd", 0.0), 0.0)
    if force or cd <= 0.0:
        events.append(make_event(EventKind.TOAST, text=tr("toast.safe_zone_no_combat")))
        sim._safe_zone_toast_cd = SAFE_ZONE_TOAST_COOLDOWN


def repel_monster_out_of_safe_zone(
    sim: SimulationEngine,
    mob: MonsterEntity,
    *,
    extra_margin: float = _SAFE_ZONE_MOB_BUFFER,
) -> bool:
    """몬스터·보스가 안전지대(반경 + half_w + extra_margin) 내부에 있으면 바깥으로 방사 밀어낸다."""
    if not _is_finite_vec3(mob.pos):
        return False
    edef = ENEMIES.get(mob.enemy_id)
    if edef is None:
        return False
    half_w = min(0.95, max(0.36, edef.size[0] * 0.36)) if edef.is_boss else _MOB_REGULAR_HALF_W
    margin = half_w + max(0.0, _finite_or(extra_margin, _SAFE_ZONE_MOB_BUFFER))
    rec = _safe_zone_with_margin(sim, mob.pos.x, mob.pos.z, margin)
    if rec is None:
        return False

    dx = mob.pos.x - float(rec.center_x)
    dz = mob.pos.z - float(rec.center_z)
    dist = math.hypot(dx, dz)
    if not math.isfinite(dist) or dist < 1e-6:
        ux, uz = 1.0, 0.0
    else:
        ux, uz = dx / dist, dz / dist

    target_r = rec.safe_radius + margin + 0.05
    _, _, motion_style = get_mob_physics(mob.enemy_id)
    height = float(edef.size[1])
    max_y = float(WORLD_HEIGHT) - height - 0.5
    blocked = sim._blocked_structure_cells()
    is_solid = _loaded_solid_query(sim.world, blocked)

    base_ang = math.atan2(uz, ux)
    cand_angles = (0.0, 0.26, -0.26, 0.52, -0.52, 0.78, -0.78, 1.05, -1.05, 1.57, -1.57, 2.35, -2.35, math.pi)
    chosen_x = float(rec.center_x) + ux * target_r
    chosen_z = float(rec.center_z) + uz * target_r
    chosen_ux, chosen_uz = ux, uz
    chosen_sy = sim.world.get_terrain_surface_y(math.floor(chosen_x), math.floor(chosen_z))

    clear_y: float | None = None
    if motion_style != "hover":
        first_dry: tuple[float, float, float, float, int] | None = None
        for da in cand_angles:
            ang = base_ang + da
            cux, cuz = math.cos(ang), math.sin(ang)
            cx = float(rec.center_x) + cux * target_r
            cz = float(rec.center_z) + cuz * target_r
            if _safe_zone_with_margin(sim, cx, cz, margin) is not None:
                continue
            bx, bz = math.floor(cx), math.floor(cz)
            sy = sim.world.get_terrain_surface_y(bx, bz)
            if sy >= 1 and not sim.world.is_water(bx, sy, bz):
                if first_dry is None:
                    first_dry = (cx, cz, cux, cuz, sy)
                for dy in (0, 1, 2, 3, 4):
                    cand_y = clamp(float(sy + dy) + 0.05, 1.0, max_y)
                    if not collides_aabb(Vec3(cx, cand_y, cz), half_w, height, is_solid):
                        chosen_x, chosen_z = cx, cz
                        chosen_ux, chosen_uz = cux, cuz
                        chosen_sy = sy
                        clear_y = cand_y
                        break
                if clear_y is not None:
                    break
        if clear_y is None and first_dry is not None:
            chosen_x, chosen_z, chosen_ux, chosen_uz, chosen_sy = first_dry

    if motion_style == "hover":
        base_hover = 0.95 if edef.is_boss else 0.65
        new_y = clamp(max(float(mob.pos.y), float(chosen_sy) + base_hover), 1.0, max_y)
    elif clear_y is not None:
        new_y = clear_y
    else:
        new_y = clamp(float(chosen_sy) + 0.05, 1.0, max_y)
        for dy in (0, 1, 2, 3, 4):
            cand_y = clamp(float(chosen_sy + dy) + 0.05, 1.0, max_y)
            if not collides_aabb(Vec3(chosen_x, cand_y, chosen_z), half_w, height, is_solid):
                new_y = cand_y
                break

    mob.pos = Vec3(chosen_x, new_y, chosen_z)
    if _is_finite_vec3(mob.vel):
        v_in = mob.vel.x * chosen_ux + mob.vel.z * chosen_uz
        if v_in < 0.0:
            mob.vel.x -= v_in * chosen_ux
            mob.vel.z -= v_in * chosen_uz
        if motion_style != "hover" and mob.vel.y < 0.0:
            mob.vel.y = 0.0
    else:
        mob.vel = Vec3(0.0, 0.0, 0.0)
    kb_x = _finite_or(mob.kb_vel_x, 0.0)
    kb_z = _finite_or(mob.kb_vel_z, 0.0)
    kb_in = kb_x * chosen_ux + kb_z * chosen_uz
    if kb_in < 0.0:
        mob.kb_vel_x = kb_x - kb_in * chosen_ux
        mob.kb_vel_z = kb_z - kb_in * chosen_uz
    wx = _finite_or(mob.wander_x, 0.0)
    wz = _finite_or(mob.wander_z, 0.0)
    w_in = wx * chosen_ux + wz * chosen_uz
    if w_in < 0.0:
        mob.wander_x = wx - 2.0 * w_in * chosen_ux
        mob.wander_z = wz - 2.0 * w_in * chosen_uz
    return True

# 카탈로그에서 동적으로 보스 집합·제단 매핑을 파생 (하드코딩 방지)
BOSS_IDS: frozenset[str] = frozenset(eid for eid, edef in ENEMIES.items() if edef.is_boss)

_BOSS_TOTEM_MAP: dict[str, str] = {
    idef.summon_boss: idef.item_id
    for idef in ITEMS.values()
    if idef.summon_boss is not None and idef.summon_boss in BOSS_IDS
}

PEDESTAL_SPECS: tuple[tuple[str, str, str, str], ...] = tuple(
    (
        bid,
        ENEMIES[bid].biome.value if ENEMIES[bid].biome is not None else "",
        _BOSS_TOTEM_MAP.get(bid, ""),
        ped_id,
    )
    for bid in sorted(BOSS_IDS)
    if (ped_id := f"{bid.split('_', 1)[0]}_pedestal") in STRUCTURES
)

PEDESTAL_BOSS_MAP: dict[str, str] = {ped_id: bid for bid, _, _, ped_id in PEDESTAL_SPECS}

PEDESTAL_AURAS: dict[str, dict[str, float]] = {
    "forest_pedestal": {"max_hp_bonus": 20.0},
    "mountain_pedestal": {"defense_bonus": 6.0},
    "crystal_pedestal": {"attack_bonus": 6.0},
}
CHAMPION_BONUS: dict[str, float] = {
    "max_hp_bonus": 15.0,
    "defense_bonus": 4.0,
    "attack_bonus": 4.0,
}


def aim_velocity_3d(
    src: Vec3,
    dst: Vec3,
    speed: float,
    spread_yaw: float = 0.0,
    gravity: float = 0.0,
) -> Vec3:
    """출발점에서 목표점 중심까지 3차원 방향(또는 중력 보정 탄도각)을 계산한 속도 벡터를 반환한다."""
    if (
        not _is_finite_vec3(src)
        or not _is_finite_vec3(dst)
        or not _is_finite_real(speed)
        or not _is_finite_real(spread_yaw)
        or not _is_finite_real(gravity)
    ):
        return Vec3(0.0, 0.0, 0.0)
    spd = float(speed)
    if spd <= 0.0:
        return Vec3(0.0, 0.0, 0.0)
    dx = dst.x - src.x
    dy = dst.y - src.y
    dz = dst.z - src.z
    syaw = float(spread_yaw)
    if syaw != 0.0:
        cos_a = math.cos(syaw)
        sin_a = math.sin(syaw)
        rx = dx * cos_a + dz * sin_a
        rz = -dx * sin_a + dz * cos_a
        dx, dz = rx, rz
    grav = float(gravity)
    if grav <= 0.0:
        ln = math.hypot(dx, dy, dz)
        if not math.isfinite(ln) or ln < 1e-5:
            return Vec3(0.0, 0.0, 0.0)
        vx = (dx / ln) * spd
        vy = (dy / ln) * spd
        vz = (dz / ln) * spd
        if not (math.isfinite(vx) and math.isfinite(vy) and math.isfinite(vz)):
            return Vec3(0.0, 0.0, 0.0)
        return Vec3(vx, vy, vz)

    horiz = math.hypot(dx, dz)
    if not math.isfinite(horiz):
        return Vec3(0.0, 0.0, 0.0)
    if horiz < 1e-4:
        return Vec3(0.0, math.copysign(spd, dy) if dy != 0.0 else spd, 0.0)
    v2 = spd * spd
    if not math.isfinite(v2):
        theta = math.atan2(dy, horiz)
    else:
        v4 = v2 * v2
        term = grav * (grav * horiz * horiz + 2.0 * dy * v2)
        disc = v4 - term
        if not math.isfinite(disc):
            theta = math.atan2(dy, horiz)
        elif disc >= 0.0:
            denom = grav * horiz
            if denom > 1e-12 and math.isfinite(denom):
                tan_theta = (v2 - math.sqrt(disc)) / denom
                theta = math.atan(tan_theta) if math.isfinite(tan_theta) else math.atan2(dy, horiz)
            else:
                theta = math.atan2(dy, horiz)
        else:
            theta = math.pi * 0.25
    vh = spd * math.cos(theta)
    vy = spd * math.sin(theta)
    vx = (dx / horiz) * vh
    vz = (dz / horiz) * vh
    if not (math.isfinite(vx) and math.isfinite(vy) and math.isfinite(vz)):
        return Vec3(0.0, 0.0, 0.0)
    return Vec3(vx, vy, vz)


def seed_initial_mobs(sim: SimulationEngine) -> None:
    """초기 스폰 주변(안전지대 외부)에 친숙한 초원 슬라임을 배치한다."""
    offsets = (0.0, -0.55, 0.55, -1.1, 1.1, -1.65, 1.65, -2.2, 2.2, math.pi)
    for _ in range(3):
        base_angle = sim.rng.uniform(0.0, math.tau)
        dist = sim.rng.uniform(11.0, 17.0)
        for delta in offsets:
            angle = base_angle + delta
            mx = int(round(math.cos(angle) * dist))
            mz = int(round(math.sin(angle) * dist))
            if _safe_zone_with_margin(sim, mx + 0.5, mz + 0.5, _MOB_REGULAR_HALF_W + _SAFE_ZONE_MOB_BUFFER) is not None:
                continue
            if spawn_monster(sim, "slime", mx, mz, is_raider=False) is not None:
                break


def spawn_monster(
    sim: SimulationEngine,
    enemy_id: str,
    wx: int,
    wz: int,
    is_raider: bool,
) -> MonsterEntity | None:
    """지형 실제 지표면 높이(수목 제외)에 수중·안전지대 여부를 검증한 뒤 일반 몬스터를 스폰한다."""
    edef = ENEMIES.get(enemy_id)
    if edef is None or edef.is_boss:
        return None
    max_c = int(_MAX_ENTITY_COORD)
    if (
        isinstance(wx, bool)
        or isinstance(wz, bool)
        or not isinstance(wx, int)
        or not isinstance(wz, int)
        or abs(wx) > max_c
        or abs(wz) > max_c
    ):
        return None
    if _safe_zone_with_margin(sim, wx + 0.5, wz + 0.5, _MOB_REGULAR_HALF_W + _SAFE_ZONE_MOB_BUFFER) is not None:
        return None
    sy = sim.world.get_terrain_surface_y(wx, wz)
    if sim.world.is_water(wx, sy, wz):
        return None
    sim._mob_seq += 1
    mob = MonsterEntity(
        entity_id=f"mob_{sim._mob_seq}",
        enemy_id=enemy_id,
        pos=Vec3(wx + 0.5, float(sy) + 0.05, wz + 0.5),
        hp=float(edef.max_hp),
        max_hp=float(edef.max_hp),
        is_raider=is_raider,
    )
    sim.monsters.append(mob)
    return mob


def grant_dawn_flawless_bonus(sim: SimulationEngine, events: list[GameEvent]) -> None:
    """무피격으로 야간 습격을 버틴 경우 경험치와 보급품(인벤 만석 시 드랍)을 지급한다."""
    sim.grant_xp(60, events)
    ration_left = sim.inventory.add_item("ration", 1)
    if ration_left > 0:
        sim.spawn_drop("ration", ration_left, sim.player.pos.copy())
    bonus_ore = "iron_ingot" if sim.clock.day_number <= 1 else "crystal_shard"
    ore_left = sim.inventory.add_item(bonus_ore, 1)
    if ore_left > 0:
        sim.spawn_drop(bonus_ore, ore_left, sim.player.pos.copy())
    events.append(make_event(EventKind.TOAST, text=tr("toast.flawless_raid")))


def handle_day_cycle_events(
    sim: SimulationEngine,
    raid_trigger: bool,
    dawn_trigger: bool,
    was_raid_active: bool,
    was_raid_spawned: bool,
    pre_raid_damage: float,
    events: list[GameEvent],
) -> None:
    """노을 경고, 야간 습격 스폰, 새벽 습격자 퇴각 및 생존/무피격 보상을 처리한다."""
    p = sim.player
    if sim.clock.phase == DayPhase.DUSK and not sim.clock.dusk_warned_today:
        sim.clock.dusk_warned_today = True
        events.append(make_event(EventKind.DUSK_WARNING, day=sim.clock.day_number))

    if raid_trigger:
        if not _is_finite_vec3(p.pos) or _is_in_safe_zone(sim, p.pos.x, p.pos.z):
            sim.clock.raid_active = False
            sim.clock.raid_spawned_today = False
            if _is_finite_vec3(p.pos) and _is_in_safe_zone(sim, p.pos.x, p.pos.z):
                sim._raid_sheltered_in_safe_zone = True
        elif getattr(sim, "_raid_sheltered_in_safe_zone", False) and sim.clock.time_of_day >= 0.87:
            # 야간 중 안전지대 대피 후 새벽 직전(tod >= 0.87) 이탈 시 유예 습격 스폰 자체 생략
            sim.clock.raid_active = False
            sim.clock.raid_spawned_today = False
        else:
            wave = compute_raid_composition(sim.clock.day_number)
            use_anchor = (
                _is_finite_vec3(p.respawn_anchor)
                and not _is_in_safe_zone(sim, p.respawn_anchor.x, p.respawn_anchor.z)
                and math.hypot(p.respawn_anchor.x - p.pos.x, p.respawn_anchor.z - p.pos.z) < 28.0
            )
            anchor = p.respawn_anchor if use_anchor else p.pos
            spawned_count = 0
            for enemy_id in wave:
                mob = None
                base_ang = sim.rng.uniform(0.0, math.tau)
                # 1차: 규정 외곽 반경 [14.0, 21.0]에서 수면·안전지대를 피해 최대 16회 각도/반경 재시도
                for attempt in range(16):
                    ang = base_ang + attempt * (math.tau / 16.0) + sim.rng.uniform(-0.12, 0.12)
                    dist = sim.rng.uniform(14.0, 21.0)
                    sx = int(round(anchor.x + math.cos(ang) * dist))
                    sz = int(round(anchor.z + math.sin(ang) * dist))
                    mob = spawn_monster(sim, enemy_id, sx, sz, is_raider=True)
                    if mob is not None:
                        break
                # 2차 폴백: 강·호수·거점 밀집 지형에서 인접 안전 지상 반경 탐색
                if mob is None:
                    for radius in (12.0, 10.0, 23.0, 8.0, 26.0, 6.0):
                        for step_i in range(16):
                            ang = base_ang + step_i * (math.tau / 16.0)
                            sx = int(round(anchor.x + math.cos(ang) * radius))
                            sz = int(round(anchor.z + math.sin(ang) * radius))
                            mob = spawn_monster(sim, enemy_id, sx, sz, is_raider=True)
                            if mob is not None:
                                break
                        if mob is not None:
                            break
                if mob is not None:
                    spawned_count += 1
            if spawned_count > 0:
                events.append(make_event(EventKind.RAID_START, day=sim.clock.day_number, count=spawned_count))
                events.append(make_event(EventKind.TOAST, text=tr("toast.raid_start", day=sim.clock.day_number, count=spawned_count)))
            else:
                sim.clock.raid_active = False
                sim.clock.raid_spawned_today = False

    if (sim.clock.raid_active or sim.clock.phase == DayPhase.NIGHT) and _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        sim._raid_sheltered_in_safe_zone = True

    if dawn_trigger:
        # 새벽이 오면 보스를 제외한 모든 습격 몬스터를 퇴각시킨다
        sim.monsters = [m for m in sim.monsters if not m.is_raider or m.enemy_id in BOSS_IDS]
        sheltered = bool(getattr(sim, "_raid_sheltered_in_safe_zone", False)) or _is_in_safe_zone(
            sim, p.pos.x, p.pos.z
        )
        sim._raid_sheltered_in_safe_zone = False
        if (was_raid_active or was_raid_spawned) and not sheltered:
            p.raids_survived += 1
            if pre_raid_damage == 0.0:
                grant_dawn_flawless_bonus(sim, events)


def update_ambient_spawns(sim: SimulationEngine, dt: float) -> None:
    """카탈로그의 EnemyDef.biome 데이터를 기반으로 안전지대 외부에 주변 몬스터를 스폰한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None:
        return
    sim._mob_spawn_timer = _finite_or(sim._mob_spawn_timer, 0.0) - safe_dt
    if sim._mob_spawn_timer > 0.0:
        return
    is_night = sim.clock.phase == DayPhase.NIGHT
    sim._mob_spawn_timer = 7.5 if is_night else 11.0
    cap = MAX_AMBIENT_MOBS + (4 if is_night else 0)
    if len(sim.monsters) >= cap:
        return
    p = sim.player
    if not _is_finite_vec3(p.pos) or _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        return
    base_ang = sim.rng.uniform(0.0, math.tau)
    wx = wz = 0
    found = False
    for attempt in range(6):
        ang = base_ang + attempt * (math.tau / 6.0)
        dist = sim.rng.uniform(16.0, 26.0)
        cand_x = int(round(p.pos.x + math.cos(ang) * dist))
        cand_z = int(round(p.pos.z + math.sin(ang) * dist))
        if _safe_zone_with_margin(sim, cand_x + 0.5, cand_z + 0.5, _MOB_REGULAR_HALF_W + _SAFE_ZONE_MOB_BUFFER) is None:
            wx, wz = cand_x, cand_z
            found = True
            break
    if not found:
        return
    biome = sim.world.get_biome(wx, wz)

    if is_night and biome == BiomeId.MEADOW_RIVER:
        eid = "goblin"
    else:
        candidates = [
            enemy_id
            for enemy_id, edef in ENEMIES.items()
            if not edef.is_boss and edef.biome == biome
        ]
        eid = sim.rng.choice(candidates) if candidates else "slime"
    spawn_monster(sim, eid, wx, wz, is_raider=False)


def _is_chunk_loaded(world: object, x: float, z: float) -> bool:
    checker = getattr(world, "is_chunk_loaded_at", None)
    if callable(checker):
        return bool(checker(x, z))
    return True


def _loaded_solid_query(world: Any, blocked: set[tuple[int, int, int]]):
    is_solid_fn = getattr(world, "is_solid_if_loaded", None) or world.is_solid
    if not blocked:
        return is_solid_fn

    def _query(x: int, y: int, z: int) -> bool:
        if (x, y, z) in blocked:
            return True
        return bool(is_solid_fn(x, y, z))

    return _query


def update_monsters(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """일반·습격·보스 몬스터 AI, 질량 기반 넉백 감쇠, 개체군 이동 특성 및 충돌을 갱신한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None:
        return
    dt = safe_dt
    p = sim.player
    player_pos_ok = _is_finite_vec3(p.pos)
    player_safe = _is_in_safe_zone(sim, p.pos.x, p.pos.z) if player_pos_ok else False
    blocked = sim._blocked_structure_cells()
    is_solid = _loaded_solid_query(sim.world, blocked)
    is_water_loaded = getattr(sim.world, "is_water_if_loaded", None) or sim.world.is_water
    get_water_loaded = getattr(sim.world, "get_water_surface_y_if_loaded", None) or sim.world.get_water_surface_y

    for mob in list(sim.monsters):
        edef = ENEMIES[mob.enemy_id]
        mob.hurt_flash = max(0.0, _finite_or(mob.hurt_flash, 0.0) - dt)
        mob.slow_timer = max(0.0, _finite_or(mob.slow_timer, 0.0) - dt)
        mob.attack_cooldown = max(0.0, _finite_or(mob.attack_cooldown, 0.0) - dt)
        mob.hop_timer = max(0.0, _finite_or(mob.hop_timer, 0.0) - dt)
        mob.ai_timer = _finite_or(mob.ai_timer, 0.0) - dt

        if not _is_finite_vec3(mob.pos):
            sim.monsters.remove(mob)
            continue
        if player_pos_ok:
            dist_p = math.hypot(float(p.pos.x) - float(mob.pos.x), float(p.pos.z) - float(mob.pos.z))
        else:
            dist_p = math.inf
        if not (dist_p <= 52.0) and not mob.is_raider and not edef.is_boss:
            sim.monsters.remove(mob)
            continue
        if not _is_chunk_loaded(sim.world, mob.pos.x, mob.pos.z):
            continue
        if not _is_finite_vec3(mob.vel):
            mob.vel = Vec3(0.0, 0.0, 0.0)
        mob.kb_vel_x = clamp(float(mob.kb_vel_x), -64.0, 64.0) if _is_finite_real(mob.kb_vel_x) else 0.0
        mob.kb_vel_z = clamp(float(mob.kb_vel_z), -64.0, 64.0) if _is_finite_real(mob.kb_vel_z) else 0.0

        if edef.is_boss and player_pos_ok:
            update_boss_ai(sim, mob, edef, dt, dist_p, events)

        _mass, _poise, motion_style = get_mob_physics(mob.enemy_id)
        half_w = min(0.95, max(0.36, edef.size[0] * 0.36)) if edef.is_boss else 0.36
        was_grounded = abs(mob.vel.y) <= 1e-4 and collides_aabb(
            Vec3(mob.pos.x, mob.pos.y - 0.08, mob.pos.z), half_w, edef.size[1], is_solid
        )

        if motion_style == "hover":
            submersion, water_top = 0.0, None
        else:
            submersion, water_top = compute_submersion(mob.pos, edef.size[1], sim.world)
        in_water = submersion > 0.0 and water_top is not None

        kb_decay_rate = 9.0 if in_water else (7.5 if was_grounded else 2.5)
        kb_decay = math.exp(-kb_decay_rate * dt)
        mob.kb_vel_x *= kb_decay
        mob.kb_vel_z *= kb_decay
        if math.hypot(mob.kb_vel_x, mob.kb_vel_z) < 0.05:
            mob.kb_vel_x = 0.0
            mob.kb_vel_z = 0.0

        spd_mult = (0.42 if mob.slow_timer > 0.0 else 1.0) * (0.70 if in_water else 1.0)
        if edef.is_boss and mob.telegraph_timer > 0.0:
            spd_mult *= 0.35

        blocking_struct = None
        ai_vx = 0.0
        ai_vz = 0.0
        mob_in_safe = _is_in_safe_zone(sim, mob.pos.x, mob.pos.z)
        if mob.hurt_flash > 0.0:
            ai_vx, ai_vz = 0.0, 0.0
        elif player_pos_ok and not player_safe and not mob_in_safe and (dist_p <= edef.aggro_range or mob.is_raider or edef.is_boss):
            nx, nz = normalize_2d(float(p.pos.x) - float(mob.pos.x), float(p.pos.z) - float(mob.pos.z))
            mob.facing_x, mob.facing_z = nx, nz
            if mob.is_raider and not edef.is_boss:
                blocking_struct = find_blocking_defense_structure(sim, mob, nx, nz, edef.attack_range)
            if blocking_struct is not None:
                ai_vx, ai_vz = 0.0, 0.0
                try_raider_attack_structure(sim, mob, edef, blocking_struct, blocked, events)
            else:
                if dist_p > (edef.attack_range * 0.85):
                    ai_vx = nx * edef.move_speed * spd_mult
                    ai_vz = nz * edef.move_speed * spd_mult
                else:
                    ai_vx, ai_vz = 0.0, 0.0
                if dist_p <= edef.attack_range and mob.attack_cooldown <= 0.0:
                    mob.attack_cooldown = edef.attack_cooldown
                    if edef.is_ranged:
                        src = Vec3(mob.pos.x, mob.pos.y + 0.9, mob.pos.z)
                        dst = Vec3(p.pos.x, p.pos.y + 0.9, p.pos.z)
                        sim._proj_seq += 1
                        sim.projectiles.append(
                            ProjectileEntity(
                                proj_id=f"e_{sim._proj_seq}",
                                owner="enemy",
                                pos=src,
                                vel=aim_velocity_3d(src, dst, 11.0),
                                damage=edef.atk,
                                ttl=1.5,
                                color_hex="#F43F5E",
                                prev_pos=src.copy(),
                                gravity=0.0,
                                drag=0.0,
                                kind="orb",
                            )
                        )
                    elif abs(p.pos.y - mob.pos.y) <= 1.8:
                        melee_knock = 6.5 if edef.is_boss else (5.0 if mob.enemy_id == "rock_golem" else 3.8)
                        sim._damage_player(edef.atk, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=melee_knock)
        else:
            if mob.ai_timer <= 0.0:
                mob.ai_timer = sim.rng.uniform(2.0, 4.5)
                ang = sim.rng.uniform(0.0, math.tau)
                if sim.rng.random() < 0.55:
                    mob.wander_x = math.cos(ang) * edef.move_speed * 0.4
                    mob.wander_z = math.sin(ang) * edef.move_speed * 0.4
                else:
                    mob.wander_x, mob.wander_z = 0.0, 0.0
            near_rec = _safe_zone_with_margin(sim, mob.pos.x, mob.pos.z, half_w + 2.5)
            if near_rec is not None:
                ndx = mob.pos.x - float(near_rec.center_x)
                ndz = mob.pos.z - float(near_rec.center_z)
                ndist = math.hypot(ndx, ndz)
                nux, nuz = (ndx / ndist, ndz / ndist) if (math.isfinite(ndist) and ndist >= 1e-6) else (1.0, 0.0)
                w_in = mob.wander_x * nux + mob.wander_z * nuz
                if w_in < 0.0:
                    mob.wander_x -= 2.0 * w_in * nux
                    mob.wander_z -= 2.0 * w_in * nuz
            water_drag_mult = 0.70 if in_water else 1.0
            ai_vx = mob.wander_x * water_drag_mult
            ai_vz = mob.wander_z * water_drag_mult

        mob.vel.x = ai_vx + mob.kb_vel_x
        mob.vel.z = ai_vz + mob.kb_vel_z

        pred_x = mob.pos.x + mob.vel.x * dt
        pred_z = mob.pos.z + mob.vel.z * dt
        border_margin = half_w + _SAFE_ZONE_MOB_BUFFER
        border_rec = _safe_zone_with_margin(sim, pred_x, pred_z, border_margin)
        if border_rec is not None:
            bdx = mob.pos.x - float(border_rec.center_x)
            bdz = mob.pos.z - float(border_rec.center_z)
            bdist = math.hypot(bdx, bdz)
            bux, buz = (bdx / bdist, bdz / bdist) if (math.isfinite(bdist) and bdist >= 1e-6) else (1.0, 0.0)
            ai_in = ai_vx * bux + ai_vz * buz
            if ai_in < 0.0:
                ai_vx -= ai_in * bux
                ai_vz -= ai_in * buz
            kb_in = mob.kb_vel_x * bux + mob.kb_vel_z * buz
            if kb_in < 0.0:
                mob.kb_vel_x -= kb_in * bux
                mob.kb_vel_z -= kb_in * buz
            w_in = mob.wander_x * bux + mob.wander_z * buz
            if w_in < 0.0:
                mob.wander_x -= 2.0 * w_in * bux
                mob.wander_z -= 2.0 * w_in * buz
            mob.vel.x = ai_vx + mob.kb_vel_x
            mob.vel.z = ai_vz + mob.kb_vel_z

        if motion_style == "hover":
            phase_seed = sum(ord(ch) for ch in mob.entity_id) * 0.17
            base_hover = 0.95 if edef.is_boss else 0.65
            amp = 0.22 if edef.is_boss else 0.18
            omega = 1.9 if edef.is_boss else 2.6
            raw_pt = getattr(sim, "play_seconds", 0.0)
            play_t = math.fmod(float(raw_pt), math.tau / omega) if _is_finite_real(raw_pt) else 0.0
            mob.hover_offset = base_hover + math.sin(play_t * omega + phase_seed) * amp
            bx = math.floor(mob.pos.x)
            bz = math.floor(mob.pos.z)
            floor_y: float | None = None
            start_by = math.floor(mob.pos.y + 0.25)
            min_by = max(0, math.floor(mob.pos.y) - 4)
            for by in range(start_by, min_by - 1, -1):
                if is_solid(bx, by, bz):
                    floor_y = float(by + 1)
                    break
                if is_water_loaded(bx, by, bz):
                    wy = get_water_loaded(bx, by, bz)
                    floor_y = wy if wy is not None else float(by) + WATER_SURFACE_OFFSET
                    break
            if floor_y is not None:
                target_y = floor_y + mob.hover_offset
                spring = 7.0 if mob.hurt_flash > 0.0 else 14.0
                mob.vel.y = clamp(mob.vel.y + ((target_y - mob.pos.y) * spring - mob.vel.y * 5.0) * dt, -6.0, 6.0)
            else:
                mob.vel.y = max(-6.0, mob.vel.y - GRAVITY * 0.35 * dt)
        elif in_water and water_top is not None:
            mob.hover_offset = 0.0
            if mob.vel.y < -2.5 and dist_p <= 20.0:
                _emit_cue(
                    sim,
                    PhysicsCue(
                        kind="water_splash",
                        pos=Vec3(mob.pos.x, water_top, mob.pos.z),
                        normal=Vec3(0.0, 1.0, 0.0),
                        vel=Vec3(0.0, min(3.5, abs(mob.vel.y) * 0.4), 0.0),
                        intensity=clamp(abs(mob.vel.y) / 10.0, 0.35, 1.2),
                        material="water",
                        color_hex="#3098D6",
                        radius=0.55,
                    ),
                )
            wave_h, _, _ = sample_water_wave(mob.pos.x, mob.pos.z, sim.play_seconds)
            target_y = water_top + wave_h - edef.size[1] * 0.55
            mob.vel.y = clamp(mob.vel.y + ((target_y - mob.pos.y) * 16.0 - mob.vel.y * 4.5) * dt, -4.0, 4.5)
        else:
            mob.hover_offset = 0.0
            # 습격자는 닫힌 문·목재/석재 성벽을 뛰어넘지 않고 공격으로 돌파한다
            ledge_jumped = False
            if mob.hurt_flash <= 0.0 and blocking_struct is None and (abs(mob.vel.x) > 0.2 or abs(mob.vel.z) > 0.2):
                fx = math.floor(mob.pos.x + (mob.facing_x * 0.7))
                fz = math.floor(mob.pos.z + (mob.facing_z * 0.7))
                fy = math.floor(mob.pos.y + 0.2)
                st_ahead = sim.structures.get((fx, fy, fz))
                is_defense_wall = (
                    mob.is_raider
                    and st_ahead is not None
                    and st_ahead.structure_type in DESTRUCTIBLE_DEFENSE_TYPES
                    and not (st_ahead.structure_type == "wood_door" and st_ahead.is_open)
                )
                if not is_defense_wall and is_solid(fx, fy, fz) and not is_solid(fx, fy + 1, fz) and was_grounded:
                    mob.vel.y = 7.4
                    ledge_jumped = True
            if (
                not ledge_jumped
                and motion_style == "hop"
                and was_grounded
                and mob.hurt_flash <= 0.0
                and blocking_struct is None
                and mob.hop_timer <= 0.0
                and math.hypot(ai_vx, ai_vz) > 0.25
            ):
                mob.vel.y = 5.0
                mob.hop_timer = 0.75
                if dist_p <= 16.0:
                    _emit_cue(
                        sim,
                        PhysicsCue(
                            kind="jump",
                            pos=mob.pos.copy(),
                            normal=Vec3(0.0, 1.0, 0.0),
                            vel=Vec3(ai_vx * 0.25, 2.0, ai_vz * 0.25),
                            intensity=0.45,
                            material="slime",
                            color_hex=edef.body_color,
                            radius=0.35,
                        ),
                    )
            mob.vel.y = max(-24.0, mob.vel.y - GRAVITY * dt)

        res = move_and_collide_detailed(
            mob.pos,
            mob.vel,
            dt,
            half_w,
            edef.size[1],
            is_solid,
            was_on_ground=was_grounded,
        )
        if res.hit_x:
            mob.kb_vel_x = 0.0
        if res.hit_z:
            mob.kb_vel_z = 0.0
        if res.landed and res.land_speed > 5.0 and motion_style == "heavy" and dist_p <= 24.0:
            smat = get_surface_material(
                sim.world.get_block_if_loaded(
                    math.floor(mob.pos.x),
                    math.floor(mob.pos.y - 0.1),
                    math.floor(mob.pos.z),
                )
            )
            _emit_cue(
                sim,
                PhysicsCue(
                    kind="land",
                    pos=mob.pos.copy(),
                    normal=Vec3(0.0, 1.0, 0.0),
                    vel=Vec3(0.0, -res.land_speed, 0.0),
                    intensity=clamp(res.land_speed / 10.0, 0.4, 1.0),
                    material=smat.name,
                    color_hex=smat.color_hex,
                    radius=half_w * 1.4,
                ),
            )
        repel_monster_out_of_safe_zone(sim, mob, extra_margin=_SAFE_ZONE_MOB_BUFFER)


def use_summon_item(sim: SimulationEngine, boss_id: str, events: list[GameEvent]) -> None:
    """보스 소환 아이템을 소비해 보스를 소환한다(안전지대·이미 활성 보스가 있으면 차단)."""
    if not _is_finite_vec3(sim.player.pos):
        return
    edef = ENEMIES.get(boss_id)
    if edef is None or not edef.is_boss:
        return
    if any(m.enemy_id in BOSS_IDS for m in sim.monsters):
        events.append(make_event(EventKind.TOAST, text=tr("toast.boss_already_active")))
        return
    if _is_in_safe_zone(sim, sim.player.pos.x, sim.player.pos.z):
        _emit_safe_zone_no_combat_toast(sim, events, force=True)
        return
    if not sim.inventory.consume_slot("hotbar", sim.player.active_hotbar, 1):
        return
    summon_boss(sim, boss_id, events)


def _find_clear_boss_spawn(
    sim: SimulationEngine,
    target_x: int,
    target_z: int,
    edef: EnemyDef,
) -> Vec3:
    """보스 실제 AABB(half_w, height)가 나뭇잎·지형·구조물·안전지대와 겹치지 않는 소환 좌표를 탐색한다."""
    half_w = min(0.95, max(0.36, edef.size[0] * 0.36))
    height = float(edef.size[1])
    max_spawn_y = float(WORLD_HEIGHT) - height - 0.5
    blocked = sim._blocked_structure_cells()
    is_solid = default_solid_query(sim.world, blocked)
    _, _, motion_style = get_mob_physics(edef.enemy_id)

    safe_margin = half_w + _SAFE_ZONE_MOB_BUFFER
    rec = _safe_zone_with_margin(sim, target_x + 0.5, target_z + 0.5, safe_margin + 0.5)
    if rec is not None:
        dx = (target_x + 0.5) - float(rec.center_x)
        dz = (target_z + 0.5) - float(rec.center_z)
        dist = math.hypot(dx, dz)
        if not math.isfinite(dist) or dist < 1e-6:
            dx = sim.player.pos.x - float(rec.center_x)
            dz = sim.player.pos.z - float(rec.center_z)
            dist = math.hypot(dx, dz)
        ux, uz = (dx / dist, dz / dist) if (math.isfinite(dist) and dist >= 1e-6) else (1.0, 0.0)
        push_r = rec.safe_radius + half_w + 2.0
        target_x = int(round(rec.center_x + ux * push_r))
        target_z = int(round(rec.center_z + uz * push_r))

    offsets: list[tuple[int, int]] = []
    for dz in range(-6, 7):
        for dx in range(-6, 7):
            if dx * dx + dz * dz <= 36:
                offsets.append((dx, dz))
    offsets.sort(key=lambda pair: (pair[0] * pair[0] + pair[1] * pair[1], abs(pair[0]), abs(pair[1])))

    # 1차: 평지 육지(dy=0) → 1블록 단차 육지(dy=1) → 수면/연안(dy=0,1) 순으로 충돌 자유 위치 탐색
    for allow_water, dys in ((False, (0,)), (False, (1,)), (True, (0, 1))):
        for dx, dz in offsets:
            cx = target_x + dx
            cz = target_z + dz
            if _safe_zone_with_margin(sim, cx + 0.5, cz + 0.5, safe_margin) is not None:
                continue
            sy = sim.world.get_terrain_surface_y(cx, cz)
            if not allow_water and sim.world.is_water(cx, sy, cz):
                continue
            for dy in dys:
                cand_y = float(sy + dy) + 0.1
                if cand_y > max_spawn_y:
                    continue
                cand = Vec3(cx + 0.5, cand_y, cz + 0.5)
                if not collides_aabb(cand, half_w, height, is_solid):
                    return cand

    # 2차: 밀집 숲 수관이나 협곡에서 수직 여유 확보(부유 보스 포함)
    max_dy = 12 if motion_style == "hover" else 10
    for dx, dz in offsets:
        cx = target_x + dx
        cz = target_z + dz
        if _safe_zone_with_margin(sim, cx + 0.5, cz + 0.5, safe_margin) is not None:
            continue
        sy = sim.world.get_terrain_surface_y(cx, cz)
        for dy in range(2, max_dy + 1):
            cand_y = float(sy + dy) + 0.1
            if cand_y > max_spawn_y:
                break
            cand = Vec3(cx + 0.5, cand_y, cz + 0.5)
            if not collides_aabb(cand, half_w, height, is_solid):
                return cand

    sy0 = sim.world.get_terrain_surface_y(target_x, target_z)
    return Vec3(target_x + 0.5, min(max_spawn_y, float(sy0) + 0.1), target_z + 0.5)


def summon_boss(sim: SimulationEngine, boss_id: str, events: list[GameEvent]) -> MonsterEntity | None:
    """보스를 실제 AABB 충돌 검증을 통과한 지형 위치에 소환하고 고유 바이옴 소환 시 공명 보너스를 부여한다."""
    edef = ENEMIES.get(boss_id)
    if edef is None or not edef.is_boss:
        return None
    p = sim.player
    if not _is_finite_vec3(p.pos):
        return None
    if _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        _emit_safe_zone_no_combat_toast(sim, events)
        return None
    fx, fz = normalize_2d(_finite_or(p.facing_x, 0.0), _finite_or(p.facing_z, 1.0))
    if not (math.isfinite(fx) and math.isfinite(fz)) or (fx == 0.0 and fz == 0.0):
        fx, fz = 0.0, 1.0
    bx = int(round(float(p.pos.x) + fx * 12.0))
    bz = int(round(float(p.pos.z) + fz * 12.0))
    spawn_pos = _find_clear_boss_spawn(sim, bx, bz, edef)
    sim._mob_seq += 1
    boss = MonsterEntity(
        entity_id=f"boss_{sim._mob_seq}",
        enemy_id=boss_id,
        pos=spawn_pos,
        hp=float(edef.max_hp),
        max_hp=float(edef.max_hp),
        boss_phase=1,
        boss_skill_timer=4.5,
    )
    sim.monsters.append(boss)
    bname = tr(edef.name_key)
    player_biome = sim.world.get_biome(int(math.floor(p.pos.x)), int(math.floor(p.pos.z)))
    native_biome = edef.biome is not None and player_biome == edef.biome

    toast_text = tr("toast.boss_spawn", name=bname)
    if native_biome:
        p.buff_attack_mult, p.buff_attack_timer = apply_timed_buff(
            p.buff_attack_mult, p.buff_attack_timer, 1.10, 20.0
        )
        sim.grant_xp(50, events)
        left = sim.inventory.add_item("crystal_shard", 1)
        if left > 0:
            sim.spawn_drop("crystal_shard", left, p.pos.copy())
        toast_text = f"{toast_text}{tr('label.boss_resonance_suffix')}"

    events.append(make_event(EventKind.BOSS_SPAWN, enemy_id=boss_id, pos=boss.pos.to_list(), native_biome=native_biome))
    events.append(make_event(EventKind.TOAST, text=toast_text))
    return boss


def update_boss_ai(
    sim: SimulationEngine,
    mob: MonsterEntity,
    edef: EnemyDef,
    dt: float,
    dist_p: float,
    events: list[GameEvent],
) -> None:
    """보스 2페이즈 전환, 광역 예고(텔레그래프), 충격파 넉백 및 탄도 탄막을 갱신한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None or not _is_finite_real(dist_p):
        return
    dt = safe_dt
    dist_p = float(dist_p)
    p = sim.player
    if not (_is_finite_vec3(p.pos) and _is_finite_vec3(mob.pos)):
        return
    if _is_in_safe_zone(sim, p.pos.x, p.pos.z) or _safe_zone_with_margin(sim, mob.pos.x, mob.pos.z, 0.0) is not None:
        mob.telegraph_timer = 0.0
        mob.telegraph_radius = 0.0
        mob.attack_windup = 0.0
        return
    dy_p = abs(float(p.pos.y) - float(mob.pos.y))
    if mob.boss_phase == 1 and mob.hp <= mob.max_hp * 0.5:
        mob.boss_phase = 2
        mob.boss_skill_timer = 1.5
        mob.telegraph_timer = 0.0
        mob.telegraph_radius = 0.0
        mob.attack_windup = 0.0
        events.append(make_event(EventKind.BOSS_AOE, enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=5.0))
        events.append(make_event(EventKind.TOAST, text=tr("toast.boss_phase2", name=tr(edef.name_key))))
        if dist_p <= 5.0 and dy_p <= 3.5 and p.dash_inv_timer <= 0.0:
            kx, kz = normalize_2d(p.pos.x - mob.pos.x, p.pos.z - mob.pos.z)
            if kx == 0.0 and kz == 0.0:
                kx, kz = 1.0, 0.0
            mag = 7.5 * (1.0 - 0.45 * (dist_p / 5.0))
            base_ix = _finite_or(p.impulse_x, 0.0)
            base_iz = _finite_or(p.impulse_z, 0.0)
            p.impulse_x = clamp(base_ix + kx * mag, -16.0, 16.0)
            p.impulse_z = clamp(base_iz + kz * mag, -16.0, 16.0)

    aoe_radius = _BOSS_AOE_RADIUS.get(mob.enemy_id, 4.0)
    mob.boss_skill_timer = _finite_or(mob.boss_skill_timer, 4.2) - dt
    if mob.boss_skill_timer > 0.0:
        if mob.boss_skill_timer <= BOSS_TELEGRAPH_LEAD:
            if mob.telegraph_timer <= 0.0:
                _emit_cue(
                    sim,
                    PhysicsCue(
                        kind="telegraph",
                        pos=mob.pos.copy(),
                        normal=Vec3(0.0, 1.0, 0.0),
                        intensity=1.0 if mob.boss_phase == 2 else 0.8,
                        material="boss",
                        color_hex=edef.body_color,
                        radius=aoe_radius,
                    ),
                )
            mob.telegraph_timer = mob.boss_skill_timer
            mob.telegraph_radius = aoe_radius
            mob.attack_windup = clamp(1.0 - (mob.boss_skill_timer / BOSS_TELEGRAPH_LEAD), 0.0, 1.0)
        else:
            mob.telegraph_timer = 0.0
            mob.telegraph_radius = 0.0
            mob.attack_windup = 0.0
        return

    mob.telegraph_timer = 0.0
    mob.telegraph_radius = 0.0
    mob.attack_windup = 0.0
    mob.boss_skill_timer = 4.2 if mob.boss_phase == 2 else 6.2
    player_center = Vec3(p.pos.x, p.pos.y + 0.9, p.pos.z)
    if mob.enemy_id == "forest_guardian":
        events.append(make_event(EventKind.BOSS_AOE, enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=4.5))
        if dist_p <= 4.5 and dy_p <= 3.5:
            sim._damage_player(edef.atk * 1.25, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=7.5)
        if mob.boss_phase == 2 and len(sim.monsters) < 16:
            for offset_x in (-3, 3):
                minion_id = "goblin" if offset_x > 0 else "slime"
                if spawn_monster(sim, minion_id, int(mob.pos.x) + offset_x, int(mob.pos.z), is_raider=True) is None:
                    spawn_monster(sim, minion_id, int(mob.pos.x) - offset_x, int(mob.pos.z), is_raider=True)
    elif mob.enemy_id == "mountain_golem_boss":
        events.append(make_event(EventKind.BOSS_AOE, enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=4.2))
        if dist_p <= 4.2 and dy_p <= 3.5:
            sim._damage_player(edef.atk * 1.3, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=9.0)
        if mob.boss_phase == 2:
            src = Vec3(mob.pos.x, mob.pos.y + 1.4, mob.pos.z)
            for delta in (-0.38, 0.0, 0.38):
                sim._proj_seq += 1
                sim.projectiles.append(
                    ProjectileEntity(
                        proj_id=f"b_{sim._proj_seq}",
                        owner="enemy",
                        pos=src.copy(),
                        vel=aim_velocity_3d(src, player_center, 12.0, spread_yaw=delta, gravity=9.0),
                        damage=int(edef.atk * 0.85),
                        ttl=2.4,
                        color_hex="#94A3B8",
                        prev_pos=src.copy(),
                        gravity=9.0,
                        drag=0.0,
                        kind="boulder",
                    )
                )
    elif mob.enemy_id == "crystal_lord":
        src = Vec3(mob.pos.x, mob.pos.y + 1.6, mob.pos.z)
        spread = (-0.5, -0.25, 0.0, 0.25, 0.5) if mob.boss_phase == 2 else (-0.25, 0.0, 0.25)
        for delta in spread:
            sim._proj_seq += 1
            sim.projectiles.append(
                ProjectileEntity(
                    proj_id=f"b_{sim._proj_seq}",
                    owner="enemy",
                    pos=src.copy(),
                    vel=aim_velocity_3d(src, player_center, 13.5, spread_yaw=delta),
                    damage=int(edef.atk * 0.9),
                    ttl=2.2,
                    color_hex="#A78BFA",
                    prev_pos=src.copy(),
                    gravity=0.0,
                    drag=0.0,
                    kind="orb",
                )
            )
        events.append(make_event(EventKind.BOSS_AOE, enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=3.5))
        if dist_p <= 3.5 and dy_p <= 3.5 and p.dash_inv_timer <= 0.0:
            kx, kz = normalize_2d(p.pos.x - mob.pos.x, p.pos.z - mob.pos.z)
            if kx == 0.0 and kz == 0.0:
                kx, kz = 1.0, 0.0
            base_ix = _finite_or(p.impulse_x, 0.0)
            base_iz = _finite_or(p.impulse_z, 0.0)
            p.impulse_x = clamp(base_ix + kx * 6.5, -16.0, 16.0)
            p.impulse_z = clamp(base_iz + kz * 6.5, -16.0, 16.0)
        if mob.boss_phase == 2 and len(sim.monsters) < 16:
            if spawn_monster(sim, "crystal_wisp", int(mob.pos.x) + 4, int(mob.pos.z), is_raider=True) is None:
                spawn_monster(sim, "crystal_wisp", int(mob.pos.x) - 4, int(mob.pos.z), is_raider=True)


def active_boss(sim: SimulationEngine, max_dist: float = 60.0) -> MonsterEntity | None:
    """플레이어 반경 max_dist 내 활성 보스를 반환한다(없거나 비유한·음수·비수치 거리면 None)."""
    if isinstance(max_dist, bool) or not isinstance(max_dist, (int, float)):
        return None
    try:
        limit = float(max_dist)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(limit) or limit < 0.0:
        return None
    p = sim.player.pos
    for mob in sim.monsters:
        if mob.enemy_id in BOSS_IDS:
            try:
                dist = math.hypot(mob.pos.x - p.x, mob.pos.z - p.z)
            except (TypeError, ValueError, OverflowError):
                continue
            if dist <= limit:
                return mob
    return None


def _placed_pedestal_types(sim: SimulationEngine) -> set[str]:
    return {
        st.structure_type
        for st in sim.structures.values()
        if st.structure_type in PEDESTAL_BOSS_MAP
    }


def on_pedestal_placed(
    sim: SimulationEngine,
    structure_type: str,
    prev_placed_count: int,
    events: list[GameEvent],
) -> None:
    """증표 제단 배치 시 TROPHY_PLACED 이벤트와 챔피언 완성 토스트를 발행한다."""
    boss_id = PEDESTAL_BOSS_MAP.get(structure_type)
    if boss_id is None:
        return
    placed_count = len(_placed_pedestal_types(sim))
    events.append(
        make_event(
            EventKind.TROPHY_PLACED,
            pedestal_id=structure_type,
            boss_id=boss_id,
            placed_count=placed_count,
        )
    )
    events.append(
        make_event(
            EventKind.TOAST,
            text=tr("toast.trophy_placed", name=tr(STRUCTURES[structure_type].name_key), count=placed_count),
        )
    )
    if placed_count == len(PEDESTAL_BOSS_MAP) and prev_placed_count < len(PEDESTAL_BOSS_MAP):
        events.append(make_event(EventKind.TOAST, text=tr("toast.trophy_champion")))


def trophy_buff_summary(sim: SimulationEngine) -> dict[str, float]:
    """배치된 증표 제단에 따른 파생 가호 보너스를 계산한다(원본 스탯 미변조)."""
    placed = _placed_pedestal_types(sim)
    summary: dict[str, float] = {
        "max_hp_bonus": 0.0,
        "defense_bonus": 0.0,
        "attack_bonus": 0.0,
        "champion": 0.0,
    }
    for ped_id in placed:
        for key, val in PEDESTAL_AURAS.get(ped_id, {}).items():
            summary[key] += val
    if PEDESTAL_BOSS_MAP and len(placed) >= len(PEDESTAL_BOSS_MAP):
        summary["champion"] = 1.0
        for key, val in CHAMPION_BONUS.items():
            summary[key] += val
    return summary


def boss_progress(sim: SimulationEngine, status_cls: type[Any]) -> list[BossStatus]:
    """카탈로그 기반 보스 토벌 및 제단 배치 진행도를 반환한다."""
    placed = _placed_pedestal_types(sim)
    defeated = set(sim.player.defeated_bosses)
    return [
        status_cls(
            boss_id=bid,
            biome_id=biome_id,
            totem_item_id=totem_id,
            pedestal_item_id=ped_id,
            defeated=(bid in defeated),
            pedestal_placed=(ped_id in placed),
        )
        for bid, biome_id, totem_id, ped_id in PEDESTAL_SPECS
    ]


def kill_monster(sim: SimulationEngine, mob: MonsterEntity, events: list[GameEvent]) -> None:
    """몬스터 처치 보상 드랍, 경험치 및 보스 토벌 상태를 갱신한다."""
    if mob in sim.monsters:
        sim.monsters.remove(mob)
    edef = ENEMIES[mob.enemy_id]
    for drop_id, drop_qty, prob in edef.drops:
        if sim.rng.random() <= prob:
            sim.spawn_drop(drop_id, drop_qty, mob.pos.copy())
    sim.grant_xp(edef.xp_reward, events)
    if edef.is_boss:
        bname = tr(edef.name_key)
        events.append(make_event(EventKind.BOSS_DEFEATED, enemy_id=edef.enemy_id, pos=mob.pos.to_list()))
        events.append(make_event(EventKind.TOAST, text=tr("toast.boss_defeated", name=bname)))
        if edef.enemy_id not in sim.player.defeated_bosses:
            sim.player.defeated_bosses.append(edef.enemy_id)
        if not (BOSS_IDS - set(sim.player.defeated_bosses)):
            events.append(make_event(EventKind.TOAST, text=tr("toast.all_bosses_cleared")))


def perform_attack(sim: SimulationEngine, is_heavy: bool, events: list[GameEvent]) -> None:
    """근접 콤보 부채꼴 또는 원거리 투사체 공격을 수행한다."""
    p = sim.player
    if not _is_finite_vec3(p.pos):
        return
    if _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        _emit_safe_zone_no_combat_toast(sim, events)
        return
    if p.attack_cooldown > 0.0:
        return
    weapon_atk, kind, speed, rng_dist, stam_cost = sim.effective_weapon()
    req_stam = HEAVY_STAMINA_COST if is_heavy else stam_cost
    if req_stam > 0.0 and p.stamina < req_stam:
        events.append(make_event(EventKind.TOAST, text=tr("toast.no_stamina")))
        return
    p.stamina = max(0.0, p.stamina - req_stam)
    p.out_of_combat_timer = 0.0
    step = p.combo_step
    combo_mult, atk_mult = COMBO_MULTS[step], (HEAVY_ATTACK_MULT if is_heavy else 1.0)
    p.attack_cooldown = speed * (1.28 if is_heavy else 1.0)
    p.combo_step, p.combo_timer = (step + 1) % 3, COMBO_WINDOW
    events.append(make_event(EventKind.ATTACK_SWING, weapon_kind=kind, combo_step=step, is_heavy=is_heavy))

    atk_buff = p.buff_attack_mult if p.buff_attack_timer > 0.0 else 1.0
    fx, fz = normalize_2d(_finite_or(p.facing_x, 0.0), _finite_or(p.facing_z, 1.0))
    if fx == 0.0 and fz == 0.0:
        fx, fz = 0.0, 1.0
    if kind in ("weapon_bow", "weapon_staff"):
        raw_dmg = float(p.base_attack + weapon_atk) * combo_mult * atk_mult * atk_buff
        is_bow = kind == "weapon_bow"
        spd = 20.0 if is_bow else 14.0
        spawn_pos = Vec3(float(p.pos.x) + fx * 0.7, float(p.pos.y) + 1.15, float(p.pos.z) + fz * 0.7)
        sim._proj_seq += 1
        sim.projectiles.append(
            ProjectileEntity(
                proj_id=f"p_{sim._proj_seq}",
                owner="player",
                pos=spawn_pos,
                vel=Vec3(fx * spd, 0.90 if is_bow else 0.0, fz * spd),
                damage=max(1, round(raw_dmg)),
                ttl=rng_dist / spd,
                splash_radius=0.0 if is_bow else 1.6,
                color_hex="#FDE047" if is_bow else "#A78BFA",
                raw_damage=raw_dmg,
                apply_defense=True,
                prev_pos=spawn_pos.copy(),
                gravity=4.2 if is_bow else 0.0,
                drag=0.0,
                kind="arrow" if is_bow else "orb",
            )
        )
        return

    arc_deg = 140.0 if kind == "weapon_axe" else 120.0
    hit_stop = COMBO_HIT_STOP[step]
    knock = COMBO_KNOCKBACK[step] * (1.25 if is_heavy else 1.0)
    px, py, pz = float(p.pos.x), float(p.pos.y), float(p.pos.z)
    for mob in list(sim.monsters):
        if not _is_finite_vec3(mob.pos):
            continue
        if abs(float(mob.pos.y) - py) > 2.2:
            continue
        if in_melee_arc(px, pz, fx, fz, float(mob.pos.x), float(mob.pos.z), rng_dist, arc_deg):
            dmg = compute_damage(
                p.base_attack, weapon_atk, ENEMIES[mob.enemy_id].defense,
                combo_mult=combo_mult, attack_type_mult=atk_mult, buff_mult=atk_buff,
            )
            damage_monster(sim, mob, dmg, knock, px, pz, hit_stop, step == 2 or is_heavy, events)


def cast_skill(sim: SimulationEngine, skill_id: str, events: list[GameEvent]) -> None:
    """전투 스킬을 발동한다(vital_surge는 독립 공격/이동 버프 타이머 갱신)."""
    sdef = SKILLS[skill_id]
    p = sim.player
    if not _is_finite_vec3(p.pos):
        return
    if sdef.damage_mult > 0.0 and _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        _emit_safe_zone_no_combat_toast(sim, events)
        return
    if p.skill_cooldowns.get(skill_id, 0.0) > 0.0:
        events.append(make_event(EventKind.TOAST, text=tr("toast.skill_cd")))
        return
    if p.stamina < sdef.stamina_cost:
        events.append(make_event(EventKind.TOAST, text=tr("toast.no_stamina")))
        return
    p.stamina -= sdef.stamina_cost
    p.skill_cooldowns[skill_id] = sdef.cooldown
    p.out_of_combat_timer = 0.0
    events.append(make_event(EventKind.SKILL_CAST, skill_id=skill_id, pos=p.pos.to_list(), radius=sdef.radius))

    if skill_id == "vital_surge":
        max_hp = sim.effective_max_hp()
        p.hp = min(max_hp, p.hp + max_hp * sdef.heal_ratio)
        p.buff_attack_mult, p.buff_attack_timer = apply_timed_buff(
            p.buff_attack_mult, p.buff_attack_timer, sdef.buff_mult, sdef.buff_duration
        )
        p.buff_speed_mult, p.buff_speed_timer = apply_timed_buff(
            p.buff_speed_mult, p.buff_speed_timer, sdef.buff_mult, sdef.buff_duration
        )
        return

    weapon_atk = sim.effective_weapon()[0]
    atk_buff = p.buff_attack_mult if p.buff_attack_timer > 0.0 else 1.0
    for mob in list(sim.monsters):
        if not _is_finite_vec3(mob.pos):
            continue
        dist = math.hypot(mob.pos.x - p.pos.x, mob.pos.z - p.pos.z)
        if dist <= sdef.radius and abs(mob.pos.y - p.pos.y) <= 2.6:
            dmg = compute_damage(
                p.base_attack, weapon_atk, ENEMIES[mob.enemy_id].defense,
                combo_mult=1.0, attack_type_mult=sdef.damage_mult, buff_mult=atk_buff,
            )
            if skill_id == "ground_slam":
                radial = clamp(1.0 - 0.55 * (dist / max(0.5, sdef.radius)), 0.45, 1.0)
                knock = sdef.knockback * radial
                extra_lift = 1.4 * radial
            else:
                knock = sdef.knockback
                extra_lift = 0.0
            damage_monster(
                sim, mob, dmg, knock, p.pos.x, p.pos.z, 0.055, True, events, extra_lift=extra_lift
            )


def damage_monster(
    sim: SimulationEngine,
    mob: MonsterEntity,
    dmg: int,
    knock: float,
    src_x: float,
    src_z: float,
    hit_stop: float,
    is_crit: bool,
    events: list[GameEvent],
    *,
    extra_lift: float = 0.0,
) -> None:
    """몬스터에 피해·질량/강인도 기반 넉백을 적용하고 처치 시 kill_monster를 호출한다."""
    if not _is_finite_real(dmg):
        return
    if _is_finite_vec3(mob.pos) and _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
        return
    if _is_finite_real(src_x) and _is_finite_real(src_z) and _is_in_safe_zone(sim, float(src_x), float(src_z)):
        return
    if not _is_finite_real(mob.hp):
        mob.hp = 0.0
    safe_dmg = max(0, min(1_000_000_000, int(round(float(dmg)))))
    mob.hp -= safe_dmg
    mob.hurt_flash = 0.12
    mass, poise, _style = get_mob_physics(mob.enemy_id)
    safe_knock = clamp(float(knock), 0.0, 32.0) if _is_finite_real(knock) else 0.0
    if _is_finite_real(src_x) and _is_finite_real(src_z) and _is_finite_vec3(mob.pos):
        kx, kz = normalize_2d(mob.pos.x - float(src_x), mob.pos.z - float(src_z))
    else:
        kx, kz = 0.0, 0.0
    if kx == 0.0 and kz == 0.0 and safe_knock > 0.0:
        kx, kz = normalize_2d(-mob.facing_x, -mob.facing_z)
        if kx == 0.0 and kz == 0.0:
            kx, kz = 1.0, 0.0
    eff_knock = min(32.0, safe_knock / max(0.5, mass))
    mob.kb_vel_x = kx * eff_knock
    mob.kb_vel_z = kz * eff_knock
    mob.vel.x = mob.kb_vel_x
    mob.vel.z = mob.kb_vel_z
    if safe_knock > 0.0:
        safe_lift = clamp(float(extra_lift), 0.0, 16.0) if _is_finite_real(extra_lift) else 0.0
        base_lift = (2.8 if is_crit else 2.2) + safe_lift
        lift = base_lift * clamp(1.0 / max(0.6, poise), 0.20, 1.35)
        cur_vy = _finite_or(mob.vel.y, 0.0)
        mob.vel.y = max(cur_vy, lift)
    safe_hit_stop = clamp(float(hit_stop), 0.0, 0.5) if _is_finite_real(hit_stop) else 0.0
    events.append(
        make_event(
            EventKind.HIT,
            pos=mob.pos.to_list(),
            damage=safe_dmg,
            is_crit=is_crit,
            hit_stop=safe_hit_stop,
            is_enemy=True,
            knock_dir=[round(kx, 4), round(kz, 4)],
            knock_mag=round(eff_knock, 4),
        )
    )
    if mob.hp <= 0.0:
        kill_monster(sim, mob, events)


def damage_player(
    sim: SimulationEngine,
    raw_atk: float,
    events: list[GameEvent],
    *,
    src_x: float | None = None,
    src_z: float | None = None,
    knock: float = 0.0,
) -> None:
    """방어력을 경감해 플레이어에게 피해·방향성 넉백을 적용하고 습격 피격량을 누적한다."""
    if not _is_finite_real(raw_atk):
        return
    p = sim.player
    if _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        return
    if (
        src_x is not None
        and src_z is not None
        and _is_finite_real(src_x)
        and _is_finite_real(src_z)
        and _is_in_safe_zone(sim, float(src_x), float(src_z))
    ):
        return
    if p.dash_inv_timer > 0.0 or p.hit_inv_timer > 0.0:
        return
    dmg = compute_damage(raw_atk, 0.0, sim.effective_armor_defense())
    cur_hp = _finite_or(p.hp, 0.0)
    p.hp = max(0.0, cur_hp - dmg)
    p.hit_inv_timer = HIT_INV_DURATION
    p.out_of_combat_timer = 0.0
    if sim.clock.raid_active:
        sim.clock.raid_damage_taken += dmg
    payload: dict[str, Any] = {"damage": dmg, "pos": p.pos.to_list()}
    if (
        src_x is not None and src_z is not None
        and _is_finite_real(src_x)
        and _is_finite_real(src_z)
        and _is_finite_real(knock)
        and float(knock) > 0.0
    ):
        if _is_finite_real(p.pos.x) and _is_finite_real(p.pos.z):
            kx, kz = normalize_2d(float(p.pos.x) - float(src_x), float(p.pos.z) - float(src_z))
        else:
            kx, kz = 0.0, 0.0
        if kx == 0.0 and kz == 0.0:
            kx, kz = normalize_2d(-_finite_or(p.facing_x, 0.0), -_finite_or(p.facing_z, 0.0))
            if kx == 0.0 and kz == 0.0:
                kx, kz = 1.0, 0.0
        eff_k = clamp(float(knock), 0.0, 14.0)
        base_ix = _finite_or(p.impulse_x, 0.0)
        base_iz = _finite_or(p.impulse_z, 0.0)
        p.impulse_x = clamp(base_ix + kx * eff_k, -16.0, 16.0)
        p.impulse_z = clamp(base_iz + kz * eff_k, -16.0, 16.0)
        if eff_k >= 5.0 and p.on_ground and p.riding_vehicle_id is None:
            p.vel.y = max(_finite_or(p.vel.y, 0.0), 2.6)
        payload["knock_dir"] = [round(kx, 4), round(kz, 4)]
        payload["knock_mag"] = round(eff_k, 4)
    events.append(make_event(EventKind.PLAYER_HURT, **payload))


def update_projectiles(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """플레이어·포탑·적 투사체의 탄도 이동, DDA 법선 충돌, 수면 스플래시 및 피해를 갱신한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None:
        return
    dt = safe_dt
    prune_proj_ignore_cells(sim)
    p = sim.player
    blocked = sim._blocked_structure_cells()
    ignore_map = getattr(sim, "_proj_ignore_cells", None)
    has_ignore_map = isinstance(ignore_map, dict)
    is_loaded = getattr(sim.world, "is_chunk_loaded_at", None)
    check_loaded = callable(is_loaded)
    is_water_fn = getattr(sim.world, "is_water_if_loaded", sim.world.is_water)
    water_y_fn = getattr(sim.world, "get_water_surface_y_if_loaded", sim.world.get_water_surface_y)
    is_solid_fn = getattr(sim.world, "is_solid_if_loaded", sim.world.is_solid)
    get_block_fn = getattr(sim.world, "get_block_if_loaded", sim.world.get_block)
    for proj in list(sim.projectiles):
        proj_key = id(proj)
        if (
            not _is_finite_vec3(proj.pos)
            or not _is_finite_vec3(proj.vel)
            or not _is_finite_real(proj.ttl)
            or not _is_finite_real(proj.gravity)
            or not _is_finite_real(proj.drag)
            or abs(float(proj.gravity)) > 1e3
            or abs(float(proj.drag)) > 1e3
            or max(abs(proj.vel.x), abs(proj.vel.y), abs(proj.vel.z)) > 256.0
        ):
            if has_ignore_map:
                ignore_map.pop(proj_key, None)
            if proj in sim.projectiles:
                sim.projectiles.remove(proj)
            continue
        if check_loaded and not is_loaded(proj.pos.x, proj.pos.z):
            if has_ignore_map:
                ignore_map.pop(proj_key, None)
            if proj in sim.projectiles:
                sim.projectiles.remove(proj)
            continue

        proj.ttl -= dt
        proj.age = (float(proj.age) if _is_finite_real(proj.age) else 0.0) + dt
        prev_pos = proj.pos.copy()
        proj.prev_pos = prev_pos

        if proj.drag > 0.0:
            drag_mult = math.exp(-proj.drag * dt)
            proj.vel.x *= drag_mult
            proj.vel.y *= drag_mult
            proj.vel.z *= drag_mult

        vy_before = proj.vel.y
        if proj.gravity != 0.0:
            proj.vel.y -= proj.gravity * dt
        move_x = proj.vel.x * dt
        move_y = 0.5 * (vy_before + proj.vel.y) * dt
        move_z = proj.vel.z * dt
        proj.pos.x += move_x
        proj.pos.y += move_y
        proj.pos.z += move_z
        if not _is_finite_vec3(proj.pos):
            if has_ignore_map:
                ignore_map.pop(proj_key, None)
            if proj in sim.projectiles:
                sim.projectiles.remove(proj)
            continue
        if check_loaded and not is_loaded(proj.pos.x, proj.pos.z):
            if has_ignore_map:
                ignore_map.pop(proj_key, None)
            if proj in sim.projectiles:
                sim.projectiles.remove(proj)
            continue
        if _segment_enters_safe_zone(sim, prev_pos.x, prev_pos.z, proj.pos.x, proj.pos.z):
            if has_ignore_map:
                ignore_map.pop(proj_key, None)
            if proj in sim.projectiles:
                sim.projectiles.remove(proj)
            continue

        ignore_cell: tuple[int, int, int] | None = None
        if has_ignore_map and proj.owner == "turret":
            entry = ignore_map.get(proj_key)
            if entry is not None:
                if isinstance(entry, tuple) and len(entry) == 2 and entry[0] is proj:
                    ignore_cell = entry[1]
                else:
                    ignore_map.pop(proj_key, None)
        check_blocked = blocked - {ignore_cell} if (ignore_cell is not None and ignore_cell in blocked) else blocked

        prev_cell = (math.floor(prev_pos.x), math.floor(prev_pos.y), math.floor(prev_pos.z))
        cell = (math.floor(proj.pos.x), math.floor(proj.pos.y), math.floor(proj.pos.z))
        if is_water_fn(*cell) and not is_water_fn(*prev_cell):
            wy = water_y_fn(*cell)
            splash_y = wy if wy is not None else float(cell[1]) + WATER_SURFACE_OFFSET
            spd_now = math.hypot(proj.vel.x, proj.vel.y, proj.vel.z)
            _emit_cue(
                sim,
                PhysicsCue(
                    kind="water_splash",
                    pos=Vec3(proj.pos.x, splash_y, proj.pos.z),
                    normal=Vec3(0.0, 1.0, 0.0),
                    vel=proj.vel.copy(),
                    intensity=clamp(spd_now / 16.0, 0.35, 1.0),
                    material="water",
                    color_hex="#3098D6",
                    radius=0.45,
                ),
            )

        move_dist = math.hypot(move_x, move_y, move_z)
        ray_hit = (
            raycast_voxel(
                prev_pos,
                Vec3(move_x, move_y, move_z),
                move_dist,
                sim.world,
                include_non_solid=False,
                extra_targets=check_blocked,
            )
            if move_dist > 1e-6
            else None
        )
        solid_hit = (ray_hit is not None) or is_solid_fn(*cell) or (cell in check_blocked)
        hit = (proj.ttl <= 0.0) or solid_hit
        if solid_hit:
            if ray_hit is not None and move_dist > 1e-6:
                t_frac = clamp(ray_hit.distance / move_dist, 0.0, 1.0)
                hit_pos = Vec3(
                    prev_pos.x + move_x * t_frac,
                    prev_pos.y + move_y * t_frac,
                    prev_pos.z + move_z * t_frac,
                )
                rnx, rny, rnz = ray_hit.normal
                if (rnx, rny, rnz) != (0, 0, 0):
                    hit_normal = Vec3(float(rnx), float(rny), float(rnz))
                else:
                    hit_normal = Vec3(-move_x / move_dist, -move_y / move_dist, -move_z / move_dist)
                hit_cell = ray_hit.block_pos
            else:
                hit_pos = proj.pos.copy()
                hit_normal = (
                    Vec3(-move_x / move_dist, -move_y / move_dist, -move_z / move_dist)
                    if move_dist > 1e-6
                    else Vec3(0.0, 1.0, 0.0)
                )
                hit_cell = cell
            st_hit = sim.structures.get(hit_cell)
            if st_hit is not None:
                smat = get_surface_material(
                    BlockId.STONE if ("stone" in st_hit.structure_type or st_hit.structure_type == "furnace") else BlockId.PLANKS
                )
            else:
                smat = get_surface_material(get_block_fn(*hit_cell))
            _emit_cue(
                sim,
                PhysicsCue(
                    kind="proj_impact",
                    pos=hit_pos,
                    normal=hit_normal,
                    vel=proj.vel.copy(),
                    intensity=1.0 if (proj.splash_radius > 0.0 or proj.kind == "boulder") else 0.75,
                    material=smat.name,
                    color_hex=proj.color_hex if proj.splash_radius > 0.0 else smat.color_hex,
                    radius=max(0.35, proj.splash_radius),
                ),
            )

        if not hit and proj.owner in ("player", "turret"):
            for mob in list(sim.monsters):
                edef = ENEMIES[mob.enemy_id]
                if edef.is_boss:
                    hit_r = max(0.85, min(1.35, edef.size[0] * 0.55))
                    hit_cy = mob.pos.y + edef.size[1] * 0.5
                    hit_h = max(1.35, edef.size[1] * 0.55)
                else:
                    hit_r = 0.85
                    hit_cy = mob.pos.y + 0.6
                    hit_h = 1.35
                if math.hypot(mob.pos.x - proj.pos.x, mob.pos.z - proj.pos.z) < hit_r and abs(hit_cy - proj.pos.y) < hit_h:
                    splash_r = max(0.0, _finite_or(proj.splash_radius, 0.0))
                    targets = (
                        [m2 for m2 in list(sim.monsters) if math.hypot(m2.pos.x - proj.pos.x, m2.pos.z - proj.pos.z) <= splash_r]
                        if splash_r > 0.0 else [mob]
                    )
                    knock = 3.0 if splash_r > 0.0 else 2.2
                    hstop = 0.025 if splash_r > 0.0 else 0.02
                    base_dmg = max(1, min(1_000_000_000, int(round(float(proj.damage))))) if _is_finite_real(proj.damage) else 1
                    raw_val = (
                        float(proj.raw_damage)
                        if (proj.raw_damage is not None and _is_finite_real(proj.raw_damage))
                        else float(base_dmg)
                    )
                    for tgt in targets:
                        dmg = compute_damage(raw_val, 0.0, ENEMIES[tgt.enemy_id].defense) if proj.apply_defense else base_dmg
                        damage_monster(sim, tgt, dmg, knock, proj.pos.x, proj.pos.z, hstop, False, events)
                    imp_norm = (
                        Vec3(-move_x / move_dist, -move_y / move_dist, -move_z / move_dist)
                        if move_dist > 1e-6
                        else Vec3(0.0, 1.0, 0.0)
                    )
                    _emit_cue(
                        sim,
                        PhysicsCue(
                            kind="proj_impact",
                            pos=proj.pos.copy(),
                            normal=imp_norm,
                            vel=proj.vel.copy(),
                            intensity=1.0 if proj.splash_radius > 0.0 else 0.75,
                            material="flesh",
                            color_hex=proj.color_hex,
                            radius=max(0.35, proj.splash_radius),
                        ),
                    )
                    hit = True
                    break
        elif not hit and proj.owner == "enemy":
            if math.hypot(p.pos.x - proj.pos.x, p.pos.z - proj.pos.z) < 0.72 and abs((p.pos.y + 0.9) - proj.pos.y) < 1.2:
                damage_player(
                    sim,
                    proj.damage,
                    events,
                    src_x=prev_pos.x,
                    src_z=prev_pos.z,
                    knock=5.5 if proj.kind == "boulder" else 3.5,
                )
                imp_norm = (
                    Vec3(-move_x / move_dist, -move_y / move_dist, -move_z / move_dist)
                    if move_dist > 1e-6
                    else Vec3(0.0, 1.0, 0.0)
                )
                _emit_cue(
                    sim,
                    PhysicsCue(
                        kind="proj_impact",
                        pos=proj.pos.copy(),
                        normal=imp_norm,
                        vel=proj.vel.copy(),
                        intensity=0.85,
                        material="stone" if proj.kind == "boulder" else "arcane",
                        color_hex=proj.color_hex,
                        radius=0.45,
                    ),
                )
                hit = True

        if hit:
            if has_ignore_map:
                ignore_map.pop(proj_key, None)
            if proj in sim.projectiles:
                sim.projectiles.remove(proj)
        elif ignore_cell is not None and (
            cell[0] != ignore_cell[0] or cell[2] != ignore_cell[2] or proj.pos.y < ignore_cell[1]
        ):
            # 발사한 포탑 칸의 수평 범위 또는 하단을 벗어나면 예외 해제
            ignore_map.pop(proj_key, None)


def update_drops(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """지면 드랍 아이템의 중력·탄성 바운스·수면 부유·곡선 자석 유도·자동 획득을 갱신한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None or not sim.drops:
        return
    dt = safe_dt
    p = sim.player
    if not _is_finite_vec3(p.pos):
        return
    is_solid = _loaded_solid_query(sim.world, sim._blocked_structure_cells())
    for drop in list(sim.drops):
        if not _is_finite_real(drop.ttl) or not _is_finite_vec3(drop.pos):
            sim.drops.remove(drop)
            continue
        drop.ttl -= dt
        drop.bob_phase = (float(drop.bob_phase) if _is_finite_real(drop.bob_phase) else 0.0) + dt * 3.0
        if drop.ttl <= 0.0:
            sim.drops.remove(drop)
            continue
        if not _is_finite_vec3(drop.vel):
            drop.vel = Vec3(0.0, 0.0, 0.0)

        dx = p.pos.x - drop.pos.x
        dy = (p.pos.y + 0.7) - drop.pos.y
        dz = p.pos.z - drop.pos.z
        dist = math.hypot(dx, dy, dz)
        if dist <= PICKUP_RADIUS:
            left = sim.inventory.add_item(drop.item_id, drop.quantity)
            if left < drop.quantity:
                events.append(make_event(EventKind.PICKUP, item_id=drop.item_id, qty=drop.quantity - left))
            if left <= 0:
                sim.drops.remove(drop)
                continue
            drop.quantity = left
        elif dist <= MAGNET_RADIUS and dist > 0.05:
            drop.on_ground = False
            drop.in_water = False
            prox = clamp(1.0 - (dist - PICKUP_RADIUS) / max(0.1, MAGNET_RADIUS - PICKUP_RADIUS), 0.0, 1.0)
            target_spd = MAGNET_SPEED + 3.0 * prox
            alpha = 1.0 - math.exp(-12.0 * dt)
            drop.vel.x += ((dx / dist) * target_spd - drop.vel.x) * alpha
            drop.vel.y += ((dy / dist) * target_spd - drop.vel.y) * alpha
            drop.vel.z += ((dz / dist) * target_spd - drop.vel.z) * alpha
            drop.pos.x += drop.vel.x * dt
            drop.pos.y += drop.vel.y * dt
            drop.pos.z += drop.vel.z * dt
            continue

        if not _is_chunk_loaded(sim.world, drop.pos.x, drop.pos.z):
            continue

        submersion, water_top = compute_submersion(drop.pos, DROP_HEIGHT, sim.world)
        if submersion > 0.0 and water_top is not None:
            if not drop.in_water and abs(drop.vel.y) > 1.5:
                _emit_cue(
                    sim,
                    PhysicsCue(
                        kind="water_splash",
                        pos=Vec3(drop.pos.x, water_top, drop.pos.z),
                        normal=Vec3(0.0, 1.0, 0.0),
                        vel=Vec3(0.0, min(2.5, abs(drop.vel.y) * 0.35), 0.0),
                        intensity=clamp(abs(drop.vel.y) / 8.0, 0.3, 0.9),
                        material="water",
                        color_hex="#3098D6",
                        radius=0.35,
                    ),
                )
            drop.in_water = True
            drop.on_ground = False
            wave_h, _, _ = sample_water_wave(drop.pos.x, drop.pos.z, sim.play_seconds)
            float_y = water_top - 0.12 + wave_h
            drop.vel.y = clamp(drop.vel.y + ((float_y - drop.pos.y) * 22.0 - drop.vel.y * 6.5) * dt, -4.0, 4.0)
            w_drag = math.exp(-5.0 * dt)
            drop.vel.x *= w_drag
            drop.vel.z *= w_drag
            move_and_collide_detailed(
                drop.pos, drop.vel, dt, DROP_HALF_W, DROP_HEIGHT, is_solid, was_on_ground=False
            )
        else:
            drop.in_water = False
            was_grounded = drop.on_ground
            drop.vel.y = max(-20.0, drop.vel.y - DROP_GRAVITY * dt)
            pre_vx, pre_vz = drop.vel.x, drop.vel.z
            res = move_and_collide_detailed(
                drop.pos, drop.vel, dt, DROP_HALF_W, DROP_HEIGHT, is_solid, was_on_ground=was_grounded
            )
            if res.hit_x:
                drop.vel.x = -pre_vx * 0.35
            if res.hit_z:
                drop.vel.z = -pre_vz * 0.35
            if res.landed and res.land_speed >= DROP_MIN_BOUNCE_VY:
                smat = get_surface_material(
                    sim.world.get_block_if_loaded(
                        math.floor(drop.pos.x),
                        math.floor(drop.pos.y - 0.05),
                        math.floor(drop.pos.z),
                    )
                )
                drop.vel.y = res.land_speed * DROP_RESTITUTION
                drop.vel.x *= DROP_GROUND_DAMP
                drop.vel.z *= DROP_GROUND_DAMP
                drop.bounce_count += 1
                drop.on_ground = False
                if res.land_speed >= DROP_CUE_BOUNCE_VY and drop.bounce_count <= 4:
                    _emit_cue(
                        sim,
                        PhysicsCue(
                            kind="drop_bounce",
                            pos=drop.pos.copy(),
                            normal=Vec3(0.0, 1.0, 0.0),
                            vel=Vec3(drop.vel.x, drop.vel.y, drop.vel.z),
                            intensity=clamp(res.land_speed / 8.0, 0.25, 1.0),
                            material=smat.name,
                            color_hex=smat.color_hex,
                            radius=0.22,
                        ),
                    )
            elif res.on_ground:
                drop.on_ground = True
                drop.vel.y = 0.0
                smat = get_surface_material(
                    sim.world.get_block_if_loaded(
                        math.floor(drop.pos.x),
                        math.floor(drop.pos.y - 0.05),
                        math.floor(drop.pos.z),
                    )
                )
                g_damp = math.exp(-(8.0 * smat.friction) * dt)
                drop.vel.x *= g_damp
                drop.vel.z *= g_damp
                if math.hypot(drop.vel.x, drop.vel.z) < 0.03:
                    drop.vel.x = 0.0
                    drop.vel.z = 0.0
            else:
                drop.on_ground = False

        if drop.pos.y < -4.0 and drop in sim.drops:
            sim.drops.remove(drop)

