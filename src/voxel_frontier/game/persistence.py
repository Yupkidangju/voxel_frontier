"""월드 스냅샷 직렬화·복원 및 방어적 데이터 정제 모듈.

Spec: spec.md §14, PROJECT.md §5.4
"""

from __future__ import annotations

from collections.abc import Collection
import math
from typing import TYPE_CHECKING, Any

from voxel_frontier.core.types import (
    DayPhase,
    GameMode,
    ItemStack,
    MAX_DAY_NUMBER,
    StructureInstance,
    Vec3,
    WORLD_HEIGHT,
    _finite_float,
    _safe_int,
)
from voxel_frontier.data.catalog import (
    ENEMIES,
    ITEMS,
    MAX_UPGRADE_LEVEL,
    MILESTONE_MAP,
    SKILLS,
    STRUCTURES,
)
from voxel_frontier.core.types import HOTBAR_SIZE
from voxel_frontier.game.bosses import repel_monster_out_of_safe_zone
from voxel_frontier.game.day_night import DayNightClock
from voxel_frontier.game.entities import (
    CropState,
    DropEntity,
    FishingState,
    GravestoneEntity,
    MonsterEntity,
    PlayerState,
    VehicleEntity,
)
from voxel_frontier.game.inventory import InventoryState, make_empty_chest
from voxel_frontier.game.save_store import WorldSnapshot

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import SimulationEngine


_MAX_DROP_TTL = 180.0
_MAX_BUFF_MULT = 5.0
_MAX_BUFF_TIMER = 3600.0
_MAX_SKILL_CD = 600.0
_MAX_COORD_ABS = 10_000_000
_MAX_STRUCT_HP = 1_000_000
_MAX_LEVEL = 1_000
_MAX_COUNTER = 1_000_000_000
_MAX_BASE_STAT = 100_000
_MAX_ID_LEN = 64


def _is_valid_pos(pos: Vec3) -> bool:
    return (
        math.isfinite(pos.x)
        and math.isfinite(pos.y)
        and math.isfinite(pos.z)
        and max(abs(pos.x), abs(pos.y), abs(pos.z)) <= _MAX_COORD_ABS
    )


def _parse_seq(entity_id: str, prefix: str) -> int:
    """엔티티 ID 접두사 뒤의 일련번호를 안전하게 파싱한다."""
    if not entity_id.startswith(prefix):
        return 0
    suffix = entity_id[len(prefix):]
    if not suffix or len(suffix) > 9 or not suffix.isascii() or not suffix.isdigit():
        return 0
    val = _safe_int(suffix, 0)
    if val is None or val <= 0:
        return 0
    return min(_MAX_COUNTER, val)


def _sanitize_str_list(raw: Any, *, allow_set: Collection[str] | None = None) -> list[str]:
    """순서를 유지하며 유효한 비공백 문자열 목록을 중복 제거한다."""
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, str):
            continue
        cleaned = entry.strip()
        if not cleaned or cleaned in seen:
            continue
        if allow_set is not None and cleaned not in allow_set:
            continue
        seen.add(cleaned)
        out.append(cleaned)
    return out


def _sanitize_time_of_day(raw_val: Any, default: float = 0.15) -> float:
    tod = _finite_float(raw_val, default) % 1.0
    if not math.isfinite(tod) or tod >= 1.0 or tod < 0.0:
        return 0.0
    return tod


