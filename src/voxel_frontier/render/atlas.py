"""Pillow 기반 절차적 복셀 타일 텍스처 아틀라스(4×4 = 16타일, 32×32×2 = 256×256) 및 보조 텍스처 빌더.

Spec: DESIGN_DECISIONS.md ADR-005, PROJECT.md §5.6
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import random
import tempfile

from PIL import Image, ImageDraw, PngImagePlugin

from voxel_frontier.data.catalog import (
    TILE_COBBLE,
    TILE_CRYSTAL,
    TILE_DECOR,
    TILE_DIRT,
    TILE_GRASS_SIDE,
    TILE_GRASS_TOP,
    TILE_LEAVES,
    TILE_ORE,
    TILE_PLANKS,
    TILE_SAND,
    TILE_SLATE,
    TILE_SNOW,
    TILE_STONE,
    TILE_WATER,
    TILE_WOOD_SIDE,
    TILE_WOOD_TOP,
)


TILE_PX = 32
GRID = 4
UPSCALE = 2  # 최종 256×256 (32×32 고밀도 타일 × 2배 선명 업스케일)
ATLAS_VERSION = 3
ATLAS_VERSION_KEY = "vf_atlas_version"
_IEND_TRAILER = b"\x00\x00\x00\x00IEND\xaeB`\x82"

_MIN_HELPER_IMAGE_SIZE = 4
_MAX_HELPER_IMAGE_SIZE = 512


def _clamp_u8(v: float) -> int:
    if v <= 0.0:
        return 0
    if v >= 255.0:
        return 255
    return int(round(v))


def _hash2(x: int, y: int, seed: int) -> int:
    """실행·PYTHONHASHSEED와 무관한 결정적 32비트 정수 해시."""
    h = ((x * 374761393) + (y * 668265263) + (seed * 1442695041)) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return h ^ (h >> 16)


def _hash_unit(x: int, y: int, seed: int) -> float:
    """[0.0, 1.0] 범위의 결정적 의사난수."""
    return (_hash2(x, y, seed) & 0xFFFF) / 65535.0


def _tileable_noise(x: int, y: int, cell: int, seed: int) -> float:
    """타일 경계(TILE_PX=32)에서 이음매 없이 순환하는 부드러운 밸류 노이즈."""
    grid_n = max(1, TILE_PX // cell)
    fx = (x % TILE_PX) / float(cell)
    fy = (y % TILE_PX) / float(cell)
    ix = int(math.floor(fx))
    iy = int(math.floor(fy))
    tx = fx - ix
    ty = fy - iy
    # smoothstep 보간으로 부드러운 자연 질감 형성
    sx = tx * tx * (3.0 - 2.0 * tx)
    sy = ty * ty * (3.0 - 2.0 * ty)
    x0 = ix % grid_n
    y0 = iy % grid_n
    x1 = (ix + 1) % grid_n
    y1 = (iy + 1) % grid_n
    v00 = _hash_unit(x0, y0, seed)
    v10 = _hash_unit(x1, y0, seed)
    v01 = _hash_unit(x0, y1, seed)
    v11 = _hash_unit(x1, y1, seed)
    top = v00 + (v10 - v00) * sx
    bot = v01 + (v11 - v01) * sx
    return top + (bot - top) * sy


def _tile_origin(tile_idx: int) -> tuple[int, int]:
    return (tile_idx % GRID) * TILE_PX, (tile_idx // GRID) * TILE_PX


def _paint_grass_top(px, tile_idx: int) -> None:
    """0. 잔디 윗면: 숲/초원 바이옴 틴트를 받아도 탁해지지 않는 밝고 세밀한 풀잎 결."""
    ox, oy = _tile_origin(tile_idx)
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            n_coarse = _tileable_noise(x, y, 8, 101)
            n_mid = _tileable_noise(x, y, 4, 102)
            blade = _hash_unit(x, y, 103)
            # 미세 세로 풀잎 방향성 + 햇빛 반점
            tuft = _tileable_noise(x, (y * 2) % TILE_PX, 4, 104)
            v = 216.0 + (n_coarse - 0.5) * 26.0 + (n_mid - 0.5) * 18.0 + (tuft - 0.5) * 14.0
            if blade > 0.84:
                v += 16.0
            elif blade < 0.12:
                v -= 14.0
            # 미세 녹색-황록 편차 (정점 틴트와 자연스럽게 결합)
            r = _clamp_u8(max(190.0, min(252.0, v - 3.0 + (n_mid - 0.5) * 6.0)))
            g = _clamp_u8(max(198.0, min(255.0, v + 5.0)))
            b = _clamp_u8(max(188.0, min(248.0, v - 5.0)))
            px[ox + x, oy + y] = (r, g, b, 255)


def _paint_grass_side(px, tile_idx: int) -> None:
    """1. 잔디 옆면: PIL y=0 상단 잔디 오버행 + 색상 보정된 하단 갈색 흙 단면."""
    ox, oy = _tile_origin(tile_idx)
    rng = random.Random(111)
    # 상단 잔디 오버행 깊이 곡선 (32px 주기, 유기적 풀잎 이빨)
    depths: list[int] = []
    for x in range(TILE_PX):
        ang = (x / float(TILE_PX)) * math.tau
        wave = 6.8 + 1.9 * math.sin(ang * 2.0 + 0.5) + 1.2 * math.cos(ang * 5.0)
        jitter = (_hash_unit(x, 0, 112) - 0.5) * 2.4
        depths.append(max(4, min(12, int(round(wave + jitter)))))

    # 하단 흙 속 작은 자갈 중심점
    pebbles = [
        (5, 16, 2.2, 16.0),
        (14, 22, 2.5, -14.0),
        (24, 18, 2.1, 14.0),
        (28, 27, 2.3, -12.0),
        (9, 27, 1.9, 12.0),
        (19, 14, 1.8, -10.0),
    ]
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            d = depths[x]
            n_coarse = _tileable_noise(x, y, 8, 113)
            n_fine = _tileable_noise(x, y, 4, 114)
            grain = (_hash_unit(x, y, 115) - 0.5) * 18.0
            if y < d:
                # 상단 잔디 오버행: 밝고 선명한 잎 결, 아래쪽 끝 1px는 미세 그림자
                v = 236.0 + (n_fine - 0.5) * 20.0 + grain * 0.6
                if y == 0:
                    v += 10.0
                elif y == d - 1:
                    v -= 18.0
                r = _clamp_u8(max(198.0, min(252.0, v - 4.0)))
                g = _clamp_u8(max(208.0, min(255.0, v + 7.0)))
                b = _clamp_u8(max(192.0, min(246.0, v - 8.0)))
                px[ox + x, oy + y] = (r, g, b, 255)
            else:
                # 하단 흙: 녹색 정점 컬러와 곱해져 따뜻한 갈색 흙이 나오도록 R 증폭·G/B 억제
                v = 212.0 + (n_coarse - 0.5) * 32.0 + (n_fine - 0.5) * 22.0 + grain
                if y == d:
                    # 오버행 직하 접촉 그림자 띠
                    v -= 42.0
                elif y == d + 1:
                    v -= 18.0
                for cx, cy, rad, dv in pebbles:
                    dist = math.hypot(x - cx, y - cy)
                    if dist <= rad:
                        v += dv + (8.0 if (x - cx + y - cy) < 0 else -8.0)
                v = max(136.0, min(248.0, v))
                r = _clamp_u8(min(255.0, v * 1.15))
                g = _clamp_u8(v * 0.64)
                b = _clamp_u8(v * 0.52)
                px[ox + x, oy + y] = (r, g, b, 255)
    # 미세 뿌리/유기질 점 몇 개 추가 (결정적)
    for _ in range(10):
        rx = rng.randint(1, TILE_PX - 2)
        ry = rng.randint(11, TILE_PX - 3)
        px[ox + rx, oy + ry] = (178, 108, 86, 255)


def _paint_dirt(px, tile_idx: int) -> None:
    """2. 흙: 농지에도 잘 읽히는 밝은 톤의 토양 덩어리와 자갈 질감."""
    ox, oy = _tile_origin(tile_idx)
    pebbles = (
        (6, 7, 2.3, 18.0),
        (21, 5, 2.0, -16.0),
        (13, 15, 2.6, 16.0),
        (27, 17, 2.2, -18.0),
        (7, 25, 2.4, -14.0),
        (22, 26, 2.5, 20.0),
    )
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            n1 = _tileable_noise(x, y, 8, 121)
            n2 = _tileable_noise(x, y, 4, 122)
            grain = (_hash_unit(x, y, 123) - 0.5) * 24.0
            v = 222.0 + (n1 - 0.5) * 28.0 + (n2 - 0.5) * 20.0 + grain
            for cx, cy, rad, dv in pebbles:
                dx = x - cx
                dy = y - cy
                dist = math.hypot(dx, dy)
                if dist <= rad:
                    bevel = 10.0 if (dx + dy) < 0.0 else -10.0
                    v += dv + bevel
            r = _clamp_u8(max(168.0, min(252.0, v + 4.0)))
            g = _clamp_u8(max(162.0, min(248.0, v)))
            b = _clamp_u8(max(154.0, min(242.0, v - 5.0)))
            px[ox + x, oy + y] = (r, g, b, 255)


def _paint_stone(px, draw: ImageDraw.ImageDraw, tile_idx: int) -> None:
    """3. 돌: 층상 암석 결 + 어두운 균열과 1px 밝은 경사 하이라이트."""
    ox, oy = _tile_origin(tile_idx)
    for y in range(TILE_PX):
        strata = math.sin((y / float(TILE_PX)) * math.tau * 3.0) * 8.0
        for x in range(TILE_PX):
            n1 = _tileable_noise(x, y, 8, 131)
            n2 = _tileable_noise(x, y, 4, 132)
            speck = (_hash_unit(x, y, 133) - 0.5) * 18.0
            v = 224.0 + strata + (n1 - 0.5) * 26.0 + (n2 - 0.5) * 18.0 + speck
            # 은은한 암석 블록 테두리 음영
            if x == 0 or y == 0:
                v += 6.0
            elif x == TILE_PX - 1 or y == TILE_PX - 1:
                v -= 10.0
            c = _clamp_u8(max(166.0, min(250.0, v)))
            px[ox + x, oy + y] = (c, c, _clamp_u8(min(254.0, c + 2.0)), 255)

    # 암석 균열선 (어두운 틈 + 1px 아래쪽 밝은 하이라이트)
    cracks = (
        ((3, 7), (12, 7), (15, 9), (21, 9)),
        ((10, 18), (19, 18), (23, 16), (29, 16)),
        ((2, 25), (9, 25), (13, 27), (24, 27)),
    )
    for pts in cracks:
        hi = [(ox + x, oy + min(TILE_PX - 1, y + 1)) for x, y in pts]
        lo = [(ox + x, oy + y) for x, y in pts]
        draw.line(hi, fill=(244, 246, 250, 255), width=1)
        draw.line(lo, fill=(164, 168, 176, 255), width=1)


def _paint_sand(px, tile_idx: int) -> None:
    """4. 모래: 경계 없는 주기적 바람결 사구 + 반짝이는 석영 알갱이."""
    ox, oy = _tile_origin(tile_idx)
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            ax = (x / float(TILE_PX)) * math.tau
            ay = (y / float(TILE_PX)) * math.tau
            ripple = math.sin(ay * 3.0 + math.sin(ax * 2.0) * 1.1) * 11.0
            n_mid = _tileable_noise(x, y, 4, 141)
            grain = _hash_unit(x, y, 142)
            v = 232.0 + ripple + (n_mid - 0.5) * 14.0 + (grain - 0.5) * 12.0
            if grain > 0.94:
                v = 255.0
            r = _clamp_u8(max(204.0, min(255.0, v + 3.0)))
            g = _clamp_u8(max(202.0, min(255.0, v + 1.0)))
            b = _clamp_u8(max(196.0, min(252.0, v - 3.0)))
            px[ox + x, oy + y] = (r, g, b, 255)


def _paint_water(px, tile_idx: int) -> None:
    """5. 물: 경계 없는 주기적 이중 주파수 커스틱(caustic) 패턴 (alpha=255)."""
    ox, oy = _tile_origin(tile_idx)
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            ax = (x / float(TILE_PX)) * math.tau
            ay = (y / float(TILE_PX)) * math.tau
            # 교차하는 2개 수면 굴절광 능선
            w1 = math.sin(ax * 2.0 + ay * 1.0 + math.sin(ay * 2.0) * 0.7)
            w2 = math.cos(ax * 1.0 - ay * 2.0 + math.cos(ax * 2.0) * 0.7)
            caustic = (1.0 - abs(w1)) * 0.55 + (1.0 - abs(w2)) * 0.45
            caustic_sharp = caustic * caustic
            n_soft = _tileable_noise(x, y, 8, 151)
            v = 210.0 + caustic_sharp * 42.0 + (n_soft - 0.5) * 12.0
            r = _clamp_u8(max(204.0, min(255.0, v - 4.0)))
            g = _clamp_u8(max(210.0, min(255.0, v + 2.0)))
            b = _clamp_u8(max(216.0, min(255.0, v + 6.0)))
            px[ox + x, oy + y] = (r, g, b, 255)


def _paint_snow(px, tile_idx: int) -> None:
    """6. 눈: 깨끗하고 높은 명도의 설원 능선과 미세 얼음 결정 반짝임."""
    ox, oy = _tile_origin(tile_idx)
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            ax = (x / float(TILE_PX)) * math.tau
            ay = (y / float(TILE_PX)) * math.tau
            drift = math.sin(ax + ay * 2.0) * 7.0
            n1 = _tileable_noise(x, y, 8, 161)
            spark = _hash_unit(x, y, 162)
            v = 240.0 + drift + (n1 - 0.5) * 12.0
            if spark > 0.95:
                px[ox + x, oy + y] = (255, 255, 255, 255)
            else:
                r = _clamp_u8(max(222.0, min(254.0, v - 3.0)))
                g = _clamp_u8(max(226.0, min(255.0, v)))
                b = _clamp_u8(max(232.0, min(255.0, v + 4.0)))
                px[ox + x, oy + y] = (r, g, b, 255)


def _paint_wood_side(px, tile_idx: int) -> None:
    """7. 원목 옆면: 세로로 자연스럽게 이어지는 깊은 수피 홈, 능선 하이라이트, 옹이."""
    ox, oy = _tile_origin(tile_idx)
    knot_x, knot_y = 20.0, 15.0
    for y in range(TILE_PX):
        ay = (y / float(TILE_PX)) * math.tau
        for x in range(TILE_PX):
            # 7개 유기적 세로 수피 능선 (Y축 주기 타일링)
            warp = math.sin(ay * 2.0 + x * 0.35) * 0.9
            ridge = math.sin(((x + warp) / float(TILE_PX)) * math.tau * 7.0)
            n_bark = _tileable_noise(x, y, 4, 171)
            v = 208.0 + ridge * 30.0 + (n_bark - 0.5) * 20.0
            # 가로 수피 잔금
            if _hash_unit(x // 2, y, 172) > 0.91 and ridge < 0.0:
                v -= 24.0
            # 유기적 타원형 옹이
            kd = math.hypot((x - knot_x) * 1.35, (y - knot_y) * 0.82)
            if kd < 4.4:
                ring = math.sin(kd * 2.2) * 18.0
                v = 178.0 + ring if kd > 1.8 else 156.0 + kd * 6.0
            c = _clamp_u8(max(150.0, min(250.0, v)))
            px[ox + x, oy + y] = (_clamp_u8(min(254.0, c + 4.0)), c, _clamp_u8(max(142.0, c - 6.0)), 255)


def _paint_wood_top(px, tile_idx: int) -> None:
    """8. 원목 단면: 어두운 외피 테두리 + 밝은 변재 + 유기적으로 휘어진 동심 나이테."""
    ox, oy = _tile_origin(tile_idx)
    cx = (TILE_PX - 1) * 0.5
    cy = (TILE_PX - 1) * 0.5
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            dx = x - cx
            dy = y - cy
            ang = math.atan2(dy, dx)
            # 사각형에 가까운 유기적 수피 외곽선
            edge_dist = min(x, y, TILE_PX - 1 - x, TILE_PX - 1 - y)
            n_fine = _tileable_noise(x, y, 4, 181)
            if edge_dist < 3:
                # 짙은 외피 껍질 테두리
                v = 160.0 + edge_dist * 10.0 + (n_fine - 0.5) * 22.0
            else:
                r_dist = math.hypot(dx, dy) + math.sin(ang * 3.0) * 0.7 + math.cos(ang * 5.0) * 0.4
                rings = math.sin(r_dist * 1.95) * 20.0
                # 외곽 변재는 밝고, 중심 심재는 약간 깊게
                sapwood = 14.0 if r_dist > 10.0 else (-10.0 if r_dist < 3.2 else 0.0)
                v = 216.0 + rings + sapwood + (n_fine - 0.5) * 14.0
                # 중심에서 뻗는 미세 건조 균열 3가닥
                for crack_ang in (0.4, 2.55, -1.7):
                    da = abs((ang - crack_ang + math.pi) % math.tau - math.pi)
                    if da < 0.08 and 1.2 < r_dist < 10.5:
                        v -= 30.0
            c = _clamp_u8(max(146.0, min(252.0, v)))
            px[ox + x, oy + y] = (_clamp_u8(min(255.0, c + 4.0)), c, _clamp_u8(max(138.0, c - 6.0)), 255)


def _paint_leaves(px, tile_idx: int) -> None:
    """9. 나뭇잎: 햇빛 닿은 잎 무리와 성긴 틈새로 입체감을 살린 고명도 수관 질감."""
    ox, oy = _tile_origin(tile_idx)
    # 타일 경계를 감싸는 결정적 잎 뭉치(중심, 반경, 밝기)
    rng = random.Random(191)
    clusters: list[tuple[float, float, float, float]] = []
    for _ in range(28):
        clusters.append(
            (
                rng.uniform(0.0, float(TILE_PX)),
                rng.uniform(0.0, float(TILE_PX)),
                rng.uniform(3.2, 5.4),
                rng.uniform(222.0, 254.0),
            )
        )
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            n_bg = _tileable_noise(x, y, 4, 192)
            # 배경 잎 틈새 바닥을 154 이상 유지해 숲 바이옴에서도 탁해지지 않게 보호
            best_v = 160.0 + n_bg * 34.0
            for cx, cy, rad, bright in clusters:
                dx = ((x - cx + TILE_PX * 0.5) % TILE_PX) - TILE_PX * 0.5
                dy = ((y - cy + TILE_PX * 0.5) % TILE_PX) - TILE_PX * 0.5
                # 약간 기울어진 타원형 나뭇잎 형태
                dist = math.hypot(dx * 0.9, dy * 1.15)
                if dist < rad:
                    falloff = 1.0 - (dist / rad)
                    # 상좌측 햇빛 하이라이트
                    sun_bias = 10.0 if (dx + dy) < 0.0 else -8.0
                    leaf_v = bright - (1.0 - falloff) * 34.0 + sun_bias
                    if leaf_v > best_v:
                        best_v = leaf_v
            grain = (_hash_unit(x, y, 193) - 0.5) * 14.0
            v = max(152.0, min(255.0, best_v + grain))
            r = _clamp_u8(max(148.0, min(252.0, v - 4.0)))
            g = _clamp_u8(max(156.0, min(255.0, v + 5.0)))
            b = _clamp_u8(max(146.0, min(248.0, v - 5.0)))
            px[ox + x, oy + y] = (r, g, b, 255)


def _paint_planks(px, tile_idx: int) -> None:
    """10. 목재 판자: 4단 8px 널빤지, 상단 베벨, 어두운 이음새, 엇갈린 세로 이음매와 못."""
    ox, oy = _tile_origin(tile_idx)
    board_h = 8
    joints = (10, 24, 6, 19)
    board_tint = (6.0, -4.0, 3.0, -6.0)
    for y in range(TILE_PX):
        b_idx = y // board_h
        ly = y % board_h
        joint_x = joints[b_idx]
        for x in range(TILE_PX):
            ax = (x / float(TILE_PX)) * math.tau
            grain = math.sin(ly * 1.45 + math.sin(ax * 2.0 + b_idx * 1.7) * 1.2) * 8.0
            n_fine = (_tileable_noise(x, y, 4, 201 + b_idx) - 0.5) * 14.0
            v = 224.0 + board_tint[b_idx] + grain + n_fine
            # 가로 판자 틈 및 상단 햇빛 경사면
            if ly == 0:
                v = 246.0 + n_fine * 0.4
            elif ly == board_h - 1:
                v = 154.0 + n_fine * 0.3
            # 엇갈린 세로 판자 이음매
            if x == joint_x:
                v = min(v, 158.0)
            elif x == (joint_x + 1) % TILE_PX and ly != board_h - 1:
                v = max(v, 242.0)
            # 이음매 양옆 철못 (2×2 도트 + 하이라이트)
            for nx in ((joint_x - 2) % TILE_PX, (joint_x + 2) % TILE_PX):
                if x == nx and ly in (2, 5):
                    v = 148.0
                elif x == (nx + 1) % TILE_PX and ly in (2, 5):
                    v = min(252.0, v + 12.0)
            c = _clamp_u8(max(146.0, min(255.0, v)))
            px[ox + x, oy + y] = (_clamp_u8(min(255.0, c + 4.0)), c, _clamp_u8(max(138.0, c - 6.0)), 255)


def _paint_cobble(px, tile_idx: int) -> None:
    """11. 조약돌: 4단 엇갈린 석재 블록, 어두운 모르타르 줄눈, 상좌 베벨과 하우 그림자."""
    ox, oy = _tile_origin(tile_idx)
    # 4개 석재 층의 경계 Y와 각 층의 돌 구간 (x_start, x_end, 명도 오프셋)
    courses: tuple[tuple[int, int, tuple[tuple[int, int, float], ...]], ...] = (
        (0, 8, ((0, 10, 8.0), (10, 22, -6.0), (22, 32, 4.0))),
        (8, 16, ((0, 6, -4.0), (6, 17, 10.0), (17, 27, -8.0), (27, 32, 6.0))),
        (16, 24, ((0, 12, 4.0), (12, 23, -10.0), (23, 32, 10.0))),
        (24, 32, ((0, 8, -8.0), (8, 19, 8.0), (19, 32, -2.0))),
    )
    for y0, y1, stones in courses:
        for x0, x1, tone in stones:
            w = x1 - x0
            h = y1 - y0
            for y in range(y0, y1):
                ly = y - y0
                for x in range(x0, x1):
                    lx = x - x0
                    n_tex = (_tileable_noise(x, y, 4, 211) - 0.5) * 18.0
                    speck = (_hash_unit(x, y, 212) - 0.5) * 16.0
                    # 모서리가 둥근 석재 + 어두운 줄눈 모르타르
                    on_mortar = (
                        lx == 0
                        or ly == 0
                        or (lx == 1 and ly == 1)
                        or (lx == w - 1 and ly == 1)
                        or (lx == 1 and ly == h - 1)
                        or (lx == w - 1 and ly == h - 1)
                    )
                    if on_mortar:
                        v = 148.0 + speck * 0.4
                    else:
                        v = 216.0 + tone + n_tex + speck
                        if ly == 1 or lx == 1:
                            v += 24.0  # 상좌 햇빛 베벨
                        elif ly == h - 1 or lx == w - 1:
                            v -= 28.0  # 하우 그림자 베벨
                    c = _clamp_u8(max(140.0, min(255.0, v)))
                    px[ox + x, oy + y] = (c, c, _clamp_u8(min(255.0, c + 3.0)), 255)


def _paint_ore(px, tile_idx: int) -> None:
    """12. 광석: 어두운 모암 배경 위 6개의 입체 광맥 덩어리와 순백 하이라이트."""
    ox, oy = _tile_origin(tile_idx)
    # 먼저 모암을 약간 눌러 광맥 대비를 강조한다
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            n1 = _tileable_noise(x, y, 8, 221)
            n2 = _tileable_noise(x, y, 4, 222)
            speck = (_hash_unit(x, y, 223) - 0.5) * 18.0
            v = 190.0 + (n1 - 0.5) * 24.0 + (n2 - 0.5) * 16.0 + speck
            if x == 0 or y == 0:
                v += 5.0
            elif x == TILE_PX - 1 or y == TILE_PX - 1:
                v -= 10.0
            c = _clamp_u8(max(154.0, min(216.0, v)))
            px[ox + x, oy + y] = (c, c, _clamp_u8(min(220.0, c + 2.0)), 255)

    # 6개의 결정질 광맥 군집 (중심, 가로반경, 세로반경)
    nuggets = (
        (7, 7, 3.4, 2.8),
        (22, 6, 3.6, 2.6),
        (15, 15, 4.0, 3.2),
        (6, 22, 3.2, 2.9),
        (25, 19, 3.4, 3.0),
        (18, 26, 3.5, 2.5),
    )
    for cx, cy, rx, ry in nuggets:
        for y in range(max(1, int(cy - ry - 2)), min(TILE_PX - 1, int(cy + ry + 3))):
            for x in range(max(1, int(cx - rx - 2)), min(TILE_PX - 1, int(cx + rx + 3))):
                # 다이아몬드 + 타원 혼합으로 각진 광석 패싯 구현
                dx = (x - cx) / rx
                dy = (y - cy) / ry
                d_facet = 0.65 * math.hypot(dx, dy) + 0.35 * (abs(dx) + abs(dy))
                if d_facet <= 1.24:
                    if d_facet > 0.98:
                        # 모암 홈 어두운 테두리
                        px[ox + x, oy + y] = (144, 146, 152, 255)
                    elif dx + dy < -0.45:
                        # 순백 반짝임 스페큘러
                        px[ox + x, oy + y] = (255, 255, 255, 255)
                    elif dx + dy < 0.25:
                        px[ox + x, oy + y] = (242, 244, 248, 255)
                    else:
                        px[ox + x, oy + y] = (220, 224, 232, 255)


def _paint_crystal(px, draw: ImageDraw.ImageDraw, tile_idx: int) -> None:
    """13. 수정: 고명도 대각 프리즘 패싯, 중앙 발광 마름모, 백색 광택과 십자 반짝임."""
    ox, oy = _tile_origin(tile_idx)
    cx = (TILE_PX - 1) * 0.5
    cy = (TILE_PX - 1) * 0.5
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            # 대각선 프리즘 면 분할
            diag1 = (x + y) % 11
            diag2 = (x - y + 32) % 13
            facet = 12.0 if diag1 < 5 else -8.0
            if diag2 < 4:
                facet += 8.0
            d_diamond = (abs(x - cx) + abs(y - cy)) / 15.5
            glow = max(0.0, 1.0 - d_diamond) * 26.0
            n_shimmer = (_tileable_noise(x, y, 4, 231) - 0.5) * 12.0
            v = 224.0 + facet + glow + n_shimmer
            r = _clamp_u8(max(202.0, min(255.0, v - 2.0)))
            g = _clamp_u8(max(208.0, min(255.0, v + 3.0)))
            b = _clamp_u8(max(214.0, min(255.0, v + 6.0)))
            px[ox + x, oy + y] = (r, g, b, 255)

    # 날카로운 대각 스페큘러 빛줄기
    draw.line((ox + 4, oy + 26, ox + 26, oy + 4), fill=(255, 255, 255, 255), width=2)
    draw.line((ox + 3, oy + 16, ox + 16, oy + 3), fill=(252, 254, 255, 255), width=1)
    draw.line((ox + 15, oy + 28, ox + 28, oy + 15), fill=(248, 252, 255, 255), width=1)

    # 4개의 '+' 십자 별빛 반짝임
    for sx, sy in ((8, 8), (23, 9), (16, 16), (22, 24)):
        px[ox + sx, oy + sy] = (255, 255, 255, 255)
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = sx + dx, sy + dy
            if 0 <= nx < TILE_PX and 0 <= ny < TILE_PX:
                px[ox + nx, oy + ny] = (252, 254, 255, 255)


def _paint_slate(px, draw: ImageDraw.ImageDraw, tile_idx: int) -> None:
    """14. 고대 점판암: 다듬어진 외곽 프레임, 이중 베벨 테두리, 네 모서리 리벳과 중앙 룬 문양."""
    ox, oy = _tile_origin(tile_idx)
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            n1 = _tileable_noise(x, y, 8, 241)
            n2 = _tileable_noise(x, y, 4, 242)
            v = 216.0 + (n1 - 0.5) * 18.0 + (n2 - 0.5) * 14.0
            if x in (0, 1) or y in (0, 1):
                v += 16.0
            elif x in (TILE_PX - 1, TILE_PX - 2) or y in (TILE_PX - 1, TILE_PX - 2):
                v -= 22.0
            c = _clamp_u8(max(162.0, min(246.0, v)))
            px[ox + x, oy + y] = (c, c, _clamp_u8(min(252.0, c + 4.0)), 255)

    # 이중 음각/양각 사각 프레임
    draw.rectangle((ox + 3, oy + 3, ox + 28, oy + 28), outline=(154, 158, 170, 255))
    draw.rectangle((ox + 4, oy + 4, ox + 27, oy + 27), outline=(242, 244, 252, 255))
    draw.rectangle((ox + 7, oy + 7, ox + 24, oy + 24), outline=(170, 174, 186, 255))

    # 네 모서리 금속 리벳
    for rx, ry in ((5, 5), (25, 5), (5, 25), (25, 25)):
        px[ox + rx, oy + ry] = (248, 250, 255, 255)
        px[ox + rx + 1, oy + ry + 1] = (152, 156, 168, 255)

    # 중앙 고대 룬 마름모 + 십자 막대 각인
    diamond = ((ox + 16, oy + 9), (ox + 22, oy + 16), (ox + 16, oy + 23), (ox + 10, oy + 16), (ox + 16, oy + 9))
    draw.line(diamond, fill=(150, 154, 168, 255), width=1)
    inner = ((ox + 16, oy + 11), (ox + 20, oy + 16), (ox + 16, oy + 21), (ox + 12, oy + 16), (ox + 16, oy + 11))
    draw.line(inner, fill=(246, 248, 255, 255), width=1)
    draw.line((ox + 12, oy + 16, ox + 20, oy + 16), fill=(248, 250, 255, 255), width=1)
    draw.line((ox + 16, oy + 12, ox + 16, oy + 20), fill=(242, 246, 255, 255), width=1)


def _paint_decor(px, tile_idx: int) -> None:
    """15. 장식(꽃잎/열매): 선명한 정점 색감을 해치지 않는 고명도 광택·꽃맥 타일."""
    ox, oy = _tile_origin(tile_idx)
    cx = (TILE_PX - 1) * 0.5
    cy = (TILE_PX - 1) * 0.5
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            dx = (x - cx) / 16.0
            dy = (y - cy) / 16.0
            r = math.hypot(dx, dy)
            ang = math.atan2(dy, dx)
            vein = math.cos(ang * 5.0) * 6.0 * min(1.0, r)
            n_soft = (_tileable_noise(x, y, 8, 251) - 0.5) * 8.0
            # 중앙이 밝고 가장자리로 부드럽게 이어지며 최소 명도 208 이상 유지
            v = 248.0 - min(1.0, r) * 24.0 + vein + n_soft
            # 상좌측 촉촉한 이슬 광택 하이라이트
            d_spec = math.hypot(x - 10.0, y - 9.0)
            if d_spec < 3.2:
                v = 255.0
            elif d_spec < 5.0:
                v += (5.0 - d_spec) * 5.0
            c = _clamp_u8(max(208.0, min(255.0, v)))
            px[ox + x, oy + y] = (c, c, c, 255)


def _sanitize_image_size(
    size: object,
    default: int,
    *,
    min_size: int = _MIN_HELPER_IMAGE_SIZE,
    max_size: int = _MAX_HELPER_IMAGE_SIZE,
) -> int:
    """보조 절차적 텍스처 크기를 안전하게 검증·클램프한다."""
    if isinstance(size, bool):
        return default
    if isinstance(size, int):
        val = size
    elif isinstance(size, float):
        if not math.isfinite(size):
            return default
        val = int(size)
    else:
        try:
            val = int(size)  # type: ignore[arg-type]
        except (TypeError, ValueError, OverflowError):
            return default
    return max(min_size, min(max_size, val))


def _sanitize_rgb(rgb: object, default: tuple[int, int, int]) -> tuple[int, int, int]:
    """RGB 3-튜플 입력을 [0, 255] 정수로 안전하게 정규화한다."""
    try:
        seq = tuple(rgb)  # type: ignore[arg-type]
    except TypeError:
        return default
    if len(seq) != 3:
        return default
    out: list[int] = []
    for ch in seq:
        if isinstance(ch, bool):
            return default
        try:
            fv = float(ch)
        except (TypeError, ValueError, OverflowError):
            return default
        if not math.isfinite(fv):
            return default
        out.append(_clamp_u8(fv))
    return (out[0], out[1], out[2])


def build_radial_shadow_image(
    size: int = 64,
    *,
    rgb: tuple[int, int, int] = (12, 16, 26),
) -> Image.Image:
    """부드러운 원형 접지 그림자(중앙 불투명 어둠, 외곽·모서리 alpha=0) RGBA 이미지를 생성한다."""
    s = _sanitize_image_size(size, default=64)
    r, g, b = _sanitize_rgb(rgb, default=(12, 16, 26))
    half = (s - 1) * 0.5
    inv_r = 1.0 / max(1.0, half)
    buf = bytearray(s * s * 4)
    idx = 0
    for y in range(s):
        dy = (y - half) * inv_r
        for x in range(s):
            dx = (x - half) * inv_r
            d = math.hypot(dx, dy)
            if d >= 0.96:
                alpha = 0
            else:
                t = 1.0 - (d / 0.96)
                smooth = t * t * (3.0 - 2.0 * t)
                alpha = _clamp_u8(205.0 * (smooth ** 1.35))
            buf[idx] = r
            buf[idx + 1] = g
            buf[idx + 2] = b
            buf[idx + 3] = alpha
            idx += 4
    return Image.frombytes("RGBA", (s, s), bytes(buf))


def build_vignette_image(
    size: int = 128,
    *,
    rgb: tuple[int, int, int] = (16, 20, 30),
) -> Image.Image:
    """화면 외곽 비네트(중앙 alpha=0 투명, 외곽·모서리 어두운 불투명) RGBA 이미지를 생성한다."""
    s = _sanitize_image_size(size, default=128)
    r, g, b = _sanitize_rgb(rgb, default=(16, 20, 30))
    half = (s - 1) * 0.5
    inv_r = 1.0 / max(1.0, half)
    r_inner = 0.52
    r_outer = 1.32
    inv_span = 1.0 / (r_outer - r_inner)
    buf = bytearray(s * s * 4)
    idx = 0
    for y in range(s):
        dy = (y - half) * inv_r
        for x in range(s):
            dx = (x - half) * inv_r
            dist = math.hypot(dx, dy)
            if dist <= r_inner:
                alpha = 0
            elif dist >= r_outer:
                alpha = 235
            else:
                u = (dist - r_inner) * inv_span
                smooth = u * u * (3.0 - 2.0 * u)
                alpha = _clamp_u8(235.0 * (smooth ** 1.15))
            buf[idx] = r
            buf[idx + 1] = g
            buf[idx + 2] = b
            buf[idx + 3] = alpha
            idx += 4
    return Image.frombytes("RGBA", (s, s), bytes(buf))


def _reject_symlink_atlas_path(out: Path) -> None:
    """아틀라스 캐시 디렉터리 및 파일이 심볼릭 링크이면 거부한다."""
    if out.parent.is_symlink():
        raise ValueError(f"심볼릭 링크 아틀라스 캐시 디렉터리는 허용되지 않습니다: {out.parent!r}")
    if out.is_symlink():
        raise ValueError(f"심볼릭 링크 아틀라스 파일은 허용되지 않습니다: {out!r}")
    if out.parent.exists():
        parent_resolved = out.parent.resolve()
        resolved = out.resolve()
        if resolved.parent != parent_resolved or not resolved.is_relative_to(parent_resolved):
            raise ValueError(f"허용된 캐시 디렉터리 외부 경로: {out!r}")


def _is_valid_atlas(path: Path) -> bool:
    """캐시된 아틀라스 PNG 의 포맷·모드·해상도·버전·디코딩 무결성을 검증한다."""
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        return False
    expected_size = (TILE_PX * GRID * UPSCALE, TILE_PX * GRID * UPSCALE)
    try:
        # Pillow verify()가 검사하지 않는 말단 IEND 12바이트(길이·타입·CRC)를 직접 확인한다
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            if fh.tell() < len(_IEND_TRAILER):
                return False
            fh.seek(-len(_IEND_TRAILER), os.SEEK_END)
            if fh.read(len(_IEND_TRAILER)) != _IEND_TRAILER:
                return False
        # verify()는 핸들을 무효화하므로 IEND·IDAT CRC 검증 후 별도 핸들로 디코딩한다
        with Image.open(path) as vimg:
            vimg.verify()
        with Image.open(path) as img:
            if img.format != "PNG":
                return False
            if img.mode != "RGBA":
                return False
            if img.size != expected_size:
                return False
            if img.info.get(ATLAS_VERSION_KEY) != str(ATLAS_VERSION):
                return False
            img.load()
    except (
        OSError,
        SyntaxError,
        ValueError,
        IndexError,
        Image.UnidentifiedImageError,
        Image.DecompressionBombError,
    ):
        return False
    return True


def _save_png_atomic(img: Image.Image, out: Path, pnginfo: PngImagePlugin.PngInfo) -> None:
    """PNG 이미지를 임시 파일에 저장한 뒤 원자적으로 교체한다."""
    _reject_symlink_atlas_path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    _reject_symlink_atlas_path(out)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=out.parent,
            prefix=f".{out.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tf:
            tmp_path = Path(tf.name)
            img.save(tf, format="PNG", pnginfo=pnginfo)
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tmp_path, out)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def ensure_voxel_atlas(cache_path: Path | str) -> Path:
    """정점 컬러(base_color × 바이옴 틴트 × AO)와 곱해지는 32×32×2(256×256) 복셀 아틀라스 생성."""
    out = Path(cache_path)
    _reject_symlink_atlas_path(out)
    if _is_valid_atlas(out):
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    _reject_symlink_atlas_path(out)

    img = Image.new("RGBA", (TILE_PX * GRID, TILE_PX * GRID), (235, 235, 235, 255))
    draw = ImageDraw.Draw(img)
    px = img.load()

    _paint_grass_top(px, TILE_GRASS_TOP)
    _paint_grass_side(px, TILE_GRASS_SIDE)
    _paint_dirt(px, TILE_DIRT)
    _paint_stone(px, draw, TILE_STONE)
    _paint_sand(px, TILE_SAND)
    _paint_water(px, TILE_WATER)
    _paint_snow(px, TILE_SNOW)
    _paint_wood_side(px, TILE_WOOD_SIDE)
    _paint_wood_top(px, TILE_WOOD_TOP)
    _paint_leaves(px, TILE_LEAVES)
    _paint_planks(px, TILE_PLANKS)
    _paint_cobble(px, TILE_COBBLE)
    _paint_ore(px, TILE_ORE)
    _paint_crystal(px, draw, TILE_CRYSTAL)
    _paint_slate(px, draw, TILE_SLATE)
    _paint_decor(px, TILE_DECOR)

    scaled = img.resize((TILE_PX * GRID * UPSCALE, TILE_PX * GRID * UPSCALE), Image.Resampling.NEAREST)
    meta = PngImagePlugin.PngInfo()
    meta.add_text(ATLAS_VERSION_KEY, str(ATLAS_VERSION))
    _save_png_atomic(scaled, out, meta)
    return out
