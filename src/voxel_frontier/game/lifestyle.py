"""생존·음식 버프 타이머·농사·작물 정리·낚시 도메인 모듈.

Spec: spec.md §10, PROJECT.md §3 #12
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.math_utils import clamp, lerp, normalize_2d
from voxel_frontier.core.types import ActionResult, BiomeId, BlockId, DayPhase, GameMode, PhysicsCue, Vec3, WORLD_HEIGHT
from voxel_frontier.data.catalog import (
    CROPS,
    ENEMIES,
    FISHING_LOOT_TABLE,
    FishingLootEntry,
    ITEMS,
    SEED_TO_CROP,
    SKILLS,
    tr,
)
from voxel_frontier.game.entities import CropState
from voxel_frontier.game.status import (
    apply_status,
    cleanse_negative_statuses,
    healing_multiplier,
)
from voxel_frontier.world.chunk import WATER_SURFACE_OFFSET
from voxel_frontier.world.physics import sample_water_wave

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import SimulationEngine


_STARVATION_WARN_INTERVAL: float = 15.0
_FISHING_CAST_DURATION: float = 0.35
_FISHING_SPRING_K: float = 42.0
_FISHING_SPRING_DAMP: float = 6.5
_FISHING_BITE_TUG_INTERVAL: float = 0.45
_MAX_FISHING_COORD: float = 1e7


_MAX_STEP_DT: float = 0.25
_MAX_WATER_SEARCH_DIST: float = 32.0
_SETTLEMENT_HEARTH_RADIUS: float = 6.0
_SETTLEMENT_HEARTH_REGEN: float = 1.2
COMBAT_BOMB_IDS: frozenset[str] = frozenset({"frost_bomb", "fire_bomb", "shock_orb"})


def _is_consumable_item(idef: Any) -> bool:
    """음식·물약·스킬서·레어보스 미끼·전투 투척 폭탄 등 사용 가능한 소비품인지 판정한다."""
    if idef is None:
        return False
    if idef.kind in ("food", "potion"):
        return True
    if getattr(idef, "unlock_skill_id", None) is not None or getattr(idef, "summon_boss_id", None) is not None:
        return True
    if getattr(idef, "item_id", None) in COMBAT_BOMB_IDS:
        return True
    if idef.kind == "consumable":
        return bool(
            getattr(idef, "grant_status", None)
            or getattr(idef, "cleanse_negative", False)
            or getattr(idef, "buff_duration", 0.0) > 0.0
            or getattr(idef, "hp_restore", 0.0) > 0.0
            or getattr(idef, "stamina_restore", 0.0) > 0.0
            or getattr(idef, "hunger_restore", 0.0) > 0.0
        )
    return False


def _safe_zone_record(sim: SimulationEngine, x: float, z: float) -> object | None:
    if not (_is_finite_real(x) and _is_finite_real(z)):
        return None
    fx, fz = float(x), float(z)
    if max(abs(fx), abs(fz)) > _MAX_FISHING_COORD:
        return None
    fn = getattr(sim, "safe_zone_at", None)
    if callable(fn):
        return fn(fx, fz)
    plan = getattr(getattr(sim, "world", None), "settlement_plan", None)
    if plan is not None:
        return plan.safe_zone_at(fx, fz)
    return None


def _near_settlement_hearth(rec: object, px: float, py: float, pz: float) -> bool:
    if not (
        _is_finite_real(px)
        and _is_finite_real(py)
        and _is_finite_real(pz)
        and max(abs(float(px)), abs(float(py)), abs(float(pz))) <= _MAX_FISHING_COORD
    ):
        return False
    fpx, fpy, fpz = float(px), float(py), float(pz)
    cx = getattr(rec, "center_x", None)
    cz = getattr(rec, "center_z", None)
    by = getattr(rec, "base_y", None)
    if _is_finite_real(cx) and _is_finite_real(cz):
        y_ok = (not _is_finite_real(by)) or abs(fpy - float(by)) <= 4.0
        if y_ok and math.hypot(fpx - float(cx), fpz - float(cz)) <= _SETTLEMENT_HEARTH_RADIUS:
            return True
    for fac in getattr(rec, "facilities", ()):
        if getattr(fac, "kind", "") == "inn":
            fx = getattr(fac, "x", None)
            fy = getattr(fac, "y", None)
            fz = getattr(fac, "z", None)
            if _is_finite_real(fx) and _is_finite_real(fy) and _is_finite_real(fz):
                if math.hypot((float(fx) + 0.5) - fpx, float(fy) - fpy, (float(fz) + 0.5) - fpz) <= _SETTLEMENT_HEARTH_RADIUS:
                    return True
    return False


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


def _clean_mult(v: object) -> float:
    if not _is_finite_real(v):
        return 1.0
    return max(1.0, min(5.0, float(v)))  # type: ignore[arg-type]


def _clean_timer(v: object) -> float:
    if not _is_finite_real(v):
        return 0.0
    val = float(v)  # type: ignore[arg-type]
    return val if val > 0.0 else 0.0


def apply_timed_buff(
    cur_mult: float,
    cur_timer: float,
    new_mult: float,
    new_dur: float,
) -> tuple[float, float]:
    """배수·지속시간 분리 연장을 방지하고 비정상 입력을 정제해 시간제 버프를 갱신한다."""
    cm = _clean_mult(cur_mult)
    ct = _clean_timer(cur_timer)
    if ct <= 0.0:
        cm = 1.0
    if not _is_finite_real(new_mult) or not _is_finite_real(new_dur):
        return (cm, ct)
    nm = _clean_mult(new_mult)
    nd = _clean_timer(new_dur)
    if nm <= 1.0 or nd <= 0.0:
        return (cm, ct)
    if ct <= 0.0 or cm <= 1.0:
        return (nm, nd)
    if nm > cm:
        return (nm, nd)
    if nm == cm:
        return (cm, max(ct, nd))
    return (cm, ct)


def update_buff_timers(sim: SimulationEngine, dt: float) -> None:
    """공격·이동 버프 타이머를 정제·독립 감소시키고 만료된 배수는 즉시 초기화한다."""
    p = sim.player
    safe_dt = float(dt) if (_is_finite_real(dt) and float(dt) > 0.0) else 0.0
    p.buff_attack_timer = _clean_timer(p.buff_attack_timer)
    p.buff_attack_mult = _clean_mult(p.buff_attack_mult)
    if p.buff_attack_timer > 0.0:
        p.buff_attack_timer = max(0.0, p.buff_attack_timer - safe_dt)
        if p.buff_attack_timer == 0.0:
            p.buff_attack_mult = 1.0
    else:
        p.buff_attack_mult = 1.0
    p.buff_speed_timer = _clean_timer(p.buff_speed_timer)
    p.buff_speed_mult = _clean_mult(p.buff_speed_mult)
    if p.buff_speed_timer > 0.0:
        p.buff_speed_timer = max(0.0, p.buff_speed_timer - safe_dt)
        if p.buff_speed_timer == 0.0:
            p.buff_speed_mult = 1.0
    else:
        p.buff_speed_mult = 1.0


def update_survival(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """스태미나 회복, 허기 소모, 자연/모닥불 회복 및 아사 경고를 처리한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None:
        return
    p = sim.player
    if not _is_finite_real(p.max_stamina) or float(p.max_stamina) <= 0.0:
        p.max_stamina = 100.0
    if not _is_finite_real(p.max_hunger) or float(p.max_hunger) <= 0.0:
        p.max_hunger = 100.0
    if not _is_finite_real(p.stamina):
        p.stamina = 0.0
    if not _is_finite_real(p.hunger):
        p.hunger = 0.0
    if not _is_finite_real(p.hp):
        p.hp = 0.0
    max_hp = sim.effective_max_hp()
    if p.hp > max_hp:
        p.hp = max_hp
    eff_max_stamina_fn = getattr(sim, "effective_max_stamina", None)
    max_stamina = eff_max_stamina_fn() if callable(eff_max_stamina_fn) else p.max_stamina
    stam_regen = 24.0 if p.hunger >= 30.0 else 12.0
    if p.dash_timer <= 0.0:
        p.stamina = min(max_stamina, max(0.0, p.stamina + stam_regen * safe_dt))
    else:
        p.stamina = min(max_stamina, max(0.0, p.stamina))

    drain = 0.22 + (0.08 if p.dash_timer > 0.0 else 0.0)
    p.hunger = max(0.0, min(p.max_hunger, p.hunger - drain * safe_dt))

    heal_mult = healing_multiplier(p)
    safe_rec = _safe_zone_record(sim, p.pos.x, p.pos.z)
    if p.hunger >= 60.0 and p.out_of_combat_timer >= 5.0 and 0.0 < p.hp < max_hp:
        p.hp = min(max_hp, p.hp + 1.0 * heal_mult * safe_dt)
    elif p.hunger <= 0.0:
        if safe_rec is None and p.hp > 5.0:
            p.hp = max(5.0, p.hp - 1.5 * safe_dt)
        sim._starvation_warn_cd = max(0.0, (float(sim._starvation_warn_cd) if _is_finite_real(sim._starvation_warn_cd) else 0.0) - safe_dt)
        if sim._starvation_warn_cd <= 0.0:
            events.append(make_event(EventKind.STARVATION_WARNING, hp=round(p.hp, 1)))
            sim._starvation_warn_cd = _STARVATION_WARN_INTERVAL

    if p.hunger > 10.0:
        sim._starvation_warn_cd = 0.0

    # 모닥불 또는 거점 여관/광장 화로 온기 회복 (제단 보너스 포함 최대 체력 상한)
    if 0.0 < p.hp < max_hp:
        if sim.near_station("campfire"):
            p.hp = min(max_hp, p.hp + 2.2 * heal_mult * safe_dt)
        elif (
            safe_rec is not None
            and p.hunger > 0.0
            and _is_finite_vec3(p.pos)
            and _near_settlement_hearth(safe_rec, p.pos.x, p.pos.y, p.pos.z)
        ):
            p.hp = min(max_hp, p.hp + _SETTLEMENT_HEARTH_REGEN * heal_mult * safe_dt)


