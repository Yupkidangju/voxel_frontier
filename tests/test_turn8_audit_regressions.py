"""Turn 8 전 기능 실실행 감사(docs/audit/audit_report_8.md) 회귀 테스트.

커버 항목:
- IMP-F017: weapon_axe(wood_axe/iron_axe) 좌클릭 근접 전투 우선 및 비전투 목재 벌목 유지
- DBG-F023: step() 내 보스 제단 철거 시 _tick_trophy_summary 즉시 무효화 및 HP 상한 클램프
- DBG-F024: find_nearby_water() 실수 중심 거리 통일로 동시 틱 낚시 자가 취소 차단
- DBG-F025: 야간 습격 스폰 수면 재시도 및 0마리 빈 습격 방지(RAID_START.count == actual_spawned)
- IMP-F018: 신규 배치 모닥불 미활성(activated=False) 시작 및 최초 F 상호작용 +20 HP 회복 1회
- DBG-F026: 유적 횃불(40/40)·전리품 상자(180/180) HP 불변식 및 웨이포인트 텔레포트 선로드
- DBG-F027: 나룻배 수면+1 고체 블록 배치/항해 차단 및 광산 수레 두부 고체 차단
- DBG-F028: execute_craft toast.inv_full 원자적 슬롯 보존 롤백 및 보스 AoE/2페이즈 수직 Y 제한
- SEC-F007: CropState/VehicleEntity/GravestoneEntity 역직렬화, 고아 chests 정리, InventoryState bool/음수 차단
- XPF-F006: 통합 SimulationEngine.step() 경로 검증 및 chunk.py update_loaded_chunks floor 정렬
"""

from __future__ import annotations

import math

import pytest

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.math_utils import hash2i
from voxel_frontier.core.types import (
    BlockId,
    CHUNK_SIZE,
    CURRENT_SCHEMA_VERSION,
    DayPhase,
    InputState,
    ItemStack,
    StructureInstance,
    Vec3,
    WORLD_HEIGHT,
    WorldMeta,
)
from voxel_frontier.data.catalog import ENEMIES, tr
from voxel_frontier.game import bosses, lifestyle, transport
from voxel_frontier.game.crafting import execute_craft
from voxel_frontier.game.entities import CropState, GravestoneEntity, MonsterEntity, VehicleEntity
from voxel_frontier.game.inventory import InventoryState
from voxel_frontier.game.save_store import WorldSnapshot
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.chunk import WorldMap


def _make_sim(seed: int = 4242) -> SimulationEngine:
    return SimulationEngine(
        WorldMeta(
            slot_id="t8_slot",
            world_name="Turn8Test",
            seed=seed,
            created_at="2026-12-25T00:00:00Z",
            updated_at="2026-12-25T00:00:00Z",
            schema_version=CURRENT_SCHEMA_VERSION,
        )
    )


