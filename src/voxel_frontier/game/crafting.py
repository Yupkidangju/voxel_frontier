"""제작 레시피 검증 및 실행 (작업대/용광로 근접 조건 포함).

Spec: spec.md §10 제작, §14 레시피
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from voxel_frontier.core.types import ActionResult, ItemStack
from voxel_frontier.data.catalog import ITEMS, RECIPE_MAP, STRUCTURES, RecipeDef
from voxel_frontier.game.inventory import InventoryState


@dataclass(frozen=True, slots=True)
class CraftAvailability:
    """레시피 제작 가능 여부 및 부족한 시설·재료 진단 결과."""

    ok: bool
    missing_station: str | None
    missing_items: dict[str, tuple[int, int]]


def _valid_station_ids() -> frozenset[str]:
    return frozenset(sid for sid, sdef in STRUCTURES.items() if sdef.is_station)


def _is_valid_count(count: Any) -> bool:
    """제작 수량이 bool을 제외한 양의 정수인지 검증한다."""
    return isinstance(count, int) and not isinstance(count, bool) and count > 0


def _filter_station_ids(near_stations: Collection[str] | None, station_ids: frozenset[str]) -> frozenset[str]:
    if near_stations is None or isinstance(near_stations, (str, bytes, bytearray, Mapping)):
        return frozenset()
    return frozenset(s for s in near_stations if isinstance(s, str) and s in station_ids)


STATION_TOAST_KEYS: dict[str, str] = {
    "workbench": "toast.need_workbench",
    "furnace": "toast.need_furnace",
    "cooking_pot": "toast.need_cooking_pot",
    "alchemy_bench": "toast.need_alchemy_bench",
    "smithy_anvil": "toast.need_smithy_anvil",
    "loom_tannery": "toast.need_loom_tannery",
    "rune_altar": "toast.need_rune_altar",
}


def _resolve_near_stations(
    near_workbench: bool,
    near_furnace: bool,
    near_cooking_pot: bool,
    near_alchemy_bench: bool,
    near_stations: Collection[str] | None,
    near_smithy_anvil: bool = False,
    near_loom_tannery: bool = False,
    near_rune_altar: bool = False,
) -> frozenset[str]:
    station_ids = _valid_station_ids()
    if near_stations is not None:
        return _filter_station_ids(near_stations, station_ids)
    active: set[str] = set()
    if near_workbench and "workbench" in station_ids:
        active.add("workbench")
    if near_furnace and "furnace" in station_ids:
        active.add("furnace")
    if near_cooking_pot and "cooking_pot" in station_ids:
        active.add("cooking_pot")
    if near_alchemy_bench and "alchemy_bench" in station_ids:
        active.add("alchemy_bench")
    if near_smithy_anvil and "smithy_anvil" in station_ids:
        active.add("smithy_anvil")
    if near_loom_tannery and "loom_tannery" in station_ids:
        active.add("loom_tannery")
    if near_rune_altar and "rune_altar" in station_ids:
        active.add("rune_altar")
    return frozenset(active)


def craft_availability(
    inv: InventoryState,
    recipe: RecipeDef,
    near_stations: Collection[str] | None = None,
    count: int = 1,
) -> CraftAvailability:
    """시설 조건과 모든 재료의 보유/필요 수량을 단락 평가 없이 동시에 집계한다."""
    station_ids = _valid_station_ids()
    stations = _filter_station_ids(near_stations, station_ids)
    missing_station: str | None = None
    if recipe.station is not None:
        if recipe.station not in station_ids or recipe.station not in stations:
            missing_station = recipe.station

    missing_items: dict[str, tuple[int, int]] = {}
    if not _is_valid_count(count):
        return CraftAvailability(ok=False, missing_station=missing_station, missing_items=missing_items)

    for ing_id, ing_qty in recipe.ingredients:
        required = ing_qty * count
        owned = inv.count_item(ing_id)
        if owned < required:
            missing_items[ing_id] = (owned, required)

    ok = missing_station is None and not missing_items
    return CraftAvailability(ok=ok, missing_station=missing_station, missing_items=missing_items)


def can_craft(
    recipe: RecipeDef,
    inv: InventoryState,
    near_workbench: bool = False,
    near_furnace: bool = False,
    count: int = 1,
    near_cooking_pot: bool = False,
    near_alchemy_bench: bool = False,
    *,
    near_smithy_anvil: bool = False,
    near_loom_tannery: bool = False,
    near_rune_altar: bool = False,
    near_stations: Collection[str] | None = None,
) -> ActionResult:
    """제작 가능 여부를 ActionResult로 반환한다(기존 UI/호출자 계약 유지)."""
    if not _is_valid_count(count):
        return ActionResult(False, "toast.no_materials")
    stations = _resolve_near_stations(
        near_workbench,
        near_furnace,
        near_cooking_pot,
        near_alchemy_bench,
        near_stations,
        near_smithy_anvil=near_smithy_anvil,
        near_loom_tannery=near_loom_tannery,
        near_rune_altar=near_rune_altar,
    )
    avail = craft_availability(inv, recipe, near_stations=stations, count=count)
    if avail.missing_station is not None:
        sdef = STRUCTURES.get(avail.missing_station)
        if sdef is not None and sdef.is_station:
            return ActionResult(False, STATION_TOAST_KEYS.get(avail.missing_station, f"toast.need_{avail.missing_station}"))
        return ActionResult(False, "toast.no_materials")
    if avail.missing_items:
        return ActionResult(False, "toast.no_materials")
    return ActionResult(True)


def execute_craft(
    recipe_id: str,
    inv: InventoryState,
    near_workbench: bool = False,
    near_furnace: bool = False,
    count: int = 1,
    near_cooking_pot: bool = False,
    near_alchemy_bench: bool = False,
    *,
    near_smithy_anvil: bool = False,
    near_loom_tannery: bool = False,
    near_rune_altar: bool = False,
    near_stations: Collection[str] | None = None,
) -> ActionResult:
    if not _is_valid_count(count):
        return ActionResult(False, "toast.no_materials")
    recipe = RECIPE_MAP.get(recipe_id)
    if recipe is None:
        return ActionResult(False, "toast.no_materials")
    check = can_craft(
        recipe,
        inv,
        near_workbench,
        near_furnace,
        count=count,
        near_cooking_pot=near_cooking_pot,
        near_alchemy_bench=near_alchemy_bench,
        near_smithy_anvil=near_smithy_anvil,
        near_loom_tannery=near_loom_tannery,
        near_rune_altar=near_rune_altar,
        near_stations=near_stations,
    )
    if not check.ok:
        return check

    out_qty = recipe.output_qty * count
    if recipe.output_item not in ITEMS:
        return ActionResult(False, "toast.no_materials")

    # 트랜잭션 스냅샷: 공간 부족(toast.inv_full) 시 원본 슬롯 위치·수량을 그대로 복원
    hb_snap = [ItemStack(s.item_id, s.quantity) if s is not None else None for s in inv.hotbar]
    bp_snap = [ItemStack(s.item_id, s.quantity) if s is not None else None for s in inv.backpack]

    for ing_id, ing_qty in recipe.ingredients:
        inv.remove_item(ing_id, ing_qty * count)

    leftover = inv.add_item(recipe.output_item, out_qty)
    if leftover > 0:
        inv.hotbar[:] = hb_snap
        inv.backpack[:] = bp_snap
        return ActionResult(False, "toast.inv_full")

    return ActionResult(True, data={"item_id": recipe.output_item, "qty": out_qty})
