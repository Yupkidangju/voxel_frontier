"""Voxel Frontier Batch 3 (`consumables`) 32×32 도트 픽셀아트 생성 모듈.

구성 (총 111종, `manifest.get_batch_ids("consumables")`):
- 음식 / 작물 / 어종: 55종
- 물약 / 영약 / 강장제 / 기름 / 연고 / 붕대 / 두루마리: 32종
- 기타 소비 (스킬 비전서 9, 보스 미끼 5, 특수 화살 6, 폭탄/구슬 4): 24종

규칙:
- 순수 Python + Pillow 전용 (`numpy` / `importlib` / 동적 실행 / 엔진 의존성 금지).
- 전역 좌상단 `(-1, -1)` 광원, 순수 검정 대신 재질 톤 1px 외곽선, `2..29` 안전 여백.
- 저휘도 아이템(`night_catfish`, `smoked_catfish`, `void_elixir`, `tome_shadow_step`,
  `lure_void_architect`, `smoke_bomb` 등)은 밝은 림 하이라이트로 `#182132` 위 가독성 확보.
"""

from __future__ import annotations

import math
from typing import Callable

from PIL import Image

from . import manifest, palette
from .palette import MaterialRamp, RAMPS, RGBA


# ---------------------------------------------------------------------------
# 음식/물약/소모품 전용 확장 5단계 컬러 램프 (palette.make_ramp 사용)
# ---------------------------------------------------------------------------

_EXTRA_RAMPS: dict[str, MaterialRamp] = {
    # 작물 / 채소 / 과일
    "carrot": palette.make_ramp("#4A1E0C", "#C2410C", "#F97316", "#FB923C", "#FED7AA"),
    "potato": palette.make_ramp("#3E2C18", "#8B693C", "#C8A464", "#E2C58A", "#F6E7BE"),
    "pumpkin": palette.make_ramp("#441C08", "#B4440A", "#EA580C", "#FB923C", "#FDBA74"),
    "frostberry": palette.make_ramp("#183E58", "#0284C7", "#38BDF8", "#7DD3FC", "#E0F2FE"),
    "berry_jam": palette.make_ramp("#3C0A1C", "#881337", "#BE123C", "#E11D48", "#FDA4AF"),
    "cake_pink": palette.make_ramp("#4A1A36", "#BE185D", "#F472B6", "#FBCFE8", "#FFF1F2"),
    "cream": palette.make_ramp("#4A4034", "#C8BFA8", "#EFE8D6", "#FAF6EB", "#FFFFFF"),
    "butter": palette.make_ramp("#4E3C12", "#CA8A04", "#FACC15", "#FEF08A", "#FEFCE8"),
    "honey": palette.make_ramp("#48280A", "#B45309", "#F59E0B", "#FBBF24", "#FEF08A"),
    "lettuce": palette.make_ramp("#14341C", "#16A34A", "#4ADE80", "#86EFAC", "#DCFCE7"),
    "lemon": palette.make_ramp("#4A3E10", "#CA8A04", "#FACC15", "#FEF08A", "#FFFFFF"),
    # 어종 전용
    "fish_blue": palette.make_ramp("#14304C", "#0369A1", "#38BDF8", "#7DD3FC", "#E0F2FE"),
    "trout": palette.make_ramp("#1C3454", "#2563EB", "#60A5FA", "#93C5FD", "#E0F2FE"),
    "carp_olive": palette.make_ramp("#223212", "#4D7C0F", "#84CC16", "#A3E635", "#ECFCCB"),
    "salmon": palette.make_ramp("#4A1E28", "#BE3A4E", "#FB7185", "#FDA4AF", "#FFE4E6"),
    "frost_cod": palette.make_ramp("#1C3A52", "#3B82B8", "#7DD3FC", "#BAE6FD", "#F0F9FF"),
    "catfish": palette.make_ramp("#364156", "#334155", "#52627A", "#8697B0", "#CBD5E1"),
    "catfish_smoked": palette.make_ramp("#3C3034", "#4A3A36", "#6B5650", "#9E8478", "#DFC5B4"),
    "koi_white": palette.make_ramp("#3A2E5E", "#94A3B8", "#E2E8F0", "#F8FAFC", "#FFFFFF"),
    # 그릇 / 접시 / 쟁반
    "plate_white": palette.make_ramp("#344056", "#8B9CB4", "#CBD5E1", "#E2E8F0", "#FFFFFF"),
    "plate_blue": palette.make_ramp("#1E3254", "#3B6496", "#6898CC", "#A6CCF0", "#E8F4FF"),
    "terracotta": palette.make_ramp("#3C1C14", "#7C3824", "#B85C3C", "#D68262", "#F0B69C"),
    "bowl_dark": palette.make_ramp("#2C3448", "#3E4A62", "#5C6B84", "#8898B2", "#C4D0E2"),
    "sorbet_mint": palette.make_ramp("#123C40", "#0D9488", "#2DD4BF", "#99F6E4", "#F0FDFA"),
    # 스튜 / 수프 국물
    "stew_brown": palette.make_ramp("#34180C", "#6E3114", "#A44C1E", "#C87236", "#E8A664"),
    "chowder": palette.make_ramp("#324454", "#A6BCCB", "#DBE8F0", "#F0F7FC", "#FFFFFF"),
    "risotto": palette.make_ramp("#2C2A58", "#4F4698", "#818CF8", "#B4BCFC", "#E8EAFF"),
    "mushroom_purple": palette.make_ramp("#28204C", "#4C408A", "#7C74C8", "#ABA8E8", "#E0E0FF"),
    "tea_violet": palette.make_ramp("#2E1C4C", "#6D34B0", "#A78BFA", "#D0C2FC", "#F5F3FF"),
    # 물약 액체 보충
    "emerald_liq": palette.make_ramp("#0C3626", "#047857", "#10B981", "#34D399", "#A7F3D0"),
    "ruby_liq": palette.make_ramp("#420C1E", "#9F1239", "#E11D48", "#FB7185", "#FFE4E6"),
    "crimson_liq": palette.make_ramp("#3E0A12", "#881337", "#BE123C", "#F43F5E", "#FDA4AF"),
    "indigo_liq": palette.make_ramp("#1E1E54", "#3730A3", "#6366F1", "#818CF8", "#E0E7FF"),
    "teal_oil": palette.make_ramp("#103A46", "#0E7490", "#06B6D4", "#67E8F9", "#CFFAFE"),
    "rose_salve": palette.make_ramp("#461828", "#BE185D", "#F472B6", "#FBCFE8", "#FFF1F2"),
    "lime_liq": palette.make_ramp("#1E3810", "#3F6212", "#65A30D", "#A3E635", "#ECFCCB"),
    "sunleaf": palette.make_ramp("#3A300E", "#8A6D14", "#CA8A04", "#FACC15", "#FEF08A"),
    "char_dark": palette.make_ramp("#2A1E1C", "#40261E", "#5A3426", "#7A4832", "#A46A4A"),
    # 책 / 화살 / 폭탄 보조
    "cork": palette.make_ramp("#3A2414", "#764C28", "#B27844", "#D49E66", "#ECC692"),
    "rope": palette.make_ramp("#3C2C18", "#7E5E34", "#B89054", "#D8B67A", "#F0DCA8"),
    "smoke_puff": palette.make_ramp("#3A4658", "#64748B", "#94A3B8", "#CBD5E1", "#F1F5F9"),
    "feather_red": palette.make_ramp("#441214", "#991B1B", "#DC2626", "#F97316", "#FDE68A"),
    "feather_lime": palette.make_ramp("#163618", "#15803D", "#4ADE80", "#86EFAC", "#ECFCCB"),
    "frost_leaf": palette.make_ramp("#143430", "#1E6658", "#2E9A84", "#5CC8B0", "#A6EAE0"),
    "jerky": palette.make_ramp("#30140E", "#5A2416", "#8A3820", "#B45632", "#DE885C"),
    "iron_charcoal": palette.make_ramp("#2A2230", "#383040", "#524A5E", "#7C748A", "#B8B0C6"),
    "seared_gold": palette.make_ramp("#46240B", "#9A4E14", "#D9822B", "#F2B654", "#FDE68A"),
    "cedar_plank": palette.make_ramp("#3A1F12", "#6E381E", "#9C522E", "#C47448", "#E4A074"),
    "mana_sapphire": palette.make_ramp("#102A5C", "#1D4ED8", "#38BDF8", "#7DD3FC", "#E0F2FE"),
    "moon_indigo": palette.make_ramp("#22184A", "#382472", "#5D3FAA", "#9278E2", "#DDD6FE"),
    "glacier_broth": palette.make_ramp("#142C52", "#16468C", "#2570C8", "#50A4F0", "#BAE6FD"),
}


def _ramp(name: str) -> MaterialRamp:
    r = _EXTRA_RAMPS.get(name)
    if r is not None:
        return r
    return RAMPS[name]


# ---------------------------------------------------------------------------
# 공통 소형 픽셀 헬퍼 (김, 반짝임, 림 강조, 외곽선 조합)
# ---------------------------------------------------------------------------


def _draw_steam(img: Image.Image, anchors: tuple[tuple[int, int], ...], *, tint: RGBA = (232, 240, 250, 175)) -> None:
    """요리 위로 피어오르는 부드러운 2~3픽셀 곡선 김(steam) 표현."""
    soft = (tint[0], tint[1], tint[2], max(90, tint[3] - 60))
    for i, (ax, ay) in enumerate(anchors):
        flip = -1 if (i & 1) else 1
        pts = (
            (ax, ay),
            (ax + flip, ay - 1),
            (ax + flip, ay - 2),
            (ax, ay - 3),
            (ax - flip, ay - 4),
            (ax, ay - 5),
        )
        for j, (px, py) in enumerate(pts):
            if 3 <= px <= 28 and 3 <= py <= 28:
                col = tint if j in (1, 2, 3) else soft
                palette.blend_px(img, px, py, col)


def _draw_sparkle(img: Image.Image, cx: int, cy: int, color: RGBA = (255, 252, 210, 240), *, cross: bool = True) -> None:
    palette.blend_px(img, cx, cy, (255, 255, 255, 245))
    if cross:
        soft = (color[0], color[1], color[2], 185)
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            if 2 <= cx + dx <= 29 and 2 <= cy + dy <= 29:
                palette.blend_px(img, cx + dx, cy + dy, soft)


def _brighten_top_rim(img: Image.Image, rim_rgba: RGBA, *, only_top: bool = True) -> None:
    """저휘도 실루엣 상단/좌상단 경계 안쪽 픽셀에 선명한 림 하이라이트를 준다."""
    px = img.load()
    w, h = img.size
    marks: list[tuple[int, int]] = []
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            if px[x, y][3] < 200:
                continue
            top_empty = px[x, y - 1][3] < 32
            left_empty = px[x - 1, y][3] < 32
            if (only_top and top_empty) or (not only_top and (top_empty or left_empty)):
                marks.append((x, y))
    for x, y in marks:
        px[x, y] = rim_rgba


def _draw_plate_base(
    img: Image.Image,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    plate_ramp: MaterialRamp,
    *,
    gold_rim: bool = False,
) -> None:
    """음식을 올릴 납작한 3/4 시점 접시/플래터."""
    palette.fill_ellipse(img, cx, cy + 1.0, rx, ry, plate_ramp.dark)
    palette.fill_ellipse(img, cx, cy, rx, ry, plate_ramp.base)
    if gold_rim:
        g = RAMPS["gold"]
        for deg in range(0, 360, 8):
            rad = math.radians(deg)
            ex = int(round(cx + rx * math.cos(rad)))
            ey = int(round(cy + ry * math.sin(rad)))
            if 2 <= ex <= 29 and 2 <= ey <= 29:
                col = g.light if math.sin(rad) < 0 else g.dark
                palette.set_px(img, ex, ey, col)
    palette.fill_ellipse(img, cx, cy - 0.3, rx - 1.8, max(1.0, ry - 1.3), plate_ramp.light)
    palette.fill_ellipse(img, cx - 1.0, cy - 0.5, max(1.0, rx - 3.6), max(1.0, ry - 2.3), plate_ramp.spec)


def _draw_bowl_body(
    img: Image.Image,
    cx: float,
    top_y: int,
    rx: float,
    height: int,
    bowl_ramp: MaterialRamp,
    *,
    rim_accent: MaterialRamp | None = None,
) -> None:
    """스튜/수프/샐러드용 3/4 시점 오목한 사발 외형."""
    bot_y = top_y + height
    # 굽(foot)
    palette.fill_ellipse(img, cx, bot_y, rx * 0.48, 1.5, bowl_ramp.dark)
    # 볼록한 측면
    for y in range(top_y, bot_y):
        t = (y - top_y) / max(1, height)
        row_r = rx * math.sqrt(max(0.18, 1.0 - (t ** 1.85) * 0.72))
        for x in range(int(cx - row_r - 1), int(cx + row_r + 2)):
            dx = x - cx
            if abs(dx) > row_r:
                continue
            nx = dx / max(0.5, row_r)
            if nx < -0.52 and t < 0.65:
                col = bowl_ramp.light
            elif nx < -0.15 and t < 0.45:
                col = bowl_ramp.spec if nx < -0.35 and t < 0.25 else bowl_ramp.light
            elif nx > 0.38 or t > 0.78:
                col = bowl_ramp.dark
            else:
                col = bowl_ramp.base
            palette.set_px(img, x, y, col)
    # 테두리(lip)
    lip_r = rim_accent if rim_accent is not None else bowl_ramp
    palette.fill_ellipse(img, cx, top_y, rx, 3.6, lip_r.dark)
    palette.fill_ellipse(img, cx, top_y - 0.3, rx, 3.2, lip_r.light)
    palette.fill_ellipse(img, cx - 0.5, top_y - 0.5, rx - 1.2, 2.5, bowl_ramp.dark)


def _draw_bowl_soup(
    img: Image.Image,
    cx: float,
    top_y: int,
    rx: float,
    soup_ramp: MaterialRamp,
    *,
    chunks: tuple[tuple[int, int, RGBA], ...] = (),
    swirl: bool = False,
) -> None:
    palette.fill_ellipse(img, cx, top_y, rx - 1.5, 2.7, soup_ramp.dark)
    palette.fill_ellipse(img, cx - 0.3, top_y - 0.3, rx - 1.9, 2.2, soup_ramp.base)
    palette.fill_ellipse(img, cx - 2.2, top_y - 0.7, rx * 0.42, 1.1, soup_ramp.light)
    if swirl:
        palette.draw_line(img, int(cx - 4), top_y, int(cx + 1), top_y - 1, _ramp("cream").light)
        palette.draw_line(img, int(cx + 1), top_y - 1, int(cx + 4), top_y + 1, _ramp("cream").base)
        palette.set_px(img, int(cx - 2), top_y + 1, _ramp("cream").spec)
    for ox, oy, col in chunks:
        palette.fill_rect(img, int(cx + ox), int(top_y + oy), int(cx + ox + 1), int(top_y + oy + 1), col)


def _draw_soup_icon(
    bowl_ramp: MaterialRamp,
    soup_ramp: MaterialRamp,
    *,
    rim_accent: MaterialRamp | None = None,
    chunks: tuple[tuple[int, int, RGBA], ...] = (),
    swirl: bool = False,
    spoon: bool = False,
    steam: bool = True,
    sparkle: tuple[int, int, RGBA] | None = None,
    pile: bool = False,
    butter_pat: bool = False,
    cracker: bool = False,
    fish_tail: bool = False,
) -> Image.Image:
    img = palette.new_canvas()
    if spoon:
        sr = RAMPS["wood"]
        palette.draw_line(img, 20, 12, 26, 5, sr.base, thickness=2)
        palette.draw_line(img, 20, 11, 25, 5, sr.light)
        palette.set_px(img, 26, 5, sr.spec)
    _draw_bowl_body(img, 15.5, 14, 10.5, 11, bowl_ramp, rim_accent=rim_accent)
    _draw_bowl_soup(img, 15.5, 14, 10.5, soup_ramp, chunks=chunks, swirl=swirl)
    if pile:
        # 샐러드/매시 등 수북히 올라온 볼륨
        palette.fill_ellipse(img, 15.5, 11.5, 8.0, 4.0, soup_ramp.base)
        palette.fill_ellipse(img, 13.5, 10.0, 4.5, 2.5, soup_ramp.light)
        for ox, oy, col in chunks:
            palette.fill_rect(img, 15 + ox, 12 + oy, 16 + ox, 13 + oy, col)
    if butter_pat:
        bt = _ramp("butter")
        palette.fill_rect(img, 13, 12, 16, 14, bt.base)
        palette.draw_hline(img, 13, 15, 12, bt.spec)
        palette.set_px(img, 16, 14, bt.dark)
    if cracker:
        # 그릇 좌상단 테두리에 얹힌 노릇한 오이스터 크래커/토스트 조각
        br = RAMPS["bread"]
        palette.fill_polygon(img, ((4, 13), (8, 9), (12, 11), (10, 16), (6, 16)), br.base)
        palette.draw_line(img, 5, 13, 8, 9, br.spec)
        palette.draw_line(img, 8, 9, 12, 11, br.light)
        palette.set_px(img, 8, 12, br.dark)
        palette.set_px(img, 9, 14, br.dark)
    if fish_tail:
        # 짙은 국물 위로 솟아오른 은빛 생선 꼬리지느러미 & 살코기
        sv = RAMPS["silver"]
        palette.fill_polygon(img, ((10, 13), (8, 7), (12, 10), (15, 6), (14, 13)), sv.base)
        palette.draw_line(img, 8, 8, 11, 12, sv.spec)
        palette.draw_line(img, 14, 7, 13, 12, sv.light)
        palette.set_px(img, 12, 11, RAMPS["ice"].spec)
    if steam:
        if fish_tail:
            _draw_steam(img, ((18, 9), (22, 10)))
        else:
            _draw_steam(img, ((11, 10), (16, 8), (21, 10)))
    if sparkle is not None:
        _draw_sparkle(img, sparkle[0], sparkle[1], sparkle[2])
    return palette.apply_outline(img, bowl_ramp.outline)


