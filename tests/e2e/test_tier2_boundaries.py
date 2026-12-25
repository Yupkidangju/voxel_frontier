"""Tier 2 경계값·예외·코너 케이스 검증 스위트 (8개 영역 × 5~6개 = 44개).

TEST_INFRA.md §5.2 및 PROJECT.md §5 계약을 엄격히 검증한다.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import pytest

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.math_utils import floor_div_mod
from voxel_frontier.core.types import (
    CURRENT_SCHEMA_VERSION,
    BlockId,
    GameMode,
    InputState,
    ItemStack,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import ITEMS, RECIPE_MAP, tr
from voxel_frontier.game.day_night import DayNightClock
from voxel_frontier.game.entities import CropState
from voxel_frontier.game.inventory import InventoryState
from voxel_frontier.game.save_store import SaveStore, WorldSnapshot
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.physics import raycast_voxel

from .conftest import (
    DEFAULT_SEED,
    SEED_4242_SPAWN_Y,
    SEED_4242_WATER_SURFACE_ALT,
    clear_inventory,
    fill_inventory_with,
    find_events,
    give_items,
    make_meta,
    make_sim,
    put_structure,
    snapshot_roundtrip,
    step_sim,
)


# ---------------- 1. 월드 / 좌표 경계 (5) ----------------


def test_t2_negative_chunk_coords_delta_roundtrip() -> None:
    """음수 청크 좌표((-3, -3), (-13, -14))의 floor_div_mod 및 델타 왕복을 검증한다."""
    wm = WorldMap(DEFAULT_SEED)
    for wx, wy, wz in ((-40, 12, -40), (-200, 15, -216)):
        cx, lx = floor_div_mod(wx, 16)
        cz, lz = floor_div_mod(wz, 16)
        assert 0 <= lx < 16 and 0 <= lz < 16
        assert cx * 16 + lx == wx and cz * 16 + lz == wz
        wm.set_block(wx, wy, wz, BlockId.PLANKS, record_delta=True)
    deltas = wm.export_deltas()
    wm2 = WorldMap(DEFAULT_SEED, deltas=deltas)
    assert wm2.get_block(-40, 12, -40) == BlockId.PLANKS
    assert wm2.get_block(-200, 15, -216) == BlockId.PLANKS


def test_t2_bedrock_y0_indestructible() -> None:
    """y=0 기반암은 set_block 및 채굴로 파괴할 수 없다."""
    sim = make_sim()
    orig = sim.world.get_block(0, 0, 0)
    sim.world.set_block(0, 0, 0, BlockId.AIR, record_delta=True)
    assert sim.world.get_block(0, 0, 0) == orig
    events: list = []
    sim._mine_block(10.0, (0, 0, 0), 9.0, "tool_pickaxe", events)
    assert sim.world.get_block(0, 0, 0) == orig


def test_t2_height_y1_and_y46_placeable() -> None:
    """유효 최소·최대 건축 높이(y=1, y=46)에 블록을 배치할 수 있다."""
    wm = WorldMap(DEFAULT_SEED)
    wm.set_block(0, 1, 0, BlockId.PLANKS, record_delta=True)
    wm.set_block(0, 46, 0, BlockId.PLANKS, record_delta=True)
    assert wm.get_block(0, 1, 0) == BlockId.PLANKS
    assert wm.get_block(0, 46, 0) == BlockId.PLANKS


def test_t2_height_out_of_bounds_rejected() -> None:
    """y=-1, y=47, y=48 경계 밖 조회와 변경은 안전하게 무시된다."""
    wm = WorldMap(DEFAULT_SEED)
    assert wm.get_block(0, -1, 0) == BlockId.SLATE_STONE
    assert wm.get_block(0, 48, 0) == BlockId.AIR
    wm.set_block(0, -1, 0, BlockId.PLANKS, record_delta=True)
    wm.set_block(0, 48, 0, BlockId.PLANKS, record_delta=True)
    assert wm.get_block(0, -1, 0) == BlockId.SLATE_STONE
    assert wm.get_block(0, 48, 0) == BlockId.AIR


def test_t2_y47_ceiling_blocked_by_placement() -> None:
    """y=47 천장 높이는 건축 불가로 처리된다."""
    sim = make_sim()
    sim.player.pos = Vec3(0.5, 44.0, 0.5)
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("planks", 2)
    sim.select_hotbar(0)
    sim.player.build_mode = True
    assert sim.can_place_active_at((1, 47, 0)) is False
    sim.step(0.05, InputState(secondary_pressed=True, place_block=(1, 47, 0)))
    assert sim.world.get_block(1, 47, 0) == BlockId.AIR


# ---------------- 2. 물리 / 채굴 / 건축 경계 (6) ----------------


def test_t2_mining_out_of_reach_cancels_stale_state() -> None:
    """채굴 도중 대상이 사거리 밖으로 벗어나면 mining_target/progress/needed가 초기화된다."""
    sim = make_sim()
    sim.select_hotbar(1)  # wood_pickaxe
    bpos = (2, SEED_4242_SPAWN_Y, 0)
    sim.world.set_block(*bpos, BlockId.STONE, record_delta=False)
    sim.step(0.05, InputState(primary_held=True, target_block=bpos))
    assert sim.player.mining_target == bpos
    assert sim.player.mining_progress > 0.0
    sim.step(0.05, InputState(primary_held=True, target_block=(30, SEED_4242_SPAWN_Y, 0)))
    assert sim.player.mining_target is None
    assert sim.player.mining_progress == 0.0
    assert sim.player.mining_needed == 0.0


def test_t2_mining_release_resets_progress() -> None:
    """좌클릭을 떼면 채굴 진행 상태와 mining_needed가 모두 0으로 초기화된다."""
    sim = make_sim()
    sim.select_hotbar(1)
    bpos = (2, SEED_4242_SPAWN_Y, 0)
    sim.world.set_block(*bpos, BlockId.STONE, record_delta=False)
    sim.step(0.05, InputState(primary_held=True, target_block=bpos))
    assert sim.player.mining_needed > 0.0
    sim.step(0.05, InputState(primary_held=False, target_block=bpos))
    assert sim.player.mining_target is None
    assert sim.player.mining_progress == 0.0
    assert sim.player.mining_needed == 0.0


def test_t2_can_place_active_at_rejects_invalid_cases() -> None:
    """비배치 아이템, 플레이어 겹침, 원거리, y 범위 밖은 can_place_active_at이 거부한다."""
    sim = make_sim()
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("berry", 3)
    sim.select_hotbar(0)
    assert sim.can_place_active_at((2, SEED_4242_SPAWN_Y, 0)) is False
    sim.inventory.hotbar[0] = ItemStack("planks", 3)
    assert sim.can_place_active_at((0, SEED_4242_SPAWN_Y, 0)) is False
    assert sim.can_place_active_at((40, SEED_4242_SPAWN_Y, 0)) is False
    assert sim.can_place_active_at((2, 0, 0)) is False
    assert sim.can_place_active_at((2, 47, 0)) is False


def test_t2_vehicle_surface_requirements() -> None:
    """minecart는 레일 위에서만, rowboat는 수면 위에서만 배치된다."""
    sim = make_sim()
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("minecart", 1)
    sim.inventory.hotbar[1] = ItemStack("rowboat", 1)
    sim.select_hotbar(0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(2, SEED_4242_SPAWN_Y, 0)))
    assert len(sim.vehicles) == 0 and sim.inventory.count_item("minecart") == 1
    sim.select_hotbar(1)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(2, SEED_4242_SPAWN_Y, 0)))
    assert len(sim.vehicles) == 0 and sim.inventory.count_item("rowboat") == 1


def test_t2_wood_door_collision_toggles() -> None:
    """닫힌 나무 문은 고체 충돌을 막고 열린 나무 문은 통과를 허용한다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    door = put_structure(sim, "wood_door", 2, sy, 0, is_open=False)
    assert (2, sy, 0) in sim._blocked_structure_cells()
    res, _ = sim.interact_nearest()
    assert res.ok is True and door.is_open is True
    assert (2, sy, 0) not in sim._blocked_structure_cells()


