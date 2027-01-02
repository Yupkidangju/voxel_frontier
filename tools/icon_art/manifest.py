"""Voxel Frontier 아이콘 ID 매니페스트 및 배치 분할 정의.

실시간 카탈로그(`voxel_frontier.data.catalog`, `voxel_frontier.core.types`)를 직접 읽어
Tier 1(411 아틀라스 + 1 독립 ICO) + Tier 2(54 신규 + 8 alias) = 465 고유 타일 / 473 ID를
결정적 순서로 생성한다.

규칙:
- `ursina`, `panda3d`, `direct`, `hud.py`, `numpy`, 동적 실행/`importlib` 임포트 금지.
- `verify_manifest_matches_hud_source()`는 `hud.py`를 임포트하지 않고 AST로만 검증한다.
"""

from __future__ import annotations

import ast
from pathlib import Path
import re
import sys


REPO_ROOT: Path = Path(__file__).resolve().parents[2]
SRC_DIR: Path = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from voxel_frontier.core.types import EQUIP_SLOTS  # noqa: E402
from voxel_frontier.data import catalog  # noqa: E402


ICON_ID_RE = re.compile(r"\A[a-z0-9_]+:[a-z0-9_]+\Z")

TILE_SIZE: int = 32
ATLAS_COLS: int = 32
ATLAS_ROWS: int = 16
ATLAS_WIDTH: int = TILE_SIZE * ATLAS_COLS
ATLAS_HEIGHT: int = TILE_SIZE * ATLAS_ROWS
ATLAS_SLOTS: int = ATLAS_COLS * ATLAS_ROWS

BATCH_NAMES: tuple[str, ...] = (
    "equipment",
    "resources",
    "consumables",
    "world_items",
    "skills_status",
    "ui_tier2",
)

# src/voxel_frontier/render/hud.py:124-136 (_CRAFT_CATEGORIES)
CRAFT_CATEGORIES: tuple[str, ...] = (
    "all",
    "basic",
    "station",
    "build",
    "smelt",
    "smithy",
    "loom",
    "cook",
    "alchemy",
    "rune",
    "gear",
)

# src/voxel_frontier/render/hud.py:146 (_ITEM_FILTER_CATEGORIES)
FILTER_CATEGORIES: tuple[str, ...] = (
    "all",
    "gear",
    "resource",
    "consumable",
)

# inventory.md §8.5 — 22 core + 7 optional = 29 HUD/system common indicators
UI_ICON_IDS: tuple[str, ...] = (
    "hp",
    "stamina",
    "hunger",
    "xp",
    "gold",
    "atk",
    "def",
    "crit",
    "lifesteal",
    "reflect",
    "move_speed",
    "phase_day",
    "phase_dusk",
    "phase_night",
    "phase_dawn",
    "safe_zone",
    "boss",
    "raid",
    "sort",
    "merge",
    "search",
    "settings",
    "mute",
    "unmute",
    "save",
    "enhance",
    "skills",
    "shop_buy",
    "shop_sell",
)


def _build_icon_aliases() -> dict[str, str]:
    """제작대 7종(`craft_cat:*` -> `item:<station>`) + `filter:all` -> `craft_cat:all` 별칭 맵."""
    aliases: dict[str, str] = {}
    for st_id, sdef in sorted(catalog.STRUCTURES.items()):
        if sdef.is_station and sdef.craft_category:
            aliases[f"craft_cat:{sdef.craft_category}"] = f"item:{st_id}"
    aliases["filter:all"] = "craft_cat:all"
    return aliases


ICON_ALIASES: dict[str, str] = _build_icon_aliases()


def classify_item_batch(item_id: str, item_def: object) -> str:
    """`ItemDef.kind` 기준으로 4개 아이템 배치 중 하나에 정확히 배정한다."""
    kind = str(getattr(item_def, "kind", ""))
    if kind.startswith(("weapon_", "tool_")) or kind in ("armor", "offhand", "accessory"):
        return "equipment"
    if kind in ("resource", "block", "seed"):
        return "resources"
    if kind in ("food", "potion", "consumable"):
        return "consumables"
    if kind in ("structure", "summon", "trophy", "vehicle"):
        return "world_items"
    raise ValueError(f"Unclassified item kind for {item_id!r}: {kind!r}")


