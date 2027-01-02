"""Voxel Frontier Batch 4 (`world_items`) 32x32 도트 픽셀아트 렌더러.

대상: 총 48종 (구조물 40종 + 소환 3종 + 트로피 3종 + 탈것 2종)
규격: docs/design/pixel_icon_spec.md
- 순수 Python + Pillow 전용 (`numpy` / `importlib` / 동적 실행 / 엔진 의존성 금지).
- 좌상단 `(-1, -1)` 45도 광원 통일, 1px 재질 톤 딥 외곽선, 핵심 영역 `2..29` 패딩.
- 발광 헤일로/김/수면 물결은 외곽선 적용 이후 별도 합성해 실루엣이 뭉개지지 않게 유지.
- 7종 제작대는 `craft_cat:*` 탭 별칭(24~32px)에서도 즉시 식별되도록 대형 실루엣으로 구성.
"""

from __future__ import annotations

import math
from typing import Callable

from PIL import Image

from . import manifest, palette
from .palette import (
    MaterialRamp,
    RGBA,
    TILE_SIZE,
    apply_outline,
    blend_px,
    draw_hline,
    draw_line,
    draw_vline,
    fill_circle,
    fill_diamond,
    fill_ellipse,
    fill_polygon,
    fill_rect,
    get_px,
    lerp_rgba,
    new_canvas,
    set_px,
    stamp_overlay,
)

R = palette.RAMPS


# ---------------------------------------------------------------------------
# 공통 지오메트리 · 조명 · 분리 발광 합성 헬퍼
# ---------------------------------------------------------------------------


def _a(c: RGBA, alpha: int) -> RGBA:
    return (c[0], c[1], c[2], max(0, min(255, int(alpha))))


def _iso_poly_top(cx: float, cy: float, hw: float, hh: float) -> list[tuple[float, float]]:
    return [(cx, cy - hh), (cx + hw, cy), (cx, cy + hh), (cx - hw, cy)]


def _draw_iso_slab(
    img: Image.Image,
    cx: float,
    top_cy: float,
    hw: float,
    hh: float,
    height: int,
    top_c: RGBA,
    left_c: RGBA,
    right_c: RGBA,
    edge_c: RGBA | None = None,
) -> None:
    """아이소메트릭 평면 슬래브(윗면 + 좌면 + 우면)를 그린다."""
    top_pts = _iso_poly_top(cx, top_cy, hw, hh)
    left_pts = [
        (cx - hw, top_cy),
        (cx, top_cy + hh),
        (cx, top_cy + hh + height),
        (cx - hw, top_cy + height),
    ]
    right_pts = [
        (cx, top_cy + hh),
        (cx + hw, top_cy),
        (cx + hw, top_cy + height),
        (cx, top_cy + hh + height),
    ]
    fill_polygon(img, left_pts, left_c)
    fill_polygon(img, right_pts, right_c)
    fill_polygon(img, top_pts, top_c)
    if edge_c is not None:
        draw_line(img, int(round(cx - hw)), int(round(top_cy)), int(round(cx)), int(round(top_cy + hh)), edge_c)
        draw_line(img, int(round(cx)), int(round(top_cy - hh)), int(round(cx - hw)), int(round(top_cy)), edge_c)


def _add_glow(glow_img: Image.Image, cx: float, cy: float, color: RGBA, radius: float, peak_alpha: int = 62) -> None:
    """외곽선이 적용되지 않는 전용 배경 발광 레이어에 부드러운 원형 광휘를 누적한다."""
    r = max(1.0, float(radius))
    x0 = max(2, int(math.floor(cx - r)))
    x1 = min(TILE_SIZE - 3, int(math.ceil(cx + r)))
    y0 = max(2, int(math.floor(cy - r)))
    y1 = min(TILE_SIZE - 3, int(math.ceil(cy + r)))
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            d = math.hypot(x - cx, y - cy)
            if d <= r:
                t = 1.0 - (d / r)
                a = int(round(peak_alpha * (t * t)))
                if a > 0:
                    blend_px(glow_img, x, y, _a(color, a))


def _draw_sparkle(img: Image.Image, x: int, y: int, core: RGBA, arm: RGBA | None = None, span: int = 1) -> None:
    ac = arm if arm is not None else _a(core, 195)
    for d in range(1, span + 1):
        blend_px(img, x - d, y, ac)
        blend_px(img, x + d, y, ac)
        blend_px(img, x, y - d, ac)
        blend_px(img, x, y + d, ac)
    set_px(img, x, y, core)


def _draw_flame(
    img: Image.Image,
    cx: float,
    base_y: int,
    half_w: float,
    height: float,
    seed: int = 1,
) -> None:
    """적->주황->노랑->백황 다층 불꽃을 그린다."""
    fr = R["fire"]
    y_top = max(3, int(round(base_y - height)))
    for y in range(y_top, base_y + 1):
        t = (base_y - y) / max(1.0, float(base_y - y_top))
        sway = math.sin(t * 4.2 + seed * 0.9) * (0.85 * t)
        prof = math.sin(min(1.0, t) * math.pi * 0.85) * (1.0 - 0.56 * t)
        if t < 0.25:
            prof = max(prof, 0.72 + t * 0.9)
        w = max(0.5, half_w * prof)
        for x in range(int(math.floor(cx + sway - w - 0.5)), int(math.ceil(cx + sway + w + 0.5)) + 1):
            dist = abs(x - (cx + sway)) / max(0.6, w)
            if dist > 1.0:
                continue
            if dist < 0.34 and t < 0.52:
                col = fr.spec
            elif dist < 0.62 and t < 0.72:
                col = fr.light
            elif dist < 0.86 and t < 0.88:
                col = fr.base
            else:
                col = fr.dark
            set_px(img, x, y, col)
    set_px(img, int(round(cx - half_w * 0.52)), int(round(base_y - height * 0.44)), fr.base)
    set_px(img, int(round(cx - half_w * 0.52)), int(round(base_y - height * 0.54)), fr.light)
    set_px(img, int(round(cx + half_w * 0.50)), int(round(base_y - height * 0.38)), fr.dark)
    set_px(img, int(round(cx + half_w * 0.44)), int(round(base_y - height * 0.48)), fr.base)


def _clip_to_safe_bounds(img: Image.Image, lo: int = 2, hi: int = 29) -> Image.Image:
    out = img.copy()
    px = out.load()
    for y in range(out.height):
        for x in range(out.width):
            if x < lo or x > hi or y < lo or y > hi:
                px[x, y] = (0, 0, 0, 0)
    return out


def _finish(
    img: Image.Image,
    outline_rgba: RGBA,
    *,
    glow: Image.Image | None = None,
    fx_over: Image.Image | None = None,
    eight_neighbor: bool = False,
) -> Image.Image:
    """실루엣 본체에만 1px 외곽선을 두르고, 발광/연기/물결 레이어는 외곽선 없이 분리 합성한다."""
    core = _clip_to_safe_bounds(img, 3, 28)
    outlined = apply_outline(core, outline_rgba, eight_neighbor=eight_neighbor, alpha_threshold=160)
    outlined = _clip_to_safe_bounds(outlined, 2, 29)
    if glow is not None:
        base = _clip_to_safe_bounds(glow, 2, 29)
        result = stamp_overlay(base, outlined)
    else:
        result = outlined
    if fx_over is not None:
        result = stamp_overlay(result, _clip_to_safe_bounds(fx_over, 2, 29))
    return _clip_to_safe_bounds(result, 2, 29)


def _draw_wall_slab_iso(
    img: Image.Image,
    ramp: MaterialRamp,
    *,
    top_y: int = 10,
    bot_y: int = 25,
    x_l: int = 4,
    x_r: int = 27,
) -> None:
    """성벽용 얇은 2.5D 전면/측면 사선 슬래브를 채운다."""
    split_x = 18
    front = [(x_l, top_y + 2), (split_x, top_y + 5), (split_x, bot_y + 2), (x_l, bot_y - 1)]
    side = [(split_x, top_y + 5), (x_r, top_y + 1), (x_r, bot_y - 2), (split_x, bot_y + 2)]
    top = [(x_l, top_y + 2), (x_l + 6, top_y - 1), (x_r, top_y + 1), (split_x, top_y + 5)]
    fill_polygon(img, top, ramp.light)
    fill_polygon(img, front, ramp.base)
    fill_polygon(img, side, ramp.dark)


# ---------------------------------------------------------------------------
# A. 제작대 7종 (`craft_cat:*` 탭 공용 — 대형 · 고시인성 실루엣)
# ---------------------------------------------------------------------------


def _draw_workbench() -> Image.Image:
    """작업대 (`craft_cat:gear`): 목공 테이블 + 철제 바이스 + 톱 + 망치/곡척."""
    img = new_canvas()
    w, pd, ir, st, gd = R["planks"], R["planks_dark"], R["iron"], R["steel_dark"], R["gold"]
    wd = R["wood"]

    # 뒤쪽 다리
    fill_rect(img, 9, 17, 11, 24, wd.dark)
    fill_rect(img, 20, 17, 22, 24, wd.outline)

    # 하단 가로 선반
    fill_polygon(img, [(6, 22), (24, 22), (22, 24), (8, 24)], wd.dark)
    draw_hline(img, 7, 23, 22, wd.base)

    # 앞쪽 두꺼운 다리 2개
    fill_rect(img, 5, 17, 8, 27, w.base)
    draw_vline(img, 5, 17, 27, w.light)
    draw_vline(img, 8, 17, 27, wd.dark)
    fill_rect(img, 23, 17, 26, 27, wd.base)
    draw_vline(img, 23, 17, 27, w.base)
    draw_vline(img, 26, 17, 27, wd.dark)

    # 상판
    fill_polygon(img, [(4, 14), (9, 10), (27, 10), (27, 14)], w.light)
    fill_rect(img, 4, 14, 27, 17, w.base)
    draw_hline(img, 4, 27, 14, w.spec)
    draw_hline(img, 5, 26, 17, pd.dark)
    for px in range(8, 26, 4):
        draw_line(img, px, 10, px - 3, 13, w.base)
    draw_hline(img, 9, 24, 12, w.spec)

    # 앞쪽 서랍 & 황금 손잡이
    fill_rect(img, 12, 15, 19, 16, pd.dark)
    set_px(img, 15, 15, gd.spec)
    set_px(img, 16, 15, gd.base)

    # 좌측 전면 강철 바이스
    fill_rect(img, 3, 14, 6, 19, st.base)
    fill_rect(img, 3, 14, 5, 15, ir.light)
    draw_vline(img, 3, 14, 18, ir.light)
    set_px(img, 4, 17, gd.light)
    set_px(img, 4, 18, gd.dark)
    draw_line(img, 3, 19, 7, 20, ir.base)

    # 목공 톱 (우상단 돌출)
    fill_polygon(img, [(15, 11), (22, 5), (24, 7), (17, 12)], ir.light)
    draw_line(img, 15, 11, 22, 5, ir.spec)
    draw_line(img, 17, 12, 24, 7, st.dark)
    for i in range(4):
        set_px(img, 18 + i * 2, 11 - i, st.dark)
    fill_rect(img, 12, 9, 15, 12, R["copper"].base)
    draw_hline(img, 12, 14, 9, R["copper"].light)
    set_px(img, 13, 10, R["copper"].outline)
    set_px(img, 14, 12, R["copper"].dark)

    # 황금 곡척(L자 자) — 어두운 나무 바닥 1px 그림자로 시인성 강화
    draw_hline(img, 7, 11, 14, pd.dark)
    draw_hline(img, 6, 11, 13, gd.spec)
    draw_vline(img, 11, 11, 13, gd.base)
    set_px(img, 11, 11, gd.spec)

    # 나무 망치 (좌상단)
    draw_line(img, 8, 9, 11, 11, wd.light)
    fill_rect(img, 6, 6, 9, 9, ir.base)
    draw_hline(img, 6, 8, 6, ir.spec)
    draw_vline(img, 9, 7, 9, st.dark)

    # 대팻밥 포인트
    set_px(img, 24, 13, pd.spec)
    set_px(img, 25, 12, w.spec)

    return _finish(img, wd.outline)


