"""한국어 UI/HUD·메뉴·인벤토리·제작·보관함·미니맵 렌더러.

Spec: designs.md §3, §4
"""

from __future__ import annotations

import math
import re
from typing import Callable

from PIL import Image
from ursina import Button, Entity, InputField, Text, Texture, camera, color, destroy

from voxel_frontier.core.math_utils import deterministic_seed
from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    CHEST_SIZE,
    CHUNK_SIZE,
    GameMode,
    HOTBAR_SIZE,
    INVENTORY_SIZE,
    SEA_LEVEL,
    WORLD_HEIGHT,
    WorldMeta,
)
from voxel_frontier.data.catalog import (
    BIOMES,
    BLOCKS,
    ENEMIES,
    ITEMS,
    MAX_UPGRADE_LEVEL,
    MILESTONES,
    RECIPES,
    SKILLS,
    STRUCTURES,
    tr,
)
from voxel_frontier.game.entities import xp_to_next_level
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render.atlas import build_vignette_image
from voxel_frontier.render.ui_theme import (
    ACCENT_CRAFT,
    ACCENT_DANGER,
    ACCENT_INFO,
    ACCENT_SUCCESS,
    ACCENT_WARNING,
    BAR_TRACK,
    BG_BANNER_RAID,
    BG_DEAD_OVERLAY,
    BG_PANEL,
    BG_PANEL_DARK,
    BG_TOOLTIP,
    BORDER_GOLD,
    BORDER_PANEL,
    BOSS_BAR_P1,
    BOSS_BAR_P2,
    BTN_DEFAULT,
    BTN_DISABLED,
    HOTBAR_HOVER_RGBA,
    HP_BAR,
    HUNGER_BAR,
    HURT_FLASH_RGB,
    MINIMAP_ANCHOR_RGBA,
    MINIMAP_ARROW_RGBA,
    MINIMAP_BG_RGBA,
    MINIMAP_BOSS_RGBA,
    MINIMAP_CAMPFIRE_RGBA,
    MINIMAP_CHEST_RGBA,
    MINIMAP_ENEMY_RGBA,
    MINIMAP_GRAVESTONE_RGBA,
    MINIMAP_PEDESTAL_RGBA,
    MINIMAP_PLAYER_RGBA,
    MINIMAP_RUIN_LOOT_RGBA,
    MINIMAP_STATION_RGBA,
    MINIMAP_VEHICLE_RGBA,
    MINIMAP_WATER_RGBA,
    MINIMAP_WAYPOINT_RGBA,
    SKILL_CD_BG,
    SKILL_READY_BG,
    SLOT_BG,
    STAMINA_BAR,
    TEXT_DISABLED,
    TEXT_MUTED,
    TEXT_ON_GOLD,
    TEXT_PRIMARY,
    VIGNETTE_BOSS_RGB,
    VIGNETTE_CALM_RGB,
    VIGNETTE_LOW_HP_RGB,
    VIGNETTE_RAID_RGB,
    VIGNETTE_WATER_RGB,
    XP_BAR,
    hex_color,
    rgba_with_alpha,
)


_CRAFT_CATEGORIES: tuple[str, ...] = ("all", "basic", "station", "build", "smelt", "cook", "alchemy", "gear")
_SKILL_SLOTS: tuple[tuple[str, str], ...] = (("whirlwind", "R"), ("ground_slam", "V"), ("vital_surge", "C"))
_EQ_KEYS: tuple[str, ...] = ("weapon", "tool", "armor")
_WORLD_PER_PAGE = 5
_WAYPOINT_PER_PAGE = 6
_CRAFT_PER_PAGE = 6
_TOAST_MAX = 4
_TOAST_DEFAULT_DURATION = 2.6
_TOAST_BG_BASE_ALPHA = 0.66
_VOLUME_STEP = 0.25

# camera.ui 깊이 정렬 상수 (작은 z 값이 앞쪽에 렌더링됨, overlay=-99)
_Z_VIGNETTE = 0.025
_Z_SCREEN = 0.0
_Z_PLAY = 0.0
_Z_MODAL = -0.10
_Z_TOAST = -0.20
_Z_HURT_FLASH = -0.25

_VALID_MINIMAP_BLOCK_IDS: frozenset[int] = frozenset(int(b) for b in BLOCKS)
_CANON_INT_RE = re.compile(r"\A-?(?:0|[1-9][0-9]*)\Z")
_MAX_CANON_INT_LEN = 300


def _short_name(name: str, max_len: int = 5) -> str:
    clean = name.replace(" ", "")
    return clean[:max_len]


def _hex_to_rgba(hex_str: str) -> tuple[int, int, int, int]:
    """#RRGGBB 문자열을 순수 정수 RGBA 튜플로 변환한다."""
    raw = hex_str.strip().lstrip("#")
    if len(raw) != 6:
        return MINIMAP_BG_RGBA
    try:
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), 255)
    except ValueError:
        return MINIMAP_BG_RGBA


def _safe_finite_float(val: object, default: float = 0.0) -> float:
    """bool·문자열·bytes·비수치·비유한·초대형 정수 입력을 안전하게 기본값으로 치환한다."""
    if not isinstance(val, (int, float)) or isinstance(val, bool):
        return default
    try:
        fval = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    return fval if math.isfinite(fval) else default


def _extract_valid_pos(pos_obj: object) -> tuple[float, float, float] | None:
    """위치 객체의 x·y·z 좌표를 엄격한 유한 실수 3튜플로 추출하고 비정상 시 None을 반환한다."""
    if pos_obj is None:
        return None
    fx = _safe_finite_float(getattr(pos_obj, "x", None), float("nan"))
    fy = _safe_finite_float(getattr(pos_obj, "y", None), float("nan"))
    fz = _safe_finite_float(getattr(pos_obj, "z", None), float("nan"))
    if not (math.isfinite(fx) and math.isfinite(fy) and math.isfinite(fz)):
        return None
    return (fx, fy, fz)


def _safe_nonneg_finite(val: object, default: float = 0.0) -> float:
    """bool·bytes·비수치·비유한·음수 입력을 안전하게 기본값으로 치환한다."""
    fval = _safe_finite_float(val, -1.0)
    return fval if fval >= 0.0 else default


def _safe_int_value(val: object) -> int | None:
    """선택적 정수 필드를 bool/bytes/실수문자열/NaN/Inf 오류 없이 안전하게 변환한다."""
    if val is None or isinstance(val, (bool, bytes, bytearray)):
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val) if math.isfinite(val) else None
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return None


def _safe_getattr(obj: object, name: str, default: object = None) -> object:
    """속성·프로퍼티 접근 중 예외가 발생해도 안전하게 기본값을 반환한다."""
    if obj is None:
        return default
    try:
        return getattr(obj, name, default)
    except Exception:  # noqa: BLE001
        return default


def _safe_bool(val: object, default: bool = False) -> bool:
    """엄격한 bool 값만 수용하고 문자열·객체·수치의 진리값 오판을 차단한다."""
    return val if isinstance(val, bool) else default


def _safe_effective_max_hp(sim: object, player: object) -> float:
    """sim.effective_max_hp() 호출·반환 오염 시 예외 없이 양의 유한 최대 체력을 반환한다."""
    eff_max_fn = _safe_getattr(sim, "effective_max_hp", None)
    raw: object = None
    if callable(eff_max_fn):
        try:
            raw = eff_max_fn()
        except Exception:  # noqa: BLE001
            raw = _safe_getattr(player, "max_hp", 100.0)
    else:
        raw = _safe_getattr(player, "max_hp", 100.0)
    val = _safe_finite_float(raw, 100.0)
    return val if val > 0.0 else 100.0


def _parse_canonical_chunk_key(ck: object) -> tuple[int, int] | None:
    """'cx,cz' 정규 ASCII 정수 청크 키를 엄격히 파싱한다."""
    if not isinstance(ck, str):
        return None
    parts = ck.split(",")
    if len(parts) != 2:
        return None
    a, b = parts
    if (
        len(a) > _MAX_CANON_INT_LEN
        or len(b) > _MAX_CANON_INT_LEN
        or not _CANON_INT_RE.match(a)
        or not _CANON_INT_RE.match(b)
    ):
        return None
    try:
        kcx, kcz = int(a), int(b)
    except (ValueError, TypeError, OverflowError):
        return None
    if f"{kcx},{kcz}" != ck:
        return None
    return (kcx, kcz)


def _parse_minimap_pos(pos_str: object) -> tuple[int, int, int] | None:
    """'x,y,z' 정규 ASCII 정수 델타 키를 엄격히 파싱하며 비정상/비정규 키는 None을 반환한다."""
    if not isinstance(pos_str, str):
        return None
    coords = pos_str.split(",")
    if len(coords) != 3:
        return None
    xs, ys, zs = coords
    if (
        len(xs) > _MAX_CANON_INT_LEN
        or len(ys) > _MAX_CANON_INT_LEN
        or len(zs) > _MAX_CANON_INT_LEN
        or not _CANON_INT_RE.match(xs)
        or not _CANON_INT_RE.match(ys)
        or not _CANON_INT_RE.match(zs)
    ):
        return None
    try:
        wx, wy, wz = int(xs), int(ys), int(zs)
    except (ValueError, TypeError, OverflowError):
        return None
    if f"{wx},{wy},{wz}" != pos_str:
        return None
    return (wx, wy, wz)


def _validate_minimap_delta_entry(
    key_cx: int,
    key_cz: int,
    pos_str: object,
    bid: object,
    cx: int,
    cz: int,
) -> tuple[int, int, int, int] | None:
    """미니맵 델타 항목의 정규 좌표·월드 높이·청크 소유권·가시 범위·블록 ID를 검증한다."""
    if not (isinstance(bid, int) and not isinstance(bid, bool) and bid in _VALID_MINIMAP_BLOCK_IDS):
        return None
    parsed = _parse_minimap_pos(pos_str)
    if parsed is None:
        return None
    wx, wy, wz = parsed
    if not (1 <= wy < WORLD_HEIGHT):
        return None
    if wx // CHUNK_SIZE != key_cx or wz // CHUNK_SIZE != key_cz:
        return None
    if abs(wx - cx) > 51 or abs(wz - cz) > 51:
        return None
    return (wx, wy, wz, bid)


def _toast_alpha(remaining: float, total_dur: float) -> float:
    """토스트 남은 시간에 따른 연속 알파 페이드 비율을 계산한다."""
    if not (math.isfinite(remaining) and math.isfinite(total_dur)):
        return 0.0
    safe_dur = max(0.05, total_dur)
    fade_window = max(0.01, min(safe_dur * 0.4, 0.8))
    if remaining >= fade_window:
        return 1.0
    return max(0.0, min(1.0, remaining / fade_window))


def _apply_toast_alpha(node: Text, alpha: float) -> None:
    """토스트 텍스트와 배경 엔티티 알파를 기준 불투명도 대비 비누적으로 갱신한다."""
    clamped = max(0.0, min(1.0, _safe_nonneg_finite(alpha, 0.0)))
    node.color = rgba_with_alpha(BORDER_GOLD, clamped)
    bg_ent = getattr(node, "background_entity", None)
    if bg_ent is not None:
        bg_color = getattr(bg_ent, "color", None)
        if bg_color is not None:
            bg_ent.color = rgba_with_alpha(bg_color, _TOAST_BG_BASE_ALPHA * clamped)


def _set_bg_text(node: Text, text: str, padding: tuple[float, float] = (0.025, 0.010)) -> None:
    """배경이 붙은 동적 Text 의 문자열과 배경 쿼드 크기를 갱신한다."""
    bg_ent = getattr(node, "background_entity", None)
    if not text:
        if node.text != "":
            node.text = ""
        if bg_ent is not None and getattr(bg_ent, "enabled", True):
            bg_ent.enabled = False
        return
    if node.text == text:
        if bg_ent is not None and not getattr(bg_ent, "enabled", False):
            bg_ent.enabled = True
        return
    node.text = text
    if hasattr(node, "create_background"):
        node.create_background(padding=padding, radius=0.1, color=color.rgba(0.0, 0.0, 0.0, _TOAST_BG_BASE_ALPHA))


def _set_text_if_changed(node: Text | Button, text: str) -> None:
    """실제 문자열이 바뀔 때만 .text 를 대입해 Ursina TextNode 매 프레임 재빌드를 방지한다."""
    if getattr(node, "text", None) != text:
        node.text = text


def _set_color_if_changed(node: Entity, col) -> None:
    if getattr(node, "color", None) != col:
        node.color = col


def _set_text_color_if_changed(node: Button, col) -> None:
    if getattr(node, "text_color", None) != col:
        node.text_color = col


def _set_scale_x_if_changed(node: Entity, sx: float) -> None:
    prev = getattr(node, "scale_x", None)
    if not isinstance(prev, (int, float)) or abs(float(prev) - sx) > 1e-4:
        node.scale_x = sx


def _set_enabled_if_changed(node: Entity, enabled: bool) -> None:
    if bool(getattr(node, "enabled", not enabled)) != enabled:
        node.enabled = enabled


def _slot_visual(st) -> tuple[str, object]:
    """슬롯 아이템의 라벨·배경색을 미등록 item_id 에 대해서도 안전하게 반환한다."""
    idef = ITEMS.get(st.item_id) if st is not None else None
    if idef is None:
        return "", BG_PANEL_DARK
    return f"{_short_name(tr(idef.name_key), 3)}\n{st.quantity}", hex_color(idef.color_hex, 0.35)


def _make_panel(
    parent: Entity,
    scale: tuple[float, float],
    pos: tuple[float, float],
    bg=BG_PANEL,
    border=BORDER_PANEL,
    z_base: float | None = None,
    nested: bool = False,
) -> Entity:
    base_z = (0.006 if nested else 0.010) if z_base is None else float(z_base)
    Entity(
        parent=parent,
        model="quad",
        scale=(scale[0] + 0.006, scale[1] + 0.006),
        position=(pos[0], pos[1], base_z + 0.002),
        color=border,
    )
    return Entity(parent=parent, model="quad", scale=scale, position=(pos[0], pos[1], base_z), color=bg)


def _format_play_time(seconds: float) -> str:
    total = int(_safe_nonneg_finite(seconds, 0.0))
    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60
    if hours > 0:
        return tr("label.play_time_hour", h=hours, m=minutes)
    return tr("label.play_time_min", m=minutes, s=secs)


