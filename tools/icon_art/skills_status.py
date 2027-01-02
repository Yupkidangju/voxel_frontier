"""Batch 5 (`skills_status`) 도트 픽셀아트 아이콘 렌더러 (24종).

- 액티브 스킬 15종 (`skill:*`): 카테고리별 정사각 베벨 엠블럼 프레임
  - melee (`#2A181C` 배경, 강철·적금 베벨 프레임 + 진홍/금 리벳): 5종
  - ranged (`#14261E` 배경, 청동 베벨 프레임 + 에메랄드 리벳): 5종
  - magic (`#1A1432` 배경, 비전 보라 베벨 프레임 + 시안 룬 리벳): 5종
- 상태이상/버프 9종 (`status:*`): 프레임 없는 고대비 심볼 (16~24px 가독성 우선)
  - 모든 픽셀(1px 외곽선 포함)이 `2..29` 안전 여백 안에 들어오도록 배치

규격: docs/design/pixel_icon_spec.md
제약: 순수 Python + Pillow 전용 (`numpy` / `importlib` / 엔진 임포트 금지).
"""

from __future__ import annotations

import math

from PIL import Image

from icon_art import manifest, palette
from icon_art.palette import MaterialRamp, RGBA, RGB


_SIZE: int = palette.TILE_SIZE  # 32
_RAMPS = palette.RAMPS

# 스킬 카테고리별 프레임/배경 팔레트 (docs/design/pixel_icon_spec.md §3.3)
_MELEE_FRAME: MaterialRamp = palette.make_ramp("#3A1820", "#6C343A", "#A86258", "#E0AC78", "#FFF0BE")
_RANGED_FRAME: MaterialRamp = palette.make_ramp("#182A1E", "#5A4E2A", "#9B7C3E", "#D2B86C", "#FAEBAC")
_MAGIC_FRAME: MaterialRamp = palette.make_ramp("#261648", "#4E3490", "#7D5CD0", "#AC98F6", "#E8ECFF")

_CATEGORY_STYLE: dict[str, tuple[MaterialRamp, RGBA, RGBA, RGBA]] = {
    # (frame_ramp, bg_rgba, corner_gem_hi, corner_gem_lo)
    "melee": (
        _MELEE_FRAME,
        palette.hex_rgba("#2A181C"),
        palette.hex_rgba("#FEF08A"),
        palette.hex_rgba("#DC2626"),
    ),
    "ranged": (
        _RANGED_FRAME,
        palette.hex_rgba("#14261E"),
        palette.hex_rgba("#86EFAC"),
        palette.hex_rgba("#10B981"),
    ),
    "magic": (
        _MAGIC_FRAME,
        palette.hex_rgba("#1A1432"),
        palette.hex_rgba("#E0F2FE"),
        palette.hex_rgba("#38BDF8"),
    ),
}


# ---------------------------------------------------------------------------
# 공통 드로잉 / 프레임 / 글로우 / 별 헬퍼
# ---------------------------------------------------------------------------


def _in_inner_cavity(x: int, y: int) -> bool:
    """`draw_emblem_frame(shape='square')`의 내부 리세스 영역(`4..27`, 모깎기 코너)."""
    if not (4 <= x <= 27 and 4 <= y <= 27):
        return False
    if (x == 4 or x == 27) and (y == 4 or y == 27):
        return False
    return True


def _draw_radial_glow(
    img: Image.Image,
    cx: float,
    cy: float,
    radius: float,
    color_rgb: RGB,
    max_alpha: int,
    *,
    clip_inner: bool = True,
) -> None:
    """중심 `(cx, cy)`에 부드러운 원형 방사형 발광을 결정적으로 합성한다."""
    if radius <= 0.0 or max_alpha <= 0:
        return
    x0 = max(0, int(math.floor(cx - radius - 1)))
    x1 = min(img.width - 1, int(math.ceil(cx + radius + 1)))
    y0 = max(0, int(math.floor(cy - radius - 1)))
    y1 = min(img.height - 1, int(math.ceil(cy + radius + 1)))
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if clip_inner and not _in_inner_cavity(x, y):
                continue
            d = math.hypot(x - cx, y - cy)
            if d >= radius:
                continue
            t = 1.0 - d / radius
            a = palette.clamp_u8(max_alpha * (t * t))
            if a > 0:
                palette.blend_px(img, x, y, (color_rgb[0], color_rgb[1], color_rgb[2], a))


def _compose_skill(
    art: Image.Image,
    category: str,
    glow_rgb: RGB,
    *,
    glow_cx: float = 15.5,
    glow_cy: float = 15.5,
    glow_r: float = 12.5,
    glow_alpha: int = 110,
    secondary_glow: tuple[float, float, float, RGB, int] | None = None,
    clip_art_to_inner: bool = True,
) -> Image.Image:
    """스킬 카테고리 베벨 프레임 + 내부 글로우 + 코너 리벳 + 전경 아트를 합성한다."""
    frame_ramp, bg_rgba, gem_hi, gem_lo = _CATEGORY_STYLE[category]

    inner_layer = palette.new_canvas(_SIZE)
    _draw_radial_glow(inner_layer, glow_cx, glow_cy, glow_r, glow_rgb, glow_alpha, clip_inner=True)
    if secondary_glow is not None:
        sx, sy, sr, srgb, sa = secondary_glow
        _draw_radial_glow(inner_layer, sx, sy, sr, srgb, sa, clip_inner=True)

    # 미세한 대각 하이라이트(좌상단 광원 느낌)로 프레임 내부 입체감 강화
    for y in range(4, 14):
        for x in range(4, 16):
            if not _in_inner_cavity(x, y):
                continue
            d = (x - 4) + (y - 4)
            if d < 10:
                a = palette.clamp_u8((10 - d) * 4)
                palette.blend_px(inner_layer, x, y, (255, 255, 255, a))

    # 전경 아트를 내부 영역에 맞춰 합성(프레임 외곽 클리핑 방지)
    fg = art.convert("RGBA")
    if clip_art_to_inner:
        fp = fg.load()
        for y in range(_SIZE):
            for x in range(_SIZE):
                if not _in_inner_cavity(x, y):
                    fp[x, y] = (0, 0, 0, 0)

    combined_inner = palette.stamp_overlay(inner_layer, fg)
    framed = palette.draw_emblem_frame(combined_inner, frame_ramp, bg_rgba, shape="square")

    # 4모서리 미세 리벳/보석 점(카테고리 식별성 강화)
    for rx, ry in ((3, 3), (28, 3), (3, 28), (28, 28)):
        col = gem_hi if (rx == 3 and ry == 3) else gem_lo
        palette.set_px(framed, rx, ry, col)
    # 좌상단 프레임 베벨 광택 1px 보강
    palette.blend_px(framed, 4, 2, (255, 255, 255, 85))
    palette.blend_px(framed, 5, 2, (255, 255, 255, 65))
    palette.blend_px(framed, 2, 4, (255, 255, 255, 85))
    palette.blend_px(framed, 2, 5, (255, 255, 255, 65))
    return framed


def _draw_arc(
    img: Image.Image,
    cx: float,
    cy: float,
    radius: float,
    deg_start: float,
    deg_end: float,
    color: RGBA | RGB,
    *,
    thickness: float = 1.0,
    taper: bool = False,
    blend: bool = True,
) -> None:
    """각도 범위(도 단위, 0=우측, 90=하단)에 호(arc)를 결정적으로 그린다."""
    steps = max(24, int(abs(deg_end - deg_start) * max(1.0, radius) * 0.14))
    span = deg_end - deg_start
    for i in range(steps + 1):
        t = i / steps
        ang = math.radians(deg_start + span * t)
        x = cx + math.cos(ang) * radius
        y = cy + math.sin(ang) * radius
        r = thickness * 0.5
        if taper:
            r *= max(0.25, math.sin(t * math.pi))
        if r <= 0.55:
            if blend:
                palette.blend_px(img, int(round(x)), int(round(y)), color)
            else:
                palette.set_px(img, int(round(x)), int(round(y)), color)
        else:
            palette.fill_circle(img, x, y, r, color, blend=blend)


def _draw_4star(
    img: Image.Image,
    cx: int,
    cy: int,
    arm: int,
    core_col: RGBA,
    arm_col: RGBA,
    mid_col: RGBA | None = None,
    *,
    diag: bool = False,
) -> None:
    """선명한 4방 반짝임 별(스파크/기절 별/힐 별)."""
    mc = mid_col if mid_col is not None else arm_col
    for d in range(1, arm + 1):
        col = mc if d < arm else arm_col
        palette.set_px(img, cx - d, cy, col)
        palette.set_px(img, cx + d, cy, col)
        palette.set_px(img, cx, cy - d, col)
        palette.set_px(img, cx, cy + d, col)
    if diag and arm >= 2:
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            palette.set_px(img, cx + dx, cy + dy, mc)
    palette.set_px(img, cx, cy, core_col)


def _draw_arrow_sprite(
    img: Image.Image,
    tx: float,
    ty: float,
    bx: float,
    by: float,
    head_ramp: MaterialRamp,
    shaft_ramp: MaterialRamp,
    fletch_ramp: MaterialRamp,
    *,
    head_len: float = 4.4,
    head_w: float = 2.4,
    shaft_w: int = 1,
    glow_tip: RGBA | None = None,
) -> None:
    """화살 끝 `(tx, ty)` ~ 꼬리 `(bx, by)` 벡터에 맞춘 화살 스프라이트를 그린다."""
    vx = tx - bx
    vy = ty - by
    length = math.hypot(vx, vy) or 1.0
    ux, uy = vx / length, vy / length
    px, py = -uy, ux

    # 깃털(꼬리 양날개)
    f0x, f0y = bx + ux * 1.4, by + uy * 1.4
    for side in (-1.0, 1.0):
        palette.draw_line(
            img,
            int(round(bx + ux * 2.6)),
            int(round(by + uy * 2.6)),
            int(round(bx + px * side * 2.0)),
            int(round(by + py * side * 2.0)),
            fletch_ramp.light if side < 0 else fletch_ramp.base,
            1,
        )
        palette.set_px(
            img,
            int(round(f0x + px * side * 1.5)),
            int(round(f0y + py * side * 1.5)),
            fletch_ramp.spec if side < 0 else fletch_ramp.dark,
        )

    # 화살대
    sx_end = tx - ux * (head_len * 0.65)
    sy_end = ty - uy * (head_len * 0.65)
    palette.draw_line(
        img,
        int(round(bx + ux * 0.8)),
        int(round(by + uy * 0.8)),
        int(round(sx_end)),
        int(round(sy_end)),
        shaft_ramp.light,
        shaft_w,
    )

    # 화살촉(삼각형 + 좌상단 하이라이트)
    base_cx = tx - ux * head_len
    base_cy = ty - uy * head_len
    tri = [
        (tx, ty),
        (base_cx + px * head_w, base_cy + py * head_w),
        (base_cx + ux * 1.0, base_cy + uy * 1.0),
        (base_cx - px * head_w, base_cy - py * head_w),
    ]
    palette.fill_polygon(img, tri, head_ramp.base)
    half_hi = [
        (tx, ty),
        (base_cx - px * head_w, base_cy - py * head_w),
        (base_cx + ux * 0.8, base_cy + uy * 0.8),
    ]
    palette.fill_polygon(img, half_hi, head_ramp.light)
    palette.set_px(img, int(round(tx)), int(round(ty)), head_ramp.spec)
    if glow_tip is not None:
        palette.blend_px(img, int(round(tx + ux)), int(round(ty + uy)), glow_tip)


