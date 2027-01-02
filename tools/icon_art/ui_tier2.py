"""Batch 6 (`ui_tier2`): Tier 2 UI 탭/필터/마일스톤/세트/HUD 아이콘(54종) 및 앱 아이콘.

규격: docs/design/pixel_icon_spec.md, inventory.md §8.1–8.5
- 순수 Python + Pillow 전용 (`palette.py`, `manifest.py`만 사용).
- `render_batch()` -> `manifest.get_batch_ids("ui_tier2")` 54종 `32×32 RGBA`.
- `render_app_icon()` -> `packaging/icon.ico`용 `32×32 RGBA` 마스터 엠블럼.
- 전역 좌상단 `(-1, -1)` 광원, 순수 `#000000` 금지(재질 톤 딥 외곽선).
"""

from __future__ import annotations

import math
from typing import Callable

from PIL import Image

from . import manifest, palette as pal


R = pal.RAMPS
RGBA = pal.RGBA
IconFn = Callable[[], Image.Image]

TILE_SIZE: int = pal.TILE_SIZE


# ---------------------------------------------------------------------------
# 공통 소형 드로잉 헬퍼
# ---------------------------------------------------------------------------


def _new() -> Image.Image:
    return pal.new_canvas(TILE_SIZE)


def _stamp(base: Image.Image, layer: Image.Image, dx: int = 0, dy: int = 0) -> Image.Image:
    return pal.stamp_overlay(base, layer, dx, dy)


def _outline(img: Image.Image, color: RGBA, *, eight: bool = False) -> Image.Image:
    return pal.apply_outline(img, color, eight_neighbor=eight)


def _shade(img: Image.Image, ramp: pal.MaterialRamp, *, contrast: float = 1.0, rim: RGBA | None = None) -> Image.Image:
    return pal.apply_shading_pass(img, ramp, light_dir=(-1.0, -1.0), rim_color=rim, contrast=contrast)


def _frame(
    motif: Image.Image,
    ramp: pal.MaterialRamp,
    bg_hex: str,
    *,
    shape: str,
    sparkle: RGBA | None = None,
) -> Image.Image:
    """`palette.draw_emblem_frame`으로 베벨 프레임을 감싸고 선택적 모서리 광택을 더한다."""
    framed = pal.draw_emblem_frame(motif, ramp, pal.hex_rgba(bg_hex), shape=shape)
    if sparkle is not None:
        if shape == "shield":
            pal.set_px(framed, 6, 5, sparkle)
            pal.set_px(framed, 7, 5, sparkle)
        elif shape == "round":
            pal.set_px(framed, 9, 5, sparkle)
            pal.set_px(framed, 10, 4, sparkle)
        elif shape == "hex":
            pal.set_px(framed, 10, 6, sparkle)
            pal.set_px(framed, 11, 5, sparkle)
        elif shape == "badge":
            pal.set_px(framed, 15, 5, sparkle)
            pal.set_px(framed, 14, 6, sparkle)
    return framed


def _draw_gear_layer(
    cx: int,
    cy: int,
    outer_r: float,
    body_r: float,
    hole_r: float,
    teeth: int,
    ramp: pal.MaterialRamp,
    *,
    phase_deg: float = 0.0,
    tooth_half_w: int = 1,
) -> Image.Image:
    """깔끔한 도트 톱니바퀴(외곽선 포함) 레이어를 생성한다."""
    img = _new()
    for i in range(teeth):
        ang = math.radians(phase_deg + (360.0 / teeth) * i)
        tx = int(round(cx + math.cos(ang) * outer_r))
        ty = int(round(cy + math.sin(ang) * outer_r))
        ix = int(round(cx + math.cos(ang) * (body_r - 1.2)))
        iy = int(round(cy + math.sin(ang) * (body_r - 1.2)))
        pal.draw_line(img, ix, iy, tx, ty, ramp.base, thickness=max(2, tooth_half_w * 2 + 1))
    pal.fill_circle(img, cx, cy, body_r, ramp.base)
    img = _shade(img, ramp, contrast=1.18)
    # 중앙 축 구멍 뚫기(투명) + 안쪽 어두운 링
    ring_r = hole_r + 1.0
    for y in range(TILE_SIZE):
        for x in range(TILE_SIZE):
            d = math.hypot(x - cx, y - cy)
            if d <= hole_r + 0.15:
                pal.set_px(img, x, y, (0, 0, 0, 0))
            elif d <= ring_r + 0.2:
                pal.set_px(img, x, y, ramp.dark if (x + y >= cx + cy) else ramp.outline)
    return _outline(img, ramp.outline)


def _draw_sparkle(img: Image.Image, cx: int, cy: int, arm: int, core: RGBA, ray: RGBA) -> None:
    """작은 4방향 십자 별빛을 찍는다."""
    for i in range(1, arm + 1):
        c = ray
        pal.set_px(img, cx - i, cy, c)
        pal.set_px(img, cx + i, cy, c)
        pal.set_px(img, cx, cy - i, c)
        pal.set_px(img, cx, cy + i, c)
    pal.set_px(img, cx, cy, core)


def _draw_heart(cx: float, cy: float, ramp: pal.MaterialRamp, *, scale: float = 1.0) -> Image.Image:
    """대칭 도트 하트 레이어(외곽선 미포함)."""
    img = _new()
    pts_l = [
        (cx, cy - 3.6 * scale),
        (cx - 2.0 * scale, cy - 6.8 * scale),
        (cx - 6.0 * scale, cy - 6.8 * scale),
        (cx - 9.0 * scale, cy - 3.5 * scale),
        (cx - 9.0 * scale, cy + 0.8 * scale),
        (cx - 5.2 * scale, cy + 5.2 * scale),
        (cx, cy + 9.4 * scale),
    ]
    pts_r = [(2 * cx - x, y) for x, y in reversed(pts_l)]
    pal.fill_polygon(img, pts_l + pts_r, ramp.base)
    img = _shade(img, ramp, contrast=1.15)
    # 볼륨 하이라이트(좌상단 L자 광택)
    if scale >= 0.8:
        pal.set_px(img, int(round(cx - 5.0 * scale)), int(round(cy - 3.5 * scale)), ramp.spec)
        pal.set_px(img, int(round(cx - 4.0 * scale)), int(round(cy - 4.2 * scale)), ramp.spec)
        pal.set_px(img, int(round(cx - 6.0 * scale)), int(round(cy - 2.5 * scale)), ramp.light)
    return img


def _draw_heater_shield(ramp: pal.MaterialRamp, *, cx: float = 15.5, y_top: int = 5, half_w: int = 9, y_bot: int = 26) -> Image.Image:
    """클래식 좌우 분할 광택 히터 쉴드 본체(외곽선 포함)."""
    img = _new()
    mid_y = y_top + int((y_bot - y_top) * 0.52)
    pts = [
        (cx - half_w, y_top),
        (cx + half_w, y_top),
        (cx + half_w, mid_y),
        (cx + half_w * 0.55, y_bot - 4),
        (cx, y_bot),
        (cx - half_w * 0.55, y_bot - 4),
        (cx - half_w, mid_y),
    ]
    pal.fill_polygon(img, pts, ramp.base)
    # 좌상단 밝고 우하단 짙은 반반 베벨
    px = img.load()
    for y in range(TILE_SIZE):
        for x in range(TILE_SIZE):
            if px[x, y][3] == 0:
                continue
            dx = x - cx
            dy = y - (y_top + 1)
            span = max(1.0, float(half_w))
            if abs(dx) >= half_w - 1.2 or y <= y_top + 1:
                px[x, y] = ramp.light if (dx <= 0 or y <= y_top + 1) else ramp.dark
            elif dx < -0.5:
                px[x, y] = ramp.spec if (dx <= -half_w + 3 and dy <= 4) else ramp.light
            elif dx <= 0.5:
                px[x, y] = ramp.spec if dy <= 4 else ramp.base
            else:
                px[x, y] = ramp.base if dy <= 5 else ramp.dark
    return _outline(img, ramp.outline)


def _draw_diag_sword(
    blade_ramp: pal.MaterialRamp,
    guard_ramp: pal.MaterialRamp,
    grip_ramp: pal.MaterialRamp,
    *,
    x0: int = 7,
    y0: int = 24,
    x1: int = 25,
    y1: int = 6,
    blade_w: int = 3,
    guard_half: int = 4,
    with_outline: bool = True,
) -> Image.Image:
    """좌하단->우상단 45° 대각선 검 레이어."""
    img = _new()
    # 손잡이 위치 (x0..gx, y0..gy)
    gx = x0 + int(round((x1 - x0) * 0.28))
    gy = y0 + int(round((y1 - y0) * 0.28))
    # 칼날 몸통
    blade = _new()
    pal.draw_line(blade, gx, gy, x1 - 1, y1 + 1, blade_ramp.base, thickness=blade_w)
    # 뾰족한 검끝
    pal.fill_polygon(
        blade,
        [(x1 - 2, y1 + 1), (x1, y1 - 1), (x1 + 1, y1 + 2), (x1 - 1, y1 + 3)],
        blade_ramp.light,
    )
    blade = _shade(blade, blade_ramp, contrast=1.18)
    # 중앙 하이라이트 능선
    pal.draw_line(blade, gx + 1, gy - 1, x1 - 1, y1 + 1, blade_ramp.spec, thickness=1)
    # 코등이 (직교)
    guard = _new()
    pal.draw_line(
        guard,
        gx - guard_half,
        gy - guard_half,
        gx + guard_half,
        gy + guard_half,
        guard_ramp.base,
        thickness=2,
    )
    guard = _shade(guard, guard_ramp, contrast=1.2)
    # 그립 + 폼멜
    grip = _new()
    pal.draw_line(grip, x0, y0, gx, gy, grip_ramp.base, thickness=2)
    grip = _shade(grip, grip_ramp, contrast=1.1)
    pal.fill_circle(grip, x0 - 1, y0 + 1, 1.3, guard_ramp.light)

    img = _stamp(img, grip)
    img = _stamp(img, blade)
    img = _stamp(img, guard)
    if with_outline:
        img = _outline(img, blade_ramp.outline)
    return img


def _draw_mini_pouch(ramp: pal.MaterialRamp, tie_ramp: pal.MaterialRamp) -> Image.Image:
    """상점 구매/판매 공통 가죽 동전 주머니(하단 배치, 외곽선 포함)."""
    pouch = _new()
    # 벌어진 주머니 입구 프릴
    pal.fill_polygon(pouch, [(11, 15), (14, 13), (18, 13), (21, 15), (19, 17), (13, 17)], ramp.light)
    # 둥근 주머니 몸체
    pal.fill_ellipse(pouch, 16, 22, 7.2, 5.4, ramp.base)
    pal.fill_rect(pouch, 12, 16, 20, 19, ramp.base)
    pouch = _shade(pouch, ramp, contrast=1.18)
    # 좌상단 가죽 광택
    pal.draw_line(pouch, 11, 20, 12, 23, ramp.spec, thickness=1)
    pal.set_px(pouch, 12, 19, ramp.light)
    # 주머니 묶음 끈 + 매듭
    pal.draw_hline(pouch, 12, 20, 16, tie_ramp.base)
    pal.draw_hline(pouch, 12, 16, 16, tie_ramp.light)
    pal.set_px(pouch, 16, 16, tie_ramp.spec)
    pal.set_px(pouch, 15, 17, tie_ramp.base)
    pal.set_px(pouch, 17, 17, tie_ramp.dark)
    # 중앙 동전 각인 점
    pal.set_px(pouch, 16, 22, tie_ramp.light)
    pal.set_px(pouch, 15, 22, tie_ramp.base)
    pal.set_px(pouch, 16, 23, tie_ramp.dark)
    return _outline(pouch, ramp.outline)


