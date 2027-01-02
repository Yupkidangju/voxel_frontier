"""핵&슬래시 전투 수식·콤보·대시·무기군/보조장비 분화·15종 스킬 실행 모듈.

Spec: spec.md §13 확정 수식, docs/design/v0.8.0_expansion_spec.md §2.3~§2.5, §3.2
"""

from __future__ import annotations

import math
from typing import Any, Callable, Iterable

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.math_utils import clamp, normalize_2d
from voxel_frontier.core.types import GameMode, PhysicsCue, Vec3
from voxel_frontier.data.catalog import ENEMIES, ITEMS, SKILLS, tr
from voxel_frontier.game import status as status_engine
from voxel_frontier.game.entities import ProjectileEntity
from voxel_frontier.game.lifestyle import apply_timed_buff
from voxel_frontier.world.physics import collides_aabb, default_solid_query, move_and_collide_detailed, raycast_voxel


COMBO_MULTS = (1.0, 1.15, 1.45)
COMBO_KNOCKBACK = (2.8, 3.4, 6.2)
COMBO_HIT_STOP = (0.032, 0.040, 0.072)
COMBO_WINDOW = 0.65
HEAVY_ATTACK_MULT = 1.55
HEAVY_STAMINA_COST = 18.0

DASH_SPEED = 16.5
DASH_DURATION = 0.20
DASH_STAMINA_COST = 22.0
DASH_INV_DURATION = 0.24
DASH_COOLDOWN = 0.65
HIT_INV_DURATION = 0.45

BASE_CRIT_MULT: float = 1.5
MAX_CRIT_CHANCE: float = 0.60
MAX_LIFESTEAL: float = 0.25
MAX_THORNS: float = 0.40
SKILL_SLOT_COUNT: int = 4
_DEFAULT_EQUIPPED_SKILLS: tuple[str, ...] = ("whirlwind", "ground_slam", "vital_surge", "")

GRIMOIRE_COOLDOWN_MULT: float = 0.85
GRIMOIRE_STAMINA_MULT: float = 0.85
QUIVER_RANGED_SPEED_MULT: float = 1.15
HUNTERS_MARK_DAMAGE_MULT: float = 1.30
BERSERK_ROAR_LIFESTEAL_BONUS: float = 0.12
CRYSTAL_AEGIS_SHIELD_RATIO: float = 0.30
CRYSTAL_AEGIS_THORNS_BONUS: float = 0.35

# 무기군별 전투 특성 (기존 검/도끼/활/지팡이 기본값 100% 보존 + 대검·단검 차별화)
WEAPON_CLASS_PROFILES: dict[str, dict[str, Any]] = {
    "sword": {
        "arc_deg": 120.0,
        "knockback_mult": 1.0,
        "heavy_mult": HEAVY_ATTACK_MULT,
        "is_ranged": False,
    },
    "axe": {
        "arc_deg": 140.0,
        "knockback_mult": 1.0,
        "heavy_mult": HEAVY_ATTACK_MULT,
        "is_ranged": False,
    },
    "greatsword": {
        "arc_deg": 160.0,
        "knockback_mult": 1.35,
        "heavy_mult": 1.70,
        "is_ranged": False,
    },
    "dagger": {
        "arc_deg": 95.0,
        "knockback_mult": 0.70,
        "heavy_mult": 1.40,
        "is_ranged": False,
    },
    "bow": {
        "arc_deg": 120.0,
        "knockback_mult": 1.0,
        "heavy_mult": HEAVY_ATTACK_MULT,
        "is_ranged": True,
        "proj_speed": 20.0,
        "proj_gravity": 4.2,
        "splash_radius": 0.0,
        "proj_color": "#FDE047",
        "proj_kind": "arrow",
    },
    "staff": {
        "arc_deg": 120.0,
        "knockback_mult": 1.0,
        "heavy_mult": HEAVY_ATTACK_MULT,
        "is_ranged": True,
        "proj_speed": 14.0,
        "proj_gravity": 0.0,
        "splash_radius": 1.6,
        "proj_color": "#A78BFA",
        "proj_kind": "orb",
    },
}

_MAX_COMBAT_DAMAGE: float = 1_000_000_000.0
_MAX_MINE_TIME: float = 1_000_000.0
_PLAYER_HALF_W: float = 0.31
_PLAYER_HEIGHT: float = 1.75