def test_t2_raycast_max_dist_miss_returns_none() -> None:
    """최대 사거리 안에 고체 블록이 없으면 raycast_voxel은 None을 반환한다."""
    wm = WorldMap(DEFAULT_SEED)
    hit = raycast_voxel(Vec3(0.5, 40.0, 0.5), Vec3(1.0, 0.0, 0.0), 4.0, wm)
    assert hit is None


# ---------------- 3. 전투 / 스킬 / 보스 경계 (6) ----------------


def test_t2_zero_stamina_dash_blocked() -> None:
    """스태미나가 부족하면 대시가 발동하지 않고 안내 토스트만 발행된다."""
    sim = make_sim()
    sim.player.stamina = 0.0
    evs = sim.step(0.05, InputState(dash_pressed=True, move_forward=1.0))
    assert not find_events(evs, EventKind.DASH.value)
    assert any(e.payload.get("text") == tr("toast.no_stamina") for e in find_events(evs, EventKind.TOAST.value))


def test_t2_zero_stamina_skill_blocked() -> None:
    """스태미나가 부족하면 스킬이 발동하지 않는다."""
    sim = make_sim()
    sim.player.stamina = 0.0
    evs = sim.step(0.05, InputState(skill_1_pressed=True))
    assert not find_events(evs, EventKind.SKILL_CAST.value)
    assert any(e.payload.get("text") == tr("toast.no_stamina") for e in find_events(evs, EventKind.TOAST.value))


