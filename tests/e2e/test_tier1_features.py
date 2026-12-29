"""Tier 1 기능 검증 스위트 (8개 영역 × 6개 격리 테스트 = 48개).

TEST_INFRA.md §5.1 및 PROJECT.md §5(상호 호환 조정 계약 포함)를 기준으로 작성한다.
미구현 계약은 완화하거나 skip/xfail 하지 않고 엄격한 assert로 검증한다.
"""

from __future__ import annotations

import math
from pathlib import Path
import struct
import wave

import pytest

from voxel_frontier.audio.synth import ensure_audio_assets
from voxel_frontier.core.config import resolve_runtime_root
from voxel_frontier.core.events import EventKind
from voxel_frontier.core.math_utils import deterministic_seed
from voxel_frontier.core.types import (
    CURRENT_SCHEMA_VERSION,
    ActionResult,
    BiomeId,
    BlockId,
    DayPhase,
    GameMode,
    InputState,
    ItemStack,
    Vec3,
)
from voxel_frontier.data.catalog import (
    BIOMES,
    ENEMIES,
    ITEMS,
    RECIPE_MAP,
    RECIPES,
    SKILLS,
    STRUCTURES,
    load_i18n,
)
from voxel_frontier.game.combat import compute_damage, compute_mine_time
from voxel_frontier.game.crafting import can_craft
from voxel_frontier.game.day_night import DayNightClock
from voxel_frontier.game.entities import CropState
from voxel_frontier.game.inventory import InventoryState
from voxel_frontier.game.save_store import SaveStore, WorldSnapshot
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.generator import WorldGenerator
from voxel_frontier.world.mesher import build_chunk_mesh
from voxel_frontier.world.physics import (
    default_solid_query,
    is_in_water,
    move_and_collide,
    raycast_voxel,
)

