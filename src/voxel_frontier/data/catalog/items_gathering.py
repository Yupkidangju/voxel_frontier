"""채집·광석·주괴·목재·약초·작물·낚시·몬스터 전리품·촉매 아이템 및 메타데이터 카탈로그.

Spec: docs/design/v0.8.0_expansion_spec.md §2.1, §2.2, §2.3, §3.1
Invariant: 본 모듈은 ursina / panda3d / numpy 를 import 하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass

from voxel_frontier.core.types import BiomeId, BlockId, DayPhase


@dataclass(frozen=True, slots=True)
class ItemDef:
    item_id: str
    name_key: str
    kind: str                    # resource | block | structure | weapon_* | offhand | tool_* | armor | food | potion | consumable | seed | vehicle | summon | trophy | accessory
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
    # v0.8.0 Phase 1 7슬롯 장비·파생 스탯 확장 필드 (기본값 0/None으로 기존 아이템 무영향)
    equip_slot: str | None = None
    weapon_class: str | None = None
    crit_chance: float = 0.0
    crit_mult: float = 0.0
    move_speed_mult: float = 0.0
    max_hp_bonus: float = 0.0
    max_stamina_bonus: float = 0.0
    lifesteal: float = 0.0
    thorns: float = 0.0
    harvest_yield_bonus: float = 0.0
    on_hit_effect: str | None = None
    on_hit_chance: float = 0.0
    on_hit_duration: float = 0.0
    set_id: str | None = None
    # v0.8.0 Phase 2 스킬서·레어보스 미끼·소비품 상태효과/정화 확장 필드
    unlock_skill_id: str | None = None
    summon_boss_id: str | None = None
    grant_status: str | None = None
    grant_status_duration: float = 0.0
    grant_status_power: float = 0.0
    cleanse_negative: bool = False


@dataclass(frozen=True, slots=True)
class CropDef:
    """재배 가능한 작물 6종 메타데이터."""

    crop_id: str
    seed_item: str
    harvest_item: str
    growth_seconds: float
    min_yield: int = 2
    max_yield: int = 3
    seed_return_chance: float = 0.65
    preferred_biome: BiomeId | None = None
    color_hex: str = "#FBBF24"


@dataclass(frozen=True, slots=True)
class FishingLootEntry:
    """바이옴·시간대별 낚시 어종 및 인양물 가중치 항목."""

    item_id: str
    weight: float
    biomes: tuple[BiomeId, ...]        # 빈 튜플 = 전 바이옴
    phases: tuple[DayPhase, ...] = ()  # 빈 튜플 = 전 시간대
    is_salvage: bool = False
    xp_reward: int = 12


CROPS: dict[str, CropDef] = {
    "wheat": CropDef(
        crop_id="wheat",
        seed_item="wheat_seed",
        harvest_item="wheat",
        growth_seconds=100.0,
        min_yield=2,
        max_yield=3,
        seed_return_chance=0.65,
        preferred_biome=BiomeId.MEADOW_RIVER,
        color_hex="#FBBF24",
    ),
    "carrot": CropDef(
        crop_id="carrot",
        seed_item="carrot_seed",
        harvest_item="carrot",
        growth_seconds=90.0,
        min_yield=2,
        max_yield=4,
        seed_return_chance=0.65,
        preferred_biome=BiomeId.MEADOW_RIVER,
        color_hex="#FB923C",
    ),
    "potato": CropDef(
        crop_id="potato",
        seed_item="potato_seed",
        harvest_item="potato",
        growth_seconds=95.0,
        min_yield=2,
        max_yield=4,
        seed_return_chance=0.65,
        preferred_biome=BiomeId.MEADOW_RIVER,
        color_hex="#D6B57A",
    ),
    "pumpkin": CropDef(
        crop_id="pumpkin",
        seed_item="pumpkin_seed",
        harvest_item="pumpkin",
        growth_seconds=120.0,
        min_yield=1,
        max_yield=3,
        seed_return_chance=0.60,
        preferred_biome=BiomeId.FOREST,
        color_hex="#EA580C",
    ),
    "frostberry": CropDef(
        crop_id="frostberry",
        seed_item="frostberry_seed",
        harvest_item="frostberry",
        growth_seconds=115.0,
        min_yield=2,
        max_yield=3,
        seed_return_chance=0.60,
        preferred_biome=BiomeId.ROCK_SNOW_MOUNTAIN,
        color_hex="#67E8F9",
    ),
    "crystal_herb": CropDef(
        crop_id="crystal_herb",
        seed_item="crystal_herb_seed",
        harvest_item="crystal_herb",
        growth_seconds=130.0,
        min_yield=1,
        max_yield=2,
        seed_return_chance=0.55,
        preferred_biome=BiomeId.ANCIENT_CRYSTAL,
        color_hex="#A78BFA",
    ),
}

SEED_TO_CROP: dict[str, str] = {c.seed_item: c.crop_id for c in CROPS.values()}


FISHING_LOOT_TABLE: tuple[FishingLootEntry, ...] = (
    # 기존 호환 기본 어종(meadow_river 주간 최고 가중치 유지)
    FishingLootEntry("raw_fish", 50.0, (BiomeId.MEADOW_RIVER, BiomeId.FOREST), (), False, 12),
    # 신규 바이옴·시간대별 어종 8종
    FishingLootEntry("river_trout", 28.0, (BiomeId.MEADOW_RIVER,), (DayPhase.DAY, DayPhase.DAWN), False, 14),
    FishingLootEntry("forest_carp", 28.0, (BiomeId.FOREST,), (DayPhase.DAY, DayPhase.DAWN, DayPhase.DUSK), False, 15),
    FishingLootEntry("golden_crucian", 10.0, (BiomeId.MEADOW_RIVER, BiomeId.FOREST), (DayPhase.DAY, DayPhase.DUSK), False, 20),
    FishingLootEntry("glacier_salmon", 30.0, (BiomeId.ROCK_SNOW_MOUNTAIN,), (), False, 18),
    FishingLootEntry("frost_cod", 26.0, (BiomeId.ROCK_SNOW_MOUNTAIN,), (DayPhase.DUSK, DayPhase.NIGHT, DayPhase.DAWN), False, 18),
    FishingLootEntry("crystal_eel", 30.0, (BiomeId.ANCIENT_CRYSTAL,), (), False, 22),
    FishingLootEntry("night_catfish", 26.0, (BiomeId.MEADOW_RIVER, BiomeId.FOREST), (DayPhase.DUSK, DayPhase.NIGHT), False, 16),
    FishingLootEntry("void_koi", 14.0, (BiomeId.ANCIENT_CRYSTAL,), (DayPhase.NIGHT, DayPhase.DUSK), False, 26),
    # 신규 저확률 인양물 3종
    FishingLootEntry("sunken_pouch", 6.0, (), (), True, 18),
    FishingLootEntry("ancient_pearl", 4.0, (BiomeId.MEADOW_RIVER, BiomeId.FOREST, BiomeId.ROCK_SNOW_MOUNTAIN), (), True, 24),
    FishingLootEntry("rune_fragment", 4.0, (BiomeId.ROCK_SNOW_MOUNTAIN, BiomeId.ANCIENT_CRYSTAL), (), True, 26),
)


# Phase 2 완료: 모든 Phase 1 선행 자원이 실레시피 입력(sink)에 연결되어 빈 집합 유지
PHASE1_PRELUDE_RESOURCES: frozenset[str] = frozenset()


GATHERING_ITEMS: dict[str, ItemDef] = {
    # 기존 블록·자원·씨앗·작물·기본 어종 (20종)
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
    "wheat": ItemDef("wheat", "item.wheat", "resource", max_stack=99, color_hex="#FBBF24"),
    "wheat_seed": ItemDef("wheat_seed", "item.wheat_seed", "seed", max_stack=60, color_hex="#A3E635"),
    "raw_fish": ItemDef("raw_fish", "item.raw_fish", "food", max_stack=30, hunger_restore=16, hp_restore=6, color_hex="#38BDF8"),
    # v0.8.0 Phase 1 신규 광석 8종
    "tin_ore": ItemDef("tin_ore", "item.tin_ore", "resource", color_hex="#B2BEC6"),
    "silver_ore": ItemDef("silver_ore", "item.silver_ore", "resource", color_hex="#D6E0EC"),
    "frost_iron_ore": ItemDef("frost_iron_ore", "item.frost_iron_ore", "resource", color_hex="#7EC4EC"),
    "obsidian_ore": ItemDef("obsidian_ore", "item.obsidian_ore", "resource", color_hex="#483660"),
    "amber_ore": ItemDef("amber_ore", "item.amber_ore", "resource", color_hex="#EAA434"),
    "ancient_gold_ore": ItemDef("ancient_gold_ore", "item.ancient_gold_ore", "resource", color_hex="#F4C844"),
    "rune_stone_ore": ItemDef("rune_stone_ore", "item.rune_stone_ore", "resource", color_hex="#70A2F8"),
    "aether_ore": ItemDef("aether_ore", "item.aether_ore", "resource", color_hex="#A476FF"),
    # v0.8.0 Phase 1 신규 목재 3종
    "pine_log": ItemDef("pine_log", "item.pine_log", "block", place_block_id=BlockId.PINE_LOG, color_hex="#6E4C2E"),
    "frost_log": ItemDef("frost_log", "item.frost_log", "block", place_block_id=BlockId.FROST_LOG, color_hex="#88AAC2"),
    "crystal_log": ItemDef("crystal_log", "item.crystal_log", "block", place_block_id=BlockId.CRYSTAL_LOG, color_hex="#7E76E0"),
    # v0.8.0 Phase 1 신규 약초 8종
    "herb_sunleaf": ItemDef("herb_sunleaf", "item.herb_sunleaf", "resource", color_hex="#EAD44A"),
    "herb_briar": ItemDef("herb_briar", "item.herb_briar", "resource", color_hex="#A85C44"),
    "herb_moonshroom": ItemDef("herb_moonshroom", "item.herb_moonshroom", "resource", color_hex="#8EA8F4"),
    "herb_frostmint": ItemDef("herb_frostmint", "item.herb_frostmint", "resource", color_hex="#7CE8EC"),
    "herb_sulfurmoss": ItemDef("herb_sulfurmoss", "item.herb_sulfurmoss", "resource", color_hex="#CCC23E"),
    "herb_crystallotus": ItemDef("herb_crystallotus", "item.herb_crystallotus", "resource", color_hex="#6CE0FA"),
    "herb_starflower": ItemDef("herb_starflower", "item.herb_starflower", "resource", color_hex="#F6E284"),
    "herb_bloodthorn": ItemDef("herb_bloodthorn", "item.herb_bloodthorn", "resource", color_hex="#C43048"),
    # v0.8.0 Phase 1 신규 작물 씨앗 5종
    "carrot_seed": ItemDef("carrot_seed", "item.carrot_seed", "seed", max_stack=60, color_hex="#FB923C"),
    "potato_seed": ItemDef("potato_seed", "item.potato_seed", "seed", max_stack=60, color_hex="#C8A96A"),
    "pumpkin_seed": ItemDef("pumpkin_seed", "item.pumpkin_seed", "seed", max_stack=60, color_hex="#F97316"),
    "frostberry_seed": ItemDef("frostberry_seed", "item.frostberry_seed", "seed", max_stack=60, color_hex="#67E8F9"),
    "crystal_herb_seed": ItemDef("crystal_herb_seed", "item.crystal_herb_seed", "seed", max_stack=60, color_hex="#A78BFA"),
    # v0.8.0 Phase 1 신규 수확 작물 5종
    "carrot": ItemDef("carrot", "item.carrot", "food", max_stack=40, hunger_restore=16, hp_restore=8, color_hex="#FB923C"),
    "potato": ItemDef("potato", "item.potato", "food", max_stack=40, hunger_restore=18, hp_restore=8, color_hex="#D6B57A"),
    "pumpkin": ItemDef("pumpkin", "item.pumpkin", "food", max_stack=30, hunger_restore=24, hp_restore=10, color_hex="#EA580C"),
    "frostberry": ItemDef("frostberry", "item.frostberry", "food", max_stack=40, hunger_restore=16, hp_restore=10, stamina_restore=12, color_hex="#67E8F9"),
    "crystal_herb": ItemDef("crystal_herb", "item.crystal_herb", "food", max_stack=40, hunger_restore=10, hp_restore=12, stamina_restore=20, color_hex="#A78BFA"),
    # v0.8.0 Phase 1 신규 어종 8종 + 인양물 3종
    "river_trout": ItemDef("river_trout", "item.river_trout", "food", max_stack=30, hunger_restore=18, hp_restore=8, color_hex="#60A5FA"),
    "forest_carp": ItemDef("forest_carp", "item.forest_carp", "food", max_stack=30, hunger_restore=20, hp_restore=8, color_hex="#84CC16"),
    "golden_crucian": ItemDef("golden_crucian", "item.golden_crucian", "food", max_stack=30, hunger_restore=22, hp_restore=14, color_hex="#FACC15"),
    "glacier_salmon": ItemDef("glacier_salmon", "item.glacier_salmon", "food", max_stack=30, hunger_restore=24, hp_restore=12, color_hex="#FB7185"),
    "frost_cod": ItemDef("frost_cod", "item.frost_cod", "food", max_stack=30, hunger_restore=22, hp_restore=10, stamina_restore=10, color_hex="#7DD3FC"),
    "crystal_eel": ItemDef("crystal_eel", "item.crystal_eel", "food", max_stack=30, hunger_restore=20, hp_restore=12, stamina_restore=18, color_hex="#38E0F0"),
    "night_catfish": ItemDef("night_catfish", "item.night_catfish", "food", max_stack=30, hunger_restore=22, hp_restore=10, color_hex="#64748B"),
    "void_koi": ItemDef("void_koi", "item.void_koi", "food", max_stack=20, hunger_restore=26, hp_restore=18, stamina_restore=20, color_hex="#8B5CF6"),
    "sunken_pouch": ItemDef("sunken_pouch", "item.sunken_pouch", "resource", max_stack=30, color_hex="#B47B44"),
    "ancient_pearl": ItemDef("ancient_pearl", "item.ancient_pearl", "resource", max_stack=30, color_hex="#F1F5F9"),
    "rune_fragment": ItemDef("rune_fragment", "item.rune_fragment", "resource", max_stack=50, color_hex="#818CF8"),
    # v0.8.0 Phase 2 신규 주괴 6종 & 제련·가공 소재 13종 (19종)
    "bronze_ingot": ItemDef("bronze_ingot", "item.bronze_ingot", "resource", color_hex="#CD7F32"),
    "silver_ingot": ItemDef("silver_ingot", "item.silver_ingot", "resource", color_hex="#E2E8F0"),
    "frost_iron_ingot": ItemDef("frost_iron_ingot", "item.frost_iron_ingot", "resource", color_hex="#7DD3FC"),
    "obsidian_ingot": ItemDef("obsidian_ingot", "item.obsidian_ingot", "resource", color_hex="#581C87"),
    "ancient_gold_ingot": ItemDef("ancient_gold_ingot", "item.ancient_gold_ingot", "resource", color_hex="#FACC15"),
    "aether_ingot": ItemDef("aether_ingot", "item.aether_ingot", "resource", color_hex="#C084FC"),
    "charcoal": ItemDef("charcoal", "item.charcoal", "resource", color_hex="#1E293B"),
    "glass_pane": ItemDef("glass_pane", "item.glass_pane", "resource", color_hex="#BAE6FD"),
    "stone_brick": ItemDef("stone_brick", "item.stone_brick", "resource", color_hex="#94A3B8"),
    "slate_brick": ItemDef("slate_brick", "item.slate_brick", "resource", color_hex="#475569"),
    "amber_gem": ItemDef("amber_gem", "item.amber_gem", "resource", color_hex="#F59E0B"),
    "rune_ingot": ItemDef("rune_ingot", "item.rune_ingot", "resource", color_hex="#60A5FA"),
    "treated_leather": ItemDef("treated_leather", "item.treated_leather", "resource", color_hex="#92400E"),
    "woven_cloth": ItemDef("woven_cloth", "item.woven_cloth", "resource", color_hex="#E5E7EB"),
    "silk_thread": ItemDef("silk_thread", "item.silk_thread", "resource", color_hex="#F8FAFC"),
    "frost_leather": ItemDef("frost_leather", "item.frost_leather", "resource", color_hex="#93C5FD"),
    "shadow_silk": ItemDef("shadow_silk", "item.shadow_silk", "resource", color_hex="#4C1D95"),
    "timber_beam": ItemDef("timber_beam", "item.timber_beam", "resource", color_hex="#854D0E"),
    "reinforced_plate": ItemDef("reinforced_plate", "item.reinforced_plate", "resource", color_hex="#64748B"),
    # v0.8.0 Phase 2 중간보스 8종 고유 전리품 (8종)
    "warlord_seal": ItemDef("warlord_seal", "item.warlord_seal", "resource", max_stack=20, color_hex="#B45309"),
    "bloodwolf_fang": ItemDef("bloodwolf_fang", "item.bloodwolf_fang", "resource", max_stack=20, color_hex="#DC2626"),
    "arachne_gland": ItemDef("arachne_gland", "item.arachne_gland", "resource", max_stack=20, color_hex="#16A34A"),
    "elder_heartwood": ItemDef("elder_heartwood", "item.elder_heartwood", "resource", max_stack=20, color_hex="#15803D"),
    "frost_tyrant_pelt": ItemDef("frost_tyrant_pelt", "item.frost_tyrant_pelt", "resource", max_stack=20, color_hex="#38BDF8"),
    "obsidian_core": ItemDef("obsidian_core", "item.obsidian_core", "resource", max_stack=20, color_hex="#6D28D9"),
    "arbiter_prism": ItemDef("arbiter_prism", "item.arbiter_prism", "resource", max_stack=20, color_hex="#22D3EE"),
    "ancient_rune_core": ItemDef("ancient_rune_core", "item.ancient_rune_core", "resource", max_stack=20, color_hex="#818CF8"),
    # v0.8.0 Phase 2 레어보스 소재 전리품 (2종)
    "frostwyrm_scale": ItemDef("frostwyrm_scale", "item.frostwyrm_scale", "resource", max_stack=20, color_hex="#0EA5E9"),
    "obsidian_heart": ItemDef("obsidian_heart", "item.obsidian_heart", "resource", max_stack=20, color_hex="#EA580C"),
    # v0.8.0 Phase 2 일반 몬스터 전리품 (14종)
    "toxic_mucus": ItemDef("toxic_mucus", "item.toxic_mucus", "resource", color_hex="#65A30D"),
    "boar_tusk": ItemDef("boar_tusk", "item.boar_tusk", "resource", color_hex="#FEF3C7"),
    "bat_wing": ItemDef("bat_wing", "item.bat_wing", "resource", color_hex="#475569"),
    "spider_silk": ItemDef("spider_silk", "item.spider_silk", "resource", color_hex="#E2E8F0"),
    "treant_bark": ItemDef("treant_bark", "item.treant_bark", "resource", color_hex="#713F12"),
    "frost_pelt": ItemDef("frost_pelt", "item.frost_pelt", "resource", color_hex="#BAE6FD"),
    "yeti_fur": ItemDef("yeti_fur", "item.yeti_fur", "resource", color_hex="#F1F5F9"),
    "magma_shard": ItemDef("magma_shard", "item.magma_shard", "resource", color_hex="#F97316"),
    "void_essence": ItemDef("void_essence", "item.void_essence", "resource", color_hex="#7C3AED"),
    "rune_dust": ItemDef("rune_dust", "item.rune_dust", "resource", color_hex="#93C5FD"),
    "shadow_cloth": ItemDef("shadow_cloth", "item.shadow_cloth", "resource", color_hex="#312E81"),
    "prism_shard": ItemDef("prism_shard", "item.prism_shard", "resource", color_hex="#67E8F9"),
    "wolf_pelt": ItemDef("wolf_pelt", "item.wolf_pelt", "resource", color_hex="#78716C"),
    "goblin_cloth": ItemDef("goblin_cloth", "item.goblin_cloth", "resource", color_hex="#A3A380"),
    # v0.8.0 Phase 2 촉매·추출물·부품 소재 (12종)
    "resin_sap": ItemDef("resin_sap", "item.resin_sap", "resource", color_hex="#D97706"),
    "ice_crystal": ItemDef("ice_crystal", "item.ice_crystal", "resource", color_hex="#38BDF8"),
    "sulfur_powder": ItemDef("sulfur_powder", "item.sulfur_powder", "resource", color_hex="#EAB308"),
    "star_dust": ItemDef("star_dust", "item.star_dust", "resource", color_hex="#FDE047"),
    "blood_essence": ItemDef("blood_essence", "item.blood_essence", "resource", color_hex="#B91C1C"),
    "herb_extract": ItemDef("herb_extract", "item.herb_extract", "resource", color_hex="#22C55E"),
    "mana_crystal": ItemDef("mana_crystal", "item.mana_crystal", "resource", color_hex="#8B5CF6"),
    "steel_rivet": ItemDef("steel_rivet", "item.steel_rivet", "resource", color_hex="#94A3B8"),
    "bowstring": ItemDef("bowstring", "item.bowstring", "resource", color_hex="#D6D3D1"),
    "quiver_frame": ItemDef("quiver_frame", "item.quiver_frame", "resource", color_hex="#9A3412"),
    "parchment": ItemDef("parchment", "item.parchment", "resource", color_hex="#FDE68A"),
    "runic_ink": ItemDef("runic_ink", "item.runic_ink", "resource", color_hex="#6366F1"),
}