def test_t8_imp_f017_weapon_axe_melee_priority_and_tree_chopping() -> None:
    """IMP-F017: 도끼 좌클릭 시 전방 몬스터 근접 타격이 바닥/뒤 블록 채굴보다 우선하며 비전투 벌목은 유지된다."""
    sim = _make_sim(4242)
    px = int(math.floor(sim.player.pos.x))
    py = int(math.floor(sim.player.pos.y))
    pz = int(math.floor(sim.player.pos.z))
    sim.player.pos = Vec3(px + 0.5, float(py), pz + 0.5)
    sim.player.facing_x = 0.0
    sim.player.facing_z = 1.0
    sim.monsters.clear()

    # 바닥 GRASS 블록을 target_block으로 조준한 상태에서 전방 2칸 goblin을 iron_axe/wood_axe로 공격
    ground_target = (px, py - 1, pz + 2)
    sim.world.set_block(ground_target[0], ground_target[1], ground_target[2], BlockId.GRASS, record_delta=False)

    for axe_id in ("iron_axe", "wood_axe"):
        sim.inventory.hotbar[0] = ItemStack(axe_id, 1)
        sim.select_hotbar(0)
        sim.player.attack_cooldown = 0.0
        sim.player.stamina = sim.player.max_stamina
        gob = MonsterEntity(
            entity_id=f"gob_{axe_id}",
            enemy_id="goblin",
            pos=Vec3(px + 0.5, float(py), pz + 2.0),
            hp=60.0,
            max_hp=60.0,
        )
        sim.monsters = [gob]
        evs = sim.step(0.05, InputState(primary_pressed=True, primary_held=True, target_block=ground_target))
        kinds = {e.kind for e in evs}
        assert EventKind.ATTACK_SWING in kinds, f"{axe_id} 좌클릭에서 ATTACK_SWING 미발행"
        assert EventKind.HIT in kinds, f"{axe_id} 좌클릭에서 HIT 미발행"
        assert gob.hp < 60.0, f"{axe_id} 근접 공격이 바닥 채굴에 막혀 0피해 발생"
        assert sim.player.mining_target is None

        # 쿨다운 중 좌클릭 유지 시에도 전투 중 바닥 채굴로 빠지지 않아야 함
        sim.step(0.05, InputState(primary_held=True, target_block=ground_target))
        assert sim.player.mining_target is None

    # 전방에 WOOD_LOG가 있고 그 앞에 적이 있어도 근접 전투가 우선
    log_pos = (px, py, pz + 2)
    sim.world.set_block(log_pos[0], log_pos[1], log_pos[2], BlockId.WOOD_LOG, record_delta=False)
    sim.player.attack_cooldown = 0.0
    gob_tree = MonsterEntity("gob_tree", "goblin", Vec3(px + 0.5, float(py), pz + 1.8), hp=60.0, max_hp=60.0)
    sim.monsters = [gob_tree]
    evs_tree = sim.step(0.05, InputState(primary_pressed=True, target_block=log_pos))
    assert any(e.kind == EventKind.HIT for e in evs_tree)
    assert gob_tree.hp < 60.0

    # 몬스터가 없을 때 WOOD_LOG를 조준하면 정상 벌목 진행
    sim.monsters.clear()
    sim.player.attack_cooldown = 0.0
    sim.step(0.05, InputState(primary_held=True, target_block=log_pos))
    assert sim.player.mining_target == log_pos
    assert sim.player.mining_progress > 0.0


def test_t8_dbg_f023_pedestal_break_invalidates_trophy_cache_same_tick() -> None:
    """DBG-F023: step() 내 보스 제단 철거 직후 _tick_trophy_summary가 무효화되어 player.hp가 즉시 클램프된다."""
    sim = _make_sim(4242)
    px = int(math.floor(sim.player.pos.x))
    py = int(math.floor(sim.player.pos.y))
    pz = int(math.floor(sim.player.pos.z))
    sim.inventory.hotbar[0] = ItemStack("iron_pickaxe", 1)
    sim.select_hotbar(0)

    ped_f = (px + 1, py, pz)
    ped_m = (px + 2, py, pz)
    ped_c = (px + 3, py, pz)
    sim.structures[ped_f] = StructureInstance("pf", "forest_pedestal", *ped_f, hp=180, max_hp=180)
    sim.structures[ped_m] = StructureInstance("pm", "mountain_pedestal", *ped_m, hp=180, max_hp=180)
    sim.structures[ped_c] = StructureInstance("pc", "crystal_pedestal", *ped_c, hp=180, max_hp=180)

    assert sim.effective_max_hp() == pytest.approx(135.0)
    sim.player.hp = sim.effective_max_hp()

    # 같은 step()에서 update_survival()이 캐시를 채운 뒤 _mine_block()이 제단을 철거
    # mountain_pedestal 제거 시 3제단 챔피언 보너스(+15) 소멸 -> 120.0 즉시 클램프
    sim.step(0.05, InputState(primary_held=True, target_block=ped_m))
    assert ped_m not in sim.structures
    assert sim.effective_max_hp() == pytest.approx(120.0)
    assert sim.player.hp <= sim.effective_max_hp()

    # forest_pedestal 제거 시 숲 제단(+20) 소멸 -> 100.0 즉시 클램프
    sim.step(0.05, InputState(primary_held=True, target_block=ped_f))
    assert ped_f not in sim.structures
    assert sim.effective_max_hp() == pytest.approx(100.0)
    assert sim.player.hp <= sim.effective_max_hp()

    # 외부에서 제단을 제거하더라도 다음 update_survival 틱에서 안전 클램프 보장
    sim.player.hp = 140.0
    sim.step(0.05, InputState())
    assert sim.player.hp <= sim.effective_max_hp()


