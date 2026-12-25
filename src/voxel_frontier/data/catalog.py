"""블록·아이템·구조물·레시피·바이옴·몬스터·스킬 단일 카탈로그.

Spec: spec.md §14 실데이터 기준표
Invariant: 모든 ID 는 이 파일에서 정의되며 다른 모듈에 중복 하드코딩하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import json
from pathlib import Path
import re

from voxel_frontier.core.types import BiomeId, BlockId, SurfaceMaterial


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
    atlas_top: int = 0           # 타일 인덱스 (0..15)
    atlas_side: int = 0
    atlas_bottom: int = 0
    base_color: tuple[int, int, int] = (200, 200, 200)
    emissive: bool = False


@dataclass(frozen=True, slots=True)
class ItemDef:
    item_id: str
    name_key: str
    kind: str                    # resource | block | structure | weapon_sword | weapon_axe | weapon_bow | weapon_staff | tool_pickaxe | tool_hoe | tool_fishing | armor | food | potion | seed | vehicle | summon | trophy
    max_stack: int = 99
    atk: int = 0
    defense: int = 0
    attack_speed: float = 0.35
    attack_range: float = 2.5
    tool_power: float = 1.0
    stamina_cost: float = 0.0
    place_block_id: BlockId | None = None
    place_structure: str | None = None
    hunger_restore: float = 0.0
    hp_restore: float = 0.0
    stamina_restore: float = 0.0
    buff_attack_mult: float = 1.0
    buff_speed_mult: float = 1.0
    buff_duration: float = 0.0
    summon_boss: str | None = None
    place_vehicle: str | None = None
    color_hex: str = "#CBD5E1"
    desc_key: str = ""


@dataclass(frozen=True, slots=True)
class StructureDef:
    structure_type: str
    name_key: str
    solid: bool
    max_hp: int
    light_radius: float = 0.0
    light_color: tuple[float, float, float] = (1.0, 0.78, 0.42)
    interactable: bool = False
    is_door: bool = False
    is_turret: bool = False
    turret_range: float = 9.0
    turret_cooldown: float = 1.35
    turret_damage: int = 18
    trap_damage: int = 0
    trap_range: float = 0.0
    trap_interval: float = 0.9
    slow_duration: float = 0.0
    color_hex: str = "#A88255"
    phase: int = 1
    is_station: bool = False
    craft_category: str = ""


@dataclass(frozen=True, slots=True)
class RecipeDef:
    recipe_id: str
    category: str                # basic | gear | build | station | smelt | cook | alchemy
    output_item: str
    output_qty: int
    ingredients: tuple[tuple[str, int], ...]
    station: str | None = None   # None | "workbench" | "furnace" | "cooking_pot" | "alchemy_bench"


@dataclass(frozen=True, slots=True)
class EnemyDef:
    enemy_id: str
    name_key: str
    biome: BiomeId | None
    max_hp: int
    atk: int
    defense: int
    move_speed: float
    xp_reward: int
    aggro_range: float = 12.0
    attack_range: float = 1.65
    attack_cooldown: float = 1.25
    is_ranged: bool = False
    is_boss: bool = False
    drops: tuple[tuple[str, int, float], ...] = ()
    body_color: str = "#4ADE80"
    size: tuple[float, float, float] = (0.9, 0.9, 0.9)
    phase: int = 1


@dataclass(frozen=True, slots=True)
class SkillDef:
    skill_id: str
    name_key: str
    stamina_cost: float
    cooldown: float
    radius: float
    damage_mult: float
    knockback: float
    heal_ratio: float = 0.0
    buff_mult: float = 1.0
    buff_duration: float = 0.0


@dataclass(frozen=True, slots=True)
class BiomeDef:
    biome_id: BiomeId
    name_key: str
    ground_color: str


@dataclass(frozen=True, slots=True)
class MilestoneDef:
    """개척 마일스톤 순수 데이터 정의."""

    milestone_id: str
    title_key: str
    hint_key: str
    metric: str
    target: int
    xp_reward: int
    bonus_item: str | None = None
    bonus_qty: int = 0


# 장비 강화 단계 상한 및 단계별 재료 비용 (단일 진실 원천)
MAX_UPGRADE_LEVEL = 5

UPGRADE_COSTS: dict[int, tuple[tuple[str, int], ...]] = {
    0: (("copper_ingot", 2),),
    1: (("iron_ingot", 2),),
    2: (("iron_ingot", 3), ("coal", 2)),
    3: (("crystal_shard", 3), ("iron_ingot", 2)),
    4: (("crystal_shard", 5), ("iron_ingot", 4)),
}


# 아틀라스 타일 인덱스 (4×4 = 16 타일, 추가로 색 틴팅과 조합)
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


STRUCTURES: dict[str, StructureDef] = {
    "campfire": StructureDef(
        "campfire", "struct.campfire", solid=False, max_hp=120,
        light_radius=10.0, light_color=(1.0, 0.66, 0.28), interactable=True, color_hex="#F97316",
    ),
    "workbench": StructureDef(
        "workbench", "struct.workbench", solid=True, max_hp=140,
        interactable=True, color_hex="#B47B44",
        is_station=True, craft_category="gear",
    ),
    "furnace": StructureDef(
        "furnace", "struct.furnace", solid=True, max_hp=180,
        light_radius=6.0, light_color=(1.0, 0.50, 0.20), interactable=True, color_hex="#6B7280",
        is_station=True, craft_category="smelt",
    ),
    "chest": StructureDef(
        "chest", "struct.chest", solid=True, max_hp=140,
        interactable=True, color_hex="#C0843D",
    ),
    "torch": StructureDef(
        "torch", "struct.torch", solid=False, max_hp=40,
        light_radius=9.0, light_color=(1.0, 0.80, 0.42), color_hex="#FBBF24",
    ),
    "wood_wall": StructureDef(
        "wood_wall", "struct.wood_wall", solid=True, max_hp=160, color_hex="#9C6639",
    ),
    "stone_wall": StructureDef(
        "stone_wall", "struct.stone_wall", solid=True, max_hp=320, color_hex="#848B96",
    ),
    "wood_door": StructureDef(
        "wood_door", "struct.wood_door", solid=True, max_hp=130,
        interactable=True, is_door=True, color_hex="#B07D4F",
    ),
    "wood_stairs": StructureDef(
        "wood_stairs", "struct.wood_stairs", solid=True, max_hp=120, color_hex="#C49A6C",
    ),
    "arrow_turret": StructureDef(
        "arrow_turret", "struct.arrow_turret", solid=True, max_hp=200,
        is_turret=True, turret_range=9.0, turret_cooldown=1.35, turret_damage=18, color_hex="#38BDF8",
    ),
    # Phase 2 생활·방어 구조물
    "alchemy_bench": StructureDef(
        "alchemy_bench", "struct.alchemy_bench", solid=True, max_hp=140,
        light_radius=5.0, light_color=(0.72, 0.45, 1.0), interactable=True, color_hex="#8B5CF6", phase=2,
        is_station=True, craft_category="alchemy",
    ),
    "farmland_plot": StructureDef(
        "farmland_plot", "struct.farmland_plot", solid=False, max_hp=60,
        interactable=True, color_hex="#6D4424", phase=2,
    ),
    "cooking_pot": StructureDef(
        "cooking_pot", "struct.cooking_pot", solid=True, max_hp=120,
        light_radius=5.5, light_color=(1.0, 0.62, 0.25), interactable=True, color_hex="#374151", phase=2,
        is_station=True, craft_category="cook",
    ),
    "spike_trap": StructureDef(
        "spike_trap", "struct.spike_trap", solid=False, max_hp=120,
        trap_damage=14, trap_range=0.95, trap_interval=0.90, color_hex="#94A3B8", phase=2,
    ),
    "slow_trap": StructureDef(
        "slow_trap", "struct.slow_trap", solid=False, max_hp=120,
        trap_range=1.25, trap_interval=0.45, slow_duration=1.8, color_hex="#22C55E", phase=2,
    ),
    # Phase 3 수송·웨이포인트 구조물
    "rail_track": StructureDef(
        "rail_track", "struct.rail_track", solid=False, max_hp=120,
        color_hex="#64748B", phase=3,
    ),
    "waypoint_obelisk": StructureDef(
        "waypoint_obelisk", "struct.waypoint_obelisk", solid=True, max_hp=400,
        light_radius=8.5, light_color=(0.35, 0.85, 1.0), interactable=True, color_hex="#38BDF8", phase=3,
    ),
    "forest_pedestal": StructureDef(
        "forest_pedestal", "struct.forest_pedestal", solid=True, max_hp=250,
        light_radius=6.0, light_color=(0.20, 0.85, 0.45), color_hex="#16A34A", phase=3,
    ),
    "mountain_pedestal": StructureDef(
        "mountain_pedestal", "struct.mountain_pedestal", solid=True, max_hp=280,
        light_radius=6.0, light_color=(0.75, 0.82, 0.92), color_hex="#94A3B8", phase=3,
    ),
    "crystal_pedestal": StructureDef(
        "crystal_pedestal", "struct.crystal_pedestal", solid=True, max_hp=280,
        light_radius=7.0, light_color=(0.68, 0.42, 1.0), color_hex="#8B5CF6", phase=3,
    ),
}


ITEMS: dict[str, ItemDef] = {
    # 자원
    "dirt": ItemDef("dirt", "item.dirt", "block", place_block_id=BlockId.DIRT, color_hex="#8A603E"),
    "cobblestone": ItemDef("cobblestone", "item.cobblestone", "block", place_block_id=BlockId.COBBLESTONE, color_hex="#7A828E"),
    "sand": ItemDef("sand", "item.sand", "block", place_block_id=BlockId.SAND, color_hex="#DEC88A"),
    "snow": ItemDef("snow", "item.snow", "block", place_block_id=BlockId.SNOW, color_hex="#ECF4FC"),
    "wood_log": ItemDef("wood_log", "item.wood_log", "block", place_block_id=BlockId.WOOD_LOG, color_hex="#7A5230"),
    "planks": ItemDef("planks", "item.planks", "block", place_block_id=BlockId.PLANKS, color_hex="#B2804C"),
    "bridge_plank": ItemDef("bridge_plank", "item.bridge_plank", "block", place_block_id=BlockId.BRIDGE_PLANK, color_hex="#9E7244"),
    "wood_stick": ItemDef("wood_stick", "item.wood_stick", "resource", color_hex="#A47148"),
    "fiber": ItemDef("fiber", "item.fiber", "resource", color_hex="#68B064"),
    "coal": ItemDef("coal", "item.coal", "resource", color_hex="#334155"),
    "copper_ore": ItemDef("copper_ore", "item.copper_ore", "resource", color_hex="#C27248"),
    "copper_ingot": ItemDef("copper_ingot", "item.copper_ingot", "resource", color_hex="#E08B55"),
    "iron_ore": ItemDef("iron_ore", "item.iron_ore", "resource", color_hex="#BCAAA4"),
    "iron_ingot": ItemDef("iron_ingot", "item.iron_ingot", "resource", color_hex="#D1D5DB"),
    "crystal_shard": ItemDef("crystal_shard", "item.crystal_shard", "resource", color_hex="#38E0F0"),
    "crystal_block": ItemDef("crystal_block", "item.crystal_block", "block", place_block_id=BlockId.CRYSTAL_BLOCK, color_hex="#8A6CFF"),
    "slime_gel": ItemDef("slime_gel", "item.slime_gel", "resource", color_hex="#4ADE80"),
    # 음식 & 물약
    "berry": ItemDef("berry", "item.berry", "food", max_stack=40, hunger_restore=14, hp_restore=8, color_hex="#E11D48"),
    "raw_meat": ItemDef("raw_meat", "item.raw_meat", "food", max_stack=30, hunger_restore=18, hp_restore=6, color_hex="#F87171"),
    "cooked_meat": ItemDef("cooked_meat", "item.cooked_meat", "food", max_stack=30, hunger_restore=44, hp_restore=30, buff_attack_mult=1.18, buff_duration=35.0, color_hex="#C2410C"),
    "cooked_berry": ItemDef("cooked_berry", "item.cooked_berry", "food", max_stack=40, hunger_restore=24, hp_restore=16, color_hex="#FB7185"),
    "ration": ItemDef("ration", "item.ration", "food", max_stack=20, hunger_restore=40, hp_restore=24, buff_attack_mult=1.0, buff_duration=0.0, color_hex="#FACC15"),
    "wheat": ItemDef("wheat", "item.wheat", "resource", max_stack=99, color_hex="#FBBF24"),
    "bread": ItemDef("bread", "item.bread", "food", max_stack=30, hunger_restore=42, hp_restore=22, color_hex="#D97706"),
    "berry_jam": ItemDef("berry_jam", "item.berry_jam", "food", max_stack=20, hunger_restore=32, hp_restore=26, buff_speed_mult=1.20, buff_duration=30.0, color_hex="#BE123C"),
    "raw_fish": ItemDef("raw_fish", "item.raw_fish", "food", max_stack=30, hunger_restore=16, hp_restore=6, color_hex="#38BDF8"),
    "cooked_fish": ItemDef("cooked_fish", "item.cooked_fish", "food", max_stack=30, hunger_restore=38, hp_restore=26, buff_speed_mult=1.15, buff_duration=30.0, color_hex="#0284C7"),
    "hearty_stew": ItemDef("hearty_stew", "item.hearty_stew", "food", max_stack=20, hunger_restore=70, hp_restore=52, buff_attack_mult=1.25, buff_speed_mult=1.15, buff_duration=60.0, color_hex="#EA580C"),
    "hp_potion": ItemDef("hp_potion", "item.hp_potion", "potion", max_stack=20, hp_restore=55, color_hex="#F43F5E"),
    "stamina_potion": ItemDef("stamina_potion", "item.stamina_potion", "potion", max_stack=20, stamina_restore=100, buff_speed_mult=1.25, buff_duration=15.0, color_hex="#10B981"),
    "power_elixir": ItemDef("power_elixir", "item.power_elixir", "potion", max_stack=15, buff_attack_mult=1.35, buff_duration=35.0, color_hex="#A855F7"),
    # 무기 / 도구
    "wood_sword": ItemDef("wood_sword", "item.wood_sword", "weapon_sword", max_stack=1, atk=10, attack_speed=0.32, attack_range=2.5, color_hex="#C89F74"),
    "stone_sword": ItemDef("stone_sword", "item.stone_sword", "weapon_sword", max_stack=1, atk=16, attack_speed=0.32, attack_range=2.6, color_hex="#9CA3AF"),
    "copper_sword": ItemDef("copper_sword", "item.copper_sword", "weapon_sword", max_stack=1, atk=22, attack_speed=0.31, attack_range=2.65, color_hex="#D97742"),
    "iron_sword": ItemDef("iron_sword", "item.iron_sword", "weapon_sword", max_stack=1, atk=28, attack_speed=0.30, attack_range=2.7, color_hex="#E5E7EB"),
    "crystal_sword": ItemDef("crystal_sword", "item.crystal_sword", "weapon_sword", max_stack=1, atk=42, attack_speed=0.31, attack_range=2.9, color_hex="#38BDF8"),
    "wood_axe": ItemDef("wood_axe", "item.wood_axe", "weapon_axe", max_stack=1, atk=12, attack_speed=0.46, attack_range=2.4, tool_power=1.6, color_hex="#A47148"),
    "iron_axe": ItemDef("iron_axe", "item.iron_axe", "weapon_axe", max_stack=1, atk=26, attack_speed=0.44, attack_range=2.55, tool_power=3.0, color_hex="#D1D5DB"),
    "wood_bow": ItemDef("wood_bow", "item.wood_bow", "weapon_bow", max_stack=1, atk=13, attack_speed=0.52, attack_range=14.0, stamina_cost=8.0, color_hex="#B07D4F"),
    "crystal_staff": ItemDef("crystal_staff", "item.crystal_staff", "weapon_staff", max_stack=1, atk=30, attack_speed=0.62, attack_range=12.0, stamina_cost=14.0, color_hex="#A78BFA"),
    "wood_pickaxe": ItemDef("wood_pickaxe", "item.wood_pickaxe", "tool_pickaxe", max_stack=1, atk=5, tool_power=1.6, attack_range=6.0, color_hex="#B48352"),
    "stone_pickaxe": ItemDef("stone_pickaxe", "item.stone_pickaxe", "tool_pickaxe", max_stack=1, atk=7, tool_power=2.3, attack_range=6.0, color_hex="#94A3B8"),
    "copper_pickaxe": ItemDef("copper_pickaxe", "item.copper_pickaxe", "tool_pickaxe", max_stack=1, atk=8, tool_power=2.75, attack_range=6.0, color_hex="#D97742"),
    "iron_pickaxe": ItemDef("iron_pickaxe", "item.iron_pickaxe", "tool_pickaxe", max_stack=1, atk=9, tool_power=3.2, attack_range=6.0, color_hex="#CBD5E1"),
    "hoe": ItemDef("hoe", "item.hoe", "tool_hoe", max_stack=1, atk=4, tool_power=1.2, attack_range=6.0, color_hex="#9A6B42"),
    "fishing_rod": ItemDef("fishing_rod", "item.fishing_rod", "tool_fishing", max_stack=1, atk=2, attack_range=6.5, color_hex="#0EA5E9"),
    "wheat_seed": ItemDef("wheat_seed", "item.wheat_seed", "seed", max_stack=60, color_hex="#A3E635"),
    # 방어구
    "leather_armor": ItemDef("leather_armor", "item.leather_armor", "armor", max_stack=1, defense=10, color_hex="#92400E"),
    "copper_armor": ItemDef("copper_armor", "item.copper_armor", "armor", max_stack=1, defense=17, color_hex="#C86D3B"),
    "iron_armor": ItemDef("iron_armor", "item.iron_armor", "armor", max_stack=1, defense=24, color_hex="#9CA3AF"),
    "crystal_armor": ItemDef("crystal_armor", "item.crystal_armor", "armor", max_stack=1, defense=38, color_hex="#60A5FA"),
    # 배치 가능 구조물
    "campfire": ItemDef("campfire", "item.campfire", "structure", max_stack=10, place_structure="campfire", color_hex="#F97316"),
    "workbench": ItemDef("workbench", "item.workbench", "structure", max_stack=10, place_structure="workbench", color_hex="#B47B44"),
    "furnace": ItemDef("furnace", "item.furnace", "structure", max_stack=10, place_structure="furnace", color_hex="#6B7280"),
    "chest": ItemDef("chest", "item.chest", "structure", max_stack=10, place_structure="chest", color_hex="#C0843D"),
    "torch": ItemDef("torch", "item.torch", "structure", max_stack=50, place_structure="torch", color_hex="#FBBF24"),
    "wood_wall": ItemDef("wood_wall", "item.wood_wall", "structure", max_stack=50, place_structure="wood_wall", color_hex="#9C6639"),
    "stone_wall": ItemDef("stone_wall", "item.stone_wall", "structure", max_stack=50, place_structure="stone_wall", color_hex="#848B96"),
    "wood_door": ItemDef("wood_door", "item.wood_door", "structure", max_stack=20, place_structure="wood_door", color_hex="#B07D4F"),
    "wood_stairs": ItemDef("wood_stairs", "item.wood_stairs", "structure", max_stack=30, place_structure="wood_stairs", color_hex="#C49A6C"),
    "arrow_turret": ItemDef("arrow_turret", "item.arrow_turret", "structure", max_stack=10, place_structure="arrow_turret", color_hex="#38BDF8"),
    "cooking_pot": ItemDef("cooking_pot", "item.cooking_pot", "structure", max_stack=5, place_structure="cooking_pot", color_hex="#374151"),
    "alchemy_bench": ItemDef("alchemy_bench", "item.alchemy_bench", "structure", max_stack=5, place_structure="alchemy_bench", color_hex="#8B5CF6"),
    "farmland_plot": ItemDef("farmland_plot", "item.farmland_plot", "structure", max_stack=30, place_structure="farmland_plot", color_hex="#6D4424"),
    "spike_trap": ItemDef("spike_trap", "item.spike_trap", "structure", max_stack=20, place_structure="spike_trap", color_hex="#94A3B8"),
    "slow_trap": ItemDef("slow_trap", "item.slow_trap", "structure", max_stack=20, place_structure="slow_trap", color_hex="#22C55E"),
    "rail_track": ItemDef("rail_track", "item.rail_track", "structure", max_stack=60, place_structure="rail_track", color_hex="#64748B"),
    "waypoint_obelisk": ItemDef("waypoint_obelisk", "item.waypoint_obelisk", "structure", max_stack=5, place_structure="waypoint_obelisk", color_hex="#38BDF8"),
    # 탈것 (Phase 3)
    "minecart": ItemDef("minecart", "item.minecart", "vehicle", max_stack=5, place_vehicle="minecart", color_hex="#475569"),
    "rowboat": ItemDef("rowboat", "item.rowboat", "vehicle", max_stack=5, place_vehicle="rowboat", color_hex="#92400E"),
    # 보스 소환 토템 & 전리품 (Phase 3)
    "forest_totem": ItemDef("forest_totem", "item.forest_totem", "summon", max_stack=3, summon_boss="forest_guardian", color_hex="#15803D"),
    "mountain_core": ItemDef("mountain_core", "item.mountain_core", "summon", max_stack=3, summon_boss="mountain_golem_boss", color_hex="#64748B"),
    "crystal_sigil": ItemDef("crystal_sigil", "item.crystal_sigil", "summon", max_stack=3, summon_boss="crystal_lord", color_hex="#7C3AED"),
    "forest_trophy": ItemDef("forest_trophy", "item.forest_trophy", "trophy", max_stack=5, color_hex="#22C55E"),
    "mountain_trophy": ItemDef("mountain_trophy", "item.mountain_trophy", "trophy", max_stack=5, color_hex="#94A3B8"),
    "crystal_trophy": ItemDef("crystal_trophy", "item.crystal_trophy", "trophy", max_stack=5, color_hex="#A78BFA"),
    # 보스 증표 제단
    "forest_pedestal": ItemDef("forest_pedestal", "item.forest_pedestal", "structure", max_stack=1, place_structure="forest_pedestal", color_hex="#16A34A"),
    "mountain_pedestal": ItemDef("mountain_pedestal", "item.mountain_pedestal", "structure", max_stack=1, place_structure="mountain_pedestal", color_hex="#94A3B8"),
    "crystal_pedestal": ItemDef("crystal_pedestal", "item.crystal_pedestal", "structure", max_stack=1, place_structure="crystal_pedestal", color_hex="#8B5CF6"),
}

# 모든 아이템에 기본 설명 키(desc.<item_id>)를 일관되게 연결한다.
ITEMS = {
    item_id: replace(idef, desc_key=idef.desc_key or f"desc.{item_id}")
    for item_id, idef in ITEMS.items()
}


RECIPES: list[RecipeDef] = [
    # 기초
    RecipeDef("craft_planks", "basic", "planks", 4, (("wood_log", 1),)),
    RecipeDef("craft_sticks", "basic", "wood_stick", 4, (("planks", 2),)),
    RecipeDef("craft_bridge", "basic", "bridge_plank", 4, (("planks", 2),)),
    RecipeDef("craft_torch", "basic", "torch", 4, (("wood_stick", 1), ("coal", 1))),
    RecipeDef("craft_campfire", "basic", "campfire", 1, (("wood_log", 3), ("cobblestone", 3))),
    RecipeDef("craft_workbench", "station", "workbench", 1, (("planks", 4),)),
    RecipeDef("craft_hoe", "basic", "hoe", 1, (("planks", 2), ("wood_stick", 2))),
    RecipeDef("craft_fishing_rod", "basic", "fishing_rod", 1, (("wood_stick", 3), ("fiber", 3))),
    RecipeDef("craft_farmland_plot", "build", "farmland_plot", 2, (("dirt", 2), ("wood_stick", 1))),
    # 시설 & 건축 & 함정
    RecipeDef("craft_furnace", "station", "furnace", 1, (("cobblestone", 8),), station="workbench"),
    RecipeDef("craft_chest", "station", "chest", 1, (("planks", 6), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_cooking_pot", "station", "cooking_pot", 1, (("cobblestone", 5), ("wood_log", 2)), station="workbench"),
    RecipeDef("craft_alchemy_bench", "station", "alchemy_bench", 1, (("planks", 4), ("crystal_shard", 2), ("slime_gel", 2)), station="workbench"),
    RecipeDef("craft_wood_wall", "build", "wood_wall", 4, (("planks", 4),)),
    RecipeDef("craft_stone_wall", "build", "stone_wall", 4, (("cobblestone", 4),), station="workbench"),
    RecipeDef("craft_wood_door", "build", "wood_door", 1, (("planks", 4), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_wood_stairs", "build", "wood_stairs", 4, (("planks", 4),)),
    RecipeDef("craft_arrow_turret", "build", "arrow_turret", 1, (("planks", 6), ("iron_ingot", 2), ("wood_stick", 4)), station="workbench"),
    RecipeDef("craft_spike_trap", "build", "spike_trap", 2, (("cobblestone", 2), ("iron_ingot", 1), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_slow_trap", "build", "slow_trap", 2, (("slime_gel", 2), ("fiber", 2), ("wood_stick", 1)), station="workbench"),
    RecipeDef("craft_crystal_block", "build", "crystal_block", 1, (("crystal_shard", 4),), station="workbench"),
    # 수송 & 웨이포인트 (Phase 3)
    RecipeDef("craft_rail_track", "build", "rail_track", 4, (("iron_ingot", 1), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_minecart", "build", "minecart", 1, (("iron_ingot", 5), ("planks", 4)), station="workbench"),
    RecipeDef("craft_rowboat", "build", "rowboat", 1, (("planks", 6), ("wood_stick", 2))),
    RecipeDef("craft_waypoint", "station", "waypoint_obelisk", 1, (("cobblestone", 10), ("crystal_shard", 4), ("iron_ingot", 2)), station="workbench"),
    RecipeDef("craft_forest_pedestal", "build", "forest_pedestal", 1, (("forest_trophy", 1), ("cobblestone", 4), ("wood_log", 4)), station="workbench"),
    RecipeDef("craft_mountain_pedestal", "build", "mountain_pedestal", 1, (("mountain_trophy", 1), ("cobblestone", 6), ("iron_ingot", 2)), station="workbench"),
    RecipeDef("craft_crystal_pedestal", "build", "crystal_pedestal", 1, (("crystal_trophy", 1), ("crystal_shard", 4), ("iron_ingot", 2)), station="workbench"),
    # 제련 / 요리 / 연금
    RecipeDef("smelt_copper", "smelt", "copper_ingot", 1, (("copper_ore", 1), ("coal", 1)), station="furnace"),
    RecipeDef("smelt_iron", "smelt", "iron_ingot", 1, (("iron_ore", 1), ("coal", 1)), station="furnace"),
    RecipeDef("cook_meat", "cook", "cooked_meat", 1, (("raw_meat", 1),), station="cooking_pot"),
    RecipeDef("cook_berry", "basic", "cooked_berry", 1, (("berry", 2),)),
    RecipeDef("craft_ration", "basic", "ration", 1, (("cooked_berry", 1), ("slime_gel", 1))),
    RecipeDef("cook_fish", "cook", "cooked_fish", 1, (("raw_fish", 1),), station="cooking_pot"),
    RecipeDef("cook_bread", "cook", "bread", 1, (("wheat", 3),), station="cooking_pot"),
    RecipeDef("cook_berry_jam", "cook", "berry_jam", 1, (("berry", 3), ("wheat", 1)), station="cooking_pot"),
    RecipeDef("cook_hearty_stew", "cook", "hearty_stew", 1, (("raw_meat", 1), ("raw_fish", 1), ("wheat", 2)), station="cooking_pot"),
    RecipeDef("brew_hp_potion", "alchemy", "hp_potion", 1, (("slime_gel", 2), ("berry", 2)), station="alchemy_bench"),
    RecipeDef("brew_stamina_potion", "alchemy", "stamina_potion", 1, (("fiber", 3), ("crystal_shard", 1)), station="alchemy_bench"),
    RecipeDef("brew_power_elixir", "alchemy", "power_elixir", 1, (("slime_gel", 2), ("crystal_shard", 2), ("raw_meat", 1)), station="alchemy_bench"),
    # 장비 & 보스 토템
    RecipeDef("craft_stone_sword", "gear", "stone_sword", 1, (("cobblestone", 3), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_stone_pickaxe", "gear", "stone_pickaxe", 1, (("cobblestone", 3), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_wood_bow", "gear", "wood_bow", 1, (("wood_stick", 4), ("fiber", 3)), station="workbench"),
    RecipeDef("craft_copper_sword", "gear", "copper_sword", 1, (("copper_ingot", 3), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_copper_pickaxe", "gear", "copper_pickaxe", 1, (("copper_ingot", 3), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_copper_armor", "gear", "copper_armor", 1, (("copper_ingot", 5), ("fiber", 2)), station="workbench"),
    RecipeDef("craft_iron_sword", "gear", "iron_sword", 1, (("iron_ingot", 3), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_iron_axe", "gear", "iron_axe", 1, (("iron_ingot", 3), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_iron_pickaxe", "gear", "iron_pickaxe", 1, (("iron_ingot", 3), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_crystal_sword", "gear", "crystal_sword", 1, (("crystal_shard", 5), ("iron_ingot", 2), ("wood_stick", 2)), station="workbench"),
    RecipeDef("craft_crystal_staff", "gear", "crystal_staff", 1, (("crystal_shard", 5), ("wood_stick", 3)), station="workbench"),
    RecipeDef("craft_leather_armor", "gear", "leather_armor", 1, (("fiber", 5), ("slime_gel", 2)), station="workbench"),
    RecipeDef("craft_iron_armor", "gear", "iron_armor", 1, (("iron_ingot", 6),), station="workbench"),
    RecipeDef("craft_crystal_armor", "gear", "crystal_armor", 1, (("crystal_shard", 6), ("iron_ingot", 3)), station="workbench"),
    RecipeDef("craft_forest_totem", "gear", "forest_totem", 1, (("wood_log", 8), ("slime_gel", 4), ("berry", 4)), station="workbench"),
    RecipeDef("craft_mountain_core", "gear", "mountain_core", 1, (("cobblestone", 10), ("iron_ingot", 4), ("coal", 4)), station="workbench"),
    RecipeDef("craft_crystal_sigil", "gear", "crystal_sigil", 1, (("crystal_shard", 8), ("iron_ingot", 3)), station="alchemy_bench"),
]

RECIPE_MAP: dict[str, RecipeDef] = {r.recipe_id: r for r in RECIPES}


ENEMIES: dict[str, EnemyDef] = {
    "slime": EnemyDef(
        "slime", "enemy.slime", BiomeId.MEADOW_RIVER,
        max_hp=32, atk=7, defense=2, move_speed=2.8, xp_reward=18,
        drops=(("slime_gel", 1, 0.90), ("berry", 1, 0.30)),
        body_color="#4ADE80", size=(0.85, 0.68, 0.85),
    ),
    "goblin": EnemyDef(
        "goblin", "enemy.goblin", BiomeId.FOREST,
        max_hp=48, atk=11, defense=5, move_speed=4.2, xp_reward=28,
        drops=(("wood_log", 1, 0.50), ("copper_ore", 1, 0.30), ("coal", 1, 0.35)),
        body_color="#65A30D", size=(0.75, 1.25, 0.75),
    ),
    "wolf": EnemyDef(
        "wolf", "enemy.wolf", BiomeId.FOREST,
        max_hp=42, atk=13, defense=4, move_speed=5.4, xp_reward=32,
        drops=(("raw_meat", 1, 0.85), ("fiber", 1, 0.50)),
        body_color="#64748B", size=(0.75, 0.82, 1.25),
    ),
    "rock_golem": EnemyDef(
        "rock_golem", "enemy.rock_golem", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=95, atk=18, defense=14, move_speed=2.5, xp_reward=55,
        attack_range=2.1, attack_cooldown=1.65,
        drops=(("cobblestone", 3, 1.0), ("iron_ore", 1, 0.55)),
        body_color="#94A3B8", size=(1.25, 1.85, 1.25),
    ),
    "crystal_wisp": EnemyDef(
        "crystal_wisp", "enemy.crystal_wisp", BiomeId.ANCIENT_CRYSTAL,
        max_hp=62, atk=15, defense=8, move_speed=4.0, xp_reward=48,
        attack_range=10.5, attack_cooldown=1.75, is_ranged=True,
        drops=(("crystal_shard", 1, 0.90),),
        body_color="#38E0F0", size=(0.82, 1.25, 0.82),
    ),
    # Phase 3 보스 3종
    "forest_guardian": EnemyDef(
        "forest_guardian", "enemy.forest_guardian", BiomeId.FOREST,
        max_hp=680, atk=24, defense=12, move_speed=3.4, xp_reward=320,
        aggro_range=32.0, attack_range=2.8, attack_cooldown=1.4, is_boss=True, phase=3,
        drops=(("forest_trophy", 1, 1.0), ("crystal_shard", 4, 1.0), ("iron_ingot", 4, 1.0)),
        body_color="#166534", size=(2.2, 3.2, 2.2),
    ),
    "mountain_golem_boss": EnemyDef(
        "mountain_golem_boss", "enemy.mountain_golem_boss", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=950, atk=32, defense=20, move_speed=2.9, xp_reward=450,
        aggro_range=36.0, attack_range=3.0, attack_cooldown=1.6, is_boss=True, phase=3,
        drops=(("mountain_trophy", 1, 1.0), ("iron_ingot", 8, 1.0), ("crystal_shard", 5, 1.0)),
        body_color="#475569", size=(2.6, 3.6, 2.6),
    ),
    "crystal_lord": EnemyDef(
        "crystal_lord", "enemy.crystal_lord", BiomeId.ANCIENT_CRYSTAL,
        max_hp=1200, atk=36, defense=18, move_speed=4.2, xp_reward=620,
        aggro_range=40.0, attack_range=14.0, attack_cooldown=1.45, is_ranged=True, is_boss=True, phase=3,
        drops=(("crystal_trophy", 1, 1.0), ("crystal_shard", 12, 1.0)),
        body_color="#7C3AED", size=(2.4, 3.5, 2.4),
    ),
}


_DEFAULT_MOB_PHYSICS: tuple[float, float, str] = (1.0, 1.0, "walk")

# enemy_id -> (mass, poise, motion_style)
# motion_style: "walk" | "hop" | "hover" | "heavy"
MOB_PHYSICS: dict[str, tuple[float, float, str]] = {
    "slime": (0.7, 0.4, "hop"),
    "goblin": (1.0, 0.8, "walk"),
    "wolf": (0.95, 0.75, "walk"),
    "rock_golem": (2.2, 2.0, "heavy"),
    "crystal_wisp": (0.85, 0.65, "hover"),
    "forest_guardian": (3.5, 3.0, "heavy"),
    "mountain_golem_boss": (4.5, 4.0, "heavy"),
    "crystal_lord": (3.8, 3.2, "hover"),
}


def get_mob_physics(enemy_id: str) -> tuple[float, float, str]:
    """몬스터/보스 ID에 대응하는 (mass, poise, motion_style) 튜플을 반환한다."""
    if not isinstance(enemy_id, str):
        return _DEFAULT_MOB_PHYSICS
    return MOB_PHYSICS.get(enemy_id, _DEFAULT_MOB_PHYSICS)


SKILLS: dict[str, SkillDef] = {
    "whirlwind": SkillDef("whirlwind", "skill.whirlwind", stamina_cost=25.0, cooldown=5.0, radius=3.2, damage_mult=1.8, knockback=4.5),
    "ground_slam": SkillDef("ground_slam", "skill.ground_slam", stamina_cost=32.0, cooldown=7.5, radius=3.8, damage_mult=2.3, knockback=7.5),
    "vital_surge": SkillDef("vital_surge", "skill.vital_surge", stamina_cost=20.0, cooldown=12.0, radius=2.6, damage_mult=0.0, knockback=0.0, heal_ratio=0.38, buff_mult=1.20, buff_duration=5.0),
}


BIOMES: dict[BiomeId, BiomeDef] = {
    BiomeId.MEADOW_RIVER: BiomeDef(BiomeId.MEADOW_RIVER, "biome.meadow_river", "#60B24C"),
    BiomeId.FOREST: BiomeDef(BiomeId.FOREST, "biome.forest", "#3B7A3E"),
    BiomeId.ROCK_SNOW_MOUNTAIN: BiomeDef(BiomeId.ROCK_SNOW_MOUNTAIN, "biome.rock_snow_mountain", "#94A3B8"),
    BiomeId.ANCIENT_CRYSTAL: BiomeDef(BiomeId.ANCIENT_CRYSTAL, "biome.ancient_crystal", "#6D5CE7"),
}


MILESTONES: tuple[MilestoneDef, ...] = (
    MilestoneDef("first_timber", "milestone.first_timber.title", "milestone.first_timber.hint", "wood_gathered", 5, 40, "torch", 4),
    MilestoneDef("base_camp", "milestone.base_camp.title", "milestone.base_camp.hint", "base_stations_placed", 1, 60, "berry", 6),
    MilestoneDef("metal_age", "milestone.metal_age.title", "milestone.metal_age.hint", "metal_smelted", 3, 90, "coal", 6),
    MilestoneDef("homestead", "milestone.homestead.title", "milestone.homestead.hint", "lifestyle_actions", 2, 100, "wheat_seed", 4),
    MilestoneDef("night_watch", "milestone.night_watch.title", "milestone.night_watch.hint", "raids_survived", 1, 120, "hp_potion", 2),
    MilestoneDef("ruin_seeker", "milestone.ruin_seeker.title", "milestone.ruin_seeker.hint", "landmarks_discovered", 1, 140, "ration", 2),
    MilestoneDef("wayfarer", "milestone.wayfarer.title", "milestone.wayfarer.hint", "waypoints_placed", 2, 160, "power_elixir", 1),
    MilestoneDef("frontier_champion", "milestone.frontier_champion.title", "milestone.frontier_champion.hint", "bosses_defeated", 3, 350, "crystal_shard", 10),
)

MILESTONE_MAP: dict[str, MilestoneDef] = {m.milestone_id: m for m in MILESTONES}


STARTER_HOTBAR: list[tuple[str, int]] = [
    ("wood_sword", 1),
    ("wood_pickaxe", 1),
    ("wood_axe", 1),
    ("torch", 4),
    ("berry", 6),
    ("planks", 12),
    ("campfire", 1),
]


_I18N_CACHE: dict[str, str] | None = None
_LANG_RE = re.compile(r"\A[a-zA-Z0-9_-]{2,16}\Z")


def load_i18n(lang: str = "ko") -> dict[str, str]:
    global _I18N_CACHE
    if not isinstance(lang, str) or not _LANG_RE.fullmatch(lang):
        raise ValueError(f"유효하지 않은 언어 코드: {lang!r}")
    if _I18N_CACHE is not None and lang == "ko":
        return _I18N_CACHE
    i18n_root = (Path(__file__).parent / "i18n").resolve()
    raw_path = i18n_root / f"{lang}.json"
    if raw_path.is_symlink():
        raise ValueError(f"심볼릭 링크 언어 파일은 허용되지 않습니다: {lang!r}")
    path = raw_path.resolve()
    if path.parent != i18n_root or not path.is_relative_to(i18n_root):
        raise ValueError(f"허용된 i18n 디렉터리 외부 경로: {lang!r}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if lang == "ko":
        _I18N_CACHE = data
    return data


def tr(key: str, **kwargs: object) -> str:
    table = load_i18n("ko")
    text = table.get(key, key)
    return text.format(**kwargs) if kwargs else text
