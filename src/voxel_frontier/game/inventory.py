"""인벤토리(54칸)·핫바(9칸)·장비(7슬롯)·보관함(36칸) 관리.

Spec: spec.md §10, §12, docs/design/v0.8.0_expansion_spec.md §2.3, §2.6
"""

from __future__ import annotations

import math
from typing import Any

from voxel_frontier.core.types import (
    CHEST_SIZE,
    EQUIP_SLOTS,
    HOTBAR_SIZE,
    INVENTORY_SIZE,
    ItemStack,
)
from voxel_frontier.data.catalog import (
    ITEMS,
    ItemDef,
    LEGACY_EQUIP_SLOT_ALIASES,
    SET_BONUSES,
    STARTER_HOTBAR,
)

_EQUIP_SLOT_SET: frozenset[str] = frozenset(EQUIP_SLOTS)
_MAX_CRIT_CHANCE: float = 0.60
_MAX_LIFESTEAL: float = 0.25
_MAX_THORNS: float = 0.40
_MIN_SPEED_BONUS: float = -0.50
_MAX_SPEED_BONUS: float = 0.80


def normalize_equip_slot(slot_key: Any) -> str | None:
    """레거시 슬롯 별칭('armor' -> 'body')을 정규화하고 7슬롯 외 값은 None을 반환한다."""
    if not isinstance(slot_key, str):
        return None
    norm = LEGACY_EQUIP_SLOT_ALIASES.get(slot_key, slot_key)
    return norm if norm in _EQUIP_SLOT_SET else None


def resolve_item_equip_slot(idef: ItemDef | None) -> str | None:
    """아이템 정의에서 정규화된 장착 슬롯(7슬롯 중 하나 또는 None)을 결정한다."""
    if idef is None:
        return None
    if idef.equip_slot is not None:
        norm = normalize_equip_slot(idef.equip_slot)
        if norm is not None:
            return norm
    kind = idef.kind
    if kind == "armor":
        return "body"
    if kind in ("tool_pickaxe", "tool_fishing"):
        return "tool"
    if kind.startswith("weapon_"):
        return "weapon"
    if kind == "offhand":
        return "offhand"
    if kind == "accessory":
        return "accessory"
    return None


def classify_item_category(idef_or_kind: ItemDef | str | None) -> str:
    """아이템(ItemDef, item_id, 또는 kind 문자열)을 'gear' | 'consumable' | 'resource' 중 정확히 하나로 분류한다."""
    if idef_or_kind is None:
        return "resource"
    equip_slot: str | None = None
    if isinstance(idef_or_kind, str):
        idef = ITEMS.get(idef_or_kind)
        if idef is not None:
            kind = idef.kind
            equip_slot = idef.equip_slot
        else:
            kind = idef_or_kind
    else:
        kind = getattr(idef_or_kind, "kind", "")
        equip_slot = getattr(idef_or_kind, "equip_slot", None)
    if not isinstance(kind, str):
        return "resource"
    if (
        kind.startswith("weapon_")
        or kind.startswith("tool_")
        or kind in ("armor", "offhand", "head", "body", "boots", "accessory")
        or equip_slot is not None
    ):
        return "gear"
    if kind in ("food", "potion", "consumable", "summon"):
        return "consumable"
    return "resource"


def _item_sort_category(idef: ItemDef | None) -> int:
    if idef is None:
        return 99
    cat = classify_item_category(idef)
    if cat == "gear":
        return 0
    if cat == "consumable":
        return 1
    kind = idef.kind
    if kind in ("structure", "vehicle", "trophy"):
        return 2
    if kind == "seed":
        return 3
    if kind == "block":
        return 4
    return 5


def _item_matches_filter(idef: ItemDef | None, category: str) -> bool:
    if idef is None:
        return False
    cat = category.strip().lower()
    if not cat or cat == "all":
        return True
    unified = classify_item_category(idef)
    if cat in ("equipment", "gear"):
        return unified == "gear"
    if cat in ("consumable", "consumables"):
        return unified == "consumable"
    if cat in ("resource", "resources", "material", "materials"):
        return unified == "resource"
    kind = idef.kind
    if cat in ("build", "building"):
        return kind in ("block", "structure", "vehicle")
    if cat == "weapon":
        return kind.startswith("weapon_")
    if cat == "tool":
        return kind.startswith("tool_")
    return kind == cat