def _draw_furnace() -> Image.Image:
    """용광로 (`craft_cat:smelt`): 석조 돔 + 굴뚝 + 타오르는 아궁이 화염 + 분리 연기."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    st, sl, fr, ir = R["stone"], R["slate"], R["fire"], R["iron"]

    # 부드러운 연기 (외곽선 없는 fx_over)
    blend_px(fx, 17, 3, _a(ir.light, 175))
    blend_px(fx, 18, 3, _a(ir.base, 140))
    blend_px(fx, 16, 4, _a(ir.spec, 195))
    blend_px(fx, 17, 4, _a(ir.light, 155))
    blend_px(fx, 15, 5, _a(ir.spec, 160))

    # 굴뚝 본체
    fill_rect(img, 13, 6, 18, 10, st.base)
    fill_rect(img, 13, 6, 15, 10, st.light)
    fill_rect(img, 17, 6, 18, 10, st.dark)
    fill_rect(img, 12, 5, 19, 6, st.spec)
    draw_hline(img, 17, 19, 6, st.dark)
    draw_hline(img, 13, 18, 5, sl.dark)

    # 돔형 석조 본체
    dome_pts = [(7, 13), (10, 10), (21, 10), (24, 13), (26, 20), (26, 27), (5, 27), (5, 20)]
    fill_polygon(img, dome_pts, st.base)
    fill_polygon(img, [(7, 13), (10, 10), (15, 10), (13, 15), (6, 20), (5, 20)], st.light)
    fill_polygon(img, [(21, 10), (24, 13), (26, 20), (26, 27), (21, 27), (21, 15)], st.dark)
    draw_line(img, 10, 10, 19, 10, st.spec)
    draw_line(img, 7, 13, 10, 10, st.spec)
    draw_vline(img, 6, 15, 25, st.light)

    # 석재 벽돌 줄눈
    for by in (14, 18, 22, 25):
        draw_hline(img, 6, 25, by, sl.base)
    for by, offs in ((11, (14, 19)), (15, (10, 16, 22)), (19, (8, 23)), (23, (8, 23))):
        for ox in offs:
            draw_vline(img, ox, by, min(25, by + 2), sl.base)

    # 넓은 받침대
    fill_rect(img, 4, 26, 27, 28, st.dark)
    draw_hline(img, 4, 20, 26, st.light)
    draw_hline(img, 21, 27, 26, st.base)

    # 화구(아궁이) 및 강렬한 용암 화염
    fill_polygon(img, [(9, 26), (9, 19), (12, 16), (19, 16), (22, 19), (22, 26)], sl.dark)
    fill_polygon(img, [(11, 26), (11, 20), (13, 18), (18, 18), (20, 20), (20, 26)], fr.dark)
    _draw_flame(img, 15.5, 25, 4.4, 7.2, seed=3)
    draw_hline(img, 12, 19, 25, fr.base)
    set_px(img, 13, 25, fr.spec)
    set_px(img, 17, 25, fr.light)
    set_px(img, 15, 24, fr.spec)
    # 주변 석재 반사열
    for bx, by in ((10, 21), (10, 23), (21, 21), (21, 23), (12, 17), (19, 17)):
        set_px(img, bx, by, lerp_rgba(st.base, fr.base, 0.58))
    set_px(img, 15, 16, lerp_rgba(st.light, fr.light, 0.5))
    _add_glow(glow, 15.5, 22, fr.base, 6.0, 48)

    return _finish(img, sl.outline, glow=glow, fx_over=fx)


def _draw_cooking_pot() -> Image.Image:
    """요리 솥 (`craft_cat:cook`): 무쇠 가마솥 + 스튜 + 국자 + 김 + 장작불."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    st, ir, fr, wd = R["steel_dark"], R["iron"], R["fire"], R["wood"]
    br, gd = R["cooked_meat"], R["amber"]

    # 외곽선 없는 부드러운 김 (선명한 2줄 곡선)
    for sx, sy, a in (
        (10, 8, 215), (10, 7, 195), (11, 6, 175), (10, 5, 145), (11, 4, 110),
        (15, 8, 225), (16, 7, 205), (15, 6, 185), (16, 5, 155), (15, 4, 125),
    ):
        blend_px(fx, sx, sy, _a(R["silk"].spec, a))

    # 하단 장작 및 불꽃
    draw_line(img, 6, 26, 14, 24, wd.dark, thickness=2)
    draw_line(img, 17, 24, 25, 26, wd.base, thickness=2)
    set_px(img, 7, 26, wd.light)
    set_px(img, 24, 26, wd.light)
    _draw_flame(img, 15.5, 26, 5.2, 5.0, seed=5)
    _add_glow(glow, 15.5, 25, fr.base, 7.0, 50)
    draw_hline(img, 11, 20, 27, fr.dark)
    set_px(img, 14, 27, fr.light)
    set_px(img, 17, 27, fr.base)

    # 솥 좌우 손잡이 러그 (막힘 없는 깔끔한 강철 고리)
    fill_rect(img, 4, 15, 6, 17, ir.light)
    draw_hline(img, 4, 6, 17, st.dark)
    set_px(img, 4, 15, ir.spec)
    fill_rect(img, 25, 15, 27, 17, st.base)
    draw_hline(img, 25, 27, 15, ir.light)
    draw_hline(img, 25, 27, 17, st.dark)

    # 둥근 무쇠 솥 몸체 + 강한 좌상단 곡면 하이라이트
    fill_ellipse(img, 15.5, 18.5, 9.5, 6.2, st.dark)
    fill_ellipse(img, 14.5, 17.8, 8.2, 5.0, st.base)
    fill_ellipse(img, 12.2, 16.4, 4.4, 2.7, ir.base)
    for lx, ly in ((9, 16), (9, 17), (10, 18), (11, 19)):
        set_px(img, lx, ly, ir.light)
    set_px(img, 9, 16, ir.spec)
    set_px(img, 10, 15, ir.spec)
    for fx_x in range(11, 21):
        if get_px(img, fx_x, 23)[3] > 0:
            set_px(img, fx_x, 23, lerp_rgba(st.dark, fr.base, 0.62))

    # 솥 림 & 보글거리는 스튜
    fill_ellipse(img, 15.5, 12.5, 9.5, 3.0, st.base)
    fill_ellipse(img, 15.5, 12.0, 9.3, 2.6, ir.light)
    fill_ellipse(img, 15.5, 12.2, 7.6, 2.1, br.base)
    fill_ellipse(img, 14.8, 12.0, 6.0, 1.5, gd.base)
    set_px(img, 11, 12, R["herb"].light)
    set_px(img, 13, 11, gd.spec)
    set_px(img, 16, 13, br.light)
    set_px(img, 19, 12, R["herb"].base)
    set_px(img, 15, 12, gd.spec)
    draw_hline(img, 8, 14, 14, ir.spec)

    # 나무 국자
    draw_line(img, 17, 12, 23, 5, wd.base, thickness=2)
    draw_line(img, 17, 11, 22, 5, wd.light)
    set_px(img, 23, 4, wd.spec)
    set_px(img, 17, 12, br.light)

    return _finish(img, R["iron"].outline, glow=glow, fx_over=fx)


def _draw_alchemy_bench() -> Image.Image:
    """연금대 (`craft_cat:alchemy`): 원목 벤치 + 발광 보라 증류기 + 유리관 + 시안 플라스크."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    wd, pd, gl, ae, cr, gd = R["wood"], R["planks_dark"], R["glass"], R["aether"], R["crystal"], R["gold"]
    fr = R["fire"]

    # 하단 다리 & 선반 위 루비 물약
    fill_rect(img, 5, 21, 7, 27, wd.base)
    draw_vline(img, 5, 21, 27, wd.light)
    fill_rect(img, 24, 21, 26, 27, wd.dark)
    draw_hline(img, 6, 24, 25, pd.dark)
    fill_rect(img, 14, 23, 16, 25, R["ruby"].base)
    set_px(img, 14, 23, R["ruby"].spec)
    set_px(img, 15, 22, gl.light)
    set_px(img, 15, 21, gd.light)

    # 벤치 상판
    fill_polygon(img, [(3, 19), (7, 17), (28, 17), (28, 19)], wd.light)
    fill_rect(img, 3, 19, 28, 21, wd.base)
    draw_hline(img, 3, 28, 19, wd.spec)
    draw_hline(img, 4, 27, 21, pd.dark)

    # 황동 삼각대 & 가열 불꽃
    draw_line(img, 7, 18, 9, 16, gd.dark)
    draw_line(img, 15, 18, 13, 16, gd.dark)
    draw_hline(img, 8, 14, 16, gd.base)
    set_px(img, 11, 18, fr.base)
    set_px(img, 11, 17, fr.spec)

    # 보라 증류 플라스크 (분리 발광)
    _add_glow(glow, 11, 13, ae.light, 6.2, 58)
    fill_circle(img, 11, 13.0, 4.0, gl.base)
    fill_circle(img, 11, 13.8, 3.3, ae.base)
    fill_rect(img, 9, 11, 13, 12, ae.light)
    set_px(img, 10, 12, ae.spec)
    fill_rect(img, 10, 7, 12, 9, gl.light)
    set_px(img, 10, 7, gl.spec)
    fill_rect(img, 10, 5, 12, 6, wd.light)
    set_px(img, 8, 12, gl.spec)
    set_px(img, 8, 13, gl.spec)

    # 아치형 유리 코일 증류관
    draw_line(img, 12, 6, 15, 4, gl.spec)
    draw_line(img, 15, 4, 19, 5, cr.spec)
    draw_line(img, 19, 5, 21, 10, cr.light)
    set_px(img, 15, 5, ae.light)
    set_px(img, 19, 7, cr.spec)

    # 우측 시안 삼각 플라스크
    _add_glow(glow, 22, 15, cr.base, 5.2, 55)
    fill_polygon(img, [(20, 10), (23, 10), (23, 13), (26, 18), (17, 18), (20, 13)], gl.light)
    fill_polygon(img, [(19, 14), (24, 14), (26, 18), (17, 18)], cr.base)
    draw_hline(img, 19, 24, 14, cr.spec)
    set_px(img, 20, 16, cr.light)
    set_px(img, 23, 17, cr.dark)
    set_px(img, 19, 12, gl.spec)
    _draw_sparkle(fx, 24, 8, cr.spec, cr.light, span=1)

    return _finish(img, ae.outline, glow=glow, fx_over=fx)


def _draw_smithy_anvil() -> Image.Image:
    """대장간 모루 (`craft_cat:smithy`): 뿔 달린 대형 철제 모루 + 망치 + 단조 스파크."""
    img = new_canvas()
    fx = new_canvas()
    st, ir, si, wd, gd = R["steel_dark"], R["iron"], R["silver"], R["wood"], R["gold"]

    # 둥근 통나무 받침대
    fill_rect(img, 8, 24, 23, 27, wd.dark)
    fill_rect(img, 8, 24, 19, 27, wd.base)
    draw_hline(img, 9, 22, 28, wd.dark)
    draw_hline(img, 8, 23, 24, wd.light)
    draw_vline(img, 8, 24, 27, wd.light)
    draw_hline(img, 8, 23, 26, st.base)
    set_px(img, 11, 26, ir.light)
    set_px(img, 18, 26, ir.light)

    # 모루 받침 발
    fill_polygon(img, [(7, 23), (10, 20), (22, 20), (25, 23), (25, 24), (7, 24)], st.base)
    draw_line(img, 7, 23, 10, 20, ir.light)
    draw_hline(img, 10, 22, 20, ir.light)
    draw_hline(img, 7, 17, 23, ir.base)
    fill_rect(img, 19, 21, 24, 23, st.dark)

    # 모루 허리
    fill_rect(img, 12, 16, 20, 20, st.base)
    draw_vline(img, 12, 16, 20, ir.light)
    draw_vline(img, 13, 16, 19, ir.base)
    draw_vline(img, 19, 16, 20, st.dark)
    draw_vline(img, 20, 16, 20, st.outline)

    # 모루 상체 & 좌측 뿔
    fill_polygon(img, [(3, 13), (9, 11), (26, 11), (27, 13), (25, 16), (11, 16), (7, 15)], st.base)
    fill_polygon(img, [(3, 13), (9, 11), (26, 11), (27, 12), (9, 13)], ir.light)
    draw_line(img, 4, 12, 25, 11, si.spec)
    draw_hline(img, 10, 25, 12, ir.spec)
    draw_line(img, 3, 13, 9, 15, st.dark)
    draw_hline(img, 12, 25, 15, st.dark)
    set_px(img, 23, 12, st.outline)
    set_px(img, 24, 12, st.outline)

    # 망치 (모루 위와 깨끗한 여유 간격 확보)
    draw_line(img, 11, 8, 20, 4, wd.base, thickness=2)
    draw_line(img, 11, 7, 19, 3, wd.light)
    fill_polygon(img, [(19, 3), (24, 4), (22, 8), (17, 6)], ir.base)
    draw_line(img, 19, 3, 24, 4, si.spec)
    draw_line(img, 17, 6, 19, 3, ir.light)
    draw_line(img, 22, 8, 24, 4, st.dark)

    # 단조 불꽃 스파크 (외곽선 없는 깔끔한 십자 별)
    _draw_sparkle(fx, 14, 10, R["fire"].spec, gd.light, span=1)
    set_px(fx, 10, 9, R["fire"].light)
    set_px(fx, 17, 9, gd.spec)

    return _finish(img, ir.outline, fx_over=fx)


def _draw_loom_tannery() -> Image.Image:
    """가죽 직조대 (`craft_cat:loom`): 목재 직조 틀 + 선명한 날실 + 직조천 + 가죽."""
    img = new_canvas()
    wd, pd, sk, cr, am, lt = R["wood"], R["planks_dark"], R["silk"], R["copper_red"], R["amber"], R["leather"]
    te = R["crystal"]

    draw_line(img, 4, 27, 7, 24, wd.dark, thickness=2)
    draw_line(img, 27, 27, 24, 24, wd.dark, thickness=2)
    fill_rect(img, 5, 5, 7, 26, wd.base)
    draw_vline(img, 5, 5, 26, wd.light)
    draw_vline(img, 7, 5, 26, wd.dark)
    fill_rect(img, 22, 5, 24, 26, wd.base)
    draw_vline(img, 22, 5, 26, wd.light)
    draw_vline(img, 24, 5, 26, wd.dark)

    fill_rect(img, 4, 6, 25, 8, wd.light)
    draw_hline(img, 4, 25, 8, pd.dark)
    draw_hline(img, 4, 24, 6, wd.spec)
    fill_rect(img, 5, 22, 24, 24, pd.base)
    draw_hline(img, 5, 24, 22, wd.light)

    # 밝은 상아색 날실 (1px 고대비)
    for tx in range(9, 21, 2):
        draw_vline(img, tx, 9, 14, sk.spec if (tx % 4 == 1) else sk.base)

    # 직조 천 패널 (청록-황금-진홍 대비 직물)
    fill_rect(img, 8, 15, 21, 21, R["ruby"].dark)
    draw_hline(img, 8, 21, 15, R["ruby"].light)
    draw_hline(img, 8, 21, 17, am.spec)
    draw_hline(img, 8, 21, 19, te.base)
    draw_hline(img, 8, 21, 21, cr.dark)
    for rx in range(9, 21, 3):
        set_px(img, rx, 17, sk.spec)
        set_px(img, rx + 1, 19, te.spec)

    # 바디 막대 & 사선 나무 북
    fill_rect(img, 6, 13, 23, 14, wd.light)
    set_px(img, 23, 14, wd.dark)
    draw_line(img, 10, 12, 18, 15, R["planks"].spec)
    set_px(img, 14, 13, am.spec)

    # 우측 곡선 가죽 조각
    fill_polygon(img, [(24, 10), (27, 11), (28, 15), (27, 20), (25, 21), (24, 18)], lt.base)
    draw_line(img, 25, 11, 27, 11, lt.light)
    draw_vline(img, 25, 12, 18, lt.light)
    draw_vline(img, 28, 14, 16, lt.dark)
    set_px(img, 26, 13, sk.spec)
    set_px(img, 26, 17, sk.light)

    return _finish(img, wd.outline)


def _draw_rune_altar() -> Image.Image:
    """룬 제단 (`craft_cat:rune`): 어두운 점판 제단 + 밝은 림 + 공중 부양 룬 수정."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    sl, ir, rn, ae, cr = R["slate"], R["iron"], R["rune"], R["aether"], R["crystal"]

    _add_glow(glow, 15.5, 8.5, ae.light, 7.2, 62)
    _add_glow(glow, 15.5, 8.5, cr.light, 4.0, 62)

    # 계단형 제단 하단
    _draw_iso_slab(img, 15.5, 24.5, 10.5, 3.0, 3, sl.light, sl.base, sl.dark, ir.light)
    fill_rect(img, 9, 17, 22, 24, sl.base)
    fill_rect(img, 9, 17, 14, 24, sl.light)
    fill_rect(img, 18, 17, 22, 24, sl.dark)
    draw_vline(img, 9, 17, 24, ir.light)

    # 전면 선명한 시안/블루 룬 문자
    draw_vline(img, 15, 18, 23, cr.spec)
    draw_line(img, 12, 20, 15, 18, rn.spec)
    draw_line(img, 15, 18, 18, 20, rn.light)
    draw_line(img, 12, 20, 15, 23, rn.light)
    draw_line(img, 15, 23, 18, 20, rn.base)
    set_px(img, 15, 20, (255, 255, 255, 255))
    draw_vline(img, 11, 19, 22, ae.light)
    draw_vline(img, 20, 19, 22, ae.base)

    # 상단 넓은 제단 슬래브
    _draw_iso_slab(img, 15.5, 14.5, 10.0, 2.8, 2, sl.spec, sl.light, sl.dark, ir.spec)
    fill_ellipse(img, 15.5, 14.5, 4.8, 1.3, _a(rn.light, 195), blend=True)
    fill_ellipse(img, 15.5, 14.5, 2.5, 0.8, _a(cr.spec, 230), blend=True)

    # 공중 부양 룬 크리스탈
    fill_polygon(img, [(15.5, 3), (20, 8), (15.5, 13), (11, 8)], ae.base)
    fill_polygon(img, [(15.5, 3), (15.5, 13), (11, 8)], rn.light)
    fill_polygon(img, [(15.5, 3), (15.5, 8), (11, 8)], cr.light)
    fill_polygon(img, [(15.5, 8), (20, 8), (15.5, 13)], ae.dark)
    draw_vline(img, 15, 4, 12, cr.spec)
    set_px(img, 14, 6, (255, 255, 255, 255))
    set_px(img, 13, 7, cr.spec)

    # 궤도 룬 스파크 (외곽선 없음)
    _draw_sparkle(fx, 7, 9, rn.spec, ae.light, span=1)
    _draw_sparkle(fx, 24, 10, cr.spec, rn.light, span=1)
    set_px(fx, 8, 12, ae.light)
    set_px(fx, 23, 6, ae.light)

    return _finish(img, ae.outline, glow=glow, fx_over=fx)


