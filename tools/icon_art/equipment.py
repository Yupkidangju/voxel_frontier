"""Voxel Frontier Batch 1 (`equipment`) — 장비 120종 + 빈 슬롯 실루엣 7종 = 127종.

규격: docs/design/pixel_icon_spec.md
- 32×32 RGBA, 순수 Python + Pillow (`tools/icon_art/{palette,manifest}.py`만 사용).
- 좌상단 `(-1, -1)` 광원, 1px 재질 톤 딥 외곽선(순수 `#000000` 금지), 2..29 안전 여백.
- 무기/도구: 45° 대각선 `(a = x - y, p = x + y - 31)` 정수 격자 좌표계로 끊김 없는 날/가드/풀러 표현.
- 방어구(투구/갑옷)/방패: 좌우 대칭 (`mirror_x(fold_left_to_right=True)` + 선택적 광원 비대칭 보정).
- 저휘도 재질(`obsidian`, `void`, `shadow`, `shadow_silk`): 좌상단/날 엣지에 밝은 림 하이라이트 강화.
"""

from __future__ import annotations

import math
from typing import Callable

from PIL import Image

from . import manifest, palette
from .palette import (
    MaterialRamp,
    RGBA,
    apply_outline,
    apply_shading_pass,
    blend_px,
    draw_hline,
    draw_line,
    draw_slot_silhouette,
    draw_vline,
    fill_capsule,
    fill_circle,
    fill_diamond,
    fill_ellipse,
    fill_polygon,
    fill_rect,
    get_px,
    lerp_rgba,
    mirror_x,
    new_canvas,
    overlay_element,
    overlay_gem,
    set_px,
    stamp_overlay,
)

R = palette.RAMPS
SIZE = palette.TILE_SIZE

# 구리(따뜻한 테라코타/살몬)·청동(번ished 골든 오커/브래스)·흑요석 도끼 고대비 전용 램프
_COPPER_METAL: MaterialRamp = palette.make_ramp("#461B14", "#A43E24", "#E66D42", "#F7A078", "#FFD8C2")
_BRONZE_METAL: MaterialRamp = palette.make_ramp("#3A2C0E", "#7A5D18", "#B89328", "#DFC04E", "#FAF0A0")
_OBSIDIAN_AXE_HEAD: MaterialRamp = palette.make_ramp("#7250B8", "#2B1848", "#4E2A82", "#8E64DF", "#DDD0FF")

# ---------------------------------------------------------------------------
# 공통 보조 유틸리티
# ---------------------------------------------------------------------------


def _diag_ap(x: int, y: int) -> tuple[int, int]:
    """45° 무기 좌표계: `a`는 좌하단(-)->우상단(+), `p`는 좌상단(-)->우하단(+)."""
    return (x - y, x + y - (SIZE - 1))


def _clamp_canvas(img: Image.Image) -> Image.Image:
    """안전 여백(2..29) 바깥의 0/1/30/31 테두리를 투명 처리해 클리핑을 방지한다."""
    out = img.copy().convert("RGBA")
    px = out.load()
    for i in range(SIZE):
        px[i, 0] = (0, 0, 0, 0)
        px[i, 1] = (0, 0, 0, 0)
        px[i, SIZE - 2] = (0, 0, 0, 0)
        px[i, SIZE - 1] = (0, 0, 0, 0)
        px[0, i] = (0, 0, 0, 0)
        px[1, i] = (0, 0, 0, 0)
        px[SIZE - 2, i] = (0, 0, 0, 0)
        px[SIZE - 1, i] = (0, 0, 0, 0)
    return out


def _finish(img: Image.Image, outline_rgba: RGBA, *, eight_neighbor: bool = False) -> Image.Image:
    """안전 영역(3..28) 내 도형에 1px 외곽선을 둘러 최종 2..29 범위 안에 안착시킨다."""
    cleaned = new_canvas(SIZE)
    src = img.convert("RGBA")
    sp = src.load()
    cp = cleaned.load()
    for y in range(3, SIZE - 3):
        for x in range(3, SIZE - 3):
            if sp[x, y][3] > 0:
                cp[x, y] = sp[x, y]
    return apply_outline(cleaned, outline_rgba, eight_neighbor=eight_neighbor)


def _edge_rim(
    img: Image.Image,
    rim_rgba: RGBA,
    *,
    top_left_only: bool = True,
    alpha_min: int = 128,
) -> None:
    """어두운 재질(`obsidian`/`void`/`shadow`)용 밝은 내부 림 픽셀을 찍는다."""
    px = img.load()
    pts: list[tuple[int, int]] = []
    for y in range(1, SIZE - 1):
        for x in range(1, SIZE - 1):
            if px[x, y][3] < alpha_min:
                continue
            tl_empty = px[x - 1, y][3] < alpha_min or px[x, y - 1][3] < alpha_min
            br_empty = px[x + 1, y][3] < alpha_min or px[x, y + 1][3] < alpha_min
            if tl_empty or (not top_left_only and br_empty):
                pts.append((x, y))
    for x, y in pts:
        px[x, y] = rim_rgba


def _soft_sparkle(img: Image.Image, cx: int, cy: int, color: RGBA, arm_color: RGBA) -> None:
    set_px(img, cx, cy, color)
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        blend_px(img, cx + dx, cy + dy, arm_color)


def _draw_chain(
    img: Image.Image,
    ramp: MaterialRamp,
    x_left: int,
    x_right: int,
    y_top: int,
    y_bot: int,
) -> None:
    """장신구 상단 V/U형 체인을 도트 링크로 그린다."""
    mid_x = (x_left + x_right) * 0.5
    steps = 18
    for i in range(steps + 1):
        t = i / steps
        x = x_left + (x_right - x_left) * t
        # 포물선 처짐
        s = (x - mid_x) / max(1.0, (x_right - x_left) * 0.5)
        y = y_top + (1.0 - s * s) * (y_bot - y_top)
        ix = int(round(x))
        iy = int(round(y))
        if i % 2 == 0:
            col = ramp.light if x <= mid_x else ramp.base
        else:
            col = ramp.spec if x < mid_x - 2 else ramp.dark
        set_px(img, ix, iy, col)
        # 중앙 연결고리 보강
        if abs(s) < 0.12:
            set_px(img, ix, iy + 1, ramp.dark)


def _shade_symmetric(
    img: Image.Image,
    ramp: MaterialRamp,
    *,
    is_dark: bool = False,
    contrast: float = 1.08,
) -> Image.Image:
    """좌우 대칭으로 그린 마스크를 좌상단 광원 방향성 램프로 음영 처리한다."""
    rim = ramp.spec if is_dark else None
    return apply_shading_pass(img, ramp, light_dir=(-1.0, -1.0), rim_color=rim, contrast=contrast)


# ---------------------------------------------------------------------------
# 1.1 무기 — 검 (weapon_sword, 11)
# ---------------------------------------------------------------------------


def _draw_sword_base(
    blade_ramp: MaterialRamp,
    guard_ramp: MaterialRamp,
    grip_ramp: MaterialRamp,
    pommel_ramp: MaterialRamp,
    *,
    tier: str = "standard",
    blade_min: int = -6,
    blade_max: int = 21,
    half_width: int = 3,
    guard_span: int = 9,
    fuller_color: RGBA | None = None,
    edge_color: RGBA | None = None,
    gem_ramp: MaterialRamp | None = None,
    element: str | None = None,
    dark_material: bool = False,
    seed: int = 1,
) -> Image.Image:
    c = new_canvas(SIZE)
    for y in range(3, SIZE - 3):
        for x in range(3, SIZE - 3):
            a, p = _diag_ap(x, y)
            ap = abs(p)

            # 1) 폼멜 (Pommel)
            if -23 <= a <= -18 and ap <= 2:
                if abs(a + 20.5) + ap <= 3.0:
                    if p < 0:
                        set_px(c, x, y, pommel_ramp.spec if a > -21 else pommel_ramp.light)
                    elif p == 0:
                        set_px(c, x, y, pommel_ramp.base)
                    else:
                        set_px(c, x, y, pommel_ramp.dark)

            # 2) 손잡이 (Grip)
            if -18 <= a <= -10 and ap <= 2:
                if (a + 18) % 3 == 0:
                    col = grip_ramp.dark if p >= 0 else grip_ramp.base
                else:
                    col = grip_ramp.light if p < 0 else (grip_ramp.base if p == 0 else grip_ramp.dark)
                set_px(c, x, y, col)

            # 3) 날 (Blade)
            if blade_min <= a <= blade_max:
                w = half_width
                if tier == "wood":
                    w = 3
                    if a >= blade_max - 2:
                        w = max(0, blade_max - a + 1)
                elif tier == "stone":
                    # 투박하고 중앙이 두꺼운 석검
                    if a <= 10:
                        w = 4
                    else:
                        w = max(0, int(round((blade_max - a) * 0.42)))
                elif tier == "copper":
                    # 나뭇잎형 글라디우스
                    if a < 10:
                        w = 3 if a < -1 else 4
                    else:
                        w = max(0, int(round((blade_max - a) * 0.40)))
                elif tier == "bronze":
                    # 살짝 퍼진 리카소 + 직선 테이퍼
                    if a <= blade_min + 3:
                        w = 4
                    elif a <= 13:
                        w = 3
                    else:
                        w = max(0, int(round((blade_max - a) * 0.44)))
                elif tier == "silver":
                    # 날렵하고 긴 에페/롱소드
                    if a <= 13:
                        w = 3
                    else:
                        w = max(0, int(round((blade_max - a) * 0.38)))
                elif tier == "frost":
                    # 톱니형 얼음 가시 날
                    if a <= 12:
                        w = 3 + (1 if (a in (-2, 4, 10) and p < 0) or (a in (1, 7) and p > 0) else 0)
                    else:
                        w = max(0, int(round((blade_max - a) * 0.42)))
                elif tier == "obsidian":
                    # 날카로운 톱니(serrated) 폭넓은 흑요석 검
                    if a <= 13:
                        w = 4 + (1 if (a % 4 == 0 and p < 0) or (a % 4 == 2 and p > 0) else 0)
                    else:
                        w = max(0, int(round((blade_max - a) * 0.48)))
                elif tier == "aether":
                    # 기부 쌍날 갈라짐 + 유려한 성검
                    if a <= 14:
                        w = 4 if a in (-3, -2, 6, 7) else 3
                    else:
                        w = max(0, int(round((blade_max - a) * 0.46)))
                else:
                    if a <= 13:
                        w = half_width
                    else:
                        w = max(0, int(round((blade_max - a) * 0.44)))

                if ap <= w:
                    # 톱니 노치(wood)
                    if tier == "wood" and a in (3, 12) and p == w:
                        continue
                    if p == 0 and fuller_color is not None and blade_min + 2 <= a <= blade_max - 6:
                        set_px(c, x, y, fuller_color)
                    elif p == -w and edge_color is not None:
                        set_px(c, x, y, edge_color)
                    elif p < 0:
                        if ap >= w - 1:
                            set_px(c, x, y, blade_ramp.spec)
                        else:
                            set_px(c, x, y, blade_ramp.light)
                    elif p == 0:
                        set_px(c, x, y, blade_ramp.light if a > blade_max - 4 else blade_ramp.base)
                    else:
                        if ap >= w and dark_material and edge_color is not None:
                            set_px(c, x, y, lerp_rgba(edge_color, blade_ramp.light, 0.35))
                        elif ap >= w:
                            set_px(c, x, y, blade_ramp.dark)
                        else:
                            set_px(c, x, y, blade_ramp.base)

                    # 나무/돌 질감 디테일
                    if tier == "wood" and p == 1 and (a % 5 == 0):
                        set_px(c, x, y, blade_ramp.dark)
                    elif tier == "stone" and palette.hash_unit(x, y, seed + 17) > 0.78:
                        set_px(c, x, y, blade_ramp.dark if p >= 0 else blade_ramp.spec)
                    elif tier == "obsidian" and p == 0 and a in (-1, 3, 7, 11):
                        set_px(c, x, y, R["fire"].light if a in (3, 11) else R["obsidian"].spec)

            # 4) 코등이 (Crossguard) — 칼날 위에 덧그려 깔끔한 접합
            in_guard = False
            g_col = guard_ramp.base
            if tier == "wood":
                if -9 <= a <= -7 and ap <= 7:
                    in_guard = True
                    g_col = guard_ramp.dark if (a == -8 and ap <= 2) else (guard_ramp.light if p < 0 else guard_ramp.dark)
            elif tier == "silver":
                # 위로 휘어지는 우아한 가드
                curve = int(ap * 0.35)
                if -9 + curve <= a <= -7 + curve and ap <= guard_span:
                    in_guard = True
                    g_col = guard_ramp.spec if p < 0 else (guard_ramp.base if p == 0 else guard_ramp.dark)
            elif tier == "frost":
                curve = int(ap * 0.45)
                if -9 + curve <= a <= -7 + curve and ap <= guard_span:
                    in_guard = True
                    g_col = guard_ramp.spec if p < -2 else (guard_ramp.light if p < 0 else guard_ramp.dark)
            elif tier == "obsidian":
                # 날개 뿔형 스파이크 가드
                curve = int(ap * 0.55)
                if -10 + curve <= a <= -7 + curve and ap <= guard_span + 1:
                    in_guard = True
                    g_col = guard_ramp.spec if (ap >= guard_span - 1 or p < -3) else (guard_ramp.base if p <= 0 else guard_ramp.dark)
            elif tier == "aether":
                # 천사 날개처럼 우상단으로 솟아오르는 가드
                curve = int(ap * 0.6)
                if -10 + curve <= a <= -6 + curve and ap <= guard_span + 2:
                    if ap <= 5 or a >= -9 + curve:
                        in_guard = True
                        g_col = guard_ramp.spec if ap >= guard_span - 1 else (guard_ramp.light if p < 0 else guard_ramp.base)
            else:
                if -9 <= a <= -7 and ap <= guard_span:
                    in_guard = True
                    if ap == guard_span:
                        g_col = guard_ramp.spec if p < 0 else guard_ramp.dark
                    else:
                        g_col = guard_ramp.light if p < 0 else (guard_ramp.base if a == -8 else guard_ramp.dark)
            if in_guard:
                set_px(c, x, y, g_col)

    out = _finish(c, blade_ramp.outline if dark_material else guard_ramp.outline)
    if gem_ramp is not None:
        out = overlay_gem(out, 11, 20, gem_ramp, radius=1)
    if element is not None:
        out = overlay_element(out, element, intensity=0.85, seed=seed)
    return out