def _draw_teardrop(
    cx: float,
    top_y: float,
    bot_y: float,
    max_rx: float,
    ramp: MaterialRamp,
    *,
    outline: bool = True,
) -> Image.Image:
    """윤곽선과 방향성 명암이 깔끔한 물방울/독방울/혈적 스프라이트를 생성한다."""
    c = palette.new_canvas(_SIZE)
    h = max(2.0, bot_y - top_y)
    bulb_cy = bot_y - max_rx * 0.98
    for y in range(int(math.floor(top_y)), int(math.ceil(bot_y)) + 1):
        t = (y - top_y) / h
        if t < 0.0 or t > 1.0:
            continue
        if t < 0.62:
            w = max_rx * ((t / 0.62) ** 1.15)
        else:
            u = (t - 0.62) / 0.38
            w = max_rx * math.sqrt(max(0.0, 1.0 - u * u))
        for x in range(int(math.floor(cx - w - 0.5)), int(math.ceil(cx + w + 0.5)) + 1):
            if abs(x - cx) <= w + 0.2:
                palette.set_px(c, x, y, ramp.base)

    shaded = palette.apply_shading_pass(c, ramp, light_dir=(-1.0, -1.0), contrast=1.08)
    if max_rx >= 2.5:
        hx = int(round(cx - max_rx * 0.42))
        hy = int(round(bulb_cy - max_rx * 0.15))
        palette.set_px(shaded, hx, hy, ramp.spec)
        palette.set_px(shaded, hx, hy + 1, ramp.light)
        palette.set_px(shaded, hx + 1, hy - 1, ramp.spec)
    else:
        palette.set_px(shaded, int(round(cx - max_rx * 0.3)), int(round(bulb_cy - 0.5)), ramp.spec)

    if outline:
        shaded = palette.apply_outline(shaded, ramp.outline)
    return shaded


def _draw_shield_mask(
    cx: float,
    top_y: int,
    bot_y: int,
    half_w: float,
) -> Image.Image:
    """대칭형 클래식 히터/카이트 방패 마스크 이미지를 생성한다."""
    c = palette.new_canvas(_SIZE)
    mid_y = int(round(top_y + (bot_y - top_y) * 0.48))
    for y in range(top_y, bot_y + 1):
        if y <= mid_y:
            t = (y - top_y) / max(1, mid_y - top_y)
            w = half_w * (0.94 + 0.06 * math.sin(t * math.pi))
        else:
            u = (y - mid_y) / max(1, bot_y - mid_y)
            w = half_w * ((1.0 - u) ** 0.72)
        if w < 0.3:
            if y == bot_y:
                palette.set_px(c, int(round(cx)), y, (255, 255, 255, 255))
            continue
        x0 = int(math.ceil(cx - w))
        x1 = int(math.floor(cx + w))
        palette.draw_hline(c, x0, x1, y, (255, 255, 255, 255))
    return c


def _clip_to_safe_margin(img: Image.Image, lo: int = 2, hi: int = 29) -> Image.Image:
    """모든 가시 픽셀을 `lo..hi` 안전 영역 안에 둔다(상태이상 프레임리스 규격)."""
    out = img.copy().convert("RGBA")
    px = out.load()
    for y in range(out.height):
        for x in range(out.width):
            if not (lo <= x <= hi and lo <= y <= hi):
                px[x, y] = (0, 0, 0, 0)
    return out


# ---------------------------------------------------------------------------
# 액티브 스킬 15종 (`skill:*`)
# ---------------------------------------------------------------------------


def _skill_whirlwind() -> Image.Image:
    """회오리 베기(melee): 날카로운 회전 강철 검날 초승달 2개 + 중앙 회전 검신."""
    art = palette.new_canvas(_SIZE)
    silver = _RAMPS["silver"]
    iron = _RAMPS["iron"]
    steel = _RAMPS["steel_dark"]
    ice = _RAMPS["ice"]
    gold = _RAMPS["gold"]

    # 회전 바람 잔상 호 (외곽)
    _draw_arc(art, 15.5, 15.5, 10.6, 175, 290, (ice.light[0], ice.light[1], ice.light[2], 140), thickness=1.4, taper=True)
    _draw_arc(art, 15.5, 15.5, 10.6, -5, 110, (ice.light[0], ice.light[1], ice.light[2], 140), thickness=1.4, taper=True)

    # 날카로운 끝으로 뻗는 2개의 회전 강철 베기 궤적 (눈동자/워셔 느낌 제거)
    blades = palette.new_canvas(_SIZE)
    for start_deg in (-160, 20):
        steps = 44
        pts_outer: list[tuple[float, float]] = []
        pts_inner: list[tuple[float, float]] = []
        for i in range(steps + 1):
            t = i / steps
            ang = math.radians(start_deg + 135.0 * t)
            # 바깥으로 살짝 벌어지며 뾰족한 칼끝처럼 마무리
            ro = 7.4 + 3.4 * t
            width = (0.3 + 3.4 * math.sin((t ** 0.7) * math.pi)) * (1.0 - 0.15 * t)
            ri = max(3.0, ro - width)
            pts_outer.append((15.5 + math.cos(ang) * ro, 15.5 + math.sin(ang) * ro))
            pts_inner.append((15.5 + math.cos(ang) * ri, 15.5 + math.sin(ang) * ri))
        poly = pts_outer + list(reversed(pts_inner))
        palette.fill_polygon(blades, poly, iron.base)
        for i in range(5, steps + 1):
            t = i / steps
            ox, oy = pts_outer[i]
            palette.set_px(blades, int(round(ox)), int(round(oy)), (255, 255, 255, 255) if t > 0.65 else silver.spec)
            if t > 0.45:
                mx = ox * 0.6 + pts_inner[i][0] * 0.4
                my = oy * 0.6 + pts_inner[i][1] * 0.4
                palette.set_px(blades, int(round(mx)), int(round(my)), silver.light)
        for i in range(4, steps - 6):
            ix, iy = pts_inner[i]
            palette.set_px(blades, int(round(ix)), int(round(iy)), ice.base if i > 20 else steel.dark)

    blades = palette.apply_outline(blades, steel.outline)
    art = palette.stamp_overlay(art, blades)

    # 중앙 회전하는 대각 검신 + 황금 크로스가드 (무기 스킬임이 즉각 인지됨)
    sw = palette.new_canvas(_SIZE)
    # 검날
    palette.fill_polygon(sw, ((10, 21), (19, 10), (21, 10), (21, 12), (12, 21)), silver.light)
    palette.draw_line(sw, 12, 19, 20, 11, (255, 255, 255, 255), 1)
    # 가드 & 손잡이
    palette.draw_line(sw, 10, 17, 15, 22, gold.light, 2)
    palette.draw_line(sw, 9, 22, 12, 19, _RAMPS["wood"].base, 2)
    palette.set_px(sw, 9, 22, gold.spec)
    sw = palette.apply_outline(sw, steel.outline)
    art = palette.stamp_overlay(art, sw)

    # 날카로운 절삭 섬광
    palette.set_px(art, 25, 11, (255, 255, 255, 255))
    palette.set_px(art, 6, 20, (255, 255, 255, 255))

    return _compose_skill(
        art,
        "melee",
        (56, 189, 248),
        glow_r=12.0,
        glow_alpha=100,
        secondary_glow=(15.5, 15.5, 6.5, (226, 232, 240), 75),
    )


def _skill_ground_slam() -> Image.Image:
    """대지 강타(melee): 내리찍는 강철 전투망치 + 날카로운 황금 대지 균열."""
    art = palette.new_canvas(_SIZE)
    stone = _RAMPS["stone"]
    slate = _RAMPS["slate"]
    wood = _RAMPS["wood"]
    iron = _RAMPS["iron"]
    steel = _RAMPS["steel_dark"]
    gold = _RAMPS["gold"]
    amber = _RAMPS["amber"]

    # 하단 어두운 암석 지면 + 뾰족한 각진 황금 균열
    ground = palette.new_canvas(_SIZE)
    palette.fill_polygon(ground, ((4, 21), (27, 21), (27, 27), (4, 27)), slate.base)
    palette.draw_hline(ground, 4, 27, 21, stone.light)
    palette.fill_rect(ground, 5, 24, 11, 26, slate.dark)
    palette.fill_rect(ground, 20, 23, 26, 26, slate.dark)
    # 얇고 날카로운 갈라진 대지 틈 (지그재그)
    cracks = (
        ((15, 21), (11, 23), (8, 22), (5, 25)),
        ((16, 21), (20, 23), (23, 22), (26, 25)),
        ((15, 21), (13, 25), (12, 27)),
        ((16, 21), (18, 24), (19, 27)),
    )
    for path in cracks:
        for i in range(len(path) - 1):
            palette.draw_line(ground, path[i][0], path[i][1], path[i + 1][0], path[i + 1][1], amber.outline, 2)
        for i in range(len(path) - 1):
            palette.draw_line(ground, path[i][0], path[i][1], path[i + 1][0], path[i + 1][1], amber.base, 1)
    # 충돌 중심부에서 빛나는 황백 균열 핵심
    palette.draw_line(ground, 15, 21, 11, 23, gold.spec, 1)
    palette.draw_line(ground, 16, 21, 20, 23, gold.spec, 1)
    art = palette.stamp_overlay(art, ground)

    # 충격파 상승 아크
    _draw_arc(art, 15.5, 20.5, 9.2, 198, 342, (amber.light[0], amber.light[1], amber.light[2], 195), thickness=1.5, taper=True)
    _draw_arc(art, 15.5, 20.5, 11.4, 212, 328, (gold.spec[0], gold.spec[1], gold.spec[2], 140), thickness=1.1, taper=True)

    # 묵직한 강철 전투망치 (선명한 T자 망치 비율 + 목재 자루)
    hammer = palette.new_canvas(_SIZE)
    palette.draw_line(hammer, 16, 13, 24, 5, wood.dark, 3)
    palette.draw_line(hammer, 16, 13, 23, 6, wood.light, 1)
    palette.set_px(hammer, 24, 5, gold.spec)
    # 챔퍼 처리된 강철 헤드
    head_pts = ((9, 12), (11, 9), (19, 8), (21, 11), (21, 16), (19, 18), (11, 19), (9, 16))
    palette.fill_polygon(hammer, head_pts, iron.base)
    palette.fill_polygon(hammer, ((9, 12), (11, 9), (19, 8), (19, 11), (9, 13)), iron.light)
    palette.fill_polygon(hammer, ((10, 16), (21, 14), (21, 16), (19, 18), (11, 19)), steel.dark)
    # 중앙 황금 밴드
    palette.draw_line(hammer, 14, 9, 16, 18, gold.base, 2)
    palette.draw_line(hammer, 14, 9, 15, 13, gold.spec, 1)
    palette.set_px(hammer, 11, 10, (255, 255, 255, 255))
    palette.set_px(hammer, 10, 11, iron.spec)
    hammer = palette.apply_outline(hammer, steel.outline)
    art = palette.stamp_overlay(art, hammer)

    # 충돌 순간 팽창하는 황백 섬광
    _draw_4star(art, 15, 20, 3, (255, 255, 255, 255), amber.light, gold.spec, diag=True)
    palette.fill_ellipse(art, 15.5, 20.5, 4.2, 1.3, (255, 248, 196, 210), blend=True)

    # 튀어 오르는 각진 돌 파편
    for rx, ry in ((6, 17), (8, 14), (24, 17), (25, 13)):
        palette.set_px(art, rx, ry, stone.light)
        palette.set_px(art, rx + 1, ry, stone.base)
        palette.set_px(art, rx, ry + 1, stone.dark)

    return _compose_skill(
        art,
        "melee",
        (245, 158, 11),
        glow_cx=15.5,
        glow_cy=20.0,
        glow_r=12.5,
        glow_alpha=125,
    )


