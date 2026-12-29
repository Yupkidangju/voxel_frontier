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
MAX_DAY_NUMBER = 1_000_000
INVENTORY_SIZE = 54
HOTBAR_SIZE = 9
CHEST_SIZE = 36
CURRENT_SCHEMA_VERSION = 4
MAX_ACTIVE_MOBS = 36
EQUIP_SLOTS: tuple[str, ...] = (
    "weapon",
    "offhand",
    "tool",
    "head",
    "body",
    "boots",
    "accessory",
)


def _finite_float(val: Any, default: float) -> float:
    if isinstance(val, bool):
        return default
    try:
        out = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    return out if math.isfinite(out) else default


def _safe_int(val: Any, default: int | None = None) -> int | None:
    """bool·비유한 float·OverflowError를 거부하며 정수로 안전 변환한다."""
    if isinstance(val, bool) or val is None:
        return default
    if isinstance(val, float) and not math.isfinite(val):
        return default
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return default


class GameMode(str, Enum):
    TITLE = "title"
    WORLD_SELECT = "world_select"
    PLAYING = "playing"
    PAUSED = "paused"
    INVENTORY = "inventory"
    STORAGE = "storage"
    WAYPOINT = "waypoint"
    SHOP = "shop"
    PORTAL = "portal"
    INN = "inn"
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
    # v0.8.0 Phase 1 채집 광석·목재·약초 (21..39)
    TIN_ORE = 21
    SILVER_ORE = 22
    FROST_IRON_ORE = 23
    OBSIDIAN_ORE = 24
    AMBER_ORE = 25
    ANCIENT_GOLD_ORE = 26
    RUNE_STONE_ORE = 27
    AETHER_ORE = 28
    PINE_LOG = 29
    FROST_LOG = 30
    CRYSTAL_LOG = 31
    HERB_SUNLEAF = 32
    HERB_BRIAR = 33
    HERB_MOONSHROOM = 34
    HERB_FROSTMINT = 35
    HERB_SULFURMOSS = 36
    HERB_CRYSTALLOTUS = 37
    HERB_STARFLOWER = 38
    HERB_BLOODTHORN = 39


class StatusEffectId(str, Enum):
    """공용 상태이상·버프 식별자 9종 (v0.8.0)."""

    def __str__(self) -> str:
        return self.value

    BLEED = "bleed"
    BURN = "burn"
    CHILL = "chill"
    FREEZE = "freeze"
    POISON = "poison"
    STUN = "stun"
    SHIELD = "shield"
    HASTE = "haste"
    ARMOR_BREAK = "armor_break"


_VALID_STATUS_EFFECT_IDS: frozenset[str] = frozenset(m.value for m in StatusEffectId)


