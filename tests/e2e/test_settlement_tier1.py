"""Tier 1 정착지·도로·다리·포탈·상점·여관·안전지대 기능 커버리지 E2E 스위트.

PROJECT.md §5 공개 계약을 기준으로 9개 사용자 요구사항(F1~F8)을 격리 검증한다.
동시 구현 중에도 pytest --collect-only가 0오류로 수집되도록 신규 모듈 및 신규 GameMode 멤버는
테스트·헬퍼 함수 본문 내부에서만 지연 import/참조한다.
"""

from __future__ import annotations

from collections import deque
import dataclasses
import inspect
import math
from pathlib import Path
from typing import Any

import pytest

import voxel_frontier.render  # noqa: F401  # render 패키지 속성 누수 방지
from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import (
    SEA_LEVEL,
    WORLD_HEIGHT,
    BiomeId,
    BlockId,
    DayPhase,
    GameMode,
    Vec3,
)
from voxel_frontier.data.catalog import BIOMES, ENEMIES, ITEMS, RECIPES, tr
from voxel_frontier.game import bosses, lifestyle
from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity
from voxel_frontier.game.simulation import InteractPrompt, SimulationEngine
from voxel_frontier.render import atlas
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.generator import WorldGenerator

from ._ast_helpers import PKG_ROOT
from .conftest import (
    DEFAULT_SEED,
    event_kinds,
    find_events,
    give_items,
    make_sim,
    step_sim,
)
from .test_gfx_phys_tier1 import (
    _all_buttons,
    _make_full_stub_app,
    _make_hud,
    _pos_z,
    active_render_stubs,
)


# ---------------------------------------------------------------------------
# 공통 헬퍼 (모든 신규 v0.7.0 심볼은 본문 내부에서 지연 import)
# ---------------------------------------------------------------------------


def _has_korean(text: str) -> bool:
    return any("\uac00" <= ch <= "\ud7a3" for ch in text)


def _in_spawn_sanctuary(x: float, z: float) -> bool:
    return -8.0 <= x <= 12.0 and -5.0 <= z <= 8.0


def _move_player(sim: SimulationEngine, x: float, y: float, z: float) -> None:
    sim.world.update_loaded_chunks(x, z)
    sim.player.pos = Vec3(float(x), float(y), float(z))
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = True


def _place_near_facility(sim: SimulationEngine, settlement: Any, facility_kind: str) -> Any:
    fac = next(f for f in settlement.facilities if f.kind == facility_kind)
    sim.world.update_loaded_chunks(float(fac.x), float(fac.z))
    if facility_kind == "portal" and settlement.portal_pos is not None:
        px, py, pz = settlement.portal_pos
        _move_player(sim, px + 0.5, float(py), pz + 0.5)
    elif facility_kind == "inn":
        ix, iy, iz = settlement.inn_respawn_pos
        _move_player(sim, ix, iy, iz)
    else:
        _move_player(sim, fac.x + 0.5, float(fac.y), fac.z + 0.5)
    return fac


def _place_near_npc(sim: SimulationEngine, settlement_id: str, roles: tuple[str, ...]) -> Any:
    npc = next(
        n for n in sim.npcs.values()
        if n.settlement_id == settlement_id and n.role in roles
    )
    _move_player(sim, npc.pos.x, npc.pos.y, npc.pos.z)
    return npc


def _find_settlement_by_kind(plan: Any, kind: str) -> Any:
    return next(s for s in plan.settlements if s.kind == kind)


def _find_outside_safe_zone_pos(sim: SimulationEngine) -> tuple[float, float, float]:
    plan = sim.world.settlement_plan
    for wx, wz in ((0, 0), (35, 35), (-35, 35), (50, -50)):
        if not plan.is_in_safe_zone(float(wx), float(wz)):
            sim.world.update_loaded_chunks(float(wx), float(wz))
            sy = float(sim.world.get_surface_y(wx, wz))
            return float(wx) + 0.5, sy + 0.05, float(wz) + 0.5
    raise AssertionError("안전지대 외부 좌표를 찾지 못했습니다.")


def _is_effectively_enabled(node: Any, stop_at: Any) -> bool:
    cur = node
    while cur is not None:
        if not getattr(cur, "enabled", True) or getattr(cur, "destroyed", False):
            return False
        if cur is stop_at:
            break
        cur = getattr(cur, "parent", None)
    return True


def _visible_text_nodes(root: Any) -> list[Any]:
    return [
        child for child in root.iter_descendants()
        if hasattr(child, "text")
        and isinstance(child.text, str)
        and child.text.strip()
        and _is_effectively_enabled(child, root)
    ]


def _live_enabled_buttons(root: Any) -> list[Any]:
    return [
        b for b in _all_buttons(root)
        if not getattr(b, "destroyed", False)
        and _is_effectively_enabled(b, root)
        and callable(getattr(b, "on_click", None))
        and not getattr(b, "disabled", False)
    ]


# ===========================================================================
# F1: 시작 도시 & 다중 링 정착지 배치 (6개)
# ===========================================================================


@pytest.mark.uncached_world
def test_s_t1_f1_plan_deterministic_and_lru_cached() -> None:
    """build_settlement_plan 및 generator/world.settlement_plan이 동일 시드에서 결정적·캐시된다."""
    from voxel_frontier.world.settlements import SettlementPlan, build_settlement_plan

    gen1 = WorldGenerator(DEFAULT_SEED)
    gen2 = WorldGenerator(DEFAULT_SEED)
    world = WorldMap(DEFAULT_SEED)

    p_direct = build_settlement_plan(DEFAULT_SEED, gen1)
    p_gen1 = gen1.settlement_plan
    p_gen2 = gen2.settlement_plan
    p_world = world.settlement_plan

    assert isinstance(p_direct, SettlementPlan)
    assert p_direct.seed == DEFAULT_SEED
    # generator.settlement_plan / world.settlement_plan 동일 시드 LRU 캐시 동일성
    assert p_gen1 is p_gen2
    assert p_world is p_gen1
    # build_settlement_plan 직접 호출 결과와 구조적·결정론적 동등성
    assert p_direct.seed == p_gen1.seed
    assert [
        (s.settlement_id, s.kind, s.center_x, s.center_z, s.base_y, s.name)
        for s in p_direct.settlements
    ] == [
        (s.settlement_id, s.kind, s.center_x, s.center_z, s.base_y, s.name)
        for s in p_gen1.settlements
    ]
    assert [(e.edge_id, e.from_id, e.to_id, len(e.centerline)) for e in p_direct.roads] == [
        (e.edge_id, e.from_id, e.to_id, len(e.centerline)) for e in p_gen1.roads
    ]
    assert [(b.edge_id, b.min_deck_y, len(b.cells)) for b in p_direct.bridges] == [
        (b.edge_id, b.min_deck_y, len(b.cells)) for b in p_gen1.bridges
    ]
    assert len(p_gen1.settlements) == len(p_gen1.settlement_by_id)
    assert len(p_gen1.settlements) >= 8


def test_s_t1_f1_start_city_adjacent_with_approach_road() -> None:
    """시작 도시(start_city)는 스폰 인접 거리 [22, 30]에 배치되며 진입 도로가 스폰 공터로 이어진다."""
    gen = WorldGenerator(DEFAULT_SEED)
    plan = gen.settlement_plan

    assert "start_city" in plan.settlement_by_id
    sc = plan.settlement_by_id["start_city"]
    assert sc.kind == "city"
    assert sc.safe_radius == pytest.approx(18.0)
    assert sc.footprint_radius == 12
    assert _has_korean(sc.name)

    dist_from_spawn = math.hypot(sc.center_x, sc.center_z)
    assert 22.0 <= dist_from_spawn <= 30.0
    assert plan.roads

    # 스폰 성역 박스 밖에서 스폰 방향으로 접근하는 도로 셀이 존재해야 함
    min_road_to_spawn = float("inf")
    for edge in plan.roads:
        for rx, _ry, rz in edge.centerline:
            assert not _in_spawn_sanctuary(float(rx), float(rz)), f"도로가 스폰 성역 침범: {(rx, rz)}"
            d = math.hypot(rx, rz)
            if d < min_road_to_spawn:
                min_road_to_spawn = d
    for rx in range(-16, 17):
        for rz in range(-16, 17):
            if plan.road_cell_kind(rx, rz) in ("road", "bridge"):
                assert not _in_spawn_sanctuary(float(rx), float(rz)), (
                    f"진입 도로가 스폰 성역 침범: {(rx, rz)}"
                )
                d = math.hypot(rx, rz)
                if d < min_road_to_spawn:
                    min_road_to_spawn = d
    assert min_road_to_spawn <= 15.0, f"시작 도시 진입 도로가 스폰에 충분히 가깝지 않음: {min_road_to_spawn}"


def test_s_t1_f1_multi_ring_cities_villages_and_roadside_inns() -> None:
    """도시 >= 2(Ring 0 + Ring 2), 마을 >= 4, 길가 여관 >= 2가 고유 ID·한국어 이름으로 생성된다."""
    plan = WorldGenerator(DEFAULT_SEED).settlement_plan
    cities = [s for s in plan.settlements if s.kind == "city"]
    villages = [s for s in plan.settlements if s.kind == "village"]
    inns = [s for s in plan.settlements if s.kind == "inn"]

    assert len(cities) >= 2
    assert len(villages) >= 4
    assert len(inns) >= 2

    ids = [s.settlement_id for s in plan.settlements]
    assert len(ids) == len(set(ids))

    outer_cities = [c for c in cities if c.settlement_id != "start_city"]
    assert any(math.hypot(c.center_x, c.center_z) >= 150.0 for c in outer_cities)

    for s in plan.settlements:
        assert _has_korean(s.name), f"한국어 이름 누락: {s.settlement_id}"
        assert isinstance(s.biome, BiomeId)
        assert 2 <= s.base_y <= WORLD_HEIGHT - 5
        rx, ry, rz = s.inn_respawn_pos
        assert all(math.isfinite(v) for v in (rx, ry, rz))
        assert 2.0 <= ry <= float(WORLD_HEIGHT - 2)