def _draw_arrow(
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    ramp: pal.MaterialRamp,
    *,
    head_len: int = 3,
    shaft_w: int = 2,
) -> Image.Image:
    """간결하고 굵은 직교 방향 화살표(외곽선 포함)."""
    img = _new()
    pal.draw_line(img, x0, y0, x1, y1, ramp.base, thickness=shaft_w)
    dx = x1 - x0
    dy = y1 - y0
    if abs(dx) >= abs(dy):
        sx = 1 if dx > 0 else -1
        for k in range(head_len + 1):
            pal.draw_vline(img, x1 - sx * k, y1 - k, y1 + k, ramp.light if k <= 1 else ramp.base)
    else:
        sy = 1 if dy > 0 else -1
        for k in range(head_len + 1):
            pal.draw_hline(img, x1 - k, x1 + k, y1 - sy * k, ramp.light if k <= 1 else ramp.base)
    img = _shade(img, ramp, contrast=1.15)
    return _outline(img, ramp.outline)


def _draw_speaker() -> Image.Image:
    """음소거/해제 공통 좌측 스피커 콘(외곽선 포함)."""
    spk = _new()
    # 박스
    pal.fill_rect(spk, 4, 12, 8, 19, R["ui_metal"].base)
    # 나팔 콘
    pal.fill_polygon(spk, [(8, 12), (14, 7), (15, 7), (15, 24), (14, 24), (8, 19)], R["silver"].base)
    spk = _shade(spk, R["ui_metal"], contrast=1.18)
    pal.draw_line(spk, 9, 12, 13, 8, R["silver"].spec, thickness=1)
    pal.draw_vline(spk, 5, 13, 16, R["silver"].light)
    return _outline(spk, R["ui_metal"].outline)


# ---------------------------------------------------------------------------
# 1. 제작 카테고리 탭 신규 4종 (`craft_cat:*`)
# ---------------------------------------------------------------------------


def _craft_cat_all() -> Image.Image:
    """선명한 3×3 골드/슬레이트 타일 그리드."""
    plate = _new()
    # 3×3 대칭 타일(6×6, 간격 2px: 5..10, 13..18, 21..26) + 딥 슬레이트 베벨 백플레이트
    pal.fill_rect(plate, 4, 4, 27, 27, R["ui_slate"].dark)
    pal.fill_rect(plate, 3, 5, 28, 26, R["ui_slate"].dark)
    pal.fill_rect(plate, 5, 3, 26, 28, R["ui_slate"].dark)
    coords = (5, 13, 21)
    for row_i, ty in enumerate(coords):
        for col_i, tx in enumerate(coords):
            is_gold = (row_i == 1 and col_i == 1) or ((row_i + col_i) % 2 == 0 and row_i != 1)
            if (row_i == 1 and col_i == 1):
                tr = R["gold"]
            elif is_gold:
                tr = R["ui_gold"]
            else:
                tr = R["iron"]
            pal.fill_rect(plate, tx, ty, tx + 5, ty + 5, tr.base)
            # 좌상단 하이라이트 베벨, 우하단 음영 베벨
            pal.draw_hline(plate, tx, tx + 4, ty, tr.light)
            pal.draw_vline(plate, tx, ty, ty + 4, tr.light)
            pal.set_px(plate, tx, ty, tr.spec)
            pal.draw_hline(plate, tx + 1, tx + 5, ty + 5, tr.dark)
            pal.draw_vline(plate, tx + 5, ty + 1, ty + 5, tr.dark)
    return _outline(plate, R["ui_slate"].outline)


def _craft_cat_basic() -> Image.Image:
    """교차한 목재 막대 + 부싯돌/석재 칼날 + 끈 X자 매듭."""
    canvas = _new()
    # 우상단->좌하단 나무 막대
    stick = _new()
    pal.draw_line(stick, 6, 25, 25, 6, R["wood"].base, thickness=3)
    pal.fill_circle(stick, 6, 25, 1.5, R["wood"].dark)
    pal.fill_circle(stick, 25, 6, 1.5, R["wood"].light)
    stick = _shade(stick, R["wood"], contrast=1.15)
    pal.draw_line(stick, 7, 23, 23, 7, R["wood"].spec, thickness=1)
    # 꺾어진 나뭇가지 눈
    pal.set_px(stick, 18, 10, R["wood"].dark)
    pal.set_px(stick, 11, 21, R["wood"].dark)
    stick = _outline(stick, R["wood"].outline)

    # 좌상단 석재 부싯돌 칼날 + 우하단 가죽 손잡이
    handle = _new()
    pal.draw_line(handle, 16, 16, 24, 24, R["pine"].base, thickness=3)
    handle = _shade(handle, R["pine"], contrast=1.15)
    handle = _outline(handle, R["pine"].outline)

    flint = _new()
    pal.fill_polygon(flint, [(5, 5), (12, 7), (16, 13), (13, 16), (7, 12)], R["stone"].base)
    flint = _shade(flint, R["stone"], contrast=1.28)
    # 깨진 석재 날카로운 능선 하이라이트
    pal.draw_line(flint, 6, 6, 12, 12, R["stone"].spec, thickness=1)
    pal.set_px(flint, 5, 5, R["snow"].spec)
    flint = _outline(flint, R["stone"].outline)

    # 중앙 삼베 끈 매듭
    knot = _new()
    pal.draw_line(knot, 13, 12, 19, 18, R["parchment"].light, thickness=2)
    pal.draw_line(knot, 13, 18, 19, 12, R["sand"].base, thickness=2)
    pal.set_px(knot, 15, 14, R["parchment"].spec)
    pal.set_px(knot, 16, 16, R["parchment"].dark)
    knot = _outline(knot, R["parchment"].outline)

    canvas = _stamp(canvas, stick)
    canvas = _stamp(canvas, handle)
    canvas = _stamp(canvas, flint)
    canvas = _stamp(canvas, knot)
    return canvas


def _craft_cat_station() -> Image.Image:
    """아담한 박공 공방 지붕 + 우하단 황동 톱니바퀴."""
    shop = _new()
    # 공방 본체 벽(좌측 정렬, 우측 톱니와 균형 확보)
    pal.fill_rect(shop, 4, 14, 18, 25, R["planks"].base)
    pal.draw_vline(shop, 4, 14, 25, R["planks"].light)
    pal.draw_vline(shop, 18, 14, 25, R["planks"].dark)
    pal.draw_hline(shop, 4, 18, 25, R["wood"].dark)
    # 석재 기단
    pal.fill_rect(shop, 4, 23, 18, 25, R["stone"].base)
    pal.draw_hline(shop, 4, 18, 23, R["stone"].light)
    # 아치형 나무 문 + 따뜻한 불빛 창문
    pal.fill_rect(shop, 6, 17, 10, 25, R["pine"].dark)
    pal.draw_hline(shop, 6, 10, 17, R["wood"].light)
    pal.set_px(shop, 9, 21, R["gold"].light)
    pal.fill_rect(shop, 12, 17, 15, 20, R["amber"].light)
    pal.set_px(shop, 12, 17, R["holy"].spec)
    pal.draw_hline(shop, 12, 15, 20, R["fire"].base)
    # 굴뚝
    pal.fill_rect(shop, 14, 6, 17, 12, R["stone"].base)
    pal.draw_vline(shop, 14, 6, 12, R["stone"].light)
    pal.draw_hline(shop, 14, 17, 6, R["stone"].spec)
    # 박공 지붕
    pal.fill_polygon(shop, [(3, 14), (11, 5), (19, 14)], R["copper_red"].base)
    pal.fill_polygon(shop, [(3, 14), (11, 5), (11, 14)], R["copper_red"].light)
    pal.draw_line(shop, 4, 13, 11, 5, R["copper_red"].spec, thickness=1)
    pal.draw_hline(shop, 3, 19, 14, R["copper_red"].dark)
    shop = _outline(shop, R["copper_red"].outline)

    # 우하단 황동 기어 (외곽선 포함 x<=28, y<=27 -> 안전 여백 2..29 준수)
    gear = _draw_gear_layer(21, 20, 5.6, 4.0, 1.5, 8, R["gold"], phase_deg=22.5, tooth_half_w=0)
    return _stamp(shop, gear)


def _craft_cat_build() -> Image.Image:
    """벽돌 조적벽 + 비스듬히 겹친 흙손/망치."""
    wall = _new()
    # 좌하단 벽돌 벽 (4줄)
    pal.fill_rect(wall, 4, 12, 23, 26, R["slate"].dark)
    rows = [
        (12, 14, [(4, 9, "copper_red"), (11, 17, "stone"), (19, 23, "copper_red")]),
        (16, 18, [(4, 6, "stone"), (8, 14, "copper_red"), (16, 23, "stone")]),
        (20, 22, [(4, 10, "copper_red"), (12, 18, "stone"), (20, 23, "copper_red")]),
        (24, 26, [(4, 7, "stone"), (9, 15, "copper_red"), (17, 23, "stone")]),
    ]
    for y0, y1, bricks in rows:
        for x0, x1, rkey in bricks:
            br = R[rkey]
            pal.fill_rect(wall, x0, y0, x1, y1, br.base)
            pal.draw_hline(wall, x0, x1 - 1, y0, br.light)
            pal.set_px(wall, x0, y0, br.spec)
            pal.draw_hline(wall, x0 + 1, x1, y1, br.dark)
    wall = _outline(wall, R["slate"].outline)

    # 우상단 겹친 석공 망치(대각선)
    handle = _new()
    pal.draw_line(handle, 14, 22, 24, 9, R["wood"].base, thickness=2)
    handle = _shade(handle, R["wood"], contrast=1.15)
    handle = _outline(handle, R["wood"].outline)

    head = _new()
    pal.fill_polygon(head, [(18, 4), (27, 8), (25, 12), (21, 10), (16, 9), (15, 7)], R["iron"].base)
    head = _shade(head, R["iron"], contrast=1.24)
    pal.draw_line(head, 18, 5, 25, 8, R["silver"].spec, thickness=1)
    head = _outline(head, R["iron"].outline)

    out = _stamp(wall, handle)
    return _stamp(out, head)


# ---------------------------------------------------------------------------
# 2. 가방/상점 필터 탭 신규 3종 (`filter:*`)
# ---------------------------------------------------------------------------


def _filter_gear() -> Image.Image:
    """강철 투구 위로 선명하게 교차한 대각선 검(장비 필터)."""
    # 배경 좌상~중앙 강철 투구(바이저와 볏이 또렷이 보이도록 약간 좌상단 배치)
    helm = _new()
    pal.fill_ellipse(helm, 13.5, 14.5, 6.4, 6.8, R["iron"].base)
    pal.fill_rect(helm, 7, 15, 20, 22, R["iron"].base)
    helm = _shade(helm, R["iron"], contrast=1.22)
    # 골드 정수리 볏 + 눈썹 테두리
    pal.fill_rect(helm, 12, 7, 15, 15, R["gold"].base)
    pal.draw_vline(helm, 12, 7, 14, R["gold"].spec)
    pal.draw_hline(helm, 8, 19, 15, R["gold"].light)
    # T자 바이저 슬릿
    pal.fill_rect(helm, 9, 16, 18, 18, R["slate"].outline)
    pal.fill_rect(helm, 12, 16, 14, 22, R["slate"].outline)
    # 뺨 하이라이트
    pal.draw_line(helm, 9, 11, 11, 9, R["silver"].spec, thickness=1)
    pal.draw_vline(helm, 8, 19, 21, R["silver"].light)
    helm = _outline(helm, R["iron"].outline)

    # 전경 우하단으로 살짝 치우친 완전 연결 대각선 검(손잡이/가드/칼날/끝 모두 노출)
    sword = _draw_diag_sword(
        R["silver"], R["gold"], R["leather"],
        x0=10, y0=26, x1=26, y1=8, blade_w=3, guard_half=3,
    )
    return _stamp(helm, sword)


