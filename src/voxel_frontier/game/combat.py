"""핵&슬래시 전투 수식·콤보·대시·스킬 계산 모듈.

Spec: spec.md §13 확정 수식
"""

from __future__ import annotations

import math


COMBO_MULTS = (1.0, 1.15, 1.45)
COMBO_KNOCKBACK = (2.8, 3.4, 6.2)
COMBO_HIT_STOP = (0.030, 0.035, 0.055)
COMBO_WINDOW = 0.65
HEAVY_ATTACK_MULT = 1.55
HEAVY_STAMINA_COST = 18.0

DASH_SPEED = 16.5
DASH_DURATION = 0.20
DASH_STAMINA_COST = 22.0
DASH_INV_DURATION = 0.24
DASH_COOLDOWN = 0.65
HIT_INV_DURATION = 0.45


def compute_damage(
    base_attack: float,
    weapon_attack: float,
    target_defense: float,
    combo_mult: float = 1.0,
    attack_type_mult: float = 1.0,
    buff_mult: float = 1.0,
) -> int:
    raw = (base_attack + weapon_attack) * combo_mult * attack_type_mult * buff_mult
    return max(1, round(raw * 100.0 / (100.0 + max(0.0, target_defense))))


def compute_mine_time(hardness: float, tool_power: float, affinity_mult: float) -> float:
    eff = max(0.5, tool_power * affinity_mult)
    return max(0.12, hardness / eff)


def in_melee_arc(
    attacker_x: float,
    attacker_z: float,
    facing_x: float,
    facing_z: float,
    target_x: float,
    target_z: float,
    max_range: float,
    arc_deg: float,
) -> bool:
    dx = target_x - attacker_x
    dz = target_z - attacker_z
    dist = math.hypot(dx, dz)
    if not (dist <= max_range):
        return False
    if dist < 0.85:
        return True
    nx, nz = dx / dist, dz / dist
    fl = math.hypot(facing_x, facing_z)
    if fl < 1e-6:
        return True
    fx, fz = facing_x / fl, facing_z / fl
    dot = max(-1.0, min(1.0, nx * fx + nz * fz))
    angle = math.degrees(math.acos(dot))
    return angle <= arc_deg * 0.5
