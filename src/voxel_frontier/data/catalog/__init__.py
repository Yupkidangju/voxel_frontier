"""블록·아이템·구조물·레시피·바이옴·몬스터·스킬·상태이상 단일 카탈로그 패키지.

Spec: spec.md §14 실데이터 기준표, docs/design/v0.8.0_expansion_spec.md §2.1
Invariant: 기존 `voxel_frontier.data.catalog`의 모든 공개/내부 심볼을 100% 재수출하며
ursina / panda3d / numpy 를 import 하지 않는다.
"""

from __future__ import annotations

from dataclasses import replace

from .blocks import (
    ATLAS_GRID,
    ATLAS_TILE_COUNT,
    BLOCKS,
    BlockDef,
    SURFACE_MATERIALS,
    TILE_AETHER_ORE,
    TILE_AMBER_ORE,
    TILE_ANCIENT_GOLD_ORE,
    TILE_COBBLE,
    TILE_CRYSTAL,
    TILE_CRYSTAL_LOG_SIDE,
    TILE_CRYSTAL_LOG_TOP,
    TILE_DECOR,
    TILE_DIRT,
    TILE_FROST_IRON_ORE,
    TILE_FROST_LOG_SIDE,
    TILE_FROST_LOG_TOP,
    TILE_GRASS_SIDE,
    TILE_GRASS_TOP,
    TILE_HERB_BLOODTHORN,
    TILE_HERB_BRIAR,
    TILE_HERB_CRYSTALLOTUS,
    TILE_HERB_FROSTMINT,
    TILE_HERB_MOONSHROOM,
    TILE_HERB_STARFLOWER,
    TILE_HERB_SULFURMOSS,
    TILE_HERB_SUNLEAF,
    TILE_LEAVES,
    TILE_OBSIDIAN_ORE,
    TILE_ORE,
    TILE_PINE_LOG_SIDE,
    TILE_PINE_LOG_TOP,
    TILE_PLANKS,
    TILE_RUNE_STONE_ORE,
    TILE_SAND,
    TILE_SILVER_ORE,
    TILE_SLATE,
    TILE_SNOW,
    TILE_STONE,
    TILE_TIN_ORE,
    TILE_WATER,
    TILE_WOOD_SIDE,
    TILE_WOOD_TOP,
    _DEFAULT_SURFACE_MATERIAL,
    get_surface_material,
)
from .enemies import (
    ENEMIES,
    EnemyDef,
    MOB_PHYSICS,
    _DEFAULT_MOB_PHYSICS,
    get_mob_physics,
)
from .i18n import (
    _I18N_CACHE,
    _LANG_RE,
    load_i18n,
    tr,
)
from .items_consumables import CONSUMABLE_ITEMS
from .items_equipment import (
    EQUIPMENT_ITEMS,
    LEGACY_EQUIP_SLOT_ALIASES,
    MAX_UPGRADE_LEVEL,
    SET_BONUSES,
    SetBonusDef,
    UPGRADE_COSTS,
)
from .items_gathering import (
    CROPS,
    CropDef,
    FISHING_LOOT_TABLE,
    FishingLootEntry,
    GATHERING_ITEMS,
    ItemDef,
    PHASE1_PRELUDE_RESOURCES,
    SEED_TO_CROP,
)
from .items_structures import (
    STRUCTURES,
    STRUCTURE_ITEMS,
    StructureDef,
)
from .milestones import (
    BIOMES,
    BiomeDef,
    MILESTONES,
    MILESTONE_MAP,
    MilestoneDef,
    STARTER_HOTBAR,
)
from .recipes import (
    RECIPES,
    RECIPE_MAP,
    RecipeDef,
)
from .skills import (
    DEFAULT_EQUIPPED_SKILLS,
    DEFAULT_UNLOCKED_SKILLS,
    SKILLS,
    SkillDef,
)
from .status_effects import (
    STATUS_EFFECTS,
    StatusEffectDef,
)


