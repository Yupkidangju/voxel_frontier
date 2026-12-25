"""Tier 4 전체 엔드-투-엔드 플레이어 여정 스위트 (6개 시나리오, 실제 LOAD_RADIUS=3).

TEST_INFRA.md §5.4의 전체 플레이 루프를 실제 SimulationEngine·SaveStore 위에서 끝까지 실행한다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import GameMode, InputState, ItemStack, Vec3
from voxel_frontier.data.catalog import ITEMS, RECIPE_MAP
from voxel_frontier.game.entities import CropState
from voxel_frontier.game.save_store import SaveStore

from .conftest import (
    DEFAULT_SEED,
    SEED_4242_BIOME_DRY_POS,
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


def test_t4_journey_early_survival_and_tier_up() -> None:
    """여정 1: 스폰 → 채광/벌목 → 모닥불/작업대/용광로 → 제련 → 구리/철 장비 제작 및 강화."""
    sim = make_sim(slot_id="journey_1")
    sy = SEED_4242_SPAWN_Y
    # 모닥불·작업대 설치 및 자원 확보 시뮬레이션
    clear_inventory(sim)
    give_items(
        sim,
        {
            "wood_log": 6,
            "cobblestone": 12,
            "coal": 14,
            "copper_ore": 10,
            "iron_ore": 6,
            "fiber": 2,
            "campfire": 1,
            "workbench": 1,
            "furnace": 1,
        },
    )
    sim.player.build_mode = True
    for i, stype in enumerate(("campfire", "workbench", "furnace")):
        slot = find_slot(sim, stype)
        assert slot is not None
        if slot[0] == "backpack":
            sim.inventory.swap_or_equip("backpack", slot[1], "hotbar", i)
            sim.select_hotbar(i)
        else:
            sim.select_hotbar(slot[1])
        sim.step(0.05, InputState(secondary_pressed=True, place_block=(2 + i, sy, 0)))

    assert sim.craft_item("craft_planks", count=2).ok is True
    assert sim.craft_item("craft_sticks", count=2).ok is True
    assert sim.craft_item("smelt_copper", count=10).ok is True
    assert sim.craft_item("smelt_iron", count=4).ok is True
    p_rec = next(r for r in RECIPE_MAP.values() if r.output_item == "copper_pickaxe")
    a_rec = next(r for r in RECIPE_MAP.values() if r.output_item == "copper_armor")
    assert sim.craft_item(p_rec.recipe_id).ok is True
    assert sim.craft_item(a_rec.recipe_id).ok is True
    assert sim.craft_item("craft_iron_sword").ok is True

    # 장착 및 강화 +0 -> +1
    for gear_id in ("copper_pickaxe", "copper_armor", "iron_sword"):
        gslot = find_slot(sim, gear_id)
        assert gslot is not None
        assert sim.inventory.swap_or_equip(gslot[0], gslot[1]) is True

    give_items(sim, {"copper_ingot": 4})
    up = sim.upgrade_gear("weapon")
    assert up.ok is True and sim.player.gear_upgrades["weapon"] == 1
    assert sim.effective_armor_defense() == 17
    assert sim.effective_weapon_id() == "iron_sword"
    assert sim.effective_tool()[0] == pytest.approx(2.75)


def test_t4_journey_homestead_lifestyle_and_storage(tmp_path: Path) -> None:
    """여정 2: 농사 → 낚시 → 요리/연금 → 독립 버프 복용(CONSUME) → 일괄 보관 → 저장/재로드."""
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("homestead", seed=DEFAULT_SEED)
    sim = make_sim(slot_id=meta.slot_id, world_name=meta.world_name)

    wx, wy, wz = SEED_4242_WATER_SURFACE_ALT
    sim.player.pos = Vec3(float(wx) - 1.5, float(wy) + 1.1, float(wz) + 0.5)
    # 낚시
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("fishing_rod", 1)
    sim.select_hotbar(0)
    sim.step(0.05, InputState(secondary_pressed=True))
    sim.fishing.wait_timer = 0.01
    step_sim(sim, 0.05)
    sim.interact_nearest()
    assert sim.inventory.count_item("raw_fish") >= 1

    # 농사 (경작/파종/수분 성장/수확)
    px, py, pz = int(sim.player.pos.x), int(round(sim.player.pos.y)), int(sim.player.pos.z)
    sim.crops[(wx + 1, wy + 1, wz)] = CropState("wheat", wx + 1, wy + 1, wz, growth=99.0, stage=2)
    step_sim(sim, 2.0)
    assert sim.crops[(wx + 1, wy + 1, wz)].stage == 3
    sim.player.pos = Vec3(float(wx) + 1.5, float(wy) + 1.1, float(wz) + 0.5)
    _, h_evs = sim.interact_nearest()
    assert find_events(h_evs, EventKind.CROP_HARVEST.value)
    step_sim(sim, 0.2)
    assert sim.inventory.count_item("wheat") >= 1

    # 요리/연금 & 보관함 일괄 저장
    put_structure(sim, "cooking_pot", px, py, pz)
    put_structure(sim, "alchemy_bench", px + 1, py, pz)
    chest = put_structure(sim, "chest", px - 1, py, pz)
    give_items(sim, {"raw_meat": 2, "wheat": 4, "slime_gel": 4, "crystal_shard": 3, "fiber": 3})
    assert sim.craft_item("cook_hearty_stew").ok is True
    assert sim.craft_item("brew_power_elixir").ok is True
    assert sim.craft_item("brew_stamina_potion").ok is True

    eslot = find_slot(sim, "power_elixir")
    sslot = find_slot(sim, "stamina_potion")
    assert eslot and sslot
    sim.inventory.swap_or_equip(eslot[0], eslot[1], "hotbar", 0)
    sim.inventory.swap_or_equip(sslot[0], sslot[1], "hotbar", 1)
    sim.select_hotbar(0)
    c1 = sim.step(0.05, InputState(secondary_pressed=True))
    sim.select_hotbar(1)
    c2 = sim.step(0.05, InputState(secondary_pressed=True))
    assert len(find_events(c1 + c2, EventKind.CONSUME.value)) == 2
    assert sim.player.buff_attack_timer > sim.player.buff_speed_timer

    wslot = find_slot(sim, "wheat")
    assert wslot is not None
    assert sim.inventory.swap_or_equip(wslot[0], wslot[1], "backpack", 0) is True
    assert sim.deposit_all_to_chest(chest.struct_id).ok is True
    assert sim.inventory.count_item("fishing_rod") == 1
    assert store.save_world(meta, sim.export_snapshot()).ok is True
    loaded = store.load_world(meta.slot_id)
    assert loaded is not None and loaded[1] is not None
    sim2 = make_sim(slot_id=meta.slot_id, snapshot=loaded[1])
    assert sim2.player.buff_attack_timer > 10.0
    assert sim2.player.buff_speed_timer > 5.0
    assert chest.struct_id in sim2.chests
    assert any(s is not None and s.item_id == "wheat" for s in sim2.chests[chest.struct_id])


def test_t4_journey_exploration_ruins_transport_and_waypoints() -> None:
    """여정 3: 유적 근접 발견 → 수레/나룻배 운행 및 회수 → 7개 웨이포인트 네트워크 순간이동."""
    sim = make_sim(slot_id="journey_3")
    (_, (fx, fz)) = SEED_4242_LANDMARK_CHUNKS["forest"]
    fsy = sim.world.get_surface_y(fx, fz)
    sim.player.pos = Vec3(float(fx) + 0.5, float(fsy) + 0.2, float(fz) + 2.0)
    evs = step_sim(sim, 0.1)
    assert "2,1" in sim.player.discovered_landmarks
    toasts = [e.payload.get("text", "") for e in find_events(evs, EventKind.TOAST.value)]
    assert any("유적" in t and (str(fx) in t or str(fz) in t) for t in toasts)

    # 레일 & 수레 운행 후 회수
    sy = SEED_4242_SPAWN_Y
    sim.player.pos = Vec3(0.5, float(sy) + 0.05, 0.5)
    for dx in range(0, 5):
        put_structure(sim, "rail_track", dx, sy, 0)
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("minecart", 1)
    sim.inventory.hotbar[1] = ItemStack("rowboat", 1)
    sim.select_hotbar(0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(1, sy, 0)))
    mc_id = next(iter(sim.vehicles))
    mc_x0 = sim.vehicles[mc_id].pos.x
    sim.interact_nearest()
    step_sim(sim, 0.25, inp=InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.vehicles[mc_id].pos.x != mc_x0
    sim.interact_nearest()
    assert sim.reclaim_vehicle(mc_id).ok is True

    # 나룻배 운행 후 회수
    wx, wy, wz = SEED_4242_WATER_SURFACE_ALT
    sim.player.pos = Vec3(float(wx) - 1.5, float(wy) + 1.1, float(wz) + 0.5)
    sim.select_hotbar(1)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(wx, wy, wz)))
    rb_id = next(iter(sim.vehicles))
    rb_x0 = sim.vehicles[rb_id].pos.x
    sim.interact_nearest()
    assert sim.player.riding_vehicle_id == rb_id
    step_sim(sim, 0.25, inp=InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.vehicles[rb_id].pos.x != rb_x0
    sim.interact_nearest()
    assert sim.player.riding_vehicle_id is None
    assert sim.reclaim_vehicle(rb_id).ok is True
    assert len(sim.vehicles) == 0
    assert sim.inventory.count_item("minecart") == 1
    assert sim.inventory.count_item("rowboat") == 1

    # 7개 웨이포인트 오벨리스크 설치 및 원거리 바이옴 순간이동
    cx, cz = SEED_4242_BIOME_DRY_POS["ancient_crystal"]
    for i in range(6):
        put_structure(sim, "waypoint_obelisk", i * 4, sy, 6, activated=True)
    far_wp = put_structure(sim, "waypoint_obelisk", cx, sim.world.get_surface_y(cx, cz), cz, activated=True)
    assert len(sim.list_waypoints()) == 7
    res, tp_evs = sim.teleport_to_waypoint(far_wp.struct_id)
    assert res.ok is True
    assert find_events(tp_evs, EventKind.TELEPORT.value)
    assert abs(sim.player.pos.x - (cx + 0.5)) < 0.2


def test_t4_journey_base_defense_dusk_raid_and_reload_integrity() -> None:
    """여정 4: 기지 방어선 구축 → 노을 경고 → 야간 습격 → 포탑 18 피해 & 구조물 피해 → 재로드 무중복 → 새벽 퇴각."""
    sim = make_sim(slot_id="journey_4")
    sy = SEED_4242_SPAWN_Y
    door = put_structure(sim, "wood_door", 2, sy, 0, is_open=False)
    # 포탑을 (3, sy, 3)에 배치해 닫힌 문(2, sy, 0)과 분리된 개방 시야(LOS) 확보
    put_structure(sim, "arrow_turret", 3, sy, 3)
    # 함정 2종은 별도 레인(z=-2)에 배치해 골렘 포탑 고정 18 피해 검증과 간섭하지 않는다.
    put_structure(sim, "spike_trap", 3, sy, -2)
    put_structure(sim, "slow_trap", 4, sy, -2)
    sim.monsters.clear()

    # 노을 경고 1회
    sim.clock.time_of_day = 0.548
    dusk_evs = step_sim(sim, 3.0)
    assert len(find_events(dusk_evs, EventKind.DUSK_WARNING.value)) == 1

    # 밤 습격 시작
    sim.clock.time_of_day = 0.649
    raid_evs = step_sim(sim, 1.0)
    assert len(find_events(raid_evs, EventKind.RAID_START.value)) == 1
    assert sim.clock.raid_active is True

    # 피격/포탑/함정 교전 유도 (실제 야간 습격 피해 기록)
    sim.monsters.clear()
    golem = sim._spawn_monster("rock_golem", 3, 0, is_raider=True)
    gob_spike = sim._spawn_monster("goblin", 3, -2, is_raider=True)
    gob_slow = sim._spawn_monster("goblin", 4, -2, is_raider=True)
    gob_hit = sim._spawn_monster("goblin", 0, 0, is_raider=True)
    assert golem is not None and gob_spike is not None and gob_slow is not None and gob_hit is not None
    golem.pos = Vec3(3.2, float(sy) + 0.05, 0.5)
    gob_spike.pos = Vec3(3.5, float(sy) + 0.05, -1.5)
    gob_slow.pos = Vec3(4.5, float(sy) + 0.05, -1.5)
    gob_hit.pos = Vec3(1.1, float(sy) + 0.05, 0.5)
    hp_g0 = golem.hp
    door_hp0 = door.hp
    combat_evs = step_sim(sim, 1.5)
    shots = find_events(combat_evs, EventKind.TURRET_SHOT.value)
    assert shots, "개방 시야 포탑이 골렘을 사격하지 않음"
    assert hp_g0 - golem.hp == 18 * len(shots)
    assert door.hp < door_hp0
    assert find_events(combat_evs, EventKind.STRUCTURE_DAMAGED.value)
    assert find_events(combat_evs, EventKind.TRAP_TRIGGER.value)
    assert gob_slow.slow_timer > 0.0
    assert sim.clock.raid_damage_taken > 0.0
    real_raid_dmg = sim.clock.raid_damage_taken

    # 습격 도중 저장/재로드
    rt = snapshot_roundtrip(sim)
    assert rt.clock.raid_active is True
    assert rt.clock.raid_damage_taken == pytest.approx(real_raid_dmg)
    rt.clock.time_of_day = 0.899
    dawn_evs = step_sim(rt, 1.0)
    assert not find_events(dawn_evs, EventKind.RAID_START.value)
    assert all(not m.is_raider for m in rt.monsters)
    # 피해 입은 습격은 무결점 보너스가 지급되지 않아야 함
    assert not any("완벽한 방어" in e.payload.get("text", "") for e in find_events(dawn_evs, EventKind.TOAST.value))

    # 별도 무피해 습격 케이스는 보너스 지급
    sim_clean = make_sim(slot_id="journey_4_clean")
    sim_clean.clock.time_of_day = 0.899
    sim_clean.clock.raid_spawned_today = True
    sim_clean.clock.raid_active = True
    sim_clean.clock.raid_damage_taken = 0.0
    clean_evs = step_sim(sim_clean, 1.0)
    assert any("완벽한 방어" in e.payload.get("text", "") for e in find_events(clean_evs, EventKind.TOAST.value))


def test_t4_journey_all_three_bosses_trophies_pedestals_and_milestones() -> None:
    """여정 5: 보스 3종 토템 소환/2페이즈/토벌 → 트로피 3종 → 제단 3종 배치 → 챔피온 오라 & 마일스톤."""
    sim = make_sim(slot_id="journey_5")
    clear_inventory(sim)
    boss_list = [
        ("forest_guardian", "forest_trophy", "forest_pedestal"),
        ("mountain_golem_boss", "mountain_trophy", "mountain_pedestal"),
        ("crystal_lord", "crystal_trophy", "crystal_pedestal"),
    ]
    all_evs: list = []
    for boss_id, trophy_id, _ in boss_list:
        boss = sim.summon_boss(boss_id, all_evs)
        assert boss is not None
        boss.hp = boss.max_hp * 0.4
        all_evs.extend(step_sim(sim, 0.1))
        assert boss.boss_phase == 2
        sim._kill_monster(boss, all_evs)
        assert boss_id in sim.player.defeated_bosses
        assert ITEMS[trophy_id].kind == "trophy"
        trophy_drop = next((d for d in sim.drops if d.item_id == trophy_id and d.quantity == 1), None)
        assert trophy_drop is not None, f"{boss_id} 처치 후 {trophy_id} 드랍이 생성되지 않음"
        sim.player.pos = trophy_drop.pos.copy()
        all_evs.extend(step_sim(sim, 0.15))
        assert sim.inventory.count_item(trophy_id) >= 1

    assert any("모두 토벌" in e.payload.get("text", "") for e in find_events(all_evs, EventKind.TOAST.value))
    give_items(sim, {"planks": 20, "cobblestone": 20, "wood_log": 4, "crystal_shard": 20, "iron_ingot": 10})
    sy = SEED_4242_SPAWN_Y
    sim.player.pos = Vec3(0.5, float(sy) + 0.05, 0.5)
    put_structure(sim, "workbench", 1, sy, 0)
    for i, (_, _, pid) in enumerate(boss_list):
        rec = next(r for r in RECIPE_MAP.values() if r.output_item == pid)
        assert sim.craft_item(rec.recipe_id).ok is True
        slot = find_slot(sim, pid)
        assert slot is not None
        if slot[0] == "backpack":
            sim.inventory.swap_or_equip("backpack", slot[1], "hotbar", i)
            sim.select_hotbar(i)
        else:
            sim.select_hotbar(slot[1])
        sim.player.build_mode = True
        all_evs.extend(sim.step(0.05, InputState(secondary_pressed=True, place_block=(2 + i, sy, 2))))

    progress = sim.boss_progress()
    assert all(b.defeated and b.pedestal_placed for b in progress)
    assert sim.trophy_buff_summary()["champion"] > 0.0
    assert any(m.completed for m in sim.milestone_progress())


def test_t4_journey_death_recovery_and_full_session_continuity(tmp_path: Path) -> None:
    """여정 6: 사망(트로피 보호) → 부활 → 묘비 회수(가짜 berry 없음) → 전체 세션 저장/복원 연속성."""
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("continuity", seed=DEFAULT_SEED)
    sim = make_sim(slot_id=meta.slot_id, world_name=meta.world_name)
    sy = SEED_4242_SPAWN_Y
    clear_inventory(sim)
    give_items(sim, {"planks": 20, "forest_trophy": 2, "iron_sword": 1, "workbench": 1, "minecart": 1})
    sim.player.buff_attack_timer = 28.0
    sim.player.buff_speed_timer = 11.0
    sim.player.buff_attack_mult = 1.35
    sim.player.buff_speed_mult = 1.25
    sim.player.discovered_landmarks.append("2,1")
    sim.player.defeated_bosses.append("forest_guardian")
    sim.clock.day_number = 3
    sim.clock.time_of_day = 0.72
    sim.clock.raid_spawned_today = True
    sim.clock.raid_active = True
    sim.clock.raid_damage_taken = 19.0
    sim.spawn_drop("iron_ingot", 3, Vec3(0.5, float(sy) + 0.3, 6.5))
    chest = put_structure(sim, "chest", 1, sy, 0)
    sim.chests[chest.struct_id][0] = ItemStack("coal", 5)
    put_structure(sim, "rail_track", 3, sy, 0)
    sim.claimed_landmarks.add("1,2")
    sim.crops[(4, sy, 0)] = CropState("wheat", 4, sy, 0, growth=45.0, stage=1)

    wb_slot = find_slot(sim, "workbench")
    assert wb_slot is not None and wb_slot[0] == "hotbar"
    sim.select_hotbar(wb_slot[1])
    sim.player.build_mode = True
    sim.step(0.05, InputState(secondary_pressed=True, place_block=(2, sy, 0)))

    mc_slot = find_slot(sim, "minecart")
    assert mc_slot is not None and mc_slot[0] == "hotbar"
    sim.select_hotbar(mc_slot[1])
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(3, sy, 0)))
    assert len(sim.vehicles) == 1
    mc_id = next(iter(sim.vehicles))
    sim.player.riding_vehicle_id = mc_id

    sim.summon_boss("mountain_golem_boss", [])
    sim.step(0.1, InputState())

    # 사망 → 트로피 보호, 묘비 생성
    death_evs: list = []
    sim._handle_player_death(death_evs)
    assert find_events(death_evs, EventKind.PLAYER_DEAD.value)
    assert sim.inventory.count_item("forest_trophy") == 2
    assert len(sim.gravestones) == 1
    assert sim.mode == GameMode.DEAD

    # 부활 → 묘비 회수 (가짜 pickup('berry') 없음)
    sim.respawn_player()
    sim.player.pos = sim.gravestones[0].pos.copy()
    _, rec_evs = sim.interact_nearest()
    assert len(sim.gravestones) == 0
    assert find_events(rec_evs, EventKind.GRAVESTONE_RECOVERED.value)
    assert not [e for e in find_events(rec_evs, EventKind.PICKUP.value) if e.payload.get("item_id") == "berry"]
    assert sim.inventory.count_item("planks") == 20

    # 별도 보존 확인용 묘비 추가 및 탑승 상태 지정 후 전체 세션 저장/복원
    from voxel_frontier.game.entities import GravestoneEntity

    sim.gravestones.append(GravestoneEntity("keep_g", Vec3(5.5, float(sy), 0.5), [ItemStack("cobblestone", 3)]))
    sim.player.riding_vehicle_id = mc_id
    snap = sim.export_snapshot()
    assert store.save_world(meta, snap).ok is True
    loaded = store.load_world(meta.slot_id)
    assert loaded is not None and loaded[1] is not None
    rt = make_sim(slot_id=meta.slot_id, snapshot=loaded[1])
    assert rt.clock.day_number == 3
    assert rt.clock.raid_spawned_today is True
    assert rt.clock.raid_damage_taken == pytest.approx(19.0)
    assert rt.player.buff_attack_timer > 20.0
    assert 5.0 < rt.player.buff_speed_timer <= 11.5
    assert "2,1" in rt.player.discovered_landmarks
    assert "forest_guardian" in rt.player.defeated_bosses
    assert "base_camp" in rt.player.completed_milestones
    assert "1,2" in rt.claimed_landmarks
    assert (1, sy, 0) in rt.structures and (2, sy, 0) in rt.structures
    assert mc_id in rt.vehicles
    assert rt.player.riding_vehicle_id == mc_id
    assert chest.struct_id in rt.chests
    assert rt.chests[chest.struct_id][0] is not None and rt.chests[chest.struct_id][0].item_id == "coal"
    assert len(rt.gravestones) == 1
    assert rt.inventory.count_item("planks") == 20
    assert rt.inventory.count_item("forest_trophy") == 2
    assert len(rt.drops) >= 1
    assert rt.active_boss(max_dist=100.0) is not None
    assert (4, sy, 0) in rt.crops