from .conftest import (
    DEFAULT_SEED,
    SEED_4242_BIOME_DRY_POS,
    SEED_4242_LANDMARK_CHUNKS,
    SEED_4242_SPAWN_Y,
    SEED_4242_TREE_RUIN_POS,
    SEED_4242_WATER_SURFACE,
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


# ---------------- 1. 월드 / 바이옴 / 랜드마크 (6) ----------------


@pytest.mark.uncached_world
def test_t1_world_generator_determinism_and_seed_variance() -> None:
    """동일 시드는 비트 단위로 동일하고, 다른 시드는 지형 버퍼가 달라야 한다."""
    g1 = WorldGenerator(DEFAULT_SEED)
    g2 = WorldGenerator(DEFAULT_SEED)
    g3 = WorldGenerator(DEFAULT_SEED + 17)
    buf1 = g1.generate_chunk_blocks(0, 0)
    buf2 = g2.generate_chunk_blocks(0, 0)
    buf3 = g3.generate_chunk_blocks(0, 0)
    assert buf1 == buf2
    assert buf1 != buf3
    assert g1.sample_biome(0, 0) == g2.sample_biome(0, 0)


def test_t1_biomes_catalog_and_crystal_distance_gate() -> None:
    """4개 바이옴의 기본 색상/키가 유효하며 고대 수정 지대는 원점 거리 게이트를 지킨다."""
    assert set(BIOMES) == {
        BiomeId.MEADOW_RIVER,
        BiomeId.FOREST,
        BiomeId.ROCK_SNOW_MOUNTAIN,
        BiomeId.ANCIENT_CRYSTAL,
    }
    for bdef in BIOMES.values():
        assert bdef.ground_color.startswith("#") and len(bdef.ground_color) == 7
        assert bdef.name_key.startswith("biome.")
    gen = WorldGenerator(DEFAULT_SEED)
    cx, cz = SEED_4242_BIOME_DRY_POS["ancient_crystal"]
    assert math.hypot(cx, cz) >= 88.0
    assert gen.sample_biome(cx, cz) == BiomeId.ANCIENT_CRYSTAL
    for x in range(-40, 41, 8):
        for z in range(-40, 41, 8):
            assert gen.sample_biome(x, z) != BiomeId.ANCIENT_CRYSTAL


def test_t1_chunk_mesher_culling_ao_and_water_faces() -> None:
    """청크 메셔가 고체·수면 버퍼를 분리 생성하고 AO 색상과 수면 측면을 포함한다."""
    wm = WorldMap(DEFAULT_SEED)
    # (0,0) 주변은 고체 지형만 존재하고 (-1,0) 청크에는 강 수면이 포함된다.
    wm.ensure_chunk(0, 0)
    wm.ensure_chunk(-1, 0)
    solid_only = build_chunk_mesh(wm, 0, 0)
    assert len(solid_only.solid.vertices) > 0
    assert len(solid_only.solid.triangles) > 0
    assert len(solid_only.solid.colors) == len(solid_only.solid.vertices)
    # 노출면 컬링으로 전체 16×16×48 큐브보다 정점 수가 훨씬 적어야 한다.
    assert len(solid_only.solid.vertices) < 16 * 16 * 20 * 24

    wx, wy, wz = SEED_4242_WATER_SURFACE
    # 수면 옆 블록을 공기로 비워 측면 수면 페이스가 생성되도록 확인
    wm.set_block(wx + 1, wy, wz, BlockId.AIR, record_delta=False)
    water_mesh = build_chunk_mesh(wm, -1, 0)
    assert len(water_mesh.water.vertices) > 0
    assert len(water_mesh.water.triangles) > 0


def test_t1_world_map_get_terrain_surface_y_skips_trees() -> None:
    """get_terrain_surface_y는 나뭇잎과 나무 기둥(WOOD_LOG)을 모두 건너뛰고 실제 지표를 반환한다."""
    wm = WorldMap(DEFAULT_SEED)
    tx, tz = SEED_4242_TREE_RUIN_POS
    assert hasattr(wm, "get_terrain_surface_y"), "WorldMap.get_terrain_surface_y 계약 누락"
    raw_sy = wm.get_surface_y(tx, tz)
    terrain_sy = wm.get_terrain_surface_y(tx, tz)
    assert raw_sy == 20
    assert terrain_sy == 16
    assert wm.get_block(tx, terrain_sy - 1, tz) == BlockId.GRASS


def test_t1_landmarks_distinct_loot_between_meadow_and_forest() -> None:
    """초원(meadow_river)과 숲(forest) 유적 보물 상자는 서로 다른 루트 구성을 가져야 한다."""
    sim = make_sim()
    (m_cx, m_cz), _ = SEED_4242_LANDMARK_CHUNKS["meadow_river"]
    (f_cx, f_cz), _ = SEED_4242_LANDMARK_CHUNKS["forest"]
    meadow_chest_id = f"loot_{m_cx},{m_cz}"
    forest_chest_id = f"loot_{f_cx},{f_cz}"
    # 기존 구현은 loot_{cx}_{cz} 키를 사용한다.
    m_key = meadow_chest_id if meadow_chest_id in sim.chests else f"loot_{m_cx}_{m_cz}"
    f_key = forest_chest_id if forest_chest_id in sim.chests else f"loot_{f_cx}_{f_cz}"
    assert m_key in sim.chests
    assert f_key in sim.chests
    m_items = {s.item_id: s.quantity for s in sim.chests[m_key] if s is not None}
    f_items = {s.item_id: s.quantity for s in sim.chests[f_key] if s is not None}
    assert m_items != f_items, f"초원과 숲 유적 전리품이 동일함: {m_items}"

    # 나무 위 유적(-40, -40)도 나무 기둥 위(y>=20)가 아닌 지형 표면 높이에 배치되어야 한다.
    ruin_chest = next(
        (st for st in sim.structures.values() if st.struct_id in ("loot_-3_-3", "loot_-3,-3")),
        None,
    )
    assert ruin_chest is not None
    assert ruin_chest.y <= 17, f"유적 상자가 나무 꼭대기(y={ruin_chest.y})에 생성됨"


def test_t1_landmark_proximity_discovery_not_on_chunk_gen() -> None:
    """랜드마크 발견 알림과 discovered_landmarks 기록은 청크 생성이 아니라 근접 시 발생해야 한다."""
    sim = make_sim()
    assert hasattr(sim.player, "discovered_landmarks"), "PlayerState.discovered_landmarks 누락"
    # 스폰 직후 원거리 유적은 아직 발견되지 않아야 한다.
    (_, (fx, fz)) = SEED_4242_LANDMARK_CHUNKS["forest"]
    assert f"2,1" not in sim.player.discovered_landmarks
    # 숲 유적 근처로 이동 후 step 진행하면 발견 기록 + 토스트 이벤트 발생
    sy = sim.world.get_surface_y(fx, fz)
    sim.player.pos = Vec3(fx + 0.5, float(sy) + 0.2, fz + 2.0)
    events = step_sim(sim, 0.1)
    assert "2,1" in sim.player.discovered_landmarks
    toasts = [ev.payload.get("text", "") for ev in find_events(events, EventKind.TOAST.value)]
    assert any("유적" in t and (str(fx) in t or str(fz) in t) for t in toasts)


# ---------------- 2. 물리 / 채굴 / 건축 (6) ----------------


def test_t1_physics_gravity_jump_and_wall_stop() -> None:
    """AABB 이동은 중력 낙하, 점프 상승, 고체 벽 충돌 정지를 정확히 수행한다."""
    wm = WorldMap(DEFAULT_SEED)
    sy = SEED_4242_SPAWN_Y
    wm.set_block(2, sy, 0, BlockId.STONE, record_delta=False)
    wm.set_block(2, sy + 1, 0, BlockId.STONE, record_delta=False)
    is_solid = default_solid_query(wm)
    pos = Vec3(0.5, float(sy) + 1.5, 0.5)
    vel = Vec3(0.0, 0.0, 0.0)
    for _ in range(30):
        vel.y -= 24.0 * 0.05
        move_and_collide(pos, vel, 0.05, 0.31, 1.75, is_solid)
    assert abs(pos.y - float(sy)) < 0.1
    # 벽 쪽으로 전진 시 x=2 벽을 통과하지 못한다.
    vel.x = 6.0
    for _ in range(20):
        move_and_collide(pos, vel, 0.05, 0.31, 1.75, is_solid)
    assert pos.x <= 2.0 - 0.31 + 0.02


def test_t1_physics_water_buoyancy_and_swim_speed() -> None:
    """물속 판정이 정확하고 지상 이동 대비 수영 속도가 감속된다(약 0.68x)."""
    sim_land = make_sim(slot_id="land_swim")
    sim_water = make_sim(slot_id="in_water")
    wx, wy, wz = SEED_4242_WATER_SURFACE
    sim_water.player.pos = Vec3(wx + 0.5, float(wy) - 0.2, wz + 0.5)
    assert is_in_water(sim_water.player.pos, 1.75, sim_water.world)

    inp = InputState(move_forward=1.0, camera_yaw_deg=0.0)
    land_x0, land_z0 = sim_land.player.pos.x, sim_land.player.pos.z
    water_x0, water_z0 = sim_water.player.pos.x, sim_water.player.pos.z
    step_sim(sim_land, 0.2, inp=inp)
    step_sim(sim_water, 0.2, inp=inp)
    land_dist = math.hypot(sim_land.player.pos.x - land_x0, sim_land.player.pos.z - land_z0)
    water_dist = math.hypot(sim_water.player.pos.x - water_x0, sim_water.player.pos.z - water_z0)
    assert land_dist > 0.5
    assert 0.0 < water_dist < land_dist * 0.85


def test_t1_raycast_voxel_extra_targets_and_include_water() -> None:
    """DDA 레이캐스트는 일반 블록 법선, extra_targets 구조물, include_water 수면을 모두 판정한다."""
    wm = WorldMap(DEFAULT_SEED)
    sy = SEED_4242_SPAWN_Y
    wm.set_block(3, sy, 0, BlockId.STONE, record_delta=False)
    hit = raycast_voxel(Vec3(0.5, sy + 0.5, 0.5), Vec3(1.0, 0.0, 0.0), 6.0, wm)
    assert hit is not None
    assert hit.block_pos == (3, sy, 0)
    assert hit.normal == (-1, 0, 0)

    hit_extra = raycast_voxel(
        Vec3(0.5, sy + 0.5, 0.5),
        Vec3(1.0, 0.0, 0.0),
        6.0,
        wm,
        extra_targets={(2, sy, 0)},
    )
    assert hit_extra is not None and hit_extra.block_pos == (2, sy, 0)

    wx, wy, wz = SEED_4242_WATER_SURFACE
    wm.ensure_chunk(wx >> 4, wz >> 4)
    hit_no_water = raycast_voxel(
        Vec3(wx + 0.5, wy + 2.5, wz + 0.5),
        Vec3(0.0, -1.0, 0.0),
        5.0,
        wm,
        include_water=False,
    )
    hit_water = raycast_voxel(
        Vec3(wx + 0.5, wy + 2.5, wz + 0.5),
        Vec3(0.0, -1.0, 0.0),
        5.0,
        wm,
        include_water=True,
    )
    assert hit_water is not None and hit_water.block_pos == (wx, wy, wz)
    assert hit_no_water is None or hit_no_water.block_pos[1] < wy


def test_t1_mining_formula_and_equipped_tool_fallback() -> None:
    """철 곡괭이 장착 상태의 돌 채굴 시간은 ADR-009 수식(0.175초)과 일치해야 한다."""
    sim = make_sim()
    clear_inventory(sim)
    sim.inventory.equipment["tool"] = ItemStack("iron_pickaxe", 1)
    tp, tk = sim.effective_tool()
    assert tp == pytest.approx(3.2)
    assert tk == "tool_pickaxe"
    expected = compute_mine_time(1.40, 3.2, 2.5)
    assert expected == pytest.approx(0.175)

    sy = SEED_4242_SPAWN_Y
    bpos = (2, sy, 0)
    sim.world.set_block(*bpos, BlockId.STONE, record_delta=False)
    events: list = []
    sim._mine_block(0.05, bpos, tp, tk, events)
    assert sim.player.mining_target == bpos
    assert sim.player.mining_needed == pytest.approx(0.175)


def test_t1_building_and_can_place_active_at() -> None:
    """can_place_active_at은 공기/고체/사거리/플레이어 겹침을 판정하고 실제 배치 결과와 일치한다."""
    sim = make_sim()
    assert hasattr(sim, "can_place_active_at"), "SimulationEngine.can_place_active_at 누락"
    slot = find_slot(sim, "planks")
    assert slot is not None and slot[0] == "hotbar"
    sim.select_hotbar(slot[1])
    sy = SEED_4242_SPAWN_Y
    valid_pos = (2, sy, 0)
    sim.world.set_block(*valid_pos, BlockId.AIR, record_delta=False)
    assert sim.can_place_active_at(valid_pos) is True
    # 고체 블록, 원거리, 플레이어 겹침 위치는 모두 거부
    assert sim.can_place_active_at((0, sy - 1, 0)) is False
    assert sim.can_place_active_at((25, sy, 0)) is False
    assert sim.can_place_active_at((0, sy, 0)) is False

    sim.player.build_mode = True
    evs = sim.step(0.05, InputState(secondary_pressed=True, place_block=valid_pos))
    assert sim.world.get_block(*valid_pos) == BlockId.PLANKS
    assert find_events(evs, EventKind.BLOCK_PLACED.value)


def test_t1_bridge_plank_and_planks_conservation() -> None:
    """BRIDGE_PLANK 파괴 드랍은 bridge_plank×1로 목재 판자 무한 복제를 차단한다."""
    from voxel_frontier.data.catalog import BLOCKS

    assert BLOCKS[BlockId.BRIDGE_PLANK].drop_item == "bridge_plank"
    assert BLOCKS[BlockId.BRIDGE_PLANK].drop_qty == 1
    assert BLOCKS[BlockId.PLANKS].drop_item == "planks"
    assert BLOCKS[BlockId.PLANKS].drop_qty == 1


# ---------------- 3. 전투 / 스킬 / 보스 (6) ----------------


def test_t1_melee_combo_and_heavy_attack_stamina() -> None:
    """근접 3연타 콤보 단계 진행과 강공격(우클릭) 스태미나 소모를 검증한다."""
    sim = make_sim()
    sim.select_hotbar(0)  # wood_sword
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    mob = sim._spawn_monster("rock_golem", 0, 2, is_raider=False)
    assert mob is not None
    mob.pos = Vec3(0.5, float(sy) + 0.05, 2.0)
    sim.player.facing_x, sim.player.facing_z = 0.0, 1.0

    # 1타 -> combo_step == 1
    evs1 = sim.step(0.05, InputState(primary_pressed=True, aim_dir_x=0.0, aim_dir_z=1.0))
    assert sim.player.combo_step == 1
    hits1 = find_events(evs1, EventKind.HIT.value)
    assert len(hits1) == 1
    dmg1 = hits1[0].payload["damage"]

    step_sim(sim, 0.35)
    # 2타 -> 1.15배 배율로 1타보다 강하거나 같음
    evs2 = sim.step(0.05, InputState(primary_pressed=True, aim_dir_x=0.0, aim_dir_z=1.0))
    assert sim.player.combo_step == 2
    hits2 = find_events(evs2, EventKind.HIT.value)
    assert len(hits2) == 1 and hits2[0].payload["damage"] >= dmg1

    # 강공격 스태미나 소모
    step_sim(sim, 0.35)
    stam_before = sim.player.stamina
    sim.step(0.05, InputState(secondary_pressed=True, aim_dir_x=0.0, aim_dir_z=1.0))
    assert sim.player.stamina < stam_before


def test_t1_three_skills_effects_and_cooldowns() -> None:
    """회전 베기, 대지 강타, 생명 급류 3종 스킬의 효과/쿨다운/스태미나 소모를 확인한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    m1 = sim._spawn_monster("slime", 1, 1, is_raider=False)
    assert m1 is not None
    m1.pos = Vec3(1.5, float(sy) + 0.05, 1.5)
    hp0 = m1.hp
    evs_w = sim.step(0.05, InputState(skill_1_pressed=True))
    assert find_events(evs_w, EventKind.SKILL_CAST.value)
    assert sim.player.skill_cooldowns["whirlwind"] > 0.0
    assert m1.hp < hp0

    sim.player.stamina = sim.player.max_stamina
    evs_g = sim.step(0.05, InputState(skill_2_pressed=True))
    assert find_events(evs_g, EventKind.SKILL_CAST.value)
    assert sim.player.skill_cooldowns["ground_slam"] > 0.0

    sim.player.stamina = sim.player.max_stamina
    sim.player.hp = 40.0
    evs_v = sim.step(0.05, InputState(skill_3_pressed=True))
    assert find_events(evs_v, EventKind.SKILL_CAST.value)
    assert sim.player.hp > 40.0
    assert sim.player.buff_attack_mult == pytest.approx(1.20)
    assert sim.player.buff_speed_mult == pytest.approx(1.20)


def test_t1_ranged_bow_damage_applies_enemy_defense() -> None:
    """원거리 활 투사체는 대상 방어력을 경감해 rock_golem(DEF 14)에게 정확히 18 피해를 준다."""
    sim = make_sim()
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("wood_bow", 1)
    sim.select_hotbar(0)
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    mob = sim._spawn_monster("rock_golem", 0, 5, is_raider=False)
    assert mob is not None
    mob.pos = Vec3(0.5, float(sy) + 0.05, 5.0)
    hp_before = mob.hp
    sim.step(0.05, InputState(primary_pressed=True, aim_dir_x=0.0, aim_dir_z=1.0))
    step_sim(sim, 0.5)
    assert hp_before - mob.hp == compute_damage(8, 13, 14) == 18


def test_t1_ambient_spawns_use_enemy_def_biome() -> None:
    """자연 스폰은 EnemyDef.biome 데이터를 따라 각 바이옴 전용 몬스터를 생성한다."""
    sim = make_sim()
    # 원점 거리 게이트(>=88) 경계를 피하도록 사방 26블록 이상이 수정 지대인 좌표 사용
    cx, cz = -220, -220
    sy = sim.world.get_surface_y(cx, cz)
    sim.player.pos = Vec3(float(cx) + 0.5, float(sy) + 0.2, float(cz) + 0.5)
    sim.clock.time_of_day = 0.20
    sim.monsters.clear()
    for _ in range(8):
        sim._mob_spawn_timer = 0.0
        sim._update_ambient_spawns(0.05)
        if sim.monsters:
            break
    assert sim.monsters, "수정 지대 자연 스폰이 8회 시도 동안 발생하지 않음"
    assert all(
        ENEMIES[m.enemy_id].biome == BiomeId.ANCIENT_CRYSTAL and ENEMIES[m.enemy_id].tier == "regular"
        for m in sim.monsters
    )


def test_t1_boss_summon_phase2_defeat_and_progress() -> None:
    """보스 소환, HP 50% 이하 2페이즈 전환, 처치 기록, boss_progress() 조회를 검증한다."""
    sim = make_sim()
    assert hasattr(sim, "boss_progress"), "SimulationEngine.boss_progress 누락"
    evs: list = []
    boss = sim.summon_boss("forest_guardian", evs)
    assert boss is not None
    assert find_events(evs, EventKind.BOSS_SPAWN.value)
    boss.hp = boss.max_hp * 0.45
    evs2 = step_sim(sim, 0.1)
    assert boss.boss_phase == 2
    assert find_events(evs2, EventKind.BOSS_AOE.value)

    evs_kill: list = []
    sim._kill_monster(boss, evs_kill)
    assert "forest_guardian" in sim.player.defeated_bosses
    assert find_events(evs_kill, EventKind.BOSS_DEFEATED.value)
    progress = sim.boss_progress()
    assert len(progress) == 3
    fg = next(p for p in progress if p.boss_id == "forest_guardian")
    assert fg.defeated is True
    assert fg.pedestal_placed is False


def test_t1_boss_native_biome_summon_bonus() -> None:
    """보스를 고유 바이옴에서 소환하면 비고유 바이옴 소환과 구별되는 보너스(토스트/효과)가 적용된다."""
    sim_meadow = make_sim(slot_id="boss_meadow")
    sim_forest = make_sim(slot_id="boss_forest")
    fx, fz = SEED_4242_BIOME_DRY_POS["forest"]
    fsy = sim_forest.world.get_surface_y(fx, fz)
    sim_forest.player.pos = Vec3(float(fx) + 0.5, float(fsy) + 0.2, float(fz) + 0.5)

    evs_m: list = []
    evs_f: list = []
    b_m = sim_meadow.summon_boss("forest_guardian", evs_m)
    b_f = sim_forest.summon_boss("forest_guardian", evs_f)
    assert b_m is not None and b_f is not None
    assert sim_forest.world.get_biome(fx, fz) == BiomeId.FOREST
    # 고유 바이옴 소환 시 버프·보상·약화·토스트 중 최소 하나 이상의 고유 효과가 확인되어야 한다.
    meadow_toasts = [e.payload.get("text", "") for e in find_events(evs_m, EventKind.TOAST.value)]
    forest_toasts = [e.payload.get("text", "") for e in find_events(evs_f, EventKind.TOAST.value)]
    differs = (
        b_f.hp != b_m.hp
        or b_f.max_hp != b_m.max_hp
        or sim_forest.player.buff_attack_mult != sim_meadow.player.buff_attack_mult
        or sim_forest.player.buff_speed_mult != sim_meadow.player.buff_speed_mult
        or forest_toasts != meadow_toasts
    )
    assert differs, "고유 바이옴 보스 소환 보너스 차이가 전혀 없음"


# ---------------- 4. 제작 / 인벤토리 / 강화 / 전리품 (6) ----------------


def test_t1_inventory_starter_and_direct_hotbar_equip() -> None:
    """스타터 핫바가 채워지며 핫바 슬롯에서 무기를 즉시 장착 슬롯으로 장착할 수 있다."""
    inv = InventoryState()
    inv.fill_starter_kit()
    assert inv.hotbar[0] is not None and inv.hotbar[0].item_id == "wood_sword"
    assert inv.add_item("planks", 10) == 0
    assert inv.count_item("planks") == 22
    assert inv.remove_item("planks", 5) is True
    assert inv.count_item("planks") == 17
    assert inv.swap_or_equip("hotbar", 0) is True
    assert inv.equipment["weapon"] is not None
    assert inv.equipment["weapon"].item_id == "wood_sword"


def test_t1_craft_availability_and_action_result_compat() -> None:
    """can_craft는 ActionResult를 유지하고 craft_availability는 보유/필요 수량과 누락 스테이션을 반환한다."""
    sim = make_sim()
    clear_inventory(sim)
    rec = RECIPE_MAP["smelt_iron"]
    res = can_craft(rec, sim.inventory, near_workbench=False, near_furnace=False)
    assert isinstance(res, ActionResult)
    assert res.ok is False

    assert hasattr(sim, "craft_availability"), "SimulationEngine.craft_availability 누락"
    av = sim.craft_availability(rec)
    assert av.ok is False
    assert av.missing_station == "furnace"
    assert av.missing_items["iron_ore"] == (0, 1)
    assert av.missing_items["coal"] == (0, 1)

    give_items(sim, {"iron_ore": 1, "coal": 1})
    put_structure(sim, "furnace", 1, SEED_4242_SPAWN_Y, 0)
    av_ok = sim.craft_availability(rec)
    assert av_ok.ok is True
    assert av_ok.missing_station is None
    assert av_ok.missing_items == {}


def test_t1_copper_mid_tier_gear_exists_and_craftable() -> None:
    """구리 중급 장비(copper_pickaxe, copper_armor)가 정의되고 제작/장착 가능하다."""
    assert "copper_pickaxe" in ITEMS
    assert "copper_armor" in ITEMS
    assert ITEMS["copper_pickaxe"].tool_power > ITEMS["wood_pickaxe"].tool_power
    assert ITEMS["copper_armor"].defense > ITEMS["leather_armor"].defense
    sim = make_sim()
    put_structure(sim, "workbench", 1, SEED_4242_SPAWN_Y, 0)
    give_items(sim, {"copper_ingot": 12, "wood_stick": 4, "fiber": 2})
    p_rec = next(r for r in RECIPES if r.output_item == "copper_pickaxe")
    a_rec = next(r for r in RECIPES if r.output_item == "copper_armor")
    assert sim.craft_item(p_rec.recipe_id).ok is True
    assert sim.craft_item(a_rec.recipe_id).ok is True
    assert sim.inventory.count_item("copper_pickaxe") >= 1
    assert sim.inventory.count_item("copper_armor") >= 1


def test_t1_recipe_categories_and_structure_station_metadata() -> None:
    """레시피 카테고리가 cook/alchemy로 분리되고 StructureDef.is_station/craft_category가 설정된다."""
    cats = {r.category for r in RECIPES}
    assert {"basic", "station", "build", "smelt", "cook", "alchemy", "gear"}.issubset(cats)
    assert RECIPE_MAP["cook_bread"].category == "cook"
    assert RECIPE_MAP["brew_hp_potion"].category == "alchemy"
    assert STRUCTURES["workbench"].is_station is True
    assert STRUCTURES["furnace"].is_station is True
    assert STRUCTURES["cooking_pot"].is_station is True
    assert STRUCTURES["cooking_pot"].craft_category == "cook"
    assert STRUCTURES["alchemy_bench"].is_station is True
    assert STRUCTURES["alchemy_bench"].craft_category == "alchemy"


def test_t1_gear_upgrades_catalog_ssot_and_upgrade_info() -> None:
    """UPGRADE_COSTS가 catalog.py에 dict[int, tuple] 형태로 존재하며 upgrade_info가 정확하다."""
    from voxel_frontier.data import catalog

    assert hasattr(catalog, "MAX_UPGRADE_LEVEL") and catalog.MAX_UPGRADE_LEVEL == 5
    assert hasattr(catalog, "UPGRADE_COSTS")
    assert isinstance(catalog.UPGRADE_COSTS, dict)
    assert set(catalog.UPGRADE_COSTS) == {0, 1, 2, 3, 4}

    sim = make_sim()
    assert hasattr(sim, "upgrade_info"), "SimulationEngine.upgrade_info 누락"
    info0 = sim.upgrade_info("weapon")
    assert info0.level == 0
    assert info0.max_level == 5
    assert info0.has_station is False
    assert info0.can_upgrade is False
    assert info0.costs == {"copper_ingot": 2}

    put_structure(sim, "workbench", 1, SEED_4242_SPAWN_Y, 0)
    give_items(sim, {"copper_ingot": 2})
    info1 = sim.upgrade_info("weapon")
    assert info1.has_station is True
    assert info1.can_upgrade is True
    res = sim.upgrade_gear("weapon")
    assert res.ok is True and sim.player.gear_upgrades["weapon"] == 1


def test_t1_trophies_pedestals_and_champion_aura() -> None:
    """트로피 3종은 kind='trophy'이며 제작·배치한 3개 제단이 챔피온 오라를 부여한다."""
    for bid in ("forest", "mountain", "crystal"):
        tid = f"{bid}_trophy"
        pid = f"{bid}_pedestal"
        assert ITEMS[tid].kind == "trophy"
        assert pid in STRUCTURES and pid in ITEMS
        assert any(r.output_item == pid for r in RECIPES)

    sim = make_sim()
    assert hasattr(sim, "trophy_buff_summary"), "SimulationEngine.trophy_buff_summary 누락"
    base_summary = sim.trophy_buff_summary()
    assert base_summary["champion"] == 0.0

    sy = SEED_4242_SPAWN_Y
    clear_inventory(sim)
    give_items(sim, {"forest_pedestal": 1, "mountain_pedestal": 1, "crystal_pedestal": 1})
    placed_events: list = []
    for idx, pid in enumerate(("forest_pedestal", "mountain_pedestal", "crystal_pedestal")):
        slot = find_slot(sim, pid)
        assert slot is not None and slot[0] == "hotbar"
        sim.select_hotbar(slot[1])
        sim.player.build_mode = True
        evs = sim.step(0.05, InputState(secondary_pressed=True, place_block=(2 + idx, sy, 0)))
        placed_events.extend(find_events(evs, EventKind.TROPHY_PLACED.value))
    assert len(placed_events) == 3
    summary = sim.trophy_buff_summary()
    assert summary["champion"] > 0.0
    assert (summary["max_hp_bonus"] + summary["defense_bonus"] + summary["attack_bonus"]) > 0.0


# ---------------- 5. 생활 / 농사 / 요리 / 낚시 (6) ----------------


def test_t1_farming_till_grass_and_plant_seed() -> None:
    """괭이로 잔디를 경작해 FARMLAND로 전환하고 밀 씨앗을 심는다."""
    sim = make_sim()
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("hoe", 1)
    sim.inventory.hotbar[1] = ItemStack("wheat_seed", 3)
    sy = SEED_4242_SPAWN_Y
    target = (1, sy - 1, 0)
    assert sim.world.get_block(*target) == BlockId.GRASS
    sim.select_hotbar(0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=target))
    assert sim.world.get_block(*target) == BlockId.FARMLAND

    sim.select_hotbar(1)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=target))
    assert (1, sy, 0) in sim.crops
    assert sim.inventory.count_item("wheat_seed") == 2


def test_t1_crop_hydration_growth_and_harvest() -> None:
    """물 근처 수분 작물은 건조 작물보다 빠르게 자라며 완숙 수확 시 밀과 씨앗을 드랍한다."""
    sim = make_sim()
    wx, wy, wz = SEED_4242_WATER_SURFACE
    sim.crops[(wx + 1, wy + 1, wz)] = CropState("wheat", wx + 1, wy + 1, wz, growth=0.0, stage=0)
    sim.crops[(0, SEED_4242_SPAWN_Y, 0)] = CropState("wheat", 0, SEED_4242_SPAWN_Y, 0, growth=0.0, stage=0)
    sim.clock.time_of_day = 0.20
    step_sim(sim, 10.0)
    wet = sim.crops[(wx + 1, wy + 1, wz)]
    dry = sim.crops[(0, SEED_4242_SPAWN_Y, 0)]
    assert wet.growth > dry.growth

    dry.growth = 100.0
    dry.stage = 3
    sim.player.pos = Vec3(0.5, float(SEED_4242_SPAWN_Y) + 0.05, 0.5)
    _, evs = sim.interact_nearest()
    assert find_events(evs, EventKind.CROP_HARVEST.value)
    drop_ids = {d.item_id for d in sim.drops}
    assert {"wheat", "wheat_seed"}.issubset(drop_ids)


def test_t1_cooking_pot_recipes_and_food_hierarchy() -> None:
    """요리 솥 레시피(빵, 산딸기 잼, 든든한 스튜)가 기본 배급식 대비 정상 위계를 형성한다."""
    sim = make_sim()
    put_structure(sim, "cooking_pot", 1, SEED_4242_SPAWN_Y, 0)
    give_items(sim, {"wheat": 6, "berry": 3, "raw_meat": 1, "raw_fish": 1})
    assert sim.craft_item("cook_bread").ok is True
    assert sim.craft_item("cook_berry_jam").ok is True
    assert sim.craft_item("cook_hearty_stew").ok is True
    assert ITEMS["hearty_stew"].hunger_restore > ITEMS["ration"].hunger_restore
    assert ITEMS["bread"].hunger_restore > ITEMS["berry"].hunger_restore


def test_t1_alchemy_potions_emit_consume_event() -> None:
    """연금술 물약을 섭취하면 EventKind.CONSUME 이벤트가 발행되고 스탯이 회복된다."""
    sim = make_sim()
    put_structure(sim, "alchemy_bench", 1, SEED_4242_SPAWN_Y, 0)
    give_items(sim, {"slime_gel": 4, "berry": 2, "crystal_shard": 2, "raw_meat": 1})
    assert sim.craft_item("brew_hp_potion").ok is True
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("hp_potion", 1)
    sim.select_hotbar(0)
    sim.player.hp = 30.0
    evs = sim.step(0.05, InputState(secondary_pressed=True))
    assert sim.player.hp > 30.0
    consume_evs = find_events(evs, EventKind.CONSUME.value)
    assert len(consume_evs) == 1
    assert consume_evs[0].payload["item_id"] == "hp_potion"


def test_t1_fishing_cast_bite_and_catch() -> None:
    """강가에서 낚싯대 투척 → 입질 → 낚아올리기 시 raw_fish와 경험치를 획득한다."""
    sim = make_sim()
    wx, wy, wz = SEED_4242_WATER_SURFACE_ALT
    sim.player.pos = Vec3(float(wx) - 1.5, float(wy) + 1.1, float(wz) + 0.5)
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("fishing_rod", 1)
    sim.select_hotbar(0)
    evs_cast = sim.step(0.05, InputState(secondary_pressed=True))
    assert find_events(evs_cast, EventKind.FISHING_CAST.value)
    assert sim.fishing.active and sim.fishing.phase == "waiting"

    sim.fishing.wait_timer = 0.01
    evs_bite = step_sim(sim, 0.05)
    assert find_events(evs_bite, EventKind.FISHING_BITE.value)
    assert sim.fishing.phase == "bite"

    _, evs_catch = sim.interact_nearest()
    assert find_events(evs_catch, EventKind.FISHING_CATCH.value)
    assert sim.inventory.count_item("raw_fish") >= 1
    assert sim.player.xp > 0


def test_t1_campfire_first_activation_heal_once_adr009() -> None:
    """미점화 모닥불 첫 상호작용만 +20 HP 회복하고, 재상호작용은 앵커 설정만 수행한다(ADR-009)."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    put_structure(sim, "campfire", 1, sy, 0, activated=False)
    sim.player.hp = 50.0
    res1, _ = sim.interact_nearest()
    assert res1.ok is True and res1.data.get("healed") is True
    assert sim.player.hp == pytest.approx(70.0)
    res2, _ = sim.interact_nearest()
    assert res2.ok is True and res2.data.get("healed") is False
    assert sim.player.hp == pytest.approx(70.0)


# ---------------- 6. 방어 / 수송 / 웨이포인트 (6) ----------------


def test_t1_arrow_turret_fixed_18_damage_with_clear_los() -> None:
    """시야가 트인 arrow_turret은 rock_golem(DEF 14)에게도 고정 18 피해를 준다(ADR-009)."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    put_structure(sim, "arrow_turret", 0, sy, 0)
    mob = sim._spawn_monster("rock_golem", 5, 0, is_raider=False)
    assert mob is not None
    mob.pos = Vec3(5.5, float(sy) + 0.05, 0.5)
    hp0 = mob.hp
    evs = step_sim(sim, 1.0)
    assert find_events(evs, EventKind.TURRET_SHOT.value)
    assert hp0 - mob.hp == 18


def test_t1_spike_and_slow_traps() -> None:
    """가시 함정은 14 피해, 감속 함정은 slow_timer를 부여한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    put_structure(sim, "spike_trap", 2, sy, 0)
    put_structure(sim, "slow_trap", 4, sy, 0)
    m1 = sim._spawn_monster("slime", 2, 0, is_raider=False)
    m2 = sim._spawn_monster("slime", 4, 0, is_raider=False)
    assert m1 is not None and m2 is not None
    m1.pos = Vec3(2.5, float(sy) + 0.05, 0.5)
    m2.pos = Vec3(4.5, float(sy) + 0.05, 0.5)
    hp1 = m1.hp
    evs = step_sim(sim, 0.1)
    assert find_events(evs, EventKind.TRAP_TRIGGER.value)
    assert hp1 - m1.hp == 14
    assert m2.slow_timer > 0.0


def test_t1_wood_door_toggle_and_live_structure_damage() -> None:
    """나무 문 개폐 토글 및 몬스터 공격으로 구조물 HP가 실시간 감소하며 이벤트를 낸다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    door = put_structure(sim, "wood_door", 1, sy, 0, is_open=False)
    res, evs = sim.interact_nearest()
    assert res.ok is True and door.is_open is True
    assert find_events(evs, EventKind.DOOR_TOGGLE.value)

    # 문을 닫고 몬스터가 막힌 문을 타격하도록 배치
    door.is_open = False
    sim.player.pos = Vec3(-1.5, float(sy) + 0.05, 0.5)
    sim.monsters.clear()
    mob = sim._spawn_monster("goblin", 3, 0, is_raider=True)
    assert mob is not None
    mob.pos = Vec3(2.2, float(sy) + 0.05, 0.5)
    hp0 = door.hp
    dmg_evs = step_sim(sim, 2.0)
    assert door.hp < hp0
    assert find_events(dmg_evs, EventKind.STRUCTURE_DAMAGED.value)


def test_t1_minecart_on_rail_mount_and_move() -> None:
    """레일 위 광산 수레 배치, 탑승, 이동 및 하차를 확인한다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    for dx in range(0, 6):
        put_structure(sim, "rail_track", dx, sy, 0)
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("minecart", 1)
    sim.select_hotbar(0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(1, sy, 0)))
    assert len(sim.vehicles) == 1
    vid, veh = next(iter(sim.vehicles.items()))
    x0 = veh.pos.x
    _, m_evs = sim.interact_nearest()
    assert sim.player.riding_vehicle_id == vid
    assert find_events(m_evs, EventKind.VEHICLE_TOGGLE.value)
    step_sim(sim, 0.3, inp=InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert veh.pos.x != x0
    _, d_evs = sim.interact_nearest()
    assert sim.player.riding_vehicle_id is None
    assert find_events(d_evs, EventKind.VEHICLE_TOGGLE.value)


def test_t1_rowboat_on_water_and_reclaim_vehicle() -> None:
    """수면 위 나룻배 배치/탑승과 reclaim_vehicle 회수를 검증한다."""
    sim = make_sim()
    assert hasattr(sim, "reclaim_vehicle"), "SimulationEngine.reclaim_vehicle 누락"
    wx, wy, wz = SEED_4242_WATER_SURFACE_ALT
    sim.player.pos = Vec3(float(wx) - 1.5, float(wy) + 1.1, float(wz) + 0.5)
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("rowboat", 1)
    sim.select_hotbar(0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(wx, wy, wz)))
    assert len(sim.vehicles) == 1
    vid = next(iter(sim.vehicles))
    res = sim.reclaim_vehicle(vid)
    assert res.ok is True
    assert vid not in sim.vehicles
    assert sim.inventory.count_item("rowboat") == 1


