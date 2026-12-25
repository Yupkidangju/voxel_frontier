"""시뮬레이션과 렌더러/오디오/UI 사이의 이벤트 계약.

Spec: spec.md §11 GameEvent, designs.md §6 데이터 연결
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class EventKind(str, Enum):
    """시뮬레이션 이벤트 종류 열거형 (str 호환)."""

    def __str__(self) -> str:
        return self.value

    # 기존 24종 이벤트
    ATTACK_SWING = "attack_swing"
    BLOCK_BROKEN = "block_broken"
    BLOCK_PLACED = "block_placed"
    BOSS_AOE = "boss_aoe"
    BOSS_DEFEATED = "boss_defeated"
    BOSS_SPAWN = "boss_spawn"
    CROP_HARVEST = "crop_harvest"
    DASH = "dash"
    DOOR_TOGGLE = "door_toggle"
    FISHING_BITE = "fishing_bite"
    FISHING_CAST = "fishing_cast"
    FISHING_CATCH = "fishing_catch"
    HIT = "hit"
    LEVEL_UP = "level_up"
    PICKUP = "pickup"
    PLAYER_DEAD = "player_dead"
    PLAYER_HURT = "player_hurt"
    RAID_START = "raid_start"
    SKILL_CAST = "skill_cast"
    TELEPORT = "teleport"
    TOAST = "toast"
    TRAP_TRIGGER = "trap_trigger"
    TURRET_SHOT = "turret_shot"
    VEHICLE_TOGGLE = "vehicle_toggle"
    # 신규 유기적 연계 이벤트 10종
    CONSUME = "consume"
    GRAVESTONE_RECOVERED = "gravestone_recovered"
    STARVATION_WARNING = "starvation_warning"
    DUSK_WARNING = "dusk_warning"
    CRAFT_DONE = "craft_done"
    UPGRADE_DONE = "upgrade_done"
    MILESTONE_COMPLETED = "milestone_completed"
    TROPHY_PLACED = "trophy_placed"
    STRUCTURE_DAMAGED = "structure_damaged"
    VEHICLE_RECLAIMED = "vehicle_reclaimed"


@dataclass(slots=True)
class GameEvent:
    kind: str
    payload: dict[str, Any] = field(default_factory=dict)


def make_event(kind: str | EventKind, /, **payload: Any) -> GameEvent:
    return GameEvent(kind=kind, payload=payload)
