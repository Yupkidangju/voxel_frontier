"""복셀 프론티어 Ursina 애플리케이션 엔트리포인트.

Spec: spec.md §7 런타임 및 실행 파이프라인
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import logging
from logging.handlers import RotatingFileHandler
import math
import os
from pathlib import Path
import re
import sys

from panda3d.core import Filename
from ursina import Entity, Ursina, Vec3 as UVec3, application, camera, held_keys, mouse, time as utime, window

from voxel_frontier.audio.synth import ensure_audio_assets
from voxel_frontier.core.config import resolve_runtime_root
from voxel_frontier.core.events import EventKind, GameEvent
from voxel_frontier.core.math_utils import camera_to_world_move, compute_ortho_ray_origin, lerp
from voxel_frontier.core.types import CURRENT_SCHEMA_VERSION, GameMode, InputState, StructureInstance, Vec3, WorldMeta
from voxel_frontier.data.catalog import ITEMS, STRUCTURES, load_i18n, tr
from voxel_frontier.game.entities import CropState, VehicleEntity
from voxel_frontier.game.save_store import SaveStore
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render.atlas import ensure_voxel_atlas
from voxel_frontier.render.audio_player import AudioPlayer
from voxel_frontier.render.entity_renderer import EntityRenderer
from voxel_frontier.render.hud import HudController
from voxel_frontier.render.ui_theme import install_korean_font
from voxel_frontier.render.world_renderer import VoxelWorldRenderer
from voxel_frontier.world.physics import raycast_voxel


logger = logging.getLogger("voxel_frontier")

_SAVE_FAILURE_TOAST = tr("toast.save_failed")
_INVALID_SEED_TOAST = tr("toast.invalid_seed")
_STORAGE_FALLBACK_TOAST = tr("toast.storage_failed")
_ACTION_FALLBACK_TOAST = tr("toast.action_failed")
_MAX_HIT_STOP = 0.25
_CAM_FOV_DEFAULT = 22.0
_CAM_FOV_MIN = 12.0
_CAM_FOV_MAX = 38.0
_CAM_PITCH_DEFAULT = math.degrees(math.atan(1.0 / math.sqrt(2.0)))  # 35.264° 정통 2.5D 아이소메트릭
_CAM_FOLLOW_RATE = 9.0
_CAM_LOOKAHEAD_RATE = 6.0
_CAM_VEL_LOOKAHEAD_SCALE = 0.16
_CAM_MAX_LOOKAHEAD = 1.25
_CAM_FOV_RATE = 9.5
_CAM_DASH_FOV_KICK = 1.8
_CAM_BOSS_FOV_BONUS = 2.2
_CAM_CRIT_FOV_PUNCH = -1.4
_CAM_DIP_RATE = 18.0
_CAM_DIP_IMPULSE_DECAY = 12.0
_CAM_DIP_LAND_SCALE = 0.28
_CAM_DIP_MAX = 0.45
_CAM_WORLD_BOUND = 1_000_000.0
_CAM_YAW_MAX_ABS = 1_000_000.0
_VALID_GRAPHICS_QUALITIES: tuple[str, ...] = ("high", "medium")
_SKILL_SLOT_HOTKEYS: tuple[str, ...] = ("r", "v", "c", "x")
_SKILL_HOTKEYS: dict[str, str] = {
    "whirlwind": "r",
    "ground_slam": "v",
    "vital_surge": "c",
}


def _safe_finite_float(value: object, default: float = 0.0) -> float:
    """bool·비유한·변환 불가 값을 배제하고 유한 float 값을 반환한다."""
    if isinstance(value, bool):
        return default
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return out if math.isfinite(out) else default


def _strict_finite_float(value: object, default: float = 0.0) -> float:
    """int/float 외 타입(str·bytes·bool 등)과 비유한·초대형 값을 배제하고 유한 float를 반환한다."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return default
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return out if math.isfinite(out) else default


def _normalize_yaw_deg(value: object, default: float = 45.0) -> float:
    """카메라 yaw 각도를 bool·비유한·초대형 값으로부터 보호하며 [0, 360) 범위로 정규화한다."""
    raw = _strict_finite_float(value, default)
    if abs(raw) > _CAM_YAW_MAX_ABS:
        raw = default
    out = raw % 360.0
    return 0.0 if out >= 360.0 or not math.isfinite(out) else out