def _filter_resource() -> Image.Image:
    """컷팅된 원목 통나무 + 각진 빛나는 광석 덩어리."""
    # 뒤/우상단 통나무
    log = _new()
    pal.fill_polygon(log, [(9, 9), (22, 5), (25, 14), (12, 18)], R["wood"].base)
    # 껍질 세로선 + 음영
    pal.draw_line(log, 10, 10, 20, 7, R["wood"].light)
    pal.draw_line(log, 11, 13, 21, 10, R["wood"].dark)
    pal.draw_line(log, 12, 16, 22, 13, R["wood"].dark)
    # 절단면 나이테
    pal.fill_ellipse(log, 23.5, 10, 3.3, 4.6, R["parchment"].light)
    pal.fill_ellipse(log, 23.5, 10, 2.0, 2.9, R["wood"].light)
    pal.set_px(log, 23, 10, R["wood"].dark)
    log = _outline(log, R["wood"].outline)

    # 앞/좌하단 각진 광석 바위 (시안 수정 광맥)
    rock = _new()
    pal.fill_polygon(
        rock,
        [(4, 21), (7, 14), (14, 13), (20, 17), (19, 25), (12, 27), (5, 25)],
        R["stone"].base,
    )
    # 명암 각면(facet) 수동 분할로 입체감 강화
    pal.fill_polygon(rock, [(4, 21), (7, 14), (14, 13), (12, 19)], R["stone"].light)
    pal.fill_polygon(rock, [(14, 13), (20, 17), (19, 25), (12, 19)], R["slate"].base)
    pal.fill_polygon(rock, [(12, 19), (19, 25), (12, 27), (5, 25)], R["stone"].dark)
    # 선명한 능선 하이라이트
    pal.draw_line(rock, 7, 14, 13, 13, R["stone"].spec, thickness=1)
    # 박힌 수정 광맥
    pal.fill_polygon(rock, [(8, 17), (11, 15), (13, 18), (9, 21)], R["crystal"].base)
    pal.set_px(rock, 10, 16, R["snow"].spec)
    pal.set_px(rock, 9, 17, R["crystal"].spec)
    pal.fill_polygon(rock, [(14, 20), (18, 18), (17, 23), (14, 23)], R["crystal"].light)
    pal.set_px(rock, 15, 19, R["snow"].spec)
    pal.set_px(rock, 7, 23, R["crystal"].base)
    pal.set_px(rock, 8, 22, R["crystal"].light)
    rock = _outline(rock, R["stone"].outline)

    out = _stamp(log, rock)
    _draw_sparkle(out, 11, 13, 1, R["snow"].spec, R["crystal"].light)
    return out


def _filter_consumable() -> Image.Image:
    """둥근 루비 물약병 + 옆의 밝은 열매."""
    # 물약병(좌측 중심)
    bottle = _new()
    # 코르크 마개
    pal.fill_rect(bottle, 10, 5, 14, 7, R["wood"].base)
    pal.draw_hline(bottle, 10, 13, 5, R["wood"].light)
    # 유리 병목 & 테두리
    pal.fill_rect(bottle, 9, 8, 15, 9, R["glass"].light)
    pal.fill_rect(bottle, 10, 10, 14, 13, R["glass"].base)
    # 둥근 유리 본체
    pal.fill_circle(bottle, 12, 19.5, 6.6, R["glass"].base)
    # 루비 액체(아래 70%)
    for y in range(16, 27):
        for x in range(5, 20):
            if pal.get_px(bottle, x, y)[3] > 0:
                if y == 16:
                    pal.set_px(bottle, x, y, R["ruby"].light)
                elif x + y >= 32:
                    pal.set_px(bottle, x, y, R["ruby"].dark)
                else:
                    pal.set_px(bottle, x, y, R["ruby"].base)
    # 기포 + 곡선 하이라이트
    pal.set_px(bottle, 14, 19, R["ruby"].spec)
    pal.set_px(bottle, 11, 22, R["ruby"].light)
    pal.draw_line(bottle, 7, 17, 8, 21, R["snow"].spec, thickness=1)
    pal.set_px(bottle, 8, 16, R["snow"].spec)
    pal.set_px(bottle, 10, 10, R["snow"].spec)
    bottle = _outline(bottle, R["ruby"].outline)

    # 밝은 산딸기(우하단)
    berry = _new()
    pal.fill_circle(berry, 22.5, 21.5, 4.3, R["berry"].base)
    berry = _shade(berry, R["berry"], contrast=1.18)
    pal.set_px(berry, 20, 19, R["berry"].spec)
    pal.set_px(berry, 21, 19, R["berry"].light)
    pal.set_px(berry, 24, 21, R["gold"].light)
    pal.set_px(berry, 21, 23, R["gold"].base)
    # 신선한 잎사귀 꼭지
    pal.fill_polygon(berry, [(22, 17), (19, 14), (21, 13), (23, 16)], R["herb"].light)
    pal.fill_polygon(berry, [(23, 17), (26, 14), (27, 16), (23, 18)], R["herb"].base)
    pal.set_px(berry, 20, 14, R["herb"].spec)
    berry = _outline(berry, R["berry"].outline)

    return _stamp(bottle, berry)


# ---------------------------------------------------------------------------
# 3. 개척 마일스톤 배지 8종 (`milestone:*`)
# ---------------------------------------------------------------------------


def _ms_first_timber() -> Image.Image:
    """도끼가 박힌 소나무 그루터기 (`round`, `bronze`)."""
    stump = _new()
    pal.fill_polygon(stump, [(9, 17), (22, 17), (24, 23), (7, 23)], R["pine"].base)
    pal.draw_vline(stump, 10, 19, 22, R["pine"].dark)
    pal.draw_vline(stump, 14, 20, 23, R["pine"].dark)
    pal.draw_vline(stump, 19, 19, 22, R["pine"].dark)
    pal.fill_ellipse(stump, 15.5, 17, 6.4, 2.5, R["wood"].light)
    pal.fill_ellipse(stump, 15.5, 17, 3.8, 1.4, R["parchment"].base)
    pal.set_px(stump, 15, 17, R["wood"].dark)
    # 날리는 나무 조각
    pal.set_px(stump, 10, 13, R["parchment"].light)
    pal.set_px(stump, 9, 14, R["wood"].light)
    stump = _outline(stump, R["pine"].outline)

    # 별도 외곽선으로 분리된 도끼(그루터기 상단 우측에 깊게 박힘)
    axe = _new()
    pal.draw_line(axe, 16, 14, 23, 7, R["wood"].base, thickness=2)
    pal.draw_line(axe, 17, 13, 22, 7, R["wood"].spec, thickness=1)
    pal.fill_polygon(axe, [(13, 11), (18, 9), (19, 14), (15, 17)], R["iron"].base)
    pal.draw_line(axe, 13, 11, 15, 17, R["silver"].spec, thickness=1)
    axe = _outline(axe, R["steel_dark"].outline)

    return _frame(_stamp(stump, axe), R["bronze"], "#14261E", shape="round", sparkle=R["bronze"].spec)


def _ms_base_camp() -> Image.Image:
    """따뜻한 모닥불과 텐트 (`shield`, `copper`)."""
    m = _new()
    # 지면 그림자
    pal.draw_hline(m, 8, 23, 22, R["dirt"].dark)
    # A자형 텐트(좌측)
    pal.fill_polygon(m, [(7, 21), (13, 9), (19, 21)], R["parchment"].base)
    pal.fill_polygon(m, [(7, 21), (13, 9), (13, 21)], R["sand"].light)
    pal.draw_line(m, 8, 20, 13, 9, R["parchment"].spec, thickness=1)
    # 텐트 입구
    pal.fill_polygon(m, [(11, 21), (13, 15), (15, 21)], R["wood"].outline)
    # 모닥불(우측 앞)
    pal.draw_line(m, 18, 22, 23, 20, R["wood"].dark, thickness=1)
    pal.draw_line(m, 18, 20, 23, 22, R["wood"].base, thickness=1)
    pal.fill_polygon(m, [(18, 20), (20.5, 13), (23, 20)], R["fire"].base)
    pal.fill_polygon(m, [(19, 20), (20.5, 15), (22, 20)], R["gold"].light)
    pal.set_px(m, 20, 18, R["holy"].spec)
    # 불티
    pal.set_px(m, 21, 11, R["gold"].light)
    pal.set_px(m, 19, 10, R["fire"].light)
    m = _outline(m, R["wood"].outline)
    return _frame(m, R["copper"], "#141D30", shape="shield", sparkle=R["copper"].spec)


def _ms_metal_age() -> Image.Image:
    """달아오른 제련 주괴 메달 (`hex`, `iron`)."""
    m = _new()
    # 아이소메트릭 주괴
    pal.fill_polygon(m, [(8, 17), (14, 12), (24, 14), (19, 21)], R["gold"].light)
    pal.fill_polygon(m, [(8, 17), (19, 21), (18, 24), (8, 21)], R["copper"].base)
    pal.fill_polygon(m, [(19, 21), (24, 14), (24, 18), (18, 24)], R["copper"].dark)
    # 용광로 열기 윗면 광택
    pal.draw_line(m, 10, 16, 15, 13, R["holy"].spec, thickness=1)
    pal.draw_line(m, 12, 17, 21, 15, R["amber"].base, thickness=1)
    pal.set_px(m, 14, 15, R["holy"].spec)
    # 튀어오르는 제련 불티
    pal.set_px(m, 16, 9, R["gold"].spec)
    pal.set_px(m, 12, 10, R["fire"].light)
    pal.set_px(m, 21, 10, R["amber"].light)
    pal.set_px(m, 19, 7, R["gold"].light)
    m = _outline(m, R["copper"].outline)
    return _frame(m, R["iron"], "#22181E", shape="hex", sparkle=R["silver"].spec)


def _ms_homestead() -> Image.Image:
    """황금 밀단 + 미니 괭이 (`round`, `ui_gold`)."""
    m = _new()
    # 대각선 미니 괭이(우측 뒤)
    pal.draw_line(m, 15, 23, 22, 9, R["wood"].base, thickness=2)
    pal.draw_line(m, 19, 8, 24, 11, R["silver"].light, thickness=2)
    pal.set_px(m, 23, 12, R["iron"].base)
    # 풍성한 밀단 3줄기(좌측~중앙)
    for ox, tx in ((-3, 10), (0, 13), (3, 16)):
        pal.draw_line(m, 13, 23, tx, 10, R["amber"].dark, thickness=1)
        for gy in (9, 11, 13):
            pal.set_px(m, tx - 1, gy, R["gold"].light)
            pal.set_px(m, tx, gy, R["gold"].spec if gy == 9 else R["gold"].base)
            pal.set_px(m, tx + 1, gy + 1, R["amber"].base)
    # 묶음 끈
    pal.draw_hline(m, 11, 16, 19, R["copper_red"].base)
    pal.draw_hline(m, 11, 14, 19, R["copper_red"].light)
    m = _outline(m, R["wood"].outline)
    return _frame(m, R["ui_gold"], "#15281C", shape="round", sparkle=R["gold"].spec)


def _ms_night_watch() -> Image.Image:
    """초승달 + 빛나는 등불 방패 (`shield`, `silver`)."""
    moon = _new()
    # 넓은 방패 상단 좌측 하늘에 또렷이 떠 있는 초승달
    pal.fill_circle(moon, 11.2, 11.8, 3.8, R["snow"].light)
    pal.fill_circle(moon, 13.0, 10.7, 3.1, (0, 0, 0, 0))
    pal.set_px(moon, 8, 11, R["snow"].spec)
    pal.set_px(moon, 10, 15, R["xp"].light)
    moon = _outline(moon, R["ui_slate"].outline)

    lantern = _new()
    # 고딕 지붕이 있는 등불(우측 중앙, 초승달과 명확히 분리)
    pal.set_px(lantern, 18, 10, R["silver"].light)
    pal.fill_polygon(lantern, [(15, 13), (18.5, 10), (22, 13)], R["steel_dark"].light)
    pal.fill_rect(lantern, 16, 13, 21, 19, R["amber"].base)
    pal.fill_rect(lantern, 17, 14, 20, 18, R["gold"].light)
    pal.set_px(lantern, 18, 15, R["holy"].spec)
    pal.set_px(lantern, 19, 15, R["holy"].spec)
    pal.draw_vline(lantern, 16, 13, 19, R["steel_dark"].dark)
    pal.draw_vline(lantern, 21, 13, 19, R["steel_dark"].dark)
    pal.fill_rect(lantern, 15, 20, 22, 21, R["steel_dark"].base)
    lantern = _outline(lantern, R["steel_dark"].outline)

    out = _stamp(moon, lantern)
    pal.set_px(out, 15, 8, R["holy"].spec)
    return _frame(out, R["silver"], "#0C1226", shape="shield", sparkle=R["snow"].spec)