def _skill_piercing_lunge() -> Image.Image:
    """돌진 찌르기(melee): 길고 예리한 대각 창날 + 붉은 관통 충격 콘·선혈 방울."""
    art = palette.new_canvas(_SIZE)
    wood = _RAMPS["wood"]
    iron = _RAMPS["iron"]
    silver = _RAMPS["silver"]
    steel = _RAMPS["steel_dark"]
    bleed = _RAMPS["bleed"]

    # 빠른 돌진 스피드 라인(후방 진홍 트레일)
    for x0, y0, ln, col in (
        (5, 22, 9, bleed.base),
        (9, 26, 9, bleed.base),
        (6, 25, 10, bleed.light),
        (11, 22, 7, bleed.spec),
    ):
        palette.draw_line(art, x0, y0, x0 + ln, y0 - ln, (col[0], col[1], col[2], 175), 1, blend=True)

    # 창날 뒤에 펼쳐지는 얇은 관통 바람/혈기 충격 콘 (창날 얼굴을 가리지 않음!)
    _draw_arc(art, 14.5, 16.5, 5.2, 195, 315, (bleed.light[0], bleed.light[1], bleed.light[2], 210), thickness=1.5, taper=True)
    _draw_arc(art, 14.5, 16.5, 5.2, -15, 75, (bleed.spec[0], bleed.spec[1], bleed.spec[2], 185), thickness=1.3, taper=True)

    # 예리하고 긴 강철 창
    spear = palette.new_canvas(_SIZE)
    palette.draw_line(spear, 5, 26, 15, 16, wood.dark, 3)
    palette.draw_line(spear, 5, 26, 15, 16, wood.light, 1)
    # 작은 철제 날개 가드
    palette.draw_line(spear, 12, 15, 16, 19, iron.base, 2)
    palette.set_px(spear, 12, 15, silver.spec)
    # 길고 날카로운 다이아몬드 창날
    tip_poly = ((26, 5), (18, 9), (13, 15), (16, 18), (22, 13))
    palette.fill_polygon(spear, tip_poly, iron.base)
    palette.fill_polygon(spear, ((26, 5), (18, 9), (13, 15)), silver.light)
    palette.fill_polygon(spear, ((26, 5), (16, 18), (22, 13)), steel.dark)
    palette.draw_line(spear, 25, 6, 15, 16, (255, 255, 255, 255), 1)
    palette.set_px(spear, 26, 5, (255, 255, 255, 255))
    # 창끝 선홍 핏기
    palette.set_px(spear, 24, 7, bleed.light)
    palette.set_px(spear, 23, 8, bleed.base)
    spear = palette.apply_outline(spear, steel.outline)
    art = palette.stamp_overlay(art, spear)

    # 우상단 찌르기 끝에서 튀는 작고 선명한 선혈 방울 3개
    for bx, by in ((25, 13), (20, 6), (9, 15)):
        palette.fill_rect(art, bx, by, bx + 1, by + 1, bleed.base)
        palette.set_px(art, bx, by, bleed.spec)
        palette.set_px(art, bx + 1, by + 1, bleed.dark)
    palette.set_px(art, 25, 14, bleed.light)
    palette.set_px(art, 20, 5, bleed.light)

    return _compose_skill(
        art,
        "melee",
        (220, 38, 38),
        glow_cx=19.0,
        glow_cy=12.0,
        glow_r=12.0,
        glow_alpha=125,
    )


def _skill_shield_bash() -> Image.Image:
    """방패 강타(melee): 선명한 강철 히터 방패 + 분리된 황금 충격파 & 기절 별."""
    art = palette.new_canvas(_SIZE)
    iron = _RAMPS["iron"]
    silver = _RAMPS["silver"]
    steel = _RAMPS["steel_dark"]
    gold = _RAMPS["gold"]
    lt = _RAMPS["lightning"]

    # 후방 돌진 속도선
    for yy, xx in ((10, 4), (15, 3), (20, 4)):
        palette.draw_line(art, xx, yy, xx + 3, yy, (silver.light[0], silver.light[1], silver.light[2], 145), 1, blend=True)

    # 좌측~중앙 선명한 강철/은빛 히터 방패 (금색 과잉 제거해 충격파와 확실히 분리)
    shield = palette.new_canvas(_SIZE)
    outer = ((6, 7), (15, 6), (18, 10), (17, 18), (11, 24), (6, 19), (5, 12))
    palette.fill_polygon(shield, outer, steel.base)
    palette.fill_polygon(shield, ((6, 7), (15, 6), (11, 14), (5, 12)), silver.light)
    palette.fill_polygon(shield, ((6, 7), (11, 14), (6, 19), (5, 12)), iron.base)
    # 얇은 강철-골드 외곽 림 + 십자 리벳
    palette.draw_line(shield, 15, 6, 18, 10, (255, 255, 255, 255), 1)
    palette.draw_line(shield, 18, 10, 17, 18, silver.spec, 1)
    palette.draw_line(shield, 6, 7, 15, 6, gold.light, 1)
    palette.draw_line(shield, 11, 8, 11, 22, steel.dark, 2)
    palette.draw_line(shield, 6, 14, 17, 14, steel.dark, 2)
    palette.fill_circle(shield, 11.5, 14.0, 2.0, gold.base)
    palette.set_px(shield, 11, 13, lt.spec)
    palette.set_px(shield, 7, 8, (255, 255, 255, 255))
    shield = palette.apply_outline(shield, steel.outline)
    art = palette.stamp_overlay(art, shield)

    # 방패 우측과 1~2px 간격을 두고 뿜어져 나오는 황금 충격파 아크
    _draw_arc(art, 15.5, 15.0, 6.2, -52, 52, (gold.light[0], gold.light[1], gold.light[2], 235), thickness=1.6, taper=True)
    _draw_arc(art, 17.5, 15.0, 7.6, -42, 42, (lt.spec[0], lt.spec[1], lt.spec[2], 190), thickness=1.2, taper=True)

    # 우상/우하 열린 공간의 선명한 황금 기절 별 2개
    _draw_4star(art, 23, 9, 3, (255, 255, 255, 255), gold.base, lt.light, diag=False)
    _draw_4star(art, 24, 19, 2, (255, 255, 255, 255), gold.light, lt.spec)

    return _compose_skill(
        art,
        "melee",
        (250, 204, 21),
        glow_cx=21.0,
        glow_cy=14.5,
        glow_r=10.5,
        glow_alpha=120,
        secondary_glow=(10.5, 15.0, 8.5, (148, 163, 184), 65),
    )


def _skill_berserk_roar() -> Image.Image:
    """광전사의 절규(melee): 포효하는 뿔 달린 해골 + 좌우 외곽 파동 괄호 `(( ))`."""
    art = palette.new_canvas(_SIZE)
    bone = _RAMPS["bone"]
    blood = _RAMPS["blood"]
    bleed = _RAMPS["bleed"]
    gold = _RAMPS["gold"]
    amber = _RAMPS["amber"]

    # 좌우 외곽 포효 음파 호 (귀마개처럼 붙지 않게 머리에서 띄워서 배치!)
    _draw_arc(art, 15.5, 16.5, 8.8, 148, 212, (bleed.light[0], bleed.light[1], bleed.light[2], 215), thickness=1.3, taper=True)
    _draw_arc(art, 15.5, 16.5, 11.2, 152, 208, (amber.light[0], amber.light[1], amber.light[2], 175), thickness=1.1, taper=True)
    _draw_arc(art, 15.5, 16.5, 8.8, -32, 32, (bleed.light[0], bleed.light[1], bleed.light[2], 215), thickness=1.3, taper=True)
    _draw_arc(art, 15.5, 16.5, 11.2, -28, 28, (amber.light[0], amber.light[1], amber.light[2], 175), thickness=1.1, taper=True)

    # 날카로운 뿔 달린 포효 해골
    skull = palette.new_canvas(_SIZE)
    # 짙은 청동-상아 굽은 황소 뿔 (두개골과 명도 분리)
    horn_l = ((11, 11), (8, 9), (7, 5), (9, 6), (10, 8), (13, 10))
    horn_r = ((20, 11), (23, 9), (24, 5), (22, 6), (21, 8), (18, 10))
    palette.fill_polygon(skull, horn_l, amber.base)
    palette.fill_polygon(skull, horn_r, amber.dark)
    palette.draw_line(skull, 7, 5, 10, 9, gold.spec, 1)
    palette.draw_line(skull, 24, 5, 21, 9, gold.light, 1)

    # 둥근 두개골과 파인 광대뼈
    palette.fill_ellipse(skull, 15.5, 12.8, 4.7, 4.2, bone.base)
    palette.fill_ellipse(skull, 14.3, 11.5, 2.7, 2.0, bone.light)
    palette.fill_polygon(skull, ((11, 15), (20, 15), (19, 23), (12, 23)), bone.base)
    # 볼 패임 (해골 인상 강화)
    palette.set_px(skull, 11, 17, bone.dark)
    palette.set_px(skull, 20, 17, bone.dark)
    palette.set_px(skull, 13, 10, bone.spec)
    palette.draw_vline(skull, 19, 13, 21, bone.dark)

    # 크게 벌린 아치형 포효 입 + 날카로운 송곳니
    palette.fill_polygon(skull, ((12, 18), (19, 18), (18, 22), (13, 22)), blood.outline)
    palette.fill_rect(skull, 13, 19, 18, 21, blood.dark)
    for tx in (12, 14, 17, 19):
        palette.set_px(skull, tx, 18, bone.spec)
    palette.set_px(skull, 13, 22, bone.light)
    palette.set_px(skull, 18, 22, bone.light)

    # 사나운 황금 광폭 눈구멍
    palette.draw_line(skull, 12, 13, 14, 14, gold.spec, 1)
    palette.set_px(skull, 13, 14, amber.base)
    palette.draw_line(skull, 19, 13, 17, 14, gold.spec, 1)
    palette.set_px(skull, 18, 14, amber.base)
    # 코 구멍
    palette.set_px(skull, 15, 16, blood.outline)
    palette.set_px(skull, 16, 16, blood.outline)

    skull = palette.apply_outline(skull, blood.outline)
    art = palette.stamp_overlay(art, skull)

    return _compose_skill(
        art,
        "melee",
        (225, 29, 72),
        glow_cx=15.5,
        glow_cy=16.5,
        glow_r=12.5,
        glow_alpha=125,
        secondary_glow=(15.5, 9.0, 8.0, (251, 191, 36), 65),
    )


