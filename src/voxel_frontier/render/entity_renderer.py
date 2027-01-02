"""다관절 복셀 캐릭터·몬스터·보스·탈것·투사체·접지 그림자·물리 VFX 렌더러.

Spec: designs.md §5 타격 피드백·모션, PROJECT.md §3 F13-F14, §5.7
"""

from __future__ import annotations

import math
import random
from typing import Any, Sequence

from ursina import Entity, Text, Vec3 as UVec3, color, destroy

from voxel_frontier.core.events import EventKind, GameEvent
from voxel_frontier.core.types import BlockId, PhysicsCue
from voxel_frontier.data.catalog import BLOCKS, ENEMIES, ITEMS, STRUCTURES, tr
from voxel_frontier.game.entities import MonsterEntity
from voxel_frontier.game.simulation import STATION_RADIUS, SimulationEngine
from voxel_frontier.render import vfx
from voxel_frontier.render.atlas import build_radial_shadow_image
from voxel_frontier.render.mesh_builders import (
    _apply_texture_safe,
    _attach_mob_hp_bar,
    _attach_npc_nameplate,
    build_contact_shadow_entity,
    build_drop_model,
    build_hero_arms,
    build_monster_model,
    build_npc_model,
    build_projectile_model,
    build_ring_mesh,
    build_vehicle_model,
    pil_to_texture,
    resolve_hero_texture_128,
)
from voxel_frontier.render.shaders import (
    apply_additive_blend,
    apply_alpha_transparency,
    apply_depth_write,
)


MAX_PARTICLES = 120
MAX_FLOAT_TEXTS = 24
_DEFAULT_WEAPON_HEX = "#E2E8F0"
_DEFAULT_ARMOR_HEX = "#2563EB"
_FISHING_SEGMENTS = 6
_WORLD_BOUND = 1e6
_NPC_RENDER_RADIUS = 64.0
_NPC_NAMEPLATE_RADIUS = 16.0
_NPC_TURN_RADIUS = 5.0
_VALID_NPC_ROLES = frozenset({"shopkeeper", "innkeeper", "portal_keeper", "guard", "villager"})

# Strict tint priority after hurt_flash (freeze > chill/slow_timer > burn > poison > bleed > stun > armor_break > haste > shield)
_STATUS_TINT_PRIORITY: tuple[tuple[str, tuple[int, int, int], float], ...] = (
    ("freeze", (160, 245, 255), 0.72),
    ("chill", (56, 189, 248), 0.60),
    ("burn", (249, 115, 22), 0.58),
    ("poison", (34, 197, 94), 0.55),
    ("bleed", (220, 38, 38), 0.52),
    ("stun", (250, 204, 21), 0.52),
    ("armor_break", (251, 113, 133), 0.52),
    ("haste", (251, 191, 36), 0.42),
    ("shield", (167, 139, 250), 0.46),
)
_STATUS_PARTICLE_HEADROOM = 12


def _set_depth_offset_safe(ent: Any, offset: int) -> None:
    """Safely invoke Panda3D setDepthOffset if available (FakeEntity-compatible)."""
    fn = getattr(ent, "setDepthOffset", None)
    if callable(fn):
        try:
            fn(int(offset))
        except Exception:  # noqa: BLE001
            pass


def _extract_active_status_ids(mob: Any) -> set[str]:
    """Safely collect active (>0 remaining) status_effects keys from a mob."""
    raw = getattr(mob, "status_effects", None)
    if not isinstance(raw, dict):
        return set()
    active: set[str] = set()
    for key, entry in raw.items():
        if not isinstance(key, str) or not key or not isinstance(entry, dict):
            continue
        rem = _finite_opt(entry.get("remaining"))
        if rem is not None and rem > 0.0:
            active.add(key)
    return active


# 기존 테스트 호환용 별칭
_Particle = vfx.Particle


def _hex_to_rgb255(hex_col: str) -> tuple[int, int, int]:
    if not isinstance(hex_col, str):
        return (248, 250, 252)
    h = hex_col.lstrip("#")
    if len(h) != 6:
        return (248, 250, 252)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return (248, 250, 252)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r = max(0, min(255, int(rgb[0])))
    g = max(0, min(255, int(rgb[1])))
    b = max(0, min(255, int(rgb[2])))
    return f"#{r:02X}{g:02X}{b:02X}"


def _clamp_byte(val: Any) -> int:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return 0
    try:
        fv = float(val)
    except (TypeError, ValueError, OverflowError):
        return 0
    if not math.isfinite(fv):
        return 0
    return int(max(0, min(255, round(fv))))


def _safe_float(val: Any, fallback: float, lo: float = -1e6, hi: float = 1e6) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return fallback
    try:
        v = float(val)
    except (TypeError, ValueError, OverflowError):
        return fallback
    if not math.isfinite(v):
        return fallback
    return max(lo, min(hi, v))


def _safe_int(val: Any, fallback: int, lo: int = -1_000_000, hi: int = 1_000_000) -> int:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return fallback
    if isinstance(val, float) and not math.isfinite(val):
        return fallback
    try:
        iv = int(val)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return max(lo, min(hi, iv))