def test_t1_waypoints_and_nearest_biome_direction() -> None:
    """웨이포인트 목록/순간이동 및 nearest_biome_direction 방향 벡터 조회를 검증한다."""
    sim = make_sim()
    assert hasattr(sim, "nearest_biome_direction"), "SimulationEngine.nearest_biome_direction 누락"
    sy = SEED_4242_SPAWN_Y
    wp = put_structure(sim, "waypoint_obelisk", 20, sy, 0, activated=True)
    assert any(st.struct_id == wp.struct_id for st in sim.list_waypoints())
    res, evs = sim.teleport_to_waypoint(wp.struct_id)
    assert res.ok is True
    assert find_events(evs, EventKind.TELEPORT.value)
    assert abs(sim.player.pos.x - 20.5) < 0.2

    direction = sim.nearest_biome_direction("ancient_crystal")
    assert direction is not None
    dx, dz, est_dist = direction
    assert est_dist > 0.0
    assert math.hypot(dx, dz) > 0.0


# ---------------- 7. 영속성 / 보안 / 설정 (6) ----------------


def test_t1_save_store_roundtrip_schema_v3(tmp_path: Path) -> None:
    """SaveStore 생성·저장·조회·불러오기·삭제 왕복이 CURRENT_SCHEMA_VERSION=4를 사용한다."""
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("테스트세계", seed=DEFAULT_SEED)
    assert meta.schema_version == CURRENT_SCHEMA_VERSION == 4
    sim = make_sim(slot_id=meta.slot_id, world_name=meta.world_name)
    res = store.save_world(meta, sim.export_snapshot())
    assert res.ok is True
    listed = store.list_slots()
    assert len(listed) == 1 and listed[0].slot_id == meta.slot_id
    loaded = store.load_world(meta.slot_id)
    assert loaded is not None and loaded[1] is not None
    assert loaded[0].schema_version == 4
    assert store.delete_world(meta.slot_id) is True
    assert store.list_slots() == []


