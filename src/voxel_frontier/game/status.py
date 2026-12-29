"""공용 상태이상·버프 런타임 엔진 (헤드리스 순수 시뮬레이션 모듈).

Spec: docs/design/v0.8.0_expansion_spec.md §2.4
Invariant: 본 모듈은 ursina / panda3d / direct / numpy 를 import 하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from voxel_frontier.core.math_utils import clamp

__all__ = [
    "STATUS_BLEED",
    "STATUS_BURN",
    "STATUS_CHILL",
    "STATUS_FREEZE",
    "STATUS_POISON",
    "STATUS_STUN",
    "STATUS_SHIELD",
    "STATUS_HASTE",
    "STATUS_ARMOR_BREAK",
    "VALID_STATUS_IDS",
    "NEGATIVE_STATUS_IDS",
    "POSITIVE_STATUS_IDS",
    "MAX_STATUS_STACKS",
    "DEFAULT_STATUS_POWER",
    "MAX_STATUS_DURATION",
    "MAX_STATUS_POWER",
    "BOSS_FREEZE_IMMUNITY",
    "BOSS_STUN_STAGGER",
    "BOSS_STUN_IMMUNITY",
    "SHIELD_MAX_HP_RATIO",
    "BLEED_DEFENSE_IGNORE_RATIO",
    "BURN_ATK_MULT",
    "CHILL_MOVE_MULT",
    "CHILL_ATK_SPEED_MULT",
    "POISON_HEAL_MULT",
    "HASTE_MOVE_MULT",
    "HASTE_ATK_SPEED_MULT",
    "ARMOR_BREAK_DEF_MULT",
    "StatusEffectState",
    "sanitize_status_entry",
    "sanitize_status_map",
    "serialize_status_map",
    "apply_status",
    "tick_statuses",
    "absorb_with_shield",
    "cleanse_negative_statuses",
    "has_status",
    "get_status",
    "shield_value",
    "move_speed_multiplier",
    "attack_speed_multiplier",
    "attack_damage_multiplier",
    "defense_multiplier",
    "healing_multiplier",
    "is_immobilized",
]

STATUS_BLEED: str = "bleed"
STATUS_BURN: str = "burn"
STATUS_CHILL: str = "chill"
STATUS_FREEZE: str = "freeze"
STATUS_POISON: str = "poison"
STATUS_STUN: str = "stun"
STATUS_SHIELD: str = "shield"
STATUS_HASTE: str = "haste"
STATUS_ARMOR_BREAK: str = "armor_break"

VALID_STATUS_IDS: frozenset[str] = frozenset({
    STATUS_BLEED,
    STATUS_BURN,
    STATUS_CHILL,
    STATUS_FREEZE,
    STATUS_POISON,
    STATUS_STUN,
    STATUS_SHIELD,
    STATUS_HASTE,
    STATUS_ARMOR_BREAK,
})

NEGATIVE_STATUS_IDS: frozenset[str] = frozenset({
    STATUS_BLEED,
    STATUS_BURN,
    STATUS_CHILL,
    STATUS_POISON,
    STATUS_FREEZE,
    STATUS_STUN,
    STATUS_ARMOR_BREAK,
})

POSITIVE_STATUS_IDS: frozenset[str] = frozenset({
    STATUS_SHIELD,
    STATUS_HASTE,
})

MAX_STATUS_STACKS: dict[str, int] = {
    STATUS_BLEED: 3,
    STATUS_BURN: 1,
    STATUS_CHILL: 1,
    STATUS_FREEZE: 1,
    STATUS_POISON: 3,
    STATUS_STUN: 1,
    STATUS_SHIELD: 1,
    STATUS_HASTE: 1,
    STATUS_ARMOR_BREAK: 1,
}

DEFAULT_STATUS_POWER: dict[str, float] = {
    STATUS_BLEED: 4.0,
    STATUS_BURN: 5.0,
    STATUS_POISON: 3.5,
}

MAX_STATUS_DURATION: float = 120.0
MAX_STATUS_POWER: float = 10_000.0
_MAX_TICK_DT: float = 3600.0
_MAX_DOT_DAMAGE: float = 1_000_000.0
_MAX_SOURCE_LEN: int = 64

BOSS_FREEZE_IMMUNITY: float = 8.0
BOSS_STUN_STAGGER: float = 0.4
BOSS_STUN_IMMUNITY: float = 10.0

SHIELD_MAX_HP_RATIO: float = 0.50
BLEED_DEFENSE_IGNORE_RATIO: float = 0.50
BURN_ATK_MULT: float = 0.90
CHILL_MOVE_MULT: float = 0.65
CHILL_ATK_SPEED_MULT: float = 0.80
POISON_HEAL_MULT: float = 0.60
HASTE_MOVE_MULT: float = 1.25
HASTE_ATK_SPEED_MULT: float = 1.25
ARMOR_BREAK_DEF_MULT: float = 0.65


def _is_finite_real(val: object) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError, OverflowError):
        return False


def _finite_nonneg(val: object, default: float = 0.0) -> float:
    if not _is_finite_real(val):
        return default
    out = float(val)  # type: ignore[arg-type]
    return out if out >= 0.0 else default


def _normalize_effect_id(raw_id: object) -> str | None:
    if isinstance(raw_id, str):
        val = getattr(raw_id, "value", raw_id)
        eid = val if isinstance(val, str) else str(raw_id)
        if eid in VALID_STATUS_IDS:
            return eid
    return None


def _sanitize_source(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = "".join(ch for ch in raw.strip() if ord(ch) >= 32)
    return cleaned[:_MAX_SOURCE_LEN]


def _extract_entry_fields(raw: object) -> dict[str, Any] | None:
    """dict 또는 status 속성을 가진 데이터클래스 인스턴스에서 필드를 추출한다."""
    if isinstance(raw, dict):
        return raw
    if raw is None or isinstance(raw, (bool, int, float, str, bytes, list, tuple, set)):
        return None
    if hasattr(raw, "effect_id") and hasattr(raw, "remaining"):
        return {
            "effect_id": getattr(raw, "effect_id", None),
            "remaining": getattr(raw, "remaining", None),
            "stacks": getattr(raw, "stacks", 1),
            "power": getattr(raw, "power", 0.0),
            "source": getattr(raw, "source", ""),
        }
    return None


def _get_timer(target: Any, attr: str) -> float:
    if target is None or isinstance(target, dict):
        return 0.0
    return _finite_nonneg(getattr(target, attr, 0.0), 0.0)


def _set_timer(target: Any, attr: str, value: float) -> None:
    if target is None or isinstance(target, dict):
        return
    if not hasattr(target, attr) and not hasattr(target, "__dict__"):
        return
    try:
        setattr(target, attr, max(0.0, float(value)))
    except (AttributeError, TypeError):
        pass


def _get_mutable_status_map(target: Any) -> dict[str, dict[str, Any]] | None:
    if target is None:
        return None
    if isinstance(target, dict):
        return target
    se = getattr(target, "status_effects", None)
    if isinstance(se, dict):
        return se
    if isinstance(se, list):
        converted = sanitize_status_map(se)
        try:
            setattr(target, "status_effects", converted)
            return converted
        except (AttributeError, TypeError):
            return None
    if se is None:
        new_map: dict[str, dict[str, Any]] = {}
        try:
            setattr(target, "status_effects", new_map)
            return new_map
        except (AttributeError, TypeError):
            return None
    return None


def _read_active_map(target: Any) -> dict[str, dict[str, Any]]:
    """대상에서 읽기 전용으로 검증된 활성 상태이상 맵을 조회한다."""
    if target is None:
        return {}
    raw = target if isinstance(target, dict) else getattr(target, "status_effects", None)
    if not raw:
        return {}
    return sanitize_status_map(raw)


@dataclass(slots=True)
class StatusEffectState:
    """직렬화 가능한 단일 상태이상/버프 런타임 레코드."""

    effect_id: str
    remaining: float
    stacks: int = 1
    power: float = 0.0
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        entry = sanitize_status_entry(
            {
                "effect_id": self.effect_id,
                "remaining": self.remaining,
                "stacks": self.stacks,
                "power": self.power,
                "source": self.source,
            }
        )
        if entry is None:
            raise ValueError(f"유효하지 않은 StatusEffectState입니다: {self.effect_id!r}")
        return {
            "effect_id": entry["effect_id"],
            "remaining": round(entry["remaining"], 4),
            "stacks": entry["stacks"],
            "power": round(entry["power"], 4),
            "source": entry["source"],
        }

    @classmethod
    def from_dict(cls, data: Any) -> StatusEffectState | None:
        entry = sanitize_status_entry(data)
        if entry is None:
            return None
        return cls(
            effect_id=entry["effect_id"],
            remaining=entry["remaining"],
            stacks=entry["stacks"],
            power=entry["power"],
            source=entry["source"],
        )


def sanitize_status_entry(
    raw: Any,
    *,
    expected_id: str | None = None,
) -> dict[str, Any] | None:
    """단일 상태이상 항목을 엄격 살균해 평면 dict로 반환한다(비정상 입력은 None)."""
    fields = _extract_entry_fields(raw)
    if fields is None:
        return None

    exp_norm: str | None = None
    if expected_id is not None:
        exp_norm = _normalize_effect_id(expected_id)
        if exp_norm is None:
            return None

    raw_eid = fields.get("effect_id")
    if raw_eid is None:
        eid = exp_norm
    else:
        eid = _normalize_effect_id(raw_eid)
        if eid is None:
            return None
        if exp_norm is not None and eid != exp_norm:
            return None
    if eid is None:
        return None

    raw_rem = fields.get("remaining")
    if not _is_finite_real(raw_rem):
        return None
    remaining = float(raw_rem)
    if remaining <= 0.0:
        return None
    remaining = min(MAX_STATUS_DURATION, remaining)

    raw_stacks = fields.get("stacks", 1)
    if isinstance(raw_stacks, bool) or not isinstance(raw_stacks, (int, float)):
        return None
    if isinstance(raw_stacks, float):
        if not math.isfinite(raw_stacks) or not raw_stacks.is_integer():
            return None
        stacks_int = int(raw_stacks)
    else:
        stacks_int = int(raw_stacks)
    if stacks_int <= 0:
        return None
    stacks = min(MAX_STATUS_STACKS[eid], stacks_int)

    raw_power = fields.get("power", 0.0)
    if not _is_finite_real(raw_power):
        return None
    power = float(raw_power)
    if power < 0.0:
        return None
    power = min(MAX_STATUS_POWER, power)
    if eid == STATUS_SHIELD and power <= 0.0:
        return None

    source = _sanitize_source(fields.get("source", ""))
    return {
        "effect_id": eid,
        "remaining": remaining,
        "stacks": stacks,
        "power": power,
        "source": source,
    }


def sanitize_status_map(raw: Any) -> dict[str, dict[str, Any]]:
    """세이브/로드(`v4`) 및 런타임 입력용 상태이상 맵 살균 함수."""
    out: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict):
        for key, val in raw.items():
            if not isinstance(key, str):
                continue
            entry = sanitize_status_entry(val, expected_id=key)
            if entry is not None:
                out[entry["effect_id"]] = entry
    elif isinstance(raw, (list, tuple)):
        for item in raw:
            entry = sanitize_status_entry(item)
            if entry is not None:
                out[entry["effect_id"]] = entry
    return out


def serialize_status_map(target_or_map: Any) -> dict[str, dict[str, Any]]:
    """대상의 상태이상 맵을 결정론적 JSON 직렬화용 dict로 변환한다."""
    raw = target_or_map if isinstance(target_or_map, (dict, list, tuple)) else getattr(target_or_map, "status_effects", None)
    clean = sanitize_status_map(raw)
    return {
        eid: {
            "effect_id": entry["effect_id"],
            "remaining": round(entry["remaining"], 4),
            "stacks": entry["stacks"],
            "power": round(entry["power"], 4),
            "source": entry["source"],
        }
        for eid, entry in clean.items()
    }


def apply_status(
    target: Any,
    effect_id: str,
    duration: float,
    power: float = 0.0,
    *,
    is_boss: bool = False,
    max_hp: float = 100.0,
    now: float = 0.0,
    source: str = "",
) -> bool:
    """대상에 상태이상 또는 버프를 적용한다. 적용·갱신 시 True, 거부·면역 시 False."""
    eid = _normalize_effect_id(effect_id)
    if eid is None:
        return False
    if not _is_finite_real(duration) or not _is_finite_real(power) or not _is_finite_real(now):
        return False
    dur = float(duration)
    pwr = float(power)
    if dur <= 0.0 or pwr < 0.0:
        return False
    dur = min(MAX_STATUS_DURATION, dur)
    pwr = min(MAX_STATUS_POWER, pwr)

    status_map = _get_mutable_status_map(target)
    if status_map is None:
        return False

    clean_source = _sanitize_source(source)

    # 보스 제어기(CC) 내성 및 치환 규칙 (§2.4)
    if is_boss:
        if eid == STATUS_FREEZE:
            if _get_timer(target, "freeze_immune_timer") > 0.0:
                return False
            _set_timer(target, "freeze_immune_timer", BOSS_FREEZE_IMMUNITY)
            eid = STATUS_CHILL
        elif eid == STATUS_STUN:
            if _get_timer(target, "stun_immune_timer") > 0.0:
                return False
            _set_timer(target, "stun_immune_timer", BOSS_STUN_IMMUNITY)
            dur = min(dur, BOSS_STUN_STAGGER)

    # 보호막: 최대 HP의 50% 상한
    if eid == STATUS_SHIELD:
        if not _is_finite_real(max_hp) or float(max_hp) <= 0.0:
            return False
        cap = min(MAX_STATUS_POWER, float(max_hp) * SHIELD_MAX_HP_RATIO)
        if pwr <= 0.0 or cap <= 0.0:
            return False
        existing = sanitize_status_entry(status_map.get(STATUS_SHIELD), expected_id=STATUS_SHIELD)
        existing_val = existing["power"] if existing is not None else 0.0
        existing_rem = existing["remaining"] if existing is not None else 0.0
        new_val = min(cap, existing_val + pwr)
        if new_val <= 0.0:
            return False
        status_map[STATUS_SHIELD] = {
            "effect_id": STATUS_SHIELD,
            "remaining": max(existing_rem, dur),
            "stacks": 1,
            "power": new_val,
            "source": clean_source or (existing["source"] if existing is not None else ""),
        }
        return True

    # DoT 기본 위력 보정 (power=0.0 생략 호출 시 기본 초당 피해 적용)
    eff_power = pwr if pwr > 0.0 else DEFAULT_STATUS_POWER.get(eid, 0.0)
    max_stacks = MAX_STATUS_STACKS[eid]

    existing = sanitize_status_entry(status_map.get(eid), expected_id=eid)
    if existing is not None:
        new_stacks = min(max_stacks, existing["stacks"] + 1) if max_stacks > 1 else 1
        new_remaining = max(existing["remaining"], dur)
        new_power = max(existing["power"], eff_power)
        new_source = clean_source or existing["source"]
    else:
        new_stacks = 1
        new_remaining = dur
        new_power = eff_power
        new_source = clean_source

    status_map[eid] = {
        "effect_id": eid,
        "remaining": new_remaining,
        "stacks": new_stacks,
        "power": new_power,
        "source": new_source,
    }

    # chill <-> 기존 slow_timer 통합 동기화
    if eid == STATUS_CHILL and hasattr(target, "slow_timer"):
        cur_slow = _get_timer(target, "slow_timer")
        _set_timer(target, "slow_timer", max(cur_slow, new_remaining))

    return True


def tick_statuses(
    target: Any,
    dt: float,
    *,
    defense: float = 0.0,
    is_boss: bool = False,
) -> tuple[float, list[str]]:
    """대상 상태이상 타이머·내성 타이머·DoT 피해를 갱신해 (dot_damage, expired_ids)를 반환한다."""
    del is_boss
    if not _is_finite_real(dt):
        return 0.0, []
    dt_f = float(dt)
    if dt_f <= 0.0:
        return 0.0, []
    dt_f = min(dt_f, _MAX_TICK_DT)

    # 보스 제어기 내성 타이머 감쇠
    for immune_attr in ("freeze_immune_timer", "stun_immune_timer"):
        if hasattr(target, immune_attr):
            cur_im = _get_timer(target, immune_attr)
            if cur_im > 0.0:
                _set_timer(target, immune_attr, max(0.0, cur_im - dt_f))

    safe_def = _finite_nonneg(defense, 0.0)
    eff_def = safe_def * defense_multiplier(target)

    status_map = _get_mutable_status_map(target)
    dot_total = 0.0
    expired_ids: list[str] = []

    if status_map is not None:
        for raw_key in list(status_map.keys()):
            if not isinstance(raw_key, str):
                status_map.pop(raw_key, None)
                continue
            entry = sanitize_status_entry(status_map.get(raw_key), expected_id=raw_key)
            if entry is None:
                status_map.pop(raw_key, None)
                continue

            eid = entry["effect_id"]
            rem = entry["remaining"]
            eff_dt = min(dt_f, rem)

            if eid == STATUS_BLEED:
                raw_dot = entry["power"] * entry["stacks"] * eff_dt
                bleed_def = eff_def * (1.0 - BLEED_DEFENSE_IGNORE_RATIO)
                dot_total += raw_dot * (100.0 / (100.0 + bleed_def))
            elif eid == STATUS_BURN:
                dot_total += entry["power"] * eff_dt
            elif eid == STATUS_POISON:
                dot_total += entry["power"] * entry["stacks"] * eff_dt

            new_rem = rem - dt_f
            if new_rem <= 1e-9:
                status_map.pop(raw_key, None)
                expired_ids.append(eid)
            else:
                entry["remaining"] = new_rem
                status_map[eid] = entry

    # 기존 slow_timer 감쇠 및 활성 chill 동기화
    if target is not None and not isinstance(target, dict) and hasattr(target, "slow_timer"):
        cur_slow = _get_timer(target, "slow_timer")
        next_slow = max(0.0, cur_slow - dt_f)
        if status_map is not None and STATUS_CHILL in status_map:
            chill_entry = sanitize_status_entry(status_map.get(STATUS_CHILL), expected_id=STATUS_CHILL)
            if chill_entry is not None:
                next_slow = max(next_slow, chill_entry["remaining"])
        _set_timer(target, "slow_timer", next_slow)

    if not math.isfinite(dot_total) or dot_total < 0.0:
        dot_total = 0.0
    else:
        dot_total = min(_MAX_DOT_DAMAGE, dot_total)

    return dot_total, expired_ids


def absorb_with_shield(target: Any, damage: float) -> tuple[float, float]:
    """보호막(`shield`)으로 피해를 선흡수하고 (remaining_damage, absorbed)를 반환한다."""
    if not _is_finite_real(damage):
        return 0.0, 0.0
    dmg = float(damage)
    if dmg <= 0.0:
        return 0.0, 0.0

    status_map = _get_mutable_status_map(target)
    if status_map is None or STATUS_SHIELD not in status_map:
        return dmg, 0.0

    entry = sanitize_status_entry(status_map.get(STATUS_SHIELD), expected_id=STATUS_SHIELD)
    if entry is None or entry["power"] <= 0.0:
        status_map.pop(STATUS_SHIELD, None)
        return dmg, 0.0

    absorbed = min(dmg, entry["power"])
    remaining_dmg = max(0.0, dmg - absorbed)
    new_shield = entry["power"] - absorbed
    if new_shield <= 1e-6:
        status_map.pop(STATUS_SHIELD, None)
    else:
        entry["power"] = new_shield
        status_map[STATUS_SHIELD] = entry

    return remaining_dmg, absorbed


def cleanse_negative_statuses(target: Any) -> int:
    """부정적 상태이상(`bleed/burn/chill/poison/freeze/stun/armor_break`)을 정화하고 제거 건수를 반환한다."""
    status_map = _get_mutable_status_map(target)
    removed = 0
    if status_map is not None:
        for neg_id in list(NEGATIVE_STATUS_IDS):
            if neg_id in status_map:
                status_map.pop(neg_id, None)
                removed += 1
    if target is not None and not isinstance(target, dict) and hasattr(target, "slow_timer"):
        if _get_timer(target, "slow_timer") > 0.0:
            _set_timer(target, "slow_timer", 0.0)
    return removed


def has_status(target: Any, effect_id: str) -> bool:
    """대상에 지정 상태이상이 활성 상태인지 확인한다."""
    eid = _normalize_effect_id(effect_id)
    if eid is None:
        return False
    return eid in _read_active_map(target)


def get_status(target: Any, effect_id: str) -> dict[str, Any] | None:
    """대상의 지정 상태이상 항목 사본(없으면 None)을 반환한다."""
    eid = _normalize_effect_id(effect_id)
    if eid is None:
        return None
    entry = _read_active_map(target).get(eid)
    return dict(entry) if entry is not None else None


def shield_value(target: Any) -> float:
    """대상의 현재 잔여 보호막 흡수량을 반환한다."""
    entry = _read_active_map(target).get(STATUS_SHIELD)
    return entry["power"] if entry is not None else 0.0


def is_immobilized(target: Any) -> bool:
    """빙결(`freeze`) 또는 기절(`stun`)로 이동·행동이 중단되었는지 반환한다."""
    active = _read_active_map(target)
    return STATUS_FREEZE in active or STATUS_STUN in active


def move_speed_multiplier(target: Any) -> float:
    """상태이상(`freeze/stun/chill/haste`) 및 기존 `slow_timer`를 통합한 이동속도 배율을 반환한다."""
    active = _read_active_map(target)
    if STATUS_FREEZE in active or STATUS_STUN in active:
        return 0.0
    mult = 1.0
    if STATUS_CHILL in active or _get_timer(target, "slow_timer") > 0.0:
        mult *= CHILL_MOVE_MULT
    if STATUS_HASTE in active:
        mult *= HASTE_MOVE_MULT
    return clamp(mult, 0.0, 2.0)


def attack_speed_multiplier(target: Any) -> float:
    """상태이상(`chill/haste`) 및 기존 `slow_timer`를 통합한 공격속도 배율을 반환한다(항상 양수)."""
    active = _read_active_map(target)
    mult = 1.0
    if STATUS_CHILL in active or _get_timer(target, "slow_timer") > 0.0:
        mult *= CHILL_ATK_SPEED_MULT
    if STATUS_HASTE in active:
        mult *= HASTE_ATK_SPEED_MULT
    return clamp(mult, 0.25, 2.0)


def attack_damage_multiplier(target: Any) -> float:
    """화상(`burn`) 등 공격력 변화 배율을 반환한다."""
    active = _read_active_map(target)
    return BURN_ATK_MULT if STATUS_BURN in active else 1.0


def defense_multiplier(target: Any) -> float:
    """방어구 파쇄(`armor_break`) 등 방어력 변화 배율을 반환한다."""
    active = _read_active_map(target)
    return ARMOR_BREAK_DEF_MULT if STATUS_ARMOR_BREAK in active else 1.0


def healing_multiplier(target: Any) -> float:
    """중독(`poison`) 등 회복량 변화 배율을 반환한다."""
    active = _read_active_map(target)
    return POISON_HEAL_MULT if STATUS_POISON in active else 1.0