# ---------------------------------------------------------------------------
# A1. 원재료 작물 / 산딸기 / 생고기 / 비상식량 (10종)
# ---------------------------------------------------------------------------


def _carrot(*, roasted: bool = False) -> Image.Image:
    img = palette.new_canvas()
    cr = _ramp("carrot")
    gr = _ramp("char_dark") if roasted else RAMPS["grass"]
    # 대각선 몸통 (좌하 끝 6,25 -> 우상 21,10)
    steps = 15
    for i in range(steps + 1):
        t = i / steps
        cx = 7.0 + t * 13.5
        cy = 24.5 - t * 13.0
        rad = 0.8 + t * 3.7
        palette.fill_circle(img, cx, cy, rad, cr.base)
        palette.fill_circle(img, cx - rad * 0.35, cy - rad * 0.35, rad * 0.55, cr.light)
        if i > 10:
            palette.fill_circle(img, cx + rad * 0.3, cy + rad * 0.3, rad * 0.45, cr.dark)
    palette.set_px(img, 18, 9, cr.spec)
    palette.set_px(img, 16, 11, cr.spec)
    palette.set_px(img, 14, 14, cr.spec)
    # 당근 줄무늬 / 그릴 마크
    line_col = _ramp("char_dark").dark if roasted else cr.dark
    for x0, y0, x1, y1 in ((15, 11, 19, 14), (12, 14, 15, 17), (10, 18, 12, 20)):
        palette.draw_line(img, x0, y0, x1, y1, line_col)
    if roasted:
        palette.draw_line(img, 17, 10, 21, 13, _ramp("char_dark").outline)
        palette.draw_line(img, 13, 13, 17, 16, _ramp("char_dark").outline)
    # 잎사귀 관 (2..29 여백 안쪽)
    for tx, ty in ((24, 5), (26, 8), (22, 5), (27, 11)):
        palette.draw_line(img, 20, 10, tx, ty, gr.dark, thickness=2)
        palette.draw_line(img, 20, 10, tx, ty, gr.light)
    palette.set_px(img, 24, 5, gr.spec)
    palette.set_px(img, 22, 5, gr.spec)
    if roasted:
        _draw_steam(img, ((10, 13), (15, 9)))
    return palette.apply_outline(img, cr.outline)


def _potato(*, baked: bool = False) -> Image.Image:
    img = palette.new_canvas()
    pr = _ramp("potato")
    palette.fill_ellipse(img, 15.5, 17.5, 9.5, 6.8, pr.dark)
    palette.fill_ellipse(img, 14.8, 16.5, 8.8, 6.0, pr.base)
    palette.fill_ellipse(img, 12.8, 14.2, 5.2, 3.0, pr.light)
    palette.fill_ellipse(img, 11.5, 13.0, 2.5, 1.4, pr.spec)
    # 싹/눈 자국
    for ex, ey in ((18, 19), (12, 19), (21, 15), (15, 21)):
        palette.set_px(img, ex, ey, pr.dark)
        palette.set_px(img, ex - 1, ey, pr.outline if not baked else pr.dark)
    if baked:
        # 갈라진 속살 + 버터 + 파슬리 + 김
        cream = _ramp("cream")
        palette.fill_ellipse(img, 15.5, 13.5, 6.5, 3.2, cream.base)
        palette.fill_ellipse(img, 15.0, 13.0, 5.0, 2.2, cream.spec)
        # 버터 조각
        bt = _ramp("butter")
        palette.fill_rect(img, 14, 11, 17, 13, bt.base)
        palette.fill_rect(img, 14, 11, 16, 12, bt.spec)
        palette.draw_line(img, 13, 14, 15, 15, bt.light)
        # 차이브
        for gx, gy in ((12, 13), (19, 13), (16, 14), (11, 14)):
            palette.set_px(img, gx, gy, RAMPS["grass"].base)
        _draw_steam(img, ((11, 10), (16, 8), (20, 10)))
    return palette.apply_outline(img, pr.outline)


def _pumpkin(*, roasted: bool = False) -> Image.Image:
    img = palette.new_canvas()
    pk = _ramp("pumpkin")
    if roasted:
        # 구운 호박 웨지(초승달 조각)
        palette.fill_polygon(
            img,
            ((5, 20), (10, 25), (18, 25), (25, 20), (27, 13), (21, 17), (15, 19), (9, 17)),
            pk.dark,
        )
        palette.fill_polygon(
            img,
            ((6, 18), (11, 22), (18, 22), (24, 18), (26, 12), (20, 16), (14, 17), (9, 15)),
            pk.base,
        )
        palette.fill_polygon(
            img,
            ((7, 15), (12, 18), (19, 18), (25, 12), (22, 10), (15, 14), (10, 12)),
            pk.light,
        )
        palette.draw_line(img, 8, 14, 15, 16, pk.spec)
        palette.draw_line(img, 15, 16, 23, 12, pk.spec)
        # 그릴 탄 자국
        ch = _ramp("char_dark")
        for x0, y0, x1, y1 in ((10, 15, 12, 20), (15, 16, 16, 21), (20, 14, 21, 19)):
            palette.draw_line(img, x0, y0, x1, y1, ch.dark)
        palette.draw_line(img, 7, 21, 12, 25, RAMPS["grass"].dark)
        palette.draw_line(img, 18, 25, 24, 21, RAMPS["grass"].dark)
        _draw_steam(img, ((11, 11), (16, 9), (22, 9)))
        return palette.apply_outline(img, pk.outline)
    # 통 호박 3갈래 리브
    gr = RAMPS["grass"]
    palette.draw_line(img, 15, 9, 17, 5, gr.base, thickness=2)
    palette.draw_line(img, 17, 5, 20, 5, gr.light)
    palette.set_px(img, 14, 6, gr.light)
    palette.draw_line(img, 19, 8, 22, 7, gr.light)
    palette.fill_ellipse(img, 10.5, 18.0, 5.8, 7.2, pk.dark)
    palette.fill_ellipse(img, 20.5, 18.0, 5.8, 7.2, pk.dark)
    palette.fill_ellipse(img, 10.0, 17.5, 5.2, 6.8, pk.base)
    palette.fill_ellipse(img, 21.0, 17.5, 5.2, 6.8, pk.base)
    palette.fill_ellipse(img, 15.5, 18.2, 5.5, 7.5, pk.base)
    palette.fill_ellipse(img, 14.5, 17.2, 4.3, 6.2, pk.light)
    palette.fill_ellipse(img, 8.8, 15.6, 2.2, 3.6, pk.light)
    palette.fill_ellipse(img, 13.8, 14.0, 1.5, 2.4, pk.spec)
    palette.draw_vline(img, 11, 12, 24, pk.dark)
    palette.draw_vline(img, 20, 12, 24, pk.dark)
    palette.draw_vline(img, 15, 11, 12, gr.dark)
    return palette.apply_outline(img, pk.outline)


def _berry_cluster(ramp: MaterialRamp, leaf_ramp: MaterialRamp, *, frost: bool = False, cooked: bool = False) -> Image.Image:
    img = palette.new_canvas()
    if cooked:
        # 꼬치에 꿰인 캐러멜 구운 열매
        sk = RAMPS["wood"]
        palette.draw_line(img, 5, 26, 26, 5, sk.base, thickness=2)
        palette.draw_line(img, 5, 25, 25, 5, sk.light)
        for bx, by in ((11, 20), (16, 15), (21, 10)):
            palette.fill_circle(img, bx, by, 3.8, ramp.dark)
            palette.fill_circle(img, bx - 0.4, by - 0.4, 3.2, ramp.base)
            palette.fill_circle(img, bx - 1.2, by - 1.2, 1.6, ramp.light)
            palette.set_px(img, bx - 1, by - 1, (255, 240, 220, 255))
            palette.set_px(img, bx + 2, by + 1, _ramp("char_dark").dark)
        _draw_steam(img, ((10, 13), (15, 8)))
        return palette.apply_outline(img, ramp.outline)

    # 잎 2장
    palette.fill_polygon(img, ((15, 9), (8, 5), (7, 10), (13, 12)), leaf_ramp.base)
    palette.fill_polygon(img, ((16, 9), (23, 5), (24, 10), (18, 12)), leaf_ramp.base)
    palette.draw_line(img, 9, 6, 13, 10, leaf_ramp.light)
    palette.draw_line(img, 18, 10, 22, 6, leaf_ramp.light)
    palette.draw_vline(img, 16, 5, 10, RAMPS["wood"].dark)
    # 열매 3알
    for bx, by, br in ((11, 19, 4.5), (20, 19, 4.5), (15.5, 14.5, 4.5)):
        palette.fill_circle(img, bx, by, br, ramp.dark)
        palette.fill_circle(img, bx - 0.4, by - 0.5, br - 0.6, ramp.base)
        palette.fill_circle(img, bx - 1.4, by - 1.5, 1.8, ramp.light)
        palette.set_px(img, int(bx - 2), int(by - 2), ramp.spec)
    if frost:
        _draw_sparkle(img, 24, 11, RAMPS["ice"].spec)
        _draw_sparkle(img, 7, 13, RAMPS["ice"].light)
    return palette.apply_outline(img, ramp.outline)


def _crystal_herb() -> Image.Image:
    img = palette.new_canvas()
    cr = RAMPS["crystal"]
    am = RAMPS["amethyst"]
    hr = RAMPS["herb"]
    # 줄기
    palette.draw_line(img, 15, 27, 16, 11, hr.dark, thickness=2)
    palette.draw_line(img, 15, 26, 15, 12, hr.base)
    # 잎사귀(하단 자연 잎 + 상단 수정 꽃잎)
    palette.fill_polygon(img, ((15, 22), (8, 17), (10, 23)), hr.base)
    palette.draw_line(img, 9, 18, 14, 21, hr.light)
    palette.fill_polygon(img, ((16, 22), (23, 17), (21, 23)), hr.base)
    palette.draw_line(img, 22, 18, 17, 21, hr.light)
    # 수정 잎 3갈래
    palette.fill_polygon(img, ((15, 16), (6, 11), (10, 16)), cr.base)
    palette.draw_line(img, 7, 12, 14, 15, cr.spec)
    palette.fill_polygon(img, ((17, 16), (26, 11), (22, 16)), am.base)
    palette.draw_line(img, 24, 12, 18, 15, am.light)
    # 중앙 빛나는 꽃봉오리 다이아몬드
    palette.fill_diamond(img, 16, 9, 4.5, 5.5, am.base)
    palette.fill_diamond(img, 15, 8, 3.0, 3.8, am.light)
    palette.fill_diamond(img, 15, 7, 1.5, 2.0, cr.spec)
    _draw_sparkle(img, 22, 6, cr.spec)
    return palette.apply_outline(img, am.outline)


def _meat_chop(*, cooked: bool = False) -> Image.Image:
    img = palette.new_canvas()
    mr = RAMPS["cooked_meat"] if cooked else RAMPS["meat"]
    br = RAMPS["bone"]
    # 뼈
    palette.draw_line(img, 7, 23, 14, 16, br.base, thickness=3)
    palette.fill_circle(img, 6, 22, 2.0, br.light)
    palette.fill_circle(img, 8, 25, 2.0, br.base)
    palette.set_px(img, 5, 21, br.spec)
    # 고기 덩어리
    palette.fill_ellipse(img, 18.0, 13.5, 8.2, 6.8, mr.dark)
    palette.fill_ellipse(img, 17.5, 13.0, 7.6, 6.2, mr.base)
    palette.fill_ellipse(img, 16.0, 11.2, 5.0, 3.6, mr.light)
    if cooked:
        # 바삭한 그릴 자국 + 광택
        ch = _ramp("char_dark")
        for x0, y0, x1, y1 in ((13, 10, 18, 16), (17, 9, 22, 15), (21, 10, 24, 13)):
            palette.draw_line(img, x0, y0, x1, y1, ch.dark)
        palette.set_px(img, 14, 10, mr.spec)
        palette.set_px(img, 15, 9, mr.spec)
        _draw_steam(img, ((14, 8), (20, 8)))
    else:
        # 지방 테두리와 마블링
        palette.fill_ellipse(img, 19.2, 14.0, 2.0, 1.4, br.light)
        palette.draw_line(img, 13, 12, 16, 10, mr.spec)
        palette.draw_line(img, 14, 15, 18, 13, br.spec)
    return palette.apply_outline(img, mr.outline)


def _ration() -> Image.Image:
    img = palette.new_canvas()
    pr = RAMPS["parchment"]
    lr = RAMPS["leather"]
    gd = RAMPS["gold"]
    # 포장된 육면체 보급 꾸러미
    palette.fill_polygon(img, ((6, 11), (16, 7), (26, 12), (26, 22), (16, 26), (6, 21)), pr.base)
    palette.fill_polygon(img, ((6, 11), (16, 7), (26, 12), (16, 16)), pr.light)
    palette.fill_polygon(img, ((16, 16), (26, 12), (26, 22), (16, 26)), pr.dark)
    palette.draw_line(img, 7, 11, 16, 7, pr.spec)
    # 가죽 묶음 끈 + 버클
    palette.draw_line(img, 11, 9, 21, 14, lr.base, thickness=2)
    palette.draw_line(img, 21, 14, 21, 24, lr.dark, thickness=2)
    palette.draw_line(img, 21, 9, 11, 14, lr.base, thickness=2)
    palette.draw_line(img, 11, 14, 11, 24, lr.base, thickness=2)
    palette.fill_rect(img, 14, 12, 18, 15, gd.base)
    palette.set_px(img, 15, 13, gd.spec)
    return palette.apply_outline(img, lr.outline)


def _trail_mix() -> Image.Image:
    img = palette.new_canvas()
    lr = RAMPS["leather"]
    rp = _ramp("rope")
    # 열린 주머니 몸체
    palette.fill_ellipse(img, 15.5, 20.0, 8.8, 7.2, lr.dark)
    palette.fill_ellipse(img, 15.0, 19.3, 8.2, 6.5, lr.base)
    palette.fill_ellipse(img, 12.2, 17.5, 3.6, 3.6, lr.light)
    # 주머니 입구 프릴
    palette.fill_ellipse(img, 15.5, 11.8, 6.8, 3.6, lr.dark)
    palette.fill_ellipse(img, 15.5, 11.2, 6.0, 2.8, lr.outline)
    # 넘쳐 보이는 견과/베리/씨앗
    palette.fill_circle(img, 12, 11, 2.0, RAMPS["bread"].light)
    palette.fill_circle(img, 15, 9, 2.2, RAMPS["berry"].base)
    palette.set_px(img, 14, 8, RAMPS["berry"].spec)
    palette.fill_circle(img, 19, 11, 2.0, _ramp("honey").light)
    palette.fill_circle(img, 16, 12, 1.8, RAMPS["bread"].base)
    palette.set_px(img, 11, 10, RAMPS["bread"].spec)
    # 끈 매듭
    palette.draw_hline(img, 10, 21, 14, rp.base)
    palette.draw_hline(img, 10, 20, 13, rp.light)
    palette.draw_line(img, 18, 14, 21, 17, rp.light)
    return palette.apply_outline(img, lr.outline)


def _sunleaf_jerky() -> Image.Image:
    img = palette.new_canvas()
    jr = _ramp("jerky")
    sl = _ramp("sunleaf")
    # 부채꼴 건조 육포 3장 (짙은 마호가니 + 들쑥날쑥 찢어진 끝)
    for angle_dx, y_off, shade in ((-5, 1, jr.dark), (0, 0, jr.base), (5, 2, jr.base)):
        pts = (
            (13 + angle_dx - 2, 24 + y_off),
            (16 + angle_dx - 2, 12 + y_off),
            (18 + angle_dx - 3, 7 + y_off),
            (18 + angle_dx + 1, 6 + y_off),
            (19 + angle_dx + 1, 13 + y_off),
            (15 + angle_dx + 2, 24 + y_off),
        )
        palette.fill_polygon(img, pts, shade)
        palette.draw_line(img, 16 + angle_dx - 2, 9 + y_off, 14 + angle_dx - 1, 21 + y_off, jr.light)
        palette.draw_line(img, 17 + angle_dx, 8 + y_off, 16 + angle_dx, 18 + y_off, jr.outline)
    # 황금 태양잎 허브 가루 점박이
    for sx, sy in ((11, 13), (15, 10), (17, 16), (20, 12), (21, 18), (13, 18), (16, 13)):
        palette.set_px(img, sx, sy, sl.light)
        palette.set_px(img, sx + 1, sy, sl.spec if sy < 15 else sl.base)
    # 묶음 노끈
    rp = _ramp("rope")
    palette.draw_hline(img, 10, 21, 20, rp.base)
    palette.draw_hline(img, 10, 20, 19, rp.light)
    return palette.apply_outline(img, jr.outline)


