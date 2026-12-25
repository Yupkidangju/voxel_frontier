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
import random
import re
import sys

from panda3d.core import Filename
from ursina import Entity, Ursina, Vec3 as UVec3, application, camera, held_keys, mouse, time as utime, window

from voxel_frontier.audio.synth import ensure_audio_assets
from voxel_frontier.core.config import resolve_runtime_root
from voxel_frontier.core.events import EventKind, GameEvent
from voxel_frontier.core.math_utils import compute_ortho_ray_origin, lerp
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

_SAVE_FAILURE_TOAST = "월드 저장에 실패했습니다. 로그 파일을 확인하세요."
_INVALID_SEED_TOAST = "유효하지 않은 시드입니다."
_STORAGE_FALLBACK_TOAST = "보관함에 아이템을 넣을 수 없습니다."
_ACTION_FALLBACK_TOAST = "작업을 완료할 수 없습니다."
_MAX_HIT_STOP = 0.25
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


def _station_tab_from_events(events) -> str | None:
    """상호작용 결과로 발생한 TOAST 이벤트에서 실제 열린 제작 시설 탭을 찾는다."""
    ready_to_tab = {
        tr("toast.station_ready", name=tr(sdef.name_key)): sdef.craft_category
        for sdef in STRUCTURES.values()
        if sdef.is_station and sdef.craft_category
    }
    for ev in events:
        if getattr(ev, "kind", None) != EventKind.TOAST:
            continue
        pl = ev.payload if isinstance(getattr(ev, "payload", None), dict) else {}
        text = pl.get("text")
        if isinstance(text, str) and text in ready_to_tab:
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
        camera.fov = 22.0
        camera.clip_near = -80.0
        camera.clip_far = 220.0
        self.cam_yaw_target = 45.0
        self.cam_yaw = 45.0
        self.cam_pitch = 38.0
        self.cam_dist = 42.0
        self._shake_timer = 0.0
        self._shake_amp = 0.0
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
        return self._edges.pop(key, False)

    def _flush_pending_events(self) -> None:
        if self.sim is None:
            return
        evs = self.sim.consume_pending_events()
        if evs:
            self.entity_renderer.handle_events(evs)
            self._dispatch_events(evs)

    def _dist_to_player(self, pos: object) -> float | None:
        if self.sim is None or pos is None:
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
            p = self.sim.player.pos
            px, py, pz = (_coord_float(v) for v in (p.x, p.y, p.z))
            if any(v is None for v in (tx, ty, tz, px, py, pz)):
                return None
            return math.hypot(tx - px, ty - py, tz - pz)
        except (TypeError, ValueError, OverflowError):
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
                self.hud.show_toast(f"보관함에 아이템 {moved_qty}개를 넣었습니다. (남은 칸 {remaining}개)")
            else:
                self.hud.show_toast(f"보관함에 아이템 {moved_qty}개를 넣었습니다.")
        else:
            self.audio.play("error")
            if res.data.get("chest_full"):
                self.hud.show_toast(tr("toast.chest_full"))
            elif res.reason == "백팩에 보관할 아이템이 없습니다.":
                self.hud.show_toast(tr("toast.backpack_empty"))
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
            reason = tr(res.reason) if (isinstance(res.reason, str) and res.reason.startswith("toast.")) else "탈것을 회수할 수 없습니다."
            self.hud.show_toast(reason)

    def use_skill(self, skill_id: str) -> None:
        if self.mode != GameMode.PLAYING or self.sim is None:
            return
        hotkey = _SKILL_HOTKEYS.get(skill_id)
        if hotkey is not None:
            self._edges[hotkey] = True

    def toggle_fullscreen(self) -> bool:
        new_state = not bool(window.fullscreen)
        window.fullscreen = new_state
        return new_state

    def toggle_fps(self) -> bool:
        new_state = not bool(window.fps_counter.enabled)
        window.fps_counter.enabled = new_state
        return new_state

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
        self._hit_stop = 0.0
        self._shake_timer = 0.0
        self._shake_amp = 0.0
        self.world_renderer.clear()
        self.entity_renderer.clear()
        self.sim = SimulationEngine(meta, snapshot)
        progress = self.sim.boss_progress()
        self._victory_shown = bool(progress) and all(b.defeated for b in progress)
        self.mode = GameMode.PLAYING
        self.sim.mode = GameMode.PLAYING
        self.world_renderer.sync(self.sim, initial_burst=True)
        self._update_camera(0.0, snap=True)
        self.hud.show_playing()
        self.audio.set_ambient(self.sim.active_ambient_track())

    def manual_save(self) -> None:
        if self.sim is None:
            return
        if self.no_save or self.save_store is None:
            self.hud.show_toast("임시 실행(--no-save) 모드에서는 저장하지 않습니다.")
            return
        try:
            res = self.save_store.save_world(self.sim.meta, self.sim.export_snapshot())
        except Exception:  # noqa: BLE001
            logger.exception("월드 저장 중 예외가 발생했습니다.")
            self.audio.play("error")
            self.hud.show_toast(_SAVE_FAILURE_TOAST)
            return
        if res.ok:
            self.hud.show_toast(tr("toast.saved"))
        else:
            logger.warning("월드 저장 실패: %s", res.reason)
            self.audio.play("error")
            self.hud.show_toast(_SAVE_FAILURE_TOAST)

    def return_to_title(self) -> None:
        save_ok = True
        if self.sim is not None and not self.no_save and self.save_store is not None:
            try:
                res = self.save_store.save_world(self.sim.meta, self.sim.export_snapshot())
                if not res.ok:
                    save_ok = False
                    logger.warning("타이틀 복귀 중 월드 저장 실패: %s", res.reason)
            except Exception:  # noqa: BLE001
                save_ok = False
                logger.exception("타이틀 복귀 중 월드 저장 예외가 발생했습니다.")
        self.audio.stop_ambient()
        self._edges.clear()
        self._hit_stop = 0.0
        self._shake_timer = 0.0
        self._shake_amp = 0.0
        self._victory_shown = False
        self.world_renderer.clear()
        self.entity_renderer.clear()
        self.sim = None
        self.mode = GameMode.TITLE
        self.hud.clear_transient_state()
        self.hud.show_title()
        if not save_ok:
            self.audio.play("error")
            self.hud.show_toast(_SAVE_FAILURE_TOAST)

    def resume_playing(self, play_sfx: bool = True) -> None:
        if self.sim is None:
            return
        if play_sfx:
            self.audio.play("ui_click")
        self._edges.clear()
        self.mode = GameMode.PLAYING
        self.sim.mode = GameMode.PLAYING
        self.hud.show_playing()

    def respawn_player(self) -> None:
        if self.sim is None:
            return
        res = self.sim.respawn_player()
        if not res.ok:
            self.audio.play("error")
            reason = tr(res.reason) if (isinstance(res.reason, str) and res.reason.startswith("toast.")) else "부활할 수 없습니다."
            self.hud.show_toast(reason)
            return
        self.world_renderer.sync(self.sim, initial_burst=True)
        self._update_camera(0.0, snap=True)
        self._edges.clear()
        self._hit_stop = 0.0
        self._shake_timer = 0.0
        self._shake_amp = 0.0
        self.mode = GameMode.PLAYING
        self.audio.set_ambient(self.sim.active_ambient_track())
        self.hud.show_playing()

    def craft_recipe(self, recipe_id: str) -> None:
        if self.sim is None:
            return
        res = self.sim.craft_item(recipe_id)
        if res.ok:
            self._flush_pending_events()
            self.hud.show_toast(tr("toast.crafted", name=tr(ITEMS[res.data["item_id"]].name_key), qty=res.data["qty"]))
            self.hud.show_inventory(self.sim)
        else:
            self.audio.play("error")
            reason = tr(res.reason) if isinstance(res.reason, str) and res.reason.startswith("toast.") else _ACTION_FALLBACK_TOAST
            self.hud.show_toast(reason)

    def upgrade_gear(self, slot_key: str) -> None:
        if self.sim is None:
            return
        res = self.sim.upgrade_gear(slot_key)
        if res.ok:
            self._flush_pending_events()
            slot_label = tr(f"label.eq_{slot_key}") if slot_key in ("weapon", "tool", "armor") else slot_key
            self.hud.show_toast(tr("toast.upgrade_done", slot=slot_label, lv=res.data["level"]))
            self.hud.show_inventory(self.sim)
        else:
            self.audio.play("error")
            reason = tr(res.reason) if isinstance(res.reason, str) and res.reason.startswith("toast.") else _ACTION_FALLBACK_TOAST
            self.hud.show_toast(reason)

    def select_hotbar(self, index: int) -> None:
        if self.sim is not None:
            self.sim.select_hotbar(index)

    def handle_unequip(self, slot_key: str) -> None:
        if self.sim is None or getattr(self, "mode", GameMode.INVENTORY) != GameMode.INVENTORY:
            return
        if self.sim.inventory.equipment.get(slot_key) is None:
            return
        if self.sim.inventory.unequip(slot_key):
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
            reason = tr(res.reason) if (isinstance(res.reason, str) and res.reason.startswith("toast.")) else "웨이포인트로 이동할 수 없습니다."
            self.hud.show_toast(reason)
            return
        self.world_renderer.sync(self.sim, initial_burst=True)
        self._update_camera(0.0, snap=True)
        self.audio.set_ambient(self.sim.active_ambient_track())
        self.entity_renderer.handle_events(evs)
        self._dispatch_events(evs)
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
        if self.mode == GameMode.TITLE:
            return

        if self.mode == GameMode.WORLD_SELECT:
            if key == "escape":
                self.audio.play("ui_click")
                self.hud.clear_transient_state()
                self.mode = GameMode.TITLE
                self.hud.show_title()
            elif key == "enter":
                submit_btn = None
                screen_root = getattr(self.hud, "screen_root", None)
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
            if self.mode in (GameMode.INVENTORY, GameMode.STORAGE, GameMode.WAYPOINT):
                self.resume_playing()
            elif self.mode == GameMode.PAUSED:
                if getattr(self.hud, "_keybinds_open", False):
                    self.audio.play("ui_click")
                    self.hud.show_paused()
                else:
                    self.resume_playing()
            elif self.mode == GameMode.PLAYING and self.sim is not None:
                if getattr(self.hud, "_milestones_open", False):
                    self.hud.toggle_milestones(self.sim)
                elif getattr(self.hud, "_victory_open", False):
                    self.resume_playing()
                else:
                    self._edges.clear()
                    self.mode = GameMode.PAUSED
                    self.sim.mode = GameMode.PAUSED
                    self.hud.show_paused()
            return

        if self.mode == GameMode.PLAYING and (
            getattr(self.hud, "_milestones_open", False)
            or getattr(self.hud, "_victory_open", False)
        ):
            if key == "j" and getattr(self.hud, "_milestones_open", False) and self.sim is not None:
                self._edges.clear()
                self.hud.toggle_milestones(self.sim)
            return

        if key == "i" and self.sim is not None:
            if self.mode == GameMode.PLAYING:
                self._edges.clear()
                self.mode = GameMode.INVENTORY
                self.sim.mode = GameMode.INVENTORY
                self.hud.show_inventory(self.sim)
            elif self.mode == GameMode.INVENTORY:
                self.resume_playing()
            return

        if self.mode != GameMode.PLAYING or self.sim is None:
            return

        if key == "f5":
            self.manual_save()
        elif key == "m":
            self.hud.toggle_minimap_size()
        elif key == "j":
            self._edges.clear()
            self.hud.toggle_milestones(self.sim)
        elif key == "q":
            self.cam_yaw_target -= 90.0
        elif key == "e":
            self.cam_yaw_target += 90.0
        elif key == "scroll up":
            camera.fov = max(12.0, camera.fov - 2.0)
        elif key == "scroll down":
            camera.fov = min(38.0, camera.fov + 2.0)
        elif key in "123456789" and len(key) == 1:
            self.sim.select_hotbar(int(key) - 1)
        elif key in ("space", "shift", "left shift", "f", "r", "v", "c", "tab", "b", "t", "left mouse down", "right mouse down"):
            self._edges[key] = True

    def _compute_mouse_aim_and_target(self) -> tuple[float, float, tuple[int, int, int] | None, tuple[int, int, int] | None]:
        assert self.sim is not None
        p = self.sim.player.pos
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
            extra_targets = set(self.sim.structures.keys()) | set(self.sim.crops.keys())
            active = self.sim.active_item_stack()
            idef = ITEMS.get(active.item_id) if active else None
            include_water = bool(idef and (idef.place_vehicle == "rowboat" or idef.kind == "tool_fishing"))
            hit = raycast_voxel(
                ray_orig,
                ray_dir,
                max_dist=140.0,
                world=self.sim.world,
                include_non_solid=True,
                extra_targets=extra_targets,
                include_water=include_water,
            )
            if hit is not None:
                ax = (hit.block_pos[0] + 0.5) - p.x
                az = (hit.block_pos[2] + 0.5) - p.z
                return ax, az, hit.block_pos, hit.place_pos
        except Exception:  # noqa: BLE001
            pass
        return self.sim.player.facing_x, self.sim.player.facing_z, None, None

    def _update_camera(self, dt: float, snap: bool = False) -> None:
        if self.sim is None:
            return
        p = self.sim.player.pos
        if snap:
            self.cam_yaw = self.cam_yaw_target
        else:
            self.cam_yaw = lerp(self.cam_yaw, self.cam_yaw_target, min(1.0, dt * 10.5))

        yaw_rad = self.cam_yaw * 3.14159265 / 180.0
        pitch_rad = self.cam_pitch * 3.14159265 / 180.0
        horiz = math.cos(pitch_rad) * self.cam_dist
        vert = math.sin(pitch_rad) * self.cam_dist

        sx = sy = 0.0
        if self._shake_timer > 0.0:
            self._shake_timer = max(0.0, self._shake_timer - dt)
            sx = random.uniform(-self._shake_amp, self._shake_amp)
            sy = random.uniform(-self._shake_amp, self._shake_amp)

        target = UVec3(p.x, p.y + 1.1, p.z)
        camera.position = UVec3(
            target.x - math.sin(yaw_rad) * horiz + sx,
            target.y + vert + sy,
            target.z - math.cos(yaw_rad) * horiz,
        )
        camera.look_at(target)

    def _finish_smoke_run(self) -> None:
        """스모크 검증 종료 시 스크린샷 캡처 및 실패 플래그 설정 후 종료한다."""
        if self.screenshot_path is not None:
            try:
                self.screenshot_path.parent.mkdir(parents=True, exist_ok=True)
                p3d_shot = Filename.fromOsSpecific(str(self.screenshot_path.resolve()))
                ok = bool(self.app.win.saveScreenshot(p3d_shot))
                if ok:
                    logger.info("스크린샷 저장 완료: %s", self.screenshot_path)
                else:
                    logger.error("스크린샷 저장 실패(saveScreenshot=False): %s", self.screenshot_path)
                    self._smoke_failed = True
            except Exception as exc:  # noqa: BLE001
                logger.error("스크린샷 저장 실패: %s", exc)
                self._smoke_failed = True
        application.quit()

    def _update(self) -> None:
        self._frame_count += 1
        try:
            dt = float(utime.dt)
        except (AttributeError, TypeError, ValueError, OverflowError):
            dt = 0.016
        if not math.isfinite(dt) or dt < 0.0:
            dt = 0.016

        if self.sim is not None and self.mode == GameMode.PLAYING:
            if not math.isfinite(self._hit_stop) or self._hit_stop < 0.0:
                self._hit_stop = 0.0
            if self._hit_stop > 0.0:
                self._hit_stop = max(0.0, self._hit_stop - dt)
                self._update_camera(dt)
                if self.smoke_frames > 0 and self._frame_count >= self.smoke_frames:
                    self._finish_smoke_run()
                return

            modal_open = bool(
                getattr(self.hud, "_milestones_open", False)
                or getattr(self.hud, "_victory_open", False)
            )
            if modal_open:
                self._edges.clear()
                ax, az, target_block, place_block = 0.0, 0.0, None, None
                inp = InputState(camera_yaw_deg=self.cam_yaw_target)
            else:
                ax, az, target_block, place_block = self._compute_mouse_aim_and_target()
                inp = InputState(
                    move_forward=float(held_keys.get("w", 0)) - float(held_keys.get("s", 0)),
                    move_right=float(held_keys.get("d", 0)) - float(held_keys.get("a", 0)),
                    camera_yaw_deg=self.cam_yaw_target,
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
                prompt = self.sim.nearest_interactable()
                if prompt is not None and prompt.target_kind == "station":
                    pending_station_tab = prompt.station_tab or None

            events = self.sim.step(dt, inp)
            self.entity_renderer.handle_events(events)
            self._dispatch_events(events)

            if self.sim.mode == GameMode.STORAGE:
                self.mode = GameMode.STORAGE
                self._edges.clear()
                self.hud.show_storage(self.sim)
            elif self.sim.mode == GameMode.INVENTORY:
                self.mode = GameMode.INVENTORY
                self._edges.clear()
                matched_tab = _station_tab_from_events(events)
                station_tab = matched_tab if matched_tab is not None else pending_station_tab
                if station_tab:
                    self.hud.open_inventory(initial_category=station_tab, sim=self.sim)
                else:
                    self.hud.show_inventory(self.sim)
            elif self.sim.mode == GameMode.WAYPOINT:
                self.mode = GameMode.WAYPOINT
                self._edges.clear()
                self.hud.show_waypoint(self.sim)
            elif self.sim.mode == GameMode.DEAD:
                self.mode = GameMode.DEAD
                self._edges.clear()
                self.hud.show_dead(self.sim)

            if self.mode == GameMode.PLAYING:
                self.audio.set_ambient(self.sim.active_ambient_track())

            self.world_renderer.sync(self.sim)
            self.entity_renderer.sync(self.sim, dt, target_block, place_block)
            self._update_camera(dt)

            if not self.no_save and self.sim.should_autosave():
                self.manual_save()

        if self.sim is not None:
            self.hud.update_hud(self.sim, dt)

        # 스모크 검증/스크린샷 캡처 옵션
        if self.smoke_frames > 0 and self._frame_count >= self.smoke_frames:
            self._finish_smoke_run()

    def _dispatch_events(self, events) -> None:
        event_list = list(events)
        has_player_dead = any(getattr(e, "kind", None) == EventKind.PLAYER_DEAD for e in event_list)
        for ev in event_list:
            k = getattr(ev, "kind", None)
            if k is None:
                continue
            pl = ev.payload if isinstance(getattr(ev, "payload", None), dict) else {}
            if k == EventKind.TOAST:
                text = pl.get("text")
                if isinstance(text, str) and text:
                    self.hud.show_toast(text)
            elif k == EventKind.HIT:
                hit_pos = pl.get("pos")
                has_pos, dist = self._resolve_event_dist(hit_pos)
                self.audio.play("hit", volume_scale=self._spatial_volume_scale(hit_pos, 1.0, 28.0))
                if (not has_pos) or (dist is not None and dist <= 12.0):
                    hit_stop_val = min(_MAX_HIT_STOP, max(0.0, _safe_finite_float(pl.get("hit_stop", 0.03), 0.0)))
                    if hit_stop_val > 0.0:
                        if not math.isfinite(self._hit_stop) or self._hit_stop < 0.0:
                            self._hit_stop = 0.0
                        self._hit_stop = max(self._hit_stop, hit_stop_val)
                    self._shake_timer = 0.09
                    self._shake_amp = 0.20 if pl.get("is_crit") else 0.12
            elif k == EventKind.ATTACK_SWING:
                self.audio.play("swing")
            elif k == EventKind.BLOCK_BROKEN:
                bx, by, bz = pl.get("x"), pl.get("y"), pl.get("z")
                bpos = (bx, by, bz) if (bx is not None or by is not None or bz is not None) else None
                self.audio.play("mine", volume_scale=self._spatial_volume_scale(bpos, 1.0, 28.0))
            elif k == EventKind.BLOCK_PLACED:
                self.audio.play("place")
            elif k == EventKind.DASH:
                self.audio.play("dash")
            elif k == EventKind.SKILL_CAST:
                self.audio.play("skill")
            elif k == EventKind.PICKUP:
                self.audio.play("pickup")
            elif k == EventKind.LEVEL_UP:
                self.audio.play("levelup")
            elif k == EventKind.PLAYER_HURT:
                self.audio.play("hurt")
                self.hud.flash_hurt()
                self._shake_timer = 0.12
                self._shake_amp = 0.24
            elif k == EventKind.PLAYER_DEAD:
                self.audio.play("dead")
                self._shake_timer = 0.25
                self._shake_amp = 0.30
            elif k == EventKind.TURRET_SHOT:
                self.audio.play("turret_shot", volume_scale=self._spatial_volume_scale(pl.get("origin"), 0.65, 26.0))
            elif k == EventKind.RAID_START:
                self.audio.play("raid_horn")
            elif k == EventKind.FISHING_CAST:
                self.audio.play("ui_click")
            elif k == EventKind.VEHICLE_TOGGLE:
                self.audio.play("ui_click")
            elif k == EventKind.DOOR_TOGGLE:
                self.audio.play("ui_click")
            elif k == EventKind.FISHING_BITE:
                self.audio.play("fishing_bite")
            elif k == EventKind.FISHING_CATCH:
                self.audio.play("pickup")
            elif k == EventKind.CROP_HARVEST:
                self.audio.play("harvest")
            elif k == EventKind.TRAP_TRIGGER:
                tx, ty, tz = pl.get("x"), pl.get("y"), pl.get("z")
                tpos = (tx, ty, tz) if (tx is not None or ty is not None or tz is not None) else None
                self.audio.play("hit", volume_scale=self._spatial_volume_scale(tpos, 0.70, 24.0))
            elif k == EventKind.BOSS_SPAWN:
                self.audio.play("boss_roar")
                self._shake_timer = 0.22
                self._shake_amp = 0.32
            elif k == EventKind.BOSS_AOE:
                aoe_pos = pl.get("pos")
                has_pos, dist = self._resolve_event_dist(aoe_pos)
                self.audio.play("raid_horn", volume_scale=self._spatial_volume_scale(aoe_pos, 0.85, 34.0))
                if (not has_pos) or (dist is not None and dist <= 18.0):
                    self._shake_timer = 0.18
                    self._shake_amp = 0.30
            elif k == EventKind.BOSS_DEFEATED:
                progress = self.sim.boss_progress() if self.sim is not None else []
                player_alive = (
                    not has_player_dead
                    and self.sim is not None
                    and self.sim.mode != GameMode.DEAD
                    and self.sim.player.hp > 0.0
                )
                if progress and all(b.defeated for b in progress) and not self._victory_shown and player_alive:
                    self._victory_shown = True
                    self.audio.play("victory")
                    self._edges.clear()
                    self.mode = GameMode.PAUSED
                    self.sim.mode = GameMode.PAUSED
                    self.hud.show_victory_modal(self.sim)
                else:
                    self.audio.play("levelup")
            elif k == EventKind.TELEPORT:
                self.audio.play("waypoint")
            elif k == EventKind.CONSUME:
                self.audio.play("eat")
            elif k == EventKind.GRAVESTONE_RECOVERED:
                self.audio.play("pickup")
            elif k == EventKind.STARVATION_WARNING:
                self.audio.play("error", volume_scale=0.6)
                self.hud.show_toast("허기가 바닥났습니다! 음식을 섭취하세요.")
            elif k == EventKind.DUSK_WARNING:
                self.audio.play("raid_horn", volume_scale=0.35)
                self.hud.show_toast("해가 저뭅니다. 곧 밤이 찾아옵니다!")
            elif k == EventKind.CRAFT_DONE:
                self.audio.play("craft")
            elif k == EventKind.UPGRADE_DONE:
                self.audio.play("upgrade")
            elif k == EventKind.MILESTONE_COMPLETED:
                self.audio.play("milestone")
            elif k == EventKind.TROPHY_PLACED:
                placed_count = _safe_int(pl.get("placed_count", 0), 0)
                self.audio.play("milestone" if placed_count >= 3 else "upgrade")
            elif k == EventKind.STRUCTURE_DAMAGED:
                self.audio.play("hit", volume_scale=self._spatial_volume_scale(pl.get("pos"), 0.65, 26.0))
            elif k == EventKind.VEHICLE_RECLAIMED:
                self.audio.play("pickup")
                vtype = pl.get("vehicle_type")
                vname = tr(ITEMS[vtype].name_key) if isinstance(vtype, str) and vtype in ITEMS else "탈것"
                self.hud.show_toast(f"{vname} 회수 완료")


def _ensure_stdio_streams() -> None:
    """PyInstaller 창 모드(console=False)에서 None인 표준 스트림을 devnull로 대체한다."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


_LOG_MAX_BYTES = 2_000_000
_LOG_BACKUP_COUNT = 3


def _configure_logging(project_root: Path, *, enable_stream: bool | None = None) -> Path | None:
    """심볼릭 링크·경계 검사가 적용된 회전 로그 파일과(가능한 경우) 콘솔 핸들러를 구성한다."""
    use_stream = (sys.stderr is not None) if enable_stream is None else (enable_stream and sys.stderr is not None)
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

    if (project_root / "saves").exists():
        raise RuntimeError("self-check 중 예기치 않은 saves/ 디렉터리 생성됨")

    logger.info(
        "self-check OK: i18n=%d wavs=%d atlas=%d bytes frozen=%s",
        len(i18n_table),
        len(wav_paths),
        atlas_path.stat().st_size,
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
    has_stderr = sys.stderr is not None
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
