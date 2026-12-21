"""헤드리스 통합 시뮬레이션 엔진 (렌더링/엔진 비의존).

Spec: spec.md §6, §9, §10, §11, §13
"""

from __future__ import annotations

import math
import random
import uuid

from voxel_frontier.core.events import GameEvent, make_event
from voxel_frontier.core.math_utils import camera_to_world_move, clamp, hash2i, normalize_2d
from voxel_frontier.core.types import (
    ActionResult,
    BiomeId,
    BlockId,
    CHUNK_SIZE,
    DayPhase,
    GameMode,
    HOTBAR_SIZE,
    InputState,
    ItemStack,
    LOAD_RADIUS,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import BLOCKS, ENEMIES, ITEMS, SKILLS, STRUCTURES, tr
from voxel_frontier.game.combat import (
    COMBO_HIT_STOP,
    COMBO_KNOCKBACK,
    COMBO_MULTS,
    COMBO_WINDOW,
    DASH_COOLDOWN,
    DASH_DURATION,
    DASH_INV_DURATION,
    DASH_SPEED,
    DASH_STAMINA_COST,
    HEAVY_ATTACK_MULT,
    HEAVY_STAMINA_COST,
    HIT_INV_DURATION,
    compute_damage,
    compute_mine_time,
    in_melee_arc,
)
from voxel_frontier.game.crafting import execute_craft
from voxel_frontier.game.day_night import DayNightClock, compute_raid_composition
from voxel_frontier.game.entities import (
    CropState,
    DropEntity,
    FishingState,
    GravestoneEntity,
    MonsterEntity,
    PlayerState,
    ProjectileEntity,
    VehicleEntity,
    xp_to_next_level,
)
from voxel_frontier.game.inventory import (
    InventoryState,
    make_empty_chest,
    transfer_from_chest,
    transfer_to_chest,
)
from voxel_frontier.game.save_store import WorldSnapshot
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.physics import default_solid_query, is_in_water, move_and_collide


PLAYER_HALF_W = 0.31
PLAYER_HEIGHT = 1.75
MOVE_SPEED = 6.0
JUMP_VELOCITY = 8.4
GRAVITY = 24.0
REACH_DIST = 6.0
STATION_RADIUS = 4.5
PICKUP_RADIUS = 2.1
MAGNET_RADIUS = 4.2
MAGNET_SPEED = 7.5
MAX_AMBIENT_MOBS = 12
MAX_UPGRADE_LEVEL = 5

UPGRADE_COSTS: dict[int, tuple[tuple[str, int], ...]] = {
    0: (("copper_ingot", 2),),
    1: (("iron_ingot", 2),),
    2: (("iron_ingot", 3), ("coal", 2)),
    3: (("crystal_shard", 3), ("iron_ingot", 2)),
    4: (("crystal_shard", 5), ("iron_ingot", 4)),
}


class SimulationEngine:
    """매 프레임 InputState 를 받아 게임 상태를 갱신하고 GameEvent 목록을 반환한다."""

    def __init__(self, meta: WorldMeta, snapshot: WorldSnapshot | None = None) -> None:
        self.meta = meta
        self.rng = random.Random(meta.seed ^ 0x5A5A5A)
        self.mode = GameMode.PLAYING
        self.clock = DayNightClock(day_number=meta.day_number, time_of_day=meta.time_of_day)
        self.play_seconds = meta.play_seconds

        deltas = snapshot.deltas if snapshot else None
        self.world = WorldMap(meta.seed, deltas=deltas)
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
        self._autosave_timer = 0.0
        self._pending_dirty_chunks: set[tuple[int, int]] = set()
        self._last_raid_pos: tuple[int, int] | None = None
        self._mob_seq = 0
        self._proj_seq = 0
        self._drop_seq = 0

        if snapshot is not None:
            self._restore_snapshot(snapshot)
        else:
            spawn_y = float(self.world.get_surface_y(0, 0))
            spawn_pos = Vec3(0.5, spawn_y + 0.05, 0.5)
            self.player = PlayerState(pos=spawn_pos, respawn_anchor=spawn_pos.copy())
            self.inventory = InventoryState()
            self.inventory.fill_starter_kit()
            # 스폰 근처에 바로 보이는 친절한 초원 슬라임 몇 마리 배치
            self._seed_initial_mobs()

        added, _ = self.world.update_loaded_chunks(self.player.pos.x, self.player.pos.z, load_radius=LOAD_RADIUS)
        self._populate_chunk_landmarks(init_added + added, [])

    @staticmethod
    def _safe_float(val: object, default: float) -> float:
        try:
            out = float(val)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return default
        return out if math.isfinite(out) else default

    def _restore_snapshot(self, snap: WorldSnapshot) -> None:
        pd = snap.player if isinstance(snap.player, dict) else {}
        spawn_fallback = Vec3(0.5, float(self.world.get_surface_y(0, 0)) + 0.05, 0.5)
        pos = Vec3.from_list(pd.get("pos", spawn_fallback.to_list()), fallback=spawn_fallback)
        anchor = Vec3.from_list(pd.get("respawn_anchor", pos.to_list()), fallback=pos)
        raw_up = pd.get("gear_upgrades", {})
        if not isinstance(raw_up, dict):
            raw_up = {}

        def _clamp_up(key: str) -> int:
            try:
                return max(0, min(MAX_UPGRADE_LEVEL, int(raw_up.get(key, 0))))
            except (TypeError, ValueError):
                return 0

        max_hp = max(1.0, self._safe_float(pd.get("max_hp", 100.0), 100.0))
        hp = clamp(self._safe_float(pd.get("hp", max_hp), max_hp), 0.0, max_hp)
        max_stam = max(1.0, self._safe_float(pd.get("max_stamina", 100.0), 100.0))
        stamina = clamp(self._safe_float(pd.get("stamina", max_stam), max_stam), 0.0, max_stam)
        max_hg = max(1.0, self._safe_float(pd.get("max_hunger", 100.0), 100.0))
        hunger = clamp(self._safe_float(pd.get("hunger", max_hg), max_hg), 0.0, max_hg)
        try:
            level = max(1, int(pd.get("level", 1)))
        except (TypeError, ValueError):
            level = 1
        try:
            xp = max(0, int(pd.get("xp", 0)))
        except (TypeError, ValueError):
            xp = 0
        try:
            base_atk = max(1, int(pd.get("base_attack", 8)))
        except (TypeError, ValueError):
            base_atk = 8
        try:
            base_def = max(0, int(pd.get("base_defense", 0)))
        except (TypeError, ValueError):
            base_def = 0
        try:
            active_hotbar = int(pd.get("active_hotbar", 0)) % HOTBAR_SIZE
        except (TypeError, ValueError):
            active_hotbar = 0
        try:
            build_rotation = int(pd.get("build_rotation", 0)) % 4
        except (TypeError, ValueError):
            build_rotation = 0
        raw_bosses = pd.get("defeated_bosses", [])
        defeated_bosses = [
            str(bid) for bid in (raw_bosses if isinstance(raw_bosses, list) else [])
            if isinstance(bid, str) and bid in ENEMIES and ENEMIES[bid].is_boss
        ]
        self.player = PlayerState(
            pos=pos,
            respawn_anchor=anchor,
            hp=hp,
            max_hp=max_hp,
            stamina=stamina,
            max_stamina=max_stam,
            hunger=hunger,
            max_hunger=max_hg,
            level=level,
            xp=xp,
            base_attack=base_atk,
            base_defense=base_def,
            active_hotbar=active_hotbar,
            build_rotation=build_rotation,
            defeated_bosses=defeated_bosses,
            gear_upgrades={
                "weapon": _clamp_up("weapon"),
                "tool": _clamp_up("tool"),
                "armor": _clamp_up("armor"),
            },
        )
        self.inventory = InventoryState.from_dict(pd.get("inventory", {}))
        for st in snap.structures:
            if st.structure_type in STRUCTURES:
                self.structures[(st.x, st.y, st.z)] = st
        for sid, slots in snap.chests.items():
            clean_slots = make_empty_chest()
            for idx, stack in enumerate(slots[: len(clean_slots)]):
                if stack is not None and stack.item_id in ITEMS:
                    idef = ITEMS[stack.item_id]
                    clean_slots[idx] = ItemStack(stack.item_id, max(1, min(idef.max_stack, stack.quantity)))
            self.chests[str(sid)] = clean_slots
        for raw_g in snap.gravestones:
            try:
                g = GravestoneEntity.from_dict(raw_g)
                g.items = [
                    ItemStack(it.item_id, max(1, min(ITEMS[it.item_id].max_stack, it.quantity)))
                    for it in g.items
                    if it.item_id in ITEMS
                ]
                if g.items:
                    self.gravestones.append(g)
            except (KeyError, TypeError, ValueError):
                continue
        for raw_c in snap.crops:
            try:
                c = CropState.from_dict(raw_c)
                self.crops[(c.x, c.y, c.z)] = c
            except (KeyError, TypeError, ValueError):
                continue
        for raw_v in snap.vehicles:
            try:
                v = VehicleEntity.from_dict(raw_v)
                self.vehicles[v.vehicle_id] = v
            except (KeyError, TypeError, ValueError):
                continue
        self.claimed_landmarks = {str(ck) for ck in snap.claimed_landmarks if isinstance(ck, str)}

    def export_snapshot(self) -> WorldSnapshot:
        self.meta.day_number = self.clock.day_number
        self.meta.time_of_day = self.clock.time_of_day
        self.meta.play_seconds = self.play_seconds
        player_data = {
            "pos": self.player.pos.to_list(),
            "respawn_anchor": self.player.respawn_anchor.to_list(),
            "hp": round(self.player.hp, 2),
            "max_hp": round(self.player.max_hp, 2),
            "stamina": round(self.player.stamina, 2),
            "max_stamina": round(self.player.max_stamina, 2),
            "hunger": round(self.player.hunger, 2),
            "max_hunger": round(self.player.max_hunger, 2),
            "level": self.player.level,
            "xp": self.player.xp,
            "base_attack": self.player.base_attack,
            "base_defense": self.player.base_defense,
            "active_hotbar": self.player.active_hotbar,
            "build_rotation": self.player.build_rotation,
            "defeated_bosses": list(self.player.defeated_bosses),
            "gear_upgrades": dict(self.player.gear_upgrades),
            "inventory": self.inventory.to_dict(),
        }
        return WorldSnapshot(
            player=player_data,
            deltas=self.world.export_deltas(),
            structures=list(self.structures.values()),
            chests=self.chests,
            gravestones=[g.to_dict() for g in self.gravestones],
            crops=[c.to_dict() for c in self.crops.values()],
            vehicles=[v.to_dict() for v in self.vehicles.values()],
            claimed_landmarks=sorted(self.claimed_landmarks),
        )

    def consume_priority_chunks(self) -> list[tuple[int, int]]:
        out = list(self._pending_dirty_chunks)
        self._pending_dirty_chunks.clear()
        return out

    def _blocked_structure_cells(self) -> set[tuple[int, int, int]]:
        blocked: set[tuple[int, int, int]] = set()
        for pos, st in self.structures.items():
            sdef = STRUCTURES.get(st.structure_type)
            if sdef and sdef.solid and not (sdef.is_door and st.is_open):
                blocked.add(pos)
        return blocked

    def _seed_initial_mobs(self) -> None:
        for _ in range(3):
            angle = self.rng.uniform(0.0, math.tau)
            dist = self.rng.uniform(11.0, 17.0)
            mx = int(round(math.cos(angle) * dist))
            mz = int(round(math.sin(angle) * dist))
            self._spawn_monster("slime", mx, mz, is_raider=False)

    def _spawn_monster(self, enemy_id: str, wx: int, wz: int, is_raider: bool) -> MonsterEntity | None:
        edef = ENEMIES.get(enemy_id)
        if edef is None or edef.is_boss:
            return None
        sy = self.world.get_surface_y(wx, wz)
        if self.world.is_water(wx, sy - 1, wz):
            return None
        self._mob_seq += 1
        mob = MonsterEntity(
            entity_id=f"mob_{self._mob_seq}",
            enemy_id=enemy_id,
            pos=Vec3(wx + 0.5, float(sy) + 0.05, wz + 0.5),
            hp=float(edef.max_hp),
            max_hp=float(edef.max_hp),
            is_raider=is_raider,
        )
        self.monsters.append(mob)
        return mob

    def active_item_stack(self) -> ItemStack | None:
        return self.inventory.hotbar[self.player.active_hotbar]

    def effective_weapon(self) -> tuple[int, str, float, float, float]:
        """(weapon_atk, kind, speed, range, stamina_cost) 반환."""
        up_bonus = self.player.gear_upgrades.get("weapon", 0) * 4
        active = self.active_item_stack()
        if active and active.item_id in ITEMS:
            idef = ITEMS[active.item_id]
            if idef.kind.startswith("weapon_"):
                return idef.atk + up_bonus, idef.kind, idef.attack_speed, idef.attack_range, idef.stamina_cost
        eq = self.inventory.equipment.get("weapon")
        if eq and eq.item_id in ITEMS:
            idef = ITEMS[eq.item_id]
            return idef.atk + up_bonus, idef.kind, idef.attack_speed, idef.attack_range, idef.stamina_cost
        return up_bonus, "weapon_sword", 0.34, 2.2, 0.0

    def effective_armor_defense(self) -> int:
        return self.player.base_defense + self.inventory.armor_defense() + self.player.gear_upgrades.get("armor", 0) * 4

    def effective_tool(self) -> tuple[float, str]:
        """활성 핫바 또는 장착 도구 슬롯(equipment['tool'])에서 (tool_power, tool_kind)를 반환."""
        active = self.active_item_stack()
        if active and active.item_id in ITEMS:
            idef = ITEMS[active.item_id]
            if idef.kind in ("tool_pickaxe", "weapon_axe"):
                return idef.tool_power, idef.kind
        eq_tool = self.inventory.equipment.get("tool")
        if eq_tool and eq_tool.item_id in ITEMS:
            idef = ITEMS[eq_tool.item_id]
            if idef.kind in ("tool_pickaxe", "weapon_axe"):
                return idef.tool_power, idef.kind
        return 1.0, "none"

    def near_station(self, station_type: str) -> bool:
        p = self.player.pos
        for st in self.structures.values():
            if st.structure_type == station_type:
                if math.sqrt((st.x + 0.5 - p.x) ** 2 + (st.y - p.y) ** 2 + (st.z + 0.5 - p.z) ** 2) <= STATION_RADIUS:
                    return True
        return False

    def select_hotbar(self, index: int) -> None:
        if 0 <= index < HOTBAR_SIZE:
            self.player.active_hotbar = index
            self.player.mining_target = None
            self.player.mining_progress = 0.0
            self.player.mining_needed = 0.0

    def craft_item(self, recipe_id: str, count: int = 1) -> ActionResult:
        res = execute_craft(
            recipe_id,
            self.inventory,
            near_workbench=self.near_station("workbench"),
            near_furnace=self.near_station("furnace"),
            count=count,
            near_cooking_pot=self.near_station("cooking_pot"),
            near_alchemy_bench=self.near_station("alchemy_bench"),
        )
        return res

    def upgrade_gear(self, slot_key: str) -> ActionResult:
        if slot_key not in ("weapon", "tool", "armor"):
            return ActionResult(False, "toast.no_materials")
        if not (self.near_station("workbench") or self.near_station("furnace")):
            return ActionResult(False, "toast.upgrade_need_station")
        cur_lv = self.player.gear_upgrades.get(slot_key, 0)
        if cur_lv >= MAX_UPGRADE_LEVEL:
            return ActionResult(False, "toast.upgrade_max")
        costs = UPGRADE_COSTS[cur_lv]
        for item_id, qty in costs:
            if self.inventory.count_item(item_id) < qty:
                return ActionResult(False, "toast.no_materials")
        for item_id, qty in costs:
            self.inventory.remove_item(item_id, qty)
        self.player.gear_upgrades[slot_key] = cur_lv + 1
        return ActionResult(True, data={"slot": slot_key, "level": cur_lv + 1})

    def transfer_item_to_active_chest(self, container: str, slot_idx: int) -> bool:
        if not self.active_chest_id or self.active_chest_id not in self.chests:
            return False
        return transfer_to_chest(self.inventory, container, slot_idx, self.chests[self.active_chest_id])

    def transfer_item_from_active_chest(self, chest_idx: int) -> bool:
        if not self.active_chest_id or self.active_chest_id not in self.chests:
            return False
        return transfer_from_chest(self.chests[self.active_chest_id], chest_idx, self.inventory)

    def list_waypoints(self) -> list[StructureInstance]:
        return [
            st for st in self.structures.values()
            if st.structure_type == "waypoint_obelisk"
        ]

    def teleport_to_waypoint(self, struct_id: str) -> tuple[ActionResult, list[GameEvent]]:
        events: list[GameEvent] = []
        target = next((st for st in self.list_waypoints() if st.struct_id == struct_id), None)
        if target is None:
            return ActionResult(False, "toast.out_of_range"), events
        origin = self.player.pos.to_list()
        self.player.riding_vehicle_id = None
        self.player.pos = Vec3(target.x + 0.5, float(target.y) + 0.25, target.z + 1.5)
        self.player.vel = Vec3(0.0, 0.0, 0.0)
        added, _ = self.world.update_loaded_chunks(self.player.pos.x, self.player.pos.z, load_radius=LOAD_RADIUS)
        self._populate_chunk_landmarks(added, events)
        self.mode = GameMode.PLAYING
        events.append(make_event("teleport", origin=origin, target=self.player.pos.to_list()))
        events.append(make_event("toast", text=tr("toast.teleport_done")))
        return ActionResult(True), events

    def respawn_player(self) -> ActionResult:
        p = self.player
        p.riding_vehicle_id = None
        p.pos = p.respawn_anchor.copy()
        p.vel = Vec3(0.0, 0.0, 0.0)
        p.hp = p.max_hp
        p.stamina = p.max_stamina
        p.hunger = max(50.0, p.hunger)
        p.hit_inv_timer = 1.5
        self.mode = GameMode.PLAYING
        return ActionResult(True)

    def interact_nearest(self) -> tuple[ActionResult, list[GameEvent]]:
        events: list[GameEvent] = []
        p = self.player

        # 0) 낚시 진행 중이면 F 로 즉시 낚아올리기/취소
        if self.fishing.active:
            self._handle_fishing_action(events)
            return ActionResult(True), events

        # 0.5) 탈것 하차 우선
        if p.riding_vehicle_id is not None:
            self._dismount_vehicle(events)
            return ActionResult(True, data={"mounted": False}), events

        # 1) 묘비 우선 회수
        for idx, stone in enumerate(self.gravestones):
            dist = math.sqrt((stone.pos.x - p.pos.x) ** 2 + (stone.pos.z - p.pos.z) ** 2)
            if dist <= 3.5:
                remaining: list[ItemStack] = []
                for stack in stone.items:
                    left = self.inventory.add_item(stack.item_id, stack.quantity)
                    if left > 0:
                        remaining.append(ItemStack(stack.item_id, left))
                if not remaining:
                    self.gravestones.pop(idx)
                    events.append(make_event("toast", text=tr("toast.gravestone_recovered")))
                    events.append(make_event("pickup", item_id="berry", qty=1))
                else:
                    stone.items = remaining
                    events.append(make_event("toast", text=tr("toast.inv_full")))
                return ActionResult(True), events

        # 2) 가까운 탈것 탑승
        for veh in self.vehicles.values():
            if math.sqrt((veh.pos.x - p.pos.x) ** 2 + (veh.pos.z - p.pos.z) ** 2) <= 3.2:
                p.riding_vehicle_id = veh.vehicle_id
                p.pos = Vec3(veh.pos.x, veh.pos.y + 0.35, veh.pos.z)
                vname = tr(f"item.{veh.kind}")
                events.append(make_event("vehicle_toggle", kind=veh.kind, mounted=True))
                events.append(make_event("toast", text=tr("toast.vehicle_mount", name=vname)))
                return ActionResult(True, data={"mounted": True, "kind": veh.kind}), events

        # 3) 다 자란 작물 수확
        for cpos, crop in list(self.crops.items()):
            if crop.stage >= 3:
                d = math.sqrt((crop.x + 0.5 - p.pos.x) ** 2 + (crop.y - p.pos.y) ** 2 + (crop.z + 0.5 - p.pos.z) ** 2)
                if d <= 3.6:
                    self._harvest_crop(cpos, events)
                    return ActionResult(True, data={"harvested": True}), events

        # 4) 가장 가까운 상호작용 구조물
        best: StructureInstance | None = None
        best_dist = 3.8
        for st in self.structures.values():
            sdef = STRUCTURES.get(st.structure_type)
            if not sdef or not sdef.interactable:
                continue
            d = math.sqrt((st.x + 0.5 - p.pos.x) ** 2 + (st.y - p.pos.y) ** 2 + (st.z + 0.5 - p.pos.z) ** 2)
            if d < best_dist:
                best_dist = d
                best = st

        if best is None:
            return ActionResult(False, "toast.out_of_range"), events

        if best.structure_type == "campfire":
            first_activation = not best.activated
            best.activated = True
            p.respawn_anchor = Vec3(best.x + 0.5, float(best.y) + 0.2, best.z + 0.5)
            if first_activation:
                p.hp = min(p.max_hp, p.hp + 20.0)
                events.append(make_event("toast", text=tr("toast.campfire_healed")))
            else:
                events.append(make_event("toast", text=tr("toast.campfire_set")))
            return ActionResult(True, data={"station": "campfire", "healed": first_activation}), events

        if best.structure_type == "wood_door":
            best.is_open = not best.is_open
            events.append(make_event("door_toggle", x=best.x, y=best.y, z=best.z, is_open=best.is_open))
            events.append(make_event("toast", text=tr("toast.door_toggle")))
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
            active = self.active_item_stack()
            if active and active.item_id == "wheat_seed":
                self._try_plant_seed((best.x, best.y, best.z), events)
                return ActionResult(True, data={"planted": True}), events
            return ActionResult(False, "toast.no_materials"), events

        if best.structure_type in ("workbench", "furnace", "cooking_pot", "alchemy_bench"):
            self.mode = GameMode.INVENTORY
            label = tr(STRUCTURES[best.structure_type].name_key)
            events.append(make_event("toast", text=tr("toast.station_ready", name=label)))
            return ActionResult(True, data={"station": best.structure_type}), events

        return ActionResult(False), events

    def step(self, dt: float, inp: InputState) -> list[GameEvent]:
        events: list[GameEvent] = []
        dt = clamp(dt, 0.0, 0.05)
        if self.mode != GameMode.PLAYING:
            return events

        self.play_seconds += dt
        self._autosave_timer += dt
        p = self.player

        # 타이머 감소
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
        if p.buff_timer > 0.0:
            p.buff_timer = max(0.0, p.buff_timer - dt)
            if p.buff_timer == 0.0:
                p.buff_attack_mult = 1.0
                p.buff_speed_mult = 1.0

        # 낮/밤 주기 & 습격 & 무피격 클리어 보상
        raid_trigger, dawn_trigger = self.clock.advance(dt)
        if raid_trigger:
            wave = compute_raid_composition(self.clock.day_number)
            anchor = p.respawn_anchor if math.hypot(p.respawn_anchor.x - p.pos.x, p.respawn_anchor.z - p.pos.z) < 28.0 else p.pos
            for enemy_id in wave:
                ang = self.rng.uniform(0.0, math.tau)
                dist = self.rng.uniform(14.0, 21.0)
                sx = int(round(anchor.x + math.cos(ang) * dist))
                sz = int(round(anchor.z + math.sin(ang) * dist))
                self._spawn_monster(enemy_id, sx, sz, is_raider=True)
            events.append(make_event("raid_start", day=self.clock.day_number, count=len(wave)))
            events.append(make_event("toast", text=tr("toast.raid_start", day=self.clock.day_number, count=len(wave))))
        if dawn_trigger and self.clock.raid_damage_taken == 0.0:
            self._handle_dawn_flawless_bonus(events)

        # 건축 모드 토글 / 회전
        if inp.build_toggle_pressed:
            p.build_mode = not p.build_mode
        if inp.rotate_build_pressed:
            p.build_rotation = (p.build_rotation + 1) % 4

        # 조준 방향 갱신
        ax, az = normalize_2d(inp.aim_dir_x, inp.aim_dir_z)
        if ax != 0.0 or az != 0.0:
            p.facing_x, p.facing_z = ax, az

        # 이동/탑승/대시/점프/중력
        if p.riding_vehicle_id is not None:
            self._update_vehicle_riding(dt, inp, events)
        else:
            self._update_player_movement(dt, inp, events)

        # 생존 스탯 (스태미나 회복, 허기 감소, 자연 회복/아사 경고)
        self._update_survival(dt)

        # 상호작용
        if inp.interact_pressed:
            _, ievs = self.interact_nearest()
            events.extend(ievs)

        # 스킬 발동
        if inp.skill_1_pressed:
            self._cast_skill("whirlwind", events)
        if inp.skill_2_pressed:
            self._cast_skill("ground_slam", events)
        if inp.skill_3_pressed:
            self._cast_skill("vital_surge", events)

        # 좌클릭/우클릭 액션 (건축/농사/낚시/보스소환/채굴/음식/전투)
        self._handle_primary_secondary(dt, inp, events)

        # 월드 청크 스트리밍 & 랜드마크 발견
        added, _ = self.world.update_loaded_chunks(p.pos.x, p.pos.z, load_radius=LOAD_RADIUS)
        if added:
            self._populate_chunk_landmarks(added, events)

        # 작물 / 낚시 / 함정 / 포탑 / 몬스터(보스 포함) / 투사체 / 드랍 갱신
        self._update_crops(dt)
        self._update_fishing(dt, events)
        self._update_traps(dt, events)
        self._update_turrets(dt, events)
        self._update_ambient_spawns(dt)
        self._update_monsters(dt, events)
        self._update_projectiles(dt, events)
        self._update_drops(dt, events)

        # 사망 처리
        if p.hp <= 0.0 and self.mode == GameMode.PLAYING:
            self._handle_player_death(events)

        return events

    def _update_player_movement(self, dt: float, inp: InputState, events: list[GameEvent]) -> None:
        p = self.player
        p.in_water = is_in_water(p.pos, PLAYER_HEIGHT, self.world)
        blocked = self._blocked_structure_cells()
        is_solid = default_solid_query(self.world, blocked)

        wx, wz = camera_to_world_move(inp.move_forward, inp.move_right, inp.camera_yaw_deg)

        if inp.dash_pressed and p.dash_cooldown <= 0.0 and p.dash_timer <= 0.0:
            if p.stamina >= DASH_STAMINA_COST:
                p.stamina -= DASH_STAMINA_COST
                dx, dz = normalize_2d(wx, wz) if (wx != 0.0 or wz != 0.0) else (p.facing_x, p.facing_z)
                p.dash_dir_x, p.dash_dir_z = dx, dz
                p.dash_timer = DASH_DURATION
                p.dash_inv_timer = DASH_INV_DURATION
                p.dash_cooldown = DASH_COOLDOWN
                events.append(make_event("dash", pos=p.pos.to_list(), dir=[dx, dz]))
            else:
                events.append(make_event("toast", text=tr("toast.no_stamina")))

        if p.dash_timer > 0.0:
            p.dash_timer = max(0.0, p.dash_timer - dt)
            p.vel.x = p.dash_dir_x * DASH_SPEED
            p.vel.z = p.dash_dir_z * DASH_SPEED
        else:
            spd = MOVE_SPEED * (0.68 if p.in_water else 1.0) * p.buff_speed_mult
            p.vel.x = wx * spd
            p.vel.z = wz * spd

        # 점프 & 코요테 타임
        if p.on_ground:
            p.coyote_timer = 0.10
        else:
            p.coyote_timer = max(0.0, p.coyote_timer - dt)

        if p.in_water:
            p.vel.y = 3.2 if inp.jump_held else clamp(p.vel.y - GRAVITY * 0.25 * dt, -3.5, 4.0)
        else:
            if inp.jump_pressed and (p.on_ground or p.coyote_timer > 0.0):
                p.vel.y = JUMP_VELOCITY
                p.on_ground = False
                p.coyote_timer = 0.0
            p.vel.y = max(-28.0, p.vel.y - GRAVITY * dt)

        p.on_ground = move_and_collide(p.pos, p.vel, dt, PLAYER_HALF_W, PLAYER_HEIGHT, is_solid)

        # 낙하 안전장치
        if p.pos.y < -4.0:
            sy = self.world.get_surface_y(int(round(p.pos.x)), int(round(p.pos.z)))
            p.pos.y = float(sy) + 1.0
            p.vel.y = 0.0

    def _update_survival(self, dt: float) -> None:
        p = self.player
        stam_regen = 24.0 if p.hunger >= 30.0 else 12.0
        if p.dash_timer <= 0.0:
            p.stamina = min(p.max_stamina, p.stamina + stam_regen * dt)

        drain = 0.22 + (0.08 if p.dash_timer > 0.0 else 0.0)
        p.hunger = max(0.0, p.hunger - drain * dt)

        if p.hunger >= 60.0 and p.out_of_combat_timer >= 5.0 and p.hp < p.max_hp:
            p.hp = min(p.max_hp, p.hp + 1.0 * dt)
        elif p.hunger <= 0.0 and p.hp > 5.0:
            p.hp = max(5.0, p.hp - 1.5 * dt)

        # 모닥불 근처 온기 회복
        if self.near_station("campfire") and p.hp < p.max_hp:
            p.hp = min(p.max_hp, p.hp + 2.2 * dt)

    def _handle_primary_secondary(self, dt: float, inp: InputState, events: list[GameEvent]) -> None:
        p = self.player
        active = self.active_item_stack()
        idef = ITEMS.get(active.item_id) if active else None

        # 우클릭: 빠른 배치 / 농사 / 낚시 / 보스소환 / 음식·물약 / 강공격
        if inp.secondary_pressed:
            if idef and idef.summon_boss is not None:
                self._use_summon_item(idef.summon_boss, events)
                return
            if idef and idef.place_vehicle is not None:
                self._try_place_vehicle(idef.place_vehicle, inp.place_block or inp.target_block, events)
                return
            if idef and idef.kind == "tool_fishing":
                self._handle_fishing_action(events)
                return
            if idef and idef.kind == "tool_hoe":
                self._try_till_soil(inp.target_block, events)
                return
            if idef and idef.kind == "seed":
                self._try_plant_seed(inp.place_block or inp.target_block, events)
                return
            if idef and (idef.place_block_id is not None or idef.place_structure is not None):
                self._try_place_active(inp.place_block, events)
                return
            if idef and idef.kind in ("food", "potion"):
                self._consume_active_food(events)
                return
            self._perform_attack(is_heavy=True, events=events)
            return

        # 좌클릭 동작 분기
        if inp.primary_pressed or inp.primary_held:
            if inp.primary_pressed and idef and idef.summon_boss is not None:
                self._use_summon_item(idef.summon_boss, events)
                return
            if inp.primary_pressed and idef and idef.place_vehicle is not None:
                self._try_place_vehicle(idef.place_vehicle, inp.place_block or inp.target_block, events)
                return
            if inp.primary_pressed and idef and idef.kind == "tool_fishing":
                self._handle_fishing_action(events)
                return
            if inp.primary_pressed and idef and idef.kind == "tool_hoe":
                self._try_till_soil(inp.target_block, events)
                return
            if inp.primary_pressed and idef and idef.kind == "seed":
                self._try_plant_seed(inp.place_block or inp.target_block, events)
                return
            # 건축 모드일 때는 배치 우선
            if p.build_mode and inp.primary_pressed and idef and (idef.place_block_id is not None or idef.place_structure is not None):
                self._try_place_active(inp.place_block, events)
                return
            if idef and idef.kind in ("food", "potion") and inp.primary_pressed:
                self._consume_active_food(events)
                return
            # 곡괭이/도끼로 블록을 겨누는 중이면 채굴
            if inp.target_block is not None and idef and idef.kind in ("tool_pickaxe", "weapon_axe"):
                if self._in_reach(inp.target_block):
                    self._mine_block(dt, inp.target_block, idef.tool_power, idef.kind, events)
                    return
            # 맨손/블록을 들고 있지 않은 채 공격 입력
            if inp.primary_pressed or (p.attack_cooldown <= 0.0 and idef and idef.kind.startswith("weapon_")):
                self._perform_attack(is_heavy=False, events=events)
                return
            # 그 외에는 장착 도구(equipment['tool']) 폴백으로 채굴 지원
            if inp.target_block is not None and self._in_reach(inp.target_block):
                t_power, t_kind = self.effective_tool()
                self._mine_block(dt, inp.target_block, t_power, t_kind, events)
                return
        else:
            p.mining_target = None
            p.mining_progress = 0.0
            p.mining_needed = 0.0

    def _in_reach(self, bpos: tuple[int, int, int]) -> bool:
        p = self.player
        dist = math.sqrt((bpos[0] + 0.5 - p.pos.x) ** 2 + (bpos[1] + 0.5 - (p.pos.y + 1.0)) ** 2 + (bpos[2] + 0.5 - p.pos.z) ** 2)
        return dist <= REACH_DIST

    def _consume_active_food(self, events: list[GameEvent]) -> None:
        p = self.player
        active = self.active_item_stack()
        if not active:
            return
        idef = ITEMS.get(active.item_id)
        if not idef or idef.kind not in ("food", "potion"):
            return
        self.inventory.consume_slot("hotbar", p.active_hotbar, 1)
        p.hunger = min(p.max_hunger, p.hunger + idef.hunger_restore)
        p.hp = min(p.max_hp, p.hp + idef.hp_restore)
        p.stamina = min(p.max_stamina, p.stamina + idef.stamina_restore)
        if idef.buff_duration > 0.0:
            p.buff_attack_mult = max(p.buff_attack_mult, idef.buff_attack_mult)
            p.buff_speed_mult = max(p.buff_speed_mult, idef.buff_speed_mult)
            p.buff_timer = max(p.buff_timer, idef.buff_duration)
        events.append(make_event("pickup", item_id=idef.item_id, qty=1))
        if idef.hunger_restore > 0:
            suffix = tr("label.food_hunger_suffix", val=int(idef.hunger_restore))
        elif idef.hp_restore > 0:
            suffix = tr("label.food_hp_suffix", val=int(idef.hp_restore))
        else:
            suffix = tr("label.food_use_suffix")
        events.append(make_event("toast", text=f"{tr(idef.name_key)}{suffix}"))

    def _try_place_active(self, place_pos: tuple[int, int, int] | None, events: list[GameEvent]) -> None:
        if place_pos is None or not self._in_reach(place_pos):
            events.append(make_event("toast", text=tr("toast.out_of_range")))
            return
        x, y, z = place_pos
        if y < 1 or y >= 47:
            return
        # 플레이어와 겹치는 위치는 설치 금지 (단, 비고체 바닥 구조물은 허용)
        active = self.active_item_stack()
        if not active:
            return
        idef = ITEMS.get(active.item_id)
        if not idef:
            return
        p = self.player
        is_solid_place = idef.place_block_id is not None or (
            idef.place_structure is not None and STRUCTURES[idef.place_structure].solid
        )
        if is_solid_place and abs(x + 0.5 - p.pos.x) < 0.72 and abs(z + 0.5 - p.pos.z) < 0.72 and (p.pos.y - 0.1 < y + 1.0 and p.pos.y + PLAYER_HEIGHT > y + 0.1):
            return
        if self.world.is_solid(x, y, z) or (x, y, z) in self.structures:
            return

        if idef.place_block_id is not None:
            self.world.set_block(x, y, z, idef.place_block_id, record_delta=True)
            self.inventory.consume_slot("hotbar", p.active_hotbar, 1)
            self._mark_chunk_dirty_for_pos(x, z)
            events.append(make_event("block_placed", x=x, y=y, z=z, block_id=int(idef.place_block_id)))
            return

        if idef.place_structure is not None:
            sdef = STRUCTURES[idef.place_structure]
            sid = f"{idef.place_structure}_{uuid.uuid4().hex[:8]}"
            inst = StructureInstance(
                struct_id=sid,
                structure_type=idef.place_structure,
                x=x, y=y, z=z,
                rotation=p.build_rotation,
                hp=sdef.max_hp,
                max_hp=sdef.max_hp,
                activated=(idef.place_structure in ("campfire", "waypoint_obelisk")),
            )
            self.structures[(x, y, z)] = inst
            if idef.place_structure == "chest":
                self.chests[sid] = make_empty_chest()
            elif idef.place_structure == "campfire":
                p.respawn_anchor = Vec3(x + 0.5, float(y) + 0.2, z + 0.5)
            self.inventory.consume_slot("hotbar", p.active_hotbar, 1)
            events.append(make_event("block_placed", x=x, y=y, z=z, structure=idef.place_structure))

    def _mark_chunk_dirty_for_pos(self, x: int, z: int) -> None:
        cx = math.floor(x / 16)
        cz = math.floor(z / 16)
        self._pending_dirty_chunks.add((cx, cz))
        lx = x - cx * 16
        lz = z - cz * 16
        if lx == 0:
            self._pending_dirty_chunks.add((cx - 1, cz))
        elif lx == 15:
            self._pending_dirty_chunks.add((cx + 1, cz))
        if lz == 0:
            self._pending_dirty_chunks.add((cx, cz - 1))
        elif lz == 15:
            self._pending_dirty_chunks.add((cx, cz + 1))

    def _mine_block(
        self, dt: float, bpos: tuple[int, int, int], tool_power: float, tool_kind: str, events: list[GameEvent]
    ) -> None:
        # 작물 우선 수확/제거
        if bpos in self.crops:
            crop = self.crops[bpos]
            if crop.stage >= 3:
                self._harvest_crop(bpos, events)
            else:
                self.crops.pop(bpos)
                self.spawn_drop("wheat_seed", 1, Vec3(bpos[0] + 0.5, bpos[1] + 0.4, bpos[2] + 0.5))
                events.append(make_event("block_broken", x=bpos[0], y=bpos[1], z=bpos[2], block_id=0))
            return

        # 구조물 체크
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
                    other_cf = next(
                        (s for s in self.structures.values() if s.structure_type == "campfire" and s.activated),
                        None,
                    )
                    if other_cf is not None:
                        self.player.respawn_anchor = Vec3(other_cf.x + 0.5, float(other_cf.y) + 0.2, other_cf.z + 0.5)
                    else:
                        spawn_y = float(self.world.get_surface_y(0, 0))
                        self.player.respawn_anchor = Vec3(0.5, spawn_y + 0.05, 0.5)
            self.spawn_drop(st.structure_type, 1, dpos)
            events.append(make_event("block_broken", x=st.x, y=st.y, z=st.z, block_id=0))
            return

        x, y, z = bpos
        bid = self.world.get_block(x, y, z)
        if bid in (BlockId.AIR, BlockId.WATER) or y <= 0:
            return
        bdef = BLOCKS[bid]
        affinity = 1.0
        if bdef.preferred_tool == "pickaxe" and tool_kind == "tool_pickaxe":
            affinity = 2.5
        elif bdef.preferred_tool == "axe" and tool_kind == "weapon_axe":
            affinity = 2.2

        tool_bonus = self.player.gear_upgrades.get("tool", 0) * 0.25
        needed = compute_mine_time(bdef.hardness, tool_power + tool_bonus, affinity)
        p = self.player
        if p.mining_target != bpos:
            p.mining_target = bpos
            p.mining_progress = 0.0
        p.mining_needed = needed
        p.mining_progress += dt
        if p.mining_progress < needed:
            return

        p.mining_target = None
        p.mining_progress = 0.0
        p.mining_needed = 0.0
        self.world.set_block(x, y, z, BlockId.AIR, record_delta=True)
        self._mark_chunk_dirty_for_pos(x, z)

        dpos = Vec3(x + 0.5, y + 0.4, z + 0.5)
        if bdef.drop_item:
            self.spawn_drop(bdef.drop_item, bdef.drop_qty, dpos)
        for bonus_id, bonus_qty, prob in bdef.bonus_drops:
            if self.rng.random() <= prob:
                self.spawn_drop(bonus_id, bonus_qty, dpos)

        events.append(make_event("block_broken", x=x, y=y, z=z, block_id=int(bid)))

    def _perform_attack(self, is_heavy: bool, events: list[GameEvent]) -> None:
        p = self.player
        if p.attack_cooldown > 0.0:
            return
        weapon_atk, kind, speed, rng_dist, stam_cost = self.effective_weapon()
        req_stam = HEAVY_STAMINA_COST if is_heavy else stam_cost
        if req_stam > 0.0 and p.stamina < req_stam:
            events.append(make_event("toast", text=tr("toast.no_stamina")))
            return
        p.stamina = max(0.0, p.stamina - req_stam)
        p.out_of_combat_timer = 0.0

        step = p.combo_step
        combo_mult = COMBO_MULTS[step]
        atk_mult = HEAVY_ATTACK_MULT if is_heavy else 1.0
        p.attack_cooldown = speed * (1.28 if is_heavy else 1.0)
        p.combo_step = (step + 1) % 3
        p.combo_timer = COMBO_WINDOW

        events.append(make_event("attack_swing", weapon_kind=kind, combo_step=step, is_heavy=is_heavy))

        # 원거리 무기 (활 / 수정 지팡이) — 명중 시 대상 방어력 경감 적용
        if kind in ("weapon_bow", "weapon_staff"):
            raw_dmg = float(p.base_attack + weapon_atk) * combo_mult * atk_mult * p.buff_attack_mult
            dmg_preview = max(1, round(raw_dmg))
            spd = 20.0 if kind == "weapon_bow" else 14.0
            splash = 0.0 if kind == "weapon_bow" else 1.6
            self._proj_seq += 1
            self.projectiles.append(
                ProjectileEntity(
                    proj_id=f"p_{self._proj_seq}",
                    owner="player",
                    pos=Vec3(p.pos.x + p.facing_x * 0.7, p.pos.y + 1.15, p.pos.z + p.facing_z * 0.7),
                    vel=Vec3(p.facing_x * spd, 0.0, p.facing_z * spd),
                    damage=dmg_preview,
                    ttl=rng_dist / spd,
                    splash_radius=splash,
                    color_hex="#FDE047" if kind == "weapon_bow" else "#A78BFA",
                    raw_damage=raw_dmg,
                    apply_defense=True,
                )
            )
            return

        # 근접 부채꼴 판정
        arc_deg = 140.0 if kind == "weapon_axe" else 120.0
        hit_stop = COMBO_HIT_STOP[step]
        knock = COMBO_KNOCKBACK[step] * (1.25 if is_heavy else 1.0)
        for mob in list(self.monsters):
            if abs(mob.pos.y - p.pos.y) > 2.2:
                continue
            if in_melee_arc(p.pos.x, p.pos.z, p.facing_x, p.facing_z, mob.pos.x, mob.pos.z, rng_dist, arc_deg):
                edef = ENEMIES[mob.enemy_id]
                dmg = compute_damage(p.base_attack, weapon_atk, edef.defense, combo_mult=combo_mult, attack_type_mult=atk_mult, buff_mult=p.buff_attack_mult)
                self._damage_monster(mob, dmg, knock, p.pos.x, p.pos.z, hit_stop, step == 2 or is_heavy, events)

    def _cast_skill(self, skill_id: str, events: list[GameEvent]) -> None:
        sdef = SKILLS[skill_id]
        p = self.player
        if p.skill_cooldowns.get(skill_id, 0.0) > 0.0:
            events.append(make_event("toast", text=tr("toast.skill_cd")))
            return
        if p.stamina < sdef.stamina_cost:
            events.append(make_event("toast", text=tr("toast.no_stamina")))
            return
        p.stamina -= sdef.stamina_cost
        p.skill_cooldowns[skill_id] = sdef.cooldown
        p.out_of_combat_timer = 0.0
        events.append(make_event("skill_cast", skill_id=skill_id, pos=p.pos.to_list(), radius=sdef.radius))

        if skill_id == "vital_surge":
            heal = p.max_hp * sdef.heal_ratio
            p.hp = min(p.max_hp, p.hp + heal)
            p.buff_attack_mult = max(p.buff_attack_mult, sdef.buff_mult)
            p.buff_speed_mult = max(p.buff_speed_mult, sdef.buff_mult)
            p.buff_timer = max(p.buff_timer, sdef.buff_duration)
            return

        weapon_atk, _, _, _, _ = self.effective_weapon()
        for mob in list(self.monsters):
            dist = math.hypot(mob.pos.x - p.pos.x, mob.pos.z - p.pos.z)
            if dist <= sdef.radius and abs(mob.pos.y - p.pos.y) <= 2.6:
                edef = ENEMIES[mob.enemy_id]
                dmg = compute_damage(p.base_attack, weapon_atk, edef.defense, combo_mult=1.0, attack_type_mult=sdef.damage_mult, buff_mult=p.buff_attack_mult)
                self._damage_monster(mob, dmg, sdef.knockback, p.pos.x, p.pos.z, 0.055, True, events)

    def _damage_monster(
        self,
        mob: MonsterEntity,
        dmg: int,
        knock: float,
        src_x: float,
        src_z: float,
        hit_stop: float,
        is_crit: bool,
        events: list[GameEvent],
    ) -> None:
        mob.hp -= dmg
        mob.hurt_flash = 0.12
        kx, kz = normalize_2d(mob.pos.x - src_x, mob.pos.z - src_z)
        mob.vel.x = kx * knock
        mob.vel.z = kz * knock
        mob.vel.y = max(mob.vel.y, 2.2)
        events.append(make_event("hit", pos=mob.pos.to_list(), damage=dmg, is_crit=is_crit, hit_stop=hit_stop, is_enemy=True))

        if mob.hp <= 0.0:
            self._kill_monster(mob, events)

    def _kill_monster(self, mob: MonsterEntity, events: list[GameEvent]) -> None:
        if mob in self.monsters:
            self.monsters.remove(mob)
        edef = ENEMIES[mob.enemy_id]
        for drop_id, drop_qty, prob in edef.drops:
            if self.rng.random() <= prob:
                self.spawn_drop(drop_id, drop_qty, mob.pos.copy())
        self.grant_xp(edef.xp_reward, events)
        if edef.is_boss:
            bname = tr(edef.name_key)
            events.append(make_event("boss_defeated", enemy_id=edef.enemy_id, pos=mob.pos.to_list()))
            events.append(make_event("toast", text=tr("toast.boss_defeated", name=bname)))
            if edef.enemy_id not in self.player.defeated_bosses:
                self.player.defeated_bosses.append(edef.enemy_id)
            if len({"forest_guardian", "mountain_golem_boss", "crystal_lord"} - set(self.player.defeated_bosses)) == 0:
                events.append(make_event("toast", text=tr("toast.all_bosses_cleared")))

    def grant_xp(self, amount: int, events: list[GameEvent]) -> None:
        p = self.player
        p.xp += amount
        while p.xp >= xp_to_next_level(p.level):
            p.xp -= xp_to_next_level(p.level)
            p.level += 1
            p.max_hp += 15.0
            p.max_stamina += 8.0
            p.base_attack += 2
            p.hp = p.max_hp
            p.stamina = p.max_stamina
            events.append(make_event("level_up", level=p.level))
            events.append(make_event("toast", text=tr("toast.level_up", lv=p.level)))

    def spawn_drop(self, item_id: str, qty: int, pos: Vec3) -> None:
        self._drop_seq += 1
        self.drops.append(
            DropEntity(
                drop_id=f"d_{self._drop_seq}",
                item_id=item_id,
                quantity=qty,
                pos=Vec3(
                    pos.x + self.rng.uniform(-0.25, 0.25),
                    pos.y + 0.15,
                    pos.z + self.rng.uniform(-0.25, 0.25),
                ),
                bob_phase=self.rng.uniform(0.0, math.tau),
            )
        )

    def _update_turrets(self, dt: float, events: list[GameEvent]) -> None:
        for st in self.structures.values():
            sdef = STRUCTURES.get(st.structure_type)
            if not sdef or not sdef.is_turret:
                continue
            st.cooldown = max(0.0, st.cooldown - dt)
            if st.cooldown > 0.0 or not self.monsters:
                continue
            tx, ty, tz = st.x + 0.5, st.y + 1.15, st.z + 0.5
            nearest: MonsterEntity | None = None
            best_d = sdef.turret_range
            for mob in self.monsters:
                d = math.sqrt((mob.pos.x - tx) ** 2 + (mob.pos.y + 0.5 - ty) ** 2 + (mob.pos.z - tz) ** 2)
                if d < best_d:
                    best_d = d
                    nearest = mob
            if nearest is None:
                continue
            st.cooldown = sdef.turret_cooldown
            dx, dy, dz = nearest.pos.x - tx, (nearest.pos.y + 0.6) - ty, nearest.pos.z - tz
            ln = max(1e-5, math.sqrt(dx * dx + dy * dy + dz * dz))
            spd = 18.0
            self._proj_seq += 1
            self.projectiles.append(
                ProjectileEntity(
                    proj_id=f"t_{self._proj_seq}",
                    owner="turret",
                    pos=Vec3(tx, ty, tz),
                    vel=Vec3(dx / ln * spd, dy / ln * spd, dz / ln * spd),
                    damage=sdef.turret_damage,
                    ttl=1.2,
                    color_hex="#38BDF8",
                )
            )
            events.append(make_event("turret_shot", origin=[tx, ty, tz], target=nearest.pos.to_list()))

    def _update_ambient_spawns(self, dt: float) -> None:
        self._mob_spawn_timer -= dt
        if self._mob_spawn_timer > 0.0:
            return
        self._mob_spawn_timer = 7.5 if self.clock.phase.value == "night" else 11.0
        cap = MAX_AMBIENT_MOBS + (4 if self.clock.phase.value == "night" else 0)
        if len(self.monsters) >= cap:
            return
        p = self.player
        ang = self.rng.uniform(0.0, math.tau)
        dist = self.rng.uniform(16.0, 26.0)
        wx = int(round(p.pos.x + math.cos(ang) * dist))
        wz = int(round(p.pos.z + math.sin(ang) * dist))
        biome = self.world.get_biome(wx, wz)
        if biome == BiomeId.ANCIENT_CRYSTAL:
            eid = "crystal_wisp"
        elif biome == BiomeId.ROCK_SNOW_MOUNTAIN:
            eid = "rock_golem"
        elif biome == BiomeId.FOREST:
            eid = "wolf" if self.rng.random() < 0.45 else "goblin"
        else:
            eid = "goblin" if self.clock.phase.value == "night" else "slime"
        self._spawn_monster(eid, wx, wz, is_raider=False)

    def _update_monsters(self, dt: float, events: list[GameEvent]) -> None:
        p = self.player
        blocked = self._blocked_structure_cells()
        is_solid = default_solid_query(self.world, blocked)

        for mob in list(self.monsters):
            edef = ENEMIES[mob.enemy_id]
            mob.hurt_flash = max(0.0, mob.hurt_flash - dt)
            mob.slow_timer = max(0.0, mob.slow_timer - dt)
            mob.attack_cooldown = max(0.0, mob.attack_cooldown - dt)
            mob.ai_timer -= dt

            dist_p = math.hypot(p.pos.x - mob.pos.x, p.pos.z - mob.pos.z)
            # 멀리 벗어난 일반 몬스터 정리 (보스/습격자 유지)
            if dist_p > 52.0 and not mob.is_raider and not edef.is_boss:
                self.monsters.remove(mob)
                continue

            if edef.is_boss:
                self._update_boss_ai(mob, edef, dt, dist_p, events)

            spd_mult = 0.42 if mob.slow_timer > 0.0 else 1.0
            if mob.hurt_flash > 0.0:
                # 넉백 감쇠
                mob.vel.x *= max(0.0, 1.0 - 6.0 * dt)
                mob.vel.z *= max(0.0, 1.0 - 6.0 * dt)
            elif dist_p <= edef.aggro_range or mob.is_raider or edef.is_boss:
                nx, nz = normalize_2d(p.pos.x - mob.pos.x, p.pos.z - mob.pos.z)
                mob.facing_x, mob.facing_z = nx, nz
                if dist_p > (edef.attack_range * 0.85):
                    mob.vel.x = nx * edef.move_speed * spd_mult
                    mob.vel.z = nz * edef.move_speed * spd_mult
                else:
                    mob.vel.x = 0.0
                    mob.vel.z = 0.0
                # 공격 판정
                if dist_p <= edef.attack_range and mob.attack_cooldown <= 0.0:
                    mob.attack_cooldown = edef.attack_cooldown
                    if edef.is_ranged:
                        self._proj_seq += 1
                        self.projectiles.append(
                            ProjectileEntity(
                                proj_id=f"e_{self._proj_seq}",
                                owner="enemy",
                                pos=Vec3(mob.pos.x, mob.pos.y + 0.9, mob.pos.z),
                                vel=Vec3(nx * 11.0, 0.0, nz * 11.0),
                                damage=edef.atk,
                                ttl=1.5,
                                color_hex="#F43F5E",
                            )
                        )
                    elif abs(p.pos.y - mob.pos.y) <= 1.8:
                        self._damage_player(edef.atk, events)
            else:
                if mob.ai_timer <= 0.0:
                    mob.ai_timer = self.rng.uniform(2.0, 4.5)
                    ang = self.rng.uniform(0.0, math.tau)
                    if self.rng.random() < 0.55:
                        mob.wander_x = math.cos(ang) * edef.move_speed * 0.4
                        mob.wander_z = math.sin(ang) * edef.move_speed * 0.4
                    else:
                        mob.wander_x, mob.wander_z = 0.0, 0.0
                mob.vel.x = mob.wander_x
                mob.vel.z = mob.wander_z

            # 앞이 1칸 막혔으면 점프 시도
            if mob.hurt_flash <= 0.0 and (abs(mob.vel.x) > 0.2 or abs(mob.vel.z) > 0.2):
                fx = math.floor(mob.pos.x + (mob.facing_x * 0.7))
                fz = math.floor(mob.pos.z + (mob.facing_z * 0.7))
                fy = math.floor(mob.pos.y + 0.2)
                if is_solid(fx, fy, fz) and not is_solid(fx, fy + 1, fz) and mob.vel.y == 0.0:
                    mob.vel.y = 7.4

            mob.vel.y = max(-24.0, mob.vel.y - GRAVITY * dt)
            move_and_collide(mob.pos, mob.vel, dt, 0.36, edef.size[1], is_solid)

    def _damage_player(self, raw_atk: float, events: list[GameEvent]) -> None:
        p = self.player
        if p.dash_inv_timer > 0.0 or p.hit_inv_timer > 0.0:
            return
        total_def = self.effective_armor_defense()
        dmg = compute_damage(raw_atk, 0.0, total_def)
        p.hp = max(0.0, p.hp - dmg)
        p.hit_inv_timer = HIT_INV_DURATION
        p.out_of_combat_timer = 0.0
        if self.clock.raid_active:
            self.clock.raid_damage_taken += dmg
        events.append(make_event("player_hurt", damage=dmg, pos=p.pos.to_list()))

    def _update_projectiles(self, dt: float, events: list[GameEvent]) -> None:
        p = self.player
        for proj in list(self.projectiles):
            proj.ttl -= dt
            proj.pos.x += proj.vel.x * dt
            proj.pos.y += proj.vel.y * dt
            proj.pos.z += proj.vel.z * dt

            hit = False
            if proj.ttl <= 0.0 or self.world.is_solid(math.floor(proj.pos.x), math.floor(proj.pos.y), math.floor(proj.pos.z)):
                hit = True
            elif proj.owner in ("player", "turret"):
                for mob in list(self.monsters):
                    if math.hypot(mob.pos.x - proj.pos.x, mob.pos.z - proj.pos.z) < 0.85 and abs((mob.pos.y + 0.6) - proj.pos.y) < 1.35:
                        if proj.splash_radius > 0.0:
                            for m2 in list(self.monsters):
                                if math.hypot(m2.pos.x - proj.pos.x, m2.pos.z - proj.pos.z) <= proj.splash_radius:
                                    dmg = (
                                        compute_damage(proj.raw_damage if proj.raw_damage is not None else proj.damage, 0.0, ENEMIES[m2.enemy_id].defense)
                                        if proj.apply_defense else proj.damage
                                    )
                                    self._damage_monster(m2, dmg, 3.0, proj.pos.x, proj.pos.z, 0.025, False, events)
                        else:
                            dmg = (
                                compute_damage(proj.raw_damage if proj.raw_damage is not None else proj.damage, 0.0, ENEMIES[mob.enemy_id].defense)
                                if proj.apply_defense else proj.damage
                            )
                            self._damage_monster(mob, dmg, 2.2, proj.pos.x, proj.pos.z, 0.02, False, events)
                        hit = True
                        break
            elif proj.owner == "enemy":
                if math.hypot(p.pos.x - proj.pos.x, p.pos.z - proj.pos.z) < 0.72 and abs((p.pos.y + 0.9) - proj.pos.y) < 1.2:
                    self._damage_player(proj.damage, events)
                    hit = True

            if hit and proj in self.projectiles:
                self.projectiles.remove(proj)

    def _update_drops(self, dt: float, events: list[GameEvent]) -> None:
        p = self.player
        for drop in list(self.drops):
            drop.ttl -= dt
            drop.bob_phase += dt * 3.0
            if drop.ttl <= 0.0:
                self.drops.remove(drop)
                continue
            dx = p.pos.x - drop.pos.x
            dz = p.pos.z - drop.pos.z
            dy = (p.pos.y + 0.7) - drop.pos.y
            dist = math.sqrt(dx * dx + dy * dy + dz * dz)
            if dist <= PICKUP_RADIUS:
                left = self.inventory.add_item(drop.item_id, drop.quantity)
                if left < drop.quantity:
                    events.append(make_event("pickup", item_id=drop.item_id, qty=drop.quantity - left))
                if left <= 0:
                    self.drops.remove(drop)
                else:
                    drop.quantity = left
            elif dist <= MAGNET_RADIUS and dist > 0.05:
                drop.pos.x += dx / dist * MAGNET_SPEED * dt
                drop.pos.y += dy / dist * MAGNET_SPEED * dt
                drop.pos.z += dz / dist * MAGNET_SPEED * dt

    def _handle_player_death(self, events: list[GameEvent]) -> None:
        p = self.player
        dropped = self.inventory.extract_death_drop(ratio=0.35)
        if dropped:
            stone = GravestoneEntity(
                stone_id=f"grave_{uuid.uuid4().hex[:6]}",
                pos=p.pos.copy(),
                items=dropped,
            )
            self.gravestones.append(stone)
        self.mode = GameMode.DEAD
        events.append(make_event("player_dead", gravestone_pos=p.pos.to_list()))

    def should_autosave(self) -> bool:
        if self._autosave_timer >= 60.0:
            self._autosave_timer = 0.0
            return True
        return False

    # ---------------- Phase 2: 농사 / 낚시 / 방어 함정 ----------------

    def _try_till_soil(self, bpos: tuple[int, int, int] | None, events: list[GameEvent]) -> None:
        if bpos is None or not self._in_reach(bpos):
            events.append(make_event("toast", text=tr("toast.out_of_range")))
            return
        x, y, z = bpos
        bid = self.world.get_block(x, y, z)
        if bid not in (BlockId.GRASS, BlockId.DIRT):
            return
        if self.world.get_block(x, y + 1, z) not in (BlockId.AIR, BlockId.FLOWER_PATCH):
            return
        self.world.set_block(x, y, z, BlockId.FARMLAND, record_delta=True)
        self._mark_chunk_dirty_for_pos(x, z)
        if bid == BlockId.GRASS and self.rng.random() <= 0.20:
            self.spawn_drop("wheat_seed", 1, Vec3(x + 0.5, y + 1.15, z + 0.5))
        events.append(make_event("block_placed", x=x, y=y, z=z, block_id=int(BlockId.FARMLAND)))
        events.append(make_event("toast", text=tr("toast.tilled")))

    def _try_plant_seed(self, target_pos: tuple[int, int, int] | None, events: list[GameEvent]) -> None:
        if target_pos is None or not self._in_reach(target_pos):
            events.append(make_event("toast", text=tr("toast.out_of_range")))
            return
        x, y, z = target_pos
        # 클릭 대상이 농지 블록이면 바로 위(y+1)에 파종
        if self.world.get_block(x, y, z) == BlockId.FARMLAND:
            cy = y + 1
        elif self.world.get_block(x, y - 1, z) == BlockId.FARMLAND:
            cy = y
        elif (x, y, z) in self.structures and self.structures[(x, y, z)].structure_type == "farmland_plot":
            cy = y
        else:
            return
        cpos = (x, cy, z)
        if cpos in self.crops:
            return
        if not self.inventory.consume_slot("hotbar", self.player.active_hotbar, 1):
            return
        self.crops[cpos] = CropState(crop_id="wheat", x=x, y=cy, z=z, growth=0.0, stage=0)
        events.append(make_event("block_placed", x=x, y=cy, z=z, crop="wheat"))
        events.append(make_event("toast", text=tr("toast.planted")))

    def _harvest_crop(self, cpos: tuple[int, int, int], events: list[GameEvent]) -> None:
        crop = self.crops.pop(cpos, None)
        if crop is None:
            return
        dpos = Vec3(cpos[0] + 0.5, cpos[1] + 0.35, cpos[2] + 0.5)
        self.spawn_drop("wheat", 2, dpos)
        self.spawn_drop("wheat_seed", 2, dpos)
        events.append(make_event("crop_harvest", x=cpos[0], y=cpos[1], z=cpos[2], qty=2))
        events.append(make_event("toast", text=tr("toast.harvested", qty=2)))

    def _is_crop_hydrated(self, x: int, y: int, z: int) -> bool:
        for dz in range(-4, 5):
            for dx in range(-4, 5):
                for dy in (-1, 0, -2):
                    if self.world.is_water(x + dx, y + dy, z + dz):
                        return True
        return False

    def _update_crops(self, dt: float) -> None:
        day_mult = 1.2 if self.clock.phase == DayPhase.DAY else 1.0
        for crop in self.crops.values():
            if crop.growth >= 100.0:
                continue
            rate = 3.2 if self._is_crop_hydrated(crop.x, crop.y, crop.z) else 1.4
            crop.growth = min(100.0, crop.growth + rate * day_mult * dt)
            crop.stage = min(3, int(crop.growth // 33.4))

    def _find_nearby_water(self, max_dist: float = 6.5) -> Vec3 | None:
        p = self.player.pos
        px, py, pz = int(math.floor(p.x)), int(math.floor(p.y)), int(math.floor(p.z))
        best: Vec3 | None = None
        best_d = max_dist + 0.01
        r = int(math.ceil(max_dist))
        for dz in range(-r, r + 1):
            for dx in range(-r, r + 1):
                for dy in (-2, -1, 0, -3):
                    if self.world.is_water(px + dx, py + dy, pz + dz):
                        d = math.hypot(dx, dz)
                        if d < best_d:
                            best_d = d
                            best = Vec3(px + dx + 0.5, float(py + dy) + 0.9, pz + dz + 0.5)
        return best

    def _handle_fishing_action(self, events: list[GameEvent]) -> None:
        fs = self.fishing
        if not fs.active:
            water_pos = self._find_nearby_water(6.5)
            if water_pos is None:
                events.append(make_event("toast", text=tr("toast.fishing_need_water")))
                return
            fs.active = True
            fs.phase = "waiting"
            fs.bobber_pos = water_pos
            fs.wait_timer = self.rng.uniform(2.8, 5.5)
            fs.bite_timer = 0.0
            events.append(make_event("fishing_cast", pos=water_pos.to_list()))
            events.append(make_event("toast", text=tr("toast.fishing_wait")))
            return

        if fs.phase == "bite":
            fs.active = False
            fs.phase = "idle"
            bpos = fs.bobber_pos.to_list() if fs.bobber_pos else self.player.pos.to_list()
            fs.bobber_pos = None
            left = self.inventory.add_item("raw_fish", 1)
            if left > 0:
                self.spawn_drop("raw_fish", 1, self.player.pos.copy())
            if self.rng.random() <= 0.20:
                bonus = "crystal_shard" if self.rng.random() < 0.35 else "wheat_seed"
                self.inventory.add_item(bonus, 1)
            self.grant_xp(12, events)
            events.append(make_event("fishing_catch", pos=bpos, item_id="raw_fish"))
            events.append(make_event("toast", text=tr("toast.fishing_catch")))
        else:
            fs.active = False
            fs.phase = "idle"
            fs.bobber_pos = None
            events.append(make_event("toast", text=tr("toast.fishing_miss")))

    def _update_fishing(self, dt: float, events: list[GameEvent]) -> None:
        fs = self.fishing
        if not fs.active or fs.bobber_pos is None:
            return
        dist = math.hypot(self.player.pos.x - fs.bobber_pos.x, self.player.pos.z - fs.bobber_pos.z)
        if dist > 6.8:
            fs.active = False
            fs.phase = "idle"
            fs.bobber_pos = None
            return
        if fs.phase == "waiting":
            fs.wait_timer -= dt
            if fs.wait_timer <= 0.0:
                fs.phase = "bite"
                fs.bite_timer = 2.6
                events.append(make_event("fishing_bite", pos=fs.bobber_pos.to_list()))
                events.append(make_event("toast", text=tr("toast.fishing_bite")))
        elif fs.phase == "bite":
            fs.bite_timer -= dt
            if fs.bite_timer <= 0.0:
                fs.active = False
                fs.phase = "idle"
                fs.bobber_pos = None
                events.append(make_event("toast", text=tr("toast.fishing_miss")))

    def _update_traps(self, dt: float, events: list[GameEvent]) -> None:
        if not self.monsters:
            return
        for st in self.structures.values():
            sdef = STRUCTURES.get(st.structure_type)
            if not sdef or (sdef.trap_damage <= 0 and sdef.slow_duration <= 0.0):
                continue
            st.cooldown = max(0.0, st.cooldown - dt)
            if st.cooldown > 0.0:
                continue
            cx, cy, cz = st.x + 0.5, float(st.y), st.z + 0.5
            triggered = False
            for mob in list(self.monsters):
                if abs(mob.pos.y - cy) > 1.4:
                    continue
                if math.hypot(mob.pos.x - cx, mob.pos.z - cz) <= sdef.trap_range:
                    triggered = True
                    if sdef.trap_damage > 0:
                        self._damage_monster(mob, sdef.trap_damage, 1.8, cx, cz, 0.0, False, events)
                    if sdef.slow_duration > 0.0:
                        mob.slow_timer = max(mob.slow_timer, sdef.slow_duration)
            if triggered:
                st.cooldown = sdef.trap_interval
                events.append(make_event("trap_trigger", x=st.x, y=st.y, z=st.z, kind=st.structure_type))

    # ---------------- Phase 3: 수송 / 보스 토벌 / 무피격 보상 ----------------

    def _try_place_vehicle(self, kind: str, target_pos: tuple[int, int, int] | None, events: list[GameEvent]) -> None:
        if target_pos is None or not self._in_reach(target_pos):
            events.append(make_event("toast", text=tr("toast.out_of_range")))
            return
        tx, ty, tz = target_pos
        if kind == "minecart":
            has_rail = any(
                (tx, ty + dy, tz) in self.structures and self.structures[(tx, ty + dy, tz)].structure_type == "rail_track"
                for dy in (0, -1, 1)
            )
            if not has_rail:
                events.append(make_event("toast", text=tr("toast.vehicle_need_rail")))
                return
            pos = Vec3(tx + 0.5, float(ty) + 0.1, tz + 0.5)
        else:
            is_water_tile = self.world.is_water(tx, ty, tz) or self.world.is_water(tx, ty - 1, tz)
            if not is_water_tile:
                events.append(make_event("toast", text=tr("toast.vehicle_need_water")))
                return
            wy = ty if self.world.is_water(tx, ty, tz) else ty - 1
            pos = Vec3(tx + 0.5, float(wy) + 0.85, tz + 0.5)

        if not self.inventory.consume_slot("hotbar", self.player.active_hotbar, 1):
            return
        vid = f"{kind}_{uuid.uuid4().hex[:6]}"
        self.vehicles[vid] = VehicleEntity(vehicle_id=vid, kind=kind, pos=pos)
        events.append(make_event("block_placed", x=tx, y=ty, z=tz, vehicle=kind))

    def _dismount_vehicle(self, events: list[GameEvent]) -> None:
        p = self.player
        vid = p.riding_vehicle_id
        p.riding_vehicle_id = None
        veh = self.vehicles.get(vid or "")
        if veh is not None:
            events.append(make_event("vehicle_toggle", kind=veh.kind, mounted=False))
            events.append(make_event("toast", text=tr("toast.vehicle_dismount")))

    def _update_vehicle_riding(self, dt: float, inp: InputState, events: list[GameEvent]) -> None:
        p = self.player
        veh = self.vehicles.get(p.riding_vehicle_id or "")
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
                if (bx, by + dy, bz) in self.structures and self.structures[(bx, by + dy, bz)].structure_type == "rail_track":
                    rail_y = by + dy
                    break
            if rail_y is not None:
                veh.pos.x = nx
                veh.pos.z = nz
                veh.pos.y = float(rail_y) + 0.1
                if abs(wx) > 0.05 or abs(wz) > 0.05:
                    veh.yaw = math.degrees(math.atan2(wx, wz))
        else:
            # 나룻배: 수면 위 고속 이동
            spd = 10.5
            nx = veh.pos.x + wx * spd * dt
            nz = veh.pos.z + wz * spd * dt
            bx, bz = math.floor(nx), math.floor(nz)
            wy = math.floor(veh.pos.y - 0.1)
            if self.world.is_water(bx, wy, bz) or self.world.is_water(bx, wy - 1, bz):
                veh.pos.x = nx
                veh.pos.z = nz
                if abs(wx) > 0.05 or abs(wz) > 0.05:
                    veh.yaw = math.degrees(math.atan2(wx, wz))
        p.pos = Vec3(veh.pos.x, veh.pos.y + 0.35, veh.pos.z)
        p.vel = Vec3(0.0, 0.0, 0.0)
        p.on_ground = True

    def _use_summon_item(self, boss_id: str, events: list[GameEvent]) -> None:
        if any(ENEMIES[m.enemy_id].is_boss for m in self.monsters):
            events.append(make_event("toast", text=tr("toast.boss_already_active")))
            return
        if not self.inventory.consume_slot("hotbar", self.player.active_hotbar, 1):
            return
        self.summon_boss(boss_id, events)

    def summon_boss(self, boss_id: str, events: list[GameEvent]) -> MonsterEntity | None:
        edef = ENEMIES.get(boss_id)
        if edef is None or not edef.is_boss:
            return None
        p = self.player
        bx = int(round(p.pos.x + p.facing_x * 12.0))
        bz = int(round(p.pos.z + p.facing_z * 12.0))
        sy = self.world.get_surface_y(bx, bz)
        self._mob_seq += 1
        boss = MonsterEntity(
            entity_id=f"boss_{self._mob_seq}",
            enemy_id=boss_id,
            pos=Vec3(bx + 0.5, float(sy) + 0.1, bz + 0.5),
            hp=float(edef.max_hp),
            max_hp=float(edef.max_hp),
            boss_phase=1,
            boss_skill_timer=4.5,
        )
        self.monsters.append(boss)
        bname = tr(edef.name_key)
        events.append(make_event("boss_spawn", enemy_id=boss_id, pos=boss.pos.to_list()))
        events.append(make_event("toast", text=tr("toast.boss_spawn", name=bname)))
        return boss

    def _update_boss_ai(self, mob: MonsterEntity, edef, dt: float, dist_p: float, events: list[GameEvent]) -> None:
        p = self.player
        if mob.boss_phase == 1 and mob.hp <= mob.max_hp * 0.5:
            mob.boss_phase = 2
            mob.boss_skill_timer = 1.5
            events.append(make_event("boss_aoe", enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=5.0))
            events.append(make_event("toast", text=tr("toast.boss_phase2", name=tr(edef.name_key))))

        mob.boss_skill_timer -= dt
        if mob.boss_skill_timer > 0.0:
            return

        mob.boss_skill_timer = 4.2 if mob.boss_phase == 2 else 6.2
        if mob.enemy_id == "forest_guardian":
            # 가시 충격파 + 2페이즈 소환
            events.append(make_event("boss_aoe", enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=4.5))
            if dist_p <= 4.5:
                self._damage_player(edef.atk * 1.25, events)
            if mob.boss_phase == 2 and len(self.monsters) < 16:
                for offset_x in (-3, 3):
                    self._spawn_monster("goblin" if offset_x > 0 else "slime", int(mob.pos.x) + offset_x, int(mob.pos.z), is_raider=True)
        elif mob.enemy_id == "mountain_golem_boss":
            # 대지 강타 + 2페이즈 3방향 바위 투사체
            events.append(make_event("boss_aoe", enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=4.2))
            if dist_p <= 4.2:
                self._damage_player(edef.atk * 1.3, events)
            if mob.boss_phase == 2:
                base_ang = math.atan2(p.pos.x - mob.pos.x, p.pos.z - mob.pos.z)
                for delta in (-0.38, 0.0, 0.38):
                    a = base_ang + delta
                    self._proj_seq += 1
                    self.projectiles.append(
                        ProjectileEntity(
                            proj_id=f"b_{self._proj_seq}",
                            owner="enemy",
                            pos=Vec3(mob.pos.x, mob.pos.y + 1.4, mob.pos.z),
                            vel=Vec3(math.sin(a) * 12.0, 0.0, math.cos(a) * 12.0),
                            damage=int(edef.atk * 0.85),
                            ttl=2.0,
                            color_hex="#94A3B8",
                        )
                    )
        elif mob.enemy_id == "crystal_lord":
            # 방사형 수정 탄막 + 2페이즈 정령 소환
            base_ang = math.atan2(p.pos.x - mob.pos.x, p.pos.z - mob.pos.z)
            spread = (-0.5, -0.25, 0.0, 0.25, 0.5) if mob.boss_phase == 2 else (-0.25, 0.0, 0.25)
            for delta in spread:
                a = base_ang + delta
                self._proj_seq += 1
                self.projectiles.append(
                    ProjectileEntity(
                        proj_id=f"b_{self._proj_seq}",
                        owner="enemy",
                        pos=Vec3(mob.pos.x, mob.pos.y + 1.6, mob.pos.z),
                        vel=Vec3(math.sin(a) * 13.5, 0.0, math.cos(a) * 13.5),
                        damage=int(edef.atk * 0.9),
                        ttl=2.2,
                        color_hex="#A78BFA",
                    )
                )
            events.append(make_event("boss_aoe", enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=3.5))
            if mob.boss_phase == 2 and len(self.monsters) < 16:
                self._spawn_monster("crystal_wisp", int(mob.pos.x) + 4, int(mob.pos.z), is_raider=True)

    def _handle_dawn_flawless_bonus(self, events: list[GameEvent]) -> None:
        self.grant_xp(60, events)
        self.inventory.add_item("ration", 1)
        bonus_ore = "iron_ingot" if self.clock.day_number <= 1 else "crystal_shard"
        self.inventory.add_item(bonus_ore, 1)
        events.append(make_event("toast", text=tr("toast.flawless_raid")))

    # ---------------- Phase 4: 바이옴 랜드마크 & 보물 상자 ----------------

    def _populate_chunk_landmarks(self, added_chunks: list[tuple[int, int]], events: list[GameEvent]) -> None:
        for cx, cz in added_chunks:
            ckey = f"{cx},{cz}"
            if ckey in self.claimed_landmarks:
                continue
            wx = cx * CHUNK_SIZE + CHUNK_SIZE // 2
            wz = cz * CHUNK_SIZE + CHUNK_SIZE // 2
            if math.hypot(wx, wz) < 28.0:
                continue
            if hash2i(cx, cz, self.meta.seed + 4099) % 10 != 0:
                continue
            sy = self.world.get_surface_y(wx, wz)
            if self.world.is_water(wx, sy - 1, wz):
                continue

            self.claimed_landmarks.add(ckey)
            biome = self.world.get_biome(wx, wz)
            # 석재 기둥 4개 + 모서리 횃불 + 보물 상자
            pillar_bid = BlockId.SLATE_STONE if biome == BiomeId.ANCIENT_CRYSTAL else BlockId.COBBLESTONE
            for ox, oz in ((-2, -2), (2, -2), (-2, 2), (2, 2)):
                for dy in range(2):
                    self.world.set_block(wx + ox, sy + dy, wz + oz, pillar_bid, record_delta=True)
                self._mark_chunk_dirty_for_pos(wx + ox, wz + oz)
            torch_id = f"lt_{cx}_{cz}"
            self.structures[(wx + 2, sy + 2, wz + 2)] = StructureInstance(
                torch_id, "torch", wx + 2, sy + 2, wz + 2, max_hp=40
            )
            chest_id = f"loot_{cx}_{cz}"
            self.structures[(wx, sy, wz)] = StructureInstance(
                chest_id, "chest", wx, sy, wz, max_hp=180
            )
            slots = make_empty_chest()
            if biome == BiomeId.ANCIENT_CRYSTAL:
                loot = [("crystal_shard", 4), ("power_elixir", 1), ("ration", 2)]
            elif biome == BiomeId.ROCK_SNOW_MOUNTAIN:
                loot = [("iron_ingot", 4), ("coal", 6), ("hp_potion", 2)]
            else:
                loot = [("berry", 6), ("iron_ore", 3), ("wheat_seed", 4), ("coal", 4)]
            for idx, (iid, qty) in enumerate(loot):
                slots[idx] = ItemStack(iid, qty)
            self.chests[chest_id] = slots
            if math.hypot(wx - self.player.pos.x, wz - self.player.pos.z) <= 55.0:
                events.append(make_event("toast", text=tr("toast.landmark_found", x=wx, z=wz)))