# ---------------------------------------------------------------------------
# A2. 원물 어종 9종 (모두 고유한 체형·지느러미·색감!)
# ---------------------------------------------------------------------------


def _draw_fish_base(
    ramp: MaterialRamp,
    *,
    belly_rgba: RGBA | None = None,
    fin_ramp: MaterialRamp | None = None,
    rx: float = 8.2,
    ry: float = 4.6,
    tail_spread: int = 5,
    hook_jaw: bool = False,
    spots: tuple[tuple[int, int, RGBA], ...] = (),
    whiskers: bool = False,
    rim_top: RGBA | None = None,
    scales: bool = False,
    eye_col: RGBA = (255, 250, 220, 255),
    cooked_grill: bool = False,
) -> Image.Image:
    """대각선(좌상 머리 → 우하 꼬리) 방향 기본 물고기 캔버스. 세부 해부학을 매개변수로 차별화."""
    img = palette.new_canvas()
    fr = fin_ramp if fin_ramp is not None else ramp
    belly = belly_rgba if belly_rgba is not None else ramp.light
    # 꼬리 지느러미 (우하)
    palette.fill_polygon(
        img,
        ((20, 19), (27, 17 - tail_spread + 3), (24, 22), (27, 26), (19, 22)),
        fr.base,
    )
    palette.draw_line(img, 20, 19, 26, 17 - tail_spread + 4, fr.light)
    palette.draw_line(img, 21, 21, 26, 25, fr.dark)
    # 등지느러미 (우상)
    palette.fill_polygon(img, ((11, 10), (16, 6), (20, 12), (17, 14)), fr.base)
    palette.draw_line(img, 12, 10, 16, 7, fr.light)
    # 배지느러미 (좌하)
    palette.fill_polygon(img, ((13, 21), (10, 25), (16, 23)), fr.dark)
    # 몸통(회전 타원)
    cx, cy = 14.0, 15.8
    ca = math.cos(math.radians(-32))
    sa = math.sin(math.radians(-32))
    for y in range(4, 28):
        for x in range(4, 28):
            dx = x - cx
            dy = y - cy
            lx = dx * ca - dy * sa
            ly = dx * sa + dy * ca
            if (lx / rx) ** 2 + (ly / ry) ** 2 <= 1.0:
                if ly > ry * 0.25:
                    col = belly
                elif ly < -ry * 0.45:
                    col = ramp.dark if not rim_top else ramp.base
                elif lx < -rx * 0.25 and ly < 0.5:
                    col = ramp.light
                else:
                    col = ramp.base
                palette.set_px(img, x, y, col)
    # 반짝 비늘
    if scales:
        for sx, sy in ((13, 14), (16, 15), (15, 18), (18, 17), (19, 19)):
            palette.set_px(img, sx, sy, ramp.spec)
            palette.set_px(img, sx + 1, sy + 1, ramp.dark)
    # 점무늬
    for sx, sy, col in spots:
        palette.fill_rect(img, sx, sy, sx + 1, sy, col)
    # 갈고리 턱 (연어!)
    if hook_jaw:
        palette.draw_line(img, 7, 13, 5, 11, ramp.light)
        palette.set_px(img, 5, 12, ramp.spec)
    # 아가미 호
    palette.draw_line(img, 10, 12, 12, 17, ramp.dark)
    palette.draw_line(img, 11, 12, 13, 16, ramp.light)
    # 수염 (메기!)
    if whiskers:
        wc = rim_top if rim_top is not None else ramp.spec
        palette.draw_line(img, 7, 12, 3, 9, wc)
        palette.draw_line(img, 6, 13, 3, 14, wc)
        palette.draw_line(img, 7, 15, 4, 19, ramp.light)
    # 눈
    palette.set_px(img, 8, 11, eye_col)
    palette.set_px(img, 9, 11, ramp.outline)
    palette.set_px(img, 8, 12, ramp.outline)
    # 그릴 자국
    if cooked_grill:
        ch = _ramp("char_dark")
        for x0, y0, x1, y1 in ((12, 11, 16, 17), (15, 12, 19, 18), (18, 14, 21, 19)):
            palette.draw_line(img, x0, y0, x1, y1, ch.dark)
    if rim_top is not None:
        _brighten_top_rim(img, rim_top, only_top=True)
    return palette.apply_outline(img, ramp.outline)


def _crystal_eel(*, skewer: bool = False) -> Image.Image:
    img = palette.new_canvas()
    cr = RAMPS["crystal"]
    am = RAMPS["amethyst"]
    if skewer:
        # 장어 꼬치구이: 대나무 꼬치에 꿴 윤기나는 3토막
        sk = RAMPS["wood"]
        palette.draw_line(img, 5, 26, 26, 5, sk.base, thickness=2)
        palette.draw_line(img, 5, 25, 25, 5, sk.light)
        glaze = _ramp("catfish_smoked")
        for sx, sy in ((11, 20), (16, 15), (21, 10)):
            palette.fill_polygon(
                img,
                ((sx - 4, sy - 1), (sx - 1, sy - 4), (sx + 4, sy + 1), (sx + 1, sy + 4)),
                cr.dark,
            )
            palette.fill_polygon(
                img,
                ((sx - 3, sy - 1), (sx - 1, sy - 3), (sx + 3, sy + 1), (sx + 1, sy + 3)),
                cr.base,
            )
            palette.draw_line(img, sx - 2, sy - 1, sx + 1, sy + 2, glaze.dark)
            palette.set_px(img, sx - 2, sy - 2, cr.spec)
            palette.set_px(img, sx + 1, sy - 1, _ramp("butter").spec)
        _draw_steam(img, ((10, 13), (16, 8)))
        return palette.apply_outline(img, cr.outline)
    # S자 유영하는 수정장어!
    pts = []
    for i in range(28):
        t = i / 27.0
        px = 6.0 + t * 20.0
        py = 15.5 + math.sin(t * math.pi * 2.1 - 0.5) * 6.8
        rad = 2.8 * (1.0 - t * 0.58)
        pts.append((px, py, rad))
    for px, py, rad in pts:
        # 반투명 등 지느러미 막
        palette.fill_circle(img, px, py - rad * 0.85, max(0.8, rad * 0.55), am.light)
    for i, (px, py, rad) in enumerate(pts):
        palette.fill_circle(img, px, py, rad, cr.dark)
        palette.fill_circle(img, px - 0.3, py - 0.5, max(0.6, rad * 0.78), cr.base)
        if i % 4 == 1:
            palette.set_px(img, int(px), int(py - 1), cr.spec)
    # 머리 광채
    palette.set_px(img, 6, 11, cr.spec)
    palette.set_px(img, 7, 11, cr.outline)
    _draw_sparkle(img, 24, 9, cr.spec)
    return palette.apply_outline(img, cr.outline)


def _void_koi() -> Image.Image:
    """우아한 곡선의 백색·보라 반점 공허잉어 (저휘도 보라 림 강조)."""
    img = palette.new_canvas()
    kw = _ramp("koi_white")
    vr = RAMPS["void"]
    # 너울거리는 베일 지느러미
    palette.fill_polygon(img, ((20, 18), (27, 13), (26, 20), (28, 25), (21, 22)), vr.light)
    palette.draw_line(img, 21, 18, 26, 15, kw.spec)
    palette.fill_polygon(img, ((10, 16), (6, 21), (11, 23), (14, 18)), kw.light)
    palette.fill_polygon(img, ((14, 9), (18, 6), (22, 11), (17, 13)), vr.light)
    # 둥근 곡선 몸통
    segs = (
        (9, 13, 3.8),
        (12, 12, 4.4),
        (16, 13, 4.7),
        (19, 16, 4.2),
        (21, 19, 3.2),
    )
    for sx, sy, sr in segs:
        palette.fill_circle(img, sx, sy, sr, kw.base)
    palette.fill_circle(img, 10, 11.5, 2.5, kw.spec)
    palette.fill_circle(img, 15, 11.5, 2.6, kw.spec)
    # 보라-마젠타 잉어 반점 (더 선명한 얼룩 대비)
    palette.fill_ellipse(img, 14.5, 13.0, 2.9, 2.3, vr.dark)
    palette.fill_ellipse(img, 14.2, 12.6, 2.2, 1.8, vr.base)
    palette.fill_ellipse(img, 18.8, 16.2, 2.4, 2.0, vr.base)
    palette.fill_circle(img, 10.2, 12.2, 1.6, RAMPS["aether"].base)
    palette.set_px(img, 11, 11, RAMPS["aether"].light)
    palette.set_px(img, 14, 12, RAMPS["aether"].spec)
    # 수염 & 눈
    palette.draw_line(img, 7, 12, 4, 10, kw.spec)
    palette.draw_line(img, 6, 14, 4, 16, kw.light)
    palette.set_px(img, 8, 12, RAMPS["aether"].spec)
    palette.set_px(img, 9, 12, vr.outline)
    _brighten_top_rim(img, vr.spec, only_top=True)
    _draw_sparkle(img, 24, 8, RAMPS["aether"].spec)
    return palette.apply_outline(img, vr.outline)


# ---------------------------------------------------------------------------
# A3. 제빵 / 파이 / 케이크 (6종)
# ---------------------------------------------------------------------------


def _bread() -> Image.Image:
    img = palette.new_canvas()
    br = RAMPS["bread"]
    palette.fill_ellipse(img, 15.5, 18.2, 10.6, 6.0, br.dark)
    palette.fill_ellipse(img, 15.5, 17.2, 10.2, 5.6, br.base)
    palette.fill_ellipse(img, 14.8, 15.0, 8.5, 3.8, br.light)
    palette.fill_ellipse(img, 13.5, 13.6, 5.4, 1.8, br.spec)
    # 3개의 사선 칼집(스코어)
    for x0 in (10, 15, 20):
        palette.draw_line(img, x0, 12, x0 - 2, 17, br.dark)
        palette.draw_line(img, x0 + 1, 12, x0 - 1, 17, br.spec)
    # 둥근 바닥 음영선
    palette.draw_hline(img, 9, 22, 22, br.dark)
    return palette.apply_outline(img, br.outline)


def _pumpkin_pie() -> Image.Image:
    img = palette.new_canvas()
    pk = _ramp("pumpkin")
    br = RAMPS["bread"]
    pl = _ramp("plate_white")
    cr = _ramp("cream")
    _draw_plate_base(img, 15.5, 21.5, 11.2, 4.2, pl)
    # 삼각 파이 조각
    palette.fill_polygon(img, ((7, 19), (24, 20), (24, 15), (7, 14)), br.dark)
    palette.fill_polygon(img, ((7, 17), (24, 18), (24, 13), (14, 10)), pk.base)
    palette.fill_polygon(img, ((8, 16), (22, 15), (14, 10)), pk.light)
    # 뒷쪽 물결 크러스트
    for cx in (22, 23, 24):
        palette.fill_circle(img, cx, 13.5, 2.0, br.light)
    palette.draw_line(img, 8, 19, 23, 20, br.base)
    # 생크림 로제트
    palette.fill_ellipse(img, 16.5, 12.5, 2.8, 2.0, cr.base)
    palette.fill_circle(img, 16.2, 11.0, 1.8, cr.spec)
    palette.set_px(img, 16, 9, cr.spec)
    return palette.apply_outline(img, br.outline)


def _frostberry_tart() -> Image.Image:
    img = palette.new_canvas()
    br = RAMPS["bread"]
    fb = _ramp("frostberry")
    # 둥근 타르트 껍질
    palette.fill_ellipse(img, 15.5, 19.0, 10.2, 5.8, br.dark)
    palette.fill_ellipse(img, 15.5, 17.5, 10.2, 5.4, br.base)
    for deg in range(0, 360, 30):
        rad = math.radians(deg)
        palette.fill_circle(img, 15.5 + 9.2 * math.cos(rad), 17.0 + 4.8 * math.sin(rad), 1.4, br.light)
    # 푸른 빙설 글레이즈
    palette.fill_ellipse(img, 15.5, 16.2, 8.2, 3.8, fb.dark)
    palette.fill_ellipse(img, 15.5, 15.8, 7.6, 3.4, fb.base)
    palette.fill_ellipse(img, 13.8, 14.8, 4.2, 1.6, fb.light)
    # 위 서리베리 4알 + 민트 잎
    for bx, by in ((12, 14), (16, 13), (19, 15), (15, 16)):
        palette.fill_circle(img, bx, by, 1.9, fb.light)
        palette.set_px(img, bx - 1, by - 1, fb.spec)
    palette.draw_line(img, 16, 11, 20, 9, RAMPS["herb"].light, thickness=2)
    _draw_sparkle(img, 23, 10, RAMPS["ice"].spec)
    return palette.apply_outline(img, br.outline)


def _spiced_meat_pie() -> Image.Image:
    img = palette.new_canvas()
    br = RAMPS["bread"]
    tc = _ramp("terracotta")
    st = _ramp("stew_brown")
    # 파이 그릇
    palette.fill_ellipse(img, 15.5, 22.0, 8.8, 3.6, tc.dark)
    palette.fill_polygon(img, ((6, 16), (25, 16), (23, 23), (8, 23)), tc.base)
    palette.draw_line(img, 7, 17, 9, 22, tc.light)
    # 봉긋한 격자 파이 크러스트
    palette.fill_ellipse(img, 15.5, 14.5, 9.8, 5.8, br.dark)
    palette.fill_ellipse(img, 15.5, 14.0, 9.4, 5.4, br.base)
    palette.fill_ellipse(img, 13.5, 12.2, 5.5, 2.8, br.light)
    for d in (-5, 0, 5):
        palette.draw_line(img, 12 + d, 10, 17 + d, 17, br.dark)
        palette.draw_line(img, 17 + d, 10, 12 + d, 17, br.spec)
    # 숨구멍 그레이비
    palette.set_px(img, 15, 13, st.dark)
    palette.set_px(img, 16, 14, st.dark)
    palette.draw_line(img, 11, 14, 9, 12, RAMPS["grass"].light)
    _draw_steam(img, ((12, 9), (18, 8)))
    return palette.apply_outline(img, br.outline)


def _honey_berry_cake() -> Image.Image:
    img = palette.new_canvas()
    ck = _ramp("cake_pink")
    cr = _ramp("cream")
    hn = _ramp("honey")
    pl = _ramp("plate_white")
    _draw_plate_base(img, 15.5, 24.0, 10.6, 3.5, pl)
    # 하단 시트
    palette.fill_rect(img, 8, 17, 23, 23, ck.base)
    palette.fill_rect(img, 8, 17, 13, 23, ck.light)
    palette.fill_rect(img, 19, 17, 23, 23, ck.dark)
    palette.draw_hline(img, 8, 23, 20, cr.light)
    # 상단 아이싱 + 꿀 드립
    palette.fill_ellipse(img, 15.5, 16.5, 7.6, 3.0, cr.base)
    palette.fill_ellipse(img, 15.5, 15.5, 7.6, 2.8, hn.base)
    palette.fill_ellipse(img, 13.8, 14.8, 4.4, 1.5, hn.light)
    for dx, dl in ((10, 3), (14, 4), (18, 2), (21, 3)):
        palette.draw_vline(img, dx, 16, 16 + dl, hn.base)
        palette.set_px(img, dx, 16 + dl, hn.spec)
    # 위 베리 3알
    for bx, by in ((12, 13), (16, 12), (19, 13)):
        palette.fill_circle(img, bx, by, 2.1, RAMPS["berry"].base)
        palette.set_px(img, bx - 1, by - 1, RAMPS["berry"].spec)
    palette.draw_line(img, 15, 10, 17, 8, RAMPS["grass"].light)
    return palette.apply_outline(img, ck.outline)


# ---------------------------------------------------------------------------
# A4. 구운 고기 / 생선 요리 플래터 (10종)
# ---------------------------------------------------------------------------


def _boar_steak() -> Image.Image:
    img = palette.new_canvas()
    pl = _ramp("plate_white")
    mr = RAMPS["cooked_meat"]
    ch = _ramp("char_dark")
    _draw_plate_base(img, 15.5, 20.5, 11.5, 6.2, pl)
    palette.fill_ellipse(img, 15.5, 17.5, 7.8, 4.8, mr.dark)
    palette.fill_ellipse(img, 15.2, 16.5, 7.4, 4.4, mr.base)
    palette.fill_ellipse(img, 13.5, 15.2, 4.6, 2.4, mr.light)
    # 그릴 다이아몬드 자국
    for d in (-3, 0, 3):
        palette.draw_line(img, 13 + d, 13, 17 + d, 19, ch.dark)
        palette.draw_line(img, 17 + d, 13, 13 + d, 19, ch.dark)
    # 허브 버터
    palette.fill_rect(img, 14, 15, 17, 17, _ramp("butter").light)
    palette.set_px(img, 15, 15, _ramp("butter").spec)
    palette.set_px(img, 20, 16, RAMPS["grass"].light)
    palette.set_px(img, 21, 15, RAMPS["grass"].base)
    _draw_steam(img, ((12, 11), (18, 9)))
    return palette.apply_outline(img, mr.outline)