def _invoke_summon_rare_boss(
    sim: SimulationEngine,
    boss_id: str,
    events: list[GameEvent],
) -> tuple[bool, str]:
    """레어보스 소환 훅(sim.summon_rare_boss)을 안전하게 호출한다."""
    fn = getattr(sim, "summon_rare_boss", None)
    if not callable(fn):
        return False, "toast.lure_safe_zone"
    try:
        res = fn(boss_id, events)
    except TypeError:
        res = fn(boss_id)
    if isinstance(res, ActionResult):
        return res.ok, res.reason
    if isinstance(res, tuple) and res and isinstance(res[0], ActionResult):
        return res[0].ok, res[0].reason
    if res is None or res is False:
        return False, "toast.lure_safe_zone"
    return True, ""


def use_consumable(
    sim: SimulationEngine,
    events: list[GameEvent] | None = None,
    *,
    container: str = "hotbar",
    slot_index: int | None = None,
) -> ActionResult:
    """음식·물약·비약·해독제·스킬서(9종)·레어보스 미끼(5종)·전투 폭탄(3종)을 소비하고 효과를 적용한다."""
    evs = events if events is not None else []
    p = sim.player
    mode = getattr(sim, "mode", GameMode.PLAYING)
    if mode != GameMode.PLAYING:
        return ActionResult(False, "not_playing")
    if not _is_finite_real(getattr(p, "hp", 0.0)) or float(p.hp) <= 0.0:
        return ActionResult(False, "player_dead")
    idx = p.active_hotbar if (slot_index is None and container == "hotbar") else slot_index
    if idx is None:
        return ActionResult(False, "toast.no_materials")
    slots = sim.inventory._get_container(container)
    if slots is None or not (0 <= idx < len(slots)):
        return ActionResult(False, "toast.no_materials")
    active = slots[idx]
    if not active:
        return ActionResult(False, "toast.no_materials")
    idef = ITEMS.get(active.item_id)
    if idef is None:
        return ActionResult(False, "toast.no_materials")

    # 1) 스킬서 (9종)
    if idef.unlock_skill_id:
        sid = idef.unlock_skill_id
        if sid in p.unlocked_skills:
            evs.append(make_event(EventKind.TOAST, key="toast.skill_already_unlocked", text=tr("toast.skill_already_unlocked")))
            return ActionResult(False, "toast.skill_already_unlocked")
        if not sim.inventory.consume_slot(container, idx, 1):
            return ActionResult(False, "toast.no_materials")
        p.unlocked_skills.add(sid)
        p.skill_cooldowns.setdefault(sid, 0.0)
        if sid not in p.equipped_skills:
            for slot_i, eq_sid in enumerate(p.equipped_skills):
                if not eq_sid:
                    p.equipped_skills[slot_i] = sid
                    break
        sdef = SKILLS.get(sid)
        skill_name = tr(sdef.name_key) if sdef is not None else sid
        evs.append(make_event(EventKind.CONSUME, item_id=idef.item_id, qty=1, kind=idef.kind))
        evs.append(
            make_event(
                EventKind.TOAST,
                key="toast.skill_unlocked",
                text=tr("toast.skill_unlocked", name=skill_name),
                skill_id=sid,
            )
        )
        return ActionResult(True, data={"item_id": idef.item_id, "unlocked_skill": sid})

    # 2) 레어보스 소환 미끼 (5종)
    if idef.summon_boss_id:
        boss_id = idef.summon_boss_id
        if _safe_zone_record(sim, p.pos.x, p.pos.z) is not None:
            evs.append(make_event(EventKind.TOAST, key="toast.lure_safe_zone", text=tr("toast.lure_safe_zone")))
            return ActionResult(False, "toast.lure_safe_zone")
        ok, reason = _invoke_summon_rare_boss(sim, boss_id, evs)
        if not ok:
            fail_reason = reason or "toast.lure_safe_zone"
            return ActionResult(False, fail_reason)
        if not sim.inventory.consume_slot(container, idx, 1):
            return ActionResult(False, "toast.no_materials")
        edef = ENEMIES.get(boss_id)
        boss_name = tr(edef.name_key) if edef is not None else tr(idef.name_key)
        evs.append(make_event(EventKind.CONSUME, item_id=idef.item_id, qty=1, kind=idef.kind))
        evs.append(
            make_event(
                EventKind.TOAST,
                key="toast.lure_used",
                text=tr("toast.lure_used", name=boss_name),
                enemy_id=boss_id,
            )
        )
        return ActionResult(True, data={"item_id": idef.item_id, "summon_boss_id": boss_id})

    # 2.5) 전투 투척 폭탄 (3종: frost_bomb, fire_bomb, shock_orb)
    if idef.item_id in COMBAT_BOMB_IDS:
        if _safe_zone_record(sim, p.pos.x, p.pos.z) is not None:
            evs.append(make_event(EventKind.TOAST, key="toast.safe_zone_no_combat", text=tr("toast.safe_zone_no_combat")))
            return ActionResult(False, "toast.safe_zone_no_combat")
        throw_fn = getattr(sim, "throw_combat_bomb", None)
        if not callable(throw_fn):
            return ActionResult(False, "toast.safe_zone_no_combat")
        res = throw_fn(idef.item_id, evs)
        ok = res.ok if isinstance(res, ActionResult) else bool(res)
        reason = res.reason if isinstance(res, ActionResult) else ""
        if not ok:
            return ActionResult(False, reason or "toast.safe_zone_no_combat")
        if not sim.inventory.consume_slot(container, idx, 1):
            return ActionResult(False, "toast.no_materials")
        evs.append(make_event(EventKind.CONSUME, item_id=idef.item_id, qty=1, kind=idef.kind))
        evs.append(make_event(EventKind.TOAST, text=f"{tr(idef.name_key)}{tr('label.food_use_suffix')}"))
        data = dict(res.data) if isinstance(res, ActionResult) and isinstance(res.data, dict) else {}
        data["item_id"] = idef.item_id
        return ActionResult(True, data=data)

    # 3) 식량·요리·물약·비약·전술 버프 소모품
    has_direct_effect = (
        idef.hunger_restore > 0.0
        or idef.hp_restore > 0.0
        or idef.stamina_restore > 0.0
        or idef.buff_duration > 0.0
        or bool(idef.grant_status)
        or bool(idef.cleanse_negative)
    )
    if idef.kind not in ("food", "potion") and not (idef.kind == "consumable" and has_direct_effect):
        return ActionResult(False, "toast.no_materials")
    if not sim.inventory.consume_slot(container, idx, 1):
        return ActionResult(False, "toast.no_materials")

    max_hp = sim.effective_max_hp()
    eff_max_stamina_fn = getattr(sim, "effective_max_stamina", None)
    max_stamina = eff_max_stamina_fn() if callable(eff_max_stamina_fn) else p.max_stamina

    cleansed = 0
    if idef.cleanse_negative:
        cleansed = cleanse_negative_statuses(p)
        evs.append(make_event(EventKind.TOAST, key="toast.cleanse_status", text=tr("toast.cleanse_status"), removed=cleansed))

    heal_mult = healing_multiplier(p)
    p.hunger = min(p.max_hunger, p.hunger + idef.hunger_restore)
    p.hp = min(max_hp, p.hp + idef.hp_restore * heal_mult)
    p.stamina = min(max_stamina, p.stamina + idef.stamina_restore)
    if idef.buff_duration > 0.0:
        p.buff_attack_mult, p.buff_attack_timer = apply_timed_buff(
            p.buff_attack_mult, p.buff_attack_timer, idef.buff_attack_mult, idef.buff_duration
        )
        p.buff_speed_mult, p.buff_speed_timer = apply_timed_buff(
            p.buff_speed_mult, p.buff_speed_timer, idef.buff_speed_mult, idef.buff_duration
        )
    if idef.grant_status and idef.grant_status_duration > 0.0:
        play_now = float(getattr(sim, "play_seconds", 0.0)) if _is_finite_real(getattr(sim, "play_seconds", 0.0)) else 0.0
        apply_status(
            p,
            idef.grant_status,
            idef.grant_status_duration,
            idef.grant_status_power,
            is_boss=False,
            max_hp=max_hp,
            now=play_now,
            source=idef.item_id,
        )

    evs.append(make_event(EventKind.CONSUME, item_id=idef.item_id, qty=1, kind=idef.kind))
    if idef.hunger_restore > 0:
        suffix = tr("label.food_hunger_suffix", val=int(idef.hunger_restore))
    elif idef.hp_restore > 0:
        suffix = tr("label.food_hp_suffix", val=int(idef.hp_restore))
    elif idef.stamina_restore > 0:
        suffix = tr("label.food_stamina_suffix", val=int(idef.stamina_restore))
    else:
        suffix = tr("label.food_use_suffix")
    evs.append(make_event(EventKind.TOAST, text=f"{tr(idef.name_key)}{suffix}"))
    return ActionResult(
        True,
        data={"item_id": idef.item_id, "kind": idef.kind, "cleansed": cleansed},
    )


