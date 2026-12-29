"""월드 블록(40종), 8×8 아틀라스 타일 상수 및 표면 물리 재질 카탈로그.

Spec: docs/design/v0.8.0_expansion_spec.md §2.2
Invariant: 기존 BlockId(0..20) 및 TILE_*(0..15) 값은 절대 불변이다.
"""

from __future__ import annotations

from dataclasses import dataclass

from voxel_frontier.core.types import BlockId, SurfaceMaterial


@dataclass(frozen=True, slots=True)
class BlockDef:
    block_id: BlockId
    code: str
    solid: bool
    opaque: bool
    hardness: float
    preferred_tool: str          # "none" | "pickaxe" | "axe"
    drop_item: str | None
    drop_qty: int
    bonus_drops: tuple[tuple[str, int, float], ...] = ()
    atlas_top: int = 0           # 타일 인덱스 (0..63, 8×8 아틀라스)
    atlas_side: int = 0
    atlas_bottom: int = 0
    base_color: tuple[int, int, int] = (200, 200, 200)
    emissive: bool = False


# 아틀라스 타일 인덱스 (8×8 = 64 타일 슬롯; 기존 0..15 절대 불변)
ATLAS_GRID = 8
ATLAS_TILE_COUNT = ATLAS_GRID * ATLAS_GRID

TILE_GRASS_TOP = 0
TILE_GRASS_SIDE = 1
TILE_DIRT = 2
TILE_STONE = 3
TILE_SAND = 4
TILE_WATER = 5
TILE_SNOW = 6
TILE_WOOD_SIDE = 7
TILE_WOOD_TOP = 8
TILE_LEAVES = 9
TILE_PLANKS = 10
TILE_COBBLE = 11
TILE_ORE = 12
TILE_CRYSTAL = 13
TILE_SLATE = 14
TILE_DECOR = 15

# v0.8.0 Phase 1 신규 타일 인덱스 (8×8 아틀라스 행 2~4)
TILE_TIN_ORE = 16
TILE_SILVER_ORE = 17
TILE_FROST_IRON_ORE = 18
TILE_OBSIDIAN_ORE = 19
TILE_AMBER_ORE = 20
TILE_ANCIENT_GOLD_ORE = 21
TILE_RUNE_STONE_ORE = 22
TILE_AETHER_ORE = 23

TILE_PINE_LOG_SIDE = 24
TILE_PINE_LOG_TOP = 25
TILE_FROST_LOG_SIDE = 26
TILE_FROST_LOG_TOP = 27
TILE_CRYSTAL_LOG_SIDE = 28
TILE_CRYSTAL_LOG_TOP = 29

TILE_HERB_SUNLEAF = 32
TILE_HERB_BRIAR = 33
TILE_HERB_MOONSHROOM = 34
TILE_HERB_FROSTMINT = 35
TILE_HERB_SULFURMOSS = 36
TILE_HERB_CRYSTALLOTUS = 37
TILE_HERB_STARFLOWER = 38
TILE_HERB_BLOODTHORN = 39


