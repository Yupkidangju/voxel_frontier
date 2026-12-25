"""Tier 3 교차 기능 조합(Pairwise) 검증 스위트 (10개 시나리오).

TEST_INFRA.md §5.3의 복합 시스템 상호작용을 실제 SimulationEngine 위에서 검증한다.
"""

from __future__ import annotations

import pytest

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import BlockId, InputState, ItemStack, Vec3
from voxel_frontier.data.catalog import BLOCKS, RECIPE_MAP, UPGRADE_COSTS
from voxel_frontier.game.combat import compute_mine_time
from voxel_frontier.game.entities import CropState

from .conftest import (
    SEED_4242_LANDMARK_CHUNKS,
    SEED_4242_SPAWN_Y,
    SEED_4242_WATER_SURFACE_ALT,
    clear_inventory,
    find_events,
    find_slot,
    give_items,
    make_sim,
    put_structure,
    snapshot_roundtrip,
    step_sim,
)


def test_t3_biome_landmark_and_native_boss_bonus() -> None:
    """바이옴별 유적 전리품 차이와 고유 바이옴 보스 소환 보너스를 함께 검증한다."""
    sim_m = make_sim(slot_id="t3_m")
    sim_f = make_sim(slot_id="t3_f")
    (mcx, mcz), _ = SEED_4242_LANDMARK_CHUNKS["meadow_river"]
    (fcx, fcz), (fx, fz) = SEED_4242_LANDMARK_CHUNKS["forest"]
    m_key = f"loot_{mcx}_{mcz}" if f"loot_{mcx}_{mcz}" in sim_m.chests else f"loot_{mcx},{mcz}"
    f_key = f"loot_{fcx}_{fcz}" if f"loot_{fcx}_{fcz}" in sim_f.chests else f"loot_{fcx},{fcz}"
    assert m_key in sim_m.chests and f_key in sim_f.chests
    m_loot = {s.item_id for s in sim_m.chests[m_key] if s}
    f_loot = {s.item_id for s in sim_m.chests[f_key] if s}
    assert m_loot != f_loot

    fsy = sim_f.world.get_surface_y(fx, fz)
    sim_f.player.pos = Vec3(float(fx) + 0.5, float(fsy) + 0.2, float(fz) + 0.5)
    evs_m: list = []
    evs_f: list = []
    bm = sim_m.summon_boss("forest_guardian", evs_m)
    bf = sim_f.summon_boss("forest_guardian", evs_f)
    assert bm is not None and bf is not None
    assert (
        bf.hp != bm.hp
        or sim_f.player.buff_attack_mult != sim_m.player.buff_attack_mult
        or [e.payload.get("text") for e in find_events(evs_f, EventKind.TOAST.value)]
        != [e.payload.get("text") for e in find_events(evs_m, EventKind.TOAST.value)]
    )


def test_t3_trophy_nondrop_death_pedestals_and_champion() -> None:
    """트로피 사망 비드랍 보호 → 제단 3종 제작·배치 → 챔피온 오라 활성화를 연결 검증한다."""
    sim = make_sim()
    clear_inventory(sim)
    give_items(
        sim,
        {
            "forest_trophy": 2,
            "mountain_trophy": 2,
            "crystal_trophy": 2,
            "planks": 20,
            "cobblestone": 20,
            "wood_log": 10,
            "crystal_shard": 20,
            "iron_ingot": 10,
        },
    )
    sim._handle_player_death([])
    assert sim.inventory.count_item("forest_trophy") == 2
    assert sim.inventory.count_item("mountain_trophy") == 2
    assert sim.inventory.count_item("crystal_trophy") == 2
    sim.respawn_player()

    put_structure(sim, "workbench", 1, SEED_4242_SPAWN_Y, 0)
    for pid in ("forest_pedestal", "mountain_pedestal", "crystal_pedestal"):
        rec = next(r for r in RECIPE_MAP.values() if r.output_item == pid)
        assert sim.craft_item(rec.recipe_id).ok is True

    sy = SEED_4242_SPAWN_Y
    for i, pid in enumerate(("forest_pedestal", "mountain_pedestal", "crystal_pedestal")):
        slot = find_slot(sim, pid)
        assert slot is not None
        if slot[0] == "backpack":
            sim.inventory.swap_or_equip("backpack", slot[1], "hotbar", i)
            sim.select_hotbar(i)
        else:
            sim.select_hotbar(slot[1])
        sim.player.build_mode = True
        sim.step(0.05, InputState(secondary_pressed=True, place_block=(2 + i, sy, 2)))
    assert sim.trophy_buff_summary()["champion"] > 0.0


