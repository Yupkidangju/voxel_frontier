"""플레이어·몬스터·투사체·드랍 아이템·묘비 런타임 엔티티 상태.

Spec: spec.md §10, §11, §14
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

from voxel_frontier.core.types import ItemStack, Vec3, WORLD_HEIGHT, _finite_float, _safe_int

VALID_CROP_IDS: frozenset[str] = frozenset({"wheat"})


def xp_to_next_level(level: int) -> int:
    """spec.md §13 확정 레벨업 경험치 수식."""
    return 80 + (level - 1) * 45 + (level - 1) ** 2 * 10


@dataclass(slots=True)
class PlayerState:
    pos: Vec3
    vel: Vec3 = field(default_factory=lambda: Vec3(0.0, 0.0, 0.0))
    facing_x: float = 0.0
    facing_z: float = 1.0
    on_ground: bool = False
    coyote_timer: float = 0.0
    in_water: bool = False

    hp: float = 100.0
    max_hp: float = 100.0
    stamina: float = 100.0
    max_stamina: float = 100.0
    hunger: float = 100.0
    max_hunger: float = 100.0
    level: int = 1
    xp: int = 0
    base_attack: int = 8
    base_defense: int = 0

    # 전투/액션 타이머
    combo_step: int = 0          # 0, 1, 2
    combo_timer: float = 0.0
    attack_cooldown: float = 0.0
    dash_timer: float = 0.0
    dash_cooldown: float = 0.0
    dash_inv_timer: float = 0.0
    dash_dir_x: float = 0.0
    dash_dir_z: float = 1.0
    hit_inv_timer: float = 0.0
    out_of_combat_timer: float = 5.0
    buff_attack_mult: float = 1.0
    buff_speed_mult: float = 1.0
    buff_attack_timer: float = 0.0
    buff_speed_timer: float = 0.0
    skill_cooldowns: dict[str, float] = field(
        default_factory=lambda: {"whirlwind": 0.0, "ground_slam": 0.0, "vital_surge": 0.0}
    )

    # 채굴 진행 상태
    mining_target: tuple[int, int, int] | None = None
    mining_progress: float = 0.0
    mining_needed: float = 0.0

    # 건축 상태
    build_mode: bool = False
    build_rotation: int = 0
    active_hotbar: int = 0

    # Phase 2~4 확장 상태
    riding_vehicle_id: str | None = None
    defeated_bosses: list[str] = field(default_factory=list)
    gear_upgrades: dict[str, int] = field(
        default_factory=lambda: {"weapon": 0, "tool": 0, "armor": 0}
    )
    completed_milestones: list[str] = field(default_factory=list)
    discovered_landmarks: list[str] = field(default_factory=list)
    wood_gathered: int = 0
    metal_smelted: int = 0
    crops_harvested: int = 0
    fish_caught: int = 0
    raids_survived: int = 0
    gold: int = 50
    discovered_settlements: list[str] = field(default_factory=list)

    # 부활 기준점
    respawn_anchor: Vec3 = field(default_factory=lambda: Vec3(0.5, 18.0, 0.5))

    # 일시적(비직렬화) 물리·운동학 상태
    impulse_x: float = 0.0
    impulse_z: float = 0.0
    jump_buffer_timer: float = 0.0
    was_on_ground: bool = True
    air_time: float = 0.0
    last_land_speed: float = 0.0
    land_impact: float = 0.0
    swim_submersion: float = 0.0
    step_distance: float = 0.0

    @property
    def buff_timer(self) -> float:
        """공격·이동 버프 타이머 중 더 긴 잔여 시간을 반환한다(기존 코드 호환)."""
        return max(self.buff_attack_timer, self.buff_speed_timer)

    @buff_timer.setter
    def buff_timer(self, value: float) -> None:
        """기존 통합 buff_timer 대입 호출을 분리 타이머에 안전하게 반영한다."""
        if isinstance(value, bool):
            raw = 0.0
        else:
            try:
                raw = float(value)
            except (TypeError, ValueError, OverflowError):
                raw = 0.0
        v = max(0.0, raw) if math.isfinite(raw) else 0.0
        cur = max(self.buff_attack_timer, self.buff_speed_timer)
        if v == 0.0:
            self.buff_attack_timer = 0.0
            self.buff_speed_timer = 0.0
        elif v < cur:
            delta = cur - v
            self.buff_attack_timer = max(0.0, self.buff_attack_timer - delta)
            self.buff_speed_timer = max(0.0, self.buff_speed_timer - delta)
        else:
            has_atk = self.buff_attack_mult > 1.0
            has_spd = self.buff_speed_mult > 1.0
            if has_atk:
                self.buff_attack_timer = v
            if has_spd:
                self.buff_speed_timer = v
            if not has_atk and not has_spd:
                self.buff_attack_timer = v
                self.buff_speed_timer = v


@dataclass(slots=True)
class MonsterEntity:
    entity_id: str
    enemy_id: str
    pos: Vec3
    vel: Vec3 = field(default_factory=lambda: Vec3(0.0, 0.0, 0.0))
    hp: float = 30.0
    max_hp: float = 30.0
    attack_cooldown: float = 0.5
    hurt_flash: float = 0.0
    slow_timer: float = 0.0
    boss_phase: int = 1
    boss_skill_timer: float = 4.0
    ai_timer: float = 0.0
    wander_x: float = 0.0
    wander_z: float = 0.0
    is_raider: bool = False
    facing_x: float = 0.0
    facing_z: float = 1.0

    # 일시적(비직렬화) 물리·넉백·예고 상태
    kb_vel_x: float = 0.0
    kb_vel_z: float = 0.0
    hover_offset: float = 0.0
    hop_timer: float = 0.0
    attack_windup: float = 0.0
    telegraph_timer: float = 0.0
    telegraph_radius: float = 0.0


@dataclass(slots=True)
class CropState:
    crop_id: str
    x: int
    y: int
    z: int
    growth: float = 0.0
    stage: int = 0
    # 일시적(비직렬화) 수분 판정 캐시 (매 프레임 243블록 재스캔 방지)
    hydrated: bool = False
    hydration_timer: float = 0.0
    hydration_world_ver: int = -1

    def to_dict(self) -> dict[str, Any]:
        return {
            "crop_id": self.crop_id,
            "x": self.x,
            "y": self.y,
            "z": self.z,
            "growth": round(max(0.0, min(100.0, _finite_float(self.growth, 0.0))), 2),
            "stage": self.stage,
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> CropState:
        if not isinstance(data, dict):
            raise ValueError("CropState 형식이 올바르지 않습니다.")
        cx = _safe_int(data.get("x"))
        cy = _safe_int(data.get("y"))
        cz = _safe_int(data.get("z"))
        if cx is None or cy is None or cz is None or max(abs(cx), abs(cz)) > 10_000_000:
            raise ValueError("CropState 좌표 형식이 올바르지 않습니다.")
        if cy < 0 or cy >= WORLD_HEIGHT:
            raise ValueError(f"CropState y 좌표가 월드 범위를 벗어났습니다: {cy}")
        raw_cid = data.get("crop_id", "wheat")
        if not isinstance(raw_cid, str) or raw_cid not in VALID_CROP_IDS:
            raise ValueError(f"유효하지 않은 crop_id입니다: {raw_cid!r}")
        raw_g_val = data.get("growth", 0.0)
        if isinstance(raw_g_val, bool):
            raw_g = 0.0
        else:
            try:
                raw_g = float(raw_g_val)
            except (TypeError, ValueError, OverflowError):
                raw_g = 0.0
        g = max(0.0, min(100.0, raw_g if math.isfinite(raw_g) else 0.0))
        derived_stage = 3 if g >= 100.0 else min(3, int(g // 33.4))
        return CropState(
            crop_id=raw_cid,
            x=cx,
            y=cy,
            z=cz,
            growth=g,
            stage=derived_stage,
        )


@dataclass(slots=True)
class FishingState:
    active: bool = False
    phase: str = "idle"       # idle | waiting | bite
    bobber_pos: Vec3 | None = None
    wait_timer: float = 0.0
    bite_timer: float = 0.0
    # 일시적(비직렬화) 투척 포물선·찌 스프링 상태
    cast_origin: Vec3 | None = None
    cast_target: Vec3 | None = None
    cast_progress: float = 1.0
    bobber_dip: float = 0.0
    bobber_vel_y: float = 0.0
    line_tension: float = 0.0

    def reset(self) -> None:
        """낚시 상태와 일시적 투척·찌 물리 상태를 초기화한다."""
        self.active = False
        self.phase = "idle"
        self.bobber_pos = None
        self.wait_timer = 0.0
        self.bite_timer = 0.0
        self.cast_origin = None
        self.cast_target = None
        self.cast_progress = 1.0
        self.bobber_dip = 0.0
        self.bobber_vel_y = 0.0
        self.line_tension = 0.0


@dataclass(slots=True)
class VehicleEntity:
    vehicle_id: str
    kind: str                 # "minecart" | "rowboat"
    pos: Vec3
    yaw: float = 0.0
    # 일시적(비직렬화) 탈것 관성·기울기·부력 상태
    vel_x: float = 0.0
    vel_z: float = 0.0
    pitch_deg: float = 0.0
    roll_deg: float = 0.0
    bob_offset: float = 0.0
    speed: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "vehicle_id": self.vehicle_id,
            "kind": self.kind,
            "pos": [
                round(_finite_float(self.pos.x, 0.0), 4),
                round(_finite_float(self.pos.y, 0.0), 4),
                round(_finite_float(self.pos.z, 0.0), 4),
            ],
            "yaw": round(_finite_float(self.yaw, 0.0), 2),
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> VehicleEntity:
        if not isinstance(data, dict):
            raise ValueError("VehicleEntity 형식이 올바르지 않습니다.")
        raw_vid = data.get("vehicle_id")
        if not isinstance(raw_vid, str) or not raw_vid.strip():
            raise ValueError(f"유효하지 않은 vehicle_id입니다: {raw_vid!r}")
        kind = str(data["kind"])
        if kind not in ("minecart", "rowboat"):
            raise ValueError(f"유효하지 않은 탈것 종류: {kind!r}")
        raw_yaw_val = data.get("yaw", 0.0)
        if isinstance(raw_yaw_val, bool):
            raw_yaw = 0.0
        else:
            try:
                raw_yaw = float(raw_yaw_val)
            except (TypeError, ValueError, OverflowError):
                raw_yaw = 0.0
        return VehicleEntity(
            vehicle_id=raw_vid.strip(),
            kind=kind,
            pos=Vec3.from_list(data["pos"]),
            yaw=raw_yaw if math.isfinite(raw_yaw) else 0.0,
        )


@dataclass(slots=True)
class ProjectileEntity:
    proj_id: str
    owner: str            # "player" | "enemy" | "turret"
    pos: Vec3
    vel: Vec3
    damage: int
    ttl: float
    splash_radius: float = 0.0
    color_hex: str = "#FDE047"
    raw_damage: float | None = None
    apply_defense: bool = False
    # 일시적(비직렬화) 탄도학 상태
    prev_pos: Vec3 | None = None
    gravity: float = 0.0
    drag: float = 0.0
    age: float = 0.0
    kind: str = "bolt"


@dataclass(slots=True)
class DropEntity:
    drop_id: str
    item_id: str
    quantity: int
    pos: Vec3
    bob_phase: float = 0.0
    ttl: float = 180.0
    # 일시적(비직렬화) 드랍 물리 상태
    vel: Vec3 = field(default_factory=lambda: Vec3(0.0, 0.0, 0.0))
    on_ground: bool = False
    in_water: bool = False
    bounce_count: int = 0


@dataclass(slots=True)
class GravestoneEntity:
    stone_id: str
    pos: Vec3
    items: list[ItemStack] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "stone_id": self.stone_id,
            "pos": [
                round(_finite_float(self.pos.x, 0.0), 4),
                round(_finite_float(self.pos.y, 0.0), 4),
                round(_finite_float(self.pos.z, 0.0), 4),
            ],
            "items": [it.to_dict() for it in self.items],
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> GravestoneEntity:
        if not isinstance(data, dict):
            raise ValueError("GravestoneEntity 형식이 올바르지 않습니다.")
        raw_sid = data.get("stone_id")
        if not isinstance(raw_sid, str) or not raw_sid.strip():
            raise ValueError(f"유효하지 않은 stone_id입니다: {raw_sid!r}")
        return GravestoneEntity(
            stone_id=raw_sid.strip(),
            pos=Vec3.from_list(data["pos"]),
            items=[s for raw in data.get("items", []) if (s := ItemStack.from_dict(raw)) is not None],
        )


@dataclass(slots=True)
class NpcEntity:
    npc_id: str
    settlement_id: str
    role: str                 # "shopkeeper" | "innkeeper" | "portal_keeper" | "villager" | "guard"
    name_key: str             # ko.json label.npc_* key
    pos: Vec3
    yaw: float = 0.0
    facility_kind: str = ""   # "shop" | "inn" | "portal" | ""