def test_s_t1_f1_multi_seed_determinism_and_distinct_layouts() -> None:
    """동일 시드는 동일 배치를, 서로 다른 시드는 서로 다른 정착지 배치를 생성한다."""
    plan_a = WorldGenerator(777).settlement_plan
    plan_a2 = WorldGenerator(777).settlement_plan
    plan_b = WorldGenerator(2025).settlement_plan
    plan_c = WorldGenerator(4242).settlement_plan

    sig_a = [(s.settlement_id, s.kind, s.center_x, s.center_z, s.name) for s in plan_a.settlements]
    sig_a2 = [(s.settlement_id, s.kind, s.center_x, s.center_z, s.name) for s in plan_a2.settlements]
    sig_b = [(s.settlement_id, s.kind, s.center_x, s.center_z) for s in plan_b.settlements]
    sig_c = [(s.settlement_id, s.kind, s.center_x, s.center_z) for s in plan_c.settlements]

    assert sig_a == sig_a2
    assert sig_a != sig_b
    assert sig_b != sig_c


def test_s_t1_f1_list_and_nearest_settlement_summaries() -> None:
    """sim.list_settlements()와 sim.nearest_settlement(kind=...)가 정확한 SettlementSummary를 반환한다."""
    from voxel_frontier.game.settlements_runtime import SettlementSummary

    sim = make_sim()
    plan = sim.world.settlement_plan
    summaries = sim.list_settlements()

    assert len(summaries) == len(plan.settlements)
    assert all(isinstance(s, SettlementSummary) for s in summaries)
    by_id = {s.settlement_id: s for s in summaries}
    assert set(by_id) == set(plan.settlement_by_id)

    for rec in plan.settlements:
        sm = by_id[rec.settlement_id]
        assert sm.kind == rec.kind
        assert sm.name == rec.name
        assert sm.safe_radius == pytest.approx(rec.safe_radius)
        assert sm.has_portal == rec.has_portal
        assert sm.has_shop == rec.has_shop
        assert sm.has_inn == rec.has_inn
        assert sm.distance >= 0.0

    nearest_any = sim.nearest_settlement()
    nearest_city = sim.nearest_settlement(kind="city")
    nearest_village = sim.nearest_settlement(kind="village")
    nearest_inn = sim.nearest_settlement(kind="inn")

    assert nearest_any is not None
    assert nearest_city is not None and nearest_city.settlement_id == "start_city"
    assert nearest_village is not None and nearest_village.kind == "village"
    assert nearest_inn is not None and nearest_inn.kind == "inn"


@pytest.mark.uncached_world
def test_s_t1_f1_chunk_overlay_places_blocks_without_delta_bloat() -> None:
    """ChunkOverlay가 정착지 복셀(광장·건물)을 청크 생성 시 배치하고 world_delta를 오염시키지 않는다."""
    world = WorldMap(DEFAULT_SEED)
    sc = world.settlement_plan.settlement_by_id["start_city"]
    world.update_loaded_chunks(float(sc.center_x), float(sc.center_z))

    # 광장 중심 바닥은 고체 블록이고 위 3칸은 공기로 개방되어야 함
    floor_bid = world.get_block(sc.center_x, sc.base_y, sc.center_z)
    assert floor_bid not in (BlockId.AIR, BlockId.WATER)
    for dy in (1, 2, 3):
        assert world.get_block(sc.center_x, sc.base_y + dy, sc.center_z) == BlockId.AIR

    # 정착지 footprint 내에 건축 블록(조약돌/판자/슬레이트/통나무 등)이 실제 배치되어야 함
    arch_blocks = {BlockId.COBBLESTONE, BlockId.PLANKS, BlockId.WOOD_LOG, BlockId.SLATE_STONE, BlockId.BRIDGE_PLANK}
    found_arch = 0
    for dx in range(-sc.footprint_radius, sc.footprint_radius + 1, 2):
        for dz in range(-sc.footprint_radius, sc.footprint_radius + 1, 2):
            for dy in range(0, 5):
                bid = world.get_block(sc.center_x + dx, sc.base_y + dy, sc.center_z + dz)
                if bid in arch_blocks:
                    found_arch += 1
    assert found_arch >= 20, f"시작 도시 건축 복셀 부족: {found_arch}"
    assert world.export_deltas() == {}


# ===========================================================================
# F2: 도시 / 마을 / 길가 여관 계층형 시설 및 NPC (6개)
# ===========================================================================


def test_s_t1_f2_city_has_full_facilities_and_all_npc_roles() -> None:
    """도시는 상점·여관·포탈·공공 제작 스테이션 4종과 모든 역할 NPC를 갖춘다."""
    plan = WorldGenerator(DEFAULT_SEED).settlement_plan
    cities = [s for s in plan.settlements if s.kind == "city"]
    assert len(cities) >= 2

    required_facilities = {"shop", "inn", "portal", "workbench", "furnace", "cooking_pot", "alchemy_bench"}
    required_roles = {"shopkeeper", "innkeeper", "portal_keeper", "guard", "villager"}
    for city in cities:
        assert city.has_shop is True
        assert city.has_inn is True
        assert city.has_portal is True
        assert city.portal_pos is not None
        fac_kinds = {f.kind for f in city.facilities}
        npc_roles = {n.role for n in city.npcs}
        assert required_facilities.issubset(fac_kinds), f"{city.settlement_id} 시설 누락: {required_facilities - fac_kinds}"
        assert required_roles.issubset(npc_roles), f"{city.settlement_id} NPC 누락: {required_roles - npc_roles}"


def test_s_t1_f2_village_has_inn_and_portal_but_no_shop() -> None:
    """마을은 집·여관·포탈을 갖추되 상점과 상점주인 NPC가 없다."""
    plan = WorldGenerator(DEFAULT_SEED).settlement_plan
    villages = [s for s in plan.settlements if s.kind == "village"]
    assert len(villages) >= 4

    for village in villages:
        assert village.has_shop is False
        assert village.has_inn is True
        assert village.has_portal is True
        assert village.portal_pos is not None
        fac_kinds = {f.kind for f in village.facilities}
        npc_roles = {n.role for n in village.npcs}
        assert "shop" not in fac_kinds
        assert "shopkeeper" not in npc_roles
        assert {"inn", "portal"}.issubset(fac_kinds)
        assert {"innkeeper", "villager"}.issubset(npc_roles)


def test_s_t1_f2_roadside_inn_has_only_inn_near_road_no_portal_or_shop() -> None:
    """길가 여관은 여관 시설과 여관주인만 갖추고 포탈·상점이 없으며 도로에서 12블록 이내다."""
    plan = WorldGenerator(DEFAULT_SEED).settlement_plan
    inns = [s for s in plan.settlements if s.kind == "inn"]
    assert len(inns) >= 2

    road_points = [
        (rx, rz)
        for edge in plan.roads
        for (rx, _ry, rz) in edge.centerline
    ]
    assert road_points

    for inn in inns:
        assert inn.has_shop is False
        assert inn.has_inn is True
        assert inn.has_portal is False
        assert inn.portal_pos is None
        fac_kinds = {f.kind for f in inn.facilities}
        npc_roles = {n.role for n in inn.npcs}
        assert "shop" not in fac_kinds
        assert "portal" not in fac_kinds
        assert "inn" in fac_kinds
        assert "innkeeper" in npc_roles
        min_d = min(math.hypot(inn.center_x - rx, inn.center_z - rz) for rx, rz in road_points)
        assert min_d <= 12.0, f"{inn.settlement_id}가 도로에서 너무 멀음: {min_d}"