def test_t2_zero_stamina_heavy_attack_blocked() -> None:
    """스태미나가 부족하면 강공격이 발동하지 않는다."""
    sim = make_sim()
    sim.select_hotbar(0)
    sim.player.stamina = 0.0
    evs = sim.step(0.05, InputState(secondary_pressed=True))
    assert not find_events(evs, EventKind.ATTACK_SWING.value)
    assert any(e.payload.get("text") == tr("toast.no_stamina") for e in find_events(evs, EventKind.TOAST.value))


def test_t2_skill_cooldown_blocks_recast() -> None:
    """스킬 쿨다운 중 재시전은 차단되고 토스트가 출력된다."""
    sim = make_sim()
    evs1 = sim.step(0.05, InputState(skill_1_pressed=True))
    assert find_events(evs1, EventKind.SKILL_CAST.value)
    sim.player.stamina = sim.player.max_stamina
    evs2 = sim.step(0.05, InputState(skill_1_pressed=True))
    assert not find_events(evs2, EventKind.SKILL_CAST.value)
    assert any(e.payload.get("text") == tr("toast.skill_cd") for e in find_events(evs2, EventKind.TOAST.value))


def test_t2_duplicate_boss_summon_blocked() -> None:
    """이미 활성 보스가 있을 때 소환 아이템을 사용하면 중복 소환을 차단하고 아이템을 소모하지 않는다."""
    sim = make_sim()
    sim.monsters.clear()
    sim.summon_boss("forest_guardian", [])
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("mountain_core", 1)
    sim.select_hotbar(0)
    evs = sim.step(0.05, InputState(secondary_pressed=True))
    assert len(sim.monsters) == 1
    assert sim.inventory.count_item("mountain_core") == 1
    assert any(e.payload.get("text") == tr("toast.boss_already_active") for e in find_events(evs, EventKind.TOAST.value))


def test_t2_starvation_hp_floor_and_warning_event() -> None:
    """허기 0 상태에서 아사 피해가 HP 5.0 하한을 유지하며 starvation_warning 이벤트를 낸다."""
    sim = make_sim()
    sim.player.hunger = 0.0
    sim.player.hp = 6.0
    evs = step_sim(sim, 3.0)
    assert sim.player.hp == pytest.approx(5.0)
    assert find_events(evs, EventKind.STARVATION_WARNING.value)


# ---------------- 4. 제작 / 인벤토리 / 강화 / 전리품 경계 (6) ----------------


def test_t2_empty_inventory_safe_noops() -> None:
    """빈 인벤토리에서 제거·해제·소모 호출은 예외 없이 안전하게 False를 반환한다."""
    inv = InventoryState()
    assert inv.remove_item("planks", 1) is False
    assert inv.consume_slot("hotbar", 0, 1) is False
    assert inv.unequip("weapon") is False
    assert inv.swap_or_equip("hotbar", 0) is False