def _ms_ruin_seeker() -> Image.Image:
    """고대 석조 아치 + 나침반 별 (`hex`, `ancient_gold`)."""
    m = _new()
    # 날씬한 고대 석조 아치(내부 공간 확보)
    pal.fill_rect(m, 9, 13, 11, 22, R["stone"].base)
    pal.fill_rect(m, 20, 13, 22, 22, R["stone"].dark)
    pal.fill_polygon(m, [(8, 13), (12, 9), (19, 9), (23, 13), (20, 13), (19, 11), (12, 11), (11, 13)], R["stone"].light)
    pal.draw_vline(m, 9, 13, 22, R["stone"].light)
    pal.draw_hline(m, 8, 23, 22, R["slate"].dark)
    # 쐐기돌(고대금)
    pal.fill_rect(m, 14, 9, 17, 11, R["ancient_gold"].base)
    pal.set_px(m, 14, 9, R["ancient_gold"].spec)
    m = _outline(m, R["stone"].outline)
    # 아치 중앙에 선명하게 떠오르는 나침반 4각 별
    star = _new()
    _draw_sparkle(star, 15, 17, 3, R["holy"].spec, R["ancient_gold"].light)
    pal.set_px(star, 15, 15, R["crystal"].light)
    pal.set_px(star, 15, 19, R["crystal"].base)
    pal.set_px(star, 16, 17, R["ancient_gold"].light)
    star = _outline(star, R["ancient_gold"].outline)
    return _frame(_stamp(m, star), R["ancient_gold"], "#121728", shape="hex", sparkle=R["ancient_gold"].spec)


def _ms_wayfarer() -> Image.Image:
    """빛나는 시안 오벨리스크와 상단 별빛 (`badge`, `crystal`)."""
    m = _new()
    # 짧고 단단한 오벨리스크(상단에 별빛 공간 확보)
    pal.fill_polygon(m, [(11, 22), (13, 15), (15.5, 12), (18, 15), (20, 22)], R["slate"].base)
    pal.fill_polygon(m, [(11, 22), (13, 15), (15.5, 12), (15.5, 22)], R["rune"].dark)
    pal.draw_vline(m, 15, 15, 21, R["crystal"].light)
    pal.draw_vline(m, 16, 16, 21, R["crystal"].base)
    pal.set_px(m, 15, 15, R["snow"].spec)
    pal.draw_hline(m, 10, 21, 22, R["crystal"].base)
    m = _outline(m, R["crystal"].outline)
    # 상단 하늘에 또렷이 떠 있는 방사형 차원 별
    star = _new()
    _draw_sparkle(star, 15, 9, 2, R["snow"].spec, R["crystal"].light)
    pal.set_px(star, 14, 8, R["crystal"].spec)
    pal.set_px(star, 16, 8, R["crystal"].spec)
    return _frame(_stamp(m, star), R["crystal"], "#101230", shape="badge", sparkle=R["crystal"].spec)


def _ms_frontier_champion() -> Image.Image:
    """보석 박힌 황금 왕관 + 교차한 수정 검 (`shield`, `ui_gold`)."""
    blades = _new()
    # 뒤의 교차 수정 검 2자루 (대비를 위해 깊은 시안 날 + 하얀 검끝)
    pal.draw_line(blades, 8, 22, 23, 8, R["ice"].dark, thickness=2)
    pal.draw_line(blades, 23, 22, 8, 8, R["crystal"].base, thickness=2)
    pal.draw_line(blades, 9, 21, 22, 8, R["crystal"].light, thickness=1)
    pal.set_px(blades, 22, 8, R["snow"].spec)
    pal.set_px(blades, 9, 8, R["snow"].spec)
    pal.draw_hline(blades, 8, 12, 20, R["gold"].light)
    pal.draw_hline(blades, 19, 23, 20, R["gold"].base)
    blades = _outline(blades, R["crystal"].outline)

    crown = _new()
    pal.fill_polygon(
        crown,
        [(9, 18), (9, 10), (12, 14), (15.5, 8), (19, 14), (22, 10), (22, 18)],
        R["gold"].base,
    )
    pal.draw_hline(crown, 9, 22, 18, R["gold"].dark)
    pal.draw_hline(crown, 9, 22, 17, R["gold"].light)
    pal.set_px(crown, 15, 9, R["gold"].spec)
    pal.set_px(crown, 9, 11, R["gold"].spec)
    pal.set_px(crown, 21, 11, R["gold"].light)
    # 보석 3알 (루비 / 사파이어 / 에메랄드)
    pal.set_px(crown, 15, 14, R["ruby"].light)
    pal.set_px(crown, 16, 14, R["ruby"].base)
    pal.set_px(crown, 11, 15, R["sapphire"].light)
    pal.set_px(crown, 20, 15, R["emerald"].light)
    crown = _outline(crown, R["gold"].outline)
    return _frame(_stamp(blades, crown), R["ui_gold"], "#221030", shape="shield", sparkle=R["holy"].spec)


# ---------------------------------------------------------------------------
# 4. 장비 세트 효과 엠블럼 10종 (`set:*`)
# ---------------------------------------------------------------------------


def _set_leather() -> Image.Image:
    """바느질 가죽 패치 + 나뭇잎 문양 (`shield`, `leather`)."""
    hide = _new()
    # 내부 가죽 패치 + 둘레 박음질
    pal.fill_polygon(hide, [(9, 8), (22, 8), (22, 16), (15.5, 22), (9, 16)], R["leather"].dark)
    for px_x in (10, 13, 16, 19, 21):
        pal.set_px(hide, px_x, 9, R["parchment"].light)
    for py_y in (11, 14):
        pal.set_px(hide, 10, py_y, R["parchment"].base)
        pal.set_px(hide, 21, py_y, R["parchment"].dark)
    pal.set_px(hide, 12, 18, R["parchment"].base)
    pal.set_px(hide, 19, 18, R["parchment"].dark)
    # 중앙 녹색 잎사귀
    leaf = _new()
    pal.fill_polygon(leaf, [(15.5, 10), (19.5, 14), (17, 20), (14, 20), (11.5, 14)], R["herb"].base)
    pal.fill_polygon(leaf, [(15.5, 10), (15.5, 20), (14, 20), (11.5, 14)], R["herb"].light)
    pal.draw_line(leaf, 15, 11, 15, 21, R["herb"].spec, thickness=1)
    pal.set_px(leaf, 13, 13, R["herb"].spec)
    leaf = _outline(leaf, R["herb"].outline)
    return _frame(_stamp(hide, leaf), R["leather"], "#21140E", shape="shield", sparkle=R["leather"].spec)


def _set_copper() -> Image.Image:
    """리벳 박힌 구리 셰브런 판금 (`hex`, `copper`)."""
    m = _new()
    # 상단 V-셰브런
    pal.draw_line(m, 9, 15, 15, 9, R["copper"].light, thickness=3)
    pal.draw_line(m, 16, 9, 22, 15, R["copper"].base, thickness=3)
    pal.draw_line(m, 10, 14, 15, 9, R["copper"].spec, thickness=1)
    # 하단 V-셰브런
    pal.draw_line(m, 9, 22, 15, 16, R["copper"].light, thickness=3)
    pal.draw_line(m, 16, 16, 22, 22, R["copper"].dark, thickness=3)
    # 청동 리벳
    pal.set_px(m, 15, 10, R["bronze"].spec)
    pal.set_px(m, 15, 17, R["bronze"].spec)
    m = _outline(m, R["copper"].outline)
    return _frame(m, R["copper"], "#261614", shape="hex", sparkle=R["copper"].spec)


def _set_bronze() -> Image.Image:
    """빛나는 청동 태양 문장 (`round`, `bronze`)."""
    m = _new()
    cx, cy = 15.5, 15.5
    for i in range(8):
        ang = math.radians(i * 45)
        x1 = int(round(cx + math.cos(ang) * 7.8))
        y1 = int(round(cy + math.sin(ang) * 7.8))
        col = R["bronze"].spec if (i in (4, 5, 6)) else R["bronze"].light
        pal.draw_line(m, int(round(cx)), int(round(cy)), x1, y1, col, thickness=2)
    pal.fill_circle(m, cx, cy, 4.3, R["amber"].base)
    pal.fill_circle(m, cx - 0.5, cy - 0.5, 2.5, R["gold"].light)
    pal.set_px(m, 14, 14, R["holy"].spec)
    m = _outline(m, R["bronze"].outline)
    return _frame(m, R["bronze"], "#241810", shape="round", sparkle=R["bronze"].spec)


def _set_hunter() -> Image.Image:
    """사냥꾼 사슴뿔과 녹색 깃털 (`badge`, `hunter`)."""
    m = _new()
    # 좌/우 뼈 사슴뿔(다이아몬드 프레임 내부로 정돈)
    pal.draw_line(m, 13, 17, 10, 13, R["bone"].light, thickness=1)
    pal.draw_line(m, 11, 14, 12, 11, R["bone"].spec, thickness=1)
    pal.draw_line(m, 18, 17, 21, 13, R["bone"].base, thickness=1)
    pal.draw_line(m, 20, 14, 19, 11, R["bone"].light, thickness=1)
    # 중앙 사냥 깃털(사슴뿔 앞)
    pal.fill_polygon(m, [(15.5, 9), (18, 14), (15.5, 21), (13, 14)], R["herb"].light)
    pal.draw_line(m, 15, 9, 15, 22, R["parchment"].spec, thickness=1)
    pal.set_px(m, 14, 13, R["herb"].spec)
    m = _outline(m, R["hunter"].outline)
    return _frame(m, R["hunter"], "#122014", shape="badge", sparkle=R["hunter"].spec)


def _set_iron() -> Image.Image:
    """강철 성탑 문장 (`shield`, `iron`)."""
    m = _new()
    # 성벽 기둥 & 3연 흉벽
    pal.fill_rect(m, 10, 12, 21, 22, R["iron"].base)
    pal.fill_rect(m, 9, 9, 11, 12, R["silver"].light)
    pal.fill_rect(m, 14, 9, 17, 12, R["iron"].light)
    pal.fill_rect(m, 20, 9, 22, 12, R["iron"].base)
    pal.draw_vline(m, 10, 12, 22, R["silver"].light)
    pal.draw_vline(m, 21, 12, 22, R["iron"].dark)
    pal.draw_hline(m, 10, 21, 12, R["silver"].spec)
    # 성문 아치
    pal.fill_rect(m, 14, 17, 17, 22, R["slate"].outline)
    pal.draw_hline(m, 14, 17, 17, R["steel_dark"].dark)
    # 총안구
    pal.set_px(m, 12, 14, R["slate"].outline)
    pal.set_px(m, 19, 14, R["slate"].outline)
    m = _outline(m, R["iron"].outline)
    return _frame(m, R["iron"], "#161E2C", shape="shield", sparkle=R["silver"].spec)


def _set_silver() -> Image.Image:
    """은빛 초승달과 수직 세검 (`round`, `silver`)."""
    m = _new()
    # 은빛 초승달(조금 더 날렵한 호)
    pal.fill_circle(m, 15, 16, 6.6, R["silver"].light)
    pal.fill_circle(m, 17.4, 14.5, 5.6, (0, 0, 0, 0))
    pal.set_px(m, 10, 13, R["snow"].spec)
    # 수직 세검 (푸른 보석 폼멜 포인트)
    pal.draw_line(m, 16, 8, 16, 19, R["snow"].spec, thickness=1)
    pal.draw_line(m, 17, 9, 17, 19, R["silver"].base, thickness=1)
    pal.draw_hline(m, 13, 19, 19, R["xp"].light)
    pal.draw_vline(m, 16, 20, 22, R["slate"].light)
    pal.set_px(m, 16, 23, R["xp"].spec)
    m = _outline(m, R["silver"].outline)
    return _frame(m, R["silver"], "#101A2E", shape="round", sparkle=R["silver"].spec)