def test_t1_save_store_atomic_no_tmp_leftover(tmp_path: Path) -> None:
    """원자적 저장 완료 후 슬롯 디렉터리에 .tmp 파일이 남지 않고 필수 3개 JSON이 생성된다."""
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("atomic_world", seed=DEFAULT_SEED)
    sim = make_sim(slot_id=meta.slot_id)
    assert store.save_world(meta, sim.export_snapshot()).ok is True
    slot_dir = tmp_path / "saves" / meta.slot_id
    files = {p.name for p in slot_dir.iterdir()}
    assert {"meta.json", "player.json", "world_delta.json"}.issubset(files)
    assert not any(name.endswith(".tmp") for name in files)


def test_t1_resolve_runtime_root_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """resolve_runtime_root는 명시 인자 > VOXEL_FRONTIER_HOME > 기본 경로 우선순위를 따른다."""
    env_dir = tmp_path / "env_home"
    ovr_dir = tmp_path / "override_home"
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(env_dir))
    assert resolve_runtime_root() == env_dir.resolve()
    assert resolve_runtime_root(ovr_dir) == ovr_dir.resolve()


def test_t1_deterministic_seed_blake2b() -> None:
    """deterministic_seed는 입력 문자열에 대해 고정 범위 정수를 결정론적으로 반환한다."""
    s1 = deterministic_seed("모험의 들판")
    s2 = deterministic_seed("모험의 들판")
    s3 = deterministic_seed("다른 씨앗")
    assert s1 == s2
    assert s1 != s3
    assert 0 <= s1 <= 999_998


