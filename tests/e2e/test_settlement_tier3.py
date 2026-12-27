"""Tier 3 정착지 교차 기능 조합(Pairwise Cross-Feature) E2E 스위트 (12개).

도로·다리·보트, 채집·공공제작·상점·여관, 황혼 습격·여관 취침, 안전지대 퇴각 vs 몹·보스·투사체,
포탈·청크스트리밍·저장왕복, 마일스톤/웨이포인트 공존, 사망·부활·골드보존,
렌더러·HUD·모달·App 상호작용 루프의 조합 동작을 검증한다.
"""

from __future__ import annotations

import math
from pathlib import Path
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
    Vec3,
)
from voxel_frontier.data.catalog import tr
from voxel_frontier.game import bosses, lifestyle, transport
from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity, VehicleEntity
from voxel_frontier.game.save_store import SaveStore
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render import atlas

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


def _find_by_kind(plan: Any, kind: str) -> Any:
    return next(s for s in plan.settlements if s.kind == kind)


def _find_border_outside(sim: SimulationEngine, settlement: Any, extra: float = 3.5) -> tuple[float, float, float]:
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


def test_s_t3_road_bridge_and_rowboat_sailing_underneath() -> None:
    """[Pairwise 1] 도로 + 아치형 다리 + 노젓는 보트 하부 항해(y=15,16 통과 공간)."""
    sailed = False
    for seed in (DEFAULT_SEED, 1, 2, 3, 7, 13, 42, 99, 101, 256):
        sim = make_sim(seed=seed)
        plan = sim.world.settlement_plan
        for br in plan.bridges:
            if len(br.cells) < 4:
                continue
            pier_xz = {(px, pz) for px, _bot_y, _top_y, pz in br.pier_columns}
            for bx, by, bz in br.cells[1:-1]:
                if (bx, bz) in pier_xz:
                    continue
                sim.world.update_loaded_chunks(float(bx), float(bz))
                if sim.world.get_block(bx, SEA_LEVEL, bz) == BlockId.WATER and by >= SEA_LEVEL + 3:
                    assert transport._has_rowboat_clearance(sim, bx, SEA_LEVEL, bz, loaded_only=False) is True
                    boat = VehicleEntity(
                        vehicle_id="boat_bridge_test",
                        kind="rowboat",
                        pos=Vec3(bx + 0.5, float(SEA_LEVEL) + 0.85, bz + 0.5),
                        yaw=0.0,
                    )
                    sim.vehicles[boat.vehicle_id] = boat
                    sim.player.pos = boat.pos.copy()
                    sim.player.riding_vehicle_id = boat.vehicle_id
                    step_sim(sim, 0.25, InputState(move_forward=1.0, camera_yaw_deg=0.0))
                    assert sim.player.riding_vehicle_id == boat.vehicle_id
                    assert math.isfinite(boat.pos.x) and math.isfinite(boat.pos.z)
                    sailed = True
                    break
            if sailed:
                break
        if sailed:
            break
    assert sailed, "수상 아치형 다리 하부에서 보트 항해를 검증할 수 없었습니다."


