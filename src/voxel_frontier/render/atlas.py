"""Pillow 기반 절차적 복셀 타일 텍스처 아틀라스 (4×4 = 16타일, 256×256).

Spec: DESIGN_DECISIONS.md ADR-005
"""

from __future__ import annotations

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


TILE_PX = 16
GRID = 4
UPSCALE = 4  # 최종 256×256 (선명한 픽셀 아트 느낌)
ATLAS_VERSION = 2
ATLAS_VERSION_KEY = "vf_atlas_version"
_IEND_TRAILER = b"\x00\x00\x00\x00IEND\xaeB`\x82"


def _draw_noise_tile(img: Image.Image, tile_idx: int, seed: int, variance: int = 20, border_darken: int = 12) -> None:
    """그레이스케일 미세 노이즈와 테두리 음영이 있는 16×16 타일을 그린다."""
    rng = random.Random(seed)
    tx = (tile_idx % GRID) * TILE_PX
    ty = (tile_idx // GRID) * TILE_PX
    px = img.load()
    for y in range(TILE_PX):
        for x in range(TILE_PX):
            v = 232 + rng.randint(-variance, variance)
            if x == 0 or y == 0 or x == TILE_PX - 1 or y == TILE_PX - 1:
                v -= border_darken
            v = max(145, min(255, v))
            px[tx + x, ty + y] = (v, v, v, 255)


def _is_valid_atlas(path: Path) -> bool:
    """캐시된 아틀라스 PNG 의 포맷·모드·해상도·버전·디코딩 무결성을 검증한다."""
    if not path.is_file():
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
    out.parent.mkdir(parents=True, exist_ok=True)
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
    """정점 컬러(base_color × AO)와 곱해지는 그레이스케일 기반 복셀 텍스처 아틀라스 생성."""
    out = Path(cache_path)
    if _is_valid_atlas(out):
        return out
    out.parent.mkdir(parents=True, exist_ok=True)

    img = Image.new("RGBA", (TILE_PX * GRID, TILE_PX * GRID), (235, 235, 235, 255))
    draw = ImageDraw.Draw(img)
    px = img.load()

    def origin(idx: int) -> tuple[int, int]:
        return (idx % GRID) * TILE_PX, (idx // GRID) * TILE_PX

    # 0. 잔디 윗면 (미세 점박이)
    _draw_noise_tile(img, TILE_GRASS_TOP, 10, variance=18, border_darken=8)

    # 1. 잔디 옆면 (상단 밝은 잔디 띠 + 하단 흙 무늬)
    _draw_noise_tile(img, TILE_GRASS_SIDE, 11, variance=18, border_darken=10)
    ox, oy = origin(TILE_GRASS_SIDE)
    for x in range(TILE_PX):
        depth = 3 + ((x * 5) % 3)
        for y in range(depth):
            px[ox + x, oy + y] = (242, 248, 236, 255)
        for y in range(depth, TILE_PX):
            px[ox + x, oy + y] = (176, 152, 134, 255)

    # 2. 흙
    _draw_noise_tile(img, TILE_DIRT, 12, variance=24, border_darken=12)

    # 3. 돌
    _draw_noise_tile(img, TILE_STONE, 13, variance=18, border_darken=14)
    ox, oy = origin(TILE_STONE)
    draw.line((ox + 2, oy + 5, ox + 10, oy + 5), fill=(195, 195, 195, 255))
    draw.line((ox + 6, oy + 11, ox + 13, oy + 11), fill=(190, 190, 190, 255))

    # 4. 모래
    _draw_noise_tile(img, TILE_SAND, 14, variance=14, border_darken=6)

    # 5. 물 (미세 물결)
    _draw_noise_tile(img, TILE_WATER, 15, variance=12, border_darken=4)
    ox, oy = origin(TILE_WATER)
    draw.line((ox + 2, oy + 4, ox + 8, oy + 4), fill=(255, 255, 255, 255))
    draw.line((ox + 7, oy + 11, ox + 13, oy + 11), fill=(255, 255, 255, 255))

    # 6. 눈
    _draw_noise_tile(img, TILE_SNOW, 16, variance=8, border_darken=6)

    # 7. 원목 옆면 (세로 수피 줄무늬)
    _draw_noise_tile(img, TILE_WOOD_SIDE, 17, variance=12, border_darken=10)
    ox, oy = origin(TILE_WOOD_SIDE)
    for x in range(0, TILE_PX, 3):
        draw.line((ox + x, oy, ox + x, oy + TILE_PX - 1), fill=(196, 196, 196, 255))

    # 8. 원목 단면 (나이테)
    _draw_noise_tile(img, TILE_WOOD_TOP, 18, variance=10, border_darken=18)
    ox, oy = origin(TILE_WOOD_TOP)
    draw.rectangle((ox + 3, oy + 3, ox + 12, oy + 12), outline=(192, 192, 192, 255))
    draw.rectangle((ox + 6, oy + 6, ox + 9, oy + 9), outline=(210, 210, 210, 255))

    # 9. 나뭇잎
    _draw_noise_tile(img, TILE_LEAVES, 19, variance=28, border_darken=14)

    # 10. 판자 (가로 틈)
    _draw_noise_tile(img, TILE_PLANKS, 20, variance=10, border_darken=12)
    ox, oy = origin(TILE_PLANKS)
    for y in (4, 8, 12):
        draw.line((ox, oy + y, ox + TILE_PX - 1, oy + y), fill=(176, 176, 176, 255))

    # 11. 조약돌 (블록 무늬)
    _draw_noise_tile(img, TILE_COBBLE, 21, variance=20, border_darken=18)
    ox, oy = origin(TILE_COBBLE)
    draw.rectangle((ox + 1, oy + 1, ox + 7, oy + 6), outline=(170, 170, 170, 255))
    draw.rectangle((ox + 8, oy + 2, ox + 14, oy + 8), outline=(170, 170, 170, 255))
    draw.rectangle((ox + 2, oy + 8, ox + 9, oy + 14), outline=(170, 170, 170, 255))

    # 12. 광석 (밝은 광맥 반점)
    _draw_noise_tile(img, TILE_ORE, 22, variance=16, border_darken=16)
    ox, oy = origin(TILE_ORE)
    for rx, ry in ((3, 4), (4, 5), (10, 3), (11, 4), (7, 9), (8, 10), (3, 11), (12, 11)):
        px[ox + rx, oy + ry] = (255, 255, 255, 255)

    # 13. 수정 (선명한 패싯)
    _draw_noise_tile(img, TILE_CRYSTAL, 23, variance=14, border_darken=6)
    ox, oy = origin(TILE_CRYSTAL)
    draw.line((ox + 2, oy + 13, ox + 13, oy + 2), fill=(255, 255, 255, 255))
    draw.line((ox + 1, oy + 8, ox + 8, oy + 1), fill=(255, 255, 255, 255))

    # 14. 점판암 (고대 유적 각인 격자)
    _draw_noise_tile(img, TILE_SLATE, 24, variance=14, border_darken=18)
    ox, oy = origin(TILE_SLATE)
    draw.rectangle((ox + 2, oy + 2, ox + 13, oy + 13), outline=(182, 182, 182, 255))
    draw.line((ox + 5, oy + 8, ox + 10, oy + 8), fill=(214, 214, 214, 255))

    # 15. 장식 (꽃/열매 밝은 하이라이트)
    _draw_noise_tile(img, TILE_DECOR, 25, variance=12, border_darken=4)
    ox, oy = origin(TILE_DECOR)
    for rx, ry in ((4, 4), (11, 5), (6, 11), (10, 10)):
        px[ox + rx, oy + ry] = (255, 255, 255, 255)

    scaled = img.resize((TILE_PX * GRID * UPSCALE, TILE_PX * GRID * UPSCALE), Image.Resampling.NEAREST)
    meta = PngImagePlugin.PngInfo()
    meta.add_text(ATLAS_VERSION_KEY, str(ATLAS_VERSION))
    _save_png_atomic(scaled, out, meta)
    return out