def test_t8_dbg_f024_fishing_cast_boundary_never_self_cancels_same_tick() -> None:
    """DBG-F024: find_nearby_water()가 실수 중심 거리를 검사해 투척 성공 시 같은 틱에 자가 취소되지 않는다."""
    sim = _make_sim(4242)
    base_y = 15
    # 주변 20x20을 평탄 잔디로 초기화하고 단일 물 타일 (5, 15, 4)만 배치
    for z in range(-8, 12):
        for x in range(-8, 12):
            for y in range(base_y - 3, base_y + 4):
                bid = BlockId.GRASS if y <= base_y else BlockId.AIR
                sim.world.set_block(x, y, z, bid, record_delta=False)
    sim.world.set_block(5, base_y, 4, BlockId.WATER, record_delta=False)

    sim.inventory.hotbar[0] = ItemStack("fishing_rod", 1)
    sim.select_hotbar(0)

    # 기존 재현 좌표 (0.01, 16.05, 0.01) -> 물 중심 (5.5, 4.5) 실거리 7.092 > 6.5 이므로 투척 불가(자가취소 없음)
    sim.player.pos = Vec3(0.01, float(base_y + 1) + 0.05, 0.01)
    sim.fishing.reset()
    evs_far = sim.step(0.05, InputState(primary_pressed=True))
    assert not any(e.kind == EventKind.FISHING_CAST for e in evs_far)
    assert sim.fishing.active is False

    # 6.0 ~ 7.2 구간 스윕: FISHING_CAST가 발행된 모든 좌표는 같은 틱 말미에도 active=True 유지
    cast_success_count = 0
    for step_idx in range(15):
        offset = 0.01 + step_idx * 0.12
        sim.player.pos = Vec3(offset, float(base_y + 1) + 0.05, offset)
        sim.player.vel = Vec3(0.0, 0.0, 0.0)
        sim.fishing.reset()
        evs = sim.step(0.05, InputState(primary_pressed=True))
        if any(e.kind == EventKind.FISHING_CAST for e in evs):
            cast_success_count += 1
            assert sim.fishing.active is True, f"offset={offset:.2f}에서 투척 직후 같은 틱 자가 취소 발생"
            assert sim.fishing.cast_target is not None
            actual_d = math.hypot(sim.player.pos.x - sim.fishing.cast_target.x, sim.player.pos.z - sim.fishing.cast_target.z)
            assert actual_d <= 6.55
    assert cast_success_count >= 5


def test_t8_dbg_f025_night_raid_retries_dry_land_and_no_empty_waves() -> None:
    """DBG-F025: 야간 습격이 수면을 피해 지상 재샘플링하며 seed=13 day=1 포함 빈 습격 0건 및 count 일치를 보장한다."""
    for seed in range(1, 16):
        sim = _make_sim(seed)
        for day in (1, 2, 3, 5, 8):
            sim.monsters.clear()
            sim.clock.day_number = day
            sim.clock.time_of_day = 0.70
            assert sim.clock.phase == DayPhase.NIGHT
            sim.clock.raid_active = True
            sim.clock.raid_spawned_today = True
            evs = []
            bosses.handle_day_cycle_events(
                sim,
                raid_trigger=True,
                dawn_trigger=False,
                was_raid_active=False,
                was_raid_spawned=False,
                pre_raid_damage=0.0,
                events=evs,
            )
            raid_evs = [e for e in evs if e.kind == EventKind.RAID_START]
            raiders = [m for m in sim.monsters if m.is_raider]
            assert len(raid_evs) == 1, f"seed={seed}, day={day}: RAID_START 누락"
            assert len(raiders) > 0, f"seed={seed}, day={day}: 0마리 빈 습격 발생"
            assert raid_evs[0].payload["count"] == len(raiders)

    # 극단적 전원 수면 맵(스폰 불가)에서는 RAID_START 미발행 및 raid_active/raid_spawned_today 초기화
    sim_water = _make_sim(4242)
    sim_water.monsters.clear()
    sim_water.clock.day_number = 1
    sim_water.clock.time_of_day = 0.70
    sim_water.clock.raid_active = True
    sim_water.clock.raid_spawned_today = True
    orig_spawn = bosses.spawn_monster
    try:
        bosses.spawn_monster = lambda *args, **kwargs: None  # type: ignore[assignment]
        evs_empty = []
        bosses.handle_day_cycle_events(
            sim_water,
            raid_trigger=True,
            dawn_trigger=False,
            was_raid_active=False,
            was_raid_spawned=False,
            pre_raid_damage=0.0,
            events=evs_empty,
        )
        assert not any(e.kind == EventKind.RAID_START for e in evs_empty)
        assert sim_water.clock.raid_active is False
        assert sim_water.clock.raid_spawned_today is False
    finally:
        bosses.spawn_monster = orig_spawn


