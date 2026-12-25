"""인벤토리(27칸)·핫바(9칸)·장비(3칸)·보관함(18칸) 관리.

Spec: spec.md §10, §12
"""

from __future__ import annotations

import math
from typing import Any

from voxel_frontier.core.types import CHEST_SIZE, HOTBAR_SIZE, INVENTORY_SIZE, ItemStack
from voxel_frontier.data.catalog import ITEMS, STARTER_HOTBAR


class InventoryState:
    def __init__(self) -> None:
        self.hotbar: list[ItemStack | None] = [None] * HOTBAR_SIZE
        self.backpack: list[ItemStack | None] = [None] * INVENTORY_SIZE
        # 장착 슬롯: weapon | tool | armor
        self.equipment: dict[str, ItemStack | None] = {
            "weapon": None,
            "tool": None,
            "armor": None,
        }

    def fill_starter_kit(self) -> None:
        for i, (item_id, qty) in enumerate(STARTER_HOTBAR):
            if i < HOTBAR_SIZE:
                self.hotbar[i] = ItemStack(item_id, qty)

    def _all_storage_lists(self) -> tuple[list[ItemStack | None], list[ItemStack | None]]:
        return self.hotbar, self.backpack

    def _get_container(self, container_name: str) -> list[ItemStack | None] | None:
        if container_name == "hotbar":
            return self.hotbar
        if container_name == "backpack":
            return self.backpack
        return None

    def count_item(self, item_id: str) -> int:
        total = 0
        for slot in self.hotbar:
            if slot and slot.item_id == item_id:
                total += slot.quantity
        for slot in self.backpack:
            if slot and slot.item_id == item_id:
                total += slot.quantity
        return total

    def add_item(self, item_id: str, quantity: int) -> int:
        """인벤토리에 추가하고 넣지 못한 잔여 수량을 반환한다."""
        if isinstance(quantity, bool):
            return int(quantity)
        if not isinstance(quantity, int) or quantity <= 0:
            return quantity if isinstance(quantity, int) else 0
        if item_id not in ITEMS:
            return quantity
        max_stack = ITEMS[item_id].max_stack
        remaining = quantity

        # 1) 기존 스택 채우기 (핫바 우선)
        for container in self._all_storage_lists():
            for slot in container:
                if remaining <= 0:
                    return 0
                if slot and slot.item_id == item_id and slot.quantity < max_stack:
                    add = min(remaining, max_stack - slot.quantity)
                    slot.quantity += add
                    remaining -= add

        # 2) 빈 슬롯 채우기 (핫바 우선)
        for container in self._all_storage_lists():
            for i, slot in enumerate(container):
                if remaining <= 0:
                    return 0
                if slot is None:
                    add = min(remaining, max_stack)
                    container[i] = ItemStack(item_id, add)
                    remaining -= add

        return remaining

    def remove_item(self, item_id: str, quantity: int) -> bool:
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            return False
        if self.count_item(item_id) < quantity:
            return False
        remaining = quantity
        for container in self._all_storage_lists():
            for i, slot in enumerate(container):
                if remaining <= 0:
                    return True
                if slot and slot.item_id == item_id:
                    take = min(remaining, slot.quantity)
                    slot.quantity -= take
                    remaining -= take
                    if slot.quantity <= 0:
                        container[i] = None
        return remaining == 0

    def consume_slot(self, container_name: str, index: int, qty: int = 1) -> bool:
        if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
            return False
        container = self._get_container(container_name)
        if container is None or not (0 <= index < len(container)):
            return False
        slot = container[index]
        if slot is None or slot.quantity < qty:
            return False
        slot.quantity -= qty
        if slot.quantity <= 0:
            container[index] = None
        return True

    def swap_or_equip(self, source_container: str, index: int, target_container: str | None = None, target_index: int | None = None) -> bool:
        src = self._get_container(source_container)
        if src is None or not (0 <= index < len(src)):
            return False
        item = src[index]
        if target_container is not None and target_index is not None:
            dst = self._get_container(target_container)
            if dst is None or not (0 <= target_index < len(dst)):
                return False
            src[index], dst[target_index] = dst[target_index], src[index]
            return True

        if item is None:
            return False
        idef = ITEMS.get(item.item_id)
        if idef is None:
            return False
        # 방어구/도구/무기 클릭 시 장착 슬롯과 교체
        equip_slot: str | None = None
        if idef.kind == "armor":
            equip_slot = "armor"
        elif idef.kind == "tool_pickaxe":
            equip_slot = "tool"
        elif idef.kind.startswith("weapon_"):
            equip_slot = "weapon"

        if equip_slot is not None:
            prev = self.equipment[equip_slot]
            self.equipment[equip_slot] = item
            src[index] = prev
            return True

        # 핫바 ↔ 백팩 자동 이동
        dst_list = self.backpack if source_container == "hotbar" else self.hotbar
        for i, dslot in enumerate(dst_list):
            if dslot is None:
                dst_list[i] = item
                src[index] = None
                return True
        return False

    def unequip(self, slot_key: str) -> bool:
        """장착 슬롯 아이템을 백팩(우선) 또는 핫바의 첫 빈 칸으로 해제한다."""
        if slot_key not in self.equipment:
            return False
        item = self.equipment[slot_key]
        if item is None:
            return False
        for dst_list in (self.backpack, self.hotbar):
            for i, dslot in enumerate(dst_list):
                if dslot is None:
                    dst_list[i] = item
                    self.equipment[slot_key] = None
                    return True
        return False

    def extract_death_drop(self, ratio: float = 0.35) -> list[ItemStack]:
        """소프트코어 사망 페널티: 장착 슬롯 제외 스택 가능 자원(resource/block/food)의 일부를 추출."""
        if isinstance(ratio, (bool, str, bytes, bytearray)):
            safe_ratio = 0.0
        else:
            try:
                raw_ratio = float(ratio)
            except (TypeError, ValueError, OverflowError):
                raw_ratio = 0.0
            safe_ratio = max(0.0, min(1.0, raw_ratio)) if math.isfinite(raw_ratio) else 0.0
        if safe_ratio <= 0.0:
            return []
        dropped: list[ItemStack] = []
        # trophy 종류(보스 증표)는 drop_kinds에서 제외되어 사망 시 소실되지 않는다.
        drop_kinds = {"resource", "block", "food"}
        for container in self._all_storage_lists():
            for i, slot in enumerate(container):
                if slot is None:
                    continue
                idef = ITEMS.get(slot.item_id)
                if idef is None or idef.kind not in drop_kinds:
                    continue
                if slot.quantity < 2:
                    continue
                drop_qty = max(1, math.floor(slot.quantity * safe_ratio))
                slot.quantity -= drop_qty
                dropped.append(ItemStack(slot.item_id, drop_qty))
                if slot.quantity <= 0:
                    container[i] = None
        return dropped

    def armor_defense(self) -> int:
        armor = self.equipment.get("armor")
        if not armor:
            return 0
        idef = ITEMS.get(armor.item_id)
        return idef.defense if idef else 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "hotbar": [s.to_dict() if s else None for s in self.hotbar],
            "backpack": [s.to_dict() if s else None for s in self.backpack],
            "equipment": {k: (v.to_dict() if v else None) for k, v in self.equipment.items()},
        }

    @staticmethod
    def _sanitize_stack(raw: Any) -> ItemStack | None:
        st = ItemStack.from_dict(raw)
        if st is None:
            return None
        idef = ITEMS.get(st.item_id)
        if idef is None:
            return None
        st.quantity = max(1, min(idef.max_stack, st.quantity))
        return st

    @staticmethod
    def _is_equip_compatible(slot_key: str, kind: str) -> bool:
        if slot_key == "weapon":
            return kind.startswith("weapon_")
        if slot_key == "tool":
            return kind == "tool_pickaxe"
        if slot_key == "armor":
            return kind == "armor"
        return False

    @staticmethod
    def from_dict(data: dict[str, Any]) -> InventoryState:
        inv = InventoryState()
        if not isinstance(data, dict):
            return inv
        raw_hb = data.get("hotbar", [])
        if isinstance(raw_hb, list):
            for i, raw in enumerate(raw_hb[:HOTBAR_SIZE]):
                inv.hotbar[i] = InventoryState._sanitize_stack(raw)
        raw_bp = data.get("backpack", [])
        if isinstance(raw_bp, list):
            for i, raw in enumerate(raw_bp[:INVENTORY_SIZE]):
                inv.backpack[i] = InventoryState._sanitize_stack(raw)
        eq = data.get("equipment", {})
        if isinstance(eq, dict):
            for key in ("weapon", "tool", "armor"):
                st = InventoryState._sanitize_stack(eq.get(key))
                if st is not None and not InventoryState._is_equip_compatible(key, ITEMS[st.item_id].kind):
                    st = None
                inv.equipment[key] = st
        return inv


