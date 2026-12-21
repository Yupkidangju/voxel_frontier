"""전투 수식, 콤보, 부채꼴 판정, 생존/레벨업/낮밤 테스트."""

from voxel_frontier.core.types import DayPhase
from voxel_frontier.game.combat import compute_damage, compute_mine_time, in_melee_arc
from voxel_frontier.game.day_night import DayNightClock, compute_raid_composition, get_day_phase
from voxel_frontier.game.entities import xp_to_next_level


def test_damage_and_mining_formulas():
    assert compute_damage(8, 10, 0, combo_mult=1.0) == 18
    assert compute_damage(8, 10, 100, combo_mult=1.0) == 9
    assert compute_damage(8, 10, 0, combo_mult=1.45, attack_type_mult=1.55) == round(18 * 1.45 * 1.55)
    assert compute_damage(1, 0, 9999) == 1

    # 곡괭이 채굴 효율
    base = compute_mine_time(1.4, 1.0, 1.0)
    fast = compute_mine_time(1.4, 2.3, 2.5)
    assert fast < base


def test_melee_arc_filters_behind_targets():
    assert in_melee_arc(0, 0, 0, 1, 0, 2.0, 2.5, 120.0) is True
    assert in_melee_arc(0, 0, 0, 1, 0, -2.0, 2.5, 120.0) is False
    assert in_melee_arc(0, 0, 0, 1, 0, 3.5, 2.5, 120.0) is False


def test_day_night_cycle_and_raid_trigger():
    assert get_day_phase(0.15) == DayPhase.DAY
    assert get_day_phase(0.60) == DayPhase.DUSK
    assert get_day_phase(0.75) == DayPhase.NIGHT
    assert get_day_phase(0.95) == DayPhase.DAWN

    clock = DayNightClock(day_number=1, time_of_day=0.64)
    raid, dawn = clock.advance(6.0)
    assert raid is True
    assert dawn is False
    assert compute_raid_composition(1) == ["slime", "goblin"]
    assert len(compute_raid_composition(3)) == 5
    assert "rock_golem" in compute_raid_composition(3)


def test_xp_curve_increases_monotonically():
    vals = [xp_to_next_level(lv) for lv in range(1, 8)]
    assert vals == sorted(vals)
    assert vals[0] == 80