def test_t8_imp_f018_campfire_placed_unlit_and_first_interact_heals_once() -> None:
    """IMP-F018: 신규 배치 모닥불은 미활성 상태로 생성되어 첫 F 상호작용 시 +20 HP 회복과 점화가 1회 발동한다."""
    sim = _make_sim(4242)
    px = int(math.floor(sim.player.pos.x))
    py = int(math.floor(sim.player.pos.y))
    pz = int(math.floor(sim.player.pos.z))
    cf_pos = (px + 1, py, pz)
    sim.world.set_block(cf_pos[0], cf_pos[1] - 1, cf_pos[2], BlockId.GRASS, record_delta=False)
    sim.world.set_block(cf_pos[0], cf_pos[1], cf_pos[2], BlockId.AIR, record_delta=False)
    sim.structures.pop(cf_pos, None)

    sim.inventory.hotbar[0] = ItemStack("campfire", 1)
    sim.select_hotbar(0)
    sim.player.build_mode = True
    sim.step(0.05, InputState(secondary_pressed=True, place_block=cf_pos))

    assert cf_pos in sim.structures
    cf = sim.structures[cf_pos]
    assert cf.structure_type == "campfire"
    assert cf.activated is False

    # 1회차 F 상호작용: 점화 + 20 HP 즉시 회복 + toast.campfire_healed
    sim.player.hp = 50.0
    res1, evs1 = sim.interact_nearest()
    assert res1.ok is True
    assert res1.data == {"station": "campfire", "healed": True}
    assert cf.activated is True
    assert sim.player.hp == pytest.approx(70.0)
    assert any(e.kind == EventKind.TOAST and e.payload.get("text") == tr("toast.campfire_healed") for e in evs1)

    # 2회차 F 상호작용: 재회복 없음 + toast.campfire_set
    sim.player.hp = 50.0
    res2, evs2 = sim.interact_nearest()
    assert res2.ok is True
    assert res2.data == {"station": "campfire", "healed": False}
    assert sim.player.hp == pytest.approx(50.0)
    assert any(e.kind == EventKind.TOAST and e.payload.get("text") == tr("toast.campfire_set") for e in evs2)


