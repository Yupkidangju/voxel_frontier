"""도시 상점 경제 시스템(골드, 제로-차익거래 가격표, 원자적 매매 트랜잭션).

Spec: PROJECT.md §3 F5, §5.3
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import math
from statistics import median
from typing import TYPE_CHECKING, Any

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.types import ActionResult, BlockId, GameMode, ItemStack
from voxel_frontier.data.catalog import BLOCKS, ITEMS, RECIPES, tr

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import SimulationEngine


MAX_GOLD: int = 1_000_000_000
MAX_TRADE_QTY: int = 999
SHOP_INTERACT_RADIUS: float = 5.0
SHOP_INTERACT_MAX_DY: float = 3.0
_MAX_SHOP_COORD: float = 1e7
_CRAFT_TARGET_MARGIN: float = 1.28


@dataclass(frozen=True, slots=True)
class ShopEntry:
    """도시 상점 진열 품목과 매입·판매 가격 정보."""

    item_id: str
    category: str  # "material" | "consumable"
    buy_price: int
    sell_price: int


# 판매 불가 보호 아이템(보스 증표 3종 + 증표 제단 3종)
PROTECTED_ITEMS: frozenset[str] = frozenset({
    "forest_trophy",
    "mountain_trophy",
    "crystal_trophy",
    "forest_pedestal",
    "mountain_pedestal",
    "crystal_pedestal",
})

# 상점 구매 가능 품목 22종(채집 재료 15종 + 기초 소비품 7종)
SHOP_BUY_PRICES: dict[str, int] = {
    # 채집 재료 15종
    "dirt": 4,
    "sand": 5,
    "snow": 5,
    "cobblestone": 6,
    "wood_log": 12,
    "fiber": 8,
    "wheat_seed": 8,
    "wheat": 10,
    "coal": 10,
    "copper_ore": 18,
    "iron_ore": 28,
    "slime_gel": 16,
    "raw_meat": 14,
    "raw_fish": 14,
    "crystal_shard": 60,
    # 기초 소비품 7종
    "berry": 6,
    "torch": 10,
    "cooked_berry": 16,
    "bread": 36,
    "ration": 38,
    "hp_potion": 54,
    "stamina_potion": 92,
}

SHOP_CATEGORIES: dict[str, str] = {
    "dirt": "material",
    "sand": "material",
    "snow": "material",
    "cobblestone": "material",
    "wood_log": "material",
    "fiber": "material",
    "wheat_seed": "material",
    "wheat": "material",
    "coal": "material",
    "copper_ore": "material",
    "iron_ore": "material",
    "slime_gel": "material",
    "raw_meat": "material",
    "raw_fish": "material",
    "crystal_shard": "material",
    "berry": "consumable",
    "torch": "consumable",
    "cooked_berry": "consumable",
    "bread": "consumable",
    "ration": "consumable",
    "hp_potion": "consumable",
    "stamina_potion": "consumable",
}

# 계층 1A: 기존 73종 원형 가격표(절대 불변) + 선행 채집 40종 기준가
# 원목 3종(pine/frost/crystal)은 wood_log(4) 및 판자 4장(4)과 동일하게 4로 정합 유지
BASE_SELL_PRICES: dict[str, int] = {
    # 채집 원자재 16종
    "dirt": 1,
    "sand": 2,
    "snow": 2,
    "cobblestone": 2,
    "wood_log": 4,
    "fiber": 3,
    "wheat_seed": 3,
    "wheat": 4,
    "berry": 2,
    "coal": 4,
    "copper_ore": 8,
    "iron_ore": 12,
    "slime_gel": 7,
    "raw_meat": 6,
    "raw_fish": 6,
    "crystal_shard": 25,
    # 시작 목재 도구/무기 3종
    "wood_sword": 5,
    "wood_pickaxe": 5,
    "wood_axe": 5,
    # 기존 제작 생산품 54종(절대 불변)
    "planks": 1,
    "wood_stick": 1,
    "bridge_plank": 1,
    "torch": 2,
    "campfire": 23,
    "workbench": 5,
    "hoe": 5,
    "fishing_rod": 15,
    "farmland_plot": 2,
    "furnace": 20,
    "chest": 10,
    "cooking_pot": 23,
    "alchemy_bench": 85,
    "wood_wall": 1,
    "stone_wall": 3,
    "wood_door": 8,
    "wood_stairs": 1,
    "arrow_turret": 63,
    "spike_trap": 16,
    "slow_trap": 13,
    "crystal_block": 125,
    "rail_track": 7,
    "minecart": 135,
    "rowboat": 10,
    "waypoint_obelisk": 200,
    "copper_ingot": 15,
    "iron_ingot": 20,
    "cooked_meat": 8,
    "cooked_berry": 5,
    "ration": 15,
    "cooked_fish": 8,
    "bread": 15,
    "berry_jam": 13,
    "hearty_stew": 25,
    "hp_potion": 23,
    "stamina_potion": 44,
    "power_elixir": 91,
    "stone_sword": 10,
    "stone_pickaxe": 10,
    "wood_bow": 17,
    "copper_sword": 61,
    "copper_pickaxe": 61,
    "copper_armor": 105,
    "iron_sword": 81,
    "iron_axe": 81,
    "iron_pickaxe": 81,
    "crystal_sword": 217,
    "crystal_staff": 166,
    "leather_armor": 38,
    "iron_armor": 156,
    "crystal_armor": 273,
    "forest_totem": 88,
    "mountain_core": 151,
    "crystal_sigil": 338,
    # 신규 광석 8종
    "tin_ore": 7,
    "silver_ore": 14,
    "frost_iron_ore": 16,
    "obsidian_ore": 22,
    "amber_ore": 11,
    "ancient_gold_ore": 26,
    "rune_stone_ore": 30,
    "aether_ore": 36,
    # 신규 원목 3종 (설치-채굴 드랍 가치 == 판매가, 판자 4장 변환 무손실)
    "pine_log": 4,
    "frost_log": 4,
    "crystal_log": 4,
    # 신규 약초 8종
    "herb_sunleaf": 4,
    "herb_briar": 5,
    "herb_moonshroom": 6,
    "herb_frostmint": 7,
    "herb_sulfurmoss": 8,
    "herb_crystallotus": 10,
    "herb_starflower": 9,
    "herb_bloodthorn": 12,
    # 신규 작물 씨앗 5종
    "carrot_seed": 3,
    "potato_seed": 3,
    "pumpkin_seed": 4,
    "frostberry_seed": 5,
    "crystal_herb_seed": 8,
    # 신규 수확 작물 5종
    "carrot": 5,
    "potato": 5,
    "pumpkin": 8,
    "frostberry": 9,
    "crystal_herb": 14,
    # 신규 어종 8종 + 인양물 3종
    "river_trout": 8,
    "forest_carp": 9,
    "golden_crucian": 15,
    "glacier_salmon": 12,
    "frost_cod": 12,
    "crystal_eel": 16,
    "night_catfish": 10,
    "void_koi": 22,
    "sunken_pouch": 18,
    "ancient_pearl": 32,
    "rune_fragment": 35,
    # 계층 1B: 비제작 몬스터 전리품·보스 드랍·고정 연료·드랍 전용 장비/소모품
    "charcoal": 5,
    "bat_wing": 6,
    "boar_tusk": 7,
    "goblin_cloth": 8,
    "wolf_pelt": 9,
    "toxic_mucus": 8,
    "spider_silk": 10,
    "treant_bark": 12,
    "frost_pelt": 14,
    "yeti_fur": 16,
    "magma_shard": 18,
    "prism_shard": 24,
    "rune_dust": 22,
    "shadow_cloth": 24,
    "void_essence": 28,
    "warlord_seal": 45,
    "bloodwolf_fang": 48,
    "arachne_gland": 46,
    "elder_heartwood": 55,
    "frost_tyrant_pelt": 65,
    "obsidian_core": 75,
    "arbiter_prism": 85,
    "ancient_rune_core": 95,
    "frostwyrm_scale": 140,
    "obsidian_heart": 150,
    "rare_boss_trophy": 250,
    "architect_aether_blade": 520,
}

# 수확량 보너스(harvest_yield_bonus) 허용 천연 비설치 채집 블록 화이트리스트 (DBG-F036)
HARVEST_YIELD_ELIGIBLE_BLOCKS: frozenset[BlockId] = frozenset({
    BlockId.COAL_ORE,
    BlockId.COPPER_ORE,
    BlockId.IRON_ORE,
    BlockId.CRYSTAL_ORE,
    BlockId.TIN_ORE,
    BlockId.SILVER_ORE,
    BlockId.FROST_IRON_ORE,
    BlockId.OBSIDIAN_ORE,
    BlockId.AMBER_ORE,
    BlockId.ANCIENT_GOLD_ORE,
    BlockId.RUNE_STONE_ORE,
    BlockId.AETHER_ORE,
    BlockId.FLOWER_PATCH,
    BlockId.BERRY_BUSH,
    BlockId.HERB_SUNLEAF,
    BlockId.HERB_BRIAR,
    BlockId.HERB_MOONSHROOM,
    BlockId.HERB_FROSTMINT,
    BlockId.HERB_SULFURMOSS,
    BlockId.HERB_CRYSTALLOTUS,
    BlockId.HERB_STARFLOWER,
    BlockId.HERB_BLOODTHORN,
})


def compute_min_acquisition_costs(harvest_yield_bonus: float = 0.0) -> dict[str, Fraction]:
    """정확한 유리수 Bellman-Ford로 상점 도달 가능 품목의 최소 취득원가를 계산한다."""
    hyb_clean = max(0.0, float(harvest_yield_bonus)) if not isinstance(harvest_yield_bonus, bool) else 0.0
    hyb_frac = Fraction(str(hyb_clean)) if math.isfinite(hyb_clean) else Fraction(0, 1)
    min_acq: dict[str, Fraction] = {
        iid: Fraction(price, 1) for iid, price in SHOP_BUY_PRICES.items()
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
                eff_bonus = hyb_frac if idef.place_block_id in HARVEST_YIELD_ELIGIBLE_BLOCKS else Fraction(0, 1)
                eff_qty = Fraction(bdef.drop_qty, 1) + eff_bonus
                unit_cost = min_acq[iid] / eff_qty
                if bdef.drop_item not in min_acq or unit_cost < min_acq[bdef.drop_item]:
                    min_acq[bdef.drop_item] = unit_cost
                    changed = True
        if not changed:
            break
    return min_acq


def _build_sell_prices() -> dict[str, int]:
    """2계층(기준가 + 레시피 DAG 위상 계산) 제로-차익거래 판매가 테이블을 결정론적으로 생성한다."""
    min_acq = compute_min_acquisition_costs()
    by_output: dict[str, list[Any]] = {}
    for recipe in RECIPES:
        by_output.setdefault(recipe.output_item, []).append(recipe)

    prices: dict[str, int] = dict(BASE_SELL_PRICES)
    for _ in range(len(ITEMS) + 10):
        progress = False
        for out_id, recipe_list in by_output.items():
            if out_id in prices or out_id in PROTECTED_ITEMS:
                continue
            if not all(all(ing in prices for ing, _ in r.ingredients) for r in recipe_list):
                continue
            lo_exact = max(
                sum((Fraction(prices[ing] * q, 1) for ing, q in r.ingredients), Fraction(0, 1))
                / Fraction(r.output_qty, 1)
                for r in recipe_list
            )
            lo_int = max(1, math.ceil(lo_exact))
            hi_strict: list[Fraction] = []
            hi_cap75: list[Fraction] = []
            if out_id in min_acq:
                hi_strict.append(min_acq[out_id])
                hi_cap75.append(min_acq[out_id] * Fraction(3, 4))
            for r in recipe_list:
                if all(ing in min_acq for ing, _ in r.ingredients):
                    ing_acq = (
                        sum((min_acq[ing] * q for ing, q in r.ingredients), Fraction(0, 1))
                        / Fraction(r.output_qty, 1)
                    )
                    hi_strict.append(ing_acq)
                    hi_cap75.append(ing_acq * Fraction(3, 4))
            target = max(lo_int, int(round(float(lo_exact) * _CRAFT_TARGET_MARGIN)))
            if hi_strict:
                strict_lim = min(hi_strict)
                hi_int = (strict_lim.numerator - 1) // strict_lim.denominator
                cap75_int = math.floor(min(hi_cap75))
                if cap75_int >= lo_int:
                    target = min(target, cap75_int)
                else:
                    target = min(target, hi_int)
            prices[out_id] = max(lo_int, target)
            progress = True
        if not progress:
            break

    # 비보호 신규 아이템 누락 방지 폴백 (모든 비보호 아이템 > 0 보장)
    for iid in ITEMS:
        if iid not in prices and iid not in PROTECTED_ITEMS:
            prices[iid] = 1
    return prices


# 상점 판매 가능 품목 374종 (보호 아이템 6종 제외 전 ITEMS 380종 1:1 분할)
# 불변식: set(SELL_PRICES) | PROTECTED_ITEMS == set(ITEMS) (374 + 6 = 380)
SELL_PRICES: dict[str, int] = _build_sell_prices()


def verify_zero_arbitrage(harvest_yield_bonus: float = 1.0) -> tuple[float, int, int]:
    """전체 아이템·레시피·블록 드랍(수확 보너스 0.0 및 1.0 포함)에 대한 유리수 Bellman-Ford 무차익거래 불변식을 검증한다."""
    if set(SELL_PRICES) | set(PROTECTED_ITEMS) != set(ITEMS):
        raise AssertionError("SELL_PRICES | PROTECTED_ITEMS must equal ITEMS")
    if set(SELL_PRICES) & set(PROTECTED_ITEMS):
        raise AssertionError("SELL_PRICES and PROTECTED_ITEMS must be disjoint")
    placeable_blocks = {
        idef.place_block_id for idef in ITEMS.values() if idef.place_block_id is not None
    }
    overlap = placeable_blocks & HARVEST_YIELD_ELIGIBLE_BLOCKS
    if overlap:
        raise AssertionError(f"placeable blocks must not receive harvest_yield_bonus: {sorted(b.name for b in overlap)}")

    hyb_hi = max(0.0, float(harvest_yield_bonus)) if not isinstance(harvest_yield_bonus, bool) else 1.0
    if not math.isfinite(hyb_hi):
        hyb_hi = 1.0
    hyb_scenarios = (0.0,) if hyb_hi == 0.0 else (0.0, hyb_hi)

    margins: list[float] = []
    for hyb in hyb_scenarios:
        hyb_frac = Fraction(str(hyb))
        min_acq = compute_min_acquisition_costs(harvest_yield_bonus=hyb)
        for iid, buy_p in SHOP_BUY_PRICES.items():
            sell_p = SELL_PRICES[iid]
            if sell_p <= 0 or sell_p >= buy_p or (sell_p / buy_p) > 0.72:
                raise AssertionError(f"shop spread violation: {iid} ({sell_p}/{buy_p})")
        for iid, acq in min_acq.items():
            if iid in SELL_PRICES and Fraction(SELL_PRICES[iid], 1) >= acq:
                raise AssertionError(
                    f"acquisition arbitrage violation (hyb={hyb}): {iid} (sell={SELL_PRICES[iid]} >= acq={acq})"
                )
        scenario_margins: list[float] = []
        for recipe in RECIPES:
            if recipe.output_item in PROTECTED_ITEMS:
                continue
            out_sell = Fraction(SELL_PRICES[recipe.output_item] * recipe.output_qty, 1)
            ing_sell = sum((Fraction(SELL_PRICES[ing] * q, 1) for ing, q in recipe.ingredients), Fraction(0, 1))
            if out_sell < ing_sell:
                raise AssertionError(f"negative craft margin: {recipe.recipe_id}")
            scenario_margins.append(float(out_sell / ing_sell))
            if all(ing in min_acq for ing, _ in recipe.ingredients):
                ing_acq = sum((min_acq[ing] * q for ing, q in recipe.ingredients), Fraction(0, 1))
                if out_sell >= ing_acq:
                    raise AssertionError(f"recipe arbitrage violation (hyb={hyb}): {recipe.recipe_id}")
        for iid, idef in ITEMS.items():
            if idef.place_block_id is None:
                continue
            bdef = BLOCKS[idef.place_block_id]
            eff_bonus = hyb_frac if idef.place_block_id in HARVEST_YIELD_ELIGIBLE_BLOCKS else Fraction(0, 1)
            ev = Fraction(0, 1)
            if bdef.drop_item and bdef.drop_item in SELL_PRICES:
                ev += Fraction(SELL_PRICES[bdef.drop_item], 1) * (Fraction(bdef.drop_qty, 1) + eff_bonus)
            for bi, bq, prob in bdef.bonus_drops:
                if bi in SELL_PRICES:
                    ev += Fraction(SELL_PRICES[bi] * bq, 1) * Fraction(str(prob))
            if ev > Fraction(SELL_PRICES[iid], 1):
                raise AssertionError(f"block drop value exceeds sell_price (hyb={hyb}): {iid}")
            if iid in min_acq and ev >= min_acq[iid]:
                raise AssertionError(f"block place/mine arbitrage violation (hyb={hyb}): {iid}")
        margins = scenario_margins

    med_margin = median(margins)
    if not (1.20 <= med_margin <= 1.35):
        raise AssertionError(f"median craft margin out of range: {med_margin:.4f}")
    return med_margin, len(SELL_PRICES), len(margins)


def _is_finite_real(v: object) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError, OverflowError):
        return False


def _validate_qty(qty: Any) -> int | None:
    if isinstance(qty, bool) or not isinstance(qty, int):
        return None
    if qty <= 0 or qty > MAX_TRADE_QTY:
        return None
    return qty


def _safe_gold(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(0, min(MAX_GOLD, value))


def shop_catalog() -> list[ShopEntry]:
    """도시 상점의 전체 구매 가능 품목 목록을 결정론적 순서로 반환한다."""
    return [
        ShopEntry(
            item_id=item_id,
            category=SHOP_CATEGORIES[item_id],
            buy_price=buy_price,
            sell_price=SELL_PRICES[item_id],
        )
        for item_id, buy_price in SHOP_BUY_PRICES.items()
    ]


def shop_sell_price(item_id: Any) -> int:
    """아이템 1개당 상점 판매 가격을 반환한다(판매 불가·보호·미등록 품목은 0)."""
    if not isinstance(item_id, str) or item_id in PROTECTED_ITEMS or item_id not in ITEMS:
        return 0
    return SELL_PRICES.get(item_id, 0)


def find_nearby_shop_settlement(sim: SimulationEngine) -> Any | None:
    """플레이어가 거래 가능한 도시 상점(시설/상인 NPC 또는 열린 SHOP 모달의 도시 안전지대)에 있는지 판정한다."""
    if sim.mode not in (GameMode.PLAYING, GameMode.SHOP):
        return None
    if not _is_finite_real(sim.player.hp) or float(sim.player.hp) <= 0.0:
        return None
    p = sim.player.pos
    if not (_is_finite_real(p.x) and _is_finite_real(p.y) and _is_finite_real(p.z)):
        return None
    px, py, pz = float(p.x), float(p.y), float(p.z)
    if max(abs(px), abs(py), abs(pz)) > _MAX_SHOP_COORD:
        return None

    plan = getattr(sim.world, "settlement_plan", None)
    if plan is None:
        return None

    best_rec: Any | None = None
    best_dist = SHOP_INTERACT_RADIUS + 1e-6

    for rec in plan.settlements:
        if not rec.has_shop:
            continue
        for fac in rec.facilities:
            if fac.kind != "shop":
                continue
            if abs(float(fac.y) - py) > SHOP_INTERACT_MAX_DY:
                continue
            d = math.hypot((fac.x + 0.5) - px, (fac.z + 0.5) - pz)
            if d <= SHOP_INTERACT_RADIUS and d < best_dist:
                best_dist = d
                best_rec = rec
        for bp in rec.npcs:
            if bp.facility_kind != "shop":
                continue
            if abs(float(bp.y) - py) > SHOP_INTERACT_MAX_DY:
                continue
            d = math.hypot(float(bp.x) - px, float(bp.z) - pz)
            if d <= SHOP_INTERACT_RADIUS and d < best_dist:
                best_dist = d
                best_rec = rec

    npcs = getattr(sim, "npcs", None)
    if isinstance(npcs, dict):
        for npc in npcs.values():
            if getattr(npc, "facility_kind", "") != "shop":
                continue
            rec = plan.settlement_by_id.get(npc.settlement_id)
            if rec is None or not rec.has_shop:
                continue
            if not (_is_finite_real(npc.pos.x) and _is_finite_real(npc.pos.y) and _is_finite_real(npc.pos.z)):
                continue
            if abs(float(npc.pos.y) - py) > SHOP_INTERACT_MAX_DY:
                continue
            d = math.hypot(float(npc.pos.x) - px, float(npc.pos.z) - pz)
            if d <= SHOP_INTERACT_RADIUS and d < best_dist:
                best_dist = d
                best_rec = rec

    if best_rec is not None:
        return best_rec

    if sim.mode == GameMode.SHOP:
        active_sid = getattr(sim, "active_settlement_id", None)
        if isinstance(active_sid, str) and active_sid:
            active_rec = plan.settlement_by_id.get(active_sid)
            if active_rec is not None and active_rec.has_shop:
                cur_sz = plan.safe_zone_at(px, pz)
                if cur_sz is not None and cur_sz.settlement_id == active_rec.settlement_id:
                    return active_rec

    return None


def shop_buy(
    sim: SimulationEngine,
    item_id: str,
    qty: int = 1,
) -> tuple[ActionResult, list[GameEvent]]:
    """도시 상점에서 아이템을 원자적으로 구매한다(인벤토리 만석 시 완전 롤백)."""
    events: list[GameEvent] = []
    if find_nearby_shop_settlement(sim) is None:
        return ActionResult(False, "toast.shop_not_nearby"), events
    if not isinstance(item_id, str) or item_id not in SHOP_BUY_PRICES or item_id not in ITEMS:
        return ActionResult(False, "toast.shop_not_buyable"), events
    valid_qty = _validate_qty(qty)
    if valid_qty is None:
        return ActionResult(False, "toast.shop_invalid_qty"), events

    cur_gold = _safe_gold(sim.player.gold)
    sim.player.gold = cur_gold
    total_cost = SHOP_BUY_PRICES[item_id] * valid_qty
    if cur_gold < total_cost:
        return ActionResult(False, "toast.not_enough_gold"), events

    inv = sim.inventory
    hb_snap = [ItemStack(s.item_id, s.quantity) if s is not None else None for s in inv.hotbar]
    bp_snap = [ItemStack(s.item_id, s.quantity) if s is not None else None for s in inv.backpack]
    leftover = inv.add_item(item_id, valid_qty)
    if leftover > 0:
        inv.hotbar[:] = hb_snap
        inv.backpack[:] = bp_snap
        events.append(make_event(EventKind.TOAST, text=tr("toast.inv_full")))
        return ActionResult(False, "toast.inv_full"), events

    sim.player.gold = cur_gold - total_cost
    events.append(make_event(EventKind.PICKUP, item_id=item_id, qty=valid_qty))
    events.append(
        make_event(
            EventKind.TOAST,
            text=tr("toast.shop_bought", name=tr(ITEMS[item_id].name_key), qty=valid_qty, cost=total_cost),
        )
    )
    return (
        ActionResult(
            True,
            data={"item_id": item_id, "qty": valid_qty, "cost": total_cost, "gold": sim.player.gold},
        ),
        events,
    )


def shop_sell(
    sim: SimulationEngine,
    item_id: str,
    qty: int = 1,
) -> tuple[ActionResult, list[GameEvent]]:
    """도시 상점에 보유 아이템(장착 슬롯 제외)을 원자적으로 판매한다."""
    events: list[GameEvent] = []
    if find_nearby_shop_settlement(sim) is None:
        return ActionResult(False, "toast.shop_not_nearby"), events
    unit_price = shop_sell_price(item_id)
    if unit_price <= 0:
        return ActionResult(False, "toast.shop_not_sellable"), events
    valid_qty = _validate_qty(qty)
    if valid_qty is None:
        return ActionResult(False, "toast.shop_invalid_qty"), events

    if sim.inventory.count_item(item_id) < valid_qty:
        return ActionResult(False, "toast.shop_not_enough_items"), events

    cur_gold = _safe_gold(sim.player.gold)
    sim.player.gold = cur_gold
    revenue = unit_price * valid_qty
    if cur_gold >= MAX_GOLD or cur_gold + revenue > MAX_GOLD:
        return ActionResult(False, "toast.gold_limit"), events

    if not sim.inventory.remove_item(item_id, valid_qty):
        return ActionResult(False, "toast.shop_not_enough_items"), events

    sim.player.gold = cur_gold + revenue
    actual_revenue = revenue
    events.append(
        make_event(
            EventKind.TOAST,
            text=tr("toast.shop_sold", name=tr(ITEMS[item_id].name_key), qty=valid_qty, revenue=actual_revenue),
        )
    )
    return (
        ActionResult(
            True,
            data={"item_id": item_id, "qty": valid_qty, "revenue": actual_revenue, "gold": sim.player.gold},
        ),
        events,
    )