def _kind_sort_key(item_id: str) -> tuple[int, str, str]:
    idef = catalog.ITEMS[item_id]
    order = {
        "weapon_sword": 10,
        "weapon_greatsword": 11,
        "weapon_dagger": 12,
        "weapon_axe": 13,
        "weapon_bow": 14,
        "weapon_staff": 15,
        "tool_pickaxe": 20,
        "tool_axe": 21,
        "tool_hoe": 22,
        "tool_fishing": 23,
        "armor": 30,
        "offhand": 35,
        "accessory": 40,
        "resource": 50,
        "block": 55,
        "seed": 58,
        "food": 60,
        "potion": 65,
        "consumable": 70,
        "structure": 80,
        "summon": 85,
        "trophy": 86,
        "vehicle": 87,
    }
    return (order.get(idef.kind, 99), idef.kind, item_id)


def _status_str(status_key: object) -> str:
    return str(getattr(status_key, "value", status_key))


def get_batch_ids(batch_name: str) -> list[str]:
    """지정 배치에 속하는 고유(canonical) 아이콘 ID 목록을 결정적 순서로 반환한다."""
    if batch_name not in BATCH_NAMES:
        raise ValueError(f"Unknown batch name: {batch_name!r}; expected one of {BATCH_NAMES}")

    if batch_name in ("equipment", "resources", "consumables", "world_items"):
        item_ids = [
            iid
            for iid, idef in catalog.ITEMS.items()
            if classify_item_batch(iid, idef) == batch_name
        ]
        item_ids.sort(key=_kind_sort_key)
        ids = [f"item:{iid}" for iid in item_ids]
        if batch_name == "equipment":
            ids.extend(f"slot:{slot_id}" for slot_id in EQUIP_SLOTS)
        return ids

    if batch_name == "skills_status":
        skill_ids = [f"skill:{sid}" for sid in sorted(catalog.SKILLS.keys())]
        status_ids = [f"status:{_status_str(k)}" for k in sorted(catalog.STATUS_EFFECTS.keys(), key=_status_str)]
        return skill_ids + status_ids

    # ui_tier2: aliases 제외한 54개 신규 고유 타일
    craft_new = [f"craft_cat:{cid}" for cid in CRAFT_CATEGORIES if f"craft_cat:{cid}" not in ICON_ALIASES]
    filter_new = [f"filter:{fid}" for fid in FILTER_CATEGORIES if f"filter:{fid}" not in ICON_ALIASES]
    milestone_ids = [f"milestone:{m.milestone_id}" for m in catalog.MILESTONES]
    set_ids = [f"set:{sid}" for sid in sorted(catalog.SET_BONUSES.keys())]
    ui_ids = [f"ui:{uid}" for uid in UI_ICON_IDS]
    return craft_new + filter_new + milestone_ids + set_ids + ui_ids


def get_canonical_icon_ids() -> list[str]:
    """아틀라스에 고유 픽셀 슬롯을 차지하는 모든 아이콘 ID(465종)를 반환한다."""
    ids: list[str] = []
    seen: set[str] = set()
    for batch_name in BATCH_NAMES:
        for icon_id in get_batch_ids(batch_name):
            if not ICON_ID_RE.fullmatch(icon_id):
                raise ValueError(f"Invalid namespaced icon ID: {icon_id!r}")
            if icon_id in seen:
                raise ValueError(f"Duplicate canonical icon ID across batches: {icon_id!r}")
            seen.add(icon_id)
            ids.append(icon_id)
    return ids


def get_alias_map() -> dict[str, str]:
    """별칭 아이콘 ID -> 대상 고유 아이콘 ID 매핑 사본을 반환한다(8종)."""
    canonical = set(get_canonical_icon_ids())
    out: dict[str, str] = {}
    for alias_id, target_id in sorted(ICON_ALIASES.items()):
        if not ICON_ID_RE.fullmatch(alias_id):
            raise ValueError(f"Invalid alias icon ID: {alias_id!r}")
        if alias_id in canonical:
            raise ValueError(f"Alias ID collides with canonical ID: {alias_id!r}")
        if target_id not in canonical:
            raise ValueError(f"Alias target missing from canonical IDs: {alias_id!r} -> {target_id!r}")
        out[alias_id] = target_id
    return out


def get_expected_icon_ids() -> list[str]:
    """레지스트리에 존재해야 하는 전체 아이콘 ID(465 고유 + 8 별칭 = 473종)를 반환한다."""
    canonical = get_canonical_icon_ids()
    aliases = sorted(get_alias_map().keys())
    return canonical + aliases


def get_slot_budget_summary() -> dict[str, int]:
    """배치별 슬롯 사용량과 여유 슬롯 요약을 반환한다."""
    canonical = get_canonical_icon_ids()
    aliases = get_alias_map()
    summary: dict[str, int] = {batch: len(get_batch_ids(batch)) for batch in BATCH_NAMES}
    summary["canonical_total"] = len(canonical)
    summary["alias_total"] = len(aliases)
    summary["registry_total"] = len(canonical) + len(aliases)
    summary["atlas_capacity"] = ATLAS_SLOTS
    summary["free_slots"] = ATLAS_SLOTS - len(canonical)
    return summary


