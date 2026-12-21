"""UI 색상/타이포그래피 토큰 및 크로스 플랫폼 한글 폰트 로더.

Spec: designs.md §3 색상 및 타이포그래피 토큰
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ursina import Text, color


logger = logging.getLogger(__name__)


def hex_color(h: str, alpha: float = 1.0):
    c = color.hex(h)
    return color.rgba(c.r, c.g, c.b, alpha)


# designs.md §3 토큰
BG_PANEL = hex_color("#161B26", 0.86)
BG_PANEL_DARK = hex_color("#0E131D", 0.92)
BORDER_PANEL = hex_color("#5C6F91", 1.0)
BORDER_GOLD = hex_color("#E6B84C", 1.0)
TEXT_PRIMARY = hex_color("#F4F6FA", 1.0)
TEXT_MUTED = hex_color("#A7B4CC", 1.0)
HP_BAR = hex_color("#E04F5F", 1.0)
STAMINA_BAR = hex_color("#39C07F", 1.0)
HUNGER_BAR = hex_color("#E69F35", 1.0)
XP_BAR = hex_color("#4DA6FF", 1.0)
ACCENT_CRAFT = hex_color("#34A89B", 1.0)
ACCENT_DANGER = hex_color("#C93B4A", 1.0)
BTN_DEFAULT = hex_color("#2A354B", 0.96)
BTN_DISABLED = hex_color("#1E2430", 0.70)


_FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "C:/Windows/Fonts/malgun.ttf",
    "C:/Windows/Fonts/NanumGothic.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
)


def install_korean_font() -> str | None:
    """사용 가능한 한글 폰트를 탐색해 Ursina Text.default_font 에 적용한다.

    Decision: Ursina 8.x Text.font_setter 는 파일명 문자열을 application.fonts_folder 에서 탐색한다.
    """
    from panda3d.core import FontPool, getModelPath
    from ursina import application

    for candidate in _FONT_CANDIDATES:
        p = Path(candidate)
        if not p.is_file():
            continue
        try:
            getModelPath().append_path(str(p.parent.resolve()))
            loaded = FontPool.load_font(p.name)
            if loaded is not None and loaded.is_valid():
                application.fonts_folder = p.parent.resolve()
                Text.default_font = p.name
                Text.default_resolution = 1080 * Text.size
                logger.info("한글 폰트 로드 성공: %s", p)
                return str(p)
        except Exception as exc:  # noqa: BLE001
            logger.warning("한글 폰트 로드 실패 (%s): %s", p, exc)
    logger.warning("사용 가능한 한글 폰트를 찾지 못했습니다. 기본 폰트로 폴백합니다.")
    return None
