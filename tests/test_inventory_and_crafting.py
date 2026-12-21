"""인벤토리·제작 스테이션 조건·롤백·보관함·사망 드랍 테스트."""

from voxel_frontier.game.crafting import execute_craft
from voxel_frontier.game.inventory import (
    InventoryState,
    make_empty_chest,
    transfer_from_chest,
    transfer_to_chest,
)


def test_inventory_stack_and_craft_station_gates():
    inv = InventoryState()
    inv.add_item("wood_log", 2)
    res = execute_craft("craft_planks", inv, near_workbench=False, near_furnace=False)
    assert res.ok and res.data["item_id"] == "planks" and res.data["qty"] == 4
    assert inv.count_item("wood_log") == 1
    assert inv.count_item("planks") == 4

    # 작업대 없이 석검 제작 시 실패
    inv.add_item("cobblestone", 5)
    inv.add_item("wood_stick", 4)
    blocked = execute_craft("craft_stone_sword", inv, near_workbench=False, near_furnace=False)
    assert not blocked.ok and blocked.reason == "toast.need_workbench"

    allowed = execute_craft("craft_stone_sword", inv, near_workbench=True, near_furnace=False)
    assert allowed.ok and inv.count_item("stone_sword") == 1


def test_death_drop_preserves_weapons_and_extracts_35_percent_resources():
    inv = InventoryState()
    inv.add_item("wood_sword", 1)
    inv.add_item("planks", 20)
    dropped = inv.extract_death_drop(0.35)
    assert inv.count_item("wood_sword") == 1
    assert sum(s.quantity for s in dropped if s.item_id == "planks") == 7
    assert inv.count_item("planks") == 13


def test_chest_transfer_roundtrip():
    inv = InventoryState()
    inv.add_item("coal", 10)
    chest = make_empty_chest()
    assert transfer_to_chest(inv, "hotbar", 0, chest) is True
    assert inv.count_item("coal") == 0
    assert transfer_from_chest(chest, 0, inv) is True
    assert inv.count_item("coal") == 10