def test_t2_full_inventory_craft_rollback() -> None:
    """인벤토리가 가득 차 제작 결과를 넣을 수 없으면 재료를 잃지 않고 롤백한다."""
    from voxel_frontier.game.crafting import execute_craft

    sim = make_sim()
    fill_inventory_with(sim, "cobblestone")
    # wood_log 2개 중 1개 소비 후에도 슬롯이 비지 않아 planks 4개를 추가할 수 없어야 한다.
    sim.inventory.hotbar[0] = ItemStack("wood_log", 2)
    res = execute_craft("craft_planks", sim.inventory, near_workbench=False, near_furnace=False)
    assert res.ok is False
    assert res.reason == "toast.inv_full"
    assert sim.inventory.count_item("wood_log") == 2


def test_t2_upgrade_max_level_rejected() -> None:
    """장비 강화 +5 최대 레벨에서는 추가 강화를 거부한다."""
    sim = make_sim()
    put_structure(sim, "workbench", 1, SEED_4242_SPAWN_Y, 0)
    sim.player.gear_upgrades["weapon"] = 5
    res = sim.upgrade_gear("weapon")
    assert res.ok is False and res.reason == "toast.upgrade_max"


def test_t2_upgrade_without_station_rejected() -> None:
    """작업대/용광로 근처가 아니면 장비 강화를 거부한다."""
    sim = make_sim()
    give_items(sim, {"copper_ingot": 4})
    res = sim.upgrade_gear("weapon")
    assert res.ok is False and res.reason == "toast.upgrade_need_station"


def test_t2_upgrade_insufficient_materials_rejected() -> None:
    """재료가 부족하면 장비 강화를 거부한다."""
    sim = make_sim()
    clear_inventory(sim)
    put_structure(sim, "workbench", 1, SEED_4242_SPAWN_Y, 0)
    res = sim.upgrade_gear("tool")
    assert res.ok is False and res.reason == "toast.no_materials"


def test_t2_death_drop_protects_trophies_and_drops_35pct_planks() -> None:
    """사망 시 트로피(2개 이상)는 전혀 드랍하지 않고 목재 판자는 35%(20→7)만 드랍한다."""
    inv = InventoryState()
    inv.hotbar[0] = ItemStack("planks", 20)
    inv.hotbar[1] = ItemStack("forest_trophy", 2)
    inv.hotbar[2] = ItemStack("mountain_trophy", 3)
    inv.hotbar[3] = ItemStack("crystal_trophy", 2)
    dropped = inv.extract_death_drop(ratio=0.35)
    drop_map = {s.item_id: s.quantity for s in dropped}
    assert drop_map == {"planks": 7}
    assert inv.count_item("planks") == 13
    assert inv.count_item("forest_trophy") == 2
    assert inv.count_item("mountain_trophy") == 3
    assert inv.count_item("crystal_trophy") == 2


# ---------------- 5. 생활 / 농사 / 낚시 / 버프 경계 (5) ----------------


def test_t2_occupied_farmland_plot_returns_false_no_seed_loss() -> None:
    """이미 작물이 심어진 farmland_plot 상호작용은 ok=False를 반환하고 씨앗을 소모하지 않는다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    put_structure(sim, "farmland_plot", 1, sy, 0)
    sim.crops[(1, sy, 0)] = CropState("wheat", 1, sy, 0, growth=10.0, stage=0)
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("wheat_seed", 3)
    sim.select_hotbar(0)
    res, _ = sim.interact_nearest()
    assert res.ok is False
    assert sim.inventory.count_item("wheat_seed") == 3


def test_t2_breaking_farmland_block_pops_orphan_crop() -> None:
    """아래 FARMLAND 블록을 부수면 그 위의 작물이 공중에 남지 않고 함께 제거된다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    sim.world.set_block(1, sy - 1, 0, BlockId.FARMLAND, record_delta=True)
    sim.crops[(1, sy, 0)] = CropState("wheat", 1, sy, 0, growth=10.0, stage=0)
    sim._mine_block(2.0, (1, sy - 1, 0), 3.0, "none", [])
    assert (1, sy, 0) not in sim.crops