def test_s_t1_f2_city_public_stations_enable_crafting_without_structures() -> None:
    """도시 공공 제작 스테이션은 sim.structures를 오염시키지 않고 near_station/제작을 활성화한다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    station_types = {"workbench", "furnace", "cooking_pot", "alchemy_bench"}
    initial_structs = set(sim.structures)
    assert not any(st.structure_type in station_types for st in sim.structures.values())

    for stype in ("workbench", "furnace", "cooking_pot", "alchemy_bench"):
        _place_near_facility(sim, sc, stype)
        assert sim.near_station(stype) is True, f"도시 공공 {stype} 인식 실패"
        assert stype in sim.near_stations()

    # 도시 화로에서 제련 실행
    _place_near_facility(sim, sc, "furnace")
    give_items(sim, {"copper_ore": 1, "coal": 1})
    res_smelt = sim.craft_item("smelt_copper", 1)
    assert res_smelt.ok is True
    assert sim.inventory.count_item("copper_ingot") >= 1

    # 도시 조리솥에서 요리 실행
    _place_near_facility(sim, sc, "cooking_pot")
    give_items(sim, {"raw_meat": 1})
    res_cook = sim.craft_item("cook_meat", 1)
    assert res_cook.ok is True
    assert sim.inventory.count_item("cooked_meat") >= 1

    assert set(sim.structures) == initial_structs
    assert not any(st.structure_type in station_types for st in sim.structures.values())


def test_s_t1_f2_npcs_hydrated_matching_plan_blueprints() -> None:
    """sim.npcs가 SettlementPlan의 모든 NpcBlueprint와 1:1로 하이드레이션된다."""
    from voxel_frontier.game.entities import NpcEntity

    sim = make_sim()
    plan = sim.world.settlement_plan
    expected_bps = {
        bp.npc_id: bp
        for s in plan.settlements
        for bp in s.npcs
    }
    assert len(expected_bps) >= 10
    assert set(sim.npcs) == set(expected_bps)

    for npc_id, bp in expected_bps.items():
        ent = sim.npcs[npc_id]
        assert isinstance(ent, NpcEntity)
        assert ent.settlement_id == bp.settlement_id
        assert ent.role == bp.role
        assert ent.name_key == bp.name_key
        assert ent.name_key.startswith("label.npc_")
        assert ent.facility_kind == bp.facility_kind
        assert math.isfinite(ent.pos.x) and math.isfinite(ent.pos.y) and math.isfinite(ent.pos.z)


def test_s_t1_f2_nearest_interactable_and_interact_modes_and_npc_greeting() -> None:
    """상점·여관·포탈·NPC 상호작용 시 4필드 InteractPrompt 반환 및 모드 전환/인사 토스트가 동작한다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]

    expected_modes = (
        ("shop", GameMode.SHOP),
        ("inn", GameMode.INN),
        ("portal", GameMode.PORTAL),
    )
    for fac_kind, target_mode in expected_modes:
        sim.mode = GameMode.PLAYING
        sim.active_settlement_id = None
        _place_near_facility(sim, sc, fac_kind)
        prompt = sim.nearest_interactable()
        assert isinstance(prompt, InteractPrompt)
        assert tuple(f.name for f in dataclasses.fields(InteractPrompt)) == (
            "target_kind", "label", "action_key", "station_tab"
        )
        assert prompt.target_kind == fac_kind
        assert _has_korean(prompt.label)

        res, _evs = sim.interact_nearest()
        assert res.ok is True
        assert sim.mode == target_mode
        assert sim.active_settlement_id == "start_city"

    # 일반 NPC(주민/경비병) 상호작용 -> 한국어 인사 토스트
    sim.mode = GameMode.PLAYING
    sim.active_settlement_id = None
    _place_near_npc(sim, "start_city", ("villager", "guard"))
    prompt_npc = sim.nearest_interactable()
    assert prompt_npc is not None
    assert prompt_npc.target_kind in ("npc", "shop", "inn", "portal")
    # 시설이 겹치지 않는 순수 주민/경비 NPC를 찾아 인사 토스트 검증
    pure_npcs = [
        n for n in sim.npcs.values()
        if n.facility_kind == "" and n.role in ("villager", "guard")
    ]
    assert pure_npcs
    greeted = False
    for npc in pure_npcs:
        sim.mode = GameMode.PLAYING
        _move_player(sim, npc.pos.x, npc.pos.y, npc.pos.z)
        pr = sim.nearest_interactable()
        if pr is not None and pr.target_kind == "npc":
            res_n, evs_n = sim.interact_nearest()
            assert res_n.ok is True
            assert sim.mode == GameMode.PLAYING
            toasts = find_events(evs_n, EventKind.TOAST.value)
            assert toasts and _has_korean(str(toasts[0].payload.get("text", "")))
            greeted = True
            break
    assert greeted, "순수 주민/경비 NPC와 대화해 인사 토스트를 확인할 수 없었습니다."


# ===========================================================================
# F3: 도로망 & 아치형 다리 (6개)
# ===========================================================================


def test_s_t1_f3_road_graph_connects_all_cities_and_villages() -> None:
    """plan.roads 그래프가 start_city에서 모든 도시·마을까지 연결되어 있다."""
    plan = WorldGenerator(DEFAULT_SEED).settlement_plan
    assert len(plan.roads) >= 5

    adj: dict[str, set[str]] = {}
    for edge in plan.roads:
        adj.setdefault(edge.from_id, set()).add(edge.to_id)
        adj.setdefault(edge.to_id, set()).add(edge.from_id)

    visited: set[str] = set()
    q: deque[str] = deque(["start_city"])
    while q:
        cur = q.popleft()
        if cur in visited:
            continue
        visited.add(cur)
        for nxt in adj.get(cur, ()):
            if nxt not in visited:
                q.append(nxt)

    town_ids = {s.settlement_id for s in plan.settlements if s.kind in ("city", "village")}
    assert town_ids.issubset(visited), f"도로로 미연결된 정착지: {town_ids - visited}"


def test_s_t1_f3_start_city_approach_road_reaches_spawn_clearing_safely() -> None:
    """시작 도시 진입 도로가 스폰 공터 인접까지 뻗되 스폰 성역(x∈[-8,12], z∈[-5,8])을 침범하지 않는다."""
    plan = WorldGenerator(DEFAULT_SEED).settlement_plan
    sc = plan.settlement_by_id["start_city"]
    all_cells = [cell for edge in plan.roads for cell in edge.centerline]
    assert all_cells

    near_spawn: set[tuple[int, int]] = set()
    for rx, _ry, rz in all_cells:
        assert not _in_spawn_sanctuary(float(rx), float(rz)), f"도로가 스폰 성역 침범: {(rx, rz)}"
        if math.hypot(rx, rz) <= 15.0:
            near_spawn.add((rx, rz))

    for rx in range(-16, 17):
        for rz in range(-16, 17):
            if plan.road_cell_kind(rx, rz) in ("road", "bridge"):
                assert not _in_spawn_sanctuary(float(rx), float(rz)), (
                    f"진입 도로가 스폰 성역 침범: {(rx, rz)}"
                )
                if math.hypot(rx, rz) <= 15.0:
                    near_spawn.add((rx, rz))

    assert near_spawn, "스폰 근처(<=15m)까지 이어지는 시작 도시 진입 도로가 없습니다."

    # 스폰 인접 진입 도로 셀이 시작 도시 외곽까지 연속 포장 도로로 연결되어야 함
    q: deque[tuple[int, int]] = deque(near_spawn)
    seen: set[tuple[int, int]] = set(near_spawn)
    reached_start_city = False
    while q:
        cx, cz = q.popleft()
        if math.hypot(cx - sc.center_x, cz - sc.center_z) <= sc.footprint_radius + 3:
            reached_start_city = True
            break
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if dx == 0 and dz == 0:
                    continue
                nx, nz = cx + dx, cz + dz
                if (nx, nz) in seen or abs(nx) > 45 or abs(nz) > 45:
                    continue
                if plan.road_cell_kind(nx, nz) in ("road", "bridge"):
                    seen.add((nx, nz))
                    q.append((nx, nz))
    assert reached_start_city, "스폰 인접 진입 도로가 시작 도시 외곽과 연결되지 않았습니다."


def test_s_t1_f3_road_cell_kind_paving_and_headroom_in_chunks() -> None:
    """도로 중심선은 road_cell_kind()가 'road'/'bridge'를 반환하고 +4칸 AIR 머리공간을 확보한다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    assert plan.road_cell_kind(0, 0) is None

    # 시작 도시와 연결된 도로 샘플링 검증
    start_edges = [e for e in plan.roads if "start_city" in (e.from_id, e.to_id) and len(e.centerline) >= 5]
    assert start_edges
    edge = start_edges[0]
    sample_cells = edge.centerline[:: max(1, len(edge.centerline) // 8)][:8]

    for rx, ry, rz in sample_cells:
        kind = plan.road_cell_kind(rx, rz)
        assert kind in ("road", "bridge"), f"도로 셀 종류 오류 {(rx, rz)}: {kind}"
        sim.world.update_loaded_chunks(float(rx), float(rz))
        deck_bid = sim.world.get_block(rx, ry, rz)
        assert deck_bid not in (BlockId.AIR, BlockId.WATER), f"도로 바닥 미배치 {(rx, ry, rz)}: {deck_bid}"
        for dy in (1, 2, 3, 4):
            if ry + dy < WORLD_HEIGHT:
                above = sim.world.get_block(rx, ry + dy, rz)
                assert above == BlockId.AIR, f"도로 머리공간 막힘 {(rx, ry + dy, rz)}: {above}"


def test_s_t1_f3_road_step_query_enables_smooth_auto_step_up() -> None:
    """경사 도로의 1블록 단차에서 is_road_step()과 _stairs_step_query()가 자동 등반을 허용한다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    assert not any(st.structure_type == "wood_stairs" for st in sim.structures.values())

    step_cell: tuple[int, int, int] | None = None
    for edge in plan.roads:
        pts = edge.centerline
        for i in range(1, len(pts)):
            if abs(pts[i][1] - pts[i - 1][1]) == 1:
                hi = pts[i] if pts[i][1] > pts[i - 1][1] else pts[i - 1]
                step_cell = hi
                break
        if step_cell is not None:
            break

    assert step_cell is not None, "경사 단차가 있는 도로 셀을 찾지 못했습니다."
    sx, sy, sz = step_cell
    assert plan.is_road_step(sx, sy, sz) is True
    step_q = sim._stairs_step_query()
    assert step_q is not None
    assert step_q(sx, sy, sz) is True