def _sanitize_drop(
    raw: Any,
    seq: int,
    seen_ids: set[str] | None = None,
) -> tuple[DropEntity | None, int]:
    """저장된 드랍 아이템 딕셔너리를 검증·복원하며 중복 ID를 재발급한다."""
    if not isinstance(raw, dict):
        return None, seq
    item_id = raw.get("item_id")
    if not isinstance(item_id, str) or item_id not in ITEMS:
        return None, seq
    idef = ITEMS[item_id]
    qty = _safe_int(raw.get("quantity"))
    if qty is None or qty <= 0:
        return None, seq
    qty = min(idef.max_stack, qty)
    try:
        pos = Vec3.from_list(raw["pos"])
    except (KeyError, TypeError, ValueError):
        return None, seq
    if not _is_valid_pos(pos):
        return None, seq
    ttl = _finite_float(raw.get("ttl", 0.0), 0.0)
    if ttl <= 0.0:
        return None, seq
    ttl = min(_MAX_DROP_TTL, ttl)
    bob_phase = _finite_float(raw.get("bob_phase", 0.0), 0.0) % math.tau
    raw_id = raw.get("drop_id")
    candidate = raw_id.strip() if isinstance(raw_id, str) else ""
    if candidate and len(candidate) <= _MAX_ID_LEN and (seen_ids is None or candidate not in seen_ids):
        drop_id = candidate
        seq = max(seq, _parse_seq(drop_id, "d_"))
    else:
        seq += 1
        while seen_ids is not None and f"d_{seq}" in seen_ids:
            seq += 1
        drop_id = f"d_{seq}"
    if seen_ids is not None:
        seen_ids.add(drop_id)
    return (
        DropEntity(
            drop_id=drop_id,
            item_id=item_id,
            quantity=qty,
            pos=pos,
            bob_phase=bob_phase,
            ttl=ttl,
        ),
        seq,
    )


def _sanitize_active_boss(raw: Any, seq: int) -> tuple[MonsterEntity | None, int]:
    """저장된 활성 보스 엔티티 딕셔너리를 검증·복원한다."""
    if not isinstance(raw, dict):
        return None, seq
    enemy_id = raw.get("enemy_id")
    if not isinstance(enemy_id, str):
        return None, seq
    edef = ENEMIES.get(enemy_id)
    if edef is None or not edef.is_boss:
        return None, seq
    try:
        pos = Vec3.from_list(raw["pos"])
    except (KeyError, TypeError, ValueError):
        return None, seq
    if not _is_valid_pos(pos):
        return None, seq
    base_max = float(edef.max_hp)
    max_hp = max(1.0, min(base_max * 2.0, _finite_float(raw.get("max_hp", base_max), base_max)))
    hp = _finite_float(raw.get("hp", 0.0), 0.0)
    if hp <= 0.0:
        return None, seq
    hp = min(max_hp, hp)
    default_phase = 2 if hp <= max_hp * 0.5 else 1
    raw_phase = _safe_int(raw.get("boss_phase", default_phase), default_phase)
    boss_phase = 2 if (raw_phase is not None and raw_phase >= 2) else 1
    skill_timer = max(0.0, min(30.0, _finite_float(raw.get("boss_skill_timer", 4.5), 4.5)))
    slow_timer = max(0.0, min(10.0, _finite_float(raw.get("slow_timer", 0.0), 0.0)))
    facing_x = max(-1.0, min(1.0, _finite_float(raw.get("facing_x", 0.0), 0.0)))
    facing_z = max(-1.0, min(1.0, _finite_float(raw.get("facing_z", 1.0), 1.0)))
    raw_id = raw.get("entity_id")
    candidate = raw_id.strip() if isinstance(raw_id, str) else ""
    if candidate and len(candidate) <= _MAX_ID_LEN:
        entity_id = candidate
        seq = max(seq, _parse_seq(entity_id, "boss_"), _parse_seq(entity_id, "mob_"))
    else:
        seq += 1
        entity_id = f"boss_{seq}"
    return (
        MonsterEntity(
            entity_id=entity_id,
            enemy_id=enemy_id,
            pos=pos,
            hp=hp,
            max_hp=max_hp,
            slow_timer=slow_timer,
            boss_phase=boss_phase,
            boss_skill_timer=skill_timer,
            facing_x=facing_x,
            facing_z=facing_z,
        ),
        seq,
    )