def _skill_arrow_volley() -> Image.Image:
    """연발 사격(ranged): 일정 간격으로 깔끔하게 분리된 4발 부채꼴 화살 일제사격."""
    art = palette.new_canvas(_SIZE)
    silver = _RAMPS["silver"]
    wood = _RAMPS["wood"]
    bone = _RAMPS["bone"]
    gold = _RAMPS["gold"]

    # 4발을 겹침 없이 명확한 간격의 대각 부채꼴로 정렬
    arrows = (
        (24, 9, 12, 6, bone),
        (26, 16, 11, 11, gold),
        (22, 22, 7, 15, bone),
        (16, 25, 5, 19, gold),
    )
    for tx, ty, bx, by, _ in arrows:
        dx, dy = bx - tx, by - ty
        ln = math.hypot(dx, dy) or 1.0
        palette.draw_line(
            art,
            int(round(bx)),
            int(round(by)),
            int(round(bx + dx / ln * 3.0)),
            int(round(by + dy / ln * 3.0)),
            (226, 232, 240, 125),
            1,
            blend=True,
        )

    arrow_layer = palette.new_canvas(_SIZE)
    for tx, ty, bx, by, framp in arrows:
        _draw_arrow_sprite(
            arrow_layer,
            tx,
            ty,
            bx,
            by,
            silver,
            wood,
            framp,
            head_len=4.0,
            head_w=1.9,
            shaft_w=1,
            glow_tip=(255, 255, 255, 190),
        )
    arrow_layer = palette.apply_outline(arrow_layer, _RAMPS["iron"].outline)
    art = palette.stamp_overlay(art, arrow_layer)

    return _compose_skill(
        art,
        "ranged",
        (52, 211, 153),
        glow_cx=17.0,
        glow_cy=16.0,
        glow_r=12.0,
        glow_alpha=100,
    )


def _skill_venom_rain() -> Image.Image:
    """독화살 비(ranged): 가파르게 떨어지는 맹독 화살(밝은 뼈/목재 대 + 독촉) + 독방울."""
    art = palette.new_canvas(_SIZE)
    poison = _RAMPS["poison"]
    bone = _RAMPS["bone"]
    emerald = _RAMPS["emerald"]

    # 상단 독안개 아크
    palette.fill_ellipse(art, 15.5, 6.6, 10.5, 2.4, (poison.base[0], poison.base[1], poison.base[2], 125), blend=True)
    palette.fill_ellipse(art, 14.0, 6.0, 6.0, 1.5, (poison.spec[0], poison.spec[1], poison.spec[2], 100), blend=True)

    # 화살대는 밝은 골드-본 톤으로 어두운 녹색 배경 위에서 100% 선명하게 분리!
    arrows = (
        (9, 21, 6, 7),
        (16, 25, 13, 7),
        (23, 21, 20, 8),
    )
    for tx, ty, bx, by in arrows:
        palette.draw_line(
            art,
            bx,
            by,
            bx - 1,
            max(4, by - 2),
            (poison.spec[0], poison.spec[1], poison.spec[2], 150),
            1,
            blend=True,
        )

    layer = palette.new_canvas(_SIZE)
    for tx, ty, bx, by in arrows:
        _draw_arrow_sprite(
            layer,
            tx,
            ty,
            bx,
            by,
            poison,
            bone,
            emerald,
            head_len=4.4,
            head_w=2.1,
            shaft_w=1,
            glow_tip=(217, 249, 157, 220),
        )
    layer = palette.apply_outline(layer, poison.outline)
    art = palette.stamp_overlay(art, layer)

    # 떨어지는 맹독 물방울 (식물 새싹 느낌 제거)
    for dx, dy in ((12, 16), (20, 15), (7, 25), (22, 25), (16, 27)):
        palette.set_px(art, dx, dy - 1, poison.spec)
        palette.set_px(art, dx, dy, poison.light)
        palette.set_px(art, dx, dy + 1, poison.base)

    return _compose_skill(
        art,
        "ranged",
        (34, 197, 94),
        glow_cx=15.5,
        glow_cy=17.5,
        glow_r=12.5,
        glow_alpha=120,
    )


def _draw_assassin_mask(dx: int = 0) -> Image.Image:
    """우측으로 돌진하는 날렵한 후드 암살자 실루엣 마스크."""
    m = palette.new_canvas(_SIZE)
    # 뾰족하게 앞으로 숙인 도적 후드 (버섯머리 느낌 제거)
    hood = ((14 + dx, 12), (16 + dx, 7), (21 + dx, 8), (22 + dx, 11), (19 + dx, 13))
    palette.fill_polygon(m, hood, (255, 255, 255, 255))
    # 앞으로 숙인 몸통/망토
    torso = ((15 + dx, 12), (21 + dx, 12), (22 + dx, 18), (15 + dx, 20), (11 + dx, 21), (10 + dx, 17))
    palette.fill_polygon(m, torso, (255, 255, 255, 255))
    # 뒤로 길게 휘날리는 망토 꼬리
    cape = ((13 + dx, 14), (7 + dx, 17), (10 + dx, 20), (14 + dx, 18))
    palette.fill_polygon(m, cape, (255, 255, 255, 255))
    # 역동적 질주 다리
    palette.draw_line(m, 16 + dx, 19, 12 + dx, 25, (255, 255, 255, 255), 2)
    palette.draw_line(m, 19 + dx, 18, 22 + dx, 24, (255, 255, 255, 255), 2)
    return m


def _skill_shadow_step() -> Image.Image:
    """그림자 도약(ranged): 어두운 남보라 후드 대시 + 고대비 시안·바이올렛 잔상."""
    art = palette.new_canvas(_SIZE)
    shadow_silk = _RAMPS["shadow_silk"]
    aether = _RAMPS["aether"]
    crystal = _RAMPS["crystal"]
    silver = _RAMPS["silver"]

    # 좌측 시안-바이올렛 잔상(afterimage) 실루엣 + 블링크 스캔라인
    ghost_mask = _draw_assassin_mask(dx=-7)
    gp = ghost_mask.load()
    for y in range(_SIZE):
        for x in range(_SIZE):
            if gp[x, y][3] > 0:
                if (y % 2) == 0:
                    col = crystal.light if x > 10 else aether.light
                    palette.blend_px(art, x, y, (col[0], col[1], col[2], 145))
                else:
                    palette.blend_px(art, x, y, (aether.dark[0], aether.dark[1], aether.dark[2], 95))

    # 중앙 전이 블링크 궤적
    for yy, col, x0, x1 in (
        (9, crystal.spec, 8, 17),
        (13, aether.light, 6, 16),
        (17, crystal.light, 7, 17),
        (21, aether.spec, 9, 18),
    ):
        palette.draw_line(art, x0, yy, x1, yy, (col[0], col[1], col[2], 210), 1, blend=True)

    # 메인 돌진 후드 암살자 (내부는 짙은 남보라, 외곽은 밝은 시안·보라 림 라이트!)
    hero_mask = _draw_assassin_mask(dx=1)
    hero = palette.new_canvas(_SIZE)
    hp = hero_mask.load()
    out_px = hero.load()
    for y in range(_SIZE):
        for x in range(_SIZE):
            if hp[x, y][3] == 0:
                continue
            top_e = y == 0 or hp[x, y - 1][3] == 0
            left_e = x == 0 or hp[x - 1, y][3] == 0
            right_e = x == _SIZE - 1 or hp[x + 1, y][3] == 0
            if right_e or top_e:
                out_px[x, y] = crystal.light if x >= 17 else aether.spec
            elif left_e:
                out_px[x, y] = aether.light
            else:
                out_px[x, y] = shadow_silk.base if y < 16 else shadow_silk.dark

    # 날카로운 시안 눈빛 + 단검 섬광
    palette.set_px(hero, 21, 10, (255, 255, 255, 255))
    palette.set_px(hero, 20, 10, crystal.spec)
    palette.draw_line(hero, 22, 16, 26, 13, silver.spec, 1)
    palette.set_px(hero, 26, 13, crystal.spec)
    hero = palette.apply_outline(hero, shadow_silk.outline)
    art = palette.stamp_overlay(art, hero)

    palette.set_px(art, 25, 8, crystal.spec)
    palette.set_px(art, 7, 11, aether.spec)
    palette.set_px(art, 10, 24, crystal.light)

    return _compose_skill(
        art,
        "ranged",
        (192, 132, 252),
        glow_cx=15.0,
        glow_cy=15.0,
        glow_r=12.5,
        glow_alpha=125,
        secondary_glow=(21.5, 13.0, 8.5, (56, 189, 248), 115),
    )