# ---------------------------------------------------------------------------
# B. 조명 · 화염 (4종)
# ---------------------------------------------------------------------------


def _draw_campfire() -> Image.Image:
    """모닥불: 돌 고리 + 교차 장작 + 다층 화염 + 분리 불티."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    st, wd, pd, fr = R["stone"], R["wood"], R["planks_dark"], R["fire"]

    _add_glow(glow, 15.5, 14, fr.base, 8.8, 56)

    # 교차된 장작 2개
    draw_line(img, 6, 20, 25, 25, wd.dark, thickness=3)
    draw_line(img, 6, 19, 24, 24, wd.base, thickness=2)
    draw_line(img, 6, 25, 25, 20, pd.dark, thickness=3)
    draw_line(img, 7, 24, 25, 19, wd.base, thickness=2)
    fill_circle(img, 6, 20, 1.3, pd.spec)
    fill_circle(img, 25, 20, 1.3, wd.spec)

    # 날카로운 다층 화염
    _draw_flame(img, 15.5, 20, 6.2, 14.5, seed=1)
    set_px(fx, 11, 7, fr.spec)
    set_px(fx, 20, 5, fr.light)
    set_px(fx, 18, 9, fr.spec)
    set_px(fx, 13, 4, fr.base)

    # 조약돌 고리
    stones = [
        (5, 22, 2.3, 1.6, st.light),
        (9, 25, 2.6, 1.8, st.base),
        (15.5, 26.2, 3.0, 1.8, st.base),
        (22, 25, 2.6, 1.8, st.dark),
        (26, 22, 2.2, 1.6, st.dark),
    ]
    for sx, sy, rx, ry, col in stones:
        fill_ellipse(img, sx, sy, rx, ry, col)
        set_px(img, int(sx - 1), int(sy - 1), st.spec if col != st.dark else st.light)

    return _finish(img, fr.outline, glow=glow, fx_over=fx)


def _draw_torch() -> Image.Image:
    """횃불: 대각선 나무 막대 + 철제 밴드 + 힘찬 화염 + 분리 불티."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    wd, ir, st, fr = R["wood"], R["iron"], R["steel_dark"], R["fire"]

    _add_glow(glow, 20.5, 9, fr.base, 7.6, 58)

    draw_line(img, 8, 27, 19, 13, wd.dark, thickness=3)
    draw_line(img, 7, 26, 18, 12, wd.base, thickness=2)
    draw_line(img, 7, 26, 17, 13, wd.light)
    set_px(img, 8, 27, wd.outline)

    fill_polygon(img, [(15, 13), (20, 10), (22, 13), (17, 16)], st.base)
    draw_line(img, 15, 13, 20, 10, ir.light)
    draw_line(img, 17, 16, 22, 13, st.dark)
    set_px(img, 18, 13, ir.spec)

    _draw_flame(img, 20.5, 12, 4.5, 8.8, seed=2)
    set_px(fx, 24, 5, fr.light)
    set_px(fx, 16, 6, fr.spec)
    set_px(fx, 25, 9, fr.base)

    return _finish(img, wd.outline, glow=glow, fx_over=fx)


def _draw_lantern_post() -> Image.Image:
    """가로등 기둥: 아치형 철제 기둥 + 매달린 따뜻한 호박색 등불."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    st, ir, am, gd = R["steel_dark"], R["iron"], R["amber"], R["gold"]

    _add_glow(glow, 21, 15, gd.base, 7.0, 62)

    fill_rect(img, 5, 26, 13, 28, st.dark)
    draw_hline(img, 5, 11, 26, ir.light)
    fill_rect(img, 7, 24, 11, 26, st.base)
    draw_vline(img, 7, 24, 26, ir.light)

    fill_rect(img, 8, 7, 10, 24, st.base)
    draw_vline(img, 8, 7, 24, ir.light)
    draw_vline(img, 10, 7, 24, st.dark)
    draw_hline(img, 7, 11, 15, ir.base)
    set_px(img, 7, 15, ir.spec)

    draw_line(img, 9, 7, 12, 4, ir.light, thickness=2)
    draw_line(img, 12, 4, 21, 4, ir.base, thickness=2)
    draw_line(img, 12, 4, 20, 4, ir.light)
    draw_line(img, 21, 4, 22, 6, st.base)
    draw_line(img, 10, 12, 16, 5, ir.base)
    set_px(img, 11, 9, ir.spec)
    draw_vline(img, 21, 6, 9, ir.light)

    fill_polygon(img, [(17, 11), (21, 9), (25, 11)], st.base)
    draw_line(img, 17, 11, 21, 9, ir.spec)
    fill_rect(img, 18, 12, 24, 18, am.base)
    fill_rect(img, 19, 13, 23, 17, gd.light)
    fill_rect(img, 20, 14, 22, 16, gd.spec)
    draw_vline(img, 18, 12, 18, st.dark)
    draw_vline(img, 21, 12, 18, _a(st.dark, 185), blend=True)
    draw_vline(img, 24, 12, 18, st.dark)
    fill_rect(img, 18, 19, 24, 20, st.base)
    draw_hline(img, 18, 22, 19, ir.light)
    set_px(img, 21, 21, st.dark)

    _draw_sparkle(fx, 25, 8, gd.spec, am.light, span=1)

    return _finish(img, st.outline, glow=glow, fx_over=fx)


def _draw_crystal_lantern() -> Image.Image:
    """벽정 등불: 화려한 은/빙철 케이지 안에 빛나는 중앙 시안 수정 등불."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    fr, si, cr, ic = R["frost_iron"], R["silver"], R["crystal"], R["ice"]

    _add_glow(glow, 15.5, 16.0, cr.base, 8.8, 58)

    # 상단 고리
    draw_line(img, 14, 3, 17, 3, si.spec)
    set_px(img, 13, 4, si.light)
    set_px(img, 18, 4, si.base)
    set_px(img, 14, 5, si.light)
    set_px(img, 17, 5, si.dark)

    # 왕관 캡
    fill_polygon(img, [(9, 10), (13, 6), (18, 6), (22, 10)], fr.dark)
    draw_line(img, 9, 10, 13, 6, si.spec)
    draw_hline(img, 13, 18, 6, si.spec)
    fill_rect(img, 8, 10, 23, 11, si.base)
    draw_hline(img, 8, 20, 10, si.spec)

    # 중앙 다이아몬드 수정 코어
    fill_polygon(img, [(15.5, 11), (21, 16), (15.5, 22), (10, 16)], cr.base)
    fill_polygon(img, [(15.5, 11), (15.5, 22), (10, 16)], cr.light)
    fill_polygon(img, [(15.5, 16), (21, 16), (15.5, 22)], ic.dark)
    fill_diamond(img, 15.5, 15.5, 2.2, 3.0, cr.spec)
    set_px(img, 14, 14, (255, 255, 255, 255))

    # 은빛 날개 케이지 살
    draw_line(img, 9, 12, 7, 16, si.light)
    draw_line(img, 7, 16, 10, 21, si.base)
    draw_line(img, 22, 12, 24, 16, fr.base)
    draw_line(img, 24, 16, 21, 21, fr.dark)
    set_px(img, 6, 14, si.spec)
    set_px(img, 25, 14, fr.light)

    # 하단 받침 & 첨탑 끝
    fill_rect(img, 9, 21, 22, 23, fr.dark)
    draw_hline(img, 9, 19, 21, si.light)
    fill_polygon(img, [(12, 23), (19, 23), (15.5, 27)], si.base)
    draw_line(img, 12, 23, 15, 27, si.light)

    _draw_sparkle(fx, 25, 9, cr.spec, ic.light, span=1)
    set_px(fx, 7, 9, cr.spec)

    return _finish(img, fr.outline, glow=glow, fx_over=fx)


# ---------------------------------------------------------------------------
# C. 보관함 (2종)
# ---------------------------------------------------------------------------


def _draw_chest() -> Image.Image:
    """보관함: 둥근 아치 2.5D 원목 상자 + 철제 띠 + 황금 자물쇠."""
    img = new_canvas()
    w, pd, ir, st, gd = R["planks"], R["planks_dark"], R["iron"], R["steel_dark"], R["gold"]

    # 둥근 곡률 뚜껑
    lid_pts = [(5, 13), (7, 10), (9, 9), (21, 9), (24, 11), (26, 13), (26, 16), (5, 16)]
    fill_polygon(img, lid_pts, w.light)
    fill_polygon(img, [(21, 9), (24, 11), (26, 13), (26, 16), (22, 16), (22, 12)], pd.dark)
    draw_hline(img, 9, 20, 9, w.spec)
    draw_line(img, 5, 13, 8, 10, w.spec)
    draw_hline(img, 5, 21, 13, w.base)
    draw_hline(img, 6, 21, 11, w.light)

    # 하단 본체
    fill_rect(img, 5, 17, 22, 26, w.base)
    fill_rect(img, 22, 17, 26, 26, pd.dark)
    for py in (20, 23):
        draw_hline(img, 5, 21, py, pd.dark)
        draw_hline(img, 22, 26, py, pd.outline)

    # 철제 밴드 + 리벳
    fill_rect(img, 5, 13, 6, 26, st.base)
    draw_vline(img, 5, 13, 25, ir.light)
    fill_rect(img, 20, 12, 21, 26, st.base)
    draw_vline(img, 20, 12, 25, ir.light)
    fill_rect(img, 5, 16, 26, 17, st.dark)
    draw_hline(img, 5, 22, 16, ir.light)
    for rx, ry in ((5, 19), (5, 24), (21, 19), (21, 24), (25, 16), (25, 25)):
        set_px(img, rx, ry, ir.spec)

    # 중앙 황금 걸쇠 & 열쇠구멍
    fill_rect(img, 11, 15, 15, 20, gd.base)
    draw_hline(img, 11, 14, 15, gd.spec)
    draw_vline(img, 11, 15, 19, gd.light)
    draw_vline(img, 15, 16, 20, gd.dark)
    set_px(img, 13, 17, pd.outline)
    set_px(img, 13, 18, pd.outline)

    return _finish(img, pd.outline)


def _draw_large_chest() -> Image.Image:
    """대형 보관함: 광폭 3밴드 강철/황금 보강 보물 상자 + 보석 버클."""
    img = new_canvas()
    pd, wd, ir, st, gd, ag = R["planks_dark"], R["wood"], R["iron"], R["steel_dark"], R["gold"], R["ancient_gold"]

    # 둥글고 웅장한 광폭 뚜껑 (3..28)
    lid_pts = [(3, 12), (5, 9), (8, 8), (23, 8), (26, 10), (28, 12), (28, 16), (3, 16)]
    fill_polygon(img, lid_pts, wd.base)
    fill_polygon(img, [(3, 12), (5, 9), (8, 8), (23, 8), (24, 12), (3, 12)], wd.light)
    fill_polygon(img, [(23, 8), (26, 10), (28, 12), (28, 16), (24, 16), (24, 12)], pd.outline)
    draw_hline(img, 8, 22, 8, ag.light)

    # 광폭 본체
    fill_rect(img, 3, 17, 24, 27, pd.base)
    fill_rect(img, 24, 17, 28, 27, pd.outline)
    for py in (20, 23, 26):
        draw_hline(img, 3, 23, py, wd.dark)

    # 3줄 강화 철제 밴드 + 리벳
    for bx, top in ((3, 12), (13, 9), (22, 9)):
        fill_rect(img, bx, top, bx + 1, 27, st.base)
        draw_vline(img, bx, top + 1, 26, ir.light)
        set_px(img, bx, 14, ir.spec)
        set_px(img, bx, 21, ir.spec)
        set_px(img, bx, 25, ir.spec)

    # 상/중/하 황금 장식 트림
    draw_hline(img, 3, 24, 16, ag.base)
    draw_hline(img, 3, 22, 15, gd.light)
    draw_hline(img, 24, 28, 16, ag.dark)
    draw_hline(img, 3, 24, 27, gd.dark)
    fill_rect(img, 26, 12, 28, 27, st.dark)
    draw_vline(img, 27, 13, 26, ag.dark)

    # 측면 황금 고리 손잡이
    set_px(img, 25, 20, gd.light)
    set_px(img, 26, 21, gd.base)
    set_px(img, 25, 22, gd.dark)

    # 중앙 이중 대형 황금 잠금장치 + 에메랄드 보석
    fill_rect(img, 10, 14, 17, 21, gd.base)
    draw_hline(img, 10, 16, 14, gd.spec)
    draw_vline(img, 10, 14, 20, gd.light)
    draw_vline(img, 17, 15, 21, ag.dark)
    draw_hline(img, 11, 17, 21, ag.dark)
    fill_rect(img, 13, 16, 14, 18, R["emerald"].base)
    set_px(img, 13, 16, R["emerald"].spec)
    set_px(img, 14, 18, R["emerald"].dark)

    return _finish(img, pd.outline)