BLOCKS: dict[BlockId, BlockDef] = {
    BlockId.AIR: BlockDef(BlockId.AIR, "air", False, False, 0.0, "none", None, 0),
    BlockId.GRASS: BlockDef(
        BlockId.GRASS, "grass", True, True, 0.65, "none", "dirt", 1,
        bonus_drops=(("berry", 1, 0.05),),
        atlas_top=TILE_GRASS_TOP, atlas_side=TILE_GRASS_SIDE, atlas_bottom=TILE_DIRT,
        base_color=(96, 178, 76),
    ),
    BlockId.DIRT: BlockDef(
        BlockId.DIRT, "dirt", True, True, 0.60, "none", "dirt", 1,
        atlas_top=TILE_DIRT, atlas_side=TILE_DIRT, atlas_bottom=TILE_DIRT,
        base_color=(138, 96, 62),
    ),
    BlockId.STONE: BlockDef(
        BlockId.STONE, "stone", True, True, 1.40, "pickaxe", "cobblestone", 1,
        atlas_top=TILE_STONE, atlas_side=TILE_STONE, atlas_bottom=TILE_STONE,
        base_color=(130, 136, 146),
    ),
    BlockId.SAND: BlockDef(
        BlockId.SAND, "sand", True, True, 0.50, "none", "sand", 1,
        atlas_top=TILE_SAND, atlas_side=TILE_SAND, atlas_bottom=TILE_SAND,
        base_color=(222, 200, 138),
    ),
    BlockId.WATER: BlockDef(
        BlockId.WATER, "water", False, False, 999.0, "none", None, 0,
        atlas_top=TILE_WATER, atlas_side=TILE_WATER, atlas_bottom=TILE_WATER,
        base_color=(48, 152, 214),
    ),
    BlockId.SNOW: BlockDef(
        BlockId.SNOW, "snow", True, True, 0.50, "none", "snow", 1,
        atlas_top=TILE_SNOW, atlas_side=TILE_SNOW, atlas_bottom=TILE_DIRT,
        base_color=(236, 244, 252),
    ),
    BlockId.WOOD_LOG: BlockDef(
        BlockId.WOOD_LOG, "wood_log", True, True, 1.15, "axe", "wood_log", 1,
        atlas_top=TILE_WOOD_TOP, atlas_side=TILE_WOOD_SIDE, atlas_bottom=TILE_WOOD_TOP,
        base_color=(122, 82, 48),
    ),
    BlockId.LEAVES: BlockDef(
        BlockId.LEAVES, "leaves", True, True, 0.30, "axe", None, 0,
        bonus_drops=(("berry", 1, 0.25), ("wood_stick", 1, 0.30)),
        atlas_top=TILE_LEAVES, atlas_side=TILE_LEAVES, atlas_bottom=TILE_LEAVES,
        base_color=(56, 138, 62),
    ),
    BlockId.PLANKS: BlockDef(
        BlockId.PLANKS, "planks", True, True, 0.85, "axe", "planks", 1,
        atlas_top=TILE_PLANKS, atlas_side=TILE_PLANKS, atlas_bottom=TILE_PLANKS,
        base_color=(178, 128, 76),
    ),
    BlockId.COBBLESTONE: BlockDef(
        BlockId.COBBLESTONE, "cobblestone", True, True, 1.50, "pickaxe", "cobblestone", 1,
        atlas_top=TILE_COBBLE, atlas_side=TILE_COBBLE, atlas_bottom=TILE_COBBLE,
        base_color=(112, 118, 126),
    ),
    BlockId.COAL_ORE: BlockDef(
        BlockId.COAL_ORE, "coal_ore", True, True, 1.80, "pickaxe", "coal", 2,
        atlas_top=TILE_ORE, atlas_side=TILE_ORE, atlas_bottom=TILE_STONE,
        base_color=(72, 76, 84),
    ),
    BlockId.COPPER_ORE: BlockDef(
        BlockId.COPPER_ORE, "copper_ore", True, True, 2.10, "pickaxe", "copper_ore", 1,
        atlas_top=TILE_ORE, atlas_side=TILE_ORE, atlas_bottom=TILE_STONE,
        base_color=(194, 114, 72),
    ),
    BlockId.IRON_ORE: BlockDef(
        BlockId.IRON_ORE, "iron_ore", True, True, 2.50, "pickaxe", "iron_ore", 1,
        atlas_top=TILE_ORE, atlas_side=TILE_ORE, atlas_bottom=TILE_STONE,
        base_color=(188, 174, 162),
    ),
    BlockId.CRYSTAL_ORE: BlockDef(
        BlockId.CRYSTAL_ORE, "crystal_ore", True, True, 3.00, "pickaxe", "crystal_shard", 1,
        atlas_top=TILE_CRYSTAL, atlas_side=TILE_CRYSTAL, atlas_bottom=TILE_SLATE,
        base_color=(78, 224, 240), emissive=True,
    ),
    BlockId.CRYSTAL_BLOCK: BlockDef(
        BlockId.CRYSTAL_BLOCK, "crystal_block", True, True, 2.60, "pickaxe", "crystal_shard", 2,
        atlas_top=TILE_CRYSTAL, atlas_side=TILE_CRYSTAL, atlas_bottom=TILE_CRYSTAL,
        base_color=(138, 108, 255), emissive=True,
    ),
    BlockId.SLATE_STONE: BlockDef(
        BlockId.SLATE_STONE, "slate_stone", True, True, 1.65, "pickaxe", "cobblestone", 1,
        atlas_top=TILE_SLATE, atlas_side=TILE_SLATE, atlas_bottom=TILE_SLATE,
        base_color=(74, 76, 98),
    ),
    BlockId.FLOWER_PATCH: BlockDef(
        BlockId.FLOWER_PATCH, "flower_patch", False, False, 0.20, "none", "fiber", 1,
        bonus_drops=(("wheat_seed", 1, 0.25),),
        atlas_top=TILE_DECOR, atlas_side=TILE_DECOR, atlas_bottom=TILE_DECOR,
        base_color=(244, 198, 72),
    ),
    BlockId.BERRY_BUSH: BlockDef(
        BlockId.BERRY_BUSH, "berry_bush", False, False, 0.35, "axe", "berry", 2,
        bonus_drops=(("wheat_seed", 1, 0.25),),
        atlas_top=TILE_LEAVES, atlas_side=TILE_LEAVES, atlas_bottom=TILE_LEAVES,
        base_color=(214, 62, 92),
    ),
    BlockId.FARMLAND: BlockDef(
        BlockId.FARMLAND, "farmland", True, True, 0.60, "none", "dirt", 1,
        atlas_top=TILE_DIRT, atlas_side=TILE_DIRT, atlas_bottom=TILE_DIRT,
        base_color=(98, 62, 34),
    ),
    BlockId.BRIDGE_PLANK: BlockDef(
        BlockId.BRIDGE_PLANK, "bridge_plank", True, True, 0.70, "axe", "bridge_plank", 1,
        atlas_top=TILE_PLANKS, atlas_side=TILE_PLANKS, atlas_bottom=TILE_PLANKS,
        base_color=(158, 114, 68),
    ),
    # v0.8.0 Phase 1 신규 광석 8종 (21..28)
    BlockId.TIN_ORE: BlockDef(
        BlockId.TIN_ORE, "tin_ore", True, True, 2.00, "pickaxe", "tin_ore", 1,
        atlas_top=TILE_TIN_ORE, atlas_side=TILE_TIN_ORE, atlas_bottom=TILE_STONE,
        base_color=(178, 190, 198),
    ),
    BlockId.SILVER_ORE: BlockDef(
        BlockId.SILVER_ORE, "silver_ore", True, True, 2.45, "pickaxe", "silver_ore", 1,
        atlas_top=TILE_SILVER_ORE, atlas_side=TILE_SILVER_ORE, atlas_bottom=TILE_STONE,
        base_color=(214, 224, 236),
    ),
    BlockId.FROST_IRON_ORE: BlockDef(
        BlockId.FROST_IRON_ORE, "frost_iron_ore", True, True, 2.75, "pickaxe", "frost_iron_ore", 1,
        atlas_top=TILE_FROST_IRON_ORE, atlas_side=TILE_FROST_IRON_ORE, atlas_bottom=TILE_STONE,
        base_color=(126, 196, 236),
    ),
    BlockId.OBSIDIAN_ORE: BlockDef(
        BlockId.OBSIDIAN_ORE, "obsidian_ore", True, True, 3.30, "pickaxe", "obsidian_ore", 1,
        atlas_top=TILE_OBSIDIAN_ORE, atlas_side=TILE_OBSIDIAN_ORE, atlas_bottom=TILE_SLATE,
        base_color=(72, 54, 96),
    ),
    BlockId.AMBER_ORE: BlockDef(
        BlockId.AMBER_ORE, "amber_ore", True, True, 2.35, "pickaxe", "amber_ore", 1,
        atlas_top=TILE_AMBER_ORE, atlas_side=TILE_AMBER_ORE, atlas_bottom=TILE_STONE,
        base_color=(234, 164, 52), emissive=True,
    ),
    BlockId.ANCIENT_GOLD_ORE: BlockDef(
        BlockId.ANCIENT_GOLD_ORE, "ancient_gold_ore", True, True, 3.15, "pickaxe", "ancient_gold_ore", 1,
        atlas_top=TILE_ANCIENT_GOLD_ORE, atlas_side=TILE_ANCIENT_GOLD_ORE, atlas_bottom=TILE_SLATE,
        base_color=(244, 200, 68), emissive=True,
    ),
    BlockId.RUNE_STONE_ORE: BlockDef(
        BlockId.RUNE_STONE_ORE, "rune_stone_ore", True, True, 3.40, "pickaxe", "rune_stone_ore", 1,
        atlas_top=TILE_RUNE_STONE_ORE, atlas_side=TILE_RUNE_STONE_ORE, atlas_bottom=TILE_SLATE,
        base_color=(112, 162, 248), emissive=True,
    ),
    BlockId.AETHER_ORE: BlockDef(
        BlockId.AETHER_ORE, "aether_ore", True, True, 3.80, "pickaxe", "aether_ore", 1,
        atlas_top=TILE_AETHER_ORE, atlas_side=TILE_AETHER_ORE, atlas_bottom=TILE_SLATE,
        base_color=(164, 118, 255), emissive=True,
    ),
    # v0.8.0 Phase 1 신규 원목 3종 (29..31)
    BlockId.PINE_LOG: BlockDef(
        BlockId.PINE_LOG, "pine_log", True, True, 1.20, "axe", "pine_log", 1,
        atlas_top=TILE_PINE_LOG_TOP, atlas_side=TILE_PINE_LOG_SIDE, atlas_bottom=TILE_PINE_LOG_TOP,
        base_color=(110, 76, 46),
    ),
    BlockId.FROST_LOG: BlockDef(
        BlockId.FROST_LOG, "frost_log", True, True, 1.45, "axe", "frost_log", 1,
        atlas_top=TILE_FROST_LOG_TOP, atlas_side=TILE_FROST_LOG_SIDE, atlas_bottom=TILE_FROST_LOG_TOP,
        base_color=(136, 170, 194),
    ),
    BlockId.CRYSTAL_LOG: BlockDef(
        BlockId.CRYSTAL_LOG, "crystal_log", True, True, 1.80, "axe", "crystal_log", 1,
        atlas_top=TILE_CRYSTAL_LOG_TOP, atlas_side=TILE_CRYSTAL_LOG_SIDE, atlas_bottom=TILE_CRYSTAL_LOG_TOP,
        base_color=(126, 118, 224), emissive=True,
    ),
    # v0.8.0 Phase 1 신규 약초 8종 (32..39, 비고체·비차폐 채집 식생)
    BlockId.HERB_SUNLEAF: BlockDef(
        BlockId.HERB_SUNLEAF, "herb_sunleaf", False, False, 0.25, "none", "herb_sunleaf", 1,
        bonus_drops=(("carrot_seed", 1, 0.20), ("potato_seed", 1, 0.20)),
        atlas_top=TILE_HERB_SUNLEAF, atlas_side=TILE_HERB_SUNLEAF, atlas_bottom=TILE_HERB_SUNLEAF,
        base_color=(234, 212, 74),
    ),
    BlockId.HERB_BRIAR: BlockDef(
        BlockId.HERB_BRIAR, "herb_briar", False, False, 0.25, "none", "herb_briar", 1,
        bonus_drops=(("pumpkin_seed", 1, 0.25),),
        atlas_top=TILE_HERB_BRIAR, atlas_side=TILE_HERB_BRIAR, atlas_bottom=TILE_HERB_BRIAR,
        base_color=(168, 92, 68),
    ),
    BlockId.HERB_MOONSHROOM: BlockDef(
        BlockId.HERB_MOONSHROOM, "herb_moonshroom", False, False, 0.25, "none", "herb_moonshroom", 1,
        atlas_top=TILE_HERB_MOONSHROOM, atlas_side=TILE_HERB_MOONSHROOM, atlas_bottom=TILE_HERB_MOONSHROOM,
        base_color=(142, 168, 244), emissive=True,
    ),
    BlockId.HERB_FROSTMINT: BlockDef(
        BlockId.HERB_FROSTMINT, "herb_frostmint", False, False, 0.25, "none", "herb_frostmint", 1,
        bonus_drops=(("frostberry_seed", 1, 0.25),),
        atlas_top=TILE_HERB_FROSTMINT, atlas_side=TILE_HERB_FROSTMINT, atlas_bottom=TILE_HERB_FROSTMINT,
        base_color=(124, 232, 236),
    ),
    BlockId.HERB_SULFURMOSS: BlockDef(
        BlockId.HERB_SULFURMOSS, "herb_sulfurmoss", False, False, 0.25, "none", "herb_sulfurmoss", 1,
        atlas_top=TILE_HERB_SULFURMOSS, atlas_side=TILE_HERB_SULFURMOSS, atlas_bottom=TILE_HERB_SULFURMOSS,
        base_color=(204, 194, 62),
    ),
    BlockId.HERB_CRYSTALLOTUS: BlockDef(
        BlockId.HERB_CRYSTALLOTUS, "herb_crystallotus", False, False, 0.25, "none", "herb_crystallotus", 1,
        bonus_drops=(("crystal_herb_seed", 1, 0.25),),
        atlas_top=TILE_HERB_CRYSTALLOTUS, atlas_side=TILE_HERB_CRYSTALLOTUS, atlas_bottom=TILE_HERB_CRYSTALLOTUS,
        base_color=(108, 224, 250), emissive=True,
    ),
    BlockId.HERB_STARFLOWER: BlockDef(
        BlockId.HERB_STARFLOWER, "herb_starflower", False, False, 0.25, "none", "herb_starflower", 1,
        atlas_top=TILE_HERB_STARFLOWER, atlas_side=TILE_HERB_STARFLOWER, atlas_bottom=TILE_HERB_STARFLOWER,
        base_color=(246, 226, 132), emissive=True,
    ),
    BlockId.HERB_BLOODTHORN: BlockDef(
        BlockId.HERB_BLOODTHORN, "herb_bloodthorn", False, False, 0.30, "none", "herb_bloodthorn", 1,
        atlas_top=TILE_HERB_BLOODTHORN, atlas_side=TILE_HERB_BLOODTHORN, atlas_bottom=TILE_HERB_BLOODTHORN,
        base_color=(196, 48, 72),
    ),
}


