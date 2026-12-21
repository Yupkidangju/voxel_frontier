"""플레이어·몬스터·투사체·드랍 아이템·묘비 런타임 엔티티 상태.

Spec: spec.md §10, §11, §14
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from voxel_frontier.core.types import ItemStack, Vec3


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
    buff_timer: float = 0.0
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

    # 부활 기준점
    respawn_anchor: Vec3 = field(default_factory=lambda: Vec3(0.5, 18.0, 0.5))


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


@dataclass(slots=True)
class CropState:
    crop_id: str
    x: int
    y: int
    z: int
    growth: float = 0.0
    stage: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "crop_id": self.crop_id,
            "x": self.x,
            "y": self.y,
            "z": self.z,
            "growth": round(self.growth, 2),
            "stage": self.stage,
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> CropState:
        import math
        raw_g = float(data.get("growth", 0.0))
        g = max(0.0, min(100.0, raw_g if math.isfinite(raw_g) else 0.0))
        raw_stage = int(data.get("stage", min(3, int(g // 33.4))))
        return CropState(
            crop_id=str(data.get("crop_id", "wheat")),
            x=int(data["x"]),
            y=int(data["y"]),
            z=int(data["z"]),
            growth=g,
            stage=max(0, min(3, raw_stage)),
        )


@dataclass(slots=True)
class FishingState:
    active: bool = False
    phase: str = "idle"       # idle | waiting | bite
    bobber_pos: Vec3 | None = None
    wait_timer: float = 0.0
    bite_timer: float = 0.0


@dataclass(slots=True)
class VehicleEntity:
    vehicle_id: str
    kind: str                 # "minecart" | "rowboat"
    pos: Vec3
    yaw: float = 0.0
    vel_x: float = 0.0
    vel_z: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "vehicle_id": self.vehicle_id,
            "kind": self.kind,
            "pos": self.pos.to_list(),
            "yaw": round(self.yaw, 2),
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> VehicleEntity:
        import math
        kind = str(data["kind"])
        if kind not in ("minecart", "rowboat"):
            raise ValueError(f"유효하지 않은 탈것 종류: {kind!r}")
        raw_yaw = float(data.get("yaw", 0.0))
        return VehicleEntity(
            vehicle_id=str(data["vehicle_id"]),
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


@dataclass(slots=True)
class DropEntity:
    drop_id: str
    item_id: str
    quantity: int
    pos: Vec3
    bob_phase: float = 0.0
    ttl: float = 180.0


@dataclass(slots=True)
class GravestoneEntity:
    stone_id: str
    pos: Vec3
    items: list[ItemStack] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "stone_id": self.stone_id,
            "pos": self.pos.to_list(),
            "items": [it.to_dict() for it in self.items],
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> GravestoneEntity:
        return GravestoneEntity(
            stone_id=str(data["stone_id"]),
            pos=Vec3.from_list(data["pos"]),
            items=[s for raw in data.get("items", []) if (s := ItemStack.from_dict(raw)) is not None],
        )
