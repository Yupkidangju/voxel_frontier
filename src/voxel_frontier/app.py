"""복셀 프론티어 Ursina 애플리케이션 엔트리포인트.

Spec: spec.md §7 런타임 및 실행 파이프라인
"""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
import sys
import time

from ursina import Entity, Ursina, Vec3 as UVec3, application, camera, held_keys, mouse, window

from voxel_frontier.audio.synth import ensure_audio_assets
from voxel_frontier.core.config import resolve_runtime_root
from voxel_frontier.core.math_utils import compute_ortho_ray_origin, lerp
from voxel_frontier.core.types import GameMode, InputState, Vec3, WorldMeta
from voxel_frontier.data.catalog import ITEMS, tr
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


class VoxelFrontierApp:
    def __init__(
        self,
        project_root: Path,
        smoke_frames: int = 0,
        auto_start: bool = False,
        screenshot_path: Path | None = None,
        demo_phase23: bool = False,
    ) -> None:
        self.project_root = project_root
        self.saves_dir = project_root / "saves"
        self.cache_dir = project_root / ".cache"
        self.smoke_frames = smoke_frames
        self.screenshot_path = screenshot_path
        self.demo_phase23 = demo_phase23
        self._frame_count = 0

        self.save_store = SaveStore(self.saves_dir)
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
        window.fps_counter.enabled = True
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

    def open_world_select(self) -> None:
        self.audio.play("ui_click")
        self.mode = GameMode.WORLD_SELECT
        self.hud.show_world_select(self.save_store.list_slots())

    def create_and_start_world(self, world_name: str, seed: int | None) -> None:
        self.audio.play("ui_click")
        meta = self.save_store.create_world(world_name, seed=seed)
        self._enter_world(meta, None)

    def load_and_start_world(self, slot_id: str) -> None:
        self.audio.play("ui_click")
        loaded = self.save_store.load_world(slot_id)
        if loaded is None:
            self.hud.show_toast(tr("toast.load_failed"))
            return
        self._enter_world(loaded[0], loaded[1])

    def delete_world_slot(self, slot_id: str) -> None:
        self.save_store.delete_world(slot_id)
        self.hud.show_world_select(self.save_store.list_slots())

    def _enter_world(self, meta: WorldMeta, snapshot) -> None:
        self.world_renderer.clear()
        self.entity_renderer.clear()
        self.sim = SimulationEngine(meta, snapshot)
        self.mode = GameMode.PLAYING
        self.sim.mode = GameMode.PLAYING
        self.world_renderer.sync(self.sim, initial_burst=True)
        self._update_camera(0.0, snap=True)
        self.hud.show_playing()
        self.audio.start_ambient()

    def manual_save(self) -> None:
        if self.sim is None:
            return
        res = self.save_store.save_world(self.sim.meta, self.sim.export_snapshot())
        if res.ok:
            self.hud.show_toast(tr("toast.saved"))
        else:
            self.hud.show_toast(res.reason)

    def return_to_title(self) -> None:
        if self.sim is not None:
            self.save_store.save_world(self.sim.meta, self.sim.export_snapshot())
        self.world_renderer.clear()
        self.entity_renderer.clear()
        self.sim = None
        self.mode = GameMode.TITLE
        self.hud.show_title()

    def resume_playing(self) -> None:
        if self.sim is None:
            return
        self.audio.play("ui_click")
        self.mode = GameMode.PLAYING
        self.sim.mode = GameMode.PLAYING
        self.hud.show_playing()

    def respawn_player(self) -> None:
        if self.sim is None:
            return
        self.sim.respawn_player()
        self.mode = GameMode.PLAYING
        self.hud.show_playing()

    def craft_recipe(self, recipe_id: str) -> None:
        if self.sim is None:
            return
        res = self.sim.craft_item(recipe_id)
        if res.ok:
            self.audio.play("ui_click")
            from voxel_frontier.data.catalog import ITEMS
            self.hud.show_toast(tr("toast.crafted", name=tr(ITEMS[res.data["item_id"]].name_key), qty=res.data["qty"]))
            self.hud.show_inventory(self.sim)
        else:
            self.hud.show_toast(tr(res.reason))

    def upgrade_gear(self, slot_key: str) -> None:
        if self.sim is None:
            return
        res = self.sim.upgrade_gear(slot_key)
        if res.ok:
            self.audio.play("levelup")
            slot_label = tr(f"label.eq_{slot_key}") if slot_key in ("weapon", "tool", "armor") else slot_key
            self.hud.show_toast(tr("toast.upgrade_done", slot=slot_label, lv=res.data["level"]))
            self.hud.show_inventory(self.sim)
        else:
            self.hud.show_toast(tr(res.reason))

    def select_hotbar(self, index: int) -> None:
        if self.sim is not None:
            self.sim.select_hotbar(index)

    def handle_unequip(self, slot_key: str) -> None:
        if self.sim is None:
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
        if self.mode == GameMode.STORAGE:
            self.sim.transfer_item_to_active_chest(container, index)
            self.hud.show_storage(self.sim)
        elif self.mode == GameMode.INVENTORY:
            self.sim.inventory.swap_or_equip(container, index)
            self.hud.show_inventory(self.sim)

    def handle_chest_click(self, chest_idx: int) -> None:
        if self.sim is None:
            return
        self.sim.transfer_item_from_active_chest(chest_idx)
        self.hud.show_storage(self.sim)

    def teleport_waypoint(self, struct_id: str) -> None:
        if self.sim is None:
            return
        res, evs = self.sim.teleport_to_waypoint(struct_id)
        if res.ok:
            self.entity_renderer.handle_events(evs)
            self._dispatch_events(evs)
            self.resume_playing()

    def _populate_demo_showcase(self) -> None:
        """오프스크린 시각 검증용 Phase 2~3 요소(작물·시설·함정·철로/수레·석상·보스) 배치."""
        from voxel_frontier.core.types import StructureInstance
        from voxel_frontier.game.entities import CropState, VehicleEntity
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
        evs = []
        boss = self.sim.summon_boss("forest_guardian", evs)
        if boss is not None:
            boss.pos = Vec3(px + 5.5, float(self.sim.world.get_surface_y(px + 5, pz - 5)), pz - 5.5)
        self.world_renderer.sync(self.sim, initial_burst=True)

    def _on_input(self, key: str) -> None:
        if self.mode == GameMode.TITLE or self.mode == GameMode.WORLD_SELECT:
            return

        if key == "escape":
            if self.mode in (GameMode.INVENTORY, GameMode.STORAGE, GameMode.WAYPOINT):
                self.resume_playing()
            elif self.mode == GameMode.PAUSED:
                self.resume_playing()
            elif self.mode == GameMode.PLAYING and self.sim is not None:
                self.mode = GameMode.PAUSED
                self.sim.mode = GameMode.PAUSED
                self.hud.show_paused()
            return

        if key == "i" and self.sim is not None:
            if self.mode == GameMode.PLAYING:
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
        mx, my = float(mouse.x), float(mouse.y)
        try:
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
        import math
        horiz = math.cos(pitch_rad) * self.cam_dist
        vert = math.sin(pitch_rad) * self.cam_dist

        sx = sy = 0.0
        if self._shake_timer > 0.0:
            self._shake_timer = max(0.0, self._shake_timer - dt)
            import random
            sx = random.uniform(-self._shake_amp, self._shake_amp)
            sy = random.uniform(-self._shake_amp, self._shake_amp)

        target = UVec3(p.x, p.y + 1.1, p.z)
        camera.position = UVec3(
            target.x - math.sin(yaw_rad) * horiz + sx,
            target.y + vert + sy,
            target.z - math.cos(yaw_rad) * horiz,
        )
        camera.look_at(target)

    def _update(self) -> None:
        self._frame_count += 1
        dt = float(time.dt if hasattr(time, "dt") else 0.016)
        try:
            from ursina import time as utime
            dt = float(utime.dt)
        except Exception:  # noqa: BLE001
            dt = 0.016

        if self.sim is not None and self.mode == GameMode.PLAYING:
            if self._hit_stop > 0.0:
                self._hit_stop = max(0.0, self._hit_stop - dt)
                self._update_camera(dt)
                return

            ax, az, target_block, place_block = self._compute_mouse_aim_and_target()
            inp = InputState(
                move_forward=float(held_keys["w"]) - float(held_keys["s"]),
                move_right=float(held_keys["d"]) - float(held_keys["a"]),
                camera_yaw_deg=self.cam_yaw_target,
                jump_pressed=self._edge("space"),
                jump_held=bool(held_keys["space"]),
                dash_pressed=self._edge("shift") or self._edge("left shift"),
                primary_pressed=self._edge("left mouse down"),
                primary_held=bool(held_keys["left mouse"]),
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

            events = self.sim.step(dt, inp)
            self.entity_renderer.handle_events(events)
            self._dispatch_events(events)

            if self.sim.mode == GameMode.STORAGE:
                self.mode = GameMode.STORAGE
                self.hud.show_storage(self.sim)
            elif self.sim.mode == GameMode.INVENTORY:
                self.mode = GameMode.INVENTORY
                self.hud.show_inventory(self.sim)
            elif self.sim.mode == GameMode.WAYPOINT:
                self.mode = GameMode.WAYPOINT
                self.hud.show_waypoint(self.sim)
            elif self.sim.mode == GameMode.DEAD:
                self.mode = GameMode.DEAD
                self.hud.show_dead(self.sim)

            self.world_renderer.sync(self.sim)
            self.entity_renderer.sync(self.sim, dt, target_block, place_block)
            self._update_camera(dt)

            if self.sim.should_autosave():
                self.manual_save()

        if self.sim is not None:
            self.hud.update_hud(self.sim, dt)

        # 스모크 검증/스크린샷 캡처 옵션
        if self.smoke_frames > 0 and self._frame_count >= self.smoke_frames:
            if self.screenshot_path is not None:
                try:
                    self.app.win.saveScreenshot(str(self.screenshot_path))
                    logger.info("스크린샷 저장 완료: %s", self.screenshot_path)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("스크린샷 저장 실패: %s", exc)
            application.quit()

    def _dispatch_events(self, events) -> None:
        for ev in events:
            k = ev.kind
            if k == "toast":
                self.hud.show_toast(ev.payload["text"])
            elif k == "hit":
                self.audio.play("hit")
                self._hit_stop = max(self._hit_stop, float(ev.payload.get("hit_stop", 0.03)))
                self._shake_timer = 0.09
                self._shake_amp = 0.20 if ev.payload.get("is_crit") else 0.12
            elif k == "attack_swing":
                self.audio.play("swing")
            elif k == "block_broken":
                self.audio.play("mine")
            elif k == "block_placed":
                self.audio.play("place")
            elif k == "dash":
                self.audio.play("dash")
            elif k == "skill_cast":
                self.audio.play("skill")
            elif k == "pickup":
                self.audio.play("pickup")
            elif k == "level_up":
                self.audio.play("levelup")
            elif k == "player_hurt":
                self.audio.play("hurt")
                self.hud.flash_hurt()
                self._shake_timer = 0.12
                self._shake_amp = 0.24
            elif k == "turret_shot":
                self.audio.play("turret_shot", volume_scale=0.65)
            elif k == "raid_start":
                self.audio.play("raid_horn")
            elif k in ("fishing_cast", "vehicle_toggle", "door_toggle"):
                self.audio.play("ui_click")
            elif k in ("fishing_bite", "fishing_catch", "crop_harvest"):
                self.audio.play("pickup")
            elif k == "trap_trigger":
                self.audio.play("hit", volume_scale=0.7)
            elif k in ("boss_spawn", "boss_aoe"):
                self.audio.play("raid_horn")
                self._shake_timer = 0.18
                self._shake_amp = 0.30
            elif k == "boss_defeated":
                self.audio.play("levelup")
            elif k == "teleport":
                self.audio.play("skill")


def _ensure_stdio_streams() -> None:
    """PyInstaller 창 모드(console=False)에서 None인 표준 스트림을 devnull로 대체한다."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


def _configure_logging(project_root: Path, *, enable_stream: bool | None = None) -> Path | None:
    """런타임 로그 파일과(가능한 경우) 콘솔 스트림 핸들러를 구성한다."""
    use_stream = (sys.stderr is not None) if enable_stream is None else (enable_stream and sys.stderr is not None)
    handlers: list[logging.Handler] = []
    if use_stream:
        handlers.append(logging.StreamHandler(sys.stderr))
    log_path: Path | None = None
    try:
        log_dir = project_root / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "voxel_frontier.log"
        handlers.append(logging.FileHandler(log_path, encoding="utf-8"))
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


def main(argv: list[str] | None = None) -> int:
    has_stderr = sys.stderr is not None
    if getattr(sys, "frozen", False):
        _ensure_stdio_streams()
    project_root = resolve_runtime_root()
    _configure_logging(project_root, enable_stream=has_stderr)
    parser = argparse.ArgumentParser(description="Voxel Frontier 2.5D Voxel Action RPG")
    parser.add_argument("--smoke-frames", type=int, default=0, help="지정 프레임 수 실행 후 종료")
    parser.add_argument("--auto-start", action="store_true", help="타이틀을 건너뛰고 즉시 월드 생성 진입")
    parser.add_argument("--screenshot", type=str, default="", help="스모크 종료 직전 스크린샷 저장 경로")
    parser.add_argument("--demo-phase23", action="store_true", help="Phase 2~3 요소 시각 검증용 쇼케이스 배치")
    args = parser.parse_args(argv)

    try:
        shot = Path(args.screenshot) if args.screenshot else None
        app = VoxelFrontierApp(
            project_root=project_root,
            smoke_frames=args.smoke_frames,
            auto_start=args.auto_start,
            screenshot_path=shot,
            demo_phase23=args.demo_phase23,
        )
        app.run()
        return 0
    except Exception:
        logger.exception("복셀 프론티어 실행 중 치명적 오류가 발생했습니다.")
        raise

