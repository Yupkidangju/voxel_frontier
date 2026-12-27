"""Tier 4 실전 다일(Multi-Day) 엔드투엔드 플레이어 여정 E2E 스위트 (6개).

1. 개척 상인 다일 여정 (스폰 -> 시작도시 -> 공공제작 -> 상점 매매 -> 길가여관/마을 -> 포탈 -> 안전지대 후퇴 -> 저장/로드)
2. 전 정착지 포탈 네트워크 탐험 + 개인 웨이포인트 오벨리스크 공존 여정
3. 황혼 도로 매복 -> 길가 여관 안전지대 피신 -> 아침 취침 -> 다음날 여정 재개
4. 강 교량 아치 하부 보트 항해 + 탑승 중 포탈 자동 하차 + 도시 수산물 거래 여정
5. 보스 사냥 + 안전지대 경계 성역 + 사망/부활 골드·트로피 보존 + 스냅샷 보스 재배치 여정
6. 풀프레임 스텁 렌더·NPC·HUD·미니맵·3종 모달·App 상호작용 및 누수 0 여정
"""

from __future__ import annotations

import math
from pathlib import Path
import sys
from typing import Any

import pytest

import voxel_frontier.render  # noqa: F401  # render 패키지 속성 누수 방지
from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import (
    SEA_LEVEL,
    BlockId,
    DayPhase,
    GameMode,
    InputState,
    ItemStack,
    Vec3,
)
from voxel_frontier.data.catalog import tr
from voxel_frontier.game import bosses, transport
from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity, VehicleEntity
from voxel_frontier.game.save_store import SaveStore
from voxel_frontier.game.simulation import SimulationEngine

from .conftest import (
    DEFAULT_SEED,
    SEED_4242_SPAWN_Y,
    event_kinds,
    give_items,
    make_sim,
    put_structure,
    step_sim,
)
from .test_gfx_phys_tier1 import (
    _all_texts,
    _make_full_stub_app,
    _pos_z,
    active_render_stubs,
)


def _move_player(sim: SimulationEngine, x: float, y: float, z: float) -> None:
    sim.world.update_loaded_chunks(x, z)
    sim.player.pos = Vec3(float(x), float(y), float(z))
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = True


def _place_near_facility(sim: SimulationEngine, settlement: Any, facility_kind: str) -> Any:
    fac = next(f for f in settlement.facilities if f.kind == facility_kind)
    if facility_kind == "portal" and settlement.portal_pos is not None:
        px, py, pz = settlement.portal_pos
        _move_player(sim, px + 0.5, float(py), pz + 0.5)
    elif facility_kind == "inn":
        ix, iy, iz = settlement.inn_respawn_pos
        _move_player(sim, ix, iy, iz)
    else:
        _move_player(sim, fac.x + 0.5, float(fac.y), fac.z + 0.5)
    return fac


def _find_border_outside(sim: SimulationEngine, settlement: Any, extra: float = 4.0) -> tuple[float, float, float]:
    plan = sim.world.settlement_plan
    r = settlement.safe_radius + extra
    for deg in range(0, 360, 15):
        rad = math.radians(deg)
        wx = settlement.center_x + math.cos(rad) * r
        wz = settlement.center_z + math.sin(rad) * r
        if not plan.is_in_safe_zone(wx, wz):
            sim.world.update_loaded_chunks(wx, wz)
            sy = float(sim.world.get_surface_y(int(math.floor(wx)), int(math.floor(wz))))
            return wx, sy + 0.05, wz
    raise AssertionError("안전지대 경계 외곽 지점을 찾지 못했습니다.")


