"""액티브 스킬 카탈로그 (15종).

Spec: docs/design/v0.8.0_expansion_spec.md §2.1, §2.5, §3.2
Invariant: 본 모듈은 ursina / panda3d / numpy 를 import 하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass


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
    # 확장 필드 (하위 호환 기본값)
    category: str = "melee"          # "melee" | "ranged" | "magic"
    unlock_level: int = 1            # 0이면 스킬서(tome_item_id) 전용 해금
    tome_item_id: str | None = None
    status_effect: str | None = None
    status_duration: float = 0.0
    is_offensive: bool = True


DEFAULT_UNLOCKED_SKILLS: tuple[str, ...] = ("whirlwind", "ground_slam", "vital_surge")
DEFAULT_EQUIPPED_SKILLS: tuple[str, ...] = ("whirlwind", "ground_slam", "vital_surge", "")


SKILLS: dict[str, SkillDef] = {
    # 근접 스킬 (5종: 기존 2 + 신규 3)
    "whirlwind": SkillDef(
        "whirlwind",
        "skill.whirlwind",
        stamina_cost=25.0,
        cooldown=5.0,
        radius=3.2,
        damage_mult=1.8,
        knockback=4.5,
        category="melee",
        unlock_level=1,
        is_offensive=True,
    ),
    "ground_slam": SkillDef(
        "ground_slam",
        "skill.ground_slam",
        stamina_cost=32.0,
        cooldown=7.5,
        radius=3.8,
        damage_mult=2.3,
        knockback=7.5,
        category="melee",
        unlock_level=1,
        is_offensive=True,
    ),
    "piercing_lunge": SkillDef(
        "piercing_lunge",
        "skill.piercing_lunge",
        stamina_cost=22.0,
        cooldown=5.5,
        radius=4.5,
        damage_mult=1.65,
        knockback=3.2,
        category="melee",
        unlock_level=3,
        status_effect="bleed",
        status_duration=4.0,
        is_offensive=True,
    ),
    "shield_bash": SkillDef(
        "shield_bash",
        "skill.shield_bash",
        stamina_cost=24.0,
        cooldown=7.0,
        radius=2.6,
        damage_mult=1.5,
        knockback=5.5,
        category="melee",
        unlock_level=0,
        tome_item_id="tome_shield_bash",
        status_effect="stun",
        status_duration=1.2,
        is_offensive=True,
    ),
    "berserk_roar": SkillDef(
        "berserk_roar",
        "skill.berserk_roar",
        stamina_cost=28.0,
        cooldown=14.0,
        radius=3.5,
        damage_mult=0.0,
        knockback=0.0,
        heal_ratio=0.0,
        buff_mult=1.25,
        buff_duration=7.0,
        category="melee",
        unlock_level=0,
        tome_item_id="tome_berserk_roar",
        status_effect="haste",
        status_duration=7.0,
        is_offensive=False,
    ),
    # 원거리 스킬 (5종)
    "arrow_volley": SkillDef(
        "arrow_volley",
        "skill.arrow_volley",
        stamina_cost=26.0,
        cooldown=6.0,
        radius=12.0,
        damage_mult=0.75,
        knockback=2.5,
        category="ranged",
        unlock_level=4,
        is_offensive=True,
    ),
    "venom_rain": SkillDef(
        "venom_rain",
        "skill.venom_rain",
        stamina_cost=30.0,
        cooldown=9.0,
        radius=3.5,
        damage_mult=1.1,
        knockback=1.5,
        category="ranged",
        unlock_level=0,
        tome_item_id="tome_venom_rain",
        status_effect="poison",
        status_duration=4.0,
        is_offensive=True,
    ),
    "shadow_step": SkillDef(
        "shadow_step",
        "skill.shadow_step",
        stamina_cost=20.0,
        cooldown=6.5,
        radius=4.5,
        damage_mult=0.0,
        knockback=0.0,
        buff_mult=1.5,
        buff_duration=4.0,
        category="ranged",
        unlock_level=0,
        tome_item_id="tome_shadow_step",
        is_offensive=True,
    ),
    "grappling_hook": SkillDef(
        "grappling_hook",
        "skill.grappling_hook",
        stamina_cost=22.0,
        cooldown=8.0,
        radius=9.0,
        damage_mult=1.2,
        knockback=0.0,
        category="ranged",
        unlock_level=0,
        tome_item_id="tome_grappling_hook",
        status_effect="chill",
        status_duration=3.0,
        is_offensive=True,
    ),
    "hunters_mark": SkillDef(
        "hunters_mark",
        "skill.hunters_mark",
        stamina_cost=18.0,
        cooldown=10.0,
        radius=12.0,
        damage_mult=0.5,
        knockback=0.0,
        buff_mult=1.30,
        buff_duration=8.0,
        category="ranged",
        unlock_level=0,
        tome_item_id="tome_hunters_mark",
        status_effect="armor_break",
        status_duration=8.0,
        is_offensive=True,
    ),
    # 마법·생존 스킬 (5종: 기존 1 + 신규 4)
    "vital_surge": SkillDef(
        "vital_surge",
        "skill.vital_surge",
        stamina_cost=20.0,
        cooldown=12.0,
        radius=2.6,
        damage_mult=0.0,
        knockback=0.0,
        heal_ratio=0.38,
        buff_mult=1.20,
        buff_duration=5.0,
        category="magic",
        unlock_level=1,
        is_offensive=False,
    ),
    "frost_nova": SkillDef(
        "frost_nova",
        "skill.frost_nova",
        stamina_cost=28.0,
        cooldown=8.5,
        radius=4.0,
        damage_mult=1.4,
        knockback=3.5,
        category="magic",
        unlock_level=6,
        status_effect="freeze",
        status_duration=1.5,
        is_offensive=True,
    ),
    "chain_lightning": SkillDef(
        "chain_lightning",
        "skill.chain_lightning",
        stamina_cost=32.0,
        cooldown=9.5,
        radius=10.0,
        damage_mult=1.7,
        knockback=2.5,
        category="magic",
        unlock_level=0,
        tome_item_id="tome_chain_lightning",
        is_offensive=True,
    ),
    "meteor_strike": SkillDef(
        "meteor_strike",
        "skill.meteor_strike",
        stamina_cost=38.0,
        cooldown=13.0,
        radius=4.2,
        damage_mult=3.1,
        knockback=8.0,
        category="magic",
        unlock_level=0,
        tome_item_id="tome_meteor_strike",
        status_effect="burn",
        status_duration=5.0,
        is_offensive=True,
    ),
    "crystal_aegis": SkillDef(
        "crystal_aegis",
        "skill.crystal_aegis",
        stamina_cost=30.0,
        cooldown=15.0,
        radius=2.8,
        damage_mult=0.0,
        knockback=0.0,
        heal_ratio=0.0,
        buff_mult=1.0,
        buff_duration=8.0,
        category="magic",
        unlock_level=0,
        tome_item_id="tome_crystal_aegis",
        status_effect="shield",
        status_duration=8.0,
        is_offensive=False,
    ),
}
