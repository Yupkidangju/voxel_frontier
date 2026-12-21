"""전체 모듈이 공유하는 경계 타입 및 열거형 계약.

Spec: spec.md §11 경계 타입 및 계약
Invariant: 본 모듈은 ursina / panda3d 를 import 하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, IntEnum
import math
from typing import Any


# 월드 상수 (단일 진실 원천)
CHUNK_SIZE = 16
WORLD_HEIGHT = 48
SEA_LEVEL = 14
LOAD_RADIUS = 3
UNLOAD_RADIUS = 4
DAY_CYCLE_SECONDS = 360.0
INVENTORY_SIZE = 27
HOTBAR_SIZE = 9
CHEST_SIZE = 18


def _finite_float(val: Any, default: float) -> float:
    try:
        out = float(val)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


class GameMode(str, Enum):
    TITLE = "title"
    WORLD_SELECT = "world_select"
    PLAYING = "playing"
    PAUSED = "paused"
    INVENTORY = "inventory"
    STORAGE = "storage"
    WAYPOINT = "waypoint"
    DEAD = "dead"


class DayPhase(str, Enum):
    DAY = "day"
    DUSK = "dusk"
    NIGHT = "night"
    DAWN = "dawn"


class BiomeId(str, Enum):
    MEADOW_RIVER = "meadow_river"
    FOREST = "forest"
    ROCK_SNOW_MOUNTAIN = "rock_snow_mountain"
    ANCIENT_CRYSTAL = "ancient_crystal"


class BlockId(IntEnum):
    AIR = 0
    GRASS = 1
    DIRT = 2
    STONE = 3
    SAND = 4
    WATER = 5
    SNOW = 6
    WOOD_LOG = 7
    LEAVES = 8
    PLANKS = 9
    COBBLESTONE = 10
    COAL_ORE = 11
    COPPER_ORE = 12
    IRON_ORE = 13
    CRYSTAL_ORE = 14
    CRYSTAL_BLOCK = 15
    SLATE_STONE = 16
    FLOWER_PATCH = 17
    BERRY_BUSH = 18
    FARMLAND = 19
    BRIDGE_PLANK = 20


@dataclass(slots=True)
class Vec3:
    x: float
    y: float
    z: float

    def copy(self) -> Vec3:
        return Vec3(self.x, self.y, self.z)

    def to_list(self) -> list[float]:
        return [round(self.x, 4), round(self.y, 4), round(self.z, 4)]

    @staticmethod
    def from_list(vals: list[float], fallback: Vec3 | None = None) -> Vec3:
        if not isinstance(vals, (list, tuple)) or len(vals) < 3:
            if fallback is not None:
                return fallback.copy()
            raise ValueError("Vec3 좌표 리스트 형식이 올바르지 않습니다.")
        fx = _finite_float(vals[0], fallback.x if fallback else float("nan"))
        fy = _finite_float(vals[1], fallback.y if fallback else float("nan"))
        fz = _finite_float(vals[2], fallback.z if fallback else float("nan"))
        if not (math.isfinite(fx) and math.isfinite(fy) and math.isfinite(fz)):
            if fallback is not None:
                return fallback.copy()
            raise ValueError("Vec3 좌표에 비유한(NaN/Inf) 값이 포함되었습니다.")
        return Vec3(fx, fy, fz)


@dataclass(slots=True)
class ItemStack:
    item_id: str
    quantity: int

    def to_dict(self) -> dict[str, Any]:
        return {"item_id": self.item_id, "quantity": self.quantity}

    @staticmethod
    def from_dict(data: dict[str, Any] | None) -> ItemStack | None:
        if not data or not isinstance(data, dict):
            return None
        try:
            item_id = str(data["item_id"])
            qty = int(data["quantity"])
        except (KeyError, TypeError, ValueError):
            return None
        if not item_id or qty <= 0:
            return None
        return ItemStack(item_id=item_id, quantity=qty)


@dataclass(slots=True)
class StructureInstance:
    struct_id: str
    structure_type: str
    x: int
    y: int
    z: int
    rotation: int = 0
    is_open: bool = False
    hp: int = 100
    max_hp: int = 100
    cooldown: float = 0.0
    activated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "struct_id": self.struct_id,
            "structure_type": self.structure_type,
            "x": self.x,
            "y": self.y,
            "z": self.z,
            "rotation": self.rotation,
            "is_open": self.is_open,
            "hp": self.hp,
            "max_hp": self.max_hp,
            "cooldown": round(self.cooldown, 4),
            "activated": self.activated,
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> StructureInstance:
        if not isinstance(data, dict):
            raise ValueError("StructureInstance 형식이 올바르지 않습니다.")
        max_hp = max(1, int(data.get("max_hp", 100)))
        hp = max(0, min(max_hp, int(data.get("hp", max_hp))))
        return StructureInstance(
            struct_id=str(data["struct_id"]),
            structure_type=str(data["structure_type"]),
            x=int(data["x"]),
            y=int(data["y"]),
            z=int(data["z"]),
            rotation=int(data.get("rotation", 0)) % 4,
            is_open=bool(data.get("is_open", False)),
            hp=hp,
            max_hp=max_hp,
            cooldown=max(0.0, _finite_float(data.get("cooldown", 0.0), 0.0)),
            activated=bool(data.get("activated", False)),
        )


@dataclass(slots=True)
class ActionResult:
    ok: bool
    reason: str = ""
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class InputState:
    """매 프레임 시뮬레이션에 전달되는 입력 스냅샷."""

    move_forward: float = 0.0   # 카메라 기준 [-1, 1]
    move_right: float = 0.0     # 카메라 기준 [-1, 1]
    camera_yaw_deg: float = 45.0
    jump_pressed: bool = False
    jump_held: bool = False
    dash_pressed: bool = False
    primary_pressed: bool = False
    primary_held: bool = False
    secondary_pressed: bool = False
    interact_pressed: bool = False
    skill_1_pressed: bool = False  # R: whirlwind
    skill_2_pressed: bool = False  # V: ground_slam
    skill_3_pressed: bool = False  # C: vital_surge
    build_toggle_pressed: bool = False
    rotate_build_pressed: bool = False
    aim_dir_x: float = 0.0
    aim_dir_z: float = 1.0
    target_block: tuple[int, int, int] | None = None
    place_block: tuple[int, int, int] | None = None


@dataclass(slots=True)
class WorldMeta:
    schema_version: int
    slot_id: str
    world_name: str
    seed: int
    created_at: str
    updated_at: str
    day_number: int = 1
    time_of_day: float = 0.15
    play_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "slot_id": self.slot_id,
            "world_name": self.world_name,
            "seed": self.seed,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "day_number": self.day_number,
            "time_of_day": round(self.time_of_day, 5),
            "play_seconds": round(self.play_seconds, 2),
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> WorldMeta:
        if not isinstance(data, dict):
            raise ValueError("WorldMeta 형식이 올바르지 않습니다.")
        tod = _finite_float(data.get("time_of_day", 0.15), 0.15) % 1.0
        play_s = max(0.0, _finite_float(data.get("play_seconds", 0.0), 0.0))
        return WorldMeta(
            schema_version=int(data.get("schema_version", 1)),
            slot_id=str(data["slot_id"]),
            world_name=str(data["world_name"]),
            seed=int(data["seed"]),
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
            day_number=max(1, int(data.get("day_number", 1))),
            time_of_day=tod,
            play_seconds=play_s,
        )


@dataclass(slots=True)
class RaycastHit:
    block_pos: tuple[int, int, int]
    place_pos: tuple[int, int, int]
    normal: tuple[int, int, int]
    distance: float