def _mountain_hunter_roast() -> Image.Image:
    img = palette.new_canvas()
    wd = RAMPS["wood"]
    mr = RAMPS["cooked_meat"]
    br = RAMPS["bone"]
    # 원목 도마
    palette.fill_ellipse(img, 15.5, 21.5, 11.5, 5.2, wd.dark)
    palette.fill_ellipse(img, 15.5, 20.8, 11.2, 4.8, wd.base)
    palette.fill_ellipse(img, 14.0, 20.0, 7.0, 2.5, wd.light)
    # 통 로스트 뼈
    palette.draw_line(img, 22, 15, 27, 13, br.light, thickness=2)
    palette.fill_circle(img, 27, 12, 1.5, br.spec)
    palette.fill_circle(img, 27, 14, 1.3, br.base)
    # 큰 로스트 몸체
    palette.fill_ellipse(img, 14.8, 16.5, 8.2, 5.8, mr.dark)
    palette.fill_ellipse(img, 14.5, 15.5, 7.8, 5.2, mr.base)
    palette.fill_ellipse(img, 12.6, 13.4, 4.8, 2.8, mr.light)
    palette.set_px(img, 12, 12, mr.spec)
    palette.set_px(img, 13, 12, mr.spec)
    # 묶음 끈 & 로즈마리 & 감자
    palette.draw_line(img, 13, 11, 13, 21, _ramp("rope").light)
    palette.draw_line(img, 17, 11, 17, 21, _ramp("rope").base)
    palette.draw_line(img, 7, 19, 10, 15, RAMPS["grass"].light)
    palette.fill_circle(img, 8, 21, 1.8, _ramp("potato").light)
    _draw_steam(img, ((10, 9), (16, 8)))
    return palette.apply_outline(img, wd.outline)


def _seared_salmon() -> Image.Image:
    img = palette.new_canvas()
    pl = _ramp("plate_blue")
    sm = _ramp("salmon")
    lm = _ramp("lemon")
    _draw_plate_base(img, 15.5, 20.5, 11.4, 5.8, pl)
    # 연어 필레
    palette.fill_polygon(img, ((7, 16), (13, 12), (24, 15), (22, 20), (12, 21)), sm.base)
    palette.fill_polygon(img, ((8, 15), (13, 12), (23, 15), (13, 17)), sm.light)
    # 지방 줄무늬
    for dx in (0, 3, 6, 9):
        palette.draw_line(img, 10 + dx, 14, 12 + dx, 19, sm.spec)
    # 바삭하게 구워진 가장자리
    palette.draw_line(img, 8, 19, 21, 20, _ramp("char_dark").dark)
    # 레몬 웨지 + 허브
    palette.fill_ellipse(img, 21.0, 19.5, 3.0, 2.0, lm.base)
    palette.draw_hline(img, 19, 23, 19, lm.spec)
    palette.set_px(img, 12, 13, RAMPS["grass"].light)
    palette.set_px(img, 11, 14, RAMPS["grass"].base)
    _draw_steam(img, ((13, 9), (19, 8)))
    return palette.apply_outline(img, pl.outline)


def _fish_dish_on_plate(
    fish_ramp: MaterialRamp,
    plate_ramp: MaterialRamp,
    *,
    gold_rim: bool = False,
    garnish_col: RGBA = (74, 222, 128, 255),
    steam: bool = True,
    cooked_marks: bool = True,
    rim_top: RGBA | None = None,
    sparkle: bool = False,
) -> Image.Image:
    img = palette.new_canvas()
    _draw_plate_base(img, 15.5, 20.5, 11.8, 6.0, plate_ramp, gold_rim=gold_rim)
    # 접시 위 구운 생선
    palette.fill_polygon(img, ((21, 16), (26, 12), (25, 17), (26, 20), (20, 18)), fish_ramp.dark)
    palette.fill_polygon(img, ((11, 12), (16, 9), (19, 13)), fish_ramp.base)
    palette.fill_ellipse(img, 14.5, 16.0, 7.2, 4.0, fish_ramp.dark)
    palette.fill_ellipse(img, 14.2, 15.4, 6.8, 3.6, fish_ramp.base)
    palette.fill_ellipse(img, 12.6, 14.2, 4.0, 1.8, fish_ramp.light)
    if cooked_marks:
        ch = _ramp("char_dark")
        for x0 in (11, 14, 17):
            palette.draw_line(img, x0, 13, x0 + 1, 18, ch.dark)
    palette.set_px(img, 10, 14, fish_ramp.spec)
    palette.set_px(img, 9, 15, fish_ramp.outline)
    # 레몬/고명
    palette.fill_circle(img, 9, 20, 2.0, _ramp("lemon").light)
    palette.set_px(img, 9, 20, _ramp("lemon").spec)
    palette.fill_rect(img, 18, 20, 20, 21, garnish_col)
    if rim_top is not None:
        _brighten_top_rim(img, rim_top, only_top=True)
    if steam:
        _draw_steam(img, ((11, 9), (17, 8)))
    if sparkle:
        _draw_sparkle(img, 24, 9, RAMPS["gold"].spec)
    return palette.apply_outline(img, fish_ramp.outline)


def _cooked_fish() -> Image.Image:
    """생선 구이: 깨끗한 흰 도자기 접시 위 황금빛 바삭하게 구워진 통생선 + 레몬 웨지 + 김."""
    img = palette.new_canvas()
    gf = _ramp("seared_gold")
    pl = _ramp("plate_white")
    ch = _ramp("char_dark")
    lm = _ramp("lemon")
    _draw_plate_base(img, 15.5, 20.5, 11.8, 5.8, pl)
    # 황금빛 지느러미와 갈라진 꼬리
    palette.fill_polygon(img, ((21, 16), (26, 12), (24, 16), (26, 20), (21, 18)), gf.dark)
    palette.draw_line(img, 22, 16, 25, 13, gf.light)
    palette.fill_polygon(img, ((12, 12), (16, 9), (19, 13)), gf.base)
    palette.draw_line(img, 12, 12, 16, 9, gf.light)
    # 수평 통생선 몸통(따뜻하고 바삭한 황금 갈색 비늘광)
    palette.fill_ellipse(img, 14.2, 16.0, 7.6, 4.1, gf.dark)
    palette.fill_ellipse(img, 14.0, 15.4, 7.1, 3.6, gf.base)
    palette.fill_ellipse(img, 12.6, 14.2, 4.4, 1.8, gf.light)
    palette.set_px(img, 11, 14, gf.spec)
    # 바삭한 팬 프라이 그릴 선
    for x0 in (11, 14, 17):
        palette.draw_line(img, x0, 13, x0 + 1, 18, ch.base)
    palette.set_px(img, 9, 15, gf.outline)
    palette.set_px(img, 8, 15, gf.spec)
    # 선명한 레몬 웨지 + 녹색 허브 잎
    palette.fill_polygon(img, ((7, 20), (11, 19), (12, 22), (8, 22)), lm.light)
    palette.draw_line(img, 7, 20, 12, 22, lm.spec)
    palette.fill_rect(img, 18, 20, 20, 21, RAMPS["herb"].light)
    palette.set_px(img, 19, 19, RAMPS["herb"].spec)
    _draw_steam(img, ((11, 9), (17, 8)))
    return palette.apply_outline(img, gf.outline)


def _grilled_trout() -> Image.Image:
    """송어 구이: 대각선 삼나무 그릴 판자 위 은청빛 점무늬 송어 필레 + 격자 그릴 자국 + 로즈마리."""
    img = palette.new_canvas()
    cd = _ramp("cedar_plank")
    tr = _ramp("trout")
    sm = _ramp("salmon")
    ch = _ramp("char_dark")
    # 대각선 삼나무 우드 그릴 판자(접시와 완전히 다른 사각/사선 실루엣!)
    plank_pts = ((4, 20), (19, 8), (27, 13), (11, 26))
    plank_side = ((4, 20), (11, 26), (11, 28), (4, 22))
    plank_front = ((11, 26), (27, 13), (27, 15), (11, 28))
    palette.fill_polygon(img, plank_front, cd.outline)
    palette.fill_polygon(img, plank_side, cd.dark)
    palette.fill_polygon(img, plank_pts, cd.base)
    palette.draw_line(img, 5, 20, 19, 8, cd.light)
    palette.draw_line(img, 19, 8, 26, 13, cd.light)
    palette.draw_line(img, 7, 22, 21, 10, cd.dark)
    # 대각선 은청빛 송어 필레(연어빛 속살 + 점무늬 + 교차 그릴 시어 마크!)
    fillet_pts = ((7, 18), (18, 10), (24, 13), (22, 16), (13, 23), (8, 21))
    palette.fill_polygon(img, fillet_pts, tr.dark)
    palette.fill_polygon(img, ((8, 18), (18, 10), (23, 13), (12, 21)), tr.light)
    palette.fill_polygon(img, ((10, 19), (19, 13), (22, 15), (13, 22)), sm.light)
    palette.draw_line(img, 8, 18, 18, 10, RAMPS["silver"].spec)
    # 송어 고유 점무늬 & 대각 격자 그릴 시어 자국
    for px, py in ((11, 16), (15, 13), (18, 11)):
        palette.set_px(img, px, py, tr.outline)
    for ox, oy in ((10, 16), (13, 14), (16, 12), (19, 10)):
        palette.draw_line(img, ox, oy, ox + 3, oy + 4, ch.outline)
    palette.draw_line(img, 10, 20, 21, 12, ch.dark)
    # 판자 위 밝은 로즈마리 허브 줄기 + 작은 시트러스 슬라이스
    hb = RAMPS["herb"]
    palette.draw_line(img, 16, 22, 23, 16, hb.dark)
    for hx, hy in ((17, 21), (19, 19), (21, 18), (22, 16)):
        palette.set_px(img, hx, hy - 1, hb.light)
        palette.set_px(img, hx + 1, hy, hb.spec)
    palette.fill_circle(img, 8.5, 22.5, 2.0, _ramp("lemon").light)
    palette.set_px(img, 8, 22, _ramp("lemon").spec)
    _draw_steam(img, ((13, 10), (19, 7)))
    return palette.apply_outline(img, cd.outline)


def _void_koi_sashimi() -> Image.Image:
    """어두운 슬레이트 회접시 위 보라-분홍-백색 사시미 부채꼴 (밝은 림 강조)."""
    img = palette.new_canvas()
    sl = _ramp("bowl_dark")
    kw = _ramp("koi_white")
    vr = RAMPS["void"]
    sm = _ramp("salmon")
    # 직사각형 슬레이트 판
    palette.fill_polygon(img, ((4, 21), (10, 14), (27, 14), (24, 24), (7, 25)), sl.dark)
    palette.fill_polygon(img, ((5, 20), (10, 15), (26, 15), (23, 23), (7, 24)), sl.base)
    palette.draw_line(img, 5, 20, 10, 15, sl.spec)
    palette.draw_line(img, 10, 15, 26, 15, sl.light)
    # 사시미 4점 부채꼴
    slices = (
        (9, 15, kw.spec, vr.light),
        (13, 14, sm.light, kw.spec),
        (17, 14, vr.light, RAMPS["aether"].spec),
        (21, 15, kw.spec, vr.base),
    )
    for sx, sy, c1, c2 in slices:
        palette.fill_polygon(img, ((sx - 2, sy + 6), (sx, sy), (sx + 3, sy + 1), (sx + 1, sy + 7)), c1)
        palette.draw_line(img, sx, sy + 1, sx + 2, sy + 5, c2)
    # 와사비 + 보라 꽃잎
    palette.fill_circle(img, 9, 21, 1.8, RAMPS["grass"].light)
    palette.set_px(img, 8, 20, RAMPS["grass"].spec)
    _draw_sparkle(img, 24, 9, RAMPS["aether"].spec)
    return palette.apply_outline(img, vr.outline)


def _fishermans_platter() -> Image.Image:
    img = palette.new_canvas()
    pl = _ramp("plate_blue")
    fb = _ramp("fish_blue")
    sm = _ramp("salmon")
    _draw_plate_base(img, 15.5, 19.5, 12.2, 7.2, pl, gold_rim=True)
    # 상단 파란 생선 (등지느러미 + 아가미로 명확한 생선 실루엣)
    palette.fill_polygon(img, ((12, 12), (16, 9), (18, 13)), fb.base)
    palette.fill_polygon(img, ((19, 15), (24, 12), (23, 15), (24, 18), (19, 16)), fb.dark)
    palette.fill_ellipse(img, 14.0, 15.2, 6.2, 3.2, fb.base)
    palette.fill_ellipse(img, 12.8, 14.2, 3.5, 1.5, fb.light)
    palette.draw_line(img, 12, 13, 13, 17, fb.dark)
    palette.set_px(img, 10, 14, fb.outline)
    palette.set_px(img, 9, 14, fb.spec)
    # 하단 연어 2점 + 레몬 + 새우/허브
    palette.fill_ellipse(img, 11.8, 20.5, 3.6, 2.2, sm.base)
    palette.draw_line(img, 10, 19, 13, 21, sm.spec)
    palette.fill_ellipse(img, 18.2, 20.8, 3.0, 2.0, _ramp("carrot").light)
    palette.set_px(img, 19, 20, _ramp("carrot").spec)
    palette.fill_circle(img, 22, 18, 1.8, _ramp("lemon").light)
    palette.set_px(img, 15, 18, RAMPS["grass"].light)
    palette.set_px(img, 16, 19, RAMPS["grass"].base)
    _draw_steam(img, ((12, 9), (18, 8)))
    return palette.apply_outline(img, pl.outline)


# ---------------------------------------------------------------------------
# A5/A6. 샤베트 / 잼 / 허브차 / 과즙 / 대연회 (6종)
# ---------------------------------------------------------------------------


def _frostmint_sorbet() -> Image.Image:
    img = palette.new_canvas()
    gl = RAMPS["glass"]
    sb = _ramp("sorbet_mint")
    # 유리 컵받침
    palette.fill_ellipse(img, 15.5, 25.8, 5.2, 1.8, gl.dark)
    palette.draw_vline(img, 15, 21, 25, gl.base)
    palette.draw_vline(img, 16, 21, 25, gl.light)
    palette.fill_polygon(img, ((7, 15), (24, 15), (20, 22), (11, 22)), gl.base)
    palette.draw_line(img, 9, 16, 12, 21, gl.spec)
    # 2단 민트 아이스 스쿱
    palette.fill_circle(img, 12.5, 14.0, 4.0, sb.base)
    palette.fill_circle(img, 18.5, 14.0, 4.0, sb.dark)
    palette.fill_circle(img, 18.0, 13.5, 3.5, sb.base)
    palette.fill_circle(img, 15.5, 10.5, 4.6, sb.light)
    palette.fill_circle(img, 14.0, 9.0, 2.2, sb.spec)
    # 민트 잎 + 얼음 반짝임
    palette.fill_polygon(img, ((16, 6), (20, 3), (21, 7)), RAMPS["herb"].light)
    palette.draw_line(img, 16, 6, 19, 4, RAMPS["herb"].spec)
    _draw_sparkle(img, 8, 9, RAMPS["ice"].spec)
    return palette.apply_outline(img, sb.outline)


def _berry_jam() -> Image.Image:
    img = palette.new_canvas()
    jm = _ramp("berry_jam")
    gl = RAMPS["glass"]
    cr = _ramp("cream")
    rp = _ramp("rope")
    # 유리병 몸통
    palette.fill_rect(img, 9, 12, 22, 25, jm.dark)
    palette.fill_rect(img, 8, 14, 23, 24, jm.base)
    palette.fill_rect(img, 10, 14, 13, 24, jm.light)
    palette.draw_vline(img, 10, 15, 22, gl.spec)
    # 전면 크림 라벨
    palette.fill_rect(img, 13, 17, 19, 22, cr.light)
    palette.fill_circle(img, 16, 19.5, 1.5, jm.base)
    # 천 보넷 뚜껑
    palette.fill_ellipse(img, 15.5, 9.5, 7.6, 3.8, cr.base)
    palette.fill_ellipse(img, 14.5, 8.2, 5.2, 2.2, cr.spec)
    # 격자 무늬(레드 체크)
    for x in (11, 15, 19):
        palette.draw_vline(img, x, 7, 11, jm.light)
    # 묶음 끈
    palette.draw_hline(img, 8, 23, 12, rp.base)
    palette.draw_line(img, 18, 12, 20, 15, rp.light)
    return palette.apply_outline(img, jm.outline)


