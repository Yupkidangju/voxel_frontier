"""거점 런타임 모듈: 우호 NPC, 거점 발견·안전지대 알림, 포탈 이동 및 여관 휴식.

Spec: PROJECT.md §3 F4, F6, §5.3
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.types import (
    ActionResult,
    BiomeId,
    GameMode,
    Vec3,
    WORLD_HEIGHT,
    _finite_float,
)
from voxel_frontier.data.catalog import ENEMIES, STRUCTURES, get_mob_physics, tr
from voxel_frontier.game import transport
from voxel_frontier.game.entities import NpcEntity
from voxel_frontier.game.status import cleanse_negative_statuses
from voxel_frontier.world.physics import (
    collides_aabb,
    compute_submersion,
    default_solid_query,
    is_in_water,
)
from voxel_frontier.world.settlements import SettlementPlan, SettlementRecord

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import SimulationEngine


PORTAL_INTERACT_RADIUS: float = 4.8
INN_INTERACT_RADIUS: float = 4.8
SHOP_INTERACT_RADIUS: float = 5.0
INTERACT_FACILITY_RADIUS: float = 4.2
INTERACT_NPC_RADIUS: float = 3.8
PORTAL_COOLDOWN_SEC: float = 1.5
SAFE_ZONE_TOAST_COOLDOWN_SEC: float = 2.0
DISCOVERY_MIN_RADIUS: float = 22.0
DISCOVERY_MARGIN: float = 4.0
_PLAYER_HALF_W: float = 0.31
_PLAYER_HEIGHT: float = 1.75
_MAX_SETTLEMENT_COORD: float = 1e7
_CRAFTING_STATION_KINDS: frozenset[str] = frozenset({
    "workbench",
    "furnace",
    "cooking_pot",
    "alchemy_bench",
})


@dataclass(frozen=True, slots=True)
class PortalInfo:
    """도시·마을 포탈 목록 조회 항목."""

    settlement_id: str
    kind: str  # "city" | "village"
    name: str
    biome: BiomeId
    x: int
    y: int
    z: int
    distance: float
    discovered: bool
    is_current: bool


@dataclass(frozen=True, slots=True)
class SettlementSummary:
    """거점 목록·나침반 조회용 요약 항목."""

    settlement_id: str
    kind: str  # "city" | "village" | "inn"
    name: str
    biome: BiomeId
    center_x: int
    center_z: int
    safe_radius: float
    distance: float
    discovered: bool
    has_portal: bool
    has_shop: bool
    has_inn: bool


@dataclass(frozen=True, slots=True)
class SettlementInteractCandidate:
    """nearest_interactable과 interact_nearest가 공유하는 거점 상호작용 후보."""

    target_kind: str  # "shop" | "inn" | "portal" | "station" | "npc"
    settlement_id: str
    label: str
    distance: float
    station_tab: str | None = None
    station_type: str | None = None
    npc_id: str | None = None


def _is_finite_real_y(v: object) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        fv = float(v)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(fv) and abs(fv) <= _MAX_SETTLEMENT_COORD


def _is_finite_positive_real(v: object) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        fv = float(v)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(fv) and fv > 0.0


def _is_finite_coord(x: object, z: object) -> bool:
    if isinstance(x, bool) or isinstance(z, bool):
        return False
    if not isinstance(x, (int, float)) or not isinstance(z, (int, float)):
        return False
    try:
        fx, fz = float(x), float(z)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(fx) and math.isfinite(fz) and max(abs(fx), abs(fz)) <= _MAX_SETTLEMENT_COORD


def hydrate_npcs(plan: SettlementPlan) -> dict[str, NpcEntity]:
    """SettlementPlan의 모든 NPC 청사진을 결정론적 순서의 NpcEntity 딕셔너리로 생성한다."""
    npcs: dict[str, NpcEntity] = {}
    for rec in plan.settlements:
        for bp in rec.npcs:
            npcs[bp.npc_id] = NpcEntity(
                npc_id=bp.npc_id,
                settlement_id=bp.settlement_id,
                role=bp.role,
                name_key=bp.name_key,
                pos=Vec3(float(bp.x), float(bp.y), float(bp.z)),
                yaw=float(bp.yaw),
                facility_kind=bp.facility_kind,
            )
    return npcs


def _make_summary(rec: SettlementRecord, dist: float, discovered_set: set[str]) -> SettlementSummary:
    return SettlementSummary(
        settlement_id=rec.settlement_id,
        kind=rec.kind,
        name=rec.name,
        biome=rec.biome,
        center_x=rec.center_x,
        center_z=rec.center_z,
        safe_radius=rec.safe_radius,
        distance=float(dist),
        discovered=(rec.settlement_id in discovered_set),
        has_portal=rec.has_portal,
        has_shop=rec.has_shop,
        has_inn=rec.has_inn,
    )


def list_settlements(sim: SimulationEngine) -> list[SettlementSummary]:
    """모든 거점을 플레이어로부터의 거리순(동률 시 ID순)으로 반환한다."""
    plan = sim.world.settlement_plan
    p = sim.player.pos
    px, pz = (float(p.x), float(p.z)) if _is_finite_coord(p.x, p.z) else (0.0, 0.0)
    discovered = set(sim.player.discovered_settlements)
    items: list[SettlementSummary] = []
    for rec in plan.settlements:
        dist = math.hypot(float(rec.center_x) - px, float(rec.center_z) - pz)
        items.append(_make_summary(rec, dist, discovered))
    items.sort(key=lambda s: (s.distance, s.settlement_id))
    return items


def nearest_settlement(
    sim: SimulationEngine,
    kind: str | None = None,
) -> SettlementSummary | None:
    """지정 종류(또는 전체) 중 가장 가까운 거점 요약을 반환한다."""
    p = sim.player.pos
    if not _is_finite_coord(p.x, p.z):
        return None
    found = sim.world.settlement_plan.nearest_settlement(float(p.x), float(p.z), kind=kind)  # type: ignore[arg-type]
    if found is None:
        return None
    rec, dist = found
    return _make_summary(rec, dist, set(sim.player.discovered_settlements))


def update_settlement_discovery(sim: SimulationEngine, events: list[GameEvent]) -> None:
    """거점 근접 자동 발견 및 안전지대 진입·이탈 스로틀 토스트를 처리한다."""
    p = sim.player
    if not _is_finite_coord(p.pos.x, p.pos.z):
        return
    px, pz = float(p.pos.x), float(p.pos.z)
    plan = sim.world.settlement_plan

    for rec in plan.settlements:
        if rec.settlement_id in p.discovered_settlements:
            continue
        disc_r = max(rec.safe_radius + DISCOVERY_MARGIN, DISCOVERY_MIN_RADIUS)
        if math.hypot(px - float(rec.center_x), pz - float(rec.center_z)) <= disc_r:
            p.discovered_settlements.append(rec.settlement_id)
            events.append(make_event(EventKind.TOAST, text=tr("toast.settlement_discovered", name=rec.name)))

    cur_rec = plan.safe_zone_at(px, pz)
    cur_id = cur_rec.settlement_id if cur_rec is not None else None
    if cur_id != sim._last_safe_zone_id:
        sim._last_safe_zone_id = cur_id
        if _finite_float(sim._safe_zone_toast_cd, 0.0) <= 0.0:
            if cur_rec is not None:
                events.append(make_event(EventKind.TOAST, text=tr("toast.safe_zone_enter", name=cur_rec.name)))
            else:
                events.append(make_event(EventKind.TOAST, text=tr("toast.safe_zone_leave")))
            sim._safe_zone_toast_cd = SAFE_ZONE_TOAST_COOLDOWN_SEC


def _dist_to_settlement_facility(
    sim: SimulationEngine,
    rec: SettlementRecord,
    kind: str,
) -> float:
    """플레이어와 지정 거점 내 특정 시설(portal/shop/inn) 또는 담당 NPC까지의 최단 3D 거리를 계산한다."""
    p = sim.player.pos
    if not (_is_finite_coord(p.x, p.z) and _is_finite_real_y(p.y)):
        return math.inf
    px, py, pz = float(p.x), float(p.y), float(p.z)
    best = math.inf

    for fac in rec.facilities:
        if fac.kind == kind:
            d = math.hypot((fac.x + 0.5) - px, float(fac.y) - py, (fac.z + 0.5) - pz)
            if d < best:
                best = d

    if kind == "portal" and rec.portal_pos is not None:
        ppx, ppy, ppz = rec.portal_pos
        d = math.hypot((ppx + 0.5) - px, float(ppy) - py, (ppz + 0.5) - pz)
        if d < best:
            best = d

    if kind == "inn":
        rx, ry, rz = rec.inn_respawn_pos
        d = math.hypot(float(rx) - px, float(ry) - py, float(rz) - pz)
        if d < best:
            best = d

    for npc in sim.npcs.values():
        if npc.settlement_id == rec.settlement_id and npc.facility_kind == kind:
            if not (_is_finite_coord(npc.pos.x, npc.pos.z) and _is_finite_real_y(npc.pos.y)):
                continue
            d = math.hypot(float(npc.pos.x) - px, float(npc.pos.y) - py, float(npc.pos.z) - pz)
            if d < best:
                best = d

    return best


def find_nearby_facility(
    sim: SimulationEngine,
    kind: str,
    max_dist: float,
) -> tuple[SettlementRecord, float] | None:
    """지정 시설(portal/shop/inn) 중 max_dist 이내 가장 가까운 거점과 거리를 반환한다."""
    if not _is_finite_positive_real(max_dist):
        return None
    md = min(float(max_dist), _MAX_SETTLEMENT_COORD)
    p = sim.player.pos
    if not (_is_finite_coord(p.x, p.z) and _is_finite_real_y(p.y)):
        return None
    plan = sim.world.settlement_plan
    best_rec: SettlementRecord | None = None
    best_d = md + 1e-6

    for rec in plan.settlements:
        if kind == "portal" and (not rec.has_portal or rec.portal_pos is None):
            continue
        if kind == "shop" and not rec.has_shop:
            continue
        if kind == "inn" and not rec.has_inn:
            continue
        d = _dist_to_settlement_facility(sim, rec, kind)
        if d <= md and d < best_d:
            best_d = d
            best_rec = rec

    if best_rec is None:
        return None
    return (best_rec, best_d)


def list_portals(sim: SimulationEngine) -> list[PortalInfo]:
    """포탈이 설치된 모든 도시·마을 목록을 거리순으로 반환한다(길가 여관 제외)."""
    plan = sim.world.settlement_plan
    p = sim.player.pos
    px, pz = (float(p.x), float(p.z)) if _is_finite_coord(p.x, p.z) else (0.0, 0.0)
    discovered = set(sim.player.discovered_settlements)

    current_sid: str | None = None
    active_sid = getattr(sim, "active_settlement_id", None)
    if (
        sim.mode == GameMode.PORTAL
        and isinstance(active_sid, str)
        and active_sid in plan.settlement_by_id
        and plan.settlement_by_id[active_sid].has_portal
    ):
        current_sid = active_sid
    else:
        near = find_nearby_facility(sim, "portal", PORTAL_INTERACT_RADIUS)
        if near is not None:
            current_sid = near[0].settlement_id
        else:
            cur_sz = plan.safe_zone_at(px, pz)
            if cur_sz is not None and cur_sz.has_portal:
                current_sid = cur_sz.settlement_id

    out: list[PortalInfo] = []
    for rec in plan.list_portal_settlements():
        if rec.portal_pos is None:
            continue
        tx, ty, tz = rec.portal_pos
        dist = math.hypot((tx + 0.5) - px, (tz + 0.5) - pz)
        out.append(
            PortalInfo(
                settlement_id=rec.settlement_id,
                kind=rec.kind,
                name=rec.name,
                biome=rec.biome,
                x=tx,
                y=ty,
                z=tz,
                distance=dist,
                discovered=(rec.settlement_id in discovered),
                is_current=(rec.settlement_id == current_sid),
            )
        )
    out.sort(key=lambda info: (info.distance, info.settlement_id))
    return out


def _evict_monsters_from_safe_zone(sim: SimulationEngine, rec: SettlementRecord) -> None:
    """목적지 안전지대 내부에 걸쳐 있는 몬스터·보스를 즉시 반경 바깥으로 밀어낸다."""
    cand_angles = (0.0, 0.26, -0.26, 0.52, -0.52, 0.78, -0.78, 1.05, -1.05, 1.57, -1.57, 2.35, -2.35, math.pi)
    plan = sim.world.settlement_plan
    is_solid = None
    for mob in sim.monsters:
        if not _is_finite_coord(mob.pos.x, mob.pos.z):
            continue
        edef = ENEMIES.get(mob.enemy_id)
        if edef is None:
            continue
        half_w = min(0.95, max(0.36, edef.size[0] * 0.36)) if edef.is_boss else 0.36
        height = float(edef.size[1])
        _, _, motion_style = get_mob_physics(mob.enemy_id)
        dx = float(mob.pos.x) - float(rec.center_x)
        dz = float(mob.pos.z) - float(rec.center_z)
        dist = math.hypot(dx, dz)
        min_r = rec.safe_radius + half_w + 0.5
        if dist > min_r:
            continue

        if is_solid is None:
            is_solid = default_solid_query(sim.world, sim._blocked_structure_cells())

        ux, uz = (dx / dist, dz / dist) if (math.isfinite(dist) and dist > 1e-6) else (1.0, 0.0)
        push_r = rec.safe_radius + half_w + 1.5
        base_ang = math.atan2(uz, ux)
        nx = float(rec.center_x) + ux * push_r
        nz = float(rec.center_z) + uz * push_r
        chosen_sy = sim.world.get_terrain_surface_y(math.floor(nx), math.floor(nz))
        max_y = float(WORLD_HEIGHT) - height - 0.5

        clear_y: float | None = None
        if motion_style != "hover":
            first_dry: tuple[float, float, int] | None = None
            for da in cand_angles:
                ang = base_ang + da
                cx = float(rec.center_x) + math.cos(ang) * push_r
                cz = float(rec.center_z) + math.sin(ang) * push_r
                if plan.is_in_safe_zone(cx, cz):
                    continue
                bx, bz = math.floor(cx), math.floor(cz)
                sy = sim.world.get_terrain_surface_y(bx, bz)
                if sy >= 1 and not sim.world.is_water(bx, sy, bz):
                    if first_dry is None:
                        first_dry = (cx, cz, sy)
                    for dy in (0, 1, 2, 3, 4):
                        cand_y = max(1.0, min(max_y, float(sy + dy) + 0.05))
                        if not collides_aabb(Vec3(cx, cand_y, cz), half_w, height, is_solid):
                            nx, nz, chosen_sy = cx, cz, sy
                            clear_y = cand_y
                            break
                    if clear_y is not None:
                        break
            if clear_y is None and first_dry is not None:
                nx, nz, chosen_sy = first_dry

        if motion_style == "hover":
            base_hover = 0.95 if edef.is_boss else 0.65
            cur_y = float(mob.pos.y) if _is_finite_real_y(mob.pos.y) else float(chosen_sy)
            ny = max(1.0, min(max_y, max(cur_y, float(chosen_sy) + base_hover)))
        elif clear_y is not None:
            ny = clear_y
        else:
            ny = max(1.0, min(max_y, float(chosen_sy) + 0.05))
            for dy in (0, 1, 2, 3, 4):
                cand_y = max(1.0, min(max_y, float(chosen_sy + dy) + 0.05))
                if not collides_aabb(Vec3(nx, cand_y, nz), half_w, height, is_solid):
                    ny = cand_y
                    break
        mob.pos = Vec3(nx, ny, nz)
        mob.vel = Vec3(0.0, 0.0, 0.0)
        mob.kb_vel_x = 0.0
        mob.kb_vel_z = 0.0
        mob.telegraph_timer = 0.0
        mob.telegraph_radius = 0.0


def teleport_to_portal(
    sim: SimulationEngine,
    settlement_id: str,
    events: list[GameEvent] | None = None,
) -> tuple[ActionResult, list[GameEvent]]:
    """도시·마을 포탈 간 무료(0G) 차원 이동을 수행한다."""
    evs = events if events is not None else []
    if sim.mode not in (GameMode.PLAYING, GameMode.PORTAL):
        return ActionResult(False, "toast.portal_not_nearby"), evs
    if not _is_finite_real_y(sim.player.hp) or float(sim.player.hp) <= 0.0:
        return ActionResult(False, "toast.portal_not_nearby"), evs

    plan = sim.world.settlement_plan
    if not isinstance(settlement_id, str) or not settlement_id.strip():
        return ActionResult(False, "toast.portal_invalid_dest"), evs
    sid = settlement_id.strip()
    target = plan.settlement_by_id.get(sid)
    if target is None or not target.has_portal or target.portal_pos is None:
        return ActionResult(False, "toast.portal_invalid_dest"), evs

    p = sim.player
    near = find_nearby_facility(sim, "portal", PORTAL_INTERACT_RADIUS)
    src_rec: SettlementRecord | None = near[0] if near is not None else None
    if src_rec is None and sim.mode == GameMode.PORTAL:
        active_sid = getattr(sim, "active_settlement_id", None)
        if isinstance(active_sid, str) and active_sid:
            active_rec = plan.settlement_by_id.get(active_sid)
            cur_sz = plan.safe_zone_at(p.pos.x, p.pos.z) if _is_finite_coord(p.pos.x, p.pos.z) else None
            if (
                active_rec is not None
                and active_rec.has_portal
                and cur_sz is not None
                and cur_sz.settlement_id == active_rec.settlement_id
            ):
                src_rec = active_rec

    if src_rec is None:
        return ActionResult(False, "toast.portal_not_nearby"), evs

    tx, ty, tz = target.portal_pos
    if (
        src_rec.settlement_id == target.settlement_id
        or (
            _is_finite_coord(p.pos.x, p.pos.z)
            and math.hypot((tx + 0.5) - float(p.pos.x), (tz + 0.5) - float(p.pos.z)) <= PORTAL_INTERACT_RADIUS
        )
    ):
        return ActionResult(False, "toast.portal_same_dest"), evs

    if _finite_float(sim._portal_cooldown, 0.0) > 0.0:
        return ActionResult(False, "toast.portal_cooldown"), evs

    transport._teleport_player_to(
        sim,
        tx,
        ty,
        tz,
        evs,
        toast_text=tr("toast.portal_done", name=target.name),
        extra_payload={"portal_id": target.settlement_id, "settlement_id": target.settlement_id},
        prefer_center=True,
    )

    sim._portal_cooldown = PORTAL_COOLDOWN_SEC
    sim.active_settlement_id = None
    sim._last_safe_zone_id = target.settlement_id
    if target.settlement_id not in p.discovered_settlements:
        p.discovered_settlements.append(target.settlement_id)
    p.out_of_combat_timer = max(5.0, _finite_float(p.out_of_combat_timer, 5.0))
    p.combo_step = 0
    p.combo_timer = 0.0
    p.attack_cooldown = 0.0
    _evict_monsters_from_safe_zone(sim, target)

    return ActionResult(True, data={"settlement_id": target.settlement_id, "name": target.name}), evs


def rest_at_inn(
    sim: SimulationEngine,
    settlement_id: str | None = None,
    *,
    advance_to_morning: bool = False,
    events: list[GameEvent] | None = None,
) -> tuple[ActionResult, list[GameEvent]]:
    """도시·마을·길가 여관에서 무료(0G) 휴식·귀환지 등록 및 선택적 아침 숙박을 수행한다."""
    evs = events if events is not None else []
    if sim.mode not in (GameMode.PLAYING, GameMode.INN):
        return ActionResult(False, "toast.inn_not_nearby"), evs
    if not _is_finite_real_y(sim.player.hp) or float(sim.player.hp) <= 0.0:
        return ActionResult(False, "toast.inn_not_nearby"), evs

    plan = sim.world.settlement_plan
    p = sim.player
    cur_sz = plan.safe_zone_at(p.pos.x, p.pos.z) if _is_finite_coord(p.pos.x, p.pos.z) else None
    rec: SettlementRecord | None = None

    if settlement_id is not None:
        if not isinstance(settlement_id, str) or not settlement_id.strip():
            return ActionResult(False, "toast.inn_not_nearby"), evs
        cand = plan.settlement_by_id.get(settlement_id.strip())
        if cand is None or not cand.has_inn:
            return ActionResult(False, "toast.inn_not_nearby"), evs
        in_range = _dist_to_settlement_facility(sim, cand, "inn") <= INN_INTERACT_RADIUS
        in_modal_safe = (
            sim.mode == GameMode.INN
            and sim.active_settlement_id == cand.settlement_id
            and cur_sz is not None
            and cur_sz.settlement_id == cand.settlement_id
        )
        if not (in_range or in_modal_safe):
            return ActionResult(False, "toast.inn_not_nearby"), evs
        rec = cand
    else:
        near = find_nearby_facility(sim, "inn", INN_INTERACT_RADIUS)
        if near is not None:
            rec = near[0]
        elif sim.mode == GameMode.INN and isinstance(sim.active_settlement_id, str) and sim.active_settlement_id:
            cand = plan.settlement_by_id.get(sim.active_settlement_id)
            if (
                cand is not None
                and cand.has_inn
                and cur_sz is not None
                and cur_sz.settlement_id == cand.settlement_id
            ):
                rec = cand
        if rec is None:
            return ActionResult(False, "toast.inn_not_nearby"), evs

    if p.riding_vehicle_id is not None:
        veh = sim.vehicles.get(p.riding_vehicle_id)
        if veh is not None:
            veh.vel_x = 0.0
            veh.vel_z = 0.0
            veh.speed = 0.0
            transport.dismount_vehicle(sim, evs)
        else:
            p.riding_vehicle_id = None
    clear_mining = getattr(sim, "_clear_mining", None)
    if callable(clear_mining):
        clear_mining()
    else:
        p.mining_target = None
        p.mining_progress = 0.0
        p.mining_needed = 0.0
    fishing = getattr(sim, "fishing", None)
    reset_fishing = getattr(fishing, "reset", None)
    if callable(reset_fishing):
        reset_fishing()
    p.vel = Vec3(0.0, 0.0, 0.0)
    reset_kin = getattr(sim, "_reset_player_kinematics", None)
    if callable(reset_kin):
        reset_kin()
    if _is_finite_coord(p.pos.x, p.pos.z) and _is_finite_real_y(p.pos.y):
        submersion, _ = compute_submersion(p.pos, _PLAYER_HEIGHT, sim.world)
        p.swim_submersion = submersion
        p.in_water = (submersion > 0.08) or is_in_water(p.pos, _PLAYER_HEIGHT, sim.world)

    p.hp = sim.effective_max_hp()
    eff_max_stamina_fn = getattr(sim, "effective_max_stamina", None)
    p.stamina = eff_max_stamina_fn() if callable(eff_max_stamina_fn) else p.max_stamina
    p.hunger = p.max_hunger
    cleanse_negative_statuses(p)
    sim._starvation_warn_cd = 0.0
    p.out_of_combat_timer = max(5.0, _finite_float(p.out_of_combat_timer, 5.0))

    rx, ry, rz = rec.inn_respawn_pos
    sim.world.get_surface_y(math.floor(rx), math.floor(rz))
    is_solid = default_solid_query(sim.world, sim._blocked_structure_cells())
    safe_anchor: Vec3 | None = None
    cand_anchor = Vec3(float(rx), float(ry), float(rz))
    if not collides_aabb(cand_anchor, _PLAYER_HALF_W, _PLAYER_HEIGHT, is_solid):
        safe_anchor = cand_anchor
    else:
        for y in range(max(1, math.floor(ry)), WORLD_HEIGHT):
            probe = Vec3(float(rx), float(y) + 0.05, float(rz))
            if not collides_aabb(probe, _PLAYER_HALF_W, _PLAYER_HEIGHT, is_solid):
                safe_anchor = probe
                break
    if safe_anchor is None:
        sy = sim.world.get_surface_y(math.floor(rx), math.floor(rz))
        safe_anchor = Vec3(float(rx), float(sy) + 0.05, float(rz))
    p.respawn_anchor = safe_anchor

    if rec.settlement_id not in p.discovered_settlements:
        p.discovered_settlements.append(rec.settlement_id)

    sleep_morning = bool(advance_to_morning)
    if sleep_morning:
        sim.clock.advance_to_morning()
        sim._raid_sheltered_in_safe_zone = False
        sim.monsters = [
            m
            for m in sim.monsters
            if not m.is_raider or (m.enemy_id in ENEMIES and ENEMIES[m.enemy_id].is_boss)
        ]
        evs.append(
            make_event(
                EventKind.TOAST,
                text=tr("toast.inn_slept_morning", name=rec.name, day=sim.clock.day_number),
            )
        )
    else:
        evs.append(make_event(EventKind.TOAST, text=tr("toast.inn_rested", name=rec.name)))

    if sim.mode == GameMode.INN:
        sim.mode = GameMode.PLAYING
        sim.active_settlement_id = None

    return (
        ActionResult(
            True,
            data={
                "settlement_id": rec.settlement_id,
                "name": rec.name,
                "advanced_morning": sleep_morning,
                "day_number": sim.clock.day_number,
            },
        ),
        evs,
    )


def npc_greeting_key(npc: NpcEntity, sim: SimulationEngine) -> str:
    """NPC 역할에 대응하는 ko.json 인사말 키를 반환한다."""
    del sim
    role = npc.role
    if role == "shopkeeper":
        return "toast.npc_greet_shopkeeper"
    if role == "innkeeper":
        return "toast.npc_greet_innkeeper"
    if role == "portal_keeper":
        return "toast.npc_greet_portal_keeper"
    if role == "guard":
        return "toast.npc_greet_guard"
    return "toast.npc_greet_villager"


def npc_greeting_text(npc: NpcEntity, sim: SimulationEngine) -> str:
    """정적 tr() 호출로 NPC 인사말 텍스트를 반환한다(AST 검증 안전)."""
    key = npc_greeting_key(npc, sim)
    if key == "toast.npc_greet_shopkeeper":
        return tr("toast.npc_greet_shopkeeper")
    if key == "toast.npc_greet_innkeeper":
        return tr("toast.npc_greet_innkeeper")
    if key == "toast.npc_greet_portal_keeper":
        return tr("toast.npc_greet_portal_keeper")
    if key == "toast.npc_greet_guard":
        return tr("toast.npc_greet_guard")
    return tr("toast.npc_greet_villager")


def find_nearest_settlement_interactable(
    sim: SimulationEngine,
    max_dist: float,
) -> SettlementInteractCandidate | None:
    """플레이어 주변의 가장 가까운 거점 시설·공용 제작대·우호 NPC 상호작용 후보를 반환한다."""
    if not _is_finite_positive_real(max_dist):
        return None
    md = min(float(max_dist), _MAX_SETTLEMENT_COORD)
    p = sim.player.pos
    if not (_is_finite_coord(p.x, p.z) and _is_finite_real_y(p.y)):
        return None
    px, py, pz = float(p.x), float(p.y), float(p.z)
    fac_lim = min(INTERACT_FACILITY_RADIUS, md)
    npc_lim = min(INTERACT_NPC_RADIUS, md)
    plan = sim.world.settlement_plan

    best_key: tuple[float, int, str, str] | None = None
    best_cand: SettlementInteractCandidate | None = None

    def _consider(priority: int, cand: SettlementInteractCandidate) -> None:
        nonlocal best_key, best_cand
        k = (cand.distance, priority, cand.settlement_id, cand.target_kind)
        if best_key is None or k < best_key:
            best_key = k
            best_cand = cand

    for rec in plan.settlements:
        if math.hypot(px - float(rec.center_x), pz - float(rec.center_z)) > rec.footprint_radius + md + 4.0:
            continue

        if rec.has_shop:
            d = _dist_to_settlement_facility(sim, rec, "shop")
            if d <= fac_lim:
                _consider(
                    0,
                    SettlementInteractCandidate(
                        target_kind="shop",
                        settlement_id=rec.settlement_id,
                        label=tr("label.interact_shop"),
                        distance=d,
                    ),
                )

        if rec.has_inn:
            d = _dist_to_settlement_facility(sim, rec, "inn")
            if d <= fac_lim:
                _consider(
                    0,
                    SettlementInteractCandidate(
                        target_kind="inn",
                        settlement_id=rec.settlement_id,
                        label=tr("label.interact_inn"),
                        distance=d,
                    ),
                )

        if rec.has_portal and rec.portal_pos is not None:
            d = _dist_to_settlement_facility(sim, rec, "portal")
            if d <= fac_lim:
                _consider(
                    0,
                    SettlementInteractCandidate(
                        target_kind="portal",
                        settlement_id=rec.settlement_id,
                        label=tr("label.interact_portal"),
                        distance=d,
                    ),
                )

        if rec.has_shop:
            for fac in rec.facilities:
                if fac.kind not in _CRAFTING_STATION_KINDS:
                    continue
                sdef = STRUCTURES.get(fac.kind)
                if sdef is None:
                    continue
                d = math.hypot((fac.x + 0.5) - px, float(fac.y) - py, (fac.z + 0.5) - pz)
                if d <= npc_lim:
                    _consider(
                        1,
                        SettlementInteractCandidate(
                            target_kind="station",
                            settlement_id=rec.settlement_id,
                            label=tr(sdef.name_key),
                            distance=d,
                            station_tab=sdef.craft_category,
                            station_type=fac.kind,
                        ),
                    )

    for npc in sim.npcs.values():
        if npc.facility_kind:
            continue
        if not (_is_finite_coord(npc.pos.x, npc.pos.z) and _is_finite_real_y(npc.pos.y)):
            continue
        d = math.hypot(float(npc.pos.x) - px, float(npc.pos.y) - py, float(npc.pos.z) - pz)
        if d <= npc_lim:
            _consider(
                2,
                SettlementInteractCandidate(
                    target_kind="npc",
                    settlement_id=npc.settlement_id,
                    label=tr(npc.name_key),
                    distance=d,
                    npc_id=npc.npc_id,
                ),
            )

    return best_cand
