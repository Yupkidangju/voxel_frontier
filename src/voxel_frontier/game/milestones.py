"""순수 데이터 기반 프론티어 마일스톤 평가·보상·조회 모듈.

Spec: PROJECT.md §3 #6, §5.2, §5.5
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.data.catalog import MILESTONES, tr
from voxel_frontier.game.bosses import BOSS_IDS

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import MilestoneStatus, SimulationEngine


def _metric_value(sim: SimulationEngine, metric: str) -> int:
    """마일스톤 측정 지표의 현재 누적/보유 값을 계산한다."""
    p = sim.player
    if metric == "wood_gathered":
        return p.wood_gathered
    if metric == "base_stations_placed":
        return sum(1 for st in sim.structures.values() if st.structure_type in ("campfire", "workbench"))
    if metric == "metal_smelted":
        return p.metal_smelted
    if metric == "lifestyle_actions":
        # ko.json 안내 문구("수확 2회 또는 낚시 2회")와 일치하도록 최댓값 사용
        return max(p.crops_harvested, p.fish_caught)
    if metric == "raids_survived":
        return p.raids_survived
    if metric == "landmarks_discovered":
        return len(p.discovered_landmarks)
    if metric == "waypoints_placed":
        return sum(1 for st in sim.structures.values() if st.structure_type == "waypoint_obelisk")
    if metric == "bosses_defeated":
        return len(BOSS_IDS & set(p.defeated_bosses))
    return 0


def evaluate_milestones(sim: SimulationEngine, events: list[GameEvent]) -> list[str]:
    """달성된 미완료 마일스톤을 1회만 보상 지급하고 MILESTONE_COMPLETED 이벤트를 발행한다."""
    newly_completed: list[str] = []
    for mdef in MILESTONES:
        if mdef.milestone_id in sim.player.completed_milestones:
            continue
        if _metric_value(sim, mdef.metric) < mdef.target:
            continue
        # 중복 보상 방지(멱등성)를 위해 보상 지급 전 완료 목록에 먼저 기록
        sim.player.completed_milestones.append(mdef.milestone_id)
        sim.grant_xp(mdef.xp_reward, events)
        if mdef.bonus_item and mdef.bonus_qty > 0:
            left = sim.inventory.add_item(mdef.bonus_item, mdef.bonus_qty)
            if left > 0:
                sim.spawn_drop(mdef.bonus_item, left, sim.player.pos.copy())
        title = tr(mdef.title_key)
        events.append(
            make_event(
                EventKind.MILESTONE_COMPLETED,
                milestone_id=mdef.milestone_id,
                title=title,
                xp=mdef.xp_reward,
                item_id=mdef.bonus_item,
                qty=mdef.bonus_qty,
            )
        )
        events.append(
            make_event(
                EventKind.TOAST,
                text=tr("toast.milestone_completed", title=title, xp=mdef.xp_reward),
            )
        )
        newly_completed.append(mdef.milestone_id)
    return newly_completed


def milestone_progress(sim: SimulationEngine, status_cls: type[Any]) -> list[MilestoneStatus]:
    """마일스톤 진행 목록을 순수 읽기 전용으로 반환한다."""
    completed = set(sim.player.completed_milestones)
    return [
        status_cls(
            milestone_id=mdef.milestone_id,
            title=tr(mdef.title_key),
            hint=tr(mdef.hint_key),
            completed=(mdef.milestone_id in completed),
            xp_reward=mdef.xp_reward,
            bonus_item=mdef.bonus_item,
            bonus_qty=mdef.bonus_qty,
        )
        for mdef in MILESTONES
    ]