def _crystal_herb_tea() -> Image.Image:
    img = palette.new_canvas()
    pl = _ramp("plate_white")
    tv = _ramp("tea_violet")
    # 찻잔 받침
    palette.fill_ellipse(img, 15.0, 23.5, 10.5, 3.5, pl.dark)
    palette.fill_ellipse(img, 15.0, 22.8, 10.0, 3.0, pl.light)
    # 손잡이
    palette.fill_circle(img, 23.5, 17.5, 3.2, pl.base)
    palette.fill_circle(img, 23.2, 17.5, 1.5, (0, 0, 0, 0))
    # 찻잔 몸체
    palette.fill_polygon(img, ((7, 13), (23, 13), (20, 22), (10, 22)), pl.base)
    palette.draw_line(img, 8, 14, 11, 21, pl.spec)
    palette.draw_line(img, 21, 14, 19, 21, pl.dark)
    # 찻물 표면 + 수정허브 잎
    palette.fill_ellipse(img, 15.0, 13.0, 7.6, 2.8, tv.base)
    palette.fill_ellipse(img, 13.8, 12.6, 4.6, 1.5, tv.light)
    palette.set_px(img, 16, 12, RAMPS["crystal"].spec)
    palette.set_px(img, 17, 13, RAMPS["herb"].light)
    _draw_steam(img, ((12, 10), (16, 8), (19, 10)), tint=(224, 212, 255, 185))
    return palette.apply_outline(img, pl.outline)


def _starflower_nectar() -> Image.Image:
    img = palette.new_canvas()
    gd = RAMPS["gold"]
    hn = _ramp("honey")
    # 황금 고블릿/성배
    palette.fill_ellipse(img, 15.5, 26.0, 6.2, 2.0, gd.dark)
    palette.fill_ellipse(img, 15.5, 25.4, 5.5, 1.5, gd.light)
    palette.fill_rect(img, 14, 19, 17, 25, gd.base)
    palette.draw_vline(img, 14, 19, 25, gd.light)
    palette.fill_polygon(img, ((7, 11), (24, 11), (20, 20), (11, 20)), gd.base)
    palette.draw_line(img, 9, 12, 12, 19, gd.spec)
    palette.draw_line(img, 22, 12, 19, 19, gd.dark)
    # 넘실거리는 별빛 과즙
    palette.fill_ellipse(img, 15.5, 11.2, 7.6, 2.6, hn.light)
    palette.fill_ellipse(img, 15.0, 10.6, 5.2, 1.6, gd.spec)
    # 떠있는 별빛꽃
    _draw_sparkle(img, 15, 7, (255, 252, 190, 255))
    _draw_sparkle(img, 8, 6, gd.spec)
    _draw_sparkle(img, 24, 8, gd.spec)
    return palette.apply_outline(img, gd.outline)


def _crystal_banquet() -> Image.Image:
    img = palette.new_canvas()
    sv = RAMPS["silver"]
    gd = RAMPS["gold"]
    am = RAMPS["amethyst"]
    cr = RAMPS["crystal"]
    # 은빛 연회 쟁반 + 금 테두리
    _draw_plate_base(img, 15.5, 22.8, 12.2, 4.6, sv, gold_rim=True)
    # 2단 크리스탈 받침 & 각진 크리스탈 돔/보석 요리
    palette.fill_rect(img, 14, 18, 17, 22, sv.dark)
    palette.fill_ellipse(img, 15.5, 18.0, 8.8, 3.2, cr.base)
    palette.fill_polygon(img, ((10, 17), (13, 12), (18, 12), (21, 17)), am.base)
    palette.fill_polygon(img, ((11, 17), (13, 12), (15, 17)), am.light)
    palette.draw_line(img, 13, 12, 18, 12, cr.spec)
    # 상단 황금 장식 별/왕관 팁
    palette.fill_diamond(img, 15.5, 10.2, 2.0, 2.2, gd.light)
    palette.set_px(img, 15, 9, gd.spec)
    # 곁들임 과일과 수정 잔
    palette.fill_circle(img, 8, 20, 2.2, cr.light)
    palette.set_px(img, 7, 19, cr.spec)
    palette.fill_circle(img, 23, 20, 2.2, RAMPS["berry"].base)
    palette.set_px(img, 22, 19, RAMPS["berry"].spec)
    palette.fill_rect(img, 22, 11, 24, 16, cr.light)
    palette.draw_hline(img, 21, 25, 11, cr.spec)
    _draw_sparkle(img, 9, 10, cr.spec)
    _draw_sparkle(img, 24, 8, am.spec)
    return palette.apply_outline(img, am.outline)


def _frontier_grand_feast() -> Image.Image:
    img = palette.new_canvas()
    gd = RAMPS["gold"]
    mr = RAMPS["cooked_meat"]
    br = RAMPS["bread"]
    # 대형 황금 연회상
    _draw_plate_base(img, 15.5, 23.0, 12.5, 4.6, RAMPS["silver"], gold_rim=True)
    # 중앙 통칠면조/고급 로스트
    palette.fill_ellipse(img, 14.5, 16.5, 7.2, 5.2, mr.dark)
    palette.fill_ellipse(img, 14.2, 15.8, 6.8, 4.8, mr.base)
    palette.fill_ellipse(img, 12.8, 14.0, 3.8, 2.2, mr.light)
    palette.set_px(img, 12, 13, mr.spec)
    palette.draw_line(img, 20, 14, 24, 11, RAMPS["bone"].light, thickness=2)
    # 좌측 빵 + 야채
    palette.fill_ellipse(img, 8.2, 20.5, 3.6, 2.4, br.light)
    palette.fill_circle(img, 12, 22, 1.8, _ramp("carrot").light)
    palette.fill_circle(img, 16, 22, 1.8, RAMPS["grass"].light)
    palette.fill_circle(img, 19, 21, 1.8, RAMPS["berry"].base)
    # 우측 황금 술잔
    palette.fill_rect(img, 22, 14, 25, 19, gd.base)
    palette.fill_rect(img, 22, 14, 23, 19, gd.spec)
    palette.draw_hline(img, 21, 26, 13, gd.light)
    _draw_steam(img, ((11, 10), (16, 8)))
    _draw_sparkle(img, 25, 7, gd.spec)
    return palette.apply_outline(img, gd.outline)


# ---------------------------------------------------------------------------
# B. 물약 / 영약 / 강장제 / 기름 / 연고 / 붕대 / 두루마리 (32종)
# ---------------------------------------------------------------------------


def _draw_bottle_standard(liq: MaterialRamp, *, overlay: str | None = None, emblem: str | None = None) -> Image.Image:
    """하급 표준 둥근 플라스크."""
    img = palette.new_canvas()
    gl = RAMPS["glass"]
    ck = _ramp("cork")
    # 코르크 마개
    palette.fill_rect(img, 13, 4, 18, 8, ck.base)
    palette.draw_vline(img, 13, 4, 8, ck.light)
    palette.draw_vline(img, 18, 4, 8, ck.dark)
    # 목 & 립
    palette.fill_rect(img, 12, 8, 19, 10, gl.light)
    palette.fill_rect(img, 13, 10, 18, 13, gl.base)
    palette.draw_vline(img, 13, 8, 13, gl.spec)
    # 둥근 본체 (유리 외피 + 액체 내부)
    palette.fill_circle(img, 15.5, 19.5, 7.6, gl.base)
    palette.fill_circle(img, 15.5, 20.0, 6.4, liq.dark)
    palette.fill_circle(img, 15.5, 20.2, 5.8, liq.base)
    # 액체 수면 위 빈 유리 공간
    palette.fill_ellipse(img, 15.5, 14.5, 5.2, 2.0, gl.light)
    palette.fill_ellipse(img, 15.5, 16.0, 5.6, 1.5, liq.light)
    # 유리 좌상단 반사 초승달 & 기포
    palette.draw_line(img, 11, 17, 10, 21, gl.spec)
    palette.set_px(img, 11, 22, liq.spec)
    palette.set_px(img, 17, 21, liq.spec)
    palette.set_px(img, 14, 18, liq.light)
    if emblem == "plus":
        palette.draw_hline(img, 14, 17, 21, (255, 245, 245, 235))
        palette.draw_vline(img, 15, 20, 22, (255, 245, 245, 235))
    img = palette.apply_outline(img, liq.outline)
    if overlay:
        img = palette.overlay_element(img, overlay, intensity=0.9)
    return img


def _draw_bottle_greater(liq: MaterialRamp, collar_ramp: MaterialRamp, *, leaf_tag: bool = False) -> Image.Image:
    """상급 넓적한 삼각 디캔터 플라스크."""
    img = palette.new_canvas()
    gl = RAMPS["glass"]
    ck = _ramp("cork")
    # 마개
    palette.fill_rect(img, 13, 3, 18, 7, ck.base)
    palette.draw_vline(img, 13, 3, 7, ck.light)
    # 금속 칼라 링
    palette.fill_rect(img, 11, 7, 20, 10, collar_ramp.base)
    palette.fill_rect(img, 11, 7, 15, 9, collar_ramp.light)
    palette.set_px(img, 12, 7, collar_ramp.spec)
    # 목
    palette.fill_rect(img, 13, 10, 18, 13, gl.base)
    # 넓은 디캔터 본체
    palette.fill_polygon(img, ((12, 13), (19, 13), (25, 22), (23, 26), (8, 26), (6, 22)), gl.base)
    palette.fill_polygon(img, ((12, 15), (19, 15), (23, 22), (22, 25), (9, 25), (8, 22)), liq.dark)
    palette.fill_polygon(img, ((11, 16), (18, 16), (22, 22), (21, 24), (9, 24), (8, 22)), liq.base)
    # 액체 표면 하이라이트
    palette.fill_ellipse(img, 15.5, 16.0, 5.2, 1.5, liq.light)
    palette.draw_line(img, 9, 22, 12, 15, gl.spec)
    palette.draw_line(img, 10, 23, 11, 21, liq.spec)
    palette.set_px(img, 17, 20, liq.spec)
    palette.set_px(img, 19, 22, liq.light)
    # 하단 금속 띠
    palette.draw_hline(img, 9, 22, 25, collar_ramp.dark)
    palette.draw_hline(img, 10, 15, 25, collar_ramp.light)
    if leaf_tag:
        palette.fill_polygon(img, ((19, 12), (24, 9), (25, 13), (21, 15)), RAMPS["herb"].light)
        palette.set_px(img, 24, 10, RAMPS["herb"].spec)
    return palette.apply_outline(img, liq.outline)


def _draw_bottle_elixir(
    liq: MaterialRamp,
    trim: MaterialRamp,
    *,
    shape: str = "diamond",
    winged: bool = True,
    crown: bool = True,
    overlay: str | None = None,
    rim_bright: bool = False,
    star_cap: bool = False,
    shield_crest: bool = False,
) -> Image.Image:
    """최상급/영약(Elixir): 등급·성격별 고유 병형(`diamond`, `royal_round`, `teardrop`, `gothic`, `shield`)."""
    img = palette.new_canvas()
    gl = RAMPS["glass"]
    # 마개(왕관/별/보석)
    if star_cap:
        palette.fill_diamond(img, 15.5, 5.0, 3.0, 3.0, trim.light)
        palette.set_px(img, 15, 4, (255, 255, 255, 255))
    elif crown:
        palette.fill_polygon(img, ((11, 8), (11, 4), (13, 6), (15, 3), (18, 6), (20, 4), (20, 8)), trim.base)
        palette.draw_hline(img, 11, 20, 8, trim.light)
        palette.set_px(img, 15, 3, trim.spec)
        palette.set_px(img, 11, 4, trim.spec)
    else:
        palette.fill_rect(img, 13, 4, 18, 8, trim.base)
    # 어깨 장식(형상별 차별화!)
    if shape == "royal_round":
        # 왕실 손잡이 2개
        palette.draw_line(img, 10, 14, 6, 17, trim.light, thickness=2)
        palette.draw_line(img, 6, 17, 9, 22, trim.base, thickness=2)
        palette.draw_line(img, 21, 14, 25, 17, trim.base, thickness=2)
        palette.draw_line(img, 25, 17, 22, 22, trim.dark, thickness=2)
    elif shape == "gothic":
        # 가시/뿔 어깨
        palette.fill_polygon(img, ((12, 13), (6, 8), (7, 15), (10, 17)), trim.base)
        palette.fill_polygon(img, ((19, 13), (25, 8), (24, 15), (21, 17)), trim.dark)
        palette.draw_line(img, 6, 9, 10, 13, trim.spec)
    elif shape == "teardrop":
        # 후광 링 목장식
        palette.draw_hline(img, 9, 22, 10, trim.light)
        palette.set_px(img, 9, 10, trim.spec)
        palette.set_px(img, 22, 10, trim.spec)
    elif winged:
        palette.fill_polygon(img, ((12, 12), (5, 9), (7, 15), (11, 16)), trim.base)
        palette.draw_line(img, 6, 10, 11, 12, trim.spec)
        palette.fill_polygon(img, ((19, 12), (26, 9), (24, 15), (20, 16)), trim.base)
        palette.draw_line(img, 25, 10, 20, 12, trim.light)
    # 병목
    palette.fill_rect(img, 13, 9, 18, 12, trim.dark)
    palette.draw_hline(img, 12, 19, 10, trim.light)
    # 본체 형상 분기
    if shape == "royal_round":
        palette.fill_circle(img, 15.5, 19.2, 7.6, gl.base)
        palette.fill_circle(img, 15.5, 19.6, 6.4, liq.dark)
        palette.fill_circle(img, 15.5, 19.8, 5.8, liq.base)
        palette.fill_ellipse(img, 15.5, 15.6, 5.4, 1.5, liq.light)
        palette.draw_line(img, 11, 17, 10, 21, gl.spec)
        palette.draw_hline(img, 11, 20, 26, trim.base)
    elif shape == "teardrop":
        palette.fill_polygon(img, ((15.5, 11), (24, 21), (20, 26), (11, 26), (7, 21)), gl.base)
        palette.fill_polygon(img, ((15.5, 13), (22, 21), (19, 25), (12, 25), (9, 21)), liq.dark)
        palette.fill_polygon(img, ((15.5, 14), (21, 21), (18, 24), (12, 24), (10, 21)), liq.base)
        palette.fill_polygon(img, ((15.5, 14), (12, 24), (10, 21)), liq.light)
        palette.draw_line(img, 11, 20, 14, 15, gl.spec)
        palette.draw_hline(img, 11, 20, 26, trim.base)
    elif shape == "shield":
        palette.fill_polygon(img, ((9, 12), (22, 12), (23, 20), (15.5, 27), (8, 20)), gl.base)
        palette.fill_polygon(img, ((10, 14), (21, 14), (22, 19), (15.5, 25), (9, 19)), liq.dark)
        palette.fill_polygon(img, ((10, 15), (21, 15), (21, 19), (15.5, 24), (10, 19)), liq.base)
        palette.fill_polygon(img, ((10, 15), (15, 15), (15, 24), (10, 19)), liq.light)
        palette.draw_line(img, 10, 15, 10, 19, gl.spec)
    else:
        outer_pts = ((12, 12), (19, 12), (24, 18), (20, 26), (11, 26), (7, 18))
        inner_pts = ((12, 13), (19, 13), (22, 18), (19, 25), (12, 25), (9, 18))
        palette.fill_polygon(img, outer_pts, gl.base)
        palette.fill_polygon(img, inner_pts, liq.dark)
        palette.fill_polygon(img, ((11, 15), (20, 15), (22, 18), (19, 24), (12, 24), (9, 18)), liq.base)
        palette.fill_polygon(img, ((11, 15), (15, 15), (15, 24), (12, 24), (9, 18)), liq.light)
        palette.draw_line(img, 10, 18, 12, 15, liq.spec)
        palette.draw_line(img, 10, 19, 12, 23, gl.spec)
        palette.draw_hline(img, 11, 20, 26, trim.base)
        palette.draw_hline(img, 12, 16, 26, trim.spec)
    palette.set_px(img, 13, 16, (255, 255, 255, 245))
    if shield_crest:
        palette.fill_polygon(img, ((13, 17), (18, 17), (18, 20), (15.5, 23), (13, 20)), trim.light)
        palette.set_px(img, 15, 18, trim.spec)
    if rim_bright:
        _brighten_top_rim(img, RAMPS["aether"].light, only_top=False)
    img = palette.apply_outline(img, liq.outline)
    if overlay:
        img = palette.overlay_element(img, overlay, intensity=0.95)
    return img