def test_t2_breaking_farmland_plot_pops_orphan_crop() -> None:
    """farmland_plot 구조물을 부수면 같은 칸의 작물도 함께 정리된다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    put_structure(sim, "farmland_plot", 1, sy, 0)
    sim.crops[(1, sy, 0)] = CropState("wheat", 1, sy, 0, growth=10.0, stage=0)
    sim._mine_block(2.0, (1, sy, 0), 3.0, "none", [])
    assert (1, sy, 0) not in sim.crops


def test_t2_fishing_without_water_and_missed_bite() -> None:
    """물이 없는 곳 투척 실패 및 입질 타임아웃 실패를 검증한다."""
    sim = make_sim()
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("fishing_rod", 1)
    sim.select_hotbar(0)
    evs_dry = sim.step(0.05, InputState(secondary_pressed=True))
    assert not sim.fishing.active
    assert any(e.payload.get("text") == tr("toast.fishing_need_water") for e in find_events(evs_dry, EventKind.TOAST.value))

    wx, wy, wz = SEED_4242_WATER_SURFACE_ALT
    sim.player.pos = Vec3(float(wx) - 1.5, float(wy) + 1.1, float(wz) + 0.5)
    sim.step(0.05, InputState(secondary_pressed=True))
    assert sim.fishing.active
    sim.fishing.phase = "bite"
    sim.fishing.bite_timer = 0.01
    evs_miss = step_sim(sim, 0.05)
    assert not sim.fishing.active
    assert any(e.payload.get("text") == tr("toast.fishing_miss") for e in find_events(evs_miss, EventKind.TOAST.value))


def test_t2_independent_attack_and_speed_buff_timers() -> None:
    """power_elixir(35s) 후 stamina_potion(15s) 복용 시 속도 버프만 먼저 만료되고 공격 버프는 유지된다."""
    sim = make_sim()
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("power_elixir", 1)
    sim.inventory.hotbar[1] = ItemStack("stamina_potion", 1)
    sim.select_hotbar(0)
    sim.step(0.05, InputState(secondary_pressed=True))
    sim.select_hotbar(1)
    sim.step(0.05, InputState(secondary_pressed=True))

    assert sim.player.buff_attack_timer > 30.0
    assert 13.0 < sim.player.buff_speed_timer <= 15.1
    assert sim.player.buff_timer == pytest.approx(max(sim.player.buff_attack_timer, sim.player.buff_speed_timer))

    # setter 하위 호환성 확인
    saved_atk, saved_spd = sim.player.buff_attack_timer, sim.player.buff_speed_timer
    sim.player.buff_timer = 0.0
    assert sim.player.buff_attack_timer == 0.0 and sim.player.buff_speed_timer == 0.0
    sim.player.buff_attack_timer = saved_atk
    sim.player.buff_speed_timer = saved_spd

    step_sim(sim, 16.0)
    assert sim.player.buff_speed_timer == 0.0
    assert sim.player.buff_speed_mult == pytest.approx(1.0)
    assert sim.player.buff_attack_timer > 10.0
    assert sim.player.buff_attack_mult == pytest.approx(1.35)


# ---------------- 6. 방어 / 수송 / 웨이포인트 경계 (5) ----------------


def test_t2_arrow_turret_blocked_by_solid_wall_deals_zero_damage() -> None:
    """포탑과 몬스터 사이에 석재 벽이 있으면 LOS 차단으로 발사/피해가 0이다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    put_structure(sim, "arrow_turret", 0, sy, 0)
    sim.world.set_block(2, sy + 1, 0, BlockId.STONE, record_delta=True)
    sim.world.set_block(2, sy, 0, BlockId.STONE, record_delta=True)
    mob = sim._spawn_monster("rock_golem", 5, 0, is_raider=False)
    assert mob is not None
    mob.pos = Vec3(5.5, float(sy) + 0.05, 0.5)
    hp0 = mob.hp
    step_sim(sim, 2.0)
    assert mob.hp == hp0


