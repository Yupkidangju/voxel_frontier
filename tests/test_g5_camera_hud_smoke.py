"""Milestone G5 (F15) 카메라 동역학 · 방사형 비네트 HUD · 그래픽 품질 토글 · 통합 스모크 테스트.

검증 범위:
- 스프링 감쇠 카메라 추종, 속도/탈것 룩어헤드, snap=True 즉시 바이패스
- 부드러운 camera.fov 줌 보간([12, 38] 클램프), 대시 FOV 킥, 치명타 펀치, 보스전 줌아웃
- 착지 수직 딥(player.land_impact 직접 경로 + 'land' PhysicsCue 경로) 및 회복
- 방향성 트라우마 제곱 조화 쉐이크, 원거리 억제(HIT>12m, BOSS_AOE>18m), 부활/타이틀 초기화
- PhysicsCue 드레인·EntityRenderer 전달·기존 29 WAV 재사용(쿨다운·거리 감쇠)
- 그래픽 품질('high'|'medium') Pause 메뉴 ↔ App ↔ WorldRenderer/EntityRenderer 연동
- HUD 방사형 비네트 단일 텍스처 재사용(프레임당 0 할당), 우선순위(저체력>수중>보스>습격>평온), Z-순서, 사망 시 보존
- 적대적 입력(NaN/Inf/1e308/10**400/bool/str/bytes/None) 및 object.__new__ 부분 인스턴스 내성
- ko.json 키 정합성, AST/import 격리, audit 소스 분할 불변식, --self-check 격리 실행
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import importlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import types
from typing import Any

import pytest

from voxel_frontier.audio.synth import _build_specs
from voxel_frontier.core.events import EventKind, GameEvent
from voxel_frontier.core.types import GameMode, PhysicsCue, Vec3, WorldMeta
from voxel_frontier.data.catalog import ENEMIES, ITEMS, STRUCTURES, load_i18n, tr
from voxel_frontier.game.entities import MonsterEntity, VehicleEntity
from voxel_frontier.game.simulation import SimulationEngine


REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src" / "voxel_frontier"
G5_SOURCE_FILES = (
    SRC_ROOT / "app.py",
    SRC_ROOT / "render" / "hud.py",
    SRC_ROOT / "render" / "ui_theme.py",
)

_BANNED_BUILTINS = {"__import__", "exec", "eval", "compile"}
_BANNED_MODULES = {"pickle", "_pickle", "cPickle", "marshal", "shelve", "runpy", "numpy"}
_VERSION_TAG_RE = re.compile(r"\[v\d+\.\d+\.\d+\]")
_HANGUL_RE = re.compile(r"[가-힣]")


def _make_sim(seed: int = 4242) -> SimulationEngine:
    sim = SimulationEngine(
        WorldMeta(
            schema_version=3,
            slot_id="g5_test",
            world_name="G5 테스트",
            seed=seed,
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
    )
    sim.mode = GameMode.PLAYING
    return sim


class _StubVec3:
    def __init__(self, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> None:
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)

    def __iter__(self):
        yield self.x
        yield self.y
        yield self.z

    def __repr__(self) -> str:
        return f"StubVec3({self.x:.4f}, {self.y:.4f}, {self.z:.4f})"


class _StubColor:
    def __init__(self, r: float, g: float, b: float, a: float = 1.0) -> None:
        self.r = float(r)
        self.g = float(g)
        self.b = float(b)
        self.a = float(a)


class _StubColorNS:
    clear = _StubColor(0.0, 0.0, 0.0, 0.0)
    white = _StubColor(1.0, 1.0, 1.0, 1.0)

    @staticmethod
    def hex(h: str) -> _StubColor:
        s = h.strip().lstrip("#")
        if len(s) == 6:
            return _StubColor(int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0, 1.0)
        return _StubColor(1.0, 1.0, 1.0, 1.0)

    @staticmethod
    def rgba(r: float, g: float, b: float, a: float = 1.0) -> _StubColor:
        return _StubColor(r, g, b, a)

    @staticmethod
    def rgba32(r: int, g: int, b: int, a: int = 255) -> _StubColor:
        return _StubColor(r / 255.0, g / 255.0, b / 255.0, a / 255.0)


class _StubEntity:
    def __init__(self, **kwargs: Any) -> None:
        self.parent = kwargs.get("parent")
        self.children: list[_StubEntity] = []
        self.destroyed = False
        self.enabled = kwargs.get("enabled", True)
        self.visible = kwargs.get("visible", True)
        self.model = kwargs.get("model")
        self.texture = kwargs.get("texture")
        self.color = kwargs.get("color", _StubColor(1.0, 1.0, 1.0, 1.0))
        self.text = kwargs.get("text", "")
        self.text_color = kwargs.get("text_color", _StubColor(1.0, 1.0, 1.0, 1.0))
        self.on_click = kwargs.get("on_click")
        self.origin = kwargs.get("origin", (0.0, 0.0))
        self.background = None
        self.transparency_flag: bool | None = None
        self.depth_write_flag: bool | None = None
        pos = kwargs.get("position", (0.0, 0.0, 0.0))
        if isinstance(pos, _StubVec3):
            self.x, self.y, self.z = pos.x, pos.y, pos.z
        elif isinstance(pos, (tuple, list)):
            self.x = float(pos[0]) if len(pos) > 0 else 0.0
            self.y = float(pos[1]) if len(pos) > 1 else 0.0
            self.z = float(pos[2]) if len(pos) > 2 else 0.0
        else:
            self.x = self.y = self.z = 0.0
        sc = kwargs.get("scale", (1.0, 1.0, 1.0))
        if isinstance(sc, (int, float)):
            self.scale_x = self.scale_y = self.scale_z = float(sc)
        elif isinstance(sc, (tuple, list)):
            self.scale_x = float(sc[0]) if len(sc) > 0 else 1.0
            self.scale_y = float(sc[1]) if len(sc) > 1 else 1.0
            self.scale_z = float(sc[2]) if len(sc) > 2 else 1.0
        else:
            self.scale_x = self.scale_y = self.scale_z = 1.0
        self.scale = (self.scale_x, self.scale_y, self.scale_z)
        if self.parent is not None and hasattr(self.parent, "children"):
            self.parent.children.append(self)

    @property
    def position(self) -> _StubVec3:
        return _StubVec3(self.x, self.y, self.z)

    @position.setter
    def position(self, val: Any) -> None:
        if isinstance(val, _StubVec3):
            self.x, self.y, self.z = val.x, val.y, val.z
        elif isinstance(val, (tuple, list)):
            self.x = float(val[0]) if len(val) > 0 else 0.0
            self.y = float(val[1]) if len(val) > 1 else 0.0
            self.z = float(val[2]) if len(val) > 2 else 0.0

    def world_z(self) -> float:
        total = float(self.z)
        cur = self.parent
        while cur is not None and hasattr(cur, "z"):
            total += float(cur.z)
            cur = getattr(cur, "parent", None)
        return total

    def iter_descendants(self):
        for ch in list(self.children):
            yield ch
            yield from ch.iter_descendants()

    def create_background(self, **kwargs: Any) -> None:
        self.background = _StubEntity(parent=self, color=kwargs.get("color", _StubColor(0, 0, 0, 0.6)))

    def setTransparency(self, flag: bool) -> None:
        self.transparency_flag = bool(flag)

    def setDepthWrite(self, flag: bool) -> None:
        self.depth_write_flag = bool(flag)


class _StubCamera:
    def __init__(self) -> None:
        self.ui = _StubEntity()
        self.orthographic = True
        self.fov = 22.0
        self.clip_plane_near = -80.0
        self.clip_plane_far = 220.0
        self.position = _StubVec3(0.0, 20.0, -20.0)
        self.world_position = self.position
        self.rotation: tuple[float, float, float] = (35.2644, 45.0, 0.0)
        self.right = _StubVec3(1.0, 0.0, 0.0)
        self.up = _StubVec3(0.0, 1.0, 0.0)
        self.forward = _StubVec3(0.0, -0.6, 0.8)
        self.last_look_at: _StubVec3 | None = None

    def look_at(self, target: Any) -> None:
        if isinstance(target, _StubVec3):
            self.last_look_at = _StubVec3(target.x, target.y, target.z)
        elif isinstance(target, (tuple, list)) and len(target) >= 3:
            self.last_look_at = _StubVec3(target[0], target[1], target[2])


@contextmanager
def _g5_stubs():
    """ursina·panda3d 스텁을 격리 설치해 hud/app/ui_theme을 누수 없이 로드한다."""
    managed = [
        "ursina",
        "panda3d",
        "panda3d.core",
        "voxel_frontier.render.ui_theme",
        "voxel_frontier.render.hud",
        "voxel_frontier.render.audio_player",
        "voxel_frontier.render.world_renderer",
        "voxel_frontier.render.entity_renderer",
        "voxel_frontier.app",
    ]
    saved = {name: sys.modules.get(name) for name in managed}

    texture_calls: list[Any] = []

    class _StubTexture:
        def __init__(self, img: Any = None) -> None:
            self.img = img
            self.filtering: Any = None
            texture_calls.append(img)

        def apply(self) -> None:
            return None

    class _StubText(_StubEntity):
        default_font = ""
        default_resolution = 1080
        size = 0.025

    class _StubButton(_StubEntity):
        pass

    class _StubInputField(_StubEntity):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            self.text = str(kwargs.get("default_value", ""))

    def _destroy(ent: Any) -> None:
        if ent is None:
            return
        ent.destroyed = True
        parent = getattr(ent, "parent", None)
        if parent is not None and hasattr(parent, "children") and ent in parent.children:
            parent.children.remove(ent)

    cam = _StubCamera()
    win = types.SimpleNamespace(
        exit_button=types.SimpleNamespace(visible=True),
        fps_counter=types.SimpleNamespace(enabled=False),
        fullscreen=False,
        saveScreenshot=lambda _p: True,
    )
    app_ns = types.SimpleNamespace(quit=lambda: None, fonts_folder=None)
    utime = types.SimpleNamespace(dt=0.05)
    mouse_ns = types.SimpleNamespace(x=0.0, y=0.0)
    held_keys: dict[str, Any] = {}

    class _StubUrsina:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            self.loader = types.SimpleNamespace()
            self.win = win

        def run(self) -> None:
            return None

    ursina_mod = types.ModuleType("ursina")
    ursina_mod.Entity = _StubEntity
    ursina_mod.Button = _StubButton
    ursina_mod.Text = _StubText
    ursina_mod.InputField = _StubInputField
    ursina_mod.Texture = _StubTexture
    ursina_mod.Vec3 = _StubVec3
    ursina_mod.color = _StubColorNS
    ursina_mod.camera = cam
    ursina_mod.window = win
    ursina_mod.application = app_ns
    ursina_mod.time = utime
    ursina_mod.mouse = mouse_ns
    ursina_mod.held_keys = held_keys
    ursina_mod.destroy = _destroy
    ursina_mod.Ursina = _StubUrsina

    panda3d_mod = types.ModuleType("panda3d")
    panda3d_core = types.ModuleType("panda3d.core")

    class _StubFilename:
        @staticmethod
        def fromOsSpecific(p: str) -> str:
            return f"p3d:{p}"

    panda3d_core.Filename = _StubFilename
    panda3d_core.FontPool = types.SimpleNamespace(load_font=lambda _n: None)
    panda3d_core.getModelPath = lambda: types.SimpleNamespace(append_path=lambda _p: None)
    panda3d_mod.core = panda3d_core

    # 경량 렌더러/오디오 스텁 (app.py 통합 테스트용)
    audio_mod = types.ModuleType("voxel_frontier.render.audio_player")

    class _FakeAudioPlayer:
        def __init__(self, wav_paths: Any = None, loader: Any = None) -> None:
            self.played: list[tuple[str, float]] = []
            self.ambient: str | None = None
            self.muted = False

        def play(self, name: str, volume_scale: float = 1.0) -> None:
            self.played.append((name, float(volume_scale)))

        def set_ambient(self, name: str | None) -> None:
            self.ambient = name

        def stop_ambient(self) -> None:
            self.ambient = None

        def toggle_mute(self) -> bool:
            self.muted = not self.muted
            return self.muted

        def set_sfx_volume(self, _v: float) -> None:
            return None

        def set_bgm_volume(self, _v: float) -> None:
            return None

    audio_mod.AudioPlayer = _FakeAudioPlayer

    wr_mod = types.ModuleType("voxel_frontier.render.world_renderer")

    class _FakeWorldRenderer:
        def __init__(self, atlas_path: Any = None) -> None:
            self.atlas_path = atlas_path
            self.quality = "high"
            self.quality_calls: list[str] = []
            self.sync_calls: list[tuple[Any, bool]] = []
            self.clears = 0

        def set_quality(self, level: str) -> None:
            self.quality = level
            self.quality_calls.append(level)

        def sync(self, sim: Any, initial_burst: bool = False) -> None:
            self.sync_calls.append((sim, initial_burst))

        def clear(self) -> None:
            self.clears += 1

    wr_mod.VoxelWorldRenderer = _FakeWorldRenderer

    er_mod = types.ModuleType("voxel_frontier.render.entity_renderer")

    class _FakeEntityRenderer:
        def __init__(self) -> None:
            self.quality = "high"
            self.quality_calls: list[str] = []
            self.event_batches: list[list[Any]] = []
            self.cue_batches: list[tuple[list[Any], Any]] = []
            self.sync_calls: list[tuple[Any, float, Any, Any]] = []
            self.clears = 0

        def set_quality(self, level: str) -> None:
            self.quality = level
            self.quality_calls.append(level)

        def handle_events(self, events: Any) -> None:
            self.event_batches.append(list(events))

        def handle_physics_cues(self, cues: Any, world: Any = None) -> None:
            self.cue_batches.append((list(cues), world))

        def sync(self, sim: Any, dt: float, tb: Any, pb: Any) -> None:
            self.sync_calls.append((sim, dt, tb, pb))

        def clear(self) -> None:
            self.clears += 1

    er_mod.EntityRenderer = _FakeEntityRenderer

    try:
        for name in managed:
            sys.modules.pop(name, None)
        sys.modules["ursina"] = ursina_mod
        sys.modules["panda3d"] = panda3d_mod
        sys.modules["panda3d.core"] = panda3d_core
        sys.modules["voxel_frontier.render.audio_player"] = audio_mod
        sys.modules["voxel_frontier.render.world_renderer"] = wr_mod
        sys.modules["voxel_frontier.render.entity_renderer"] = er_mod

        ui_theme = importlib.import_module("voxel_frontier.render.ui_theme")
        hud_mod = importlib.import_module("voxel_frontier.render.hud")
        app_mod = importlib.import_module("voxel_frontier.app")
        yield types.SimpleNamespace(
            ui_theme=ui_theme,
            hud_mod=hud_mod,
            app_mod=app_mod,
            camera=cam,
            window=win,
            utime=utime,
            texture_calls=texture_calls,
            FakeAudioPlayer=_FakeAudioPlayer,
            FakeWorldRenderer=_FakeWorldRenderer,
            FakeEntityRenderer=_FakeEntityRenderer,
        )
    finally:
        for name in managed:
            sys.modules.pop(name, None)
        for name, mod in saved.items():
            if mod is not None:
                sys.modules[name] = mod


def _build_hud(env: Any, **overrides: Any):
    noop = lambda *args, **kwargs: None  # noqa: E731
    kwargs: dict[str, Any] = {
        "on_start_menu": noop,
        "on_quit": noop,
        "on_create_world": noop,
        "on_load_world": noop,
        "on_delete_world": noop,
        "on_resume": noop,
        "on_save_now": noop,
        "on_to_title": noop,
        "on_respawn": noop,
        "on_craft": noop,
        "on_select_hotbar": noop,
        "on_inv_click": noop,
        "on_chest_click": noop,
    }
    kwargs.update(overrides)
    return env.hud_mod.HudController(**kwargs)


def _make_wired_app(env: Any, sim: SimulationEngine | None = None):
    app = object.__new__(env.app_mod.VoxelFrontierApp)
    app.sim = sim if sim is not None else _make_sim()
    app.mode = GameMode.PLAYING
    app.no_save = True
    app.save_store = None
    app.smoke_frames = 0
    app._frame_count = 0
    app._smoke_failed = False
    app.screenshot_path = None
    app._edges = {}
    app._victory_shown = False
    app.cam_yaw_target = 45.0
    app.cam_yaw = 45.0
    app.cam_pitch = 38.0
    app.cam_dist = 42.0
    app.cam_fov_target = 22.0
    app._cam_focus_x = None
    app._cam_focus_y = None
    app._cam_focus_z = None
    app._cam_look_x = 0.0
    app._cam_look_z = 0.0
    app._cam_dip = 0.0
    app._cam_dip_impulse = 0.0
    app._fov_kick = 0.0
    app._shake_timer = 0.0
    app._shake_amp = 0.0
    app._shake_duration = 0.0
    app._shake_phase = 0.0
    app._shake_dir = (0.0, 0.0)
    app._cue_sfx_cd = {}
    app._graphics_quality = "high"
    app._hit_stop = 0.0
    app.audio = env.FakeAudioPlayer()
    app.world_renderer = env.FakeWorldRenderer()
    app.entity_renderer = env.FakeEntityRenderer()
    app.hud = _build_hud(env, on_graphics_quality=app.set_graphics_quality)
    app._update_camera(0.0, snap=True)
    return app


def _effective_alpha(ent: Any) -> float:
    return 0.0 if not getattr(ent, "enabled", False) else float(ent.color.a)


def _find_quality_btn(hud: Any):
    for ch in hud.modal_root.iter_descendants():
        if not getattr(ch, "destroyed", False) and callable(getattr(ch, "on_click", None)):
            txt = str(getattr(ch, "text", ""))
            if "그래픽" in txt:
                return ch
    return None


# ---------------------------------------------------------------------------
# 1. 카메라 스프링 추종 · 속도/탈것 룩어헤드 · snap=True 즉시 바이패스
# ---------------------------------------------------------------------------
def test_g5_camera_spring_follow_lookahead_and_snap() -> None:
    with _g5_stubs() as env:
        app = _make_wired_app(env)
        p = app.sim.player
        x0 = env.camera.position.x

        # 급격한 위치 이동 시 단일 틱에서 지수 감쇠 추종(즉시 점프 X)
        p.pos = Vec3(p.pos.x + 6.0, p.pos.y, p.pos.z)
        p.vel = Vec3(6.0, 0.0, 0.0)
        app._update_camera(0.05, snap=False)
        x1 = env.camera.position.x
        assert x0 < x1 < x0 + 5.5

        # 지속 이동 시 속도 룩어헤드가 스냅 기준보다 전방으로 선행
        for _ in range(40):
            app._update_camera(0.05, snap=False)
        lead_x = env.camera.position.x
        app._update_camera(0.0, snap=True)
        snap_x = env.camera.position.x
        assert lead_x > snap_x + 0.15

        # 탈것 탑승 시 player.vel이 0이어도 vehicle.vel_x로 룩어헤드 작동
        p.vel = Vec3(0.0, 0.0, 0.0)
        veh = VehicleEntity("cart1", "minecart", Vec3(p.pos.x, p.pos.y, p.pos.z), vel_x=7.0, vel_z=0.0)
        app.sim.vehicles["cart1"] = veh
        p.riding_vehicle_id = "cart1"
        for _ in range(30):
            app._update_camera(0.05, snap=False)
        assert env.camera.position.x > snap_x + 0.15

        # snap=True는 yaw 및 포커스를 즉시 타깃으로 맞추고 제로-롤 회전을 설정한다 (look_at 미호출)
        app.cam_yaw_target = 135.0
        app._update_camera(0.0, snap=True)
        assert app.cam_yaw == pytest.approx(135.0)
        assert app._cam_focus_x == pytest.approx(p.pos.x, abs=1e-5)
        assert env.camera.last_look_at is None
        assert env.camera.rotation[1] == pytest.approx(135.0)
        assert env.camera.rotation[2] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# 2. 부드러운 FOV 줌 · [12, 38] 클램프 · 대시 킥 · 치명타 펀치 · 보스전 줌아웃
# ---------------------------------------------------------------------------
def test_g5_camera_fov_smooth_zoom_dash_crit_and_boss() -> None:
    with _g5_stubs() as env:
        app = _make_wired_app(env)
        env.camera.fov = 22.0
        app.cam_fov_target = 22.0

        # 스크롤 업: 즉시 점프하지 않고 부드럽게 목표 FOV(20.0)로 수렴
        app._on_input("scroll up")
        assert app.cam_fov_target == pytest.approx(20.0)
        assert env.camera.fov == pytest.approx(22.0)
        app._update_camera(0.05, snap=False)
        assert 20.0 < env.camera.fov < 22.0
        for _ in range(40):
            app._update_camera(0.05, snap=False)
        assert env.camera.fov == pytest.approx(20.0, abs=0.05)

        # 극단적 스크롤 클램프 [12.0, 38.0]
        for _ in range(30):
            app._on_input("scroll down")
        assert app.cam_fov_target == pytest.approx(38.0)
        for _ in range(40):
            app._update_camera(0.05, snap=False)
        assert env.camera.fov <= 38.0 + 1e-6

        for _ in range(30):
            app._on_input("scroll up")
        assert app.cam_fov_target == pytest.approx(12.0)
        for _ in range(40):
            app._update_camera(0.05, snap=False)
        assert env.camera.fov >= 12.0 - 1e-6

        # 기준 22.0 복원 후 대시 FOV 킥 및 복구
        app.cam_fov_target = 22.0
        app._update_camera(0.0, snap=True)
        fov_calm = env.camera.fov
        app.sim.player.dash_timer = 0.16
        for _ in range(4):
            app._update_camera(0.04, snap=False)
        fov_dash = env.camera.fov
        assert fov_dash - fov_calm > 0.25
        app.sim.player.dash_timer = 0.0
        for _ in range(35):
            app._update_camera(0.05, snap=False)
        assert abs(env.camera.fov - fov_calm) < 0.08

        # 치명타 FOV 펀치(일시 축소 후 복귀)
        app._dispatch_events([GameEvent(EventKind.HIT, {"pos": app.sim.player.pos.to_list(), "is_crit": True})])
        app._update_camera(0.04, snap=False)
        assert env.camera.fov < fov_calm

        # 보스 활성 시 줌아웃(+2.2) 및 해제 시 복귀
        ppos = app.sim.player.pos
        boss = MonsterEntity(
            "boss_1",
            "forest_guardian",
            Vec3(ppos.x + 8.0, ppos.y, ppos.z),
            hp=300.0,
            max_hp=300.0,
        )
        app.sim.monsters.append(boss)
        for _ in range(35):
            app._update_camera(0.05, snap=False)
        assert env.camera.fov > fov_calm + 1.5
        app.sim.monsters.clear()
        for _ in range(35):
            app._update_camera(0.05, snap=False)
        assert abs(env.camera.fov - fov_calm) < 0.1


# ---------------------------------------------------------------------------
# 3. 착지 수직 딥(직접 land_impact + 'land' PhysicsCue) 및 회복
# ---------------------------------------------------------------------------
def test_g5_camera_landing_dip_direct_and_cue_impulse() -> None:
    with _g5_stubs() as env:
        app = _make_wired_app(env)
        y_base = env.camera.position.y

        # 경로 A: player.land_impact 직접 설정
        app.sim.player.land_impact = 1.0
        app._update_camera(0.05, snap=False)
        y_dip = env.camera.position.y
        assert y_dip < y_base - 0.05

        app.sim.player.land_impact = 0.0
        for _ in range(30):
            app._update_camera(0.05, snap=False)
        assert abs(env.camera.position.y - y_base) < abs(y_dip - y_base) * 0.1

        # 경로 B: 'land' PhysicsCue 전달
        app._handle_physics_cues([PhysicsCue("land", app.sim.player.pos, intensity=1.0)], 0.05)
        app._update_camera(0.05, snap=False)
        y_cue_dip = env.camera.position.y
        assert y_cue_dip < y_base - 0.03
        for _ in range(30):
            app._update_camera(0.05, snap=False)
        assert abs(env.camera.position.y - y_base) < 0.02


# ---------------------------------------------------------------------------
# 4. 방향성 트라우마 제곱 쉐이크 · 원거리/오염 좌표 억제 · 부활/타이틀 리셋
# ---------------------------------------------------------------------------
def test_g5_camera_directional_trauma_shake_spatial_gates_and_reset() -> None:
    with _g5_stubs() as env:
        app = _make_wired_app(env)
        ppos = app.sim.player.pos

        # 원거리 HIT(>12m) / 원거리 BOSS_AOE(>18m) / 비정상 좌표는 쉐이크·히트스톱 0 유지
        app._dispatch_events(
            [
                GameEvent(EventKind.HIT, {"pos": [ppos.x + 25.0, ppos.y, ppos.z], "is_crit": True, "hit_stop": 0.06}),
                GameEvent(EventKind.BOSS_AOE, {"pos": [ppos.x + 30.0, ppos.y, ppos.z], "radius": 4.0}),
                GameEvent(EventKind.HIT, {"pos": [True, 0.0, 0.0], "hit_stop": 0.06}),
                GameEvent(EventKind.HIT, {"pos": [float("nan"), 0.0, 0.0], "hit_stop": 0.06}),
            ]
        )
        assert app._shake_timer == 0.0
        assert app._shake_amp == 0.0
        assert app._hit_stop == 0.0

        # 근거리 방향성 HIT -> 트라우마 제곱 감쇠로 초기 변위 > 후기 변위
        base_pos = _StubVec3(env.camera.position.x, env.camera.position.y, env.camera.position.z)
        app._dispatch_events(
            [
                GameEvent(
                    EventKind.HIT,
                    {"pos": [ppos.x + 2.0, ppos.y, ppos.z], "knock_dir": [1.0, 0.0], "is_crit": True},
                )
            ]
        )
        assert app._shake_timer > 0.0
        assert app._shake_amp > 0.0
        assert app._shake_dir[0] == pytest.approx(1.0)
        app._update_camera(0.016, snap=False)
        d_early = math.hypot(
            env.camera.position.x - base_pos.x,
            env.camera.position.y - base_pos.y,
            env.camera.position.z - base_pos.z,
        )
        assert d_early > 0.01

        # 후반부 감쇠 확인
        app._update_camera(0.06, snap=False)
        d_late = math.hypot(
            env.camera.position.x - base_pos.x,
            env.camera.position.y - base_pos.y,
            env.camera.position.z - base_pos.z,
        )
        assert d_late < d_early

        # 만료 시 0 정리
        app._update_camera(0.20, snap=False)
        assert app._shake_timer == 0.0
        assert app._shake_amp == 0.0

        # respawn_player() 및 return_to_title() 시 쉐이크/히트스톱/딥 완전 초기화
        app._trigger_shake(0.25, 0.30, (1.0, 0.0))
        app._hit_stop = 0.1
        app._cam_dip_impulse = 0.3
        app.sim.player.hp = 0.0
        app.sim.mode = GameMode.DEAD
        app.respawn_player()
        assert app._shake_timer == 0.0
        assert app._shake_amp == 0.0
        assert app._hit_stop == 0.0
        assert app._cam_dip_impulse == 0.0

        app._trigger_shake(0.25, 0.30, (0.0, 1.0))
        app._hit_stop = 0.1
        app.return_to_title()
        assert app._shake_timer == 0.0
        assert app._shake_amp == 0.0
        assert app._hit_stop == 0.0


# ---------------------------------------------------------------------------
# 5. PhysicsCue 드레인 · EntityRenderer 전달 · 기존 29 WAV 재사용
# ---------------------------------------------------------------------------
def test_g5_app_physics_cue_bridge_drain_forward_and_audio_reuse() -> None:
    track_names = set(_build_specs().keys())
    assert len(EventKind) == 34
    assert len(track_names) == 31

    with _g5_stubs() as env:
        app = _make_wired_app(env)
        ppos = app.sim.player.pos
        app.sim.emit_physics_cue(PhysicsCue("land", ppos, intensity=0.9))
        app.sim.emit_physics_cue(PhysicsCue("water_splash", ppos, intensity=0.8))
        app.sim.emit_physics_cue(PhysicsCue("proj_impact", ppos, intensity=0.7))
        app.sim.emit_physics_cue(PhysicsCue("rail_spark", ppos, intensity=0.6))

        app._update()

        # _update() 이후 잔여 큐는 완전히 드레인되어야 함
        assert app.sim.consume_physics_cues() == []
        # EntityRenderer.handle_physics_cues로 전달됨
        assert len(app.entity_renderer.cue_batches) >= 1
        sent_cues, sent_world = app.entity_renderer.cue_batches[-1]
        sent_kinds = {c.kind for c in sent_cues}
        assert {"land", "water_splash", "proj_impact", "rail_spark"}.issubset(sent_kinds)
        assert sent_world is app.sim.world

        # 모든 재생 오디오는 기존 29종 트랙만 사용하며 음량이 1.0 미만으로 감쇠됨
        played_names = {name for name, _ in app.audio.played}
        assert played_names.issubset(track_names)
        assert {"place", "dash", "mine"}.issubset(played_names)
        for _, vol in app.audio.played:
            assert 0.0 < vol < 1.0

        # 동일 프레임 쿨다운 내 중복 SFX 억제
        prev_count = len(app.audio.played)
        app._handle_physics_cues([PhysicsCue("land", ppos, intensity=0.9)], 0.01)
        assert len(app.audio.played) == prev_count


# ---------------------------------------------------------------------------
# 6. 그래픽 품질 Pause 메뉴 ↔ App ↔ WorldRenderer / EntityRenderer 연동
# ---------------------------------------------------------------------------
def test_g5_graphics_quality_wiring_app_hud_world_entity() -> None:
    with _g5_stubs() as env:
        app = _make_wired_app(env)
        app.hud.show_paused()

        btn = _find_quality_btn(app.hud)
        assert btn is not None
        assert tr("label.graphics_high") in btn.text

        btn.on_click()
        assert app._graphics_quality == "medium"
        assert app.world_renderer.quality == "medium"
        assert app.entity_renderer.quality == "medium"
        btn2 = _find_quality_btn(app.hud)
        assert btn2 is not None
        assert tr("label.graphics_medium") in btn2.text

        btn2.on_click()
        assert app._graphics_quality == "high"
        assert app.world_renderer.quality == "high"
        assert app.entity_renderer.quality == "high"

        # 비정상 입력 거부(기존 품질 유지)
        assert app.set_graphics_quality("ultra") == "high"
        assert app.set_graphics_quality(None) == "high"  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 7. HUD 방사형 비네트 단일 텍스처 재사용 (프레임당 0 할당)
# ---------------------------------------------------------------------------
def test_g5_hud_vignette_single_texture_zero_per_frame_alloc() -> None:
    with _g5_stubs() as env:
        hud = _build_hud(env)
        sim = _make_sim()
        assert hud._vignette_tex is not None
        assert hud._vignette.texture is hud._vignette_tex
        init_tex_count = len(env.texture_calls)

        for i in range(25):
            sim.player.hp = 15.0 if i % 2 == 0 else sim.effective_max_hp()
            sim.player.in_water = (i % 3 == 0)
            hud.update_hud(sim, 0.05)

        assert len(env.texture_calls) == init_tex_count


# ---------------------------------------------------------------------------
# 8. HUD 비네트 우선순위 (저체력 > 수중 > 보스 > 습격 > 평온) & 심박 펄스
# ---------------------------------------------------------------------------
def test_g5_hud_vignette_mood_priority_and_heartbeat_pulse() -> None:
    with _g5_stubs() as env:
        hud = _build_hud(env)
        sim = _make_sim()
        max_hp = sim.effective_max_hp()

        # 평온 상태
        sim.player.hp = max_hp
        sim.player.in_water = False
        sim.player.swim_submersion = 0.0
        sim.clock.raid_active = False
        for _ in range(8):
            hud.update_hud(sim, 0.05)
        assert _effective_alpha(hud._vignette) == 0.0
        assert hud._vignette.enabled is False

        # 야간 습격
        sim.clock.raid_active = True
        for _ in range(10):
            hud.update_hud(sim, 0.05)
        raid_a = _effective_alpha(hud._vignette)
        assert raid_a > 0.05

        # 보스 활성 (P2가 P1보다 강한 비네트)
        sim.clock.raid_active = False
        boss = MonsterEntity(
            "boss_v",
            "forest_guardian",
            Vec3(sim.player.pos.x + 6.0, sim.player.pos.y, sim.player.pos.z),
            hp=200.0,
            max_hp=300.0,
            boss_phase=1,
        )
        sim.monsters.append(boss)
        for _ in range(12):
            hud.update_hud(sim, 0.05)
        p1_a = _effective_alpha(hud._vignette)
        assert p1_a > 0.05
        boss.boss_phase = 2
        for _ in range(12):
            hud.update_hud(sim, 0.05)
        assert _effective_alpha(hud._vignette) > p1_a

        # 수중 청록 틴트 (보스보다 우선)
        sim.player.in_water = True
        sim.player.swim_submersion = 0.85
        for _ in range(15):
            hud.update_hud(sim, 0.05)
        wcol = hud._vignette.color
        assert _effective_alpha(hud._vignette) > 0.10
        assert max(wcol.g, wcol.b) > wcol.r

        # 저체력 <30% 적색 심박 펄스 (수중·보스보다 최우선)
        sim.player.hp = max_hp * 0.15
        alphas: list[float] = []
        for _ in range(24):
            hud.update_hud(sim, 0.05)
            alphas.append(_effective_alpha(hud._vignette))
        lcol = hud._vignette.color
        assert alphas[-1] > 0.15
        assert lcol.r > lcol.b
        assert max(alphas[-12:]) - min(alphas[-12:]) > 0.01


# ---------------------------------------------------------------------------
# 9. HUD Z-순서 불변식 & 1280x720 Pause 메뉴 비겹침 레이아웃
# ---------------------------------------------------------------------------
def test_g5_hud_z_order_and_pause_menu_non_overlapping_layout() -> None:
    with _g5_stubs() as env:
        hud = _build_hud(env)
        play_min_z = min(c.world_z() for c in hud.play_root.iter_descendants())
        play_max_z = max(c.world_z() for c in hud.play_root.iter_descendants())

        assert hud._hurt_flash.world_z() < hud.toast_root.world_z()
        assert hud.toast_root.world_z() < hud.modal_root.world_z() - 0.05
        assert hud.modal_root.world_z() < play_min_z
        assert play_max_z < hud._vignette.world_z()
        assert hud._vignette.parent is hud.root

        # Pause 메뉴 11행 비겹침 & 패널 범위 [-0.350, +0.390] 내 배치 검증
        hud.show_paused()
        full_width_buttons = [
            ch
            for ch in hud.modal_root.iter_descendants()
            if not ch.destroyed and callable(ch.on_click) and ch.scale_x >= 0.30
        ]
        assert len(full_width_buttons) == 8
        # + 효과음/배경음 행 포함 y 정렬 검사
        row_spans: list[tuple[float, float, str]] = []
        seen_vol_y: set[float] = set()
        for ch in hud.modal_root.iter_descendants():
            if ch.destroyed or not callable(ch.on_click):
                continue
            y_round = round(ch.y, 4)
            if ch.scale_x < 0.10:
                if y_round in seen_vol_y:
                    continue
                seen_vol_y.add(y_round)
            top = ch.y + ch.scale_y * 0.5
            bot = ch.y - ch.scale_y * 0.5
            assert -0.350 <= bot and top <= 0.390
            row_spans.append((top, bot, str(ch.text)))

        row_spans.sort(key=lambda item: item[0], reverse=True)
        assert len(row_spans) == 10  # 버튼 10행 + 상단 제목 텍스트 1행 = 11행
        for i in range(len(row_spans) - 1):
            prev_bot = row_spans[i][1]
            next_top = row_spans[i + 1][0]
            assert prev_bot > next_top, f"Pause 행 겹침: {row_spans[i]} vs {row_spans[i + 1]}"


# ---------------------------------------------------------------------------
# 10. HUD 비네트 수명주기 (clear_transient_state / show_title / show_dead)
# ---------------------------------------------------------------------------
def test_g5_hud_vignette_lifecycle_and_death_preservation() -> None:
    with _g5_stubs() as env:
        hud = _build_hud(env)
        sim = _make_sim()
        hud.set_graphics_quality_label("medium")
        vig_ref = hud._vignette

        sim.player.hp = 10.0
        for _ in range(10):
            hud.update_hud(sim, 0.05)
        assert _effective_alpha(vig_ref) > 0.15

        # show_dead()는 _vignette 엔티티 동일성을 유지한다
        hud.show_dead(sim)
        assert hud._vignette is vig_ref
        assert not vig_ref.destroyed

        # clear_transient_state()는 비네트를 초기화하되 품질 설정은 유지한다
        hud.clear_transient_state()
        assert _effective_alpha(vig_ref) == 0.0
        assert vig_ref.enabled is False
        assert hud._graphics_quality == "medium"

        # show_title() 역시 비네트를 초기화한다
        for _ in range(10):
            hud.update_hud(sim, 0.05)
        assert _effective_alpha(vig_ref) > 0.15
        hud.show_title()
        assert _effective_alpha(vig_ref) == 0.0
        assert vig_ref.enabled is False


# ---------------------------------------------------------------------------
# 11. HUD Pause 품질 토글 (on_graphics_quality=None) & set_graphics_quality_label
# ---------------------------------------------------------------------------
def test_g5_hud_pause_quality_toggle_none_callback_and_label_sync() -> None:
    with _g5_stubs() as env:
        hud = _build_hud(env)  # on_graphics_quality 기본값 None
        hud.show_paused()
        btn = _find_quality_btn(hud)
        assert btn is not None
        assert tr("label.graphics_high") in btn.text

        btn.on_click()
        assert hud._graphics_quality == "medium"
        btn2 = _find_quality_btn(hud)
        assert btn2 is not None
        assert tr("label.graphics_medium") in btn2.text

        # 외부 동기화 헬퍼가 열린 버튼 텍스트를 즉시 갱신
        hud.set_graphics_quality_label("high")
        assert tr("label.graphics_high") in btn2.text
        hud.set_graphics_quality_label("medium")
        assert tr("label.graphics_medium") in btn2.text
        # 잘못된 값은 'high'로 안전 정규화
        hud.set_graphics_quality_label("invalid_level")
        assert hud._graphics_quality == "high"


# ---------------------------------------------------------------------------
# 12. 적대적 비유한·타입 오염 입력 내성 (카메라 & HUD 비네트)
# ---------------------------------------------------------------------------
def test_g5_hostile_numerics_camera_and_hud_vignette() -> None:
    with _g5_stubs() as env:
        app = _make_wired_app(env)
        sim = app.sim
        hostile_vals: tuple[Any, ...] = (
            0.0,
            -0.05,
            float("nan"),
            float("inf"),
            float("-inf"),
            1e308,
            -1e308,
            10**400,
            True,
            False,
            "nan",
            b"123",
            None,
        )

        for hv in hostile_vals:
            sim.player.vel = Vec3(float("nan"), float("inf"), 0.0)
            sim.player.land_impact = hv  # type: ignore[assignment]
            app._shake_timer = hv  # type: ignore[assignment]
            app._shake_amp = hv  # type: ignore[assignment]
            app._update_camera(hv, snap=False)  # type: ignore[arg-type]
            assert math.isfinite(env.camera.position.x)
            assert math.isfinite(env.camera.position.y)
            assert math.isfinite(env.camera.position.z)
            assert math.isfinite(env.camera.fov)
            assert 12.0 <= env.camera.fov <= 38.0

            sim.player.swim_submersion = hv  # type: ignore[assignment]
            app.hud._update_vignette(sim, hv, None)  # type: ignore[arg-type]
            col = app.hud._vignette.color
            assert all(math.isfinite(c) and 0.0 <= c <= 1.0 for c in (col.r, col.g, col.b, col.a))

            app._handle_physics_cues([PhysicsCue("land", Vec3(float("nan"), 0.0, 0.0), intensity=hv)], hv)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 13. object.__new__ 부분 인스턴스 호환성 (HudController & VoxelFrontierApp)
# ---------------------------------------------------------------------------
def test_g5_partial_object_new_hud_and_app_resilience() -> None:
    with _g5_stubs() as env:
        # 부분 HudController 인스턴스
        partial_hud = object.__new__(env.hud_mod.HudController)
        sim = _make_sim()
        partial_hud._update_vignette(sim, 0.05, None)
        partial_hud.set_graphics_quality_label("medium")
        assert partial_hud._graphics_quality == "medium"
        partial_hud.clear_transient_state()

        # 레거시 2인자 wr.sync / 4인자 er.sync(handle_physics_cues·set_quality 없음) 부분 VoxelFrontierApp
        partial_app = object.__new__(env.app_mod.VoxelFrontierApp)
        partial_app.sim = sim
        partial_app.mode = GameMode.PLAYING
        partial_app.no_save = True
        partial_app.save_store = None
        partial_app.smoke_frames = 0
        partial_app._frame_count = 0
        partial_app._edges = {}
        partial_app._victory_shown = False
        partial_app.cam_yaw_target = 45.0
        partial_app.cam_yaw = 45.0
        partial_app._shake_timer = 0.0
        partial_app._shake_amp = 0.0
        partial_app._hit_stop = 0.0

        wr_calls: list[int] = []
        er_calls: list[int] = []

        class _MinimalWR:
            def sync(self, s, initial_burst=False):
                wr_calls.append(1)

            def clear(self):
                return None

        class _MinimalER:
            def handle_events(self, evs):
                return None

            def sync(self, s, dt, tb, pb):
                er_calls.append(1)

            def clear(self):
                return None

        class _MinimalHud:
            def update_hud(self, s, dt):
                return None

            def show_toast(self, txt):
                return None

        partial_app.world_renderer = _MinimalWR()
        partial_app.entity_renderer = _MinimalER()
        partial_app.audio = env.FakeAudioPlayer()
        partial_app.hud = _MinimalHud()

        env.camera.fov = 22.0
        fov_before = env.camera.fov
        partial_app._on_input("scroll up")
        sim.emit_physics_cue(PhysicsCue("land", sim.player.pos, intensity=0.5))
        partial_app._update()

        assert 12.0 <= env.camera.fov <= fov_before
        assert wr_calls == [1]
        assert er_calls == [1]
        assert sim.consume_physics_cues() == []
        assert partial_app.set_graphics_quality("medium") == "medium"


# ---------------------------------------------------------------------------
# 14. ko.json 키 정합성 · 하드코딩 한글 UI 부재 · 절단 충돌 0건
# ---------------------------------------------------------------------------
def test_g5_ko_json_keys_zero_hardcoded_korean_and_truncation() -> None:
    ko_path = SRC_ROOT / "data" / "i18n" / "ko.json"
    raw = ko_path.read_text(encoding="utf-8")

    # 중복 키 검출
    seen_keys: list[str] = []

    def _no_dupes(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        for k, _ in pairs:
            seen_keys.append(k)
        return dict(pairs)

    table = json.loads(raw, object_pairs_hook=_no_dupes)
    assert len(seen_keys) == len(set(seen_keys))
    assert len(table) == 1282
    for key in ("btn.graphics_quality", "label.graphics_high", "label.graphics_medium"):
        assert key in table
    assert load_i18n("ko")["btn.graphics_quality"].format(level=table["label.graphics_high"]) == "그래픽 품질: 높음"
    assert load_i18n("ko")["btn.graphics_quality"].format(level=table["label.graphics_medium"]) == "그래픽 품질: 보통"

    # hud.py AST 검사: 위젯/할당에 하드코딩 한글 리터럴 없음 & 정적 tr() 호출 존재
    hud_src = (SRC_ROOT / "render" / "hud.py").read_text(encoding="utf-8")
    tree = ast.parse(hud_src)
    tr_static_keys: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            fn_name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
            if fn_name == "tr" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                tr_static_keys.add(node.args[0].value)
            if fn_name in ("Text", "Button", "InputField"):
                for kw in node.keywords:
                    if kw.arg in ("text", "default_value") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        assert not _HANGUL_RE.search(kw.value.value), f"하드코딩 한글 UI 발견: {kw.value.value}"
    assert {"btn.graphics_quality", "label.graphics_high", "label.graphics_medium"}.issubset(tr_static_keys)

    # 전체명 및 n=4,5(STRUCTURES·ENEMIES는 n=3 포함) 공백 제거 절단 충돌 0건 검증
    for catalog_name, catalog in (("ITEMS", ITEMS), ("STRUCTURES", STRUCTURES), ("ENEMIES", ENEMIES)):
        names = [table[entry.name_key].replace(" ", "") for entry in catalog.values()]
        assert len(names) == len(set(names)), f"{catalog_name} 전체 이름 중복 발견"
        ns = (4, 5) if catalog_name == "ITEMS" else (3, 4, 5)
        for n in ns:
            shorts = [name[:n] for name in names]
            assert len(shorts) == len(set(shorts)), f"{catalog_name} n={n} 절단 충돌 발견"


# ---------------------------------------------------------------------------
# 15. AST import 경계 · 보안 · audit 소스 분할 불변식
# ---------------------------------------------------------------------------
def test_g5_import_boundaries_ast_security_and_audit_splits() -> None:
    app_src = (SRC_ROOT / "app.py").read_text(encoding="utf-8")
    hud_src = (SRC_ROOT / "render" / "hud.py").read_text(encoding="utf-8")

    app_tree = ast.parse(app_src)
    for node in ast.walk(app_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "random"
                assert not alias.name.endswith((".shaders", ".mesh_builders", ".vfx"))
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert not mod.endswith((".shaders", ".mesh_builders", ".vfx"))

    hud_tree = ast.parse(hud_src)
    for node in ast.walk(hud_tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert not mod.endswith((".shaders", ".mesh_builders", ".vfx"))

    # audit 회귀 소스 분할 불변식 유지
    minimap_sec = hud_src.split("def _refresh_minimap", 1)[1]
    assert "Texture(img)" not in minimap_sec
    assert "self._minimap_tex.apply()" in minimap_sec
    storage_sec = hud_src.split("def show_storage", 1)[1].split("def show_waypoint", 1)[0]
    assert "sim.inventory.backpack" in storage_sec

    # 보안 AST 및 버전 태그 금지 검사
    for path in G5_SOURCE_FILES:
        src = path.read_text(encoding="utf-8")
        assert _VERSION_TAG_RE.search(src) is None, f"버전 주석 태그 발견: {path}"
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in _BANNED_MODULES
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    assert node.module.split(".")[0] not in _BANNED_MODULES
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in _BANNED_BUILTINS


# ---------------------------------------------------------------------------
# 16. --self-check 격리 서브프로세스 검증
# ---------------------------------------------------------------------------
def test_g5_self_check_isolated_subprocess(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["VOXEL_FRONTIER_HOME"] = str(tmp_path)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    proc = subprocess.run(
        [sys.executable, "-m", "voxel_frontier", "--self-check"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0, combined
    assert "self-check OK:" in combined
    assert "i18n=1282" in combined
    assert "wavs=31" in combined
    assert not (tmp_path / "saves").exists()


# ---------------------------------------------------------------------------
# 17. app.py 카메라 경계 · 극단 yaw · _hit_stop · _shake_timer · utime.dt · cues 회귀
# ---------------------------------------------------------------------------
def test_g5_app_hostile_camera_bounds_yaw_hitstop_and_cue_hardening() -> None:
    with _g5_stubs() as env:
        app = _make_wired_app(env)
        bound = float(env.app_mod._CAM_WORLD_BOUND)

        # (B1) float32 안전 경계 클램프: _cam_focus 초대형 오염 복구 & 경계 y 비진동
        app._cam_focus_x = 1e308
        app._cam_focus_y = 1e50
        app._cam_focus_z = -1e50
        app._update_camera(0.016, snap=False)
        assert abs(app._cam_focus_x) <= bound
        assert abs(app._cam_focus_y) <= bound
        assert abs(app._cam_focus_z) <= bound
        assert all(math.isfinite(c) and abs(c) < 1e7 for c in env.camera.position)
        assert env.camera.last_look_at is None
        assert all(math.isfinite(c) for c in env.camera.rotation)
        assert env.camera.rotation[2] == pytest.approx(0.0)

        orig_pos = app.sim.player.pos
        app.sim.player.pos = Vec3(0.0, bound, 0.0)
        app._update_camera(0.016, snap=True)
        assert app._cam_focus_y == pytest.approx(bound)
        app._update_camera(0.016, snap=False)
        assert app._cam_focus_y == pytest.approx(bound)
        app.sim.player.pos = orig_pos
        app._update_camera(0.0, snap=True)

        # (B2a) 극단 cam_yaw 보간 domain error 차단 & 최단호 회전 검증
        app.cam_yaw = -1e308
        app.cam_yaw_target = 1e308
        app._update_camera(0.016, snap=False)
        assert math.isfinite(app.cam_yaw) and 0.0 <= app.cam_yaw < 360.0
        assert all(math.isfinite(c) for c in env.camera.position)

        app.cam_yaw = 45.0
        app.cam_yaw_target = 45.0
        app._on_input("q")
        assert app.cam_yaw_target == pytest.approx(315.0)
        app._update_camera(0.05, snap=False)
        # 45 -> 315는 반시계(-90°) 최단호여야 하므로 (0, 45) 또는 (315, 360) 구간으로 이동
        assert not (45.0 < app.cam_yaw < 315.0)
        app._on_input("e")
        assert app.cam_yaw_target == pytest.approx(45.0)

        # (B2b) _on_input("q"/"e") 오염된 cam_yaw_target 및 비문자열 key 내성
        for bad_yaw in (None, "45", True, False, float("nan"), float("inf"), 1e308, 10**400):
            app.cam_yaw_target = bad_yaw  # type: ignore[assignment]
            app._on_input("q")
            assert isinstance(app.cam_yaw_target, (int, float)) and not isinstance(app.cam_yaw_target, bool)
            assert math.isfinite(app.cam_yaw_target) and 0.0 <= app.cam_yaw_target < 360.0
            app.cam_yaw_target = bad_yaw  # type: ignore[assignment]
            app._on_input("e")
            assert isinstance(app.cam_yaw_target, (int, float)) and not isinstance(app.cam_yaw_target, bool)
            assert math.isfinite(app.cam_yaw_target) and 0.0 <= app.cam_yaw_target < 360.0
        app._on_input(123)  # type: ignore[arg-type]

        # (B3) 언해시어블 riding_vehicle_id 차단
        app.sim.player.vel = Vec3(0.0, 0.0, 0.0)
        for bad_vid in ([1.0], {"a": 1}):
            app.sim.player.riding_vehicle_id = bad_vid  # type: ignore[assignment]
            app._update_camera(0.016, snap=False)
        app.sim.player.riding_vehicle_id = None

        # (B4) _hit_stop 오염(_update & _dispatch_events) 엄격한 [0, 0.25] 및 bool 차단
        for bad_hs in (None, "0.1", 10**400, True, float("nan"), float("inf"), -5.0, 99.0):
            app._hit_stop = bad_hs  # type: ignore[assignment]
            app._update()
            assert not isinstance(app._hit_stop, bool)
            assert math.isfinite(app._hit_stop) and 0.0 <= app._hit_stop <= 0.25

            app._hit_stop = bad_hs  # type: ignore[assignment]
            app._dispatch_events([GameEvent(EventKind.HIT, {"pos": app.sim.player.pos, "hit_stop": 0.05})])
            assert not isinstance(app._hit_stop, bool)
            assert math.isfinite(app._hit_stop) and 0.0 <= app._hit_stop <= 0.25

        app._hit_stop = True  # type: ignore[assignment]
        app._update()
        assert app._hit_stop == 0.0

        # (NB1) _shake_timer 초대형 값 클램프 & 유한 시간 내 만료
        app._shake_timer = 1e308
        app._shake_amp = 0.25
        app._shake_phase = 1e308
        app._update_camera(0.1, snap=False)
        assert 0.0 <= app._shake_timer <= 0.6
        for _ in range(12):
            app._update_camera(0.1, snap=False)
        assert app._shake_timer == 0.0 and app._shake_amp == 0.0

        # (NB3) utime.dt = True 거부(0.016 폴백, 1.0 아님)
        app._hit_stop = 0.0
        env.utime.dt = True
        app.entity_renderer.sync_calls.clear()
        app._update()
        assert len(app.entity_renderer.sync_calls) == 1
        assert app.entity_renderer.sync_calls[-1][1] == pytest.approx(0.016)
        env.utime.dt = 0.05

        # (NB4) 비이터러블 cues 직접 호출 내성
        app._handle_physics_cues(123, 0.05)  # type: ignore[arg-type]
        app._handle_physics_cues(None, 0.05)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 18. app.py 완전 빈/반부분 object.__new__ 내성 및 set_graphics_quality 복구
# ---------------------------------------------------------------------------
def test_g5_app_bare_and_partial_object_new_resilience() -> None:
    with _g5_stubs() as env:
        bare = object.__new__(env.app_mod.VoxelFrontierApp)

        # (B5) 속성 0개인 빈 인스턴스에서도 예외 없이 동작
        bare._update_camera(0.016)
        assert bare._dist_to_player(Vec3(1.0, 2.0, 3.0)) is None
        assert bare._extract_event_shake_dir({"pos": Vec3(1.0, 2.0, 3.0)}) is None
        assert bare._extract_event_shake_dir(None) is None  # type: ignore[arg-type]
        bare._update()
        bare._dispatch_events([
            GameEvent(EventKind.HIT, {"pos": Vec3(0.0, 10.0, 0.0)}),
            GameEvent(EventKind.PLAYER_HURT, {"pos": Vec3(1.0, 10.0, 0.0)}),
            GameEvent(EventKind.BOSS_DEFEATED, {}),
            GameEvent(EventKind.TOAST, {"text": "bare"}),
        ])
        bare._dispatch_events(123)  # type: ignore[arg-type]
        bare._handle_physics_cues([PhysicsCue("land", Vec3(0.0, 10.0, 0.0), intensity=0.5)], 0.05)
        bare._on_input("q")
        bare._on_input("e")
        bare.respawn_player()
        bare.return_to_title()

        # 반부분 인스턴스: sim.player=None / sim.player.pos=None
        bare.sim = types.SimpleNamespace(player=None)
        assert bare._dist_to_player(Vec3(1.0, 2.0, 3.0)) is None
        assert bare._extract_event_shake_dir({"pos": Vec3(1.0, 2.0, 3.0)}) is None
        bare._update_camera(0.016)

        bare.sim = types.SimpleNamespace(player=types.SimpleNamespace(pos=None))
        assert bare._dist_to_player(Vec3(1.0, 2.0, 3.0)) is None
        bare._update_camera(0.016)

        # (NB2) set_graphics_quality: _graphics_quality 누락/오염 시 "high" 복구
        bare_q = object.__new__(env.app_mod.VoxelFrontierApp)
        assert bare_q.set_graphics_quality("invalid") == "high"
        bare_q._graphics_quality = None  # type: ignore[assignment]
        assert bare_q.set_graphics_quality("invalid") == "high"
        assert bare_q._graphics_quality == "high"
        bare_q._graphics_quality = 123  # type: ignore[assignment]
        assert bare_q.set_graphics_quality("bogus") == "high"
        assert bare_q.set_graphics_quality("medium") == "medium"
        assert bare_q.set_graphics_quality("invalid") == "medium"


# ---------------------------------------------------------------------------
# 19. hud.py 비네트 텍스처 실패 fail-closed · 미니맵 Texture 가드 · 적대적 필드
# ---------------------------------------------------------------------------
def test_g5_hud_vignette_texture_fail_closed_and_hostile_fields() -> None:
    with _g5_stubs() as env:
        orig_texture = env.hud_mod.Texture
        sim = _make_sim()

        # (Group 2a) 비네트 Texture 생성 실패 시 언텍스처 솔리드 쿼드 절대 비활성(fail-closed)
        def _fail_vignette_tex(img: Any = None):
            if img is not None and getattr(img, "size", None) == (128, 128):
                raise RuntimeError("vignette tex fail")
            return orig_texture(img)

        try:
            env.hud_mod.Texture = _fail_vignette_tex
            hud_vfail = _build_hud(env)
        finally:
            env.hud_mod.Texture = orig_texture

        assert hud_vfail._vignette_tex is None
        assert hud_vfail._vignette.texture is None
        assert hud_vfail._vignette.enabled is False

        sim.player.hp = 5.0
        sim.player.in_water = True
        sim.player.swim_submersion = 0.8
        sim.clock.raid_active = True
        fake_boss = types.SimpleNamespace(enemy_id="forest_guardian", hp=50.0, max_hp=100.0, boss_phase=2)
        for _ in range(10):
            hud_vfail.update_hud(sim, 0.05)
            hud_vfail._update_vignette(sim, 0.05, fake_boss)
            assert hud_vfail._vignette.enabled is False
            assert hud_vfail._vignette_alpha == 0.0

        # (Group 2b) 미니맵 포함 전체 Texture 생성 실패 시에도 크래시 0건
        def _fail_all_tex(_img: Any = None):
            raise RuntimeError("all tex fail")

        try:
            env.hud_mod.Texture = _fail_all_tex
            hud_notex = _build_hud(env)
        finally:
            env.hud_mod.Texture = orig_texture

        assert hud_notex._minimap_tex is None
        assert hud_notex._vignette_tex is None
        hud_notex.update_hud(sim, 0.05)
        hud_notex._refresh_minimap(sim)
        assert hud_notex._vignette.enabled is False

        # (Group 1d) 엄격한 bool 검사: in_water / raid_active 에 문자열·객체 진리값 오판 차단
        hud = _build_hud(env)
        sim2 = _make_sim()
        sim2.player.hp = sim2.effective_max_hp()
        sim2.player.swim_submersion = 0.0
        for bad_water, bad_raid in (("false", False), (object(), False), (False, "false"), (False, object())):
            sim2.player.in_water = bad_water  # type: ignore[assignment]
            sim2.clock.raid_active = bad_raid  # type: ignore[assignment]
            for _ in range(10):
                hud.update_hud(sim2, 0.05)
            assert hud._vignette.enabled is False
            assert _effective_alpha(hud._vignette) == 0.0

        # 정상 True 는 여전히 시안 수중 비네트 활성화
        sim2.player.in_water = True
        sim2.clock.raid_active = False
        for _ in range(10):
            hud.update_hud(sim2, 0.05)
        assert hud._vignette.enabled is True
        assert _effective_alpha(hud._vignette) > 0.10
        assert max(hud._vignette.color.g, hud._vignette.color.b) > hud._vignette.color.r

        # (Group 1a-c) _vignette_rgb=(10**400, 0, 0), raising effective_max_hp & boss_phase
        class _RaisingBoss:
            @property
            def boss_phase(self) -> int:
                raise RuntimeError("poisoned boss_phase")

        hud._vignette_alpha = 0.2
        hud._vignette_rgb = (10**400, 0, 0)  # type: ignore[assignment]
        sim2.player.in_water = False
        sim2.player.swim_submersion = 0.0
        sim2.effective_max_hp = lambda: (_ for _ in ()).throw(RuntimeError("poisoned max_hp"))  # type: ignore[assignment]
        hud._update_vignette(sim2, 0.05, _RaisingBoss())
        col = hud._vignette.color
        assert all(math.isfinite(v) and 0.0 <= v <= 1.0 for v in (col.r, col.g, col.b, col.a))

        # ui_theme.rgba_with_alpha 방어적 알파 검증
        base_col = env.ui_theme.BORDER_GOLD
        for bad_alpha in (None, True, "0.5", float("nan"), float("inf"), 10**400):
            out = env.ui_theme.rgba_with_alpha(base_col, bad_alpha)
            assert math.isfinite(out.a) and 0.0 <= out.a <= 1.0


# ---------------------------------------------------------------------------
# 20. hud.py 공개 update_hud 적대적 퍼징 & 빈/반부분 object.__new__ 내성
# ---------------------------------------------------------------------------
def test_g5_hud_hostile_update_hud_and_bare_object_new_resilience() -> None:
    with _g5_stubs() as env:
        hud = _build_hud(env)
        sim = _make_sim()
        hud.update_hud(sim, 0.05)

        # (Group 3a) 적대적 player.hp (bool True 포함 HP바-비네트 일관성)
        for bad_hp in (float("nan"), float("inf"), float("-inf"), 10**400, "10", b"10", None, True):
            sim.player.hp = bad_hp  # type: ignore[assignment]
            hud.update_hud(sim, 0.05)
            assert math.isfinite(hud._hp_fill.scale_x)
            assert 0.0 <= hud._hp_fill.scale_x <= 0.20 + 1e-6

        sim.player.hp = True  # type: ignore[assignment]
        sim.player.in_water = False
        sim.player.swim_submersion = 0.0
        sim.clock.raid_active = False
        for _ in range(10):
            hud.update_hud(sim, 0.05)
        assert hud._hp_fill.scale_x == pytest.approx(0.20)
        assert hud._vignette.enabled is False

        # (Group 3b) 적대적 / 예외 발생 effective_max_hp()
        sim.player.hp = 80.0
        orig_eff_max = sim.effective_max_hp
        for bad_max in (float("nan"), float("inf"), 10**400, "100", None, 0.0, -5.0):
            sim.effective_max_hp = (lambda v=bad_max: v)  # type: ignore[assignment]
            hud.update_hud(sim, 0.05)
            assert math.isfinite(hud._hp_fill.scale_x) and 0.0 <= hud._hp_fill.scale_x <= 0.20 + 1e-6
        sim.effective_max_hp = lambda: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[assignment]
        hud.update_hud(sim, 0.05)
        assert math.isfinite(hud._hp_fill.scale_x)
        sim.effective_max_hp = orig_eff_max

        # (Group 3c) 예외 발생 active_boss() 및 오염된 보스 객체
        orig_ab = sim.active_boss
        sim.active_boss = lambda: (_ for _ in ()).throw(RuntimeError("boss boom"))  # type: ignore[assignment]
        hud.update_hud(sim, 0.05)
        assert hud._boss_root.enabled is False

        class _RaisingBossObj:
            enemy_id = "forest_guardian"
            hp = 50.0
            max_hp = 100.0

            @property
            def boss_phase(self) -> int:
                raise RuntimeError("boom phase")

        poisoned_bosses = (
            types.SimpleNamespace(),
            types.SimpleNamespace(enemy_id=[], hp=10, max_hp=100, boss_phase=1),
            types.SimpleNamespace(enemy_id="forest_guardian", hp=float("nan"), max_hp=float("nan"), boss_phase=None),
            types.SimpleNamespace(enemy_id="forest_guardian", hp=10**400, max_hp=10**400, boss_phase="2"),
            _RaisingBossObj(),
        )
        for pb in poisoned_bosses:
            sim.active_boss = (lambda b=pb: b)  # type: ignore[assignment]
            hud.update_hud(sim, 0.05)
            assert math.isfinite(hud._boss_hp_fill.scale_x)
            assert 0.0 <= hud._boss_hp_fill.scale_x <= 0.56 + 1e-6
        sim.active_boss = orig_ab

        # (Group 3d) raid_active=True + monsters=None 및 clock=None (미니맵 강제 갱신 포함)
        orig_monsters = sim.monsters
        orig_clock = sim.clock
        sim.clock.raid_active = True
        sim.monsters = None  # type: ignore[assignment]
        hud._minimap_timer = 0.0
        hud.update_hud(sim, 0.05)
        sim.clock = None  # type: ignore[assignment]
        hud._minimap_timer = 0.0
        hud.update_hud(sim, 0.05)
        sim.monsters = orig_monsters
        sim.clock = orig_clock

        # (Group 4a) 완전 빈 object.__new__(HudController)
        bare_hud = object.__new__(env.hud_mod.HudController)
        bare_hud.update_hud(sim, 0.05)
        bare_hud.show_paused()
        bare_hud.show_dead(sim)
        bare_hud.show_title()
        bare_hud.show_playing()
        bare_hud.clear_transient_state()
        bare_hud.set_graphics_quality_label("medium")

        # (Group 4b) 반부분 object.__new__(HudController): 루트만 존재, 콜백/플래그 미설정 + 품질 콜백 예외
        semi_hud = object.__new__(env.hud_mod.HudController)
        semi_hud.modal_root = _StubEntity()
        semi_hud.screen_root = _StubEntity()
        semi_hud.play_root = _StubEntity()
        semi_hud.on_graphics_quality = lambda _lvl: (_ for _ in ()).throw(RuntimeError("quality boom"))
        semi_hud.show_paused()
        q_btn = _find_quality_btn(semi_hud)
        assert q_btn is not None and callable(q_btn.on_click)
        q_btn.on_click()
        assert semi_hud._graphics_quality == "medium"
        semi_hud.show_dead(sim)
        semi_hud.show_title()
        semi_hud.show_playing()