def get_block_tile_hints() -> dict[str, dict[str, object]]:
    """블록 아이템(11종)과 월드 블록(`BLOCKS`)의 타일/색상 연계 메타데이터를 반환한다."""
    hints: dict[str, dict[str, object]] = {}
    for item_id, idef in sorted(catalog.ITEMS.items()):
        blk_id = getattr(idef, "place_block_id", None)
        if blk_id is not None and blk_id in catalog.BLOCKS:
            blk = catalog.BLOCKS[blk_id]
            hints[item_id] = {
                "block_id": int(blk.block_id),
                "code": str(blk.code),
                "atlas_top": int(blk.atlas_top),
                "atlas_side": int(blk.atlas_side),
                "atlas_bottom": int(blk.atlas_bottom),
                "base_color": tuple(int(c) for c in blk.base_color),
                "emissive": bool(blk.emissive),
                "color_hex": str(idef.color_hex),
            }
    return hints


def get_ore_herb_tile_hints() -> dict[str, dict[str, object]]:
    """광석·약초 등 채집 아이템의 월드 블록 색상 참조 테이블을 반환한다."""
    hints: dict[str, dict[str, object]] = {}
    for blk in catalog.BLOCKS.values():
        drop_id = getattr(blk, "drop_item", None)
        if drop_id and drop_id in catalog.ITEMS and catalog.ITEMS[drop_id].kind == "resource":
            hints.setdefault(
                drop_id,
                {
                    "block_id": int(blk.block_id),
                    "code": str(blk.code),
                    "atlas_top": int(blk.atlas_top),
                    "atlas_side": int(blk.atlas_side),
                    "base_color": tuple(int(c) for c in blk.base_color),
                    "emissive": bool(blk.emissive),
                },
            )
    return hints


def _extract_string_tuple_from_ast(tree: ast.Module, var_name: str) -> tuple[str, ...] | None:
    matches: list[ast.AST | None] = []
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == var_name:
            matches.append(node.value)
        elif isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == var_name for t in node.targets):
                matches.append(node.value)
    if not matches:
        return None
    if len(matches) > 1:
        raise ValueError(f"Duplicate/reassigned top-level definition for {var_name!r}")
    value_node = matches[0]
    if isinstance(value_node, (ast.Tuple, ast.List)):
        items: list[str] = []
        for elt in value_node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                items.append(elt.value)
            else:
                return None
        return tuple(items)
    return None


def verify_manifest_matches_hud_source(hud_path: Path | None = None) -> bool:
    """`hud.py`를 임포트하지 않고 AST로 파싱해 탭/필터/장비 슬롯 정합성을 검증한다.

    불일치 시 `ValueError`를 발생시킨다.
    """
    target = hud_path if hud_path is not None else (SRC_DIR / "voxel_frontier" / "render" / "hud.py")
    src = target.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(target))

    errors: list[str] = []

    craft_cats = _extract_string_tuple_from_ast(tree, "_CRAFT_CATEGORIES")
    if craft_cats is None:
        errors.append("Missing or non-literal _CRAFT_CATEGORIES in hud.py")
    elif craft_cats != CRAFT_CATEGORIES:
        errors.append(f"_CRAFT_CATEGORIES drift: hud={craft_cats!r} != manifest={CRAFT_CATEGORIES!r}")

    filter_cats = _extract_string_tuple_from_ast(tree, "_ITEM_FILTER_CATEGORIES")
    if filter_cats is None:
        errors.append("Missing or non-literal _ITEM_FILTER_CATEGORIES in hud.py")
    elif filter_cats != FILTER_CATEGORIES:
        errors.append(f"_ITEM_FILTER_CATEGORIES drift: hud={filter_cats!r} != manifest={FILTER_CATEGORIES!r}")

    eq_keys = _extract_string_tuple_from_ast(tree, "_EQ_KEYS")
    eq_extra = _extract_string_tuple_from_ast(tree, "_EQ_EXTRA_KEYS")
    if eq_keys is not None and eq_extra is not None:
        hud_slots = set(eq_keys) | set(eq_extra)
        cat_slots = set(EQUIP_SLOTS)
        if hud_slots != cat_slots:
            errors.append(f"EQUIP_SLOTS drift: hud={sorted(hud_slots)!r} != catalog={sorted(cat_slots)!r}")
    else:
        errors.append("Missing or non-literal _EQ_KEYS / _EQ_EXTRA_KEYS in hud.py")

    if errors:
        raise ValueError("Manifest/HUD source mismatch:\n- " + "\n- ".join(errors))
    return True
