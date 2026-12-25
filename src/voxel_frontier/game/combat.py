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


_MAX_COMBAT_DAMAGE: float = 1_000_000_000.0
_MAX_MINE_TIME: float = 1_000_000.0


def _is_finite_real(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def compute_damage(
    base_attack: float,
    weapon_attack: float,
    target_defense: float,
    combo_mult: float = 1.0,
    attack_type_mult: float = 1.0,
    buff_mult: float = 1.0,
) -> int:
    if not all(
        _is_finite_real(v)
        for v in (base_attack, weapon_attack, target_defense, combo_mult, attack_type_mult, buff_mult)
    ):
        return 1
    raw = (
        (float(base_attack) + float(weapon_attack))
        * float(combo_mult)
        * float(attack_type_mult)
        * float(buff_mult)
    )
    denom = 100.0 + max(0.0, float(target_defense))
    if not (math.isfinite(raw) and math.isfinite(denom)) or denom <= 0.0 or raw <= 0.0:
        return 1
    scaled = raw * 100.0 / denom
    if not math.isfinite(scaled):
        scaled = (raw / denom) * 100.0
    if not math.isfinite(scaled):
        return 1
    return max(1, round(min(_MAX_COMBAT_DAMAGE, scaled)))


def compute_mine_time(hardness: float, tool_power: float, affinity_mult: float) -> float:
    if not (_is_finite_real(hardness) and _is_finite_real(tool_power) and _is_finite_real(affinity_mult)):
        return 0.12
    prod = float(tool_power) * float(affinity_mult)
    if not math.isfinite(prod):
        return 0.12
    eff = max(0.5, prod)
    val = float(hardness) / eff
    if not math.isfinite(val):
        return 0.12
    return max(0.12, min(_MAX_MINE_TIME, val))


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
    if not all(
        _is_finite_real(v)
        for v in (attacker_x, attacker_z, facing_x, facing_z, target_x, target_z, max_range, arc_deg)
    ):
        return False
    ax, az = float(attacker_x), float(attacker_z)
    tx, tz = float(target_x), float(target_z)
    fx_raw, fz_raw = float(facing_x), float(facing_z)
    rng = float(max_range)
    arc = float(arc_deg)
    if rng < 0.0 or arc < 0.0:
        return False
    dx = tx - ax
    dz = tz - az
    dist = math.hypot(dx, dz)
    if not math.isfinite(dist) or not (dist <= rng):
        return False
    if dist < 0.85:
        return True
    nx, nz = dx / dist, dz / dist
    fl = math.hypot(fx_raw, fz_raw)
    if not math.isfinite(fl):
        return False
    if fl < 1e-6:
        return True
    fx, fz = fx_raw / fl, fz_raw / fl
    dot_raw = nx * fx + nz * fz
    if not math.isfinite(dot_raw):
        return False
    dot = max(-1.0, min(1.0, dot_raw))
    angle = math.degrees(math.acos(dot))
    return angle <= arc * 0.5
