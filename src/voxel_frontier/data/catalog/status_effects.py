"""공용 상태이상·버프 카탈로그 (9종).

Spec: docs/design/v0.8.0_expansion_spec.md §2.4
Invariant: 본 모듈은 ursina / panda3d / numpy 를 import 하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass

from voxel_frontier.core.types import StatusEffectId


@dataclass(frozen=True, slots=True)
class StatusEffectDef:
    effect_id: StatusEffectId
    name_key: str
    is_buff: bool = False
    is_negative: bool = True
    max_stacks: int = 1
    default_duration: float = 4.0
    dot_per_sec: float = 0.0
    defense_ignore_ratio: float = 0.0
    atk_mult_delta: float = 0.0
    move_speed_delta: float = 0.0
    attack_speed_delta: float = 0.0
    defense_mult_delta: float = 0.0
    heal_mult_delta: float = 0.0
    immobilizes: bool = False
    boss_fallback: StatusEffectId | None = None
    boss_duration_override: float | None = None
    boss_immunity_duration: float = 0.0
    shield_max_hp_ratio: float = 0.0
    cleansed_in_safe_zone: bool = False
    color_hex: str = "#CBD5E1"


STATUS_EFFECTS: dict[str, StatusEffectDef] = {
    StatusEffectId.BLEED: StatusEffectDef(
        effect_id=StatusEffectId.BLEED,
        name_key="status.bleed",
        is_buff=False,
        is_negative=True,
        max_stacks=3,
        default_duration=4.0,
        dot_per_sec=4.0,
        defense_ignore_ratio=0.50,
        cleansed_in_safe_zone=True,
        color_hex="#DC2626",
    ),
    StatusEffectId.BURN: StatusEffectDef(
        effect_id=StatusEffectId.BURN,
        name_key="status.burn",
        is_buff=False,
        is_negative=True,
        max_stacks=1,
        default_duration=5.0,
        dot_per_sec=5.0,
        atk_mult_delta=-0.10,
        cleansed_in_safe_zone=True,
        color_hex="#F97316",
    ),
    StatusEffectId.CHILL: StatusEffectDef(
        effect_id=StatusEffectId.CHILL,
        name_key="status.chill",
        is_buff=False,
        is_negative=True,
        max_stacks=1,
        default_duration=4.0,
        move_speed_delta=-0.35,
        attack_speed_delta=-0.20,
        cleansed_in_safe_zone=True,
        color_hex="#38BDF8",
    ),
    StatusEffectId.FREEZE: StatusEffectDef(
        effect_id=StatusEffectId.FREEZE,
        name_key="status.freeze",
        is_buff=False,
        is_negative=True,
        max_stacks=1,
        default_duration=1.5,
        immobilizes=True,
        boss_fallback=StatusEffectId.CHILL,
        boss_immunity_duration=8.0,
        cleansed_in_safe_zone=True,
        color_hex="#67E8F9",
    ),
    StatusEffectId.POISON: StatusEffectDef(
        effect_id=StatusEffectId.POISON,
        name_key="status.poison",
        is_buff=False,
        is_negative=True,
        max_stacks=3,
        default_duration=5.0,
        dot_per_sec=3.5,
        heal_mult_delta=-0.40,
        cleansed_in_safe_zone=True,
        color_hex="#22C55E",
    ),
    StatusEffectId.STUN: StatusEffectDef(
        effect_id=StatusEffectId.STUN,
        name_key="status.stun",
        is_buff=False,
        is_negative=True,
        max_stacks=1,
        default_duration=1.2,
        immobilizes=True,
        boss_duration_override=0.4,
        boss_immunity_duration=10.0,
        cleansed_in_safe_zone=True,
        color_hex="#FACC15",
    ),
    StatusEffectId.SHIELD: StatusEffectDef(
        effect_id=StatusEffectId.SHIELD,
        name_key="status.shield",
        is_buff=True,
        is_negative=False,
        max_stacks=1,
        default_duration=8.0,
        shield_max_hp_ratio=0.50,
        cleansed_in_safe_zone=False,
        color_hex="#A78BFA",
    ),
    StatusEffectId.HASTE: StatusEffectDef(
        effect_id=StatusEffectId.HASTE,
        name_key="status.haste",
        is_buff=True,
        is_negative=False,
        max_stacks=1,
        default_duration=7.0,
        move_speed_delta=0.25,
        attack_speed_delta=0.25,
        cleansed_in_safe_zone=False,
        color_hex="#FBBF24",
    ),
    StatusEffectId.ARMOR_BREAK: StatusEffectDef(
        effect_id=StatusEffectId.ARMOR_BREAK,
        name_key="status.armor_break",
        is_buff=False,
        is_negative=True,
        max_stacks=1,
        default_duration=6.0,
        defense_mult_delta=-0.35,
        cleansed_in_safe_zone=True,
        color_hex="#FB7185",
    ),
}
