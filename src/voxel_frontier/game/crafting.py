"""제작 레시피 검증 및 실행 (작업대/용광로 근접 조건 포함).

Spec: spec.md §10 제작, §14 레시피
"""

from __future__ import annotations

from voxel_frontier.core.types import ActionResult
from voxel_frontier.data.catalog import ITEMS, RECIPE_MAP, RecipeDef
from voxel_frontier.game.inventory import InventoryState


def can_craft(
    recipe: RecipeDef,
    inv: InventoryState,
    near_workbench: bool,
    near_furnace: bool,
    count: int = 1,
    near_cooking_pot: bool = False,
    near_alchemy_bench: bool = False,
) -> ActionResult:
    if count <= 0:
        return ActionResult(False, "toast.no_materials")
    if recipe.station == "workbench" and not near_workbench:
        return ActionResult(False, "toast.need_workbench")
    if recipe.station == "furnace" and not near_furnace:
        return ActionResult(False, "toast.need_furnace")
    if recipe.station == "cooking_pot" and not near_cooking_pot:
        return ActionResult(False, "toast.need_cooking_pot")
    if recipe.station == "alchemy_bench" and not near_alchemy_bench:
        return ActionResult(False, "toast.need_alchemy_bench")
    for ing_id, ing_qty in recipe.ingredients:
        if inv.count_item(ing_id) < ing_qty * count:
            return ActionResult(False, "toast.no_materials")
    return ActionResult(True)


def execute_craft(
    recipe_id: str,
    inv: InventoryState,
    near_workbench: bool,
    near_furnace: bool,
    count: int = 1,
    near_cooking_pot: bool = False,
    near_alchemy_bench: bool = False,
) -> ActionResult:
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
    )
    if not check.ok:
        return check

    out_qty = recipe.output_qty * count
    if recipe.output_item not in ITEMS:
        return ActionResult(False, "toast.no_materials")

    # 재료 차감 전 공간 검사: 간단히 추가 후 잔여 있으면 롤백
    for ing_id, ing_qty in recipe.ingredients:
        inv.remove_item(ing_id, ing_qty * count)

    leftover = inv.add_item(recipe.output_item, out_qty)
    if leftover > 0:
        # 생성된 부분 회수 후 재료 복원
        placed = out_qty - leftover
        if placed > 0:
            inv.remove_item(recipe.output_item, placed)
        for ing_id, ing_qty in recipe.ingredients:
            inv.add_item(ing_id, ing_qty * count)
        return ActionResult(False, "toast.inv_full")

    return ActionResult(True, data={"item_id": recipe.output_item, "qty": out_qty})