def test_s_t4_journey1_frontier_merchant_multi_day_loop(tmp_path: Path) -> None:
    """[Journey 1] 개척 상인의 다일 채집·공공제작·교역·여관·포탈·안전지대 후퇴·저장 왕복 시나리오."""
    store = SaveStore(tmp_path / "merchant_saves")
    meta = store.create_world("개척상인여정", seed=DEFAULT_SEED)
    sim = SimulationEngine(meta)

    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    village = next(s for s in plan.settlements if s.kind == "village")
    inn = next(s for s in plan.settlements if s.kind == "inn")

    # 1일차: 스폰에서 시작 도시로 진입 -> NPC 확인 & 여관 휴식(부활 바인딩)
    assert sim.player.gold == 50
    assert sim.is_in_safe_zone() is False
    _place_near_facility(sim, sc, "inn")
    assert sim.is_in_safe_zone() is True
    assert len([n for n in sim.npcs.values() if n.settlement_id == "start_city"]) >= 5
    assert sim.rest_at_inn()[0].ok is True

    # 야외로 나가 원재료 채집 -> 시작 도시 공공 화로·조리솥에서 가공
    wx, wy, wz = _find_border_outside(sim, sc, extra=6.0)
    _move_player(sim, wx, wy, wz)
    assert sim.is_in_safe_zone() is False
    give_items(sim, {"copper_ore": 3, "coal": 3, "wheat": 3, "raw_meat": 2})

    station_types = {"workbench", "furnace", "cooking_pot", "alchemy_bench"}
    initial_structs = set(sim.structures)
    _place_near_facility(sim, sc, "furnace")
    assert sim.craft_item("smelt_copper", 3).ok is True
    _place_near_facility(sim, sc, "cooking_pot")
    assert sim.craft_item("cook_bread", 1).ok is True
    assert sim.craft_item("cook_meat", 2).ok is True
    assert set(sim.structures) == initial_structs
    assert not any(st.structure_type in station_types for st in sim.structures.values())

    # 도시 상점에서 가공품 판매 후 기초 재료 & 소비 아이템 구매
    _place_near_facility(sim, sc, "shop")
    gold_before = sim.player.gold
    assert sim.shop_sell("copper_ingot", 3)[0].ok is True
    assert sim.shop_sell("bread", 1)[0].ok is True
    assert sim.shop_sell("cooked_meat", 2)[0].ok is True
    assert sim.player.gold > gold_before

    cons = min((e for e in sim.shop_catalog() if e.category == "consumable"), key=lambda e: e.buy_price)
    mat = min((e for e in sim.shop_catalog() if e.category == "material"), key=lambda e: e.buy_price)
    assert sim.shop_buy(cons.item_id, 1)[0].ok is True
    assert sim.shop_buy(mat.item_id, 1)[0].ok is True

    # 도로변 길가 여관 들러 밤 숙면(2일차 아침) -> 마을 포탈로 시작 도시 복귀
    _place_near_facility(sim, inn, "inn")
    sim.clock.time_of_day = 0.72
    assert sim.rest_at_inn(advance_to_morning=True)[0].ok is True
    assert sim.clock.day_number == 2 and sim.clock.phase == DayPhase.DAY

    _place_near_facility(sim, village, "portal")
    step_sim(sim, 0.2)
    assert village.settlement_id in sim.player.discovered_settlements
    res_tp, evs_tp = sim.teleport_to_portal("start_city")
    assert res_tp.ok is True
    assert EventKind.TELEPORT.value in event_kinds(evs_tp)

    # 경계 밖 몬스터 조우 후 시작 도시 안전지대 피신
    mob = MonsterEntity(
        entity_id="journey1_wolf",
        enemy_id="wolf",
        pos=Vec3(sc.center_x + 2.0, float(sc.base_y + 1), sc.center_z + 2.0),
        hp=42.0,
        max_hp=42.0,
    )
    sim.monsters.append(mob)
    evs: list[Any] = []
    bosses.update_monsters(sim, 0.05, evs)
    assert not plan.is_in_safe_zone(mob.pos.x, mob.pos.z)

    # SaveStore 디스크 저장 및 새 엔진 복원 충실도 검증
    final_gold = sim.player.gold
    final_discovered = list(sim.player.discovered_settlements)
    final_anchor = sim.player.respawn_anchor.copy()
    assert store.save_world(meta, sim.export_snapshot()).ok is True

    loaded = store.load_world(meta.slot_id)
    assert loaded is not None
    sim2 = SimulationEngine(loaded[0], loaded[1])
    assert sim2.player.gold == final_gold
    assert set(sim2.player.discovered_settlements) == set(final_discovered)
    assert sim2.player.respawn_anchor.x == pytest.approx(final_anchor.x, abs=0.2)
    assert sim2.player.respawn_anchor.z == pytest.approx(final_anchor.z, abs=0.2)
    assert sim2.clock.day_number == 2