def _set_frost_beast() -> Image.Image:
    """빙철 + 얼음 + 뼈 조합 설수 늑대 송곳니 문장 (`hex`, `frost_iron`)."""
    m = _new()
    # 날카로운 귀가 선 늑대 머리/갈기 (frost_iron)
    pal.fill_polygon(
        m,
        [(9, 9), (12, 13), (19, 13), (22, 9), (21, 17), (15.5, 22), (10, 17)],
        R["frost_iron"].base,
    )
    pal.fill_polygon(m, [(9, 9), (12, 13), (15.5, 22), (10, 17)], R["frost_iron"].light)
    # 매서운 얼음 눈빛
    pal.set_px(m, 12, 15, R["snow"].spec)
    pal.set_px(m, 13, 15, R["ice"].light)
    pal.set_px(m, 18, 15, R["ice"].light)
    pal.set_px(m, 19, 15, R["snow"].spec)
    # 코 & 주둥이 음영
    pal.set_px(m, 15, 18, R["frost_iron"].outline)
    pal.set_px(m, 16, 18, R["frost_iron"].outline)
    # 양쪽 날카로운 뼈 송곳니
    pal.fill_polygon(m, [(11, 18), (13, 18), (12, 23)], R["bone"].spec)
    pal.fill_polygon(m, [(18, 18), (20, 18), (19, 23)], R["bone"].light)
    # 이마 빙결 마크
    pal.set_px(m, 15, 13, R["snow"].spec)
    pal.set_px(m, 15, 14, R["ice"].light)
    m = _outline(m, R["frost_iron"].outline)
    return _frame(m, R["frost_iron"], "#0C1728", shape="hex", sparkle=R["snow"].spec)


def _set_obsidian() -> Image.Image:
    """밝은 림이 돋보이는 화산 흑요석 다이아몬드 (`badge`, `obsidian`)."""
    m = _new()
    # 날카로운 각면 흑요 크리스탈 (프레임 내 여백 확보)
    pal.fill_polygon(m, [(15.5, 9), (20.5, 15.5), (15.5, 22), (10.5, 15.5)], R["obsidian"].dark)
    # 좌상단 밝은 보라-라벤더 림 패싯 (어두운 UI 대비 보강)
    pal.fill_polygon(m, [(15.5, 9), (15.5, 15.5), (10.5, 15.5)], R["obsidian"].light)
    pal.fill_polygon(m, [(15.5, 9), (20.5, 15.5), (15.5, 15.5)], R["obsidian"].base)
    pal.draw_line(m, 11, 15, 15, 10, R["obsidian"].spec, thickness=1)
    # 내부 선명한 보라-화이트 아케인 균열 광채
    pal.draw_line(m, 15, 12, 17, 15, R["aether"].spec, thickness=1)
    pal.draw_line(m, 17, 15, 14, 19, R["aether"].light, thickness=1)
    pal.set_px(m, 15, 15, R["snow"].spec)
    m = _outline(m, R["obsidian"].spec)
    return _frame(m, R["obsidian"], "#190E29", shape="badge", sparkle=R["snow"].spec)


def _set_crystal() -> Image.Image:
    """다면체 시안 프리즘 수정 클러스터 (`hex`, `crystal`)."""
    m = _new()
    # 좌/우 보조 결정
    pal.fill_polygon(m, [(9, 21), (10, 13), (13, 16), (13, 22)], R["crystal"].dark)
    pal.fill_polygon(m, [(18, 22), (18, 15), (21, 13), (22, 21)], R["crystal"].base)
    # 중앙 메인 프리즘
    pal.fill_polygon(m, [(12, 22), (12, 13), (15.5, 7), (19, 13), (19, 22)], R["crystal"].base)
    pal.fill_polygon(m, [(12, 22), (12, 13), (15.5, 7), (15.5, 22)], R["crystal"].light)
    pal.draw_line(m, 13, 13, 15, 8, R["crystal"].spec, thickness=1)
    pal.set_px(m, 15, 14, R["snow"].spec)
    pal.set_px(m, 10, 15, R["crystal"].light)
    m = _outline(m, R["crystal"].outline)
    return _frame(m, R["crystal"], "#0F2034", shape="hex", sparkle=R["crystal"].spec)


def _set_aether() -> Image.Image:
    """날개 달린 창공 아케인 별빛 문장 (`round`, `aether`)."""
    wings = _new()
    # 좌/우 펼쳐진 에테르 날개
    pal.fill_polygon(wings, [(13, 17), (7, 11), (8, 15), (10, 16), (9, 19), (13, 19)], R["aether"].light)
    pal.fill_polygon(wings, [(18, 17), (24, 11), (23, 15), (21, 16), (22, 19), (18, 19)], R["aether"].base)
    pal.set_px(wings, 8, 12, R["aether"].spec)
    pal.set_px(wings, 23, 12, R["aether"].light)
    wings = _outline(wings, R["aether"].outline)
    # 중앙 또렷한 4각 시안-화이트 비전 별
    star = _new()
    _draw_sparkle(star, 15, 15, 5, R["snow"].spec, R["crystal"].light)
    pal.fill_diamond(star, 15, 15, 2.0, 2.0, R["snow"].spec)
    pal.set_px(star, 15, 15, R["crystal"].spec)
    star = _outline(star, R["rune"].outline)
    return _frame(_stamp(wings, star), R["aether"], "#1B0F33", shape="round", sparkle=R["aether"].spec)


# ---------------------------------------------------------------------------
# 5. HUD / 시스템 공통 아이콘 29종 (`ui:*`)
# ---------------------------------------------------------------------------


def _ui_hp() -> Image.Image:
    h = _draw_heart(15.5, 15.5, R["heal"], scale=1.18)
    return _outline(h, R["heal"].outline)


def _ui_stamina() -> Image.Image:
    bolt = _new()
    pal.fill_polygon(
        bolt,
        [(18, 3), (7, 17), (14, 17), (12, 28), (24, 13), (17, 13)],
        R["stamina"].base,
    )
    bolt = _shade(bolt, R["stamina"], contrast=1.25)
    pal.draw_line(bolt, 17, 5, 9, 16, R["stamina"].spec, thickness=1)
    pal.set_px(bolt, 18, 4, R["snow"].spec)
    return _outline(bolt, R["stamina"].outline)


def _ui_hunger() -> Image.Image:
    img = _new()
    # 뼈대 (우하단 튀어나옴, 전체 bbox 2..29 준수)
    bone = _new()
    pal.draw_line(bone, 16, 16, 23, 23, R["bone"].light, thickness=3)
    pal.fill_circle(bone, 22.5, 25.5, 1.8, R["bone"].base)
    pal.fill_circle(bone, 25.5, 22.5, 1.8, R["bone"].light)
    bone = _shade(bone, R["bone"], contrast=1.15)
    pal.set_px(bone, 25, 21, R["bone"].spec)
    bone = _outline(bone, R["bone"].outline)
    # 노릇한 구운 고기 살코기(좌상단)
    meat = _new()
    pal.fill_ellipse(meat, 12.0, 12.0, 7.2, 5.8, R["hunger"].base)
    pal.fill_circle(meat, 15.5, 15.5, 4.0, R["cooked_meat"].base)
    meat = _shade(meat, R["hunger"], contrast=1.22)
    pal.draw_line(meat, 8, 9, 12, 7, R["hunger"].spec, thickness=1)
    pal.set_px(meat, 8, 11, R["holy"].spec)
    meat = _outline(meat, R["hunger"].outline)
    img = _stamp(img, bone)
    return _stamp(img, meat)


def _ui_xp() -> Image.Image:
    star = _new()
    pts = [
        (15.5, 3), (19, 12), (28, 15.5), (19, 19),
        (15.5, 28), (12, 19), (3, 15.5), (12, 12),
    ]
    pal.fill_polygon(star, pts, R["xp"].base)
    # 4면 패싯 크리스탈 명암
    pal.fill_polygon(star, [(15.5, 3), (15.5, 15.5), (12, 12)], R["xp"].spec)
    pal.fill_polygon(star, [(3, 15.5), (15.5, 15.5), (12, 12)], R["xp"].light)
    pal.fill_polygon(star, [(15.5, 3), (19, 12), (15.5, 15.5)], R["xp"].light)
    pal.fill_polygon(star, [(28, 15.5), (19, 19), (15.5, 15.5)], R["xp"].dark)
    pal.fill_polygon(star, [(15.5, 28), (12, 19), (15.5, 15.5)], R["xp"].dark)
    pal.set_px(star, 15, 15, R["snow"].spec)
    # 작은 반짝이 점
    pal.set_px(star, 7, 7, R["xp"].spec)
    pal.set_px(star, 24, 24, R["xp"].light)
    return _outline(star, R["xp"].outline)


def _ui_gold() -> Image.Image:
    out = _new()
    # 뒤/아래 2개 쌓인 금화 + 앞면 큰 금화
    coins = [(12, 21, 6.2, 4.4), (17, 17, 6.5, 4.6), (17, 12, 6.5, 4.8)]
    for idx, (cx, cy, rx, ry) in enumerate(coins):
        c = _new()
        pal.fill_ellipse(c, cx, cy + 2, rx, ry, R["gold"].dark)
        pal.fill_ellipse(c, cx, cy, rx, ry, R["gold"].base)
        pal.fill_ellipse(c, cx, cy, rx - 1.7, ry - 1.3, R["gold"].light if idx == 2 else R["amber"].base)
        pal.draw_line(c, cx - 3, cy - 1, cx - 1, cy - 2, R["gold"].spec)
        if idx == 2:
            # 중앙 다이아몬드 코인 문양 + 강한 광택
            pal.fill_diamond(c, cx, cy, 2.0, 1.5, R["gold"].base)
            pal.set_px(c, cx - 1, cy - 1, R["holy"].spec)
        c = _outline(c, R["gold"].outline)
        out = _stamp(out, c)
    _draw_sparkle(out, 24, 6, 1, R["holy"].spec, R["gold"].light)
    return out


def _ui_atk() -> Image.Image:
    return _draw_diag_sword(
        R["silver"], R["gold"], R["leather"],
        x0=6, y0=25, x1=25, y1=6, blade_w=4, guard_half=5,
    )


def _ui_def() -> Image.Image:
    sh = _draw_heater_shield(R["iron"], cx=15.5, y_top=4, half_w=10, y_bot=27)
    # 중앙 십자 골드 보강재
    pal.draw_vline(sh, 15, 6, 24, R["ui_gold"].light)
    pal.draw_vline(sh, 16, 6, 24, R["ui_gold"].base)
    pal.draw_hline(sh, 7, 24, 13, R["ui_gold"].base)
    pal.draw_hline(sh, 7, 15, 13, R["ui_gold"].light)
    pal.set_px(sh, 15, 13, R["holy"].spec)
    return sh


def _ui_crit() -> Image.Image:
    star = _new()
    cx, cy = 15.5, 15.5
    pts: list[tuple[float, float]] = []
    for i in range(16):
        ang = math.radians(i * 22.5 - 90)
        rad = 12.2 if (i % 2 == 0) else 5.2
        pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
    pal.fill_polygon(star, pts, R["fire"].base)
    inner_pts: list[tuple[float, float]] = []
    for i in range(16):
        ang = math.radians(i * 22.5 - 90)
        rad = 8.4 if (i % 2 == 0) else 3.6
        inner_pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
    pal.fill_polygon(star, inner_pts, R["gold"].light)
    pal.fill_circle(star, cx, cy, 3.0, R["holy"].spec)
    return _outline(star, R["fire"].outline)