def _skill_grappling_hook() -> Image.Image:
    """갈고리 견인(ranged): 빈 구멍이 보이는 사슬 고리 + 3발톱 금속 갈고리."""
    art = palette.new_canvas(_SIZE)
    iron = _RAMPS["iron"]
    silver = _RAMPS["silver"]
    steel = _RAMPS["steel_dark"]
    frost = _RAMPS["frost_iron"]
    ice = _RAMPS["ice"]

    # 견인 서리-청색 속도 궤적
    palette.draw_line(art, 6, 21, 17, 10, (ice.light[0], ice.light[1], ice.light[2], 190), 1, blend=True)
    palette.draw_line(art, 10, 26, 21, 15, (ice.base[0], ice.base[1], ice.base[2], 175), 1, blend=True)

    hook = palette.new_canvas(_SIZE)
    # 빈 구멍이 뚫린 강철 사슬 링크 4마디 (좌하단 -> 중앙)
    for i in range(4):
        cx = 6 + i * 3
        cy = 25 - i * 3
        col = silver.light if i % 2 == 0 else iron.base
        palette.draw_line(hook, cx - 1, cy, cx, cy - 1, col, 1)
        palette.draw_line(hook, cx, cy - 1, cx + 1, cy, silver.spec if i % 2 == 0 else iron.light, 1)
        palette.draw_line(hook, cx + 1, cy, cx, cy + 1, iron.dark, 1)
        palette.draw_line(hook, cx, cy + 1, cx - 1, cy, col, 1)
        # 고리 사이 연결핀
        if i < 3:
            palette.set_px(hook, cx + 1, cy - 1, silver.spec)
            palette.set_px(hook, cx + 2, cy - 2, steel.base)

    # 중앙 갈고리 줄기 + 칼라 링
    palette.draw_line(hook, 16, 15, 24, 7, iron.base, 2)
    palette.draw_line(hook, 16, 15, 23, 8, silver.spec, 1)
    palette.fill_circle(hook, 16.0, 15.0, 1.8, frost.base)
    palette.set_px(hook, 15, 14, silver.spec)

    # 3발톱 갈고리 머리
    palette.fill_polygon(hook, ((26, 5), (21, 6), (24, 10)), silver.light)
    palette.set_px(hook, 26, 5, (255, 255, 255, 255))
    claw_top = ((21, 9), (16, 6), (13, 8), (15, 10), (17, 8), (20, 11))
    palette.fill_polygon(hook, claw_top, frost.light)
    palette.set_px(hook, 13, 8, (255, 255, 255, 255))
    palette.set_px(hook, 16, 6, silver.spec)
    claw_bot = ((22, 11), (25, 16), (23, 19), (21, 17), (23, 15), (20, 12))
    palette.fill_polygon(hook, claw_bot, frost.base)
    palette.set_px(hook, 23, 19, silver.spec)
    palette.set_px(hook, 24, 16, frost.light)

    hook = palette.apply_outline(hook, steel.outline)
    art = palette.stamp_overlay(art, hook)

    # 힐 십자(+)처럼 보이지 않는 대각 다이아몬드 얼음 조각 반짝임
    palette.fill_diamond(art, 9.5, 10.5, 1.5, 1.5, ice.light)
    palette.set_px(art, 9, 10, (255, 255, 255, 255))
    palette.set_px(art, 25, 21, ice.spec)
    palette.set_px(art, 26, 12, ice.light)

    return _compose_skill(
        art,
        "ranged",
        (56, 189, 248),
        glow_cx=19.5,
        glow_cy=12.0,
        glow_r=12.0,
        glow_alpha=110,
    )


def _skill_hunters_mark() -> Image.Image:
    """사냥꾼의 표식(ranged): 진홍 정밀 조준선 + 깨진 황금 방패 셰브런."""
    art = palette.new_canvas(_SIZE)
    bleed = _RAMPS["bleed"]
    ruby = _RAMPS["ruby"]
    gold = _RAMPS["gold"]

    ring = palette.new_canvas(_SIZE)
    # 얇고 날렵한 원형 조준 링
    for y in range(4, 28):
        for x in range(4, 28):
            d = math.hypot(x - 15.5, y - 15.5)
            if 7.3 <= d <= 8.8:
                col = ruby.light if (x < 16 and y < 16) else (ruby.base if y < 20 else ruby.dark)
                palette.set_px(ring, x, y, col)
    _draw_arc(ring, 15.5, 15.5, 7.9, 195, 258, ruby.spec, thickness=1.0, blend=False)
    # 4방위 뾰족한 조준 눈금
    palette.fill_rect(ring, 15, 5, 16, 9, gold.light)
    palette.fill_rect(ring, 15, 22, 16, 26, gold.base)
    palette.fill_rect(ring, 5, 15, 9, 16, gold.light)
    palette.fill_rect(ring, 22, 15, 26, 16, gold.base)
    palette.set_px(ring, 15, 5, (255, 255, 255, 255))
    palette.set_px(ring, 5, 15, (255, 255, 255, 255))
    ring = palette.apply_outline(ring, bleed.outline)
    art = palette.stamp_overlay(art, ring)

    # 중앙 갈라진 방어구(armor_break) 소형 이중 셰브런(날카로운 V-크랙)
    chev = palette.new_canvas(_SIZE)
    palette.draw_line(chev, 11, 13, 14, 17, gold.light, 2)
    palette.draw_line(chev, 20, 13, 17, 17, gold.base, 2)
    # 중앙 하단 깨진 틈 강조 + 파편 점
    palette.set_px(chev, 11, 13, (255, 255, 255, 255))
    palette.set_px(chev, 15, 19, gold.spec)
    palette.set_px(chev, 16, 19, gold.base)
    chev = palette.apply_outline(chev, ruby.outline)
    art = palette.stamp_overlay(art, chev)

    # 정중앙 과녁 코어
    palette.set_px(art, 15, 12, (255, 255, 255, 255))
    palette.set_px(art, 16, 12, ruby.spec)
    palette.set_px(art, 15, 13, ruby.light)
    palette.set_px(art, 16, 13, ruby.base)

    return _compose_skill(
        art,
        "ranged",
        (244, 63, 94),
        glow_cx=15.5,
        glow_cy=15.5,
        glow_r=12.0,
        glow_alpha=115,
    )


def _skill_vital_surge() -> Image.Image:
    """활력 파동(magic): 선명한 치유 파동 고리 + 에메랄드 하트·십자·곡선 잎사귀."""
    art = palette.new_canvas(_SIZE)
    emerald = _RAMPS["emerald"]
    stamina = _RAMPS["stamina"]
    herb = _RAMPS["herb"]
    ice = _RAMPS["ice"]

    # 외곽 치유 파동 링 (하트와 확실히 분리)
    _draw_arc(art, 15.5, 15.5, 10.6, 0, 360, (stamina.light[0], stamina.light[1], stamina.light[2], 145), thickness=1.2)
    _draw_arc(art, 15.5, 15.5, 8.6, 210, 330, (ice.spec[0], ice.spec[1], ice.spec[2], 150), thickness=1.1, taper=True)

    # 양옆으로 우아하게 뻗은 잎사귀 받침
    leaves = palette.new_canvas(_SIZE)
    palette.fill_polygon(leaves, ((15, 24), (9, 23), (7, 19), (12, 20)), herb.light)
    palette.fill_polygon(leaves, ((16, 24), (22, 23), (24, 19), (19, 20)), emerald.base)
    palette.set_px(leaves, 8, 20, herb.spec)
    palette.set_px(leaves, 23, 20, herb.light)
    leaves = palette.apply_outline(leaves, emerald.outline)
    art = palette.stamp_overlay(art, leaves)

    # 중앙 살짝 콤팩트해진 선명한 에메랄드 하트
    heart = palette.new_canvas(_SIZE)
    palette.fill_circle(heart, 12.6, 12.5, 3.2, emerald.base)
    palette.fill_circle(heart, 18.4, 12.5, 3.2, emerald.base)
    palette.fill_polygon(heart, ((9.4, 13.7), (21.6, 13.7), (15.5, 22.0)), emerald.base)
    heart = palette.apply_shading_pass(heart, emerald, light_dir=(-1.0, -1.0), contrast=1.1)
    palette.set_px(heart, 11, 11, (255, 255, 255, 255))
    palette.set_px(heart, 12, 10, emerald.spec)
    heart = palette.apply_outline(heart, emerald.outline)
    art = palette.stamp_overlay(art, heart)

    # 백색 치유 십자(+)
    palette.fill_rect(art, 15, 12, 16, 17, (255, 255, 255, 255))
    palette.fill_rect(art, 13, 14, 18, 15, (255, 255, 255, 255))

    _draw_4star(art, 7, 8, 2, (255, 255, 255, 255), stamina.light)
    _draw_4star(art, 24, 8, 2, (255, 255, 255, 255), ice.light)

    return _compose_skill(
        art,
        "magic",
        (52, 211, 153),
        glow_cx=15.5,
        glow_cy=15.0,
        glow_r=12.5,
        glow_alpha=125,
    )


def _skill_frost_nova() -> Image.Image:
    """서리 폭발(magic): 입체 패싯 8방 얼음 결정 별 폭발."""
    art = palette.new_canvas(_SIZE)
    ice = _RAMPS["ice"]
    crystal = _RAMPS["crystal"]
    frost = _RAMPS["frost_iron"]

    _draw_arc(art, 15.5, 15.5, 6.8, 0, 360, (crystal.base[0], crystal.base[1], crystal.base[2], 150), thickness=1.8)

    star = palette.new_canvas(_SIZE)
    for ang_deg in (45, 135, 225, 315):
        ang = math.radians(ang_deg)
        ux, uy = math.cos(ang), math.sin(ang)
        px, py = -uy, ux
        tip = (15.5 + ux * 9.0, 15.5 + uy * 9.0)
        lpt = (15.5 + ux * 2.5 + px * 2.1, 15.5 + uy * 2.5 + py * 2.1)
        rpt = (15.5 + ux * 2.5 - px * 2.1, 15.5 + uy * 2.5 - py * 2.1)
        palette.fill_polygon(star, (tip, lpt, (15.5, 15.5)), frost.light if ang_deg in (135, 225) else ice.light)
        palette.fill_polygon(star, (tip, rpt, (15.5, 15.5)), ice.dark)
        palette.draw_line(star, 15, 15, int(round(tip[0])), int(round(tip[1])), ice.spec, 1)

    for ang_deg in (0, 90, 180, 270):
        ang = math.radians(ang_deg)
        ux, uy = math.cos(ang), math.sin(ang)
        px, py = -uy, ux
        tip = (15.5 + ux * 11.2, 15.5 + uy * 11.2)
        mid_l = (15.5 + ux * 4.5 + px * 2.4, 15.5 + uy * 4.5 + py * 2.4)
        mid_r = (15.5 + ux * 4.5 - px * 2.4, 15.5 + uy * 4.5 - py * 2.4)
        palette.fill_polygon(star, (tip, mid_l, (15.5, 15.5)), crystal.light)
        palette.fill_polygon(star, (tip, mid_r, (15.5, 15.5)), ice.dark)
        palette.draw_line(star, 15, 15, int(round(tip[0])), int(round(tip[1])), (255, 255, 255, 255), 1)

    palette.fill_diamond(star, 15.5, 15.5, 3.2, 3.2, crystal.light)
    palette.fill_diamond(star, 15.5, 15.5, 1.8, 1.8, (255, 255, 255, 255))
    star = palette.apply_outline(star, ice.outline)
    art = palette.stamp_overlay(art, star)

    for fx, fy in ((7, 6), (24, 6), (7, 25), (24, 25)):
        palette.set_px(art, fx, fy, ice.spec)

    return _compose_skill(
        art,
        "magic",
        (56, 189, 248),
        glow_cx=15.5,
        glow_cy=15.5,
        glow_r=12.5,
        glow_alpha=130,
    )