def test_s_t4_journey2_inter_settlement_portal_network_and_waypoint_odyssey(tmp_path: Path) -> None:
    """[Journey 2] 모든 도시·마을 포탈 순회 탐험 + 길가 여관 제외 + 개인 웨이포인트 공존 저장/로드."""
    store = SaveStore(tmp_path / "odyssey_saves")
    meta = store.create_world("포탈탐험여정", seed=DEFAULT_SEED)
    sim = SimulationEngine(meta)

    plan = sim.world.settlement_plan
    portal_targets = [s for s in plan.settlements if s.kind in ("city", "village")]
    inns = [s for s in plan.settlements if s.kind == "inn"]
    assert len(portal_targets) >= 6 and len(inns) >= 2

    # 모든 도시·마을을 포탈로 순회
    cur = plan.settlement_by_id["start_city"]
    for nxt in portal_targets:
        if nxt.settlement_id == cur.settlement_id:
            continue
        _place_near_facility(sim, cur, "portal")
        res, _ = sim.teleport_to_portal(nxt.settlement_id)
        assert res.ok is True, f"{cur.settlement_id} -> {nxt.settlement_id} 포탈 이동 실패: {res.reason}"
        assert nxt.settlement_id in sim.player.discovered_settlements
        cur = nxt
        step_sim(sim, 1.6)  # 1.5초 쿨다운 해소

    # 길가 여관은 포탈 목록에서 완전 제외
    listed_ids = {p.settlement_id for p in sim.list_portals()}
    assert listed_ids == {s.settlement_id for s in portal_targets}
    assert listed_ids.isdisjoint({i.settlement_id for i in inns})

    # 개인 웨이포인트 오벨리스크 2개 배치 -> wayfarer 달성 및 포탈과 공존
    put_structure(sim, "waypoint_obelisk", 2, SEED_4242_SPAWN_Y, 2, activated=True)
    put_structure(sim, "waypoint_obelisk", 10, SEED_4242_SPAWN_Y, 2, activated=True)
    step_sim(sim, 0.2)
    assert len(sim.list_waypoints()) == 2
    ms = {m.milestone_id: m for m in sim.milestone_progress()}
    assert ms["wayfarer"].completed is True

    # 저장/로드 후 두 이동망 모두 보존
    assert store.save_world(meta, sim.export_snapshot()).ok is True
    loaded = store.load_world(meta.slot_id)
    assert loaded is not None
    sim2 = SimulationEngine(loaded[0], loaded[1])
    assert len(sim2.list_waypoints()) == 2
    assert len(sim2.list_portals()) == len(portal_targets)
    assert set(s.settlement_id for s in portal_targets).issubset(set(sim2.player.discovered_settlements))


