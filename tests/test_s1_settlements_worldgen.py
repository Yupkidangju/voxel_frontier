"""Milestone S1 단위 테스트: 절차적 거점·도로·다리·안전지대 공간 계획 및 월드젠 통합."""

from __future__ import annotations

import ast
import math
from pathlib import Path
import re

import pytest

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.math_utils import floor_div_mod
from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    CHUNK_SIZE,
    CURRENT_SCHEMA_VERSION,
    GameMode,
    SEA_LEVEL,
    Vec3,
    WORLD_HEIGHT,
    WorldMeta,
)
from voxel_frontier.data.catalog import BLOCKS
from voxel_frontier.game import transport
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.generator import WorldGenerator
from voxel_frontier.world.physics import move_and_collide_detailed

PLAYER_HALF_W = 0.30
PLAYER_HEIGHT = 1.70
from voxel_frontier.world import settlements as settlements_mod
from voxel_frontier.world.settlements import (
    SPAWN_SANCTUARY_MAX_X,
    SPAWN_SANCTUARY_MAX_Z,
    SPAWN_SANCTUARY_MIN_X,
    SPAWN_SANCTUARY_MIN_Z,
    SettlementPlan,
    build_settlement_plan,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

MULTI_SEEDS: tuple[int, ...] = (
    4242,
    42,
    1,
    2,
    3,
    4,
    5,
    6,
    7,
    8,
    9,
    10,
    11,
    12,
    13,
    14,
    15,
    777,
    1337,
    99999,
    0,
    101,
    2025,
    7777,
)


def _dist_to_sanctuary(x: float, z: float) -> float:
    dx = (
        SPAWN_SANCTUARY_MIN_X - x
        if x < SPAWN_SANCTUARY_MIN_X
        else (x - SPAWN_SANCTUARY_MAX_X if x > SPAWN_SANCTUARY_MAX_X else 0.0)
    )
    dz = (
        SPAWN_SANCTUARY_MIN_Z - z
        if z < SPAWN_SANCTUARY_MIN_Z
        else (z - SPAWN_SANCTUARY_MAX_Z if z > SPAWN_SANCTUARY_MAX_Z else 0.0)
    )
    return math.hypot(dx, dz)


def _in_sanctuary(wx: int, wz: int) -> bool:
    return (
        SPAWN_SANCTUARY_MIN_X <= wx <= SPAWN_SANCTUARY_MAX_X
        and SPAWN_SANCTUARY_MIN_Z <= wz <= SPAWN_SANCTUARY_MAX_Z
    )


# ---------------------------------------------------------------------------
# 1. 경계 타입·아키텍처·보안·위생 계약
# ---------------------------------------------------------------------------


def test_core_types_and_locked_counts() -> None:
    assert GameMode.SHOP.value == "shop"
    assert GameMode.PORTAL.value == "portal"
    assert GameMode.INN.value == "inn"
    assert isinstance(GameMode.SHOP, str)
    assert CURRENT_SCHEMA_VERSION == 4
    assert len(BlockId) == 40
    assert len(EventKind) == 34


def test_s1_modules_ast_isolation_security_and_comment_hygiene() -> None:
    s1_files = [
        REPO_ROOT / "src/voxel_frontier/core/types.py",
        REPO_ROOT / "src/voxel_frontier/world/settlements.py",
        REPO_ROOT / "src/voxel_frontier/world/generator.py",
        REPO_ROOT / "src/voxel_frontier/world/chunk.py",
    ]
    banned_modules = {
        "ursina",
        "panda3d",
        "direct",
        "numpy",
        "scipy",
        "matplotlib",
        "tkinter",
        "cv2",
        "pygame",
        "pickle",
        "_pickle",
        "cPickle",
        "marshal",
        "shelve",
        "runpy",
    }
    banned_calls = {"__import__", "exec", "eval"}
    version_tag_re = re.compile(r"\[v\d+\.\d+\.\d+\]")

    for path in s1_files:
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in banned_modules, f"{path}: banned import {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                assert top not in banned_modules, f"{path}: banned from-import {node.module}"
            elif isinstance(node, ast.Name) and node.id in banned_calls:
                raise AssertionError(f"{path}: banned name {node.id}")
        for line in src.splitlines():
            idx = line.find("#")
            if idx >= 0:
                comment = line[idx:]
                assert not version_tag_re.search(comment), f"{path}: version tag in comment: {comment}"


# ---------------------------------------------------------------------------
# 2. 결정론 및 LRU-32 캐시 검증
# ---------------------------------------------------------------------------


def test_settlement_plan_determinism_and_lru32_cache() -> None:
    settlements_mod._PLAN_CACHE.clear()
    g1 = WorldGenerator(4242)
    g2 = WorldGenerator(4242)
    w1 = WorldMap(4242)

    p1 = g1.settlement_plan
    p2 = g2.settlement_plan
    p3 = w1.settlement_plan
    assert isinstance(p1, SettlementPlan)
    assert p1 is p2
    assert p1 is p3

    # 캐시 초기화 후 재생성 시 완전 동일
    settlements_mod._PLAN_CACHE.clear()
    p_rebuilt = build_settlement_plan(4242, WorldGenerator(4242))
    assert p_rebuilt is not p1
    assert p_rebuilt.settlements == p1.settlements
    assert p_rebuilt.roads == p1.roads
    assert p_rebuilt.bridges == p1.bridges
    assert p_rebuilt.affected_chunks == p1.affected_chunks

    # 커스텀/스텁 제너레이터 및 동일 이름 위장 클래스는 캐시를 오염시키지 않고 직접 계산
    class _CustomGen(WorldGenerator):
        pass

    cache_size_before = len(settlements_mod._PLAN_CACHE)
    p_custom = build_settlement_plan(4242, _CustomGen(4242))
    assert p_custom is not p_rebuilt
    assert len(settlements_mod._PLAN_CACHE) == cache_size_before

    class _SpoofWrapper:
        @staticmethod
        def make(seed_val: int):
            class WorldGenerator:  # noqa: N801 - 동일 클래스명 위장 캐시 오염 방어 테스트
                def __init__(self, s: int) -> None:
                    self.seed = s

                def sample_column(self, wx: int, wz: int):
                    return (BiomeId.MEADOW_RIVER, 16, False)

            return WorldGenerator(seed_val)

    spoof_seed = 8001
    settlements_mod._PLAN_CACHE.pop(spoof_seed, None)
    p_spoof = build_settlement_plan(spoof_seed, _SpoofWrapper.make(spoof_seed))
    assert spoof_seed not in settlements_mod._PLAN_CACHE
    p_real = WorldGenerator(spoof_seed).settlement_plan
    assert p_real is not p_spoof
    assert settlements_mod._PLAN_CACHE[spoof_seed] is p_real

    # LRU-32 퇴거 동작 확인 (33개 고유 시드)
    settlements_mod._PLAN_CACHE.clear()
    sentinel = build_settlement_plan(1000, WorldGenerator(1000))
    for s in range(1001, 1033):
        build_settlement_plan(s, WorldGenerator(s))
    assert len(settlements_mod._PLAN_CACHE) == 32
    assert 1000 not in settlements_mod._PLAN_CACHE
    assert 1032 in settlements_mod._PLAN_CACHE
    assert sentinel.seed == 1000


# ---------------------------------------------------------------------------
# 3. 24-시드 다중 링 배치, 계층 능력, 밀집 방지, 스폰 보호 구역 검증
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", MULTI_SEEDS)
def test_multiseed_spatial_invariants_and_anti_clumping(seed: int) -> None:
    gen = WorldGenerator(seed)
    plan = gen.settlement_plan

    cities = [s for s in plan.settlements if s.kind == "city"]
    villages = [s for s in plan.settlements if s.kind == "village"]
    inns = [s for s in plan.settlements if s.kind == "inn"]

    assert len(cities) >= 2
    assert len(villages) >= 4
    assert len(inns) >= 2

    # 고유 한국어 명칭 및 유효 바이옴
    names = [s.name for s in plan.settlements]
    assert len(names) == len(set(names))
    assert all(isinstance(n, str) and len(n.strip()) >= 2 for n in names)
    assert all(isinstance(s.biome, BiomeId) for s in plan.settlements)

    # 시작 도시 및 변경 도시 거리 범위
    start_city = plan.settlement_by_id["start_city"]
    start_dist = math.hypot(start_city.center_x, start_city.center_z)
    assert 22.0 <= start_dist <= 30.0
    frontier_city = plan.settlement_by_id["city_1"]
    frontier_dist = math.hypot(frontier_city.center_x, frontier_city.center_z)
    assert 175.0 <= frontier_dist <= 235.0

    # 시작 도시 진입 도로 지선이 스폰 시야 거리(<=12m)까지 도달하며 보호 구역 미침범
    spawn_spurs = [sp for sp in plan.spurs if sp.edge_id == "spur:start_city:spawn"]
    assert len(spawn_spurs) == 1
    spur_end_x, _, spur_end_z = spawn_spurs[0].centerline[-1]
    assert math.hypot(spur_end_x, spur_end_z) <= 12.0
    assert not _in_sanctuary(spur_end_x, spur_end_z)

    # 거점 유형별 시설·NPC·능력 계약
    for s in cities:
        assert s.has_shop and s.has_inn and s.has_portal
        assert s.portal_pos is not None
        assert s.footprint_radius == 12 and s.safe_radius == 18.0
        fac_kinds = {f.kind for f in s.facilities}
        assert {"portal", "shop", "inn", "workbench", "furnace", "cooking_pot", "alchemy_bench", "signpost", "boundary_post"}.issubset(fac_kinds)
        npc_roles = {n.role for n in s.npcs}
        assert npc_roles == {"shopkeeper", "innkeeper", "portal_keeper", "guard", "villager"}

    for s in villages:
        assert (not s.has_shop) and s.has_inn and s.has_portal
        assert s.portal_pos is not None
        assert s.footprint_radius == 8 and s.safe_radius == 14.0
        fac_kinds = {f.kind for f in s.facilities}
        assert {"portal", "inn", "signpost", "boundary_post"}.issubset(fac_kinds)
        assert fac_kinds.isdisjoint({"shop", "workbench", "furnace", "cooking_pot", "alchemy_bench"})
        npc_roles = {n.role for n in s.npcs}
        assert {"innkeeper", "portal_keeper", "villager"}.issubset(npc_roles)

    all_road_pts = [pt for edge in plan.roads for pt in edge.centerline]
    for s in inns:
        assert (not s.has_shop) and s.has_inn and (not s.has_portal)
        assert s.portal_pos is None
        assert s.footprint_radius == 5 and s.safe_radius == 10.0
        assert any(n.role == "innkeeper" for n in s.npcs)
        min_road_d = min(math.hypot(s.center_x - rx, s.center_z - rz) for rx, _, rz in all_road_pts)
        assert min_road_d <= 12.0, f"seed={seed} {s.settlement_id} too far from road: {min_road_d:.2f}"

    # 밀집 방지 거리 매트릭스 및 안전지대 비중첩
    recs = plan.settlements
    for i in range(len(recs)):
        a = recs[i]
        # 스폰 보호 구역 완전 배제
        assert _dist_to_sanctuary(a.center_x, a.center_z) > a.safe_radius + 1.0
        for j in range(i + 1, len(recs)):
            b = recs[j]
            d = math.hypot(a.center_x - b.center_x, a.center_z - b.center_z)
            assert d > a.safe_radius + b.safe_radius + 6.0
            if a.kind == "city" and b.kind == "city":
                assert d >= 150.0
            elif a.kind != "inn" and b.kind != "inn":
                assert d >= 85.0
            elif a.kind == "inn" and b.kind == "inn":
                assert d >= 60.0
            else:
                assert d >= 45.0

    # 주 도로 및 모든 지선 연속성 (|dy|<=1, 4-연결, 보호 구역 미침범, 거점 부지 미관통) 및 다리 규격
    main_cl_y: dict[tuple[int, int], int] = {}
    for edge in plan.roads:
        assert edge.from_id in plan.settlement_by_id
        assert edge.to_id in plan.settlement_by_id
        for x, y, z in edge.centerline:
            main_cl_y[(x, z)] = max(main_cl_y.get((x, z), -999), y)

    for edge in list(plan.roads) + list(plan.spurs):
        cl = edge.centerline
        assert len(cl) >= 2
        for k, (x1, y1, z1) in enumerate(cl):
            assert not _in_sanctuary(x1, z1), f"seed={seed} {edge.edge_id} entered sanctuary at {(x1, y1, z1)}"
            if k > 0:
                x0, y0, z0 = cl[k - 1]
                assert abs(x1 - x0) + abs(z1 - z0) == 1
                assert abs(y1 - y0) <= 1
            if 0 < k < len(cl) - 1:
                for rec in plan.settlements:
                    assert not (
                        abs(x1 - rec.center_x) <= rec.footprint_radius
                        and abs(z1 - rec.center_z) <= rec.footprint_radius
                    ), f"seed={seed} {edge.edge_id} intruded into {rec.settlement_id} at {(x1, y1, z1)}"
        for span in edge.bridges:
            assert span.min_deck_y >= SEA_LEVEL + 2
            if len(span.cells) >= 4:
                for _, deck_y, _ in span.cells[1:-1]:
                    assert deck_y >= SEA_LEVEL + 3
            for px, bot_y, top_y, pz in span.pier_columns:
                assert 1 <= bot_y <= top_y < WORLD_HEIGHT

    for spur in plan.spurs:
        if spur.to_id == "road_junction":
            ex, ey, ez = spur.centerline[-1]
            assert (ex, ez) in main_cl_y
            assert main_cl_y[(ex, ez)] == ey, f"seed={seed} {spur.edge_id} junction dy mismatch"

    # 스폰 보호 구역 내 오버레이 편집/수목 억제 0건 보장
    for (cx, cz), ov in plan.affected_chunks.items():
        base_x = cx * CHUNK_SIZE
        base_z = cz * CHUNK_SIZE
        for lx, lz, _, _, _ in ov.column_grades:
            assert not _in_sanctuary(base_x + lx, base_z + lz)
        for lx, y, lz, _ in ov.voxels:
            assert 1 <= y < WORLD_HEIGHT
            assert not _in_sanctuary(base_x + lx, base_z + lz)
        for col_idx in ov.no_foliage:
            lz, lx = divmod(col_idx, CHUNK_SIZE)
            assert not _in_sanctuary(base_x + lx, base_z + lz)


# ---------------------------------------------------------------------------
# 4. 실제 생성 청크 기반 복셀 무결성, 보트 통과, 도로 step-up 물리 검증
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", (4242, 42, 777, 1337))
def test_generated_chunks_blueprint_integrity_bedrock_and_zero_floating_wood_or_leaves(
    seed: int,
) -> None:
    world = WorldMap(seed)
    plan = world.settlement_plan

    # 모든 거점의 NPC, 시설, 포탈, 리스폰 지점 발판 및 +4 AIR 헤드룸 검증
    for rec in plan.settlements:
        cx_min, _ = floor_div_mod(rec.center_x - rec.footprint_radius - 3, CHUNK_SIZE)
        cx_max, _ = floor_div_mod(rec.center_x + rec.footprint_radius + 3, CHUNK_SIZE)
        cz_min, _ = floor_div_mod(rec.center_z - rec.footprint_radius - 3, CHUNK_SIZE)
        cz_max, _ = floor_div_mod(rec.center_z + rec.footprint_radius + 3, CHUNK_SIZE)
        for cz in range(cz_min, cz_max + 1):
            for cx in range(cx_min, cx_max + 1):
                chunk = world.ensure_chunk(cx, cz)
                # y=0 기반암 절대 보존
                for col_idx in range(CHUNK_SIZE * CHUNK_SIZE):
                    assert chunk.blocks[col_idx] == BlockId.SLATE_STONE

        check_tiles: list[tuple[int, int, int]] = []
        if rec.portal_pos is not None:
            check_tiles.append(rec.portal_pos)
        check_tiles.append(
            (
                math.floor(rec.inn_respawn_pos[0]),
                rec.base_y + 1,
                math.floor(rec.inn_respawn_pos[2]),
            )
        )
        for npc in rec.npcs:
            check_tiles.append((math.floor(npc.x), int(npc.y), math.floor(npc.z)))
        for fac in rec.facilities:
            check_tiles.append((fac.x, fac.y, fac.z))

        for tx, stand_y, tz in check_tiles:
            floor_bid = world.get_block(tx, stand_y - 1, tz)
            assert BLOCKS[floor_bid].solid and floor_bid != BlockId.WOOD_LOG, (
                f"seed={seed} {rec.settlement_id} tile {(tx, stand_y, tz)} invalid floor {floor_bid}"
            )
            for dy in range(4):
                assert world.get_block(tx, stand_y + dy, tz) == BlockId.AIR, (
                    f"seed={seed} {rec.settlement_id} blocked headroom at {(tx, stand_y + dy, tz)}"
                )
            assert world.get_surface_y(tx, tz) == stand_y
            assert world.get_terrain_surface_y(tx, tz) == stand_y

        # 도시·마을 포탈 아치 좌우 기둥(±2, by+1..3) 및 상인방(by+4, 중앙 수정 키스톤) 무결성 검증
        if rec.kind in ("city", "village"):
            for px in (-2, 2):
                for dy in (1, 2, 3):
                    assert world.get_block(rec.center_x + px, rec.base_y + dy, rec.center_z - 2) == BlockId.SLATE_STONE
            for lx in range(-2, 3):
                expected = BlockId.CRYSTAL_BLOCK if lx == 0 else BlockId.SLATE_STONE
                assert world.get_block(rec.center_x + lx, rec.base_y + 4, rec.center_z - 2) == expected

        # 거점 반경 내 부유 원목 / 부유 고아 LEAVES 0건 검증
        log_blocks = (BlockId.WOOD_LOG, BlockId.PINE_LOG, BlockId.FROST_LOG, BlockId.CRYSTAL_LOG)
        for wz in range(rec.center_z - rec.footprint_radius - 2, rec.center_z + rec.footprint_radius + 3):
            for wx in range(rec.center_x - rec.footprint_radius - 2, rec.center_x + rec.footprint_radius + 3):
                for y in range(1, WORLD_HEIGHT):
                    bid = world.get_block(wx, y, wz)
                    if bid in log_blocks:
                        below = world.get_block(wx, y - 1, wz)
                        assert below != BlockId.AIR, f"floating log {bid} at {(wx, y, wz)} seed={seed}"
                    elif bid == BlockId.LEAVES:
                        # 자연 나무 수관 반경(±2, 수직 -4..+2) 내 원목 줄기 존재 필수
                        has_trunk = False
                        for dz in range(-2, 3):
                            for dx in range(-2, 3):
                                for dy in range(-4, 3):
                                    ny = y + dy
                                    if 1 <= ny < WORLD_HEIGHT and world.get_block(wx + dx, ny, wz + dz) in log_blocks:
                                        has_trunk = True
                                        break
                                if has_trunk:
                                    break
                            if has_trunk:
                                break
                        assert has_trunk, f"floating orphan LEAVES at {(wx, y, wz)} seed={seed}"


def test_road_headroom_and_physics_step_up_on_actual_ramp() -> None:
    world = WorldMap(4242)
    plan = world.settlement_plan

    # 도로 중심선 헤드룸 및 실제 +1 오르막 구간 탐색
    ramp_sample: tuple[tuple[int, int, int], tuple[int, int, int]] | None = None
    for edge in plan.roads:
        cl = edge.centerline
        for k, (x, deck_y, z) in enumerate(cl):
            assert BLOCKS[world.get_block(x, deck_y, z)].solid
            for dy in range(1, 5):
                assert world.get_block(x, deck_y + dy, z) == BlockId.AIR
            if ramp_sample is None and k > 0:
                px, py, pz = cl[k - 1]
                if deck_y == py + 1:
                    ramp_sample = ((px, py, pz), (x, deck_y, z))

    assert ramp_sample is not None, "Expected at least one +1 ascending road ramp on seed=4242"
    (lo_x, lo_y, lo_z), (hi_x, hi_y, hi_z) = ramp_sample
    assert plan.is_road_step(hi_x, hi_y, hi_z)

    # 실제 move_and_collide_detailed로 점프 없이 1블록 단차 자동 오름 검증
    dx = hi_x - lo_x
    dz = hi_z - lo_z
    pos = Vec3(lo_x + 0.5, float(lo_y + 1), lo_z + 0.5)
    vel = Vec3(dx * 5.0, 0.0, dz * 5.0)
    stepped = False
    for _ in range(12):
        res = move_and_collide_detailed(
            pos,
            vel,
            0.05,
            PLAYER_HALF_W,
            PLAYER_HEIGHT,
            world.is_solid,
            was_on_ground=True,
            step_query=plan.is_road_step,
            step_height=1.05,
        )
        vel.x = dx * 5.0
        vel.z = dz * 5.0
        if res.stepped_up:
            stepped = True
        if pos.y >= hi_y + 0.99:
            break
    assert stepped and pos.y >= hi_y + 0.99

    # 성벽(비-도로 스텝)에는 자동 오름 금지 확인
    sc = plan.settlement_by_id["start_city"]
    wall_x = sc.center_x + 3
    wall_z = sc.center_z + sc.footprint_radius
    assert not plan.is_road_step(wall_x, sc.base_y + 1, wall_z)


def test_bridges_grounded_piers_and_real_rowboat_clearance() -> None:
    # 수역 다리(길이 >= 4)가 존재하는 시드들에서 실제 보트 통행 및 하상 접지 검증
    verified_water_bridges = 0
    for seed in (4242, 42, 777, 1337, 1, 2):
        meta = WorldMeta(
            schema_version=CURRENT_SCHEMA_VERSION,
            slot_id=f"test_s1_{seed}",
            world_name=f"S1-{seed}",
            seed=seed,
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        sim = SimulationEngine(meta)
        plan = sim.world.settlement_plan
        for span in plan.bridges:
            if len(span.cells) < 4:
                continue
            mid_x, mid_y, mid_z = span.cells[len(span.cells) // 2]
            _, nat_h, _ = sim.world.generator.sample_column(mid_x, mid_z)
            if nat_h >= SEA_LEVEL:
                continue
            # 청크 로드 보장
            cx, _ = floor_div_mod(mid_x, CHUNK_SIZE)
            cz, _ = floor_div_mod(mid_z, CHUNK_SIZE)
            sim.world.ensure_chunk(cx, cz)

            assert mid_y >= SEA_LEVEL + 3
            assert sim.world.get_block(mid_x, SEA_LEVEL, mid_z) == BlockId.WATER
            assert sim.world.get_block(mid_x, SEA_LEVEL + 1, mid_z) == BlockId.AIR
            assert sim.world.get_block(mid_x, SEA_LEVEL + 2, mid_z) == BlockId.AIR
            assert sim.world.get_block(mid_x, mid_y, mid_z) == BlockId.BRIDGE_PLANK

            # 실제 transport._has_rowboat_clearance() 통과 확인
            assert transport._has_rowboat_clearance(sim, mid_x, SEA_LEVEL, mid_z, loaded_only=False)

            # 미니맵 캐시 get_cached_column()이 다리 아래 수면을 여전히 물로 유지
            cached = sim.world.get_cached_column(mid_x, mid_z)
            assert cached is not None
            _, cached_h, cached_is_water = cached
            assert cached_h < SEA_LEVEL and cached_is_water

            # 교각 하상 접지 및 부유 WOOD_LOG 없음 확인
            for px, bot_y, top_y, pz in span.pier_columns:
                _, bed_h, _ = sim.world.generator.sample_column(px, pz)
                assert bot_y <= max(1, bed_h)
                for py in range(bot_y, top_y + 1):
                    bid = sim.world.get_block(px, py, pz)
                    assert BLOCKS[bid].solid
                    if bid == BlockId.WOOD_LOG:
                        assert sim.world.get_block(px, py - 1, pz) != BlockId.AIR

            verified_water_bridges += 1

    assert verified_water_bridges >= 3


# ---------------------------------------------------------------------------
# 5. SettlementPlan 8개 쿼리 메서드 및 비정상 입력 방어 검증
# ---------------------------------------------------------------------------


def test_settlement_plan_all_8_query_methods_and_malformed_inputs() -> None:
    plan = WorldGenerator(4242).settlement_plan
    sc = plan.settlement_by_id["start_city"]
    v1 = plan.settlement_by_id["village_1"]
    inn1 = next(s for s in plan.settlements if s.kind == "inn")

    # 1 & 2) safe_zone_at / is_in_safe_zone
    assert plan.safe_zone_at(sc.center_x, sc.center_z) == sc
    assert plan.is_in_safe_zone(sc.center_x + sc.safe_radius, sc.center_z)
    assert plan.safe_zone_at(0.0, 0.0) is None
    assert not plan.is_in_safe_zone(0.0, 0.0)

    # 3) is_protected_block
    assert plan.is_protected_block(sc.center_x, sc.base_y, sc.center_z)
    assert plan.is_protected_block(sc.center_x, sc.base_y - 1, sc.center_z)
    assert not plan.is_protected_block(sc.center_x, sc.base_y - 2, sc.center_z)
    assert not plan.is_protected_block(0, 16, 0)
    if plan.bridges:
        bx, by, bz = plan.bridges[0].cells[0]
        assert plan.is_protected_block(bx, by, bz)

    # 4 & 5) is_road_step / road_cell_kind
    r0_x, r0_y, r0_z = plan.roads[0].centerline[len(plan.roads[0].centerline) // 2]
    assert plan.is_road_step(r0_x, r0_y, r0_z)
    assert not plan.is_road_step(r0_x, r0_y + 1, r0_z)
    assert plan.road_cell_kind(r0_x, r0_z) in ("road", "bridge")
    assert plan.road_cell_kind(0, 0) is None

    # 6) nearby_station_types (도시에만 공용 제작대 존재, 마을/여관/스폰에는 없음)
    wb = next(f for f in sc.facilities if f.kind == "workbench")
    near = plan.nearby_station_types(wb.x + 0.5, float(wb.y), wb.z + 0.5, 6.0)
    assert {"workbench", "furnace", "cooking_pot"}.issubset(near)
    assert plan.nearby_station_types(v1.center_x, float(v1.base_y + 1), v1.center_z, 12.0) == set()
    assert plan.nearby_station_types(0.5, 17.0, 0.5, 6.0) == set()

    # 7) list_portal_settlements (도시+마을 포함, 여관 제외)
    portals = plan.list_portal_settlements()
    portal_ids = {s.settlement_id for s in portals}
    assert sc.settlement_id in portal_ids
    assert v1.settlement_id in portal_ids
    assert inn1.settlement_id not in portal_ids
    assert all(s.has_portal and s.portal_pos is not None for s in portals)

    # 8) nearest_settlement
    nearest_all = plan.nearest_settlement(0.0, 0.0)
    assert nearest_all is not None
    assert nearest_all[0].settlement_id == "start_city"
    assert 22.0 <= nearest_all[1] <= 30.0
    nearest_inn = plan.nearest_settlement(0.0, 0.0, kind="inn")
    assert nearest_inn is not None and nearest_inn[0].kind == "inn"

    # 비정상 입력 방어 (bool, NaN, Inf, None, 잘못된 문자열)
    bad_nums = (True, False, float("nan"), float("inf"), float("-inf"), None, "42")
    for bad in bad_nums:
        assert plan.safe_zone_at(bad, 0.0) is None  # type: ignore[arg-type]
        assert not plan.is_in_safe_zone(0.0, bad)  # type: ignore[arg-type]
        assert not plan.is_protected_block(bad, 16, 0)  # type: ignore[arg-type]
        assert not plan.is_road_step(0, bad, 0)  # type: ignore[arg-type]
        assert plan.road_cell_kind(bad, 0) is None  # type: ignore[arg-type]
        assert plan.nearby_station_types(bad, 16.0, 0.0, 5.0) == set()  # type: ignore[arg-type]
        assert plan.nearest_settlement(bad, 0.0) is None  # type: ignore[arg-type]
    assert plan.nearby_station_types(sc.center_x, float(sc.base_y), sc.center_z, -1.0) == set()
    assert plan.nearest_settlement(0.0, 0.0, kind="castle") is None  # type: ignore[arg-type]

    # 초대형 float/int 오버플로 및 y 경계값 방어
    assert plan.nearby_station_types(1e200, 16.0, 0.0, 1e160) == set()
    assert plan.nearest_settlement(1.5e308, 1.5e308) is None
    assert not plan.is_protected_block(sc.center_x, 10**400, sc.center_z)
    assert not plan.is_protected_block(sc.center_x, WORLD_HEIGHT, sc.center_z)
    assert not plan.is_protected_block(sc.center_x, 0, sc.center_z)


# ---------------------------------------------------------------------------
# 6. 기존 잠금 좌표(SEED_4242_* 및 seed=42 미니맵 프로브) 100% 보존 검증
# ---------------------------------------------------------------------------


def test_seed_4242_locked_probes_and_landmarks_preserved() -> None:
    world = WorldMap(4242)
    plan = world.settlement_plan

    # 스폰·수역·시작 나무
    assert world.get_surface_y(0, 0) == 17
    assert world.get_block(0, 16, 0) == BlockId.GRASS
    assert world.get_block(-6, 14, 3) == BlockId.WATER
    assert world.get_block(-6, 15, 3) == BlockId.AIR
    assert world.get_block(6, 14, -3) == BlockId.WATER
    assert world.get_block(6, 15, -3) == BlockId.AIR
    assert world.get_block(6, 16, -3) == BlockId.AIR
    assert world.get_block(2, 17, -4) == BlockId.WOOD_LOG

    # SEED_4242_TREE_RUIN_POS = (-40, -40)
    assert world.get_surface_y(-40, -40) == 20
    assert world.get_terrain_surface_y(-40, -40) == 16
    assert world.get_block(-40, 19, -40) == BlockId.WOOD_LOG
    assert world.get_block(-40, 15, -40) == BlockId.GRASS
    assert not plan.is_in_safe_zone(-40, -40)

    # SEED_4242_BIOME_DRY_POS
    for bx, bz in ((0, 0), (18, 2), (22, -8), (-60, 66)):
        assert not plan.is_in_safe_zone(bx, bz)
        assert plan.road_cell_kind(bx, bz) is None

    # SEED_4242_INITIAL_LANDMARKS & SEED_4242_LANDMARK_CHUNKS
    lm_centers = (
        (-24, 40),
        (-40, -40),
        (24, 40),
        (40, -24),
        (40, -40),
        (40, 24),
        (56, 8),
        (56, 24),
        (-120, -136),
        (-200, -216),
    )
    for lwx, lwz in lm_centers:
        assert not plan.is_in_safe_zone(lwx, lwz)
        assert plan.road_cell_kind(lwx, lwz) is None


def test_seed_42_minimap_probe_coordinates_preserved() -> None:
    world = WorldMap(42)
    plan = world.settlement_plan

    for wx, wz in ((-48, 48), (-42, 48), (-39, 48), (0, 48)):
        assert not plan.is_in_safe_zone(wx, wz)
        assert plan.road_cell_kind(wx, wz) is None

    assert world.get_block(-39, 14, 48) == BlockId.WATER
    assert world.get_block(-48, 14, 48) != BlockId.WATER
    assert world.get_block(-42, 14, 48) == BlockId.SAND
    cached_shore = world.get_cached_column(-42, 48)
    assert cached_shore is not None and cached_shore[1] == 14


# ---------------------------------------------------------------------------
# 7. 적대적 멀티시드 회귀 검증 (보호 구역 우회·교각 접지·교량 보존·성벽 스텝 차단·이정표)
# ---------------------------------------------------------------------------


def test_s1_adversarial_regressions_sanctuary_footprints_piers_bridges_walls_and_signpost() -> None:
    # 1) 스폰 보호 구역 우회 + start_city:signpost_approach 바닥 접지 (seeds 131, 132, 142, 513)
    for seed in (131, 132, 142, 513):
        world = WorldMap(seed)
        plan = world.settlement_plan
        for edge in list(plan.roads) + list(plan.spurs):
            for x, y, z in edge.centerline:
                assert not _in_sanctuary(x, z), f"seed={seed} {edge.edge_id} crossed sanctuary"
        sc = plan.settlement_by_id["start_city"]
        sign = next(f for f in sc.facilities if f.facility_id == "start_city:signpost_approach")
        floor_bid = world.get_block(sign.x, sign.y - 1, sign.z)
        assert BLOCKS[floor_bid].solid and floor_bid != BlockId.WOOD_LOG
        for dy in range(4):
            assert world.get_block(sign.x, sign.y + dy, sign.z) == BlockId.AIR

    # 2) 거점 부지 미관통, 고체 노면 +4 AIR 헤드룸, seed=100 3폭 중앙 항로 보트 통과, seed=-99999 지선 건전성
    for seed in (-42, 100, 112, 65535, -99999):
        meta = WorldMeta(
            schema_version=CURRENT_SCHEMA_VERSION,
            slot_id=f"reg_{seed}",
            world_name=f"REG-{seed}",
            seed=seed,
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        sim = SimulationEngine(meta)
        world = sim.world
        plan = world.settlement_plan
        for edge in list(plan.roads) + list(plan.spurs):
            cl = edge.centerline
            for k, (x, y, z) in enumerate(cl):
                assert BLOCKS[world.get_block(x, y, z)].solid
                for dy in range(1, 5):
                    assert world.get_block(x, y + dy, z) == BlockId.AIR
                if 0 < k < len(cl) - 1:
                    for rec in plan.settlements:
                        assert not (
                            abs(x - rec.center_x) <= rec.footprint_radius
                            and abs(z - rec.center_z) <= rec.footprint_radius
                        )
        if seed == 100:
            for span in plan.bridges:
                if len(span.cells) >= 4:
                    mx, _, mz = span.cells[len(span.cells) // 2]
                    for dx, dz in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                        cx_c, cz_c = mx + dx, mz + dz
                        _, nh, _ = world.generator.sample_column(cx_c, cz_c)
                        if nh < SEA_LEVEL and plan.road_cell_kind(cx_c, cz_c) == "bridge":
                            is_pier = any(
                                pr[0] == cx_c and pr[3] == cz_c
                                for b2 in plan.bridges
                                for pr in b2.pier_columns
                            )
                            if not is_pier:
                                assert transport._has_rowboat_clearance(
                                    sim, cx_c, SEA_LEVEL, cz_c, loaded_only=False
                                )

    # 3) 교각 상판 밀착(분리 교각 0건), 부유 WOOD_LOG 교각 0건, 부유 비-교량 도로 0건 (seeds 4242, -1, 0, 3)
    for seed in (4242, -1, 0, 3):
        world = WorldMap(seed)
        plan = world.settlement_plan
        for span in plan.bridges:
            for px, bot_y, top_y, pz in span.pier_columns:
                assert BLOCKS[world.get_block(px, top_y + 1, pz)].solid, (
                    f"seed={seed} detached pier {(px, bot_y, top_y, pz)}"
                )
                assert BLOCKS[world.get_block(px, bot_y - 1, pz)].solid, (
                    f"seed={seed} ungrounded pier bottom {(px, bot_y, top_y, pz)}"
                )
                for py in range(bot_y, top_y + 1):
                    bid = world.get_block(px, py, pz)
                    assert BLOCKS[bid].solid
                    if bid == BlockId.WOOD_LOG:
                        assert BLOCKS[world.get_block(px, py - 1, pz)].solid
        for edge in list(plan.roads) + list(plan.spurs):
            for x, y, z in edge.centerline:
                if plan.road_cell_kind(x, z) == "road":
                    assert BLOCKS[world.get_block(x, y - 1, z)].solid

    # 4) 교차 건조 도로가 교량 상판(BRIDGE_PLANK)을 덮어쓰지 않음 (seed=2)
    world2 = WorldMap(2)
    for span in world2.settlement_plan.bridges:
        for bx, by, bz in span.cells:
            assert world2.get_block(bx, by, bz) == BlockId.BRIDGE_PLANK

    # 5) 성벽·마을 목책 블록은 절대 is_road_step == True 가 되지 않음 (seeds 37, 42, 123)
    for seed in (37, 42, 123):
        plan = WorldGenerator(seed).settlement_plan
        for rec in plan.settlements:
            if rec.kind not in ("city", "village"):
                continue
            r = rec.footprint_radius
            for d in range(-r, r + 1):
                for edx, edz in ((d, -r), (d, r), (-r, d), (r, d)):
                    if abs(edx) <= 1 or abs(edz) <= 1:
                        continue
                    wx, wz = rec.center_x + edx, rec.center_z + edz
                    for y in range(rec.base_y, rec.base_y + 5):
                        assert not plan.is_road_step(wx, y, wz)

    # 6) 여관 지선 도로 접속 고도 일치 (seed=137)
    plan137 = WorldGenerator(137).settlement_plan
    main_y_137: dict[tuple[int, int], int] = {}
    for edge in plan137.roads:
        for x, y, z in edge.centerline:
            main_y_137[(x, z)] = max(main_y_137.get((x, z), -999), y)
    for sp in plan137.spurs:
        if sp.to_id == "road_junction":
            ex, ey, ez = sp.centerline[-1]
            assert main_y_137[(ex, ez)] == ey
