"""UI 색상/타이포그래피 토큰 및 크로스 플랫폼 한글 폰트 로더.

Spec: designs.md §3 색상 및 타이포그래피 토큰
"""

from __future__ import annotations

import logging
import math
from pathlib import Path

from ursina import Text, color


logger = logging.getLogger(__name__)


def hex_color(h: str, alpha: float = 1.0):
    c = color.hex(h)
    return color.rgba(c.r, c.g, c.b, alpha)


def rgba_with_alpha(col, alpha: float):
    """기존 색상의 RGB 채널을 유지한 채 알파만 [0.0, 1.0] 범위로 적용한다."""
    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
        clamped = 0.0
    else:
        try:
            af = float(alpha)
        except (TypeError, ValueError, OverflowError):
            af = 0.0
        clamped = max(0.0, min(1.0, af)) if math.isfinite(af) else 0.0
    return color.rgba(col.r, col.g, col.b, clamped)


# designs.md §3 기본 토큰
BG_PANEL = hex_color("#161B26", 0.86)
BG_PANEL_DARK = hex_color("#0E131D", 0.92)
BORDER_PANEL = hex_color("#5C6F91", 1.0)
BORDER_GOLD = hex_color("#E6B84C", 1.0)
TEXT_PRIMARY = hex_color("#F4F6FA", 1.0)
TEXT_MUTED = hex_color("#A7B4CC", 1.0)
TEXT_DISABLED = hex_color("#64748B", 1.0)
TEXT_ON_GOLD = hex_color("#0F172A", 1.0)
HP_BAR = hex_color("#E04F5F", 1.0)
STAMINA_BAR = hex_color("#39C07F", 1.0)
HUNGER_BAR = hex_color("#E69F35", 1.0)
XP_BAR = hex_color("#4DA6FF", 1.0)
ACCENT_CRAFT = hex_color("#34A89B", 1.0)
ACCENT_DANGER = hex_color("#C93B4A", 1.0)
ACCENT_WARNING = hex_color("#F59E0B", 1.0)
ACCENT_INFO = hex_color("#38BDF8", 1.0)
ACCENT_SUCCESS = hex_color("#22C55E", 1.0)
BTN_DEFAULT = hex_color("#2A354B", 0.96)
BTN_DISABLED = hex_color("#1E2430", 0.70)

# HUD 확장 시맨틱 토큰
BAR_TRACK = hex_color("#0F172A", 1.0)
SLOT_BG = hex_color("#182132", 0.94)
BOSS_BAR_P1 = hex_color("#A855F7", 1.0)
BOSS_BAR_P2 = hex_color("#F43F5E", 1.0)
BOSS_BAR_MID = hex_color("#F97316", 1.0)
BOSS_BAR_RARE = hex_color("#FACC15", 1.0)
STATUS_NEG_BG = hex_color("#7F1D1D", 0.90)
STATUS_POS_BG = hex_color("#065F46", 0.90)
SKILL_READY_BG = hex_color("#0F766E", 0.98)
SKILL_READY_BORDER = hex_color("#2DD4BF", 1.0)
SKILL_CD_BG = hex_color("#1E293B", 0.94)
SKILL_CD_BORDER = hex_color("#475569", 1.0)
SKILL_CD_TEXT = hex_color("#CBD5E1", 1.0)
BG_TOOLTIP = hex_color("#0B1220", 0.95)
BG_BANNER_RAID = hex_color("#7F1D1D", 0.88)
BG_MODAL_DIM = color.rgba32(6, 10, 18, 165)
BG_DEAD_OVERLAY = color.rgba32(70, 12, 18, 175)
HURT_FLASH_RGB = (220, 38, 38)
VIGNETTE_LOW_HP_RGB = (196, 24, 38)
VIGNETTE_WATER_RGB = (24, 152, 198)
VIGNETTE_BOSS_RGB = (30, 18, 46)
VIGNETTE_RAID_RGB = (58, 16, 26)
VIGNETTE_CALM_RGB = (14, 18, 28)
HOTBAR_HOVER_RGBA = color.rgba32(255, 255, 255, 25)

# 거점·안전지대·경제 시맨틱 토큰
BG_SAFE_ZONE = hex_color("#064E3B", 0.88)
BORDER_SAFE_ZONE = hex_color("#34D399", 1.0)
GOLD_COLOR = hex_color("#FACC15", 1.0)
ACCENT_PORTAL = hex_color("#38E0F0", 1.0)
ACCENT_INN = hex_color("#F59E0B", 1.0)

# 미니맵 마커 RGBA 팔레트 (단일 정의)
MINIMAP_BG_RGBA = (22, 27, 38, 255)
MINIMAP_WATER_RGBA = (48, 152, 214, 255)
MINIMAP_CAMPFIRE_RGBA = (249, 115, 22, 255)
MINIMAP_WAYPOINT_RGBA = (56, 224, 240, 255)
MINIMAP_STATION_RGBA = (52, 211, 153, 255)
MINIMAP_PEDESTAL_RGBA = (192, 132, 252, 255)
MINIMAP_RUIN_LOOT_RGBA = (251, 191, 36, 255)
MINIMAP_CHEST_RGBA = (226, 174, 108, 255)
MINIMAP_VEHICLE_RGBA = (96, 165, 250, 255)
MINIMAP_ANCHOR_RGBA = (163, 230, 53, 255)
MINIMAP_GRAVESTONE_RGBA = (248, 250, 252, 255)
MINIMAP_BOSS_RGBA = (232, 121, 249, 255)
MINIMAP_ELITE_CAMP_RGBA = (249, 115, 22, 255)
MINIMAP_RARE_BOSS_RGBA = (250, 204, 21, 255)
MINIMAP_RARE_BOSS_ALT_RGBA = (192, 132, 252, 255)
MINIMAP_ENEMY_RGBA = (239, 68, 68, 255)
MINIMAP_PLAYER_RGBA = (250, 204, 21, 255)
MINIMAP_ARROW_RGBA = (255, 255, 255, 255)
MINIMAP_ROAD_RGBA = (168, 152, 128, 255)
MINIMAP_BRIDGE_RGBA = (196, 146, 88, 255)
MINIMAP_CITY_RGBA = (255, 232, 110, 255)
MINIMAP_VILLAGE_RGBA = (74, 222, 128, 255)
MINIMAP_INN_RGBA = (251, 146, 60, 255)
MINIMAP_PORTAL_RGBA = (168, 85, 247, 255)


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