def test_s_t4_journey3_dusk_highway_ambush_roadside_inn_refuge_and_dawn() -> None:
    """[Journey 3] 황혼 도로 매복 -> 길가 여관 피신(퇴출·투사체 차단·습격 억제) -> 아침 취침 후 출발."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    inn = next(s for s in plan.settlements if s.kind == "inn")

    # 황혼에 길가 여관 외곽 도로에서 습격자·투사체 조우
    sim.clock.day_number = 1
    sim.clock.time_of_day = 0.62
    assert sim.clock.phase == DayPhase.DUSK
    bx, by, bz = _find_border_outside(sim, inn, extra=3.0)
    _move_player(sim, bx, by, bz)

    sim.monsters.clear()
    raider = MonsterEntity(
        entity_id="dusk_raider",
        enemy_id="goblin",
        pos=Vec3(inn.center_x + 1.5, float(inn.base_y + 1), inn.center_z + 1.5),
        hp=48.0,
        max_hp=48.0,
        is_raider=True,
    )
    sim.monsters.append(raider)

    # 길가 여관 안전지대로 피신
    _place_near_facility(sim, inn, "inn")
    sim.player.hp = 72.0
    sim.projectiles.append(
        ProjectileEntity(
            proj_id="raider_arrow",
            owner="enemy",
            pos=Vec3(inn.center_x + inn.safe_radius + 0.2, float(inn.base_y + 1.5), float(inn.center_z)),
            vel=Vec3(-18.0, 0.0, 0.0),
            damage=22.0,
            ttl=2.0,
        )
    )
    evs: list[Any] = []
    bosses.update_monsters(sim, 0.05, evs)
    bosses.update_projectiles(sim, 0.05, evs)
    bosses.handle_day_cycle_events(sim, True, False, False, False, 0.0, evs)

    assert not plan.is_in_safe_zone(raider.pos.x, raider.pos.z)
    assert len(sim.projectiles) == 0
    assert sim.player.hp == pytest.approx(72.0)
    assert EventKind.RAID_START.value not in event_kinds(evs)

    # 여관 아침 취침 -> 다음날 아침, 비보스 습격자 정리, raids_survived/무피해 보너스 미지급
    raids_before = sim.player.raids_survived
    res_sleep, evs_sleep = sim.rest_at_inn(advance_to_morning=True)
    assert res_sleep.ok is True
    assert sim.clock.phase == DayPhase.DAY
    assert sim.clock.day_number == 2
    assert not any(m.is_raider for m in sim.monsters)
    assert sim.player.raids_survived == raids_before
    flawless = tr("toast.flawless_raid")
    assert all(flawless not in str(e.payload.get("text", "")) for e in evs_sleep)


def test_s_t4_journey4_river_highway_rowboat_logistics_and_city_trade() -> None:
    """[Journey 4] 보트 제작 -> 강 아치형 다리 하부 통과 -> 탑승 상태 포탈 자동 하차 -> 도시 어획물 판매."""
    completed = False
    for seed in (DEFAULT_SEED, 1, 2, 3, 7, 13, 42, 99, 101, 256):
        sim = make_sim(seed=seed)
        plan = sim.world.settlement_plan
        sc = plan.settlement_by_id["start_city"]
        village = next(s for s in plan.settlements if s.kind == "village")

        target_cell: tuple[int, int, int] | None = None
        for br in plan.bridges:
            if len(br.cells) < 4:
                continue
            pier_xz = {(px, pz) for px, _bot_y, _top_y, pz in br.pier_columns}
            for bx, by, bz in br.cells[1:-1]:
                if (bx, bz) in pier_xz:
                    continue
                sim.world.update_loaded_chunks(float(bx), float(bz))
                if sim.world.get_block(bx, SEA_LEVEL, bz) == BlockId.WATER and by >= SEA_LEVEL + 3:
                    target_cell = (bx, by, bz)
                    break
            if target_cell is not None:
                break
        if target_cell is None:
            continue

        # 보트 제작 및 강 아치 하부 운항 검증
        give_items(sim, {"planks": 6, "wood_stick": 2, "raw_fish": 3})
        assert sim.craft_item("craft_rowboat", 1).ok is True
        bx, _by, bz = target_cell
        assert transport._has_rowboat_clearance(sim, bx, SEA_LEVEL, bz, loaded_only=False) is True

        boat = VehicleEntity(
            vehicle_id="journey4_boat",
            kind="rowboat",
            pos=Vec3(bx + 0.5, float(SEA_LEVEL) + 0.85, bz + 0.5),
            yaw=0.0,
        )
        sim.vehicles[boat.vehicle_id] = boat
        sim.player.pos = boat.pos.copy()
        sim.player.riding_vehicle_id = boat.vehicle_id
        step_sim(sim, 0.2, InputState(move_forward=1.0, camera_yaw_deg=0.0))

        # 마을 포탈에서 보트 탑승 상태로 도시 포탈 이동 -> 자동 하차 확인
        _place_near_facility(sim, village, "portal")
        sim.player.riding_vehicle_id = boat.vehicle_id
        res_tp, _ = sim.teleport_to_portal("start_city")
        assert res_tp.ok is True
        assert sim.player.riding_vehicle_id is None

        # 도시 조리솥에서 생선 구이 후 상점 판매
        _place_near_facility(sim, sc, "cooking_pot")
        assert sim.craft_item("cook_fish", 3).ok is True
        _place_near_facility(sim, sc, "shop")
        gold0 = sim.player.gold
        assert sim.shop_sell("cooked_fish", 3)[0].ok is True
        assert sim.player.gold > gold0
        completed = True
        break

    assert completed, "강 아치 다리 보트 물류 여정을 수행할 시드를 찾지 못했습니다."


def test_s_t4_journey5_boss_hunt_safe_zone_sanctuary_and_respawn_resilience() -> None:
    """[Journey 5] 여관 바인딩 -> 안전지대 보스 소환 차단(토템 보존) -> 외곽 보스전 -> 안전지대 피신 -> 사망·복원."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]

    # 1. 시작 도시 여관 부활 바인딩 + 골드/트로피 보유
    _place_near_facility(sim, sc, "inn")
    assert sim.rest_at_inn()[0].ok is True
    sim.player.gold = 654
    give_items(sim, {"mountain_trophy": 1, "cobblestone": 8})
    sim.inventory.hotbar[0] = ItemStack("forest_totem", 1)
    sim.player.active_hotbar = 0

    # 2. 안전지대 안 보스 소환 차단 (토템 보존)
    evs_blk: list[Any] = []
    bosses.use_summon_item(sim, "forest_guardian", evs_blk)
    assert sim.active_boss() is None
    assert sim.inventory.count_item("forest_totem") == 1

    # 3. 안전지대 밖에서 보스 소환 -> 안전지대 밖 착지 확인
    bx, by, bz = _find_border_outside(sim, sc, extra=8.0)
    _move_player(sim, bx, by, bz)
    evs_sum: list[Any] = []
    bosses.use_summon_item(sim, "forest_guardian", evs_sum)
    boss = sim.active_boss()
    assert boss is not None
    assert not plan.is_in_safe_zone(boss.pos.x, boss.pos.z)

    # 4. 안전지대로 피신 시 보스·투사체 침입 차단
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
    sim.player.hp = 90.0
    evs_ret: list[Any] = []
    for _ in range(10):
        bosses.update_monsters(sim, 0.05, evs_ret)
    assert not plan.is_in_safe_zone(boss.pos.x, boss.pos.z)
    assert sim.player.hp == pytest.approx(90.0)

    # 5. 외곽에서 사망 -> 골드/트로피 100% 보존 + 여관 현관 부활
    _move_player(sim, bx, by, bz)
    step_sim(sim, 0.05)
    _move_player(sim, bx, by, bz)
    assert sim.mode == GameMode.PLAYING and sim.player.hp > 0.0
    sim.player.hit_inv_timer = 0.0
    sim.player.dash_inv_timer = 0.0
    bosses.damage_player(sim, 9999.0, evs_ret)
    step_sim(sim, 0.05)
    assert sim.mode == GameMode.DEAD
    assert sim.player.gold == 654
    assert sim.inventory.count_item("mountain_trophy") == 1

    assert sim.respawn_player().ok is True
    ix, _iy, iz = sc.inn_respawn_pos
    assert math.hypot(sim.player.pos.x - ix, sim.player.pos.z - iz) <= 2.5

    # 6. 활성 보스가 안전지대에 저장된 스냅샷 복원 시 자동 외곽 재배치
    snap = sim.export_snapshot()
    assert snap.active_boss is not None
    snap.active_boss["pos"] = [float(sc.center_x), float(sc.base_y + 1), float(sc.center_z)]
    sim2 = make_sim(snapshot=snap)
    boss2 = sim2.active_boss()
    assert boss2 is not None
    assert not sim2.world.settlement_plan.is_in_safe_zone(boss2.pos.x, boss2.pos.z)


