"""Voxel Frontier 도트 픽셀아트 팔레트 램프 및 32×32 RGBA 드로잉 프리미티브.

규격: docs/design/pixel_icon_spec.md
- 순수 Python + Pillow 전용 (`numpy` / 동적 실행 / 엔진 의존성 금지).
- 모든 좌표 기반 프리미티브는 직관적인 정수 포함(inclusive) 경계를 사용한다.
- `hash2`는 `render/atlas.py`와 동일한 결정적 32비트 믹싱을 사용한다.
- 광원 기본 방향은 좌상단 `(-1, -1)`이며, 외곽선은 순수 `#000000` 대신
  재질 톤의 딥 컬러를 사용해 어두운 UI 슬롯(`#0E131D`, `#182132`, `#0B1220`)
  위에서 또렷한 대비를 유지한다.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import hashlib
import math
from typing import Iterable, Sequence

from PIL import Image


TILE_SIZE: int = 32

RGB = tuple[int, int, int]
RGBA = tuple[int, int, int, int]
Point = tuple[int, int]

# render/ui_theme.py 배경/테두리 기준 색 (프리뷰 콘택트 시트 및 대비 계산용)
UI_BG_COLORS: dict[str, str] = {
    "bg_panel": "#161B26",
    "bg_panel_dark": "#0E131D",
    "slot_bg": "#182132",
    "bg_tooltip": "#0B1220",
    "border_panel": "#5C6F91",
    "border_gold": "#E6B84C",
    "text_primary": "#F4F6FA",
    "text_muted": "#A7B4CC",
    "text_disabled": "#64748B",
}


def clamp_u8(val: float) -> int:
    if val <= 0.0:
        return 0
    if val >= 255.0:
        return 255
    return int(round(val))


def hex_rgb(hex_color: str) -> RGB:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Expected 6-digit hex color, got {hex_color!r}")
    return (
        int(cleaned[0:2], 16),
        int(cleaned[2:4], 16),
        int(cleaned[4:6], 16),
    )


def hex_rgba(hex_color: str, alpha: int = 255) -> RGBA:
    r, g, b = hex_rgb(hex_color)
    return (r, g, b, clamp_u8(float(alpha)))


def rgb_rgba(rgb: RGB, alpha: int = 255) -> RGBA:
    return (clamp_u8(rgb[0]), clamp_u8(rgb[1]), clamp_u8(rgb[2]), clamp_u8(alpha))


def lerp_rgba(a: RGBA, b: RGBA, t: float) -> RGBA:
    u = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return (
        clamp_u8(a[0] + (b[0] - a[0]) * u),
        clamp_u8(a[1] + (b[1] - a[1]) * u),
        clamp_u8(a[2] + (b[2] - a[2]) * u),
        clamp_u8(a[3] + (b[3] - a[3]) * u),
    )


def tint_rgba(c: RGBA, factor: float, *, blue_shift: float = 0.0) -> RGBA:
    r = clamp_u8(c[0] * factor)
    g = clamp_u8(c[1] * factor)
    b = clamp_u8(c[2] * factor + blue_shift)
    return (r, g, b, c[3])


def _luminance(rgb: RGB) -> float:
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


@dataclass(frozen=True, slots=True)
class MaterialRamp:
    """재질/원소 5단계 명암 램프 (외곽선 → 암부 → 기본 → 명부 → 하이라이트)."""

    outline: RGBA
    dark: RGBA
    base: RGBA
    light: RGBA
    spec: RGBA

    def shade(self, level: int) -> RGBA:
        if level <= 0:
            return self.outline
        if level == 1:
            return self.dark
        if level == 2:
            return self.base
        if level == 3:
            return self.light
        return self.spec

    def stops(self) -> tuple[RGBA, RGBA, RGBA, RGBA]:
        return (self.dark, self.base, self.light, self.spec)

    def rgb_stops(self) -> tuple[RGB, RGB, RGB, RGB]:
        return (
            self.dark[:3],
            self.base[:3],
            self.light[:3],
            self.spec[:3],
        )


def make_ramp(outline: str, dark: str, base: str, light: str, spec: str) -> MaterialRamp:
    return MaterialRamp(
        outline=hex_rgba(outline),
        dark=hex_rgba(dark),
        base=hex_rgba(base),
        light=hex_rgba(light),
        spec=hex_rgba(spec),
    )


def make_ramp_from_hex(
    base_hex: str,
    *,
    outline_factor: float = 0.34,
    dark_factor: float = 0.68,
    light_factor: float = 1.24,
    spec_mix: float = 0.56,
    cool_shadow: bool = True,
) -> MaterialRamp:
    """기본 hex 색상에서 색상 편이(hue-shift)된 5단계 재질 램프를 자동 생성한다."""
    base_c = hex_rgba(base_hex)
    luma = _luminance(base_c[:3])
    shadow_shift = 12.0 if cool_shadow else 0.0
    outline_shift = 18.0 if cool_shadow else 0.0
    # 어두운 재질(흑요석/석탄 등)은 외곽선이 배경에 묻히지 않도록 최소 명도/청자색 림 보정
    if luma < 65.0:
        outline = (
            clamp_u8(max(24.0, base_c[0] * 0.55 + 10.0)),
            clamp_u8(max(22.0, base_c[1] * 0.50 + 8.0)),
            clamp_u8(max(36.0, base_c[2] * 0.62 + 18.0)),
            255,
        )
        dark = (
            clamp_u8(base_c[0] * 0.80 + 8.0),
            clamp_u8(base_c[1] * 0.78 + 8.0),
            clamp_u8(base_c[2] * 0.88 + 14.0),
            255,
        )
        light = lerp_rgba(base_c, (175, 190, 225, 255), 0.36)
        spec = lerp_rgba(base_c, (238, 245, 255, 255), 0.66)
    else:
        outline = (
            clamp_u8(max(18.0, base_c[0] * outline_factor)),
            clamp_u8(max(18.0, base_c[1] * outline_factor)),
            clamp_u8(max(28.0, base_c[2] * outline_factor + outline_shift)),
            255,
        )
        dark = tint_rgba(base_c, dark_factor, blue_shift=shadow_shift)
        light = lerp_rgba(tint_rgba(base_c, light_factor), (255, 252, 240, 255), 0.14)
        spec = lerp_rgba(base_c, (255, 252, 242, 255), spec_mix)
    return MaterialRamp(outline=outline, dark=dark, base=base_c, light=light, spec=spec)


# ---------------------------------------------------------------------------
# 확정 5단계 재질·원소·UI 팔레트 램프 테이블
# ---------------------------------------------------------------------------

RAMPS: dict[str, MaterialRamp] = {
    # 목재 계열
    "wood": make_ramp("#362018", "#6B4128", "#A47148", "#C89F74", "#E6C7A2"),
    "pine": make_ramp("#2C1C14", "#4E3422", "#6E4C2E", "#966B44", "#BE9468"),
    "frost_wood": make_ramp("#2A3B4F", "#506E8A", "#88AAC2", "#B8D6E8", "#E4F4FC"),
    "crystal_wood": make_ramp("#2E2656", "#504696", "#7E76E0", "#ADA8F8", "#E2E0FF"),
    "planks": make_ramp("#382316", "#765130", "#B2804C", "#D1A675", "#EBD0AA"),
    "planks_dark": make_ramp("#2F1E14", "#64442A", "#9E7244", "#BC9162", "#DCBA8E"),
    "treant_wood": make_ramp("#182B1E", "#2D4F2E", "#4A6E36", "#709648", "#A2C46C"),
    # 지형·광물·자연
    "stone": make_ramp("#28303E", "#5A6474", "#848B96", "#ADB6C4", "#DCE3EC"),
    "slate": make_ramp("#1E2236", "#353A54", "#4A4C62", "#6B728E", "#9AA3BE"),
    "dirt": make_ramp("#301E16", "#5E3F28", "#8A603E", "#B28258", "#D4AC82"),
    "sand": make_ramp("#524228", "#A69058", "#DEC88A", "#EFE0B0", "#FAF2D4"),
    "snow": make_ramp("#465D78", "#94B2CE", "#D4E4F2", "#ECF4FC", "#FFFFFF"),
    "water": make_ramp("#163252", "#2068A4", "#3098D6", "#68C4F2", "#B8ECFF"),
    "grass": make_ramp("#1A3820", "#387836", "#60B24C", "#8CD468", "#C8F0A2"),
    "leaves": make_ramp("#142C1E", "#245E30", "#388A3E", "#5CB854", "#98E080"),
    "coal": make_ramp("#343E54", "#262E3C", "#3A4456", "#5B6880", "#8B9BB6"),
    "sulfur": make_ramp("#403614", "#8F821C", "#CCC23E", "#EAE06E", "#FBF6AE"),
    "glass": make_ramp("#2C4E6A", "#68A8CC", "#BAE6FD", "#E0F4FF", "#FFFFFF"),
    # 금속 계열
    "copper": make_ramp("#3C1E18", "#8A4426", "#D97742", "#F0A268", "#FCD4A8"),
    "tin": make_ramp("#2E3844", "#707E88", "#B2BEC6", "#D2DCE2", "#EEF4F8"),
    "bronze": make_ramp("#3A2414", "#84501E", "#CD7F32", "#E6A85E", "#F8D8A0"),
    "iron": make_ramp("#2C3648", "#687484", "#9CA3AF", "#CBD5E1", "#F1F5F9"),
    "steel_dark": make_ramp("#263044", "#3F4B5E", "#64748B", "#94A3B8", "#CBD5E1"),
    "silver": make_ramp("#364258", "#8A98AE", "#C8D4E4", "#E2E8F0", "#FFFFFF"),
    "gold": make_ramp("#4A2E10", "#A66E14", "#F5B820", "#FACC15", "#FEF08A"),
    "ancient_gold": make_ramp("#442812", "#9A6218", "#E6A828", "#F4C844", "#FFF09E"),
    "frost_iron": make_ramp("#1E3E5C", "#3B82B8", "#7DD3FC", "#BAE6FD", "#F0F9FF"),
    "obsidian": make_ramp("#4A3468", "#2B1942", "#48266E", "#7C3AED", "#C4B5FD"),
    # 보석·마력 계열
    "amber": make_ramp("#44220E", "#A6560A", "#F59E0B", "#FBBF24", "#FEF08A"),
    "crystal": make_ramp("#1A3A5C", "#1CA6C8", "#38E0F0", "#8CF0FA", "#E4FCFF"),
    "rune": make_ramp("#1C2C5E", "#3B62C4", "#60A5FA", "#93C5FD", "#E0F2FE"),
    "aether": make_ramp("#34185A", "#6D34B8", "#A855F7", "#C084FC", "#F3E8FF"),
    "void": make_ramp("#3B1C66", "#2E1065", "#5B21B6", "#7C3AED", "#C4B5FD"),
    "ruby": make_ramp("#421222", "#991B2C", "#E11D48", "#FB7185", "#FFE4E6"),
    "emerald": make_ramp("#103A24", "#047857", "#10B981", "#4ADE80", "#BBF7D0"),
    "sapphire": make_ramp("#16285A", "#1D4ED8", "#3B82F6", "#60A5FA", "#DBEAFE"),
    "amethyst": make_ramp("#361A54", "#6D28D9", "#8B5CF6", "#A78BFA", "#EDE9FE"),
    "copper_red": make_ramp("#421A14", "#9A3412", "#C86D3B", "#EA8A52", "#FCD0AE"),
    # 유기·가죽·천·전리품
    "leather": make_ramp("#301A10", "#642C0E", "#92400E", "#B46428", "#DA9252"),
    "hunter": make_ramp("#1A2812", "#2C4214", "#3F6212", "#65A30D", "#A3E635"),
    "cloth": make_ramp("#384254", "#8A94A6", "#CBD5E1", "#E5E7EB", "#F8FAFC"),
    "silk": make_ramp("#364258", "#94A3B8", "#E2E8F0", "#F1F5F9", "#FFFFFF"),
    "shadow_silk": make_ramp("#4A3578", "#2A1F4E", "#4C1D95", "#6D28D9", "#A78BFA"),
    "bone": make_ramp("#443A2E", "#9C8E74", "#D8CCA8", "#F1EAD2", "#FFFDF2"),
    "herb": make_ramp("#14341C", "#1C7A3A", "#22C55E", "#6EE7B7", "#D1FAE5"),
    "parchment": make_ramp("#4A341C", "#A88444", "#E6C884", "#FDE68A", "#FEF9C3"),
    "blood": make_ramp("#3A0E14", "#7F1D1D", "#B91C1C", "#DC2626", "#F87171"),
    "meat": make_ramp("#46181A", "#9E2A32", "#DC4C54", "#F87171", "#FECACA"),
    "cooked_meat": make_ramp("#36160C", "#7C2D12", "#C2410C", "#EA580C", "#FDBA74"),
    "bread": make_ramp("#462810", "#9A5B14", "#D97706", "#F59E0B", "#FDE68A"),
    "berry": make_ramp("#420C22", "#9F1239", "#E11D48", "#FB7185", "#FECDD3"),
    "slime": make_ramp("#143822", "#16A34A", "#4ADE80", "#86EFAC", "#DCFCE7"),
    # 원소·상태이상·스탯
    "fire": make_ramp("#4A160C", "#B91C1C", "#EA580C", "#F97316", "#FEF08A"),
    "ice": make_ramp("#1C3B5C", "#0284C7", "#38BDF8", "#7DD3FC", "#E0F2FE"),
    "poison": make_ramp("#163414", "#15803D", "#22C55E", "#84CC16", "#D9F99D"),
    "lightning": make_ramp("#3E3212", "#CA8A04", "#FACC15", "#FEF08A", "#FFFFFF"),
    "bleed": make_ramp("#380B14", "#881337", "#DC2626", "#FB7185", "#FFE4E6"),
    "holy": make_ramp("#4A3A18", "#B48A20", "#FACC15", "#FEF08A", "#FFFFFF"),
    "arcane": make_ramp("#2A1858", "#5B21B6", "#8B5CF6", "#C4B5FD", "#F5F3FF"),
    "shadow": make_ramp("#2D2248", "#221E3A", "#3B335C", "#6366F1", "#A5B4FC"),
    "heal": make_ramp("#421222", "#9F1239", "#E04F5F", "#FB7185", "#FFE4E6"),
    "stamina": make_ramp("#0C3A2C", "#0F766E", "#39C07F", "#6EE7B7", "#D1FAE5"),
    "hunger": make_ramp("#46240E", "#B45309", "#E69F35", "#FBBF24", "#FEF08A"),
    "xp": make_ramp("#162E5A", "#1D68C4", "#4DA6FF", "#93C5FD", "#E0F2FE"),
    # UI 프레임·빈 슬롯·시맨틱
    "ui_slate": make_ramp("#243044", "#3B4A66", "#5C6F91", "#8CA0C2", "#CBD5E1"),
    "ui_gold": make_ramp("#442C12", "#9A6E1C", "#E6B84C", "#FACC15", "#FEF08A"),
    "ui_metal": make_ramp("#263042", "#4E5C74", "#7C8AA2", "#B0BDD0", "#E2E8F0"),
    "ui_wood": make_ramp("#321E14", "#623E24", "#92623A", "#BA8858", "#DFBA90"),
    "ui_danger": make_ramp("#3E121A", "#7F1D1D", "#C93B4A", "#F43F5E", "#FDA4AF"),
    "ui_safe": make_ramp("#0A3628", "#065F46", "#34D399", "#6EE7B7", "#D1FAE5"),
    "ui_info": make_ramp("#14344E", "#0369A1", "#38BDF8", "#7DD3FC", "#E0F2FE"),
    "ui_purple": make_ramp("#2E184E", "#6B21A8", "#A855F7", "#C084FC", "#F3E8FF"),
    "slot_silhouette": make_ramp("#28354C", "#384862", "#4F6280", "#6E83A4", "#93A7C4"),
}


def get_ramp(name: str, fallback_hex: str | None = None) -> MaterialRamp:
    """등록된 재질 램프를 반환한다. 미등록 이름이면 `fallback_hex`로 램프를 생성한다."""
    ramp = RAMPS.get(name)
    if ramp is not None:
        return ramp
    if fallback_hex is not None:
        return make_ramp_from_hex(fallback_hex)
    return RAMPS["iron"]


# ---------------------------------------------------------------------------
# 결정적 해시 & 캔버스 유틸리티
# ---------------------------------------------------------------------------


def hash2(x: int, y: int, seed: int) -> int:
    """실행 환경 및 PYTHONHASHSEED와 무관한 결정적 32비트 정수 해시."""
    h = ((int(x) * 374761393) + (int(y) * 668265263) + (int(seed) * 1442695041)) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return h ^ (h >> 16)


def hash_unit(x: int, y: int, seed: int) -> float:
    return (hash2(x, y, seed) & 0xFFFF) / 65535.0


def canvas_sha256(img: Image.Image) -> str:
    """이미지의 정규화된 RGBA 원시 바이트에 대한 SHA-256 16진수 해시를 반환한다."""
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    return hashlib.sha256(rgba.tobytes()).hexdigest()


def new_canvas(size: int = TILE_SIZE) -> Image.Image:
    return Image.new("RGBA", (size, size), (0, 0, 0, 0))


def _in_bounds(img: Image.Image, x: int, y: int) -> bool:
    return 0 <= x < img.width and 0 <= y < img.height


def _norm_rgba(color: RGBA | RGB) -> RGBA:
    if len(color) == 3:
        return (int(color[0]), int(color[1]), int(color[2]), 255)
    return (int(color[0]), int(color[1]), int(color[2]), int(color[3]))


def get_px(img: Image.Image, x: int, y: int) -> RGBA:
    if not _in_bounds(img, x, y):
        return (0, 0, 0, 0)
    px = img.getpixel((int(x), int(y)))
    return _norm_rgba(px)  # type: ignore[arg-type]


def set_px(img: Image.Image, x: int, y: int, color: RGBA | RGB) -> None:
    ix = int(x)
    iy = int(y)
    if _in_bounds(img, ix, iy):
        img.putpixel((ix, iy), _norm_rgba(color))


def blend_px(img: Image.Image, x: int, y: int, color: RGBA | RGB) -> None:
    """표준 Porter-Duff source-over 알파 합성으로 단일 픽셀을 찍는다."""
    ix = int(x)
    iy = int(y)
    if not _in_bounds(img, ix, iy):
        return
    sr, sg, sb, sa = _norm_rgba(color)
    if sa <= 0:
        return
    if sa >= 255:
        img.putpixel((ix, iy), (sr, sg, sb, 255))
        return
    dr, dg, db, da = _norm_rgba(img.getpixel((ix, iy)))  # type: ignore[arg-type]
    sa_f = sa / 255.0
    da_f = da / 255.0
    out_a = sa_f + da_f * (1.0 - sa_f)
    if out_a <= 0.0:
        img.putpixel((ix, iy), (0, 0, 0, 0))
        return
    out_r = (sr * sa_f + dr * da_f * (1.0 - sa_f)) / out_a
    out_g = (sg * sa_f + dg * da_f * (1.0 - sa_f)) / out_a
    out_b = (sb * sa_f + db * da_f * (1.0 - sa_f)) / out_a
    img.putpixel((ix, iy), (clamp_u8(out_r), clamp_u8(out_g), clamp_u8(out_b), clamp_u8(out_a * 255.0)))


# ---------------------------------------------------------------------------
# 도형 프리미티브 (정수 포함 경계)
# ---------------------------------------------------------------------------


def fill_rect(
    img: Image.Image,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    color: RGBA | RGB,
    *,
    blend: bool = False,
) -> None:
    lx0, lx1 = sorted((int(x0), int(x1)))
    ly0, ly1 = sorted((int(y0), int(y1)))
    col = _norm_rgba(color)
    fn = blend_px if blend else set_px
    for y in range(max(0, ly0), min(img.height - 1, ly1) + 1):
        for x in range(max(0, lx0), min(img.width - 1, lx1) + 1):
            fn(img, x, y, col)


def draw_hline(img: Image.Image, x0: int, x1: int, y: int, color: RGBA | RGB, *, blend: bool = False) -> None:
    fill_rect(img, x0, y, x1, y, color, blend=blend)


def draw_vline(img: Image.Image, x: int, y0: int, y1: int, color: RGBA | RGB, *, blend: bool = False) -> None:
    fill_rect(img, x, y0, x, y1, color, blend=blend)


def draw_line(
    img: Image.Image,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    color: RGBA | RGB,
    thickness: int = 1,
    *,
    blend: bool = False,
) -> None:
    """Bresenham 정수 직선. `thickness > 1`이면 원형/정사각 픽셀 브러시로 확장한다."""
    ix0, iy0 = int(x0), int(y0)
    ix1, iy1 = int(x1), int(y1)
    dx = abs(ix1 - ix0)
    dy = -abs(iy1 - iy0)
    sx = 1 if ix0 < ix1 else -1
    sy = 1 if iy0 < iy1 else -1
    err = dx + dy
    col = _norm_rgba(color)
    r = max(0, (int(thickness) - 1) // 2)
    extra = 1 if int(thickness) % 2 == 0 and int(thickness) > 1 else 0
    fn = blend_px if blend else set_px
    visited: set[Point] | None = set() if blend else None

    while True:
        if r == 0 and extra == 0:
            pt = (ix0, iy0)
            if visited is None or pt not in visited:
                if visited is not None:
                    visited.add(pt)
                fn(img, ix0, iy0, col)
        else:
            for py in range(iy0 - r, iy0 + r + extra + 1):
                for px in range(ix0 - r, ix0 + r + extra + 1):
                    pt = (px, py)
                    if visited is None or pt not in visited:
                        if visited is not None:
                            visited.add(pt)
                        fn(img, px, py, col)
        if ix0 == ix1 and iy0 == iy1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            ix0 += sx
        if e2 <= dx:
            err += dx
            iy0 += sy


def fill_circle(
    img: Image.Image,
    cx: float,
    cy: float,
    r: float,
    color: RGBA | RGB,
    *,
    blend: bool = False,
) -> None:
    if r < 0:
        return
    col = _norm_rgba(color)
    fn = blend_px if blend else set_px
    r2 = (r + 0.25) ** 2
    x_min = max(0, int(math.floor(cx - r - 1)))
    x_max = min(img.width - 1, int(math.ceil(cx + r + 1)))
    y_min = max(0, int(math.floor(cy - r - 1)))
    y_max = min(img.height - 1, int(math.ceil(cy + r + 1)))
    for y in range(y_min, y_max + 1):
        dy = y - cy
        for x in range(x_min, x_max + 1):
            dx = x - cx
            if dx * dx + dy * dy <= r2:
                fn(img, x, y, col)


def fill_ellipse(
    img: Image.Image,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    color: RGBA | RGB,
    *,
    blend: bool = False,
) -> None:
    if rx <= 0 or ry <= 0:
        return
    col = _norm_rgba(color)
    fn = blend_px if blend else set_px
    ex = rx + 0.25
    ey = ry + 0.25
    x_min = max(0, int(math.floor(cx - ex - 1)))
    x_max = min(img.width - 1, int(math.ceil(cx + ex + 1)))
    y_min = max(0, int(math.floor(cy - ey - 1)))
    y_max = min(img.height - 1, int(math.ceil(cy + ey + 1)))
    for y in range(y_min, y_max + 1):
        ny = (y - cy) / ey
        for x in range(x_min, x_max + 1):
            nx = (x - cx) / ex
            if nx * nx + ny * ny <= 1.0:
                fn(img, x, y, col)


def fill_diamond(
    img: Image.Image,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    color: RGBA | RGB,
    *,
    blend: bool = False,
) -> None:
    if rx <= 0 or ry <= 0:
        return
    col = _norm_rgba(color)
    fn = blend_px if blend else set_px
    x_min = max(0, int(math.floor(cx - rx - 1)))
    x_max = min(img.width - 1, int(math.ceil(cx + rx + 1)))
    y_min = max(0, int(math.floor(cy - ry - 1)))
    y_max = min(img.height - 1, int(math.ceil(cy + ry + 1)))
    for y in range(y_min, y_max + 1):
        ny = abs(y - cy) / ry
        for x in range(x_min, x_max + 1):
            nx = abs(x - cx) / rx
            if nx + ny <= 1.02:
                fn(img, x, y, col)


def fill_polygon(
    img: Image.Image,
    points: Sequence[tuple[float, float]],
    color: RGBA | RGB,
    *,
    blend: bool = False,
) -> None:
    """안티앨리어싱 없는 결정적 스캔라인 다각형 채우기."""
    if len(points) < 3:
        return
    col = _norm_rgba(color)
    fn = blend_px if blend else set_px
    ys = [p[1] for p in points]
    y_min = max(0, int(math.floor(min(ys))))
    y_max = min(img.height - 1, int(math.ceil(max(ys))))
    n = len(points)
    for y in range(y_min, y_max + 1):
        sy = y + 0.001  # 꼭짓점 이중 교차 방지용 결정적 오프셋
        xs: list[float] = []
        for i in range(n):
            x0, y0 = points[i]
            x1, y1 = points[(i + 1) % n]
            if (y0 <= sy < y1) or (y1 <= sy < y0):
                t = (sy - y0) / (y1 - y0)
                xs.append(x0 + t * (x1 - x0))
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            sx = max(0, int(math.ceil(xs[k] - 0.5)))
            ex = min(img.width - 1, int(math.floor(xs[k + 1] + 0.5)))
            for x in range(sx, ex + 1):
                fn(img, x, y, col)


def fill_capsule(
    img: Image.Image,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    r: float,
    color: RGBA | RGB,
    *,
    blend: bool = False,
) -> None:
    if r < 0:
        return
    col = _norm_rgba(color)
    fn = blend_px if blend else set_px
    vx = x1 - x0
    vy = y1 - y0
    len_sq = vx * vx + vy * vy
    r2 = (r + 0.25) ** 2
    x_min = max(0, int(math.floor(min(x0, x1) - r - 1)))
    x_max = min(img.width - 1, int(math.ceil(max(x0, x1) + r + 1)))
    y_min = max(0, int(math.floor(min(y0, y1) - r - 1)))
    y_max = min(img.height - 1, int(math.ceil(max(y0, y1) + r + 1)))
    for y in range(y_min, y_max + 1):
        for x in range(x_min, x_max + 1):
            if len_sq <= 1e-9:
                t = 0.0
            else:
                t = ((x - x0) * vx + (y - y0) * vy) / len_sq
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
            px = x0 + t * vx
            py = y0 + t * vy
            if (x - px) ** 2 + (y - py) ** 2 <= r2:
                fn(img, x, y, col)


def mirror_x(img: Image.Image, *, fold_left_to_right: bool = False) -> Image.Image:
    """이미지를 좌우 반전하거나(`fold_left_to_right=True`일 때 왼쪽 절반을 오른쪽으로 대칭 복제)."""
    if not fold_left_to_right:
        return img.transpose(Image.Transpose.FLIP_LEFT_RIGHT).convert("RGBA")
    out = img.copy().convert("RGBA")
    w, h = out.size
    half = w // 2
    for y in range(h):
        for x in range(half):
            out.putpixel((w - 1 - x, y), out.getpixel((x, y)))
    return out


def rotate_ccw_or_flip(
    img: Image.Image,
    *,
    rot90: int = 0,
    flip_x: bool = False,
    flip_y: bool = False,
) -> Image.Image:
    """90도 단위 회전(반시계 방향) 및 좌우/상하 반전을 수행한다."""
    out = img.convert("RGBA")
    steps = rot90 % 4
    if steps == 1:
        out = out.transpose(Image.Transpose.ROTATE_90)
    elif steps == 2:
        out = out.transpose(Image.Transpose.ROTATE_180)
    elif steps == 3:
        out = out.transpose(Image.Transpose.ROTATE_270)
    if flip_x:
        out = out.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if flip_y:
        out = out.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    return out


# ---------------------------------------------------------------------------
# 외곽선 · 방향성 명암 · 디더링 · 스페큘러
# ---------------------------------------------------------------------------


def apply_outline(
    img: Image.Image,
    outline_rgba: RGBA | RGB,
    *,
    eight_neighbor: bool = False,
    alpha_threshold: int = 16,
    in_place: bool = False,
) -> Image.Image:
    """불투명 픽셀 바깥의 투명 픽셀에만 1px 재질 톤 외곽선을 추가한다."""
    src = img.convert("RGBA")
    w, h = src.size
    col = _norm_rgba(outline_rgba)
    src_px = src.load()
    to_draw: list[Point] = []
    neighbors: tuple[Point, ...]
    if eight_neighbor:
        neighbors = (
            (-1, 0), (1, 0), (0, -1), (0, 1),
            (-1, -1), (1, -1), (-1, 1), (1, 1),
        )
    else:
        neighbors = ((-1, 0), (1, 0), (0, -1), (0, 1))

    for y in range(h):
        for x in range(w):
            if src_px[x, y][3] >= alpha_threshold:
                continue
            for dx, dy in neighbors:
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h and src_px[nx, ny][3] >= alpha_threshold:
                    to_draw.append((x, y))
                    break

    out = img if (in_place and img.mode == "RGBA") else src.copy()
    out_px = out.load()
    for x, y in to_draw:
        out_px[x, y] = col
    return out


def apply_shading_pass(
    img: Image.Image,
    ramp: MaterialRamp,
    *,
    light_dir: tuple[float, float] = (-1.0, -1.0),
    rim_color: RGBA | RGB | None = None,
    contrast: float = 1.0,
    dither: bool = False,
    alpha_threshold: int = 16,
) -> Image.Image:
    """좌상단(기본 `(-1, -1)`) 방향성 광원으로 불투명 마스크에 4단계 재질 램프를 적용한다."""
    src = img.convert("RGBA")
    w, h = src.size
    px = src.load()
    opaque = [[px[x, y][3] >= alpha_threshold for x in range(w)] for y in range(h)]
    coords = [(x, y) for y in range(h) for x in range(w) if opaque[y][x]]
    if not coords:
        return src

    xs = [c[0] for c in coords]
    ys = [c[1] for c in coords]
    cx = (min(xs) + max(xs)) * 0.5
    cy = (min(ys) + max(ys)) * 0.5
    span = max(1.0, max(max(xs) - min(xs), max(ys) - min(ys)) * 0.5)

    lx, ly = light_dir
    llen = math.hypot(lx, ly) or 1.0
    lx /= llen
    ly /= llen

    # BFS 에지 거리맵(입체 볼록감 + 광원 방향 법선 근사)
    dist = [[-1] * w for _ in range(h)]
    q: deque[Point] = deque()
    for x, y in coords:
        if x == 0 or y == 0 or x == w - 1 or y == h - 1:
            dist[y][x] = 0
            q.append((x, y))
        elif not (opaque[y - 1][x] and opaque[y + 1][x] and opaque[y][x - 1] and opaque[y][x + 1]):
            dist[y][x] = 0
            q.append((x, y))
    while q:
        x, y = q.popleft()
        nd = dist[y][x] + 1
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h and opaque[ny][nx] and dist[ny][nx] == -1:
                dist[ny][nx] = nd
                q.append((nx, ny))

    max_dist = max(1, max(dist[y][x] for x, y in coords))
    out = src.copy()
    out_px = out.load()
    rim = _norm_rgba(rim_color) if rim_color is not None else None
    bayer2 = ((0.0, 0.5), (0.75, 0.25))

    for x, y in coords:
        orig_a = px[x, y][3]
        # 에지 기반 로컬 법선 추정: 비어있는 방향 쪽을 향하도록 계산
        nx = 0.0
        ny = 0.0
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)):
            tx, ty = x + dx, y + dy
            if tx < 0 or ty < 0 or tx >= w or ty >= h or not opaque[ty][tx]:
                nx += dx
                ny += dy
        nlen = math.hypot(nx, ny)
        if nlen > 0.0:
            nx /= nlen
            ny /= nlen
        # 전체 실루엣 위치 기울기(좌상단이 밝고 우하단이 어둡게)
        px_norm = (x - cx) / span
        py_norm = (y - cy) / span
        global_dot = px_norm * lx + py_norm * ly
        local_dot = nx * lx + ny * ly
        depth_bias = (dist[y][x] / max_dist) * 0.28
        score = (0.58 * global_dot + 0.42 * local_dot) * contrast + depth_bias

        if dither:
            score += (bayer2[y & 1][x & 1] - 0.375) * 0.22

        if rim is not None and dist[y][x] == 0 and local_dot < -0.25 and global_dot < 0.0:
            out_px[x, y] = (rim[0], rim[1], rim[2], orig_a)
            continue

        if score >= 0.62:
            c = ramp.spec
        elif score >= 0.16:
            c = ramp.light
        elif score >= -0.24:
            c = ramp.base
        else:
            c = ramp.dark
        out_px[x, y] = (c[0], c[1], c[2], orig_a)

    return out


def shade_mask(
    mask_pts_or_img: Image.Image | Iterable[Point],
    ramp: MaterialRamp,
    *,
    size: int = TILE_SIZE,
    light_dir: tuple[float, float] = (-1.0, -1.0),
    rim_color: RGBA | RGB | None = None,
    dither: bool = False,
    outline: bool = True,
) -> Image.Image:
    """픽셀 좌표 집합 또는 알파 마스크 이미지를 램프 명암 + 선택적 외곽선으로 렌더링한다."""
    if isinstance(mask_pts_or_img, Image.Image):
        canvas = mask_pts_or_img.convert("RGBA")
    else:
        canvas = new_canvas(size)
        for x, y in mask_pts_or_img:
            set_px(canvas, x, y, ramp.base)
    shaded = apply_shading_pass(
        canvas,
        ramp,
        light_dir=light_dir,
        rim_color=rim_color,
        dither=dither,
    )
    if outline:
        shaded = apply_outline(shaded, ramp.outline)
    return shaded


def add_specular(
    img: Image.Image,
    pts_or_mask: Image.Image | Iterable[Point],
    color: RGBA | RGB,
) -> None:
    """좌표 목록 또는 알파 마스크 위치에 스페큘러 하이라이트 픽셀을 합성한다."""
    col = _norm_rgba(color)
    if isinstance(pts_or_mask, Image.Image):
        mask = pts_or_mask.convert("RGBA")
        mp = mask.load()
        for y in range(min(img.height, mask.height)):
            for x in range(min(img.width, mask.width)):
                if mp[x, y][3] >= 16:
                    blend_px(img, x, y, col)
    else:
        for x, y in pts_or_mask:
            blend_px(img, x, y, col)


def add_dither(
    img: Image.Image,
    color_a: RGBA | RGB,
    color_b: RGBA | RGB,
    *,
    x0: int = 0,
    y0: int = 0,
    x1: int | None = None,
    y1: int | None = None,
    pattern: str = "checker",
    mask: Image.Image | None = None,
    only_opaque: bool = True,
) -> None:
    """지정 영역(불투명 픽셀 또는 마스크 기준)에 결정적 도트 디더링을 적용한다."""
    ca = _norm_rgba(color_a)
    cb = _norm_rgba(color_b)
    ex = (img.width - 1) if x1 is None else min(img.width - 1, int(x1))
    ey = (img.height - 1) if y1 is None else min(img.height - 1, int(y1))
    px = img.load()
    mp = mask.convert("RGBA").load() if mask is not None else None
    bayer2 = ((0, 2), (3, 1))
    for y in range(max(0, int(y0)), ey + 1):
        for x in range(max(0, int(x0)), ex + 1):
            if only_opaque and px[x, y][3] < 16:
                continue
            if mp is not None and (x >= mask.width or y >= mask.height or mp[x, y][3] < 16):
                continue
            if pattern == "bayer2":
                col = ca if bayer2[y & 1][x & 1] < 2 else cb
            else:
                col = ca if ((x + y) & 1) == 0 else cb
            px[x, y] = (col[0], col[1], col[2], px[x, y][3] if only_opaque else col[3])


# ---------------------------------------------------------------------------
# 오버레이 · 원소 · 보석 · 아이소메트릭 블록 · 프레임
# ---------------------------------------------------------------------------


def stamp_overlay(base: Image.Image, overlay: Image.Image, dx: int = 0, dy: int = 0) -> Image.Image:
    """`overlay`를 `(dx, dy)` 오프셋에 알파 합성한 새 이미지를 반환한다."""
    out = base.copy().convert("RGBA")
    ov = overlay.convert("RGBA")
    op = ov.load()
    for y in range(ov.height):
        for x in range(ov.width):
            c = op[x, y]
            if c[3] > 0:
                blend_px(out, x + dx, y + dy, c)
    return out


def overlay_gem(
    img: Image.Image,
    cx: int,
    cy: int,
    ramp: MaterialRamp,
    *,
    radius: int = 2,
) -> Image.Image:
    """중심 `(cx, cy)`에 컷팅된 보석 + 외곽선 + 좌상단 반사광을 덧그린다."""
    out = img.copy().convert("RGBA")
    r = max(1, int(radius))
    gem = new_canvas(out.width)
    fill_diamond(gem, cx, cy, r, r, ramp.base)
    for y in range(cy - r, cy + r + 1):
        for x in range(cx - r, cx + r + 1):
            if get_px(gem, x, y)[3] > 0:
                if x < cx and y <= cy:
                    set_px(gem, x, y, ramp.light)
                elif x > cx and y >= cy:
                    set_px(gem, x, y, ramp.dark)
    set_px(gem, max(0, cx - (1 if r >= 2 else 0)), max(0, cy - (1 if r >= 2 else 0)), ramp.spec)
    gem = apply_outline(gem, ramp.outline)
    return stamp_overlay(out, gem)


def overlay_element(
    img: Image.Image,
    element: str,
    *,
    intensity: float = 1.0,
    seed: int = 1,
) -> Image.Image:
    """아이콘 가장자리/상단에 불·냉기·독·번개·출혈·룬·에테르·신성·암영·자연 장식을 합성한다."""
    key = element.strip().lower()
    if key == "ice":
        key = "frost"
    out = img.copy().convert("RGBA")
    ov = new_canvas(out.width)
    strength = max(0.3, min(1.5, float(intensity)))
    a_hi = clamp_u8(230 * min(1.0, strength))
    a_soft = clamp_u8(150 * min(1.0, strength))

    if key == "fire":
        r = RAMPS["fire"]
        flames = ((22, 6), (24, 8), (20, 9), (26, 12), (23, 4))
        for i, (fx, fy) in enumerate(flames):
            if i == 4 and strength < 0.8:
                continue
            set_px(ov, fx, fy, (r.dark[0], r.dark[1], r.dark[2], a_soft))
            set_px(ov, fx, fy - 1, (r.base[0], r.base[1], r.base[2], a_hi))
            set_px(ov, fx, fy - 2, (r.light[0], r.light[1], r.light[2], a_hi))
            set_px(ov, fx - 1, fy - 1, (r.spec[0], r.spec[1], r.spec[2], a_hi))
        set_px(ov, 25, 4, (r.spec[0], r.spec[1], r.spec[2], a_hi))
        set_px(ov, 19, 6, (r.base[0], r.base[1], r.base[2], a_hi))
    elif key == "frost":
        r = RAMPS["ice"]
        for cx, cy in ((24, 7), (8, 22), (26, 15)):
            set_px(ov, cx, cy, (r.spec[0], r.spec[1], r.spec[2], a_hi))
            set_px(ov, cx - 1, cy, (r.light[0], r.light[1], r.light[2], a_soft))
            set_px(ov, cx + 1, cy, (r.light[0], r.light[1], r.light[2], a_soft))
            set_px(ov, cx, cy - 1, (r.light[0], r.light[1], r.light[2], a_soft))
            set_px(ov, cx, cy + 1, (r.base[0], r.base[1], r.base[2], a_soft))
    elif key == "poison":
        r = RAMPS["poison"]
        for dx, dy in ((23, 9), (25, 13), (21, 16), (26, 7)):
            set_px(ov, dx, dy, (r.base[0], r.base[1], r.base[2], a_hi))
            set_px(ov, dx, dy + 1, (r.dark[0], r.dark[1], r.dark[2], a_hi))
            set_px(ov, dx, dy - 1, (r.spec[0], r.spec[1], r.spec[2], a_soft))
        fill_circle(ov, 25, 6, 1, (r.light[0], r.light[1], r.light[2], a_soft), blend=True)
    elif key == "lightning":
        r = RAMPS["lightning"]
        pts = ((25, 3), (22, 7), (25, 7), (21, 12), (24, 12), (20, 17))
        for i in range(len(pts) - 1):
            draw_line(ov, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], (r.light[0], r.light[1], r.light[2], a_hi))
        set_px(ov, 22, 7, (r.spec[0], r.spec[1], r.spec[2], a_hi))
        set_px(ov, 24, 12, (r.spec[0], r.spec[1], r.spec[2], a_hi))
    elif key == "bleed":
        r = RAMPS["bleed"]
        for bx, by in ((23, 12), (25, 16), (20, 18)):
            set_px(ov, bx, by, (r.light[0], r.light[1], r.light[2], a_hi))
            set_px(ov, bx, by + 1, (r.base[0], r.base[1], r.base[2], a_hi))
            set_px(ov, bx, by + 2, (r.dark[0], r.dark[1], r.dark[2], a_hi))
    elif key == "rune":
        r = RAMPS["rune"]
        draw_line(ov, 23, 5, 23, 11, (r.light[0], r.light[1], r.light[2], a_hi))
        draw_line(ov, 21, 7, 25, 7, (r.spec[0], r.spec[1], r.spec[2], a_hi))
        draw_line(ov, 23, 5, 26, 8, (r.base[0], r.base[1], r.base[2], a_soft))
        set_px(ov, 8, 8, (r.spec[0], r.spec[1], r.spec[2], a_soft))
        set_px(ov, 7, 9, (r.base[0], r.base[1], r.base[2], a_soft))
    elif key == "aether":
        r = RAMPS["aether"]
        for sx, sy in ((24, 6), (7, 9), (26, 20)):
            set_px(ov, sx, sy, (r.spec[0], r.spec[1], r.spec[2], a_hi))
            set_px(ov, sx - 1, sy, (r.light[0], r.light[1], r.light[2], a_soft))
            set_px(ov, sx + 1, sy, (r.light[0], r.light[1], r.light[2], a_soft))
            set_px(ov, sx, sy - 1, (r.light[0], r.light[1], r.light[2], a_soft))
            set_px(ov, sx, sy + 1, (r.base[0], r.base[1], r.base[2], a_soft))
    elif key == "holy":
        r = RAMPS["holy"]
        for sx, sy in ((24, 6), (8, 7)):
            draw_hline(ov, sx - 2, sx + 2, sy, (r.light[0], r.light[1], r.light[2], a_soft))
            draw_vline(ov, sx, sy - 2, sy + 2, (r.light[0], r.light[1], r.light[2], a_soft))
            set_px(ov, sx, sy, (r.spec[0], r.spec[1], r.spec[2], a_hi))
    elif key in ("shadow", "void"):
        r = RAMPS["void"] if key == "void" else RAMPS["shadow"]
        for i in range(6):
            ox = 20 + (hash2(i, 1, seed) % 8)
            oy = 5 + (hash2(i, 2, seed) % 10)
            fill_circle(ov, ox, oy, 1, (r.light[0], r.light[1], r.light[2], a_soft), blend=True)
            set_px(ov, ox, oy, (r.dark[0], r.dark[1], r.dark[2], a_hi))
    elif key == "nature":
        r = RAMPS["herb"]
        for lx, ly in ((22, 8), (24, 7), (25, 6), (23, 9), (7, 21), (8, 20)):
            set_px(ov, lx, ly, (r.light[0], r.light[1], r.light[2], a_hi))
        set_px(ov, 25, 6, (r.spec[0], r.spec[1], r.spec[2], a_hi))
    else:
        raise ValueError(f"Unknown element overlay: {element!r}")
    return stamp_overlay(out, ov)


def draw_iso_cube(
    top_rgb: RGB,
    left_rgb: RGB,
    right_rgb: RGB,
    *,
    size: int = TILE_SIZE,
    accent: str | RGB | None = None,
    emissive: bool = False,
    style: str | None = None,
    accent_rgb: RGB | None = None,
    seed: int = 1,
    outline_rgba: RGBA | None = None,
) -> Image.Image:
    """32×32 기준 선명한 아이소메트릭 복셀 큐브를 그린다.

    `style` (또는 문자열 `accent`):
    `plain`, `dirt`, `stone`, `cobble`, `sand`, `snow`, `wood_log`, `planks`,
    `grass`, `leaves`, `crystal`, `ore`, `slate`, `brick`.
    """
    eff_accent_rgb = accent_rgb if accent_rgb is not None else (accent if isinstance(accent, tuple) else None)
    if style is not None:
        eff_style = style
    elif isinstance(accent, str):
        eff_style = accent
    elif eff_accent_rgb is not None:
        eff_style = "ore"
    else:
        eff_style = "plain"

    img = new_canvas(size)
    cx = size // 2
    cy = size // 2
    half_w = int(round(size * 0.375))  # 12 @ 32px
    half_h = int(round(size * 0.1875))  # 6 @ 32px
    wall_h = int(round(size * 0.40625))  # 13 @ 32px

    top_y = cy - half_h - wall_h // 2 + 1
    mid_y = top_y + half_h
    bot_y = mid_y + wall_h

    def _shade_rgb(rgb: RGB, f: float, add: int = 0) -> RGBA:
        return (
            clamp_u8(rgb[0] * f + add),
            clamp_u8(rgb[1] * f + add),
            clamp_u8(rgb[2] * f + add),
            255,
        )

    def _face_of(x: int, y: int) -> str | None:
        # 윗면 마름모
        dx = abs(x - cx)
        dy_top = y - (top_y + half_h)
        if dx / max(1, half_w) + abs(dy_top) / max(1, half_h) <= 1.0:
            return "top"
        # 왼쪽 면 평행사변형
        if cx - half_w <= x < cx:
            t = (x - (cx - half_w)) / max(1, half_w)
            y_hi = mid_y + t * half_h
            y_lo = y_hi + wall_h
            if y_hi <= y <= y_lo:
                return "left"
        # 오른쪽 면 평행사변형
        if cx <= x <= cx + half_w:
            t = (x - cx) / max(1, half_w)
            y_hi = mid_y + half_h - t * half_h
            y_lo = y_hi + wall_h
            if y_hi <= y <= y_lo:
                return "right"
        return None

    top_f = 1.12 if not emissive else 1.24
    left_f = 0.90 if not emissive else 1.02
    right_f = 0.66 if not emissive else 0.78

    for y in range(size):
        for x in range(size):
            face = _face_of(x, y)
            if face is None:
                continue
            n = hash_unit(x, y, seed)
            if face == "top":
                base = top_rgb
                mul = top_f
            elif face == "left":
                base = left_rgb
                mul = left_f
            else:
                base = right_rgb
                mul = right_f

            jitter = (n - 0.5) * 0.16
            col = _shade_rgb(base, mul + jitter)

            if eff_style in ("dirt", "sand"):
                if n > 0.84:
                    col = _shade_rgb(base, mul * 0.74)
                elif n < 0.12:
                    col = _shade_rgb(base, mul * 1.18)
            elif eff_style in ("cobble", "stone", "slate", "brick"):
                mortar = (y % 4 == 0) or (((x + (y // 4) * 3) % 5 == 0) if face != "top" else ((x + y) % 5 == 0))
                if eff_style == "cobble" and mortar:
                    col = _shade_rgb(base, mul * 0.62)
                elif eff_style == "brick" and face != "top" and ((y % 4 == 0) or ((x + (y // 4) * 4) % 6 == 0)):
                    col = _shade_rgb(base, mul * 0.58)
                elif eff_style == "slate" and ((x - y) % 6 == 0):
                    col = _shade_rgb(base, mul * 0.72)
                elif n > 0.82:
                    col = _shade_rgb(base, mul * 1.14)
            elif eff_style == "planks":
                seam = (y % 4 == 0) if face != "top" else ((x - y) % 5 == 0)
                if seam:
                    col = _shade_rgb(base, mul * 0.64)
                elif hash_unit(x // 2, y, seed + 7) > 0.78:
                    col = _shade_rgb(base, mul * 1.10)
            elif eff_style == "wood_log":
                if face == "top":
                    ring_d = math.hypot((x - cx) * 0.8, (y - mid_y) * 1.55)
                    heart_rgb = (
                        clamp_u8(base[0] * 1.32 + 18),
                        clamp_u8(base[1] * 1.28 + 14),
                        clamp_u8(base[2] * 1.20 + 10),
                    )
                    if int(ring_d) % 3 == 0:
                        col = _shade_rgb(heart_rgb, 0.86)
                    else:
                        col = _shade_rgb(heart_rgb, 1.08)
                else:
                    if (x + (hash2(x, 0, seed) % 2)) % 3 == 0:
                        col = _shade_rgb(base, mul * 0.72)
            elif eff_style == "snow":
                if face == "top":
                    col = _shade_rgb(base, 1.08 + (n - 0.5) * 0.06, add=6)
                else:
                    t = (x - (cx - half_w)) / max(1, half_w) if face == "left" else (cx + half_w - x) / max(1, half_w)
                    y_edge = mid_y + t * half_h
                    drip = 3 + (hash2(x, 11, seed) % 3)
                    if y <= y_edge + drip:
                        col = _shade_rgb((236, 244, 252), 1.02 if face == "left" else 0.88)
                    else:
                        col = _shade_rgb((138, 96, 62), left_f if face == "left" else right_f)
            elif eff_style == "grass":
                if face == "top":
                    col = _shade_rgb((96, 178, 76), 1.06 + (n - 0.5) * 0.14)
                else:
                    t = (x - (cx - half_w)) / max(1, half_w) if face == "left" else (cx + half_w - x) / max(1, half_w)
                    y_edge = mid_y + t * half_h
                    drip = 2 + (hash2(x, 5, seed) % 3)
                    if y <= y_edge + drip:
                        col = _shade_rgb((96, 178, 76), left_f if face == "left" else right_f)
                    else:
                        col = _shade_rgb((138, 96, 62), left_f if face == "left" else right_f)
            elif eff_style == "leaves":
                if n > 0.72:
                    col = _shade_rgb(base, mul * 1.24)
                elif n < 0.25:
                    col = _shade_rgb(base, mul * 0.62)
            elif eff_style == "crystal":
                facet = (x - cx) + (y - mid_y)
                if facet % 6 == 0:
                    col = _shade_rgb(base, mul * 1.26, add=26)
                elif (x + y) % 5 == 0:
                    col = _shade_rgb(base, mul * 0.80)
            elif eff_style == "ore" and eff_accent_rgb is not None:
                if hash_unit(x // 2, y // 2, seed + 31) > 0.72 and hash_unit(x, y, seed + 13) > 0.35:
                    col = _shade_rgb(eff_accent_rgb, 1.12 if face == "top" else (0.98 if face == "left" else 0.78))

            set_px(img, x, y, col)

    # 모서리 엣지 베벨 하이라이트(윗면 능선 및 중앙 수직 모서리)
    for x in range(cx - half_w + 1, cx + half_w):
        dx = abs(x - cx)
        hy = mid_y + int(round((half_w - dx) * (half_h / max(1, half_w))))
        if _in_bounds(img, x, hy) and get_px(img, x, hy)[3] > 0:
            cur = get_px(img, x, hy)
            set_px(img, x, hy, lerp_rgba(cur, (255, 255, 255, 255), 0.30 if emissive else 0.20))
    for y in range(mid_y + half_h, bot_y):
        if _in_bounds(img, cx, y) and get_px(img, cx, y)[3] > 0:
            cur = get_px(img, cx, y)
            set_px(img, cx, y, lerp_rgba(cur, (255, 255, 255, 255), 0.22 if emissive else 0.14))

    if emissive:
        set_px(img, cx - 2, top_y + 3, (255, 255, 255, 235))
        set_px(img, cx - 1, top_y + 3, lerp_rgba(_shade_rgb(top_rgb, 1.2), (255, 255, 255, 255), 0.55))
        set_px(img, cx - 4, mid_y + 6, (255, 255, 255, 210))

    avg_r = (top_rgb[0] + right_rgb[0]) // 2
    avg_g = (top_rgb[1] + right_rgb[1]) // 2
    avg_b = (top_rgb[2] + right_rgb[2]) // 2
    if outline_rgba is None:
        ol = (
            clamp_u8(max(20.0, avg_r * 0.34)),
            clamp_u8(max(20.0, avg_g * 0.34)),
            clamp_u8(max(32.0, avg_b * 0.38 + 16.0)),
            255,
        )
    else:
        ol = outline_rgba
    return apply_outline(img, ol)


def draw_slot_silhouette(
    img: Image.Image,
    fg_rgba: RGBA | RGB | None = None,
    outline_rgba: RGBA | RGB | None = None,
    *,
    alpha_threshold: int = 16,
) -> Image.Image:
    """빈 장비 슬롯용 각인(engraved) 실루엣 스타일로 변환한다(`SLOT_BG #182132` 대비)."""
    ramp = RAMPS["slot_silhouette"]
    fg = _norm_rgba(fg_rgba) if fg_rgba is not None else ramp.base
    ol = _norm_rgba(outline_rgba) if outline_rgba is not None else ramp.outline
    hi = lerp_rgba(fg, (205, 220, 240, fg[3]), 0.35)
    lo = lerp_rgba(fg, ol, 0.35)

    src = img.convert("RGBA")
    w, h = src.size
    sp = src.load()
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    op = out.load()
    for y in range(h):
        for x in range(w):
            if sp[x, y][3] < alpha_threshold:
                continue
            top_empty = (y == 0) or (sp[x, y - 1][3] < alpha_threshold)
            left_empty = (x == 0) or (sp[x - 1, y][3] < alpha_threshold)
            bot_empty = (y == h - 1) or (sp[x, y + 1][3] < alpha_threshold)
            right_empty = (x == w - 1) or (sp[x + 1, y][3] < alpha_threshold)
            if top_empty or left_empty:
                op[x, y] = hi
            elif bot_empty or right_empty:
                op[x, y] = lo
            else:
                op[x, y] = fg
    return apply_outline(out, ol)


def draw_emblem_frame(
    img: Image.Image,
    frame_ramp: MaterialRamp,
    bg_rgba: RGBA | RGB,
    *,
    shape: str = "square",
) -> Image.Image:
    """스킬·마일스톤·세트 효과용 베벨 프레임(`square`, `round`, `shield`, `hex`, `badge`)을 합성한다."""
    size = img.width
    bg = _norm_rgba(bg_rgba)
    outer = new_canvas(size)
    inner = new_canvas(size)

    if shape == "round":
        fill_circle(outer, size / 2 - 0.5, size / 2 - 0.5, size * 0.43, frame_ramp.base)
        fill_circle(inner, size / 2 - 0.5, size / 2 - 0.5, size * 0.34, bg)
    elif shape == "shield":
        outer_pts = ((5, 4), (size - 6, 4), (size - 5, 16), (size / 2 - 0.5, size - 4), (4, 16))
        inner_pts = ((7, 6), (size - 8, 6), (size - 7, 15), (size / 2 - 0.5, size - 7), (6, 15))
        fill_polygon(outer, outer_pts, frame_ramp.base)
        fill_polygon(inner, inner_pts, bg)
    elif shape == "hex":
        cx = size / 2 - 0.5
        cy = size / 2 - 0.5
        ro = size * 0.43
        ri = size * 0.34
        outer_pts = [
            (cx + ro * math.cos(math.radians(60 * i - 30)), cy + ro * math.sin(math.radians(60 * i - 30)))
            for i in range(6)
        ]
        inner_pts = [
            (cx + ri * math.cos(math.radians(60 * i - 30)), cy + ri * math.sin(math.radians(60 * i - 30)))
            for i in range(6)
        ]
        fill_polygon(outer, outer_pts, frame_ramp.base)
        fill_polygon(inner, inner_pts, bg)
    elif shape == "badge":
        outer_pts = ((size / 2 - 0.5, 3), (size - 4, size / 2 - 0.5), (size / 2 - 0.5, size - 4), (3, size / 2 - 0.5))
        inner_pts = ((size / 2 - 0.5, 6), (size - 7, size / 2 - 0.5), (size / 2 - 0.5, size - 7), (6, size / 2 - 0.5))
        fill_polygon(outer, outer_pts, frame_ramp.base)
        fill_polygon(inner, inner_pts, bg)
    else:  # square (약간의 모깎기 코너)
        fill_rect(outer, 3, 2, size - 4, size - 3, frame_ramp.base)
        fill_rect(outer, 2, 3, size - 3, size - 4, frame_ramp.base)
        fill_rect(inner, 5, 4, size - 6, size - 5, bg)
        fill_rect(inner, 4, 5, size - 5, size - 6, bg)

    # 프레임 링 방향성 베벨(좌상단 밝게, 우하단 어둡게)
    frame = apply_shading_pass(outer, frame_ramp, light_dir=(-1.0, -1.0), contrast=1.15)
    # 내부 리세스 배경 + 미세 상단 그림자
    in_px = inner.load()
    fr_px = frame.load()
    for y in range(size):
        for x in range(size):
            if in_px[x, y][3] > 0:
                shade = bg
                if y > 0 and in_px[x, y - 1][3] == 0:
                    shade = tint_rgba(bg, 0.72)
                fr_px[x, y] = shade

    frame = apply_outline(frame, frame_ramp.outline)
    return stamp_overlay(frame, img)


def shift_to_palette(img: Image.Image, old_ramp: MaterialRamp, new_ramp: MaterialRamp) -> Image.Image:
    """특정 5단계 램프 색상을 정확히 다른 램프로 치환한다(실루엣 재사용 시)."""
    mapping = {
        old_ramp.outline: new_ramp.outline,
        old_ramp.dark: new_ramp.dark,
        old_ramp.base: new_ramp.base,
        old_ramp.light: new_ramp.light,
        old_ramp.spec: new_ramp.spec,
    }
    out = img.copy().convert("RGBA")
    px = out.load()
    for y in range(out.height):
        for x in range(out.width):
            c = px[x, y]
            if c in mapping:
                px[x, y] = mapping[c]
    return out