def consume_active_food(sim: SimulationEngine, events: list[GameEvent]) -> bool:
    """활성 핫바의 소비품(음식·물약·스킬서·미끼)을 소비하고 성공 여부를 반환한다."""
    return use_consumable(sim, events).ok


def eat_food(sim: SimulationEngine, events: list[GameEvent]) -> bool:
    """활성 핫바 음식·물약 소비 별칭."""
    return use_consumable(sim, events).ok


def resolve_crop_plant_pos(sim: SimulationEngine, target_pos: tuple[int, int, int]) -> tuple[int, int, int] | None:
    """파종 대상 좌표에서 실제 작물이 놓일 유효한 빈 (x, cy, z) 좌표를 계산한다."""
    x, y, z = target_pos
    st = sim.structures.get((x, y, z))
    if st is not None and st.structure_type == "farmland_plot":
        if 1 <= y < WORLD_HEIGHT and sim.world.get_block(x, y, z) in (BlockId.AIR, BlockId.FLOWER_PATCH):
            return (x, y, z)
        return None
    if sim.world.get_block(x, y, z) == BlockId.FARMLAND:
        cy = y + 1
        if 1 <= cy < WORLD_HEIGHT and sim.world.get_block(x, cy, z) in (BlockId.AIR, BlockId.FLOWER_PATCH) and (x, cy, z) not in sim.structures:
            return (x, cy, z)
        return None
    st_below = sim.structures.get((x, y - 1, z))
    if st_below is not None and st_below.structure_type == "farmland_plot":
        if 1 <= y - 1 < WORLD_HEIGHT and sim.world.get_block(x, y - 1, z) in (BlockId.AIR, BlockId.FLOWER_PATCH):
            return (x, y - 1, z)
        return None
    if sim.world.get_block(x, y - 1, z) == BlockId.FARMLAND:
        if 1 <= y < WORLD_HEIGHT and sim.world.get_block(x, y, z) in (BlockId.AIR, BlockId.FLOWER_PATCH) and (x, y, z) not in sim.structures:
            return (x, y, z)
        return None
    return None