def test_t8_dbg_f026_landmark_hp_invariants_and_waypoint_teleport_preload() -> None:
    """DBG-F026: 유적 횃불(40)·상자(180) HP==max_hp 불변식 및 미로드 랜드마크 청크 텔레포트 시 유적 생성 확인."""
    sim = _make_sim(42)
    # 1) 초기 스폰된 모든 유적 구조물이 hp == max_hp 충족
    landmark_structs = [
        st for st in sim.structures.values()
        if st.struct_id.startswith("lt_") or st.struct_id.startswith("loot_")
    ]
    assert landmark_structs, "시드 42 초기 랜드마크가 존재해야 함"
    for st in landmark_structs:
        assert st.hp == st.max_hp, f"{st.struct_id} ({st.structure_type}): hp={st.hp} != max_hp={st.max_hp}"
        if st.structure_type == "torch":
            assert st.hp == 40
        elif st.structure_type == "chest":
            assert st.hp == 180

    # 2) 미로드 건조 랜드마크 청크를 결정론적으로 찾아 웨이포인트 설치 후 텔레포트
    target_chunk: tuple[int, int] | None = None
    for cz in range(8, 28):
        for cx in range(8, 28):
            if (cx, cz) in sim.world.chunks:
                continue
            if hash2i(cx, cz, sim.meta.seed + 4099) % 10 != 0:
                continue
            wx = cx * CHUNK_SIZE + CHUNK_SIZE // 2
            wz = cz * CHUNK_SIZE + CHUNK_SIZE // 2
            _, h, is_river = sim.world.generator.sample_column(wx, wz)
            if not is_river and 14 < h < WORLD_HEIGHT - 8:
                target_chunk = (cx, cz)
                break
        if target_chunk is not None:
            break
    assert target_chunk is not None
    tcx, tcz = target_chunk
    ckey = f"{tcx},{tcz}"
    assert target_chunk not in sim.world.chunks
    assert ckey not in sim.claimed_landmarks

    # 청크 중심(유적 상자 위치)과 겹치지 않도록 4칸 옆에 웨이포인트 등록
    wp_x = tcx * CHUNK_SIZE + 2
    wp_z = tcz * CHUNK_SIZE + 2
    _, wp_h, _ = sim.world.generator.sample_column(wp_x, wp_z)
    wp_y = wp_h + 1
    sim.structures[(wp_x, wp_y, wp_z)] = StructureInstance(
        "wp_remote_t8", "waypoint_obelisk", wp_x, wp_y, wp_z, hp=220, max_hp=220, activated=True
    )

    res, _ = transport.teleport_to_waypoint(sim, "wp_remote_t8")
    assert res.ok is True
    assert ckey in sim.claimed_landmarks
    loot_id = f"loot_{tcx}_{tcz}"
    loot_st = next((st for st in sim.structures.values() if st.struct_id == loot_id), None)
    assert loot_st is not None and loot_st.hp == 180 and loot_st.max_hp == 180
    assert loot_id in sim.chests


def test_t8_dbg_f027_rowboat_and_minecart_solid_clearance() -> None:
    """DBG-F027: 나룻배 수면+1 고체 내부 배치 거부·석벽 정지 및 광산 수레 두부 고체 벽 정지를 검증한다."""
    sim = _make_sim(4242)
    wy = 18
    for x in range(-2, 12):
        for z in range(-2, 3):
            sim.world.set_block(x, wy - 1, z, BlockId.SAND, record_delta=False)
            sim.world.set_block(x, wy, z, BlockId.WATER, record_delta=False)
            for y in range(wy + 1, wy + 5):
                sim.world.set_block(x, y, z, BlockId.AIR, record_delta=False)

    # x=3 수면 위 2칸 높이 고체 석벽
    sim.world.set_block(3, wy + 1, 0, BlockId.STONE, record_delta=False)
    sim.world.set_block(3, wy + 2, 0, BlockId.STONE, record_delta=False)

    sim.player.pos = Vec3(0.5, float(wy) + 1.0, 0.5)
    assert transport.can_place_vehicle_at(sim, "rowboat", (3, wy + 1, 0)) is False
    assert transport.can_place_vehicle_at(sim, "rowboat", (3, wy, 0)) is False
    assert transport.can_place_vehicle_at(sim, "rowboat", (0, wy, 0)) is True

    boat = VehicleEntity("rb_t8", "rowboat", Vec3(0.5, float(wy) + 0.85, 0.5))
    sim.vehicles["rb_t8"] = boat
    sim.player.riding_vehicle_id = "rb_t8"
    for _ in range(60):
        sim.step(0.05, InputState(move_right=1.0, move_forward=0.0, camera_yaw_deg=0.0))
    assert boat.pos.x < 3.0
    assert sim.player.pos.x < 3.0

    # 광산 수레 두부(rail_y + 1) 고체 석벽 정지 검증
    sim.player.riding_vehicle_id = None
    ry = 22
    for x in range(0, 6):
        sim.world.set_block(x, ry - 1, 5, BlockId.STONE, record_delta=False)
        sim.world.set_block(x, ry, 5, BlockId.AIR, record_delta=False)
        sim.world.set_block(x, ry + 1, 5, BlockId.AIR, record_delta=False)
        sim.structures[(x, ry, 5)] = StructureInstance(f"rail_{x}", "rail_track", x, ry, 5)
    sim.world.set_block(3, ry + 1, 5, BlockId.STONE, record_delta=False)
    assert transport.can_place_vehicle_at(sim, "minecart", (3, ry, 5)) is False
    cart = VehicleEntity("mc_t8", "minecart", Vec3(0.5, float(ry) + 0.1, 5.5))
    sim.vehicles["mc_t8"] = cart
    sim.player.riding_vehicle_id = "mc_t8"
    for _ in range(40):
        sim.step(0.05, InputState(move_right=1.0, move_forward=0.0, camera_yaw_deg=0.0))
    assert cart.pos.x < 3.0