_DEFAULT_SURFACE_MATERIAL = SurfaceMaterial(
    name="stone",
    friction=1.00,
    restitution=0.42,
    drag=0.00,
    color_hex="#CBD5E1",
)

SURFACE_MATERIALS: dict[BlockId, SurfaceMaterial] = {
    BlockId.AIR: SurfaceMaterial("air", friction=0.80, restitution=0.20, drag=0.05, color_hex="#CBD5E1"),
    BlockId.GRASS: SurfaceMaterial("grass", friction=0.92, restitution=0.26, drag=0.08, color_hex="#60B24C"),
    BlockId.DIRT: SurfaceMaterial("dirt", friction=0.92, restitution=0.24, drag=0.10, color_hex="#8A603E"),
    BlockId.STONE: SurfaceMaterial("stone", friction=1.00, restitution=0.42, drag=0.00, color_hex="#828892"),
    BlockId.SAND: SurfaceMaterial("sand", friction=0.82, restitution=0.20, drag=0.22, color_hex="#DEC88A"),
    BlockId.WATER: SurfaceMaterial("water", friction=0.60, restitution=0.20, drag=0.65, color_hex="#3098D6"),
    BlockId.SNOW: SurfaceMaterial("snow", friction=0.55, restitution=0.22, drag=0.14, color_hex="#ECF4FC"),
    BlockId.WOOD_LOG: SurfaceMaterial("wood", friction=0.94, restitution=0.34, drag=0.04, color_hex="#7A5230"),
    BlockId.LEAVES: SurfaceMaterial("foliage", friction=0.84, restitution=0.22, drag=0.18, color_hex="#388A3E"),
    BlockId.PLANKS: SurfaceMaterial("wood", friction=0.95, restitution=0.36, drag=0.03, color_hex="#B2804C"),
    BlockId.COBBLESTONE: SurfaceMaterial("stone", friction=1.00, restitution=0.44, drag=0.00, color_hex="#70767E"),
    BlockId.COAL_ORE: SurfaceMaterial("stone", friction=1.00, restitution=0.42, drag=0.00, color_hex="#484C54"),
    BlockId.COPPER_ORE: SurfaceMaterial("ore", friction=1.00, restitution=0.45, drag=0.00, color_hex="#C27248"),
    BlockId.IRON_ORE: SurfaceMaterial("ore", friction=1.00, restitution=0.46, drag=0.00, color_hex="#BCAEA2"),
    BlockId.CRYSTAL_ORE: SurfaceMaterial("crystal", friction=0.96, restitution=0.48, drag=0.00, color_hex="#4EE0F0"),
    BlockId.CRYSTAL_BLOCK: SurfaceMaterial("crystal", friction=0.96, restitution=0.50, drag=0.00, color_hex="#8A6CFF"),
    BlockId.SLATE_STONE: SurfaceMaterial("stone", friction=1.00, restitution=0.44, drag=0.00, color_hex="#4A4C62"),
    BlockId.FLOWER_PATCH: SurfaceMaterial("foliage", friction=0.88, restitution=0.22, drag=0.12, color_hex="#F4C648"),
    BlockId.BERRY_BUSH: SurfaceMaterial("foliage", friction=0.86, restitution=0.22, drag=0.16, color_hex="#D63E5C"),
    BlockId.FARMLAND: SurfaceMaterial("dirt", friction=0.88, restitution=0.22, drag=0.16, color_hex="#623E22"),
    BlockId.BRIDGE_PLANK: SurfaceMaterial("wood", friction=0.95, restitution=0.36, drag=0.03, color_hex="#9E7244"),
    # v0.8.0 Phase 1 신규 블록 표면 재질 (21..39)
    BlockId.TIN_ORE: SurfaceMaterial("ore", friction=1.00, restitution=0.45, drag=0.00, color_hex="#B2BEC6"),
    BlockId.SILVER_ORE: SurfaceMaterial("ore", friction=1.00, restitution=0.46, drag=0.00, color_hex="#D6E0EC"),
    BlockId.FROST_IRON_ORE: SurfaceMaterial("ore", friction=0.92, restitution=0.46, drag=0.00, color_hex="#7EC4EC"),
    BlockId.OBSIDIAN_ORE: SurfaceMaterial("stone", friction=1.00, restitution=0.48, drag=0.00, color_hex="#483660"),
    BlockId.AMBER_ORE: SurfaceMaterial("crystal", friction=0.96, restitution=0.46, drag=0.00, color_hex="#EAA434"),
    BlockId.ANCIENT_GOLD_ORE: SurfaceMaterial("ore", friction=1.00, restitution=0.47, drag=0.00, color_hex="#F4C844"),
    BlockId.RUNE_STONE_ORE: SurfaceMaterial("crystal", friction=0.98, restitution=0.48, drag=0.00, color_hex="#70A2F8"),
    BlockId.AETHER_ORE: SurfaceMaterial("crystal", friction=0.96, restitution=0.50, drag=0.00, color_hex="#A476FF"),
    BlockId.PINE_LOG: SurfaceMaterial("wood", friction=0.94, restitution=0.34, drag=0.04, color_hex="#6E4C2E"),
    BlockId.FROST_LOG: SurfaceMaterial("wood", friction=0.86, restitution=0.34, drag=0.06, color_hex="#88AAC2"),
    BlockId.CRYSTAL_LOG: SurfaceMaterial("crystal", friction=0.94, restitution=0.42, drag=0.02, color_hex="#7E76E0"),
    BlockId.HERB_SUNLEAF: SurfaceMaterial("foliage", friction=0.88, restitution=0.22, drag=0.12, color_hex="#EAD44A"),
    BlockId.HERB_BRIAR: SurfaceMaterial("foliage", friction=0.86, restitution=0.22, drag=0.14, color_hex="#A85C44"),
    BlockId.HERB_MOONSHROOM: SurfaceMaterial("foliage", friction=0.88, restitution=0.24, drag=0.12, color_hex="#8EA8F4"),
    BlockId.HERB_FROSTMINT: SurfaceMaterial("foliage", friction=0.82, restitution=0.22, drag=0.12, color_hex="#7CE8EC"),
    BlockId.HERB_SULFURMOSS: SurfaceMaterial("foliage", friction=0.88, restitution=0.22, drag=0.14, color_hex="#CCC23E"),
    BlockId.HERB_CRYSTALLOTUS: SurfaceMaterial("crystal", friction=0.90, restitution=0.26, drag=0.10, color_hex="#6CE0FA"),
    BlockId.HERB_STARFLOWER: SurfaceMaterial("foliage", friction=0.88, restitution=0.24, drag=0.10, color_hex="#F6E284"),
    BlockId.HERB_BLOODTHORN: SurfaceMaterial("foliage", friction=0.86, restitution=0.22, drag=0.16, color_hex="#C43048"),
}


def get_surface_material(block_id: BlockId) -> SurfaceMaterial:
    """블록 ID에 대응하는 표면 물리 재질을 반환한다(미등록·비정상 입력은 기본 석재 폴백)."""
    if isinstance(block_id, bool) or not isinstance(block_id, (BlockId, int)):
        return _DEFAULT_SURFACE_MATERIAL
    try:
        key = block_id if isinstance(block_id, BlockId) else BlockId(block_id)
    except (TypeError, ValueError):
        return _DEFAULT_SURFACE_MATERIAL
    return SURFACE_MATERIALS.get(key, _DEFAULT_SURFACE_MATERIAL)