def _sanitize_structure(raw: Any) -> StructureInstance | None:
    """저장된 구조물 인스턴스의 타입·좌표·내구도·플래그를 검증해 안전한 사본을 반환한다."""
    if not isinstance(raw, StructureInstance):
        return None
    if not isinstance(raw.struct_id, str) or not raw.struct_id.strip():
        return None
    if not isinstance(raw.structure_type, str) or raw.structure_type not in STRUCTURES:
        return None
    x = _safe_int(raw.x)
    y = _safe_int(raw.y)
    z = _safe_int(raw.z)
    if x is None or y is None or z is None:
        return None
    if max(abs(x), abs(z)) > _MAX_COORD_ABS or not (1 <= y < WORLD_HEIGHT):
        return None
    default_max_hp = STRUCTURES[raw.structure_type].max_hp
    raw_max_hp = _safe_int(raw.max_hp, default_max_hp)
    max_hp = max(1, min(_MAX_STRUCT_HP, default_max_hp if raw_max_hp is None else raw_max_hp))
    raw_hp = _safe_int(raw.hp, max_hp)
    if raw_hp is None or raw_hp <= 0:
        return None
    hp = min(max_hp, raw_hp)
    raw_rot = _safe_int(raw.rotation, 0)
    rotation = (0 if raw_rot is None else raw_rot) % 4
    cooldown = max(0.0, min(_MAX_SKILL_CD, _finite_float(raw.cooldown, 0.0)))
    is_open = raw.is_open if isinstance(raw.is_open, bool) else False
    activated = raw.activated if isinstance(raw.activated, bool) else False
    return StructureInstance(
        struct_id=raw.struct_id.strip(),
        structure_type=raw.structure_type,
        x=x,
        y=y,
        z=z,
        rotation=rotation,
        is_open=is_open,
        hp=hp,
        max_hp=max_hp,
        cooldown=cooldown,
        activated=activated,
    )


def _restore_clock(sim: SimulationEngine, raw_dn: Any) -> DayNightClock:
    """낮/밤 시계와 습격 상태를 하위 호환되게 복원한다."""
    meta_day = _safe_int(sim.meta.day_number, 1)
    safe_day = max(1, min(MAX_DAY_NUMBER, meta_day if meta_day is not None else 1))
    safe_tod = _sanitize_time_of_day(sim.meta.time_of_day, 0.15)
    if not isinstance(raw_dn, dict):
        return DayNightClock(day_number=safe_day, time_of_day=safe_tod)
    merged: dict[str, Any] = dict(raw_dn)
    if "day_number" not in merged and "day_count" not in merged:
        merged["day_number"] = safe_day
    if "time_of_day" not in merged:
        merged["time_of_day"] = safe_tod
    return DayNightClock.from_dict(merged)