def _ui_lifesteal() -> Image.Image:
    h = _draw_heart(14.0, 14.5, R["bleed"], scale=1.08)
    h = _outline(h, R["bleed"].outline)
    # 붉은 하트 위에 선명하게 박힌 두 쌍의 뾰족한 흡혈 송곳니(입꼬리 음영 + 넓은 밑변→뾰족 끝)
    pal.draw_hline(h, 8, 19, 13, R["bleed"].outline)
    for cx_f in (11, 17):
        pal.fill_polygon(h, [(cx_f - 2, 14), (cx_f + 2, 14), (cx_f, 21)], R["bleed"].outline)
        pal.fill_polygon(h, [(cx_f - 1, 14), (cx_f + 1, 14), (cx_f, 19)], R["bone"].light)
        pal.draw_vline(h, cx_f - 1, 14, 16, R["bone"].spec)
        pal.set_px(h, cx_f, 19, R["snow"].spec)
    # 우하단 반짝이는 선혈 방울
    drop = _new()
    pal.fill_polygon(drop, [(24, 16), (27, 22), (24, 26), (21, 22)], R["bleed"].light)
    pal.set_px(drop, 23, 21, R["bleed"].spec)
    drop = _outline(drop, R["bleed"].outline)
    return _stamp(h, drop)


def _ui_reflect() -> Image.Image:
    # 가시 돋친 철/보라 방패 + 바깥쪽 시안 반사 글린트 화살촉 (2..29 준수)
    spikes = _new()
    pal.fill_polygon(spikes, [(13, 8), (15.5, 3), (18, 8)], R["silver"].spec)
    pal.fill_polygon(spikes, [(8, 11), (3, 14), (8, 17)], R["silver"].light)
    pal.fill_polygon(spikes, [(23, 11), (28, 14), (23, 17)], R["silver"].light)
    pal.fill_polygon(spikes, [(9, 19), (5, 23), (11, 23)], R["silver"].base)
    pal.fill_polygon(spikes, [(22, 19), (26, 23), (20, 23)], R["silver"].base)
    spikes = _outline(spikes, R["steel_dark"].outline)

    sh = _draw_heater_shield(R["steel_dark"], cx=15.5, y_top=7, half_w=7, y_bot=26)
    # 좌/우 외향 시안 반사 글린트(<< >>)
    pal.set_px(sh, 5, 14, R["crystal"].spec)
    pal.set_px(sh, 6, 13, R["crystal"].light)
    pal.set_px(sh, 6, 15, R["crystal"].light)
    pal.set_px(sh, 26, 14, R["crystal"].spec)
    pal.set_px(sh, 25, 13, R["crystal"].light)
    pal.set_px(sh, 25, 15, R["crystal"].light)
    # 방패 중앙 반짝임
    pal.draw_line(sh, 15, 11, 15, 21, R["crystal"].spec, thickness=1)
    pal.set_px(sh, 14, 15, R["snow"].spec)
    pal.set_px(sh, 16, 15, R["snow"].spec)
    return _stamp(spikes, sh)


def _ui_move_speed() -> Image.Image:
    out = _new()
    # 좌측 바람 스피드 라인
    pal.draw_hline(out, 3, 7, 15, R["ice"].light)
    pal.draw_hline(out, 4, 8, 19, R["crystal"].spec)
    pal.draw_hline(out, 3, 6, 23, R["ice"].base)
    # 또렷한 부츠(발목 커프 + 발등 + 밑창 분리)
    boot = _new()
    pal.fill_rect(boot, 11, 9, 18, 22, R["ice"].base)
    pal.fill_rect(boot, 11, 19, 24, 23, R["ice"].base)
    pal.fill_rect(boot, 23, 20, 26, 23, R["ice"].light)
    boot = _shade(boot, R["ice"], contrast=1.18)
    # 발목 칼라 + 밑창 강조
    pal.fill_rect(boot, 10, 9, 19, 11, R["snow"].light)
    pal.draw_hline(boot, 10, 18, 9, R["snow"].spec)
    pal.draw_hline(boot, 11, 25, 24, R["ui_info"].outline)
    pal.draw_hline(boot, 11, 25, 23, R["slate"].base)
    boot = _outline(boot, R["ice"].outline)
    # 뒤꿈치에서 뻗어 나가는 흰 날개 (부츠 발목 가리지 않게 좌측 후방 배치)
    wing = _new()
    pal.fill_polygon(
        wing,
        [(11, 15), (4, 8), (8, 7), (13, 12), (9, 13), (12, 17)],
        R["snow"].light,
    )
    pal.draw_line(wing, 6, 9, 11, 13, R["crystal"].light, thickness=1)
    pal.draw_line(wing, 8, 8, 12, 12, R["snow"].spec, thickness=1)
    wing = _outline(wing, R["ice"].outline)
    out = _stamp(out, wing)
    return _stamp(out, boot)


def _ui_phase_day() -> Image.Image:
    sun = _new()
    cx, cy = 15.5, 15.5
    for i in range(8):
        ang = math.radians(i * 45)
        x0 = int(round(cx + math.cos(ang) * 8.2))
        y0 = int(round(cy + math.sin(ang) * 8.2))
        x1 = int(round(cx + math.cos(ang) * 11.8))
        y1 = int(round(cy + math.sin(ang) * 11.8))
        pal.draw_line(sun, x0, y0, x1, y1, R["gold"].light, thickness=2)
    pal.fill_circle(sun, cx, cy, 6.2, R["gold"].base)
    pal.fill_circle(sun, cx - 1, cy - 1, 4.2, R["gold"].light)
    pal.fill_circle(sun, cx - 2, cy - 2, 2.0, R["holy"].spec)
    return _outline(sun, R["amber"].outline)


def _ui_phase_dusk() -> Image.Image:
    img = _new()
    # 지는 주황 태양(반원)
    sun = _new()
    pal.fill_circle(sun, 15.5, 17.5, 7.6, R["fire"].base)
    pal.fill_circle(sun, 15.5, 17.0, 5.4, R["amber"].light)
    pal.fill_circle(sun, 14.5, 15.5, 2.5, R["gold"].spec)
    # 수평선 아래 잘라내기
    for y in range(19, TILE_SIZE):
        for x in range(TILE_SIZE):
            pal.set_px(sun, x, y, (0, 0, 0, 0))
    # 구름 띠
    pal.draw_hline(sun, 5, 11, 12, R["fire"].light)
    pal.draw_hline(sun, 21, 26, 10, R["amber"].base)
    sun = _outline(sun, R["fire"].outline)
    # 짙은 남보라 수평선 + 반사 물결
    sea = _new()
    pal.fill_rect(sea, 3, 19, 28, 25, R["shadow"].dark)
    pal.draw_hline(sea, 3, 28, 19, R["fire"].light)
    pal.draw_hline(sea, 8, 23, 21, R["amber"].base)
    pal.draw_hline(sea, 11, 20, 23, R["fire"].base)
    pal.draw_hline(sea, 14, 17, 25, R["gold"].light)
    sea = _outline(sea, R["shadow"].outline)
    img = _stamp(img, sun)
    return _stamp(img, sea)


def _ui_phase_night() -> Image.Image:
    moon = _new()
    pal.fill_circle(moon, 13.5, 16.0, 8.8, R["silver"].light)
    pal.fill_circle(moon, 17.5, 13.5, 7.2, (0, 0, 0, 0))
    # 은은한 광택
    for y in range(TILE_SIZE):
        for x in range(TILE_SIZE):
            if pal.get_px(moon, x, y)[3] > 0:
                if x <= 9 and y <= 16:
                    pal.set_px(moon, x, y, R["snow"].spec)
                elif y >= 21:
                    pal.set_px(moon, x, y, R["xp"].light)
    moon = _outline(moon, R["ui_slate"].outline)
    # 별 2개
    stars = _new()
    _draw_sparkle(stars, 23, 8, 2, R["holy"].spec, R["gold"].light)
    _draw_sparkle(stars, 25, 18, 1, R["snow"].spec, R["xp"].light)
    stars = _outline(stars, R["ui_slate"].outline)
    return _stamp(moon, stars)


def _ui_phase_dawn() -> Image.Image:
    img = _new()
    # 떠오르는 분홍-황금 태양
    sun = _new()
    pal.fill_circle(sun, 15.5, 18.0, 7.2, R["berry"].light)
    pal.fill_circle(sun, 15.5, 17.2, 5.0, R["amber"].light)
    pal.fill_circle(sun, 15.0, 16.0, 2.6, R["holy"].spec)
    # 햇살 3줄기
    pal.draw_line(sun, 15, 7, 15, 4, R["gold"].light, thickness=2)
    pal.draw_line(sun, 8, 10, 6, 8, R["berry"].light, thickness=1)
    pal.draw_line(sun, 23, 10, 25, 8, R["gold"].light, thickness=1)
    for y in range(20, TILE_SIZE):
        for x in range(TILE_SIZE):
            pal.set_px(sun, x, y, (0, 0, 0, 0))
    sun = _outline(sun, R["berry"].outline)
    # 앞쪽 완만한 초록 언덕
    hill = _new()
    pal.fill_ellipse(hill, 15.5, 25.5, 12.5, 6.2, R["grass"].base)
    for y in range(26, TILE_SIZE):
        for x in range(TILE_SIZE):
            pal.set_px(hill, x, y, (0, 0, 0, 0))
    pal.draw_hline(hill, 5, 26, 20, R["grass"].light)
    pal.draw_hline(hill, 9, 22, 19, R["grass"].spec)
    hill = _outline(hill, R["grass"].outline)
    img = _stamp(img, sun)
    return _stamp(img, hill)


def _ui_safe_zone() -> Image.Image:
    """에메랄드 수호 방패와 안전 아치 문."""
    sh = _draw_heater_shield(R["ui_safe"], cx=15.5, y_top=4, half_w=10, y_bot=27)
    # 중앙 안식처(작은 집/아치 문)
    pal.fill_polygon(sh, [(15.5, 9), (21, 14), (10, 14)], R["snow"].spec)
    pal.fill_rect(sh, 11, 14, 20, 21, R["emerald"].dark)
    pal.fill_rect(sh, 14, 16, 17, 21, R["holy"].spec)
    pal.set_px(sh, 15, 16, R["gold"].light)
    return sh


def _ui_boss() -> Image.Image:
    """뿔과 왕관을 쓴 보스 해골."""
    img = _new()
    # 좌/우 굽은 흑요 뿔
    horns = _new()
    pal.fill_polygon(horns, [(9, 13), (4, 8), (5, 4), (9, 8), (11, 11)], R["obsidian"].base)
    pal.fill_polygon(horns, [(22, 13), (27, 8), (26, 4), (22, 8), (20, 11)], R["obsidian"].dark)
    pal.draw_line(horns, 5, 5, 8, 9, R["obsidian"].spec, thickness=1)
    pal.draw_line(horns, 26, 5, 23, 9, R["obsidian"].light, thickness=1)
    horns = _outline(horns, R["obsidian"].outline)
    # 해골 두개골
    skull = _new()
    pal.fill_ellipse(skull, 15.5, 15.5, 7.6, 7.0, R["bone"].base)
    pal.fill_rect(skull, 11, 20, 20, 26, R["bone"].base)
    skull = _shade(skull, R["bone"], contrast=1.18)
    # 붉은 눈구멍 + 코 + 이빨 틈
    pal.fill_rect(skull, 10, 14, 13, 17, R["ui_purple"].outline)
    pal.fill_rect(skull, 18, 14, 21, 17, R["ui_purple"].outline)
    pal.set_px(skull, 11, 15, R["ruby"].light)
    pal.set_px(skull, 12, 16, R["ruby"].spec)
    pal.set_px(skull, 19, 16, R["ruby"].spec)
    pal.set_px(skull, 20, 15, R["ruby"].light)
    pal.fill_rect(skull, 15, 18, 16, 19, R["ui_purple"].outline)
    pal.draw_vline(skull, 13, 23, 25, R["ui_purple"].outline)
    pal.draw_vline(skull, 16, 23, 25, R["ui_purple"].outline)
    pal.draw_vline(skull, 18, 23, 25, R["ui_purple"].outline)
    skull = _outline(skull, R["obsidian"].outline)
    # 상단 보스 왕관
    crown = _new()
    pal.fill_polygon(crown, [(10, 10), (10, 5), (13, 8), (15.5, 4), (18, 8), (21, 5), (21, 10)], R["ui_purple"].base)
    pal.draw_hline(crown, 10, 21, 9, R["gold"].light)
    pal.set_px(crown, 15, 6, R["ruby"].light)
    pal.set_px(crown, 11, 6, R["aether"].spec)
    crown = _outline(crown, R["ui_purple"].outline)

    img = _stamp(img, horns)
    img = _stamp(img, skull)
    return _stamp(img, crown)