def test_s_t1_f3_bridges_span_water_with_deck_and_grounded_piers() -> None:
    """다리는 BRIDGE_PLANK 상판(min_deck_y >= SEA_LEVEL+2)과 하상에 닿은 교각을 가진다."""
    found_bridges = 0
    for seed in (DEFAULT_SEED, 1, 2, 3, 7, 13, 42, 99):
        world = WorldMap(seed)
        plan = world.settlement_plan
        for br in plan.bridges:
            found_bridges += 1
            assert br.cells
            assert br.min_deck_y >= SEA_LEVEL + 2
            if len(br.cells) >= 4:
                max_y = max(y for _x, y, _z in br.cells)
                assert max_y >= SEA_LEVEL + 3, f"시드 {seed} 아치 다리 높이 부족: {max_y}"

            for bx, by, bz in br.cells:
                assert plan.road_cell_kind(bx, bz) == "bridge"
                world.update_loaded_chunks(float(bx), float(bz))
                assert world.get_block(bx, by, bz) == BlockId.BRIDGE_PLANK

            for px, bot_y, top_y, pz in br.pier_columns:
                assert 1 <= bot_y <= top_y < WORLD_HEIGHT
                world.update_loaded_chunks(float(px), float(pz))
                # 교각 바닥 또는 바로 아래가 고체 하상에 접지되어야 함
                assert (
                    world.is_solid(px, bot_y, pz)
                    and world.is_solid(px, max(0, bot_y - 1), pz)
                ), f"부유 교각 검출: {(px, bot_y, top_y, pz)}"
        if found_bridges >= 2:
            break

    assert found_bridges >= 1, "테스트 시드 집합에서 다리 구간을 찾지 못했습니다."


def test_s_t1_f3_roadside_inns_positioned_along_long_road_edges() -> None:
    """길가 여관은 장거리 도로변에 위치하며 도시/마을과 충분한 거리(>= 45)를 둔다."""
    plan = WorldGenerator(DEFAULT_SEED).settlement_plan
    inns = [s for s in plan.settlements if s.kind == "inn"]
    towns = [s for s in plan.settlements if s.kind in ("city", "village")]
    assert len(inns) >= 2
    assert any(len(edge.centerline) >= 60 for edge in plan.roads)

    for inn in inns:
        for town in towns:
            d = math.hypot(inn.center_x - town.center_x, inn.center_z - town.center_z)
            assert d >= 45.0, f"{inn.settlement_id}가 {town.settlement_id}에 너무 가까움: {d}"


# ===========================================================================
# F4: 도시↔마을 포탈 이동 시스템 (6개)
# ===========================================================================


def test_s_t1_f4_list_portals_includes_all_cities_villages_excludes_inns() -> None:
    """list_portals()는 모든 도시·마을을 포함하고 길가 여관은 엄격히 제외한다."""
    from voxel_frontier.game.settlements_runtime import PortalInfo

    sim = make_sim()
    plan = sim.world.settlement_plan
    portals = sim.list_portals()

    expected_ids = {s.settlement_id for s in plan.settlements if s.kind in ("city", "village")}
    inn_ids = {s.settlement_id for s in plan.settlements if s.kind == "inn"}
    portal_ids = {p.settlement_id for p in portals}

    assert len(portals) >= 6
    assert all(isinstance(p, PortalInfo) for p in portals)
    assert portal_ids == expected_ids
    assert portal_ids.isdisjoint(inn_ids)
    for p in portals:
        assert p.kind in ("city", "village")
        assert _has_korean(p.name)
        assert isinstance(p.biome, BiomeId)
        assert math.isfinite(p.distance) and p.distance >= 0.0


def test_s_t1_f4_portals_separate_from_waypoint_obelisks_and_wayfarer() -> None:
    """정착지 포탈은 waypoint_obelisk와 완전 분리되어 list_waypoints()와 wayfarer 마일스톤을 건드리지 않는다."""
    sim = make_sim()
    assert len(sim.list_portals()) >= 6
    assert sim.list_waypoints() == []
    assert not any(st.structure_type == "waypoint_obelisk" for st in sim.structures.values())

    ms = {m.milestone_id: m for m in sim.milestone_progress()}
    assert ms["wayfarer"].completed is False


def test_s_t1_f4_teleport_city_to_village_and_back_free_with_chunks_and_event() -> None:
    """도시→마을→도시 포탈 왕복이 무료(0G)이며 청크 선로딩과 TELEPORT 이벤트를 보장한다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    village = _find_settlement_by_kind(plan, "village")

    _place_near_facility(sim, sc, "portal")
    gold_before = sim.player.gold

    res1, evs1 = sim.teleport_to_portal(village.settlement_id)
    assert res1.ok is True
    assert sim.player.gold == gold_before
    assert EventKind.TELEPORT.value in event_kinds(evs1)
    assert sim.world.is_chunk_loaded_at(sim.player.pos.x, sim.player.pos.z)
    assert village.portal_pos is not None
    vx, _vy, vz = village.portal_pos
    assert math.hypot(sim.player.pos.x - (vx + 0.5), sim.player.pos.z - (vz + 0.5)) <= 4.0

    # 1.5초 쿨다운 경과 후 마을에서 시작 도시로 복귀
    step_sim(sim, 1.6)
    _place_near_facility(sim, village, "portal")
    res2, evs2 = sim.teleport_to_portal("start_city")
    assert res2.ok is True
    assert sim.player.gold == gold_before
    assert EventKind.TELEPORT.value in event_kinds(evs2)
    assert sim.safe_zone_at().settlement_id == "start_city"


def test_s_t1_f4_portal_travel_updates_discovery_and_is_current() -> None:
    """포탈 이동 시 목적지가 discovered_settlements에 추가되고 is_current 플래그가 갱신된다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    village = _find_settlement_by_kind(plan, "village")

    assert "start_city" in sim.player.discovered_settlements
    _place_near_facility(sim, sc, "portal")

    before_map = {p.settlement_id: p for p in sim.list_portals()}
    assert before_map["start_city"].is_current is True
    assert before_map[village.settlement_id].is_current is False

    res, _evs = sim.teleport_to_portal(village.settlement_id)
    assert res.ok is True
    assert village.settlement_id in sim.player.discovered_settlements

    after_map = {p.settlement_id: p for p in sim.list_portals()}
    assert after_map[village.settlement_id].discovered is True
    assert after_map[village.settlement_id].is_current is True
    assert after_map["start_city"].is_current is False


def test_s_t1_f4_game_mode_portal_and_portal_interaction_sets_active_settlement() -> None:
    """GameMode.PORTAL 계약과 포탈 상호작용 시 active_settlement_id 설정을 검증한다."""
    assert GameMode.PORTAL.value == "portal"
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "portal")

    res, _evs = sim.interact_nearest()
    assert res.ok is True
    assert sim.mode == GameMode.PORTAL
    assert sim.active_settlement_id == "start_city"


def test_s_t1_f4_portal_teleport_auto_dismounts_ridden_vehicle() -> None:
    """탈것 탑승 상태에서 포탈 이동 시 자동 하차 후 안전하게 목적지로 이동한다."""
    from voxel_frontier.game.entities import VehicleEntity

    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    village = _find_settlement_by_kind(plan, "village")

    _place_near_facility(sim, sc, "portal")
    veh = VehicleEntity(
        vehicle_id="veh_portal_test",
        kind="minecart",
        pos=sim.player.pos.copy(),
        yaw=0.0,
    )
    sim.vehicles[veh.vehicle_id] = veh
    sim.player.riding_vehicle_id = veh.vehicle_id

    res, _evs = sim.teleport_to_portal(village.settlement_id)
    assert res.ok is True
    assert sim.player.riding_vehicle_id is None
    assert sim.safe_zone_at().settlement_id == village.settlement_id


# ===========================================================================
# F5: 상점 매매 경제 & PlayerState.gold (6개)
# ===========================================================================


def test_s_t1_f5_initial_gold_game_mode_shop_and_catalog_structure() -> None:
    """신규 월드 초기 골드 50G, ITEMS 비포함, GameMode.SHOP, 카탈로그 22종(재료15+소비7)을 검증한다."""
    from voxel_frontier.game.economy import ShopEntry

    sim = make_sim()
    assert sim.player.gold == 50
    assert "gold" not in ITEMS
    assert GameMode.SHOP.value == "shop"

    catalog = sim.shop_catalog()
    assert len(catalog) == 22
    assert all(isinstance(e, ShopEntry) for e in catalog)
    mats = [e for e in catalog if e.category == "material"]
    cons = [e for e in catalog if e.category == "consumable"]
    assert len(mats) == 15
    assert len(cons) == 7
    for entry in catalog:
        assert entry.item_id in ITEMS
        assert entry.buy_price > entry.sell_price > 0


