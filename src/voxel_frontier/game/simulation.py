"""헤드리스 통합 시뮬레이션 코디네이터 (렌더링/엔진 비의존).

도메인별 하위 모듈(persistence, landmarks, lifestyle, defense, transport,
bosses, milestones)을 오케스트레이션하고 읽기 전용 UI 조회 계약을 제공한다.
Spec: spec.md §6, §9, §10, §11, §13, PROJECT.md §5.5
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import math
import random
from typing import Any
import uuid

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.math_utils import camera_to_world_move, clamp, floor_div_mod, normalize_2d
from voxel_frontier.core.types import (
    ActionResult, BiomeId, BlockId, CHUNK_SIZE, DayPhase, GameMode, HOTBAR_SIZE,
    InputState, ItemStack, LOAD_RADIUS, PhysicsCue, StructureInstance, SurfaceMaterial,
    Vec3, WORLD_HEIGHT, WorldMeta, _finite_float,
)
from voxel_frontier.data.catalog import (
    BLOCKS, CROPS, ITEMS, MAX_UPGRADE_LEVEL, RECIPE_MAP, RecipeDef, SET_BONUSES, SKILLS, STRUCTURES,
    UPGRADE_COSTS, get_surface_material, tr,
)
from voxel_frontier.game import (
    bosses, defense, economy, landmarks, lifestyle, milestones, persistence, settlements_runtime,
    status as status_engine, transport,
)
from voxel_frontier.game.combat import (
    DASH_COOLDOWN, DASH_DURATION, DASH_INV_DURATION, DASH_SPEED, DASH_STAMINA_COST,
    SKILL_SLOT_COUNT, compute_mine_time, in_melee_arc, resolve_equipped_skill,
    resolve_weapon_class, weapon_arc_deg,
)
from voxel_frontier.game.crafting import CraftAvailability, craft_availability as compute_craft_availability, execute_craft
from voxel_frontier.game.day_night import DayNightClock
from voxel_frontier.game.economy import ShopEntry
from voxel_frontier.game.entities import (
    CropState, DropEntity, FishingState, GravestoneEntity, MonsterEntity, NpcEntity,
    PlayerState, ProjectileEntity, VehicleEntity, xp_to_next_level,
)
from voxel_frontier.game.inventory import InventoryState, make_empty_chest, transfer_from_chest, transfer_to_chest
from voxel_frontier.game.save_store import WorldSnapshot
from voxel_frontier.game.settlements_runtime import PortalInfo, SettlementSummary
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.physics import (
    collides_aabb, compute_submersion, default_solid_query, is_in_water,
    move_and_collide, move_and_collide_detailed, sample_water_wave,
)
from voxel_frontier.world.settlements import SettlementRecord

__all__ = [
    "MAX_UPGRADE_LEVEL", "UPGRADE_COSTS", "MAX_PHYSICS_CUES_PER_TICK",
    "UpgradeInfo", "InteractPrompt", "BossStatus", "MilestoneStatus", "SimulationEngine",
]

PLAYER_HALF_W = 0.31
PLAYER_HEIGHT = 1.75
MOVE_SPEED = 6.0
JUMP_VELOCITY = 8.4
REACH_DIST = 6.0
STATION_RADIUS = 4.5
MAX_PHYSICS_CUES_PER_TICK = 64
JUMP_BUFFER_DURATION = 0.12
COYOTE_DURATION = 0.10
LAND_IMPACT_MIN_SPEED = 4.0
LAND_IMPACT_MAX_SPEED = 16.0
FOOTSTEP_STRIDE = 1.65
WATER_WAKE_STRIDE = 1.20
MINING_CHIP_INTERVAL = 0.16
WATER_FLOAT_SUBMERSION = 0.62
IMPULSE_MAX_SPEED = 24.0
_LOG_BLOCK_IDS: frozenset[BlockId] = frozenset({
    BlockId.WOOD_LOG,
    BlockId.PINE_LOG,
    BlockId.FROST_LOG,
    BlockId.CRYSTAL_LOG,
})
# 수확량 보너스(harvest_yield_bonus) 허용 천연 비설치 채집 블록 화이트리스트 (광석 12 + 약초 8 + 덤불/꽃)
_HARVEST_YIELD_BONUS_BLOCKS: frozenset[BlockId] = frozenset({
    BlockId.COAL_ORE,
    BlockId.COPPER_ORE,
    BlockId.IRON_ORE,
    BlockId.CRYSTAL_ORE,
    BlockId.TIN_ORE,
    BlockId.SILVER_ORE,
    BlockId.FROST_IRON_ORE,
    BlockId.OBSIDIAN_ORE,
    BlockId.AMBER_ORE,
    BlockId.ANCIENT_GOLD_ORE,
    BlockId.RUNE_STONE_ORE,
    BlockId.AETHER_ORE,
    BlockId.HERB_SUNLEAF,
    BlockId.HERB_BRIAR,
    BlockId.HERB_MOONSHROOM,
    BlockId.HERB_FROSTMINT,
    BlockId.HERB_SULFURMOSS,
    BlockId.HERB_CRYSTALLOTUS,
    BlockId.HERB_STARFLOWER,
    BlockId.HERB_BLOODTHORN,
    BlockId.BERRY_BUSH,
    BlockId.FLOWER_PATCH,
})
_NON_WEAPON_ATK_SLOTS: tuple[str, ...] = ("offhand", "head", "body", "boots", "accessory")
_CHEST_STRUCTURE_TYPES: frozenset[str] = frozenset({"chest", "large_chest"})
_STAIR_STRUCTURE_TYPES: frozenset[str] = frozenset({"wood_stairs", "stone_stairs"})
_UPGRADE_DELTAS: dict[str, tuple[str, float]] = {"weapon": ("atk", 4.0), "tool": ("tool_power", 0.25), "armor": ("def", 4.0)}
_AMBIENT_TRACK_MAP: dict[BiomeId, str] = {
    BiomeId.MEADOW_RIVER: "ambient_meadow", BiomeId.FOREST: "ambient_forest",
    BiomeId.ROCK_SNOW_MOUNTAIN: "ambient_mountain", BiomeId.ANCIENT_CRYSTAL: "ambient_crystal",
}
_STRUCT_PROMPT_KIND = {
    "campfire": "campfire",
    "wood_door": "door",
    "iron_door": "door",
    "chest": "chest",
    "large_chest": "chest",
    "waypoint_obelisk": "waypoint",
    "farmland_plot": "crop",
    "rare_boss_trophy": "pedestal",
}
_MAX_PLAYER_COORD: float = 1e7


def _is_finite_real(v: object) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError, OverflowError):
        return False


def _is_valid_xyz(x: object, y: object, z: object) -> bool:
    return (
        _is_finite_real(x)
        and _is_finite_real(y)
        and _is_finite_real(z)
        and max(abs(float(x)), abs(float(y)), abs(float(z))) <= _MAX_PLAYER_COORD
    )


def _is_valid_block_xyz(x: object, y: object, z: object) -> bool:
    max_c = int(_MAX_PLAYER_COORD)
    return all(
        isinstance(v, int) and not isinstance(v, bool) and abs(v) <= max_c
        for v in (x, y, z)
    )


def _is_valid_pos(pos: object) -> bool:
    return isinstance(pos, Vec3) and _is_valid_xyz(pos.x, pos.y, pos.z)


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
        self.elite_camps: dict[str, dict[str, Any]] = {}
        self.projectiles: list[ProjectileEntity] = []
        self.drops: list[DropEntity] = []
        self.npcs: dict[str, NpcEntity] = settlements_runtime.hydrate_npcs(self.world.settlement_plan)
        self.active_chest_id: str | None = None
        self.active_settlement_id: str | None = None
        self._portal_cooldown: float = 0.0
        self._safe_zone_toast_cd: float = 0.0
        self._raid_sheltered_in_safe_zone: bool = False
        self._last_safe_zone_id: str | None = None
        self._mob_spawn_timer = 4.0
        self._starvation_warn_cd = 0.0
        self._autosave_timer = 0.0
        self._pending_dirty_chunks: set[tuple[int, int]] = set()
        self._pending_events: list[GameEvent] = []
        self._physics_cues: list[PhysicsCue] = []
        self._move_vel_x: float = 0.0
        self._move_vel_z: float = 0.0
        self._mining_chip_timer: float = 0.0
        self._proj_ignore_cells: dict[int, tuple[ProjectileEntity, tuple[int, int, int]]] = {}
        self._mob_seq = 0
        self._proj_seq = 0
        self._drop_seq = 0
        self._biome_dir_cache: dict[tuple[BiomeId, int, int], tuple[float, float, float] | None] = {}
        self._in_step: bool = False
        self._tick_blocked_cells: set[tuple[int, int, int]] | None = None
        self._tick_trophy_summary: dict[str, float] | None = None
        self._tick_equip_bonuses: dict[str, Any] | None = None
        self._berserk_lifesteal_timer: float = 0.0
        self._berserk_lifesteal_bonus: float = 0.0
        self._guaranteed_crit_timer: float = 0.0
        self._hunters_mark_target_id: str | None = None
        self._hunters_mark_timer: float = 0.0
        self._aegis_thorns_timer: float = 0.0
        self._aegis_thorns_bonus: float = 0.0
        self._camp_check_timer: float = 6.0
        self._elite_camp_scan_timer: float = 0.0
        self._hazard_zones: list[dict[str, Any]] = []

        if snapshot is not None:
            persistence.restore_snapshot(self, snapshot)
        else:
            spawn_pos = Vec3(0.5, float(self.world.get_surface_y(0, 0)) + 0.05, 0.5)
            self.player = PlayerState(pos=spawn_pos, respawn_anchor=spawn_pos.copy())
            plan = self.world.settlement_plan
            if "start_city" in plan.settlement_by_id and "start_city" not in self.player.discovered_settlements:
                self.player.discovered_settlements.append("start_city")
            cur_sz = plan.safe_zone_at(self.player.pos.x, self.player.pos.z)
            self._last_safe_zone_id = cur_sz.settlement_id if cur_sz is not None else None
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

    def emit_physics_cue(self, cue: PhysicsCue) -> None:
        """일시적 물리 연출 단서를 유한성 검증·상한 적용 후 큐에 적재한다."""
        if not isinstance(cue, PhysicsCue):
            return
        if len(self._physics_cues) >= MAX_PHYSICS_CUES_PER_TICK:
            return
        if not isinstance(cue.kind, str):
            return
        kind = cue.kind.strip()
        if not kind:
            return
        if not isinstance(cue.pos, Vec3):
            return
        px = _finite_float(cue.pos.x, math.nan)
        py = _finite_float(cue.pos.y, math.nan)
        pz = _finite_float(cue.pos.z, math.nan)
        if not (math.isfinite(px) and math.isfinite(py) and math.isfinite(pz)):
            return
        if max(abs(px), abs(py), abs(pz)) > 1e7:
            return

        if isinstance(cue.normal, Vec3):
            nx = _finite_float(cue.normal.x, 0.0)
            ny = _finite_float(cue.normal.y, 1.0)
            nz = _finite_float(cue.normal.z, 0.0)
            nlen = math.hypot(nx, ny, nz)
            if math.isfinite(nlen) and nlen > 1e-6:
                normal = Vec3(nx / nlen, ny / nlen, nz / nlen)
            else:
                normal = Vec3(0.0, 1.0, 0.0)
        else:
            normal = Vec3(0.0, 1.0, 0.0)

        if isinstance(cue.vel, Vec3):
            vx = clamp(_finite_float(cue.vel.x, 0.0), -1e4, 1e4)
            vy = clamp(_finite_float(cue.vel.y, 0.0), -1e4, 1e4)
            vz = clamp(_finite_float(cue.vel.z, 0.0), -1e4, 1e4)
            vel = Vec3(vx, vy, vz)
        else:
            vel = Vec3(0.0, 0.0, 0.0)

        intensity = clamp(_finite_float(cue.intensity, 0.0), 0.0, 5.0)
        radius = clamp(_finite_float(cue.radius, 0.0), 0.0, 64.0)
        material = cue.material.strip() if isinstance(cue.material, str) and cue.material.strip() else "stone"
        color_hex = cue.color_hex.strip() if isinstance(cue.color_hex, str) and cue.color_hex.strip() else "#CBD5E1"
        self._physics_cues.append(
            PhysicsCue(
                kind=kind,
                pos=Vec3(px, py, pz),
                normal=normal,
                vel=vel,
                intensity=intensity,
                material=material,
                color_hex=color_hex,
                radius=radius,
            )
        )

    def consume_physics_cues(self) -> list[PhysicsCue]:
        """누적된 물리 연출 단서 목록을 반환하고 큐를 비운다."""
        out = list(self._physics_cues)
        self._physics_cues.clear()
        return out

    def _stairs_step_query(self) -> Callable[[int, int, int], bool] | None:
        plan = self.world.settlement_plan
        stairs = {
            pos for pos, st in self.structures.items()
            if st.structure_type in _STAIR_STRUCTURE_TYPES
        }
        if not stairs:
            return plan.is_road_step
        return lambda x, y, z: (x, y, z) in stairs or plan.is_road_step(x, y, z)

    def _ground_surface_material(self, pos: Vec3) -> SurfaceMaterial:
        if not _is_valid_pos(pos):
            return get_surface_material(BlockId.STONE)
        bx = math.floor(pos.x)
        by = math.floor(pos.y - 0.15)
        bz = math.floor(pos.z)
        st = self.structures.get((bx, by, bz))
        if st is not None:
            if "stone" in st.structure_type or st.structure_type == "furnace":
                return get_surface_material(BlockId.STONE)
            return get_surface_material(BlockId.PLANKS)
        bid = self.world.get_block(bx, by, bz)
        if bid == BlockId.AIR and by > 0:
            bid = self.world.get_block(bx, by - 1, bz)
        return get_surface_material(bid if bid != BlockId.AIR else BlockId.STONE)

    def _safe_spawn_pos(self) -> Vec3:
        return Vec3(0.5, float(self.world.get_surface_y(0, 0)) + 0.05, 0.5)

    def _ensure_valid_player_pos(self) -> bool:
        p = self.player
        if not _is_valid_pos(p.respawn_anchor):
            p.respawn_anchor = self._safe_spawn_pos()
        if not _is_valid_pos(p.pos):
            p.pos = p.respawn_anchor.copy()
            p.vel = Vec3(0.0, 0.0, 0.0)
            self._reset_player_kinematics()
            return False
        return True

    def _reset_player_kinematics(self) -> None:
        p = self.player
        p.impulse_x = 0.0
        p.impulse_z = 0.0
        p.jump_buffer_timer = 0.0
        p.was_on_ground = True
        p.air_time = 0.0
        p.last_land_speed = 0.0
        p.land_impact = 0.0
        p.in_water = False
        p.swim_submersion = 0.0
        p.dash_timer = 0.0
        p.dash_dir_x = 0.0
        p.dash_dir_z = 0.0
        p.step_distance = 0.0
        self._move_vel_x = 0.0
        self._move_vel_z = 0.0

    def _blocked_structure_cells(self) -> set[tuple[int, int, int]]:
        if self._in_step and self._tick_blocked_cells is not None:
            return self._tick_blocked_cells
        cells = {
            pos for pos, st in self.structures.items()
            if (sdef := STRUCTURES.get(st.structure_type)) and sdef.solid and not (sdef.is_door and st.is_open)
        }
        if self._in_step:
            self._tick_blocked_cells = cells
        return cells

    def _invalidate_step_caches(self) -> None:
        self._tick_blocked_cells = None
        self._tick_trophy_summary = None
        self._tick_equip_bonuses = None

    def on_equipment_changed(self) -> None:
        """장비 착용·해제·세트 변경 직후 파생 스탯 캐시를 무효화하고 HP·스태미나·보호막 상한을 클램프한다."""
        self._invalidate_step_caches()
        p = self.player
        max_hp = self.effective_max_hp()
        max_stam = self.effective_max_stamina()
        if _is_finite_real(p.hp):
            p.hp = min(float(p.hp), max_hp)
        if _is_finite_real(p.stamina):
            p.stamina = min(float(p.stamina), max_stam)
        se = getattr(p, "status_effects", None)
        if isinstance(se, dict) and status_engine.STATUS_SHIELD in se:
            entry = status_engine.sanitize_status_entry(
                se.get(status_engine.STATUS_SHIELD),
                expected_id=status_engine.STATUS_SHIELD,
            )
            cap = max_hp * status_engine.SHIELD_MAX_HP_RATIO
            if entry is None or cap <= 0.0:
                se.pop(status_engine.STATUS_SHIELD, None)
            elif entry["power"] > cap:
                entry["power"] = cap
                se[status_engine.STATUS_SHIELD] = entry

    def _spawn_monster(self, enemy_id: str, wx: int, wz: int, is_raider: bool = False) -> MonsterEntity | None:
        return bosses.spawn_monster(self, enemy_id, wx, wz, is_raider)

    def _kill_monster(self, mob: MonsterEntity, events: list[GameEvent]) -> None:
        bosses.kill_monster(self, mob, events)

    def _damage_monster(self, mob: MonsterEntity, dmg: int, knock: float, src_x: float, src_z: float, hit_stop: float, is_crit: bool, events: list[GameEvent]) -> float:
        return bosses.damage_monster(self, mob, dmg, knock, src_x, src_z, hit_stop, is_crit, events)

    def _damage_player(
        self,
        raw_atk: float,
        events: list[GameEvent],
        *,
        src_x: float | None = None,
        src_z: float | None = None,
        knock: float = 0.0,
        attacker_mob: MonsterEntity | None = None,
    ) -> None:
        bosses.damage_player(
            self,
            raw_atk,
            events,
            src_x=src_x,
            src_z=src_z,
            knock=knock,
            attacker_mob=attacker_mob,
        )

    def _update_ambient_spawns(self, dt: float) -> None:
        bosses.update_ambient_spawns(self, dt)

    def _populate_chunk_landmarks(self, added_chunks: list[tuple[int, int]], events: list[GameEvent] | None = None) -> None:
        del events
        landmarks.populate_chunk_landmarks(self, added_chunks)

    def _in_reach(self, bpos: tuple[int, int, int]) -> bool:
        p = self.player
        if not _is_valid_pos(p.pos):
            return False
        if not isinstance(bpos, (tuple, list)) or len(bpos) != 3:
            return False
        bx, by, bz = bpos
        if not _is_valid_block_xyz(bx, by, bz):
            return False
        return math.hypot(float(bx) + 0.5 - p.pos.x, float(by) + 0.5 - (p.pos.y + 1.0), float(bz) + 0.5 - p.pos.z) <= REACH_DIST

    def _clear_mining(self) -> None:
        self.player.mining_target = None
        self.player.mining_progress = 0.0
        self.player.mining_needed = 0.0
        self._mining_chip_timer = 0.0

    def _reset_fishing(self) -> None:
        self.fishing.reset()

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
        if self._in_step and self._tick_trophy_summary is not None:
            return self._tick_trophy_summary
        summary = bosses.trophy_buff_summary(self)
        if self._in_step:
            self._tick_trophy_summary = summary
        return summary

    def equipment_bonuses(self) -> dict[str, Any]:
        """7슬롯 장비 및 세트 보너스 집계 결과를 반환한다(틱 내 캐시 적용)."""
        if self._in_step and self._tick_equip_bonuses is not None:
            return self._tick_equip_bonuses
        comp = getattr(self.inventory, "compute_equipment_bonuses", None)
        if callable(comp):
            bonuses = comp()
        else:
            bonuses = {
                "attack": 0,
                "defense": self.inventory.armor_defense(),
                "crit_chance": 0.0,
                "crit_mult": 0.0,
                "move_speed_mult": 0.0,
                "max_hp_bonus": 0.0,
                "max_stamina_bonus": 0.0,
                "lifesteal": 0.0,
                "thorns": 0.0,
                "harvest_yield_bonus": 0.0,
                "active_sets": {},
            }
        if self._in_step:
            self._tick_equip_bonuses = bonuses
        return bonuses

    def _non_weapon_equipment_attack_bonus(self) -> int:
        """보조장비·방어구·장신구 및 활성 세트 보너스의 공격력 합을 반환한다(주무기·도구 중복 합산 방지)."""
        total = 0
        eq = getattr(self.inventory, "equipment", None)
        set_counts: dict[str, int] = {}
        if isinstance(eq, dict):
            seen_slots: set[str] = set()
            for slot_key in _NON_WEAPON_ATK_SLOTS:
                if slot_key in seen_slots:
                    continue
                seen_slots.add(slot_key)
                stack = eq.get(slot_key)
                if stack is not None and stack.item_id in ITEMS:
                    total += int(ITEMS[stack.item_id].atk)
            for stack in eq.values():
                if stack is not None and stack.item_id in ITEMS:
                    sid = getattr(ITEMS[stack.item_id], "set_id", None)
                    if isinstance(sid, str) and sid:
                        set_counts[sid] = set_counts.get(sid, 0) + 1
        for set_id, cnt in set_counts.items():
            for sb in SET_BONUSES.get(set_id, ()):
                if cnt >= sb.required_pieces:
                    total += int(sb.atk_bonus)
        return total

    def effective_max_hp(self) -> float:
        eq_hp = max(0.0, _finite_float(self.equipment_bonuses().get("max_hp_bonus", 0.0), 0.0))
        return max(1.0, self.player.max_hp + self.trophy_buff_summary()["max_hp_bonus"] + eq_hp)

    def effective_max_stamina(self) -> float:
        eq_st = max(0.0, _finite_float(self.equipment_bonuses().get("max_stamina_bonus", 0.0), 0.0))
        return max(1.0, self.player.max_stamina + eq_st)

    def effective_move_speed_mult(self) -> float:
        eq_spd = _finite_float(self.equipment_bonuses().get("move_speed_mult", 0.0), 0.0)
        equip_mult = clamp(1.0 + eq_spd, 0.5, 1.8)
        return equip_mult * status_engine.move_speed_multiplier(self.player)

    def effective_weapon_id(self) -> str | None:
        active = self.active_item_stack()
        if active and active.item_id in ITEMS and ITEMS[active.item_id].kind.startswith("weapon_"):
            return active.item_id
        eq = self.inventory.equipment.get("weapon")
        return eq.item_id if eq and eq.item_id in ITEMS else None

    def effective_weapon(self) -> tuple[int, str, float, float, float]:
        """(weapon_atk, kind, speed, range, stamina_cost) 반환 (제단 공격 가호·장비/세트 보너스 포함)."""
        up_bonus = (
            self.player.gear_upgrades.get("weapon", 0) * 4
            + int(self.trophy_buff_summary()["attack_bonus"])
            + self._non_weapon_equipment_attack_bonus()
        )
        wid = self.effective_weapon_id()
        if wid is not None:
            idef = ITEMS[wid]
            return idef.atk + up_bonus, idef.kind, idef.attack_speed, idef.attack_range, idef.stamina_cost
        return up_bonus, "weapon_sword", 0.34, 2.2, 0.0

    def effective_armor_defense(self) -> int:
        eq_def = int(_finite_float(self.equipment_bonuses().get("defense", self.inventory.armor_defense()), 0.0))
        return (
            self.player.base_defense
            + eq_def
            + self.player.gear_upgrades.get("armor", 0) * 4
            + int(self.trophy_buff_summary()["defense_bonus"])
        )

    def equip_skill(self, slot_index: int, skill_id: str) -> ActionResult:
        """해금된 스킬을 4슬롯 로드아웃(`equipped_skills[0..3]`)에 장착한다."""
        if isinstance(slot_index, bool) or not isinstance(slot_index, int) or not (0 <= slot_index < SKILL_SLOT_COUNT):
            return ActionResult(False, "invalid_slot")
        if not isinstance(skill_id, str) or skill_id not in SKILLS:
            return ActionResult(False, "invalid_skill")
        p = self.player
        unlocked = getattr(p, "unlocked_skills", None)
        if unlocked is not None and skill_id not in unlocked:
            return ActionResult(False, "skill_locked")
        eq = getattr(p, "equipped_skills", None)
        if not isinstance(eq, list):
            return ActionResult(False, "no_loadout")
        while len(eq) < SKILL_SLOT_COUNT:
            eq.append("")
        for i in range(SKILL_SLOT_COUNT):
            if eq[i] == skill_id and i != slot_index:
                eq[i] = ""
        eq[slot_index] = skill_id
        p.skill_cooldowns.setdefault(skill_id, 0.0)
        return ActionResult(True, data={"slot": slot_index, "skill_id": skill_id})

    def unequip_skill(self, slot_index: int) -> ActionResult:
        """지정 스킬 슬롯(`0..3`)의 장착을 해제한다."""
        if isinstance(slot_index, bool) or not isinstance(slot_index, int) or not (0 <= slot_index < SKILL_SLOT_COUNT):
            return ActionResult(False, "invalid_slot")
        eq = getattr(self.player, "equipped_skills", None)
        if not isinstance(eq, list) or slot_index >= len(eq):
            return ActionResult(False, "no_loadout")
        prev = eq[slot_index]
        eq[slot_index] = ""
        return ActionResult(True, data={"slot": slot_index, "removed": prev})

    def effective_tool(self) -> tuple[float, str]:
        """활성 핫바 또는 장착 도구 슬롯에서 (tool_power, tool_kind)를 반환."""
        for stack in (self.active_item_stack(), self.inventory.equipment.get("tool")):
            if stack and stack.item_id in ITEMS:
                idef = ITEMS[stack.item_id]
                if idef.kind == "tool_pickaxe" or idef.kind == "weapon_axe" or getattr(idef, "weapon_class", "") == "axe":
                    return idef.tool_power, ("weapon_axe" if getattr(idef, "weapon_class", "") == "axe" else idef.kind)
        return 1.0, "none"

    def near_station(self, station_type: str) -> bool:
        if not isinstance(station_type, str):
            return False
        p = self.player.pos
        if not _is_valid_pos(p):
            return False
        for st in self.structures.values():
            if st.structure_type != station_type or not _is_valid_xyz(st.x, st.y, st.z):
                continue
            if math.hypot(st.x + 0.5 - p.x, st.y - p.y, st.z + 0.5 - p.z) <= STATION_RADIUS:
                return True
        return station_type in self.world.settlement_plan.nearby_station_types(p.x, p.y, p.z, STATION_RADIUS)

    def near_stations(self) -> frozenset[str]:
        return frozenset(sid for sid, sdef in STRUCTURES.items() if sdef.is_station and self.near_station(sid))

    def craft_availability(self, recipe: RecipeDef) -> CraftAvailability:
        return compute_craft_availability(self.inventory, recipe, near_stations=self.near_stations())

    def upgrade_info(self, slot_key: str) -> UpgradeInfo:
        norm_key = "armor" if slot_key == "body" else slot_key
        if norm_key not in _UPGRADE_DELTAS:
            return UpgradeInfo(slot_key, 0, MAX_UPGRADE_LEVEL, {}, {}, False, "", 0.0, False)
        level = max(0, min(MAX_UPGRADE_LEVEL, self.player.gear_upgrades.get(norm_key, 0)))
        costs = dict(UPGRADE_COSTS.get(level, ()))
        missing = {iid: (ow, req) for iid, req in costs.items() if (ow := self.inventory.count_item(iid)) < req}
        has_station = self.near_station("workbench") or self.near_station("furnace") or self.near_station("smithy_anvil")
        stat_key, stat_val = _UPGRADE_DELTAS[norm_key]
        if level >= MAX_UPGRADE_LEVEL:
            stat_val = 0.0
        return UpgradeInfo(norm_key, level, MAX_UPGRADE_LEVEL, costs, missing, has_station, stat_key, stat_val, level < MAX_UPGRADE_LEVEL and has_station and not missing)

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
            if (idef.place_block_id is not None or idef.place_structure is not None) and self.world.settlement_plan.is_protected_block(x, y, z):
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
                and not self.world.settlement_plan.is_protected_block(x, y, z)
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
        """청크를 할당하지 않고 순수 생성기 수학으로 가장 가까운 바이옴 방향(단위벡터, 거리)을 찾는다(청크별 캐시)."""
        try:
            target = biome_id if isinstance(biome_id, BiomeId) else BiomeId(biome_id)
        except ValueError:
            return None
        if not _is_valid_pos(self.player.pos):
            return None
        px, pz = math.floor(self.player.pos.x), math.floor(self.player.pos.z)
        if self.world.get_biome(px, pz) == target:
            return (0.0, 0.0, 0.0)
        cx, _ = floor_div_mod(px, CHUNK_SIZE)
        cz, _ = floor_div_mod(pz, CHUNK_SIZE)
        cache_key = (target, cx, cz)
        if cache_key in self._biome_dir_cache:
            return self._biome_dir_cache[cache_key]
        step, best, best_dist = 12, None, float("inf")
        sample_biome = self.world.generator.sample_biome
        for ring in range(1, 41):
            r = ring * step
            for offset in range(-r, r + 1, step):
                for dx, dz in ((offset, -r), (offset, r), (-r, offset), (r, offset)):
                    if (abs(dx) == r or abs(dz) == r) and sample_biome(px + dx, pz + dz) == target:
                        d = math.hypot(dx, dz)
                        if d < best_dist:
                            best_dist, best = d, (dx / d, dz / d, d)
            if best is not None and best_dist <= (ring + 1) * step:
                break
        if len(self._biome_dir_cache) >= 64:
            self._biome_dir_cache.clear()
        self._biome_dir_cache[cache_key] = best
        return best

    def nearest_interactable(self, max_dist: float = 4.2) -> InteractPrompt | None:
        """interact_nearest와 동일한 우선순위·거리 한도로 상호작용 프롬프트를 반환한다."""
        if not _is_finite_real(max_dist) or float(max_dist) <= 0.0:
            return None
        max_dist = float(max_dist)
        p = self.player
        if not _is_valid_pos(p.pos):
            return None
        if self.fishing.active:
            return InteractPrompt("fishing", tr("label.fishing_bite_prompt") if self.fishing.phase == "bite" else tr("label.fishing_reel"), "F")
        if p.riding_vehicle_id is not None and p.riding_vehicle_id in self.vehicles:
            return InteractPrompt("vehicle", tr(f"label.riding_{self.vehicles[p.riding_vehicle_id].kind}"), "F")
        for stone in self.gravestones:
            if not _is_valid_pos(stone.pos):
                continue
            if math.hypot(stone.pos.x - p.pos.x, stone.pos.z - p.pos.z) <= min(3.5, max_dist):
                return InteractPrompt("gravestone", tr("label.gravestone"), "F")
        for veh in self.vehicles.values():
            if not _is_valid_pos(veh.pos):
                continue
            if math.hypot(veh.pos.x - p.pos.x, veh.pos.z - p.pos.z) <= min(3.2, max_dist):
                return InteractPrompt("vehicle", tr(f"item.{veh.kind}"), "F")
        crop_lim = min(3.6, max_dist)
        for crop in self.crops.values():
            if crop.stage >= 3 and _is_valid_xyz(crop.x, crop.y, crop.z) and math.hypot(crop.x + 0.5 - p.pos.x, crop.y - p.pos.y, crop.z + 0.5 - p.pos.z) <= crop_lim:
                return InteractPrompt("crop", tr("item.wheat"), "F")
        best, best_dist = None, min(3.8, max_dist)
        for st in self.structures.values():
            sdef = STRUCTURES.get(st.structure_type)
            if not sdef or (
                not sdef.interactable
                and st.structure_type not in bosses.PEDESTAL_BOSS_MAP
                and st.structure_type != "rare_boss_trophy"
            ):
                continue
            if st.structure_type == "farmland_plot" and (st.x, st.y, st.z) in self.crops:
                continue
            if not _is_valid_xyz(st.x, st.y, st.z):
                continue
            d = math.hypot(st.x + 0.5 - p.pos.x, st.y - p.pos.y, st.z + 0.5 - p.pos.z)
            if d < best_dist:
                best_dist, best = d, st
        sett_cand = settlements_runtime.find_nearest_settlement_interactable(self, max_dist)
        if sett_cand is not None and (best is None or sett_cand.distance < best_dist):
            return InteractPrompt(sett_cand.target_kind, sett_cand.label, "F", station_tab=sett_cand.station_tab)
        if best is None:
            return None
        sdef = STRUCTURES[best.structure_type]
        if sdef.is_station:
            return InteractPrompt("station", tr(sdef.name_key), "F", station_tab=sdef.craft_category)
        if best.structure_type in bosses.PEDESTAL_BOSS_MAP or best.structure_type == "rare_boss_trophy":
            return InteractPrompt("pedestal", tr(sdef.name_key), "F")
        return InteractPrompt(_STRUCT_PROMPT_KIND.get(best.structure_type, best.structure_type), tr(sdef.name_key), "F")

    def active_ambient_track(self) -> str:
        """보스 > 야간 > 현재 바이옴 순으로 배경 앰비언트 트랙 이름을 반환한다."""
        if self.active_boss() is not None:
            return "ambient_boss"
        if self.clock.phase == DayPhase.NIGHT:
            return "ambient_night"
        if not _is_valid_pos(self.player.pos):
            return "ambient_meadow"
        return _AMBIENT_TRACK_MAP.get(self.world.get_biome(math.floor(self.player.pos.x), math.floor(self.player.pos.z)), "ambient_meadow")

    def safe_zone_at(self, x: float | None = None, z: float | None = None) -> SettlementRecord | None:
        """지정 좌표(생략 시 플레이어 현재 위치)가 속한 안전지대 거점을 반환한다."""
        qx = self.player.pos.x if x is None else x
        qz = self.player.pos.z if z is None else z
        if not (_is_finite_real(qx) and _is_finite_real(qz)):
            return None
        fx, fz = float(qx), float(qz)
        if max(abs(fx), abs(fz)) > _MAX_PLAYER_COORD:
            return None
        return self.world.settlement_plan.safe_zone_at(fx, fz)

    def is_in_safe_zone(self, x: float | None = None, z: float | None = None) -> bool:
        return self.safe_zone_at(x, z) is not None

    def current_settlement(self) -> SettlementRecord | None:
        return self.safe_zone_at()

    def list_settlements(self) -> list[SettlementSummary]:
        return settlements_runtime.list_settlements(self)

    def nearest_settlement(self, kind: str | None = None) -> SettlementSummary | None:
        return settlements_runtime.nearest_settlement(self, kind=kind)

    def list_portals(self) -> list[PortalInfo]:
        return settlements_runtime.list_portals(self)

    def shop_catalog(self) -> list[ShopEntry]:
        return economy.shop_catalog()

    def shop_sell_price(self, item_id: str) -> int:
        return economy.shop_sell_price(item_id)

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
        norm_key = "armor" if slot_key == "body" else slot_key
        info = self.upgrade_info(norm_key)
        if norm_key not in _UPGRADE_DELTAS:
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
        self.player.gear_upgrades[norm_key] = new_level
        self._pending_events.append(make_event(EventKind.UPGRADE_DONE, slot_key=norm_key, level=new_level))
        return ActionResult(True, data={"slot": norm_key, "level": new_level})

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
        if chest_st is None or chest_st.structure_type not in _CHEST_STRUCTURE_TYPES or not self._in_reach((chest_st.x, chest_st.y, chest_st.z)):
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
            return ActionResult(False, "toast.backpack_empty", data={"moved_slots": 0, "moved_qty": 0, "chest_full": False})
        return ActionResult(True, data={"moved_slots": moved_slots, "moved_qty": moved_qty, "remaining_slots": rem})

    def nearest_reclaimable_vehicle(self, max_dist: float = transport.VEHICLE_RECLAIM_RANGE) -> str | None:
        return transport.nearest_reclaimable_vehicle(self, max_dist)

    def reclaim_vehicle(self, vehicle_id: str) -> ActionResult:
        return transport.reclaim_vehicle(self, vehicle_id)

    def list_waypoints(self) -> list[StructureInstance]:
        return transport.list_waypoints(self)

    def teleport_to_waypoint(self, struct_id: str) -> tuple[ActionResult, list[GameEvent]]:
        return transport.teleport_to_waypoint(self, struct_id)

    def teleport_to_portal(self, settlement_id: str) -> tuple[ActionResult, list[GameEvent]]:
        return settlements_runtime.teleport_to_portal(self, settlement_id)

    def shop_buy(self, item_id: str, qty: int = 1) -> tuple[ActionResult, list[GameEvent]]:
        return economy.shop_buy(self, item_id, qty)

    def shop_sell(self, item_id: str, qty: int = 1) -> tuple[ActionResult, list[GameEvent]]:
        return economy.shop_sell(self, item_id, qty)

    def rest_at_inn(
        self,
        settlement_id: str | None = None,
        *,
        advance_to_morning: bool = False,
    ) -> tuple[ActionResult, list[GameEvent]]:
        return settlements_runtime.rest_at_inn(self, settlement_id, advance_to_morning=advance_to_morning)

    def _clear_skill_buff_timers(self) -> None:
        self._berserk_lifesteal_timer = 0.0
        self._berserk_lifesteal_bonus = 0.0
        self._guaranteed_crit_timer = 0.0
        self._hunters_mark_target_id = None
        self._hunters_mark_timer = 0.0
        self._aegis_thorns_timer = 0.0
        self._aegis_thorns_bonus = 0.0

    def respawn_player(self) -> ActionResult:
        p = self.player
        p.riding_vehicle_id = None
        self.active_settlement_id = None
        self._clear_mining()
        self._reset_fishing()
        self._reset_player_kinematics()
        self._clear_skill_buff_timers()
        self._hazard_zones.clear()
        p.dash_inv_timer = 0.0
        se = getattr(p, "status_effects", None)
        if isinstance(se, dict):
            se.clear()
        if not _is_valid_pos(p.respawn_anchor):
            p.respawn_anchor = self._safe_spawn_pos()
        p.pos, p.vel = p.respawn_anchor.copy(), Vec3(0.0, 0.0, 0.0)
        added, _ = self.world.update_loaded_chunks(p.pos.x, p.pos.z, load_radius=LOAD_RADIUS)
        if added:
            self._populate_chunk_landmarks(added, [])
        submersion, _ = compute_submersion(p.pos, PLAYER_HEIGHT, self.world)
        p.swim_submersion = submersion
        p.in_water = (submersion > 0.08) or is_in_water(p.pos, PLAYER_HEIGHT, self.world)
        safe_hunger = _finite_float(p.hunger, 50.0)
        p.hp, p.stamina, p.hunger, p.hit_inv_timer = self.effective_max_hp(), self.effective_max_stamina(), max(50.0, safe_hunger), 1.5
        cur_sz = self.safe_zone_at()
        self._last_safe_zone_id = cur_sz.settlement_id if cur_sz is not None else None
        self.mode = GameMode.PLAYING
        return ActionResult(True)

    def summon_boss(self, boss_id: str, events: list[GameEvent]) -> MonsterEntity | None:
        return bosses.summon_boss(self, boss_id, events)

    def summon_rare_boss(self, boss_id: str, events: list[GameEvent] | None = None) -> MonsterEntity | None:
        return bosses.summon_rare_boss(self, boss_id, events=events)

    def throw_combat_bomb(self, item_id: str, events: list[GameEvent] | None = None) -> ActionResult:
        evs = events if events is not None else self._pending_events
        return bosses.throw_combat_bomb(self, item_id, evs)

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
        if not _is_valid_pos(p.pos):
            return ActionResult(False, "toast.out_of_range"), events
        for idx, stone in enumerate(self.gravestones):
            if not _is_valid_pos(stone.pos):
                continue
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
            if not _is_valid_pos(veh.pos):
                continue
            if math.hypot(veh.pos.x - p.pos.x, veh.pos.z - p.pos.z) <= 3.2:
                self._clear_mining()
                self._reset_player_kinematics()
                p.riding_vehicle_id, p.pos = veh.vehicle_id, Vec3(veh.pos.x, veh.pos.y + 0.35, veh.pos.z)
                events.append(make_event(EventKind.VEHICLE_TOGGLE, kind=veh.kind, mounted=True))
                events.append(make_event(EventKind.TOAST, text=tr("toast.vehicle_mount", name=tr(f"item.{veh.kind}"))))
                return ActionResult(True, data={"mounted": True, "kind": veh.kind}), events
        for cpos, crop in list(self.crops.items()):
            if crop.stage >= 3 and _is_valid_xyz(crop.x, crop.y, crop.z) and math.hypot(crop.x + 0.5 - p.pos.x, crop.y - p.pos.y, crop.z + 0.5 - p.pos.z) <= 3.6:
                lifestyle.harvest_crop(self, cpos, events)
                return ActionResult(True, data={"harvested": True}), events
        best, best_dist = None, 3.8
        fallback_plot, fallback_dist = None, 3.8
        for st in self.structures.values():
            sdef = STRUCTURES.get(st.structure_type)
            if not sdef or (
                not sdef.interactable
                and st.structure_type not in bosses.PEDESTAL_BOSS_MAP
                and st.structure_type != "rare_boss_trophy"
            ):
                continue
            if not _is_valid_xyz(st.x, st.y, st.z):
                continue
            d = math.hypot(st.x + 0.5 - p.pos.x, st.y - p.pos.y, st.z + 0.5 - p.pos.z)
            # 점유 농지보다 다른 상호작용 구조물을 우선해 HUD 프롬프트와 실행 대상을 일치시킴
            if st.structure_type == "farmland_plot" and (st.x, st.y, st.z) in self.crops:
                if d < fallback_dist:
                    fallback_dist, fallback_plot = d, st
                continue
            if d < best_dist:
                best_dist, best = d, st
        sett_cand = settlements_runtime.find_nearest_settlement_interactable(self, 4.2)
        if sett_cand is not None and (best is None or sett_cand.distance < best_dist):
            if sett_cand.target_kind == "shop":
                self.active_settlement_id = sett_cand.settlement_id
                self.mode = GameMode.SHOP
                return ActionResult(True, data={"station": "shop", "settlement_id": sett_cand.settlement_id}), events
            if sett_cand.target_kind == "inn":
                self.active_settlement_id = sett_cand.settlement_id
                self.mode = GameMode.INN
                return ActionResult(True, data={"station": "inn", "settlement_id": sett_cand.settlement_id}), events
            if sett_cand.target_kind == "portal":
                self.active_settlement_id = sett_cand.settlement_id
                self.mode = GameMode.PORTAL
                return ActionResult(True, data={"station": "portal", "settlement_id": sett_cand.settlement_id}), events
            if sett_cand.target_kind == "station" and sett_cand.station_type in STRUCTURES:
                sdef = STRUCTURES[sett_cand.station_type]
                self.mode = GameMode.INVENTORY
                events.append(make_event(EventKind.TOAST, text=tr("toast.station_ready", name=tr(sdef.name_key))))
                return (
                    ActionResult(
                        True,
                        data={
                            "station": sett_cand.station_type,
                            "station_tab": sdef.craft_category,
                            "settlement_id": sett_cand.settlement_id,
                        },
                    ),
                    events,
                )
            if sett_cand.target_kind == "npc":
                npc = self.npcs.get(sett_cand.npc_id or "")
                if npc is not None:
                    events.append(make_event(EventKind.TOAST, text=settlements_runtime.npc_greeting_text(npc, self)))
                    return (
                        ActionResult(
                            True,
                            data={"npc_id": npc.npc_id, "role": npc.role, "settlement_id": npc.settlement_id},
                        ),
                        events,
                    )
        if best is None:
            best = fallback_plot
        if best is None:
            return ActionResult(False, "toast.out_of_range"), events
        sdef = STRUCTURES[best.structure_type]
        if best.structure_type == "campfire":
            if self.mode != GameMode.PLAYING or not _is_finite_real(p.hp) or float(p.hp) <= 0.0:
                return ActionResult(False, "player_dead"), events
            first_act = not best.activated
            best.activated = True
            p.respawn_anchor = Vec3(best.x + 0.5, float(best.y) + 0.2, best.z + 0.5)
            if first_act:
                p.hp = min(self.effective_max_hp(), p.hp + 20.0 * status_engine.healing_multiplier(p))
            events.append(make_event(EventKind.TOAST, text=tr("toast.campfire_healed") if first_act else tr("toast.campfire_set")))
            return ActionResult(True, data={"station": "campfire", "healed": first_act}), events
        if sdef.is_door:
            defense.toggle_door(self, best, events)
            return ActionResult(True, data={"is_open": best.is_open}), events
        if best.structure_type in _CHEST_STRUCTURE_TYPES:
            self.active_chest_id = best.struct_id
            self.chests.setdefault(best.struct_id, make_empty_chest())
            self.mode = GameMode.STORAGE
            return ActionResult(True, data={"station": best.structure_type, "chest_id": best.struct_id}), events
        if best.structure_type == "waypoint_obelisk":
            self.mode = GameMode.WAYPOINT
            return ActionResult(True, data={"station": "waypoint_obelisk"}), events
        if best.structure_type == "farmland_plot":
            if (best.x, best.y, best.z) in self.crops:
                return ActionResult(False, tr("toast.farmland_occupied")), events
            active = self.active_item_stack()
            active_def = ITEMS.get(active.item_id) if active else None
            if active_def and active_def.kind == "seed":
                if lifestyle.try_plant_seed(self, (best.x, best.y, best.z), events):
                    return ActionResult(True, data={"planted": True}), events
                return ActionResult(False, tr("toast.farmland_blocked")), events
            return ActionResult(False, "toast.no_materials"), events
        if sdef.is_station:
            self.mode = GameMode.INVENTORY
            events.append(make_event(EventKind.TOAST, text=tr("toast.station_ready", name=tr(sdef.name_key))))
            return ActionResult(True, data={"station": best.structure_type, "station_tab": sdef.craft_category}), events
        if best.structure_type in bosses.PEDESTAL_BOSS_MAP or best.structure_type == "rare_boss_trophy":
            events.append(make_event(EventKind.TOAST, text=tr("toast.pedestal_active", name=tr(sdef.name_key))))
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
        self.active_settlement_id = None
        self._in_step = True
        self._invalidate_step_caches()
        try:
            if self._pending_events:
                events.extend(self._pending_events)
                self._pending_events.clear()
            self.play_seconds = max(0.0, _finite_float(self.play_seconds, 0.0)) + dt
            self._autosave_timer = max(0.0, _finite_float(self._autosave_timer, 0.0)) + dt
            p = self.player
            if not _is_finite_real(p.max_hp) or float(p.max_hp) <= 0.0:
                p.max_hp = 100.0
            if not _is_finite_real(p.max_stamina) or float(p.max_stamina) <= 0.0:
                p.max_stamina = 100.0
            if not _is_finite_real(p.max_hunger) or float(p.max_hunger) <= 0.0:
                p.max_hunger = 100.0
            if not _is_finite_real(p.hp):
                p.hp = 0.0
            if not _is_finite_real(p.stamina):
                p.stamina = 0.0
            if not _is_finite_real(p.hunger):
                p.hunger = 0.0
            self._ensure_valid_player_pos()
            p.combo_timer = max(0.0, _finite_float(p.combo_timer, 0.0) - dt)
            if p.combo_timer == 0.0:
                p.combo_step = 0
            p.attack_cooldown = max(0.0, _finite_float(p.attack_cooldown, 0.0) - dt)
            p.dash_cooldown = max(0.0, _finite_float(p.dash_cooldown, 0.0) - dt)
            p.dash_inv_timer = max(0.0, _finite_float(p.dash_inv_timer, 0.0) - dt)
            p.hit_inv_timer = max(0.0, _finite_float(p.hit_inv_timer, 0.0) - dt)
            p.out_of_combat_timer = max(0.0, _finite_float(p.out_of_combat_timer, 0.0)) + dt
            for k in list(p.skill_cooldowns.keys()):
                p.skill_cooldowns[k] = max(0.0, _finite_float(p.skill_cooldowns[k], 0.0) - dt)
            self._portal_cooldown = max(0.0, _finite_float(self._portal_cooldown, 0.0) - dt)
            self._safe_zone_toast_cd = max(0.0, _finite_float(self._safe_zone_toast_cd, 0.0) - dt)
            self._berserk_lifesteal_timer = max(0.0, _finite_float(self._berserk_lifesteal_timer, 0.0) - dt)
            if self._berserk_lifesteal_timer == 0.0:
                self._berserk_lifesteal_bonus = 0.0
            self._guaranteed_crit_timer = max(0.0, _finite_float(self._guaranteed_crit_timer, 0.0) - dt)
            self._hunters_mark_timer = max(0.0, _finite_float(self._hunters_mark_timer, 0.0) - dt)
            if self._hunters_mark_timer == 0.0:
                self._hunters_mark_target_id = None
            self._aegis_thorns_timer = max(0.0, _finite_float(self._aegis_thorns_timer, 0.0) - dt)
            if self._aegis_thorns_timer == 0.0:
                self._aegis_thorns_bonus = 0.0
            lifestyle.update_buff_timers(self, dt)

            # 플레이어 상태이상 갱신·DoT 적용 및 안전지대 부정적 상태이상 즉시 정화 (§2.4)
            if self.is_in_safe_zone():
                status_engine.cleanse_negative_statuses(p)
            player_dot, _player_expired = status_engine.tick_statuses(
                p,
                dt,
                defense=float(self.effective_armor_defense()),
                is_boss=False,
            )
            if player_dot > 0.0 and not self.is_in_safe_zone():
                rem_dot, _ = status_engine.absorb_with_shield(p, player_dot)
                if rem_dot > 0.0:
                    p.hp = max(0.0, _finite_float(p.hp, 0.0) - rem_dot)
                    p.out_of_combat_timer = 0.0
            if not _is_finite_real(p.hp):
                p.hp = 0.0
            if p.hp <= 0.0 and self.mode != GameMode.DEAD:
                self._handle_player_death(events)
                return events

            was_raid_active, was_raid_spawned, pre_raid_damage = self.clock.raid_active, self.clock.raid_spawned_today, self.clock.raid_damage_taken
            raid_trigger, dawn_trigger = self.clock.advance(dt)
            bosses.handle_day_cycle_events(self, raid_trigger, dawn_trigger, was_raid_active, was_raid_spawned, pre_raid_damage, events)

            if inp.build_toggle_pressed:
                p.build_mode = not p.build_mode
            if inp.rotate_build_pressed:
                p.build_rotation = (p.build_rotation + 1) % 4
            raw_ax = _finite_float(inp.aim_dir_x, 0.0)
            raw_az = _finite_float(inp.aim_dir_z, 0.0)
            ax, az = normalize_2d(raw_ax, raw_az)
            if math.isfinite(ax) and math.isfinite(az) and (ax != 0.0 or az != 0.0):
                p.facing_x, p.facing_z = ax, az
            if p.riding_vehicle_id is not None:
                transport.update_vehicle_riding(self, dt, inp, events)
            else:
                self._update_player_movement(dt, inp, events)
            self._ensure_valid_player_pos()
            if self.is_in_safe_zone():
                status_engine.cleanse_negative_statuses(p)
            lifestyle.update_survival(self, dt, events)
            if inp.interact_pressed:
                events.extend(self.interact_nearest()[1])
                self._invalidate_step_caches()
                if self.mode != GameMode.PLAYING:
                    if not _is_finite_real(p.hp):
                        p.hp = 0.0
                    if p.hp <= 0.0 and self.mode != GameMode.DEAD:
                        self._handle_player_death(events)
                    return events
            for slot_idx, pressed in enumerate((
                inp.skill_1_pressed,
                inp.skill_2_pressed,
                inp.skill_3_pressed,
                bool(getattr(inp, "skill_4_pressed", False)),
            )):
                if pressed:
                    sid = resolve_equipped_skill(p, slot_idx)
                    if sid:
                        bosses.cast_skill(self, sid, events)
            self._handle_primary_secondary(dt, inp, events)
            self._invalidate_step_caches()

            self._ensure_valid_player_pos()
            added, _ = self.world.update_loaded_chunks(
                p.pos.x,
                p.pos.z,
                load_radius=LOAD_RADIUS,
                max_new_chunks=2,
            )
            if added:
                self._populate_chunk_landmarks(added, events)
            landmarks.update_landmark_discovery(self, events)
            settlements_runtime.update_settlement_discovery(self, events)
            if self.is_in_safe_zone():
                status_engine.cleanse_negative_statuses(p)
            lifestyle.update_crops(self, dt)
            lifestyle.update_fishing(self, dt, events)
            transport.update_vehicles(self, dt)
            defense.update_traps(self, dt, events)
            defense.update_turrets(self, dt, events)
            self._update_ambient_spawns(dt)
            bosses.update_monsters(self, dt, events)
            bosses.update_projectiles(self, dt, events)
            bosses.update_hazard_zones(self, dt, events)
            bosses.update_drops(self, dt, events)
            milestones.evaluate_milestones(self, events)
            if not _is_finite_real(p.hp):
                p.hp = 0.0
            if p.hp <= 0.0 and self.mode != GameMode.DEAD:
                self._handle_player_death(events)
            return events
        finally:
            self._in_step = False
            self._invalidate_step_caches()

    def _update_player_movement(self, dt: float, inp: InputState, events: list[GameEvent]) -> None:
        p = self.player
        if not self._ensure_valid_player_pos():
            return
        p.vel.x = clamp(_finite_float(p.vel.x, 0.0), -64.0, 64.0)
        p.vel.y = clamp(_finite_float(p.vel.y, 0.0), -64.0, 64.0)
        p.vel.z = clamp(_finite_float(p.vel.z, 0.0), -64.0, 64.0)
        fwd = clamp(_finite_float(inp.move_forward, 0.0), -1.0, 1.0)
        rgt = clamp(_finite_float(inp.move_right, 0.0), -1.0, 1.0)
        yaw_deg = _finite_float(inp.camera_yaw_deg, 45.0)
        p.impulse_x = clamp(_finite_float(p.impulse_x, 0.0), -IMPULSE_MAX_SPEED, IMPULSE_MAX_SPEED)
        p.impulse_z = clamp(_finite_float(p.impulse_z, 0.0), -IMPULSE_MAX_SPEED, IMPULSE_MAX_SPEED)
        self._move_vel_x = clamp(_finite_float(self._move_vel_x, 0.0), -64.0, 64.0)
        self._move_vel_z = clamp(_finite_float(self._move_vel_z, 0.0), -64.0, 64.0)
        p.land_impact = max(0.0, _finite_float(p.land_impact, 0.0) - dt * 4.5)
        p.jump_buffer_timer = max(0.0, _finite_float(p.jump_buffer_timer, 0.0))
        p.step_distance = max(0.0, _finite_float(p.step_distance, 0.0))
        p.air_time = max(0.0, _finite_float(p.air_time, 0.0))
        p.dash_timer = max(0.0, _finite_float(p.dash_timer, 0.0))
        fx_s, fz_s = normalize_2d(_finite_float(p.facing_x, 0.0), _finite_float(p.facing_z, 0.0))
        if not (math.isfinite(fx_s) and math.isfinite(fz_s) and (fx_s != 0.0 or fz_s != 0.0)):
            fx_s, fz_s = 0.0, 1.0
        p.facing_x, p.facing_z = fx_s, fz_s
        ddx_s, ddz_s = normalize_2d(_finite_float(p.dash_dir_x, 0.0), _finite_float(p.dash_dir_z, 0.0))
        if not (math.isfinite(ddx_s) and math.isfinite(ddz_s) and (ddx_s != 0.0 or ddz_s != 0.0)):
            ddx_s, ddz_s = 0.0, 1.0
        p.dash_dir_x, p.dash_dir_z = ddx_s, ddz_s

        prev_in_water = p.in_water
        submersion, water_top_y = compute_submersion(p.pos, PLAYER_HEIGHT, self.world)
        p.swim_submersion = submersion
        p.in_water = (submersion > 0.08) or is_in_water(p.pos, PLAYER_HEIGHT, self.world)
        if p.in_water and not prev_in_water:
            splash_y = water_top_y if water_top_y is not None else p.pos.y + 0.4
            self.emit_physics_cue(
                PhysicsCue(
                    kind="water_splash",
                    pos=Vec3(p.pos.x, splash_y, p.pos.z),
                    normal=Vec3(0.0, 1.0, 0.0),
                    vel=Vec3(p.vel.x * 0.3, min(4.5, max(1.2, abs(p.vel.y) * 0.45)), p.vel.z * 0.3),
                    intensity=clamp(0.45 + abs(p.vel.y) / 14.0, 0.45, 1.8),
                    material="water",
                    color_hex="#3098D6",
                    radius=clamp(0.6 + abs(p.vel.y) * 0.08, 0.6, 1.6),
                )
            )
            if p.vel.y < -3.0:
                p.vel.y *= 0.45
        elif not p.in_water and prev_in_water:
            self.emit_physics_cue(
                PhysicsCue(
                    kind="water_splash",
                    pos=Vec3(p.pos.x, p.pos.y + 0.3, p.pos.z),
                    normal=Vec3(0.0, 1.0, 0.0),
                    vel=Vec3(p.vel.x * 0.2, 1.6, p.vel.z * 0.2),
                    intensity=0.55,
                    material="water",
                    color_hex="#3098D6",
                    radius=0.55,
                )
            )

        is_solid = default_solid_query(self.world, self._blocked_structure_cells())
        step_q = self._stairs_step_query()
        immobilized = status_engine.is_immobilized(p)
        if immobilized:
            wx, wz = 0.0, 0.0
        else:
            wx, wz = camera_to_world_move(fwd, rgt, yaw_deg)
        has_input = wx != 0.0 or wz != 0.0
        ground_mat = self._ground_surface_material(p.pos)

        if not immobilized and inp.dash_pressed and p.dash_cooldown <= 0.0 and p.dash_timer <= 0.0:
            if p.stamina >= DASH_STAMINA_COST:
                p.stamina -= DASH_STAMINA_COST
                if has_input:
                    dx, dz = normalize_2d(wx, wz)
                else:
                    dx, dz = normalize_2d(_finite_float(p.facing_x, 0.0), _finite_float(p.facing_z, 0.0))
                if not (math.isfinite(dx) and math.isfinite(dz) and (dx != 0.0 or dz != 0.0)):
                    dx, dz = 0.0, 1.0
                p.dash_dir_x, p.dash_dir_z = dx, dz
                p.dash_timer, p.dash_inv_timer, p.dash_cooldown = DASH_DURATION, DASH_INV_DURATION, DASH_COOLDOWN
                events.append(make_event(EventKind.DASH, pos=p.pos.to_list(), dir=[dx, dz]))
            else:
                events.append(make_event(EventKind.TOAST, text=tr("toast.no_stamina")))

        dash_ended_this_tick = False
        if p.dash_timer > 0.0:
            p.dash_timer = max(0.0, p.dash_timer - dt)
            if p.dash_timer <= 1e-9:
                p.dash_timer = 0.0
            p.vel.x, p.vel.z = p.dash_dir_x * DASH_SPEED, p.dash_dir_z * DASH_SPEED
            self._move_vel_x, self._move_vel_z = 0.0, 0.0
            dash_ended_this_tick = p.dash_timer == 0.0
        else:
            spd_buff = (
                clamp(_finite_float(p.buff_speed_mult, 1.0), 0.1, 5.0)
                if _finite_float(p.buff_speed_timer, 0.0) > 0.0
                else 1.0
            )
            spd = MOVE_SPEED * (0.68 if p.in_water else 1.0) * spd_buff * self.effective_move_speed_mult()
            if has_input:
                self._move_vel_x = wx * spd
                self._move_vel_z = wz * spd
            else:
                if p.in_water:
                    release_rate = 5.0
                elif p.on_ground:
                    fric_t = clamp((ground_mat.friction - 0.55) / 0.45, 0.0, 1.0)
                    release_rate = 5.5 + 12.5 * fric_t
                else:
                    release_rate = 2.2
                decay = math.exp(-release_rate * dt)
                self._move_vel_x *= decay
                self._move_vel_z *= decay
                if math.hypot(self._move_vel_x, self._move_vel_z) < 0.03:
                    self._move_vel_x, self._move_vel_z = 0.0, 0.0
            p.vel.x = self._move_vel_x + p.impulse_x
            p.vel.z = self._move_vel_z + p.impulse_z

        p.coyote_timer = COYOTE_DURATION if p.on_ground else max(0.0, p.coyote_timer - dt)
        if inp.jump_pressed:
            p.jump_buffer_timer = JUMP_BUFFER_DURATION

        jumped_this_tick = False
        if p.in_water:
            p.jump_buffer_timer = 0.0
            if inp.jump_held:
                target_vy = 3.6 if submersion > 0.35 else 2.4
                if p.vel.y < target_vy:
                    p.vel.y += (target_vy - p.vel.y) * min(1.0, 10.0 * dt)
                else:
                    # 수변 도약 속도를 감쇠하지 않고 자연스럽게 상승시킨다
                    p.vel.y -= bosses.GRAVITY * 0.45 * dt
            elif water_top_y is not None:
                wave_h, _, _ = sample_water_wave(p.pos.x, p.pos.z, self.play_seconds)
                target_y = water_top_y + wave_h - PLAYER_HEIGHT * WATER_FLOAT_SUBMERSION
                y_err = target_y - p.pos.y
                buoy_acc = y_err * 18.0 - p.vel.y * 5.5
                p.vel.y = clamp(p.vel.y + buoy_acc * dt, -4.5, 4.5)
            else:
                p.vel.y = clamp(p.vel.y - bosses.GRAVITY * 0.25 * dt, -3.5, 4.0)
        else:
            if p.jump_buffer_timer > 0.0 and (p.on_ground or p.coyote_timer > 0.0):
                p.vel.y = JUMP_VELOCITY
                p.on_ground = False
                p.coyote_timer = 0.0
                p.jump_buffer_timer = 0.0
                jumped_this_tick = True
                self.emit_physics_cue(
                    PhysicsCue(
                        kind="jump",
                        pos=p.pos.copy(),
                        normal=Vec3(0.0, 1.0, 0.0),
                        vel=Vec3(p.vel.x * 0.2, 2.2, p.vel.z * 0.2),
                        intensity=1.0,
                        material=ground_mat.name,
                        color_hex=ground_mat.color_hex,
                        radius=0.35,
                    )
                )
            else:
                p.jump_buffer_timer = max(0.0, p.jump_buffer_timer - dt)
            if not jumped_this_tick and not inp.jump_held and p.vel.y > 4.2:
                p.vel.y = 4.2
            p.vel.y = max(-28.0, p.vel.y - bosses.GRAVITY * dt)

        prev_x, prev_z = p.pos.x, p.pos.z
        pre_move_vy = p.vel.y
        col = move_and_collide_detailed(
            p.pos,
            p.vel,
            dt,
            PLAYER_HALF_W,
            PLAYER_HEIGHT,
            is_solid,
            was_on_ground=p.was_on_ground,
            step_query=step_q,
        )
        p.on_ground = col.on_ground
        if col.hit_x:
            self._move_vel_x = 0.0
            p.impulse_x = 0.0
        if col.hit_z:
            self._move_vel_z = 0.0
            p.impulse_z = 0.0

        if dash_ended_this_tick:
            tail_spd = DASH_SPEED * 0.30
            if not col.hit_x:
                p.impulse_x = clamp(p.impulse_x + p.dash_dir_x * tail_spd, -IMPULSE_MAX_SPEED, IMPULSE_MAX_SPEED)
            if not col.hit_z:
                p.impulse_z = clamp(p.impulse_z + p.dash_dir_z * tail_spd, -IMPULSE_MAX_SPEED, IMPULSE_MAX_SPEED)
        elif p.dash_timer <= 0.0:
            imp_rate = 8.5 if p.on_ground else (6.5 if p.in_water else 3.0)
            imp_decay = math.exp(-imp_rate * dt)
            p.impulse_x *= imp_decay
            p.impulse_z *= imp_decay
            if math.hypot(p.impulse_x, p.impulse_z) < 0.02:
                p.impulse_x, p.impulse_z = 0.0, 0.0

        if p.in_water and inp.jump_held and has_input and (col.hit_x or col.hit_z) and water_top_y is not None:
            if p.pos.y >= water_top_y - PLAYER_HEIGHT * 0.85:
                bank_clear = not collides_aabb(
                    Vec3(p.pos.x + wx * 0.45, p.pos.y + 1.15, p.pos.z + wz * 0.45),
                    PLAYER_HALF_W,
                    PLAYER_HEIGHT,
                    is_solid,
                )
                if bank_clear:
                    p.vel.y = max(p.vel.y, 7.8)
                    self.emit_physics_cue(
                        PhysicsCue(
                            kind="water_splash",
                            pos=Vec3(p.pos.x, water_top_y, p.pos.z),
                            normal=Vec3(0.0, 1.0, 0.0),
                            vel=Vec3(wx * 1.5, 2.8, wz * 1.5),
                            intensity=0.85,
                            material="water",
                            color_hex="#3098D6",
                            radius=0.75,
                        )
                    )

        # 착지 충격 단서 발행(HP 낙하 피해 없음)
        if col.landed and not p.in_water:
            land_spd = max(col.land_speed, -pre_move_vy if pre_move_vy < 0.0 else 0.0)
            p.last_land_speed = land_spd
            if land_spd >= LAND_IMPACT_MIN_SPEED:
                impact = clamp(
                    (land_spd - LAND_IMPACT_MIN_SPEED) / (LAND_IMPACT_MAX_SPEED - LAND_IMPACT_MIN_SPEED),
                    0.15,
                    1.0,
                )
                p.land_impact = max(p.land_impact, impact)
                lmat = self._ground_surface_material(p.pos)
                self.emit_physics_cue(
                    PhysicsCue(
                        kind="land",
                        pos=p.pos.copy(),
                        normal=Vec3(0.0, 1.0, 0.0),
                        vel=Vec3(p.vel.x * 0.25, -land_spd, p.vel.z * 0.25),
                        intensity=impact,
                        material=lmat.name,
                        color_hex=lmat.color_hex,
                        radius=0.45 + impact * 0.55,
                    )
                )

        p.was_on_ground = col.on_ground
        p.air_time = 0.0 if (col.on_ground or p.in_water) else (p.air_time + dt)

        moved_h = math.hypot(p.pos.x - prev_x, p.pos.z - prev_z)
        if p.in_water and moved_h > 1e-4:
            p.step_distance += moved_h
            if p.step_distance >= WATER_WAKE_STRIDE:
                p.step_distance %= WATER_WAKE_STRIDE
                self.emit_physics_cue(
                    PhysicsCue(
                        kind="water_wake",
                        pos=Vec3(p.pos.x, water_top_y if water_top_y is not None else p.pos.y + 0.4, p.pos.z),
                        normal=Vec3(0.0, 1.0, 0.0),
                        vel=Vec3(-p.vel.x * 0.2, 0.3, -p.vel.z * 0.2),
                        intensity=clamp(math.hypot(p.vel.x, p.vel.z) / MOVE_SPEED, 0.3, 1.2),
                        material="water",
                        color_hex="#3098D6",
                        radius=0.55,
                    )
                )
        elif p.on_ground and not p.in_water and moved_h > 1e-4:
            p.step_distance += moved_h
            if p.step_distance >= FOOTSTEP_STRIDE:
                p.step_distance %= FOOTSTEP_STRIDE
                fmat = self._ground_surface_material(p.pos)
                self.emit_physics_cue(
                    PhysicsCue(
                        kind="footstep",
                        pos=p.pos.copy(),
                        normal=Vec3(0.0, 1.0, 0.0),
                        vel=Vec3(-p.vel.x * 0.15, 0.6, -p.vel.z * 0.15),
                        intensity=clamp(math.hypot(p.vel.x, p.vel.z) / MOVE_SPEED, 0.35, 1.5),
                        material=fmat.name,
                        color_hex=fmat.color_hex,
                        radius=0.25,
                    )
                )

        if p.pos.y < -4.0:
            sx = int(round(clamp(p.pos.x, -1e7, 1e7)))
            sz = int(round(clamp(p.pos.z, -1e7, 1e7)))
            p.pos.y = float(self.world.get_surface_y(sx, sz)) + 1.0
            p.vel.y = 0.0
            p.air_time = 0.0
            p.was_on_ground = True

    def _is_consumable_item(self, idef: Any) -> bool:
        return lifestyle._is_consumable_item(idef)

    def _consume_active_item(self, events: list[GameEvent]) -> bool:
        use_fn = getattr(lifestyle, "use_consumable", None)
        if callable(use_fn):
            res = use_fn(self, events)
            return bool(res.ok) if isinstance(res, ActionResult) else bool(res)
        return bool(lifestyle.consume_active_food(self, events))

    def _handle_primary_secondary(self, dt: float, inp: InputState, events: list[GameEvent]) -> None:
        p = self.player
        active = self.active_item_stack()
        idef = ITEMS.get(active.item_id) if active else None
        is_axe = bool(idef and (idef.kind == "weapon_axe" or resolve_weapon_class(idef) == "axe"))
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
                elif self._is_consumable_item(idef):
                    self._consume_active_item(events)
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
                elif inp.primary_pressed and self._is_consumable_item(idef):
                    self._consume_active_item(events)
                elif inp.target_block is not None and idef and idef.kind == "tool_pickaxe" and self._in_reach(inp.target_block):
                    mined_this_tick = self._mine_block(dt, inp.target_block, idef.tool_power, idef.kind, events)
                elif (
                    inp.target_block is not None
                    and is_axe
                    and idef is not None
                    and self._in_reach(inp.target_block)
                    and self._is_axe_mine_target(inp.target_block)
                    and not self._has_melee_target_in_arc(idef.attack_range, weapon_arc_deg(idef))
                ):
                    mined_this_tick = self._mine_block(dt, inp.target_block, idef.tool_power, "weapon_axe", events)
                elif inp.primary_pressed or (p.attack_cooldown <= 0.0 and idef and idef.kind.startswith("weapon_")):
                    bosses.perform_attack(self, is_heavy=False, events=events)
                elif (
                    inp.target_block is not None
                    and self._in_reach(inp.target_block)
                    and not (
                        idef
                        and idef.kind.startswith("weapon_")
                        and self._has_melee_target_in_arc(idef.attack_range, weapon_arc_deg(idef))
                    )
                ):
                    t_power, t_kind = self.effective_tool()
                    mined_this_tick = self._mine_block(dt, inp.target_block, t_power, t_kind, events)
        finally:
            if not mined_this_tick:
                self._clear_mining()

    def _has_melee_target_in_arc(self, rng_dist: float, arc_deg: float) -> bool:
        """플레이어 전방 근접 타격 범위·호 안에 생존 몬스터가 있는지 판정한다."""
        p = self.player
        if not (_is_valid_pos(p.pos) and _is_finite_real(rng_dist) and _is_finite_real(arc_deg)):
            return False
        px, py, pz = float(p.pos.x), float(p.pos.y), float(p.pos.z)
        fx = float(p.facing_x) if _is_finite_real(p.facing_x) else 0.0
        fz = float(p.facing_z) if _is_finite_real(p.facing_z) else 1.0
        for mob in self.monsters:
            if not _is_valid_pos(mob.pos):
                continue
            if not _is_finite_real(mob.hp) or float(mob.hp) <= 0.0 or abs(float(mob.pos.y) - py) > 2.2:
                continue
            if in_melee_arc(px, pz, fx, fz, float(mob.pos.x), float(mob.pos.z), float(rng_dist), float(arc_deg)):
                return True
        return False

    def _is_axe_mine_target(self, bpos: tuple[int, int, int]) -> bool:
        """도끼(weapon_axe)가 우선 벌목·철거할 목재 블록·구조물·작물 대상인지 판정한다."""
        if bpos in self.crops or bpos in self.structures:
            return True
        bid = self.world.get_block_if_loaded(bpos[0], bpos[1], bpos[2])
        bdef = BLOCKS.get(bid)
        return bdef is not None and bdef.preferred_tool == "axe"

    def _try_place_active(self, place_pos: tuple[int, int, int] | None, events: list[GameEvent]) -> None:
        if place_pos is None or not self._in_reach(place_pos):
            events.append(make_event(EventKind.TOAST, text=tr("toast.out_of_range")))
            return
        active = self.active_item_stack()
        idef = ITEMS.get(active.item_id) if active else None
        if not idef:
            return
        x, y, z = place_pos
        if (idef.place_block_id is not None or idef.place_structure is not None) and self.world.settlement_plan.is_protected_block(x, y, z):
            if _finite_float(self._safe_zone_toast_cd, 0.0) <= 0.0:
                events.append(make_event(EventKind.TOAST, text=tr("toast.settlement_protected")))
                self._safe_zone_toast_cd = settlements_runtime.SAFE_ZONE_TOAST_COOLDOWN_SEC
            return
        if not self.can_place_active_at(place_pos):
            return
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
                hp=sdef.max_hp, max_hp=sdef.max_hp, activated=(idef.place_structure == "waypoint_obelisk"),
            )
            self._invalidate_step_caches()
            if idef.place_structure in _CHEST_STRUCTURE_TYPES:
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
                crop = self.crops.pop(bpos)
                cdef = CROPS.get(crop.crop_id)
                seed_id = cdef.seed_item if cdef is not None else "wheat_seed"
                self.spawn_drop(seed_id, 1, Vec3(bpos[0] + 0.5, bpos[1] + 0.4, bpos[2] + 0.5))
                events.append(make_event(EventKind.BLOCK_BROKEN, x=bpos[0], y=bpos[1], z=bpos[2], block_id=0))
            return False
        if bpos in self.structures:
            st = self.structures.pop(bpos)
            self._invalidate_step_caches()
            dpos = Vec3(st.x + 0.5, st.y + 0.4, st.z + 0.5)
            if st.structure_type in _CHEST_STRUCTURE_TYPES:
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
            elif st.structure_type in bosses.PEDESTAL_BOSS_MAP or st.structure_type == "rare_boss_trophy":
                self.player.hp = min(self.player.hp, self.effective_max_hp())
            self.spawn_drop(st.structure_type, 1, dpos)
            events.append(make_event(EventKind.BLOCK_BROKEN, x=st.x, y=st.y, z=st.z, block_id=0, structure=st.structure_type))
            return False
        x, y, z = bpos
        bid = self.world.get_block(x, y, z)
        if bid in (BlockId.AIR, BlockId.WATER) or y <= 0:
            return False
        if self.world.settlement_plan.is_protected_block(x, y, z):
            if _finite_float(self._safe_zone_toast_cd, 0.0) <= 0.0:
                events.append(make_event(EventKind.TOAST, text=tr("toast.settlement_protected")))
                self._safe_zone_toast_cd = settlements_runtime.SAFE_ZONE_TOAST_COOLDOWN_SEC
            return False
        bdef = BLOCKS[bid]
        affinity = 2.5 if (bdef.preferred_tool == "pickaxe" and tool_kind == "tool_pickaxe") else (2.2 if (bdef.preferred_tool == "axe" and tool_kind == "weapon_axe") else 1.0)
        needed = compute_mine_time(bdef.hardness, tool_power + self.player.gear_upgrades.get("tool", 0) * 0.25, affinity)
        p = self.player
        if p.mining_target != bpos:
            p.mining_target, p.mining_progress = bpos, 0.0
            self._mining_chip_timer = 0.0
        p.mining_needed = needed
        p.mining_progress += dt
        if p.mining_progress < needed:
            self._mining_chip_timer -= dt
            if self._mining_chip_timer <= 0.0:
                self._mining_chip_timer = MINING_CHIP_INTERVAL
                mat = get_surface_material(bid)
                nx, nz = normalize_2d(p.pos.x - (x + 0.5), p.pos.z - (z + 0.5))
                if nx == 0.0 and nz == 0.0:
                    nx, nz = 0.0, 1.0
                self.emit_physics_cue(
                    PhysicsCue(
                        kind="mining_chip",
                        pos=Vec3(x + 0.5 + nx * 0.45, y + 0.5, z + 0.5 + nz * 0.45),
                        normal=Vec3(nx, 0.35, nz),
                        vel=Vec3(nx * 2.2, 2.0, nz * 2.2),
                        intensity=clamp(p.mining_progress / max(0.05, needed), 0.25, 1.0),
                        material=mat.name,
                        color_hex=mat.color_hex,
                    )
                )
            return True
        self._clear_mining()
        # AIR 기록 전에 플레이어 배치(deltas) 여부를 먼저 확인해 배치->채굴 무한 복제를 차단한다
        cx_d, _ = floor_div_mod(x, CHUNK_SIZE)
        cz_d, _ = floor_div_mod(z, CHUNK_SIZE)
        delta_bucket = self.world.deltas.get(self.world.chunk_key(cx_d, cz_d))
        was_player_placed = (
            isinstance(delta_bucket, dict)
            and f"{x},{y},{z}" in delta_bucket
            and delta_bucket[f"{x},{y},{z}"] != int(BlockId.AIR)
        )
        self.world.set_block(x, y, z, BlockId.AIR, record_delta=True)
        self._mark_chunk_dirty_for_pos(x, z)
        drop_qty = bdef.drop_qty
        if not was_player_placed and bid in _HARVEST_YIELD_BONUS_BLOCKS and bdef.drop_item:
            yield_bonus = max(0.0, _finite_float(self.equipment_bonuses().get("harvest_yield_bonus", 0.0), 0.0))
            if yield_bonus > 0.0:
                extra_guaranteed = int(yield_bonus)
                frac = yield_bonus - extra_guaranteed
                drop_qty += extra_guaranteed
                if frac > 0.0 and self.rng.random() < frac:
                    drop_qty += 1
        if bid == BlockId.FARMLAND:
            lifestyle.cleanup_crop_on_support_break(self, bpos, is_structure=False)
        elif bid in _LOG_BLOCK_IDS:
            p.wood_gathered += drop_qty
        dpos = Vec3(x + 0.5, y + 0.4, z + 0.5)
        if bdef.drop_item:
            self.spawn_drop(bdef.drop_item, drop_qty, dpos)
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
            p.hp, p.stamina = self.effective_max_hp(), self.effective_max_stamina()
            events.append(make_event(EventKind.LEVEL_UP, level=p.level))
            events.append(make_event(EventKind.TOAST, text=tr("toast.level_up", lv=p.level)))
            # 레벨 도달 자동 해금 스킬 (Lv3 piercing_lunge, Lv4 arrow_volley, Lv6 frost_nova)
            unlocked = getattr(p, "unlocked_skills", None)
            equipped = getattr(p, "equipped_skills", None)
            if isinstance(unlocked, set):
                for sdef in SKILLS.values():
                    if sdef.unlock_level > 0 and p.level >= sdef.unlock_level and sdef.skill_id not in unlocked:
                        unlocked.add(sdef.skill_id)
                        p.skill_cooldowns.setdefault(sdef.skill_id, 0.0)
                        if isinstance(equipped, list) and sdef.skill_id not in equipped:
                            for idx in range(min(SKILL_SLOT_COUNT, len(equipped))):
                                if not equipped[idx]:
                                    equipped[idx] = sdef.skill_id
                                    break
                        events.append(
                            make_event(
                                EventKind.TOAST,
                                text=tr("toast.skill_unlocked", name=tr(sdef.name_key)),
                            )
                        )

    def spawn_drop(self, item_id: str, qty: int, pos: Vec3) -> None:
        self._drop_seq += 1
        angle = self.rng.uniform(0.0, math.tau)
        h_speed = self.rng.uniform(0.9, 1.8)
        vy = self.rng.uniform(2.8, 4.0)
        self.drops.append(
            DropEntity(
                f"d_{self._drop_seq}",
                item_id,
                qty,
                Vec3(
                    pos.x + self.rng.uniform(-0.20, 0.20),
                    pos.y + 0.18,
                    pos.z + self.rng.uniform(-0.20, 0.20),
                ),
                self.rng.uniform(0.0, math.tau),
                vel=Vec3(math.cos(angle) * h_speed, vy, math.sin(angle) * h_speed),
                on_ground=False,
                in_water=False,
                bounce_count=0,
            )
        )

    def _handle_player_death(self, events: list[GameEvent]) -> None:
        p = self.player
        p.riding_vehicle_id = None
        self.active_settlement_id = None
        self._clear_mining()
        self._reset_fishing()
        self._clear_skill_buff_timers()
        self._hazard_zones.clear()
        self._reset_player_kinematics()
        p.dash_inv_timer = 0.0
        self._ensure_valid_player_pos()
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