def _draw_bottle_tonic(
    liq: MaterialRamp,
    label_ramp: MaterialRamp,
    *,
    emblem: str | None = None,
    overlay: str | None = None,
    stopper: str = "cork",
    sparkle_motes: bool = False,
) -> Image.Image:
    """강장제/비약(Tonic/Draught/Brew): 키 크고 슬림한 원통형 약병(마개/성광 변형 지원)."""
    img = palette.new_canvas()
    gl = RAMPS["glass"]
    ck = _ramp("cork")
    if stopper == "crescent_moon":
        # 달빛 비약 전용 은빛 초승달 유리 마개/헤일로! (외곽선 포함 y>=2 엄수)
        sv = RAMPS["silver"]
        palette.fill_rect(img, 12, 9, 19, 11, sv.base)
        palette.draw_hline(img, 12, 19, 9, sv.spec)
        palette.fill_circle(img, 15.5, 6.2, 3.1, sv.light)
        palette.fill_circle(img, 17.0, 5.6, 2.5, (0, 0, 0, 0))
        palette.set_px(img, 13, 5, (255, 255, 255, 255))
        palette.set_px(img, 14, 8, sv.spec)
    else:
        palette.fill_rect(img, 13, 3, 18, 6, ck.base)
        palette.draw_vline(img, 13, 3, 6, ck.light)
        palette.fill_rect(img, 12, 6, 19, 9, gl.light)
        palette.fill_rect(img, 13, 9, 18, 11, gl.base)
    # 둥근 어깨 + 슬림 원통
    palette.fill_rect(img, 10, 11, 21, 26, gl.base)
    palette.fill_rect(img, 11, 13, 20, 25, liq.dark)
    palette.fill_rect(img, 11, 14, 18, 24, liq.base)
    palette.fill_rect(img, 11, 14, 13, 23, liq.light)
    palette.draw_vline(img, 11, 12, 24, gl.spec)
    # 중앙 라벨 띠
    palette.fill_rect(img, 10, 17, 21, 22, label_ramp.base)
    palette.draw_hline(img, 10, 21, 17, label_ramp.light)
    palette.draw_hline(img, 10, 21, 22, label_ramp.dark)
    if emblem == "moon":
        # 선명한 곡선 은백 초승달
        for mx, my in ((16, 18), (15, 18), (14, 19), (14, 20), (15, 21), (16, 21)):
            palette.set_px(img, mx, my, (255, 255, 255, 255))
        palette.set_px(img, 17, 18, RAMPS["silver"].light)
        palette.set_px(img, 17, 21, RAMPS["silver"].light)
    elif emblem == "sun":
        palette.fill_circle(img, 15.5, 19.5, 1.8, RAMPS["gold"].spec)
    elif emblem == "rune":
        # 또렷한 발광 시안 다이아몬드 비전 룬 글리프
        palette.fill_diamond(img, 15.5, 19.5, 2.5, 2.2, (224, 242, 254, 255))
        palette.set_px(img, 15, 19, RAMPS["crystal"].spec)
        palette.set_px(img, 16, 19, (255, 255, 255, 255))
        palette.set_px(img, 15, 20, RAMPS["crystal"].base)
    elif emblem == "rage":
        # 불꽃 뿔 / 번개 분노 문양
        palette.fill_polygon(img, ((14, 21), (15, 18), (16, 20), (17, 18), (18, 21)), RAMPS["fire"].spec)
        palette.set_px(img, 16, 21, RAMPS["fire"].base)
    elif emblem == "feather":
        palette.draw_line(img, 13, 21, 18, 18, RAMPS["bone"].spec)
    img = palette.apply_outline(img, liq.outline)
    if sparkle_motes:
        _draw_sparkle(img, 6, 12, (240, 244, 255, 255))
        _draw_sparkle(img, 25, 10, (220, 214, 255, 255), cross=False)
        _draw_sparkle(img, 25, 18, (255, 255, 255, 255), cross=False)
    if overlay:
        img = palette.overlay_element(img, overlay, intensity=0.9)
    return img


def _draw_blade_oil(liq: MaterialRamp, overlay: str) -> Image.Image:
    """기울어진 유리 기름병 + 금속 목 칼라 + 유리광 + 떨어지는 원소 방울."""
    img = palette.new_canvas()
    gl = RAMPS["glass"]
    sv = RAMPS["iron"]
    ck = _ramp("cork")
    # 기울어진 유리 본체 (당근으로 보이지 않도록 둥근 플라스크 + 두꺼운 유리광 + 금속 칼라!)
    palette.fill_circle(img, 11.2, 20.5, 6.2, gl.dark)
    palette.fill_circle(img, 11.0, 20.2, 5.6, gl.base)
    palette.fill_circle(img, 11.0, 20.6, 4.6, liq.dark)
    palette.fill_circle(img, 10.8, 20.8, 4.0, liq.base)
    # 왼쪽 유리광 곡선
    palette.draw_line(img, 7, 18, 7, 22, gl.spec)
    palette.set_px(img, 8, 16, gl.spec)
    palette.set_px(img, 9, 19, liq.spec)
    # 기울어진 유리 목 + 금속 칼라
    palette.draw_line(img, 14, 16, 20, 10, gl.light, thickness=3)
    palette.draw_line(img, 15, 14, 18, 17, sv.light, thickness=2)
    palette.set_px(img, 15, 14, sv.spec)
    # 뾰족 주둥이 & 코르크 마개
    palette.draw_line(img, 20, 10, 23, 7, ck.base, thickness=2)
    palette.set_px(img, 21, 8, ck.light)
    # 떨어지는 원소 기름 방울!
    palette.fill_circle(img, 23.5, 13.5, 1.8, liq.base)
    palette.set_px(img, 23, 12, liq.spec)
    palette.set_px(img, 24, 15, liq.dark)
    palette.fill_circle(img, 23.5, 18.0, 1.2, liq.light)
    img = palette.apply_outline(img, sv.outline)
    img = palette.overlay_element(img, overlay, intensity=0.8)
    return img


def _field_bandage() -> Image.Image:
    img = palette.new_canvas()
    cl = RAMPS["silk"]
    rd = RAMPS["bleed"]
    # 풀려나온 붕대 꼬리
    palette.fill_polygon(img, ((12, 21), (26, 20), (27, 24), (12, 25)), cl.base)
    palette.draw_hline(img, 12, 26, 21, cl.light)
    palette.draw_hline(img, 12, 27, 24, cl.dark)
    # 두툼한 원통형 거즈 롤
    palette.fill_polygon(img, ((7, 11), (21, 8), (24, 21), (10, 24)), cl.base)
    palette.draw_line(img, 9, 10, 21, 8, cl.spec)
    palette.fill_ellipse(img, 9.5, 17.5, 3.8, 6.2, cl.dark)
    palette.fill_ellipse(img, 9.5, 17.5, 3.0, 5.2, cl.light)
    # 감긴 붕대 단면 겹줄
    palette.draw_vline(img, 9, 14, 21, cl.dark)
    palette.set_px(img, 10, 17, cl.spec)
    palette.set_px(img, 8, 16, cl.spec)
    # 선명한 붉은 십자 마크 + 어두운 테두리 대비
    palette.fill_rect(img, 16, 12, 18, 18, rd.base)
    palette.fill_rect(img, 14, 14, 20, 16, rd.base)
    palette.set_px(img, 16, 12, rd.light)
    palette.set_px(img, 14, 14, rd.light)
    palette.set_px(img, 18, 18, rd.dark)
    return palette.apply_outline(img, cl.outline)


def _salve_jar(jar_ramp: MaterialRamp, balm_ramp: MaterialRamp, *, shield: bool = False) -> Image.Image:
    img = palette.new_canvas()
    # 납작 둥근 연고 단지
    palette.fill_ellipse(img, 15.5, 22.0, 9.0, 4.2, jar_ramp.dark)
    palette.fill_rect(img, 6, 14, 25, 22, jar_ramp.base)
    palette.fill_rect(img, 6, 14, 12, 22, jar_ramp.light)
    palette.fill_rect(img, 20, 14, 25, 22, jar_ramp.dark)
    # 안쪽 연고 크림 노출 띠
    palette.fill_ellipse(img, 15.5, 13.8, 8.8, 3.0, balm_ramp.base)
    palette.fill_ellipse(img, 14.0, 13.2, 5.2, 1.5, balm_ramp.spec)
    # 뚜껑(열려 살짝 위로 떠 있거나 덮인 금속 뚜껑)
    lid_r = RAMPS["bronze"] if shield else _ramp("cork")
    palette.fill_ellipse(img, 15.5, 10.5, 8.8, 3.2, lid_r.base)
    palette.fill_ellipse(img, 14.2, 9.4, 5.6, 1.8, lid_r.light)
    palette.set_px(img, 12, 9, lid_r.spec)
    # 전면 마크
    if shield:
        palette.fill_polygon(img, ((13, 17), (18, 17), (18, 20), (15.5, 22), (13, 20)), balm_ramp.light)
    else:
        palette.draw_hline(img, 13, 18, 19, balm_ramp.spec)
        palette.draw_vline(img, 15, 17, 21, balm_ramp.spec)
    return palette.apply_outline(img, jar_ramp.outline)


def _recall_scroll() -> Image.Image:
    img = palette.new_canvas()
    pr = RAMPS["parchment"]
    wd = RAMPS["wood"]
    cy = RAMPS["crystal"]
    # 대각선 양피지 두루마리 몸통
    palette.fill_polygon(img, ((5, 19), (19, 5), (26, 12), (12, 26)), pr.base)
    palette.fill_polygon(img, ((6, 19), (19, 6), (22, 9), (9, 22)), pr.light)
    palette.draw_line(img, 8, 18, 18, 8, pr.spec)
    # 위/아래 나무 축 말단
    palette.fill_ellipse(img, 23.0, 8.5, 3.6, 2.2, wd.base)
    palette.fill_ellipse(img, 8.5, 23.0, 3.6, 2.2, wd.dark)
    palette.set_px(img, 22, 7, wd.light)
    # 시안 리본 + 빛나는 마법 왁스 인장
    palette.draw_line(img, 11, 13, 18, 20, cy.base, thickness=2)
    palette.draw_line(img, 13, 15, 17, 19, cy.light)
    palette.fill_circle(img, 15.5, 15.5, 3.2, cy.dark)
    palette.fill_circle(img, 15.2, 15.2, 2.6, cy.base)
    palette.set_px(img, 14, 14, cy.spec)
    _draw_sparkle(img, 23, 18, cy.spec)
    return palette.apply_outline(img, pr.outline)


# ---------------------------------------------------------------------------
# C1. 스킬 비전서 9종 (3/4 하드커버 + 고유 표지 색 + 미니 스킬 엠블럼)
# ---------------------------------------------------------------------------


def _draw_tome(
    cover: MaterialRamp,
    clasp: MaterialRamp,
    emblem_fn: Callable[[Image.Image], None],
    *,
    rim_bright: bool = False,
) -> Image.Image:
    """3/4 각도 양장 비전서 템플릿."""
    img = palette.new_canvas()
    pg = RAMPS["parchment"]
    # 뒷표지 및 하단 두꺼운 페이지 묶음
    palette.fill_polygon(img, ((6, 23), (12, 27), (26, 22), (24, 17)), pg.dark)
    palette.fill_polygon(img, ((7, 22), (12, 25), (25, 20), (24, 17)), pg.light)
    for y_off in (0, 2):
        palette.draw_line(img, 12, 24 - y_off, 25, 19 - y_off, pg.dark)
    # 책등(좌측 두꺼운 스파인)
    palette.fill_polygon(img, ((4, 11), (10, 24), (13, 22), (7, 9)), cover.dark)
    palette.draw_line(img, 5, 12, 10, 23, cover.light)
    # 앞표지
    palette.fill_polygon(img, ((7, 9), (20, 4), (26, 17), (13, 22)), cover.base)
    palette.fill_polygon(img, ((8, 9), (19, 5), (22, 12), (11, 16)), cover.light)
    palette.draw_line(img, 8, 9, 20, 4, cover.spec)
    # 금속 모서리 장식 + 버클 걸쇠
    palette.fill_rect(img, 18, 4, 20, 6, clasp.light)
    palette.fill_rect(img, 24, 15, 26, 17, clasp.base)
    palette.fill_rect(img, 21, 10, 25, 13, clasp.base)
    palette.set_px(img, 22, 11, clasp.spec)
    # 표지 고유 엠블럼
    emblem_fn(img)
    if rim_bright:
        _brighten_top_rim(img, cover.spec, only_top=False)
    return palette.apply_outline(img, cover.outline)


def _emb_shield_bash(img: Image.Image) -> None:
    gd = RAMPS["gold"]
    palette.fill_polygon(img, ((12, 8), (20, 8), (20, 14), (16, 18), (12, 14)), RAMPS["bronze"].outline)
    palette.fill_polygon(img, ((13, 9), (19, 9), (19, 13), (16, 17), (13, 13)), gd.light)
    palette.set_px(img, 15, 11, gd.spec)
    palette.draw_line(img, 11, 16, 13, 14, (255, 248, 210, 255))


def _emb_berserk_roar(img: Image.Image) -> None:
    """광전사의 포효: 어두운 배경 위 선명한 뿔 달린 포효 해골 + 송곳니 + 황금 음파 호."""
    bk = RAMPS["blood"].outline
    bn = RAMPS["bone"]
    gd = RAMPS["gold"]
    # 어두운 받침 실루엣 (표지 붉은 바탕에서 해골과 송곳니가 뭉개지지 않게 분리)
    palette.fill_ellipse(img, 15.0, 12.2, 4.2, 3.6, bk)
    palette.fill_rect(img, 12, 13, 18, 17, bk)
    # 굽은 상아 뿔 1쌍
    palette.draw_line(img, 12, 9, 10, 7, bn.spec)
    palette.set_px(img, 11, 9, bn.light)
    palette.draw_line(img, 18, 9, 19, 6, bn.spec)
    palette.set_px(img, 18, 8, bn.light)
    # 해골 두개골 & 광대뼈
    palette.fill_ellipse(img, 15.0, 11.4, 3.2, 2.3, bn.base)
    palette.draw_hline(img, 13, 17, 9, bn.spec)
    palette.set_px(img, 13, 10, bn.spec)
    # 깊고 매서운 눈구멍 & 코
    palette.set_px(img, 13, 11, bk)
    palette.set_px(img, 14, 11, bk)
    palette.set_px(img, 16, 11, bk)
    palette.set_px(img, 17, 11, bk)
    palette.set_px(img, 15, 12, bk)
    # 크게 벌린 어두운 입 안 + 선명한 상하 송곳니
    palette.fill_rect(img, 13, 13, 17, 16, bk)
    palette.set_px(img, 13, 13, (255, 252, 240, 255))
    palette.set_px(img, 17, 13, (255, 252, 240, 255))
    palette.set_px(img, 14, 16, bn.light)
    palette.set_px(img, 16, 16, bn.light)
    palette.draw_hline(img, 13, 17, 17, bn.dark)
    # 좌/우 포효 충격파 호 (버클 걸쇠 x=21..25와 충돌 없이 배치!)
    palette.set_px(img, 19, 11, gd.spec)
    palette.set_px(img, 20, 13, gd.spec)
    palette.set_px(img, 19, 15, gd.light)
    palette.set_px(img, 10, 11, gd.light)
    palette.set_px(img, 10, 14, gd.spec)


def _emb_venom_rain(img: Image.Image) -> None:
    ps = RAMPS["poison"]
    for bx, by in ((13, 10), (17, 9), (14, 15), (19, 13)):
        palette.set_px(img, bx, by, ps.outline)
        palette.set_px(img, bx - 1, by + 1, ps.outline)
        palette.draw_line(img, bx, by - 1, bx - 1, by + 1, ps.spec)
        palette.set_px(img, bx - 1, by + 2, ps.light)


def _emb_shadow_step(img: Image.Image) -> None:
    sv = RAMPS["silver"]
    palette.fill_circle(img, 16, 12, 3.0, sv.light)
    palette.fill_circle(img, 17.5, 11.5, 2.4, RAMPS["shadow"].base)
    palette.draw_line(img, 11, 16, 15, 15, RAMPS["aether"].spec)
    palette.draw_line(img, 10, 14, 13, 13, sv.spec)


def _emb_grappling_hook(img: Image.Image) -> None:
    sv = RAMPS["silver"]
    palette.draw_line(img, 12, 16, 19, 9, sv.spec)
    palette.draw_line(img, 15, 9, 19, 9, sv.spec)
    palette.draw_line(img, 19, 9, 19, 13, sv.light)
    palette.set_px(img, 14, 10, sv.spec)
    palette.set_px(img, 18, 14, sv.light)


def _emb_hunters_mark(img: Image.Image) -> None:
    lt = RAMPS["gold"]
    palette.fill_circle(img, 16, 12, 3.2, RAMPS["blood"].outline)
    palette.draw_line(img, 12, 12, 20, 12, lt.spec)
    palette.draw_line(img, 16, 8, 16, 16, lt.spec)
    palette.fill_circle(img, 16, 12, 1.4, (255, 255, 255, 255))


def _emb_chain_lightning(img: Image.Image) -> None:
    lt = RAMPS["lightning"]
    palette.draw_line(img, 18, 8, 14, 12, lt.spec)
    palette.draw_line(img, 14, 12, 18, 12, lt.spec)
    palette.draw_line(img, 18, 12, 14, 17, lt.light)