def test_s_t3_gather_craft_at_city_station_sell_buy_and_inn_rest() -> None:
    """[Pairwise 2] 야외 채집 -> 도시 공공 제작 -> 상점 판매(부가가치) -> 재료/소비템 구매 -> 여관 휴식."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]

    # 야외 채집(시뮬레이션된 광석·생고기 획득)
    give_items(sim, {"iron_ore": 2, "coal": 2, "raw_meat": 2})
    raw_value = (
        sim.shop_sell_price("iron_ore") * 2
        + sim.shop_sell_price("coal") * 2
        + sim.shop_sell_price("raw_meat") * 2
    )

    # 도시 공공 화로에서 제련 + 공공 조리솥에서 요리
    _place_near_facility(sim, sc, "furnace")
    assert sim.craft_item("smelt_iron", 2).ok is True
    _place_near_facility(sim, sc, "cooking_pot")
    assert sim.craft_item("cook_meat", 2).ok is True

    # 도시 상점에서 가공품 판매 -> 원재료 단순 판매가보다 큰 골드 수익
    _place_near_facility(sim, sc, "shop")
    gold0 = sim.player.gold
    assert sim.shop_sell("iron_ingot", 2)[0].ok is True
    assert sim.shop_sell("cooked_meat", 2)[0].ok is True
    earned = sim.player.gold - gold0
    assert earned > raw_value

    # 수익으로 기초 소비 아이템과 채집 재료 구매
    mat_entry = next(e for e in sim.shop_catalog() if e.category == "material")
    cons_entry = next(e for e in sim.shop_catalog() if e.category == "consumable")
    sim.player.gold += mat_entry.buy_price + cons_entry.buy_price
    assert sim.shop_buy(mat_entry.item_id, 1)[0].ok is True
    assert sim.shop_buy(cons_entry.item_id, 1)[0].ok is True

    # 여관 무료 휴식
    _place_near_facility(sim, sc, "inn")
    sim.player.hp = 45.0
    sim.player.hunger = 30.0
    gold_before_inn = sim.player.gold
    assert sim.rest_at_inn()[0].ok is True
    assert sim.player.gold == gold_before_inn
    assert sim.player.hp == pytest.approx(sim.effective_max_hp())
    assert sim.player.hunger == pytest.approx(sim.player.max_hunger)

    # 회귀(DEFECT-1): 이동 중인 광산 수레 탑승 + 낚시·채굴 중 여관 숙면 시 하차·속도 0·상태 초기화
    ix, iy, iz = sc.inn_respawn_pos
    cart = VehicleEntity(
        vehicle_id="cart_inn_rest_reg",
        kind="minecart",
        pos=Vec3(ix, iy, iz),
        yaw=90.0,
        vel_x=9.0,
        speed=9.0,
    )
    sim.vehicles[cart.vehicle_id] = cart
    sim.player.pos = Vec3(ix, iy + 0.35, iz)
    sim.player.vel = Vec3(4.0, 0.0, 0.0)
    sim.player.riding_vehicle_id = cart.vehicle_id
    sim.fishing.active = True
    sim.player.mining_progress = 0.6
    res_sleep, evs_sleep = sim.rest_at_inn(advance_to_morning=True)
    assert res_sleep.ok is True
    assert sim.player.riding_vehicle_id is None
    assert cart.speed == pytest.approx(0.0)
    assert cart.vel_x == pytest.approx(0.0)
    assert sim.fishing.active is False
    assert sim.player.mining_progress == pytest.approx(0.0)
    assert sim.player.vel.x == pytest.approx(0.0)
    assert EventKind.VEHICLE_TOGGLE.value in event_kinds(evs_sleep)
    pos_after_rest = sim.player.pos.copy()
    for _ in range(10):
        step_sim(sim, 0.05, InputState())
    assert math.hypot(sim.player.pos.x - pos_after_rest.x, sim.player.pos.z - pos_after_rest.z) < 0.05

    # 스테일 riding_vehicle_id도 여관 휴식 시 안전하게 정리
    sim.player.riding_vehicle_id = "nonexistent_vehicle_xyz"
    assert sim.rest_at_inn()[0].ok is True
    assert sim.player.riding_vehicle_id is None


def test_s_t3_road_to_roadside_inn_at_dusk_sleep_without_raid_exploit() -> None:
    """[Pairwise 3] 황혼에 도로변 길가 여관 도착 -> 안전지대 습격 억제 + 아침 취침(raids_survived 무증가)."""
    sim = make_sim()
    inn = _find_by_kind(sim.world.settlement_plan, "inn")
    _place_near_facility(sim, inn, "inn")
    assert sim.is_in_safe_zone() is True

    sim.clock.day_number = 1
    sim.clock.time_of_day = 0.61
    assert sim.clock.phase == DayPhase.DUSK
    raids_before = sim.player.raids_survived

    # 안전지대 안에서 밤 습격 트리거 발생 시 억제됨
    evs_night: list[Any] = []
    bosses.handle_day_cycle_events(sim, True, False, False, False, 0.0, evs_night)
    assert EventKind.RAID_START.value not in event_kinds(evs_night)

    # 여관에서 아침까지 숙면
    res, evs_sleep = sim.rest_at_inn(advance_to_morning=True)
    assert res.ok is True
    assert sim.clock.phase == DayPhase.DAY
    assert sim.clock.day_number == 2
    assert sim.player.raids_survived == raids_before
    flawless = tr("toast.flawless_raid")
    assert all(flawless not in str(e.payload.get("text", "")) for e in evs_sleep)


def test_s_t3_retreat_into_safe_zone_vs_mobs_boss_and_projectiles() -> None:
    """[Pairwise 4] 일반 몹 + 활성 보스 + 날아오는 투사체 추격 중 안전지대 진입 시 완벽 방호."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    px = float(sc.center_x + sc.safe_radius - 2.0)
    wx = float(sc.center_x + sc.safe_radius + 2.0)
    pz = float(sc.center_z)
    sim.world.update_loaded_chunks(wx, pz)
    py = float(sim.world.get_terrain_surface_y(int(px), int(pz)) + 1)
    wy = float(sim.world.get_terrain_surface_y(int(wx), int(pz)) + 1)

    sim.monsters.clear()
    sim.projectiles.clear()
    chaser = MonsterEntity(
        entity_id="chaser_wolf",
        enemy_id="wolf",
        pos=Vec3(wx, wy, pz),
        hp=42.0,
        max_hp=42.0,
    )
    boss = MonsterEntity(
        entity_id="chaser_boss",
        enemy_id="forest_guardian",
        pos=Vec3(sc.center_x + 2.0, float(sc.base_y + 1), sc.center_z + 2.0),  # 내부 침입 시도
        hp=600.0,
        max_hp=680.0,
    )
    sim.monsters.extend([chaser, boss])

    # 플레이어를 안전지대 내부 +x 경계(r-2)로 후퇴 -> 늑대와 거리 4.0 < aggro_range(12.0) 및 투사체 궤적 선상
    _move_player(sim, px, py, pz)
    assert plan.is_in_safe_zone(px, pz) is True
    assert plan.is_in_safe_zone(wx, pz) is False
    sim.player.hp = 85.0
    sim.projectiles.append(
        ProjectileEntity(
            proj_id="boss_orb",
            owner="enemy",
            pos=Vec3(sc.center_x + sc.safe_radius + 0.2, py + 0.5, pz),
            vel=Vec3(-20.0, 0.0, 0.0),
            damage=35.0,
            ttl=3.0,
        )
    )

    evs: list[Any] = []
    for _ in range(15):
        bosses.update_monsters(sim, 0.05, evs)
        bosses.update_projectiles(sim, 0.05, evs)

    assert not plan.is_in_safe_zone(chaser.pos.x, chaser.pos.z)
    assert not plan.is_in_safe_zone(boss.pos.x, boss.pos.z)
    assert len(sim.projectiles) == 0
    assert sim.player.hp == pytest.approx(85.0)