def test_t3_copper_gear_mining_speed_and_upgrade_chain() -> None:
    """구리 곡괭이/갑옷 제작 → 채굴 속도 향상 → 강화 +0→+2 비용 차감 및 스탯 상승을 검증한다."""
    sim = make_sim()
    clear_inventory(sim)
    put_structure(sim, "workbench", 1, SEED_4242_SPAWN_Y, 0)
    give_items(sim, {"copper_ingot": 15, "iron_ingot": 4, "wood_stick": 4, "fiber": 2})
    p_rec = next(r for r in RECIPE_MAP.values() if r.output_item == "copper_pickaxe")
    a_rec = next(r for r in RECIPE_MAP.values() if r.output_item == "copper_armor")
    assert sim.craft_item(p_rec.recipe_id).ok is True
    assert sim.craft_item(a_rec.recipe_id).ok is True

    ps = find_slot(sim, "copper_pickaxe")
    aslot = find_slot(sim, "copper_armor")
    assert ps is not None and aslot is not None
    sim.inventory.swap_or_equip(ps[0], ps[1])
    sim.inventory.swap_or_equip(aslot[0], aslot[1])

    tp_cu, _ = sim.effective_tool()
    assert compute_mine_time(1.4, tp_cu, 2.5) < compute_mine_time(1.4, 1.6, 2.5)
    def0 = sim.effective_armor_defense()
    cu0 = sim.inventory.count_item("copper_ingot")
    fe0 = sim.inventory.count_item("iron_ingot")
    assert sim.upgrade_gear("armor").ok is True
    assert sim.upgrade_gear("armor").ok is True
    assert sim.effective_armor_defense() == def0 + 8
    exp_cu = sum(q for iid, q in UPGRADE_COSTS[0] if iid == "copper_ingot")
    exp_fe = sum(q for iid, q in UPGRADE_COSTS[1] if iid == "iron_ingot")
    assert cu0 - sim.inventory.count_item("copper_ingot") == exp_cu
    assert fe0 - sim.inventory.count_item("iron_ingot") == exp_fe


def test_t3_station_interact_tab_and_craft_availability() -> None:
    """4종 스테이션의 nearest_interactable().station_tab이 레시피 카테고리/가능 여부와 일치한다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    cases = [
        ("workbench", "gear", "craft_stone_sword"),
        ("furnace", "smelt", "smelt_iron"),
        ("cooking_pot", "cook", "cook_bread"),
        ("alchemy_bench", "alchemy", "brew_hp_potion"),
    ]
    for stype, expected_tab, rec_id in cases:
        sim.structures.clear()
        put_structure(sim, stype, 1, sy, 0)
        prompt = sim.nearest_interactable()
        assert prompt is not None and prompt.target_kind == "station"
        assert prompt.station_tab == expected_tab
        av = sim.craft_availability(RECIPE_MAP[rec_id])
        assert av.missing_station is None


def test_t3_raid_structure_hp_turret_los_dawn_retreat_and_reload() -> None:
    """야간 습격 중 구조물 피해·포탑 LOS 고정 18 피해·재로드 연속성·새벽 퇴각을 통합 검증한다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    wall = put_structure(sim, "wood_wall", 2, sy, 0)
    # 포탑을 (3, sy, 3)에 배치해 wall(2, sy, 0)에 가리지 않는 개방 시야(LOS) 확보
    put_structure(sim, "arrow_turret", 3, sy, 3)
    sim.monsters.clear()
    sim.clock.time_of_day = 0.649
    evs_start = step_sim(sim, 1.0)
    assert find_events(evs_start, EventKind.RAID_START.value)
    assert sim.clock.raid_active is True

    sim.monsters.clear()
    golem = sim._spawn_monster("rock_golem", 3, 0, is_raider=True)
    assert golem is not None
    golem.pos = Vec3(3.2, float(sy) + 0.05, 0.5)
    hp_g0 = golem.hp
    combat_evs = step_sim(sim, 1.5)
    shots = find_events(combat_evs, EventKind.TURRET_SHOT.value)
    assert shots, "개방 시야 포탑이 습격 골렘을 사격하지 않음"
    assert hp_g0 - golem.hp == 18 * len(shots)
    assert wall.hp < wall.max_hp
    assert find_events(combat_evs, EventKind.STRUCTURE_DAMAGED.value)

    rt = snapshot_roundtrip(sim)
    assert rt.clock.raid_active is True
    assert rt.clock.raid_spawned_today is True
    rt.clock.time_of_day = 0.899
    evs_dawn = step_sim(rt, 1.0)
    assert not find_events(evs_dawn, EventKind.RAID_START.value)
    assert all(not m.is_raider for m in rt.monsters)


