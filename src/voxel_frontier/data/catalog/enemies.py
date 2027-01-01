"""몬스터·보스 정의(40종: 일반 24 + 중간보스 8 + 레어보스 5 + 메인보스 3) 및 물리 특성 카탈로그.

Spec: docs/design/v0.8.0_expansion_spec.md §2.1, §3.3, §4
Invariant: 기존 8종 몬스터의 전투 수치(체력·공격·방어·속도·어그로·드랍)는 100% 보존하며
ursina / panda3d / numpy 를 import 하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass

from voxel_frontier.core.types import BiomeId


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
    aggro_range: float = 14.0
    attack_range: float = 1.65
    attack_cooldown: float = 1.25
    is_ranged: bool = False
    is_boss: bool = False
    drops: tuple[tuple[str, int, float], ...] = ()
    body_color: str = "#4ADE80"
    size: tuple[float, float, float] = (0.9, 0.9, 0.9)
    phase: int = 1
    # 등급·리쉬·원거리 디스폰·부하 편대 확장 필드
    tier: str = "regular"
    leash_radius: float = 28.0
    chase_drop_range: float = 34.0
    despawn_radius: float = 64.0
    escort_squad: tuple[tuple[str, int], ...] = ()
    # 골드·상태이상·소환 미끼·시간대·고유 패턴 확장 필드
    gold_min: int = 0
    gold_max: int = 0
    on_hit_status: str | None = None
    on_hit_status_chance: float = 0.0
    on_hit_status_duration: float = 0.0
    lure_item_id: str | None = None
    night_only: bool = False
    day_only: bool = False
    special_pattern: str = ""


ENEMIES: dict[str, EnemyDef] = {
    # =====================================================================
    # A. 일반 몬스터 24종 (바이옴별 6종, tier="regular")
    # =====================================================================
    # --- 초원·강 (MEADOW_RIVER, 6종) ---
    "slime": EnemyDef(
        "slime", "enemy.slime", BiomeId.MEADOW_RIVER,
        max_hp=32, atk=7, defense=2, move_speed=2.8, xp_reward=18,
        aggro_range=12.0,
        drops=(("slime_gel", 1, 0.90), ("berry", 1, 0.30)),
        body_color="#4ADE80", size=(0.85, 0.68, 0.85),
        gold_min=2, gold_max=5,
    ),
    "toxic_slime": EnemyDef(
        "toxic_slime", "enemy.toxic_slime", BiomeId.MEADOW_RIVER,
        max_hp=42, atk=9, defense=3, move_speed=2.7, xp_reward=24,
        aggro_range=13.0,
        drops=(("toxic_mucus", 1, 0.85), ("slime_gel", 1, 0.55)),
        body_color="#84CC16", size=(0.90, 0.72, 0.90),
        gold_min=4, gold_max=9,
        on_hit_status="poison", on_hit_status_chance=0.45, on_hit_status_duration=4.0,
        special_pattern="toxic_puddle",
    ),
    "wild_boar": EnemyDef(
        "wild_boar", "enemy.wild_boar", BiomeId.MEADOW_RIVER,
        max_hp=58, atk=12, defense=5, move_speed=4.6, xp_reward=30,
        aggro_range=14.0, attack_range=1.8, attack_cooldown=1.35,
        drops=(("boar_tusk", 1, 0.80), ("raw_meat", 2, 0.85)),
        body_color="#92400E", size=(0.95, 0.88, 1.30),
        gold_min=5, gold_max=11,
        special_pattern="charge_rush",
    ),
    "meadow_archer": EnemyDef(
        "meadow_archer", "enemy.meadow_archer", BiomeId.MEADOW_RIVER,
        max_hp=38, atk=10, defense=3, move_speed=3.6, xp_reward=26,
        aggro_range=15.0, attack_range=11.0, attack_cooldown=1.65, is_ranged=True,
        drops=(("goblin_cloth", 1, 0.65), ("fiber", 2, 0.60)),
        body_color="#16A34A", size=(0.75, 1.35, 0.75),
        gold_min=6, gold_max=14,
        special_pattern="ranged_shot",
    ),
    "bandit_scout": EnemyDef(
        "bandit_scout", "enemy.bandit_scout", BiomeId.MEADOW_RIVER,
        max_hp=46, atk=13, defense=4, move_speed=5.2, xp_reward=32,
        aggro_range=14.5, attack_range=1.7, attack_cooldown=0.95,
        drops=(("goblin_cloth", 1, 0.70), ("copper_ore", 1, 0.40), ("tin_ore", 1, 0.35)),
        body_color="#B45309", size=(0.78, 1.38, 0.78),
        gold_min=14, gold_max=28,
        on_hit_status="bleed", on_hit_status_chance=0.25, on_hit_status_duration=3.5,
    ),
    "night_bat": EnemyDef(
        "night_bat", "enemy.night_bat", BiomeId.MEADOW_RIVER,
        max_hp=34, atk=11, defense=2, move_speed=5.0, xp_reward=28,
        aggro_range=15.0, attack_range=1.6, attack_cooldown=1.05,
        drops=(("bat_wing", 1, 0.85),),
        body_color="#4C1D95", size=(0.72, 0.65, 0.72),
        gold_min=5, gold_max=12,
        night_only=True,
        special_pattern="vampire_bite",
    ),
    # --- 숲 (FOREST, 6종) ---
    "goblin": EnemyDef(
        "goblin", "enemy.goblin", BiomeId.FOREST,
        max_hp=48, atk=11, defense=5, move_speed=4.2, xp_reward=28,
        aggro_range=12.0,
        drops=(("wood_log", 1, 0.50), ("copper_ore", 1, 0.30), ("coal", 1, 0.35)),
        body_color="#65A30D", size=(0.75, 1.25, 0.75),
        gold_min=5, gold_max=10,
    ),
    "wolf": EnemyDef(
        "wolf", "enemy.wolf", BiomeId.FOREST,
        max_hp=42, atk=13, defense=4, move_speed=5.4, xp_reward=32,
        aggro_range=12.0,
        drops=(("raw_meat", 1, 0.85), ("fiber", 1, 0.50)),
        body_color="#64748B", size=(0.75, 0.82, 1.25),
        gold_min=4, gold_max=9,
    ),
    "goblin_archer": EnemyDef(
        "goblin_archer", "enemy.goblin_archer", BiomeId.FOREST,
        max_hp=46, atk=12, defense=4, move_speed=3.9, xp_reward=34,
        aggro_range=15.5, attack_range=11.5, attack_cooldown=1.60, is_ranged=True,
        drops=(("goblin_cloth", 1, 0.80), ("toxic_mucus", 1, 0.35)),
        body_color="#4D7C0F", size=(0.74, 1.22, 0.74),
        gold_min=8, gold_max=16,
        on_hit_status="poison", on_hit_status_chance=0.35, on_hit_status_duration=4.0,
        special_pattern="poison_arrow",
    ),
    "goblin_shaman": EnemyDef(
        "goblin_shaman", "enemy.goblin_shaman", BiomeId.FOREST,
        max_hp=54, atk=14, defense=5, move_speed=3.5, xp_reward=40,
        aggro_range=16.0, attack_range=11.0, attack_cooldown=1.80, is_ranged=True,
        drops=(("goblin_cloth", 1, 0.80), ("amber_ore", 1, 0.35), ("coal", 1, 0.45)),
        body_color="#7E22CE", size=(0.78, 1.30, 0.78),
        gold_min=10, gold_max=20,
        on_hit_status="armor_break", on_hit_status_chance=0.30, on_hit_status_duration=5.0,
        special_pattern="ally_heal_curse",
    ),
    "venom_spider": EnemyDef(
        "venom_spider", "enemy.venom_spider", BiomeId.FOREST,
        max_hp=52, atk=14, defense=5, move_speed=5.1, xp_reward=36,
        aggro_range=14.0, attack_range=1.7, attack_cooldown=1.05,
        drops=(("spider_silk", 1, 0.85), ("toxic_mucus", 1, 0.50)),
        body_color="#3F3F46", size=(1.05, 0.65, 1.05),
        gold_min=7, gold_max=14,
        on_hit_status="poison", on_hit_status_chance=0.50, on_hit_status_duration=4.5,
    ),
    "forest_treant": EnemyDef(
        "forest_treant", "enemy.forest_treant", BiomeId.FOREST,
        max_hp=115, atk=19, defense=11, move_speed=2.4, xp_reward=54,
        aggro_range=13.5, attack_range=2.2, attack_cooldown=1.75,
        drops=(("treant_bark", 1, 0.85), ("wood_log", 2, 0.75), ("amber_ore", 1, 0.30), ("tin_ore", 1, 0.35)),
        body_color="#365314", size=(1.25, 2.05, 1.25),
        gold_min=10, gold_max=18,
        special_pattern="heavy_slam",
    ),
    # --- 설산·바위 (ROCK_SNOW_MOUNTAIN, 6종) ---
    "rock_golem": EnemyDef(
        "rock_golem", "enemy.rock_golem", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=95, atk=18, defense=14, move_speed=2.5, xp_reward=55,
        aggro_range=12.0, attack_range=2.1, attack_cooldown=1.65,
        drops=(("cobblestone", 3, 1.0), ("iron_ore", 1, 0.55)),
        body_color="#94A3B8", size=(1.25, 1.85, 1.25),
        gold_min=10, gold_max=18,
    ),
    "frost_wolf": EnemyDef(
        "frost_wolf", "enemy.frost_wolf", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=74, atk=19, defense=8, move_speed=5.6, xp_reward=52,
        aggro_range=14.5, attack_range=1.7, attack_cooldown=1.05,
        drops=(("frost_pelt", 1, 0.85), ("wolf_pelt", 1, 0.55), ("raw_meat", 1, 0.65)),
        body_color="#7DD3FC", size=(0.82, 0.88, 1.32),
        gold_min=10, gold_max=18,
        on_hit_status="chill", on_hit_status_chance=0.45, on_hit_status_duration=3.5,
    ),
    "snow_yeti": EnemyDef(
        "snow_yeti", "enemy.snow_yeti", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=135, atk=23, defense=13, move_speed=3.1, xp_reward=68,
        aggro_range=14.0, attack_range=2.3, attack_cooldown=1.60,
        drops=(("yeti_fur", 1, 0.85), ("frost_pelt", 1, 0.45), ("iron_ore", 1, 0.40), ("silver_ore", 1, 0.35)),
        body_color="#E2E8F0", size=(1.35, 2.10, 1.35),
        gold_min=14, gold_max=24,
        on_hit_status="chill", on_hit_status_chance=0.35, on_hit_status_duration=4.0,
        special_pattern="ground_smash",
    ),
    "frost_wisp": EnemyDef(
        "frost_wisp", "enemy.frost_wisp", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=68, atk=16, defense=7, move_speed=4.2, xp_reward=54,
        aggro_range=15.0, attack_range=11.0, attack_cooldown=1.70, is_ranged=True,
        drops=(("frost_pelt", 1, 0.55), ("crystal_shard", 1, 0.45)),
        body_color="#38BDF8", size=(0.80, 1.20, 0.80),
        gold_min=10, gold_max=19,
        on_hit_status="chill", on_hit_status_chance=0.55, on_hit_status_duration=4.0,
    ),
    "iron_crossbowman": EnemyDef(
        "iron_crossbowman", "enemy.iron_crossbowman", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=84, atk=21, defense=11, move_speed=3.4, xp_reward=60,
        aggro_range=16.0, attack_range=12.5, attack_cooldown=1.75, is_ranged=True,
        drops=(("iron_ore", 1, 0.70), ("silver_ore", 1, 0.40), ("coal", 2, 0.55), ("goblin_cloth", 1, 0.45)),
        body_color="#64748B", size=(0.82, 1.45, 0.82),
        gold_min=14, gold_max=26,
        on_hit_status="armor_break", on_hit_status_chance=0.25, on_hit_status_duration=4.0,
        special_pattern="piercing_bolt",
    ),
    "magma_slime": EnemyDef(
        "magma_slime", "enemy.magma_slime", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=92, atk=20, defense=10, move_speed=3.0, xp_reward=62,
        aggro_range=14.0, attack_range=1.8, attack_cooldown=1.35,
        drops=(("magma_shard", 1, 0.85), ("obsidian_ore", 1, 0.35), ("slime_gel", 1, 0.50)),
        body_color="#EA580C", size=(1.02, 0.82, 1.02),
        gold_min=12, gold_max=22,
        on_hit_status="burn", on_hit_status_chance=0.50, on_hit_status_duration=4.5,
        special_pattern="magma_burst",
    ),
    # --- 고대 수정 (ANCIENT_CRYSTAL, 6종) ---
    "crystal_wisp": EnemyDef(
        "crystal_wisp", "enemy.crystal_wisp", BiomeId.ANCIENT_CRYSTAL,
        max_hp=62, atk=15, defense=8, move_speed=4.0, xp_reward=48,
        aggro_range=12.0, attack_range=10.5, attack_cooldown=1.75, is_ranged=True,
        drops=(("crystal_shard", 1, 0.90),),
        body_color="#38E0F0", size=(0.82, 1.25, 0.82),
        gold_min=12, gold_max=20,
    ),
    "crystal_knight": EnemyDef(
        "crystal_knight", "enemy.crystal_knight", BiomeId.ANCIENT_CRYSTAL,
        max_hp=140, atk=25, defense=17, move_speed=3.8, xp_reward=78,
        aggro_range=15.0, attack_range=2.1, attack_cooldown=1.35,
        drops=(("crystal_shard", 2, 0.85), ("prism_shard", 1, 0.60), ("aether_ore", 1, 0.30)),
        body_color="#6366F1", size=(1.05, 1.75, 1.05),
        gold_min=18, gold_max=32,
        special_pattern="shield_charge",
    ),
    "void_stalker": EnemyDef(
        "void_stalker", "enemy.void_stalker", BiomeId.ANCIENT_CRYSTAL,
        max_hp=110, atk=28, defense=11, move_speed=5.4, xp_reward=82,
        aggro_range=16.0, attack_range=1.9, attack_cooldown=1.05,
        drops=(("void_essence", 1, 0.85), ("shadow_cloth", 1, 0.50)),
        body_color="#581C87", size=(0.88, 1.60, 0.88),
        gold_min=18, gold_max=34,
        on_hit_status="bleed", on_hit_status_chance=0.35, on_hit_status_duration=4.0,
        special_pattern="blink_strike",
    ),
    "prism_drone": EnemyDef(
        "prism_drone", "enemy.prism_drone", BiomeId.ANCIENT_CRYSTAL,
        max_hp=96, atk=22, defense=12, move_speed=4.4, xp_reward=76,
        aggro_range=16.5, attack_range=12.5, attack_cooldown=1.60, is_ranged=True,
        drops=(("prism_shard", 1, 0.85), ("crystal_shard", 1, 0.70), ("rune_stone_ore", 1, 0.35)),
        body_color="#22D3EE", size=(0.90, 1.10, 0.90),
        gold_min=16, gold_max=30,
        special_pattern="triple_burst",
    ),
    "rune_golem": EnemyDef(
        "rune_golem", "enemy.rune_golem", BiomeId.ANCIENT_CRYSTAL,
        max_hp=175, atk=27, defense=20, move_speed=2.6, xp_reward=90,
        aggro_range=14.0, attack_range=2.4, attack_cooldown=1.70,
        drops=(("rune_dust", 1, 0.85), ("rune_fragment", 1, 0.55), ("rune_stone_ore", 1, 0.55), ("cobblestone", 3, 0.80)),
        body_color="#3B82F6", size=(1.40, 2.15, 1.40),
        gold_min=20, gold_max=36,
        on_hit_status="stun", on_hit_status_chance=0.20, on_hit_status_duration=1.0,
        special_pattern="rune_shockwave",
    ),
    "shadow_wraith": EnemyDef(
        "shadow_wraith", "enemy.shadow_wraith", BiomeId.ANCIENT_CRYSTAL,
        max_hp=118, atk=26, defense=12, move_speed=4.7, xp_reward=84,
        aggro_range=16.0, attack_range=2.0, attack_cooldown=1.15,
        drops=(("shadow_cloth", 1, 0.85), ("void_essence", 1, 0.50)),
        body_color="#312E81", size=(0.88, 1.68, 0.88),
        gold_min=18, gold_max=34,
        on_hit_status="bleed", on_hit_status_chance=0.50, on_hit_status_duration=4.5,
        night_only=True,
        special_pattern="soul_slash",
    ),
    # =====================================================================
    # B. 중간보스 8종 (tier="mid_boss", is_boss=True, 전용 부하 편대 동반)
    # =====================================================================
    "goblin_warlord": EnemyDef(
        "goblin_warlord", "enemy.goblin_warlord", BiomeId.FOREST,
        max_hp=360, atk=19, defense=8, move_speed=3.9, xp_reward=180,
        aggro_range=22.0, attack_range=2.3, attack_cooldown=1.30, is_boss=True, phase=2,
        drops=(
            ("warlord_seal", 1, 1.0),
            ("tome_shield_bash", 1, 0.45),
            ("goblin_cloth", 3, 1.0),
            ("iron_ore", 3, 0.80),
        ),
        body_color="#4D7C0F", size=(1.45, 2.20, 1.45),
        tier="mid_boss", leash_radius=44.0, chase_drop_range=52.0, despawn_radius=96.0,
        escort_squad=(("goblin", 2), ("goblin_archer", 2), ("goblin_shaman", 1)),
        gold_min=80, gold_max=140,
        special_pattern="warlord_charge_warcry",
    ),
    "alpha_bloodwolf": EnemyDef(
        "alpha_bloodwolf", "enemy.alpha_bloodwolf", BiomeId.FOREST,
        max_hp=320, atk=22, defense=6, move_speed=5.5, xp_reward=175,
        aggro_range=24.0, attack_range=2.0, attack_cooldown=1.05, is_boss=True, phase=2,
        drops=(
            ("bloodwolf_fang", 1, 1.0),
            ("tome_berserk_roar", 1, 0.45),
            ("wolf_pelt", 3, 1.0),
            ("raw_meat", 4, 1.0),
        ),
        body_color="#991B1B", size=(1.30, 1.45, 2.00),
        tier="mid_boss", leash_radius=44.0, chase_drop_range=52.0, despawn_radius=96.0,
        escort_squad=(("wolf", 3), ("night_bat", 2)),
        gold_min=75, gold_max=130,
        on_hit_status="bleed", on_hit_status_chance=0.60, on_hit_status_duration=4.5,
        special_pattern="triple_leap_pack_howl",
    ),
    "broodmother_arachne": EnemyDef(
        "broodmother_arachne", "enemy.broodmother_arachne", BiomeId.MEADOW_RIVER,
        max_hp=340, atk=18, defense=7, move_speed=4.4, xp_reward=170,
        aggro_range=22.0, attack_range=9.5, attack_cooldown=1.45, is_ranged=True, is_boss=True, phase=2,
        drops=(
            ("arachne_gland", 1, 1.0),
            ("tome_venom_rain", 1, 0.45),
            ("spider_silk", 4, 1.0),
            ("toxic_mucus", 3, 1.0),
        ),
        body_color="#4C1D95", size=(1.85, 1.25, 1.85),
        tier="mid_boss", leash_radius=44.0, chase_drop_range=52.0, despawn_radius=96.0,
        escort_squad=(("venom_spider", 3), ("toxic_slime", 2)),
        gold_min=70, gold_max=120,
        on_hit_status="poison", on_hit_status_chance=0.65, on_hit_status_duration=5.0,
        special_pattern="venom_trishot_web",
    ),
    "elder_treant_warden": EnemyDef(
        "elder_treant_warden", "enemy.elder_treant_warden", BiomeId.FOREST,
        max_hp=460, atk=21, defense=12, move_speed=2.8, xp_reward=210,
        aggro_range=22.0, attack_range=2.6, attack_cooldown=1.55, is_boss=True, phase=2,
        drops=(
            ("elder_heartwood", 1, 1.0),
            ("tome_grappling_hook", 1, 0.45),
            ("treant_bark", 4, 1.0),
            ("amber_ore", 3, 0.85),
        ),
        body_color="#14532D", size=(1.90, 2.85, 1.90),
        tier="mid_boss", leash_radius=44.0, chase_drop_range=52.0, despawn_radius=96.0,
        escort_squad=(("forest_treant", 2), ("goblin_shaman", 1), ("toxic_slime", 2)),
        gold_min=90, gold_max=150,
        special_pattern="root_shockwave_regen",
    ),
    "frost_tyrant_yeti": EnemyDef(
        "frost_tyrant_yeti", "enemy.frost_tyrant_yeti", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=540, atk=27, defense=13, move_speed=3.5, xp_reward=245,
        aggro_range=24.0, attack_range=2.6, attack_cooldown=1.45, is_boss=True, phase=2,
        drops=(
            ("frost_tyrant_pelt", 1, 1.0),
            ("tome_shadow_step", 1, 0.45),
            ("yeti_fur", 4, 1.0),
            ("frost_iron_ore", 3, 0.85),
        ),
        body_color="#BAE6FD", size=(1.95, 2.90, 1.95),
        tier="mid_boss", leash_radius=44.0, chase_drop_range=52.0, despawn_radius=96.0,
        escort_squad=(("frost_wolf", 2), ("frost_wisp", 2), ("snow_yeti", 1)),
        gold_min=120, gold_max=190,
        on_hit_status="chill", on_hit_status_chance=0.60, on_hit_status_duration=4.5,
        special_pattern="frost_cyclone_leap",
    ),
    "obsidian_crusher": EnemyDef(
        "obsidian_crusher", "enemy.obsidian_crusher", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=620, atk=29, defense=17, move_speed=2.9, xp_reward=275,
        aggro_range=24.0, attack_range=2.7, attack_cooldown=1.55, is_boss=True, phase=2,
        drops=(
            ("obsidian_core", 1, 1.0),
            ("tome_chain_lightning", 1, 0.45),
            ("obsidian_ore", 4, 1.0),
            ("magma_shard", 3, 1.0),
        ),
        body_color="#2E1065", size=(2.05, 3.00, 2.05),
        tier="mid_boss", leash_radius=44.0, chase_drop_range=52.0, despawn_radius=96.0,
        escort_squad=(("rock_golem", 2), ("magma_slime", 2), ("iron_crossbowman", 1)),
        gold_min=140, gold_max=220,
        on_hit_status="burn", on_hit_status_chance=0.55, on_hit_status_duration=5.0,
        special_pattern="magma_shockwave_shrapnel",
    ),
    "crystal_arbiter": EnemyDef(
        "crystal_arbiter", "enemy.crystal_arbiter", BiomeId.ANCIENT_CRYSTAL,
        max_hp=680, atk=31, defense=15, move_speed=4.1, xp_reward=300,
        aggro_range=26.0, attack_range=12.0, attack_cooldown=1.45, is_ranged=True, is_boss=True, phase=2,
        drops=(
            ("arbiter_prism", 1, 1.0),
            ("prism_shard", 4, 1.0),
            ("crystal_shard", 5, 1.0),
            ("rune_fragment", 2, 0.85),
        ),
        body_color="#06B6D4", size=(1.75, 2.75, 1.75),
        tier="mid_boss", leash_radius=44.0, chase_drop_range=52.0, despawn_radius=96.0,
        escort_squad=(("crystal_knight", 2), ("prism_drone", 2), ("crystal_wisp", 1)),
        gold_min=160, gold_max=260,
        special_pattern="laser_sweep_crystal_prison",
    ),
    "ancient_rune_sentinel": EnemyDef(
        "ancient_rune_sentinel", "enemy.ancient_rune_sentinel", BiomeId.ANCIENT_CRYSTAL,
        max_hp=760, atk=33, defense=18, move_speed=3.2, xp_reward=330,
        aggro_range=26.0, attack_range=11.0, attack_cooldown=1.50, is_ranged=True, is_boss=True, phase=2,
        drops=(
            ("ancient_rune_core", 1, 1.0),
            ("aether_ore", 3, 1.0),
            ("rune_dust", 4, 1.0),
            ("rune_fragment", 3, 0.90),
        ),
        body_color="#1D4ED8", size=(2.05, 3.05, 2.05),
        tier="mid_boss", leash_radius=44.0, chase_drop_range=52.0, despawn_radius=96.0,
        escort_squad=(("rune_golem", 2), ("shadow_wraith", 2), ("void_stalker", 1)),
        gold_min=180, gold_max=300,
        on_hit_status="armor_break", on_hit_status_chance=0.45, on_hit_status_duration=6.0,
        special_pattern="rune_barrage_aegis",
    ),
    # =====================================================================
    # C. 레어보스 5종 (tier="rare_boss", is_boss=True, 미끼 소환 및 희귀 출현)
    # =====================================================================
    "golden_slime_king": EnemyDef(
        "golden_slime_king", "enemy.golden_slime_king", BiomeId.MEADOW_RIVER,
        max_hp=820, atk=24, defense=10, move_speed=3.5, xp_reward=420,
        aggro_range=28.0, attack_range=2.8, attack_cooldown=1.35, is_boss=True, phase=2,
        drops=(
            ("golden_crown", 1, 1.0),
            ("lucky_ring", 1, 0.65),
            ("rare_boss_trophy", 1, 1.0),
            ("slime_gel", 8, 1.0),
            ("ancient_gold_ore", 4, 1.0),
        ),
        body_color="#FACC15", size=(2.40, 2.00, 2.40),
        tier="rare_boss", leash_radius=54.0, chase_drop_range=64.0, despawn_radius=120.0,
        escort_squad=(("slime", 2), ("toxic_slime", 2), ("bandit_scout", 2)),
        gold_min=500, gold_max=900,
        lure_item_id="lure_golden_slime_king",
        day_only=True,
        special_pattern="giant_bounce_split_goldrain",
    ),
    "midnight_reaper": EnemyDef(
        "midnight_reaper", "enemy.midnight_reaper", None,
        max_hp=1050, atk=36, defense=14, move_speed=5.1, xp_reward=540,
        aggro_range=32.0, attack_range=2.6, attack_cooldown=1.15, is_boss=True, phase=3,
        drops=(
            ("reaper_scythe", 1, 1.0),
            ("tome_hunters_mark", 1, 0.70),
            ("vampire_cloak", 1, 0.65),
            ("rare_boss_trophy", 1, 1.0),
            ("shadow_cloth", 5, 1.0),
        ),
        body_color="#1E1B4B", size=(1.75, 3.00, 1.75),
        tier="rare_boss", leash_radius=54.0, chase_drop_range=64.0, despawn_radius=120.0,
        escort_squad=(("shadow_wraith", 2), ("night_bat", 2), ("goblin_shaman", 1)),
        gold_min=450, gold_max=700,
        on_hit_status="bleed", on_hit_status_chance=0.70, on_hit_status_duration=5.0,
        lure_item_id="lure_midnight_reaper",
        night_only=True,
        special_pattern="shadow_blink_soul_drain",
    ),
    "frostwyrm_drake": EnemyDef(
        "frostwyrm_drake", "enemy.frostwyrm_drake", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=1250, atk=38, defense=18, move_speed=4.4, xp_reward=640,
        aggro_range=34.0, attack_range=12.5, attack_cooldown=1.40, is_ranged=True, is_boss=True, phase=3,
        drops=(
            ("frostwyrm_scale", 3, 1.0),
            ("frostwyrm_staff", 1, 0.65),
            ("tome_crystal_aegis", 1, 0.70),
            ("rare_boss_trophy", 1, 1.0),
            ("frost_iron_ore", 5, 1.0),
        ),
        body_color="#0284C7", size=(2.50, 2.90, 3.10),
        tier="rare_boss", leash_radius=54.0, chase_drop_range=64.0, despawn_radius=120.0,
        escort_squad=(("frost_wisp", 2), ("frost_wolf", 2), ("snow_yeti", 1)),
        gold_min=550, gold_max=850,
        on_hit_status="freeze", on_hit_status_chance=0.45, on_hit_status_duration=1.5,
        lure_item_id="lure_frostwyrm_drake",
        special_pattern="frost_breath_glacier_fall",
    ),
    "volcanic_behemoth": EnemyDef(
        "volcanic_behemoth", "enemy.volcanic_behemoth", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=1450, atk=42, defense=22, move_speed=3.3, xp_reward=740,
        aggro_range=34.0, attack_range=3.2, attack_cooldown=1.50, is_boss=True, phase=3,
        drops=(
            ("volcanic_greatsword", 1, 1.0),
            ("obsidian_heart", 1, 1.0),
            ("tome_meteor_strike", 1, 0.70),
            ("rare_boss_trophy", 1, 1.0),
            ("magma_shard", 6, 1.0),
        ),
        body_color="#DC2626", size=(2.70, 3.60, 2.70),
        tier="rare_boss", leash_radius=54.0, chase_drop_range=64.0, despawn_radius=120.0,
        escort_squad=(("magma_slime", 3), ("rock_golem", 2), ("iron_crossbowman", 1)),
        gold_min=650, gold_max=950,
        on_hit_status="burn", on_hit_status_chance=0.70, on_hit_status_duration=5.5,
        lure_item_id="lure_volcanic_behemoth",
        special_pattern="lava_eruption_meteor_enrage",
    ),
    "void_architect": EnemyDef(
        "void_architect", "enemy.void_architect", BiomeId.ANCIENT_CRYSTAL,
        max_hp=1650, atk=45, defense=20, move_speed=4.3, xp_reward=880,
        aggro_range=38.0, attack_range=14.0, attack_cooldown=1.35, is_ranged=True, is_boss=True, phase=3,
        drops=(
            ("architect_aether_blade", 1, 1.0),
            ("void_aegis_ring", 1, 0.70),
            ("rare_boss_trophy", 1, 1.0),
            ("void_essence", 6, 1.0),
            ("aether_ore", 5, 1.0),
        ),
        body_color="#6D28D9", size=(2.40, 3.50, 2.40),
        tier="rare_boss", leash_radius=54.0, chase_drop_range=64.0, despawn_radius=120.0,
        escort_squad=(("prism_drone", 2), ("void_stalker", 2), ("crystal_knight", 1), ("rune_golem", 1)),
        gold_min=800, gold_max=1200,
        on_hit_status="armor_break", on_hit_status_chance=0.55, on_hit_status_duration=6.0,
        lure_item_id="lure_void_architect",
        special_pattern="dimensional_rift_barrage_shield",
    ),
    # =====================================================================
    # D. 메인 월드 보스 3종 (기존 수치·드랍·트로피 100% 보존 + 2페이즈 부하 편대)
    # =====================================================================
    "forest_guardian": EnemyDef(
        "forest_guardian", "enemy.forest_guardian", BiomeId.FOREST,
        max_hp=680, atk=24, defense=12, move_speed=3.4, xp_reward=320,
        aggro_range=32.0, attack_range=2.8, attack_cooldown=1.4, is_boss=True, phase=3,
        drops=(("forest_trophy", 1, 1.0), ("crystal_shard", 4, 1.0), ("iron_ingot", 4, 1.0)),
        body_color="#166534", size=(2.2, 3.2, 2.2),
        tier="main_boss", leash_radius=56.0, chase_drop_range=64.0, despawn_radius=128.0,
        escort_squad=(("forest_treant", 1), ("goblin_archer", 2), ("venom_spider", 2)),
        gold_min=200, gold_max=320,
    ),
    "mountain_golem_boss": EnemyDef(
        "mountain_golem_boss", "enemy.mountain_golem_boss", BiomeId.ROCK_SNOW_MOUNTAIN,
        max_hp=950, atk=32, defense=20, move_speed=2.9, xp_reward=450,
        aggro_range=36.0, attack_range=3.0, attack_cooldown=1.6, is_boss=True, phase=3,
        drops=(("mountain_trophy", 1, 1.0), ("iron_ingot", 8, 1.0), ("crystal_shard", 5, 1.0)),
        body_color="#475569", size=(2.6, 3.6, 2.6),
        tier="main_boss", leash_radius=56.0, chase_drop_range=64.0, despawn_radius=128.0,
        escort_squad=(("snow_yeti", 1), ("frost_wolf", 2), ("iron_crossbowman", 2)),
        gold_min=300, gold_max=460,
    ),
    "crystal_lord": EnemyDef(
        "crystal_lord", "enemy.crystal_lord", BiomeId.ANCIENT_CRYSTAL,
        max_hp=1200, atk=36, defense=18, move_speed=4.2, xp_reward=620,
        aggro_range=40.0, attack_range=14.0, attack_cooldown=1.45, is_ranged=True, is_boss=True, phase=3,
        drops=(("crystal_trophy", 1, 1.0), ("crystal_shard", 12, 1.0)),
        body_color="#7C3AED", size=(2.4, 3.5, 2.4),
        tier="main_boss", leash_radius=56.0, chase_drop_range=64.0, despawn_radius=128.0,
        escort_squad=(("crystal_knight", 2), ("prism_drone", 2), ("void_stalker", 1)),
        gold_min=420, gold_max=640,
    ),
}


_DEFAULT_MOB_PHYSICS: tuple[float, float, str] = (1.0, 1.0, "walk")

# enemy_id -> (mass, poise, motion_style)
# motion_style: "walk" | "hop" | "hover" | "heavy"
MOB_PHYSICS: dict[str, tuple[float, float, str]] = {
    # 일반 몬스터 24종
    "slime": (0.7, 0.4, "hop"),
    "toxic_slime": (0.78, 0.45, "hop"),
    "wild_boar": (1.35, 1.10, "walk"),
    "meadow_archer": (0.90, 0.70, "walk"),
    "bandit_scout": (0.95, 0.75, "walk"),
    "night_bat": (0.60, 0.45, "hover"),
    "goblin": (1.0, 0.8, "walk"),
    "wolf": (0.95, 0.75, "walk"),
    "goblin_archer": (0.90, 0.70, "walk"),
    "goblin_shaman": (0.92, 0.75, "walk"),
    "venom_spider": (0.85, 0.65, "walk"),
    "forest_treant": (2.30, 2.10, "heavy"),
    "rock_golem": (2.2, 2.0, "heavy"),
    "frost_wolf": (1.05, 0.85, "walk"),
    "snow_yeti": (2.40, 2.15, "heavy"),
    "frost_wisp": (0.80, 0.60, "hover"),
    "iron_crossbowman": (1.15, 0.95, "walk"),
    "magma_slime": (1.10, 0.80, "hop"),
    "crystal_wisp": (0.85, 0.65, "hover"),
    "crystal_knight": (1.90, 1.75, "walk"),
    "void_stalker": (1.15, 0.95, "walk"),
    "prism_drone": (0.95, 0.75, "hover"),
    "rune_golem": (2.60, 2.40, "heavy"),
    "shadow_wraith": (0.95, 0.80, "hover"),
    # 중간보스 8종 (전부 경량 4종 대비 높은 질량·강인도 보장)
    "goblin_warlord": (2.6, 2.3, "heavy"),
    "alpha_bloodwolf": (2.1, 1.8, "walk"),
    "broodmother_arachne": (2.3, 2.0, "walk"),
    "elder_treant_warden": (3.2, 2.8, "heavy"),
    "frost_tyrant_yeti": (3.3, 2.9, "heavy"),
    "obsidian_crusher": (3.8, 3.3, "heavy"),
    "crystal_arbiter": (2.8, 2.5, "hover"),
    "ancient_rune_sentinel": (3.6, 3.2, "heavy"),
    # 레어보스 5종
    "golden_slime_king": (3.4, 2.8, "hop"),
    "midnight_reaper": (2.9, 2.6, "hover"),
    "frostwyrm_drake": (4.0, 3.5, "hover"),
    "volcanic_behemoth": (4.8, 4.2, "heavy"),
    "void_architect": (4.2, 3.8, "hover"),
    # 메인 월드 보스 3종
    "forest_guardian": (3.5, 3.0, "heavy"),
    "mountain_golem_boss": (4.5, 4.0, "heavy"),
    "crystal_lord": (3.8, 3.2, "hover"),
}


def get_mob_physics(enemy_id: str) -> tuple[float, float, str]:
    """몬스터/보스 ID에 대응하는 (mass, poise, motion_style) 튜플을 반환한다."""
    if not isinstance(enemy_id, str):
        return _DEFAULT_MOB_PHYSICS
    return MOB_PHYSICS.get(enemy_id, _DEFAULT_MOB_PHYSICS)