def _cardinal_dir(dx: float, dz: float) -> str:
    """월드 XZ 방향 벡터를 8방위 한글 라벨로 변환한다 (+Z가 미니맵 상단 북쪽)."""
    angle = math.degrees(math.atan2(dx, dz)) % 360.0
    sector = int((angle + 22.5) // 45.0) % 8
    if sector == 0:
        return tr("label.dir_n")
    if sector == 1:
        return tr("label.dir_ne")
    if sector == 2:
        return tr("label.dir_e")
    if sector == 3:
        return tr("label.dir_se")
    if sector == 4:
        return tr("label.dir_s")
    if sector == 5:
        return tr("label.dir_sw")
    if sector == 6:
        return tr("label.dir_w")
    return tr("label.dir_nw")


def _upgrade_delta_label(stat_delta_key: str, val: float) -> str:
    if stat_delta_key == "atk":
        return tr("label.stat_atk", val=int(round(val)))
    if stat_delta_key == "def":
        return tr("label.stat_def", val=int(round(val)))
    if stat_delta_key == "tool_power":
        return tr("label.stat_tool_power", val=val)
    return ""


def _clamp_vol(vol: object) -> float:
    return max(0.0, min(1.0, round(_safe_finite_float(vol, 1.0) * 100.0) / 100.0))


def _pil_to_texture(pil_img: object, *, filtering: str | None = "bilinear") -> Texture | None:
    """메모리 PIL 이미지를 스텁·실엔진 겸용으로 안전하게 Ursina Texture로 변환한다."""
    if pil_img is None:
        return None
    try:
        tex = Texture(pil_img)
    except Exception:  # noqa: BLE001
        return None
    if filtering is not None:
        try:
            tex.filtering = filtering
        except Exception:  # noqa: BLE001
            pass
    return tex


def _normalize_graphics_quality(level: object) -> str:
    """그래픽 품질 문자열을 'high' 또는 'medium'으로 정규화한다."""
    if isinstance(level, str) and level.strip().lower() == "medium":
        return "medium"
    return "high"


class HudController:
    def __init__(
        self,
        on_start_menu: Callable[[], None],
        on_quit: Callable[[], None],
        on_create_world: Callable[[str, int | None], None],
        on_load_world: Callable[[str], None],
        on_delete_world: Callable[[str], None],
        on_resume: Callable[[], None],
        on_save_now: Callable[[], None],
        on_to_title: Callable[[], None],
        on_respawn: Callable[[], None],
        on_craft: Callable[[str], None],
        on_select_hotbar: Callable[[int], None],
        on_inv_click: Callable[[str, int], None],
        on_chest_click: Callable[[int], None],
        on_waypoint_teleport: Callable[[str], None] | None = None,
        on_upgrade_gear: Callable[[str], None] | None = None,
        on_toggle_mute: Callable[[], bool] | None = None,
        on_unequip: Callable[[str], None] | None = None,
        on_deposit_all: Callable[[], None] | None = None,
        on_sfx_volume: Callable[[float], None] | None = None,
        on_bgm_volume: Callable[[float], None] | None = None,
        on_toggle_fullscreen: Callable[[], bool | None] | None = None,
        on_toggle_fps: Callable[[], bool | None] | None = None,
        on_use_skill: Callable[[str], None] | None = None,
        on_graphics_quality: Callable[[str], None] | None = None,
    ) -> None:
        self.on_start_menu = on_start_menu
        self.on_quit = on_quit
        self.on_create_world = on_create_world
        self.on_load_world = on_load_world
        self.on_delete_world = on_delete_world
        self.on_resume = on_resume
        self.on_save_now = on_save_now
        self.on_to_title = on_to_title
        self.on_respawn = on_respawn
        self.on_craft = on_craft
        self.on_select_hotbar = on_select_hotbar
        self.on_inv_click = on_inv_click
        self.on_chest_click = on_chest_click
        self.on_waypoint_teleport = on_waypoint_teleport
        self.on_upgrade_gear = on_upgrade_gear
        self.on_toggle_mute = on_toggle_mute
        self.on_unequip = on_unequip
        self.on_deposit_all = on_deposit_all
        self.on_sfx_volume = on_sfx_volume
        self.on_bgm_volume = on_bgm_volume
        self.on_toggle_fullscreen = on_toggle_fullscreen
        self.on_toggle_fps = on_toggle_fps
        self.on_use_skill = on_use_skill
        self.on_graphics_quality = on_graphics_quality

        self._is_muted = False
        self._sfx_volume = 1.0
        self._bgm_volume = 1.0
        self._fullscreen = False
        self._fps_enabled = False
        self._graphics_quality = "high"
        self._graphics_quality_btn: Button | None = None

        self.root = Entity(parent=camera.ui)
        self.screen_root = Entity(parent=self.root, position=(0, 0, _Z_SCREEN))
        self.play_root = Entity(parent=self.root, position=(0, 0, _Z_PLAY), enabled=False)
        self.toast_root = Entity(parent=self.root, position=(0, 0, _Z_TOAST))
        self.modal_root = Entity(parent=self.root, position=(0, 0, _Z_MODAL))

        # FIFO 토스트 큐: [메시지, 남은 시간, 전체 지속 시간]
        self._toast_queue: list[list[object]] = []
        self._toast_nodes: list[Text] = []

        self._confirm_delete_slot: str | None = None
        self._world_page = 0
        self._waypoint_page = 0
        self._craft_page = 0
        self._craft_category = "all"
        self._selected_info_id: str | None = None
        self._milestones_open = False
        self._victory_open = False
        self._keybinds_open = False
        self._last_sim: SimulationEngine | None = None

        self.cam_yaw = 45.0
        self._minimap_expanded = False
        self._minimap_timer = 0.0
        self._minimap_last_yaw: float | None = None
        self._minimap_col_cache: dict[tuple[int, int, int], tuple[BiomeId, int]] = {}
        self._minimap_img = Image.new("RGBA", (32, 32), MINIMAP_BG_RGBA)
        self._minimap_base_img: Image.Image | None = None
        self._minimap_cache_key: tuple[object, ...] | None = None
        self._minimap_tex = _pil_to_texture(self._minimap_img, filtering=None)

        self._vignette_tex = _pil_to_texture(
            build_vignette_image(128, rgb=(255, 255, 255)),
            filtering="bilinear",
        )
        self._vignette = Entity(
            parent=self.root,
            model="quad",
            texture=self._vignette_tex,
            scale=(1.88, 1.08),
            position=(0, 0, _Z_VIGNETTE),
            color=color.rgba32(*VIGNETTE_CALM_RGB, 0),
            enabled=False,
        )
        if hasattr(self._vignette, "setTransparency"):
            try:
                self._vignette.setTransparency(True)
            except Exception:  # noqa: BLE001
                pass
        if hasattr(self._vignette, "setDepthWrite"):
            try:
                self._vignette.setDepthWrite(False)
            except Exception:  # noqa: BLE001
                pass
        self._vignette_alpha = 0.0
        self._vignette_rgb: tuple[float, float, float] = (
            float(VIGNETTE_CALM_RGB[0]),
            float(VIGNETTE_CALM_RGB[1]),
            float(VIGNETTE_CALM_RGB[2]),
        )
        self._vignette_phase = 0.0

        self._hurt_flash = Entity(
            parent=self.root,
            model="quad",
            scale=(2.0, 1.2),
            position=(0, 0, _Z_HURT_FLASH),
            color=color.rgba32(*HURT_FLASH_RGB, 0),
            enabled=False,
        )
        self._hurt_flash_timer = 0.0

        self._build_playing_hud()

    def _clear_children(self, parent: Entity | None) -> None:
        if parent is None:
            return
        if parent is getattr(self, "modal_root", None):
            self._graphics_quality_btn = None
        children = getattr(parent, "children", None)
        if children is None:
            return
        for child in list(children):
            destroy(child)

    def _reset_modal_flags(self) -> None:
        self._milestones_open = False
        self._victory_open = False
        self._keybinds_open = False

    def _rebuild_toasts(self) -> None:
        toast_root = getattr(self, "toast_root", None)
        if toast_root is None:
            self._toast_nodes = []
            return
        self._clear_children(toast_root)
        self._toast_nodes = []
        toast_q = getattr(self, "_toast_queue", None)
        if not isinstance(toast_q, list):
            return
        for idx, entry in enumerate(toast_q):
            if not isinstance(entry, (list, tuple)) or len(entry) < 3:
                continue
            text = str(entry[0])
            remaining = _safe_nonneg_finite(entry[1], 0.0)
            total_dur = max(0.05, _safe_nonneg_finite(entry[2], _TOAST_DEFAULT_DURATION))
            alpha = _toast_alpha(remaining, total_dur)
            node = Text(
                parent=toast_root,
                text=text,
                position=(0, 0.30 - idx * 0.042),
                origin=(0, 0),
                scale=0.90,
                color=rgba_with_alpha(BORDER_GOLD, alpha),
                background=True,
            )
            if hasattr(node, "create_background"):
                node.create_background(padding=(0.03, 0.012), radius=0.1, color=color.rgba(0.0, 0.0, 0.0, _TOAST_BG_BASE_ALPHA))
            _apply_toast_alpha(node, alpha)
            self._toast_nodes.append(node)

    def show_toast(self, text: str, duration: float = _TOAST_DEFAULT_DURATION) -> None:
        """FIFO 최대 4건 큐에 토스트를 적재한다."""
        if isinstance(duration, bool):
            dur = _TOAST_DEFAULT_DURATION
        else:
            try:
                dur_f = float(duration)
            except (TypeError, ValueError, OverflowError):
                dur_f = float("nan")
            dur = _TOAST_DEFAULT_DURATION if not math.isfinite(dur_f) else max(0.1, dur_f)
        self._toast_queue.append([str(text), dur, dur])
        while len(self._toast_queue) > _TOAST_MAX:
            self._toast_queue.pop(0)
        self._rebuild_toasts()

    def _reset_vignette(self) -> None:
        self._vignette_alpha = 0.0
        self._vignette_phase = 0.0
        self._vignette_rgb = (
            float(VIGNETTE_CALM_RGB[0]),
            float(VIGNETTE_CALM_RGB[1]),
            float(VIGNETTE_CALM_RGB[2]),
        )
        vignette = getattr(self, "_vignette", None)
        if vignette is not None:
            vignette.color = color.rgba32(*VIGNETTE_CALM_RGB, 0)
            vignette.enabled = False

    def _update_vignette(self, sim: SimulationEngine, dt_f: float, active_boss: object | None) -> None:
        vignette = _safe_getattr(self, "_vignette", None)
        if vignette is None:
            return
        if _safe_getattr(self, "_vignette_tex", None) is None or _safe_getattr(vignette, "texture", None) is None:
            self._vignette_alpha = 0.0
            vignette.color = color.rgba32(*VIGNETTE_CALM_RGB, 0)
            vignette.enabled = False
            return
        dt_v = min(_safe_nonneg_finite(dt_f, 0.0), 0.5)
        phase = (_safe_nonneg_finite(_safe_getattr(self, "_vignette_phase", 0.0), 0.0) + dt_v) % (2.0 * math.tau)
        self._vignette_phase = phase

        p = _safe_getattr(sim, "player", None)
        raw_hp = _safe_finite_float(_safe_getattr(p, "hp", None), float("nan"))
        safe_max_hp = _safe_effective_max_hp(sim, p)
        hp_ratio = max(0.0, min(1.0, raw_hp / safe_max_hp)) if math.isfinite(raw_hp) else 1.0

        in_water = _safe_bool(_safe_getattr(p, "in_water", False))
        submersion = max(0.0, min(1.0, _safe_finite_float(_safe_getattr(p, "swim_submersion", 0.0), 0.0)))
        clock = _safe_getattr(sim, "clock", None)
        raid_active = _safe_bool(_safe_getattr(clock, "raid_active", False))
        has_boss = active_boss is not None

        if hp_ratio < 0.30:
            low_sev = max(0.0, min(1.0, (0.30 - hp_ratio) / 0.30))
            pulse = 0.5 + 0.5 * math.sin(phase * 5.2)
            target_alpha = 0.24 + 0.20 * low_sev + 0.10 * pulse
            if has_boss or raid_active:
                target_alpha = min(0.58, target_alpha + 0.04)
            target_rgb = VIGNETTE_LOW_HP_RGB
        elif in_water or submersion > 0.02:
            sub_factor = max(submersion, 0.35 if in_water else 0.0)
            shimmer = 0.03 * math.sin(phase * 2.4)
            target_alpha = max(0.14, min(0.50, 0.18 + 0.28 * sub_factor + shimmer))
            target_rgb = VIGNETTE_WATER_RGB
        elif has_boss:
            raw_phase = _safe_int_value(_safe_getattr(active_boss, "boss_phase", 1))
            boss_phase = max(1, raw_phase) if raw_phase is not None else 1
            target_alpha = 0.26 if boss_phase >= 2 else 0.22
            target_rgb = VIGNETTE_BOSS_RGB
        elif raid_active:
            target_alpha = 0.20
            target_rgb = VIGNETTE_RAID_RGB
        else:
            target_alpha = 0.0
            target_rgb = VIGNETTE_CALM_RGB

        blend = 1.0 - math.exp(-10.0 * dt_v) if dt_v > 0.0 else 0.0
        prev_alpha = min(1.0, _safe_nonneg_finite(_safe_getattr(self, "_vignette_alpha", 0.0), 0.0))
        prev_rgb = _safe_getattr(self, "_vignette_rgb", None)
        valid_prev_rgb: tuple[float, float, float] | None = None
        if isinstance(prev_rgb, (tuple, list)) and len(prev_rgb) == 3:
            c0 = _safe_finite_float(prev_rgb[0], float("nan"))
            c1 = _safe_finite_float(prev_rgb[1], float("nan"))
            c2 = _safe_finite_float(prev_rgb[2], float("nan"))
            if math.isfinite(c0) and math.isfinite(c1) and math.isfinite(c2):
                valid_prev_rgb = (
                    max(0.0, min(255.0, c0)),
                    max(0.0, min(255.0, c1)),
                    max(0.0, min(255.0, c2)),
                )
        if valid_prev_rgb is None or (prev_alpha < 0.005 and target_alpha > 0.0):
            cur_rgb = (float(target_rgb[0]), float(target_rgb[1]), float(target_rgb[2]))
        else:
            cur_rgb = (
                max(0.0, min(255.0, valid_prev_rgb[0] + (float(target_rgb[0]) - valid_prev_rgb[0]) * blend)),
                max(0.0, min(255.0, valid_prev_rgb[1] + (float(target_rgb[1]) - valid_prev_rgb[1]) * blend)),
                max(0.0, min(255.0, valid_prev_rgb[2] + (float(target_rgb[2]) - valid_prev_rgb[2]) * blend)),
            )

        cur_alpha = prev_alpha + (target_alpha - prev_alpha) * blend
        if cur_alpha < 0.004 and target_alpha <= 0.0:
            cur_alpha = 0.0
        cur_alpha = max(0.0, min(1.0, cur_alpha))
        self._vignette_alpha = cur_alpha
        self._vignette_rgb = cur_rgb

        alpha_32 = int(max(0, min(255, round(cur_alpha * 255.0))))
        r_i = int(max(0, min(255, round(cur_rgb[0]))))
        g_i = int(max(0, min(255, round(cur_rgb[1]))))
        b_i = int(max(0, min(255, round(cur_rgb[2]))))
        _set_color_if_changed(vignette, color.rgba32(r_i, g_i, b_i, alpha_32))
        _set_enabled_if_changed(vignette, alpha_32 > 0)

    def reset_screen_fx(self) -> None:
        """부활·월드 전환 시 피격 플래시와 화면 가장자리 비네트를 즉시 초기화한다."""
        self._hurt_flash_timer = 0.0
        hurt_flash = getattr(self, "_hurt_flash", None)
        if hurt_flash is not None:
            hurt_flash.color = color.rgba32(*HURT_FLASH_RGB, 0)
            hurt_flash.enabled = False
        self._reset_vignette()

    def clear_transient_state(self) -> None:
        """타이틀 복귀 등 화면 전환 시 일시적 UI 상태와 모달·토스트를 초기화한다."""
        self._confirm_delete_slot = None
        self._reset_modal_flags()
        self._selected_info_id = None
        self._world_page = 0
        self._waypoint_page = 0
        self._craft_page = 0
        self._craft_category = "all"
        self._graphics_quality_btn = None
        toast_q = getattr(self, "_toast_queue", None)
        if isinstance(toast_q, list):
            toast_q.clear()
        self._toast_nodes = []
        toast_root = getattr(self, "toast_root", None)
        if toast_root is not None:
            self._clear_children(toast_root)
        modal_root = getattr(self, "modal_root", None)
        if modal_root is not None:
            self._clear_children(modal_root)
        self.reset_screen_fx()
        self._minimap_timer = 0.0
        self._minimap_last_yaw = None
        self._minimap_cache_key = None
        self._minimap_base_img = None
        col_cache = getattr(self, "_minimap_col_cache", None)
        if isinstance(col_cache, dict):
            col_cache.clear()
        self._last_sim = None

    def flash_hurt(self) -> None:
        self._hurt_flash_timer = 0.25
        hurt_flash = getattr(self, "_hurt_flash", None)
        if hurt_flash is not None:
            hurt_flash.enabled = True

    def _sync_minimap_labels(self) -> None:
        if self._minimap_expanded:
            self._minimap_north_txt.position = (0.68, 0.295, -0.015)
            self._minimap_biome_hint_txt.position = (0.68, -0.012, 0.0)
        else:
            self._minimap_north_txt.position = (0.76, 0.305, -0.015)
            self._minimap_biome_hint_txt.position = (0.76, 0.138, 0.0)

    def toggle_minimap_size(self) -> None:
        self._minimap_expanded = not self._minimap_expanded
        if self._minimap_expanded:
            self._minimap_ent.scale = (0.30, 0.30)
            self._minimap_ent.position = (0.68, 0.16, 0.0)
        else:
            self._minimap_ent.scale = (0.16, 0.16)
            self._minimap_ent.position = (0.76, 0.24, 0.0)
        self._sync_minimap_labels()

    def _build_playing_hud(self) -> None:
        # 좌상단 상태 카드 (라벨과 게이지가 겹치지 않도록 배치)
        _make_panel(self.play_root, (0.38, 0.24), (-0.66, 0.36))
        self._lv_txt = Text(parent=self.play_root, text=tr("label.level", lv=1), position=(-0.835, 0.455), scale=0.90, color=BORDER_GOLD)
        self._atk_txt = Text(parent=self.play_root, text="", position=(-0.72, 0.455), scale=0.72, color=TEXT_MUTED)

        def make_bar(y: float, bar_col) -> tuple[Entity, Text]:
            Entity(parent=self.play_root, model="quad", scale=(0.20, 0.020), position=(-0.59, y, 0.005), color=BAR_TRACK)
            fill = Entity(parent=self.play_root, model="quad", scale=(0.20, 0.020), position=(-0.69, y, 0.002), origin=(-0.5, 0), color=bar_col)
            txt = Text(parent=self.play_root, text="", position=(-0.835, y + 0.010), scale=0.60, color=TEXT_PRIMARY)
            return fill, txt

        self._hp_fill, self._hp_txt = make_bar(0.405, HP_BAR)
        self._st_fill, self._st_txt = make_bar(0.365, STAMINA_BAR)
        self._hg_fill, self._hg_txt = make_bar(0.325, HUNGER_BAR)
        self._xp_fill, self._xp_txt = make_bar(0.285, XP_BAR)

        # 좌상단 보스/마일스톤 추적 & 가호 요약 배지
        _make_panel(self.play_root, (0.38, 0.082), (-0.66, 0.185), bg=BG_PANEL_DARK)
        self._tracker_txt = Text(parent=self.play_root, text="", position=(-0.835, 0.208), scale=0.68, color=BORDER_GOLD)
        self._aura_txt = Text(parent=self.play_root, text="", position=(-0.835, 0.168), scale=0.58, color=ACCENT_INFO)

        # 분리된 공격/이속 버프 배지
        self._buff_atk_txt = Text(parent=self.play_root, text="", position=(-0.835, 0.122), scale=0.62, color=ACCENT_WARNING, background=True)
        self._buff_atk_txt.enabled = False
        self._buff_spd_txt = Text(parent=self.play_root, text="", position=(-0.835, 0.088), scale=0.62, color=STAMINA_BAR, background=True)
        self._buff_spd_txt.enabled = False

        # 상단 중앙 보스 HP 바
        self._boss_root = Entity(parent=self.play_root, enabled=False)
        _make_panel(self._boss_root, (0.58, 0.072), (0, 0.435), bg=BG_PANEL_DARK, border=ACCENT_DANGER)
        self._boss_name_txt = Text(parent=self._boss_root, text="", position=(0, 0.452), origin=(0, 0), scale=0.82, color=BORDER_GOLD)
        Entity(parent=self._boss_root, model="quad", scale=(0.52, 0.022), position=(0, 0.418, 0.005), color=BAR_TRACK)
        self._boss_hp_fill = Entity(parent=self._boss_root, model="quad", scale=(0.52, 0.022), position=(-0.26, 0.418, 0.002), origin=(-0.5, 0), color=BOSS_BAR_P1)

        # 상단 중앙 야간 습격 지속 배너
        self._raid_root = Entity(parent=self.play_root, enabled=False)
        _make_panel(self._raid_root, (0.54, 0.042), (0, 0.365), bg=BG_BANNER_RAID, border=ACCENT_DANGER)
        self._raid_txt = Text(parent=self._raid_root, text="", position=(0, 0.365), origin=(0, 0), scale=0.72, color=TEXT_PRIMARY)

        # 중앙 하단 채굴 게이지, 상태 배지, [F] 상호작용 프롬프트
        self._mine_root = Entity(parent=self.play_root, enabled=False)
        Entity(parent=self._mine_root, model="quad", scale=(0.24, 0.018), position=(0, -0.140, 0.006), color=BAR_TRACK)
        self._mine_fill = Entity(parent=self._mine_root, model="quad", scale=(0.24, 0.014), position=(-0.12, -0.140, 0.002), origin=(-0.5, 0), color=BORDER_GOLD)

        self._status_badge = Text(parent=self.play_root, text="", position=(0, -0.180), origin=(0, 0), scale=0.80, color=BORDER_GOLD, background=True)
        self._status_badge.enabled = False

        self._interact_txt = Text(parent=self.play_root, text="", position=(0, -0.220), origin=(0, 0), scale=0.78, color=ACCENT_INFO, background=True)
        self._interact_txt.enabled = False

        # 우상단 정보 카드 + 미니맵 + 나침반/수정지대 방향 힌트
        _make_panel(self.play_root, (0.32, 0.12), (0.69, 0.405))
        self._day_txt = Text(parent=self.play_root, text="", position=(0.55, 0.44), scale=0.88, color=TEXT_PRIMARY)
        self._biome_txt = Text(parent=self.play_root, text="", position=(0.55, 0.40), scale=0.80, color=BORDER_GOLD)
        self._coord_txt = Text(parent=self.play_root, text="", position=(0.55, 0.365), scale=0.74, color=TEXT_MUTED)

        self._minimap_ent = Entity(
            parent=self.play_root,
            model="quad",
            texture=self._minimap_tex,
            scale=(0.16, 0.16),
            position=(0.76, 0.24, 0.0),
        )
        # Ursina Text.create_background 는 로컬 z=+0.01 이므로 -0.015 에 배치해 미니맵(0.0)과 겹치지 않게 함
        self._minimap_north_txt = Text(
            parent=self.play_root,
            text=tr("label.compass_n"),
            position=(0.76, 0.305, -0.015),
            origin=(0, 0),
            scale=0.66,
            color=BORDER_GOLD,
            background=True,
        )
        self._minimap_biome_hint_txt = Text(
            parent=self.play_root,
            text="",
            position=(0.76, 0.138, 0.0),
            origin=(0, 0),
            scale=0.60,
            color=ACCENT_INFO,
            background=True,
        )
        self._minimap_biome_hint_txt.enabled = False

        # 클릭 가능한 액티브 스킬 3슬롯 (R/V/C)
        self._skill_btns: list[tuple[str, str, Button]] = []
        for i, (sid, key_lbl) in enumerate(_SKILL_SLOTS):
            x = -0.185 + i * 0.185
            sdef = SKILLS[sid]
            cost_str = tr("label.skill_cost", cost=int(sdef.stamina_cost))
            btn = Button(
                parent=self.play_root,
                text=f"[{key_lbl}] {_short_name(tr(sdef.name_key), 5)} · {cost_str}",
                scale=(0.176, 0.044),
                position=(x, -0.268, 0.0),
                color=SKILL_READY_BG,
                text_color=TEXT_PRIMARY,
                text_size=0.52,
                on_click=lambda s=sid, k=key_lbl: self._trigger_skill_click(s, k),
            )
            self._skill_btns.append((sid, key_lbl, btn))

        # 하단 건축 모드 배지 & 선택 핫바 전체 이름 & 조작 힌트
        Entity(parent=self.play_root, model="quad", scale=(0.40, 0.028), position=(0, -0.312, 0.008), color=BG_PANEL)
        self._build_badge = Text(parent=self.play_root, text="", position=(0, -0.312), origin=(0, 0), scale=0.68, color=TEXT_MUTED)

        self._active_item_txt = Text(parent=self.play_root, text="", position=(0, -0.340), origin=(0, 0), scale=0.72, color=BORDER_GOLD, background=True)
        self._active_item_txt.enabled = False

        Entity(parent=self.play_root, model="quad", scale=(1.64, 0.028), position=(0, -0.474, 0.008), color=BG_PANEL)
        Text(
            parent=self.play_root,
            text=tr("label.controls_hint"),
            position=(0, -0.474),
            origin=(0, 0),
            scale=0.50,
            color=TEXT_PRIMARY,
        )

        # 핫바 9슬롯
        self._hotbar_bgs: list[Entity] = []
        self._hotbar_swatches: list[Entity] = []
        self._hotbar_texts: list[Text] = []
        for i in range(HOTBAR_SIZE):
            x = -0.36 + i * 0.09
            border = Entity(parent=self.play_root, model="quad", scale=(0.084, 0.084), position=(x, -0.404, 0.01), color=BORDER_PANEL)
            Entity(parent=self.play_root, model="quad", scale=(0.076, 0.076), position=(x, -0.404, 0.005), color=BG_PANEL_DARK)
            swatch = Entity(parent=self.play_root, model="quad", scale=(0.030, 0.030), position=(x, -0.391, 0.002), color=color.clear)
            txt = Text(parent=self.play_root, text=str(i + 1), position=(x, -0.424, -0.001), origin=(0, 0), scale=0.52, color=TEXT_PRIMARY)
            btn = Button(
                parent=self.play_root,
                scale=(0.080, 0.080),
                position=(x, -0.404, 0.0),
                color=color.clear,
                on_click=lambda idx=i: self.on_select_hotbar(idx),
            )
            btn.highlight_color = HOTBAR_HOVER_RGBA
            self._hotbar_bgs.append(border)
            self._hotbar_swatches.append(swatch)
            self._hotbar_texts.append(txt)

    def _trigger_skill_click(self, skill_id: str, key_lbl: str) -> None:
        if self.on_use_skill is not None:
            self.on_use_skill(skill_id)
        else:
            self.show_toast(tr("toast.skill_key_hint", hotkey=key_lbl), duration=1.5)

    def open_inventory(self, initial_category: str | None = None, sim: SimulationEngine | None = None) -> None:
        """지정한 제작 카테고리 탭으로 인벤토리/제작 패널을 연다."""
        self._craft_category = initial_category if initial_category in _CRAFT_CATEGORIES else "all"
        self._craft_page = 0
        target_sim = sim if sim is not None else self._last_sim
        if target_sim is not None:
            self.show_inventory(target_sim)

    def toggle_milestones(self, sim: SimulationEngine | None = None) -> None:
        """개척 마일스톤 및 3대 보스/증표 가호 요약 모달을 토글한다."""
        if self._milestones_open:
            self._milestones_open = False
            self._clear_children(self.modal_root)
            return
        self._reset_modal_flags()
        self._milestones_open = True
        self._clear_children(self.modal_root)
        target_sim = sim if sim is not None else self._last_sim
        if target_sim is not None:
            self._last_sim = target_sim

        _make_panel(self.modal_root, (1.10, 0.78), (0, 0.02))
        Text(parent=self.modal_root, text=tr("label.milestones_title"), position=(-0.51, 0.365), scale=1.08, color=BORDER_GOLD)
        Button(
            parent=self.modal_root,
            text="X",
            scale=(0.055, 0.048),
            position=(0.50, 0.365),
            color=ACCENT_DANGER,
            text_color=TEXT_PRIMARY,
            on_click=self.toggle_milestones,
        )

        if target_sim is None:
            for idx, mdef in enumerate(MILESTONES):
                y = 0.25 - idx * 0.055
                Text(
                    parent=self.modal_root,
                    text=tr("label.ms_row_todo", title=tr(mdef.title_key), hint=tr(mdef.hint_key), xp=mdef.xp_reward),
                    position=(-0.50, y),
                    scale=0.64,
                    color=TEXT_PRIMARY,
                )
            return

        bosses = target_sim.boss_progress()
        defeated_cnt = sum(1 for b in bosses if b.defeated)
        pedestal_cnt = sum(1 for b in bosses if b.pedestal_placed)
        Text(
            parent=self.modal_root,
            text=tr(
                "label.milestones_boss_header",
                defeated=defeated_cnt,
                pedestals=pedestal_cnt,
                boss_total=len(bosses),
            ),
            position=(-0.50, 0.310),
            scale=0.76,
            color=ACCENT_INFO,
        )
        for bi, bstat in enumerate(bosses):
            bdef = ENEMIES.get(bstat.boss_id)
            boss_name = tr(bdef.name_key) if bdef is not None else bstat.boss_id
            biome_id = bdef.biome if bdef is not None else None
            biome_name = tr(BIOMES[biome_id].name_key) if biome_id in BIOMES else ""
            state_txt = tr("label.boss_done") if bstat.defeated else tr("label.boss_pending")
            if bstat.pedestal_placed:
                state_txt += tr("label.boss_pedestal_done")
            Text(
                parent=self.modal_root,
                text=tr("label.boss_row_status", boss=boss_name, biome=biome_name, state=state_txt),
                position=(-0.50, 0.265 - bi * 0.042),
                scale=0.66,
                color=ACCENT_SUCCESS if bstat.defeated else TEXT_MUTED,
            )

        buffs = target_sim.trophy_buff_summary()
        aura_txt = (
            tr("label.tracker_champion")
            if buffs.get("champion", 0.0) > 0.0
            else tr(
                "label.tracker_aura",
                hp=int(buffs.get("max_hp_bonus", 0.0)),
                df=int(buffs.get("defense_bonus", 0.0)),
                atk=int(buffs.get("attack_bonus", 0.0)),
            )
        )
        Text(parent=self.modal_root, text=aura_txt, position=(-0.50, 0.132), scale=0.68, color=BORDER_GOLD)

        for mi, ms in enumerate(target_sim.milestone_progress()):
            y = 0.075 - mi * 0.052
            if ms.completed:
                row = tr("label.ms_row_done", title=ms.title, xp=ms.xp_reward)
                col = ACCENT_SUCCESS
            else:
                row = tr("label.ms_row_todo", title=ms.title, hint=ms.hint, xp=ms.xp_reward)
                col = TEXT_PRIMARY
            if ms.bonus_item and ms.bonus_item in ITEMS and ms.bonus_qty > 0:
                row += tr("label.ms_reward_item", item=tr(ITEMS[ms.bonus_item].name_key), qty=ms.bonus_qty)
            Text(parent=self.modal_root, text=row, position=(-0.50, y), scale=0.62, color=col)

    def show_victory_modal(self, sim: SimulationEngine | None = None) -> None:
        """3대 보스 모두 토벌 시 축하 및 자유 탐험 계속 오버레이를 표시한다."""
        self._reset_modal_flags()
        self._victory_open = True
        self._clear_children(self.modal_root)
        target_sim = sim if sim is not None else self._last_sim
        if target_sim is not None:
            self._last_sim = target_sim

        _make_panel(self.modal_root, (0.78, 0.44), (0, 0.02), bg=BG_PANEL_DARK, border=BORDER_GOLD)
        Text(parent=self.modal_root, text=tr("label.victory_title"), position=(0, 0.165), origin=(0, 0), scale=1.08, color=BORDER_GOLD)
        Text(parent=self.modal_root, text=tr("label.victory_desc"), position=(0, 0.085), origin=(0, 0), scale=0.72, color=TEXT_PRIMARY)

        if target_sim is not None:
            boss_list = target_sim.boss_progress()
            ms_list = target_sim.milestone_progress()
            boss_done = sum(1 for b in boss_list if b.defeated)
            ms_done = sum(1 for m in ms_list if m.completed)
            Text(
                parent=self.modal_root,
                text=tr(
                    "label.victory_stats",
                    day=target_sim.clock.day_number,
                    lv=target_sim.player.level,
                    bosses=boss_done,
                    boss_total=len(boss_list),
                    ms=ms_done,
                    ms_total=len(ms_list),
                ),
                position=(0, 0.015),
                origin=(0, 0),
                scale=0.76,
                color=ACCENT_INFO,
            )
            buffs = target_sim.trophy_buff_summary()
            if buffs.get("champion", 0.0) > 0.0:
                Text(parent=self.modal_root, text=tr("label.tracker_champion"), position=(0, -0.042), origin=(0, 0), scale=0.72, color=ACCENT_SUCCESS)

        def _continue() -> None:
            self._victory_open = False
            self._clear_children(self.modal_root)
            self.on_resume()

        Button(
            parent=self.modal_root,
            text=tr("btn.continue_explore"),
            scale=(0.30, 0.068),
            position=(0, -0.125),
            color=ACCENT_CRAFT,
            text_color=TEXT_PRIMARY,
            on_click=_continue,
        )

    def show_title(self) -> None:
        self._confirm_delete_slot = None
        self._reset_modal_flags()
        self._reset_vignette()
        play_root = getattr(self, "play_root", None)
        if play_root is not None:
            play_root.enabled = False
        self._clear_children(getattr(self, "modal_root", None))
        screen_root = getattr(self, "screen_root", None)
        self._clear_children(screen_root)
        if screen_root is None:
            return

        _make_panel(screen_root, (0.64, 0.50), (0, 0.02))
        Text(parent=screen_root, text=tr("game.title"), position=(0, 0.16), origin=(0, 0), scale=2.2, color=BORDER_GOLD)
        Text(parent=screen_root, text=tr("game.subtitle"), position=(0, 0.07), origin=(0, 0), scale=0.95, color=TEXT_MUTED)
        Button(parent=screen_root, text=tr("btn.start"), scale=(0.30, 0.075), position=(0, -0.05), color=ACCENT_CRAFT, text_color=TEXT_PRIMARY, on_click=getattr(self, "on_start_menu", None))
        Button(parent=screen_root, text=tr("btn.quit"), scale=(0.30, 0.07), position=(0, -0.145), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=getattr(self, "on_quit", None))

    def show_world_select(self, slots: list[WorldMeta]) -> None:
        self._reset_modal_flags()
        self.play_root.enabled = False
        self._clear_children(self.modal_root)
        self._clear_children(self.screen_root)

        _make_panel(self.screen_root, (1.22, 0.74), (0, 0.0))
        Text(parent=self.screen_root, text=tr("label.saved_worlds"), position=(-0.56, 0.32), scale=1.15, color=BORDER_GOLD)

        total_pages = max(1, (len(slots) + _WORLD_PER_PAGE - 1) // _WORLD_PER_PAGE)
        self._world_page = max(0, min(self._world_page, total_pages - 1))
        start = self._world_page * _WORLD_PER_PAGE
        page_slots = slots[start : start + _WORLD_PER_PAGE]

        if not slots:
            Text(parent=self.screen_root, text=tr("label.no_worlds"), position=(-0.56, 0.18), scale=0.84, color=TEXT_MUTED)

        for i, meta in enumerate(page_slots):
            y = 0.215 - i * 0.098
            _make_panel(self.screen_root, (0.68, 0.082), (-0.23, y), bg=BG_PANEL_DARK, nested=True)
            updated_short = (meta.updated_at or "")[:10]
            play_txt = _format_play_time(meta.play_seconds)
            opt_lv = _safe_int_value(getattr(meta, "level", None))
            if opt_lv is not None and opt_lv < 0:
                opt_lv = None
            raw_bosses = getattr(meta, "defeated_bosses", None)
            if isinstance(raw_bosses, (list, tuple, set, frozenset)):
                boss_cnt: int | None = len(raw_bosses)
            else:
                boss_cnt = _safe_int_value(raw_bosses)
            if boss_cnt is not None:
                boss_cnt = max(0, boss_cnt)
            extra_txt = ""
            if opt_lv is not None and boss_cnt is not None:
                extra_txt = tr("label.world_row_extra", lv=opt_lv, bosses=boss_cnt)
            elif opt_lv is not None:
                extra_txt = tr("label.world_row_lv", lv=opt_lv)
            elif boss_cnt is not None:
                extra_txt = tr("label.world_row_boss", bosses=boss_cnt)
            row_txt = tr(
                "label.world_row_meta",
                name=meta.world_name,
                day=meta.day_number,
                extra=extra_txt,
                updated=updated_short,
                play_time=play_txt,
                seed=meta.seed,
            )

            Text(
                parent=self.screen_root,
                text=row_txt,
                position=(-0.555, y),
                origin=(-0.5, 0),
                scale=0.52,
                color=TEXT_PRIMARY,
            )

            def _load(sid=meta.slot_id) -> None:
                self._confirm_delete_slot = None
                self.on_load_world(sid)

            Button(
                parent=self.screen_root,
                text=tr("btn.load"),
                scale=(0.095, 0.048),
                position=(-0.055, y),
                color=ACCENT_CRAFT,
                text_color=TEXT_PRIMARY,
                text_size=0.66,
                on_click=_load,
            )
            confirming = self._confirm_delete_slot == meta.slot_id
            Button(
                parent=self.screen_root,
                text=tr("btn.delete_confirm") if confirming else tr("btn.delete"),
                scale=(0.105, 0.048),
                position=(0.050, y),
                color=ACCENT_DANGER if confirming else BTN_DEFAULT,
                text_color=TEXT_PRIMARY,
                text_size=0.64,
                on_click=lambda sid=meta.slot_id, slots_ref=slots: self._handle_delete_click(sid, slots_ref),
            )

        # 저장 월드 목록 페이지네이션 (5개 초과 시 활성)
        def _turn_world(delta: int, slots_ref=slots) -> None:
            self._confirm_delete_slot = None
            self._world_page = (self._world_page + delta) % total_pages
            self.show_world_select(slots_ref)

        if total_pages > 1:
            Button(
                parent=self.screen_root,
                text=tr("btn.prev"),
                scale=(0.095, 0.046),
                position=(-0.29, -0.295),
                color=BTN_DEFAULT,
                text_color=TEXT_PRIMARY,
                on_click=lambda: _turn_world(-1),
            )
            Text(
                parent=self.screen_root,
                text=tr("label.page_indicator", page=self._world_page + 1, total=total_pages),
                position=(-0.18, -0.295),
                origin=(0, 0),
                scale=0.78,
                color=TEXT_PRIMARY,
            )
            Button(
                parent=self.screen_root,
                text=tr("btn.next"),
                scale=(0.095, 0.046),
                position=(-0.07, -0.295),
                color=BTN_DEFAULT,
                text_color=TEXT_PRIMARY,
                on_click=lambda: _turn_world(1),
            )

        # 신규 월드 생성 폼 (기본 이름도 i18n 단일 원천 사용)
        default_name = tr("world.default_name")
        _make_panel(self.screen_root, (0.42, 0.50), (0.36, 0.03), bg=BG_PANEL_DARK, nested=True)
        Text(parent=self.screen_root, text=tr("btn.create_world"), position=(0.36, 0.23), origin=(0, 0), scale=1.04, color=TEXT_PRIMARY)
        Text(parent=self.screen_root, text=tr("label.world_name"), position=(0.18, 0.14), scale=0.80, color=TEXT_MUTED)
        name_field = InputField(parent=self.screen_root, default_value=default_name, scale=(0.35, 0.055), position=(0.36, 0.085))
        Text(parent=self.screen_root, text=tr("label.world_seed"), position=(0.18, 0.01), scale=0.80, color=TEXT_MUTED)
        seed_field = InputField(parent=self.screen_root, default_value="", scale=(0.35, 0.055), position=(0.36, -0.045))

        def _submit() -> None:
            raw_seed = seed_field.text.strip()
            seed_val: int | None = None
            if raw_seed:
                try:
                    seed_val = int(raw_seed)
                except ValueError:
                    seed_val = deterministic_seed(raw_seed)
            self._confirm_delete_slot = None
            self.on_create_world(name_field.text.strip() or tr("world.default_name"), seed_val)

        Button(parent=self.screen_root, text=tr("btn.create_world"), scale=(0.30, 0.065), position=(0.36, -0.145), color=ACCENT_CRAFT, text_color=TEXT_PRIMARY, on_click=_submit)

        def _back() -> None:
            self._confirm_delete_slot = None
            self.on_to_title()

        Button(parent=self.screen_root, text=tr("btn.back"), scale=(0.14, 0.054), position=(-0.49, -0.295), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=_back)

    def _handle_delete_click(self, slot_id: str, slots: list[WorldMeta]) -> None:
        if self._confirm_delete_slot == slot_id:
            self._confirm_delete_slot = None
            self.on_delete_world(slot_id)
        else:
            self._confirm_delete_slot = slot_id
            self.show_world_select(slots)

    def show_playing(self) -> None:
        self._confirm_delete_slot = None
        self._reset_modal_flags()
        self._clear_children(getattr(self, "screen_root", None))
        self._clear_children(getattr(self, "modal_root", None))
        play_root = getattr(self, "play_root", None)
        if play_root is not None:
            play_root.enabled = True

    def _show_keybinds_overlay(self) -> None:
        self._reset_modal_flags()
        self._keybinds_open = True
        modal_root = getattr(self, "modal_root", None)
        if modal_root is None:
            return
        self._clear_children(modal_root)
        _make_panel(modal_root, (0.74, 0.54), (0, 0.02))
        Text(parent=modal_root, text=tr("label.keybinds_title"), position=(0, 0.22), origin=(0, 0), scale=1.25, color=BORDER_GOLD)
        Text(parent=modal_root, text=tr("label.keybinds_body"), position=(0, 0.03), origin=(0, 0), scale=0.78, color=TEXT_PRIMARY)
        Button(
            parent=modal_root,
            text=tr("btn.back"),
            scale=(0.22, 0.060),
            position=(0, -0.175),
            color=BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            on_click=self.show_paused,
        )

    def _graphics_quality_button_text(self) -> str:
        q = _normalize_graphics_quality(getattr(self, "_graphics_quality", "high"))
        lvl_label = tr("label.graphics_medium") if q == "medium" else tr("label.graphics_high")
        return tr("btn.graphics_quality", level=lvl_label)

    def set_graphics_quality_label(self, level: str) -> None:
        """그래픽 품질 상태와 열려 있는 일시정지 버튼 라벨을 동기화한다."""
        self._graphics_quality = _normalize_graphics_quality(level)
        btn = getattr(self, "_graphics_quality_btn", None)
        if btn is not None and not getattr(btn, "destroyed", False):
            btn.text = self._graphics_quality_button_text()

    def show_paused(self) -> None:
        self._reset_modal_flags()
        modal_root = getattr(self, "modal_root", None)
        if modal_root is None:
            return
        self._clear_children(modal_root)
        is_muted = _safe_bool(getattr(self, "_is_muted", False))
        sfx_vol = _clamp_vol(getattr(self, "_sfx_volume", 1.0))
        bgm_vol = _clamp_vol(getattr(self, "_bgm_volume", 1.0))
        fullscreen = _safe_bool(getattr(self, "_fullscreen", False))
        fps_enabled = _safe_bool(getattr(self, "_fps_enabled", False))
        self._is_muted = is_muted
        self._sfx_volume = sfx_vol
        self._bgm_volume = bgm_vol
        self._fullscreen = fullscreen
        self._fps_enabled = fps_enabled

        _make_panel(modal_root, (0.50, 0.74), (0, 0.02))
        Text(parent=modal_root, text=tr("label.paused"), position=(0, 0.325), origin=(0, 0), scale=1.42, color=BORDER_GOLD)
        Button(parent=modal_root, text=tr("btn.resume"), scale=(0.34, 0.052), position=(0, 0.240), color=ACCENT_CRAFT, text_color=TEXT_PRIMARY, on_click=getattr(self, "on_resume", None))
        Button(parent=modal_root, text=tr("btn.save_now"), scale=(0.34, 0.052), position=(0, 0.180), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=getattr(self, "on_save_now", None))

        def _toggle_mute() -> None:
            cur_muted = _safe_bool(getattr(self, "_is_muted", False))
            cb = getattr(self, "on_toggle_mute", None)
            if callable(cb):
                res = cb()
                self._is_muted = res if isinstance(res, bool) else (not cur_muted)
            else:
                self._is_muted = not cur_muted
            self.show_paused()

        Button(
            parent=modal_root,
            text=tr("btn.mute_on") if is_muted else tr("btn.mute_off"),
            scale=(0.34, 0.050),
            position=(0, 0.120),
            color=BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            on_click=_toggle_mute,
        )

        # 효과음 / 배경음 볼륨 조절 (25% 단위)
        def _adj_sfx(delta: float) -> None:
            self._sfx_volume = _clamp_vol(_clamp_vol(getattr(self, "_sfx_volume", 1.0)) + delta)
            cb = getattr(self, "on_sfx_volume", None)
            if callable(cb):
                cb(self._sfx_volume)
            self.show_paused()

        def _adj_bgm(delta: float) -> None:
            self._bgm_volume = _clamp_vol(_clamp_vol(getattr(self, "_bgm_volume", 1.0)) + delta)
            cb = getattr(self, "on_bgm_volume", None)
            if callable(cb):
                cb(self._bgm_volume)
            self.show_paused()

        Button(parent=modal_root, text="-", scale=(0.06, 0.046), position=(-0.14, 0.062), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=lambda: _adj_sfx(-_VOLUME_STEP))
        Text(parent=modal_root, text=tr("label.sfx_volume", pct=int(round(sfx_vol * 100))), position=(0, 0.062), origin=(0, 0), scale=0.78, color=TEXT_PRIMARY)
        Button(parent=modal_root, text="+", scale=(0.06, 0.046), position=(0.14, 0.062), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=lambda: _adj_sfx(_VOLUME_STEP))

        Button(parent=modal_root, text="-", scale=(0.06, 0.046), position=(-0.14, 0.008), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=lambda: _adj_bgm(-_VOLUME_STEP))
        Text(parent=modal_root, text=tr("label.bgm_volume", pct=int(round(bgm_vol * 100))), position=(0, 0.008), origin=(0, 0), scale=0.78, color=TEXT_PRIMARY)
        Button(parent=modal_root, text="+", scale=(0.06, 0.046), position=(0.14, 0.008), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=lambda: _adj_bgm(_VOLUME_STEP))

        def _toggle_quality() -> None:
            cur = _normalize_graphics_quality(getattr(self, "_graphics_quality", "high"))
            nxt = "medium" if cur == "high" else "high"
            self._graphics_quality = nxt
            cb = getattr(self, "on_graphics_quality", None)
            if callable(cb):
                try:
                    res = cb(nxt)
                except Exception:  # noqa: BLE001
                    res = None
                if isinstance(res, str) and res.strip().lower() in ("high", "medium"):
                    self._graphics_quality = res.strip().lower()
            self.show_paused()

        self._graphics_quality_btn = Button(
            parent=modal_root,
            text=self._graphics_quality_button_text(),
            scale=(0.34, 0.048),
            position=(0, -0.050),
            color=BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            on_click=_toggle_quality,
        )

        def _toggle_fs() -> None:
            cur_fs = _safe_bool(getattr(self, "_fullscreen", False))
            cb = getattr(self, "on_toggle_fullscreen", None)
            if callable(cb):
                res = cb()
                self._fullscreen = res if isinstance(res, bool) else (not cur_fs)
            else:
                self._fullscreen = not cur_fs
            self.show_paused()

        def _toggle_fps() -> None:
            cur_fps = _safe_bool(getattr(self, "_fps_enabled", False))
            cb = getattr(self, "on_toggle_fps", None)
            if callable(cb):
                res = cb()
                self._fps_enabled = res if isinstance(res, bool) else (not cur_fps)
            else:
                self._fps_enabled = not cur_fps
            self.show_paused()

        Button(
            parent=modal_root,
            text=tr("btn.fullscreen_on") if fullscreen else tr("btn.fullscreen_off"),
            scale=(0.34, 0.048),
            position=(0, -0.106),
            color=BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            on_click=_toggle_fs,
        )
        Button(
            parent=modal_root,
            text=tr("btn.fps_on") if fps_enabled else tr("btn.fps_off"),
            scale=(0.34, 0.048),
            position=(0, -0.162),
            color=BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            on_click=_toggle_fps,
        )
        Button(
            parent=modal_root,
            text=tr("btn.keybinds"),
            scale=(0.34, 0.048),
            position=(0, -0.218),
            color=BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            on_click=self._show_keybinds_overlay,
        )
        Button(parent=modal_root, text=tr("btn.to_title"), scale=(0.34, 0.052), position=(0, -0.280), color=ACCENT_DANGER, text_color=TEXT_PRIMARY, on_click=getattr(self, "on_to_title", None))

    def show_dead(self, sim: SimulationEngine) -> None:
        self._last_sim = sim
        self._reset_modal_flags()
        modal_root = getattr(self, "modal_root", None)
        if modal_root is None:
            return
        self._clear_children(modal_root)
        Entity(parent=modal_root, model="quad", scale=(2.0, 1.2), position=(0, 0, 0.03), color=BG_DEAD_OVERLAY)
        _make_panel(modal_root, (0.68, 0.36), (0, 0.02), border=ACCENT_DANGER)
        Text(parent=modal_root, text=tr("label.dead_title"), position=(0, 0.12), origin=(0, 0), scale=1.6, color=HP_BAR)
        gravestones = _safe_getattr(sim, "gravestones", None)
        if isinstance(gravestones, (list, tuple)) and gravestones:
            latest = gravestones[-1]
            gpos = _extract_valid_pos(_safe_getattr(latest, "pos", None))
            if gpos is not None:
                gx, gz = int(gpos[0]), int(gpos[2])
                desc_txt = tr("label.dead_desc", x=gx, z=gz)
            else:
                desc_txt = tr("label.dead_no_gravestone")
        else:
            desc_txt = tr("label.dead_no_gravestone")
        Text(parent=modal_root, text=desc_txt, position=(0, 0.02), origin=(0, 0), scale=0.72, color=TEXT_PRIMARY)
        Button(parent=modal_root, text=tr("btn.respawn"), scale=(0.26, 0.068), position=(0, -0.09), color=ACCENT_CRAFT, text_color=TEXT_PRIMARY, on_click=getattr(self, "on_respawn", None))

    def _render_item_tooltip(self, item_id: str | None) -> None:
        _make_panel(self.modal_root, (0.62, 0.118), (0.35, -0.275), bg=BG_TOOLTIP, border=BORDER_PANEL, nested=True)
        if item_id is None:
            Text(parent=self.modal_root, text=tr("label.tooltip_empty"), position=(0.06, -0.275), scale=0.62, color=TEXT_MUTED)
            return
        idef = ITEMS.get(item_id)
        if idef is None:
            Text(parent=self.modal_root, text=tr("label.tooltip_empty"), position=(0.06, -0.275), scale=0.62, color=TEXT_MUTED)
            return

        name = tr(idef.name_key)
        desc = tr(idef.desc_key) if idef.desc_key else ""
        Text(parent=self.modal_root, text=tr("label.tooltip_header", name=name), position=(0.06, -0.236), scale=0.72, color=BORDER_GOLD)
        Text(parent=self.modal_root, text=desc, position=(0.06, -0.272), scale=0.58, color=TEXT_PRIMARY)

        stats: list[str] = []
        if idef.atk > 0:
            stats.append(tr("label.tt_atk", val=idef.atk))
        if idef.defense > 0:
            stats.append(tr("label.tt_def", val=idef.defense))
        if idef.tool_power > 1.0:
            stats.append(tr("label.tt_tool", val=idef.tool_power))
        if idef.stamina_cost > 0.0:
            stats.append(tr("label.tt_stamina_cost", val=int(idef.stamina_cost)))
        if idef.hp_restore > 0.0:
            stats.append(tr("label.tt_hp", val=int(idef.hp_restore)))
        if idef.hunger_restore > 0.0:
            stats.append(tr("label.tt_hunger", val=int(idef.hunger_restore)))
        if idef.stamina_restore > 0.0:
            stats.append(tr("label.tt_stamina", val=int(idef.stamina_restore)))
        if idef.buff_attack_mult > 1.0 and idef.buff_duration > 0.0:
            stats.append(tr("label.tt_buff_atk", mult=idef.buff_attack_mult, sec=idef.buff_duration))
        if idef.buff_speed_mult > 1.0 and idef.buff_duration > 0.0:
            stats.append(tr("label.tt_buff_spd", mult=idef.buff_speed_mult, sec=idef.buff_duration))
        if idef.summon_boss and idef.summon_boss in ENEMIES:
            bdef = ENEMIES[idef.summon_boss]
            biome_name = tr(BIOMES[bdef.biome].name_key) if bdef.biome in BIOMES else ""
            stats.append(tr("label.tt_boss_biome", boss=tr(bdef.name_key), biome=biome_name))
        if stats:
            Text(parent=self.modal_root, text=" · ".join(stats), position=(0.06, -0.308), scale=0.56, color=ACCENT_INFO)

    def show_inventory(self, sim: SimulationEngine) -> None:
        self._last_sim = sim
        self._reset_modal_flags()
        self._clear_children(self.modal_root)
        _make_panel(self.modal_root, (1.38, 0.80), (0, 0.02))
        Text(parent=self.modal_root, text=tr("label.inventory"), position=(-0.64, 0.37), scale=1.12, color=BORDER_GOLD)
        Button(parent=self.modal_root, text="X", scale=(0.055, 0.048), position=(0.64, 0.37), color=ACCENT_DANGER, text_color=TEXT_PRIMARY, on_click=self.on_resume)

        # 장비 슬롯 강화 안내 (슬롯 기준 영구 누적 강화)
        Text(parent=self.modal_root, text=tr("label.upgrade_slot_hint"), position=(-0.64, 0.330), scale=0.60, color=TEXT_MUTED)

        for i, ek in enumerate(_EQ_KEYS):
            x = -0.545 + i * 0.215
            elbl = tr(f"label.eq_{ek}")
            st = sim.inventory.equipment.get(ek)
            info = sim.upgrade_info(ek)
            has_eq = st is not None and st.item_id in ITEMS
            name = tr(ITEMS[st.item_id].name_key) if has_eq else tr("label.eq_default")
            Button(
                parent=self.modal_root,
                text=f"{elbl}+{info.level}: {_short_name(name, 4)}",
                scale=(0.160, 0.036),
                position=(x - 0.020, 0.292),
                color=hex_color(ITEMS[st.item_id].color_hex, 0.35) if has_eq else SLOT_BG,
                text_color=TEXT_PRIMARY if has_eq else TEXT_MUTED,
                text_size=0.52,
                disabled=not has_eq,
                on_click=(lambda k=ek: self.on_unequip and self.on_unequip(k)) if has_eq else None,
            )
            if has_eq:
                def _pick_eq(iid=st.item_id) -> None:
                    self._selected_info_id = iid
                    self.show_inventory(sim)
                Button(
                    parent=self.modal_root,
                    text=tr("btn.info"),
                    scale=(0.042, 0.036),
                    position=(x + 0.082, 0.292),
                    color=BTN_DEFAULT,
                    text_color=TEXT_PRIMARY,
                    text_size=0.46,
                    on_click=_pick_eq,
                )

            up_btn = Button(
                parent=self.modal_root,
                text=tr("btn.enhance"),
                scale=(0.072, 0.032),
                position=(x - 0.064, 0.252),
                color=ACCENT_CRAFT if info.can_upgrade else BTN_DISABLED,
                text_color=TEXT_PRIMARY if info.can_upgrade else TEXT_DISABLED,
                text_size=0.56,
                disabled=not info.can_upgrade,
                on_click=(lambda k=ek: self.on_upgrade_gear and self.on_upgrade_gear(k)) if info.can_upgrade else None,
            )
            up_btn.disabled = not info.can_upgrade

            if info.level >= MAX_UPGRADE_LEVEL:
                meta_txt = tr("label.upgrade_maxed", max_lv=MAX_UPGRADE_LEVEL)
                Text(parent=self.modal_root, text=meta_txt, position=(x - 0.022, 0.252), origin=(-0.5, 0), scale=0.42, color=ACCENT_SUCCESS)
            else:
                delta_lbl = _upgrade_delta_label(info.stat_delta_key, info.stat_delta_val)
                if not info.has_station:
                    delta_lbl = f"{delta_lbl} · {tr('label.upgrade_need_station')}"
                cost_parts = ", ".join(
                    f"{_short_name(tr(ITEMS[cid].name_key), 4)} {sim.inventory.count_item(cid)}/{qty}"
                    for cid, qty in info.costs.items()
                    if cid in ITEMS
                )
                meta_txt = tr("label.upgrade_cost_line", delta=delta_lbl, costs=cost_parts)
                if info.can_upgrade:
                    meta_col = ACCENT_INFO
                elif not info.has_station:
                    meta_col = ACCENT_WARNING
                else:
                    meta_col = TEXT_MUTED
                Text(parent=self.modal_root, text=meta_txt, position=(x - 0.100, 0.232), origin=(-0.5, 0.5), scale=0.42, color=meta_col)

        # 백팩 27칸 (9×3)
        for idx in range(INVENTORY_SIZE):
            col = idx % 9
            row = idx // 9
            x = -0.60 + col * 0.068
            y = 0.165 - row * 0.088
            st = sim.inventory.backpack[idx]
            txt, bg = _slot_visual(st)
            Button(
                parent=self.modal_root,
                text=txt,
                scale=(0.062, 0.078),
                position=(x, y),
                color=bg,
                text_color=TEXT_PRIMARY,
                text_size=0.58,
                on_click=lambda i=idx: self.on_inv_click("backpack", i),
            )

        # 핫바 9칸
        Text(parent=self.modal_root, text=tr("label.hotbar_move_hint"), position=(-0.64, -0.105), scale=0.74, color=TEXT_MUTED)
        for idx in range(HOTBAR_SIZE):
            x = -0.60 + idx * 0.068
            y = -0.185
            st = sim.inventory.hotbar[idx]
            txt, bg = _slot_visual(st)
            Button(
                parent=self.modal_root,
                text=txt,
                scale=(0.062, 0.078),
                position=(x, y),
                color=bg,
                text_color=TEXT_PRIMARY,
                text_size=0.58,
                on_click=lambda i=idx: self.on_inv_click("hotbar", i),
            )

        # 제작 스테이션 상태 (SSoT near_stations)
        near = sim.near_stations()
        Text(
            parent=self.modal_root,
            text=tr(
                "label.station_status",
                wb="OK" if "workbench" in near else "-",
                fn="OK" if "furnace" in near else "-",
                cp="OK" if "cooking_pot" in near else "-",
                ab="OK" if "alchemy_bench" in near else "-",
            ),
            position=(0.05, 0.328),
            scale=0.66,
            color=STAMINA_BAR if near else TEXT_MUTED,
        )

        # 8개 카테고리 필터 탭 (전체/기초/시설/건축/제련/요리/연금/장비)
        def _set_cat(cat_id: str) -> None:
            self._craft_category = cat_id
            self._craft_page = 0
            self.show_inventory(sim)

        for ci, cid in enumerate(_CRAFT_CATEGORIES):
            lbl = tr(f"cat.{cid}")
            selected = self._craft_category == cid
            Button(
                parent=self.modal_root,
                text=lbl,
                scale=(0.072, 0.036),
                position=(0.082 + ci * 0.076, 0.285),
                color=BORDER_GOLD if selected else BTN_DEFAULT,
                text_color=TEXT_ON_GOLD if selected else TEXT_PRIMARY,
                text_size=0.54,
                on_click=lambda c=cid: _set_cat(c),
            )

        # 연금대 탭 선택 시 crystal_sigil 처럼 station == "alchemy_bench" 인 레시피도 함께 노출
        if self._craft_category == "all":
            filtered = list(RECIPES)
        elif self._craft_category == "alchemy":
            filtered = [r for r in RECIPES if r.category == "alchemy" or r.station == "alchemy_bench"]
        else:
            filtered = [r for r in RECIPES if r.category == self._craft_category]

        total_pages = max(1, (len(filtered) + _CRAFT_PER_PAGE - 1) // _CRAFT_PER_PAGE)
        self._craft_page = max(0, min(self._craft_page, total_pages - 1))
        start = self._craft_page * _CRAFT_PER_PAGE
        page_recipes = filtered[start : start + _CRAFT_PER_PAGE]

        if not page_recipes:
            Text(parent=self.modal_root, text=tr("label.craft_empty"), position=(0.05, 0.14), scale=0.72, color=TEXT_MUTED)

        for i, rec in enumerate(page_recipes):
            y = 0.220 - i * 0.062
            avail = sim.craft_availability(rec)
            out_name = tr(ITEMS[rec.output_item].name_key)
            ings = ", ".join(
                f"{tr(ITEMS[iid].name_key)} {sim.inventory.count_item(iid)}/{q}"
                for iid, q in rec.ingredients
            )
            st_tag = f"[{tr('struct.' + rec.station)}]" if rec.station else ""
            Text(
                parent=self.modal_root,
                text=f"{out_name}×{rec.output_qty} {st_tag} ({ings})",
                position=(0.05, y + 0.012),
                scale=0.48,
                color=TEXT_PRIMARY if avail.ok else TEXT_MUTED,
            )
            if not avail.ok:
                reasons: list[str] = []
                if avail.missing_station is not None:
                    reasons.append(tr("label.craft_need_station", station=tr("struct." + avail.missing_station)))
                if avail.missing_items:
                    reasons.append(tr("label.craft_need_mats"))
                Text(
                    parent=self.modal_root,
                    text=" · ".join(reasons),
                    position=(0.05, y - 0.012),
                    scale=0.50,
                    color=ACCENT_WARNING if avail.missing_station else ACCENT_DANGER,
                )

            def _pick_rec(iid=rec.output_item) -> None:
                self._selected_info_id = iid
                self.show_inventory(sim)

            Button(
                parent=self.modal_root,
                text=tr("btn.info"),
                scale=(0.055, 0.040),
                position=(0.545, y),
                color=BTN_DEFAULT,
                text_color=TEXT_PRIMARY,
                text_size=0.50,
                on_click=_pick_rec,
            )
            cbtn = Button(
                parent=self.modal_root,
                text=tr("btn.craft"),
                scale=(0.075, 0.042),
                position=(0.618, y),
                color=ACCENT_CRAFT if avail.ok else BTN_DISABLED,
                text_color=TEXT_PRIMARY if avail.ok else TEXT_DISABLED,
                text_size=0.58,
                disabled=not avail.ok,
                on_click=(lambda rid=rec.recipe_id: self.on_craft(rid)) if avail.ok else None,
            )
            cbtn.disabled = not avail.ok

        def _turn(delta: int) -> None:
            self._craft_page = (self._craft_page + delta) % total_pages
            self.show_inventory(sim)

        Button(parent=self.modal_root, text=tr("btn.prev"), scale=(0.085, 0.036), position=(0.20, -0.175), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.58, on_click=lambda: _turn(-1))
        Text(parent=self.modal_root, text=tr("label.page_indicator", page=self._craft_page + 1, total=total_pages), position=(0.34, -0.175), origin=(0, 0), scale=0.72, color=TEXT_PRIMARY)
        Button(parent=self.modal_root, text=tr("btn.next"), scale=(0.085, 0.036), position=(0.48, -0.175), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.58, on_click=lambda: _turn(1))

        # 툴팁 / 상세 패널 (선택 아이템 → 활성 핫바 → 현재 페이지 첫 레시피 → 첫 인벤토리 슬롯 순)
        info_id = self._selected_info_id
        if info_id is None or info_id not in ITEMS:
            active_stack = sim.active_item_stack()
            if active_stack is not None and active_stack.item_id in ITEMS:
                info_id = active_stack.item_id
            elif page_recipes:
                info_id = page_recipes[0].output_item
            else:
                for slot in (*sim.inventory.backpack, *sim.inventory.hotbar):
                    if slot is not None and slot.item_id in ITEMS:
                        info_id = slot.item_id
                        break
        self._render_item_tooltip(info_id)

    def show_storage(self, sim: SimulationEngine) -> None:
        self._last_sim = sim
        self._reset_modal_flags()
        self._clear_children(self.modal_root)
        _make_panel(self.modal_root, (1.36, 0.72), (0, 0.02))

        chest = sim.chests.get(sim.active_chest_id or "", [])
        used = sum(1 for slot in chest if slot is not None)
        cap = max(CHEST_SIZE, len(chest))
        Text(parent=self.modal_root, text=f"{tr('label.storage')} ({used}/{cap})", position=(-0.62, 0.32), scale=1.10, color=BORDER_GOLD)
        Button(parent=self.modal_root, text="X", scale=(0.055, 0.05), position=(0.63, 0.32), color=ACCENT_DANGER, text_color=TEXT_PRIMARY, on_click=self.on_resume)

        # 좌측: 보관함 18슬롯 (6×3)
        for idx in range(min(CHEST_SIZE, len(chest))):
            col = idx % 6
            row = idx // 6
            x = -0.58 + col * 0.072
            y = 0.14 - row * 0.095
            st = chest[idx]
            txt, bg = _slot_visual(st)
            Button(parent=self.modal_root, text=txt, scale=(0.066, 0.082), position=(x, y), color=bg, text_color=TEXT_PRIMARY, text_size=0.58, on_click=lambda i=idx: self.on_chest_click(i))

        def _handle_deposit_all() -> None:
            active_id = sim.active_chest_id
            live_chest = sim.chests.get(active_id) if active_id else None
            if live_chest is None:
                self.show_toast(tr("toast.chest_unavailable"), duration=2.0)
                return
            if not any(bp is not None for bp in sim.inventory.backpack):
                self.show_toast(tr("toast.backpack_empty"), duration=2.0)
                return
            has_space = any(c_slot is None for c_slot in live_chest)
            if not has_space:
                for bp_slot in sim.inventory.backpack:
                    if bp_slot is None:
                        continue
                    idef = ITEMS.get(bp_slot.item_id)
                    if idef is None:
                        continue
                    if any(
                        c_slot is not None and c_slot.item_id == bp_slot.item_id and c_slot.quantity < idef.max_stack
                        for c_slot in live_chest
                    ):
                        has_space = True
                        break
            if not has_space:
                self.show_toast(tr("toast.chest_full"), duration=2.0)
                return
            if self.on_deposit_all is not None:
                self.on_deposit_all()
            else:
                self.show_toast(tr("toast.deposit_unavailable"), duration=2.0)

        Button(
            parent=self.modal_root,
            text=tr("btn.deposit_all"),
            scale=(0.24, 0.056),
            position=(-0.39, -0.175),
            color=ACCENT_CRAFT,
            text_color=TEXT_PRIMARY,
            text_size=0.70,
            on_click=_handle_deposit_all,
        )

        # 우측: 백팩 27슬롯 (9×3) + 핫바 9슬롯 (9×1)
        Text(parent=self.modal_root, text=tr("label.backpack_label"), position=(-0.01, 0.235), scale=0.76, color=TEXT_MUTED)
        for idx in range(INVENTORY_SIZE):
            col = idx % 9
            row = idx // 9
            x = 0.02 + col * 0.068
            y = 0.16 - row * 0.088
            st = sim.inventory.backpack[idx]
            txt, bg = _slot_visual(st)
            Button(parent=self.modal_root, text=txt, scale=(0.062, 0.078), position=(x, y), color=bg, text_color=TEXT_PRIMARY, text_size=0.58, on_click=lambda i=idx: self.on_inv_click("backpack", i))

        Text(parent=self.modal_root, text=tr("label.hotbar_storage_hint"), position=(-0.01, -0.09), scale=0.76, color=TEXT_MUTED)
        for idx in range(HOTBAR_SIZE):
            x = 0.02 + idx * 0.068
            y = -0.165
            st = sim.inventory.hotbar[idx]
            txt, bg = _slot_visual(st)
            Button(parent=self.modal_root, text=txt, scale=(0.062, 0.078), position=(x, y), color=bg, text_color=TEXT_PRIMARY, text_size=0.58, on_click=lambda i=idx: self.on_inv_click("hotbar", i))

    def show_waypoint(self, sim: SimulationEngine) -> None:
        self._last_sim = sim
        self._reset_modal_flags()
        self._clear_children(self.modal_root)
        _make_panel(self.modal_root, (0.76, 0.64), (0, 0.02))
        Text(parent=self.modal_root, text=tr("label.waypoint_title"), position=(-0.33, 0.28), scale=1.12, color=BORDER_GOLD)
        Button(parent=self.modal_root, text="X", scale=(0.055, 0.05), position=(0.32, 0.28), color=ACCENT_DANGER, text_color=TEXT_PRIMARY, on_click=self.on_resume)

        waypoints = sim.list_waypoints()
        if not waypoints:
            self._waypoint_page = 0
            Text(parent=self.modal_root, text=tr("label.waypoint_empty"), position=(0, 0.05), origin=(0, 0), scale=0.78, color=TEXT_MUTED)
            return

        if len(waypoints) == 1:
            Text(parent=self.modal_root, text=tr("label.waypoint_single"), position=(0, -0.02), origin=(0, 0), scale=0.68, color=TEXT_MUTED)

        player_pos = _extract_valid_pos(getattr(getattr(sim, "player", None), "pos", None))
        total_pages = max(1, (len(waypoints) + _WAYPOINT_PER_PAGE - 1) // _WAYPOINT_PER_PAGE)
        self._waypoint_page = max(0, min(self._waypoint_page, total_pages - 1))
        start = self._waypoint_page * _WAYPOINT_PER_PAGE
        for offset, wp in enumerate(waypoints[start : start + _WAYPOINT_PER_PAGE]):
            global_idx = start + offset + 1
            y = 0.19 - offset * 0.068
            biome_id = sim.world.generator.sample_biome(wp.x, wp.z)
            biome_name = tr(BIOMES[biome_id].name_key) if biome_id in BIOMES else ""
            if player_pos is not None:
                wpx = _safe_finite_float(wp.x, float("nan"))
                wpz = _safe_finite_float(wp.z, float("nan"))
                dx_wp = wpx - player_pos[0]
                dz_wp = wpz - player_pos[2]
                dist_val = math.hypot(dx_wp, dz_wp) if (math.isfinite(dx_wp) and math.isfinite(dz_wp)) else float("nan")
            else:
                dist_val = float("nan")
            if math.isfinite(dist_val):
                label = tr("label.waypoint_row", idx=global_idx, biome=biome_name, dist=int(round(dist_val)), x=wp.x, y=wp.y, z=wp.z)
            else:
                label = f"#{global_idx} {biome_name}  (X {wp.x}, Y {wp.y}, Z {wp.z})"
            Button(
                parent=self.modal_root,
                text=label,
                scale=(0.64, 0.054),
                position=(0, y),
                color=ACCENT_CRAFT,
                text_color=TEXT_PRIMARY,
                text_size=0.62,
                on_click=lambda sid=wp.struct_id: self.on_waypoint_teleport and self.on_waypoint_teleport(sid),
            )

        if total_pages > 1:
            def _turn_wp(delta: int) -> None:
                self._waypoint_page = (self._waypoint_page + delta) % total_pages
                self.show_waypoint(sim)

            Button(parent=self.modal_root, text=tr("btn.prev"), scale=(0.11, 0.046), position=(-0.15, -0.235), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=lambda: _turn_wp(-1))
            Text(parent=self.modal_root, text=tr("label.page_indicator", page=self._waypoint_page + 1, total=total_pages), position=(0, -0.235), origin=(0, 0), scale=0.80, color=TEXT_PRIMARY)
            Button(parent=self.modal_root, text=tr("btn.next"), scale=(0.11, 0.046), position=(0.15, -0.235), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=lambda: _turn_wp(1))

    def update_hud(self, sim: SimulationEngine, dt: float, *, cam_yaw: float | None = None) -> None:
        self._last_sim = sim
        dt_f = _safe_nonneg_finite(dt, 0.0)
        if cam_yaw is not None:
            yaw_f = _safe_finite_float(cam_yaw, float("nan"))
            if math.isfinite(yaw_f):
                self.cam_yaw = yaw_f % 360.0

        # 토스트 큐 타이머 갱신 및 알파 페이드 아웃
        toast_q = _safe_getattr(self, "_toast_queue", None)
        toast_nodes = _safe_getattr(self, "_toast_nodes", None)
        if not isinstance(toast_nodes, list):
            toast_nodes = []
        if isinstance(toast_q, list) and toast_q:
            expired = False
            for idx, entry in enumerate(toast_q):
                if not isinstance(entry, list) or len(entry) < 3:
                    expired = True
                    continue
                rem_prev = _safe_finite_float(entry[1], float("nan"))
                total_prev = _safe_finite_float(entry[2], float("nan"))
                if not math.isfinite(rem_prev) or not math.isfinite(total_prev):
                    entry[1] = 0.0
                    expired = True
                    continue
                remaining = rem_prev - dt_f
                entry[1] = remaining
                total_dur = max(0.05, total_prev)
                if remaining <= 0.0:
                    expired = True
                elif idx < len(toast_nodes):
                    _apply_toast_alpha(toast_nodes[idx], _toast_alpha(remaining, total_dur))
            if expired:
                kept: list[list[object]] = []
                for entry in toast_q:
                    if not isinstance(entry, list) or len(entry) < 3:
                        continue
                    rem_val = _safe_finite_float(entry[1], float("nan"))
                    if math.isfinite(rem_val) and rem_val > 0.0:
                        kept.append(entry)
                self._toast_queue = kept
                self._rebuild_toasts()

        hurt_timer = _safe_finite_float(_safe_getattr(self, "_hurt_flash_timer", 0.0), 0.0)
        hurt_flash = _safe_getattr(self, "_hurt_flash", None)
        if hurt_timer <= 0.0:
            self._hurt_flash_timer = 0.0
            if hurt_flash is not None:
                if bool(_safe_getattr(hurt_flash, "enabled", True)):
                    hurt_flash.color = color.rgba32(*HURT_FLASH_RGB, 0)
                    hurt_flash.enabled = False
        else:
            self._hurt_flash_timer = max(0.0, hurt_timer - dt_f)
            ratio = max(0.0, min(1.0, self._hurt_flash_timer / 0.25))
            alpha_32 = max(0, min(255, int(115 * ratio)))
            if hurt_flash is not None:
                _set_color_if_changed(hurt_flash, color.rgba32(*HURT_FLASH_RGB, alpha_32))
                _set_enabled_if_changed(hurt_flash, alpha_32 > 0)

        if sim is None or _safe_getattr(sim, "mode", None) != GameMode.PLAYING:
            return

        p = _safe_getattr(sim, "player", None)
        if p is None:
            return

        # 비유한/초대형/bool/문자열/결측 좌표는 거리 계산(simulation.py) 진입 전 차단해 오류 방지
        player_pos = _extract_valid_pos(_safe_getattr(p, "pos", None))
        pos_valid = player_pos is not None

        active_boss = None
        if pos_valid:
            ab_fn = _safe_getattr(sim, "active_boss", None)
            if callable(ab_fn):
                try:
                    active_boss = ab_fn()
                except Exception:  # noqa: BLE001
                    active_boss = None

        if _safe_getattr(self, "_lv_txt", None) is None:
            if _safe_getattr(self, "_vignette", None) is not None:
                self._update_vignette(sim, dt_f, active_boss)
            return

        raw_lv = _safe_int_value(_safe_getattr(p, "level", 1))
        safe_lv = max(1, raw_lv) if raw_lv is not None else 1
        _set_text_if_changed(self._lv_txt, tr("label.level", lv=safe_lv))
        eq_def = sim.effective_armor_defense()
        w_atk, _, _, _, _ = sim.effective_weapon()
        atk_timer = _safe_nonneg_finite(_safe_getattr(p, "buff_attack_timer", 0.0), 0.0)
        spd_timer = _safe_nonneg_finite(_safe_getattr(p, "buff_speed_timer", 0.0), 0.0)
        raw_atk_mult = _safe_finite_float(_safe_getattr(p, "buff_attack_mult", 1.0), 1.0)
        atk_mult_valid = raw_atk_mult if raw_atk_mult > 0.0 else 1.0
        raw_spd_mult = _safe_finite_float(_safe_getattr(p, "buff_speed_mult", 1.0), 1.0)
        spd_mult_valid = raw_spd_mult if raw_spd_mult > 0.0 else 1.0

        base_plus_w = _safe_finite_float(_safe_getattr(p, "base_attack", 0.0), 0.0) + _safe_finite_float(w_atk, 0.0)
        atk_mult = atk_mult_valid if atk_timer > 0.0 else 1.0
        has_atk_buff = atk_timer > 0.0
        try:
            raw_atk = base_plus_w * atk_mult
            if not math.isfinite(raw_atk):
                raise OverflowError
        except OverflowError:
            atk_mult = 1.0
            raw_atk = base_plus_w
            has_atk_buff = False
        total_atk = max(1, round(raw_atk))
        _set_text_if_changed(self._atk_txt, f"ATK {total_atk}  DEF {eq_def}")

        # 보스 / 마일스톤 진행 요약 및 증표 제단 가호
        boss_list = sim.boss_progress()
        ms_list = sim.milestone_progress()
        boss_done = sum(1 for b in boss_list if b.defeated)
        ms_done = sum(1 for m in ms_list if m.completed)
        _set_text_if_changed(
            self._tracker_txt,
            tr(
                "label.tracker_summary",
                bosses=boss_done,
                boss_total=len(boss_list),
                ms=ms_done,
                ms_total=len(ms_list),
            ),
        )
        buffs = sim.trophy_buff_summary()
        if buffs.get("champion", 0.0) > 0.0:
            _set_text_if_changed(self._aura_txt, tr("label.tracker_champion"))
            _set_color_if_changed(self._aura_txt, BORDER_GOLD)
        else:
            _set_text_if_changed(
                self._aura_txt,
                tr(
                    "label.tracker_aura",
                    hp=int(buffs.get("max_hp_bonus", 0.0)),
                    df=int(buffs.get("defense_bonus", 0.0)),
                    atk=int(buffs.get("attack_bonus", 0.0)),
                ),
            )
            _set_color_if_changed(self._aura_txt, ACCENT_INFO)

        # 분리된 공격 / 이속 버프 배지
        if has_atk_buff:
            _set_enabled_if_changed(self._buff_atk_txt, True)
            _set_bg_text(self._buff_atk_txt, tr("label.buff_atk_badge", sec=math.ceil(atk_timer), atk=atk_mult))
        else:
            _set_enabled_if_changed(self._buff_atk_txt, False)
            _set_bg_text(self._buff_atk_txt, "")
        if spd_timer > 0.0:
            _set_enabled_if_changed(self._buff_spd_txt, True)
            _set_bg_text(self._buff_spd_txt, tr("label.buff_spd_badge", sec=math.ceil(spd_timer), spd=spd_mult_valid))
        else:
            _set_enabled_if_changed(self._buff_spd_txt, False)
            _set_bg_text(self._buff_spd_txt, "")

        # 채굴 진행 게이지
        mining_needed = _safe_finite_float(_safe_getattr(p, "mining_needed", 0.0), 0.0)
        mining_progress = _safe_nonneg_finite(_safe_getattr(p, "mining_progress", 0.0), 0.0)
        if _safe_getattr(p, "mining_target", None) is not None and mining_needed > 0.0:
            _set_enabled_if_changed(self._mine_root, True)
            _set_scale_x_if_changed(self._mine_fill, 0.24 * max(0.0, min(1.0, mining_progress / mining_needed)))
        else:
            _set_enabled_if_changed(self._mine_root, False)

        # 상단 중앙 보스 HP 바 (SimulationEngine 단일 쿼리 사용)
        boss_eid = _safe_getattr(active_boss, "enemy_id", None)
        bdef = ENEMIES.get(boss_eid) if isinstance(boss_eid, str) else None
        if active_boss is not None and bdef is not None:
            boss_hp = _safe_nonneg_finite(_safe_getattr(active_boss, "hp", 0.0), 0.0)
            raw_boss_max = _safe_finite_float(_safe_getattr(active_boss, "max_hp", 1.0), 1.0)
            boss_max_hp = raw_boss_max if raw_boss_max > 0.0 else 1.0
            raw_bphase = _safe_int_value(_safe_getattr(active_boss, "boss_phase", 1))
            boss_phase = max(1, min(99, raw_bphase)) if raw_bphase is not None else 1
            _set_enabled_if_changed(self._boss_root, True)
            _set_text_if_changed(self._boss_name_txt, f"{tr(bdef.name_key)} [P{boss_phase}]  {int(boss_hp)}/{int(boss_max_hp)}")
            _set_scale_x_if_changed(self._boss_hp_fill, 0.52 * max(0.0, min(1.0, boss_hp / max(1.0, boss_max_hp))))
            _set_color_if_changed(self._boss_hp_fill, BOSS_BAR_P2 if boss_phase >= 2 else BOSS_BAR_P1)
        else:
            _set_enabled_if_changed(self._boss_root, False)

        # 화면 가장자리 방사형 비네트 갱신 (저체력·수중·보스·습격)
        self._update_vignette(sim, dt_f, active_boss)

        # 야간 습격 지속 배너 (남은 적 수 + 무피격 여부)
        clock = _safe_getattr(sim, "clock", None)
        raid_active = _safe_bool(_safe_getattr(clock, "raid_active", False))
        if raid_active:
            monsters = _safe_getattr(sim, "monsters", None)
            if isinstance(monsters, (list, tuple, set, frozenset)):
                remaining = 0
                for m in monsters:
                    if not _safe_bool(_safe_getattr(m, "is_raider", False)):
                        continue
                    meid = _safe_getattr(m, "enemy_id", None)
                    edef = ENEMIES.get(meid) if isinstance(meid, str) else None
                    if edef is not None and not edef.is_boss:
                        remaining += 1
            else:
                remaining = 0
            raid_dmg = _safe_nonneg_finite(_safe_getattr(clock, "raid_damage_taken", 0.0), 0.0)
            state_txt = tr("label.raid_flawless") if raid_dmg == 0.0 else tr("label.raid_damaged")
            _set_enabled_if_changed(self._raid_root, True)
            _set_text_if_changed(self._raid_txt, tr("label.raid_banner", count=remaining, state=state_txt))
        else:
            _set_enabled_if_changed(self._raid_root, False)

        # 낚시 / 탈것 상태 배지
        fishing = _safe_getattr(sim, "fishing", None)
        vehicles = _safe_getattr(sim, "vehicles", None)
        riding_vid = _safe_getattr(p, "riding_vehicle_id", None)
        if _safe_bool(_safe_getattr(fishing, "active", False)):
            _set_enabled_if_changed(self._status_badge, True)
            if _safe_getattr(fishing, "phase", None) == "bite":
                _set_bg_text(self._status_badge, tr("label.fishing_bite"))
                _set_color_if_changed(self._status_badge, BORDER_GOLD)
            else:
                _set_bg_text(self._status_badge, tr("label.fishing_wait"))
                _set_color_if_changed(self._status_badge, XP_BAR)
        elif isinstance(riding_vid, str) and isinstance(vehicles, dict) and riding_vid in vehicles:
            veh = vehicles[riding_vid]
            _set_enabled_if_changed(self._status_badge, True)
            _set_bg_text(self._status_badge, tr(f"label.riding_{veh.kind}"))
            _set_color_if_changed(self._status_badge, STAMINA_BAR)
        else:
            _set_enabled_if_changed(self._status_badge, False)
            _set_bg_text(self._status_badge, "")

        # 컨텍스트 [F] 상호작용 프롬프트
        prompt = None
        if pos_valid:
            ni_fn = _safe_getattr(sim, "nearest_interactable", None)
            if callable(ni_fn):
                try:
                    prompt = ni_fn()
                except Exception:  # noqa: BLE001
                    prompt = None
        if prompt is not None:
            _set_enabled_if_changed(self._interact_txt, True)
            if getattr(prompt, "target_kind", None) == "vehicle":
                prompt_text = tr("label.interact_prompt_vehicle", hotkey=prompt.action_key, label=prompt.label)
            else:
                prompt_text = tr("label.interact_prompt", hotkey=prompt.action_key, label=prompt.label)
            _set_bg_text(self._interact_txt, prompt_text)
        else:
            _set_enabled_if_changed(self._interact_txt, False)
            _set_bg_text(self._interact_txt, "")

        # 체력(증표 제단 가호 포함 effective_max_hp), 스태미나, 허기, 경험치
        max_hp = _safe_effective_max_hp(sim, p)
        raw_hp = _safe_finite_float(_safe_getattr(p, "hp", None), float("nan"))
        cur_hp = max(0.0, raw_hp) if math.isfinite(raw_hp) else max_hp
        _set_scale_x_if_changed(self._hp_fill, 0.20 * max(0.0, min(1.0, cur_hp / max(1.0, max_hp))))
        _set_text_if_changed(self._hp_txt, f"{tr('label.hp')} {int(cur_hp)}/{int(max_hp)}")

        raw_max_st = _safe_finite_float(_safe_getattr(p, "max_stamina", 100.0), 100.0)
        max_st = raw_max_st if raw_max_st > 0.0 else 100.0
        cur_st = _safe_nonneg_finite(_safe_getattr(p, "stamina", 0.0), 0.0)
        _set_scale_x_if_changed(self._st_fill, 0.20 * max(0.0, min(1.0, cur_st / max(1.0, max_st))))
        _set_text_if_changed(self._st_txt, f"{tr('label.stamina')} {int(cur_st)}")

        raw_max_hg = _safe_finite_float(_safe_getattr(p, "max_hunger", 100.0), 100.0)
        max_hg = raw_max_hg if raw_max_hg > 0.0 else 100.0
        cur_hg = _safe_nonneg_finite(_safe_getattr(p, "hunger", 0.0), 0.0)
        _set_scale_x_if_changed(self._hg_fill, 0.20 * max(0.0, min(1.0, cur_hg / max(1.0, max_hg))))
        _set_text_if_changed(self._hg_txt, f"{tr('label.hunger')} {int(cur_hg)}")

        req_xp = max(1, xp_to_next_level(safe_lv))
        raw_xp = _safe_int_value(_safe_getattr(p, "xp", 0))
        cur_xp = max(0, raw_xp) if raw_xp is not None else 0
        _set_scale_x_if_changed(self._xp_fill, 0.20 * max(0.0, min(1.0, cur_xp / max(1, req_xp))))
        _set_text_if_changed(self._xp_txt, f"XP {cur_xp}/{req_xp}")

        raw_phase = _safe_getattr(_safe_getattr(clock, "phase", None), "value", "day")
        phase_val = raw_phase if raw_phase in ("day", "dusk", "night", "dawn") else "day"
        phase_str = tr(f"phase.{phase_val}")
        raw_day = _safe_int_value(_safe_getattr(clock, "day_number", 1))
        day_num = raw_day if raw_day is not None and raw_day >= 1 else 1
        _set_text_if_changed(self._day_txt, tr("label.day_phase", day=day_num, phase=phase_str))
        px_i, py_i, pz_i = (int(player_pos[0]), int(player_pos[1]), int(player_pos[2])) if player_pos is not None else (0, 0, 0)
        world = _safe_getattr(sim, "world", None)
        get_biome = _safe_getattr(world, "get_biome", None)
        if callable(get_biome):
            try:
                biome = get_biome(px_i, pz_i)
            except (AttributeError, TypeError, ValueError, OverflowError):
                biome = BiomeId.MEADOW_RIVER
        else:
            biome = BiomeId.MEADOW_RIVER
        if biome not in BIOMES:
            biome = BiomeId.MEADOW_RIVER
        _set_text_if_changed(self._biome_txt, tr(BIOMES[biome].name_key))
        _set_text_if_changed(self._coord_txt, f"X {px_i}  Y {py_i}  Z {pz_i}")

        build_mode = _safe_bool(_safe_getattr(p, "build_mode", False))
        _set_text_if_changed(self._build_badge, tr("label.build_on") if build_mode else tr("label.build_off"))
        _set_color_if_changed(self._build_badge, BORDER_GOLD if build_mode else TEXT_MUTED)

        # 스킬 쿨타임 및 스태미나 소모 상태 표시
        skill_cds = _safe_getattr(p, "skill_cooldowns", None)
        for sid, key_lbl, btn in self._skill_btns:
            sdef = SKILLS[sid]
            cd = _safe_nonneg_finite(skill_cds.get(sid, 0.0), 0.0) if isinstance(skill_cds, dict) else 0.0
            low_stamina = cur_st < sdef.stamina_cost
            ready = cd <= 0.0 and not low_stamina
            _set_color_if_changed(btn, SKILL_READY_BG if ready else SKILL_CD_BG)
            _set_text_color_if_changed(btn, TEXT_PRIMARY if ready else TEXT_DISABLED)
            if cd > 0.0:
                _set_text_if_changed(btn, f"[{key_lbl}] {cd:.1f}s")
            else:
                cost_str = tr("label.skill_cost", cost=int(sdef.stamina_cost))
                _set_text_if_changed(btn, f"[{key_lbl}] {_short_name(tr(sdef.name_key), 5)} · {cost_str}")

        # 핫바 갱신 및 활성 슬롯 전체 이름 표시
        for i in range(HOTBAR_SIZE):
            _set_color_if_changed(self._hotbar_bgs[i], BORDER_GOLD if i == p.active_hotbar else BORDER_PANEL)
            st = sim.inventory.hotbar[i]
            if st and st.item_id in ITEMS:
                idef = ITEMS[st.item_id]
                _set_color_if_changed(self._hotbar_swatches[i], color.hex(idef.color_hex))
                _set_text_if_changed(self._hotbar_texts[i], f"{_short_name(tr(idef.name_key), 4)} {st.quantity}")
            else:
                _set_color_if_changed(self._hotbar_swatches[i], color.clear)
                _set_text_if_changed(self._hotbar_texts[i], str(i + 1))

        active_st = sim.active_item_stack()
        if active_st is not None and active_st.item_id in ITEMS:
            _set_enabled_if_changed(self._active_item_txt, True)
            _set_bg_text(self._active_item_txt, tr(ITEMS[active_st.item_id].name_key))
        else:
            _set_enabled_if_changed(self._active_item_txt, False)
            _set_bg_text(self._active_item_txt, "")

        # 미니맵 (0.5초마다 또는 카메라 회전 >= 5° 시 즉시 갱신)
        self._minimap_timer -= dt_f
        cur_yaw = _safe_finite_float(_safe_getattr(self, "cam_yaw", 45.0), 45.0) % 360.0
        last_yaw = _safe_getattr(self, "_minimap_last_yaw", None)
        yaw_dirty = (
            last_yaw is not None
            and abs(((cur_yaw - float(last_yaw) + 180.0) % 360.0) - 180.0) >= 5.0
        )
        if self._minimap_timer <= 0.0 or yaw_dirty:
            self._minimap_timer = 0.5
            self._refresh_minimap(sim)

    def _refresh_minimap(self, sim: SimulationEngine) -> None:
        player_pos = _extract_valid_pos(_safe_getattr(_safe_getattr(sim, "player", None), "pos", None))
        if player_pos is None:
            return
        world = _safe_getattr(sim, "world", None)
        if world is None or _safe_getattr(world, "generator", None) is None:
            return
        cx, cz = int(player_pos[0]), int(player_pos[2])
        # 4블록 격자로 베이스 지형 중심을 양자화해 1블록 보행마다 1024컬럼 재빌드되는 스파이크를 차단
        qcx = (cx // 4) * 4
        qcz = (cz // 4) * 4
        min_ccx, max_ccx = (qcx - 50) // CHUNK_SIZE, (qcx + 50) // CHUNK_SIZE
        min_ccz, max_ccz = (qcz - 50) // CHUNK_SIZE, (qcz + 50) // CHUNK_SIZE

        # 플레이어 주변 청크의 유효 지형 수정 델타만 단일 패스로 추출·검증해 캐시 키와 베이스 지형에 반영
        valid_deltas: list[tuple[int, int, int, int]] = []
        raw_deltas = getattr(sim.world, "deltas", None)
        if isinstance(raw_deltas, dict):
            for ck, bucket in raw_deltas.items():
                if not bucket or not isinstance(bucket, dict):
                    continue
                parsed_ck = _parse_canonical_chunk_key(ck)
                if parsed_ck is None:
                    continue
                kcx, kcz = parsed_ck
                if min_ccx <= kcx <= max_ccx and min_ccz <= kcz <= max_ccz:
                    for pk, bid in bucket.items():
                        validated = _validate_minimap_delta_entry(kcx, kcz, pk, bid, qcx, qcz)
                        if validated is None:
                            continue
                        valid_deltas.append(validated)
        delta_fp = tuple(sorted(valid_deltas))

        seed_int = int(sim.meta.seed)
        cache_key = (qcx, qcz, seed_int, delta_fp)
        if self._minimap_base_img is None or self._minimap_cache_key != cache_key:
            base = Image.new("RGBA", (32, 32), MINIMAP_BG_RGBA)
            bpx = base.load()
            biome_palette = {bid: _hex_to_rgba(bdef.ground_color) for bid, bdef in BIOMES.items()}
            heights: dict[tuple[int, int], int] = {}
            get_cached_col = _safe_getattr(world, "get_cached_column", None)
            has_cached_col = callable(get_cached_col)
            col_cache = _safe_getattr(self, "_minimap_col_cache", None)
            if not isinstance(col_cache, dict):
                col_cache = {}
                self._minimap_col_cache = col_cache
            sample_col = world.generator.sample_column
            for my in range(32):
                wz = qcz + (16 - my) * 3
                for mx in range(32):
                    wx = qcx + (mx - 16) * 3
                    cached = get_cached_col(wx, wz) if has_cached_col else None
                    if cached is not None:
                        b, h = cached[0], cached[1]
                    else:
                        ck_col = (seed_int, wx, wz)
                        cached2 = col_cache.get(ck_col)
                        if cached2 is not None:
                            b, h = cached2
                        else:
                            b, h, _ = sample_col(wx, wz)
                            if len(col_cache) >= 4096:
                                col_cache.clear()
                            col_cache[ck_col] = (b, h)
                    heights[(mx, my)] = h
                    # generator.py 는 h < y <= SEA_LEVEL 에만 물을 생성하므로 h >= SEA_LEVEL 은 지면색으로 표기
                    if h < SEA_LEVEL:
                        bpx[mx, my] = MINIMAP_WATER_RGBA
                    else:
                        bpx[mx, my] = biome_palette.get(b, MINIMAP_BG_RGBA)

            top_solid: dict[tuple[int, int], tuple[int, int]] = {}
            dug_pixels: set[tuple[int, int]] = set()
            for wx, wy, wz, valid_bid in delta_fp:
                try:
                    block_id = BlockId(valid_bid)
                except (ValueError, TypeError):
                    continue
                mx = int(round((wx - qcx) / 3.0)) + 16
                my = 16 - int(round((wz - qcz) / 3.0))
                if not (0 <= mx < 32 and 0 <= my < 32):
                    continue
                h = heights.get((mx, my), SEA_LEVEL)
                surf_y = max(h, SEA_LEVEL)
                if block_id == BlockId.AIR:
                    if h >= SEA_LEVEL and wy == h:
                        dug_pixels.add((mx, my))
                elif block_id in BLOCKS and wy >= surf_y:
                    prev = top_solid.get((mx, my))
                    if prev is None or wy >= prev[0]:
                        top_solid[(mx, my)] = (wy, int(block_id))

            for (mx, my), (_, bid_int) in top_solid.items():
                bdef = BLOCKS.get(BlockId(bid_int))
                if bdef is not None:
                    rgb = bdef.base_color
                    bpx[mx, my] = (rgb[0], rgb[1], rgb[2], 255)
            for mx, my in dug_pixels:
                if (mx, my) not in top_solid and bpx[mx, my] != MINIMAP_WATER_RGBA:
                    r, g, b_val, a_val = bpx[mx, my]
                    bpx[mx, my] = (int(r * 0.72), int(g * 0.72), int(b_val * 0.72), a_val)

            self._minimap_base_img = base
            self._minimap_cache_key = cache_key

        img = self._minimap_img
        img.paste(self._minimap_base_img)
        px = img.load()

        def _plot(wx: float, wz: float, rgba: tuple[int, int, int, int], size: int = 1) -> None:
            if isinstance(wx, bool) or isinstance(wz, bool):
                return
            try:
                fx, fz = float(wx), float(wz)
            except (TypeError, ValueError, OverflowError):
                return
            if not (math.isfinite(fx) and math.isfinite(fz)):
                return
            dx_w, dz_w = fx - qcx, fz - qcz
            if not (math.isfinite(dx_w) and math.isfinite(dz_w)) or abs(dx_w) > 60.0 or abs(dz_w) > 60.0:
                return
            mx = int(round(dx_w / 3.0)) + 16
            my = 16 - int(round(dz_w / 3.0))
            for dy in range(size):
                for dx in range(size):
                    if 0 <= mx + dx < 32 and 0 <= my + dy < 32:
                        px[mx + dx, my + dy] = rgba

        # 구조물: 유적 보물 상자, 플레이어 보관함, 제작 시설, 증표 제단, 모닥불, 웨이포인트
        structures = _safe_getattr(sim, "structures", None)
        if isinstance(structures, dict):
            for st in structures.values():
                stype = _safe_getattr(st, "structure_type", None)
                sid = _safe_getattr(st, "struct_id", "")
                sdef = STRUCTURES.get(stype) if isinstance(stype, str) else None
                if isinstance(sid, str) and sid.startswith("loot_"):
                    _plot(st.x, st.z, MINIMAP_RUIN_LOOT_RGBA, 2)
                elif stype == "chest":
                    _plot(st.x, st.z, MINIMAP_CHEST_RGBA, 1)
                elif stype == "campfire":
                    _plot(st.x, st.z, MINIMAP_CAMPFIRE_RGBA, 2)
                elif stype == "waypoint_obelisk":
                    _plot(st.x, st.z, MINIMAP_WAYPOINT_RGBA, 2)
                elif sdef is not None and sdef.is_station:
                    _plot(st.x, st.z, MINIMAP_STATION_RGBA, 2)
                elif isinstance(stype, str) and stype.endswith("_pedestal"):
                    _plot(st.x, st.z, MINIMAP_PEDESTAL_RGBA, 2)

        # 탑승물 & 활성 부활 앵커 (모닥불과 구분되는 밝은 연두색)
        vehicles = _safe_getattr(sim, "vehicles", None)
        if isinstance(vehicles, dict):
            for veh in vehicles.values():
                vpos = _safe_getattr(veh, "pos", None)
                if vpos is not None:
                    _plot(vpos.x, vpos.z, MINIMAP_VEHICLE_RGBA, 2)
        anchor = _safe_getattr(_safe_getattr(sim, "player", None), "respawn_anchor", None)
        if anchor is not None:
            _plot(anchor.x, anchor.z, MINIMAP_ANCHOR_RGBA, 2)

        # 묘비, 몬스터, 보스
        gravestones = _safe_getattr(sim, "gravestones", None)
        if isinstance(gravestones, (list, tuple)):
            for g in gravestones:
                gpos = _safe_getattr(g, "pos", None)
                if gpos is not None:
                    _plot(gpos.x, gpos.z, MINIMAP_GRAVESTONE_RGBA, 2)
        monsters = _safe_getattr(sim, "monsters", None)
        if isinstance(monsters, (list, tuple, set, frozenset)):
            for mob in monsters:
                meid = _safe_getattr(mob, "enemy_id", None)
                edef = ENEMIES.get(meid) if isinstance(meid, str) else None
                if edef is None:
                    continue
                mpos = _safe_getattr(mob, "pos", None)
                if mpos is None:
                    continue
                if edef.is_boss:
                    _plot(mpos.x, mpos.z, MINIMAP_BOSS_RGBA, 2)
                else:
                    _plot(mpos.x, mpos.z, MINIMAP_ENEMY_RGBA, 1)

        # 플레이어 마커 + 현재 카메라 정면(cam_yaw) 시야 화살표 (IMP-F016)
        pmx = max(2, min(29, int(round((cx - qcx) / 3.0)) + 16))
        pmy = max(2, min(29, 16 - int(round((cz - qcz) / 3.0))))
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                px[pmx + dx, pmy + dy] = MINIMAP_PLAYER_RGBA
        cur_yaw = _safe_finite_float(_safe_getattr(self, "cam_yaw", 45.0), 45.0) % 360.0
        self._minimap_last_yaw = cur_yaw
        yaw_rad = math.radians(cur_yaw)
        fx_dir = math.sin(yaw_rad)
        fz_dir = math.cos(yaw_rad)
        # 북쪽(+Z)은 미니맵 -Y, 동쪽(+X)은 미니맵 +X (3x3 플레이어 마커 내부 3픽셀 화살촉으로 주변 지형 델타 보존)
        adx = int(round(fx_dir))
        ady = -int(round(fz_dir))
        arrow_pts: list[tuple[int, int]] = [(pmx + adx, pmy + ady)]
        if adx != 0 and ady != 0:
            arrow_pts.append((pmx + adx, pmy))
            arrow_pts.append((pmx, pmy + ady))
        elif adx != 0:
            arrow_pts.append((pmx, pmy - 1))
            arrow_pts.append((pmx, pmy + 1))
        elif ady != 0:
            arrow_pts.append((pmx - 1, pmy))
            arrow_pts.append((pmx + 1, pmy))
        for ax, ay in arrow_pts:
            if (ax, ay) != (pmx, pmy) and 0 <= ax < 32 and 0 <= ay < 32:
                px[ax, ay] = MINIMAP_ARROW_RGBA

        if getattr(self, "_minimap_tex", None) is not None:
            self._minimap_tex._cached_image = img
            self._minimap_tex.apply()

        # 고대 수정지대 방향 안내 (해당 바이옴 외부일 때만 표시)
        crystal_dir = sim.nearest_biome_direction(BiomeId.ANCIENT_CRYSTAL)
        if crystal_dir is not None and crystal_dir[2] > 0.0:
            dir_lbl = _cardinal_dir(crystal_dir[0], crystal_dir[1])
            _set_enabled_if_changed(self._minimap_biome_hint_txt, True)
            _set_bg_text(self._minimap_biome_hint_txt, tr("label.compass_crystal_hint", dir=dir_lbl, dist=int(round(crystal_dir[2]))))
        else:
            _set_enabled_if_changed(self._minimap_biome_hint_txt, False)
            _set_bg_text(self._minimap_biome_hint_txt, "")
