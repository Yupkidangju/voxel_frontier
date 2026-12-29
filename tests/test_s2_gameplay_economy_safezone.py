"""Milestone S2 종합 단위·통합 테스트: 경제·상점·포탈·여관·NPC·14점 안전지대·영속성·DAG."""

from __future__ import annotations

import ast
from fractions import Fraction
import math
from pathlib import Path
import re
from statistics import median

import pytest

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import (
    BlockId,
    CURRENT_SCHEMA_VERSION,
    DayPhase,
    GameMode,
    InputState,
    ItemStack,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import BLOCKS, ENEMIES, ITEMS, RECIPES
from voxel_frontier.game import bosses, defense, economy, landmarks, lifestyle, settlements_runtime
from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity, VehicleEntity
from voxel_frontier.game.simulation import InteractPrompt, SimulationEngine
from voxel_frontier.world.settlements import SettlementRecord


REPO_ROOT = Path(__file__).resolve().parents[1]
GAME_DIR = REPO_ROOT / "src" / "voxel_frontier" / "game"

SEED_4242_INITIAL_LANDMARKS: set[str] = {
    "-2,2",
    "-3,-3",
    "1,2",
    "2,-2",
    "2,-3",
    "2,1",
    "3,0",
    "3,1",
}


def _make_sim(seed: int = 4242) -> SimulationEngine:
    return SimulationEngine(
        WorldMeta(
            schema_version=CURRENT_SCHEMA_VERSION,
            slot_id=f"s2_{seed}",
            world_name="S2",
            seed=seed,
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
    )


def _find_settlement(sim: SimulationEngine, kind: str) -> SettlementRecord:
    for rec in sim.world.settlement_plan.settlements:
        if rec.kind == kind:
            return rec
    raise AssertionError(f"kind={kind} 거점을 찾을 수 없음")


def _move_to_facility(sim: SimulationEngine, rec: SettlementRecord, fac_kind: str) -> None:
    for fac in rec.facilities:
        if fac.kind == fac_kind:
            sim.player.pos = Vec3(fac.x + 0.5, float(fac.y) + 0.05, fac.z + 0.5)
            sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
            return
    raise AssertionError(f"{rec.settlement_id}에 {fac_kind} 시설 없음")


def _move_to_wilderness(sim: SimulationEngine) -> None:
    plan = sim.world.settlement_plan
    for wx in range(0, 60, 4):
        for wz in range(10, 60, 4):
            if not plan.is_in_safe_zone(wx + 0.5, wz + 0.5):
                sy = sim.world.get_terrain_surface_y(wx, wz)
                if not sim.world.is_water(wx, sy, wz):
                    sim.player.pos = Vec3(wx + 0.5, float(sy) + 0.05, wz + 0.5)
                    sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
                    return
    raise AssertionError("야생 좌표를 찾을 수 없음")


# ---------------------------------------------------------------------------
# 1. 경제 카탈로그 분할 & 정확한 유리수 Bellman-Ford 무차익 증명
# ---------------------------------------------------------------------------
def test_s2_economy_catalog_partition_and_zero_arbitrage_proof() -> None:
    assert len(ITEMS) == 380
    assert len(economy.SHOP_BUY_PRICES) == 22
    assert len(economy.SELL_PRICES) == 374
    assert len(economy.PROTECTED_ITEMS) == 6

    assert set(economy.SELL_PRICES) | economy.PROTECTED_ITEMS == set(ITEMS)
    assert set(economy.SELL_PRICES) & economy.PROTECTED_ITEMS == set()
    assert set(economy.SHOP_BUY_PRICES) <= set(economy.SELL_PRICES)
    assert set(economy.SHOP_CATEGORIES) == set(economy.SHOP_BUY_PRICES)

    mat_cnt = sum(1 for c in economy.SHOP_CATEGORIES.values() if c == "material")
    cons_cnt = sum(1 for c in economy.SHOP_CATEGORIES.values() if c == "consumable")
    assert mat_cnt == 15
    assert cons_cnt == 7

    # 직접 매입-매도 스프레드: 모든 구매 가능 품목은 sell < buy
    for iid, buy_p in economy.SHOP_BUY_PRICES.items():
        assert economy.SELL_PRICES[iid] > 0
        assert economy.SELL_PRICES[iid] < buy_p

    # 정확한 유리수(Fraction) Bellman-Ford로 모든 도달 가능 품목의 최소 취득원가 계산
    min_acq: dict[str, Fraction] = {
        iid: Fraction(price, 1) for iid, price in economy.SHOP_BUY_PRICES.items()
    }
    for _ in range(len(ITEMS) + 10):
        changed = False
        for recipe in RECIPES:
            if all(ing in min_acq for ing, _ in recipe.ingredients):
                cost = sum((min_acq[ing] * q for ing, q in recipe.ingredients), Fraction(0, 1))
                unit_cost = cost / Fraction(recipe.output_qty, 1)
                out_id = recipe.output_item
                if out_id not in min_acq or unit_cost < min_acq[out_id]:
                    min_acq[out_id] = unit_cost
                    changed = True
        for iid, idef in ITEMS.items():
            if idef.place_block_id is None or iid not in min_acq:
                continue
            bdef = BLOCKS[idef.place_block_id]
            if bdef.drop_item and bdef.drop_qty > 0:
                unit_cost = min_acq[iid] / Fraction(bdef.drop_qty, 1)
                if bdef.drop_item not in min_acq or unit_cost < min_acq[bdef.drop_item]:
                    min_acq[bdef.drop_item] = unit_cost
                    changed = True
        if not changed:
            break

    # 1) 모든 도달 가능 판매 품목에 대해 sell < min_acq (0 차익거래)
    for iid, acq in min_acq.items():
        if iid in economy.SELL_PRICES:
            assert Fraction(economy.SELL_PRICES[iid], 1) < acq, f"차익거래 발견: {iid}"

    # 2) 모든 비보호 레시피: 제작 마진 >= 1.0x (손실 제작 0건) 및 상점 구매-제작 차익 0건
    margins: list[float] = []
    for recipe in RECIPES:
        if recipe.output_item in economy.PROTECTED_ITEMS:
            continue
        out_sell = Fraction(economy.SELL_PRICES[recipe.output_item] * recipe.output_qty, 1)
        ing_sell = sum((Fraction(economy.SELL_PRICES[ing] * q, 1) for ing, q in recipe.ingredients), Fraction(0, 1))
        assert out_sell >= ing_sell, f"제작 손실 발견: {recipe.recipe_id}"
        margins.append(float(out_sell / ing_sell))
        if all(ing in min_acq for ing, _ in recipe.ingredients):
            ing_acq = sum((min_acq[ing] * q for ing, q in recipe.ingredients), Fraction(0, 1))
            assert out_sell < ing_acq, f"레시피 차익거래 발견: {recipe.recipe_id}"
    med_margin = median(margins)
    assert 1.20 <= med_margin <= 1.35

    # 3) 블록 설치->채굴 기댓값 차익거래 0건 (bonus_drops 포함)
    for iid, idef in ITEMS.items():
        if idef.place_block_id is None or iid not in min_acq:
            continue
        bdef = BLOCKS[idef.place_block_id]
        ev = Fraction(0, 1)
        if bdef.drop_item and bdef.drop_item in economy.SELL_PRICES:
            ev += Fraction(economy.SELL_PRICES[bdef.drop_item] * bdef.drop_qty, 1)
        for bid_bonus, bqty, prob in bdef.bonus_drops:
            if bid_bonus in economy.SELL_PRICES:
                ev += Fraction(economy.SELL_PRICES[bid_bonus] * bqty, 1) * Fraction(str(prob))
        assert ev < min_acq[iid], f"블록 설치/채굴 차익거래 발견: {iid}"


# ---------------------------------------------------------------------------
# 2. 상점 거래·원자성·근접/모달/보안 검증
# ---------------------------------------------------------------------------
def test_s2_shop_transactions_atomicity_proximity_and_security() -> None:
    sim = _make_sim(4242)
    city = _find_settlement(sim, "city")
    village = _find_settlement(sim, "village")
    inn = _find_settlement(sim, "inn")

    assert len(sim.shop_catalog()) == 22
    assert sim.shop_sell_price("wood_log") == 4
    assert sim.shop_sell_price("forest_trophy") == 0
    assert sim.shop_sell_price("crystal_pedestal") == 0
    assert sim.shop_sell_price("unknown_item") == 0
    assert sim.shop_sell_price(123) == 0  # type: ignore[arg-type]

    # 야생, 마을, 길가 여관에서는 상점 거래 거부
    _move_to_wilderness(sim)
    res, _ = sim.shop_buy("berry", 1)
    assert not res.ok and res.reason == "toast.shop_not_nearby"

    _move_to_facility(sim, village, "inn")
    res, _ = sim.shop_buy("berry", 1)
    assert not res.ok and res.reason == "toast.shop_not_nearby"

    _move_to_facility(sim, inn, "inn")
    res, _ = sim.shop_buy("berry", 1)
    assert not res.ok and res.reason == "toast.shop_not_nearby"

    # 도시 상점 근처 이동
    _move_to_facility(sim, city, "shop")
    start_gold = sim.player.gold
    assert start_gold == 50

    # 정상 구매
    res, evs = sim.shop_buy("berry", 2)
    assert res.ok
    assert sim.player.gold == start_gold - 12
    assert any(
        e.kind == EventKind.PICKUP and e.payload["item_id"] == "berry" and e.payload.get("qty") == 2
        for e in evs
    )
    assert any(e.kind == EventKind.TOAST for e in evs)

    # 골드 부족 거부
    res, _ = sim.shop_buy("crystal_shard", 1)
    assert not res.ok and res.reason == "toast.not_enough_gold"

    # 비정상 수량 / 타입 / 품목 거부
    for bad_qty in (True, False, 0, -3, 1.5, "2", None, 1000):
        res, _ = sim.shop_buy("berry", bad_qty)  # type: ignore[arg-type]
        assert not res.ok and res.reason == "toast.shop_invalid_qty"
        res_s, _ = sim.shop_sell("berry", bad_qty)  # type: ignore[arg-type]
        assert not res_s.ok and res_s.reason == "toast.shop_invalid_qty"

    res, _ = sim.shop_buy("iron_sword", 1)
    assert not res.ok and res.reason == "toast.shop_not_buyable"
    res, _ = sim.shop_buy(None, 1)  # type: ignore[arg-type]
    assert not res.ok and res.reason == "toast.shop_not_buyable"

    # 보호 아이템 판매 불가
    sim.inventory.add_item("forest_trophy", 1)
    res, _ = sim.shop_sell("forest_trophy", 1)
    assert not res.ok and res.reason == "toast.shop_not_sellable"

    # 장착 장비는 판매 대상에서 제외됨
    sim.inventory.equipment["armor"] = ItemStack("iron_armor", 1)
    res, _ = sim.shop_sell("iron_armor", 1)
    assert not res.ok and res.reason == "toast.shop_not_enough_items"
    assert sim.inventory.equipment["armor"] is not None

    # 정상 판매 & 골드 상한 보호
    sim.inventory.add_item("iron_ingot", 3)
    gold_before_sell = sim.player.gold
    res, evs = sim.shop_sell("iron_ingot", 2)
    assert res.ok
    assert sim.player.gold == gold_before_sell + 40
    assert sim.inventory.count_item("iron_ingot") == 1
    assert any(e.kind == EventKind.TOAST for e in evs)

    # 상한 초과 판매는 아이템 미소비로 거부하고, 상한 이내 정확 판매만 허용
    sim.player.gold = economy.MAX_GOLD - 5
    res, _ = sim.shop_sell("iron_ingot", 1)
    assert not res.ok and res.reason == "toast.gold_limit"
    assert sim.player.gold == economy.MAX_GOLD - 5
    assert sim.inventory.count_item("iron_ingot") == 1

    sim.player.gold = economy.MAX_GOLD - 20
    res, evs_cap = sim.shop_sell("iron_ingot", 1)
    assert res.ok
    assert sim.player.gold == economy.MAX_GOLD
    assert res.data["revenue"] == 20
    assert sim.inventory.count_item("iron_ingot") == 0
    assert any(e.kind == EventKind.TOAST for e in evs_cap)

    sim.inventory.add_item("iron_ingot", 1)
    res, _ = sim.shop_sell("iron_ingot", 1)
    assert not res.ok and res.reason == "toast.gold_limit"
    assert sim.player.gold == economy.MAX_GOLD
    assert sim.inventory.count_item("iron_ingot") == 1

    # 인벤토리 만석 원자적 롤백 검증
    sim.player.gold = 500
    for i in range(len(sim.inventory.hotbar)):
        sim.inventory.hotbar[i] = ItemStack("wood_sword", 1)
    for i in range(len(sim.inventory.backpack)):
        sim.inventory.backpack[i] = ItemStack("wood_sword", 1)
    hb_before = [(s.item_id, s.quantity) if s else None for s in sim.inventory.hotbar]
    bp_before = [(s.item_id, s.quantity) if s else None for s in sim.inventory.backpack]
    res, evs = sim.shop_buy("berry", 1)
    assert not res.ok and res.reason == "toast.inv_full"
    assert sim.player.gold == 500
    assert [(s.item_id, s.quantity) if s else None for s in sim.inventory.hotbar] == hb_before
    assert [(s.item_id, s.quantity) if s else None for s in sim.inventory.backpack] == bp_before

    # DEAD / PAUSED / PORTAL 모드 차단 + 열린 SHOP 모달 안전지대 허용
    sim.mode = GameMode.DEAD
    res, _ = sim.shop_sell("wood_sword", 1)
    assert not res.ok and res.reason == "toast.shop_not_nearby"
    sim.mode = GameMode.SHOP
    sim.active_settlement_id = city.settlement_id
    sim.player.pos = Vec3(float(city.center_x), float(city.base_y + 1), float(city.center_z))
    res, _ = sim.shop_sell("wood_sword", 1)
    assert res.ok


# ---------------------------------------------------------------------------
# 3. 포탈 이동 시스템 (list_waypoints 분리, 무료 0G, 1.5초 쿨다운, 몬스터 퇴출)
# ---------------------------------------------------------------------------
def test_s2_portal_travel_lifecycle_and_guards() -> None:
    sim = _make_sim(4242)
    city = _find_settlement(sim, "city")
    village = _find_settlement(sim, "village")
    inn = _find_settlement(sim, "inn")

    portals = sim.list_portals()
    portal_ids = {p.settlement_id for p in portals}
    assert city.settlement_id in portal_ids
    assert village.settlement_id in portal_ids
    assert inn.settlement_id not in portal_ids
    assert all(p.kind in ("city", "village") for p in portals)
    assert sim.list_waypoints() == []

    # 포탈 비근접 거부
    _move_to_wilderness(sim)
    res, _ = sim.teleport_to_portal(village.settlement_id)
    assert not res.ok and res.reason == "toast.portal_not_nearby"

    # 도시 포탈 근처 이동
    assert city.portal_pos is not None
    cpx, cpy, cpz = city.portal_pos
    sim.player.pos = Vec3(cpx + 0.5, float(cpy) + 0.05, cpz + 0.5)

    # 여관 / 미등록 / 비문자열 거부
    for bad_id in (inn.settlement_id, "no_such_place", "", None, 123):
        res, _ = sim.teleport_to_portal(bad_id)  # type: ignore[arg-type]
        assert not res.ok and res.reason == "toast.portal_invalid_dest"

    # 자기 자신 포탈 이동 거부
    res, _ = sim.teleport_to_portal(city.settlement_id)
    assert not res.ok and res.reason == "toast.portal_same_dest"

    # 목적지 안전지대에 강제 몬스터 배치 후 이동 -> 퇴출 검증
    sim.monsters.append(
        MonsterEntity(
            entity_id="mob_dest_test",
            enemy_id="slime",
            pos=Vec3(float(village.center_x), float(village.base_y + 1), float(village.center_z)),
        )
    )
    gold_before = sim.player.gold
    sim.player.out_of_combat_timer = 0.0
    sim.player.combo_step = 2
    res, evs = sim.teleport_to_portal(village.settlement_id)
    assert res.ok
    assert sim.player.gold == gold_before  # 무료 0G
    assert sim.is_in_safe_zone()
    assert sim.current_settlement() is not None
    assert sim.current_settlement().settlement_id == village.settlement_id
    assert village.settlement_id in sim.player.discovered_settlements
    assert sim._portal_cooldown == pytest.approx(1.5)
    assert sim._last_safe_zone_id == village.settlement_id
    assert sim.player.out_of_combat_timer >= 5.0
    assert sim.player.combo_step == 0
    assert any(e.kind == EventKind.TELEPORT for e in evs)
    assert any(e.kind == EventKind.TOAST for e in evs)
    # 목적지 몬스터가 안전지대 밖으로 퇴출됨
    evicted = next(m for m in sim.monsters if m.entity_id == "mob_dest_test")
    assert not sim.is_in_safe_zone(evicted.pos.x, evicted.pos.z)

    # 1.5초 쿨다운 중 재이동 거부
    res_cd, _ = sim.teleport_to_portal(city.settlement_id)
    assert not res_cd.ok and res_cd.reason == "toast.portal_cooldown"

    # 1.6초 경과 후 재이동 성공
    for _ in range(34):
        sim.step(0.05, InputState())
    assert sim._portal_cooldown == 0.0
    res_back, _ = sim.teleport_to_portal(city.settlement_id)
    assert res_back.ok
    assert sim.list_waypoints() == []


# ---------------------------------------------------------------------------
# 4. 여관 휴식·귀환지 등록·아침 숙박(습격 악용 방지·보스 보존)
# ---------------------------------------------------------------------------
def test_s2_inn_rest_all_tiers_and_morning_skip_anti_exploit() -> None:
    sim = _make_sim(4242)
    city = _find_settlement(sim, "city")
    village = _find_settlement(sim, "village")
    inn = _find_settlement(sim, "inn")

    # 야생 거부
    _move_to_wilderness(sim)
    res, _ = sim.rest_at_inn()
    assert not res.ok and res.reason == "toast.inn_not_nearby"

    # 도시, 마을, 길가 여관 모두 무료 휴식·귀환지 바인딩 가능
    for rec in (city, village, inn):
        _move_to_facility(sim, rec, "inn")
        sim.player.hp = 20.0
        sim.player.stamina = 10.0
        sim.player.hunger = 5.0
        sim._starvation_warn_cd = 12.0
        sim.player.out_of_combat_timer = 0.0
        gold_before = sim.player.gold
        res, evs = sim.rest_at_inn()
        assert res.ok
        assert sim.player.gold == gold_before
        assert sim.player.hp == sim.effective_max_hp()
        assert sim.player.stamina == sim.player.max_stamina
        assert sim.player.hunger == sim.player.max_hunger
        assert sim._starvation_warn_cd == 0.0
        assert sim.player.out_of_combat_timer >= 5.0
        assert math.hypot(
            sim.player.respawn_anchor.x - rec.inn_respawn_pos[0],
            sim.player.respawn_anchor.z - rec.inn_respawn_pos[2],
        ) < 0.5
        assert rec.settlement_id in sim.player.discovered_settlements
        assert any(e.kind == EventKind.TOAST for e in evs)

    # 밤 습격 중 아침 숙박: 일차+1, 낮(0.08), 비보스 습격자 제거, 보스 유지, raids_survived/flawless 미지급
    _move_to_facility(sim, city, "inn")
    sim.clock.day_number = 2
    sim.clock.time_of_day = 0.72
    sim.clock.raid_active = True
    sim.clock.raid_spawned_today = True
    sim.clock.raid_damage_taken = 0.0
    sim._raid_sheltered_in_safe_zone = True
    sim.monsters.append(MonsterEntity("raider_1", "goblin", Vec3(50.5, 18.0, 50.5), is_raider=True))
    sim.monsters.append(MonsterEntity("boss_keep", "forest_guardian", Vec3(60.5, 18.0, 60.5), is_raider=True))
    raids_before = sim.player.raids_survived
    xp_before = sim.player.xp

    res, evs = sim.rest_at_inn(advance_to_morning=True)
    assert res.ok
    assert sim.clock.day_number == 3
    assert sim.clock.time_of_day == pytest.approx(0.08)
    assert sim.clock.phase == DayPhase.DAY
    assert sim.clock.raid_active is False
    assert sim.clock.raid_spawned_today is False
    assert sim._raid_sheltered_in_safe_zone is False
    assert not any(m.entity_id == "raider_1" for m in sim.monsters)
    assert any(m.entity_id == "boss_keep" for m in sim.monsters)
    assert sim.player.raids_survived == raids_before
    assert sim.player.xp == xp_before

    # 다음 틱에도 새벽 보너스가 지연 발동하지 않음
    tick_evs = sim.step(0.05, InputState())
    assert sim.player.raids_survived == raids_before
    assert not any(e.kind == EventKind.TOAST and "무피격" in str(e.payload.get("text", "")) for e in tick_evs)


# ---------------------------------------------------------------------------
# 5. 우호 NPC·공용 제작대·도로 자동 계단·거점/다리 보호·발견/안전지대 토스트
# ---------------------------------------------------------------------------
def test_s2_npcs_public_stations_road_steps_protection_and_discovery() -> None:
    sim = _make_sim(4242)
    city = _find_settlement(sim, "city")
    village = _find_settlement(sim, "village")

    assert "start_city" in sim.player.discovered_settlements
    assert len(sim.npcs) >= 15

    # 모든 5개 NPC 역할 인사말 키·텍스트 검증
    seen_roles = set()
    for npc in sim.npcs.values():
        seen_roles.add(npc.role)
        gkey = settlements_runtime.npc_greeting_key(npc, sim)
        gtxt = settlements_runtime.npc_greeting_text(npc, sim)
        assert gkey.startswith("toast.npc_greet_")
        assert isinstance(gtxt, str) and len(gtxt) > 0 and gtxt != gkey
    assert {"shopkeeper", "innkeeper", "portal_keeper", "guard", "villager"} <= seen_roles

    # nearest_interactable & interact_nearest: shop, inn, portal, station, npc
    _move_to_facility(sim, city, "shop")
    prompt = sim.nearest_interactable()
    assert isinstance(prompt, InteractPrompt)
    assert prompt.target_kind == "shop" and prompt.action_key == "F"
    res, _ = sim.interact_nearest()
    assert res.ok and sim.mode == GameMode.SHOP and sim.active_settlement_id == city.settlement_id
    sim.mode = GameMode.PLAYING

    _move_to_facility(sim, city, "inn")
    assert sim.nearest_interactable().target_kind == "inn"
    res, _ = sim.interact_nearest()
    assert res.ok and sim.mode == GameMode.INN and sim.active_settlement_id == city.settlement_id
    sim.mode = GameMode.PLAYING

    _move_to_facility(sim, city, "portal")
    assert sim.nearest_interactable().target_kind == "portal"
    res, _ = sim.interact_nearest()
    assert res.ok and sim.mode == GameMode.PORTAL and sim.active_settlement_id == city.settlement_id
    sim.mode = GameMode.PLAYING

    # 도시 공용 제작대: near_station True, sim.structures 오염 0건, campfire False
    _move_to_facility(sim, city, "workbench")
    assert sim.near_station("workbench") is True
    assert sim.near_station("campfire") is False
    assert len(sim.structures) == 0 or all(
        not st.struct_id.startswith(city.settlement_id) for st in sim.structures.values()
    )
    prompt_st = sim.nearest_interactable()
    assert prompt_st is not None and prompt_st.target_kind == "station" and prompt_st.station_tab is not None
    res, evs = sim.interact_nearest()
    assert res.ok and sim.mode == GameMode.INVENTORY
    sim.mode = GameMode.PLAYING

    # 비시설 NPC (guard/villager) 대화
    guard = next(n for n in sim.npcs.values() if n.role == "guard")
    sim.player.pos = Vec3(guard.pos.x, guard.pos.y, guard.pos.z)
    assert sim.nearest_interactable().target_kind == "npc"
    res, evs = sim.interact_nearest()
    assert res.ok and any(e.kind == EventKind.TOAST for e in evs)

    # 도로 계단 스텝 쿼리
    step_q = sim._stairs_step_query()
    assert step_q is not None
    plan = sim.world.settlement_plan
    if plan._road_step_cells:
        rx, ry, rz = next(iter(plan._road_step_cells))
        assert step_q(rx, ry, rz) is True

    # 거점 블록 파괴 차단 & 스로틀 토스트
    sim._safe_zone_toast_cd = 0.0
    prot_pos = (city.center_x, city.base_y, city.center_z)
    assert plan.is_protected_block(*prot_pos)
    evs_mine: list = []
    assert sim._mine_block(0.5, prot_pos, 10.0, "tool_pickaxe", evs_mine) is False
    assert any(e.kind == EventKind.TOAST for e in evs_mine)
    evs_mine2: list = []
    assert sim._mine_block(0.5, prot_pos, 10.0, "tool_pickaxe", evs_mine2) is False
    assert len(evs_mine2) == 0  # 스로틀

    # 거점 보호 영역 내 블록 배치 차단(아이템 미소비 + 스로틀 토스트) & 경작 차단
    sim.player.pos = Vec3(city.center_x + 0.5, float(city.base_y + 1), city.center_z + 0.5)
    sim.inventory.hotbar[0] = ItemStack("crystal_block", 5)
    sim.player.active_hotbar = 0
    place_target = (city.center_x + 2, city.base_y + 1, city.center_z)
    assert plan.is_protected_block(*place_target)
    assert sim.can_place_active_at(place_target) is False
    sim._safe_zone_toast_cd = 0.0
    evs_place: list = []
    sim._try_place_active(place_target, evs_place)
    assert sim.world.get_block(*place_target) == BlockId.AIR
    assert sim.inventory.hotbar[0] is not None and sim.inventory.hotbar[0].quantity == 5
    assert any(e.kind == EventKind.TOAST for e in evs_place)

    till_pos = (city.center_x + 1, city.base_y, city.center_z)
    orig_till_bid = sim.world.get_block(*till_pos)
    sim.world.set_block(*till_pos, BlockId.GRASS, record_delta=False)
    sim.inventory.hotbar[0] = ItemStack("wood_hoe", 1)
    assert sim.can_place_active_at(None, till_pos) is False
    sim._safe_zone_toast_cd = 0.0
    evs_till: list = []
    assert lifestyle.try_till_soil(sim, till_pos, evs_till) is False
    assert sim.world.get_block(*till_pos) == BlockId.GRASS
    assert any(e.kind == EventKind.TOAST for e in evs_till)
    sim.world.set_block(*till_pos, orig_till_bid, record_delta=False)

    # 미방문 마을 접근 시 자동 발견 + 안전지대 진입/이탈 토스트
    sim._safe_zone_toast_cd = 0.0
    sim._last_safe_zone_id = None
    assert village.settlement_id not in sim.player.discovered_settlements
    sim.player.pos = Vec3(float(village.center_x), float(village.base_y + 1), float(village.center_z))
    evs_enter: list = []
    settlements_runtime.update_settlement_discovery(sim, evs_enter)
    assert village.settlement_id in sim.player.discovered_settlements
    assert any(e.kind == EventKind.TOAST and village.name in str(e.payload.get("text", "")) for e in evs_enter)

    sim._safe_zone_toast_cd = 0.0
    _move_to_wilderness(sim)
    evs_leave: list = []
    settlements_runtime.update_settlement_discovery(sim, evs_leave)
    assert sim._last_safe_zone_id is None
    assert any(e.kind == EventKind.TOAST for e in evs_leave)


# ---------------------------------------------------------------------------
# 6. 14점 안전지대 집행 전수 검증 (Points 1~14)
# ---------------------------------------------------------------------------
def test_s2_safe_zone_14_point_enforcement() -> None:
    sim = _make_sim(4242)
    city = _find_settlement(sim, "city")

    # Point 1: 초기 슬라임이 안전지대 내부에 스폰되지 않음 (여러 시드)
    for seed in (4242, 101, 202, 777):
        s = _make_sim(seed)
        for m in s.monsters:
            assert not s.is_in_safe_zone(m.pos.x, m.pos.z)

    # Point 2: spawn_monster는 안전지대 내부 및 경계 버퍼 거부
    assert bosses.spawn_monster(sim, "slime", city.center_x, city.center_z, False) is None
    edge_x = int(round(city.center_x + city.safe_radius))
    assert bosses.spawn_monster(sim, "goblin", edge_x, city.center_z, True) is None

    # Point 3: update_ambient_spawns는 안전지대 내부 플레이어 시 스폰 0건
    sim.monsters.clear()
    sim.player.pos = Vec3(float(city.center_x), float(city.base_y + 1), float(city.center_z))
    for _ in range(10):
        sim._mob_spawn_timer = 0.0
        bosses.update_ambient_spawns(sim, 0.05)
    assert len(sim.monsters) == 0

    # Point 4: 안전지대 내 야간 습격 억제 + 습격 중 피난 시 새벽 보상 차단
    sim.clock.day_number = 1
    sim.clock.time_of_day = 0.66
    sim.clock.raid_active = True
    sim.clock.raid_spawned_today = True
    evs_raid: list = []
    bosses.handle_day_cycle_events(sim, True, False, False, False, 0.0, evs_raid)
    assert sim.clock.raid_active is False
    assert sim.clock.raid_spawned_today is False
    assert not any(e.kind == EventKind.RAID_START for e in evs_raid)

    # 야외에서 습격 시작 후 안전지대로 피난 -> 새벽에 raids_survived/flawless 미지급
    sim.clock.raid_active = True
    sim.clock.raid_spawned_today = True
    bosses.handle_day_cycle_events(sim, False, False, True, True, 0.0, [])
    assert sim._raid_sheltered_in_safe_zone is True
    raids_before = sim.player.raids_survived
    xp_before = sim.player.xp
    _move_to_wilderness(sim)
    bosses.handle_day_cycle_events(sim, False, True, True, True, 0.0, [])
    assert sim.player.raids_survived == raids_before
    assert sim.player.xp == xp_before

    # Point 5: 보스 소환 차단(토템 미소비) + 경계 외부에서 안쪽을 향해 소환 시 바깥으로 밀림
    sim.player.pos = Vec3(float(city.center_x), float(city.base_y + 1), float(city.center_z))
    sim.inventory.hotbar[0] = ItemStack("forest_totem", 1)
    sim.player.active_hotbar = 0
    evs_sum: list = []
    bosses.use_summon_item(sim, "forest_guardian", evs_sum)
    assert sim.inventory.hotbar[0] is not None and sim.inventory.hotbar[0].quantity == 1
    assert sim.active_boss() is None
    assert any(e.kind == EventKind.TOAST for e in evs_sum)

    # 안전지대 바로 밖에서 도시 중심을 향해 소환 시 보스 위치는 안전지대 외부 보장
    out_x = city.center_x + city.safe_radius + 3.0
    out_sy = sim.world.get_terrain_surface_y(int(out_x), city.center_z)
    sim.player.pos = Vec3(out_x, float(out_sy) + 0.05, float(city.center_z))
    sim.player.facing_x, sim.player.facing_z = -1.0, 0.0
    boss = bosses.summon_boss(sim, "forest_guardian", [])
    assert boss is not None
    assert not sim.is_in_safe_zone(boss.pos.x, boss.pos.z)

    # Point 6: 보스 2페이즈 소환 하수인은 안전지대 내부에 스폰되지 않음
    boss.boss_phase = 2
    boss.boss_skill_timer = 0.01
    bosses.update_boss_ai(sim, boss, ENEMIES[boss.enemy_id], 0.05, 10.0, [])
    for m in sim.monsters:
        assert not sim.is_in_safe_zone(m.pos.x, m.pos.z)
    sim.monsters.clear()

    # Point 7: 안전지대 내부 보스 복원 시 바깥으로 재배치
    boss_in = MonsterEntity(
        entity_id="boss_restored",
        enemy_id="crystal_lord",
        pos=Vec3(float(city.center_x), float(city.base_y + 2), float(city.center_z)),
        hp=200.0,
        max_hp=400.0,
    )
    assert bosses.repel_monster_out_of_safe_zone(sim, boss_in, extra_margin=2.0) is True
    assert not sim.is_in_safe_zone(boss_in.pos.x, boss_in.pos.z)

    # Point 8 & 9: 어그로 해제 + 경계 차단 + 강제 침입/중심(dx==dz==0)/부유/넉백 방사 퇴출
    sim.player.pos = Vec3(float(city.center_x), float(city.base_y + 1), float(city.center_z))
    center_mob = MonsterEntity(
        entity_id="mob_center",
        enemy_id="slime",
        pos=Vec3(float(city.center_x), float(city.base_y + 1), float(city.center_z)),
    )
    hover_mob = MonsterEntity(
        entity_id="mob_hover",
        enemy_id="crystal_wisp",
        pos=Vec3(float(city.center_x) + 2.0, float(city.base_y + 2), float(city.center_z)),
        kb_vel_x=-30.0,
    )
    sim.monsters.extend([center_mob, hover_mob])
    sim.world.update_loaded_chunks(city.center_x, city.center_z)
    bosses.update_monsters(sim, 0.05, [])
    for m in (center_mob, hover_mob):
        dist = math.hypot(m.pos.x - city.center_x, m.pos.z - city.center_z)
        assert dist > city.safe_radius + 0.36 + 0.45

    # Point 10: 보스 AI 충격파·광역·탄막 억제 & 텔레그래프 초기화
    b2 = MonsterEntity(
        entity_id="boss_ai_test",
        enemy_id="mountain_golem_boss",
        pos=Vec3(out_x + 4.0, float(out_sy) + 0.05, float(city.center_z)),
        hp=100.0,
        max_hp=400.0,
        boss_phase=1,
        boss_skill_timer=0.01,
        telegraph_timer=0.5,
        telegraph_radius=4.2,
    )
    evs_bai: list = []
    bosses.update_boss_ai(sim, b2, ENEMIES[b2.enemy_id], 0.05, 2.0, evs_bai)
    assert b2.telegraph_timer == 0.0 and b2.telegraph_radius == 0.0
    assert len(evs_bai) == 0

    # Point 11: 안전지대 내 플레이어 공격 차단(스태미나/쿨다운/이벤트 무변경 + 스로틀 토스트)
    sim._safe_zone_toast_cd = 0.0
    stam_before = sim.player.stamina
    evs_atk: list = []
    bosses.perform_attack(sim, is_heavy=True, events=evs_atk)
    assert sim.player.stamina == stam_before
    assert sim.player.attack_cooldown == 0.0
    assert not any(e.kind == EventKind.ATTACK_SWING for e in evs_atk)
    assert any(e.kind == EventKind.TOAST for e in evs_atk)

    # Point 12: 안전지대 내 공격 스킬(whirlwind/ground_slam) 차단, 자가회복 vital_surge 허용
    for sid in ("whirlwind", "ground_slam"):
        sim._safe_zone_toast_cd = 0.0
        stam_b = sim.player.stamina
        evs_sk: list = []
        bosses.cast_skill(sim, sid, evs_sk)
        assert sim.player.stamina == stam_b
        assert sim.player.skill_cooldowns[sid] == 0.0
        assert not any(e.kind == EventKind.SKILL_CAST for e in evs_sk)
        assert any(e.kind == EventKind.TOAST for e in evs_sk)

    sim.player.hp = 50.0
    sim.player.stamina = 80.0
    sim.player.skill_cooldowns["vital_surge"] = 0.0
    evs_heal: list = []
    bosses.cast_skill(sim, "vital_surge", evs_heal)
    assert sim.player.hp > 50.0
    assert any(e.kind == EventKind.SKILL_CAST and e.payload["skill_id"] == "vital_surge" for e in evs_heal)

    # Point 13: damage_player & damage_monster 안전지대 무피해 (공격자 안전지대 내부 포함 & 1e308 안전)
    hp_before = sim.player.hp
    evs_dp: list = []
    bosses.damage_player(sim, 50.0, evs_dp, src_x=out_x, src_z=float(city.center_z), knock=8.0)
    assert sim.player.hp == hp_before
    assert len(evs_dp) == 0
    bosses.damage_player(sim, 50.0, evs_dp, src_x=-1e308, src_z=1e308, knock=8.0)

    # 플레이어가 안전지대 바깥에 있더라도 안전지대 내부 발원 피해·공격은 차단(퇴출 전 1틱 공격 억제 포함)
    sim.player.pos = Vec3(float(city.center_x) + city.safe_radius + 0.5, float(out_sy) + 0.05, float(city.center_z))
    sim.player.hp = 90.0
    sim.player.hit_inv_timer = 0.0
    sim.player.impulse_x = 0.0
    evs_src_sz: list = []
    bosses.damage_player(sim, 30.0, evs_src_sz, src_x=float(city.center_x), src_z=float(city.center_z), knock=6.0)
    assert sim.player.hp == pytest.approx(90.0)
    assert sim.player.impulse_x == pytest.approx(0.0)
    assert len(evs_src_sz) == 0

    planted_goblin = MonsterEntity(
        "m_pre_repel_melee",
        "goblin",
        Vec3(float(city.center_x) + city.safe_radius - 0.2, float(out_sy) + 0.05, float(city.center_z)),
        hp=40.0,
        attack_cooldown=0.0,
    )
    planted_wisp = MonsterEntity(
        "m_pre_repel_ranged",
        "crystal_wisp",
        Vec3(float(city.center_x) + city.safe_radius - 0.5, float(out_sy) + 1.0, float(city.center_z)),
        hp=40.0,
        attack_cooldown=0.0,
    )
    sim.monsters = [planted_goblin, planted_wisp]
    sim.projectiles.clear()
    evs_pre: list = []
    bosses.update_monsters(sim, 0.05, evs_pre)
    assert sim.player.hp == pytest.approx(90.0)
    assert not any(e.kind == EventKind.PLAYER_HURT for e in evs_pre)
    assert len(sim.projectiles) == 0
    for m in (planted_goblin, planted_wisp):
        assert math.hypot(m.pos.x - city.center_x, m.pos.z - city.center_z) > city.safe_radius + 0.36 + 0.45

    sim.player.pos = Vec3(float(city.center_x), float(city.base_y + 1), float(city.center_z))
    mob_safe = MonsterEntity("m_safe", "slime", Vec3(float(city.center_x), float(city.base_y + 1), float(city.center_z)), hp=30.0)
    evs_dm: list = []
    bosses.damage_monster(sim, mob_safe, 25, 5.0, out_x, float(city.center_z), 0.05, True, evs_dm)
    assert mob_safe.hp == 30.0 and len(evs_dm) == 0
    mob_out = MonsterEntity("m_out", "slime", Vec3(out_x + 2.0, float(out_sy) + 0.05, float(city.center_z)), hp=30.0)
    bosses.damage_monster(sim, mob_out, 25, 5.0, float(city.center_x), float(city.center_z), 0.05, True, evs_dm)
    assert mob_out.hp == 30.0 and len(evs_dm) == 0

    # Point 14: 투사체 선분-원 교차 즉시 소멸 (고속 터널링 포함) + defense.py 포탑/함정/습격 차단
    sim.projectiles.clear()
    for owner in ("enemy", "player", "turret"):
        p_fast = ProjectileEntity(
            proj_id=f"p_{owner}",
            owner=owner,
            pos=Vec3(city.center_x - city.safe_radius - 2.0, float(city.base_y + 2), float(city.center_z)),
            vel=Vec3(250.0, 0.0, 0.0),  # 1틱에 안전지대를 관통하려 시도
            damage=20,
            ttl=2.0,
        )
        sim.projectiles.append(p_fast)
    bosses.update_projectiles(sim, 0.2, [])
    assert len(sim.projectiles) == 0

    # defense.py: 안전지대 내부 포탑·함정·습격자 구조물 공격 차단 + 1e308 안전
    turret = StructureInstance("t_sz", "arrow_turret", city.center_x, city.base_y + 1, city.center_z, hp=100, max_hp=100)
    trap = StructureInstance("tr_sz", "spike_trap", city.center_x + 1, city.base_y + 1, city.center_z, hp=100, max_hp=100)
    wall = StructureInstance("w_sz", "wood_wall", city.center_x + 2, city.base_y + 1, city.center_z, hp=100, max_hp=100)
    sim.structures[(turret.x, turret.y, turret.z)] = turret
    sim.structures[(trap.x, trap.y, trap.z)] = trap
    sim.structures[(wall.x, wall.y, wall.z)] = wall
    sim.monsters = [
        MonsterEntity("m_ext", "goblin", Vec3(1e308, 18.0, 0.0), hp=30.0, is_raider=True),
        MonsterEntity("m_near_trap", "goblin", Vec3(trap.x + 0.5, float(trap.y), trap.z + 0.5), hp=30.0, is_raider=True),
    ]
    evs_def: list = []
    defense.update_turrets(sim, 0.05, evs_def)
    defense.update_traps(sim, 0.05, evs_def)
    assert len(sim.projectiles) == 0
    assert not any(e.kind in (EventKind.TURRET_SHOT, EventKind.TRAP_TRIGGER) for e in evs_def)
    assert defense.find_blocking_defense_structure(sim, sim.monsters[1], 1.0, 0.0, 2.0) is None
    assert defense.try_raider_attack_structure(sim, sim.monsters[1], ENEMIES["goblin"], wall, set(), evs_def) is False
    assert wall.hp == 100


# ---------------------------------------------------------------------------
# 7. 생존(아사 체력 보호·화로 회복) & 유적 충돌 방지
# ---------------------------------------------------------------------------
def test_s2_lifestyle_safe_zone_and_landmarks_deconfliction() -> None:
    sim = _make_sim(4242)
    city = _find_settlement(sim, "city")

    # 안전지대 내 아사 시 HP 감소 차단
    sim.player.pos = Vec3(float(city.center_x), float(city.base_y + 1), float(city.center_z))
    sim.player.hunger = 0.0
    sim.player.hp = 40.0
    lifestyle.update_survival(sim, 0.2, [])
    assert sim.player.hp == pytest.approx(40.0)

    # 사망 상태(hp == 0.0)는 안전지대 화로에서도 회복하지 않음
    sim.player.hunger = 80.0
    sim.player.hp = 0.0
    lifestyle.update_survival(sim, 0.2, [])
    assert sim.player.hp == 0.0

    # 비아사 상태에서 거점 중심/여관 화로 완만 회복 (+1.2 HP/s)
    sim.player.hunger = 40.0
    sim.player.out_of_combat_timer = 0.0
    sim.player.hp = 50.0
    lifestyle.update_survival(sim, 0.2, [])
    assert sim.player.hp == pytest.approx(50.0 + 1.2 * 0.2)

    # 유적: 안전지대·거점 부지·도로 6블록 이내 충돌 스킵 + SEED_4242 초기 8개 유적 100% 보존
    plan = sim.world.settlement_plan
    assert landmarks._conflicts_with_settlement_or_road(plan, city.center_x, city.center_z) is True
    for edge in plan.roads:
        if edge.centerline:
            rx, _, rz = edge.centerline[len(edge.centerline) // 2]
            assert landmarks._conflicts_with_settlement_or_road(plan, rx, rz) is True
            break
    assert SEED_4242_INITIAL_LANDMARKS.issubset(sim.claimed_landmarks)


# ---------------------------------------------------------------------------
# 8. 영속성 v3 호환성·적대적 저장 정제·보스 재배치·비직렬화
# ---------------------------------------------------------------------------
def test_s2_persistence_v3_roundtrip_legacy_and_hostile_sanitization() -> None:
    assert CURRENT_SCHEMA_VERSION == 4
    sim = _make_sim(4242)
    city = _find_settlement(sim, "city")
    village = _find_settlement(sim, "village")

    sim.player.gold = 777
    sim.player.discovered_settlements = [city.settlement_id, village.settlement_id]
    sim._portal_cooldown = 1.2
    sim._safe_zone_toast_cd = 1.4
    sim.active_settlement_id = city.settlement_id
    sim._raid_sheltered_in_safe_zone = True

    snap = sim.export_snapshot()
    assert snap.player["gold"] == 777
    assert snap.player["discovered_settlements"] == [city.settlement_id, village.settlement_id]
    for transient in ("_portal_cooldown", "_safe_zone_toast_cd", "_last_safe_zone_id", "active_settlement_id", "_raid_sheltered_in_safe_zone"):
        assert transient not in snap.player

    # VehicleEntity.to_dict 정확히 4개 키 불변
    veh = VehicleEntity("v_1", "rowboat", Vec3(1.0, 15.0, 2.0), yaw=45.0)
    assert set(veh.to_dict().keys()) == {"vehicle_id", "kind", "pos", "yaw"}

    # 정상 라운드트립 + 일시 타이머 리셋
    sim2 = SimulationEngine(sim.meta, snapshot=snap)
    assert sim2.player.gold == 777
    assert sim2.player.discovered_settlements == [city.settlement_id, village.settlement_id]
    assert sim2._portal_cooldown == 0.0
    assert sim2._safe_zone_toast_cd == 0.0
    assert sim2.active_settlement_id is None
    assert sim2._raid_sheltered_in_safe_zone is False

    # 레거시 v1-v3 스냅샷(gold, discovered_settlements 누락) -> 기본값 0 / []
    legacy_snap = sim.export_snapshot()
    legacy_snap.player.pop("gold", None)
    legacy_snap.player.pop("discovered_settlements", None)
    sim_legacy = SimulationEngine(sim.meta, snapshot=legacy_snap)
    assert sim_legacy.player.gold == 0
    assert sim_legacy.player.discovered_settlements == []

    # 적대적 저장 정제 (restore 및 export 모두 엄격한 int만 허용, 안전지대 내부 보스 복원 재배치)
    for bad_gold, expected in (
        (True, 0),
        (False, 0),
        (float("nan"), 0),
        (float("inf"), 0),
        (12.0, 0),
        (12.5, 0),
        (-5, 0),
        ("evil", 0),
        ("999", 0),
        ("  1000  ", 0),
        ("1_000", 0),
        (None, 0),
        ([], 0),
        ({}, 0),
        (10**20, 1_000_000_000),
    ):
        bad_snap = sim.export_snapshot()
        bad_snap.player["gold"] = bad_gold
        bad_snap.player["discovered_settlements"] = ["start_city", "fake_town", 123, "start_city"]
        bad_snap.active_boss = {
            "entity_id": "boss_1",
            "enemy_id": "forest_guardian",
            "pos": [float(city.center_x), float(city.base_y + 1), float(city.center_z)],
            "hp": 150.0,
            "max_hp": 300.0,
            "boss_phase": 1,
        }
        sim_bad = SimulationEngine(sim.meta, snapshot=bad_snap)
        assert sim_bad.player.gold == expected
        assert sim_bad.player.discovered_settlements == ["start_city"]
        restored_boss = sim_bad.active_boss(max_dist=500.0)
        assert restored_boss is not None
        assert not sim_bad.is_in_safe_zone(restored_boss.pos.x, restored_boss.pos.z)

        sim_bad.player.gold = bad_gold  # type: ignore[assignment]
        exported_bad = sim_bad.export_snapshot()
        assert exported_bad.player["gold"] == expected


# ---------------------------------------------------------------------------
# 9. 9-서브모듈 game/ 비순환 DAG · 헤드리스 격리 · AST/보안 게이트
# ---------------------------------------------------------------------------
def test_s2_nine_submodule_acyclic_dag_and_ast_hygiene() -> None:
    submodules = (
        "persistence",
        "landmarks",
        "lifestyle",
        "defense",
        "transport",
        "bosses",
        "milestones",
        "economy",
        "settlements_runtime",
    )
    banned_engine = {"ursina", "panda3d", "direct", "numpy", "pickle", "_pickle", "cPickle", "marshal", "shelve", "runpy"}
    banned_calls = {"__import__", "exec", "eval"}
    version_tag_re = re.compile(r"\[v\d+\.\d+\.\d+\]")
    hangul_re = re.compile(r"[가-힣]")

    def _runtime_imports(tree: ast.Module) -> list[str]:
        found: list[str] = []

        def _visit(node: ast.AST, in_type_checking: bool = False) -> None:
            if isinstance(node, ast.If):
                test = node.test
                is_tc = (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
                    isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
                )
                for stmt in node.body:
                    _visit(stmt, in_type_checking or is_tc)
                for stmt in node.orelse:
                    _visit(stmt, in_type_checking)
                return
            if not in_type_checking:
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        found.append(alias.name)
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    if mod:
                        found.append(mod)
                        if mod == "voxel_frontier.game":
                            for alias in node.names:
                                found.append(f"voxel_frontier.game.{alias.name}")
            for child in ast.iter_child_nodes(node):
                _visit(child, in_type_checking)

        _visit(tree)
        return found

    graph: dict[str, set[str]] = {m: set() for m in submodules}
    for mod in submodules:
        path = GAME_DIR / f"{mod}.py"
        src = path.read_text(encoding="utf-8")
        assert version_tag_re.search(src) is None, f"버전 태그 발견: {path}"
        tree = ast.parse(src)
        for imp in _runtime_imports(tree):
            root = imp.split(".")[0]
            assert root not in banned_engine, f"금지 엔진/모듈 import: {mod} -> {imp}"
            assert imp != "voxel_frontier.game.simulation" and not imp.endswith(".simulation"), (
                f"런타임 simulation import 금지 위반: {mod} -> {imp}"
            )
            for other in submodules:
                if imp == f"voxel_frontier.game.{other}":
                    graph[mod].add(other)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    assert node.func.id not in banned_calls
                    assert node.func.id != "GameEvent", f"직접 GameEvent 호출 금지: {mod}"
                elif isinstance(node.func, ast.Attribute):
                    assert node.func.attr != "GameEvent", f"직접 GameEvent 호출 금지: {mod}"

    # 3-색 DFS 비순환 검증
    color: dict[str, int] = {m: 0 for m in submodules}

    def _dfs(u: str) -> None:
        color[u] = 1
        for v in graph[u]:
            assert color[v] != 1, f"game/ DAG 순환 발견: {u} -> {v}"
            if color[v] == 0:
                _dfs(v)
        color[u] = 2

    for m in submodules:
        if color[m] == 0:
            _dfs(m)

    # S2 신규 모듈 내 비-docstring 문자열 리터럴 한글 하드코딩 0건 검증
    for mod in ("economy", "settlements_runtime"):
        path = GAME_DIR / f"{mod}.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        doc_ids: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
                    doc_ids.add(id(node.body[0].value))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_ids:
                assert hangul_re.search(node.value) is None, f"하드코딩 한글 리터럴 발견: {mod}: {node.value!r}"