def test_t1_day_night_clock_and_world_snapshot_new_fields() -> None:
    """DayNightClock 직렬화 왕복(day_number 포함) 및 WorldSnapshot 신규 필드 기본값을 검증한다."""
    assert hasattr(DayNightClock, "to_dict") and hasattr(DayNightClock, "from_dict")
    clock = DayNightClock(day_number=4, time_of_day=0.72, raid_spawned_today=True, raid_active=True, raid_damage_taken=25.0)
    clock.dusk_warned_today = True
    data = clock.to_dict()
    assert data["day_number"] == 4
    restored = DayNightClock.from_dict(data)
    assert restored.day_number == 4
    assert restored.time_of_day == pytest.approx(0.72)
    assert restored.raid_spawned_today is True
    assert restored.raid_active is True
    assert restored.raid_damage_taken == pytest.approx(25.0)
    assert restored.dusk_warned_today is True

    snap = WorldSnapshot(player={})
    assert hasattr(snap, "day_night_state")
    assert hasattr(snap, "drops")
    assert hasattr(snap, "active_boss")
    assert hasattr(snap, "riding_vehicle_id")


def test_t1_load_i18n_korean_and_rejects_invalid() -> None:
    """load_i18n('ko')는 정상 로드되며 경로 탈출/비정상 언어 코드는 거부한다."""
    table = load_i18n("ko")
    assert "game.title" in table
    for bad in ("", "../ko", "ko.json", "a" * 20, "ko/en"):
        with pytest.raises(ValueError):
            load_i18n(bad)