def _is_finite_real(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _finite_or(value: object, default: float) -> float:
    return float(value) if _is_finite_real(value) else default  # type: ignore[arg-type]


def _is_finite_vec3(v: object) -> bool:
    return (
        isinstance(v, Vec3)
        and _is_finite_real(v.x)
        and _is_finite_real(v.y)
        and _is_finite_real(v.z)
        and max(abs(float(v.x)), abs(float(v.y)), abs(float(v.z))) <= 1e7
    )


def resolve_weapon_class(idef_or_kind: Any) -> str:
    """아이템 정의 또는 kind 문자열에서 정규화된 무기군('sword'|'axe'|'greatsword'|'dagger'|'bow'|'staff')을 반환한다."""
    if idef_or_kind is None:
        return "sword"
    if isinstance(idef_or_kind, str):
        if idef_or_kind in WEAPON_CLASS_PROFILES:
            return idef_or_kind
        kind = idef_or_kind
        wcls = ""
    else:
        wcls = getattr(idef_or_kind, "weapon_class", "") or ""
        kind = getattr(idef_or_kind, "kind", "") or ""
    if isinstance(wcls, str) and wcls in WEAPON_CLASS_PROFILES:
        return wcls
    if isinstance(kind, str) and kind.startswith("weapon_"):
        suffix = kind[len("weapon_"):]
        if suffix in WEAPON_CLASS_PROFILES:
            return suffix
    return "sword"


def weapon_class_profile(idef_or_kind: Any) -> dict[str, Any]:
    """무기군 특성 사전을 반환한다."""
    return WEAPON_CLASS_PROFILES[resolve_weapon_class(idef_or_kind)]


def weapon_arc_deg(idef_or_kind: Any) -> float:
    """무기군에 따른 근접 부채꼴 각도를 반환한다."""
    return float(weapon_class_profile(idef_or_kind)["arc_deg"])


def resolve_offhand_archetype(inventory_or_item: Any) -> str | None:
    """보조장비 슬롯('offhand')의 아키타입('shield'|'quiver'|'grimoire'|'cloak'|None)을 판별한다."""
    item_id: str | None = None
    if isinstance(inventory_or_item, str):
        item_id = inventory_or_item
    elif hasattr(inventory_or_item, "equipment"):
        eq = getattr(inventory_or_item, "equipment", None)
        if isinstance(eq, dict):
            stack = eq.get("offhand")
            if stack is not None:
                item_id = getattr(stack, "item_id", None)
    elif hasattr(inventory_or_item, "item_id"):
        item_id = getattr(inventory_or_item, "item_id", None)
    if not isinstance(item_id, str) or not item_id:
        return None
    if item_id.endswith("_shield") or "shield" in item_id:
        return "shield"
    if item_id.endswith("_quiver") or "quiver" in item_id:
        return "quiver"
    if item_id.endswith("_grimoire") or "grimoire" in item_id:
        return "grimoire"
    if item_id.endswith("_cloak") or "cloak" in item_id:
        return "cloak"
    return None


def offhand_skill_modifiers(inventory: Any) -> tuple[float, float]:
    """보조장비 마도서(`grimoire`) 착용 시 스킬 쿨타임 -15%, 스태미나 소모 -15% 배율을 반환한다."""
    if resolve_offhand_archetype(inventory) == "grimoire":
        return GRIMOIRE_COOLDOWN_MULT, GRIMOIRE_STAMINA_MULT
    return 1.0, 1.0


def offhand_ranged_speed_mult(inventory: Any, weapon_class: str) -> float:
    """보조장비 화살통(`quiver`) 착용 시 활(`bow`) 공격 속도 +15% 배율을 반환한다."""
    if weapon_class == "bow" and resolve_offhand_archetype(inventory) == "quiver":
        return QUIVER_RANGED_SPEED_MULT
    return 1.0


def compute_damage(
    base_attack: float,
    weapon_attack: float,
    target_defense: float,
    combo_mult: float = 1.0,
    attack_type_mult: float = 1.0,
    buff_mult: float = 1.0,
    *,
    attacker: Any = None,
    target: Any = None,
    crit_mult: float = 1.0,
) -> int:
    if not all(
        _is_finite_real(v)
        for v in (base_attack, weapon_attack, target_defense, combo_mult, attack_type_mult, buff_mult, crit_mult)
    ):
        return 1
    atk_status_mult = status_engine.attack_damage_multiplier(attacker) if attacker is not None else 1.0
    def_status_mult = status_engine.defense_multiplier(target) if target is not None else 1.0
    eff_crit = float(crit_mult)
    if eff_crit <= 0.0:
        return 1
    raw = (
        (float(base_attack) + float(weapon_attack))
        * float(combo_mult)
        * float(attack_type_mult)
        * float(buff_mult)
        * atk_status_mult
        * eff_crit
    )
    eff_def = max(0.0, float(target_defense)) * def_status_mult
    denom = 100.0 + eff_def
    if not (math.isfinite(raw) and math.isfinite(denom)) or denom <= 0.0 or raw <= 0.0:
        return 1
    scaled = raw * 100.0 / denom
    if not math.isfinite(scaled):
        scaled = (raw / denom) * 100.0
    if not math.isfinite(scaled):
        return 1
    return max(1, round(min(_MAX_COMBAT_DAMAGE, scaled)))


def roll_critical(
    rng: Any,
    crit_chance: float,
    crit_mult_bonus: float = 0.0,
) -> tuple[bool, float]:
    """장비·세트 치명타 확률을 결정론적으로 판정해 (is_crit, crit_mult)를 반환한다."""
    if not _is_finite_real(crit_chance):
        return False, 1.0
    chance = max(0.0, min(MAX_CRIT_CHANCE, float(crit_chance)))
    if chance <= 0.0:
        return False, 1.0
    bonus = max(0.0, min(5.0, float(crit_mult_bonus))) if _is_finite_real(crit_mult_bonus) else 0.0
    if rng is not None and callable(getattr(rng, "random", None)):
        if float(rng.random()) < chance:
            return True, BASE_CRIT_MULT + bonus
    return False, 1.0


def compute_lifesteal_heal(
    damage_dealt: float,
    lifesteal_ratio: float,
    target: Any = None,
) -> float:
    """흡혈 비율(상한 25%)과 대상 회복 배율(`poison` 등)을 반영한 회복량을 계산한다."""
    if not (_is_finite_real(damage_dealt) and _is_finite_real(lifesteal_ratio)):
        return 0.0
    dmg = float(damage_dealt)
    ratio = max(0.0, min(MAX_LIFESTEAL, float(lifesteal_ratio)))
    if dmg <= 0.0 or ratio <= 0.0:
        return 0.0
    heal_mult = status_engine.healing_multiplier(target) if target is not None else 1.0
    val = dmg * ratio * heal_mult
    return val if math.isfinite(val) and val > 0.0 else 0.0


def compute_thorns_damage(incoming_damage: float, thorns_ratio: float) -> int:
    """가시 반사 비율(상한 40%)에 따른 반사 피해를 계산한다."""
    if not (_is_finite_real(incoming_damage) and _is_finite_real(thorns_ratio)):
        return 0
    dmg = float(incoming_damage)
    ratio = max(0.0, min(MAX_THORNS, float(thorns_ratio)))
    if dmg <= 0.0 or ratio <= 0.0:
        return 0
    val = dmg * ratio
    if not math.isfinite(val) or val <= 0.0:
        return 0
    return max(1, round(min(_MAX_COMBAT_DAMAGE, val)))


def effective_attack_cooldown(
    base_speed: float,
    attacker: Any = None,
    *,
    is_heavy: bool = False,
    speed_bonus_mult: float = 1.0,
) -> float:
    """공격 속도 상태이상(`chill`/`haste`), 화살통 속도 보너스, 강공격 배율을 반영한 공격 쿨타임을 반환한다."""
    if not _is_finite_real(base_speed) or float(base_speed) <= 0.0:
        return 0.34 * (1.28 if is_heavy else 1.0)
    spd_mult = status_engine.attack_speed_multiplier(attacker) if attacker is not None else 1.0
    extra = float(speed_bonus_mult) if _is_finite_real(speed_bonus_mult) and float(speed_bonus_mult) > 0.0 else 1.0
    raw = (float(base_speed) * (1.28 if is_heavy else 1.0)) / max(0.25, spd_mult * extra)
    return max(0.08, min(10.0, raw)) if math.isfinite(raw) else 0.34


def apply_on_hit_equipment_effects(
    rng: Any,
    item_defs: Iterable[Any],
    target: Any,
    *,
    is_boss: bool = False,
    target_max_hp: float = 100.0,
    now: float = 0.0,
) -> list[str]:
    """장착·사용 장비의 `on_hit_effect` 발동 확률을 판정해 대상에게 상태이상을 부여한다."""
    applied: list[str] = []
    rand_fn = getattr(rng, "random", None) if rng is not None else None
    for idef in item_defs:
        if idef is None:
            continue
        eff_id = getattr(idef, "on_hit_effect", None)
        chance_raw = getattr(idef, "on_hit_chance", 0.0)
        dur_raw = getattr(idef, "on_hit_duration", 0.0)
        if not isinstance(eff_id, str) or not eff_id:
            continue
        if not (_is_finite_real(chance_raw) and _is_finite_real(dur_raw)):
            continue
        chance = max(0.0, min(1.0, float(chance_raw)))
        dur = float(dur_raw)
        if chance <= 0.0 or dur <= 0.0:
            continue
        if chance < 1.0:
            if not callable(rand_fn) or float(rand_fn()) >= chance:
                continue
        src_id = getattr(idef, "item_id", "")
        if status_engine.apply_status(
            target,
            eff_id,
            dur,
            is_boss=is_boss,
            max_hp=target_max_hp,
            now=now,
            source=src_id if isinstance(src_id, str) else "",
        ):
            applied.append(eff_id)
    return applied


def resolve_equipped_skill(player: Any, slot_index: int) -> str | None:
    """4슬롯 로드아웃(`equipped_skills[0..3]`)에서 해금 여부를 검증해 스킬 ID를 반환한다."""
    if isinstance(slot_index, bool) or not isinstance(slot_index, int):
        return None
    if slot_index < 0 or slot_index >= SKILL_SLOT_COUNT:
        return None
    raw_eq = getattr(player, "equipped_skills", None)
    if isinstance(raw_eq, (list, tuple)):
        equipped = raw_eq
    else:
        equipped = _DEFAULT_EQUIPPED_SKILLS
    if slot_index >= len(equipped):
        return None
    sid = equipped[slot_index]
    if not isinstance(sid, str) or not sid:
        return None
    unlocked = getattr(player, "unlocked_skills", None)
    if unlocked is not None and sid not in unlocked:
        return None
    return sid


def can_cast_skill(player: Any, skill_id: str) -> tuple[bool, str]:
    """스킬 해금 여부, 행동 불가 상태 및 동적 쿨다운을 검사한다."""
    if not isinstance(skill_id, str) or not skill_id:
        return False, "invalid"
    if status_engine.is_immobilized(player):
        return False, "immobilized"
    unlocked = getattr(player, "unlocked_skills", None)
    if unlocked is not None and skill_id not in unlocked:
        return False, "locked"
    cds = getattr(player, "skill_cooldowns", None)
    if isinstance(cds, dict):
        rem = cds.get(skill_id, 0.0)
        if _is_finite_real(rem) and float(rem) > 0.0:
            return False, "cooldown"
    return True, ""


def _safe_forward_dash(
    sim: Any,
    fx: float,
    fz: float,
    distance: float,
    *,
    safe_zone_fn: Callable[[float, float], bool] | None = None,
    events: list[GameEvent] | None = None,
) -> tuple[float, float, float, float]:
    """플레이어를 (fx, fz) 방향으로 최대 distance만큼 충돌·안전지대 경계 안전 이동시키고 (start_x, start_z, end_x, end_z)를 반환한다."""
    p = sim.player
    # 탈것 탑승 중 대시 스킬 사용 시 1틱 좌표 탈동기를 방지하기 위해 안전 하차한다
    riding_id = getattr(p, "riding_vehicle_id", None)
    if riding_id is not None:
        vehicles = getattr(sim, "vehicles", None)
        veh = vehicles.get(riding_id) if isinstance(vehicles, dict) else None
        p.riding_vehicle_id = None
        if events is not None and veh is not None:
            events.append(make_event(EventKind.VEHICLE_TOGGLE, kind=veh.kind, mounted=False))
    start_x, start_z = float(p.pos.x), float(p.pos.z)
    blocked = sim._blocked_structure_cells() if callable(getattr(sim, "_blocked_structure_cells", None)) else set()
    is_solid = default_solid_query(sim.world, blocked)
    step_q_fn = getattr(sim, "_stairs_step_query", None)
    step_q = step_q_fn() if callable(step_q_fn) else None
    steps = max(4, int(math.ceil(distance / 0.5)))
    step_dt = 0.02
    speed = distance / (steps * step_dt)
    saved_vy = _finite_or(p.vel.y, 0.0)
    dash_vel = Vec3(fx * speed, 0.0, fz * speed)
    for _ in range(steps):
        prev_pos = p.pos.copy()
        res = move_and_collide_detailed(
            p.pos,
            dash_vel,
            step_dt,
            _PLAYER_HALF_W,
            _PLAYER_HEIGHT,
            is_solid,
            was_on_ground=bool(p.on_ground),
            step_query=step_q,
        )
        if callable(safe_zone_fn) and safe_zone_fn(float(p.pos.x), float(p.pos.z)):
            p.pos.x = prev_pos.x
            p.pos.y = prev_pos.y
            p.pos.z = prev_pos.z
            break
        if res.hit_x and res.hit_z:
            break
    p.vel.y = saved_vy
    return start_x, start_z, float(p.pos.x), float(p.pos.z)


def _segment_enters_safe_zone_2d(
    sim: Any,
    x0: float,
    z0: float,
    x1: float,
    z1: float,
    in_safe_fn: Callable[[float, float], bool],
) -> bool:
    """선분 (x0, z0)->(x1, z1)이 안전지대 원과 교차하는지 검사한다."""
    if not all(_is_finite_real(v) for v in (x0, z0, x1, z1)):
        return False
    fx0, fz0, fx1, fz1 = float(x0), float(z0), float(x1), float(z1)
    plan = getattr(getattr(sim, "world", None), "settlement_plan", None)
    if plan is None:
        return in_safe_fn(fx0, fz0) or in_safe_fn(fx1, fz1)
    dx, dz = fx1 - fx0, fz1 - fz0
    seg_len2 = dx * dx + dz * dz
    for rec in getattr(plan, "settlements", ()):
        r = float(rec.safe_radius)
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


def _has_hook_los(
    sim: Any,
    origin: Vec3,
    target: Vec3,
    blocked: set[tuple[int, int, int]],
) -> bool:
    """갈고리 발사점과 대상 사이 직선 시야선(고체 지형·구조물 차단 여부)을 검사한다."""
    dx = target.x - origin.x
    dy = target.y - origin.y
    dz = target.z - origin.z
    dist = math.hypot(dx, dy, dz)
    if dist <= 1e-4:
        return True
    hit = raycast_voxel(
        origin,
        Vec3(dx / dist, dy / dist, dz / dist),
        dist,
        sim.world,
        include_non_solid=False,
        extra_targets=blocked,
    )
    return hit is None or hit.distance >= dist - 0.35


def _has_solid_ground_below(
    wx: float,
    wy: float,
    wz: float,
    is_solid: Callable[[int, int, int], bool],
) -> bool:
    """착지 후보 좌표 아래(최대 2블록 이내)에 고체 지면이 존재하는지 확인한다."""
    bx, bz = math.floor(wx), math.floor(wz)
    base_y = math.floor(wy)
    for dy in (0, -1, -2):
        by = base_y + dy
        if by >= 0 and is_solid(bx, by, bz):
            return True
    return False


def _point_to_segment_dist_2d(
    px: float,
    pz: float,
    ax: float,
    az: float,
    bx: float,
    bz: float,
) -> float:
    dx, dz = bx - ax, bz - az
    len2 = dx * dx + dz * dz
    if len2 <= 1e-8:
        return math.hypot(px - ax, pz - az)
    t = clamp(((px - ax) * dx + (pz - az) * dz) / len2, 0.0, 1.0)
    return math.hypot(px - (ax + dx * t), pz - (az + dz * t))


def _is_mob_boss(mob: Any) -> bool:
    edef = ENEMIES.get(getattr(mob, "enemy_id", ""))
    if edef is None:
        return False
    tier = getattr(mob, "tier", None) or getattr(edef, "tier", "regular")
    return bool(edef.is_boss or tier in ("mid_boss", "rare_boss", "main_boss"))


def _effective_lifesteal_ratio(sim: Any, equip_bonuses_fn: Callable[[Any], dict[str, Any]] | None) -> float:
    bonuses = equip_bonuses_fn(sim) if callable(equip_bonuses_fn) else {}
    base_ls = _finite_or(bonuses.get("lifesteal", 0.0), 0.0) if isinstance(bonuses, dict) else 0.0
    extra_ls = (
        _finite_or(getattr(sim, "_berserk_lifesteal_bonus", 0.0), 0.0)
        if _finite_or(getattr(sim, "_berserk_lifesteal_timer", 0.0), 0.0) > 0.0
        else 0.0
    )
    return min(MAX_LIFESTEAL, max(0.0, base_ls + extra_ls))


def _hunters_mark_mult_for(sim: Any, mob: Any) -> float:
    if _finite_or(getattr(sim, "_hunters_mark_timer", 0.0), 0.0) <= 0.0:
        return 1.0
    if getattr(sim, "_hunters_mark_target_id", None) == getattr(mob, "entity_id", None):
        return HUNTERS_MARK_DAMAGE_MULT
    return 1.0


def execute_skill(
    sim: Any,
    skill_id: str,
    events: list[GameEvent],
    *,
    damage_monster_fn: Callable[..., float | None] | None = None,
    safe_zone_fn: Callable[[Any, float, float], bool] | None = None,
    safe_toast_fn: Callable[[Any, list[GameEvent]], None] | None = None,
    equip_bonuses_fn: Callable[[Any], dict[str, Any]] | None = None,
) -> bool:
    """15종 액티브 스킬(근접 5·원거리 5·마법/생존 5)의 런타임 실행 엔진."""
    mode = getattr(sim, "mode", GameMode.PLAYING)
    if mode != GameMode.PLAYING:
        return False
    sdef = SKILLS.get(skill_id)
    if sdef is None:
        return False
    p = sim.player
    if not _is_finite_real(getattr(p, "hp", 0.0)) or float(p.hp) <= 0.0:
        return False
    if not _is_finite_vec3(p.pos):
        return False
    ok_cast, reason = can_cast_skill(p, skill_id)
    if not ok_cast:
        if reason == "cooldown":
            events.append(make_event(EventKind.TOAST, text=tr("toast.skill_cd")))
        return False

    def _in_safe(x: float, z: float) -> bool:
        if callable(safe_zone_fn):
            return bool(safe_zone_fn(sim, x, z))
        sim_safe = getattr(sim, "is_in_safe_zone", None)
        return bool(sim_safe(x, z)) if callable(sim_safe) else False

    def _emit_safe_block() -> None:
        if callable(safe_toast_fn):
            safe_toast_fn(sim, events)
        else:
            events.append(make_event(EventKind.TOAST, text=tr("toast.safe_zone_no_combat")))

    if sdef.is_offensive and _in_safe(p.pos.x, p.pos.z):
        _emit_safe_block()
        return False

    fx, fz = normalize_2d(_finite_or(p.facing_x, 0.0), _finite_or(p.facing_z, 1.0))
    if fx == 0.0 and fz == 0.0:
        fx, fz = 0.0, 1.0

    # 투사형 장판/낙하 스킬의 착탄 지점이 안전지대 내부이면 스태미나·쿨타임 소모 전 차단한다
    aoe_center: tuple[float, float] | None = None
    if skill_id in ("venom_rain", "meteor_strike"):
        lead = 4.0 if skill_id == "venom_rain" else 4.5
        cx, cz = float(p.pos.x) + fx * lead, float(p.pos.z) + fz * lead
        best_d = 10.0
        for mob in sim.monsters:
            if not _is_finite_vec3(mob.pos) or _in_safe(mob.pos.x, mob.pos.z):
                continue
            d = math.hypot(mob.pos.x - p.pos.x, mob.pos.z - p.pos.z)
            if d <= best_d:
                best_d = d
                cx, cz = float(mob.pos.x), float(mob.pos.z)
        if _in_safe(cx, cz):
            _emit_safe_block()
            return False
        aoe_center = (cx, cz)

    cd_mult, stam_mult = offhand_skill_modifiers(getattr(sim, "inventory", None))
    req_stam = sdef.stamina_cost * stam_mult
    if p.stamina < req_stam:
        events.append(make_event(EventKind.TOAST, text=tr("toast.no_stamina")))
        return False

    p.stamina = max(0.0, p.stamina - req_stam)
    p.skill_cooldowns[skill_id] = sdef.cooldown * cd_mult
    p.out_of_combat_timer = 0.0
    events.append(make_event(EventKind.SKILL_CAST, skill_id=skill_id, pos=p.pos.to_list(), radius=sdef.radius))

    # --- 비공격(생존·버프) 스킬 3종 ---
    if skill_id == "vital_surge":
        max_hp = sim.effective_max_hp()
        heal_amt = max_hp * sdef.heal_ratio * status_engine.healing_multiplier(p)
        p.hp = min(max_hp, p.hp + heal_amt)
        p.buff_attack_mult, p.buff_attack_timer = apply_timed_buff(
            p.buff_attack_mult, p.buff_attack_timer, sdef.buff_mult, sdef.buff_duration
        )
        p.buff_speed_mult, p.buff_speed_timer = apply_timed_buff(
            p.buff_speed_mult, p.buff_speed_timer, sdef.buff_mult, sdef.buff_duration
        )
        return True

    if skill_id == "berserk_roar":
        dur = sdef.buff_duration if sdef.buff_duration > 0.0 else 7.0
        status_engine.apply_status(p, "haste", dur, max_hp=sim.effective_max_hp(), source=skill_id)
        p.buff_attack_mult, p.buff_attack_timer = apply_timed_buff(
            p.buff_attack_mult, p.buff_attack_timer, sdef.buff_mult, dur
        )
        if hasattr(sim, "_berserk_lifesteal_timer"):
            sim._berserk_lifesteal_timer = max(_finite_or(sim._berserk_lifesteal_timer, 0.0), dur)
            sim._berserk_lifesteal_bonus = max(_finite_or(sim._berserk_lifesteal_bonus, 0.0), BERSERK_ROAR_LIFESTEAL_BONUS)
        return True

    if skill_id == "crystal_aegis":
        dur = sdef.status_duration if sdef.status_duration > 0.0 else 8.0
        max_hp = sim.effective_max_hp()
        status_engine.apply_status(
            p,
            "shield",
            dur,
            power=max_hp * CRYSTAL_AEGIS_SHIELD_RATIO,
            max_hp=max_hp,
            source=skill_id,
        )
        if hasattr(sim, "_aegis_thorns_timer"):
            sim._aegis_thorns_timer = max(_finite_or(sim._aegis_thorns_timer, 0.0), dur)
            sim._aegis_thorns_bonus = max(_finite_or(sim._aegis_thorns_bonus, 0.0), CRYSTAL_AEGIS_THORNS_BONUS)
        return True

    # --- 공통 공격 파라미터 ---
    weapon_atk = sim.effective_weapon()[0]
    atk_buff = p.buff_attack_mult if p.buff_attack_timer > 0.0 else 1.0
    lifesteal = _effective_lifesteal_ratio(sim, equip_bonuses_fn)

    def _apply_hit(
        mob: Any,
        dmg_mult: float,
        knock: float,
        src_x: float,
        src_z: float,
        *,
        is_crit: bool = True,
        extra_lift: float = 0.0,
    ) -> float:
        if not _is_finite_vec3(mob.pos) or _in_safe(mob.pos.x, mob.pos.z) or _in_safe(src_x, src_z):
            return 0.0
        edef = ENEMIES.get(mob.enemy_id)
        if edef is None:
            return 0.0
        mark_mult = _hunters_mark_mult_for(sim, mob)
        crit_mul = 1.0
        if _finite_or(getattr(sim, "_guaranteed_crit_timer", 0.0), 0.0) > 0.0:
            sim._guaranteed_crit_timer = 0.0
            bonuses = equip_bonuses_fn(sim) if callable(equip_bonuses_fn) else {}
            cm_bonus = _finite_or(bonuses.get("crit_mult", 0.0), 0.0) if isinstance(bonuses, dict) else 0.0
            crit_mul = BASE_CRIT_MULT + max(0.0, cm_bonus)
            is_crit = True
        dmg = compute_damage(
            p.base_attack,
            weapon_atk,
            edef.defense,
            combo_mult=1.0,
            attack_type_mult=dmg_mult * mark_mult,
            buff_mult=atk_buff,
            attacker=p,
            target=mob,
            crit_mult=crit_mul,
        )
        if callable(damage_monster_fn):
            raw_applied = damage_monster_fn(
                sim,
                mob,
                dmg,
                knock,
                src_x,
                src_z,
                0.055,
                is_crit,
                events,
                extra_lift=extra_lift,
                aggro_on_hit=True,
            )
        else:
            raw_applied = sim._damage_monster(mob, dmg, knock, src_x, src_z, 0.055, is_crit, events)
        applied = float(raw_applied) if _is_finite_real(raw_applied) else 0.0
        if applied > 0.0 and lifesteal > 0.0:
            heal = compute_lifesteal_heal(applied, lifesteal, target=p)
            if heal > 0.0:
                p.hp = min(sim.effective_max_hp(), _finite_or(p.hp, 0.0) + heal)
        return applied

    # --- 근접 스킬 ---
    if skill_id in ("whirlwind", "ground_slam"):
        for mob in list(sim.monsters):
            if not _is_finite_vec3(mob.pos) or _in_safe(mob.pos.x, mob.pos.z):
                continue
            dist = math.hypot(mob.pos.x - p.pos.x, mob.pos.z - p.pos.z)
            if dist <= sdef.radius and abs(mob.pos.y - p.pos.y) <= 2.6:
                if skill_id == "ground_slam":
                    radial = clamp(1.0 - 0.55 * (dist / max(0.5, sdef.radius)), 0.45, 1.0)
                    knock = sdef.knockback * radial
                    extra_lift = 1.4 * radial
                else:
                    knock = sdef.knockback
                    extra_lift = 0.0
                _apply_hit(mob, sdef.damage_mult, knock, p.pos.x, p.pos.z, is_crit=True, extra_lift=extra_lift)
        return True

    if skill_id == "piercing_lunge":
        p.dash_inv_timer = max(_finite_or(p.dash_inv_timer, 0.0), 0.20)
        sx, sz, ex, ez = _safe_forward_dash(sim, fx, fz, sdef.radius, safe_zone_fn=_in_safe, events=events)
        py = float(p.pos.y)
        for mob in list(sim.monsters):
            if not _is_finite_vec3(mob.pos) or _in_safe(mob.pos.x, mob.pos.z) or abs(float(mob.pos.y) - py) > 2.4:
                continue
            if _point_to_segment_dist_2d(float(mob.pos.x), float(mob.pos.z), sx, sz, ex, ez) <= 1.6:
                applied = _apply_hit(mob, sdef.damage_mult, sdef.knockback, sx, sz, is_crit=True)
                if applied > 0.0 and mob in sim.monsters:
                    status_engine.apply_status(
                        mob,
                        "bleed",
                        sdef.status_duration or 4.0,
                        power=5.0,
                        is_boss=_is_mob_boss(mob),
                        max_hp=float(mob.max_hp),
                        source=skill_id,
                    )
        return True

    if skill_id == "shield_bash":
        px, py, pz = float(p.pos.x), float(p.pos.y), float(p.pos.z)
        for mob in list(sim.monsters):
            if not _is_finite_vec3(mob.pos) or _in_safe(mob.pos.x, mob.pos.z) or abs(float(mob.pos.y) - py) > 2.4:
                continue
            if in_melee_arc(px, pz, fx, fz, float(mob.pos.x), float(mob.pos.z), sdef.radius, 120.0):
                applied = _apply_hit(mob, sdef.damage_mult, sdef.knockback, px, pz, is_crit=True)
                if applied > 0.0 and mob in sim.monsters:
                    boss_flag = _is_mob_boss(mob)
                    status_engine.apply_status(
                        mob, "stun", sdef.status_duration or 1.2,
                        is_boss=boss_flag, max_hp=float(mob.max_hp), source=skill_id,
                    )
                    status_engine.apply_status(
                        mob, "armor_break", 6.0,
                        is_boss=boss_flag, max_hp=float(mob.max_hp), source=skill_id,
                    )
        return True

    # --- 원거리 스킬 ---
    if skill_id == "arrow_volley":
        volley_crit = False
        crit_mul = 1.0
        if _finite_or(getattr(sim, "_guaranteed_crit_timer", 0.0), 0.0) > 0.0:
            sim._guaranteed_crit_timer = 0.0
            bonuses = equip_bonuses_fn(sim) if callable(equip_bonuses_fn) else {}
            cm_bonus = _finite_or(bonuses.get("crit_mult", 0.0), 0.0) if isinstance(bonuses, dict) else 0.0
            crit_mul = BASE_CRIT_MULT + max(0.0, cm_bonus)
            volley_crit = True
        raw_dmg = (
            float(p.base_attack + weapon_atk)
            * sdef.damage_mult
            * atk_buff
            * status_engine.attack_damage_multiplier(p)
        )
        spd = 20.0
        base_ang = math.atan2(fx, fz)
        for delta in (-0.36, -0.18, 0.0, 0.18, 0.36):
            ang = base_ang + delta
            dfx, dfz = math.sin(ang), math.cos(ang)
            spawn_pos = Vec3(float(p.pos.x) + dfx * 0.7, float(p.pos.y) + 1.15, float(p.pos.z) + dfz * 0.7)
            sim._proj_seq += 1
            sim.projectiles.append(
                ProjectileEntity(
                    proj_id=f"p_{sim._proj_seq}",
                    owner="player",
                    pos=spawn_pos,
                    vel=Vec3(dfx * spd, 0.85, dfz * spd),
                    damage=max(1, round(raw_dmg * crit_mul)),
                    ttl=sdef.radius / spd,
                    splash_radius=0.0,
                    color_hex="#FDE047",
                    raw_damage=raw_dmg,
                    apply_defense=True,
                    prev_pos=spawn_pos.copy(),
                    gravity=4.2,
                    drag=0.0,
                    kind="arrow",
                    piercing=True,
                    hit_ids=set(),
                    is_crit=volley_crit,
                )
            )
        return True

    if skill_id == "venom_rain":
        cx, cz = aoe_center if aoe_center is not None else (float(p.pos.x) + fx * 4.0, float(p.pos.z) + fz * 4.0)
        py = float(p.pos.y)
        for mob in list(sim.monsters):
            if not _is_finite_vec3(mob.pos) or _in_safe(mob.pos.x, mob.pos.z) or abs(float(mob.pos.y) - py) > 3.0:
                continue
            if math.hypot(float(mob.pos.x) - cx, float(mob.pos.z) - cz) <= sdef.radius:
                applied = _apply_hit(mob, sdef.damage_mult, sdef.knockback, cx, cz, is_crit=False)
                if applied > 0.0 and mob in sim.monsters:
                    status_engine.apply_status(
                        mob,
                        "poison",
                        sdef.status_duration or 4.0,
                        power=status_engine.DEFAULT_STATUS_POWER[status_engine.STATUS_POISON],
                        is_boss=_is_mob_boss(mob),
                        max_hp=float(mob.max_hp),
                        source=skill_id,
                    )
        zones = getattr(sim, "_hazard_zones", None)
        if isinstance(zones, list):
            zones.append(
                {
                    "kind": "venom_rain",
                    "x": cx,
                    "y": py,
                    "z": cz,
                    "radius": float(sdef.radius),
                    "remaining": float(sdef.status_duration or 4.0),
                    "tick_accum": 0.0,
                    "tick_interval": 0.5,
                    "damage_mult": 0.25,
                    "weapon_atk": int(weapon_atk),
                    "atk_buff": float(atk_buff),
                    "lifesteal": float(lifesteal),
                    "source": skill_id,
                }
            )
        return True

    if skill_id == "shadow_step":
        p.dash_inv_timer = max(_finite_or(p.dash_inv_timer, 0.0), 0.35)
        _safe_forward_dash(sim, fx, fz, sdef.radius, safe_zone_fn=_in_safe, events=events)
        if hasattr(sim, "_guaranteed_crit_timer"):
            sim._guaranteed_crit_timer = max(_finite_or(sim._guaranteed_crit_timer, 0.0), sdef.buff_duration or 4.0)
        events.append(make_event(EventKind.DASH, pos=p.pos.to_list(), dir=[fx, fz]))
        return True

    if skill_id == "grappling_hook":
        px, py, pz = float(p.pos.x), float(p.pos.y), float(p.pos.z)
        blocked = sim._blocked_structure_cells() if callable(getattr(sim, "_blocked_structure_cells", None)) else set()
        is_solid = default_solid_query(sim.world, blocked)
        eye_origin = Vec3(px, py + 1.2, pz)
        target_mob = None
        best_score = math.inf
        for mob in sim.monsters:
            if not _is_finite_vec3(mob.pos) or abs(float(mob.pos.y) - py) > 4.0 or _in_safe(mob.pos.x, mob.pos.z):
                continue
            if _segment_enters_safe_zone_2d(sim, px, pz, float(mob.pos.x), float(mob.pos.z), _in_safe):
                continue
            d = math.hypot(float(mob.pos.x) - px, float(mob.pos.z) - pz)
            if d > sdef.radius:
                continue
            mob_eye = Vec3(float(mob.pos.x), float(mob.pos.y) + 0.9, float(mob.pos.z))
            if not _has_hook_los(sim, eye_origin, mob_eye, blocked):
                continue
            in_cone = in_melee_arc(px, pz, fx, fz, float(mob.pos.x), float(mob.pos.z), sdef.radius, 110.0)
            score = d - (3.0 if in_cone else 0.0)
            if score < best_score:
                best_score = score
                target_mob = mob
        if target_mob is not None:
            applied = _apply_hit(target_mob, sdef.damage_mult, 0.0, px, pz, is_crit=True)
            if applied > 0.0 and target_mob in sim.monsters:
                boss_flag = _is_mob_boss(target_mob)
                status_engine.apply_status(
                    target_mob,
                    "chill",
                    sdef.status_duration or 3.0,
                    is_boss=boss_flag,
                    max_hp=float(target_mob.max_hp),
                    source=skill_id,
                )
                # 끌어당기기: 단계적 스웹트 충돌·안전지대·지면(공허 방지) 검사
                dx_m, dz_m = float(target_mob.pos.x) - px, float(target_mob.pos.z) - pz
                dist_m = math.hypot(dx_m, dz_m)
                if dist_m > 2.0:
                    pull_dist = (dist_m - 1.8) * (0.4 if boss_flag else 1.0)
                    ux, uz = dx_m / dist_m, dz_m / dist_m
                    edef_t = ENEMIES.get(target_mob.enemy_id)
                    hw = min(0.95, max(0.36, edef_t.size[0] * 0.36)) if (edef_t and boss_flag) else 0.36
                    hh = float(edef_t.size[1]) if edef_t else 1.2
                    mob_y = float(target_mob.pos.y)
                    steps = max(1, int(math.ceil(pull_dist / 0.35)))
                    best_x = float(target_mob.pos.x)
                    best_z = float(target_mob.pos.z)
                    start_mx, start_mz = best_x, best_z
                    for step_i in range(1, steps + 1):
                        frac = step_i / float(steps)
                        cand_x = start_mx - ux * pull_dist * frac
                        cand_z = start_mz - uz * pull_dist * frac
                        if _in_safe(cand_x, cand_z) or _segment_enters_safe_zone_2d(sim, best_x, best_z, cand_x, cand_z, _in_safe):
                            break
                        cand_pos = Vec3(cand_x, mob_y + 0.1, cand_z)
                        if collides_aabb(cand_pos, hw, hh, is_solid):
                            break
                        if not _has_solid_ground_below(cand_x, mob_y, cand_z, is_solid):
                            break
                        best_x, best_z = cand_x, cand_z
                    target_mob.pos.x = best_x
                    target_mob.pos.z = best_z
        return True

    if skill_id == "hunters_mark":
        px, py, pz = float(p.pos.x), float(p.pos.y), float(p.pos.z)
        target_mob = None
        best_key: tuple[int, float] | None = None
        for mob in sim.monsters:
            if not _is_finite_vec3(mob.pos) or abs(float(mob.pos.y) - py) > 5.0 or _in_safe(mob.pos.x, mob.pos.z):
                continue
            d = math.hypot(float(mob.pos.x) - px, float(mob.pos.z) - pz)
            if d > sdef.radius:
                continue
            key = (0 if _is_mob_boss(mob) else 1, d)
            if best_key is None or key < best_key:
                best_key = key
                target_mob = mob
        if target_mob is not None and not _in_safe(target_mob.pos.x, target_mob.pos.z):
            dur = sdef.status_duration or 8.0
            status_engine.apply_status(
                target_mob,
                "armor_break",
                dur,
                is_boss=_is_mob_boss(target_mob),
                max_hp=float(target_mob.max_hp),
                source=skill_id,
            )
            if hasattr(sim, "_hunters_mark_target_id"):
                sim._hunters_mark_target_id = target_mob.entity_id
                sim._hunters_mark_timer = dur
            if sdef.damage_mult > 0.0:
                _apply_hit(target_mob, sdef.damage_mult, 0.0, px, pz, is_crit=False)
        return True

    # --- 마법 스킬 ---
    if skill_id == "frost_nova":
        px, py, pz = float(p.pos.x), float(p.pos.y), float(p.pos.z)
        for mob in list(sim.monsters):
            if not _is_finite_vec3(mob.pos) or _in_safe(mob.pos.x, mob.pos.z) or abs(float(mob.pos.y) - py) > 2.8:
                continue
            if math.hypot(float(mob.pos.x) - px, float(mob.pos.z) - pz) <= sdef.radius:
                applied = _apply_hit(mob, sdef.damage_mult, sdef.knockback, px, pz, is_crit=True)
                if applied > 0.0 and mob in sim.monsters:
                    boss_flag = _is_mob_boss(mob)
                    status_engine.apply_status(
                        mob, "chill", 4.0, is_boss=boss_flag, max_hp=float(mob.max_hp), source=skill_id,
                    )
                    status_engine.apply_status(
                        mob, "freeze", sdef.status_duration or 1.5,
                        is_boss=boss_flag, max_hp=float(mob.max_hp), source=skill_id,
                    )
        return True

    if skill_id == "chain_lightning":
        px, py, pz = float(p.pos.x), float(p.pos.y), float(p.pos.z)
        hit_ids: set[str] = set()
        cur_x, cur_z = px, pz
        hop_range = sdef.radius
        for hop in range(4):
            nxt = None
            best_d = hop_range
            for mob in list(sim.monsters):
                if mob.entity_id in hit_ids or not _is_finite_vec3(mob.pos) or _in_safe(mob.pos.x, mob.pos.z):
                    continue
                if abs(float(mob.pos.y) - py) > 4.0:
                    continue
                d = math.hypot(float(mob.pos.x) - cur_x, float(mob.pos.z) - cur_z)
                if d <= best_d:
                    best_d = d
                    nxt = mob
            if nxt is None:
                break
            hit_ids.add(nxt.entity_id)
            hop_mult = sdef.damage_mult * (0.85 ** hop)
            src_x, src_z = cur_x, cur_z
            cur_x, cur_z = float(nxt.pos.x), float(nxt.pos.z)
            _apply_hit(nxt, hop_mult, sdef.knockback, src_x, src_z, is_crit=(hop == 0))
            hop_range = 6.0
        return True

    if skill_id == "meteor_strike":
        cx, cz = aoe_center if aoe_center is not None else (float(p.pos.x) + fx * 4.5, float(p.pos.z) + fz * 4.5)
        py = float(p.pos.y)
        meteor_crit = False
        meteor_crit_mul = 1.0
        if _finite_or(getattr(sim, "_guaranteed_crit_timer", 0.0), 0.0) > 0.0:
            sim._guaranteed_crit_timer = 0.0
            bonuses = equip_bonuses_fn(sim) if callable(equip_bonuses_fn) else {}
            cm_bonus = _finite_or(bonuses.get("crit_mult", 0.0), 0.0) if isinstance(bonuses, dict) else 0.0
            meteor_crit_mul = BASE_CRIT_MULT + max(0.0, cm_bonus)
            meteor_crit = True
        emit_fn = getattr(sim, "emit_physics_cue", None)
        if callable(emit_fn):
            emit_fn(
                PhysicsCue(
                    kind="telegraph",
                    pos=Vec3(cx, py + 0.1, cz),
                    normal=Vec3(0.0, 1.0, 0.0),
                    intensity=1.0,
                    material="fire",
                    color_hex="#EA580C",
                    radius=float(sdef.radius),
                )
            )
        zones = getattr(sim, "_hazard_zones", None)
        if isinstance(zones, list):
            zones.append(
                {
                    "kind": "meteor_strike",
                    "x": cx,
                    "y": py,
                    "z": cz,
                    "radius": float(sdef.radius),
                    "remaining": 0.6,
                    "damage_mult": float(sdef.damage_mult),
                    "knockback": float(sdef.knockback),
                    "status_duration": float(sdef.status_duration or 5.0),
                    "weapon_atk": int(weapon_atk),
                    "atk_buff": float(atk_buff),
                    "lifesteal": float(lifesteal),
                    "is_crit": meteor_crit,
                    "crit_mul": float(meteor_crit_mul),
                    "source": skill_id,
                }
            )
        else:
            for mob in list(sim.monsters):
                if not _is_finite_vec3(mob.pos) or _in_safe(mob.pos.x, mob.pos.z) or abs(float(mob.pos.y) - py) > 3.5:
                    continue
                if math.hypot(float(mob.pos.x) - cx, float(mob.pos.z) - cz) <= sdef.radius:
                    applied = _apply_hit(mob, sdef.damage_mult, sdef.knockback, cx, cz, is_crit=True, extra_lift=1.5)
                    if applied > 0.0 and mob in sim.monsters:
                        status_engine.apply_status(
                            mob,
                            "burn",
                            sdef.status_duration or 5.0,
                            power=6.0,
                            is_boss=_is_mob_boss(mob),
                            max_hp=float(mob.max_hp),
                            source=skill_id,
                        )
        return True

    return True


def compute_mine_time(hardness: float, tool_power: float, affinity_mult: float) -> float:
    if not (_is_finite_real(hardness) and _is_finite_real(tool_power) and _is_finite_real(affinity_mult)):
        return 0.12
    prod = float(tool_power) * float(affinity_mult)
    if not math.isfinite(prod):
        return 0.12
    eff = max(0.5, prod)
    val = float(hardness) / eff
    if not math.isfinite(val):
        return 0.12
    return max(0.12, min(_MAX_MINE_TIME, val))


def in_melee_arc(
    attacker_x: float,
    attacker_z: float,
    facing_x: float,
    facing_z: float,
    target_x: float,
    target_z: float,
    max_range: float,
    arc_deg: float,
) -> bool:
    if not all(
        _is_finite_real(v)
        for v in (attacker_x, attacker_z, facing_x, facing_z, target_x, target_z, max_range, arc_deg)
    ):
        return False
    ax, az = float(attacker_x), float(attacker_z)
    tx, tz = float(target_x), float(target_z)
    fx_raw, fz_raw = float(facing_x), float(facing_z)
    rng = float(max_range)
    arc = float(arc_deg)
    if rng < 0.0 or arc < 0.0:
        return False
    dx = tx - ax
    dz = tz - az
    dist = math.hypot(dx, dz)
    if not math.isfinite(dist) or not (dist <= rng):
        return False
    if dist < 0.85:
        return True
    nx, nz = dx / dist, dz / dist
    fl = math.hypot(fx_raw, fz_raw)
    if not math.isfinite(fl):
        return False
    if fl < 1e-6:
        return True
    fx, fz = fx_raw / fl, fz_raw / fl
    dot_raw = nx * fx + nz * fz
    if not math.isfinite(dot_raw):
        return False
    dot = max(-1.0, min(1.0, dot_raw))
    angle = math.degrees(math.acos(dot))
    return angle <= arc * 0.5
