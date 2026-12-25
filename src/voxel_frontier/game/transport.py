"""수송 수단(광산 수레/나룻배), 원자적 회수 및 웨이포인트 순간이동 모듈.

Spec: spec.md §10, PROJECT.md §3 #12, §5.5
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING
import uuid

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.math_utils import camera_to_world_move
from voxel_frontier.core.types import ActionResult, GameMode, InputState, LOAD_RADIUS, StructureInstance, Vec3, WORLD_HEIGHT
from voxel_frontier.data.catalog import tr
from voxel_frontier.game.entities import VehicleEntity
from voxel_frontier.world.physics import collides_aabb, default_solid_query

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import SimulationEngine


VEHICLE_RECLAIM_RANGE: float = 6.0
# SimulationEngine의 플레이어 충돌체 크기와 동일한 값(순환 import 방지용 상수)
_PLAYER_HALF_W: float = 0.31
_PLAYER_HEIGHT: float = 1.75


def can_place_vehicle_at(
    sim: SimulationEngine,
    kind: str,
    target_pos: tuple[int, int, int] | None,
) -> bool:
    """지정 좌표에 광산 수레(철로 위) 또는 나룻배(수면 위)를 배치할 수 있는지 검증한다."""
    if target_pos is None or not sim._in_reach(target_pos):
        return False
    tx, ty, tz = target_pos
    if kind == "minecart":
        return any(
            (tx, ty + dy, tz) in sim.structures
            and sim.structures[(tx, ty + dy, tz)].structure_type == "rail_track"
            for dy in (0, -1, 1)
        )
    if kind == "rowboat":
        return sim.world.is_water(tx, ty, tz) or sim.world.is_water(tx, ty - 1, tz)
    return False


def try_place_vehicle(
    sim: SimulationEngine,
    kind: str,
    target_pos: tuple[int, int, int] | None,
    events: list[GameEvent],
) -> bool:
    """철로 위 광산 수레 또는 물 위 나룻배를 배치한다."""
    if target_pos is None or not sim._in_reach(target_pos):
        events.append(make_event(EventKind.TOAST, text=tr("toast.out_of_range")))
        return False
    tx, ty, tz = target_pos
    if kind == "minecart":
        rail_y = next(
            (
                ty + dy
                for dy in (0, -1, 1)
                if (tx, ty + dy, tz) in sim.structures
                and sim.structures[(tx, ty + dy, tz)].structure_type == "rail_track"
            ),
            None,
        )
        if rail_y is None:
            events.append(make_event(EventKind.TOAST, text=tr("toast.vehicle_need_rail")))
            return False
        pos = Vec3(tx + 0.5, float(rail_y) + 0.1, tz + 0.5)
    else:
        if not can_place_vehicle_at(sim, kind, target_pos):
            events.append(make_event(EventKind.TOAST, text=tr("toast.vehicle_need_water")))
            return False
        wy = ty if sim.world.is_water(tx, ty, tz) else ty - 1
        pos = Vec3(tx + 0.5, float(wy) + 0.85, tz + 0.5)

    if not sim.inventory.consume_slot("hotbar", sim.player.active_hotbar, 1):
        return False
    vid = f"{kind}_{uuid.uuid4().hex[:6]}"
    sim.vehicles[vid] = VehicleEntity(vehicle_id=vid, kind=kind, pos=pos)
    events.append(make_event(EventKind.BLOCK_PLACED, x=tx, y=ty, z=tz, vehicle=kind))
    return True


def dismount_vehicle(sim: SimulationEngine, events: list[GameEvent]) -> bool:
    """탑승 중인 탈것에서 하차하고 VEHICLE_TOGGLE 이벤트를 발행한다."""
    p = sim.player
    vid = p.riding_vehicle_id
    if vid is None:
        return False
    p.riding_vehicle_id = None
    veh = sim.vehicles.get(vid)
    if veh is not None:
        events.append(make_event(EventKind.VEHICLE_TOGGLE, kind=veh.kind, mounted=False))
        events.append(make_event(EventKind.TOAST, text=tr("toast.vehicle_dismount")))
        return True
    return False


def reclaim_vehicle(
    sim: SimulationEngine,
    vehicle_id: str,
    events: list[GameEvent] | None = None,
) -> ActionResult:
    """배치된 탈것을 인벤토리로 원자적으로 회수한다(가득 찬 경우 엔티티 보존)."""
    veh = sim.vehicles.get(vehicle_id)
    if veh is None:
        return ActionResult(False, "toast.out_of_range")
    p = sim.player
    if p.riding_vehicle_id != vehicle_id:
        try:
            dist = math.hypot(veh.pos.x - p.pos.x, veh.pos.y - p.pos.y, veh.pos.z - p.pos.z)
        except (TypeError, ValueError, OverflowError):
            return ActionResult(False, "toast.out_of_range")
        if not (dist <= VEHICLE_RECLAIM_RANGE):
            return ActionResult(False, "toast.out_of_range")

    # 수량 1 추가는 완전 성공(0) 또는 완전 실패(1)이므로 회수 전 공간 검사로 원자성 보장
    leftover = sim.inventory.add_item(veh.kind, 1)
    if leftover > 0:
        return ActionResult(False, "toast.inv_full")

    sim.vehicles.pop(vehicle_id, None)
    if p.riding_vehicle_id == vehicle_id:
        p.riding_vehicle_id = None
        p.vel = Vec3(0.0, 0.0, 0.0)

    ev = make_event(EventKind.VEHICLE_RECLAIMED, vehicle_type=veh.kind, pos=veh.pos.to_list())
    if events is not None:
        events.append(ev)
    else:
        sim._pending_events.append(ev)
    return ActionResult(True, data={"vehicle_id": vehicle_id, "vehicle_type": veh.kind})


def update_vehicle_riding(
    sim: SimulationEngine,
    dt: float,
    inp: InputState,
    events: list[GameEvent],
) -> None:
    """광산 수레·나룻배 탑승 이동 속도와 경로 판정을 갱신한다."""
    del events
    p = sim.player
    veh = sim.vehicles.get(p.riding_vehicle_id or "")
    if veh is None:
        p.riding_vehicle_id = None
        return
    wx, wz = camera_to_world_move(inp.move_forward, inp.move_right, inp.camera_yaw_deg)
    if veh.kind == "minecart":
        spd = 12.5
        nx = veh.pos.x + wx * spd * dt
        nz = veh.pos.z + wz * spd * dt
        bx, by, bz = math.floor(nx), math.floor(veh.pos.y + 0.2), math.floor(nz)
        rail_y: int | None = None
        for dy in (0, 1, -1):
            st = sim.structures.get((bx, by + dy, bz))
            if st is not None and st.structure_type == "rail_track":
                rail_y = by + dy
                break
        if rail_y is not None:
            veh.pos.x = nx
            veh.pos.z = nz
            veh.pos.y = float(rail_y) + 0.1
            if abs(wx) > 0.05 or abs(wz) > 0.05:
                veh.yaw = math.degrees(math.atan2(wx, wz))
    else:
        spd = 10.5
        nx = veh.pos.x + wx * spd * dt
        nz = veh.pos.z + wz * spd * dt
        bx, bz = math.floor(nx), math.floor(nz)
        wy = math.floor(veh.pos.y - 0.1)
        if sim.world.is_water(bx, wy, bz) or sim.world.is_water(bx, wy - 1, bz):
            veh.pos.x = nx
            veh.pos.z = nz
            if abs(wx) > 0.05 or abs(wz) > 0.05:
                veh.yaw = math.degrees(math.atan2(wx, wz))
    p.pos = Vec3(veh.pos.x, veh.pos.y + 0.35, veh.pos.z)
    p.vel = Vec3(0.0, 0.0, 0.0)
    p.on_ground = True


def list_waypoints(sim: SimulationEngine) -> list[StructureInstance]:
    """설치된 모든 웨이포인트 석상 목록을 반환한다."""
    return [
        st for st in sim.structures.values()
        if st.structure_type == "waypoint_obelisk"
    ]


def teleport_to_waypoint(sim: SimulationEngine, struct_id: str) -> tuple[ActionResult, list[GameEvent]]:
    """안전한 착지 지점을 찾아 웨이포인트 석상으로 순간이동한다."""
    events: list[GameEvent] = []
    target = next((st for st in list_waypoints(sim) if st.struct_id == struct_id), None)
    if target is None:
        return ActionResult(False, "toast.out_of_range"), events

    origin = sim.player.pos.to_list()
    sim.player.riding_vehicle_id = None
    sim.player.mining_target = None
    sim.player.mining_progress = 0.0
    sim.player.mining_needed = 0.0
    sim.fishing.active = False
    sim.fishing.phase = "idle"
    sim.fishing.bobber_pos = None

    blocked = sim._blocked_structure_cells()
    is_solid = default_solid_query(sim.world, blocked)
    landing: Vec3 | None = None
    for ox, oz in ((0.0, 1.5), (0.0, -1.5), (1.5, 0.0), (-1.5, 0.0)):
        cand = Vec3(target.x + 0.5 + ox, float(target.y) + 0.05, target.z + 0.5 + oz)
        if not collides_aabb(cand, _PLAYER_HALF_W, _PLAYER_HEIGHT, is_solid):
            landing = cand
            break
    if landing is None:
        for y in range(target.y + 1, WORLD_HEIGHT):
            cand = Vec3(target.x + 0.5, float(y) + 0.05, target.z + 0.5)
            if not collides_aabb(cand, _PLAYER_HALF_W, _PLAYER_HEIGHT, is_solid):
                landing = cand
                break
    if landing is None:
        landing = Vec3(target.x + 0.5, float(WORLD_HEIGHT) + 0.05, target.z + 0.5)

    sim.player.pos = landing
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    added, _ = sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z, load_radius=LOAD_RADIUS)
    sim._populate_chunk_landmarks(added, events)
    sim.mode = GameMode.PLAYING
    events.append(make_event(EventKind.TELEPORT, origin=origin, target=sim.player.pos.to_list()))
    events.append(make_event(EventKind.TOAST, text=tr("toast.teleport_done")))
    return ActionResult(True), events
