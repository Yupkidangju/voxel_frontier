"""몬스터 스폰, 노을/습격/새벽 퇴각, 보스 AI·투사체 3D 조준 및 증표 제단 가호 모듈.

Spec: spec.md §9.3, §10, §13, PROJECT.md §3 #5, #13, §5.5
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.math_utils import clamp, hash2i, normalize_2d
from voxel_frontier.core.types import (
    ActionResult,
    BiomeId,
    BlockId,
    DayPhase,
    GameMode,
    MAX_ACTIVE_MOBS,
    PhysicsCue,
    SEA_LEVEL,
    Vec3,
    WORLD_HEIGHT,
)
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
from voxel_frontier.game import status as status_engine
from voxel_frontier.game.combat import (
    BASE_CRIT_MULT,
    COMBO_HIT_STOP,
    COMBO_KNOCKBACK,
    COMBO_MULTS,
    COMBO_WINDOW,
    HEAVY_ATTACK_MULT,
    HEAVY_STAMINA_COST,
    HIT_INV_DURATION,
    HUNTERS_MARK_DAMAGE_MULT,
    MAX_LIFESTEAL,
    MAX_THORNS,
    apply_on_hit_equipment_effects,
    compute_damage,
    compute_lifesteal_heal,
    compute_thorns_damage,
    effective_attack_cooldown,
    execute_skill,
    in_melee_arc,
    offhand_ranged_speed_mult,
    resolve_weapon_class,
    roll_critical,
    weapon_class_profile,
)
from voxel_frontier.game.day_night import compute_raid_composition
from voxel_frontier.game.defense import (
    DESTRUCTIBLE_DEFENSE_TYPES,
    find_blocking_defense_structure,
    prune_proj_ignore_cells,
    try_raider_attack_structure,
)
from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity
from voxel_frontier.game.lifestyle import COMBAT_BOMB_IDS, apply_timed_buff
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
MAX_REGULAR_MOBS: int = 24
BOSS_RESERVE_MOBS: int = MAX_ACTIVE_MOBS - MAX_REGULAR_MOBS
IDLE_ROAM_RADIUS: float = 6.0
ESCORT_SYNC_RADIUS: float = 18.0
CHASE_STUCK_TIMEOUT: float = 4.0
RETURN_STUCK_TIMEOUT: float = 6.0
RETURN_ARRIVE_RADIUS: float = 2.2
RETURN_SPEED_MULT: float = 1.25
BOSS_RETURN_REGEN_RATIO: float = 0.12
ELITE_CAMP_REACTIVATE_RADIUS: float = 52.0
MAX_ELITE_CAMPS: int = 256
_VALID_AI_STATES: frozenset[str] = frozenset({"idle", "chase", "returning"})
_BOSS_TIERS: frozenset[str] = frozenset({"mid_boss", "rare_boss", "main_boss"})
_ELITE_CAMP_TIERS: frozenset[str] = frozenset({"mid_boss", "rare_boss"})
SPECIAL_ARROW_PRIORITY: tuple[str, ...] = (
    "crystal_arrow",
    "fire_arrow",
    "venom_arrow",
    "frost_arrow",
    "silver_arrow",
    "iron_arrow",
)
SPECIAL_ARROW_IDS: frozenset[str] = frozenset(SPECIAL_ARROW_PRIORITY)
_SILVER_BONUS_ENEMIES: frozenset[str] = frozenset({
    "night_bat",
    "shadow_wraith",
    "void_stalker",
    "midnight_reaper",
    "void_architect",
})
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
    t = type(v)
    if t is float:
        return math.isfinite(v)  # type: ignore[arg-type]
    if t is int:
        if v.bit_length() <= 1000:  # type: ignore[attr-defined]
            return True
    elif isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(float(v))  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return False


def _finite_or(v: object, default: float = 0.0) -> float:
    t = type(v)
    if t is float:
        return v if math.isfinite(v) else default  # type: ignore[arg-type,return-value]
    if t is int and v.bit_length() <= 1000:  # type: ignore[attr-defined]
        return float(v)  # type: ignore[arg-type]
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
    if type(v) is Vec3:
        x, y, z = v.x, v.y, v.z
        if type(x) is float and type(y) is float and type(z) is float:
            return (
                math.isfinite(x)
                and math.isfinite(y)
                and math.isfinite(z)
                and -_MAX_ENTITY_COORD <= x <= _MAX_ENTITY_COORD
                and -_MAX_ENTITY_COORD <= y <= _MAX_ENTITY_COORD
                and -_MAX_ENTITY_COORD <= z <= _MAX_ENTITY_COORD
            )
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
    if fx > _MAX_ENTITY_COORD or fx < -_MAX_ENTITY_COORD or fz > _MAX_ENTITY_COORD or fz < -_MAX_ENTITY_COORD:
        return None
    m = max(0.0, float(margin)) if _is_finite_real(margin) else 0.0
    plan = getattr(getattr(sim, "world", None), "settlement_plan", None)
    if plan is None:
        return _safe_zone_at(sim, fx, fz)
    for rec in plan.settlements:
        lim = rec.safe_radius + m
        dx = fx - rec.center_x
        dz = fz - rec.center_z
        if dx * dx + dz * dz <= lim * lim:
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
MAIN_BOSS_IDS: frozenset[str] = frozenset(
    eid for eid, edef in ENEMIES.items()
    if edef.is_boss and getattr(edef, "tier", "main_boss") == "main_boss"
)
MID_BOSS_IDS: frozenset[str] = frozenset(
    eid for eid, edef in ENEMIES.items()
    if getattr(edef, "tier", "regular") == "mid_boss"
)
RARE_BOSS_IDS: frozenset[str] = frozenset(
    eid for eid, edef in ENEMIES.items()
    if getattr(edef, "tier", "regular") == "rare_boss"
)
_MAX_PLAYER_GOLD: int = 1_000_000_000
_MIDBOSS_CAMP_CELL: int = 64
_MIDBOSS_SANCTUARY_RADIUS: float = 48.0
_RARE_BOSS_SANCTUARY_RADIUS: float = 64.0
_MIDBOSS_RESPAWN_DAYS: int = 3

_BOSS_TOTEM_MAP: dict[str, str] = {
    idef.summon_boss: idef.item_id
    for idef in ITEMS.values()
    if idef.summon_boss is not None and idef.summon_boss in MAIN_BOSS_IDS
}

PEDESTAL_SPECS: tuple[tuple[str, str, str, str], ...] = tuple(
    (
        bid,
        ENEMIES[bid].biome.value if ENEMIES[bid].biome is not None else "",
        _BOSS_TOTEM_MAP.get(bid, ""),
        ped_id,
    )
    for bid in sorted(MAIN_BOSS_IDS)
    if (ped_id := f"{bid.split('_', 1)[0]}_pedestal") in STRUCTURES
)

PEDESTAL_BOSS_MAP: dict[str, str] = {ped_id: bid for bid, _, _, ped_id in PEDESTAL_SPECS}

PEDESTAL_AURAS: dict[str, dict[str, float]] = {
    "forest_pedestal": {"max_hp_bonus": 20.0},
    "mountain_pedestal": {"defense_bonus": 6.0},
    "crystal_pedestal": {"attack_bonus": 6.0},
}
RARE_BOSS_TROPHY_AURA: dict[str, float] = {
    "max_hp_bonus": 10.0,
    "defense_bonus": 2.0,
    "attack_bonus": 3.0,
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


def _set_mob_attr(mob: MonsterEntity, attr: str, value: Any) -> None:
    if hasattr(mob, attr) or hasattr(mob, "__dict__"):
        try:
            setattr(mob, attr, value)
        except (AttributeError, TypeError):
            pass


def _mob_tier(mob: MonsterEntity, edef: EnemyDef) -> str:
    raw = getattr(mob, "tier", None)
    if isinstance(raw, str) and raw in ("regular", "mid_boss", "rare_boss", "main_boss", "raider"):
        if raw == "regular":
            edef_tier = getattr(edef, "tier", "regular")
            if edef_tier in _BOSS_TIERS:
                return edef_tier
            if mob.is_raider:
                return "raider"
        return raw
    if mob.is_raider and not edef.is_boss:
        return "raider"
    return getattr(edef, "tier", "main_boss" if edef.is_boss else "regular")


def _is_boss_tier(mob: MonsterEntity, edef: EnemyDef) -> bool:
    return bool(edef.is_boss or _mob_tier(mob, edef) in _BOSS_TIERS)


def _mob_home_pos(mob: MonsterEntity) -> Vec3:
    hp = getattr(mob, "home_pos", None)
    if isinstance(hp, Vec3) and _is_finite_vec3(hp):
        return hp
    fallback = mob.pos.copy() if _is_finite_vec3(mob.pos) else Vec3(0.5, 16.0, 0.5)
    _set_mob_attr(mob, "home_pos", fallback)
    return fallback


def _mob_ai_state(mob: MonsterEntity) -> str:
    st = getattr(mob, "ai_state", "idle")
    return st if isinstance(st, str) and st in _VALID_AI_STATES else "idle"


def _sync_escorts_to_chase(sim: SimulationEngine, leader: MonsterEntity) -> None:
    """리더가 추적(chase) 전환 시 반경 18m 이내 부하 편대를 동시 추적으로 동기화한다."""
    if not _is_finite_vec3(leader.pos):
        return
    lid = leader.entity_id
    for other in sim.monsters:
        if other is leader or getattr(other, "escort_leader_id", None) != lid:
            continue
        if _mob_ai_state(other) != "idle" or not _is_finite_vec3(other.pos):
            continue
        if math.hypot(other.pos.x - leader.pos.x, other.pos.z - leader.pos.z) <= ESCORT_SYNC_RADIUS:
            _set_mob_attr(other, "ai_state", "chase")
            _set_mob_attr(other, "stuck_timer", 0.0)


def _camp_dist_sq(px: float, pz: float, meta: Any) -> float:
    if not isinstance(meta, dict):
        return float("inf")
    raw_home = meta.get("home_pos")
    if not isinstance(raw_home, (list, tuple)) or len(raw_home) < 3:
        return float("inf")
    hx = raw_home[0]
    hz = raw_home[2]
    if not (_is_finite_real(hx) and _is_finite_real(hz)):
        return float("inf")
    dx = float(hx) - px
    dz = float(hz) - pz
    return dx * dx + dz * dz


def _record_elite_camp(
    sim: SimulationEngine,
    camp_id: str,
    enemy_id: str,
    home: Vec3,
    *,
    defeated_day: int | None,
    respawn_ready: bool,
    remaining_escorts: list[str] | None = None,
    escorts_day: int | None = None,
) -> None:
    camps = getattr(sim, "elite_camps", None)
    if not isinstance(camps, dict):
        return
    if camp_id not in camps and len(camps) >= MAX_ELITE_CAMPS:
        # 1) 구세이브 등에서 잔존한 처치 완료 rare_boss(비-MID_BOSS) 슬롯을 우선 정리한다
        for stale_cid, stale_meta in list(camps.items()):
            if not isinstance(stale_meta, dict):
                camps.pop(stale_cid, None)
                continue
            seid = stale_meta.get("enemy_id")
            if isinstance(seid, str) and seid not in MID_BOSS_IDS and not stale_meta.get("respawn_ready", True):
                camps.pop(stale_cid, None)
                if len(camps) < MAX_ELITE_CAMPS:
                    break

    if camp_id not in camps and len(camps) >= MAX_ELITE_CAMPS:
        ppos = getattr(getattr(sim, "player", None), "pos", None)
        px = float(ppos.x) if _is_finite_vec3(ppos) else 0.0
        pz = float(ppos.z) if _is_finite_vec3(ppos) else 0.0
        cur_day = int(getattr(getattr(sim, "clock", None), "day_number", 1) or 1)

        # 2) 만료된 쿨타임 또는 비쿨타임(defeated_day is None / respawn_ready=True) 중 가장 먼 캠프를 축출한다
        victim_cid: str | None = None
        victim_dist = -1.0
        for cid, meta in camps.items():
            if not isinstance(meta, dict):
                victim_cid = cid
                break
            d_day = meta.get("defeated_day")
            is_active_cd = (
                not meta.get("respawn_ready", True)
                and isinstance(d_day, int)
                and not isinstance(d_day, bool)
                and (cur_day - d_day) < _MIDBOSS_RESPAWN_DAYS
            )
            if not is_active_cd:
                dsq = _camp_dist_sq(px, pz, meta)
                if dsq > victim_dist:
                    victim_dist = dsq
                    victim_cid = cid

        if victim_cid is not None:
            camps.pop(victim_cid, None)
        elif defeated_day is not None and not respawn_ready:
            # 3) 전 슬롯이 활성 쿨타임인 극한 상황에서도 신규 중간보스 처치 쿨타임은 가장 오래된 쿨타임과 교체 보존한다
            oldest_cid: str | None = None
            oldest_day: int | None = None
            for cid, meta in camps.items():
                d_day = meta.get("defeated_day") if isinstance(meta, dict) else None
                val = d_day if isinstance(d_day, int) and not isinstance(d_day, bool) else -1
                if oldest_day is None or val < oldest_day:
                    oldest_day = val
                    oldest_cid = cid
            if oldest_cid is not None:
                camps.pop(oldest_cid, None)
        else:
            # 활성 쿨타임 256개를 미처치 캠프로 덮어쓰지 않는다
            return

    entry: dict[str, Any] = {
        "enemy_id": enemy_id,
        "home_pos": home.to_list(),
        "defeated_day": defeated_day,
        "respawn_ready": bool(respawn_ready),
    }
    if remaining_escorts is not None:
        entry["remaining_escorts"] = [
            eid for eid in remaining_escorts[:12]
            if isinstance(eid, str) and eid in ENEMIES and not ENEMIES[eid].is_boss
        ]
    if escorts_day is not None and isinstance(escorts_day, int) and not isinstance(escorts_day, bool):
        entry["escorts_day"] = max(0, escorts_day)
    camps[camp_id] = entry


def _find_loaded_ground_y(
    sim: SimulationEngine,
    wx: float,
    wz: float,
    fallback_y: float,
    half_w: float,
    height: float,
    is_solid: Any,
) -> float | None:
    """로드된 청크에서만 안전 지면 높이를 조회한다(미로드 청크 ensure_chunk 절대 호출 안 함)."""
    if not _is_chunk_loaded(sim.world, wx, wz):
        return None
    bx, bz = math.floor(wx), math.floor(wz)
    max_y = float(WORLD_HEIGHT) - height - 0.5
    top_scan = min(WORLD_HEIGHT - 2, max(1, math.floor(fallback_y) + 6))
    ground_y: float | None = None
    for by in range(top_scan, -1, -1):
        if is_solid(bx, by, bz):
            ground_y = float(by + 1) + 0.05
            break
    if ground_y is None:
        for by in range(WORLD_HEIGHT - 2, top_scan, -1):
            if is_solid(bx, by, bz):
                ground_y = float(by + 1) + 0.05
                break
    if ground_y is None:
        ground_y = clamp(fallback_y, 1.0, max_y)
    for dy in (0, 1, 2, 3):
        cand_y = clamp(ground_y + float(dy), 1.0, max_y)
        if not collides_aabb(Vec3(wx, cand_y, wz), half_w, height, is_solid):
            return cand_y
    return clamp(ground_y, 1.0, max_y)


def prune_excess_mobs(sim: SimulationEngine, *, reserve_slots: int = 0) -> int:
    """전역 성능 캡(MAX_ACTIVE_MOBS=36: 일반 24 + 보스/부하 예약 12)을 유지하며 먼 비보스 idle 몹부터 정리한다."""
    p = sim.player
    px = float(p.pos.x) if _is_finite_vec3(p.pos) else 0.0
    pz = float(p.pos.z) if _is_finite_vec3(p.pos) else 0.0
    max_total = max(0, MAX_ACTIVE_MOBS - max(0, int(reserve_slots)))

    def _dist_sq_key(m: MonsterEntity) -> float:
        return math.hypot(float(m.pos.x) - px, float(m.pos.z) - pz) if _is_finite_vec3(m.pos) else math.inf

    removed = 0
    while True:
        live_boss_ids: set[str] = {
            m.entity_id
            for m in sim.monsters
            if (ed := ENEMIES.get(m.enemy_id)) is not None and _is_boss_tier(m, ed)
        }

        def _is_protected(m: MonsterEntity) -> bool:
            ed = ENEMIES.get(m.enemy_id)
            if ed is not None and _is_boss_tier(m, ed):
                return True
            lid = getattr(m, "escort_leader_id", None)
            if isinstance(lid, str) and lid in live_boss_ids:
                return True
            return False

        regular_mobs = [m for m in sim.monsters if not _is_protected(m)]
        over_regular = len(regular_mobs) > MAX_REGULAR_MOBS
        over_total = len(sim.monsters) > max_total
        if not over_regular and not over_total:
            break
        if regular_mobs:
            # 1순위: 일반 비보스·비부하 몹 (idle -> 비습격자 -> 플레이어에게서 가장 먼 순)
            victim = max(
                regular_mobs,
                key=lambda m: (
                    1 if _mob_ai_state(m) == "idle" else 0,
                    0 if m.is_raider else 1,
                    _dist_sq_key(m),
                ),
            )
            sim.monsters.remove(victim)
            removed += 1
            continue
        if not over_total:
            break
        # 2순위: 전역 캡(36) 초과 시 가장 먼 호위 부하 정리
        escorts = [
            m
            for m in sim.monsters
            if isinstance(getattr(m, "escort_leader_id", None), str)
            and getattr(m, "escort_leader_id", None)
            and not ((ed := ENEMIES.get(m.enemy_id)) is not None and _is_boss_tier(m, ed))
        ]
        if escorts:
            victim = max(
                escorts,
                key=lambda m: (1 if _mob_ai_state(m) == "idle" else 0, _dist_sq_key(m)),
            )
            sim.monsters.remove(victim)
            removed += 1
            continue
        # 3순위: 메인 보스를 제외한 가장 먼 비활성 보스 정리
        non_main_bosses = [
            m
            for m in sim.monsters
            if _mob_tier(m, ENEMIES.get(m.enemy_id)) != "main_boss"
        ]
        if non_main_bosses:
            victim = max(
                non_main_bosses,
                key=lambda m: (1 if _mob_ai_state(m) == "idle" else 0, _dist_sq_key(m)),
            )
            sim.monsters.remove(victim)
            removed += 1
            continue
        break
    return removed


def spawn_monster(
    sim: SimulationEngine,
    enemy_id: str,
    wx: int,
    wz: int,
    is_raider: bool,
    *,
    home_pos: Vec3 | None = None,
    tier: str | None = None,
    escort_leader_id: str | None = None,
    camp_id: str | None = None,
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
    spawn_vec = Vec3(wx + 0.5, float(sy) + 0.05, wz + 0.5)
    mob = MonsterEntity(
        entity_id=f"mob_{sim._mob_seq}",
        enemy_id=enemy_id,
        pos=spawn_vec,
        hp=float(edef.max_hp),
        max_hp=float(edef.max_hp),
        is_raider=is_raider,
    )
    resolved_home = home_pos.copy() if (home_pos is not None and _is_finite_vec3(home_pos)) else spawn_vec.copy()
    resolved_tier = tier if isinstance(tier, str) else ("raider" if is_raider else getattr(edef, "tier", "regular"))
    _set_mob_attr(mob, "home_pos", resolved_home)
    _set_mob_attr(mob, "ai_state", "idle")
    _set_mob_attr(mob, "tier", resolved_tier)
    _set_mob_attr(mob, "escort_leader_id", escort_leader_id)
    _set_mob_attr(mob, "camp_id", camp_id)
    sim.monsters.append(mob)
    prune_excess_mobs(sim)
    return mob if mob in sim.monsters else None


def _is_dry_loaded_spot(sim: SimulationEngine, cx: float, sy: float, cz: float) -> bool:
    """좌표가 해수면 이상 건조 지반인지 로드된 청크에서 검증한다."""
    if sy < float(SEA_LEVEL):
        return False
    bx, bz = math.floor(cx), math.floor(cz)
    by = math.floor(sy)
    is_water_fn = getattr(sim.world, "is_water_if_loaded", sim.world.is_water)
    if is_water_fn(bx, by, bz) or is_water_fn(bx, max(0, by - 1), bz):
        return False
    if by + 1 < WORLD_HEIGHT and is_water_fn(bx, by + 1, bz):
        return False
    if is_water_fn(bx, SEA_LEVEL, bz):
        return False
    return True


def _find_clear_loaded_pos(
    sim: SimulationEngine,
    wx: float,
    wz: float,
    fallback_y: float,
    half_w: float,
    height: float,
    is_solid: Any,
    *,
    safe_margin: float,
) -> Vec3 | None:
    """로드된 청크 범위 내에서 수중·안전지대·고체 AABB 충돌을 피하는 건조 좌표를 탐색한다."""
    if not _is_chunk_loaded(sim.world, wx, wz):
        return None
    offsets = (
        (0.0, 0.0), (1.5, 0.0), (-1.5, 0.0), (0.0, 1.5), (0.0, -1.5),
        (2.5, 2.5), (-2.5, 2.5), (2.5, -2.5), (-2.5, -2.5),
        (3.5, 0.0), (-3.5, 0.0), (0.0, 3.5), (0.0, -3.5),
    )
    for dx, dz in offsets:
        cx, cz = wx + dx, wz + dz
        if not _is_chunk_loaded(sim.world, cx, cz):
            continue
        if _safe_zone_with_margin(sim, cx, cz, safe_margin) is not None:
            continue
        sy = _find_loaded_ground_y(sim, cx, cz, fallback_y, half_w, height, is_solid)
        if sy is None:
            continue
        if not _is_dry_loaded_spot(sim, cx, sy, cz):
            continue
        cand = Vec3(cx, sy, cz)
        if not collides_aabb(cand, half_w, height, is_solid):
            return cand
    return None


def _spawn_escort_squad_for_leader(
    sim: SimulationEngine,
    leader: MonsterEntity,
    edef: EnemyDef,
    camp_id: str | None,
    is_solid: Any,
    *,
    max_count: int | None = None,
    override_escorts: list[str] | None = None,
) -> list[MonsterEntity]:
    """리더의 escort_squad 편대를 충돌 자유 로드 청크 위치에 스폰한다(MAX_ACTIVE_MOBS 준수)."""
    if override_escorts is not None:
        escort_list = [eid for eid in override_escorts if isinstance(eid, str) and eid in ENEMIES and not ENEMIES[eid].is_boss]
    else:
        squad = getattr(edef, "escort_squad", ()) or ()
        escort_list = []
        for sub_id, cnt in squad:
            sub_def = ENEMIES.get(sub_id)
            if sub_def is None or sub_def.is_boss:
                continue
            escort_list.extend([sub_id] * max(0, int(cnt)))
    total_escorts = len(escort_list)
    if total_escorts <= 0:
        return []
    home = _mob_home_pos(leader)
    spawned: list[MonsterEntity] = []
    for escort_idx, sub_id in enumerate(escort_list):
        sub_def = ENEMIES[sub_id]
        if max_count is not None and len(spawned) >= max_count:
            return spawned
        if len(sim.monsters) >= MAX_ACTIVE_MOBS:
            prune_excess_mobs(sim, reserve_slots=1)
            if len(sim.monsters) >= MAX_ACTIVE_MOBS:
                return spawned
        ang = (math.tau * escort_idx) / max(1, total_escorts)
        ex = leader.pos.x + math.cos(ang) * 3.2
        ez = leader.pos.z + math.sin(ang) * 3.2
        epos = _find_clear_loaded_pos(
            sim,
            ex,
            ez,
            leader.pos.y,
            _MOB_REGULAR_HALF_W,
            float(sub_def.size[1]),
            is_solid,
            safe_margin=_MOB_REGULAR_HALF_W + _SAFE_ZONE_MOB_BUFFER,
        )
        if epos is None:
            continue
        sim._mob_seq += 1
        escort = MonsterEntity(
            entity_id=f"mob_{sim._mob_seq}",
            enemy_id=sub_id,
            pos=epos,
            hp=float(sub_def.max_hp),
            max_hp=float(sub_def.max_hp),
            is_raider=False,
        )
        _set_mob_attr(escort, "home_pos", home.copy())
        _set_mob_attr(escort, "ai_state", _mob_ai_state(leader))
        _set_mob_attr(escort, "tier", getattr(sub_def, "tier", "regular"))
        _set_mob_attr(escort, "escort_leader_id", leader.entity_id)
        _set_mob_attr(escort, "camp_id", camp_id)
        sim.monsters.append(escort)
        spawned.append(escort)
    return spawned


def spawn_elite_camp(
    sim: SimulationEngine,
    camp_id: str,
    enemy_id: str,
    home_pos: Vec3,
    events: list[GameEvent] | None = None,
) -> MonsterEntity | None:
    """중간보스·레어보스 엘리트 캠프와 전용 부하 편대(escort_squad)를 안전하게 활성화한다."""
    edef = ENEMIES.get(enemy_id)
    if edef is None or not _is_finite_vec3(home_pos):
        return None
    if any(getattr(m, "camp_id", None) == camp_id for m in sim.monsters):
        return None
    tier = getattr(edef, "tier", "mid_boss" if edef.is_boss else "regular")
    half_w = min(0.95, max(0.36, edef.size[0] * 0.36)) if edef.is_boss else _MOB_REGULAR_HALF_W
    safe_margin = half_w + _SAFE_ZONE_MOB_BUFFER
    if _safe_zone_with_margin(sim, home_pos.x, home_pos.z, safe_margin) is not None:
        return None
    if not _is_chunk_loaded(sim.world, home_pos.x, home_pos.z):
        return None
    blocked = sim._blocked_structure_cells()
    is_solid = _loaded_solid_query(sim.world, blocked)
    leader_pos = _find_clear_loaded_pos(
        sim, home_pos.x, home_pos.z, home_pos.y, half_w, float(edef.size[1]), is_solid, safe_margin=safe_margin
    )
    if leader_pos is None:
        return None
    if len(sim.monsters) >= MAX_ACTIVE_MOBS:
        prune_excess_mobs(sim, reserve_slots=1)
        if len(sim.monsters) >= MAX_ACTIVE_MOBS:
            return None

    # META-F004: 96m+ 이탈·복귀 시 이미 처치된 호위 부하가 동일 쿨타임 주기 내에 무한 재생성되지 않도록 보존된 잔존 호위 목록을 사용한다
    cur_day = int(getattr(getattr(sim, "clock", None), "day_number", 1) or 1)
    camps = getattr(sim, "elite_camps", None)
    prev_meta = camps.get(camp_id) if isinstance(camps, dict) else None
    override_escorts: list[str] | None = None
    prev_escorts_day: int | None = None
    if isinstance(prev_meta, dict) and prev_meta.get("defeated_day") is None and "remaining_escorts" in prev_meta:
        raw_rem = prev_meta.get("remaining_escorts")
        raw_eday = prev_meta.get("escorts_day")
        eday_ok = (
            not isinstance(raw_eday, int)
            or isinstance(raw_eday, bool)
            or (cur_day - raw_eday) < _MIDBOSS_RESPAWN_DAYS
        )
        if isinstance(raw_rem, list) and eday_ok:
            override_escorts = list(raw_rem)
            prev_escorts_day = raw_eday if isinstance(raw_eday, int) and not isinstance(raw_eday, bool) else cur_day

    sim._mob_seq += 1
    leader = MonsterEntity(
        entity_id=f"elite_{sim._mob_seq}",
        enemy_id=enemy_id,
        pos=leader_pos,
        hp=float(edef.max_hp),
        max_hp=float(edef.max_hp),
        boss_phase=1,
        boss_skill_timer=4.5,
    )
    _set_mob_attr(leader, "home_pos", leader_pos.copy())
    _set_mob_attr(leader, "ai_state", "idle")
    _set_mob_attr(leader, "tier", tier)
    _set_mob_attr(leader, "escort_leader_id", None)
    _set_mob_attr(leader, "camp_id", camp_id)
    sim.monsters.append(leader)
    spawned_escorts = _spawn_escort_squad_for_leader(
        sim,
        leader,
        edef,
        camp_id,
        is_solid,
        override_escorts=override_escorts,
    )
    _record_elite_camp(
        sim,
        camp_id,
        enemy_id,
        leader_pos,
        defeated_day=None,
        respawn_ready=True,
        remaining_escorts=[e.enemy_id for e in spawned_escorts],
        escorts_day=prev_escorts_day if prev_escorts_day is not None else cur_day,
    )
    prune_excess_mobs(sim)
    if events is not None and leader in sim.monsters and tier == "rare_boss":
        p = sim.player
        if _is_finite_vec3(p.pos) and math.hypot(p.pos.x - leader_pos.x, p.pos.z - leader_pos.z) <= 64.0:
            events.append(make_event(EventKind.BOSS_SPAWN, enemy_id=enemy_id, pos=leader_pos.to_list(), tier="rare_boss"))
            events.append(make_event(EventKind.TOAST, text=tr("toast.rare_boss_spawn", name=tr(edef.name_key))))
    return leader if leader in sim.monsters else None


def spawn_midboss_camp(
    sim: SimulationEngine,
    enemy_id: str,
    home_pos: Vec3,
    camp_id: str | None = None,
    events: list[GameEvent] | None = None,
) -> MonsterEntity | None:
    """지정 중간보스(`tier=='mid_boss'`) 엘리트 캠프와 부하 편대를 결정론적으로 스폰한다."""
    edef = ENEMIES.get(enemy_id)
    if edef is None or getattr(edef, "tier", "regular") != "mid_boss":
        return None
    if not _is_finite_vec3(home_pos):
        return None
    cid = (
        camp_id
        if isinstance(camp_id, str) and camp_id
        else f"mid_{enemy_id}_{math.floor(home_pos.x)}_{math.floor(home_pos.z)}"
    )
    return spawn_elite_camp(sim, cid, enemy_id, home_pos, events=events)


def summon_rare_boss(
    sim: SimulationEngine,
    enemy_id: str,
    events: list[GameEvent] | None = None,
) -> MonsterEntity | None:
    """레어보스 소환 미끼 또는 이벤트로 지정 레어보스(`tier=='rare_boss'`)와 부하 편대를 소환한다."""
    out_events = events if events is not None else getattr(sim, "_pending_events", None)
    edef = ENEMIES.get(enemy_id)
    if edef is None or getattr(edef, "tier", "regular") != "rare_boss":
        return None
    p = sim.player
    if not _is_finite_vec3(p.pos):
        return None
    if _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        if isinstance(out_events, list):
            out_events.append(make_event(EventKind.TOAST, text=tr("toast.lure_safe_zone")))
        return None
    if len(sim.monsters) >= MAX_ACTIVE_MOBS:
        prune_excess_mobs(sim, reserve_slots=1)
        if len(sim.monsters) >= MAX_ACTIVE_MOBS:
            return None
    fx, fz = normalize_2d(_finite_or(p.facing_x, 0.0), _finite_or(p.facing_z, 1.0))
    if not (math.isfinite(fx) and math.isfinite(fz)) or (fx == 0.0 and fz == 0.0):
        fx, fz = 0.0, 1.0
    bx = int(round(float(p.pos.x) + fx * 12.0))
    bz = int(round(float(p.pos.z) + fz * 12.0))
    spawn_pos = _find_clear_boss_spawn(sim, bx, bz, edef)
    sim._mob_seq += 1
    cid = f"rare_{enemy_id}_{sim._mob_seq}"
    boss = MonsterEntity(
        entity_id=f"rare_{sim._mob_seq}",
        enemy_id=enemy_id,
        pos=spawn_pos,
        hp=float(edef.max_hp),
        max_hp=float(edef.max_hp),
        boss_phase=1,
        boss_skill_timer=4.0,
    )
    _set_mob_attr(boss, "home_pos", spawn_pos.copy())
    _set_mob_attr(boss, "ai_state", "idle")
    _set_mob_attr(boss, "tier", "rare_boss")
    _set_mob_attr(boss, "escort_leader_id", None)
    _set_mob_attr(boss, "camp_id", cid)
    sim.monsters.append(boss)
    blocked = sim._blocked_structure_cells()
    is_solid = _loaded_solid_query(sim.world, blocked)
    spawned_escorts = _spawn_escort_squad_for_leader(sim, boss, edef, cid, is_solid)
    _record_elite_camp(
        sim,
        cid,
        enemy_id,
        spawn_pos,
        defeated_day=None,
        respawn_ready=True,
        remaining_escorts=[e.enemy_id for e in spawned_escorts],
        escorts_day=int(getattr(getattr(sim, "clock", None), "day_number", 1) or 1),
    )
    prune_excess_mobs(sim)
    if isinstance(out_events, list) and boss in sim.monsters:
        out_events.append(make_event(EventKind.BOSS_SPAWN, enemy_id=enemy_id, pos=spawn_pos.to_list(), tier="rare_boss"))
        if math.hypot(p.pos.x - spawn_pos.x, p.pos.z - spawn_pos.z) <= 64.0:
            out_events.append(make_event(EventKind.TOAST, text=tr("toast.rare_boss_spawn", name=tr(edef.name_key))))
    return boss if boss in sim.monsters else None


def try_activate_biome_midboss_camp(sim: SimulationEngine, events: list[GameEvent]) -> MonsterEntity | None:
    """탐험 중 안전지대·초반 성역(48m) 밖 결정론적 셀에서 바이옴 중간보스 캠프를 자동 활성화한다."""
    p = sim.player
    if not _is_finite_vec3(p.pos) or _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        return None
    if math.hypot(p.pos.x, p.pos.z) < _MIDBOSS_SANCTUARY_RADIUS:
        return None
    if any(
        getattr(m, "tier", None) == "mid_boss"
        and _is_finite_vec3(m.pos)
        and math.hypot(m.pos.x - p.pos.x, m.pos.z - p.pos.z) <= 64.0
        for m in sim.monsters
    ):
        return None
    gx = math.floor(p.pos.x / _MIDBOSS_CAMP_CELL)
    gz = math.floor(p.pos.z / _MIDBOSS_CAMP_CELL)
    seed = int(getattr(sim.meta, "seed", 0))
    hx = gx * _MIDBOSS_CAMP_CELL + 16 + (hash2i(gx, gz, seed ^ 0x4D1D) % 32)
    hz = gz * _MIDBOSS_CAMP_CELL + 16 + (hash2i(gx, gz, seed ^ 0x7E3A) % 32)
    if math.hypot(hx + 0.5, hz + 0.5) < _MIDBOSS_SANCTUARY_RADIUS:
        return None
    if math.hypot(p.pos.x - (hx + 0.5), p.pos.z - (hz + 0.5)) > ELITE_CAMP_REACTIVATE_RADIUS:
        return None
    if not _is_chunk_loaded(sim.world, hx + 0.5, hz + 0.5):
        return None
    if _safe_zone_with_margin(sim, hx + 0.5, hz + 0.5, 16.0) is not None:
        return None
    camp_id = f"mid_cell_{gx}_{gz}"
    camps = getattr(sim, "elite_camps", {})
    meta = camps.get(camp_id) if isinstance(camps, dict) else None
    if isinstance(meta, dict) and not meta.get("respawn_ready", True):
        def_day = meta.get("defeated_day")
        if isinstance(def_day, int) and (sim.clock.day_number - def_day) < _MIDBOSS_RESPAWN_DAYS:
            return None
    biome = sim.world.get_biome(hx, hz)
    pool = sorted(
        eid for eid in MID_BOSS_IDS
        if ENEMIES[eid].biome == biome
    )
    if not pool:
        return None
    chosen = pool[hash2i(gx, gz, seed ^ 0x19B5) % len(pool)]
    home = Vec3(hx + 0.5, float(p.pos.y), hz + 0.5)
    return spawn_midboss_camp(sim, chosen, home, camp_id=camp_id, events=events)


def try_spawn_rare_boss_encounter(sim: SimulationEngine, events: list[GameEvent]) -> MonsterEntity | None:
    """안전지대·64m 성역 외부 탐험 시 바이옴·시간대 조건에 맞는 레어보스를 희귀 확률로 출현시킨다."""
    p = sim.player
    if not _is_finite_vec3(p.pos) or _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        return None
    if math.hypot(p.pos.x, p.pos.z) < _RARE_BOSS_SANCTUARY_RADIUS:
        return None
    if any(getattr(m, "tier", None) == "rare_boss" for m in sim.monsters):
        return None
    if sim.rng.random() > 0.04:
        return None
    is_night = sim.clock.phase == DayPhase.NIGHT
    biome = sim.world.get_biome(math.floor(p.pos.x), math.floor(p.pos.z))
    pool = [
        eid
        for eid in sorted(RARE_BOSS_IDS)
        if (ENEMIES[eid].biome is None or ENEMIES[eid].biome == biome)
        and (not ENEMIES[eid].night_only or is_night)
        and (not ENEMIES[eid].day_only or not is_night)
    ]
    if not pool:
        return None
    chosen = sim.rng.choice(pool)
    return summon_rare_boss(sim, chosen, events=events)


def update_elite_camps(sim: SimulationEngine, events: list[GameEvent]) -> None:
    """미처치 엘리트 캠프 반경 52m 이내 재방문 시 보스·부하 편대를 깔끔히 재활성화한다."""
    camps = getattr(sim, "elite_camps", None)
    if not isinstance(camps, dict) or not camps:
        return
    p = sim.player
    if not _is_finite_vec3(p.pos):
        return
    px = float(p.pos.x)
    pz = float(p.pos.z)
    react_r2 = ELITE_CAMP_REACTIVATE_RADIUS * ELITE_CAMP_REACTIVATE_RADIUS
    cur_day = int(getattr(getattr(sim, "clock", None), "day_number", 1) or 1)
    active_camp_ids = {
        cid for m in sim.monsters
        if isinstance((cid := getattr(m, "camp_id", None)), str) and cid
    }
    for camp_id, meta in list(camps.items()):
        if not isinstance(camp_id, str) or not isinstance(meta, dict):
            continue
        if camp_id in active_camp_ids:
            continue
        eid = meta.get("enemy_id")
        if not isinstance(eid, str) or eid not in ENEMIES:
            continue
        if not meta.get("respawn_ready", True):
            if eid not in MID_BOSS_IDS:
                # META-F004: 처치 완료된 rare_boss 잔존 슬롯 정리 (구세이브 호환)
                camps.pop(camp_id, None)
                continue
            def_day = meta.get("defeated_day")
            if isinstance(def_day, int) and not isinstance(def_day, bool) and (cur_day - def_day) >= _MIDBOSS_RESPAWN_DAYS:
                meta["respawn_ready"] = True
                meta["defeated_day"] = None
                meta.pop("remaining_escorts", None)
                meta.pop("escorts_day", None)
            else:
                continue
        raw_home = meta.get("home_pos")
        if not isinstance(raw_home, (list, tuple)) or len(raw_home) < 3:
            continue
        rx, ry, rz = raw_home[0], raw_home[1], raw_home[2]
        if not (_is_finite_real(rx) and _is_finite_real(ry) and _is_finite_real(rz)):
            continue
        hx = float(rx)
        hy = float(ry)
        hz = float(rz)
        dx = px - hx
        dz = pz - hz
        if dx * dx + dz * dz > react_r2:
            continue
        home = Vec3(hx, hy, hz)
        if not _is_finite_vec3(home):
            continue
        if _is_chunk_loaded(sim.world, hx, hz):
            spawn_elite_camp(sim, camp_id, eid, home, events=events)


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
    """카탈로그의 EnemyDef.biome·시간대 데이터를 기반으로 안전지대 외부에 일반 몬스터(24종)를 스폰한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None:
        return
    sim._mob_spawn_timer = _finite_or(sim._mob_spawn_timer, 0.0) - safe_dt
    if sim._mob_spawn_timer > 0.0:
        return
    is_night = sim.clock.phase == DayPhase.NIGHT
    sim._mob_spawn_timer = 7.5 if is_night else 11.0
    cap = min(MAX_REGULAR_MOBS, MAX_AMBIENT_MOBS + (4 if is_night else 0))
    if len(sim.monsters) >= cap or len(sim.monsters) >= MAX_ACTIVE_MOBS:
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

    candidates = [
        enemy_id
        for enemy_id, edef in ENEMIES.items()
        if not edef.is_boss
        and getattr(edef, "tier", "regular") == "regular"
        and edef.biome == biome
        and (not getattr(edef, "night_only", False) or is_night)
        and (not getattr(edef, "day_only", False) or not is_night)
    ]
    if is_night and biome == BiomeId.MEADOW_RIVER and "goblin" in ENEMIES:
        candidates.append("goblin")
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
    """일반·습격·보스 몬스터 AI(3단계 리쉬/귀환/원거리 디스폰), 상태이상, 질량 넉백 및 충돌을 갱신한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None:
        return
    dt = safe_dt
    # META-F006: 256캠프 60Hz 풀스캔 병목 제거 — 엘리트 캠프 재활성화 스캔을 0.5초(2Hz) 주기로 스로틀링
    scan_cd = _finite_or(getattr(sim, "_elite_camp_scan_timer", 0.0), 0.0) - dt
    if scan_cd <= 0.0:
        if hasattr(sim, "_elite_camp_scan_timer"):
            sim._elite_camp_scan_timer = 0.5
        update_elite_camps(sim, events)
    elif hasattr(sim, "_elite_camp_scan_timer"):
        sim._elite_camp_scan_timer = scan_cd
    camp_cd = _finite_or(getattr(sim, "_camp_check_timer", 6.0), 6.0) - dt
    if camp_cd <= 0.0:
        if hasattr(sim, "_camp_check_timer"):
            sim._camp_check_timer = 8.0
        try_activate_biome_midboss_camp(sim, events)
        try_spawn_rare_boss_encounter(sim, events)
    elif hasattr(sim, "_camp_check_timer"):
        sim._camp_check_timer = camp_cd
    prune_excess_mobs(sim)

    p = sim.player
    player_pos_ok = _is_finite_vec3(p.pos)
    player_safe = _is_in_safe_zone(sim, p.pos.x, p.pos.z) if player_pos_ok else False
    blocked = sim._blocked_structure_cells()
    is_solid = _loaded_solid_query(sim.world, blocked)
    is_water_loaded = getattr(sim.world, "is_water_if_loaded", None) or sim.world.is_water
    get_water_loaded = getattr(sim.world, "get_water_surface_y_if_loaded", None) or sim.world.get_water_surface_y
    live_ids: set[str] = {m.entity_id for m in sim.monsters}

    for mob in list(sim.monsters):
        if mob.entity_id not in live_ids:
            continue
        edef = ENEMIES.get(mob.enemy_id)
        if edef is None:
            sim.monsters.remove(mob)
            live_ids.discard(mob.entity_id)
            continue

        tier = _mob_tier(mob, edef)
        is_boss = _is_boss_tier(mob, edef)
        mob.hurt_flash = max(0.0, _finite_or(mob.hurt_flash, 0.0) - dt)
        mob.attack_cooldown = max(0.0, _finite_or(mob.attack_cooldown, 0.0) - dt)
        mob.hop_timer = max(0.0, _finite_or(mob.hop_timer, 0.0) - dt)
        mob.ai_timer = _finite_or(mob.ai_timer, 0.0) - dt

        if not _is_finite_vec3(mob.pos):
            sim.monsters.remove(mob)
            live_ids.discard(mob.entity_id)
            continue

        home = _mob_home_pos(mob)
        if player_pos_ok:
            dist_p = math.hypot(float(p.pos.x) - float(mob.pos.x), float(p.pos.z) - float(mob.pos.z))
            dist_p_home = math.hypot(float(p.pos.x) - float(home.x), float(p.pos.z) - float(home.z))
        else:
            dist_p = math.inf
            dist_p_home = math.inf

        # 원거리 디스폰은 상태이상 DoT보다 먼저 검사해 언로드 원거리 몹의 원격 사망을 방지한다
        despawn_r = max(16.0, _finite_or(getattr(edef, "despawn_radius", 64.0), 64.0))
        leader_id = getattr(mob, "escort_leader_id", None)
        has_live_leader = isinstance(leader_id, str) and leader_id in live_ids
        if not mob.is_raider and not has_live_leader and tier != "main_boss":
            if dist_p > despawn_r and dist_p_home > despawn_r:
                camp_id = getattr(mob, "camp_id", None)
                if tier in _ELITE_CAMP_TIERS or (isinstance(camp_id, str) and camp_id and is_boss):
                    cid = (
                        camp_id
                        if isinstance(camp_id, str) and camp_id
                        else f"camp_{mob.enemy_id}_{math.floor(home.x)}_{math.floor(home.z)}"
                    )
                    _set_mob_attr(mob, "camp_id", cid)
                    surviving_escorts: list[str] = []
                    for other in list(sim.monsters):
                        if other is mob:
                            continue
                        if getattr(other, "escort_leader_id", None) == mob.entity_id or (
                            getattr(other, "camp_id", None) == cid
                        ):
                            surviving_escorts.append(other.enemy_id)
                            if other in sim.monsters:
                                sim.monsters.remove(other)
                            live_ids.discard(other.entity_id)
                    cur_day = int(getattr(getattr(sim, "clock", None), "day_number", 1) or 1)
                    prev_camps = getattr(sim, "elite_camps", None)
                    prev_meta = prev_camps.get(cid) if isinstance(prev_camps, dict) else None
                    prev_eday = prev_meta.get("escorts_day") if isinstance(prev_meta, dict) else None
                    eday = prev_eday if isinstance(prev_eday, int) and not isinstance(prev_eday, bool) else cur_day
                    _record_elite_camp(
                        sim,
                        cid,
                        mob.enemy_id,
                        home,
                        defeated_day=None,
                        respawn_ready=True,
                        remaining_escorts=surviving_escorts,
                        escorts_day=eday,
                    )
                if mob in sim.monsters:
                    sim.monsters.remove(mob)
                live_ids.discard(mob.entity_id)
                continue

        # 상태이상 타이머·내성 타이머·slow_timer·DoT 갱신
        dot_dmg, _expired = status_engine.tick_statuses(
            mob,
            dt,
            defense=float(edef.defense),
            is_boss=is_boss,
        )
        if dot_dmg > 0.0 and not _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
            rem_dot, _ = status_engine.absorb_with_shield(mob, dot_dmg)
            if rem_dot > 0.0:
                mob.hp = _finite_or(mob.hp, 0.0) - rem_dot
                if mob.hp <= 0.0:
                    kill_monster(sim, mob, events)
                    live_ids.discard(mob.entity_id)
                    continue

        if not _is_chunk_loaded(sim.world, mob.pos.x, mob.pos.z):
            continue
        if not _is_finite_vec3(mob.vel):
            mob.vel = Vec3(0.0, 0.0, 0.0)
        mob.kb_vel_x = clamp(float(mob.kb_vel_x), -64.0, 64.0) if _is_finite_real(mob.kb_vel_x) else 0.0
        mob.kb_vel_z = clamp(float(mob.kb_vel_z), -64.0, 64.0) if _is_finite_real(mob.kb_vel_z) else 0.0

        _mass, _poise, motion_style = get_mob_physics(mob.enemy_id)
        half_w = min(0.95, max(0.36, edef.size[0] * 0.36)) if is_boss else _MOB_REGULAR_HALF_W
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

        immobilized = status_engine.is_immobilized(mob)
        mob_in_safe = _is_in_safe_zone(sim, mob.pos.x, mob.pos.z)
        dist_home = math.hypot(float(mob.pos.x) - float(home.x), float(mob.pos.z) - float(home.z))
        aggro_r = max(2.0, _finite_or(getattr(edef, "aggro_range", 14.0), 14.0))
        leash_r = max(aggro_r, _finite_or(getattr(edef, "leash_radius", 28.0), 28.0))
        drop_r = max(aggro_r, _finite_or(getattr(edef, "chase_drop_range", 34.0), 34.0))
        ai_state = _mob_ai_state(mob)

        # 3단계 거리 상태 머신 (습격자는 기존 야간 습격 규칙 유지)
        if not mob.is_raider:
            if ai_state == "idle":
                regen_t = _finite_or(getattr(mob, "return_regen_timer", 0.0), 0.0)
                if is_boss and regen_t > 0.0:
                    cur_hp = _finite_or(mob.hp, mob.max_hp)
                    if cur_hp < mob.max_hp:
                        mob.hp = min(mob.max_hp, cur_hp + mob.max_hp * BOSS_RETURN_REGEN_RATIO * dt)
                    _set_mob_attr(mob, "return_regen_timer", 0.0 if mob.hp >= mob.max_hp else max(0.0, regen_t - dt))
                if (
                    player_pos_ok
                    and not player_safe
                    and not mob_in_safe
                    and dist_p <= aggro_r
                    and dist_home <= leash_r
                ):
                    ai_state = "chase"
                    _set_mob_attr(mob, "ai_state", "chase")
                    _set_mob_attr(mob, "stuck_timer", 0.0)
                    _set_mob_attr(mob, "return_regen_timer", 0.0)
                    _sync_escorts_to_chase(sim, mob)
            elif ai_state == "chase":
                stuck_t = _finite_or(getattr(mob, "stuck_timer", 0.0), 0.0)
                if (
                    not player_pos_ok
                    or player_safe
                    or dist_home > leash_r
                    or dist_p > drop_r
                    or stuck_t >= CHASE_STUCK_TIMEOUT
                ):
                    ai_state = "returning"
                    _set_mob_attr(mob, "ai_state", "returning")
                    _set_mob_attr(mob, "stuck_timer", 0.0)
                    mob.telegraph_timer = 0.0
                    mob.telegraph_radius = 0.0
                    mob.attack_windup = 0.0
            elif ai_state == "returning":
                # 보스 귀환 중 리쉬 카이팅 방지 회복 + 넉백 내성
                mob.kb_vel_x = 0.0
                mob.kb_vel_z = 0.0
                if is_boss and _finite_or(mob.hp, mob.max_hp) < mob.max_hp:
                    mob.hp = min(mob.max_hp, _finite_or(mob.hp, mob.max_hp) + mob.max_hp * BOSS_RETURN_REGEN_RATIO * dt)
                if dist_home <= RETURN_ARRIVE_RADIUS:
                    ai_state = "idle"
                    _set_mob_attr(mob, "ai_state", "idle")
                    _set_mob_attr(mob, "stuck_timer", 0.0)
                    _set_mob_attr(mob, "leash_warned", False)
                    mob.wander_x = 0.0
                    mob.wander_z = 0.0
                    if is_boss and mob.hp < mob.max_hp:
                        _set_mob_attr(mob, "return_regen_timer", 10.0)
                elif _finite_or(getattr(mob, "stuck_timer", 0.0), 0.0) >= RETURN_STUCK_TIMEOUT:
                    # 로드된 청크일 때만 home_pos 지면 위로 안전 텔레포트(미로드 청크 생성 금지)
                    safe_y = _find_loaded_ground_y(
                        sim, home.x, home.z, home.y, half_w, float(edef.size[1]), is_solid
                    )
                    if safe_y is not None:
                        mob.pos = Vec3(home.x, safe_y, home.z)
                        mob.vel = Vec3(0.0, 0.0, 0.0)
                        mob.kb_vel_x = 0.0
                        mob.kb_vel_z = 0.0
                        ai_state = "idle"
                        _set_mob_attr(mob, "ai_state", "idle")
                        _set_mob_attr(mob, "stuck_timer", 0.0)
                        _set_mob_attr(mob, "leash_warned", False)
                        if is_boss and mob.hp < mob.max_hp:
                            _set_mob_attr(mob, "return_regen_timer", 10.0)
                        continue

        if edef.is_boss:
            if player_pos_ok and not immobilized and (mob.is_raider or ai_state == "chase"):
                update_boss_ai(sim, mob, edef, dt, dist_p, events)
            else:
                mob.telegraph_timer = 0.0
                mob.telegraph_radius = 0.0
                mob.attack_windup = 0.0

        spd_mult = status_engine.move_speed_multiplier(mob) * (0.70 if in_water else 1.0)
        if edef.is_boss and mob.telegraph_timer > 0.0:
            spd_mult *= 0.35

        blocking_struct = None
        ai_vx = 0.0
        ai_vz = 0.0
        if immobilized or mob.hurt_flash > 0.0:
            ai_vx, ai_vz = 0.0, 0.0
        elif not mob.is_raider and ai_state == "returning":
            rx, rz = normalize_2d(float(home.x) - float(mob.pos.x), float(home.z) - float(mob.pos.z))
            if rx != 0.0 or rz != 0.0:
                mob.facing_x, mob.facing_z = rx, rz
            ret_spd = edef.move_speed * RETURN_SPEED_MULT * spd_mult
            ai_vx = rx * ret_spd
            ai_vz = rz * ret_spd
        elif player_pos_ok and not player_safe and not mob_in_safe and (mob.is_raider or ai_state == "chase"):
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
                    atk_spd = status_engine.attack_speed_multiplier(mob)
                    mob.attack_cooldown = edef.attack_cooldown / max(0.25, atk_spd)
                    atk_dmg = edef.atk * status_engine.attack_damage_multiplier(mob)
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
                                damage=max(1, round(atk_dmg)),
                                ttl=1.5,
                                color_hex="#F43F5E",
                                prev_pos=src.copy(),
                                gravity=0.0,
                                drag=0.0,
                                kind="orb",
                                on_hit_status=getattr(edef, "on_hit_status", None),
                                on_hit_duration=_finite_or(getattr(edef, "on_hit_status_duration", 0.0), 0.0),
                                on_hit_chance=_finite_or(getattr(edef, "on_hit_status_chance", 0.0), 0.0),
                            )
                        )
                    elif abs(p.pos.y - mob.pos.y) <= 1.8:
                        melee_knock = 6.5 if is_boss else (5.0 if mob.enemy_id == "rock_golem" else 3.8)
                        damage_player(
                            sim,
                            atk_dmg,
                            events,
                            src_x=mob.pos.x,
                            src_z=mob.pos.z,
                            knock=melee_knock,
                            attacker_mob=mob,
                        )
        else:
            if not mob.is_raider and dist_home > IDLE_ROAM_RADIUS:
                hx, hz = normalize_2d(float(home.x) - float(mob.pos.x), float(home.z) - float(mob.pos.z))
                mob.wander_x = hx * edef.move_speed * 0.45
                mob.wander_z = hz * edef.move_speed * 0.45
            elif mob.ai_timer <= 0.0:
                mob.ai_timer = sim.rng.uniform(2.0, 4.5)
                ang = sim.rng.uniform(0.0, math.tau)
                if sim.rng.random() < 0.55:
                    wx_cand = math.cos(ang) * edef.move_speed * 0.4
                    wz_cand = math.sin(ang) * edef.move_speed * 0.4
                    if (
                        not mob.is_raider
                        and math.hypot(
                            (mob.pos.x + wx_cand * 1.5) - home.x,
                            (mob.pos.z + wz_cand * 1.5) - home.z,
                        )
                        > IDLE_ROAM_RADIUS
                    ):
                        hx, hz = normalize_2d(float(home.x) - float(mob.pos.x), float(home.z) - float(mob.pos.z))
                        mob.wander_x = hx * edef.move_speed * 0.35
                        mob.wander_z = hz * edef.move_speed * 0.35
                    else:
                        mob.wander_x = wx_cand
                        mob.wander_z = wz_cand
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
            ai_vx = mob.wander_x * spd_mult
            ai_vz = mob.wander_z * spd_mult

        pre_border_ai_spd = math.hypot(ai_vx, ai_vz)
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
            base_hover = 0.95 if is_boss else 0.65
            amp = 0.22 if is_boss else 0.18
            omega = 1.9 if is_boss else 2.6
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
            if (
                not immobilized
                and mob.hurt_flash <= 0.0
                and blocking_struct is None
                and (abs(mob.vel.x) > 0.2 or abs(mob.vel.z) > 0.2)
            ):
                fx = math.floor(mob.pos.x + (mob.facing_x * 0.7))
                fz = math.floor(mob.pos.z + (mob.facing_z * 0.7))
                fy = math.floor(mob.pos.y + 0.2)
                st_ahead = sim.structures.get((fx, fy, fz))
                is_defense_wall = (
                    mob.is_raider
                    and st_ahead is not None
                    and st_ahead.structure_type in DESTRUCTIBLE_DEFENSE_TYPES
                    and not (st_ahead.structure_type in ("wood_door", "iron_door", "stone_door") and st_ahead.is_open)
                )
                if not is_defense_wall and is_solid(fx, fy, fz) and not is_solid(fx, fy + 1, fz) and was_grounded:
                    mob.vel.y = 7.4
                    ledge_jumped = True
            if (
                not ledge_jumped
                and not immobilized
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

        prev_x, prev_z = float(mob.pos.x), float(mob.pos.z)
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

        # 추적·귀환 경로 막힘 타이머 갱신 (안전지대 경계 차단 포함, 근접 사거리 정지·빙결·기절 제외)
        if not mob.is_raider and ai_state in ("chase", "returning"):
            desired_spd = max(math.hypot(ai_vx, ai_vz), pre_border_ai_spd)
            if desired_spd > 0.25 and not immobilized and mob.hurt_flash <= 0.0 and blocking_struct is None:
                moved_h = math.hypot(float(mob.pos.x) - prev_x, float(mob.pos.z) - prev_z)
                cur_stuck = _finite_or(getattr(mob, "stuck_timer", 0.0), 0.0)
                if moved_h < max(0.02, desired_spd * dt * 0.15):
                    _set_mob_attr(mob, "stuck_timer", cur_stuck + dt)
                else:
                    _set_mob_attr(mob, "stuck_timer", max(0.0, cur_stuck - dt * 2.0))
            else:
                _set_mob_attr(mob, "stuck_timer", 0.0)
        else:
            _set_mob_attr(mob, "stuck_timer", 0.0)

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
    if any(m.enemy_id in MAIN_BOSS_IDS for m in sim.monsters):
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
    if len(sim.monsters) >= MAX_ACTIVE_MOBS:
        prune_excess_mobs(sim, reserve_slots=1)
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
    _set_mob_attr(boss, "home_pos", spawn_pos.copy())
    _set_mob_attr(boss, "ai_state", "idle")
    _set_mob_attr(boss, "tier", getattr(edef, "tier", "main_boss"))
    sim.monsters.append(boss)
    prune_excess_mobs(sim)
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


def _fire_boss_spread_projectiles(
    sim: SimulationEngine,
    mob: MonsterEntity,
    src: Vec3,
    target: Vec3,
    *,
    spread: tuple[float, ...],
    speed: float,
    damage: int,
    ttl: float,
    color_hex: str,
    gravity: float = 0.0,
    kind: str = "orb",
) -> None:
    edef = ENEMIES.get(mob.enemy_id)
    oh_status = getattr(edef, "on_hit_status", None) if edef is not None else None
    oh_dur = _finite_or(getattr(edef, "on_hit_status_duration", 0.0), 0.0) if edef is not None else 0.0
    oh_chance = _finite_or(getattr(edef, "on_hit_status_chance", 0.0), 0.0) if edef is not None else 0.0
    for delta in spread:
        sim._proj_seq += 1
        sim.projectiles.append(
            ProjectileEntity(
                proj_id=f"b_{sim._proj_seq}",
                owner="enemy",
                pos=src.copy(),
                vel=aim_velocity_3d(src, target, speed, spread_yaw=delta, gravity=gravity),
                damage=max(1, int(damage)),
                ttl=ttl,
                color_hex=color_hex,
                prev_pos=src.copy(),
                gravity=gravity,
                drag=0.0,
                kind=kind,
                on_hit_status=oh_status,
                on_hit_duration=oh_dur,
                on_hit_chance=oh_chance,
            )
        )


def _execute_boss_special_pattern(
    sim: SimulationEngine,
    mob: MonsterEntity,
    edef: EnemyDef,
    dist_p: float,
    dy_p: float,
    atk_mult: float,
    events: list[GameEvent],
) -> None:
    """중간보스 8종 및 레어보스 5종의 고유 특수 패턴(`special_pattern`)을 실행한다."""
    p = sim.player
    pat = getattr(edef, "special_pattern", "") or ""
    aoe_r = _BOSS_AOE_RADIUS.get(mob.enemy_id, 4.2 if edef.tier == "rare_boss" else 3.8)
    player_center = Vec3(p.pos.x, p.pos.y + 0.9, p.pos.z)
    events.append(
        make_event(
            EventKind.BOSS_AOE,
            enemy_id=mob.enemy_id,
            pos=mob.pos.to_list(),
            radius=aoe_r,
            color=edef.body_color,
            pattern=pat,
            phase=mob.boss_phase,
        )
    )

    if pat in ("warlord_charge_warcry", "triple_leap_pack_howl"):
        # 돌진 충격파 + 부하 가속
        if dist_p <= aoe_r and dy_p <= 3.5:
            damage_player(sim, edef.atk * 1.20 * atk_mult, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=6.5, attacker_mob=mob)
        for other in sim.monsters:
            if getattr(other, "escort_leader_id", None) == mob.entity_id:
                status_engine.apply_status(other, "haste", 4.0, source=mob.enemy_id)
    elif pat in ("venom_trishot_web", "laser_sweep_crystal_prison"):
        src = Vec3(mob.pos.x, mob.pos.y + 1.3, mob.pos.z)
        spread = (-0.36, -0.18, 0.0, 0.18, 0.36) if mob.boss_phase >= 2 else (-0.28, 0.0, 0.28)
        _fire_boss_spread_projectiles(
            sim, mob, src, player_center,
            spread=spread, speed=13.0, damage=int(edef.atk * 0.85 * atk_mult),
            ttl=2.2, color_hex=edef.body_color,
        )
        if dist_p <= 3.2 and dy_p <= 3.5:
            damage_player(sim, edef.atk * 1.05 * atk_mult, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=5.5, attacker_mob=mob)
    elif pat in ("root_shockwave_regen", "rune_barrage_aegis"):
        if dist_p <= aoe_r and dy_p <= 3.5:
            damage_player(sim, edef.atk * 1.20 * atk_mult, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=7.0, attacker_mob=mob)
        if pat == "root_shockwave_regen":
            heal = mob.max_hp * 0.06 * status_engine.healing_multiplier(mob)
            mob.hp = min(mob.max_hp, _finite_or(mob.hp, mob.max_hp) + heal)
        else:
            status_engine.apply_status(mob, "shield", 6.0, power=mob.max_hp * 0.12, max_hp=mob.max_hp, source=mob.enemy_id)
            src = Vec3(mob.pos.x, mob.pos.y + 1.5, mob.pos.z)
            _fire_boss_spread_projectiles(
                sim, mob, src, player_center,
                spread=(-0.30, 0.0, 0.30), speed=13.0, damage=int(edef.atk * 0.85 * atk_mult),
                ttl=2.2, color_hex="#3B82F6",
            )
    elif pat in ("frost_cyclone_leap", "magma_shockwave_shrapnel"):
        if dist_p <= aoe_r and dy_p <= 3.5:
            damage_player(sim, edef.atk * 1.25 * atk_mult, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=7.5, attacker_mob=mob)
        src = Vec3(mob.pos.x, mob.pos.y + 1.3, mob.pos.z)
        _fire_boss_spread_projectiles(
            sim, mob, src, player_center,
            spread=(-0.40, 0.0, 0.40), speed=12.0, damage=int(edef.atk * 0.80 * atk_mult),
            ttl=2.3, color_hex=edef.body_color, gravity=8.0 if "magma" in pat else 0.0,
            kind="boulder" if "magma" in pat else "orb",
        )
    elif pat == "giant_bounce_split_goldrain":
        if dist_p <= 4.5 and dy_p <= 3.5:
            damage_player(sim, edef.atk * 1.30 * atk_mult, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=8.5, attacker_mob=mob)
        src = Vec3(mob.pos.x, mob.pos.y + 1.4, mob.pos.z)
        _fire_boss_spread_projectiles(
            sim, mob, src, player_center,
            spread=(-0.5, -0.25, 0.0, 0.25, 0.5), speed=11.5, damage=int(edef.atk * 0.80 * atk_mult),
            ttl=2.2, color_hex="#FACC15", gravity=7.5, kind="boulder",
        )
    elif pat == "shadow_blink_soul_drain":
        if dist_p <= 4.0 and dy_p <= 3.5:
            damage_player(sim, edef.atk * 1.30 * atk_mult, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=6.5, attacker_mob=mob)
            mob.hp = min(mob.max_hp, _finite_or(mob.hp, mob.max_hp) + mob.max_hp * 0.04 * status_engine.healing_multiplier(mob))
        status_engine.apply_status(mob, "haste", 4.5, source=mob.enemy_id)
    elif pat == "frost_breath_glacier_fall":
        src = Vec3(mob.pos.x, mob.pos.y + 1.7, mob.pos.z)
        spread = (-0.52, -0.26, 0.0, 0.26, 0.52) if mob.boss_phase >= 2 else (-0.30, 0.0, 0.30)
        _fire_boss_spread_projectiles(
            sim, mob, src, player_center,
            spread=spread, speed=14.0, damage=int(edef.atk * 0.90 * atk_mult),
            ttl=2.4, color_hex="#38BDF8",
        )
        if dist_p <= 4.2 and dy_p <= 3.5:
            damage_player(sim, edef.atk * 1.25 * atk_mult, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=7.5, attacker_mob=mob)
    elif pat == "lava_eruption_meteor_enrage":
        if dist_p <= 4.6 and dy_p <= 3.5:
            damage_player(sim, edef.atk * 1.35 * atk_mult, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=9.5, attacker_mob=mob)
        src = Vec3(mob.pos.x, mob.pos.y + 1.8, mob.pos.z)
        _fire_boss_spread_projectiles(
            sim, mob, src, player_center,
            spread=(-0.55, -0.28, 0.0, 0.28, 0.55), speed=12.5, damage=int(edef.atk * 0.90 * atk_mult),
            ttl=2.5, color_hex="#EA580C", gravity=9.0, kind="boulder",
        )
    elif pat == "dimensional_rift_barrage_shield":
        status_engine.apply_status(mob, "shield", 7.0, power=mob.max_hp * 0.14, max_hp=mob.max_hp, source=mob.enemy_id)
        src = Vec3(mob.pos.x, mob.pos.y + 1.8, mob.pos.z)
        spread = (-0.60, -0.30, 0.0, 0.30, 0.60) if mob.boss_phase >= 2 else (-0.35, 0.0, 0.35)
        _fire_boss_spread_projectiles(
            sim, mob, src, player_center,
            spread=spread, speed=14.5, damage=int(edef.atk * 0.92 * atk_mult),
            ttl=2.4, color_hex="#A855F7",
        )
        if dist_p <= 4.0 and dy_p <= 3.5:
            damage_player(sim, edef.atk * 1.25 * atk_mult, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=8.0, attacker_mob=mob)
    else:
        if dist_p <= aoe_r and dy_p <= 3.5:
            damage_player(sim, edef.atk * 1.20 * atk_mult, events, src_x=mob.pos.x, src_z=mob.pos.z, knock=7.0, attacker_mob=mob)


def update_boss_ai(
    sim: SimulationEngine,
    mob: MonsterEntity,
    edef: EnemyDef,
    dt: float,
    dist_p: float,
    events: list[GameEvent],
) -> None:
    """보스 2~3페이즈 전환, 1회성 부하 증원, 광역 예고(텔레그래프), 충격파 넉백 및 특수 패턴을 갱신한다."""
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
    tier = _mob_tier(mob, edef)
    is_three_phase_rare = tier == "rare_boss" and edef.phase >= 3
    p2_threshold = 0.66 if is_three_phase_rare else 0.50

    phase_just_changed = False
    if mob.boss_phase == 1 and mob.hp <= mob.max_hp * p2_threshold:
        mob.boss_phase = 2
        phase_just_changed = True
    elif is_three_phase_rare and mob.boss_phase == 2 and mob.hp <= mob.max_hp * 0.33:
        mob.boss_phase = 3
        phase_just_changed = True

    if phase_just_changed:
        mob.boss_skill_timer = 1.5
        mob.telegraph_timer = 0.0
        mob.telegraph_radius = 0.0
        mob.attack_windup = 0.0
        events.append(
            make_event(
                EventKind.BOSS_AOE,
                enemy_id=mob.enemy_id,
                pos=mob.pos.to_list(),
                radius=5.0,
                color=edef.body_color,
                pattern=getattr(edef, "special_pattern", "") or "",
                phase=mob.boss_phase,
            )
        )
        boss_name = tr(edef.name_key)
        if mob.boss_phase >= 3:
            events.append(make_event(EventKind.TOAST, text=tr("toast.boss_phase3", name=boss_name)))
        else:
            events.append(make_event(EventKind.TOAST, text=tr("toast.boss_phase2", name=boss_name)))
        if dist_p <= 5.0 and dy_p <= 3.5 and p.dash_inv_timer <= 0.0:
            kx, kz = normalize_2d(p.pos.x - mob.pos.x, p.pos.z - mob.pos.z)
            if kx == 0.0 and kz == 0.0:
                kx, kz = 1.0, 0.0
            mag = 7.5 * (1.0 - 0.45 * (dist_p / 5.0))
            base_ix = _finite_or(p.impulse_x, 0.0)
            base_iz = _finite_or(p.impulse_z, 0.0)
            p.impulse_x = clamp(base_ix + kx * mag, -16.0, 16.0)
            p.impulse_z = clamp(base_iz + kz * mag, -16.0, 16.0)
        # 중간보스/레어보스 2페이즈 1회성 부하 증원 (전역 캡 MAX_ACTIVE_MOBS 준수)
        if tier in _ELITE_CAMP_TIERS and mob.boss_phase == 2 and len(sim.monsters) < MAX_ACTIVE_MOBS:
            blocked = sim._blocked_structure_cells()
            is_solid = _loaded_solid_query(sim.world, blocked)
            _spawn_escort_squad_for_leader(
                sim,
                mob,
                edef,
                getattr(mob, "camp_id", None),
                is_solid,
                max_count=2,
            )

    aoe_radius = _BOSS_AOE_RADIUS.get(mob.enemy_id, 4.2 if tier == "rare_boss" else 3.8)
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
                        intensity=1.0 if mob.boss_phase >= 2 else 0.8,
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
    mob.boss_skill_timer = 3.6 if mob.boss_phase >= 3 else (4.2 if mob.boss_phase == 2 else 6.2)
    atk_mult = status_engine.attack_damage_multiplier(mob)
    player_center = Vec3(p.pos.x, p.pos.y + 0.9, p.pos.z)
    if mob.enemy_id == "forest_guardian":
        events.append(
            make_event(
                EventKind.BOSS_AOE,
                enemy_id=mob.enemy_id,
                pos=mob.pos.to_list(),
                radius=4.5,
                color=edef.body_color,
                pattern=getattr(edef, "special_pattern", "") or "",
                phase=mob.boss_phase,
            )
        )
        if dist_p <= 4.5 and dy_p <= 3.5:
            damage_player(
                sim,
                edef.atk * 1.25 * atk_mult,
                events,
                src_x=mob.pos.x,
                src_z=mob.pos.z,
                knock=7.5,
                attacker_mob=mob,
            )
        if mob.boss_phase == 2 and len(sim.monsters) < 16:
            squad_ids = [sid for sid, _ in getattr(edef, "escort_squad", ()) if sid in ENEMIES]
            for idx_off, offset_x in enumerate((-3, 3)):
                minion_id = squad_ids[idx_off % len(squad_ids)] if squad_ids else ("goblin" if offset_x > 0 else "slime")
                if spawn_monster(sim, minion_id, int(mob.pos.x) + offset_x, int(mob.pos.z), is_raider=True) is None:
                    spawn_monster(sim, minion_id, int(mob.pos.x) - offset_x, int(mob.pos.z), is_raider=True)
    elif mob.enemy_id == "mountain_golem_boss":
        events.append(
            make_event(
                EventKind.BOSS_AOE,
                enemy_id=mob.enemy_id,
                pos=mob.pos.to_list(),
                radius=4.2,
                color=edef.body_color,
                pattern=getattr(edef, "special_pattern", "") or "",
                phase=mob.boss_phase,
            )
        )
        if dist_p <= 4.2 and dy_p <= 3.5:
            damage_player(
                sim,
                edef.atk * 1.3 * atk_mult,
                events,
                src_x=mob.pos.x,
                src_z=mob.pos.z,
                knock=9.0,
                attacker_mob=mob,
            )
        if mob.boss_phase == 2:
            src = Vec3(mob.pos.x, mob.pos.y + 1.4, mob.pos.z)
            _fire_boss_spread_projectiles(
                sim, mob, src, player_center,
                spread=(-0.38, 0.0, 0.38), speed=12.0, damage=int(edef.atk * 0.85 * atk_mult),
                ttl=2.4, color_hex="#94A3B8", gravity=9.0, kind="boulder",
            )
            if len(sim.monsters) < 16:
                squad_ids = [sid for sid, _ in getattr(edef, "escort_squad", ()) if sid in ENEMIES]
                if squad_ids:
                    minion_id = squad_ids[sim._mob_seq % len(squad_ids)]
                    if spawn_monster(sim, minion_id, int(mob.pos.x) + 3, int(mob.pos.z), is_raider=True) is None:
                        spawn_monster(sim, minion_id, int(mob.pos.x) - 3, int(mob.pos.z), is_raider=True)
    elif mob.enemy_id == "crystal_lord":
        src = Vec3(mob.pos.x, mob.pos.y + 1.6, mob.pos.z)
        spread = (-0.5, -0.25, 0.0, 0.25, 0.5) if mob.boss_phase == 2 else (-0.25, 0.0, 0.25)
        _fire_boss_spread_projectiles(
            sim, mob, src, player_center,
            spread=spread, speed=13.5, damage=int(edef.atk * 0.9 * atk_mult),
            ttl=2.2, color_hex="#A78BFA", gravity=0.0, kind="orb",
        )
        events.append(
            make_event(
                EventKind.BOSS_AOE,
                enemy_id=mob.enemy_id,
                pos=mob.pos.to_list(),
                radius=3.5,
                color=edef.body_color,
                pattern=getattr(edef, "special_pattern", "") or "",
                phase=mob.boss_phase,
            )
        )
        if dist_p <= 3.5 and dy_p <= 3.5 and p.dash_inv_timer <= 0.0:
            kx, kz = normalize_2d(p.pos.x - mob.pos.x, p.pos.z - mob.pos.z)
            if kx == 0.0 and kz == 0.0:
                kx, kz = 1.0, 0.0
            base_ix = _finite_or(p.impulse_x, 0.0)
            base_iz = _finite_or(p.impulse_z, 0.0)
            p.impulse_x = clamp(base_ix + kx * 6.5, -16.0, 16.0)
            p.impulse_z = clamp(base_iz + kz * 6.5, -16.0, 16.0)
        if mob.boss_phase == 2 and len(sim.monsters) < 16:
            squad_ids = [sid for sid, _ in getattr(edef, "escort_squad", ()) if sid in ENEMIES]
            minion_id = squad_ids[sim._mob_seq % len(squad_ids)] if squad_ids else "crystal_wisp"
            if spawn_monster(sim, minion_id, int(mob.pos.x) + 4, int(mob.pos.z), is_raider=True) is None:
                spawn_monster(sim, minion_id, int(mob.pos.x) - 4, int(mob.pos.z), is_raider=True)
    else:
        _execute_boss_special_pattern(sim, mob, edef, dist_p, dy_p, atk_mult, events)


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
    """배치된 증표 제단 및 레어보스 트로피에 따른 파생 가호 보너스를 계산한다(원본 스탯 미변조)."""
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
    if any(st.structure_type == "rare_boss_trophy" for st in sim.structures.values()):
        for key, val in RARE_BOSS_TROPHY_AURA.items():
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


def _player_equip_bonuses(sim: SimulationEngine) -> dict[str, Any]:
    fn = getattr(sim, "equipment_bonuses", None)
    if callable(fn):
        res = fn()
        if isinstance(res, dict):
            return res
    inv = getattr(sim, "inventory", None)
    comp = getattr(inv, "compute_equipment_bonuses", None)
    if callable(comp):
        res = comp()
        if isinstance(res, dict):
            return res
    return {}


def _player_combat_item_defs(sim: SimulationEngine) -> list[Any]:
    """장착 슬롯(7슬롯)과 활성 핫바 무기를 중복 없이 모아 ItemDef 목록을 반환한다."""
    defs: list[Any] = []
    inv = getattr(sim, "inventory", None)
    eq = getattr(inv, "equipment", None)
    active_fn = getattr(sim, "active_item_stack", None)
    active_stack = active_fn() if callable(active_fn) else None
    active_weapon_def = None
    if active_stack is not None and active_stack.item_id in ITEMS:
        cand = ITEMS[active_stack.item_id]
        if cand.kind.startswith("weapon_"):
            active_weapon_def = cand
    if isinstance(eq, dict):
        for slot_key, stack in eq.items():
            if slot_key == "weapon" and active_weapon_def is not None:
                continue
            if stack is not None and stack.item_id in ITEMS:
                defs.append(ITEMS[stack.item_id])
    if active_weapon_def is not None:
        defs.append(active_weapon_def)
    return defs


def kill_monster(sim: SimulationEngine, mob: MonsterEntity, events: list[GameEvent]) -> None:
    """몬스터 처치 보상 드랍, 골드, 경험치 및 보스·엘리트 캠프 토벌 상태를 갱신한다."""
    if mob in sim.monsters:
        sim.monsters.remove(mob)
    edef = ENEMIES[mob.enemy_id]
    tier = _mob_tier(mob, edef)
    for drop_id, drop_qty, prob in edef.drops:
        if sim.rng.random() <= prob:
            sim.spawn_drop(drop_id, drop_qty, mob.pos.copy())
    sim.grant_xp(edef.xp_reward, events)

    # 골드 보상 지급 (mid_boss / rare_boss / regular / main_boss 모두 지원, MAX_GOLD 상한 준수)
    gold_lo = max(0, int(getattr(edef, "gold_min", 0) or 0))
    gold_hi = max(gold_lo, int(getattr(edef, "gold_max", 0) or 0))
    gold_award = 0
    if gold_hi > 0:
        gold_award = sim.rng.randint(gold_lo, gold_hi) if gold_hi > gold_lo else gold_lo
        cur_gold = sim.player.gold if isinstance(sim.player.gold, int) and not isinstance(sim.player.gold, bool) else 0
        sim.player.gold = min(_MAX_PLAYER_GOLD, max(0, cur_gold) + gold_award)

    camp_id = getattr(mob, "camp_id", None)
    if isinstance(camp_id, str) and camp_id:
        camps = getattr(sim, "elite_camps", None)
        if tier == "rare_boss":
            # META-F004: 처치된 레어보스는 영구 리스폰 대상이 아니므로 elite_camps 슬롯을 즉시 반환한다
            if isinstance(camps, dict):
                camps.pop(camp_id, None)
        elif tier == "mid_boss":
            _record_elite_camp(
                sim,
                camp_id,
                edef.enemy_id,
                _mob_home_pos(mob),
                defeated_day=sim.clock.day_number,
                respawn_ready=False,
            )
        elif isinstance(camps, dict) and camp_id in camps:
            # META-F004: 호위 부하 처치 시 현재 잔존 호위 목록을 즉시 갱신해 재로드/이탈 복귀 무한 파밍을 차단한다
            meta = camps.get(camp_id)
            if isinstance(meta, dict) and meta.get("defeated_day") is None:
                surviving = [
                    other.enemy_id
                    for other in sim.monsters
                    if getattr(other, "camp_id", None) == camp_id
                    and getattr(other, "tier", "regular") not in _ELITE_CAMP_TIERS
                    and not ENEMIES.get(other.enemy_id, edef).is_boss
                ]
                meta["remaining_escorts"] = surviving
                meta["escorts_day"] = int(getattr(getattr(sim, "clock", None), "day_number", 1) or 1)

    bname = tr(edef.name_key)
    if tier == "mid_boss":
        mid_set = getattr(sim.player, "defeated_midbosses", None)
        if isinstance(mid_set, set):
            mid_set.add(edef.enemy_id)
        events.append(make_event(EventKind.BOSS_DEFEATED, enemy_id=edef.enemy_id, pos=mob.pos.to_list(), tier="mid_boss"))
        events.append(make_event(EventKind.TOAST, text=tr("toast.midboss_defeated", name=bname, gold=gold_award)))
    elif tier == "rare_boss":
        rare_set = getattr(sim.player, "defeated_rare_bosses", None)
        if isinstance(rare_set, set):
            rare_set.add(edef.enemy_id)
        events.append(make_event(EventKind.BOSS_DEFEATED, enemy_id=edef.enemy_id, pos=mob.pos.to_list(), tier="rare_boss"))
        events.append(make_event(EventKind.TOAST, text=tr("toast.rare_boss_defeated", name=bname, gold=gold_award)))
    elif edef.is_boss or tier == "main_boss":
        events.append(make_event(EventKind.BOSS_DEFEATED, enemy_id=edef.enemy_id, pos=mob.pos.to_list()))
        events.append(make_event(EventKind.TOAST, text=tr("toast.boss_defeated", name=bname)))
        if tier == "main_boss" or edef.enemy_id in MAIN_BOSS_IDS:
            if edef.enemy_id not in sim.player.defeated_bosses:
                sim.player.defeated_bosses.append(edef.enemy_id)
            if MAIN_BOSS_IDS and not (MAIN_BOSS_IDS - set(sim.player.defeated_bosses)):
                events.append(make_event(EventKind.TOAST, text=tr("toast.all_bosses_cleared")))


def _consume_special_arrow(sim: SimulationEngine) -> Any | None:
    """인벤토리(핫바 우선 -> 백팩 고티어 우선)에서 특수 화살 1발을 소비하고 ItemDef를 반환한다."""
    inv = getattr(sim, "inventory", None)
    if inv is None:
        return None
    hotbar = getattr(inv, "hotbar", None)
    if isinstance(hotbar, list):
        for idx, stack in enumerate(hotbar):
            if stack is not None and stack.item_id in SPECIAL_ARROW_IDS and stack.quantity > 0:
                if inv.consume_slot("hotbar", idx, 1):
                    return ITEMS.get(stack.item_id)
    backpack = getattr(inv, "backpack", None)
    if isinstance(backpack, list):
        for arrow_id in SPECIAL_ARROW_PRIORITY:
            for idx, stack in enumerate(backpack):
                if stack is not None and stack.item_id == arrow_id and stack.quantity > 0:
                    if inv.consume_slot("backpack", idx, 1):
                        return ITEMS.get(arrow_id)
    return None


def throw_combat_bomb(
    sim: SimulationEngine,
    item_id: str,
    events: list[GameEvent],
) -> ActionResult:
    """전투 투척 폭탄 3종(frost_bomb/fire_bomb/shock_orb)을 야생에서 투척해 AoE 피해·상태이상을 적용한다."""
    mode = getattr(sim, "mode", GameMode.PLAYING)
    if mode != GameMode.PLAYING:
        return ActionResult(False, "not_playing")
    p = sim.player
    if not _is_finite_real(getattr(p, "hp", 0.0)) or float(p.hp) <= 0.0:
        return ActionResult(False, "player_dead")
    if not _is_finite_vec3(p.pos):
        return ActionResult(False, "toast.safe_zone_no_combat")
    if item_id not in COMBAT_BOMB_IDS or item_id not in ITEMS:
        return ActionResult(False, "toast.no_materials")
    if _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        _emit_safe_zone_no_combat_toast(sim, events, force=True)
        return ActionResult(False, "toast.safe_zone_no_combat")

    idef = ITEMS[item_id]
    fx, fz = normalize_2d(_finite_or(p.facing_x, 0.0), _finite_or(p.facing_z, 1.0))
    if fx == 0.0 and fz == 0.0:
        fx, fz = 0.0, 1.0
    cx, cz = float(p.pos.x) + fx * 4.5, float(p.pos.z) + fz * 4.5
    best_d = 8.0
    for mob in sim.monsters:
        if not _is_finite_vec3(mob.pos) or _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
            continue
        d = math.hypot(float(mob.pos.x) - float(p.pos.x), float(mob.pos.z) - float(p.pos.z))
        if d <= best_d:
            best_d = d
            cx, cz = float(mob.pos.x), float(mob.pos.z)
    if _is_in_safe_zone(sim, cx, cz):
        _emit_safe_zone_no_combat_toast(sim, events, force=True)
        return ActionResult(False, "toast.safe_zone_no_combat")

    bomb_radius = 3.8
    py = float(p.pos.y)
    play_now = _finite_or(getattr(sim, "play_seconds", 0.0), 0.0)
    hits = 0
    p.out_of_combat_timer = 0.0
    for mob in list(sim.monsters):
        if not _is_finite_vec3(mob.pos) or _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
            continue
        if abs(float(mob.pos.y) - py) > 3.5:
            continue
        if math.hypot(float(mob.pos.x) - cx, float(mob.pos.z) - cz) <= bomb_radius:
            edef = ENEMIES.get(mob.enemy_id)
            if edef is None:
                continue
            dmg = compute_damage(
                float(p.base_attack) * 0.5,
                float(idef.atk),
                edef.defense,
                attacker=p,
                target=mob,
            )
            applied = damage_monster(
                sim,
                mob,
                dmg,
                4.2,
                cx,
                cz,
                0.03,
                False,
                events,
                extra_lift=0.8,
                aggro_on_hit=True,
            )
            if applied > 0.0:
                hits += 1
                if mob in sim.monsters:
                    boss_flag = _is_boss_tier(mob, edef)
                    if item_id == "frost_bomb":
                        status_engine.apply_status(
                            mob, "chill", 4.0,
                            is_boss=boss_flag, max_hp=float(mob.max_hp), now=play_now, source=item_id,
                        )
                        status_engine.apply_status(
                            mob, "freeze", _finite_or(idef.on_hit_duration, 1.5) or 1.5,
                            is_boss=boss_flag, max_hp=float(mob.max_hp), now=play_now, source=item_id,
                        )
                    elif item_id == "fire_bomb":
                        status_engine.apply_status(
                            mob, "burn", _finite_or(idef.on_hit_duration, 5.0) or 5.0,
                            power=6.0, is_boss=boss_flag, max_hp=float(mob.max_hp), now=play_now, source=item_id,
                        )
                    elif item_id == "shock_orb":
                        status_engine.apply_status(
                            mob, "stun", _finite_or(idef.on_hit_duration, 1.2) or 1.2,
                            is_boss=boss_flag, max_hp=float(mob.max_hp), now=play_now, source=item_id,
                        )
                        status_engine.apply_status(
                            mob, "armor_break", 5.0,
                            is_boss=boss_flag, max_hp=float(mob.max_hp), now=play_now, source=item_id,
                        )
    _emit_cue(
        sim,
        PhysicsCue(
            kind="proj_impact",
            pos=Vec3(cx, py + 0.5, cz),
            normal=Vec3(0.0, 1.0, 0.0),
            intensity=1.0,
            material="arcane",
            color_hex=idef.color_hex,
            radius=bomb_radius,
        ),
    )
    return ActionResult(True, data={"item_id": item_id, "center": [cx, cz], "hits": hits})


def perform_attack(sim: SimulationEngine, is_heavy: bool, events: list[GameEvent]) -> None:
    """7무기군(검·도끼·대검·단검·활·지팡이) 및 보조장비 분화 기반 근접·원거리 공격을 수행한다."""
    mode = getattr(sim, "mode", GameMode.PLAYING)
    if mode != GameMode.PLAYING:
        return
    p = sim.player
    if not _is_finite_real(getattr(p, "hp", 0.0)) or float(p.hp) <= 0.0:
        return
    if not _is_finite_vec3(p.pos):
        return
    if status_engine.is_immobilized(p):
        return
    if _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        _emit_safe_zone_no_combat_toast(sim, events)
        return
    if p.attack_cooldown > 0.0:
        return
    weapon_atk, kind, speed, rng_dist, stam_cost = sim.effective_weapon()
    wid = sim.effective_weapon_id()
    wdef = ITEMS.get(wid) if wid else None
    wcls = resolve_weapon_class(wdef if wdef is not None else kind)
    wprof = weapon_class_profile(wcls)
    req_stam = HEAVY_STAMINA_COST if is_heavy else stam_cost
    if req_stam > 0.0 and p.stamina < req_stam:
        events.append(make_event(EventKind.TOAST, text=tr("toast.no_stamina")))
        return
    p.stamina = max(0.0, p.stamina - req_stam)
    p.out_of_combat_timer = 0.0
    step = p.combo_step
    heavy_mult = float(wprof.get("heavy_mult", HEAVY_ATTACK_MULT))
    combo_mult, atk_mult = COMBO_MULTS[step], (heavy_mult if is_heavy else 1.0)
    quiver_spd = offhand_ranged_speed_mult(sim.inventory, wcls)
    p.attack_cooldown = effective_attack_cooldown(speed, p, is_heavy=is_heavy, speed_bonus_mult=quiver_spd)
    p.combo_step, p.combo_timer = (step + 1) % 3, COMBO_WINDOW
    events.append(make_event(EventKind.ATTACK_SWING, weapon_kind=kind, combo_step=step, is_heavy=is_heavy))

    bonuses = _player_equip_bonuses(sim)
    crit_chance = _finite_or(bonuses.get("crit_chance", 0.0), 0.0)
    crit_mult_bonus = _finite_or(bonuses.get("crit_mult", 0.0), 0.0)
    base_ls = _finite_or(bonuses.get("lifesteal", 0.0), 0.0)
    berserk_ls = (
        _finite_or(getattr(sim, "_berserk_lifesteal_bonus", 0.0), 0.0)
        if _finite_or(getattr(sim, "_berserk_lifesteal_timer", 0.0), 0.0) > 0.0
        else 0.0
    )
    lifesteal = min(MAX_LIFESTEAL, max(0.0, base_ls + berserk_ls))
    combat_defs = _player_combat_item_defs(sim)

    atk_buff = p.buff_attack_mult if p.buff_attack_timer > 0.0 else 1.0
    fx, fz = normalize_2d(_finite_or(p.facing_x, 0.0), _finite_or(p.facing_z, 1.0))
    if fx == 0.0 and fz == 0.0:
        fx, fz = 0.0, 1.0
    if bool(wprof.get("is_ranged", False)):
        if _finite_or(getattr(sim, "_guaranteed_crit_timer", 0.0), 0.0) > 0.0:
            sim._guaranteed_crit_timer = 0.0
            rolled_crit = True
            crit_mult_val = BASE_CRIT_MULT + max(0.0, crit_mult_bonus)
        else:
            rolled_crit, crit_mult_val = roll_critical(sim.rng, crit_chance, crit_mult_bonus)
        is_bow = wcls == "bow"
        arrow_def = _consume_special_arrow(sim) if is_bow else None
        arrow_bonus_dmg = float(arrow_def.atk) if arrow_def is not None else 0.0
        arrow_status = getattr(arrow_def, "on_hit_effect", None) if arrow_def is not None else None
        arrow_dur = _finite_or(getattr(arrow_def, "on_hit_duration", 0.0), 0.0) if arrow_def is not None else 0.0
        arrow_chance = _finite_or(getattr(arrow_def, "on_hit_chance", 0.0), 0.0) if arrow_def is not None else 0.0
        proj_color = (
            arrow_def.color_hex
            if arrow_def is not None
            else str(wprof.get("proj_color", "#FDE047" if is_bow else "#A78BFA"))
        )
        raw_dmg = (
            float(p.base_attack + weapon_atk)
            * combo_mult
            * atk_mult
            * atk_buff
            * status_engine.attack_damage_multiplier(p)
        )
        spd = float(wprof.get("proj_speed", 20.0 if is_bow else 14.0))
        spawn_pos = Vec3(float(p.pos.x) + fx * 0.7, float(p.pos.y) + 1.15, float(p.pos.z) + fz * 0.7)
        sim._proj_seq += 1
        proj_prefix = "p_silver" if (arrow_def is not None and arrow_def.item_id == "silver_arrow") else "p"
        sim.projectiles.append(
            ProjectileEntity(
                proj_id=f"{proj_prefix}_{sim._proj_seq}",
                owner="player",
                pos=spawn_pos,
                vel=Vec3(fx * spd, 0.90 if is_bow else 0.0, fz * spd),
                damage=max(1, round((raw_dmg + arrow_bonus_dmg) * crit_mult_val)),
                ttl=rng_dist / spd,
                splash_radius=float(wprof.get("splash_radius", 0.0 if is_bow else 1.6)),
                color_hex=proj_color,
                raw_damage=raw_dmg,
                apply_defense=True,
                prev_pos=spawn_pos.copy(),
                gravity=float(wprof.get("proj_gravity", 4.2 if is_bow else 0.0)),
                drag=0.0,
                kind=str(wprof.get("proj_kind", "arrow" if is_bow else "orb")),
                on_hit_status=arrow_status,
                on_hit_duration=arrow_dur,
                on_hit_chance=arrow_chance,
                is_crit=rolled_crit,
                bonus_damage=arrow_bonus_dmg,
            )
        )
        return

    arc_deg = float(wprof.get("arc_deg", 120.0))
    hit_stop = COMBO_HIT_STOP[step]
    knock = COMBO_KNOCKBACK[step] * float(wprof.get("knockback_mult", 1.0)) * (1.25 if is_heavy else 1.0)
    px, py, pz = float(p.pos.x), float(p.pos.y), float(p.pos.z)
    mark_active = _finite_or(getattr(sim, "_hunters_mark_timer", 0.0), 0.0) > 0.0
    mark_id = getattr(sim, "_hunters_mark_target_id", None) if mark_active else None
    for mob in list(sim.monsters):
        if not _is_finite_vec3(mob.pos) or _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
            continue
        if abs(float(mob.pos.y) - py) > 2.2:
            continue
        if in_melee_arc(px, pz, fx, fz, float(mob.pos.x), float(mob.pos.z), rng_dist, arc_deg):
            if _finite_or(getattr(sim, "_guaranteed_crit_timer", 0.0), 0.0) > 0.0:
                sim._guaranteed_crit_timer = 0.0
                rolled_crit = True
                crit_mult_val = BASE_CRIT_MULT + max(0.0, crit_mult_bonus)
            else:
                rolled_crit, crit_mult_val = roll_critical(sim.rng, crit_chance, crit_mult_bonus)
            mark_mult = HUNTERS_MARK_DAMAGE_MULT if (mark_id is not None and mob.entity_id == mark_id) else 1.0
            edef = ENEMIES[mob.enemy_id]
            dmg = compute_damage(
                p.base_attack,
                weapon_atk,
                edef.defense,
                combo_mult=combo_mult,
                attack_type_mult=atk_mult * mark_mult,
                buff_mult=atk_buff,
                attacker=p,
                target=mob,
                crit_mult=crit_mult_val,
            )
            applied = damage_monster(
                sim,
                mob,
                dmg,
                knock,
                px,
                pz,
                hit_stop,
                rolled_crit or step == 2 or is_heavy,
                events,
                aggro_on_hit=True,
                combo_step=step,
                is_heavy=is_heavy,
            )
            if applied > 0.0:
                if lifesteal > 0.0:
                    heal = compute_lifesteal_heal(applied, lifesteal, target=p)
                    if heal > 0.0:
                        p.hp = min(sim.effective_max_hp(), _finite_or(p.hp, 0.0) + heal)
                if mob in sim.monsters and combat_defs:
                    apply_on_hit_equipment_effects(
                        sim.rng,
                        combat_defs,
                        mob,
                        is_boss=_is_boss_tier(mob, edef),
                        target_max_hp=float(mob.max_hp),
                        now=_finite_or(getattr(sim, "play_seconds", 0.0), 0.0),
                    )


def cast_skill(sim: SimulationEngine, skill_id: str, events: list[GameEvent]) -> None:
    """15종 액티브 스킬 실행을 combat.execute_skill로 위임한다."""
    execute_skill(
        sim,
        skill_id,
        events,
        damage_monster_fn=damage_monster,
        safe_zone_fn=_is_in_safe_zone,
        safe_toast_fn=_emit_safe_zone_no_combat_toast,
        equip_bonuses_fn=_player_equip_bonuses,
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
    aggro_on_hit: bool = False,
    combo_step: int = 0,
    is_heavy: bool = False,
) -> float:
    """몬스터에 보호막 흡수·피해·질량/강인도 기반 넉백을 적용하고 실제 적용 피해량을 반환한다."""
    if not _is_finite_real(dmg):
        return 0.0
    if _is_finite_vec3(mob.pos) and _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
        return 0.0
    if _is_finite_real(src_x) and _is_finite_real(src_z) and _is_in_safe_zone(sim, float(src_x), float(src_z)):
        return 0.0
    if not _is_finite_real(mob.hp):
        mob.hp = 0.0
    if float(mob.hp) <= 0.0:
        return 0.0
    safe_dmg = max(0, min(1_000_000_000, int(round(float(dmg)))))
    if safe_dmg <= 0:
        return 0.0
    rem_dmg, _absorbed = status_engine.absorb_with_shield(mob, float(safe_dmg))
    hp_dmg = max(0, min(1_000_000_000, int(round(rem_dmg))))
    mob.hp -= hp_dmg
    mob.hurt_flash = 0.12

    ai_state = _mob_ai_state(mob)
    is_returning = (not mob.is_raider) and ai_state == "returning"
    if (
        aggro_on_hit
        and not mob.is_raider
        and ai_state == "idle"
        and _is_finite_vec3(sim.player.pos)
        and not _is_in_safe_zone(sim, sim.player.pos.x, sim.player.pos.z)
    ):
        _set_mob_attr(mob, "ai_state", "chase")
        _set_mob_attr(mob, "stuck_timer", 0.0)
        _set_mob_attr(mob, "return_regen_timer", 0.0)
        _sync_escorts_to_chase(sim, mob)

    mass, poise, _style = get_mob_physics(mob.enemy_id)
    safe_knock = 0.0 if is_returning else (clamp(float(knock), 0.0, 32.0) if _is_finite_real(knock) else 0.0)
    if _is_finite_real(src_x) and _is_finite_real(src_z) and _is_finite_vec3(mob.pos):
        kx, kz = normalize_2d(mob.pos.x - float(src_x), mob.pos.z - float(src_z))
    else:
        kx, kz = 0.0, 0.0
    if kx == 0.0 and kz == 0.0 and safe_knock > 0.0:
        kx, kz = normalize_2d(-mob.facing_x, -mob.facing_z)
        if kx == 0.0 and kz == 0.0:
            kx, kz = 1.0, 0.0
    eff_knock = min(32.0, safe_knock / max(0.5, mass))
    if not is_returning:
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
    safe_combo = int(combo_step) if isinstance(combo_step, int) and not isinstance(combo_step, bool) else 0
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
            killed=(mob.hp <= 0.0),
            combo_step=safe_combo,
            is_heavy=bool(is_heavy),
            enemy_id=mob.enemy_id,
        )
    )
    if mob.hp <= 0.0:
        kill_monster(sim, mob, events)
    return float(safe_dmg)


def damage_player(
    sim: SimulationEngine,
    raw_atk: float,
    events: list[GameEvent],
    *,
    src_x: float | None = None,
    src_z: float | None = None,
    knock: float = 0.0,
    attacker_mob: MonsterEntity | None = None,
) -> float:
    """방어력·보호막 흡수·가시 반사·적중 상태이상을 반영해 플레이어 피해를 적용하고 실제 적용 피해량을 반환한다."""
    if not _is_finite_real(raw_atk):
        return 0.0
    p = sim.player
    if _is_in_safe_zone(sim, p.pos.x, p.pos.z):
        return 0.0
    if (
        src_x is not None
        and src_z is not None
        and _is_finite_real(src_x)
        and _is_finite_real(src_z)
        and _is_in_safe_zone(sim, float(src_x), float(src_z))
    ):
        return 0.0
    if p.dash_inv_timer > 0.0 or p.hit_inv_timer > 0.0:
        return 0.0
    dmg = compute_damage(raw_atk, 0.0, sim.effective_armor_defense(), target=p)
    rem_dmg, _absorbed = status_engine.absorb_with_shield(p, float(dmg))
    hp_dmg = max(0, int(round(rem_dmg)))
    cur_hp = _finite_or(p.hp, 0.0)
    p.hp = max(0.0, cur_hp - hp_dmg)
    p.hit_inv_timer = HIT_INV_DURATION
    p.out_of_combat_timer = 0.0
    if sim.clock.raid_active:
        sim.clock.raid_damage_taken += hp_dmg
    payload: dict[str, Any] = {"damage": hp_dmg, "pos": p.pos.to_list()}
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

    # 몬스터 적중 상태이상 부여(on_hit_status)
    if attacker_mob is not None:
        edef_a = ENEMIES.get(attacker_mob.enemy_id)
        if edef_a is not None:
            eff_id = getattr(edef_a, "on_hit_status", None)
            chance = _finite_or(getattr(edef_a, "on_hit_status_chance", 0.0), 0.0)
            dur = _finite_or(getattr(edef_a, "on_hit_status_duration", 0.0), 0.0)
            if isinstance(eff_id, str) and eff_id and chance > 0.0 and dur > 0.0:
                if chance >= 1.0 or sim.rng.random() < chance:
                    status_engine.apply_status(
                        p,
                        eff_id,
                        dur,
                        is_boss=False,
                        max_hp=sim.effective_max_hp(),
                        source=edef_a.enemy_id,
                    )

    # 가시 반사(장비 thorns + crystal_aegis 반사 버프) 적용
    if attacker_mob is not None and attacker_mob in sim.monsters and _is_finite_vec3(p.pos):
        equip_thorns = _finite_or(_player_equip_bonuses(sim).get("thorns", 0.0), 0.0)
        aegis_thorns = (
            _finite_or(getattr(sim, "_aegis_thorns_bonus", 0.0), 0.0)
            if _finite_or(getattr(sim, "_aegis_thorns_timer", 0.0), 0.0) > 0.0
            else 0.0
        )
        thorns_ratio = min(MAX_THORNS, max(0.0, equip_thorns + aegis_thorns))
        reflected = compute_thorns_damage(dmg, thorns_ratio)
        if reflected > 0:
            damage_monster(sim, attacker_mob, reflected, 0.0, p.pos.x, p.pos.z, 0.0, False, events)
    return float(dmg)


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
            piercing = bool(getattr(proj, "piercing", False))
            hit_ids = getattr(proj, "hit_ids", None)
            if piercing and not isinstance(hit_ids, set):
                hit_ids = set()
            is_player_proj = proj.owner == "player"
            play_now = _finite_or(getattr(sim, "play_seconds", 0.0), 0.0)
            for mob in list(sim.monsters):
                if not _is_finite_vec3(mob.pos) or _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
                    continue
                if isinstance(hit_ids, set) and mob.entity_id in hit_ids:
                    continue
                edef = ENEMIES.get(mob.enemy_id)
                if edef is None:
                    continue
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
                    if splash_r > 0.0:
                        targets = [
                            m2
                            for m2 in list(sim.monsters)
                            if _is_finite_vec3(m2.pos)
                            and not _is_in_safe_zone(sim, m2.pos.x, m2.pos.z)
                            and not (isinstance(hit_ids, set) and m2.entity_id in hit_ids)
                            and math.hypot(m2.pos.x - proj.pos.x, m2.pos.z - proj.pos.z) <= splash_r
                        ]
                    else:
                        targets = [mob]
                    if not targets:
                        continue
                    knock = 3.0 if splash_r > 0.0 else 2.2
                    hstop = 0.025 if splash_r > 0.0 else 0.02
                    base_dmg = max(1, min(1_000_000_000, int(round(float(proj.damage))))) if _is_finite_real(proj.damage) else 1
                    raw_val = (
                        float(proj.raw_damage)
                        if (proj.raw_damage is not None and _is_finite_real(proj.raw_damage))
                        else float(base_dmg)
                    )
                    bonus_dmg = max(0.0, _finite_or(getattr(proj, "bonus_damage", 0.0), 0.0))
                    proj_is_crit = bool(getattr(proj, "is_crit", False))
                    if is_player_proj:
                        p_bonuses = _player_equip_bonuses(sim)
                        base_ls = _finite_or(p_bonuses.get("lifesteal", 0.0), 0.0)
                        berserk_ls = (
                            _finite_or(getattr(sim, "_berserk_lifesteal_bonus", 0.0), 0.0)
                            if _finite_or(getattr(sim, "_berserk_lifesteal_timer", 0.0), 0.0) > 0.0
                            else 0.0
                        )
                        lifesteal = min(MAX_LIFESTEAL, max(0.0, base_ls + berserk_ls))
                        cm_bonus = max(0.0, _finite_or(p_bonuses.get("crit_mult", 0.0), 0.0))
                        crit_mul = (BASE_CRIT_MULT + cm_bonus) if proj_is_crit else 1.0
                        mark_active = _finite_or(getattr(sim, "_hunters_mark_timer", 0.0), 0.0) > 0.0
                        mark_id = getattr(sim, "_hunters_mark_target_id", None) if mark_active else None
                        combat_defs = _player_combat_item_defs(sim)
                        is_silver = str(proj.proj_id).startswith("p_silver_")
                    else:
                        lifesteal = 0.0
                        crit_mul = 1.0
                        mark_id = None
                        combat_defs = []
                        is_silver = False

                    p_status = getattr(proj, "on_hit_status", None)
                    p_dur = _finite_or(getattr(proj, "on_hit_duration", 0.0), 0.0)
                    p_chance = _finite_or(getattr(proj, "on_hit_chance", 0.0), 0.0)
                    src_turret = bool(getattr(proj, "source_is_turret", False)) or proj.owner == "turret"
                    is_night = getattr(getattr(sim, "clock", None), "phase", None) == DayPhase.NIGHT

                    for tgt in targets:
                        if not _is_finite_vec3(tgt.pos) or _is_in_safe_zone(sim, tgt.pos.x, tgt.pos.z):
                            continue
                        tedef = ENEMIES.get(tgt.enemy_id)
                        if tedef is None:
                            continue
                        mark_mult = (
                            HUNTERS_MARK_DAMAGE_MULT
                            if (is_player_proj and mark_id is not None and tgt.entity_id == mark_id)
                            else 1.0
                        )
                        silver_mult = (
                            1.25
                            if (
                                is_silver
                                and (
                                    _is_boss_tier(tgt, tedef)
                                    or tgt.enemy_id in _SILVER_BONUS_ENEMIES
                                    or is_night
                                )
                            )
                            else 1.0
                        )
                        dmg = (
                            compute_damage(
                                raw_val + bonus_dmg,
                                0.0,
                                tedef.defense,
                                attack_type_mult=mark_mult * silver_mult,
                                target=tgt,
                                crit_mult=crit_mul,
                            )
                            if proj.apply_defense
                            else base_dmg
                        )
                        applied = damage_monster(
                            sim,
                            tgt,
                            dmg,
                            knock,
                            proj.pos.x,
                            proj.pos.z,
                            hstop,
                            proj_is_crit,
                            events,
                            aggro_on_hit=is_player_proj,
                        )
                        if isinstance(hit_ids, set):
                            hit_ids.add(tgt.entity_id)
                        if applied > 0.0:
                            if is_player_proj and lifesteal > 0.0:
                                heal = compute_lifesteal_heal(applied, lifesteal, target=p)
                                if heal > 0.0:
                                    p.hp = min(sim.effective_max_hp(), _finite_or(p.hp, 0.0) + heal)
                            if tgt in sim.monsters:
                                if isinstance(p_status, str) and p_status and p_dur > 0.0 and p_chance > 0.0:
                                    if p_chance >= 1.0 or sim.rng.random() < p_chance:
                                        p_power = 6.0 if (src_turret and p_status == "burn") else 0.0
                                        status_engine.apply_status(
                                            tgt,
                                            p_status,
                                            p_dur,
                                            p_power,
                                            is_boss=_is_boss_tier(tgt, tedef),
                                            max_hp=float(tgt.max_hp),
                                            now=play_now,
                                            source=proj.kind,
                                        )
                                if is_player_proj and combat_defs:
                                    apply_on_hit_equipment_effects(
                                        sim.rng,
                                        combat_defs,
                                        tgt,
                                        is_boss=_is_boss_tier(tgt, tedef),
                                        target_max_hp=float(tgt.max_hp),
                                        now=play_now,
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
                            intensity=1.0 if proj.splash_radius > 0.0 else 0.75,
                            material="flesh",
                            color_hex=proj.color_hex,
                            radius=max(0.35, proj.splash_radius),
                        ),
                    )
                    if not piercing:
                        hit = True
                        break
        elif not hit and proj.owner == "enemy":
            if math.hypot(p.pos.x - proj.pos.x, p.pos.z - proj.pos.z) < 0.72 and abs((p.pos.y + 0.9) - proj.pos.y) < 1.2:
                applied_p = damage_player(
                    sim,
                    proj.damage,
                    events,
                    src_x=prev_pos.x,
                    src_z=prev_pos.z,
                    knock=5.5 if proj.kind == "boulder" else 3.5,
                )
                if applied_p > 0.0 and not _is_in_safe_zone(sim, p.pos.x, p.pos.z) and float(p.hp) > 0.0:
                    p_status = getattr(proj, "on_hit_status", None)
                    p_dur = _finite_or(getattr(proj, "on_hit_duration", 0.0), 0.0)
                    p_chance = _finite_or(getattr(proj, "on_hit_chance", 0.0), 0.0)
                    if isinstance(p_status, str) and p_status and p_dur > 0.0 and p_chance > 0.0:
                        if p_chance >= 1.0 or sim.rng.random() < p_chance:
                            status_engine.apply_status(
                                p,
                                p_status,
                                p_dur,
                                is_boss=False,
                                max_hp=sim.effective_max_hp(),
                                now=_finite_or(getattr(sim, "play_seconds", 0.0), 0.0),
                                source=proj.kind,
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


def update_hazard_zones(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """지속 독 장판(venom_rain) 및 지연 낙하 예고(meteor_strike 0.6s)를 갱신한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None:
        return
    zones = getattr(sim, "_hazard_zones", None)
    if not isinstance(zones, list) or not zones:
        return
    p = sim.player
    play_now = _finite_or(getattr(sim, "play_seconds", 0.0), 0.0)
    mark_active = _finite_or(getattr(sim, "_hunters_mark_timer", 0.0), 0.0) > 0.0
    mark_id = getattr(sim, "_hunters_mark_target_id", None) if mark_active else None
    remaining_zones: list[dict[str, Any]] = []

    for zone in zones:
        if not isinstance(zone, dict):
            continue
        kind = zone.get("kind", "")
        cx = _finite_or(zone.get("x", 0.0), 0.0)
        cy = _finite_or(zone.get("y", 0.0), 0.0)
        cz = _finite_or(zone.get("z", 0.0), 0.0)
        radius = max(0.5, _finite_or(zone.get("radius", 3.5), 3.5))
        rem = _finite_or(zone.get("remaining", 0.0), 0.0) - safe_dt
        zone["remaining"] = rem

        if _is_in_safe_zone(sim, cx, cz):
            continue

        if kind == "venom_rain":
            tick_int = max(0.1, _finite_or(zone.get("tick_interval", 0.5), 0.5))
            accum = _finite_or(zone.get("tick_accum", 0.0), 0.0) + safe_dt
            if accum >= tick_int:
                accum -= tick_int
                weapon_atk = int(_finite_or(zone.get("weapon_atk", 0.0), 0.0))
                atk_buff = _finite_or(zone.get("atk_buff", 1.0), 1.0)
                dmg_mult = _finite_or(zone.get("damage_mult", 0.25), 0.25)
                lifesteal = min(MAX_LIFESTEAL, max(0.0, _finite_or(zone.get("lifesteal", 0.0), 0.0)))
                for mob in list(sim.monsters):
                    if not _is_finite_vec3(mob.pos) or _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
                        continue
                    if abs(float(mob.pos.y) - cy) > 3.0:
                        continue
                    if math.hypot(float(mob.pos.x) - cx, float(mob.pos.z) - cz) <= radius:
                        edef = ENEMIES.get(mob.enemy_id)
                        if edef is None:
                            continue
                        mark_mult = HUNTERS_MARK_DAMAGE_MULT if (mark_id is not None and mob.entity_id == mark_id) else 1.0
                        dmg = compute_damage(
                            p.base_attack,
                            weapon_atk,
                            edef.defense,
                            attack_type_mult=dmg_mult * mark_mult,
                            buff_mult=atk_buff,
                            attacker=p,
                            target=mob,
                        )
                        applied = damage_monster(sim, mob, dmg, 0.0, cx, cz, 0.0, False, events, aggro_on_hit=True)
                        if applied > 0.0:
                            if lifesteal > 0.0 and float(p.hp) > 0.0:
                                heal = compute_lifesteal_heal(applied, lifesteal, target=p)
                                if heal > 0.0:
                                    p.hp = min(sim.effective_max_hp(), _finite_or(p.hp, 0.0) + heal)
                            if mob in sim.monsters:
                                status_engine.apply_status(
                                    mob,
                                    "poison",
                                    4.0,
                                    power=status_engine.DEFAULT_STATUS_POWER[status_engine.STATUS_POISON],
                                    is_boss=_is_boss_tier(mob, edef),
                                    max_hp=float(mob.max_hp),
                                    now=play_now,
                                    source="venom_rain",
                                )
            zone["tick_accum"] = accum
            if rem > 0.0:
                remaining_zones.append(zone)
        elif kind == "meteor_strike":
            if rem <= 0.0:
                weapon_atk = int(_finite_or(zone.get("weapon_atk", 0.0), 0.0))
                atk_buff = _finite_or(zone.get("atk_buff", 1.0), 1.0)
                dmg_mult = _finite_or(zone.get("damage_mult", 3.1), 3.1)
                knock = _finite_or(zone.get("knockback", 8.0), 8.0)
                burn_dur = _finite_or(zone.get("status_duration", 5.0), 5.0)
                lifesteal = min(MAX_LIFESTEAL, max(0.0, _finite_or(zone.get("lifesteal", 0.0), 0.0)))
                is_crit = bool(zone.get("is_crit", True))
                crit_mul = max(1.0, _finite_or(zone.get("crit_mul", 1.0), 1.0))
                for mob in list(sim.monsters):
                    if not _is_finite_vec3(mob.pos) or _is_in_safe_zone(sim, mob.pos.x, mob.pos.z):
                        continue
                    if abs(float(mob.pos.y) - cy) > 3.5:
                        continue
                    if math.hypot(float(mob.pos.x) - cx, float(mob.pos.z) - cz) <= radius:
                        edef = ENEMIES.get(mob.enemy_id)
                        if edef is None:
                            continue
                        mark_mult = HUNTERS_MARK_DAMAGE_MULT if (mark_id is not None and mob.entity_id == mark_id) else 1.0
                        dmg = compute_damage(
                            p.base_attack,
                            weapon_atk,
                            edef.defense,
                            attack_type_mult=dmg_mult * mark_mult,
                            buff_mult=atk_buff,
                            attacker=p,
                            target=mob,
                            crit_mult=crit_mul,
                        )
                        applied = damage_monster(
                            sim,
                            mob,
                            dmg,
                            knock,
                            cx,
                            cz,
                            0.055,
                            is_crit,
                            events,
                            extra_lift=1.5,
                            aggro_on_hit=True,
                        )
                        if applied > 0.0:
                            if lifesteal > 0.0 and float(p.hp) > 0.0:
                                heal = compute_lifesteal_heal(applied, lifesteal, target=p)
                                if heal > 0.0:
                                    p.hp = min(sim.effective_max_hp(), _finite_or(p.hp, 0.0) + heal)
                            if mob in sim.monsters:
                                status_engine.apply_status(
                                    mob,
                                    "burn",
                                    burn_dur,
                                    power=6.0,
                                    is_boss=_is_boss_tier(mob, edef),
                                    max_hp=float(mob.max_hp),
                                    now=play_now,
                                    source="meteor_strike",
                                )
                _emit_cue(
                    sim,
                    PhysicsCue(
                        kind="proj_impact",
                        pos=Vec3(cx, cy + 0.5, cz),
                        normal=Vec3(0.0, 1.0, 0.0),
                        intensity=1.2,
                        material="fire",
                        color_hex="#EA580C",
                        radius=radius,
                    ),
                )
            else:
                remaining_zones.append(zone)

    zones[:] = remaining_zones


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

