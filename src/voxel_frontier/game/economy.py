"""도시 상점 경제 시스템(골드, 제로-차익거래 가격표, 원자적 매매 트랜잭션).

Spec: PROJECT.md §3 F5, §5.3
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING, Any

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.types import ActionResult, GameMode, ItemStack
from voxel_frontier.data.catalog import ITEMS, tr

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import SimulationEngine


MAX_GOLD: int = 1_000_000_000
MAX_TRADE_QTY: int = 999
SHOP_INTERACT_RADIUS: float = 5.0
SHOP_INTERACT_MAX_DY: float = 3.0
_MAX_SHOP_COORD: float = 1e7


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

# 상점 판매 가능 품목 73종(원자재 16 + 시작 목재 장비 3 + 제작 생산품 54)
# 불변식: set(SELL_PRICES) | PROTECTED_ITEMS == set(ITEMS) (73 + 6 = 79)
SELL_PRICES: dict[str, int] = {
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
    # 제작 생산품 54종(원재료 판매합 대비 중앙값 +29% 마진, 상점 구매원가 대비 <= 70.1%)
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
}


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