def test_s_t4_journey6_full_frame_stubbed_presentation_and_interactive_ui(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """[Journey 6] 풀스텁 VoxelFrontierApp 부팅 -> 월드·NPC·HUD·미니맵·3종 모달·포탈·Esc 및 누수 0."""
    before_ursina = sys.modules.get("ursina")
    before_app = sys.modules.get("voxel_frontier.app")
    render_pkg = sys.modules.get("voxel_frontier.render")
    assert render_pkg is not None
    before_hud_attr = "hud" in render_pkg.__dict__
    before_mb_attr = "mesh_builders" in render_pkg.__dict__

    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        sim = app.sim
        plan = sim.world.settlement_plan
        sc = plan.settlement_by_id["start_city"]
        village = next(s for s in plan.settlements if s.kind == "village")

        # 1. 시작 도시 진입 -> 월드/엔티티/HUD 풀 동기화
        _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
        app.world_renderer.sync(sim, initial_burst=True)
        app.entity_renderer.sync(sim, 0.05, None, None)
        app.hud._minimap_timer = 0.0
        apply0 = app.hud._minimap_tex.apply_count
        app.hud.update_hud(sim, 0.05)

        assert len(app.world_renderer.settlement_nodes) >= 1
        assert len(app.entity_renderer.npc_nodes) >= len(sc.npcs)
        assert app.hud._minimap_tex.apply_count > apply0
        assert "수정" in app.hud._minimap_biome_hint_txt.text
        hud_joined = "\n".join(_all_texts(app.hud.play_root))
        assert sc.name in hud_joined
        assert "50" in hud_joined
        assert _pos_z(app.hud._hurt_flash) < _pos_z(app.hud.toast_root) < _pos_z(app.hud.modal_root) - 0.05

        # 2. 상점 모달 거래
        _place_near_facility(sim, sc, "shop")
        app.mode = GameMode.SHOP
        sim.mode = GameMode.SHOP
        sim.active_settlement_id = "start_city"
        app.hud.show_shop(sim)
        entry = min(sim.shop_catalog(), key=lambda e: e.buy_price)
        sim.player.gold = entry.buy_price * 3
        app.shop_buy(entry.item_id, 1)
        app.shop_sell(entry.item_id, 1)
        assert sim.player.gold == entry.buy_price * 2 + entry.sell_price
        app._on_input("escape")
        assert app.mode == GameMode.PLAYING

        # 3. 여관 모달 Esc 닫기 확인 + 재진입 후 취침 (자동 닫힘/유지 모두 호환)
        _place_near_facility(sim, sc, "inn")
        app.mode = GameMode.INN
        sim.mode = GameMode.INN
        sim.active_settlement_id = "start_city"
        app.hud.show_inn(sim)
        app._on_input("escape")
        assert app.mode == GameMode.PLAYING and sim.mode == GameMode.PLAYING

        sim.clock.time_of_day = 0.74
        app.mode = GameMode.INN
        sim.mode = GameMode.INN
        sim.active_settlement_id = "start_city"
        app.hud.show_inn(sim)
        app.rest_at_inn(advance_to_morning=True)
        assert sim.clock.phase == DayPhase.DAY
        if app.mode == GameMode.INN:
            app._on_input("escape")
        assert app.mode == GameMode.PLAYING and sim.mode == GameMode.PLAYING

        # 4. 포탈 모달 -> 마을 이동 + SFX("waypoint")
        _place_near_facility(sim, sc, "portal")
        app.mode = GameMode.PORTAL
        sim.mode = GameMode.PORTAL
        sim.active_settlement_id = "start_city"
        app.hud.show_portal(sim)
        app.teleport_portal(village.settlement_id)
        assert app.mode == GameMode.PLAYING
        assert sim.safe_zone_at().settlement_id == village.settlement_id
        wp_snd = tracker.env.fake_loader.sounds.get("waypoint")
        assert wp_snd is not None and wp_snd.play_count >= 1

    # 종료 후 sys.modules 및 render 패키지 속성 누수 0
    assert sys.modules.get("ursina") is before_ursina
    assert sys.modules.get("voxel_frontier.app") is before_app
    assert ("hud" in render_pkg.__dict__) == before_hud_attr
    assert ("mesh_builders" in render_pkg.__dict__) == before_mb_attr