def test_t2_raid_mid_night_reload_exploit_closed() -> None:
    """야간 습격 중 저장 후 재로드해도 중복 습격이 발생하지 않고 raid_damage_taken이 보존된다."""
    sim = make_sim()
    sim.clock.time_of_day = 0.70
    sim.clock.raid_spawned_today = True
    sim.clock.raid_active = True
    sim.clock.raid_damage_taken = 50.0
    rt = snapshot_roundtrip(sim)
    assert rt.clock.raid_spawned_today is True
    assert rt.clock.raid_active is True
    assert rt.clock.raid_damage_taken == pytest.approx(50.0)
    evs = step_sim(rt, 1.0)
    assert not find_events(evs, EventKind.RAID_START.value)


def test_t2_dawn_despawns_active_raiders() -> None:
    """새벽 전환 시 살아남은 야간 습격자(is_raider=True)가 퇴각/제거된다."""
    sim = make_sim()
    sim.monsters.clear()
    sim.clock.time_of_day = 0.899
    sim.clock.raid_spawned_today = True
    sim.clock.raid_active = True
    sim.clock.raid_damage_taken = 10.0
    raider = sim._spawn_monster("goblin", 12, 0, is_raider=True)
    ambient = sim._spawn_monster("slime", -10, 0, is_raider=False)
    assert raider is not None and ambient is not None
    step_sim(sim, 1.0)
    assert all(not m.is_raider for m in sim.monsters)
    assert ambient in sim.monsters


def test_t2_more_than_six_waypoints_all_listed() -> None:
    """7개 이상의 웨이포인트 오벨리스크가 누락 없이 list_waypoints()에 반환된다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    for i in range(8):
        put_structure(sim, "waypoint_obelisk", i * 3, sy, 4, activated=True)
    assert len(sim.list_waypoints()) == 8


def test_t2_reclaim_vehicle_dismounts_no_duplication() -> None:
    """탑승 중인 탈것을 회수하면 하차 처리되고 아이템 1개만 반환되며 중복이 없다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    put_structure(sim, "rail_track", 1, sy, 0)
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("minecart", 1)
    sim.select_hotbar(0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(1, sy, 0)))
    vid = next(iter(sim.vehicles))
    sim.interact_nearest()
    assert sim.player.riding_vehicle_id == vid
    res = sim.reclaim_vehicle(vid)
    assert res.ok is True
    assert sim.player.riding_vehicle_id is None
    assert len(sim.vehicles) == 0
    assert sim.inventory.count_item("minecart") == 1


# ---------------- 7. 영속성 / 보안 / 설정 경계 (6) ----------------


def test_t2_tampered_snapshot_fields_sanitized() -> None:
    """비정상 타입의 active_hotbar/build_rotation/deltas 버킷이 안전하게 정제된다."""
    snap = WorldSnapshot(
        player={
            "active_hotbar": "invalid",
            "build_rotation": None,
            "hp": float("nan"),
        },
        deltas={"0,0": "not_a_dict"},  # type: ignore[dict-item]
    )
    sim = make_sim(snapshot=snap)
    assert 0 <= sim.player.active_hotbar < 9
    assert 0 <= sim.player.build_rotation < 4
    assert math.isfinite(sim.player.hp) and sim.player.hp > 0.0


def test_t2_save_store_rejects_symlinks(tmp_path: Path) -> None:
    """심볼릭 링크 슬롯 디렉터리, 파일, .tmp 파일을 모두 거부한다."""
    saves = tmp_path / "saves"
    store = SaveStore(saves)
    outside = tmp_path / "outside"
    outside.mkdir()
    link_dir = saves / "evil_link"
    os.symlink(outside, link_dir)
    assert store.load_world("evil_link") is None
    assert store.list_slots() == []
    res = store.save_world(make_meta(slot_id="evil_link"), WorldSnapshot(player={}))
    assert res.ok is False

    meta = store.create_world("sym_file_test", seed=1)
    slot_dir = saves / meta.slot_id
    secret = outside / "secret.json"
    secret.write_text("{}", encoding="utf-8")
    tmp_file = slot_dir / "player.json.tmp"
    os.symlink(secret, tmp_file)
    res2 = store.save_world(meta, WorldSnapshot(player={"hp": 10}))
    assert res2.ok is False

    # 일반 파일(meta.json / player.json / world_delta.json) 심볼릭 링크 읽기 거부 확인
    for fname in ("meta.json", "player.json", "world_delta.json"):
        meta_sym = store.create_world(f"sym_read_{fname}", seed=2)
        assert store.save_world(meta_sym, WorldSnapshot(player={"hp": 50.0})).ok is True
        sdir = saves / meta_sym.slot_id
        ext = outside / f"ext_{fname}"
        ext.write_text((sdir / fname).read_text(encoding="utf-8"), encoding="utf-8")
        target_f = sdir / fname
        target_f.unlink()
        os.symlink(ext, target_f)
        assert store.load_world(meta_sym.slot_id) is None, f"심볼릭 링크 {fname} 읽기가 허용됨"
        if fname == "meta.json":
            assert meta_sym.slot_id not in {m.slot_id for m in store.list_slots()}