def test_s_t1_f5_shop_buy_deducts_gold_adds_items_and_emits_pickup() -> None:
    """도시 상점 구매 시 골드 차감, 정확한 수량 지급, PICKUP 이벤트 발행이 이뤄진다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "shop")

    entry = min(sim.shop_catalog(), key=lambda e: e.buy_price)
    sim.player.gold = entry.buy_price * 5
    before_qty = sim.inventory.count_item(entry.item_id)

    res, evs = sim.shop_buy(entry.item_id, 2)
    assert res.ok is True
    assert sim.player.gold == entry.buy_price * 3
    assert sim.inventory.count_item(entry.item_id) == before_qty + 2
    assert EventKind.PICKUP.value in event_kinds(evs)


def test_s_t1_f5_shop_sell_removes_items_and_adds_gold_for_raw_and_crafted() -> None:
    """도시 상점에서 채집 재료와 플레이어 생산품 모두 판매 가능하며 정확한 골드가 지급된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "shop")

    give_items(sim, {"wood_log": 4, "iron_ingot": 2})
    start_gold = sim.player.gold

    raw_price = sim.shop_sell_price("wood_log")
    crafted_price = sim.shop_sell_price("iron_ingot")
    assert raw_price > 0 and crafted_price > 0

    res1, _ = sim.shop_sell("wood_log", 3)
    assert res1.ok is True
    assert sim.inventory.count_item("wood_log") == 1
    assert sim.player.gold == start_gold + raw_price * 3

    res2, _ = sim.shop_sell("iron_ingot", 2)
    assert res2.ok is True
    assert sim.inventory.count_item("iron_ingot") == 0
    assert sim.player.gold == start_gold + raw_price * 3 + crafted_price * 2


def test_s_t1_f5_crafted_goods_command_higher_sell_value_than_raw_inputs() -> None:
    """플레이어가 생산·가공한 아이템의 판매가가 원재료 단순 판매가 합계보다 높아야 한다."""
    sim = make_sim()
    recipe_by_output = {r.output_item: r for r in RECIPES}
    sample_outputs = (
        "copper_ingot",
        "iron_ingot",
        "cooked_meat",
        "cooked_fish",
        "bread",
        "hearty_stew",
        "hp_potion",
        "iron_sword",
    )
    for out_id in sample_outputs:
        recipe = recipe_by_output[out_id]
        out_val = sim.shop_sell_price(out_id) * recipe.output_qty
        in_val = sum(sim.shop_sell_price(ing) * qty for ing, qty in recipe.ingredients)
        assert out_val > in_val, f"생산품 부가가치 부족({out_id}): out={out_val} <= in={in_val}"


def test_s_t1_f5_sell_price_covers_73_sellable_items_and_zero_for_protected_and_unknown() -> None:
    """79개 ITEMS 중 73개는 판매가 > 0, 트로피/페데스탈 6개와 미지 아이템은 0을 반환한다."""
    sim = make_sim()
    protected = {
        "forest_trophy", "mountain_trophy", "crystal_trophy",
        "forest_pedestal", "mountain_pedestal", "crystal_pedestal",
    }
    sellable_count = 0
    for iid in ITEMS:
        p = sim.shop_sell_price(iid)
        if iid in protected:
            assert p == 0, f"보호 아이템 판매가 0 위반: {iid} -> {p}"
        else:
            assert p > 0, f"판매 가능 아이템 가격 누락: {iid}"
            sellable_count += 1
    assert sellable_count == 374
    assert sim.shop_sell_price("unknown_item_xyz") == 0
    assert sim.shop_sell_price("") == 0


def test_s_t1_f5_gold_never_dropped_on_player_death() -> None:
    """플레이어 사망 시 골드는 묘비에 드롭되지 않고 부활 후에도 100% 보존된다."""
    sim = make_sim()
    wx, wy, wz = _find_outside_safe_zone_pos(sim)
    _move_player(sim, wx, wy, wz)
    step_sim(sim, 0.05)
    _move_player(sim, wx, wy, wz)
    assert sim.mode == GameMode.PLAYING and sim.player.hp > 0.0
    sim.player.gold = 777
    give_items(sim, {"cobblestone": 10})

    evs: list[Any] = []
    sim.player.hit_inv_timer = 0.0
    sim.player.dash_inv_timer = 0.0
    bosses.damage_player(sim, 9999.0, evs)
    step_sim(sim, 0.05)
    assert sim.mode == GameMode.DEAD
    assert sim.player.gold == 777
    assert len(sim.gravestones) >= 1
    for grave in sim.gravestones:
        assert all(st.item_id != "gold" for st in grave.items)

    res = sim.respawn_player()
    assert res.ok is True
    assert sim.mode == GameMode.PLAYING
    assert sim.player.gold == 777


# ===========================================================================
# F6: 여관 휴식·회복·부활 지점 바인딩·아침 스킵 (6개)
# ===========================================================================


def test_s_t1_f6_game_mode_inn_and_interact_opens_inn_modal() -> None:
    """GameMode.INN 계약 및 여관 상호작용 시 모드 전환과 active_settlement_id 설정을 검증한다."""
    assert GameMode.INN.value == "inn"
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "inn")

    res, _evs = sim.interact_nearest()
    assert res.ok is True
    assert sim.mode == GameMode.INN
    assert sim.active_settlement_id == "start_city"


def test_s_t1_f6_rest_at_inn_free_full_recovery_across_all_three_tiers() -> None:
    """도시·마을·길가 여관 모두에서 rest_at_inn()은 무료(0G)로 HP·스태미나·배고픔을 100% 회복한다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    targets = (
        plan.settlement_by_id["start_city"],
        _find_settlement_by_kind(plan, "village"),
        _find_settlement_by_kind(plan, "inn"),
    )
    for st in targets:
        _place_near_facility(sim, st, "inn")
        sim.player.hp = 18.0
        sim.player.stamina = 12.0
        sim.player.hunger = 15.0
        gold_before = sim.player.gold

        res, _evs = sim.rest_at_inn()
        assert res.ok is True, f"{st.settlement_id} 여관 휴식 실패: {res.reason}"
        assert sim.player.gold == gold_before
        assert sim.player.hp == pytest.approx(sim.effective_max_hp())
        assert sim.player.stamina == pytest.approx(sim.player.max_stamina)
        assert sim.player.hunger == pytest.approx(sim.player.max_hunger)


def test_s_t1_f6_rest_at_inn_binds_respawn_anchor_used_on_respawn() -> None:
    """여관 휴식 시 부활 앵커가 해당 여관 inn_respawn_pos로 바인딩되어 사망 후 그곳에 부활한다."""
    sim = make_sim()
    inn = _find_settlement_by_kind(sim.world.settlement_plan, "inn")
    _place_near_facility(sim, inn, "inn")

    res, _ = sim.rest_at_inn()
    assert res.ok is True
    ix, iy, iz = inn.inn_respawn_pos
    assert sim.player.respawn_anchor.x == pytest.approx(ix, abs=1.5)
    assert sim.player.respawn_anchor.z == pytest.approx(iz, abs=1.5)

    # 안전지대 외부에서 사망 후 부활
    wx, wy, wz = _find_outside_safe_zone_pos(sim)
    _move_player(sim, wx, wy, wz)
    step_sim(sim, 0.05)
    _move_player(sim, wx, wy, wz)
    assert sim.mode == GameMode.PLAYING and sim.player.hp > 0.0
    evs: list[Any] = []
    sim.player.hit_inv_timer = 0.0
    sim.player.dash_inv_timer = 0.0
    bosses.damage_player(sim, 9999.0, evs)
    step_sim(sim, 0.05)
    assert sim.mode == GameMode.DEAD

    resp = sim.respawn_player()
    assert resp.ok is True
    assert math.hypot(sim.player.pos.x - ix, sim.player.pos.z - iz) <= 2.5


def test_s_t1_f6_rest_at_inn_advance_to_morning_during_dusk_and_night() -> None:
    """황혼/밤에 rest_at_inn(advance_to_morning=True) 호출 시 아침(DAY)으로 전환되고 day_number가 증가한다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "inn")

    # NIGHT -> 다음날 DAY
    sim.clock.day_number = 1
    sim.clock.time_of_day = 0.72
    assert sim.clock.phase == DayPhase.NIGHT
    res1, _ = sim.rest_at_inn(advance_to_morning=True)
    assert res1.ok is True
    assert sim.clock.phase == DayPhase.DAY
    assert sim.clock.day_number == 2

    # DUSK -> 다음날 DAY
    sim.clock.time_of_day = 0.60
    assert sim.clock.phase == DayPhase.DUSK
    res2, _ = sim.rest_at_inn(advance_to_morning=True)
    assert res2.ok is True
    assert sim.clock.phase == DayPhase.DAY
    assert sim.clock.day_number == 3


def test_s_t1_f6_rest_at_inn_morning_clears_non_boss_raiders() -> None:
    """밤 습격자가 활성 상태일 때 여관에서 아침까지 취침하면 비보스 습격자를 정리하고 raids_survived를 올리지 않는다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "inn")

    sim.clock.time_of_day = 0.75
    sim.clock.raid_active = True
    sim.clock.raid_spawned_today = True
    sim.monsters.append(
        MonsterEntity(
            entity_id="raider_sleep_test",
            enemy_id="goblin",
            pos=Vec3(0.5, 17.5, 0.5),
            hp=48.0,
            max_hp=48.0,
            is_raider=True,
        )
    )
    raids_before = sim.player.raids_survived

    res, _ = sim.rest_at_inn(advance_to_morning=True)
    assert res.ok is True
    assert not any(m.is_raider for m in sim.monsters)
    assert sim.player.raids_survived == raids_before


def test_s_t1_f6_safe_zone_passive_hearth_regen_and_starvation_clamp() -> None:
    """안전지대 내부에서는 야외 기본 회복을 초과하는 화로 패시브 회복이 적용되며 기아 HP 감소가 차단된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]

    # 1a. 안전지대 외부 동일 조건 기본 회복량 측정
    wx, wy, wz = _find_outside_safe_zone_pos(sim)
    _move_player(sim, wx, wy, wz)
    assert sim.is_in_safe_zone() is False
    assert sim.near_station("campfire") is False
    sim.player.hp = 55.0
    sim.player.hunger = 80.0
    sim.player.out_of_combat_timer = 10.0
    evs: list[Any] = []
    for _ in range(40):
        lifestyle.update_survival(sim, 0.05, evs)
    hp_wild = sim.player.hp

    # 1b. 안전지대 내부 동일 조건(모닥불 구조물 없음) 회복량이 야외 기본 회복을 명확히 상회
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
    assert sim.is_in_safe_zone() is True
    assert sim.near_station("campfire") is False
    sim.player.hp = 55.0
    sim.player.hunger = 80.0
    sim.player.out_of_combat_timer = 10.0
    for _ in range(40):
        lifestyle.update_survival(sim, 0.05, evs)
    hp_safe = sim.player.hp
    assert hp_safe > hp_wild > 55.0, f"안전지대 추가 회복 미적용: hp_safe={hp_safe} <= hp_wild={hp_wild}"

    # 2. 기아(hunger=0)에서도 안전지대 내부에서는 HP가 줄지 않음
    sim.player.hunger = 0.0
    hp_before_starve = 40.0
    sim.player.hp = hp_before_starve
    for _ in range(40):
        lifestyle.update_survival(sim, 0.05, evs)
    assert sim.player.hp >= hp_before_starve