@dataclass(slots=True)
class StatusEffectInstance:
    """엔티티에 활성화된 단일 상태이상·버프 런타임 인스턴스."""

    effect_id: str
    remaining: float
    stacks: int = 1
    power: float = 0.0
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        rem = max(0.0, min(3600.0, _finite_float(self.remaining, 0.0)))
        pwr = max(0.0, min(10_000.0, _finite_float(self.power, 0.0)))
        st = _safe_int(self.stacks, 1)
        return {
            "effect_id": str(self.effect_id),
            "remaining": round(rem, 4),
            "stacks": max(1, min(99, st if st is not None else 1)),
            "power": round(pwr, 4),
            "source": str(self.source)[:64] if isinstance(self.source, str) else "",
        }

    @staticmethod
    def from_dict(data: dict[str, Any] | None) -> StatusEffectInstance | None:
        if not isinstance(data, dict):
            return None
        raw_id = data.get("effect_id")
        if not isinstance(raw_id, str) or raw_id not in _VALID_STATUS_EFFECT_IDS:
            return None
        raw_rem = data.get("remaining")
        if isinstance(raw_rem, bool) or not isinstance(raw_rem, (int, float)):
            return None
        try:
            rem = float(raw_rem)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(rem) or rem <= 0.0:
            return None
        rem = min(3600.0, rem)
        st = _safe_int(data.get("stacks", 1))
        if st is None or st <= 0:
            return None
        st = min(99, st)
        raw_power = data.get("power", 0.0)
        if isinstance(raw_power, bool) or not isinstance(raw_power, (int, float)):
            return None
        try:
            pwr = float(raw_power)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(pwr) or pwr < 0.0:
            return None
        pwr = min(10_000.0, pwr)
        raw_src = data.get("source", "")
        src = raw_src[:64] if isinstance(raw_src, str) else ""
        return StatusEffectInstance(
            effect_id=raw_id,
            remaining=rem,
            stacks=st,
            power=pwr,
            source=src,
        )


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
        raw_id = data.get("item_id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            return None
        qty = _safe_int(data.get("quantity"))
        if qty is None or qty <= 0:
            return None
        return ItemStack(item_id=raw_id, quantity=qty)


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
            "cooldown": round(max(0.0, _finite_float(self.cooldown, 0.0)), 4),
            "activated": self.activated,
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> StructureInstance:
        if not isinstance(data, dict):
            raise ValueError("StructureInstance 형식이 올바르지 않습니다.")
        raw_max_hp = _safe_int(data.get("max_hp", 100))
        if raw_max_hp is None:
            raise ValueError("StructureInstance max_hp 형식이 올바르지 않습니다.")
        max_hp = max(1, raw_max_hp)
        raw_hp = _safe_int(data["hp"]) if "hp" in data else max_hp
        if raw_hp is None:
            raise ValueError("StructureInstance hp 형식이 올바르지 않습니다.")
        hp = max(0, min(max_hp, raw_hp))
        sx = _safe_int(data["x"])
        sy = _safe_int(data["y"])
        sz = _safe_int(data["z"])
        rot = _safe_int(data.get("rotation", 0))
        if sx is None or sy is None or sz is None or rot is None:
            raise ValueError("StructureInstance 좌표/회전 형식이 올바르지 않습니다.")
        return StructureInstance(
            struct_id=str(data["struct_id"]),
            structure_type=str(data["structure_type"]),
            x=sx,
            y=sy,
            z=sz,
            rotation=rot % 4,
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
    skill_4_pressed: bool = False  # X: 4th equipped skill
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
        tod = _finite_float(self.time_of_day, 0.0) % 1.0
        if not math.isfinite(tod) or tod >= 1.0 or tod < 0.0:
            tod = 0.0
        play_s = max(0.0, _finite_float(self.play_seconds, 0.0))
        return {
            "schema_version": self.schema_version,
            "slot_id": self.slot_id,
            "world_name": self.world_name,
            "seed": self.seed,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "day_number": self.day_number,
            "time_of_day": min(0.999999, round(tod, 6)),
            "play_seconds": round(play_s, 2),
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> WorldMeta:
        if not isinstance(data, dict):
            raise ValueError("WorldMeta 형식이 올바르지 않습니다.")
        schema_version = _safe_int(data.get("schema_version", 1))
        seed = _safe_int(data["seed"])
        day_number = _safe_int(data.get("day_number", 1))
        if schema_version is None or seed is None or day_number is None:
            raise ValueError("WorldMeta 정수 필드가 올바르지 않습니다.")
        tod = _finite_float(data.get("time_of_day", 0.15), 0.15) % 1.0
        if not math.isfinite(tod) or tod >= 1.0 or tod < 0.0:
            tod = 0.0
        play_s = max(0.0, _finite_float(data.get("play_seconds", 0.0), 0.0))
        return WorldMeta(
            schema_version=schema_version,
            slot_id=str(data["slot_id"]),
            world_name=str(data["world_name"]),
            seed=seed,
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
            day_number=max(1, min(MAX_DAY_NUMBER, day_number)),
            time_of_day=tod,
            play_seconds=play_s,
        )


@dataclass(slots=True)
class RaycastHit:
    block_pos: tuple[int, int, int]
    place_pos: tuple[int, int, int]
    normal: tuple[int, int, int]
    distance: float


@dataclass(slots=True)
class PhysicsCue:
    """헤드리스 시뮬레이션에서 렌더/카메라/오디오로 전달하는 일시적 물리 연출 단서."""

    kind: str  # "land"|"jump"|"footstep"|"water_splash"|"water_wake"|"proj_impact"|"drop_bounce"|"rail_spark"|"mining_chip"|"telegraph"
    pos: Vec3
    normal: Vec3 = field(default_factory=lambda: Vec3(0.0, 1.0, 0.0))
    vel: Vec3 = field(default_factory=lambda: Vec3(0.0, 0.0, 0.0))
    intensity: float = 1.0
    material: str = "stone"
    color_hex: str = "#CBD5E1"
    radius: float = 0.0


@dataclass(frozen=True, slots=True)
class SurfaceMaterial:
    """블록 표면의 마찰·반발·저항·기본 파티클 색상을 정의하는 불변 물리 재질."""

    name: str
    friction: float       # 0.55 (snow) .. 1.0 (stone)
    restitution: float    # bounce factor 0.20 .. 0.50
    drag: float           # extra surface damping
    color_hex: str        # default dust/chip tint