def _skill_chain_lightning() -> Image.Image:
    """연쇄 번개(magic): 강렬한 비대칭 Z자 황금 번개 + 2갈래 시안 연쇄 스파크."""
    art = palette.new_canvas(_SIZE)
    lt = _RAMPS["lightning"]
    crystal = _RAMPS["crystal"]
    rune = _RAMPS["rune"]

    def _bolt(pts: tuple[tuple[int, int], ...], halo_col: RGBA, core_col: RGBA, width: int) -> None:
        for i in range(len(pts) - 1):
            palette.draw_line(
                art,
                pts[i][0],
                pts[i][1],
                pts[i + 1][0],
                pts[i + 1][1],
                (halo_col[0], halo_col[1], halo_col[2], 130),
                width + 2,
                blend=True,
            )
        for i in range(len(pts) - 1):
            palette.draw_line(art, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], core_col, width)
        for i in range(len(pts) - 1):
            palette.draw_line(art, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], (255, 255, 255, 255), 1)

    # X자 교차를 피한 극적인 Z자 메인 볼트 + 예리한 시안 분기 2갈래
    main_bolt = ((9, 5), (16, 11), (11, 13), (18, 18), (15, 20), (20, 26))
    branch_right = ((16, 11), (22, 10), (25, 6))
    branch_left = ((15, 20), (10, 19), (6, 23))

    _bolt(branch_right, rune.base, crystal.light, 1)
    _bolt(branch_left, rune.base, crystal.light, 1)
    _bolt(main_bolt, lt.dark, lt.base, 2)

    # 분기/피격 지점 전기 구체
    for nx, ny, col in ((16, 11, lt.spec), (15, 20, lt.spec), (25, 6, crystal.spec), (6, 23, crystal.spec), (20, 26, lt.spec)):
        palette.fill_circle(art, nx, ny, 1.5, (col[0], col[1], col[2], 185), blend=True)
        palette.set_px(art, nx, ny, (255, 255, 255, 255))

    return _compose_skill(
        art,
        "magic",
        (56, 189, 248),
        glow_cx=15.5,
        glow_cy=15.0,
        glow_r=12.5,
        glow_alpha=115,
        secondary_glow=(15.5, 14.5, 7.0, (250, 204, 21), 85),
    )


def _skill_meteor_strike() -> Image.Image:
    """화염 유성(magic): 유기적 Y자 용암 균열 운석 + 맹렬한 화염 혜성 꼬리."""
    art = palette.new_canvas(_SIZE)
    fire = _RAMPS["fire"]
    gold = _RAMPS["gold"]
    slate = _RAMPS["slate"]
    coal = _RAMPS["coal"]

    # 혜성 불꽃 꼬리 (톱니 모양 불꽃 혀 느낌)
    palette.fill_polygon(art, ((9, 14), (24, 5), (27, 8), (18, 22)), fire.dark)
    palette.fill_polygon(art, ((10, 15), (24, 6), (26, 8), (17, 21)), fire.base)
    palette.fill_polygon(art, ((12, 16), (23, 8), (24, 9), (16, 20)), fire.light)
    # 붉은 불꽃 혀 돌출
    palette.fill_polygon(art, ((14, 12), (20, 5), (19, 10)), fire.base)
    palette.fill_polygon(art, ((18, 19), (26, 13), (21, 15)), fire.base)
    palette.draw_line(art, 12, 18, 22, 9, fire.spec, 2)
    palette.draw_line(art, 13, 18, 21, 10, (255, 255, 255, 255), 1)

    # 거친 화산 암석 운석 (십자 `+` 느낌을 제거하고 Y자 비대칭 용암 균열 적용!)
    rock = palette.new_canvas(_SIZE)
    rock_pts = ((7, 19), (9, 15), (14, 14), (17, 17), (16, 22), (12, 25), (8, 23))
    palette.fill_polygon(rock, rock_pts, coal.base)
    palette.fill_polygon(rock, ((7, 19), (9, 15), (14, 14), (12, 19)), slate.light)
    # 크레이터 음영
    palette.fill_rect(rock, 9, 17, 10, 18, coal.dark)
    # 비대칭 Y자 마그마 균열
    palette.draw_line(rock, 12, 15, 13, 19, fire.light, 1)
    palette.draw_line(rock, 13, 19, 16, 20, gold.spec, 1)
    palette.draw_line(rock, 13, 19, 11, 23, fire.base, 1)
    # 충돌 전면 백열 화염 림
    palette.draw_line(rock, 7, 19, 8, 23, fire.light, 1)
    palette.draw_line(rock, 8, 23, 12, 25, fire.spec, 1)
    palette.set_px(rock, 9, 23, (255, 255, 255, 255))
    rock = palette.apply_outline(rock, fire.outline)
    art = palette.stamp_overlay(art, rock)

    for ex, ey, col in ((21, 5, fire.spec), (26, 11, fire.light), (16, 9, gold.spec), (6, 15, fire.light)):
        palette.set_px(art, ex, ey, col)

    return _compose_skill(
        art,
        "magic",
        (249, 115, 22),
        glow_cx=12.5,
        glow_cy=19.5,
        glow_r=12.5,
        glow_alpha=135,
        secondary_glow=(21.0, 10.0, 8.0, (250, 204, 21), 85),
    )


def _skill_crystal_aegis() -> Image.Image:
    """수정 수호막(magic): 육각 보라-시안 크리스탈 돔 장벽 + 정제된 패싯 반사."""
    art = palette.new_canvas(_SIZE)
    crystal = _RAMPS["crystal"]
    aether = _RAMPS["aether"]
    amethyst = _RAMPS["amethyst"]
    void = _RAMPS["void"]

    cx, cy = 15.5, 15.5
    ro = 10.2
    ri = 7.2
    pts_o = [(cx + ro * math.cos(math.radians(60 * i - 90)), cy + ro * math.sin(math.radians(60 * i - 90))) for i in range(6)]
    pts_i = [(cx + ri * math.cos(math.radians(60 * i - 90)), cy + ri * math.sin(math.radians(60 * i - 90))) for i in range(6)]

    hex_shield = palette.new_canvas(_SIZE)
    facet_cols = (
        amethyst.base,   # 우상
        aether.base,     # 우하
        void.base,       # 하우
        amethyst.light,  # 하좌
        crystal.base,    # 좌상
        crystal.light,   # 상좌
    )
    for i in range(6):
        palette.fill_polygon(hex_shield, (pts_o[i], pts_o[(i + 1) % 6], (cx, cy)), facet_cols[i])
    palette.fill_polygon(hex_shield, (pts_i[5], pts_i[0], pts_i[1], (cx, cy)), crystal.light)
    palette.fill_polygon(hex_shield, (pts_i[4], pts_i[5], (cx, cy)), crystal.spec)
    palette.fill_polygon(hex_shield, (pts_i[2], pts_i[3], pts_i[4], (cx, cy)), amethyst.light)
    for i in range(6):
        px0, py0 = pts_o[i]
        px1, py1 = pts_o[(i + 1) % 6]
        col = (255, 255, 255, 255) if i == 4 else (crystal.spec if i == 5 else (crystal.light if i in (0, 3) else aether.light))
        palette.draw_line(hex_shield, int(round(px0)), int(round(py0)), int(round(px1)), int(round(py1)), col, 1)
    # 매끈한 유리질 좌상단 반사광
    palette.draw_line(hex_shield, 9, 12, 14, 7, (255, 255, 255, 255), 1)
    palette.draw_line(hex_shield, 11, 14, 15, 10, crystal.spec, 1)

    hex_shield = palette.apply_outline(hex_shield, void.outline)
    art = palette.stamp_overlay(art, hex_shield)

    palette.fill_diamond(art, 15.5, 15.5, 2.2, 2.2, (255, 255, 255, 255))
    palette.set_px(art, 15, 15, crystal.spec)
    palette.set_px(art, 6, 8, crystal.spec)
    palette.set_px(art, 25, 8, aether.spec)

    return _compose_skill(
        art,
        "magic",
        (56, 224, 240),
        glow_cx=15.5,
        glow_cy=14.5,
        glow_r=12.5,
        glow_alpha=125,
        secondary_glow=(17.0, 18.0, 10.0, (168, 85, 247), 95),
    )


# ---------------------------------------------------------------------------
# 상태이상 / 버프 9종 (`status:*`) — 프레임리스 고대비, `2..29` 안전 여백
# ---------------------------------------------------------------------------


def _status_bleed() -> Image.Image:
    """출혈(neg `#DC2626`): 부드러운 곡선 베기 섬광 + 독립적인 진홍 핏방울 3개."""
    bleed = _RAMPS["bleed"]
    c = palette.new_canvas(_SIZE)

    # 꼬치 느낌을 피한, 배경으로 부드럽게 휘어 지나가는 예리한 참격 아크
    _draw_arc(c, 22.0, 23.0, 19.5, 192, 258, (bleed.light[0], bleed.light[1], bleed.light[2], 195), thickness=2.0, taper=True)
    _draw_arc(c, 22.0, 23.0, 19.5, 196, 254, (bleed.spec[0], bleed.spec[1], bleed.spec[2], 235), thickness=1.0, taper=True)

    # 서로 뚜렷이 떨어진 굵고 광택 나는 핏방울 3개
    c = palette.stamp_overlay(c, _draw_teardrop(11.0, 10.0, 23.0, 4.3, bleed))
    c = palette.stamp_overlay(c, _draw_teardrop(22.5, 5.5, 15.2, 3.3, bleed))
    c = palette.stamp_overlay(c, _draw_teardrop(21.5, 18.0, 27.0, 3.0, bleed))
    return _clip_to_safe_margin(c)