def _restore_player(sim: SimulationEngine, pd: dict[str, Any]) -> tuple[PlayerState, float]:
    """플레이어 상태를 안전하게 복원하고 제단 반영 전 원본 HP 값을 함께 반환한다."""
    spawn_fallback = Vec3(0.5, float(sim.world.get_surface_y(0, 0)) + 0.05, 0.5)
    pos = Vec3.from_list(pd.get("pos", spawn_fallback.to_list()), fallback=spawn_fallback)
    if not _is_valid_pos(pos):
        pos = spawn_fallback.copy()
    anchor = Vec3.from_list(pd.get("respawn_anchor", pos.to_list()), fallback=pos)
    if not _is_valid_pos(anchor):
        anchor = pos.copy()
    raw_up = pd.get("gear_upgrades", {})
    if not isinstance(raw_up, dict):
        raw_up = {}

    def _clamp_up(key: str) -> int:
        val = _safe_int(raw_up.get(key, 0), 0)
        return max(0, min(MAX_UPGRADE_LEVEL, val if val is not None else 0))

    max_stat_cap = float(_MAX_BASE_STAT)
    max_hp = max(1.0, min(max_stat_cap, _finite_float(pd.get("max_hp", 100.0), 100.0)))
    raw_hp = max(0.0, min(max_stat_cap, _finite_float(pd.get("hp", max_hp), max_hp)))
    hp = min(max_hp, raw_hp)
    max_stam = max(1.0, min(max_stat_cap, _finite_float(pd.get("max_stamina", 100.0), 100.0)))
    stamina = max(0.0, min(max_stam, _finite_float(pd.get("stamina", max_stam), max_stam)))
    max_hg = max(1.0, min(max_stat_cap, _finite_float(pd.get("max_hunger", 100.0), 100.0)))
    hunger = max(0.0, min(max_hg, _finite_float(pd.get("hunger", max_hg), max_hg)))

    raw_level = _safe_int(pd.get("level", 1), 1)
    level = max(1, min(_MAX_LEVEL, 1 if raw_level is None else raw_level))
    raw_xp = _safe_int(pd.get("xp", 0), 0)
    xp = max(0, min(_MAX_COUNTER, 0 if raw_xp is None else raw_xp))
    raw_atk = _safe_int(pd.get("base_attack", 8), 8)
    base_atk = max(0, min(_MAX_BASE_STAT, 8 if raw_atk is None else raw_atk))
    raw_def = _safe_int(pd.get("base_defense", 0), 0)
    base_def = max(0, min(_MAX_BASE_STAT, 0 if raw_def is None else raw_def))
    active_hotbar = (_safe_int(pd.get("active_hotbar", 0), 0) or 0) % HOTBAR_SIZE
    build_rotation = (_safe_int(pd.get("build_rotation", 0), 0) or 0) % 4

    boss_allow = {bid for bid, edef in ENEMIES.items() if edef.is_boss}
    defeated_bosses = _sanitize_str_list(pd.get("defeated_bosses", []), allow_set=boss_allow)
    completed_milestones = _sanitize_str_list(pd.get("completed_milestones", []), allow_set=MILESTONE_MAP)
    discovered_landmarks = _sanitize_str_list(pd.get("discovered_landmarks", []))
    plan = getattr(sim.world, "settlement_plan", None)
    settlement_allow = plan.settlement_by_id if plan is not None else None
    discovered_settlements = _sanitize_str_list(
        pd.get("discovered_settlements", []),
        allow_set=settlement_allow,
    )
    raw_gold_val = pd.get("gold", 0)
    if isinstance(raw_gold_val, bool) or not isinstance(raw_gold_val, int):
        gold = 0
    else:
        gold = max(0, min(_MAX_COUNTER, raw_gold_val))

    buff_atk_mult = max(1.0, min(_MAX_BUFF_MULT, _finite_float(pd.get("buff_attack_mult", 1.0), 1.0)))
    buff_spd_mult = max(1.0, min(_MAX_BUFF_MULT, _finite_float(pd.get("buff_speed_mult", 1.0), 1.0)))
    if "buff_attack_timer" in pd or "buff_speed_timer" in pd:
        buff_atk_timer = max(0.0, min(_MAX_BUFF_TIMER, _finite_float(pd.get("buff_attack_timer", 0.0), 0.0)))
        buff_spd_timer = max(0.0, min(_MAX_BUFF_TIMER, _finite_float(pd.get("buff_speed_timer", 0.0), 0.0)))
    else:
        legacy_t = max(0.0, min(_MAX_BUFF_TIMER, _finite_float(pd.get("buff_timer", 0.0), 0.0)))
        buff_atk_timer = legacy_t if buff_atk_mult > 1.0 else 0.0
        buff_spd_timer = legacy_t if buff_spd_mult > 1.0 else 0.0
    if buff_atk_timer <= 0.0:
        buff_atk_mult = 1.0
    if buff_spd_timer <= 0.0:
        buff_spd_mult = 1.0

    skill_cooldowns = {sid: 0.0 for sid in SKILLS}
    raw_cds = pd.get("skill_cooldowns", {})
    if isinstance(raw_cds, dict):
        for sid in SKILLS:
            if sid in raw_cds:
                skill_cooldowns[sid] = max(0.0, min(_MAX_SKILL_CD, _finite_float(raw_cds[sid], 0.0)))

    def _counter(key: str) -> int:
        val = _safe_int(pd.get(key, 0), 0)
        return max(0, min(_MAX_COUNTER, val if val is not None else 0))

    player = PlayerState(
        pos=pos,
        respawn_anchor=anchor,
        hp=hp,
        max_hp=max_hp,
        stamina=stamina,
        max_stamina=max_stam,
        hunger=hunger,
        max_hunger=max_hg,
        level=level,
        xp=xp,
        base_attack=base_atk,
        base_defense=base_def,
        active_hotbar=active_hotbar,
        build_rotation=build_rotation,
        buff_attack_mult=buff_atk_mult,
        buff_speed_mult=buff_spd_mult,
        buff_attack_timer=buff_atk_timer,
        buff_speed_timer=buff_spd_timer,
        skill_cooldowns=skill_cooldowns,
        defeated_bosses=defeated_bosses,
        gear_upgrades={
            "weapon": _clamp_up("weapon"),
            "tool": _clamp_up("tool"),
            "armor": _clamp_up("armor"),
        },
        completed_milestones=completed_milestones,
        discovered_landmarks=discovered_landmarks,
        wood_gathered=_counter("wood_gathered"),
        metal_smelted=_counter("metal_smelted"),
        crops_harvested=_counter("crops_harvested"),
        fish_caught=_counter("fish_caught"),
        raids_survived=_counter("raids_survived"),
        gold=gold,
        discovered_settlements=discovered_settlements,
    )
    return player, raw_hp