def _coord_float(value: object) -> float | None:
    """좌표 단일 성분을 bool·비유한 값을 배제해 유한 float로 변환한다."""
    if isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def _safe_int(value: object, default: int = 0) -> int:
    """bool·비유한 실수·변환 불가 값을 배제하고 정수 값을 반환한다."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if math.isfinite(value) else default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


_SEED_INT_RE = re.compile(r"\A[+-]?[0-9]+\Z")
_MAX_SEED_STR_LEN = 20


def _parse_seed(seed: object, *, default: int | None) -> tuple[bool, int | None]:
    """월드 시드 입력을 검증해 (유효 여부, 정수 시드 또는 None)을 반환한다."""
    if seed is None:
        return True, default
    if isinstance(seed, bool):
        return False, None
    if isinstance(seed, int):
        return True, seed
    if isinstance(seed, float):
        return (True, int(seed)) if (math.isfinite(seed) and seed.is_integer()) else (False, None)
    if isinstance(seed, str):
        stripped = seed.strip()
        if not stripped:
            return True, default
        if len(stripped) > _MAX_SEED_STR_LEN or _SEED_INT_RE.match(stripped) is None:
            return False, None
        try:
            return True, int(stripped)
        except (TypeError, ValueError, OverflowError):
            return False, None
    return False, None


_STATION_TAB_BY_TYPE: dict[str, str] = {
    "workbench": "gear",
    "furnace": "smelt",
    "cooking_pot": "cook",
    "alchemy_bench": "alchemy",
    "smithy_anvil": "smithy",
    "loom_tannery": "loom",
    "rune_altar": "rune",
}


def _station_tab_from_events(events) -> str | None:
    """상호작용 결과로 발생한 TOAST 이벤트에서 실제 열린 제작 시설 탭(7개 제작대 포함)을 찾는다."""
    ready_to_tab = {
        tr("toast.station_ready", name=tr(sdef.name_key)): (
            sdef.craft_category or _STATION_TAB_BY_TYPE.get(sdef.structure_type, "")
        )
        for sdef in STRUCTURES.values()
        if sdef.is_station and (sdef.craft_category or sdef.structure_type in _STATION_TAB_BY_TYPE)
    }
    for ev in events:
        if getattr(ev, "kind", None) != EventKind.TOAST:
            continue
        pl = ev.payload if isinstance(getattr(ev, "payload", None), dict) else {}
        explicit_tab = pl.get("station_tab")
        if isinstance(explicit_tab, str) and explicit_tab:
            return explicit_tab
        explicit_station = pl.get("station")
        if isinstance(explicit_station, str) and explicit_station in _STATION_TAB_BY_TYPE:
            return _STATION_TAB_BY_TYPE[explicit_station]
        text = pl.get("text")
        if isinstance(text, str) and text in ready_to_tab and ready_to_tab[text]:
            return ready_to_tab[text]
    return None


class VoxelFrontierApp:
    def __init__(
        self,
        project_root: Path,
        smoke_frames: int = 0,
        auto_start: bool = False,
        screenshot_path: Path | None = None,
        demo_phase23: bool = False,
        no_save: bool = False,
    ) -> None:
        self.project_root = project_root
        self.saves_dir = project_root / "saves"
        self.cache_dir = project_root / ".cache"
        self.smoke_frames = max(0, _safe_int(smoke_frames, 0))
        self.screenshot_path = screenshot_path
        self.demo_phase23 = demo_phase23
        self.no_save = bool(no_save or self.smoke_frames > 0)
        self._frame_count = 0
        self._smoke_failed = False

        self.save_store: SaveStore | None = None if self.no_save else SaveStore(self.saves_dir)
        self.sim: SimulationEngine | None = None
        self.mode: GameMode = GameMode.TITLE

        # 에셋 생성 (텍스처 아틀라스 & 절차적 WAV)
        atlas_path = ensure_voxel_atlas(self.cache_dir / "voxel_atlas.png")
        wav_paths = ensure_audio_assets(self.cache_dir / "audio")

        self.app = Ursina(
            title=tr("game.title"),
            borderless=False,
            fullscreen=False,
            size=(1280, 720),
            development_mode=False,
        )
        window.exit_button.visible = False
        window.fps_counter.enabled = False
        install_korean_font()

        # 쿼터뷰 직교 카메라 초기화
        camera.orthographic = True
        camera.fov = _CAM_FOV_DEFAULT
        camera.clip_plane_near = -80.0
        camera.clip_plane_far = 220.0
        self.cam_yaw_target = 45.0
        self.cam_yaw = 45.0
        self.cam_pitch = _CAM_PITCH_DEFAULT
        self.cam_dist = 42.0
        self.cam_fov_target = _CAM_FOV_DEFAULT
        self._cam_focus_x: float | None = None
        self._cam_focus_y: float | None = None
        self._cam_focus_z: float | None = None
        self._cam_look_x = 0.0
        self._cam_look_z = 0.0
        self._cam_dip = 0.0
        self._cam_dip_impulse = 0.0
        self._fov_kick = 0.0
        self._shake_timer = 0.0
        self._shake_amp = 0.0
        self._shake_duration = 0.0
        self._shake_phase = 0.0
        self._shake_dir: tuple[float, float] = (0.0, 0.0)
        self._cue_sfx_cd: dict[str, float] = {}
        self._graphics_quality = "high"
        self._hit_stop = 0.0
        self._victory_shown = False

        self.world_renderer = VoxelWorldRenderer(atlas_path)
        self.entity_renderer = EntityRenderer()
        self.audio = AudioPlayer(wav_paths, loader=self.app.loader)

        self.hud = HudController(
            on_start_menu=self.open_world_select,
            on_quit=application.quit,
            on_create_world=self.create_and_start_world,
            on_load_world=self.load_and_start_world,
            on_delete_world=self.delete_world_slot,
            on_resume=self.resume_playing,
            on_save_now=self.manual_save,
            on_to_title=self.return_to_title,
            on_respawn=self.respawn_player,
            on_craft=self.craft_recipe,
            on_select_hotbar=self.select_hotbar,
            on_inv_click=self.handle_inv_click,
            on_chest_click=self.handle_chest_click,
            on_waypoint_teleport=self.teleport_waypoint,
            on_upgrade_gear=self.upgrade_gear,
            on_toggle_mute=self.audio.toggle_mute,
            on_unequip=self.handle_unequip,
            on_deposit_all=self.deposit_all,
            on_sfx_volume=self.audio.set_sfx_volume,
            on_bgm_volume=self.audio.set_bgm_volume,
            on_toggle_fullscreen=self.toggle_fullscreen,
            on_toggle_fps=self.toggle_fps,
            on_use_skill=self.use_skill,
            on_graphics_quality=self.set_graphics_quality,
            on_shop_buy=self.shop_buy,
            on_shop_sell=self.shop_sell,
            on_portal_travel=self.teleport_portal,
            on_inn_rest=self.rest_at_inn,
            on_sort_backpack=self.handle_sort_backpack,
            on_consolidate_backpack=self.handle_consolidate_backpack,
            on_equip_skill=self.handle_equip_skill,
            on_unequip_skill=self.handle_unequip_skill,
            on_open_skills=self.open_skills_modal,
        )

        # 단발 입력 버퍼
        self._edges: dict[str, bool] = {}

        # Ursina 전역 콜백 등록용 드라이버
        self._driver = Entity(name="app_driver")
        self._driver.update = self._update
        self._driver.input = self._on_input

        if auto_start:
            self.create_and_start_world("SmokeWorld", 4242)
            if self.demo_phase23 and self.sim is not None:
                self._populate_demo_showcase()
        else:
            self.hud.show_title()

    def run(self) -> None:
        self.app.run()

    def _edge(self, key: str) -> bool:
        edges = getattr(self, "_edges", None)
        return bool(edges.pop(key, False)) if isinstance(edges, dict) else False

    def _flush_pending_events(self) -> None:
        sim = getattr(self, "sim", None)
        if sim is None:
            return
        evs = sim.consume_pending_events()
        if evs:
            er = getattr(self, "entity_renderer", None)
            er_handle = getattr(er, "handle_events", None)
            if callable(er_handle):
                er_handle(evs)
            self._dispatch_events(evs)

    def _dist_to_player(self, pos: object) -> float | None:
        sim = getattr(self, "sim", None)
        if sim is None or pos is None:
            return None
        try:
            if isinstance(pos, Vec3):
                raw_target = (pos.x, pos.y, pos.z)
            elif isinstance(pos, (tuple, list)) and len(pos) >= 3:
                raw_target = (pos[0], pos[1], pos[2])
            elif hasattr(pos, "x") and hasattr(pos, "y") and hasattr(pos, "z"):
                raw_target = (pos.x, pos.y, pos.z)
            else:
                return None
            tx, ty, tz = (_coord_float(v) for v in raw_target)
            player = getattr(sim, "player", None)
            p = getattr(player, "pos", None)
            if p is None:
                return None
            px, py, pz = (_coord_float(v) for v in (p.x, p.y, p.z))
            if any(v is None for v in (tx, ty, tz, px, py, pz)):
                return None
            dist = math.hypot(tx - px, ty - py, tz - pz)
            return dist if math.isfinite(dist) else None
        except (AttributeError, TypeError, ValueError, OverflowError):
            return None

    def _resolve_event_dist(self, pos: object) -> tuple[bool, float | None]:
        """(명시적 좌표 제공 여부, 플레이어 거리 또는 None)을 반환한다."""
        if pos is None:
            return False, None
        return True, self._dist_to_player(pos)

    def _spatial_volume_scale(self, pos: object, base_scale: float = 1.0, max_dist: float = 28.0) -> float:
        if not math.isfinite(base_scale) or base_scale <= 0.0:
            return 0.0
        has_pos, dist = self._resolve_event_dist(pos)
        if has_pos and dist is None:
            return 0.0
        if dist is None or not math.isfinite(max_dist) or max_dist <= 0.0:
            return base_scale
        if dist >= max_dist:
            return 0.0
        return base_scale * (1.0 - dist / max_dist)

    def _slot_has_item(self, container: str, index: int) -> bool:
        if self.sim is None:
            return False
        if container == "hotbar":
            slots = self.sim.inventory.hotbar
        elif container == "backpack":
            slots = self.sim.inventory.backpack
        else:
            return False
        return 0 <= index < len(slots) and slots[index] is not None

    def deposit_all(self) -> None:
        if self.sim is None or self.mode != GameMode.STORAGE:
            return
        res = self.sim.deposit_all_to_chest(self.sim.active_chest_id or "")
        if res.ok:
            self._flush_pending_events()
            self.audio.play("pickup")
            moved_qty = _safe_int(res.data.get("moved_qty", 0), 0)
            remaining = _safe_int(res.data.get("remaining_slots", 0), 0)
            if remaining > 0:
                self.hud.show_toast(tr("toast.deposit_partial", qty=moved_qty, rem=remaining))
            else:
                self.hud.show_toast(tr("toast.deposit_done", qty=moved_qty))
        else:
            self.audio.play("error")
            if res.data.get("chest_full"):
                self.hud.show_toast(tr("toast.chest_full"))
            elif isinstance(res.reason, str) and res.reason.startswith("toast."):
                self.hud.show_toast(tr(res.reason))
            else:
                if res.reason:
                    logger.warning("보관함 일괄 넣기 실패: %s", res.reason)
                self.hud.show_toast(_STORAGE_FALLBACK_TOAST)
        self.hud.show_storage(self.sim)

    def reclaim_vehicle(self, vehicle_id: str) -> None:
        if self.sim is None:
            return
        res = self.sim.reclaim_vehicle(vehicle_id)
        if res.ok:
            self._flush_pending_events()
        else:
            self.audio.play("error")
            reason = tr(res.reason) if (isinstance(res.reason, str) and res.reason.startswith("toast.")) else tr("toast.reclaim_failed")
            self.hud.show_toast(reason)

    def reclaim_nearest_vehicle(self) -> None:
        """플레이어 입력(X)으로 탑승 중이거나 근처에 배치된 탈것을 회수한다."""
        sim = getattr(self, "sim", None)
        if sim is None or getattr(self, "mode", None) != GameMode.PLAYING:
            return
        find_fn = getattr(sim, "nearest_reclaimable_vehicle", None)
        vid = find_fn() if callable(find_fn) else None
        if not isinstance(vid, str) or not vid:
            audio_play = getattr(getattr(self, "audio", None), "play", None)
            if callable(audio_play):
                audio_play("error")
            hud_toast = getattr(getattr(self, "hud", None), "show_toast", None)
            if callable(hud_toast):
                hud_toast(tr("toast.no_vehicle_nearby"))
            return
        self.reclaim_vehicle(vid)

    def use_skill(self, skill_id: str) -> None:
        if self.mode != GameMode.PLAYING or self.sim is None:
            return
        hud = getattr(self, "hud", None)
        if (
            getattr(hud, "_milestones_open", False)
            or getattr(hud, "_victory_open", False)
            or getattr(hud, "_skills_open", False)
        ):
            return
        if not isinstance(skill_id, str) or not skill_id:
            return
        edges = getattr(self, "_edges", None)
        if not isinstance(edges, dict):
            edges = {}
            self._edges = edges
        eq_skills = getattr(getattr(self.sim, "player", None), "equipped_skills", None)
        if isinstance(eq_skills, (list, tuple)):
            for idx, sid in enumerate(eq_skills[: len(_SKILL_SLOT_HOTKEYS)]):
                if sid == skill_id:
                    edges[_SKILL_SLOT_HOTKEYS[idx]] = True
                    return
        hotkey = _SKILL_HOTKEYS.get(skill_id)
        if hotkey is not None:
            edges[hotkey] = True

    def toggle_fullscreen(self) -> bool:
        new_state = not bool(window.fullscreen)
        window.fullscreen = new_state
        return new_state

    def toggle_fps(self) -> bool:
        new_state = not bool(window.fps_counter.enabled)
        window.fps_counter.enabled = new_state
        return new_state

    def set_graphics_quality(self, level: str) -> str:
        """그래픽 품질('high' | 'medium')을 렌더러와 HUD에 일괄 반영한다."""
        raw_cur = getattr(self, "_graphics_quality", "high")
        cur = raw_cur if isinstance(raw_cur, str) and raw_cur in _VALID_GRAPHICS_QUALITIES else "high"
        self._graphics_quality = cur
        if not isinstance(level, str):
            return cur
        norm = level.strip().lower()
        if norm not in _VALID_GRAPHICS_QUALITIES:
            return cur
        self._graphics_quality = norm
        wr = getattr(self, "world_renderer", None)
        wr_set = getattr(wr, "set_quality", None)
        if callable(wr_set):
            wr_set(norm)
        er = getattr(self, "entity_renderer", None)
        er_set = getattr(er, "set_quality", None)
        if callable(er_set):
            er_set(norm)
        hud = getattr(self, "hud", None)
        hud_set = getattr(hud, "set_graphics_quality_label", None)
        if callable(hud_set):
            hud_set(norm)
        return norm

    def _reset_camera_and_fx_state(self, *, reset_focus: bool = False) -> None:
        self._hit_stop = 0.0
        self._shake_timer = 0.0
        self._shake_amp = 0.0
        self._shake_duration = 0.0
        self._shake_phase = 0.0
        self._shake_dir = (0.0, 0.0)
        self._cam_look_x = 0.0
        self._cam_look_z = 0.0
        self._cam_dip = 0.0
        self._cam_dip_impulse = 0.0
        self._fov_kick = 0.0
        self._cue_sfx_cd = {}
        if reset_focus:
            self._cam_focus_x = None
            self._cam_focus_y = None
            self._cam_focus_z = None

    def _drain_sim_physics_cues(self) -> list:
        sim = getattr(self, "sim", None)
        consume_cues = getattr(sim, "consume_physics_cues", None)
        if callable(consume_cues):
            raw = consume_cues()
            return list(raw) if isinstance(raw, (list, tuple)) else []
        return []

    def open_world_select(self) -> None:
        self.audio.play("ui_click")
        self.mode = GameMode.WORLD_SELECT
        slots = self.save_store.list_slots() if self.save_store is not None else []
        self.hud.show_world_select(slots)

    def create_and_start_world(self, world_name: str, seed: int | None) -> None:
        clean_name = world_name.strip() if isinstance(world_name, str) and world_name.strip() else tr("world.default_name")
        is_nosave = self.no_save or self.save_store is None
        seed_ok, seed_val = _parse_seed(seed, default=4242 if is_nosave else None)
        if not seed_ok:
            self.audio.play("error")
            self.hud.show_toast(_INVALID_SEED_TOAST)
            return
        self.audio.play("ui_click")
        if is_nosave:
            now_iso = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            meta = WorldMeta(
                CURRENT_SCHEMA_VERSION,
                "smoke_nosave",
                clean_name,
                int(seed_val if seed_val is not None else 4242),
                now_iso,
                now_iso,
                1,
                0.15,
                0.0,
            )
            self._enter_world(meta, None)
            return
        assert self.save_store is not None
        try:
            meta = self.save_store.create_world(clean_name, seed=seed_val)
        except (TypeError, ValueError, OverflowError, OSError):
            logger.exception("월드 생성 실패")
            self.audio.play("error")
            self.hud.show_toast(_SAVE_FAILURE_TOAST)
            return
        self._enter_world(meta, None)

    def load_and_start_world(self, slot_id: str) -> None:
        if self.save_store is None:
            self.audio.play("error")
            self.hud.show_toast(tr("toast.load_failed"))
            return
        self.audio.play("ui_click")
        loaded = self.save_store.load_world(slot_id)
        if loaded is None:
            self.audio.play("error")
            self.hud.show_toast(tr("toast.load_failed"))
            return
        self._enter_world(loaded[0], loaded[1])

    def delete_world_slot(self, slot_id: str) -> None:
        if self.save_store is None:
            return
        self.save_store.delete_world(slot_id)
        self.hud.show_world_select(self.save_store.list_slots())

    def _enter_world(self, meta: WorldMeta, snapshot) -> None:
        self._edges.clear()
        self._reset_camera_and_fx_state(reset_focus=True)
        self.cam_fov_target = _CAM_FOV_DEFAULT
        self.world_renderer.clear()
        self.entity_renderer.clear()
        clear_transient = getattr(getattr(self, "hud", None), "clear_transient_state", None)
        if callable(clear_transient):
            clear_transient()
        self.sim = SimulationEngine(meta, snapshot)
        self._drain_sim_physics_cues()
        progress = self.sim.boss_progress()
        self._victory_shown = bool(progress) and all(b.defeated for b in progress)
        is_dead = self.sim.mode == GameMode.DEAD or self.sim.player.hp <= 0.0
        if is_dead:
            self.sim.mode = GameMode.DEAD
            self.mode = GameMode.DEAD
        else:
            self.mode = GameMode.PLAYING
            self.sim.mode = GameMode.PLAYING
        self._update_camera(0.0, snap=True)
        self.world_renderer.cam_yaw = self.cam_yaw
        self.world_renderer.sync(self.sim, initial_burst=True)
        self.hud.show_playing()
        if is_dead:
            show_dead = getattr(self.hud, "show_dead", None)
            if callable(show_dead):
                show_dead(self.sim)
        self.audio.set_ambient(self.sim.active_ambient_track())

    def manual_save(self) -> None:
        sim = getattr(self, "sim", None)
        if sim is None:
            return
        no_save = bool(getattr(self, "no_save", False))
        save_store = getattr(self, "save_store", None)
        audio = getattr(self, "audio", None)
        audio_play = getattr(audio, "play", None)
        hud = getattr(self, "hud", None)
        hud_toast = getattr(hud, "show_toast", None)
        if no_save or save_store is None:
            if callable(hud_toast):
                hud_toast(tr("toast.no_save_mode"))
            return
        try:
            res = save_store.save_world(sim.meta, sim.export_snapshot())
        except Exception:  # noqa: BLE001
            logger.exception("월드 저장 중 예외가 발생했습니다.")
            if callable(audio_play):
                audio_play("error")
            if callable(hud_toast):
                hud_toast(_SAVE_FAILURE_TOAST)
            return
        if res.ok:
            if callable(hud_toast):
                hud_toast(tr("toast.saved"))
        else:
            logger.warning("월드 저장 실패: %s", res.reason)
            if callable(audio_play):
                audio_play("error")
            if callable(hud_toast):
                hud_toast(_SAVE_FAILURE_TOAST)

    def return_to_title(self) -> None:
        save_ok = True
        sim = getattr(self, "sim", None)
        no_save = bool(getattr(self, "no_save", False))
        save_store = getattr(self, "save_store", None)
        if sim is not None and not no_save and save_store is not None:
            try:
                res = save_store.save_world(sim.meta, sim.export_snapshot())
                if not res.ok:
                    save_ok = False
                    logger.warning("타이틀 복귀 중 월드 저장 실패: %s", res.reason)
            except Exception:  # noqa: BLE001
                save_ok = False
                logger.exception("타이틀 복귀 중 월드 저장 예외가 발생했습니다.")
        audio = getattr(self, "audio", None)
        stop_ambient = getattr(audio, "stop_ambient", None)
        if callable(stop_ambient):
            stop_ambient()
        edges = getattr(self, "_edges", None)
        if isinstance(edges, dict):
            edges.clear()
        else:
            self._edges = {}
        self._reset_camera_and_fx_state(reset_focus=True)
        self._victory_shown = False
        wr = getattr(self, "world_renderer", None)
        wr_clear = getattr(wr, "clear", None)
        if callable(wr_clear):
            wr_clear()
        er = getattr(self, "entity_renderer", None)
        er_clear = getattr(er, "clear", None)
        if callable(er_clear):
            er_clear()
        self.sim = None
        self.mode = GameMode.TITLE
        hud = getattr(self, "hud", None)
        clear_transient = getattr(hud, "clear_transient_state", None)
        if callable(clear_transient):
            clear_transient()
        show_title = getattr(hud, "show_title", None)
        if callable(show_title):
            show_title()
        if not save_ok:
            audio_play = getattr(audio, "play", None)
            if callable(audio_play):
                audio_play("error")
            hud_toast = getattr(hud, "show_toast", None)
            if callable(hud_toast):
                hud_toast(_SAVE_FAILURE_TOAST)

    def resume_playing(self, play_sfx: bool = True) -> None:
        sim = getattr(self, "sim", None)
        if sim is None:
            return
        if play_sfx:
            audio_play = getattr(getattr(self, "audio", None), "play", None)
            if callable(audio_play):
                audio_play("ui_click")
        edges = getattr(self, "_edges", None)
        if isinstance(edges, dict):
            edges.clear()
        else:
            self._edges = {}
        self.mode = GameMode.PLAYING
        sim.mode = GameMode.PLAYING
        if hasattr(sim, "active_settlement_id"):
            sim.active_settlement_id = None
        show_playing = getattr(getattr(self, "hud", None), "show_playing", None)
        if callable(show_playing):
            show_playing()

    def respawn_player(self) -> None:
        sim = getattr(self, "sim", None)
        if sim is None:
            return
        audio = getattr(self, "audio", None)
        hud = getattr(self, "hud", None)
        res = sim.respawn_player()
        if not res.ok:
            audio_play = getattr(audio, "play", None)
            if callable(audio_play):
                audio_play("error")
            reason = tr(res.reason) if (isinstance(res.reason, str) and res.reason.startswith("toast.")) else tr("toast.respawn_failed")
            hud_toast = getattr(hud, "show_toast", None)
            if callable(hud_toast):
                hud_toast(reason)
            return
        edges = getattr(self, "_edges", None)
        if isinstance(edges, dict):
            edges.clear()
        else:
            self._edges = {}
        self._reset_camera_and_fx_state(reset_focus=True)
        self._drain_sim_physics_cues()
        reset_fx = getattr(hud, "reset_screen_fx", None)
        if callable(reset_fx):
            reset_fx()
        if hud is not None and hasattr(hud, "_minimap_timer"):
            hud._minimap_timer = 0.0
        wr_sync = getattr(getattr(self, "world_renderer", None), "sync", None)
        if callable(wr_sync):
            wr_sync(sim, initial_burst=True)
        self._update_camera(0.0, snap=True)
        self.mode = GameMode.PLAYING
        set_ambient = getattr(audio, "set_ambient", None)
        if callable(set_ambient):
            set_ambient(sim.active_ambient_track())
        show_playing = getattr(hud, "show_playing", None)
        if callable(show_playing):
            show_playing()

    def craft_recipe(self, recipe_id: str) -> None:
        sim = getattr(self, "sim", None)
        if sim is None or getattr(self, "mode", None) != GameMode.INVENTORY or not self._is_player_alive(sim):
            return
        res = sim.craft_item(recipe_id)
        if res.ok:
            self._flush_pending_events()
            self.hud.show_toast(tr("toast.crafted", name=tr(ITEMS[res.data["item_id"]].name_key), qty=res.data["qty"]))
            self.hud.show_inventory(sim)
        else:
            self.audio.play("error")
            reason = tr(res.reason) if isinstance(res.reason, str) and res.reason.startswith("toast.") else _ACTION_FALLBACK_TOAST
            self.hud.show_toast(reason)

    def upgrade_gear(self, slot_key: str) -> None:
        sim = getattr(self, "sim", None)
        if sim is None or getattr(self, "mode", None) != GameMode.INVENTORY or not self._is_player_alive(sim):
            return
        if not isinstance(slot_key, str):
            return
        norm_slot = "armor" if slot_key == "body" else slot_key
        res = sim.upgrade_gear(norm_slot)
        if res.ok:
            self._flush_pending_events()
            slot_label = tr(f"label.eq_{norm_slot}") if norm_slot in ("weapon", "tool", "armor") else norm_slot
            self.hud.show_toast(tr("toast.upgrade_done", slot=slot_label, lv=res.data["level"]))
            self.hud.show_inventory(sim)
        else:
            self.audio.play("error")
            reason = tr(res.reason) if isinstance(res.reason, str) and res.reason.startswith("toast.") else _ACTION_FALLBACK_TOAST
            self.hud.show_toast(reason)

    def select_hotbar(self, index: int) -> None:
        sim = getattr(self, "sim", None)
        if sim is None or getattr(self, "mode", None) != GameMode.PLAYING:
            return
        hud = getattr(self, "hud", None)
        if (
            getattr(hud, "_milestones_open", False)
            or getattr(hud, "_victory_open", False)
            or getattr(hud, "_skills_open", False)
        ):
            return
        sim.select_hotbar(index)

    def _is_player_alive(self, sim: SimulationEngine | None) -> bool:
        if sim is None:
            return False
        player = getattr(sim, "player", None)
        if player is None:
            return False
        return _strict_finite_float(getattr(player, "hp", 0.0), 0.0) > 0.0

    def handle_sort_backpack(self) -> None:
        sim = getattr(self, "sim", None)
        mode = getattr(self, "mode", None)
        if sim is None or mode not in (GameMode.PLAYING, GameMode.INVENTORY) or not self._is_player_alive(sim):
            return
        sort_fn = getattr(getattr(sim, "inventory", None), "sort_backpack", None)
        if callable(sort_fn):
            sort_fn()
        audio_play = getattr(getattr(self, "audio", None), "play", None)
        if callable(audio_play):
            audio_play("ui_click")
        if mode == GameMode.INVENTORY:
            show_inv = getattr(getattr(self, "hud", None), "show_inventory", None)
            if callable(show_inv):
                show_inv(sim)

    def handle_consolidate_backpack(self) -> None:
        sim = getattr(self, "sim", None)
        mode = getattr(self, "mode", None)
        if sim is None or mode not in (GameMode.PLAYING, GameMode.INVENTORY) or not self._is_player_alive(sim):
            return
        cons_fn = getattr(getattr(sim, "inventory", None), "consolidate_stacks", None)
        if callable(cons_fn):
            cons_fn()
        audio_play = getattr(getattr(self, "audio", None), "play", None)
        if callable(audio_play):
            audio_play("ui_click")
        if mode == GameMode.INVENTORY:
            show_inv = getattr(getattr(self, "hud", None), "show_inventory", None)
            if callable(show_inv):
                show_inv(sim)

    def handle_equip_skill(self, slot_idx: int, skill_id: str) -> None:
        sim = getattr(self, "sim", None)
        mode = getattr(self, "mode", None)
        if sim is None or mode not in (GameMode.PLAYING, GameMode.INVENTORY) or not self._is_player_alive(sim):
            return
        equip_fn = getattr(sim, "equip_skill", None)
        audio_play = getattr(getattr(self, "audio", None), "play", None)
        if callable(equip_fn):
            res = equip_fn(slot_idx, skill_id)
            if callable(audio_play):
                audio_play("ui_click" if getattr(res, "ok", False) else "error")
        hud = getattr(self, "hud", None)
        if getattr(hud, "_skills_open", False):
            show_skills = getattr(hud, "show_skills", None)
            if callable(show_skills):
                show_skills(sim)

    def handle_unequip_skill(self, slot_idx: int) -> None:
        sim = getattr(self, "sim", None)
        mode = getattr(self, "mode", None)
        if sim is None or mode not in (GameMode.PLAYING, GameMode.INVENTORY) or not self._is_player_alive(sim):
            return
        unequip_fn = getattr(sim, "unequip_skill", None)
        audio_play = getattr(getattr(self, "audio", None), "play", None)
        if callable(unequip_fn):
            res = unequip_fn(slot_idx)
            if callable(audio_play):
                audio_play("ui_click" if getattr(res, "ok", False) else "error")
        hud = getattr(self, "hud", None)
        if getattr(hud, "_skills_open", False):
            show_skills = getattr(hud, "show_skills", None)
            if callable(show_skills):
                show_skills(sim)

    def open_skills_modal(self) -> None:
        sim = getattr(self, "sim", None)
        mode = getattr(self, "mode", None)
        if sim is None or mode not in (GameMode.PLAYING, GameMode.INVENTORY) or not self._is_player_alive(sim):
            return
        hud = getattr(self, "hud", None)
        if (
            getattr(hud, "_milestones_open", False)
            or getattr(hud, "_victory_open", False)
            or getattr(hud, "_keybinds_open", False)
        ):
            return
        edges = getattr(self, "_edges", None)
        if isinstance(edges, dict):
            edges.clear()
        if getattr(hud, "_skills_open", False):
            self.resume_playing()
            return
        if mode == GameMode.INVENTORY:
            self.mode = GameMode.PLAYING
            sim.mode = GameMode.PLAYING
        show_skills = getattr(hud, "show_skills", None)
        if callable(show_skills):
            show_skills(sim)
        audio_play = getattr(getattr(self, "audio", None), "play", None)
        if callable(audio_play):
            audio_play("ui_click")

    def handle_unequip(self, slot_key: str) -> None:
        if self.sim is None or getattr(self, "mode", GameMode.INVENTORY) != GameMode.INVENTORY:
            return
        if not isinstance(slot_key, str) or slot_key not in (
            "weapon", "offhand", "tool", "head", "body", "boots", "accessory", "armor"
        ):
            return
        inv = self.sim.inventory
        if inv.equipment.get(slot_key) is None:
            return
        unequip_fn = getattr(inv, "unequip_slot", None) or getattr(inv, "unequip", None)
        if callable(unequip_fn) and unequip_fn(slot_key):
            on_eq = getattr(self.sim, "on_equipment_changed", None)
            if callable(on_eq):
                on_eq()
            self.audio.play("ui_click")
        else:
            self.hud.show_toast(tr("toast.inv_full"))
        self.hud.show_inventory(self.sim)

    def handle_inv_click(self, container: str, index: int) -> None:
        if self.sim is None:
            return
        had_item = self._slot_has_item(container, index)
        if self.mode == GameMode.STORAGE:
            if not self.sim.active_chest_id or self.sim.active_chest_id not in self.sim.chests:
                if had_item:
                    self.audio.play("error")
                    self.hud.show_toast(tr("toast.out_of_range"))
                self.hud.show_storage(self.sim)
                return
            moved = self.sim.transfer_item_to_active_chest(container, index)
            if moved:
                self.audio.play("ui_click")
            elif had_item:
                self.audio.play("error")
                self.hud.show_toast(tr("toast.chest_full"))
            self.hud.show_storage(self.sim)
        elif self.mode == GameMode.INVENTORY:
            moved = self.sim.inventory.swap_or_equip(container, index)
            if moved:
                on_eq = getattr(self.sim, "on_equipment_changed", None)
                if callable(on_eq):
                    on_eq()
                self.audio.play("ui_click")
            elif had_item:
                self.audio.play("error")
                self.hud.show_toast(tr("toast.inv_full"))
            self.hud.show_inventory(self.sim)

    def handle_chest_click(self, chest_idx: int) -> None:
        if self.sim is None or self.mode != GameMode.STORAGE:
            return
        chest = self.sim.chests.get(self.sim.active_chest_id or "", [])
        had_item = 0 <= chest_idx < len(chest) and chest[chest_idx] is not None
        moved = self.sim.transfer_item_from_active_chest(chest_idx)
        if moved:
            self.audio.play("ui_click")
        elif had_item:
            self.audio.play("error")
            self.hud.show_toast(tr("toast.inv_full"))
        self.hud.show_storage(self.sim)

    def teleport_waypoint(self, struct_id: str) -> None:
        if self.sim is None:
            return
        res, evs = self.sim.teleport_to_waypoint(struct_id)
        if not res.ok:
            self.audio.play("error")
            reason = tr(res.reason) if (isinstance(res.reason, str) and res.reason.startswith("toast.")) else tr("toast.waypoint_failed")
            self.hud.show_toast(reason)
            return
        self._reset_camera_and_fx_state(reset_focus=True)
        self._drain_sim_physics_cues()
        self._update_camera(0.0, snap=True)
        self.world_renderer.cam_yaw = self.cam_yaw
        self.world_renderer.sync(self.sim, initial_burst=True)
        hud = getattr(self, "hud", None)
        if hud is not None and hasattr(hud, "_minimap_timer"):
            hud._minimap_timer = 0.0
        self.audio.set_ambient(self.sim.active_ambient_track())
        self.entity_renderer.handle_events(evs)
        self._dispatch_events(evs)
        self.resume_playing(play_sfx=False)

    def shop_buy(self, item_id: str, qty: int = 1) -> None:
        sim = getattr(self, "sim", None)
        if sim is None:
            return
        audio = getattr(self, "audio", None)
        hud = getattr(self, "hud", None)
        er = getattr(self, "entity_renderer", None)
        res, evs = sim.shop_buy(item_id, qty)
        if res.ok:
            er_handle = getattr(er, "handle_events", None)
            if callable(er_handle):
                er_handle(evs)
            self._dispatch_events(evs)
            if getattr(self, "mode", None) == GameMode.SHOP:
                show_shop = getattr(hud, "show_shop", None)
                if callable(show_shop):
                    show_shop(sim)
            return
        audio_play = getattr(audio, "play", None)
        if callable(audio_play):
            audio_play("error")
        if evs:
            self._dispatch_events(evs)
        else:
            reason = tr(res.reason) if (isinstance(res.reason, str) and res.reason.startswith("toast.")) else _ACTION_FALLBACK_TOAST
            hud_toast = getattr(hud, "show_toast", None)
            if callable(hud_toast):
                hud_toast(reason)

    def shop_sell(self, item_id: str, qty: int = 1) -> None:
        sim = getattr(self, "sim", None)
        if sim is None:
            return
        audio = getattr(self, "audio", None)
        hud = getattr(self, "hud", None)
        er = getattr(self, "entity_renderer", None)
        res, evs = sim.shop_sell(item_id, qty)
        if res.ok:
            audio_play = getattr(audio, "play", None)
            if callable(audio_play):
                audio_play("pickup")
            er_handle = getattr(er, "handle_events", None)
            if callable(er_handle):
                er_handle(evs)
            self._dispatch_events(evs)
            if getattr(self, "mode", None) == GameMode.SHOP:
                show_shop = getattr(hud, "show_shop", None)
                if callable(show_shop):
                    show_shop(sim)
            return
        audio_play = getattr(audio, "play", None)
        if callable(audio_play):
            audio_play("error")
        if evs:
            self._dispatch_events(evs)
        else:
            reason = tr(res.reason) if (isinstance(res.reason, str) and res.reason.startswith("toast.")) else _ACTION_FALLBACK_TOAST
            hud_toast = getattr(hud, "show_toast", None)
            if callable(hud_toast):
                hud_toast(reason)

    def teleport_portal(self, settlement_id: str) -> None:
        sim = getattr(self, "sim", None)
        if sim is None:
            return
        audio = getattr(self, "audio", None)
        hud = getattr(self, "hud", None)
        er = getattr(self, "entity_renderer", None)
        wr = getattr(self, "world_renderer", None)
        res, evs = sim.teleport_to_portal(settlement_id)
        if not res.ok:
            audio_play = getattr(audio, "play", None)
            if callable(audio_play):
                audio_play("error")
            if evs:
                self._dispatch_events(evs)
            else:
                reason = tr(res.reason) if (isinstance(res.reason, str) and res.reason.startswith("toast.")) else _ACTION_FALLBACK_TOAST
                hud_toast = getattr(hud, "show_toast", None)
                if callable(hud_toast):
                    hud_toast(reason)
            return
        self._reset_camera_and_fx_state(reset_focus=True)
        self._drain_sim_physics_cues()
        self._update_camera(0.0, snap=True)
        if wr is not None:
            wr.cam_yaw = self.cam_yaw
            wr_sync = getattr(wr, "sync", None)
            if callable(wr_sync):
                wr_sync(sim, initial_burst=True)
        if hud is not None and hasattr(hud, "_minimap_timer"):
            hud._minimap_timer = 0.0
        set_ambient = getattr(audio, "set_ambient", None)
        if callable(set_ambient):
            set_ambient(sim.active_ambient_track())
        er_handle = getattr(er, "handle_events", None)
        if callable(er_handle):
            er_handle(evs)
        self._dispatch_events(evs)
        self.resume_playing(play_sfx=False)

    def rest_at_inn(self, settlement_id: str | None = None, advance_to_morning: bool = False) -> None:
        sim = getattr(self, "sim", None)
        if sim is None:
            return
        audio = getattr(self, "audio", None)
        hud = getattr(self, "hud", None)
        er = getattr(self, "entity_renderer", None)
        sleep_morning = bool(advance_to_morning)
        res, evs = sim.rest_at_inn(settlement_id, advance_to_morning=sleep_morning)
        if not res.ok:
            audio_play = getattr(audio, "play", None)
            if callable(audio_play):
                audio_play("error")
            if evs:
                self._dispatch_events(evs)
            else:
                reason = tr(res.reason) if (isinstance(res.reason, str) and res.reason.startswith("toast.")) else _ACTION_FALLBACK_TOAST
                hud_toast = getattr(hud, "show_toast", None)
                if callable(hud_toast):
                    hud_toast(reason)
            return
        audio_play = getattr(audio, "play", None)
        if callable(audio_play):
            audio_play("milestone" if sleep_morning else "eat")
        er_handle = getattr(er, "handle_events", None)
        if callable(er_handle):
            er_handle(evs)
        self._dispatch_events(evs)
        if sleep_morning:
            set_ambient = getattr(audio, "set_ambient", None)
            if callable(set_ambient):
                set_ambient(sim.active_ambient_track())
        self.resume_playing(play_sfx=False)

    def _populate_demo_showcase(self) -> None:
        """오프스크린 시각 검증용 Phase 2~3 요소(작물·시설·함정·철로/수레·석상·보스) 배치."""
        assert self.sim is not None
        sy = int(self.sim.world.get_surface_y(0, 0))
        px, pz = 0, 0
        # Phase 2: 요리 솥, 연금대, 가시/감속 함정, 성장 단계별 밀 작물
        demo_structs = (
            ("cp_d", "cooking_pot", px - 3, sy, pz + 1),
            ("ab_d", "alchemy_bench", px + 3, sy, pz + 1),
            ("wp_d", "waypoint_obelisk", px - 4, sy, pz - 3),
            ("st_d", "spike_trap", px + 2, sy, pz - 2),
            ("sl_d", "slow_trap", px + 3, sy, pz - 2),
            ("r1_d", "rail_track", px - 2, sy, pz + 3),
            ("r2_d", "rail_track", px - 1, sy, pz + 3),
            ("r3_d", "rail_track", px, sy, pz + 3),
            ("r4_d", "rail_track", px + 1, sy, pz + 3),
            ("cf_d", "campfire", px - 1, sy, pz - 2),
        )
        for sid, stype, x, y, z in demo_structs:
            self.sim.structures[(x, y, z)] = StructureInstance(sid, stype, x, y, z, activated=True)
        for i in range(4):
            cx, cz = px - 4 + i, pz + 2
            self.sim.crops[(cx, sy, cz)] = CropState("wheat", cx, sy, cz, growth=i * 34.0, stage=i)
        self.sim.vehicles["cart_demo"] = VehicleEntity("cart_demo", "minecart", Vec3(px - 0.5, float(sy) + 0.1, pz + 3.5))
        # Phase 3 보스 소환 (상단 중앙 보스 HP 바 확인용)
        evs: list[GameEvent] = []
        boss = self.sim.summon_boss("forest_guardian", evs)
        if boss is not None:
            boss.pos = Vec3(px + 5.5, float(self.sim.world.get_surface_y(px + 5, pz - 5)), pz - 5.5)
        self.world_renderer.sync(self.sim, initial_burst=True)

    def _on_input(self, key: str) -> None:
        if not isinstance(key, str):
            return
        mode = getattr(self, "mode", GameMode.TITLE)
        if mode == GameMode.TITLE:
            return
        sim = getattr(self, "sim", None)
        hud = getattr(self, "hud", None)
        audio = getattr(self, "audio", None)
        audio_play = getattr(audio, "play", None)
        edges = getattr(self, "_edges", None)
        if not isinstance(edges, dict):
            edges = {}
            self._edges = edges

        if mode == GameMode.WORLD_SELECT:
            if key == "escape":
                if callable(audio_play):
                    audio_play("ui_click")
                clear_transient = getattr(hud, "clear_transient_state", None)
                if callable(clear_transient):
                    clear_transient()
                self.mode = GameMode.TITLE
                show_title = getattr(hud, "show_title", None)
                if callable(show_title):
                    show_title()
            elif key == "enter":
                submit_btn = None
                screen_root = getattr(hud, "screen_root", None)
                create_label = tr("btn.create_world")
                for child in getattr(screen_root, "children", ()):
                    if getattr(child, "text", None) == create_label and callable(getattr(child, "on_click", None)):
                        submit_btn = child
                        break
                if submit_btn is not None:
                    submit_btn.on_click()
                else:
                    self.create_and_start_world(tr("world.default_name"), None)
            return

        if key == "escape":
            craft_search = getattr(hud, "_craft_search_field", None)
            if craft_search is not None and getattr(craft_search, "active", False):
                try:
                    craft_search.active = False
                except Exception:  # noqa: BLE001
                    pass
            if mode in (
                GameMode.INVENTORY,
                GameMode.STORAGE,
                GameMode.WAYPOINT,
                GameMode.SHOP,
                GameMode.PORTAL,
                GameMode.INN,
            ):
                self.resume_playing()
            elif mode == GameMode.PAUSED:
                if getattr(hud, "_keybinds_open", False):
                    if callable(audio_play):
                        audio_play("ui_click")
                    show_paused = getattr(hud, "show_paused", None)
                    if callable(show_paused):
                        show_paused()
                else:
                    self.resume_playing()
            elif mode == GameMode.PLAYING and sim is not None:
                if getattr(hud, "_milestones_open", False):
                    toggle_ms = getattr(hud, "toggle_milestones", None)
                    if callable(toggle_ms):
                        toggle_ms(sim)
                elif getattr(hud, "_victory_open", False) or getattr(hud, "_skills_open", False):
                    self.resume_playing()
                else:
                    edges.clear()
                    self.mode = GameMode.PAUSED
                    sim.mode = GameMode.PAUSED
                    show_paused = getattr(hud, "show_paused", None)
                    if callable(show_paused):
                        show_paused()
            return

        craft_search = getattr(hud, "_craft_search_field", None)
        if bool(getattr(craft_search, "active", False)):
            if key in ("enter", "return"):
                submit_fn = getattr(hud, "submit_craft_search", None)
                if callable(submit_fn):
                    submit_fn()
                elif sim is not None and hud is not None:
                    raw_txt = getattr(craft_search, "text", "")
                    hud._craft_search_query = raw_txt.strip() if isinstance(raw_txt, str) else ""
                    hud._craft_page = 0
                    show_inv = getattr(hud, "show_inventory", None)
                    if callable(show_inv):
                        show_inv(sim)
            return

        if mode == GameMode.PLAYING and (
            getattr(hud, "_milestones_open", False)
            or getattr(hud, "_victory_open", False)
            or getattr(hud, "_skills_open", False)
        ):
            if key == "j" and getattr(hud, "_milestones_open", False) and sim is not None:
                edges.clear()
                toggle_ms = getattr(hud, "toggle_milestones", None)
                if callable(toggle_ms):
                    toggle_ms(sim)
            elif key == "k" and getattr(hud, "_skills_open", False) and sim is not None:
                self.resume_playing()
            return

        if key == "i" and sim is not None:
            if mode == GameMode.PLAYING:
                edges.clear()
                self.mode = GameMode.INVENTORY
                sim.mode = GameMode.INVENTORY
                show_inv = getattr(hud, "show_inventory", None)
                if callable(show_inv):
                    show_inv(sim)
            elif mode == GameMode.INVENTORY:
                self.resume_playing()
            return

        if key == "k" and mode == GameMode.INVENTORY and sim is not None:
            self.open_skills_modal()
            return

        if mode != GameMode.PLAYING or sim is None:
            return

        if key == "f5":
            self.manual_save()
        elif key == "m":
            toggle_mm = getattr(hud, "toggle_minimap_size", None)
            if callable(toggle_mm):
                toggle_mm()
        elif key == "j":
            edges.clear()
            toggle_ms = getattr(hud, "toggle_milestones", None)
            if callable(toggle_ms):
                toggle_ms(sim)
        elif key == "k":
            self.open_skills_modal()
        elif key == "x":
            player = getattr(sim, "player", None)
            riding_vid = getattr(player, "riding_vehicle_id", None)
            is_riding = isinstance(riding_vid, str) and bool(riding_vid)
            find_fn = getattr(sim, "nearest_reclaimable_vehicle", None)
            near_vid = find_fn() if callable(find_fn) else None
            eq_skills = getattr(player, "equipped_skills", ())
            has_slot4 = (
                isinstance(eq_skills, (list, tuple))
                and len(eq_skills) >= 4
                and isinstance(eq_skills[3], str)
                and bool(eq_skills[3])
            )
            # META-F008: 비탑승 전투 중(안전지대 외부 + 16m 이내 추적/습격/보스 몹 존재)에는 X 키가 4번 스킬을 우선 발동
            in_combat = False
            if has_slot4 and not is_riding and player is not None:
                ppos = getattr(player, "pos", None)
                px = getattr(ppos, "x", None)
                pz = getattr(ppos, "z", None)
                if (
                    isinstance(px, (int, float))
                    and not isinstance(px, bool)
                    and isinstance(pz, (int, float))
                    and not isinstance(pz, bool)
                    and math.isfinite(px)
                    and math.isfinite(pz)
                ):
                    sz_fn = getattr(sim, "is_in_safe_zone", None)
                    if callable(sz_fn):
                        in_safe = bool(sz_fn())
                    else:
                        sz_at_fn = getattr(sim, "safe_zone_at", None)
                        in_safe = bool(sz_at_fn()) if callable(sz_at_fn) else False
                    if not in_safe:
                        for mob in getattr(sim, "monsters", ()) or ():
                            mpos = getattr(mob, "pos", None)
                            mx = getattr(mpos, "x", None)
                            mz = getattr(mpos, "z", None)
                            if (
                                not isinstance(mx, (int, float))
                                or isinstance(mx, bool)
                                or not isinstance(mz, (int, float))
                                or isinstance(mz, bool)
                            ):
                                continue
                            if not (math.isfinite(mx) and math.isfinite(mz)):
                                continue
                            if math.hypot(mx - px, mz - pz) <= 16.0 and (
                                getattr(mob, "ai_state", None) == "chase"
                                or getattr(mob, "is_raider", False)
                                or getattr(mob, "tier", "regular") in ("mid_boss", "rare_boss", "main_boss")
                            ):
                                in_combat = True
                                break
            if in_combat:
                edges["x"] = True
            elif is_riding or (isinstance(near_vid, str) and near_vid):
                self.reclaim_nearest_vehicle()
            elif has_slot4:
                edges["x"] = True
            else:
                self.reclaim_nearest_vehicle()
        elif key == "q":
            self.cam_yaw_target = _normalize_yaw_deg(
                _normalize_yaw_deg(getattr(self, "cam_yaw_target", 45.0), 45.0) - 90.0,
                45.0,
            )
        elif key == "e":
            self.cam_yaw_target = _normalize_yaw_deg(
                _normalize_yaw_deg(getattr(self, "cam_yaw_target", 45.0), 45.0) + 90.0,
                45.0,
            )
        elif key == "scroll up":
            cur_fov = _strict_finite_float(getattr(camera, "fov", _CAM_FOV_DEFAULT), _CAM_FOV_DEFAULT)
            cur_target = _strict_finite_float(getattr(self, "cam_fov_target", None), cur_fov)
            cur_target = max(_CAM_FOV_MIN, min(_CAM_FOV_MAX, cur_target))
            self.cam_fov_target = max(_CAM_FOV_MIN, cur_target - 2.0)
        elif key == "scroll down":
            cur_fov = _strict_finite_float(getattr(camera, "fov", _CAM_FOV_DEFAULT), _CAM_FOV_DEFAULT)
            cur_target = _strict_finite_float(getattr(self, "cam_fov_target", None), cur_fov)
            cur_target = max(_CAM_FOV_MIN, min(_CAM_FOV_MAX, cur_target))
            self.cam_fov_target = min(_CAM_FOV_MAX, cur_target + 2.0)
        elif key in "123456789" and len(key) == 1:
            select_hb = getattr(sim, "select_hotbar", None)
            if callable(select_hb):
                select_hb(int(key) - 1)
        elif key in ("space", "shift", "left shift", "f", "r", "v", "c", "tab", "b", "t", "left mouse down", "right mouse down"):
            edges[key] = True

    def _compute_mouse_aim_and_target(self) -> tuple[float, float, tuple[int, int, int] | None, tuple[int, int, int] | None]:
        sim = getattr(self, "sim", None)
        player = getattr(sim, "player", None)
        p = getattr(player, "pos", None)
        if sim is None or p is None:
            return (
                _strict_finite_float(getattr(player, "facing_x", 0.0), 0.0),
                _strict_finite_float(getattr(player, "facing_z", 1.0), 1.0),
                None,
                None,
            )
        # 직교 카메라에서 마우스 UI 좌표 -> 광선 원점/방향 계산 (aspect_ratio 이중 곱셈 제거)
        try:
            mx, my = float(mouse.x), float(mouse.y)
            cam_pos = camera.world_position
            cam_right = camera.right
            cam_up = camera.up
            orig_t = compute_ortho_ray_origin(
                (float(cam_pos.x), float(cam_pos.y), float(cam_pos.z)),
                (float(cam_right.x), float(cam_right.y), float(cam_right.z)),
                (float(cam_up.x), float(cam_up.y), float(cam_up.z)),
                mx,
                my,
                float(camera.fov),
            )
            dir_np = camera.forward
            ray_orig = Vec3(orig_t[0], orig_t[1], orig_t[2])
            ray_dir = Vec3(float(dir_np.x), float(dir_np.y), float(dir_np.z))

            # 전투 시선 (ax, az): 마우스 직교 광선과 플레이어 수평면(y = p.y + 0.9) 교점으로 고도 시차 제거
            aim_x: float | None = None
            aim_z: float | None = None
            if math.isfinite(ray_dir.y) and abs(ray_dir.y) > 1e-6:
                plane_y = float(p.y) + 0.9
                t_plane = (plane_y - ray_orig.y) / ray_dir.y
                if math.isfinite(t_plane) and t_plane > 0.0:
                    hx = ray_orig.x + ray_dir.x * t_plane
                    hz = ray_orig.z + ray_dir.z * t_plane
                    if math.isfinite(hx) and math.isfinite(hz):
                        aim_x = hx - float(p.x)
                        aim_z = hz - float(p.z)

            active = sim.active_item_stack()
            idef = ITEMS.get(active.item_id) if active else None
            include_water = bool(idef and (idef.place_vehicle == "rowboat" or idef.kind == "tool_fishing"))
            hit = raycast_voxel(
                ray_orig,
                ray_dir,
                max_dist=140.0,
                world=sim.world,
                include_non_solid=True,
                extra_targets=sim.structures,
                include_water=include_water,
                extra_targets_2=sim.crops,
            )
            target_block = hit.block_pos if hit is not None else None
            place_block = hit.place_pos if hit is not None else None
            if aim_x is not None and aim_z is not None:
                return aim_x, aim_z, target_block, place_block
            if hit is not None:
                ax = (hit.block_pos[0] + 0.5) - p.x
                az = (hit.block_pos[2] + 0.5) - p.z
                return ax, az, target_block, place_block
        except Exception:  # noqa: BLE001
            pass
        return (
            _strict_finite_float(getattr(player, "facing_x", 0.0), 0.0),
            _strict_finite_float(getattr(player, "facing_z", 1.0), 1.0),
            None,
            None,
        )

    def _extract_event_shake_dir(self, pl: dict) -> tuple[float, float] | None:
        if not isinstance(pl, dict):
            return None
        for key in ("knock_dir", "knockback_dir"):
            raw = pl.get(key)
            if isinstance(raw, (list, tuple)) and len(raw) >= 2:
                dx = _strict_finite_float(raw[0], float("nan"))
                dz = _strict_finite_float(raw[1], float("nan"))
                if math.isfinite(dx) and math.isfinite(dz):
                    mag = math.hypot(dx, dz)
                    if math.isfinite(mag) and mag > 1e-6:
                        return (dx / mag, dz / mag)
        pos = pl.get("pos")
        sim = getattr(self, "sim", None)
        if sim is not None and pos is not None:
            if isinstance(pos, Vec3):
                raw_t = (pos.x, pos.z)
            elif isinstance(pos, (list, tuple)) and len(pos) >= 3:
                raw_t = (pos[0], pos[2])
            else:
                return None
            tx = _strict_finite_float(raw_t[0], float("nan"))
            tz = _strict_finite_float(raw_t[1], float("nan"))
            p = getattr(sim, "player", None)
            ppos = getattr(p, "pos", None)
            px = _strict_finite_float(getattr(ppos, "x", None), float("nan"))
            pz = _strict_finite_float(getattr(ppos, "z", None), float("nan"))
            if all(math.isfinite(v) for v in (tx, tz, px, pz)):
                dx, dz = px - tx, pz - tz
                mag = math.hypot(dx, dz)
                if math.isfinite(mag) and mag > 1e-6:
                    return (dx / mag, dz / mag)
        return None

    def _trigger_shake(
        self,
        duration: float,
        amp: float,
        dir_xz: tuple[float, float] | None = None,
    ) -> None:
        dur = max(0.0, min(0.6, _strict_finite_float(duration, 0.0)))
        mag = max(0.0, min(0.6, _strict_finite_float(amp, 0.0)))
        if dur <= 0.0 or mag <= 0.0:
            return
        cur_t = max(0.0, min(0.6, _strict_finite_float(getattr(self, "_shake_timer", 0.0), 0.0)))
        cur_a = max(0.0, min(0.6, _strict_finite_float(getattr(self, "_shake_amp", 0.0), 0.0)))
        cur_d = max(0.0, min(0.6, _strict_finite_float(getattr(self, "_shake_duration", 0.0), 0.0)))
        self._shake_timer = max(cur_t, dur)
        self._shake_amp = max(cur_a, mag)
        self._shake_duration = max(cur_d, self._shake_timer)
        if dir_xz is not None:
            self._shake_dir = dir_xz

    def _handle_physics_cues(self, cues: list, dt: float) -> None:
        safe_dt = max(0.0, min(0.1, _strict_finite_float(dt, 0.0)))
        cds = getattr(self, "_cue_sfx_cd", None)
        if not isinstance(cds, dict):
            cds = {}
            self._cue_sfx_cd = cds
        for ck in list(cds.keys()):
            rem = _strict_finite_float(cds.get(ck, 0.0), 0.0) - safe_dt
            if rem <= 0.0:
                cds.pop(ck, None)
            else:
                cds[ck] = rem

        if not isinstance(cues, (list, tuple)) or not cues:
            return

        audio = getattr(self, "audio", None)
        audio_play = getattr(audio, "play", None)
        can_play = callable(audio_play)

        for cue in cues:
            kind = getattr(cue, "kind", None)
            if not isinstance(kind, str) or not kind:
                continue
            intensity = max(0.0, min(2.0, _strict_finite_float(getattr(cue, "intensity", 1.0), 0.0)))
            if intensity <= 0.0:
                continue
            pos = getattr(cue, "pos", None)
            has_pos, dist = self._resolve_event_dist(pos)
            if has_pos and dist is None:
                continue

            if kind == "land":
                if (not has_pos) or (dist is not None and dist <= 12.0):
                    cur_imp = _strict_finite_float(getattr(self, "_cam_dip_impulse", 0.0), 0.0)
                    self._cam_dip_impulse = max(cur_imp, min(_CAM_DIP_MAX, intensity * 0.22))
                    if intensity >= 0.65:
                        self._trigger_shake(0.07, min(0.14, 0.08 * intensity))
                    if can_play and intensity >= 0.35 and cds.get("land", 0.0) <= 0.0:
                        vol = self._spatial_volume_scale(pos, 0.28 * min(1.3, intensity), 14.0)
                        if vol > 0.0:
                            audio_play("place", volume_scale=vol)
                            cds["land"] = 0.15
            elif kind == "water_splash":
                if can_play and intensity >= 0.25 and cds.get("water_splash", 0.0) <= 0.0:
                    vol = self._spatial_volume_scale(pos, 0.22 * min(1.3, intensity), 18.0)
                    if vol > 0.0:
                        audio_play("dash", volume_scale=vol)
                        cds["water_splash"] = 0.18
            elif kind == "proj_impact":
                if can_play and cds.get("proj_impact", 0.0) <= 0.0:
                    vol = self._spatial_volume_scale(pos, 0.22 * min(1.2, intensity), 18.0)
                    if vol > 0.0:
                        audio_play("mine", volume_scale=vol)
                        cds["proj_impact"] = 0.10
            elif kind == "rail_spark":
                if can_play and intensity >= 0.4 and cds.get("rail_spark", 0.0) <= 0.0:
                    vol = self._spatial_volume_scale(pos, 0.16, 14.0)
                    if vol > 0.0:
                        audio_play("mine", volume_scale=vol)
                        cds["rail_spark"] = 0.20

    def _update_camera(self, dt: float, snap: bool = False) -> None:
        sim = getattr(self, "sim", None)
        if sim is None:
            return
        raw_dt = _strict_finite_float(dt, 0.0)
        if raw_dt < 0.0:
            raw_dt = 0.0
        safe_dt = min(0.1, raw_dt)
        timer_dt = min(10.0, raw_dt)

        player = getattr(sim, "player", None)
        p = getattr(player, "pos", None)
        px = max(-_CAM_WORLD_BOUND, min(_CAM_WORLD_BOUND, _strict_finite_float(getattr(p, "x", 0.0), 0.0)))
        py = max(-_CAM_WORLD_BOUND, min(_CAM_WORLD_BOUND, _strict_finite_float(getattr(p, "y", 0.0), 0.0)))
        pz = max(-_CAM_WORLD_BOUND, min(_CAM_WORLD_BOUND, _strict_finite_float(getattr(p, "z", 0.0), 0.0)))

        yaw_target = _normalize_yaw_deg(getattr(self, "cam_yaw_target", 45.0), 45.0)
        self.cam_yaw_target = yaw_target
        cur_yaw = _normalize_yaw_deg(getattr(self, "cam_yaw", yaw_target), yaw_target)
        cam_pitch = max(
            10.0,
            min(80.0, _strict_finite_float(getattr(self, "cam_pitch", _CAM_PITCH_DEFAULT), _CAM_PITCH_DEFAULT)),
        )
        cam_dist = max(5.0, min(120.0, _strict_finite_float(getattr(self, "cam_dist", 42.0), 42.0)))

        if snap:
            self.cam_yaw = yaw_target
        else:
            a_yaw = 1.0 - math.exp(-safe_dt * 10.5) if safe_dt > 0.0 else 0.0
            yaw_delta = ((yaw_target - cur_yaw + 180.0) % 360.0) - 180.0
            self.cam_yaw = _normalize_yaw_deg(cur_yaw + yaw_delta * a_yaw, yaw_target)

        focus_y_target = max(-_CAM_WORLD_BOUND, min(_CAM_WORLD_BOUND, py + 1.1))
        prev_fx = _strict_finite_float(getattr(self, "_cam_focus_x", None), float("nan"))
        prev_fy = _strict_finite_float(getattr(self, "_cam_focus_y", None), float("nan"))
        prev_fz = _strict_finite_float(getattr(self, "_cam_focus_z", None), float("nan"))
        focus_valid = (
            math.isfinite(prev_fx)
            and math.isfinite(prev_fy)
            and math.isfinite(prev_fz)
            and abs(prev_fx) <= _CAM_WORLD_BOUND
            and abs(prev_fy) <= _CAM_WORLD_BOUND
            and abs(prev_fz) <= _CAM_WORLD_BOUND
        )

        if snap or not focus_valid:
            fx, fy, fz = px, focus_y_target, pz
            lx, lz = 0.0, 0.0
            dip = 0.0
            self._cam_dip_impulse = 0.0
        else:
            a_follow = 1.0 - math.exp(-safe_dt * _CAM_FOLLOW_RATE) if safe_dt > 0.0 else 0.0
            fx = max(-_CAM_WORLD_BOUND, min(_CAM_WORLD_BOUND, lerp(prev_fx, px, a_follow)))
            fy = max(-_CAM_WORLD_BOUND, min(_CAM_WORLD_BOUND, lerp(prev_fy, focus_y_target, a_follow)))
            fz = max(-_CAM_WORLD_BOUND, min(_CAM_WORLD_BOUND, lerp(prev_fz, pz, a_follow)))

            vel = getattr(player, "vel", None)
            vx = max(-50.0, min(50.0, _strict_finite_float(getattr(vel, "x", 0.0), 0.0)))
            vz = max(-50.0, min(50.0, _strict_finite_float(getattr(vel, "z", 0.0), 0.0)))
            if math.hypot(vx, vz) < 1e-4:
                vid = getattr(player, "riding_vehicle_id", None)
                vehs = getattr(sim, "vehicles", None)
                if isinstance(vid, str) and isinstance(vehs, dict) and vid in vehs:
                    veh = vehs[vid]
                    vx = max(-50.0, min(50.0, _strict_finite_float(getattr(veh, "vel_x", 0.0), 0.0)))
                    vz = max(-50.0, min(50.0, _strict_finite_float(getattr(veh, "vel_z", 0.0), 0.0)))
            raw_lx = vx * _CAM_VEL_LOOKAHEAD_SCALE
            raw_lz = vz * _CAM_VEL_LOOKAHEAD_SCALE
            raw_mag = math.hypot(raw_lx, raw_lz)
            if raw_mag > _CAM_MAX_LOOKAHEAD and raw_mag > 1e-6:
                scale_l = _CAM_MAX_LOOKAHEAD / raw_mag
                raw_lx *= scale_l
                raw_lz *= scale_l

            prev_lx = max(-_CAM_MAX_LOOKAHEAD, min(_CAM_MAX_LOOKAHEAD, _strict_finite_float(getattr(self, "_cam_look_x", 0.0), 0.0)))
            prev_lz = max(-_CAM_MAX_LOOKAHEAD, min(_CAM_MAX_LOOKAHEAD, _strict_finite_float(getattr(self, "_cam_look_z", 0.0), 0.0)))
            a_look = 1.0 - math.exp(-safe_dt * _CAM_LOOKAHEAD_RATE) if safe_dt > 0.0 else 0.0
            lx = lerp(prev_lx, raw_lx, a_look)
            lz = lerp(prev_lz, raw_lz, a_look)

            land_imp = max(0.0, min(2.0, _strict_finite_float(getattr(player, "land_impact", 0.0), 0.0)))
            dip_imp = max(0.0, min(_CAM_DIP_MAX, _strict_finite_float(getattr(self, "_cam_dip_impulse", 0.0), 0.0)))
            target_dip = -min(_CAM_DIP_MAX, land_imp * _CAM_DIP_LAND_SCALE + dip_imp)
            cur_dip = max(-_CAM_DIP_MAX, min(0.0, _strict_finite_float(getattr(self, "_cam_dip", 0.0), 0.0)))
            a_dip = 1.0 - math.exp(-safe_dt * _CAM_DIP_RATE) if safe_dt > 0.0 else 0.0
            dip = lerp(cur_dip, target_dip, a_dip)
            dip_imp *= math.exp(-safe_dt * _CAM_DIP_IMPULSE_DECAY)
            self._cam_dip_impulse = 0.0 if dip_imp < 1e-4 else dip_imp

        self._cam_focus_x = fx
        self._cam_focus_y = fy
        self._cam_focus_z = fz
        self._cam_look_x = lx
        self._cam_look_z = lz
        self._cam_dip = dip

        cam_fov_now = _strict_finite_float(getattr(camera, "fov", _CAM_FOV_DEFAULT), _CAM_FOV_DEFAULT)
        fov_target = max(
            _CAM_FOV_MIN,
            min(_CAM_FOV_MAX, _strict_finite_float(getattr(self, "cam_fov_target", None), cam_fov_now)),
        )
        self.cam_fov_target = fov_target
        dash_timer = _strict_finite_float(getattr(player, "dash_timer", 0.0), 0.0)
        dash_kick = _CAM_DASH_FOV_KICK if (not snap and dash_timer > 0.0) else 0.0

        boss_zoom = 0.0
        active_boss_fn = getattr(sim, "active_boss", None)
        if callable(active_boss_fn):
            try:
                if active_boss_fn() is not None:
                    boss_zoom = _CAM_BOSS_FOV_BONUS
            except Exception:  # noqa: BLE001
                boss_zoom = 0.0

        fov_kick = max(-2.0, min(0.0, _strict_finite_float(getattr(self, "_fov_kick", 0.0), 0.0)))
        fov_out_of_bounds = not (_CAM_FOV_MIN <= cam_fov_now <= _CAM_FOV_MAX)
        if snap:
            self._fov_kick = 0.0
            new_fov = max(_CAM_FOV_MIN, min(_CAM_FOV_MAX, fov_target + boss_zoom))
            if fov_out_of_bounds or abs(new_fov - cam_fov_now) > 1e-5:
                camera.fov = new_fov
        else:
            desired_fov = max(_CAM_FOV_MIN, min(_CAM_FOV_MAX, fov_target + dash_kick + boss_zoom + fov_kick))
            cur_fov = max(_CAM_FOV_MIN, min(_CAM_FOV_MAX, cam_fov_now))
            if fov_out_of_bounds or abs(desired_fov - cur_fov) > 1e-4:
                a_fov = 1.0 - math.exp(-safe_dt * _CAM_FOV_RATE) if safe_dt > 0.0 else 0.0
                new_fov = max(_CAM_FOV_MIN, min(_CAM_FOV_MAX, lerp(cur_fov, desired_fov, a_fov)))
                if abs(new_fov - desired_fov) <= 1e-4:
                    new_fov = desired_fov
                if fov_out_of_bounds or abs(new_fov - cam_fov_now) > 1e-5:
                    camera.fov = new_fov
            fov_kick *= math.exp(-safe_dt * 14.0)
            self._fov_kick = 0.0 if abs(fov_kick) < 1e-4 else fov_kick

        st = max(0.0, min(0.6, _strict_finite_float(getattr(self, "_shake_timer", 0.0), 0.0)))
        sa = max(0.0, min(1.0, _strict_finite_float(getattr(self, "_shake_amp", 0.0), 0.0)))
        if st <= 0.0 or sa <= 0.0:
            self._shake_timer = 0.0
            self._shake_amp = 0.0
            self._shake_duration = 0.0
            self._shake_dir = (0.0, 0.0)
            sx = sy = sz = 0.0
        elif snap:
            self._shake_timer = st
            self._shake_amp = sa
            sx = sy = sz = 0.0
        else:
            dur = max(0.09, min(0.6, _strict_finite_float(getattr(self, "_shake_duration", st), st)), st)
            self._shake_duration = dur
            frac = max(0.0, min(1.0, st / dur))
            scale = sa * (frac * frac)
            raw_phase = _strict_finite_float(getattr(self, "_shake_phase", 0.0), 0.0)
            if abs(raw_phase) > _CAM_YAW_MAX_ABS:
                raw_phase = 0.0
            phase = (raw_phase + max(safe_dt, 0.016) * 44.0) % (2.0 * math.pi * 100.0)
            self._shake_phase = phase
            hx = math.sin(phase) * 0.65 + math.sin(phase * 2.17 + 1.1) * 0.35
            hy = math.cos(phase * 1.43 + 0.5) * 0.65 + math.sin(phase * 2.71) * 0.35
            hz = math.cos(phase * 1.19 + 2.0) * 0.55 + math.sin(phase * 2.33) * 0.45
            raw_dir = getattr(self, "_shake_dir", (0.0, 0.0))
            if isinstance(raw_dir, (tuple, list)) and len(raw_dir) >= 2:
                dx = max(-1.0, min(1.0, _strict_finite_float(raw_dir[0], 0.0)))
                dz = max(-1.0, min(1.0, _strict_finite_float(raw_dir[1], 0.0)))
            else:
                dx = dz = 0.0
            sx = (hx + dx * 0.60) * scale
            sy = hy * scale * 0.80
            sz = (hz + dz * 0.60) * scale
            self._shake_timer = max(0.0, st - timer_dt)
            if self._shake_timer <= 0.0:
                self._shake_amp = 0.0
                self._shake_duration = 0.0
                self._shake_dir = (0.0, 0.0)

        yaw_rad = math.radians(self.cam_yaw)
        pitch_rad = math.radians(cam_pitch)
        horiz = math.cos(pitch_rad) * cam_dist
        vert = math.sin(pitch_rad) * cam_dist

        target_x = fx + lx
        target_y = fy + dip
        target_z = fz + lz
        # 직교 2.5D 카메라는 camera.look_at()(Ursina look_in_direction 롤 누적 결함) 대신
        # 명시적 제로-롤 오일러 회전(pitch, yaw, 0.0)과 평행 이동 쉐이크만 사용한다.
        camera.position = UVec3(
            target_x - math.sin(yaw_rad) * horiz + sx,
            target_y + vert + sy,
            target_z - math.cos(yaw_rad) * horiz + sz,
        )
        camera.rotation = (cam_pitch, self.cam_yaw, 0.0)

    def _verify_camera_invariants_for_smoke(self) -> bool:
        """실제 Ursina 런타임(--smoke-frames)에서 4방향 Q/E 제로-롤, 클리핑, WASD 축 일치, 구름 비간섭을 단언한다."""
        lens = getattr(camera, "lens", None)
        if lens is None or getattr(self, "sim", None) is None:
            return True
        sim = self.sim
        assert sim is not None
        saved_yaw = _normalize_yaw_deg(getattr(self, "cam_yaw", 45.0), 45.0)
        saved_target = _normalize_yaw_deg(getattr(self, "cam_yaw_target", saved_yaw), saved_yaw)
        wr = getattr(self, "world_renderer", None)
        try:
            near_plane = float(lens.get_near())
            far_plane = float(lens.get_far())
            if near_plane >= 0.0 or far_plane < 200.0:
                logger.error("스모크 카메라 클리핑 평면 불일치: near=%s far=%s", near_plane, far_plane)
                return False

            # 4방향 아이소메트릭 각도 + E 키 4회전 전 구간 제로-롤/수평/WASD 축 검증
            self.cam_yaw_target = 45.0
            self._update_camera(0.0, snap=True)
            for step_idx in range(4):
                yaw = _normalize_yaw_deg(self.cam_yaw, 45.0)
                rot_z = float(getattr(camera, "rotation_z", 0.0))
                rgt = camera.right
                fwd = camera.forward
                if abs(rot_z) >= 1e-3:
                    logger.error("스모크 카메라 롤 누적 검출(step=%d yaw=%.1f): rotation_z=%.6f", step_idx, yaw, rot_z)
                    return False
                if abs(float(rgt.y)) >= 1e-3:
                    logger.error("스모크 카메라 수평 축 기울어짐(step=%d yaw=%.1f): right.y=%.6f", step_idx, yaw, float(rgt.y))
                    return False

                fxz_len = math.hypot(float(fwd.x), float(fwd.z))
                if fxz_len < 1e-6:
                    logger.error("스모크 카메라 forward 투영 0(yaw=%.1f)", yaw)
                    return False
                wx, wz = camera_to_world_move(1.0, 0.0, yaw)
                rx, rz = camera_to_world_move(0.0, 1.0, yaw)
                dot_w = (float(fwd.x) / fxz_len) * wx + (float(fwd.z) / fxz_len) * wz
                dot_d = float(rgt.x) * rx + float(rgt.z) * rz
                if dot_w < 0.999 or dot_d < 0.999:
                    logger.error(
                        "스모크 WASD 축 불일치(yaw=%.1f): dot_w=%.6f dot_d=%.6f",
                        yaw,
                        dot_w,
                        dot_d,
                    )
                    return False

                # 구름이 카메라-플레이어 사이에 침입하지 않는지(전방 원경) 확인
                if wr is not None:
                    wr.sync(sim, initial_burst=False, cam_yaw=yaw)
                    p = sim.player.pos
                    for item in getattr(wr, "_cloud_nodes", ()):
                        ent = item.get("ent")
                        if ent is None or not getattr(ent, "enabled", False):
                            continue
                        cpos = ent.position
                        rel_fwd = (float(cpos.x) - float(p.x)) * wx + (float(cpos.z) - float(p.z)) * wz
                        if rel_fwd <= 0.0:
                            logger.error("스모크 구름 시야 간섭 검출(yaw=%.1f): rel_fwd=%.3f", yaw, rel_fwd)
                            return False

                # E 키로 +90° 회전 후 스냅
                self._on_input("e")
                self._update_camera(0.0, snap=True)

            if abs(float(getattr(camera, "rotation_z", 0.0))) >= 1e-3 or abs(self.cam_yaw - 45.0) > 1e-3:
                logger.error("스모크 4회전 복귀 실패: yaw=%.3f rot_z=%.6f", self.cam_yaw, float(camera.rotation_z))
                return False

            logger.info(
                "스모크 실제 Ursina 카메라 불변식 통과 (4방향 제로-롤, clip_near=%.1f, clip_far=%.1f, WASD 일치)",
                near_plane,
                far_plane,
            )
            return True
        except Exception as exc:  # noqa: BLE001
            logger.error("스모크 카메라 불변식 검증 예외: %s", exc)
            return False
        finally:
            self.cam_yaw_target = saved_target
            self.cam_yaw = saved_yaw
            self._update_camera(0.0, snap=True)
            if wr is not None:
                try:
                    wr.sync(sim, initial_burst=False, cam_yaw=self.cam_yaw)
                except TypeError:
                    wr.sync(sim)

    def _finish_smoke_run(self) -> None:
        """스모크 검증 종료 시 카메라 불변식 검증·스크린샷 캡처 및 실패 플래그 설정 후 종료한다."""
        if not self._verify_camera_invariants_for_smoke():
            self._smoke_failed = True
        shot_path = getattr(self, "screenshot_path", None)
        if shot_path is not None:
            try:
                shot_path.parent.mkdir(parents=True, exist_ok=True)
                p3d_shot = Filename.fromOsSpecific(str(shot_path.resolve()))
                ok = bool(self.app.win.saveScreenshot(p3d_shot))
                if ok:
                    logger.info("스크린샷 저장 완료: %s", shot_path)
                else:
                    logger.error("스크린샷 저장 실패(saveScreenshot=False): %s", shot_path)
                    self._smoke_failed = True
            except Exception as exc:  # noqa: BLE001
                logger.error("스크린샷 저장 실패: %s", exc)
                self._smoke_failed = True
        application.quit()

    def _update(self) -> None:
        self._frame_count = _safe_int(getattr(self, "_frame_count", 0), 0) + 1
        dt = _strict_finite_float(getattr(utime, "dt", 0.016), 0.016)
        if dt < 0.0:
            dt = 0.016

        sim = getattr(self, "sim", None)
        mode = getattr(self, "mode", GameMode.TITLE)
        smoke_frames = max(0, _safe_int(getattr(self, "smoke_frames", 0), 0))
        hud = getattr(self, "hud", None)
        edges = getattr(self, "_edges", None)
        if not isinstance(edges, dict):
            edges = {}
            self._edges = edges

        if sim is not None and mode == GameMode.PLAYING:
            hit_stop = max(0.0, min(_MAX_HIT_STOP, _strict_finite_float(getattr(self, "_hit_stop", 0.0), 0.0)))
            self._hit_stop = hit_stop
            if hit_stop > 0.0:
                self._hit_stop = max(0.0, hit_stop - dt)
                self._update_camera(dt)
                if smoke_frames > 0 and self._frame_count >= smoke_frames:
                    self._finish_smoke_run()
                return

            # 카메라 회전·위치·FOV를 마우스 레이캐스트/WASD 입력 전에 선반영해 1프레임 지연과 방향 불일치를 제거
            self._update_camera(dt)

            modal_open = bool(
                getattr(hud, "_milestones_open", False)
                or getattr(hud, "_victory_open", False)
                or getattr(hud, "_skills_open", False)
            )
            yaw_deg = _normalize_yaw_deg(
                getattr(self, "cam_yaw", getattr(self, "cam_yaw_target", 45.0)),
                45.0,
            )
            if modal_open:
                edges.clear()
            else:
                ax, az, target_block, place_block = self._compute_mouse_aim_and_target()
                inp = InputState(
                    move_forward=float(held_keys.get("w", 0)) - float(held_keys.get("s", 0)),
                    move_right=float(held_keys.get("d", 0)) - float(held_keys.get("a", 0)),
                    camera_yaw_deg=yaw_deg,
                    jump_pressed=self._edge("space"),
                    jump_held=bool(held_keys.get("space", False)),
                    dash_pressed=self._edge("shift") or self._edge("left shift"),
                    primary_pressed=self._edge("left mouse down"),
                    primary_held=bool(held_keys.get("left mouse", False)),
                    secondary_pressed=self._edge("right mouse down"),
                    interact_pressed=self._edge("f"),
                    skill_1_pressed=self._edge("r"),
                    skill_2_pressed=self._edge("v"),
                    skill_3_pressed=self._edge("c"),
                    skill_4_pressed=self._edge("x"),
                    build_toggle_pressed=self._edge("tab") or self._edge("b"),
                    rotate_build_pressed=self._edge("t"),
                    aim_dir_x=ax,
                    aim_dir_z=az,
                    target_block=target_block,
                    place_block=place_block,
                )

                # 시뮬레이션 step이 이동/상호작용을 수행하기 전 예비 탭 확보
                pending_station_tab: str | None = None
                if inp.interact_pressed:
                    prompt = sim.nearest_interactable()
                    if prompt is not None and prompt.target_kind == "station":
                        pending_station_tab = prompt.station_tab or _STATION_TAB_BY_TYPE.get(prompt.label) or None

                events = sim.step(dt, inp)
                cues = self._drain_sim_physics_cues()
                er = getattr(self, "entity_renderer", None)
                er_handle_events = getattr(er, "handle_events", None)
                if callable(er_handle_events):
                    er_handle_events(events)
                if cues:
                    er_handle_cues = getattr(er, "handle_physics_cues", None)
                    if callable(er_handle_cues):
                        er_handle_cues(cues, world=getattr(sim, "world", None))
                self._dispatch_events(events)
                self._handle_physics_cues(cues, dt)

                if sim.mode == GameMode.STORAGE:
                    self.mode = GameMode.STORAGE
                    edges.clear()
                    show_storage = getattr(hud, "show_storage", None)
                    if callable(show_storage):
                        show_storage(sim)
                elif sim.mode == GameMode.INVENTORY:
                    self.mode = GameMode.INVENTORY
                    edges.clear()
                    matched_tab = _station_tab_from_events(events)
                    station_tab = matched_tab if matched_tab is not None else pending_station_tab
                    if station_tab:
                        open_inv = getattr(hud, "open_inventory", None)
                        if callable(open_inv):
                            open_inv(initial_category=station_tab, sim=sim)
                    else:
                        show_inv = getattr(hud, "show_inventory", None)
                        if callable(show_inv):
                            show_inv(sim)
                elif sim.mode == GameMode.WAYPOINT:
                    self.mode = GameMode.WAYPOINT
                    edges.clear()
                    show_wp = getattr(hud, "show_waypoint", None)
                    if callable(show_wp):
                        show_wp(sim)
                elif sim.mode == GameMode.SHOP:
                    self.mode = GameMode.SHOP
                    edges.clear()
                    show_shop = getattr(hud, "show_shop", None)
                    if callable(show_shop):
                        show_shop(sim)
                elif sim.mode == GameMode.PORTAL:
                    self.mode = GameMode.PORTAL
                    edges.clear()
                    show_portal = getattr(hud, "show_portal", None)
                    if callable(show_portal):
                        show_portal(sim)
                elif sim.mode == GameMode.INN:
                    self.mode = GameMode.INN
                    edges.clear()
                    show_inn = getattr(hud, "show_inn", None)
                    if callable(show_inn):
                        show_inn(sim)
                elif sim.mode == GameMode.DEAD:
                    self.mode = GameMode.DEAD
                    edges.clear()
                    show_dead = getattr(hud, "show_dead", None)
                    if callable(show_dead):
                        show_dead(sim)

                if getattr(self, "mode", mode) == GameMode.PLAYING:
                    set_ambient = getattr(getattr(self, "audio", None), "set_ambient", None)
                    if callable(set_ambient):
                        set_ambient(sim.active_ambient_track())

                wr = getattr(self, "world_renderer", None)
                wr_sync = getattr(wr, "sync", None)
                if callable(wr_sync):
                    if wr is not None:
                        try:
                            wr.cam_yaw = yaw_deg
                        except Exception:  # noqa: BLE001
                            pass
                    wr_sync(sim)
                er_sync = getattr(er, "sync", None)
                if callable(er_sync):
                    er_sync(sim, dt, target_block, place_block)

                if (
                    not getattr(self, "no_save", True)
                    and getattr(self, "mode", None) == GameMode.PLAYING
                    and sim.mode == GameMode.PLAYING
                    and sim.player.hp > 0.0
                    and sim.should_autosave()
                ):
                    self.manual_save()

        cur_sim = getattr(self, "sim", None)
        if cur_sim is not None:
            update_hud = getattr(hud, "update_hud", None)
            if callable(update_hud):
                cur_yaw = _normalize_yaw_deg(
                    getattr(self, "cam_yaw", getattr(self, "cam_yaw_target", 45.0)),
                    45.0,
                )
                if hud is not None:
                    try:
                        hud.cam_yaw = cur_yaw
                    except Exception:  # noqa: BLE001
                        pass
                update_hud(cur_sim, dt)

        # 스모크 검증/스크린샷 캡처 옵션
        if smoke_frames > 0 and self._frame_count >= smoke_frames:
            self._finish_smoke_run()

    def _dispatch_events(self, events) -> None:
        if events is None:
            return
        try:
            event_list = list(events)
        except TypeError:
            return

        audio = getattr(self, "audio", None)
        audio_play_raw = getattr(audio, "play", None)

        def _play_sfx(name: str, volume_scale: float | None = None) -> None:
            if not callable(audio_play_raw):
                return
            if volume_scale is None:
                audio_play_raw(name)
            else:
                audio_play_raw(name, volume_scale=volume_scale)

        hud = getattr(self, "hud", None)
        hud_toast_raw = getattr(hud, "show_toast", None)

        def _show_toast(msg: str) -> None:
            if callable(hud_toast_raw):
                hud_toast_raw(msg)

        has_player_dead = any(getattr(e, "kind", None) == EventKind.PLAYER_DEAD for e in event_list)
        for ev in event_list:
            k = getattr(ev, "kind", None)
            if k is None:
                continue
            pl = ev.payload if isinstance(getattr(ev, "payload", None), dict) else {}
            if k == EventKind.TOAST:
                text = pl.get("text")
                if isinstance(text, str) and text:
                    _show_toast(text)
            elif k == EventKind.HIT:
                hit_pos = pl.get("pos")
                has_pos, dist = self._resolve_event_dist(hit_pos)
                is_crit = bool(pl.get("is_crit"))
                is_killed = bool(pl.get("killed"))
                raw_cs = pl.get("combo_step", 0)
                combo_step = raw_cs if isinstance(raw_cs, int) and not isinstance(raw_cs, bool) else 0
                sfx_name = "crit_hit" if is_crit else "hit"
                _play_sfx(sfx_name, volume_scale=self._spatial_volume_scale(hit_pos, 1.0, 28.0))
                if (not has_pos) or (dist is not None and dist <= 12.0):
                    hit_stop_val = min(_MAX_HIT_STOP, max(0.0, _strict_finite_float(pl.get("hit_stop", 0.03), 0.0)))
                    if is_killed or combo_step == 2:
                        hit_stop_val = min(_MAX_HIT_STOP, hit_stop_val + 0.025)
                    cur_hs = max(0.0, min(_MAX_HIT_STOP, _strict_finite_float(getattr(self, "_hit_stop", 0.0), 0.0)))
                    self._hit_stop = max(cur_hs, hit_stop_val) if hit_stop_val > 0.0 else cur_hs
                    shake_amp = 0.25 if (is_killed or combo_step == 2) else (0.20 if is_crit else 0.12)
                    self._trigger_shake(
                        0.09,
                        shake_amp,
                        self._extract_event_shake_dir(pl),
                    )
                    if is_crit:
                        cur_kick = _strict_finite_float(getattr(self, "_fov_kick", 0.0), 0.0)
                        self._fov_kick = min(cur_kick, _CAM_CRIT_FOV_PUNCH)
            elif k == EventKind.ATTACK_SWING:
                _play_sfx("swing")
            elif k == EventKind.BLOCK_BROKEN:
                bx, by, bz = pl.get("x"), pl.get("y"), pl.get("z")
                bpos = (bx, by, bz) if (bx is not None or by is not None or bz is not None) else None
                _play_sfx("mine", volume_scale=self._spatial_volume_scale(bpos, 1.0, 28.0))
            elif k == EventKind.BLOCK_PLACED:
                _play_sfx("place")
            elif k == EventKind.DASH:
                _play_sfx("dash")
            elif k == EventKind.SKILL_CAST:
                _play_sfx("skill")
            elif k == EventKind.PICKUP:
                _play_sfx("pickup")
            elif k == EventKind.LEVEL_UP:
                _play_sfx("levelup")
            elif k == EventKind.PLAYER_HURT:
                _play_sfx("hurt")
                flash_hurt = getattr(hud, "flash_hurt", None)
                if callable(flash_hurt):
                    flash_hurt()
                self._trigger_shake(0.12, 0.24, self._extract_event_shake_dir(pl))
            elif k == EventKind.PLAYER_DEAD:
                _play_sfx("dead")
                self._trigger_shake(0.25, 0.30)
            elif k == EventKind.TURRET_SHOT:
                _play_sfx("turret_shot", volume_scale=self._spatial_volume_scale(pl.get("origin"), 0.65, 26.0))
            elif k == EventKind.RAID_START:
                _play_sfx("raid_horn")
            elif k == EventKind.FISHING_CAST:
                _play_sfx("ui_click")
            elif k == EventKind.VEHICLE_TOGGLE:
                _play_sfx("ui_click")
            elif k == EventKind.DOOR_TOGGLE:
                _play_sfx("ui_click")
            elif k == EventKind.FISHING_BITE:
                _play_sfx("fishing_bite")
            elif k == EventKind.FISHING_CATCH:
                _play_sfx("pickup")
            elif k == EventKind.CROP_HARVEST:
                _play_sfx("harvest")
            elif k == EventKind.TRAP_TRIGGER:
                tx, ty, tz = pl.get("x"), pl.get("y"), pl.get("z")
                tpos = (tx, ty, tz) if (tx is not None or ty is not None or tz is not None) else None
                _play_sfx("hit", volume_scale=self._spatial_volume_scale(tpos, 0.70, 24.0))
            elif k == EventKind.BOSS_SPAWN:
                _play_sfx("boss_roar")
                self._trigger_shake(0.22, 0.32, self._extract_event_shake_dir(pl))
            elif k == EventKind.BOSS_AOE:
                aoe_pos = pl.get("pos")
                has_pos, dist = self._resolve_event_dist(aoe_pos)
                _play_sfx("boss_slam", volume_scale=self._spatial_volume_scale(aoe_pos, 0.85, 34.0))
                if (not has_pos) or (dist is not None and dist <= 18.0):
                    self._trigger_shake(0.18, 0.30, self._extract_event_shake_dir(pl))
            elif k == EventKind.BOSS_DEFEATED:
                sim = getattr(self, "sim", None)
                boss_progress_fn = getattr(sim, "boss_progress", None)
                progress = boss_progress_fn() if callable(boss_progress_fn) else []
                player = getattr(sim, "player", None)
                player_hp = _strict_finite_float(getattr(player, "hp", 0.0), 0.0)
                player_alive = (
                    not has_player_dead
                    and sim is not None
                    and getattr(sim, "mode", None) != GameMode.DEAD
                    and player_hp > 0.0
                )
                if progress and all(b.defeated for b in progress) and not getattr(self, "_victory_shown", False) and player_alive:
                    self._victory_shown = True
                    _play_sfx("victory")
                    edges = getattr(self, "_edges", None)
                    if isinstance(edges, dict):
                        edges.clear()
                    else:
                        self._edges = {}
                    self.mode = GameMode.PAUSED
                    sim.mode = GameMode.PAUSED
                    show_victory = getattr(hud, "show_victory_modal", None)
                    if callable(show_victory):
                        show_victory(sim)
                else:
                    _play_sfx("levelup")
            elif k == EventKind.TELEPORT:
                _play_sfx("waypoint")
            elif k == EventKind.CONSUME:
                _play_sfx("eat")
            elif k == EventKind.GRAVESTONE_RECOVERED:
                _play_sfx("pickup")
            elif k == EventKind.STARVATION_WARNING:
                _play_sfx("error", volume_scale=0.6)
                _show_toast(tr("toast.starvation_warning"))
            elif k == EventKind.DUSK_WARNING:
                _play_sfx("raid_horn", volume_scale=0.35)
                _show_toast(tr("toast.dusk_warning"))
            elif k == EventKind.CRAFT_DONE:
                _play_sfx("craft")
            elif k == EventKind.UPGRADE_DONE:
                _play_sfx("upgrade")
            elif k == EventKind.MILESTONE_COMPLETED:
                _play_sfx("milestone")
            elif k == EventKind.TROPHY_PLACED:
                placed_count = _safe_int(pl.get("placed_count", 0), 0)
                _play_sfx("milestone" if placed_count >= 3 else "upgrade")
            elif k == EventKind.STRUCTURE_DAMAGED:
                _play_sfx("hit", volume_scale=self._spatial_volume_scale(pl.get("pos"), 0.65, 26.0))
            elif k == EventKind.VEHICLE_RECLAIMED:
                _play_sfx("pickup")
                vtype = pl.get("vehicle_type")
                vname = tr(ITEMS[vtype].name_key) if isinstance(vtype, str) and vtype in ITEMS else tr("label.vehicle_generic")
                _show_toast(tr("toast.vehicle_reclaimed", name=vname))


def _ensure_stdio_streams() -> None:
    """PyInstaller 창 모드(console=False)에서 None인 표준 스트림을 devnull로 대체한다."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


