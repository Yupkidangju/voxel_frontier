"""7슬롯 장비(120종), 10종 3피스 세트 효과, 강화 비용 및 레거시 슬롯 별칭 카탈로그.

Spec: docs/design/v0.8.0_expansion_spec.md §2.3, §3.1
Invariant: 본 모듈은 ursina / panda3d / numpy 를 import 하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass

from .items_gathering import ItemDef


# 장비 강화 단계 상한 및 단계별 재료 비용 (단일 진실 원천)
MAX_UPGRADE_LEVEL = 5

UPGRADE_COSTS: dict[int, tuple[tuple[str, int], ...]] = {
    0: (("copper_ingot", 2),),
    1: (("iron_ingot", 2),),
    2: (("iron_ingot", 3), ("coal", 2)),
    3: (("crystal_shard", 3), ("iron_ingot", 2)),
    4: (("crystal_shard", 5), ("iron_ingot", 4)),
}

# v1~v3 세이브 및 레거시 코드 호환 슬롯 별칭
LEGACY_EQUIP_SLOT_ALIASES: dict[str, str] = {
    "armor": "body",
}


@dataclass(frozen=True, slots=True)
class SetBonusDef:
    """동일 set_id 장비 2피스/3피스 착용 시 활성화되는 세트 보너스 정의."""

    set_id: str
    required_pieces: int
    atk_bonus: int = 0
    defense_bonus: int = 0
    max_hp_bonus: float = 0.0
    max_stamina_bonus: float = 0.0
    move_speed_mult: float = 0.0
    crit_chance: float = 0.0
    crit_mult: float = 0.0
    lifesteal: float = 0.0
    thorns: float = 0.0
    harvest_yield_bonus: float = 0.0


SET_BONUSES: dict[str, tuple[SetBonusDef, ...]] = {
    "leather": (
        SetBonusDef("leather", 2, max_stamina_bonus=15.0, move_speed_mult=0.06),
        SetBonusDef("leather", 3, max_hp_bonus=15.0, crit_chance=0.05),
    ),
    "copper": (
        SetBonusDef("copper", 2, defense_bonus=3, harvest_yield_bonus=0.10),
        SetBonusDef("copper", 3, atk_bonus=3, max_hp_bonus=20.0),
    ),
    "bronze": (
        SetBonusDef("bronze", 2, defense_bonus=4, max_hp_bonus=20.0),
        SetBonusDef("bronze", 3, atk_bonus=4, thorns=0.06),
    ),
    "hunter": (
        SetBonusDef("hunter", 2, move_speed_mult=0.08, crit_chance=0.06),
        SetBonusDef("hunter", 3, atk_bonus=5, crit_mult=0.15, max_stamina_bonus=20.0),
    ),
    "iron": (
        SetBonusDef("iron", 2, defense_bonus=5, max_hp_bonus=25.0),
        SetBonusDef("iron", 3, atk_bonus=4, thorns=0.08),
    ),
    "silver": (
        SetBonusDef("silver", 2, crit_chance=0.06, move_speed_mult=0.06),
        SetBonusDef("silver", 3, atk_bonus=6, lifesteal=0.05, max_hp_bonus=25.0),
    ),
    "frost_beast": (
        SetBonusDef("frost_beast", 2, defense_bonus=6, max_hp_bonus=30.0),
        SetBonusDef("frost_beast", 3, thorns=0.10, crit_chance=0.07, max_stamina_bonus=25.0),
    ),
    "obsidian": (
        SetBonusDef("obsidian", 2, defense_bonus=8, max_hp_bonus=40.0),
        SetBonusDef("obsidian", 3, atk_bonus=7, thorns=0.14),
    ),
    "crystal": (
        SetBonusDef("crystal", 2, atk_bonus=6, crit_chance=0.08),
        SetBonusDef("crystal", 3, max_hp_bonus=40.0, crit_mult=0.20, lifesteal=0.06),
    ),
    "aether": (
        SetBonusDef("aether", 2, atk_bonus=9, crit_chance=0.10, move_speed_mult=0.10),
        SetBonusDef("aether", 3, defense_bonus=8, max_hp_bonus=55.0, max_stamina_bonus=35.0, crit_mult=0.25, lifesteal=0.08),
    ),
}


EQUIPMENT_ITEMS: dict[str, ItemDef] = {
    # 기존 무기 9종 (전투 스탯 100% 보존)
    "wood_sword": ItemDef("wood_sword", "item.wood_sword", "weapon_sword", max_stack=1, atk=10, attack_speed=0.32, attack_range=2.5, color_hex="#C89F74", equip_slot="weapon", weapon_class="sword"),
    "stone_sword": ItemDef("stone_sword", "item.stone_sword", "weapon_sword", max_stack=1, atk=16, attack_speed=0.32, attack_range=2.6, color_hex="#9CA3AF", equip_slot="weapon", weapon_class="sword"),
    "copper_sword": ItemDef("copper_sword", "item.copper_sword", "weapon_sword", max_stack=1, atk=22, attack_speed=0.31, attack_range=2.65, color_hex="#D97742", equip_slot="weapon", weapon_class="sword"),
    "iron_sword": ItemDef("iron_sword", "item.iron_sword", "weapon_sword", max_stack=1, atk=28, attack_speed=0.30, attack_range=2.7, color_hex="#E5E7EB", equip_slot="weapon", weapon_class="sword"),
    "crystal_sword": ItemDef("crystal_sword", "item.crystal_sword", "weapon_sword", max_stack=1, atk=42, attack_speed=0.31, attack_range=2.9, color_hex="#38BDF8", equip_slot="weapon", weapon_class="sword"),
    "wood_axe": ItemDef("wood_axe", "item.wood_axe", "weapon_axe", max_stack=1, atk=12, attack_speed=0.46, attack_range=2.4, tool_power=1.6, color_hex="#A47148", equip_slot="weapon", weapon_class="axe"),
    "iron_axe": ItemDef("iron_axe", "item.iron_axe", "weapon_axe", max_stack=1, atk=26, attack_speed=0.44, attack_range=2.55, tool_power=3.0, color_hex="#D1D5DB", equip_slot="weapon", weapon_class="axe"),
    "wood_bow": ItemDef("wood_bow", "item.wood_bow", "weapon_bow", max_stack=1, atk=13, attack_speed=0.52, attack_range=14.0, stamina_cost=8.0, color_hex="#B07D4F", equip_slot="weapon", weapon_class="bow"),
    "crystal_staff": ItemDef("crystal_staff", "item.crystal_staff", "weapon_staff", max_stack=1, atk=30, attack_speed=0.62, attack_range=12.0, stamina_cost=14.0, color_hex="#A78BFA", equip_slot="weapon", weapon_class="staff"),
    # 기존 도구 6종
    "wood_pickaxe": ItemDef("wood_pickaxe", "item.wood_pickaxe", "tool_pickaxe", max_stack=1, atk=5, tool_power=1.6, attack_range=6.0, color_hex="#B48352", equip_slot="tool"),
    "stone_pickaxe": ItemDef("stone_pickaxe", "item.stone_pickaxe", "tool_pickaxe", max_stack=1, atk=7, tool_power=2.3, attack_range=6.0, color_hex="#94A3B8", equip_slot="tool"),
    "copper_pickaxe": ItemDef("copper_pickaxe", "item.copper_pickaxe", "tool_pickaxe", max_stack=1, atk=8, tool_power=2.75, attack_range=6.0, color_hex="#D97742", equip_slot="tool"),
    "iron_pickaxe": ItemDef("iron_pickaxe", "item.iron_pickaxe", "tool_pickaxe", max_stack=1, atk=9, tool_power=3.2, attack_range=6.0, color_hex="#CBD5E1", equip_slot="tool"),
    "hoe": ItemDef("hoe", "item.hoe", "tool_hoe", max_stack=1, atk=4, tool_power=1.2, attack_range=6.0, color_hex="#9A6B42"),
    "fishing_rod": ItemDef("fishing_rod", "item.fishing_rod", "tool_fishing", max_stack=1, atk=2, attack_range=6.5, color_hex="#0EA5E9"),
    # 기존 방어구 4종 (body 슬롯, 기존 kind/방어력 불변)
    "leather_armor": ItemDef("leather_armor", "item.leather_armor", "armor", max_stack=1, defense=10, color_hex="#92400E", equip_slot="body", set_id="leather"),
    "copper_armor": ItemDef("copper_armor", "item.copper_armor", "armor", max_stack=1, defense=17, color_hex="#C86D3B", equip_slot="body", set_id="copper"),
    "iron_armor": ItemDef("iron_armor", "item.iron_armor", "armor", max_stack=1, defense=24, color_hex="#9CA3AF", equip_slot="body", set_id="iron"),
    "crystal_armor": ItemDef("crystal_armor", "item.crystal_armor", "armor", max_stack=1, defense=38, color_hex="#60A5FA", equip_slot="body", set_id="crystal"),

    # v0.8.0 Phase 2 신규 검 5종
    "bronze_sword": ItemDef("bronze_sword", "item.bronze_sword", "weapon_sword", max_stack=1, atk=25, attack_speed=0.31, attack_range=2.65, color_hex="#CD7F32", equip_slot="weapon", weapon_class="sword", crit_chance=0.04),
    "silver_sword": ItemDef("silver_sword", "item.silver_sword", "weapon_sword", max_stack=1, atk=32, attack_speed=0.29, attack_range=2.75, color_hex="#E2E8F0", equip_slot="weapon", weapon_class="sword", crit_chance=0.08),
    "frost_iron_sword": ItemDef("frost_iron_sword", "item.frost_iron_sword", "weapon_sword", max_stack=1, atk=37, attack_speed=0.30, attack_range=2.8, color_hex="#7DD3FC", equip_slot="weapon", weapon_class="sword", on_hit_effect="chill", on_hit_chance=0.35, on_hit_duration=3.5),
    "obsidian_sword": ItemDef("obsidian_sword", "item.obsidian_sword", "weapon_sword", max_stack=1, atk=46, attack_speed=0.32, attack_range=2.9, color_hex="#581C87", equip_slot="weapon", weapon_class="sword", on_hit_effect="burn", on_hit_chance=0.35, on_hit_duration=4.0),
    "aether_sword": ItemDef("aether_sword", "item.aether_sword", "weapon_sword", max_stack=1, atk=54, attack_speed=0.28, attack_range=3.0, color_hex="#C084FC", equip_slot="weapon", weapon_class="sword", crit_chance=0.14, crit_mult=0.25),

    # v0.8.0 Phase 2 신규 도끼 5종
    "bronze_axe": ItemDef("bronze_axe", "item.bronze_axe", "weapon_axe", max_stack=1, atk=22, attack_speed=0.45, attack_range=2.5, tool_power=2.5, color_hex="#CD7F32", equip_slot="weapon", weapon_class="axe"),
    "silver_axe": ItemDef("silver_axe", "item.silver_axe", "weapon_axe", max_stack=1, atk=31, attack_speed=0.43, attack_range=2.6, tool_power=3.4, color_hex="#E2E8F0", equip_slot="weapon", weapon_class="axe", crit_chance=0.06),
    "frost_iron_axe": ItemDef("frost_iron_axe", "item.frost_iron_axe", "weapon_axe", max_stack=1, atk=38, attack_speed=0.44, attack_range=2.65, tool_power=3.9, color_hex="#7DD3FC", equip_slot="weapon", weapon_class="axe", on_hit_effect="chill", on_hit_chance=0.35, on_hit_duration=4.0),
    "obsidian_axe": ItemDef("obsidian_axe", "item.obsidian_axe", "weapon_axe", max_stack=1, atk=48, attack_speed=0.46, attack_range=2.75, tool_power=4.6, color_hex="#581C87", equip_slot="weapon", weapon_class="axe", on_hit_effect="armor_break", on_hit_chance=0.35, on_hit_duration=5.0),
    "aether_axe": ItemDef("aether_axe", "item.aether_axe", "weapon_axe", max_stack=1, atk=56, attack_speed=0.42, attack_range=2.85, tool_power=5.4, color_hex="#C084FC", equip_slot="weapon", weapon_class="axe", crit_chance=0.12, on_hit_effect="armor_break", on_hit_chance=0.45, on_hit_duration=6.0),

    # v0.8.0 Phase 2 신규 대검 7종
    "copper_greatsword": ItemDef("copper_greatsword", "item.copper_greatsword", "weapon_greatsword", max_stack=1, atk=28, attack_speed=0.58, attack_range=3.2, color_hex="#D97742", equip_slot="weapon", weapon_class="greatsword", crit_mult=0.15),
    "bronze_greatsword": ItemDef("bronze_greatsword", "item.bronze_greatsword", "weapon_greatsword", max_stack=1, atk=33, attack_speed=0.58, attack_range=3.25, color_hex="#CD7F32", equip_slot="weapon", weapon_class="greatsword", crit_mult=0.18),
    "iron_greatsword": ItemDef("iron_greatsword", "item.iron_greatsword", "weapon_greatsword", max_stack=1, atk=40, attack_speed=0.56, attack_range=3.3, color_hex="#CBD5E1", equip_slot="weapon", weapon_class="greatsword", on_hit_effect="armor_break", on_hit_chance=0.25, on_hit_duration=5.0),
    "frost_iron_greatsword": ItemDef("frost_iron_greatsword", "item.frost_iron_greatsword", "weapon_greatsword", max_stack=1, atk=48, attack_speed=0.56, attack_range=3.4, color_hex="#7DD3FC", equip_slot="weapon", weapon_class="greatsword", on_hit_effect="chill", on_hit_chance=0.45, on_hit_duration=4.5),
    "obsidian_greatsword": ItemDef("obsidian_greatsword", "item.obsidian_greatsword", "weapon_greatsword", max_stack=1, atk=58, attack_speed=0.58, attack_range=3.5, color_hex="#581C87", equip_slot="weapon", weapon_class="greatsword", on_hit_effect="armor_break", on_hit_chance=0.45, on_hit_duration=6.0),
    "crystal_greatsword": ItemDef("crystal_greatsword", "item.crystal_greatsword", "weapon_greatsword", max_stack=1, atk=56, attack_speed=0.54, attack_range=3.5, color_hex="#38BDF8", equip_slot="weapon", weapon_class="greatsword", crit_chance=0.12, crit_mult=0.25),
    "volcanic_greatsword": ItemDef("volcanic_greatsword", "item.volcanic_greatsword", "weapon_greatsword", max_stack=1, atk=72, attack_speed=0.56, attack_range=3.7, color_hex="#EA580C", equip_slot="weapon", weapon_class="greatsword", crit_chance=0.15, crit_mult=0.35, on_hit_effect="burn", on_hit_chance=0.70, on_hit_duration=5.0),

    # v0.8.0 Phase 2 신규 단검 7종
    "copper_dagger": ItemDef("copper_dagger", "item.copper_dagger", "weapon_dagger", max_stack=1, atk=16, attack_speed=0.20, attack_range=2.1, color_hex="#D97742", equip_slot="weapon", weapon_class="dagger", crit_chance=0.12, on_hit_effect="bleed", on_hit_chance=0.30, on_hit_duration=4.0),
    "bronze_dagger": ItemDef("bronze_dagger", "item.bronze_dagger", "weapon_dagger", max_stack=1, atk=19, attack_speed=0.20, attack_range=2.15, color_hex="#CD7F32", equip_slot="weapon", weapon_class="dagger", crit_chance=0.14, on_hit_effect="bleed", on_hit_chance=0.35, on_hit_duration=4.0),
    "iron_dagger": ItemDef("iron_dagger", "item.iron_dagger", "weapon_dagger", max_stack=1, atk=23, attack_speed=0.19, attack_range=2.2, color_hex="#CBD5E1", equip_slot="weapon", weapon_class="dagger", crit_chance=0.16, on_hit_effect="bleed", on_hit_chance=0.40, on_hit_duration=4.0),
    "silver_dagger": ItemDef("silver_dagger", "item.silver_dagger", "weapon_dagger", max_stack=1, atk=27, attack_speed=0.18, attack_range=2.25, color_hex="#E2E8F0", equip_slot="weapon", weapon_class="dagger", crit_chance=0.20, crit_mult=0.20, on_hit_effect="bleed", on_hit_chance=0.45, on_hit_duration=4.5),
    "frost_iron_dagger": ItemDef("frost_iron_dagger", "item.frost_iron_dagger", "weapon_dagger", max_stack=1, atk=32, attack_speed=0.18, attack_range=2.3, color_hex="#7DD3FC", equip_slot="weapon", weapon_class="dagger", crit_chance=0.22, on_hit_effect="chill", on_hit_chance=0.45, on_hit_duration=4.0),
    "obsidian_dagger": ItemDef("obsidian_dagger", "item.obsidian_dagger", "weapon_dagger", max_stack=1, atk=39, attack_speed=0.18, attack_range=2.35, color_hex="#581C87", equip_slot="weapon", weapon_class="dagger", crit_chance=0.25, crit_mult=0.25, on_hit_effect="poison", on_hit_chance=0.50, on_hit_duration=5.0),
    "aether_dagger": ItemDef("aether_dagger", "item.aether_dagger", "weapon_dagger", max_stack=1, atk=45, attack_speed=0.17, attack_range=2.45, color_hex="#C084FC", equip_slot="weapon", weapon_class="dagger", crit_chance=0.30, crit_mult=0.30, lifesteal=0.06, on_hit_effect="bleed", on_hit_chance=0.60, on_hit_duration=5.0),

    # v0.8.0 Phase 2 신규 활 7종
    "pine_bow": ItemDef("pine_bow", "item.pine_bow", "weapon_bow", max_stack=1, atk=17, attack_speed=0.48, attack_range=15.0, stamina_cost=7.5, color_hex="#854D0E", equip_slot="weapon", weapon_class="bow", crit_chance=0.05),
    "hunter_bow": ItemDef("hunter_bow", "item.hunter_bow", "weapon_bow", max_stack=1, atk=22, attack_speed=0.45, attack_range=16.0, stamina_cost=7.5, color_hex="#92400E", equip_slot="weapon", weapon_class="bow", crit_chance=0.10),
    "silver_bow": ItemDef("silver_bow", "item.silver_bow", "weapon_bow", max_stack=1, atk=28, attack_speed=0.43, attack_range=17.0, stamina_cost=8.0, color_hex="#E2E8F0", equip_slot="weapon", weapon_class="bow", crit_chance=0.14),
    "frost_bow": ItemDef("frost_bow", "item.frost_bow", "weapon_bow", max_stack=1, atk=34, attack_speed=0.44, attack_range=17.5, stamina_cost=8.5, color_hex="#38BDF8", equip_slot="weapon", weapon_class="bow", on_hit_effect="chill", on_hit_chance=0.45, on_hit_duration=4.0),
    "obsidian_bow": ItemDef("obsidian_bow", "item.obsidian_bow", "weapon_bow", max_stack=1, atk=41, attack_speed=0.46, attack_range=18.0, stamina_cost=9.0, color_hex="#581C87", equip_slot="weapon", weapon_class="bow", crit_chance=0.16, on_hit_effect="armor_break", on_hit_chance=0.35, on_hit_duration=5.0),
    "crystal_bow": ItemDef("crystal_bow", "item.crystal_bow", "weapon_bow", max_stack=1, atk=44, attack_speed=0.42, attack_range=19.0, stamina_cost=9.0, color_hex="#22D3EE", equip_slot="weapon", weapon_class="bow", crit_chance=0.20, crit_mult=0.20),
    "aether_bow": ItemDef("aether_bow", "item.aether_bow", "weapon_bow", max_stack=1, atk=52, attack_speed=0.40, attack_range=20.0, stamina_cost=9.5, color_hex="#C084FC", equip_slot="weapon", weapon_class="bow", crit_chance=0.24, crit_mult=0.30),

    # v0.8.0 Phase 2 신규 지팡이 7종
    "amber_staff": ItemDef("amber_staff", "item.amber_staff", "weapon_staff", max_stack=1, atk=21, attack_speed=0.58, attack_range=12.5, stamina_cost=11.0, color_hex="#F59E0B", equip_slot="weapon", weapon_class="staff", on_hit_effect="burn", on_hit_chance=0.30, on_hit_duration=4.0),
    "treant_staff": ItemDef("treant_staff", "item.treant_staff", "weapon_staff", max_stack=1, atk=26, attack_speed=0.56, attack_range=13.0, stamina_cost=12.0, color_hex="#15803D", equip_slot="weapon", weapon_class="staff", on_hit_effect="poison", on_hit_chance=0.40, on_hit_duration=5.0, lifesteal=0.05),
    "frost_staff": ItemDef("frost_staff", "item.frost_staff", "weapon_staff", max_stack=1, atk=34, attack_speed=0.56, attack_range=13.5, stamina_cost=13.0, color_hex="#38BDF8", equip_slot="weapon", weapon_class="staff", on_hit_effect="freeze", on_hit_chance=0.28, on_hit_duration=1.5),
    "rune_staff": ItemDef("rune_staff", "item.rune_staff", "weapon_staff", max_stack=1, atk=40, attack_speed=0.54, attack_range=14.0, stamina_cost=13.5, color_hex="#60A5FA", equip_slot="weapon", weapon_class="staff", crit_chance=0.14, on_hit_effect="armor_break", on_hit_chance=0.40, on_hit_duration=6.0),
    "shadow_staff": ItemDef("shadow_staff", "item.shadow_staff", "weapon_staff", max_stack=1, atk=45, attack_speed=0.52, attack_range=14.5, stamina_cost=14.0, color_hex="#4C1D95", equip_slot="weapon", weapon_class="staff", lifesteal=0.08, on_hit_effect="bleed", on_hit_chance=0.45, on_hit_duration=4.5),
    "aether_staff": ItemDef("aether_staff", "item.aether_staff", "weapon_staff", max_stack=1, atk=54, attack_speed=0.50, attack_range=15.5, stamina_cost=15.0, color_hex="#C084FC", equip_slot="weapon", weapon_class="staff", crit_chance=0.18, crit_mult=0.25, on_hit_effect="stun", on_hit_chance=0.22, on_hit_duration=1.2),
    "frostwyrm_staff": ItemDef("frostwyrm_staff", "item.frostwyrm_staff", "weapon_staff", max_stack=1, atk=62, attack_speed=0.50, attack_range=16.5, stamina_cost=15.0, color_hex="#0EA5E9", equip_slot="weapon", weapon_class="staff", crit_chance=0.20, crit_mult=0.30, on_hit_effect="freeze", on_hit_chance=0.45, on_hit_duration=1.5),

    # v0.8.0 Phase 2 레어보스 신화 무기 2종
    "reaper_scythe": ItemDef("reaper_scythe", "item.reaper_scythe", "weapon_greatsword", max_stack=1, atk=66, attack_speed=0.46, attack_range=3.6, color_hex="#991B1B", equip_slot="weapon", weapon_class="greatsword", crit_chance=0.22, crit_mult=0.35, lifesteal=0.14, on_hit_effect="bleed", on_hit_chance=0.75, on_hit_duration=5.0),
    "architect_aether_blade": ItemDef("architect_aether_blade", "item.architect_aether_blade", "weapon_sword", max_stack=1, atk=70, attack_speed=0.26, attack_range=3.3, color_hex="#A855F7", equip_slot="weapon", weapon_class="sword", crit_chance=0.26, crit_mult=0.40, lifesteal=0.08, on_hit_effect="armor_break", on_hit_chance=0.65, on_hit_duration=6.0),

    # v0.8.0 Phase 2 보조장비 (offhand 슬롯, 15종)
    "wood_shield": ItemDef("wood_shield", "item.wood_shield", "offhand", max_stack=1, defense=4, max_hp_bonus=10.0, color_hex="#A47148", equip_slot="offhand"),
    "bronze_shield": ItemDef("bronze_shield", "item.bronze_shield", "offhand", max_stack=1, defense=7, max_hp_bonus=20.0, thorns=0.05, color_hex="#CD7F32", equip_slot="offhand"),
    "iron_shield": ItemDef("iron_shield", "item.iron_shield", "offhand", max_stack=1, defense=11, max_hp_bonus=30.0, thorns=0.08, color_hex="#CBD5E1", equip_slot="offhand"),
    "frost_iron_shield": ItemDef("frost_iron_shield", "item.frost_iron_shield", "offhand", max_stack=1, defense=15, max_hp_bonus=40.0, thorns=0.12, color_hex="#7DD3FC", equip_slot="offhand"),
    "obsidian_shield": ItemDef("obsidian_shield", "item.obsidian_shield", "offhand", max_stack=1, defense=20, max_hp_bonus=55.0, thorns=0.18, color_hex="#581C87", equip_slot="offhand"),
    "aether_shield": ItemDef("aether_shield", "item.aether_shield", "offhand", max_stack=1, defense=24, max_hp_bonus=70.0, thorns=0.22, color_hex="#C084FC", equip_slot="offhand"),
    "leather_quiver": ItemDef("leather_quiver", "item.leather_quiver", "offhand", max_stack=1, atk=3, crit_chance=0.04, move_speed_mult=0.04, color_hex="#92400E", equip_slot="offhand"),
    "hunter_quiver": ItemDef("hunter_quiver", "item.hunter_quiver", "offhand", max_stack=1, atk=6, crit_chance=0.08, move_speed_mult=0.06, color_hex="#78350F", equip_slot="offhand"),
    "frost_quiver": ItemDef("frost_quiver", "item.frost_quiver", "offhand", max_stack=1, atk=9, crit_chance=0.11, max_stamina_bonus=20.0, color_hex="#38BDF8", equip_slot="offhand"),
    "void_quiver": ItemDef("void_quiver", "item.void_quiver", "offhand", max_stack=1, atk=14, crit_chance=0.15, crit_mult=0.20, move_speed_mult=0.08, color_hex="#6D28D9", equip_slot="offhand"),
    "amber_grimoire": ItemDef("amber_grimoire", "item.amber_grimoire", "offhand", max_stack=1, atk=5, max_stamina_bonus=20.0, color_hex="#F59E0B", equip_slot="offhand"),
    "rune_grimoire": ItemDef("rune_grimoire", "item.rune_grimoire", "offhand", max_stack=1, atk=9, max_stamina_bonus=35.0, crit_chance=0.06, color_hex="#60A5FA", equip_slot="offhand"),
    "crystal_grimoire": ItemDef("crystal_grimoire", "item.crystal_grimoire", "offhand", max_stack=1, atk=13, max_stamina_bonus=45.0, crit_chance=0.10, color_hex="#22D3EE", equip_slot="offhand"),
    "aether_grimoire": ItemDef("aether_grimoire", "item.aether_grimoire", "offhand", max_stack=1, atk=18, max_stamina_bonus=60.0, crit_chance=0.14, crit_mult=0.20, color_hex="#C084FC", equip_slot="offhand"),
    "vampire_cloak": ItemDef("vampire_cloak", "item.vampire_cloak", "offhand", max_stack=1, defense=12, lifesteal=0.12, move_speed_mult=0.10, max_hp_bonus=35.0, color_hex="#991B1B", equip_slot="offhand"),

    # v0.8.0 Phase 2 상위 도구 (6종)
    "bronze_pickaxe": ItemDef("bronze_pickaxe", "item.bronze_pickaxe", "tool_pickaxe", max_stack=1, atk=9, tool_power=3.0, attack_range=6.0, color_hex="#CD7F32", equip_slot="tool", harvest_yield_bonus=0.05),
    "silver_pickaxe": ItemDef("silver_pickaxe", "item.silver_pickaxe", "tool_pickaxe", max_stack=1, atk=11, tool_power=3.6, attack_range=6.0, color_hex="#E2E8F0", equip_slot="tool", harvest_yield_bonus=0.10),
    "frost_iron_pickaxe": ItemDef("frost_iron_pickaxe", "item.frost_iron_pickaxe", "tool_pickaxe", max_stack=1, atk=13, tool_power=4.2, attack_range=6.0, color_hex="#7DD3FC", equip_slot="tool", harvest_yield_bonus=0.15),
    "obsidian_pickaxe": ItemDef("obsidian_pickaxe", "item.obsidian_pickaxe", "tool_pickaxe", max_stack=1, atk=16, tool_power=4.9, attack_range=6.0, color_hex="#581C87", equip_slot="tool", harvest_yield_bonus=0.20),
    "aether_pickaxe": ItemDef("aether_pickaxe", "item.aether_pickaxe", "tool_pickaxe", max_stack=1, atk=20, tool_power=5.8, attack_range=6.5, color_hex="#C084FC", equip_slot="tool", harvest_yield_bonus=0.30),
    "crystal_fishing_rod": ItemDef("crystal_fishing_rod", "item.crystal_fishing_rod", "tool_fishing", max_stack=1, atk=4, attack_range=7.5, color_hex="#38E0F0", harvest_yield_bonus=0.25),

    # v0.8.0 Phase 2 10종 3피스 방어구 세트 신규 부위 (head/body/boots, 26종) + 레어보스 왕관 (1종)
    "leather_helm": ItemDef("leather_helm", "item.leather_helm", "armor", max_stack=1, defense=4, max_stamina_bonus=8.0, color_hex="#92400E", equip_slot="head", set_id="leather"),
    "leather_boots": ItemDef("leather_boots", "item.leather_boots", "armor", max_stack=1, defense=4, move_speed_mult=0.05, color_hex="#78350F", equip_slot="boots", set_id="leather"),
    "copper_helm": ItemDef("copper_helm", "item.copper_helm", "armor", max_stack=1, defense=7, max_hp_bonus=10.0, color_hex="#C86D3B", equip_slot="head", set_id="copper"),
    "copper_boots": ItemDef("copper_boots", "item.copper_boots", "armor", max_stack=1, defense=6, harvest_yield_bonus=0.05, color_hex="#B45309", equip_slot="boots", set_id="copper"),
    "bronze_helm": ItemDef("bronze_helm", "item.bronze_helm", "armor", max_stack=1, defense=9, max_hp_bonus=14.0, color_hex="#CD7F32", equip_slot="head", set_id="bronze"),
    "bronze_armor": ItemDef("bronze_armor", "item.bronze_armor", "armor", max_stack=1, defense=20, max_hp_bonus=20.0, color_hex="#B45309", equip_slot="body", set_id="bronze"),
    "bronze_boots": ItemDef("bronze_boots", "item.bronze_boots", "armor", max_stack=1, defense=8, move_speed_mult=0.04, color_hex="#A16207", equip_slot="boots", set_id="bronze"),
    "hunter_hood": ItemDef("hunter_hood", "item.hunter_hood", "armor", max_stack=1, defense=8, crit_chance=0.05, color_hex="#3F6212", equip_slot="head", set_id="hunter"),
    "hunter_tunic": ItemDef("hunter_tunic", "item.hunter_tunic", "armor", max_stack=1, defense=18, max_stamina_bonus=18.0, crit_chance=0.04, color_hex="#365314", equip_slot="body", set_id="hunter"),
    "hunter_boots": ItemDef("hunter_boots", "item.hunter_boots", "armor", max_stack=1, defense=7, move_speed_mult=0.10, color_hex="#4D7C0F", equip_slot="boots", set_id="hunter"),
    "iron_helm": ItemDef("iron_helm", "item.iron_helm", "armor", max_stack=1, defense=11, max_hp_bonus=18.0, color_hex="#9CA3AF", equip_slot="head", set_id="iron"),
    "iron_boots": ItemDef("iron_boots", "item.iron_boots", "armor", max_stack=1, defense=10, move_speed_mult=0.03, color_hex="#6B7280", equip_slot="boots", set_id="iron"),
    "silver_helm": ItemDef("silver_helm", "item.silver_helm", "armor", max_stack=1, defense=12, crit_chance=0.05, color_hex="#E2E8F0", equip_slot="head", set_id="silver"),
    "silver_armor": ItemDef("silver_armor", "item.silver_armor", "armor", max_stack=1, defense=27, max_hp_bonus=25.0, crit_chance=0.04, color_hex="#CBD5E1", equip_slot="body", set_id="silver"),
    "silver_boots": ItemDef("silver_boots", "item.silver_boots", "armor", max_stack=1, defense=11, move_speed_mult=0.08, color_hex="#94A3B8", equip_slot="boots", set_id="silver"),
    "frost_beast_hood": ItemDef("frost_beast_hood", "item.frost_beast_hood", "armor", max_stack=1, defense=14, max_hp_bonus=22.0, color_hex="#7DD3FC", equip_slot="head", set_id="frost_beast"),
    "frost_beast_coat": ItemDef("frost_beast_coat", "item.frost_beast_coat", "armor", max_stack=1, defense=31, max_hp_bonus=32.0, thorns=0.06, color_hex="#38BDF8", equip_slot="body", set_id="frost_beast"),
    "frost_beast_boots": ItemDef("frost_beast_boots", "item.frost_beast_boots", "armor", max_stack=1, defense=13, move_speed_mult=0.09, color_hex="#0EA5E9", equip_slot="boots", set_id="frost_beast"),
    "obsidian_helm": ItemDef("obsidian_helm", "item.obsidian_helm", "armor", max_stack=1, defense=17, max_hp_bonus=30.0, thorns=0.05, color_hex="#581C87", equip_slot="head", set_id="obsidian"),
    "obsidian_armor": ItemDef("obsidian_armor", "item.obsidian_armor", "armor", max_stack=1, defense=40, max_hp_bonus=45.0, thorns=0.08, color_hex="#4C1D95", equip_slot="body", set_id="obsidian"),
    "obsidian_boots": ItemDef("obsidian_boots", "item.obsidian_boots", "armor", max_stack=1, defense=16, max_hp_bonus=20.0, color_hex="#3B0764", equip_slot="boots", set_id="obsidian"),
    "crystal_helm": ItemDef("crystal_helm", "item.crystal_helm", "armor", max_stack=1, defense=16, crit_chance=0.06, max_stamina_bonus=20.0, color_hex="#60A5FA", equip_slot="head", set_id="crystal"),
    "crystal_boots": ItemDef("crystal_boots", "item.crystal_boots", "armor", max_stack=1, defense=15, move_speed_mult=0.10, color_hex="#38BDF8", equip_slot="boots", set_id="crystal"),
    "aether_helm": ItemDef("aether_helm", "item.aether_helm", "armor", max_stack=1, defense=20, crit_chance=0.08, max_hp_bonus=35.0, color_hex="#C084FC", equip_slot="head", set_id="aether"),
    "aether_armor": ItemDef("aether_armor", "item.aether_armor", "armor", max_stack=1, defense=46, max_hp_bonus=60.0, max_stamina_bonus=30.0, color_hex="#A855F7", equip_slot="body", set_id="aether"),
    "aether_boots": ItemDef("aether_boots", "item.aether_boots", "armor", max_stack=1, defense=19, move_speed_mult=0.14, crit_chance=0.05, color_hex="#9333EA", equip_slot="boots", set_id="aether"),
    "golden_crown": ItemDef("golden_crown", "item.golden_crown", "armor", max_stack=1, defense=18, crit_chance=0.12, max_hp_bonus=40.0, harvest_yield_bonus=0.25, color_hex="#FACC15", equip_slot="head"),

    # v0.8.0 Phase 2 장신구 (accessory 슬롯, 13종)
    "copper_ring": ItemDef("copper_ring", "item.copper_ring", "accessory", max_stack=1, atk=2, defense=2, color_hex="#D97742", equip_slot="accessory"),
    "amber_amulet": ItemDef("amber_amulet", "item.amber_amulet", "accessory", max_stack=1, max_hp_bonus=25.0, harvest_yield_bonus=0.10, color_hex="#F59E0B", equip_slot="accessory"),
    "silver_ring": ItemDef("silver_ring", "item.silver_ring", "accessory", max_stack=1, atk=4, crit_chance=0.07, color_hex="#E2E8F0", equip_slot="accessory"),
    "venom_ward_charm": ItemDef("venom_ward_charm", "item.venom_ward_charm", "accessory", max_stack=1, defense=5, max_hp_bonus=25.0, thorns=0.06, color_hex="#16A34A", equip_slot="accessory"),
    "frost_ward_amulet": ItemDef("frost_ward_amulet", "item.frost_ward_amulet", "accessory", max_stack=1, defense=7, max_hp_bonus=35.0, move_speed_mult=0.05, color_hex="#38BDF8", equip_slot="accessory"),
    "flame_ward_amulet": ItemDef("flame_ward_amulet", "item.flame_ward_amulet", "accessory", max_stack=1, defense=8, atk=4, thorns=0.10, color_hex="#EA580C", equip_slot="accessory"),
    "swift_feather_charm": ItemDef("swift_feather_charm", "item.swift_feather_charm", "accessory", max_stack=1, move_speed_mult=0.14, max_stamina_bonus=25.0, color_hex="#BAE6FD", equip_slot="accessory"),
    "bloodfang_pendant": ItemDef("bloodfang_pendant", "item.bloodfang_pendant", "accessory", max_stack=1, atk=6, lifesteal=0.09, crit_chance=0.06, color_hex="#DC2626", equip_slot="accessory"),
    "warlord_signet": ItemDef("warlord_signet", "item.warlord_signet", "accessory", max_stack=1, atk=7, defense=6, max_hp_bonus=30.0, color_hex="#B45309", equip_slot="accessory"),
    "ancient_gold_ring": ItemDef("ancient_gold_ring", "item.ancient_gold_ring", "accessory", max_stack=1, atk=6, crit_chance=0.09, harvest_yield_bonus=0.18, color_hex="#FACC15", equip_slot="accessory"),
    "aether_focus_amulet": ItemDef("aether_focus_amulet", "item.aether_focus_amulet", "accessory", max_stack=1, atk=10, crit_chance=0.12, crit_mult=0.20, max_stamina_bonus=40.0, color_hex="#C084FC", equip_slot="accessory"),
    "lucky_ring": ItemDef("lucky_ring", "item.lucky_ring", "accessory", max_stack=1, crit_chance=0.16, crit_mult=0.25, harvest_yield_bonus=0.30, move_speed_mult=0.08, color_hex="#FDE047", equip_slot="accessory"),
    "void_aegis_ring": ItemDef("void_aegis_ring", "item.void_aegis_ring", "accessory", max_stack=1, defense=14, max_hp_bonus=65.0, lifesteal=0.08, thorns=0.15, color_hex="#7C3AED", equip_slot="accessory"),
}