def _sword_crystal() -> Image.Image:
    """수정 대검: 넓고 각진 반투명 시안 수정 칼날 + 날개형 크리스탈 가드."""
    cr = R["crystal"]
    sr = R["silver"]
    c = new_canvas(SIZE)
    for y in range(3, SIZE - 3):
        for x in range(3, SIZE - 3):
            a, p = _diag_ap(x, y)
            ap = abs(p)
            # 폼멜 crystal shard
            if -23 <= a <= -18 and ap <= 2 and abs(a + 20.5) + ap <= 3.0:
                set_px(c, x, y, cr.spec if p < 0 else cr.base)
            # 손잡이
            if -18 <= a <= -10 and ap <= 2:
                set_px(c, x, y, R["crystal_wood"].light if (a + p) % 2 == 0 else R["crystal_wood"].dark)
            # 넓은 수정 다면체 날
            if -7 <= a <= 22:
                if a <= 11:
                    w = 5 if a in (-1, 0, 1, 2, 3, 4) else 4
                else:
                    w = max(0, int(round((22 - a) * 0.48)))
                if ap <= w:
                    facet = (a // 4 + (0 if p <= 0 else 1)) % 2
                    if ap <= 1 and a <= 15:
                        set_px(c, x, y, (255, 255, 255, 255) if p <= 0 else cr.spec)
                    elif p < 0:
                        set_px(c, x, y, cr.spec if (ap == w or facet == 0) else cr.light)
                    else:
                        set_px(c, x, y, cr.dark if (ap == w and facet == 1) else cr.base)
            # 프리즘 가드
            curve = int(ap * 0.45)
            if -10 + curve <= a <= -6 + curve and ap <= 10:
                if abs(a + 8 - curve) <= 1 or ap <= 4:
                    set_px(c, x, y, sr.spec if p < 0 else (sr.light if ap <= 4 else sr.dark))
    out = _finish(c, cr.outline)
    out = overlay_gem(out, 11, 20, R["crystal"], radius=2)
    _soft_sparkle(out, 24, 7, (255, 255, 255, 255), (140, 240, 250, 200))
    _soft_sparkle(out, 14, 7, (255, 255, 255, 240), (140, 240, 250, 180))
    return out


def _sword_architect_aether_blade() -> Image.Image:
    """설계자의 검: 중앙 개방형 룬 코어 + 황금 헤일로 가드 + 쌍날 성광 에테르 블레이드."""
    ae = R["aether"]
    gd = R["ancient_gold"]
    cr = R["crystal"]
    c = new_canvas(SIZE)
    for y in range(3, SIZE - 3):
        for x in range(3, SIZE - 3):
            a, p = _diag_ap(x, y)
            ap = abs(p)
            # 다이아몬드 황금 폼멜
            if -23 <= a <= -18 and ap <= 3 and abs(a + 20.5) + ap <= 3.5:
                set_px(c, x, y, gd.spec if p < 0 else (ae.light if p == 0 else gd.dark))
            # 룬 감긴 그립
            if -18 <= a <= -11 and ap <= 2:
                set_px(c, x, y, R["void"].base if a % 2 == 0 else gd.light)
            # 쌍날 개방 코어 블레이드 (a=-3..+12 중앙 p<=1 비워두고 부유 프리즘 배치)
            if -6 <= a <= 23:
                if a <= 12:
                    w = 5 if (a in (-4, -3, 2, 3, 4, 5, 6, 7)) else 4
                else:
                    w = max(0, int(round((23 - a) * 0.48)))
                if ap <= w:
                    # 중앙 룬 창문 (hollow rune channel)
                    if -1 <= a <= 9 and ap <= 1:
                        if a in (3, 4, 5) and ap <= 1:
                            # 부유하는 밝은 설계자 프리즘 코어
                            set_px(c, x, y, (255, 255, 255, 255) if (a == 4 and p == 0) else cr.spec)
                        continue
                    if ap == w:
                        set_px(c, x, y, ae.spec if p < 0 else gd.light)
                    elif p < 0:
                        set_px(c, x, y, (255, 255, 255, 255) if (ap == 2 and a > 12) else ae.light)
                    elif p == 0:
                        set_px(c, x, y, cr.spec if a > 12 else ae.base)
                    else:
                        set_px(c, x, y, ae.base if ap < w - 1 else ae.dark)
            # 황금 기하학 헤일로/날개 가드
            curve = int(ap * 0.52)
            if -11 + curve <= a <= -6 + curve and ap <= 11:
                if ap <= 3 or (a >= -9 + curve and ap <= 11):
                    set_px(c, x, y, gd.spec if p < 0 else (gd.base if a >= -8 + curve else gd.dark))
            # 떠다니는 작은 황금 링 코너
            if a == -11 and ap in (6, 7):
                set_px(c, x, y, cr.spec)
    out = _finish(c, ae.outline)
    # 룬 코어 및 헤일로 위 보석/별빛
    out = overlay_gem(out, 11, 20, R["crystal"], radius=1)
    out = overlay_element(out, "aether", intensity=1.0, seed=77)
    _soft_sparkle(out, 18, 13, (255, 255, 255, 255), (192, 132, 252, 220))
    _soft_sparkle(out, 27, 5, (255, 255, 255, 255), (254, 240, 138, 220))
    return out


# ---------------------------------------------------------------------------
# 1.1 무기 — 대검 (weapon_greatsword, 8)
# ---------------------------------------------------------------------------


def _draw_greatsword(
    blade_ramp: MaterialRamp,
    guard_ramp: MaterialRamp,
    grip_ramp: MaterialRamp,
    *,
    style: str = "iron",
    fuller_color: RGBA | None = None,
    edge_color: RGBA | None = None,
    gem_ramp: MaterialRamp | None = None,
    element: str | None = None,
    dark_material: bool = False,
    seed: int = 1,
) -> Image.Image:
    c = new_canvas(SIZE)
    for y in range(3, SIZE - 3):
        for x in range(3, SIZE - 3):
            a, p = _diag_ap(x, y)
            ap = abs(p)
            # 묵직한 폼멜
            if -23 <= a <= -19 and ap <= 3 and abs(a + 21) + ap <= 3.5:
                set_px(c, x, y, guard_ramp.spec if p < 0 else (guard_ramp.base if p == 0 else guard_ramp.dark))
            # 긴 양손 그립
            if -19 <= a <= -10 and ap <= 2:
                wrap = (a % 3 == 0)
                set_px(c, x, y, grip_ramp.dark if wrap else (grip_ramp.light if p < 0 else grip_ramp.base))
            # 넓고 육중한 칼날
            if -7 <= a <= 23:
                if style == "copper":
                    w = 5 if a <= 15 else max(0, int(round((23 - a) * 0.65)))
                elif style == "bronze":
                    # 끝이 약간 벌어지는 브론즈 클레이모어
                    w = 6 if 10 <= a <= 16 else (5 if a < 10 else max(0, int(round((23 - a) * 0.72))))
                elif style == "iron":
                    # 츠바이헨더 패리 러그
                    w = 6 if a in (1, 2) else (5 if a <= 14 else max(0, int(round((23 - a) * 0.56))))
                elif style == "frost":
                    # 빙철 톱니 빙하 대검
                    w = 6 if (a in (-1, 5, 11) and p > 0) or (a in (2, 8, 14) and p < 0) else (
                        5 if a <= 15 else max(0, int(round((23 - a) * 0.58)))
                    )
                elif style == "obsidian":
                    # 사납게 톱니 진 흑요석 슬랩
                    w = 6 if (a % 4 == 0 and p < 0) or (a % 4 == 2 and p > 0) else (
                        5 if a <= 16 else max(0, int(round((23 - a) * 0.62)))
                    )
                elif style == "crystal":
                    w = 6 if 0 <= a <= 13 else (5 if a < 0 else max(0, int(round((23 - a) * 0.68))))
                else:
                    w = 5 if a <= 14 else max(0, int(round((23 - a) * 0.55)))

                if ap <= w:
                    if style == "copper" and a in (16, 17) and p == w:
                        continue
                    if ap <= 1 and fuller_color is not None and -3 <= a <= 14:
                        set_px(c, x, y, fuller_color)
                    elif p == -w and edge_color is not None:
                        set_px(c, x, y, edge_color)
                    elif p == w and dark_material and edge_color is not None:
                        set_px(c, x, y, lerp_rgba(edge_color, blade_ramp.light, 0.3))
                    elif style == "crystal":
                        facet = (a // 4 + (0 if p <= 0 else 1)) % 2
                        set_px(
                            c, x, y,
                            (255, 255, 255, 255) if (ap == 0 and a > 12)
                            else (blade_ramp.spec if (p < 0 and facet == 0) else (blade_ramp.light if p < 0 else (blade_ramp.base if facet == 0 else blade_ramp.dark)))
                        )
                    elif p < 0:
                        set_px(c, x, y, blade_ramp.spec if ap >= w - 1 else blade_ramp.light)
                    elif p == 0:
                        set_px(c, x, y, blade_ramp.base if a < 16 else blade_ramp.light)
                    else:
                        set_px(c, x, y, blade_ramp.dark if ap >= w - 1 else blade_ramp.base)

                    # 티어별 표면 디테일
                    if style == "copper" and ap == 3 and a in (-3, 4, 11):
                        set_px(c, x, y, R["bronze"].dark)
                    if style == "obsidian" and ap == 1 and a in (1, 5, 9, 13):
                        set_px(c, x, y, R["aether"].spec)

            # 대형 양손 크로스가드
            curve = int(ap * (0.48 if style in ("frost", "obsidian", "crystal") else 0.25))
            if style == "iron":
                curve = -int(ap * 0.2)
            if -10 + curve <= a <= -7 + curve and ap <= 10:
                if style == "copper" and ap in (9, 10) and a in (-10, -7):
                    continue
                set_px(c, x, y, guard_ramp.spec if (p < -4 or ap == 10) else (guard_ramp.light if p < 0 else guard_ramp.dark))
                if style == "copper" and ap == 7 and a == -8:
                    set_px(c, x, y, guard_ramp.spec)

    out = _finish(c, blade_ramp.outline if dark_material else guard_ramp.outline)
    if gem_ramp is not None:
        out = overlay_gem(out, 11, 20, gem_ramp, radius=2)
    if element is not None:
        out = overlay_element(out, element, intensity=0.9, seed=seed)
    return out


def _greatsword_volcanic() -> Image.Image:
    """화산 군주 대검: 흑철/흑요석 대검이 갈라지며 용암 균열이 흐르고 불꽃이 타오르는 유니크."""
    obs = R["obsidian"]
    coal = R["coal"]
    fire = R["fire"]
    c = new_canvas(SIZE)
    for y in range(3, SIZE - 3):
        for x in range(3, SIZE - 3):
            a, p = _diag_ap(x, y)
            ap = abs(p)
            if -23 <= a <= -19 and ap <= 3 and abs(a + 21) + ap <= 3.5:
                set_px(c, x, y, fire.base if (a == -21 and p == 0) else coal.light if p < 0 else coal.dark)
            if -19 <= a <= -10 and ap <= 2:
                set_px(c, x, y, fire.dark if a % 3 == 0 else coal.base)
            if -7 <= a <= 23:
                w = 6 if (a in (0, 5, 11) and p < 0) or (a in (3, 8, 14) and p > 0) else (
                    5 if a <= 15 else max(0, int(round((23 - a) * 0.62)))
                )
                if ap <= w:
                    # 중심 용암 균열 + 갈라지는 가지
                    is_magma_core = (ap == 0 and -4 <= a <= 17)
                    is_magma_branch = (
                        (a == 2 and p in (-2, -1))
                        or (a == 7 and p in (1, 2, 3))
                        or (a == 12 and p in (-3, -2, -1))
                    )
                    if is_magma_core:
                        set_px(c, x, y, fire.spec if (a % 3 == 0 or a > 12) else fire.light)
                    elif is_magma_branch:
                        set_px(c, x, y, fire.light if ap <= 2 else fire.base)
                    elif ap == w:
                        # 타오르는 밝은 날 엣지
                        set_px(c, x, y, fire.spec if (p < 0 and a > 8) else (fire.base if a % 2 == 0 else fire.dark))
                    elif p < 0:
                        set_px(c, x, y, obs.light if ap >= w - 1 else coal.light)
                    else:
                        set_px(c, x, y, coal.dark if ap >= w - 1 else obs.base)
            # 드래곤 혼 가드
            curve = int(ap * 0.55)
            if -10 + curve <= a <= -6 + curve and ap <= 11:
                if abs(a + 8 - curve) <= 1 or ap <= 3:
                    set_px(c, x, y, fire.base if (ap == 11) else (obs.light if p < 0 else coal.dark))
    out = _finish(c, fire.outline)
    out = overlay_gem(out, 11, 20, R["ruby"], radius=2)
    out = overlay_element(out, "fire", intensity=1.1, seed=99)
    return out


def _greatsword_reaper_scythe() -> Image.Image:
    """사신의 낫: 긴 흑철/뼈 자루 + 상단에서 우측 아래로 거대하게 휘어지는 진홍날 낫."""
    wood = R["coal"]
    iron = R["steel_dark"]
    bld = R["bleed"]
    bone = R["bone"]
    c = new_canvas(SIZE)

    # 1) 긴 대각선 자루 (좌하단 (4, 27) → 우상단 (20, 7))
    draw_line(c, 4, 27, 20, 7, wood.dark, thickness=3)
    draw_line(c, 4, 26, 19, 7, wood.light, thickness=1)
    # 자루 뼈/붕대 감김
    for lx, ly in ((7, 23), (10, 19), (13, 15), (16, 11)):
        set_px(c, lx, ly, bone.base)
        set_px(c, lx + 1, ly, bone.dark)
    # 하단 창끝 버트
    fill_polygon(c, ((3, 27), (6, 23), (7, 26), (4, 28)), iron.light)

    # 2) 거대한 초승달 낫날 (자루 상단에서 좌상~우측~우하단으로 크게 감아 도는 날)
    outer_arc = [
        (13, 6), (17, 4), (22, 4), (26, 7), (28, 12), (28, 18), (26, 24),
    ]
    inner_arc = [
        (24, 21), (25, 16), (24, 11), (21, 8), (17, 8), (14, 8),
    ]
    fill_polygon(c, outer_arc + inner_arc, iron.base)
    # 등(spine) 밝은 스틸 림
    for i in range(len(outer_arc) - 1):
        x0, y0 = outer_arc[i]
        x1, y1 = outer_arc[i + 1]
        draw_line(c, x0, y0, x1, y1, iron.spec if i < 3 else iron.light, thickness=1)
    # 안쪽 절단면 강렬한 진홍 핏빛 엣지
    for i in range(len(inner_arc) - 1):
        x0, y0 = inner_arc[i]
        x1, y1 = inner_arc[i + 1]
        draw_line(c, x0, y0, x1, y1, bld.light, thickness=1)
    blade_blood = [(25, 22), (27, 17), (26, 11), (23, 7), (19, 6), (22, 8), (24, 12), (25, 17)]
    fill_polygon(c, blade_blood, bld.base)
    draw_line(c, 26, 11, 27, 18, bld.spec, thickness=1)

    # 3) 접합부 해골/황금 페룰 칼라
    fill_circle(c, 18.5, 7.5, 2.4, bone.base)
    set_px(c, 17, 6, bone.spec)
    set_px(c, 20, 8, bone.dark)
    set_px(c, 18, 7, bld.base)
    set_px(c, 19, 7, bld.base)

    # 떨어지는 선혈 방울
    set_px(c, 25, 25, bld.light)
    set_px(c, 25, 26, bld.base)
    set_px(c, 22, 23, bld.light)

    return _finish(c, bld.outline)


# ---------------------------------------------------------------------------
# 1.1 무기 — 단검 (weapon_dagger, 7)
# ---------------------------------------------------------------------------


def _draw_dagger(
    blade_ramp: MaterialRamp,
    guard_ramp: MaterialRamp,
    grip_ramp: MaterialRamp,
    *,
    curved: bool = False,
    serrated: bool = False,
    edge_color: RGBA | None = None,
    gem_ramp: MaterialRamp | None = None,
    element: str | None = None,
    dark_material: bool = False,
    seed: int = 1,
) -> Image.Image:
    c = new_canvas(SIZE)
    for y in range(3, SIZE - 3):
        for x in range(3, SIZE - 3):
            a, p = _diag_ap(x, y)
            # 굽은 곡선 단검은 끝으로 갈수록 p 오프셋을 살짝 좌상단으로 휘게 처리
            p_eff = p + (int(max(0, a - 4) * 0.25) if curved else 0)
            ap = abs(p_eff)
            # 짧은 폼멜 (작고 날렵하게!)
            if -17 <= a <= -14 and abs(p) <= 2 and abs(a + 15.5) + abs(p) <= 2.4:
                set_px(c, x, y, guard_ramp.spec if p < 0 else guard_ramp.dark)
            # 컴팩트 그립
            if -14 <= a <= -7 and abs(p) <= 1:
                set_px(c, x, y, grip_ramp.light if p < 0 else (grip_ramp.base if a % 2 == 0 else grip_ramp.dark))
            # 날카로운 삼각형/곡선 단검 날 (a=-4..+16)
            if -4 <= a <= 16:
                w = max(0, int(round((16 - a) * 0.24)))
                if a <= 3:
                    w = 3
                if serrated and (a in (0, 4, 8)) and p_eff > 0:
                    w += 1
                if ap <= w:
                    if p_eff == -w and edge_color is not None:
                        set_px(c, x, y, edge_color)
                    elif p_eff == w and edge_color is not None and dark_material:
                        set_px(c, x, y, edge_color)
                    elif p_eff < 0:
                        set_px(c, x, y, blade_ramp.spec if ap >= w - 1 else blade_ramp.light)
                    elif p_eff == 0:
                        set_px(c, x, y, blade_ramp.base if a < 10 else blade_ramp.spec)
                    else:
                        set_px(c, x, y, blade_ramp.dark if ap >= w else blade_ramp.base)
            # 컴팩트 가드
            curve = int(abs(p) * (0.45 if curved else 0.25))
            if -6 + curve <= a <= -4 + curve and abs(p) <= 6:
                set_px(c, x, y, guard_ramp.spec if p < -2 else (guard_ramp.light if p <= 0 else guard_ramp.dark))
    out = _finish(c, blade_ramp.outline if dark_material else guard_ramp.outline)
    if gem_ramp is not None:
        out = overlay_gem(out, 12, 19, gem_ramp, radius=1)
    if element is not None:
        out = overlay_element(out, element, intensity=0.8, seed=seed)
    return out


# ---------------------------------------------------------------------------
# 1.1 무기 — 도끼 (weapon_axe, 7)
# ---------------------------------------------------------------------------


def _draw_axe(
    head_ramp: MaterialRamp,
    haft_ramp: MaterialRamp,
    trim_ramp: MaterialRamp,
    *,
    style: str = "single",
    edge_color: RGBA | None = None,
    gem_ramp: MaterialRamp | None = None,
    element: str | None = None,
    dark_material: bool = False,
    seed: int = 1,
) -> Image.Image:
    c = new_canvas(SIZE)
    # 대각선 도끼 자루: (5, 27) → (23, 9)
    for y in range(3, SIZE - 3):
        for x in range(3, SIZE - 3):
            a, p = _diag_ap(x, y)
            if -21 <= a <= 14 and abs(p) <= 1:
                wrap = (a in (-17, -16, -15) or a in (6, 7))
                if wrap and style != "wood":
                    set_px(c, x, y, trim_ramp.light if p < 0 else trim_ramp.dark)
                else:
                    set_px(c, x, y, haft_ramp.light if p < 0 else (haft_ramp.base if p == 0 else haft_ramp.dark))
            if -22 <= a <= -20 and abs(p) <= 2:
                set_px(c, x, y, trim_ramp.base if p <= 0 else trim_ramp.dark)

    edge_col = edge_color if edge_color is not None else head_ramp.spec

    # 도끼날 머리 — 오목한 넥(neck) + 선명한 초승달/쐐기 절단면!
    if style == "wood":
        # 각진 원시 나무 손도끼 (한쪽으로 뻗은 쐐기 날 + 끈 X매듭)
        fill_polygon(c, ((17, 7), (22, 9), (26, 15), (21, 19), (19, 14), (16, 11)), head_ramp.base)
        fill_polygon(c, ((17, 7), (22, 9), (24, 13), (19, 11)), head_ramp.light)
        # 날카로운 나무 깎인 날
        draw_line(c, 22, 9, 26, 15, head_ramp.spec, thickness=1)
        draw_line(c, 26, 15, 21, 19, head_ramp.light, thickness=1)
        # 뒷면 작은 망치 뒷턱
        fill_polygon(c, ((16, 11), (13, 8), (15, 6), (18, 8)), head_ramp.light)
        # X자 끈 묶음
        draw_line(c, 16, 11, 20, 14, R["parchment"].light, thickness=1)
        draw_line(c, 19, 9, 16, 13, R["parchment"].base, thickness=1)
    elif style in ("single", "bronze", "frost"):
        # 클래식 오목 목(concave neck) 비어디드 배틀액스!
        if style == "frost":
            # 톱니 고드름 날개가 달린 빙철 도끼
            blade = [
                (17, 7), (22, 6), (26, 9), (27, 15), (25, 21),
                (21, 23), (20, 18), (18, 15), (15, 11),
            ]
        elif style == "bronze":
            # 넓게 벌어진 클래식 청동 비어디드 도끼
            blade = [
                (18, 8), (22, 7), (25, 11), (26, 17), (22, 22),
                (19, 18), (18, 14), (16, 11),
            ]
        else:
            # 날렵한 강철 전투 도끼
            blade = [
                (18, 8), (22, 8), (25, 12), (26, 18), (22, 22),
                (20, 17), (18, 14), (16, 11),
            ]
        fill_polygon(c, blade, head_ramp.base)
        # 상단/앞날 하이라이트 면
        fill_polygon(c, ((17, 8), (22, 7), (25, 12), (21, 13), (17, 11)), head_ramp.light)
        # 오목한 뒤쪽을 어둡게 깎아 실루엣 분리!
        fill_polygon(c, ((16, 12), (11, 9), (12, 6), (17, 9)), head_ramp.light)
        set_px(c, 11, 8, head_ramp.spec)
        # 둥글고 뾰족한 초승달 베벨 엣지
        if style == "frost":
            draw_line(c, 22, 6, 26, 9, edge_col, thickness=1)
            draw_line(c, 26, 9, 27, 15, edge_col, thickness=1)
            draw_line(c, 27, 15, 25, 21, edge_col, thickness=1)
            set_px(c, 21, 24, R["ice"].spec)
            set_px(c, 24, 22, R["ice"].light)
        elif style == "bronze":
            draw_line(c, 22, 7, 25, 11, edge_col, thickness=1)
            draw_line(c, 25, 11, 26, 17, edge_col, thickness=1)
            draw_line(c, 26, 17, 22, 22, head_ramp.light, thickness=1)
            set_px(c, 21, 14, trim_ramp.spec)
        else:
            draw_line(c, 22, 8, 25, 12, edge_col, thickness=1)
            draw_line(c, 25, 12, 26, 18, edge_col, thickness=1)
            draw_line(c, 26, 18, 22, 22, head_ramp.light, thickness=1)
        # 자루 소켓 칼라 & 리벳
        fill_rect(c, 16, 10, 19, 13, trim_ramp.base)
        set_px(c, 17, 10, trim_ramp.spec)
        set_px(c, 18, 12, trim_ramp.dark)
    else:
        # 양날(double-bit) 라브리스 배틀액스: 오목한 허리로 날렵하게 퍼지는 대칭 초승달!
        if style == "obsidian":
            # 뿔처럼 날카롭게 휘어진 양날 흑요석 도끼 + 고대비 바이올렛/라벤더 베벨 엣지
            left_wing = [(17, 13), (12, 13), (7, 12), (5, 8), (8, 4), (13, 5), (15, 9), (18, 11)]
            right_wing = [(17, 13), (17, 17), (18, 23), (22, 26), (26, 23), (25, 17), (21, 14), (19, 12)]
        else:
            # 우아한 라브리스 양날 도끼 (silver / aether)
            left_wing = [(17, 13), (13, 13), (8, 12), (6, 8), (10, 4), (14, 7), (17, 11)]
            right_wing = [(17, 13), (17, 17), (18, 22), (22, 25), (26, 21), (24, 16), (19, 12)]
        fill_polygon(c, left_wing, head_ramp.light)
        fill_polygon(c, right_wing, head_ramp.base)
        # 좌/우 초승달 외측 절단면 엣지 강조
        if style == "obsidian":
            # 짙은 화산 흑요석 내면 + 선명한 바이올렛 중간 베벨 + 날카로운 라벤더 절단 엣지
            fill_polygon(c, ((13, 12), (7, 12), (5, 8), (8, 4), (13, 6)), (82, 48, 138, 255))
            fill_polygon(c, ((18, 16), (19, 22), (22, 26), (26, 23), (24, 17)), (64, 36, 108, 255))
            # 날카로운 바이올렛-라벤더 베벨 띠 (어두운 흑요석 질감 유지 + p90 >= 4.5 vs #182132)
            draw_line(c, 5, 8, 8, 4, (238, 230, 255, 255), thickness=2)
            draw_line(c, 22, 26, 26, 23, (220, 206, 255, 255), thickness=2)
            draw_line(c, 7, 12, 5, 8, (186, 152, 252, 255), thickness=1)
            draw_line(c, 8, 4, 13, 5, (196, 168, 252, 255), thickness=1)
            draw_line(c, 26, 23, 25, 17, (176, 142, 248, 255), thickness=1)
            draw_line(c, 18, 23, 22, 26, (152, 114, 232, 255), thickness=1)
            # 내부 보라 결정질 반사선 & 자루 좌상단 엣지 림
            draw_line(c, 8, 10, 11, 6, (166, 130, 246, 255), thickness=1)
            draw_line(c, 20, 21, 23, 18, (148, 112, 234, 255), thickness=1)
            draw_line(c, 6, 25, 15, 16, (156, 126, 216, 255), thickness=1)
            set_px(c, 9, 7, (248, 242, 255, 255))
            set_px(c, 23, 21, (238, 228, 255, 255))
        elif style == "aether":
            draw_line(c, 6, 8, 10, 4, R["gold"].spec, thickness=1)
            draw_line(c, 22, 25, 26, 21, R["gold"].spec, thickness=1)
            draw_line(c, 10, 4, 14, 7, edge_col, thickness=1)
            draw_line(c, 26, 21, 24, 16, edge_col, thickness=1)
        else:  # silver
            draw_line(c, 6, 8, 10, 4, (255, 255, 255, 255), thickness=1)
            draw_line(c, 22, 25, 26, 21, (255, 255, 255, 255), thickness=1)
        # 중앙 창끝 상단 팁 + 보석 소켓
        fill_polygon(c, ((19, 10), (24, 5), (22, 12)), head_ramp.spec)
        fill_diamond(c, 18, 13, 2.2, 2.2, trim_ramp.base)
        set_px(c, 17, 12, trim_ramp.spec)

    out = _finish(c, head_ramp.outline if dark_material else trim_ramp.outline)
    if gem_ramp is not None:
        out = overlay_gem(out, 18, 13, gem_ramp, radius=1)
    if element is not None:
        out = overlay_element(out, element, intensity=0.85, seed=seed)
    return out


# ---------------------------------------------------------------------------
# 1.1 무기 — 활 (weapon_bow, 8)
# ---------------------------------------------------------------------------


def _draw_bow(
    limb_ramp: MaterialRamp,
    grip_ramp: MaterialRamp,
    string_rgba: RGBA,
    *,
    recurve: bool = False,
    spiked: bool = False,
    crystalline: bool = False,
    winged: bool = False,
    edge_rim: RGBA | None = None,
    gem_ramp: MaterialRamp | None = None,
    element: str | None = None,
    seed: int = 1,
) -> Image.Image:
    c = new_canvas(SIZE)
    # 45° 대각선(a, p) 기반 완벽 대칭 활몸 + 우하단 현!
    # 현: a = -18..+18, p = +4 (좌하단 (8,26) ~ 우상단 (26,8) 방향? 확인: x=(a+p+31)/2)
    tip_p = 5.0
    tip_a = 17.5
    # 현 좌표 계산
    def _ap_xy(a_val: float, p_val: float) -> tuple[float, float]:
        return ((a_val + p_val + (SIZE - 1)) * 0.5, (p_val - a_val + (SIZE - 1)) * 0.5)

    sx0, sy0 = _ap_xy(-tip_a, tip_p)
    sx1, sy1 = _ap_xy(tip_a, tip_p)
    draw_line(c, int(round(sx0)), int(round(sy0)), int(round(sx1)), int(round(sy1)), string_rgba, thickness=1)

    steps = 56
    for i in range(steps + 1):
        u = -1.0 + 2.0 * (i / steps)  # -1..+1
        au = abs(u)
        a_val = u * tip_a
        if recurve:
            # 우아한 리커브 S-곡선: 중앙은 앞으로 솟고 끝부분에서 살짝 바깥쪽으로 말림
            p_val = tip_p - 15.5 * (1.0 - u * u) + (2.6 * ((au - 0.65) / 0.35) ** 2 if au > 0.65 else 0.0)
            # 팁 끝만 다시 현 위치에 닿도록 조정
            if au > 0.85:
                p_val = tip_p - (1.0 - au) / 0.15 * 1.4
        else:
            # 클래식 D-활 원형 호
            p_val = tip_p - 15.5 * math.sqrt(max(0.0, 1.0 - u * u))
        bx, by = _ap_xy(a_val, p_val)
        is_grip = au <= 0.16
        if is_grip:
            col = grip_ramp.light if i % 2 == 0 else grip_ramp.dark
            fill_circle(c, bx, by, 1.35, col)
        else:
            thick = 1.15 if au < 0.72 else 0.85
            if crystalline and (i % 9 in (0, 1)):
                thick = 1.5
            col = (
                limb_ramp.spec if (au < 0.55 and i % 3 == 0)
                else (limb_ramp.light if u < 0.25 else limb_ramp.base)
            )
            fill_circle(c, bx, by, thick, col)
            if edge_rim is not None and 0.15 < au < 0.88:
                set_px(c, int(round(bx)) - 1, int(round(by)) - 1, edge_rim)

    # 스파이크/크리스탈/날개 장식 (모두 3..28 안전 영역 안!)
    if spiked:
        for a_s, p_s, da, dp in ((-9, -8, -2, -3), (9, -8, 2, -3), (-14, -1, -2, -3), (14, -1, 2, -3)):
            x0, y0 = _ap_xy(a_s, p_s)
            x1, y1 = _ap_xy(a_s + da, p_s + dp)
            draw_line(c, int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1)), edge_rim or limb_ramp.spec)
    if crystalline:
        fill_polygon(c, (_ap_xy(-3, -11), _ap_xy(-7, -14), _ap_xy(-1, -13)), limb_ramp.spec)
        fill_polygon(c, (_ap_xy(3, -11), _ap_xy(7, -14), _ap_xy(1, -13)), limb_ramp.light)
    if winged:
        fill_polygon(c, (_ap_xy(-4, -9), _ap_xy(-9, -12), _ap_xy(-6, -15), _ap_xy(-1, -11)), R["gold"].light)
        fill_polygon(c, (_ap_xy(4, -9), _ap_xy(9, -12), _ap_xy(6, -15), _ap_xy(1, -11)), R["gold"].spec)

    # 활 끝단 팁 캡
    fill_circle(c, sx0, sy0, 0.9, grip_ramp.spec)
    fill_circle(c, sx1, sy1, 0.9, grip_ramp.spec)

    out = _finish(c, limb_ramp.outline)
    if gem_ramp is not None:
        gx, gy = _ap_xy(0, tip_p - 15.5)
        out = overlay_gem(out, int(round(gx)), int(round(gy)), gem_ramp, radius=1)
    if element is not None:
        out = overlay_element(out, element, intensity=0.75, seed=seed)
    return out