def make_empty_chest() -> list[ItemStack | None]:
    return [None] * CHEST_SIZE


def transfer_to_chest(inv: InventoryState, container_name: str, slot_idx: int, chest: list[ItemStack | None]) -> bool:
    src = inv._get_container(container_name)
    if src is None or not (0 <= slot_idx < len(src)):
        return False
    stack = src[slot_idx]
    if stack is None or isinstance(stack.quantity, bool):
        return False
    try:
        qty_finite = math.isfinite(stack.quantity)
    except (TypeError, ValueError, OverflowError):
        return False
    if not qty_finite or stack.quantity <= 0:
        return False
    idef = ITEMS.get(stack.item_id)
    if idef is None:
        return False
    max_stack = idef.max_stack
    transferred = False
    for cs in chest:
        if cs and cs.item_id == stack.item_id and cs.quantity < max_stack:
            add = min(stack.quantity, max_stack - cs.quantity)
            cs.quantity += add
            stack.quantity -= add
            transferred = True
            if stack.quantity <= 0:
                src[slot_idx] = None
                return True
    for i, cs in enumerate(chest):
        if cs is None:
            chest[i] = ItemStack(stack.item_id, stack.quantity)
            src[slot_idx] = None
            return True
    return transferred


def transfer_from_chest(chest: list[ItemStack | None], chest_idx: int, inv: InventoryState) -> bool:
    if not (0 <= chest_idx < len(chest)):
        return False
    stack = chest[chest_idx]
    if stack is None:
        return False
    leftover = inv.add_item(stack.item_id, stack.quantity)
    if leftover == stack.quantity:
        return False
    if leftover <= 0:
        chest[chest_idx] = None
    else:
        stack.quantity = leftover
    return True
