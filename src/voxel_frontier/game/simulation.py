"""헤드리스 통합 시뮬레이션 코디네이터 (렌더링/엔진 비의존).

도메인별 하위 모듈(persistence, landmarks, lifestyle, defense, transport,
bosses, milestones)을 오케스트레이션하고 읽기 전용 UI 조회 계약을 제공한다.
Spec: spec.md §6, §9, §10, §11, §13, PROJECT.md §5.5
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
import uuid

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.math_utils import camera_to_world_move, clamp, floor_div_mod, normalize_2d
from voxel_frontier.core.types import (
    ActionResult, BiomeId, BlockId, CHUNK_SIZE, DayPhase, GameMode, HOTBAR_SIZE,
    InputState, ItemStack, LOAD_RADIUS, StructureInstance, Vec3, WORLD_HEIGHT, WorldMeta,
)
from voxel_frontier.data.catalog import (
    BLOCKS, ITEMS, MAX_UPGRADE_LEVEL, RECIPE_MAP, RecipeDef, STRUCTURES, UPGRADE_COSTS, tr,
)
from voxel_frontier.game import bosses, defense, landmarks, lifestyle, milestones, persistence, transport
from voxel_frontier.game.combat import (
    DASH_COOLDOWN, DASH_DURATION, DASH_INV_DURATION, DASH_SPEED, DASH_STAMINA_COST, compute_mine_time,
)
from voxel_frontier.game.crafting import CraftAvailability, craft_availability as compute_craft_availability, execute_craft
from voxel_frontier.game.day_night import DayNightClock
from voxel_frontier.game.entities import (
    CropState, DropEntity, FishingState, GravestoneEntity, MonsterEntity,
    PlayerState, ProjectileEntity, VehicleEntity, xp_to_next_level,
)
from voxel_frontier.game.inventory import InventoryState, make_empty_chest, transfer_from_chest, transfer_to_chest
from voxel_frontier.game.save_store import WorldSnapshot
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.physics import default_solid_query, is_in_water, move_and_collide

__all__ = [
    "MAX_UPGRADE_LEVEL", "UPGRADE_COSTS", "UpgradeInfo", "InteractPrompt",
    "BossStatus", "MilestoneStatus", "SimulationEngine",
]

PLAYER_HALF_W = 0.31
PLAYER_HEIGHT = 1.75
MOVE_SPEED = 6.0
JUMP_VELOCITY = 8.4
REACH_DIST = 6.0
STATION_RADIUS = 4.5
_UPGRADE_DELTAS: dict[str, tuple[str, float]] = {"weapon": ("atk", 4.0), "tool": ("tool_power", 0.25), "armor": ("def", 4.0)}
_AMBIENT_TRACK_MAP: dict[BiomeId, str] = {
    BiomeId.MEADOW_RIVER: "ambient_meadow", BiomeId.FOREST: "ambient_forest",
    BiomeId.ROCK_SNOW_MOUNTAIN: "ambient_mountain", BiomeId.ANCIENT_CRYSTAL: "ambient_crystal",
}
_STRUCT_PROMPT_KIND = {
    "campfire": "campfire", "wood_door": "door", "chest": "chest",
    "waypoint_obelisk": "waypoint", "farmland_plot": "crop",
}


def _resolve_action_probe(
    item_kind: str,
    place_vehicle: str | None,
    block_pos: tuple[int, int, int] | None,
    target_pos: tuple[int, int, int] | None,
) -> tuple[int, int, int] | None:
    """아이템 종류별 배치·경작·파종·탈것 기준 좌표를 단일 규칙으로 해석한다."""
    if item_kind == "tool_hoe":
        return target_pos
    if item_kind == "seed" or place_vehicle is not None:
        return block_pos if block_pos is not None else target_pos
    return target_pos if target_pos is not None else block_pos


@dataclass(frozen=True)
class UpgradeInfo:
    """장비 슬롯 강화 상태·비용·증가 스탯 조회 결과."""
    slot_key: str
    level: int
    max_level: int
    costs: dict[str, int]
    missing_items: dict[str, tuple[int, int]]
    has_station: bool
    stat_delta_key: str
    stat_delta_val: float
    can_upgrade: bool


@dataclass(frozen=True)
class InteractPrompt:
    """근접 상호작용 가능 대상의 HUD 프롬프트 정보."""
    target_kind: str
    label: str
    action_key: str
    station_tab: str | None = None


@dataclass(frozen=True)
class BossStatus:
    """바이옴 보스 토벌 및 증표 제단 배치 진행 상태."""
    boss_id: str
    biome_id: str
    totem_item_id: str
    pedestal_item_id: str
    defeated: bool
    pedestal_placed: bool


@dataclass(frozen=True)
class MilestoneStatus:
    """프론티어 마일스톤 진행 및 보상 정보."""
    milestone_id: str
    title: str
    hint: str
    completed: bool
    xp_reward: int
    bonus_item: str | None
    bonus_qty: int


class SimulationEngine:
    """매 프레임 InputState를 받아 게임 상태를 갱신하고 GameEvent 목록을 반환한다."""

    def __init__(self, meta: WorldMeta, snapshot: WorldSnapshot | None = None) -> None:
        self.meta = meta
        self.rng = random.Random(meta.seed ^ 0x5A5A5A)
        self.mode = GameMode.PLAYING
        self.clock = DayNightClock(day_number=meta.day_number, time_of_day=meta.time_of_day)
        self.play_seconds = meta.play_seconds
        self.world = WorldMap(meta.seed, deltas=snapshot.deltas if snapshot else None)
        init_added, _ = self.world.update_loaded_chunks(0.0, 0.0, load_radius=LOAD_RADIUS)

        self.structures: dict[tuple[int, int, int], StructureInstance] = {}
        self.chests: dict[str, list[ItemStack | None]] = {}
        self.gravestones: list[GravestoneEntity] = []
        self.crops: dict[tuple[int, int, int], CropState] = {}
        self.vehicles: dict[str, VehicleEntity] = {}
        self.claimed_landmarks: set[str] = set()
        self.fishing = FishingState()
        self.monsters: list[MonsterEntity] = []
        self.projectiles: list[ProjectileEntity] = []
        self.drops: list[DropEntity] = []
        self.active_chest_id: str | None = None
        self._mob_spawn_timer = 4.0
        self._starvation_warn_cd = 0.0
        self._autosave_timer = 0.0
        self._pending_dirty_chunks: set[tuple[int, int]] = set()
        self._pending_events: list[GameEvent] = []
        self._proj_ignore_cells: dict[int, tuple[ProjectileEntity, tuple[int, int, int]]] = {}
        self._mob_seq = 0
        self._proj_seq = 0
        self._drop_seq = 0

        if snapshot is not None:
            persistence.restore_snapshot(self, snapshot)
        else:
            spawn_pos = Vec3(0.5, float(self.world.get_surface_y(0, 0)) + 0.05, 0.5)
            self.player = PlayerState(pos=spawn_pos, respawn_anchor=spawn_pos.copy())
            self.inventory = InventoryState()
            self.inventory.fill_starter_kit()
            bosses.seed_initial_mobs(self)

        added, _ = self.world.update_loaded_chunks(self.player.pos.x, self.player.pos.z, load_radius=LOAD_RADIUS)
        self._populate_chunk_landmarks(init_added + added, [])

    # ---------------- 스냅샷 & 이벤트 큐 / 테스트 호환 래퍼 ----------------

    def export_snapshot(self) -> WorldSnapshot:
        return persistence.export_snapshot(self)

    def consume_priority_chunks(self) -> list[tuple[int, int]]:
        out = list(self._pending_dirty_chunks)
        self._pending_dirty_chunks.clear()
        return out

    def consume_pending_events(self) -> list[GameEvent]:
        """직접 호출 API(제작/강화/회수)가 적재한 이벤트를 비워 반환한다."""
        out = list(self._pending_events)
        self._pending_events.clear()
        return out

    def _blocked_structure_cells(self) -> set[tuple[int, int, int]]:
        return {
            pos for pos, st in self.structures.items()
            if (sdef := STRUCTURES.get(st.structure_type)) and sdef.solid and not (sdef.is_door and st.is_open)
        }

    def _spawn_monster(self, enemy_id: str, wx: int, wz: int, is_raider: bool = False) -> MonsterEntity | None:
        return bosses.spawn_monster(self, enemy_id, wx, wz, is_raider)

    def _kill_monster(self, mob: MonsterEntity, events: list[GameEvent]) -> None:
        bosses.kill_monster(self, mob, events)

    def _damage_monster(self, mob: MonsterEntity, dmg: int, knock: float, src_x: float, src_z: float, hit_stop: float, is_crit: bool, events: list[GameEvent]) -> None:
        bosses.damage_monster(self, mob, dmg, knock, src_x, src_z, hit_stop, is_crit, events)

    def _damage_player(self, raw_atk: float, events: list[GameEvent]) -> None:
        bosses.damage_player(self, raw_atk, events)

    def _update_ambient_spawns(self, dt: float) -> None:
        bosses.update_ambient_spawns(self, dt)

    def _populate_chunk_landmarks(self, added_chunks: list[tuple[int, int]], events: list[GameEvent] | None = None) -> None:
        del events
        landmarks.populate_chunk_landmarks(self, added_chunks)

    def _in_reach(self, bpos: tuple[int, int, int]) -> bool:
        p = self.player
        return math.hypot(bpos[0] + 0.5 - p.pos.x, bpos[1] + 0.5 - (p.pos.y + 1.0), bpos[2] + 0.5 - p.pos.z) <= REACH_DIST

    def _clear_mining(self) -> None:
        self.player.mining_target = None
        self.player.mining_progress = 0.0
        self.player.mining_needed = 0.0

    def _reset_fishing(self) -> None:
        self.fishing.active = False
        self.fishing.phase = "idle"
        self.fishing.bobber_pos = None

    def _mark_chunk_dirty_for_pos(self, x: int, z: int) -> None:
        cx, lx = floor_div_mod(x, CHUNK_SIZE)
        cz, lz = floor_div_mod(z, CHUNK_SIZE)
        edge = CHUNK_SIZE - 1
        self._pending_dirty_chunks.add((cx, cz))
        if lx == 0:
            self._pending_dirty_chunks.add((cx - 1, cz))
        elif lx == edge:
            self._pending_dirty_chunks.add((cx + 1, cz))
        if lz == 0:
            self._pending_dirty_chunks.add((cx, cz - 1))
        elif lz == edge:
            self._pending_dirty_chunks.add((cx, cz + 1))

    # ---------------- 파생 스탯 & 읽기 전용 조회 계약 (§5.5) ----------------

    def active_item_stack(self) -> ItemStack | None:
        return self.inventory.hotbar[self.player.active_hotbar]

    def trophy_buff_summary(self) -> dict[str, float]:
        return bosses.trophy_buff_summary(self)

    def effective_max_hp(self) -> float:
        return self.player.max_hp + self.trophy_buff_summary()["max_hp_bonus"]

    def effective_weapon_id(self) -> str | None:
        active = self.active_item_stack()
        if active and active.item_id in ITEMS and ITEMS[active.item_id].kind.startswith("weapon_"):
            return active.item_id
        eq = self.inventory.equipment.get("weapon")
        return eq.item_id if eq and eq.item_id in ITEMS else None

    def effective_weapon(self) -> tuple[int, str, float, float, float]:
        """(weapon_atk, kind, speed, range, stamina_cost) 반환 (제단 공격 가호 포함)."""
        up_bonus = self.player.gear_upgrades.get("weapon", 0) * 4 + int(self.trophy_buff_summary()["attack_bonus"])
        wid = self.effective_weapon_id()
        if wid is not None:
            idef = ITEMS[wid]
            return idef.atk + up_bonus, idef.kind, idef.attack_speed, idef.attack_range, idef.stamina_cost
        return up_bonus, "weapon_sword", 0.34, 2.2, 0.0

    def effective_armor_defense(self) -> int:
        return self.player.base_defense + self.inventory.armor_defense() + self.player.gear_upgrades.get("armor", 0) * 4 + int(self.trophy_buff_summary()["defense_bonus"])

    def effective_tool(self) -> tuple[float, str]:
        """활성 핫바 또는 장착 도구 슬롯에서 (tool_power, tool_kind)를 반환."""
        for stack in (self.active_item_stack(), self.inventory.equipment.get("tool")):
            if stack and stack.item_id in ITEMS and ITEMS[stack.item_id].kind in ("tool_pickaxe", "weapon_axe"):
                idef = ITEMS[stack.item_id]
                return idef.tool_power, idef.kind
        return 1.0, "none"

    def near_station(self, station_type: str) -> bool:
        p = self.player.pos
        return any(
            st.structure_type == station_type and math.hypot(st.x + 0.5 - p.x, st.y - p.y, st.z + 0.5 - p.z) <= STATION_RADIUS
            for st in self.structures.values()
        )

    def near_stations(self) -> frozenset[str]:
        return frozenset(sid for sid, sdef in STRUCTURES.items() if sdef.is_station and self.near_station(sid))

    def craft_availability(self, recipe: RecipeDef) -> CraftAvailability:
        return compute_craft_availability(self.inventory, recipe, near_stations=self.near_stations())

    def upgrade_info(self, slot_key: str) -> UpgradeInfo:
        if slot_key not in _UPGRADE_DELTAS:
            return UpgradeInfo(slot_key, 0, MAX_UPGRADE_LEVEL, {}, {}, False, "", 0.0, False)
        level = max(0, min(MAX_UPGRADE_LEVEL, self.player.gear_upgrades.get(slot_key, 0)))
        costs = dict(UPGRADE_COSTS.get(level, ()))
        missing = {iid: (ow, req) for iid, req in costs.items() if (ow := self.inventory.count_item(iid)) < req}
        has_station = self.near_station("workbench") or self.near_station("furnace")
        stat_key, stat_val = _UPGRADE_DELTAS[slot_key]
        if level >= MAX_UPGRADE_LEVEL:
            stat_val = 0.0
        return UpgradeInfo(slot_key, level, MAX_UPGRADE_LEVEL, costs, missing, has_station, stat_key, stat_val, level < MAX_UPGRADE_LEVEL and has_station and not missing)

    def can_place_active_at(self, block_pos: tuple[int, int, int] | None, target_pos: tuple[int, int, int] | None = None) -> bool:
        """활성 아이템의 배치·경작·파종·탈것 설치 가능 여부를 단일 기준으로 판정한다."""
        active = self.active_item_stack()
        idef = ITEMS.get(active.item_id) if active else None
        if not idef:
            return False
        if idef.place_block_id is not None or idef.place_structure is not None:
            if block_pos is None or not self._in_reach(block_pos):
                return False
            x, y, z = block_pos
            if y < 1 or y >= WORLD_HEIGHT - 1 or (idef.place_structure is not None and idef.place_structure not in STRUCTURES):
                return False
            is_solid_place = (idef.place_block_id is not None and BLOCKS[idef.place_block_id].solid) or (
                idef.place_structure is not None and STRUCTURES[idef.place_structure].solid
            )
            p = self.player
            if is_solid_place and abs(x + 0.5 - p.pos.x) < 0.72 and abs(z + 0.5 - p.pos.z) < 0.72 and (p.pos.y - 0.1 < y + 1.0 and p.pos.y + PLAYER_HEIGHT > y + 0.1):
                return False
            return not self.world.is_solid(x, y, z) and (x, y, z) not in self.structures and (x, y, z) not in self.crops
        probe = _resolve_action_probe(idef.kind, idef.place_vehicle, block_pos, target_pos)
        if idef.kind == "tool_hoe":
            if probe is None or not self._in_reach(probe):
                return False
            x, y, z = probe
            return (
                self.world.get_block(x, y, z) in (BlockId.GRASS, BlockId.DIRT)
                and self.world.get_block(x, y + 1, z) in (BlockId.AIR, BlockId.FLOWER_PATCH)
                and (x, y + 1, z) not in self.structures and (x, y + 1, z) not in self.crops
            )
        if idef.kind == "seed":
            cpos = lifestyle.resolve_crop_plant_pos(self, probe) if (probe is not None and self._in_reach(probe)) else None
            return cpos is not None and cpos not in self.crops
        if idef.place_vehicle is not None:
            return transport.can_place_vehicle_at(self, idef.place_vehicle, probe)
        return False

    def active_boss(self, max_dist: float = 60.0) -> MonsterEntity | None:
        return bosses.active_boss(self, max_dist=max_dist)

    def boss_progress(self) -> list[BossStatus]:
        return bosses.boss_progress(self, BossStatus)

    def milestone_progress(self) -> list[MilestoneStatus]:
        return milestones.milestone_progress(self, MilestoneStatus)

    def nearest_biome_direction(self, biome_id: str | BiomeId) -> tuple[float, float, float] | None:
        """청크를 할당하지 않고 순수 생성기 수학으로 가장 가까운 바이옴 방향(단위벡터, 거리)을 찾는다."""
        try:
            target = biome_id if isinstance(biome_id, BiomeId) else BiomeId(biome_id)
        except ValueError:
            return None
        px, pz = math.floor(self.player.pos.x), math.floor(self.player.pos.z)
        if self.world.generator.sample_biome(px, pz) == target:
            return (0.0, 0.0, 0.0)
        step, best, best_dist = 12, None, float("inf")
        for ring in range(1, 41):
            r = ring * step
            for offset in range(-r, r + 1, step):
                for dx, dz in ((offset, -r), (offset, r), (-r, offset), (r, offset)):
                    if (abs(dx) == r or abs(dz) == r) and self.world.generator.sample_biome(px + dx, pz + dz) == target:
                        d = math.hypot(dx, dz)
                        if d < best_dist:
                            best_dist, best = d, (dx / d, dz / d, d)
            if best is not None and best_dist <= (ring + 1) * step:
                return best
        return best

    def nearest_interactable(self, max_dist: float = 4.2) -> InteractPrompt | None:
        """interact_nearest와 동일한 우선순위·거리 한도로 상호작용 프롬프트를 반환한다."""
        if not math.isfinite(max_dist) or max_dist <= 0.0:
            return None
        if self.fishing.active:
            return InteractPrompt("fishing", "입질! 회수" if self.fishing.phase == "bite" else "낚시 회수", "F")
        p = self.player
        if p.riding_vehicle_id is not None and p.riding_vehicle_id in self.vehicles:
            return InteractPrompt("vehicle", tr(f"label.riding_{self.vehicles[p.riding_vehicle_id].kind}"), "F")
        for stone in self.gravestones:
            if math.hypot(stone.pos.x - p.pos.x, stone.pos.z - p.pos.z) <= min(3.5, max_dist):
                return InteractPrompt("gravestone", "묘비", "F")
        for veh in self.vehicles.values():
            if math.hypot(veh.pos.x - p.pos.x, veh.pos.z - p.pos.z) <= min(3.2, max_dist):
                return InteractPrompt("vehicle", tr(f"item.{veh.kind}"), "F")
        crop_lim = min(3.6, max_dist)
        for crop in self.crops.values():
            if crop.stage >= 3 and math.hypot(crop.x + 0.5 - p.pos.x, crop.y - p.pos.y, crop.z + 0.5 - p.pos.z) <= crop_lim:
                return InteractPrompt("crop", tr("item.wheat"), "F")
        best, best_dist = None, min(3.8, max_dist)
        for st in self.structures.values():
            sdef = STRUCTURES.get(st.structure_type)
            if not sdef or (not sdef.interactable and st.structure_type not in bosses.PEDESTAL_BOSS_MAP):
                continue
            if st.structure_type == "farmland_plot" and (st.x, st.y, st.z) in self.crops:
                continue
            d = math.hypot(st.x + 0.5 - p.pos.x, st.y - p.pos.y, st.z + 0.5 - p.pos.z)
            if d < best_dist:
                best_dist, best = d, st
        if best is None:
            return None
        sdef = STRUCTURES[best.structure_type]
        if sdef.is_station:
            return InteractPrompt("station", tr(sdef.name_key), "F", station_tab=sdef.craft_category)
        if best.structure_type in bosses.PEDESTAL_BOSS_MAP:
            return InteractPrompt("pedestal", tr(sdef.name_key), "F")
        return InteractPrompt(_STRUCT_PROMPT_KIND.get(best.structure_type, best.structure_type), tr(sdef.name_key), "F")

    def active_ambient_track(self) -> str:
        """보스 > 야간 > 현재 바이옴 순으로 배경 앰비언트 트랙 이름을 반환한다."""
        if self.active_boss() is not None:
            return "ambient_boss"
        if self.clock.phase == DayPhase.NIGHT:
            return "ambient_night"
        return _AMBIENT_TRACK_MAP.get(self.world.generator.sample_biome(math.floor(self.player.pos.x), math.floor(self.player.pos.z)), "ambient_meadow")

    # ---------------- 플레이어 액션 API ----------------

    def select_hotbar(self, index: int) -> None:
        if 0 <= index < HOTBAR_SIZE:
            self.player.active_hotbar = index
            self._clear_mining()

    def craft_item(self, recipe_id: str, count: int = 1) -> ActionResult:
        res = execute_craft(recipe_id, self.inventory, near_stations=self.near_stations(), count=count)
        if res.ok:
            qty = int(res.data.get("qty", count))
            self._pending_events.append(make_event(EventKind.CRAFT_DONE, recipe_id=recipe_id, item_id=res.data["item_id"], qty=qty))
            recipe = RECIPE_MAP.get(recipe_id)
            if recipe is not None and recipe.category == "smelt":
                self.player.metal_smelted += qty
                milestones.evaluate_milestones(self, self._pending_events)
        return res

    def upgrade_gear(self, slot_key: str) -> ActionResult:
        info = self.upgrade_info(slot_key)
        if slot_key not in _UPGRADE_DELTAS:
            return ActionResult(False, "toast.no_materials")
        if not info.has_station:
            return ActionResult(False, "toast.upgrade_need_station")
        if info.level >= info.max_level:
            return ActionResult(False, "toast.upgrade_max")
        if info.missing_items:
            return ActionResult(False, "toast.no_materials")
        for item_id, qty in info.costs.items():
            self.inventory.remove_item(item_id, qty)
        new_level = info.level + 1
        self.player.gear_upgrades[slot_key] = new_level
        self._pending_events.append(make_event(EventKind.UPGRADE_DONE, slot_key=slot_key, level=new_level))
        return ActionResult(True, data={"slot": slot_key, "level": new_level})

    def transfer_item_to_active_chest(self, container: str, slot_idx: int) -> bool:
        return bool(self.active_chest_id and self.active_chest_id in self.chests and transfer_to_chest(self.inventory, container, slot_idx, self.chests[self.active_chest_id]))

    def transfer_item_from_active_chest(self, chest_idx: int) -> bool:
        return bool(self.active_chest_id and self.active_chest_id in self.chests and transfer_from_chest(self.chests[self.active_chest_id], chest_idx, self.inventory))

    def deposit_all_to_chest(self, chest_id: str) -> ActionResult:
        """백팩(핫바·장착 슬롯 제외)의 모든 아이템을 지정 보관함으로 일괄 이동한다."""
        chest = self.chests.get(chest_id)
        if chest is None:
            return ActionResult(False, "toast.out_of_range")
        chest_st = next((st for st in self.structures.values() if st.struct_id == chest_id), None)
        if chest_st is None or chest_st.structure_type != "chest" or not self._in_reach((chest_st.x, chest_st.y, chest_st.z)):
            return ActionResult(False, "toast.out_of_range")
        moved_slots, moved_qty = 0, 0
        for idx, slot in enumerate(self.inventory.backpack):
            if slot is None:
                continue
            before_qty = slot.quantity
            transfer_to_chest(self.inventory, "backpack", idx, chest)
            after_slot = self.inventory.backpack[idx]
            delta = before_qty - (after_slot.quantity if after_slot is not None else 0)
            if delta > 0:
                moved_slots += 1
                moved_qty += delta
        rem = sum(1 for s in self.inventory.backpack if s is not None)
        if moved_qty == 0:
            if rem > 0:
                return ActionResult(False, "toast.inv_full", data={"moved_slots": 0, "moved_qty": 0, "chest_full": True})
            return ActionResult(False, "백팩에 보관할 아이템이 없습니다.", data={"moved_slots": 0, "moved_qty": 0, "chest_full": False})
        return ActionResult(True, data={"moved_slots": moved_slots, "moved_qty": moved_qty, "remaining_slots": rem})

    def reclaim_vehicle(self, vehicle_id: str) -> ActionResult:
        return transport.reclaim_vehicle(self, vehicle_id)

    def list_waypoints(self) -> list[StructureInstance]:
        return transport.list_waypoints(self)

    def teleport_to_waypoint(self, struct_id: str) -> tuple[ActionResult, list[GameEvent]]:
        return transport.teleport_to_waypoint(self, struct_id)

    def respawn_player(self) -> ActionResult:
        p = self.player
        p.riding_vehicle_id = None
        self._clear_mining()
        self._reset_fishing()
        p.pos, p.vel = p.respawn_anchor.copy(), Vec3(0.0, 0.0, 0.0)
        p.hp, p.stamina, p.hunger, p.hit_inv_timer = self.effective_max_hp(), p.max_stamina, max(50.0, p.hunger), 1.5
        self.mode = GameMode.PLAYING
        return ActionResult(True)

    def summon_boss(self, boss_id: str, events: list[GameEvent]) -> MonsterEntity | None:
        return bosses.summon_boss(self, boss_id, events)

    def interact_nearest(self) -> tuple[ActionResult, list[GameEvent]]:
        events: list[GameEvent] = []
        p = self.player
        if self.fishing.active:
            lifestyle.handle_fishing_action(self, events)
            return ActionResult(True), events
        if p.riding_vehicle_id is not None:
            if p.riding_vehicle_id in self.vehicles:
                transport.dismount_vehicle(self, events)
                return ActionResult(True, data={"mounted": False}), events
            p.riding_vehicle_id = None
        for idx, stone in enumerate(self.gravestones):
            if math.hypot(stone.pos.x - p.pos.x, stone.pos.z - p.pos.z) <= 3.5:
                remaining, recovered = [], 0
                for stack in stone.items:
                    left = self.inventory.add_item(stack.item_id, stack.quantity)
                    recovered += stack.quantity - left
                    if left > 0:
                        remaining.append(ItemStack(stack.item_id, left))
                if not remaining:
                    self.gravestones.pop(idx)
                    events.append(make_event(EventKind.TOAST, text=tr("toast.gravestone_recovered")))
                    events.append(make_event(EventKind.GRAVESTONE_RECOVERED, count=recovered, pos=stone.pos.to_list()))
                else:
                    stone.items = remaining
                    if recovered > 0:
                        events.append(make_event(EventKind.GRAVESTONE_RECOVERED, count=recovered, pos=stone.pos.to_list()))
                    events.append(make_event(EventKind.TOAST, text=tr("toast.inv_full")))
                return ActionResult(True), events
        for veh in self.vehicles.values():
            if math.hypot(veh.pos.x - p.pos.x, veh.pos.z - p.pos.z) <= 3.2:
                p.riding_vehicle_id, p.pos = veh.vehicle_id, Vec3(veh.pos.x, veh.pos.y + 0.35, veh.pos.z)
                events.append(make_event(EventKind.VEHICLE_TOGGLE, kind=veh.kind, mounted=True))
                events.append(make_event(EventKind.TOAST, text=tr("toast.vehicle_mount", name=tr(f"item.{veh.kind}"))))
                return ActionResult(True, data={"mounted": True, "kind": veh.kind}), events
        for cpos, crop in list(self.crops.items()):
            if crop.stage >= 3 and math.hypot(crop.x + 0.5 - p.pos.x, crop.y - p.pos.y, crop.z + 0.5 - p.pos.z) <= 3.6:
                lifestyle.harvest_crop(self, cpos, events)
                return ActionResult(True, data={"harvested": True}), events
        best, best_dist = None, 3.8
        fallback_plot, fallback_dist = None, 3.8
        for st in self.structures.values():
            sdef = STRUCTURES.get(st.structure_type)
            if not sdef or (not sdef.interactable and st.structure_type not in bosses.PEDESTAL_BOSS_MAP):
                continue
            d = math.hypot(st.x + 0.5 - p.pos.x, st.y - p.pos.y, st.z + 0.5 - p.pos.z)
            # 점유 농지보다 다른 상호작용 구조물을 우선해 HUD 프롬프트와 실행 대상을 일치시킴
            if st.structure_type == "farmland_plot" and (st.x, st.y, st.z) in self.crops:
                if d < fallback_dist:
                    fallback_dist, fallback_plot = d, st
                continue
            if d < best_dist:
                best_dist, best = d, st
        if best is None:
            best = fallback_plot
        if best is None:
            return ActionResult(False, "toast.out_of_range"), events
        sdef = STRUCTURES[best.structure_type]
        if best.structure_type == "campfire":
            first_act = not best.activated
            best.activated = True
            p.respawn_anchor = Vec3(best.x + 0.5, float(best.y) + 0.2, best.z + 0.5)
            if first_act:
                p.hp = min(self.effective_max_hp(), p.hp + 20.0)
            events.append(make_event(EventKind.TOAST, text=tr("toast.campfire_healed") if first_act else tr("toast.campfire_set")))
            return ActionResult(True, data={"station": "campfire", "healed": first_act}), events
        if best.structure_type == "wood_door":
            defense.toggle_door(self, best, events)
            return ActionResult(True, data={"is_open": best.is_open}), events
        if best.structure_type == "chest":
            self.active_chest_id = best.struct_id
            self.chests.setdefault(best.struct_id, make_empty_chest())
            self.mode = GameMode.STORAGE
            return ActionResult(True, data={"station": "chest", "chest_id": best.struct_id}), events
        if best.structure_type == "waypoint_obelisk":
            self.mode = GameMode.WAYPOINT
            return ActionResult(True, data={"station": "waypoint_obelisk"}), events
        if best.structure_type == "farmland_plot":
            if (best.x, best.y, best.z) in self.crops:
                return ActionResult(False, "이미 작물이 심어진 농지입니다."), events
            active = self.active_item_stack()
            if active and active.item_id == "wheat_seed":
                if lifestyle.try_plant_seed(self, (best.x, best.y, best.z), events):
                    return ActionResult(True, data={"planted": True}), events
                return ActionResult(False, "작물을 심을 수 없는 위치입니다."), events
            return ActionResult(False, "toast.no_materials"), events
        if sdef.is_station:
            self.mode = GameMode.INVENTORY
            events.append(make_event(EventKind.TOAST, text=tr("toast.station_ready", name=tr(sdef.name_key))))
            return ActionResult(True, data={"station": best.structure_type, "station_tab": sdef.craft_category}), events
        if best.structure_type in bosses.PEDESTAL_BOSS_MAP:
            events.append(make_event(EventKind.TOAST, text=f"{tr(sdef.name_key)} 가호가 활성화되어 있습니다."))
            return ActionResult(True, data={"station": "pedestal", "pedestal_id": best.structure_type}), events
        return ActionResult(False), events

    # ---------------- 메인 시뮬레이션 틱 및 입력/건축/채굴 ----------------

    def step(self, dt: float, inp: InputState) -> list[GameEvent]:
        if isinstance(dt, bool) or not isinstance(dt, (int, float)):
            dt_f = math.nan
        else:
            try:
                dt_f = float(dt)
            except (TypeError, ValueError, OverflowError):
                dt_f = math.nan
        if not math.isfinite(dt_f) or dt_f < 0.0:
            events = list(self._pending_events)
            if self.mode == GameMode.PLAYING:
                self._pending_events.clear()
                return events
            return []
        events: list[GameEvent] = []
        dt = clamp(dt_f, 0.0, 0.05)
        if self.mode != GameMode.PLAYING:
            return events
        if self._pending_events:
            events.extend(self._pending_events)
            self._pending_events.clear()
        self.play_seconds += dt
        self._autosave_timer += dt
        p = self.player
        p.combo_timer = max(0.0, p.combo_timer - dt)
        if p.combo_timer == 0.0:
            p.combo_step = 0
        p.attack_cooldown = max(0.0, p.attack_cooldown - dt)
        p.dash_cooldown = max(0.0, p.dash_cooldown - dt)
        p.dash_inv_timer = max(0.0, p.dash_inv_timer - dt)
        p.hit_inv_timer = max(0.0, p.hit_inv_timer - dt)
        p.out_of_combat_timer += dt
        for k in p.skill_cooldowns:
            p.skill_cooldowns[k] = max(0.0, p.skill_cooldowns[k] - dt)
        lifestyle.update_buff_timers(self, dt)

        was_raid_active, was_raid_spawned, pre_raid_damage = self.clock.raid_active, self.clock.raid_spawned_today, self.clock.raid_damage_taken
        raid_trigger, dawn_trigger = self.clock.advance(dt)
        bosses.handle_day_cycle_events(self, raid_trigger, dawn_trigger, was_raid_active, was_raid_spawned, pre_raid_damage, events)

        if inp.build_toggle_pressed:
            p.build_mode = not p.build_mode
        if inp.rotate_build_pressed:
            p.build_rotation = (p.build_rotation + 1) % 4
        ax, az = normalize_2d(inp.aim_dir_x, inp.aim_dir_z)
        if ax != 0.0 or az != 0.0:
            p.facing_x, p.facing_z = ax, az
        if p.riding_vehicle_id is not None:
            transport.update_vehicle_riding(self, dt, inp, events)
        else:
            self._update_player_movement(dt, inp, events)
        lifestyle.update_survival(self, dt, events)
        if inp.interact_pressed:
            events.extend(self.interact_nearest()[1])
        if inp.skill_1_pressed:
            bosses.cast_skill(self, "whirlwind", events)
        if inp.skill_2_pressed:
            bosses.cast_skill(self, "ground_slam", events)
        if inp.skill_3_pressed:
            bosses.cast_skill(self, "vital_surge", events)
        self._handle_primary_secondary(dt, inp, events)

        added, _ = self.world.update_loaded_chunks(p.pos.x, p.pos.z, load_radius=LOAD_RADIUS)
        if added:
            self._populate_chunk_landmarks(added, events)
        landmarks.update_landmark_discovery(self, events)
        lifestyle.update_crops(self, dt)
        lifestyle.update_fishing(self, dt, events)
        defense.update_traps(self, dt, events)
        defense.update_turrets(self, dt, events)
        self._update_ambient_spawns(dt)
        bosses.update_monsters(self, dt, events)
        bosses.update_projectiles(self, dt, events)
        bosses.update_drops(self, dt, events)
        milestones.evaluate_milestones(self, events)
        if p.hp <= 0.0 and self.mode == GameMode.PLAYING:
            self._handle_player_death(events)
        return events

    def _update_player_movement(self, dt: float, inp: InputState, events: list[GameEvent]) -> None:
        p = self.player
        p.in_water = is_in_water(p.pos, PLAYER_HEIGHT, self.world)
        is_solid = default_solid_query(self.world, self._blocked_structure_cells())
        wx, wz = camera_to_world_move(inp.move_forward, inp.move_right, inp.camera_yaw_deg)
        if inp.dash_pressed and p.dash_cooldown <= 0.0 and p.dash_timer <= 0.0:
            if p.stamina >= DASH_STAMINA_COST:
                p.stamina -= DASH_STAMINA_COST
                dx, dz = normalize_2d(wx, wz) if (wx != 0.0 or wz != 0.0) else (p.facing_x, p.facing_z)
                p.dash_dir_x, p.dash_dir_z = dx, dz
                p.dash_timer, p.dash_inv_timer, p.dash_cooldown = DASH_DURATION, DASH_INV_DURATION, DASH_COOLDOWN
                events.append(make_event(EventKind.DASH, pos=p.pos.to_list(), dir=[dx, dz]))
            else:
                events.append(make_event(EventKind.TOAST, text=tr("toast.no_stamina")))
        if p.dash_timer > 0.0:
            p.dash_timer = max(0.0, p.dash_timer - dt)
            p.vel.x, p.vel.z = p.dash_dir_x * DASH_SPEED, p.dash_dir_z * DASH_SPEED
        else:
            spd_buff = p.buff_speed_mult if p.buff_speed_timer > 0.0 else 1.0
            spd = MOVE_SPEED * (0.68 if p.in_water else 1.0) * spd_buff
            p.vel.x, p.vel.z = wx * spd, wz * spd
        p.coyote_timer = 0.10 if p.on_ground else max(0.0, p.coyote_timer - dt)
        if p.in_water:
            p.vel.y = 3.2 if inp.jump_held else clamp(p.vel.y - bosses.GRAVITY * 0.25 * dt, -3.5, 4.0)
        else:
            if inp.jump_pressed and (p.on_ground or p.coyote_timer > 0.0):
                p.vel.y, p.on_ground, p.coyote_timer = JUMP_VELOCITY, False, 0.0
            p.vel.y = max(-28.0, p.vel.y - bosses.GRAVITY * dt)
        p.on_ground = move_and_collide(p.pos, p.vel, dt, PLAYER_HALF_W, PLAYER_HEIGHT, is_solid)
        if p.pos.y < -4.0:
            p.pos.y, p.vel.y = float(self.world.get_surface_y(int(round(p.pos.x)), int(round(p.pos.z)))) + 1.0, 0.0

    def _handle_primary_secondary(self, dt: float, inp: InputState, events: list[GameEvent]) -> None:
        p = self.player
        active = self.active_item_stack()
        idef = ITEMS.get(active.item_id) if active else None
        mined_this_tick = False
        try:
            if inp.secondary_pressed:
                if idef and idef.summon_boss is not None:
                    bosses.use_summon_item(self, idef.summon_boss, events)
                elif idef and idef.place_vehicle is not None:
                    transport.try_place_vehicle(self, idef.place_vehicle, _resolve_action_probe(idef.kind, idef.place_vehicle, inp.place_block, inp.target_block), events)
                elif idef and idef.kind == "tool_fishing":
                    lifestyle.handle_fishing_action(self, events)
                elif idef and idef.kind == "tool_hoe":
                    lifestyle.try_till_soil(self, _resolve_action_probe(idef.kind, idef.place_vehicle, inp.place_block, inp.target_block), events)
                elif idef and idef.kind == "seed":
                    lifestyle.try_plant_seed(self, _resolve_action_probe(idef.kind, idef.place_vehicle, inp.place_block, inp.target_block), events)
                elif idef and (idef.place_block_id is not None or idef.place_structure is not None):
                    self._try_place_active(inp.place_block, events)
                elif idef and idef.kind in ("food", "potion"):
                    lifestyle.consume_active_food(self, events)
                else:
                    bosses.perform_attack(self, is_heavy=True, events=events)
                return
            if inp.primary_pressed or inp.primary_held:
                if inp.primary_pressed and idef and idef.summon_boss is not None:
                    bosses.use_summon_item(self, idef.summon_boss, events)
                elif inp.primary_pressed and idef and idef.place_vehicle is not None:
                    transport.try_place_vehicle(self, idef.place_vehicle, _resolve_action_probe(idef.kind, idef.place_vehicle, inp.place_block, inp.target_block), events)
                elif inp.primary_pressed and idef and idef.kind == "tool_fishing":
                    lifestyle.handle_fishing_action(self, events)
                elif inp.primary_pressed and idef and idef.kind == "tool_hoe":
                    lifestyle.try_till_soil(self, _resolve_action_probe(idef.kind, idef.place_vehicle, inp.place_block, inp.target_block), events)
                elif inp.primary_pressed and idef and idef.kind == "seed":
                    lifestyle.try_plant_seed(self, _resolve_action_probe(idef.kind, idef.place_vehicle, inp.place_block, inp.target_block), events)
                elif p.build_mode and inp.primary_pressed and idef and (idef.place_block_id is not None or idef.place_structure is not None):
                    self._try_place_active(inp.place_block, events)
                elif idef and idef.kind in ("food", "potion") and inp.primary_pressed:
                    lifestyle.consume_active_food(self, events)
                elif inp.target_block is not None and idef and idef.kind in ("tool_pickaxe", "weapon_axe") and self._in_reach(inp.target_block):
                    mined_this_tick = self._mine_block(dt, inp.target_block, idef.tool_power, idef.kind, events)
                elif inp.primary_pressed or (p.attack_cooldown <= 0.0 and idef and idef.kind.startswith("weapon_")):
                    bosses.perform_attack(self, is_heavy=False, events=events)
                elif inp.target_block is not None and self._in_reach(inp.target_block):
                    t_power, t_kind = self.effective_tool()
                    mined_this_tick = self._mine_block(dt, inp.target_block, t_power, t_kind, events)
        finally:
            if not mined_this_tick:
                self._clear_mining()

    def _try_place_active(self, place_pos: tuple[int, int, int] | None, events: list[GameEvent]) -> None:
        if place_pos is None or not self._in_reach(place_pos):
            events.append(make_event(EventKind.TOAST, text=tr("toast.out_of_range")))
            return
        if not self.can_place_active_at(place_pos):
            return
        active = self.active_item_stack()
        idef = ITEMS.get(active.item_id) if active else None
        if not idef:
            return
        x, y, z = place_pos
        p = self.player
        if idef.place_block_id is not None:
            self.world.set_block(x, y, z, idef.place_block_id, record_delta=True)
            self.inventory.consume_slot("hotbar", p.active_hotbar, 1)
            self._mark_chunk_dirty_for_pos(x, z)
            events.append(make_event(EventKind.BLOCK_PLACED, x=x, y=y, z=z, block_id=int(idef.place_block_id)))
            return
        if idef.place_structure is not None:
            sdef = STRUCTURES[idef.place_structure]
            prev_ped = len({st.structure_type for st in self.structures.values() if st.structure_type in bosses.PEDESTAL_BOSS_MAP})
            sid = f"{idef.place_structure}_{uuid.uuid4().hex[:8]}"
            self.structures[(x, y, z)] = StructureInstance(
                sid, idef.place_structure, x, y, z, rotation=p.build_rotation,
                hp=sdef.max_hp, max_hp=sdef.max_hp, activated=(idef.place_structure in ("campfire", "waypoint_obelisk")),
            )
            if idef.place_structure == "chest":
                self.chests[sid] = make_empty_chest()
            elif idef.place_structure == "campfire":
                p.respawn_anchor = Vec3(x + 0.5, float(y) + 0.2, z + 0.5)
            self.inventory.consume_slot("hotbar", p.active_hotbar, 1)
            events.append(make_event(EventKind.BLOCK_PLACED, x=x, y=y, z=z, structure=idef.place_structure))
            if idef.place_structure in bosses.PEDESTAL_BOSS_MAP:
                bosses.on_pedestal_placed(self, idef.place_structure, prev_ped, events)

    def _mine_block(self, dt: float, bpos: tuple[int, int, int], tool_power: float, tool_kind: str, events: list[GameEvent]) -> bool:
        if bpos in self.crops:
            if self.crops[bpos].stage >= 3:
                lifestyle.harvest_crop(self, bpos, events)
            else:
                self.crops.pop(bpos)
                self.spawn_drop("wheat_seed", 1, Vec3(bpos[0] + 0.5, bpos[1] + 0.4, bpos[2] + 0.5))
                events.append(make_event(EventKind.BLOCK_BROKEN, x=bpos[0], y=bpos[1], z=bpos[2], block_id=0))
            return False
        if bpos in self.structures:
            st = self.structures.pop(bpos)
            dpos = Vec3(st.x + 0.5, st.y + 0.4, st.z + 0.5)
            if st.structure_type == "chest":
                for stack in self.chests.pop(st.struct_id, []):
                    if stack is not None:
                        self.spawn_drop(stack.item_id, stack.quantity, dpos)
                if self.active_chest_id == st.struct_id:
                    self.active_chest_id = None
            elif st.structure_type == "campfire":
                anc = self.player.respawn_anchor
                if math.hypot(anc.x - (st.x + 0.5), anc.z - (st.z + 0.5)) <= 0.6:
                    other_cf = next((s for s in self.structures.values() if s.structure_type == "campfire" and s.activated), None)
                    self.player.respawn_anchor = (
                        Vec3(other_cf.x + 0.5, float(other_cf.y) + 0.2, other_cf.z + 0.5) if other_cf
                        else Vec3(0.5, float(self.world.get_surface_y(0, 0)) + 0.05, 0.5)
                    )
            elif st.structure_type == "farmland_plot":
                lifestyle.cleanup_crop_on_support_break(self, bpos, is_structure=True)
            elif st.structure_type in bosses.PEDESTAL_BOSS_MAP:
                self.player.hp = min(self.player.hp, self.effective_max_hp())
            self.spawn_drop(st.structure_type, 1, dpos)
            events.append(make_event(EventKind.BLOCK_BROKEN, x=st.x, y=st.y, z=st.z, block_id=0, structure=st.structure_type))
            return False
        x, y, z = bpos
        bid = self.world.get_block(x, y, z)
        if bid in (BlockId.AIR, BlockId.WATER) or y <= 0:
            return False
        bdef = BLOCKS[bid]
        affinity = 2.5 if (bdef.preferred_tool == "pickaxe" and tool_kind == "tool_pickaxe") else (2.2 if (bdef.preferred_tool == "axe" and tool_kind == "weapon_axe") else 1.0)
        needed = compute_mine_time(bdef.hardness, tool_power + self.player.gear_upgrades.get("tool", 0) * 0.25, affinity)
        p = self.player
        if p.mining_target != bpos:
            p.mining_target, p.mining_progress = bpos, 0.0
        p.mining_needed = needed
        p.mining_progress += dt
        if p.mining_progress < needed:
            return True
        self._clear_mining()
        self.world.set_block(x, y, z, BlockId.AIR, record_delta=True)
        self._mark_chunk_dirty_for_pos(x, z)
        if bid == BlockId.FARMLAND:
            lifestyle.cleanup_crop_on_support_break(self, bpos, is_structure=False)
        elif bid == BlockId.WOOD_LOG:
            p.wood_gathered += bdef.drop_qty
        dpos = Vec3(x + 0.5, y + 0.4, z + 0.5)
        if bdef.drop_item:
            self.spawn_drop(bdef.drop_item, bdef.drop_qty, dpos)
        for bonus_id, bonus_qty, prob in bdef.bonus_drops:
            if self.rng.random() <= prob:
                self.spawn_drop(bonus_id, bonus_qty, dpos)
        events.append(make_event(EventKind.BLOCK_BROKEN, x=x, y=y, z=z, block_id=int(bid)))
        return False

    def grant_xp(self, amount: int, events: list[GameEvent]) -> None:
        p = self.player
        p.xp += amount
        while p.xp >= xp_to_next_level(p.level):
            p.xp -= xp_to_next_level(p.level)
            p.level += 1
            p.max_hp += 15.0
            p.max_stamina += 8.0
            p.base_attack += 2
            p.hp, p.stamina = self.effective_max_hp(), p.max_stamina
            events.append(make_event(EventKind.LEVEL_UP, level=p.level))
            events.append(make_event(EventKind.TOAST, text=tr("toast.level_up", lv=p.level)))

    def spawn_drop(self, item_id: str, qty: int, pos: Vec3) -> None:
        self._drop_seq += 1
        self.drops.append(DropEntity(f"d_{self._drop_seq}", item_id, qty, Vec3(pos.x + self.rng.uniform(-0.25, 0.25), pos.y + 0.15, pos.z + self.rng.uniform(-0.25, 0.25)), self.rng.uniform(0.0, math.tau)))

    def _handle_player_death(self, events: list[GameEvent]) -> None:
        p = self.player
        p.riding_vehicle_id = None
        self._clear_mining()
        self._reset_fishing()
        dropped = self.inventory.extract_death_drop(ratio=0.35)
        if dropped:
            self.gravestones.append(GravestoneEntity(f"grave_{uuid.uuid4().hex[:6]}", p.pos.copy(), dropped))
        self.mode = GameMode.DEAD
        events.append(make_event(EventKind.PLAYER_DEAD, gravestone_pos=p.pos.to_list()))

    def should_autosave(self) -> bool:
        if self._autosave_timer >= 60.0:
            self._autosave_timer = 0.0
            return True
        return False