class EquipmentMap(dict[str, ItemStack | None]):
    """7슬롯 표준 장비 딕셔너리('armor' <-> 'body' 투명 별칭 지원)."""

    def __init__(self, initial: dict[str, ItemStack | None] | None = None, **kwargs: ItemStack | None) -> None:
        super().__init__({slot: None for slot in EQUIP_SLOTS})
        if isinstance(initial, dict):
            # body가 명시적으로 유효하면 우선하고, 아니면 레거시 armor를 이관한다.
            if "armor" in initial and "body" not in initial:
                self["body"] = initial["armor"]
            for key, val in initial.items():
                if key == "armor" and initial.get("body") is not None:
                    continue
                norm = self._alias_key(key)
                if norm in _EQUIP_SLOT_SET:
                    super().__setitem__(norm, val)
        for key, val in kwargs.items():
            norm = self._alias_key(key)
            if norm in _EQUIP_SLOT_SET:
                super().__setitem__(norm, val)

    @staticmethod
    def _alias_key(key: Any) -> Any:
        if isinstance(key, str):
            return LEGACY_EQUIP_SLOT_ALIASES.get(key, key)
        return key

    def __getitem__(self, key: str) -> ItemStack | None:
        return super().__getitem__(self._alias_key(key))

    def __setitem__(self, key: str, value: ItemStack | None) -> None:
        super().__setitem__(self._alias_key(key), value)

    def __delitem__(self, key: str) -> None:
        super().__delitem__(self._alias_key(key))

    def __contains__(self, key: object) -> bool:
        return super().__contains__(self._alias_key(key))

    def get(self, key: str, default: Any = None) -> Any:
        return super().get(self._alias_key(key), default)

    def pop(self, key: str, *args: Any) -> Any:
        return super().pop(self._alias_key(key), *args)

    def setdefault(self, key: str, default: ItemStack | None = None) -> ItemStack | None:
        return super().setdefault(self._alias_key(key), default)

    def update(self, *args: Any, **kwargs: Any) -> None:
        if args:
            other = args[0]
            if isinstance(other, dict):
                for k, v in other.items():
                    self[k] = v
            else:
                for k, v in other:
                    self[k] = v
        for k, v in kwargs.items():
            self[k] = v

    def to_dict(self) -> dict[str, dict[str, Any] | None]:
        out: dict[str, dict[str, Any] | None] = {}
        for slot in EQUIP_SLOTS:
            st = super().get(slot)
            out[slot] = st.to_dict() if isinstance(st, ItemStack) else None
        return out

    @classmethod
    def from_dict(cls, raw: Any) -> EquipmentMap:
        eq = cls()
        if not isinstance(raw, dict):
            return eq
        for slot in EQUIP_SLOTS:
            raw_val = raw.get(slot)
            if slot == "body" and raw_val is None and "armor" in raw:
                raw_val = raw.get("armor")
            st = InventoryState._sanitize_stack(raw_val)
            if st is not None:
                idef = ITEMS.get(st.item_id)
                if idef is None or not InventoryState._is_item_equip_compatible(slot, idef):
                    st = None
            eq[slot] = st
        return eq