# ---------------- 8. 오디오 합성 / i18n / 마일스톤 (6) ----------------


def test_t1_audio_synth_generates_required_wavs(tmp_path: Path) -> None:
    """ensure_audio_assets가 기존 SFX와 신규 앰비언트/SFX 전량을 유효한 16-bit 모노 WAV로 생성한다."""
    paths = ensure_audio_assets(tmp_path / "audio")
    required = {
        "swing", "hit", "mine", "place", "pickup", "dash", "skill", "levelup",
        "hurt", "turret_shot", "ui_click", "raid_horn", "ambient_meadow",
        "ambient_forest", "ambient_mountain", "ambient_crystal", "ambient_night", "ambient_boss",
        "eat", "dead", "error", "boss_roar", "victory", "craft", "upgrade",
        "waypoint", "fishing_bite", "harvest", "milestone",
    }
    missing = required - set(paths)
    assert not missing, f"누락된 오디오 트랙: {sorted(missing)}"
    for name in sorted(required):
        wav_path = paths[name]
        assert wav_path.is_file()
        with wave.open(str(wav_path), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getnframes() > 100
            raw = wf.readframes(16)
            assert len(raw) == 32
            struct.unpack("<16h", raw)


def test_t1_active_ambient_track_switching() -> None:
    """active_ambient_track이 바이옴·야간·보스 상태에 따라 정확한 트랙 이름을 반환한다."""
    sim = make_sim()
    assert hasattr(sim, "active_ambient_track"), "SimulationEngine.active_ambient_track 누락"
    sim.clock.time_of_day = 0.20
    assert sim.active_ambient_track() == "ambient_meadow"

    fx, fz = SEED_4242_BIOME_DRY_POS["forest"]
    sim.player.pos = Vec3(float(fx), float(sim.world.get_surface_y(fx, fz)), float(fz))
    assert sim.active_ambient_track() == "ambient_forest"

    sim.clock.time_of_day = 0.75
    assert sim.active_ambient_track() == "ambient_night"

    sim.summon_boss("forest_guardian", [])
    assert sim.active_ambient_track() == "ambient_boss"


def test_t1_ko_i18n_contains_all_catalog_keys() -> None:
    """ko.json에 모든 카탈로그 name_key가 존재하고 공백이 아닌 문자열이어야 한다."""
    table = load_i18n("ko")
    for coll in (ITEMS, STRUCTURES, ENEMIES, SKILLS, BIOMES):
        for entry in coll.values():
            assert entry.name_key in table, f"ko.json 누락 키: {entry.name_key}"
            assert table[entry.name_key].strip() != ""


def test_t1_milestones_catalog_ssot() -> None:
    """catalog.py의 MILESTONES/MILESTONE_MAP이 7~8개의 유효한 진행 목표를 정의한다."""
    from voxel_frontier.data import catalog

    assert hasattr(catalog, "MILESTONES")
    assert hasattr(catalog, "MILESTONE_MAP")
    milestones = catalog.MILESTONES
    assert 7 <= len(milestones) <= 8
    assert len(catalog.MILESTONE_MAP) == len(milestones)
    for ms in milestones:
        assert ms.xp_reward >= 0
        if getattr(ms, "bonus_item", None):
            assert ms.bonus_item in ITEMS


def test_t1_milestone_progress_and_reward_event() -> None:
    """작업대 배치 등 마일스톤 조건 달성 시 milestone_completed 이벤트와 보상이 지급된다."""
    sim = make_sim()
    assert hasattr(sim, "milestone_progress"), "SimulationEngine.milestone_progress 누락"
    statuses_before = sim.milestone_progress()
    assert 7 <= len(statuses_before) <= 8
    assert not all(s.completed for s in statuses_before)

    xp0 = sim.player.xp
    clear_inventory(sim)
    sim.inventory.hotbar[0] = ItemStack("workbench", 1)
    sim.select_hotbar(0)
    sim.player.build_mode = True
    evs = sim.step(0.05, InputState(secondary_pressed=True, place_block=(2, SEED_4242_SPAWN_Y, 0)))
    step_evs = step_sim(sim, 0.1)
    all_evs = evs + step_evs
    ms_evs = find_events(all_evs, EventKind.MILESTONE_COMPLETED.value)
    assert any(ev.payload.get("milestone_id") == "base_camp" for ev in ms_evs)
    completed_ids = {s.milestone_id for s in sim.milestone_progress() if s.completed}
    assert "base_camp" in completed_ids
    assert sim.player.xp == xp0 + 60
    assert sim.inventory.count_item("berry") == 6


def test_t1_chest_transfer_and_deposit_all() -> None:
    """보관함 개별 입출금 및 deposit_all_to_chest 일괄 보관을 검증한다."""
    sim = make_sim()
    assert hasattr(sim, "deposit_all_to_chest"), "SimulationEngine.deposit_all_to_chest 누락"
    chest = put_structure(sim, "chest", 1, SEED_4242_SPAWN_Y, 0)
    sim.active_chest_id = chest.struct_id
    clear_inventory(sim)
    for i in range(len(sim.inventory.hotbar)):
        sim.inventory.hotbar[i] = ItemStack("torch", 1)
    sim.inventory.backpack[0] = ItemStack("cobblestone", 12)
    sim.inventory.backpack[1] = ItemStack("iron_ore", 4)
    assert sim.transfer_item_to_active_chest("backpack", 0) is True
    assert sim.inventory.count_item("cobblestone") == 0
    assert sim.transfer_item_from_active_chest(0) is True
    assert sim.inventory.count_item("cobblestone") == 12

    res = sim.deposit_all_to_chest(chest.struct_id)
    assert res.ok is True
    assert sim.inventory.count_item("torch") == len(sim.inventory.hotbar)
    assert sim.inventory.count_item("cobblestone") == 0
    assert sim.inventory.count_item("iron_ore") == 0
    stored = sum(s.quantity for s in sim.chests[chest.struct_id] if s is not None)
    assert stored == 16


def test_t1_nearest_interactable_priority_and_kinds() -> None:
    """nearest_interactable 우선순위(묘비 > 탈것 > 완숙 작물 > 구조물) 및 station_tab을 검증한다."""
    from voxel_frontier.game.entities import GravestoneEntity, VehicleEntity

    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    sim.structures.clear()
    sim.crops.clear()
    sim.vehicles.clear()
    sim.gravestones.clear()
    sim.player.pos = Vec3(0.5, float(sy) + 0.05, 0.5)

    # 구조물 개별 target_kind 및 station_tab 검증
    station_tabs = {
        "workbench": "gear",
        "furnace": "smelt",
        "cooking_pot": "cook",
        "alchemy_bench": "alchemy",
    }
    for stype, expected_tab in station_tabs.items():
        sim.structures.clear()
        put_structure(sim, stype, 1, sy, 0)
        prompt = sim.nearest_interactable()
        assert prompt is not None
        assert prompt.target_kind == "station"
        assert prompt.action_key == "F"
        assert prompt.station_tab == expected_tab
        assert prompt.label.strip() != ""

    for stype, expected_kind in (
        ("chest", "chest"),
        ("waypoint_obelisk", "waypoint"),
        ("wood_door", "door"),
        ("campfire", "campfire"),
    ):
        sim.structures.clear()
        put_structure(sim, stype, 1, sy, 0)
        prompt = sim.nearest_interactable()
        assert prompt is not None
        assert prompt.target_kind == expected_kind
        assert prompt.action_key == "F"
        assert prompt.label.strip() != ""

    # 완숙 작물은 구조물보다 우선, 탈것은 완숙 작물보다 우선, 묘비는 탈것보다 우선
    sim.crops[(1, sy, 0)] = CropState("wheat", 1, sy, 0, growth=100.0, stage=3)
    put_structure(sim, "chest", 1, sy, 0)
    prompt_crop = sim.nearest_interactable()
    assert prompt_crop is not None and prompt_crop.target_kind == "crop"

    sim.vehicles["v1"] = VehicleEntity("v1", "minecart", Vec3(1.0, float(sy) + 0.05, 0.5))
    prompt_veh = sim.nearest_interactable()
    assert prompt_veh is not None and prompt_veh.target_kind == "vehicle"

    sim.gravestones.append(GravestoneEntity("g1", Vec3(1.0, float(sy) + 0.05, 0.5), [ItemStack("planks", 2)]))
    prompt_grave = sim.nearest_interactable()
    assert prompt_grave is not None and prompt_grave.target_kind == "gravestone"