def _finite_opt(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        v = float(val)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def _finite_or(val: Any, fallback: float = 0.0) -> float:
    v = _finite_opt(val)
    return v if v is not None else fallback


def _world_coord_opt(val: Any) -> float | None:
    v = _finite_opt(val)
    if v is None or abs(v) > _WORLD_BOUND:
        return None
    return v


def _world_coord_or(val: Any, fallback: float = 0.0) -> float:
    v = _world_coord_opt(val)
    return v if v is not None else fallback


def _safe_angle_deg(val: Any, fallback: float = 0.0) -> float:
    """float32 안전 경계(|v| <= _WORLD_BOUND) 내 각도를 [-360, 360] 범위로 살균한다."""
    v = _world_coord_opt(val)
    if v is None:
        v = _world_coord_opt(fallback)
        if v is None:
            return 0.0
    if abs(v) > 360.0:
        v = math.fmod(v, 360.0)
    return v


def _safe_dt(dt: Any) -> float:
    v = _finite_opt(dt)
    if v is None:
        return 0.0
    return max(0.0, min(1e6, v))


def _safe_time(val: Any) -> float:
    v = _finite_opt(val)
    if v is None:
        return 0.0
    # 2.5·3.0·8.0·10.0·12.0·14.0 계수가 4π(2τ) 주기에 정렬되어 연속성과 수치 안정성을 유지한다
    return v % (2.0 * math.tau)


def _is_finite_vec3(vec: Any) -> bool:
    if vec is None:
        return False
    try:
        return (
            _world_coord_opt(vec.x) is not None
            and _world_coord_opt(vec.y) is not None
            and _world_coord_opt(vec.z) is not None
        )
    except AttributeError:
        return False


def _safe_pos(val: Any, fallback: tuple[float, float, float]) -> tuple[float, float, float]:
    if isinstance(val, (list, tuple)) and len(val) >= 3:
        return (
            _world_coord_or(val[0], fallback[0]),
            _world_coord_or(val[1], fallback[1]),
            _world_coord_or(val[2], fallback[2]),
        )
    return fallback


def _safe_int_triple(val: Any) -> tuple[int, int, int] | None:
    if not isinstance(val, (tuple, list)) or len(val) != 3:
        return None
    out: list[int] = []
    for item in val:
        if isinstance(item, bool) or not isinstance(item, int):
            return None
        if abs(item) > 1_000_000:
            return None
        out.append(item)
    return (out[0], out[1], out[2])


def _safe_list(val: Any) -> list[Any]:
    if val is None or isinstance(val, (str, bytes, bytearray, dict)):
        return []
    try:
        return [item for item in val if item is not None]
    except TypeError:
        return []


def _try_build_glb_rig(role: str, entity_id: str, parent: Any) -> Any | None:
    """Opt-in GLB 레지스트리에서 경량 리깅 모델을 조회·생성한다(미등록·오류 시 None 반환)."""
    if not isinstance(role, str) or not role or not isinstance(entity_id, str) or not entity_id:
        return None
    try:
        from voxel_frontier.render import model_loader

        loader_fn = getattr(model_loader, "try_build_glb_rig", None)
        if not callable(loader_fn):
            return None
        return loader_fn(role, entity_id, parent=parent)
    except Exception:  # noqa: BLE001
        return None


def _play_glb_rig_state(
    rig: Any,
    state: str,
    play_t: float,
    phase_off: float,
    *,
    walk_bob: float = 0.0,
) -> bool:
    """GLB 리깅 애니메이션 상태를 재생하고 클립 누락 시 절차적 상하 보빙 폴백을 적용한다."""
    if rig is None:
        return False
    played = False
    play_fn = getattr(rig, "play_state", None)
    if callable(play_fn):
        try:
            played = bool(play_fn(state))
        except Exception:  # noqa: BLE001
            played = False
    bob_y = (0.035 * abs(math.sin(play_t * 3.0 + phase_off)) + walk_bob) if not played else 0.0
    set_offset = getattr(rig, "set_local_offset", None)
    if callable(set_offset):
        try:
            set_offset(0.0, bob_y, 0.0)
            return played
        except Exception:  # noqa: BLE001
            pass
    rig_root = getattr(rig, "root", None)
    if rig_root is not None:
        set_pos = getattr(rig_root, "setPos", None)
        if callable(set_pos):
            try:
                set_pos(0.0, bob_y, 0.0)
                return played
            except Exception:  # noqa: BLE001
                pass
        if hasattr(rig_root, "position"):
            try:
                rig_root.position = (0.0, bob_y, 0.0)
            except Exception:  # noqa: BLE001
                pass
    return played


def _safe_destroy(ent: Any) -> None:
    if ent is None:
        return
    rig = getattr(ent, "_glb_rig", None)
    if rig is not None:
        destroy_fn = getattr(rig, "destroy", None)
        if callable(destroy_fn):
            try:
                destroy_fn()
            except Exception:  # noqa: BLE001
                pass
        try:
            ent._glb_rig = None
        except Exception:  # noqa: BLE001
            pass
    try:
        destroy(ent)
    except Exception:  # noqa: BLE001
        pass


def _item_label(item_id: Any) -> str:
    if not isinstance(item_id, str) or not item_id:
        return ""
    idef = ITEMS.get(item_id)
    if idef is None:
        return item_id
    return tr(idef.name_key)


def _find_ground_y_below(world: Any, x: float, y: float, z: float, max_drop: int = 12) -> float:
    """엔티티 하단의 가장 가까운 고체 지면(또는 수면) 높이를 안전하게 탐색한다(언로드 청크 생성 없음)."""
    wx = _world_coord_opt(x)
    wy = _world_coord_opt(y)
    wz = _world_coord_opt(z)
    if wx is None or wy is None or wz is None:
        return 0.0
    md = _safe_int(max_drop, 12, 0, 128)
    if world is None:
        return wy
    is_loaded = getattr(world, "is_chunk_loaded_at", None)
    if callable(is_loaded):
        try:
            if not is_loaded(wx, wz):
                return wy - float(max(md, 12))
        except Exception:  # noqa: BLE001
            return wy - float(max(md, 12))
    is_solid = getattr(world, "is_solid_if_loaded", None) or getattr(world, "is_solid", None)
    if not callable(is_solid):
        return wy
    bx = math.floor(wx)
    bz = math.floor(wz)
    start_y = math.floor(wy + 0.15)
    min_y = max(-64, start_y - md)
    for by in range(start_y, min_y - 1, -1):
        try:
            if is_solid(bx, by, bz):
                return float(by + 1)
        except Exception:  # noqa: BLE001
            break
    get_water = getattr(world, "get_water_surface_y_if_loaded", None) or getattr(world, "get_water_surface_y", None)
    if callable(get_water):
        try:
            water_y = _world_coord_opt(get_water(bx, start_y, bz))
            if water_y is not None:
                return water_y
        except Exception:  # noqa: BLE001
            pass
    return wy - float(md)


def _update_world_shadow(
    shadow: Any,
    x: float,
    entity_y: float,
    z: float,
    ground_y: float,
    base_radius: float,
    base_alpha: int = 175,
) -> None:
    """루트 직속 접지 그림자의 지면 위치·높이 비례 크기 및 알파를 갱신한다."""
    if shadow is None:
        return
    sx = _world_coord_opt(x)
    sey = _world_coord_opt(entity_y)
    sz = _world_coord_opt(z)
    sgy = _world_coord_opt(ground_y)
    if sx is None or sey is None or sz is None or sgy is None:
        shadow.enabled = False
        return
    height = max(0.0, sey - sgy)
    if height > 10.0:
        shadow.enabled = False
        return
    shadow.enabled = True
    r_base = _safe_float(base_radius, 0.5, 0.05, 20.0)
    a_base = _clamp_byte(base_alpha)
    scale_f = max(0.32, 1.0 - height * 0.14)
    alpha_f = max(0.10, 1.0 - height * 0.22)
    diam = max(0.16, r_base * 2.0 * scale_f)
    shadow.position = (sx, sgy + 0.026, sz)
    shadow.scale = (diam, diam, 1.0)
    shadow.color = color.rgba32(12, 16, 26, _clamp_byte(a_base * alpha_f))


class _FloatingText:
    __slots__ = ("ent", "ttl", "max_ttl", "vy", "base_rgb", "px", "py", "pz")

    def __init__(
        self,
        ent: Text,
        ttl: float,
        base_rgb: tuple[int, int, int],
        vy: float = 1.6,
        pos: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ) -> None:
        self.ent = ent
        self.ttl = ttl
        self.max_ttl = max(0.05, ttl)
        self.vy = vy
        self.base_rgb = base_rgb
        self.px = float(pos[0])
        self.py = float(pos[1])
        self.pz = float(pos[2])


def _build_square_ring(
    parent: Entity,
    rgb: tuple[int, int, int],
    alpha: int = 190,
    thickness: float = 0.08,
) -> tuple[Entity, tuple[Entity, ...]]:
    """중앙이 비어 있는 정사각 테두리 링 엔티티를 생성한다(건축 범위 프리뷰 계약 유지)."""
    ring_root = Entity(parent=parent, enabled=True)
    bar_col = color.rgba32(rgb[0], rgb[1], rgb[2], alpha)
    n_bar = Entity(parent=ring_root, model="cube", color=bar_col, scale=(2.0, thickness, thickness), position=(0, 0, 1.0), unlit=True)
    s_bar = Entity(parent=ring_root, model="cube", color=bar_col, scale=(2.0, thickness, thickness), position=(0, 0, -1.0), unlit=True)
    e_bar = Entity(parent=ring_root, model="cube", color=bar_col, scale=(thickness, thickness, 2.0), position=(1.0, 0, 0), unlit=True)
    w_bar = Entity(parent=ring_root, model="cube", color=bar_col, scale=(thickness, thickness, 2.0), position=(-1.0, 0, 0), unlit=True)
    for bar in (n_bar, s_bar, e_bar, w_bar):
        apply_alpha_transparency(bar)
    return ring_root, (n_bar, s_bar, e_bar, w_bar)


class EntityRenderer:
    """다관절 용사·몬스터·보스·탈것·투사체·드랍·접지 그림자·예고 링·균열·물리 VFX 렌더러."""

    MAX_PARTICLES = MAX_PARTICLES
    MAX_FLOAT_TEXTS = MAX_FLOAT_TEXTS

    def __init__(self) -> None:
        self.root = Entity(name="entity_root")
        self._quality: str = "high"
        self._shadow_tex: Any | None = pil_to_texture(build_radial_shadow_image(64), filtering="bilinear")

        self.hero = self._build_hero()
        self.hero.enabled = False
        self._hero_shadow = build_contact_shadow_entity(
            self.root,
            self._shadow_tex,
            radius=0.52,
            alpha=175,
            name="hero_contact_shadow",
        )
        self._hero_shadow.enabled = False

        self.mob_nodes: dict[str, Entity] = {}
        self.npc_nodes: dict[str, Entity] = {}
        self.vehicle_nodes: dict[str, Entity] = {}
        self.proj_nodes: dict[str, Entity] = {}
        self.drop_nodes: dict[str, Entity] = {}
        self.particles: list[vfx.Particle] = []
        self.float_texts: list[_FloatingText] = []

        self._mob_shadows: dict[str, Entity] = {}
        self._npc_shadows: dict[str, Entity] = {}
        self._vehicle_shadows: dict[str, Entity] = {}
        self._telegraph_nodes: dict[str, tuple[Entity, Entity, bool]] = {}
        self._telegraph_beacons: dict[str, Entity] = {}
        self._status_vfx_timers: dict[str, float] = {}
        self._proj_trail_timers: dict[str, float] = {}

        # 낚시 찌 + 기존 계약용 fishing_line + 6세그먼트 카테너리 낚싯줄
        self.bobber = Entity(
            parent=self.root,
            model="cube",
            color=color.rgb32(239, 68, 68),
            scale=(0.22, 0.28, 0.22),
            enabled=False,
            unlit=True,
        )
        self.fishing_line = Entity(
            parent=self.root,
            model=None,
            color=color.rgba32(224, 242, 254, 0),
            scale=(0.025, 0.025, 1.0),
            enabled=False,
            unlit=True,
        )
        self._fishing_segments: list[Entity] = []
        for idx in range(_FISHING_SEGMENTS):
            seg = Entity(
                parent=self.root,
                name=f"fishing_catenary_{idx}",
                model="cube",
                color=color.rgba32(224, 242, 254, 215),
                scale=(0.020, 0.020, 0.20),
                enabled=False,
                unlit=True,
            )
            apply_alpha_transparency(seg)
            self._fishing_segments.append(seg)

        self.ghost_box = Entity(
            parent=self.root,
            model="cube",
            color=color.rgba32(56, 224, 148, 120),
            scale=(1.02, 1.02, 1.02),
            enabled=False,
        )
        apply_alpha_transparency(self.ghost_box)

        self._range_ring_thickness = 0.06
        self.range_ring, self._range_ring_bars = _build_square_ring(
            self.root,
            (56, 189, 248),
            alpha=150,
            thickness=self._range_ring_thickness,
        )
        self.range_ring.enabled = False

        self.target_outline = Entity(
            parent=self.root,
            model="cube",
            color=color.rgba32(255, 255, 255, 65),
            scale=(1.03, 1.03, 1.03),
            enabled=False,
        )
        apply_alpha_transparency(self.target_outline)

        # 진행도 비례 채굴 균열 오버레이(비활성 시 루트·자식 모두 enabled=False 유지)
        self._mining_crack_root = Entity(parent=self.root, name="mining_crack_root", enabled=False)
        self._mining_crack_shell = Entity(
            parent=self._mining_crack_root,
            name="mining_crack_shell",
            model="cube",
            color=color.rgba32(15, 23, 42, 48),
            scale=(1.036, 1.036, 1.036),
            unlit=True,
            enabled=False,
        )
        apply_alpha_transparency(self._mining_crack_shell)
        apply_depth_write(self._mining_crack_shell, False)
        self._mining_crack_bars: list[Entity] = []
        bar_specs = (
            ((0.0, 0.04, 0.522), (0.35, 0.07, 0.02), 34.0),
            ((0.0, -0.04, -0.522), (0.35, 0.07, 0.02), -34.0),
            ((0.522, 0.02, 0.0), (0.02, 0.07, 0.35), 0.0),
            ((-0.522, -0.02, 0.0), (0.02, 0.07, 0.35), 0.0),
        )
        for idx, (bpos, bscale, brot_z) in enumerate(bar_specs):
            bar = Entity(
                parent=self._mining_crack_root,
                name=f"mining_crack_bar_{idx}",
                model="cube",
                color=color.rgba32(10, 14, 24, 150),
                position=bpos,
                scale=bscale,
                rotation_z=brot_z,
                unlit=True,
                enabled=False,
            )
            apply_alpha_transparency(bar)
            apply_depth_write(bar, False)
            self._mining_crack_bars.append(bar)

        self._swing_timer = 0.0
        self._swing_duration = 0.18
        self._swing_heavy = False
        self._swing_dir = 1.0
        self._walk_phase = 0.0
        self._dash_afterimage_cd = 0.0
        self._bobber_ripple_cd = 0.0
        self._last_weapon_id: str | None = None
        self._last_weapon_sig: object = object()
        self._last_armor_sig: object = object()
        self._shadow_ground_cache: dict[object, tuple[int, int, float, float, float, float]] = {}
        self._float_text_pool: list[Any] = []
        self._last_world: Any | None = None
        self._initialized: bool = True

    def _cached_ground_y(self, key: object, world: Any, x: float, y: float, z: float) -> float:
        """정지 엔티티의 접지 그림자 지면 스캔 결과를 world.edit_version 기준으로 캐시한다."""
        cache = getattr(self, "_shadow_ground_cache", None)
        is_loaded_fn = getattr(world, "is_chunk_loaded_at", None)
        if callable(is_loaded_fn) and not is_loaded_fn(x, z):
            if isinstance(cache, dict):
                cache.pop(key, None)
            return _find_ground_y_below(world, x, y, z)
        if not isinstance(cache, dict):
            return _find_ground_y_below(world, x, y, z)
        wid = id(world) if world is not None else 0
        ever = int(getattr(world, "edit_version", 0)) if world is not None else 0
        prev = cache.get(key)
        if (
            prev is not None
            and prev[0] == wid
            and prev[1] == ever
            and abs(x - prev[2]) < 0.02
            and abs(y - prev[3]) < 0.02
            and abs(z - prev[4]) < 0.02
        ):
            return prev[5]
        gy = _find_ground_y_below(world, x, y, z)
        if len(cache) > 512:
            cache.clear()
        cache[key] = (wid, ever, x, y, z, gy)
        return gy

    def set_quality(self, level: str) -> None:
        """그래픽 품질 등급('high' | 'medium')을 설정한다(부분 인스턴스 안전)."""
        if not isinstance(level, str):
            return
        norm = level.strip().lower()
        if norm in ("high", "medium"):
            self._quality = norm

    def handle_physics_cues(self, cues: Sequence[PhysicsCue], world: Any | None = None) -> None:
        """헤드리스 물리 큐 목록을 3D 물리 VFX로 변환한다(부분 인스턴스·호스타일 입력 안전)."""
        if not cues:
            return
        root = getattr(self, "root", None)
        particles = getattr(self, "particles", None)
        if root is None or not isinstance(particles, list):
            return
        if world is not None:
            self._last_world = world
        quality = getattr(self, "_quality", "high")
        vfx.dispatch_physics_cues(
            root,
            particles,
            cues,
            world=world,
            quality=quality,
            max_particles=MAX_PARTICLES,
        )

    def _build_hero(self) -> Entity:
        root = Entity(parent=self.root)
        rig = _try_build_glb_rig("player", "default", parent=root)
        if rig is not None:
            root._glb_rig = rig  # type: ignore[attr-defined]
            self._hero_leg_l = None
            self._hero_leg_r = None
            self._hero_torso = None
            self._hero_shoulder_l = None
            self._hero_shoulder_r = None
            self._hero_arm_l = None
            self._hero_arm_r = None
            self._hero_sleeve_l = None
            self._hero_sleeve_r = None
            self._weapon_pivot = None
            self._weapon_blade = None
            self._weapon_guard = None
            self._weapon_head = None
            self._weapon_tip = None
            self._weapon_arc_top = None
            self._weapon_arc_bot = None
            return root

        root._glb_rig = None  # type: ignore[attr-defined]
        # 발 원점 기준 다관절 복셀 용사
        self._hero_leg_l = Entity(parent=root, model="cube", color=color.hex("#334155"), scale=(0.22, 0.56, 0.22), position=(-0.14, 0.28, 0))
        self._hero_leg_r = Entity(parent=root, model="cube", color=color.hex("#334155"), scale=(0.22, 0.56, 0.22), position=(0.14, 0.28, 0))
        self._hero_torso = Entity(parent=root, model="cube", color=color.hex(_DEFAULT_ARMOR_HEX), scale=(0.56, 0.62, 0.34), position=(0, 0.86, 0))
        self._hero_shoulder_l = Entity(parent=root, model="cube", color=color.hex(_DEFAULT_ARMOR_HEX), scale=(0.20, 0.20, 0.38), position=(-0.36, 1.08, 0), enabled=False)
        self._hero_shoulder_r = Entity(parent=root, model="cube", color=color.hex(_DEFAULT_ARMOR_HEX), scale=(0.20, 0.20, 0.38), position=(0.36, 1.08, 0), enabled=False)
        hero_tex = resolve_hero_texture_128(_DEFAULT_ARMOR_HEX)
        _apply_texture_safe(self._hero_torso, hero_tex)
        _apply_texture_safe(self._hero_shoulder_l, hero_tex)
        _apply_texture_safe(self._hero_shoulder_r, hero_tex)
        Entity(parent=root, model="cube", color=color.hex("#EAB308"), scale=(0.60, 0.12, 0.38), position=(0, 0.62, 0))
        # 배낭
        Entity(parent=root, model="cube", color=color.hex("#92400E"), scale=(0.44, 0.46, 0.22), position=(0, 0.90, -0.24))
        # 머리 / 머리카락 / 눈
        Entity(parent=root, model="cube", color=color.hex("#FDE68A"), scale=(0.50, 0.50, 0.50), position=(0, 1.42, 0))
        Entity(parent=root, model="cube", color=color.hex("#1E293B"), scale=(0.52, 0.18, 0.52), position=(0, 1.62, 0))
        Entity(parent=root, model="cube", color=color.hex("#0F172A"), scale=(0.08, 0.08, 0.05), position=(-0.11, 1.42, 0.25))
        Entity(parent=root, model="cube", color=color.hex("#0F172A"), scale=(0.08, 0.08, 0.05), position=(0.11, 1.42, 0.25))
        # 다관절 좌·우 어깨 팔 피벗(+10 하위 파트 -> 총 28개 하위 파트)
        arms = build_hero_arms(root, _DEFAULT_ARMOR_HEX)
        self._hero_arm_l = arms["arm_l"]
        self._hero_arm_r = arms["arm_r"]
        self._hero_sleeve_l = arms["sleeve_l"]
        self._hero_sleeve_r = arms["sleeve_r"]
        # 무기/도구 피벗 및 실루엣 파츠
        self._weapon_pivot = Entity(parent=root, position=(0.34, 0.96, 0.12))
        self._weapon_blade = Entity(parent=self._weapon_pivot, model="cube", color=color.hex(_DEFAULT_WEAPON_HEX), scale=(0.12, 0.14, 1.05), position=(0, 0, 0.52))
        self._weapon_guard = Entity(parent=self._weapon_pivot, model="cube", color=color.hex("#94A3B8"), scale=(0.34, 0.10, 0.10), position=(0, 0, 0.18), enabled=False)
        self._weapon_head = Entity(parent=self._weapon_pivot, model="cube", color=color.hex(_DEFAULT_WEAPON_HEX), scale=(0.42, 0.26, 0.18), position=(0, 0, 0.86), enabled=False)
        self._weapon_tip = Entity(parent=self._weapon_pivot, model="cube", color=color.hex("#38E0F0"), scale=(0.24, 0.24, 0.24), position=(0, 0, 1.02), unlit=True, enabled=False)
        self._weapon_arc_top = Entity(parent=self._weapon_pivot, model="cube", color=color.hex("#B07D4F"), scale=(0.08, 0.36, 0.18), position=(0, 0.26, 0.28), rotation_x=-25, enabled=False)
        self._weapon_arc_bot = Entity(parent=self._weapon_pivot, model="cube", color=color.hex("#B07D4F"), scale=(0.08, 0.36, 0.18), position=(0, -0.26, 0.28), rotation_x=25, enabled=False)
        return root

    def _build_monster_entity(self, mob: MonsterEntity) -> Entity:
        m_pos = getattr(mob, "pos", None)
        init_pos = (float(m_pos.x), float(m_pos.y), float(m_pos.z)) if _is_finite_vec3(m_pos) else (0.0, 0.0, 0.0)
        raw_enemy_id = getattr(mob, "enemy_id", "") if mob is not None else ""
        enemy_id = raw_enemy_id if isinstance(raw_enemy_id, str) else ""
        mob_root = Entity(parent=self.root, position=init_pos)
        rig = _try_build_glb_rig("monster", enemy_id, parent=mob_root) if enemy_id else None
        if rig is not None:
            edef = ENEMIES.get(enemy_id)
            sy = float(edef.size[1]) if edef is not None else 1.2
            is_boss = bool(edef.is_boss) if edef is not None else False
            tier = str(getattr(edef, "tier", "regular")) if edef is not None else "regular"
            if bool(getattr(rig, "texture_applied", False)):
                base_rgb = (255, 255, 255)
                base_tint = (1.0, 1.0, 1.0, 1.0)
            else:
                base_rgb = _hex_to_rgb255(edef.body_color if edef is not None else "#94A3B8")
                base_tint = (base_rgb[0] / 255.0, base_rgb[1] / 255.0, base_rgb[2] / 255.0, 1.0)
            base_col = color.rgb32(*base_rgb)
            rig_body = getattr(rig, "root", None) or mob_root
            mob_root._glb_rig = rig  # type: ignore[attr-defined]
            mob_root._body = rig_body  # type: ignore[attr-defined]
            mob_root._base_color = base_col  # type: ignore[attr-defined]
            mob_root._base_rgb = base_rgb  # type: ignore[attr-defined]
            mob_root._glb_base_tint = base_tint  # type: ignore[attr-defined]
            mob_root._is_boss = is_boss  # type: ignore[attr-defined]
            mob_root._tier = tier  # type: ignore[attr-defined]
            mob_root._enemy_id = enemy_id  # type: ignore[attr-defined]
            mob_root._hp_bar = None if is_boss else _attach_mob_hp_bar(mob_root, sy)  # type: ignore[attr-defined]
            mob_root._crown = None  # type: ignore[attr-defined]
            mob_root._p2_aura = None  # type: ignore[attr-defined]
            mob_root._anim_parts = {"style": "glb"}  # type: ignore[attr-defined]
            return mob_root
        ent = build_monster_model(self.root, mob, init_pos=init_pos, existing_root=mob_root)
        ent._glb_rig = None  # type: ignore[attr-defined]
        return ent

    def _build_vehicle_entity(self, kind: str) -> Entity:
        return build_vehicle_model(self.root, kind)

    def _hide_fishing_segments(self) -> None:
        for seg in getattr(self, "_fishing_segments", ()):
            seg.enabled = False

    def _hide_mining_cracks(self) -> None:
        root = getattr(self, "_mining_crack_root", None)
        if root is not None:
            root.enabled = False
        shell = getattr(self, "_mining_crack_shell", None)
        if shell is not None:
            shell.enabled = False
        for bar in getattr(self, "_mining_crack_bars", ()):
            bar.enabled = False

    def clear(self) -> None:
        """모든 동적 엔티티, 접지 그림자, 예고 링, 균열, 파티클 및 플로팅 텍스트를 정리한다."""
        for attr in ("hero", "_hero_shadow", "bobber", "fishing_line", "ghost_box", "range_ring", "target_outline"):
            ent = getattr(self, attr, None)
            if ent is not None:
                ent.enabled = False
        self._hide_fishing_segments()
        self._hide_mining_cracks()

        self._swing_timer = 0.0
        self._swing_heavy = False
        self._walk_phase = 0.0
        self._dash_afterimage_cd = 0.0
        self._bobber_ripple_cd = 0.0
        self._last_weapon_id = None
        self._last_weapon_sig = object()
        self._last_armor_sig = object()
        self._last_world = None
        sh_cache = getattr(self, "_shadow_ground_cache", None)
        if isinstance(sh_cache, dict):
            sh_cache.clear()

        for d_name in (
            "mob_nodes",
            "npc_nodes",
            "vehicle_nodes",
            "proj_nodes",
            "drop_nodes",
            "_mob_shadows",
            "_npc_shadows",
            "_vehicle_shadows",
        ):
            d = getattr(self, d_name, None)
            if isinstance(d, dict):
                for ent in d.values():
                    _safe_destroy(ent)
                d.clear()

        tels = getattr(self, "_telegraph_nodes", None)
        if isinstance(tels, dict):
            for outer, inner, _ in tels.values():
                outer.enabled = False
                inner.enabled = False
                _safe_destroy(outer)
                _safe_destroy(inner)
            tels.clear()

        beacons = getattr(self, "_telegraph_beacons", None)
        if isinstance(beacons, dict):
            for beacon in beacons.values():
                beacon.enabled = False
                _safe_destroy(beacon)
            beacons.clear()

        st_timers = getattr(self, "_status_vfx_timers", None)
        if isinstance(st_timers, dict):
            st_timers.clear()

        trails = getattr(self, "_proj_trail_timers", None)
        if isinstance(trails, dict):
            trails.clear()

        particles = getattr(self, "particles", None)
        if isinstance(particles, list):
            for pt in particles:
                _safe_destroy(getattr(pt, "ent", None))
            particles.clear()
        vfx.clear_pool(getattr(self, "root", None))

        ftexts = getattr(self, "float_texts", None)
        if isinstance(ftexts, list):
            for ft in ftexts:
                _safe_destroy(getattr(ft, "ent", None))
            ftexts.clear()
        ft_pool = getattr(self, "_float_text_pool", None)
        if isinstance(ft_pool, list):
            for ent in ft_pool:
                _safe_destroy(ent)
            ft_pool.clear()

    def _evict_particle_if_needed(self, incoming: int = 1) -> None:
        vfx.evict_particles(self.particles, incoming, MAX_PARTICLES)

    def _resolve_block_broken_hex(self, payload: dict[str, Any]) -> str:
        bid = payload.get("block_id", 0)
        if isinstance(bid, int) and not isinstance(bid, bool) and bid > 0:
            try:
                bdef = BLOCKS.get(BlockId(bid))
                if bdef is not None:
                    return _rgb_to_hex(bdef.base_color)
            except ValueError:
                pass
        st_type = payload.get("structure")
        if isinstance(st_type, str) and st_type in STRUCTURES:
            return STRUCTURES[st_type].color_hex
        return "#B48352"

    def _resolve_block_placed_hex(self, payload: dict[str, Any]) -> str:
        bid = payload.get("block_id")
        if isinstance(bid, int) and not isinstance(bid, bool) and bid > 0:
            try:
                bdef = BLOCKS.get(BlockId(bid))
                if bdef is not None:
                    return _rgb_to_hex(bdef.base_color)
            except ValueError:
                pass
        st_type = payload.get("structure")
        if isinstance(st_type, str) and st_type in STRUCTURES:
            return STRUCTURES[st_type].color_hex
        if payload.get("crop"):
            return "#84CC16"
        veh = payload.get("vehicle")
        if isinstance(veh, str):
            if veh == "minecart":
                return "#94A3B8"
            if veh == "rowboat":
                return "#B47B44"
        return "#D6C5B3"

    def handle_events(self, events: list[GameEvent]) -> None:
        """시뮬레이션 이벤트를 3D 베기 아크·파편·충격파·트레이서·플로팅 텍스트로 변환한다."""
        if not events:
            return
        root = getattr(self, "root", None)
        particles = getattr(self, "particles", None)
        float_texts = getattr(self, "float_texts", None)
        if root is None or not isinstance(particles, list) or not isinstance(float_texts, list):
            return
        try:
            ev_iter = iter(events)
        except TypeError:
            return

        hero = getattr(self, "hero", None)
        hero_pos = (
            _world_coord_or(getattr(hero, "x", 0.0), 0.0) if hero is not None else 0.0,
            _world_coord_or(getattr(hero, "y", 0.0), 0.0) if hero is not None else 0.0,
            _world_coord_or(getattr(hero, "z", 0.0), 0.0) if hero is not None else 0.0,
        )
        hero_yaw = _safe_angle_deg(getattr(hero, "rotation_y", 0.0), 0.0) if hero is not None else 0.0
        quality = getattr(self, "_quality", "high")

        for ev in ev_iter:
            if ev is None:
                continue
            k = getattr(ev, "kind", None)
            raw_pl = getattr(ev, "payload", None)
            pl = raw_pl if isinstance(raw_pl, dict) else {}
            if k == EventKind.ATTACK_SWING:
                is_heavy = bool(pl.get("is_heavy", False))
                self._swing_duration = 0.24 if is_heavy else 0.18
                self._swing_timer = self._swing_duration
                self._swing_heavy = is_heavy
                combo = _safe_int(pl.get("combo_step"), 0, 0, 10)
                self._swing_dir = -1.0 if (combo % 2 == 1) else 1.0
                raw_wkind = pl.get("weapon_kind", "")
                wkind = raw_wkind if isinstance(raw_wkind, str) else ""
                raw_wid = pl.get("weapon_id")
                wid = raw_wid if isinstance(raw_wid, str) and raw_wid else getattr(self, "_last_weapon_id", None)
                if wkind in ("weapon_staff", "weapon_bow"):
                    burst_col = (
                        vfx.resolve_slash_color(wid, wkind, is_heavy=is_heavy, combo_step=combo)
                        if isinstance(wid, str) and wid
                        else ("#A78BFA" if wkind == "weapon_staff" else "#FDE68A")
                    )
                    self._spawn_burst(
                        hero_pos[0],
                        hero_pos[1] + 1.0,
                        hero_pos[2],
                        burst_col,
                        vfx.scale_count(4, quality),
                    )
                else:
                    vfx.spawn_slash_arc(
                        self.root,
                        self.particles,
                        hero_pos[0],
                        hero_pos[1] + 1.02,
                        hero_pos[2],
                        hero_yaw,
                        weapon_id=wid,
                        weapon_kind=wkind,
                        is_heavy=is_heavy,
                        combo_step=combo,
                        swing_dir=self._swing_dir,
                        max_particles=MAX_PARTICLES,
                    )
            elif k == EventKind.HIT:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                dmg = pl.get("damage", 0)
                is_crit = bool(pl.get("is_crit", False))
                is_killed = bool(pl.get("killed", False))
                is_heavy_hit = bool(pl.get("is_heavy", False))
                combo_step = _safe_int(pl.get("combo_step"), 0, 0, 10)
                finisher = is_heavy_hit or combo_step >= 2
                kb_dir = pl.get("knock_dir") if pl.get("knock_dir") is not None else pl.get("knockback_dir")
                cnt = vfx.scale_count(10 if is_crit else (8 if finisher else 6), quality)
                spark_col = "#FDE047" if is_crit else ("#FEF08A" if finisher else "#F8FAFC")
                if isinstance(kb_dir, (list, tuple)) and len(kb_dir) >= 2:
                    kx = _safe_float(kb_dir[0], 0.0, -10.0, 10.0)
                    kz = _safe_float(kb_dir[1], 0.0, -10.0, 10.0)
                    vfx.spawn_directional_sparks(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1] + 0.8,
                        pos[2],
                        (kx, 0.65, kz),
                        (kx * 2.0, 1.5, kz * 2.0),
                        spark_col,
                        cnt,
                        speed=4.6 if is_crit else (3.9 if finisher else 3.2),
                        max_particles=MAX_PARTICLES,
                    )
                else:
                    self._spawn_burst(pos[0], pos[1] + 0.8, pos[2], spark_col, cnt)
                if is_crit:
                    self._spawn_float_text(
                        pos[0],
                        pos[1] + 1.5,
                        pos[2],
                        tr("label.crit_hit", dmg=dmg),
                        "#FDE047",
                        scale=14,
                        ttl=0.78,
                    )
                else:
                    self._spawn_float_text(
                        pos[0],
                        pos[1] + 1.4,
                        pos[2],
                        str(dmg),
                        "#FEF08A" if finisher else "#F8FAFC",
                        scale=10 if finisher else 9,
                        ttl=0.65,
                    )
                if is_killed:
                    raw_eid = pl.get("enemy_id")
                    edef_hit = ENEMIES.get(raw_eid) if isinstance(raw_eid, str) else None
                    kill_col = edef_hit.body_color if edef_hit is not None else "#F8FAFC"
                    vfx.spawn_burst(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1] + 0.85,
                        pos[2],
                        kill_col,
                        vfx.scale_count(8, quality, min_count=3),
                        max_particles=MAX_PARTICLES,
                        speed_range=(2.2, 5.2),
                        up_range=(2.2, 5.0),
                        scale=0.15,
                        ttl_range=(0.28, 0.56),
                    )
                    vfx.spawn_debris_burst(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1] + 0.65,
                        pos[2],
                        kill_col,
                        vfx.scale_count(5, quality, min_count=2),
                        max_particles=MAX_PARTICLES,
                        speed_scale=1.1,
                        scale_range=(0.09, 0.16),
                        exact_last_color=False,
                    )
            elif k == EventKind.BLOCK_BROKEN:
                x = _world_coord_or(pl.get("x"), hero_pos[0])
                y = _world_coord_or(pl.get("y"), hero_pos[1])
                z = _world_coord_or(pl.get("z"), hero_pos[2])
                col_hex = self._resolve_block_broken_hex(pl)
                # 1차 주색 3D 회전·바운스 파편을 마지막에 추가해 er.particles[-1].ent.color 계약을 엄격히 보존
                vfx.spawn_debris_burst(
                    self.root,
                    self.particles,
                    x + 0.5,
                    y + 0.5,
                    z + 0.5,
                    col_hex,
                    vfx.scale_count(7, quality, min_count=3),
                    max_particles=MAX_PARTICLES,
                    exact_last_color=True,
                )
            elif k == EventKind.BLOCK_PLACED:
                x = _world_coord_or(pl.get("x"), hero_pos[0])
                y = _world_coord_or(pl.get("y"), hero_pos[1])
                z = _world_coord_or(pl.get("z"), hero_pos[2])
                col_hex = self._resolve_block_placed_hex(pl)
                self._spawn_burst(x + 0.5, y + 0.5, z + 0.5, col_hex, vfx.scale_count(6, quality))
            elif k == EventKind.DASH:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                self._spawn_burst(pos[0], pos[1] + 0.4, pos[2], "#60A5FA", vfx.scale_count(6, quality))
                vfx.spawn_afterimage(self.root, self.particles, pos[0], pos[1], pos[2], hero_yaw, max_particles=MAX_PARTICLES)
            elif k == EventKind.SKILL_CAST:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                raw_sid = pl.get("skill_id", "")
                sid = raw_sid if isinstance(raw_sid, str) else ""
                radius = _safe_float(pl.get("radius"), 3.0, 0.5, 20.0)
                col, accent_col, sec_kind = vfx.resolve_skill_vfx_theme(sid)
                self._spawn_burst(pos[0], pos[1] + 0.5, pos[2], col, vfx.scale_count(10, quality))
                # 정확히 1개의 kind=="ring" (target_radius == radius) 계약 유지
                self._spawn_ring(pos[0], pos[1] + 0.14, pos[2], col, radius, ttl=0.42)
                if sec_kind == "shockwave":
                    vfx.spawn_ring_vfx(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1] + 0.10,
                        pos[2],
                        accent_col,
                        max(0.6, radius * 0.72),
                        ttl=0.30,
                        kind="shockwave",
                        alpha=165,
                        inner_r=0.70,
                        max_particles=MAX_PARTICLES,
                    )
                    if sid == "ground_slam":
                        vfx.spawn_debris_burst(
                            self.root,
                            self.particles,
                            pos[0],
                            pos[1] + 0.25,
                            pos[2],
                            col,
                            vfx.scale_count(5, quality, min_count=2),
                            max_particles=MAX_PARTICLES,
                            speed_scale=1.15,
                            exact_last_color=False,
                        )
                    else:
                        vfx.spawn_burst(
                            self.root,
                            self.particles,
                            pos[0],
                            pos[1] + 0.85,
                            pos[2],
                            accent_col,
                            vfx.scale_count(6, quality, min_count=2),
                            max_particles=MAX_PARTICLES,
                            speed_range=(3.2, 5.6),
                            up_range=(0.4, 1.4),
                            scale=0.11,
                        )
                elif sec_kind == "pillar":
                    vfx.spawn_pillar(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1] + 0.06,
                        pos[2],
                        accent_col if sid == "crystal_aegis" else col,
                        height=5.0 if sid == "meteor_strike" else 3.6,
                        width=0.28 if sid == "meteor_strike" else 0.18,
                        ttl=0.48,
                        alpha=135 if sid == "meteor_strike" else 125,
                        max_particles=MAX_PARTICLES,
                    )
                    if sid == "meteor_strike":
                        vfx.spawn_debris_burst(
                            self.root,
                            self.particles,
                            pos[0],
                            pos[1] + 0.35,
                            pos[2],
                            accent_col,
                            vfx.scale_count(5, quality, min_count=2),
                            max_particles=MAX_PARTICLES,
                            speed_scale=1.2,
                            exact_last_color=False,
                        )
                    else:
                        vfx.spawn_burst(
                            self.root,
                            self.particles,
                            pos[0],
                            pos[1] + 1.0,
                            pos[2],
                            accent_col,
                            vfx.scale_count(5, quality, min_count=2),
                            max_particles=MAX_PARTICLES,
                            gravity=2.0,
                            speed_range=(1.4, 3.0),
                            up_range=(1.5, 3.2),
                            scale=0.11,
                        )
                elif sec_kind == "tracer":
                    yaw_rad = math.radians(hero_yaw)
                    fx = math.sin(yaw_rad)
                    fz = math.cos(yaw_rad)
                    if sid == "arrow_volley":
                        n_tr = vfx.scale_count(3, quality, min_count=1)
                        angles = (-0.22, 0.0, 0.22)[:n_tr]
                        tlen = min(radius * 0.65, 7.0)
                        for ang in angles:
                            rx = fx * math.cos(ang) - fz * math.sin(ang)
                            rz = fx * math.sin(ang) + fz * math.cos(ang)
                            self._spawn_tracer(
                                (pos[0], pos[1] + 1.15, pos[2]),
                                (pos[0] + rx * tlen, pos[1] + 0.9, pos[2] + rz * tlen),
                                accent_col,
                                ttl=0.26,
                            )
                    elif sid == "chain_lightning":
                        n_tr = vfx.scale_count(3, quality, min_count=1)
                        for idx in range(n_tr):
                            ang = (math.tau * idx / max(1, n_tr)) + yaw_rad
                            ox = pos[0] + math.cos(ang) * min(radius * 0.45, 3.6)
                            oz = pos[2] + math.sin(ang) * min(radius * 0.45, 3.6)
                            self._spawn_tracer(
                                (ox, pos[1] + 4.2, oz),
                                (pos[0] + math.cos(ang) * 0.35, pos[1] + 0.4, pos[2] + math.sin(ang) * 0.35),
                                accent_col,
                                ttl=0.24,
                            )
                    else:
                        tlen = min(radius, 8.5 if sid == "grappling_hook" else 5.0)
                        self._spawn_tracer(
                            (pos[0], pos[1] + 0.95, pos[2]),
                            (pos[0] + fx * tlen, pos[1] + 0.95, pos[2] + fz * tlen),
                            accent_col,
                            ttl=0.28,
                        )
                elif sec_kind == "droplet":
                    vfx.spawn_burst(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1] + 2.6,
                        pos[2],
                        accent_col,
                        vfx.scale_count(8, quality, min_count=3),
                        max_particles=MAX_PARTICLES,
                        kind="droplet",
                        gravity=12.0,
                        speed_range=(0.8, 2.8),
                        up_range=(-1.2, 0.4),
                        scale=0.12,
                        ttl_range=(0.35, 0.65),
                        alpha=220,
                    )
                elif sec_kind == "afterimage":
                    vfx.spawn_afterimage(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1],
                        pos[2],
                        hero_yaw,
                        hex_col=col,
                        ttl=0.28,
                        max_particles=MAX_PARTICLES,
                    )
                    vfx.spawn_burst(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1] + 0.7,
                        pos[2],
                        accent_col,
                        vfx.scale_count(5, quality, min_count=2),
                        max_particles=MAX_PARTICLES,
                        gravity=3.0,
                        speed_range=(1.8, 3.6),
                        up_range=(1.0, 2.5),
                        scale=0.11,
                    )
                elif sec_kind == "mote":
                    vfx.spawn_burst(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1] + 0.6,
                        pos[2],
                        accent_col,
                        vfx.scale_count(8, quality, min_count=3),
                        max_particles=MAX_PARTICLES,
                        kind="mote",
                        gravity=-2.2,
                        speed_range=(0.6, 1.8),
                        up_range=(1.4, 3.0),
                        scale=0.12,
                        ttl_range=(0.45, 0.78),
                        alpha=220,
                    )
                elif sec_kind == "debris":
                    vfx.spawn_debris_burst(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1] + 0.5,
                        pos[2],
                        accent_col,
                        vfx.scale_count(6, quality, min_count=3),
                        max_particles=MAX_PARTICLES,
                        speed_scale=1.1,
                        scale_range=(0.10, 0.17),
                        exact_last_color=False,
                    )
                else:
                    vfx.spawn_burst(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1] + 0.9,
                        pos[2],
                        accent_col,
                        vfx.scale_count(7, quality, min_count=3),
                        max_particles=MAX_PARTICLES,
                        gravity=4.5 if sid == "berserk_roar" else 11.0,
                        speed_range=(2.0, 4.4),
                        up_range=(2.8, 5.4) if sid == "berserk_roar" else (1.4, 3.4),
                        scale=0.13,
                    )
            elif k == EventKind.LEVEL_UP:
                lv = pl.get("level", 1)
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.0, hero_pos[2], "#FACC15", vfx.scale_count(16, quality))
                self._spawn_ring(hero_pos[0], hero_pos[1] + 0.18, hero_pos[2], "#FACC15", 2.8, ttl=0.52)
                self._spawn_float_text(hero_pos[0], hero_pos[1] + 2.1, hero_pos[2], f"Lv.{lv}!", "#FACC15", scale=12, ttl=1.15)
            elif k == EventKind.PLAYER_HURT:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                dmg = pl.get("damage", 0)
                self._spawn_burst(pos[0], pos[1] + 0.9, pos[2], "#EF4444", vfx.scale_count(6, quality))
                self._spawn_float_text(pos[0], pos[1] + 1.65, pos[2], f"-{dmg}", "#EF4444", scale=11, ttl=0.80)
            elif k == EventKind.PLAYER_DEAD:
                gpos = _safe_pos(pl.get("gravestone_pos"), hero_pos)
                self._spawn_burst(gpos[0], gpos[1] + 0.8, gpos[2], "#F43F5E", vfx.scale_count(18, quality))
                self._spawn_ring(gpos[0], gpos[1] + 0.18, gpos[2], "#F43F5E", 3.5, ttl=0.65)
                self._spawn_float_text(gpos[0], gpos[1] + 2.0, gpos[2], tr("label.float_dead"), "#F43F5E", scale=12, ttl=1.40)
            elif k == EventKind.PICKUP:
                iid = pl.get("item_id")
                qty = pl.get("qty", 1)
                label = _item_label(iid) if isinstance(iid, str) else ""
                txt = f"+{label} ×{qty}" if label else f"+×{qty}"
                self._spawn_float_text(hero_pos[0], hero_pos[1] + 1.9, hero_pos[2], txt, "#F8FAFC", scale=9, ttl=0.85)
            elif k == EventKind.CONSUME:
                iid = pl.get("item_id")
                idef = ITEMS.get(iid) if isinstance(iid, str) else None
                col_hex = idef.color_hex if idef is not None else "#4ADE80"
                label = _item_label(iid) if isinstance(iid, str) else ""
                self._spawn_burst(hero_pos[0], hero_pos[1] + 0.9, hero_pos[2], col_hex, vfx.scale_count(8, quality))
                if label:
                    self._spawn_float_text(hero_pos[0], hero_pos[1] + 1.9, hero_pos[2], label, col_hex, scale=9, ttl=0.80)
            elif k == EventKind.MILESTONE_COMPLETED:
                raw_title = pl.get("title", "")
                title = raw_title.strip() if isinstance(raw_title, str) and raw_title.strip() else tr("label.float_milestone")
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.2, hero_pos[2], "#38E0F0", vfx.scale_count(16, quality))
                self._spawn_ring(hero_pos[0], hero_pos[1] + 0.22, hero_pos[2], "#FACC15", 3.6, ttl=0.65)
                self._spawn_float_text(hero_pos[0], hero_pos[1] + 2.25, hero_pos[2], f"★ {title}", "#FACC15", scale=11, ttl=1.35)
            elif k == EventKind.TURRET_SHOT:
                origin = _safe_pos(pl.get("origin"), hero_pos)
                target = _safe_pos(pl.get("target"), (origin[0], origin[1], origin[2] + 3.0))
                self._spawn_burst(origin[0], origin[1], origin[2], "#38BDF8", vfx.scale_count(4, quality))
                self._spawn_tracer(origin, target, "#7DD3FC", ttl=0.20)
            elif k == EventKind.FISHING_CAST:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                self._spawn_burst(pos[0], pos[1] + 0.15, pos[2], "#7DD3FC", vfx.scale_count(6, quality))
                vfx.spawn_water_ripple(self.root, self.particles, pos[0], pos[1] + 0.04, pos[2], 1.25, max_particles=MAX_PARTICLES)
            elif k in (EventKind.FISHING_BITE, EventKind.FISHING_CATCH):
                pos = _safe_pos(pl.get("pos"), hero_pos)
                self._spawn_burst(pos[0], pos[1] + 0.2, pos[2], "#38BDF8", vfx.scale_count(10, quality))
                vfx.spawn_water_ripple(self.root, self.particles, pos[0], pos[1] + 0.04, pos[2], 1.65, max_particles=MAX_PARTICLES)
                if k == EventKind.FISHING_CATCH:
                    iid = pl.get("item_id")
                    label = _item_label(iid) if isinstance(iid, str) else ""
                    if label:
                        self._spawn_float_text(pos[0], pos[1] + 0.8, pos[2], f"+{label}", "#38BDF8", scale=9, ttl=0.9)
            elif k == EventKind.CROP_HARVEST:
                x = _world_coord_or(pl.get("x"), hero_pos[0])
                y = _world_coord_or(pl.get("y"), hero_pos[1])
                z = _world_coord_or(pl.get("z"), hero_pos[2])
                self._spawn_burst(x + 0.5, y + 0.4, z + 0.5, "#FACC15", vfx.scale_count(10, quality))
            elif k == EventKind.TRAP_TRIGGER:
                x = _world_coord_or(pl.get("x"), hero_pos[0])
                y = _world_coord_or(pl.get("y"), hero_pos[1])
                z = _world_coord_or(pl.get("z"), hero_pos[2])
                tkind = pl.get("kind")
                col = "#22C55E" if isinstance(tkind, str) and tkind == "slow_trap" else "#EF4444"
                self._spawn_burst(x + 0.5, y + 0.2, z + 0.5, col, vfx.scale_count(6, quality))
            elif k == EventKind.BOSS_AOE:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                radius = _safe_float(pl.get("radius"), 4.5, 0.5, 24.0)
                raw_eid = pl.get("enemy_id", "")
                eid = raw_eid if isinstance(raw_eid, str) else ""
                edef_aoe = ENEMIES.get(eid) if eid else None
                raw_col = pl.get("color")
                body_col = raw_col if isinstance(raw_col, str) and raw_col else (edef_aoe.body_color if edef_aoe is not None else None)
                raw_pat = pl.get("pattern")
                pat = raw_pat if isinstance(raw_pat, str) and raw_pat else (edef_aoe.special_pattern if edef_aoe is not None else "")
                phase = _safe_int(pl.get("phase"), 1, 1, 10)
                primary_col, accent_col, pat_family = vfx.resolve_boss_vfx_theme(eid, body_color=body_col, pattern=pat)
                self._spawn_burst(pos[0], pos[1] + 0.8, pos[2], primary_col, vfx.scale_count(16 if phase >= 3 else 14, quality))
                # 정확히 1개의 kind=="ring" (target_radius == radius) 계약 유지
                self._spawn_ring(pos[0], pos[1] + 0.16, pos[2], primary_col, radius, ttl=0.52)
                vfx.spawn_ring_vfx(
                    self.root,
                    self.particles,
                    pos[0],
                    pos[1] + 0.12,
                    pos[2],
                    accent_col,
                    max(0.8, radius * 0.72),
                    ttl=0.38,
                    kind="shockwave",
                    alpha=185,
                    inner_r=0.70,
                    max_particles=MAX_PARTICLES,
                )
                if pat_family == "aoe" or phase >= 2:
                    vfx.spawn_pillar(
                        self.root,
                        self.particles,
                        pos[0],
                        pos[1] + 0.10,
                        pos[2],
                        accent_col if phase >= 3 else primary_col,
                        height=5.2 if phase >= 3 else 4.0,
                        width=0.30 if phase >= 3 else 0.22,
                        ttl=0.45,
                        alpha=130 if phase >= 3 else 120,
                        max_particles=MAX_PARTICLES,
                    )
            elif k in (EventKind.BOSS_SPAWN, EventKind.BOSS_DEFEATED):
                pos = _safe_pos(pl.get("pos"), hero_pos)
                col = "#A855F7" if k == EventKind.BOSS_SPAWN else "#FACC15"
                self._spawn_burst(pos[0], pos[1] + 0.8, pos[2], col, vfx.scale_count(18, quality))
                self._spawn_ring(pos[0], pos[1] + 0.2, pos[2], col, 4.8 if k == EventKind.BOSS_SPAWN else 5.5, ttl=0.68)
            elif k == EventKind.TELEPORT:
                pos = _safe_pos(pl.get("target"), hero_pos)
                self._spawn_burst(pos[0], pos[1] + 0.8, pos[2], "#38E0F0", vfx.scale_count(14, quality))
                self._spawn_ring(pos[0], pos[1] + 0.18, pos[2], "#38E0F0", 2.6, ttl=0.45)
            elif k == EventKind.GRAVESTONE_RECOVERED:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                cnt = pl.get("count", 0)
                self._spawn_burst(pos[0], pos[1] + 0.7, pos[2], "#67E8F9", vfx.scale_count(14, quality))
                self._spawn_float_text(pos[0], pos[1] + 1.8, pos[2], f"+{cnt}", "#67E8F9", scale=10, ttl=1.0)
            elif k == EventKind.TROPHY_PLACED:
                ped_id = pl.get("pedestal_id")
                sdef = STRUCTURES.get(ped_id) if isinstance(ped_id, str) else None
                col_hex = sdef.color_hex if sdef is not None else "#FACC15"
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.0, hero_pos[2], col_hex, vfx.scale_count(14, quality))
                self._spawn_ring(hero_pos[0], hero_pos[1] + 0.2, hero_pos[2], col_hex, 3.8, ttl=0.6)
            elif k == EventKind.STRUCTURE_DAMAGED:
                spos = _safe_pos(pl.get("pos"), hero_pos)
                st_type = pl.get("structure_type")
                col_hex = STRUCTURES[st_type].color_hex if isinstance(st_type, str) and st_type in STRUCTURES else "#94A3B8"
                self._spawn_burst(spos[0] + 0.5, spos[1] + 0.6, spos[2] + 0.5, col_hex, vfx.scale_count(5, quality))
            elif k == EventKind.VEHICLE_RECLAIMED:
                vpos = _safe_pos(pl.get("pos"), hero_pos)
                self._spawn_burst(vpos[0], vpos[1] + 0.4, vpos[2], "#CBD5E1", vfx.scale_count(8, quality))
            elif k == EventKind.VEHICLE_TOGGLE:
                self._spawn_burst(hero_pos[0], hero_pos[1] + 0.25, hero_pos[2], "#CBD5E1", vfx.scale_count(5, quality))
            elif k == EventKind.DOOR_TOGGLE:
                x = _world_coord_or(pl.get("x"), hero_pos[0])
                y = _world_coord_or(pl.get("y"), hero_pos[1])
                z = _world_coord_or(pl.get("z"), hero_pos[2])
                self._spawn_burst(x + 0.5, y + 0.7, z + 0.5, "#B07D4F", vfx.scale_count(4, quality))
            elif k == EventKind.CRAFT_DONE:
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.0, hero_pos[2], "#38BDF8", vfx.scale_count(8, quality))
            elif k == EventKind.UPGRADE_DONE:
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.0, hero_pos[2], "#FACC15", vfx.scale_count(12, quality))
            elif k == EventKind.RAID_START:
                self._spawn_ring(hero_pos[0], hero_pos[1] + 0.2, hero_pos[2], "#EF4444", 5.5, ttl=0.65)
            elif k == EventKind.DUSK_WARNING:
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.2, hero_pos[2], "#FB923C", vfx.scale_count(6, quality))
            elif k == EventKind.STARVATION_WARNING:
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.0, hero_pos[2], "#F87171", vfx.scale_count(5, quality))

    def _spawn_burst(self, x: float, y: float, z: float, hex_col: str, count: int) -> None:
        vfx.spawn_burst(self.root, self.particles, x, y, z, hex_col, count, max_particles=MAX_PARTICLES)

    def _spawn_ring(self, x: float, y: float, z: float, hex_col: str, radius: float, ttl: float = 0.45) -> None:
        vfx.spawn_ring_vfx(
            self.root,
            self.particles,
            x,
            y,
            z,
            hex_col,
            radius,
            ttl=ttl,
            kind="ring",
            alpha=215,
            inner_r=0.78,
            max_particles=MAX_PARTICLES,
        )

    def _spawn_tracer(
        self,
        origin: tuple[float, float, float],
        target: tuple[float, float, float],
        hex_col: str,
        ttl: float = 0.20,
    ) -> None:
        vfx.spawn_tracer(self.root, self.particles, origin, target, hex_col, ttl=ttl, max_particles=MAX_PARTICLES)

    def _recycle_float_text(self, ent: Any) -> None:
        if ent is None:
            return
        pool = getattr(self, "_float_text_pool", None)
        if isinstance(pool, list) and len(pool) < MAX_FLOAT_TEXTS and not getattr(ent, "destroyed", False):
            try:
                ent.enabled = False
                pool.append(ent)
                return
            except Exception:  # noqa: BLE001
                pass
        _safe_destroy(ent)

    def _spawn_float_text(
        self,
        x: float,
        y: float,
        z: float,
        txt: str,
        hex_col: str,
        scale: int = 9,
        ttl: float = 0.80,
    ) -> None:
        if len(self.float_texts) >= MAX_FLOAT_TEXTS:
            old = self.float_texts.pop(0)
            self._recycle_float_text(old.ent)
        rgb = _hex_to_rgb255(hex_col)
        fx = _world_coord_or(x, 0.0) + random.uniform(-0.18, 0.18)
        fy = _world_coord_or(y, 0.0)
        fz = _world_coord_or(z, 0.0) + random.uniform(-0.18, 0.18)
        safe_scale = _safe_int(scale, 9, 1, 64)
        safe_ttl = _safe_float(ttl, 0.80, 0.05, 10.0)
        col = color.rgba32(rgb[0], rgb[1], rgb[2], 255)
        t = None
        pool = getattr(self, "_float_text_pool", None)
        if isinstance(pool, list):
            while pool:
                cand = pool.pop()
                if getattr(cand, "destroyed", False):
                    continue
                if getattr(cand, "parent", None) is not self.root:
                    _safe_destroy(cand)
                    continue
                t = cand
                break
        if t is not None:
            t.text = txt
            t.position = (fx, fy, fz)
            t.scale = safe_scale
            t.color = col
            t.enabled = True
        else:
            t = Text(
                text=txt,
                parent=self.root,
                position=(fx, fy, fz),
                scale=safe_scale,
                color=col,
                billboard=True,
                unlit=True,
            )
        self.float_texts.append(_FloatingText(t, safe_ttl, rgb, pos=(fx, fy, fz)))

    def _hide_weapon_parts(self) -> None:
        for attr in ("_weapon_guard", "_weapon_head", "_weapon_tip", "_weapon_arc_top", "_weapon_arc_bot"):
            part = getattr(self, attr, None)
            if part is not None:
                part.enabled = False

    def _update_hero_weapon(self, sim: SimulationEngine) -> None:
        """활성 핫바 아이템 또는 유효 장착 무기 기준으로 실루엣과 색상을 갱신한다."""
        if getattr(getattr(self, "hero", None), "_glb_rig", None) is not None or getattr(self, "_weapon_blade", None) is None:
            return
        active_fn = getattr(sim, "active_item_stack", None)
        active = None
        if callable(active_fn):
            try:
                active = active_fn()
            except (TypeError, AttributeError, ValueError):
                active = None
        display_id: str | None = None
        active_iid = getattr(active, "item_id", None) if active is not None else None
        if isinstance(active_iid, str) and active_iid in ITEMS:
            display_id = active_iid
        else:
            eff_fn = getattr(sim, "effective_weapon_id", None)
            eff_wid = None
            if callable(eff_fn):
                try:
                    eff_wid = eff_fn()
                except (TypeError, AttributeError, ValueError):
                    eff_wid = None
            if isinstance(eff_wid, str) and eff_wid in ITEMS:
                display_id = eff_wid

        if display_id == getattr(self, "_last_weapon_sig", None) and display_id == self._last_weapon_id:
            return
        self._last_weapon_id = display_id
        self._last_weapon_sig = display_id
        self._hide_weapon_parts()
        if display_id is None:
            self._weapon_blade.enabled = False
            self._weapon_blade.color = color.hex(_DEFAULT_WEAPON_HEX)
            return

        idef = ITEMS[display_id]
        col = color.hex(idef.color_hex)
        self._weapon_blade.enabled = True
        self._weapon_blade.color = col
        kind = idef.kind
        wclass = getattr(idef, "weapon_class", None)

        if kind == "weapon_sword" or wclass in ("sword", "greatsword", "dagger"):
            if wclass == "greatsword":
                self._weapon_blade.scale = (0.14, 0.22, 1.44)
                self._weapon_blade.position = (0, 0, 0.72)
                self._weapon_guard.enabled = True
                self._weapon_guard.scale = (0.48, 0.12, 0.12)
                self._weapon_guard.color = color.hex("#94A3B8")
            elif wclass == "dagger":
                self._weapon_blade.scale = (0.07, 0.10, 0.68)
                self._weapon_blade.position = (0, 0, 0.34)
                self._weapon_guard.enabled = True
                self._weapon_guard.scale = (0.24, 0.08, 0.08)
                self._weapon_guard.color = color.hex("#94A3B8")
            else:
                self._weapon_blade.scale = (0.10, 0.16, 1.12)
                self._weapon_blade.position = (0, 0, 0.56)
                self._weapon_guard.enabled = True
                self._weapon_guard.scale = (0.34, 0.10, 0.10)
                self._weapon_guard.color = color.hex("#94A3B8")
        elif kind == "weapon_axe":
            self._weapon_blade.scale = (0.08, 0.08, 0.96)
            self._weapon_blade.position = (0, 0, 0.46)
            self._weapon_blade.color = color.hex("#78350F")
            self._weapon_head.enabled = True
            self._weapon_head.scale = (0.28, 0.34, 0.24)
            self._weapon_head.position = (0.12, 0, 0.80)
            self._weapon_head.color = col
        elif kind == "weapon_bow":
            self._weapon_blade.scale = (0.07, 0.38, 0.08)
            self._weapon_blade.position = (0, 0, 0.36)
            self._weapon_arc_top.enabled = True
            self._weapon_arc_bot.enabled = True
            self._weapon_arc_top.color = col
            self._weapon_arc_bot.color = col
        elif kind == "weapon_staff":
            self._weapon_blade.scale = (0.07, 0.07, 1.18)
            self._weapon_blade.position = (0, 0, 0.52)
            self._weapon_blade.color = color.hex("#6D28D9")
            self._weapon_tip.enabled = True
            self._weapon_tip.scale = (0.24, 0.24, 0.24)
            self._weapon_tip.position = (0, 0, 1.12)
            self._weapon_tip.color = col
        elif kind == "tool_pickaxe":
            self._weapon_blade.scale = (0.08, 0.08, 0.92)
            self._weapon_blade.position = (0, 0, 0.46)
            self._weapon_blade.color = color.hex("#78350F")
            self._weapon_head.enabled = True
            self._weapon_head.scale = (0.56, 0.14, 0.16)
            self._weapon_head.position = (0, 0, 0.88)
            self._weapon_head.color = col
        elif kind == "tool_hoe":
            self._weapon_blade.scale = (0.07, 0.07, 0.92)
            self._weapon_blade.position = (0, 0, 0.46)
            self._weapon_blade.color = color.hex("#78350F")
            self._weapon_head.enabled = True
            self._weapon_head.scale = (0.14, 0.28, 0.16)
            self._weapon_head.position = (0, -0.10, 0.90)
            self._weapon_head.color = col
        elif kind == "tool_fishing":
            self._weapon_blade.scale = (0.05, 0.05, 1.38)
            self._weapon_blade.position = (0, 0.10, 0.68)
            self._weapon_blade.color = color.hex("#92400E")
            self._weapon_tip.enabled = True
            self._weapon_tip.scale = (0.09, 0.09, 0.09)
            self._weapon_tip.position = (0, 0.14, 1.38)
            self._weapon_tip.color = col
        else:
            self._weapon_blade.scale = (0.26, 0.26, 0.26)
            self._weapon_blade.position = (0, 0, 0.34)

    def _update_hero_armor(self, sim: SimulationEngine) -> None:
        """장착 중인 방어구·투구·망토 색상과 128×128 텍스처를 몸통·어깨 패드·팔 소매에 반영한다."""
        if getattr(getattr(self, "hero", None), "_glb_rig", None) is not None or getattr(self, "_hero_torso", None) is None:
            return
        inv = getattr(sim, "inventory", None)
        eq = getattr(inv, "equipment", None) if inv is not None else None
        armor_stack = (eq.get("body") or eq.get("armor")) if isinstance(eq, dict) else None
        head_stack = eq.get("head") if isinstance(eq, dict) else None
        cloak_stack = eq.get("offhand") if isinstance(eq, dict) else None
        armor_iid = getattr(armor_stack, "item_id", None) if armor_stack is not None else None
        head_iid = getattr(head_stack, "item_id", None) if head_stack is not None else None
        cloak_iid = getattr(cloak_stack, "item_id", None) if cloak_stack is not None else None
        armor_id = armor_iid if isinstance(armor_iid, str) and armor_iid in ITEMS else None
        head_id = head_iid if isinstance(head_iid, str) and head_iid in ITEMS else None
        cloak_id = cloak_iid if isinstance(cloak_iid, str) and cloak_iid in ITEMS else None
        armor_sig = (armor_id, head_id, cloak_id)
        if armor_sig == getattr(self, "_last_armor_sig", object()):
            return
        self._last_armor_sig = armor_sig
        armor_hex = ITEMS[armor_id].color_hex if armor_id is not None else _DEFAULT_ARMOR_HEX
        head_hex = ITEMS[head_id].color_hex if head_id is not None else None
        cloak_hex = ITEMS[cloak_id].color_hex if cloak_id is not None else None
        hero_tex = resolve_hero_texture_128(armor_hex, head_hex=head_hex, cloak_hex=cloak_hex)
        if armor_id is not None:
            acol = color.hex(armor_hex)
            self._hero_torso.color = acol
            self._hero_shoulder_l.enabled = True
            self._hero_shoulder_r.enabled = True
            self._hero_shoulder_l.color = acol
            self._hero_shoulder_r.color = acol
            self._hero_sleeve_l.color = acol
            self._hero_sleeve_r.color = acol
        else:
            base = color.hex(_DEFAULT_ARMOR_HEX)
            self._hero_torso.color = base
            self._hero_shoulder_l.enabled = False
            self._hero_shoulder_r.enabled = False
            self._hero_sleeve_l.color = base
            self._hero_sleeve_r.color = base
        if hero_tex is not None:
            _apply_texture_safe(self._hero_torso, hero_tex)
            _apply_texture_safe(self._hero_shoulder_l, hero_tex)
            _apply_texture_safe(self._hero_shoulder_r, hero_tex)
            _apply_texture_safe(self._hero_sleeve_l, hero_tex)
            _apply_texture_safe(self._hero_sleeve_r, hero_tex)

    def _preview_range_spec(self, sim: SimulationEngine) -> tuple[float, tuple[int, int, int]] | None:
        """건축 고스트 프리뷰 시 표시할 포탑·함정·모닥불 효과 반경을 반환한다."""
        active_fn = getattr(sim, "active_item_stack", None)
        active = None
        if callable(active_fn):
            try:
                active = active_fn()
            except (TypeError, AttributeError, ValueError):
                active = None
        active_iid = getattr(active, "item_id", None) if active is not None else None
        if not isinstance(active_iid, str) or active_iid not in ITEMS:
            return None
        stype = ITEMS[active_iid].place_structure
        if stype == "arrow_turret":
            return (STRUCTURES["arrow_turret"].turret_range, (56, 189, 248))
        if stype == "frost_turret":
            return (STRUCTURES["frost_turret"].turret_range, (125, 211, 252))
        if stype == "flame_turret":
            return (STRUCTURES["flame_turret"].turret_range, (249, 115, 22))
        if stype == "crystal_turret":
            return (STRUCTURES["crystal_turret"].turret_range, (168, 85, 247))
        if stype == "spike_trap":
            return (STRUCTURES["spike_trap"].trap_range, (248, 113, 113))
        if stype == "slow_trap":
            return (STRUCTURES["slow_trap"].trap_range, (74, 222, 128))
        if stype == "poison_trap":
            return (STRUCTURES["poison_trap"].trap_range, (34, 197, 94))
        if stype == "flame_trap":
            return (STRUCTURES["flame_trap"].trap_range, (234, 88, 12))
        if stype == "bear_trap":
            return (STRUCTURES["bear_trap"].trap_range, (148, 163, 184))
        if stype == "campfire":
            return (STATION_RADIUS, (251, 146, 60))
        return None

    def _layout_range_ring(self, radius: float) -> None:
        """반경 변화와 무관하게 일정한 두께(0.06)로 4개 테두리 막대를 배치한다."""
        r = _safe_float(radius, 0.5, 0.05, 100.0)
        t = self._range_ring_thickness
        span = r * 2.0 + t
        n_bar, s_bar, e_bar, w_bar = self._range_ring_bars
        n_bar.position = (0.0, 0.0, r)
        n_bar.scale = (span, t, t)
        s_bar.position = (0.0, 0.0, -r)
        s_bar.scale = (span, t, t)
        e_bar.position = (r, 0.0, 0.0)
        e_bar.scale = (t, t, span)
        w_bar.position = (-r, 0.0, 0.0)
        w_bar.scale = (t, t, span)

    def _sync_mining_crack_overlay(self, p: Any) -> None:
        """채굴 대상 블록 위에 진행도 비례 균열 오버레이를 갱신한다."""
        mt = _safe_int_triple(getattr(p, "mining_target", None))
        needed = _safe_float(getattr(p, "mining_needed", 0.0), 0.0, 0.0, 1e5)
        prog = _safe_float(getattr(p, "mining_progress", 0.0), 0.0, 0.0, 1e5)
        if mt is None or needed <= 1e-4 or prog <= 0.0:
            self._hide_mining_cracks()
            return

        ratio = max(0.0, min(1.0, prog / needed))
        mx, my, mz = mt
        self._mining_crack_root.enabled = True
        self._mining_crack_root.position = (mx + 0.5, my + 0.5, mz + 0.5)

        self._mining_crack_shell.enabled = True
        shell_alpha = _clamp_byte(42.0 + 135.0 * ratio)
        shell_scale = 1.034 + 0.014 * ratio
        self._mining_crack_shell.scale = (shell_scale, shell_scale, shell_scale)
        self._mining_crack_shell.color = color.rgba32(15, 23, 42, shell_alpha)

        bar_len = 0.28 + 0.70 * ratio
        bar_thick = 0.055 + 0.045 * ratio
        bar_alpha = _clamp_byte(120.0 + 130.0 * ratio)
        bar_col = color.rgba32(8, 12, 22, bar_alpha)
        for idx, bar in enumerate(self._mining_crack_bars):
            active = ratio >= idx * 0.22
            bar.enabled = active
            if not active:
                continue
            bar.color = bar_col
            if idx < 2:
                bar.scale = (bar_len, bar_thick, 0.022)
            else:
                bar.scale = (0.022, bar_thick, bar_len)

    def _animate_monster_parts(self, ent: Entity, mob: MonsterEntity, play_t: float) -> None:
        """몬스터·보스 원형별 다관절(슬라임 젤·고블린/골렘 사지·늑대 질주/꼬리·수정 공전) 모션을 갱신한다."""
        parts = getattr(ent, "_anim_parts", None)
        if not isinstance(parts, dict):
            return
        style = parts.get("style", "")
        mob_vel = getattr(mob, "vel", None)
        vx = _safe_float(getattr(mob_vel, "x", 0.0), 0.0, -1e4, 1e4) if mob_vel is not None else 0.0
        vy = _safe_float(getattr(mob_vel, "y", 0.0), 0.0, -1e4, 1e4) if mob_vel is not None else 0.0
        vz = _safe_float(getattr(mob_vel, "z", 0.0), 0.0, -1e4, 1e4) if mob_vel is not None else 0.0
        hspd = math.hypot(vx, vz)
        if not math.isfinite(hspd):
            hspd = 0.0
        windup = _safe_float(getattr(mob, "attack_windup", 0.0), 0.0, 0.0, 1.0)
        raw_eid = getattr(mob, "entity_id", "")
        phase_off = (hash(raw_eid) & 255) * 0.05 if isinstance(raw_eid, str) else 0.0

        mob_rig = getattr(ent, "_glb_rig", None)
        if mob_rig is not None:
            hp_val = _finite_or(getattr(mob, "hp", 1.0), 1.0)
            hurt_t = _safe_float(getattr(mob, "hurt_flash", 0.0), 0.0, 0.0, 1e4)
            if hp_val <= 0.0:
                m_state = "die"
            elif hurt_t > 0.0:
                m_state = "hurt"
            elif windup > 0.05:
                m_state = "attack"
            elif hspd > 0.25:
                m_state = "walk"
            else:
                m_state = "idle"
            wbob = 0.05 * abs(math.sin(play_t * 8.0 + phase_off)) if m_state == "walk" else 0.0
            _play_glb_rig_state(mob_rig, m_state, play_t, phase_off, walk_bob=wbob)
            return

        if style == "slime":
            body = getattr(ent, "_body", None)
            base_sxz = _safe_float(parts.get("base_sxz", 0.86), 0.86, 0.2, 10.0)
            base_sy = _safe_float(parts.get("base_sy", 0.68), 0.68, 0.2, 10.0)
            nuc_y = _safe_float(parts.get("nuc_y", 0.32), 0.32, 0.1, 10.0)
            if body is not None:
                stretch = max(-0.18, min(0.24, vy * 0.045)) + 0.05 * math.sin(play_t * 5.0 + phase_off)
                sy = max(base_sy * 0.72, base_sy * (1.0 + stretch))
                sxz = base_sxz / math.sqrt(max(0.55, sy / base_sy))
                body.scale = (sxz, sy, sxz)
            nuc = parts.get("nucleus")
            if nuc is not None:
                nuc.position = (0.0, nuc_y + 0.06 * math.sin(play_t * 6.0 + phase_off), 0.0)
                nuc.rotation_y = (play_t * 65.0) % 360.0

        elif style == "bat":
            flap = math.sin(play_t * 16.0 + phase_off) * 42.0
            wing_l = parts.get("wing_l")
            wing_r = parts.get("wing_r")
            if wing_l is not None:
                wing_l.rotation_z = flap
            if wing_r is not None:
                wing_r.rotation_z = -flap

        elif style == "spider":
            amp = min(28.0, hspd * 7.5) if hspd > 0.15 else 3.0
            legs_l = parts.get("legs_l")
            legs_r = parts.get("legs_r")
            if isinstance(legs_l, tuple):
                for idx, leg in enumerate(legs_l):
                    leg.rotation_y = math.sin(play_t * 13.0 + phase_off + idx * 1.4) * amp
            if isinstance(legs_r, tuple):
                for idx, leg in enumerate(legs_r):
                    leg.rotation_y = -math.sin(play_t * 13.0 + phase_off + idx * 1.4 + 0.7) * amp

        elif style == "biped":
            amp = min(38.0, hspd * 9.5) if hspd > 0.2 else 4.0
            sw = math.sin(play_t * 10.0 + phase_off) * amp
            leg_l = parts.get("leg_l")
            leg_r = parts.get("leg_r")
            arm_l = parts.get("arm_l")
            arm_r = parts.get("arm_r")
            if leg_l is not None:
                leg_l.rotation_x = sw
            if leg_r is not None:
                leg_r.rotation_x = -sw
            if arm_l is not None:
                arm_l.rotation_x = -sw * 0.85
            if arm_r is not None:
                arm_r.rotation_x = (-85.0 * windup) if windup > 0.05 else (sw * 0.85)

        elif style == "quadruped":
            legs = parts.get("legs_4")
            amp = min(42.0, hspd * 8.5) if hspd > 0.2 else 3.0
            sw = math.sin(play_t * 12.0 + phase_off) * amp
            if isinstance(legs, tuple) and len(legs) == 4:
                legs[0].rotation_x = sw
                legs[1].rotation_x = -sw
                legs[2].rotation_x = -sw
                legs[3].rotation_x = sw
            tail = parts.get("tail")
            if tail is not None:
                tail.rotation_y = math.sin(play_t * (11.0 if hspd > 0.3 else 5.0) + phase_off) * 26.0

        elif style in ("heavy", "boss_heavy"):
            amp = min(26.0, hspd * 7.5) if hspd > 0.15 else 2.0
            sw = math.sin(play_t * 5.5 + phase_off) * amp
            leg_l = parts.get("leg_l")
            leg_r = parts.get("leg_r")
            arm_l = parts.get("arm_l")
            arm_r = parts.get("arm_r")
            if leg_l is not None:
                leg_l.rotation_x = sw
            if leg_r is not None:
                leg_r.rotation_x = -sw
            if windup > 0.05:
                raise_ang = -105.0 * windup
                if arm_l is not None:
                    arm_l.rotation_x = raise_ang
                if arm_r is not None:
                    arm_r.rotation_x = raise_ang
            else:
                if arm_l is not None:
                    arm_l.rotation_x = -sw * 0.8
                if arm_r is not None:
                    arm_r.rotation_x = sw * 0.8
            halo = parts.get("halo")
            if halo is not None:
                halo.rotation_y = (-play_t * 55.0) % 360.0

        elif style in ("wisp", "boss_hover"):
            orbit_root = parts.get("orbit_root")
            if orbit_root is not None:
                boss_phase = _safe_int(getattr(mob, "boss_phase", 1), 1, 0, 10)
                speed = 135.0 if (style == "boss_hover" and boss_phase >= 2) else 95.0
                orbit_root.rotation_y = (play_t * speed + phase_off * 40.0) % 360.0
            halo = parts.get("halo")
            if halo is not None:
                halo.rotation_y = (-play_t * 55.0) % 360.0
            wing_l = parts.get("wing_l")
            wing_r = parts.get("wing_r")
            if wing_l is not None or wing_r is not None:
                flap = math.sin(play_t * 6.5 + phase_off) * 24.0
                if wing_l is not None:
                    wing_l.rotation_z = flap
                if wing_r is not None:
                    wing_r.rotation_z = -flap
            tail = parts.get("tail")
            if tail is not None:
                tail.rotation_y = math.sin(play_t * 4.5 + phase_off) * 18.0
            arm_r = parts.get("arm_r")
            if arm_r is not None:
                arm_r.rotation_x = (-85.0 * windup) if windup > 0.05 else (math.sin(play_t * 4.0 + phase_off) * 12.0)

        mythic_ring = parts.get("mythic_ring")
        if mythic_ring is not None:
            mythic_ring.rotation_y = (play_t * 42.0 + phase_off * 30.0) % 360.0

    def _sync_boss_telegraph(
        self,
        mob: MonsterEntity,
        mx: float,
        ground_y: float,
        mz: float,
        play_t: float,
        *,
        pos_valid: bool = True,
    ) -> None:
        """보스 AoE 예고 타이머 활성 시 지면 펄스 예고 링 및 수직 차징 광휘를 표시·갱신하고 종료 시 해제한다."""
        mob_eid = getattr(mob, "entity_id", None)
        if not isinstance(mob_eid, str) or not mob_eid:
            return
        tel_t = _safe_float(getattr(mob, "telegraph_timer", 0.0), 0.0, 0.0, 30.0)
        tel_r = _safe_float(getattr(mob, "telegraph_radius", 0.0), 0.0, 0.0, 24.0)
        entry = self._telegraph_nodes.get(mob_eid)
        beacons = getattr(self, "_telegraph_beacons", None)
        beacon = beacons.get(mob_eid) if isinstance(beacons, dict) else None

        if pos_valid and tel_t > 0.0 and tel_r > 0.1:
            raw_enemy_id = getattr(mob, "enemy_id", "")
            enemy_id = raw_enemy_id if isinstance(raw_enemy_id, str) else ""
            edef = ENEMIES.get(enemy_id) if enemy_id else None
            primary_col, accent_col, pat_family = vfx.resolve_boss_vfx_theme(
                enemy_id,
                body_color=edef.body_color if edef is not None else None,
                pattern=edef.special_pattern if edef is not None else "",
            )
            p_rgb = _hex_to_rgb255(primary_col)
            a_rgb = _hex_to_rgb255(accent_col)
            if pat_family == "charge":
                outer_rgb = (
                    _clamp_byte(p_rgb[0] * 0.55 + 251.0 * 0.45),
                    _clamp_byte(p_rgb[1] * 0.55 + 146.0 * 0.45),
                    _clamp_byte(p_rgb[2] * 0.55 + 60.0 * 0.45),
                )
                pulse_rate = 18.0
            elif pat_family == "projectile":
                outer_rgb = (
                    _clamp_byte(p_rgb[0] * 0.65 + 103.0 * 0.35),
                    _clamp_byte(p_rgb[1] * 0.65 + 232.0 * 0.35),
                    _clamp_byte(p_rgb[2] * 0.65 + 249.0 * 0.35),
                )
                pulse_rate = 16.0
            else:
                outer_rgb = p_rgb
                pulse_rate = 14.0

            if entry is None:
                outer_mesh = build_ring_mesh(16, inner_r=0.70, outer_r=1.0)
                inner_mesh = build_ring_mesh(16, inner_r=0.08, outer_r=1.0)
                is_quad = outer_mesh == "quad"
                outer = Entity(
                    parent=self.root,
                    name=f"boss_telegraph_outer_{mob_eid}",
                    model=outer_mesh,
                    rotation_x=90.0 if is_quad else 0.0,
                    color=color.rgba32(outer_rgb[0], outer_rgb[1], outer_rgb[2], 225),
                    unlit=True,
                    double_sided=True,
                )
                apply_additive_blend(outer)
                _set_depth_offset_safe(outer, 2)
                inner = Entity(
                    parent=self.root,
                    name=f"boss_telegraph_inner_{mob_eid}",
                    model=inner_mesh,
                    rotation_x=90.0 if is_quad else 0.0,
                    color=color.rgba32(a_rgb[0], a_rgb[1], a_rgb[2], 145),
                    unlit=True,
                    double_sided=True,
                )
                apply_additive_blend(inner)
                _set_depth_offset_safe(inner, 3)
                entry = (outer, inner, is_quad)
                self._telegraph_nodes[mob_eid] = entry

            if isinstance(beacons, dict) and beacon is None:
                beacon = Entity(
                    parent=self.root,
                    name=f"boss_telegraph_beacon_{mob_eid}",
                    model="cube",
                    color=color.rgba32(a_rgb[0], a_rgb[1], a_rgb[2], 110),
                    scale=(0.35, 3.8, 0.35),
                    unlit=True,
                    double_sided=True,
                )
                apply_additive_blend(beacon)
                _set_depth_offset_safe(beacon, 2)
                beacons[mob_eid] = beacon

            outer, inner, is_quad = entry
            outer.enabled = True
            inner.enabled = True
            my = _world_coord_or(getattr(getattr(mob, "pos", None), "y", ground_y), ground_y)
            gy = max(ground_y + 0.16, my + 0.05) if (my - ground_y) < 1.5 else (ground_y + 0.16)
            outer.position = (mx, gy, mz)
            inner.position = (mx, gy + 0.012, mz)

            pulse = 0.5 + 0.5 * math.sin(play_t * pulse_rate)
            windup = _safe_float(getattr(mob, "attack_windup", 0.0), 0.0, 0.0, 1.0)
            fill_frac = max(0.20, min(1.0, windup if windup > 0.05 else (0.35 + 0.55 * pulse)))
            inner_r = tel_r * fill_frac

            if is_quad:
                outer.scale = (tel_r, tel_r, 1.0)
                inner.scale = (inner_r, inner_r, 1.0)
            else:
                outer.scale = (tel_r, 1.0, tel_r)
                inner.scale = (inner_r, 1.0, inner_r)

            outer.color = color.rgba32(outer_rgb[0], outer_rgb[1], outer_rgb[2], _clamp_byte(195.0 + 55.0 * pulse))
            inner.color = color.rgba32(a_rgb[0], a_rgb[1], a_rgb[2], _clamp_byte(95.0 + 90.0 * fill_frac))
            if beacon is not None:
                beacon.enabled = True
                bh = 3.2 + 2.4 * fill_frac
                bw = 0.24 + 0.28 * pulse
                beacon.position = (mx, gy + bh * 0.5, mz)
                beacon.scale = (bw, bh, bw)
                beacon.color = color.rgba32(a_rgb[0], a_rgb[1], a_rgb[2], _clamp_byte(70.0 + 95.0 * fill_frac))
        else:
            if entry is not None:
                outer, inner, _ = entry
                outer.enabled = False
                inner.enabled = False
            if beacon is not None:
                beacon.enabled = False

    def _sync_npcs(
        self,
        sim: SimulationEngine,
        world: Any,
        px: float,
        py: float,
        pz: float,
        play_t: float,
        phys_dt: float,
    ) -> None:
        """거점 우호 NPC 모델·접지 그림자·호흡/엠블럼·근접 시선 회전·거리 게이팅 이름표를 동기화한다."""
        root = getattr(self, "root", None)
        npc_nodes = getattr(self, "npc_nodes", None)
        npc_shadows = getattr(self, "_npc_shadows", None)
        if root is None or not isinstance(npc_nodes, dict) or not isinstance(npc_shadows, dict):
            return
        play_t = _safe_time(play_t)
        phys_dt = min(_safe_dt(phys_dt), 0.25)
        px = _world_coord_or(px, 0.0)
        py = _world_coord_or(py, 0.0)
        pz = _world_coord_or(pz, 0.0)
        shadow_tex = getattr(self, "_shadow_tex", None)
        sh_cache = getattr(self, "_shadow_ground_cache", None)

        raw_npcs = getattr(sim, "npcs", None)
        if isinstance(raw_npcs, dict):
            npc_iter: Any = raw_npcs.values()
        elif isinstance(raw_npcs, (list, tuple)):
            npc_iter = raw_npcs
        else:
            npc_iter = ()

        is_loaded_fn = getattr(world, "is_chunk_loaded_at", None)
        check_loaded = callable(is_loaded_fn)
        active_npcs: dict[str, tuple[Any, float, float, float, float]] = {}
        for npc in npc_iter:
            if npc is None:
                continue
            nid = getattr(npc, "npc_id", None)
            if not isinstance(nid, str) or not nid:
                continue
            n_pos = getattr(npc, "pos", None)
            if n_pos is not None:
                if not _is_finite_vec3(n_pos):
                    continue
                nx, ny, nz = float(n_pos.x), float(n_pos.y), float(n_pos.z)
            else:
                ox = _world_coord_opt(getattr(npc, "x", None))
                oy = _world_coord_opt(getattr(npc, "y", None))
                oz = _world_coord_opt(getattr(npc, "z", None))
                if ox is None or oy is None or oz is None:
                    continue
                nx, ny, nz = ox, oy, oz
            dist_xz = math.hypot(px - nx, pz - nz)
            if not math.isfinite(dist_xz) or dist_xz > _NPC_RENDER_RADIUS:
                continue
            if check_loaded and not is_loaded_fn(nx, nz):
                continue
            active_npcs[nid] = (npc, nx, ny, nz, dist_xz)

        for nid in list(npc_nodes.keys()):
            if nid not in active_npcs:
                _safe_destroy(npc_nodes.pop(nid))
                _safe_destroy(npc_shadows.pop(nid, None))
                if isinstance(sh_cache, dict):
                    sh_cache.pop(("npc", nid), None)
        for nid in list(npc_shadows.keys()):
            if nid not in active_npcs:
                _safe_destroy(npc_shadows.pop(nid))
                if isinstance(sh_cache, dict):
                    sh_cache.pop(("npc", nid), None)

        for nid, (npc, nx, ny, nz, dist_xz) in active_npcs.items():
            raw_role = getattr(npc, "role", "villager")
            norm_role = raw_role.strip().lower() if isinstance(raw_role, str) else "villager"
            canonical_role = norm_role if norm_role in _VALID_NPC_ROLES else "villager"

            ent = npc_nodes.get(nid)
            if ent is not None and getattr(ent, "_npc_role", None) != canonical_role:
                _safe_destroy(ent)
                ent = None
            if ent is None:
                init_yaw = _safe_angle_deg(getattr(npc, "yaw", 0.0), 0.0)
                npc_root = Entity(
                    parent=root,
                    name=f"npc_{nid}" if nid else f"npc_{canonical_role}",
                    position=(nx, ny, nz),
                    scale=(1.0, 1.0, 1.0),
                    rotation_y=init_yaw,
                )
                npc_rig = _try_build_glb_rig("npc", nid, parent=npc_root)
                if npc_rig is None:
                    npc_rig = _try_build_glb_rig("npc", canonical_role, parent=npc_root)
                if npc_rig is not None:
                    npc_root._glb_rig = npc_rig  # type: ignore[attr-defined]
                    npc_root._npc_id = nid  # type: ignore[attr-defined]
                    npc_root._npc_role = canonical_role  # type: ignore[attr-defined]
                    npc_root._base_yaw = init_yaw  # type: ignore[attr-defined]
                    npc_root._body = getattr(npc_rig, "root", None) or npc_root  # type: ignore[attr-defined]
                    npc_root._torso = None  # type: ignore[attr-defined]
                    npc_root._torso_base_scale = None  # type: ignore[attr-defined]
                    npc_root._head = None  # type: ignore[attr-defined]
                    npc_root._emblem = None  # type: ignore[attr-defined]
                    npc_root._nameplate = _attach_npc_nameplate(npc_root, npc, canonical_role)  # type: ignore[attr-defined]
                    npc_root._anim_parts = {"style": "glb", "role": canonical_role}  # type: ignore[attr-defined]
                    ent = npc_root
                else:
                    ent = build_npc_model(root, npc, init_pos=(nx, ny, nz), existing_root=npc_root)
                    ent._glb_rig = None  # type: ignore[attr-defined]
                npc_nodes[nid] = ent

            nsh = npc_shadows.get(nid)
            if nsh is None:
                nsh = build_contact_shadow_entity(
                    root,
                    shadow_tex,
                    radius=0.48,
                    alpha=165,
                    name=f"npc_shadow_{nid}",
                )
                npc_shadows[nid] = nsh

            ent.enabled = True
            ent.position = (nx, ny, nz)
            npc_gy = self._cached_ground_y(("npc", nid), world, nx, ny, nz)
            _update_world_shadow(nsh, nx, ny, nz, npc_gy, base_radius=0.48, base_alpha=165)

            base_yaw = _safe_angle_deg(getattr(npc, "yaw", None), getattr(ent, "_base_yaw", 0.0))
            ent._base_yaw = base_yaw  # type: ignore[attr-defined]
            cur_yaw = _safe_angle_deg(getattr(ent, "rotation_y", base_yaw), base_yaw)
            if dist_xz <= _NPC_TURN_RADIUS and dist_xz > 1e-4:
                target_yaw = math.degrees(math.atan2(px - nx, pz - nz))
            else:
                target_yaw = base_yaw
            delta = ((target_yaw - cur_yaw + 180.0) % 360.0) - 180.0
            turn_alpha = min(1.0, phys_dt * 7.5) if phys_dt > 0.0 else 0.0
            ent.rotation_y = _safe_angle_deg(cur_yaw + delta * turn_alpha, base_yaw)

            # 호흡(자식 torso 스케일만 변조해 root.scale 및 빌보드 이름표 왜곡 방지)·팔 흔들림·부유 엠블럼
            phase_off = (sum(ord(ch) for ch in nid) & 255) * 0.07
            npc_rig = getattr(ent, "_glb_rig", None)
            if npc_rig is not None:
                _play_glb_rig_state(npc_rig, "idle", play_t, phase_off)
            else:
                torso = getattr(ent, "_torso", None)
                t_base = getattr(ent, "_torso_base_scale", None)
                if torso is not None and isinstance(t_base, tuple) and len(t_base) == 3:
                    breath = 1.0 + 0.024 * math.sin(play_t * 2.4 + phase_off)
                    torso.scale = (t_base[0], t_base[1] * breath, t_base[2])

                parts = getattr(ent, "_anim_parts", None)
                if isinstance(parts, dict):
                    arm_sw = math.sin(play_t * 2.4 + phase_off) * 3.0
                    arm_l = parts.get("arm_l")
                    arm_r = parts.get("arm_r")
                    if arm_l is not None:
                        arm_l.rotation_x = arm_sw
                    if arm_r is not None:
                        arm_r.rotation_x = (arm_sw * 0.3) if canonical_role == "guard" else -arm_sw
                    emblem = parts.get("emblem") or getattr(ent, "_emblem", None)
                    emblem_base_y = _safe_float(
                        parts.get("emblem_base_y", getattr(ent, "_emblem_base_y", 2.08)),
                        2.08,
                        0.5,
                        5.0,
                    )
                    emblem_spin = _safe_float(parts.get("emblem_spin", 45.0), 45.0, 0.0, 360.0)
                    if emblem is not None:
                        bob = 0.08 * math.sin(play_t * 3.2 + phase_off)
                        emblem.position = (0.0, emblem_base_y + bob, 0.0)
                        emblem.rotation_y = (play_t * emblem_spin + phase_off * 40.0) % 360.0

            nameplate = getattr(ent, "_nameplate", None)
            if nameplate is not None:
                nameplate.enabled = dist_xz <= _NPC_NAMEPLATE_RADIUS

    def sync(
        self,
        sim: SimulationEngine,
        dt: float,
        target_block: tuple[int, int, int] | None,
        place_block: tuple[int, int, int] | None,
    ) -> None:
        """용사·몬스터·보스·탈것·투사체·드랍·접지 그림자·낚싯줄·균열·파티클을 갱신한다."""
        if sim is None or not getattr(self, "_initialized", False):
            return
        p = getattr(sim, "player", None)
        if p is None:
            return

        safe_dt = _safe_dt(dt)
        phys_dt = min(safe_dt, 0.25)
        play_t = _safe_time(getattr(sim, "play_seconds", 0.0))
        world = getattr(sim, "world", None)
        self._last_world = world

        raw_vehicles = getattr(sim, "vehicles", None)
        vehicles = raw_vehicles if isinstance(raw_vehicles, dict) else {}
        monsters = _safe_list(getattr(sim, "monsters", None))
        projectiles = _safe_list(getattr(sim, "projectiles", None))
        drops = _safe_list(getattr(sim, "drops", None))
        fishing = getattr(sim, "fishing", None)

        self.hero.enabled = True
        riding_vid = getattr(p, "riding_vehicle_id", None)
        riding_veh = vehicles.get(riding_vid) if isinstance(riding_vid, str) and riding_vid else None
        hero_y_offset = -0.06 if riding_veh is not None else 0.0
        p_pos = getattr(p, "pos", None)
        prev_hx = _world_coord_or(getattr(self.hero, "x", 0.0), 0.0)
        prev_hy = _world_coord_or(getattr(self.hero, "y", 0.0), 0.0)
        prev_hz = _world_coord_or(getattr(self.hero, "z", 0.0), 0.0)
        px = _world_coord_or(getattr(p_pos, "x", None), prev_hx)
        py = _world_coord_or(getattr(p_pos, "y", None), prev_hy)
        pz = _world_coord_or(getattr(p_pos, "z", None), prev_hz)
        self.hero.position = (px, py + hero_y_offset, pz)

        fx = _finite_opt(getattr(p, "facing_x", None))
        fz = _finite_opt(getattr(p, "facing_z", None))
        if fx is not None and fz is not None:
            yaw = math.degrees(math.atan2(fx, fz))
        else:
            yaw = _safe_angle_deg(getattr(self.hero, "rotation_y", 0.0), 0.0)
        yaw = _safe_angle_deg(yaw, 0.0)
        self.hero.rotation_y = yaw

        # 방어구 외형 및 무기/도구 실루엣
        self._update_hero_armor(sim)
        self._update_hero_weapon(sim)

        hero_rig = getattr(self.hero, "_glb_rig", None)
        if hero_rig is not None:
            if self._swing_timer > 0.0:
                self._swing_timer = max(0.0, self._swing_timer - safe_dt)
            p_vel = getattr(p, "vel", None)
            vx = _safe_float(getattr(p_vel, "x", 0.0), 0.0, -1e4, 1e4) if p_vel is not None else 0.0
            vz = _safe_float(getattr(p_vel, "z", 0.0), 0.0, -1e4, 1e4) if p_vel is not None else 0.0
            spd = math.hypot(vx, vz)
            if riding_veh is None and math.isfinite(spd) and spd > 0.3:
                step = safe_dt * spd * 2.2
                if math.isfinite(step):
                    self._walk_phase = (self._walk_phase + step) % (2.0 * math.tau)
            dash_t = _safe_float(getattr(p, "dash_timer", 0.0), 0.0, 0.0, 5.0)
            if riding_veh is None and dash_t > 0.0:
                self._dash_afterimage_cd -= phys_dt
                if self._dash_afterimage_cd <= 0.0 and safe_dt > 0.0:
                    vfx.spawn_afterimage(self.root, self.particles, px, py, pz, yaw, max_particles=MAX_PARTICLES)
                    self._dash_afterimage_cd = 0.045 if self._quality == "high" else 0.085
            else:
                self._dash_afterimage_cd = 0.0
            inv_chk = _safe_float(getattr(p, "hit_inv_timer", 0.0), 0.0, 0.0, 1e6)
            if inv_chk > 0.0:
                h_state = "hurt"
            elif self._swing_timer > 0.0:
                h_state = "attack"
            elif riding_veh is None and math.isfinite(spd) and spd > 0.3:
                h_state = "walk"
            else:
                h_state = "idle"
            wbob = 0.05 * abs(math.sin(self._walk_phase)) if h_state == "walk" else 0.0
            _play_glb_rig_state(hero_rig, h_state, play_t, 0.0, walk_bob=wbob)
        else:
            swing_prog = 0.0
            if self._swing_timer > 0.0:
                self._swing_timer = max(0.0, self._swing_timer - safe_dt)
                swing_prog = 1.0 - self._swing_timer / max(0.05, self._swing_duration)
                arc = 165.0 if self._swing_heavy else 135.0
                start = -80.0 if self._swing_heavy else -65.0
                self._weapon_pivot.rotation_y = self._swing_dir * (start + swing_prog * arc)
            else:
                self._weapon_pivot.rotation_y = 0.0

            # 탑승 좌석 자세(다리 -80.0 계약 보존) vs 다관절 운동학 애니메이션
            if riding_veh is not None:
                self._hero_leg_l.rotation_x = -80.0
                self._hero_leg_r.rotation_x = -80.0
                self._hero_torso.rotation_x = 0.0
                self._hero_torso.scale = (0.56, 0.62, 0.34)
                self.hero.scale = (1.0, 1.0, 1.0)
                self._hero_arm_l.rotation_x = -34.0
                self._hero_arm_r.rotation_x = -34.0
                self._dash_afterimage_cd = 0.0
            else:
                p_vel = getattr(p, "vel", None)
                vx = _safe_float(getattr(p_vel, "x", 0.0), 0.0, -1e4, 1e4) if p_vel is not None else 0.0
                vz = _safe_float(getattr(p_vel, "z", 0.0), 0.0, -1e4, 1e4) if p_vel is not None else 0.0
                spd = math.hypot(vx, vz)
                if math.isfinite(spd) and spd > 0.3:
                    step = safe_dt * spd * 2.2
                    if math.isfinite(step):
                        self._walk_phase = (self._walk_phase + step) % (2.0 * math.tau)
                    if not math.isfinite(self._walk_phase):
                        self._walk_phase = 0.0
                    swing = math.sin(self._walk_phase) * 30.0
                else:
                    swing = 0.0

                # 점프 신장 / 착지 스쿼시 (부피 보존)
                land_imp = _safe_float(getattr(p, "land_impact", 0.0), 0.0, 0.0, 2.0)
                if land_imp > 0.01:
                    sy_hero = max(0.76, 1.0 - land_imp * 0.22)
                elif not getattr(p, "on_ground", True) and not getattr(p, "in_water", False):
                    vy_clamped = _safe_float(getattr(p_vel, "y", 0.0), 0.0, -14.0, 14.0) if p_vel is not None else 0.0
                    sy_hero = 1.0 + max(-0.08, min(0.14, vy_clamped * 0.018))
                else:
                    sy_hero = 1.0
                sxz_hero = 1.0 / math.sqrt(max(0.5, sy_hero))
                self.hero.scale = (sxz_hero, sy_hero, sxz_hero)

                # 대기 호흡 + 달리기/대시 전경 + 대시 잔상
                breath = 1.0 + 0.025 * math.sin(play_t * 2.8)
                self._hero_torso.scale = (0.56, 0.62 * breath, 0.34)
                dash_t = _safe_float(getattr(p, "dash_timer", 0.0), 0.0, 0.0, 5.0)
                if dash_t > 0.0:
                    self._hero_torso.rotation_x = 18.0
                    self._dash_afterimage_cd -= phys_dt
                    if self._dash_afterimage_cd <= 0.0 and safe_dt > 0.0:
                        vfx.spawn_afterimage(self.root, self.particles, px, py, pz, yaw, max_particles=MAX_PARTICLES)
                        self._dash_afterimage_cd = 0.045 if self._quality == "high" else 0.085
                else:
                    self._dash_afterimage_cd = 0.0
                    self._hero_torso.rotation_x = min(10.0, spd * 1.4) if (math.isfinite(spd) and spd > 0.3) else 0.0

                # 수영 / 보행 / 공격 / 채굴 사지 스윙
                submersion = _safe_float(getattr(p, "swim_submersion", 0.0), 0.0, 0.0, 1.0)
                if submersion > 0.25:
                    swim_sw = math.sin(play_t * 7.5) * 32.0
                    self._hero_leg_l.rotation_x = swim_sw
                    self._hero_leg_r.rotation_x = -swim_sw
                    self._hero_arm_l.rotation_x = -55.0 + swim_sw * 0.7
                    self._hero_arm_r.rotation_x = -55.0 - swim_sw * 0.7
                else:
                    self._hero_leg_l.rotation_x = swing
                    self._hero_leg_r.rotation_x = -swing
                    self._hero_arm_l.rotation_x = -swing * 0.85
                    if self._swing_timer > 0.0:
                        self._hero_arm_r.rotation_x = -65.0 + swing_prog * 115.0
                    elif getattr(p, "mining_target", None) is not None:
                        self._hero_arm_r.rotation_x = -42.0 + math.sin(play_t * 14.0) * 28.0
                    else:
                        self._hero_arm_r.rotation_x = swing * 0.85

        # 영웅 동적 접지 그림자
        if riding_veh is not None:
            self._hero_shadow.enabled = False
        else:
            hero_gy = self._cached_ground_y(("hero",), world, px, py, pz)
            _update_world_shadow(self._hero_shadow, px, py, pz, hero_gy, base_radius=0.52, base_alpha=175)

        # 피격 무적 깜빡임
        inv_t = _safe_float(getattr(p, "hit_inv_timer", 0.0), 0.0, 0.0, 1e6)
        self.hero.visible = not (inv_t > 0.0 and int(inv_t * 20.0) % 2 == 0)

        # 타겟 아웃라인 / 건축 고스트 + 효과 범위 링
        safe_target = _safe_int_triple(target_block)
        safe_place = _safe_int_triple(place_block)
        if bool(getattr(p, "build_mode", False)) and safe_place is not None:
            bx, by, bz = safe_place
            self.ghost_box.enabled = True
            self.ghost_box.position = (bx + 0.5, by + 0.5, bz + 0.5)
            build_rot = _safe_int(getattr(p, "build_rotation", 0), 0, -1000, 1000)
            self.ghost_box.rotation_y = (build_rot % 4) * 90
            can_place_fn = getattr(sim, "can_place_active_at", None)
            if callable(can_place_fn):
                try:
                    valid = bool(can_place_fn(safe_place, safe_target))
                except (TypeError, AttributeError, ValueError):
                    valid = False
            else:
                valid = False
            self.ghost_box.color = color.rgba32(56, 224, 148, 120) if valid else color.rgba32(239, 68, 68, 120)
            self.target_outline.enabled = False

            ring_spec = self._preview_range_spec(sim)
            if valid and ring_spec is not None:
                rng_r, base_rgb = ring_spec
                self.range_ring.enabled = True
                self.range_ring.position = (bx + 0.5, by + 0.08, bz + 0.5)
                self.range_ring.scale = (1.0, 1.0, 1.0)
                self._layout_range_ring(rng_r)
                r_col = color.rgba32(base_rgb[0], base_rgb[1], base_rgb[2], 170)
                for bar in self._range_ring_bars:
                    bar.color = r_col
            else:
                self.range_ring.enabled = False
        elif safe_target is not None:
            tx, ty, tz = safe_target
            self.target_outline.enabled = True
            self.target_outline.position = (tx + 0.5, ty + 0.5, tz + 0.5)
            self.ghost_box.enabled = False
            self.range_ring.enabled = False
        else:
            self.target_outline.enabled = False
            self.ghost_box.enabled = False
            self.range_ring.enabled = False

        # 채굴 진행 균열 오버레이
        self._sync_mining_crack_overlay(p)

        # 탈것(광산 수레/나룻배) 동기화 + 기울기·부력·애니메이션·접지 그림자
        sh_cache = getattr(self, "_shadow_ground_cache", None)
        valid_vehicles: list[tuple[str, Any]] = []
        for veh in vehicles.values():
            if veh is None:
                continue
            vid = getattr(veh, "vehicle_id", None)
            if not isinstance(vid, str) or not vid:
                continue
            valid_vehicles.append((vid, veh))
        v_ids = {vid for vid, _ in valid_vehicles}
        for vid in list(self.vehicle_nodes.keys()):
            if vid not in v_ids:
                _safe_destroy(self.vehicle_nodes.pop(vid))
                _safe_destroy(self._vehicle_shadows.pop(vid, None))
                if isinstance(sh_cache, dict):
                    sh_cache.pop(("veh", vid), None)
        for vid, veh in valid_vehicles:
            raw_vkind = getattr(veh, "kind", "rowboat")
            vkind = raw_vkind if isinstance(raw_vkind, str) else "rowboat"
            ent = self.vehicle_nodes.get(vid)
            if ent is None:
                ent = self._build_vehicle_entity(vkind)
                self.vehicle_nodes[vid] = ent
            vsh = self._vehicle_shadows.get(vid)
            if vsh is None:
                v_rad = 0.85 if vkind == "minecart" else 1.05
                vsh = build_contact_shadow_entity(
                    self.root,
                    self._shadow_tex,
                    radius=v_rad,
                    alpha=160,
                    name=f"vehicle_shadow_{vid}",
                )
                self._vehicle_shadows[vid] = vsh

            if _is_finite_vec3(getattr(veh, "pos", None)):
                ent.enabled = True
                vx_p = float(veh.pos.x)
                vy_p = float(veh.pos.y)
                vz_p = float(veh.pos.z)
                ent.position = (vx_p, vy_p, vz_p)
                v_gy = self._cached_ground_y(("veh", vid), world, vx_p, vy_p, vz_p)
                v_rad = 0.85 if vkind == "minecart" else 1.05
                _update_world_shadow(vsh, vx_p, vy_p, vz_p, v_gy, base_radius=v_rad, base_alpha=155)
            else:
                ent.enabled = False
                vsh.enabled = False
            prev_vyaw = _safe_angle_deg(getattr(ent, "rotation_y", 0.0), 0.0)
            ent.rotation_y = _safe_angle_deg(getattr(veh, "yaw", None), prev_vyaw)
            ent.rotation_x = -_safe_float(getattr(veh, "pitch_deg", 0.0), 0.0, -45.0, 45.0)
            ent.rotation_z = _safe_float(getattr(veh, "roll_deg", 0.0), 0.0, -45.0, 45.0)

            v_parts = getattr(ent, "_anim_parts", None)
            v_spd = _safe_float(getattr(veh, "speed", 0.0), 0.0, 0.0, 40.0)
            if isinstance(v_parts, dict):
                if v_parts.get("kind") == "minecart" and v_spd > 0.05:
                    for wh in v_parts.get("wheels", ()):
                        wh_prev = _safe_angle_deg(getattr(wh, "rotation_x", 0.0), 0.0)
                        wh.rotation_x = (wh_prev + v_spd * phys_dt * 190.0) % 360.0
                elif v_parts.get("kind") == "rowboat":
                    oar_amp = min(28.0, 6.0 + v_spd * 5.0) if v_spd > 0.15 else 2.5
                    oar_ang = math.sin(play_t * 6.5) * oar_amp
                    oar_l = v_parts.get("oar_l")
                    oar_r = v_parts.get("oar_r")
                    if oar_l is not None:
                        oar_l.rotation_y = oar_ang
                    if oar_r is not None:
                        oar_r.rotation_y = -oar_ang

        # 낚시 찌 및 6세그먼트 카테너리 낚싯줄(+ 기존 fishing_line 계약 유지) + 수면 물결
        bp = getattr(fishing, "bobber_pos", None) if fishing is not None else None
        f_active = bool(getattr(fishing, "active", False)) if fishing is not None else False
        raw_f_phase = getattr(fishing, "phase", "idle") if fishing is not None else "idle"
        f_phase = raw_f_phase if isinstance(raw_f_phase, str) else "idle"
        if f_active and f_phase != "idle" and _is_finite_vec3(bp):
            bpx, bpy, bpz = float(bp.x), float(bp.y), float(bp.z)
            self.bobber.enabled = True
            by = bpy
            self.bobber.position = (bpx, by, bpz)
            self.bobber.color = color.rgb32(250, 204, 21) if f_phase == "bite" else color.rgb32(239, 68, 68)

            yaw_rad = math.radians(yaw)
            hx = px + math.sin(yaw_rad) * 0.65
            hy = py + 1.25 + hero_y_offset
            hz = pz + math.cos(yaw_rad) * 0.65
            dist = math.hypot(bpx - hx, by - hy, bpz - hz)
            if math.isfinite(dist) and dist > 0.05:
                self.fishing_line.enabled = True
                self.fishing_line.position = ((hx + bpx) * 0.5, (hy + by) * 0.5, (hz + bpz) * 0.5)
                self.fishing_line.scale = (0.025, 0.025, dist)
                look_at = getattr(self.fishing_line, "look_at", None)
                if callable(look_at):
                    try:
                        look_at(UVec3(bpx, by, bpz))
                    except Exception:  # noqa: BLE001
                        pass

                tension = _safe_float(getattr(fishing, "line_tension", 0.0), 0.0, 0.0, 1.0)
                sag = max(0.03, (1.0 - 0.82 * tension) * min(0.85, dist * 0.16))
                n_seg = len(self._fishing_segments)
                for idx, seg in enumerate(self._fishing_segments):
                    u0 = idx / float(n_seg)
                    u1 = (idx + 1) / float(n_seg)
                    x0 = hx + (bpx - hx) * u0
                    y0 = hy + (by - hy) * u0 - 4.0 * sag * u0 * (1.0 - u0)
                    z0 = hz + (bpz - hz) * u0
                    x1 = hx + (bpx - hx) * u1
                    y1 = hy + (by - hy) * u1 - 4.0 * sag * u1 * (1.0 - u1)
                    z1 = hz + (bpz - hz) * u1
                    dx = x1 - x0
                    dy = y1 - y0
                    dz = z1 - z0
                    seg_len = math.hypot(dx, dy, dz)
                    seg.enabled = True
                    seg.position = ((x0 + x1) * 0.5, (y0 + y1) * 0.5, (z0 + z1) * 0.5)
                    seg.scale = (0.020, 0.020, max(0.04, seg_len))
                    seg.rotation_y = math.degrees(math.atan2(dx, dz))
                    seg.rotation_x = -math.degrees(math.atan2(dy, max(1e-5, math.hypot(dx, dz))))
                    seg.rotation_z = 0.0
            else:
                self.fishing_line.enabled = False
                self._hide_fishing_segments()

            cast_prog = _safe_float(getattr(fishing, "cast_progress", 1.0), 1.0, 0.0, 1.0)
            if cast_prog >= 0.99:
                self._bobber_ripple_cd -= phys_dt
                if self._bobber_ripple_cd <= 0.0 and safe_dt > 0.0:
                    is_bite = f_phase == "bite"
                    vfx.spawn_water_ripple(
                        self.root,
                        self.particles,
                        bpx,
                        bpy + 0.03,
                        bpz,
                        1.45 if is_bite else 0.95,
                        ttl=0.45 if is_bite else 0.60,
                        alpha=185 if is_bite else 130,
                        max_particles=MAX_PARTICLES,
                    )
                    self._bobber_ripple_cd = 0.32 if is_bite else 0.95
        else:
            self.bobber.enabled = False
            self.fishing_line.enabled = False
            self._hide_fishing_segments()
            self._bobber_ripple_cd = 0.0

        # 몬스터·보스 동기화 (다관절 모션, 피격/둔화 색상, P2 오라, 접지 그림자, 보스 AoE 예고 링)
        valid_monsters: list[tuple[str, Any]] = []
        for mob in monsters:
            mid = getattr(mob, "entity_id", None)
            if not isinstance(mid, str) or not mid:
                continue
            valid_monsters.append((mid, mob))
        m_ids = {mid for mid, _ in valid_monsters}
        for mid in list(self.mob_nodes.keys()):
            if mid not in m_ids:
                _safe_destroy(self.mob_nodes.pop(mid))
                _safe_destroy(self._mob_shadows.pop(mid, None))
                if isinstance(sh_cache, dict):
                    sh_cache.pop(("mob", mid), None)
                tel_entry = self._telegraph_nodes.pop(mid, None)
                if tel_entry is not None:
                    tel_entry[0].enabled = False
                    tel_entry[1].enabled = False
                    _safe_destroy(tel_entry[0])
                    _safe_destroy(tel_entry[1])
                beacons_map = getattr(self, "_telegraph_beacons", None)
                if isinstance(beacons_map, dict):
                    b_ent = beacons_map.pop(mid, None)
                    if b_ent is not None:
                        b_ent.enabled = False
                        _safe_destroy(b_ent)
                st_timers_map = getattr(self, "_status_vfx_timers", None)
                if isinstance(st_timers_map, dict):
                    st_timers_map.pop(mid, None)

        for mid, mob in valid_monsters:
            ent = self.mob_nodes.get(mid)
            if ent is None:
                ent = self._build_monster_entity(mob)
                self.mob_nodes[mid] = ent
            raw_enemy_id = getattr(mob, "enemy_id", "")
            enemy_id = raw_enemy_id if isinstance(raw_enemy_id, str) else ""
            edef = ENEMIES.get(enemy_id) if enemy_id else None
            mob_rad = max(edef.size[0], edef.size[2]) * 0.62 if edef is not None else 0.55

            msh = self._mob_shadows.get(mid)
            if msh is None:
                msh = build_contact_shadow_entity(
                    self.root,
                    self._shadow_tex,
                    radius=mob_rad,
                    alpha=175 if (edef and edef.is_boss) else 160,
                    name=f"mob_shadow_{mid}",
                )
                self._mob_shadows[mid] = msh

            mx = 0.0
            my = 0.0
            mz = 0.0
            pos_valid = _is_finite_vec3(getattr(mob, "pos", None))
            if pos_valid:
                ent.enabled = True
                mx, my, mz = float(mob.pos.x), float(mob.pos.y), float(mob.pos.z)
                ent.position = (mx, my, mz)
                mob_gy = self._cached_ground_y(("mob", mid), world, mx, my, mz)
                _update_world_shadow(
                    msh,
                    mx,
                    my,
                    mz,
                    mob_gy,
                    base_radius=mob_rad,
                    base_alpha=180 if (edef and edef.is_boss) else 160,
                )
            else:
                ent.enabled = False
                mob_gy = 0.0
                msh.enabled = False

            mfx = _finite_opt(getattr(mob, "facing_x", None))
            mfz = _finite_opt(getattr(mob, "facing_z", None))
            if mfx is not None and mfz is not None:
                ent.rotation_y = math.degrees(math.atan2(mfx, mfz))

            mob_rig = getattr(ent, "_glb_rig", None)
            hurt_flash = _safe_float(getattr(mob, "hurt_flash", 0.0), 0.0, 0.0, 1e4)
            slow_timer = _safe_float(getattr(mob, "slow_timer", 0.0), 0.0, 0.0, 1e4)
            active_statuses = _extract_active_status_ids(mob)
            chosen_tint: tuple[tuple[int, int, int], float] | None = None
            for eff_id, eff_rgb, eff_w in _STATUS_TINT_PRIORITY:
                if eff_id == "chill":
                    if slow_timer > 0.0 or "chill" in active_statuses:
                        chosen_tint = (eff_rgb, eff_w)
                        break
                elif eff_id in active_statuses:
                    chosen_tint = (eff_rgb, eff_w)
                    break

            if mob_rig is not None:
                if hurt_flash > 0.0:
                    tint_rgba = (
                        (1.0, 0.45, 0.45, 1.0)
                        if bool(getattr(mob_rig, "texture_applied", False))
                        else (1.0, 1.0, 1.0, 1.0)
                    )
                elif chosen_tint is not None:
                    br, bg, bb = getattr(ent, "_base_rgb", (255, 255, 255))
                    (tr_c, tg_c, tb_c), tw = chosen_tint
                    inv_w = 1.0 - tw
                    tint_rgba = (
                        _clamp_byte(br * inv_w + tr_c * tw) / 255.0,
                        _clamp_byte(bg * inv_w + tg_c * tw) / 255.0,
                        _clamp_byte(bb * inv_w + tb_c * tw) / 255.0,
                        1.0,
                    )
                else:
                    tint_rgba = getattr(ent, "_glb_base_tint", (1.0, 1.0, 1.0, 1.0))
                set_tint = getattr(mob_rig, "set_tint", None)
                if callable(set_tint):
                    try:
                        set_tint(tint_rgba)
                    except Exception:  # noqa: BLE001
                        pass
            else:
                body = ent._body  # type: ignore[attr-defined]
                if hurt_flash > 0.0:
                    body.color = color.rgb32(255, 255, 255)
                elif chosen_tint is not None:
                    br, bg, bb = ent._base_rgb  # type: ignore[attr-defined]
                    (tr_c, tg_c, tb_c), tw = chosen_tint
                    inv_w = 1.0 - tw
                    body.color = color.rgb32(
                        _clamp_byte(br * inv_w + tr_c * tw),
                        _clamp_byte(bg * inv_w + tg_c * tw),
                        _clamp_byte(bb * inv_w + tb_c * tw),
                    )
                else:
                    body.color = ent._base_color  # type: ignore[attr-defined]

            if pos_valid and active_statuses:
                st_timers = getattr(self, "_status_vfx_timers", None)
                particles = getattr(self, "particles", None)
                if isinstance(st_timers, dict) and isinstance(particles, list):
                    s_cd = _safe_float(st_timers.get(mid, 0.0), 0.0, 0.0, 5.0) - phys_dt
                    if s_cd <= 0.0:
                        st_timers[mid] = 0.28 if getattr(self, "_quality", "high") == "high" else 0.55
                        mob_h = float(edef.size[1]) if edef is not None else 1.4
                        emitted = 0
                        for eff_id, _, _ in _STATUS_TINT_PRIORITY:
                            if eff_id not in active_statuses:
                                continue
                            if len(particles) >= MAX_PARTICLES - _STATUS_PARTICLE_HEADROOM or emitted >= 2:
                                break
                            emitted += 1
                            if eff_id == "burn":
                                vfx.spawn_burst(self.root, particles, mx, my + mob_h * 0.55, mz, "#F97316", 1, max_particles=MAX_PARTICLES, kind="mote", gravity=-2.4, speed_range=(0.3, 0.9), up_range=(1.4, 2.6), scale=0.10, ttl_range=(0.28, 0.48), alpha=230)
                            elif eff_id == "poison":
                                vfx.spawn_burst(self.root, particles, mx, my + mob_h * 0.5, mz, "#22C55E", 1, max_particles=MAX_PARTICLES, kind="droplet", gravity=1.8, speed_range=(0.3, 0.8), up_range=(0.8, 1.8), scale=0.10, ttl_range=(0.30, 0.50), alpha=220)
                            elif eff_id == "bleed":
                                vfx.spawn_burst(self.root, particles, mx, my + mob_h * 0.55, mz, "#DC2626", 1, max_particles=MAX_PARTICLES, kind="droplet", gravity=9.0, speed_range=(0.4, 1.1), up_range=(0.5, 1.4), scale=0.09, ttl_range=(0.24, 0.40), alpha=235)
                            elif eff_id == "freeze":
                                vfx.spawn_burst(self.root, particles, mx, my + mob_h * 0.6, mz, "#67E8F9", 1, max_particles=MAX_PARTICLES, kind="spark", gravity=1.5, speed_range=(0.4, 1.0), up_range=(0.4, 1.2), scale=0.12, ttl_range=(0.32, 0.52), alpha=235)
                            elif eff_id == "stun":
                                orb_ang = play_t * 6.0
                                vfx.spawn_burst(self.root, particles, mx + math.cos(orb_ang) * 0.42, my + mob_h + 0.35, mz + math.sin(orb_ang) * 0.42, "#FACC15", 1, max_particles=MAX_PARTICLES, kind="spark", gravity=0.0, speed_range=(0.0, 0.2), up_range=(0.0, 0.1), scale=0.11, ttl_range=(0.30, 0.38), alpha=245)
                            elif eff_id == "armor_break":
                                vfx.spawn_burst(self.root, particles, mx, my + mob_h * 0.65, mz, "#FB7185", 1, max_particles=MAX_PARTICLES, kind="spark", gravity=2.5, speed_range=(0.6, 1.3), up_range=(1.2, 2.2), scale=0.10, ttl_range=(0.25, 0.42), alpha=235)
                            elif eff_id == "shield":
                                vfx.spawn_burst(self.root, particles, mx, my + mob_h * 0.55, mz, "#A78BFA", 1, max_particles=MAX_PARTICLES, kind="mote", gravity=-0.6, speed_range=(0.4, 0.9), up_range=(0.5, 1.3), scale=0.10, ttl_range=(0.32, 0.52), alpha=200)
                            elif eff_id == "haste":
                                vfx.spawn_burst(self.root, particles, mx, my + 0.4, mz, "#FBBF24", 1, max_particles=MAX_PARTICLES, kind="spark", gravity=0.5, speed_range=(0.5, 1.2), up_range=(0.4, 1.0), scale=0.09, ttl_range=(0.22, 0.36), alpha=225)
                            elif eff_id == "chill":
                                vfx.spawn_burst(self.root, particles, mx, my + mob_h * 0.5, mz, "#BAE6FD", 1, max_particles=MAX_PARTICLES, kind="mote", gravity=2.0, speed_range=(0.3, 0.8), up_range=(0.1, 0.7), scale=0.08, ttl_range=(0.28, 0.45), alpha=205)
                    else:
                        st_timers[mid] = s_cd

            self._animate_monster_parts(ent, mob, play_t)

            if getattr(ent, "_is_boss", False):
                crown = getattr(ent, "_crown", None)
                aura = getattr(ent, "_p2_aura", None)
                boss_phase = _safe_int(getattr(mob, "boss_phase", 1), 1, 0, 10)
                if boss_phase >= 3:
                    pulse = 1.0 + 0.065 * math.sin(play_t * 11.0)
                    ent.scale = (pulse, pulse, pulse)
                    if crown is not None:
                        crown.color = color.rgb32(255, 45, 110)
                    if aura is not None:
                        aura.enabled = True
                        p_col, _, _ = vfx.resolve_boss_vfx_theme(
                            enemy_id,
                            body_color=edef.body_color if edef is not None else None,
                            pattern=edef.special_pattern if edef is not None else "",
                        )
                        pr, pg, pb = _hex_to_rgb255(p_col)
                        aura_r = _clamp_byte(pr * 0.45 + 220.0 * 0.55)
                        aura_g = _clamp_byte(pg * 0.45 + 28.0 * 0.55)
                        aura_b = _clamp_byte(pb * 0.45 + 130.0 * 0.55)
                        aura_a = _clamp_byte(92.0 + 68.0 * (0.5 + 0.5 * math.sin(play_t * 16.0)))
                        aura.color = color.rgba32(aura_r, aura_g, aura_b, aura_a)
                elif boss_phase >= 2:
                    pulse = 1.0 + 0.04 * math.sin(play_t * 8.0)
                    ent.scale = (pulse, pulse, pulse)
                    if crown is not None:
                        crown.color = color.rgb32(244, 63, 94)
                    if aura is not None:
                        aura.enabled = True
                        aura_a = _clamp_byte(56.0 + 36.0 * (0.5 + 0.5 * math.sin(play_t * 10.0)))
                        aura.color = color.rgba32(244, 63, 94, aura_a)
                else:
                    ent.scale = (1.0, 1.0, 1.0)
                    if crown is not None:
                        crown.color = color.rgb32(250, 204, 21)
                    if aura is not None:
                        aura.enabled = False

            self._sync_boss_telegraph(mob, mx, mob_gy, mz, play_t, pos_valid=pos_valid)

            hp_bar = getattr(ent, "_hp_bar", None)
            if hp_bar is not None:
                hp_root, hp_fill = hp_bar
                hp_val = _finite_or(getattr(mob, "hp", 0.0), 0.0)
                max_hp_val = max(1.0, _finite_or(getattr(mob, "max_hp", 1.0), 1.0))
                if pos_valid and hp_val < max_hp_val:
                    hp_root.enabled = True
                    ratio = hp_val / max_hp_val
                    ratio = max(0.0, min(1.0, ratio if math.isfinite(ratio) else 0.0))
                    hp_fill.scale_x = 0.86 * ratio
                else:
                    hp_root.enabled = False

        # 거점 우호 NPC 동기화
        self._sync_npcs(sim, world, px, py, pz, play_t, phys_dt)

        # 투사체 동기화 (방향 정렬 + 혜성/궤적 스파크)
        valid_projs: list[tuple[str, Any]] = []
        for pr in projectiles:
            pid = getattr(pr, "proj_id", None)
            if not isinstance(pid, str) or not pid:
                continue
            valid_projs.append((pid, pr))
        p_ids = {pid for pid, _ in valid_projs}
        for pid in list(self.proj_nodes.keys()):
            if pid not in p_ids:
                _safe_destroy(self.proj_nodes.pop(pid))
                self._proj_trail_timers.pop(pid, None)
        trail_interval = 0.06 if self._quality == "high" else 0.12
        for pid, pr in valid_projs:
            ent = self.proj_nodes.get(pid)
            raw_pkind = getattr(pr, "kind", "bolt")
            pkind = raw_pkind if isinstance(raw_pkind, str) else "bolt"
            if ent is None:
                ent = build_projectile_model(self.root, pkind, getattr(pr, "color_hex", "#FDE047"))
                self.proj_nodes[pid] = ent
                self._proj_trail_timers[pid] = 0.0
            if _is_finite_vec3(getattr(pr, "pos", None)):
                ent.enabled = True
                prx, pry, prz = float(pr.pos.x), float(pr.pos.y), float(pr.pos.z)
                ent.position = (prx, pry, prz)
                pr_vel = getattr(pr, "vel", None)
                if _is_finite_vec3(pr_vel):
                    pvx, pvy, pvz = float(pr_vel.x), float(pr_vel.y), float(pr_vel.z)
                    horiz = math.hypot(pvx, pvz)
                    if horiz > 1e-4 or abs(pvy) > 1e-4:
                        ent.rotation_y = math.degrees(math.atan2(pvx, pvz))
                        if pkind == "boulder":
                            age = _safe_float(getattr(pr, "age", 0.0), 0.0, 0.0, 1e4)
                            ent.rotation_x = (age * 340.0) % 360.0
                            ent.rotation_z = (age * 210.0) % 360.0
                        else:
                            ent.rotation_x = -math.degrees(math.atan2(pvy, max(1e-5, horiz)))
                            ent.rotation_z = 0.0

                t_cd = self._proj_trail_timers.get(pid, 0.0) - phys_dt
                if t_cd <= 0.0 and safe_dt > 0.0:
                    vfx.spawn_burst(
                        self.root,
                        self.particles,
                        prx,
                        pry,
                        prz,
                        getattr(pr, "color_hex", "#FDE047"),
                        1,
                        max_particles=MAX_PARTICLES,
                        kind="spark",
                        gravity=0.8 if pkind != "boulder" else 6.0,
                        speed_range=(0.15, 0.55),
                        up_range=(0.0, 0.35),
                        scale=0.075 if pkind == "arrow" else 0.11,
                        ttl_range=(0.12, 0.22),
                        alpha=195,
                    )
                    t_cd = trail_interval
                self._proj_trail_timers[pid] = t_cd
            else:
                ent.enabled = False

        # 드랍 아이템 동기화 (드랍 컨테이너 내부에 회전 큐브 + 소유 접지 그림자 배치)
        valid_drops: list[tuple[str, Any]] = []
        for d in drops:
            did = getattr(d, "drop_id", None)
            if not isinstance(did, str) or not did:
                continue
            valid_drops.append((did, d))
        d_ids = {did for did, _ in valid_drops}
        for did in list(self.drop_nodes.keys()):
            if did not in d_ids:
                _safe_destroy(self.drop_nodes.pop(did))
                if isinstance(sh_cache, dict):
                    sh_cache.pop(("drop", did), None)
        for did, d in valid_drops:
            ent = self.drop_nodes.get(did)
            if ent is None:
                raw_iid = getattr(d, "item_id", None)
                c = ITEMS[raw_iid].color_hex if isinstance(raw_iid, str) and raw_iid in ITEMS else "#F8FAFC"
                ent = build_drop_model(self.root, c, self._shadow_tex)
                self.drop_nodes[did] = ent
            bphase = _world_coord_or(getattr(d, "bob_phase", 0.0), 0.0) % math.tau
            bob_y = 0.14 * math.sin(bphase)
            if _is_finite_vec3(getattr(d, "pos", None)):
                ent.enabled = True
                dx, dy, dz = float(d.pos.x), float(d.pos.y), float(d.pos.z)
                ent.position = (dx, dy, dz)
                visual = getattr(ent, "_visual", None)
                if visual is not None:
                    visual.position = (0.0, bob_y, 0.0)
                    visual.rotation_y = (bphase * 55.0) % 360.0
                else:
                    ent.position = (dx, dy + bob_y, dz)
                    ent.rotation_y = (bphase * 55.0) % 360.0
                dsh = getattr(ent, "_shadow", None)
                if dsh is not None:
                    d_gy = self._cached_ground_y(("drop", did), world, dx, dy, dz)
                    h = max(0.0, (dy + bob_y) - d_gy)
                    if h > 8.0:
                        dsh.enabled = False
                    else:
                        dsh.enabled = True
                        sf = max(0.35, 1.0 - h * 0.15)
                        af = max(0.15, 1.0 - h * 0.22)
                        diam = 0.52 * sf
                        dsh.position = (0.0, d_gy - dy + 0.026, 0.0)
                        dsh.scale = (diam, diam, 1.0)
                        dsh.color = color.rgba32(12, 16, 26, _clamp_byte(145.0 * af))
            else:
                ent.enabled = False
                dsh = getattr(ent, "_shadow", None)
                if dsh is not None:
                    dsh.enabled = False

        # 물리 VFX 파티클(바운스 파편·베기 아크·충격파·물결·잔상·트레이서) 및 플로팅 텍스트 갱신
        vfx.update_particles(self.particles, safe_dt, world=world)

        for ft in list(self.float_texts):
            ft.ttl -= safe_dt
            if not math.isfinite(ft.ttl) or ft.ttl <= 0.0:
                self._recycle_float_text(ft.ent)
                self.float_texts.remove(ft)
                continue
            ft.py += ft.vy * phys_dt
            if math.isfinite(ft.py):
                ft.ent.position = (ft.px, ft.py, ft.pz)
            alpha = _clamp_byte(255.0 * max(0.0, min(1.0, ft.ttl / ft.max_ttl)))
            r, g, b = ft.base_rgb
            ft.ent.color = color.rgba32(r, g, b, alpha)