def _status_burn() -> Image.Image:
    """화상(neg `#F97316`): 날렵한 S자 주황-황백 3단 불꽃 혀."""
    fire = _RAMPS["fire"]
    gold = _RAMPS["gold"]

    outer = palette.new_canvas(_SIZE)
    flame_pts = (
        (17, 3), (18, 8), (21, 7), (23, 12), (24, 18),
        (22, 23), (19, 27), (12, 27), (9, 23),
        (7, 17), (10, 11), (11, 14), (13, 8), (15, 6),
    )
    palette.fill_polygon(outer, flame_pts, fire.base)
    palette.fill_ellipse(outer, 15.5, 20.5, 6.8, 5.8, fire.base)
    # 중간 밝은 주황 층 (2갈래 혀 모양)
    mid_pts = (
        (16, 8), (18, 13), (20, 12), (21, 18),
        (19, 25), (12, 25), (10, 19), (12, 13),
    )
    palette.fill_polygon(outer, mid_pts, fire.light)
    # 내부 노란-흰 불꽃 핵
    palette.fill_polygon(outer, ((15.5, 13), (18.5, 19), (17.5, 25), (13.5, 25), (12.5, 19)), gold.light)
    palette.fill_ellipse(outer, 15.2, 22.0, 2.0, 2.5, fire.spec)
    palette.set_px(outer, 15, 22, (255, 255, 255, 255))
    palette.set_px(outer, 22, 19, fire.dark)
    palette.set_px(outer, 21, 23, fire.dark)
    palette.set_px(outer, 17, 4, fire.light)
    palette.set_px(outer, 21, 8, fire.light)

    outer = palette.apply_outline(outer, fire.outline)

    for ex, ey in ((8, 8), (24, 6)):
        spark = palette.new_canvas(_SIZE)
        palette.fill_rect(spark, ex, ey, ex + 1, ey + 1, gold.spec)
        spark = palette.apply_outline(spark, fire.outline)
        outer = palette.stamp_overlay(outer, spark)

    return _clip_to_safe_margin(outer)


def _status_chill() -> Image.Image:
    """냉기(neg `#38BDF8`): 정밀 대칭 6방 하늘색 서리 눈꽃 결정."""
    ice = _RAMPS["ice"]
    c = palette.new_canvas(_SIZE)
    cx, cy = 15.5, 15.5

    for i in range(6):
        ang = math.radians(60 * i - 90)
        ux, uy = math.cos(ang), math.sin(ang)
        px, py = -uy, ux
        tip_x = cx + ux * 10.6
        tip_y = cy + uy * 10.6
        palette.draw_line(c, int(round(cx)), int(round(cy)), int(round(tip_x)), int(round(tip_y)), ice.base, 2)
        palette.draw_line(c, int(round(cx)), int(round(cy)), int(round(tip_x)), int(round(tip_y)), ice.spec if i in (0, 4, 5) else ice.light, 1)
        bx = cx + ux * 5.8
        by = cy + uy * 5.8
        for side in (-1.0, 1.0):
            ex = bx + (ux * 0.55 + px * side * 0.85) * 3.5
            ey = by + (uy * 0.55 + py * side * 0.85) * 3.5
            palette.draw_line(c, int(round(bx)), int(round(by)), int(round(ex)), int(round(ey)), ice.light, 1)

    palette.fill_diamond(c, cx, cy, 2.6, 2.6, ice.base)
    palette.fill_diamond(c, cx, cy, 1.5, 1.5, (255, 255, 255, 255))
    c = palette.apply_outline(c, ice.outline)
    return _clip_to_safe_margin(c)


def _status_freeze() -> Image.Image:
    """빙결(neg `#67E8F9`): 내부 인물 실루엣을 가둔 반투명 시안 얼음 큐브."""
    ice = _RAMPS["ice"]
    crystal = _RAMPS["crystal"]
    frost = _RAMPS["frost_iron"]
    slate = _RAMPS["slate"]

    cube = palette.new_canvas(_SIZE)
    top_f = ((15.5, 4), (26, 9), (15.5, 14), (5, 9))
    left_f = ((5, 9), (15.5, 14), (15.5, 27), (5, 22))
    right_f = ((15.5, 14), (26, 9), (26, 22), (15.5, 27))

    palette.fill_polygon(cube, top_f, ice.spec)
    palette.fill_polygon(cube, left_f, crystal.light)
    palette.fill_polygon(cube, right_f, ice.dark)

    # 내부에 갇힌 또렷한 인물 실루엣(머리+넓은 어깨)
    sil_col = palette.lerp_rgba(slate.dark, frost.dark, 0.30)
    palette.fill_circle(cube, 15.5, 14.8, 3.0, sil_col)
    palette.fill_polygon(cube, ((9.8, 22.8), (11.5, 18.0), (19.5, 18.0), (21.2, 22.8)), sil_col)

    # 반투명 시안 유리막 재합성 + 예리한 백색 사선 반사광
    for y in range(9, 27):
        for x in range(5, 26):
            cur = palette.get_px(cube, x, y)
            if cur[3] > 0 and x < 16 and y >= 13:
                palette.blend_px(cube, x, y, (crystal.light[0], crystal.light[1], crystal.light[2], 78))
    palette.draw_line(cube, 8, 12, 13, 22, (255, 255, 255, 235), 1, blend=True)
    palette.draw_line(cube, 11, 12, 14, 18, (255, 255, 255, 175), 1, blend=True)
    palette.draw_line(cube, 18, 13, 23, 20, (ice.spec[0], ice.spec[1], ice.spec[2], 150), 1, blend=True)
    palette.draw_line(cube, 5, 9, 15, 14, (255, 255, 255, 255), 1)
    palette.draw_line(cube, 16, 14, 26, 9, ice.spec, 1)
    palette.draw_line(cube, 15, 14, 15, 26, crystal.spec, 1)
    palette.draw_line(cube, 15, 4, 5, 9, (255, 255, 255, 255), 1)

    cube = palette.apply_outline(cube, ice.outline)
    palette.set_px(cube, 4, 6, ice.spec)
    palette.set_px(cube, 27, 6, crystal.light)
    return _clip_to_safe_margin(cube)


def _status_poison() -> Image.Image:
    """중독(neg `#22C55E`): 사나운 해골 문양이 각인된 녹색 맹독 방울 + 독 기포."""
    poison = _RAMPS["poison"]
    drop = _draw_teardrop(14.5, 4.5, 26.8, 7.6, poison, outline=True)

    dark_eye = poison.outline
    # 사나운 찌푸린 해골 눈구멍
    palette.fill_polygon(drop, ((9, 16), (13, 18), (12, 20), (9, 19)), dark_eye)
    palette.fill_polygon(drop, ((20, 16), (16, 18), (17, 20), (20, 19)), dark_eye)
    # 콧구멍
    palette.set_px(drop, 14, 20, dark_eye)
    palette.set_px(drop, 15, 20, dark_eye)
    # 앙다문 해골 이빨 틈 (딸기 씨앗/미소 느낌 제거!)
    palette.fill_rect(drop, 12, 23, 17, 24, dark_eye)
    palette.set_px(drop, 13, 23, poison.base)
    palette.set_px(drop, 15, 23, poison.base)
    palette.set_px(drop, 17, 24, poison.dark)
    # 좌상단 유리질 반사 하이라이트
    palette.set_px(drop, 10, 13, (255, 255, 255, 255))
    palette.set_px(drop, 11, 12, poison.spec)
    palette.set_px(drop, 9, 14, poison.light)

    for bx, by, br in ((24.0, 9.5, 2.4), (6.5, 7.5, 1.8)):
        bub = palette.new_canvas(_SIZE)
        palette.fill_circle(bub, bx, by, br, poison.base)
        palette.set_px(bub, int(round(bx - br * 0.35)), int(round(by - br * 0.35)), poison.spec)
        bub = palette.apply_outline(bub, poison.outline)
        drop = palette.stamp_overlay(drop, bub)

    return _clip_to_safe_margin(drop)


def _status_stun() -> Image.Image:
    """기절(neg `#FACC15`): 앞/뒤 원근이 구분된 어지럼 고리 + 3개의 황금 4방 별."""
    lt = _RAMPS["lightning"]
    gold = _RAMPS["gold"]
    amber = _RAMPS["amber"]

    cx, cy = 15.5, 16.0
    rx, ry = 10.2, 4.4
    ang_tilt = math.radians(-14.0)
    ca, sa = math.cos(ang_tilt), math.sin(ang_tilt)

    back_halo = palette.new_canvas(_SIZE)
    front_halo = palette.new_canvas(_SIZE)
    for i in range(96):
        t = (i / 96.0) * math.tau
        px0 = math.cos(t) * rx
        py0 = math.sin(t) * ry
        x = cx + px0 * ca - py0 * sa
        y = cy + px0 * sa + py0 * ca
        if math.sin(t) <= 0:
            palette.fill_circle(back_halo, x, y, 0.55, amber.dark, blend=False)
        else:
            palette.fill_circle(front_halo, x, y, 0.80, lt.light, blend=False)

    back_halo = palette.apply_outline(back_halo, gold.outline)
    front_halo = palette.apply_outline(front_halo, gold.outline)

    # 뒤쪽 별(우상단) -> 뒷고리 -> 앞고리 -> 앞쪽 별(좌/하) 원근 계층!
    c = palette.new_canvas(_SIZE)
    star_back = palette.new_canvas(_SIZE)
    _draw_4star(star_back, 23, 10, 3, (255, 255, 255, 255), gold.base, lt.light, diag=False)
    star_back = palette.apply_outline(star_back, gold.outline)

    c = palette.stamp_overlay(c, back_halo)
    c = palette.stamp_overlay(c, star_back)
    c = palette.stamp_overlay(c, front_halo)

    for sx, sy, arm in ((8, 17, 4), (17, 23, 3)):
        s = palette.new_canvas(_SIZE)
        _draw_4star(s, sx, sy, arm, (255, 255, 255, 255), gold.base, lt.light, diag=(arm >= 4))
        s = palette.apply_outline(s, gold.outline)
        c = palette.stamp_overlay(c, s)

    return _clip_to_safe_margin(c)


