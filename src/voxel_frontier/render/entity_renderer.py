"""복셀 캐릭터·몬스터·무기 실루엣·방어구·탑승/낚싯줄·범위 링·이벤트 FX 렌더러.

Spec: designs.md §5 타격 피드백·모션, PROJECT.md §3 F16
"""

from __future__ import annotations

import math
import random
from typing import Any

from ursina import Entity, Text, Vec3 as UVec3, color, destroy

from voxel_frontier.core.events import EventKind, GameEvent
from voxel_frontier.core.types import BlockId
from voxel_frontier.data.catalog import BLOCKS, ENEMIES, ITEMS, STRUCTURES, tr
from voxel_frontier.game.entities import MonsterEntity
from voxel_frontier.game.simulation import STATION_RADIUS, SimulationEngine


MAX_PARTICLES = 120
MAX_FLOAT_TEXTS = 24
_DEFAULT_WEAPON_HEX = "#E2E8F0"
_DEFAULT_ARMOR_HEX = "#2563EB"


def _hex_to_rgb255(hex_col: str) -> tuple[int, int, int]:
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


def _clamp_byte(val: float) -> int:
    if isinstance(val, bool):
        return 0
    try:
        fv = float(val)
    except (TypeError, ValueError, OverflowError):
        return 0
    if not math.isfinite(fv):
        return 0
    return int(max(0, min(255, round(fv))))


def _safe_float(val: Any, fallback: float, lo: float = -1e6, hi: float = 1e6) -> float:
    if isinstance(val, bool):
        return fallback
    try:
        v = float(val)
    except (TypeError, ValueError, OverflowError):
        return fallback
    if not math.isfinite(v):
        return fallback
    return max(lo, min(hi, v))


def _finite_opt(val: Any) -> float | None:
    if isinstance(val, bool):
        return None
    try:
        v = float(val)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def _finite_or(val: Any, fallback: float = 0.0) -> float:
    v = _finite_opt(val)
    return v if v is not None else fallback


def _safe_dt(dt: Any) -> float:
    v = _finite_opt(dt)
    if v is None:
        return 0.0
    return max(0.0, min(1e6, v))


def _safe_time(val: Any) -> float:
    v = _finite_opt(val)
    if v is None:
        return 0.0
    # 2.5·3.0·8.0·10.0·12.0 계수가 모두 4π(2τ) 주기에 정렬되어 연속성과 수치 안정성을 유지한다
    return v % (2.0 * math.tau)


def _is_finite_vec3(vec: Any) -> bool:
    if vec is None:
        return False
    try:
        return (
            _finite_opt(vec.x) is not None
            and _finite_opt(vec.y) is not None
            and _finite_opt(vec.z) is not None
        )
    except AttributeError:
        return False


def _safe_pos(val: Any, fallback: tuple[float, float, float]) -> tuple[float, float, float]:
    if isinstance(val, (list, tuple)) and len(val) >= 3:
        return (
            _safe_float(val[0], fallback[0]),
            _safe_float(val[1], fallback[1]),
            _safe_float(val[2], fallback[2]),
        )
    return fallback


def _item_label(item_id: Any) -> str:
    if not isinstance(item_id, str) or not item_id:
        return ""
    idef = ITEMS.get(item_id)
    if idef is None:
        return item_id
    return tr(idef.name_key)


class _Particle:
    __slots__ = ("ent", "vx", "vy", "vz", "ttl", "max_ttl", "kind", "base_rgb", "target_radius", "extra_bars")

    def __init__(
        self,
        ent: Entity,
        vx: float,
        vy: float,
        vz: float,
        ttl: float,
        base_rgb: tuple[int, int, int],
        kind: str = "spark",
        target_radius: float = 1.0,
        extra_bars: tuple[Entity, ...] = (),
    ) -> None:
        self.ent = ent
        self.vx = vx
        self.vy = vy
        self.vz = vz
        self.ttl = ttl
        self.max_ttl = max(0.05, ttl)
        self.base_rgb = base_rgb
        self.kind = kind
        self.target_radius = target_radius
        self.extra_bars = extra_bars


class _FloatingText:
    __slots__ = ("ent", "ttl", "max_ttl", "vy", "base_rgb")

    def __init__(self, ent: Text, ttl: float, base_rgb: tuple[int, int, int], vy: float = 1.6) -> None:
        self.ent = ent
        self.ttl = ttl
        self.max_ttl = max(0.05, ttl)
        self.vy = vy
        self.base_rgb = base_rgb


def _build_square_ring(parent: Entity, rgb: tuple[int, int, int], alpha: int = 190, thickness: float = 0.08) -> tuple[Entity, tuple[Entity, ...]]:
    """중앙이 비어 있는 정사각 테두리 링 엔티티를 생성한다(스텁/실엔진 공용)."""
    ring_root = Entity(parent=parent, enabled=True)
    bar_col = color.rgba32(rgb[0], rgb[1], rgb[2], alpha)
    n_bar = Entity(parent=ring_root, model="cube", color=bar_col, scale=(2.0, thickness, thickness), position=(0, 0, 1.0), unlit=True)
    s_bar = Entity(parent=ring_root, model="cube", color=bar_col, scale=(2.0, thickness, thickness), position=(0, 0, -1.0), unlit=True)
    e_bar = Entity(parent=ring_root, model="cube", color=bar_col, scale=(thickness, thickness, 2.0), position=(1.0, 0, 0), unlit=True)
    w_bar = Entity(parent=ring_root, model="cube", color=bar_col, scale=(thickness, thickness, 2.0), position=(-1.0, 0, 0), unlit=True)
    for bar in (n_bar, s_bar, e_bar, w_bar):
        bar.setTransparency(True)
    return ring_root, (n_bar, s_bar, e_bar, w_bar)