# ---------------------------------------------------------------------------
# 1.1 무기 — 지팡이 (weapon_staff, 8)
# ---------------------------------------------------------------------------


def _draw_staff_shaft(c: Image.Image, ramp: MaterialRamp, *, start_a: int = -22, end_a: int = 10, crooked: bool = False) -> None:
    for y in range(3, SIZE - 3):
        for x in range(3, SIZE - 3):
            a, p = _diag_ap(x, y)
            if start_a <= a <= end_a:
                wiggle = int(round(math.sin(a * 0.45) * 1.1)) if crooked else 0
                if abs(p - wiggle) <= 1:
                    col = ramp.light if p < wiggle else (ramp.base if p == wiggle else ramp.dark)
                    set_px(c, x, y, col)
    # 하단 끝 금속 캡
    set_px(c, 5, 27, ramp.spec)


def _staff_crystal() -> Image.Image:
    shaft = R["crystal_wood"]
    cr = R["crystal"]
    am = R["amethyst"]
    c = new_canvas(SIZE)
    _draw_staff_shaft(c, shaft, end_a=8)
    # 4발 은색 갈고리 프롱
    draw_line(c, 18, 12, 17, 7, R["silver"].light)
    draw_line(c, 19, 13, 25, 13, R["silver"].dark)
    # 크고 각진 보라-시안 수정 클러스터
    fill_polygon(c, ((19, 12), (21, 5), (26, 4), (27, 9), (22, 13)), am.base)
    fill_polygon(c, ((21, 5), (26, 4), (24, 9), (20, 10)), am.spec)
    fill_polygon(c, ((17, 9), (19, 4), (21, 7), (19, 11)), cr.light)
    set_px(c, 24, 6, (255, 255, 255, 255))
    set_px(c, 20, 13, R["gold"].light)
    out = _finish(c, am.outline)
    _soft_sparkle(out, 27, 13, (255, 255, 255, 230), (140, 240, 250, 190))
    return out


def _staff_amber() -> Image.Image:
    """호박 지팡이: 청동 와이어 케이지 안에 갇힌 황금빛 호박석 오브 + 불티."""
    c = new_canvas(SIZE)
    _draw_staff_shaft(c, R["bronze"], end_a=7, crooked=True)
    # 등불형 케이지 고리 (중심 22, 9)
    cx, cy = 22, 9
    fill_circle(c, cx, cy, 5.0, R["bronze"].dark)
    fill_circle(c, cx, cy, 3.6, (0, 0, 0, 0))
    # 빛나는 호박석 코어
    fill_circle(c, cx, cy, 3.2, R["amber"].base)
    fill_circle(c, cx - 1, cy - 1, 2.0, R["amber"].light)
    set_px(c, cx - 1, cy - 1, R["amber"].spec)
    # 앞쪽 와이어 rib
    draw_line(c, cx, cy - 5, cx, cy + 5, R["gold"].light)
    draw_line(c, cx - 5, cy, cx + 5, cy, R["gold"].dark)
    # 꼭대기 뾰족 장식
    set_px(c, cx + 3, cy - 4, R["gold"].spec)
    set_px(c, cx + 4, cy - 5, R["gold"].light)
    out = _finish(c, R["amber"].outline)
    out = overlay_element(out, "fire", intensity=0.75, seed=11)
    return out


def _staff_treant() -> Image.Image:
    """엔트 지팡이: 뒤틀린 살아있는 나뭇가지 크룩 + 빛나는 에메랄드 씨앗 + 연두 잎사귀."""
    tw = R["treant_wood"]
    hb = R["herb"]
    c = new_canvas(SIZE)
    _draw_staff_shaft(c, tw, end_a=8, crooked=True)
    # 위로 감아오르는 나뭇가지 갈고리
    crook_pts = [(17, 13), (18, 7), (22, 4), (27, 6), (28, 11), (25, 14), (24, 11), (25, 8), (22, 7), (20, 10)]
    for i in range(len(crook_pts) - 1):
        draw_line(c, crook_pts[i][0], crook_pts[i][1], crook_pts[i + 1][0], crook_pts[i + 1][1], tw.light if i < 5 else tw.base, thickness=2)
    # 중앙 빛나는 에메랄드 심재 오브
    fill_circle(c, 22, 10, 2.5, hb.base)
    set_px(c, 21, 9, hb.spec)
    set_px(c, 22, 9, hb.light)
    # 자루와 머리에서 돋아나는 잎사귀들
    fill_polygon(c, ((13, 18), (10, 15), (12, 12), (15, 16)), R["grass"].light)
    fill_polygon(c, ((24, 5), (27, 3), (28, 6), (25, 7)), R["grass"].spec)
    fill_polygon(c, ((15, 10), (12, 8), (13, 5), (16, 8)), R["leaves"].light)
    out = _finish(c, tw.outline)
    out = overlay_element(out, "nature", intensity=0.8, seed=19)
    return out