# ===========================================================================
# F7: 안전지대 — 스폰·침입·전투·파괴 차단 (6개)
# ===========================================================================


def test_s_t1_f7_safe_zone_queries_inside_and_outside_settlements() -> None:
    """safe_zone_at / is_in_safe_zone / current_settlement이 정착지 안팎을 정확히 판별한다."""
    sim = make_sim()
    plan = sim.world.settlement_plan

    # 스폰 (0, 0)은 안전지대 밖
    assert sim.safe_zone_at(0.0, 0.0) is None
    assert sim.is_in_safe_zone(0.0, 0.0) is False

    for st in (
        plan.settlement_by_id["start_city"],
        _find_settlement_by_kind(plan, "village"),
        _find_settlement_by_kind(plan, "inn"),
    ):
        _move_player(sim, st.center_x + 0.5, float(st.base_y + 1), st.center_z + 0.5)
        assert sim.is_in_safe_zone() is True
        cur = sim.current_settlement()
        assert cur is not None and cur.settlement_id == st.settlement_id
        assert sim.safe_zone_at() is cur

    wx, wy, wz = _find_outside_safe_zone_pos(sim)
    _move_player(sim, wx, wy, wz)
    assert sim.is_in_safe_zone() is False
    assert sim.current_settlement() is None


def test_s_t1_f7_spawning_never_places_monsters_inside_safe_zones() -> None:
    """초기 스폰, 환경 스폰, 직접 spawn_monster 모두 안전지대 안에 몬스터를 생성하지 않는다."""
    sim = make_sim()
    plan = sim.world.settlement_plan

    # 초기 시드된 모든 몹이 안전지대 밖이어야 함
    for mob in sim.monsters:
        assert not plan.is_in_safe_zone(mob.pos.x, mob.pos.z), f"초기 몹이 안전지대에 생성됨: {mob}"

    # 직접 안전지대 중심에 스폰 시도 -> None 반환
    for st in (
        plan.settlement_by_id["start_city"],
        _find_settlement_by_kind(plan, "village"),
        _find_settlement_by_kind(plan, "inn"),
    ):
        res_mob = bosses.spawn_monster(sim, "slime", st.center_x, st.center_z, False)
        assert res_mob is None, f"{st.settlement_id} 안전지대 내 스폰이 허용됨"

    # 플레이어가 시작 도시 중심에 있을 때 환경 스폰을 여러 번 실행해도 안전지대 내부 몹 0
    sc = plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
    for _ in range(30):
        bosses.update_ambient_spawns(sim, 0.5)
    for mob in sim.monsters:
        assert not plan.is_in_safe_zone(mob.pos.x, mob.pos.z)


def test_s_t1_f7_monster_drops_aggro_and_is_repelled_from_safe_zone() -> None:
    """안전지대 내부로 강제 배치된 몬스터는 즉시 외곽(safe_radius + half_w + 0.5)으로 퇴출된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)

    sim.monsters.clear()
    intruder = MonsterEntity(
        entity_id="intruder_1",
        enemy_id="wolf",
        pos=Vec3(sc.center_x + 3.0, float(sc.base_y + 1), sc.center_z + 2.0),
        hp=42.0,
        max_hp=42.0,
    )
    sim.monsters.append(intruder)

    evs: list[Any] = []
    bosses.update_monsters(sim, 0.05, evs)
    dist = math.hypot(intruder.pos.x - sc.center_x, intruder.pos.z - sc.center_z)
    edef = ENEMIES["wolf"]
    half_w = min(0.95, max(0.36, edef.size[0] * 0.36))
    assert dist >= sc.safe_radius + half_w, f"안전지대 퇴출 거리 부족: {dist} < {sc.safe_radius + half_w}"


def test_s_t1_f7_player_attacks_and_offensive_skills_blocked_in_safe_zone() -> None:
    """안전지대 내부에서는 플레이어 공격과 공격형 스킬(whirlwind/ground_slam)이 차단된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)

    evs_atk: list[Any] = []
    bosses.perform_attack(sim, False, evs_atk)
    assert EventKind.ATTACK_SWING.value not in event_kinds(evs_atk)

    stam_before = sim.player.stamina
    evs_sk1: list[Any] = []
    bosses.cast_skill(sim, "whirlwind", evs_sk1)
    assert EventKind.SKILL_CAST.value not in event_kinds(evs_sk1)
    assert sim.player.stamina == pytest.approx(stam_before)

    evs_sk2: list[Any] = []
    bosses.cast_skill(sim, "ground_slam", evs_sk2)
    assert EventKind.SKILL_CAST.value not in event_kinds(evs_sk2)
    assert sim.player.stamina == pytest.approx(stam_before)

    # 비공격 자가회복 스킬 vital_surge는 안전지대에서도 회복 동작 허용
    sim.player.hp = 50.0
    evs_sk3: list[Any] = []
    bosses.cast_skill(sim, "vital_surge", evs_sk3)
    assert sim.player.hp > 50.0


def test_s_t1_f7_damage_and_projectiles_neutralized_in_safe_zone() -> None:
    """안전지대 내 피해(damage_player/damage_monster)는 0이며 경계를 넘는 투사체는 소멸한다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)

    # 1. 플레이어 피해 0
    sim.player.hp = 80.0
    evs: list[Any] = []
    bosses.damage_player(sim, 40.0, evs)
    assert sim.player.hp == pytest.approx(80.0)
    assert EventKind.PLAYER_HURT.value not in event_kinds(evs)

    # 2. 안전지대 내 몬스터 피해 0
    mob = MonsterEntity(
        entity_id="mob_sz_dmg",
        enemy_id="slime",
        pos=Vec3(sc.center_x + 2.0, float(sc.base_y + 1), sc.center_z + 2.0),
        hp=32.0,
        max_hp=32.0,
    )
    sim.monsters.append(mob)
    bosses.damage_monster(sim, mob, 25, 4.0, sc.center_x + 0.5, sc.center_z + 0.5, 0.05, False, evs)
    assert mob.hp == pytest.approx(32.0)

    # 3. 경계를 넘어 안전지대로 진입하는 투사체 소멸
    sim.projectiles.clear()
    for owner in ("enemy", "player", "turret"):
        sim.projectiles.append(
            ProjectileEntity(
                proj_id=f"proj_{owner}",
                owner=owner,
                pos=Vec3(sc.center_x + sc.safe_radius + 0.3, float(sc.base_y + 2), float(sc.center_z)),
                vel=Vec3(-15.0, 0.0, 0.0),
                damage=20.0,
                ttl=3.0,
            )
        )
    bosses.update_projectiles(sim, 0.05, evs)
    assert len(sim.projectiles) == 0
    assert sim.player.hp == pytest.approx(80.0)


def test_s_t1_f7_settlement_and_bridge_blocks_protected_from_mining() -> None:
    """정착지 보호 블록(is_protected_block)은 _mine_block()으로 채굴·파괴할 수 없다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    sim.world.update_loaded_chunks(float(sc.center_x), float(sc.center_z))

    bpos = (sc.center_x, sc.base_y, sc.center_z)
    assert plan.is_protected_block(*bpos) is True
    bid_before = sim.world.get_block(*bpos)
    assert bid_before not in (BlockId.AIR, BlockId.WATER)

    evs: list[Any] = []
    for _ in range(30):
        broke = sim._mine_block(0.1, bpos, 10.0, "tool_pickaxe", evs)
        assert broke is False
    assert sim.world.get_block(*bpos) == bid_before
    assert EventKind.BLOCK_BROKEN.value not in event_kinds(evs)


# ===========================================================================
# F8: 렌더·NPC·HUD·모달·미니맵·App 스텁 계약 검증 (6개)
# ===========================================================================