def _ui_raid() -> Image.Image:
    """진홍 불꽃 위 교차한 쌍검(야간 습격 경고)."""
    flame = _new()
    pal.fill_polygon(
        flame,
        [(15.5, 3), (22, 11), (25, 18), (21, 26), (10, 26), (6, 18), (9, 11)],
        R["ui_danger"].base,
    )
    pal.fill_polygon(
        flame,
        [(15.5, 8), (20, 14), (21, 21), (15.5, 25), (10, 21), (11, 14)],
        R["fire"].light,
    )
    pal.fill_ellipse(flame, 15.5, 20, 3.2, 3.8, R["gold"].light)
    pal.set_px(flame, 15, 18, R["holy"].spec)
    flame = _outline(flame, R["ui_danger"].outline)

    s1 = _draw_diag_sword(
        R["silver"], R["gold"], R["leather"],
        x0=6, y0=25, x1=25, y1=6, blade_w=2, guard_half=3,
    )
    s2 = pal.mirror_x(s1)
    return _stamp(_stamp(flame, s1), s2)


def _ui_sort() -> Image.Image:
    """긴->짧은 정렬 막대 3개 + 우측 하향 화살표."""
    bars = _new()
    specs = ((4, 18, 7), (4, 14, 14), (4, 10, 21))
    for x0, x1, y in specs:
        pal.fill_rect(bars, x0, y, x1, y + 3, R["silver"].base)
        pal.draw_hline(bars, x0, x1 - 1, y, R["silver"].spec)
        pal.draw_hline(bars, x0 + 1, x1, y + 3, R["ui_metal"].dark)
    bars = _outline(bars, R["ui_metal"].outline)
    arr = _draw_arrow(23, 6, 23, 24, R["ui_info"], head_len=4, shaft_w=3)
    return _stamp(bars, arr)


def _ui_merge() -> Image.Image:
    """좌우 목재 상자 2개가 중앙으로 합쳐지는 병합 아이콘."""
    left_box = _new()
    pal.fill_rect(left_box, 3, 9, 11, 22, R["planks"].base)
    pal.draw_hline(left_box, 3, 11, 9, R["planks"].spec)
    pal.draw_hline(left_box, 3, 11, 22, R["wood"].dark)
    pal.draw_line(left_box, 4, 10, 10, 21, R["wood"].dark)
    pal.draw_line(left_box, 10, 10, 4, 21, R["wood"].dark)
    left_box = _outline(left_box, R["wood"].outline)

    right_box = _new()
    pal.fill_rect(right_box, 20, 9, 28, 22, R["planks"].base)
    pal.draw_hline(right_box, 20, 28, 9, R["planks"].spec)
    pal.draw_hline(right_box, 20, 28, 22, R["wood"].dark)
    pal.draw_line(right_box, 21, 10, 27, 21, R["wood"].dark)
    pal.draw_line(right_box, 27, 10, 21, 21, R["wood"].dark)
    right_box = _outline(right_box, R["wood"].outline)

    # 중앙에서 서로 안쪽을 향해 합쳐지는 선명한 에메랄드 화살촉 2개(>  <)
    arrows = _new()
    pal.fill_polygon(arrows, [(15, 15.5), (10, 11), (10, 20)], R["ui_safe"].light)
    pal.fill_polygon(arrows, [(16, 15.5), (21, 11), (21, 20)], R["ui_safe"].base)
    pal.draw_vline(arrows, 10, 12, 16, R["ui_safe"].spec)
    pal.set_px(arrows, 14, 15, R["snow"].spec)
    arrows = _outline(arrows, R["ui_safe"].outline)
    return _stamp(_stamp(left_box, right_box), arrows)


def _ui_search() -> Image.Image:
    """선명한 유리 돋보기."""
    handle = _new()
    pal.draw_line(handle, 19, 19, 26, 26, R["wood"].base, thickness=4)
    handle = _shade(handle, R["wood"], contrast=1.18)
    pal.draw_line(handle, 20, 19, 26, 25, R["wood"].spec, thickness=1)
    handle = _outline(handle, R["wood"].outline)

    lens = _new()
    pal.fill_circle(lens, 13, 13, 7.8, R["silver"].base)
    lens = _shade(lens, R["silver"], contrast=1.2)
    pal.fill_circle(lens, 13, 13, 5.4, R["glass"].base)
    pal.draw_line(lens, 9, 12, 12, 9, R["snow"].spec, thickness=2)
    pal.set_px(lens, 15, 16, R["ice"].light)
    lens = _outline(lens, R["ui_metal"].outline)
    return _stamp(handle, lens)


def _ui_settings() -> Image.Image:
    """대칭 8톱니 슬레이트 강철 기어(16px~32px 면도날 선명도)."""
    gear = _new()
    # 축 정렬 4톱니(두께 4px, 완벽 대칭)
    pal.fill_rect(gear, 13, 3, 18, 28, R["ui_metal"].base)
    pal.fill_rect(gear, 3, 13, 28, 18, R["ui_metal"].base)
    # 45° 대각선 4톱니 (깔끔한 4×4 블록 스탬프)
    for tx, ty in ((6, 6), (22, 6), (6, 22), (22, 22)):
        pal.fill_rect(gear, tx, ty, tx + 3, ty + 3, R["ui_metal"].base)
    # 본체 링
    pal.fill_circle(gear, 15.5, 15.5, 8.8, R["ui_metal"].base)
    gear = _shade(gear, R["ui_metal"], contrast=1.22)
    # 톱니 상좌단 스페큘러 엣지
    pal.draw_hline(gear, 14, 17, 3, R["silver"].spec)
    pal.draw_vline(gear, 3, 14, 17, R["silver"].spec)
    pal.set_px(gear, 6, 6, R["silver"].spec)
    # 중앙 축 구멍 + 음영 링
    for y in range(TILE_SIZE):
        for x in range(TILE_SIZE):
            d = math.hypot(x - 15.5, y - 15.5)
            if d <= 3.6:
                pal.set_px(gear, x, y, (0, 0, 0, 0))
            elif d <= 4.8:
                pal.set_px(gear, x, y, R["ui_metal"].outline if (x + y < 31) else R["ui_metal"].dark)
    return _outline(gear, R["ui_metal"].outline)


def _ui_mute() -> Image.Image:
    """스피커 + 굵은 빨강 X."""
    spk = _draw_speaker()
    x_mark = _new()
    pal.draw_line(x_mark, 18, 11, 26, 20, R["ui_danger"].base, thickness=3)
    pal.draw_line(x_mark, 26, 11, 18, 20, R["ui_danger"].base, thickness=3)
    pal.draw_line(x_mark, 18, 11, 21, 14, R["ui_danger"].spec, thickness=1)
    pal.draw_line(x_mark, 26, 11, 23, 14, R["ui_danger"].light, thickness=1)
    x_mark = _outline(x_mark, R["ui_danger"].outline)
    return _stamp(spk, x_mark)


def _ui_unmute() -> Image.Image:
    """스피커 + 시안 음파 호 2겹."""
    spk = _draw_speaker()
    waves = _new()
    for cx, cy, rad in ((16, 15.5, 4.4), (16, 15.5, 8.2)):
        for deg in range(-48, 49, 4):
            ang = math.radians(deg)
            wx = int(round(cx + math.cos(ang) * rad))
            wy = int(round(cy + math.sin(ang) * rad))
            col = R["crystal"].spec if deg < 0 else R["ui_info"].base
            pal.set_px(waves, wx, wy, col)
            pal.set_px(waves, wx + 1, wy, R["ui_info"].light if deg < 0 else R["ui_info"].dark)
    waves = _outline(waves, R["ui_info"].outline)
    return _stamp(spk, waves)


def _ui_save() -> Image.Image:
    """클래식 파란 플로피 디스크."""
    disk = _new()
    pal.fill_polygon(disk, [(5, 4), (24, 4), (27, 7), (27, 27), (5, 27)], R["sapphire"].base)
    disk = _shade(disk, R["sapphire"], contrast=1.12)
    # 상단 은색 셔터
    pal.fill_rect(disk, 9, 4, 21, 12, R["silver"].light)
    pal.fill_rect(disk, 16, 6, 19, 10, R["ui_slate"].dark)
    pal.draw_hline(disk, 9, 20, 4, R["snow"].spec)
    # 하단 흰색 라벨 + 줄 2개
    pal.fill_rect(disk, 8, 16, 23, 26, R["cloth"].light)
    pal.draw_hline(disk, 8, 23, 16, R["snow"].spec)
    pal.draw_hline(disk, 10, 21, 19, R["ui_slate"].light)
    pal.draw_hline(disk, 10, 19, 22, R["ui_slate"].light)
    pal.draw_hline(disk, 10, 21, 24, R["ui_danger"].base)
    return _outline(disk, R["sapphire"].outline)


def _ui_enhance() -> Image.Image:
    """분리된 대장간 망치 + 우상단 빛나는 황금 상향 셰브런."""
    # 우상단 황금 셰브런 (망치와 명확한 간격 유지)
    chev = _new()
    pal.draw_line(chev, 18, 10, 22, 5, R["gold"].light, thickness=2)
    pal.draw_line(chev, 22, 5, 26, 10, R["gold"].base, thickness=2)
    pal.draw_line(chev, 18, 10, 22, 5, R["holy"].spec, thickness=1)
    chev = _outline(chev, R["gold"].outline)
    # 좌하단 대장간 망치(T형 강철 헤드 + 목재 자루)
    handle = _new()
    pal.draw_line(handle, 6, 25, 15, 16, R["wood"].base, thickness=3)
    handle = _shade(handle, R["wood"], contrast=1.18)
    handle = _outline(handle, R["wood"].outline)
    head = _new()
    pal.fill_polygon(head, [(8, 13), (12, 9), (19, 16), (15, 20)], R["iron"].base)
    head = _shade(head, R["iron"], contrast=1.24)
    pal.draw_line(head, 9, 13, 12, 10, R["silver"].spec, thickness=1)
    pal.draw_line(head, 15, 19, 18, 16, R["steel_dark"].dark, thickness=1)
    head = _outline(head, R["iron"].outline)
    out = _stamp(_stamp(chev, handle), head)
    _draw_sparkle(out, 24, 17, 2, R["holy"].spec, R["gold"].light)
    return out


def _ui_skills() -> Image.Image:
    """빛나는 펼쳐진 마도서(스킬북)."""
    book = _new()
    # 가죽 표지
    pal.fill_rect(book, 3, 12, 28, 25, R["ui_purple"].dark)
    pal.draw_hline(book, 3, 28, 25, R["ui_purple"].outline)
    # 좌/우 아치형 양피지 페이지
    pal.fill_polygon(book, [(5, 13), (10, 11), (15, 13), (15, 23), (10, 22), (5, 23)], R["parchment"].light)
    pal.fill_polygon(book, [(16, 13), (21, 11), (26, 13), (26, 23), (21, 22), (16, 23)], R["parchment"].base)
    pal.draw_vline(book, 15, 13, 24, R["ui_wood"].dark)
    pal.draw_vline(book, 16, 13, 24, R["ui_wood"].base)
    # 중앙 책갈피 리본
    pal.draw_vline(book, 16, 23, 27, R["ruby"].light)
    pal.draw_vline(book, 15, 23, 26, R["ruby"].base)
    # 페이지 위 마력 룬 줄
    pal.draw_hline(book, 7, 12, 15, R["rune"].base)
    pal.draw_hline(book, 7, 11, 18, R["rune"].dark)
    pal.draw_hline(book, 19, 24, 15, R["aether"].base)
    pal.draw_hline(book, 19, 23, 18, R["aether"].dark)
    book = _outline(book, R["ui_purple"].outline)
    # 책 위 떠오르는 비전 별
    spark = _new()
    _draw_sparkle(spark, 15, 7, 3, R["snow"].spec, R["crystal"].light)
    pal.set_px(spark, 16, 7, R["aether"].light)
    spark = _outline(spark, R["aether"].outline)
    return _stamp(book, spark)