def _staff_frost() -> Image.Image:
    c = new_canvas(SIZE)
    _draw_staff_shaft(c, R["frost_iron"], end_a=8)
    cx, cy = 22, 9
    # 6각 눈꽃/고드름 헤드
    for ang_deg in range(0, 360, 60):
        ang = math.radians(ang_deg)
        ex = int(round(cx + math.cos(ang) * 5.8))
        ey = int(round(cy + math.sin(ang) * 5.8))
        draw_line(c, cx, cy, ex, ey, R["ice"].light if ang_deg in (180, 240, 300) else R["ice"].base, thickness=1)
        set_px(c, ex, ey, R["ice"].spec)
    fill_diamond(c, cx, cy, 3.0, 3.0, R["frost_iron"].base)
    fill_diamond(c, cx - 1, cy - 1, 1.4, 1.4, R["frost_iron"].spec)
    out = _finish(c, R["frost_iron"].outline)
    out = overlay_element(out, "frost", intensity=0.85, seed=23)
    return out


def _staff_rune() -> Image.Image:
    rn = R["rune"]
    gd = R["gold"]
    c = new_canvas(SIZE)
    _draw_staff_shaft(c, R["silver"], end_a=7)
    cx, cy = 22, 9
    # 황금 다이아몬드 오픈 프레임(내부 투명!)
    pts = [(cx, cy - 6), (cx + 6, cy), (cx, cy + 6), (cx - 6, cy)]
    for i in range(4):
        draw_line(c, pts[i][0], pts[i][1], pts[(i + 1) % 4][0], pts[(i + 1) % 4][1], gd.light if i in (0, 3) else gd.dark, thickness=1)
    # 코너 팁 강조
    for px_c, py_c in pts:
        set_px(c, px_c, py_c, gd.spec)
    # 내부에 떠있는 선명한 파란 룬 글리프
    draw_vline(c, cx, cy - 3, cy + 3, rn.spec)
    draw_line(c, cx, cy - 3, cx + 2, cy - 1, rn.light)
    draw_line(c, cx - 2, cy + 1, cx + 2, cy - 1, rn.light)
    set_px(c, cx, cy, (255, 255, 255, 255))
    out = _finish(c, rn.outline)
    out = overlay_element(out, "rune", intensity=0.65, seed=29)
    return out


def _staff_shadow() -> Image.Image:
    """암영 지팡이: 흑요석-자정빛 초승달 헤드 + 밝은 라벤더 외곽 림 + 붉은-자홍 마안 오브."""
    sh = R["shadow_silk"]
    ae = R["aether"]
    c = new_canvas(SIZE)
    _draw_staff_shaft(c, sh, end_a=8, crooked=True)
    # 초승달(Crescent): 중심 (22, 9)
    cx, cy = 22, 9
    for y in range(3, 18):
        for x in range(14, 29):
            d_out = math.hypot(x - cx, y - cy)
            d_in = math.hypot(x - (cx + 1.6), y - (cy - 1.8))
            if d_out <= 5.8 and d_in >= 3.6:
                col = ae.spec if d_out >= 4.7 else (sh.light if d_in >= 4.2 else sh.base)
                set_px(c, x, y, col)
    # 붉은 마안 오브
    fill_circle(c, 22, 8, 2.1, R["bleed"].base)
    set_px(c, 21, 7, R["bleed"].spec)
    set_px(c, 22, 8, (40, 6, 18, 255))
    _edge_rim(c, R["obsidian"].spec, top_left_only=True)
    out = _finish(c, R["obsidian"].outline)
    out = overlay_element(out, "shadow", intensity=0.75, seed=31)
    return out


def _staff_aether() -> Image.Image:
    ae = R["aether"]
    gd = R["ancient_gold"]
    c = new_canvas(SIZE)
    _draw_staff_shaft(c, gd, end_a=8)
    cx, cy = 22, 9
    # 좌상단 / 우하단 대칭으로 펼쳐지는 황금-백색 천사 날개
    fill_polygon(c, ((18, 12), (12, 10), (11, 5), (15, 7), (19, 10)), gd.spec)
    fill_polygon(c, ((20, 14), (22, 19), (27, 19), (25, 14), (22, 12)), gd.light)
    draw_line(c, 11, 5, 15, 7, (255, 255, 255, 255))
    draw_line(c, 27, 19, 25, 14, gd.spec)
    # 중앙 빛나는 에테르 태양 오브
    fill_circle(c, cx, cy, 3.6, ae.base)
    fill_circle(c, cx - 1, cy - 1, 2.2, ae.light)
    set_px(c, cx - 1, cy - 1, (255, 255, 255, 255))
    set_px(c, cx, cy, (255, 255, 255, 255))
    out = _finish(c, ae.outline)
    out = overlay_element(out, "aether", intensity=0.95, seed=37)
    return out


def _staff_frostwyrm() -> Image.Image:
    """빙룡 지팡이: 얼음 뼈 마디 자루 + 입 크게 벌린 빙룡 해골 머리 + 강렬한 빙결 보주."""
    fi = R["frost_iron"]
    bn = R["bone"]
    ice = R["ice"]
    c = new_canvas(SIZE)
    # 척추 마디형 자루
    _draw_staff_shaft(c, bn, end_a=5, crooked=True)
    for lx, ly in ((8, 23), (11, 20), (14, 17)):
        set_px(c, lx - 1, ly, fi.light)
        set_px(c, lx + 1, ly, fi.dark)
    # 목덜미 & 길고 날카로운 뒤쪽 뿔 2개
    fill_polygon(c, ((14, 15), (15, 10), (19, 6), (21, 10), (18, 15)), fi.base)
    draw_line(c, 16, 9, 12, 4, bn.spec, thickness=2)  # 긴 뒷뿔
    draw_line(c, 19, 6, 17, 3, bn.light, thickness=1)  # 작은 위뿔
    # 날렵한 윗주둥이 (우상단으로)
    fill_polygon(c, ((18, 6), (25, 4), (28, 7), (20, 9)), fi.light)
    draw_line(c, 18, 6, 26, 4, fi.spec, thickness=1)
    set_px(c, 26, 8, bn.spec)  # 송곳니
    set_px(c, 23, 8, bn.light)
    # 벌어진 아랫턱 (어두운 입 내부 여백으로 명확히 분리!)
    fill_polygon(c, ((18, 13), (25, 16), (27, 14), (21, 12)), fi.dark)
    set_px(c, 25, 13, bn.spec)
    # 날카로운 빙룡 안광
    set_px(c, 20, 6, (255, 255, 255, 255))
    set_px(c, 21, 6, ice.spec)
    # 벌어진 입 사이의 눈부신 빙룡 보주 (주위 투명/어두운 틈 유지)
    fill_circle(c, 25, 10.5, 2.0, ice.base)
    set_px(c, 24, 10, (255, 255, 255, 255))
    set_px(c, 25, 9, ice.spec)

    out = _finish(c, fi.outline)
    out = overlay_element(out, "frost", intensity=0.85, seed=41)
    return out


# ---------------------------------------------------------------------------
# 1.2 도구 (pickaxe 9, hoe 1, fishing_rod 2 = 12)
# ---------------------------------------------------------------------------


def _draw_pickaxe(
    head_ramp: MaterialRamp,
    haft_ramp: MaterialRamp,
    *,
    tier: str = "iron",
    dark_material: bool = False,
    gem_ramp: MaterialRamp | None = None,
    element: str | None = None,
    seed: int = 1,
) -> Image.Image:
    c = new_canvas(SIZE)
    # 대각선 곡괭이 자루 (5, 27) → (22, 10)
    for y in range(3, SIZE - 3):
        for x in range(3, SIZE - 3):
            a, p = _diag_ap(x, y)
            if -21 <= a <= 13 and abs(p) <= 1:
                set_px(c, x, y, haft_ramp.light if p < 0 else (haft_ramp.base if p == 0 else haft_ramp.dark))
    set_px(c, 5, 27, haft_ramp.dark)

    # 곡선 곡괭이 머리: 중앙 (21, 10), 좌상단 팁과 우하단 팁이 우하향으로 휘어짐
    thickness = 1.6
    span = 9.0
    if tier == "wood":
        thickness = 1.4
        span = 8.0
    elif tier == "stone":
        thickness = 2.0
        span = 8.5
    elif tier in ("frost", "obsidian", "aether"):
        thickness = 2.0
        span = 9.8

    for t_i in range(-20, 21):
        u = t_i / 20.0  # -1..+1
        # 곡선: 중앙(20.5, 10.5) → 좌상(11, 5) / 우하(26, 20)
        cx = 20.5 + u * span * 0.78 - (u * u) * 2.4
        cy = 10.5 + u * span * 0.78 + (u * u) * 2.4
        r = thickness * (1.0 - 0.55 * abs(u))
        if tier == "stone":
            r = thickness * (1.0 - 0.30 * abs(u))
        ix, iy = int(round(cx)), int(round(cy))
        col = head_ramp.spec if (u < 0.0 and abs(u) > 0.2) else (head_ramp.light if u <= 0.1 else (head_ramp.base if u < 0.7 else head_ramp.dark))
        fill_circle(c, ix, iy, max(0.7, r), col)

    # 중앙 소켓 & 티어별 특징 장식
    if tier in ("wood", "stone"):
        draw_line(c, 19, 10, 22, 13, R["parchment"].light, thickness=1)
        draw_line(c, 21, 8, 18, 11, R["parchment"].dark, thickness=1)
    elif tier == "bronze":
        fill_circle(c, 20, 11, 2.3, R["gold"].base)
        set_px(c, 19, 10, R["gold"].spec)
    elif tier == "silver":
        fill_circle(c, 20, 11, 2.0, R["gold"].light)
        set_px(c, 23, 8, (255, 255, 255, 255))
    elif tier == "frost":
        # 고드름 이빨 아래로
        set_px(c, 15, 9, R["ice"].spec)
        set_px(c, 24, 17, R["ice"].light)
        set_px(c, 23, 18, R["ice"].base)
    elif tier == "obsidian":
        # 뾰족한 상단 등 가시 & 밝은 보라 림
        fill_polygon(c, ((21, 9), (26, 4), (23, 11)), head_ramp.spec)
        _edge_rim(c, head_ramp.spec, top_left_only=True)
    elif tier == "aether":
        fill_polygon(c, ((21, 9), (26, 4), (23, 11)), R["gold"].spec)
        set_px(c, 11, 7, R["crystal"].spec)
        set_px(c, 25, 21, R["crystal"].spec)
    elif tier == "copper":
        fill_circle(c, 20, 11, 2.0, R["copper"].dark)
        set_px(c, 19, 10, R["copper"].spec)

    if tier != "wood" and tier != "stone":
        # 뾰족한 날 하단-우측 끝점 강조
        set_px(c, 26, 20, head_ramp.spec if dark_material else head_ramp.light)
        set_px(c, 11, 6, head_ramp.spec)

    out = _finish(c, head_ramp.outline)
    if gem_ramp is not None:
        out = overlay_gem(out, 20, 11, gem_ramp, radius=1)
    if element is not None:
        out = overlay_element(out, element, intensity=0.75, seed=seed)
    return out


def _tool_hoe() -> Image.Image:
    """괭이: 대각선 나무 자루 + 우측 아래로 꺾여 떨어지는 납작한 쇠 괭이날."""
    wd = R["wood"]
    ir = R["iron"]
    c = new_canvas(SIZE)
    for y in range(3, SIZE - 3):
        for x in range(3, SIZE - 3):
            a, p = _diag_ap(x, y)
            if -21 <= a <= 11 and abs(p) <= 1:
                set_px(c, x, y, wd.light if p < 0 else (wd.base if p == 0 else wd.dark))
    # 청동 페룰 칼라
    fill_circle(c, 21, 10, 2.0, R["bronze"].base)
    set_px(c, 20, 9, R["bronze"].spec)
    # 납작하고 꺾인 철제 괭이날 (오른쪽 아래로 넓게 퍼진 삽날)
    fill_polygon(c, ((20, 8), (24, 9), (28, 17), (26, 20), (21, 14)), ir.base)
    draw_line(c, 20, 8, 24, 9, ir.spec, thickness=1)
    draw_line(c, 24, 9, 28, 17, ir.light, thickness=1)
    draw_line(c, 28, 17, 26, 20, ir.spec, thickness=1)
    # 흙 살짝 묻은 끝날
    set_px(c, 26, 19, R["dirt"].base)
    set_px(c, 25, 18, R["dirt"].dark)
    return _finish(c, wd.outline)


def _tool_fishing_rod(*, crystal: bool = False) -> Image.Image:
    """낚싯대: 좌하단→상단→우측으로 크게 휘어진 낚싯대 + 릴 + 수직 낚싯줄 + 찌/크리스탈 루어."""
    rod_r = R["crystal"] if crystal else R["wood"]
    reel_r = R["gold"] if crystal else R["iron"]
    line_col = R["crystal"].spec if crystal else R["cloth"].light
    c = new_canvas(SIZE)

    # 활처럼 휜 대나무/수정 낚싯대 베지어: P0=(5,26), P1=(10,4), P2=(25,7)
    p0, p1, p2 = (5.0, 26.0), (10.0, 3.5), (25.0, 7.0)
    for i in range(42):
        t = i / 41.0
        mt = 1.0 - t
        bx = mt * mt * p0[0] + 2.0 * mt * t * p1[0] + t * t * p2[0]
        by = mt * mt * p0[1] + 2.0 * mt * t * p1[1] + t * t * p2[1]
        r = 1.4 if t < 0.2 else (1.0 if t < 0.6 else 0.7)
        col = rod_r.light if (t > 0.3 and i % 3 != 0) else (rod_r.spec if crystal and i % 4 == 0 else rod_r.base)
        fill_circle(c, bx, by, r, col)
    # 코르크/금속 손잡이 + 릴
    draw_line(c, 5, 26, 7, 21, R["leather"].base if not crystal else R["aether"].base, thickness=2)
    fill_circle(c, 10, 22, 2.1, reel_r.base)
    set_px(c, 9, 21, reel_r.spec)
    # 수직 낚싯줄 (25, 7) → (25, 19)
    draw_vline(c, 25, 8, 19, line_col)
    if crystal:
        # 빛나는 다이아몬드 크리스탈 미끼 + 반짝이
        fill_diamond(c, 25, 22, 2.8, 3.5, R["crystal"].base)
        set_px(c, 24, 21, (255, 255, 255, 255))
        set_px(c, 25, 21, R["crystal"].spec)
        _soft_sparkle(c, 25, 22, (255, 255, 255, 255), (140, 240, 250, 180))
    else:
        # 빨강/하양 둥근 찌(bobber) + 아래 작은 은색 바늘
        fill_circle(c, 25, 20, 2.4, R["ruby"].base)
        draw_hline(c, 23, 27, 20, R["silk"].light)
        set_px(c, 24, 19, R["ruby"].spec)
        draw_vline(c, 25, 23, 26, R["silver"].light)
        set_px(c, 24, 26, R["silver"].spec)
        set_px(c, 23, 25, R["silver"].light)

    return _finish(c, rod_r.outline)


# ---------------------------------------------------------------------------
# 1.3 방어구 — 갑옷 (armor, slot=body, 10)
# ---------------------------------------------------------------------------