def try_till_soil(sim: SimulationEngine, bpos: tuple[int, int, int] | None, events: list[GameEvent]) -> bool:
    """잔디/흙 블록을 농지로 경작한다."""
    if bpos is None or not sim._in_reach(bpos):
        events.append(make_event(EventKind.TOAST, text=tr("toast.out_of_range")))
        return False
    x, y, z = bpos
    plan = getattr(getattr(sim, "world", None), "settlement_plan", None)
    if plan is not None and plan.is_protected_block(x, y, z):
        if _clean_timer(getattr(sim, "_safe_zone_toast_cd", 0.0)) <= 0.0:
            events.append(make_event(EventKind.TOAST, text=tr("toast.settlement_protected")))
            sim._safe_zone_toast_cd = 2.0
        return False
    bid = sim.world.get_block(x, y, z)
    if bid not in (BlockId.GRASS, BlockId.DIRT):
        return False
    if sim.world.get_block(x, y + 1, z) not in (BlockId.AIR, BlockId.FLOWER_PATCH):
        return False
    if (x, y + 1, z) in sim.structures or (x, y + 1, z) in sim.crops:
        return False
    sim.world.set_block(x, y, z, BlockId.FARMLAND, record_delta=True)
    sim._mark_chunk_dirty_for_pos(x, z)
    if bid == BlockId.GRASS and sim.rng.random() <= 0.20:
        sim.spawn_drop("wheat_seed", 1, Vec3(x + 0.5, y + 1.15, z + 0.5))
    events.append(make_event(EventKind.BLOCK_PLACED, x=x, y=y, z=z, block_id=int(BlockId.FARMLAND)))
    events.append(make_event(EventKind.TOAST, text=tr("toast.tilled")))
    return True


def try_plant_seed(sim: SimulationEngine, target_pos: tuple[int, int, int] | None, events: list[GameEvent]) -> bool:
    """비어 있는 농지 또는 farmland_plot에 선택된 6종 작물 씨앗을 심고 성공 여부를 반환한다."""
    if target_pos is None or not sim._in_reach(target_pos):
        events.append(make_event(EventKind.TOAST, text=tr("toast.out_of_range")))
        return False
    active = sim.active_item_stack()
    crop_id = SEED_TO_CROP.get(active.item_id) if active is not None else None
    if crop_id is None or crop_id not in CROPS:
        return False
    cpos = resolve_crop_plant_pos(sim, target_pos)
    if cpos is None or cpos in sim.crops:
        return False
    if not sim.inventory.consume_slot("hotbar", sim.player.active_hotbar, 1):
        return False
    cx, cy, cz = cpos
    sim.crops[cpos] = CropState(crop_id=crop_id, x=cx, y=cy, z=cz, growth=0.0, stage=0)
    events.append(make_event(EventKind.BLOCK_PLACED, x=cx, y=cy, z=cz, crop=crop_id))
    events.append(make_event(EventKind.TOAST, text=tr("toast.planted")))
    return True