_LOG_MAX_BYTES = 2_000_000
_LOG_BACKUP_COUNT = 3


def _is_usable_stderr(stream: object) -> bool:
    return stream is not None and getattr(stream, "name", "") != os.devnull


def _configure_logging(project_root: Path, *, enable_stream: bool | None = None) -> Path | None:
    """심볼릭 링크·경계 검사가 적용된 회전 로그 파일과(가능한 경우) 콘솔 핸들러를 구성한다."""
    stderr_ok = _is_usable_stderr(sys.stderr)
    use_stream = stderr_ok if enable_stream is None else (enable_stream and stderr_ok)
    handlers: list[logging.Handler] = []
    if use_stream:
        handlers.append(logging.StreamHandler(sys.stderr))
    log_path: Path | None = None
    try:
        root_resolved = project_root.resolve()
        log_dir = project_root / "logs"
        if not log_dir.is_symlink():
            log_dir.mkdir(parents=True, exist_ok=True)
            log_dir_resolved = log_dir.resolve()
            if log_dir_resolved.is_relative_to(root_resolved):
                candidate = log_dir / "voxel_frontier.log"
                if (
                    not candidate.is_symlink()
                    and candidate.resolve().parent == log_dir_resolved
                    and candidate.resolve().is_relative_to(root_resolved)
                ):
                    handlers.append(
                        RotatingFileHandler(
                            candidate,
                            maxBytes=_LOG_MAX_BYTES,
                            backupCount=_LOG_BACKUP_COUNT,
                            encoding="utf-8",
                        )
                    )
                    log_path = candidate
    except OSError:
        log_path = None
    if not handlers:
        handlers.append(logging.NullHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    return log_path


def _run_self_check(project_root: Path) -> int:
    """창 생성 없이 번들 import·i18n·에셋 생성·시뮬레이션 1틱을 결정론적으로 검증한다."""
    had_saves = (project_root / "saves").exists()

    import panda3d  # noqa: F401
    import PIL  # noqa: F401
    import pyperclip  # noqa: F401
    import screeninfo  # noqa: F401
    import ursina  # noqa: F401
    import voxel_frontier  # noqa: F401

    i18n_table = load_i18n("ko")
    if not isinstance(i18n_table, dict) or "game.title" not in i18n_table:
        raise RuntimeError("ko.json 필수 키(game.title) 로드 실패")

    cache_dir = project_root / ".cache"
    atlas_path = ensure_voxel_atlas(cache_dir / "voxel_atlas.png")
    if not atlas_path.is_file() or atlas_path.stat().st_size <= 0:
        raise RuntimeError(f"아틀라스 생성 실패: {atlas_path}")

    wav_paths = ensure_audio_assets(cache_dir / "audio")
    if not wav_paths or any(not p.is_file() or p.stat().st_size <= 0 for p in wav_paths.values()):
        raise RuntimeError("절차적 오디오 에셋 생성 실패")

    now_iso = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    meta = WorldMeta(CURRENT_SCHEMA_VERSION, "selfcheck", "SelfCheck", 12345, now_iso, now_iso)
    sim = SimulationEngine(meta)
    sim.step(0.016, InputState())

    from voxel_frontier.render.model_loader import validate_model_registry

    model_count, model_errors = validate_model_registry()
    if model_errors:
        logger.error("모델 레지스트리 검증 실패: %s", "; ".join(model_errors))
        return 1

    if not had_saves and (project_root / "saves").exists():
        raise RuntimeError("self-check 중 예기치 않은 saves/ 디렉터리 생성됨")

    logger.info(
        "self-check OK: i18n=%d wavs=%d atlas=%d bytes models=%d frozen=%s",
        len(i18n_table),
        len(wav_paths),
        atlas_path.stat().st_size,
        model_count,
        bool(getattr(sys, "frozen", False)),
    )
    return 0


def _show_fatal_error_dialog(exc: BaseException, log_path: Path | None) -> None:
    """PyInstaller 창 모드(console=False)에서 치명적 오류 시 Win32 대화상자로 안내한다."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        log_hint = str(log_path) if log_path is not None else "logs/voxel_frontier.log"
        message = (
            "복셀 프론티어 실행 중 오류가 발생했습니다.\n\n"
            f"원인: {type(exc).__name__}\n"
            f"로그 파일: {log_hint}"
        )
        ctypes.windll.user32.MessageBoxW(0, message, tr("game.title"), 0x10)
    except Exception:  # noqa: BLE001
        logger.debug("치명적 오류 대화상자 표시 실패", exc_info=True)


def main(argv: list[str] | None = None) -> int:
    has_stderr = _is_usable_stderr(sys.stderr)
    if getattr(sys, "frozen", False):
        _ensure_stdio_streams()
    project_root = resolve_runtime_root()
    log_path = _configure_logging(project_root, enable_stream=has_stderr)
    parser = argparse.ArgumentParser(description="Voxel Frontier 2.5D Voxel Action RPG")
    parser.add_argument("--smoke-frames", type=int, default=0, help="지정 프레임 수 실행 후 종료")
    parser.add_argument("--auto-start", action="store_true", help="타이틀을 건너뛰고 즉시 월드 생성 진입")
    parser.add_argument("--screenshot", type=str, default="", help="스모크 종료 직전 스크린샷 저장 경로")
    parser.add_argument("--demo-phase23", action="store_true", help="Phase 2~3 요소 시각 검증용 쇼케이스 배치")
    parser.add_argument("--no-save", action="store_true", help="세이브 파일을 디스크에 생성/저장하지 않음")
    parser.add_argument("--self-check", action="store_true", help="창 생성 없이 번들 import·i18n·에셋·시뮬레이션 1틱 자가진단")
    args = parser.parse_args(argv)

    if args.self_check:
        try:
            rc = _run_self_check(project_root)
            for handler in logging.getLogger().handlers:
                try:
                    handler.flush()
                except OSError:
                    pass
            return rc
        except Exception:
            logger.exception("self-check 실행 중 오류가 발생했습니다.")
            for handler in logging.getLogger().handlers:
                try:
                    handler.flush()
                except OSError:
                    pass
            return 1

    smoke_frames = max(0, args.smoke_frames)
    no_save = bool(args.no_save or smoke_frames > 0)

    try:
        shot = Path(args.screenshot) if args.screenshot else None
        app = VoxelFrontierApp(
            project_root=project_root,
            smoke_frames=smoke_frames,
            auto_start=args.auto_start,
            screenshot_path=shot,
            demo_phase23=args.demo_phase23,
            no_save=no_save,
        )
        app.run()
        return 1 if getattr(app, "_smoke_failed", False) else 0
    except Exception as exc:
        logger.exception("복셀 프론티어 실행 중 치명적 오류가 발생했습니다.")
        if getattr(sys, "frozen", False) and sys.platform == "win32" and smoke_frames <= 0:
            _show_fatal_error_dialog(exc, log_path)
            return 1
        raise
