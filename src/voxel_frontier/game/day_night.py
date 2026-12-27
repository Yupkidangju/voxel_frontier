"""낮/노을/밤/새벽 주기 및 야간 습격 웨이브 스케줄러.

Spec: spec.md §9.3 낮/밤 주기 및 습격 규칙
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from voxel_frontier.core.types import DAY_CYCLE_SECONDS, MAX_DAY_NUMBER, DayPhase, _finite_float, _safe_int


def get_day_phase(time_of_day: float) -> DayPhase:
    t = time_of_day % 1.0
    if t < 0.55:
        return DayPhase.DAY
    if t < 0.65:
        return DayPhase.DUSK
    if t < 0.90:
        return DayPhase.NIGHT
    return DayPhase.DAWN


def compute_raid_composition(day_number: int) -> list[str]:
    if day_number <= 1:
        return ["slime", "goblin"]
    count = min(10, 2 + day_number)
    wave: list[str] = []
    for i in range(count):
        if day_number >= 3 and i == count - 1:
            wave.append("rock_golem")
        elif day_number >= 4 and i == count - 2:
            wave.append("crystal_wisp")
        elif day_number >= 6 and i == count - 4:
            wave.append("crystal_wisp")
        elif i % 3 == 2:
            wave.append("wolf")
        else:
            wave.append("goblin")
    return wave


def compute_ambient_rgb(time_of_day: float) -> tuple[float, float, float, float]:
    """(r, g, b, sun_intensity) 반환."""
    t = time_of_day % 1.0
    if t < 0.55:
        return (0.49, 0.78, 0.95, 1.0)
    if t < 0.65:
        p = (t - 0.55) / 0.10
        return (
            0.49 + (0.90 - 0.49) * p,
            0.78 + (0.56 - 0.78) * p,
            0.95 + (0.37 - 0.95) * p,
            1.0 - 0.40 * p,
        )
    if t < 0.90:
        if t < 0.70:
            p = (t - 0.65) / 0.05
            return (
                0.90 + (0.08 - 0.90) * p,
                0.56 + (0.11 - 0.56) * p,
                0.37 + (0.21 - 0.37) * p,
                0.60 - 0.30 * p,
            )
        return (0.08, 0.11, 0.21, 0.30)
    p = (t - 0.90) / 0.10
    return (
        0.08 + (0.49 - 0.08) * p,
        0.11 + (0.78 - 0.11) * p,
        0.21 + (0.95 - 0.21) * p,
        0.30 + 0.70 * p,
    )


def _coerce_bool(val: Any, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, int):
        return val != 0
    return default


def _coerce_day(val: Any) -> int | None:
    parsed = _safe_int(val)
    if parsed is None:
        return None
    return max(1, min(MAX_DAY_NUMBER, parsed))


@dataclass(slots=True)
class DayNightClock:
    day_number: int = 1
    time_of_day: float = 0.15
    raid_spawned_today: bool = False
    raid_active: bool = False
    raid_damage_taken: float = 0.0
    dusk_warned_today: bool = False

    @property
    def phase(self) -> DayPhase:
        return get_day_phase(self.time_of_day)

    def advance(self, dt: float) -> tuple[bool, bool]:
        """시간을 진행하고 (야간 습격 시작 여부, 새벽 전환 여부) 반환."""
        if isinstance(dt, bool):
            return False, False
        try:
            dtf = float(dt)
        except (TypeError, ValueError, OverflowError):
            return False, False
        if not math.isfinite(dtf) or dtf <= 0.0:
            return False, False
        prev_phase = self.phase
        self.time_of_day += dtf / DAY_CYCLE_SECONDS
        if not math.isfinite(self.time_of_day):
            self.time_of_day = 0.0
            return False, False
        if self.time_of_day >= 1.0:
            days = int(self.time_of_day)
            self.time_of_day = self.time_of_day - days
            if not math.isfinite(self.time_of_day) or self.time_of_day >= 1.0 or self.time_of_day < 0.0:
                self.time_of_day = 0.0
            self.day_number = min(MAX_DAY_NUMBER, self.day_number + days)
            self.raid_spawned_today = False
            self.dusk_warned_today = False
        elif self.time_of_day < 0.0:
            tod = self.time_of_day % 1.0
            self.time_of_day = 0.0 if (not math.isfinite(tod) or tod >= 1.0 or tod < 0.0) else tod

        cur_phase = self.phase
        raid_trigger = False
        dawn_trigger = False
        if cur_phase == DayPhase.NIGHT and not self.raid_spawned_today:
            self.raid_spawned_today = True
            self.raid_active = True
            self.raid_damage_taken = 0.0
            raid_trigger = True
        if prev_phase == DayPhase.NIGHT and cur_phase == DayPhase.DAWN:
            self.raid_active = False
            dawn_trigger = True
        return raid_trigger, dawn_trigger

    def advance_to_morning(self) -> int:
        """여관 숙박으로 다음 날 아침(0.08, 낮)으로 시간을 넘긴다(습격 생존·새벽 보너스 미유발)."""
        cur_day = _coerce_day(self.day_number)
        base_day = cur_day if cur_day is not None else 1
        self.day_number = min(MAX_DAY_NUMBER, base_day + 1)
        self.time_of_day = 0.08
        self.raid_active = False
        self.raid_spawned_today = False
        self.raid_damage_taken = 0.0
        self.dusk_warned_today = False
        return self.day_number

    def to_dict(self) -> dict[str, Any]:
        """일차·시각·습격 진행 상태를 직렬화한다."""
        tod = _finite_float(self.time_of_day, 0.0) % 1.0
        if not math.isfinite(tod) or tod >= 1.0 or tod < 0.0:
            tod = 0.0
        dmg = max(0.0, _finite_float(self.raid_damage_taken, 0.0))
        return {
            "day_number": self.day_number,
            "time_of_day": min(0.999999, round(tod, 6)),
            "raid_spawned_today": self.raid_spawned_today,
            "raid_active": self.raid_active,
            "raid_damage_taken": round(dmg, 2),
            "dusk_warned_today": self.dusk_warned_today,
        }

    @classmethod
    def from_dict(cls, data: Any) -> DayNightClock:
        """저장 데이터를 방어적으로 복원한다(손상/비정상 값은 기본값 또는 범위 클램프)."""
        if not isinstance(data, dict):
            return cls()
        day_num = _coerce_day(data.get("day_number"))
        if day_num is None:
            day_num = _coerce_day(data.get("day_count"))
        if day_num is None:
            day_num = 1
        tod = _finite_float(data.get("time_of_day", 0.15), 0.15) % 1.0
        if not math.isfinite(tod) or tod >= 1.0 or tod < 0.0:
            tod = 0.0
        dmg = max(0.0, _finite_float(data.get("raid_damage_taken", 0.0), 0.0))
        return cls(
            day_number=day_num,
            time_of_day=tod,
            raid_spawned_today=_coerce_bool(data.get("raid_spawned_today", False)),
            raid_active=_coerce_bool(data.get("raid_active", False)),
            raid_damage_taken=dmg,
            dusk_warned_today=_coerce_bool(data.get("dusk_warned_today", False)),
        )