def _draw_body_armor(
    ramp: MaterialRamp,
    trim_ramp: MaterialRamp,
    *,
    style: str = "plate",
    dark_material: bool = False,
    gem_ramp: MaterialRamp | None = None,
    element: str | None = None,
    seed: int = 1,
) -> Image.Image:
    half = new_canvas(SIZE)
    # 왼쪽 절반만 그린 후 mirror_x(fold_left_to_right=True)로 완벽 좌우 대칭!
    # 몸통 흉갑 (중갑은 허리가 살짝 조여지는 V-테이퍼 실루엣!)
    body_pts = [(9, 7), (15, 7), (15, 25), (10, 25), (10, 18), (9, 12)]
    if style == "leather":
        body_pts = [(10, 7), (15, 7), (15, 25), (9, 25), (9, 16)]
    elif style == "hunter":
        # 아래로 살짝 퍼지는 레인저 튜닉 스커트
        body_pts = [(10, 7), (15, 7), (15, 26), (7, 26), (9, 18), (10, 12)]
    elif style == "bronze":
        # 하단에 스커트 탭(pteruges)
        body_pts = [(9, 7), (15, 7), (15, 24), (9, 25), (10, 18)]
    elif style == "frost_beast":
        # 두꺼운 설수 외투
        body_pts = [(9, 7), (15, 7), (15, 26), (8, 26), (8, 17)]
    fill_polygon(half, body_pts, ramp.base)

    # 목 파임 (transparent U-neck cutout!)
    for y in range(6, 10):
        for x in range(12, 16):
            if y - 6 + (15 - x) <= 3:
                set_px(half, x, y, (0, 0, 0, 0))

    # 어깨 견갑 (Pauldrons)
    if style in ("leather", "hunter"):
        fill_ellipse(half, 8, 11, 3.2, 3.6, ramp.base)
    elif style == "copper":
        # 둥근 리벳형 구리 어깨판
        fill_ellipse(half, 7.6, 11.2, 3.6, 3.8, ramp.base)
    elif style == "bronze":
        # 각진 고전 로마/그리스풍 청동 견갑 릿지 (과한 뿔 느낌 완화!)
        fill_polygon(half, ((11, 7), (6, 6), (4, 9), (4, 14), (10, 15)), ramp.base)
        fill_polygon(half, ((10, 7), (6, 5), (4, 8), (6, 9)), ramp.light)
    elif style == "obsidian":
        fill_polygon(half, ((11, 7), (6, 8), (4, 14), (10, 15)), ramp.base)
        fill_polygon(half, ((8, 8), (4, 5), (5, 11)), ramp.light)
    elif style == "crystal":
        fill_polygon(half, ((11, 7), (5, 7), (4, 12), (8, 16), (11, 14)), ramp.light)
    elif style == "aether":
        fill_polygon(half, ((11, 7), (5, 7), (4, 13), (10, 15)), ramp.base)
        fill_polygon(half, ((7, 8), (4, 5), (4, 9), (8, 11)), R["gold"].spec)
    else:
        fill_polygon(half, ((11, 7), (5, 8), (4, 14), (10, 15)), ramp.base)

    sym = mirror_x(half, fold_left_to_right=True)
    # 설수 외투는 흰 모피 칼라와 강하게 대비되도록 몸통을 한 톤 깊은 빙청색으로 음영!
    body_ramp = R["ice"] if style == "frost_beast" else ramp
    shaded = _shade_symmetric(sym, body_ramp, is_dark=dark_material, contrast=1.12)

    # 스타일별 장식/트림/벨트/퍼 덧그리기
    if style == "leather":
        draw_line(shaded, 13, 10, 15, 14, trim_ramp.dark)
        draw_line(shaded, 18, 10, 16, 14, trim_ramp.dark)
        draw_hline(shaded, 9, 22, 19, trim_ramp.dark)
        draw_hline(shaded, 9, 22, 20, trim_ramp.base)
        fill_rect(shaded, 14, 19, 17, 20, R["bronze"].light)
        set_px(shaded, 15, 19, R["bronze"].spec)
    elif style == "hunter":
        draw_line(shaded, 10, 9, 21, 20, R["leather"].base, thickness=2)
        draw_line(shaded, 10, 8, 20, 18, R["leather"].light, thickness=1)
        draw_hline(shaded, 8, 23, 19, R["leather"].dark)
        fill_rect(shaded, 14, 19, 17, 20, R["gold"].light)
        draw_hline(shaded, 7, 24, 25, R["hunter"].spec)
    elif style == "copper":
        # 간단한 리벳 밴드 흉갑 + 따뜻한 테라코타-살몬 리벳 점
        draw_hline(shaded, 10, 21, 12, ramp.dark)
        draw_hline(shaded, 10, 21, 13, ramp.light)
        draw_hline(shaded, 10, 21, 19, R["leather"].dark)
        fill_rect(shaded, 14, 18, 17, 20, ramp.light)
        set_px(shaded, 15, 19, ramp.spec)
        for rx, ry in ((7, 11), (24, 11), (11, 13), (15, 13), (20, 13), (11, 16), (20, 16)):
            set_px(shaded, rx, ry, ramp.spec)
    elif style == "bronze":
        # 중앙 수직 흉부 용골 + 어두운 가죽 벨트/황동 버클 + 각진 스커트 테셋
        draw_line(shaded, 6, 6, 9, 8, trim_ramp.spec)
        draw_line(shaded, 25, 6, 22, 8, trim_ramp.light)
        draw_vline(shaded, 15, 9, 18, trim_ramp.spec)
        draw_vline(shaded, 16, 9, 18, ramp.dark)
        draw_hline(shaded, 10, 21, 19, R["leather"].outline)
        draw_hline(shaded, 10, 21, 20, R["leather"].dark)
        fill_rect(shaded, 14, 19, 17, 21, trim_ramp.light)
        set_px(shaded, 15, 19, trim_ramp.spec)
        for sx in (11, 15, 20):
            draw_vline(shaded, sx, 22, 24, ramp.outline)
    elif style == "iron":
        draw_hline(shaded, 12, 19, 9, trim_ramp.spec)
        draw_vline(shaded, 15, 10, 24, trim_ramp.dark)
        draw_hline(shaded, 10, 21, 19, R["leather"].dark)
        fill_rect(shaded, 14, 19, 17, 20, trim_ramp.spec)
        for rx, ry in ((6, 12), (25, 12), (12, 14), (19, 14)):
            set_px(shaded, rx, ry, trim_ramp.spec)
    elif style == "silver":
        draw_line(shaded, 12, 11, 15, 16, trim_ramp.spec)
        draw_line(shaded, 19, 11, 16, 16, trim_ramp.light)
        draw_vline(shaded, 15, 11, 24, trim_ramp.light)
        draw_hline(shaded, 10, 21, 19, trim_ramp.base)
        set_px(shaded, 11, 11, (255, 255, 255, 255))
    elif style == "frost_beast":
        snow = R["snow"]
        # 어두운 청색 몸통 위에서 순백 모피 칼라와 밑단이 선명하게 분리!
        fill_rect(shaded, 9, 11, 22, 23, R["frost_iron"].dark)
        fill_rect(shaded, 9, 11, 15, 22, R["ice"].dark)
        fill_ellipse(shaded, 15.5, 9, 7.8, 3.0, snow.base)
        fill_ellipse(shaded, 14.5, 8, 5.8, 1.8, snow.spec)
        draw_hline(shaded, 8, 23, 24, snow.light)
        draw_hline(shaded, 8, 23, 25, snow.base)
        draw_hline(shaded, 8, 23, 26, snow.dark)
        draw_vline(shaded, 15, 12, 23, R["leather"].dark)
        for ty in (15, 19):
            draw_hline(shaded, 13, 18, ty, R["bone"].light)
            set_px(shaded, 14, ty, R["bone"].spec)
    elif style == "obsidian":
        _edge_rim(shaded, R["obsidian"].spec, top_left_only=True)
        draw_line(shaded, 11, 13, 15, 16, R["aether"].light)
        draw_line(shaded, 20, 13, 16, 16, R["aether"].base)
        draw_hline(shaded, 10, 21, 20, R["obsidian"].spec)
    elif style == "crystal":
        draw_line(shaded, 10, 10, 15, 15, (255, 255, 255, 255))
        draw_line(shaded, 21, 10, 16, 15, R["crystal"].spec)
        draw_hline(shaded, 10, 21, 19, R["crystal"].spec)
    elif style == "aether":
        draw_line(shaded, 11, 10, 15, 15, R["gold"].spec)
        draw_line(shaded, 20, 10, 16, 15, R["gold"].light)
        draw_hline(shaded, 10, 21, 19, R["gold"].base)
        draw_vline(shaded, 15, 16, 24, R["gold"].light)

    out = _finish(shaded, ramp.outline)
    if gem_ramp is not None:
        out = overlay_gem(out, 15, 14, gem_ramp, radius=2)
    if element is not None:
        out = overlay_element(out, element, intensity=0.65, seed=seed)
    return out


# ---------------------------------------------------------------------------
# 1.3 방어구 — 장화 (armor, slot=boots, 10)
# ---------------------------------------------------------------------------


def _draw_single_boot(
    c: Image.Image,
    x0: int,
    y0: int,
    ramp: MaterialRamp,
    trim_ramp: MaterialRamp,
    *,
    fur_cuff: bool = False,
    spiked: bool = False,
    winged: bool = False,
    is_dark: bool = False,
    is_back: bool = False,
    boot_style: str = "standard",
) -> None:
    """3/4 우향 장화 1짝. `(x0, y0)`은 발목 상단 왼쪽 기준."""
    # 발목 기둥 + 앞코 발등
    pts = [
        (x0, y0), (x0 + 5, y0), (x0 + 5, y0 + 8),
        (x0 + 9, y0 + 10), (x0 + 9, y0 + 13), (x0, y0 + 13),
    ]
    base_col = ramp.dark if is_back else ramp.base
    hi_col = ramp.base if is_back else ramp.light
    sp_col = ramp.light if is_back else ramp.spec
    fill_polygon(c, pts, base_col)
    # 좌상단 하이라이트 면
    fill_polygon(c, [(x0, y0), (x0 + 3, y0), (x0 + 3, y0 + 9), (x0 + 6, y0 + 11), (x0, y0 + 11)], hi_col)
    set_px(c, x0 + 1, y0 + 3, sp_col)
    set_px(c, x0 + 6, y0 + 10, sp_col)
    # 어두운 밑창 (sole)
    draw_hline(c, x0, x0 + 9, y0 + 13, ramp.outline)
    draw_hline(c, x0, x0 + 9, y0 + 12, ramp.dark)
    # 발목 접힘/커프
    if fur_cuff:
        fill_rect(c, x0 - 1, y0 - 1, x0 + 6, y0 + 2, R["snow"].light if not is_back else R["snow"].base)
        draw_hline(c, x0 - 1, x0 + 6, y0 - 1, R["snow"].spec if not is_back else R["snow"].light)
    elif boot_style == "copper":
        # 구리 장화: 단순 리벳 접힘 커프 + 발목 리벳 밴드
        fill_rect(c, x0 - 1, y0, x0 + 6, y0 + 2, ramp.light if not is_back else ramp.base)
        draw_hline(c, x0 - 1, x0 + 6, y0, ramp.spec if not is_back else ramp.light)
        draw_hline(c, x0 - 1, x0 + 6, y0 + 2, ramp.outline)
        set_px(c, x0 + 1, y0 + 1, ramp.spec if not is_back else ramp.light)
        set_px(c, x0 + 4, y0 + 1, ramp.spec if not is_back else ramp.light)
        draw_hline(c, x0, x0 + 5, y0 + 7, ramp.dark)
        set_px(c, x0 + 2, y0 + 7, ramp.spec if not is_back else ramp.light)
    elif boot_style == "bronze":
        # 청동 정강이 받이: 짙은 가죽 롤드 커프 + 정면 중앙 황동 무릎 가드 아치 + 가죽 스트랩 & 버클
        l_col = R["leather"].base if not is_back else R["leather"].dark
        fill_rect(c, x0 - 1, y0, x0 + 6, y0 + 2, l_col)
        draw_hline(c, x0 - 1, x0 + 6, y0, R["leather"].light if not is_back else R["leather"].base)
        fill_rect(c, x0 + 1, y0 - 1, x0 + 4, y0 + 1, ramp.light if not is_back else ramp.base)
        draw_hline(c, x0 + 1, x0 + 3, y0 - 1, trim_ramp.spec if not is_back else trim_ramp.light)
        draw_hline(c, x0, x0 + 5, y0 + 7, R["leather"].outline)
        fill_rect(c, x0 + 2, y0 + 6, x0 + 4, y0 + 8, trim_ramp.light if not is_back else trim_ramp.base)
        set_px(c, x0 + 3, y0 + 7, trim_ramp.spec if not is_back else trim_ramp.light)
    else:
        fill_rect(c, x0 - 1, y0, x0 + 6, y0 + 2, trim_ramp.light if not is_back else trim_ramp.dark)
        draw_hline(c, x0 - 1, x0 + 6, y0, trim_ramp.spec if not is_back else trim_ramp.base)
    if spiked:
        fill_polygon(c, ((x0 + 5, y0 + 2), (x0 + 8, y0 - 1), (x0 + 6, y0 + 5)), R["obsidian"].spec)
    if winged:
        fill_polygon(c, ((x0 + 1, y0 + 4), (x0 - 2, y0 + 1), (x0 - 1, y0 + 6)), R["gold"].spec)
    if is_dark:
        draw_vline(c, x0, y0 + 2, y0 + 11, ramp.spec)
        draw_hline(c, x0 + 4, x0 + 8, y0 + 10, ramp.spec)


def _draw_boots_pair(
    ramp: MaterialRamp,
    trim_ramp: MaterialRamp,
    *,
    fur_cuff: bool = False,
    spiked: bool = False,
    winged: bool = False,
    is_dark: bool = False,
    gem_ramp: MaterialRamp | None = None,
    boot_style: str = "standard",
) -> Image.Image:
    # 뒤쪽 장화와 앞쪽 장화 사이에 선명한 1px 윤곽선 분리를 두어 한 쌍으로 즉각 식별되게 함
    back = new_canvas(SIZE)
    _draw_single_boot(
        back, 5, 7, ramp, trim_ramp,
        fur_cuff=fur_cuff, spiked=spiked, winged=winged, is_dark=is_dark, is_back=True, boot_style=boot_style,
    )
    back = apply_outline(back, ramp.outline)

    front = new_canvas(SIZE)
    _draw_single_boot(
        front, 16, 12, ramp, trim_ramp,
        fur_cuff=fur_cuff, spiked=spiked, winged=winged, is_dark=is_dark, is_back=False, boot_style=boot_style,
    )
    front = apply_outline(front, ramp.outline)

    merged = stamp_overlay(back, front)
    out = _clamp_canvas(merged)
    if gem_ramp is not None:
        out = overlay_gem(out, 19, 18, gem_ramp, radius=1)
    return out


# ---------------------------------------------------------------------------
# 1.3 방어구 — 투구 / 두건 / 왕관 (armor, slot=head, 11)
# ---------------------------------------------------------------------------


def _draw_head_helm(
    ramp: MaterialRamp,
    trim_ramp: MaterialRamp,
    *,
    style: str = "knight",
    dark_material: bool = False,
    eye_glow: RGBA | None = None,
    gem_ramp: MaterialRamp | None = None,
) -> Image.Image:
    half = new_canvas(SIZE)
    if style == "leather":
        fill_polygon(half, ((15, 6), (10, 7), (7, 13), (7, 21), (10, 23), (12, 18), (15, 16)), ramp.base)
    elif style == "hood":
        fill_polygon(half, ((15, 4), (10, 8), (6, 15), (6, 25), (15, 25)), ramp.base)
        fill_polygon(half, ((15, 12), (10, 14), (10, 21), (15, 21)), (0, 0, 0, 0))
    elif style == "frost_beast":
        fill_polygon(half, ((15, 7), (9, 8), (6, 15), (7, 24), (15, 24)), ramp.base)
        fill_polygon(half, ((15, 14), (11, 15), (11, 21), (15, 21)), (0, 0, 0, 0))
    elif style == "bronze":
        fill_polygon(half, ((15, 4), (12, 5), (12, 8), (15, 8)), R["ruby"].base)
        fill_polygon(half, ((15, 8), (9, 9), (7, 14), (8, 22), (12, 25), (14, 18), (15, 18)), ramp.base)
        fill_rect(half, 10, 15, 14, 16, (0, 0, 0, 0))
    elif style == "obsidian":
        # 날렵하게 좁아지는 턱선 + 좌우 바깥으로 사납게 뻗은 곡선 용뿔!
        fill_polygon(half, ((15, 8), (9, 9), (7, 15), (8, 21), (12, 25), (15, 26)), ramp.base)
        fill_polygon(half, ((9, 12), (5, 9), (4, 4), (7, 6), (11, 10)), ramp.light)
    elif style == "crystal":
        fill_polygon(half, ((15, 6), (9, 8), (7, 14), (8, 21), (12, 25), (15, 26)), ramp.base)
        fill_polygon(half, ((10, 9), (5, 5), (8, 12)), ramp.spec)
    elif style == "aether":
        # 중앙 기사 볏 + 바깥쪽으로 우아하게 뻗은 천사 날개!
        fill_polygon(half, ((15, 4), (13, 6), (15, 9)), R["gold"].spec)
        fill_polygon(half, ((15, 6), (9, 8), (8, 15), (8, 21), (12, 25), (15, 26)), ramp.base)
        fill_polygon(half, ((9, 13), (5, 10), (4, 5), (8, 8), (10, 12)), R["gold"].spec)
    else:
        # copper / iron / silver — 턱을 깎아 입체감 있는 기사 투구 실루엣
        fill_polygon(half, ((15, 6), (9, 8), (7, 14), (8, 21), (12, 25), (15, 26)), ramp.base)

    sym = mirror_x(half, fold_left_to_right=True)
    shaded = _shade_symmetric(sym, ramp, is_dark=dark_material, contrast=1.14)

    if style == "hood":
        fill_polygon(shaded, ((10, 14), (15, 12), (21, 14), (21, 21), (10, 21)), R["hunter"].outline)
        draw_hline(shaded, 7, 24, 23, R["leather"].base)
        draw_hline(shaded, 7, 24, 24, R["leather"].dark)
    elif style == "frost_beast":
        snow = R["snow"]
        fill_rect(shaded, 10, 14, 21, 21, (16, 24, 42, 255))
        draw_hline(shaded, 9, 22, 13, snow.spec)
        draw_hline(shaded, 9, 22, 14, snow.light)
        draw_vline(shaded, 9, 14, 22, snow.light)
        draw_vline(shaded, 10, 14, 22, snow.base)
        draw_vline(shaded, 21, 14, 22, snow.base)
        draw_vline(shaded, 22, 14, 22, snow.dark)
        # 부드럽게 바깥으로 휜 상아 뼈 뿔 1쌍
        draw_line(shaded, 9, 9, 6, 7, R["bone"].light, thickness=2)
        draw_line(shaded, 6, 7, 4, 4, R["bone"].spec, thickness=1)
        draw_line(shaded, 22, 9, 25, 7, R["bone"].base, thickness=2)
        draw_line(shaded, 25, 7, 27, 4, R["bone"].light, thickness=1)
    elif style == "leather":
        draw_hline(shaded, 8, 23, 12, trim_ramp.dark)
        set_px(shaded, 10, 12, R["bronze"].spec)
        set_px(shaded, 21, 12, R["bronze"].light)
    elif style == "copper":
        draw_hline(shaded, 8, 23, 14, trim_ramp.dark)
        draw_vline(shaded, 15, 14, 22, trim_ramp.light)
        draw_hline(shaded, 9, 13, 16, ramp.outline)
        draw_hline(shaded, 18, 22, 16, ramp.outline)
    elif style == "bronze":
        fill_polygon(shaded, ((13, 4), (18, 4), (19, 8), (12, 8)), R["ruby"].base)
        draw_hline(shaded, 13, 17, 4, R["ruby"].light)
        # 짙은 T자 바이저 개구부
        deep = (26, 16, 12, 255)
        draw_hline(shaded, 10, 13, 15, deep)
        draw_hline(shaded, 18, 21, 15, deep)
        draw_vline(shaded, 15, 15, 24, deep)
    elif style in ("knight", "silver"):
        # 살짝 V자로 찌푸린 매서운 기사 바이저 슬릿!
        draw_line(shaded, 9, 15, 14, 16, ramp.outline, thickness=2)
        draw_line(shaded, 22, 15, 17, 16, ramp.outline, thickness=2)
        draw_vline(shaded, 15, 7, 14, trim_ramp.spec)
        draw_vline(shaded, 15, 17, 24, trim_ramp.light)
        for hx, hy in ((11, 20), (11, 22), (20, 20), (20, 22)):
            set_px(shaded, hx, hy, ramp.outline)
        if style == "silver":
            draw_hline(shaded, 9, 22, 12, R["gold"].light)
    elif style == "obsidian":
        _edge_rim(shaded, R["obsidian"].spec, top_left_only=True)
        # 날카로운 V자 다크 바이저 + 강렬한 좁은 마젠타 안광
        draw_line(shaded, 9, 15, 14, 17, (22, 10, 40, 255), thickness=2)
        draw_line(shaded, 22, 15, 17, 17, (22, 10, 40, 255), thickness=2)
        if eye_glow is not None:
            draw_line(shaded, 10, 16, 13, 17, eye_glow)
            draw_line(shaded, 21, 16, 18, 17, eye_glow)
    elif style == "crystal":
        draw_line(shaded, 9, 15, 14, 17, R["crystal"].outline, thickness=2)
        draw_line(shaded, 22, 15, 17, 17, R["crystal"].outline, thickness=2)
        draw_line(shaded, 15, 6, 15, 14, (255, 255, 255, 255))
    elif style == "aether":
        draw_line(shaded, 9, 15, 14, 16, R["void"].outline, thickness=2)
        draw_line(shaded, 22, 15, 17, 16, R["void"].outline, thickness=2)
        draw_vline(shaded, 15, 6, 15, R["gold"].spec)
        if eye_glow is not None:
            draw_hline(shaded, 10, 13, 15, eye_glow)
            draw_hline(shaded, 18, 21, 15, eye_glow)

    out = _finish(shaded, ramp.outline)
    if gem_ramp is not None:
        out = overlay_gem(out, 15, 11, gem_ramp, radius=1)
    return out


