"""생존·음식 버프 타이머·농사·작물 정리·낚시 도메인 모듈.

Spec: spec.md §10, PROJECT.md §3 #12
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.types import BlockId, DayPhase, Vec3, WORLD_HEIGHT
from voxel_frontier.data.catalog import ITEMS, tr
from voxel_frontier.game.entities import CropState

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import SimulationEngine


_STARVATION_WARN_INTERVAL: float = 15.0


def _is_finite_real(v: object) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError, OverflowError):
        return False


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
    p = sim.player
    max_hp = sim.effective_max_hp()
    stam_regen = 24.0 if p.hunger >= 30.0 else 12.0
    if p.dash_timer <= 0.0:
        p.stamina = min(p.max_stamina, p.stamina + stam_regen * dt)

    drain = 0.22 + (0.08 if p.dash_timer > 0.0 else 0.0)
    p.hunger = max(0.0, p.hunger - drain * dt)

    if p.hunger >= 60.0 and p.out_of_combat_timer >= 5.0 and p.hp < max_hp:
        p.hp = min(max_hp, p.hp + 1.0 * dt)
    elif p.hunger <= 0.0:
        if p.hp > 5.0:
            p.hp = max(5.0, p.hp - 1.5 * dt)
        sim._starvation_warn_cd = max(0.0, sim._starvation_warn_cd - dt)
        if sim._starvation_warn_cd <= 0.0:
            events.append(make_event(EventKind.STARVATION_WARNING, hp=round(p.hp, 1)))
            sim._starvation_warn_cd = _STARVATION_WARN_INTERVAL

    if p.hunger > 10.0:
        sim._starvation_warn_cd = 0.0

    # 모닥불 근처 온기 회복 (제단 보너스 포함 최대 체력 상한)
    if sim.near_station("campfire") and p.hp < max_hp:
        p.hp = min(max_hp, p.hp + 2.2 * dt)


def consume_active_food(sim: SimulationEngine, events: list[GameEvent]) -> bool:
    """활성 핫바의 음식 또는 물약을 소비하고 독립 버프 및 CONSUME 이벤트를 발행한다."""
    p = sim.player
    active = sim.active_item_stack()
    if not active:
        return False
    idef = ITEMS.get(active.item_id)
    if not idef or idef.kind not in ("food", "potion"):
        return False
    if not sim.inventory.consume_slot("hotbar", p.active_hotbar, 1):
        return False

    max_hp = sim.effective_max_hp()
    p.hunger = min(p.max_hunger, p.hunger + idef.hunger_restore)
    p.hp = min(max_hp, p.hp + idef.hp_restore)
    p.stamina = min(p.max_stamina, p.stamina + idef.stamina_restore)
    if idef.buff_duration > 0.0:
        p.buff_attack_mult, p.buff_attack_timer = apply_timed_buff(
            p.buff_attack_mult, p.buff_attack_timer, idef.buff_attack_mult, idef.buff_duration
        )
        p.buff_speed_mult, p.buff_speed_timer = apply_timed_buff(
            p.buff_speed_mult, p.buff_speed_timer, idef.buff_speed_mult, idef.buff_duration
        )

    events.append(make_event(EventKind.CONSUME, item_id=idef.item_id, qty=1, kind=idef.kind))
    if idef.hunger_restore > 0:
        suffix = tr("label.food_hunger_suffix", val=int(idef.hunger_restore))
    elif idef.hp_restore > 0:
        suffix = tr("label.food_hp_suffix", val=int(idef.hp_restore))
    elif idef.stamina_restore > 0:
        suffix = f" (스태미나 +{int(idef.stamina_restore)})"
    else:
        suffix = tr("label.food_use_suffix")
    events.append(make_event(EventKind.TOAST, text=f"{tr(idef.name_key)}{suffix}"))
    return True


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
    """비어 있는 농지 또는 farmland_plot에 밀 씨앗을 심고 성공 여부를 반환한다."""
    if target_pos is None or not sim._in_reach(target_pos):
        events.append(make_event(EventKind.TOAST, text=tr("toast.out_of_range")))
        return False
    cpos = resolve_crop_plant_pos(sim, target_pos)
    if cpos is None or cpos in sim.crops:
        return False
    if not sim.inventory.consume_slot("hotbar", sim.player.active_hotbar, 1):
        return False
    cx, cy, cz = cpos
    sim.crops[cpos] = CropState(crop_id="wheat", x=cx, y=cy, z=cz, growth=0.0, stage=0)
    events.append(make_event(EventKind.BLOCK_PLACED, x=cx, y=cy, z=cz, crop="wheat"))
    events.append(make_event(EventKind.TOAST, text=tr("toast.planted")))
    return True


def harvest_crop(sim: SimulationEngine, cpos: tuple[int, int, int], events: list[GameEvent]) -> bool:
    """다 자란 작물을 수확하고 수확 카운터를 증가시킨다."""
    crop = sim.crops.pop(cpos, None)
    if crop is None:
        return False
    sim.player.crops_harvested += 1
    dpos = Vec3(cpos[0] + 0.5, cpos[1] + 0.35, cpos[2] + 0.5)
    sim.spawn_drop("wheat", 2, dpos)
    sim.spawn_drop("wheat_seed", 2, dpos)
    events.append(make_event(EventKind.CROP_HARVEST, x=cpos[0], y=cpos[1], z=cpos[2], qty=2))
    events.append(make_event(EventKind.TOAST, text=tr("toast.harvested", qty=2)))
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
    dpos = Vec3(cpos[0] + 0.5, cpos[1] + 0.35, cpos[2] + 0.5)
    if crop.stage >= 3:
        sim.spawn_drop("wheat", 2, dpos)
        sim.spawn_drop("wheat_seed", 2, dpos)
    else:
        sim.spawn_drop("wheat_seed", 1, dpos)


def is_crop_hydrated(sim: SimulationEngine, x: int, y: int, z: int) -> bool:
    """작물 반경 4칸 이내에 물 블록이 존재하는지 검사한다."""
    for dz in range(-4, 5):
        for dx in range(-4, 5):
            for dy in (-1, 0, -2):
                if sim.world.is_water(x + dx, y + dy, z + dz):
                    return True
    return False


def update_crops(sim: SimulationEngine, dt: float) -> None:
    """작물 성장도 및 단계(성장 100.0에서 stage=3 보장)를 갱신한다."""
    day_mult = 1.2 if sim.clock.phase == DayPhase.DAY else 1.0
    for crop in sim.crops.values():
        if crop.growth >= 100.0:
            crop.stage = 3
            continue
        rate = 3.2 if is_crop_hydrated(sim, crop.x, crop.y, crop.z) else 1.4
        crop.growth = min(100.0, crop.growth + rate * day_mult * dt)
        crop.stage = 3 if crop.growth >= 100.0 else min(3, int(crop.growth // 33.4))


def find_nearby_water(sim: SimulationEngine, max_dist: float = 6.5) -> Vec3 | None:
    """플레이어 주변에서 가장 가까운 물 타일 중심 좌표를 찾는다."""
    p = sim.player.pos
    px, py, pz = int(math.floor(p.x)), int(math.floor(p.y)), int(math.floor(p.z))
    best: Vec3 | None = None
    best_d = max_dist + 0.01
    r = int(math.ceil(max_dist))
    for dz in range(-r, r + 1):
        for dx in range(-r, r + 1):
            for dy in (-2, -1, 0, -3):
                if sim.world.is_water(px + dx, py + dy, pz + dz):
                    d = math.hypot(dx, dz)
                    if d < best_d:
                        best_d = d
                        best = Vec3(px + dx + 0.5, float(py + dy) + 0.9, pz + dz + 0.5)
    return best


def handle_fishing_action(sim: SimulationEngine, events: list[GameEvent]) -> None:
    """낚싯대 던지기·챔질·취소 상태를 처리한다."""
    fs = sim.fishing
    if not fs.active:
        water_pos = find_nearby_water(sim, 6.5)
        if water_pos is None:
            events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_need_water")))
            return
        fs.active = True
        fs.phase = "waiting"
        fs.bobber_pos = water_pos
        fs.wait_timer = sim.rng.uniform(2.8, 5.5)
        fs.bite_timer = 0.0
        events.append(make_event(EventKind.FISHING_CAST, pos=water_pos.to_list()))
        events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_wait")))
        return

    if fs.phase == "bite":
        fs.active = False
        fs.phase = "idle"
        bpos = fs.bobber_pos.to_list() if fs.bobber_pos else sim.player.pos.to_list()
        fs.bobber_pos = None
        sim.player.fish_caught += 1
        left = sim.inventory.add_item("raw_fish", 1)
        if left > 0:
            sim.spawn_drop("raw_fish", left, sim.player.pos.copy())
        if sim.rng.random() <= 0.20:
            bonus = "crystal_shard" if sim.rng.random() < 0.35 else "wheat_seed"
            bonus_left = sim.inventory.add_item(bonus, 1)
            if bonus_left > 0:
                sim.spawn_drop(bonus, bonus_left, sim.player.pos.copy())
        sim.grant_xp(12, events)
        events.append(make_event(EventKind.FISHING_CATCH, pos=bpos, item_id="raw_fish"))
        events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_catch")))
    else:
        fs.active = False
        fs.phase = "idle"
        fs.bobber_pos = None
        events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_miss")))


def update_fishing(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """낚시 대기·입질 타이머와 거리 이탈 취소를 갱신한다."""
    fs = sim.fishing
    if not fs.active or fs.bobber_pos is None:
        return
    dist = math.hypot(sim.player.pos.x - fs.bobber_pos.x, sim.player.pos.z - fs.bobber_pos.z)
    if not (dist <= 6.8):
        fs.active = False
        fs.phase = "idle"
        fs.bobber_pos = None
        return
    if fs.phase == "waiting":
        fs.wait_timer -= dt
        if fs.wait_timer <= 0.0:
            fs.phase = "bite"
            fs.bite_timer = 2.6
            events.append(make_event(EventKind.FISHING_BITE, pos=fs.bobber_pos.to_list()))
            events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_bite")))
    elif fs.phase == "bite":
        fs.bite_timer -= dt
        if fs.bite_timer <= 0.0:
            fs.active = False
            fs.phase = "idle"
            fs.bobber_pos = None
            events.append(make_event(EventKind.TOAST, text=tr("toast.fishing_miss")))
