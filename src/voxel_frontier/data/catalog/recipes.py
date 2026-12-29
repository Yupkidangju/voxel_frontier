"""8개 제작대 × 298종 제작·제련·대장간·직조·요리·연금·룬 레시피 카탈로그.

Spec: docs/design/v0.8.0_expansion_spec.md §3.1, §3.4
Invariant: 기존 57종 레시피는 100% 보존되며 전체 레시피 그래프는 엄격한 비순환 DAG를 이룬다.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RecipeDef:
    recipe_id: str
    category: str                # basic | gear | build | station | smelt | cook | alchemy | smithy | loom | rune
    output_item: str
    output_qty: int
    ingredients: tuple[tuple[str, int], ...]
    station: str | None = None   # None | "workbench" | "furnace" | "smithy_anvil" | "loom_tannery" | "cooking_pot" | "alchemy_bench" | "rune_altar"


RECIPES: list[RecipeDef] = [
    # =========================================================================
    # 기존 v0.7.1 레시피 57종 (100% 원형 보존)
    # =========================================================================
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
    # 수송 & 웨이포인트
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

    # =========================================================================
    # v0.8.0 Phase 2 신규 맨손 제작 (station=None, +6 -> 총 20)
    # =========================================================================
    RecipeDef("craft_planks_pine", "basic", "planks", 4, (("pine_log", 1),)),
    RecipeDef("craft_planks_frost", "basic", "planks", 4, (("frost_log", 1),)),
    RecipeDef("craft_planks_crystal", "basic", "planks", 4, (("crystal_log", 1),)),
    RecipeDef("craft_field_bandage", "basic", "field_bandage", 1, (("fiber", 3), ("herb_sunleaf", 1))),
    RecipeDef("craft_trail_mix", "basic", "trail_mix", 2, (("berry", 2), ("carrot", 1), ("potato", 1))),
    RecipeDef("craft_resin_sap", "basic", "resin_sap", 2, (("pine_log", 2),)),

    # =========================================================================
    # v0.8.0 Phase 2 신규 작업대 제작 (station="workbench", +23 -> 총 55)
    # =========================================================================
    RecipeDef("craft_smithy_anvil", "station", "smithy_anvil", 1, (("iron_ingot", 6), ("cobblestone", 6)), station="workbench"),
    RecipeDef("craft_loom_tannery", "station", "loom_tannery", 1, (("planks", 8), ("fiber", 6), ("wolf_pelt", 2)), station="workbench"),
    RecipeDef("craft_rune_altar", "station", "rune_altar", 1, (("slate_brick", 6), ("crystal_shard", 6), ("rune_fragment", 2)), station="workbench"),
    RecipeDef("craft_large_chest", "station", "large_chest", 1, (("timber_beam", 6), ("iron_ingot", 2), ("steel_rivet", 2)), station="workbench"),
    RecipeDef("craft_iron_wall", "build", "iron_wall", 4, (("iron_ingot", 2), ("stone_brick", 2)), station="workbench"),
    RecipeDef("craft_obsidian_wall", "build", "obsidian_wall", 4, (("obsidian_ingot", 2), ("slate_brick", 2)), station="workbench"),
    RecipeDef("craft_crystal_wall", "build", "crystal_wall", 4, (("crystal_shard", 4), ("glass_pane", 2)), station="workbench"),
    RecipeDef("craft_iron_door", "build", "iron_door", 1, (("iron_ingot", 3), ("steel_rivet", 2)), station="workbench"),
    RecipeDef("craft_wood_fence", "build", "wood_fence", 4, (("planks", 3), ("wood_stick", 3)), station="workbench"),
    RecipeDef("craft_stone_fence", "build", "stone_fence", 4, (("stone_brick", 3), ("cobblestone", 2)), station="workbench"),
    RecipeDef("craft_stone_stairs", "build", "stone_stairs", 4, (("stone_brick", 4),), station="workbench"),
    RecipeDef("craft_lantern_post", "build", "lantern_post", 2, (("timber_beam", 2), ("glass_pane", 1), ("coal", 2)), station="workbench"),
    RecipeDef("craft_crystal_lantern", "build", "crystal_lantern", 2, (("crystal_log", 1), ("glass_pane", 1), ("crystal_shard", 2)), station="workbench"),
    RecipeDef("craft_frost_turret", "build", "frost_turret", 1, (("frost_iron_ingot", 3), ("ice_crystal", 2), ("timber_beam", 4)), station="workbench"),
    RecipeDef("craft_flame_turret", "build", "flame_turret", 1, (("obsidian_ingot", 2), ("magma_shard", 3), ("timber_beam", 4)), station="workbench"),
    RecipeDef("craft_crystal_turret", "build", "crystal_turret", 1, (("crystal_shard", 6), ("prism_shard", 2), ("iron_ingot", 3)), station="workbench"),
    RecipeDef("craft_poison_trap", "build", "poison_trap", 2, (("toxic_mucus", 2), ("herb_briar", 2), ("iron_ingot", 1)), station="workbench"),
    RecipeDef("craft_flame_trap", "build", "flame_trap", 2, (("sulfur_powder", 2), ("magma_shard", 1), ("iron_ingot", 1)), station="workbench"),
    RecipeDef("craft_bear_trap", "build", "bear_trap", 2, (("iron_ingot", 2), ("steel_rivet", 2), ("boar_tusk", 1)), station="workbench"),
    RecipeDef("craft_timber_beam", "basic", "timber_beam", 2, (("pine_log", 2), ("resin_sap", 1)), station="workbench"),
    RecipeDef("craft_wood_shield", "gear", "wood_shield", 1, (("planks", 6), ("resin_sap", 1), ("copper_ingot", 1)), station="workbench"),
    RecipeDef("craft_pine_bow", "gear", "pine_bow", 1, (("pine_log", 3), ("bowstring", 1), ("resin_sap", 1)), station="workbench"),
    RecipeDef("craft_crystal_fishing_rod", "gear", "crystal_fishing_rod", 1, (("crystal_log", 2), ("silk_thread", 2), ("crystal_shard", 2)), station="workbench"),

    # =========================================================================
    # v0.8.0 Phase 2 신규 용광로 제련 (station="furnace", +20 -> 총 22)
    # =========================================================================
    RecipeDef("smelt_bronze", "smelt", "bronze_ingot", 1, (("copper_ore", 1), ("tin_ore", 1), ("coal", 1)), station="furnace"),
    RecipeDef("smelt_silver", "smelt", "silver_ingot", 1, (("silver_ore", 1), ("coal", 1)), station="furnace"),
    RecipeDef("smelt_frost_iron", "smelt", "frost_iron_ingot", 1, (("frost_iron_ore", 1), ("coal", 1)), station="furnace"),
    RecipeDef("smelt_obsidian", "smelt", "obsidian_ingot", 1, (("obsidian_ore", 1), ("coal", 2)), station="furnace"),
    RecipeDef("smelt_ancient_gold", "smelt", "ancient_gold_ingot", 1, (("ancient_gold_ore", 1), ("coal", 2)), station="furnace"),
    RecipeDef("smelt_aether", "smelt", "aether_ingot", 1, (("aether_ore", 1), ("crystal_shard", 1), ("coal", 2)), station="furnace"),
    RecipeDef("smelt_rune_ingot", "smelt", "rune_ingot", 1, (("rune_stone_ore", 1), ("iron_ingot", 1), ("coal", 1)), station="furnace"),
    RecipeDef("smelt_amber_gem", "smelt", "amber_gem", 1, (("amber_ore", 1), ("coal", 1)), station="furnace"),
    RecipeDef("smelt_charcoal", "smelt", "charcoal", 2, (("wood_log", 2),), station="furnace"),
    RecipeDef("smelt_charcoal_pine", "smelt", "charcoal", 2, (("pine_log", 2),), station="furnace"),
    RecipeDef("smelt_glass_pane", "smelt", "glass_pane", 2, (("sand", 2), ("coal", 1)), station="furnace"),
    RecipeDef("smelt_stone_brick", "smelt", "stone_brick", 2, (("cobblestone", 2), ("coal", 1)), station="furnace"),
    RecipeDef("smelt_slate_brick", "smelt", "slate_brick", 2, (("cobblestone", 2), ("obsidian_ore", 1)), station="furnace"),
    RecipeDef("smelt_reinforced_plate", "smelt", "reinforced_plate", 1, (("iron_ingot", 2), ("charcoal", 1)), station="furnace"),
    RecipeDef("smelt_steel_rivet", "smelt", "steel_rivet", 4, (("iron_ingot", 1), ("tin_ore", 1)), station="furnace"),
    RecipeDef("smelt_sulfur_powder", "smelt", "sulfur_powder", 2, (("herb_sulfurmoss", 2), ("coal", 1)), station="furnace"),
    RecipeDef("smelt_ice_crystal", "smelt", "ice_crystal", 2, (("snow", 3), ("frost_iron_ore", 1)), station="furnace"),
    RecipeDef("smelt_mana_crystal", "smelt", "mana_crystal", 1, (("crystal_shard", 2), ("ancient_pearl", 1)), station="furnace"),
    RecipeDef("smelt_copper_charcoal", "smelt", "copper_ingot", 1, (("copper_ore", 1), ("charcoal", 1)), station="furnace"),
    RecipeDef("smelt_iron_charcoal", "smelt", "iron_ingot", 1, (("iron_ore", 1), ("charcoal", 1)), station="furnace"),

    # =========================================================================
    # v0.8.0 Phase 2 대장간 모루 (station="smithy_anvil", 68종)
    # =========================================================================
    # 검 5종
    RecipeDef("forge_bronze_sword", "smithy", "bronze_sword", 1, (("bronze_ingot", 3), ("wood_stick", 2)), station="smithy_anvil"),
    RecipeDef("forge_silver_sword", "smithy", "silver_sword", 1, (("silver_ingot", 4), ("wood_stick", 2)), station="smithy_anvil"),
    RecipeDef("forge_frost_iron_sword", "smithy", "frost_iron_sword", 1, (("frost_iron_ingot", 4), ("ice_crystal", 1), ("wood_stick", 2)), station="smithy_anvil"),
    RecipeDef("forge_obsidian_sword", "smithy", "obsidian_sword", 1, (("obsidian_ingot", 4), ("magma_shard", 2), ("wood_stick", 2)), station="smithy_anvil"),
    RecipeDef("forge_aether_sword", "smithy", "aether_sword", 1, (("aether_ingot", 4), ("crystal_shard", 3), ("timber_beam", 1)), station="smithy_anvil"),
    # 도끼 5종
    RecipeDef("forge_bronze_axe", "smithy", "bronze_axe", 1, (("bronze_ingot", 3), ("wood_stick", 2)), station="smithy_anvil"),
    RecipeDef("forge_silver_axe", "smithy", "silver_axe", 1, (("silver_ingot", 4), ("wood_stick", 2)), station="smithy_anvil"),
    RecipeDef("forge_frost_iron_axe", "smithy", "frost_iron_axe", 1, (("frost_iron_ingot", 4), ("timber_beam", 2)), station="smithy_anvil"),
    RecipeDef("forge_obsidian_axe", "smithy", "obsidian_axe", 1, (("obsidian_ingot", 4), ("reinforced_plate", 1), ("timber_beam", 2)), station="smithy_anvil"),
    RecipeDef("forge_aether_axe", "smithy", "aether_axe", 1, (("aether_ingot", 4), ("reinforced_plate", 1), ("crystal_log", 2)), station="smithy_anvil"),
    # 대검 7종
    RecipeDef("forge_copper_greatsword", "smithy", "copper_greatsword", 1, (("copper_ingot", 5), ("wood_stick", 3)), station="smithy_anvil"),
    RecipeDef("forge_bronze_greatsword", "smithy", "bronze_greatsword", 1, (("bronze_ingot", 5), ("timber_beam", 2)), station="smithy_anvil"),
    RecipeDef("forge_iron_greatsword", "smithy", "iron_greatsword", 1, (("iron_ingot", 5), ("reinforced_plate", 1), ("timber_beam", 2)), station="smithy_anvil"),
    RecipeDef("forge_frost_iron_greatsword", "smithy", "frost_iron_greatsword", 1, (("frost_iron_ingot", 6), ("ice_crystal", 2), ("timber_beam", 2)), station="smithy_anvil"),
    RecipeDef("forge_obsidian_greatsword", "smithy", "obsidian_greatsword", 1, (("obsidian_ingot", 6), ("reinforced_plate", 2), ("timber_beam", 2)), station="smithy_anvil"),
    RecipeDef("forge_crystal_greatsword", "smithy", "crystal_greatsword", 1, (("crystal_shard", 8), ("iron_ingot", 4), ("timber_beam", 2)), station="smithy_anvil"),
    RecipeDef("forge_volcanic_greatsword", "smithy", "volcanic_greatsword", 1, (("obsidian_heart", 1), ("obsidian_ingot", 6), ("magma_shard", 4)), station="smithy_anvil"),
    # 단검 7종
    RecipeDef("forge_copper_dagger", "smithy", "copper_dagger", 1, (("copper_ingot", 2), ("wood_stick", 1)), station="smithy_anvil"),
    RecipeDef("forge_bronze_dagger", "smithy", "bronze_dagger", 1, (("bronze_ingot", 2), ("wood_stick", 1)), station="smithy_anvil"),
    RecipeDef("forge_iron_dagger", "smithy", "iron_dagger", 1, (("iron_ingot", 2), ("treated_leather", 1)), station="smithy_anvil"),
    RecipeDef("forge_silver_dagger", "smithy", "silver_dagger", 1, (("silver_ingot", 3), ("treated_leather", 1)), station="smithy_anvil"),
    RecipeDef("forge_frost_iron_dagger", "smithy", "frost_iron_dagger", 1, (("frost_iron_ingot", 3), ("ice_crystal", 1)), station="smithy_anvil"),
    RecipeDef("forge_obsidian_dagger", "smithy", "obsidian_dagger", 1, (("obsidian_ingot", 3), ("toxic_mucus", 2)), station="smithy_anvil"),
    RecipeDef("forge_aether_dagger", "smithy", "aether_dagger", 1, (("aether_ingot", 3), ("shadow_silk", 1), ("blood_essence", 1)), station="smithy_anvil"),
    # 방패 5종
    RecipeDef("forge_bronze_shield", "smithy", "bronze_shield", 1, (("bronze_ingot", 4), ("planks", 4), ("steel_rivet", 2)), station="smithy_anvil"),
    RecipeDef("forge_iron_shield", "smithy", "iron_shield", 1, (("iron_ingot", 5), ("reinforced_plate", 1), ("steel_rivet", 2)), station="smithy_anvil"),
    RecipeDef("forge_frost_iron_shield", "smithy", "frost_iron_shield", 1, (("frost_iron_ingot", 5), ("ice_crystal", 2), ("reinforced_plate", 1)), station="smithy_anvil"),
    RecipeDef("forge_obsidian_shield", "smithy", "obsidian_shield", 1, (("obsidian_ingot", 6), ("reinforced_plate", 2), ("obsidian_core", 1)), station="smithy_anvil"),
    RecipeDef("forge_aether_shield", "smithy", "aether_shield", 1, (("aether_ingot", 5), ("reinforced_plate", 2), ("arbiter_prism", 1)), station="smithy_anvil"),
    # 곡괭이 5종
    RecipeDef("forge_bronze_pickaxe", "smithy", "bronze_pickaxe", 1, (("bronze_ingot", 3), ("wood_stick", 2)), station="smithy_anvil"),
    RecipeDef("forge_silver_pickaxe", "smithy", "silver_pickaxe", 1, (("silver_ingot", 3), ("timber_beam", 2)), station="smithy_anvil"),
    RecipeDef("forge_frost_iron_pickaxe", "smithy", "frost_iron_pickaxe", 1, (("frost_iron_ingot", 4), ("timber_beam", 2)), station="smithy_anvil"),
    RecipeDef("forge_obsidian_pickaxe", "smithy", "obsidian_pickaxe", 1, (("obsidian_ingot", 4), ("steel_rivet", 2), ("timber_beam", 2)), station="smithy_anvil"),
    RecipeDef("forge_aether_pickaxe", "smithy", "aether_pickaxe", 1, (("aether_ingot", 4), ("crystal_log", 2), ("mana_crystal", 1)), station="smithy_anvil"),
    # 금속 방어구 18종
    RecipeDef("forge_copper_helm", "smithy", "copper_helm", 1, (("copper_ingot", 3), ("fiber", 2)), station="smithy_anvil"),
    RecipeDef("forge_copper_boots", "smithy", "copper_boots", 1, (("copper_ingot", 3), ("treated_leather", 1)), station="smithy_anvil"),
    RecipeDef("forge_bronze_helm", "smithy", "bronze_helm", 1, (("bronze_ingot", 4), ("treated_leather", 1)), station="smithy_anvil"),
    RecipeDef("forge_bronze_armor", "smithy", "bronze_armor", 1, (("bronze_ingot", 6), ("steel_rivet", 2)), station="smithy_anvil"),
    RecipeDef("forge_bronze_boots", "smithy", "bronze_boots", 1, (("bronze_ingot", 4), ("treated_leather", 1)), station="smithy_anvil"),
    RecipeDef("forge_iron_helm", "smithy", "iron_helm", 1, (("iron_ingot", 4), ("treated_leather", 1)), station="smithy_anvil"),
    RecipeDef("forge_iron_boots", "smithy", "iron_boots", 1, (("iron_ingot", 4), ("steel_rivet", 2)), station="smithy_anvil"),
    RecipeDef("forge_silver_helm", "smithy", "silver_helm", 1, (("silver_ingot", 4), ("woven_cloth", 2)), station="smithy_anvil"),
    RecipeDef("forge_silver_armor", "smithy", "silver_armor", 1, (("silver_ingot", 6), ("reinforced_plate", 1)), station="smithy_anvil"),
    RecipeDef("forge_silver_boots", "smithy", "silver_boots", 1, (("silver_ingot", 4), ("treated_leather", 2)), station="smithy_anvil"),
    RecipeDef("forge_obsidian_helm", "smithy", "obsidian_helm", 1, (("obsidian_ingot", 5), ("reinforced_plate", 1)), station="smithy_anvil"),
    RecipeDef("forge_obsidian_armor", "smithy", "obsidian_armor", 1, (("obsidian_ingot", 7), ("reinforced_plate", 2)), station="smithy_anvil"),
    RecipeDef("forge_obsidian_boots", "smithy", "obsidian_boots", 1, (("obsidian_ingot", 4), ("reinforced_plate", 1)), station="smithy_anvil"),
    RecipeDef("forge_crystal_helm", "smithy", "crystal_helm", 1, (("crystal_shard", 5), ("iron_ingot", 2)), station="smithy_anvil"),
    RecipeDef("forge_crystal_boots", "smithy", "crystal_boots", 1, (("crystal_shard", 4), ("iron_ingot", 2)), station="smithy_anvil"),
    RecipeDef("forge_aether_helm", "smithy", "aether_helm", 1, (("aether_ingot", 4), ("mana_crystal", 1)), station="smithy_anvil"),
    RecipeDef("forge_aether_armor", "smithy", "aether_armor", 1, (("aether_ingot", 7), ("reinforced_plate", 2), ("mana_crystal", 1)), station="smithy_anvil"),
    RecipeDef("forge_aether_boots", "smithy", "aether_boots", 1, (("aether_ingot", 4), ("shadow_silk", 1)), station="smithy_anvil"),
    # 금속 화살 4종 & 투척 폭탄 3종
    RecipeDef("forge_iron_arrow", "smithy", "iron_arrow", 12, (("iron_ingot", 1), ("wood_stick", 3)), station="smithy_anvil"),
    RecipeDef("forge_silver_arrow", "smithy", "silver_arrow", 12, (("silver_ingot", 1), ("wood_stick", 3)), station="smithy_anvil"),
    RecipeDef("forge_frost_arrow", "smithy", "frost_arrow", 12, (("frost_iron_ingot", 1), ("ice_crystal", 1), ("wood_stick", 3)), station="smithy_anvil"),
    RecipeDef("forge_fire_arrow", "smithy", "fire_arrow", 12, (("iron_ingot", 1), ("magma_shard", 1), ("wood_stick", 3)), station="smithy_anvil"),
    RecipeDef("forge_fire_bomb", "smithy", "fire_bomb", 4, (("iron_ingot", 1), ("sulfur_powder", 2), ("magma_shard", 1)), station="smithy_anvil"),
    RecipeDef("forge_frost_bomb", "smithy", "frost_bomb", 4, (("iron_ingot", 1), ("ice_crystal", 2), ("glass_pane", 1)), station="smithy_anvil"),
    RecipeDef("forge_shock_orb", "smithy", "shock_orb", 4, (("copper_ingot", 2), ("prism_shard", 1), ("glass_pane", 1)), station="smithy_anvil"),
    # 금속 반지·부적·신화 무기 9종
    RecipeDef("forge_copper_ring", "smithy", "copper_ring", 1, (("copper_ingot", 3), ("amber_gem", 1)), station="smithy_anvil"),
    RecipeDef("forge_silver_ring", "smithy", "silver_ring", 1, (("silver_ingot", 3), ("ancient_pearl", 1)), station="smithy_anvil"),
    RecipeDef("forge_ancient_gold_ring", "smithy", "ancient_gold_ring", 1, (("ancient_gold_ingot", 3), ("sunken_pouch", 1)), station="smithy_anvil"),
    RecipeDef("forge_warlord_signet", "smithy", "warlord_signet", 1, (("warlord_seal", 1), ("bronze_ingot", 3), ("iron_ingot", 2)), station="smithy_anvil"),
    RecipeDef("forge_bloodfang_pendant", "smithy", "bloodfang_pendant", 1, (("bloodwolf_fang", 1), ("silver_ingot", 2), ("blood_essence", 1)), station="smithy_anvil"),
    RecipeDef("forge_amber_amulet", "smithy", "amber_amulet", 1, (("amber_gem", 2), ("silver_ingot", 2)), station="smithy_anvil"),
    RecipeDef("forge_frost_ward_amulet", "smithy", "frost_ward_amulet", 1, (("frost_tyrant_pelt", 1), ("frost_iron_ingot", 2), ("ice_crystal", 2)), station="smithy_anvil"),
    RecipeDef("forge_flame_ward_amulet", "smithy", "flame_ward_amulet", 1, (("obsidian_core", 1), ("magma_shard", 2), ("ancient_gold_ingot", 2)), station="smithy_anvil"),
    RecipeDef("forge_reaper_scythe", "smithy", "reaper_scythe", 1, (("obsidian_heart", 1), ("bloodwolf_fang", 1), ("obsidian_ingot", 5), ("shadow_silk", 2)), station="smithy_anvil"),

    # =========================================================================
    # v0.8.0 Phase 2 가죽·직조대 (station="loom_tannery", 34종)
    # =========================================================================
    # 원단·가죽·부품 8종
    RecipeDef("loom_treated_leather", "loom", "treated_leather", 2, (("wolf_pelt", 2), ("resin_sap", 1)), station="loom_tannery"),
    RecipeDef("loom_woven_cloth", "loom", "woven_cloth", 2, (("fiber", 3), ("goblin_cloth", 1)), station="loom_tannery"),
    RecipeDef("loom_silk_thread", "loom", "silk_thread", 2, (("spider_silk", 2),), station="loom_tannery"),
    RecipeDef("loom_frost_leather", "loom", "frost_leather", 2, (("frost_pelt", 2), ("yeti_fur", 1)), station="loom_tannery"),
    RecipeDef("loom_shadow_silk", "loom", "shadow_silk", 2, (("shadow_cloth", 2), ("silk_thread", 1)), station="loom_tannery"),
    RecipeDef("loom_bowstring", "loom", "bowstring", 2, (("silk_thread", 1), ("fiber", 2)), station="loom_tannery"),
    RecipeDef("loom_quiver_frame", "loom", "quiver_frame", 1, (("treated_leather", 2), ("planks", 2)), station="loom_tannery"),
    RecipeDef("loom_parchment", "loom", "parchment", 2, (("treant_bark", 2), ("fiber", 2)), station="loom_tannery"),
    # 경갑·사냥꾼·서리야수 방어구 8종
    RecipeDef("loom_leather_helm", "loom", "leather_helm", 1, (("treated_leather", 3), ("fiber", 2)), station="loom_tannery"),
    RecipeDef("loom_leather_boots", "loom", "leather_boots", 1, (("treated_leather", 3), ("resin_sap", 1)), station="loom_tannery"),
    RecipeDef("loom_hunter_hood", "loom", "hunter_hood", 1, (("treated_leather", 3), ("woven_cloth", 2), ("boar_tusk", 1)), station="loom_tannery"),
    RecipeDef("loom_hunter_tunic", "loom", "hunter_tunic", 1, (("treated_leather", 5), ("woven_cloth", 3), ("spider_silk", 2)), station="loom_tannery"),
    RecipeDef("loom_hunter_boots", "loom", "hunter_boots", 1, (("treated_leather", 3), ("bat_wing", 2), ("silk_thread", 1)), station="loom_tannery"),
    RecipeDef("loom_frost_beast_hood", "loom", "frost_beast_hood", 1, (("frost_leather", 3), ("yeti_fur", 2)), station="loom_tannery"),
    RecipeDef("loom_frost_beast_coat", "loom", "frost_beast_coat", 1, (("frost_leather", 5), ("frost_tyrant_pelt", 1), ("silk_thread", 2)), station="loom_tannery"),
    RecipeDef("loom_frost_beast_boots", "loom", "frost_beast_boots", 1, (("frost_leather", 3), ("yeti_fur", 2), ("frost_iron_ingot", 1)), station="loom_tannery"),
    # 활 6종
    RecipeDef("loom_hunter_bow", "loom", "hunter_bow", 1, (("timber_beam", 3), ("bowstring", 1), ("boar_tusk", 2)), station="loom_tannery"),
    RecipeDef("loom_silver_bow", "loom", "silver_bow", 1, (("silver_ingot", 3), ("timber_beam", 2), ("bowstring", 1)), station="loom_tannery"),
    RecipeDef("loom_frost_bow", "loom", "frost_bow", 1, (("frost_log", 3), ("frost_iron_ingot", 2), ("bowstring", 1)), station="loom_tannery"),
    RecipeDef("loom_obsidian_bow", "loom", "obsidian_bow", 1, (("obsidian_ingot", 3), ("elder_heartwood", 1), ("bowstring", 1)), station="loom_tannery"),
    RecipeDef("loom_crystal_bow", "loom", "crystal_bow", 1, (("crystal_log", 3), ("crystal_shard", 4), ("bowstring", 1)), station="loom_tannery"),
    RecipeDef("loom_aether_bow", "loom", "aether_bow", 1, (("aether_ingot", 3), ("crystal_log", 2), ("shadow_silk", 1), ("bowstring", 1)), station="loom_tannery"),
    # 화살통 & 망토 5종
    RecipeDef("loom_leather_quiver", "loom", "leather_quiver", 1, (("quiver_frame", 1), ("treated_leather", 2)), station="loom_tannery"),
    RecipeDef("loom_hunter_quiver", "loom", "hunter_quiver", 1, (("quiver_frame", 1), ("silk_thread", 2), ("boar_tusk", 2)), station="loom_tannery"),
    RecipeDef("loom_frost_quiver", "loom", "frost_quiver", 1, (("quiver_frame", 1), ("frost_leather", 2), ("ice_crystal", 1)), station="loom_tannery"),
    RecipeDef("loom_void_quiver", "loom", "void_quiver", 1, (("quiver_frame", 1), ("shadow_silk", 2), ("void_essence", 2)), station="loom_tannery"),
    RecipeDef("loom_vampire_cloak", "loom", "vampire_cloak", 1, (("shadow_silk", 3), ("bat_wing", 3), ("bloodwolf_fang", 1), ("blood_essence", 1)), station="loom_tannery"),
    # 특수 화살·연막·부적·신화 장식 7종
    RecipeDef("loom_venom_arrow", "loom", "venom_arrow", 12, (("wood_stick", 3), ("toxic_mucus", 2), ("arachne_gland", 1)), station="loom_tannery"),
    RecipeDef("loom_crystal_arrow", "loom", "crystal_arrow", 12, (("wood_stick", 3), ("crystal_shard", 2), ("prism_shard", 1)), station="loom_tannery"),
    RecipeDef("loom_smoke_bomb", "loom", "smoke_bomb", 4, (("woven_cloth", 2), ("sulfur_powder", 1), ("charcoal", 1)), station="loom_tannery"),
    RecipeDef("loom_venom_ward_charm", "loom", "venom_ward_charm", 1, (("arachne_gland", 1), ("silk_thread", 2), ("herb_briar", 2)), station="loom_tannery"),
    RecipeDef("loom_swift_feather_charm", "loom", "swift_feather_charm", 1, (("bat_wing", 3), ("woven_cloth", 2), ("star_dust", 1)), station="loom_tannery"),
    RecipeDef("loom_lucky_ring", "loom", "lucky_ring", 1, (("sunken_pouch", 2), ("ancient_gold_ingot", 2), ("ancient_pearl", 2)), station="loom_tannery"),
    RecipeDef("loom_golden_crown", "loom", "golden_crown", 1, (("ancient_gold_ingot", 4), ("amber_gem", 2), ("frostwyrm_scale", 1), ("sunken_pouch", 1)), station="loom_tannery"),

    # =========================================================================
    # v0.8.0 Phase 2 신규 요리솥 레시피 (station="cooking_pot", +31 -> 총 36)
    # =========================================================================
    RecipeDef("cook_roasted_carrot", "cook", "roasted_carrot", 1, (("carrot", 2),), station="cooking_pot"),
    RecipeDef("cook_baked_potato", "cook", "baked_potato", 1, (("potato", 2),), station="cooking_pot"),
    RecipeDef("cook_roasted_pumpkin", "cook", "roasted_pumpkin", 1, (("pumpkin", 2),), station="cooking_pot"),
    RecipeDef("cook_carrot_soup", "cook", "carrot_soup", 1, (("carrot", 2), ("herb_sunleaf", 1)), station="cooking_pot"),
    RecipeDef("cook_potato_mash", "cook", "potato_mash", 1, (("potato", 2), ("raw_meat", 1)), station="cooking_pot"),
    RecipeDef("cook_pumpkin_pie", "cook", "pumpkin_pie", 1, (("pumpkin", 1), ("wheat", 2)), station="cooking_pot"),
    RecipeDef("cook_frostberry_tart", "cook", "frostberry_tart", 1, (("frostberry", 2), ("wheat", 2)), station="cooking_pot"),
    RecipeDef("cook_crystal_herb_tea", "cook", "crystal_herb_tea", 1, (("crystal_herb", 1), ("herb_crystallotus", 1)), station="cooking_pot"),
    RecipeDef("cook_grilled_trout", "cook", "grilled_trout", 1, (("river_trout", 1),), station="cooking_pot"),
    RecipeDef("cook_steamed_carp", "cook", "steamed_carp", 1, (("forest_carp", 1), ("herb_sunleaf", 1)), station="cooking_pot"),
    RecipeDef("cook_golden_crucian_feast", "cook", "golden_crucian_feast", 1, (("golden_crucian", 1), ("carrot", 2)), station="cooking_pot"),
    RecipeDef("cook_seared_salmon", "cook", "seared_salmon", 1, (("glacier_salmon", 1), ("herb_frostmint", 1)), station="cooking_pot"),
    RecipeDef("cook_frost_cod_chowder", "cook", "frost_cod_chowder", 1, (("frost_cod", 1), ("potato", 2)), station="cooking_pot"),
    RecipeDef("cook_crystal_eel_skewer", "cook", "crystal_eel_skewer", 1, (("crystal_eel", 1), ("herb_crystallotus", 1)), station="cooking_pot"),
    RecipeDef("cook_smoked_catfish", "cook", "smoked_catfish", 1, (("night_catfish", 1), ("herb_moonshroom", 1)), station="cooking_pot"),
    RecipeDef("cook_void_koi_sashimi", "cook", "void_koi_sashimi", 1, (("void_koi", 1), ("crystal_herb", 1)), station="cooking_pot"),
    RecipeDef("cook_boar_steak", "cook", "boar_steak", 1, (("raw_meat", 2), ("herb_briar", 1)), station="cooking_pot"),
    RecipeDef("cook_meadow_salad", "cook", "meadow_salad", 1, (("carrot", 1), ("berry", 2), ("herb_sunleaf", 1)), station="cooking_pot"),
    RecipeDef("cook_forest_mushroom_stew", "cook", "forest_mushroom_stew", 1, (("herb_moonshroom", 2), ("potato", 1), ("raw_meat", 1)), station="cooking_pot"),
    RecipeDef("cook_mountain_hunter_roast", "cook", "mountain_hunter_roast", 1, (("raw_meat", 2), ("frostberry", 1), ("potato", 1)), station="cooking_pot"),
    RecipeDef("cook_crystal_banquet", "cook", "crystal_banquet", 1, (("crystal_eel", 1), ("crystal_herb", 1), ("pumpkin", 1)), station="cooking_pot"),
    RecipeDef("cook_fishermans_platter", "cook", "fishermans_platter", 1, (("river_trout", 1), ("forest_carp", 1), ("bread", 1)), station="cooking_pot"),
    RecipeDef("cook_spiced_meat_pie", "cook", "spiced_meat_pie", 1, (("raw_meat", 1), ("wheat", 2), ("herb_sulfurmoss", 1)), station="cooking_pot"),
    RecipeDef("cook_honey_berry_cake", "cook", "honey_berry_cake", 1, (("berry", 2), ("frostberry", 2), ("wheat", 2)), station="cooking_pot"),
    RecipeDef("cook_sunleaf_jerky", "cook", "sunleaf_jerky", 1, (("raw_meat", 1), ("herb_sunleaf", 2)), station="cooking_pot"),
    RecipeDef("cook_moonshroom_risotto", "cook", "moonshroom_risotto", 1, (("herb_moonshroom", 2), ("wheat", 2), ("carrot", 1)), station="cooking_pot"),
    RecipeDef("cook_frostmint_sorbet", "cook", "frostmint_sorbet", 1, (("frostberry", 1), ("herb_frostmint", 1), ("snow", 2)), station="cooking_pot"),
    RecipeDef("cook_starflower_nectar", "cook", "starflower_nectar", 1, (("herb_starflower", 1), ("berry", 2), ("frostberry", 1)), station="cooking_pot"),
    RecipeDef("cook_bloodthorn_tonic_soup", "cook", "bloodthorn_tonic_soup", 1, (("herb_bloodthorn", 1), ("raw_meat", 2), ("pumpkin", 1)), station="cooking_pot"),
    RecipeDef("cook_glacier_fish_stew", "cook", "glacier_fish_stew", 1, (("glacier_salmon", 1), ("frost_cod", 1), ("potato", 1)), station="cooking_pot"),
    RecipeDef("cook_frontier_grand_feast", "cook", "frontier_grand_feast", 1, (("golden_crucian", 1), ("pumpkin", 1), ("cooked_meat", 1), ("crystal_herb", 1)), station="cooking_pot"),

    # =========================================================================
    # v0.8.0 Phase 2 신규 연금대 레시피 (station="alchemy_bench", +31 -> 총 35)
    # =========================================================================
    # 연금 기초 추출물·촉매 4종
    RecipeDef("brew_herb_extract", "alchemy", "herb_extract", 2, (("herb_sunleaf", 1), ("herb_briar", 1)), station="alchemy_bench"),
    RecipeDef("brew_star_dust", "alchemy", "star_dust", 2, (("herb_starflower", 1), ("crystal_shard", 1)), station="alchemy_bench"),
    RecipeDef("brew_blood_essence", "alchemy", "blood_essence", 2, (("herb_bloodthorn", 1), ("slime_gel", 2)), station="alchemy_bench"),
    RecipeDef("brew_runic_ink", "alchemy", "runic_ink", 2, (("rune_dust", 2), ("herb_extract", 1), ("glass_pane", 1)), station="alchemy_bench"),
    # 포션·비약·해독제·무기 코팅 27종
    RecipeDef("brew_greater_hp_potion", "alchemy", "greater_hp_potion", 1, (("herb_extract", 2), ("berry", 3), ("glass_pane", 1)), station="alchemy_bench"),
    RecipeDef("brew_supreme_hp_potion", "alchemy", "supreme_hp_potion", 1, (("herb_extract", 3), ("star_dust", 1), ("herb_crystallotus", 2)), station="alchemy_bench"),
    RecipeDef("brew_greater_stamina_potion", "alchemy", "greater_stamina_potion", 1, (("herb_frostmint", 2), ("crystal_shard", 1), ("glass_pane", 1)), station="alchemy_bench"),
    RecipeDef("brew_supreme_stamina_potion", "alchemy", "supreme_stamina_potion", 1, (("herb_frostmint", 2), ("star_dust", 1), ("mana_crystal", 1)), station="alchemy_bench"),
    RecipeDef("brew_antidote_flask", "alchemy", "antidote_flask", 1, (("herb_sunleaf", 2), ("toxic_mucus", 1)), station="alchemy_bench"),
    RecipeDef("brew_purifying_elixir", "alchemy", "purifying_elixir", 1, (("herb_extract", 2), ("herb_crystallotus", 1), ("crystal_herb", 1)), station="alchemy_bench"),
    RecipeDef("brew_haste_elixir", "alchemy", "haste_elixir", 1, (("herb_frostmint", 2), ("star_dust", 1), ("bat_wing", 1)), station="alchemy_bench"),
    RecipeDef("brew_iron_skin_elixir", "alchemy", "iron_skin_elixir", 1, (("herb_briar", 2), ("iron_ore", 2), ("slime_gel", 1)), station="alchemy_bench"),
    RecipeDef("brew_aegis_elixir", "alchemy", "aegis_elixir", 1, (("herb_crystallotus", 2), ("obsidian_ore", 1), ("mana_crystal", 1)), station="alchemy_bench"),
    RecipeDef("brew_berserker_brew", "alchemy", "berserker_brew", 1, (("blood_essence", 1), ("herb_sulfurmoss", 2), ("raw_meat", 1)), station="alchemy_bench"),
    RecipeDef("brew_frost_resist_tonic", "alchemy", "frost_resist_tonic", 1, (("herb_frostmint", 2), ("frostberry", 2), ("herb_extract", 1)), station="alchemy_bench"),
    RecipeDef("brew_flame_resist_tonic", "alchemy", "flame_resist_tonic", 1, (("herb_sulfurmoss", 2), ("magma_shard", 1), ("herb_extract", 1)), station="alchemy_bench"),
    RecipeDef("brew_venom_resist_tonic", "alchemy", "venom_resist_tonic", 1, (("herb_briar", 2), ("toxic_mucus", 2), ("herb_extract", 1)), station="alchemy_bench"),
    RecipeDef("brew_bleed_clot_salve", "alchemy", "bleed_clot_salve", 1, (("herb_sunleaf", 2), ("herb_bloodthorn", 1), ("slime_gel", 1)), station="alchemy_bench"),
    RecipeDef("brew_starlight_elixir", "alchemy", "starlight_elixir", 1, (("star_dust", 2), ("herb_moonshroom", 2), ("mana_crystal", 1)), station="alchemy_bench"),
    RecipeDef("brew_blood_fury_elixir", "alchemy", "blood_fury_elixir", 1, (("blood_essence", 2), ("bloodwolf_fang", 1), ("star_dust", 1)), station="alchemy_bench"),
    RecipeDef("brew_venom_blade_oil", "alchemy", "venom_blade_oil", 1, (("toxic_mucus", 2), ("resin_sap", 1), ("herb_briar", 1)), station="alchemy_bench"),
    RecipeDef("brew_frost_blade_oil", "alchemy", "frost_blade_oil", 1, (("ice_crystal", 1), ("resin_sap", 1), ("herb_frostmint", 1)), station="alchemy_bench"),
    RecipeDef("brew_flame_blade_oil", "alchemy", "flame_blade_oil", 1, (("magma_shard", 1), ("resin_sap", 1), ("sulfur_powder", 1)), station="alchemy_bench"),
    RecipeDef("brew_aether_tonic", "alchemy", "aether_tonic", 1, (("mana_crystal", 1), ("aether_ingot", 1), ("herb_crystallotus", 2)), station="alchemy_bench"),
    RecipeDef("brew_sunleaf_brew", "alchemy", "sunleaf_brew", 1, (("herb_sunleaf", 2), ("berry", 2)), station="alchemy_bench"),
    RecipeDef("brew_moonlight_draught", "alchemy", "moonlight_draught", 1, (("herb_moonshroom", 2), ("herb_extract", 1)), station="alchemy_bench"),
    RecipeDef("brew_bleed_blade_oil", "alchemy", "bleed_blade_oil", 1, (("herb_bloodthorn", 1), ("resin_sap", 1), ("bat_wing", 1)), station="alchemy_bench"),
    RecipeDef("brew_warding_salve", "alchemy", "warding_salve", 1, (("herb_sunleaf", 1), ("herb_briar", 1), ("slime_gel", 2)), station="alchemy_bench"),
    RecipeDef("brew_mana_draft", "alchemy", "mana_draft", 1, (("herb_crystallotus", 1), ("herb_frostmint", 1), ("glass_pane", 1)), station="alchemy_bench"),
    RecipeDef("brew_hunters_tonic", "alchemy", "hunters_tonic", 1, (("herb_briar", 2), ("boar_tusk", 1), ("herb_extract", 1)), station="alchemy_bench"),
    RecipeDef("brew_void_elixir", "alchemy", "void_elixir", 1, (("void_essence", 2), ("star_dust", 1), ("blood_essence", 1)), station="alchemy_bench"),

    # =========================================================================
    # v0.8.0 Phase 2 룬·마법부여대 (station="rune_altar", 28종)
    # =========================================================================
    # 스킬서 9종 각인
    RecipeDef("rune_tome_shield_bash", "rune", "tome_shield_bash", 1, (("parchment", 2), ("runic_ink", 1), ("warlord_seal", 1)), station="rune_altar"),
    RecipeDef("rune_tome_berserk_roar", "rune", "tome_berserk_roar", 1, (("parchment", 2), ("runic_ink", 1), ("bloodwolf_fang", 1)), station="rune_altar"),
    RecipeDef("rune_tome_venom_rain", "rune", "tome_venom_rain", 1, (("parchment", 2), ("runic_ink", 1), ("arachne_gland", 1)), station="rune_altar"),
    RecipeDef("rune_tome_shadow_step", "rune", "tome_shadow_step", 1, (("parchment", 2), ("runic_ink", 1), ("frost_tyrant_pelt", 1)), station="rune_altar"),
    RecipeDef("rune_tome_grappling_hook", "rune", "tome_grappling_hook", 1, (("parchment", 2), ("runic_ink", 1), ("elder_heartwood", 1)), station="rune_altar"),
    RecipeDef("rune_tome_hunters_mark", "rune", "tome_hunters_mark", 1, (("parchment", 2), ("runic_ink", 2), ("rune_dust", 3)), station="rune_altar"),
    RecipeDef("rune_tome_chain_lightning", "rune", "tome_chain_lightning", 1, (("parchment", 2), ("runic_ink", 1), ("obsidian_core", 1), ("rune_fragment", 1)), station="rune_altar"),
    RecipeDef("rune_tome_meteor_strike", "rune", "tome_meteor_strike", 1, (("parchment", 2), ("runic_ink", 2), ("magma_shard", 3), ("obsidian_core", 1)), station="rune_altar"),
    RecipeDef("rune_tome_crystal_aegis", "rune", "tome_crystal_aegis", 1, (("parchment", 2), ("runic_ink", 2), ("arbiter_prism", 1), ("mana_crystal", 1)), station="rune_altar"),
    # 레어보스 소환 미끼 5종
    RecipeDef("rune_lure_golden_slime_king", "rune", "lure_golden_slime_king", 1, (("slime_gel", 6), ("ancient_gold_ingot", 2), ("sunken_pouch", 1)), station="rune_altar"),
    RecipeDef("rune_lure_midnight_reaper", "rune", "lure_midnight_reaper", 1, (("shadow_silk", 2), ("blood_essence", 2), ("rune_ingot", 2)), station="rune_altar"),
    RecipeDef("rune_lure_frostwyrm_drake", "rune", "lure_frostwyrm_drake", 1, (("frost_tyrant_pelt", 1), ("ice_crystal", 3), ("frost_iron_ingot", 3)), station="rune_altar"),
    RecipeDef("rune_lure_volcanic_behemoth", "rune", "lure_volcanic_behemoth", 1, (("obsidian_core", 1), ("magma_shard", 4), ("obsidian_ingot", 3)), station="rune_altar"),
    RecipeDef("rune_lure_void_architect", "rune", "lure_void_architect", 1, (("arbiter_prism", 1), ("ancient_rune_core", 1), ("aether_ingot", 2)), station="rune_altar"),
    # 지팡이·마도서·두루마리·신화 룬 장비 14종
    RecipeDef("rune_recall_scroll", "rune", "recall_scroll", 1, (("parchment", 1), ("runic_ink", 1), ("herb_sunleaf", 1)), station="rune_altar"),
    RecipeDef("rune_amber_staff", "rune", "amber_staff", 1, (("amber_gem", 2), ("timber_beam", 2), ("resin_sap", 1)), station="rune_altar"),
    RecipeDef("rune_treant_staff", "rune", "treant_staff", 1, (("elder_heartwood", 1), ("treant_bark", 3), ("herb_briar", 2)), station="rune_altar"),
    RecipeDef("rune_frost_staff", "rune", "frost_staff", 1, (("frost_iron_ingot", 3), ("ice_crystal", 2), ("frost_log", 2)), station="rune_altar"),
    RecipeDef("rune_rune_staff", "rune", "rune_staff", 1, (("rune_ingot", 3), ("rune_fragment", 2), ("mana_crystal", 1)), station="rune_altar"),
    RecipeDef("rune_shadow_staff", "rune", "shadow_staff", 1, (("shadow_silk", 2), ("void_essence", 3), ("mana_crystal", 1)), station="rune_altar"),
    RecipeDef("rune_aether_staff", "rune", "aether_staff", 1, (("aether_ingot", 4), ("star_dust", 2), ("mana_crystal", 2)), station="rune_altar"),
    RecipeDef("rune_frostwyrm_staff", "rune", "frostwyrm_staff", 1, (("frostwyrm_scale", 2), ("frost_iron_ingot", 3), ("ice_crystal", 2), ("ancient_rune_core", 1)), station="rune_altar"),
    RecipeDef("rune_amber_grimoire", "rune", "amber_grimoire", 1, (("parchment", 2), ("amber_gem", 2), ("runic_ink", 1)), station="rune_altar"),
    RecipeDef("rune_rune_grimoire", "rune", "rune_grimoire", 1, (("parchment", 3), ("runic_ink", 2), ("rune_ingot", 2)), station="rune_altar"),
    RecipeDef("rune_crystal_grimoire", "rune", "crystal_grimoire", 1, (("parchment", 3), ("runic_ink", 2), ("crystal_shard", 4), ("prism_shard", 1)), station="rune_altar"),
    RecipeDef("rune_aether_grimoire", "rune", "aether_grimoire", 1, (("parchment", 4), ("runic_ink", 3), ("aether_ingot", 2), ("arbiter_prism", 1)), station="rune_altar"),
    RecipeDef("rune_aether_focus_amulet", "rune", "aether_focus_amulet", 1, (("aether_ingot", 3), ("mana_crystal", 2), ("star_dust", 2)), station="rune_altar"),
    RecipeDef("rune_void_aegis_ring", "rune", "void_aegis_ring", 1, (("void_essence", 3), ("ancient_rune_core", 1), ("aether_ingot", 2)), station="rune_altar"),
]

RECIPE_MAP: dict[str, RecipeDef] = {r.recipe_id: r for r in RECIPES}