def export_snapshot(sim: SimulationEngine) -> WorldSnapshot:
    """현재 시뮬레이션 상태를 JSON 안전 스냅샷으로 내보낸다."""
    day_val = _safe_int(sim.clock.day_number, 1)
    sim.meta.day_number = max(1, min(MAX_DAY_NUMBER, day_val if day_val is not None else 1))
    tod_val = _sanitize_time_of_day(sim.clock.time_of_day, 0.15)
    sim.meta.time_of_day = min(0.999999, round(tod_val, 6))
    sim.meta.play_seconds = max(0.0, _finite_float(sim.play_seconds, 0.0))

    p = sim.player
    boss_allow = {bid for bid, edef in ENEMIES.items() if edef.is_boss}
    defeated_bosses = _sanitize_str_list(list(p.defeated_bosses), allow_set=boss_allow)
    completed_milestones = _sanitize_str_list(list(p.completed_milestones), allow_set=MILESTONE_MAP)
    discovered_landmarks = _sanitize_str_list(list(p.discovered_landmarks))
    plan = getattr(sim.world, "settlement_plan", None)
    settlement_allow = plan.settlement_by_id if plan is not None else None
    discovered_settlements = _sanitize_str_list(
        list(p.discovered_settlements),
        allow_set=settlement_allow,
    )
    raw_gold_val = p.gold
    if isinstance(raw_gold_val, bool) or not isinstance(raw_gold_val, int):
        safe_gold = 0
    else:
        safe_gold = max(0, min(_MAX_COUNTER, raw_gold_val))

    atk_timer = max(0.0, min(_MAX_BUFF_TIMER, _finite_float(p.buff_attack_timer, 0.0)))
    spd_timer = max(0.0, min(_MAX_BUFF_TIMER, _finite_float(p.buff_speed_timer, 0.0)))
    atk_mult = max(1.0, min(_MAX_BUFF_MULT, _finite_float(p.buff_attack_mult, 1.0))) if atk_timer > 0.0 else 1.0
    spd_mult = max(1.0, min(_MAX_BUFF_MULT, _finite_float(p.buff_speed_mult, 1.0))) if spd_timer > 0.0 else 1.0

    skill_cooldowns = {
        sid: round(max(0.0, min(_MAX_SKILL_CD, _finite_float(p.skill_cooldowns.get(sid, 0.0), 0.0))), 3)
        for sid in SKILLS
    }

    safe_max_hp = max(1.0, _finite_float(p.max_hp, 100.0))
    safe_max_stamina = max(1.0, _finite_float(p.max_stamina, 100.0))
    safe_max_hunger = max(1.0, _finite_float(p.max_hunger, 100.0))

    player_data: dict[str, Any] = {
        "pos": [round(_finite_float(p.pos.x, 0.5), 4), round(_finite_float(p.pos.y, 18.0), 4), round(_finite_float(p.pos.z, 0.5), 4)],
        "respawn_anchor": [
            round(_finite_float(p.respawn_anchor.x, 0.5), 4),
            round(_finite_float(p.respawn_anchor.y, 18.0), 4),
            round(_finite_float(p.respawn_anchor.z, 0.5), 4),
        ],
        "hp": round(max(0.0, _finite_float(p.hp, safe_max_hp)), 2),
        "max_hp": round(safe_max_hp, 2),
        "stamina": round(max(0.0, _finite_float(p.stamina, safe_max_stamina)), 2),
        "max_stamina": round(safe_max_stamina, 2),
        "hunger": round(max(0.0, _finite_float(p.hunger, safe_max_hunger)), 2),
        "max_hunger": round(safe_max_hunger, 2),
        "level": max(1, min(_MAX_LEVEL, _safe_int(p.level, 1) or 1)),
        "xp": max(0, min(_MAX_COUNTER, _safe_int(p.xp, 0) or 0)),
        "base_attack": max(0, min(_MAX_BASE_STAT, 8 if (raw_ea := _safe_int(p.base_attack, 8)) is None else raw_ea)),
        "base_defense": max(0, min(_MAX_BASE_STAT, 0 if (raw_ed := _safe_int(p.base_defense, 0)) is None else raw_ed)),
        "active_hotbar": (_safe_int(p.active_hotbar, 0) or 0) % HOTBAR_SIZE,
        "build_rotation": (_safe_int(p.build_rotation, 0) or 0) % 4,
        "buff_attack_mult": round(atk_mult, 4),
        "buff_speed_mult": round(spd_mult, 4),
        "buff_attack_timer": round(atk_timer, 3),
        "buff_speed_timer": round(spd_timer, 3),
        "skill_cooldowns": skill_cooldowns,
        "defeated_bosses": defeated_bosses,
        "gear_upgrades": {
            k: max(0, min(MAX_UPGRADE_LEVEL, _safe_int(p.gear_upgrades.get(k, 0), 0) or 0))
            for k in ("weapon", "tool", "armor")
        },
        "completed_milestones": completed_milestones,
        "discovered_landmarks": discovered_landmarks,
        "wood_gathered": max(0, min(_MAX_COUNTER, _safe_int(p.wood_gathered, 0) or 0)),
        "metal_smelted": max(0, min(_MAX_COUNTER, _safe_int(p.metal_smelted, 0) or 0)),
        "crops_harvested": max(0, min(_MAX_COUNTER, _safe_int(p.crops_harvested, 0) or 0)),
        "fish_caught": max(0, min(_MAX_COUNTER, _safe_int(p.fish_caught, 0) or 0)),
        "raids_survived": max(0, min(_MAX_COUNTER, _safe_int(p.raids_survived, 0) or 0)),
        "gold": safe_gold,
        "discovered_settlements": discovered_settlements,
        "inventory": sim.inventory.to_dict(),
    }

    drops_data: list[dict[str, Any]] = []
    for drop in sim.drops:
        if not isinstance(drop.item_id, str):
            continue
        idef = ITEMS.get(drop.item_id)
        if idef is None:
            continue
        raw_qty = _safe_int(drop.quantity, 0)
        if raw_qty is None or raw_qty <= 0:
            continue
        ttl = max(0.0, min(_MAX_DROP_TTL, _finite_float(drop.ttl, 0.0)))
        if ttl <= 0.0:
            continue
        drops_data.append(
            {
                "drop_id": drop.drop_id,
                "item_id": drop.item_id,
                "quantity": min(idef.max_stack, raw_qty),
                "pos": [
                    round(_finite_float(drop.pos.x, 0.0), 4),
                    round(_finite_float(drop.pos.y, 0.0), 4),
                    round(_finite_float(drop.pos.z, 0.0), 4),
                ],
                "bob_phase": round(_finite_float(drop.bob_phase, 0.0) % math.tau, 4),
                "ttl": round(ttl, 3),
            }
        )

    active_boss_data: dict[str, Any] | None = None
    for mob in sim.monsters:
        if not isinstance(mob.enemy_id, str):
            continue
        edef = ENEMIES.get(mob.enemy_id)
        if edef is not None and edef.is_boss and _finite_float(mob.hp, 0.0) > 0.0:
            max_hp = max(1.0, _finite_float(mob.max_hp, float(edef.max_hp)))
            hp = max(0.0, min(max_hp, _finite_float(mob.hp, max_hp)))
            if hp <= 0.0:
                continue
            raw_phase = _safe_int(mob.boss_phase, 1)
            active_boss_data = {
                "entity_id": mob.entity_id,
                "enemy_id": mob.enemy_id,
                "pos": [
                    round(_finite_float(mob.pos.x, 0.0), 4),
                    round(_finite_float(mob.pos.y, 0.0), 4),
                    round(_finite_float(mob.pos.z, 0.0), 4),
                ],
                "hp": round(hp, 2),
                "max_hp": round(max_hp, 2),
                "boss_phase": 2 if (raw_phase is not None and raw_phase >= 2) else 1,
                "boss_skill_timer": round(max(0.0, min(30.0, _finite_float(mob.boss_skill_timer, 4.5))), 3),
                "slow_timer": round(max(0.0, min(10.0, _finite_float(mob.slow_timer, 0.0))), 3),
                "facing_x": round(max(-1.0, min(1.0, _finite_float(mob.facing_x, 0.0))), 4),
                "facing_z": round(max(-1.0, min(1.0, _finite_float(mob.facing_z, 1.0))), 4),
            }
            break

    riding_id = (
        p.riding_vehicle_id
        if isinstance(p.riding_vehicle_id, str) and p.riding_vehicle_id in sim.vehicles
        else None
    )

    structures_copy = [
        StructureInstance(
            struct_id=st.struct_id,
            structure_type=st.structure_type,
            x=st.x,
            y=st.y,
            z=st.z,
            rotation=st.rotation,
            is_open=st.is_open,
            hp=st.hp,
            max_hp=st.max_hp,
            cooldown=st.cooldown,
            activated=st.activated,
        )
        for st in sim.structures.values()
    ]
    chests_copy = {
        sid: [ItemStack(s.item_id, s.quantity) if s is not None else None for s in slots]
        for sid, slots in sim.chests.items()
    }
    day_night_state = sim.clock.to_dict()
    day_night_state["raid_sheltered"] = bool(
        (sim.clock.raid_active or sim.clock.raid_spawned_today)
        and getattr(sim, "_raid_sheltered_in_safe_zone", False)
    )
    return WorldSnapshot(
        player=player_data,
        deltas=sim.world.export_deltas(),
        structures=structures_copy,
        chests=chests_copy,
        gravestones=[g.to_dict() for g in sim.gravestones],
        crops=[c.to_dict() for c in sim.crops.values()],
        vehicles=[v.to_dict() for v in sim.vehicles.values()],
        claimed_landmarks=sorted(sim.claimed_landmarks),
        day_night_state=day_night_state,
        drops=drops_data,
        active_boss=active_boss_data,
        riding_vehicle_id=riding_id,
    )