def _helm_golden_crown() -> Image.Image:
    """황금 왕관: 5개 뾰족한 금관 첨탑 + 내부 진홍 벨벳 + 루비/사파이어/에메랄드 보석."""
    gd = R["gold"]
    ag = R["ancient_gold"]
    c = new_canvas(SIZE)
    # 뒤쪽 진홍 벨벳 쿠션
    fill_ellipse(c, 15.5, 15, 8.5, 4.5, R["ruby"].dark)
    fill_ellipse(c, 15.5, 14, 7.0, 3.0, R["blood"].base)
    # 금관 밴드 + 5개 스파이어
    pts = [
        (5, 22), (5, 12), (9, 16), (11, 9), (14, 15),
        (16, 7), (18, 15), (21, 9), (23, 16), (26, 12), (26, 22),
    ]
    fill_polygon(c, pts, gd.base)
    # 좌상단 하이라이트 / 하단 암부 베벨
    draw_hline(c, 6, 25, 21, ag.dark)
    draw_hline(c, 6, 25, 20, gd.dark)
    draw_hline(c, 6, 25, 17, gd.light)
    draw_line(c, 5, 12, 9, 16, gd.spec)
    draw_line(c, 11, 9, 14, 15, gd.spec)
    draw_line(c, 16, 7, 14, 15, gd.spec)
    # 꼭대기 진주/황금 구체
    for tx, ty in ((5, 11), (11, 8), (16, 6), (21, 8), (26, 11)):
        fill_circle(c, tx, ty, 1.0, gd.spec)
    # 보석 3종(루비 중앙, 에메랄드 좌, 사파이어 우)
    fill_diamond(c, 16, 18, 1.5, 1.5, R["ruby"].base)
    set_px(c, 15, 17, R["ruby"].spec)
    fill_diamond(c, 10, 18, 1.2, 1.2, R["emerald"].light)
    fill_diamond(c, 21, 18, 1.2, 1.2, R["sapphire"].light)
    return _finish(c, gd.outline)


# ---------------------------------------------------------------------------
# 1.4 보조장비 (shield 6, quiver 4, grimoire 4, cloak 1 = 15)
# ---------------------------------------------------------------------------


def _draw_shield(
    ramp: MaterialRamp,
    trim_ramp: MaterialRamp,
    *,
    style: str = "heater",
    dark_material: bool = False,
    element: str | None = None,
    seed: int = 1,
) -> Image.Image:
    half = new_canvas(SIZE)
    if style in ("wood", "bronze"):
        fill_circle(half, 15.5, 15.5, 10.5, ramp.base)
    elif style == "obsidian":
        fill_polygon(half, ((15, 5), (8, 7), (6, 14), (9, 22), (15, 27)), ramp.base)
        fill_polygon(half, ((7, 10), (4, 8), (6, 14)), ramp.light)
        fill_polygon(half, ((8, 20), (5, 22), (10, 23)), ramp.light)
    elif style == "frost":
        fill_polygon(half, ((15, 5), (8, 7), (6, 14), (9, 22), (15, 27)), ramp.base)
    elif style == "aether":
        # 안쪽 본체는 날렵한 카이트, 바깥쪽으로 웅장하게 뻗은 황금 날개!
        fill_polygon(half, ((15, 6), (9, 8), (8, 15), (10, 22), (15, 27)), ramp.base)
        fill_polygon(half, ((8, 10), (4, 5), (4, 12), (7, 15)), R["gold"].spec)
        fill_polygon(half, ((7, 14), (4, 15), (8, 18)), R["gold"].light)
    else:
        fill_polygon(half, ((15, 5), (7, 7), (7, 15), (10, 23), (15, 27)), ramp.base)

    sym = mirror_x(half, fold_left_to_right=True)
    shaded = _shade_symmetric(sym, ramp, is_dark=dark_material, contrast=1.12)

    if style == "wood":
        for sx in (11, 15, 20):
            draw_vline(shaded, sx, 7, 24, ramp.outline)
        for y in range(4, 28):
            for x in range(4, 28):
                d = math.hypot(x - 15.5, y - 15.5)
                if 8.9 <= d <= 10.6:
                    set_px(shaded, x, y, trim_ramp.light if x < 16 and y < 16 else trim_ramp.dark)
        fill_circle(shaded, 15.5, 15.5, 3.0, trim_ramp.base)
        set_px(shaded, 14, 14, trim_ramp.spec)
    elif style == "bronze":
        for y in range(4, 28):
            for x in range(4, 28):
                d = math.hypot(x - 15.5, y - 15.5)
                if 9.0 <= d <= 10.6 or 5.8 <= d <= 6.6:
                    set_px(shaded, x, y, trim_ramp.spec if x < 16 and y < 16 else trim_ramp.dark)
        fill_circle(shaded, 15.5, 15.5, 3.2, R["gold"].base)
        set_px(shaded, 14, 14, R["gold"].spec)
    elif style == "heater":
        fill_polygon(shaded, ((15, 8), (22, 8), (22, 15), (15, 15)), ramp.dark)
        fill_polygon(shaded, ((9, 16), (15, 16), (15, 24), (11, 21)), ramp.dark)
        draw_hline(shaded, 8, 23, 7, trim_ramp.spec)
        draw_vline(shaded, 15, 7, 25, trim_ramp.light)
        fill_diamond(shaded, 15, 15, 2.8, 3.4, trim_ramp.base)
        set_px(shaded, 14, 14, trim_ramp.spec)
    elif style == "frost":
        cx, cy = 15, 15
        for ang_deg in range(0, 360, 60):
            ang = math.radians(ang_deg)
            ex = int(round(cx + math.cos(ang) * 6.0))
            ey = int(round(cy + math.sin(ang) * 6.0))
            draw_line(shaded, cx, cy, ex, ey, R["ice"].spec if ang_deg in (180, 240, 300) else R["ice"].light)
        fill_diamond(shaded, cx, cy, 2.2, 2.2, (255, 255, 255, 255))
    elif style == "obsidian":
        _edge_rim(shaded, R["obsidian"].spec, top_left_only=True)
        draw_line(shaded, 15, 8, 15, 24, R["aether"].light)
        draw_line(shaded, 10, 14, 21, 14, R["aether"].base)
        fill_diamond(shaded, 15, 14, 2.8, 3.5, R["void"].base)
        set_px(shaded, 14, 13, R["aether"].spec)
    elif style == "aether":
        draw_vline(shaded, 15, 8, 25, R["gold"].light)
        draw_hline(shaded, 10, 21, 14, R["gold"].light)
        fill_diamond(shaded, 15, 14, 2.8, 3.4, R["aether"].spec)
        set_px(shaded, 15, 14, (255, 255, 255, 255))

    out = _finish(shaded, ramp.outline)
    if element is not None:
        out = overlay_element(out, element, intensity=0.65, seed=seed)
    return out


def _draw_quiver(
    body_ramp: MaterialRamp,
    trim_ramp: MaterialRamp,
    feather_ramp: MaterialRamp,
    *,
    dark_material: bool = False,
    element: str | None = None,
    seed: int = 1,
) -> Image.Image:
    c = new_canvas(SIZE)
    # 상단 뒤로 깔끔하게 감기는 어깨 끈 (하단에 튀어나오던 부자연스러운 막대 제거!)
    draw_line(c, 8, 17, 7, 11, R["leather"].dark, thickness=1)
    draw_line(c, 7, 11, 12, 9, R["leather"].base, thickness=1)
    set_px(c, 10, 9, trim_ramp.light)

    # 화살 3개 (깃털 2톤 선명하게 분리)
    arrows = ((13, 13, 20, 5), (16, 15, 24, 7), (19, 17, 26, 11))
    for x0, y0, x1, y1 in arrows:
        draw_line(c, x0, y0, x1, y1, R["wood"].light, thickness=1)
        draw_line(c, x1, y1, x1 - 3, y1, feather_ramp.spec, thickness=1)
        draw_line(c, x1, y1, x1, y1 + 3, feather_ramp.light, thickness=1)
        set_px(c, x1 - 2, y1 + 1, feather_ramp.base)
        set_px(c, x1, y1, feather_ramp.spec)

    # 날렵한 대각선 화살통 몸통
    tube_pts = [(13, 12), (20, 18), (11, 27), (5, 21)]
    fill_polygon(c, tube_pts, body_ramp.base)
    fill_polygon(c, ((13, 12), (16, 15), (8, 24), (5, 21)), body_ramp.light)
    # 입구 림 밴드 + 장식 띠 + 바닥 캡
    draw_line(c, 13, 12, 20, 18, trim_ramp.spec, thickness=2)
    draw_line(c, 5, 21, 11, 27, trim_ramp.dark, thickness=2)
    draw_line(c, 9, 16, 16, 22, trim_ramp.base, thickness=1)
    # 정면 버클 스터드
    set_px(c, 12, 19, trim_ramp.spec)
    if dark_material:
        _edge_rim(c, body_ramp.spec, top_left_only=True)

    out = _finish(c, body_ramp.outline)
    if element is not None:
        out = overlay_element(out, element, intensity=0.65, seed=seed)
    return out


def _draw_grimoire(
    cover_ramp: MaterialRamp,
    trim_ramp: MaterialRamp,
    sigil_ramp: MaterialRamp,
    *,
    sigil: str = "diamond",
    element: str | None = None,
    seed: int = 1,
) -> Image.Image:
    c = new_canvas(SIZE)
    # 깔끔하게 정렬된 3/4 마도서 (cover와 page block이 수평·수직 축을 정확히 공유!)
    # 하단 + 우측 크림색 종이 단면 (두께 3px)
    fill_rect(c, 7, 23, 25, 26, R["parchment"].base)
    draw_hline(c, 8, 24, 24, R["parchment"].light)
    draw_hline(c, 8, 24, 26, R["parchment"].dark)
    fill_rect(c, 23, 7, 25, 25, R["parchment"].light)
    draw_vline(c, 25, 8, 25, R["parchment"].dark)
    # 왼쪽 둥근 책등(Spine)
    fill_rect(c, 5, 6, 8, 25, cover_ramp.dark)
    draw_vline(c, 5, 7, 24, cover_ramp.light)
    # 앞표지
    fill_rect(c, 8, 5, 23, 23, cover_ramp.base)
    fill_polygon(c, ((8, 5), (22, 5), (19, 13), (8, 17)), cover_ramp.light)
    # 금속 모서리 장식 + 책등 띠
    for bx, by in ((8, 5), (22, 5), (8, 22), (22, 22)):
        fill_rect(c, bx, by, bx + 1, by + 1, trim_ramp.spec)
    for by in (9, 18):
        draw_hline(c, 5, 8, by, trim_ramp.light)
    # 오른쪽 잠금 죔쇠(Clasp)
    fill_rect(c, 22, 12, 26, 16, trim_ramp.base)
    set_px(c, 23, 13, trim_ramp.spec)
    # 표지 중앙 고유 문양(Sigil)
    cx, cy = 15, 14
    if sigil == "amber":
        fill_diamond(c, cx, cy, 4.0, 5.0, sigil_ramp.base)
        fill_diamond(c, cx, cy - 1, 2.0, 2.5, sigil_ramp.spec)
    elif sigil == "rune":
        draw_vline(c, cx, cy - 5, cy + 5, sigil_ramp.spec)
        draw_line(c, cx - 3, cy - 2, cx + 3, cy + 2, sigil_ramp.light)
        draw_line(c, cx, cy - 5, cx + 3, cy - 1, sigil_ramp.spec)
        draw_line(c, cx, cy + 5, cx - 3, cy + 1, sigil_ramp.base)
    elif sigil == "crystal":
        fill_polygon(c, ((cx, cy - 5), (cx + 4, cy), (cx, cy + 5), (cx - 4, cy)), sigil_ramp.light)
        draw_vline(c, cx, cy - 4, cy + 4, (255, 255, 255, 255))
        draw_hline(c, cx - 3, cx + 3, cy, sigil_ramp.spec)
    else:
        fill_circle(c, cx, cy, 4.0, sigil_ramp.dark)
        draw_hline(c, cx - 4, cx + 4, cy, sigil_ramp.spec)
        draw_vline(c, cx, cy - 4, cy + 4, sigil_ramp.spec)
        fill_diamond(c, cx, cy, 2.0, 2.0, (255, 255, 255, 255))

    out = _finish(c, cover_ramp.outline)
    if element is not None:
        out = overlay_element(out, element, intensity=0.6, seed=seed)
    return out


def _offhand_vampire_cloak() -> Image.Image:
    """흡혈 망토: 높게 솟은 진홍색 깃 + 짙은 흑자빛 외투 주름 + 황금/루비 브로치."""
    outer = R["obsidian"]
    crim = R["blood"]
    gd = R["gold"]
    c = new_canvas(SIZE)
    # 1) 우뚝 솟은 진홍색 드라큘라 하이칼라 (뒤쪽)
    fill_polygon(c, ((10, 12), (7, 5), (15, 9), (24, 5), (21, 12)), crim.base)
    draw_line(c, 7, 5, 10, 12, crim.spec)
    draw_line(c, 24, 5, 21, 12, crim.light)
    # 2) 흐르는 흑자/진홍 안감 망토 주름
    fill_polygon(c, ((10, 11), (21, 11), (27, 25), (21, 27), (15, 24), (10, 27), (4, 25)), outer.base)
    # 좌상단 외투 림 + 밝은 보라-회색 주름 빛
    fill_polygon(c, ((10, 11), (13, 12), (9, 26), (4, 25)), outer.light)
    # 안쪽 벌어지며 보이는 선명한 진홍빛 안감!
    fill_polygon(c, ((14, 12), (17, 12), (19, 24), (15, 26), (12, 24)), crim.base)
    draw_line(c, 15, 13, 13, 24, crim.light, thickness=1)
    # 우측 펄럭이는 주름 그림자
    draw_line(c, 20, 12, 24, 25, outer.dark, thickness=2)
    draw_line(c, 4, 25, 10, 11, outer.spec, thickness=1)
    # 3) 목 부분 황금-루비 브로치 잠금장치
    fill_circle(c, 15.5, 12, 2.2, gd.base)
    set_px(c, 15, 11, R["ruby"].spec)
    set_px(c, 16, 12, R["ruby"].base)
    draw_line(c, 11, 12, 14, 12, gd.light)
    draw_line(c, 17, 12, 20, 12, gd.light)
    return _finish(c, crim.outline)