def test_s_t3_portal_travel_chunk_streaming_discovery_and_save_roundtrip(tmp_path: Path) -> None:
    """[Pairwise 5] 포탈 이동 + 청크 선로딩 + 발견 기록 + SaveStore 저장/로드 일관성."""
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("포탈저장조합", seed=DEFAULT_SEED)
    sim = SimulationEngine(meta)

    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    village = _find_by_kind(plan, "village")

    _place_near_facility(sim, sc, "portal")
    res, evs = sim.teleport_to_portal(village.settlement_id)
    assert res.ok is True
    assert EventKind.TELEPORT.value in event_kinds(evs)
    assert sim.world.is_chunk_loaded_at(sim.player.pos.x, sim.player.pos.z)
    assert village.settlement_id in sim.player.discovered_settlements

    assert store.save_world(meta, sim.export_snapshot()).ok is True
    loaded = store.load_world(meta.slot_id)
    assert loaded is not None
    sim2 = SimulationEngine(loaded[0], loaded[1])

    assert sim2.safe_zone_at().settlement_id == village.settlement_id
    assert village.settlement_id in sim2.player.discovered_settlements
    portals2 = {p.settlement_id: p for p in sim2.list_portals()}
    assert portals2[village.settlement_id].is_current is True
    assert portals2[village.settlement_id].discovered is True

    # 회귀(DEFECT-2): 야간 습격 중 안전지대 대피 후 저장/로드 -> 새벽 직전 이탈해도 공짜 생존·무피격 보상 차단
    bx, by, bz = _find_border_outside(sim2, village, extra=5.0)
    _move_player(sim2, bx, by, bz)
    sim2.clock.day_number = 2
    sim2.clock.time_of_day = 0.649
    sim2.clock.raid_spawned_today = False
    sim2.clock.raid_active = False
    sim2.clock.raid_damage_taken = 0.0
    step_sim(sim2, 1.0)
    assert sim2.clock.raid_active is True
    assert sim2.clock.raid_damage_taken == pytest.approx(0.0)

    _move_player(sim2, village.center_x + 0.5, float(village.base_y + 1), village.center_z + 0.5)
    step_sim(sim2, 0.05)
    assert sim2._raid_sheltered_in_safe_zone is True

    sim2.clock.time_of_day = 0.898
    snap_sheltered = sim2.export_snapshot()
    assert snap_sheltered.day_night_state is not None
    assert snap_sheltered.day_night_state.get("raid_sheltered") is True
    assert store.save_world(loaded[0], snap_sheltered).ok is True
    loaded2 = store.load_world(meta.slot_id)
    assert loaded2 is not None and loaded2[1] is not None
    sim3 = SimulationEngine(loaded2[0], loaded2[1])
    assert sim3._raid_sheltered_in_safe_zone is True

    # 구버전 스냅샷(raid_sheltered 키 누락)에서도 안전지대 내부 활성 습격이면 대피 상태 재유도
    legacy_snap = sim2.export_snapshot()
    assert legacy_snap.day_night_state is not None
    legacy_snap.day_night_state.pop("raid_sheltered", None)
    sim_legacy = SimulationEngine(loaded2[0], legacy_snap)
    assert sim_legacy._raid_sheltered_in_safe_zone is True

    # 새벽(0.90) 직전에 안전지대 밖으로 나가도 습격 생존/무피격 보너스 미지급
    _move_player(sim3, bx, by, bz)
    assert sim3.is_in_safe_zone() is False
    raids_before = sim3.player.raids_survived
    xp_before = sim3.player.xp
    dawn_evs = step_sim(sim3, 2.0)
    assert sim3.clock.phase == DayPhase.DAWN
    assert sim3.player.raids_survived == raids_before
    assert sim3.player.xp == xp_before
    flawless_txt = tr("toast.flawless_raid")
    assert all(flawless_txt not in str(e.payload.get("text", "")) for e in dawn_evs)