def restore_snapshot(sim: SimulationEngine, snap: WorldSnapshot) -> None:
    """저장 스냅샷을 검증·정제하여 시뮬레이션 엔진 상태를 복원한다."""
    sim.structures.clear()
    sim.chests.clear()
    sim.gravestones.clear()
    sim.crops.clear()
    sim.vehicles.clear()
    sim.drops.clear()
    sim.monsters.clear()
    sim.projectiles.clear()
    sim.claimed_landmarks.clear()
    sim.mode = GameMode.PLAYING
    sim.active_chest_id = None
    sim.active_settlement_id = None
    sim._portal_cooldown = 0.0
    sim._safe_zone_toast_cd = 0.0
    sim._raid_sheltered_in_safe_zone = False
    sim._last_safe_zone_id = None
    ignore_map = getattr(sim, "_proj_ignore_cells", None)
    if isinstance(ignore_map, dict):
        ignore_map.clear()
    cues = getattr(sim, "_physics_cues", None)
    if isinstance(cues, list):
        cues.clear()
    sim._move_vel_x = 0.0
    sim._move_vel_z = 0.0
    sim._mining_chip_timer = 0.0
    sim.fishing = FishingState()
    sim.clock = _restore_clock(sim, snap.day_night_state)
    pd = snap.player if isinstance(snap.player, dict) else {}
    sim.player, raw_hp = _restore_player(sim, pd)
    sim.inventory = InventoryState.from_dict(pd.get("inventory", {}))

    seen_struct_ids: set[str] = set()
    for raw_st in snap.structures if isinstance(snap.structures, list) else []:
        clean_st = _sanitize_structure(raw_st)
        if clean_st is None or clean_st.struct_id in seen_struct_ids:
            continue
        seen_struct_ids.add(clean_st.struct_id)
        sim.structures[(clean_st.x, clean_st.y, clean_st.z)] = clean_st

    valid_chest_ids = {
        st.struct_id for st in sim.structures.values() if st.structure_type == "chest"
    }
    if isinstance(snap.chests, dict):
        for raw_sid, slots in snap.chests.items():
            if not isinstance(raw_sid, str):
                continue
            sid = raw_sid.strip()
            if not sid or sid not in valid_chest_ids or sid in sim.chests or not isinstance(slots, list):
                continue
            clean_slots = make_empty_chest()
            for idx, stack in enumerate(slots[: len(clean_slots)]):
                if not isinstance(stack, ItemStack) or not isinstance(stack.item_id, str) or stack.item_id not in ITEMS:
                    continue
                qty = _safe_int(stack.quantity)
                if qty is None or qty <= 0:
                    continue
                idef = ITEMS[stack.item_id]
                clean_slots[idx] = ItemStack(stack.item_id, min(idef.max_stack, qty))
            sim.chests[sid] = clean_slots

    for raw_g in snap.gravestones if isinstance(snap.gravestones, list) else []:
        if not isinstance(raw_g, dict):
            continue
        try:
            g = GravestoneEntity.from_dict(raw_g)
            if not _is_valid_pos(g.pos):
                continue
            g.items = [
                ItemStack(it.item_id, max(1, min(ITEMS[it.item_id].max_stack, it.quantity)))
                for it in g.items
                if it.item_id in ITEMS
            ]
            if g.items:
                sim.gravestones.append(g)
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
            continue

    for raw_c in snap.crops if isinstance(snap.crops, list) else []:
        if not isinstance(raw_c, dict):
            continue
        try:
            c = CropState.from_dict(raw_c)
            sim.crops[(c.x, c.y, c.z)] = c
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
            continue

    for raw_v in snap.vehicles if isinstance(snap.vehicles, list) else []:
        if not isinstance(raw_v, dict):
            continue
        try:
            v = VehicleEntity.from_dict(raw_v)
            if not _is_valid_pos(v.pos):
                continue
            sim.vehicles[v.vehicle_id] = v
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
            continue

    if isinstance(snap.claimed_landmarks, (list, tuple, set)):
        sim.claimed_landmarks = {ck for ck in snap.claimed_landmarks if isinstance(ck, str)}

    seen_drop_ids: set[str] = set()
    for raw_d in snap.drops if isinstance(snap.drops, list) else []:
        drop, sim._drop_seq = _sanitize_drop(raw_d, sim._drop_seq, seen_ids=seen_drop_ids)
        if drop is not None:
            sim.drops.append(drop)

    if snap.active_boss is not None:
        boss, sim._mob_seq = _sanitize_active_boss(snap.active_boss, sim._mob_seq)
        if boss is not None:
            repel_monster_out_of_safe_zone(sim, boss, extra_margin=2.0)
            sim.monsters.append(boss)

    # 제단 가호가 포함된 유효 최대 체력 범위로 원본 HP를 최종 클램프
    sim.player.hp = min(raw_hp, sim.effective_max_hp())
    if sim.player.hp <= 0.0:
        sim.player.hp = 0.0
        sim.mode = GameMode.DEAD

    raw_vid = snap.riding_vehicle_id.strip() if isinstance(snap.riding_vehicle_id, str) else ""
    if raw_vid and raw_vid in sim.vehicles:
        veh = sim.vehicles[raw_vid]
        sim.player.riding_vehicle_id = raw_vid
        sim.player.pos = Vec3(veh.pos.x, veh.pos.y + 0.35, veh.pos.z)
    else:
        sim.player.riding_vehicle_id = None

    raw_dn = snap.day_night_state
    raw_sheltered = raw_dn.get("raid_sheltered", False) if isinstance(raw_dn, dict) else False
    restored_sheltered = raw_sheltered if isinstance(raw_sheltered, bool) else False

    cur_sz = sim.safe_zone_at() if callable(getattr(sim, "safe_zone_at", None)) else None
    sim._last_safe_zone_id = cur_sz.settlement_id if cur_sz is not None else None
    raid_ongoing = bool(
        sim.clock.raid_active
        or sim.clock.phase == DayPhase.NIGHT
    )
    sim._raid_sheltered_in_safe_zone = bool(
        raid_ongoing and (restored_sheltered or cur_sz is not None)
    )