# ---------------------------------------------------------------------------
# 1.5 장신구 (rings 6, amulets/charms/pendant 7 = 13)
# ---------------------------------------------------------------------------


def _draw_ring(
    band_ramp: MaterialRamp,
    gem_ramp: MaterialRamp,
    *,
    style: str = "gem",
    dark_material: bool = False,
    element: str | None = None,
    seed: int = 1,
) -> Image.Image:
    c = new_canvas(SIZE)
    cx, cy = 15.5, 18.0
    # 두꺼운 반지 링 (중심 투명 구멍!)
    for y in range(6, 29):
        for x in range(4, 28):
            nx = (x - cx) / 8.5
            ny = (y - cy) / 7.5
            d = math.hypot(nx, ny)
            if 0.60 <= d <= 1.04:
                # 좌상단 하이라이트, 우하단 음영
                if x < cx and y < cy + 2:
                    col = band_ramp.spec if d >= 0.86 else band_ramp.light
                elif x > cx and y > cy:
                    col = band_ramp.dark
                else:
                    col = band_ramp.base
                set_px(c, x, y, col)

    # 상단 베젤 / 보석 / 인장 / 클로버
    if style == "signet":
        # 넓고 각진 군주 인장 면 + 선명한 황금 왕관/방패 각인
        fill_polygon(c, ((10, 7), (21, 7), (23, 12), (19, 15), (12, 15), (8, 12)), band_ramp.light)
        fill_polygon(c, ((12, 8), (19, 8), (21, 11), (19, 14), (12, 14), (10, 11)), gem_ramp.dark)
        fill_rect(c, 13, 9, 18, 13, gem_ramp.base)
        # 작은 황금 군주 인장(왕관형 3첨탑)
        draw_hline(c, 13, 18, 12, R["gold"].light)
        set_px(c, 13, 10, R["gold"].spec)
        set_px(c, 15, 9, R["gold"].spec)
        set_px(c, 16, 10, R["gold"].spec)
        set_px(c, 18, 10, R["gold"].light)
    elif style == "clover":
        # 행운의 4잎 에메랄드 클로버!
        em = R["emerald"]
        for dx, dy in ((0, -3), (-3, 0), (3, 0), (0, 2)):
            fill_circle(c, 15.5 + dx, 10 + dy, 2.2, em.light if dy <= 0 else em.base)
        set_px(c, 14, 8, em.spec)
        set_px(c, 15, 10, R["gold"].spec)
    elif style == "void_aegis":
        _edge_rim(c, band_ramp.spec, top_left_only=True)
        # 뿔 프롱 + 떠있는 공허 보호 오브
        draw_line(c, 10, 12, 9, 6, band_ramp.spec, thickness=2)
        draw_line(c, 21, 12, 22, 6, band_ramp.light, thickness=2)
        fill_circle(c, 15.5, 9, 4.0, gem_ramp.base)
        fill_circle(c, 14.5, 8, 2.2, gem_ramp.light)
        set_px(c, 14, 7, (255, 255, 255, 255))
    elif style == "ancient_gold":
        # 화려한 크라운 세팅 + 양쪽 금 구슬
        fill_circle(c, 10, 11, 1.5, band_ramp.spec)
        fill_circle(c, 21, 11, 1.5, band_ramp.light)
        fill_diamond(c, 15.5, 9.5, 4.0, 4.2, gem_ramp.base)
        fill_diamond(c, 14.5, 8.5, 1.8, 1.8, gem_ramp.light)
        set_px(c, 14, 8, (255, 255, 255, 255))
    else:
        # 클래식 베젤 보석 반지
        fill_rect(c, 12, 8, 19, 13, band_ramp.light)
        fill_diamond(c, 15.5, 9.5, 3.6, 3.6, gem_ramp.base)
        set_px(c, 14, 8, gem_ramp.spec)
        set_px(c, 15, 8, gem_ramp.light)

    out = _finish(c, band_ramp.outline)
    if element is not None:
        out = overlay_element(out, element, intensity=0.65, seed=seed)
    return out


def _draw_amulet(
    chain_ramp: MaterialRamp,
    frame_ramp: MaterialRamp,
    core_ramp: MaterialRamp,
    *,
    style: str = "amber",
    element: str | None = None,
    seed: int = 1,
) -> Image.Image:
    c = new_canvas(SIZE)
    _draw_chain(c, chain_ramp, 8, 23, 5, 13)
    cx, cy = 15, 19
    if style == "amber":
        # 물방울 호박석 부적
        fill_polygon(c, ((cx, 12), (cx + 6, 19), (cx + 4, 25), (cx, 27), (cx - 4, 25), (cx - 6, 19)), frame_ramp.base)
        fill_polygon(c, ((cx, 14), (cx + 4, 19), (cx, 25), (cx - 4, 19)), core_ramp.base)
        fill_polygon(c, ((cx, 14), (cx - 3, 19), (cx, 21)), core_ramp.light)
        set_px(c, cx - 1, 17, core_ramp.spec)
    elif style == "venom":
        # 항독 부적: 잎/방패형 에메랄드 약병 참
        fill_polygon(c, ((cx, 12), (cx + 6, 15), (cx + 5, 23), (cx, 27), (cx - 5, 23), (cx - 6, 15)), frame_ramp.base)
        fill_polygon(c, ((cx, 14), (cx + 4, 17), (cx + 3, 22), (cx, 25), (cx - 3, 22), (cx - 4, 17)), core_ramp.base)
        # 해독 십자(+) 빛
        draw_vline(c, cx, 16, 22, core_ramp.spec)
        draw_hline(c, cx - 2, cx + 2, 19, core_ramp.spec)
    elif style == "frost":
        # 육각 사파이어 프레임 + 눈꽃 코어
        pts = [(cx + int(round(math.cos(math.radians(60 * i - 30)) * 7.2)), cy + int(round(math.sin(math.radians(60 * i - 30)) * 7.2))) for i in range(6)]
        fill_polygon(c, pts, frame_ramp.base)
        fill_circle(c, cx, cy, 4.8, core_ramp.dark)
        draw_vline(c, cx, cy - 4, cy + 4, core_ramp.spec)
        draw_hline(c, cx - 4, cx + 4, cy, core_ramp.spec)
        draw_line(c, cx - 3, cy - 3, cx + 3, cy + 3, core_ramp.light)
        draw_line(c, cx + 3, cy - 3, cx - 3, cy + 3, core_ramp.light)
        set_px(c, cx, cy, (255, 255, 255, 255))
    elif style == "flame":
        # 태양/불꽃 가시 메달리온
        for ang_deg in range(0, 360, 45):
            ang = math.radians(ang_deg)
            ex = int(round(cx + math.cos(ang) * 7.5))
            ey = int(round(cy + math.sin(ang) * 7.5))
            draw_line(c, cx, cy, ex, ey, frame_ramp.light if ang_deg in (180, 225, 270) else frame_ramp.base, thickness=2)
        fill_circle(c, cx, cy, 4.5, core_ramp.dark)
        fill_polygon(c, ((cx, cy - 4), (cx + 3, cy + 1), (cx, cy + 3), (cx - 3, cy + 1)), core_ramp.light)
        set_px(c, cx, cy, core_ramp.spec)
    elif style == "aether":
        # 이중 고리 아스트롤라베 + 빛나는 보라 별 프리즘
        for y in range(11, 28):
            for x in range(7, 24):
                d = math.hypot(x - cx, y - cy)
                if 5.8 <= d <= 7.2:
                    set_px(c, x, y, frame_ramp.spec if y < cy else frame_ramp.dark)
        fill_diamond(c, cx, cy, 4.2, 4.8, core_ramp.base)
        draw_vline(c, cx, cy - 4, cy + 4, (255, 255, 255, 255))
        draw_hline(c, cx - 3, cx + 3, cy, core_ramp.spec)
    out = _finish(c, frame_ramp.outline)
    if element is not None:
        out = overlay_element(out, element, intensity=0.65, seed=seed)
    return out


def _acc_swift_feather_charm() -> Image.Image:
    """질풍 깃털 부적: 은빛 고리 + 우아하게 휜 하늘색/백색 큰 깃털."""
    ic = R["ice"]
    sv = R["silver"]
    c = new_canvas(SIZE)
    _draw_chain(c, sv, 10, 21, 5, 10)
    # 깃털 몸체 (좌하단 (8, 25) → 우상단 (23, 8))
    feather_pts = [(10, 24), (11, 16), (16, 10), (23, 8), (22, 15), (17, 22), (12, 24)]
    fill_polygon(c, feather_pts, ic.light)
    fill_polygon(c, ((11, 16), (16, 10), (23, 8), (15, 17)), (255, 255, 255, 255))
    fill_polygon(c, ((17, 22), (22, 15), (20, 14), (14, 21)), ic.base)
    # 깃털 틈(노치)
    set_px(c, 19, 17, (0, 0, 0, 0))
    set_px(c, 13, 13, (0, 0, 0, 0))
    # 중앙 깃대(rachis)
    draw_line(c, 8, 26, 22, 9, sv.base, thickness=1)
    set_px(c, 8, 26, sv.spec)
    # 매듭 황금/은 비드
    fill_circle(c, 15, 10, 1.5, R["gold"].light)
    return _finish(c, ic.outline)


def _acc_bloodfang_pendant() -> Image.Image:
    """선혈 송곳니 목걸이: 흑철 끈 + 황금 캡 + 우아하게 휜 거대한 상아 송곳니."""
    bn = R["bone"]
    bd = R["bleed"]
    gd = R["gold"]
    c = new_canvas(SIZE)
    _draw_chain(c, R["steel_dark"], 8, 23, 5, 11)
    # 황금 톱니형 캡
    fill_rect(c, 11, 10, 18, 13, gd.base)
    draw_hline(c, 11, 18, 10, gd.spec)
    set_px(c, 14, 11, bd.light)
    set_px(c, 15, 11, bd.light)
    # 우측 아래로 날카롭게 휘어진 짐승 송곳니(곡선 실루엣!)
    fang_pts = [(11, 13), (18, 13), (19, 18), (22, 23), (22, 26), (16, 24), (12, 19)]
    fill_polygon(c, fang_pts, bn.base)
    fill_polygon(c, ((11, 13), (15, 13), (16, 21), (12, 19)), bn.spec)
    # 날카로운 끝단에 묻은 진홍 선혈!
    fill_polygon(c, ((17, 21), (21, 21), (22, 26), (17, 24)), bd.base)
    set_px(c, 20, 24, bd.light)
    set_px(c, 22, 27, bd.base)
    return _finish(c, bd.outline)


# ---------------------------------------------------------------------------
# 7. 빈 장비 슬롯 각인 실루엣 (`slot:*`, 7종)
# ---------------------------------------------------------------------------


def _slot_weapon_mask() -> Image.Image:
    c = new_canvas(SIZE)
    for y in range(4, SIZE - 4):
        for x in range(4, SIZE - 4):
            a, p = _diag_ap(x, y)
            ap = abs(p)
            if -20 <= a <= -17 and ap <= 2:
                set_px(c, x, y, (200, 200, 200, 255))
            if -17 <= a <= -9 and ap <= 1:
                set_px(c, x, y, (200, 200, 200, 255))
            if -9 <= a <= -7 and ap <= 7:
                set_px(c, x, y, (200, 200, 200, 255))
            if -6 <= a <= 20:
                w = 3 if a <= 12 else max(0, int(round((20 - a) * 0.42)))
                if ap <= w:
                    set_px(c, x, y, (200, 200, 200, 255))
    return draw_slot_silhouette(c)


def _slot_offhand_mask() -> Image.Image:
    half = new_canvas(SIZE)
    fill_polygon(half, ((15, 6), (7, 7), (7, 15), (10, 23), (15, 26)), (200, 200, 200, 255))
    sym = mirror_x(half, fold_left_to_right=True)
    # 중앙 음각 십자 문양으로 빈 방패 슬롯 식별성 강화
    draw_vline(sym, 15, 10, 22, (0, 0, 0, 0))
    draw_hline(sym, 11, 19, 14, (0, 0, 0, 0))
    return draw_slot_silhouette(sym)


def _slot_tool_mask() -> Image.Image:
    c = new_canvas(SIZE)
    for y in range(4, SIZE - 4):
        for x in range(4, SIZE - 4):
            a, p = _diag_ap(x, y)
            if -20 <= a <= 12 and abs(p) <= 1:
                set_px(c, x, y, (200, 200, 200, 255))
    for t_i in range(-18, 19):
        u = t_i / 18.0
        cx = 20.0 + u * 7.2 - (u * u) * 2.2
        cy = 11.0 + u * 7.2 + (u * u) * 2.2
        fill_circle(c, cx, cy, max(0.8, 1.8 * (1.0 - 0.5 * abs(u))), (200, 200, 200, 255))
    return draw_slot_silhouette(c)


def _slot_head_mask() -> Image.Image:
    half = new_canvas(SIZE)
    fill_polygon(half, ((15, 6), (9, 8), (7, 14), (8, 21), (12, 25), (15, 26)), (200, 200, 200, 255))
    sym = mirror_x(half, fold_left_to_right=True)
    draw_line(sym, 9, 15, 14, 16, (0, 0, 0, 0), thickness=2)
    draw_line(sym, 22, 15, 17, 16, (0, 0, 0, 0), thickness=2)
    draw_vline(sym, 15, 17, 23, (0, 0, 0, 0))
    return draw_slot_silhouette(sym)


def _slot_body_mask() -> Image.Image:
    half = new_canvas(SIZE)
    fill_polygon(half, ((9, 7), (15, 7), (15, 25), (10, 25), (10, 18), (9, 12)), (200, 200, 200, 255))
    fill_polygon(half, ((11, 7), (5, 8), (4, 14), (10, 15)), (200, 200, 200, 255))
    for y in range(6, 10):
        for x in range(12, 16):
            if y - 6 + (15 - x) <= 3:
                set_px(half, x, y, (0, 0, 0, 0))
    sym = mirror_x(half, fold_left_to_right=True)
    return draw_slot_silhouette(sym)


def _slot_boots_mask() -> Image.Image:
    # 두 짝의 장화가 절대 뭉치지 않도록 앞뒤 각기 각인 후 합성!
    back = new_canvas(SIZE)
    x0, y0 = 4, 7
    fill_polygon(
        back,
        [(x0, y0), (x0 + 5, y0), (x0 + 5, y0 + 8), (x0 + 9, y0 + 10), (x0 + 9, y0 + 13), (x0, y0 + 13)],
        (200, 200, 200, 255),
    )
    back_engraved = draw_slot_silhouette(back)

    front = new_canvas(SIZE)
    x1, y1 = 16, 12
    fill_polygon(
        front,
        [(x1, y1), (x1 + 5, y1), (x1 + 5, y1 + 8), (x1 + 9, y1 + 10), (x1 + 9, y1 + 13), (x1, y1 + 13)],
        (200, 200, 200, 255),
    )
    front_engraved = draw_slot_silhouette(front)
    return stamp_overlay(back_engraved, front_engraved)


def _slot_accessory_mask() -> Image.Image:
    c = new_canvas(SIZE)
    cx, cy = 15.5, 18.0
    for y in range(6, 28):
        for x in range(5, 27):
            d = math.hypot((x - cx) / 8.0, (y - cy) / 7.2)
            if 0.62 <= d <= 1.04:
                set_px(c, x, y, (200, 200, 200, 255))
    fill_diamond(c, 15.5, 9.5, 3.8, 3.8, (200, 200, 200, 255))
    return draw_slot_silhouette(c)


# ---------------------------------------------------------------------------
# 127개 렌더러 레지스트리
# ---------------------------------------------------------------------------