def test_s_t3_city_public_stations_do_not_trigger_base_camp_milestone() -> None:
    """[Pairwise 6] 도시 공공 제작대 4종을 사용해도 sim.structures와 base_camp 마일스톤이 오염되지 않는다."""
    sim = make_sim()
    station_types = {"workbench", "furnace", "cooking_pot", "alchemy_bench", "campfire"}
    assert not any(st.structure_type in station_types for st in sim.structures.values())
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]

    for stype in ("workbench", "furnace", "cooking_pot", "alchemy_bench"):
        _place_near_facility(sim, sc, stype)
        assert sim.near_station(stype) is True

    _place_near_facility(sim, sc, "workbench")
    give_items(sim, {"planks": 6, "wood_stick": 2})
    assert sim.craft_item("craft_chest", 1).ok is True

    step_sim(sim, 0.2)
    assert not any(st.structure_type in station_types for st in sim.structures.values())
    assert all(st.struct_id.startswith(("loot_", "lt_")) for st in sim.structures.values())
    ms = {m.milestone_id: m for m in sim.milestone_progress()}
    assert ms["base_camp"].completed is False


def test_s_t3_hud_minimap_badge_gold_compass_modals_and_esc_isolation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """[Pairwise 7] 미니맵 + 안전지대 배지 + 골드 + 정착지 나침반 + 3종 모달 + Esc 격리."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        sim = app.sim
        sc = sim.world.settlement_plan.settlement_by_id["start_city"]
        _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)

        app.hud._minimap_timer = 0.0
        before_apply = app.hud._minimap_tex.apply_count
        app.hud.update_hud(sim, 0.05)
        assert app.hud._minimap_tex.apply_count > before_apply
        assert "수정" in app.hud._minimap_biome_hint_txt.text
        play_joined = "\n".join(_all_texts(app.hud.play_root))
        assert sc.name in play_joined
        assert str(sim.player.gold) in play_joined

        # Z-order 검증
        assert _pos_z(app.hud._hurt_flash) < _pos_z(app.hud.toast_root) < _pos_z(app.hud.modal_root) - 0.05

        # 3종 모달 전환 -> Esc 복귀
        for mode, show_fn in (
            (GameMode.SHOP, app.hud.show_shop),
            (GameMode.PORTAL, app.hud.show_portal),
            (GameMode.INN, app.hud.show_inn),
        ):
            app.mode = mode
            sim.mode = mode
            sim.active_settlement_id = "start_city"
            show_fn(sim)
            app._on_input("i")
            assert app.mode == mode
            app._on_input("escape")
            assert app.mode == GameMode.PLAYING


def test_s_t3_settlement_portals_and_player_waypoint_obelisks_coexist() -> None:
    """[Pairwise 8] 정착지 포탈과 플레이어 waypoint_obelisk가 완전 분리 공존하며 wayfarer를 독립 처리한다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    village = _find_by_kind(plan, "village")

    assert len(sim.list_portals()) >= 6
    assert sim.list_waypoints() == []

    # 플레이어가 웨이포인트 오벨리스크 2개 설치 -> wayfarer 달성
    wp1 = put_structure(sim, "waypoint_obelisk", 2, SEED_4242_SPAWN_Y, 2, activated=True)
    wp2 = put_structure(sim, "waypoint_obelisk", 10, SEED_4242_SPAWN_Y, 2, activated=True)
    step_sim(sim, 0.2)

    assert len(sim.list_waypoints()) == 2
    assert len(sim.list_portals()) >= 6
    ms = {m.milestone_id: m for m in sim.milestone_progress()}
    assert ms["wayfarer"].completed is True

    # 웨이포인트 텔레포트 & 포탈 텔레포트 모두 정상 동작
    res_wp, evs_wp = sim.teleport_to_waypoint(wp2.struct_id)
    assert res_wp.ok is True
    assert EventKind.TELEPORT.value in event_kinds(evs_wp)

    _place_near_facility(sim, sc, "portal")
    res_pt, evs_pt = sim.teleport_to_portal(village.settlement_id)
    assert res_pt.ok is True
    assert EventKind.TELEPORT.value in event_kinds(evs_pt)
    assert sim.safe_zone_at().settlement_id == village.settlement_id


