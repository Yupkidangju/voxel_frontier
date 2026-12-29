"""M2 헤드리스 도메인 모듈화·게임플레이 루프·§5.5 조회 계약 단위 테스트."""

from __future__ import annotations

import ast
import importlib
import math
from pathlib import Path

from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    DayPhase,
    GameMode,
    InputState,
    ItemStack,
    StructureInstance,
    Vec3,
    WORLD_HEIGHT,
    WorldMeta,
)
from voxel_frontier.data.catalog import (
    ENEMIES,
    ITEMS,
    MAX_UPGRADE_LEVEL as CAT_MAX_UPGRADE,
    MILESTONES,
    RECIPE_MAP,
    STRUCTURES,
    UPGRADE_COSTS as CAT_UPGRADE_COSTS,
)
from voxel_frontier.game.bosses import BOSS_IDS, aim_velocity_3d
from voxel_frontier.game.day_night import DayNightClock
from voxel_frontier.game.entities import CropState, GravestoneEntity, VehicleEntity
from voxel_frontier.game.inventory import make_empty_chest
from voxel_frontier.game.milestones import evaluate_milestones
from voxel_frontier.game.save_store import WorldSnapshot
from voxel_frontier.game.simulation import (
    BossStatus,
    InteractPrompt,
    MAX_UPGRADE_LEVEL,
    MilestoneStatus,
    SimulationEngine,
    UpgradeInfo,
    UPGRADE_COSTS,
)


def _new_sim(seed: int = 4242) -> SimulationEngine:
    meta = WorldMeta(
        schema_version=3,
        slot_id="m2_test",
        world_name="테스트",
        seed=seed,
        created_at="2026-12-24T00:00:00+00:00",
        updated_at="2026-12-24T00:00:00+00:00",
    )
    return SimulationEngine(meta)


def _find_biome_coord(sim: SimulationEngine, target: BiomeId, limit: int = 240, step: int = 8) -> tuple[int, int]:
    for r in range(0, limit + 1, step):
        for dx in range(-r, r + 1, step):
            for dz in (-r, r):
                if sim.world.generator.sample_biome(dx, dz) == target:
                    return dx, dz
        for dz in range(-r + step, r, step):
            for dx in (-r, r):
                if sim.world.generator.sample_biome(dx, dz) == target:
                    return dx, dz
    raise AssertionError(f"바이옴 {target} 좌표를 찾지 못함")


