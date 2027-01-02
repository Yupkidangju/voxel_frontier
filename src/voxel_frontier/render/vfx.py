"""물리 연동 3D VFX 풀(회전·바운스 파편, 가산 베기 아크, 16세그먼트 충격파, 물결·잔상·PhysicsCue).

Spec: PROJECT.md §3 F14, §5.7
Invariant: 모듈 최상위에서 ursina/panda3d를 import하지 않는다(지연 임포트로 스텁 격리 유지).
"""

from __future__ import annotations

import math
import random
from typing import Any, Sequence

from voxel_frontier.render.mesh_builders import (
    _clamp_byte,
    _hex_to_rgb255,
    _rgb_tinted,
    _safe_float,
    _safe_int,
    build_ring_mesh,
    build_slash_arc_mesh,
)
from voxel_frontier.render.shaders import apply_additive_blend, apply_alpha_transparency


_WORLD_BOUND = 1e6

_WEAPON_TIER_COLORS: tuple[tuple[str, str, str], ...] = (
    # Longest / most-specific prefixes first so frost_iron/frostwyrm/architect never collide.
    ("architect", "#A855F7", "#F0ABFC"),
    ("frostwyrm", "#0EA5E9", "#BAE6FD"),
    ("frost_iron", "#7DD3FC", "#E0F2FE"),
    ("volcanic", "#EA580C", "#FDBA74"),
    ("reaper", "#991B1B", "#FCA5A5"),
    ("obsidian", "#7E22CE", "#D8B4FE"),
    ("aether", "#C084FC", "#F3E8FF"),
    ("rune", "#60A5FA", "#DBEAFE"),
    ("shadow", "#6D28D9", "#C4B5FD"),
    ("amber", "#F59E0B", "#FDE68A"),
    ("frost", "#38BDF8", "#E0F2FE"),
    ("silver", "#F1F5F9", "#FFFFFF"),
    ("bronze", "#CD7F32", "#FDBA74"),
    ("crystal", "#38E0F0", "#67E8F9"),
    ("iron", "#CBD5E1", "#E2E8F0"),
    ("copper", "#D97742", "#FDBA74"),
    ("treant", "#22C55E", "#86EFAC"),
    ("hunter", "#B45309", "#FCD34D"),
    ("pine", "#A16207", "#FDE047"),
    ("stone", "#9CA3AF", "#E5E7EB"),
    ("wood", "#EAB676", "#FEF3C7"),
)

# All 15 active skills mapped to distinct (primary_hex, accent_hex, secondary_kind).
# secondary_kind never uses "ring" (SKILL_CAST emits exactly 1 ring per cast).
SKILL_VFX_THEMES: dict[str, tuple[str, str, str]] = {
    "whirlwind": ("#38BDF8", "#BAE6FD", "shockwave"),
    "ground_slam": ("#F97316", "#FEF08A", "shockwave"),
    "piercing_lunge": ("#EF4444", "#FCA5A5", "tracer"),
    "shield_bash": ("#FACC15", "#FEF08A", "spark"),
    "berserk_roar": ("#DC2626", "#FB923C", "spark"),
    "arrow_volley": ("#FBBF24", "#FEF08A", "tracer"),
    "venom_rain": ("#22C55E", "#86EFAC", "droplet"),
    "shadow_step": ("#7C3AED", "#C4B5FD", "afterimage"),
    "grappling_hook": ("#06B6D4", "#CFFAFE", "tracer"),
    "hunters_mark": ("#FB7185", "#FECDD3", "pillar"),
    "vital_surge": ("#4ADE80", "#BBF7D0", "mote"),
    "frost_nova": ("#67E8F9", "#E0F2FE", "debris"),
    "chain_lightning": ("#60A5FA", "#FEF08A", "tracer"),
    "meteor_strike": ("#EA580C", "#FDE047", "pillar"),
    "crystal_aegis": ("#A78BFA", "#38E0F0", "pillar"),
}

# All 16 bosses mapped to distinct (primary_hex, accent_hex, pattern_family).
BOSS_VFX_THEMES: dict[str, tuple[str, str, str]] = {
    # Forest / Meadow
    "goblin_warlord": ("#84CC16", "#FDE047", "charge"),
    "alpha_bloodwolf": ("#DC2626", "#FCA5A5", "charge"),
    "broodmother_arachne": ("#7E22CE", "#4ADE80", "projectile"),
    "elder_treant_warden": ("#16A34A", "#86EFAC", "aoe"),
    "forest_guardian": ("#10B981", "#6EE7B7", "aoe"),
    # Snow / Frost / Mountain
    "frost_tyrant_yeti": ("#7DD3FC", "#E0F2FE", "charge"),
    "frostwyrm_drake": ("#0EA5E9", "#BAE6FD", "projectile"),
    "mountain_golem_boss": ("#94A3B8", "#FDBA74", "aoe"),
    # Volcanic / Obsidian / Magma
    "obsidian_crusher": ("#A855F7", "#F97316", "aoe"),
    "volcanic_behemoth": ("#EA580C", "#FDE047", "aoe"),
    # Ancient Crystal
    "crystal_arbiter": ("#06B6D4", "#67E8F9", "projectile"),
    "ancient_rune_sentinel": ("#3B82F6", "#93C5FD", "projectile"),
    "crystal_lord": ("#8B5CF6", "#38E0F0", "projectile"),
    # Rare / Void / Reaper / Gold
    "golden_slime_king": ("#FACC15", "#FEF08A", "aoe"),
    "midnight_reaper": ("#9333EA", "#F43F5E", "charge"),
    "void_architect": ("#C026D3", "#38BDF8", "projectile"),
}


def _classify_boss_pattern(pattern: Any) -> str:
    """Classify a boss special_pattern string into charge / projectile / aoe."""
    if not isinstance(pattern, str) or not pattern.strip():
        return "aoe"
    pat = pattern.lower()
    if any(tok in pat for tok in ("charge", "leap", "blink", "dash", "rush")):
        return "charge"
    if any(tok in pat for tok in ("laser", "barrage", "shot", "breath", "rift", "prison", "web")):
        return "projectile"
    return "aoe"