def test_s_t1_f8_build_npc_model_lazy_import_and_all_five_roles(monkeypatch: pytest.MonkeyPatch) -> None:
    """build_npc_model()은 지연 import 계약을 지키며 5종 NPC 역할별 다중 파트 엔티티를 생성한다."""
    # mesh_builders.py 모듈/클래스/복합문 레벨 즉시 엔진 import 0 검증 (재귀 검사)
    from .test_settlement_tier2 import _find_eager_engine_imports

    mb_path = PKG_ROOT / "render" / "mesh_builders.py"
    mb_src = mb_path.read_text(encoding="utf-8")
    eager_hits = _find_eager_engine_imports(mb_src, filename=str(mb_path))
    assert not eager_hits, f"mesh_builders.py 즉시 엔진 import 위반: {eager_hits}"

    from voxel_frontier.game.entities import NpcEntity

    with active_render_stubs(monkeypatch):
        from ursina import Entity
        from voxel_frontier.render import mesh_builders

        parent = Entity(name="npc_test_root")
        roles = ("shopkeeper", "innkeeper", "portal_keeper", "villager", "guard")
        child_counts: dict[str, int] = {}
        for idx, role in enumerate(roles):
            npc = NpcEntity(
                npc_id=f"test:{role}",
                settlement_id="start_city",
                role=role,
                name_key=f"label.npc_{role}",
                pos=Vec3(float(idx * 3), 17.0, 0.0),
                yaw=0.0,
            )
            node = mesh_builders.build_npc_model(parent, npc, init_pos=(float(idx * 3), 17.0, 0.0))
            assert node is not None
            assert node.parent is parent
            descendants = list(node.iter_descendants())
            assert len(descendants) >= 3, f"{role} NPC 모델 파트 수 부족: {len(descendants)}"
            child_counts[role] = len(descendants)
        assert len(child_counts) == 5


def test_s_t1_f8_world_renderer_settlement_nodes_lights_and_clear_contracts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """VoxelWorldRenderer.sync()가 settlement_nodes/_settlement_anim 및 6슬롯 조명 풀을 갱신하고 clear()로 원복한다."""
    sim = make_sim()
    sim.structures.clear()  # 랜드마크 횃불/상자 제거 -> struct_nodes==0 및 정착지 등불 전용 light_pool 공급 순수 검증
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "atlas.png")

    with active_render_stubs(monkeypatch):
        from ursina import scene, window
        import voxel_frontier.render.world_renderer as wr_mod

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        assert hasattr(wr, "settlement_nodes") and hasattr(wr, "_settlement_anim")
        wr.sync(sim, initial_burst=True)

        assert len(wr.settlement_nodes) >= 1
        assert len(wr.light_pool) == 6
        assert any(pl.enabled for pl in wr.light_pool), "정착지 등불이 6슬롯 PointLight 풀에 공급되지 않음"
        assert len(wr.struct_nodes) == 0
        assert len(wr.crop_nodes) == 0
        assert len(wr.grave_nodes) == 0

        wr.clear()
        assert len(wr.settlement_nodes) == 0
        assert len(wr._settlement_anim) == 0
        assert all(not pl.enabled for pl in wr.light_pool)
        assert (wr.sun.color.r, wr.sun.color.g, wr.sun.color.b) == pytest.approx(
            (255 / 255.0, 248 / 255.0, 232 / 255.0), abs=1e-2
        )
        assert (scene.fog_color.r, scene.fog_color.g, scene.fog_color.b) == pytest.approx(
            (126 / 255.0, 200 / 255.0, 242 / 255.0), abs=1e-2
        )
        assert (window.color.r, window.color.g, window.color.b) == pytest.approx(
            (126 / 255.0, 200 / 255.0, 242 / 255.0), abs=1e-2
        )