def test_t3_lifestyle_cooking_alchemy_buffs_and_boss_damage() -> None:
    """농사/낚시 → 요리/연금 → 독립 버프 타이머 → 보스 공격 피해 증가 연계를 검증한다."""
    sim = make_sim()
    wx, wy, wz = SEED_4242_WATER_SURFACE_ALT
    sim.crops[(wx + 1, wy + 1, wz)] = CropState("wheat", wx + 1, wy + 1, wz, growth=100.0, stage=3)
    sim.player.pos = Vec3(float(wx) + 1.5, float(wy) + 1.1, float(wz) + 0.5)
    sim.interact_nearest()
    give_items(sim, {"raw_fish": 1, "raw_meat": 2, "wheat": 2, "slime_gel": 2, "crystal_shard": 3, "fiber": 3})
    sy = int(round(sim.player.pos.y))
    put_structure(sim, "cooking_pot", int(sim.player.pos.x) + 1, sy, int(sim.player.pos.z))
    put_structure(sim, "alchemy_bench", int(sim.player.pos.x) - 1, sy, int(sim.player.pos.z))
    assert sim.craft_item("cook_hearty_stew").ok is True
    assert sim.craft_item("brew_power_elixir").ok is True
    assert sim.craft_item("brew_stamina_potion").ok is True

    eslot = find_slot(sim, "power_elixir")
    sslot = find_slot(sim, "stamina_potion")
    assert eslot and sslot
    sim.inventory.swap_or_equip(eslot[0], eslot[1], "hotbar", 0)
    sim.inventory.swap_or_equip(sslot[0], sslot[1], "hotbar", 1)
    sim.select_hotbar(0)
    sim.step(0.05, InputState(secondary_pressed=True))
    sim.select_hotbar(1)
    sim.step(0.05, InputState(secondary_pressed=True))
    assert sim.player.buff_attack_timer > 30.0
    assert sim.player.buff_speed_timer <= 15.1
    boss = sim.summon_boss("forest_guardian", [])
    assert boss is not None and sim.player.buff_attack_mult == pytest.approx(1.35)
    # 버프 적용 타격 vs 버프 해제 타격의 실제 보스 피해 증가 비교
    sim.player.stamina = sim.player.max_stamina
    boss.pos = Vec3(sim.player.pos.x + 1.5, sim.player.pos.y, sim.player.pos.z)
    hp_b0 = boss.hp
    sim.step(0.05, InputState(primary_pressed=True, aim_dir_x=1.0, aim_dir_z=0.0))
    dmg_buffed = hp_b0 - boss.hp

    sim.player.buff_timer = 0.0
    sim.player.buff_attack_mult = 1.0
    step_sim(sim, 1.0)
    boss.pos = Vec3(sim.player.pos.x + 1.5, sim.player.pos.y, sim.player.pos.z)
    hp_b1 = boss.hp
    sim.step(0.05, InputState(primary_pressed=True, aim_dir_x=1.0, aim_dir_z=0.0))
    dmg_unbuffed = hp_b1 - boss.hp
    assert dmg_buffed > dmg_unbuffed > 0