class InventoryState:
    def __init__(self) -> None:
        self.hotbar: list[ItemStack | None] = [None] * HOTBAR_SIZE
        self.backpack: list[ItemStack | None] = [None] * INVENTORY_SIZE
        # 장착 슬롯: weapon | offhand | tool | head | body | boots | accessory ("armor" -> "body" 별칭)
        self.equipment: EquipmentMap = EquipmentMap()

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

    def equip_item(
        self,
        source_container: str,
        index: int,
        target_slot: str | None = None,
    ) -> bool:
        """핫바/백팩 슬롯의 장비를 해당 장착 슬롯(7슬롯, 'armor' 별칭 포함)에 장착한다."""
        src = self._get_container(source_container)
        if src is None or not (0 <= index < len(src)):
            return False
        item = src[index]
        if item is None:
            return False
        idef = ITEMS.get(item.item_id)
        if idef is None:
            return False
        equip_slot = resolve_item_equip_slot(idef)
        if equip_slot is None:
            return False
        if target_slot is not None:
            norm_target = normalize_equip_slot(target_slot)
            if norm_target is None or norm_target != equip_slot:
                return False
        prev = self.equipment.get(equip_slot)
        self.equipment[equip_slot] = item
        src[index] = prev
        return True

    def swap_or_equip(
        self,
        source_container: str,
        index: int,
        target_container: str | None = None,
        target_index: int | None = None,
    ) -> bool:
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
        if self.equip_item(source_container, index):
            return True

        # 핫바 ↔ 백팩 자동 이동
        dst_list = self.backpack if source_container == "hotbar" else self.hotbar
        for i, dslot in enumerate(dst_list):
            if dslot is None:
                dst_list[i] = item
                src[index] = None
                return True
        return False

    def unequip_slot(self, slot_key: str) -> bool:
        """장착 슬롯(7슬롯, 'armor' 별칭 포함) 아이템을 백팩(우선) 또는 핫바의 첫 빈 칸으로 해제한다."""
        norm = normalize_equip_slot(slot_key)
        if norm is None:
            return False
        item = self.equipment.get(norm)
        if item is None:
            return False
        for dst_list in (self.backpack, self.hotbar):
            for i, dslot in enumerate(dst_list):
                if dslot is None:
                    dst_list[i] = item
                    self.equipment[norm] = None
                    return True
        return False

    def unequip(self, slot_key: str) -> bool:
        """장착 슬롯 아이템을 백팩(우선) 또는 핫바의 첫 빈 칸으로 해제한다."""
        return self.unequip_slot(slot_key)

    def consolidate_stacks(self) -> int:
        """백팩 내 동일 아이템의 부분 스택을 하나로 합치고 비워진 슬롯 수를 반환한다."""
        freed = 0
        for i, slot in enumerate(self.backpack):
            if slot is None:
                continue
            idef = ITEMS.get(slot.item_id)
            if idef is None or idef.max_stack <= 1 or slot.quantity >= idef.max_stack:
                continue
            for j in range(i + 1, len(self.backpack)):
                other = self.backpack[j]
                if other is None or other.item_id != slot.item_id:
                    continue
                room = idef.max_stack - slot.quantity
                if room <= 0:
                    break
                take = min(room, other.quantity)
                slot.quantity += take
                other.quantity -= take
                if other.quantity <= 0:
                    self.backpack[j] = None
                    freed += 1
        return freed

    def sort_backpack(self) -> None:
        """백팩 스택을 합친 뒤 카테고리·아이템 ID·수량 순으로 결정론적 정렬한다."""
        self.consolidate_stacks()
        occupied = [s for s in self.backpack if s is not None]
        occupied.sort(
            key=lambda s: (
                _item_sort_category(ITEMS.get(s.item_id)),
                s.item_id,
                -s.quantity,
            )
        )
        size = len(self.backpack)
        self.backpack[:] = occupied[:size] + [None] * max(0, size - len(occupied))

    def filter_indices(self, category: str) -> list[int]:
        """카테고리 필터에 해당하는 백팩 슬롯 인덱스 목록을 반환한다."""
        if not isinstance(category, str):
            return list(range(len(self.backpack)))
        cat = category.strip().lower()
        if not cat or cat == "all":
            return list(range(len(self.backpack)))
        out: list[int] = []
        for idx, slot in enumerate(self.backpack):
            if slot is None:
                continue
            if _item_matches_filter(ITEMS.get(slot.item_id), cat):
                out.append(idx)
        return out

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

    def compute_equipment_bonuses(self) -> dict[str, Any]:
        """7슬롯 장착 장비와 활성 세트 보너스를 합산해 파생 스탯 요약을 반환한다."""
        attack = 0
        defense = 0
        crit_chance = 0.0
        crit_mult = 0.0
        move_speed_mult = 0.0
        max_hp_bonus = 0.0
        max_stamina_bonus = 0.0
        lifesteal = 0.0
        thorns = 0.0
        harvest_yield_bonus = 0.0
        set_counts: dict[str, int] = {}

        for slot_key in EQUIP_SLOTS:
            stack = self.equipment.get(slot_key)
            if stack is None:
                continue
            idef = ITEMS.get(stack.item_id)
            if idef is None:
                continue
            if slot_key != "tool":
                attack += idef.atk
            defense += idef.defense
            crit_chance += idef.crit_chance
            crit_mult += idef.crit_mult
            move_speed_mult += idef.move_speed_mult
            max_hp_bonus += idef.max_hp_bonus
            max_stamina_bonus += idef.max_stamina_bonus
            lifesteal += idef.lifesteal
            thorns += idef.thorns
            harvest_yield_bonus += idef.harvest_yield_bonus
            if idef.set_id:
                set_counts[idef.set_id] = set_counts.get(idef.set_id, 0) + 1

        active_sets: dict[str, int] = {}
        for set_id, count in set_counts.items():
            bonuses = SET_BONUSES.get(set_id)
            if not bonuses:
                continue
            activated = False
            for sb in bonuses:
                if count >= sb.required_pieces:
                    activated = True
                    attack += sb.atk_bonus
                    defense += sb.defense_bonus
                    max_hp_bonus += sb.max_hp_bonus
                    max_stamina_bonus += sb.max_stamina_bonus
                    move_speed_mult += sb.move_speed_mult
                    crit_chance += sb.crit_chance
                    crit_mult += sb.crit_mult
                    lifesteal += sb.lifesteal
                    thorns += sb.thorns
                    harvest_yield_bonus += sb.harvest_yield_bonus
            if activated:
                active_sets[set_id] = count

        return {
            "attack": int(attack),
            "defense": int(defense),
            "crit_chance": max(0.0, min(_MAX_CRIT_CHANCE, crit_chance)),
            "crit_mult": max(0.0, crit_mult),
            "move_speed_mult": max(_MIN_SPEED_BONUS, min(_MAX_SPEED_BONUS, move_speed_mult)),
            "max_hp_bonus": max(0.0, max_hp_bonus),
            "max_stamina_bonus": max(0.0, max_stamina_bonus),
            "lifesteal": max(0.0, min(_MAX_LIFESTEAL, lifesteal)),
            "thorns": max(0.0, min(_MAX_THORNS, thorns)),
            "harvest_yield_bonus": max(0.0, harvest_yield_bonus),
            "active_sets": active_sets,
        }

    def equipped_defense(self) -> int:
        return int(self.compute_equipment_bonuses()["defense"])

    def equipped_attack(self) -> int:
        return int(self.compute_equipment_bonuses()["attack"])

    def armor_defense(self) -> int:
        return self.equipped_defense()

    def equipped_fishing_rod(self, active_hotbar: int | None = None) -> ItemDef | None:
        """활성 핫바 또는 도구 장착 슬롯의 낚싯대 ItemDef를 반환한다."""
        if (
            isinstance(active_hotbar, int)
            and not isinstance(active_hotbar, bool)
            and 0 <= active_hotbar < len(self.hotbar)
        ):
            h_stack = self.hotbar[active_hotbar]
            if h_stack is not None:
                h_def = ITEMS.get(h_stack.item_id)
                if h_def is not None and h_def.kind == "tool_fishing":
                    return h_def
        tool_stack = self.equipment.get("tool")
        if tool_stack is not None:
            t_def = ITEMS.get(tool_stack.item_id)
            if t_def is not None and t_def.kind == "tool_fishing":
                return t_def
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "hotbar": [s.to_dict() if s else None for s in self.hotbar],
            "backpack": [s.to_dict() if s else None for s in self.backpack],
            "equipment": self.equipment.to_dict(),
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
    def _is_item_equip_compatible(slot_key: str, idef: ItemDef) -> bool:
        norm = normalize_equip_slot(slot_key)
        if norm is None:
            return False
        return resolve_item_equip_slot(idef) == norm

    @staticmethod
    def _is_equip_compatible(slot_key: str, kind: str) -> bool:
        norm = normalize_equip_slot(slot_key)
        if norm is None or not isinstance(kind, str):
            return False
        if norm == "weapon":
            return kind.startswith("weapon_")
        if norm == "offhand":
            return kind == "offhand"
        if norm == "tool":
            return kind in ("tool_pickaxe", "tool_fishing")
        if norm in ("head", "body", "boots"):
            return kind == "armor" or kind == f"armor_{norm}"
        if norm == "accessory":
            return kind == "accessory"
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
        inv.equipment = EquipmentMap.from_dict(data.get("equipment", {}))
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