class EntityRenderer:
    """용사·몬스터·탈것·투사체·드랍·보조 프리뷰·이벤트 FX 렌더러."""

    def __init__(self) -> None:
        self.root = Entity(name="entity_root")
        self.hero = self._build_hero()
        self.hero.enabled = False
        self.mob_nodes: dict[str, Entity] = {}
        self.vehicle_nodes: dict[str, Entity] = {}
        self.proj_nodes: dict[str, Entity] = {}
        self.drop_nodes: dict[str, Entity] = {}
        self.particles: list[_Particle] = []
        self.float_texts: list[_FloatingText] = []

        self.bobber = Entity(parent=self.root, model="cube", color=color.hex("#EF4444"), scale=(0.22, 0.28, 0.22), enabled=False, unlit=True)
        self.fishing_line = Entity(parent=self.root, model="cube", color=color.hex("#E0F2FE"), scale=(0.025, 0.025, 1.0), enabled=False, unlit=True)

        self.ghost_box = Entity(
            parent=self.root,
            model="cube",
            color=color.rgba32(56, 224, 148, 120),
            scale=(1.02, 1.02, 1.02),
            enabled=False,
        )
        self.ghost_box.setTransparency(True)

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
        self.target_outline.setTransparency(True)

        self._swing_timer = 0.0
        self._swing_duration = 0.18
        self._swing_heavy = False
        self._swing_dir = 1.0
        self._walk_phase = 0.0

    def _build_hero(self) -> Entity:
        root = Entity(parent=self.root)
        # 발 원점 기준 복셀 용사
        self._hero_leg_l = Entity(parent=root, model="cube", color=color.hex("#334155"), scale=(0.22, 0.56, 0.22), position=(-0.14, 0.28, 0))
        self._hero_leg_r = Entity(parent=root, model="cube", color=color.hex("#334155"), scale=(0.22, 0.56, 0.22), position=(0.14, 0.28, 0))
        self._hero_torso = Entity(parent=root, model="cube", color=color.hex(_DEFAULT_ARMOR_HEX), scale=(0.56, 0.62, 0.34), position=(0, 0.86, 0))
        self._hero_shoulder_l = Entity(parent=root, model="cube", color=color.hex(_DEFAULT_ARMOR_HEX), scale=(0.20, 0.20, 0.38), position=(-0.36, 1.08, 0), enabled=False)
        self._hero_shoulder_r = Entity(parent=root, model="cube", color=color.hex(_DEFAULT_ARMOR_HEX), scale=(0.20, 0.20, 0.38), position=(0.36, 1.08, 0), enabled=False)
        Entity(parent=root, model="cube", color=color.hex("#EAB308"), scale=(0.60, 0.12, 0.38), position=(0, 0.62, 0))
        # 배낭
        Entity(parent=root, model="cube", color=color.hex("#92400E"), scale=(0.44, 0.46, 0.22), position=(0, 0.90, -0.24))
        # 머리 / 눈
        Entity(parent=root, model="cube", color=color.hex("#FDE68A"), scale=(0.50, 0.50, 0.50), position=(0, 1.42, 0))
        Entity(parent=root, model="cube", color=color.hex("#1E293B"), scale=(0.52, 0.18, 0.52), position=(0, 1.62, 0))
        Entity(parent=root, model="cube", color=color.hex("#0F172A"), scale=(0.08, 0.08, 0.05), position=(-0.11, 1.42, 0.25))
        Entity(parent=root, model="cube", color=color.hex("#0F172A"), scale=(0.08, 0.08, 0.05), position=(0.11, 1.42, 0.25))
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
        edef = ENEMIES[mob.enemy_id]
        init_pos = (float(mob.pos.x), float(mob.pos.y), float(mob.pos.z)) if _is_finite_vec3(mob.pos) else (0.0, 0.0, 0.0)
        root = Entity(parent=self.root, position=init_pos)
        sx, sy, sz = edef.size
        base_rgb = _hex_to_rgb255(edef.body_color)
        base_col = color.hex(edef.body_color)
        body = Entity(parent=root, model="cube", color=base_col, scale=(sx, sy, sz), position=(0, sy * 0.5, 0))
        # 눈 포인트
        eye_c = color.hex("#FACC15") if edef.is_boss else (color.hex("#F43F5E") if mob.is_raider else color.hex("#0F172A"))
        Entity(parent=root, model="cube", color=eye_c, scale=(0.14 if edef.is_boss else 0.12, 0.14 if edef.is_boss else 0.12, 0.06), position=(-sx * 0.2, sy * 0.68, sz * 0.5 + 0.02))
        Entity(parent=root, model="cube", color=eye_c, scale=(0.14 if edef.is_boss else 0.12, 0.14 if edef.is_boss else 0.12, 0.06), position=(sx * 0.2, sy * 0.68, sz * 0.5 + 0.02))
        if edef.is_boss:
            crown = Entity(parent=root, model="cube", color=color.hex("#FACC15"), scale=(sx * 0.65, 0.26, sz * 0.65), position=(0, sy + 0.16, 0), unlit=True)
            aura = Entity(parent=root, model="cube", color=color.rgba32(244, 63, 94, 72), scale=(sx * 1.18, sy * 1.08, sz * 1.18), position=(0, sy * 0.54, 0), unlit=True, enabled=False)
            aura.setTransparency(True)
            root._hp_bar = None  # type: ignore[attr-defined]
            root._crown = crown  # type: ignore[attr-defined]
            root._p2_aura = aura  # type: ignore[attr-defined]
        else:
            hp_root = Entity(parent=root, position=(0, sy + 0.35, 0), billboard=True, enabled=False)
            Entity(parent=hp_root, model="quad", color=color.hex("#0F172A"), scale=(0.92, 0.12), position=(0, 0, 0.01), unlit=True)
            hp_fill = Entity(parent=hp_root, model="quad", color=color.hex("#EF4444"), scale=(0.86, 0.08), position=(-0.43, 0, 0.0), origin=(-0.5, 0), unlit=True)
            root._hp_bar = (hp_root, hp_fill)  # type: ignore[attr-defined]
            root._crown = None  # type: ignore[attr-defined]
            root._p2_aura = None  # type: ignore[attr-defined]
        root._body = body  # type: ignore[attr-defined]
        root._base_color = base_col  # type: ignore[attr-defined]
        root._base_rgb = base_rgb  # type: ignore[attr-defined]
        root._is_boss = edef.is_boss  # type: ignore[attr-defined]
        return root

    def _build_vehicle_entity(self, kind: str) -> Entity:
        root = Entity(parent=self.root)
        if kind == "minecart":
            Entity(parent=root, model="cube", color=color.hex("#475569"), scale=(0.95, 0.58, 1.25), position=(0, 0.36, 0))
            Entity(parent=root, model="cube", color=color.hex("#1E293B"), scale=(0.76, 0.32, 1.02), position=(0, 0.52, 0))
        else:
            Entity(parent=root, model="cube", color=color.hex("#92400E"), scale=(1.15, 0.36, 1.95), position=(0, 0.18, 0))
            Entity(parent=root, model="cube", color=color.hex("#B47B44"), scale=(0.95, 0.14, 0.36), position=(0, 0.40, 0))
        return root

    def clear(self) -> None:
        """모든 동적 엔티티, 프리뷰, 파티클 및 플로팅 텍스트를 정리한다."""
        self.hero.enabled = False
        self.bobber.enabled = False
        self.fishing_line.enabled = False
        self.ghost_box.enabled = False
        self.range_ring.enabled = False
        self.target_outline.enabled = False
        self._swing_timer = 0.0
        self._swing_heavy = False
        self._walk_phase = 0.0
        for d in (self.mob_nodes, self.vehicle_nodes, self.proj_nodes, self.drop_nodes):
            for ent in d.values():
                destroy(ent)
            d.clear()
        for pt in self.particles:
            destroy(pt.ent)
        self.particles.clear()
        for ft in self.float_texts:
            destroy(ft.ent)
        self.float_texts.clear()

    def _evict_particle_if_needed(self, incoming: int = 1) -> None:
        while len(self.particles) + incoming > MAX_PARTICLES and self.particles:
            old = self.particles.pop(0)
            destroy(old.ent)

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
        if veh == "minecart":
            return "#94A3B8"
        if veh == "rowboat":
            return "#B47B44"
        return "#D6C5B3"

    def handle_events(self, events: list[GameEvent]) -> None:
        """시뮬레이션 이벤트를 3D 파티클, 범위 링, 트레이서, 플로팅 텍스트로 변환한다."""
        hero_pos = (self.hero.x, self.hero.y, self.hero.z)
        for ev in events:
            k = ev.kind
            pl = ev.payload or {}
            if k == EventKind.ATTACK_SWING:
                is_heavy = bool(pl.get("is_heavy", False))
                self._swing_duration = 0.24 if is_heavy else 0.18
                self._swing_timer = self._swing_duration
                self._swing_heavy = is_heavy
                combo = int(_safe_float(pl.get("combo_step"), 0.0, 0.0, 10.0))
                self._swing_dir = -1.0 if (combo % 2 == 1) else 1.0
                if pl.get("weapon_kind") in ("weapon_staff", "weapon_bow"):
                    self._spawn_burst(hero_pos[0], hero_pos[1] + 1.0, hero_pos[2], "#A78BFA" if pl.get("weapon_kind") == "weapon_staff" else "#FDE68A", 4)
            elif k == EventKind.HIT:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                dmg = pl.get("damage", 0)
                is_crit = bool(pl.get("is_crit", False))
                self._spawn_burst(pos[0], pos[1] + 0.8, pos[2], "#FDE047" if is_crit else "#F8FAFC", 7)
                self._spawn_float_text(pos[0], pos[1] + 1.4, pos[2], str(dmg), "#FACC15" if is_crit else "#F8FAFC", scale=12 if is_crit else 9, ttl=0.65)
            elif k == EventKind.BLOCK_BROKEN:
                x = _safe_float(pl.get("x"), hero_pos[0])
                y = _safe_float(pl.get("y"), hero_pos[1])
                z = _safe_float(pl.get("z"), hero_pos[2])
                col_hex = self._resolve_block_broken_hex(pl)
                self._spawn_burst(x + 0.5, y + 0.5, z + 0.5, col_hex, 6)
            elif k == EventKind.BLOCK_PLACED:
                x = _safe_float(pl.get("x"), hero_pos[0])
                y = _safe_float(pl.get("y"), hero_pos[1])
                z = _safe_float(pl.get("z"), hero_pos[2])
                col_hex = self._resolve_block_placed_hex(pl)
                self._spawn_burst(x + 0.5, y + 0.5, z + 0.5, col_hex, 6)
            elif k == EventKind.DASH:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                self._spawn_burst(pos[0], pos[1] + 0.4, pos[2], "#60A5FA", 6)
            elif k == EventKind.SKILL_CAST:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                sid = pl.get("skill_id", "")
                radius = _safe_float(pl.get("radius"), 3.0, 0.5, 20.0)
                col = "#38BDF8" if sid == "whirlwind" else ("#F97316" if sid == "ground_slam" else "#4ADE80")
                self._spawn_burst(pos[0], pos[1] + 0.5, pos[2], col, 12)
                self._spawn_ring(pos[0], pos[1] + 0.14, pos[2], col, radius, ttl=0.42)
            elif k == EventKind.LEVEL_UP:
                lv = pl.get("level", 1)
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.0, hero_pos[2], "#FACC15", 16)
                self._spawn_ring(hero_pos[0], hero_pos[1] + 0.18, hero_pos[2], "#FACC15", 2.8, ttl=0.52)
                self._spawn_float_text(hero_pos[0], hero_pos[1] + 2.1, hero_pos[2], f"Lv.{lv}!", "#FACC15", scale=12, ttl=1.15)
            elif k == EventKind.PLAYER_HURT:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                dmg = pl.get("damage", 0)
                self._spawn_burst(pos[0], pos[1] + 0.9, pos[2], "#EF4444", 6)
                self._spawn_float_text(pos[0], pos[1] + 1.65, pos[2], f"-{dmg}", "#EF4444", scale=11, ttl=0.80)
            elif k == EventKind.PLAYER_DEAD:
                gpos = _safe_pos(pl.get("gravestone_pos"), hero_pos)
                self._spawn_burst(gpos[0], gpos[1] + 0.8, gpos[2], "#F43F5E", 18)
                self._spawn_ring(gpos[0], gpos[1] + 0.18, gpos[2], "#F43F5E", 3.5, ttl=0.65)
                self._spawn_float_text(gpos[0], gpos[1] + 2.0, gpos[2], "전투 불능", "#F43F5E", scale=12, ttl=1.40)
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
                self._spawn_burst(hero_pos[0], hero_pos[1] + 0.9, hero_pos[2], col_hex, 8)
                if label:
                    self._spawn_float_text(hero_pos[0], hero_pos[1] + 1.9, hero_pos[2], label, col_hex, scale=9, ttl=0.80)
            elif k == EventKind.MILESTONE_COMPLETED:
                title = str(pl.get("title", "")).strip() or "목표 달성"
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.2, hero_pos[2], "#38E0F0", 16)
                self._spawn_ring(hero_pos[0], hero_pos[1] + 0.22, hero_pos[2], "#FACC15", 3.6, ttl=0.65)
                self._spawn_float_text(hero_pos[0], hero_pos[1] + 2.25, hero_pos[2], f"★ {title}", "#FACC15", scale=11, ttl=1.35)
            elif k == EventKind.TURRET_SHOT:
                origin = _safe_pos(pl.get("origin"), hero_pos)
                target = _safe_pos(pl.get("target"), (origin[0], origin[1], origin[2] + 3.0))
                self._spawn_burst(origin[0], origin[1], origin[2], "#38BDF8", 4)
                self._spawn_tracer(origin, target, "#7DD3FC", ttl=0.20)
            elif k == EventKind.FISHING_CAST:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                self._spawn_burst(pos[0], pos[1] + 0.15, pos[2], "#7DD3FC", 6)
            elif k in (EventKind.FISHING_BITE, EventKind.FISHING_CATCH):
                pos = _safe_pos(pl.get("pos"), hero_pos)
                self._spawn_burst(pos[0], pos[1] + 0.2, pos[2], "#38BDF8", 10)
                if k == EventKind.FISHING_CATCH:
                    iid = pl.get("item_id")
                    label = _item_label(iid) if isinstance(iid, str) else ""
                    if label:
                        self._spawn_float_text(pos[0], pos[1] + 0.8, pos[2], f"+{label}", "#38BDF8", scale=9, ttl=0.9)
            elif k == EventKind.CROP_HARVEST:
                x = _safe_float(pl.get("x"), hero_pos[0])
                y = _safe_float(pl.get("y"), hero_pos[1])
                z = _safe_float(pl.get("z"), hero_pos[2])
                self._spawn_burst(x + 0.5, y + 0.4, z + 0.5, "#FACC15", 10)
            elif k == EventKind.TRAP_TRIGGER:
                x = _safe_float(pl.get("x"), hero_pos[0])
                y = _safe_float(pl.get("y"), hero_pos[1])
                z = _safe_float(pl.get("z"), hero_pos[2])
                col = "#22C55E" if pl.get("kind") == "slow_trap" else "#EF4444"
                self._spawn_burst(x + 0.5, y + 0.2, z + 0.5, col, 6)
            elif k == EventKind.BOSS_AOE:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                radius = _safe_float(pl.get("radius"), 4.5, 0.5, 24.0)
                self._spawn_burst(pos[0], pos[1] + 0.8, pos[2], "#F43F5E", 16)
                self._spawn_ring(pos[0], pos[1] + 0.16, pos[2], "#F43F5E", radius, ttl=0.52)
            elif k in (EventKind.BOSS_SPAWN, EventKind.BOSS_DEFEATED):
                pos = _safe_pos(pl.get("pos"), hero_pos)
                col = "#A855F7" if k == EventKind.BOSS_SPAWN else "#FACC15"
                self._spawn_burst(pos[0], pos[1] + 0.8, pos[2], col, 18)
                self._spawn_ring(pos[0], pos[1] + 0.2, pos[2], col, 4.8 if k == EventKind.BOSS_SPAWN else 5.5, ttl=0.68)
            elif k == EventKind.TELEPORT:
                pos = _safe_pos(pl.get("target"), hero_pos)
                self._spawn_burst(pos[0], pos[1] + 0.8, pos[2], "#38E0F0", 14)
                self._spawn_ring(pos[0], pos[1] + 0.18, pos[2], "#38E0F0", 2.6, ttl=0.45)
            elif k == EventKind.GRAVESTONE_RECOVERED:
                pos = _safe_pos(pl.get("pos"), hero_pos)
                cnt = pl.get("count", 0)
                self._spawn_burst(pos[0], pos[1] + 0.7, pos[2], "#67E8F9", 14)
                self._spawn_float_text(pos[0], pos[1] + 1.8, pos[2], f"+{cnt}", "#67E8F9", scale=10, ttl=1.0)
            elif k == EventKind.TROPHY_PLACED:
                ped_id = pl.get("pedestal_id")
                sdef = STRUCTURES.get(ped_id) if isinstance(ped_id, str) else None
                col_hex = sdef.color_hex if sdef is not None else "#FACC15"
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.0, hero_pos[2], col_hex, 14)
                self._spawn_ring(hero_pos[0], hero_pos[1] + 0.2, hero_pos[2], col_hex, 3.8, ttl=0.6)
            elif k == EventKind.STRUCTURE_DAMAGED:
                spos = _safe_pos(pl.get("pos"), hero_pos)
                st_type = pl.get("structure_type")
                col_hex = STRUCTURES[st_type].color_hex if isinstance(st_type, str) and st_type in STRUCTURES else "#94A3B8"
                self._spawn_burst(spos[0] + 0.5, spos[1] + 0.6, spos[2] + 0.5, col_hex, 5)
            elif k == EventKind.VEHICLE_RECLAIMED:
                vpos = _safe_pos(pl.get("pos"), hero_pos)
                self._spawn_burst(vpos[0], vpos[1] + 0.4, vpos[2], "#CBD5E1", 8)
            elif k == EventKind.VEHICLE_TOGGLE:
                self._spawn_burst(hero_pos[0], hero_pos[1] + 0.25, hero_pos[2], "#CBD5E1", 5)
            elif k == EventKind.DOOR_TOGGLE:
                x = _safe_float(pl.get("x"), hero_pos[0])
                y = _safe_float(pl.get("y"), hero_pos[1])
                z = _safe_float(pl.get("z"), hero_pos[2])
                self._spawn_burst(x + 0.5, y + 0.7, z + 0.5, "#B07D4F", 4)
            elif k == EventKind.CRAFT_DONE:
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.0, hero_pos[2], "#38BDF8", 8)
            elif k == EventKind.UPGRADE_DONE:
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.0, hero_pos[2], "#FACC15", 12)
            elif k == EventKind.RAID_START:
                self._spawn_ring(hero_pos[0], hero_pos[1] + 0.2, hero_pos[2], "#EF4444", 5.5, ttl=0.65)
            elif k == EventKind.DUSK_WARNING:
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.2, hero_pos[2], "#FB923C", 6)
            elif k == EventKind.STARVATION_WARNING:
                self._spawn_burst(hero_pos[0], hero_pos[1] + 1.0, hero_pos[2], "#F87171", 5)

    def _spawn_burst(self, x: float, y: float, z: float, hex_col: str, count: int) -> None:
        rgb = _hex_to_rgb255(hex_col)
        c = color.rgba32(rgb[0], rgb[1], rgb[2], 255)
        self._evict_particle_if_needed(count)
        for _ in range(count):
            ent = Entity(parent=self.root, model="cube", color=c, scale=0.14, position=(x, y, z), unlit=True)
            ang = random.uniform(0.0, math.tau)
            spd = random.uniform(1.8, 4.6)
            ttl = random.uniform(0.24, 0.48)
            self.particles.append(_Particle(ent, math.cos(ang) * spd, random.uniform(2.0, 4.8), math.sin(ang) * spd, ttl, rgb, kind="spark"))

    def _spawn_ring(self, x: float, y: float, z: float, hex_col: str, radius: float, ttl: float = 0.45) -> None:
        rgb = _hex_to_rgb255(hex_col)
        self._evict_particle_if_needed(1)
        root, bars = _build_square_ring(self.root, rgb, alpha=210, thickness=0.07)
        root.position = (x, y, z)
        start_r = max(0.25, radius * 0.25)
        root.scale = (start_r, 1.0, start_r)
        self.particles.append(_Particle(root, 0.0, 0.0, 0.0, ttl, rgb, kind="ring", target_radius=max(0.5, radius), extra_bars=bars))

    def _spawn_tracer(
        self,
        origin: tuple[float, float, float],
        target: tuple[float, float, float],
        hex_col: str,
        ttl: float = 0.20,
    ) -> None:
        if not (all(_finite_opt(v) is not None for v in origin) and all(_finite_opt(v) is not None for v in target)):
            return
        dist = math.hypot(target[0] - origin[0], target[1] - origin[1], target[2] - origin[2])
        if not math.isfinite(dist) or dist <= 0.05:
            return
        rgb = _hex_to_rgb255(hex_col)
        self._evict_particle_if_needed(1)
        mx = (origin[0] + target[0]) * 0.5
        my = (origin[1] + target[1]) * 0.5
        mz = (origin[2] + target[2]) * 0.5
        beam = Entity(
            parent=self.root,
            model="cube",
            color=color.rgba32(rgb[0], rgb[1], rgb[2], 230),
            scale=(0.06, 0.06, max(0.2, dist)),
            position=(mx, my, mz),
            unlit=True,
        )
        beam.setTransparency(True)
        beam.look_at(UVec3(target[0], target[1], target[2]))
        self.particles.append(_Particle(beam, 0.0, 0.0, 0.0, ttl, rgb, kind="tracer"))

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
            destroy(old.ent)
        rgb = _hex_to_rgb255(hex_col)
        t = Text(
            text=txt,
            parent=self.root,
            position=(x + random.uniform(-0.18, 0.18), y, z + random.uniform(-0.18, 0.18)),
            scale=scale,
            color=color.rgba32(rgb[0], rgb[1], rgb[2], 255),
            billboard=True,
            unlit=True,
        )
        self.float_texts.append(_FloatingText(t, ttl, rgb))

    def _hide_weapon_parts(self) -> None:
        self._weapon_guard.enabled = False
        self._weapon_head.enabled = False
        self._weapon_tip.enabled = False
        self._weapon_arc_top.enabled = False
        self._weapon_arc_bot.enabled = False

    def _update_hero_weapon(self, sim: SimulationEngine) -> None:
        """활성 핫바 아이템 또는 유효 장착 무기 기준으로 실루엣과 색상을 갱신한다."""
        active = sim.active_item_stack()
        display_id: str | None = None
        if active is not None and active.item_id in ITEMS:
            display_id = active.item_id
        else:
            eff_wid = sim.effective_weapon_id()
            if eff_wid is not None and eff_wid in ITEMS:
                display_id = eff_wid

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

        if kind == "weapon_sword":
            self._weapon_blade.scale = (0.10, 0.16, 1.12)
            self._weapon_blade.position = (0, 0, 0.56)
            self._weapon_guard.enabled = True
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
        """장착 중인 방어구(sim.inventory.equipment['armor']) 색상을 몸통/어깨 패드에 반영한다."""
        armor_stack = sim.inventory.equipment.get("armor")
        if armor_stack is not None and armor_stack.item_id in ITEMS:
            acol = color.hex(ITEMS[armor_stack.item_id].color_hex)
            self._hero_torso.color = acol
            self._hero_shoulder_l.enabled = True
            self._hero_shoulder_r.enabled = True
            self._hero_shoulder_l.color = acol
            self._hero_shoulder_r.color = acol
        else:
            self._hero_torso.color = color.hex(_DEFAULT_ARMOR_HEX)
            self._hero_shoulder_l.enabled = False
            self._hero_shoulder_r.enabled = False

    def _preview_range_spec(self, sim: SimulationEngine) -> tuple[float, tuple[int, int, int]] | None:
        """건축 고스트 프리뷰 시 표시할 포탑·함정·모닥불 효과 반경을 반환한다."""
        active = sim.active_item_stack()
        if active is None or active.item_id not in ITEMS:
            return None
        stype = ITEMS[active.item_id].place_structure
        if stype == "arrow_turret":
            return (STRUCTURES["arrow_turret"].turret_range, (56, 189, 248))
        if stype == "spike_trap":
            return (STRUCTURES["spike_trap"].trap_range, (248, 113, 113))
        if stype == "slow_trap":
            return (STRUCTURES["slow_trap"].trap_range, (74, 222, 128))
        if stype == "campfire":
            return (STATION_RADIUS, (251, 146, 60))
        return None

    def _layout_range_ring(self, radius: float) -> None:
        """반경 변화와 무관하게 일정한 두께로 4개 테두리 막대를 배치한다."""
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

    def sync(
        self,
        sim: SimulationEngine,
        dt: float,
        target_block: tuple[int, int, int] | None,
        place_block: tuple[int, int, int] | None,
    ) -> None:
        """용사·몬스터·탈것·낚싯줄·고스트 프리뷰·범위 링·파티클을 갱신한다."""
        safe_dt = _safe_dt(dt)
        play_t = _safe_time(sim.play_seconds)
        p = sim.player
        self.hero.enabled = True
        riding_veh = sim.vehicles.get(p.riding_vehicle_id) if p.riding_vehicle_id else None
        hero_y_offset = -0.06 if riding_veh is not None else 0.0
        px = _finite_or(p.pos.x, _finite_or(self.hero.x, 0.0))
        py = _finite_or(p.pos.y, _finite_or(self.hero.y, 0.0))
        pz = _finite_or(p.pos.z, _finite_or(self.hero.z, 0.0))
        self.hero.position = (px, py + hero_y_offset, pz)
        fx = _finite_opt(p.facing_x)
        fz = _finite_opt(p.facing_z)
        if fx is not None and fz is not None:
            yaw = math.degrees(math.atan2(fx, fz))
        else:
            yaw = _finite_or(self.hero.rotation_y, 0.0)
        self.hero.rotation_y = yaw

        # 탑승 좌석 자세 / 걷기 다리 스윙
        if riding_veh is not None:
            self._hero_leg_l.rotation_x = -80.0
            self._hero_leg_r.rotation_x = -80.0
        else:
            vx = _finite_or(p.vel.x, 0.0)
            vz = _finite_or(p.vel.z, 0.0)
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
            self._hero_leg_l.rotation_x = swing
            self._hero_leg_r.rotation_x = -swing

        # 방어구 외형 및 무기/도구 실루엣
        self._update_hero_armor(sim)
        self._update_hero_weapon(sim)
        if self._swing_timer > 0.0:
            self._swing_timer = max(0.0, self._swing_timer - safe_dt)
            prog = 1.0 - self._swing_timer / max(0.05, self._swing_duration)
            arc = 165.0 if self._swing_heavy else 135.0
            start = -80.0 if self._swing_heavy else -65.0
            self._weapon_pivot.rotation_y = self._swing_dir * (start + prog * arc)
        else:
            self._weapon_pivot.rotation_y = 0.0

        # 피격 무적 깜빡임
        inv_t = _safe_float(p.hit_inv_timer, 0.0, 0.0, 1e6)
        self.hero.visible = not (inv_t > 0.0 and int(inv_t * 20.0) % 2 == 0)

        # 타겟 아웃라인 / 건축 고스트 (sim.can_place_active_at 위임) + 효과 범위 링
        if p.build_mode and place_block is not None:
            bx, by, bz = place_block
            self.ghost_box.enabled = True
            self.ghost_box.position = (bx + 0.5, by + 0.5, bz + 0.5)
            self.ghost_box.rotation_y = p.build_rotation * 90
            valid = bool(sim.can_place_active_at(place_block, target_block))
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
        elif target_block is not None:
            tx, ty, tz = target_block
            self.target_outline.enabled = True
            self.target_outline.position = (tx + 0.5, ty + 0.5, tz + 0.5)
            self.ghost_box.enabled = False
            self.range_ring.enabled = False
        else:
            self.target_outline.enabled = False
            self.ghost_box.enabled = False
            self.range_ring.enabled = False

        # 탈것(광산 수레/나룻배) 동기화
        v_ids = set(sim.vehicles.keys())
        for vid in list(self.vehicle_nodes.keys()):
            if vid not in v_ids:
                destroy(self.vehicle_nodes.pop(vid))
        for veh in sim.vehicles.values():
            ent = self.vehicle_nodes.get(veh.vehicle_id)
            if ent is None:
                ent = self._build_vehicle_entity(veh.kind)
                self.vehicle_nodes[veh.vehicle_id] = ent
            if _is_finite_vec3(veh.pos):
                ent.position = (float(veh.pos.x), float(veh.pos.y), float(veh.pos.z))
            ent.rotation_y = _finite_or(veh.yaw, _finite_or(ent.rotation_y, 0.0))

        # 낚시 찌 및 낚싯줄 동기화
        bp = sim.fishing.bobber_pos
        if sim.fishing.active and _is_finite_vec3(bp):
            bpx, bpy, bpz = float(bp.x), float(bp.y), float(bp.z)
            self.bobber.enabled = True
            bob = 0.22 * math.sin(self._walk_phase * 2.5 + play_t * 12.0) if sim.fishing.phase == "bite" else 0.04 * math.sin(play_t * 3.0)
            by = bpy + bob
            self.bobber.position = (bpx, by, bpz)
            self.bobber.color = color.hex("#FACC15") if sim.fishing.phase == "bite" else color.hex("#EF4444")

            yaw_rad = math.radians(yaw)
            hx = px + math.sin(yaw_rad) * 0.65
            hy = py + 1.25 + hero_y_offset
            hz = pz + math.cos(yaw_rad) * 0.65
            dist = math.hypot(bpx - hx, by - hy, bpz - hz)
            if math.isfinite(dist) and dist > 0.05:
                self.fishing_line.enabled = True
                self.fishing_line.position = ((hx + bpx) * 0.5, (hy + by) * 0.5, (hz + bpz) * 0.5)
                self.fishing_line.scale = (0.025, 0.025, dist)
                self.fishing_line.look_at(UVec3(bpx, by, bpz))
            else:
                self.fishing_line.enabled = False
        else:
            self.bobber.enabled = False
            self.fishing_line.enabled = False

        # 몬스터 동기화 (피격 섬광 > 둔화 냉기 > 기본색, 보스 2페이즈 진홍빛 오라/맥동)
        m_ids = {m.entity_id for m in sim.monsters}
        for mid in list(self.mob_nodes.keys()):
            if mid not in m_ids:
                destroy(self.mob_nodes.pop(mid))
        for mob in sim.monsters:
            ent = self.mob_nodes.get(mob.entity_id)
            if ent is None:
                ent = self._build_monster_entity(mob)
                self.mob_nodes[mob.entity_id] = ent
            if _is_finite_vec3(mob.pos):
                ent.position = (float(mob.pos.x), float(mob.pos.y), float(mob.pos.z))
            mfx = _finite_opt(mob.facing_x)
            mfz = _finite_opt(mob.facing_z)
            if mfx is not None and mfz is not None:
                ent.rotation_y = math.degrees(math.atan2(mfx, mfz))
            body = ent._body  # type: ignore[attr-defined]
            if mob.hurt_flash > 0.0:
                body.color = color.white
            elif mob.slow_timer > 0.0:
                br, bg, bb = ent._base_rgb  # type: ignore[attr-defined]
                body.color = color.rgb32(
                    _clamp_byte(br * 0.4 + 56.0 * 0.6),
                    _clamp_byte(bg * 0.4 + 189.0 * 0.6),
                    _clamp_byte(bb * 0.4 + 248.0 * 0.6),
                )
            else:
                body.color = ent._base_color  # type: ignore[attr-defined]

            if getattr(ent, "_is_boss", False):
                crown = getattr(ent, "_crown", None)
                aura = getattr(ent, "_p2_aura", None)
                if mob.boss_phase >= 2:
                    pulse = 1.0 + 0.04 * math.sin(play_t * 8.0)
                    ent.scale = (pulse, pulse, pulse)
                    if crown is not None:
                        crown.color = color.hex("#F43F5E")
                    if aura is not None:
                        aura.enabled = True
                        aura_a = _clamp_byte(56.0 + 36.0 * (0.5 + 0.5 * math.sin(play_t * 10.0)))
                        aura.color = color.rgba32(244, 63, 94, aura_a)
                else:
                    ent.scale = (1.0, 1.0, 1.0)
                    if crown is not None:
                        crown.color = color.hex("#FACC15")
                    if aura is not None:
                        aura.enabled = False

            hp_bar = getattr(ent, "_hp_bar", None)
            if hp_bar is not None:
                hp_root, hp_fill = hp_bar
                hp_val = _finite_or(mob.hp, 0.0)
                max_hp_val = max(1.0, _finite_or(mob.max_hp, 1.0))
                if hp_val < max_hp_val:
                    hp_root.enabled = True
                    ratio = hp_val / max_hp_val
                    ratio = max(0.0, min(1.0, ratio if math.isfinite(ratio) else 0.0))
                    hp_fill.scale_x = 0.86 * ratio
                else:
                    hp_root.enabled = False

        # 투사체 동기화
        p_ids = {pr.proj_id for pr in sim.projectiles}
        for pid in list(self.proj_nodes.keys()):
            if pid not in p_ids:
                destroy(self.proj_nodes.pop(pid))
        for pr in sim.projectiles:
            ent = self.proj_nodes.get(pr.proj_id)
            if ent is None:
                ent = Entity(parent=self.root, model="cube", color=color.hex(pr.color_hex), scale=(0.24, 0.24, 0.42), unlit=True)
                self.proj_nodes[pr.proj_id] = ent
            if _is_finite_vec3(pr.pos):
                ent.position = (float(pr.pos.x), float(pr.pos.y), float(pr.pos.z))

        # 드랍 아이템 동기화
        d_ids = {d.drop_id for d in sim.drops}
        for did in list(self.drop_nodes.keys()):
            if did not in d_ids:
                destroy(self.drop_nodes.pop(did))
        for d in sim.drops:
            ent = self.drop_nodes.get(d.drop_id)
            if ent is None:
                c = ITEMS[d.item_id].color_hex if d.item_id in ITEMS else "#F8FAFC"
                ent = Entity(parent=self.root, model="cube", color=color.hex(c), scale=0.30, unlit=True)
                self.drop_nodes[d.drop_id] = ent
            bphase = _finite_or(d.bob_phase, 0.0) % math.tau
            if _is_finite_vec3(d.pos):
                ent.position = (float(d.pos.x), float(d.pos.y) + 0.14 * math.sin(bphase), float(d.pos.z))
            ent.rotation_y = (bphase * 55.0) % 360.0

        # 파티클·확산 링·트레이서 및 플로팅 텍스트 갱신
        for pt in list(self.particles):
            pt.ttl -= safe_dt
            if pt.ttl <= 0.0:
                destroy(pt.ent)
                self.particles.remove(pt)
                continue
            life_ratio = max(0.0, min(1.0, pt.ttl / pt.max_ttl))
            r, g, b = pt.base_rgb
            if pt.kind == "ring":
                cur_r = pt.target_radius * (0.25 + 0.75 * (1.0 - life_ratio))
                pt.ent.scale = (cur_r, 1.0, cur_r)
                bar_col = color.rgba32(r, g, b, _clamp_byte(210.0 * life_ratio))
                for bar in pt.extra_bars:
                    bar.color = bar_col
            elif pt.kind == "tracer":
                pt.ent.color = color.rgba32(r, g, b, _clamp_byte(230.0 * life_ratio))
            else:
                pt.vy -= 11.0 * safe_dt
                pt.ent.position += UVec3(pt.vx * safe_dt, pt.vy * safe_dt, pt.vz * safe_dt)
                pt.ent.scale = max(0.02, pt.ttl * 0.35)

        for ft in list(self.float_texts):
            ft.ttl -= safe_dt
            if ft.ttl <= 0.0:
                destroy(ft.ent)
                self.float_texts.remove(ft)
                continue
            ft.ent.y += ft.vy * safe_dt
            alpha = _clamp_byte(255.0 * max(0.0, min(1.0, ft.ttl / ft.max_ttl)))
            r, g, b = ft.base_rgb
            ft.ent.color = color.rgba32(r, g, b, alpha)