def harvest_crop(sim: SimulationEngine, cpos: tuple[int, int, int], events: list[GameEvent]) -> bool:
    """다 자란 작물(6종)을 수확하고 작물별 수확물·씨앗 드랍 및 수확 카운터를 갱신한다."""
    crop = sim.crops.pop(cpos, None)
    if crop is None:
        return False
    cdef = CROPS.get(crop.crop_id, CROPS["wheat"])
    sim.player.crops_harvested += 1

    bonuses_fn = getattr(sim.inventory, "compute_equipment_bonuses", None)
    yield_bonus = 0.0
    if callable(bonuses_fn):
        bonuses = bonuses_fn()
        if isinstance(bonuses, dict) and _is_finite_real(bonuses.get("harvest_yield_bonus", 0.0)):
            yield_bonus = max(0.0, float(bonuses["harvest_yield_bonus"]))

    if cdef.crop_id == "wheat":
        qty = cdef.min_yield
        seed_qty = 2
    else:
        qty = sim.rng.randint(cdef.min_yield, max(cdef.min_yield, cdef.max_yield))
        seed_qty = 1 + (1 if sim.rng.random() < cdef.seed_return_chance else 0)

    if yield_bonus > 0.0:
        extra_whole = int(math.floor(yield_bonus))
        extra_frac = yield_bonus - extra_whole
        qty += extra_whole + (1 if extra_frac > 0.0 and sim.rng.random() < extra_frac else 0)

    dpos = Vec3(cpos[0] + 0.5, cpos[1] + 0.35, cpos[2] + 0.5)
    sim.spawn_drop(cdef.harvest_item, qty, dpos)
    sim.spawn_drop(cdef.seed_item, seed_qty, dpos)
    events.append(make_event(EventKind.CROP_HARVEST, x=cpos[0], y=cpos[1], z=cpos[2], qty=qty, crop_id=cdef.crop_id))
    events.append(make_event(EventKind.TOAST, text=tr("toast.harvested", qty=qty)))
    return True


def cleanup_crop_on_support_break(
    sim: SimulationEngine,
    support_pos: tuple[int, int, int],
    *,
    is_structure: bool,
) -> None:
    """농지 블록 또는 farmland_plot 구조물 파괴 시 고아 작물을 제거하고 드랍한다."""
    cpos = support_pos if is_structure else (support_pos[0], support_pos[1] + 1, support_pos[2])
    crop = sim.crops.pop(cpos, None)
    if crop is None:
        return
    cdef = CROPS.get(crop.crop_id, CROPS["wheat"])
    dpos = Vec3(cpos[0] + 0.5, cpos[1] + 0.35, cpos[2] + 0.5)
    if crop.stage >= 3:
        sim.spawn_drop(cdef.harvest_item, cdef.min_yield, dpos)
        sim.spawn_drop(cdef.seed_item, 2, dpos)
    else:
        sim.spawn_drop(cdef.seed_item, 1, dpos)


_CROP_HYDRATION_REFRESH_SEC = 1.5


def is_crop_hydrated(sim: SimulationEngine, x: int, y: int, z: int) -> bool:
    """작물 반경 4칸 이내 로드된 청크에 물 블록이 존재하는지 검사한다(미로드 청크 강제 생성 방지)."""
    get_loaded = sim.world.get_block_if_loaded
    for dz in range(-4, 5):
        for dx in range(-4, 5):
            for dy in (-1, 0, -2):
                if get_loaded(x + dx, y + dy, z + dz) == BlockId.WATER:
                    return True
    return False


def get_crop_hydrated(sim: SimulationEngine, crop: CropState, dt: float = 0.0) -> bool:
    """작물 수분 상태를 주기(1.5초) 및 월드 편집 버전 기반으로 캐싱해 반환한다."""
    world_ver = int(getattr(sim.world, "edit_version", 0))
    timer = crop.hydration_timer - max(0.0, dt)
    if crop.hydration_world_ver != world_ver or timer <= 0.0:
        crop.hydrated = is_crop_hydrated(sim, crop.x, crop.y, crop.z)
        crop.hydration_world_ver = world_ver
        crop.hydration_timer = _CROP_HYDRATION_REFRESH_SEC
    else:
        crop.hydration_timer = timer
    return crop.hydrated


