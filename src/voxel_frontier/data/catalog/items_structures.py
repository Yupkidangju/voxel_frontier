"""구조물·제작대(8종)·포탑·함정·탈것·보스 증표 카탈로그.

Spec: docs/design/v0.8.0_expansion_spec.md §2.1, §3.1
Invariant: 본 모듈은 ursina / panda3d / numpy 를 import 하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass

from .items_gathering import ItemDef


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


STRUCTURES: dict[str, StructureDef] = {
    # 기존 20종 구조물 (100% 보존)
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
    # v0.8.0 Phase 2 신규 제작대 3종
    "smithy_anvil": StructureDef(
        "smithy_anvil", "struct.smithy_anvil", solid=True, max_hp=240,
        interactable=True, color_hex="#475569", phase=2,
        is_station=True, craft_category="smithy",
    ),
    "loom_tannery": StructureDef(
        "loom_tannery", "struct.loom_tannery", solid=True, max_hp=160,
        interactable=True, color_hex="#92400E", phase=2,
        is_station=True, craft_category="loom",
    ),
    "rune_altar": StructureDef(
        "rune_altar", "struct.rune_altar", solid=True, max_hp=260,
        light_radius=7.5, light_color=(0.62, 0.42, 1.0), interactable=True, color_hex="#7C3AED", phase=3,
        is_station=True, craft_category="rune",
    ),
    # v0.8.0 Phase 2 레어보스 트로피 & 방어·건축 구조물 17종
    "rare_boss_trophy": StructureDef(
        "rare_boss_trophy", "struct.rare_boss_trophy", solid=True, max_hp=320,
        light_radius=7.5, light_color=(1.0, 0.84, 0.25), color_hex="#FACC15", phase=3,
    ),
    "large_chest": StructureDef(
        "large_chest", "struct.large_chest", solid=True, max_hp=220,
        interactable=True, color_hex="#B45309", phase=2,
    ),
    "iron_wall": StructureDef(
        "iron_wall", "struct.iron_wall", solid=True, max_hp=520, color_hex="#94A3B8", phase=2,
    ),
    "obsidian_wall": StructureDef(
        "obsidian_wall", "struct.obsidian_wall", solid=True, max_hp=820, color_hex="#4C1D95", phase=3,
    ),
    "crystal_wall": StructureDef(
        "crystal_wall", "struct.crystal_wall", solid=True, max_hp=640,
        light_radius=4.5, light_color=(0.45, 0.85, 1.0), color_hex="#38BDF8", phase=3,
    ),
    "iron_door": StructureDef(
        "iron_door", "struct.iron_door", solid=True, max_hp=320,
        interactable=True, is_door=True, color_hex="#64748B", phase=2,
    ),
    "wood_fence": StructureDef(
        "wood_fence", "struct.wood_fence", solid=True, max_hp=110, color_hex="#A47148", phase=2,
    ),
    "stone_fence": StructureDef(
        "stone_fence", "struct.stone_fence", solid=True, max_hp=240, color_hex="#7A828E", phase=2,
    ),
    "stone_stairs": StructureDef(
        "stone_stairs", "struct.stone_stairs", solid=True, max_hp=220, color_hex="#94A3B8", phase=2,
    ),
    "lantern_post": StructureDef(
        "lantern_post", "struct.lantern_post", solid=False, max_hp=80,
        light_radius=12.0, light_color=(1.0, 0.84, 0.48), color_hex="#F59E0B", phase=2,
    ),
    "crystal_lantern": StructureDef(
        "crystal_lantern", "struct.crystal_lantern", solid=False, max_hp=100,
        light_radius=13.5, light_color=(0.48, 0.90, 1.0), color_hex="#22D3EE", phase=3,
    ),
    "frost_turret": StructureDef(
        "frost_turret", "struct.frost_turret", solid=True, max_hp=260,
        is_turret=True, turret_range=10.5, turret_cooldown=1.25, turret_damage=24, slow_duration=2.5,
        color_hex="#7DD3FC", phase=2,
    ),
    "flame_turret": StructureDef(
        "flame_turret", "struct.flame_turret", solid=True, max_hp=280,
        light_radius=5.0, light_color=(1.0, 0.48, 0.18),
        is_turret=True, turret_range=10.0, turret_cooldown=1.15, turret_damage=30,
        color_hex="#F97316", phase=3,
    ),
    "crystal_turret": StructureDef(
        "crystal_turret", "struct.crystal_turret", solid=True, max_hp=320,
        light_radius=6.0, light_color=(0.60, 0.50, 1.0),
        is_turret=True, turret_range=12.5, turret_cooldown=1.05, turret_damage=36,
        color_hex="#A855F7", phase=3,
    ),
    "poison_trap": StructureDef(
        "poison_trap", "struct.poison_trap", solid=False, max_hp=140,
        trap_damage=18, trap_range=1.15, trap_interval=0.85, color_hex="#16A34A", phase=2,
    ),
    "flame_trap": StructureDef(
        "flame_trap", "struct.flame_trap", solid=False, max_hp=150,
        trap_damage=26, trap_range=1.10, trap_interval=0.80, color_hex="#EA580C", phase=3,
    ),
    "bear_trap": StructureDef(
        "bear_trap", "struct.bear_trap", solid=False, max_hp=180,
        trap_damage=32, trap_range=0.95, trap_interval=1.10, slow_duration=2.4, color_hex="#475569", phase=2,
    ),
}


STRUCTURE_ITEMS: dict[str, ItemDef] = {
    # 기존 배치 가능 구조물 20종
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
    # 탈것 (2종)
    "minecart": ItemDef("minecart", "item.minecart", "vehicle", max_stack=5, place_vehicle="minecart", color_hex="#475569"),
    "rowboat": ItemDef("rowboat", "item.rowboat", "vehicle", max_stack=5, place_vehicle="rowboat", color_hex="#92400E"),
    # 메인 보스 증표 (3종)
    "forest_trophy": ItemDef("forest_trophy", "item.forest_trophy", "trophy", max_stack=5, color_hex="#22C55E"),
    "mountain_trophy": ItemDef("mountain_trophy", "item.mountain_trophy", "trophy", max_stack=5, color_hex="#94A3B8"),
    "crystal_trophy": ItemDef("crystal_trophy", "item.crystal_trophy", "trophy", max_stack=5, color_hex="#A78BFA"),
    # 메인 보스 증표 제단 (3종)
    "forest_pedestal": ItemDef("forest_pedestal", "item.forest_pedestal", "structure", max_stack=1, place_structure="forest_pedestal", color_hex="#16A34A"),
    "mountain_pedestal": ItemDef("mountain_pedestal", "item.mountain_pedestal", "structure", max_stack=1, place_structure="mountain_pedestal", color_hex="#94A3B8"),
    "crystal_pedestal": ItemDef("crystal_pedestal", "item.crystal_pedestal", "structure", max_stack=1, place_structure="crystal_pedestal", color_hex="#8B5CF6"),
    # v0.8.0 Phase 2 신규 제작대 3종 + 레어보스 트로피 + 건축·방어 구조물 16종 (20종)
    "smithy_anvil": ItemDef("smithy_anvil", "item.smithy_anvil", "structure", max_stack=5, place_structure="smithy_anvil", color_hex="#475569"),
    "loom_tannery": ItemDef("loom_tannery", "item.loom_tannery", "structure", max_stack=5, place_structure="loom_tannery", color_hex="#92400E"),
    "rune_altar": ItemDef("rune_altar", "item.rune_altar", "structure", max_stack=5, place_structure="rune_altar", color_hex="#7C3AED"),
    "rare_boss_trophy": ItemDef("rare_boss_trophy", "item.rare_boss_trophy", "structure", max_stack=5, place_structure="rare_boss_trophy", color_hex="#FACC15"),
    "large_chest": ItemDef("large_chest", "item.large_chest", "structure", max_stack=10, place_structure="large_chest", color_hex="#B45309"),
    "iron_wall": ItemDef("iron_wall", "item.iron_wall", "structure", max_stack=50, place_structure="iron_wall", color_hex="#94A3B8"),
    "obsidian_wall": ItemDef("obsidian_wall", "item.obsidian_wall", "structure", max_stack=50, place_structure="obsidian_wall", color_hex="#4C1D95"),
    "crystal_wall": ItemDef("crystal_wall", "item.crystal_wall", "structure", max_stack=50, place_structure="crystal_wall", color_hex="#38BDF8"),
    "iron_door": ItemDef("iron_door", "item.iron_door", "structure", max_stack=20, place_structure="iron_door", color_hex="#64748B"),
    "wood_fence": ItemDef("wood_fence", "item.wood_fence", "structure", max_stack=50, place_structure="wood_fence", color_hex="#A47148"),
    "stone_fence": ItemDef("stone_fence", "item.stone_fence", "structure", max_stack=50, place_structure="stone_fence", color_hex="#7A828E"),
    "stone_stairs": ItemDef("stone_stairs", "item.stone_stairs", "structure", max_stack=30, place_structure="stone_stairs", color_hex="#94A3B8"),
    "lantern_post": ItemDef("lantern_post", "item.lantern_post", "structure", max_stack=30, place_structure="lantern_post", color_hex="#F59E0B"),
    "crystal_lantern": ItemDef("crystal_lantern", "item.crystal_lantern", "structure", max_stack=30, place_structure="crystal_lantern", color_hex="#22D3EE"),
    "frost_turret": ItemDef("frost_turret", "item.frost_turret", "structure", max_stack=10, place_structure="frost_turret", color_hex="#7DD3FC"),
    "flame_turret": ItemDef("flame_turret", "item.flame_turret", "structure", max_stack=10, place_structure="flame_turret", color_hex="#F97316"),
    "crystal_turret": ItemDef("crystal_turret", "item.crystal_turret", "structure", max_stack=10, place_structure="crystal_turret", color_hex="#A855F7"),
    "poison_trap": ItemDef("poison_trap", "item.poison_trap", "structure", max_stack=20, place_structure="poison_trap", color_hex="#16A34A"),
    "flame_trap": ItemDef("flame_trap", "item.flame_trap", "structure", max_stack=20, place_structure="flame_trap", color_hex="#EA580C"),
    "bear_trap": ItemDef("bear_trap", "item.bear_trap", "structure", max_stack=20, place_structure="bear_trap", color_hex="#475569"),
}