def test_s_t1_f8_entity_renderer_npc_nodes_shadows_and_clear(monkeypatch: pytest.MonkeyPatch) -> None:
    """EntityRenderer.sync()가 npc_nodes와 _npc_shadows를 생성·애니메이션하고 clear() 시 정리한다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)

    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod

        er = er_mod.EntityRenderer()
        assert hasattr(er, "npc_nodes") and hasattr(er, "_npc_shadows")
        er.sync(sim, 0.05, None, None)

        assert len(er.npc_nodes) >= len(sc.npcs)
        assert len(er._npc_shadows) >= len(sc.npcs)
        # 두 번째 프레임 동기화도 예외 없이 동작
        er.sync(sim, 0.05, None, None)

        er.clear()
        assert len(er.npc_nodes) == 0
        assert len(er._npc_shadows) == 0


def test_s_t1_f8_hud_safe_zone_badge_gold_compass_minimap_and_z_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """HUD가 안전지대 배지(내부 표시/외부 숨김)·동적 골드·정착지 나침반·미니맵 오버레이·Z-order·수정 힌트·일시정지 8버튼을 보존한다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)

    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.hud as hud_mod

        hud = _make_hud(hud_mod)
        hud.show_playing()
        hud._minimap_timer = 0.0
        apply_before = hud._minimap_tex.apply_count
        hud.update_hud(sim, 0.05)

        # 1. 안전지대 내부: 배지 가시성 및 동적 골드 바인딩
        vis_in = _visible_text_nodes(hud.play_root)
        assert any(
            sc.name in n.text and ("안전지대" in n.text or "안전" in n.text)
            for n in vis_in
        ), f"안전지대 내부 배지 누락: {[n.text for n in vis_in]}"
        assert not any("4321" in n.text or "4,321" in n.text for n in vis_in)

        sim.player.gold = 4321
        hud.update_hud(sim, 0.05)
        vis_gold = _visible_text_nodes(hud.play_root)
        assert any("4321" in n.text or "4,321" in n.text for n in vis_gold), (
            f"동적 골드(4321) HUD 갱신 누락: {[n.text for n in vis_gold]}"
        )
        assert "수정" in hud._minimap_biome_hint_txt.text
        assert hud._minimap_tex.apply_count > apply_before

        # 2. 안전지대 외부: 배지 숨김, 별도 정착지 나침반 표시, 미니맵 정착지/도로 오버레이 픽셀 검증
        ox, oy, oz = _find_outside_safe_zone_pos(sim)
        _move_player(sim, ox, oy, oz)
        sim.structures.clear()
        sim.monsters.clear()
        sim.vehicles.clear()
        sim.gravestones.clear()
        sim.player.respawn_anchor = None
        sim.world.deltas.clear()

        hud._minimap_base_img = None
        hud._minimap_cache_key = None
        hud._minimap_timer = 0.0
        hud.update_hud(sim, 0.05)

        vis_out = _visible_text_nodes(hud.play_root)
        assert not any("안전지대" in n.text for n in vis_out), (
            f"안전지대 외부에서 배지 미숨김: {[n.text for n in vis_out]}"
        )
        assert _is_effectively_enabled(hud._minimap_biome_hint_txt, hud.play_root)
        assert "수정" in hud._minimap_biome_hint_txt.text

        nearest = sim.nearest_settlement()
        assert nearest is not None
        compass_nodes = [
            n for n in vis_out
            if n is not hud._minimap_biome_hint_txt
            and n is not hud._biome_txt
            and n is not hud._coord_txt
            and (
                nearest.name in n.text
                or any(kw in n.text for kw in ("정착지", "도시", "마을", "여관"))
            )
            and ("m" in n.text or any(d in n.text for d in ("북", "남", "동", "서")))
        ]
        assert compass_nodes, f"안전지대 외부 별도 정착지 나침반 누락: {[n.text for n in vis_out]}"

        # 팔레트 독립적 32x32 미니맵 순수 지형 대비 정착지/도로 오버레이 픽셀 차이 검증
        assert hud._minimap_tex._cached_image is hud._minimap_img
        img_px = hud._minimap_img.load()
        qcx = (int(ox) // 4) * 4
        qcz = (int(oz) // 4) * 4
        pmx = max(2, min(29, int(round((int(ox) - qcx) / 3.0)) + 16))
        pmy = max(2, min(29, 16 - int(round((int(oz) - qcz) / 3.0))))
        smx = int(round((sc.center_x - qcx) / 3.0)) + 16
        smy = 16 - int(round((sc.center_z - qcz) / 3.0))
        biome_rgba = {bid: hud_mod._hex_to_rgba(bdef.ground_color) for bid, bdef in BIOMES.items()}
        sample_col = sim.world.generator.sample_column

        diff_in_sc = 0
        diff_outside_sc = 0
        for my in range(32):
            wz = qcz + (16 - my) * 3
            for mx in range(32):
                if abs(mx - pmx) <= 1 and abs(my - pmy) <= 1:
                    continue
                wx = qcx + (mx - 16) * 3
                b, h, _ = sample_col(wx, wz)
                raw_rgba = hud_mod.MINIMAP_WATER_RGBA if h < SEA_LEVEL else biome_rgba[b]
                if tuple(img_px[mx, my]) != tuple(raw_rgba):
                    if abs(mx - smx) <= 2 and abs(my - smy) <= 2:
                        diff_in_sc += 1
                    else:
                        diff_outside_sc += 1
        assert diff_in_sc >= 1, f"미니맵 start_city 마커 픽셀 미렌더링: sm={(smx, smy)}"
        assert (diff_in_sc + diff_outside_sc) >= 4 and diff_outside_sc >= 1, (
            f"미니맵 도로/정착지 오버레이 픽셀 부족: in_sc={diff_in_sc}, out_sc={diff_outside_sc}"
        )

        # 엄격한 Z-order 계약 검증
        hurt_z = _pos_z(hud._hurt_flash)
        toast_z = _pos_z(hud.toast_root)
        modal_z = _pos_z(hud.modal_root)
        vignette_z = _pos_z(hud._vignette)
        play_zs = [_pos_z(d) for d in hud.play_root.iter_descendants()]
        assert hurt_z < toast_z < modal_z - 0.05
        assert modal_z < min(play_zs)
        assert max(play_zs) < vignette_z

        # 일시정지 메뉴 기존 8개 전체폭 버튼 유지
        hud.show_paused()
        wide_btns = [b for b in _all_buttons(hud.modal_root) if getattr(b, "scale_x", 0.0) >= 0.30]
        assert len(wide_btns) == 8


def test_s_t1_f8_hud_modals_shop_portal_inn_render_and_callbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    """HudController.show_shop/show_portal/show_inn이 한국어 UI를 렌더링하고 구매·판매·포탈·여관 콜백을 개별 검증한다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)

    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.hud as hud_mod

        init_params = inspect.signature(hud_mod.HudController.__init__).parameters
        for cb_name in ("on_shop_buy", "on_shop_sell", "on_portal_travel", "on_inn_rest"):
            assert cb_name in init_params, f"HudController.__init__ {cb_name} 누락"
            assert init_params[cb_name].default is None

        buy_calls: list[tuple[str, int]] = []
        sell_calls: list[tuple[str, int]] = []
        portal_calls: list[str] = []
        inn_calls: list[tuple[Any, ...]] = []

        hud = _make_hud(
            hud_mod,
            on_shop_buy=lambda iid, q: buy_calls.append((iid, q)),
            on_shop_sell=lambda iid, q: sell_calls.append((iid, q)),
            on_portal_travel=lambda sid: portal_calls.append(sid),
            on_inn_rest=lambda *a, **kw: inn_calls.append((a, kw)),
        )

        prev_txt = tr("btn.prev")
        next_txt = tr("btn.next")

        def _trigger_modal_callback(
            reopen_fn: Any,
            calls_list: list[Any],
            *,
            prefer_pred: Any = None,
            skip_pred: Any = None,
        ) -> None:
            reopen_fn()
            tried: set[tuple[str, float, float]] = set()
            for _ in range(48):
                if calls_list:
                    return
                btns = [
                    b for b in _live_enabled_buttons(hud.modal_root)
                    if b.text.strip() != "X"
                    and b.on_click is not hud.on_resume
                    and b.text.strip() not in (prev_txt, next_txt)
                    and (skip_pred is None or not skip_pred(b))
                ]
                candidates = [
                    b for b in btns
                    if (b.text, round(float(getattr(b, "x", 0.0)), 3), round(float(getattr(b, "y", 0.0)), 3)) not in tried
                ]
                if not candidates:
                    break
                if prefer_pred is not None:
                    preferred = [b for b in candidates if prefer_pred(b)]
                    btn = preferred[0] if preferred else candidates[0]
                else:
                    btn = candidates[0]
                key = (btn.text, round(float(getattr(btn, "x", 0.0)), 3), round(float(getattr(btn, "y", 0.0)), 3))
                tried.add(key)
                assert not getattr(btn, "destroyed", False)
                btn.on_click()
                if calls_list:
                    return
                if getattr(btn, "destroyed", False):
                    reopen_fn()

        # 1. 상점 모달: 충분한 골드 및 실제 ITEMS 판매 품목 보유 상태에서 구매/판매 독립 검증
        sim.player.gold = 5000
        give_items(sim, {"wood_log": 10, "planks": 10})
        sim.mode = GameMode.SHOP
        sim.active_settlement_id = "start_city"
        hud.show_shop(sim)
        shop_texts = [n.text for n in _visible_text_nodes(hud.modal_root)]
        assert any(_has_korean(t) for t in shop_texts)

        _trigger_modal_callback(
            lambda: hud.show_shop(sim),
            buy_calls,
            prefer_pred=lambda b: any(t in b.text for t in ("×1", "x1", "×5", "x5", "구매")),
            skip_pred=lambda b: "판매" in b.text,
        )
        assert buy_calls, "상점 모달 구매 버튼 클릭으로 on_shop_buy 콜백이 호출되지 않음"
        buy_iid, buy_qty = buy_calls[0]
        assert buy_iid in ITEMS and buy_qty >= 1

        def _open_sell_tab() -> None:
            hud.show_shop(sim)
            sell_tab_btns = [
                b for b in _live_enabled_buttons(hud.modal_root)
                if "판매" in b.text
            ]
            pure_tabs = [
                b for b in sell_tab_btns
                if not any(tok in b.text for tok in ("×", "x", "모두", "G"))
            ]
            chosen_pool = pure_tabs if pure_tabs else sell_tab_btns
            if chosen_pool:
                chosen_pool.sort(key=lambda b: float(getattr(b, "y", 0.0)), reverse=True)
                chosen_pool[0].on_click()

        _open_sell_tab()
        if not sell_calls:
            _trigger_modal_callback(
                _open_sell_tab,
                sell_calls,
                prefer_pred=lambda b: any(t in b.text for t in ("×1", "x1", "×5", "x5", "모두", "판매")),
                skip_pred=lambda b: "구매" in b.text and "판매" not in b.text,
            )
        assert sell_calls, "상점 모달 판매 버튼 클릭으로 on_shop_sell 콜백이 호출되지 않음"
        sell_iid, sell_qty = sell_calls[0]
        assert sell_iid in ITEMS and sell_qty >= 1

        # 2. 포탈 모달
        sim.mode = GameMode.PORTAL
        sim.active_settlement_id = "start_city"
        hud.show_portal(sim)
        portal_texts = "\n".join(n.text for n in _visible_text_nodes(hud.modal_root))
        assert sc.name in portal_texts
        _trigger_modal_callback(lambda: hud.show_portal(sim), portal_calls)
        assert portal_calls, "포탈 모달 버튼 클릭으로 on_portal_travel 콜백이 호출되지 않음"
        assert portal_calls[0] != "start_city"
        assert portal_calls[0] in sim.world.settlement_plan.settlement_by_id

        # 3. 여관 모달
        sim.mode = GameMode.INN
        sim.active_settlement_id = "start_city"
        hud.show_inn(sim)
        inn_texts = [n.text for n in _visible_text_nodes(hud.modal_root)]
        assert any(_has_korean(t) for t in inn_texts)
        _trigger_modal_callback(lambda: hud.show_inn(sim), inn_calls)
        assert inn_calls, "여관 모달 버튼 클릭으로 on_inn_rest 콜백이 호출되지 않음"


def test_s_t1_f8_app_wiring_shop_portal_inn_and_esc_focus_isolation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """VoxelFrontierApp이 shop_buy/shop_sell/teleport_portal/rest_at_inn과 Esc·단축키 격리를 연결한다."""
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        sim = app.sim
        plan = sim.world.settlement_plan
        sc = plan.settlement_by_id["start_city"]
        village = _find_settlement_by_kind(plan, "village")

        # 1. 상점 구매·판매
        _place_near_facility(sim, sc, "shop")
        entry = min(sim.shop_catalog(), key=lambda e: e.buy_price)
        sim.player.gold = entry.buy_price * 4
        app.mode = GameMode.SHOP
        sim.mode = GameMode.SHOP
        sim.active_settlement_id = "start_city"

        # 모달 열린 동안 일반 단축키('i', 'e', 'm', '1') 격리 확인
        for hk in ("i", "e", "m", "1"):
            app._on_input(hk)
            assert app.mode == GameMode.SHOP

        app.shop_buy(entry.item_id, 1)
        assert sim.player.gold == entry.buy_price * 3
        app.shop_sell(entry.item_id, 1)
        assert sim.player.gold == entry.buy_price * 3 + entry.sell_price

        # Esc로 모달 닫기 -> PLAYING 복귀
        app._on_input("escape")
        assert app.mode == GameMode.PLAYING
        assert sim.mode == GameMode.PLAYING

        # 2. 여관 모달 Esc 닫기 + 재진입 후 여관 휴식 (자동 닫힘/유지 모두 호환)
        _place_near_facility(sim, sc, "inn")
        app.mode = GameMode.INN
        sim.mode = GameMode.INN
        sim.active_settlement_id = "start_city"
        app._on_input("escape")
        assert app.mode == GameMode.PLAYING and sim.mode == GameMode.PLAYING

        app.mode = GameMode.INN
        sim.mode = GameMode.INN
        sim.active_settlement_id = "start_city"
        sim.player.hp = 40.0
        app.rest_at_inn(advance_to_morning=False)
        assert sim.player.hp == pytest.approx(sim.effective_max_hp())
        if app.mode == GameMode.INN:
            app._on_input("escape")
        assert app.mode == GameMode.PLAYING and sim.mode == GameMode.PLAYING

        # 3. 포탈 모달 Esc 닫기 + 재진입 후 포탈 이동 + SFX("waypoint")
        _place_near_facility(sim, sc, "portal")
        app.mode = GameMode.PORTAL
        sim.mode = GameMode.PORTAL
        sim.active_settlement_id = "start_city"
        app._on_input("escape")
        assert app.mode == GameMode.PLAYING and sim.mode == GameMode.PLAYING

        app.mode = GameMode.PORTAL
        sim.mode = GameMode.PORTAL
        sim.active_settlement_id = "start_city"
        wp_before = tracker.env.fake_loader.sounds.get("waypoint")
        before_cnt = wp_before.play_count if wp_before is not None else 0
        app.teleport_portal(village.settlement_id)
        assert sim.safe_zone_at().settlement_id == village.settlement_id
        assert app.mode == GameMode.PLAYING
        assert sim.mode == GameMode.PLAYING
        wp_after = tracker.env.fake_loader.sounds.get("waypoint")
        assert wp_after is not None and wp_after.play_count > before_cnt