def test_t2_save_store_rejects_path_traversal(tmp_path: Path) -> None:
    """../escape 등의 경로 탈출 slot_id는 저장/조회/삭제 모두 거부된다."""
    store = SaveStore(tmp_path / "saves")
    for bad in ("../escape", "a/b", "a\\b", "", "x" * 60):
        assert store.load_world(bad) is None
        assert store.delete_world(bad) is False
        res = store.save_world(make_meta(slot_id=bad), WorldSnapshot(player={}))
        assert res.ok is False


def test_t2_save_store_corrupt_json_skipped_and_returns_none(tmp_path: Path) -> None:
    """손상된 JSON 슬롯은 list_slots에서 건너뛰고 load_world는 None을 반환한다."""
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("broken_world", seed=77)
    (tmp_path / "saves" / meta.slot_id / "meta.json").write_text("{broken", encoding="utf-8")
    assert store.load_world(meta.slot_id) is None
    assert store.list_slots() == []


def test_t2_nan_inf_sanitization_and_crop_stage_compat() -> None:
    """NaN/Inf 값이 정제되며 CropState(growth=nan, stage=9)는 (0.0, 3)으로 유지된다(SEC-F002)."""
    meta = WorldMeta.from_dict(
        {
            "schema_version": 3,
            "slot_id": "nan_slot",
            "world_name": "nan",
            "seed": 1,
            "created_at": "t",
            "updated_at": "t",
            "time_of_day": float("nan"),
            "play_seconds": float("inf"),
        }
    )
    assert math.isfinite(meta.time_of_day) and 0.0 <= meta.time_of_day < 1.0
    assert meta.play_seconds == 0.0
    crop = CropState.from_dict({"x": 0, "y": 1, "z": 0, "growth": float("nan"), "stage": 9})
    assert crop.growth == 0.0 and crop.stage == 0

    # PlayerState 다중 필드 NaN/Inf 정제 검증
    nan_snap = WorldSnapshot(
        player={
            "hp": float("nan"),
            "max_hp": float("inf"),
            "stamina": float("nan"),
            "max_stamina": float("-inf"),
            "hunger": float("inf"),
            "max_hunger": float("nan"),
            "pos": [float("nan"), float("inf"), 1.0],
            "respawn_anchor": [float("-inf"), float("nan"), 0.5],
            "xp": float("nan"),
            "buff_attack_timer": float("inf"),
            "buff_speed_timer": float("nan"),
        }
    )
    sim = make_sim(snapshot=nan_snap)
    p = sim.player
    for val in (
        p.hp, p.max_hp, p.stamina, p.max_stamina, p.hunger, p.max_hunger,
        p.pos.x, p.pos.y, p.pos.z, p.respawn_anchor.x, p.respawn_anchor.y, p.respawn_anchor.z,
        p.xp, p.buff_attack_timer, p.buff_speed_timer,
    ):
        assert math.isfinite(val)
    assert p.max_hp > 0.0 and 0.0 < p.hp <= p.max_hp
    assert p.max_stamina > 0.0 and 0.0 <= p.stamina <= p.max_stamina
    assert p.max_hunger > 0.0 and 0.0 <= p.hunger <= p.max_hunger
    assert p.xp >= 0
    assert p.buff_attack_timer >= 0.0 and p.buff_speed_timer >= 0.0