def test_t8_dbg_f028_atomic_craft_rollback_and_boss_aoe_vertical_bounds() -> None:
    """DBG-F028: execute_craft 공간 부족 실패 시 전 슬롯 불변 롤백 및 보스 AoE/2페이즈 수직 거리 제한을 검증한다."""
    # 1) execute_craft 원자적 롤백 (count=1, count=2)
    inv = InventoryState()
    inv.hotbar = [ItemStack("stone_sword", 1) for _ in range(len(inv.hotbar))]
    inv.backpack = [ItemStack("stone_sword", 1) for _ in range(len(inv.backpack))]
    inv.hotbar[0] = ItemStack("planks", 99)
    inv.backpack[0] = ItemStack("planks", 98)
    inv.backpack[1] = ItemStack("wood_log", 3)

    snap_before = (
        [(s.item_id, s.quantity) if s else None for s in inv.hotbar],
        [(s.item_id, s.quantity) if s else None for s in inv.backpack],
    )
    for cnt in (1, 2):
        res = execute_craft("craft_planks", inv, count=cnt)
        assert res.ok is False and res.reason == "toast.inv_full"
        snap_after = (
            [(s.item_id, s.quantity) if s else None for s in inv.hotbar],
            [(s.item_id, s.quantity) if s else None for s in inv.backpack],
        )
        assert snap_after == snap_before

    # 2) 3대 보스 AoE 및 2페이즈 전환 충격파의 수직 거리(dy > 3.5) 차단 확인
    for boss_id in ("forest_guardian", "mountain_golem_boss", "crystal_lord"):
        sim = _make_sim(4242)
        edef = ENEMIES[boss_id]
        mob = MonsterEntity(
            entity_id=f"b_{boss_id}",
            enemy_id=boss_id,
            pos=Vec3(0.5, 17.0, 0.5),
            hp=float(edef.max_hp) * 0.4,  # 2페이즈 전환 트리거
            max_hp=float(edef.max_hp),
            boss_phase=1,
            boss_skill_timer=0.01,
        )
        sim.player.pos = Vec3(0.5, 37.0, 0.5)  # dy = +20.0
        sim.player.hp = 100.0
        sim.player.impulse_x = 0.0
        sim.player.impulse_z = 0.0
        evs = []
        # Phase 2 전환 충격파
        bosses.update_boss_ai(sim, mob, edef, 0.05, 0.0, evs)
        assert sim.player.hp == pytest.approx(100.0)
        assert sim.player.impulse_x == pytest.approx(0.0)
        assert sim.player.impulse_z == pytest.approx(0.0)
        # 보스 AoE 발동
        mob.boss_skill_timer = 0.01
        bosses.update_boss_ai(sim, mob, edef, 0.05, 0.0, evs)
        assert sim.player.hp == pytest.approx(100.0)
        assert sim.player.impulse_x == pytest.approx(0.0)
        assert sim.player.impulse_z == pytest.approx(0.0)

        # 동일 수평 거리에서 dy=1.0 (<=3.5)이면 정상 피격/넉백
        sim.player.pos = Vec3(1.5, 18.0, 0.5)
        mob.boss_skill_timer = 0.01
        bosses.update_boss_ai(sim, mob, edef, 0.05, 1.0, evs)
        if boss_id == "crystal_lord":
            assert math.hypot(sim.player.impulse_x, sim.player.impulse_z) > 0.0
        else:
            assert sim.player.hp < 100.0