def _emb_meteor_strike(img: Image.Image) -> None:
    fr = RAMPS["fire"]
    # 대비되는 검은 운석 외곽 + 타오르는 흰-노랑 꼬리
    palette.fill_circle(img, 14.0, 14.5, 3.2, _ramp("char_dark").outline)
    palette.fill_circle(img, 14.0, 14.5, 2.2, fr.spec)
    palette.set_px(img, 13, 14, (255, 255, 240, 255))
    palette.draw_line(img, 16, 12, 20, 8, (255, 250, 195, 255))
    palette.draw_line(img, 15, 11, 18, 7, fr.light)


def _emb_crystal_aegis(img: Image.Image) -> None:
    cr = RAMPS["crystal"]
    palette.fill_diamond(img, 16, 12.5, 3.2, 4.0, cr.base)
    palette.fill_diamond(img, 15.5, 12.0, 1.8, 2.5, cr.spec)


# ---------------------------------------------------------------------------
# C2. 희귀 보스 미끼 5종 (고유 랜드마크 유물)
# ---------------------------------------------------------------------------


def _lure_golden_slime_king() -> Image.Image:
    img = palette.new_canvas()
    gd = RAMPS["gold"]
    # 말랑한 황금 젤리 왕
    palette.fill_ellipse(img, 15.5, 20.5, 10.2, 6.8, gd.dark)
    palette.fill_ellipse(img, 15.2, 19.5, 9.6, 6.4, gd.base)
    palette.fill_ellipse(img, 12.8, 17.5, 4.8, 3.0, gd.light)
    palette.set_px(img, 11, 16, (255, 255, 255, 255))
    # 반짝이는 두 눈
    palette.fill_rect(img, 11, 20, 12, 22, gd.outline)
    palette.fill_rect(img, 18, 20, 19, 22, gd.outline)
    palette.set_px(img, 11, 20, (255, 255, 255, 255))
    palette.set_px(img, 18, 20, (255, 255, 255, 255))
    # 왕관
    palette.fill_polygon(img, ((9, 13), (9, 7), (12, 10), (15.5, 5), (19, 10), (22, 7), (22, 13)), gd.base)
    palette.draw_hline(img, 9, 22, 13, gd.light)
    palette.set_px(img, 15, 5, gd.spec)
    palette.set_px(img, 15, 11, RAMPS["ruby"].light)
    palette.set_px(img, 11, 11, RAMPS["crystal"].spec)
    palette.set_px(img, 19, 11, RAMPS["crystal"].spec)
    _draw_sparkle(img, 25, 10, gd.spec)
    return palette.apply_outline(img, gd.outline)


def _lure_midnight_reaper() -> Image.Image:
    """혈월의 종: 흑철 손잡이 + 진홍 종 + 선명한 초승달 문양."""
    img = palette.new_canvas()
    bl = RAMPS["blood"]
    ir = RAMPS["steel_dark"]
    # 손잡이 고리
    palette.fill_circle(img, 15.5, 5.5, 2.2, ir.light)
    palette.fill_rect(img, 14, 7, 17, 11, ir.base)
    # 종 몸체
    palette.fill_polygon(img, ((11, 10), (20, 10), (24, 23), (7, 23)), bl.dark)
    palette.fill_polygon(img, ((12, 10), (19, 10), (22, 22), (9, 22)), bl.base)
    palette.fill_polygon(img, ((12, 11), (15, 11), (12, 22), (9, 22)), bl.light)
    palette.draw_hline(img, 6, 25, 23, RAMPS["gold"].base)
    palette.draw_hline(img, 6, 15, 23, RAMPS["gold"].spec)
    # 추(클랩퍼)
    palette.fill_circle(img, 15.5, 25.2, 2.2, RAMPS["gold"].light)
    # 선명한 C자형 혈월 초승달 (내부 어두운 원형 각인 위)
    palette.fill_circle(img, 15.5, 16.5, 4.0, bl.outline)
    for mx, my in (
        (16, 13), (15, 13), (14, 14), (13, 15), (13, 16), (13, 17), (14, 18), (15, 19), (16, 19),
    ):
        palette.set_px(img, mx, my, RAMPS["ruby"].spec)
    for mx, my in ((14, 15), (14, 16), (14, 17)):
        palette.set_px(img, mx, my, RAMPS["gold"].spec)
    _brighten_top_rim(img, RAMPS["ruby"].spec, only_top=True)
    return palette.apply_outline(img, bl.outline)


def _lure_frostwyrm_drake() -> Image.Image:
    """서리 용뿔 나팔: 뾰족하게 굽은 빙설 드래곤 뿔 + 뿔 안에 밀착된 빙철 밴드."""
    img = palette.new_canvas()
    fi = RAMPS["frost_iron"]
    ic = RAMPS["ice"]
    # 굽은 뿔 곡선 픽셀 기록 (밴드를 몸체 안에만 마스킹!)
    for i in range(22):
        t = i / 21.0
        px = 6.0 + t * 16.0
        py = 21.5 - math.sin(t * math.pi * 0.72) * 10.5 - t * 2.0
        rad = 0.9 + t * 4.2
        col_band = 0.28 <= t <= 0.38 or 0.62 <= t <= 0.72
        if col_band:
            palette.fill_circle(img, px, py, rad + 0.3, fi.dark)
            palette.fill_circle(img, px - 0.5, py - 0.6, max(0.8, rad * 0.65), fi.spec)
        else:
            palette.fill_circle(img, px, py, rad, ic.dark)
            palette.fill_circle(img, px - 0.5, py - 0.6, max(0.8, rad * 0.72), ic.base)
            palette.fill_circle(img, px - 1.0, py - 1.2, max(0.4, rad * 0.38), ic.light)
    # 뿔 나팔 입구 속 어둠 + 서리광 테두리
    palette.fill_ellipse(img, 22.8, 12.2, 2.8, 4.9, fi.light)
    palette.fill_ellipse(img, 22.6, 12.2, 2.0, 3.8, ic.outline)
    palette.fill_ellipse(img, 22.2, 12.2, 1.2, 2.5, ic.dark)
    palette.set_px(img, 6, 21, ic.spec)
    _draw_sparkle(img, 24, 5, ic.spec)
    _draw_sparkle(img, 10, 10, ic.spec)
    return palette.apply_outline(img, ic.outline)


def _lure_volcanic_behemoth() -> Image.Image:
    """용암 심장 미끼: 균열진 흑요석 심장 속 선명한 백열 마그마 맥동 + 선명한 보라 림."""
    img = palette.new_canvas()
    ob = RAMPS["obsidian"]
    fr = RAMPS["fire"]
    # 둥근 하트형 흑요석 덩어리
    palette.fill_circle(img, 11.8, 12.5, 5.4, ob.base)
    palette.fill_circle(img, 19.2, 12.5, 5.4, ob.dark)
    palette.fill_polygon(img, ((7, 14), (24, 14), (15.5, 26)), ob.base)
    palette.fill_polygon(img, ((8, 14), (15, 14), (15, 25)), ob.light)
    # 굵고 뜨거운 마그마 균열(주황 외곽 -> 노랑 -> 백열 코어)
    palette.draw_line(img, 15, 9, 14, 14, fr.dark, thickness=3)
    palette.draw_line(img, 14, 14, 17, 18, fr.dark, thickness=3)
    palette.draw_line(img, 17, 18, 15, 23, fr.dark, thickness=2)
    palette.draw_line(img, 15, 9, 14, 14, fr.base, thickness=2)
    palette.draw_line(img, 14, 14, 17, 18, fr.base, thickness=2)
    palette.draw_line(img, 17, 18, 15, 23, fr.light)
    palette.draw_line(img, 14, 14, 9, 16, fr.base, thickness=2)
    palette.draw_line(img, 14, 14, 9, 16, fr.spec)
    palette.draw_line(img, 17, 17, 22, 14, fr.base, thickness=2)
    palette.draw_line(img, 17, 17, 22, 14, fr.spec)
    palette.fill_circle(img, 15.0, 15.2, 1.5, fr.spec)
    palette.set_px(img, 15, 15, (255, 255, 230, 255))
    palette.set_px(img, 14, 14, (255, 255, 210, 255))
    _brighten_top_rim(img, ob.spec, only_top=False)
    # 심장 위 작은 불티 2개
    palette.set_px(img, 14, 6, fr.spec)
    palette.set_px(img, 20, 5, fr.light)
    return palette.apply_outline(img, ob.outline)


def _lure_void_architect() -> Image.Image:
    """차원 나침반: 떠 있는 기하학 고리 + 밝은 시안-라벤더 바늘 (저휘도 보라 림 강조!)."""
    img = palette.new_canvas()
    vr = RAMPS["void"]
    cr = RAMPS["crystal"]
    ae = RAMPS["aether"]
    # 외곽 8각/다이아몬드 나침반 테두리
    palette.fill_diamond(img, 15.5, 15.5, 10.6, 10.6, vr.light)
    palette.fill_diamond(img, 15.5, 15.5, 8.8, 8.8, vr.dark)
    palette.fill_circle(img, 15.5, 15.5, 6.8, vr.outline)
    palette.fill_circle(img, 15.5, 15.5, 5.4, vr.base)
    # 밝은 회전 나침반 바늘(시안 + 라벤더)
    palette.fill_polygon(img, ((15.5, 7), (17.8, 15.5), (15.5, 16.5), (13.2, 15.5)), cr.spec)
    palette.fill_polygon(img, ((15.5, 24), (17.8, 15.5), (15.5, 14.5), (13.2, 15.5)), ae.light)
    palette.fill_circle(img, 15.5, 15.5, 1.8, (255, 255, 255, 255))
    # 4방 궤도 핀
    for px, py in ((5, 15), (26, 15), (15, 4), (15, 27)):
        palette.set_px(img, px, py, cr.spec)
    _brighten_top_rim(img, ae.spec, only_top=False)
    _draw_sparkle(img, 24, 7, cr.spec)
    return palette.apply_outline(img, vr.outline)


# ---------------------------------------------------------------------------
# C3. 특수 화살 6종 (좌하 깃털 → 우상 화살촉 45° 대각선)
# ---------------------------------------------------------------------------


def _draw_arrow(
    shaft: MaterialRamp,
    feather: MaterialRamp,
    tip: MaterialRamp,
    *,
    overlay: str | None = None,
    big_crystal: bool = False,
) -> Image.Image:
    img = palette.new_canvas()
    # 깃털(좌하단)
    palette.fill_polygon(img, ((5, 21), (10, 17), (11, 20), (7, 24)), feather.light)
    palette.fill_polygon(img, ((8, 25), (12, 21), (14, 22), (10, 27)), feather.base)
    palette.draw_line(img, 6, 22, 10, 18, feather.spec)
    # 화살대(45°)
    palette.draw_line(img, 7, 24, 21, 10, shaft.base, thickness=2)
    palette.draw_line(img, 7, 23, 20, 10, shaft.light)
    # 화살촉(우상단)
    if big_crystal:
        palette.fill_polygon(img, ((19, 8), (27, 4), (23, 12), (20, 11)), tip.base)
        palette.draw_line(img, 20, 8, 26, 5, tip.spec)
        palette.set_px(img, 22, 10, tip.light)
    else:
        palette.fill_polygon(img, ((19, 8), (26, 5), (23, 12)), tip.base)
        palette.draw_line(img, 20, 9, 25, 6, tip.spec)
        palette.draw_line(img, 20, 11, 23, 12, tip.dark)
    img = palette.apply_outline(img, tip.outline)
    if overlay:
        img = palette.overlay_element(img, overlay, intensity=0.95)
    return img


# ---------------------------------------------------------------------------
# C4. 폭탄 / 구슬 4종
# ---------------------------------------------------------------------------


def _smoke_bomb() -> Image.Image:
    img = palette.new_canvas()
    st = RAMPS["steel_dark"]
    sm = _ramp("smoke_puff")
    # 자연스럽게 피어오르는 연기 리본 + 뭉게구름
    palette.fill_circle(img, 20.0, 9.5, 2.8, sm.dark)
    palette.fill_circle(img, 22.5, 7.5, 3.3, sm.base)
    palette.fill_circle(img, 25.0, 9.5, 2.5, sm.light)
    palette.fill_circle(img, 18.8, 7.2, 2.2, sm.light)
    palette.set_px(img, 21, 5, sm.spec)
    palette.set_px(img, 24, 8, sm.spec)
    palette.set_px(img, 18, 6, sm.spec)
    # 심지
    palette.draw_line(img, 15, 12, 18, 9, _ramp("rope").light)
    # 쇠구슬 폭탄 본체 + 밝은 림 강조
    palette.fill_circle(img, 13.5, 19.5, 7.4, st.dark)
    palette.fill_circle(img, 13.2, 19.0, 6.8, st.base)
    palette.fill_circle(img, 11.0, 16.8, 3.6, st.light)
    palette.fill_circle(img, 10.2, 15.8, 1.5, (235, 242, 252, 255))
    # 중앙 띠 + 상단 마개
    palette.fill_rect(img, 11, 11, 16, 13, RAMPS["iron"].light)
    palette.draw_hline(img, 7, 20, 19, RAMPS["iron"].dark)
    palette.draw_hline(img, 8, 15, 19, RAMPS["iron"].spec)
    _brighten_top_rim(img, (215, 226, 242, 255), only_top=True)
    return palette.apply_outline(img, st.outline)


def _frost_bomb() -> Image.Image:
    img = palette.new_canvas()
    ic = RAMPS["ice"]
    fi = RAMPS["frost_iron"]
    # 각진 얼음 크리스탈 폭탄
    palette.fill_diamond(img, 15.5, 17.5, 8.8, 8.8, ic.dark)
    palette.fill_diamond(img, 15.2, 17.0, 8.0, 8.0, ic.base)
    palette.fill_polygon(img, ((15.5, 9), (8, 17), (15.5, 17)), ic.light)
    palette.fill_polygon(img, ((15.5, 10), (11, 16), (15.5, 16)), ic.spec)
    # 빙철 십자 밴드 & 상단 핀
    palette.draw_hline(img, 9, 22, 17, fi.dark)
    palette.draw_vline(img, 15, 10, 25, fi.light)
    palette.fill_rect(img, 13, 6, 18, 9, fi.base)
    palette.set_px(img, 14, 6, fi.spec)
    img = palette.apply_outline(img, ic.outline)
    return palette.overlay_element(img, "frost", intensity=1.0)


def _fire_bomb() -> Image.Image:
    img = palette.new_canvas()
    st = _ramp("iron_charcoal")
    fr = RAMPS["fire"]
    # 불붙은 곡선 심지 + 큰 화염 혀
    palette.draw_line(img, 15, 12, 19, 7, _ramp("rope").light, thickness=2)
    palette.fill_polygon(img, ((20, 9), (22, 3), (25, 8), (22, 10)), fr.base)
    palette.fill_circle(img, 22.0, 7.2, 2.0, fr.spec)
    # 구형 흑철 수류탄 본체 + 하단 주황 반사광
    palette.fill_circle(img, 13.8, 19.2, 7.8, st.dark)
    palette.fill_circle(img, 13.6, 18.8, 7.2, st.base)
    palette.fill_circle(img, 11.2, 16.5, 3.4, st.light)
    palette.set_px(img, 10, 15, (238, 240, 252, 255))
    palette.draw_hline(img, 7, 21, 19, fr.base)
    palette.draw_hline(img, 8, 16, 19, fr.light)
    palette.draw_line(img, 17, 23, 20, 20, fr.dark)
    palette.fill_rect(img, 12, 11, 17, 13, RAMPS["copper"].light)
    _brighten_top_rim(img, (215, 222, 242, 255), only_top=True)
    img = palette.apply_outline(img, st.outline)
    return palette.overlay_element(img, "fire", intensity=0.85)


def _shock_orb() -> Image.Image:
    img = palette.new_canvas()
    lt = RAMPS["lightning"]
    sv = RAMPS["silver"]
    # 좌우 곡선 테슬라 코일 고리/클램프
    palette.draw_line(img, 7, 12, 7, 20, sv.base, thickness=2)
    palette.draw_line(img, 24, 12, 24, 20, sv.dark, thickness=2)
    palette.set_px(img, 7, 12, sv.spec)
    # 구형 전기 코어
    palette.fill_circle(img, 15.5, 16.0, 8.2, lt.dark)
    palette.fill_circle(img, 15.2, 15.5, 7.4, lt.base)
    palette.fill_circle(img, 14.0, 14.0, 5.2, lt.light)
    palette.fill_circle(img, 13.2, 13.0, 2.8, (255, 255, 255, 255))
    # 감아 도는 푸른백색 전기 아크
    palette.draw_line(img, 8, 15, 13, 12, RAMPS["ice"].spec)
    palette.draw_line(img, 13, 12, 16, 17, (255, 255, 255, 255))
    palette.draw_line(img, 16, 17, 22, 14, RAMPS["ice"].spec)
    palette.draw_line(img, 11, 20, 18, 22, RAMPS["ice"].light)
    img = palette.apply_outline(img, lt.outline)
    return palette.overlay_element(img, "lightning", intensity=1.0)


# ---------------------------------------------------------------------------
# 111종 매핑 빌더 & 엔트리포인트
# ---------------------------------------------------------------------------