def _is_hex_color(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    s = value.strip()
    if not s.startswith("#") or len(s) not in (4, 7):
        return False
    return all(ch in "0123456789abcdefABCDEF" for ch in s[1:])


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{_clamp_byte(rgb[0]):02X}{_clamp_byte(rgb[1]):02X}{_clamp_byte(rgb[2]):02X}"


def resolve_skill_vfx_theme(skill_id: Any) -> tuple[str, str, str]:
    """Return (primary_hex, accent_hex, secondary_kind) for a skill id."""
    if isinstance(skill_id, str):
        theme = SKILL_VFX_THEMES.get(skill_id)
        if theme is not None:
            return theme
    return ("#4ADE80", "#BBF7D0", "spark")


def resolve_boss_vfx_theme(
    enemy_id: Any,
    body_color: Any = None,
    pattern: Any = None,
) -> tuple[str, str, str]:
    """Return (primary_hex, accent_hex, pattern_family) for a boss."""
    eid = enemy_id if isinstance(enemy_id, str) else ""
    theme = BOSS_VFX_THEMES.get(eid)
    has_pat = isinstance(pattern, str) and bool(pattern.strip())
    if theme is not None:
        fam = _classify_boss_pattern(pattern) if has_pat else theme[2]
        return (theme[0], theme[1], fam)
    fam = _classify_boss_pattern(pattern)
    if _is_hex_color(body_color):
        prim = body_color.strip()
        rgb = _hex_to_rgb255(prim)
        accent = _rgb_to_hex(_rgb_tinted(rgb, 1.35))
        return (prim, accent, fam)
    return ("#F43F5E", "#FDBA74", fam)



def _finite_opt(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        fv = float(val)
    except (TypeError, ValueError, OverflowError):
        return None
    return fv if math.isfinite(fv) else None


def _world_coord_opt(val: Any) -> float | None:
    fv = _finite_opt(val)
    if fv is None or abs(fv) > _WORLD_BOUND:
        return None
    return fv


def _safe_world_coord(val: Any, fallback: float = 0.0) -> float:
    fv = _world_coord_opt(val)
    return fv if fv is not None else fallback


def _extract_vec3(vec: Any, *, max_abs: float = _WORLD_BOUND) -> tuple[float, float, float] | None:
    if vec is None:
        return None
    if isinstance(vec, (tuple, list)) and len(vec) >= 3:
        x = _finite_opt(vec[0])
        y = _finite_opt(vec[1])
        z = _finite_opt(vec[2])
        if x is None or y is None or z is None:
            return None
        if abs(x) > max_abs or abs(y) > max_abs or abs(z) > max_abs:
            return None
        return (x, y, z)
    try:
        x = _finite_opt(vec.x)
        y = _finite_opt(vec.y)
        z = _finite_opt(vec.z)
    except AttributeError:
        return None
    if x is None or y is None or z is None:
        return None
    if abs(x) > max_abs or abs(y) > max_abs or abs(z) > max_abs:
        return None
    return (x, y, z)


def _safe_vec3_tuple(
    vec: Any,
    fallback: tuple[float, float, float],
    lo: float = -_WORLD_BOUND,
    hi: float = _WORLD_BOUND,
) -> tuple[float, float, float]:
    if isinstance(vec, (tuple, list)) and len(vec) >= 3:
        return (
            _safe_float(vec[0], fallback[0], lo, hi),
            _safe_float(vec[1], fallback[1], lo, hi),
            _safe_float(vec[2], fallback[2], lo, hi),
        )
    if vec is not None:
        try:
            return (
                _safe_float(vec.x, fallback[0], lo, hi),
                _safe_float(vec.y, fallback[1], lo, hi),
                _safe_float(vec.z, fallback[2], lo, hi),
            )
        except AttributeError:
            pass
    return fallback


def _safe_range(
    rng: Any,
    default_lo: float,
    default_hi: float,
    lo: float = -1e4,
    hi: float = 1e4,
) -> tuple[float, float]:
    if not isinstance(rng, (tuple, list)) or len(rng) < 2:
        return (default_lo, default_hi)
    a = _safe_float(rng[0], default_lo, lo, hi)
    b = _safe_float(rng[1], default_hi, lo, hi)
    return (a, b) if a <= b else (b, a)


def _safe_destroy(ent: Any) -> None:
    if ent is None:
        return
    try:
        from ursina import destroy
    except Exception:  # noqa: BLE001
        return
    try:
        destroy(ent)
    except Exception:  # noqa: BLE001
        pass


def scale_count(base: int, quality: str, *, min_count: int = 1) -> int:
    """그래픽 품질('high'|'medium')에 따라 파티클 생성 수를 안전하게 조정한다."""
    b = _safe_int(base, 0, 0, 1000)
    if b == 0:
        return 0
    mc = _safe_int(min_count, 1, 0, 1000)
    if isinstance(quality, str) and quality.strip().lower() == "medium":
        return max(mc, (b + 1) // 2)
    return b


def resolve_slash_color(weapon_id: str | None, weapon_kind: str = "", *, is_heavy: bool = False, combo_step: int = 0) -> str:
    """무기 티어 및 강공격/콤보 피니셔 여부에 따라 베기 아크 색상을 결정한다."""
    wid = weapon_id.lower() if isinstance(weapon_id, str) else ""
    wkind = weapon_kind if isinstance(weapon_kind, str) else ""
    cstep = _safe_int(combo_step, 0, 0, 100)
    heavy = bool(is_heavy)
    for prefix, base_hex, fin_hex in _WEAPON_TIER_COLORS:
        if prefix in wid:
            return fin_hex if (heavy or cstep >= 2) else base_hex
    if heavy or cstep >= 2:
        return "#FEF08A"
    if wkind == "weapon_axe":
        return "#FDBA74"
    return "#E2E8F0"


_ENTITY_POOLS: dict[tuple[int, object], list[Any]] = {}
_POOL_CAPS: dict[str, int] = {
    "cube_unlit_opaque": 64,
    "cube_unlit_alpha": 64,
    "cube_lit_debris": 64,
    "cube_afterimage": 16,
    "cube_pillar": 16,
    "ring": 16,
    "slash": 8,
}


def _pool_cap_for(pool_key: object) -> int:
    if isinstance(pool_key, tuple) and pool_key:
        return _POOL_CAPS.get(str(pool_key[0]), 16)
    return _POOL_CAPS.get(str(pool_key), 32)


def _acquire_pooled_entity(root: Any, pool_key: object) -> Any | None:
    """동일 root·렌더 상태 버킷의 비활성 풀 엔티티를 꺼내 재사용한다."""
    bucket = _ENTITY_POOLS.get((id(root), pool_key))
    while bucket:
        ent = bucket.pop()
        if getattr(ent, "destroyed", False):
            continue
        if getattr(ent, "parent", None) is not root:
            _safe_destroy(ent)
            continue
        ent.enabled = True
        return ent
    return None


def _release_particle(pt: Particle) -> None:
    """만료/축출된 파티클 엔티티를 풀로 반환하거나 상한 초과 시 파괴한다."""
    ent = getattr(pt, "ent", None)
    if ent is None:
        return
    pool_key = getattr(pt, "pool_key", None)
    root_id = getattr(pt, "root_id", 0)
    if pool_key is not None and root_id and not getattr(ent, "destroyed", False):
        key = (root_id, pool_key)
        bucket = _ENTITY_POOLS.setdefault(key, [])
        if len(bucket) < _pool_cap_for(pool_key):
            try:
                ent.enabled = False
                bucket.append(ent)
                return
            except Exception:  # noqa: BLE001
                pass
    _safe_destroy(ent)


def clear_pool(root: Any | None = None) -> None:
    """지정 root(또는 전체)의 대기 중인 풀 엔티티를 모두 파괴한다."""
    if root is None:
        for bucket in list(_ENTITY_POOLS.values()):
            for ent in bucket:
                _safe_destroy(ent)
        _ENTITY_POOLS.clear()
        return
    rid = id(root)
    for key in [k for k in _ENTITY_POOLS if k[0] == rid]:
        for ent in _ENTITY_POOLS.pop(key, ()):
            _safe_destroy(ent)


class Particle:
    """물리 연동 3D 파티클·파편·충격파·베기 아크·잔상 상태."""

    __slots__ = (
        "ent",
        "px",
        "py",
        "pz",
        "vx",
        "vy",
        "vz",
        "ttl",
        "max_ttl",
        "kind",
        "base_rgb",
        "target_radius",
        "extra_bars",
        "rot_x",
        "rot_y",
        "rot_z",
        "rot_vx",
        "rot_vy",
        "rot_vz",
        "gravity",
        "restitution",
        "friction",
        "bounce_world",
        "bounces",
        "max_bounces",
        "base_scale",
        "start_radius",
        "base_alpha",
        "yaw_spin",
        "root_id",
        "pool_key",
    )

    def __init__(
        self,
        ent: Any,
        vx: float,
        vy: float,
        vz: float,
        ttl: float,
        base_rgb: tuple[int, int, int],
        kind: str = "spark",
        target_radius: float = 1.0,
        extra_bars: tuple[Any, ...] = (),
        *,
        pos: tuple[float, float, float] = (0.0, 0.0, 0.0),
        rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
        rot_vel: tuple[float, float, float] = (0.0, 0.0, 0.0),
        gravity: float = 11.0,
        restitution: float = 0.42,
        friction: float = 0.68,
        bounce_world: bool = False,
        max_bounces: int = 3,
        base_scale: float = 0.14,
        start_radius: float = 0.25,
        base_alpha: int = 230,
        yaw_spin: float = 0.0,
        root_id: int = 0,
        pool_key: object = None,
    ) -> None:
        self.ent = ent
        p_pos = _safe_vec3_tuple(pos, (0.0, 0.0, 0.0))
        self.px = p_pos[0]
        self.py = p_pos[1]
        self.pz = p_pos[2]
        self.vx = _safe_float(vx, 0.0, -1e4, 1e4)
        self.vy = _safe_float(vy, 0.0, -1e4, 1e4)
        self.vz = _safe_float(vz, 0.0, -1e4, 1e4)
        safe_ttl = max(0.05, _safe_float(ttl, 0.35, 0.05, 10.0))
        self.ttl = safe_ttl
        self.max_ttl = safe_ttl
        self.kind = kind if isinstance(kind, str) and kind else "spark"
        if isinstance(base_rgb, (tuple, list)) and len(base_rgb) >= 3:
            self.base_rgb = (
                _clamp_byte(base_rgb[0]),
                _clamp_byte(base_rgb[1]),
                _clamp_byte(base_rgb[2]),
            )
        else:
            self.base_rgb = (248, 250, 252)
        self.target_radius = _safe_float(target_radius, 1.0, 0.1, 64.0)
        self.extra_bars = tuple(extra_bars) if isinstance(extra_bars, (tuple, list)) else ()
        p_rot = _safe_vec3_tuple(rot, (0.0, 0.0, 0.0), -1e4, 1e4)
        self.rot_x = p_rot[0]
        self.rot_y = p_rot[1]
        self.rot_z = p_rot[2]
        p_rvel = _safe_vec3_tuple(rot_vel, (0.0, 0.0, 0.0), -1e4, 1e4)
        self.rot_vx = p_rvel[0]
        self.rot_vy = p_rvel[1]
        self.rot_vz = p_rvel[2]
        self.gravity = _safe_float(gravity, 11.0, -20.0, 60.0)
        self.restitution = _safe_float(restitution, 0.42, 0.0, 0.95)
        self.friction = _safe_float(friction, 0.68, 0.0, 1.0)
        self.bounce_world = bool(bounce_world)
        self.bounces = 0
        self.max_bounces = _safe_int(max_bounces, 3, 0, 16)
        self.base_scale = _safe_float(base_scale, 0.14, 0.02, 10.0)
        self.start_radius = _safe_float(start_radius, 0.25, 0.05, 32.0)
        self.base_alpha = _clamp_byte(base_alpha)
        self.yaw_spin = _safe_float(yaw_spin, 0.0, -1440.0, 1440.0)
        self.root_id = int(root_id) if isinstance(root_id, int) else 0
        self.pool_key = pool_key


def evict_particles(particles: list[Particle], incoming: int, max_particles: int) -> None:
    """파티클 상한을 넘기지 않도록 가장 오래된 항목부터 안전하게 제거한다."""
    if not isinstance(particles, list):
        return
    inc = _safe_int(incoming, 0, 0, 10000)
    cap = _safe_int(max_particles, 120, 1, 10000)
    while len(particles) + inc > cap and particles:
        old = particles.pop(0)
        _release_particle(old)


def spawn_burst(
    root: Any,
    particles: list[Particle],
    x: float,
    y: float,
    z: float,
    hex_col: str,
    count: int,
    *,
    max_particles: int = 120,
    kind: str = "spark",
    gravity: float = 11.0,
    speed_range: tuple[float, float] = (1.8, 4.6),
    up_range: tuple[float, float] = (2.0, 4.8),
    scale: float = 0.14,
    ttl_range: tuple[float, float] = (0.24, 0.48),
    alpha: int = 255,
) -> None:
    """표준 구형 폭발 파티클 묶음을 생성한다."""
    if root is None or not isinstance(particles, list):
        return
    from ursina import Entity, color

    sx = _safe_world_coord(x, 0.0)
    sy = _safe_world_coord(y, 0.0)
    sz = _safe_world_coord(z, 0.0)
    cap = _safe_int(max_particles, 120, 1, 10000)
    n = _safe_int(count, 0, 0, cap)
    if n <= 0:
        return

    rgb = _hex_to_rgb255(hex_col)
    a_byte = _clamp_byte(alpha)
    col = color.rgba32(rgb[0], rgb[1], rgb[2], a_byte)
    sc = _safe_float(scale, 0.14, 0.03, 1.5)
    spd_lo, spd_hi = _safe_range(speed_range, 1.8, 4.6, 0.0, 40.0)
    up_lo, up_hi = _safe_range(up_range, 2.0, 4.8, -20.0, 40.0)
    ttl_lo, ttl_hi = _safe_range(ttl_range, 0.24, 0.48, 0.05, 10.0)
    pkind = kind if isinstance(kind, str) and kind else "spark"
    evict_particles(particles, n, cap)
    pool_key = "cube_unlit_alpha" if a_byte < 250 else "cube_unlit_opaque"
    rid = id(root)

    for _ in range(n):
        ent = _acquire_pooled_entity(root, pool_key)
        if ent is not None:
            ent.color = col
            ent.scale = (sc, sc, sc)
            ent.position = (sx, sy, sz)
            ent.rotation_x = 0.0
            ent.rotation_y = 0.0
            ent.rotation_z = 0.0
        else:
            ent = Entity(
                parent=root,
                model="cube",
                color=col,
                scale=(sc, sc, sc),
                position=(sx, sy, sz),
                unlit=True,
            )
            if a_byte < 250:
                apply_alpha_transparency(ent)
        ang = random.uniform(0.0, math.tau)
        spd = random.uniform(spd_lo, spd_hi)
        vy = random.uniform(up_lo, up_hi)
        ttl = random.uniform(ttl_lo, ttl_hi)
        particles.append(
            Particle(
                ent,
                math.cos(ang) * spd,
                vy,
                math.sin(ang) * spd,
                ttl,
                rgb,
                kind=pkind,
                pos=(sx, sy, sz),
                gravity=gravity,
                base_scale=sc,
                base_alpha=a_byte,
                root_id=rid,
                pool_key=pool_key,
            )
        )


def spawn_debris_burst(
    root: Any,
    particles: list[Particle],
    x: float,
    y: float,
    z: float,
    hex_col: str,
    count: int,
    *,
    max_particles: int = 120,
    normal: tuple[float, float, float] = (0.0, 1.0, 0.0),
    speed_scale: float = 1.0,
    scale_range: tuple[float, float] = (0.11, 0.19),
    exact_last_color: bool = True,
) -> None:
    """회전하며 지형(world.is_solid)에 튕기는 3D 복셀 파편 묶음을 생성한다.

    exact_last_color=True이면 마지막 파편은 입력 hex_col과 정확히 동일한 RGB를 유지한다.
    """
    if root is None or not isinstance(particles, list):
        return
    from ursina import Entity, color

    sx = _safe_world_coord(x, 0.0)
    sy = _safe_world_coord(y, 0.0)
    sz = _safe_world_coord(z, 0.0)
    cap = _safe_int(max_particles, 120, 1, 10000)
    n = _safe_int(count, 0, 0, cap)
    if n <= 0:
        return

    nx, ny, nz = _safe_vec3_tuple(normal, (0.0, 1.0, 0.0), -1.0, 1.0)
    sp = _safe_float(speed_scale, 1.0, 0.2, 3.0)
    sc_lo, sc_hi = _safe_range(scale_range, 0.11, 0.19, 0.03, 1.5)
    rgb = _hex_to_rgb255(hex_col)
    evict_particles(particles, n, cap)
    pool_key = "cube_lit_debris"
    rid = id(root)

    for idx in range(n):
        is_last = idx == n - 1
        if is_last and exact_last_color:
            p_rgb = rgb
        else:
            p_rgb = _rgb_tinted(rgb, random.uniform(0.88, 1.08))
        sc = random.uniform(sc_lo, sc_hi)
        rx = random.uniform(0.0, 360.0)
        ry = random.uniform(0.0, 360.0)
        rz = random.uniform(0.0, 360.0)
        ox = sx + random.uniform(-0.22, 0.22)
        oy = sy + random.uniform(-0.14, 0.20)
        oz = sz + random.uniform(-0.22, 0.22)

        col_d = color.rgba32(p_rgb[0], p_rgb[1], p_rgb[2], 255)
        ent = _acquire_pooled_entity(root, pool_key)
        if ent is not None:
            ent.color = col_d
            ent.scale = (sc, sc, sc)
            ent.position = (ox, oy, oz)
            ent.rotation_x = rx
            ent.rotation_y = ry
            ent.rotation_z = rz
        else:
            ent = Entity(
                parent=root,
                model="cube",
                color=col_d,
                scale=(sc, sc, sc),
                position=(ox, oy, oz),
                rotation_x=rx,
                rotation_y=ry,
                rotation_z=rz,
                unlit=False,
            )
        ang = random.uniform(0.0, math.tau)
        rad_spd = random.uniform(1.4, 3.8) * sp
        vx = math.cos(ang) * rad_spd + nx * 1.6 * sp
        vy = random.uniform(2.6, 5.2) * sp + max(0.0, ny) * 1.1 * sp
        vz = math.sin(ang) * rad_spd + nz * 1.6 * sp
        ttl = random.uniform(0.42, 0.72)
        particles.append(
            Particle(
                ent,
                vx,
                vy,
                vz,
                ttl,
                p_rgb,
                kind="debris",
                pos=(ox, oy, oz),
                rot=(rx, ry, rz),
                rot_vel=(
                    random.uniform(-340.0, 340.0),
                    random.uniform(-340.0, 340.0),
                    random.uniform(-340.0, 340.0),
                ),
                gravity=16.5,
                restitution=0.42,
                friction=0.68,
                bounce_world=True,
                max_bounces=3,
                base_scale=sc,
                base_alpha=255,
                root_id=rid,
                pool_key=pool_key,
            )
        )


def spawn_ring_vfx(
    root: Any,
    particles: list[Particle],
    x: float,
    y: float,
    z: float,
    hex_col: str,
    radius: float,
    *,
    ttl: float = 0.45,
    kind: str = "ring",
    alpha: int = 215,
    inner_r: float = 0.78,
    start_frac: float = 0.25,
    max_particles: int = 120,
) -> None:
    """16세그먼트 원형 충격파·물결 링 VFX를 생성한다."""
    if root is None or not isinstance(particles, list):
        return
    from ursina import Entity, color

    sx = _safe_world_coord(x, 0.0)
    sy = _safe_world_coord(y, 0.0)
    sz = _safe_world_coord(z, 0.0)
    cap = _safe_int(max_particles, 120, 1, 10000)
    target_r = max(0.5, _safe_float(radius, 1.0, 0.2, 40.0))
    start_r = max(0.15, target_r * _safe_float(start_frac, 0.25, 0.05, 0.95))
    rgb = _hex_to_rgb255(hex_col)
    a_byte = _clamp_byte(alpha)
    pkind = kind if isinstance(kind, str) and kind else "ring"

    evict_particles(particles, 1, cap)
    safe_inner = _safe_float(inner_r, 0.78, 0.0, 0.96)
    pool_key = ("ring", int(round(safe_inner * 1000.0)))
    rid = id(root)
    ent = _acquire_pooled_entity(root, pool_key)
    if ent is not None:
        is_quad_fallback = bool(getattr(ent, "_vf_quad_fallback", False))
        ent.color = color.rgba32(rgb[0], rgb[1], rgb[2], a_byte)
        ent.position = (sx, sy, sz)
        ent.rotation_x = 90.0 if is_quad_fallback else 0.0
        ent.rotation_y = 0.0
        ent.rotation_z = 0.0
        ent.scale = (start_r, start_r, 1.0) if is_quad_fallback else (start_r, 1.0, start_r)
    else:
        ring_mesh = build_ring_mesh(segments=16, inner_r=inner_r, outer_r=1.0)
        is_quad_fallback = ring_mesh == "quad"
        ent = Entity(
            parent=root,
            model=ring_mesh,
            color=color.rgba32(rgb[0], rgb[1], rgb[2], a_byte),
            position=(sx, sy, sz),
            rotation_x=90.0 if is_quad_fallback else 0.0,
            scale=(start_r, start_r, 1.0) if is_quad_fallback else (start_r, 1.0, start_r),
            unlit=True,
            double_sided=True,
        )
        ent._vf_quad_fallback = is_quad_fallback  # type: ignore[attr-defined]
        apply_additive_blend(ent)
    particles.append(
        Particle(
            ent,
            0.0,
            0.0,
            0.0,
            ttl,
            rgb,
            kind=pkind,
            target_radius=target_r,
            pos=(sx, sy, sz),
            rot=(90.0 if is_quad_fallback else 0.0, 0.0, 0.0),
            start_radius=start_r,
            base_alpha=a_byte,
            root_id=rid,
            pool_key=pool_key,
        )
    )


def spawn_slash_arc(
    root: Any,
    particles: list[Particle],
    x: float,
    y: float,
    z: float,
    yaw_deg: float,
    weapon_id: str | None = None,
    *,
    weapon_kind: str = "",
    is_heavy: bool = False,
    combo_step: int = 0,
    swing_dir: float = 1.0,
    max_particles: int = 120,
) -> None:
    """무기 티어 색상의 가산 블렌드 곡선 베기 리본 아크를 생성한다."""
    if root is None or not isinstance(particles, list):
        return
    from ursina import Entity, color

    sx = _safe_world_coord(x, 0.0)
    sy = _safe_world_coord(y, 0.0)
    sz = _safe_world_coord(z, 0.0)
    cap = _safe_int(max_particles, 120, 1, 10000)
    yaw = _safe_float(yaw_deg, 0.0, -1e4, 1e4)
    sdir_raw = _safe_float(swing_dir, 1.0, -10.0, 10.0)
    sdir = -1.0 if sdir_raw < 0.0 else 1.0
    cstep = _safe_int(combo_step, 0, 0, 100)
    heavy = bool(is_heavy)
    finisher = heavy or cstep >= 2
    hex_col = resolve_slash_color(weapon_id, weapon_kind, is_heavy=heavy, combo_step=cstep)
    rgb = _hex_to_rgb255(hex_col)

    arc_deg = 165.0 if finisher else 135.0
    scale_f = 1.24 if finisher else 1.02
    ttl = 0.23 if finisher else 0.17
    a_byte = 240 if finisher else 210

    evict_particles(particles, 1, cap)
    tilt_z = sdir * (16.0 if finisher else 11.0)
    pool_key = ("slash", int(round(arc_deg)))
    rid = id(root)
    ent = _acquire_pooled_entity(root, pool_key)
    if ent is not None:
        is_quad_fallback = bool(getattr(ent, "_vf_quad_fallback", False))
        ent.color = color.rgba32(rgb[0], rgb[1], rgb[2], a_byte)
        ent.position = (sx, sy, sz)
        ent.rotation_x = 90.0 if is_quad_fallback else 0.0
        ent.rotation_y = yaw - sdir * 20.0
        ent.rotation_z = tilt_z
        ent.scale = (scale_f, scale_f, scale_f)
    else:
        arc_mesh = build_slash_arc_mesh(segments=10, arc_deg=arc_deg, inner_r=0.68, outer_r=1.65)
        is_quad_fallback = arc_mesh == "quad"
        ent = Entity(
            parent=root,
            model=arc_mesh,
            color=color.rgba32(rgb[0], rgb[1], rgb[2], a_byte),
            position=(sx, sy, sz),
            rotation_x=90.0 if is_quad_fallback else 0.0,
            rotation_y=yaw - sdir * 20.0,
            rotation_z=tilt_z,
            scale=(scale_f, scale_f, scale_f),
            unlit=True,
            double_sided=True,
        )
        ent._vf_quad_fallback = is_quad_fallback  # type: ignore[attr-defined]
        apply_additive_blend(ent)
    particles.append(
        Particle(
            ent,
            0.0,
            0.0,
            0.0,
            ttl,
            rgb,
            kind="slash_arc",
            pos=(sx, sy, sz),
            rot=(90.0 if is_quad_fallback else 0.0, yaw - sdir * 20.0, tilt_z),
            base_scale=scale_f,
            base_alpha=a_byte,
            yaw_spin=sdir * (190.0 if finisher else 155.0),
            root_id=rid,
            pool_key=pool_key,
        )
    )


def spawn_afterimage(
    root: Any,
    particles: list[Particle],
    x: float,
    y: float,
    z: float,
    yaw_deg: float,
    *,
    hex_col: str = "#38E0F0",
    ttl: float = 0.18,
    max_particles: int = 120,
) -> None:
    """대시 중 청록빛 반투명 영웅 잔상 고스트를 생성한다."""
    if root is None or not isinstance(particles, list):
        return
    from ursina import Entity, color

    sx = _safe_world_coord(x, 0.0)
    sy = _safe_world_coord(y, 0.0)
    sz = _safe_world_coord(z, 0.0)
    cap = _safe_int(max_particles, 120, 1, 10000)
    yaw = _safe_float(yaw_deg, 0.0, -1e4, 1e4)
    rgb = _hex_to_rgb255(hex_col)
    a_byte = 140

    evict_particles(particles, 1, cap)
    pool_key = "cube_afterimage"
    rid = id(root)
    ent = _acquire_pooled_entity(root, pool_key)
    if ent is not None:
        ent.color = color.rgba32(rgb[0], rgb[1], rgb[2], a_byte)
        ent.position = (sx, sy + 0.84, sz)
        ent.rotation_x = 0.0
        ent.rotation_y = yaw
        ent.rotation_z = 0.0
        ent.scale = (0.56, 1.46, 0.36)
    else:
        ent = Entity(
            parent=root,
            model="cube",
            color=color.rgba32(rgb[0], rgb[1], rgb[2], a_byte),
            position=(sx, sy + 0.84, sz),
            rotation_y=yaw,
            scale=(0.56, 1.46, 0.36),
            unlit=True,
            double_sided=True,
        )
        apply_additive_blend(ent)
    particles.append(
        Particle(
            ent,
            0.0,
            0.0,
            0.0,
            ttl,
            rgb,
            kind="afterimage",
            pos=(sx, sy + 0.84, sz),
            rot=(0.0, yaw, 0.0),
            gravity=0.0,
            base_scale=1.0,
            base_alpha=a_byte,
            root_id=rid,
            pool_key=pool_key,
        )
    )


def spawn_pillar(
    root: Any,
    particles: list[Particle],
    x: float,
    y: float,
    z: float,
    hex_col: str,
    *,
    height: float = 3.8,
    width: float = 0.22,
    ttl: float = 0.45,
    alpha: int = 130,
    max_particles: int = 120,
) -> None:
    """수직 가산 블렌드 빛기둥(kind='pillar') VFX를 생성한다."""
    if root is None or not isinstance(particles, list):
        return
    from ursina import Entity, color

    sx = _safe_world_coord(x, 0.0)
    sy = _safe_world_coord(y, 0.0)
    sz = _safe_world_coord(z, 0.0)
    cap = _safe_int(max_particles, 120, 1, 10000)
    h = _safe_float(height, 3.8, 0.4, 24.0)
    w = _safe_float(width, 0.22, 0.05, 6.0)
    rgb = _hex_to_rgb255(hex_col)
    a_byte = _clamp_byte(alpha)

    evict_particles(particles, 1, cap)
    pool_key = "cube_pillar"
    rid = id(root)
    py_center = sy + h * 0.5
    ent = _acquire_pooled_entity(root, pool_key)
    if ent is not None:
        ent.color = color.rgba32(rgb[0], rgb[1], rgb[2], a_byte)
        ent.position = (sx, py_center, sz)
        ent.rotation_x = 0.0
        ent.rotation_y = 0.0
        ent.rotation_z = 0.0
        ent.scale = (w, h, w)
    else:
        ent = Entity(
            parent=root,
            model="cube",
            color=color.rgba32(rgb[0], rgb[1], rgb[2], a_byte),
            position=(sx, py_center, sz),
            scale=(w, h, w),
            unlit=True,
            double_sided=False,
        )
        apply_additive_blend(ent)
    particles.append(
        Particle(
            ent,
            0.0,
            0.0,
            0.0,
            ttl,
            rgb,
            kind="pillar",
            target_radius=h,
            pos=(sx, py_center, sz),
            gravity=0.0,
            base_scale=w,
            start_radius=w,
            base_alpha=a_byte,
            root_id=rid,
            pool_key=pool_key,
        )
    )


def spawn_tracer(
    root: Any,
    particles: list[Particle],
    origin: tuple[float, float, float],
    target: tuple[float, float, float],
    hex_col: str,
    *,
    ttl: float = 0.20,
    max_particles: int = 120,
) -> None:
    """포탑·마법 광선 트레이서를 생성한다(원점==목표점이면 생략)."""
    if root is None or not isinstance(particles, list):
        return
    from ursina import Entity, Vec3 as UVec3, color

    o = _extract_vec3(origin)
    t = _extract_vec3(target)
    if o is None or t is None:
        return
    dist = math.hypot(t[0] - o[0], t[1] - o[1], t[2] - o[2])
    if not math.isfinite(dist) or dist <= 0.05:
        return

    rgb = _hex_to_rgb255(hex_col)
    cap = _safe_int(max_particles, 120, 1, 10000)
    evict_particles(particles, 1, cap)
    mx = (o[0] + t[0]) * 0.5
    my = (o[1] + t[1]) * 0.5
    mz = (o[2] + t[2]) * 0.5
    beam = Entity(
        parent=root,
        model="cube",
        color=color.rgba32(rgb[0], rgb[1], rgb[2], 230),
        scale=(0.06, 0.06, max(0.2, dist)),
        position=(mx, my, mz),
        unlit=True,
    )
    apply_additive_blend(beam)
    look_at = getattr(beam, "look_at", None)
    if callable(look_at):
        try:
            look_at(UVec3(t[0], t[1], t[2]))
        except Exception:  # noqa: BLE001
            pass
    particles.append(
        Particle(
            beam,
            0.0,
            0.0,
            0.0,
            ttl,
            rgb,
            kind="tracer",
            pos=(mx, my, mz),
            gravity=0.0,
            base_alpha=230,
        )
    )


def spawn_directional_sparks(
    root: Any,
    particles: list[Particle],
    x: float,
    y: float,
    z: float,
    normal: tuple[float, float, float],
    vel: tuple[float, float, float],
    hex_col: str,
    count: int,
    *,
    kind: str = "spark",
    gravity: float = 10.5,
    speed: float = 3.4,
    scale: float = 0.11,
    ttl_range: tuple[float, float] = (0.20, 0.42),
    alpha: int = 235,
    bounce_world: bool = False,
    max_particles: int = 120,
) -> None:
    """표면 법선 방향으로 편향된 충격·불꽃·물보라 파티클을 생성한다."""
    if root is None or not isinstance(particles, list):
        return
    from ursina import Entity, color

    sx = _safe_world_coord(x, 0.0)
    sy = _safe_world_coord(y, 0.0)
    sz = _safe_world_coord(z, 0.0)
    cap = _safe_int(max_particles, 120, 1, 10000)
    n = _safe_int(count, 0, 0, cap)
    if n <= 0:
        return

    nx, ny, nz = _safe_vec3_tuple(normal, (0.0, 1.0, 0.0), -1.0, 1.0)
    nlen = math.hypot(nx, ny, nz)
    if nlen > 1e-4:
        nx, ny, nz = nx / nlen, ny / nlen, nz / nlen
    else:
        nx, ny, nz = 0.0, 1.0, 0.0

    vx_in, vy_in, vz_in = _safe_vec3_tuple(vel, (0.0, 0.0, 0.0), -40.0, 40.0)

    rgb = _hex_to_rgb255(hex_col)
    a_byte = _clamp_byte(alpha)
    sc = _safe_float(scale, 0.11, 0.03, 1.0)
    spd = _safe_float(speed, 3.4, 0.2, 18.0)
    ttl_lo, ttl_hi = _safe_range(ttl_range, 0.20, 0.42, 0.05, 10.0)
    pkind = kind if isinstance(kind, str) and kind else "spark"

    evict_particles(particles, n, cap)
    pool_key = "cube_unlit_alpha" if a_byte < 250 else "cube_unlit_opaque"
    rid = id(root)
    col_s = color.rgba32(rgb[0], rgb[1], rgb[2], a_byte)
    for _ in range(n):
        ent = _acquire_pooled_entity(root, pool_key)
        if ent is not None:
            ent.color = col_s
            ent.scale = (sc, sc, sc)
            ent.position = (sx, sy, sz)
            ent.rotation_x = 0.0
            ent.rotation_y = 0.0
            ent.rotation_z = 0.0
        else:
            ent = Entity(
                parent=root,
                model="cube",
                color=col_s,
                scale=(sc, sc, sc),
                position=(sx, sy, sz),
                unlit=True,
            )
            if a_byte < 250:
                apply_alpha_transparency(ent)
        ang = random.uniform(0.0, math.tau)
        spread = random.uniform(0.35, 1.0) * spd * 0.65
        out_spd = random.uniform(0.65, 1.25) * spd
        pvx = nx * out_spd + math.cos(ang) * spread + vx_in * 0.18
        pvy = ny * out_spd + random.uniform(0.3, 1.6) + vy_in * 0.12
        pvz = nz * out_spd + math.sin(ang) * spread + vz_in * 0.18
        ttl = random.uniform(ttl_lo, ttl_hi)
        particles.append(
            Particle(
                ent,
                pvx,
                pvy,
                pvz,
                ttl,
                rgb,
                kind=pkind,
                pos=(sx, sy, sz),
                gravity=gravity,
                bounce_world=bounce_world,
                base_scale=sc,
                base_alpha=a_byte,
                root_id=rid,
                pool_key=pool_key,
            )
        )


def spawn_water_ripple(
    root: Any,
    particles: list[Particle],
    x: float,
    y: float,
    z: float,
    radius: float = 1.2,
    *,
    hex_col: str = "#BAE6FD",
    ttl: float = 0.52,
    alpha: int = 165,
    max_particles: int = 120,
) -> None:
    """수면 위 확장 물결 링(kind='ripple')을 생성한다."""
    spawn_ring_vfx(
        root,
        particles,
        x,
        y,
        z,
        hex_col,
        max(0.55, _safe_float(radius, 1.2, 0.3, 8.0)),
        ttl=ttl,
        kind="ripple",
        alpha=alpha,
        inner_r=0.84,
        start_frac=0.18,
        max_particles=max_particles,
    )


def dispatch_physics_cues(
    root: Any,
    particles: list[Particle],
    cues: Sequence[Any],
    *,
    world: Any | None = None,
    quality: str = "high",
    max_particles: int = 120,
) -> None:
    """헤드리스 시뮬레이션에서 방출된 10종 PhysicsCue를 물리 VFX로 변환한다."""
    if root is None or not isinstance(particles, list) or cues is None:
        return
    try:
        cue_iter = iter(cues)
    except TypeError:
        return
    _ = world  # 후속 sync(world=...)에서 파편 바운스에 활용
    max_particles = _safe_int(max_particles, 120, 1, 10000)
    quality = quality if isinstance(quality, str) else "high"

    for cue in cue_iter:
        if cue is None:
            continue
        pos = _extract_vec3(getattr(cue, "pos", None))
        if pos is None:
            continue  # 비유한 좌표 fail-closed
        px, py, pz = pos
        kind = getattr(cue, "kind", "")
        if not isinstance(kind, str) or not kind:
            continue
        normal = _extract_vec3(getattr(cue, "normal", None)) or (0.0, 1.0, 0.0)
        vel = _extract_vec3(getattr(cue, "vel", None)) or (0.0, 0.0, 0.0)
        intensity = _safe_float(getattr(cue, "intensity", 1.0), 1.0, 0.1, 2.5)
        hex_col = getattr(cue, "color_hex", "#CBD5E1")
        if not isinstance(hex_col, str) or not hex_col.strip():
            hex_col = "#CBD5E1"
        radius = _safe_float(getattr(cue, "radius", 0.0), 0.0, 0.0, 24.0)

        if kind == "land":
            cnt = scale_count(max(3, int(round(5 * intensity))), quality, min_count=1)
            spawn_directional_sparks(
                root,
                particles,
                px,
                py + 0.06,
                pz,
                normal,
                (0.0, 0.0, 0.0),
                hex_col,
                cnt,
                kind="dust",
                gravity=3.2,
                speed=1.8 + intensity * 1.4,
                scale=0.12,
                ttl_range=(0.24, 0.44),
                alpha=195,
                max_particles=max_particles,
            )
            if intensity >= 0.5:
                spawn_ring_vfx(
                    root,
                    particles,
                    px,
                    py + 0.05,
                    pz,
                    hex_col,
                    max(0.75, 0.9 + intensity * 0.7),
                    ttl=0.32,
                    kind="shockwave",
                    alpha=145,
                    inner_r=0.72,
                    max_particles=max_particles,
                )
        elif kind == "jump":
            cnt = scale_count(4, quality, min_count=1)
            spawn_directional_sparks(
                root,
                particles,
                px,
                py + 0.06,
                pz,
                (0.0, 1.0, 0.0),
                vel,
                hex_col,
                cnt,
                kind="dust",
                gravity=2.4,
                speed=1.6 * intensity,
                scale=0.10,
                ttl_range=(0.18, 0.34),
                alpha=175,
                max_particles=max_particles,
            )
        elif kind == "footstep":
            cnt = scale_count(2, quality, min_count=1)
            spawn_directional_sparks(
                root,
                particles,
                px,
                py + 0.05,
                pz,
                (0.0, 1.0, 0.0),
                vel,
                hex_col,
                cnt,
                kind="dust",
                gravity=2.2,
                speed=1.1,
                scale=0.08,
                ttl_range=(0.16, 0.28),
                alpha=160,
                max_particles=max_particles,
            )
        elif kind == "water_splash":
            cnt = scale_count(max(4, int(round(6 * intensity))), quality, min_count=1)
            spawn_directional_sparks(
                root,
                particles,
                px,
                py + 0.08,
                pz,
                (0.0, 1.0, 0.0),
                vel,
                "#BAE6FD",
                cnt,
                kind="droplet",
                gravity=13.5,
                speed=2.4 + intensity * 1.4,
                scale=0.11,
                ttl_range=(0.24, 0.46),
                alpha=215,
                max_particles=max_particles,
            )
            spawn_water_ripple(
                root,
                particles,
                px,
                py + 0.04,
                pz,
                max(0.85, 1.0 + intensity * 0.65),
                max_particles=max_particles,
            )
        elif kind == "water_wake":
            cnt = scale_count(3, quality, min_count=1)
            spawn_directional_sparks(
                root,
                particles,
                px,
                py + 0.05,
                pz,
                (0.0, 1.0, 0.0),
                (-vel[0] * 0.3, 0.4, -vel[2] * 0.3),
                "#E0F2FE",
                cnt,
                kind="wake",
                gravity=2.8,
                speed=1.2,
                scale=0.09,
                ttl_range=(0.22, 0.38),
                alpha=165,
                max_particles=max_particles,
            )
            if quality != "medium":
                spawn_water_ripple(
                    root,
                    particles,
                    px,
                    py + 0.03,
                    pz,
                    0.95,
                    ttl=0.40,
                    alpha=135,
                    max_particles=max_particles,
                )
        elif kind == "proj_impact":
            cnt = scale_count(max(4, int(round(6 * intensity))), quality, min_count=1)
            spawn_directional_sparks(
                root,
                particles,
                px,
                py,
                pz,
                normal,
                vel,
                hex_col,
                cnt,
                kind="spark",
                gravity=12.0,
                speed=3.4 * intensity,
                scale=0.10,
                ttl_range=(0.18, 0.38),
                alpha=240,
                bounce_world=True,
                max_particles=max_particles,
            )
            if radius > 0.35 or intensity >= 0.85:
                spawn_ring_vfx(
                    root,
                    particles,
                    px,
                    py + 0.04,
                    pz,
                    hex_col,
                    max(0.75, radius if radius > 0.35 else 1.15),
                    ttl=0.28,
                    kind="shockwave",
                    alpha=175,
                    inner_r=0.74,
                    max_particles=max_particles,
                )
        elif kind == "drop_bounce":
            cnt = scale_count(2, quality, min_count=1)
            spawn_directional_sparks(
                root,
                particles,
                px,
                py + 0.05,
                pz,
                normal,
                (0.0, 0.0, 0.0),
                hex_col,
                cnt,
                kind="spark",
                gravity=8.0,
                speed=1.5,
                scale=0.07,
                ttl_range=(0.14, 0.24),
                alpha=200,
                max_particles=max_particles,
            )
        elif kind == "rail_spark":
            cnt = scale_count(4, quality, min_count=1)
            spark_dir = (-vel[0] * 0.4 + normal[0], max(0.5, normal[1]), -vel[2] * 0.4 + normal[2])
            spawn_directional_sparks(
                root,
                particles,
                px,
                py + 0.08,
                pz,
                spark_dir,
                (-vel[0] * 0.35, 1.2, -vel[2] * 0.35),
                "#FACC15",
                cnt,
                kind="spark",
                gravity=9.5,
                speed=3.2 * intensity,
                scale=0.08,
                ttl_range=(0.42, 0.62),
                alpha=245,
                max_particles=max_particles,
            )
        elif kind == "mining_chip":
            cnt = scale_count(max(2, int(round(3 * intensity))), quality, min_count=1)
            spawn_debris_burst(
                root,
                particles,
                px,
                py,
                pz,
                hex_col,
                cnt,
                max_particles=max_particles,
                normal=normal,
                speed_scale=0.85,
                scale_range=(0.08, 0.13),
                exact_last_color=False,
            )
        elif kind == "telegraph":
            tel_r = radius if radius > 0.25 else 3.5
            spawn_ring_vfx(
                root,
                particles,
                px,
                py + 0.06,
                pz,
                "#F43F5E",
                tel_r,
                ttl=0.45,
                kind="shockwave",
                alpha=185,
                inner_r=0.80,
                start_frac=0.65,
                max_particles=max_particles,
            )
        else:
            cnt = scale_count(2, quality, min_count=1)
            spawn_burst(root, particles, px, py, pz, hex_col, cnt, max_particles=max_particles)


def update_particles(
    particles: list[Particle],
    dt: float,
    world: Any | None = None,
) -> None:
    """모든 활성 VFX 파티클의 물리 이동·바운스·회전·확장·알파 감쇠를 갱신한다."""
    if not isinstance(particles, list) or not particles:
        return
    if isinstance(dt, bool) or not isinstance(dt, (int, float)):
        return
    try:
        safe_dt = float(dt)
    except (TypeError, ValueError, OverflowError):
        return
    if not math.isfinite(safe_dt) or safe_dt <= 0.0:
        return

    from ursina import color

    phys_dt = min(safe_dt, 0.25)
    is_solid_fn = (
        (getattr(world, "is_solid_if_loaded", None) or getattr(world, "is_solid", None))
        if world is not None
        else None
    )
    has_solid = callable(is_solid_fn)

    for pt in list(particles):
        pt.ttl -= safe_dt
        if not math.isfinite(pt.ttl) or pt.ttl <= 0.0:
            _release_particle(pt)
            particles.remove(pt)
            continue

        life_ratio = max(0.0, min(1.0, pt.ttl / max(0.05, pt.max_ttl)))
        prog = 1.0 - life_ratio
        r, g, b = pt.base_rgb
        k = pt.kind

        if k in ("ring", "shockwave", "ripple"):
            cur_r = pt.start_radius + (pt.target_radius - pt.start_radius) * prog
            if not math.isfinite(cur_r):
                _release_particle(pt)
                particles.remove(pt)
                continue
            if abs(pt.rot_x - 90.0) < 1.0:
                pt.ent.scale = (cur_r, cur_r, 1.0)
            else:
                pt.ent.scale = (cur_r, 1.0, cur_r)
            a_col = color.rgba32(r, g, b, _clamp_byte(pt.base_alpha * life_ratio))
            pt.ent.color = a_col
            for bar in pt.extra_bars:
                bar.color = a_col

        elif k == "slash_arc":
            pt.rot_y = (pt.rot_y + pt.yaw_spin * phys_dt) % 360.0
            pt.ent.rotation_y = pt.rot_y
            s = pt.base_scale * (1.0 + 0.16 * prog)
            pt.ent.scale = (s, s, s)
            pt.ent.color = color.rgba32(r, g, b, _clamp_byte(pt.base_alpha * (life_ratio ** 1.15)))

        elif k == "afterimage":
            sx = 0.56 * (0.84 + 0.16 * life_ratio)
            sz = 0.36 * (0.84 + 0.16 * life_ratio)
            pt.ent.scale = (sx, 1.46, sz)
            pt.ent.color = color.rgba32(r, g, b, _clamp_byte(pt.base_alpha * life_ratio))

        elif k == "tracer":
            pt.ent.color = color.rgba32(r, g, b, _clamp_byte(pt.base_alpha * life_ratio))

        elif k == "pillar":
            w = max(0.04, pt.start_radius * (0.30 + 0.70 * life_ratio))
            h = max(0.2, pt.target_radius * (0.85 + 0.35 * prog))
            pt.ent.scale = (w, h, w)
            pt.ent.color = color.rgba32(r, g, b, _clamp_byte(pt.base_alpha * life_ratio))

        else:
            pt.vy -= pt.gravity * phys_dt
            nx = pt.px + pt.vx * phys_dt
            ny = pt.py + pt.vy * phys_dt
            nz = pt.pz + pt.vz * phys_dt
            if not (
                math.isfinite(nx)
                and math.isfinite(ny)
                and math.isfinite(nz)
                and abs(nx) <= _WORLD_BOUND
                and abs(ny) <= _WORLD_BOUND
                and abs(nz) <= _WORLD_BOUND
            ):
                _release_particle(pt)
                particles.remove(pt)
                continue

            half_s = max(0.03, pt.base_scale * 0.5)
            if pt.bounce_world and has_solid and pt.vy <= 0.0:
                bx = math.floor(nx)
                bz = math.floor(nz)
                prev_by = math.floor(pt.py - half_s - 1e-4)
                cur_by = math.floor(ny - half_s - 1e-4)
                start_by = max(cur_by, min(prev_by, cur_by + 8))
                hit_by: int | None = None
                for cy in range(start_by, cur_by - 1, -1):
                    try:
                        if is_solid_fn(bx, cy, bz):
                            hit_by = cy
                            break
                    except Exception:  # noqa: BLE001
                        break
                if hit_by is not None:
                    floor_top = float(hit_by + 1) + half_s
                    if ny < floor_top:
                        ny = floor_top
                    reflected = abs(pt.vy) * pt.restitution
                    if pt.bounces < pt.max_bounces and reflected >= 0.55:
                        pt.vy = reflected
                        pt.vx *= pt.friction
                        pt.vz *= pt.friction
                        pt.rot_vx *= 0.65
                        pt.rot_vy *= 0.65
                        pt.rot_vz *= 0.65
                        pt.bounces += 1
                    else:
                        pt.vy = 0.0
                        ground_damp = max(0.0, 1.0 - min(1.0, phys_dt * 12.0))
                        pt.vx *= ground_damp
                        pt.vz *= ground_damp
                        pt.rot_vx *= ground_damp
                        pt.rot_vy *= ground_damp
                        pt.rot_vz *= ground_damp
                        if abs(pt.vx) < 0.02:
                            pt.vx = 0.0
                        if abs(pt.vz) < 0.02:
                            pt.vz = 0.0
                        if abs(pt.rot_vx) < 1.0:
                            pt.rot_vx = 0.0
                        if abs(pt.rot_vy) < 1.0:
                            pt.rot_vy = 0.0
                        if abs(pt.rot_vz) < 1.0:
                            pt.rot_vz = 0.0

            pt.px = nx
            pt.py = ny
            pt.pz = nz
            pt.ent.position = (nx, ny, nz)

            if pt.rot_vx != 0.0 or pt.rot_vy != 0.0 or pt.rot_vz != 0.0:
                pt.rot_x = (pt.rot_x + pt.rot_vx * phys_dt) % 360.0
                pt.rot_y = (pt.rot_y + pt.rot_vy * phys_dt) % 360.0
                pt.rot_z = (pt.rot_z + pt.rot_vz * phys_dt) % 360.0
                pt.ent.rotation_x = pt.rot_x
                pt.ent.rotation_y = pt.rot_y
                pt.ent.rotation_z = pt.rot_z

            if k == "debris":
                s = max(0.025, pt.base_scale * (0.45 + 0.55 * life_ratio))
                pt.ent.scale = (s, s, s)
                if life_ratio < 0.30:
                    pt.ent.color = color.rgba32(r, g, b, _clamp_byte(255.0 * (life_ratio / 0.30)))
            else:
                s = max(0.02, pt.base_scale * (0.25 + 0.75 * life_ratio))
                pt.ent.scale = (s, s, s)
                if pt.base_alpha < 250 or k in ("dust", "droplet", "wake", "mote"):
                    pt.ent.color = color.rgba32(r, g, b, _clamp_byte(pt.base_alpha * life_ratio))
