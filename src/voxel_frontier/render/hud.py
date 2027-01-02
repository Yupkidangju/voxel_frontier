"""한국어 UI/HUD·메뉴·인벤토리·제작·보관함·미니맵 렌더러.

Spec: designs.md §3, §4
"""

from __future__ import annotations

import inspect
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
    EQUIP_SLOTS,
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
    DEFAULT_EQUIPPED_SKILLS,
    DEFAULT_UNLOCKED_SKILLS,
    ENEMIES,
    ITEMS,
    MAX_UPGRADE_LEVEL,
    MILESTONES,
    RECIPES,
    SET_BONUSES,
    SKILLS,
    STATUS_EFFECTS,
    STRUCTURES,
    tr,
)
from voxel_frontier.game import inventory as _inv_mod
from voxel_frontier.game.entities import xp_to_next_level
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render.atlas import build_vignette_image
from voxel_frontier.render.icon_loader import (
    apply_icon_to_entity,
    craft_cat_icon_id,
    filter_icon_id,
    get_icon_texture,
    has_icon,
    item_icon_id,
    make_icon_quad,
    milestone_icon_id,
    set_icon_id,
    skill_icon_id,
    slot_icon_id,
    status_icon_id,
    ui_icon_id,
)
from voxel_frontier.render.ui_theme import (
    ACCENT_CRAFT,
    ACCENT_DANGER,
    ACCENT_INFO,
    ACCENT_INN,
    ACCENT_PORTAL,
    ACCENT_SUCCESS,
    ACCENT_WARNING,
    BAR_TRACK,
    BG_BANNER_RAID,
    BG_DEAD_OVERLAY,
    BG_MODAL_DIM,
    BG_PANEL,
    BG_PANEL_DARK,
    BG_SAFE_ZONE,
    BG_TOOLTIP,
    BORDER_GOLD,
    BORDER_PANEL,
    BORDER_SAFE_ZONE,
    BOSS_BAR_MID,
    BOSS_BAR_P1,
    BOSS_BAR_P2,
    BOSS_BAR_RARE,
    BTN_DEFAULT,
    BTN_DISABLED,
    GOLD_COLOR,
    HOTBAR_HOVER_RGBA,
    HP_BAR,
    HUNGER_BAR,
    HURT_FLASH_RGB,
    MINIMAP_ANCHOR_RGBA,
    MINIMAP_ARROW_RGBA,
    MINIMAP_BG_RGBA,
    MINIMAP_BOSS_RGBA,
    MINIMAP_BRIDGE_RGBA,
    MINIMAP_CAMPFIRE_RGBA,
    MINIMAP_CHEST_RGBA,
    MINIMAP_CITY_RGBA,
    MINIMAP_ELITE_CAMP_RGBA,
    MINIMAP_ENEMY_RGBA,
    MINIMAP_GRAVESTONE_RGBA,
    MINIMAP_INN_RGBA,
    MINIMAP_PEDESTAL_RGBA,
    MINIMAP_PLAYER_RGBA,
    MINIMAP_PORTAL_RGBA,
    MINIMAP_RARE_BOSS_ALT_RGBA,
    MINIMAP_RARE_BOSS_RGBA,
    MINIMAP_ROAD_RGBA,
    MINIMAP_RUIN_LOOT_RGBA,
    MINIMAP_STATION_RGBA,
    MINIMAP_VEHICLE_RGBA,
    MINIMAP_VILLAGE_RGBA,
    MINIMAP_WATER_RGBA,
    MINIMAP_WAYPOINT_RGBA,
    SKILL_CD_BG,
    SKILL_CD_BORDER,
    SKILL_CD_TEXT,
    SKILL_READY_BG,
    SKILL_READY_BORDER,
    SLOT_BG,
    STAMINA_BAR,
    STATUS_NEG_BG,
    STATUS_POS_BG,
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


_CRAFT_CATEGORIES: tuple[str, ...] = (
    "all",
    "basic",
    "station",
    "build",
    "smelt",
    "smithy",
    "loom",
    "cook",
    "alchemy",
    "rune",
    "gear",
)
_SKILL_HOTKEYS: tuple[str, ...] = ("R", "V", "C", "X")
_SKILL_SLOTS: tuple[tuple[str, str], ...] = (
    ("whirlwind", "R"),
    ("ground_slam", "V"),
    ("vital_surge", "C"),
    ("", "X"),
)
_EQ_KEYS: tuple[str, ...] = ("weapon", "tool", "body")
_EQ_EXTRA_KEYS: tuple[str, ...] = ("offhand", "head", "boots", "accessory")
_ITEM_FILTER_CATEGORIES: tuple[str, ...] = ("all", "gear", "resource", "consumable")
_WORLD_PER_PAGE = 5
_WAYPOINT_PER_PAGE = 6
_CRAFT_PER_PAGE = 8
_SHOP_PER_PAGE = 6
_PORTAL_PER_PAGE = 6
_BP_PER_PAGE = 27
_CHEST_PER_PAGE = 18
_SKILLS_PER_PAGE = 6
_SHOP_MAX_SELL_QTY = 999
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

_STATUS_ICON_POOL_SIZE = 9
_PHASE_ICON_IDS: dict[str, str] = {
    "day": "phase_day",
    "dusk": "phase_dusk",
    "night": "phase_night",
    "dawn": "phase_dawn",
}
# Cached identity-stable colors for icon_loader._set_color_if_changed (`is not`)
_ICON_WHITE = color.white if hasattr(color, "white") else color.rgba(1.0, 1.0, 1.0, 1.0)
_ICON_CLEAR = color.clear if hasattr(color, "clear") else color.rgba(0.0, 0.0, 0.0, 0.0)
_ICON_DIM_COLOR = color.rgba(0.45, 0.45, 0.45, 0.85)
_ICON_LOCKED_COLOR = color.rgba(0.35, 0.35, 0.35, 0.72)
_ICON_SLOT_EMPTY_TINT = color.rgba(0.75, 0.78, 0.85, 0.72)

_VALID_MINIMAP_BLOCK_IDS: frozenset[int] = frozenset(int(b) for b in BLOCKS)
_CANON_INT_RE = re.compile(r"\A-?(?:0|[1-9][0-9]*)\Z")
_MAX_CANON_INT_LEN = 300


def _eq_slot_label(slot_key: str) -> str:
    """7개 장비 슬롯의 정적 한국어 라벨을 반환한다."""
    if slot_key == "weapon":
        return tr("label.eq_weapon")
    if slot_key == "offhand":
        return tr("label.eq_offhand")
    if slot_key == "tool":
        return tr("label.eq_tool")
    if slot_key == "head":
        return tr("label.eq_head")
    if slot_key == "body":
        return tr("label.eq_body")
    if slot_key == "boots":
        return tr("label.eq_boots")
    if slot_key == "accessory":
        return tr("label.eq_accessory")
    return tr("label.eq_armor")


def _filter_btn_label(cat: str) -> str:
    """가방·상점 카테고리 필터 버튼의 정적 한국어 라벨을 반환한다."""
    if cat == "gear":
        return tr("btn.filter_gear")
    if cat == "resource":
        return tr("btn.filter_resource")
    if cat == "consumable":
        return tr("btn.filter_consumable")
    return tr("btn.filter_all")


def _status_label(status_id: str) -> str:
    """9종 상태이상 ID의 정적 한국어 라벨을 반환한다."""
    if status_id == "bleed":
        return tr("label.status_bleed")
    if status_id == "burn":
        return tr("label.status_burn")
    if status_id == "chill":
        return tr("label.status_chill")
    if status_id == "freeze":
        return tr("label.status_freeze")
    if status_id == "poison":
        return tr("label.status_poison")
    if status_id == "stun":
        return tr("label.status_stun")
    if status_id == "shield":
        return tr("label.status_shield")
    if status_id == "haste":
        return tr("label.status_haste")
    if status_id == "armor_break":
        return tr("label.status_armor_break")
    return status_id


def _classify_item_category_fallback(idef: object) -> str:
    """inventory.classify_item_category와 동일한 3분류(gear/consumable/resource) 폴백."""
    kind = str(_safe_getattr(idef, "kind", "") or "")
    equip_slot = _safe_getattr(idef, "equip_slot", None)
    if (
        kind.startswith(("weapon_", "tool_"))
        or kind in ("armor", "offhand", "head", "body", "boots", "accessory")
        or equip_slot is not None
    ):
        return "gear"
    if kind in ("food", "potion", "consumable"):
        return "consumable"
    return "resource"


def _item_matches_filter(item_id: str, category: str) -> bool:
    """아이템 ID가 가방/상점 필터 카테고리(all/gear/resource/consumable)에 속하는지 판별한다."""
    if not isinstance(category, str):
        return True
    cat = category.strip().lower()
    if not cat or cat == "all":
        return True
    if not isinstance(item_id, str):
        return False
    idef = ITEMS.get(item_id)
    if idef is None:
        return False
    classify_fn = getattr(_inv_mod, "classify_item_category", None)
    if callable(classify_fn):
        try:
            item_cat = classify_fn(idef)
        except Exception:  # noqa: BLE001
            item_cat = _classify_item_category_fallback(idef)
    else:
        item_cat = _classify_item_category_fallback(idef)
    if cat in ("gear", "equipment"):
        return item_cat == "gear"
    if cat in ("consumable", "consumables"):
        return item_cat == "consumable"
    if cat in ("resource", "material", "materials"):
        return item_cat == "resource"
    return item_cat == cat


def _resolve_set_display_name(sim: object, set_id: str) -> str:
    """장착 중인 세트 아이템의 한국어 첫 단어로 세트명을 표시한다."""
    inv = _safe_getattr(sim, "inventory", None)
    eq = _safe_getattr(inv, "equipment", None)
    if isinstance(eq, dict):
        for st in eq.values():
            iid = _safe_getattr(st, "item_id", None) if st is not None else None
            idef = ITEMS.get(iid) if isinstance(iid, str) else None
            if idef is not None and getattr(idef, "set_id", None) == set_id:
                parts = tr(idef.name_key).split()
                if parts:
                    return parts[0]
    return set_id


def _short_name(name: str, max_len: int = 5) -> str:
    clean = name.replace(" ", "")
    return clean[:max_len]


def _est_text_em(text: str) -> float:
    """Panda3D TextNode.calcWidth(NotoSansCJK) 기준의 순수 파이썬 문자열 폭(em) 근사치."""
    total = 0.0
    for ch in text:
        code = ord(ch)
        if code < 128:
            if ch == " ":
                total += 0.25
            elif ch in ",.":
                total += 0.28
            elif ch in "()[]":
                total += 0.34
            elif ch == "/":
                total += 0.39
            else:
                total += 0.56
        elif ch == "×":
            total += 1.00
        else:
            total += 0.93
    return total


def _format_recipe_header(
    out_name: str,
    out_qty: int,
    st_tag: str,
    ing_items: list[tuple[str, int, int]],
    *,
    max_em: float = 35.0,
) -> str:
    """레시피 헤더가 [상세] 버튼(x=0.5175)을 침범하지 않도록 필요 시에만 재료명을 점진 축약한다."""
    prefix = f"{out_name}×{out_qty} {st_tag} ("
    full_ings = ", ".join(f"{name} {have}/{need}" for name, have, need in ing_items)
    candidate = f"{prefix}{full_ings})"
    if _est_text_em(candidate) <= max_em:
        return candidate
    for max_len in (3, 2):
        short_ings = ", ".join(f"{_short_name(name, max_len)} {have}/{need}" for name, have, need in ing_items)
        candidate = f"{prefix}{short_ings})"
        if _est_text_em(candidate) <= max_em:
            return candidate
    compact_ings = ", ".join(f"{_short_name(name, 2)} {have}/{need}" for name, have, need in ing_items)
    avail = max(4.0, max_em - _est_text_em(prefix) - _est_text_em("...)"))
    acc: list[str] = []
    used = 0.0
    for ch in compact_ings:
        cw = _est_text_em(ch)
        if used + cw > avail:
            break
        acc.append(ch)
        used += cw
    return f"{prefix}{''.join(acc).rstrip(' ,/')}...)"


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


_MAX_HUD_GOLD = 1_000_000_000
_MAX_HUD_INT = 1_000_000_000


def _safe_int_value(val: object, *, lo: int = -_MAX_HUD_INT, hi: int = _MAX_HUD_INT) -> int | None:
    """선택적 정수 필드를 bool/bytes/실수문자열/NaN/Inf/거대정수 오류 없이 안전하게 변환한다."""
    if val is None or isinstance(val, (bool, bytes, bytearray)):
        return None
    if isinstance(val, int):
        return max(lo, min(hi, val))
    if isinstance(val, float):
        if not math.isfinite(val):
            return None
        if val <= float(lo):
            return lo
        if val >= float(hi):
            return hi
        return max(lo, min(hi, int(val)))
    try:
        ival = int(val)
    except (TypeError, ValueError, OverflowError):
        return None
    return max(lo, min(hi, ival))


def _safe_clamped_int(
    val: object,
    default: int = 0,
    *,
    lo: int = -_MAX_HUD_INT,
    hi: int = _MAX_HUD_INT,
) -> int:
    """임의 입력을 예외 없이 [lo, hi] 범위의 정수로 변환한다."""
    parsed = _safe_int_value(val, lo=lo, hi=hi)
    return parsed if parsed is not None else default


def _safe_pct_int(
    val: object,
    *,
    base: float = 0.0,
    lo: float = 0.0,
    hi: float = 100.0,
) -> int:
    """비율 값을 안전하게 [lo, hi]로 클램프한 뒤 백분율 정수로 변환한다."""
    fval = _safe_finite_float(val, 0.0)
    clamped = max(lo, min(hi, base + max(-hi, min(hi, fval))))
    return int(round(clamped * 100.0))


def _safe_gold_value(val: object) -> int:
    """플레이어 골드 값을 엄격히 검증·상한 클램프한다 (str·bytes·bool·비유한·음수·초과 차단)."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return 0
    if isinstance(val, float):
        if not math.isfinite(val) or val <= 0.0:
            return 0
        if val >= float(_MAX_HUD_GOLD):
            return _MAX_HUD_GOLD
        try:
            return max(0, min(_MAX_HUD_GOLD, int(val)))
        except (ValueError, OverflowError):
            return 0
    return max(0, min(_MAX_HUD_GOLD, val))


def _click_kw(cb: object) -> dict[str, object]:
    """실제 Ursina 8.x Button(on_click=None) TypeError를 방지하기 위해 호출 가능 시에만 on_click을 전달한다."""
    return {"on_click": cb} if callable(cb) else {}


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


def _safe_effective_max_stamina(sim: object, player: object) -> float:
    """sim.effective_max_stamina() 호출·반환 오염 시 예외 없이 양의 유한 최대 스태미나를 반환한다."""
    eff_max_fn = _safe_getattr(sim, "effective_max_stamina", None)
    raw: object = None
    if callable(eff_max_fn):
        try:
            raw = eff_max_fn()
        except Exception:  # noqa: BLE001
            raw = _safe_getattr(player, "max_stamina", 100.0)
    else:
        raw = _safe_getattr(player, "max_stamina", 100.0)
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


def _toast_alpha(remaining: object, total_dur: object) -> float:
    """토스트 남은 시간에 따른 연속 알파 페이드 비율을 계산한다."""
    rem_f = _safe_finite_float(remaining, float("nan"))
    dur_f = _safe_finite_float(total_dur, float("nan"))
    if not (math.isfinite(rem_f) and math.isfinite(dur_f)):
        return 0.0
    safe_dur = max(0.05, min(dur_f, 1e9))
    fade_window = max(0.01, min(safe_dur * 0.4, 0.8))
    if rem_f >= fade_window:
        return 1.0
    return max(0.0, min(1.0, rem_f / fade_window))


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
    iid = _safe_getattr(st, "item_id", None) if st is not None else None
    idef = ITEMS.get(iid) if isinstance(iid, str) else None
    if idef is None:
        return "", BG_PANEL_DARK
    qty = _safe_int_value(_safe_getattr(st, "quantity", 0), lo=0, hi=_MAX_HUD_INT) or 0
    return f"{_short_name(tr(idef.name_key), 3)}\n{qty}", hex_color(idef.color_hex, 0.35)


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


def _format_play_time(seconds: object) -> str:
    total = _safe_clamped_int(_safe_nonneg_finite(seconds, 0.0), 0, lo=0)
    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60
    if hours > 0:
        return tr("label.play_time_hour", h=hours, m=minutes)
    return tr("label.play_time_min", m=minutes, s=secs)


def _cardinal_dir(dx: object, dz: object) -> str:
    """월드 XZ 방향 벡터를 8방위 한글 라벨로 변환한다 (+Z가 미니맵 상단 북쪽)."""
    fdx = _safe_finite_float(dx, float("nan"))
    fdz = _safe_finite_float(dz, float("nan"))
    if not (math.isfinite(fdx) and math.isfinite(fdz)):
        return tr("label.dir_n")
    angle = math.degrees(math.atan2(fdx, fdz)) % 360.0
    if not math.isfinite(angle):
        return tr("label.dir_n")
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


def _upgrade_delta_label(stat_delta_key: object, val: object) -> str:
    safe_val = max(-float(_MAX_HUD_INT), min(float(_MAX_HUD_INT), _safe_finite_float(val, 0.0)))
    if stat_delta_key == "atk":
        return tr("label.stat_atk", val=int(round(safe_val)))
    if stat_delta_key == "def":
        return tr("label.stat_def", val=int(round(safe_val)))
    if stat_delta_key == "tool_power":
        return tr("label.stat_tool_power", val=safe_val)
    return ""


def _clamp_vol(vol: object) -> float:
    clamped = max(0.0, min(1.0, _safe_finite_float(vol, 1.0)))
    return max(0.0, min(1.0, round(clamped * 100.0) / 100.0))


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


def _settlement_kind_label(kind: object) -> str:
    """거점 종류 코드를 정적 한국어 i18n 라벨로 변환한다."""
    if kind == "city":
        return tr("label.settlement_city")
    if kind == "village":
        return tr("label.settlement_village")
    return tr("label.settlement_inn")


def _resolve_settlement_name(sim: object, default_kind: str = "city") -> str:
    """활성 거점 ID 또는 현재 안전지대에서 거점 이름을 안전하게 조회한다."""
    active_sid = _safe_getattr(sim, "active_settlement_id", None)
    world = _safe_getattr(sim, "world", None)
    plan = _safe_getattr(world, "settlement_plan", None)
    by_id = _safe_getattr(plan, "settlement_by_id", None)
    if isinstance(active_sid, str) and isinstance(by_id, dict) and active_sid in by_id:
        rec = by_id[active_sid]
        rec_name = _safe_getattr(rec, "name", None)
        if isinstance(rec_name, str) and rec_name:
            return rec_name
    for fn_name in ("current_settlement", "safe_zone_at"):
        fn = _safe_getattr(sim, fn_name, None)
        if callable(fn):
            try:
                rec = fn()
            except Exception:  # noqa: BLE001
                rec = None
            rec_name = _safe_getattr(rec, "name", None)
            if isinstance(rec_name, str) and rec_name:
                return rec_name
    return _settlement_kind_label(default_kind)


def _collect_sellable_inventory(sim: object) -> list[tuple[str, int, int]]:
    """핫바·배낭의 판매 가능 아이템(장비 슬롯 및 보호 아이템 제외)을 집계한다."""
    inv = _safe_getattr(sim, "inventory", None)
    if inv is None:
        return []
    sell_price_fn = _safe_getattr(sim, "shop_sell_price", None)
    if not callable(sell_price_fn):
        return []
    counts: dict[str, int] = {}
    for container_name in ("hotbar", "backpack"):
        slots = _safe_getattr(inv, container_name, None)
        if not isinstance(slots, (list, tuple)):
            continue
        for st in slots:
            if st is None:
                continue
            iid = _safe_getattr(st, "item_id", None)
            qty = _safe_int_value(_safe_getattr(st, "quantity", 0))
            if not isinstance(iid, str) or iid not in ITEMS or qty is None or qty <= 0:
                continue
            counts[iid] = counts.get(iid, 0) + qty
    rows: list[tuple[str, int, int]] = []
    for iid, owned in counts.items():
        try:
            raw_price = sell_price_fn(iid)
        except Exception:  # noqa: BLE001
            raw_price = 0
        unit_price = _safe_int_value(raw_price)
        if unit_price is not None and unit_price > 0:
            rows.append((iid, owned, unit_price))
    rows.sort(key=lambda r: (-r[2], r[0]))
    return rows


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
        on_shop_buy: Callable[[str, int], None] | None = None,
        on_shop_sell: Callable[[str, int], None] | None = None,
        on_portal_travel: Callable[[str], None] | None = None,
        on_inn_rest: Callable[..., None] | None = None,
        on_sort_backpack: Callable[[], None] | None = None,
        on_consolidate_backpack: Callable[[], None] | None = None,
        on_equip_skill: Callable[[int, str], None] | None = None,
        on_unequip_skill: Callable[[int], None] | None = None,
        on_open_skills: Callable[[], None] | None = None,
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
        self.on_shop_buy = on_shop_buy
        self.on_shop_sell = on_shop_sell
        self.on_portal_travel = on_portal_travel
        self.on_inn_rest = on_inn_rest
        self.on_sort_backpack = on_sort_backpack
        self.on_consolidate_backpack = on_consolidate_backpack
        self.on_equip_skill = on_equip_skill
        self.on_unequip_skill = on_unequip_skill
        self.on_open_skills = on_open_skills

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
        self._craft_station_only = False
        self._craft_search_query = ""
        self._craft_search_field: InputField | None = None
        self._craft_search_apply: Callable[[], None] | None = None
        self._backpack_page = 0
        self._backpack_filter = "all"
        self._storage_chest_page = 0
        self._storage_bp_page = 0
        self._shop_tab = "buy"
        self._shop_category = "all"
        self._shop_page = 0
        self._portal_page = 0
        self._skills_page = 0
        self._skills_selected_slot = 0
        self._skill_slot_ids: list[str] = [sid for sid, _ in _SKILL_SLOTS]
        self._hotbar_icon_ids: list[str | None] = [None] * HOTBAR_SIZE
        self._skill_icon_states: list[tuple[str, bool] | None] = [None] * len(_SKILL_SLOTS)
        self._status_icon_states: list[tuple[str, str, bool] | None] = [None] * _STATUS_ICON_POOL_SIZE
        self._last_phase_icon_id: str | None = None
        self._selected_info_id: str | None = None
        self._milestones_open = False
        self._victory_open = False
        self._keybinds_open = False
        self._skills_open = False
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
            self._craft_search_field = None
            self._craft_search_apply = None
        children = getattr(parent, "children", None)
        if children is None:
            return
        for child in list(children):
            destroy(child)

    def _reset_modal_flags(self) -> None:
        self._milestones_open = False
        self._victory_open = False
        self._keybinds_open = False
        self._skills_open = False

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
        self._craft_station_only = False
        self._craft_search_query = ""
        self._craft_search_field = None
        self._craft_search_apply = None
        self._backpack_page = 0
        self._backpack_filter = "all"
        self._storage_chest_page = 0
        self._storage_bp_page = 0
        self._shop_tab = "buy"
        self._shop_category = "all"
        self._shop_page = 0
        self._portal_page = 0
        self._skills_page = 0
        self._skills_selected_slot = 0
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
        road_cache = getattr(self, "_minimap_road_cache", None)
        if isinstance(road_cache, dict):
            road_cache.clear()
        self._last_sim = None

    def flash_hurt(self) -> None:
        self._hurt_flash_timer = 0.25
        hurt_flash = getattr(self, "_hurt_flash", None)
        if hurt_flash is not None:
            hurt_flash.enabled = True

    def _sync_minimap_labels(self) -> None:
        settlement_hint = getattr(self, "_minimap_settlement_hint_txt", None)
        if self._minimap_expanded:
            self._minimap_north_txt.position = (0.68, 0.295, -0.015)
            self._minimap_biome_hint_txt.position = (0.68, -0.012, 0.0)
            if settlement_hint is not None:
                settlement_hint.position = (0.68, -0.044, 0.0)
        else:
            self._minimap_north_txt.position = (0.76, 0.305, -0.015)
            self._minimap_biome_hint_txt.position = (0.76, 0.138, 0.0)
            if settlement_hint is not None:
                settlement_hint.position = (0.76, 0.106, 0.0)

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

        def make_bar(y: float, bar_col, icon_name: str) -> tuple[Entity, Text]:
            make_icon_quad(
                self.play_root,
                ui_icon_id(icon_name),
                scale=(0.020, 0.020),
                position=(-0.836, y, -0.002),
                tint=_ICON_WHITE,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            Entity(parent=self.play_root, model="quad", scale=(0.20, 0.020), position=(-0.59, y, 0.005), color=BAR_TRACK)
            fill = Entity(parent=self.play_root, model="quad", scale=(0.20, 0.020), position=(-0.69, y, 0.002), origin=(-0.5, 0), color=bar_col)
            txt = Text(parent=self.play_root, text="", position=(-0.820, y + 0.011), scale=0.56, color=TEXT_PRIMARY)
            return fill, txt

        self._hp_fill, self._hp_txt = make_bar(0.405, HP_BAR, "hp")
        self._st_fill, self._st_txt = make_bar(0.365, STAMINA_BAR, "stamina")
        self._hg_fill, self._hg_txt = make_bar(0.325, HUNGER_BAR, "hunger")
        self._xp_fill, self._xp_txt = make_bar(0.285, XP_BAR, "xp")
        make_icon_quad(
            self.play_root,
            ui_icon_id("gold"),
            scale=(0.020, 0.020),
            position=(-0.836, 0.256, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        self._gold_txt = Text(
            parent=self.play_root,
            text=tr("label.gold_amount", gold=0),
            position=(-0.820, 0.262, 0.0),
            scale=0.64,
            color=GOLD_COLOR,
        )

        # 좌상단 보스/마일스톤 추적 & 가호 요약 배지
        _make_panel(self.play_root, (0.38, 0.082), (-0.66, 0.185), bg=BG_PANEL_DARK)
        self._tracker_txt = Text(parent=self.play_root, text="", position=(-0.835, 0.208), scale=0.68, color=BORDER_GOLD)
        self._aura_txt = Text(parent=self.play_root, text="", position=(-0.835, 0.168), scale=0.58, color=ACCENT_INFO)

        # 분리된 공격/이속 버프 배지 + 활성 상태이상 바 + 9슬롯 상태이상 아이콘 풀
        self._buff_atk_icon = make_icon_quad(
            self.play_root,
            ui_icon_id("atk"),
            scale=(0.022, 0.022),
            position=(-0.832, 0.115, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            enabled=False,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        self._buff_atk_txt = Text(parent=self.play_root, text="", position=(-0.812, 0.122), scale=0.62, color=ACCENT_WARNING, background=True)
        self._buff_atk_txt.enabled = False
        self._buff_spd_icon = make_icon_quad(
            self.play_root,
            ui_icon_id("move_speed"),
            scale=(0.022, 0.022),
            position=(-0.832, 0.081, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            enabled=False,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        self._buff_spd_txt = Text(parent=self.play_root, text="", position=(-0.812, 0.088), scale=0.62, color=STAMINA_BAR, background=True)
        self._buff_spd_txt.enabled = False
        self._status_effect_txt = Text(parent=self.play_root, text="", position=(-0.835, 0.052), scale=0.58, color=ACCENT_WARNING, background=True)
        self._status_effect_txt.enabled = False
        self._status_icon_bgs: list[Entity] = []
        self._status_icons: list[Entity] = []
        self._status_badge_txts: list[Text] = []
        self._status_icon_states = [None] * _STATUS_ICON_POOL_SIZE
        for sidx in range(_STATUS_ICON_POOL_SIZE):
            sx = -0.830 + sidx * 0.048
            sbg = Entity(
                parent=self.play_root,
                model="quad",
                scale=(0.038, 0.038),
                position=(sx, -0.002, 0.002),
                color=STATUS_NEG_BG,
                enabled=False,
            )
            sico = make_icon_quad(
                self.play_root,
                None,
                scale=(0.032, 0.032),
                position=(sx, -0.002, -0.002),
                empty_color=_ICON_CLEAR,
                enabled=False,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            sbadge = Text(
                parent=self.play_root,
                text="",
                position=(sx, -0.032, -0.003),
                origin=(0, 0),
                scale=0.54,
                color=TEXT_PRIMARY,
                enabled=False,
            )
            self._status_icon_bgs.append(sbg)
            self._status_icons.append(sico)
            self._status_badge_txts.append(sbadge)

        # 상단 중앙 보스 HP 바
        self._boss_root = Entity(parent=self.play_root, enabled=False)
        _make_panel(self._boss_root, (0.64, 0.072), (0, 0.435), bg=BG_PANEL_DARK, border=ACCENT_DANGER)
        self._boss_icon = make_icon_quad(
            self._boss_root,
            ui_icon_id("boss"),
            scale=(0.030, 0.030),
            position=(-0.295, 0.448, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        self._boss_name_txt = Text(parent=self._boss_root, text="", position=(0, 0.452), origin=(0, 0), scale=0.78, color=BORDER_GOLD)
        Entity(parent=self._boss_root, model="quad", scale=(0.56, 0.022), position=(0, 0.418, 0.005), color=BAR_TRACK)
        self._boss_hp_fill = Entity(parent=self._boss_root, model="quad", scale=(0.56, 0.022), position=(-0.28, 0.418, 0.002), origin=(-0.5, 0), color=BOSS_BAR_P1)

        # 상단 중앙 야간 습격 지속 배너
        self._raid_root = Entity(parent=self.play_root, enabled=False)
        _make_panel(self._raid_root, (0.54, 0.042), (0, 0.365), bg=BG_BANNER_RAID, border=ACCENT_DANGER)
        self._raid_icon = make_icon_quad(
            self._raid_root,
            ui_icon_id("raid"),
            scale=(0.026, 0.026),
            position=(-0.245, 0.365, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        self._raid_txt = Text(parent=self._raid_root, text="", position=(0, 0.365), origin=(0, 0), scale=0.72, color=TEXT_PRIMARY)

        # 상단 중앙 안전지대 배지 (보스전 미활성 시 거점 안전지대 내부에서 표시)
        self._safe_zone_root = Entity(parent=self.play_root, enabled=False)
        _make_panel(self._safe_zone_root, (0.46, 0.042), (0, 0.435), bg=BG_SAFE_ZONE, border=BORDER_SAFE_ZONE)
        self._safe_zone_icon = make_icon_quad(
            self._safe_zone_root,
            ui_icon_id("safe_zone"),
            scale=(0.026, 0.026),
            position=(-0.205, 0.435, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        self._safe_zone_txt = Text(
            parent=self._safe_zone_root,
            text="",
            position=(0, 0.435, 0.0),
            origin=(0, 0),
            scale=0.72,
            color=TEXT_PRIMARY,
        )

        # 중앙 하단 채굴 게이지, 상태 배지, [F] 상호작용 프롬프트
        self._mine_root = Entity(parent=self.play_root, enabled=False)
        Entity(parent=self._mine_root, model="quad", scale=(0.24, 0.018), position=(0, -0.132, 0.006), color=BAR_TRACK)
        self._mine_fill = Entity(parent=self._mine_root, model="quad", scale=(0.24, 0.014), position=(-0.12, -0.132, 0.002), origin=(-0.5, 0), color=BORDER_GOLD)

        self._status_badge = Text(parent=self.play_root, text="", position=(0, -0.158), origin=(0, 0), scale=0.80, color=BORDER_GOLD, background=True)
        self._status_badge.enabled = False

        self._interact_txt = Text(parent=self.play_root, text="", position=(0, -0.196), origin=(0, 0), scale=0.78, color=ACCENT_INFO, background=True)
        self._interact_txt.enabled = False

        # 우상단 정보 카드 + 미니맵 + 나침반/수정지대 방향 힌트
        _make_panel(self.play_root, (0.32, 0.12), (0.69, 0.405))
        self._phase_icon = make_icon_quad(
            self.play_root,
            ui_icon_id("phase_day"),
            scale=(0.026, 0.026),
            position=(0.548, 0.432, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        self._last_phase_icon_id = "phase_day" if getattr(self._phase_icon, "texture", None) is not None else None
        self._day_txt = Text(parent=self.play_root, text="", position=(0.568, 0.44), scale=0.88, color=TEXT_PRIMARY)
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
        self._minimap_settlement_hint_txt = Text(
            parent=self.play_root,
            text="",
            position=(0.76, 0.106, 0.0),
            origin=(0, 0),
            scale=0.60,
            color=BORDER_SAFE_ZONE,
            background=True,
        )
        self._minimap_settlement_hint_txt.enabled = False

        # 클릭 가능한 액티브 스킬 4슬롯 (R/V/C/X)
        self._skill_btns: list[tuple[str, str, Button]] = []
        self._skill_btn_borders: list[Entity] = []
        self._skill_icon_bgs: list[Entity] = []
        self._skill_icons: list[Entity] = []
        self._skill_slot_ids = [sid for sid, _ in _SKILL_SLOTS]
        self._skill_icon_states = []
        for i, (sid, key_lbl) in enumerate(_SKILL_SLOTS):
            x = -0.414 + i * 0.276
            sdef = SKILLS.get(sid) if sid else None
            if sdef is not None:
                cost_str = tr("label.skill_cost", cost=int(sdef.stamina_cost))
                init_txt = f"[{key_lbl}] {tr(sdef.name_key)} · {cost_str}"
                init_bg = SKILL_READY_BG
                init_border = SKILL_READY_BORDER
                init_fg = TEXT_PRIMARY
                init_icon_id = skill_icon_id(sid)
            else:
                init_txt = tr("label.skill_slot_empty", hotkey=key_lbl)
                init_bg = SKILL_CD_BG
                init_border = SKILL_CD_BORDER
                init_fg = SKILL_CD_TEXT
                init_icon_id = None
            sk_border = Entity(
                parent=self.play_root,
                model="quad",
                scale=(0.271, 0.058),
                position=(x + 0.0005, -0.254, 0.008),
                color=init_border,
            )
            sk_bg = Entity(
                parent=self.play_root,
                model="quad",
                scale=(0.050, 0.052),
                position=(x - 0.107, -0.254, 0.005),
                color=BG_PANEL_DARK,
            )
            sk_icon = make_icon_quad(
                self.play_root,
                init_icon_id,
                scale=(0.044, 0.044),
                position=(x - 0.107, -0.254, -0.002),
                tint=_ICON_WHITE,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            if sdef is not None:
                self._skill_icon_states.append(
                    (sid, False) if getattr(sk_icon, "texture", None) is not None else None
                )
            else:
                self._skill_icon_states.append(("", True))
            btn = Button(
                parent=self.play_root,
                text=init_txt,
                scale=(0.214, 0.052),
                position=(x + 0.026, -0.254, 0.0),
                color=init_bg,
                text_color=init_fg,
                text_size=0.58,
                on_click=lambda idx=i, k=key_lbl: self._trigger_skill_slot_click(idx, k),
            )
            self._skill_btn_borders.append(sk_border)
            self._skill_icon_bgs.append(sk_bg)
            self._skill_icons.append(sk_icon)
            self._skill_btns.append((sid, key_lbl, btn))

        # 하단 건축 모드 배지 & 선택 핫바 전체 이름 & 조작 힌트
        Entity(parent=self.play_root, model="quad", scale=(0.40, 0.028), position=(0, -0.312, 0.008), color=BG_PANEL)
        self._build_badge = Text(parent=self.play_root, text="", position=(0, -0.312), origin=(0, 0), scale=0.68, color=TEXT_MUTED)

        self._active_item_txt = Text(parent=self.play_root, text="", position=(0, -0.340), origin=(0, 0), scale=0.72, color=BORDER_GOLD, background=True)
        self._active_item_txt.enabled = False

        Entity(parent=self.play_root, model="quad", scale=(0.84, 0.034), position=(0, -0.474, 0.008), color=BG_PANEL)
        Text(
            parent=self.play_root,
            text=tr("label.controls_hint"),
            position=(0, -0.474),
            origin=(0, 0),
            scale=0.60,
            color=TEXT_PRIMARY,
        )

        # 핫바 9슬롯
        self._hotbar_bgs: list[Entity] = []
        self._hotbar_swatches: list[Entity] = []
        self._hotbar_num_texts: list[Text] = []
        self._hotbar_texts: list[Text] = []
        self._hotbar_icon_ids = [None] * HOTBAR_SIZE
        for i in range(HOTBAR_SIZE):
            x = -0.36 + i * 0.09
            border = Entity(parent=self.play_root, model="quad", scale=(0.084, 0.084), position=(x, -0.404, 0.01), color=BORDER_PANEL)
            Entity(parent=self.play_root, model="quad", scale=(0.076, 0.076), position=(x, -0.404, 0.005), color=BG_PANEL_DARK)
            swatch = make_icon_quad(
                self.play_root,
                None,
                scale=(0.056, 0.056),
                position=(x, -0.402, 0.002),
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            num_txt = Text(
                parent=self.play_root,
                text=str(i + 1),
                position=(x - 0.034, -0.368, -0.003),
                origin=(-0.5, 0.5),
                scale=0.54,
                color=TEXT_MUTED,
            )
            txt = Text(
                parent=self.play_root,
                text="",
                position=(x + 0.032, -0.432, -0.002),
                origin=(0.5, -0.5),
                scale=0.52,
                color=TEXT_PRIMARY,
            )
            btn = Button(
                parent=self.play_root,
                scale=(0.080, 0.080),
                position=(x, -0.404, 0.0),
                color=_ICON_CLEAR,
                on_click=lambda idx=i: self.on_select_hotbar(idx),
            )
            btn.highlight_color = HOTBAR_HOVER_RGBA
            self._hotbar_bgs.append(border)
            self._hotbar_swatches.append(swatch)
            self._hotbar_num_texts.append(num_txt)
            self._hotbar_texts.append(txt)
        self._preload_hud_icons()

    def _preload_hud_icons(self) -> None:
        """플레이 HUD 동적 아이콘(아이템·스킬·상태이상·시간대)을 초기화 시 1회 캐시해 프레임 중 텍스처 할당을 차단한다."""
        all_ids: list[str] = []
        for phase_icon_name in _PHASE_ICON_IDS.values():
            iid = ui_icon_id(phase_icon_name)
            if iid is not None:
                all_ids.append(iid)
        for sid in SKILLS:
            iid = skill_icon_id(sid)
            if iid is not None:
                all_ids.append(iid)
        for status_id in STATUS_EFFECTS:
            iid = status_icon_id(status_id)
            if iid is not None:
                all_ids.append(iid)
        for item_id in ITEMS:
            iid = item_icon_id(item_id)
            if iid is not None:
                all_ids.append(iid)

        consec_tex_fail = 0
        missing_count = 0
        loaded_any = False
        for iid in all_ids:
            if get_icon_texture(iid, texture_cls=Texture) is not None:
                loaded_any = True
                consec_tex_fail = 0
                continue
            if has_icon(iid):
                consec_tex_fail += 1
                if consec_tex_fail >= 3:
                    return
            else:
                missing_count += 1
                if not loaded_any and consec_tex_fail == 0 and missing_count >= 5:
                    return

    def _trigger_skill_slot_click(self, slot_idx: int, key_lbl: str) -> None:
        if (
            getattr(self, "_milestones_open", False)
            or getattr(self, "_victory_open", False)
            or getattr(self, "_skills_open", False)
            or getattr(self, "_keybinds_open", False)
        ):
            return
        modal_root = getattr(self, "modal_root", None)
        if modal_root is not None and getattr(modal_root, "children", None):
            return
        last_sim = getattr(self, "_last_sim", None)
        if last_sim is not None and _safe_getattr(last_sim, "mode", GameMode.PLAYING) != GameMode.PLAYING:
            return
        slot_ids = getattr(self, "_skill_slot_ids", None)
        sid = slot_ids[slot_idx] if isinstance(slot_ids, list) and 0 <= slot_idx < len(slot_ids) else ""
        if sid and sid in SKILLS:
            self._trigger_skill_click(sid, key_lbl)
        elif callable(getattr(self, "on_open_skills", None)):
            self.on_open_skills()
        else:
            self.show_toast(tr("toast.skill_key_hint", hotkey=key_lbl), duration=1.5)

    def _trigger_skill_click(self, skill_id: str, key_lbl: str) -> None:
        if self.on_use_skill is not None:
            self.on_use_skill(skill_id)
        else:
            self.show_toast(tr("toast.skill_key_hint", hotkey=key_lbl), duration=1.5)

    def submit_craft_search(self) -> bool:
        """활성화된 제작 검색 입력창의 검색어를 적용한다."""
        apply_fn = getattr(self, "_craft_search_apply", None)
        if callable(apply_fn):
            apply_fn()
            return True
        return False

    def open_inventory(self, initial_category: str | None = None, sim: SimulationEngine | None = None) -> None:
        """지정한 제작 카테고리 탭으로 인벤토리/제작 패널을 연다."""
        self._craft_category = initial_category if initial_category in _CRAFT_CATEGORIES else "all"
        self._craft_page = 0
        target_sim = sim if sim is not None else self._last_sim
        if target_sim is not None:
            self.show_inventory(target_sim)

    def _begin_modal(self, modal_root: Entity, *, bg=BG_MODAL_DIM) -> None:
        """모달 진입 시 플레이 HUD를 격리하고 전체 화면 반투명 딤(클릭 차단) 배경을 생성한다."""
        play_root = getattr(self, "play_root", None)
        if play_root is not None:
            play_root.enabled = False
        self._clear_children(modal_root)
        Entity(
            parent=modal_root,
            model="quad",
            scale=(2.0, 1.2),
            position=(0, 0, 0.03),
            color=bg,
            collider="box",
        )

    def toggle_milestones(self, sim: SimulationEngine | None = None) -> None:
        """개척 마일스톤 및 3대 보스/증표 가호 요약 모달을 토글한다."""
        if self._milestones_open:
            self._milestones_open = False
            self._clear_children(self.modal_root)
            play_root = getattr(self, "play_root", None)
            if play_root is not None:
                play_root.enabled = True
            return
        self._reset_modal_flags()
        self._milestones_open = True
        self._begin_modal(self.modal_root)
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
                make_icon_quad(
                    self.modal_root,
                    milestone_icon_id(mdef.milestone_id),
                    scale=(0.036, 0.036),
                    position=(-0.515, y - 0.008, -0.002),
                    tint=_ICON_WHITE,
                    empty_color=_ICON_CLEAR,
                    entity_cls=Entity,
                    texture_cls=Texture,
                    color_ns=color,
                )
                Text(
                    parent=self.modal_root,
                    text=tr("label.ms_row_todo", title=tr(mdef.title_key), hint=tr(mdef.hint_key), xp=mdef.xp_reward),
                    position=(-0.485, y),
                    scale=0.64,
                    color=TEXT_PRIMARY,
                )
                if mdef.bonus_item and mdef.bonus_item in ITEMS and mdef.bonus_qty > 0:
                    make_icon_quad(
                        self.modal_root,
                        item_icon_id(mdef.bonus_item),
                        scale=(0.026, 0.026),
                        position=(0.485, y - 0.008, -0.002),
                        tint=_ICON_WHITE,
                        empty_color=_ICON_CLEAR,
                        entity_cls=Entity,
                        texture_cls=Texture,
                        color_ns=color,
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

        buffs_fn = _safe_getattr(target_sim, "trophy_buff_summary", None)
        raw_buffs: object = {}
        if callable(buffs_fn):
            try:
                raw_buffs = buffs_fn()
            except Exception:  # noqa: BLE001
                raw_buffs = {}
        buffs = raw_buffs if isinstance(raw_buffs, dict) else {}
        aura_txt = (
            tr("label.tracker_champion")
            if _safe_finite_float(buffs.get("champion", 0.0), 0.0) > 0.0
            else tr(
                "label.tracker_aura",
                hp=_safe_clamped_int(buffs.get("max_hp_bonus", 0.0), 0, lo=0),
                df=_safe_clamped_int(buffs.get("defense_bonus", 0.0), 0, lo=0),
                atk=_safe_clamped_int(buffs.get("attack_bonus", 0.0), 0, lo=0),
            )
        )
        Text(parent=self.modal_root, text=aura_txt, position=(-0.50, 0.132), scale=0.68, color=BORDER_GOLD)

        for mi, ms in enumerate(target_sim.milestone_progress()):
            y = 0.075 - mi * 0.052
            make_icon_quad(
                self.modal_root,
                milestone_icon_id(ms.milestone_id),
                scale=(0.036, 0.036),
                position=(-0.515, y - 0.008, -0.002),
                tint=_ICON_WHITE if ms.completed else _ICON_LOCKED_COLOR,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            if ms.completed:
                row = tr("label.ms_row_done", title=ms.title, xp=ms.xp_reward)
                col = ACCENT_SUCCESS
            else:
                row = tr("label.ms_row_todo", title=ms.title, hint=ms.hint, xp=ms.xp_reward)
                col = TEXT_PRIMARY
            if ms.bonus_item and ms.bonus_item in ITEMS and ms.bonus_qty > 0:
                row += tr("label.ms_reward_item", item=tr(ITEMS[ms.bonus_item].name_key), qty=ms.bonus_qty)
                make_icon_quad(
                    self.modal_root,
                    item_icon_id(ms.bonus_item),
                    scale=(0.026, 0.026),
                    position=(0.485, y - 0.008, -0.002),
                    tint=_ICON_WHITE,
                    empty_color=_ICON_CLEAR,
                    entity_cls=Entity,
                    texture_cls=Texture,
                    color_ns=color,
                )
            Text(parent=self.modal_root, text=row, position=(-0.485, y), scale=0.62, color=col)

    def show_victory_modal(self, sim: SimulationEngine | None = None) -> None:
        """3대 보스 모두 토벌 시 축하 및 자유 탐험 계속 오버레이를 표시한다."""
        self._reset_modal_flags()
        self._victory_open = True
        self._begin_modal(self.modal_root)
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
        Button(parent=screen_root, text=tr("btn.start"), scale=(0.30, 0.075), position=(0, -0.05), color=ACCENT_CRAFT, text_color=TEXT_PRIMARY, **_click_kw(getattr(self, "on_start_menu", None)))
        Button(parent=screen_root, text=tr("btn.quit"), scale=(0.30, 0.07), position=(0, -0.145), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, **_click_kw(getattr(self, "on_quit", None)))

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
            safe_day = _safe_int_value(_safe_getattr(meta, "day_number", 1), lo=1, hi=_MAX_HUD_INT) or 1
            raw_seed = _safe_int_value(_safe_getattr(meta, "seed", 0), lo=-10**18, hi=10**18)
            safe_seed = 0 if raw_seed is None else raw_seed
            row_txt = tr(
                "label.world_row_meta",
                name=meta.world_name,
                day=safe_day,
                extra=extra_txt,
                updated=updated_short,
                play_time=play_txt,
                seed=safe_seed,
            )

            Text(
                parent=self.screen_root,
                text=row_txt,
                position=(-0.555, y),
                origin=(-0.5, 0),
                scale=0.54,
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
        self._shop_tab = "buy"
        self._shop_category = "all"
        self._shop_page = 0
        self._portal_page = 0
        self._skills_page = 0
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
        self._begin_modal(modal_root)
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
        self._begin_modal(modal_root)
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
        Button(parent=modal_root, text=tr("btn.resume"), scale=(0.34, 0.052), position=(0, 0.240), color=ACCENT_CRAFT, text_color=TEXT_PRIMARY, **_click_kw(getattr(self, "on_resume", None)))
        Button(parent=modal_root, text=tr("btn.save_now"), scale=(0.34, 0.052), position=(0, 0.180), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, **_click_kw(getattr(self, "on_save_now", None)))
        make_icon_quad(
            modal_root,
            ui_icon_id("save"),
            scale=(0.028, 0.028),
            position=(-0.198, 0.180, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )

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
        make_icon_quad(
            modal_root,
            ui_icon_id("mute" if is_muted else "unmute"),
            scale=(0.028, 0.028),
            position=(-0.198, 0.120, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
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
        make_icon_quad(
            modal_root,
            ui_icon_id("settings"),
            scale=(0.028, 0.028),
            position=(-0.198, -0.050, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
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
        Button(parent=modal_root, text=tr("btn.to_title"), scale=(0.34, 0.052), position=(0, -0.280), color=ACCENT_DANGER, text_color=TEXT_PRIMARY, **_click_kw(getattr(self, "on_to_title", None)))

    def show_dead(self, sim: SimulationEngine) -> None:
        self._last_sim = sim
        self._reset_modal_flags()
        modal_root = getattr(self, "modal_root", None)
        if modal_root is None:
            return
        self._begin_modal(modal_root, bg=BG_DEAD_OVERLAY)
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
        Button(parent=modal_root, text=tr("btn.respawn"), scale=(0.26, 0.068), position=(0, -0.09), color=ACCENT_CRAFT, text_color=TEXT_PRIMARY, **_click_kw(getattr(self, "on_respawn", None)))

    def _make_slot_icon_overlay(
        self,
        parent: Entity,
        st: object,
        *,
        scale: tuple[float, float],
        position: tuple[float, float],
        icon_size: float,
        text_size: float,
        on_click_cb: Callable[[], None] | None,
    ) -> None:
        """슬롯 버튼 위에 캐시된 픽셀아트 아이콘과 수량 배지를 얹고, 누락·실패 시 _slot_visual로 폴백한다."""
        iid = _safe_getattr(st, "item_id", None) if st is not None else None
        idef = ITEMS.get(iid) if isinstance(iid, str) else None
        icon_id = item_icon_id(iid) if idef is not None else None
        tex = get_icon_texture(icon_id, texture_cls=Texture) if (idef is not None and icon_id is not None) else None
        if idef is not None and tex is not None:
            node = Entity(
                parent=parent,
                model="quad",
                texture=tex,
                color=_ICON_WHITE,
                scale=(icon_size, icon_size),
                position=(position[0], position[1] + 0.003, -0.002),
            )
            if getattr(node, "texture", None) is not tex:
                node.texture = tex
            Button(
                parent=parent,
                text="",
                scale=scale,
                position=(position[0], position[1], 0.0),
                color=hex_color(idef.color_hex, 0.22),
                text_color=TEXT_PRIMARY,
                text_size=text_size,
                **_click_kw(on_click_cb),
            )
            qty = _safe_int_value(_safe_getattr(st, "quantity", 0), lo=0, hi=_MAX_HUD_INT) or 0
            if qty > 1:
                Text(
                    parent=parent,
                    text=str(qty),
                    position=(position[0] + scale[0] * 0.44, position[1] - scale[1] * 0.42, -0.004),
                    origin=(0.5, -0.5),
                    scale=0.54,
                    color=TEXT_PRIMARY,
                )
            return

        txt, bg = _slot_visual(st)
        Button(
            parent=parent,
            text=txt,
            scale=scale,
            position=(position[0], position[1], 0.0),
            color=bg,
            text_color=TEXT_PRIMARY,
            text_size=text_size,
            **_click_kw(on_click_cb),
        )

    def _render_item_tooltip(self, item_id: str | None) -> None:
        _make_panel(self.modal_root, (0.62, 0.112), (0.35, -0.310), bg=BG_TOOLTIP, border=BORDER_PANEL, nested=True)
        if not isinstance(item_id, str):
            Text(parent=self.modal_root, text=tr("label.tooltip_empty"), position=(0.06, -0.310), scale=0.62, color=TEXT_MUTED)
            return
        idef = ITEMS.get(item_id)
        if idef is None:
            Text(parent=self.modal_root, text=tr("label.tooltip_empty"), position=(0.06, -0.310), scale=0.62, color=TEXT_MUTED)
            return

        Entity(
            parent=self.modal_root,
            model="quad",
            scale=(0.084, 0.084),
            position=(0.095, -0.310, 0.002),
            color=SLOT_BG,
        )
        make_icon_quad(
            self.modal_root,
            item_icon_id(item_id),
            scale=(0.076, 0.076),
            position=(0.095, -0.310, -0.002),
            fallback_color=hex_color(idef.color_hex),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        name = tr(idef.name_key)
        desc = tr(idef.desc_key) if idef.desc_key else ""
        Text(parent=self.modal_root, text=tr("label.tooltip_header", name=name), position=(0.152, -0.266), scale=0.70, color=BORDER_GOLD)
        Text(parent=self.modal_root, text=desc, position=(0.152, -0.296), scale=0.58, color=TEXT_PRIMARY)

        stats: list[str] = []
        if idef.atk > 0:
            stats.append(tr("label.tt_atk", val=idef.atk))
        if idef.defense > 0:
            stats.append(tr("label.tt_def", val=idef.defense))
        if idef.tool_power > 1.0:
            stats.append(tr("label.tt_tool", val=idef.tool_power))
        if idef.stamina_cost > 0.0:
            stats.append(tr("label.tt_stamina_cost", val=_safe_clamped_int(idef.stamina_cost, 0, lo=0)))
        if idef.hp_restore > 0.0:
            stats.append(tr("label.tt_hp", val=_safe_clamped_int(idef.hp_restore, 0, lo=0)))
        if idef.hunger_restore > 0.0:
            stats.append(tr("label.tt_hunger", val=_safe_clamped_int(idef.hunger_restore, 0, lo=0)))
        if idef.stamina_restore > 0.0:
            stats.append(tr("label.tt_stamina", val=_safe_clamped_int(idef.stamina_restore, 0, lo=0)))
        if idef.buff_attack_mult > 1.0 and idef.buff_duration > 0.0:
            stats.append(tr("label.tt_buff_atk", mult=idef.buff_attack_mult, sec=idef.buff_duration))
        if idef.buff_speed_mult > 1.0 and idef.buff_duration > 0.0:
            stats.append(tr("label.tt_buff_spd", mult=idef.buff_speed_mult, sec=idef.buff_duration))
        crit_ch = _safe_nonneg_finite(getattr(idef, "crit_chance", 0.0), 0.0)
        if crit_ch > 0.0:
            stats.append(tr("label.tt_crit_chance", pct=_safe_pct_int(crit_ch, lo=0.0, hi=100.0)))
        crit_ml = _safe_nonneg_finite(getattr(idef, "crit_mult", 0.0), 0.0)
        if crit_ml > 0.0:
            stats.append(tr("label.tt_crit_mult", pct=_safe_pct_int(crit_ml, lo=0.0, hi=100.0)))
        ls_val = _safe_nonneg_finite(getattr(idef, "lifesteal", 0.0), 0.0)
        if ls_val > 0.0:
            stats.append(tr("label.tt_lifesteal", pct=_safe_pct_int(ls_val, lo=0.0, hi=100.0)))
        th_val = _safe_nonneg_finite(getattr(idef, "thorns", 0.0), 0.0)
        if th_val > 0.0:
            stats.append(tr("label.tt_thorns", pct=_safe_pct_int(th_val, lo=0.0, hi=100.0)))
        spd_val = _safe_finite_float(getattr(idef, "move_speed_mult", 0.0), 0.0)
        if abs(spd_val) > 1e-6:
            stats.append(tr("label.tt_move_speed", pct=_safe_pct_int(spd_val, lo=-100.0, hi=100.0)))
        mhp_val = _safe_nonneg_finite(getattr(idef, "max_hp_bonus", 0.0), 0.0)
        if mhp_val > 0.0:
            stats.append(tr("label.tt_max_hp", val=_safe_clamped_int(round(min(float(_MAX_HUD_INT), mhp_val)), 0, lo=0)))
        mst_val = _safe_nonneg_finite(getattr(idef, "max_stamina_bonus", 0.0), 0.0)
        if mst_val > 0.0:
            stats.append(tr("label.tt_max_stamina", val=_safe_clamped_int(round(min(float(_MAX_HUD_INT), mst_val)), 0, lo=0)))
        hyb_val = _safe_nonneg_finite(getattr(idef, "harvest_yield_bonus", 0.0), 0.0)
        if hyb_val > 0.0:
            stats.append(tr("label.tt_harvest_yield", pct=_safe_pct_int(hyb_val, lo=0.0, hi=100.0)))
        on_hit = getattr(idef, "on_hit_effect", None)
        if isinstance(on_hit, str) and on_hit:
            sdef = STATUS_EFFECTS.get(on_hit)
            eff_lbl = tr(sdef.name_key) if sdef is not None else _status_label(on_hit)
            stats.append(tr("label.tt_on_hit", effect=eff_lbl))
        set_id = getattr(idef, "set_id", None)
        if isinstance(set_id, str) and set_id:
            parts = name.split()
            set_lbl = parts[0] if parts else set_id
            stats.append(tr("label.tt_set", name=set_lbl))
        if idef.summon_boss and idef.summon_boss in ENEMIES:
            bdef = ENEMIES[idef.summon_boss]
            biome_name = tr(BIOMES[bdef.biome].name_key) if bdef.biome in BIOMES else ""
            stats.append(tr("label.tt_boss_biome", boss=tr(bdef.name_key), biome=biome_name))
        if stats:
            if len(stats) > 5:
                mid = (len(stats) + 1) // 2
                stat_txt = f"{' · '.join(stats[:mid])}\n{' · '.join(stats[mid:])}"
            else:
                stat_txt = " · ".join(stats)
            Text(parent=self.modal_root, text=stat_txt, position=(0.152, -0.322), scale=0.54, color=ACCENT_INFO)

    def show_inventory(self, sim: SimulationEngine) -> None:
        self._last_sim = sim
        self._reset_modal_flags()
        self._begin_modal(self.modal_root)
        _make_panel(self.modal_root, (1.38, 0.84), (0, 0.02))
        Text(parent=self.modal_root, text=tr("label.inventory"), position=(-0.64, 0.398), scale=1.08, color=BORDER_GOLD)

        def _do_sort() -> None:
            cb = getattr(self, "on_sort_backpack", None)
            if callable(cb):
                cb()
            else:
                sort_fn = _safe_getattr(_safe_getattr(sim, "inventory", None), "sort_backpack", None)
                if callable(sort_fn):
                    sort_fn()
                self.show_inventory(sim)

        def _do_consolidate() -> None:
            cb = getattr(self, "on_consolidate_backpack", None)
            if callable(cb):
                cb()
            else:
                cons_fn = _safe_getattr(_safe_getattr(sim, "inventory", None), "consolidate_stacks", None)
                if callable(cons_fn):
                    cons_fn()
                self.show_inventory(sim)

        def _do_open_skills() -> None:
            cb = getattr(self, "on_open_skills", None)
            if callable(cb):
                cb()
            else:
                self.show_skills(sim)

        make_icon_quad(
            self.modal_root,
            ui_icon_id("sort"),
            scale=(0.022, 0.022),
            position=(-0.352, 0.398, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        Button(
            parent=self.modal_root,
            text=tr("btn.sort_backpack"),
            scale=(0.068, 0.038),
            position=(-0.303, 0.398, 0.0),
            color=BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            text_size=0.54,
            **_click_kw(_do_sort),
        )
        make_icon_quad(
            self.modal_root,
            ui_icon_id("merge"),
            scale=(0.022, 0.022),
            position=(-0.248, 0.398, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        Button(
            parent=self.modal_root,
            text=tr("btn.consolidate_backpack"),
            scale=(0.068, 0.038),
            position=(-0.199, 0.398, 0.0),
            color=BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            text_size=0.54,
            **_click_kw(_do_consolidate),
        )
        make_icon_quad(
            self.modal_root,
            ui_icon_id("skills"),
            scale=(0.022, 0.022),
            position=(-0.144, 0.398, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        Button(
            parent=self.modal_root,
            text=tr("btn.open_skills"),
            scale=(0.104, 0.038),
            position=(-0.077, 0.398, 0.0),
            color=ACCENT_CRAFT,
            text_color=TEXT_PRIMARY,
            text_size=0.54,
            **_click_kw(_do_open_skills),
        )
        Button(
            parent=self.modal_root,
            text="X",
            scale=(0.055, 0.044),
            position=(0.64, 0.395),
            color=ACCENT_DANGER,
            text_color=TEXT_PRIMARY,
            **_click_kw(getattr(self, "on_resume", None)),
        )

        # 장비 슬롯 강화 안내 (슬롯 기준 영구 누적 강화)
        Text(parent=self.modal_root, text=tr("label.upgrade_slot_hint"), position=(-0.656, 0.371), scale=0.54, color=TEXT_MUTED)

        # 상단 강화 가능 3슬롯 (weapon / tool / body)
        for i, ek in enumerate(_EQ_KEYS):
            x = -0.556 + i * 0.222
            elbl = _eq_slot_label(ek)
            up_key = "armor" if ek == "body" else ek
            st = sim.inventory.equipment.get(ek) or (sim.inventory.equipment.get("armor") if ek == "body" else None)
            info = sim.upgrade_info(up_key)
            has_eq = st is not None and st.item_id in ITEMS
            name = tr(ITEMS[st.item_id].name_key) if has_eq else tr("label.eq_default")
            Entity(
                parent=self.modal_root,
                model="quad",
                scale=(0.032, 0.032),
                position=(x - 0.090, 0.328, 0.002),
                color=SLOT_BG,
            )
            make_icon_quad(
                self.modal_root,
                item_icon_id(st.item_id) if has_eq else slot_icon_id(ek),
                scale=(0.030, 0.030),
                position=(x - 0.090, 0.328, -0.002),
                tint=_ICON_WHITE if has_eq else _ICON_SLOT_EMPTY_TINT,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            Button(
                parent=self.modal_root,
                text=f"{elbl}+{info.level}: {name}",
                scale=(0.130, 0.034),
                position=(x - 0.005, 0.328, 0.0),
                color=hex_color(ITEMS[st.item_id].color_hex, 0.35) if has_eq else SLOT_BG,
                text_color=TEXT_PRIMARY if has_eq else TEXT_MUTED,
                text_size=0.52,
                disabled=not has_eq,
                **_click_kw((lambda k=ek: self.on_unequip and self.on_unequip(k)) if has_eq else None),
            )
            if has_eq:
                def _pick_eq(iid=st.item_id) -> None:
                    self._selected_info_id = iid
                    self.show_inventory(sim)
                Button(
                    parent=self.modal_root,
                    text=tr("btn.info"),
                    scale=(0.042, 0.034),
                    position=(x + 0.086, 0.328),
                    color=BTN_DEFAULT,
                    text_color=TEXT_PRIMARY,
                    text_size=0.52,
                    **_click_kw(_pick_eq),
                )

            make_icon_quad(
                self.modal_root,
                ui_icon_id("enhance"),
                scale=(0.018, 0.018),
                position=(x - 0.096, 0.289, -0.002),
                tint=_ICON_WHITE if info.can_upgrade else _ICON_LOCKED_COLOR,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            up_btn = Button(
                parent=self.modal_root,
                text=tr("btn.enhance"),
                scale=(0.052, 0.028),
                position=(x - 0.058, 0.289, 0.0),
                color=ACCENT_CRAFT if info.can_upgrade else BTN_DISABLED,
                text_color=TEXT_PRIMARY if info.can_upgrade else TEXT_DISABLED,
                text_size=0.52,
                disabled=not info.can_upgrade,
                **_click_kw((lambda k=up_key: self.on_upgrade_gear and self.on_upgrade_gear(k)) if info.can_upgrade else None),
            )
            up_btn.disabled = not info.can_upgrade

            if info.level >= MAX_UPGRADE_LEVEL:
                meta_txt = tr("label.upgrade_maxed", max_lv=MAX_UPGRADE_LEVEL)
                Text(parent=self.modal_root, text=meta_txt, position=(x - 0.026, 0.289), origin=(-0.5, 0), scale=0.54, color=ACCENT_SUCCESS)
            else:
                delta_lbl = _upgrade_delta_label(info.stat_delta_key, info.stat_delta_val)
                if not info.has_station:
                    delta_lbl = f"{delta_lbl} · {tr('label.upgrade_need_station')}"
                cost_parts = ", ".join(
                    f"{tr(ITEMS[cid].name_key)} {sim.inventory.count_item(cid)}/{qty}"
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
                Text(parent=self.modal_root, text=meta_txt, position=(x - 0.106, 0.268), origin=(-0.5, 0.5), scale=0.54, color=meta_col)

        # 확장 4슬롯 장비 (2×2 배치: offhand / head / boots / accessory) + [상세] 버튼
        for ei, ek in enumerate(_EQ_EXTRA_KEYS):
            ecol = ei % 2
            erow = ei // 2
            ex = -0.495 + ecol * 0.325
            ey = 0.205 - erow * 0.037
            elbl = _eq_slot_label(ek)
            st = sim.inventory.equipment.get(ek)
            has_eq = st is not None and st.item_id in ITEMS
            name = tr(ITEMS[st.item_id].name_key) if has_eq else tr("label.eq_default")
            Entity(
                parent=self.modal_root,
                model="quad",
                scale=(0.030, 0.030),
                position=(ex - 0.138, ey, 0.002),
                color=SLOT_BG,
            )
            make_icon_quad(
                self.modal_root,
                item_icon_id(st.item_id) if has_eq else slot_icon_id(ek),
                scale=(0.028, 0.028),
                position=(ex - 0.138, ey, -0.002),
                tint=_ICON_WHITE if has_eq else _ICON_SLOT_EMPTY_TINT,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            Button(
                parent=self.modal_root,
                text=f"{elbl}: {name}",
                scale=(0.200, 0.032),
                position=(ex - 0.018, ey, 0.0),
                color=hex_color(ITEMS[st.item_id].color_hex, 0.35) if has_eq else SLOT_BG,
                text_color=TEXT_PRIMARY if has_eq else TEXT_MUTED,
                text_size=0.54,
                disabled=not has_eq,
                **_click_kw((lambda k=ek: self.on_unequip and self.on_unequip(k)) if has_eq else None),
            )
            if has_eq:
                def _pick_extra_eq(iid=st.item_id) -> None:
                    self._selected_info_id = iid
                    self.show_inventory(sim)
                Button(
                    parent=self.modal_root,
                    text=tr("btn.info"),
                    scale=(0.048, 0.032),
                    position=(ex + 0.112, ey),
                    color=BTN_DEFAULT,
                    text_color=TEXT_PRIMARY,
                    text_size=0.52,
                    **_click_kw(_pick_extra_eq),
                )

        # 확장 스탯 요약 & 활성 세트 효과 요약
        bonuses: dict[str, object] = {}
        bonus_fn = _safe_getattr(sim.inventory, "compute_equipment_bonuses", None)
        if callable(bonus_fn):
            try:
                raw_b = bonus_fn()
                if isinstance(raw_b, dict):
                    bonuses = raw_b
            except Exception:  # noqa: BLE001
                bonuses = {}
        w_atk_raw: object = 0.0
        eff_w_fn = _safe_getattr(sim, "effective_weapon", None)
        if callable(eff_w_fn):
            try:
                w_res = eff_w_fn()
                if isinstance(w_res, (tuple, list)) and w_res:
                    w_atk_raw = w_res[0]
            except Exception:  # noqa: BLE001
                w_atk_raw = 0.0
        eq_def_raw: object = 0
        eff_def_fn = _safe_getattr(sim, "effective_armor_defense", None)
        if callable(eff_def_fn):
            try:
                eq_def_raw = eff_def_fn()
            except Exception:  # noqa: BLE001
                eq_def_raw = 0
        eq_def = _safe_clamped_int(eq_def_raw, 0, lo=0)
        p_base_atk = max(-float(_MAX_HUD_INT), min(float(_MAX_HUD_INT), _safe_finite_float(_safe_getattr(_safe_getattr(sim, "player", None), "base_attack", 0.0), 0.0)))
        w_atk_f = max(-float(_MAX_HUD_INT), min(float(_MAX_HUD_INT), _safe_finite_float(w_atk_raw, 0.0)))
        tot_atk = _safe_clamped_int(round(p_base_atk + w_atk_f), 0, lo=0)
        crit_pct = _safe_pct_int(bonuses.get("crit_chance", 0.0), lo=0.0, hi=100.0)
        ls_pct = _safe_pct_int(bonuses.get("lifesteal", 0.0), lo=0.0, hi=100.0)
        th_pct = _safe_pct_int(bonuses.get("thorns", 0.0), lo=0.0, hi=100.0)
        spd_pct = _safe_pct_int(bonuses.get("move_speed_mult", 0.0), base=1.0, lo=0.0, hi=100.0)
        Text(
            parent=self.modal_root,
            text=tr("label.eq_stats_summary", atk=tot_atk, df=eq_def, crit=crit_pct, ls=ls_pct, th=th_pct, spd=spd_pct),
            position=(-0.648, 0.143),
            scale=0.54,
            color=ACCENT_INFO,
        )
        raw_sets = bonuses.get("active_sets", ())
        active_set_parts: list[str] = []
        active_set_ids: list[str] = []
        if isinstance(raw_sets, dict):
            for s_id, req_pc in raw_sets.items():
                if isinstance(s_id, str) and s_id in SET_BONUSES:
                    pc_i = _safe_int_value(req_pc, lo=1, hi=99)
                    if pc_i is not None:
                        active_set_parts.append(f"{_resolve_set_display_name(sim, s_id)}({pc_i})")
                        if s_id not in active_set_ids:
                            active_set_ids.append(s_id)
        elif isinstance(raw_sets, (list, tuple)):
            for entry in raw_sets:
                if isinstance(entry, (list, tuple)) and len(entry) >= 2:
                    s_id, req_pc = entry[0], entry[1]
                    if isinstance(s_id, str) and s_id in SET_BONUSES:
                        active_set_parts.append(f"{_resolve_set_display_name(sim, s_id)}({req_pc})")
                        if s_id not in active_set_ids:
                            active_set_ids.append(s_id)
        shown_set_ids = active_set_ids[:4]
        for si, s_id in enumerate(shown_set_ids):
            make_icon_quad(
                self.modal_root,
                set_icon_id(s_id),
                scale=(0.022, 0.022),
                position=(-0.636 + si * 0.026, 0.104, -0.002),
                tint=_ICON_WHITE,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
        sets_txt_x = -0.648 + (len(shown_set_ids) * 0.026 + 0.006 if shown_set_ids else 0.0)
        sets_txt = tr("label.eq_sets_active", sets=", ".join(active_set_parts)) if active_set_parts else tr("label.eq_sets_none")
        Text(
            parent=self.modal_root,
            text=sets_txt,
            position=(sets_txt_x, 0.114),
            scale=0.54,
            color=BORDER_GOLD if active_set_parts else TEXT_MUTED,
        )

        # 백팩 54칸 필터 탭 + 페이지네이션 (27칸/페이지, 9×3)
        cur_bp_filter = getattr(self, "_backpack_filter", "all")
        if cur_bp_filter not in _ITEM_FILTER_CATEGORIES:
            cur_bp_filter = "all"
            self._backpack_filter = "all"

        def _set_bp_filter(cat_id: str) -> None:
            self._backpack_filter = cat_id
            self._backpack_page = 0
            self.show_inventory(sim)

        for fi, fcat in enumerate(_ITEM_FILTER_CATEGORIES):
            sel = cur_bp_filter == fcat
            fx = -0.600 + fi * 0.092
            make_icon_quad(
                self.modal_root,
                filter_icon_id(fcat),
                scale=(0.020, 0.020),
                position=(fx - 0.033, 0.068, -0.002),
                tint=_ICON_WHITE,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            Button(
                parent=self.modal_root,
                text=_filter_btn_label(fcat),
                scale=(0.062, 0.032),
                position=(fx + 0.011, 0.068, 0.0),
                color=BORDER_GOLD if sel else BTN_DEFAULT,
                text_color=TEXT_ON_GOLD if sel else TEXT_PRIMARY,
                text_size=0.52,
                **_click_kw(lambda c=fcat: _set_bp_filter(c)),
            )

        bp_len = len(sim.inventory.backpack)
        filter_fn = _safe_getattr(sim.inventory, "filter_indices", None)
        if cur_bp_filter == "all":
            bp_indices = list(range(bp_len))
        elif callable(filter_fn):
            try:
                bp_indices = [
                    i for i in filter_fn(cur_bp_filter)
                    if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < bp_len
                ]
            except Exception:  # noqa: BLE001
                bp_indices = [
                    i for i in range(bp_len)
                    if sim.inventory.backpack[i] is not None and _item_matches_filter(sim.inventory.backpack[i].item_id, cur_bp_filter)
                ]
        else:
            bp_indices = [
                i for i in range(bp_len)
                if sim.inventory.backpack[i] is not None and _item_matches_filter(sim.inventory.backpack[i].item_id, cur_bp_filter)
            ]

        bp_total_pages = max(1, (len(bp_indices) + _BP_PER_PAGE - 1) // _BP_PER_PAGE)
        cur_bp_page = max(0, min(_safe_int_value(getattr(self, "_backpack_page", 0)) or 0, bp_total_pages - 1))
        self._backpack_page = cur_bp_page

        def _turn_bp(delta: int) -> None:
            self._backpack_page = (cur_bp_page + delta) % bp_total_pages
            self.show_inventory(sim)

        if bp_total_pages > 1:
            Button(parent=self.modal_root, text=tr("btn.prev"), scale=(0.066, 0.032), position=(-0.212, 0.068), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.52, **_click_kw(lambda: _turn_bp(-1)))
            Text(parent=self.modal_root, text=tr("label.page_indicator", page=cur_bp_page + 1, total=bp_total_pages), position=(-0.140, 0.068), origin=(0, 0), scale=0.58, color=TEXT_PRIMARY)
            Button(parent=self.modal_root, text=tr("btn.next"), scale=(0.066, 0.032), position=(-0.068, 0.068), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.52, **_click_kw(lambda: _turn_bp(1)))

        bp_slice = bp_indices[cur_bp_page * _BP_PER_PAGE : (cur_bp_page + 1) * _BP_PER_PAGE]
        for slot_pos, real_idx in enumerate(bp_slice):
            col = slot_pos % 9
            row = slot_pos // 9
            x = -0.60 + col * 0.068
            y = 0.008 - row * 0.076
            st = sim.inventory.backpack[real_idx]
            self._make_slot_icon_overlay(
                self.modal_root,
                st,
                scale=(0.062, 0.070),
                position=(x, y),
                icon_size=0.048,
                text_size=0.54,
                on_click_cb=lambda i=real_idx: self.on_inv_click("backpack", i),
            )

        # 핫바 9칸
        Text(parent=self.modal_root, text=tr("label.hotbar_move_hint"), position=(-0.648, -0.204), scale=0.68, color=TEXT_MUTED)
        for idx in range(HOTBAR_SIZE):
            x = -0.60 + idx * 0.068
            y = -0.275
            st = sim.inventory.hotbar[idx]
            self._make_slot_icon_overlay(
                self.modal_root,
                st,
                scale=(0.062, 0.072),
                position=(x, y),
                icon_size=0.048,
                text_size=0.56,
                on_click_cb=lambda i=idx: self.on_inv_click("hotbar", i),
            )

        # 우측 제작 스테이션 상태 (2줄 분리: 기존 4종 / 확장 3종)
        near = sim.near_stations()
        st_line = tr(
            "label.station_status",
            wb="OK" if "workbench" in near else "-",
            fn="OK" if "furnace" in near else "-",
            cp="OK" if "cooking_pot" in near else "-",
            ab="OK" if "alchemy_bench" in near else "-",
        )
        st_ext = tr(
            "label.station_status_ext",
            sm="OK" if "smithy_anvil" in near else "-",
            lm="OK" if "loom_tannery" in near else "-",
            rn="OK" if "rune_altar" in near else "-",
        )
        has_base_station = any(s in near for s in ("workbench", "furnace", "cooking_pot", "alchemy_bench"))
        has_ext_station = any(s in near for s in ("smithy_anvil", "loom_tannery", "rune_altar"))
        Text(
            parent=self.modal_root,
            text=st_line,
            position=(0.044, 0.412),
            scale=0.54,
            color=STAMINA_BAR if has_base_station else TEXT_MUTED,
        )
        Text(
            parent=self.modal_root,
            text=st_ext,
            position=(0.044, 0.386),
            scale=0.54,
            color=STAMINA_BAR if has_ext_station else TEXT_MUTED,
        )

        # 11개 카테고리 필터 탭 (2행 배치: 6 + 5)
        def _set_cat(cat_id: str) -> None:
            self._craft_category = cat_id
            self._craft_page = 0
            self.show_inventory(sim)

        for ci, cid in enumerate(_CRAFT_CATEGORIES):
            lbl = tr(f"cat.{cid}")
            selected = self._craft_category == cid
            c_row = 0 if ci < 6 else 1
            c_col = ci if ci < 6 else (ci - 6)
            tx = 0.094 + c_col * 0.105
            ty = 0.338 - c_row * 0.038
            make_icon_quad(
                self.modal_root,
                craft_cat_icon_id(cid),
                scale=(0.022, 0.022),
                position=(tx - 0.038, ty, -0.002),
                tint=_ICON_WHITE,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            Button(
                parent=self.modal_root,
                text=lbl,
                scale=(0.076, 0.032),
                position=(tx + 0.013, ty, 0.0),
                color=BORDER_GOLD if selected else BTN_DEFAULT,
                text_color=TEXT_ON_GOLD if selected else TEXT_PRIMARY,
                text_size=0.52,
                **_click_kw(lambda c=cid: _set_cat(c)),
            )

        # 검색어 입력 + 근처 제작대 전용 토글
        search_q = getattr(self, "_craft_search_query", "")
        if not isinstance(search_q, str):
            search_q = ""
            self._craft_search_query = ""
        station_only = _safe_bool(getattr(self, "_craft_station_only", False))

        search_field = InputField(
            parent=self.modal_root,
            default_value=search_q,
            scale=(0.206, 0.034),
            position=(0.145, 0.258),
        )
        self._craft_search_field = search_field

        def _apply_search() -> None:
            raw_txt = _safe_getattr(search_field, "text", "")
            self._craft_search_query = raw_txt.strip() if isinstance(raw_txt, str) else ""
            self._craft_page = 0
            self.show_inventory(sim)

        self._craft_search_apply = _apply_search

        def _clear_search() -> None:
            self._craft_search_query = ""
            self._craft_page = 0
            self.show_inventory(sim)

        def _toggle_station_only() -> None:
            self._craft_station_only = not _safe_bool(getattr(self, "_craft_station_only", False))
            self._craft_page = 0
            self.show_inventory(sim)

        make_icon_quad(
            self.modal_root,
            ui_icon_id("search"),
            scale=(0.020, 0.020),
            position=(0.266, 0.258, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        Button(parent=self.modal_root, text=tr("btn.craft_search"), scale=(0.052, 0.032), position=(0.305, 0.258, 0.0), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.52, **_click_kw(_apply_search))
        Button(parent=self.modal_root, text=tr("btn.craft_search_clear"), scale=(0.078, 0.032), position=(0.376, 0.258), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.52, **_click_kw(_clear_search))
        Button(
            parent=self.modal_root,
            text=tr("btn.craft_station_only_on") if station_only else tr("btn.craft_station_only_off"),
            scale=(0.236, 0.032),
            position=(0.541, 0.258),
            color=ACCENT_CRAFT if station_only else BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            text_size=0.52,
            **_click_kw(_toggle_station_only),
        )

        # 카테고리 + 근처 제작대 + 검색어 통합 필터링
        if self._craft_category == "all":
            filtered = list(RECIPES)
        elif self._craft_category == "alchemy":
            filtered = [r for r in RECIPES if r.category == "alchemy" or r.station == "alchemy_bench"]
        elif self._craft_category == "smithy":
            filtered = [r for r in RECIPES if r.category == "smithy" or r.station == "smithy_anvil"]
        elif self._craft_category == "loom":
            filtered = [r for r in RECIPES if r.category == "loom" or r.station == "loom_tannery"]
        elif self._craft_category == "rune":
            filtered = [r for r in RECIPES if r.category == "rune" or r.station == "rune_altar"]
        else:
            filtered = [r for r in RECIPES if r.category == self._craft_category]

        if station_only:
            filtered = [r for r in filtered if r.station is None or r.station in near]

        if search_q:
            q_low = search_q.lower()
            filtered = [
                r
                for r in filtered
                if q_low in tr(ITEMS[r.output_item].name_key).lower() or q_low in r.output_item.lower()
            ]

        total_pages = max(1, (len(filtered) + _CRAFT_PER_PAGE - 1) // _CRAFT_PER_PAGE)
        self._craft_page = max(0, min(self._craft_page, total_pages - 1))
        start = self._craft_page * _CRAFT_PER_PAGE
        page_recipes = filtered[start : start + _CRAFT_PER_PAGE]

        if not page_recipes:
            Text(parent=self.modal_root, text=tr("label.craft_empty"), position=(0.05, 0.14), scale=0.72, color=TEXT_MUTED)

        for i, rec in enumerate(page_recipes):
            y = 0.207 - i * 0.056
            avail = sim.craft_availability(rec)
            out_name = tr(ITEMS[rec.output_item].name_key)
            Entity(
                parent=self.modal_root,
                model="quad",
                scale=(0.042, 0.042),
                position=(0.058, y, 0.002),
                color=SLOT_BG,
            )
            make_icon_quad(
                self.modal_root,
                item_icon_id(rec.output_item),
                scale=(0.040, 0.040),
                position=(0.058, y, -0.002),
                fallback_color=hex_color(ITEMS[rec.output_item].color_hex),
                tint=_ICON_WHITE,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            ing_items = [
                (tr(ITEMS[iid].name_key), sim.inventory.count_item(iid), q)
                for iid, q in rec.ingredients
            ]
            st_tag = f"[{tr('struct.' + rec.station)}]" if rec.station else ""
            header_txt = _format_recipe_header(out_name, rec.output_qty, st_tag, ing_items, max_em=30.0)
            Text(
                parent=self.modal_root,
                text=header_txt,
                position=(0.084, y + 0.022),
                scale=0.54,
                color=TEXT_PRIMARY if avail.ok else TEXT_MUTED,
            )
            shown_ings = rec.ingredients[:4]
            for gi, (ing_id, ing_qty) in enumerate(shown_ings):
                ix = 0.096 + gi * 0.062
                ing_def = ITEMS.get(ing_id)
                make_icon_quad(
                    self.modal_root,
                    item_icon_id(ing_id),
                    scale=(0.020, 0.020),
                    position=(ix, y - 0.012, -0.002),
                    fallback_color=hex_color(ing_def.color_hex) if ing_def is not None else None,
                    tint=_ICON_WHITE,
                    empty_color=_ICON_CLEAR,
                    entity_cls=Entity,
                    texture_cls=Texture,
                    color_ns=color,
                )
                has_enough = sim.inventory.count_item(ing_id) >= ing_qty
                Text(
                    parent=self.modal_root,
                    text=f"×{ing_qty}",
                    position=(ix + 0.013, y - 0.012),
                    origin=(-0.5, 0),
                    scale=0.54,
                    color=TEXT_PRIMARY if has_enough else ACCENT_DANGER,
                )
            if not avail.ok:
                reasons: list[str] = []
                if avail.missing_station is not None:
                    reasons.append(tr("label.craft_need_station", station=tr("struct." + avail.missing_station)))
                if avail.missing_items:
                    reasons.append(tr("label.craft_need_mats"))
                reason_x = 0.096 + len(shown_ings) * 0.062
                Text(
                    parent=self.modal_root,
                    text=" · ".join(reasons),
                    position=(reason_x, y - 0.012),
                    origin=(-0.5, 0),
                    scale=0.54,
                    color=ACCENT_WARNING if avail.missing_station else ACCENT_DANGER,
                )

            def _pick_rec(iid=rec.output_item) -> None:
                self._selected_info_id = iid
                self.show_inventory(sim)

            Button(
                parent=self.modal_root,
                text=tr("btn.info"),
                scale=(0.060, 0.040),
                position=(0.540, y),
                color=BTN_DEFAULT,
                text_color=TEXT_PRIMARY,
                text_size=0.54,
                **_click_kw(_pick_rec),
            )
            cbtn = Button(
                parent=self.modal_root,
                text=tr("btn.craft"),
                scale=(0.078, 0.042),
                position=(0.616, y),
                color=ACCENT_CRAFT if avail.ok else BTN_DISABLED,
                text_color=TEXT_PRIMARY if avail.ok else TEXT_DISABLED,
                text_size=0.58,
                disabled=not avail.ok,
                **_click_kw((lambda rid=rec.recipe_id: self.on_craft(rid)) if avail.ok else None),
            )
            cbtn.disabled = not avail.ok

        def _turn(delta: int) -> None:
            self._craft_page = (self._craft_page + delta) % total_pages
            self.show_inventory(sim)

        Button(parent=self.modal_root, text=tr("btn.prev"), scale=(0.085, 0.034), position=(0.20, -0.230), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.58, **_click_kw(lambda: _turn(-1)))
        Text(parent=self.modal_root, text=tr("label.page_indicator", page=self._craft_page + 1, total=total_pages), position=(0.34, -0.230), origin=(0, 0), scale=0.72, color=TEXT_PRIMARY)
        Button(parent=self.modal_root, text=tr("btn.next"), scale=(0.085, 0.034), position=(0.48, -0.230), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.58, **_click_kw(lambda: _turn(1)))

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
        self._begin_modal(self.modal_root)
        _make_panel(self.modal_root, (1.36, 0.76), (0, 0.02))

        chest = sim.chests.get(sim.active_chest_id or "", [])
        used = sum(1 for slot in chest if slot is not None)
        cap = max(CHEST_SIZE, len(chest))
        Text(parent=self.modal_root, text=f"{tr('label.storage')} ({used}/{cap})", position=(-0.62, 0.34), scale=1.10, color=BORDER_GOLD)
        Button(parent=self.modal_root, text="X", scale=(0.055, 0.05), position=(0.63, 0.34), color=ACCENT_DANGER, text_color=TEXT_PRIMARY, **_click_kw(getattr(self, "on_resume", None)))

        # 좌측: 보관함 36슬롯 (18슬롯/페이지, 6×3, 2페이지)
        chest_len = min(cap, len(chest))
        chest_pages = max(1, (chest_len + _CHEST_PER_PAGE - 1) // _CHEST_PER_PAGE)
        cur_c_page = max(0, min(_safe_int_value(getattr(self, "_storage_chest_page", 0)) or 0, chest_pages - 1))
        self._storage_chest_page = cur_c_page
        c_start = cur_c_page * _CHEST_PER_PAGE
        for offset, idx in enumerate(range(c_start, min(chest_len, c_start + _CHEST_PER_PAGE))):
            col = offset % 6
            row = offset // 6
            x = -0.58 + col * 0.072
            y = 0.17 - row * 0.095
            st = chest[idx]
            self._make_slot_icon_overlay(
                self.modal_root,
                st,
                scale=(0.066, 0.082),
                position=(x, y),
                icon_size=0.052,
                text_size=0.58,
                on_click_cb=lambda i=idx: self.on_chest_click(i),
            )

        if chest_pages > 1:
            def _turn_chest(delta: int) -> None:
                self._storage_chest_page = (cur_c_page + delta) % chest_pages
                self.show_storage(sim)

            Button(parent=self.modal_root, text=tr("btn.prev"), scale=(0.085, 0.038), position=(-0.53, -0.125), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.54, **_click_kw(lambda: _turn_chest(-1)))
            Text(parent=self.modal_root, text=tr("label.page_indicator", page=cur_c_page + 1, total=chest_pages), position=(-0.40, -0.125), origin=(0, 0), scale=0.66, color=TEXT_PRIMARY)
            Button(parent=self.modal_root, text=tr("btn.next"), scale=(0.085, 0.038), position=(-0.27, -0.125), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.54, **_click_kw(lambda: _turn_chest(1)))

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
            scale=(0.24, 0.052),
            position=(-0.39, -0.205),
            color=ACCENT_CRAFT,
            text_color=TEXT_PRIMARY,
            text_size=0.68,
            **_click_kw(_handle_deposit_all),
        )

        # 우측: 백팩 54슬롯 (27슬롯/페이지, 9×3, 2페이지) + 핫바 9슬롯 (9×1)
        Text(parent=self.modal_root, text=tr("label.backpack_label"), position=(-0.01, 0.255), scale=0.76, color=TEXT_MUTED)
        bp_len = len(sim.inventory.backpack)
        bp_pages = max(1, (bp_len + _BP_PER_PAGE - 1) // _BP_PER_PAGE)
        cur_sbp_page = max(0, min(_safe_int_value(getattr(self, "_storage_bp_page", 0)) or 0, bp_pages - 1))
        self._storage_bp_page = cur_sbp_page
        if bp_pages > 1:
            def _turn_sbp(delta: int) -> None:
                self._storage_bp_page = (cur_sbp_page + delta) % bp_pages
                self.show_storage(sim)

            Button(parent=self.modal_root, text=tr("btn.prev"), scale=(0.076, 0.034), position=(0.35, 0.255), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.54, **_click_kw(lambda: _turn_sbp(-1)))
            Text(parent=self.modal_root, text=tr("label.page_indicator", page=cur_sbp_page + 1, total=bp_pages), position=(0.445, 0.255), origin=(0, 0), scale=0.62, color=TEXT_PRIMARY)
            Button(parent=self.modal_root, text=tr("btn.next"), scale=(0.076, 0.034), position=(0.54, 0.255), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.54, **_click_kw(lambda: _turn_sbp(1)))

        bp_start = cur_sbp_page * _BP_PER_PAGE
        for offset, idx in enumerate(range(bp_start, min(bp_len, bp_start + _BP_PER_PAGE))):
            col = offset % 9
            row = offset // 9
            x = 0.02 + col * 0.068
            y = 0.175 - row * 0.088
            st = sim.inventory.backpack[idx]
            self._make_slot_icon_overlay(
                self.modal_root,
                st,
                scale=(0.062, 0.078),
                position=(x, y),
                icon_size=0.048,
                text_size=0.58,
                on_click_cb=lambda i=idx: self.on_inv_click("backpack", i),
            )

        Text(parent=self.modal_root, text=tr("label.hotbar_storage_hint"), position=(-0.01, -0.095), scale=0.76, color=TEXT_MUTED)
        for idx in range(HOTBAR_SIZE):
            x = 0.02 + idx * 0.068
            y = -0.175
            st = sim.inventory.hotbar[idx]
            self._make_slot_icon_overlay(
                self.modal_root,
                st,
                scale=(0.062, 0.078),
                position=(x, y),
                icon_size=0.048,
                text_size=0.58,
                on_click_cb=lambda i=idx: self.on_inv_click("hotbar", i),
            )

    def show_waypoint(self, sim: SimulationEngine) -> None:
        self._last_sim = sim
        self._reset_modal_flags()
        self._begin_modal(self.modal_root)
        _make_panel(self.modal_root, (0.76, 0.64), (0, 0.02))
        Text(parent=self.modal_root, text=tr("label.waypoint_title"), position=(-0.33, 0.28), scale=1.12, color=BORDER_GOLD)
        Button(parent=self.modal_root, text="X", scale=(0.055, 0.05), position=(0.32, 0.28), color=ACCENT_DANGER, text_color=TEXT_PRIMARY, **_click_kw(getattr(self, "on_resume", None)))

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

    def _trigger_shop_buy(self, item_id: str, qty: int) -> None:
        cb = getattr(self, "on_shop_buy", None)
        if callable(cb):
            cb(item_id, qty)

    def _trigger_shop_sell(self, item_id: str, qty: int) -> None:
        cb = getattr(self, "on_shop_sell", None)
        if callable(cb):
            cb(item_id, qty)

    def _trigger_portal_travel(self, settlement_id: str) -> None:
        cb = getattr(self, "on_portal_travel", None)
        if callable(cb):
            cb(settlement_id)

    def _trigger_inn_rest(self, settlement_id: str | None, advance_to_morning: bool) -> None:
        cb = getattr(self, "on_inn_rest", None)
        if not callable(cb):
            return
        try:
            sig = inspect.signature(cb)
        except (TypeError, ValueError):
            sig = None
        if sig is not None:
            try:
                sig.bind(settlement_id, advance_to_morning)
            except TypeError:
                pass
            else:
                cb(settlement_id, advance_to_morning)
                return
            try:
                sig.bind(settlement_id, advance_to_morning=advance_to_morning)
            except TypeError:
                pass
            else:
                cb(settlement_id, advance_to_morning=advance_to_morning)
                return
            cb(settlement_id)
            return
        try:
            cb(settlement_id, advance_to_morning)
        except TypeError as exc:
            if exc.__traceback__ is not None and exc.__traceback__.tb_next is not None:
                raise
            cb(settlement_id)

    def show_shop(self, sim: SimulationEngine) -> None:
        self._last_sim = sim
        self._reset_modal_flags()
        modal_root = getattr(self, "modal_root", None)
        if modal_root is None:
            return
        self._begin_modal(modal_root)
        _make_panel(modal_root, (1.38, 0.80), (0, 0.02))

        settlement_name = _resolve_settlement_name(sim, default_kind="city")
        p = _safe_getattr(sim, "player", None)
        safe_gold = _safe_gold_value(_safe_getattr(p, "gold", 0))

        Text(
            parent=modal_root,
            text=tr("label.shop_title", name=settlement_name),
            position=(-0.64, 0.37),
            scale=1.08,
            color=BORDER_GOLD,
        )
        make_icon_quad(
            modal_root,
            ui_icon_id("gold"),
            scale=(0.026, 0.026),
            position=(0.242, 0.362, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        Text(
            parent=modal_root,
            text=tr("label.gold_amount", gold=safe_gold),
            position=(0.26, 0.37),
            scale=0.92,
            color=GOLD_COLOR,
        )
        Button(
            parent=modal_root,
            text="X",
            scale=(0.055, 0.048),
            position=(0.64, 0.37),
            color=ACCENT_DANGER,
            text_color=TEXT_PRIMARY,
            **_click_kw(getattr(self, "on_resume", None)),
        )

        cur_tab = getattr(self, "_shop_tab", "buy")
        if cur_tab not in ("buy", "sell"):
            cur_tab = "buy"
            self._shop_tab = "buy"

        def _switch_tab(target_tab: str) -> None:
            if getattr(self, "_shop_tab", "buy") == target_tab:
                return
            self._shop_tab = target_tab
            self._shop_page = 0
            self.show_shop(sim)

        Button(
            parent=modal_root,
            text=tr("btn.shop_tab_buy"),
            scale=(0.168, 0.048),
            position=(-0.524, 0.305, 0.0),
            color=BORDER_GOLD if cur_tab == "buy" else BTN_DEFAULT,
            text_color=TEXT_ON_GOLD if cur_tab == "buy" else TEXT_PRIMARY,
            text_size=0.72,
            on_click=lambda: _switch_tab("buy"),
        )
        make_icon_quad(
            modal_root,
            ui_icon_id("shop_buy"),
            scale=(0.026, 0.026),
            position=(-0.626, 0.305, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )
        Button(
            parent=modal_root,
            text=tr("btn.shop_tab_sell"),
            scale=(0.168, 0.048),
            position=(-0.304, 0.305, 0.0),
            color=BORDER_GOLD if cur_tab == "sell" else BTN_DEFAULT,
            text_color=TEXT_ON_GOLD if cur_tab == "sell" else TEXT_PRIMARY,
            text_size=0.72,
            **_click_kw(lambda: _switch_tab("sell")),
        )
        make_icon_quad(
            modal_root,
            ui_icon_id("shop_sell"),
            scale=(0.026, 0.026),
            position=(-0.406, 0.305, -0.002),
            tint=_ICON_WHITE,
            empty_color=_ICON_CLEAR,
            entity_cls=Entity,
            texture_cls=Texture,
            color_ns=color,
        )

        # 카테고리 필터 탭 (전체 / 장비 / 재료 / 소비)
        cur_shop_cat = getattr(self, "_shop_category", "all")
        if cur_shop_cat not in _ITEM_FILTER_CATEGORIES:
            cur_shop_cat = "all"
            self._shop_category = "all"

        def _switch_shop_cat(cat_id: str) -> None:
            if getattr(self, "_shop_category", "all") == cat_id:
                return
            self._shop_category = cat_id
            self._shop_page = 0
            self.show_shop(sim)

        for ci, sc in enumerate(_ITEM_FILTER_CATEGORIES):
            sel = cur_shop_cat == sc
            sx = 0.145 + ci * 0.115
            make_icon_quad(
                modal_root,
                filter_icon_id(sc),
                scale=(0.024, 0.024),
                position=(sx - 0.041, 0.305, -0.002),
                tint=_ICON_WHITE,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            Button(
                parent=modal_root,
                text=_filter_btn_label(sc),
                scale=(0.078, 0.042),
                position=(sx + 0.013, 0.305, 0.0),
                color=BORDER_GOLD if sel else BTN_DEFAULT,
                text_color=TEXT_ON_GOLD if sel else TEXT_PRIMARY,
                text_size=0.54,
                **_click_kw(lambda c=sc: _switch_shop_cat(c)),
            )

        inv = _safe_getattr(sim, "inventory", None)
        count_fn = _safe_getattr(inv, "count_item", None)

        def _select_info(iid: str) -> None:
            self._selected_info_id = iid
            self.show_shop(sim)

        total_pages = 1
        cur_page = 0

        if cur_tab == "buy":
            catalog_fn = _safe_getattr(sim, "shop_catalog", None)
            raw_catalog: object = []
            if callable(catalog_fn):
                try:
                    raw_catalog = catalog_fn()
                except Exception:  # noqa: BLE001
                    raw_catalog = []
            if isinstance(raw_catalog, (str, bytes, bytearray)):
                catalog_iter: list[object] = []
            else:
                try:
                    catalog_iter = list(raw_catalog)  # type: ignore[arg-type]
                except Exception:  # noqa: BLE001
                    catalog_iter = []
            catalog: list[tuple[str, object]] = []
            for entry in catalog_iter:
                iid = _safe_getattr(entry, "item_id", None)
                if isinstance(iid, str) and iid in ITEMS and _item_matches_filter(iid, cur_shop_cat):
                    catalog.append((iid, entry))
            if not catalog:
                self._shop_page = 0
                Text(
                    parent=modal_root,
                    text=tr("label.shop_empty_filter"),
                    position=(0, 0.05),
                    origin=(0, 0),
                    scale=0.76,
                    color=TEXT_MUTED,
                )
            else:
                total_pages = max(1, (len(catalog) + _SHOP_PER_PAGE - 1) // _SHOP_PER_PAGE)
                cur_page = max(0, min(_safe_int_value(getattr(self, "_shop_page", 0)) or 0, total_pages - 1))
                self._shop_page = cur_page
                start = cur_page * _SHOP_PER_PAGE
                for offset, (iid, entry) in enumerate(catalog[start : start + _SHOP_PER_PAGE]):
                    idef = ITEMS[iid]
                    y = 0.225 - offset * 0.070
                    cat_raw = _safe_getattr(entry, "category", "material")
                    cat_lbl = tr("label.shop_cat_consumable") if cat_raw == "consumable" else tr("label.shop_cat_material")
                    price = max(1, _safe_int_value(_safe_getattr(entry, "buy_price", 1)) or 1)
                    owned = 0
                    if callable(count_fn):
                        try:
                            owned = max(0, _safe_int_value(count_fn(iid)) or 0)
                        except Exception:  # noqa: BLE001
                            owned = 0
                    make_icon_quad(
                        modal_root,
                        item_icon_id(iid),
                        scale=(0.044, 0.044),
                        position=(-0.635, y, -0.002),
                        fallback_color=hex_color(idef.color_hex),
                        tint=_ICON_WHITE,
                        empty_color=_ICON_CLEAR,
                        entity_cls=Entity,
                        texture_cls=Texture,
                        color_ns=color,
                    )
                    Text(
                        parent=modal_root,
                        text=tr("label.shop_buy_row", cat=cat_lbl, name=tr(idef.name_key), price=price, owned=owned),
                        position=(-0.605, y + 0.010),
                        scale=0.64,
                        color=TEXT_PRIMARY,
                    )
                    Button(
                        parent=modal_root,
                        text=tr("btn.info"),
                        scale=(0.085, 0.044),
                        position=(0.27, y),
                        color=BTN_DEFAULT,
                        text_color=TEXT_PRIMARY,
                        text_size=0.58,
                        **_click_kw(lambda target_iid=iid: _select_info(target_iid)),
                    )
                    can_buy_1 = safe_gold >= price
                    btn_buy_1 = Button(
                        parent=modal_root,
                        text=tr("btn.shop_buy_1"),
                        scale=(0.145, 0.044),
                        position=(0.405, y),
                        color=ACCENT_CRAFT if can_buy_1 else BTN_DISABLED,
                        text_color=TEXT_PRIMARY if can_buy_1 else TEXT_DISABLED,
                        text_size=0.58,
                        disabled=not can_buy_1,
                        **_click_kw((lambda target_iid=iid: self._trigger_shop_buy(target_iid, 1)) if can_buy_1 else None),
                    )
                    btn_buy_1.disabled = not can_buy_1
                    can_buy_5 = safe_gold >= price * 5
                    btn_buy_5 = Button(
                        parent=modal_root,
                        text=tr("btn.shop_buy_5"),
                        scale=(0.095, 0.044),
                        position=(0.545, y),
                        color=BORDER_GOLD if can_buy_5 else BTN_DISABLED,
                        text_color=TEXT_ON_GOLD if can_buy_5 else TEXT_DISABLED,
                        text_size=0.58,
                        disabled=not can_buy_5,
                        **_click_kw((lambda target_iid=iid: self._trigger_shop_buy(target_iid, 5)) if can_buy_5 else None),
                    )
                    btn_buy_5.disabled = not can_buy_5
        else:
            sellables = [row for row in _collect_sellable_inventory(sim) if _item_matches_filter(row[0], cur_shop_cat)]
            if not sellables:
                self._shop_page = 0
                Text(
                    parent=modal_root,
                    text=tr("label.shop_sell_empty"),
                    position=(0, 0.05),
                    origin=(0, 0),
                    scale=0.76,
                    color=TEXT_MUTED,
                )
            else:
                total_pages = max(1, (len(sellables) + _SHOP_PER_PAGE - 1) // _SHOP_PER_PAGE)
                cur_page = max(0, min(_safe_int_value(getattr(self, "_shop_page", 0)) or 0, total_pages - 1))
                self._shop_page = cur_page
                start = cur_page * _SHOP_PER_PAGE
                for offset, (iid, owned, unit_price) in enumerate(sellables[start : start + _SHOP_PER_PAGE]):
                    idef = ITEMS[iid]
                    y = 0.225 - offset * 0.070
                    make_icon_quad(
                        modal_root,
                        item_icon_id(iid),
                        scale=(0.044, 0.044),
                        position=(-0.635, y, -0.002),
                        fallback_color=hex_color(idef.color_hex),
                        tint=_ICON_WHITE,
                        empty_color=_ICON_CLEAR,
                        entity_cls=Entity,
                        texture_cls=Texture,
                        color_ns=color,
                    )
                    Text(
                        parent=modal_root,
                        text=tr("label.shop_sell_row", name=tr(idef.name_key), owned=owned, price=unit_price),
                        position=(-0.605, y + 0.010),
                        scale=0.64,
                        color=TEXT_PRIMARY,
                    )
                    Button(
                        parent=modal_root,
                        text=tr("btn.info"),
                        scale=(0.080, 0.044),
                        position=(0.18, y),
                        color=BTN_DEFAULT,
                        text_color=TEXT_PRIMARY,
                        text_size=0.56,
                        on_click=lambda target_iid=iid: _select_info(target_iid),
                    )
                    btn_sell_1 = Button(
                        parent=modal_root,
                        text=tr("btn.shop_sell_1"),
                        scale=(0.135, 0.044),
                        position=(0.305, y),
                        color=ACCENT_CRAFT,
                        text_color=TEXT_PRIMARY,
                        text_size=0.56,
                        on_click=lambda target_iid=iid: self._trigger_shop_sell(target_iid, 1),
                    )
                    btn_sell_1.disabled = False
                    can_sell_5 = owned >= 5
                    btn_sell_5 = Button(
                        parent=modal_root,
                        text=tr("btn.shop_sell_5"),
                        scale=(0.085, 0.044),
                        position=(0.430, y),
                        color=BORDER_GOLD if can_sell_5 else BTN_DISABLED,
                        text_color=TEXT_ON_GOLD if can_sell_5 else TEXT_DISABLED,
                        text_size=0.56,
                        disabled=not can_sell_5,
                        **_click_kw((lambda target_iid=iid: self._trigger_shop_sell(target_iid, 5)) if can_sell_5 else None),
                    )
                    btn_sell_5.disabled = not can_sell_5
                    sell_all_qty = min(owned, _SHOP_MAX_SELL_QTY)
                    btn_sell_all = Button(
                        parent=modal_root,
                        text=tr("btn.shop_sell_all"),
                        scale=(0.140, 0.044),
                        position=(0.560, y),
                        color=ACCENT_INN,
                        text_color=TEXT_ON_GOLD,
                        text_size=0.56,
                        on_click=lambda target_iid=iid, q=sell_all_qty: self._trigger_shop_sell(target_iid, q),
                    )
                    btn_sell_all.disabled = False

        if total_pages > 1:
            def _turn_shop(delta: int) -> None:
                self._shop_page = (cur_page + delta) % total_pages
                self.show_shop(sim)

            Button(
                parent=modal_root,
                text=tr("btn.prev"),
                scale=(0.11, 0.046),
                position=(-0.52, -0.275),
                color=BTN_DEFAULT,
                text_color=TEXT_PRIMARY,
                on_click=lambda: _turn_shop(-1),
            )
            Text(
                parent=modal_root,
                text=tr("label.page_indicator", page=cur_page + 1, total=total_pages),
                position=(-0.36, -0.275),
                origin=(0, 0),
                scale=0.78,
                color=TEXT_PRIMARY,
            )
            Button(
                parent=modal_root,
                text=tr("btn.next"),
                scale=(0.11, 0.046),
                position=(-0.20, -0.275),
                color=BTN_DEFAULT,
                text_color=TEXT_PRIMARY,
                on_click=lambda: _turn_shop(1),
            )

        self._render_item_tooltip(getattr(self, "_selected_info_id", None))

    def show_portal(self, sim: SimulationEngine) -> None:
        self._last_sim = sim
        self._reset_modal_flags()
        modal_root = getattr(self, "modal_root", None)
        if modal_root is None:
            return
        self._begin_modal(modal_root)
        _make_panel(modal_root, (0.94, 0.68), (0, 0.02), border=ACCENT_PORTAL)
        Text(parent=modal_root, text=tr("label.portal_title"), position=(-0.42, 0.30), scale=1.12, color=ACCENT_PORTAL)
        Button(
            parent=modal_root,
            text="X",
            scale=(0.055, 0.048),
            position=(0.42, 0.30),
            color=ACCENT_DANGER,
            text_color=TEXT_PRIMARY,
            **_click_kw(getattr(self, "on_resume", None)),
        )

        list_fn = _safe_getattr(sim, "list_portals", None)
        raw_portals: object = []
        if callable(list_fn):
            try:
                raw_portals = list_fn()
            except Exception:  # noqa: BLE001
                raw_portals = []
        if isinstance(raw_portals, (str, bytes, bytearray)):
            portal_iter: list[object] = []
        else:
            try:
                portal_iter = list(raw_portals)  # type: ignore[arg-type]
            except Exception:  # noqa: BLE001
                portal_iter = []
        portals = [
            info
            for info in portal_iter
            if info is not None
            and not isinstance(info, (bool, int, float, str, bytes, bytearray, list, dict, set, tuple))
        ]
        if not portals:
            self._portal_page = 0
            Text(
                parent=modal_root,
                text=tr("label.portal_empty"),
                position=(0, 0.04),
                origin=(0, 0),
                scale=0.78,
                color=TEXT_MUTED,
            )
            return

        visited_cnt = sum(1 for info in portals if _safe_bool(_safe_getattr(info, "discovered", False)))
        Text(
            parent=modal_root,
            text=tr("label.portal_subtitle", visited=visited_cnt, total=len(portals)),
            position=(-0.42, 0.245),
            scale=0.68,
            color=TEXT_MUTED,
        )

        total_pages = max(1, (len(portals) + _PORTAL_PER_PAGE - 1) // _PORTAL_PER_PAGE)
        cur_page = max(0, min(_safe_int_value(getattr(self, "_portal_page", 0)) or 0, total_pages - 1))
        self._portal_page = cur_page
        start = cur_page * _PORTAL_PER_PAGE

        for offset, info in enumerate(portals[start : start + _PORTAL_PER_PAGE]):
            y = 0.175 - offset * 0.068
            sid = _safe_getattr(info, "settlement_id", "")
            kind_lbl = _settlement_kind_label(_safe_getattr(info, "kind", "village"))
            name = _safe_getattr(info, "name", "")
            if not isinstance(name, str) or not name:
                name = kind_lbl
            biome_id = _safe_getattr(info, "biome", None)
            biome_name = tr(BIOMES[biome_id].name_key) if isinstance(biome_id, (BiomeId, str)) and biome_id in BIOMES else ""
            dist_val = _safe_nonneg_finite(_safe_getattr(info, "distance", 0.0), 0.0)
            px_i = _safe_int_value(_safe_getattr(info, "x", 0)) or 0
            pz_i = _safe_int_value(_safe_getattr(info, "z", 0)) or 0
            is_current = _safe_bool(_safe_getattr(info, "is_current", False))
            discovered = _safe_bool(_safe_getattr(info, "discovered", False))
            if is_current:
                state_lbl = tr("label.portal_state_current")
                btn_col = BTN_DISABLED
                txt_col = TEXT_DISABLED
            elif discovered:
                state_lbl = tr("label.portal_state_visited")
                btn_col = ACCENT_CRAFT
                txt_col = TEXT_PRIMARY
            else:
                state_lbl = tr("label.portal_state_unvisited")
                btn_col = BTN_DEFAULT
                txt_col = TEXT_PRIMARY
            row_txt = tr(
                "label.portal_row",
                kind=kind_lbl,
                name=name,
                biome=biome_name,
                dist=int(round(min(dist_val, float(_MAX_HUD_INT)))),
                x=px_i,
                z=pz_i,
                state=state_lbl,
            )
            clickable = (not is_current) and isinstance(sid, str) and bool(sid)
            btn = Button(
                parent=modal_root,
                text=row_txt,
                scale=(0.82, 0.054),
                position=(0, y),
                color=btn_col,
                text_color=txt_col,
                text_size=0.58,
                disabled=not clickable,
                **_click_kw((lambda target_sid=sid: self._trigger_portal_travel(target_sid)) if clickable else None),
            )
            btn.disabled = not clickable

        if total_pages > 1:
            def _turn_portal(delta: int) -> None:
                self._portal_page = (cur_page + delta) % total_pages
                self.show_portal(sim)

            Button(
                parent=modal_root,
                text=tr("btn.prev"),
                scale=(0.11, 0.046),
                position=(-0.15, -0.255),
                color=BTN_DEFAULT,
                text_color=TEXT_PRIMARY,
                on_click=lambda: _turn_portal(-1),
            )
            Text(
                parent=modal_root,
                text=tr("label.page_indicator", page=cur_page + 1, total=total_pages),
                position=(0, -0.255),
                origin=(0, 0),
                scale=0.80,
                color=TEXT_PRIMARY,
            )
            Button(
                parent=modal_root,
                text=tr("btn.next"),
                scale=(0.11, 0.046),
                position=(0.15, -0.255),
                color=BTN_DEFAULT,
                text_color=TEXT_PRIMARY,
                on_click=lambda: _turn_portal(1),
            )

    def show_inn(self, sim: SimulationEngine) -> None:
        self._last_sim = sim
        self._reset_modal_flags()
        modal_root = getattr(self, "modal_root", None)
        if modal_root is None:
            return
        self._begin_modal(modal_root)
        _make_panel(modal_root, (0.74, 0.50), (0, 0.02), border=ACCENT_INN)

        settlement_name = _resolve_settlement_name(sim, default_kind="inn")
        active_sid = _safe_getattr(sim, "active_settlement_id", None)
        target_sid = active_sid if isinstance(active_sid, str) and active_sid else None

        Text(
            parent=modal_root,
            text=tr("label.inn_title", name=settlement_name),
            position=(-0.32, 0.210),
            scale=1.08,
            color=ACCENT_INN,
        )
        Button(
            parent=modal_root,
            text="X",
            scale=(0.055, 0.048),
            position=(0.32, 0.210),
            color=ACCENT_DANGER,
            text_color=TEXT_PRIMARY,
            **_click_kw(getattr(self, "on_resume", None)),
        )
        Text(
            parent=modal_root,
            text=tr("label.inn_desc"),
            position=(0, 0.125),
            origin=(0, 0),
            scale=0.70,
            color=TEXT_PRIMARY,
        )

        p = _safe_getattr(sim, "player", None)
        max_hp = _safe_effective_max_hp(sim, p)
        raw_hp = _safe_finite_float(_safe_getattr(p, "hp", None), float("nan"))
        cur_hp = max(0.0, raw_hp) if math.isfinite(raw_hp) else max_hp
        max_st = _safe_effective_max_stamina(sim, p)
        raw_st = _safe_finite_float(_safe_getattr(p, "stamina", None), float("nan"))
        cur_st = max(0.0, raw_st) if math.isfinite(raw_st) else 0.0
        raw_max_hg = _safe_finite_float(_safe_getattr(p, "max_hunger", 100.0), 100.0)
        max_hg = raw_max_hg if raw_max_hg > 0.0 else 100.0
        raw_hg = _safe_finite_float(_safe_getattr(p, "hunger", None), float("nan"))
        cur_hg = max(0.0, raw_hg) if math.isfinite(raw_hg) else 0.0
        safe_gold = _safe_gold_value(_safe_getattr(p, "gold", 0))

        Text(
            parent=modal_root,
            text=tr(
                "label.inn_status",
                hp=_safe_clamped_int(cur_hp, 0, lo=0),
                max_hp=_safe_clamped_int(max_hp, 100, lo=1),
                st=_safe_clamped_int(cur_st, 0, lo=0),
                max_st=_safe_clamped_int(max_st, 100, lo=1),
                hg=_safe_clamped_int(cur_hg, 0, lo=0),
                max_hg=_safe_clamped_int(max_hg, 100, lo=1),
            ),
            position=(0, 0.040),
            origin=(0, 0),
            scale=0.70,
            color=ACCENT_INFO,
        )
        Text(
            parent=modal_root,
            text=tr("label.gold_amount", gold=safe_gold),
            position=(0, -0.004),
            origin=(0, 0),
            scale=0.68,
            color=GOLD_COLOR,
        )
        Button(
            parent=modal_root,
            text=tr("btn.inn_rest"),
            scale=(0.56, 0.050),
            position=(0, -0.068),
            color=ACCENT_CRAFT,
            text_color=TEXT_PRIMARY,
            text_size=0.64,
            on_click=lambda sid=target_sid: self._trigger_inn_rest(sid, False),
        )
        Button(
            parent=modal_root,
            text=tr("btn.inn_sleep_morning"),
            scale=(0.56, 0.050),
            position=(0, -0.132),
            color=ACCENT_INN,
            text_color=TEXT_ON_GOLD,
            text_size=0.64,
            on_click=lambda sid=target_sid: self._trigger_inn_rest(sid, True),
        )
        Button(
            parent=modal_root,
            text=tr("btn.close"),
            scale=(0.24, 0.046),
            position=(0, -0.194),
            color=BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            text_size=0.66,
            **_click_kw(getattr(self, "on_resume", None)),
        )

    def show_skills(self, sim: SimulationEngine) -> None:
        """15종 액티브 스킬 해금 현황과 4슬롯(R/V/C/X) 로드아웃 장착·해제 모달을 표시한다."""
        self._last_sim = sim
        self._reset_modal_flags()
        self._skills_open = True
        modal_root = getattr(self, "modal_root", None)
        if modal_root is None:
            return
        self._begin_modal(modal_root)
        _make_panel(modal_root, (1.18, 0.80), (0, 0.02), border=ACCENT_INFO)
        Text(parent=modal_root, text=tr("label.skills_title"), position=(-0.54, 0.375), scale=1.10, color=BORDER_GOLD)
        Button(
            parent=modal_root,
            text="X",
            scale=(0.055, 0.048),
            position=(0.54, 0.375),
            color=ACCENT_DANGER,
            text_color=TEXT_PRIMARY,
            **_click_kw(getattr(self, "on_resume", None)),
        )

        p = _safe_getattr(sim, "player", None)
        raw_unlocked = _safe_getattr(p, "unlocked_skills", None)
        if isinstance(raw_unlocked, (set, frozenset, list, tuple)):
            unlocked_set = {s for s in raw_unlocked if isinstance(s, str) and s in SKILLS}
        else:
            unlocked_set = set(DEFAULT_UNLOCKED_SKILLS)

        raw_eq = _safe_getattr(p, "equipped_skills", None)
        if isinstance(raw_eq, (list, tuple)):
            equipped_list = [
                (raw_eq[i] if i < len(raw_eq) and isinstance(raw_eq[i], str) and raw_eq[i] in SKILLS else "")
                for i in range(4)
            ]
        else:
            equipped_list = [
                (DEFAULT_EQUIPPED_SKILLS[i] if i < len(DEFAULT_EQUIPPED_SKILLS) else "")
                for i in range(4)
            ]

        sel_slot = _safe_int_value(getattr(self, "_skills_selected_slot", 0), lo=0, hi=3)
        if sel_slot is None:
            sel_slot = 0
        self._skills_selected_slot = sel_slot

        Text(
            parent=modal_root,
            text=tr("label.skills_equipped_hdr", slot=_SKILL_HOTKEYS[sel_slot]),
            position=(-0.54, 0.322),
            scale=0.68,
            color=ACCENT_INFO,
        )

        def _select_slot(idx: int) -> None:
            self._skills_selected_slot = idx
            self.show_skills(sim)

        def _do_unequip(idx: int) -> None:
            cb = getattr(self, "on_unequip_skill", None)
            if callable(cb):
                cb(idx)
            else:
                un_fn = _safe_getattr(sim, "unequip_skill", None)
                if callable(un_fn):
                    un_fn(idx)
                self.show_skills(sim)

        def _do_equip(sid: str) -> None:
            cb = getattr(self, "on_equip_skill", None)
            if callable(cb):
                cb(sel_slot, sid)
            else:
                eq_fn = _safe_getattr(sim, "equip_skill", None)
                if callable(eq_fn):
                    eq_fn(sel_slot, sid)
                self.show_skills(sim)

        # 상단 4개 장착 슬롯 (R / V / C / X)
        for idx, key_lbl in enumerate(_SKILL_HOTKEYS):
            sx = -0.39 + idx * 0.26
            cur_sid = equipped_list[idx]
            sdef = SKILLS.get(cur_sid) if cur_sid else None
            is_sel = idx == sel_slot
            slot_txt = (
                f"[{key_lbl}] {tr(sdef.name_key)}"
                if sdef is not None
                else tr("label.skill_slot_empty", hotkey=key_lbl)
            )
            if sdef is not None:
                Entity(
                    parent=modal_root,
                    model="quad",
                    scale=(0.034, 0.034),
                    position=(sx - 0.102, 0.268, 0.002),
                    color=BG_PANEL_DARK,
                )
                make_icon_quad(
                    modal_root,
                    skill_icon_id(cur_sid),
                    scale=(0.032, 0.032),
                    position=(sx - 0.102, 0.268, -0.002),
                    tint=_ICON_WHITE,
                    empty_color=_ICON_CLEAR,
                    entity_cls=Entity,
                    texture_cls=Texture,
                    color_ns=color,
                )
                btn_scale = (0.206, 0.046)
                btn_pos = (sx + 0.019, 0.268, 0.0)
            else:
                btn_scale = (0.24, 0.046)
                btn_pos = (sx, 0.268, 0.0)
            Button(
                parent=modal_root,
                text=slot_txt,
                scale=btn_scale,
                position=btn_pos,
                color=BORDER_GOLD if is_sel else (SKILL_READY_BG if sdef is not None else SLOT_BG),
                text_color=TEXT_ON_GOLD if is_sel else (TEXT_PRIMARY if sdef is not None else TEXT_MUTED),
                text_size=0.54,
                **_click_kw(lambda i=idx: _select_slot(i)),
            )
            has_skill = sdef is not None
            ubtn = Button(
                parent=modal_root,
                text=tr("btn.skill_unequip"),
                scale=(0.11, 0.032),
                position=(sx, 0.222),
                color=ACCENT_DANGER if has_skill else BTN_DISABLED,
                text_color=TEXT_PRIMARY if has_skill else TEXT_DISABLED,
                text_size=0.52,
                disabled=not has_skill,
                **_click_kw((lambda i=idx: _do_unequip(i)) if has_skill else None),
            )
            ubtn.disabled = not has_skill

        all_skills = list(SKILLS.values())
        Text(
            parent=modal_root,
            text=tr("label.skills_list_hdr", unlocked=len(unlocked_set), total=len(all_skills)),
            position=(-0.54, 0.172),
            scale=0.70,
            color=TEXT_PRIMARY,
        )

        total_pages = max(1, (len(all_skills) + _SKILLS_PER_PAGE - 1) // _SKILLS_PER_PAGE)
        cur_page = max(0, min(_safe_int_value(getattr(self, "_skills_page", 0)) or 0, total_pages - 1))
        self._skills_page = cur_page
        start = cur_page * _SKILLS_PER_PAGE
        page_skills = all_skills[start : start + _SKILLS_PER_PAGE]

        for offset, sdef in enumerate(page_skills):
            y = 0.118 - offset * 0.064
            sid = sdef.skill_id
            is_unlocked = sid in unlocked_set
            is_equipped = sid in equipped_list
            if is_equipped:
                tag = tr("label.skill_equipped_tag")
                row_col = BORDER_GOLD
            elif is_unlocked:
                tag = tr("label.skill_unlocked_tag")
                row_col = TEXT_PRIMARY
            else:
                tag = tr("label.skill_locked")
                row_col = TEXT_MUTED

            cost_str = tr("label.skill_cost", cost=int(sdef.stamina_cost))
            unlock_req = ""
            if not is_unlocked:
                ulv = getattr(sdef, "unlock_level", 1)
                if isinstance(ulv, int) and ulv > 1:
                    unlock_req = f" · {tr('label.skill_unlock_lv', lv=ulv)}"
                else:
                    unlock_req = f" · {tr('label.skill_unlock_tome')}"
            Entity(
                parent=modal_root,
                model="quad",
                scale=(0.044, 0.044),
                position=(-0.520, y, 0.002),
                color=BG_PANEL_DARK,
            )
            make_icon_quad(
                modal_root,
                skill_icon_id(sid),
                scale=(0.042, 0.042),
                position=(-0.520, y, -0.002),
                tint=_ICON_WHITE if is_unlocked else _ICON_LOCKED_COLOR,
                empty_color=_ICON_CLEAR,
                entity_cls=Entity,
                texture_cls=Texture,
                color_ns=color,
            )
            row_txt = f"{tag} {tr(sdef.name_key)} · {cost_str} · {sdef.cooldown:.0f}s{unlock_req}"
            Text(
                parent=modal_root,
                text=row_txt,
                position=(-0.486, y + 0.008),
                scale=0.58,
                color=row_col,
            )
            ebtn = Button(
                parent=modal_root,
                text=tr("btn.skill_equip"),
                scale=(0.135, 0.044),
                position=(0.46, y),
                color=ACCENT_CRAFT if is_unlocked else BTN_DISABLED,
                text_color=TEXT_PRIMARY if is_unlocked else TEXT_DISABLED,
                text_size=0.54,
                disabled=not is_unlocked,
                **_click_kw((lambda target_sid=sid: _do_equip(target_sid)) if is_unlocked else None),
            )
            ebtn.disabled = not is_unlocked

        if total_pages > 1:
            def _turn_sk(delta: int) -> None:
                self._skills_page = (cur_page + delta) % total_pages
                self.show_skills(sim)

            Button(parent=modal_root, text=tr("btn.prev"), scale=(0.10, 0.042), position=(-0.22, -0.305), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.56, **_click_kw(lambda: _turn_sk(-1)))
            Text(parent=modal_root, text=tr("label.page_indicator", page=cur_page + 1, total=total_pages), position=(-0.08, -0.305), origin=(0, 0), scale=0.74, color=TEXT_PRIMARY)
            Button(parent=modal_root, text=tr("btn.next"), scale=(0.10, 0.042), position=(0.06, -0.305), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, text_size=0.56, **_click_kw(lambda: _turn_sk(1)))

        Button(
            parent=modal_root,
            text=tr("btn.close"),
            scale=(0.18, 0.044),
            position=(0.44, -0.305),
            color=BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            text_size=0.60,
            **_click_kw(getattr(self, "on_resume", None)),
        )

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
        gold_txt = _safe_getattr(self, "_gold_txt", None)
        if gold_txt is not None:
            safe_gold = _safe_gold_value(_safe_getattr(p, "gold", 0))
            _set_text_if_changed(gold_txt, tr("label.gold_amount", gold=safe_gold))
        eq_def_fn = _safe_getattr(sim, "effective_armor_defense", None)
        eq_def_raw: object = 0
        if callable(eq_def_fn):
            try:
                eq_def_raw = eq_def_fn()
            except Exception:  # noqa: BLE001
                eq_def_raw = 0
        eq_def = _safe_clamped_int(eq_def_raw, 0, lo=0)

        w_atk_raw: object = 0.0
        eff_w_fn = _safe_getattr(sim, "effective_weapon", None)
        if callable(eff_w_fn):
            try:
                w_res = eff_w_fn()
                if isinstance(w_res, (tuple, list)) and w_res:
                    w_atk_raw = w_res[0]
            except Exception:  # noqa: BLE001
                w_atk_raw = 0.0
        atk_timer = _safe_nonneg_finite(_safe_getattr(p, "buff_attack_timer", 0.0), 0.0)
        spd_timer = _safe_nonneg_finite(_safe_getattr(p, "buff_speed_timer", 0.0), 0.0)
        raw_atk_mult = _safe_finite_float(_safe_getattr(p, "buff_attack_mult", 1.0), 1.0)
        atk_mult_valid = raw_atk_mult if raw_atk_mult > 0.0 else 1.0
        raw_spd_mult = _safe_finite_float(_safe_getattr(p, "buff_speed_mult", 1.0), 1.0)
        spd_mult_valid = raw_spd_mult if raw_spd_mult > 0.0 else 1.0

        p_base_atk_clamped = max(-float(_MAX_HUD_INT), min(float(_MAX_HUD_INT), _safe_finite_float(_safe_getattr(p, "base_attack", 0.0), 0.0)))
        w_atk_clamped = max(-float(_MAX_HUD_INT), min(float(_MAX_HUD_INT), _safe_finite_float(w_atk_raw, 0.0)))
        base_plus_w = p_base_atk_clamped + w_atk_clamped
        if not math.isfinite(base_plus_w):
            base_plus_w = 1.0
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
        if not math.isfinite(raw_atk):
            raw_atk = 1.0
        total_atk = max(1, round(min(float(_MAX_HUD_INT), max(0.0, raw_atk))))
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
        buffs_fn = _safe_getattr(sim, "trophy_buff_summary", None)
        raw_buffs: object = {}
        if callable(buffs_fn):
            try:
                raw_buffs = buffs_fn()
            except Exception:  # noqa: BLE001
                raw_buffs = {}
        buffs = raw_buffs if isinstance(raw_buffs, dict) else {}
        if _safe_finite_float(buffs.get("champion", 0.0), 0.0) > 0.0:
            _set_text_if_changed(self._aura_txt, tr("label.tracker_champion"))
            _set_color_if_changed(self._aura_txt, BORDER_GOLD)
        else:
            _set_text_if_changed(
                self._aura_txt,
                tr(
                    "label.tracker_aura",
                    hp=_safe_clamped_int(buffs.get("max_hp_bonus", 0.0), 0, lo=0),
                    df=_safe_clamped_int(buffs.get("defense_bonus", 0.0), 0, lo=0),
                    atk=_safe_clamped_int(buffs.get("attack_bonus", 0.0), 0, lo=0),
                ),
            )
            _set_color_if_changed(self._aura_txt, ACCENT_INFO)

        # 분리된 공격 / 이속 버프 배지
        buff_atk_icon = _safe_getattr(self, "_buff_atk_icon", None)
        if has_atk_buff:
            _set_enabled_if_changed(self._buff_atk_txt, True)
            if buff_atk_icon is not None:
                _set_enabled_if_changed(buff_atk_icon, True)
            _set_bg_text(self._buff_atk_txt, tr("label.buff_atk_badge", sec=math.ceil(min(atk_timer, float(_MAX_HUD_INT))), atk=atk_mult))
        else:
            _set_enabled_if_changed(self._buff_atk_txt, False)
            if buff_atk_icon is not None:
                _set_enabled_if_changed(buff_atk_icon, False)
            _set_bg_text(self._buff_atk_txt, "")
        buff_spd_icon = _safe_getattr(self, "_buff_spd_icon", None)
        if spd_timer > 0.0:
            _set_enabled_if_changed(self._buff_spd_txt, True)
            if buff_spd_icon is not None:
                _set_enabled_if_changed(buff_spd_icon, True)
            _set_bg_text(self._buff_spd_txt, tr("label.buff_spd_badge", sec=math.ceil(min(spd_timer, float(_MAX_HUD_INT))), spd=spd_mult_valid))
        else:
            _set_enabled_if_changed(self._buff_spd_txt, False)
            if buff_spd_icon is not None:
                _set_enabled_if_changed(buff_spd_icon, False)
            _set_bg_text(self._buff_spd_txt, "")

        # 활성 상태이상 인디케이터 바 (출혈/화상/냉기/빙결/중독/기절/보호막/가속/방어파괴, 엄격 dirty-check)
        st_bar = _safe_getattr(self, "_status_effect_txt", None)
        status_bgs = _safe_getattr(self, "_status_icon_bgs", None)
        status_icons = _safe_getattr(self, "_status_icons", None)
        status_badges = _safe_getattr(self, "_status_badge_txts", None)
        status_states = _safe_getattr(self, "_status_icon_states", None)
        if st_bar is not None:
            raw_effects = _safe_getattr(p, "status_effects", None)
            effect_tokens: list[str] | None = None
            status_entries: list[tuple[str, str, bool]] | None = None
            has_neg = False
            if isinstance(raw_effects, dict) and raw_effects:
                for sid_k, eff in raw_effects.items():
                    if not isinstance(sid_k, str) or eff is None:
                        continue
                    if isinstance(eff, dict):
                        raw_rem = eff.get("remaining", 0.0)
                        raw_pwr = eff.get("power", 0.0)
                        raw_stk = eff.get("stacks", 1)
                    else:
                        raw_rem = _safe_getattr(eff, "remaining", 0.0)
                        raw_pwr = _safe_getattr(eff, "power", 0.0)
                        raw_stk = _safe_getattr(eff, "stacks", 1)
                    rem = _safe_nonneg_finite(raw_rem, 0.0)
                    if rem <= 0.0:
                        continue
                    if effect_tokens is None:
                        effect_tokens = []
                        status_entries = []
                    rem_sec = math.ceil(min(rem, float(_MAX_HUD_INT)))
                    lbl = _status_label(sid_k)
                    if sid_k == "shield":
                        pwr = _safe_clamped_int(round(min(float(_MAX_HUD_INT), _safe_nonneg_finite(raw_pwr, 0.0))), 0, lo=0)
                        effect_tokens.append(f"{lbl} {pwr}({rem_sec}s)")
                        badge_txt = f"{pwr}·{rem_sec}s" if pwr > 0 else f"{rem_sec}s"
                        is_neg = False
                    else:
                        is_neg = sid_k != "haste"
                        if is_neg:
                            has_neg = True
                        stacks = _safe_int_value(raw_stk, lo=1, hi=99) or 1
                        if stacks > 1:
                            effect_tokens.append(f"{lbl}×{stacks}({rem_sec}s)")
                            badge_txt = f"{stacks}·{rem_sec}s"
                        else:
                            effect_tokens.append(f"{lbl}({rem_sec}s)")
                            badge_txt = f"{rem_sec}s"
                    if sid_k in STATUS_EFFECTS and status_entries is not None and len(status_entries) < _STATUS_ICON_POOL_SIZE:
                        status_entries.append((sid_k, badge_txt, is_neg))
            if effect_tokens:
                _set_enabled_if_changed(st_bar, True)
                _set_bg_text(st_bar, " · ".join(effect_tokens))
                _set_color_if_changed(st_bar, ACCENT_WARNING if has_neg else STAMINA_BAR)
                st_bg = getattr(st_bar, "background_entity", None)
                if st_bg is not None:
                    _set_color_if_changed(st_bg, STATUS_NEG_BG if has_neg else STATUS_POS_BG)
            else:
                _set_enabled_if_changed(st_bar, False)
                _set_bg_text(st_bar, "")

            if (
                isinstance(status_bgs, list)
                and isinstance(status_icons, list)
                and isinstance(status_badges, list)
                and isinstance(status_states, list)
            ):
                active_count = len(status_entries) if status_entries is not None else 0
                pool_len = min(len(status_bgs), len(status_icons), len(status_badges), len(status_states))
                for sidx in range(pool_len):
                    if sidx < active_count and status_entries is not None:
                        entry = status_entries[sidx]
                        if status_states[sidx] != entry:
                            sid_k, badge_txt, is_neg = entry
                            prev_st = status_states[sidx]
                            _set_enabled_if_changed(status_bgs[sidx], True)
                            _set_color_if_changed(status_bgs[sidx], STATUS_NEG_BG if is_neg else STATUS_POS_BG)
                            _set_enabled_if_changed(status_icons[sidx], True)
                            if prev_st is None or prev_st[0] != sid_k:
                                apply_icon_to_entity(
                                    status_icons[sidx],
                                    status_icon_id(sid_k),
                                    tint=_ICON_WHITE,
                                    empty_color=_ICON_CLEAR,
                                    texture_cls=Texture,
                                    color_ns=color,
                                )
                            _set_enabled_if_changed(status_badges[sidx], True)
                            _set_text_if_changed(status_badges[sidx], badge_txt)
                            status_states[sidx] = entry
                    elif status_states[sidx] is not None:
                        _set_enabled_if_changed(status_bgs[sidx], False)
                        _set_enabled_if_changed(status_icons[sidx], False)
                        _set_enabled_if_changed(status_badges[sidx], False)
                        _set_text_if_changed(status_badges[sidx], "")
                        apply_icon_to_entity(
                            status_icons[sidx],
                            None,
                            empty_color=_ICON_CLEAR,
                            texture_cls=Texture,
                            color_ns=color,
                        )
                        status_states[sidx] = None

        # 채굴 진행 게이지
        mining_needed = _safe_finite_float(_safe_getattr(p, "mining_needed", 0.0), 0.0)
        mining_progress = _safe_nonneg_finite(_safe_getattr(p, "mining_progress", 0.0), 0.0)
        if _safe_getattr(p, "mining_target", None) is not None and mining_needed > 0.0:
            _set_enabled_if_changed(self._mine_root, True)
            _set_scale_x_if_changed(self._mine_fill, 0.24 * max(0.0, min(1.0, mining_progress / mining_needed)))
        else:
            _set_enabled_if_changed(self._mine_root, False)

        # 상단 중앙 보스 HP 바 (메인보스·중간보스·레어보스 티어 배지 + 호위 수)
        boss_eid = _safe_getattr(active_boss, "enemy_id", None)
        bdef = ENEMIES.get(boss_eid) if isinstance(boss_eid, str) else None
        if active_boss is not None and bdef is not None:
            boss_hp = _safe_nonneg_finite(_safe_getattr(active_boss, "hp", 0.0), 0.0)
            raw_boss_max = _safe_finite_float(_safe_getattr(active_boss, "max_hp", 1.0), 1.0)
            boss_max_hp = raw_boss_max if raw_boss_max > 0.0 else 1.0
            raw_bphase = _safe_int_value(_safe_getattr(active_boss, "boss_phase", 1))
            boss_phase = max(1, min(99, raw_bphase)) if raw_bphase is not None else 1
            boss_tier = str(_safe_getattr(bdef, "tier", "main_boss"))
            if boss_tier == "rare_boss":
                tier_badge = tr("label.boss_tier_rare")
                bar_col = BOSS_BAR_P2 if boss_phase >= 2 else BOSS_BAR_RARE
            elif boss_tier == "mid_boss":
                tier_badge = tr("label.boss_tier_mid")
                bar_col = BOSS_BAR_P2 if boss_phase >= 2 else BOSS_BAR_MID
            else:
                tier_badge = tr("label.boss_tier_main")
                bar_col = BOSS_BAR_P2 if boss_phase >= 2 else BOSS_BAR_P1
            boss_ent_id = _safe_getattr(active_boss, "entity_id", None)
            escort_cnt = 0
            all_mobs = _safe_getattr(sim, "monsters", None)
            if isinstance(boss_ent_id, str) and boss_ent_id and isinstance(all_mobs, (list, tuple, set, frozenset)):
                for m in all_mobs:
                    if _safe_getattr(m, "escort_leader_id", None) == boss_ent_id and _safe_nonneg_finite(_safe_getattr(m, "hp", 0.0), 0.0) > 0.0:
                        escort_cnt += 1
            escort_suffix = f" · {tr('label.boss_escort_count', count=escort_cnt)}" if escort_cnt > 0 else ""
            boss_hp_i = _safe_clamped_int(boss_hp, 0, lo=0)
            boss_max_i = _safe_clamped_int(boss_max_hp, 1, lo=1)
            _set_enabled_if_changed(self._boss_root, True)
            _set_text_if_changed(
                self._boss_name_txt,
                f"{tier_badge} {tr(bdef.name_key)} [P{boss_phase}]{escort_suffix}  {boss_hp_i}/{boss_max_i}",
            )
            _set_scale_x_if_changed(self._boss_hp_fill, 0.56 * max(0.0, min(1.0, boss_hp / max(1.0, boss_max_hp))))
            _set_color_if_changed(self._boss_hp_fill, bar_col)
        else:
            _set_enabled_if_changed(self._boss_root, False)

        # 상단 중앙 안전지대 배지 (보스 HP 바 비활성 시에만 표시)
        sz_root = _safe_getattr(self, "_safe_zone_root", None)
        sz_txt = _safe_getattr(self, "_safe_zone_txt", None)
        if sz_root is not None and sz_txt is not None:
            sz_rec = None
            if pos_valid:
                sz_fn = _safe_getattr(sim, "safe_zone_at", None)
                if callable(sz_fn):
                    try:
                        sz_rec = sz_fn()
                    except Exception:  # noqa: BLE001
                        sz_rec = None
            sz_name = _safe_getattr(sz_rec, "name", None)
            if sz_rec is not None and isinstance(sz_name, str) and sz_name and active_boss is None:
                _set_enabled_if_changed(sz_root, True)
                _set_text_if_changed(sz_txt, tr("label.safe_zone_badge", name=sz_name))
            else:
                _set_enabled_if_changed(sz_root, False)
                _set_text_if_changed(sz_txt, "")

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
            vkind = _safe_getattr(veh, "kind", None)
            if vkind in ("minecart", "rowboat"):
                _set_enabled_if_changed(self._status_badge, True)
                _set_bg_text(self._status_badge, tr(f"label.riding_{vkind}"))
                _set_color_if_changed(self._status_badge, STAMINA_BAR)
            else:
                _set_enabled_if_changed(self._status_badge, False)
                _set_bg_text(self._status_badge, "")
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

        # 체력(증표 제단 가호 포함 effective_max_hp), 스태미나(effective_max_stamina), 허기, 경험치
        max_hp = _safe_effective_max_hp(sim, p)
        raw_hp = _safe_finite_float(_safe_getattr(p, "hp", None), float("nan"))
        cur_hp = max(0.0, raw_hp) if math.isfinite(raw_hp) else max_hp
        cur_hp_i = _safe_clamped_int(cur_hp, 0, lo=0)
        max_hp_i = _safe_clamped_int(max_hp, 100, lo=1)
        _set_scale_x_if_changed(self._hp_fill, 0.20 * max(0.0, min(1.0, cur_hp / max(1.0, max_hp))))
        _set_text_if_changed(self._hp_txt, f"{tr('label.hp')} {cur_hp_i}/{max_hp_i}")

        max_st = _safe_effective_max_stamina(sim, p)
        cur_st = _safe_nonneg_finite(_safe_getattr(p, "stamina", 0.0), 0.0)
        cur_st_i = _safe_clamped_int(cur_st, 0, lo=0)
        max_st_i = _safe_clamped_int(max_st, 100, lo=1)
        _set_scale_x_if_changed(self._st_fill, 0.20 * max(0.0, min(1.0, cur_st / max(1.0, max_st))))
        _set_text_if_changed(self._st_txt, f"{tr('label.stamina')} {cur_st_i}/{max_st_i}")

        raw_max_hg = _safe_finite_float(_safe_getattr(p, "max_hunger", 100.0), 100.0)
        max_hg = raw_max_hg if raw_max_hg > 0.0 else 100.0
        cur_hg = _safe_nonneg_finite(_safe_getattr(p, "hunger", 0.0), 0.0)
        cur_hg_i = _safe_clamped_int(cur_hg, 0, lo=0)
        _set_scale_x_if_changed(self._hg_fill, 0.20 * max(0.0, min(1.0, cur_hg / max(1.0, max_hg))))
        _set_text_if_changed(self._hg_txt, f"{tr('label.hunger')} {cur_hg_i}")

        req_xp = max(1, xp_to_next_level(safe_lv))
        raw_xp = _safe_int_value(_safe_getattr(p, "xp", 0), lo=0, hi=_MAX_HUD_INT)
        cur_xp = raw_xp if raw_xp is not None else 0
        xp_ratio = 1.0 if cur_xp >= req_xp else max(0.0, min(1.0, cur_xp / max(1, req_xp)))
        _set_scale_x_if_changed(self._xp_fill, 0.20 * xp_ratio)
        _set_text_if_changed(self._xp_txt, f"XP {cur_xp}/{req_xp}")

        raw_phase = _safe_getattr(_safe_getattr(clock, "phase", None), "value", "day")
        phase_val = raw_phase if raw_phase in ("day", "dusk", "night", "dawn") else "day"
        phase_icon = _safe_getattr(self, "_phase_icon", None)
        phase_icon_name = _PHASE_ICON_IDS.get(phase_val, "phase_day")
        if phase_icon is not None and _safe_getattr(self, "_last_phase_icon_id", None) != phase_icon_name:
            apply_icon_to_entity(
                phase_icon,
                ui_icon_id(phase_icon_name),
                tint=_ICON_WHITE,
                empty_color=_ICON_CLEAR,
                texture_cls=Texture,
                color_ns=color,
            )
            self._last_phase_icon_id = phase_icon_name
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

        # 스킬 4슬롯 (R/V/C/X) 동적 로드아웃 · 쿨타임 · 스태미나 소모 상태 표시 (엄격 dirty-check)
        skill_cds = _safe_getattr(p, "skill_cooldowns", None)
        raw_eq_skills = _safe_getattr(p, "equipped_skills", None)
        skill_btn_borders = _safe_getattr(self, "_skill_btn_borders", None)
        skill_icons = _safe_getattr(self, "_skill_icons", None)
        skill_icon_states = _safe_getattr(self, "_skill_icon_states", None)
        if not isinstance(getattr(self, "_skill_slot_ids", None), list) or len(self._skill_slot_ids) < len(self._skill_btns):
            self._skill_slot_ids = [sid for sid, _, _ in self._skill_btns]
        for slot_idx, (default_sid, key_lbl, btn) in enumerate(self._skill_btns):
            if isinstance(raw_eq_skills, (list, tuple)) and slot_idx < len(raw_eq_skills):
                cand = raw_eq_skills[slot_idx]
                cur_sid = cand if isinstance(cand, str) and cand in SKILLS else ""
            else:
                cur_sid = default_sid if default_sid in SKILLS else ""
            self._skill_slot_ids[slot_idx] = cur_sid
            sdef = SKILLS.get(cur_sid) if cur_sid else None
            if sdef is None:
                _set_color_if_changed(btn, SKILL_CD_BG)
                _set_text_color_if_changed(btn, SKILL_CD_TEXT)
                if isinstance(skill_btn_borders, list) and slot_idx < len(skill_btn_borders):
                    _set_color_if_changed(skill_btn_borders[slot_idx], SKILL_CD_BORDER)
                _set_text_if_changed(btn, tr("label.skill_slot_empty", hotkey=key_lbl))
                if (
                    isinstance(skill_icons, list)
                    and slot_idx < len(skill_icons)
                    and isinstance(skill_icon_states, list)
                    and slot_idx < len(skill_icon_states)
                    and skill_icon_states[slot_idx] != ("", True)
                ):
                    apply_icon_to_entity(
                        skill_icons[slot_idx],
                        None,
                        empty_color=_ICON_CLEAR,
                        texture_cls=Texture,
                        color_ns=color,
                    )
                    skill_icon_states[slot_idx] = ("", True)
                continue
            cd = _safe_nonneg_finite(skill_cds.get(cur_sid, 0.0), 0.0) if isinstance(skill_cds, dict) else 0.0
            low_stamina = cur_st < sdef.stamina_cost
            ready = cd <= 0.0 and not low_stamina
            _set_color_if_changed(btn, SKILL_READY_BG if ready else SKILL_CD_BG)
            _set_text_color_if_changed(btn, TEXT_PRIMARY if ready else SKILL_CD_TEXT)
            if isinstance(skill_btn_borders, list) and slot_idx < len(skill_btn_borders):
                _set_color_if_changed(skill_btn_borders[slot_idx], SKILL_READY_BORDER if ready else SKILL_CD_BORDER)
            if (
                isinstance(skill_icons, list)
                and slot_idx < len(skill_icons)
                and isinstance(skill_icon_states, list)
                and slot_idx < len(skill_icon_states)
            ):
                is_dim = not ready
                desired_sk_state = (cur_sid, is_dim)
                if skill_icon_states[slot_idx] != desired_sk_state:
                    apply_icon_to_entity(
                        skill_icons[slot_idx],
                        skill_icon_id(cur_sid),
                        tint=_ICON_DIM_COLOR if is_dim else _ICON_WHITE,
                        empty_color=_ICON_CLEAR,
                        texture_cls=Texture,
                        color_ns=color,
                    )
                    skill_icon_states[slot_idx] = desired_sk_state
            if cd > 0.0:
                _set_text_if_changed(btn, f"[{key_lbl}] {cd:.1f}s")
            else:
                cost_str = tr("label.skill_cost", cost=int(sdef.stamina_cost))
                _set_text_if_changed(btn, f"[{key_lbl}] {tr(sdef.name_key)} · {cost_str}")

        # 핫바 갱신 및 활성 슬롯 전체 이름 표시 (엄격 dirty-check)
        hotbar_icon_ids = _safe_getattr(self, "_hotbar_icon_ids", None)
        for i in range(HOTBAR_SIZE):
            _set_color_if_changed(self._hotbar_bgs[i], BORDER_GOLD if i == p.active_hotbar else BORDER_PANEL)
            st = sim.inventory.hotbar[i]
            if st and st.item_id in ITEMS:
                iid = st.item_id
                if not isinstance(hotbar_icon_ids, list) or i >= len(hotbar_icon_ids) or hotbar_icon_ids[i] != iid:
                    swatch = self._hotbar_swatches[i]
                    ok = apply_icon_to_entity(
                        swatch,
                        item_icon_id(iid),
                        tint=_ICON_WHITE,
                        empty_color=_ICON_CLEAR,
                        texture_cls=Texture,
                        color_ns=color,
                    )
                    if not ok:
                        _set_color_if_changed(swatch, color.hex(ITEMS[iid].color_hex))
                    if isinstance(hotbar_icon_ids, list) and i < len(hotbar_icon_ids):
                        hotbar_icon_ids[i] = iid
                st_qty = _safe_int_value(_safe_getattr(st, "quantity", 0), lo=0, hi=_MAX_HUD_INT) or 0
                _set_text_if_changed(self._hotbar_texts[i], str(st_qty) if st_qty > 1 else "")
            else:
                if not isinstance(hotbar_icon_ids, list) or i >= len(hotbar_icon_ids) or hotbar_icon_ids[i] is not None:
                    apply_icon_to_entity(
                        self._hotbar_swatches[i],
                        None,
                        empty_color=_ICON_CLEAR,
                        texture_cls=Texture,
                        color_ns=color,
                    )
                    if isinstance(hotbar_icon_ids, list) and i < len(hotbar_icon_ids):
                        hotbar_icon_ids[i] = None
                _set_text_if_changed(self._hotbar_texts[i], "")

        active_st = sim.active_item_stack()
        if active_st is not None and active_st.item_id in ITEMS:
            _set_enabled_if_changed(self._active_item_txt, True)
            _set_bg_text(self._active_item_txt, tr(ITEMS[active_st.item_id].name_key))
        else:
            _set_enabled_if_changed(self._active_item_txt, False)
            _set_bg_text(self._active_item_txt, "")

        # 미니맵 (0.5초마다, 카메라 회전 >= 5°, 또는 순간이동 등 큰 위치 이동 시 즉시 갱신)
        self._minimap_timer -= dt_f
        cur_yaw = _safe_finite_float(_safe_getattr(self, "cam_yaw", 45.0), 45.0) % 360.0
        last_yaw = _safe_getattr(self, "_minimap_last_yaw", None)
        yaw_dirty = (
            last_yaw is not None
            and abs(((cur_yaw - float(last_yaw) + 180.0) % 360.0) - 180.0) >= 5.0
        )
        pos_dirty = False
        prev_cache_key = _safe_getattr(self, "_minimap_cache_key", None)
        if isinstance(prev_cache_key, tuple) and len(prev_cache_key) >= 2:
            prev_qcx = _safe_int_value(prev_cache_key[0])
            prev_qcz = _safe_int_value(prev_cache_key[1])
            cur_ppos = _extract_valid_pos(_safe_getattr(p, "pos", None))
            if prev_qcx is not None and prev_qcz is not None and cur_ppos is not None:
                cur_qcx = (int(cur_ppos[0]) // 4) * 4
                cur_qcz = (int(cur_ppos[2]) // 4) * 4
                if abs(cur_qcx - prev_qcx) >= 16 or abs(cur_qcz - prev_qcz) >= 16:
                    pos_dirty = True
        if self._minimap_timer <= 0.0 or yaw_dirty or pos_dirty:
            self._minimap_timer = 0.5
            self._refresh_minimap(sim)

    def _refresh_minimap(self, sim: SimulationEngine) -> None:
        img = _safe_getattr(self, "_minimap_img", None)
        if img is None:
            return
        player_pos = _extract_valid_pos(_safe_getattr(_safe_getattr(sim, "player", None), "pos", None))
        if player_pos is None:
            return
        world = _safe_getattr(sim, "world", None)
        generator = _safe_getattr(world, "generator", None)
        sample_col = _safe_getattr(generator, "sample_column", None)
        if world is None or not callable(sample_col):
            return
        cx, cz = int(player_pos[0]), int(player_pos[2])
        # 4블록 격자로 베이스 지형 중심을 양자화해 1블록 보행마다 1024컬럼 재빌드되는 스파이크를 차단
        qcx = (cx // 4) * 4
        qcz = (cz // 4) * 4
        min_ccx, max_ccx = (qcx - 50) // CHUNK_SIZE, (qcx + 50) // CHUNK_SIZE
        min_ccz, max_ccz = (qcz - 50) // CHUNK_SIZE, (qcz + 50) // CHUNK_SIZE

        # 플레이어 주변 청크의 유효 지형 수정 델타만 단일 패스로 추출·검증해 캐시 키와 베이스 지형에 반영
        valid_deltas: list[tuple[int, int, int, int]] = []
        raw_deltas = _safe_getattr(world, "deltas", None)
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

        raw_seed = _safe_int_value(_safe_getattr(_safe_getattr(sim, "meta", None), "seed", 0), lo=-10**18, hi=10**18)
        seed_int = raw_seed if raw_seed is not None else 0
        cache_key = (qcx, qcz, seed_int, delta_fp)
        base_img = _safe_getattr(self, "_minimap_base_img", None)
        prev_cache_key = _safe_getattr(self, "_minimap_cache_key", None)
        if base_img is None or prev_cache_key != cache_key:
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

            # 결정론적 도로·다리 오버레이 (플레이어 블록 델타보다 먼저 그려 사용자 건축이 우선 표시되도록 유지)
            plan_base = _safe_getattr(world, "settlement_plan", None)
            road_kind_fn = _safe_getattr(plan_base, "road_cell_kind", None)
            raw_road_map = _safe_getattr(plan_base, "_road_cells_xz", None)
            use_fast_map = isinstance(raw_road_map, dict)
            if use_fast_map or callable(road_kind_fn):
                road_cache = _safe_getattr(self, "_minimap_road_cache", None)
                if not isinstance(road_cache, dict):
                    road_cache = {}
                    self._minimap_road_cache = road_cache
                plan_key = id(plan_base)
                road_get = raw_road_map.get if use_fast_map else None
                for my in range(32):
                    wz = qcz + (16 - my) * 3
                    for mx in range(32):
                        wx = qcx + (mx - 16) * 3
                        rck = (plan_key, wx, wz)
                        if rck in road_cache:
                            cell_kind = road_cache[rck]
                        else:
                            cell_kind = None
                            if road_get is not None:
                                for oz in (-1, 0, 1):
                                    rz = wz + oz
                                    for ox in (-1, 0, 1):
                                        rk = road_get((wx + ox, rz))
                                        if rk == "bridge":
                                            cell_kind = "bridge"
                                            break
                                        if rk == "road" and cell_kind is None:
                                            cell_kind = "road"
                                    if cell_kind == "bridge":
                                        break
                            else:
                                for oz in (-1, 0, 1):
                                    for ox in (-1, 0, 1):
                                        try:
                                            rk = road_kind_fn(wx + ox, wz + oz)
                                        except Exception:  # noqa: BLE001
                                            rk = None
                                        if rk == "bridge":
                                            cell_kind = "bridge"
                                            break
                                        if rk == "road" and cell_kind is None:
                                            cell_kind = "road"
                                    if cell_kind == "bridge":
                                        break
                            if len(road_cache) >= 4096:
                                road_cache.clear()
                            road_cache[rck] = cell_kind
                        if cell_kind == "bridge":
                            bpx[mx, my] = MINIMAP_BRIDGE_RGBA
                        elif cell_kind == "road":
                            bpx[mx, my] = MINIMAP_ROAD_RGBA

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

        base_img = _safe_getattr(self, "_minimap_base_img", None)
        if base_img is None:
            return
        img.paste(base_img)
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

        # 거점(도시·마을·여관)·포탈 마커 및 외곽 최인접 방향 핍 (동적 구조물·몬스터·플레이어보다 아래 계층)
        plan = _safe_getattr(world, "settlement_plan", None)
        plan_settlements = _safe_getattr(plan, "settlements", None)
        if isinstance(plan_settlements, (list, tuple)):
            nearest_offmap: dict[str, tuple[float, float, float]] = {}
            for rec in plan_settlements:
                kind = _safe_getattr(rec, "kind", None)
                sx_val = _safe_finite_float(_safe_getattr(rec, "center_x", None), float("nan"))
                sz_val = _safe_finite_float(_safe_getattr(rec, "center_z", None), float("nan"))
                if not (math.isfinite(sx_val) and math.isfinite(sz_val)):
                    continue
                if kind == "city":
                    s_rgba = MINIMAP_CITY_RGBA
                elif kind == "village":
                    s_rgba = MINIMAP_VILLAGE_RGBA
                elif kind == "inn":
                    s_rgba = MINIMAP_INN_RGBA
                else:
                    continue
                dx_s = sx_val - qcx
                dz_s = sz_val - qcz
                if not (math.isfinite(dx_s) and math.isfinite(dz_s)):
                    continue
                dx_s3 = dx_s / 3.0
                dz_s3 = dz_s / 3.0
                if not (math.isfinite(dx_s3) and math.isfinite(dz_s3)):
                    continue
                smx = int(round(dx_s3)) + 16
                smy = 16 - int(round(dz_s3))
                if 0 <= smx < 32 and 0 <= smy < 32:
                    if kind == "city":
                        for ddy in (-1, 0, 1):
                            for ddx in (-1, 0, 1):
                                if 0 <= smx + ddx < 32 and 0 <= smy + ddy < 32:
                                    px[smx + ddx, smy + ddy] = s_rgba
                    else:
                        for ddy in (0, 1):
                            for ddx in (0, 1):
                                if 0 <= smx + ddx < 32 and 0 <= smy + ddy < 32:
                                    px[smx + ddx, smy + ddy] = s_rgba
                    if _safe_bool(_safe_getattr(rec, "has_portal", False)):
                        ppos = _safe_getattr(rec, "portal_pos", None)
                        if isinstance(ppos, (list, tuple)) and len(ppos) >= 3:
                            _plot(ppos[0], ppos[2], MINIMAP_PORTAL_RGBA, 1)
                else:
                    dist_s = math.hypot(dx_s, dz_s)
                    if math.isfinite(dist_s):
                        prev_off = nearest_offmap.get(kind)
                        if prev_off is None or dist_s < prev_off[0]:
                            nearest_offmap[kind] = (dist_s, dx_s, dz_s)

            for kind_k, (_, dx_off, dz_off) in nearest_offmap.items():
                vx, vy = dx_off, -dz_off
                if abs(vx) < 1e-6 and abs(vy) < 1e-6:
                    continue
                t_candidates: list[float] = []
                if vx > 1e-6:
                    t_candidates.append(15.0 / vx)
                elif vx < -1e-6:
                    t_candidates.append(-16.0 / vx)
                if vy > 1e-6:
                    t_candidates.append(15.0 / vy)
                elif vy < -1e-6:
                    t_candidates.append(-16.0 / vy)
                if not t_candidates:
                    continue
                t_edge = min(t_candidates)
                ex_off = vx * t_edge
                ey_off = vy * t_edge
                if not (math.isfinite(t_edge) and math.isfinite(ex_off) and math.isfinite(ey_off)):
                    continue
                emx = max(0, min(31, int(round(16.0 + ex_off))))
                emy = max(0, min(31, int(round(16.0 + ey_off))))
                if kind_k == "city":
                    edge_rgba = MINIMAP_CITY_RGBA
                elif kind_k == "village":
                    edge_rgba = MINIMAP_VILLAGE_RGBA
                else:
                    edge_rgba = MINIMAP_INN_RGBA
                px[emx, emy] = edge_rgba

        # 구조물: 유적 보물 상자, 플레이어 보관함, 제작 시설, 증표 제단, 모닥불, 웨이포인트
        structures = _safe_getattr(sim, "structures", None)
        if isinstance(structures, dict):
            for st in structures.values():
                stype = _safe_getattr(st, "structure_type", None)
                sid = _safe_getattr(st, "struct_id", "")
                sdef = STRUCTURES.get(stype) if isinstance(stype, str) else None
                st_x = _safe_getattr(st, "x", None)
                st_z = _safe_getattr(st, "z", None)
                if isinstance(sid, str) and sid.startswith("loot_"):
                    _plot(st_x, st_z, MINIMAP_RUIN_LOOT_RGBA, 2)
                elif stype in ("chest", "large_chest"):
                    _plot(st_x, st_z, MINIMAP_CHEST_RGBA, 1)
                elif stype == "campfire":
                    _plot(st_x, st_z, MINIMAP_CAMPFIRE_RGBA, 2)
                elif stype == "waypoint_obelisk":
                    _plot(st_x, st_z, MINIMAP_WAYPOINT_RGBA, 2)
                elif sdef is not None and sdef.is_station:
                    _plot(st_x, st_z, MINIMAP_STATION_RGBA, 2)
                elif isinstance(stype, str) and stype.endswith("_pedestal"):
                    _plot(st_x, st_z, MINIMAP_PEDESTAL_RGBA, 2)

        # 미처치 정예/중간보스 캠프 마커 (주황색 핍)
        raw_camps = _safe_getattr(sim, "elite_camps", None)
        if isinstance(raw_camps, dict):
            for camp in raw_camps.values():
                if camp is None:
                    continue
                if isinstance(camp, dict):
                    if _safe_bool(camp.get("defeated"), False):
                        continue
                    if camp.get("respawn_ready") is False:
                        continue
                    c_pos = camp.get("home_pos")
                    cx_v: object = None
                    cz_v: object = None
                    if isinstance(c_pos, (list, tuple)) and len(c_pos) >= 3:
                        cx_v, cz_v = c_pos[0], c_pos[2]
                    elif c_pos is not None:
                        cx_v = _safe_getattr(c_pos, "x", None)
                        cz_v = _safe_getattr(c_pos, "z", None)
                    else:
                        cx_v, cz_v = camp.get("x"), camp.get("z")
                    if cx_v is not None and cz_v is not None:
                        _plot(cx_v, cz_v, MINIMAP_ELITE_CAMP_RGBA, 2)
                else:
                    if _safe_bool(_safe_getattr(camp, "defeated", False)):
                        continue
                    if _safe_getattr(camp, "respawn_ready", True) is False:
                        continue
                    c_pos = _safe_getattr(camp, "home_pos", None)
                    if isinstance(c_pos, (list, tuple)) and len(c_pos) >= 3:
                        _plot(c_pos[0], c_pos[2], MINIMAP_ELITE_CAMP_RGBA, 2)
                    elif c_pos is not None:
                        _plot(_safe_getattr(c_pos, "x", None), _safe_getattr(c_pos, "z", None), MINIMAP_ELITE_CAMP_RGBA, 2)
                    else:
                        _plot(_safe_getattr(camp, "x", None), _safe_getattr(camp, "z", None), MINIMAP_ELITE_CAMP_RGBA, 2)

        # 탑승물 & 활성 부활 앵커 (모닥불과 구분되는 밝은 연두색)
        vehicles = _safe_getattr(sim, "vehicles", None)
        if isinstance(vehicles, dict):
            for veh in vehicles.values():
                vpos = _safe_getattr(veh, "pos", None)
                if vpos is not None:
                    _plot(_safe_getattr(vpos, "x", None), _safe_getattr(vpos, "z", None), MINIMAP_VEHICLE_RGBA, 2)
        anchor = _safe_getattr(_safe_getattr(sim, "player", None), "respawn_anchor", None)
        if anchor is not None:
            _plot(_safe_getattr(anchor, "x", None), _safe_getattr(anchor, "z", None), MINIMAP_ANCHOR_RGBA, 2)

        # 묘비, 몬스터, 중간보스(주황), 레어보스(황금/보라 펄스), 메인보스
        gravestones = _safe_getattr(sim, "gravestones", None)
        if isinstance(gravestones, (list, tuple)):
            for g in gravestones:
                gpos = _safe_getattr(g, "pos", None)
                if gpos is not None:
                    _plot(_safe_getattr(gpos, "x", None), _safe_getattr(gpos, "z", None), MINIMAP_GRAVESTONE_RGBA, 2)
        play_sec = _safe_nonneg_finite(_safe_getattr(sim, "play_seconds", 0.0), 0.0)
        rare_pulse_on = int((play_sec % 1.0) * 2.0) % 2 == 0
        rare_rgba = MINIMAP_RARE_BOSS_RGBA if rare_pulse_on else MINIMAP_RARE_BOSS_ALT_RGBA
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
                mx_v = _safe_getattr(mpos, "x", None)
                mz_v = _safe_getattr(mpos, "z", None)
                mtier = str(_safe_getattr(edef, "tier", "regular"))
                if mtier == "rare_boss":
                    _plot(mx_v, mz_v, rare_rgba, 2)
                elif mtier == "mid_boss":
                    _plot(mx_v, mz_v, MINIMAP_ELITE_CAMP_RGBA, 2)
                elif edef.is_boss:
                    _plot(mx_v, mz_v, MINIMAP_BOSS_RGBA, 2)
                else:
                    _plot(mx_v, mz_v, MINIMAP_ENEMY_RGBA, 1)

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
        biome_hint_txt = _safe_getattr(self, "_minimap_biome_hint_txt", None)
        if biome_hint_txt is not None:
            nbd_fn = _safe_getattr(sim, "nearest_biome_direction", None)
            crystal_dir = None
            if callable(nbd_fn):
                try:
                    crystal_dir = nbd_fn(BiomeId.ANCIENT_CRYSTAL)
                except Exception:  # noqa: BLE001
                    crystal_dir = None
            if (
                isinstance(crystal_dir, (tuple, list))
                and len(crystal_dir) >= 3
                and math.isfinite(_safe_finite_float(crystal_dir[0], float("nan")))
                and math.isfinite(_safe_finite_float(crystal_dir[1], float("nan")))
                and _safe_finite_float(crystal_dir[2], -1.0) > 0.0
            ):
                dir_lbl = _cardinal_dir(float(crystal_dir[0]), float(crystal_dir[1]))
                _set_enabled_if_changed(biome_hint_txt, True)
                _set_bg_text(
                    biome_hint_txt,
                    tr(
                        "label.compass_crystal_hint",
                        dir=dir_lbl,
                        dist=int(round(min(float(crystal_dir[2]), float(_MAX_HUD_INT)))),
                    ),
                )
            else:
                _set_enabled_if_changed(biome_hint_txt, False)
                _set_bg_text(biome_hint_txt, "")

        # 최인접 거점 방향 나침반 (고대 수정지대 힌트와 독립된 별도 텍스트 노드)
        settlement_hint_txt = _safe_getattr(self, "_minimap_settlement_hint_txt", None)
        if settlement_hint_txt is not None:
            nearest_fn = _safe_getattr(sim, "nearest_settlement", None)
            nearest = None
            if callable(nearest_fn):
                try:
                    nearest = nearest_fn()
                except Exception:  # noqa: BLE001
                    nearest = None
            if nearest is not None:
                nx = _safe_finite_float(_safe_getattr(nearest, "center_x", None), float("nan"))
                nz = _safe_finite_float(_safe_getattr(nearest, "center_z", None), float("nan"))
                ndist = _safe_nonneg_finite(_safe_getattr(nearest, "distance", None), float("nan"))
                dx_n = nx - player_pos[0] if math.isfinite(nx) else float("nan")
                dz_n = nz - player_pos[2] if math.isfinite(nz) else float("nan")
                if math.isfinite(dx_n) and math.isfinite(dz_n) and math.isfinite(ndist):
                    ndir = _cardinal_dir(dx_n, dz_n)
                    nkind = _settlement_kind_label(_safe_getattr(nearest, "kind", "inn"))
                    _set_enabled_if_changed(settlement_hint_txt, True)
                    _set_bg_text(
                        settlement_hint_txt,
                        tr(
                            "label.compass_settlement_hint",
                            kind=nkind,
                            dir=ndir,
                            dist=int(round(min(ndist, float(_MAX_HUD_INT)))),
                        ),
                    )
                else:
                    _set_enabled_if_changed(settlement_hint_txt, False)
                    _set_bg_text(settlement_hint_txt, "")
            else:
                _set_enabled_if_changed(settlement_hint_txt, False)
                _set_bg_text(settlement_hint_txt, "")
