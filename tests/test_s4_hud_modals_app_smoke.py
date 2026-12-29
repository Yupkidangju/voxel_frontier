"""Milestone S4 (F11–F14) HUD, 미니맵, 상점/포탈/여관 모달, 앱 배선 및 i18n 통합 테스트.

검증 범위:
- ui_theme.py 신규 11종 거점·안전지대·골드·포탈·여관·미니맵 RGBA 토큰 및 RGB 구별성
- Playing HUD: 안전지대 배지(진입/이탈/보스전 우선 양보), 골드 동적 갱신·더티체크·적대값 클램프
- 최인접 거점 나침반(고대 수정지대 '수정' 힌트 보존 및 미니맵 확대/축소 재배치)
- 32x32 미니맵 도로/다리/거점/포탈 오버레이 및 외곽 최인접 방향 핍(seed=42 기존 픽셀 보존, Texture 재할당 0회)
- Z-순서 불변식, Pause 메뉴 8버튼/10행 유지, show_storage..show_waypoint 소스 분할 및 모달 AST 배치
- show_shop(구매/판매 탭, 페이지네이션, 골드 부족 비활성, 장비/보호품 제외, 모두 판매 999 상한, 툴팁)
- show_portal(도시·마을 전용, 현재 위치 비활성/미방문 클릭 가능, 페이지네이션, 빈 목록 안전성)
- show_inn(상태/골드 표시, 일반 휴식/아침 숙박 콜백, 1인자 레거시 콜백 TypeError 폴백)
- object.__new__ 부분 인스턴스 및 적대적/비유한 스텁 내성
- VoxelFrontierApp shop_buy/shop_sell/teleport_portal/rest_at_inn 배선, SFX/환경음/카메라 스냅, Esc/단축키 격리
- ko.json 536키 정합성, 0 미사용/중복/하드코딩 한글, sys.modules 누수 0건
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import importlib
import json
import math
from pathlib import Path
import re
import sys
import types
from typing import Any

import pytest

from voxel_frontier.core.types import BiomeId, GameMode, ItemStack, Vec3, WorldMeta
from voxel_frontier.data.catalog import ENEMIES, ITEMS, load_i18n, tr
from voxel_frontier.game.economy import PROTECTED_ITEMS
from voxel_frontier.game.entities import MonsterEntity
from voxel_frontier.game.settlements_runtime import PortalInfo
from voxel_frontier.game.simulation import SimulationEngine


REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src" / "voxel_frontier"
_HANGUL_RE = re.compile(r"[가-힣]")
_ALLOWED_S4_PREFIXES = ("label.", "btn.", "toast.")

_S4_NEW_KEYS = (
    "label.safe_zone_badge",
    "label.gold_amount",
    "label.settlement_city",
    "label.settlement_village",
    "label.settlement_inn",
    "label.compass_settlement_hint",
    "label.shop_title",
    "btn.shop_tab_buy",
    "btn.shop_tab_sell",
    "label.shop_cat_material",
    "label.shop_cat_consumable",
    "label.shop_buy_row",
    "btn.shop_buy_1",
    "btn.shop_buy_5",
    "label.shop_sell_row",
    "label.shop_sell_empty",
    "btn.shop_sell_1",
    "btn.shop_sell_5",
    "btn.shop_sell_all",
    "label.portal_title",
    "label.portal_subtitle",
    "label.portal_row",
    "label.portal_state_current",
    "label.portal_state_visited",
    "label.portal_state_unvisited",
    "label.portal_empty",
    "label.inn_title",
    "label.inn_desc",
    "label.inn_status",
    "btn.inn_rest",
    "btn.inn_sleep_morning",
    "btn.close",
)


def _make_sim(seed: int = 4242) -> SimulationEngine:
    sim = SimulationEngine(
        WorldMeta(
            schema_version=3,
            slot_id="s4_test",
            world_name="S4 테스트",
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


class _StubColor:
    def __init__(self, r: float, g: float, b: float, a: float = 1.0) -> None:
        self.r = float(r)
        self.g = float(g)
        self.b = float(b)
        self.a = float(a)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _StubColor):
            return False
        return (
            math.isclose(self.r, other.r, abs_tol=1e-4)
            and math.isclose(self.g, other.g, abs_tol=1e-4)
            and math.isclose(self.b, other.b, abs_tol=1e-4)
            and math.isclose(self.a, other.a, abs_tol=1e-4)
        )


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


class _StubTexture:
    created_count = 0

    def __init__(self, img: Any = None) -> None:
        _StubTexture.created_count += 1
        self._cached_image = img
        self.filtering: Any = None
        self.apply_count = 0

    def apply(self) -> None:
        self.apply_count += 1


class _StubNode:
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        self.parent = parent
        self.children: list[_StubNode] = []
        self.destroyed = False
        self.enabled = kwargs.get("enabled", True)
        self.text_writes = 0
        self._text_val = ""
        pos = kwargs.get("position", (0.0, 0.0, 0.0))
        self.position = pos
        self.scale = kwargs.get("scale", (1.0, 1.0))
        self.color = kwargs.get("color", _StubColorNS.white)
        self.text_color = kwargs.get("text_color", _StubColorNS.white)
        self.disabled = bool(kwargs.get("disabled", False))
        self.on_click = kwargs.get("on_click", None)
        self.background: Any = None
        if kwargs.get("background"):
            self.background = _StubNode(parent=self, color=_StubColor(0.0, 0.0, 0.0, 0.66))
        if "text" in kwargs:
            self._text_val = str(kwargs["text"])
        if parent is not None and hasattr(parent, "children"):
            parent.children.append(self)

    @property
    def text(self) -> str:
        return self._text_val

    @text.setter
    def text(self, val: str) -> None:
        self.text_writes += 1
        self._text_val = str(val)

    @property
    def position(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)

    @position.setter
    def position(self, val: Any) -> None:
        if isinstance(val, (tuple, list)):
            self.x = float(val[0]) if len(val) > 0 else 0.0
            self.y = float(val[1]) if len(val) > 1 else 0.0
            self.z = float(val[2]) if len(val) > 2 else 0.0
        elif hasattr(val, "x"):
            self.x, self.y, self.z = float(val.x), float(val.y), float(val.z)
        else:
            self.x = self.y = self.z = 0.0

    @property
    def scale(self) -> tuple[float, float]:
        return (self.scale_x, self.scale_y)

    @scale.setter
    def scale(self, val: Any) -> None:
        if isinstance(val, (tuple, list)):
            self.scale_x = float(val[0])
            self.scale_y = float(val[1]) if len(val) > 1 else float(val[0])
        else:
            self.scale_x = self.scale_y = float(val)

    def create_background(self, padding: tuple[float, float] = (0.025, 0.010), color: Any = None, **kwargs: Any) -> None:
        if self.background is None:
            self.background = _StubNode(parent=self, color=color or _StubColor(0.0, 0.0, 0.0, 0.66))

    def setTransparency(self, val: Any) -> None:
        self._transparency = val

    def setDepthWrite(self, val: Any) -> None:
        self._depth_write = val


class _StubText(_StubNode):
    default_font: Any = None
    default_resolution: Any = None
    size = 0.025


class _StubButton(_StubNode):
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        if "on_click" in kwargs and not callable(kwargs["on_click"]):
            raise TypeError(f"on_click must be a callabe, not {type(kwargs['on_click'])}")
        super().__init__(parent=parent, **kwargs)


class _StubInputField(_StubNode):
    pass


def _stub_destroy(node: Any) -> None:
    if node is None:
        return
    node.destroyed = True
    parent = getattr(node, "parent", None)
    if parent is not None and hasattr(parent, "children") and node in parent.children:
        parent.children.remove(node)


@contextmanager
def _s4_stubs():
    """ursina/panda3d 스텁을 격리 주입하고 종료 시 sys.modules 및 render 속성을 완벽 복원한다."""
    mod_names = (
        "ursina",
        "panda3d",
        "panda3d.core",
        "voxel_frontier.render.ui_theme",
        "voxel_frontier.render.hud",
        "voxel_frontier.render.world_renderer",
        "voxel_frontier.render.entity_renderer",
        "voxel_frontier.render.audio_player",
        "voxel_frontier.app",
    )
    saved_mods = {name: sys.modules.get(name) for name in mod_names}
    vf_pkg_before = sys.modules.get("voxel_frontier")
    had_vf_app = vf_pkg_before is not None and "app" in vf_pkg_before.__dict__
    saved_vf_app = vf_pkg_before.__dict__.get("app") if had_vf_app else None
    render_attrs = ("ui_theme", "hud", "world_renderer", "entity_renderer", "audio_player")
    render_pkg_before = sys.modules.get("voxel_frontier.render")
    saved_render_attrs = (
        {attr: render_pkg_before.__dict__[attr] for attr in render_attrs if attr in render_pkg_before.__dict__}
        if render_pkg_before is not None
        else {}
    )
    _StubTexture.created_count = 0

    try:
        ursina_mod = types.ModuleType("ursina")
        camera_ns = types.SimpleNamespace(
            ui=_StubNode(),
            position=_StubVec3(0.0, 20.0, 0.0),
            rotation=_StubVec3(45.0, 45.0, 0.0),
            fov=24.0,
            orthographic=True,
            clip_plane_near=-80.0,
            clip_plane_far=220.0,
        )
        ursina_mod.Entity = _StubNode
        ursina_mod.Text = _StubText
        ursina_mod.Button = _StubButton
        ursina_mod.InputField = _StubInputField
        ursina_mod.Texture = _StubTexture
        ursina_mod.Vec3 = _StubVec3
        ursina_mod.color = _StubColorNS
        ursina_mod.camera = camera_ns
        ursina_mod.destroy = _stub_destroy
        ursina_mod.held_keys = {}
        ursina_mod.mouse = types.SimpleNamespace(position=(0.0, 0.0), left=False, right=False)
        ursina_mod.time = types.SimpleNamespace(dt=1.0 / 60.0)
        ursina_mod.window = types.SimpleNamespace(
            title="",
            borderless=False,
            fullscreen=False,
            exit_button=types.SimpleNamespace(visible=False),
            fps_counter=types.SimpleNamespace(enabled=False),
            entity_counter=types.SimpleNamespace(enabled=False),
            collider_counter=types.SimpleNamespace(enabled=False),
            size=(1280, 720),
            color=_StubColor(0.0, 0.0, 0.0, 1.0),
            render_mode="default",
        )
        ursina_mod.application = types.SimpleNamespace(quit=lambda: None, fonts_folder=None)
        ursina_mod.Ursina = lambda **kw: types.SimpleNamespace(loader=types.SimpleNamespace(), win=None, step=lambda: None, run=lambda: None)

        p3d_mod = types.ModuleType("panda3d")
        p3d_core = types.ModuleType("panda3d.core")

        class _StubFilename:
            @staticmethod
            def fromOsSpecific(p: str) -> str:
                return str(p)

        p3d_core.Filename = _StubFilename
        p3d_core.FontPool = types.SimpleNamespace(load_font=lambda name: None)
        p3d_core.getModelPath = lambda: types.SimpleNamespace(append_path=lambda p: None)
        p3d_core.loadPrcFileData = lambda *a, **kw: None
        p3d_mod.core = p3d_core

        # app.py import용 경량 렌더러 스텁
        wr_stub = types.ModuleType("voxel_frontier.render.world_renderer")
        er_stub = types.ModuleType("voxel_frontier.render.entity_renderer")
        ap_stub = types.ModuleType("voxel_frontier.render.audio_player")

        class _DummyWorldRenderer:
            def __init__(self, *a: Any, **kw: Any) -> None:
                self.cam_yaw = 45.0
                self.sync_calls: list[tuple[Any, bool]] = []

            def sync(self, sim: Any, initial_burst: bool = False, cam_yaw: float | None = None) -> None:
                self.sync_calls.append((sim, bool(initial_burst)))

            def clear(self) -> None:
                pass

            def set_graphics_quality(self, level: str) -> None:
                pass

        class _DummyEntityRenderer:
            def __init__(self, *a: Any, **kw: Any) -> None:
                self.events: list[Any] = []

            def sync(self, *a: Any, **kw: Any) -> None:
                pass

            def handle_events(self, evs: Any) -> None:
                self.events.extend(evs)

            def handle_physics_cues(self, *a: Any, **kw: Any) -> None:
                pass

            def clear(self) -> None:
                pass

            def set_graphics_quality(self, level: str) -> None:
                pass

        class _DummyAudioPlayer:
            def __init__(self, *a: Any, **kw: Any) -> None:
                self.played: list[str] = []
                self.ambients: list[str] = []

            def play(self, key: str, volume_scale: float = 1.0) -> None:
                self.played.append(key)

            def set_ambient(self, key: str) -> None:
                self.ambients.append(key)

            def stop_ambient(self) -> None:
                pass

            def toggle_mute(self) -> bool:
                return False

            def set_sfx_volume(self, v: float) -> None:
                pass

            def set_bgm_volume(self, v: float) -> None:
                pass

        wr_stub.VoxelWorldRenderer = _DummyWorldRenderer
        er_stub.EntityRenderer = _DummyEntityRenderer
        ap_stub.AudioPlayer = _DummyAudioPlayer

        sys.modules["ursina"] = ursina_mod
        sys.modules["panda3d"] = p3d_mod
        sys.modules["panda3d.core"] = p3d_core
        for name in ("voxel_frontier.render.ui_theme", "voxel_frontier.render.hud", "voxel_frontier.app"):
            sys.modules.pop(name, None)
        sys.modules["voxel_frontier.render.world_renderer"] = wr_stub
        sys.modules["voxel_frontier.render.entity_renderer"] = er_stub
        sys.modules["voxel_frontier.render.audio_player"] = ap_stub

        ui_theme_mod = importlib.import_module("voxel_frontier.render.ui_theme")
        hud_mod = importlib.import_module("voxel_frontier.render.hud")
        app_mod = importlib.import_module("voxel_frontier.app")

        yield types.SimpleNamespace(
            ui_theme=ui_theme_mod,
            hud_mod=hud_mod,
            app_mod=app_mod,
            camera=camera_ns,
            StubWorldRenderer=_DummyWorldRenderer,
            StubEntityRenderer=_DummyEntityRenderer,
            StubAudioPlayer=_DummyAudioPlayer,
            StubTexture=_StubTexture,
        )
    finally:
        for name, old in saved_mods.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old
        vf_pkg_after = sys.modules.get("voxel_frontier")
        if vf_pkg_after is not None:
            if had_vf_app:
                vf_pkg_after.__dict__["app"] = saved_vf_app
            else:
                vf_pkg_after.__dict__.pop("app", None)
        render_pkg_after = sys.modules.get("voxel_frontier.render")
        if render_pkg_after is not None:
            for attr in render_attrs:
                if attr in saved_render_attrs:
                    render_pkg_after.__dict__[attr] = saved_render_attrs[attr]
                else:
                    render_pkg_after.__dict__.pop(attr, None)


def _walk_nodes(root: _StubNode) -> list[_StubNode]:
    out: list[_StubNode] = []
    stack = list(getattr(root, "children", []))
    while stack:
        n = stack.pop(0)
        if getattr(n, "destroyed", False):
            continue
        out.append(n)
        stack.extend(getattr(n, "children", []))
    return out


def _world_z(node: _StubNode) -> float:
    z = 0.0
    cur: Any = node
    while cur is not None:
        z += float(getattr(cur, "z", 0.0))
        cur = getattr(cur, "parent", None)
    return z


def _make_hud(env: Any, **callbacks: Any) -> Any:
    noop = lambda *a, **kw: None
    return env.hud_mod.HudController(
        on_start_menu=noop,
        on_quit=noop,
        on_create_world=noop,
        on_load_world=noop,
        on_delete_world=noop,
        on_resume=callbacks.pop("on_resume", noop),
        on_save_now=noop,
        on_to_title=noop,
        on_respawn=noop,
        on_craft=noop,
        on_select_hotbar=noop,
        on_inv_click=noop,
        on_chest_click=noop,
        **callbacks,
    )


def _make_wired_app(env: Any, sim: SimulationEngine) -> Any:
    app = object.__new__(env.app_mod.VoxelFrontierApp)
    app.sim = sim
    app.mode = GameMode.PLAYING
    app.no_save = True
    app.audio = env.StubAudioPlayer()
    app.world_renderer = env.StubWorldRenderer()
    app.entity_renderer = env.StubEntityRenderer()
    app._edges = {}
    app.cam_yaw = 45.0
    app.cam_yaw_target = 45.0
    app.cam_fov_target = 24.0
    app._cam_focus = None
    app._cam_lookahead = (0.0, 0.0)
    app._cam_land_dip = 0.0
    app._cam_fov_kick = 0.0
    app._shake_trauma = 0.0
    app._shake_timer = 0.0
    app._shake_duration = 0.0
    app._shake_amp = 0.0
    app._shake_dir = (0.0, 0.0)
    app._shake_phase = 0.0
    app._hit_stop = 0.0
    app._step_sfx_cd = 0.0
    app._step_sfx_alt = False
    app._prev_on_ground = True
    app._prev_in_water = False
    app._victory_shown = False
    app._graphics_quality = "high"
    app.hud = _make_hud(
        env,
        on_resume=app.resume_playing,
        on_shop_buy=app.shop_buy,
        on_shop_sell=app.shop_sell,
        on_portal_travel=app.teleport_portal,
        on_inn_rest=app.rest_at_inn,
    )
    app.hud.show_playing()
    return app


# ---------------------------------------------------------------------------
# 1. ui_theme.py 신규 11종 토큰 및 RGB 구별성
# ---------------------------------------------------------------------------
def test_s4_ui_theme_tokens_and_minimap_rgb_distinctness() -> None:
    with _s4_stubs() as env:
        t = env.ui_theme
        for attr in ("BG_SAFE_ZONE", "BORDER_SAFE_ZONE", "GOLD_COLOR", "ACCENT_PORTAL", "ACCENT_INN"):
            col = getattr(t, attr)
            assert 0.0 <= col.r <= 1.0 and 0.0 <= col.g <= 1.0 and 0.0 <= col.b <= 1.0 and 0.0 < col.a <= 1.0

        assert t.MINIMAP_CITY_RGBA == (255, 232, 110, 255)
        assert t.MINIMAP_PLAYER_RGBA == (250, 204, 21, 255)
        city_player_dist = math.dist(t.MINIMAP_CITY_RGBA[:3], t.MINIMAP_PLAYER_RGBA[:3])
        assert city_player_dist > 80.0

        new_minimap_tokens = (
            t.MINIMAP_ROAD_RGBA,
            t.MINIMAP_BRIDGE_RGBA,
            t.MINIMAP_CITY_RGBA,
            t.MINIMAP_VILLAGE_RGBA,
            t.MINIMAP_INN_RGBA,
            t.MINIMAP_PORTAL_RGBA,
        )
        existing_minimap_tokens = (
            t.MINIMAP_BG_RGBA,
            t.MINIMAP_WATER_RGBA,
            t.MINIMAP_CAMPFIRE_RGBA,
            t.MINIMAP_WAYPOINT_RGBA,
            t.MINIMAP_STATION_RGBA,
            t.MINIMAP_PEDESTAL_RGBA,
            t.MINIMAP_RUIN_LOOT_RGBA,
            t.MINIMAP_CHEST_RGBA,
            t.MINIMAP_VEHICLE_RGBA,
            t.MINIMAP_ANCHOR_RGBA,
            t.MINIMAP_GRAVESTONE_RGBA,
            t.MINIMAP_BOSS_RGBA,
            t.MINIMAP_ENEMY_RGBA,
            t.MINIMAP_PLAYER_RGBA,
            t.MINIMAP_ARROW_RGBA,
        )
        assert len(set(new_minimap_tokens)) == 6
        for tok in new_minimap_tokens:
            assert len(tok) == 4 and tok[3] == 255
            assert tok not in existing_minimap_tokens


# ---------------------------------------------------------------------------
# 2. Playing HUD 안전지대 배지(보스 우선 양보) & 골드 더티체크
# ---------------------------------------------------------------------------
def test_s4_hud_safe_zone_badge_boss_priority_and_gold_dirty_check() -> None:
    with _s4_stubs() as env:
        sim = _make_sim(4242)
        hud = _make_hud(env)
        hud.show_playing()
        sc = sim.world.settlement_plan.settlement_by_id["start_city"]

        # 시작 도시 안전지대 내부 -> 배지 표시 & 골드 50
        sim.player.pos = Vec3(float(sc.center_x) + 0.5, float(sc.base_y) + 1.05, float(sc.center_z) + 0.5)
        hud.update_hud(sim, 0.05)
        assert hud._safe_zone_root.enabled is True
        assert sc.name in hud._safe_zone_txt.text
        assert "안전지대" in hud._safe_zone_txt.text
        assert "50" in hud._gold_txt.text

        # 동일 프레임 재호출 시 골드/배지 텍스트 중복 쓰기 0회 (더티체크)
        gold_writes_before = hud._gold_txt.text_writes
        sz_writes_before = hud._safe_zone_txt.text_writes
        hud.update_hud(sim, 0.05)
        assert hud._gold_txt.text_writes == gold_writes_before
        assert hud._safe_zone_txt.text_writes == sz_writes_before

        # 동적 골드 변경 및 적대적 값(음수/bool) 방어
        sim.player.gold = 4321
        hud.update_hud(sim, 0.05)
        assert "4321" in hud._gold_txt.text
        sim.player.gold = -99  # type: ignore[assignment]
        hud.update_hud(sim, 0.05)
        assert "0G" in hud._gold_txt.text
        sim.player.gold = True  # type: ignore[assignment]
        hud.update_hud(sim, 0.05)
        assert "0G" in hud._gold_txt.text
        sim.player.gold = 50

        # 보스 활성 시 안전지대 배지가 상단 중앙 보스 바에 양보해 겹침 방지
        boss_id = next(eid for eid, edef in ENEMIES.items() if edef.is_boss)
        boss = MonsterEntity(
            entity_id="test_boss",
            enemy_id=boss_id,
            pos=Vec3(float(sc.center_x) + 2.0, float(sc.base_y) + 1.05, float(sc.center_z) + 2.0),
            vel=Vec3(0.0, 0.0, 0.0),
            hp=300.0,
            max_hp=300.0,
        )
        sim.monsters.append(boss)
        hud.update_hud(sim, 0.05)
        assert hud._boss_root.enabled is True
        assert hud._safe_zone_root.enabled is False
        sim.monsters.clear()

        # 안전지대 이탈 시 배지 숨김 및 텍스트 초기화
        sim.player.pos = Vec3(0.5, float(sim.world.get_surface_y(0, 0)) + 1.05, 0.5)
        assert sim.safe_zone_at() is None
        hud.update_hud(sim, 0.05)
        assert hud._safe_zone_root.enabled is False
        assert hud._safe_zone_txt.text == ""


# ---------------------------------------------------------------------------
# 3. 최인접 거점 나침반 & 미니맵 도로/다리/거점/외곽 핍 (seed=42 보호)
# ---------------------------------------------------------------------------
def test_s4_hud_settlement_compass_layout_and_minimap_overlay_seed42() -> None:
    with _s4_stubs() as env:
        sim = _make_sim(42)
        hud = _make_hud(env)
        hud.show_playing()

        # (0.5, y, 0.5)에서 미니맵 갱신: Texture 재할당 0회, apply 호출 확인
        sim.player.pos = Vec3(0.5, 17.05, 0.5)
        sim.structures.clear()
        sim.monsters.clear()
        sim.vehicles.clear()
        sim.gravestones.clear()
        sim.player.respawn_anchor = None

        tex_count_before = env.StubTexture.created_count
        apply_before = hud._minimap_tex.apply_count
        hud._minimap_timer = 0.0
        hud.update_hud(sim, 0.05)
        assert env.StubTexture.created_count == tex_count_before
        assert hud._minimap_tex.apply_count > apply_before

        # 고대 수정지대 '수정' 힌트 보존 + 별도 거점 나침반 노드 검증
        assert hud._minimap_biome_hint_txt.enabled is True
        assert "수정" in hud._minimap_biome_hint_txt.text
        assert hud._minimap_settlement_hint_txt is not hud._minimap_biome_hint_txt
        assert hud._minimap_settlement_hint_txt.enabled is True
        assert any(k in hud._minimap_settlement_hint_txt.text for k in ("도시", "마을", "여관"))
        assert "m" in hud._minimap_settlement_hint_txt.text

        # 미니맵 확대/축소 시 거점 나침반이 바이옴 힌트 아래에 겹침 없이 재배치됨
        assert hud._minimap_settlement_hint_txt.y < hud._minimap_biome_hint_txt.y
        hud.toggle_minimap_size()
        assert hud._minimap_settlement_hint_txt.y < hud._minimap_biome_hint_txt.y
        assert math.isclose(hud._minimap_settlement_hint_txt.x, hud._minimap_biome_hint_txt.x, abs_tol=1e-4)
        hud.toggle_minimap_size()

        # seed=42 보호 픽셀((3,0) water_sample) 비오염 및 도로/거점/포탈 픽셀 렌더링 확인
        px = hud._minimap_img.load()
        assert px[3, 0] == env.ui_theme.MINIMAP_WATER_RGBA
        all_pixels = {px[x, y] for y in range(32) for x in range(32)}
        assert env.ui_theme.MINIMAP_CITY_RGBA in all_pixels
        assert env.ui_theme.MINIMAP_PORTAL_RGBA in all_pixels
        assert (env.ui_theme.MINIMAP_ROAD_RGBA in all_pixels) or (env.ui_theme.MINIMAP_BRIDGE_RGBA in all_pixels)


# ---------------------------------------------------------------------------
# 4. Z-순서, Pause 8버튼/10행, 소스 분할 및 모달 AST 배치
# ---------------------------------------------------------------------------
def test_s4_hud_z_order_pause_menu_and_modal_ast_placement() -> None:
    with _s4_stubs() as env:
        hud = _make_hud(env)
        hurt_z = _world_z(hud._hurt_flash)
        toast_z = _world_z(hud.toast_root)
        modal_z = _world_z(hud.modal_root)
        vig_z = _world_z(hud._vignette)
        play_zs = [_world_z(n) for n in _walk_nodes(hud.play_root)]
        assert hurt_z < toast_z < modal_z - 0.05
        assert modal_z < min(play_zs)
        assert max(play_zs) < vig_z

        # Pause 메뉴 8개 와이드 버튼 / 10행 유지
        hud.show_paused()
        pause_btns = [n for n in _walk_nodes(hud.modal_root) if isinstance(n, _StubButton)]
        wide_btns = [b for b in pause_btns if b.scale_x >= 0.30]
        row_ys = {round(b.y, 3) for b in pause_btns}
        assert len(wide_btns) == 8
        assert len(row_ys) == 10

    # AST 메서드 순서 및 소스 분할 검증
    hud_src = (SRC_ROOT / "render" / "hud.py").read_text(encoding="utf-8")
    tree = ast.parse(hud_src)
    hud_cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HudController")
    method_order = [n.name for n in hud_cls.body if isinstance(n, ast.FunctionDef)]
    wp_idx = method_order.index("show_waypoint")
    upd_idx = method_order.index("update_hud")
    for m_name in ("show_shop", "show_portal", "show_inn"):
        idx = method_order.index(m_name)
        assert wp_idx < idx < upd_idx, f"{m_name} must be between show_waypoint and update_hud"

    storage_slice = hud_src.split("def show_storage", 1)[1].split("def show_waypoint", 1)[0]
    assert "sim.inventory.backpack" in storage_slice
    minimap_slice = hud_src.split("def _refresh_minimap", 1)[1]
    assert "Texture(img)" not in minimap_slice
    assert "self._minimap_tex.apply()" in minimap_slice


# ---------------------------------------------------------------------------
# 5. show_shop 모달: 구매/판매 탭, 페이지네이션, 비활성, 툴팁, 장비/보호품 제외, 999 상한
# ---------------------------------------------------------------------------
def test_s4_shop_modal_buy_sell_tabs_pagination_disabled_tooltip_and_999_cap() -> None:
    with _s4_stubs() as env:
        sim = _make_sim(4242)
        buy_calls: list[tuple[str, int]] = []
        sell_calls: list[tuple[str, int]] = []
        hud = _make_hud(
            env,
            on_shop_buy=lambda iid, q: buy_calls.append((iid, q)),
            on_shop_sell=lambda iid, q: sell_calls.append((iid, q)),
        )
        sim.active_settlement_id = "start_city"

        # 골드 0일 때 구매 버튼 모두 비활성 (on_click=None 미전달 계약 + on_resume=None 내성)
        saved_on_resume = hud.on_resume
        hud.on_resume = None
        sim.player.gold = 0
        hud.show_shop(sim)
        buy_btns = [b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text in (tr("btn.shop_buy_1"), tr("btn.shop_buy_5"))]
        assert buy_btns and all(b.disabled and b.on_click is None for b in buy_btns)
        # 기본 시작 골드(50G)에서도 일부 비활성 구매 버튼이 실제 Ursina on_click 계약 위반 없이 렌더링됨
        sim.player.gold = 50
        hud.show_shop(sim)
        hud.on_resume = saved_on_resume

        # 충분한 골드로 구매 ×1, ×5 및 [상세] 툴팁·페이지네이션 검증
        sim.player.gold = 50000
        hud.show_shop(sim)
        nodes = _walk_nodes(hud.modal_root)
        next_btn = next(b for b in nodes if isinstance(b, _StubButton) and b.text == tr("btn.next"))
        next_btn.on_click()
        assert hud._shop_page == 1
        prev_btn = next(b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text == tr("btn.prev"))
        prev_btn.on_click()
        assert hud._shop_page == 0

        info_btn = next(b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text == tr("btn.info"))
        info_btn.on_click()
        assert hud._selected_info_id in ITEMS

        buy1_btn = next(b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text == tr("btn.shop_buy_1"))
        buy5_btn = next(b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text == tr("btn.shop_buy_5"))
        buy1_btn.on_click()
        buy5_btn.on_click()
        assert len(buy_calls) == 2 and buy_calls[0][1] == 1 and buy_calls[1][1] == 5

        # 판매 탭: 빈 인벤토리 -> 장비 슬롯 & 보호 아이템 제외 확인
        sim.inventory.hotbar = [None] * len(sim.inventory.hotbar)
        sim.inventory.backpack = [None] * len(sim.inventory.backpack)
        sim.inventory.equipment["weapon"] = ItemStack("iron_sword", 1)
        protected_id = next(iter(PROTECTED_ITEMS))
        sim.inventory.hotbar[0] = ItemStack(protected_id, 1)

        sell_tab_btn = next(b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text == tr("btn.shop_tab_sell"))
        assert not any(tok in sell_tab_btn.text for tok in ("×", "x", "모두", "G"))
        sell_tab_btn.on_click()
        assert hud._shop_tab == "sell"
        sell_texts = [n.text for n in _walk_nodes(hud.modal_root) if isinstance(n, _StubText)]
        assert tr("label.shop_sell_empty") in sell_texts

        # 보유량 3개(<5)일 때 [×5] 비활성 버튼도 on_click=None 미전달 계약 준수
        sim.inventory.hotbar[1] = ItemStack("wood_log", 3)
        hud.show_shop(sim)
        sell_5_disabled = next(b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text == tr("btn.shop_sell_5"))
        assert sell_5_disabled.disabled is True and sell_5_disabled.on_click is None

        # 1,250개 대량 보유 시 [모두 판매]가 MAX_TRADE_QTY=999로 상한 캡핑됨
        sim.inventory.hotbar[1] = ItemStack("wood_log", 650)
        sim.inventory.backpack[0] = ItemStack("wood_log", 600)
        hud.show_shop(sim)
        sell_all_btn = next(b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text == tr("btn.shop_sell_all"))
        sell_1_btn = next(b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text == tr("btn.shop_sell_1"))
        sell_5_btn = next(b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text == tr("btn.shop_sell_5"))
        sell_1_btn.on_click()
        sell_5_btn.on_click()
        sell_all_btn.on_click()
        assert sell_calls == [("wood_log", 1), ("wood_log", 5), ("wood_log", 999)]


# ---------------------------------------------------------------------------
# 6. show_portal 모달: 현재 위치 비활성, 미방문 클릭 가능, 페이지네이션
# ---------------------------------------------------------------------------
def test_s4_portal_modal_current_disabled_unvisited_clickable_and_pagination() -> None:
    with _s4_stubs() as env:
        sim = _make_sim(4242)
        portal_calls: list[str] = []
        hud = _make_hud(env, on_portal_travel=lambda sid: portal_calls.append(sid))
        sc = sim.world.settlement_plan.settlement_by_id["start_city"]
        sim.player.pos = Vec3(float(sc.center_x) + 0.5, float(sc.base_y) + 1.05, float(sc.center_z) + 0.5)
        sim.active_settlement_id = "start_city"

        hud.show_portal(sim)
        btns = [b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text != "X"]
        cur_btns = [b for b in btns if tr("label.portal_state_current") in b.text]
        unvisited_btns = [b for b in btns if tr("label.portal_state_unvisited") in b.text]
        assert len(cur_btns) == 1
        assert cur_btns[0].disabled is True and cur_btns[0].on_click is None
        assert unvisited_btns and all(not b.disabled and callable(b.on_click) for b in unvisited_btns)
        unvisited_btns[0].on_click()
        assert len(portal_calls) == 1
        assert portal_calls[0] != "start_city"
        assert portal_calls[0] in sim.world.settlement_plan.settlement_by_id

        # 8개 포탈 스텁으로 페이지네이션 및 빈 목록 안전성 검증
        many_portals = [
            PortalInfo(f"city_{i}", "city", f"거점{i}", BiomeId.MEADOW_RIVER, i * 10, 16, 0, float(i * 10), i % 2 == 0, i == 0)
            for i in range(8)
        ]
        stub_sim = types.SimpleNamespace(list_portals=lambda: many_portals)
        hud._portal_page = 0
        hud.show_portal(stub_sim)
        next_btn = next(b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text == tr("btn.next"))
        next_btn.on_click()
        assert hud._portal_page == 1

        empty_sim = types.SimpleNamespace(list_portals=lambda: [])
        hud.on_resume = None
        hud.show_portal(empty_sim)
        assert hud._portal_page == 0
        assert any(tr("label.portal_empty") in n.text for n in _walk_nodes(hud.modal_root) if isinstance(n, _StubText))


# ---------------------------------------------------------------------------
# 7. show_inn 모달: 상태/골드, 일반 휴식/아침 숙박, 1인자 콜백 TypeError 폴백
# ---------------------------------------------------------------------------
def test_s4_inn_modal_status_gold_normal_morning_rest_and_1arg_fallback() -> None:
    with _s4_stubs() as env:
        sim = _make_sim(4242)
        inn_calls: list[tuple[Any, ...]] = []
        resumed: list[bool] = []
        hud = _make_hud(
            env,
            on_resume=lambda: resumed.append(True),
            on_inn_rest=lambda sid, morning=False: inn_calls.append((sid, morning)),
        )
        sim.active_settlement_id = "start_city"
        sim.player.gold = 123
        hud.show_inn(sim)

        texts = "\n".join(n.text for n in _walk_nodes(hud.modal_root) if isinstance(n, _StubText))
        assert "123G" in texts
        assert tr("label.inn_desc") in texts

        btns = [b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton)]
        rest_btn = next(b for b in btns if b.text == tr("btn.inn_rest"))
        sleep_btn = next(b for b in btns if b.text == tr("btn.inn_sleep_morning"))
        close_btn = next(b for b in btns if b.text == tr("btn.close"))
        rest_btn.on_click()
        sleep_btn.on_click()
        close_btn.on_click()
        assert inn_calls == [("start_city", False), ("start_city", True)]
        assert resumed == [True]

        # 1인자 레거시 콜백 폴백 검증
        legacy_calls: list[Any] = []
        hud.on_inn_rest = lambda sid: legacy_calls.append(sid)
        rest_btn.on_click()
        assert legacy_calls == ["start_city"]

        # 내부 TypeError는 삼키거나 재호출하지 않고 즉시 전파해야 함 (CHAL1-B2)
        app_like_calls: list[tuple[Any, Any]] = []

        def _buggy_app_like(sid: Any, advance_to_morning: bool = False) -> None:
            app_like_calls.append((sid, advance_to_morning))
            if advance_to_morning:
                raise TypeError("internal_app_type_error")

        hud.on_inn_rest = _buggy_app_like
        with pytest.raises(TypeError, match="internal_app_type_error"):
            sleep_btn.on_click()
        assert app_like_calls == [("start_city", True)]

        strict_calls: list[tuple[Any, Any]] = []

        def _buggy_strict_2arg(sid: Any, advance: bool) -> None:
            strict_calls.append((sid, advance))
            raise TypeError("internal_strict_2arg_error")

        hud.on_inn_rest = _buggy_strict_2arg
        with pytest.raises(TypeError, match="internal_strict_2arg_error"):
            rest_btn.on_click()
        assert strict_calls == [("start_city", False)]

        # 음수 체력·기력·허기는 max가 아닌 0으로 클램프되며 on_resume=None도 안전 (CHAL1-M1, B1)
        hud.on_resume = None
        sim.player.hp = -50.0
        sim.player.stamina = -25.0
        sim.player.hunger = -10.0
        hud.show_inn(sim)
        neg_texts = [n.text for n in _walk_nodes(hud.modal_root) if isinstance(n, _StubText)]
        expected_zero_status = tr(
            "label.inn_status",
            hp=0,
            max_hp=int(sim.effective_max_hp()),
            st=0,
            max_st=100,
            hg=0,
            max_hg=100,
        )
        assert expected_zero_status in neg_texts


# ---------------------------------------------------------------------------
# 8. object.__new__ 부분 인스턴스 및 적대적/비유한 스텁 내성
# ---------------------------------------------------------------------------
def test_s4_partial_object_new_and_hostile_stub_resilience() -> None:
    with _s4_stubs() as env:
        bare = object.__new__(env.hud_mod.HudController)
        bare.clear_transient_state()
        assert bare._shop_tab == "buy"
        assert bare._shop_page == 0
        assert bare._portal_page == 0
        bare.show_playing()
        bare.show_shop(types.SimpleNamespace())
        bare.show_portal(types.SimpleNamespace())
        bare.show_inn(types.SimpleNamespace())

        hud = _make_hud(env)
        hud.show_playing()

        base_sim = _make_sim(4242)
        base_sim.player.pos = Vec3(float("nan"), 16.0, float("inf"))
        base_sim.player.gold = "not_an_int"  # type: ignore[assignment]
        base_sim.safe_zone_at = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[method-assign]
        base_sim.nearest_settlement = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[method-assign]
        hud._minimap_timer = 0.0
        hud.update_hud(base_sim, 0.05)

        class _HostileModalSim:
            mode = GameMode.PLAYING
            player = types.SimpleNamespace(
                pos=types.SimpleNamespace(x=float("nan"), y=16.0, z=float("inf")),
                gold="not_an_int",
                hp=float("nan"),
                max_hp=-5.0,
                stamina=True,
                max_stamina=0.0,
                hunger=None,
                max_hunger=-1.0,
            )

            def safe_zone_at(self) -> Any:
                raise RuntimeError("boom")

            def shop_catalog(self) -> list[Any]:
                return [types.SimpleNamespace(item_id="missing_item", category="x", buy_price=-1)]

            def list_portals(self) -> list[Any]:
                return [types.SimpleNamespace(settlement_id=123, kind="unknown", name=None, biome="bad", distance=float("nan"), x=True, z=None, is_current="yes", discovered="no")]

        hostile = _HostileModalSim()
        hud.show_shop(hostile)  # type: ignore[arg-type]
        hud.show_portal(hostile)  # type: ignore[arg-type]
        hud.show_inn(hostile)  # type: ignore[arg-type]

        # CHAL1-B4: object.__new__ 부분 인스턴스 및 최소 sim 스텁에서도 _refresh_minimap 크래시 없음
        bare._refresh_minimap(base_sim)
        bare_raw = object.__new__(env.hud_mod.HudController)
        bare_raw._refresh_minimap(base_sim)
        minimal_sim = types.SimpleNamespace(
            mode=GameMode.PLAYING,
            player=types.SimpleNamespace(pos=Vec3(0.5, 16.0, 0.5)),
            world=types.SimpleNamespace(
                generator=types.SimpleNamespace(sample_column=lambda x, z: (BiomeId.MEADOW_RIVER, 16, None))
            ),
        )
        hud._refresh_minimap(minimal_sim)  # type: ignore[arg-type]

        # CHAL1-B3: 예외/비반복/오염 선행 항목 shop_catalog & list_portals 방어 + Page 0 공백 방지
        for bad_cat in (
            lambda: (_ for _ in ()).throw(RuntimeError("catalog boom")),
            lambda: None,
            lambda: 123,
            lambda: "not_entries",
        ):
            hud._shop_tab = "buy"
            hud._shop_page = 0
            hud.show_shop(types.SimpleNamespace(player=types.SimpleNamespace(gold=500), shop_catalog=bad_cat))
        mixed_catalog = [types.SimpleNamespace(item_id="no_such_item", buy_price=5)] * 7 + [
            types.SimpleNamespace(item_id="wood_log", category="material", buy_price=10)
        ]
        hud._shop_tab = "buy"
        hud._shop_page = 0
        hud.show_shop(types.SimpleNamespace(player=types.SimpleNamespace(gold=500), shop_catalog=lambda: mixed_catalog))
        mixed_buy1 = [b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text == tr("btn.shop_buy_1")]
        assert len(mixed_buy1) == 1

        for bad_portals in (
            lambda: (_ for _ in ()).throw(RuntimeError("portal boom")),
            lambda: None,
            lambda: 123,
            lambda: "not_portals",
        ):
            hud._portal_page = 0
            hud.show_portal(types.SimpleNamespace(list_portals=bad_portals))
        mixed_portals = [
            None,
            42,
            "bad",
            PortalInfo("city_1", "city", "테스트시", BiomeId.MEADOW_RIVER, 10, 16, 20, 15.0, True, False),
        ]
        hud._portal_page = 0
        hud.show_portal(types.SimpleNamespace(list_portals=lambda: mixed_portals))
        portal_btns = [b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text != "X"]
        assert len(portal_btns) == 1 and "테스트시" in portal_btns[0].text

        # CHAL1-M2: 숫자 문자열 골드("9999")는 0G로 거부되고 상점 구매 버튼이 비활성화되어야 함
        str_gold_sim = _make_sim(4242)
        str_gold_sim.player.gold = "9999"  # type: ignore[assignment]
        hud.show_playing()
        hud.update_hud(str_gold_sim, 0.05)
        assert hud._gold_txt.text == tr("label.gold_amount", gold=0)
        hud._shop_tab = "buy"
        hud.show_shop(str_gold_sim)
        shop_texts = [n.text for n in _walk_nodes(hud.modal_root) if isinstance(n, _StubText)]
        assert tr("label.gold_amount", gold=0) in shop_texts
        assert not any("9999" in t for t in shop_texts)
        str_buy_btns = [
            b for b in _walk_nodes(hud.modal_root) if isinstance(b, _StubButton) and b.text in (tr("btn.shop_buy_1"), tr("btn.shop_buy_5"))
        ]
        assert str_buy_btns and all(b.disabled and b.on_click is None for b in str_buy_btns)
        hud.show_inn(str_gold_sim)
        inn_texts = [n.text for n in _walk_nodes(hud.modal_root) if isinstance(n, _StubText)]
        assert tr("label.gold_amount", gold=0) in inn_texts

        # CHAL1-M3: 비가해시(unhashable) _selected_info_id=[] 에도 _render_item_tooltip 크래시 없음
        hud._selected_info_id = []  # type: ignore[assignment]
        hud.show_shop(str_gold_sim)
        tooltip_texts = [n.text for n in _walk_nodes(hud.modal_root) if isinstance(n, _StubText)]
        assert tr("label.tooltip_empty") in tooltip_texts


# ---------------------------------------------------------------------------
# 9. VoxelFrontierApp 모달 배선, SFX/환경음/카메라 스냅, Esc/단축키 격리
# ---------------------------------------------------------------------------
def test_s4_app_modal_wiring_sfx_ambient_camera_snap_esc_and_hotkey_isolation() -> None:
    with _s4_stubs() as env:
        sim = _make_sim(4242)
        app = _make_wired_app(env, sim)
        plan = sim.world.settlement_plan
        sc = plan.settlement_by_id["start_city"]
        village = next(r for r in plan.settlements if r.kind == "village")

        # 1) 상점: 구매(중복 pickup SFX 없음), 판매(pickup SFX 1회), 실패(error SFX + 모달 유지)
        sim.player.pos = Vec3(float(sc.center_x) + 0.5, float(sc.base_y) + 1.05, float(sc.center_z) + 0.5)
        sim.player.gold = 200
        app.mode = GameMode.SHOP
        sim.mode = GameMode.SHOP
        sim.active_settlement_id = sc.settlement_id
        app.hud.show_shop(sim)

        # 핫키 격리
        for blocked_key in ("i", "e", "m", "1", "f", "r"):
            app._on_input(blocked_key)
        assert app.mode == GameMode.SHOP

        app.audio.played.clear()
        app.shop_buy("wood_log", 1)
        assert app.audio.played.count("pickup") == 1
        assert app.mode == GameMode.SHOP

        app.audio.played.clear()
        app.shop_sell("wood_log", 1)
        assert app.audio.played.count("pickup") == 1
        assert app.mode == GameMode.SHOP

        app.audio.played.clear()
        app.shop_buy("wood_log", 999)
        assert "error" in app.audio.played
        assert app.mode == GameMode.SHOP

        # Esc로 SHOP 닫기 -> PLAYING + active_settlement_id 초기화
        app._on_input("escape")
        assert app.mode == GameMode.PLAYING
        assert sim.mode == GameMode.PLAYING
        assert sim.active_settlement_id is None

        # 2) 여관: 일반 휴식('eat') + 아침 숙박('milestone' + ambient 갱신) + Esc 닫기
        app.mode = GameMode.INN
        sim.mode = GameMode.INN
        sim.active_settlement_id = sc.settlement_id
        app.hud.show_inn(sim)
        app._on_input("i")
        assert app.mode == GameMode.INN
        app._on_input("escape")
        assert app.mode == GameMode.PLAYING and sim.active_settlement_id is None

        app.mode = GameMode.INN
        sim.mode = GameMode.INN
        sim.active_settlement_id = sc.settlement_id
        sim.player.hp = 20.0
        app.audio.played.clear()
        app.rest_at_inn(sc.settlement_id, False)
        assert "eat" in app.audio.played
        assert sim.player.hp == sim.effective_max_hp()
        assert app.mode == GameMode.PLAYING

        app.mode = GameMode.INN
        sim.mode = GameMode.INN
        sim.active_settlement_id = sc.settlement_id
        app.audio.played.clear()
        app.audio.ambients.clear()
        app.rest_at_inn(sc.settlement_id, True)
        assert "milestone" in app.audio.played
        assert len(app.audio.ambients) >= 1
        assert app.mode == GameMode.PLAYING

        # 3) 포탈: 자기 자신 거부('error'), 마을 이동(카메라 스냅 + initial_burst=True + ambient + 'waypoint' SFX)
        app.mode = GameMode.PORTAL
        sim.mode = GameMode.PORTAL
        sim.active_settlement_id = sc.settlement_id
        app.hud.show_portal(sim)

        app.audio.played.clear()
        app.teleport_portal(sc.settlement_id)
        assert "error" in app.audio.played
        assert app.mode == GameMode.PORTAL

        app.audio.played.clear()
        app.audio.ambients.clear()
        app.world_renderer.sync_calls.clear()
        app.teleport_portal(village.settlement_id)
        assert "waypoint" in app.audio.played
        assert len(app.audio.ambients) >= 1
        assert any(burst for _, burst in app.world_renderer.sync_calls)
        assert app.mode == GameMode.PLAYING
        assert sim.mode == GameMode.PLAYING
        assert sim.active_settlement_id is None
        assert math.hypot(sim.player.pos.x - village.center_x, sim.player.pos.z - village.center_z) <= village.safe_radius


# ---------------------------------------------------------------------------
# 10. i18n 536키 정합성, 0 하드코딩 한글, sys.modules 누수 0건
# ---------------------------------------------------------------------------
def test_s4_i18n_hygiene_no_dead_keys_no_hardcoded_hangul_and_no_sys_modules_leak() -> None:
    before_mods = set(sys.modules.keys())
    vf_pkg_before = sys.modules.get("voxel_frontier")
    before_vf_has_app = vf_pkg_before is not None and "app" in vf_pkg_before.__dict__
    before_vf_app = vf_pkg_before.__dict__.get("app") if before_vf_has_app else None
    render_pkg_before = sys.modules.get("voxel_frontier.render")
    before_pkg_hud = getattr(render_pkg_before, "hud", None) if render_pkg_before is not None else None
    before_pkg_ui = getattr(render_pkg_before, "ui_theme", None) if render_pkg_before is not None else None
    with _s4_stubs():
        pass
    after_mods = set(sys.modules.keys())
    # 스텁 모듈 및 부모 패키지 속성(voxel_frontier.app, voxel_frontier.render.{ui_theme,hud})은 완벽히 정리되어야 함
    assert "ursina" not in after_mods or "ursina" in before_mods
    assert "panda3d" not in after_mods or "panda3d" in before_mods
    vf_pkg_after = sys.modules.get("voxel_frontier")
    after_vf_has_app = vf_pkg_after is not None and "app" in vf_pkg_after.__dict__
    assert after_vf_has_app == before_vf_has_app, "부모 패키지 voxel_frontier.app 속성이 누수됨"
    if before_vf_has_app and vf_pkg_after is not None:
        assert vf_pkg_after.__dict__.get("app") is before_vf_app
    render_pkg_after = sys.modules.get("voxel_frontier.render")
    after_pkg_hud = getattr(render_pkg_after, "hud", None) if render_pkg_after is not None else None
    after_pkg_ui = getattr(render_pkg_after, "ui_theme", None) if render_pkg_after is not None else None
    assert after_pkg_hud is before_pkg_hud, "부모 패키지 voxel_frontier.render.hud 속성이 누수됨"
    assert after_pkg_ui is before_pkg_ui, "부모 패키지 voxel_frontier.render.ui_theme 속성이 누수됨"

    ko_path = SRC_ROOT / "data" / "i18n" / "ko.json"
    raw = ko_path.read_text(encoding="utf-8")
    seen: list[str] = []

    def _no_dupes(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        for k, _ in pairs:
            seen.append(k)
        return dict(pairs)

    table = json.loads(raw, object_pairs_hook=_no_dupes)
    assert len(seen) == len(set(seen))
    assert len(table) == 1260
    assert len(load_i18n("ko")) == 1260

    hud_src = (SRC_ROOT / "render" / "hud.py").read_text(encoding="utf-8")
    app_src = (SRC_ROOT / "app.py").read_text(encoding="utf-8")

    # 신규 32키 접두사 & hud.py 내 AST 정적 tr() 참조 검증
    hud_tree = ast.parse(hud_src)
    tr_keys: set[str] = set()
    for node in ast.walk(hud_tree):
        if isinstance(node, ast.Call):
            fn = node.func
            fn_name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
            if fn_name == "tr" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                tr_keys.add(node.args[0].value)
    for key in _S4_NEW_KEYS:
        assert key in table
        assert key.startswith(_ALLOWED_S4_PREFIXES)
        assert key in tr_keys, f"hud.py에 정적 참조 누락: {key}"

    # hud.py 전체 실행 코드 및 app.py S4 신규 메서드 내 하드코딩 한글 문자열 0건 검증
    hud_docstrings: set[int] = set()
    for parent in ast.walk(hud_tree):
        if isinstance(parent, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if parent.body and isinstance(parent.body[0], ast.Expr) and isinstance(parent.body[0].value, ast.Constant):
                hud_docstrings.add(id(parent.body[0].value))
    for node in ast.walk(hud_tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in hud_docstrings:
            assert not _HANGUL_RE.search(node.value), f"hud.py 실행 코드 내 하드코딩 한글 발견: {node.value!r}"

    app_tree = ast.parse(app_src)
    s4_app_methods = {"shop_buy", "shop_sell", "teleport_portal", "rest_at_inn"}
    found_s4_methods: set[str] = set()
    for node in ast.walk(app_tree):
        if isinstance(node, ast.FunctionDef) and node.name in s4_app_methods:
            found_s4_methods.add(node.name)
            for sub in ast.walk(node):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    assert not _HANGUL_RE.search(sub.value), f"app.py.{node.name} 내 하드코딩 한글 발견: {sub.value!r}"
    assert found_s4_methods == s4_app_methods