def _build_renderers() -> dict[str, Callable[[], Image.Image]]:
    return {
        # --- Swords (11) ---
        "item:wood_sword": lambda: _draw_sword_base(R["wood"], R["pine"], R["leather"], R["wood"], tier="wood", seed=1),
        "item:stone_sword": lambda: _draw_sword_base(R["stone"], R["wood"], R["leather"], R["stone"], tier="stone", seed=2),
        "item:copper_sword": lambda: _draw_sword_base(R["copper"], R["bronze"], R["leather"], R["copper"], tier="copper", fuller_color=R["copper"].dark, seed=3),
        "item:bronze_sword": lambda: _draw_sword_base(R["bronze"], R["ancient_gold"], R["leather"], R["bronze"], tier="bronze", fuller_color=R["bronze"].light, seed=4),
        "item:iron_sword": lambda: _draw_sword_base(R["iron"], R["steel_dark"], R["leather"], R["iron"], tier="standard", fuller_color=R["steel_dark"].dark, seed=5),
        "item:silver_sword": lambda: _draw_sword_base(R["silver"], R["gold"], R["sapphire"], R["gold"], tier="silver", fuller_color=R["silver"].spec, gem_ramp=R["sapphire"], seed=6),
        "item:frost_iron_sword": lambda: _draw_sword_base(R["frost_iron"], R["silver"], R["leather"], R["ice"], tier="frost", fuller_color=R["ice"].spec, element="frost", seed=7),
        "item:obsidian_sword": lambda: _draw_sword_base(
            R["obsidian"], R["coal"], R["obsidian"], R["aether"],
            tier="obsidian", fuller_color=R["fire"].base, edge_color=R["obsidian"].spec,
            gem_ramp=R["aether"], dark_material=True, seed=8,
        ),
        "item:crystal_sword": _sword_crystal,
        "item:aether_sword": lambda: _draw_sword_base(
            R["aether"], R["ancient_gold"], R["void"], R["gold"],
            tier="aether", fuller_color=R["aether"].spec, edge_color=R["aether"].spec,
            gem_ramp=R["aether"], element="aether", seed=10,
        ),
        "item:architect_aether_blade": _sword_architect_aether_blade,

        # --- Greatswords (8) ---
        "item:copper_greatsword": lambda: _draw_greatsword(R["copper"], R["bronze"], R["leather"], style="copper", fuller_color=R["copper"].dark, seed=11),
        "item:bronze_greatsword": lambda: _draw_greatsword(R["bronze"], R["ancient_gold"], R["leather"], style="bronze", fuller_color=R["gold"].light, seed=12),
        "item:iron_greatsword": lambda: _draw_greatsword(R["iron"], R["steel_dark"], R["leather"], style="iron", fuller_color=R["steel_dark"].dark, seed=13),
        "item:frost_iron_greatsword": lambda: _draw_greatsword(R["frost_iron"], R["silver"], R["ice"], style="frost", fuller_color=R["ice"].spec, gem_ramp=R["ice"], element="frost", seed=14),
        "item:obsidian_greatsword": lambda: _draw_greatsword(
            R["obsidian"], R["coal"], R["obsidian"], style="obsidian",
            fuller_color=R["aether"].light, edge_color=R["obsidian"].spec,
            gem_ramp=R["void"], dark_material=True, seed=15,
        ),
        "item:crystal_greatsword": lambda: _draw_greatsword(R["crystal"], R["silver"], R["crystal_wood"], style="crystal", gem_ramp=R["crystal"], element="frost", seed=16),
        "item:volcanic_greatsword": _greatsword_volcanic,
        "item:reaper_scythe": _greatsword_reaper_scythe,

        # --- Daggers (7) ---
        "item:copper_dagger": lambda: _draw_dagger(R["copper"], R["bronze"], R["leather"], seed=21),
        "item:bronze_dagger": lambda: _draw_dagger(R["bronze"], R["ancient_gold"], R["leather"], curved=True, seed=22),
        "item:iron_dagger": lambda: _draw_dagger(R["iron"], R["steel_dark"], R["leather"], seed=23),
        "item:silver_dagger": lambda: _draw_dagger(R["silver"], R["gold"], R["sapphire"], curved=True, gem_ramp=R["sapphire"], seed=24),
        "item:frost_iron_dagger": lambda: _draw_dagger(R["frost_iron"], R["silver"], R["ice"], serrated=True, element="frost", seed=25),
        "item:obsidian_dagger": lambda: _draw_dagger(
            R["obsidian"], R["coal"], R["obsidian"], curved=True, serrated=True,
            edge_color=R["poison"].light, dark_material=True, element="poison", seed=26,
        ),
        "item:aether_dagger": lambda: _draw_dagger(
            R["aether"], R["ancient_gold"], R["void"], curved=True,
            edge_color=R["aether"].spec, gem_ramp=R["ruby"], element="aether", seed=27,
        ),

        # --- Axes (7) ---
        "item:wood_axe": lambda: _draw_axe(R["wood"], R["pine"], R["parchment"], style="wood", seed=31),
        "item:bronze_axe": lambda: _draw_axe(R["bronze"], R["leather"], R["gold"], style="bronze", seed=32),
        "item:iron_axe": lambda: _draw_axe(R["iron"], R["wood"], R["steel_dark"], style="single", seed=33),
        "item:silver_axe": lambda: _draw_axe(R["silver"], R["steel_dark"], R["gold"], style="double", gem_ramp=R["sapphire"], seed=34),
        "item:frost_iron_axe": lambda: _draw_axe(R["frost_iron"], R["frost_wood"], R["silver"], style="frost", edge_color=R["ice"].spec, element="frost", seed=35),
        "item:obsidian_axe": lambda: _draw_axe(
            _OBSIDIAN_AXE_HEAD, R["coal"], R["obsidian"], style="obsidian",
            edge_color=_OBSIDIAN_AXE_HEAD.spec, gem_ramp=R["aether"], dark_material=True, seed=36,
        ),
        "item:aether_axe": lambda: _draw_axe(
            R["aether"], R["crystal_wood"], R["ancient_gold"], style="aether",
            edge_color=R["aether"].spec, gem_ramp=R["crystal"], element="aether", seed=37,
        ),

        # --- Bows (8) ---
        "item:wood_bow": lambda: _draw_bow(R["wood"], R["leather"], R["parchment"].light, seed=41),
        "item:pine_bow": lambda: _draw_bow(R["pine"], R["hunter"], R["sand"].light, seed=42),
        "item:hunter_bow": lambda: _draw_bow(R["hunter"], R["leather"], R["parchment"].spec, recurve=True, seed=43),
        "item:silver_bow": lambda: _draw_bow(R["silver"], R["gold"], R["ice"].light, recurve=True, gem_ramp=R["sapphire"], seed=44),
        "item:frost_bow": lambda: _draw_bow(R["frost_iron"], R["silver"], R["ice"].spec, recurve=True, crystalline=True, element="frost", seed=45),
        "item:obsidian_bow": lambda: _draw_bow(R["obsidian"], R["coal"], R["aether"].light, recurve=True, spiked=True, edge_rim=R["obsidian"].spec, seed=46),
        "item:crystal_bow": lambda: _draw_bow(R["crystal"], R["silver"], (255, 255, 255, 255), recurve=True, crystalline=True, gem_ramp=R["crystal"], seed=47),
        "item:aether_bow": lambda: _draw_bow(R["aether"], R["ancient_gold"], R["aether"].spec, recurve=True, winged=True, gem_ramp=R["aether"], element="aether", seed=48),

        # --- Staves (8) ---
        "item:crystal_staff": _staff_crystal,
        "item:amber_staff": _staff_amber,
        "item:treant_staff": _staff_treant,
        "item:frost_staff": _staff_frost,
        "item:rune_staff": _staff_rune,
        "item:shadow_staff": _staff_shadow,
        "item:aether_staff": _staff_aether,
        "item:frostwyrm_staff": _staff_frostwyrm,

        # --- Tools (12) ---
        "item:wood_pickaxe": lambda: _draw_pickaxe(R["wood"], R["pine"], tier="wood", seed=61),
        "item:stone_pickaxe": lambda: _draw_pickaxe(R["stone"], R["wood"], tier="stone", seed=62),
        "item:copper_pickaxe": lambda: _draw_pickaxe(R["copper"], R["wood"], tier="copper", seed=63),
        "item:bronze_pickaxe": lambda: _draw_pickaxe(R["bronze"], R["leather"], tier="bronze", seed=64),
        "item:iron_pickaxe": lambda: _draw_pickaxe(R["iron"], R["wood"], tier="iron", seed=65),
        "item:silver_pickaxe": lambda: _draw_pickaxe(R["silver"], R["steel_dark"], tier="silver", seed=66),
        "item:frost_iron_pickaxe": lambda: _draw_pickaxe(R["frost_iron"], R["frost_wood"], tier="frost", gem_ramp=R["ice"], element="frost", seed=67),
        "item:obsidian_pickaxe": lambda: _draw_pickaxe(R["obsidian"], R["coal"], tier="obsidian", dark_material=True, gem_ramp=R["aether"], seed=68),
        "item:aether_pickaxe": lambda: _draw_pickaxe(R["aether"], R["crystal_wood"], tier="aether", gem_ramp=R["gold"], element="aether", seed=69),
        "item:hoe": _tool_hoe,
        "item:fishing_rod": lambda: _tool_fishing_rod(crystal=False),
        "item:crystal_fishing_rod": lambda: _tool_fishing_rod(crystal=True),

        # --- Armor: Body (10) ---
        "item:leather_armor": lambda: _draw_body_armor(R["leather"], R["wood"], style="leather"),
        "item:hunter_tunic": lambda: _draw_body_armor(R["hunter"], R["leather"], style="hunter"),
        "item:copper_armor": lambda: _draw_body_armor(_COPPER_METAL, R["leather"], style="copper"),
        "item:bronze_armor": lambda: _draw_body_armor(_BRONZE_METAL, R["ancient_gold"], style="bronze"),
        "item:iron_armor": lambda: _draw_body_armor(R["iron"], R["steel_dark"], style="iron"),
        "item:silver_armor": lambda: _draw_body_armor(R["silver"], R["gold"], style="silver", gem_ramp=R["sapphire"]),
        "item:frost_beast_coat": lambda: _draw_body_armor(R["frost_iron"], R["snow"], style="frost_beast"),
        "item:obsidian_armor": lambda: _draw_body_armor(R["obsidian"], R["aether"], style="obsidian", dark_material=True, gem_ramp=R["aether"]),
        "item:crystal_armor": lambda: _draw_body_armor(R["crystal"], R["silver"], style="crystal", gem_ramp=R["crystal"]),
        "item:aether_armor": lambda: _draw_body_armor(R["aether"], R["ancient_gold"], style="aether", gem_ramp=R["aether"], element="aether", seed=71),

        # --- Armor: Boots (10) ---
        "item:leather_boots": lambda: _draw_boots_pair(R["leather"], R["wood"]),
        "item:hunter_boots": lambda: _draw_boots_pair(R["hunter"], R["leather"]),
        "item:copper_boots": lambda: _draw_boots_pair(_COPPER_METAL, R["leather"], boot_style="copper"),
        "item:bronze_boots": lambda: _draw_boots_pair(_BRONZE_METAL, R["ancient_gold"], boot_style="bronze"),
        "item:iron_boots": lambda: _draw_boots_pair(R["iron"], R["steel_dark"]),
        "item:silver_boots": lambda: _draw_boots_pair(R["silver"], R["gold"]),
        "item:frost_beast_boots": lambda: _draw_boots_pair(R["frost_iron"], R["snow"], fur_cuff=True),
        "item:obsidian_boots": lambda: _draw_boots_pair(R["obsidian"], R["aether"], spiked=True, is_dark=True, gem_ramp=R["aether"]),
        "item:crystal_boots": lambda: _draw_boots_pair(R["crystal"], R["silver"], gem_ramp=R["crystal"]),
        "item:aether_boots": lambda: _draw_boots_pair(R["aether"], R["ancient_gold"], winged=True, gem_ramp=R["aether"]),

        # --- Armor: Head (11) ---
        "item:leather_helm": lambda: _draw_head_helm(R["leather"], R["wood"], style="leather"),
        "item:hunter_hood": lambda: _draw_head_helm(R["hunter"], R["leather"], style="hood"),
        "item:copper_helm": lambda: _draw_head_helm(R["copper"], R["bronze"], style="copper"),
        "item:bronze_helm": lambda: _draw_head_helm(R["bronze"], R["ancient_gold"], style="bronze"),
        "item:iron_helm": lambda: _draw_head_helm(R["iron"], R["steel_dark"], style="knight"),
        "item:silver_helm": lambda: _draw_head_helm(R["silver"], R["gold"], style="silver", gem_ramp=R["sapphire"]),
        "item:frost_beast_hood": lambda: _draw_head_helm(R["frost_iron"], R["snow"], style="frost_beast"),
        "item:obsidian_helm": lambda: _draw_head_helm(R["obsidian"], R["aether"], style="obsidian", dark_material=True, eye_glow=R["aether"].spec),
        "item:crystal_helm": lambda: _draw_head_helm(R["crystal"], R["silver"], style="crystal", gem_ramp=R["crystal"]),
        "item:aether_helm": lambda: _draw_head_helm(R["aether"], R["ancient_gold"], style="aether", eye_glow=(255, 255, 255, 255), gem_ramp=R["aether"]),
        "item:golden_crown": _helm_golden_crown,

        # --- Offhand (15) ---
        "item:wood_shield": lambda: _draw_shield(R["wood"], R["iron"], style="wood", seed=81),
        "item:bronze_shield": lambda: _draw_shield(R["bronze"], R["gold"], style="bronze", seed=82),
        "item:iron_shield": lambda: _draw_shield(R["iron"], R["steel_dark"], style="heater", seed=83),
        "item:frost_iron_shield": lambda: _draw_shield(R["frost_iron"], R["silver"], style="frost", element="frost", seed=84),
        "item:obsidian_shield": lambda: _draw_shield(R["obsidian"], R["aether"], style="obsidian", dark_material=True, seed=85),
        "item:aether_shield": lambda: _draw_shield(R["aether"], R["ancient_gold"], style="aether", element="aether", seed=86),
        "item:leather_quiver": lambda: _draw_quiver(R["leather"], R["bronze"], R["parchment"], seed=87),
        "item:hunter_quiver": lambda: _draw_quiver(R["hunter"], R["leather"], R["grass"], seed=88),
        "item:frost_quiver": lambda: _draw_quiver(R["frost_iron"], R["silver"], R["ice"], element="frost", seed=89),
        "item:void_quiver": lambda: _draw_quiver(R["void"], R["gold"], R["aether"], dark_material=True, element="void", seed=90),
        "item:amber_grimoire": lambda: _draw_grimoire(R["leather"], R["bronze"], R["amber"], sigil="amber", seed=91),
        "item:rune_grimoire": lambda: _draw_grimoire(R["sapphire"], R["silver"], R["rune"], sigil="rune", element="rune", seed=92),
        "item:crystal_grimoire": lambda: _draw_grimoire(R["crystal"], R["silver"], R["ice"], sigil="crystal", element="frost", seed=93),
        "item:aether_grimoire": lambda: _draw_grimoire(R["void"], R["ancient_gold"], R["aether"], sigil="aether", element="aether", seed=94),
        "item:vampire_cloak": _offhand_vampire_cloak,

        # --- Accessories (13) ---
        "item:copper_ring": lambda: _draw_ring(R["copper"], R["amber"], seed=101),
        "item:silver_ring": lambda: _draw_ring(R["silver"], R["sapphire"], seed=102),
        "item:warlord_signet": lambda: _draw_ring(R["bronze"], R["ruby"], style="signet", seed=103),
        "item:ancient_gold_ring": lambda: _draw_ring(R["ancient_gold"], R["ruby"], style="ancient_gold", seed=104),
        "item:lucky_ring": lambda: _draw_ring(R["gold"], R["emerald"], style="clover", seed=105),
        "item:void_aegis_ring": lambda: _draw_ring(R["obsidian"], R["aether"], style="void_aegis", dark_material=True, element="void", seed=106),
        "item:amber_amulet": lambda: _draw_amulet(R["gold"], R["bronze"], R["amber"], style="amber", seed=107),
        "item:venom_ward_charm": lambda: _draw_amulet(R["silver"], R["silver"], R["poison"], style="venom", element="poison", seed=108),
        "item:frost_ward_amulet": lambda: _draw_amulet(R["silver"], R["frost_iron"], R["ice"], style="frost", element="frost", seed=109),
        "item:flame_ward_amulet": lambda: _draw_amulet(R["bronze"], R["gold"], R["fire"], style="flame", element=None, seed=110),
        "item:swift_feather_charm": _acc_swift_feather_charm,
        "item:bloodfang_pendant": _acc_bloodfang_pendant,
        "item:aether_focus_amulet": lambda: _draw_amulet(R["gold"], R["ancient_gold"], R["aether"], style="aether", element="aether", seed=113),

        # --- Empty Equipment Slots (7) ---
        "slot:weapon": _slot_weapon_mask,
        "slot:offhand": _slot_offhand_mask,
        "slot:tool": _slot_tool_mask,
        "slot:head": _slot_head_mask,
        "slot:body": _slot_body_mask,
        "slot:boots": _slot_boots_mask,
        "slot:accessory": _slot_accessory_mask,
    }


_RENDERERS: dict[str, Callable[[], Image.Image]] = _build_renderers()


def render_batch() -> dict[str, Image.Image]:
    """`equipment` 배치(장비 120 + 빈 슬롯 7 = 127종)의 32×32 RGBA 이미지를 결정적으로 렌더링한다."""
    expected = manifest.get_batch_ids("equipment")
    missing = [icon_id for icon_id in expected if icon_id not in _RENDERERS]
    extra = [icon_id for icon_id in _RENDERERS if icon_id not in expected]
    if missing or extra:
        raise RuntimeError(f"equipment batch ID mismatch: missing={missing!r}, extra={extra!r}")
    return {icon_id: _RENDERERS[icon_id]() for icon_id in expected}
