"""Pillow 기반 절차적 복셀 타일 텍스처 아틀라스(8×8 = 64타일, 32×32×2 = 512×512) 및 보조 텍스처 빌더.

Spec: DESIGN_DECISIONS.md ADR-005, PROJECT.md §5.6, docs/design/v0.8.0_expansion_spec.md §2.2
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import random
import sys
import tempfile
from typing import Any

from PIL import Image, ImageDraw, PngImagePlugin

from voxel_frontier.data.catalog import (
    ATLAS_GRID,
    TILE_AETHER_ORE,
    TILE_AMBER_ORE,
    TILE_ANCIENT_GOLD_ORE,
    TILE_COBBLE,
    TILE_CRYSTAL,
    TILE_CRYSTAL_LOG_SIDE,
    TILE_CRYSTAL_LOG_TOP,
    TILE_DECOR,
    TILE_DIRT,
    TILE_FROST_IRON_ORE,
    TILE_FROST_LOG_SIDE,
    TILE_FROST_LOG_TOP,
    TILE_GRASS_SIDE,
    TILE_GRASS_TOP,
    TILE_HERB_BLOODTHORN,
    TILE_HERB_BRIAR,
    TILE_HERB_CRYSTALLOTUS,
    TILE_HERB_FROSTMINT,
    TILE_HERB_MOONSHROOM,
    TILE_HERB_STARFLOWER,
    TILE_HERB_SULFURMOSS,
    TILE_HERB_SUNLEAF,
    TILE_LEAVES,
    TILE_OBSIDIAN_ORE,
    TILE_ORE,
    TILE_PINE_LOG_SIDE,
    TILE_PINE_LOG_TOP,
    TILE_PLANKS,
    TILE_RUNE_STONE_ORE,
    TILE_SAND,
    TILE_SILVER_ORE,
    TILE_SLATE,
    TILE_SNOW,
    TILE_STONE,
    TILE_TIN_ORE,
    TILE_WATER,
    TILE_WOOD_SIDE,
    TILE_WOOD_TOP,
)


TILE_PX = 32
GRID = ATLAS_GRID  # 8×8 = 64 타일 슬롯
UPSCALE = 2  # 최종 512×512 (32×32 고밀도 타일 × 2배 선명 업스케일)
ATLAS_VERSION = 5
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
    """5. 물: 경계 없는 등방성 토로이달 보로노이 셀 광휘 + 3옥타브 노이즈 (alpha=255)."""
    ox, oy = _tile_origin(tile_idx)
    cells_n = 4
    cell_span = TILE_PX / float(cells_n)  # 8.0
    sites: list[tuple[float, float]] = []
    for gy in range(cells_n):
        for gx in range(cells_n):
            sx = (gx + 0.15 + 0.70 * _hash_unit(gx, gy, 152)) * cell_span
            sy = (gy + 0.15 + 0.70 * _hash_unit(gx, gy, 153)) * cell_span
            sites.append((sx, sy))

    half_tile = TILE_PX * 0.5
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            d1 = 1e9
            d2 = 1e9
            for sx, sy in sites:
                dx = ((x - sx + half_tile) % TILE_PX) - half_tile
                dy = ((y - sy + half_tile) % TILE_PX) - half_tile
                d = math.hypot(dx, dy)
                if d < d1:
                    d2 = d1
                    d1 = d
                elif d < d2:
                    d2 = d
            edge = max(0.0, min(1.0, 1.0 - (d2 - d1) / 3.8))
            caustic = edge * edge * 0.55
            n16 = _tileable_noise(x, y, 16, 151)
            n8 = _tileable_noise(x, y, 8, 154)
            n4 = _tileable_noise(x, y, 4, 155)
            v = 216.0 + caustic * 20.0 + (n16 - 0.5) * 10.0 + (n8 - 0.5) * 12.0 + (n4 - 0.5) * 6.0
            r = _clamp_u8(max(202.0, min(250.0, v - 4.0)))
            g = _clamp_u8(max(208.0, min(254.0, v + 2.0)))
            b = _clamp_u8(max(214.0, min(255.0, v + 6.0)))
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


def _paint_ore_variant(
    px,
    draw: ImageDraw.ImageDraw,
    tile_idx: int,
    *,
    seed_base: int,
    matrix_base: float,
    matrix_bias: tuple[float, float, float],
    vein_bias: tuple[float, float, float],
    nuggets: tuple[tuple[float, float, float, float], ...],
    motif: str,
) -> None:
    """신규 광석 타일(16..23): 모암 질감 위에 고유한 광맥·결정·룬 문양을 그린다."""
    ox, oy = _tile_origin(tile_idx)
    mr, mg, mb = matrix_bias
    vr, vg, vb = vein_bias
    for y in range(TILE_PX):
        strata = math.sin(((y + (seed_base & 7)) / float(TILE_PX)) * math.tau * 2.5) * 7.0
        for x in range(TILE_PX):
            n1 = _tileable_noise(x, y, 8, seed_base + 1)
            n2 = _tileable_noise(x, y, 4, seed_base + 2)
            speck = (_hash_unit(x, y, seed_base + 3) - 0.5) * 18.0
            v = matrix_base + strata + (n1 - 0.5) * 24.0 + (n2 - 0.5) * 16.0 + speck
            if x == 0 or y == 0:
                v += 5.0
            elif x == TILE_PX - 1 or y == TILE_PX - 1:
                v -= 10.0
            v = max(140.0, min(218.0, v))
            px[ox + x, oy + y] = (
                _clamp_u8(v + mr),
                _clamp_u8(v + mg),
                _clamp_u8(v + mb),
                255,
            )

    for cx, cy, rx, ry in nuggets:
        y_lo = max(1, int(cy - ry - 2))
        y_hi = min(TILE_PX - 1, int(cy + ry + 3))
        x_lo = max(1, int(cx - rx - 2))
        x_hi = min(TILE_PX - 1, int(cx + rx + 3))
        for y in range(y_lo, y_hi):
            for x in range(x_lo, x_hi):
                dx = (x - cx) / rx
                dy = (y - cy) / ry
                if motif == "obsidian":
                    d_facet = 0.25 * math.hypot(dx, dy) + 0.75 * max(abs(dx), abs(dy))
                elif motif == "amber":
                    d_facet = math.hypot(dx, dy)
                elif motif in ("veins", "frost"):
                    d_facet = 0.45 * math.hypot(dx, dy) + 0.55 * (abs(dx) + abs(dy)) * 0.75
                else:
                    d_facet = 0.60 * math.hypot(dx, dy) + 0.40 * (abs(dx) + abs(dy))
                if d_facet <= 1.20:
                    if d_facet > 0.96:
                        rim_v = 138.0
                        px[ox + x, oy + y] = (
                            _clamp_u8(rim_v + mr),
                            _clamp_u8(rim_v + mg),
                            _clamp_u8(rim_v + mb),
                            255,
                        )
                    elif dx + dy < -0.40:
                        px[ox + x, oy + y] = (255, 255, 255, 255)
                    elif dx + dy < 0.22:
                        px[ox + x, oy + y] = (
                            _clamp_u8(244.0 + vr),
                            _clamp_u8(244.0 + vg),
                            _clamp_u8(244.0 + vb),
                            255,
                        )
                    else:
                        px[ox + x, oy + y] = (
                            _clamp_u8(220.0 + vr),
                            _clamp_u8(220.0 + vg),
                            _clamp_u8(220.0 + vb),
                            255,
                        )

    if motif == "frost":
        draw.line((ox + 3, oy + 5, ox + 15, oy + 14, ox + 28, oy + 9), fill=(246, 252, 255, 255), width=1)
        draw.line((ox + 5, oy + 26, ox + 17, oy + 18, ox + 27, oy + 25), fill=(238, 248, 255, 255), width=1)
    elif motif == "obsidian":
        draw.line((ox + 4, oy + 25, ox + 14, oy + 15, ox + 26, oy + 5), fill=(252, 246, 255, 255), width=1)
        draw.line((ox + 8, oy + 8, ox + 22, oy + 23), fill=(132, 126, 146, 255), width=1)
    elif motif == "gold":
        draw.line((ox + 4, oy + 10, ox + 12, oy + 10, ox + 12, oy + 21, ox + 26, oy + 21), fill=(255, 252, 232, 255), width=1)
    elif motif == "rune":
        draw.rectangle((ox + 4, oy + 4, ox + 27, oy + 27), outline=(146, 154, 174, 255))
        diamond = ((ox + 16, oy + 6), (ox + 26, oy + 16), (ox + 16, oy + 26), (ox + 6, oy + 16), (ox + 16, oy + 6))
        draw.line(diamond, fill=(248, 252, 255, 255), width=1)
        draw.line((ox + 16, oy + 10, ox + 16, oy + 22), fill=(255, 255, 255, 255), width=1)
        draw.line((ox + 10, oy + 16, ox + 22, oy + 16), fill=(255, 255, 255, 255), width=1)
    elif motif == "aether":
        draw.line((ox + 4, oy + 27, ox + 16, oy + 16, ox + 27, oy + 4), fill=(252, 248, 255, 255), width=1)
        draw.line((ox + 5, oy + 6, ox + 16, oy + 16, ox + 26, oy + 26), fill=(244, 240, 255, 255), width=1)
        for sx, sy in ((8, 9), (16, 16), (24, 22), (23, 8)):
            px[ox + sx, oy + sy] = (255, 255, 255, 255)
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                px[ox + sx + dx, oy + sy + dy] = (248, 246, 255, 255)


def _paint_pine_log_side(px, tile_idx: int) -> None:
    """24. 소나무 원목 옆면: 촘촘한 비늘 수피 판과 송진 줄무늬."""
    ox, oy = _tile_origin(tile_idx)
    for y in range(TILE_PX):
        plate_row = y // 6
        ly = y % 6
        shift = (plate_row % 2) * 4
        for x in range(TILE_PX):
            lx = (x + shift) % 8
            n1 = _tileable_noise(x, y, 4, 341)
            v = 204.0 + (n1 - 0.5) * 26.0
            if lx == 0 or ly == 0:
                v = 148.0 + (n1 - 0.5) * 14.0
            elif lx == 1 or ly == 1:
                v += 18.0
            elif lx == 7:
                v -= 16.0
            # 송진 방울 하이라이트
            if _hash_unit(x // 2, y // 3, 342) > 0.94:
                v = 246.0
            c = _clamp_u8(max(142.0, min(252.0, v)))
            px[ox + x, oy + y] = (_clamp_u8(min(255.0, c + 6.0)), c, _clamp_u8(max(134.0, c - 8.0)), 255)


def _paint_pine_log_top(px, tile_idx: int) -> None:
    """25. 소나무 원목 단면: 좁은 외피와 촘촘한 동심 나이테, 송진 심재."""
    ox, oy = _tile_origin(tile_idx)
    cx = (TILE_PX - 1) * 0.5
    cy = (TILE_PX - 1) * 0.5
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            dx = x - cx
            dy = y - cy
            ang = math.atan2(dy, dx)
            edge = min(x, y, TILE_PX - 1 - x, TILE_PX - 1 - y)
            n1 = _tileable_noise(x, y, 4, 351)
            if edge < 2:
                v = 152.0 + edge * 14.0 + (n1 - 0.5) * 18.0
            else:
                r = math.hypot(dx, dy) + math.sin(ang * 4.0) * 0.5
                rings = math.sin(r * 2.65) * 22.0
                v = 220.0 + rings + (12.0 if r > 10.5 else (-14.0 if r < 2.8 else 0.0)) + (n1 - 0.5) * 12.0
            c = _clamp_u8(max(144.0, min(254.0, v)))
            px[ox + x, oy + y] = (_clamp_u8(min(255.0, c + 5.0)), c, _clamp_u8(max(136.0, c - 7.0)), 255)


def _paint_frost_log_side(px, tile_idx: int) -> None:
    """26. 서리 원목 옆면: 창백한 세로 수피 능선과 홈 속 서리 결정 띠."""
    ox, oy = _tile_origin(tile_idx)
    for y in range(TILE_PX):
        ay = (y / float(TILE_PX)) * math.tau
        for x in range(TILE_PX):
            warp = math.sin(ay * 2.0 + x * 0.4) * 0.7
            ridge = math.sin(((x + warp) / float(TILE_PX)) * math.tau * 6.0)
            n1 = _tileable_noise(x, y, 4, 361)
            if ridge < -0.58:
                # 수피 홈에 내려앉은 밝은 서리 결정
                v = 242.0 + (n1 - 0.5) * 14.0
            else:
                v = 206.0 + ridge * 24.0 + (n1 - 0.5) * 18.0
            if _hash_unit(x, y, 362) > 0.94:
                v = 255.0
            c = _clamp_u8(max(156.0, min(255.0, v)))
            px[ox + x, oy + y] = (_clamp_u8(max(150.0, c - 6.0)), c, _clamp_u8(min(255.0, c + 6.0)), 255)


def _paint_frost_log_top(px, tile_idx: int) -> None:
    """27. 서리 원목 단면: 빙결 나이테와 6갈래 방사형 성에 균열."""
    ox, oy = _tile_origin(tile_idx)
    cx = (TILE_PX - 1) * 0.5
    cy = (TILE_PX - 1) * 0.5
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            dx = x - cx
            dy = y - cy
            ang = math.atan2(dy, dx)
            r = math.hypot(dx, dy)
            edge = min(x, y, TILE_PX - 1 - x, TILE_PX - 1 - y)
            n1 = _tileable_noise(x, y, 4, 371)
            if edge < 3:
                v = 178.0 + edge * 12.0 + (n1 - 0.5) * 18.0
            else:
                rings = math.sin(r * 2.05) * 18.0
                spoke = abs(math.sin(ang * 3.0))
                frost_ray = 26.0 if (spoke < 0.14 and 1.5 < r < 12.0) else 0.0
                v = 218.0 + rings + frost_ray + (n1 - 0.5) * 14.0
            c = _clamp_u8(max(158.0, min(255.0, v)))
            px[ox + x, oy + y] = (_clamp_u8(max(150.0, c - 6.0)), c, _clamp_u8(min(255.0, c + 6.0)), 255)


def _paint_crystal_log_side(px, draw: ImageDraw.ImageDraw, tile_idx: int) -> None:
    """28. 수정 원목 옆면: 다각 프리즘 세로 기둥과 발광 결절."""
    ox, oy = _tile_origin(tile_idx)
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            flute = (x % 8)
            n1 = _tileable_noise(x, y, 4, 381)
            diag = math.sin(((x + y) / float(TILE_PX)) * math.tau * 3.0) * 10.0
            if flute == 0:
                v = 174.0 + (n1 - 0.5) * 14.0
            elif flute in (3, 4):
                v = 244.0 + diag * 0.6 + (n1 - 0.5) * 12.0
            else:
                v = 216.0 + diag + (n1 - 0.5) * 16.0
            c = _clamp_u8(max(162.0, min(255.0, v)))
            px[ox + x, oy + y] = (_clamp_u8(min(255.0, c - 2.0)), _clamp_u8(min(255.0, c + 1.0)), _clamp_u8(min(255.0, c + 6.0)), 255)
    for sx in (4, 12, 20, 28):
        draw.line((ox + sx, oy + 2, ox + sx, oy + 29), fill=(252, 250, 255, 255), width=1)
    for sx, sy in ((4, 9), (12, 21), (20, 12), (28, 24)):
        px[ox + sx, oy + sy] = (255, 255, 255, 255)


def _paint_crystal_log_top(px, draw: ImageDraw.ImageDraw, tile_idx: int) -> None:
    """29. 수정 원목 단면: 팔각 수정 나이테와 중앙 발광 별 문양."""
    ox, oy = _tile_origin(tile_idx)
    cx = (TILE_PX - 1) * 0.5
    cy = (TILE_PX - 1) * 0.5
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            dx = abs(x - cx)
            dy = abs(y - cy)
            oct_r = max(dx, dy) * 0.72 + (dx + dy) * 0.36
            n1 = _tileable_noise(x, y, 4, 391)
            edge = min(x, y, TILE_PX - 1 - x, TILE_PX - 1 - y)
            if edge < 2:
                v = 178.0 + edge * 14.0
            else:
                rings = math.sin(oct_r * 2.1) * 18.0
                glow = max(0.0, 1.0 - oct_r / 14.0) * 28.0
                v = 216.0 + rings + glow + (n1 - 0.5) * 12.0
            c = _clamp_u8(max(166.0, min(255.0, v)))
            px[ox + x, oy + y] = (_clamp_u8(min(255.0, c - 1.0)), c, _clamp_u8(min(255.0, c + 6.0)), 255)
    draw.line((ox + 16, oy + 8, ox + 16, oy + 24), fill=(255, 255, 255, 255), width=1)
    draw.line((ox + 8, oy + 16, ox + 24, oy + 16), fill=(255, 255, 255, 255), width=1)
    draw.line((ox + 11, oy + 11, ox + 21, oy + 21), fill=(246, 248, 255, 255), width=1)
    draw.line((ox + 21, oy + 11, ox + 11, oy + 21), fill=(246, 248, 255, 255), width=1)


def _paint_herb_tile(
    px,
    draw: ImageDraw.ImageDraw,
    tile_idx: int,
    *,
    seed_base: int,
    style: str,
) -> None:
    """신규 약초 타일(32..39): 교차 쿼드 정점 컬러 틴트용 고명도(alpha=255) 식물 픽셀아트."""
    ox, oy = _tile_origin(tile_idx)
    cx = (TILE_PX - 1) * 0.5
    cy = (TILE_PX - 1) * 0.5
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            n1 = _tileable_noise(x, y, 8, seed_base + 1)
            n2 = _tileable_noise(x, y, 4, seed_base + 2)
            # 아래쪽 줄기 음영 + 위쪽 햇빛 하이라이트
            vertical = (1.0 - (y / float(TILE_PX - 1))) * 24.0
            v = 196.0 + vertical + (n1 - 0.5) * 20.0 + (n2 - 0.5) * 16.0
            c = _clamp_u8(max(168.0, min(244.0, v)))
            px[ox + x, oy + y] = (c, _clamp_u8(min(248.0, c + 4.0)), _clamp_u8(max(162.0, c - 4.0)), 255)

    if style == "sunleaf":
        # 방사형 태양잎 + 중앙 밝은 잎맥
        for ang_deg in (-62, -32, 0, 32, 62):
            rad = math.radians(ang_deg - 90.0)
            tx = int(round(cx + math.cos(rad) * 12.0))
            ty = int(round(27 + math.sin(rad) * 19.0))
            draw.line((ox + 16, oy + 28, ox + tx, oy + ty), fill=(255, 254, 242, 255), width=2)
            draw.ellipse((ox + tx - 3, oy + ty - 3, ox + tx + 3, oy + ty + 3), fill=(248, 246, 224, 255))
        draw.ellipse((ox + 12, oy + 12, ox + 20, oy + 20), fill=(255, 255, 250, 255))
    elif style == "briar":
        # 교차 덤불 가시 줄기 + 날카로운 가시
        draw.line((ox + 4, oy + 29, ox + 14, oy + 16, ox + 26, oy + 5), fill=(154, 150, 148, 255), width=2)
        draw.line((ox + 27, oy + 29, ox + 17, oy + 16, ox + 6, oy + 6), fill=(166, 160, 156, 255), width=2)
        for bx, by in ((9, 22), (14, 16), (21, 10), (22, 22), (11, 11)):
            draw.polygon(((ox + bx, oy + by - 3), (ox + bx + 3, oy + by), (ox + bx, oy + by + 2)), fill=(255, 246, 242, 255))
    elif style == "moonshroom":
        # 발광 달버섯 2송이 + 포자 반점
        draw.line((ox + 11, oy + 29, ox + 11, oy + 15), fill=(228, 232, 248, 255), width=2)
        draw.line((ox + 22, oy + 29, ox + 21, oy + 19), fill=(224, 228, 246, 255), width=2)
        draw.chord((ox + 4, oy + 7, ox + 19, oy + 20), 180, 360, fill=(246, 248, 255, 255))
        draw.chord((ox + 15, oy + 13, ox + 28, oy + 24), 180, 360, fill=(242, 246, 255, 255))
        for sx, sy in ((8, 11), (13, 10), (19, 16), (24, 17), (15, 5), (25, 8)):
            px[ox + sx, oy + sy] = (255, 255, 255, 255)
    elif style == "frostmint":
        # 톱니형 서리박하 쌍잎 + 얼음 잎맥
        draw.line((ox + 16, oy + 29, ox + 16, oy + 6), fill=(244, 252, 255, 255), width=2)
        for ly, span in ((22, 9), (16, 10), (10, 7)):
            draw.polygon(((ox + 16, oy + ly), (ox + 16 - span, oy + ly - 4), (ox + 16 - span // 2, oy + ly + 2)), fill=(240, 252, 255, 255))
            draw.polygon(((ox + 16, oy + ly), (ox + 16 + span, oy + ly - 4), (ox + 16 + span // 2, oy + ly + 2)), fill=(246, 255, 255, 255))
        px[ox + 16, oy + 5] = (255, 255, 255, 255)
    elif style == "sulfurmoss":
        # 뭉실한 이끼 군락 + 밝은 유황 포자 구슬
        for mx, my, mr in ((8, 24, 5), (16, 22, 6), (24, 24, 5), (12, 16, 4), (21, 17, 4)):
            draw.ellipse((ox + mx - mr, oy + my - mr, ox + mx + mr, oy + my + mr), fill=(216, 218, 198, 255))
        for sx, sy in ((8, 18), (16, 13), (23, 18), (12, 10), (20, 11), (16, 20)):
            draw.ellipse((ox + sx - 2, oy + sy - 2, ox + sx + 2, oy + sy + 2), fill=(255, 255, 232, 255))
    elif style == "crystallotus":
        # 다층 수정 연꽃잎 + 중앙 프리즘 꽃봉오리
        for lx, ly in ((6, 18), (10, 12), (16, 8), (22, 12), (26, 18)):
            draw.polygon(((ox + 16, oy + 26), (ox + lx - 2, oy + ly + 3), (ox + lx, oy + ly - 2), (ox + lx + 2, oy + ly + 3)), fill=(244, 252, 255, 255))
        draw.polygon(((ox + 16, oy + 10), (ox + 20, oy + 18), (ox + 16, oy + 25), (ox + 12, oy + 18)), fill=(255, 255, 255, 255))
    elif style == "starflower":
        # 5각 별꽃 송이 + 십자 별빛
        for fx, fy, fr in ((11, 11, 5), (22, 14, 4), (15, 22, 4)):
            pts = []
            for i in range(10):
                ang = math.radians(i * 36.0 - 90.0)
                rad = fr if (i % 2 == 0) else fr * 0.45
                pts.append((ox + int(round(fx + math.cos(ang) * rad)), oy + int(round(fy + math.sin(ang) * rad))))
            draw.polygon(pts, fill=(255, 254, 240, 255))
            px[ox + fx, oy + fy] = (255, 255, 255, 255)
    else:
        # bloodthorn: 날카로운 창형 잎과 가시 중심축
        draw.line((ox + 16, oy + 29, ox + 16, oy + 4), fill=(150, 140, 144, 255), width=2)
        draw.polygon(((ox + 16, oy + 4), (ox + 21, oy + 14), (ox + 16, oy + 26), (ox + 11, oy + 14)), fill=(246, 236, 240, 255))
        for ty in (10, 16, 22):
            draw.line((ox + 16, oy + ty, ox + 7, oy + ty - 3), fill=(255, 246, 248, 255), width=1)
            draw.line((ox + 16, oy + ty, ox + 25, oy + ty - 3), fill=(255, 246, 248, 255), width=1)


def _paint_fallback_tile(px, draw: ImageDraw.ImageDraw, tile_idx: int) -> None:
    """미할당 아틀라스 슬롯용 결정적 예비 석재·문양 타일 (유효 불투명 RGBA 보장)."""
    ox, oy = _tile_origin(tile_idx)
    seed_base = 600 + tile_idx * 17
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            n1 = _tileable_noise(x, y, 8, seed_base + 1)
            n2 = _tileable_noise(x, y, 4, seed_base + 2)
            v = 204.0 + (n1 - 0.5) * 24.0 + (n2 - 0.5) * 16.0
            if x in (0, 1) or y in (0, 1):
                v += 12.0
            elif x in (TILE_PX - 1, TILE_PX - 2) or y in (TILE_PX - 1, TILE_PX - 2):
                v -= 14.0
            c = _clamp_u8(max(164.0, min(244.0, v)))
            px[ox + x, oy + y] = (c, c, _clamp_u8(min(248.0, c + 3.0)), 255)
    # 슬롯 인덱스별 고유 기하 각인 (모든 64슬롯 바이트 고유성 유지)
    inset = 5 + (tile_idx % 5)
    draw.rectangle((ox + inset, oy + inset, ox + TILE_PX - 1 - inset, oy + TILE_PX - 1 - inset), outline=(238, 242, 248, 255))
    bx = 8 + ((tile_idx * 5) % 16)
    by = 8 + ((tile_idx * 7) % 16)
    draw.line((ox + bx, oy + 6, ox + TILE_PX - 1 - bx, oy + 25), fill=(168, 174, 184, 255), width=1)
    px[ox + bx, oy + by] = (252, 254, 255, 255)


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


CHARACTER_TEX_SIZE = 128
_CHAR_TEX_MAX_CACHE = 128
_CHAR_TEX_CACHE: dict[tuple[str, tuple[tuple[int, int, int], ...], int], Image.Image] = {}
_CHAR_P3D_TEX_CACHE: dict[tuple[tuple[str, tuple[tuple[int, int, int], ...], int], str, int], Any] = {}


def _parse_palette_color(entry: Any, default: tuple[int, int, int]) -> tuple[int, int, int]:
    if isinstance(entry, str):
        h = entry.strip().lstrip("#")
        if len(h) == 6:
            try:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
            except ValueError:
                return default
        return default
    return _sanitize_rgb(entry, default)


def _normalize_char_palette(palette: Any) -> tuple[tuple[int, int, int], ...]:
    defaults = ((214, 220, 232), (168, 178, 196), (250, 204, 21))
    if isinstance(palette, str):
        c0 = _parse_palette_color(palette, defaults[0])
        return (c0, (_clamp_u8(c0[0] * 0.72), _clamp_u8(c0[1] * 0.72), _clamp_u8(c0[2] * 0.72)), defaults[2])
    if palette is None or isinstance(palette, (bytes, bytearray, dict)):
        return defaults
    try:
        items = list(palette)
    except TypeError:
        return defaults
    if not items:
        return defaults
    # 단일 (r, g, b) 숫자 3-튜플이 직접 전달된 경우 처리
    if len(items) == 3 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in items):
        c0 = _sanitize_rgb(tuple(items), defaults[0])
        return (c0, (_clamp_u8(c0[0] * 0.72), _clamp_u8(c0[1] * 0.72), _clamp_u8(c0[2] * 0.72)), defaults[2])
    parsed: list[tuple[int, int, int]] = []
    for idx, item in enumerate(items[:4]):
        fb = defaults[min(idx, len(defaults) - 1)]
        parsed.append(_parse_palette_color(item, fb))
    while len(parsed) < 3:
        base = parsed[0]
        if len(parsed) == 1:
            parsed.append((_clamp_u8(base[0] * 0.74), _clamp_u8(base[1] * 0.74), _clamp_u8(base[2] * 0.74)))
        else:
            parsed.append((_clamp_u8(min(255.0, base[0] * 1.18 + 24.0)), _clamp_u8(min(255.0, base[1] * 1.18 + 24.0)), _clamp_u8(min(255.0, base[2] * 1.18 + 24.0))))
    return tuple(parsed)


def _lift_surface_rgb(rgb: tuple[int, int, int], dv: float = 0.0) -> tuple[int, int, int, int]:
    """정점 컬러 곱셈 시 탁해지지 않으면서도 팔레트 개성이 선명한 고명도 표면 RGBA를 계산한다."""
    return (
        _clamp_u8(152.0 + rgb[0] * 0.40 + dv),
        _clamp_u8(152.0 + rgb[1] * 0.40 + dv),
        _clamp_u8(152.0 + rgb[2] * 0.40 + dv),
        255,
    )


def _build_noise_grid_32(cell: int, seed: int) -> list[list[float]]:
    """32×32 주기적 부드러운 값 노이즈 테이블을 사전 계산한다(순수 Python, ~0.2ms)."""
    grid_n = max(1, 32 // cell)
    inv_cell = 1.0 / float(cell)
    corners = [[_hash_unit(gx, gy, seed) for gx in range(grid_n)] for gy in range(grid_n)]
    x_meta = []
    for x in range(32):
        fx = x * inv_cell
        ix = int(fx)
        tx = fx - ix
        sx = tx * tx * (3.0 - 2.0 * tx)
        x_meta.append((ix % grid_n, (ix + 1) % grid_n, sx))
    rows: list[list[float]] = []
    for y in range(32):
        fy = y * inv_cell
        iy = int(fy)
        ty = fy - iy
        sy = ty * ty * (3.0 - 2.0 * ty)
        r0 = corners[iy % grid_n]
        r1 = corners[(iy + 1) % grid_n]
        row = []
        for x0, x1, sx in x_meta:
            v00 = r0[x0]
            v10 = r0[x1]
            v01 = r1[x0]
            v11 = r1[x1]
            top = v00 + (v10 - v00) * sx
            bot = v01 + (v11 - v01) * sx
            row.append(top + (bot - top) * sy)
        rows.append(row)
    return rows


def build_character_texture_128(
    kind: str,
    palette: tuple[Any, ...] = (),
    seed: int = 0,
) -> Image.Image:
    """히어로·40종 몬스터·5종 NPC용 결정적 128×128 RGBA 절차적 표면 텍스처를 생성한다(캐시 상한 256)."""
    norm_kind = kind.strip().lower() if isinstance(kind, str) and kind.strip() else "regular"
    norm_pal = _normalize_char_palette(palette)
    if isinstance(seed, bool) or not isinstance(seed, (int, float)):
        norm_seed = 0
    elif isinstance(seed, float) and not math.isfinite(seed):
        norm_seed = 0
    else:
        norm_seed = int(seed) & 0x7FFFFFFF

    cache_key = (norm_kind, norm_pal, norm_seed)
    cached = _CHAR_TEX_CACHE.get(cache_key)
    if cached is not None:
        return cached

    c0, c1, c2 = norm_pal[0], norm_pal[1], norm_pal[2]
    kind_hash = sum((i + 1) * ord(ch) for i, ch in enumerate(norm_kind)) & 0xFFFF
    s_base = (norm_seed * 31 + kind_hash * 17 + 701 + ATLAS_VERSION * 13) & 0x7FFFFFFF

    # META-F005: 32×32 사전 계산 노이즈 테이블로 베이스 텍스처를 고속 생성(<4ms)한 뒤 4× 선명 업스케일 + 128×128 네이티브 정밀 오버레이
    base_sz = 32
    buf = bytearray(base_sz * base_sz * 4)
    idx = 0
    is_slime = "slime" in norm_kind
    is_beast = any(tok in norm_kind for tok in ("beast", "wolf", "boar", "yeti", "spider", "bat"))
    is_stone = any(tok in norm_kind for tok in ("stone", "golem", "treant"))
    is_crystal = any(tok in norm_kind for tok in ("crystal", "wisp", "drone", "wraith", "rare_boss", "mythic"))
    is_hero = norm_kind in ("hero", "player")
    is_npc = norm_kind.startswith("npc") or norm_kind in ("merchant", "shopkeeper", "innkeeper", "portal_keeper", "guard", "villager")

    coarse_grid = _build_noise_grid_32(8, s_base + 1)
    fine_grid = _build_noise_grid_32(2, s_base + 2)
    fur_grid = _build_noise_grid_32(2, s_base + 4) if is_beast else None

    c0_r = 152.0 + c0[0] * 0.40
    c0_g = 152.0 + c0[1] * 0.40
    c0_b = 152.0 + c0[2] * 0.40
    c1_r = 152.0 + c1[0] * 0.40
    c1_g = 152.0 + c1[1] * 0.40
    c1_b = 152.0 + c1[2] * 0.40

    s_grain = s_base + 3
    sin_y_stone = [math.sin((y / 32.0) * math.tau * 4.0) * 10.0 for y in range(base_sz)] if is_stone else None
    cos_y_slime = [math.cos((y / 32.0) * math.tau * 2.0) for y in range(base_sz)] if is_slime else None
    ax_slime = [(x / 32.0) * math.tau * 2.0 for x in range(base_sz)] if is_slime else None

    for y in range(base_sz):
        c_row = coarse_grid[y]
        f_row = fine_grid[y]
        fur_row = fur_grid[(y * 2) & 31] if fur_grid is not None else None
        y_bevel = 10.0 if y == 0 else (-14.0 if y == 31 else 0.0)
        y_hash = ((y * 19349663) ^ (s_grain * 83492791)) & 0xFFFFFFFF
        cy_s = cos_y_slime[y] if cos_y_slime is not None else 0.0
        st_y = sin_y_stone[y] if sin_y_stone is not None else 0.0

        for x in range(base_sz):
            n_coarse = c_row[x]
            n_fine = f_row[x]
            h = (((x * 73856093) ^ y_hash) & 0xFFFFFFFF)
            h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
            grain = (((h ^ (h >> 16)) & 0xFFFF) * (1.0 / 65535.0) - 0.5) * 14.0

            if is_slime:
                caustic = abs(math.sin(ax_slime[x] + cy_s))  # type: ignore[index]
                dv = (n_coarse - 0.5) * 20.0 + caustic * 24.0 + grain * 0.4
            elif fur_row is not None:
                dv = (n_coarse - 0.5) * 22.0 + (fur_row[x] - 0.5) * 28.0 + grain * 0.7
            elif is_stone:
                dv = st_y + (n_coarse - 0.5) * 26.0 + (n_fine - 0.5) * 18.0 + grain
            elif is_crystal:
                facet = 14.0 if ((x + y) % 6) < 3 else -10.0
                if ((x - y + 32) % 7) < 3:
                    facet += 8.0
                dv = facet + (n_fine - 0.5) * 16.0 + grain * 0.5
            elif is_hero or is_npc:
                weave = 6.0 if ((x ^ y) & 1) == 0 else -5.0
                dv = weave + (n_coarse - 0.5) * 18.0 + (n_fine - 0.5) * 14.0 + grain * 0.5
            else:
                dv = (n_coarse - 0.5) * 24.0 + (n_fine - 0.5) * 18.0 + grain * 0.8

            if x == 0 or y == 0:
                dv += 10.0
            elif x == 31 or y == 31:
                dv -= 14.0
            elif y_bevel != 0.0:
                dv += y_bevel

            if n_coarse > 0.36:
                r = int(c0_r + dv + 0.5)
                g = int(c0_g + dv + 0.5)
                b = int(c0_b + dv + 0.5)
            else:
                r = int(c1_r + dv + 0.5)
                g = int(c1_g + dv + 0.5)
                b = int(c1_b + dv + 0.5)
            buf[idx] = 0 if r < 0 else (255 if r > 255 else r)
            buf[idx + 1] = 0 if g < 0 else (255 if g > 255 else g)
            buf[idx + 2] = 0 if b < 0 else (255 if b > 255 else b)
            buf[idx + 3] = 255
            idx += 4

    small = Image.frombytes("RGBA", (base_sz, base_sz), bytes(buf))
    img = small.resize((CHARACTER_TEX_SIZE, CHARACTER_TEX_SIZE), Image.Resampling.NEAREST)
    draw = ImageDraw.Draw(img)

    seam_dark = _lift_surface_rgb(c1, -38.0)
    seam_light = _lift_surface_rgb(c0, 34.0)
    accent_bright = (
        _clamp_u8(120.0 + c2[0] * 0.52),
        _clamp_u8(120.0 + c2[1] * 0.52),
        _clamp_u8(120.0 + c2[2] * 0.52),
        255,
    )
    spec_white = (252, 254, 255, 255)

    # 128×128 네이티브 해상도 모티프 오버레이
    if is_hero:
        # 갑옷 이음선·어깨 리벳·벨트 트림·대각 광택
        draw.rectangle((4, 4, 123, 123), outline=seam_dark, width=2)
        draw.rectangle((7, 7, 120, 120), outline=seam_light, width=1)
        draw.line((8, 64, 120, 64), fill=seam_dark, width=2)
        draw.line((8, 66, 120, 66), fill=seam_light, width=1)
        draw.rectangle((6, 94, 121, 108), fill=_lift_surface_rgb(c1, -18.0), outline=seam_dark)
        draw.rectangle((56, 92, 72, 110), fill=accent_bright, outline=seam_dark)
        for rx, ry in ((14, 14), (112, 14), (14, 54), (112, 54), (14, 114), (112, 114)):
            draw.rectangle((rx - 2, ry - 2, rx + 2, ry + 2), fill=spec_white, outline=seam_dark)
        draw.line((18, 28, 52, 12), fill=spec_white, width=2)

    elif norm_kind in ("mid_boss", "elite"):
        # 중간보스: 중장갑 리벳 테두리 + 중앙 정예 황금 왕관·방패 문양
        draw.rectangle((3, 3, 124, 124), outline=seam_dark, width=3)
        draw.rectangle((9, 9, 118, 118), outline=accent_bright, width=2)
        # 3갈래 정예 왕관 실루엣
        crown_pts = ((34, 82), (34, 44), (48, 62), (64, 34), (80, 62), (94, 44), (94, 82))
        draw.polygon(crown_pts, fill=accent_bright, outline=seam_dark)
        draw.rectangle((32, 82, 96, 94), fill=accent_bright, outline=seam_dark)
        draw.polygon(((64, 46), (72, 58), (64, 70), (56, 58)), fill=spec_white)
        for rx, ry in ((16, 16), (111, 16), (16, 111), (111, 111)):
            draw.ellipse((rx - 4, ry - 4, rx + 4, ry + 4), fill=accent_bright, outline=seam_dark)

    elif norm_kind in ("rare_boss", "mythic"):
        # 레어보스: 신화 이중 마법진·8방향 별빛·코너 룬 각인
        draw.rectangle((3, 3, 124, 124), outline=accent_bright, width=2)
        draw.ellipse((14, 14, 113, 113), outline=accent_bright, width=2)
        draw.ellipse((24, 24, 103, 103), outline=spec_white, width=1)
        draw.polygon(((64, 16), (112, 64), (64, 112), (16, 64)), outline=spec_white)
        draw.polygon(((64, 30), (98, 64), (64, 98), (30, 64)), outline=accent_bright)
        draw.line((64, 18, 64, 110), fill=spec_white, width=2)
        draw.line((18, 64, 110, 64), fill=spec_white, width=2)
        draw.line((30, 30, 98, 98), fill=accent_bright, width=1)
        draw.line((98, 30, 30, 98), fill=accent_bright, width=1)
        draw.polygon(((64, 48), (80, 64), (64, 80), (48, 64)), fill=spec_white, outline=accent_bright)

    elif norm_kind in ("main_boss", "boss"):
        # 메인 보스: 고대 각인 기둥 테두리 + 중앙 발광 핵 문양
        draw.rectangle((4, 4, 123, 123), outline=seam_dark, width=3)
        draw.rectangle((12, 12, 115, 115), outline=seam_light, width=2)
        draw.polygon(((64, 24), (100, 64), (64, 104), (28, 64)), outline=accent_bright)
        draw.polygon(((64, 38), (86, 64), (64, 90), (42, 64)), fill=accent_bright, outline=seam_dark)
        draw.ellipse((54, 54, 74, 74), fill=spec_white)

    elif is_npc:
        # 5종 NPC 역할별 의복 디테일
        draw.rectangle((4, 4, 123, 123), outline=seam_dark, width=2)
        if "shop" in norm_kind or "merchant" in norm_kind:
            # 상인: 금색 띠 사선 장식 + 단추
            draw.line((10, 116, 116, 10), fill=accent_bright, width=8)
            draw.line((10, 116, 116, 10), fill=spec_white, width=2)
            for bx in (26, 64, 102):
                draw.ellipse((bx - 5, 96, bx + 5, 106), fill=accent_bright, outline=seam_dark)
        elif "inn" in norm_kind:
            # 여관 주인: 앞치마 크림 패널 + 포근한 스티치
            draw.rectangle((26, 20, 102, 118), fill=(252, 246, 224, 255), outline=seam_dark, width=2)
            for sy in range(28, 114, 12):
                draw.line((32, sy, 36, sy), fill=seam_dark, width=1)
                draw.line((92, sy, 96, sy), fill=seam_dark, width=1)
            draw.ellipse((52, 54, 76, 78), fill=accent_bright, outline=seam_dark)
        elif "portal" in norm_kind:
            # 포탈 관리인: 청록 룬 테두리 + 비전 별무늬
            draw.rectangle((10, 10, 117, 117), outline=(120, 240, 252, 255), width=3)
            draw.polygon(((64, 26), (86, 64), (64, 102), (42, 64)), outline=(165, 243, 252, 255))
            for sx, sy in ((26, 26), (102, 26), (26, 102), (102, 102), (64, 64)):
                draw.ellipse((sx - 4, sy - 4, sx + 4, sy + 4), fill=spec_white)
        elif "guard" in norm_kind:
            # 경비병: 판금 분할선 + 방패 쉐브론 + 리벳
            draw.line((8, 42, 120, 42), fill=seam_dark, width=2)
            draw.line((8, 84, 120, 84), fill=seam_dark, width=2)
            draw.polygon(((40, 34), (88, 34), (88, 72), (64, 96), (40, 72)), fill=accent_bright, outline=seam_dark)
            draw.line((64, 42, 64, 86), fill=spec_white, width=3)
            for rx, ry in ((16, 16), (112, 16), (16, 112), (112, 112)):
                draw.rectangle((rx - 2, ry - 2, rx + 2, ry + 2), fill=spec_white)
        else:
            # 마을 주민: 소박한 직조 튜닉 + 허리 끈 + 주머니 스티치
            draw.line((8, 88, 120, 88), fill=seam_dark, width=6)
            draw.line((8, 88, 120, 88), fill=seam_light, width=2)
            draw.rectangle((18, 96, 48, 116), outline=seam_dark, width=2)
            draw.rectangle((80, 96, 110, 116), outline=seam_dark, width=2)

    elif is_slime:
        # 젤 기포 + 촉촉한 반사 하이라이트
        for bx, by, br in ((28, 34, 12), (88, 28, 9), (74, 82, 14), (36, 94, 8)):
            draw.ellipse((bx - br, by - br, bx + br, by + br), outline=spec_white, width=2)
        draw.ellipse((18, 18, 42, 34), fill=spec_white)

    elif is_stone:
        # 암석/수피 균열선 + 밝은 경사 하이라이트
        for pts in (((14, 24), (48, 26), (66, 38), (92, 36)), ((24, 78), (58, 74), (84, 86), (112, 82))):
            draw.line([(x, y + 2) for x, y in pts], fill=seam_light, width=2)
            draw.line(pts, fill=seam_dark, width=2)

    elif is_crystal:
        # 대각 프리즘 광선 + 별빛 반짝임
        draw.line((16, 108, 108, 16), fill=spec_white, width=3)
        draw.line((12, 64, 64, 12), fill=seam_light, width=2)
        draw.line((64, 116, 116, 64), fill=seam_light, width=2)
        for sx, sy in ((32, 32), (92, 36), (64, 64), (88, 94)):
            draw.line((sx - 5, sy, sx + 5, sy), fill=spec_white, width=2)
            draw.line((sx, sy - 5, sx, sy + 5), fill=spec_white, width=2)

    elif is_beast:
        # 털/비늘 겹침 호형 브러시 라인
        for row in range(16, 120, 20):
            shift = (row // 20) % 2 * 12
            for col in range(10 + shift, 114, 24):
                draw.arc((col, row, col + 18, row + 14), 10, 170, fill=seam_dark, width=2)
                draw.arc((col, row - 2, col + 18, row + 12), 15, 165, fill=seam_light, width=1)

    else:
        # 일반 몬스터/장비 표면 패치·이음새
        draw.rectangle((6, 6, 121, 121), outline=seam_dark, width=2)
        draw.line((8, 64, 120, 64), fill=seam_dark, width=1)
        draw.line((64, 8, 64, 120), fill=seam_dark, width=1)
        draw.line((10, 66, 118, 66), fill=seam_light, width=1)

    if len(_CHAR_TEX_CACHE) >= _CHAR_TEX_MAX_CACHE:
        oldest = next(iter(_CHAR_TEX_CACHE))
        _CHAR_TEX_CACHE.pop(oldest, None)
    _CHAR_TEX_CACHE[cache_key] = img
    return img


def load_character_texture_128(
    kind: str,
    palette: tuple[Any, ...] = (),
    seed: int = 0,
    *,
    filtering: str = "nearest",
) -> Any | None:
    """128×128 캐릭터 텍스처를 Panda3D/Ursina Texture로 변환·캐싱한다(헤드리스 스텁에서는 None 안전 반환)."""
    img = build_character_texture_128(kind, palette, seed)
    filt_mode = "linear" if isinstance(filtering, str) and filtering.strip().lower() == "linear" else "nearest"

    try:
        from panda3d.core import SamplerState, Texture as P3DTexture
    except Exception:  # noqa: BLE001
        return None
    if not (hasattr(SamplerState, "FT_nearest") and hasattr(P3DTexture, "setup2dTexture")):
        return None

    norm_kind = kind.strip().lower() if isinstance(kind, str) and kind.strip() else "regular"
    norm_pal = _normalize_char_palette(palette)
    norm_seed = 0 if (isinstance(seed, bool) or not isinstance(seed, (int, float)) or (isinstance(seed, float) and not math.isfinite(seed))) else (int(seed) & 0x7FFFFFFF)
    ursina_mod = sys.modules.get("ursina")
    ursina_tex_cls = getattr(ursina_mod, "Texture", None) if ursina_mod is not None else None
    p3d_key = ((norm_kind, norm_pal, norm_seed), filt_mode, id(P3DTexture) ^ (id(ursina_tex_cls) if ursina_tex_cls is not None else 0))
    cached = _CHAR_P3D_TEX_CACHE.get(p3d_key)
    if cached is not None:
        return cached

    ft_val = SamplerState.FT_linear if filt_mode == "linear" else SamplerState.FT_nearest
    try:
        p3d_tex = P3DTexture(f"vf_char128_{norm_kind}_{norm_seed}")
        p3d_tex.setup2dTexture(
            CHARACTER_TEX_SIZE,
            CHARACTER_TEX_SIZE,
            P3DTexture.T_unsigned_byte,
            P3DTexture.F_rgba8,
        )
        flipped = img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        p3d_tex.setRamImage(flipped.tobytes())
        p3d_tex.setMinfilter(ft_val)
        p3d_tex.setMagfilter(ft_val)
    except Exception:  # noqa: BLE001
        return None

    tex_obj: Any = p3d_tex
    if ursina_tex_cls is not None and callable(ursina_tex_cls):
        try:
            candidate = ursina_tex_cls(p3d_tex)
            inner = getattr(candidate, "_texture", None)
            if inner is not None and hasattr(inner, "setMinfilter"):
                inner.setMinfilter(ft_val)
                inner.setMagfilter(ft_val)
                tex_obj = candidate
        except Exception:  # noqa: BLE001
            tex_obj = p3d_tex

    if len(_CHAR_P3D_TEX_CACHE) >= _CHAR_TEX_MAX_CACHE:
        oldest = next(iter(_CHAR_P3D_TEX_CACHE))
        _CHAR_P3D_TEX_CACHE.pop(oldest, None)
    _CHAR_P3D_TEX_CACHE[p3d_key] = tex_obj
    return tex_obj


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
    """정점 컬러(base_color × 바이옴 틴트 × AO)와 곱해지는 8×8(512×512) 복셀 아틀라스 생성."""
    out = Path(cache_path)
    _reject_symlink_atlas_path(out)
    if _is_valid_atlas(out):
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    _reject_symlink_atlas_path(out)

    img = Image.new("RGBA", (TILE_PX * GRID, TILE_PX * GRID), (235, 235, 235, 255))
    draw = ImageDraw.Draw(img)
    px = img.load()

    # 기본 0..15 타일 (시각·픽셀 불변 유지)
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

    # 신규 광석 8종 (16..23)
    _paint_ore_variant(
        px, draw, TILE_TIN_ORE,
        seed_base=260, matrix_base=194.0, matrix_bias=(0.0, 1.0, 3.0), vein_bias=(-2.0, 2.0, 4.0),
        nuggets=((6, 8, 3.2, 2.6), (17, 6, 3.0, 2.5), (12, 16, 3.6, 2.8), (24, 15, 3.2, 2.9), (8, 25, 3.3, 2.5), (22, 25, 3.5, 2.7)),
        motif="nodules",
    )
    _paint_ore_variant(
        px, draw, TILE_SILVER_ORE,
        seed_base=270, matrix_base=192.0, matrix_bias=(-1.0, 0.0, 4.0), vein_bias=(0.0, 2.0, 6.0),
        nuggets=((8, 7, 4.2, 2.2), (22, 9, 3.8, 2.3), (14, 17, 4.5, 2.4), (7, 24, 3.5, 2.2), (24, 23, 4.0, 2.5)),
        motif="veins",
    )
    _paint_ore_variant(
        px, draw, TILE_FROST_IRON_ORE,
        seed_base=280, matrix_base=196.0, matrix_bias=(-4.0, 2.0, 6.0), vein_bias=(-4.0, 4.0, 8.0),
        nuggets=((7, 10, 3.8, 2.6), (19, 8, 3.5, 2.8), (15, 19, 4.2, 2.9), (25, 18, 3.2, 2.5), (10, 26, 3.8, 2.4)),
        motif="frost",
    )
    _paint_ore_variant(
        px, draw, TILE_OBSIDIAN_ORE,
        seed_base=290, matrix_base=172.0, matrix_bias=(1.0, -3.0, 6.0), vein_bias=(4.0, -4.0, 8.0),
        nuggets=((9, 9, 3.6, 3.6), (23, 8, 3.4, 3.2), (16, 17, 4.2, 3.8), (8, 24, 3.2, 3.2), (24, 24, 3.6, 3.4)),
        motif="obsidian",
    )
    _paint_ore_variant(
        px, draw, TILE_AMBER_ORE,
        seed_base=300, matrix_base=188.0, matrix_bias=(4.0, 1.0, -4.0), vein_bias=(8.0, 3.0, -6.0),
        nuggets=((8, 8, 3.6, 3.2), (23, 10, 3.4, 3.4), (15, 16, 4.0, 3.5), (9, 24, 3.3, 3.0), (22, 25, 3.8, 3.1)),
        motif="amber",
    )
    _paint_ore_variant(
        px, draw, TILE_ANCIENT_GOLD_ORE,
        seed_base=310, matrix_base=180.0, matrix_bias=(2.0, 0.0, -2.0), vein_bias=(8.0, 5.0, -6.0),
        nuggets=((7, 7, 3.6, 2.8), (21, 7, 3.5, 2.7), (12, 16, 4.0, 3.0), (24, 17, 3.6, 2.8), (16, 26, 4.2, 2.6)),
        motif="gold",
    )
    _paint_ore_variant(
        px, draw, TILE_RUNE_STONE_ORE,
        seed_base=320, matrix_base=178.0, matrix_bias=(-2.0, 0.0, 6.0), vein_bias=(-2.0, 3.0, 8.0),
        nuggets=((16, 16, 4.4, 4.4), (7, 7, 2.6, 2.6), (25, 7, 2.6, 2.6), (7, 25, 2.6, 2.6), (25, 25, 2.6, 2.6)),
        motif="rune",
    )
    _paint_ore_variant(
        px, draw, TILE_AETHER_ORE,
        seed_base=330, matrix_base=182.0, matrix_bias=(2.0, -1.0, 8.0), vein_bias=(5.0, 2.0, 10.0),
        nuggets=((8, 9, 3.5, 3.0), (23, 8, 3.4, 3.1), (16, 16, 4.3, 3.8), (9, 24, 3.2, 2.9), (24, 22, 3.5, 3.0)),
        motif="aether",
    )

    # 신규 원목 3종 옆면/단면 (24..29)
    _paint_pine_log_side(px, TILE_PINE_LOG_SIDE)
    _paint_pine_log_top(px, TILE_PINE_LOG_TOP)
    _paint_frost_log_side(px, TILE_FROST_LOG_SIDE)
    _paint_frost_log_top(px, TILE_FROST_LOG_TOP)
    _paint_crystal_log_side(px, draw, TILE_CRYSTAL_LOG_SIDE)
    _paint_crystal_log_top(px, draw, TILE_CRYSTAL_LOG_TOP)

    # 신규 약초 8종 (32..39)
    _paint_herb_tile(px, draw, TILE_HERB_SUNLEAF, seed_base=420, style="sunleaf")
    _paint_herb_tile(px, draw, TILE_HERB_BRIAR, seed_base=430, style="briar")
    _paint_herb_tile(px, draw, TILE_HERB_MOONSHROOM, seed_base=440, style="moonshroom")
    _paint_herb_tile(px, draw, TILE_HERB_FROSTMINT, seed_base=450, style="frostmint")
    _paint_herb_tile(px, draw, TILE_HERB_SULFURMOSS, seed_base=460, style="sulfurmoss")
    _paint_herb_tile(px, draw, TILE_HERB_CRYSTALLOTUS, seed_base=470, style="crystallotus")
    _paint_herb_tile(px, draw, TILE_HERB_STARFLOWER, seed_base=480, style="starflower")
    _paint_herb_tile(px, draw, TILE_HERB_BLOODTHORN, seed_base=490, style="bloodthorn")

    # 미할당 슬롯(30..31, 40..63) 깨끗한 예비 타일로 채워 0..63 전 슬롯 유효 RGBA 보장
    assigned_tiles = {
        TILE_GRASS_TOP, TILE_GRASS_SIDE, TILE_DIRT, TILE_STONE,
        TILE_SAND, TILE_WATER, TILE_SNOW, TILE_WOOD_SIDE,
        TILE_WOOD_TOP, TILE_LEAVES, TILE_PLANKS, TILE_COBBLE,
        TILE_ORE, TILE_CRYSTAL, TILE_SLATE, TILE_DECOR,
        TILE_TIN_ORE, TILE_SILVER_ORE, TILE_FROST_IRON_ORE, TILE_OBSIDIAN_ORE,
        TILE_AMBER_ORE, TILE_ANCIENT_GOLD_ORE, TILE_RUNE_STONE_ORE, TILE_AETHER_ORE,
        TILE_PINE_LOG_SIDE, TILE_PINE_LOG_TOP, TILE_FROST_LOG_SIDE, TILE_FROST_LOG_TOP,
        TILE_CRYSTAL_LOG_SIDE, TILE_CRYSTAL_LOG_TOP,
        TILE_HERB_SUNLEAF, TILE_HERB_BRIAR, TILE_HERB_MOONSHROOM, TILE_HERB_FROSTMINT,
        TILE_HERB_SULFURMOSS, TILE_HERB_CRYSTALLOTUS, TILE_HERB_STARFLOWER, TILE_HERB_BLOODTHORN,
    }
    for slot_idx in range(GRID * GRID):
        if slot_idx not in assigned_tiles:
            _paint_fallback_tile(px, draw, slot_idx)

    scaled = img.resize((TILE_PX * GRID * UPSCALE, TILE_PX * GRID * UPSCALE), Image.Resampling.NEAREST)
    meta = PngImagePlugin.PngInfo()
    meta.add_text(ATLAS_VERSION_KEY, str(ATLAS_VERSION))
    _save_png_atomic(scaled, out, meta)
    return out