def _build_all_icons() -> dict[str, Image.Image]:
    icons: dict[str, Image.Image] = {}

    # === 3.1 음식 / 작물 / 어종 (55) ===
    icons["item:carrot"] = _carrot(roasted=False)
    icons["item:roasted_carrot"] = _carrot(roasted=True)
    icons["item:potato"] = _potato(baked=False)
    icons["item:baked_potato"] = _potato(baked=True)
    icons["item:pumpkin"] = _pumpkin(roasted=False)
    icons["item:roasted_pumpkin"] = _pumpkin(roasted=True)
    icons["item:frostberry"] = _berry_cluster(_ramp("frostberry"), _ramp("frost_leaf"), frost=True)
    icons["item:crystal_herb"] = _crystal_herb()
    icons["item:berry"] = _berry_cluster(RAMPS["berry"], RAMPS["grass"])
    icons["item:cooked_berry"] = _berry_cluster(RAMPS["berry"], RAMPS["grass"], cooked=True)
    icons["item:raw_meat"] = _meat_chop(cooked=False)
    icons["item:cooked_meat"] = _meat_chop(cooked=True)
    icons["item:ration"] = _ration()
    icons["item:trail_mix"] = _trail_mix()
    icons["item:sunleaf_jerky"] = _sunleaf_jerky()

    # 어종 원물 (9)
    icons["item:raw_fish"] = _draw_fish_base(_ramp("fish_blue"), belly_rgba=RAMPS["ice"].spec)
    icons["item:river_trout"] = _draw_fish_base(
        _ramp("trout"),
        belly_rgba=_ramp("plate_white").light,
        rx=9.2,
        ry=3.9,
        spots=((13, 14, _ramp("salmon").base), (16, 15, _ramp("trout").dark), (18, 17, _ramp("salmon").light)),
    )
    icons["item:forest_carp"] = _draw_fish_base(
        _ramp("carp_olive"),
        fin_ramp=RAMPS["copper"],
        belly_rgba=_ramp("butter").light,
        rx=8.4,
        ry=5.4,
        scales=True,
    )
    icons["item:golden_crucian"] = _draw_fish_base(
        RAMPS["gold"],
        belly_rgba=RAMPS["gold"].spec,
        rx=7.6,
        ry=5.8,
        tail_spread=6,
        scales=True,
    )
    icons["item:glacier_salmon"] = _draw_fish_base(
        _ramp("salmon"),
        fin_ramp=_ramp("frost_cod"),
        belly_rgba=RAMPS["ice"].light,
        rx=9.0,
        ry=4.2,
        hook_jaw=True,
        spots=((14, 13, _ramp("salmon").dark), (17, 15, _ramp("salmon").dark), (19, 17, _ramp("salmon").dark)),
    )
    icons["item:frost_cod"] = _draw_fish_base(
        _ramp("frost_cod"),
        belly_rgba=(240, 249, 255, 255),
        rx=8.8,
        ry=5.0,
        tail_spread=3,
        spots=((13, 14, RAMPS["ice"].spec), (16, 16, RAMPS["ice"].spec), (19, 18, RAMPS["ice"].light)),
    )
    icons["item:crystal_eel"] = _crystal_eel(skewer=False)
    icons["item:night_catfish"] = _draw_fish_base(
        _ramp("catfish"),
        belly_rgba=_ramp("catfish").light,
        rx=8.8,
        ry=4.7,
        whiskers=True,
        rim_top=_ramp("catfish").spec,
        eye_col=RAMPS["gold"].spec,
    )
    icons["item:void_koi"] = _void_koi()

    # 제빵 / 파이 / 케이크 (5)
    icons["item:bread"] = _bread()
    icons["item:pumpkin_pie"] = _pumpkin_pie()
    icons["item:frostberry_tart"] = _frostberry_tart()
    icons["item:spiced_meat_pie"] = _spiced_meat_pie()
    icons["item:honey_berry_cake"] = _honey_berry_cake()

    # 고기 & 생선 요리 접시/꼬치 (10)
    icons["item:boar_steak"] = _boar_steak()
    icons["item:mountain_hunter_roast"] = _mountain_hunter_roast()
    icons["item:seared_salmon"] = _seared_salmon()
    icons["item:cooked_fish"] = _cooked_fish()
    icons["item:grilled_trout"] = _grilled_trout()
    icons["item:steamed_carp"] = _fish_dish_on_plate(
        _ramp("carp_olive"),
        RAMPS["wood"],
        cooked_marks=False,
        garnish_col=_ramp("butter").spec,
    )
    icons["item:golden_crucian_feast"] = _fish_dish_on_plate(
        RAMPS["gold"],
        _ramp("plate_blue"),
        gold_rim=True,
        cooked_marks=False,
        garnish_col=RAMPS["berry"].light,
        sparkle=True,
    )
    icons["item:smoked_catfish"] = _fish_dish_on_plate(
        _ramp("catfish_smoked"),
        RAMPS["wood"],
        cooked_marks=True,
        garnish_col=_ramp("lemon").light,
        rim_top=_ramp("catfish_smoked").spec,
    )
    icons["item:void_koi_sashimi"] = _void_koi_sashimi()
    icons["item:crystal_eel_skewer"] = _crystal_eel(skewer=True)
    icons["item:fishermans_platter"] = _fishermans_platter()

    # 스튜 / 수프 / 매시 / 샐러드 / 샤베트 (10)
    icons["item:hearty_stew"] = _draw_soup_icon(
        _ramp("terracotta"),
        _ramp("stew_brown"),
        chunks=(
            (-4, -1, _ramp("carrot").light),
            (2, -1, RAMPS["cooked_meat"].base),
            (-1, 1, _ramp("potato").light),
            (3, 1, RAMPS["grass"].light),
        ),
        spoon=True,
    )
    icons["item:carrot_soup"] = _draw_soup_icon(
        _ramp("plate_white"),
        _ramp("carrot"),
        swirl=True,
        chunks=((-1, -1, RAMPS["grass"].light),),
        spoon=True,
    )
    icons["item:potato_mash"] = _draw_soup_icon(
        _ramp("bowl_dark"),
        _ramp("cream"),
        chunks=((0, -2, _ramp("butter").light), (-3, 0, RAMPS["grass"].base), (2, 0, RAMPS["grass"].light)),
        pile=True,
        steam=True,
    )
    icons["item:frost_cod_chowder"] = _draw_soup_icon(
        _ramp("plate_blue"),
        _ramp("chowder"),
        rim_accent=RAMPS["ice"],
        chunks=((-3, 0, _ramp("frost_cod").light), (3, -1, RAMPS["herb"].light), (1, 1, RAMPS["herb"].base)),
        butter_pat=True,
        cracker=True,
        sparkle=(24, 9, RAMPS["ice"].spec),
    )
    icons["item:forest_mushroom_stew"] = _draw_soup_icon(
        RAMPS["wood"],
        _ramp("mushroom_purple"),
        chunks=(
            (-4, -1, _ramp("mushroom_purple").spec),
            (1, -1, RAMPS["rune"].light),
            (3, 1, RAMPS["grass"].light),
        ),
    )
    icons["item:moonshroom_risotto"] = _draw_soup_icon(
        _ramp("bowl_dark"),
        _ramp("risotto"),
        rim_accent=RAMPS["silver"],
        chunks=((-3, 0, RAMPS["aether"].spec), (1, -1, RAMPS["rune"].spec), (3, 0, RAMPS["silver"].spec)),
        sparkle=(23, 8, RAMPS["aether"].spec),
    )
    icons["item:bloodthorn_tonic_soup"] = _draw_soup_icon(
        _ramp("bowl_dark"),
        RAMPS["blood"],
        rim_accent=RAMPS["ruby"],
        chunks=((-3, 0, RAMPS["ruby"].spec), (2, -1, RAMPS["herb"].base), (1, 1, RAMPS["ruby"].light)),
    )
    icons["item:glacier_fish_stew"] = _draw_soup_icon(
        _ramp("bowl_dark"),
        _ramp("glacier_broth"),
        rim_accent=RAMPS["silver"],
        chunks=((-2, 1, _ramp("plate_white").spec), (2, 0, _ramp("carrot").light), (0, 2, RAMPS["herb"].light)),
        spoon=True,
        fish_tail=True,
        sparkle=(7, 9, RAMPS["ice"].spec),
    )
    icons["item:meadow_salad"] = _draw_soup_icon(
        RAMPS["wood"],
        _ramp("lettuce"),
        chunks=(
            (-4, -1, RAMPS["berry"].light),
            (2, -1, _ramp("carrot").light),
            (-1, 1, _ramp("butter").spec),
            (4, 1, RAMPS["berry"].base),
        ),
        pile=True,
        steam=False,
    )
    icons["item:frostmint_sorbet"] = _frostmint_sorbet()

    # 잼 / 차 / 과즙 / 대연회 (5)
    icons["item:berry_jam"] = _berry_jam()
    icons["item:crystal_herb_tea"] = _crystal_herb_tea()
    icons["item:starflower_nectar"] = _starflower_nectar()
    icons["item:crystal_banquet"] = _crystal_banquet()
    icons["item:frontier_grand_feast"] = _frontier_grand_feast()

    # === 3.2 물약 / 영약 / 강장제 / 기름 / 연고 / 붕대 / 두루마리 (32) ===
    icons["item:hp_potion"] = _draw_bottle_standard(_ramp("ruby_liq"), emblem="plus")
    icons["item:stamina_potion"] = _draw_bottle_standard(_ramp("emerald_liq"))

    icons["item:greater_hp_potion"] = _draw_bottle_greater(_ramp("crimson_liq"), RAMPS["gold"])
    icons["item:greater_stamina_potion"] = _draw_bottle_greater(_ramp("emerald_liq"), RAMPS["silver"])
    icons["item:antidote_flask"] = _draw_bottle_greater(_ramp("lime_liq"), RAMPS["silver"], leaf_tag=True)

    icons["item:supreme_hp_potion"] = _draw_bottle_elixir(_ramp("crimson_liq"), RAMPS["gold"], shape="royal_round", overlay="holy")
    icons["item:supreme_stamina_potion"] = _draw_bottle_elixir(_ramp("emerald_liq"), RAMPS["silver"], shape="royal_round", overlay="nature")
    icons["item:power_elixir"] = _draw_bottle_elixir(RAMPS["aether"], RAMPS["gold"], shape="diamond", overlay="aether")
    icons["item:purifying_elixir"] = _draw_bottle_elixir(RAMPS["emerald"], RAMPS["silver"], shape="teardrop", overlay="holy")
    icons["item:haste_elixir"] = _draw_bottle_elixir(RAMPS["amber"], RAMPS["gold"], shape="diamond", winged=True, overlay="lightning")
    icons["item:iron_skin_elixir"] = _draw_bottle_elixir(RAMPS["iron"], RAMPS["silver"], shape="shield", winged=False, shield_crest=True)
    icons["item:aegis_elixir"] = _draw_bottle_elixir(_ramp("indigo_liq"), RAMPS["gold"], shape="shield", shield_crest=True, overlay="rune")
    icons["item:starlight_elixir"] = _draw_bottle_elixir(RAMPS["gold"], RAMPS["holy"], shape="diamond", winged=True, star_cap=True, overlay="holy")
    icons["item:blood_fury_elixir"] = _draw_bottle_elixir(RAMPS["blood"], RAMPS["iron"], shape="gothic", overlay="bleed")
    icons["item:void_elixir"] = _draw_bottle_elixir(RAMPS["void"], RAMPS["aether"], shape="diamond", winged=True, rim_bright=True, overlay="void")

    icons["item:berserker_brew"] = _draw_bottle_tonic(_ramp("crimson_liq"), RAMPS["steel_dark"], emblem="rage")
    icons["item:frost_resist_tonic"] = _draw_bottle_tonic(RAMPS["ice"], RAMPS["frost_iron"], overlay="frost")
    icons["item:flame_resist_tonic"] = _draw_bottle_tonic(RAMPS["fire"], RAMPS["bronze"], overlay="fire")
    icons["item:venom_resist_tonic"] = _draw_bottle_tonic(_ramp("lime_liq"), RAMPS["herb"], overlay="poison")
    icons["item:moonlight_draught"] = _draw_bottle_tonic(
        _ramp("moon_indigo"), RAMPS["slate"], emblem="moon", stopper="crescent_moon", sparkle_motes=True,
    )
    icons["item:sunleaf_brew"] = _draw_bottle_tonic(_ramp("sunleaf"), RAMPS["parchment"], emblem="sun")
    icons["item:aether_tonic"] = _draw_bottle_tonic(RAMPS["aether"], RAMPS["silver"], overlay="aether")
    icons["item:mana_draft"] = _draw_bottle_tonic(_ramp("mana_sapphire"), RAMPS["steel_dark"], emblem="rune")
    icons["item:hunters_tonic"] = _draw_bottle_tonic(RAMPS["hunter"], RAMPS["leather"], emblem="feather")

    icons["item:venom_blade_oil"] = _draw_blade_oil(RAMPS["poison"], "poison")
    icons["item:frost_blade_oil"] = _draw_blade_oil(_ramp("teal_oil"), "frost")
    icons["item:flame_blade_oil"] = _draw_blade_oil(RAMPS["fire"], "fire")
    icons["item:bleed_blade_oil"] = _draw_blade_oil(RAMPS["bleed"], "bleed")

    icons["item:field_bandage"] = _field_bandage()
    icons["item:bleed_clot_salve"] = _salve_jar(_ramp("terracotta"), _ramp("rose_salve"), shield=False)
    icons["item:warding_salve"] = _salve_jar(RAMPS["bronze"], RAMPS["amber"], shield=True)
    icons["item:recall_scroll"] = _recall_scroll()

    # === 3.3 스킬 비전서 (9) ===
    icons["item:tome_shield_bash"] = _draw_tome(RAMPS["bronze"], RAMPS["gold"], _emb_shield_bash)
    icons["item:tome_berserk_roar"] = _draw_tome(RAMPS["blood"], RAMPS["iron"], _emb_berserk_roar)
    icons["item:tome_venom_rain"] = _draw_tome(RAMPS["emerald"], _ramp("lime_liq"), _emb_venom_rain)
    icons["item:tome_shadow_step"] = _draw_tome(RAMPS["shadow"], RAMPS["silver"], _emb_shadow_step, rim_bright=True)
    icons["item:tome_grappling_hook"] = _draw_tome(RAMPS["hunter"], RAMPS["bronze"], _emb_grappling_hook)
    icons["item:tome_hunters_mark"] = _draw_tome(_ramp("crimson_liq"), RAMPS["gold"], _emb_hunters_mark)
    icons["item:tome_chain_lightning"] = _draw_tome(RAMPS["sapphire"], RAMPS["lightning"], _emb_chain_lightning)
    icons["item:tome_meteor_strike"] = _draw_tome(RAMPS["fire"], RAMPS["gold"], _emb_meteor_strike)
    icons["item:tome_crystal_aegis"] = _draw_tome(RAMPS["amethyst"], RAMPS["crystal"], _emb_crystal_aegis)

    # === 3.4 희귀 보스 미끼 (5) ===
    icons["item:lure_golden_slime_king"] = _lure_golden_slime_king()
    icons["item:lure_midnight_reaper"] = _lure_midnight_reaper()
    icons["item:lure_frostwyrm_drake"] = _lure_frostwyrm_drake()
    icons["item:lure_volcanic_behemoth"] = _lure_volcanic_behemoth()
    icons["item:lure_void_architect"] = _lure_void_architect()

    # === 3.5 특수 화살 (6) ===
    icons["item:iron_arrow"] = _draw_arrow(RAMPS["wood"], RAMPS["cloth"], RAMPS["iron"])
    icons["item:silver_arrow"] = _draw_arrow(RAMPS["frost_wood"], RAMPS["silk"], RAMPS["silver"])
    icons["item:frost_arrow"] = _draw_arrow(RAMPS["frost_wood"], RAMPS["ice"], RAMPS["frost_iron"], overlay="frost")
    icons["item:fire_arrow"] = _draw_arrow(_ramp("char_dark"), _ramp("feather_red"), RAMPS["fire"], overlay="fire")
    icons["item:venom_arrow"] = _draw_arrow(RAMPS["hunter"], _ramp("feather_lime"), RAMPS["poison"], overlay="poison")
    icons["item:crystal_arrow"] = _draw_arrow(RAMPS["crystal_wood"], RAMPS["amethyst"], RAMPS["crystal"], overlay="aether", big_crystal=True)

    # === 3.6 폭탄 / 구슬 (4) ===
    icons["item:smoke_bomb"] = _smoke_bomb()
    icons["item:frost_bomb"] = _frost_bomb()
    icons["item:fire_bomb"] = _fire_bomb()
    icons["item:shock_orb"] = _shock_orb()

    return icons


def render_batch() -> dict[str, Image.Image]:
    """`consumables` 배치 111종(32×32 RGBA)을 결정적 순서로 생성해 반환한다."""
    expected = manifest.get_batch_ids("consumables")
    built = _build_all_icons()
    missing = [iid for iid in expected if iid not in built]
    if missing:
        raise RuntimeError(f"Missing consumables icon builders: {missing[:10]}")
    return {iid: built[iid] for iid in expected}