def _merge_item_tables(*tables: dict[str, ItemDef]) -> dict[str, ItemDef]:
    merged: dict[str, ItemDef] = {}
    for table in tables:
        for item_id, idef in table.items():
            if item_id in merged:
                raise ValueError(f"중복 아이템 ID가 감지되었습니다: {item_id!r}")
            merged[item_id] = replace(idef, desc_key=idef.desc_key or f"desc.{item_id}")
    return merged


# 모든 아이템에 기본 설명 키(desc.<item_id>)를 일관되게 연결한다.
ITEMS: dict[str, ItemDef] = _merge_item_tables(
    GATHERING_ITEMS,
    CONSUMABLE_ITEMS,
    EQUIPMENT_ITEMS,
    STRUCTURE_ITEMS,
)


__all__ = [
    "ATLAS_GRID",
    "ATLAS_TILE_COUNT",
    "BIOMES",
    "BLOCKS",
    "BiomeDef",
    "BlockDef",
    "CONSUMABLE_ITEMS",
    "CROPS",
    "CropDef",
    "DEFAULT_EQUIPPED_SKILLS",
    "DEFAULT_UNLOCKED_SKILLS",
    "ENEMIES",
    "EQUIPMENT_ITEMS",
    "EnemyDef",
    "FISHING_LOOT_TABLE",
    "FishingLootEntry",
    "GATHERING_ITEMS",
    "ITEMS",
    "ItemDef",
    "LEGACY_EQUIP_SLOT_ALIASES",
    "MAX_UPGRADE_LEVEL",
    "MILESTONES",
    "MILESTONE_MAP",
    "MOB_PHYSICS",
    "MilestoneDef",
    "PHASE1_PRELUDE_RESOURCES",
    "RECIPES",
    "RECIPE_MAP",
    "RecipeDef",
    "SEED_TO_CROP",
    "SET_BONUSES",
    "SKILLS",
    "STARTER_HOTBAR",
    "STATUS_EFFECTS",
    "STRUCTURES",
    "STRUCTURE_ITEMS",
    "SURFACE_MATERIALS",
    "SetBonusDef",
    "SkillDef",
    "StatusEffectDef",
    "StructureDef",
    "TILE_AETHER_ORE",
    "TILE_AMBER_ORE",
    "TILE_ANCIENT_GOLD_ORE",
    "TILE_COBBLE",
    "TILE_CRYSTAL",
    "TILE_CRYSTAL_LOG_SIDE",
    "TILE_CRYSTAL_LOG_TOP",
    "TILE_DECOR",
    "TILE_DIRT",
    "TILE_FROST_IRON_ORE",
    "TILE_FROST_LOG_SIDE",
    "TILE_FROST_LOG_TOP",
    "TILE_GRASS_SIDE",
    "TILE_GRASS_TOP",
    "TILE_HERB_BLOODTHORN",
    "TILE_HERB_BRIAR",
    "TILE_HERB_CRYSTALLOTUS",
    "TILE_HERB_FROSTMINT",
    "TILE_HERB_MOONSHROOM",
    "TILE_HERB_STARFLOWER",
    "TILE_HERB_SULFURMOSS",
    "TILE_HERB_SUNLEAF",
    "TILE_LEAVES",
    "TILE_OBSIDIAN_ORE",
    "TILE_ORE",
    "TILE_PINE_LOG_SIDE",
    "TILE_PINE_LOG_TOP",
    "TILE_PLANKS",
    "TILE_RUNE_STONE_ORE",
    "TILE_SAND",
    "TILE_SILVER_ORE",
    "TILE_SLATE",
    "TILE_SNOW",
    "TILE_STONE",
    "TILE_TIN_ORE",
    "TILE_WATER",
    "TILE_WOOD_SIDE",
    "TILE_WOOD_TOP",
    "UPGRADE_COSTS",
    "_DEFAULT_MOB_PHYSICS",
    "_DEFAULT_SURFACE_MATERIAL",
    "_I18N_CACHE",
    "_LANG_RE",
    "get_mob_physics",
    "get_surface_material",
    "load_i18n",
    "tr",
]
