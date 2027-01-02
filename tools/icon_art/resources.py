"""Voxel Frontier Batch 2 (`resources`) 32×32 도트 픽셀아트 아이콘 렌더러.

규격: docs/design/pixel_icon_spec.md
- 자원/재료 84종 + 블록 아이템 11종(`place_block_id`, `render/atlas.py` 연계)
  + 씨앗 6종 = 총 101종 (`item:<id>`).
- 순수 Python + Pillow 전용 (`numpy` / 동적 실행 / 엔진 의존성 금지).
- 전역 광원 좌상단 `(-1, -1)`, 재질 톤 1px 외곽선(순수 `#000000` 금지),
  어두운 재질(`coal`, `charcoal`, `obsidian_*`, `shadow_*`, `slate_brick`, `void_essence`)
  밝은 림 하이라이트 적용으로 `SLOT_BG #182132` 및 `#0E131D` 위 선명한 대비 확보.
"""

from __future__ import annotations

import math

from PIL import Image

from icon_art import manifest
from icon_art.palette import (
    MaterialRamp,
    RAMPS,
    RGBA,
    RGB,
    TILE_SIZE,
    add_dither,
    apply_outline,
    apply_shading_pass,
    blend_px,
    clamp_u8,
    draw_hline,
    draw_iso_cube,
    draw_line,
    draw_vline,
    fill_capsule,
    fill_circle,
    fill_diamond,
    fill_ellipse,
    fill_polygon,
    fill_rect,
    get_px,
    hash2,
    hash_unit,
    lerp_rgba,
    make_ramp,
    make_ramp_from_hex,
    new_canvas,
    set_px,
    stamp_overlay,
)


# ---------------------------------------------------------------------------
# 내부 보조 유틸리티
# ---------------------------------------------------------------------------


def _rgb_to_hex(rgb: RGB) -> str:
    return f"#{clamp_u8(rgb[0]):02X}{clamp_u8(rgb[1]):02X}{clamp_u8(rgb[2]):02X}"


def _scale_rgb(rgb: RGB, f: float, add: int = 0) -> RGB:
    return (
        clamp_u8(rgb[0] * f + add),
        clamp_u8(rgb[1] * f + add),
        clamp_u8(rgb[2] * f + add),
    )


def _scale_rgba(rgb: RGB, f: float, add: int = 0, alpha: int = 255) -> RGBA:
    r, g, b = _scale_rgb(rgb, f, add)
    return (r, g, b, clamp_u8(alpha))


def _shift_canvas(img: Image.Image, dx: int = 0, dy: int = 0) -> Image.Image:
    out = new_canvas(img.width)
    return stamp_overlay(out, img, dx=dx, dy=dy)


def _hint_ramp(hints: dict[str, dict[str, object]], item_id: str, fallback_key: str) -> MaterialRamp:
    hint = hints.get(item_id)
    if hint and "base_color" in hint:
        rgb = hint["base_color"]
        if isinstance(rgb, tuple) and len(rgb) == 3:
            return make_ramp_from_hex(_rgb_to_hex((int(rgb[0]), int(rgb[1]), int(rgb[2]))))
    return RAMPS[fallback_key]


def _hint_rgb(hints: dict[str, dict[str, object]], item_id: str, fallback_rgb: RGB) -> RGB:
    hint = hints.get(item_id)
    if hint and "base_color" in hint:
        rgb = hint["base_color"]
        if isinstance(rgb, tuple) and len(rgb) == 3:
            return (int(rgb[0]), int(rgb[1]), int(rgb[2]))
    return fallback_rgb


def _sparkle(img: Image.Image, cx: int, cy: int, core: RGBA, arm: RGBA | None = None, span: int = 1) -> None:
    set_px(img, cx, cy, core)
    a = arm if arm is not None else (core[0], core[1], core[2], 195)
    for d in range(1, span + 1):
        blend_px(img, cx - d, cy, a)
        blend_px(img, cx + d, cy, a)
        blend_px(img, cx, cy - d, a)
        blend_px(img, cx, cy + d, a)


def _apply_bright_rim(img: Image.Image, rim_col: RGBA, *, sides: str = "tl") -> None:
    """어두운 실루엣의 좌상단(또는 상단/전체) 가장자리 불투명 픽셀에 밝은 림을 찍는다."""
    w, h = img.size
    px = img.load()
    pts: list[tuple[int, int]] = []
    for y in range(h):
        for x in range(w):
            if px[x, y][3] < 32:
                continue
            top_e = y == 0 or px[x, y - 1][3] < 32
            left_e = x == 0 or px[x - 1, y][3] < 32
            right_e = x == w - 1 or px[x + 1, y][3] < 32
            bot_e = y == h - 1 or px[x, y + 1][3] < 32
            if sides == "tl" and (top_e or left_e):
                pts.append((x, y))
            elif sides == "top" and top_e:
                pts.append((x, y))
            elif sides == "all" and (top_e or left_e or right_e or bot_e):
                pts.append((x, y))
    for x, y in pts:
        blend_px(img, x, y, rim_col)


def _face_coords_iso() -> tuple[int, int, int, int, int, int, int]:
    """draw_iso_cube(32px)와 동일한 면 파라미터 반환 (cx, half_w, half_h, wall_h, top_y, mid_y, bot_y)."""
    cx, cy = 16, 16
    half_w, half_h, wall_h = 12, 6, 13
    top_y = cy - half_h - wall_h // 2 + 1  # 5
    mid_y = top_y + half_h  # 11
    bot_y = mid_y + wall_h  # 24 (center vertical edge ends at mid_y+half_h+wall_h = 30)
    return cx, half_w, half_h, wall_h, top_y, mid_y, bot_y


def _iso_face_of(x: int, y: int) -> str | None:
    cx, half_w, half_h, wall_h, top_y, mid_y, _ = _face_coords_iso()
    dx = abs(x - cx)
    dy_top = y - (top_y + half_h)
    if dx / half_w + abs(dy_top) / half_h <= 1.0:
        return "top"
    if cx - half_w <= x < cx:
        t = (x - (cx - half_w)) / half_w
        y_hi = mid_y + t * half_h
        if y_hi <= y <= y_hi + wall_h:
            return "left"
    if cx <= x <= cx + half_w:
        t = (x - cx) / half_w
        y_hi = mid_y + half_h - t * half_h
        if y_hi <= y <= y_hi + wall_h:
            return "right"
    return None


def _draw_iso_face_px(img: Image.Image, fn) -> None:
    for y in range(TILE_SIZE):
        for x in range(TILE_SIZE):
            face = _iso_face_of(x, y)
            if face is not None:
                c = fn(x, y, face)
                if c is not None:
                    set_px(img, x, y, c)


def _finalize_dark_block_edge(img: Image.Image, outline_rgba: RGBA, *, emissive: bool = False) -> Image.Image:
    """아이소 큐브 능선 하이라이트 및 외곽선 마감 후 캔버스를 1px 위로 정렬한다."""
    cx, half_w, half_h, wall_h, top_y, mid_y, _ = _face_coords_iso()
    for x in range(cx - half_w + 1, cx + half_w):
        dx = abs(x - cx)
        hy = mid_y + int(round((half_w - dx) * (half_h / half_w)))
        if 0 <= hy < TILE_SIZE and get_px(img, x, hy)[3] > 0:
            cur = get_px(img, x, hy)
            set_px(img, x, hy, lerp_rgba(cur, (255, 255, 255, 255), 0.34 if emissive else 0.22))
    for y in range(mid_y + half_h, mid_y + half_h + wall_h):
        if 0 <= y < TILE_SIZE and get_px(img, cx, y)[3] > 0:
            cur = get_px(img, cx, y)
            set_px(img, cx, y, lerp_rgba(cur, (255, 255, 255, 255), 0.26 if emissive else 0.16))
    img = apply_outline(img, outline_rgba)
    return _shift_canvas(img, 0, -2)


# ---------------------------------------------------------------------------
# 1. 블록 아이템 11종 (place_block_id -> manifest.get_block_tile_hints 연계)
# ---------------------------------------------------------------------------