def test_exports_and_submodule_headless_isolation() -> None:
    """§5.5 재노출·데이터클래스 계약 및 신규 7개 서브모듈 엔진 비의존을 검증한다."""
    assert MAX_UPGRADE_LEVEL == CAT_MAX_UPGRADE
    assert UPGRADE_COSTS is CAT_UPGRADE_COSTS
    assert set(UpgradeInfo.__dataclass_fields__) == {
        "slot_key",
        "level",
        "max_level",
        "costs",
        "missing_items",
        "has_station",
        "stat_delta_key",
        "stat_delta_val",
        "can_upgrade",
    }
    assert set(InteractPrompt.__dataclass_fields__) == {"target_kind", "label", "action_key", "station_tab"}
    assert set(BossStatus.__dataclass_fields__) == {
        "boss_id",
        "biome_id",
        "totem_item_id",
        "pedestal_item_id",
        "defeated",
        "pedestal_placed",
    }
    assert set(MilestoneStatus.__dataclass_fields__) == {
        "milestone_id",
        "title",
        "hint",
        "completed",
        "xp_reward",
        "bonus_item",
        "bonus_qty",
    }

    submodules = ("persistence", "landmarks", "lifestyle", "defense", "transport", "bosses", "milestones")
    game_dir = Path(__file__).resolve().parents[1] / "src" / "voxel_frontier" / "game"
    for name in submodules:
        mod = importlib.import_module(f"voxel_frontier.game.{name}")
        assert mod is not None
        tree = ast.parse((game_dir / f"{name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in ("ursina", "panda3d", "direct")
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in ("ursina", "panda3d", "direct")


def test_gravestone_and_consume_events_replace_fake_berry_hack() -> None:
    """묘비 회수와 음식·물약 소비가 가짜 berry pickup 대신 정확한 EventKind를 발행한다."""
    sim = _new_sim()
    p = sim.player
    sim.gravestones.append(
        GravestoneEntity(stone_id="g1", pos=p.pos.copy(), items=[ItemStack("coal", 4)])
    )
    res, evs = sim.interact_nearest()
    assert res.ok
    assert any(e.kind == EventKind.GRAVESTONE_RECOVERED and e.payload["count"] == 4 for e in evs)
    assert not any(e.kind == EventKind.PICKUP and e.payload.get("item_id") == "berry" for e in evs)

    sim.inventory.hotbar[0] = ItemStack("stamina_potion", 2)
    sim.player.active_hotbar = 0
    sim.player.stamina = 10.0
    evs2 = sim.step(0.05, InputState(secondary_pressed=True))
    assert any(
        e.kind == EventKind.CONSUME
        and e.payload["item_id"] == "stamina_potion"
        and e.payload["qty"] == 1
        and e.payload["kind"] == "potion"
        for e in evs2
    )
    assert not any(e.kind == EventKind.PICKUP for e in evs2)


def test_split_buff_timers_expire_independently_and_persist() -> None:
    """공격 버프(35s)와 이동 버프(15s)가 독립 만료·저장/복원되며 교차 연장이 차단된다."""
    sim = _new_sim()
    sim.inventory.hotbar[0] = ItemStack("power_elixir", 1)
    sim.inventory.hotbar[1] = ItemStack("stamina_potion", 1)
    sim.player.active_hotbar = 0
    sim.step(0.05, InputState(secondary_pressed=True))
    sim.player.active_hotbar = 1
    sim.step(0.05, InputState(secondary_pressed=True))
    assert math.isclose(sim.player.buff_attack_mult, 1.35, rel_tol=1e-4)
    assert sim.player.buff_attack_timer > 34.0
    assert math.isclose(sim.player.buff_speed_mult, 1.25, rel_tol=1e-4)
    assert 13.0 < sim.player.buff_speed_timer <= 15.0

    snap = sim.export_snapshot()
    restored = SimulationEngine(sim.meta, snapshot=snap)
    assert restored.player.buff_attack_timer > 30.0
    assert restored.player.buff_speed_timer > 12.0

    for _ in range(320):
        restored.step(0.05, InputState())
    assert restored.player.buff_speed_timer == 0.0
    assert restored.player.buff_speed_mult == 1.0
    assert restored.player.buff_attack_timer > 14.0
    assert math.isclose(restored.player.buff_attack_mult, 1.35, rel_tol=1e-4)

    # buff_timer=0.0 강제 초기화 후 다음 틱에 이동 배수 누수 없이 속도가 6.0으로 복귀
    sim_leak = _new_sim()
    sim_leak.inventory.hotbar[0] = ItemStack("stamina_potion", 1)
    sim_leak.player.active_hotbar = 0
    sim_leak.step(0.05, InputState(secondary_pressed=True))
    sim_leak.player.buff_timer = 0.0
    px_before = sim_leak.player.pos.x
    pz_before = sim_leak.player.pos.z
    sim_leak.step(0.05, InputState(move_forward=1.0))
    assert sim_leak.player.buff_attack_mult == 1.0
    assert sim_leak.player.buff_speed_mult == 1.0
    moved = math.hypot(sim_leak.player.pos.x - px_before, sim_leak.player.pos.z - pz_before)
    assert math.isclose(moved / 0.05, 6.0, rel_tol=0.05)

    # 교차 버프 연장 차단: (1) power_elixir + cooked_meat (2) cooked_meat + vital_surge (3) power_elixir + 고유 바이옴 소환
    sim_x = _new_sim()
    sim_x.player.buff_attack_mult = 1.35
    sim_x.player.buff_attack_timer = 1.0
    sim_x.inventory.hotbar[0] = ItemStack("cooked_meat", 1)
    sim_x.player.active_hotbar = 0
    sim_x.step(0.05, InputState(secondary_pressed=True))
    assert math.isclose(sim_x.player.buff_attack_mult, 1.35, rel_tol=1e-4)
    assert sim_x.player.buff_attack_timer < 1.1

    sim_x2 = _new_sim()
    sim_x2.inventory.hotbar[0] = ItemStack("cooked_meat", 1)
    sim_x2.player.active_hotbar = 0
    sim_x2.step(0.05, InputState(secondary_pressed=True))
    sim_x2.player.stamina = 100.0
    sim_x2.step(0.05, InputState(skill_3_pressed=True))
    assert math.isclose(sim_x2.player.buff_attack_mult, 1.20, rel_tol=1e-4)
    assert sim_x2.player.buff_attack_timer <= 5.05

    sim_x3 = _new_sim()
    fx, fz = _find_biome_coord(sim_x3, BiomeId.FOREST)
    sim_x3.player.pos = Vec3(fx + 0.5, float(sim_x3.world.get_terrain_surface_y(fx, fz)) + 0.05, fz + 0.5)
    sim_x3.player.buff_attack_mult = 1.35
    sim_x3.player.buff_attack_timer = 12.0
    assert sim_x3.summon_boss("forest_guardian", []) is not None
    assert math.isclose(sim_x3.player.buff_attack_mult, 1.35, rel_tol=1e-4)
    assert math.isclose(sim_x3.player.buff_attack_timer, 12.0, rel_tol=1e-4)


def test_persistence_mid_night_boss_drops_vehicle_and_sanitization() -> None:
    """야간 습격·보스·드랍·탈것·카운터 저장 및 손상/구버전 스냅샷 복원을 검증한다."""
    sim = _new_sim()
    sim.clock = DayNightClock(
        day_number=4,
        time_of_day=0.72,
        raid_spawned_today=True,
        raid_active=True,
        raid_damage_taken=15.0,
        dusk_warned_today=True,
    )
    boss = sim.summon_boss("forest_guardian", [])
    assert boss is not None
    boss.hp = 200.0
    boss.boss_phase = 2
    sim.spawn_drop("coal", 3, sim.player.pos.copy())
    sim.vehicles["cart_1"] = VehicleEntity("cart_1", "minecart", sim.player.pos.copy())
    sim.player.riding_vehicle_id = "cart_1"
    sim.player.wood_gathered = 7
    sim.player.metal_smelted = 3
    sim.player.crops_harvested = 2
    sim.player.fish_caught = 1
    sim.player.raids_survived = 2
    sim.player.discovered_landmarks.append("2,1")

    snap = sim.export_snapshot()
    restored = SimulationEngine(sim.meta, snapshot=snap)
    assert restored.clock.raid_spawned_today is True
    assert restored.clock.raid_active is True
    assert restored.clock.raid_damage_taken == 15.0
    assert restored.clock.dusk_warned_today is True
    assert restored.active_boss() is not None
    assert restored.active_boss().hp == 200.0
    assert restored.active_boss().boss_phase == 2
    assert len(restored.drops) == 1 and restored.drops[0].item_id == "coal"
    assert restored.player.riding_vehicle_id == "cart_1"
    assert (restored.player.wood_gathered, restored.player.metal_smelted, restored.player.raids_survived) == (7, 3, 2)

    # 새벽 전환 시 damage > 0 이므로 무피격 보너스 미지급 + raids_survived +1
    restored.clock.time_of_day = 0.8999
    evs = restored.step(0.05, InputState())
    assert restored.player.raids_survived == 3
    assert not any("완벽한 방어" in e.payload.get("text", "") for e in evs if e.kind == EventKind.TOAST)

    # 구버전(필드 누락) + 변조 스냅샷 방어 검증
    bad_snap = WorldSnapshot(
        player={
            "pos": [float("nan"), 1.0, 2.0],
            "hp": True,
            "max_hp": -5.0,
            "buff_attack_mult": 99.0,
            "buff_attack_timer": -1.0,
            "completed_milestones": ["first_timber", "first_timber", "fake_ms"],
            "skill_cooldowns": {"whirlwind": float("inf"), "bad": 5.0},
        },
        deltas={},
        structures=[],
        chests={"c_bad": ["not_a_stack", ItemStack("coal", True)]},  # type: ignore[list-item]
        gravestones=["not_a_dict"],  # type: ignore[list-item]
        crops=[{"crop_id": "wheat", "x": 10**12, "y": 5, "z": 1}],
        vehicles=["not_a_dict"],  # type: ignore[list-item]
        claimed_landmarks=[123, "1,2"],  # type: ignore[list-item]
        day_night_state=None,
        drops=[{"item_id": "fake", "quantity": 1, "pos": [0, 0, 0], "ttl": 5.0}],
        active_boss={"enemy_id": "slime", "hp": 10.0, "pos": [0, 0, 0]},
        riding_vehicle_id="missing_cart",
    )
    safe = SimulationEngine(sim.meta, snapshot=bad_snap)
    assert math.isfinite(safe.player.pos.x)
    assert safe.player.buff_attack_mult == 1.0
    assert safe.player.completed_milestones == ["first_timber"]
    assert safe.player.skill_cooldowns["whirlwind"] == 0.0
    assert safe.active_boss() is None
    assert safe.player.riding_vehicle_id is None
    assert safe.crops == {}
    assert safe.drops == []


def test_landmarks_terrain_safe_distinct_loot_and_proximity_discovery() -> None:
    """유적 지형 안전성, 바이옴별 차별 전리품, 근접 발견 알림을 검증한다."""
    sim = _new_sim(4242)
    # loot_-3_-3 는 기존에 나무/잎 위 y=20에 스폰됐으나 이제 실제 지형 y=16에 안착해야 함
    loot_st = next((s for s in sim.structures.values() if s.struct_id == "loot_-3_-3"), None)
    assert loot_st is not None
    expected_y = sim.world.get_terrain_surface_y(loot_st.x, loot_st.z)
    assert loot_st.y == expected_y
    assert sim.world.get_block(loot_st.x, loot_st.y + 1, loot_st.z) == BlockId.AIR
    assert not sim.world.is_water(loot_st.x, loot_st.y, loot_st.z)

    meadow_items: set[str] = set()
    forest_items: set[str] = set()
    for cid, slots in sim.chests.items():
        if not cid.startswith("loot_"):
            continue
        st = next(s for s in sim.structures.values() if s.struct_id == cid)
        biome = sim.world.get_biome(st.x, st.z)
        ids = {s.item_id for s in slots if s is not None}
        if biome == BiomeId.MEADOW_RIVER:
            meadow_items |= ids
        elif biome == BiomeId.FOREST:
            forest_items |= ids
    assert meadow_items and forest_items
    assert "iron_ore" not in meadow_items
    assert meadow_items != forest_items

    # 초기화 시점에는 discovered_landmarks가 비어 있어야 하며 접근 시 1회만 발행
    assert sim.player.discovered_landmarks == []
    sim.player.pos = Vec3(loot_st.x + 1.5, float(loot_st.y) + 0.05, loot_st.z + 0.5)
    evs1 = sim.step(0.05, InputState())
    assert "-3,-3" in sim.player.discovered_landmarks
    assert any(e.kind == EventKind.TOAST and "발견" in e.payload.get("text", "") for e in evs1)
    evs2 = sim.step(0.05, InputState())
    assert not any(e.kind == EventKind.TOAST and "발견" in e.payload.get("text", "") for e in evs2)


def test_crops_stage3_occupied_plot_orphan_cleanup_and_mining_reset() -> None:
    """작물 stage 3 도달, 점유 농지 거부, 고아 작물 정리, 사거리 이탈 채굴 초기화를 검증한다."""
    sim = _new_sim()
    bx, bz = int(sim.player.pos.x), int(sim.player.pos.z)
    by = sim.world.get_surface_y(bx, bz) - 1
    sim.world.set_block(bx, by, bz, BlockId.FARMLAND, record_delta=True)
    sim.crops[(bx, by + 1, bz)] = CropState("wheat", bx, by + 1, bz, growth=99.5, stage=2)
    sim.step(0.05, InputState())
    # growth 가 100.0에 도달할 때까지 진행
    for _ in range(20):
        sim.step(0.05, InputState())
    assert sim.crops[(bx, by + 1, bz)].growth == 100.0
    assert sim.crops[(bx, by + 1, bz)].stage == 3
    # 인접 수확 가능 작물을 임시 제거하여 farmland_plot 점유 상호작용이 우선 도달하도록 구성
    sim.crops.pop((bx, by + 1, bz))

    # farmland_plot 점유 시 seed 소모 없이 ok=False 반환
    px, py, pz = bx + 1, by + 1, bz
    sim.structures[(px, py, pz)] = StructureInstance("fp1", "farmland_plot", px, py, pz, max_hp=60)
    sim.crops[(px, py, pz)] = CropState("wheat", px, py, pz, growth=10.0, stage=0)
    sim.inventory.hotbar[0] = ItemStack("wheat_seed", 3)
    sim.player.active_hotbar = 0
    res, _ = sim.interact_nearest()
    assert res.ok is False
    assert sim.inventory.hotbar[0].quantity == 3

    # farmland_plot 파괴 시 고아 작물 정리 및 드랍
    sim.drops.clear()
    sim._mine_block(0.1, (px, py, pz), 2.0, "none", [])
    assert (px, py, pz) not in sim.crops
    assert any(d.item_id == "wheat_seed" for d in sim.drops)

    # FARMLAND 블록 파괴 시 위쪽(y+1) 성숙 작물 수확 드랍
    sim.drops.clear()
    sim.crops[(bx, by + 1, bz)] = CropState("wheat", bx, by + 1, bz, growth=100.0, stage=3)
    sim.world.set_block(bx, by, bz, BlockId.FARMLAND, record_delta=True)
    sim._mine_block(10.0, (bx, by, bz), 3.0, "none", [])
    assert (bx, by + 1, bz) not in sim.crops
    assert any(d.item_id == "wheat" for d in sim.drops)

    # primary_held=True 상태에서 사거리 이탈 시 채굴 상태 초기화
    sim.player.mining_target = (bx + 20, by, bz)
    sim.player.mining_progress = 0.5
    sim.player.mining_needed = 1.0
    sim.step(0.05, InputState(primary_held=True, target_block=(bx + 20, by, bz)))
    assert sim.player.mining_target is None
    assert sim.player.mining_progress == 0.0
    assert sim.player.mining_needed == 0.0


def test_turret_los_fixed_18_dmg_live_structure_hp_and_3d_aim() -> None:
    """포탑 LOS 차단, ADR-009 고정 18 피해, 습격자 성벽 내구도 파괴, 3D 조준을 검증한다."""
    sim = _new_sim()
    p = sim.player
    sy = int(p.pos.y)
    tx, tz = int(p.pos.x), int(p.pos.z)
    sim.structures[(tx, sy, tz)] = StructureInstance("t1", "arrow_turret", tx, sy, tz, max_hp=200)
    # 벽으로 LOS 차단 -> 발사 금지
    sim.world.set_block(tx + 1, sy, tz, BlockId.STONE, record_delta=True)
    sim.world.set_block(tx + 1, sy + 1, tz, BlockId.STONE, record_delta=True)
    mob = sim._spawn_monster("rock_golem", tx + 3, tz, is_raider=False)
    assert mob is not None
    mob.pos = Vec3(tx + 3.5, float(sy) + 0.05, tz + 0.5)
    evs_blocked = sim.step(0.05, InputState())
    assert not any(e.kind == EventKind.TURRET_SHOT for e in evs_blocked)

    # 벽 제거 -> LOS 확보 -> 고정 피해 18
    sim.world.set_block(tx + 1, sy, tz, BlockId.AIR, record_delta=True)
    sim.world.set_block(tx + 1, sy + 1, tz, BlockId.AIR, record_delta=True)
    evs_clear = sim.step(0.05, InputState())
    assert any(e.kind == EventKind.TURRET_SHOT for e in evs_clear)
    assert any(pr.owner == "turret" and pr.damage == 18 and pr.apply_defense is False for pr in sim.projectiles)

    # 습격자 구조물 공격: stone_wall(320)이 wood_wall(160)보다 오래 버티고 hp=0 시 파괴
    sim2 = _new_sim()
    base_x, base_z = int(sim2.player.pos.x), int(sim2.player.pos.z)
    base_y = sim2.world.get_surface_y(base_x, base_z)
    sim2.player.pos = Vec3(base_x + 0.5, float(base_y) + 0.05, base_z + 0.5)
    wood_wall = StructureInstance("ww1", "wood_wall", base_x + 2, base_y, base_z, hp=160, max_hp=160)
    sim2.structures[(base_x + 2, base_y, base_z)] = wood_wall
    raider = sim2._spawn_monster("rock_golem", base_x + 3, base_z, is_raider=True)
    assert raider is not None
    raider.pos = Vec3(base_x + 3.2, float(base_y) + 0.05, base_z + 0.5)
    raider.attack_cooldown = 0.0
    evs_wall = sim2.step(0.05, InputState())
    assert wood_wall.hp == 160 - ENEMIES["rock_golem"].atk
    assert any(e.kind == EventKind.STRUCTURE_DAMAGED for e in evs_wall)
    assert STRUCTURES["stone_wall"].max_hp > STRUCTURES["wood_wall"].max_hp

    # 남은 체력을 낮추고 재타격 시 파괴
    wood_wall.hp = 5
    raider.attack_cooldown = 0.0
    evs_break = sim2.step(0.05, InputState())
    assert (base_x + 2, base_y, base_z) not in sim2.structures
    assert any(e.kind == EventKind.BLOCK_BROKEN and e.payload.get("structure") == "wood_wall" for e in evs_break)

    # 3D 투사체 조준 검증
    vel = aim_velocity_3d(Vec3(0.0, 2.0, 0.0), Vec3(10.0, 7.0, 0.0), 10.0)
    assert vel.y > 3.0


def test_reclaim_vehicle_atomic_and_deposit_all_backpack_only() -> None:
    """탈것 원자적 회수(만석 보존) 및 백팩 전용 보관함 일괄 넣기를 검증한다."""
    sim = _new_sim()
    sim.vehicles["v1"] = VehicleEntity("v1", "minecart", sim.player.pos.copy())
    sim.player.riding_vehicle_id = "v1"

    # 모든 슬롯 가득 채움 -> 회수 실패 및 탈것 보존
    for i in range(len(sim.inventory.hotbar)):
        sim.inventory.hotbar[i] = ItemStack("wood_sword", 1)
    for i in range(len(sim.inventory.backpack)):
        sim.inventory.backpack[i] = ItemStack("wood_sword", 1)
    res_full = sim.reclaim_vehicle("v1")
    assert res_full.ok is False and res_full.reason == "toast.inv_full"
    assert "v1" in sim.vehicles
    assert sim.player.riding_vehicle_id == "v1"

    # 1칸 비우기 -> 원자적 회수 + 하차 + VEHICLE_RECLAIMED 이벤트
    sim.inventory.backpack[0] = None
    res_ok = sim.reclaim_vehicle("v1")
    assert res_ok.ok is True
    assert "v1" not in sim.vehicles
    assert sim.player.riding_vehicle_id is None
    assert sim.inventory.count_item("minecart") == 1
    evs = sim.step(0.05, InputState())
    assert any(e.kind == EventKind.VEHICLE_RECLAIMED for e in evs)

    # deposit_all_to_chest: 핫바/장비는 보호하고 백팩만 이동(부분 병합 수량 포함)
    cpx, cpz = int(sim.player.pos.x), int(sim.player.pos.z)
    cpy = sim.world.get_surface_y(cpx, cpz)
    sim.structures[(cpx + 1, cpy, cpz)] = StructureInstance("c1", "chest", cpx + 1, cpy, cpz)
    sim.chests["c1"] = make_empty_chest()
    sim.chests["c1"][0] = ItemStack("coal", 97)  # max_stack 99 -> 2개만 부분 병합 가능
    for i in range(1, len(sim.chests["c1"])):
        sim.chests["c1"][i] = ItemStack("wood_sword", 1)
    sim.inventory.hotbar[0] = ItemStack("torch", 5)
    sim.inventory.backpack[0] = ItemStack("coal", 10)
    res_dep = sim.deposit_all_to_chest("c1")
    assert res_dep.ok is True
    assert res_dep.data["moved_qty"] == 2
    assert res_dep.data["moved_slots"] == 1
    assert sim.inventory.hotbar[0].item_id == "torch"
    assert sim.inventory.backpack[0].quantity == 8
    assert sim.deposit_all_to_chest("missing").reason == "toast.out_of_range"
    assert sim.deposit_all_to_chest("c1").reason == "toast.inv_full"
    # 구조물 없는 고아 chest_id 는 원격 보관 불가
    sim.chests["orphan_c"] = make_empty_chest()
    assert sim.deposit_all_to_chest("orphan_c").reason == "toast.out_of_range"


def test_dusk_starvation_native_boss_pedestals_and_milestones() -> None:
    """노을/아사 경고, 고유 바이옴 보스 보너스, 제단 가호, 8종 마일스톤을 검증한다."""
    sim = _new_sim()
    # 노을 경고 1일 1회
    sim.clock.time_of_day = 0.56
    sim.clock.dusk_warned_today = False
    evs_dusk1 = sim.step(0.05, InputState())
    evs_dusk2 = sim.step(0.05, InputState())
    assert sum(1 for e in evs_dusk1 if e.kind == EventKind.DUSK_WARNING) == 1
    assert not any(e.kind == EventKind.DUSK_WARNING for e in evs_dusk2)

    # 아사 경고 스로틀
    sim.player.hunger = 0.0
    evs_st1 = sim.step(0.05, InputState())
    evs_st2 = sim.step(0.05, InputState())
    assert any(e.kind == EventKind.STARVATION_WARNING for e in evs_st1)
    assert not any(e.kind == EventKind.STARVATION_WARNING for e in evs_st2)

    # 고유 바이옴 소환 공명 보너스
    fx, fz = _find_biome_coord(sim, BiomeId.FOREST)
    sim.player.pos = Vec3(fx + 0.5, float(sim.world.get_terrain_surface_y(fx, fz)) + 0.05, fz + 0.5)
    sim.player.xp = 0
    boss_evs: list = []
    assert sim.summon_boss("forest_guardian", boss_evs) is not None
    assert sim.player.buff_attack_mult >= 1.10
    assert sim.player.xp >= 50 or sim.player.level > 1
    assert sim.inventory.count_item("crystal_shard") >= 1
    assert any(e.kind == EventKind.BOSS_SPAWN and e.payload.get("native_biome") is True for e in boss_evs)

    # 증표 제단 가호(원본 스탯 미변조, 3종 챔피언, 철거 시 체력 클램프)
    sim2 = _new_sim()
    base_max_hp = sim2.player.max_hp
    base_def = sim2.effective_armor_defense()
    base_atk = sim2.effective_weapon()[0]
    px, pz = int(sim2.player.pos.x), int(sim2.player.pos.z)
    py = sim2.world.get_surface_y(px, pz)
    for idx, ped in enumerate(("forest_pedestal", "mountain_pedestal", "crystal_pedestal")):
        sim2.inventory.hotbar[0] = ItemStack(ped, 1)
        sim2.player.active_hotbar = 0
        place_evs: list = []
        sim2._try_place_active((px + 2 + idx, py, pz), place_evs)
        assert any(e.kind == EventKind.TROPHY_PLACED and e.payload["placed_count"] == idx + 1 for e in place_evs)
    summary = sim2.trophy_buff_summary()
    assert summary["champion"] == 1.0
    assert sim2.player.max_hp == base_max_hp  # 원본 미변조
    assert sim2.effective_max_hp() == base_max_hp + 35.0
    assert sim2.effective_armor_defense() == base_def + 10
    sim2.inventory.hotbar[0] = ItemStack("wood_sword", 1)
    assert sim2.effective_weapon()[0] == base_atk + 10
    sim2.player.hp = sim2.effective_max_hp()
    sim2._mine_block(0.1, (px + 2, py, pz), 3.0, "tool_pickaxe", [])
    assert sim2.player.hp <= sim2.effective_max_hp()

    # 마일스톤 읽기 전용 조회 + 8종 달성 + 만석 드랍 폴백
    assert len(sim2.milestone_progress()) == len(MILESTONES)
    assert sim2.player.completed_milestones == []
    sim2.player.wood_gathered = 5
    sim2.structures[(px, py, pz + 2)] = StructureInstance("cf_ms", "campfire", px, py, pz + 2, activated=True)
    sim2.player.metal_smelted = 3
    sim2.player.fish_caught = 2  # homestead: max(crops_harvested=0, fish_caught=2) == 2
    sim2.player.raids_survived = 1
    sim2.player.discovered_landmarks = ["2,1"]
    sim2.structures[(px, py, pz + 3)] = StructureInstance("wp1", "waypoint_obelisk", px, py, pz + 3, activated=True)
    sim2.structures[(px + 1, py, pz + 3)] = StructureInstance("wp2", "waypoint_obelisk", px + 1, py, pz + 3, activated=True)
    sim2.player.defeated_bosses = sorted(BOSS_IDS)
    for i in range(len(sim2.inventory.hotbar)):
        sim2.inventory.hotbar[i] = ItemStack("wood_sword", 1)
    for i in range(len(sim2.inventory.backpack)):
        sim2.inventory.backpack[i] = ItemStack("wood_sword", 1)
    ms_evs: list = []
    done = evaluate_milestones(sim2, ms_evs)
    assert set(done) == {m.milestone_id for m in MILESTONES}
    assert any(d.item_id == "torch" for d in sim2.drops)
    # 멱등성: 재평가 시 중복 지급 없음
    assert evaluate_milestones(sim2, []) == []


def test_all_13_query_helpers_and_craft_upgrade_events() -> None:
    """§5.5 조회 헬퍼 13종 전체 동작 및 제작/강화 큐 이벤트를 검증한다."""
    sim = _new_sim()
    p = sim.player
    px, pz = int(p.pos.x), int(p.pos.z)
    py = sim.world.get_surface_y(px, pz)

    # can_place_active_at: 높이 상한(47 차단), 비배치 아이템, 겹침 차단
    sim.inventory.hotbar[0] = ItemStack("dirt", 4)
    p.active_hotbar = 0
    assert sim.can_place_active_at((px + 2, WORLD_HEIGHT - 1, pz)) is False
    assert sim.can_place_active_at((px, py, pz)) is False
    assert sim.can_place_active_at((px + 2, py, pz)) is True
    sim.inventory.hotbar[0] = ItemStack("berry", 4)
    assert sim.can_place_active_at((px + 2, py, pz)) is False

    # craft_availability & craft_item -> CRAFT_DONE
    sim.inventory.hotbar[0] = ItemStack("copper_ore", 3)
    sim.inventory.hotbar[1] = ItemStack("coal", 3)
    avail = sim.craft_availability(RECIPE_MAP["smelt_copper"])
    assert avail.ok is False and avail.missing_station == "furnace"
    sim.structures[(px + 1, py, pz)] = StructureInstance("fn1", "furnace", px + 1, py, pz)
    assert sim.craft_item("smelt_copper", count=3).ok is True
    assert sim.player.metal_smelted == 3

    # upgrade_info & upgrade_gear -> UPGRADE_DONE + 잘못된 슬롯 방어
    assert sim.upgrade_info("invalid").can_upgrade is False
    sim.inventory.add_item("copper_ingot", 2)
    uinfo = sim.upgrade_info("weapon")
    assert uinfo.can_upgrade is True and uinfo.stat_delta_key == "atk" and uinfo.stat_delta_val == 4.0
    assert sim.upgrade_gear("weapon").ok is True
    evs = sim.step(0.05, InputState())
    assert any(e.kind == EventKind.CRAFT_DONE for e in evs)
    assert any(e.kind == EventKind.UPGRADE_DONE for e in evs)
    assert any(e.kind == EventKind.MILESTONE_COMPLETED and e.payload["milestone_id"] == "metal_age" for e in evs)

    # nearest_interactable: station_tab 일치 검증
    prompt = sim.nearest_interactable()
    assert prompt is not None and prompt.target_kind == "station" and prompt.station_tab == "smelt"

    # nearest_biome_direction: 청크 미할당 순수 수학
    chunks_before = set(sim.world.chunks)
    assert sim.nearest_biome_direction("unknown_biome") is None
    cur_biome = sim.world.generator.sample_biome(math.floor(p.pos.x), math.floor(p.pos.z))
    assert sim.nearest_biome_direction(cur_biome) == (0.0, 0.0, 0.0)
    d_info = sim.nearest_biome_direction(BiomeId.ANCIENT_CRYSTAL)
    assert d_info is not None and math.isclose(math.hypot(d_info[0], d_info[1]), 1.0, rel_tol=1e-5) and d_info[2] > 0.0
    assert set(sim.world.chunks) == chunks_before

    # boss_progress, effective_weapon_id, active_ambient_track
    from voxel_frontier.game.bosses import MAIN_BOSS_IDS

    bp = sim.boss_progress()
    assert len(bp) == len(MAIN_BOSS_IDS)
    assert {b.totem_item_id for b in bp} == {ITEMS[k].item_id for k in ("forest_totem", "mountain_core", "crystal_sigil")}
    sim.inventory.hotbar[0] = ItemStack("iron_sword", 1)
    assert sim.effective_weapon_id() == "iron_sword"
    sim.clock.time_of_day = 0.72
    assert sim.active_ambient_track() == "ambient_night"
    sim.summon_boss("mountain_golem_boss", [])
    assert sim.active_ambient_track() == "ambient_boss"


def test_remediation_landmarks_canopy_and_static_tr_and_acyclic_ast() -> None:
    """유적 상공 sy+8 정화, 정적 campfire tr(), 서브모듈 순환/런타임 import 차단을 검증한다."""
    sim = _new_sim(4242)
    for lid in ("loot_2_1", "loot_1_2"):
        st = next((s for s in sim.structures.values() if s.struct_id == lid), None)
        assert st is not None
        top_y = min(WORLD_HEIGHT, st.y + 8)
        for dz in range(-2, 3):
            for dx in range(-2, 3):
                for y in range(st.y, top_y):
                    bid = sim.world.get_block(st.x + dx, y, st.z + dz)
                    if (dx, dz) in ((-2, -2), (2, -2), (-2, 2), (2, 2)) and y == st.y + 2:
                        continue  # 숲 유적 의도적 원목 기둥 상단 장식 제외
                    assert bid not in (BlockId.LEAVES, BlockId.WOOD_LOG), (lid, dx, dz, y, bid)

    game_dir = Path(__file__).resolve().parents[1] / "src" / "voxel_frontier" / "game"
    # simulation.py 정적 tr() 호출 및 compute_mine_time 내부 import 제거 확인
    sim_tree = ast.parse((game_dir / "simulation.py").read_text(encoding="utf-8"))
    for node in ast.walk(sim_tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr" and node.args:
            arg0 = node.args[0]
            if isinstance(arg0, ast.IfExp):
                raise AssertionError(f"동적 삼항 tr() 호출 잔존: line {node.lineno}")
        if isinstance(node, ast.FunctionDef) and node.name == "_mine_block":
            for inner in ast.walk(node):
                assert not isinstance(inner, (ast.Import, ast.ImportFrom))

    # 7개 서브모듈 런타임 simulation import 금지 + 의존성 DAG 비순환 검증
    submodules = ("persistence", "landmarks", "lifestyle", "defense", "transport", "bosses", "milestones")
    deps: dict[str, set[str]] = {name: set() for name in submodules}
    for name in submodules:
        tree = ast.parse((game_dir / f"{name}.py").read_text(encoding="utf-8"))
        # TYPE_CHECKING 블록을 제외한 모든 런타임 노드 수집
        stack = list(tree.body)
        while stack:
            node = stack.pop()
            if (
                isinstance(node, ast.If)
                and isinstance(node.test, ast.Name)
                and node.test.id == "TYPE_CHECKING"
            ):
                continue
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "voxel_frontier.game.simulation"
                    if alias.name.startswith("voxel_frontier.game."):
                        target = alias.name.split(".")[-1]
                        if target in deps:
                            deps[name].add(target)
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    mod_tail = (node.module or "").split(".")
                    assert "simulation" not in mod_tail, f"상대 경로 simulation import 금지: {name}"
                    for alias in node.names:
                        assert alias.name != "simulation", f"상대 경로 simulation import 금지: {name}"
                        if alias.name in deps:
                            deps[name].add(alias.name)
                    if node.module and mod_tail[0] in deps:
                        deps[name].add(mod_tail[0])
                elif node.module:
                    assert not node.module.startswith("voxel_frontier.game.simulation")
                    if node.module == "voxel_frontier.game":
                        for alias in node.names:
                            assert alias.name != "simulation"
                            if alias.name in deps:
                                deps[name].add(alias.name)
                    elif node.module.startswith("voxel_frontier.game."):
                        target = node.module.split(".")[-1]
                        if target in deps:
                            deps[name].add(target)
            for child in ast.iter_child_nodes(node):
                stack.append(child)

    visiting: set[str] = set()
    visited: set[str] = set()

    def _dfs(mod: str) -> None:
        assert mod not in visiting, f"순환 의존 발견: {mod}"
        if mod in visited:
            return
        visiting.add(mod)
        for nxt in deps[mod]:
            _dfs(nxt)
        visiting.remove(mod)
        visited.add(mod)

    for name in submodules:
        _dfs(name)


def test_remediation_interact_parity_planting_probe_and_waypoint_aabb() -> None:
    """상호작용 일치(점유 농지/낚시), 고체 파종 차단, 프로브 일치, 웨이포인트 AABB 안전성을 검증한다."""
    from voxel_frontier.world.physics import collides_aabb, default_solid_query

    sim = _new_sim()
    p = sim.player
    px, pz = int(p.pos.x), int(p.pos.z)
    py = sim.world.get_surface_y(px, pz)
    p.pos = Vec3(px + 0.5, float(py) + 0.05, pz + 0.5)
    sim.structures.clear()
    sim.crops.clear()
    sim.vehicles.clear()
    sim.gravestones.clear()

    # 점유 farmland_plot 이 chest 보다 가까워도 둘 다 chest 를 선택
    sim.structures[(px + 1, py, pz)] = StructureInstance("fp_occ", "farmland_plot", px + 1, py, pz)
    sim.crops[(px + 1, py, pz)] = CropState("wheat", px + 1, py, pz, growth=10.0, stage=0)
    sim.structures[(px + 2, py, pz)] = StructureInstance("ch_near", "chest", px + 2, py, pz)
    prompt = sim.nearest_interactable()
    assert prompt is not None and prompt.target_kind == "chest"
    res, _ = sim.interact_nearest()
    assert res.ok is True and res.data.get("station") == "chest"

    # 낚시 중에는 nearest_interactable 이 fishing 프롬프트를 반환
    sim.mode = GameMode.PLAYING
    sim.fishing.active = True
    sim.fishing.phase = "waiting"
    assert sim.nearest_interactable() == InteractPrompt("fishing", "낚시 회수", "F")
    sim.fishing.phase = "bite"
    assert sim.nearest_interactable() == InteractPrompt("fishing", "입질! 회수", "F")
    sim.fishing.active = False

    # FARMLAND 위 STONE/workbench 및 y >= WORLD_HEIGHT 에 파종 차단
    sim.world.set_block(px + 1, py - 1, pz + 1, BlockId.FARMLAND, record_delta=True)
    sim.world.set_block(px + 1, py, pz + 1, BlockId.STONE, record_delta=True)
    sim.inventory.hotbar[0] = ItemStack("wheat_seed", 3)
    p.active_hotbar = 0
    assert sim.can_place_active_at((px + 1, py - 1, pz + 1)) is False
    evs_seed = sim.step(0.05, InputState(secondary_pressed=True, place_block=(px + 1, py - 1, pz + 1)))
    assert (px + 1, py, pz + 1) not in sim.crops
    assert sim.inventory.hotbar[0].quantity == 3
    assert not any(e.kind == EventKind.BLOCK_PLACED for e in evs_seed)

    sim.world.set_block(px + 1, py, pz + 1, BlockId.AIR, record_delta=True)
    sim.structures[(px + 1, py, pz + 1)] = StructureInstance("wb_block", "workbench", px + 1, py, pz + 1)
    assert sim.can_place_active_at((px + 1, py - 1, pz + 1)) is False

    # can_place_active_at 와 step() 프로브 해석 일치 (tool_hoe / seed / minecart / rowboat)
    sim_p = _new_sim()
    pp = sim_p.player
    bx, bz = int(pp.pos.x), int(pp.pos.z)
    by = sim_p.world.get_surface_y(bx, bz)
    pp.pos = Vec3(bx + 0.5, float(by) + 0.05, bz + 0.5)
    sim_p.structures.clear()
    sim_p.crops.clear()
    sim_p.world.set_block(bx + 1, by - 1, bz, BlockId.GRASS, record_delta=True)
    sim_p.world.set_block(bx + 1, by, bz, BlockId.AIR, record_delta=True)
    sim_p.world.set_block(bx + 2, by - 1, bz, BlockId.STONE, record_delta=True)
    sim_p.world.set_block(bx + 3, by - 1, bz, BlockId.FARMLAND, record_delta=True)
    sim_p.world.set_block(bx + 3, by, bz, BlockId.AIR, record_delta=True)
    sim_p.structures[(bx + 2, by, bz + 1)] = StructureInstance("rail_lo", "rail_track", bx + 2, by, bz + 1)
    sim_p.world.set_block(bx + 2, by - 1, bz + 2, BlockId.WATER, record_delta=True)
    sim_p.world.set_block(bx + 2, by, bz + 2, BlockId.AIR, record_delta=True)

    probe_cases = [
        ("wood_hoe", (bx + 1, by - 1, bz), None, False),
        ("wheat_seed", (bx + 3, by - 1, bz), (bx + 2, by - 1, bz), True),
        ("minecart", (bx + 2, by + 1, bz + 1), (bx + 1, by - 1, bz), True),
        ("rowboat", (bx + 2, by - 1, bz + 2), (bx + 1, by - 1, bz), True),
    ]
    for item_id, bpos, tpos, expected in probe_cases:
        sim_p.inventory.hotbar[0] = ItemStack(item_id, 2)
        pp.active_hotbar = 0
        pred = sim_p.can_place_active_at(bpos, tpos)
        assert pred is expected, (item_id, pred, expected)
        evs_act = sim_p.step(0.05, InputState(secondary_pressed=True, place_block=bpos, target_block=tpos))
        acted = any(e.kind == EventKind.BLOCK_PLACED for e in evs_act)
        assert acted is pred, (item_id, pred, acted)
    # 인접 높이(ty - 1) 철로 위 광산 수레 초기 Y 일치 확인
    cart = next(v for v in sim_p.vehicles.values() if v.kind == "minecart")
    assert math.isclose(cart.pos.y, float(by) + 0.1, rel_tol=1e-5)

    # 웨이포인트 순간이동 AABB 안전성 검증 (z+1 돌 차단 및 전방위/상단 차단)
    sim_wp = _new_sim()
    wx, wz = 10, 10
    wy = 20
    sim_wp.structures.clear()
    for dx in range(-2, 3):
        for dz in range(-2, 3):
            for dy in range(0, 4):
                sim_wp.world.set_block(wx + dx, wy + dy, wz + dz, BlockId.AIR, record_delta=True)
    sim_wp.structures[(wx, wy, wz)] = StructureInstance("wp_s", "waypoint_obelisk", wx, wy, wz, activated=True)
    sim_wp.world.set_block(wx, wy, wz + 1, BlockId.STONE, record_delta=True)
    sim_wp.world.set_block(wx, wy + 1, wz + 1, BlockId.STONE, record_delta=True)
    res_wp, _ = sim_wp.teleport_to_waypoint("wp_s")
    assert res_wp.ok is True
    is_solid = default_solid_query(sim_wp.world, sim_wp._blocked_structure_cells())
    assert not collides_aabb(sim_wp.player.pos, 0.31, 1.75, is_solid)

    # 모든 측면 및 y+1 까지 차단 시 수직 탐색으로 안전 좌표 확보
    for ox, oz in ((0, 1), (0, -1), (1, 0), (-1, 0)):
        sim_wp.world.set_block(wx + ox, wy, wz + oz, BlockId.STONE, record_delta=True)
        sim_wp.world.set_block(wx + ox, wy + 1, wz + oz, BlockId.STONE, record_delta=True)
    sim_wp.world.set_block(wx, wy + 1, wz, BlockId.STONE, record_delta=True)
    sim_wp.world.set_block(wx, wy + 2, wz, BlockId.STONE, record_delta=True)
    res_wp2, _ = sim_wp.teleport_to_waypoint("wp_s")
    assert res_wp2.ok is True
    assert not collides_aabb(sim_wp.player.pos, 0.31, 1.75, is_solid)
    assert sim_wp.player.pos.y >= float(wy + 3)


def test_remediation_persistence_hardening_and_snapshot_isolation() -> None:
    """구조물/상자/드랍/플레이어 변조 방어 및 스냅샷 보관함 비별칭 복사를 검증한다."""
    sim = _new_sim()
    sim.chests["alias_ch"] = make_empty_chest()
    sim.chests["alias_ch"][0] = ItemStack("coal", 5)
    snap_live = sim.export_snapshot()
    sim.chests["alias_ch"][0].quantity = 99
    assert snap_live.chests["alias_ch"][0] is not None and snap_live.chests["alias_ch"][0].quantity == 5

    bad = WorldSnapshot(
        player={
            "level": 10**500,
            "xp": 10**500,
            "base_attack": 10**500,
            "base_defense": -5,
            "wood_gathered": 10**500,
            "metal_smelted": 10**500,
            "crops_harvested": 10**500,
            "fish_caught": 10**500,
            "raids_survived": 10**500,
        },
        structures=[
            StructureInstance("huge_x", "workbench", 10**400, 18, 0),
            StructureInstance("bool_y", "wood_wall", 0, True, 0),  # type: ignore[arg-type]
            StructureInstance("neg_hp", "wood_wall", 1, 18, 0, hp=-10, max_hp=160),
            StructureInstance("unhash", ["wood_wall"], 2, 18, 0),  # type: ignore[arg-type]
            StructureInstance("   ", "wood_wall", 3, 18, 0),
            StructureInstance("valid_s", "wood_wall", 4, 18, 0, hp=10**400, max_hp=10**400, is_open="yes", activated=1),  # type: ignore[arg-type]
            StructureInstance("c_bad", "chest", 5, 18, 0),
        ],
        chests={"c_bad": [ItemStack({"bad": 1}, 5)]},  # type: ignore[arg-type]
        drops=[
            {"drop_id": "d_10", "item_id": "berry", "quantity": 1, "pos": [0, 18, 0], "ttl": 10.0},
            {"drop_id": "d_10", "item_id": "coal", "quantity": 1, "pos": [0, 18, 0], "ttl": 10.0},
            {"drop_id": "d_11", "item_id": "torch", "quantity": 1, "pos": [0, 18, 0], "ttl": 10.0},
        ],
    )
    safe = SimulationEngine(sim.meta, snapshot=bad)
    assert safe.player.level == 1_000
    assert safe.player.xp == 1_000_000_000
    assert safe.player.base_attack == 100_000
    assert safe.player.base_defense == 0
    assert (
        safe.player.wood_gathered,
        safe.player.metal_smelted,
        safe.player.crops_harvested,
        safe.player.fish_caught,
        safe.player.raids_survived,
    ) == (1_000_000_000,) * 5
    # 변조 구조물 전부 제거되고 valid_s·c_bad 만 클램프/불리언 정규화되어 복원
    assert all(st.struct_id in {"valid_s", "c_bad"} for st in safe.structures.values() if not st.struct_id.startswith("loot_") and not st.struct_id.startswith("lt_"))
    vs = safe.structures[(4, 18, 0)]
    assert vs.max_hp == 1_000_000 and vs.hp == 1_000_000 and vs.is_open is False and vs.activated is False
    # 상자 unhashable 예외 없이 스킵
    assert safe.chests["c_bad"][0] is None
    # near_station OverflowError 없음
    assert safe.near_station("workbench") is False
    # 중복 drop_id 재발급
    dids = [d.drop_id for d in safe.drops]
    assert len(dids) == 3 and len(set(dids)) == 3
    assert safe._drop_seq >= 12


def test_remediation_defense_projectiles_traps_and_deposit_guards() -> None:
    """stone_wall 동적 피격, 투사체 차폐, 함정 쿨다운, 원거리 습격자 사거리, 보관 가드를 검증한다."""
    from voxel_frontier.game.entities import ProjectileEntity

    sim = _new_sim()
    px, pz = int(sim.player.pos.x), int(sim.player.pos.z)
    py = sim.world.get_surface_y(px, pz)
    sim.player.pos = Vec3(px + 0.5, float(py) + 0.05, pz + 0.5)
    sim.structures.clear()
    sim.monsters.clear()

    # stone_wall 동적 피격 및 내구도 차감
    stone_wall = StructureInstance("sw1", "stone_wall", px + 2, py, pz, hp=320, max_hp=320)
    sim.structures[(px + 2, py, pz)] = stone_wall
    golem = sim._spawn_monster("rock_golem", px + 3, pz, is_raider=True)
    assert golem is not None
    golem.pos = Vec3(px + 3.2, float(py) + 0.05, pz + 0.5)
    golem.attack_cooldown = 0.0
    evs_sw = sim.step(0.05, InputState())
    assert stone_wall.hp == 320 - ENEMIES["rock_golem"].atk
    assert any(e.kind == EventKind.STRUCTURE_DAMAGED and e.payload["structure_type"] == "stone_wall" for e in evs_sw)

    # 투사체가 stone_wall 에 차단되어 대상 피해를 주지 못함
    sim.monsters.clear()
    sim.projectiles.clear()
    sim.world.set_block(px + 2, py, pz, BlockId.AIR, record_delta=True)
    sim.world.set_block(px + 2, py + 1, pz, BlockId.AIR, record_delta=True)
    target = sim._spawn_monster("rock_golem", px + 4, pz, is_raider=False)
    assert target is not None
    target.pos = Vec3(px + 4.5, float(py) + 0.05, pz + 0.5)
    sim.projectiles.append(
        ProjectileEntity(
            proj_id="p_blk",
            owner="turret",
            pos=Vec3(px + 1.2, float(py) + 0.6, pz + 0.5),
            vel=Vec3(18.0, 0.0, 0.0),
            damage=18,
            ttl=1.0,
            color_hex="#38BDF8",
            apply_defense=False,
        )
    )
    for _ in range(10):
        sim.step(0.02, InputState())
    assert target.hp == ENEMIES["rock_golem"].max_hp
    assert sim.projectiles == []

    # 몬스터가 없어도 함정 쿨다운 감소
    sim.monsters.clear()
    trap = StructureInstance("tr1", "spike_trap", px, py, pz + 2, cooldown=1.0)
    sim.structures[(px, py, pz + 2)] = trap
    sim.step(0.05, InputState())
    assert trap.cooldown < 1.0

    # 원거리 습격자(crystal_wisp)는 3m 이상 떨어진 성벽을 근접 타격하지 않음
    sim.structures.clear()
    sim.structures[(px + 2, py, pz)] = StructureInstance("sw_rng", "stone_wall", px + 2, py, pz, hp=320, max_hp=320)
    wisp = sim._spawn_monster("crystal_wisp", px + 6, pz, is_raider=True)
    assert wisp is not None
    wisp.pos = Vec3(px + 5.8, float(py) + 0.05, pz + 0.5)
    wisp.attack_cooldown = 0.0
    evs_w = sim.step(0.05, InputState())
    assert sim.structures[(px + 2, py, pz)].hp == 320
    assert not any(e.kind == EventKind.STRUCTURE_DAMAGED for e in evs_w)

    # deposit_all_to_chest: 만료된 active_chest_id 원격 보관 차단 & 빈 백팩 메시지 구분
    far_chest = StructureInstance("far_c", "chest", px + 20, py, pz + 20)
    sim.structures[(px + 20, py, pz + 20)] = far_chest
    sim.chests["far_c"] = make_empty_chest()
    sim.active_chest_id = "far_c"
    sim.inventory.backpack[0] = ItemStack("coal", 3)
    res_remote = sim.deposit_all_to_chest("far_c")
    assert res_remote.ok is False and res_remote.reason == "toast.out_of_range"

    near_chest = StructureInstance("near_c", "chest", px + 1, py, pz)
    sim.structures[(px + 1, py, pz)] = near_chest
    sim.chests["near_c"] = make_empty_chest()
    sim.inventory.backpack = [None] * len(sim.inventory.backpack)
    res_empty = sim.deposit_all_to_chest("near_c")
    assert res_empty.ok is False
    assert res_empty.reason == "toast.backpack_empty"
    assert res_empty.data["chest_full"] is False


def test_iter3_elevated_turret_and_diagonal_sweep_and_raider_priority() -> None:
    """고지대 포탑 자폭 방지(고정 18 피해), 타 포탑/성벽/대각선 벽 차폐, 근접 플레이어 우선 공격을 검증한다."""
    from voxel_frontier.game import bosses, defense
    from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity

    sim = _new_sim(12345)
    for elev, hdist in ((1, 1.5), (1, 3.0), (2, 2.0), (2, 5.0), (3, 2.5)):
        for dt in (1 / 60, 1 / 30, 1 / 20):
            sim.structures.clear()
            sim.monsters.clear()
            sim.projectiles.clear()
            sim._proj_ignore_cells.clear()
            for x in range(0, 8):
                for y in range(18, 24):
                    sim.world.set_block(x, y, 0, BlockId.AIR, record_delta=False)
            sim.world.set_block(0, 17, 0, BlockId.STONE, record_delta=False)
            ty = 17 + elev
            sim.structures[(0, ty, 0)] = StructureInstance("t1", "arrow_turret", 0, ty, 0)
            golem = MonsterEntity("m1", "rock_golem", Vec3(0.5 + hdist, 17.05, 0.5), hp=95.0, max_hp=95.0)
            sim.monsters.append(golem)
            evs: list = []
            defense.update_turrets(sim, dt, evs)
            assert len(sim.projectiles) == 1, (elev, hdist, dt)
            for _ in range(120):
                if not sim.projectiles:
                    break
                bosses.update_projectiles(sim, dt, evs)
            assert golem.hp == 77.0, (elev, hdist, dt, golem.hp)
            assert not sim._proj_ignore_cells

    # 성벽·목재벽·닫힌 문·다른 포탑은 투사체를 차단해야 함 (전역 포탑 예외 금지)
    for btype in ("stone_wall", "wood_wall", "wood_door", "arrow_turret"):
        sim.structures.clear()
        sim.monsters.clear()
        sim.projectiles.clear()
        sim._proj_ignore_cells.clear()
        sim.structures[(0, 18, 0)] = StructureInstance("t_src", "arrow_turret", 0, 18, 0)
        sim.structures[(2, 19, 0)] = StructureInstance("blk", btype, 2, 19, 0, is_open=False, cooldown=99.0)
        sim.structures[(2, 18, 0)] = StructureInstance("blk2", btype, 2, 18, 0, is_open=False, cooldown=99.0)
        golem = MonsterEntity("m2", "rock_golem", Vec3(4.5, 18.05, 0.5), hp=95.0, max_hp=95.0)
        sim.monsters.append(golem)
        evs = []
        defense.update_turrets(sim, 0.02, evs)
        # 발사된 화살이 존재하더라도(또는 LOS 차단 시) 다른 포탑/성벽을 뚫고 명중하지 못해야 함
        p_blk = ProjectileEntity("pb", "turret", Vec3(0.5, 19.15, 0.5), Vec3(18.0, 0.0, 0.0), damage=18, ttl=1.0, color_hex="#38BDF8", apply_defense=False)
        sim._proj_ignore_cells[id(p_blk)] = (p_blk, (0, 18, 0))
        sim.projectiles.append(p_blk)
        for _ in range(40):
            bosses.update_projectiles(sim, 0.02, evs)
        assert golem.hp == 95.0, btype
        assert sim.projectiles == [] and not sim._proj_ignore_cells, btype

    # 대각선 모서리 벽 터널링 차단
    sim.structures.clear()
    sim.monsters.clear()
    sim.projectiles.clear()
    sim._proj_ignore_cells.clear()
    for y in (17, 18):
        sim.world.set_block(1, y, 1, BlockId.AIR, record_delta=False)
        sim.world.set_block(2, y, 2, BlockId.AIR, record_delta=False)
        sim.structures[(2, y, 1)] = StructureInstance(f"w1_{y}", "stone_wall", 2, y, 1)
        sim.structures[(1, y, 2)] = StructureInstance(f"w2_{y}", "stone_wall", 1, y, 2)
    golem_d = MonsterEntity("md", "rock_golem", Vec3(2.8, 17.05, 2.8), hp=95.0, max_hp=95.0)
    sim.monsters.append(golem_d)
    sim.projectiles.append(
        ProjectileEntity("pd", "turret", Vec3(1.8, 17.5, 1.8), Vec3(12.73, 0.0, 12.73), damage=18, ttl=1.0, color_hex="#38BDF8", apply_defense=False)
    )
    bosses.update_projectiles(sim, 0.05, [])
    assert golem_d.hp == 95.0 and sim.projectiles == []

    # 플레이어가 벽보다 습격자에 가까울 때 뒤쪽 성벽이 아닌 플레이어를 우선 공격
    sim.structures.clear()
    sim.monsters.clear()
    sim.player.pos = Vec3(3.7, 17.05, 0.5)
    sim.player.hp = 100.0
    sim.player.hit_inv_timer = 0.0
    wall = StructureInstance("wb", "stone_wall", 3, 17, 0, hp=320, max_hp=320)
    sim.structures[(3, 17, 0)] = wall
    gob = MonsterEntity("g1", "goblin", Vec3(4.5, 17.05, 0.5), hp=40.0, max_hp=40.0, is_raider=True)
    sim.monsters.append(gob)
    for _ in range(30):
        sim.step(0.05, InputState())
    assert sim.player.hp < 100.0
    assert wall.hp == 320


def test_iter3_farmland_plot_clicks_buffs_and_interact_edge_cases() -> None:
    """farmland_plot 상단 클릭 파종, FARMLAND 위 농지, 버프 정제, 스테일 탑승/프롬프트 안전성을 검증한다."""
    from voxel_frontier.game import lifestyle

    sim = _new_sim()
    p = sim.player
    px, pz = int(p.pos.x), int(p.pos.z)
    py = sim.world.get_surface_y(px, pz)
    p.pos = Vec3(px + 0.5, float(py) + 0.05, pz + 0.5)
    sim.structures.clear()
    sim.crops.clear()
    sim.vehicles.clear()
    sim.gravestones.clear()

    # app.py 레이캐스트 규약: place_block=(x, y+1, z), target_block=(x, y, z)
    sim.structures[(px + 1, py, pz)] = StructureInstance("fp1", "farmland_plot", px + 1, py, pz)
    sim.world.set_block(px + 1, py, pz, BlockId.AIR, record_delta=True)
    sim.inventory.hotbar[0] = ItemStack("wheat_seed", 5)
    p.active_hotbar = 0
    assert sim.can_place_active_at((px + 1, py + 1, pz), (px + 1, py, pz)) is True
    evs = sim.step(0.05, InputState(secondary_pressed=True, place_block=(px + 1, py + 1, pz), target_block=(px + 1, py, pz)))
    assert (px + 1, py, pz) in sim.crops
    assert sim.inventory.hotbar[0].quantity == 4
    assert any(e.kind == EventKind.BLOCK_PLACED for e in evs)

    # BlockId.FARMLAND 바로 위에 놓인 farmland_plot 파종 허용
    sim.world.set_block(px + 2, py - 1, pz, BlockId.FARMLAND, record_delta=True)
    sim.world.set_block(px + 2, py, pz, BlockId.AIR, record_delta=True)
    sim.structures[(px + 2, py, pz)] = StructureInstance("fp2", "farmland_plot", px + 2, py, pz)
    assert sim.can_place_active_at((px + 2, py, pz), (px + 2, py - 1, pz)) is True
    assert lifestyle.resolve_crop_plant_pos(sim, (px + 2, py, pz)) == (px + 2, py, pz)

    # 점유 농지(씨앗 미보유) vs 막힌 미점유 농지(씨앗 보유) 메시지 구분
    sim.structures.clear()
    sim.crops.clear()
    sim.structures[(px + 1, py, pz)] = StructureInstance("fp_occ", "farmland_plot", px + 1, py, pz)
    sim.crops[(px + 1, py, pz)] = CropState("wheat", px + 1, py, pz, growth=10.0, stage=0)
    sim.inventory.hotbar[0] = ItemStack("wood_sword", 1)
    res_occ, _ = sim.interact_nearest()
    assert res_occ.ok is False and res_occ.reason == "이미 작물이 심어진 농지입니다."

    sim.crops.clear()
    sim.world.set_block(px + 1, py, pz, BlockId.STONE, record_delta=True)
    sim.inventory.hotbar[0] = ItemStack("wheat_seed", 3)
    res_blk, _ = sim.interact_nearest()
    assert res_blk.ok is False and res_blk.reason == "작물을 심을 수 없는 위치입니다."

    # 스테일 riding_vehicle_id 는 보관함 상호작용을 삼키지 않고 정리됨
    sim.structures.clear()
    sim.structures[(px + 1, py, pz)] = StructureInstance("ch_st", "chest", px + 1, py, pz)
    p.riding_vehicle_id = "ghost_veh"
    res_ch, _ = sim.interact_nearest()
    assert p.riding_vehicle_id is None
    assert res_ch.ok is True and res_ch.data.get("station") == "chest"
    assert sim.nearest_interactable(float("nan")) is None

    # apply_timed_buff & update_buff_timers 비정상 값 정제
    assert lifestyle.apply_timed_buff(1.0, 0.0, float("nan"), 10.0) == (1.0, 0.0)
    assert lifestyle.apply_timed_buff(1.0, 0.0, 1.3, float("nan")) == (1.0, 0.0)
    assert lifestyle.apply_timed_buff(1.0, 0.0, float("inf"), 10.0) == (1.0, 0.0)
    assert lifestyle.apply_timed_buff(1.0, 0.0, 1.3, float("inf")) == (1.0, 0.0)
    assert lifestyle.apply_timed_buff(float("nan"), 5.0, 1.3, 10.0) == (1.3, 10.0)
    assert lifestyle.apply_timed_buff(1.0, 0.0, True, 10.0) == (1.0, 0.0)  # type: ignore[arg-type]
    for bad in (float("nan"), float("inf"), float("-inf"), True, -5.0):
        p.buff_attack_mult = 1.18
        p.buff_speed_mult = 1.25
        p.buff_attack_timer = bad  # type: ignore[assignment]
        p.buff_speed_timer = bad  # type: ignore[assignment]
        lifestyle.update_buff_timers(sim, 0.05)
        assert (p.buff_attack_mult, p.buff_attack_timer) == (1.0, 0.0)
        assert (p.buff_speed_mult, p.buff_speed_timer) == (1.0, 0.0)


def test_iter3_landmark_orphaned_crowns_persistence_and_waypoint_top() -> None:
    """유적 잘린 나무의 부유 수관 제거, 스냅샷 좌표/ID/상자/복제 방어, 웨이포인트 최상층(y=47) 탐색을 검증한다."""
    from voxel_frontier.game import landmarks, persistence
    from voxel_frontier.game.entities import DropEntity, MonsterEntity, ProjectileEntity

    # seed=5 loot_-8_-10, seed=999 loot_7_-6: 잘린 줄기의 sy+8 고아 수관이 완전히 제거됨
    for seed, cx, cz, removed_pts in (
        (5, -8, -10, [(-119, 26, -152), (-120, 26, -151), (-119, 26, -151), (-118, 26, -151), (-119, 26, -150)]),
        (999, 7, -6, [(119, 26, -90), (120, 26, -90), (121, 26, -90), (120, 26, -89), (120, 26, -91)]),
    ):
        s = _new_sim(seed)
        s.world.ensure_chunk(cx, cz)
        landmarks.populate_chunk_landmarks(s, [(cx, cz)])
        for pt in removed_pts:
            assert s.world.get_block(*pt) == BlockId.AIR, (seed, cx, cz, pt)

    # seed=9 loot_-2_-3: 외부 온전한 줄기 (0, -3) 보존 및 고아 수관 없음
    s9 = _new_sim(9)
    s9.world.ensure_chunk(-2, -3)
    landmarks.populate_chunk_landmarks(s9, [(-2, -3)])
    wx, wz = -2 * 16 + 8, -3 * 16 + 8
    sy9 = s9.world.get_terrain_surface_y(wx, wz)
    assert s9.world.get_block(wx, sy9 + 1, wz - 3) in (
        BlockId.WOOD_LOG,
        BlockId.PINE_LOG,
        BlockId.FROST_LOG,
        BlockId.CRYSTAL_LOG,
    )
    assert s9.world.get_block(wx, sy9 + 8, wz - 3) == BlockId.LEAVES

    # persistence: 1e308 좌표, _parse_seq 길이/값, drop_id 길이, 중복 struct_id, chests 키, structures 복제
    sim = _new_sim()
    sim._proj_ignore_cells[9999] = (
        ProjectileEntity("dummy", "turret", Vec3(0.0, 18.0, 0.0), Vec3(1.0, 0.0, 0.0), 18, 1.0, "#38BDF8"),
        (0, 18, 0),
    )
    sim.structures[(20, 18, 20)] = StructureInstance("exp_s", "workbench", 20, 18, 20, hp=100, max_hp=100)
    exp = sim.export_snapshot()
    sim.structures[(20, 18, 20)].hp = 1
    exp_st = next(st for st in exp.structures if st.struct_id == "exp_s")
    assert exp_st.hp == 100

    # export_snapshot 에서 변조된 drop.item_id / boss_phase 타입 예외 없음
    sim.drops.append(DropEntity("d_bad", {"bad": 1}, 1, Vec3(0.0, 18.0, 0.0)))  # type: ignore[arg-type]
    sim.monsters.append(MonsterEntity("boss_bad", "forest_guardian", Vec3(0.0, 18.0, 0.0), hp=100.0, max_hp=680.0, boss_phase="bad"))  # type: ignore[arg-type]
    exp2 = sim.export_snapshot()
    assert exp2.active_boss is not None and exp2.active_boss["boss_phase"] == 1
    assert all(d["drop_id"] != "d_bad" for d in exp2.drops)

    assert persistence._parse_seq("d_" + "9" * 500, "d_") == 0
    assert persistence._parse_seq("d_" + "9" * 4200, "d_") == 0
    assert persistence._parse_seq("d_12345", "d_") == 12345

    tampered = WorldSnapshot(
        player={"pos": [1e308, 18.0, 0.0], "respawn_anchor": [-1e308, 18.0, 0.0]},
        structures=[
            StructureInstance("dup_id", "workbench", 1, 18, 1),
            StructureInstance("dup_id", "chest", 2, 18, 2),
            StructureInstance("  chest_ws  ", "chest", 3, 18, 3),
        ],
        chests={
            123: [ItemStack("berry", 1)],  # type: ignore[dict-item]
            "   ": [ItemStack("berry", 1)],
            "  chest_ws  ": [ItemStack("coal", 4)],
        },
        drops=[
            {"drop_id": "d_" + "9" * 500, "item_id": "berry", "quantity": 1, "pos": [0.0, 18.0, 0.0], "ttl": 10.0},
            {"drop_id": "d_far", "item_id": "berry", "quantity": 1, "pos": [1e308, 18.0, 0.0], "ttl": 10.0},
        ],
        active_boss={"entity_id": "boss_" + "9" * 500, "enemy_id": "forest_guardian", "pos": [0.0, 18.0, 0.0], "hp": 100.0, "max_hp": 680.0},
    )
    sim.structures.clear()
    sim.chests.clear()
    sim.drops.clear()
    sim.monsters.clear()
    persistence.restore_snapshot(sim, tampered)
    assert sim._proj_ignore_cells == {}
    assert abs(sim.player.pos.x) < 1_000_000
    assert sim.near_station("workbench") is True
    assert sum(1 for st in sim.structures.values() if st.struct_id == "dup_id") == 1
    assert "chest_ws" in sim.chests and "  chest_ws  " not in sim.chests
    assert 123 not in sim.chests and "   " not in sim.chests
    assert sim._drop_seq < 1_000_000_000
    assert sim._mob_seq < 1_000_000_000
    assert len(sim.drops) == 1 and len(sim.drops[0].drop_id) <= 64 and sim.drops[0].drop_id != "d_far"
    assert len(sim.monsters) == 1 and len(sim.monsters[0].entity_id) <= 64

    # 웨이포인트 수직 착지 탐색이 y = WORLD_HEIGHT - 1 (47) 을 건너뛰지 않음
    wp_sim = _new_sim()
    wx_t, wz_t, wy_t = 12, 12, WORLD_HEIGHT - 2
    wp_sim.structures.clear()
    for ox, oz in ((0, 1), (0, -1), (1, 0), (-1, 0)):
        wp_sim.world.set_block(wx_t + ox, wy_t, wz_t + oz, BlockId.STONE, record_delta=True)
        wp_sim.world.set_block(wx_t + ox, wy_t + 1, wz_t + oz, BlockId.STONE, record_delta=True)
    wp_sim.world.set_block(wx_t, wy_t + 1, wz_t, BlockId.AIR, record_delta=True)
    wp_sim.structures[(wx_t, wy_t, wz_t)] = StructureInstance("wp_top", "waypoint_obelisk", wx_t, wy_t, wz_t, activated=True)
    res_top, _ = wp_sim.teleport_to_waypoint("wp_top")
    assert res_top.ok is True
    assert math.isclose(wp_sim.player.pos.y, float(WORLD_HEIGHT - 1) + 0.05, rel_tol=1e-5)


def test_iter4_raider_slab_intersection_and_proj_ignore_strong_ref() -> None:
    """습격자 XZ 선분-셀 교차 판정(측면·복도 벽 오탐 방지) 및 포탑 예외 강한 참조/즉시 정리를 검증한다."""
    from voxel_frontier.data.catalog import ENEMIES
    from voxel_frontier.game import bosses, defense
    from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity
    from voxel_frontier.game.simulation import PLAYER_HALF_W, PLAYER_HEIGHT
    from voxel_frontier.world.physics import collides_aabb, default_solid_query

    sim = _new_sim(3)
    ty = 21
    for x in range(-4, 8):
        for z in range(-4, 8):
            sim.world.set_block(x, 20, z, BlockId.STONE, record_delta=False)
            for y in range(ty, WORLD_HEIGHT):
                sim.world.set_block(x, y, z, BlockId.AIR, record_delta=False)

    # 1) px=3.69 & 접지 코너 (3.6, ty+0.05, 1.32): 더 가까운 플레이어를 두고 뒤쪽 성벽을 치지 않음
    sim.structures.clear()
    sim.monsters.clear()
    sim.projectiles.clear()
    wall = StructureInstance("wb", "stone_wall", 3, ty, 0, hp=320, max_hp=320)
    sim.structures[(3, ty, 0)] = wall
    gob = MonsterEntity("gb1", "goblin", Vec3(4.5, float(ty), 0.5), hp=48.0, max_hp=48.0, attack_cooldown=0.0, is_raider=True)
    sim.player.pos = Vec3(3.69, float(ty) + 0.05, 0.5)
    sim.player.hp = 100.0
    sim.player.base_defense = 0
    sim.player.hit_inv_timer = 0.0
    assert defense.find_blocking_defense_structure(sim, gob, -1.0, 0.0, 1.9) is None

    is_solid = default_solid_query(sim.world, sim._blocked_structure_cells())
    sim.player.pos = Vec3(3.6, float(ty) + 0.05, 1.32)
    gob_corner = MonsterEntity("gbc", "goblin", Vec3(4.5, float(ty), 0.9), hp=48.0, max_hp=48.0, attack_cooldown=0.0, is_raider=True)
    assert not collides_aabb(sim.player.pos, PLAYER_HALF_W, PLAYER_HEIGHT, is_solid)
    assert not collides_aabb(gob_corner.pos, 0.31, ENEMIES["goblin"].size[1], is_solid)
    assert defense.find_blocking_defense_structure(sim, gob_corner, -0.9, 0.42, 1.9) is None

    # 2) 대각선 p_off=0.2, m_off=1.0 (4사분면 전체)
    for sx, sz in ((1.0, 1.0), (-1.0, 1.0), (1.0, -1.0), (-1.0, -1.0)):
        sim.player.pos = Vec3(3.5 + sx * 0.2, float(ty) + 0.05, 0.5 + sz * 0.2)
        gob_d = MonsterEntity("gbd", "goblin", Vec3(3.5 + sx * 1.0, float(ty), 0.5 + sz * 1.0), hp=48.0, max_hp=48.0, is_raider=True)
        assert defense.find_blocking_defense_structure(sim, gob_d, -sx * 0.7071, -sz * 0.7071, 1.9) is None

    # 3) 평행 복도 벽 CASE1 / CASE2 / CASE3 / CASE5: 벽은 무피해, 플레이어만 피격
    for label, walls, p_xz, eid, m_xz, ticks in (
        ("CASE1", [(0, 0)], (1.31, 0.5), "rock_golem", (1.37, 2.4), 1),
        ("CASE2", [(0, 0), (0, 1)], (1.37, 0.5), "goblin", (1.37, 2.9), 40),
        ("CASE3", [(0, 0), (0, 1)], (1.55, 0.5), "goblin", (1.55, 2.9), 40),
        ("CASE5", [(0, 0), (0, 1)], (1.55, 0.5), "crystal_wisp", (1.55, 2.9), 40),
    ):
        sim.structures.clear()
        sim.monsters.clear()
        sim.projectiles.clear()
        ws = []
        for idx, (wx0, wz0) in enumerate(walls):
            ws0 = StructureInstance(f"w_{idx}", "stone_wall", wx0, ty, wz0, hp=320, max_hp=320)
            sim.structures[(wx0, ty, wz0)] = ws0
            ws.append(ws0)
        sim.player.pos = Vec3(p_xz[0], float(ty), p_xz[1])
        sim.player.hp = 100.0
        sim.player.base_defense = 0
        sim.player.hit_inv_timer = 0.0
        edef = ENEMIES[eid]
        mob = MonsterEntity(label, eid, Vec3(m_xz[0], float(ty), m_xz[1]), hp=float(edef.max_hp), max_hp=float(edef.max_hp), attack_cooldown=0.0, is_raider=True)
        sim.monsters.append(mob)
        for _ in range(ticks):
            bosses.update_monsters(sim, 0.05, [])
            bosses.update_projectiles(sim, 0.05, [])
        assert all(w.hp == 320 for w in ws), (label, [w.hp for w in ws])
        assert sim.player.hp < 100.0, (label, sim.player.hp, mob.pos.to_list())

    # 4) 정면 차폐는 여전히 벽을 공격 대상으로 반환
    sim.structures.clear()
    front_wall = StructureInstance("wf", "stone_wall", 2, ty, 0, hp=320, max_hp=320)
    sim.structures[(2, ty, 0)] = front_wall
    sim.player.pos = Vec3(0.5, float(ty), 0.5)
    golem_f = MonsterEntity("rgf", "rock_golem", Vec3(3.2, float(ty), 0.5), hp=95.0, max_hp=95.0, is_raider=True)
    assert defense.find_blocking_defense_structure(sim, golem_f, -1.0, 0.0, 1.9) is front_wall

    # 5) _proj_ignore_cells 강한 참조: 몬스터 없어도 update_turrets() 최상단에서 즉시 정리
    sim.structures.clear()
    sim.monsters.clear()
    sim.projectiles.clear()
    sim._proj_ignore_cells.clear()
    sim.structures[(0, ty, 0)] = StructureInstance("t0", "arrow_turret", 0, ty, 0)
    target = MonsterEntity("mt", "rock_golem", Vec3(3.5, float(ty), 0.5), hp=95.0, max_hp=95.0)
    sim.monsters.append(target)
    defense.update_turrets(sim, 0.05, [])
    assert len(sim.projectiles) == 1 and len(sim._proj_ignore_cells) == 1
    orig_proj = sim.projectiles[0]
    stored_ref, stored_cell = sim._proj_ignore_cells[id(orig_proj)]
    assert stored_ref is orig_proj and stored_cell == (0, ty, 0)

    # 외부 clear 후 몬스터 없음 -> update_turrets 1회만으로 스테일 항목 제거
    sim.projectiles.clear()
    sim.monsters.clear()
    defense.update_turrets(sim, 0.05, [])
    assert sim._proj_ignore_cells == {}

    # 외부 clear 후 id() 재사용 시도 -> update_projectiles 최상단 정리로 터널링 차단
    sim.structures[(0, ty, 0)] = StructureInstance("t1", "arrow_turret", 0, ty, 0)
    t_mob = MonsterEntity("mt2", "rock_golem", Vec3(3.5, float(ty), 0.5), hp=95.0, max_hp=95.0)
    sim.monsters.append(t_mob)
    defense.update_turrets(sim, 0.05, [])
    old_id = id(sim.projectiles[0])
    sim.projectiles.clear()
    ext_proj = ProjectileEntity("ext", "turret", Vec3(0.5, float(ty) + 0.5, 0.5), Vec3(18.0, 0.0, 0.0), damage=18, ttl=1.0, color_hex="#38BDF8", apply_defense=False)
    sim.projectiles.append(ext_proj)
    bosses.update_projectiles(sim, 0.02, [])
    assert old_id not in sim._proj_ignore_cells
    assert sim.projectiles == []
    assert t_mob.hp == 95.0


def test_iter4_landmarks_6conn_bfs_and_uncapped_trunk() -> None:
    """유적 6-연결 BFS 수관 가지치기(인접 온전한 나무 보존) 및 sy+12 상한 제거를 검증한다."""
    from collections import deque
    from voxel_frontier.game import landmarks
    from voxel_frontier.world.chunk import WorldMap

    dirs6 = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))
    dirs26 = tuple(
        (dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1) if (dx, dy, dz) != (0, 0, 0)
    )

    def connected(world: WorldMap, start: tuple[int, int, int], dirs: tuple[tuple[int, int, int], ...]) -> bool:
        q = deque([start])
        seen = {start}
        while q and len(seen) <= 300:
            x, y, z = q.popleft()
            for dx, dy, dz in dirs:
                nc = (x + dx, y + dy, z + dz)
                if nc in seen or not (1 <= nc[1] < WORLD_HEIGHT):
                    continue
                b = world.get_block_if_loaded(*nc)
                if b == BlockId.WOOD_LOG:
                    return True
                if b == BlockId.LEAVES:
                    seen.add(nc)
                    q.append(nc)
        return False

    # 기존 결함 재현 시드/유적 모두 6-연결·26-연결 신규 고아 0개 및 부유 원목 0개
    for seed, cx, cz in ((2, -5, 12), (3, 0, -4), (999, 0, -9), (4242, -5, -8)):
        wb = WorldMap(seed)
        wb.ensure_chunk(cx, cz)
        sa = _new_sim(seed)
        sa.world.ensure_chunk(cx, cz)
        landmarks.populate_chunk_landmarks(sa, [(cx, cz)])
        wx, wz = cx * 16 + 8, cz * 16 + 8
        corners = {(wx + ox, wz + oz) for ox, oz in ((-2, -2), (2, -2), (-2, 2), (2, 2))}
        for y in range(1, WORLD_HEIGHT):
            for z in range(wz - 8, wz + 9):
                for x in range(wx - 8, wx + 9):
                    after = sa.world.get_block_if_loaded(x, y, z)
                    if after == BlockId.WOOD_LOG and (x, z) not in corners:
                        assert sa.world.get_block_if_loaded(x, y - 1, z) != BlockId.AIR, (seed, cx, cz, x, y, z)
                    if after == BlockId.LEAVES:
                        if connected(wb, (x, y, z), dirs6):
                            assert connected(sa.world, (x, y, z), dirs6), (seed, cx, cz, x, y, z, "6conn")
                        if connected(wb, (x, y, z), dirs26):
                            assert connected(sa.world, (x, y, z), dirs26), (seed, cx, cz, x, y, z, "26conn")

    # seed=2 lm=(-5, 12) 인접 생존 나무 (-1, 1..5, -3) 의 수관은 잘려나가지 않음
    wb2 = WorldMap(2)
    wb2.ensure_chunk(-5, 12)
    sa2 = _new_sim(2)
    sa2.world.ensure_chunk(-5, 12)
    landmarks.populate_chunk_landmarks(sa2, [(-5, 12)])
    wx2, wz2 = -5 * 16 + 8, 12 * 16 + 8
    tx2, tz2 = wx2 - 1, wz2 - 3
    for y in range(1, WORLD_HEIGHT):
        if wb2.get_block_if_loaded(tx2, y, tz2) == BlockId.WOOD_LOG:
            for dx, dy, dz in dirs6:
                nx, ny, nz = tx2 + dx, y + dy, tz2 + dz
                if wx2 - 2 <= nx <= wx2 + 2 and wz2 - 2 <= nz <= wz2 + 2:
                    continue
                if wb2.get_block_if_loaded(nx, ny, nz) == BlockId.LEAVES:
                    assert sa2.world.get_block_if_loaded(nx, ny, nz) == BlockId.LEAVES, (nx, ny, nz)

    # seed=5 loot_-8_-10 분리 수관(y=26) 제거 유지
    s5 = _new_sim(5)
    s5.world.ensure_chunk(-8, -10)
    landmarks.populate_chunk_landmarks(s5, [(-8, -10)])
    for pt in ((-119, 26, -152), (-120, 26, -151), (-119, 26, -151), (-118, 26, -151), (-119, 26, -150)):
        assert s5.world.get_block(*pt) == BlockId.AIR, pt

    # 합성 sy+7 높이 6칸 숲 나무(sy+12 까지 도달): 잔존 원목 및 부유 잎사귀 0개
    ss = _new_sim(5)
    cx_s, cz_s = -8, -10
    ss.world.ensure_chunk(cx_s, cz_s)
    wx_s, wz_s = cx_s * 16 + 8, cz_s * 16 + 8
    sy_s = ss.world.get_terrain_surface_y(wx_s, wz_s)
    for y in range(sy_s + 7, sy_s + 13):
        ss.world.set_block(wx_s, y, wz_s, BlockId.WOOD_LOG, record_delta=False)
    top_l = sy_s + 12
    for dy in (-1, 0, 1, 2):
        rad = 2 if dy <= 0 else 1
        for dz in range(-rad, rad + 1):
            for dx in range(-rad, rad + 1):
                if dy == 2 and abs(dx) + abs(dz) > 1:
                    continue
                if dy == -1 and abs(dx) == 2 and abs(dz) == 2:
                    continue
                if (dx, dy, dz) != (0, 0, 0) and ss.world.get_block(wx_s + dx, top_l + dy, wz_s + dz) == BlockId.AIR:
                    ss.world.set_block(wx_s + dx, top_l + dy, wz_s + dz, BlockId.LEAVES, record_delta=False)
    landmarks.populate_chunk_landmarks(ss, [(cx_s, cz_s)])
    assert ss.world.get_block(wx_s, sy_s + 12, wz_s) == BlockId.AIR
    for y in range(sy_s + 11, min(WORLD_HEIGHT, sy_s + 15)):
        for dz in range(-2, 3):
            for dx in range(-2, 3):
                assert ss.world.get_block(wx_s + dx, y, wz_s + dz) != BlockId.LEAVES, (dx, y, dz)


def test_iter4_step_dt_guard_persistence_and_hypot() -> None:
    """step(dt) 비정상 값 방어, 차량/묘비 1e308 차단, chest 키 선착순 보존, 3D math.hypot 안전성을 검증한다."""
    from voxel_frontier.game import defense
    from voxel_frontier.game.entities import MonsterEntity, VehicleEntity

    sim = _new_sim()
    base_play = sim.play_seconds
    base_ooc = sim.player.out_of_combat_timer
    for bad_dt in (float("nan"), float("inf"), float("-inf"), True, False, -0.1, "bad"):
        assert sim.step(bad_dt, InputState()) == []  # type: ignore[arg-type]
        assert sim.play_seconds == base_play
        assert sim.player.out_of_combat_timer == base_ooc
    # dt=0.0 은 정상 동작 유지
    sim.step(0.0, InputState())
    assert math.isfinite(sim.play_seconds)

    # PLAYING 상태에서 비정상 dt는 대기 이벤트 비우기, 비-PLAYING 에서는 빈 리스트 유지
    sim._pending_events.append(make_event(EventKind.TOAST, text="pending"))
    drained = sim.step(float("nan"), InputState())
    assert len(drained) == 1 and sim._pending_events == []
    sim._pending_events.append(make_event(EventKind.TOAST, text="paused_pending"))
    sim.mode = GameMode.PAUSED
    assert sim.step(float("nan"), InputState()) == []
    assert len(sim._pending_events) == 1

    # persistence: 중복 공백 패딩 chest 키 선착순 보존 및 gravestones/vehicles 1e308 차단
    snap = WorldSnapshot(
        player={"pos": [0.5, 18.0, 0.5]},
        structures=[StructureInstance("c_keep", "chest", 1, 18, 1)],
        chests={
            "c_keep": [ItemStack("iron_ingot", 5)],
            "  c_keep  ": [ItemStack("berry", 1)],
        },
        gravestones=[
            {"stone_id": "g_far", "pos": [1e308, 18.0, 0.0], "items": [{"item_id": "berry", "quantity": 1}]},
            {"stone_id": "g_ok", "pos": [2.0, 18.0, 2.0], "items": [{"item_id": "berry", "quantity": 2}]},
        ],
        vehicles=[
            {"vehicle_id": "v_far", "kind": "rowboat", "pos": [1e308, 14.0, 0.0], "yaw": 0.0},
            {"vehicle_id": "v_ok", "kind": "rowboat", "pos": [3.0, 14.0, 0.0], "yaw": 0.0},
        ],
        riding_vehicle_id="v_far",
    )
    restored = SimulationEngine(sim.meta, snapshot=snap)
    assert restored.chests["c_keep"][0] == ItemStack("iron_ingot", 5)
    assert len(restored.gravestones) == 1 and restored.gravestones[0].pos.x == 2.0
    assert "v_far" not in restored.vehicles and "v_ok" in restored.vehicles
    assert restored.player.riding_vehicle_id is None
    assert abs(restored.player.pos.x) < 100.0

    # 런타임 1e308 탈것 회수 및 포탑 타겟 계산 시 OverflowError 없음
    restored.vehicles["v_rt"] = VehicleEntity("v_rt", "rowboat", Vec3(1e308, 14.0, 0.0))
    res_rec = restored.reclaim_vehicle("v_rt")
    assert res_rec.ok is False and res_rec.reason == "toast.out_of_range"

    restored.structures.clear()
    restored.monsters.clear()
    restored.projectiles.clear()
    restored.structures[(0, 18, 0)] = StructureInstance("t_hyp", "arrow_turret", 0, 18, 0)
    restored.monsters.append(MonsterEntity("m_far", "rock_golem", Vec3(1e308, 18.0, 0.0), hp=95.0, max_hp=95.0))
    defense.update_turrets(restored, 0.05, [])
    assert restored.projectiles == []