def test_t2_save_store_lists_more_than_five_worlds(tmp_path: Path) -> None:
    """6개 이상의 저장 슬롯이 잘리지 않고 list_slots()로 모두 반환된다."""
    store = SaveStore(tmp_path / "saves")
    for i in range(7):
        store.create_world(f"world_{i}", seed=100 + i)
    assert len(store.list_slots()) == 7


# ---------------- 8. 사망 / 묘비 / 경고 / 마일스톤 경계 (5) ----------------


def test_t2_death_without_droppable_items_spawns_no_gravestone() -> None:
    """장비와 열매 1개만 들고 사망하면 묘비가 생성되지 않고 player_dead 이벤트만 발행된다."""
    sim = make_sim()
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("wood_sword", 1)
    sim.inventory.hotbar[1] = ItemStack("berry", 1)
    evs: list = []
    sim._handle_player_death(evs)
    assert sim.mode == GameMode.DEAD
    assert len(sim.gravestones) == 0
    assert find_events(evs, EventKind.PLAYER_DEAD.value)


def test_t2_gravestone_recovery_no_fake_berry_pickup() -> None:
    """묘비 회수 시 가짜 pickup('berry')이 아닌 gravestone_recovered 이벤트만 발행된다."""
    sim = make_sim()
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("planks", 20)
    sim._handle_player_death([])
    assert len(sim.gravestones) == 1
    sim.respawn_player()
    sim.player.pos = sim.gravestones[0].pos.copy()
    _, evs = sim.interact_nearest()
    assert len(sim.gravestones) == 0
    assert find_events(evs, EventKind.GRAVESTONE_RECOVERED.value)
    assert not [e for e in find_events(evs, EventKind.PICKUP.value) if e.payload.get("item_id") == "berry"]


def test_t2_gravestone_recovery_full_inventory_preserves_stone() -> None:
    """인벤토리가 가득 찬 상태에서 묘비를 회수하면 묘비가 보존되고 inv_full 토스트가 나온다."""
    sim = make_sim()
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("planks", 20)
    sim._handle_player_death([])
    assert len(sim.gravestones) == 1
    fill_inventory_with(sim, "cobblestone")
    sim.respawn_player()
    sim.player.pos = sim.gravestones[0].pos.copy()
    _, evs = sim.interact_nearest()
    assert len(sim.gravestones) == 1
    assert any(e.payload.get("text") == tr("toast.inv_full") for e in find_events(evs, EventKind.TOAST.value))


def test_t2_dusk_warning_emitted_once_per_day() -> None:
    """노을 진입 경고(dusk_warning)는 하루에 정확히 한 번만 발행된다."""
    sim = make_sim()
    sim.clock.time_of_day = 0.548
    evs = step_sim(sim, 5.0)
    assert len(find_events(evs, EventKind.DUSK_WARNING.value)) == 1
    evs2 = step_sim(sim, 3.0)
    assert len(find_events(evs2, EventKind.DUSK_WARNING.value)) == 0


def test_t2_milestone_no_duplicate_reward() -> None:
    """동일 마일스톤 조건을 반복 달성해도 보상과 milestone_completed 이벤트는 1회만 지급된다."""
    sim = make_sim()
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("workbench", 2)
    sim.select_hotbar(0)
    sim.player.build_mode = True
    evs1 = sim.step(0.05, InputState(secondary_pressed=True, place_block=(2, SEED_4242_SPAWN_Y, 0)))
    evs1 += step_sim(sim, 0.1)
    first_ids = [e.payload["milestone_id"] for e in find_events(evs1, EventKind.MILESTONE_COMPLETED.value)]
    assert "base_camp" in first_ids
    assert sim.player.xp == 60
    assert sim.inventory.count_item("berry") == 6

    evs2 = sim.step(0.05, InputState(secondary_pressed=True, place_block=(3, SEED_4242_SPAWN_Y, 0)))
    evs2 += step_sim(sim, 0.1)
    second_ids = [e.payload["milestone_id"] for e in find_events(evs2, EventKind.MILESTONE_COMPLETED.value)]
    assert "base_camp" not in second_ids
    assert sim.player.xp == 60
    assert sim.inventory.count_item("berry") == 6
