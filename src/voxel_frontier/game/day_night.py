"""낮/노을/밤/새벽 주기 및 야간 습격 웨이브 스케줄러.

Spec: spec.md §9.3 낮/밤 주기 및 습격 규칙
"""

from __future__ import annotations

from dataclasses import dataclass

from voxel_frontier.core.types import DAY_CYCLE_SECONDS, DayPhase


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


@dataclass(slots=True)
class DayNightClock:
    day_number: int = 1
    time_of_day: float = 0.15
    raid_spawned_today: bool = False
    raid_active: bool = False
    raid_damage_taken: float = 0.0

    @property
    def phase(self) -> DayPhase:
        return get_day_phase(self.time_of_day)

    def advance(self, dt: float) -> tuple[bool, bool]:
        """시간을 진행하고 (야간 습격 시작 여부, 새벽 전환 여부) 반환."""
        prev_phase = self.phase
        self.time_of_day += dt / DAY_CYCLE_SECONDS
        if self.time_of_day >= 1.0:
            self.time_of_day -= 1.0
            self.day_number += 1
            self.raid_spawned_today = False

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