# ---------------------------------------------------------------------------
# D. 건축 (13종): 성벽 5, 문 2, 울타리 2, 계단 2, 농지, 철로
# ---------------------------------------------------------------------------


def _draw_wood_wall() -> Image.Image:
    """목재 성벽: 뾰족한 통나무 말뚝을 엮은 목책 아이소메트릭."""
    img = new_canvas()
    wd, pd, ir = R["wood"], R["planks_dark"], R["iron"]

    posts = [
        (4, 10, 24, wd.base, wd.light),
        (7, 9, 25, wd.base, wd.light),
        (10, 10, 26, pd.base, wd.base),
        (13, 9, 27, wd.base, wd.light),
        (16, 10, 27, wd.base, wd.light),
        (19, 10, 26, pd.dark, pd.base),
        (22, 9, 25, wd.dark, pd.base),
        (25, 10, 24, wd.dark, pd.base),
    ]
    for px, top, bot, base, hi in posts:
        set_px(img, px + 1, top - 2, hi)
        fill_rect(img, px, top - 1, px + 2, top, hi)
        fill_rect(img, px, top + 1, px + 2, bot, base)
        draw_vline(img, px, top, bot - 1, hi)
        draw_vline(img, px + 2, top + 1, bot, pd.outline if px >= 19 else wd.dark)
        if (px % 2) == 0:
            set_px(img, px + 1, (top + bot) // 2, wd.dark)

    draw_line(img, 3, 15, 18, 18, R["planks"].base, thickness=2)
    draw_line(img, 18, 18, 27, 15, pd.dark, thickness=2)
    draw_line(img, 3, 14, 18, 17, R["planks"].spec)
    draw_line(img, 3, 22, 18, 25, R["planks"].base, thickness=2)
    draw_line(img, 18, 25, 27, 22, pd.dark, thickness=2)
    draw_line(img, 3, 21, 18, 24, R["planks"].light)

    for nx, ny in ((5, 15), (11, 16), (17, 18), (22, 16), (5, 22), (17, 25)):
        set_px(img, nx, ny, ir.light)

    return _finish(img, wd.outline)


def _draw_stone_wall() -> Image.Image:
    """석재 성벽: 균형 잡힌 흉벽이 있는 아이소메트릭 석성벽."""
    img = new_canvas()
    st, sl, gr = R["stone"], R["slate"], R["grass"]

    _draw_wall_slab_iso(img, st, top_y=11, bot_y=26, x_l=4, x_r=27)

    merlons = [
        (4, 7, 8, 12, st.base),
        (11, 8, 15, 13, st.base),
        (19, 8, 23, 13, st.dark),
        (24, 7, 27, 12, st.dark),
    ]
    for x0, y0, x1, y1, side_c in merlons:
        fill_rect(img, x0, y0, x1, y1, side_c)
        draw_hline(img, x0, x1, y0, st.spec if x0 < 16 else st.light)
        draw_vline(img, x0, y0, y1, st.light if x0 < 16 else st.base)
        draw_vline(img, x1, y0, y1, st.dark)

    for off in (0, 4, 8):
        draw_line(img, 4, 15 + off, 18, 18 + off, sl.base)
        draw_line(img, 18, 18 + off, 27, 14 + off, sl.dark)
    for bx, y0, y1 in ((9, 13, 16), (14, 18, 21), (7, 20, 23), (12, 22, 25), (23, 13, 16), (22, 20, 23)):
        draw_vline(img, bx, y0, y1, sl.base)

    set_px(img, 6, 24, gr.base)
    set_px(img, 7, 24, gr.dark)
    set_px(img, 15, 25, gr.base)
    set_px(img, 19, 24, gr.dark)

    return _finish(img, sl.outline)


def _draw_iron_wall() -> Image.Image:
    """강철 성벽: 경사 장갑 흉벽 + 짙은 강철 판넬 + 밝은 베벨 리브/리벳."""
    img = new_canvas()
    ir, st, si = R["iron"], R["steel_dark"], R["silver"]

    _draw_wall_slab_iso(img, st, top_y=11, bot_y=26, x_l=4, x_r=27)

    # 전면/측면 중명도 장갑판으로 리벳 대비 극대화
    fill_polygon(img, [(4, 13), (18, 16), (18, 27), (4, 24)], st.base)
    fill_polygon(img, [(18, 16), (27, 12), (27, 23), (18, 27)], st.dark)

    for x0, x1, y0, c_front in ((4, 9, 7, ir.base), (12, 17, 9, ir.base), (20, 24, 9, st.base), (24, 27, 7, st.dark)):
        fill_polygon(img, [(x0, y0 + 2), (x0 + 1, y0), (x1 - 1, y0), (x1, y0 + 2), (x1, y0 + 5), (x0, y0 + 5)], c_front)
        draw_hline(img, x0 + 1, x1 - 1, y0, si.spec if x0 < 18 else ir.light)

    # 수직 보강 리브 & 사선 장갑 패널 라인
    for rx, y0, y1 in ((4, 13, 24), (11, 14, 25), (17, 16, 27), (22, 14, 25), (27, 12, 23)):
        draw_vline(img, rx, y0, y1, ir.light if rx <= 17 else st.outline)
    draw_line(img, 5, 14, 10, 24, st.dark)
    draw_line(img, 12, 16, 16, 25, st.dark)
    draw_line(img, 4, 13, 18, 16, si.spec)
    draw_line(img, 18, 16, 27, 12, ir.base)

    for rx, ry in ((6, 15), (9, 16), (6, 22), (9, 23), (13, 17), (15, 18), (13, 24), (15, 25), (20, 18), (24, 16)):
        set_px(img, rx, ry, si.spec)

    return _finish(img, ir.outline)


def _draw_obsidian_wall() -> Image.Image:
    """흑요 성벽: 날카로운 흑요석 가시 흉벽 + 짙은 암면 + 발광 보라 균열."""
    img = new_canvas()
    ob, ae, vd = R["obsidian"], R["aether"], R["void"]

    _draw_wall_slab_iso(img, ob, top_y=11, bot_y=26, x_l=4, x_r=27)
    fill_polygon(img, [(4, 13), (18, 16), (18, 27), (4, 24)], ob.dark)
    fill_polygon(img, [(18, 16), (27, 12), (27, 23), (18, 27)], vd.outline)

    spikes = [
        [(4, 13), (6, 6), (9, 13)],
        [(10, 14), (13, 7), (16, 15)],
        [(18, 15), (21, 7), (23, 14)],
        [(23, 13), (26, 6), (27, 12)],
    ]
    for i, sp in enumerate(spikes):
        fill_polygon(img, sp, ob.base if i < 2 else ob.dark)
        draw_line(img, int(sp[0][0]), int(sp[0][1]), int(sp[1][0]), int(sp[1][1]), ob.spec)

    # 좌상단 패싯 베벨 하이라이트
    draw_line(img, 4, 13, 18, 16, ob.spec)
    draw_line(img, 18, 16, 27, 12, ob.light)
    draw_vline(img, 4, 13, 24, ob.light)

    # 발광 균열
    for p0, p1, p2 in (
        ((7, 15), (8, 19), (7, 23)),
        ((13, 16), (14, 20), (15, 24)),
        ((22, 15), (21, 19), (22, 23)),
    ):
        draw_line(img, p0[0], p0[1], p1[0], p1[1], ae.light)
        draw_line(img, p1[0], p1[1], p2[0], p2[1], ae.base)
        set_px(img, p1[0], p1[1], ae.spec)

    set_px(img, 13, 9, ae.spec)
    set_px(img, 6, 8, ob.spec)
    set_px(img, 20, 10, vd.light)

    return _finish(img, ob.outline)


def _draw_crystal_wall() -> Image.Image:
    """벽정 성벽: 빙철 받침 위 날카로운 시안 수정 기둥 장벽."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    cr, ic, fr, gl = R["crystal"], R["ice"], R["frost_iron"], R["glass"]

    _add_glow(glow, 15.5, 16, cr.base, 10.2, 46)

    shards = [
        [(4, 24), (4, 13), (7, 9), (9, 13), (9, 25)],
        [(9, 25), (9, 10), (12, 6), (14, 11), (14, 26)],
        [(13, 26), (13, 9), (16, 4), (19, 9), (19, 26)],
        [(19, 26), (19, 11), (22, 7), (24, 12), (24, 25)],
        [(23, 24), (23, 13), (26, 9), (27, 13), (27, 23)],
    ]
    for i, pts in enumerate(shards):
        fill_polygon(img, pts, cr.base if i < 3 else ic.dark)
        lx, tx, ty = int(pts[1][0]), int(pts[2][0]), int(pts[2][1])
        draw_line(img, lx, int(pts[1][1]), tx, ty, cr.spec)
        draw_vline(img, lx, int(pts[1][1]), int(pts[0][1]) - 3, gl.spec if i < 3 else cr.light)
        draw_line(img, tx, ty + 1, tx, int(pts[0][1]) - 3, ic.light)

    draw_line(img, 4, 23, 18, 26, fr.base, thickness=2)
    draw_line(img, 18, 26, 27, 22, fr.dark, thickness=2)
    draw_line(img, 4, 22, 18, 25, fr.spec)

    _draw_sparkle(fx, 16, 6, (255, 255, 255, 255), cr.spec, span=1)
    set_px(fx, 11, 13, (255, 255, 255, 235))
    set_px(fx, 21, 14, cr.spec)

    return _finish(img, fr.outline, glow=glow, fx_over=fx)


def _draw_wood_door() -> Image.Image:
    """목재 문: 아치형 목재 프레임 + 세로 판자 + 철제 경첩 + 고리 손잡이."""
    img = new_canvas()
    wd, pd, w, st, ir, gd = R["wood"], R["planks_dark"], R["planks"], R["steel_dark"], R["iron"], R["gold"]

    fill_polygon(img, [(7, 27), (7, 9), (11, 4), (20, 4), (24, 9), (24, 27)], wd.dark)
    draw_line(img, 7, 9, 11, 4, wd.light)
    draw_hline(img, 11, 20, 4, wd.light)
    draw_vline(img, 7, 9, 27, wd.light)

    fill_polygon(img, [(9, 27), (9, 10), (12, 6), (19, 6), (22, 10), (22, 27)], w.base)
    draw_line(img, 9, 10, 12, 6, w.spec)
    draw_hline(img, 12, 19, 6, w.spec)
    for px in (12, 15, 18):
        draw_vline(img, px, 7 if px == 15 else 8, 26, pd.dark)
    draw_vline(img, 10, 10, 26, w.light)
    # 미세 나뭇결 포인트
    set_px(img, 13, 19, pd.dark)
    set_px(img, 17, 15, pd.dark)

    fill_rect(img, 13, 9, 18, 13, R["slate"].dark)
    draw_vline(img, 15, 9, 13, ir.base)
    draw_hline(img, 13, 18, 11, ir.base)
    set_px(img, 14, 10, R["glass"].light)

    for hy in (12, 22):
        fill_rect(img, 9, hy, 14, hy + 1, st.base)
        draw_hline(img, 9, 13, hy, ir.light)
        set_px(img, 13, hy, ir.spec)

    # 황동 고리 손잡이
    fill_circle(img, 19.5, 17.5, 1.5, gd.base)
    set_px(img, 19, 17, gd.spec)
    set_px(img, 20, 18, gd.dark)
    set_px(img, 19, 18, pd.outline)

    fill_rect(img, 6, 26, 25, 28, R["stone"].base)
    draw_hline(img, 6, 22, 26, R["stone"].light)

    return _finish(img, wd.outline)


def _draw_iron_door() -> Image.Image:
    """강철 문: 아치형 요새 금고문 + 짙은 건메탈 장갑 + 황동 잠금 휠."""
    img = new_canvas()
    st, ir, si, gd, ag = R["steel_dark"], R["iron"], R["silver"], R["gold"], R["ancient_gold"]

    # 챔퍼드 아치 강철 문틀 (캐비닛 느낌 탈피!)
    frame_pts = [(6, 27), (6, 8), (10, 4), (21, 4), (25, 8), (25, 27)]
    fill_polygon(img, frame_pts, st.dark)
    draw_line(img, 6, 8, 10, 4, si.spec)
    draw_hline(img, 10, 21, 4, si.spec)
    draw_vline(img, 6, 8, 27, ir.light)
    draw_vline(img, 25, 8, 27, st.outline)

    # 내부 짙은 강철 문짝
    door_pts = [(9, 26), (9, 9), (12, 6), (19, 6), (22, 9), (22, 26)]
    fill_polygon(img, door_pts, st.base)
    fill_polygon(img, [(9, 25), (9, 9), (12, 6), (15, 6), (15, 25)], lerp_rgba(st.base, ir.base, 0.52))
    draw_line(img, 9, 9, 12, 6, ir.light)
    draw_hline(img, 12, 19, 6, si.spec)
    draw_vline(img, 9, 9, 25, ir.light)

    # 두꺼운 단조 가로 철대 3줄
    for by in (12, 18, 23):
        fill_rect(img, 9, by, 22, by + 1, st.dark)
        draw_hline(img, 9, 21, by, ir.light)

    # 방탄 격자 창
    fill_rect(img, 12, 8, 19, 10, R["slate"].outline)
    draw_vline(img, 14, 8, 10, ir.light)
    draw_vline(img, 17, 8, 10, ir.light)
    set_px(img, 13, 9, R["crystal"].light)
    set_px(img, 16, 9, R["crystal"].base)

    # 중앙 황동 스포크 금고 휠
    fill_circle(img, 16.5, 16.0, 2.7, gd.base)
    fill_circle(img, 16.5, 16.0, 1.4, st.dark)
    set_px(img, 16, 13, gd.spec)
    set_px(img, 14, 16, gd.light)
    set_px(img, 19, 16, ag.dark)
    set_px(img, 16, 19, ag.dark)

    # 강철 리벳
    for rx, ry in ((7, 9), (24, 9), (7, 17), (24, 17), (7, 25), (24, 25), (10, 12), (21, 12), (10, 23), (21, 23)):
        set_px(img, rx, ry, si.spec)

    # 문지방
    fill_rect(img, 5, 26, 26, 28, st.base)
    draw_hline(img, 5, 23, 26, si.light)

    return _finish(img, ir.outline)


def _draw_wood_fence() -> Image.Image:
    """나무 울타리: 투명한 틈이 뚜렷한 수직 말뚝 2개 + 가로 레일 2줄."""
    img = new_canvas()
    wd, pd, pl, ir = R["wood"], R["planks_dark"], R["planks"], R["iron"]

    fill_rect(img, 3, 13, 28, 15, wd.base)
    draw_hline(img, 3, 28, 13, pl.light)
    draw_hline(img, 3, 28, 15, pd.dark)
    fill_rect(img, 3, 20, 28, 22, wd.base)
    draw_hline(img, 3, 28, 20, pl.light)
    draw_hline(img, 3, 28, 22, pd.dark)

    for px in (6, 21):
        fill_rect(img, px, 9, px + 4, 27, wd.base)
        draw_vline(img, px, 9, 26, pl.light)
        draw_vline(img, px + 4, 10, 27, pd.dark)
        fill_polygon(img, [(px, 9), (px + 2, 7), (px + 4, 9)], pl.spec)
        set_px(img, px + 2, 14, ir.light)
        set_px(img, px + 2, 21, ir.light)
        draw_hline(img, px, px + 4, 27, pd.outline)

    fill_rect(img, 14, 11, 16, 25, pd.base)
    draw_vline(img, 14, 11, 24, wd.light)

    return _finish(img, wd.outline)


def _draw_stone_fence() -> Image.Image:
    """석조 울타리: 양 기둥 + 석조 난간 상하부 + 조각된 동자석 3개."""
    img = new_canvas()
    st, sl = R["stone"], R["slate"]

    fill_rect(img, 4, 24, 27, 27, st.dark)
    draw_hline(img, 4, 25, 24, st.light)
    fill_rect(img, 4, 12, 27, 14, st.base)
    draw_hline(img, 4, 26, 12, st.spec)
    draw_hline(img, 4, 27, 14, st.dark)

    for bx in (11, 15, 19):
        fill_rect(img, bx, 15, bx + 1, 23, st.base)
        draw_vline(img, bx, 15, 23, st.light)
        set_px(img, bx - 1, 18, st.base)
        set_px(img, bx + 2, 18, st.dark)
        set_px(img, bx - 1, 19, st.light)
        set_px(img, bx + 2, 19, st.dark)

    for px in (4, 22):
        fill_rect(img, px, 10, px + 4, 26, st.base)
        draw_vline(img, px, 10, 26, st.light)
        draw_vline(img, px + 4, 11, 26, st.dark)
        fill_polygon(img, [(px - 1, 10), (px + 2, 7), (px + 5, 10)], st.light)
        draw_line(img, px - 1, 10, px + 2, 7, st.spec)
        draw_hline(img, px, px + 4, 11, sl.base)
        draw_hline(img, px, px + 4, 24, sl.base)

    return _finish(img, sl.outline)


def _draw_wood_stairs() -> Image.Image:
    """목재 계단: 등간격 3단 아이소메트릭 목재 계단."""
    img = new_canvas()
    pl, wd, pd = R["planks"], R["wood"], R["planks_dark"]

    side_pts = [(4, 22), (4, 27), (27, 27), (27, 10), (19, 10), (19, 16), (11, 16), (11, 22)]
    fill_polygon(img, side_pts, pd.dark)
    draw_line(img, 5, 26, 26, 12, wd.base, thickness=2)

    steps = [
        (4, 21, 12, 24),
        (11, 15, 19, 18),
        (18, 9, 27, 12),
    ]
    for i, (x0, y0, x1, y1) in enumerate(steps):
        fill_polygon(img, [(x0, y0), (x0 + 4, y0 - 2), (x1 + 1, y0 - 2), (x1 - 2, y0)], pl.spec if i == 2 else pl.light)
        draw_line(img, x0, y0, x0 + 4, y0 - 2, pl.spec)
        draw_line(img, x0 + 2, y0 - 1, x1 - 1, y0 - 1, pl.base)
        fill_rect(img, x0, y0, x1 - 2, y1 + 1, wd.base)
        draw_hline(img, x0, x1 - 2, y0, pl.spec)
        draw_hline(img, x0, x1 - 2, y1 + 1, pd.dark)

    fill_rect(img, 25, 10, 27, 27, pd.dark)
    draw_vline(img, 25, 10, 26, wd.base)
    draw_hline(img, 4, 27, 27, pd.outline)

    return _finish(img, wd.outline)


def _draw_stone_stairs() -> Image.Image:
    """석재 계단: 등간격 3단 조각 석재 계단 + 짙은 벽돌 줄눈."""
    img = new_canvas()
    st, sl = R["stone"], R["slate"]

    side_pts = [(4, 22), (4, 27), (27, 27), (27, 10), (19, 10), (19, 16), (11, 16), (11, 22)]
    fill_polygon(img, side_pts, sl.base)

    for by in (16, 21, 25):
        draw_hline(img, max(4, 26 - (by - 10) * 2), 27, by, sl.outline)
    for bx, y0, y1 in ((15, 21, 25), (21, 16, 21), (22, 22, 26)):
        draw_vline(img, bx, y0, y1, sl.outline)

    steps = [
        (4, 21, 12, 24),
        (11, 15, 19, 18),
        (18, 9, 27, 12),
    ]
    for i, (x0, y0, x1, y1) in enumerate(steps):
        fill_polygon(img, [(x0, y0), (x0 + 4, y0 - 2), (x1 + 1, y0 - 2), (x1 - 2, y0)], st.spec if i == 2 else st.light)
        draw_line(img, x0, y0, x1 - 2, y0, st.spec)
        fill_rect(img, x0, y0 + 1, x1 - 2, y1 + 1, st.base)
        draw_hline(img, x0, x1 - 2, y1 + 1, sl.dark)
        draw_vline(img, (x0 + x1) // 2 - 1, y0 + 1, y1, sl.outline)

    fill_rect(img, 25, 10, 27, 27, st.dark)
    draw_vline(img, 25, 10, 26, st.base)

    return _finish(img, sl.outline)


def _draw_farmland_plot() -> Image.Image:
    """농지: 아이소메트릭 경작 흙 고랑 + 목재 모서리 말뚝 + 균일 새싹."""
    img = new_canvas()
    dt, wd, gr = R["dirt"], R["wood"], R["grass"]

    _draw_iso_slab(img, 15.5, 18.5, 12.0, 6.2, 4, dt.base, dt.dark, dt.outline, dt.light)

    for row in range(4):
        ox = -6.0 + row * 3.8
        oy = -3.0 + row * 1.9
        x0, y0 = int(round(11.0 + ox)), int(round(18.5 + oy))
        x1, y1 = int(round(20.0 + ox)), int(round(14.0 + oy))
        draw_line(img, x0, y0, x1, y1, dt.outline, thickness=2)
        draw_line(img, x0, y0 - 1, x1, y1 - 1, dt.light)

    for sx, sy in ((4, 18), (15, 24), (27, 18), (15, 12)):
        draw_vline(img, sx, sy - 2, sy, wd.base)
        set_px(img, sx, sy - 2, wd.spec)

    sprouts = [(9, 18), (13, 21), (16, 15), (21, 18), (12, 14)]
    for sx, sy in sprouts:
        draw_vline(img, sx, sy - 3, sy, gr.base)
        set_px(img, sx - 1, sy - 3, gr.light)
        set_px(img, sx - 2, sy - 4, gr.spec)
        set_px(img, sx + 1, sy - 3, gr.light)
        set_px(img, sx + 2, sy - 4, gr.base)

    return _finish(img, dt.outline)


def _draw_rail_track() -> Image.Image:
    """철로: 나무 침목 5개 + 원근감 있는 두 줄의 반짝이는 강철 레일."""
    img = new_canvas()
    wd, pd, ir, st, si = R["wood"], R["planks_dark"], R["iron"], R["steel_dark"], R["silver"]

    ties = [
        (4, 24, 16, 26),
        (7, 20, 19, 22),
        (10, 16, 21, 18),
        (13, 12, 23, 14),
        (16, 9, 25, 10),
    ]
    for x0, y0, x1, y1 in ties:
        draw_line(img, x0, y0 + 1, x1, y1 + 1, pd.dark, thickness=2)
        draw_line(img, x0, y0, x1, y1, wd.base, thickness=2)
        draw_line(img, x0, y0, x1 - 1, y1 - 1, wd.light)

    draw_line(img, 7, 27, 19, 7, st.dark, thickness=2)
    draw_line(img, 6, 26, 18, 6, ir.base, thickness=2)
    draw_line(img, 6, 26, 18, 6, si.spec)
    draw_line(img, 14, 27, 24, 7, st.dark, thickness=2)
    draw_line(img, 13, 27, 23, 7, ir.base, thickness=2)
    draw_line(img, 13, 27, 23, 7, si.light)

    for tx, ty in ((8, 25), (14, 26), (11, 21), (17, 22), (14, 17), (19, 18), (16, 13), (21, 14)):
        set_px(img, tx, ty, si.spec)

    return _finish(img, st.outline)


# ---------------------------------------------------------------------------
# E. 기념비 · 제단 (5종)
# ---------------------------------------------------------------------------


def _draw_waypoint_obelisk() -> Image.Image:
    """웨이포인트 석상: 날카로운 첨탑 오벨리스크 + 시안 룬 코어 + 분리 발광."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    st, sl, cr, rn = R["stone"], R["slate"], R["crystal"], R["rune"]

    _add_glow(glow, 15.5, 11.0, cr.base, 8.0, 56)

    _draw_iso_slab(img, 15.5, 24.5, 9.5, 2.8, 3, st.light, st.base, st.dark, st.spec)
    _draw_iso_slab(img, 15.5, 22.0, 6.8, 2.0, 2, sl.light, sl.base, sl.dark, st.light)

    fill_polygon(img, [(11, 23), (12, 8), (15.5, 8), (15.5, 24)], st.light)
    fill_polygon(img, [(15.5, 8), (19, 8), (20, 23), (15.5, 24)], st.dark)
    fill_polygon(img, [(12, 8), (15.5, 3), (15.5, 8)], cr.spec)
    fill_polygon(img, [(15.5, 3), (19, 8), (15.5, 8)], cr.base)

    # 중앙 시안 룬 채널 + 짙은 베젤 홈으로 다이아몬드 강조
    draw_vline(img, 15, 8, 22, rn.light)
    draw_vline(img, 16, 8, 22, cr.dark)
    fill_diamond(img, 15.5, 14.0, 3.0, 4.0, sl.outline)
    fill_diamond(img, 15.5, 14.0, 2.1, 3.0, cr.light)
    set_px(img, 15, 13, (255, 255, 255, 255))
    draw_hline(img, 13, 14, 18, cr.base)
    draw_hline(img, 17, 18, 18, rn.base)

    _draw_sparkle(fx, 15, 3, (255, 255, 255, 255), cr.light, span=1)
    set_px(fx, 9, 13, cr.spec)
    set_px(fx, 22, 11, rn.light)

    return _finish(img, sl.outline, glow=glow, fx_over=fx)


def _draw_forest_pedestal() -> Image.Image:
    """숲의 제단: 이끼 낀 석조 제단 + 덩굴 + 선명한 에메랄드 성배."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    st, lv, gr, em = R["stone"], R["leaves"], R["grass"], R["emerald"]

    _add_glow(glow, 15.5, 9.5, em.base, 7.2, 58)

    _draw_iso_slab(img, 15.5, 24.5, 9.5, 2.8, 3, st.light, st.base, st.dark)
    fill_rect(img, 10, 17, 21, 24, st.base)
    fill_rect(img, 10, 17, 14, 24, st.light)
    fill_rect(img, 18, 17, 21, 24, st.dark)
    _draw_iso_slab(img, 15.5, 14.5, 8.8, 2.6, 2, st.spec, st.light, st.dark)

    draw_line(img, 8, 16, 12, 23, lv.base, thickness=2)
    draw_line(img, 12, 23, 19, 18, gr.base)
    draw_line(img, 21, 15, 23, 21, lv.dark, thickness=2)
    for lx, ly in ((9, 17), (13, 22), (17, 19), (22, 16), (8, 25), (22, 25)):
        set_px(img, lx, ly, gr.light)

    # 짙은 배경과 분리되는 공중 부양 에메랄드
    fill_diamond(img, 15.5, 8.5, 3.2, 4.0, em.base)
    fill_polygon(img, [(15.5, 4), (15.5, 12.5), (12.3, 8.5)], em.light)
    set_px(img, 14, 7, (255, 255, 255, 255))
    draw_line(img, 9, 13, 11, 11, gr.light)
    draw_line(img, 22, 13, 20, 11, lv.light)
    _draw_sparkle(fx, 15, 4, em.spec, gr.light, span=1)

    return _finish(img, lv.outline, glow=glow, fx_over=fx)


def _draw_mountain_pedestal() -> Image.Image:
    """산악 제단: 거친 점판암·눈·철제 클램프 + 떠 있는 빙철 산악 결정."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    sl, st, sn, ir, fi = R["slate"], R["stone"], R["snow"], R["iron"], R["frost_iron"]

    _add_glow(glow, 15.5, 9.0, fi.light, 7.0, 56)

    _draw_iso_slab(img, 15.5, 24.5, 9.8, 2.8, 3, st.light, sl.base, sl.dark)
    fill_rect(img, 9, 16, 22, 24, sl.base)
    fill_rect(img, 9, 16, 14, 24, st.base)
    fill_rect(img, 19, 16, 22, 24, sl.dark)
    draw_vline(img, 9, 16, 24, ir.light)
    draw_vline(img, 22, 16, 24, ir.dark)
    draw_hline(img, 9, 22, 20, ir.base)
    # 석재 암벽 균열
    draw_line(img, 13, 17, 15, 21, sl.outline)
    draw_line(img, 18, 21, 20, 24, sl.outline)
    _draw_iso_slab(img, 15.5, 14.5, 9.2, 2.7, 2, sn.base, st.light, sl.dark, sn.spec)

    # 공중 부양 산악 빙철 크리스탈 (상단 간격 확보)
    fill_polygon(img, [(15.5, 3), (19.5, 9.5), (15.5, 12.5), (11.5, 9.5)], fi.base)
    fill_polygon(img, [(15.5, 3), (15.5, 12.5), (11.5, 9.5)], fi.light)
    fill_polygon(img, [(15.5, 3), (15.5, 8.0), (12.8, 9.0)], sn.spec)
    fill_polygon(img, [(8, 14), (10, 9), (11.5, 14)], st.light)
    fill_polygon(img, [(23, 14), (21, 9), (19.5, 14)], st.dark)
    _draw_sparkle(fx, 15, 5, (255, 255, 255, 255), fi.light, span=1)

    return _finish(img, sl.outline, glow=glow, fx_over=fx)


def _draw_crystal_pedestal() -> Image.Image:
    """수정 제단: 자수정 핀이 솟은 제단 + 부양하는 대형 보라 수정 프리즘."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    sl, ae, am, cr = R["slate"], R["aether"], R["amethyst"], R["crystal"]

    _add_glow(glow, 15.5, 9.0, ae.light, 7.6, 62)

    _draw_iso_slab(img, 15.5, 24.5, 9.5, 2.8, 3, am.dark, sl.base, sl.dark, ae.base)
    # 깎인 기둥 리브
    fill_rect(img, 10, 17, 21, 24, sl.base)
    draw_vline(img, 10, 17, 24, am.light)
    draw_vline(img, 13, 17, 24, sl.light)
    draw_vline(img, 15, 17, 24, ae.light)
    draw_vline(img, 18, 17, 24, sl.dark)
    draw_vline(img, 21, 17, 24, am.dark)
    _draw_iso_slab(img, 15.5, 14.5, 9.0, 2.6, 2, ae.light, am.base, am.dark, ae.spec)

    # 높고 뾰족한 양옆 보조 수정 핀
    fill_polygon(img, [(7, 15), (8.5, 7), (10.5, 15)], am.light)
    draw_line(img, 7, 15, 8.5, 7, ae.spec)
    fill_polygon(img, [(24, 15), (22.5, 7), (20.5, 15)], am.dark)
    draw_line(img, 22.5, 7, 20.5, 15, ae.light)

    fill_polygon(img, [(15.5, 3), (20, 8.5), (15.5, 13), (11, 8.5)], ae.base)
    fill_polygon(img, [(15.5, 3), (15.5, 13), (11, 8.5)], ae.light)
    fill_polygon(img, [(15.5, 3), (15.5, 8.5), (11, 8.5)], cr.spec)
    _draw_sparkle(fx, 15, 6, (255, 255, 255, 255), ae.spec, span=1)
    set_px(fx, 22, 6, cr.spec)

    return _finish(img, ae.outline, glow=glow, fx_over=fx)


def _draw_rare_boss_trophy() -> Image.Image:
    """희귀 보스 트로피: 어두운 전시대 위 황금 날개 조각상 + 중앙 루비 보석."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    gd, ag, sl, ir, rb = R["gold"], R["ancient_gold"], R["slate"], R["iron"], R["ruby"]

    _add_glow(glow, 15.5, 11.5, gd.light, 8.2, 52)

    _draw_iso_slab(img, 15.5, 24.5, 8.5, 2.6, 3, sl.light, sl.base, sl.dark, ir.light)
    fill_rect(img, 10, 20, 21, 24, sl.dark)
    fill_rect(img, 12, 22, 19, 23, gd.base)
    draw_hline(img, 12, 18, 22, gd.spec)

    fill_rect(img, 14, 15, 17, 20, ag.base)
    draw_vline(img, 14, 15, 20, gd.spec)
    draw_vline(img, 17, 15, 20, ag.dark)

    fill_polygon(img, [(14, 15), (6, 12), (4, 6), (9, 8), (13, 12)], gd.light)
    fill_polygon(img, [(17, 15), (25, 12), (27, 6), (22, 8), (18, 12)], ag.base)
    draw_line(img, 4, 6, 12, 11, gd.spec)
    draw_line(img, 5, 9, 13, 13, ag.base)
    draw_line(img, 27, 6, 19, 11, gd.light)
    draw_line(img, 26, 9, 18, 13, ag.dark)

    fill_polygon(img, [(12, 12), (13, 6), (15.5, 8), (18, 6), (19, 12), (15.5, 16)], gd.base)
    draw_line(img, 13, 6, 12, 12, gd.spec)
    set_px(img, 13, 6, gd.spec)
    set_px(img, 18, 6, gd.light)
    fill_diamond(img, 15.5, 12.0, 1.8, 2.2, rb.base)
    set_px(img, 15, 11, rb.spec)

    _draw_sparkle(fx, 15, 4, gd.spec, gd.light, span=1)

    return _finish(img, ag.outline, glow=glow, fx_over=fx)


# ---------------------------------------------------------------------------
# F. 포탑 4종 (고유 실루엣 분리!)
# ---------------------------------------------------------------------------


def _draw_arrow_turret() -> Image.Image:
    """방어 포탑: 나무 삼각대 + 대칭 석궁 발리스타 + 시안 화살촉."""
    img = new_canvas()
    wd, pd, ir, st, cr = R["wood"], R["planks_dark"], R["iron"], R["steel_dark"], R["crystal"]

    # 삼각대 다리
    draw_line(img, 14, 18, 6, 27, wd.base, thickness=2)
    draw_line(img, 14, 18, 5, 27, wd.light)
    draw_line(img, 16, 18, 23, 27, pd.dark, thickness=2)
    draw_line(img, 15, 19, 15, 27, wd.dark, thickness=2)

    # 회전 철제 허브
    fill_rect(img, 12, 16, 18, 19, st.base)
    draw_hline(img, 12, 17, 16, ir.light)

    # 화살 축(좌하->우상)에 수직으로 대칭 뻗은 활대
    draw_line(img, 7, 8, 22, 19, wd.base, thickness=2)
    draw_line(img, 7, 7, 21, 18, wd.light)
    # 활시위 (양 끝 -> 후방 트리거 래치)
    draw_line(img, 7, 9, 9, 19, R["silk"].light)
    draw_line(img, 21, 19, 9, 19, R["silk"].base)

    # 레일 & 장전된 시안 팁 볼트
    draw_line(img, 9, 20, 22, 9, st.base, thickness=2)
    draw_line(img, 9, 19, 22, 8, ir.light)
    draw_line(img, 9, 19, 25, 7, R["planks"].spec)
    fill_polygon(img, [(22, 5), (27, 5), (25, 10)], cr.light)
    set_px(img, 26, 5, (255, 255, 255, 255))
    set_px(img, 8, 20, cr.base)
    set_px(img, 9, 21, cr.base)
    set_px(img, 7, 19, cr.light)

    return _finish(img, wd.outline)


def _draw_frost_turret() -> Image.Image:
    """빙결 포탑: 기계-마법 빙철 포대 + 3방향 얼음 수정 송곳 + 빛나는 서리 코어."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    sl, fi, ic, sn = R["slate"], R["frost_iron"], R["ice"], R["snow"]

    _add_glow(glow, 15.5, 11.0, ic.light, 7.6, 56)

    # 튼튼한 팔각 설산 기단
    _draw_iso_slab(img, 15.5, 23.5, 9.5, 2.8, 3, sn.base, sl.base, sl.dark, sn.spec)

    # 빙철 포탑 회전 몸체 + 측면 방열판
    fill_rect(img, 10, 17, 21, 23, sl.base)
    fill_rect(img, 10, 17, 14, 23, fi.base)
    draw_vline(img, 10, 17, 23, fi.light)
    draw_hline(img, 9, 22, 17, sn.spec)
    draw_hline(img, 9, 22, 21, sl.light)
    set_px(img, 15, 19, ic.spec)
    set_px(img, 16, 19, ic.light)

    # 3개의 날카로운 방사형 서리 송곳 (투명한 틈으로 실루엣 분리!)
    fill_polygon(img, [(13.5, 16), (15.5, 3), (17.5, 16)], ic.base)
    fill_polygon(img, [(13.5, 16), (15.5, 3), (15.5, 16)], ic.light)
    # 좌측 상향 송곳
    fill_polygon(img, [(10, 17), (4, 10), (11, 13)], ic.light)
    draw_line(img, 4, 10, 11, 13, sn.spec)
    # 우측 상향 송곳
    fill_polygon(img, [(21, 17), (27, 10), (20, 13)], ic.dark)
    draw_line(img, 27, 10, 20, 13, ic.light)

    # 중앙 부양 서리 구체
    fill_circle(img, 15.5, 11.5, 2.7, fi.light)
    set_px(img, 15, 11, (255, 255, 255, 255))
    set_px(img, 14, 10, sn.spec)
    _draw_sparkle(fx, 24, 6, sn.spec, ic.light, span=1)
    set_px(fx, 7, 7, ic.spec)

    return _finish(img, fi.outline, glow=glow, fx_over=fx)


def _draw_flame_turret() -> Image.Image:
    """화염 포탑: 강철 기단 + 구리/황동 압력 탱크 + 불 뿜는 포신."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    st, ir, cp, gd, fr = R["steel_dark"], R["iron"], R["copper"], R["gold"], R["fire"]

    _add_glow(glow, 25.0, 9.0, fr.base, 6.0, 58)

    _draw_iso_slab(img, 14.5, 23.5, 8.8, 2.6, 3, st.light, st.base, st.dark, ir.light)
    fill_rect(img, 11, 19, 18, 24, st.base)
    draw_vline(img, 11, 19, 24, ir.light)

    fill_circle(img, 11.5, 16.5, 5.0, cp.base)
    fill_circle(img, 10.5, 15.2, 3.0, cp.light)
    set_px(img, 9, 14, gd.spec)
    draw_vline(img, 13, 12, 20, gd.base)
    set_px(img, 13, 14, gd.spec)
    fill_rect(img, 8, 15, 10, 18, fr.base)
    set_px(img, 9, 16, fr.spec)

    fill_polygon(img, [(13, 12), (22, 8), (24, 12), (15, 16)], cp.dark)
    draw_line(img, 13, 12, 22, 8, gd.light, thickness=2)
    fill_polygon(img, [(20, 7), (23, 6), (25, 12), (22, 13)], st.base)
    draw_line(img, 20, 7, 23, 6, ir.light)

    _draw_flame(img, 25.0, 11, 3.1, 6.2, seed=4)
    set_px(fx, 27, 6, fr.spec)
    set_px(fx, 26, 4, fr.light)

    return _finish(img, cp.outline, glow=glow, fx_over=fx)


def _draw_crystal_turret() -> Image.Image:
    """벽정 포탑: 검은 점판 발톱 3개 사이 공중 부양하는 보라색 에너지 프리즘."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    sl, ir, ae, am, cr = R["slate"], R["iron"], R["aether"], R["amethyst"], R["crystal"]

    _add_glow(glow, 15.5, 10.5, ae.base, 8.2, 60)

    _draw_iso_slab(img, 15.5, 23.5, 8.8, 2.7, 3, sl.light, sl.base, sl.dark, ir.light)
    fill_ellipse(img, 15.5, 23.0, 4.5, 1.3, _a(ae.light, 205), blend=True)

    draw_line(img, 9, 23, 7, 15, sl.base, thickness=2)
    draw_line(img, 7, 15, 10, 12, ir.light)
    draw_line(img, 22, 23, 24, 15, sl.dark, thickness=2)
    draw_line(img, 24, 15, 21, 12, ir.base)
    draw_line(img, 15.5, 23, 15.5, 18, ir.light, thickness=2)
    set_px(img, 15, 19, cr.spec)

    # 외곽선 없는 깔끔한 에너지 공전 링
    for ang in range(0, 360, 18):
        rad = math.radians(ang)
        rx = 15.5 + math.cos(rad) * 7.8
        ry = 11.2 + math.sin(rad) * 2.2
        col = cr.spec if ang > 180 else ae.light
        blend_px(fx, int(round(rx)), int(round(ry)), _a(col, 225))

    fill_polygon(img, [(15.5, 3), (19.5, 10.5), (15.5, 17), (11.5, 10.5)], am.base)
    fill_polygon(img, [(15.5, 3), (15.5, 17), (11.5, 10.5)], ae.light)
    fill_polygon(img, [(15.5, 3), (15.5, 10.5), (11.5, 10.5)], cr.spec)
    draw_vline(img, 15, 5, 15, ae.spec)

    _draw_sparkle(fx, 23, 6, cr.spec, ae.light, span=1)

    return _finish(img, ae.outline, glow=glow, fx_over=fx)


# ---------------------------------------------------------------------------
# G. 함정 5종 (낮은 바닥형/메커니즘, 뚜렷한 위험 신호)
# ---------------------------------------------------------------------------


def _draw_spike_trap() -> Image.Image:
    """가시 함정: 철제 바닥 판자 + 뚜렷이 분리된 은빛 금속 가시 5개."""
    img = new_canvas()
    st, ir, si, bl = R["steel_dark"], R["iron"], R["silver"], R["bleed"]

    _draw_iso_slab(img, 15.5, 20.5, 11.8, 5.2, 3, st.base, st.dark, st.outline, ir.light)
    for rx, ry in ((7, 20), (15, 24), (24, 20), (15, 16)):
        set_px(img, rx, ry, ir.spec)

    # 좌/우/뒤/앞 가시 (어두운 우측 음영으로 서로 겹치지 않게 선명히 분리!)
    spikes = [
        (6.5, 20, 1.5, 6.0, False),
        (24.5, 20, 1.5, 6.0, False),
        (10.5, 21, 2.0, 8.5, False),
        (20.5, 21, 2.0, 8.5, False),
        (15.5, 22, 2.3, 12.5, True),
    ]
    for sx, sy, hw, h, center in spikes:
        fill_polygon(img, [(sx - hw, sy), (sx, sy - h), (sx + hw, sy)], st.outline)
        fill_polygon(img, [(sx - hw, sy), (sx, sy - h), (sx, sy)], ir.light)
        fill_polygon(img, [(sx, sy - h), (sx + hw, sy), (sx, sy)], st.base)
        draw_line(img, int(sx - hw), int(sy), int(sx), int(sy - h), si.spec)
        draw_hline(img, int(sx - hw), int(sx + hw), int(sy), st.outline)
        if center:
            set_px(img, int(sx), int(sy - h + 1), bl.base)
            set_px(img, int(sx), int(sy - h), bl.light)

    return _finish(img, ir.outline)


def _draw_slow_trap() -> Image.Image:
    """감속 함정: 베벨 석판 위 끈적한 에메랄드 슬라임 웅덩이 & 소용돌이."""
    img = new_canvas()
    st, sl, pm = R["stone"], R["slime"], R["poison"]

    fill_ellipse(img, 15.5, 21.8, 11.8, 5.8, st.dark)
    fill_ellipse(img, 15.5, 20.6, 11.4, 5.4, st.base)
    # 앞쪽 석판 테두리 하이라이트
    for x in range(5, 27):
        nx = (x - 15.5) / 11.4
        if abs(nx) < 0.96:
            yr = int(round(20.6 + math.sqrt(max(0.0, 1.0 - nx * nx)) * 5.2))
            if get_px(img, x, yr)[3] > 0:
                set_px(img, x, yr, st.light if x < 16 else st.dark)

    fill_ellipse(img, 15.5, 20.0, 9.4, 4.2, pm.base)
    fill_ellipse(img, 14.5, 19.4, 7.2, 3.0, sl.base)
    # 점액 소용돌이 음영 & 가장자리 흘러내림
    draw_line(img, 11, 20, 15, 22, pm.dark)
    draw_line(img, 15, 18, 19, 19, pm.dark)
    fill_ellipse(img, 6.5, 21.4, 2.0, 1.4, pm.base)
    fill_ellipse(img, 24.5, 21.6, 1.9, 1.2, pm.dark)
    fill_ellipse(img, 14.5, 24.2, 2.1, 1.2, pm.base)
    draw_line(img, 10, 19, 14, 18, sl.spec)
    draw_line(img, 18, 21, 21, 20, sl.light)

    for bx, by, r in ((11, 16.5, 2.0), (19, 17.5, 2.3), (15, 14.5, 1.5)):
        fill_circle(img, bx, by, r, sl.base)
        set_px(img, int(bx - 1), int(by - 1), sl.spec)
        set_px(img, int(bx + 1), int(by + 1), pm.dark)

    return _finish(img, pm.outline)


def _draw_poison_trap() -> Image.Image:
    """맹독 함정: 넓은 청동 노즐 바닥판 + 좌우로 퍼지는 독가스 & 기포."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    st, ir, bz, pm, sl = R["steel_dark"], R["iron"], R["bronze"], R["poison"], R["slime"]

    _add_glow(glow, 15.5, 12.5, pm.base, 8.2, 52)

    # 넓은 철/청동 분사 플레이트 + 4모서리 경고 볼트
    _draw_iso_slab(img, 15.5, 21.5, 11.8, 4.9, 3, st.light, st.base, st.dark, ir.light)
    fill_ellipse(img, 15.5, 20.8, 4.8, 2.2, bz.base)
    draw_line(img, 11, 20, 15, 19, bz.light)
    fill_ellipse(img, 15.5, 20.4, 2.6, 1.2, pm.dark)
    set_px(img, 15, 20, sl.spec)
    for rx, ry in ((7, 21), (24, 21), (15, 25), (15, 18)):
        set_px(img, rx, ry, bz.spec)

    # 비대칭으로 낮게 피어오르는 맹독 가스 구름 (나무 모양 탈피!)
    puffs = [
        (15.5, 18.0, 2.1, pm.base),
        (11.8, 15.5, 2.8, pm.base),
        (19.5, 14.8, 2.8, pm.dark),
        (8.8, 12.5, 2.2, sl.base),
        (15.2, 13.0, 3.0, sl.base),
        (22.2, 11.8, 2.2, pm.base),
        (12.2, 9.8, 2.0, sl.light),
    ]
    for px, py, r, col in puffs:
        fill_circle(img, px, py, r, col)
    set_px(img, 14, 12, sl.spec)
    set_px(img, 8, 11, sl.spec)
    set_px(img, 11, 9, sl.spec)
    set_px(img, 18, 14, pm.light)
    # 외곽선 없는 떠다니는 독 방울
    fill_circle(fx, 19, 7, 1.2, _a(sl.light, 220))
    set_px(fx, 19, 6, sl.spec)
    set_px(fx, 7, 8, sl.light)
    set_px(fx, 24, 8, pm.light)

    return _finish(img, pm.outline, glow=glow, fx_over=fx)


def _draw_flame_trap() -> Image.Image:
    """화염 함정: 밝은 강철 쇠창살 바닥판 + 치솟는 불기둥 3개."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    st, ir, si, fr = R["steel_dark"], R["iron"], R["silver"], R["fire"]

    _add_glow(glow, 15.5, 13.0, fr.base, 8.6, 56)

    _draw_iso_slab(img, 15.5, 21.5, 11.5, 5.0, 3, st.base, st.dark, st.outline, si.spec)
    for k in range(-2, 3):
        ox = k * 2.5
        draw_line(img, int(round(10.5 + ox)), int(round(20.0 + ox * 0.45)), int(round(19.0 + ox)), int(round(16.8 + ox * 0.45)), fr.dark)
        draw_line(img, int(round(11.5 + ox)), int(round(20.4 + ox * 0.45)), int(round(19.8 + ox)), int(round(17.2 + ox * 0.45)), fr.base)
    draw_line(img, 8, 20, 22, 23, si.light)
    draw_line(img, 12, 18, 24, 21, ir.light)

    _draw_flame(img, 10.5, 21, 2.8, 11.0, seed=6)
    _draw_flame(img, 20.5, 21, 2.8, 11.5, seed=7)
    _draw_flame(img, 15.5, 22, 3.8, 17.5, seed=8)
    set_px(fx, 13, 4, fr.spec)
    set_px(fx, 19, 6, fr.light)

    return _finish(img, fr.outline, glow=glow, fx_over=fx)


def _draw_bear_trap() -> Image.Image:
    """강철 덫: 굵고 선명한 톱니 강철 턱 + 압력판 십자 트리거 + 측면 판스프링."""
    img = new_canvas()
    st, ir, si, gd = R["steel_dark"], R["iron"], R["silver"], R["gold"]

    # 측면 튼튼한 판스프링 암
    fill_rect(img, 3, 18, 7, 21, ir.base)
    draw_hline(img, 3, 6, 18, si.spec)
    draw_hline(img, 3, 7, 21, st.dark)
    fill_rect(img, 24, 18, 28, 21, st.base)
    draw_hline(img, 24, 27, 18, ir.light)
    draw_hline(img, 24, 28, 21, st.outline)

    # 두꺼운 열린 타원 강철 턱 (바깥쪽 고리)
    fill_ellipse(img, 15.5, 19.0, 10.2, 5.8, st.base)
    fill_ellipse(img, 15.5, 18.6, 8.0, 4.1, st.outline)
    # 턱 안쪽 바닥 & 압력판 연결 크로스바
    draw_hline(img, 8, 23, 19, ir.base)
    fill_ellipse(img, 15.5, 18.8, 4.2, 2.2, ir.base)
    fill_ellipse(img, 15.5, 18.6, 3.0, 1.4, st.base)
    set_px(img, 15, 18, gd.spec)
    set_px(img, 16, 19, gd.base)

    # 굵고 날카로운 삼각형 톱니 (윗턱 4개, 아랫턱 4개)
    for tx, ty in ((9, 13), (13, 11), (18, 11), (22, 13)):
        fill_polygon(img, [(tx - 1, ty + 2), (tx, ty - 1), (tx + 1, ty + 2)], si.spec)
        set_px(img, tx + 1, ty + 1, ir.base)
    for tx, ty in ((9, 23), (13, 24), (18, 24), (22, 23)):
        fill_polygon(img, [(tx - 1, ty - 1), (tx, ty - 4), (tx + 1, ty - 1)], si.spec)
        set_px(img, tx + 1, ty - 2, ir.base)

    # 전면 밝은 강철 림 하이라이트
    for x in range(6, 26):
        nx = (x - 15.5) / 10.2
        if abs(nx) < 0.96:
            y_rim = int(round(19.0 + math.sqrt(max(0.0, 1.0 - nx * nx)) * 5.6))
            if get_px(img, x, y_rim)[3] > 0:
                set_px(img, x, y_rim, ir.light if x < 18 else st.light)

    # 쇠사슬 고리 스텁
    set_px(img, 24, 24, ir.light)
    set_px(img, 25, 25, st.base)
    set_px(img, 26, 26, si.spec)

    return _finish(img, ir.outline)


# ---------------------------------------------------------------------------
# H. 소환 아이템 3종 (정면 대칭 · 발광 의식 코어)
# ---------------------------------------------------------------------------


def _draw_forest_totem() -> Image.Image:
    """숲의 토템: 조각된 고목 토템 기둥 + 양쪽 잎사귀 날개 + 에메랄드 눈/핵."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    tw, wd, lv, gr, em = R["treant_wood"], R["wood"], R["leaves"], R["grass"], R["emerald"]

    _add_glow(glow, 15.5, 13.5, em.base, 8.0, 52)

    fill_polygon(img, [(11, 14), (4, 11), (5, 7), (10, 9), (12, 12)], lv.base)
    fill_polygon(img, [(20, 14), (27, 11), (26, 7), (21, 9), (19, 12)], lv.dark)
    draw_line(img, 5, 7, 11, 12, gr.light)
    draw_line(img, 26, 7, 20, 12, lv.light)
    set_px(img, 4, 8, gr.spec)

    # 짙은 나무 껍질 음영으로 눈/핵 대비 강화
    fill_rect(img, 11, 6, 20, 26, tw.dark)
    fill_rect(img, 11, 6, 14, 26, tw.base)
    draw_vline(img, 11, 6, 25, tw.light)
    fill_polygon(img, [(10, 6), (13, 3), (15.5, 5), (18, 3), (21, 6)], wd.base)
    set_px(img, 13, 3, wd.spec)
    set_px(img, 18, 3, wd.light)
    draw_line(img, 11, 25, 8, 28, tw.base, thickness=2)
    draw_line(img, 20, 25, 23, 28, tw.dark, thickness=2)

    fill_rect(img, 12, 10, 14, 12, em.light)
    set_px(img, 13, 10, (255, 255, 255, 255))
    fill_rect(img, 17, 10, 19, 12, em.light)
    set_px(img, 18, 10, em.spec)
    draw_hline(img, 13, 18, 15, em.base)
    set_px(img, 15, 14, em.spec)
    fill_diamond(img, 15.5, 20.5, 2.5, 3.0, em.base)
    set_px(img, 15, 19, em.spec)
    draw_hline(img, 10, 21, 17, gr.base)
    set_px(img, 10, 17, gr.spec)

    _draw_sparkle(fx, 15, 20, (255, 255, 255, 235), em.light, span=1)

    return _finish(img, tw.outline, glow=glow, fx_over=fx)


def _draw_mountain_core() -> Image.Image:
    """산악의 핵: 빙철 룬 균열로 갈라진 각진 부양 화강암 조각 + 궤도 파편."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    sl, st, fi, rn = R["slate"], R["stone"], R["frost_iron"], R["rune"]

    _add_glow(glow, 15.5, 15.5, fi.light, 9.2, 60)

    # 빛나는 중앙 핵
    fill_diamond(img, 15.5, 15.5, 4.2, 4.2, fi.base)
    fill_diamond(img, 15.5, 15.5, 2.4, 2.4, (255, 255, 255, 255))

    # 4개의 살짝 벌어진 거친 화강암 조각 (사이의 룬 빛줄기가 선명히 드러남!)
    # 좌상단 조각
    fill_polygon(img, [(10, 6), (14, 6), (14, 12), (11, 14), (7, 13), (7, 9)], st.light)
    draw_line(img, 7, 9, 10, 6, st.spec)
    draw_line(img, 11, 14, 14, 12, fi.spec)
    # 우상단 조각
    fill_polygon(img, [(17, 6), (21, 7), (24, 10), (23, 14), (18, 13), (17, 11)], st.base)
    draw_line(img, 17, 6, 21, 7, st.light)
    draw_line(img, 18, 13, 23, 14, rn.light)
    # 좌하단 조각
    fill_polygon(img, [(7, 16), (12, 16), (14, 19), (14, 24), (10, 23), (7, 20)], sl.base)
    draw_line(img, 12, 16, 14, 19, fi.light)
    # 우하단 조각
    fill_polygon(img, [(18, 17), (24, 16), (24, 20), (20, 24), (17, 24), (17, 20)], sl.dark)
    draw_line(img, 18, 17, 24, 16, rn.base)

    # 외곽 부양 암석 파편 3개
    fill_rect(img, 4, 8, 5, 10, st.light)
    fill_rect(img, 26, 20, 27, 22, sl.base)
    set_px(img, 26, 20, fi.light)
    fill_rect(img, 15, 3, 16, 4, st.spec)

    _draw_sparkle(fx, 15, 15, (255, 255, 255, 255), fi.light, span=1)

    return _finish(img, sl.outline, glow=glow, fx_over=fx)


def _draw_crystal_sigil() -> Image.Image:
    """수정 인장: 대칭 기하학 마법 고리 + 육망성 인장 + 중앙 백보라 수정."""
    img = new_canvas()
    glow = new_canvas()
    fx = new_canvas()
    ae, am, cr, si = R["aether"], R["amethyst"], R["crystal"], R["silver"]

    _add_glow(glow, 15.5, 15.5, ae.light, 10.6, 56)

    cx, cy = 15.5, 15.5
    for y in range(4, 28):
        for x in range(4, 28):
            d = math.hypot(x - cx, y - cy)
            if 9.2 <= d <= 11.2:
                set_px(img, x, y, ae.light if (x + y < 31) else am.dark)
            elif 8.5 <= d < 9.2:
                set_px(img, x, y, ae.spec if x < 16 and y < 16 else am.base)

    for tri, col in (
        ([(15.5, 6), (23, 20), (8, 20)], cr.light),
        ([(15.5, 25), (23, 11), (8, 11)], ae.light),
    ):
        for i in range(3):
            p0, p1 = tri[i], tri[(i + 1) % 3]
            draw_line(img, int(round(p0[0])), int(round(p0[1])), int(round(p1[0])), int(round(p1[1])), col)

    for kx, ky in ((15.5, 4.5), (15.5, 26.5), (4.5, 15.5), (26.5, 15.5)):
        fill_diamond(img, kx, ky, 1.5, 1.5, si.spec)

    fill_diamond(img, 15.5, 15.5, 4.0, 4.0, am.base)
    fill_diamond(img, 15.5, 15.5, 2.7, 2.7, cr.light)
    set_px(fx, 15, 15, (255, 255, 255, 255))
    set_px(fx, 16, 15, (255, 255, 255, 255))
    set_px(fx, 15, 16, cr.spec)

    return _finish(img, ae.outline, glow=glow, fx_over=fx)


# ---------------------------------------------------------------------------
# I. 보스 트로피 3종 (문장 방패 명패 + 고유 보스 모티프 + 황금 명판)
# ---------------------------------------------------------------------------


def _draw_plaque_base(img: Image.Image, trim: MaterialRamp, face: MaterialRamp) -> None:
    outer = [(6, 5), (25, 5), (26, 16), (15.5, 27), (5, 16)]
    inner = [(8, 7), (23, 7), (24, 15), (15.5, 24), (7, 15)]
    fill_polygon(img, outer, trim.base)
    draw_line(img, 6, 5, 25, 5, trim.spec)
    draw_line(img, 6, 5, 5, 16, trim.light)
    draw_line(img, 25, 5, 26, 16, trim.dark)
    draw_line(img, 26, 16, 15, 27, trim.dark)
    fill_polygon(img, inner, face.dark)
    fill_polygon(img, [(8, 7), (15.5, 7), (15.5, 24), (7, 15)], face.base)


def _draw_plaque_nameplate(img: Image.Image) -> None:
    gd, ag = R["gold"], R["ancient_gold"]
    fill_rect(img, 10, 21, 21, 23, gd.base)
    draw_hline(img, 10, 20, 21, gd.spec)
    draw_hline(img, 10, 21, 23, ag.dark)
    set_px(img, 11, 22, ag.outline)
    set_px(img, 20, 22, ag.outline)


def _draw_forest_trophy() -> Image.Image:
    """숲 수호자 증표: 오크 방패 명패 + 가지진 사슴 뿔 + 수호자 가면."""
    img = new_canvas()
    wd, tw, em, bn, lv = R["wood"], R["treant_wood"], R["emerald"], R["bone"], R["leaves"]
    _draw_plaque_base(img, wd, lv)

    # 가지진 웅장한 사슴 뿔
    draw_line(img, 12, 11, 6, 5, bn.light, thickness=2)
    draw_line(img, 8, 7, 8, 3, bn.spec)
    draw_line(img, 6, 7, 4, 6, bn.light)
    draw_line(img, 19, 11, 25, 5, bn.base, thickness=2)
    draw_line(img, 23, 7, 23, 3, bn.light)
    draw_line(img, 25, 7, 27, 6, bn.base)

    # 조각된 숲 수호자 가면 (짙은 테두리로 선명한 얼굴 표현)
    fill_polygon(img, [(11, 10), (20, 10), (20, 16), (15.5, 20), (11, 16)], tw.outline)
    fill_polygon(img, [(12, 11), (19, 11), (19, 15), (15.5, 19), (12, 15)], em.base)
    fill_polygon(img, [(12, 11), (15.5, 11), (15.5, 19), (12, 15)], em.light)
    set_px(img, 13, 14, (255, 255, 255, 255))
    set_px(img, 14, 14, em.spec)
    set_px(img, 17, 14, em.spec)
    set_px(img, 18, 14, (255, 255, 255, 255))
    set_px(img, 15, 17, tw.outline)
    set_px(img, 16, 17, tw.outline)
    _draw_plaque_nameplate(img)
    return _finish(img, wd.outline)


def _draw_mountain_trophy() -> Image.Image:
    """산악 군주 증표: 강철 리벳 방패 명패 + 뿔 달린 석재 골렘 왕관."""
    img = new_canvas()
    ir, st, sl, fi = R["iron"], R["stone"], R["slate"], R["frost_iron"]
    _draw_plaque_base(img, ir, sl)

    for rx, ry in ((7, 6), (24, 6), (7, 15), (24, 15)):
        set_px(img, rx, ry, ir.spec)

    # 바깥으로 쭉 뻗은 웅장한 골렘 뿔
    fill_polygon(img, [(10, 12), (5, 7), (8, 4), (12, 9)], st.light)
    draw_line(img, 5, 7, 8, 4, st.spec)
    fill_polygon(img, [(21, 12), (26, 7), (23, 4), (19, 9)], st.dark)
    draw_line(img, 26, 7, 23, 4, st.light)

    fill_polygon(img, [(11, 9), (20, 9), (21, 16), (15.5, 20), (10, 16)], st.base)
    fill_polygon(img, [(11, 9), (15.5, 9), (15.5, 20), (10, 16)], st.light)
    draw_hline(img, 12, 14, 13, fi.spec)
    draw_hline(img, 17, 19, 13, fi.light)
    set_px(img, 15, 10, fi.spec)
    _draw_plaque_nameplate(img)
    return _finish(img, sl.outline)


def _draw_crystal_trophy() -> Image.Image:
    """수정 군주 증표: 보라·황금 방패 명패 + 분리된 5개 수정 왕관 + 아메티스트 코어."""
    img = new_canvas()
    gd, am, ae, cr = R["gold"], R["amethyst"], R["aether"], R["crystal"]
    _draw_plaque_base(img, gd, am)

    # 각기 선명히 분리된 수정 왕관 스파이크 5개
    spikes = [
        [(10, 14), (6, 7), (11, 12)],
        [(12, 12), (10, 4), (14, 11)],
        [(14, 12), (15.5, 3), (17, 12)],
        [(17, 11), (21, 4), (19, 12)],
        [(20, 12), (25, 7), (21, 14)],
    ]
    for i, pts in enumerate(spikes):
        fill_polygon(img, pts, cr.light if i == 2 else (ae.light if i < 2 else cr.base))
        set_px(img, int(pts[1][0]), int(pts[1][1]), (255, 255, 255, 255))

    # 짙은 베젤로 분리된 중앙 아메티스트 코어
    fill_diamond(img, 15.5, 15.5, 4.3, 4.3, ae.outline)
    fill_diamond(img, 15.5, 15.5, 3.4, 3.4, ae.spec)
    fill_diamond(img, 15.5, 15.5, 2.0, 2.0, cr.light)
    set_px(img, 15, 15, (255, 255, 255, 255))
    _draw_plaque_nameplate(img)
    return _finish(img, ae.outline)


# ---------------------------------------------------------------------------
# J. 탈것 2종 (광산 수레, 나룻배)
# ---------------------------------------------------------------------------


def _draw_minecart() -> Image.Image:
    """광산 수레: 짙은 강철 리벳 차체 + 솟은 석탄/황금 원석 + 둥근 바퀴."""
    img = new_canvas()
    st, ir, si, co, gd = R["steel_dark"], R["iron"], R["silver"], R["coal"], R["gold"]

    # 수레 위쪽으로 솟아 보이는 석탄/금광석
    fill_polygon(img, [(4, 12), (10, 9), (27, 9), (22, 12)], st.outline)
    fill_ellipse(img, 13.0, 9.0, 3.6, 2.0, co.base)
    set_px(img, 11, 8, co.spec)
    fill_polygon(img, [(16, 10), (19, 6), (22, 10)], gd.base)
    set_px(img, 18, 7, gd.spec)
    set_px(img, 19, 8, gd.light)

    # 사다리꼴 강철 몸체 (리벳 대비를 위해 짙은 중명도 강철 + 밝은 림!)
    fill_polygon(img, [(4, 12), (22, 12), (20, 21), (6, 21)], st.base)
    fill_polygon(img, [(22, 12), (27, 9), (25, 18), (20, 21)], st.dark)
    fill_polygon(img, [(4, 12), (11, 12), (10, 21), (6, 21)], lerp_rgba(st.base, ir.base, 0.45))

    draw_hline(img, 4, 22, 12, si.spec)
    draw_line(img, 22, 12, 27, 9, ir.light)
    draw_line(img, 4, 12, 6, 21, ir.light)
    for rx in (8, 13, 18):
        draw_line(img, rx, 13, rx + (0 if rx == 13 else (-1 if rx < 13 else 1)), 20, st.outline)
        set_px(img, rx, 14, si.spec)
        set_px(img, rx, 19, ir.light)

    draw_line(img, 6, 22, 25, 19, ir.base, thickness=2)
    for wx, wy in ((9.5, 24.0), (19.5, 23.0)):
        fill_circle(img, wx, wy, 3.0, st.dark)
        fill_circle(img, wx, wy, 2.2, ir.base)
        set_px(img, int(wx), int(wy), si.spec)
        set_px(img, int(wx - 1), int(wy - 1), si.light)

    return _finish(img, ir.outline)


def _draw_rowboat() -> Image.Image:
    """나룻배: 3/4 아이소메트릭 곡선 목재 선체 + 의자 2개 + 노 + 분리 수면 물결."""
    img = new_canvas()
    fx = new_canvas()
    wd, pd, pl, wt = R["wood"], R["planks_dark"], R["planks"], R["water"]

    # 외곽선 없는 깔끔한 수면 물결 (선체 하단)
    draw_hline(fx, 5, 12, 26, _a(wt.light, 190))
    draw_hline(fx, 18, 25, 26, _a(wt.light, 170))
    set_px(fx, 7, 27, _a(wt.spec, 165))
    set_px(fx, 21, 25, _a(wt.spec, 165))

    # 먼 쪽 뱃전 림
    draw_line(img, 4, 14, 11, 10, wd.light, thickness=2)
    draw_line(img, 11, 10, 21, 9, pl.spec, thickness=2)
    draw_line(img, 21, 9, 27, 13, wd.base, thickness=2)

    # 내부 깊은 선체 그림자
    fill_polygon(img, [(5, 14), (11, 11), (21, 10), (26, 13), (22, 18), (10, 19)], pd.outline)

    # 가로 좌석 벤치 2개
    draw_line(img, 10, 12, 12, 18, pl.light, thickness=2)
    draw_line(img, 17, 11, 19, 17, pl.base, thickness=2)

    # 가까운 쪽 볼록한 곡선 외판
    fill_polygon(img, [(4, 14), (10, 19), (22, 18), (27, 13), (25, 21), (19, 24), (10, 24), (5, 20)], wd.base)
    draw_line(img, 4, 14, 10, 19, pl.spec, thickness=2)
    draw_line(img, 10, 19, 22, 18, pl.light, thickness=2)
    draw_line(img, 22, 18, 27, 13, wd.light)
    draw_line(img, 6, 19, 24, 19, pd.dark)
    draw_line(img, 8, 22, 22, 21, pd.dark)
    fill_polygon(img, [(10, 22), (22, 21), (25, 20), (19, 24), (10, 24)], wd.dark)

    # 사선 목재 노
    draw_line(img, 13, 13, 25, 25, pl.base, thickness=2)
    draw_line(img, 13, 12, 23, 22, pl.spec)
    fill_polygon(img, [(22, 21), (27, 24), (25, 27), (20, 24)], wd.light)
    draw_line(img, 22, 21, 27, 24, pl.spec)

    return _finish(img, wd.outline, fx_over=fx)


# ---------------------------------------------------------------------------
# 레지스트리 및 배치 진입점 (48종 1:1 매핑)
# ---------------------------------------------------------------------------


RENDERERS: dict[str, Callable[[], Image.Image]] = {
    # 제작대 7종 (`craft_cat:*` 공용)
    "workbench": _draw_workbench,
    "furnace": _draw_furnace,
    "cooking_pot": _draw_cooking_pot,
    "alchemy_bench": _draw_alchemy_bench,
    "smithy_anvil": _draw_smithy_anvil,
    "loom_tannery": _draw_loom_tannery,
    "rune_altar": _draw_rune_altar,
    # 조명 / 화염 4종
    "campfire": _draw_campfire,
    "torch": _draw_torch,
    "lantern_post": _draw_lantern_post,
    "crystal_lantern": _draw_crystal_lantern,
    # 보관함 2종
    "chest": _draw_chest,
    "large_chest": _draw_large_chest,
    # 건축 13종
    "wood_wall": _draw_wood_wall,
    "stone_wall": _draw_stone_wall,
    "iron_wall": _draw_iron_wall,
    "obsidian_wall": _draw_obsidian_wall,
    "crystal_wall": _draw_crystal_wall,
    "wood_door": _draw_wood_door,
    "iron_door": _draw_iron_door,
    "wood_fence": _draw_wood_fence,
    "stone_fence": _draw_stone_fence,
    "wood_stairs": _draw_wood_stairs,
    "stone_stairs": _draw_stone_stairs,
    "farmland_plot": _draw_farmland_plot,
    "rail_track": _draw_rail_track,
    # 기념비 / 제단 5종
    "waypoint_obelisk": _draw_waypoint_obelisk,
    "forest_pedestal": _draw_forest_pedestal,
    "mountain_pedestal": _draw_mountain_pedestal,
    "crystal_pedestal": _draw_crystal_pedestal,
    "rare_boss_trophy": _draw_rare_boss_trophy,
    # 포탑 4종
    "arrow_turret": _draw_arrow_turret,
    "frost_turret": _draw_frost_turret,
    "flame_turret": _draw_flame_turret,
    "crystal_turret": _draw_crystal_turret,
    # 함정 5종
    "spike_trap": _draw_spike_trap,
    "slow_trap": _draw_slow_trap,
    "poison_trap": _draw_poison_trap,
    "flame_trap": _draw_flame_trap,
    "bear_trap": _draw_bear_trap,
    # 소환 아이템 3종
    "forest_totem": _draw_forest_totem,
    "mountain_core": _draw_mountain_core,
    "crystal_sigil": _draw_crystal_sigil,
    # 보스 트로피 3종
    "forest_trophy": _draw_forest_trophy,
    "mountain_trophy": _draw_mountain_trophy,
    "crystal_trophy": _draw_crystal_trophy,
    # 탈것 2종
    "minecart": _draw_minecart,
    "rowboat": _draw_rowboat,
}


def render_batch() -> dict[str, Image.Image]:
    """`world_items` 배치의 48종 `32x32 RGBA` 아이콘 딕셔너리를 결정적 순서로 반환한다."""
    expected = manifest.get_batch_ids("world_items")
    out: dict[str, Image.Image] = {}
    for icon_id in expected:
        _, raw_id = icon_id.split(":", 1)
        fn = RENDERERS.get(raw_id)
        if fn is None:
            raise KeyError(f"Missing renderer for world_items icon: {icon_id!r}")
        img = fn()
        if img.mode != "RGBA" or img.size != (TILE_SIZE, TILE_SIZE):
            raise ValueError(f"Invalid canvas for {icon_id!r}: mode={img.mode} size={img.size}")
        out[icon_id] = img
    extra = set(RENDERERS.keys()) - {iid.split(":", 1)[1] for iid in expected}
    if extra:
        raise ValueError(f"Unexpected extra renderers in world_items: {sorted(extra)!r}")
    return out
