"""절차적 3D 메시 및 다관절 캐릭터·몬스터·보스·탈것·투사체·접지 그림자 빌더.

Spec: PROJECT.md §3 F13-F14, §5.7
Invariant: 모듈 최상위에서 ursina/panda3d를 import하지 않는다(지연 임포트로 스텁 격리 유지).
"""

from __future__ import annotations

import math
from typing import Any

from voxel_frontier.data.catalog import ENEMIES, load_i18n, tr
from voxel_frontier.render.atlas import load_character_texture_128
from voxel_frontier.render.shaders import (
    apply_additive_blend,
    apply_alpha_transparency,
    apply_depth_write,
)


_MAX_GEOM_CACHE = 32
_RING_GEOM_CACHE: dict[
    tuple[int, int, int],
    tuple[
        tuple[tuple[float, float, float], ...],
        tuple[tuple[int, int, int], ...],
        tuple[tuple[float, float, float], ...],
        tuple[tuple[float, float], ...],
        tuple[tuple[float, float, float, float], ...],
    ],
] = {}
_SLASH_GEOM_CACHE: dict[
    tuple[int, int, int, int],
    tuple[
        tuple[tuple[float, float, float], ...],
        tuple[tuple[int, int, int], ...],
        tuple[tuple[float, float, float], ...],
        tuple[tuple[float, float], ...],
        tuple[tuple[float, float, float, float], ...],
    ],
] = {}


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


def _safe_int(val: Any, fallback: int, lo: int = 1, hi: int = 128) -> int:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return fallback
    if isinstance(val, float) and not math.isfinite(val):
        return fallback
    try:
        iv = int(val)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return max(lo, min(hi, iv))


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


def _hex_to_rgb255(hex_col: Any) -> tuple[int, int, int]:
    if not isinstance(hex_col, str):
        return (248, 250, 252)
    h = hex_col.strip().lstrip("#")
    if len(h) != 6:
        return (248, 250, 252)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return (248, 250, 252)