def _render_block_item(item_id: str, hint: dict[str, object]) -> Image.Image:
    base_rgb_raw = hint["base_color"]
    base_rgb: RGB = (int(base_rgb_raw[0]), int(base_rgb_raw[1]), int(base_rgb_raw[2]))  # type: ignore[index]
    emissive = bool(hint["emissive"])
    cx, half_w, half_h, wall_h, top_y, mid_y, _ = _face_coords_iso()

    if item_id == "dirt":
        cube = draw_iso_cube(base_rgb, base_rgb, base_rgb, style="dirt", emissive=emissive, seed=102)
        # 작은 자갈 2~3개 추가로 토양 질감 강화 (render/atlas.py _paint_dirt 연계)
        pebbles = ((11, 17), (21, 21), (15, 11))
        for px_c, py_c in pebbles:
            set_px(cube, px_c, py_c, _scale_rgba(base_rgb, 1.28, 12))
            set_px(cube, px_c + 1, py_c + 1, _scale_rgba(base_rgb, 0.65))
        return _shift_canvas(cube, 0, -2)

    if item_id == "cobblestone":
        cube = draw_iso_cube(base_rgb, base_rgb, base_rgb, style="cobble", emissive=emissive, seed=111)
        # 엇갈린 조약돌 베벨 하이라이트 보강
        for sx, sy in ((8, 16), (13, 21), (20, 17), (23, 23)):
            if get_px(cube, sx, sy)[3] > 0:
                set_px(cube, sx, sy, _scale_rgba(base_rgb, 1.28, 18))
                set_px(cube, sx + 1, sy + 1, _scale_rgba(base_rgb, 0.62))
        return _shift_canvas(cube, 0, -2)

    if item_id == "sand":
        cube = draw_iso_cube(base_rgb, base_rgb, base_rgb, style="sand", emissive=emissive, seed=104)
        # 사구 물결선 + 석영 알갱이
        for x in range(cx - half_w + 3, cx + half_w - 2):
            wy = mid_y + int(round(math.sin(x * 0.6) * 1.1)) - 1
            if _iso_face_of(x, wy) == "top":
                set_px(cube, x, wy, _scale_rgba(base_rgb, 1.16, 12))
        set_px(cube, 13, 10, (255, 253, 238, 255))
        set_px(cube, 19, 13, (255, 252, 230, 255))
        return _shift_canvas(cube, 0, -2)

    if item_id == "snow":
        dirt_side = (138, 96, 62)
        cube = draw_iso_cube(base_rgb, dirt_side, dirt_side, style="snow", emissive=False, seed=106)
        # 설원 위 푸른 얼음 결정 반짝임 & 눈 처마 테두리 그림자
        for x, y in ((12, 9), (19, 11), (15, 13)):
            set_px(cube, x, y, (255, 255, 255, 255))
        for x in range(cx - half_w + 1, cx + half_w):
            if _iso_face_of(x, mid_y + 7) in ("left", "right"):
                cur = get_px(cube, x, mid_y + 7)
                if cur[0] > 180:
                    set_px(cube, x, mid_y + 8, (186, 206, 226, 255))
        return _shift_canvas(cube, 0, -2)

    if item_id == "wood_log":
        # 따뜻한 참나무 원목: 뚜렷한 연한 나이테 단면 + 세로 수피 홈 + 작은 옹이
        cube = draw_iso_cube(base_rgb, base_rgb, base_rgb, style="wood_log", emissive=False, seed=107)
        ring_light = _scale_rgba(base_rgb, 1.38, 26)
        ring_mid = _scale_rgba(base_rgb, 1.12, 10)
        ring_dark = _scale_rgba(base_rgb, 0.72)

        def _oak_top(x: int, y: int, face: str):
            if face != "top":
                return None
            dx = (x - cx) * 0.72
            dy = (y - mid_y) * 1.48
            d = math.hypot(dx, dy)
            edge = abs(x - cx) / half_w + abs(y - mid_y) / half_h
            if edge > 0.82:
                return _scale_rgba(base_rgb, 0.66)
            if d < 1.3:
                return ring_dark
            return ring_light if int(d) % 2 == 0 else ring_mid

        _draw_iso_face_px(cube, _oak_top)
        # 왼쪽 수피 옹이
        set_px(cube, 10, 20, _scale_rgba(base_rgb, 0.48))
        set_px(cube, 11, 20, _scale_rgba(base_rgb, 0.60))
        set_px(cube, 10, 21, _scale_rgba(base_rgb, 0.56))
        set_px(cube, 9, 19, _scale_rgba(base_rgb, 1.08))
        return _shift_canvas(cube, 0, -2)

    if item_id == "pine_log":
        # 소나무 원목: 짙은 적갈색 비늘 수피 판 + 송진 점 + 촘촘한 송진 나이테
        img = new_canvas(TILE_SIZE)

        def _pine(x: int, y: int, face: str):
            n = hash_unit(x, y, 241)
            if face == "top":
                dx = (x - cx) * 0.75
                dy = (y - mid_y) * 1.50
                d = math.hypot(dx, dy)
                edge = abs(x - cx) / half_w + abs(y - mid_y) / half_h
                if edge > 0.86:
                    return _scale_rgba(base_rgb, 0.60)
                if d < 1.2:
                    return (88, 52, 28, 255)
                v = 1.40 if math.sin(d * 2.5) > 0 else 1.02
                return _scale_rgba(_scale_rgb(base_rgb, 1.15, 14), v)
            mul = 0.94 if face == "left" else 0.68
            plate_row = y // 4
            ly = y % 4
            lx = (x + (plate_row % 2) * 3) % 5
            if lx == 0 or ly == 0:
                col = _scale_rgba(base_rgb, mul * 0.56)
            elif lx == 1:
                col = _scale_rgba(base_rgb, mul * 1.24)
            else:
                col = _scale_rgba(base_rgb, mul * (0.96 + (n - 0.5) * 0.16))
            # 호박빛 송진 방울
            if hash_unit(x // 2, y // 2, 342) > 0.93 and face == "left":
                return (236, 178, 72, 255)
            return col

        _draw_iso_face_px(img, _pine)
        return _finalize_dark_block_edge(img, (44, 26, 18, 255))

    if item_id == "frost_log":
        # 서리 원목: 창백한 청회색 수피 + 홈 속 밝은 서리 띠 + 윗면 6갈래 방사형 성에 균열
        img = new_canvas(TILE_SIZE)

        def _frost(x: int, y: int, face: str):
            n = hash_unit(x, y, 261)
            if face == "top":
                dx = (x - cx) * 0.72
                dy = (y - mid_y) * 1.46
                d = math.hypot(dx, dy)
                ang = math.atan2(dy, dx)
                edge = abs(x - cx) / half_w + abs(y - mid_y) / half_h
                if edge > 0.84:
                    return _scale_rgba(base_rgb, 0.68)
                spoke = abs(math.sin(ang * 3.0))
                if spoke < 0.22 and 1.2 < d < 7.5:
                    return (236, 250, 255, 255)
                if math.sin(d * 2.1) > 0.0:
                    return (198, 226, 244, 255)
                return (142, 178, 204, 255)
            mul = 0.96 if face == "left" else 0.72
            ridge = math.sin((x + (hash2(0, y // 3, 362) % 2) * 0.5) * 1.6)
            if ridge < -0.52:
                return (218, 242, 252, 255) if face == "left" else (178, 214, 236, 255)
            if hash_unit(x, y, 365) > 0.94:
                return (255, 255, 255, 255)
            return _scale_rgba(base_rgb, mul * (0.98 + ridge * 0.14 + (n - 0.5) * 0.1))

        _draw_iso_face_px(img, _frost)
        return _finalize_dark_block_edge(img, (38, 56, 78, 255))

    if item_id == "crystal_log":
        # 수정 원목: 발광 프리즘 세로 기둥 + 팔각 나이테 & 별빛 코어
        img = new_canvas(TILE_SIZE)

        def _crys_log(x: int, y: int, face: str):
            if face == "top":
                dx = abs(x - cx) * 0.75
                dy = abs(y - mid_y) * 1.48
                oct_d = max(dx, dy) * 0.72 + (dx + dy) * 0.36
                if abs(x - cx) / half_w + abs(y - mid_y) / half_h > 0.85:
                    return (76, 68, 152, 255)
                if oct_d < 1.8 or (abs(x - cx) <= 1 and abs(y - mid_y) <= 1):
                    return (248, 246, 255, 255)
                if abs(dx - dy) < 0.7 or abs(x - cx) == 0 or abs(y - mid_y) == 0:
                    return (214, 210, 255, 255)
                if int(oct_d) % 2 == 0:
                    return (156, 148, 248, 255)
                return (108, 100, 214, 255)
            mul = 1.05 if face == "left" else 0.80
            flute = (x % 4)
            if flute == 0:
                return _scale_rgba(base_rgb, mul * 0.68)
            if flute == 2:
                return (232, 228, 255, 255) if face == "left" else (188, 182, 248, 255)
            diag = math.sin((x + y) * 0.6) * 0.14
            return _scale_rgba(base_rgb, mul * (1.02 + diag))

        _draw_iso_face_px(img, _crys_log)
        for sx, sy in ((11, 19), (21, 21)):
            set_px(img, sx, sy, (255, 255, 255, 255))
        return _finalize_dark_block_edge(img, (44, 34, 88, 255), emissive=True)

    if item_id == "planks":
        # 표준 목재 판자: 밝은 꿀빛 4단 수평 널빤지 + 엇갈린 이음매 + 철못
        img = new_canvas(TILE_SIZE)

        def _planks(x: int, y: int, face: str):
            n = hash_unit(x, y, 209)
            if face == "top":
                u = (x - cx) + (y - mid_y) * 2
                band = u // 6
                if u % 6 == 0:
                    return _scale_rgba(base_rgb, 0.68)
                if u % 6 == 1:
                    return _scale_rgba(base_rgb, 1.24, 10)
                return _scale_rgba(base_rgb, 1.10 + (0.04 if band % 2 else -0.04) + (n - 0.5) * 0.08)
            mul = 0.94 if face == "left" else 0.70
            # 경사 따라 평행한 판자 이음선
            if face == "left":
                t = (x - (cx - half_w)) / half_w
                ry = int(round(y - (mid_y + t * half_h)))
            else:
                t = (x - cx) / half_w
                ry = int(round(y - (mid_y + half_h - t * half_h)))
            if ry % 4 == 0 and ry > 0:
                return _scale_rgba(base_rgb, mul * 0.56)
            if ry % 4 == 1:
                return _scale_rgba(base_rgb, mul * 1.18, 6)
            b_idx = ry // 4
            joint_x = (9 if b_idx % 2 == 0 else 13) if face == "left" else (21 if b_idx % 2 == 0 else 25)
            if x == joint_x:
                return _scale_rgba(base_rgb, mul * 0.60)
            if x == joint_x - 1 and ry % 4 == 2:
                return (92, 76, 68, 255)
            return _scale_rgba(base_rgb, mul * (1.0 + (n - 0.5) * 0.1))

        _draw_iso_face_px(img, _planks)
        return _finalize_dark_block_edge(img, (56, 35, 22, 255))

    if item_id == "bridge_plank":
        # 다리 판자: 일반 planks와 명확히 구분! 짙은 방부목 상판 슬랫(틈새+리벳) & 하단 가로 지지보
        img = new_canvas(TILE_SIZE)
        rail_dark = (88, 62, 42)
        iron_bolt = (176, 188, 206, 255)

        def _bridge(x: int, y: int, face: str):
            n = hash_unit(x, y, 220)
            if face == "top":
                # 뚜렷한 횡목 틈새 + 양 끝 레일 테두리
                v = (x - cx) - (y - mid_y) * 2
                edge_l = (x - cx) + (y - mid_y) * 2
                if abs(edge_l) >= 9:
                    return _scale_rgba(rail_dark, 1.20)
                if abs(v) % 5 == 0:
                    return (46, 30, 20, 255)  # 다리 판자 사이 어두운 틈새
                if abs(v) % 5 == 1:
                    return _scale_rgba(base_rgb, 1.18, 8)
                return _scale_rgba(base_rgb, 0.92 + (n - 0.5) * 0.12)
            mul = 0.88 if face == "left" else 0.64
            if face == "left":
                t = (x - (cx - half_w)) / half_w
                ry = int(round(y - (mid_y + t * half_h)))
            else:
                t = (x - cx) / half_w
                ry = int(round(y - (mid_y + half_h - t * half_h)))
            # 상단 두꺼운 널빤지 갑판(0..4) + 어두운 트러스 빈띠(5..7) + 하단 가로 지지대(8..13)
            if ry <= 3:
                if ry == 3:
                    return _scale_rgba(base_rgb, mul * 0.50)
                return _scale_rgba(base_rgb, mul * (1.08 if ry == 0 else 0.96))
            if 4 <= ry <= 6:
                # 양끝 기둥만 남기고 어두운 교각 홈
                if (x in (cx - half_w, cx - half_w + 1, cx - 1, cx, cx + 1, cx + half_w - 1, cx + half_w)):
                    return _scale_rgba(rail_dark, mul * 1.10)
                return (52, 36, 28, 255)
            # 하단 지지보 + X/대각 철물 브레이스 느낌
            if ry == 7 or ry == 12:
                return _scale_rgba(rail_dark, mul * 0.85)
            return _scale_rgba(base_rgb, mul * (0.76 + (n - 0.5) * 0.08))

        _draw_iso_face_px(img, _bridge)
        # 양측 볼트/철제 리벳 강조
        for bx, by in ((6, 14), (14, 18), (18, 18), (26, 14), (6, 23), (14, 27), (18, 27), (26, 23)):
            if _iso_face_of(bx, by) is not None:
                set_px(img, bx, by, iron_bolt)
        return _finalize_dark_block_edge(img, (42, 28, 20, 255))

    if item_id == "crystal_block":
        cube = draw_iso_cube(base_rgb, base_rgb, base_rgb, style="crystal", emissive=True, seed=115)
        # 발광 프리즘 중앙 마름모와 순백 대각 스페큘러 + 십자 반짝임
        for d in range(-4, 5):
            if _iso_face_of(16 + d, 11 - d // 2) == "top":
                set_px(cube, 16 + d, 11 - d // 2, (242, 236, 255, 255))
        _sparkle(cube, 12, 9, (255, 255, 255, 255), (218, 202, 255, 210), span=1)
        _sparkle(cube, 21, 19, (255, 255, 255, 240), (196, 178, 255, 190), span=1)
        return _shift_canvas(cube, 0, -2)

    # 안전 기본 경로 (추후 신규 블록 대응)
    cube = draw_iso_cube(base_rgb, base_rgb, base_rgb, style="plain", emissive=emissive, seed=int(hint["block_id"]))  # type: ignore[arg-type]
    return _shift_canvas(cube, 0, -2)


# ---------------------------------------------------------------------------
# 2. 씨앗 6종 (종이/천 씨앗 주머니 + 작물별 고유 문양 및 새싹/씨앗)
# ---------------------------------------------------------------------------


def _draw_seed_pouch(
    pouch_ramp: MaterialRamp,
    accent_ramp: MaterialRamp,
    *,
    emblem: str,
    tie_ramp: MaterialRamp | None = None,
    glow: bool = False,
) -> Image.Image:
    c = new_canvas()
    # 종이 씨앗 주머니(입구 주름 + 묶은 목 + 둥근 몸통)
    fill_polygon(c, ((10, 5), (21, 5), (19, 10), (12, 10)), pouch_ramp.light)
    fill_polygon(c, ((12, 10), (19, 10), (24, 21), (22, 27), (9, 27), (7, 21)), pouch_ramp.base)
    c = apply_shading_pass(c, pouch_ramp, light_dir=(-1.0, -1.0), dither=False)

    # 주머니 입구 접힘 음영과 묶음 끈
    draw_hline(c, 11, 20, 6, pouch_ramp.spec)
    tie = tie_ramp if tie_ramp is not None else RAMPS["leather"]
    draw_hline(c, 11, 20, 10, tie.base)
    draw_hline(c, 11, 16, 10, tie.light)
    draw_line(c, 19, 10, 22, 13, tie.base)
    set_px(c, 11, 11, pouch_ramp.dark)
    set_px(c, 19, 11, pouch_ramp.dark)

    # 주머니 중앙 밝은 라벨 패치
    fill_rect(c, 11, 14, 20, 23, accent_ramp.outline)
    fill_rect(c, 12, 15, 19, 22, RAMPS["parchment"].spec if not glow else (238, 244, 255, 255))

    # 작물별 엠블럼
    if emblem == "wheat":
        draw_vline(c, 15, 16, 21, accent_ramp.dark)
        draw_vline(c, 16, 16, 21, accent_ramp.base)
        for wy in (16, 18, 20):
            set_px(c, 14, wy, accent_ramp.light)
            set_px(c, 17, wy, accent_ramp.base)
        set_px(c, 15, 15, RAMPS["gold"].spec)
        set_px(c, 16, 15, accent_ramp.light)
        # 오른쪽 상단 작은 녹색 새싹
        draw_line(c, 22, 8, 23, 5, RAMPS["grass"].dark)
        set_px(c, 22, 4, RAMPS["grass"].light)
        set_px(c, 24, 5, RAMPS["grass"].base)
    elif emblem == "carrot":
        fill_polygon(c, ((14, 17), (18, 17), (15, 22)), accent_ramp.base)
        set_px(c, 15, 18, accent_ramp.light)
        set_px(c, 17, 18, accent_ramp.dark)
        set_px(c, 16, 16, RAMPS["grass"].dark)
        set_px(c, 15, 15, RAMPS["grass"].light)
        set_px(c, 17, 15, RAMPS["grass"].base)
    elif emblem == "potato":
        fill_ellipse(c, 15.5, 18.8, 3.0, 2.3, accent_ramp.base)
        set_px(c, 14, 18, accent_ramp.light)
        set_px(c, 17, 20, accent_ramp.dark)
        set_px(c, 16, 18, accent_ramp.outline)
        set_px(c, 14, 19, accent_ramp.outline)
        set_px(c, 17, 16, RAMPS["grass"].light)
    elif emblem == "pumpkin":
        fill_ellipse(c, 15.5, 19.0, 3.4, 2.4, accent_ramp.base)
        draw_vline(c, 15, 17, 21, accent_ramp.light)
        draw_vline(c, 16, 17, 21, accent_ramp.dark)
        draw_vline(c, 13, 18, 20, accent_ramp.dark)
        set_px(c, 15, 16, RAMPS["treant_wood"].base)
        set_px(c, 16, 16, RAMPS["grass"].base)
    elif emblem == "frostberry":
        fill_circle(c, 14.5, 19.0, 1.5, accent_ramp.base)
        fill_circle(c, 17.2, 18.5, 1.4, accent_ramp.light)
        fill_circle(c, 15.8, 17.2, 1.1, accent_ramp.spec)
        set_px(c, 14, 18, (255, 255, 255, 255))
        set_px(c, 16, 16, RAMPS["ice"].dark)
        _sparkle(c, 22, 6, (255, 255, 255, 240), RAMPS["ice"].light, span=1)
    elif emblem == "crystal_herb":
        fill_diamond(c, 15.5, 18.5, 2.4, 3.0, accent_ramp.base)
        set_px(c, 15, 17, accent_ramp.spec)
        set_px(c, 14, 18, accent_ramp.light)
        set_px(c, 17, 20, accent_ramp.dark)
        _sparkle(c, 23, 7, (255, 255, 255, 255), RAMPS["aether"].light, span=1)

    c = apply_outline(c, pouch_ramp.outline)

    # 우하단 밖으로 살짝 흘러나온 씨앗 알갱이(작물별 형태 차별화)
    spill = new_canvas()
    if emblem == "wheat":
        for sx, sy in ((23, 25), (26, 26), (25, 23)):
            fill_ellipse(spill, sx, sy, 1.4, 0.8, accent_ramp.base)
            set_px(spill, sx, sy - 0, accent_ramp.spec)
    elif emblem == "carrot":
        for sx, sy in ((24, 25), (26, 24), (25, 27)):
            set_px(spill, sx, sy, RAMPS["dirt"].light)
            set_px(spill, sx, sy - 1, accent_ramp.light)
    elif emblem == "potato":
        for sx, sy in ((24, 25), (26, 26)):
            fill_circle(spill, sx, sy, 1.2, accent_ramp.base)
            set_px(spill, sx - 1, sy - 1, accent_ramp.light)
    elif emblem == "pumpkin":
        for sx, sy in ((24, 25), (26, 23)):
            fill_ellipse(spill, sx, sy, 1.6, 1.0, RAMPS["bone"].light)
            set_px(spill, sx, sy, (255, 253, 244, 255))
    elif emblem == "frostberry":
        for sx, sy in ((24, 25), (26, 24)):
            fill_circle(spill, sx, sy, 1.1, RAMPS["ice"].light)
            set_px(spill, sx, sy - 1, (255, 255, 255, 255))
    elif emblem == "crystal_herb":
        for sx, sy in ((24, 25), (26, 24)):
            fill_diamond(spill, sx, sy, 1.1, 1.5, RAMPS["aether"].light)
            set_px(spill, sx, sy, (255, 255, 255, 255))
    spill = apply_outline(spill, accent_ramp.outline)
    return stamp_overlay(c, spill)


# ---------------------------------------------------------------------------
# 3. 석탄 / 목탄 / 원석 10종 (manifest.get_ore_herb_tile_hints 연계)
# ---------------------------------------------------------------------------


def _render_coal(hints: dict[str, dict[str, object]]) -> Image.Image:
    ramp = RAMPS["coal"]
    c = new_canvas()
    # 각진 석탄 덩어리 + 파단면
    pts = ((10, 8), (19, 6), (25, 11), (26, 20), (20, 26), (9, 25), (6, 17))
    fill_polygon(c, pts, ramp.base)
    c = apply_shading_pass(c, ramp, light_dir=(-1.0, -1.0), dither=False)
    # 내부 각진 파단면 음영 대비
    fill_polygon(c, ((10, 8), (18, 10), (14, 17), (7, 16)), ramp.light)
    fill_polygon(c, ((18, 10), (25, 11), (23, 19), (14, 17)), ramp.base)
    fill_polygon(c, ((14, 17), (23, 19), (20, 26), (9, 25)), ramp.dark)
    # 어두운 배경 대비용 밝은 청회색 좌상단 스페큘러 & 림
    draw_line(c, 10, 9, 17, 7, ramp.spec)
    draw_line(c, 7, 15, 10, 9, ramp.spec)
    draw_line(c, 15, 16, 19, 11, (164, 182, 208, 255))
    set_px(c, 11, 10, (214, 228, 246, 255))
    set_px(c, 22, 13, ramp.light)
    _apply_bright_rim(c, (132, 150, 178, 170), sides="tl")
    return apply_outline(c, (72, 84, 106, 255))


def _render_charcoal() -> Image.Image:
    # 석탄과 완전히 구분되는 대각선 탄화 통나무 토막 + 밝은 잿빛 림 + 선명하게 타오르는 잔불 균열
    ramp = make_ramp("#72809E", "#2C3446", "#4A546C", "#7886A2", "#C4D2E8")
    c = new_canvas()
    # 원통 몸통 (좌하 앞 단면 -> 우상 뒷 끝)
    fill_polygon(c, ((6, 16), (17, 6), (25, 13), (15, 24)), ramp.base)
    fill_polygon(c, ((9, 20), (19, 10), (25, 13), (15, 24)), ramp.dark)
    # 상단 잿빛 탄화 면 밝기 강화 (#182132 대비 선명한 쿨슬레이트 애쉬 하이라이트)
    fill_polygon(c, ((6, 16), (17, 6), (21, 9), (10, 19)), ramp.light)
    # 앞쪽(좌하) 정렬된 절단면 타원(탄화 나이테)
    fill_ellipse(c, 10.5, 20.0, 5.2, 4.6, ramp.dark)
    fill_ellipse(c, 10.5, 20.0, 3.8, 3.2, ramp.base)
    fill_ellipse(c, 10.5, 20.0, 2.3, 1.9, ramp.light)
    fill_ellipse(c, 10.5, 20.0, 1.0, 0.9, ramp.dark)
    set_px(c, 9, 18, ramp.spec)
    # 수피 세로 탄화 결 & 잿빛 림
    draw_line(c, 6, 16, 17, 6, (214, 224, 242, 255))
    draw_line(c, 12, 12, 20, 7, ramp.spec)
    draw_line(c, 14, 15, 22, 10, ramp.light)
    draw_line(c, 16, 19, 24, 13, ramp.outline)
    # 선명하고 넓은 오렌지-호박 잔불 균열 + 열기 반사
    draw_line(c, 15, 17, 21, 12, (234, 88, 12, 255), thickness=2)
    draw_line(c, 16, 16, 20, 13, (251, 146, 60, 255))
    set_px(c, 17, 15, (250, 204, 21, 255))
    set_px(c, 18, 14, (254, 240, 138, 255))
    set_px(c, 19, 14, (251, 146, 60, 255))
    set_px(c, 16, 17, (194, 65, 12, 255))
    set_px(c, 22, 11, (251, 146, 60, 255))
    # 미세한 잿빛 불티
    set_px(c, 23, 8, (254, 215, 170, 255))
    set_px(c, 21, 5, (250, 204, 21, 255))
    return apply_outline(c, (112, 124, 154, 255))


def _render_ore(item_id: str, hints: dict[str, dict[str, object]]) -> Image.Image:
    rock = RAMPS["slate"] if item_id in ("obsidian_ore", "ancient_gold_ore", "rune_stone_ore", "aether_ore") else RAMPS["stone"]
    vein = _hint_ramp(hints, item_id, "iron")
    if item_id == "obsidian_ore":
        vein = RAMPS["obsidian"]
    elif item_id == "aether_ore":
        vein = RAMPS["aether"]
    elif item_id == "rune_stone_ore":
        vein = RAMPS["rune"]
    elif item_id == "amber_ore":
        vein = RAMPS["amber"]
    elif item_id == "ancient_gold_ore":
        vein = RAMPS["ancient_gold"]
    elif item_id == "frost_iron_ore":
        vein = RAMPS["frost_iron"]
    elif item_id == "copper_ore":
        vein = RAMPS["copper"]
    elif item_id == "silver_ore":
        vein = RAMPS["silver"]
    elif item_id == "tin_ore":
        vein = RAMPS["tin"]

    c = new_canvas()
    if item_id == "copper_ore":
        # 각진 암반 속 오목한 홈에 박힌 금속 구리 덩어리 + 작은 청록 산화점
        fill_polygon(c, ((8, 10), (18, 6), (25, 12), (26, 22), (18, 27), (8, 25), (5, 17)), rock.base)
        c = apply_shading_pass(c, rock, dither=False)
        for pts in (
            ((9, 11), (13, 9), (15, 13), (11, 15)),
            ((18, 11), (22, 12), (22, 16), (17, 15)),
            ((12, 19), (18, 18), (19, 23), (13, 24)),
        ):
            # 홈 그림자
            fill_polygon(c, [(x, y + 1) for x, y in pts], rock.outline)
            fill_polygon(c, pts, vein.base)
            draw_line(c, pts[0][0], pts[0][1], pts[1][0], pts[1][1], vein.light)
            set_px(c, pts[0][0] + 1, pts[0][1], vein.spec)
            set_px(c, pts[2][0], pts[2][1], vein.dark)
        set_px(c, 21, 20, RAMPS["emerald"].light)  # 청록 파티나
        set_px(c, 22, 19, RAMPS["emerald"].base)
        return apply_outline(c, rock.outline)

    if item_id == "iron_ore":
        # 넓은 각진 철광 슬래브 + 사선 녹빛/은빛 철광맥 띠
        fill_polygon(c, ((5, 14), (13, 7), (25, 8), (27, 19), (19, 26), (7, 25)), rock.base)
        c = apply_shading_pass(c, rock, dither=False)
        draw_line(c, 8, 21, 21, 9, vein.dark, thickness=3)
        draw_line(c, 9, 20, 21, 9, vein.base, thickness=2)
        draw_line(c, 10, 18, 19, 10, vein.light)
        fill_polygon(c, ((17, 19), (24, 15), (23, 21), (18, 23)), vein.base)
        set_px(c, 12, 16, vein.spec)
        set_px(c, 19, 11, vein.spec)
        set_px(c, 21, 18, RAMPS["copper_red"].light)
        return apply_outline(c, rock.outline)

    if item_id == "tin_ore":
        # 선명한 금속광택 주석 결절(nodules) + 어두운 모암 소켓
        fill_polygon(c, ((6, 13), (15, 7), (24, 10), (26, 20), (20, 26), (8, 26), (5, 19)), rock.base)
        c = apply_shading_pass(c, rock, dither=False)
        for cx, cy, r in ((11, 11, 2.7), (19, 12, 2.6), (15, 18, 3.0), (21, 21, 2.3), (9, 21, 2.2)):
            fill_circle(c, cx, cy, r + 0.7, rock.outline)
            fill_circle(c, cx, cy, r, vein.dark)
            fill_circle(c, cx - 0.5, cy - 0.5, r * 0.76, vein.base)
            set_px(c, int(cx - 1), int(cy - 1), vein.spec)
            set_px(c, int(cx), int(cy - 1), (255, 255, 255, 255))
        return apply_outline(c, rock.outline)

    if item_id == "silver_ore":
        # 뾰족한 화강암 첨봉 + 가지처럼 뻗는 순백 은광맥(veins)
        fill_polygon(c, ((7, 25), (6, 15), (15, 5), (24, 11), (26, 23), (17, 27)), rock.base)
        c = apply_shading_pass(c, rock, dither=False)
        draw_line(c, 15, 8, 12, 24, vein.light, thickness=2)
        draw_line(c, 15, 13, 22, 16, vein.base, thickness=2)
        draw_line(c, 13, 18, 8, 16, vein.base)
        draw_line(c, 15, 8, 13, 18, vein.spec)
        _sparkle(c, 15, 10, (255, 255, 255, 255), vein.light, span=1)
        _sparkle(c, 22, 16, (255, 255, 255, 240), vein.light, span=1)
        return apply_outline(c, rock.outline)

    if item_id == "frost_iron_ore":
        # 빙철 원석: 어두운 빙하 암반 소켓을 뚫고 솟은 서리 결정 창
        fill_polygon(c, ((6, 20), (12, 12), (23, 12), (26, 21), (18, 27), (8, 26)), rock.base)
        c = apply_shading_pass(c, rock, dither=False)
        # 튀어나온 서리 수정 창과 암석 균열 소켓
        draw_hline(c, 8, 15, 15, rock.outline)
        fill_polygon(c, ((9, 15), (11, 5), (15, 13)), vein.base)
        fill_polygon(c, ((11, 5), (12, 14), (9, 15)), vein.light)
        draw_line(c, 10, 14, 11, 6, (255, 255, 255, 255))
        fill_polygon(c, ((17, 13), (23, 4), (24, 14)), vein.base)
        fill_polygon(c, ((23, 4), (21, 13), (17, 13)), vein.spec)
        draw_line(c, 9, 21, 22, 17, vein.dark, thickness=2)
        draw_line(c, 10, 21, 21, 17, vein.light, thickness=2)
        draw_line(c, 11, 20, 20, 17, (255, 255, 255, 240))
        set_px(c, 8, 22, vein.light)
        _sparkle(c, 23, 6, (255, 255, 255, 255), vein.light, span=1)
        return apply_outline(c, RAMPS["frost_iron"].outline)

    if item_id == "obsidian_ore":
        # 흑요석 원석: 짙은 화산암 음영 + 선명한 일렉트릭 바이올렛 패싯/광맥 + 라벤더 상단 림
        obs_deep = (46, 28, 72, 255)
        obs_mid = (84, 52, 136, 255)
        obs_lit = (128, 88, 206, 255)
        obs_vein = (182, 148, 252, 255)
        obs_rim = (228, 214, 255, 255)
        fill_polygon(c, ((5, 22), (10, 8), (19, 4), (26, 12), (25, 23), (15, 27)), obs_deep)
        fill_polygon(c, ((10, 8), (19, 4), (17, 16), (8, 17)), obs_lit)
        fill_polygon(c, ((19, 4), (26, 12), (21, 18), (17, 16)), obs_mid)
        fill_polygon(c, ((8, 17), (17, 16), (15, 27), (5, 22)), obs_mid)
        fill_polygon(c, ((17, 16), (25, 23), (15, 27)), obs_deep)
        # 발광 보라 결정질 균열맥 & 선명한 패싯 능선
        draw_line(c, 9, 22, 18, 15, obs_vein, thickness=2)
        draw_line(c, 17, 16, 19, 6, obs_vein, thickness=1)
        draw_line(c, 18, 15, 24, 13, obs_lit, thickness=1)
        draw_line(c, 10, 9, 19, 5, obs_rim)
        draw_line(c, 6, 21, 10, 9, obs_vein)
        draw_line(c, 10, 22, 17, 16, (218, 204, 255, 255))
        set_px(c, 13, 10, (245, 240, 255, 255))
        set_px(c, 14, 10, obs_rim)
        set_px(c, 12, 11, obs_vein)
        set_px(c, 19, 15, (238, 228, 255, 255))
        _sparkle(c, 18, 6, (250, 246, 255, 255), obs_vein, span=1)
        return apply_outline(c, (132, 98, 200, 255))

    if item_id == "amber_ore":
        # 호박석 원석: 거친 암반 속 깊이 박힌 짙은 호박 보석 덩어리 (달걀 노른자 방지!)
        fill_polygon(c, ((6, 16), (11, 8), (22, 9), (26, 19), (20, 27), (8, 26)), rock.base)
        c = apply_shading_pass(c, rock, dither=False)
        # 큰 다각형 호박 원석 포켓
        fill_polygon(c, ((9, 13), (14, 9), (20, 12), (19, 19), (12, 20)), vein.outline)
        fill_polygon(c, ((10, 13), (14, 10), (19, 13), (18, 18), (12, 19)), vein.dark)
        fill_polygon(c, ((11, 13), (14, 10), (17, 13), (15, 17), (12, 17)), vein.base)
        draw_line(c, 12, 12, 15, 11, vein.light)
        set_px(c, 12, 12, (255, 252, 224, 255))
        # 보조 호박 조각
        fill_polygon(c, ((19, 18), (23, 17), (24, 21), (20, 23)), vein.outline)
        fill_polygon(c, ((20, 18), (22, 18), (23, 21), (20, 22)), vein.base)
        set_px(c, 21, 19, vein.spec)
        _sparkle(c, 13, 11, (255, 255, 235, 255), vein.light, span=1)
        return apply_outline(c, rock.outline)

    if item_id == "ancient_gold_ore":
        # 고대금 원석: 짙은 점판암 속 유기적으로 박힌 황금 덩어리/계단 광맥
        fill_polygon(c, ((6, 11), (19, 6), (26, 12), (25, 24), (13, 27), (5, 21)), rock.base)
        c = apply_shading_pass(c, rock, dither=False)
        for pts in (
            ((9, 11), (15, 10), (16, 14), (11, 15)),
            ((16, 15), (23, 14), (22, 19), (17, 19)),
            ((10, 19), (15, 19), (16, 23), (11, 24)),
        ):
            fill_polygon(c, [(x, y + 1) for x, y in pts], rock.outline)
            fill_polygon(c, pts, vein.dark)
            fill_polygon(c, [(x, y) for x, y in pts[:3]] + [(pts[0][0], pts[0][1] + 2)], vein.base)
            draw_line(c, pts[0][0], pts[0][1], pts[1][0], pts[1][1], vein.light)
        set_px(c, 11, 11, vein.spec)
        set_px(c, 19, 15, (255, 255, 220, 255))
        _sparkle(c, 19, 10, (255, 254, 220, 255), vein.light, span=1)
        _apply_bright_rim(c, (128, 140, 172, 125), sides="tl")
        return apply_outline(c, (72, 66, 98, 255))

    if item_id == "rune_stone_ore":
        # 룬석 원석: 각진 고대 비석 조각 + 발광하는 청색 마름모 룬 각인
        fill_polygon(c, ((7, 25), (6, 11), (15, 5), (25, 10), (25, 24), (16, 27)), rock.base)
        c = apply_shading_pass(c, rock, dither=False)
        draw_line(c, 16, 9, 22, 16, vein.base, thickness=2)
        draw_line(c, 22, 16, 16, 23, vein.dark, thickness=2)
        draw_line(c, 16, 23, 10, 16, vein.base, thickness=2)
        draw_line(c, 10, 16, 16, 9, vein.light, thickness=2)
        draw_vline(c, 16, 11, 21, vein.spec)
        draw_hline(c, 12, 20, 16, vein.light)
        _sparkle(c, 16, 16, (255, 255, 255, 255), vein.light, span=1)
        _apply_bright_rim(c, (118, 148, 214, 130), sides="tl")
        return apply_outline(c, (52, 68, 118, 255))

    # aether_ore: 균열진 점판암 사이로 솟아오른 에테르 수정 군집(X자 배지 탈피!)
    fill_polygon(c, ((6, 22), (8, 12), (16, 9), (25, 13), (26, 22), (17, 27), (9, 26)), rock.base)
    c = apply_shading_pass(c, rock, dither=False)
    # 솟아오른 3개의 보라빛 에테르 결정 스파이크
    fill_polygon(c, ((9, 17), (10, 6), (15, 14)), vein.base)
    fill_polygon(c, ((10, 6), (12, 15), (9, 17)), vein.light)
    fill_polygon(c, ((15, 15), (20, 4), (24, 15)), vein.base)
    fill_polygon(c, ((20, 4), (19, 15), (15, 15)), vein.spec)
    fill_polygon(c, ((12, 20), (19, 18), (18, 24), (13, 24)), vein.dark)
    draw_line(c, 9, 21, 18, 16, vein.light)
    draw_line(c, 18, 16, 24, 21, vein.base)
    _sparkle(c, 20, 6, (255, 255, 255, 255), vein.light, span=1)
    _sparkle(c, 10, 7, (255, 246, 255, 240), vein.light, span=1)
    _apply_bright_rim(c, (192, 154, 255, 155), sides="tl")
    return apply_outline(c, (88, 56, 146, 255))


# ---------------------------------------------------------------------------
# 4. 주괴 9종 (입체 사다리꼴 금속 바 + 티어별 각인/서리/균열/룬/에테르 광휘)
# ---------------------------------------------------------------------------


_COPPER_INGOT_RAMP = make_ramp("#461B14", "#A43E24", "#E66D42", "#F7A078", "#FFD8C2")
_BRONZE_INGOT_RAMP = make_ramp("#3A2C0E", "#7A5D18", "#B89328", "#DFC04E", "#FAF0A0")


def _render_ingot(item_id: str) -> Image.Image:
    ramp_map = {
        "copper_ingot": _COPPER_INGOT_RAMP,
        "bronze_ingot": _BRONZE_INGOT_RAMP,
        "iron_ingot": RAMPS["iron"],
        "silver_ingot": RAMPS["silver"],
        "frost_iron_ingot": RAMPS["frost_iron"],
        "obsidian_ingot": RAMPS["obsidian"],
        "ancient_gold_ingot": RAMPS["ancient_gold"],
        "rune_ingot": RAMPS["rune"],
        "aether_ingot": RAMPS["aether"],
    }
    ramp = ramp_map[item_id]
    c = new_canvas()
    # 3/4 사선 입체 사다리꼴 주괴
    top_pts = ((8, 12), (20, 8), (26, 14), (14, 18))
    left_pts = ((6, 16), (8, 12), (14, 18), (13, 24), (6, 20))
    right_pts = ((14, 18), (26, 14), (27, 19), (13, 24))
    # 실루엣 변형(실버는 날렵하게, 고대금은 계단형, 청동은 묵직한 계단 주조형)
    if item_id == "silver_ingot":
        top_pts = ((7, 14), (21, 8), (25, 12), (11, 18))
        left_pts = ((6, 17), (7, 14), (11, 18), (10, 23), (6, 20))
        right_pts = ((11, 18), (25, 12), (26, 16), (10, 23))
    elif item_id == "bronze_ingot":
        top_pts = ((7, 11), (19, 7), (26, 13), (14, 17))
        left_pts = ((5, 16), (7, 11), (14, 17), (13, 25), (5, 21))
        right_pts = ((14, 17), (26, 13), (27, 19), (13, 25))
    elif item_id == "ancient_gold_ingot":
        top_pts = ((9, 10), (19, 7), (25, 12), (14, 16))
        left_pts = ((5, 16), (9, 10), (14, 16), (13, 24), (5, 21))
        right_pts = ((14, 16), (25, 12), (27, 18), (13, 24))

    fill_polygon(c, right_pts, ramp.dark)
    fill_polygon(c, left_pts, ramp.base)
    fill_polygon(c, top_pts, ramp.light)

    # 모서리 베벨 & 대각 반사광
    draw_line(c, top_pts[0][0], top_pts[0][1], top_pts[1][0], top_pts[1][1], ramp.spec)
    draw_line(c, top_pts[0][0], top_pts[0][1], top_pts[3][0], top_pts[3][1], ramp.spec)
    draw_line(c, left_pts[2][0], left_pts[2][1], right_pts[1][0], right_pts[1][1], ramp.light)
    draw_line(c, left_pts[2][0], left_pts[2][1], left_pts[3][0], left_pts[3][1], ramp.light)

    # 티어별 디테일
    if item_id == "copper_ingot":
        # 따뜻한 연어빛 구리 각인 도장(중앙 오목 타원/사각 스탬프) + 밝은 망치 광택
        fill_polygon(c, ((13, 13), (19, 11), (21, 13), (15, 15)), ramp.base)
        draw_line(c, 13, 13, 19, 11, ramp.dark)
        draw_line(c, 15, 15, 21, 13, ramp.spec)
        set_px(c, 10, 14, (255, 236, 224, 255))
        set_px(c, 10, 18, ramp.light)
    elif item_id == "bronze_ingot":
        # 깊은 중앙 주조 홈 + 어두운 황동 결속 밴드 2줄
        draw_line(c, 11, 13, 21, 9, ramp.outline)
        draw_line(c, 12, 14, 22, 10, ramp.dark)
        draw_line(c, 13, 14, 22, 11, ramp.spec)
        draw_line(c, 17, 16, 17, 23, ramp.outline, thickness=2)
        draw_line(c, 22, 15, 22, 21, ramp.outline, thickness=2)
        set_px(c, 17, 16, ramp.spec)
        set_px(c, 22, 15, ramp.light)
    elif item_id == "iron_ingot":
        # 선명한 대각 강철 광택
        draw_line(c, 13, 11, 17, 16, ramp.spec)
        draw_line(c, 14, 11, 18, 16, (255, 255, 255, 200))
    elif item_id == "silver_ingot":
        draw_line(c, 12, 13, 17, 11, (255, 255, 255, 255))
        _sparkle(c, 21, 9, (255, 255, 255, 255), ramp.light, span=1)
    elif item_id == "frost_iron_ingot":
        # 상단/모서리 서리 결정 돌기
        fill_polygon(c, ((19, 8), (22, 4), (23, 10)), RAMPS["ice"].spec)
        set_px(c, 11, 11, (255, 255, 255, 255))
        draw_line(c, 15, 13, 22, 11, (255, 255, 255, 220))
        _sparkle(c, 22, 5, (255, 255, 255, 255), RAMPS["ice"].light, span=1)
    elif item_id == "obsidian_ingot":
        # 어두운 흑요석 우측 음영 + 밝은 라벤더 상단 패싯 & 뚜렷한 베벨 하이라이트
        fill_polygon(c, top_pts, (148, 106, 232, 255))
        fill_polygon(c, left_pts, (104, 68, 182, 255))
        fill_polygon(c, right_pts, (58, 34, 98, 255))
        draw_line(c, 8, 12, 20, 8, (240, 232, 255, 255))
        draw_line(c, 8, 12, 14, 18, (228, 214, 255, 255))
        draw_line(c, 14, 18, 26, 14, (206, 186, 255, 255))
        draw_line(c, 14, 18, 13, 24, (196, 174, 252, 255))
        draw_line(c, 6, 16, 8, 12, (224, 210, 255, 255))
        draw_line(c, 12, 13, 18, 12, (244, 236, 255, 255))
        draw_line(c, 18, 12, 22, 14, ramp.spec)
        draw_line(c, 17, 19, 23, 17, (186, 152, 252, 255))
        return apply_outline(c, (132, 98, 198, 255))
    elif item_id == "ancient_gold_ingot":
        # 고대 태양 각인 + 눈부신 광택
        fill_diamond(c, 17, 11, 2.2, 1.5, ramp.dark)
        set_px(c, 17, 11, (255, 254, 214, 255))
        _sparkle(c, 21, 7, (255, 255, 224, 255), ramp.light, span=1)
    elif item_id == "rune_ingot":
        # 발광 청색 룬 기호 각인
        draw_line(c, 14, 13, 20, 11, (240, 248, 255, 255))
        draw_line(c, 17, 10, 18, 15, (240, 248, 255, 255))
        set_px(c, 19, 19, RAMPS["ice"].spec)
        set_px(c, 21, 18, (240, 248, 255, 255))
        _sparkle(c, 12, 11, (255, 255, 255, 245), ramp.light, span=1)
    elif item_id == "aether_ingot":
        # 에테르 결정 광채 & 부유 별빛
        draw_line(c, 12, 13, 21, 10, (255, 248, 255, 255))
        set_px(c, 17, 12, RAMPS["gold"].spec)
        _sparkle(c, 10, 8, (255, 255, 255, 255), ramp.light, span=1)
        _sparkle(c, 24, 8, (255, 242, 255, 255), ramp.light, span=1)

    return apply_outline(c, ramp.outline)


# ---------------------------------------------------------------------------
# 5. 약초 8종 (render/atlas.py 타일 32..39 및 ore_herb_tile_hints 연계)
# ---------------------------------------------------------------------------


def _render_herb(item_id: str, hints: dict[str, dict[str, object]]) -> Image.Image:
    _ = hints
    c = new_canvas()

    if item_id == "herb_sunleaf":
        # 방사형 5갈래 태양 황금 잎 부채 + 잎 사이 어두운 잎맥 분리
        leaf_r = make_ramp("#463812", "#A8881C", "#EAD44A", "#F6EA7E", "#FFFBD0")
        stem_r = RAMPS["leaves"]
        draw_line(c, 16, 27, 16, 17, stem_r.base, thickness=2)
        for ang_deg, dist in ((-64, 9.5), (-32, 11.5), (0, 12.5), (32, 11.5), (64, 9.5)):
            rad = math.radians(ang_deg - 90.0)
            tx = 16 + math.cos(rad) * dist
            ty = 20 + math.sin(rad) * dist
            nx = -math.sin(rad) * 2.1
            ny = math.cos(rad) * 2.1
            mx = 16 + math.cos(rad) * (dist * 0.58)
            my = 20 + math.sin(rad) * (dist * 0.58)
            fill_polygon(c, ((16, 20), (mx + nx, my + ny), (tx, ty), (mx - nx, my - ny)), leaf_r.base)
            draw_line(c, 16, 20, int(round(tx)), int(round(ty)), leaf_r.dark)
            set_px(c, int(round(mx)), int(round(my - 1)), leaf_r.light)
            set_px(c, int(round(tx)), int(round(ty)), leaf_r.spec)
        fill_circle(c, 16, 19, 2.2, leaf_r.light)
        set_px(c, 15, 18, (255, 255, 240, 255))
        return apply_outline(c, leaf_r.outline)

    if item_id == "herb_briar":
        # 굽이치는 가시 덩굴 아치 + 뾰족한 상아빛 가시 & 마른 장미열매
        vine_r = make_ramp("#381E16", "#6E3A2A", "#A85C44", "#CE8468", "#F0BCA4")
        thorn_r = RAMPS["bone"]
        pts = ((6, 26), (9, 17), (15, 11), (22, 8), (26, 6))
        for i in range(len(pts) - 1):
            draw_line(c, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], vine_r.base, thickness=3)
            draw_line(c, pts[i][0], pts[i][1] - 1, pts[i + 1][0], pts[i + 1][1] - 1, vine_r.light)
        # 교차하는 작은 덩굴
        draw_line(c, 9, 21, 21, 24, vine_r.dark, thickness=2)
        draw_line(c, 14, 15, 25, 19, vine_r.base, thickness=2)
        # 날카로운 가시
        for tx, ty, dx, dy in ((8, 19, -3, -3), (12, 13, -3, -3), (18, 10, -2, -4), (20, 17, 3, -3), (14, 22, 2, 3), (22, 23, 3, 2)):
            draw_line(c, tx, ty, tx + dx, ty + dy, thorn_r.light)
            set_px(c, tx + dx, ty + dy, thorn_r.spec)
        # 작은 찔레 열매
        fill_circle(c, 19, 11, 1.8, RAMPS["berry"].base)
        set_px(c, 18, 10, RAMPS["berry"].spec)
        return apply_outline(c, vine_r.outline)

    if item_id == "herb_moonshroom":
        # 발광 남보라 달빛버섯 2송이 + 흰 반점 & 포자 광채
        cap_r = make_ramp("#262E5C", "#5468B8", "#8EA8F4", "#C2D2FF", "#F0F4FF")
        stem_r = RAMPS["bone"]
        # 큰 버섯 줄기 + 작은 버섯 줄기
        fill_capsule(c, 12, 26, 12, 15, 2.0, stem_r.base)
        draw_vline(c, 11, 16, 25, stem_r.light)
        fill_capsule(c, 22, 26, 21, 20, 1.5, stem_r.dark)
        draw_vline(c, 21, 20, 25, stem_r.base)
        # 큰 버섯 갓(초승달처럼 둥글게)
        fill_polygon(c, ((5, 15), (7, 9), (12, 7), (17, 9), (19, 15), (12, 16)), cap_r.base)
        fill_polygon(c, ((6, 14), (8, 9), (12, 7), (14, 13)), cap_r.light)
        draw_hline(c, 6, 18, 15, cap_r.spec)  # 빛나는 갓 아랫면 주름
        # 작은 버섯 갓
        fill_polygon(c, ((16, 20), (18, 16), (22, 15), (26, 17), (26, 20)), cap_r.base)
        draw_hline(c, 17, 25, 20, cap_r.light)
        # 발광 반점 & 떠다니는 포자
        for sx, sy in ((9, 11), (14, 10), (12, 13), (21, 17), (24, 18)):
            set_px(c, sx, sy, (255, 255, 255, 255))
        _sparkle(c, 22, 8, (255, 255, 255, 255), cap_r.light, span=1)
        set_px(c, 6, 7, cap_r.spec)
        return apply_outline(c, cap_r.outline)

    if item_id == "herb_frostmint":
        # 톱니형 서리박하 쌍잎 + 얼음 잎맥
        mint_r = make_ramp("#18424A", "#2EA8B4", "#7CE8EC", "#BFF8FA", "#FFFFFF")
        draw_line(c, 16, 27, 16, 7, mint_r.dark, thickness=2)
        for ly, span, tilt in ((22, 8, -3), (16, 9, -4), (10, 6, -3)):
            fill_polygon(c, ((16, ly + 1), (16 - span, ly + tilt), (16 - span // 2, ly - 3), (16, ly - 2)), mint_r.base)
            draw_line(c, 15, ly, 16 - span + 1, ly + tilt, mint_r.spec)
            fill_polygon(c, ((16, ly + 1), (16 + span, ly + tilt), (16 + span // 2, ly - 3), (16, ly - 2)), mint_r.light)
            draw_line(c, 17, ly, 16 + span - 1, ly + tilt, (255, 255, 255, 255))
        fill_diamond(c, 16, 6, 2.0, 2.6, mint_r.spec)
        _sparkle(c, 25, 9, (255, 255, 255, 235), mint_r.light, span=1)
        return apply_outline(c, mint_r.outline)

    if item_id == "herb_sulfurmoss":
        # 뭉실뭉실한 유황 이끼 군락 + 밝은 노란 포자 구슬
        moss_r = RAMPS["sulfur"]
        green_r = RAMPS["hunter"]
        for mx, my, mr in ((8, 22, 4.4), (16, 20, 5.4), (24, 22, 4.4), (12, 15, 4.0), (20, 15, 4.0)):
            fill_circle(c, mx, my, mr, green_r.base)
            fill_circle(c, mx - 1, my - 1, mr * 0.65, moss_r.base)
            set_px(c, int(mx - 1), int(my - 2), moss_r.light)
        # 튀어나온 밝은 유황 포자 구슬
        for sx, sy in ((8, 17), (15, 11), (22, 16), (11, 12), (20, 12), (16, 18)):
            fill_circle(c, sx, sy, 1.5, moss_r.light)
            set_px(c, sx, sy - 1, moss_r.spec)
        return apply_outline(c, moss_r.outline)

    if item_id == "herb_crystallotus":
        # 다층 발광 수정 연꽃잎 + 중앙 프리즘 꽃봉오리
        lot_r = RAMPS["crystal"]
        leaf_r = make_ramp("#143E4A", "#1C6E7C", "#2CA4B4", "#6CE0EC", "#D8FCFF")
        # 바닥 연잎 받침
        fill_ellipse(c, 16, 25, 9.5, 2.5, leaf_r.dark)
        fill_ellipse(c, 15, 24, 8.0, 1.8, leaf_r.base)
        # 바깥 꽃잎 4장
        for pts in (
            ((16, 24), (5, 19), (7, 13), (12, 17)),
            ((16, 24), (27, 19), (25, 13), (20, 17)),
            ((16, 24), (8, 11), (12, 8), (15, 16)),
            ((16, 24), (24, 11), (20, 8), (17, 16)),
        ):
            fill_polygon(c, pts, lot_r.base)
            draw_line(c, pts[1][0], pts[1][1], pts[2][0], pts[2][1], lot_r.spec)
        # 중앙 프리즘 꽃봉오리
        fill_polygon(c, ((16, 6), (20, 15), (16, 23), (12, 15)), lot_r.light)
        fill_polygon(c, ((16, 6), (16, 23), (12, 15)), lot_r.spec)
        _sparkle(c, 16, 9, (255, 255, 255, 255), lot_r.light, span=1)
        return apply_outline(c, lot_r.outline)

    if item_id == "herb_starflower":
        # 5각 황금 별꽃 3송이 + 암록 줄기 + 백색 발광 수술
        star_r = make_ramp("#4A3614", "#B88C1E", "#F6E284", "#FFF4A8", "#FFFFFF")
        stem_r = RAMPS["leaves"]
        draw_line(c, 16, 27, 11, 12, stem_r.base, thickness=2)
        draw_line(c, 16, 27, 22, 15, stem_r.base, thickness=2)
        draw_line(c, 16, 27, 16, 20, stem_r.light, thickness=2)
        for fx, fy, fr in ((11, 10, 5.2), (22, 14, 4.4), (16, 21, 3.8)):
            pts = []
            for i in range(10):
                ang = math.radians(i * 36.0 - 90.0)
                rad = fr if (i % 2 == 0) else fr * 0.44
                pts.append((fx + math.cos(ang) * rad, fy + math.sin(ang) * rad))
            fill_polygon(c, pts, star_r.base)
            fill_circle(c, fx, fy, fr * 0.38, star_r.light)
            set_px(c, fx, fy, (255, 255, 255, 255))
        _sparkle(c, 11, 10, (255, 255, 255, 255), star_r.light, span=1)
        return apply_outline(c, star_r.outline)

    # herb_bloodthorn: 층이 진 진홍 장미 꽃봉오리 + 날카로운 양옆 가시
    bt_r = make_ramp("#3C0C18", "#84182E", "#C43048", "#EB5872", "#FFBCC8")
    draw_line(c, 16, 27, 16, 13, bt_r.dark, thickness=2)
    for ty, span in ((23, 6), (19, 7)):
        fill_polygon(c, ((16, ty), (16 - span, ty - 3), (16 - span + 3, ty + 1)), bt_r.light)
        fill_polygon(c, ((16, ty), (16 + span, ty - 3), (16 + span - 3, ty + 1)), bt_r.base)
    # 겹잎 붉은 가시 장미 꽃봉오리
    fill_polygon(c, ((16, 5), (23, 11), (20, 17), (16, 19), (12, 17), (9, 11)), bt_r.base)
    fill_polygon(c, ((12, 8), (16, 5), (16, 15), (10, 12)), bt_r.light)
    fill_polygon(c, ((16, 9), (20, 11), (16, 16), (13, 12)), bt_r.dark)
    set_px(c, 15, 11, bt_r.spec)
    set_px(c, 13, 8, (255, 224, 232, 255))
    set_px(c, 16, 4, bt_r.spec)
    return apply_outline(c, bt_r.outline)


# ---------------------------------------------------------------------------
# 6. 수정 / 보석 / 파편 / 프리즘 8종
# ---------------------------------------------------------------------------


def _render_crystal_gem(item_id: str) -> Image.Image:
    c = new_canvas()

    if item_id == "crystal_shard":
        r = RAMPS["crystal"]
        # 작은 모암 위 3개의 각진 청록 수정 기둥
        fill_polygon(c, ((8, 25), (14, 21), (22, 22), (24, 26), (10, 27)), RAMPS["slate"].base)
        fill_polygon(c, ((6, 22), (5, 12), (9, 8), (13, 15), (12, 23)), r.base)
        fill_polygon(c, ((5, 12), (9, 8), (9, 22), (6, 22)), r.light)
        fill_polygon(c, ((12, 22), (14, 6), (18, 4), (21, 13), (18, 23)), r.base)
        fill_polygon(c, ((14, 6), (18, 4), (16, 22), (12, 22)), r.light)
        draw_line(c, 15, 7, 15, 18, r.spec)
        fill_polygon(c, ((18, 23), (21, 14), (25, 11), (26, 20), (22, 24)), r.dark)
        draw_line(c, 21, 14, 24, 12, r.light)
        _sparkle(c, 17, 6, (255, 255, 255, 255), r.light, span=1)
        return apply_outline(c, r.outline)

    if item_id == "ice_crystal":
        r = RAMPS["ice"]
        # 6각 대칭 얼음 결정 마름모 + 방사형 결정 뿔
        fill_polygon(c, ((16, 4), (22, 12), (22, 20), (16, 27), (10, 20), (10, 12)), r.base)
        fill_polygon(c, ((16, 4), (16, 27), (10, 20), (10, 12)), r.light)
        fill_polygon(c, ((16, 6), (18, 13), (13, 13)), (255, 255, 255, 255))
        # 바깥 얼음 결정 가지
        for dx, dy in ((-8, -4), (8, -4), (-8, 4), (8, 4)):
            draw_line(c, 16, 15, 16 + dx, 15 + dy, r.spec, thickness=2)
            draw_line(c, 16, 15, 16 + dx, 15 + dy, (255, 255, 255, 210))
        _sparkle(c, 16, 15, (255, 255, 255, 255), r.light, span=2)
        return apply_outline(c, r.outline)

    if item_id == "mana_crystal":
        r = RAMPS["amethyst"]
        # 공중에 뜬 날씬한 육각 마나 결정 + 주위 마력 입자
        fill_polygon(c, ((16, 4), (21, 11), (20, 22), (16, 27), (11, 22), (11, 11)), r.base)
        fill_polygon(c, ((16, 4), (16, 27), (11, 22), (11, 11)), r.light)
        fill_polygon(c, ((16, 4), (21, 11), (16, 15)), r.spec)
        draw_line(c, 12, 12, 16, 6, (255, 250, 255, 255))
        draw_line(c, 11, 16, 21, 16, r.dark)
        _sparkle(c, 7, 10, (255, 255, 255, 255), r.light, span=1)
        _sparkle(c, 25, 20, RAMPS["aether"].spec, r.light, span=1)
        return apply_outline(c, r.outline)

    if item_id == "amber_gem":
        r = RAMPS["amber"]
        # 컷팅된 물방울/팔각 호박 보석
        fill_polygon(c, ((16, 5), (23, 12), (23, 21), (16, 27), (9, 21), (9, 12)), r.base)
        fill_polygon(c, ((16, 5), (16, 27), (9, 21), (9, 12)), r.light)
        fill_polygon(c, ((16, 9), (20, 14), (20, 19), (16, 23), (12, 19), (12, 14)), r.light)
        fill_polygon(c, ((16, 9), (16, 16), (12, 14)), r.spec)
        set_px(c, 13, 12, (255, 255, 238, 255))
        set_px(c, 14, 12, (255, 252, 224, 255))
        set_px(c, 19, 21, r.dark)
        return apply_outline(c, r.outline)

    if item_id == "rune_fragment":
        r = RAMPS["rune"]
        st = RAMPS["slate"]
        # 깨진 고대 청색 룬 석판 삼각 조각
        fill_polygon(c, ((7, 25), (9, 11), (19, 5), (25, 13), (20, 22), (14, 26)), st.base)
        c = apply_shading_pass(c, st, dither=False)
        draw_line(c, 16, 9, 16, 21, r.spec, thickness=2)
        draw_line(c, 16, 10, 21, 14, r.light, thickness=2)
        draw_line(c, 16, 15, 11, 19, r.light, thickness=2)
        _sparkle(c, 16, 15, (255, 255, 255, 255), r.light, span=1)
        _apply_bright_rim(c, (150, 186, 248, 165), sides="tl")
        return apply_outline(c, r.outline)

    if item_id == "magma_shard":
        br = make_ramp("#381818", "#2B1920", "#4A2424", "#74342E", "#AC5446")
        fr = RAMPS["fire"]
        # 검은 현무암 파편 속 타오르는 용암 균열
        fill_polygon(c, ((15, 4), (23, 12), (25, 22), (16, 27), (7, 22), (9, 11)), br.dark)
        fill_polygon(c, ((15, 4), (16, 18), (7, 22), (9, 11)), br.base)
        draw_line(c, 15, 6, 14, 15, fr.light, thickness=2)
        draw_line(c, 14, 15, 21, 20, fr.base, thickness=2)
        draw_line(c, 14, 15, 10, 22, fr.light, thickness=2)
        draw_line(c, 15, 8, 14, 15, fr.spec)
        set_px(c, 14, 16, (255, 255, 220, 255))
        set_px(c, 22, 10, fr.spec)
        set_px(c, 24, 6, fr.base)
        _apply_bright_rim(c, (244, 134, 68, 150), sides="tl")
        return apply_outline(c, (108, 42, 32, 255))

    if item_id == "prism_shard":
        # 날카로운 분광 파편: 유리빛 창 + 대각 무지개 스펙트럼 띠
        r = RAMPS["glass"]
        fill_polygon(c, ((7, 24), (13, 10), (24, 5), (22, 17), (15, 25)), r.base)
        # 대각 무지개 굴절 띠
        bands = (
            ((12, 14), (20, 9), (244, 114, 182, 255)),
            ((10, 17), (22, 11), (250, 204, 21, 255)),
            ((9, 20), (21, 14), (56, 224, 240, 255)),
            ((12, 22), (19, 18), (167, 139, 250, 255)),
        )
        for p0, p1, col in bands:
            draw_line(c, p0[0], p0[1], p1[0], p1[1], col, thickness=2)
        draw_line(c, 12, 11, 23, 6, (255, 255, 255, 255))
        _sparkle(c, 23, 6, (255, 255, 255, 255), r.light, span=1)
        return apply_outline(c, r.outline)

    # arbiter_prism: 장엄한 삼각 유리/시안 심판 프리즘 + 무지개 굴절 광선
    r = RAMPS["crystal"]
    # 양옆 굴절 광선 (외곽선 적용 전에 합성해 깔끔하게)
    beam = new_canvas()
    draw_line(beam, 4, 19, 12, 16, (255, 255, 255, 215))
    draw_line(beam, 20, 15, 28, 12, (251, 113, 133, 225))
    draw_line(beam, 20, 17, 28, 16, (250, 204, 21, 225))
    draw_line(beam, 20, 19, 28, 21, (56, 189, 248, 225))
    draw_line(beam, 20, 21, 27, 25, (192, 132, 252, 220))
    # 본체 정삼각 프리즘
    fill_polygon(c, ((16, 4), (25, 25), (7, 25)), r.base)
    fill_polygon(c, ((16, 4), (16, 25), (7, 25)), r.light)
    fill_polygon(c, ((16, 9), (20, 22), (12, 22)), (220, 252, 255, 255))
    fill_diamond(c, 16, 17, 2.5, 3.0, (255, 255, 255, 255))
    draw_line(c, 16, 5, 8, 24, (255, 255, 255, 240))
    c = apply_outline(c, r.outline)
    return stamp_overlay(beam, c)


# ---------------------------------------------------------------------------
# 7. 건축/가공 자재 6종
# ---------------------------------------------------------------------------


def _render_refined_mat(item_id: str) -> Image.Image:
    c = new_canvas()

    if item_id == "stone_brick":
        r = RAMPS["stone"]
        # 입체 직사각 석재 벽돌 1장(앞면에 줄눈/모서리 베벨)
        fill_polygon(c, ((5, 13), (17, 8), (27, 13), (15, 18)), r.light)
        fill_polygon(c, ((5, 13), (15, 18), (15, 25), (5, 20)), r.base)
        fill_polygon(c, ((15, 18), (27, 13), (27, 20), (15, 25)), r.dark)
        draw_line(c, 5, 13, 15, 18, r.spec)
        draw_line(c, 15, 18, 27, 13, r.light)
        draw_vline(c, 15, 18, 25, r.light)
        # 미세 석재 균열 & 기포
        draw_line(c, 10, 18, 12, 21, r.dark)
        set_px(c, 21, 18, r.base)
        set_px(c, 18, 11, r.spec)
        return apply_outline(c, r.outline)

    if item_id == "slate_brick":
        r = RAMPS["slate"]
        # 고대 점판 벽돌: 짙은 남회색 각진 직사각 벽돌 + 음각 프레임 + 4개 리벳 + 밝은 림
        fill_polygon(c, ((5, 13), (17, 8), (27, 13), (15, 18)), r.base)
        fill_polygon(c, ((5, 13), (15, 18), (15, 25), (5, 20)), r.dark)
        fill_polygon(c, ((15, 18), (27, 13), (27, 20), (15, 25)), r.outline)
        # 윗면 각인 마름모 & 테두리 하이라이트
        draw_line(c, 9, 13, 17, 10, r.spec)
        draw_line(c, 17, 10, 23, 13, r.light)
        draw_line(c, 23, 13, 15, 16, r.light)
        draw_line(c, 15, 16, 9, 13, r.spec)
        draw_line(c, 5, 13, 17, 8, (186, 198, 224, 255))
        draw_line(c, 5, 13, 15, 18, (170, 184, 212, 255))
        draw_vline(c, 15, 18, 25, r.light)
        # 네 모서리 금속 리벳 점
        for rx, ry in ((16, 10), (10, 13), (22, 13), (15, 15)):
            set_px(c, rx, ry, (214, 224, 242, 255))
        return apply_outline(c, (88, 98, 128, 255))

    if item_id == "glass_pane":
        # 창틀이 있는 맑은 유리판 (사선 반사 줄무늬 + 반투명 하늘색 유리)
        gr = RAMPS["glass"]
        fr = RAMPS["wood"]
        fill_rect(c, 6, 6, 25, 25, fr.base)
        fill_rect(c, 8, 8, 23, 23, (124, 198, 236, 175))
        # 유리 안쪽 밝은 그라디언트 반사 사선
        for d in range(-4, 12):
            x, y = 8 + d, 22 - d
            if 8 <= x <= 23 and 8 <= y <= 23:
                set_px(c, x, y, (238, 250, 255, 235))
                if x + 1 <= 23:
                    set_px(c, x + 1, y, (206, 238, 255, 195))
        draw_line(c, 17, 23, 23, 17, (255, 255, 255, 230))
        # 창틀 하이라이트/그림자 & 중앙 십자 살
        draw_hline(c, 6, 25, 6, fr.light)
        draw_vline(c, 6, 6, 25, fr.light)
        draw_hline(c, 6, 25, 25, fr.dark)
        draw_vline(c, 25, 6, 25, fr.dark)
        draw_hline(c, 8, 23, 16, fr.dark)
        draw_vline(c, 16, 8, 23, fr.dark)
        draw_hline(c, 8, 23, 15, fr.base)
        draw_vline(c, 15, 8, 23, fr.base)
        return apply_outline(c, gr.outline)

    if item_id == "timber_beam":
        # 가공된 대각 목재 들보 + 철제 결속 밴드 2줄 & 볼트
        wr = RAMPS["pine"]
        ir = RAMPS["steel_dark"]
        fill_polygon(c, ((4, 21), (20, 6), (26, 11), (10, 26)), wr.base)
        fill_polygon(c, ((4, 21), (10, 26), (10, 27), (4, 23)), wr.dark)
        # 단면 사각 끝부분
        fill_polygon(c, ((4, 21), (7, 18), (12, 23), (10, 26)), wr.light)
        draw_line(c, 6, 21, 21, 7, wr.light)
        draw_line(c, 9, 23, 24, 9, wr.dark)
        # 철제 결속 밴드 2개
        for bx, by in ((11, 14), (19, 7)):
            draw_line(c, bx, by, bx + 5, by + 5, ir.base, thickness=2)
            set_px(c, bx + 1, by + 1, ir.spec)
            set_px(c, bx + 4, by + 4, ir.outline)
        return apply_outline(c, wr.outline)

    if item_id == "reinforced_plate":
        # 모깎기 사각 강철 판금 + 중앙 리브 + 4개 밝은 리벳
        r = RAMPS["steel_dark"]
        fill_polygon(c, ((8, 5), (23, 5), (27, 9), (27, 23), (23, 27), (8, 27), (4, 23), (4, 9)), r.base)
        c = apply_shading_pass(c, r, dither=False)
        # 안쪽 베벨 테두리
        draw_hline(c, 9, 22, 7, r.spec)
        draw_vline(c, 6, 10, 22, r.light)
        draw_hline(c, 9, 22, 25, r.dark)
        draw_vline(c, 25, 10, 22, r.dark)
        # 대각 광택 & 중앙 엠보스 능선
        draw_line(c, 9, 21, 21, 9, r.light, thickness=2)
        draw_line(c, 10, 21, 22, 9, (226, 236, 248, 210))
        draw_hline(c, 9, 22, 16, r.dark)
        draw_hline(c, 9, 22, 15, r.light)
        for rx, ry in ((9, 9), (22, 9), (9, 22), (22, 22)):
            fill_circle(c, rx, ry, 1.1, RAMPS["iron"].light)
            set_px(c, rx, ry - 1 if ry > 15 else ry, (255, 255, 255, 255))
        return apply_outline(c, r.outline)

    # steel_rivet: 육각 볼트 와셔와 금속 광택이 뚜렷한 강철 리벳 2종 조합(버섯 느낌 탈피)
    r = RAMPS["iron"]
    sd = RAMPS["steel_dark"]
    # 좌하단 작은 리벳 1개(기울어진 금속 못 형태)
    fill_polygon(c, ((6, 19), (11, 16), (14, 19), (9, 22)), r.base)
    fill_polygon(c, ((8, 21), (12, 19), (15, 24), (11, 26)), sd.dark)
    draw_line(c, 7, 19, 11, 16, r.spec)
    draw_line(c, 10, 22, 13, 25, r.light)
    # 우상단 큰 주 강철 리벳 (평평한 금속 갓 + 와셔 테두리 + 홈 낸 샤프트)
    fill_rect(c, 15, 13, 21, 23, sd.base)
    for ty in (15, 18, 21):
        draw_hline(c, 15, 21, ty, sd.dark)
        draw_hline(c, 15, 19, ty - 1, r.base)
    draw_vline(c, 16, 14, 22, r.light)
    # 갓 아래 평평한 금속 림
    fill_ellipse(c, 18, 13, 7.2, 2.5, sd.dark)
    fill_ellipse(c, 18, 11, 7.0, 3.0, r.base)
    fill_ellipse(c, 17, 10, 5.2, 1.9, r.light)
    draw_hline(c, 14, 20, 9, r.spec)
    draw_line(c, 15, 11, 21, 11, sd.outline)  # 드라이버/리벳 각인 선
    set_px(c, 15, 9, (255, 255, 255, 255))
    return apply_outline(c, sd.outline)


# ---------------------------------------------------------------------------
# 8. 가죽 / 모피 / 털 / 천 / 실 12종
# ---------------------------------------------------------------------------


def _render_hide_cloth(item_id: str) -> Image.Image:
    c = new_canvas()

    if item_id in ("treated_leather", "frost_leather"):
        r = RAMPS["leather"] if item_id == "treated_leather" else RAMPS["frost_iron"]
        # 네 귀퉁이가 뻗은 무두질 가죽 시트 + 박음질 테두리
        pts = ((6, 7), (12, 10), (19, 10), (25, 7), (23, 15), (26, 24), (19, 22), (12, 22), (6, 25), (8, 15))
        fill_polygon(c, pts, r.base)
        c = apply_shading_pass(c, r, dither=False)
        # 박음질 스티치 점선
        stitch_c = RAMPS["parchment"].light if item_id == "treated_leather" else (240, 252, 255, 255)
        for sx in (10, 14, 18, 22):
            set_px(c, sx, 12, stitch_c)
            set_px(c, sx, 20, stitch_c)
        for sy in (14, 18):
            set_px(c, 9, sy, stitch_c)
            set_px(c, 22, sy, stitch_c)
        if item_id == "frost_leather":
            _sparkle(c, 15, 15, (255, 255, 255, 255), r.light, span=1)
        return apply_outline(c, r.outline)

    if item_id in ("wolf_pelt", "frost_pelt", "frost_tyrant_pelt"):
        if item_id == "wolf_pelt":
            # 늑대 가죽: 날렵한 귀와 긴 꼬리 끝 실루엣
            r = make_ramp("#38322E", "#5C544E", "#7C746C", "#ABA29A", "#DED6CC")
            pts = (
                (11, 5), (14, 9), (18, 9), (21, 5), (23, 12), (25, 16),
                (22, 21), (18, 23), (16, 28), (13, 23), (9, 21), (7, 16), (9, 12),
            )
            fill_polygon(c, pts, r.base)
            c = apply_shading_pass(c, r, dither=False)
            draw_vline(c, 16, 10, 26, r.dark)
            for y in (13, 17):
                draw_line(c, 12, y, 16, y - 2, r.light)
                draw_line(c, 16, y - 2, 20, y, r.light)
            return apply_outline(c, r.outline)
        if item_id == "frost_pelt":
            # 한빙 모피: 어깨/허리/다리 홈과 털 끝이 뚜렷하게 갈라진 설산 모피 가죽
            r = make_ramp("#38506C", "#8AA8C6", "#C8DCF0", "#E8F4FC", "#FFFFFF")
            pts = (
                (8, 6), (12, 9), (16, 8), (20, 9), (24, 6),
                (26, 11), (22, 14), (23, 18), (26, 22), (22, 24),
                (19, 27), (16, 24), (13, 27), (10, 24),
                (6, 22), (9, 18), (10, 14), (6, 11),
            )
            fill_polygon(c, pts, r.base)
            c = apply_shading_pass(c, r, dither=False)
            # 중앙 등줄기 & 털결 음영 (wolf_pelt/frost_tyrant_pelt와 구별되는 연한 청백 설피)
            draw_vline(c, 16, 10, 23, r.dark)
            draw_vline(c, 15, 11, 22, r.light)
            for y in (13, 17, 21):
                draw_line(c, 11, y, 16, y - 2, (255, 255, 255, 255))
                draw_line(c, 16, y - 2, 21, y, r.dark)
            # 하단 복슬한 털끝 하이라이트
            for tx, ty in ((10, 23), (13, 26), (19, 26), (22, 23)):
                set_px(c, tx, ty, (255, 255, 255, 255))
            return apply_outline(c, r.outline)
        # frost_tyrant_pelt: 넓은 갈기 견장과 뾰족한 빙결 스파이크가 돋보이는 보스 모피
        r = RAMPS["ice"]
        pts = (
            (8, 5), (12, 8), (16, 4), (20, 8), (24, 5), (28, 12), (25, 17),
            (27, 23), (21, 25), (16, 28), (11, 25), (5, 23), (7, 17), (4, 12),
        )
        fill_polygon(c, pts, r.base)
        c = apply_shading_pass(c, r, dither=False)
        draw_vline(c, 16, 8, 25, (28, 58, 112, 255))
        draw_line(c, 10, 12, 16, 9, (255, 255, 255, 255))
        draw_line(c, 16, 9, 22, 12, (255, 255, 255, 255))
        for y in (16, 21):
            draw_line(c, 10, y, 16, y - 2, r.spec)
            draw_line(c, 16, y - 2, 22, y, r.light)
        fill_diamond(c, 16, 13, 2.2, 2.8, (236, 250, 255, 255))
        _sparkle(c, 16, 13, (255, 255, 255, 255), r.light, span=1)
        return apply_outline(c, r.outline)

    if item_id == "yeti_fur":
        r = RAMPS["snow"]
        # 폭신한 뭉게구름 같은 예티 털뭉치
        for cx, cy, rad in ((11, 18, 5.2), (16, 13, 6.0), (21, 18, 5.2), (16, 20, 5.0)):
            fill_circle(c, cx, cy, rad, r.base)
        c = apply_shading_pass(c, r, dither=False)
        for cx, cy in ((13, 12), (18, 14), (11, 17), (19, 19)):
            set_px(c, cx, cy, (255, 255, 255, 255))
            set_px(c, cx + 1, cy + 1, r.dark)
        return apply_outline(c, r.outline)

    if item_id == "woven_cloth":
        r = RAMPS["cloth"]
        # 깔끔하게 접어 쌓은 직조 리넨 천 더미
        fill_polygon(c, ((6, 16), (15, 9), (26, 13), (17, 21)), r.light)
        fill_polygon(c, ((6, 16), (17, 21), (17, 25), (6, 20)), r.base)
        fill_polygon(c, ((17, 21), (26, 13), (26, 17), (17, 25)), r.dark)
        # 직조 격자 결 & 접힘선
        add_dither(c, r.light, r.base, x0=9, y0=12, x1=23, y1=18, pattern="checker")
        draw_line(c, 6, 18, 17, 23, r.dark)
        draw_line(c, 17, 23, 26, 15, r.outline)
        draw_line(c, 15, 9, 26, 13, r.spec)
        return apply_outline(c, r.outline)

    if item_id == "goblin_cloth":
        r = make_ramp("#3A3A24", "#686648", "#A3A380", "#C8C8A4", "#E6E6CE")
        # 기워 붙인 낡은 고블린 천 조각 + 삐뚤빼뚤한 바느질 패치
        fill_polygon(c, ((6, 9), (23, 7), (26, 18), (22, 21), (24, 26), (14, 24), (8, 26), (6, 19)), r.base)
        c = apply_shading_pass(c, r, dither=False)
        fill_rect(c, 13, 13, 20, 19, RAMPS["dirt"].base)
        for sx in (13, 16, 19):
            set_px(c, sx, 13, RAMPS["bone"].light)
            set_px(c, sx, 19, RAMPS["bone"].light)
        set_px(c, 13, 16, RAMPS["bone"].light)
        set_px(c, 20, 16, RAMPS["bone"].light)
        return apply_outline(c, r.outline)

    if item_id == "shadow_cloth":
        r = RAMPS["shadow"]
        # 찢겨 펄럭이는 어두운 천조각 + 또렷한 내부 주름 음영 & 청보라 림
        fill_polygon(c, ((6, 9), (22, 6), (25, 14), (21, 18), (24, 26), (16, 22), (12, 27), (7, 20)), r.dark)
        fill_polygon(c, ((8, 10), (20, 8), (19, 17), (9, 19)), r.base)
        fill_polygon(c, ((12, 18), (20, 17), (22, 24), (15, 21)), r.base)
        draw_line(c, 10, 12, 18, 10, r.spec)
        draw_line(c, 13, 16, 21, 14, r.light)
        set_px(c, 16, 12, r.light)
        _apply_bright_rim(c, (186, 196, 255, 205), sides="tl")
        return apply_outline(c, (96, 90, 170, 255))

    if item_id == "shadow_silk":
        r = RAMPS["shadow_silk"]
        # 흐르는 듯한 S-커브 고급 암영 비단 스카프/천자락 (보석 팔각형 탈피!)
        fill_polygon(c, ((5, 11), (13, 6), (22, 8), (19, 14), (10, 14)), r.base)
        fill_polygon(c, ((10, 12), (21, 12), (26, 19), (20, 25), (12, 20)), r.dark)
        fill_polygon(c, ((14, 14), (24, 19), (22, 26), (13, 25), (8, 19)), r.base)
        # 부드러운 비단 주름 & 화려한 라벤더 광택
        draw_line(c, 7, 11, 16, 8, r.spec, thickness=2)
        draw_line(c, 12, 14, 22, 17, r.light, thickness=2)
        draw_line(c, 10, 20, 19, 23, r.spec)
        set_px(c, 24, 20, r.light)
        _apply_bright_rim(c, (206, 178, 255, 210), sides="tl")
        return apply_outline(c, (118, 86, 184, 255))

    if item_id == "spider_silk":
        r = RAMPS["silk"]
        # 유기적으로 얽힌 은빛 야생 거미줄 타래 + 이슬 방울(자전거 바퀴 탈피 & >=6색)
        # 은은한 반투명 솜털 중심
        fill_ellipse(c, 16, 16, 6.2, 5.0, (206, 218, 234, 120))
        fill_ellipse(c, 14, 15, 3.8, 3.0, (240, 246, 255, 140))
        # 비대칭으로 길게 뻗은 거미줄 가닥
        strands = (
            ((5, 9), (16, 14), (26, 7)),
            ((6, 22), (15, 17), (27, 18)),
            ((11, 5), (17, 16), (22, 27)),
            ((8, 15), (18, 12), (25, 24)),
        )
        for p0, p1, p2 in strands:
            draw_line(c, p0[0], p0[1], p1[0], p1[1], r.light)
            draw_line(c, p1[0], p1[1], p2[0], p2[1], r.base)
        # 늘어진 곡선 이음줄
        draw_line(c, 10, 10, 19, 10, r.spec)
        draw_line(c, 9, 19, 18, 22, r.light)
        draw_line(c, 19, 10, 23, 18, r.dark)
        draw_line(c, 10, 11, 9, 19, r.dark)
        # 맺힌 이슬 방울 반짝임
        set_px(c, 14, 12, (255, 255, 255, 255))
        set_px(c, 21, 14, (196, 238, 255, 255))
        set_px(c, 12, 20, (196, 238, 255, 255))
        set_px(c, 17, 17, (255, 255, 255, 255))
        return apply_outline(c, r.outline)

    # silk_thread: 나무 실패(보빈)에 단단히 감긴 순백 비단실
    r = RAMPS["silk"]
    w = RAMPS["wood"]
    # 상/하 나무 실패 테두리
    fill_ellipse(c, 16, 8, 7.2, 2.6, w.base)
    fill_ellipse(c, 16, 7.5, 6.2, 1.8, w.light)
    fill_ellipse(c, 16, 23.5, 7.2, 2.8, w.dark)
    fill_ellipse(c, 16, 22.8, 6.5, 2.2, w.base)
    # 감긴 실 몸통
    fill_rect(c, 11, 9, 20, 22, r.base)
    for y in range(10, 22, 2):
        draw_hline(c, 11, 20, y, r.light if (y // 2) % 2 == 0 else r.dark)
    draw_vline(c, 13, 10, 21, (255, 255, 255, 255))
    # 흘러나온 실 가닥
    draw_line(c, 20, 20, 25, 24, r.spec)
    draw_line(c, 25, 24, 27, 22, r.light)
    return apply_outline(c, w.outline)


# ---------------------------------------------------------------------------
# 9. 몬스터 전리품 / 보스 핵 / 인장 / 정수 15종
# ---------------------------------------------------------------------------


def _render_monster_drop(item_id: str) -> Image.Image:
    c = new_canvas()

    if item_id == "bloodwolf_fang":
        bone = RAMPS["bone"]
        blood = RAMPS["blood"]
        # 사나운 굽은 송곳니 + 날카로운 진홍 핏방울 코팅
        fill_polygon(c, ((8, 6), (16, 6), (22, 13), (25, 25), (17, 22), (10, 14)), bone.base)
        fill_polygon(c, ((8, 6), (15, 7), (16, 17), (10, 14)), bone.light)
        draw_line(c, 9, 7, 15, 13, bone.spec)
        # 뿌리 잇몸 & 송곳니 끝 피 묻음
        fill_polygon(c, ((8, 6), (16, 6), (15, 10), (9, 11)), blood.dark)
        fill_polygon(c, ((21, 18), (25, 25), (19, 22)), blood.base)
        set_px(c, 23, 22, blood.spec)
        set_px(c, 25, 27, blood.base)
        return apply_outline(c, blood.outline)

    if item_id == "boar_tusk":
        bone = RAMPS["bone"]
        # 두툼하고 짧게 위로 휜 멧돼지 엄니 (혈랑 송곳니와 방향/두께 대비)
        fill_polygon(c, ((6, 22), (10, 17), (18, 13), (24, 6), (25, 13), (19, 22), (10, 26)), bone.base)
        fill_polygon(c, ((6, 22), (10, 17), (18, 13), (24, 6), (18, 18), (9, 22)), bone.light)
        draw_line(c, 12, 16, 23, 7, bone.spec)
        # 뿌리 어두운 주름 밴드
        draw_line(c, 9, 18, 12, 25, RAMPS["dirt"].base, thickness=2)
        draw_line(c, 12, 16, 15, 23, bone.dark)
        return apply_outline(c, bone.outline)

    if item_id == "bat_wing":
        r = make_ramp("#646E8C", "#2C3246", "#454D66", "#6A7596", "#A4B2D4")
        # 뼈대가 뚜렷한 박쥐 가죽 날개막
        bone_pts = ((5, 10), (14, 7), (25, 10))
        fill_polygon(c, ((5, 10), (14, 7), (25, 10), (26, 22), (21, 19), (16, 25), (11, 20), (6, 23)), r.dark)
        fill_polygon(c, ((6, 11), (14, 8), (15, 22), (11, 19), (7, 21)), r.base)
        # 날개 뼈 살(arm + fingers)
        draw_line(c, 5, 10, 14, 7, r.spec, thickness=2)
        draw_line(c, 14, 7, 25, 10, r.light, thickness=2)
        draw_line(c, 14, 8, 16, 24, r.light)
        draw_line(c, 14, 8, 22, 19, r.light)
        draw_line(c, 14, 8, 10, 20, r.light)
        set_px(c, 14, 6, (226, 232, 246, 255))
        return apply_outline(c, r.outline)

    if item_id == "slime_gel":
        r = RAMPS["slime"]
        # 반투명 탱글탱글한 돔형 슬라임 젤 덩어리 + 기포 & 광택 호
        fill_polygon(c, ((6, 24), (5, 18), (9, 11), (16, 9), (23, 11), (27, 18), (25, 24), (16, 26)), (74, 222, 128, 215))
        fill_ellipse(c, 16, 22, 9.0, 3.0, r.dark)
        fill_circle(c, 14, 15, 4.0, (134, 239, 172, 215))
        # 반짝이는 젤리 하이라이트 아크
        draw_line(c, 10, 15, 13, 12, (255, 255, 255, 240), thickness=2)
        set_px(c, 10, 18, (255, 255, 255, 210))
        # 내부 기포
        fill_circle(c, 20, 18, 1.3, r.spec)
        set_px(c, 16, 20, r.spec)
        return apply_outline(c, r.outline)

    if item_id == "toxic_mucus":
        r = RAMPS["poison"]
        # 축 늘어지며 뚝뚝 떨어지는 형광 연두 맹독 점액(슬라임 젤과 형태 대비)
        fill_ellipse(c, 16, 13, 9.0, 4.5, r.base)
        fill_capsule(c, 9, 14, 9, 23, 2.0, r.base)
        fill_capsule(c, 16, 15, 16, 26, 2.4, r.light)
        fill_capsule(c, 23, 14, 23, 20, 1.6, r.dark)
        set_px(c, 12, 12, r.spec)
        set_px(c, 15, 12, r.spec)
        set_px(c, 16, 25, r.spec)
        # 피어오르는 독성 기포
        fill_circle(c, 11, 7, 1.3, r.light)
        set_px(c, 22, 6, r.spec)
        return apply_outline(c, r.outline)

    if item_id == "arachne_gland":
        r = RAMPS["poison"]
        ch = RAMPS["obsidian"]
        # 키틴질 집게 껍질이 양옆에서 감싸 쥔 발광 연두 독샘 주머니 + 독방울
        fill_ellipse(c, 16, 15, 7.6, 6.8, r.base)
        c = apply_shading_pass(c, r, dither=False)
        # 양옆에서 파고드는 검은 키틴질 엄니 갈비대
        fill_polygon(c, ((6, 12), (10, 6), (13, 13), (9, 17)), ch.base)
        draw_line(c, 7, 11, 10, 7, ch.spec)
        fill_polygon(c, ((26, 12), (22, 6), (19, 13), (23, 17)), ch.dark)
        draw_line(c, 22, 7, 25, 11, ch.light)
        # 독액 내부 기포 광택 & 뚝뚝 떨어지는 끝
        fill_polygon(c, ((14, 21), (18, 21), (16, 26)), r.light)
        set_px(c, 16, 27, r.spec)
        set_px(c, 13, 13, (255, 255, 255, 255))
        set_px(c, 14, 14, r.spec)
        set_px(c, 19, 18, r.dark)
        return apply_outline(c, r.outline)

    if item_id == "treant_bark":
        r = RAMPS["dirt"]
        g = RAMPS["leaves"]
        # 거친 세로 껍질 무늬의 갑옷 같은 나무 껍질 판 + 이끼 새싹
        fill_polygon(c, ((7, 8), (16, 5), (24, 9), (25, 23), (17, 27), (8, 24)), r.base)
        c = apply_shading_pass(c, r, dither=False)
        for vx in (11, 16, 20):
            draw_line(c, vx, 9, vx + (1 if vx == 11 else -1), 24, r.dark, thickness=2)
            draw_line(c, vx - 1, 10, vx, 22, r.light)
        # 얹힌 이끼와 작은 잎
        fill_ellipse(c, 11, 10, 3.0, 2.0, g.base)
        set_px(c, 10, 9, g.light)
        set_px(c, 22, 18, g.light)
        return apply_outline(c, r.outline)

    if item_id == "elder_heartwood":
        w = RAMPS["treant_wood"]
        g = RAMPS["emerald"]
        # 고목 심재: 울퉁불퉁한 고목 단면 속 생명의 에메랄드 균열과 심핵(도넛 타깃 탈피!)
        fill_polygon(c, ((6, 14), (9, 8), (16, 6), (24, 9), (26, 18), (21, 25), (12, 26), (6, 21)), RAMPS["dirt"].dark)
        fill_polygon(c, ((8, 15), (11, 10), (17, 9), (22, 11), (23, 18), (19, 23), (13, 23), (8, 20)), RAMPS["wood"].base)
        # 중심에서 갈라지는 에메랄드 수액 균열
        draw_line(c, 16, 16, 10, 11, g.base, thickness=2)
        draw_line(c, 16, 16, 22, 14, g.dark, thickness=2)
        draw_line(c, 16, 16, 14, 22, g.base, thickness=2)
        fill_diamond(c, 16, 16, 3.8, 3.6, g.base)
        fill_diamond(c, 16, 16, 2.0, 2.0, g.light)
        set_px(c, 15, 15, (255, 255, 240, 255))
        # 두 갈래 싱싱한 생명 새싹
        fill_polygon(c, ((20, 9), (26, 5), (24, 11)), w.light)
        set_px(c, 25, 6, g.spec)
        return apply_outline(c, w.outline)

    if item_id == "frostwyrm_scale":
        r = RAMPS["ice"]
        # 중앙 용골 능선과 톱니진 하단이 살아있는 빙룡 비늘
        fill_polygon(c, ((16, 4), (24, 11), (23, 19), (20, 23), (16, 27), (12, 23), (9, 19), (8, 11)), r.base)
        fill_polygon(c, ((16, 4), (16, 27), (12, 23), (9, 19), (8, 11)), r.light)
        fill_polygon(c, ((16, 12), (24, 11), (23, 19), (16, 27)), r.dark)
        draw_line(c, 16, 5, 16, 26, (240, 252, 255, 255))
        draw_line(c, 9, 13, 16, 17, r.spec)
        draw_line(c, 16, 17, 23, 13, r.base)
        draw_line(c, 10, 18, 16, 22, r.spec)
        _sparkle(c, 13, 10, (255, 255, 255, 255), r.light, span=1)
        return apply_outline(c, r.outline)

    if item_id == "obsidian_core":
        r = RAMPS["obsidian"]
        # 부유하는 각진 흑요석 핵 + 비대칭 파단 균열(십자선 탈피!)
        fill_polygon(c, ((16, 4), (24, 9), (26, 16), (22, 25), (16, 27), (9, 24), (6, 16), (8, 9)), r.dark)
        fill_polygon(c, ((16, 4), (16, 16), (6, 16), (8, 9)), r.base)
        draw_line(c, 16, 16, 10, 7, r.light, thickness=2)
        draw_line(c, 16, 16, 24, 12, r.light)
        draw_line(c, 16, 16, 20, 25, r.light)
        draw_line(c, 16, 16, 8, 20, r.base)
        fill_diamond(c, 16, 16, 4.6, 4.6, r.base)
        fill_diamond(c, 16, 16, 2.8, 2.8, r.light)
        fill_diamond(c, 16, 16, 1.4, 1.4, (255, 248, 255, 255))
        _apply_bright_rim(c, (206, 184, 255, 195), sides="tl")
        return apply_outline(c, (118, 86, 174, 255))

    if item_id == "obsidian_heart":
        # 화산 심장: 어두운 흑요석 심장 윤곽 + 밝은 보라/주황 림 & 용암 동맥
        obs = RAMPS["obsidian"]
        fr = RAMPS["fire"]
        fill_rect(c, 11, 5, 13, 9, obs.base)
        fill_rect(c, 18, 4, 21, 9, obs.base)
        fill_circle(c, 11.5, 12.5, 5.0, obs.dark)
        fill_circle(c, 20.0, 12.5, 5.0, obs.dark)
        fill_polygon(c, ((7, 14), (25, 14), (16, 27)), obs.dark)
        fill_circle(c, 16, 16, 4.8, fr.dark)
        fill_circle(c, 16, 16, 3.0, fr.base)
        fill_circle(c, 15, 15, 1.5, fr.spec)
        draw_line(c, 11, 11, 16, 16, fr.light)
        draw_line(c, 21, 12, 16, 16, fr.light)
        draw_line(c, 16, 18, 16, 25, fr.base)
        draw_line(c, 15, 19, 10, 18, fr.light)
        draw_line(c, 17, 19, 21, 20, fr.base)
        _apply_bright_rim(c, (250, 164, 88, 180), sides="tl")
        return apply_outline(c, (124, 62, 58, 255))

    if item_id == "ancient_rune_core":
        r = RAMPS["rune"]
        g = RAMPS["ancient_gold"]
        # 두터운 황금 자이로 고리 + 기울어진 내측 궤도 + 발광 청색 룬 코어(과녁 탈피!)
        fill_ellipse(c, 16, 16, 10.6, 10.6, g.dark)
        fill_ellipse(c, 16, 16, 8.2, 8.2, (22, 34, 60, 255))
        draw_line(c, 8, 9, 24, 23, g.light, thickness=2)
        draw_line(c, 9, 23, 23, 9, g.base)
        for rx, ry in ((16, 6), (26, 16), (16, 26), (6, 16)):
            set_px(c, rx, ry, g.spec)
        # 중앙 발광 룬 보석
        fill_diamond(c, 16, 16, 5.6, 5.6, r.dark)
        fill_diamond(c, 16, 16, 4.4, 4.4, r.base)
        fill_diamond(c, 16, 16, 2.4, 2.4, r.light)
        _sparkle(c, 16, 16, (255, 255, 255, 255), r.spec, span=1)
        return apply_outline(c, g.outline)

    if item_id == "warlord_seal":
        # 군주의 인장: 붉은 리본 꼬리 + 묵직한 황동/금빛 인장 메달 & 왕관 문양
        red = RAMPS["blood"]
        g = RAMPS["bronze"]
        fill_polygon(c, ((10, 20), (14, 20), (12, 27), (8, 26)), red.base)
        fill_polygon(c, ((17, 20), (21, 20), (23, 26), (19, 27)), red.dark)
        fill_circle(c, 16, 14, 8.4, g.base)
        fill_circle(c, 16, 14, 6.4, g.dark)
        fill_circle(c, 16, 14, 5.2, RAMPS["gold"].base)
        # 중앙 소형 왕관 양각
        fill_polygon(c, ((12, 16), (12, 12), (14, 14), (16, 11), (18, 14), (20, 12), (20, 16)), RAMPS["gold"].spec)
        draw_line(c, 9, 10, 13, 7, g.spec)
        return apply_outline(c, g.outline)

    if item_id == "void_essence":
        r = RAMPS["void"]
        # 소용돌이치는 공허 정수 구체 + 선명한 라벤더/마젠타 기운 꼬리
        fill_circle(c, 16, 16, 6.4, r.dark)
        fill_circle(c, 15, 15, 4.4, r.base)
        fill_circle(c, 14, 14, 2.2, (240, 224, 255, 255))
        # 바깥 회전 기운 띠(어두운 슬롯 위에서 강하게 돋보임)
        arc_pts = ((7, 19), (8, 12), (13, 7), (20, 6), (25, 10), (25, 17), (20, 24), (12, 25))
        for i in range(len(arc_pts)):
            p0 = arc_pts[i]
            p1 = arc_pts[(i + 1) % len(arc_pts)]
            if i in (0, 1, 2, 4, 5, 6):
                draw_line(c, p0[0], p0[1], p1[0], p1[1], r.spec if i in (1, 2, 5) else r.light, thickness=2)
        _sparkle(c, 24, 7, (255, 250, 255, 255), r.spec, span=1)
        return apply_outline(c, (124, 84, 206, 255))

    # blood_essence: 맥동하는 진홍 물방울형 선혈 정수
    r = RAMPS["bleed"]
    fill_polygon(c, ((16, 5), (23, 14), (23, 21), (16, 26), (9, 21), (9, 14)), r.dark)
    fill_polygon(c, ((16, 7), (21, 15), (20, 21), (16, 24), (11, 20), (11, 15)), r.base)
    fill_circle(c, 15, 17, 2.8, r.light)
    set_px(c, 14, 15, r.spec)
    set_px(c, 14, 16, (255, 244, 246, 255))
    # 소용돌이치는 핏방울 기운
    draw_line(c, 7, 12, 9, 8, r.light)
    draw_line(c, 23, 11, 26, 16, r.light)
    _sparkle(c, 24, 8, (255, 236, 240, 255), r.light, span=1)
    return apply_outline(c, r.outline)


# ---------------------------------------------------------------------------
# 10. 가루 / 진액 / 송진 / 제작 부품 / 양피지 / 잉크 / 밀 / 섬유 / 주머니 / 진주 14종
# ---------------------------------------------------------------------------


def _render_misc_resource(item_id: str) -> Image.Image:
    c = new_canvas()

    if item_id in ("sulfur_powder", "rune_dust", "star_dust"):
        if item_id == "sulfur_powder":
            r = RAMPS["sulfur"]
        elif item_id == "rune_dust":
            r = RAMPS["rune"]
        else:
            r = RAMPS["gold"]
        # 원뿔형 가루 더미 + 바닥에 흩어진 알갱이 + 반짝임
        fill_polygon(c, ((6, 23), (12, 14), (16, 11), (20, 14), (26, 23), (16, 26)), r.base)
        fill_polygon(c, ((6, 23), (12, 14), (16, 11), (15, 25)), r.light)
        add_dither(c, r.light, r.base, x0=7, y0=12, x1=24, y1=25, pattern="bayer2")
        draw_line(c, 16, 11, 25, 23, r.dark)
        set_px(c, 15, 13, r.spec)
        set_px(c, 13, 17, r.spec)
        set_px(c, 10, 25, r.base)
        set_px(c, 23, 25, r.dark)
        set_px(c, 27, 24, r.light)
        if item_id == "rune_dust":
            _sparkle(c, 12, 8, (255, 255, 255, 255), r.light, span=1)
            _sparkle(c, 22, 9, r.spec, r.light, span=1)
        elif item_id == "star_dust":
            _sparkle(c, 16, 7, (255, 255, 255, 255), r.spec, span=1)
            _sparkle(c, 10, 10, (255, 255, 228, 255), r.light, span=1)
            _sparkle(c, 23, 11, (255, 255, 228, 255), r.light, span=1)
        return apply_outline(c, r.outline)

    if item_id == "herb_extract":
        g = RAMPS["glass"]
        h = RAMPS["herb"]
        w = RAMPS["wood"]
        # 작은 유리 에센스 병 + 코르크 마개 + 진한 초록 약초 진액
        fill_rect(c, 13, 5, 18, 8, w.base)
        draw_hline(c, 13, 17, 5, w.light)
        fill_rect(c, 12, 9, 19, 12, g.light)
        fill_polygon(c, ((10, 14), (21, 14), (23, 23), (19, 27), (12, 27), (8, 23)), g.base)
        fill_polygon(c, ((9, 18), (22, 18), (22, 23), (19, 26), (12, 26), (9, 23)), h.base)
        draw_hline(c, 10, 21, 18, h.light)
        draw_vline(c, 11, 15, 24, (255, 255, 255, 215))
        set_px(c, 18, 22, h.spec)
        # 작은 잎 태그
        set_px(c, 21, 11, h.light)
        set_px(c, 22, 10, h.spec)
        return apply_outline(c, g.outline)

    if item_id == "resin_sap":
        r = RAMPS["amber"]
        w = RAMPS["pine"]
        # 작은 나뭇껍질 조각에 매달린 반짝이는 꿀빛 송진 방울
        fill_polygon(c, ((6, 9), (24, 6), (25, 10), (7, 13)), w.base)
        draw_line(c, 7, 9, 23, 6, w.light)
        fill_polygon(c, ((16, 10), (22, 18), (21, 24), (16, 27), (11, 24), (10, 18)), r.base)
        fill_polygon(c, ((16, 10), (16, 27), (11, 24), (10, 18)), r.light)
        draw_line(c, 12, 19, 14, 15, r.spec)
        set_px(c, 13, 17, (255, 255, 235, 255))
        return apply_outline(c, r.outline)

    if item_id == "bowstring":
        r = RAMPS["bone"]
        le = RAMPS["leather"]
        # 타원형으로 겹쳐 감아 허리를 가죽 끈으로 묶은 활시위 타래
        for cx, cy, rx, ry in ((16, 16, 6.2, 9.2), (16, 16, 4.0, 8.0)):
            for deg in range(0, 360, 8):
                rad = math.radians(deg)
                x = int(round(cx + math.cos(rad) * rx))
                y = int(round(cy + math.sin(rad) * ry))
                set_px(c, x, y, r.spec if (x < 16 and y < 14) else (r.light if y < 16 else r.base))
        # 허리 조임 가죽 띠
        fill_rect(c, 10, 15, 22, 17, le.base)
        draw_hline(c, 11, 20, 15, le.light)
        # 위쪽 매듭 고리 2개
        draw_line(c, 14, 7, 13, 4, r.spec)
        draw_line(c, 18, 7, 19, 4, r.light)
        return apply_outline(c, r.outline)

    if item_id == "quiver_frame":
        w = RAMPS["wood"]
        le = RAMPS["leather"]
        br = RAMPS["bronze"]
        # 깔끔한 3/4 사선 빈 화살통 목재 갈비 틀 + 황동 림 + 어깨끈
        draw_line(c, 9, 11, 5, 16, le.dark, thickness=2)
        draw_line(c, 5, 16, 10, 23, le.base, thickness=2)
        # 갈비대 세로 뼈대 3가닥
        draw_line(c, 11, 23, 15, 9, w.dark, thickness=2)
        draw_line(c, 15, 24, 19, 10, w.base, thickness=2)
        draw_line(c, 19, 23, 23, 11, w.light, thickness=2)
        # 하단 가죽 컵 받침 & 중간 결속 띠
        fill_polygon(c, ((10, 21), (20, 21), (18, 26), (12, 26)), le.base)
        draw_hline(c, 11, 19, 22, le.light)
        draw_line(c, 12, 16, 22, 17, br.base, thickness=2)
        # 상단 열린 황동 칼라 림
        fill_ellipse(c, 19, 10, 5.8, 2.4, br.base)
        fill_ellipse(c, 19, 10, 4.0, 1.3, (26, 22, 32, 255))
        draw_line(c, 14, 9, 21, 8, br.spec)
        return apply_outline(c, w.outline)

    if item_id == "parchment":
        r = RAMPS["parchment"]
        # 펼쳐진 직사각 양피지 시트(위/아래 살짝 말린 단면, 두루마리와 구분)
        fill_polygon(c, ((8, 7), (25, 6), (23, 25), (6, 26)), r.base)
        fill_polygon(c, ((9, 8), (24, 7), (22, 24), (7, 25)), r.light)
        # 말린 위쪽 테두리 원통
        draw_line(c, 8, 7, 25, 6, r.spec, thickness=2)
        draw_line(c, 7, 25, 23, 24, r.dark, thickness=2)
        # 미세한 종이 질감 점
        set_px(c, 11, 11, r.base)
        set_px(c, 19, 13, r.base)
        set_px(c, 13, 19, r.base)
        set_px(c, 20, 20, r.base)
        return apply_outline(c, r.outline)

    if item_id == "runic_ink":
        g = RAMPS["glass"]
        ink = RAMPS["arcane"]
        q = RAMPS["silk"]
        # 잉크병 몸통 + 빛나는 마력 잉크 + 비스듬히 꽂힌 깃펜
        fill_polygon(c, ((7, 25), (6, 18), (10, 14), (18, 14), (22, 18), (21, 25)), g.base)
        fill_polygon(c, ((8, 24), (7, 19), (10, 16), (18, 16), (21, 19), (20, 24)), ink.base)
        draw_hline(c, 10, 18, 16, ink.light)
        fill_rect(c, 11, 11, 17, 14, g.light)
        set_px(c, 9, 20, (255, 255, 255, 210))
        # 대각 흰 깃펜
        draw_line(c, 14, 15, 26, 4, q.base, thickness=2)
        fill_polygon(c, ((18, 11), (22, 5), (27, 4), (25, 10)), q.light)
        draw_line(c, 17, 12, 26, 4, q.spec)
        _sparkle(c, 13, 20, (255, 255, 255, 255), ink.light, span=1)
        return apply_outline(c, ink.outline)

    if item_id == "wood_stick":
        r = RAMPS["wood"]
        # 대각선 가지 친 나뭇가지 + 옹이
        draw_line(c, 6, 25, 24, 6, r.base, thickness=3)
        draw_line(c, 6, 24, 23, 6, r.light)
        draw_line(c, 8, 26, 25, 8, r.dark)
        # 옆 곁가지
        draw_line(c, 14, 16, 12, 9, r.base, thickness=2)
        draw_line(c, 13, 15, 11, 9, r.light)
        # 잘린 밝은 단면 끝
        set_px(c, 24, 6, r.spec)
        set_px(c, 12, 9, r.spec)
        return apply_outline(c, r.outline)

    if item_id == "fiber":
        g = RAMPS["grass"]
        tie = RAMPS["leather"]
        # 허리를 끈으로 묶고 위아래가 풍성하게 퍼진 섬유 풀잎 다발(밀과 구별)
        for dx, dy_s, col in ((-7, 8, g.dark), (-4, 6, g.base), (-1, 5, g.light), (2, 6, g.base), (6, 8, g.dark)):
            draw_line(c, 16 - dx // 2, 26, 16 + dx, dy_s, col, thickness=2)
        set_px(c, 14, 6, g.spec)
        set_px(c, 18, 7, g.spec)
        set_px(c, 9, 9, g.light)
        set_px(c, 22, 9, g.light)
        # 가운데 묶음 끈
        fill_rect(c, 12, 17, 20, 19, tie.base)
        draw_hline(c, 12, 19, 17, tie.light)
        return apply_outline(c, g.outline)

    if item_id == "wheat":
        r = RAMPS["gold"]
        w = RAMPS["bread"]
        tie = RAMPS["blood"]
        # 고개 숙인 풍성한 황금 밀 이삭 3줄기 + 까끄라기 수염
        for bx, tx, ty in ((12, 8, 8), (16, 16, 5), (20, 24, 8)):
            draw_line(c, 16, 26, tx, ty + 8, w.dark, thickness=2)
            for k in range(4):
                ex = int(round(tx + (bx - 16) * 0.12 * k))
                ey = ty + k * 2
                fill_ellipse(c, ex - 1, ey, 1.4, 0.9, r.light)
                fill_ellipse(c, ex + 1, ey + 1, 1.4, 0.9, r.base)
            # 이삭 끝 가느다란 수염(까끄라기)
            draw_line(c, tx, ty, tx + (-2 if tx < 16 else (2 if tx > 16 else 0)), max(3, ty - 2), r.spec)
        set_px(c, 16, 4, r.spec)
        fill_rect(c, 13, 20, 19, 22, tie.base)
        draw_hline(c, 13, 18, 20, tie.light)
        return apply_outline(c, w.outline)

    if item_id == "sunken_pouch":
        le = RAMPS["leather"]
        moss = RAMPS["emerald"]
        g = RAMPS["gold"]
        # 젖어 묵직한 가죽 동전 주머니 + 해조류 얼룩 + 삐져나온 황금 동전
        fill_polygon(c, ((12, 6), (20, 6), (18, 10), (14, 10)), le.light)
        fill_polygon(c, ((13, 10), (19, 10), (25, 18), (22, 26), (10, 26), (7, 18)), le.base)
        c = apply_shading_pass(c, le, dither=False)
        # 묶은 노끈 & 젖은 이끼 얼룩
        draw_hline(c, 12, 20, 10, RAMPS["bone"].base)
        set_px(c, 10, 22, moss.base)
        set_px(c, 11, 23, moss.light)
        set_px(c, 21, 21, moss.dark)
        # 주머니 틈에 비치는 고대 금화 1개
        fill_circle(c, 19, 15, 2.0, g.base)
        set_px(c, 18, 14, g.spec)
        return apply_outline(c, le.outline)

    # ancient_pearl: 조개 껍질 받침 위 진주빛 광택이 흐르는 고대 진주
    sh = make_ramp("#3A3852", "#6A688A", "#A8A4C4", "#D8D4EE", "#F4F2FC")
    p = RAMPS["silk"]
    fill_polygon(c, ((6, 18), (11, 24), (21, 24), (26, 18), (22, 27), (10, 27)), sh.base)
    draw_line(c, 8, 21, 24, 21, sh.dark)
    draw_line(c, 10, 26, 22, 26, sh.dark)
    # 큰 영롱한 진주 구슬
    fill_circle(c, 16, 15, 6.8, p.base)
    fill_circle(c, 14.5, 13.5, 4.8, p.light)
    fill_circle(c, 13.5, 12.2, 2.5, (255, 255, 255, 255))
    # 미세한 핑크/시안 진주 오로라 광택
    set_px(c, 19, 17, (244, 206, 236, 255))
    set_px(c, 12, 18, (186, 236, 252, 255))
    _sparkle(c, 13, 11, (255, 255, 255, 255), p.light, span=1)
    return apply_outline(c, sh.outline)


# ---------------------------------------------------------------------------
# 배치 진입점
# ---------------------------------------------------------------------------


_SEED_SPECS: dict[str, tuple[str, str, str, bool]] = {
    "wheat_seed": ("parchment", "gold", "wheat", False),
    "carrot_seed": ("parchment", "fire", "carrot", False),
    "potato_seed": ("dirt", "bread", "potato", False),
    "pumpkin_seed": ("parchment", "amber", "pumpkin", False),
    "frostberry_seed": ("frost_wood", "ice", "frostberry", True),
    "crystal_herb_seed": ("crystal_wood", "aether", "crystal_herb", True),
}

_INGOT_IDS: tuple[str, ...] = (
    "copper_ingot",
    "bronze_ingot",
    "iron_ingot",
    "silver_ingot",
    "frost_iron_ingot",
    "obsidian_ingot",
    "ancient_gold_ingot",
    "rune_ingot",
    "aether_ingot",
)

_ORE_IDS: tuple[str, ...] = (
    "copper_ore",
    "iron_ore",
    "tin_ore",
    "silver_ore",
    "frost_iron_ore",
    "obsidian_ore",
    "amber_ore",
    "ancient_gold_ore",
    "rune_stone_ore",
    "aether_ore",
)

_HERB_IDS: tuple[str, ...] = (
    "herb_sunleaf",
    "herb_briar",
    "herb_moonshroom",
    "herb_frostmint",
    "herb_sulfurmoss",
    "herb_crystallotus",
    "herb_starflower",
    "herb_bloodthorn",
)

_CRYSTAL_GEM_IDS: tuple[str, ...] = (
    "crystal_shard",
    "ice_crystal",
    "mana_crystal",
    "amber_gem",
    "rune_fragment",
    "magma_shard",
    "prism_shard",
    "arbiter_prism",
)

_REFINED_MAT_IDS: tuple[str, ...] = (
    "stone_brick",
    "slate_brick",
    "glass_pane",
    "timber_beam",
    "reinforced_plate",
    "steel_rivet",
)

_HIDE_CLOTH_IDS: tuple[str, ...] = (
    "treated_leather",
    "frost_leather",
    "wolf_pelt",
    "frost_pelt",
    "frost_tyrant_pelt",
    "yeti_fur",
    "woven_cloth",
    "goblin_cloth",
    "shadow_cloth",
    "shadow_silk",
    "spider_silk",
    "silk_thread",
)

_MONSTER_DROP_IDS: tuple[str, ...] = (
    "bloodwolf_fang",
    "boar_tusk",
    "bat_wing",
    "slime_gel",
    "toxic_mucus",
    "arachne_gland",
    "treant_bark",
    "elder_heartwood",
    "frostwyrm_scale",
    "obsidian_core",
    "obsidian_heart",
    "ancient_rune_core",
    "warlord_seal",
    "void_essence",
    "blood_essence",
)

_MISC_IDS: tuple[str, ...] = (
    "sulfur_powder",
    "rune_dust",
    "star_dust",
    "herb_extract",
    "resin_sap",
    "bowstring",
    "quiver_frame",
    "parchment",
    "runic_ink",
    "wood_stick",
    "fiber",
    "wheat",
    "sunken_pouch",
    "ancient_pearl",
)


def render_batch() -> dict[str, Image.Image]:
    """`resources` 배치 전체 101종(`item:<id>`)을 32×32 RGBA로 결정적 렌더링한다."""
    block_hints = manifest.get_block_tile_hints()
    ore_herb_hints = manifest.get_ore_herb_tile_hints()
    rendered: dict[str, Image.Image] = {}

    # 1. 블록 아이템 11종 (place_block_id live hints)
    for item_id, hint in sorted(block_hints.items()):
        rendered[f"item:{item_id}"] = _render_block_item(item_id, hint)

    # 2. 씨앗 6종
    for item_id, (pouch_key, accent_key, emblem, glow) in sorted(_SEED_SPECS.items()):
        rendered[f"item:{item_id}"] = _draw_seed_pouch(
            RAMPS[pouch_key],
            RAMPS[accent_key],
            emblem=emblem,
            glow=glow,
        )

    # 3. 석탄 / 목탄 / 원석 10종
    rendered["item:coal"] = _render_coal(ore_herb_hints)
    rendered["item:charcoal"] = _render_charcoal()
    for item_id in _ORE_IDS:
        rendered[f"item:{item_id}"] = _render_ore(item_id, ore_herb_hints)

    # 4. 주괴 9종
    for item_id in _INGOT_IDS:
        rendered[f"item:{item_id}"] = _render_ingot(item_id)

    # 5. 약초 8종
    for item_id in _HERB_IDS:
        rendered[f"item:{item_id}"] = _render_herb(item_id, ore_herb_hints)

    # 6. 수정/보석/파편/프리즘 8종
    for item_id in _CRYSTAL_GEM_IDS:
        rendered[f"item:{item_id}"] = _render_crystal_gem(item_id)

    # 7. 건축/가공 자재 6종
    for item_id in _REFINED_MAT_IDS:
        rendered[f"item:{item_id}"] = _render_refined_mat(item_id)

    # 8. 가죽/모피/털/천/실 12종
    for item_id in _HIDE_CLOTH_IDS:
        rendered[f"item:{item_id}"] = _render_hide_cloth(item_id)

    # 9. 몬스터 전리품/핵/인장/정수 15종
    for item_id in _MONSTER_DROP_IDS:
        rendered[f"item:{item_id}"] = _render_monster_drop(item_id)

    # 10. 가루/진액/송진/부품/양피지/잉크/밀/섬유/주머니/진주 14종
    for item_id in _MISC_IDS:
        rendered[f"item:{item_id}"] = _render_misc_resource(item_id)

    # 정합성 가드: 배치 매니페스트 101종과 1:1 일치 확인
    expected = set(manifest.get_batch_ids("resources"))
    actual = set(rendered.keys())
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        raise RuntimeError(f"resources batch mismatch: missing={missing}, extra={extra}")

    return {icon_id: rendered[icon_id] for icon_id in manifest.get_batch_ids("resources")}