def _ui_shop_buy() -> Image.Image:
    """주머니 안으로 들어가는 금화 + 하향 초록 화살표."""
    pouch = _draw_mini_pouch(R["leather"], R["gold"])
    coin = _new()
    pal.fill_circle(coin, 12, 10, 4.0, R["gold"].base)
    pal.fill_circle(coin, 12, 10, 2.3, R["gold"].light)
    pal.set_px(coin, 11, 9, R["holy"].spec)
    coin = _outline(coin, R["gold"].outline)
    arr = _draw_arrow(22, 4, 22, 15, R["ui_safe"], head_len=4, shaft_w=2)
    return _stamp(_stamp(pouch, coin), arr)


def _ui_shop_sell() -> Image.Image:
    """주머니에서 솟아오르는 금화 2개 + 상향 금색 화살표."""
    pouch = _draw_mini_pouch(R["leather"], R["ui_slate"])
    c_back = _new()
    pal.fill_circle(c_back, 15, 11, 3.0, R["amber"].base)
    c_back = _outline(c_back, R["gold"].outline)
    coin = _new()
    pal.fill_circle(coin, 10, 9, 3.8, R["gold"].base)
    pal.fill_circle(coin, 10, 9, 2.1, R["gold"].light)
    pal.set_px(coin, 9, 8, R["holy"].spec)
    coin = _outline(coin, R["gold"].outline)
    arr = _draw_arrow(22, 15, 22, 4, R["ui_gold"], head_len=4, shaft_w=2)
    return _stamp(_stamp(_stamp(pouch, c_back), coin), arr)


# ---------------------------------------------------------------------------
# 독립 앱 실행 아이콘 (`packaging/icon.ico`, 16/32/48/256px RGBA)
# ---------------------------------------------------------------------------


def render_app_icon() -> Image.Image:
    """Voxel Frontier 대표 32×32 RGBA 앱 아이콘(16px 파비콘~256px 고해상도 겸용).

    - 굵은 다크 네이비 보호 외곽선(`#161D2E`)으로 밝은 Explorer와 어두운 작업표시줄
      양쪽에서 선명하게 분리된다.
    - 전 면적 `1..30` 내 여백 확보, 주요 획을 2px 단위로 설계해 16×16 NEAREST에서도 선명하다.
    """
    img = _new()
    cx = 16

    # 1) 하단 아이소메트릭 복셀 큐브 (x=5..27, y=12..29, 외곽선 y=1..30 완벽 대칭 모서리)
    half_w = 11
    half_h = 5
    mid_y = 17
    wall_h = 7
    for y in range(11, 30):
        for x in range(4, 28):
            dx = abs(x - cx)
            dy_top = y - mid_y
            face: str | None = None
            if dx / half_w + abs(dy_top) / half_h <= 1.02:
                face = "top"
            elif cx - half_w <= x < cx:
                t = (x - (cx - half_w)) / half_w
                y_hi = mid_y + t * half_h
                if y_hi <= y <= y_hi + wall_h:
                    face = "left"
            elif cx <= x <= cx + half_w:
                t = (x - cx) / half_w
                y_hi = mid_y + half_h - t * half_h
                if y_hi <= y <= y_hi + wall_h:
                    face = "right"
            if face is None:
                continue

            if face == "top":
                if x < cx and y <= mid_y + 1:
                    col = R["grass"].light
                elif x + y <= 27:
                    col = R["grass"].spec
                else:
                    col = R["grass"].base
            elif face == "left":
                t = (x - (cx - half_w)) / half_w
                y_edge = mid_y + t * half_h
                drip = 3 if ((x // 2) % 2 == 0) else 2
                if y <= y_edge + drip:
                    col = R["grass"].base
                elif y <= y_edge + 4:
                    col = R["dirt"].light if ((x + y) % 4 != 0) else R["dirt"].base
                else:
                    col = R["stone"].base if ((x // 2 + y // 2) % 2 == 0) else R["stone"].light
            else:
                t = (cx + half_w - x) / half_w
                y_edge = mid_y + t * half_h
                drip = 3 if ((x // 2) % 2 == 1) else 2
                if y <= y_edge + drip:
                    col = R["grass"].dark
                elif y <= y_edge + 4:
                    col = R["dirt"].dark if ((x + y) % 4 != 0) else R["dirt"].base
                else:
                    col = R["slate"].base if ((x // 2 + y // 2) % 2 == 0) else R["stone"].dark
            pal.set_px(img, x, y, col)

    # 중앙 모서리 베벨 하이라이트(하단 꼭짓점 y=29와 정확히 일치)
    for y in range(mid_y + half_h, mid_y + half_h + wall_h + 1):
        if y <= mid_y + half_h + 2:
            pal.set_px(img, cx, y, R["parchment"].light)
        else:
            pal.set_px(img, cx, y, R["stone"].light)
    pal.draw_line(img, 6, mid_y + 1, cx, mid_y + half_h, R["grass"].spec, thickness=1)
    pal.draw_line(img, cx + 1, mid_y + half_h, cx + half_w - 2, mid_y + 1, R["grass"].light, thickness=1)

    # 2) 중앙 프론티어 수정 첨탑 (좌측 시안 광원, 우측 에테르 바이올렛 음영)
    pal.fill_polygon(img, [(8, 16), (10, 9), (13, 12), (13, 17)], R["crystal"].base)
    pal.draw_line(img, 9, 13, 10, 10, R["crystal"].spec, thickness=1)
    pal.fill_polygon(img, [(19, 17), (19, 11), (22, 9), (24, 16)], R["aether"].dark)
    pal.draw_line(img, 21, 11, 23, 15, R["amethyst"].base, thickness=1)
    # 중앙 오벨리스크 (2px 대칭 꼭대기 -> 16×16 축소 안정)
    pal.fill_polygon(img, [(12, 17), (12, 8), (15.5, 2), (16.5, 2), (20, 8), (20, 17)], R["crystal"].base)
    pal.fill_polygon(img, [(12, 17), (12, 8), (15.5, 2), (16, 17)], R["crystal"].light)
    pal.fill_polygon(img, [(16, 17), (16.5, 2), (20, 8), (20, 17)], R["amethyst"].base)
    pal.draw_line(img, 13, 14, 13, 8, R["crystal"].spec, thickness=2)
    pal.draw_line(img, 15, 7, 15, 3, R["snow"].spec, thickness=2)
    pal.draw_line(img, 17, 15, 19, 9, R["aether"].light, thickness=1)
    # 수정과 잔디가 만나는 시안 반사광 림
    pal.draw_hline(img, 10, 22, 17, R["crystal"].light)
    pal.set_px(img, 15, 18, R["crystal"].spec)
    pal.set_px(img, 16, 18, R["snow"].spec)

    # 3) 좌/우 상단 반짝임 (16×16 NEAREST 홀수 샘플링 23/25/27, 3/5/7에 고대비 번드 앰버 팁 배치!)
    #    - 16×16: (12,2)=#FACC15 골드 코어, (11,2)(13,2)(12,1)(12,3)=#B45309 깊은 앰버 팁 (백색/어두운 바탕 모두 선명)
    #    - 32/48/256: 네이비 외곽선 안쪽에서 #FACC15 -> #F59E0B -> #B45309 자연 그라디언트 반짝임
    spark_core = pal.hex_rgba("#FACC15")
    spark_mid = pal.hex_rgba("#F59E0B")
    spark_tip = pal.hex_rgba("#B45309")
    pal.set_px(img, 25, 5, spark_core)
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        pal.set_px(img, 25 + dx, 5 + dy, spark_mid)
    for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
        pal.set_px(img, 25 + dx, 5 + dy, spark_tip)
    pal.set_px(img, 6, 8, R["crystal"].spec)

    # 4) 굵고 선명한 보호 네이비 외곽선 (밝은/어두운 바탕 공용 고대비)
    navy_outline = pal.hex_rgba("#161D2E")
    return pal.apply_outline(img, navy_outline, eight_neighbor=False)


# ---------------------------------------------------------------------------
# 배치 디스패치 테이블 (54종)
# ---------------------------------------------------------------------------


_RENDERERS: dict[str, IconFn] = {
    # Crafting category tabs (4 new)
    "craft_cat:all": _craft_cat_all,
    "craft_cat:basic": _craft_cat_basic,
    "craft_cat:station": _craft_cat_station,
    "craft_cat:build": _craft_cat_build,
    # Filter tabs (3 new)
    "filter:gear": _filter_gear,
    "filter:resource": _filter_resource,
    "filter:consumable": _filter_consumable,
    # Milestones (8)
    "milestone:first_timber": _ms_first_timber,
    "milestone:base_camp": _ms_base_camp,
    "milestone:metal_age": _ms_metal_age,
    "milestone:homestead": _ms_homestead,
    "milestone:night_watch": _ms_night_watch,
    "milestone:ruin_seeker": _ms_ruin_seeker,
    "milestone:wayfarer": _ms_wayfarer,
    "milestone:frontier_champion": _ms_frontier_champion,
    # Set bonuses (10)
    "set:leather": _set_leather,
    "set:copper": _set_copper,
    "set:bronze": _set_bronze,
    "set:hunter": _set_hunter,
    "set:iron": _set_iron,
    "set:silver": _set_silver,
    "set:frost_beast": _set_frost_beast,
    "set:obsidian": _set_obsidian,
    "set:crystal": _set_crystal,
    "set:aether": _set_aether,
    # UI/HUD common indicators (29)
    "ui:hp": _ui_hp,
    "ui:stamina": _ui_stamina,
    "ui:hunger": _ui_hunger,
    "ui:xp": _ui_xp,
    "ui:gold": _ui_gold,
    "ui:atk": _ui_atk,
    "ui:def": _ui_def,
    "ui:crit": _ui_crit,
    "ui:lifesteal": _ui_lifesteal,
    "ui:reflect": _ui_reflect,
    "ui:move_speed": _ui_move_speed,
    "ui:phase_day": _ui_phase_day,
    "ui:phase_dusk": _ui_phase_dusk,
    "ui:phase_night": _ui_phase_night,
    "ui:phase_dawn": _ui_phase_dawn,
    "ui:safe_zone": _ui_safe_zone,
    "ui:boss": _ui_boss,
    "ui:raid": _ui_raid,
    "ui:sort": _ui_sort,
    "ui:merge": _ui_merge,
    "ui:search": _ui_search,
    "ui:settings": _ui_settings,
    "ui:mute": _ui_mute,
    "ui:unmute": _ui_unmute,
    "ui:save": _ui_save,
    "ui:enhance": _ui_enhance,
    "ui:skills": _ui_skills,
    "ui:shop_buy": _ui_shop_buy,
    "ui:shop_sell": _ui_shop_sell,
}


def render_batch() -> dict[str, Image.Image]:
    """`manifest.get_batch_ids("ui_tier2")`의 모든 54종 `32×32 RGBA` 이미지를 반환한다."""
    expected_ids = manifest.get_batch_ids("ui_tier2")
    missing = [icon_id for icon_id in expected_ids if icon_id not in _RENDERERS]
    extra = [icon_id for icon_id in _RENDERERS if icon_id not in expected_ids]
    if missing or extra:
        raise RuntimeError(f"ui_tier2 renderer mismatch: missing={missing!r}, extra={extra!r}")
    out: dict[str, Image.Image] = {}
    for icon_id in expected_ids:
        img = _RENDERERS[icon_id]()
        if img.mode != "RGBA" or img.size != (TILE_SIZE, TILE_SIZE):
            raise RuntimeError(f"{icon_id}: expected {TILE_SIZE}x{TILE_SIZE} RGBA, got {img.size} {img.mode}")
        out[icon_id] = img
    return out
