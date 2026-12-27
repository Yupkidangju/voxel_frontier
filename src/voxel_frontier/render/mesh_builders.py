"""절차적 3D 메시 및 다관절 캐릭터·몬스터·보스·탈것·투사체·접지 그림자 빌더.

Spec: PROJECT.md §3 F13-F14, §5.7
Invariant: 모듈 최상위에서 ursina/panda3d를 import하지 않는다(지연 임포트로 스텁 격리 유지).
"""

from __future__ import annotations

import math
from typing import Any

from voxel_frontier.data.catalog import ENEMIES, load_i18n, tr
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


def build_hero_arms(root: Any, armor_hex: str = "#2563EB") -> dict[str, Any]:
    """영웅 좌·우 어깨 피벗 다관절 팔(소매·완갑·전완·손)을 생성해 root에 부착한다."""
    from ursina import Entity, color

    armor_rgb = _hex_to_rgb255(armor_hex)
    sleeve_col = color.rgb32(*armor_rgb)
    skin_col = color.rgb32(253, 230, 138)
    cuff_col = color.rgb32(120, 53, 15)
    glove_col = color.rgb32(71, 85, 105)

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


def build_monster_model(
    parent: Any,
    mob: Any,
    init_pos: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> Any:
    """5종 몬스터와 3종 보스의 고유 다관절 3D 실루엣을 생성한다."""
    from ursina import Entity, color

    raw_enemy_id = getattr(mob, "enemy_id", "slime") if mob is not None else "slime"
    enemy_id = raw_enemy_id if isinstance(raw_enemy_id, str) else ""
    edef = ENEMIES.get(enemy_id) if enemy_id else None
    if edef is not None:
        sx, sy, sz = edef.size
        body_hex = edef.body_color
        is_boss = bool(edef.is_boss)
    else:
        sx, sy, sz = (0.85, 1.2, 0.85)
        body_hex = "#94A3B8"
        is_boss = False

    is_raider = bool(getattr(mob, "is_raider", False)) if mob is not None else False
    base_rgb = _hex_to_rgb255(body_hex)
    base_col = color.rgb32(*base_rgb)
    eye_col = color.rgb32(250, 204, 21) if is_boss else (color.rgb32(244, 63, 94) if is_raider else color.rgb32(15, 23, 42))

    safe_init_pos = _safe_pos3(init_pos, (0.0, 0.0, 0.0))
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

    root._body = body  # type: ignore[attr-defined]
    root._base_color = base_col  # type: ignore[attr-defined]
    root._base_rgb = base_rgb  # type: ignore[attr-defined]
    root._is_boss = is_boss  # type: ignore[attr-defined]
    root._enemy_id = enemy_id  # type: ignore[attr-defined]
    root._hp_bar = hp_bar  # type: ignore[attr-defined]
    root._crown = crown  # type: ignore[attr-defined]
    root._p2_aura = aura  # type: ignore[attr-defined]
    root._anim_parts = anim_parts  # type: ignore[attr-defined]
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


def build_npc_model(
    parent: Any,
    npc: Any,
    *,
    init_pos: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> Any:
    """거점 우호 NPC 5종(상인·여관 주인·포탈 관리인·경비병·마을 주민)의 복셀 모델을 생성한다.

    Spec: PROJECT.md §3 F10, §5.4
    """
    from ursina import Entity, color

    try:
        from ursina import Text
    except Exception:  # noqa: BLE001
        Text = None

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

    if canonical_role == "shopkeeper":
        leg_rgb = (51, 65, 85)
        torso_rgb = (5, 150, 105)
        sleeve_rgb = (4, 120, 87)
        torso_base_scale = (0.54, 0.60, 0.34)
        emblem_base_y = 2.10
        emblem_spin = 90.0
        nameplate_col = color.rgb32(254, 240, 138)
    elif canonical_role == "innkeeper":
        leg_rgb = (87, 53, 35)
        torso_rgb = (159, 18, 57)
        sleeve_rgb = (136, 19, 55)
        torso_base_scale = (0.54, 0.60, 0.34)
        emblem_base_y = 2.08
        emblem_spin = 45.0
        nameplate_col = color.rgb32(253, 230, 138)
    elif canonical_role == "portal_keeper":
        leg_rgb = (49, 46, 129)
        torso_rgb = (67, 56, 202)
        sleeve_rgb = (55, 48, 163)
        torso_base_scale = (0.56, 0.68, 0.36)
        emblem_base_y = 2.14
        emblem_spin = 120.0
        nameplate_col = color.rgb32(165, 243, 252)
    elif canonical_role == "guard":
        leg_rgb = (71, 85, 105)
        torso_rgb = (100, 116, 139)
        sleeve_rgb = (148, 163, 184)
        torso_base_scale = (0.58, 0.64, 0.36)
        emblem_base_y = 2.12
        emblem_spin = 35.0
        nameplate_col = color.rgb32(186, 230, 253)
    else:
        variant_idx = sum(ord(ch) for ch in npc_id) % len(_VILLAGER_TUNIC_PALETTE)
        leg_rgb = (71, 85, 105)
        torso_rgb = _VILLAGER_TUNIC_PALETTE[variant_idx]
        sleeve_rgb = _rgb_tinted(torso_rgb, 0.86)
        torso_base_scale = (0.52, 0.58, 0.32)
        emblem_base_y = 2.04
        emblem_spin = 40.0
        nameplate_col = color.rgb32(220, 252, 231)

    leg_col = color.rgb32(*leg_rgb)
    torso_col = color.rgb32(*torso_rgb)
    sleeve_col = color.rgb32(*sleeve_rgb)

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

    # 좌·우 팔 피벗 (차분한 대기 자세)
    arm_l = Entity(parent=root, position=(-0.37, 1.08, 0.0))
    Entity(parent=arm_l, model="cube", color=sleeve_col, scale=(0.18, 0.34, 0.20), position=(0.0, -0.17, 0.0))
    Entity(parent=arm_l, model="cube", color=skin_col, scale=(0.15, 0.22, 0.16), position=(0.0, -0.42, 0.02))

    arm_r = Entity(parent=root, position=(0.37, 1.08, 0.0))
    Entity(parent=arm_r, model="cube", color=sleeve_col, scale=(0.18, 0.34, 0.20), position=(0.0, -0.17, 0.0))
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
    label_text = _resolve_npc_label(npc, canonical_role)
    nameplate: Any = None
    if Text is not None:
        try:
            nameplate = Text(
                text=label_text,
                parent=root,
                position=(0.0, 2.38, 0.0),
                scale=7.0,
                origin=(0, 0),
                color=nameplate_col,
                billboard=True,
                unlit=True,
                enabled=False,
            )
        except Exception:  # noqa: BLE001
            nameplate = None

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
