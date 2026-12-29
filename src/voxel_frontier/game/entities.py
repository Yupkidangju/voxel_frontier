"""플레이어·몬스터·투사체·드랍 아이템·묘비 런타임 엔티티 상태.

Spec: spec.md §10, §11, §14
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

from voxel_frontier.core.types import ItemStack, Vec3, WORLD_HEIGHT, _finite_float, _safe_int
from voxel_frontier.data.catalog import (
    CROPS,
    DEFAULT_EQUIPPED_SKILLS,
    DEFAULT_UNLOCKED_SKILLS,
)
from voxel_frontier.game.status import sanitize_status_map, serialize_status_map

VALID_CROP_IDS: frozenset[str] = frozenset(CROPS.keys())
VALID_AI_STATES: frozenset[str] = frozenset({"idle", "chase", "returning"})
VALID_MONSTER_TIERS: frozenset[str] = frozenset({"regular", "mid_boss", "rare_boss", "main_boss", "raider"})
_MAX_ID_LEN: int = 64
_MAX_COORD_ABS: float = 10_000_000.0
_MAX_SKILL_COOLDOWN: float = 600.0
_EQUIPPED_SKILL_SLOTS: int = 4


def _clean_identifier(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = "".join(ch for ch in raw.strip() if ord(ch) >= 32)
    return cleaned[:_MAX_ID_LEN]


def _sanitize_skill_cooldowns(raw: Any) -> dict[str, float]:
    out: dict[str, float] = {sid: 0.0 for sid in DEFAULT_UNLOCKED_SKILLS}
    if not isinstance(raw, dict):
        return out
    for key, val in raw.items():
        sid = _clean_identifier(key)
        if not sid:
            continue
        cd = max(0.0, min(_MAX_SKILL_COOLDOWN, _finite_float(val, 0.0)))
        out[sid] = cd
    return out


def _sanitize_id_set(raw: Any, *, max_entries: int = 256) -> set[str]:
    if not isinstance(raw, (set, frozenset, list, tuple)):
        return set()
    out: set[str] = set()
    for item in raw:
        cleaned = _clean_identifier(item)
        if cleaned:
            out.add(cleaned)
            if len(out) >= max_entries:
                break
    return out


def _sanitize_equipped_skills(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        return list(DEFAULT_EQUIPPED_SKILLS)
    out: list[str] = []
    for entry in raw[:_EQUIPPED_SKILL_SLOTS]:
        out.append(_clean_identifier(entry))
    while len(out) < _EQUIPPED_SKILL_SLOTS:
        out.append("")
    return out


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
        default_factory=lambda: {sid: 0.0 for sid in DEFAULT_UNLOCKED_SKILLS}
    )
    unlocked_skills: set[str] = field(
        default_factory=lambda: set(DEFAULT_UNLOCKED_SKILLS)
    )
    equipped_skills: list[str] = field(
        default_factory=lambda: list(DEFAULT_EQUIPPED_SKILLS)
    )
    status_effects: dict[str, dict[str, Any]] = field(default_factory=dict)

    # 채굴 진행 상태
    mining_target: tuple[int, int, int] | None = None
    mining_progress: float = 0.0
    mining_needed: float = 0.0

    # 건축 상태
    build_mode: bool = False
    build_rotation: int = 0
    active_hotbar: int = 0

    # 확장 진행 상태
    riding_vehicle_id: str | None = None
    defeated_bosses: list[str] = field(default_factory=list)
    defeated_midbosses: set[str] = field(default_factory=set)
    defeated_rare_bosses: set[str] = field(default_factory=set)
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

    def __post_init__(self) -> None:
        self.skill_cooldowns = _sanitize_skill_cooldowns(self.skill_cooldowns)
        self.unlocked_skills = _sanitize_id_set(self.unlocked_skills)
        self.equipped_skills = _sanitize_equipped_skills(self.equipped_skills)
        self.status_effects = sanitize_status_map(self.status_effects)
        self.defeated_midbosses = _sanitize_id_set(self.defeated_midbosses)
        self.defeated_rare_bosses = _sanitize_id_set(self.defeated_rare_bosses)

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

    # 영속 추적·캠프·상태이상 필드
    home_pos: Vec3 | None = None
    ai_state: str = "idle"
    tier: str = "regular"
    escort_leader_id: str | None = None
    camp_id: str | None = None
    status_effects: dict[str, dict[str, Any]] = field(default_factory=dict)

    # 일시적(비직렬화) 물리·넉백·예고·리쉬·내성 상태
    kb_vel_x: float = 0.0
    kb_vel_z: float = 0.0
    hover_offset: float = 0.0
    hop_timer: float = 0.0
    attack_windup: float = 0.0
    telegraph_timer: float = 0.0
    telegraph_radius: float = 0.0
    stuck_timer: float = 0.0
    return_regen_timer: float = 0.0
    leash_warned: bool = False
    freeze_immune_timer: float = 0.0
    stun_immune_timer: float = 0.0

    def __post_init__(self) -> None:
        if self.home_pos is None:
            self.home_pos = Vec3(self.pos.x, self.pos.y, self.pos.z)
        if not isinstance(self.ai_state, str) or self.ai_state not in VALID_AI_STATES:
            self.ai_state = "idle"
        if not isinstance(self.tier, str) or self.tier not in VALID_MONSTER_TIERS:
            self.tier = "regular"
        if self.escort_leader_id is not None:
            cleaned_leader = _clean_identifier(self.escort_leader_id)
            self.escort_leader_id = cleaned_leader or None
        if self.camp_id is not None:
            cleaned_camp = _clean_identifier(self.camp_id)
            self.camp_id = cleaned_camp or None
        self.status_effects = sanitize_status_map(self.status_effects)

    def to_dict(self) -> dict[str, Any]:
        hp_origin = self.home_pos if self.home_pos is not None else self.pos
        max_hp = max(1.0, _finite_float(self.max_hp, 30.0))
        hp = max(0.0, min(max_hp, _finite_float(self.hp, max_hp)))
        raw_phase = _safe_int(self.boss_phase, 1)
        return {
            "entity_id": _clean_identifier(self.entity_id) or "mob_0",
            "enemy_id": _clean_identifier(self.enemy_id),
            "pos": [
                round(_finite_float(self.pos.x, 0.0), 4),
                round(_finite_float(self.pos.y, 0.0), 4),
                round(_finite_float(self.pos.z, 0.0), 4),
            ],
            "home_pos": [
                round(_finite_float(hp_origin.x, 0.0), 4),
                round(_finite_float(hp_origin.y, 0.0), 4),
                round(_finite_float(hp_origin.z, 0.0), 4),
            ],
            "hp": round(hp, 2),
            "max_hp": round(max_hp, 2),
            "boss_phase": max(1, min(3, raw_phase if raw_phase is not None else 1)),
            "boss_skill_timer": round(max(0.0, min(30.0, _finite_float(self.boss_skill_timer, 4.0))), 3),
            "slow_timer": round(max(0.0, min(10.0, _finite_float(self.slow_timer, 0.0))), 3),
            "facing_x": round(max(-1.0, min(1.0, _finite_float(self.facing_x, 0.0))), 4),
            "facing_z": round(max(-1.0, min(1.0, _finite_float(self.facing_z, 1.0))), 4),
            "is_raider": bool(self.is_raider) if isinstance(self.is_raider, bool) else False,
            "ai_state": self.ai_state if self.ai_state in VALID_AI_STATES else "idle",
            "tier": self.tier if self.tier in VALID_MONSTER_TIERS else "regular",
            "escort_leader_id": self.escort_leader_id,
            "camp_id": self.camp_id,
            "status_effects": serialize_status_map(self),
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> MonsterEntity:
        if not isinstance(data, dict):
            raise ValueError("MonsterEntity 형식이 올바르지 않습니다.")
        entity_id = _clean_identifier(data.get("entity_id"))
        if not entity_id:
            raise ValueError("유효하지 않은 entity_id입니다.")
        enemy_id = _clean_identifier(data.get("enemy_id"))
        if not enemy_id:
            raise ValueError("유효하지 않은 enemy_id입니다.")
        pos = Vec3.from_list(data["pos"])
        if max(abs(pos.x), abs(pos.y), abs(pos.z)) > _MAX_COORD_ABS:
            raise ValueError("MonsterEntity pos 좌표가 허용 범위를 벗어났습니다.")
        raw_home = data.get("home_pos")
        if isinstance(raw_home, (list, tuple)) and len(raw_home) >= 3:
            home_pos = Vec3.from_list(list(raw_home), fallback=pos)
            if max(abs(home_pos.x), abs(home_pos.y), abs(home_pos.z)) > _MAX_COORD_ABS:
                home_pos = pos.copy()
        else:
            home_pos = pos.copy()
        max_hp = max(1.0, min(1_000_000.0, _finite_float(data.get("max_hp", 30.0), 30.0)))
        hp = max(0.0, min(max_hp, _finite_float(data.get("hp", max_hp), max_hp)))
        raw_phase = _safe_int(data.get("boss_phase", 1), 1)
        boss_phase = max(1, min(3, raw_phase if raw_phase is not None else 1))
        boss_skill_timer = max(0.0, min(30.0, _finite_float(data.get("boss_skill_timer", 4.0), 4.0)))
        slow_timer = max(0.0, min(10.0, _finite_float(data.get("slow_timer", 0.0), 0.0)))
        facing_x = max(-1.0, min(1.0, _finite_float(data.get("facing_x", 0.0), 0.0)))
        facing_z = max(-1.0, min(1.0, _finite_float(data.get("facing_z", 1.0), 1.0)))
        raw_raider = data.get("is_raider", False)
        is_raider = raw_raider if isinstance(raw_raider, bool) else False
        raw_ai = data.get("ai_state", "idle")
        ai_state = raw_ai if isinstance(raw_ai, str) and raw_ai in VALID_AI_STATES else "idle"
        raw_tier = data.get("tier", "regular")
        tier = raw_tier if isinstance(raw_tier, str) and raw_tier in VALID_MONSTER_TIERS else "regular"
        escort_leader = _clean_identifier(data.get("escort_leader_id")) or None
        camp_id = _clean_identifier(data.get("camp_id")) or None
        status_effects = sanitize_status_map(data.get("status_effects"))
        return MonsterEntity(
            entity_id=entity_id,
            enemy_id=enemy_id,
            pos=pos,
            hp=hp,
            max_hp=max_hp,
            slow_timer=slow_timer,
            boss_phase=boss_phase,
            boss_skill_timer=boss_skill_timer,
            is_raider=is_raider,
            facing_x=facing_x,
            facing_z=facing_z,
            home_pos=home_pos,
            ai_state=ai_state,
            tier=tier,
            escort_leader_id=escort_leader,
            camp_id=camp_id,
            status_effects=status_effects,
        )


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
        if not isinstance(raw_vid, str) or not raw_vid.strip() or len(raw_vid.strip()) > _MAX_ID_LEN:
            raise ValueError(f"유효하지 않은 vehicle_id입니다: {raw_vid!r}")
        raw_kind = data.get("kind")
        if not isinstance(raw_kind, str) or raw_kind not in ("minecart", "rowboat"):
            raise ValueError(f"유효하지 않은 탈것 종류: {raw_kind!r}")
        raw_yaw_val = data.get("yaw", 0.0)
        if isinstance(raw_yaw_val, bool):
            raw_yaw = 0.0
        else:
            try:
                raw_yaw = float(raw_yaw_val)
            except (TypeError, ValueError, OverflowError):
                raw_yaw = 0.0
        pos = Vec3.from_list(data["pos"])
        if max(abs(pos.x), abs(pos.y), abs(pos.z)) > _MAX_COORD_ABS:
            raise ValueError("VehicleEntity 좌표가 허용 범위를 벗어났습니다.")
        return VehicleEntity(
            vehicle_id=raw_vid.strip(),
            kind=raw_kind,
            pos=pos,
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
    # 상태이상·관통·치명타·포탑 연계 필드
    on_hit_status: str | None = None
    on_hit_duration: float = 0.0
    on_hit_chance: float = 0.0
    piercing: bool = False
    hit_ids: set[str] = field(default_factory=set)
    is_crit: bool = False
    bonus_damage: float = 0.0
    source_is_turret: bool = False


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
        if not isinstance(raw_sid, str) or not raw_sid.strip() or len(raw_sid.strip()) > _MAX_ID_LEN:
            raise ValueError(f"유효하지 않은 stone_id입니다: {raw_sid!r}")
        pos = Vec3.from_list(data["pos"])
        if max(abs(pos.x), abs(pos.y), abs(pos.z)) > _MAX_COORD_ABS:
            raise ValueError("GravestoneEntity 좌표가 허용 범위를 벗어났습니다.")
        raw_items = data.get("items", [])
        if not isinstance(raw_items, list):
            raw_items = []
        return GravestoneEntity(
            stone_id=raw_sid.strip(),
            pos=pos,
            items=[s for raw in raw_items[:256] if (s := ItemStack.from_dict(raw)) is not None],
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