def _rgb_tinted(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return (
        _clamp_byte(rgb[0] * factor),
        _clamp_byte(rgb[1] * factor),
        _clamp_byte(rgb[2] * factor),
    )


def _safe_pos3(
    pos: Any,
    default: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> tuple[float, float, float]:
    """3D 위치 입력을 float32 안전 경계([-1e6, 1e6])의 유한 3-튜플로 살균한다."""
    if pos is None or isinstance(pos, (str, bytes, bytearray, bool)):
        return default
    if isinstance(pos, (tuple, list)):
        if len(pos) != 3:
            return default
        coords = (pos[0], pos[1], pos[2])
    else:
        try:
            coords = (pos.x, pos.y, pos.z)
        except AttributeError:
            return default
    out: list[float] = []
    for c in coords:
        if isinstance(c, bool) or not isinstance(c, (int, float)):
            return default
        try:
            fv = float(c)
        except (TypeError, ValueError, OverflowError):
            return default
        if not math.isfinite(fv) or abs(fv) > 1e6:
            return default
        out.append(fv)
    return (out[0], out[1], out[2])


def _make_mesh(
    vertices: tuple[tuple[float, float, float], ...],
    triangles: tuple[tuple[int, int, int], ...],
    normals: tuple[tuple[float, float, float], ...],
    uvs: tuple[tuple[float, float], ...],
    colors: tuple[tuple[float, float, float, float], ...],
    *,
    fallback: str = "quad",
) -> Any:
    """실엔진 Ursina Mesh 및 스텁 FakeMesh에 안전하게 6개 표준 인자만 전달해 새 Mesh를 생성한다."""
    try:
        from ursina import Mesh
    except Exception:  # noqa: BLE001
        return fallback
    if Mesh is None:
        return fallback
    try:
        mesh = Mesh(
            vertices=list(vertices),
            triangles=list(triangles),
            normals=list(normals),
            uvs=list(uvs),
            colors=list(colors),
            mode="triangle",
        )
    except Exception:  # noqa: BLE001
        return fallback
    if mesh is None or isinstance(mesh, dict):
        return fallback
    return mesh


def build_ring_mesh(
    segments: int = 16,
    inner_r: float = 0.78,
    outer_r: float = 1.0,
) -> Any:
    """XZ 평면의 매끄러운 16세그먼트 원형 충격파·예고 링 메시를 생성한다."""
    seg = _safe_int(segments, 16, 8, 64)
    r_out = _safe_float(outer_r, 1.0, 0.05, 100.0)
    r_in = _safe_float(inner_r, r_out * 0.78, 0.0, r_out * 0.96)
    if r_in >= r_out * 0.98:
        r_in = r_out * 0.78

    key = (seg, int(round(r_in * 1000.0)), int(round(r_out * 1000.0)))
    cached = _RING_GEOM_CACHE.get(key)
    if cached is None:
        verts: list[tuple[float, float, float]] = []
        norms: list[tuple[float, float, float]] = []
        uvs: list[tuple[float, float]] = []
        cols: list[tuple[float, float, float, float]] = []
        tris: list[tuple[int, int, int]] = []

        for i in range(seg):
            theta = (i / float(seg)) * math.tau
            ct = math.cos(theta)
            st = math.sin(theta)
            u = i / float(seg)
            verts.append((r_in * ct, 0.0, r_in * st))
            verts.append((r_out * ct, 0.0, r_out * st))
            norms.append((0.0, 1.0, 0.0))
            norms.append((0.0, 1.0, 0.0))
            uvs.append((u, 0.0))
            uvs.append((u, 1.0))
            cols.append((1.0, 1.0, 1.0, 0.28))
            cols.append((1.0, 1.0, 1.0, 1.0))

        for i in range(seg):
            nxt = (i + 1) % seg
            in0 = i * 2
            out0 = in0 + 1
            in1 = nxt * 2
            out1 = in1 + 1
            tris.append((in0, out0, out1))
            tris.append((in0, out1, in1))

        cached = (tuple(verts), tuple(tris), tuple(norms), tuple(uvs), tuple(cols))
        if len(_RING_GEOM_CACHE) >= _MAX_GEOM_CACHE:
            _RING_GEOM_CACHE.clear()
        _RING_GEOM_CACHE[key] = cached

    verts_t, tris_t, norms_t, uvs_t, cols_t = cached
    return _make_mesh(verts_t, tris_t, norms_t, uvs_t, cols_t, fallback="quad")


def build_slash_arc_mesh(
    segments: int = 10,
    arc_deg: float = 135.0,
    inner_r: float = 0.7,
    outer_r: float = 1.65,
) -> Any:
    """전방(+Z) 기준 초승달형 곡선 베기 리본 메시를 생성한다."""
    seg = _safe_int(segments, 10, 4, 32)
    arc = _safe_float(arc_deg, 135.0, 20.0, 340.0)
    r_out = _safe_float(outer_r, 1.65, 0.1, 20.0)
    r_in = _safe_float(inner_r, r_out * 0.42, 0.02, r_out * 0.94)
    if r_in >= r_out * 0.96:
        r_in = r_out * 0.42

    key = (seg, int(round(arc * 10.0)), int(round(r_in * 1000.0)), int(round(r_out * 1000.0)))
    cached = _SLASH_GEOM_CACHE.get(key)
    if cached is None:
        verts: list[tuple[float, float, float]] = []
        norms: list[tuple[float, float, float]] = []
        uvs: list[tuple[float, float]] = []
        cols: list[tuple[float, float, float, float]] = []
        tris: list[tuple[int, int, int]] = []

        half_rad = math.radians(arc * 0.5)
        span_r = r_out - r_in
        for i in range(seg + 1):
            u = i / float(seg)
            theta = -half_rad + u * (2.0 * half_rad)
            sin_t = math.sin(theta)
            cos_t = math.cos(theta)
            # 양 끝이 날카롭게 좁아지는 초승달 폭과 미세한 3D 캠버
            crescent = math.sin(u * math.pi)
            cur_in = r_in + span_r * 0.36 * (1.0 - crescent)
            camber_y = 0.045 * crescent

            verts.append((cur_in * sin_t, camber_y * 0.5, cur_in * cos_t))
            verts.append((r_out * sin_t, camber_y, r_out * cos_t))
            norms.append((0.0, 1.0, 0.0))
            norms.append((0.0, 1.0, 0.0))
            uvs.append((u, 0.0))
            uvs.append((u, 1.0))

            # 후미(u=0)는 잔상처럼 투명하고 선단(u=1)이 선명하게 빛남
            lead_alpha = 0.08 + 0.92 * (u ** 1.35)
            inner_alpha = max(0.04, lead_alpha * 0.35)
            cols.append((1.0, 1.0, 1.0, inner_alpha))
            cols.append((1.0, 1.0, 1.0, lead_alpha))

        for i in range(seg):
            in0 = i * 2
            out0 = in0 + 1
            in1 = (i + 1) * 2
            out1 = in1 + 1
            tris.append((in0, out0, out1))
            tris.append((in0, out1, in1))

        cached = (tuple(verts), tuple(tris), tuple(norms), tuple(uvs), tuple(cols))
        if len(_SLASH_GEOM_CACHE) >= _MAX_GEOM_CACHE:
            _SLASH_GEOM_CACHE.clear()
        _SLASH_GEOM_CACHE[key] = cached

    verts_t, tris_t, norms_t, uvs_t, cols_t = cached
    return _make_mesh(verts_t, tris_t, norms_t, uvs_t, cols_t, fallback="quad")


def pil_to_texture(pil_img: Any, *, filtering: str | None = "bilinear") -> Any | None:
    """PIL 이미지를 스텁·실엔진 겸용으로 안전하게 Ursina Texture로 변환한다."""
    if pil_img is None:
        return None
    try:
        from ursina import Texture
    except Exception:  # noqa: BLE001
        return None
    if Texture is None:
        return None
    try:
        tex = Texture(pil_img)
    except Exception:  # noqa: BLE001
        return None
    if filtering is not None:
        try:
            tex.filtering = filtering
        except Exception:  # noqa: BLE001
            pass
    return tex


def build_contact_shadow_entity(
    parent: Any,
    tex: Any,
    radius: float = 0.55,
    *,
    alpha: int = 175,
    name: str = "contact_shadow",
) -> Any:
    """지면 밀착형 부드러운 원형 접지 그림자 쿼드 엔티티를 생성한다."""
    from ursina import Entity, color

    r = _safe_float(radius, 0.55, 0.08, 20.0)
    a = _clamp_byte(alpha)
    diam = r * 2.0
    safe_name = name if isinstance(name, str) and name else "contact_shadow"
    shadow = Entity(
        parent=parent,
        name=safe_name,
        model="quad",
        rotation_x=90.0,
        position=(0.0, 0.025, 0.0),
        scale=(diam, diam, 1.0),
        color=color.rgba32(12, 16, 26, a),
        unlit=True,
        double_sided=True,
    )
    if tex is not None:
        try:
            shadow.texture = tex
        except Exception:  # noqa: BLE001
            pass
    apply_alpha_transparency(shadow)
    apply_depth_write(shadow, False)
    return shadow


def _apply_texture_safe(ent: Any, tex: Any) -> None:
    """128×128 절차적 텍스처를 엔티티에 안전 적용한다(스텁에서 tex=None이면 단색 유지)."""
    if ent is None or tex is None:
        return
    try:
        ent.texture = tex
    except Exception:  # noqa: BLE001
        pass


def resolve_hero_texture_128(
    armor_hex: str = "#2563EB",
    head_hex: str | None = None,
    cloak_hex: str | None = None,
) -> Any | None:
    """장착 방어구·투구·망토 팔레트를 반영한 영웅용 128×128 텍스처를 로드한다."""
    armor_rgb = _hex_to_rgb255(armor_hex)
    trim_rgb = _hex_to_rgb255(head_hex) if isinstance(head_hex, str) and head_hex else _rgb_tinted(armor_rgb, 0.72)
    accent_rgb = _hex_to_rgb255(cloak_hex) if isinstance(cloak_hex, str) and cloak_hex else (234, 179, 8)
    seed_val = (armor_rgb[0] * 7 + armor_rgb[1] * 13 + armor_rgb[2] * 19 + trim_rgb[0] * 3 + accent_rgb[2] * 5) & 0xFFFF
    return load_character_texture_128("hero", (armor_rgb, trim_rgb, accent_rgb), seed=seed_val)


def _monster_texture_kind(enemy_id: str, tier: str) -> str:
    if tier == "rare_boss":
        return "rare_boss"
    if tier == "mid_boss":
        return "mid_boss"
    if tier == "main_boss":
        return "main_boss"
    eid = enemy_id.lower()
    if "slime" in eid:
        return "slime"
    if any(tok in eid for tok in ("wolf", "boar", "yeti", "spider", "bat")):
        return "beast"
    if any(tok in eid for tok in ("golem", "treant")):
        return "stone"
    if any(tok in eid for tok in ("wisp", "drone", "wraith", "crystal", "void")):
        return "crystal"
    return "regular"


def build_hero_arms(root: Any, armor_hex: str = "#2563EB") -> dict[str, Any]:
    """영웅 좌·우 어깨 피벗 다관절 팔(소매·완갑·전완·손)을 생성해 root에 부착한다."""
    from ursina import Entity, color

    armor_rgb = _hex_to_rgb255(armor_hex)
    sleeve_col = color.rgb32(*armor_rgb)
    skin_col = color.rgb32(253, 230, 138)
    cuff_col = color.rgb32(120, 53, 15)
    glove_col = color.rgb32(71, 85, 105)
    hero_tex = resolve_hero_texture_128(armor_hex)

    arm_l = Entity(parent=root, position=(-0.38, 1.08, 0.0))
    sleeve_l = Entity(parent=arm_l, model="cube", color=sleeve_col, scale=(0.18, 0.28, 0.20), position=(0.0, -0.14, 0.0))
    cuff_l = Entity(parent=arm_l, model="cube", color=cuff_col, scale=(0.19, 0.08, 0.21), position=(0.0, -0.28, 0.01))
    forearm_l = Entity(parent=arm_l, model="cube", color=skin_col, scale=(0.15, 0.22, 0.16), position=(0.0, -0.40, 0.02))
    hand_l = Entity(parent=arm_l, model="cube", color=glove_col, scale=(0.14, 0.12, 0.15), position=(0.0, -0.52, 0.03))

    arm_r = Entity(parent=root, position=(0.38, 1.08, 0.0))
    sleeve_r = Entity(parent=arm_r, model="cube", color=sleeve_col, scale=(0.18, 0.28, 0.20), position=(0.0, -0.14, 0.0))
    cuff_r = Entity(parent=arm_r, model="cube", color=cuff_col, scale=(0.19, 0.08, 0.21), position=(0.0, -0.28, 0.01))
    forearm_r = Entity(parent=arm_r, model="cube", color=skin_col, scale=(0.15, 0.22, 0.16), position=(0.0, -0.40, 0.02))
    hand_r = Entity(parent=arm_r, model="cube", color=glove_col, scale=(0.14, 0.12, 0.15), position=(0.0, -0.52, 0.03))

    _apply_texture_safe(sleeve_l, hero_tex)
    _apply_texture_safe(sleeve_r, hero_tex)

    return {
        "arm_l": arm_l,
        "arm_r": arm_r,
        "sleeve_l": sleeve_l,
        "sleeve_r": sleeve_r,
        "cuff_l": cuff_l,
        "cuff_r": cuff_r,
        "forearm_l": forearm_l,
        "forearm_r": forearm_r,
        "hand_l": hand_l,
        "hand_r": hand_r,
    }


def _attach_mob_hp_bar(root: Any, sy: float) -> tuple[Any, Any]:
    """일반 몬스터용 머리 위 HP 바(hp_root, hp_fill)를 부착한다."""
    from ursina import Entity, color

    safe_sy = _safe_float(sy, 1.2, 0.2, 30.0)
    hp_root = Entity(parent=root, position=(0.0, safe_sy + 0.35, 0.0), billboard=True, enabled=False)
    Entity(
        parent=hp_root,
        model="quad",
        color=color.rgb32(15, 23, 42),
        scale=(0.92, 0.12, 1.0),
        position=(0.0, 0.0, 0.01),
        unlit=True,
    )
    hp_fill = Entity(
        parent=hp_root,
        model="quad",
        color=color.rgb32(239, 68, 68),
        scale=(0.86, 0.08, 1.0),
        position=(-0.43, 0.0, 0.0),
        origin=(-0.5, 0),
        unlit=True,
    )
    return (hp_root, hp_fill)


def _attach_elite_crown(root: Any, sx: float, sy: float, sz: float) -> tuple[Any, Any]:
    """중간보스(mid_boss) 전용 정예 왕관/문장 실루엣과 2페이즈 오라를 부착한다."""
    from ursina import Entity, color

    w = max(0.75, sx * 0.68)
    d = max(0.75, sz * 0.68)
    crown_y = sy + 0.18
    crown = Entity(
        parent=root,
        model="cube",
        color=color.rgb32(250, 204, 21),
        scale=(w, 0.20, d),
        position=(0.0, crown_y, 0.0),
        unlit=True,
    )
    # 3갈래 정예 왕관 뿔 + 중앙 홍옥 문장
    Entity(parent=crown, model="cube", color=color.rgb32(245, 158, 11), scale=(0.24, 1.45, 0.24), position=(-0.38, 0.85, 0.0), unlit=True)
    Entity(parent=crown, model="cube", color=color.rgb32(245, 158, 11), scale=(0.24, 1.45, 0.24), position=(0.38, 0.85, 0.0), unlit=True)
    Entity(parent=crown, model="cube", color=color.rgb32(253, 224, 71), scale=(0.28, 1.85, 0.28), position=(0.0, 1.05, 0.0), rotation_y=45.0, unlit=True)
    aura = Entity(
        parent=root,
        model="cube",
        color=color.rgba32(244, 63, 94, 72),
        scale=(sx * 1.24, sy * 1.12, sz * 1.24),
        position=(0.0, sy * 0.56, 0.0),
        unlit=True,
        enabled=False,
    )
    apply_alpha_transparency(aura)
    return crown, aura


def _attach_mythic_crest(
    root: Any,
    sx: float,
    sy: float,
    sz: float,
    ring_rgb: tuple[int, int, int] = (250, 204, 21),
) -> tuple[Any, Any, Any]:
    """레어보스(rare_boss) 전용 신화 문장 크레스트·상시 회전 오라 링·2페이즈 오라를 부착한다."""
    from ursina import Entity, color

    w = max(1.05, sx * 0.72)
    d = max(1.05, sz * 0.72)
    crest_y = sy + 0.24
    crown = Entity(
        parent=root,
        model="cube",
        color=color.rgb32(250, 204, 21),
        scale=(w, 0.24, d),
        position=(0.0, crest_y, 0.0),
        unlit=True,
    )
    Entity(parent=crown, model="cube", color=color.rgb32(253, 224, 71), scale=(0.24, 2.20, 0.24), position=(0.0, 1.20, 0.0), rotation_y=45.0, unlit=True)
    Entity(parent=crown, model="cube", color=color.rgb32(*ring_rgb), scale=(0.22, 1.65, 0.22), position=(-0.44, 0.92, 0.0), rotation_z=18.0, unlit=True)
    Entity(parent=crown, model="cube", color=color.rgb32(*ring_rgb), scale=(0.22, 1.65, 0.22), position=(0.44, 0.92, 0.0), rotation_z=-18.0, unlit=True)
    Entity(parent=crown, model="cube", color=color.rgb32(248, 250, 252), scale=(0.18, 0.95, 0.18), position=(0.0, 1.40, 0.36), rotation_y=45.0, unlit=True)

    ring_mesh = build_ring_mesh(16, inner_r=0.78, outer_r=1.0)
    is_quad = ring_mesh == "quad"
    ring_r = max(sx, sz) * 0.82
    mythic_ring = Entity(
        parent=root,
        model=ring_mesh,
        rotation_x=90.0 if is_quad else 0.0,
        position=(0.0, 0.14, 0.0),
        scale=(ring_r, ring_r, 1.0) if is_quad else (ring_r, 1.0, ring_r),
        color=color.rgba32(ring_rgb[0], ring_rgb[1], ring_rgb[2], 145),
        unlit=True,
        double_sided=True,
    )
    apply_additive_blend(mythic_ring)
    apply_depth_write(mythic_ring, False)

    aura = Entity(
        parent=root,
        model="cube",
        color=color.rgba32(244, 63, 94, 78),
        scale=(sx * 1.28, sy * 1.14, sz * 1.28),
        position=(0.0, sy * 0.56, 0.0),
        unlit=True,
        enabled=False,
    )
    apply_alpha_transparency(aura)
    return crown, aura, mythic_ring


def _build_extended_monster_parts(
    root: Any,
    enemy_id: str,
    tier: str,
    base_rgb: tuple[int, int, int],
    base_col: Any,
    eye_col: Any,
    is_raider: bool,
    sx: float,
    sy: float,
    sz: float,
) -> tuple[Any, Any, Any, Any, tuple[Any, Any] | None, dict[str, Any]] | None:
    """확장 32종(일반 19 + 중간보스 8 + 레어보스 5)의 고유 다관절 3D 모델을 생성한다."""
    from ursina import Entity, color

    dark_col = color.rgb32(*_rgb_tinted(base_rgb, 0.65))
    mid_col = color.rgb32(*_rgb_tinted(base_rgb, 0.85))
    light_col = color.rgb32(*_rgb_tinted(base_rgb, 1.18))
    crown: Any = None
    aura: Any = None
    hp_bar: tuple[Any, Any] | None = None

    # ------------------------------------------------------------------
    # 1. 슬라임 변종 (toxic_slime, magma_slime, golden_slime_king)
    # ------------------------------------------------------------------
    if enemy_id in ("toxic_slime", "magma_slime", "golden_slime_king"):
        sxz = sx
        sh = sy
        alpha_v = 220 if enemy_id != "toxic_slime" else 205
        slime_col = color.rgba32(base_rgb[0], base_rgb[1], base_rgb[2], alpha_v)
        body = Entity(parent=root, model="cube", color=slime_col, scale=(sxz, sh, sxz), position=(0.0, sh * 0.5, 0.0))
        apply_alpha_transparency(body)
        if enemy_id == "toxic_slime":
            nuc_col = color.rgb32(107, 33, 168)
            rim_col = color.rgb32(77, 124, 15)
            slime_eye = color.rgb32(217, 249, 157)
        elif enemy_id == "magma_slime":
            nuc_col = color.rgb32(253, 224, 71)
            rim_col = color.rgb32(68, 64, 60)
            slime_eye = color.rgb32(254, 240, 138)
        else:
            nuc_col = color.rgb32(254, 240, 138)
            rim_col = color.rgb32(217, 119, 6)
            slime_eye = color.rgb32(120, 53, 15)
        nucleus = Entity(
            parent=root,
            model="cube",
            color=nuc_col,
            scale=(sxz * 0.44, sh * 0.44, sxz * 0.44),
            position=(0.0, sh * 0.46, 0.0),
            unlit=(enemy_id != "toxic_slime"),
        )
        Entity(parent=root, model="cube", color=rim_col, scale=(sxz * 1.10, sh * 0.20, sxz * 1.10), position=(0.0, sh * 0.10, 0.0))
        if enemy_id == "toxic_slime":
            Entity(parent=root, model="cube", color=color.rgb32(190, 242, 100), scale=(0.24, 0.18, 0.24), position=(-0.22, sh + 0.04, 0.12), unlit=True)
            Entity(parent=root, model="cube", color=color.rgb32(163, 230, 53), scale=(0.18, 0.14, 0.18), position=(0.24, sh + 0.02, -0.14), unlit=True)
        elif enemy_id == "magma_slime":
            Entity(parent=root, model="cube", color=color.rgb32(41, 37, 36), scale=(sxz * 0.34, sh * 0.48, 0.14), position=(-sxz * 0.46, sh * 0.45, 0.0))
            Entity(parent=root, model="cube", color=color.rgb32(41, 37, 36), scale=(sxz * 0.34, sh * 0.48, 0.14), position=(sxz * 0.46, sh * 0.45, 0.0))
        else:
            # 황금 슬라임 왕 내부 보석 덩어리
            Entity(parent=root, model="cube", color=color.rgb32(239, 68, 68), scale=(0.34, 0.34, 0.34), position=(-0.48, sh * 0.42, 0.22), rotation_y=45.0, unlit=True)
            Entity(parent=root, model="cube", color=color.rgb32(56, 189, 248), scale=(0.34, 0.34, 0.34), position=(0.48, sh * 0.50, -0.22), rotation_y=45.0, unlit=True)
        Entity(parent=root, model="cube", color=slime_eye, scale=(sxz * 0.15, sh * 0.18, 0.08), position=(-sxz * 0.22, sh * 0.62, sxz * 0.52), unlit=True)
        Entity(parent=root, model="cube", color=slime_eye, scale=(sxz * 0.15, sh * 0.18, 0.08), position=(sxz * 0.22, sh * 0.62, sxz * 0.52), unlit=True)
        anim_parts: dict[str, Any] = {
            "style": "slime",
            "nucleus": nucleus,
            "base_sxz": sxz,
            "base_sy": sh,
            "nuc_y": sh * 0.46,
        }
        if tier == "rare_boss":
            crown, aura, mring = _attach_mythic_crest(root, sx, sy, sz, ring_rgb=(250, 204, 21))
            anim_parts["mythic_ring"] = mring
        else:
            hp_bar = _attach_mob_hp_bar(root, sy)
        return (body, slime_col, crown, aura, hp_bar, anim_parts)

    # ------------------------------------------------------------------
    # 2. 사족 야수 (wild_boar, frost_wolf, alpha_bloodwolf)
    # ------------------------------------------------------------------
    if enemy_id in ("wild_boar", "frost_wolf", "alpha_bloodwolf"):
        is_boar = enemy_id == "wild_boar"
        is_alpha = enemy_id == "alpha_bloodwolf"
        sc = 1.52 if is_alpha else (1.06 if enemy_id == "frost_wolf" else 1.0)
        body_w = (0.72 if is_boar else 0.58) * sc
        body_h = (0.50 if is_boar else 0.46) * sc
        body_l = (1.02 if is_boar else 0.98) * sc
        leg_h = (0.34 if is_boar else 0.40) * sc
        body_y = leg_h + body_h * 0.48
        body = Entity(parent=root, model="cube", color=base_col, scale=(body_w, body_h, body_l), position=(0.0, body_y, 0.0))
        head_y = body_y + body_h * 0.25
        Entity(parent=root, model="cube", color=mid_col if is_boar else base_col, scale=(body_w * 0.72, body_h * 0.78, body_w * 0.76), position=(0.0, head_y, body_l * 0.54))
        Entity(parent=root, model="cube", color=dark_col, scale=(body_w * 0.44, body_h * 0.42, body_w * 0.42), position=(0.0, head_y - 0.06 * sc, body_l * 0.78))
        if is_boar:
            # 멧돼지 상아 2개 + 갈기 능선
            Entity(parent=root, model="cube", color=color.rgb32(254, 243, 199), scale=(0.08, 0.22, 0.12), position=(-0.18, head_y - 0.02, body_l * 0.86), rotation_x=-28.0)
            Entity(parent=root, model="cube", color=color.rgb32(254, 243, 199), scale=(0.08, 0.22, 0.12), position=(0.18, head_y - 0.02, body_l * 0.86), rotation_x=-28.0)
            Entity(parent=root, model="cube", color=dark_col, scale=(0.24, 0.16, 0.78), position=(0.0, body_y + body_h * 0.55, 0.02))
            q_eye = color.rgb32(244, 63, 94) if is_raider else color.rgb32(251, 191, 36)
        elif enemy_id == "frost_wolf":
            # 서리 늑대 얼음 갈기 + 등 고드름
            Entity(parent=root, model="cube", color=color.rgb32(224, 242, 254), scale=(body_w * 1.12, body_h * 0.70, body_l * 0.34), position=(0.0, body_y + 0.06, body_l * 0.24))
            Entity(parent=root, model="cube", color=color.rgb32(186, 230, 253), scale=(0.14, 0.28, 0.14), position=(0.0, body_y + body_h * 0.62, -0.06), rotation_x=-18.0, unlit=True)
            q_eye = color.rgb32(56, 189, 248)
        else:
            # 핏빛 알파 늑대 진홍 갈기 + 송곳니
            Entity(parent=root, model="cube", color=color.rgb32(220, 38, 38), scale=(body_w * 1.16, body_h * 0.74, body_l * 0.42), position=(0.0, body_y + 0.10, body_l * 0.22))
            Entity(parent=root, model="cube", color=color.rgb32(248, 113, 113), scale=(0.18, 0.36, 0.22), position=(0.0, body_y + body_h * 0.66, -0.10), unlit=True)
            q_eye = color.rgb32(250, 204, 21)
        Entity(parent=root, model="cube", color=dark_col, scale=(0.12 * sc, 0.20 * sc, 0.10 * sc), position=(-body_w * 0.25, head_y + body_h * 0.48, body_l * 0.50))
        Entity(parent=root, model="cube", color=dark_col, scale=(0.12 * sc, 0.20 * sc, 0.10 * sc), position=(body_w * 0.25, head_y + body_h * 0.48, body_l * 0.50))
        Entity(parent=root, model="cube", color=q_eye, scale=(0.10 * sc, 0.09 * sc, 0.06), position=(-body_w * 0.22, head_y + 0.06 * sc, body_l * 0.76), unlit=True)
        Entity(parent=root, model="cube", color=q_eye, scale=(0.10 * sc, 0.09 * sc, 0.06), position=(body_w * 0.22, head_y + 0.06 * sc, body_l * 0.76), unlit=True)
        leg_fl = Entity(parent=root, model="cube", color=dark_col, scale=(0.16 * sc, leg_h, 0.16 * sc), position=(-body_w * 0.34, leg_h * 0.5, body_l * 0.34))
        leg_fr = Entity(parent=root, model="cube", color=dark_col, scale=(0.16 * sc, leg_h, 0.16 * sc), position=(body_w * 0.34, leg_h * 0.5, body_l * 0.34))
        leg_bl = Entity(parent=root, model="cube", color=dark_col, scale=(0.16 * sc, leg_h, 0.16 * sc), position=(-body_w * 0.34, leg_h * 0.5, -body_l * 0.34))
        leg_br = Entity(parent=root, model="cube", color=dark_col, scale=(0.16 * sc, leg_h, 0.16 * sc), position=(body_w * 0.34, leg_h * 0.5, -body_l * 0.34))
        tail = Entity(parent=root, model="cube", color=light_col, scale=(0.14 * sc, 0.14 * sc, 0.44 * sc), position=(0.0, body_y + 0.08 * sc, -body_l * 0.62), rotation_x=24.0)
        anim_parts = {"style": "quadruped", "legs_4": (leg_fl, leg_fr, leg_bl, leg_br), "tail": tail}
        if tier == "mid_boss":
            crown, aura = _attach_elite_crown(root, sx, sy, sz)
        else:
            hp_bar = _attach_mob_hp_bar(root, sy)
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    # ------------------------------------------------------------------
    # 3. 박쥐 비행형 (night_bat)
    # ------------------------------------------------------------------
    if enemy_id == "night_bat":
        body = Entity(parent=root, model="cube", color=base_col, scale=(0.34, 0.40, 0.30), position=(0.0, 0.92, 0.0))
        Entity(parent=root, model="cube", color=dark_col, scale=(0.10, 0.18, 0.08), position=(-0.12, 1.18, 0.04))
        Entity(parent=root, model="cube", color=dark_col, scale=(0.10, 0.18, 0.08), position=(0.12, 1.18, 0.04))
        Entity(parent=root, model="cube", color=color.rgb32(244, 63, 94), scale=(0.08, 0.08, 0.05), position=(-0.09, 0.98, 0.16), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(244, 63, 94), scale=(0.08, 0.08, 0.05), position=(0.09, 0.98, 0.16), unlit=True)
        wing_l = Entity(parent=root, position=(-0.18, 0.96, 0.0))
        Entity(parent=wing_l, model="cube", color=mid_col, scale=(0.56, 0.06, 0.32), position=(-0.28, 0.0, 0.0))
        Entity(parent=wing_l, model="cube", color=dark_col, scale=(0.30, 0.05, 0.24), position=(-0.60, -0.04, -0.04))
        wing_r = Entity(parent=root, position=(0.18, 0.96, 0.0))
        Entity(parent=wing_r, model="cube", color=mid_col, scale=(0.56, 0.06, 0.32), position=(0.28, 0.0, 0.0))
        Entity(parent=wing_r, model="cube", color=dark_col, scale=(0.30, 0.05, 0.24), position=(0.60, -0.04, -0.04))
        anim_parts = {"style": "bat", "wing_l": wing_l, "wing_r": wing_r}
        hp_bar = _attach_mob_hp_bar(root, sy + 0.55)
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    # ------------------------------------------------------------------
    # 4. 거미 8족형 (venom_spider, broodmother_arachne)
    # ------------------------------------------------------------------
    if enemy_id in ("venom_spider", "broodmother_arachne"):
        sc = 1.72 if enemy_id == "broodmother_arachne" else 1.0
        venom_col = color.rgb32(163, 230, 53)
        body = Entity(parent=root, model="cube", color=base_col, scale=(0.56 * sc, 0.34 * sc, 0.52 * sc), position=(0.0, 0.38 * sc, 0.14 * sc))
        Entity(parent=root, model="cube", color=dark_col, scale=(0.74 * sc, 0.50 * sc, 0.78 * sc), position=(0.0, 0.48 * sc, -0.42 * sc))
        Entity(parent=root, model="cube", color=venom_col, scale=(0.38 * sc, 0.18 * sc, 0.46 * sc), position=(0.0, 0.74 * sc, -0.42 * sc), unlit=True)
        for ex in (-0.16, -0.06, 0.06, 0.16):
            Entity(parent=root, model="cube", color=venom_col, scale=(0.07 * sc, 0.07 * sc, 0.05), position=(ex * sc, 0.44 * sc, 0.42 * sc), unlit=True)
        legs_l: list[Any] = []
        legs_r: list[Any] = []
        for idx, z_off in enumerate((0.28, 0.08, -0.12, -0.32)):
            ll = Entity(parent=root, position=(-0.28 * sc, 0.34 * sc, z_off * sc))
            Entity(parent=ll, model="cube", color=mid_col, scale=(0.54 * sc, 0.10 * sc, 0.10 * sc), position=(-0.26 * sc, -0.10 * sc, 0.0), rotation_z=28.0)
            legs_l.append(ll)
            lr = Entity(parent=root, position=(0.28 * sc, 0.34 * sc, z_off * sc))
            Entity(parent=lr, model="cube", color=mid_col, scale=(0.54 * sc, 0.10 * sc, 0.10 * sc), position=(0.26 * sc, -0.10 * sc, 0.0), rotation_z=-28.0)
            legs_r.append(lr)
        anim_parts = {"style": "spider", "legs_l": tuple(legs_l), "legs_r": tuple(legs_r)}
        if tier == "mid_boss":
            crown, aura = _attach_elite_crown(root, sx, sy, sz)
        else:
            hp_bar = _attach_mob_hp_bar(root, sy)
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    # ------------------------------------------------------------------
    # 5. 인간형·고블린·궁수·정찰병·주술사·석궁병·기사·암살자 (7종 일반)
    # ------------------------------------------------------------------
    if enemy_id in (
        "meadow_archer",
        "bandit_scout",
        "goblin_archer",
        "goblin_shaman",
        "iron_crossbowman",
        "crystal_knight",
        "void_stalker",
    ):
        is_gob = enemy_id in ("goblin_archer", "goblin_shaman")
        is_tall = enemy_id in ("crystal_knight", "void_stalker")
        sc = 1.18 if enemy_id == "crystal_knight" else (1.08 if enemy_id == "void_stalker" else (0.94 if is_gob else 1.0))
        leg_h = 0.44 * sc
        torso_h = 0.56 * sc
        torso_w = (0.62 if enemy_id == "crystal_knight" else 0.50) * sc
        torso_y = leg_h + torso_h * 0.5
        head_y = leg_h + torso_h + 0.24 * sc
        body = Entity(parent=root, model="cube", color=base_col, scale=(torso_w, torso_h, 0.36 * sc), position=(0.0, torso_y, 0.0))
        head_col = light_col if is_gob else (color.rgb32(253, 230, 138) if enemy_id in ("meadow_archer", "bandit_scout") else dark_col)
        Entity(parent=root, model="cube", color=head_col, scale=(0.44 * sc, 0.42 * sc, 0.42 * sc), position=(0.0, head_y, 0.02))
        if is_gob:
            Entity(parent=root, model="cube", color=dark_col, scale=(0.24, 0.10, 0.08), position=(-0.32, head_y + 0.04, 0.02), rotation_z=22.0)
            Entity(parent=root, model="cube", color=dark_col, scale=(0.24, 0.10, 0.08), position=(0.32, head_y + 0.04, 0.02), rotation_z=-22.0)
        else:
            # 후드/투구
            hood_col = color.rgb32(153, 27, 27) if enemy_id == "bandit_scout" else (color.rgb32(56, 224, 240) if enemy_id == "crystal_knight" else dark_col)
            Entity(parent=root, model="cube", color=hood_col, scale=(0.48 * sc, 0.16 * sc, 0.46 * sc), position=(0.0, head_y + 0.18 * sc, 0.0))
        b_eye = (
            color.rgb32(232, 121, 249) if enemy_id == "void_stalker"
            else (color.rgb32(56, 224, 240) if enemy_id == "crystal_knight"
                  else (color.rgb32(192, 132, 252) if enemy_id == "goblin_shaman" else eye_col))
        )
        Entity(parent=root, model="cube", color=b_eye, scale=(0.09 * sc, 0.08 * sc, 0.05), position=(-0.11 * sc, head_y + 0.02, 0.23 * sc), unlit=(is_tall or enemy_id == "goblin_shaman"))
        Entity(parent=root, model="cube", color=b_eye, scale=(0.09 * sc, 0.08 * sc, 0.05), position=(0.11 * sc, head_y + 0.02, 0.23 * sc), unlit=(is_tall or enemy_id == "goblin_shaman"))

        leg_l = Entity(parent=root, model="cube", color=dark_col, scale=(0.18 * sc, leg_h, 0.20 * sc), position=(-0.14 * sc, leg_h * 0.5, 0.0))
        leg_r = Entity(parent=root, model="cube", color=dark_col, scale=(0.18 * sc, leg_h, 0.20 * sc), position=(0.14 * sc, leg_h * 0.5, 0.0))
        arm_l = Entity(parent=root, model="cube", color=mid_col, scale=(0.16 * sc, 0.46 * sc, 0.16 * sc), position=(-(torso_w * 0.5 + 0.10 * sc), torso_y + 0.04, 0.02))
        arm_r = Entity(parent=root, model="cube", color=mid_col, scale=(0.16 * sc, 0.46 * sc, 0.16 * sc), position=(torso_w * 0.5 + 0.10 * sc, torso_y + 0.04, 0.02))

        if enemy_id in ("meadow_archer", "goblin_archer"):
            # 등 화살통 + 오른손 활
            Entity(parent=root, model="cube", color=color.rgb32(120, 53, 15), scale=(0.18, 0.42, 0.14), position=(-0.10, torso_y + 0.08, -0.24), rotation_z=16.0)
            Entity(parent=arm_r, model="cube", color=color.rgb32(176, 125, 79), scale=(0.07, 0.64, 0.10), position=(0.0, -0.06, 0.24))
            if enemy_id == "goblin_archer":
                Entity(parent=arm_r, model="cube", color=color.rgb32(132, 204, 22), scale=(0.08, 0.08, 0.36), position=(0.0, -0.06, 0.34), unlit=True)
        elif enemy_id == "bandit_scout":
            # 쌍단검 + 진홍 스카프
            Entity(parent=root, model="cube", color=color.rgb32(220, 38, 38), scale=(0.54, 0.12, 0.40), position=(0.0, torso_y + 0.24, 0.02))
            Entity(parent=arm_l, model="cube", color=color.rgb32(203, 213, 225), scale=(0.07, 0.08, 0.42), position=(0.0, -0.16, 0.22))
            Entity(parent=arm_r, model="cube", color=color.rgb32(203, 213, 225), scale=(0.07, 0.08, 0.42), position=(0.0, -0.16, 0.22))
        elif enemy_id == "goblin_shaman":
            # 주술사 토템 지팡이 + 보라 오브
            Entity(parent=arm_r, model="cube", color=color.rgb32(120, 53, 15), scale=(0.08, 0.96, 0.08), position=(0.0, 0.08, 0.22))
            Entity(parent=arm_r, model="cube", color=color.rgb32(192, 132, 252), scale=(0.20, 0.20, 0.20), position=(0.0, 0.58, 0.22), rotation_y=45.0, unlit=True)
        elif enemy_id == "iron_crossbowman":
            # 철갑 어깨 + 가로 석궁
            Entity(parent=root, model="cube", color=color.rgb32(148, 163, 184), scale=(0.22, 0.20, 0.34), position=(-0.34, torso_y + 0.24, 0.0))
            Entity(parent=root, model="cube", color=color.rgb32(148, 163, 184), scale=(0.22, 0.20, 0.34), position=(0.34, torso_y + 0.24, 0.0))
            Entity(parent=arm_r, model="cube", color=color.rgb32(71, 85, 105), scale=(0.12, 0.12, 0.56), position=(0.0, -0.10, 0.30))
            Entity(parent=arm_r, model="cube", color=color.rgb32(203, 213, 225), scale=(0.56, 0.08, 0.08), position=(0.0, -0.10, 0.44))
        elif enemy_id == "crystal_knight":
            # 수정 타워 방패 + 수정 창검 + 견갑
            Entity(parent=root, model="cube", color=light_col, scale=(0.28, 0.26, 0.42), position=(-0.44, torso_y + 0.28, 0.0))
            Entity(parent=root, model="cube", color=light_col, scale=(0.28, 0.26, 0.42), position=(0.44, torso_y + 0.28, 0.0))
            Entity(parent=arm_l, model="cube", color=color.rgb32(56, 224, 240), scale=(0.12, 0.72, 0.46), position=(-0.12, -0.06, 0.18), unlit=True)
            Entity(parent=arm_r, model="cube", color=color.rgb32(165, 180, 252), scale=(0.10, 0.12, 0.92), position=(0.0, -0.14, 0.46), unlit=True)
        else:
            # void_stalker: 쌍 공허 에너지 검 + 망토
            Entity(parent=root, model="cube", color=color.rgb32(59, 7, 100), scale=(0.54, 0.74, 0.10), position=(0.0, torso_y - 0.06, -0.22), rotation_x=10.0)
            Entity(parent=arm_l, model="cube", color=color.rgb32(192, 132, 252), scale=(0.08, 0.09, 0.68), position=(0.0, -0.16, 0.34), unlit=True)
            Entity(parent=arm_r, model="cube", color=color.rgb32(192, 132, 252), scale=(0.08, 0.09, 0.68), position=(0.0, -0.16, 0.34), unlit=True)

        anim_parts = {"style": "biped", "leg_l": leg_l, "leg_r": leg_r, "arm_l": arm_l, "arm_r": arm_r}
        hp_bar = _attach_mob_hp_bar(root, sy)
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    # ------------------------------------------------------------------
    # 6. 부유 정령·드론·망령 (frost_wisp, prism_drone, shadow_wraith)
    # ------------------------------------------------------------------
    if enemy_id in ("frost_wisp", "prism_drone", "shadow_wraith"):
        if enemy_id == "shadow_wraith":
            body = Entity(parent=root, model="cube", color=base_col, scale=(0.56, 0.92, 0.44), position=(0.0, 1.02, 0.0))
            Entity(parent=root, model="cube", color=dark_col, scale=(0.38, 0.46, 0.32), position=(0.0, 0.42, 0.0))
            Entity(parent=root, model="cube", color=color.rgb32(30, 27, 75), scale=(0.48, 0.44, 0.46), position=(0.0, 1.54, 0.04))
            Entity(parent=root, model="cube", color=color.rgb32(244, 63, 94), scale=(0.11, 0.09, 0.06), position=(-0.12, 1.56, 0.28), unlit=True)
            Entity(parent=root, model="cube", color=color.rgb32(244, 63, 94), scale=(0.11, 0.09, 0.06), position=(0.12, 1.56, 0.28), unlit=True)
            orbit_root = Entity(parent=root, position=(0.0, 1.06, 0.0))
            shards_l: list[Any] = []
            for idx in range(3):
                ang = idx * (math.tau / 3.0)
                shards_l.append(Entity(parent=orbit_root, model="cube", color=color.rgb32(168, 85, 247), scale=(0.14, 0.28, 0.14), position=(math.cos(ang) * 0.62, 0.08 * (idx - 1), math.sin(ang) * 0.62), unlit=True))
            halo = Entity(parent=root, model="cube", color=color.rgba32(99, 102, 241, 76), scale=(0.82, 0.12, 0.82), position=(0.0, 1.66, 0.0), unlit=True, double_sided=True)
            apply_additive_blend(halo)
            anim_parts = {"style": "wisp", "orbit_root": orbit_root, "shards": tuple(shards_l), "halo": halo}
        else:
            core_y = 0.86
            body = Entity(parent=root, model="cube", color=base_col, scale=(0.52, 0.64, 0.52), position=(0.0, core_y, 0.0), rotation_y=45.0, unlit=True)
            inner_c = color.rgb32(240, 249, 255) if enemy_id == "frost_wisp" else color.rgb32(244, 63, 94)
            Entity(parent=root, model="cube", color=inner_c, scale=(0.24, 0.28, 0.24), position=(0.0, core_y, 0.18 if enemy_id == "prism_drone" else 0.0), unlit=True)
            halo = Entity(parent=root, model="cube", color=color.rgba32(base_rgb[0], base_rgb[1], base_rgb[2], 82), scale=(0.80, 0.14 if enemy_id == "prism_drone" else 0.72, 0.80), position=(0.0, core_y, 0.0), unlit=True, double_sided=True)
            apply_additive_blend(halo)
            orbit_root = Entity(parent=root, position=(0.0, core_y, 0.0))
            shards_l = []
            for idx in range(3):
                ang = idx * (math.tau / 3.0)
                sh_c = color.rgb32(224, 242, 254) if enemy_id == "frost_wisp" else color.rgb32(56, 224, 240)
                shards_l.append(Entity(parent=orbit_root, model="cube", color=sh_c, scale=(0.14, 0.34, 0.14), position=(math.cos(ang) * 0.58, 0.05 * (idx - 1), math.sin(ang) * 0.58), rotation_y=45.0, unlit=True))
            anim_parts = {"style": "wisp", "orbit_root": orbit_root, "shards": tuple(shards_l), "halo": halo}
        hp_bar = _attach_mob_hp_bar(root, sy)
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    # ------------------------------------------------------------------
    # 7. 중장갑 거인형 일반 몹 (forest_treant, snow_yeti, rune_golem)
    # ------------------------------------------------------------------
    if enemy_id in ("forest_treant", "snow_yeti", "rune_golem"):
        sc = sy / 2.05
        body = Entity(parent=root, model="cube", color=base_col, scale=(1.04 * sc, 0.96 * sc, 0.82 * sc), position=(0.0, 1.18 * sc, 0.0))
        leg_l = Entity(parent=root, model="cube", color=dark_col, scale=(0.36 * sc, 0.64 * sc, 0.42 * sc), position=(-0.30 * sc, 0.32 * sc, 0.0))
        leg_r = Entity(parent=root, model="cube", color=dark_col, scale=(0.36 * sc, 0.64 * sc, 0.42 * sc), position=(0.30 * sc, 0.32 * sc, 0.0))
        arm_l = Entity(parent=root, model="cube", color=mid_col, scale=(0.34 * sc, 0.96 * sc, 0.36 * sc), position=(-0.72 * sc, 0.96 * sc, 0.08))
        arm_r = Entity(parent=root, model="cube", color=mid_col, scale=(0.34 * sc, 0.96 * sc, 0.36 * sc), position=(0.72 * sc, 0.96 * sc, 0.08))
        Entity(parent=root, model="cube", color=dark_col if enemy_id != "snow_yeti" else light_col, scale=(0.56 * sc, 0.44 * sc, 0.54 * sc), position=(0.0, 1.76 * sc, 0.10))
        if enemy_id == "forest_treant":
            Entity(parent=root, model="cube", color=color.rgb32(21, 128, 61), scale=(1.32 * sc, 0.44 * sc, 1.12 * sc), position=(0.0, 2.02 * sc, 0.0))
            core = Entity(parent=root, model="cube", color=color.rgb32(245, 158, 11), scale=(0.28 * sc, 0.34 * sc, 0.10), position=(0.0, 1.20 * sc, 0.43 * sc), unlit=True)
            h_eye = color.rgb32(250, 204, 21)
        elif enemy_id == "snow_yeti":
            Entity(parent=root, model="cube", color=color.rgb32(186, 230, 253), scale=(0.44 * sc, 0.36 * sc, 0.58 * sc), position=(-0.66 * sc, 1.56 * sc, 0.0))
            Entity(parent=root, model="cube", color=color.rgb32(186, 230, 253), scale=(0.44 * sc, 0.36 * sc, 0.58 * sc), position=(0.66 * sc, 1.56 * sc, 0.0))
            Entity(parent=root, model="cube", color=color.rgb32(148, 163, 184), scale=(0.14 * sc, 0.36 * sc, 0.14 * sc), position=(-0.28 * sc, 2.04 * sc, 0.12), rotation_z=22.0)
            Entity(parent=root, model="cube", color=color.rgb32(148, 163, 184), scale=(0.14 * sc, 0.36 * sc, 0.14 * sc), position=(0.28 * sc, 2.04 * sc, 0.12), rotation_z=-22.0)
            core = None
            h_eye = color.rgb32(56, 189, 248)
        else:
            # rune_golem: 발광 룬 코어 + 부유 룬 어깨
            Entity(parent=root, model="cube", color=color.rgb32(96, 165, 250), scale=(0.46 * sc, 0.40 * sc, 0.60 * sc), position=(-0.74 * sc, 1.62 * sc, 0.0), unlit=True)
            Entity(parent=root, model="cube", color=color.rgb32(96, 165, 250), scale=(0.46 * sc, 0.40 * sc, 0.60 * sc), position=(0.74 * sc, 1.62 * sc, 0.0), unlit=True)
            core = Entity(parent=root, model="cube", color=color.rgb32(147, 197, 253), scale=(0.34 * sc, 0.42 * sc, 0.12), position=(0.0, 1.22 * sc, 0.44 * sc), rotation_z=45.0, unlit=True)
            h_eye = color.rgb32(147, 197, 253)
        Entity(parent=root, model="cube", color=h_eye, scale=(0.13 * sc, 0.10 * sc, 0.06), position=(-0.15 * sc, 1.80 * sc, 0.38 * sc), unlit=True)
        Entity(parent=root, model="cube", color=h_eye, scale=(0.13 * sc, 0.10 * sc, 0.06), position=(0.15 * sc, 1.80 * sc, 0.38 * sc), unlit=True)
        anim_parts = {"style": "heavy", "leg_l": leg_l, "leg_r": leg_r, "arm_l": arm_l, "arm_r": arm_r, "core": core}
        hp_bar = _attach_mob_hp_bar(root, sy)
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    # ------------------------------------------------------------------
    # 8. 중간보스 중장갑·거신형 (goblin_warlord, elder_treant_warden,
    #    frost_tyrant_yeti, obsidian_crusher, ancient_rune_sentinel)
    # ------------------------------------------------------------------
    if enemy_id in (
        "goblin_warlord",
        "elder_treant_warden",
        "frost_tyrant_yeti",
        "obsidian_crusher",
        "ancient_rune_sentinel",
    ):
        sc = sy / 2.85
        body = Entity(parent=root, model="cube", color=base_col, scale=(1.42 * sc, 1.38 * sc, 1.12 * sc), position=(0.0, 1.56 * sc, 0.0))
        leg_l = Entity(parent=root, model="cube", color=dark_col, scale=(0.52 * sc, 0.88 * sc, 0.60 * sc), position=(-0.44 * sc, 0.44 * sc, 0.0))
        leg_r = Entity(parent=root, model="cube", color=dark_col, scale=(0.52 * sc, 0.88 * sc, 0.60 * sc), position=(0.44 * sc, 0.44 * sc, 0.0))
        arm_l = Entity(parent=root, model="cube", color=mid_col, scale=(0.46 * sc, 1.38 * sc, 0.48 * sc), position=(-1.04 * sc, 1.36 * sc, 0.12))
        arm_r = Entity(parent=root, model="cube", color=mid_col, scale=(0.46 * sc, 1.38 * sc, 0.48 * sc), position=(1.04 * sc, 1.36 * sc, 0.12))
        Entity(parent=root, model="cube", color=light_col if enemy_id == "goblin_warlord" else dark_col, scale=(0.76 * sc, 0.62 * sc, 0.72 * sc), position=(0.0, 2.38 * sc, 0.14))
        extra_halo: Any = None
        if enemy_id == "goblin_warlord":
            # 고블린 군주: 가시 철견갑·전투 망토·대형 도끼
            Entity(parent=root, model="cube", color=color.rgb32(153, 27, 27), scale=(1.20 * sc, 1.32 * sc, 0.14 * sc), position=(0.0, 1.48 * sc, -0.62 * sc))
            Entity(parent=root, model="cube", color=color.rgb32(100, 116, 139), scale=(0.58 * sc, 0.44 * sc, 0.66 * sc), position=(-0.92 * sc, 2.18 * sc, 0.0))
            Entity(parent=root, model="cube", color=color.rgb32(100, 116, 139), scale=(0.58 * sc, 0.44 * sc, 0.66 * sc), position=(0.92 * sc, 2.18 * sc, 0.0))
            Entity(parent=arm_r, model="cube", color=color.rgb32(203, 213, 225), scale=(0.18 * sc, 0.56 * sc, 1.35 * sc), position=(0.0, -0.48 * sc, 0.62 * sc))
            core = None
        elif enemy_id == "elder_treant_warden":
            # 고목 수호자: 광폭 수관 + 호박석 심장
            Entity(parent=root, model="cube", color=color.rgb32(21, 128, 61), scale=(1.82 * sc, 0.62 * sc, 1.56 * sc), position=(0.0, 2.74 * sc, 0.0))
            core = Entity(parent=root, model="cube", color=color.rgb32(245, 158, 11), scale=(0.42 * sc, 0.52 * sc, 0.14), position=(0.0, 1.60 * sc, 0.58 * sc), unlit=True)
        elif enemy_id == "frost_tyrant_yeti":
            # 서리 폭군 예티: 빙결 뿔 + 얼음 심장
            Entity(parent=root, model="cube", color=color.rgb32(56, 189, 248), scale=(0.24 * sc, 0.68 * sc, 0.24 * sc), position=(-0.44 * sc, 2.76 * sc, 0.10), rotation_z=24.0, unlit=True)
            Entity(parent=root, model="cube", color=color.rgb32(56, 189, 248), scale=(0.24 * sc, 0.68 * sc, 0.24 * sc), position=(0.44 * sc, 2.76 * sc, 0.10), rotation_z=-24.0, unlit=True)
            core = Entity(parent=root, model="cube", color=color.rgb32(125, 211, 252), scale=(0.46 * sc, 0.48 * sc, 0.16), position=(0.0, 1.62 * sc, 0.58 * sc), unlit=True)
        elif enemy_id == "obsidian_crusher":
            # 흑요석 분쇄자: 용암 균열 코어 + 거대 흑요석 주먹
            core = Entity(parent=root, model="cube", color=color.rgb32(249, 115, 22), scale=(0.52 * sc, 0.52 * sc, 0.16), position=(0.0, 1.58 * sc, 0.58 * sc), unlit=True)
            Entity(parent=arm_l, model="cube", color=color.rgb32(234, 88, 12), scale=(0.64 * sc, 0.52 * sc, 0.64 * sc), position=(0.0, -0.68 * sc, 0.08), unlit=True)
            Entity(parent=arm_r, model="cube", color=color.rgb32(234, 88, 12), scale=(0.64 * sc, 0.52 * sc, 0.64 * sc), position=(0.0, -0.68 * sc, 0.08), unlit=True)
        else:
            # ancient_rune_sentinel: 룬 방패 + 룬 미늘창 + 회전 룬 헤일로
            core = Entity(parent=root, model="cube", color=color.rgb32(96, 165, 250), scale=(0.48 * sc, 0.56 * sc, 0.16), position=(0.0, 1.60 * sc, 0.58 * sc), rotation_z=45.0, unlit=True)
            Entity(parent=arm_l, model="cube", color=color.rgb32(59, 130, 246), scale=(0.18 * sc, 1.10 * sc, 0.72 * sc), position=(-0.22 * sc, -0.18 * sc, 0.24 * sc), unlit=True)
            Entity(parent=arm_r, model="cube", color=color.rgb32(147, 197, 253), scale=(0.14 * sc, 0.16 * sc, 1.55 * sc), position=(0.0, -0.40 * sc, 0.68 * sc), unlit=True)
            extra_halo = Entity(parent=root, model="cube", color=color.rgba32(96, 165, 250, 150), scale=(1.56 * sc, 0.14, 1.56 * sc), position=(0.0, 2.72 * sc, -0.10), unlit=True, double_sided=True)
            apply_additive_blend(extra_halo)
        Entity(parent=root, model="cube", color=eye_col, scale=(0.18 * sc, 0.14 * sc, 0.08), position=(-0.20 * sc, 2.42 * sc, 0.52 * sc), unlit=True)
        Entity(parent=root, model="cube", color=eye_col, scale=(0.18 * sc, 0.14 * sc, 0.08), position=(0.20 * sc, 2.42 * sc, 0.52 * sc), unlit=True)
        crown, aura = _attach_elite_crown(root, sx, sy, sz)
        anim_parts = {"style": "boss_heavy", "leg_l": leg_l, "leg_r": leg_r, "arm_l": arm_l, "arm_r": arm_r, "core": core}
        if extra_halo is not None:
            anim_parts["halo"] = extra_halo
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    # ------------------------------------------------------------------
    # 9. 중간보스 부유형 (crystal_arbiter)
    # ------------------------------------------------------------------
    if enemy_id == "crystal_arbiter":
        body = Entity(parent=root, model="cube", color=base_col, scale=(1.12, 1.54, 0.96), position=(0.0, 1.62, 0.0))
        Entity(parent=root, model="cube", color=dark_col, scale=(0.76, 0.68, 0.68), position=(0.0, 0.62, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(14, 116, 144), scale=(0.64, 0.60, 0.64), position=(0.0, 2.46, 0.06))
        core = Entity(parent=root, model="cube", color=color.rgb32(224, 242, 254), scale=(0.36, 0.48, 0.36), position=(0.0, 1.66, 0.48), rotation_y=45.0, unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(250, 204, 21), scale=(0.36, 0.12, 0.08), position=(0.0, 2.48, 0.40), unlit=True)
        orbit_root = Entity(parent=root, position=(0.0, 1.80, 0.0))
        for idx in range(4):
            ang = idx * (math.tau * 0.25)
            Entity(parent=orbit_root, model="cube", color=color.rgb32(103, 232, 249), scale=(0.20, 0.62, 0.20), position=(math.cos(ang) * 1.24, 0.10 * (1 if idx % 2 == 0 else -1), math.sin(ang) * 1.24), rotation_y=45.0, unlit=True)
        halo = Entity(parent=root, model="cube", color=color.rgba32(6, 182, 212, 165), scale=(1.36, 0.12, 1.36), position=(0.0, 2.74, -0.06), unlit=True, double_sided=True)
        apply_additive_blend(halo)
        crown, aura = _attach_elite_crown(root, sx, sy, sz)
        anim_parts = {"style": "boss_hover", "orbit_root": orbit_root, "core": core, "halo": halo}
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    # ------------------------------------------------------------------
    # 10. 레어보스 4종 (midnight_reaper, frostwyrm_drake,
    #     volcanic_behemoth, void_architect) — golden_slime_king은 위 1번 처리
    # ------------------------------------------------------------------
    if enemy_id == "midnight_reaper":
        body = Entity(parent=root, model="cube", color=base_col, scale=(1.12, 1.72, 0.92), position=(0.0, 1.66, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(15, 23, 42), scale=(0.78, 0.72, 0.68), position=(0.0, 0.62, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(30, 27, 75), scale=(0.74, 0.68, 0.74), position=(0.0, 2.66, 0.08))
        Entity(parent=root, model="cube", color=color.rgb32(244, 63, 94), scale=(0.18, 0.14, 0.08), position=(-0.18, 2.68, 0.46), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(244, 63, 94), scale=(0.18, 0.14, 0.08), position=(0.18, 2.68, 0.46), unlit=True)
        # 사신의 대형 핏빛 낫
        arm_r = Entity(parent=root, position=(0.86, 1.88, 0.18))
        Entity(parent=arm_r, model="cube", color=color.rgb32(71, 85, 105), scale=(0.14, 2.35, 0.14), position=(0.0, 0.10, 0.36), rotation_x=22.0)
        Entity(parent=arm_r, model="cube", color=color.rgb32(244, 63, 94), scale=(0.10, 0.32, 1.28), position=(0.0, 1.18, 0.88), unlit=True)
        orbit_root = Entity(parent=root, position=(0.0, 1.80, 0.0))
        for idx in range(4):
            ang = idx * (math.tau * 0.25)
            Entity(parent=orbit_root, model="cube", color=color.rgb32(244, 63, 94), scale=(0.20, 0.36, 0.20), position=(math.cos(ang) * 1.28, 0.18, math.sin(ang) * 1.28), unlit=True)
        crown, aura, mring = _attach_mythic_crest(root, sx, sy, sz, ring_rgb=(244, 63, 94))
        anim_parts = {"style": "boss_hover", "orbit_root": orbit_root, "arm_r": arm_r, "mythic_ring": mring}
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    if enemy_id == "frostwyrm_drake":
        # 날개 달린 서리룡
        body = Entity(parent=root, model="cube", color=base_col, scale=(1.42, 1.12, 2.18), position=(0.0, 1.56, 0.0))
        Entity(parent=root, model="cube", color=light_col, scale=(0.76, 0.92, 0.78), position=(0.0, 2.26, 1.06), rotation_x=18.0)
        Entity(parent=root, model="cube", color=dark_col, scale=(0.86, 0.62, 1.08), position=(0.0, 2.54, 1.54))
        Entity(parent=root, model="cube", color=color.rgb32(186, 230, 253), scale=(0.18, 0.56, 0.18), position=(-0.34, 2.94, 1.32), rotation_z=22.0, unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(186, 230, 253), scale=(0.18, 0.56, 0.18), position=(0.34, 2.94, 1.32), rotation_z=-22.0, unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(103, 232, 249), scale=(0.18, 0.14, 0.08), position=(-0.24, 2.62, 2.08), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(103, 232, 249), scale=(0.18, 0.14, 0.08), position=(0.24, 2.62, 2.08), unlit=True)
        tail = Entity(parent=root, model="cube", color=dark_col, scale=(0.56, 0.44, 1.48), position=(0.0, 1.32, -1.62), rotation_x=-14.0)
        wing_l = Entity(parent=root, position=(-0.74, 1.94, 0.12))
        Entity(parent=wing_l, model="cube", color=color.rgb32(125, 211, 252), scale=(1.78, 0.14, 1.24), position=(-0.88, 0.0, -0.10))
        Entity(parent=wing_l, model="cube", color=color.rgb32(224, 242, 254), scale=(0.96, 0.12, 0.86), position=(-1.92, -0.08, -0.24), unlit=True)
        wing_r = Entity(parent=root, position=(0.74, 1.94, 0.12))
        Entity(parent=wing_r, model="cube", color=color.rgb32(125, 211, 252), scale=(1.78, 0.14, 1.24), position=(0.88, 0.0, -0.10))
        Entity(parent=wing_r, model="cube", color=color.rgb32(224, 242, 254), scale=(0.96, 0.12, 0.86), position=(1.92, -0.08, -0.24), unlit=True)
        crown, aura, mring = _attach_mythic_crest(root, sx, sy, sz, ring_rgb=(56, 189, 248))
        anim_parts = {"style": "boss_hover", "wing_l": wing_l, "wing_r": wing_r, "tail": tail, "mythic_ring": mring}
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    if enemy_id == "volcanic_behemoth":
        body = Entity(parent=root, model="cube", color=base_col, scale=(2.05, 1.82, 1.56), position=(0.0, 1.92, 0.0))
        leg_l = Entity(parent=root, model="cube", color=color.rgb32(41, 37, 36), scale=(0.80, 1.14, 0.88), position=(-0.68, 0.57, 0.0))
        leg_r = Entity(parent=root, model="cube", color=color.rgb32(41, 37, 36), scale=(0.80, 1.14, 0.88), position=(0.68, 0.57, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(41, 37, 36), scale=(0.98, 0.78, 1.14), position=(-1.28, 2.66, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(41, 37, 36), scale=(0.98, 0.78, 1.14), position=(1.28, 2.66, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(251, 146, 60), scale=(0.62, 0.24, 0.62), position=(-1.28, 3.10, 0.0), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(251, 146, 60), scale=(0.62, 0.24, 0.62), position=(1.28, 3.10, 0.0), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(68, 64, 60), scale=(1.00, 0.74, 0.96), position=(0.0, 2.94, 0.18))
        Entity(parent=root, model="cube", color=color.rgb32(253, 224, 71), scale=(0.24, 0.16, 0.08), position=(-0.26, 2.98, 0.68), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(253, 224, 71), scale=(0.24, 0.16, 0.08), position=(0.26, 2.98, 0.68), unlit=True)
        core = Entity(parent=root, model="cube", color=color.rgb32(253, 224, 71), scale=(0.72, 0.62, 0.20), position=(0.0, 1.98, 0.80), unlit=True)
        arm_l = Entity(parent=root, model="cube", color=dark_col, scale=(0.66, 1.82, 0.66), position=(-1.50, 1.66, 0.14))
        arm_r = Entity(parent=root, model="cube", color=dark_col, scale=(0.66, 1.82, 0.66), position=(1.50, 1.66, 0.14))
        # 화산 대검
        Entity(parent=arm_r, model="cube", color=color.rgb32(249, 115, 22), scale=(0.26, 0.34, 2.10), position=(0.0, -0.78, 1.05), unlit=True)
        crown, aura, mring = _attach_mythic_crest(root, sx, sy, sz, ring_rgb=(249, 115, 22))
        anim_parts = {"style": "boss_heavy", "leg_l": leg_l, "leg_r": leg_r, "arm_l": arm_l, "arm_r": arm_r, "core": core, "mythic_ring": mring}
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    if enemy_id == "void_architect":
        body = Entity(parent=root, model="cube", color=base_col, scale=(1.44, 1.92, 1.24), position=(0.0, 1.98, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(46, 16, 101), scale=(0.98, 0.92, 0.86), position=(0.0, 0.78, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(30, 27, 75), scale=(0.82, 0.78, 0.82), position=(0.0, 3.04, 0.06))
        core = Entity(parent=root, model="cube", color=color.rgb32(224, 242, 254), scale=(0.50, 0.64, 0.50), position=(0.0, 2.02, 0.62), rotation_y=45.0, unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(56, 224, 240), scale=(0.44, 0.14, 0.08), position=(0.0, 3.06, 0.48), unlit=True)
        orbit_root = Entity(parent=root, position=(0.0, 2.15, 0.0))
        for idx in range(6):
            ang = idx * (math.tau / 6.0)
            sh_c = color.rgb32(56, 224, 240) if idx % 2 == 0 else color.rgb32(232, 121, 249)
            Entity(parent=orbit_root, model="cube", color=sh_c, scale=(0.24, 0.88, 0.24), position=(math.cos(ang) * 1.72, 0.16 * (1 if idx % 2 == 0 else -1), math.sin(ang) * 1.72), rotation_y=45.0, unlit=True)
        halo = Entity(parent=root, model="cube", color=color.rgba32(192, 132, 252, 175), scale=(1.88, 0.14, 1.88), position=(0.0, 3.36, 0.0), unlit=True, double_sided=True)
        apply_additive_blend(halo)
        crown, aura, mring = _attach_mythic_crest(root, sx, sy, sz, ring_rgb=(192, 132, 252))
        anim_parts = {"style": "boss_hover", "orbit_root": orbit_root, "core": core, "halo": halo, "mythic_ring": mring}
        return (body, base_col, crown, aura, hp_bar, anim_parts)

    return None


def build_monster_model(
    parent: Any,
    mob: Any,
    init_pos: tuple[float, float, float] = (0.0, 0.0, 0.0),
    *,
    existing_root: Any = None,
) -> Any:
    """40종 몬스터·중간보스·레어보스·메인보스의 고유 다관절 3D 실루엣을 생성한다."""
    from ursina import Entity, color

    raw_enemy_id = getattr(mob, "enemy_id", "slime") if mob is not None else "slime"
    enemy_id = raw_enemy_id if isinstance(raw_enemy_id, str) else ""
    edef = ENEMIES.get(enemy_id) if enemy_id else None
    if edef is not None:
        sx, sy, sz = edef.size
        body_hex = edef.body_color
        is_boss = bool(edef.is_boss)
        tier = str(getattr(edef, "tier", "regular"))
    else:
        sx, sy, sz = (0.85, 1.2, 0.85)
        body_hex = "#94A3B8"
        is_boss = False
        tier = "regular"

    is_raider = bool(getattr(mob, "is_raider", False)) if mob is not None else False
    base_rgb = _hex_to_rgb255(body_hex)
    base_col = color.rgb32(*base_rgb)
    eye_col = color.rgb32(250, 204, 21) if is_boss else (color.rgb32(244, 63, 94) if is_raider else color.rgb32(15, 23, 42))

    safe_init_pos = _safe_pos3(init_pos, (0.0, 0.0, 0.0))
    if existing_root is not None:
        root = existing_root
        root.position = safe_init_pos
    else:
        root = Entity(parent=parent, position=safe_init_pos)
    anim_parts: dict[str, Any] = {"style": "generic"}
    body: Any = None
    crown: Any = None
    aura: Any = None
    hp_bar: tuple[Any, Any] | None = None

    if enemy_id == "slime":
        # 6개 바디 파트: 반투명 젤 외피 + 부유 핵 + 상단 광택 + 바닥 테두리 + 눈 2개
        base_col = color.rgba32(base_rgb[0], base_rgb[1], base_rgb[2], 205)
        body = Entity(
            parent=root,
            model="cube",
            color=base_col,
            scale=(0.86, 0.68, 0.86),
            position=(0.0, 0.34, 0.0),
        )
        apply_alpha_transparency(body)
        nucleus = Entity(
            parent=root,
            model="cube",
            color=color.rgb32(21, 128, 61),
            scale=(0.38, 0.30, 0.38),
            position=(0.0, 0.32, 0.0),
        )
        gloss = Entity(
            parent=root,
            model="cube",
            color=color.rgba32(187, 247, 208, 195),
            scale=(0.56, 0.08, 0.56),
            position=(0.0, 0.66, 0.0),
            unlit=True,
        )
        apply_alpha_transparency(gloss)
        Entity(
            parent=root,
            model="cube",
            color=color.rgb32(34, 197, 94),
            scale=(0.96, 0.14, 0.96),
            position=(0.0, 0.07, 0.0),
        )
        Entity(parent=root, model="cube", color=eye_col, scale=(0.13, 0.13, 0.06), position=(-0.18, 0.42, 0.44))
        Entity(parent=root, model="cube", color=eye_col, scale=(0.13, 0.13, 0.06), position=(0.18, 0.42, 0.44))
        anim_parts = {"style": "slime", "nucleus": nucleus, "gloss": gloss}
        hp_bar = _attach_mob_hp_bar(root, sy)

    elif enemy_id == "goblin":
        # 11개 바디 파트: 구부정한 몸통·머리·뾰족 귀 2·눈 2·다리 2·팔 2·몽둥이
        dark_green = color.rgb32(*_rgb_tinted(base_rgb, 0.68))
        light_green = color.rgb32(*_rgb_tinted(base_rgb, 1.12))
        body = Entity(
            parent=root,
            model="cube",
            color=base_col,
            scale=(0.54, 0.52, 0.38),
            position=(0.0, 0.64, 0.04),
            rotation_x=10.0,
        )
        Entity(parent=root, model="cube", color=light_green, scale=(0.48, 0.42, 0.44), position=(0.0, 1.06, 0.08))
        Entity(parent=root, model="cube", color=dark_green, scale=(0.28, 0.11, 0.08), position=(-0.35, 1.11, 0.06), rotation_z=22.0)
        Entity(parent=root, model="cube", color=dark_green, scale=(0.28, 0.11, 0.08), position=(0.35, 1.11, 0.06), rotation_z=-22.0)
        Entity(parent=root, model="cube", color=eye_col, scale=(0.10, 0.09, 0.05), position=(-0.12, 1.08, 0.31))
        Entity(parent=root, model="cube", color=eye_col, scale=(0.10, 0.09, 0.05), position=(0.12, 1.08, 0.31))
        leg_l = Entity(parent=root, model="cube", color=dark_green, scale=(0.18, 0.40, 0.20), position=(-0.15, 0.20, 0.0))
        leg_r = Entity(parent=root, model="cube", color=dark_green, scale=(0.18, 0.40, 0.20), position=(0.15, 0.20, 0.0))
        arm_l = Entity(parent=root, model="cube", color=light_green, scale=(0.15, 0.42, 0.16), position=(-0.35, 0.68, 0.06))
        arm_r = Entity(parent=root, model="cube", color=light_green, scale=(0.15, 0.42, 0.16), position=(0.35, 0.68, 0.06))
        Entity(parent=arm_r, model="cube", color=color.rgb32(120, 53, 15), scale=(0.12, 0.12, 0.58), position=(0.0, -0.14, 0.32))
        anim_parts = {"style": "biped", "leg_l": leg_l, "leg_r": leg_r, "arm_l": arm_l, "arm_r": arm_r}
        hp_bar = _attach_mob_hp_bar(root, sy)

    elif enemy_id == "wolf":
        # 12개 바디 파트: 사족 몸통·머리·주둥이·귀 2·눈 2·다리 4·꼬리
        slate_dark = color.rgb32(71, 85, 105)
        slate_deep = color.rgb32(51, 65, 85)
        tail_col = color.rgb32(148, 163, 184)
        wolf_eye = color.rgb32(251, 146, 60) if not is_raider else color.rgb32(244, 63, 94)
        body = Entity(parent=root, model="cube", color=base_col, scale=(0.58, 0.44, 0.96), position=(0.0, 0.52, 0.0))
        Entity(parent=root, model="cube", color=base_col, scale=(0.42, 0.36, 0.42), position=(0.0, 0.68, 0.56))
        Entity(parent=root, model="cube", color=slate_dark, scale=(0.24, 0.18, 0.26), position=(0.0, 0.60, 0.82))
        Entity(parent=root, model="cube", color=slate_deep, scale=(0.11, 0.19, 0.09), position=(-0.14, 0.92, 0.52))
        Entity(parent=root, model="cube", color=slate_deep, scale=(0.11, 0.19, 0.09), position=(0.14, 0.92, 0.52))
        Entity(parent=root, model="cube", color=wolf_eye, scale=(0.09, 0.08, 0.05), position=(-0.12, 0.72, 0.78), unlit=True)
        Entity(parent=root, model="cube", color=wolf_eye, scale=(0.09, 0.08, 0.05), position=(0.12, 0.72, 0.78), unlit=True)
        leg_fl = Entity(parent=root, model="cube", color=slate_dark, scale=(0.15, 0.38, 0.15), position=(-0.20, 0.19, 0.34))
        leg_fr = Entity(parent=root, model="cube", color=slate_dark, scale=(0.15, 0.38, 0.15), position=(0.20, 0.19, 0.34))
        leg_bl = Entity(parent=root, model="cube", color=slate_dark, scale=(0.15, 0.38, 0.15), position=(-0.20, 0.19, -0.34))
        leg_br = Entity(parent=root, model="cube", color=slate_dark, scale=(0.15, 0.38, 0.15), position=(0.20, 0.19, -0.34))
        tail = Entity(parent=root, model="cube", color=tail_col, scale=(0.13, 0.13, 0.46), position=(0.0, 0.62, -0.62), rotation_x=24.0)
        anim_parts = {"style": "quadruped", "legs_4": (leg_fl, leg_fr, leg_bl, leg_br), "tail": tail}
        hp_bar = _attach_mob_hp_bar(root, sy)

    elif enemy_id == "rock_golem":
        # 13개 바디 파트: 육중한 돌 몸통·어깨 2·머리·가슴 균열·눈 2·무거운 팔 2·기둥 다리 2·이끼·등 능선
        stone_mid = color.rgb32(100, 116, 139)
        stone_dark = color.rgb32(71, 85, 105)
        stone_arm = color.rgb32(120, 130, 148)
        body = Entity(parent=root, model="cube", color=base_col, scale=(1.05, 0.86, 0.78), position=(0.0, 1.12, 0.0))
        Entity(parent=root, model="cube", color=stone_mid, scale=(0.44, 0.42, 0.64), position=(-0.68, 1.44, 0.0))
        Entity(parent=root, model="cube", color=stone_mid, scale=(0.44, 0.42, 0.64), position=(0.68, 1.44, 0.0))
        Entity(parent=root, model="cube", color=stone_mid, scale=(0.54, 0.40, 0.52), position=(0.0, 1.66, 0.10))
        fissure = Entity(parent=root, model="cube", color=color.rgb32(245, 158, 11), scale=(0.26, 0.32, 0.08), position=(0.0, 1.14, 0.40), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(250, 204, 21), scale=(0.13, 0.10, 0.06), position=(-0.14, 1.68, 0.37), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(250, 204, 21), scale=(0.13, 0.10, 0.06), position=(0.14, 1.68, 0.37), unlit=True)
        arm_l = Entity(parent=root, model="cube", color=stone_arm, scale=(0.34, 0.92, 0.36), position=(-0.72, 0.82, 0.08))
        arm_r = Entity(parent=root, model="cube", color=stone_arm, scale=(0.34, 0.92, 0.36), position=(0.72, 0.82, 0.08))
        leg_l = Entity(parent=root, model="cube", color=stone_dark, scale=(0.38, 0.58, 0.42), position=(-0.30, 0.29, 0.0))
        leg_r = Entity(parent=root, model="cube", color=stone_dark, scale=(0.38, 0.58, 0.42), position=(0.30, 0.29, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(77, 124, 15), scale=(0.34, 0.10, 0.40), position=(-0.68, 1.68, 0.0))
        Entity(parent=root, model="cube", color=stone_dark, scale=(0.42, 0.38, 0.30), position=(0.0, 1.54, -0.36))
        anim_parts = {"style": "heavy", "leg_l": leg_l, "leg_r": leg_r, "arm_l": arm_l, "arm_r": arm_r, "core": fissure}
        hp_bar = _attach_mob_hp_bar(root, sy)

    elif enemy_id == "crystal_wisp":
        # 9개 바디 파트: 부유 다이아몬드 코어 + 내부 핵 + 가산 광휘 + 공전 피벗 + 공전 수정 파편 3 + 눈 2
        body = Entity(
            parent=root,
            model="cube",
            color=base_col,
            scale=(0.48, 0.68, 0.48),
            position=(0.0, 0.84, 0.0),
            rotation_y=45.0,
            unlit=True,
        )
        Entity(parent=root, model="cube", color=color.rgb32(224, 242, 254), scale=(0.24, 0.38, 0.24), position=(0.0, 0.84, 0.0), unlit=True)
        halo = Entity(
            parent=root,
            model="cube",
            color=color.rgba32(56, 224, 240, 76),
            scale=(0.74, 0.74, 0.74),
            position=(0.0, 0.84, 0.0),
            unlit=True,
            double_sided=True,
        )
        apply_additive_blend(halo)
        orbit_root = Entity(parent=root, position=(0.0, 0.84, 0.0))
        shards: list[Any] = []
        for idx in range(3):
            ang = idx * (math.tau / 3.0)
            sh = Entity(
                parent=orbit_root,
                model="cube",
                color=color.rgb32(167, 139, 250),
                scale=(0.14, 0.32, 0.14),
                position=(math.cos(ang) * 0.56, 0.06 * (idx - 1), math.sin(ang) * 0.56),
                rotation_y=45.0,
                unlit=True,
            )
            shards.append(sh)
        Entity(parent=root, model="cube", color=color.rgb32(248, 250, 252), scale=(0.11, 0.11, 0.06), position=(-0.14, 0.90, 0.28), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(248, 250, 252), scale=(0.11, 0.11, 0.06), position=(0.14, 0.90, 0.28), unlit=True)
        anim_parts = {"style": "wisp", "orbit_root": orbit_root, "shards": tuple(shards), "halo": halo}
        hp_bar = _attach_mob_hp_bar(root, sy)

    elif enemy_id == "forest_guardian":
        # 17개 파트: 고대 나무 정령 보스 (줄기·뿌리 다리 2·수관 3·가면 머리·에메랄드 룬·가지 팔 2·이끼 주먹 2·눈 2·왕관·P2 오라 + 이끼 수염)
        bark_dark = color.rgb32(69, 26, 3)
        bark_mid = color.rgb32(92, 51, 23)
        canopy_deep = color.rgb32(21, 128, 61)
        canopy_bright = color.rgb32(34, 197, 94)
        body = Entity(parent=root, model="cube", color=base_col, scale=(1.50, 1.65, 1.28), position=(0.0, 1.68, 0.0))
        root_l = Entity(parent=root, model="cube", color=bark_dark, scale=(0.62, 0.96, 0.74), position=(-0.52, 0.48, 0.0))
        root_r = Entity(parent=root, model="cube", color=bark_dark, scale=(0.62, 0.96, 0.74), position=(0.52, 0.48, 0.0))
        Entity(parent=root, model="cube", color=canopy_deep, scale=(1.12, 0.72, 1.04), position=(-1.05, 2.48, 0.0))
        Entity(parent=root, model="cube", color=canopy_deep, scale=(1.12, 0.72, 1.04), position=(1.05, 2.48, 0.0))
        Entity(parent=root, model="cube", color=canopy_bright, scale=(1.85, 0.66, 1.62), position=(0.0, 2.94, 0.0))
        Entity(parent=root, model="cube", color=bark_dark, scale=(0.92, 0.74, 0.88), position=(0.0, 2.44, 0.26))
        rune_core = Entity(parent=root, model="cube", color=color.rgb32(74, 222, 128), scale=(0.42, 0.54, 0.14), position=(0.0, 1.72, 0.66), unlit=True)
        arm_l = Entity(parent=root, model="cube", color=bark_mid, scale=(0.48, 1.56, 0.50), position=(-1.18, 1.58, 0.16))
        Entity(parent=arm_l, model="cube", color=canopy_deep, scale=(0.60, 0.44, 0.60), position=(0.0, -0.78, 0.08))
        arm_r = Entity(parent=root, model="cube", color=bark_mid, scale=(0.48, 1.56, 0.50), position=(1.18, 1.58, 0.16))
        Entity(parent=arm_r, model="cube", color=canopy_deep, scale=(0.60, 0.44, 0.60), position=(0.0, -0.78, 0.08))
        Entity(parent=root, model="cube", color=eye_col, scale=(0.18, 0.16, 0.08), position=(-0.24, 2.52, 0.72), unlit=True)
        Entity(parent=root, model="cube", color=eye_col, scale=(0.18, 0.16, 0.08), position=(0.24, 2.52, 0.72), unlit=True)
        Entity(parent=root, model="cube", color=canopy_bright, scale=(0.70, 0.34, 0.20), position=(0.0, 2.02, 0.66))
        crown = Entity(parent=root, model="cube", color=color.rgb32(250, 204, 21), scale=(1.40, 0.28, 1.40), position=(0.0, 3.38, 0.0), unlit=True)
        aura = Entity(
            parent=root,
            model="cube",
            color=color.rgba32(244, 63, 94, 72),
            scale=(2.60, 3.45, 2.60),
            position=(0.0, 1.72, 0.0),
            unlit=True,
            enabled=False,
        )
        apply_alpha_transparency(aura)
        anim_parts = {"style": "boss_heavy", "leg_l": root_l, "leg_r": root_r, "arm_l": arm_l, "arm_r": arm_r, "core": rune_core}

    elif enemy_id == "mountain_golem_boss":
        # 19개 파트: 설산 화강암 거신 보스
        granite_dark = color.rgb32(51, 65, 85)
        granite_light = color.rgb32(100, 116, 139)
        horn_col = color.rgb32(203, 213, 225)
        fist_col = color.rgb32(30, 41, 59)
        snow_col = color.rgb32(226, 232, 240)
        body = Entity(parent=root, model="cube", color=base_col, scale=(1.92, 1.75, 1.48), position=(0.0, 1.88, 0.0))
        leg_l = Entity(parent=root, model="cube", color=granite_dark, scale=(0.76, 1.12, 0.86), position=(-0.64, 0.56, 0.0))
        leg_r = Entity(parent=root, model="cube", color=granite_dark, scale=(0.76, 1.12, 0.86), position=(0.64, 0.56, 0.0))
        Entity(parent=root, model="cube", color=granite_light, scale=(0.96, 0.76, 1.18), position=(-1.24, 2.62, 0.0))
        Entity(parent=root, model="cube", color=granite_light, scale=(0.96, 0.76, 1.18), position=(1.24, 2.62, 0.0))
        Entity(parent=root, model="cube", color=horn_col, scale=(0.26, 0.74, 0.26), position=(-0.54, 3.22, 0.12), rotation_z=22.0)
        Entity(parent=root, model="cube", color=horn_col, scale=(0.26, 0.74, 0.26), position=(0.54, 3.22, 0.12), rotation_z=-22.0)
        Entity(parent=root, model="cube", color=granite_dark, scale=(0.96, 0.72, 0.94), position=(0.0, 2.86, 0.18))
        forge_core = Entity(parent=root, model="cube", color=color.rgb32(249, 115, 22), scale=(0.58, 0.52, 0.18), position=(0.0, 1.92, 0.76), unlit=True)
        arm_l = Entity(parent=root, model="cube", color=base_col, scale=(0.62, 1.78, 0.64), position=(-1.42, 1.66, 0.14))
        Entity(parent=arm_l, model="cube", color=fist_col, scale=(0.82, 0.62, 0.82), position=(0.0, -0.86, 0.10))
        arm_r = Entity(parent=root, model="cube", color=base_col, scale=(0.62, 1.78, 0.64), position=(1.42, 1.66, 0.14))
        Entity(parent=arm_r, model="cube", color=fist_col, scale=(0.82, 0.62, 0.82), position=(0.0, -0.86, 0.10))
        Entity(parent=root, model="cube", color=snow_col, scale=(0.84, 0.18, 0.96), position=(-1.24, 3.04, 0.0))
        Entity(parent=root, model="cube", color=snow_col, scale=(0.84, 0.18, 0.96), position=(1.24, 3.04, 0.0))
        Entity(parent=root, model="cube", color=eye_col, scale=(0.20, 0.14, 0.08), position=(-0.26, 2.90, 0.66), unlit=True)
        Entity(parent=root, model="cube", color=eye_col, scale=(0.20, 0.14, 0.08), position=(0.26, 2.90, 0.66), unlit=True)
        crown = Entity(parent=root, model="cube", color=color.rgb32(250, 204, 21), scale=(1.68, 0.30, 1.68), position=(0.0, 3.76, 0.0), unlit=True)
        aura = Entity(
            parent=root,
            model="cube",
            color=color.rgba32(244, 63, 94, 72),
            scale=(3.05, 3.88, 3.05),
            position=(0.0, 1.94, 0.0),
            unlit=True,
            enabled=False,
        )
        apply_alpha_transparency(aura)
        anim_parts = {"style": "boss_heavy", "leg_l": leg_l, "leg_r": leg_r, "arm_l": arm_l, "arm_r": arm_r, "core": forge_core}

    elif enemy_id == "crystal_lord":
        # 16개 파트: 부유 수정 군주 보스
        robe_dark = color.rgb32(76, 29, 149)
        mantle_col = color.rgb32(109, 40, 217)
        mask_col = color.rgb32(59, 7, 100)
        cyan_col = color.rgb32(56, 224, 240)
        lilac_col = color.rgb32(192, 132, 252)
        body = Entity(parent=root, model="cube", color=base_col, scale=(1.38, 1.88, 1.18), position=(0.0, 1.92, 0.0))
        Entity(parent=root, model="cube", color=robe_dark, scale=(0.94, 0.86, 0.84), position=(0.0, 0.74, 0.0))
        Entity(parent=root, model="cube", color=mantle_col, scale=(0.88, 0.56, 0.96), position=(-1.02, 2.52, -0.06), rotation_z=18.0)
        Entity(parent=root, model="cube", color=mantle_col, scale=(0.88, 0.56, 0.96), position=(1.02, 2.52, -0.06), rotation_z=-18.0)
        Entity(parent=root, model="cube", color=mask_col, scale=(0.76, 0.72, 0.74), position=(0.0, 2.92, 0.08))
        prism_core = Entity(parent=root, model="cube", color=cyan_col, scale=(0.42, 0.58, 0.42), position=(0.0, 1.96, 0.58), rotation_y=45.0, unlit=True)
        Entity(parent=root, model="cube", color=cyan_col, scale=(0.18, 0.14, 0.08), position=(-0.20, 2.96, 0.46), unlit=True)
        Entity(parent=root, model="cube", color=cyan_col, scale=(0.18, 0.14, 0.08), position=(0.20, 2.96, 0.46), unlit=True)
        orbit_root = Entity(parent=root, position=(0.0, 2.15, 0.0))
        for idx in range(4):
            ang = idx * (math.tau * 0.25)
            sh_col = cyan_col if idx % 2 == 0 else lilac_col
            Entity(
                parent=orbit_root,
                model="cube",
                color=sh_col,
                scale=(0.24, 0.78, 0.24),
                position=(math.cos(ang) * 1.48, 0.12 * (1 if idx % 2 == 0 else -1), math.sin(ang) * 1.48),
                rotation_y=45.0,
                unlit=True,
            )
        halo = Entity(
            parent=root,
            model="cube",
            color=color.rgba32(168, 85, 247, 170),
            scale=(1.55, 0.14, 1.55),
            position=(0.0, 3.24, -0.10),
            unlit=True,
            double_sided=True,
        )
        apply_additive_blend(halo)
        crown = Entity(parent=root, model="cube", color=color.rgb32(250, 204, 21), scale=(1.52, 0.28, 1.52), position=(0.0, 3.66, 0.0), unlit=True)
        aura = Entity(
            parent=root,
            model="cube",
            color=color.rgba32(244, 63, 94, 72),
            scale=(2.84, 3.78, 2.84),
            position=(0.0, 1.88, 0.0),
            unlit=True,
            enabled=False,
        )
        apply_alpha_transparency(aura)
        anim_parts = {"style": "boss_hover", "orbit_root": orbit_root, "core": prism_core, "halo": halo}

    else:
        ext = _build_extended_monster_parts(
            root,
            enemy_id,
            tier,
            base_rgb,
            base_col,
            eye_col,
            is_raider,
            sx,
            sy,
            sz,
        )
        if ext is not None:
            body, base_col, crown, aura, hp_bar, anim_parts = ext
        else:
            # 미등록 enemy_id 폴백: 6파트 기본 복셀 모델
            body = Entity(parent=root, model="cube", color=base_col, scale=(sx, sy * 0.65, sz), position=(0.0, sy * 0.55, 0.0))
            Entity(parent=root, model="cube", color=base_col, scale=(sx * 0.72, sy * 0.35, sz * 0.72), position=(0.0, sy * 0.92, 0.0))
            leg_l = Entity(parent=root, model="cube", color=color.rgb32(*_rgb_tinted(base_rgb, 0.7)), scale=(sx * 0.3, sy * 0.35, sz * 0.3), position=(-sx * 0.22, sy * 0.18, 0.0))
            leg_r = Entity(parent=root, model="cube", color=color.rgb32(*_rgb_tinted(base_rgb, 0.7)), scale=(sx * 0.3, sy * 0.35, sz * 0.3), position=(sx * 0.22, sy * 0.18, 0.0))
            Entity(parent=root, model="cube", color=eye_col, scale=(0.12, 0.12, 0.06), position=(-sx * 0.2, sy * 0.92, sz * 0.38))
            Entity(parent=root, model="cube", color=eye_col, scale=(0.12, 0.12, 0.06), position=(sx * 0.2, sy * 0.92, sz * 0.38))
            anim_parts = {"style": "biped", "leg_l": leg_l, "leg_r": leg_r}
            if is_boss:
                crown = Entity(parent=root, model="cube", color=color.rgb32(250, 204, 21), scale=(sx * 0.65, 0.26, sz * 0.65), position=(0.0, sy + 0.16, 0.0), unlit=True)
                aura = Entity(
                    parent=root,
                    model="cube",
                    color=color.rgba32(244, 63, 94, 72),
                    scale=(sx * 1.18, sy * 1.08, sz * 1.18),
                    position=(0.0, sy * 0.54, 0.0),
                    unlit=True,
                    enabled=False,
                )
                apply_alpha_transparency(aura)
            else:
                hp_bar = _attach_mob_hp_bar(root, sy)

    tex_kind = _monster_texture_kind(enemy_id, tier)
    tex_seed = sum((i + 1) * ord(ch) for i, ch in enumerate(enemy_id or "regular")) & 0xFFFF
    accent_rgb = (250, 204, 21) if is_boss else _rgb_tinted(base_rgb, 1.22)
    char_tex = load_character_texture_128(
        tex_kind,
        (base_rgb, _rgb_tinted(base_rgb, 0.72), accent_rgb),
        seed=tex_seed,
    )
    if char_tex is not None:
        _apply_texture_safe(body, char_tex)
        for key in ("leg_l", "leg_r", "arm_l", "arm_r", "tail"):
            _apply_texture_safe(anim_parts.get(key), char_tex)
        legs_4 = anim_parts.get("legs_4")
        if isinstance(legs_4, tuple):
            for leg_ent in legs_4:
                _apply_texture_safe(leg_ent, char_tex)

    root._body = body  # type: ignore[attr-defined]
    root._base_color = base_col  # type: ignore[attr-defined]
    root._base_rgb = base_rgb  # type: ignore[attr-defined]
    root._is_boss = is_boss  # type: ignore[attr-defined]
    root._tier = tier  # type: ignore[attr-defined]
    root._enemy_id = enemy_id  # type: ignore[attr-defined]
    root._hp_bar = hp_bar  # type: ignore[attr-defined]
    root._crown = crown  # type: ignore[attr-defined]
    root._p2_aura = aura  # type: ignore[attr-defined]
    root._anim_parts = anim_parts  # type: ignore[attr-defined]
    root._char_tex = char_tex  # type: ignore[attr-defined]
    root._char_tex_kind = tex_kind  # type: ignore[attr-defined]
    return root


def build_vehicle_model(parent: Any, kind: str) -> Any:
    """광산 수레(바퀴·레일·범퍼)와 나룻배(선체·벤치·움직이는 노) 다관절 모델을 생성한다."""
    from ursina import Entity, color

    root = Entity(parent=parent)
    vkind = kind if isinstance(kind, str) else "rowboat"
    if vkind == "minecart":
        hull_col = color.rgb32(71, 85, 105)
        inner_col = color.rgb32(30, 41, 59)
        rail_col = color.rgb32(148, 163, 184)
        bumper_col = color.rgb32(51, 65, 85)
        wheel_col = color.rgb32(15, 23, 42)

        Entity(parent=root, model="cube", color=hull_col, scale=(0.96, 0.54, 1.28), position=(0.0, 0.42, 0.0))
        Entity(parent=root, model="cube", color=inner_col, scale=(0.76, 0.34, 1.04), position=(0.0, 0.56, 0.0))
        Entity(parent=root, model="cube", color=rail_col, scale=(0.10, 0.10, 1.32), position=(-0.46, 0.70, 0.0))
        Entity(parent=root, model="cube", color=rail_col, scale=(0.10, 0.10, 1.32), position=(0.46, 0.70, 0.0))
        Entity(parent=root, model="cube", color=bumper_col, scale=(1.02, 0.12, 0.12), position=(0.0, 0.34, 0.66))
        Entity(parent=root, model="cube", color=bumper_col, scale=(1.02, 0.12, 0.12), position=(0.0, 0.34, -0.66))
        w_fl = Entity(parent=root, model="cube", color=wheel_col, scale=(0.12, 0.30, 0.30), position=(-0.48, 0.16, 0.38))
        w_fr = Entity(parent=root, model="cube", color=wheel_col, scale=(0.12, 0.30, 0.30), position=(0.48, 0.16, 0.38))
        w_bl = Entity(parent=root, model="cube", color=wheel_col, scale=(0.12, 0.30, 0.30), position=(-0.48, 0.16, -0.38))
        w_br = Entity(parent=root, model="cube", color=wheel_col, scale=(0.12, 0.30, 0.30), position=(0.48, 0.16, -0.38))
        root._anim_parts = {"kind": "minecart", "wheels": (w_fl, w_fr, w_bl, w_br)}  # type: ignore[attr-defined]
    else:
        hull_col = color.rgb32(146, 64, 14)
        prow_col = color.rgb32(120, 53, 15)
        trim_col = color.rgb32(180, 123, 68)
        keel_col = color.rgb32(109, 68, 36)
        oar_col = color.rgb32(217, 119, 6)

        Entity(parent=root, model="cube", color=hull_col, scale=(1.12, 0.34, 1.86), position=(0.0, 0.20, 0.0))
        Entity(parent=root, model="cube", color=prow_col, scale=(0.76, 0.30, 0.36), position=(0.0, 0.24, 1.02))
        Entity(parent=root, model="cube", color=prow_col, scale=(0.76, 0.30, 0.36), position=(0.0, 0.24, -1.02))
        Entity(parent=root, model="cube", color=trim_col, scale=(0.12, 0.14, 1.92), position=(-0.54, 0.38, 0.0))
        Entity(parent=root, model="cube", color=trim_col, scale=(0.12, 0.14, 1.92), position=(0.54, 0.38, 0.0))
        Entity(parent=root, model="cube", color=trim_col, scale=(0.96, 0.12, 0.34), position=(0.0, 0.36, 0.0))
        Entity(parent=root, model="cube", color=keel_col, scale=(0.86, 0.08, 1.44), position=(0.0, 0.10, 0.0))
        oar_l = Entity(parent=root, position=(-0.58, 0.40, 0.12))
        Entity(parent=oar_l, model="cube", color=oar_col, scale=(0.88, 0.07, 0.14), position=(-0.40, -0.08, 0.0), rotation_z=12.0)
        oar_r = Entity(parent=root, position=(0.58, 0.40, 0.12))
        Entity(parent=oar_r, model="cube", color=oar_col, scale=(0.88, 0.07, 0.14), position=(0.40, -0.08, 0.0), rotation_z=-12.0)
        root._anim_parts = {"kind": "rowboat", "oar_l": oar_l, "oar_r": oar_r}  # type: ignore[attr-defined]
    return root


def build_projectile_model(parent: Any, kind: str, color_hex: str = "#FDE047") -> Any:
    """화살·바위·마법 구체/볼트 투사체 다파트 모델을 생성한다(+Z가 전방)."""
    from ursina import Entity, color

    root = Entity(parent=parent)
    rgb = _hex_to_rgb255(color_hex)
    pkind = kind if isinstance(kind, str) else "bolt"

    if pkind == "arrow":
        Entity(parent=root, model="cube", color=color.rgb32(176, 125, 79), scale=(0.07, 0.07, 0.72), position=(0.0, 0.0, 0.0), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(226, 232, 240), scale=(0.13, 0.11, 0.20), position=(0.0, 0.0, 0.40), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(248, 250, 252), scale=(0.20, 0.04, 0.18), position=(0.0, 0.0, -0.32), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(248, 250, 252), scale=(0.04, 0.20, 0.18), position=(0.0, 0.0, -0.32), unlit=True)
    elif pkind == "boulder":
        Entity(parent=root, model="cube", color=color.rgb32(100, 116, 139), scale=(0.48, 0.44, 0.46), position=(0.0, 0.0, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(148, 163, 184), scale=(0.34, 0.32, 0.36), position=(0.14, 0.10, -0.08))
        Entity(parent=root, model="cube", color=color.rgb32(71, 85, 105), scale=(0.30, 0.28, 0.32), position=(-0.14, -0.08, 0.10))
    else:
        Entity(parent=root, model="cube", color=color.rgb32(*rgb), scale=(0.24, 0.24, 0.36), position=(0.0, 0.0, 0.0), unlit=True)
        halo = Entity(
            parent=root,
            model="cube",
            color=color.rgba32(rgb[0], rgb[1], rgb[2], 115),
            scale=(0.42, 0.42, 0.42),
            position=(0.0, 0.0, 0.0),
            unlit=True,
            double_sided=True,
        )
        apply_additive_blend(halo)
        Entity(parent=root, model="cube", color=color.rgb32(248, 250, 252), scale=(0.16, 0.34, 0.16), position=(0.0, 0.0, -0.04), rotation_z=45.0, unlit=True)

    root._proj_kind = pkind  # type: ignore[attr-defined]
    return root


def build_drop_model(parent: Any, item_color_hex: str, shadow_tex: Any | None) -> Any:
    """단위 스케일 드랍 컨테이너(회전 아이템 큐브 + 소유된 접지 그림자 자식)를 생성한다."""
    from ursina import Entity, color

    rgb = _hex_to_rgb255(item_color_hex)
    root = Entity(parent=parent, scale=(1.0, 1.0, 1.0))
    visual = Entity(
        parent=root,
        model="cube",
        color=color.rgb32(*rgb),
        scale=(0.30, 0.30, 0.30),
        position=(0.0, 0.0, 0.0),
        unlit=True,
    )
    shadow = build_contact_shadow_entity(
        root,
        shadow_tex,
        radius=0.26,
        alpha=145,
        name="drop_contact_shadow",
    )
    root._visual = visual  # type: ignore[attr-defined]
    root._shadow = shadow  # type: ignore[attr-defined]
    return root


_VALID_NPC_ROLES = frozenset({"shopkeeper", "innkeeper", "portal_keeper", "guard", "villager"})
_VILLAGER_TUNIC_PALETTE: tuple[tuple[int, int, int], ...] = (
    (2, 132, 199),
    (217, 119, 6),
    (101, 163, 13),
)


def _resolve_npc_label(npc: Any, role: str) -> str:
    """NPC 이름표 텍스트를 i18n 테이블에서 안전하게 조회한다."""
    if npc is not None:
        raw_key = getattr(npc, "name_key", None)
        if isinstance(raw_key, str):
            stripped = raw_key.strip()
            table = load_i18n("ko")
            if stripped and stripped in table:
                if raw_key == stripped:
                    return tr(npc.name_key)
                return table[stripped]
    if role == "shopkeeper":
        return tr("label.npc_shopkeeper")
    if role == "innkeeper":
        return tr("label.npc_innkeeper")
    if role == "portal_keeper":
        return tr("label.npc_portal_keeper")
    if role == "guard":
        return tr("label.npc_guard")
    return tr("label.npc_villager")


def _npc_nameplate_rgb(canonical_role: str) -> tuple[int, int, int]:
    if canonical_role == "shopkeeper":
        return (254, 240, 138)
    if canonical_role == "innkeeper":
        return (253, 230, 138)
    if canonical_role == "portal_keeper":
        return (165, 243, 252)
    if canonical_role == "guard":
        return (186, 230, 253)
    return (220, 252, 231)


def _attach_npc_nameplate(root: Any, npc: Any, canonical_role: str) -> Any | None:
    """NPC용 거리 게이팅 3D 빌보드 이름표를 부착한다(GLB/절차적 공용)."""
    from ursina import color

    try:
        from ursina import Text
    except Exception:  # noqa: BLE001
        Text = None
    if Text is None:
        return None
    label_text = _resolve_npc_label(npc, canonical_role)
    nr, ng, nb = _npc_nameplate_rgb(canonical_role)
    try:
        return Text(
            text=label_text,
            parent=root,
            position=(0.0, 2.38, 0.0),
            scale=7.0,
            origin=(0, 0),
            color=color.rgb32(nr, ng, nb),
            billboard=True,
            unlit=True,
            enabled=False,
        )
    except Exception:  # noqa: BLE001
        return None


def build_npc_model(
    parent: Any,
    npc: Any,
    *,
    init_pos: tuple[float, float, float] = (0.0, 0.0, 0.0),
    existing_root: Any = None,
) -> Any:
    """거점 우호 NPC 5종(상인·여관 주인·포탈 관리인·경비병·마을 주민)의 복셀 모델을 생성한다.

    Spec: PROJECT.md §3 F10, §5.4
    """
    from ursina import Entity, color

    safe_pos = _safe_pos3(init_pos, (0.0, 0.0, 0.0))
    raw_role = getattr(npc, "role", "villager") if npc is not None else "villager"
    norm_role = raw_role.strip().lower() if isinstance(raw_role, str) else "villager"
    canonical_role = norm_role if norm_role in _VALID_NPC_ROLES else "villager"

    raw_nid = getattr(npc, "npc_id", "") if npc is not None else ""
    npc_id = raw_nid if isinstance(raw_nid, str) else ""

    raw_yaw = getattr(npc, "yaw", 0.0) if npc is not None else 0.0
    base_yaw = _safe_float(raw_yaw, 0.0, -1e6, 1e6)
    if abs(base_yaw) > 360.0:
        base_yaw = math.fmod(base_yaw, 360.0)

    if existing_root is not None:
        root = existing_root
        root.position = safe_pos
        root.rotation_y = base_yaw
    else:
        root = Entity(
            parent=parent,
            name=f"npc_{npc_id}" if npc_id else f"npc_{canonical_role}",
            position=safe_pos,
            scale=(1.0, 1.0, 1.0),
            rotation_y=base_yaw,
        )

    skin_col = color.rgb32(253, 230, 138)
    eye_col = color.rgb32(15, 23, 42)
    boot_col = color.rgb32(68, 44, 28)

    variant_idx = 0
    if canonical_role == "shopkeeper":
        leg_rgb = (51, 65, 85)
        torso_rgb = (5, 150, 105)
        sleeve_rgb = (4, 120, 87)
        accent_rgb = (250, 204, 21)
        torso_base_scale = (0.54, 0.60, 0.34)
        emblem_base_y = 2.10
        emblem_spin = 90.0
    elif canonical_role == "innkeeper":
        leg_rgb = (87, 53, 35)
        torso_rgb = (159, 18, 57)
        sleeve_rgb = (136, 19, 55)
        accent_rgb = (251, 191, 36)
        torso_base_scale = (0.54, 0.60, 0.34)
        emblem_base_y = 2.08
        emblem_spin = 45.0
    elif canonical_role == "portal_keeper":
        leg_rgb = (49, 46, 129)
        torso_rgb = (67, 56, 202)
        sleeve_rgb = (55, 48, 163)
        accent_rgb = (56, 224, 240)
        torso_base_scale = (0.56, 0.68, 0.36)
        emblem_base_y = 2.14
        emblem_spin = 120.0
    elif canonical_role == "guard":
        leg_rgb = (71, 85, 105)
        torso_rgb = (100, 116, 139)
        sleeve_rgb = (148, 163, 184)
        accent_rgb = (56, 189, 248)
        torso_base_scale = (0.58, 0.64, 0.36)
        emblem_base_y = 2.12
        emblem_spin = 35.0
    else:
        variant_idx = sum(ord(ch) for ch in npc_id) % len(_VILLAGER_TUNIC_PALETTE)
        leg_rgb = (71, 85, 105)
        torso_rgb = _VILLAGER_TUNIC_PALETTE[variant_idx]
        sleeve_rgb = _rgb_tinted(torso_rgb, 0.86)
        accent_rgb = (217, 179, 104)
        torso_base_scale = (0.52, 0.58, 0.32)
        emblem_base_y = 2.04
        emblem_spin = 40.0

    leg_col = color.rgb32(*leg_rgb)
    torso_col = color.rgb32(*torso_rgb)
    sleeve_col = color.rgb32(*sleeve_rgb)
    npc_tex_kind = f"npc_{canonical_role}"
    seed_key = f"{canonical_role}:{variant_idx}"
    npc_tex_seed = sum((i + 1) * ord(ch) for i, ch in enumerate(seed_key)) & 0xFFFF
    npc_tex = load_character_texture_128(npc_tex_kind, (torso_rgb, sleeve_rgb, accent_rgb), seed=npc_tex_seed)

    # 하체 (발 원점 y=0.0, 친근한 1.65m 복셀 체형)
    Entity(parent=root, model="cube", color=leg_col, scale=(0.20, 0.54, 0.20), position=(-0.13, 0.27, 0.0))
    Entity(parent=root, model="cube", color=leg_col, scale=(0.20, 0.54, 0.20), position=(0.13, 0.27, 0.0))
    Entity(parent=root, model="cube", color=boot_col, scale=(0.22, 0.14, 0.24), position=(-0.13, 0.07, 0.02))
    Entity(parent=root, model="cube", color=boot_col, scale=(0.22, 0.14, 0.24), position=(0.13, 0.07, 0.02))

    # 상체(호흡 애니메이션 전용 자식)
    torso = Entity(
        parent=root,
        model="cube",
        color=torso_col,
        scale=torso_base_scale,
        position=(0.0, 0.84, 0.0),
    )
    _apply_texture_safe(torso, npc_tex)

    # 좌·우 팔 피벗 (차분한 대기 자세)
    arm_l = Entity(parent=root, position=(-0.37, 1.08, 0.0))
    sleeve_l = Entity(parent=arm_l, model="cube", color=sleeve_col, scale=(0.18, 0.34, 0.20), position=(0.0, -0.17, 0.0))
    _apply_texture_safe(sleeve_l, npc_tex)
    Entity(parent=arm_l, model="cube", color=skin_col, scale=(0.15, 0.22, 0.16), position=(0.0, -0.42, 0.02))

    arm_r = Entity(parent=root, position=(0.37, 1.08, 0.0))
    sleeve_r = Entity(parent=arm_r, model="cube", color=sleeve_col, scale=(0.18, 0.34, 0.20), position=(0.0, -0.17, 0.0))
    _apply_texture_safe(sleeve_r, npc_tex)
    Entity(parent=arm_r, model="cube", color=skin_col, scale=(0.15, 0.22, 0.16), position=(0.0, -0.42, 0.02))

    # 머리 + 따뜻한 피부톤 + 정면(+Z)의 온화한 눈
    head = Entity(
        parent=root,
        model="cube",
        color=skin_col,
        scale=(0.46, 0.46, 0.46),
        position=(0.0, 1.40, 0.0),
    )
    Entity(parent=root, model="cube", color=eye_col, scale=(0.07, 0.07, 0.04), position=(-0.10, 1.41, 0.24))
    Entity(parent=root, model="cube", color=eye_col, scale=(0.07, 0.07, 0.04), position=(0.10, 1.41, 0.24))

    # 역할별 고유 의상·장신구 및 머리 위 부유 역할 엠블럼
    emblem_root = Entity(parent=root, position=(0.0, emblem_base_y, 0.0))

    if canonical_role == "shopkeeper":
        # 황금 허리띠·등짐 배낭·깃털 모자
        Entity(parent=root, model="cube", color=color.rgb32(250, 204, 21), scale=(0.58, 0.11, 0.38), position=(0.0, 0.62, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(250, 204, 21), scale=(0.14, 0.56, 0.05), position=(-0.10, 0.85, 0.18), rotation_z=24.0)
        Entity(parent=root, model="cube", color=color.rgb32(146, 64, 14), scale=(0.44, 0.46, 0.24), position=(0.0, 0.88, -0.26))
        Entity(parent=root, model="cube", color=color.rgb32(180, 83, 9), scale=(0.54, 0.14, 0.54), position=(0.0, 1.64, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(254, 243, 199), scale=(0.08, 0.26, 0.08), position=(0.20, 1.76, -0.04), rotation_z=-18.0)
        # 황금 동전 엠블럼
        Entity(parent=emblem_root, model="cube", color=color.rgb32(250, 204, 21), scale=(0.24, 0.24, 0.08), position=(0.0, 0.0, 0.0), unlit=True)
        Entity(parent=emblem_root, model="cube", color=color.rgb32(254, 249, 195), scale=(0.12, 0.12, 0.10), position=(0.0, 0.0, 0.0), unlit=True)

    elif canonical_role == "innkeeper":
        # 크림색 앞치마·단정한 머리 매듭·오른손의 따뜻한 등불 머그
        Entity(parent=root, model="cube", color=color.rgb32(254, 243, 199), scale=(0.44, 0.54, 0.06), position=(0.0, 0.72, 0.19))
        Entity(parent=root, model="cube", color=color.rgb32(254, 243, 199), scale=(0.56, 0.08, 0.36), position=(0.0, 0.64, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(120, 53, 15), scale=(0.50, 0.16, 0.50), position=(0.0, 1.63, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(120, 53, 15), scale=(0.22, 0.18, 0.20), position=(0.0, 1.56, -0.26))
        Entity(parent=arm_r, model="cube", color=color.rgb32(251, 191, 36), scale=(0.14, 0.18, 0.14), position=(0.0, -0.52, 0.12), unlit=True)
        # 따뜻한 화로/등불 엠블럼 + 가산 글로우 헤일로
        Entity(parent=emblem_root, model="cube", color=color.rgb32(251, 191, 36), scale=(0.20, 0.24, 0.20), position=(0.0, 0.0, 0.0), unlit=True)
        halo = Entity(
            parent=emblem_root,
            model="cube",
            color=color.rgba32(251, 146, 60, 95),
            scale=(0.34, 0.34, 0.34),
            position=(0.0, 0.0, 0.0),
            unlit=True,
            double_sided=True,
        )
        apply_additive_blend(halo)

    elif canonical_role == "portal_keeper":
        # 긴 남보라 로브·청록 룬 테두리·어깨 망토·후드·비전 지팡이
        Entity(parent=root, model="cube", color=color.rgb32(49, 46, 129), scale=(0.58, 0.42, 0.38), position=(0.0, 0.34, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(56, 224, 240), scale=(0.12, 0.72, 0.05), position=(0.0, 0.62, 0.20), unlit=True)
        Entity(parent=root, model="cube", color=color.rgb32(79, 70, 229), scale=(0.76, 0.14, 0.42), position=(0.0, 1.12, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(55, 48, 163), scale=(0.54, 0.20, 0.54), position=(0.0, 1.64, -0.02))
        Entity(parent=root, model="cube", color=color.rgb32(55, 48, 163), scale=(0.52, 0.38, 0.14), position=(0.0, 1.40, -0.22))
        Entity(parent=arm_r, model="cube", color=color.rgb32(49, 46, 129), scale=(0.08, 1.48, 0.08), position=(0.08, -0.18, 0.10))
        Entity(parent=arm_r, model="cube", color=color.rgb32(56, 224, 240), scale=(0.18, 0.22, 0.18), position=(0.08, 0.62, 0.10), rotation_y=45.0, unlit=True)
        # 청록 룬 다이아몬드 + 보라 가산 헤일로
        Entity(parent=emblem_root, model="cube", color=color.rgb32(56, 224, 240), scale=(0.20, 0.30, 0.20), position=(0.0, 0.0, 0.0), rotation_y=45.0, unlit=True)
        halo = Entity(
            parent=emblem_root,
            model="cube",
            color=color.rgba32(168, 85, 247, 105),
            scale=(0.34, 0.34, 0.34),
            position=(0.0, 0.0, 0.0),
            unlit=True,
            double_sided=True,
        )
        apply_additive_blend(halo)

    elif canonical_role == "guard":
        # 하늘빛 성역 타바드·어깨 견갑·깃털 투구·차분히 세운 미늘창
        Entity(parent=root, model="cube", color=color.rgb32(56, 189, 248), scale=(0.36, 0.64, 0.40), position=(0.0, 0.78, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(148, 163, 184), scale=(0.24, 0.20, 0.34), position=(-0.38, 1.12, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(148, 163, 184), scale=(0.24, 0.20, 0.34), position=(0.38, 1.12, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(148, 163, 184), scale=(0.52, 0.22, 0.52), position=(0.0, 1.62, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(56, 189, 248), scale=(0.12, 0.20, 0.36), position=(0.0, 1.78, -0.02))
        Entity(parent=arm_r, model="cube", color=color.rgb32(120, 53, 15), scale=(0.07, 1.78, 0.07), position=(0.08, -0.06, 0.08))
        Entity(parent=arm_r, model="cube", color=color.rgb32(226, 232, 240), scale=(0.12, 0.32, 0.08), position=(0.08, 0.92, 0.08))
        # 성역 방패 엠블럼
        Entity(parent=emblem_root, model="cube", color=color.rgb32(56, 189, 248), scale=(0.22, 0.26, 0.08), position=(0.0, 0.0, 0.0), unlit=True)
        Entity(parent=emblem_root, model="cube", color=color.rgb32(226, 232, 240), scale=(0.10, 0.18, 0.10), position=(0.0, 0.0, 0.0), unlit=True)

    else:
        # 따뜻한 스카프/칼라·밀짚/천 모자
        Entity(parent=root, model="cube", color=color.rgb32(241, 245, 249), scale=(0.56, 0.12, 0.38), position=(0.0, 1.10, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(217, 179, 104), scale=(0.64, 0.07, 0.64), position=(0.0, 1.61, 0.0))
        Entity(parent=root, model="cube", color=color.rgb32(194, 152, 82), scale=(0.44, 0.14, 0.44), position=(0.0, 1.70, 0.0))
        # 은은한 우호 초록 나뭇잎 핍 엠블럼
        Entity(parent=emblem_root, model="cube", color=color.rgb32(74, 222, 128), scale=(0.15, 0.15, 0.15), position=(0.0, 0.0, 0.0), rotation_y=45.0, unlit=True)

    # 거리 게이팅용 3D 빌보드 이름표 (항상 키워드 인자 전용, background=True 금지)
    nameplate = _attach_npc_nameplate(root, npc, canonical_role)

    root._npc_id = npc_id  # type: ignore[attr-defined]
    root._npc_role = canonical_role  # type: ignore[attr-defined]
    root._base_yaw = base_yaw  # type: ignore[attr-defined]
    root._body = torso  # type: ignore[attr-defined]
    root._torso = torso  # type: ignore[attr-defined]
    root._torso_base_scale = torso_base_scale  # type: ignore[attr-defined]
    root._head = head  # type: ignore[attr-defined]
    root._emblem = emblem_root  # type: ignore[attr-defined]
    root._emblem_base_y = emblem_base_y  # type: ignore[attr-defined]
    root._nameplate = nameplate  # type: ignore[attr-defined]
    root._char_tex = npc_tex  # type: ignore[attr-defined]
    root._char_tex_kind = npc_tex_kind  # type: ignore[attr-defined]
    root._anim_parts = {  # type: ignore[attr-defined]
        "style": "npc",
        "role": canonical_role,
        "torso": torso,
        "torso_base_scale": torso_base_scale,
        "head": head,
        "arm_l": arm_l,
        "arm_r": arm_r,
        "emblem": emblem_root,
        "emblem_base_y": emblem_base_y,
        "emblem_spin": emblem_spin,
        "nameplate": nameplate,
    }
    return root