def test_t8_sec_f007_deserialization_orphan_chests_and_inventory_bool_guards() -> None:
    """SEC-F007: 작물/탈것/묘비 역직렬화 경계, 고아 상자 정리, InventoryState bool/음수 차단 및 chunk floor 정렬."""
    # 1) CropState.from_dict 경계 검증
    with pytest.raises(ValueError):
        CropState.from_dict({"x": 0, "y": -500, "z": 0, "crop_id": "wheat"})
    with pytest.raises(ValueError):
        CropState.from_dict({"x": 0, "y": WORLD_HEIGHT, "z": 0, "crop_id": "wheat"})
    with pytest.raises(ValueError):
        CropState.from_dict({"x": 0, "y": 15, "z": 0, "crop_id": "invalid_crop_xyz"})
    c_norm = CropState.from_dict({"x": 0, "y": 15, "z": 0, "crop_id": "wheat", "growth": 0.0, "stage": 3})
    assert c_norm.growth == 0.0 and c_norm.stage == 0
    c_mature = CropState.from_dict({"x": 0, "y": 15, "z": 0, "crop_id": "wheat", "growth": 100.0, "stage": 0})
    assert c_mature.stage == 3

    # 2) VehicleEntity / GravestoneEntity 빈 ID 차단
    for bad_id in ("", "   ", None, 123):
        with pytest.raises(ValueError):
            VehicleEntity.from_dict({"vehicle_id": bad_id, "kind": "rowboat", "pos": [0, 18, 0]})  # type: ignore[dict-item]
        with pytest.raises(ValueError):
            GravestoneEntity.from_dict({"stone_id": bad_id, "pos": [0, 18, 0], "items": []})  # type: ignore[dict-item]

    # 3) persistence.restore_snapshot 고아 chests 정리
    meta = WorldMeta(
        slot_id="t8_sec",
        world_name="SecTest",
        seed=4242,
        created_at="2026-12-25T00:00:00Z",
        updated_at="2026-12-25T00:00:00Z",
        schema_version=CURRENT_SCHEMA_VERSION,
    )
    snap = WorldSnapshot(
        player={"pos": [0.5, 18.0, 0.5]},
        structures=[StructureInstance("c_valid", "chest", 2, 18, 2)],
        chests={
            "c_valid": [ItemStack("berry", 3)],
            "orphan_chest_999": [ItemStack("crystal_shard", 50)],
        },
        vehicles=[{"vehicle_id": "", "kind": "rowboat", "pos": [0, 18, 0]}],
        gravestones=[{"stone_id": "   ", "pos": [0, 18, 0], "items": [{"item_id": "berry", "quantity": 1}]}],
        crops=[{"crop_id": "invalid_crop_xyz", "x": 1, "y": 16, "z": 1}, {"crop_id": "wheat", "x": 1, "y": -5, "z": 1}],
    )
    restored = SimulationEngine(meta, snapshot=snap)
    assert "c_valid" in restored.chests
    assert "orphan_chest_999" not in restored.chests
    assert restored.vehicles == {}
    assert restored.gravestones == []
    assert restored.crops == {}

    # 4) InventoryState.add_item / remove_item bool 및 <= 0 차단
    inv = InventoryState()
    assert inv.add_item("dirt", True) == 1  # type: ignore[arg-type]
    assert inv.count_item("dirt") == 0
    assert inv.add_item("dirt", False) == 0  # type: ignore[arg-type]
    assert inv.count_item("dirt") == 0
    assert inv.add_item("dirt", -5) == -5
    assert inv.count_item("dirt") == 0
    assert inv.add_item("dirt", 5) == 0
    assert inv.remove_item("dirt", True) is False  # type: ignore[arg-type]
    assert inv.remove_item("dirt", False) is False  # type: ignore[arg-type]
    assert inv.remove_item("dirt", -5) is False
    assert inv.remove_item("dirt", 0) is False
    assert inv.count_item("dirt") == 5

    # 5) Turn 8 Info polish: update_loaded_chunks(-0.4, -0.4, max_new_chunks=1)과 is_chunk_loaded_at 일치
    wm = WorldMap(4242)
    added, _ = wm.update_loaded_chunks(-0.4, -0.4, load_radius=0, max_new_chunks=1)
    assert added == [(-1, -1)]
    assert wm.is_chunk_loaded_at(-0.4, -0.4) is True