def test_s_t3_death_outside_safe_zone_with_inn_respawn_preserves_gold_and_trophies() -> None:
    """[Pairwise 9] 여관 부활 바인딩 후 안전지대 밖 사망 시 골드·트로피 100% 보존 + 여관 현관 부활."""
    sim = make_sim()
    village = _find_by_kind(sim.world.settlement_plan, "village")
    _place_near_facility(sim, village, "inn")
    assert sim.rest_at_inn()[0].ok is True

    sim.player.gold = 987
    give_items(sim, {"forest_trophy": 1, "cobblestone": 10})

    bx, by, bz = _find_border_outside(sim, village, extra=5.0)
    _move_player(sim, bx, by, bz)
    step_sim(sim, 0.05)
    _move_player(sim, bx, by, bz)
    assert sim.mode == GameMode.PLAYING and sim.player.hp > 0.0
    evs: list[Any] = []
    sim.player.hit_inv_timer = 0.0
    sim.player.dash_inv_timer = 0.0
    bosses.damage_player(sim, 9999.0, evs)
    step_sim(sim, 0.05)
    assert sim.mode == GameMode.DEAD
    assert sim.player.gold == 987
    assert sim.inventory.count_item("forest_trophy") == 1
    assert len(sim.gravestones) >= 1

    assert sim.respawn_player().ok is True
    ix, _iy, iz = village.inn_respawn_pos
    assert math.hypot(sim.player.pos.x - ix, sim.player.pos.z - iz) <= 2.5
    assert sim.player.gold == 987
    assert sim.inventory.count_item("forest_trophy") == 1


