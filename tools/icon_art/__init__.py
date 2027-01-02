"""Voxel Frontier 자체 도트 픽셀아트 아이콘 생성 라이브러리.

순수 Python + Pillow(`PIL.Image`, `PIL.ImageDraw`)만 사용하며 `numpy`, 동적 코드 실행,
엔진(`ursina`/`panda3d`/`direct`) 의존성이 전혀 없다.

배치 모듈 계약:
- `equipment.py`, `resources.py`, `consumables.py`, `world_items.py`,
  `skills_status.py`, `ui_tier2.py`는 각각 `render_batch() -> dict[str, Image.Image]`
  (32×32 RGBA)를 제공한다.
- `ui_tier2.py`는 추가로 `render_app_icon() -> Image.Image`(256×256 RGBA 권장,
  32×32도 허용)를 제공한다.
"""

from __future__ import annotations

TILE_SIZE: int = 32
ATLAS_COLS: int = 32
ATLAS_ROWS: int = 16
ATLAS_WIDTH: int = TILE_SIZE * ATLAS_COLS
ATLAS_HEIGHT: int = TILE_SIZE * ATLAS_ROWS
ATLAS_SLOTS: int = ATLAS_COLS * ATLAS_ROWS

__all__ = [
    "TILE_SIZE",
    "ATLAS_COLS",
    "ATLAS_ROWS",
    "ATLAS_WIDTH",
    "ATLAS_HEIGHT",
    "ATLAS_SLOTS",
]