def _status_shield() -> Image.Image:
    """보호막(buff `#A78BFA`): 긍정적·온전한 밝은 보라 크리스탈 수호 방패 + 상향 별 문양."""
    amethyst = _RAMPS["amethyst"]
    aether = _RAMPS["aether"]
    crystal = _RAMPS["crystal"]

    mask = _draw_shield_mask(15.5, 4, 27, 9.6)
    sh = palette.new_canvas(_SIZE)
    mp = mask.load()
    sp = sh.load()
    for y in range(_SIZE):
        for x in range(_SIZE):
            if mp[x, y][3] == 0:
                continue
            if x < 15:
                col = amethyst.spec if y < 10 else (amethyst.light if y < 18 else amethyst.base)
            elif x == 15 or x == 16:
                col = (255, 255, 255, 255) if y < 9 else amethyst.spec
            else:
                col = aether.light if y < 12 else (amethyst.base if y < 20 else amethyst.dark)
            sp[x, y] = col

    # 은백 상단 베벨 테두리
    palette.draw_hline(sh, 7, 15, 5, (255, 255, 255, 255))
    palette.draw_hline(sh, 16, 24, 5, amethyst.light)
    # 긍정적 상향 보호 셰브런 + 중앙 반짝임 별
    palette.draw_line(sh, 11, 16, 15, 11, (255, 255, 255, 255), 2)
    palette.draw_line(sh, 20, 16, 16, 11, crystal.light, 2)
    palette.set_px(sh, 15, 11, (255, 255, 255, 255))
    palette.set_px(sh, 16, 11, (255, 255, 255, 255))
    palette.fill_diamond(sh, 15.5, 18.0, 2.0, 2.0, (255, 255, 255, 255))

    sh = palette.apply_outline(sh, aether.outline)
    _draw_4star(sh, 5, 6, 2, (255, 255, 255, 255), amethyst.light)
    _draw_4star(sh, 26, 7, 2, (255, 255, 255, 255), crystal.light)
    return _clip_to_safe_margin(sh)


def _status_haste() -> Image.Image:
    """가속(buff `#FBBF24`): 선명한 황금 이중 전진 셰브런(`>>`) + 질풍 선."""
    gold = _RAMPS["gold"]
    amber = _RAMPS["amber"]
    lt = _RAMPS["lightning"]

    c = palette.new_canvas(_SIZE)
    for wy, x0, x1, col in ((10, 3, 9, lt.spec), (16, 2, 10, gold.light), (22, 4, 9, lt.light)):
        palette.draw_line(c, x0, wy, x1, wy, col, 1)

    chev = palette.new_canvas(_SIZE)
    for ox, brightness in ((8, 0), (17, 1)):
        upper = ((ox, 7), (ox + 4, 7), (ox + 10, 15.5), (ox + 6, 15.5))
        lower = ((ox + 6, 15.5), (ox + 10, 15.5), (ox + 4, 24), (ox, 24))
        palette.fill_polygon(chev, upper, lt.light if brightness else gold.light)
        palette.fill_polygon(chev, lower, gold.base if brightness else amber.base)
        palette.draw_line(chev, ox + 4, 7, ox + 10, 15, (255, 255, 255, 255) if brightness else lt.spec, 1)
        palette.draw_line(chev, ox, 7, ox + 4, 7, (255, 255, 255, 255), 1)
        palette.set_px(chev, ox + 10, 15, (255, 255, 255, 255))
        palette.set_px(chev, ox + 10, 16, lt.light)
        palette.draw_line(chev, ox, 24, ox + 4, 24, amber.dark, 1)

    chev = palette.apply_outline(chev, amber.outline)
    c = palette.stamp_overlay(c, chev)
    return _clip_to_safe_margin(c)


def _status_armor_break() -> Image.Image:
    """방어파괴(neg `#FB7185`): 평평한 상단 림의 강철 히터 쉴드가 정중앙에서 쪼개지고 파편이 튀는 모습."""
    iron = _RAMPS["iron"]
    steel = _RAMPS["steel_dark"]
    slate = _RAMPS["slate"]
    silver = _RAMPS["silver"]
    coral_hi = palette.hex_rgba("#FB7185")
    coral_mid = palette.hex_rgba("#E11D48")
    amber_core = palette.hex_rgba("#FEF08A")

    # 좌측 절반: 평평한 상단(y=6), 직선 외벽, 왼쪽으로 살짝 벌어지며 기울어짐
    left_poly = (
        (5, 6), (13, 6), (12, 10), (14, 14), (11, 18), (14, 22), (13, 26),
        (9, 23), (6, 17), (5, 11),
    )
    left_half = palette.new_canvas(_SIZE)
    palette.fill_polygon(left_half, left_poly, steel.base)
    lp = left_half.load()
    for y in range(6, 27):
        for x in range(5, 15):
            if lp[x, y][3] == 0:
                continue
            if y <= 7:
                lp[x, y] = silver.spec if x <= 9 else iron.light
            elif x == 5:
                lp[x, y] = silver.spec if y <= 14 else iron.light
            elif y < 14:
                lp[x, y] = iron.light if x < 10 else iron.base
            elif y < 20:
                lp[x, y] = iron.base if x < 9 else steel.base
            else:
                lp[x, y] = steel.dark
    # 좌측 평평한 상단 강철 플랜지 + 리벳 + 파단면 금속 광택/코랄 반사
    palette.draw_hline(left_half, 5, 12, 8, steel.dark)
    palette.set_px(left_half, 7, 10, silver.spec)
    for fx, fy in ((13, 6), (12, 9), (12, 10), (13, 12), (14, 14), (12, 16), (11, 18), (13, 20), (14, 22), (13, 25)):
        palette.set_px(left_half, fx, fy, silver.spec if fy < 16 else coral_hi)

    # 우측 절반: 평평한 상단(y=7), 오른쪽으로 벌어지며 1px 내려앉음
    right_poly = (
        (19, 7), (26, 7), (26, 12), (25, 18), (22, 24), (18, 27),
        (20, 23), (17, 19), (20, 15), (18, 11),
    )
    right_half = palette.new_canvas(_SIZE)
    palette.fill_polygon(right_half, right_poly, steel.dark)
    rp = right_half.load()
    for y in range(7, 28):
        for x in range(17, 27):
            if rp[x, y][3] == 0:
                continue
            if y <= 8:
                rp[x, y] = iron.light if x <= 22 else iron.base
            elif x == 26:
                rp[x, y] = slate.dark
            elif y < 15:
                rp[x, y] = iron.base if x <= 22 else steel.base
            elif y < 21:
                rp[x, y] = steel.base if x <= 21 else steel.dark
            else:
                rp[x, y] = steel.dark
    # 우측 상단 플랜지 + 리벳 + 파단면 코랄/강철 엣지
    palette.draw_hline(right_half, 19, 26, 9, slate.dark)
    palette.set_px(right_half, 24, 11, iron.light)
    for fx, fy in ((19, 7), (18, 10), (18, 11), (19, 13), (20, 15), (18, 17), (17, 19), (19, 21), (20, 23), (18, 26)):
        palette.set_px(right_half, fx, fy, silver.light if fy < 15 else coral_hi)

    left_half = palette.apply_outline(left_half, steel.outline)
    right_half = palette.apply_outline(right_half, steel.outline)
    c = palette.stamp_overlay(left_half, right_half)

    # 균열 틈 내부의 코랄-로즈(#FB7185) + 호박빛 충격 섬광 (방패 재질을 해치지 않는 선명한 균열 포인트)
    crack_pts = (
        (16, 7), (15, 10), (16, 13), (15, 16), (16, 19), (15, 22), (16, 25),
    )
    for i in range(len(crack_pts) - 1):
        palette.draw_line(
            c,
            crack_pts[i][0],
            crack_pts[i][1],
            crack_pts[i + 1][0],
            crack_pts[i + 1][1],
            coral_hi if i in (1, 2, 3) else coral_mid,
            1,
        )
    palette.set_px(c, 16, 14, amber_core)
    palette.set_px(c, 15, 15, (255, 241, 242, 255))
    palette.set_px(c, 16, 15, coral_hi)
    palette.set_px(c, 15, 14, coral_hi)

    # 균열에서 튕겨 나가는 날카로운 각진 강철 파편 3개
    shards = (
        (((15, 4), (17, 4), (16, 6)), silver.spec),
        (((15, 14), (17, 13), (16, 16)), iron.light),
        (((25, 22), (28, 20), (27, 24)), iron.base),
    )
    for tri, fill_col in shards:
        sh = palette.new_canvas(_SIZE)
        palette.fill_polygon(sh, tri, fill_col)
        palette.set_px(sh, tri[0][0], tri[0][1], silver.spec)
        sh = palette.apply_outline(sh, steel.outline)
        c = palette.stamp_overlay(c, sh)

    return _clip_to_safe_margin(c)


# ---------------------------------------------------------------------------
# 렌더러 레지스트리 및 공개 진입점
# ---------------------------------------------------------------------------

_RENDERERS = {
    # Active Skills (15)
    "skill:whirlwind": _skill_whirlwind,
    "skill:ground_slam": _skill_ground_slam,
    "skill:piercing_lunge": _skill_piercing_lunge,
    "skill:shield_bash": _skill_shield_bash,
    "skill:berserk_roar": _skill_berserk_roar,
    "skill:arrow_volley": _skill_arrow_volley,
    "skill:venom_rain": _skill_venom_rain,
    "skill:shadow_step": _skill_shadow_step,
    "skill:grappling_hook": _skill_grappling_hook,
    "skill:hunters_mark": _skill_hunters_mark,
    "skill:vital_surge": _skill_vital_surge,
    "skill:frost_nova": _skill_frost_nova,
    "skill:chain_lightning": _skill_chain_lightning,
    "skill:meteor_strike": _skill_meteor_strike,
    "skill:crystal_aegis": _skill_crystal_aegis,
    # Status Effects / Buffs (9)
    "status:bleed": _status_bleed,
    "status:burn": _status_burn,
    "status:chill": _status_chill,
    "status:freeze": _status_freeze,
    "status:poison": _status_poison,
    "status:stun": _status_stun,
    "status:shield": _status_shield,
    "status:haste": _status_haste,
    "status:armor_break": _status_armor_break,
}


def render_batch() -> dict[str, Image.Image]:
    """`manifest.get_batch_ids('skills_status')` 전체 24종 32×32 RGBA 아이콘을 반환한다."""
    expected = manifest.get_batch_ids("skills_status")
    missing = [icon_id for icon_id in expected if icon_id not in _RENDERERS]
    if missing:
        raise RuntimeError(f"Missing skills_status icon renderers: {missing}")

    out: dict[str, Image.Image] = {}
    for icon_id in expected:
        img = _RENDERERS[icon_id]().convert("RGBA")
        if img.size != (_SIZE, _SIZE):
            raise RuntimeError(f"{icon_id}: expected {(_SIZE, _SIZE)}, got {img.size}")
        out[icon_id] = img
    return out