def test_s_t3_starvation_low_hp_retreat_to_safe_zone_inn_vs_food() -> None:
    """[Pairwise 10] 야외 기아 HP 감소 -> 안전지대 후퇴(감소 중단+회복) -> 음식 섭취 vs 여관 완전 회복."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]

    # 1. 안전지대 밖 기아 상태 -> HP 감소
    bx, by, bz = _find_border_outside(sim, sc, extra=6.0)
    _move_player(sim, bx, by, bz)
    sim.player.hp = 50.0
    sim.player.hunger = 0.0
    evs: list[Any] = []
    for _ in range(40):
        lifestyle.update_survival(sim, 0.05, evs)
    hp_after_wild = sim.player.hp
    assert hp_after_wild < 50.0

    # 2. 안전지대 안으로 피신 -> 기아 HP 감소 차단
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
    for _ in range(40):
        lifestyle.update_survival(sim, 0.05, evs)
    assert sim.player.hp >= hp_after_wild

    # 3. 여관 휴식으로 HP·스태미나·배고픔 100% 회복
    _place_near_facility(sim, sc, "inn")
    assert sim.rest_at_inn()[0].ok is True
    assert sim.player.hp == pytest.approx(sim.effective_max_hp())
    assert sim.player.hunger == pytest.approx(sim.player.max_hunger)


def test_s_t3_world_renderer_and_entity_renderer_sync_and_full_clear(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """[Pairwise 11] WorldRenderer(정착지+구조물+조명풀) + EntityRenderer(NPC+그림자) 동기화 및 clear()."""
    sim = make_sim()
    sim.structures.clear()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    put_structure(sim, "campfire", 0, SEED_4242_SPAWN_Y, 0, activated=True)
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "atlas.png")

    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod
        import voxel_frontier.render.world_renderer as wr_mod

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        er = er_mod.EntityRenderer()

        wr.sync(sim, initial_burst=True)
        er.sync(sim, 0.05, None, None)

        assert len(wr.settlement_nodes) >= 1
        assert len(wr.struct_nodes) == 1
        assert len(wr.light_pool) == 6
        assert len(er.npc_nodes) >= len(sc.npcs)
        assert len(er._npc_shadows) >= len(sc.npcs)

        wr.clear()
        er.clear()
        assert len(wr.settlement_nodes) == 0
        assert len(wr._settlement_anim) == 0
        assert len(wr.struct_nodes) == 0
        assert len(er.npc_nodes) == 0
        assert len(er._npc_shadows) == 0


def test_s_t3_app_stubbed_interact_modal_transact_audio_and_esc_loop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """[Pairwise 12] VoxelFrontierApp 상호작용 -> 상점/여관/포탈 모달 -> 거래·휴식·이동 -> 오디오·Esc 루프."""
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        sim = app.sim
        plan = sim.world.settlement_plan
        sc = plan.settlement_by_id["start_city"]
        village = _find_by_kind(plan, "village")

        # 1. 상점 상호작용 -> 거래 -> Esc
        _place_near_facility(sim, sc, "shop")
        res_s, _ = sim.interact_nearest()
        assert res_s.ok is True and sim.mode == GameMode.SHOP
        app.mode = GameMode.SHOP
        app.hud.show_shop(sim)
        entry = min(sim.shop_catalog(), key=lambda e: e.buy_price)
        sim.player.gold = entry.buy_price * 2
        app.shop_buy(entry.item_id, 1)
        assert sim.player.gold == entry.buy_price
        app._on_input("escape")
        assert app.mode == GameMode.PLAYING

        # 2. 여관 상호작용 -> Esc 닫기 확인 -> 재진입 후 휴식 (자동 닫힘/유지 모두 호환)
        _place_near_facility(sim, sc, "inn")
        res_i, _ = sim.interact_nearest()
        assert res_i.ok is True and sim.mode == GameMode.INN
        app.mode = GameMode.INN
        app.hud.show_inn(sim)
        app._on_input("escape")
        assert app.mode == GameMode.PLAYING and sim.mode == GameMode.PLAYING

        res_i2, _ = sim.interact_nearest()
        assert res_i2.ok is True and sim.mode == GameMode.INN
        app.mode = GameMode.INN
        app.hud.show_inn(sim)
        sim.player.hp = 55.0
        app.rest_at_inn(advance_to_morning=False)
        assert sim.player.hp == pytest.approx(sim.effective_max_hp())
        if app.mode == GameMode.INN:
            app._on_input("escape")
        assert app.mode == GameMode.PLAYING and sim.mode == GameMode.PLAYING

        # 3. 포탈 상호작용 -> 이동 -> 오디오 큐 + PLAYING + 1프레임 미니맵 즉시 갱신(CHAL2-P3-1)
        _place_near_facility(sim, sc, "portal")
        app.hud._minimap_timer = 0.0
        app.hud.update_hud(sim, 0.016)
        assert app.hud._minimap_timer == pytest.approx(0.5)
        apply_before = app.hud._minimap_tex.apply_count
        cache_before = app.hud._minimap_cache_key[:2]
        yaw_before = app.hud.cam_yaw

        res_p, _ = sim.interact_nearest()
        assert res_p.ok is True and sim.mode == GameMode.PORTAL
        app.mode = GameMode.PORTAL
        app.hud.show_portal(sim)
        app.teleport_portal(village.settlement_id)
        assert app.mode == GameMode.PLAYING
        assert sim.safe_zone_at().settlement_id == village.settlement_id
        assert app.hud._minimap_timer == pytest.approx(0.0)
        assert app.hud.cam_yaw == pytest.approx(yaw_before)

        # cam_yaw 불변 + 정상 1프레임(0.016s)만으로 미니맵 텍스처·캐시·정착지 나침반 즉시 갱신
        app.hud.update_hud(sim, 0.016)
        assert app.hud._minimap_tex.apply_count > apply_before
        assert app.hud._minimap_cache_key[:2] != cache_before
        assert "마을" in app.hud._minimap_settlement_hint_txt.text

        # 타이머가 0.5초 남아 있어도 16블록 이상 좌표 점프 시 update_hud에서 자동 즉시 갱신
        app.hud._minimap_timer = 0.5
        apply_mid = app.hud._minimap_tex.apply_count
        cache_mid = app.hud._minimap_cache_key[:2]
        _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
        app.hud.update_hud(sim, 0.016)
        assert app.hud._minimap_tex.apply_count > apply_mid
        assert app.hud._minimap_cache_key[:2] != cache_mid

        wp_snd = tracker.env.fake_loader.sounds.get("waypoint")
        assert wp_snd is not None and wp_snd.play_count >= 1