def update_crops(sim: SimulationEngine, dt: float) -> None:
    """작물(6종) 성장도 및 단계(성장 100.0에서 stage=3 보장)를 갱신한다."""
    safe_dt = _clamp_dt(dt)
    if safe_dt is None:
        return
    day_mult = 1.2 if sim.clock.phase == DayPhase.DAY else 1.0
    for crop in sim.crops.values():
        hydrated = get_crop_hydrated(sim, crop, safe_dt)
        cur_growth = clamp(float(crop.growth), 0.0, 100.0) if _is_finite_real(crop.growth) else 0.0
        if cur_growth >= 100.0:
            crop.growth = 100.0
            crop.stage = 3
            continue
        cdef = CROPS.get(crop.crop_id, CROPS["wheat"])
        speed_scale = 100.0 / max(10.0, float(cdef.growth_seconds))
        rate = (3.2 if hydrated else 1.4) * speed_scale
        crop.growth = min(100.0, cur_growth + rate * day_mult * safe_dt)
        crop.stage = 3 if crop.growth >= 100.0 else min(3, int(crop.growth // 33.4))


def _is_finite_vec3(v: Vec3 | None) -> bool:
    return (
        isinstance(v, Vec3)
        and _is_finite_real(v.x)
        and _is_finite_real(v.y)
        and _is_finite_real(v.z)
        and max(abs(float(v.x)), abs(float(v.y)), abs(float(v.z))) <= _MAX_FISHING_COORD
    )


def _emit_cue(sim: SimulationEngine, cue: PhysicsCue) -> None:
    emit = getattr(sim, "emit_physics_cue", None)
    if callable(emit):
        emit(cue)


_MOUNTAIN_FISHING_BORDER_OFFSETS: tuple[tuple[int, int], ...] = (
    (3, 0), (-3, 0), (0, 3), (0, -3),
    (6, 0), (-6, 0), (0, 6), (0, -6),
    (5, 5), (5, -5), (-5, 5), (-5, -5),
    (9, 0), (-9, 0), (0, 9), (0, -9),
    (7, 7), (7, -7), (-7, 7), (-7, -7),
    (12, 0), (-12, 0), (0, 12), (0, -12),
)


def _resolve_fishing_biome(sim: SimulationEngine, pos: Vec3) -> BiomeId:
    get_biome = getattr(getattr(sim, "world", None), "get_biome", None)
    if callable(get_biome) and _is_finite_vec3(pos):
        try:
            bx = math.floor(pos.x)
            bz = math.floor(pos.z)
            biome = get_biome(bx, bz)
            if isinstance(biome, BiomeId):
                if biome == BiomeId.ROCK_SNOW_MOUNTAIN:
                    return biome
                # META-F001: 설산 바이옴(min_h=21 > SEA_LEVEL=14) 자체에는 수면 타일이 없으므로
                # 플레이어가 설산 강둑/능선에 서 있거나 스폰 외곽 설산 접경 강에 투척한 경우 설산 어종 풀을 허용한다.
                player_pos = getattr(getattr(sim, "player", None), "pos", None)
                if (
                    _is_finite_vec3(player_pos)
                    and math.hypot(float(player_pos.x) - float(pos.x), float(player_pos.z) - float(pos.z))
                    <= _MAX_WATER_SEARCH_DIST + 2.0
                ):
                    pbiome = get_biome(math.floor(player_pos.x), math.floor(player_pos.z))
                    if pbiome == BiomeId.ROCK_SNOW_MOUNTAIN:
                        return BiomeId.ROCK_SNOW_MOUNTAIN
                if math.hypot(float(pos.x), float(pos.z)) >= 24.0:
                    for ox, oz in _MOUNTAIN_FISHING_BORDER_OFFSETS:
                        if get_biome(bx + ox, bz + oz) == BiomeId.ROCK_SNOW_MOUNTAIN:
                            return BiomeId.ROCK_SNOW_MOUNTAIN
                return biome
        except (TypeError, ValueError, OverflowError):
            pass
    return BiomeId.MEADOW_RIVER


def select_fishing_catch(sim: SimulationEngine, pos: Vec3) -> FishingLootEntry:
    """바이옴·시간대별 12종 낚시 테이블에서 결정론적 RNG로 어종·인양물을 선택한다."""
    biome = _resolve_fishing_biome(sim, pos)
    clock_phase = getattr(getattr(sim, "clock", None), "phase", DayPhase.DAY)
    phase = clock_phase if isinstance(clock_phase, DayPhase) else DayPhase.DAY

    # 기존 단일 포획 호환: 초원·강 주간 첫 포획은 결정론적으로 raw_fish 반환
    if biome == BiomeId.MEADOW_RIVER and phase == DayPhase.DAY and getattr(sim.player, "fish_caught", 0) == 0:
        for entry in FISHING_LOOT_TABLE:
            if entry.item_id == "raw_fish":
                return entry

    candidates = [
        entry
        for entry in FISHING_LOOT_TABLE
        if entry.weight > 0.0
        and (not entry.biomes or biome in entry.biomes)
        and (not entry.phases or phase in entry.phases)
    ]
    if not candidates:
        return FISHING_LOOT_TABLE[0]

    total_weight = sum(entry.weight for entry in candidates)
    if total_weight <= 0.0:
        return candidates[0]
    roll = sim.rng.random() * total_weight
    acc = 0.0
    for entry in candidates:
        acc += entry.weight
        if roll < acc:
            return entry
    return candidates[-1]


def _active_fishing_rod_def(sim: SimulationEngine) -> Any | None:
    """활성 핫바 또는 장착 도구 슬롯에서 현재 사용 중인 낚싯대 ItemDef를 반환한다."""
    active_fn = getattr(sim, "active_item_stack", None)
    active = active_fn() if callable(active_fn) else None
    if active is not None and active.item_id in ITEMS:
        idef = ITEMS[active.item_id]
        if idef.kind == "tool_fishing":
            return idef
    inv = getattr(sim, "inventory", None)
    eq_rod_fn = getattr(inv, "equipped_fishing_rod", None)
    if callable(eq_rod_fn):
        rod_stack = eq_rod_fn()
        if rod_stack is not None:
            rid = getattr(rod_stack, "item_id", None) if not isinstance(rod_stack, str) else rod_stack
            if isinstance(rid, str) and rid in ITEMS and ITEMS[rid].kind == "tool_fishing":
                return ITEMS[rid]
    eq = getattr(inv, "equipment", None)
    if isinstance(eq, dict):
        tool_stack = eq.get("tool")
        if tool_stack is not None and tool_stack.item_id in ITEMS:
            tdef = ITEMS[tool_stack.item_id]
            if tdef.kind == "tool_fishing":
                return tdef
    return None


def _fishing_max_cast_range(sim: SimulationEngine) -> float:
    """장착·보유 낚싯대의 최대 투척 거리(기본 6.5, 수정 낚싯대 7.5)를 반환한다."""
    rod = _active_fishing_rod_def(sim)
    if rod is not None and _is_finite_real(getattr(rod, "attack_range", 0.0)):
        rng = float(rod.attack_range)
        if rng > 0.0:
            return min(rng, _MAX_WATER_SEARCH_DIST)
    return 6.5


def _fishing_yield_bonus(sim: SimulationEngine) -> float:
    """낚시 추가 획득 확률 보너스(수정 낚싯대 +0.25 등, 중복 합산 방지)를 반환한다."""
    eq_bonus = 0.0
    bonuses_fn = getattr(sim, "equipment_bonuses", None)
    if callable(bonuses_fn):
        b = bonuses_fn()
        if isinstance(b, dict) and _is_finite_real(b.get("harvest_yield_bonus", 0.0)):
            eq_bonus = max(0.0, float(b["harvest_yield_bonus"]))
    else:
        inv = getattr(sim, "inventory", None)
        comp = getattr(inv, "compute_equipment_bonuses", None)
        if callable(comp):
            b = comp()
            if isinstance(b, dict) and _is_finite_real(b.get("harvest_yield_bonus", 0.0)):
                eq_bonus = max(0.0, float(b["harvest_yield_bonus"]))

    rod = _active_fishing_rod_def(sim)
    rod_bonus = 0.0
    if rod is not None and _is_finite_real(getattr(rod, "harvest_yield_bonus", 0.0)):
        rod_bonus = max(0.0, float(rod.harvest_yield_bonus))
    # 도구 슬롯에 이미 동일 낚싯대가 장착되어 있다면 eq_bonus에 포함되었으므로 중복 합산하지 않는다
    inv = getattr(sim, "inventory", None)
    eq = getattr(inv, "equipment", None)
    tool_stack = eq.get("tool") if isinstance(eq, dict) else None
    if rod is not None and tool_stack is not None and tool_stack.item_id == rod.item_id:
        return max(eq_bonus, rod_bonus)
    return eq_bonus + rod_bonus


_UNSET: object = object()


def find_nearby_water(sim: SimulationEngine, max_dist: Any = _UNSET) -> Vec3 | None:
    """플레이어 주변 로드된 청크에서 가장 가까운 물 타일 수면 좌표를 찾는다."""
    resolved = _fishing_max_cast_range(sim) if max_dist is _UNSET else max_dist
    if not _is_finite_real(resolved):
        return None
    md = float(resolved)
    if md <= 0.0:
        return None
    md = min(md, _MAX_WATER_SEARCH_DIST)
    p = sim.player.pos
    if not _is_finite_vec3(p):
        return None
    px, py, pz = int(math.floor(p.x)), int(math.floor(p.y)), int(math.floor(p.z))
    best: Vec3 | None = None
    best_d = md + 1e-6
    r = int(math.ceil(md)) + 1
    get_loaded = sim.world.get_block_if_loaded
    for dz in range(-r, r + 1):
        cz = pz + dz + 0.5
        for dx in range(-r, r + 1):
            cx = px + dx + 0.5
            d = math.hypot(cx - p.x, cz - p.z)
            if d >= best_d or d > md:
                continue
            for dy in (-2, -1, 0, -3, -4, -5, -6, -7, -8, -9, -10, -11, -12):
                if get_loaded(px + dx, py + dy, pz + dz) == BlockId.WATER:
                    best_d = d
                    surf_y = sim.world.get_water_surface_y(px + dx, py + dy, pz + dz)
                    wy = surf_y if surf_y is not None else float(py + dy) + WATER_SURFACE_OFFSET
                    best = Vec3(cx, wy, cz)
                    break
    return best


def handle_fishing_action(sim: SimulationEngine, events: list[GameEvent]) -> None:
    """낚싯대 포물선 투척·챔질·취소 상태를 처리한다."""
    fs = sim.fishing
    if not fs.active:
        water_pos = find_nearby_water(sim, _fishing_max_cast_range(sim))
        if water_pos is None:
            events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_need_water")))
            return
        p = sim.player
        if not _is_finite_vec3(p.pos):
            return
        fx_in = float(p.facing_x) if _is_finite_real(p.facing_x) else 0.0
        fz_in = float(p.facing_z) if _is_finite_real(p.facing_z) else 0.0
        fx, fz = normalize_2d(fx_in, fz_in)
        if fx == 0.0 and fz == 0.0:
            fx, fz = 0.0, 1.0
        origin = Vec3(p.pos.x + fx * 0.65, p.pos.y + 1.35, p.pos.z + fz * 0.65)
        fs.active = True
        fs.phase = "waiting"
        fs.cast_origin = origin
        fs.cast_target = water_pos.copy()
        fs.cast_progress = 0.0
        fs.bobber_pos = origin.copy()
        fs.bobber_dip = 0.0
        fs.bobber_vel_y = 0.0
        fs.line_tension = 0.35
        fs.wait_timer = sim.rng.uniform(2.8, 5.5)
        fs.bite_timer = 0.0
        events.append(make_event(EventKind.FISHING_CAST, pos=water_pos.to_list()))
        events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_wait")))
        return

    if fs.phase == "bite":
        bpos_vec = fs.bobber_pos.copy() if _is_finite_vec3(fs.bobber_pos) else sim.player.pos.copy()
        bpos = bpos_vec.to_list()
        _emit_cue(
            sim,
            PhysicsCue(
                kind="water_splash",
                pos=bpos_vec,
                normal=Vec3(0.0, 1.0, 0.0),
                vel=Vec3(0.0, 3.2, 0.0),
                intensity=0.95,
                material="water",
                color_hex="#BAE6FD",
                radius=0.65,
            ),
        )
        fs.reset()
        catch = select_fishing_catch(sim, bpos_vec)
        sim.player.fish_caught += 1
        catch_qty = 1
        fish_bonus = _fishing_yield_bonus(sim)
        if fish_bonus > 0.0:
            extra_whole = int(math.floor(fish_bonus))
            extra_frac = fish_bonus - extra_whole
            catch_qty += extra_whole + (1 if extra_frac > 0.0 and sim.rng.random() < extra_frac else 0)
        left = sim.inventory.add_item(catch.item_id, catch_qty)
        if left > 0:
            sim.spawn_drop(catch.item_id, left, sim.player.pos.copy())
        if sim.rng.random() <= 0.20:
            bonus = "crystal_shard" if sim.rng.random() < 0.35 else "wheat_seed"
            bonus_left = sim.inventory.add_item(bonus, 1)
            if bonus_left > 0:
                sim.spawn_drop(bonus, bonus_left, sim.player.pos.copy())
        sim.grant_xp(catch.xp_reward, events)
        events.append(make_event(EventKind.FISHING_CATCH, pos=bpos, item_id=catch.item_id, qty=catch_qty))
        events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_catch")))
    else:
        fs.reset()
        events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_miss")))


def update_fishing(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """낚시 투척 포물선, 파도 출렁임, 입질 스프링 진동 및 거리 이탈 취소를 갱신한다."""
    fs = sim.fishing
    if not fs.active or fs.bobber_pos is None:
        return
    if not _is_finite_vec3(fs.bobber_pos) or not _is_finite_vec3(sim.player.pos):
        fs.reset()
        return

    safe_dt = float(dt) if (_is_finite_real(dt) and float(dt) > 0.0) else 0.0
    p_pos = sim.player.pos
    dist = math.hypot(p_pos.x - fs.bobber_pos.x, p_pos.z - fs.bobber_pos.z)
    if _is_finite_vec3(fs.cast_target) and fs.cast_target is not None:
        target_dist = math.hypot(p_pos.x - fs.cast_target.x, p_pos.z - fs.cast_target.z)
        dist = max(dist, target_dist)
    max_tether = _fishing_max_cast_range(sim) + 0.3
    if not (dist <= max_tether):
        fs.reset()
        return

    if not _is_finite_real(fs.wait_timer) or not _is_finite_real(fs.bite_timer):
        fs.reset()
        return
    fs.wait_timer = min(60.0, float(fs.wait_timer))
    fs.bite_timer = min(60.0, float(fs.bite_timer))
    fs.cast_progress = clamp(float(fs.cast_progress), 0.0, 1.0) if _is_finite_real(fs.cast_progress) else 1.0
    fs.bobber_dip = clamp(float(fs.bobber_dip), -0.5, 0.5) if _is_finite_real(fs.bobber_dip) else 0.0
    fs.bobber_vel_y = clamp(float(fs.bobber_vel_y), -10.0, 10.0) if _is_finite_real(fs.bobber_vel_y) else 0.0
    fs.line_tension = clamp(float(fs.line_tension), 0.0, 1.0) if _is_finite_real(fs.line_tension) else 0.0

    # 대기·입질 타이머는 투척 궤적과 독립적으로 감소(투척 직후 즉시 입질 전환 호환 보장)
    if fs.phase == "waiting":
        fs.wait_timer -= safe_dt
        if fs.wait_timer <= 0.0:
            if fs.cast_progress < 1.0 and _is_finite_vec3(fs.cast_target) and fs.cast_target is not None:
                fs.cast_progress = 1.0
                fs.bobber_pos = fs.cast_target.copy()
            fs.phase = "bite"
            fs.bite_timer = 2.6
            fs.bobber_vel_y = -4.8
            fs.line_tension = 0.92
            _emit_cue(
                sim,
                PhysicsCue(
                    kind="water_splash",
                    pos=fs.bobber_pos.copy(),
                    normal=Vec3(0.0, 1.0, 0.0),
                    vel=Vec3(0.0, 2.4, 0.0),
                    intensity=0.85,
                    material="water",
                    color_hex="#BAE6FD",
                    radius=0.65,
                ),
            )
            events.append(make_event(EventKind.FISHING_BITE, pos=fs.bobber_pos.to_list()))
            events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_bite")))
    elif fs.phase == "bite":
        prev_bite = fs.bite_timer
        fs.bite_timer -= safe_dt
        if fs.bite_timer <= 0.0:
            fs.reset()
            events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_miss")))
            return
        if int(prev_bite / _FISHING_BITE_TUG_INTERVAL) != int(fs.bite_timer / _FISHING_BITE_TUG_INTERVAL):
            fs.bobber_vel_y = min(fs.bobber_vel_y, -4.2)
            _emit_cue(
                sim,
                PhysicsCue(
                    kind="water_splash",
                    pos=fs.bobber_pos.copy(),
                    normal=Vec3(0.0, 1.0, 0.0),
                    vel=Vec3(0.0, 1.8, 0.0),
                    intensity=0.6,
                    material="water",
                    color_hex="#BAE6FD",
                    radius=0.5,
                ),
            )

    # 포물선 투척 궤적 보간
    if (
        fs.cast_progress < 1.0
        and _is_finite_vec3(fs.cast_origin)
        and _is_finite_vec3(fs.cast_target)
        and fs.cast_origin is not None
        and fs.cast_target is not None
    ):
        prev_prog = fs.cast_progress
        fs.cast_progress = min(1.0, prev_prog + safe_dt / _FISHING_CAST_DURATION)
        u = fs.cast_progress
        horiz_d = math.hypot(fs.cast_target.x - fs.cast_origin.x, fs.cast_target.z - fs.cast_origin.z)
        arc_peak = clamp(0.6 + 0.25 * horiz_d, 0.6, 2.2)
        bx = lerp(fs.cast_origin.x, fs.cast_target.x, u)
        bz = lerp(fs.cast_origin.z, fs.cast_target.z, u)
        by = lerp(fs.cast_origin.y, fs.cast_target.y, u) + 4.0 * arc_peak * u * (1.0 - u)
        fs.bobber_pos = Vec3(bx, by, bz)
        fs.line_tension = clamp(0.10 + 0.35 * (1.0 - u), 0.10, 0.45)
        if prev_prog < 1.0 and fs.cast_progress >= 1.0:
            fs.bobber_vel_y = -2.8
            fs.bobber_dip = 0.0
            _emit_cue(
                sim,
                PhysicsCue(
                    kind="water_splash",
                    pos=fs.cast_target.copy(),
                    normal=Vec3(0.0, 1.0, 0.0),
                    vel=Vec3(0.0, 2.0, 0.0),
                    intensity=0.65,
                    material="water",
                    color_hex="#93C5FD",
                    radius=0.5,
                ),
            )
        return

    # 착수 후 수면 파도 동기화 및 스프링-감쇠 찌 움직임
    if not _is_finite_vec3(fs.cast_target) or fs.cast_target is None:
        fs.cast_target = fs.bobber_pos.copy()
    anchor = fs.cast_target
    play_t = float(sim.play_seconds) if _is_finite_real(getattr(sim, "play_seconds", 0.0)) else 0.0
    wave_h, _, _ = sample_water_wave(anchor.x, anchor.z, play_t)
    target_dip = -0.14 if fs.phase == "bite" else 0.0
    accel_y = -_FISHING_SPRING_K * (fs.bobber_dip - target_dip) - _FISHING_SPRING_DAMP * fs.bobber_vel_y
    fs.bobber_vel_y = clamp(fs.bobber_vel_y + accel_y * safe_dt, -8.0, 8.0)
    fs.bobber_dip = clamp(fs.bobber_dip + fs.bobber_vel_y * safe_dt, -0.45, 0.25)
    fs.bobber_pos = Vec3(anchor.x, anchor.y + wave_h + fs.bobber_dip, anchor.z)
    if fs.phase == "bite":
        fs.line_tension = clamp(0.85 + 0.15 * min(1.0, abs(fs.bobber_dip) / 0.25), 0.85, 1.0)
    else:
        fs.line_tension = clamp(0.12 + abs(fs.bobber_dip) * 0.8, 0.10, 0.45)