def test_t3_vehicle_waypoint_teleport_dismount_and_reclaim() -> None:
    """탈것 탑승 중 웨이포인트 순간이동 시 자동 하차되고, 복귀 후 안전 회수된다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    put_structure(sim, "rail_track", 1, sy, 0)
    wp = put_structure(sim, "waypoint_obelisk", 15, sy, 0, activated=True)
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("minecart", 1)
    sim.select_hotbar(0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(1, sy, 0)))
    vid = next(iter(sim.vehicles))
    sim.interact_nearest()
    assert sim.player.riding_vehicle_id == vid
    res, _ = sim.teleport_to_waypoint(wp.struct_id)
    assert res.ok is True
    assert sim.player.riding_vehicle_id is None
    # 수레 위치로 복귀한 뒤 회수 검증
    sim.player.pos = Vec3(1.5, float(sy) + 0.05, 0.5)
    assert sim.reclaim_vehicle(vid).ok is True
    assert sim.inventory.count_item("minecart") == 1


def test_t3_milestones_progress_across_phase_loops() -> None:
    """작업대 배치, 제작, 제련 등 복합 액션이 마일스톤 진행률을 갱신하고 보상을 1회 지급한다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    xp0 = sim.player.xp
    put_structure(sim, "workbench", 1, sy, 0)
    put_structure(sim, "furnace", -1, sy, 0)
    give_items(sim, {"iron_ore": 3, "coal": 3, "wood_log": 4})
    assert sim.craft_item("craft_planks").ok is True
    assert sim.craft_item("smelt_iron", count=3).ok is True
    sim.inventory.hotbar[0] = ItemStack("campfire", 1)
    sim.select_hotbar(0)
    sim.player.build_mode = True
    evs = sim.step(0.05, InputState(secondary_pressed=True, place_block=(2, sy, 0)))
    evs += step_sim(sim, 0.2)
    completed_ids = {m.milestone_id for m in sim.milestone_progress() if m.completed}
    assert {"base_camp", "metal_age"}.issubset(completed_ids)
    ms_evs = find_events(evs, EventKind.MILESTONE_COMPLETED.value)
    assert ms_evs, "마일스톤 달성 시 MILESTONE_COMPLETED 이벤트가 발행되어야 함"
    assert sim.player.xp > xp0
    assert sim.inventory.count_item("berry") >= 6
    assert sim.inventory.count_item("coal") >= 6


def test_t3_chest_deposit_all_teardown_and_campfire_anchor_fallback() -> None:
    """일괄 보관 후 상자 파괴 시 내용물 드랍 및 active_chest_id 해제, 모닥불 파괴 시 앵커 복귀를 확인한다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    chest = put_structure(sim, "chest", 1, sy, 0)
    cf = put_structure(sim, "campfire", 2, sy, 0, activated=True)
    sim.player.respawn_anchor = Vec3(cf.x + 0.5, float(cf.y) + 0.2, cf.z + 0.5)
    sim.active_chest_id = chest.struct_id
    clear_inventory(sim)
    sim.inventory.backpack[0] = ItemStack("iron_ingot", 5)
    assert sim.deposit_all_to_chest(chest.struct_id).ok is True

    sim._mine_block(2.0, (1, sy, 0), 3.0, "tool_pickaxe", [])
    assert sim.active_chest_id is None
    assert any(d.item_id == "iron_ingot" and d.quantity == 5 for d in sim.drops)

    sim._mine_block(2.0, (2, sy, 0), 3.0, "tool_pickaxe", [])
    assert abs(sim.player.respawn_anchor.x - 0.5) < 0.2


def test_t3_conservation_and_can_place_matches_execution() -> None:
    """BRIDGE_PLANK 제작→설치→파괴 순환이 무수익이며 can_place_active_at이 실제 배치와 일치한다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("planks", 2)
    assert sim.craft_item("craft_bridge").ok is True
    assert sim.inventory.count_item("bridge_plank") == 4
    sim.select_hotbar(0)
    sim.player.build_mode = True
    pos = (2, sy, 0)
    assert sim.can_place_active_at(pos) is True
    sim.step(0.05, InputState(secondary_pressed=True, place_block=pos))
    assert sim.world.get_block(*pos) == BlockId.BRIDGE_PLANK
    assert sim.can_place_active_at(pos) is False
    assert BLOCKS[BlockId.BRIDGE_PLANK].drop_item == "bridge_plank"
    assert BLOCKS[BlockId.BRIDGE_PLANK].drop_qty == 1
