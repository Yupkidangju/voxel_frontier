"""Final Milestone F18 Tier 5 그래픽·물리 적대적 경계 강화 회귀 테스트.

`tests.e2e`에 의존하지 않는 독립 테스트로, Phase 2 White-Box Challenger 1·2가
식별한 14건의 물리·시뮬레이션·영속성·셰이더·렌더러·HUD·앱 브리지 결함을 영구 고정한다.
"""

from __future__ import annotations

from contextlib import contextmanager
import importlib
import json
import math
from pathlib import Path
import sys
import types
from typing import Any

import pytest

from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.math_utils import normalize_2d
from voxel_frontier.core.types import (
    CURRENT_SCHEMA_VERSION,
    BlockId,
    GameMode,
    InputState,
    ItemStack,
    PhysicsCue,
    StructureInstance,
    Vec3,
    WORLD_HEIGHT,
    WorldMeta,
)
from voxel_frontier.game import bosses, combat, defense, lifestyle, transport
from voxel_frontier.game.entities import CropState, MonsterEntity, ProjectileEntity, VehicleEntity
from voxel_frontier.game.save_store import SaveStore
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.mesher import build_chunk_mesh


def _make_meta(slot_id: str = "t5_slot", seed: int = 4242) -> WorldMeta:
    now = "2026-12-25T00:00:00+00:00"
    return WorldMeta(CURRENT_SCHEMA_VERSION, slot_id, "Tier5World", seed, now, now, 1, 0.25, 0.0)


def _make_sim(seed: int = 4242, slot_id: str = "t5_slot") -> SimulationEngine:
    sim = SimulationEngine(_make_meta(slot_id=slot_id, seed=seed), None)
    sim.mode = GameMode.PLAYING
    return sim


def _is_finite_vec(v: Vec3) -> bool:
    return math.isfinite(v.x) and math.isfinite(v.y) and math.isfinite(v.z)


# ---------------------------------------------------------------------------
# 자급자족 스텁 컨텍스트 (sys.modules 및 패키지 속성 무누수 보장)
# ---------------------------------------------------------------------------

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
    def rgb32(r: int, g: int, b: int) -> _StubColor:
        return _StubColor(r / 255.0, g / 255.0, b / 255.0, 1.0)

    @staticmethod
    def rgba32(r: int, g: int, b: int, a: int = 255) -> _StubColor:
        return _StubColor(r / 255.0, g / 255.0, b / 255.0, a / 255.0)


class _MinEntity:
    """setTransparency/setDepthWrite/setShaderInput이 없는 초경량 스텁 Entity."""

    live_registry: list[_MinEntity] = []

    def __init__(self, **kwargs: Any) -> None:
        self.parent = kwargs.get("parent")
        self.children: list[_MinEntity] = []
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
        self.rotation_x = float(kwargs.get("rotation_x", 0.0))
        self.rotation_y = float(kwargs.get("rotation_y", 0.0))
        self.rotation_z = float(kwargs.get("rotation_z", 0.0))
        self.x = 0.0
        self.y = 0.0
        self.z = 0.0
        pos = kwargs.get("position", (0.0, 0.0, 0.0))
        self.position = pos
        sc = kwargs.get("scale", (1.0, 1.0, 1.0))
        self.scale = sc
        if self.parent is not None and hasattr(self.parent, "children"):
            self.parent.children.append(self)
        type(self).live_registry.append(self)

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

    @property
    def scale(self) -> _StubVec3:
        return _StubVec3(self.scale_x, self.scale_y, self.scale_z)

    @scale.setter
    def scale(self, val: Any) -> None:
        if isinstance(val, _StubVec3):
            self.scale_x, self.scale_y, self.scale_z = val.x, val.y, val.z
        elif isinstance(val, (int, float)):
            self.scale_x = self.scale_y = self.scale_z = float(val)
        elif isinstance(val, (tuple, list)):
            self.scale_x = float(val[0]) if len(val) > 0 else 1.0
            self.scale_y = float(val[1]) if len(val) > 1 else 1.0
            self.scale_z = float(val[2]) if len(val) > 2 else 1.0

    def look_at(self, _target: Any) -> None:
        pass

    def create_background(self, **_kwargs: Any) -> None:
        self.background = _MinEntity(parent=self)


class _RichEntity(_MinEntity):
    """setShaderInput/setTransparency/setDepthWrite를 기록하는 전체 스텁 Entity."""

    def __init__(self, **kwargs: Any) -> None:
        self.shader_inputs: dict[str, Any] = {}
        self.transparent = False
        super().__init__(**kwargs)

    def setShaderInput(self, name: str, val: Any) -> None:
        self.shader_inputs[name] = val

    def setTransparency(self, flag: Any) -> None:
        self.transparent = bool(flag)

    def setDepthWrite(self, _flag: Any, *_args: Any) -> None:
        pass

    def setAttrib(self, _attrib: Any, *_args: Any) -> None:
        pass


class _StubTexture:
    def __init__(self, img: Any = None) -> None:
        self._cached_image = img
        self.filtering = None

    def apply(self) -> None:
        pass


class _StubFilename:
    def __init__(self, raw: str) -> None:
        self.raw = raw

    @classmethod
    def fromOsSpecific(cls, path_str: str) -> _StubFilename:
        return cls(path_str)


def _destroy_entity(ent: Any) -> None:
    if ent is None or getattr(ent, "destroyed", False):
        return
    ent.destroyed = True
    for ch in list(getattr(ent, "children", ())):
        _destroy_entity(ch)
    if hasattr(ent, "children"):
        ent.children.clear()
    parent = getattr(ent, "parent", None)
    if parent is not None and hasattr(parent, "children"):
        try:
            parent.children.remove(ent)
        except ValueError:
            pass
    try:
        _MinEntity.live_registry.remove(ent)
    except ValueError:
        pass


@contextmanager
def _isolated_render_env(*, minimal: bool = False):
    """ursina/panda3d 스텁을 격리 주입하고 종료 시 sys.modules·패키지 속성을 완전 복원한다."""
    import voxel_frontier
    import voxel_frontier.render as vf_render

    _MinEntity.live_registry.clear()
    tracked_mods = (
        "ursina",
        "panda3d",
        "panda3d.core",
        "voxel_frontier.render.shaders",
        "voxel_frontier.render.mesh_builders",
        "voxel_frontier.render.vfx",
        "voxel_frontier.render.world_renderer",
        "voxel_frontier.render.entity_renderer",
        "voxel_frontier.render.hud",
        "voxel_frontier.render.ui_theme",
        "voxel_frontier.render.audio_player",
        "voxel_frontier.app",
    )
    saved_mods = {name: sys.modules.get(name) for name in tracked_mods}
    render_attrs = ("shaders", "mesh_builders", "vfx", "world_renderer", "entity_renderer", "hud", "ui_theme", "audio_player")
    saved_render_attrs = {k: vf_render.__dict__.get(k) for k in render_attrs}
    had_render_attrs = {k: (k in vf_render.__dict__) for k in render_attrs}
    had_app_attr = "app" in voxel_frontier.__dict__
    saved_app_attr = voxel_frontier.__dict__.get("app")

    ent_cls = _MinEntity if minimal else _RichEntity

    class _StubLight(ent_cls):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            if not minimal:
                self._light = types.SimpleNamespace(setAttenuation=lambda _v: None)

    stub_ursina = types.ModuleType("ursina")
    stub_ursina.Entity = ent_cls
    stub_ursina.Button = ent_cls
    stub_ursina.Text = ent_cls
    stub_ursina.InputField = ent_cls
    stub_ursina.DirectionalLight = _StubLight
    stub_ursina.AmbientLight = _StubLight
    stub_ursina.PointLight = _StubLight
    stub_ursina.Vec3 = _StubVec3
    stub_ursina.Mesh = lambda **kw: types.SimpleNamespace(**kw)
    stub_ursina.Texture = _StubTexture
    stub_ursina.color = _StubColorNS
    stub_ursina.destroy = _destroy_entity
    stub_ursina.scene = types.SimpleNamespace(fog_color=None, fog_density=None)
    stub_ursina.window = types.SimpleNamespace(
        color=None,
        title="",
        borderless=False,
        fullscreen=False,
        exit_button=types.SimpleNamespace(visible=False),
        fps_counter=types.SimpleNamespace(enabled=False),
        size=(1280, 720),
        aspect_ratio=1280 / 720,
    )
    stub_ursina.camera = types.SimpleNamespace(
        orthographic=True,
        fov=22.0,
        position=_StubVec3(0.0, 20.0, 0.0),
        rotation=_StubVec3(38.0, 45.0, 0.0),
        right=_StubVec3(1.0, 0.0, 0.0),
        up=_StubVec3(0.0, 1.0, 0.0),
        forward=_StubVec3(0.0, -0.6, 0.8),
        ui=_RichEntity(),
        look_at=lambda *_a, **_kw: None,
    )
    stub_ursina.mouse = types.SimpleNamespace(
        x=0.0, y=0.0, left=False, right=False, position=_StubVec3(0.0, 0.0, 0.0)
    )
    stub_ursina.held_keys = {}
    stub_ursina.time = types.SimpleNamespace(dt=1.0 / 60.0)
    stub_ursina.application = types.SimpleNamespace(quit=lambda: None, fonts_folder=Path("/tmp"))
    stub_ursina.Audio = lambda *a, **kw: types.SimpleNamespace(
        volume=1.0, playing=False, play=lambda: None, stop=lambda: None, pitch=1.0
    )
    stub_ursina.Ursina = lambda **kw: types.SimpleNamespace(
        loader=types.SimpleNamespace(loadTexture=lambda _p: _StubTexture()),
        win=types.SimpleNamespace(saveScreenshot=lambda _fn: True),
        run=lambda: None,
    )
    if not minimal:
        stub_ursina.Shader = lambda **kw: types.SimpleNamespace(**kw)

    stub_panda = types.ModuleType("panda3d")
    stub_panda_core = types.ModuleType("panda3d.core")
    stub_panda_core.Filename = _StubFilename
    stub_panda_core.FontPool = types.SimpleNamespace(loadFont=lambda _p: None)
    stub_panda_core.getModelPath = lambda: types.SimpleNamespace(appendDirectory=lambda _d: None)
    if not minimal:
        stub_panda_core.LVecBase3 = lambda x, y, z: (float(x), float(y), float(z))
        stub_panda_core.LVecBase4 = lambda x, y, z, w: (float(x), float(y), float(z), float(w))
        stub_panda_core.TransparencyAttrib = types.SimpleNamespace(M_alpha=1)
        stub_panda_core.ColorBlendAttrib = types.SimpleNamespace(
            M_add=1, O_incoming_alpha=2, O_one=3, make=lambda *a: ("blend", a)
        )
    stub_panda.core = stub_panda_core

    try:
        for name in tracked_mods:
            sys.modules.pop(name, None)
        for k in render_attrs:
            vf_render.__dict__.pop(k, None)
        voxel_frontier.__dict__.pop("app", None)
        sys.modules["ursina"] = stub_ursina
        sys.modules["panda3d"] = stub_panda
        sys.modules["panda3d.core"] = stub_panda_core
        yield stub_ursina
    finally:
        _MinEntity.live_registry.clear()
        for name in tracked_mods:
            prev = saved_mods[name]
            if prev is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prev
        for k in render_attrs:
            if had_render_attrs[k]:
                vf_render.__dict__[k] = saved_render_attrs[k]
            else:
                vf_render.__dict__.pop(k, None)
        if had_app_attr:
            voxel_frontier.__dict__["app"] = saved_app_attr
        else:
            voxel_frontier.__dict__.pop("app", None)


# ===========================================================================
# 1. 물리 · 시뮬레이션 · 영속성 Tier 5 회귀 테스트 (Challenger 1 Findings 1~10)
# ===========================================================================

def test_t5_mounted_corrupted_vehicle_pos_fail_closed() -> None:
    """Finding 1: 탑승 중인 탈것의 좌표가 NaN/Inf/>1e7로 오염돼도 강제 하차·안전 좌표를 유지한다."""
    for bad_x in (float("nan"), float("inf"), float("-inf"), 1e9):
        sim = _make_sim()
        sim.vehicles["v_bad"] = VehicleEntity("v_bad", "minecart", Vec3(bad_x, 18.0, 0.5))
        sim.player.riding_vehicle_id = "v_bad"
        sim.step(0.05, InputState(move_forward=1.0))
        assert sim.player.riding_vehicle_id is None
        assert _is_finite_vec(sim.player.pos)
        assert max(abs(sim.player.pos.x), abs(sim.player.pos.y), abs(sim.player.pos.z)) <= 1e7


def test_t5_double_nan_player_and_anchor_plus_huge_pos_and_nan_hp_play_seconds() -> None:
    """Finding 2: player.pos+respawn_anchor 동시 NaN, 1e308 좌표, NaN HP/play_seconds 자가 치유."""
    sim = _make_sim()
    sim.player.pos = Vec3(float("nan"), 18.0, 0.5)
    sim.player.respawn_anchor = Vec3(float("nan"), 18.0, 0.5)
    sim.play_seconds = float("nan")
    sim.step(0.05, InputState())
    assert _is_finite_vec(sim.player.pos)
    assert _is_finite_vec(sim.player.respawn_anchor)
    assert math.isfinite(sim.play_seconds) and sim.play_seconds > 0.0

    # 초대형 좌표 1e308도 _MAX_PLAYER_COORD 이하로 복구
    sim.player.pos = Vec3(1e308, 18.0, 0.5)
    sim.step(0.05, InputState())
    assert _is_finite_vec(sim.player.pos)
    assert abs(sim.player.pos.x) <= 1e7

    # NaN HP는 불사 상태가 되지 않고 fail-closed(0.0 → DEAD) 처리
    sim.player.hp = float("nan")
    sim.step(0.05, InputState())
    assert math.isfinite(sim.player.hp)
    assert sim.player.hp == 0.0
    assert sim.mode == GameMode.DEAD


def test_t5_corrupted_world_delta_json_load_and_resave_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 3: 변조된 world_delta.json(NaN/999/불리언/비정규 키) 로드 후 재저장이 정상 성공한다."""
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(tmp_path / "vf_home"))
    store = SaveStore(tmp_path / "vf_home" / "saves")
    sim = _make_sim(slot_id="corrupt_delta")
    sy = sim.world.get_surface_y(0, 0)
    valid_y = max(1, min(WORLD_HEIGHT - 2, sy - 1))
    sim.world.set_block(0, valid_y, 0, BlockId.PLANKS, record_delta=True)
    # set_block 역시 비정상 좌표/불리언/무효 블록 ID를 거부해야 함
    sim.world.set_block(10**400, valid_y, 0, BlockId.STONE, record_delta=True)
    sim.world.set_block(True, valid_y, 0, BlockId.STONE, record_delta=True)  # type: ignore[arg-type]
    sim.world.set_block(1, valid_y, 0, 999, record_delta=True)  # type: ignore[arg-type]

    save_res = store.save_world(sim.meta, sim.export_snapshot())
    assert save_res.ok

    # 디스크의 world_delta.json에 NaN, 무효 블록 ID, 비정규 키, 타 청크 좌표, bool 삽입
    delta_path = tmp_path / "vf_home" / "saves" / "corrupt_delta" / "world_delta.json"
    raw_text = delta_path.read_text(encoding="utf-8")
    data = json.loads(raw_text)
    data["deltas"]["0,0"]["1,15,0"] = 999
    data["deltas"]["0,0"]["bad_key"] = 3
    data["deltas"]["0,0"]["2,15,0"] = True
    data["deltas"]["0,0"]["99,15,0"] = int(BlockId.STONE)  # 청크 0,0 소속 아님
    data["deltas"]["0,0"]["3,0,0"] = int(BlockId.STONE)  # y=0 범위 밖
    data["deltas"]["bad_chunk"] = {"0,15,0": int(BlockId.STONE)}
    corrupted_text = json.dumps(data, ensure_ascii=False).replace('"bad_key": 3', '"bad_key": 3, "0,15,1": NaN')
    delta_path.write_text(corrupted_text, encoding="utf-8")

    loaded = store.load_world("corrupt_delta")
    assert loaded is not None
    loaded_meta, loaded_snap = loaded
    assert loaded_snap is not None
    assert "bad_chunk" not in loaded_snap.deltas
    assert set(loaded_snap.deltas.get("0,0", {}).keys()) == {f"0,{valid_y},0"}

    sim2 = SimulationEngine(loaded_meta, loaded_snap)
    assert sim2.world.get_block(0, valid_y, 0) == BlockId.PLANKS
    resave_res = store.save_world(sim2.meta, sim2.export_snapshot())
    assert resave_res.ok, f"재저장 실패: {resave_res.reason}"
    assert "NaN" not in delta_path.read_text(encoding="utf-8")


def test_t5_unbounded_player_json_max_stats_clamped_on_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 10: 변조된 player.json의 max_hp/max_stamina/max_hunger=1e308이 상한 내로 클램프된다."""
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(tmp_path / "vf_home"))
    store = SaveStore(tmp_path / "vf_home" / "saves")
    sim = _make_sim(slot_id="huge_stats")
    assert store.save_world(sim.meta, sim.export_snapshot()).ok

    player_path = tmp_path / "vf_home" / "saves" / "huge_stats" / "player.json"
    pdata = json.loads(player_path.read_text(encoding="utf-8"))
    pdata["max_hp"] = 1e308
    pdata["hp"] = 1e308
    pdata["max_stamina"] = 1e308
    pdata["stamina"] = 1e308
    pdata["max_hunger"] = 1e308
    pdata["hunger"] = 1e308
    player_path.write_text(json.dumps(pdata, ensure_ascii=False), encoding="utf-8")

    loaded = store.load_world("huge_stats")
    assert loaded is not None
    restored = SimulationEngine(loaded[0], loaded[1])
    assert 1.0 <= restored.player.max_hp <= 100_000.0
    assert 0.0 <= restored.player.hp <= restored.effective_max_hp()
    assert 1.0 <= restored.player.max_stamina <= 100_000.0
    assert 1.0 <= restored.player.max_hunger <= 100_000.0


def test_t5_water_and_dash_state_reset_across_death_respawn_teleport_and_mount() -> None:
    """Finding 4: 사망/부활·웨이포인트 텔레포트·탈것 탑승 시 in_water/swim_submersion/dash_timer 누수 차단."""
    sim = _make_sim()
    # (a) 수영 + 대시 중 사망 → 마른 지면 부활 → 첫 틱에 유령 water_splash 및 대시 폭주 없음
    dry_anchor = sim.player.pos.copy()
    sim.player.respawn_anchor = dry_anchor.copy()
    sim.player.in_water = True
    sim.player.swim_submersion = 0.80
    sim.player.dash_timer = 0.18
    sim.player.dash_inv_timer = 0.20
    sim.player.dash_dir_x = 1.0
    sim.player.hp = 0.0
    sim.step(0.05, InputState())
    assert sim.mode == GameMode.DEAD
    assert sim.player.in_water is False
    assert sim.player.swim_submersion == 0.0
    assert sim.player.dash_timer == 0.0
    assert sim.player.dash_inv_timer == 0.0

    sim.player.in_water = True
    sim.player.dash_timer = 0.15
    assert sim.respawn_player().ok
    assert sim.player.in_water is False
    assert sim.player.swim_submersion == 0.0
    assert sim.player.dash_timer == 0.0
    assert sim.player.dash_inv_timer == 0.0
    sim.consume_physics_cues()
    sim.step(0.05, InputState())
    cues_after_respawn = sim.consume_physics_cues()
    assert not any(c.kind == "water_splash" for c in cues_after_respawn)

    # (b) 수영 + 대시 중 웨이포인트 순간이동 → 마른 지면 착지 → 유령 water_splash 없음
    wp_x, wp_z = 6, 0
    wp_y = sim.world.get_surface_y(wp_x, wp_z)
    sim.structures[(wp_x, wp_y, wp_z)] = StructureInstance("wp_dry", "waypoint_obelisk", wp_x, wp_y, wp_z)
    sim.player.in_water = True
    sim.player.swim_submersion = 0.77
    sim.player.dash_timer = 0.16
    res_tp, _ = sim.teleport_to_waypoint("wp_dry")
    assert res_tp.ok
    assert sim.player.in_water is False
    assert sim.player.swim_submersion == 0.0
    assert sim.player.dash_timer == 0.0
    sim.consume_physics_cues()
    sim.step(0.05, InputState())
    cues_after_tp = sim.consume_physics_cues()
    assert not any(c.kind == "water_splash" for c in cues_after_tp)

    # (c) 수영 + 대시 중 탈것 탑승 → 1초 주행 → 하차 시 in_water=False 및 dash_timer=0.0 유지
    veh = VehicleEntity("boat_1", "rowboat", Vec3(sim.player.pos.x + 0.5, sim.player.pos.y, sim.player.pos.z))
    sim.vehicles["boat_1"] = veh
    sim.player.in_water = True
    sim.player.swim_submersion = 0.65
    sim.player.dash_timer = 0.15
    sim.player.dash_dir_x = 1.0
    sim.interact_nearest()
    assert sim.player.riding_vehicle_id == "boat_1"
    assert sim.player.in_water is False
    assert sim.player.swim_submersion == 0.0
    assert sim.player.dash_timer == 0.0
    for _ in range(20):
        sim.step(0.05, InputState())
        assert sim.player.in_water is False
        assert sim.player.dash_timer == 0.0
    sim.interact_nearest()
    assert sim.player.riding_vehicle_id is None
    assert sim.player.dash_timer == 0.0


def test_t5_math_utils_normalize_2d_and_combat_hostile_numerics() -> None:
    """Finding 5: normalize_2d, compute_damage, compute_mine_time, in_melee_arc 적대적 수치 방어."""
    for dx, dz in (
        (float("nan"), 1.0),
        (float("inf"), 0.0),
        (float("-inf"), 1.0),
        (10**400, 0.0),
        (None, 1.0),
        (True, 0.0),
        (1.5e308, 1.5e308),
    ):
        nx, nz = normalize_2d(dx, dz)  # type: ignore[arg-type]
        assert math.isfinite(nx) and math.isfinite(nz)
        assert (nx, nz) == (0.0, 0.0)
    # 유한 초대형 1e200은 정규화 가능
    hx, hz = normalize_2d(1e200, 1e200)
    assert math.isfinite(hx) and math.isfinite(hz) and abs(math.hypot(hx, hz) - 1.0) < 1e-6

    for bad in (float("nan"), float("inf"), float("-inf"), 10**400, -(10**400), 1e308, None, True):
        dmg = combat.compute_damage(bad, 10.0, 5.0)  # type: ignore[arg-type]
        assert isinstance(dmg, int) and dmg >= 1
        mt = combat.compute_mine_time(bad, 1.0, 1.0)  # type: ignore[arg-type]
        assert isinstance(mt, float) and math.isfinite(mt) and mt >= 0.12

    # 정상 수식 보존 확인
    assert combat.compute_damage(10.0, 20.0, 50.0) == 20
    assert combat.compute_mine_time(2.0, 2.0, 1.0) == pytest.approx(1.0)

    # in_melee_arc: 공격자 정반대(-Z) 표적에 비유한 facing은 절대 True가 되어서는 안 됨
    for bad in (float("nan"), float("inf"), float("-inf"), 10**400, None, True):
        assert combat.in_melee_arc(0.0, 0.0, bad, 1.0, 0.0, -2.0, 5.0, 90.0) is False  # type: ignore[arg-type]
        assert combat.in_melee_arc(bad, 0.0, 0.0, 1.0, 0.0, 1.0, 5.0, 90.0) is False  # type: ignore[arg-type]


def test_t5_bosses_aim_damage_and_projectiles_hostile_numerics() -> None:
    """Finding 6: aim_velocity_3d 오버플로우, damage_player/damage_monster/update_* NaN·적대적 dt 방어."""
    vel = bosses.aim_velocity_3d(Vec3(0.0, 10.0, 0.0), Vec3(10.0, 0.0, 0.0), 1e200, gravity=9.0)
    assert _is_finite_vec(vel)
    assert _is_finite_vec(bosses.aim_velocity_3d(Vec3(0.0, 0.0, 0.0), Vec3(1.0, 0.0, 0.0), float("nan"), gravity=9.0))

    sim = _make_sim()
    # damage_player: NaN/Inf/10**400/None 거부 + 기존 NaN impulse 복구 + 극단 좌표차 안전 처리
    sim.player.impulse_x = float("nan")
    sim.player.impulse_z = float("nan")
    hp_before = sim.player.hp
    for bad in (float("nan"), float("inf"), 10**400, None, True):
        bosses.damage_player(sim, bad, [])  # type: ignore[arg-type]
    assert sim.player.hp == hp_before

    sim.player.hit_inv_timer = 0.0
    sim.player.pos = Vec3(1e308, 18.0, 0.0)
    bosses.damage_player(sim, 10.0, [], src_x=-1e308, src_z=0.0, knock=6.0)
    assert math.isfinite(sim.player.impulse_x) and math.isfinite(sim.player.impulse_z)
    assert math.isfinite(sim.player.hp)

    # damage_monster: NaN 피해 거부(불사 좀비 방지), 극단 knock/lift 클램프
    mob = MonsterEntity("m_t5", "slime", Vec3(2.0, 18.0, 2.0), hp=30.0, max_hp=30.0)
    sim.monsters.append(mob)
    bosses.damage_monster(sim, mob, float("nan"), 4.0, 0.0, 0.0, 0.03, False, [])  # type: ignore[arg-type]
    assert math.isfinite(mob.hp) and mob.hp == 30.0
    bosses.damage_monster(sim, mob, 5, 1e308, 0.0, 0.0, 0.03, True, [], extra_lift=1e308)
    assert math.isfinite(mob.kb_vel_x) and abs(mob.kb_vel_x) <= 32.0
    assert math.isfinite(mob.vel.y) and abs(mob.vel.y) <= 40.0

    # update_projectiles: raw_damage=NaN 및 적대적 직접 dt
    sim.player.pos = Vec3(0.5, float(sim.world.get_surface_y(0, 0)) + 0.05, 0.5)
    mob.pos = Vec3(sim.player.pos.x + 1.0, sim.player.pos.y, sim.player.pos.z)
    sim.projectiles.append(
        ProjectileEntity(
            proj_id="p_nan",
            owner="player",
            pos=Vec3(mob.pos.x, mob.pos.y + 0.5, mob.pos.z),
            vel=Vec3(0.1, 0.0, 0.0),
            damage=12,
            ttl=1.0,
            raw_damage=float("nan"),
        )
    )
    for bad_dt in (float("nan"), float("inf"), float("-inf"), -1.0, 1e308, None, True):
        bosses.update_projectiles(sim, bad_dt, [])  # type: ignore[arg-type]
        bosses.update_monsters(sim, bad_dt, [])  # type: ignore[arg-type]
        bosses.update_drops(sim, bad_dt, [])  # type: ignore[arg-type]
    bosses.update_projectiles(sim, 0.05, [])
    assert math.isfinite(mob.hp)


def test_t5_world_water_surface_and_direct_transport_lifestyle_defense_hostile_inputs() -> None:
    """Findings 7, 8, 9: get_water_surface_y 초대형 정수, transport/lifestyle/defense 적대적 dt·max_dist 방어."""
    sim = _make_sim()
    # Finding 7: get_water_surface_y 초대형 정수 fail-closed
    assert sim.world.get_water_surface_y(10**400, 14, 0) is None
    assert sim.world.get_water_surface_y(-(10**400), 14, 0) is None
    assert sim.world.get_water_surface_y(10**8, 14, 0) is None
    assert sim.world.get_water_surface_y(True, 14, 0) is None  # type: ignore[arg-type]

    # Finding 8: transport 직접 호출 시 dt=1e308/NaN/Inf/음수 방어
    sx, sy, sz = 0, sim.world.get_surface_y(0, 0), 0
    for dx in range(4):
        sim.structures[(sx + dx, sy, sz)] = StructureInstance(f"r_{dx}", "rail_track", sx + dx, sy, sz)
    cart = VehicleEntity("c_t5", "minecart", Vec3(sx + 0.5, sy + 0.1, sz + 0.5))
    sim.vehicles["c_t5"] = cart
    sim.player.riding_vehicle_id = "c_t5"
    for bad_dt in (1e308, float("nan"), float("inf"), -5.0, None, True):
        transport.update_vehicle_riding(sim, bad_dt, InputState(move_forward=1.0), [])  # type: ignore[arg-type]
        transport.update_vehicles(sim, bad_dt)  # type: ignore[arg-type]
    assert _is_finite_vec(cart.pos) and _is_finite_vec(sim.player.pos)
    sim.player.riding_vehicle_id = None

    # Finding 9: lifestyle & defense 적대적 dt, max_dist, NaN facing
    crop = CropState("wheat", 2, sy, 2, growth=10.0, stage=0)
    sim.crops[(2, sy, 2)] = crop
    sim.player.hunger = 80.0
    for bad_dt in (float("nan"), float("inf"), float("-inf"), -100.0, None, True):
        lifestyle.update_crops(sim, bad_dt)  # type: ignore[arg-type]
        lifestyle.update_survival(sim, bad_dt, [])  # type: ignore[arg-type]
    assert crop.growth == pytest.approx(10.0) and crop.stage == 0
    assert sim.player.hunger == pytest.approx(80.0)

    for bad_md in (float("nan"), float("inf"), float("-inf"), 10**400, -1.0, 0.0, None, True):
        assert lifestyle.find_nearby_water(sim, max_dist=bad_md) is None  # type: ignore[arg-type]

    # 물 타일 배치 후 facing=NaN 낚시 캐스팅 시 유한 bobber_pos/cast_origin 보장
    wx, wz = int(math.floor(sim.player.pos.x)) + 2, int(math.floor(sim.player.pos.z))
    wy = max(2, int(math.floor(sim.player.pos.y)) - 1)
    sim.world.set_block(wx, wy, wz, BlockId.WATER, record_delta=False)
    sim.player.facing_x = float("nan")
    sim.player.facing_z = float("nan")
    lifestyle.handle_fishing_action(sim, [])
    if sim.fishing.active:
        assert sim.fishing.bobber_pos is not None and _is_finite_vec(sim.fishing.bobber_pos)
        assert sim.fishing.cast_origin is not None and _is_finite_vec(sim.fishing.cast_origin)
        sim.fishing.reset()

    turret = StructureInstance("tur_t5", "arrow_turret", 3, sy, 3, cooldown=1.0)
    trap = StructureInstance("trp_t5", "spike_trap", 4, sy, 3, cooldown=1.0)
    sim.structures[(3, sy, 3)] = turret
    sim.structures[(4, sy, 3)] = trap
    for bad_dt in (float("nan"), float("inf"), float("-inf"), -10.0, None, True):
        defense.update_turrets(sim, bad_dt, [])  # type: ignore[arg-type]
        defense.update_traps(sim, bad_dt, [])  # type: ignore[arg-type]
    assert turret.cooldown == pytest.approx(1.0)
    assert trap.cooldown == pytest.approx(1.0)


def test_t5_mesher_chunk_boundaries_and_compound_death_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """청크 경계/수직 극단 메셔 내성 + 복합 사망(수영·탑승·낚시·보스) → 부활 → 묘비 회수 → v3 저장 왕복."""
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(tmp_path / "vf_home"))
    wm = WorldMap(4242)
    ch = wm.ensure_chunk(0, 0)
    wm.ensure_chunk(1, 0)
    for lx in (0, 15):
        for lz in (0, 15):
            ch.set(lx, 0, lz, BlockId.WATER)
            ch.set(lx, 1, lz, BlockId.CRYSTAL_BLOCK)
            ch.set(lx, WORLD_HEIGHT - 1, lz, BlockId.FLOWER_PATCH)
            ch.set(lx, WORLD_HEIGHT - 2, lz, BlockId.BERRY_BUSH)
    # 무효 바이트 255 삽입 내성 확인
    ch.blocks[(2 * 16 + 0) * 16 + 0] = 255
    bufs = build_chunk_mesh(wm, 0, 0)
    for mesh_part in (bufs.solid, bufs.water):
        for v in mesh_part.vertices:
            assert all(math.isfinite(c) for c in v)
        for col in mesh_part.colors:
            assert all(math.isfinite(c) and 0.0 <= c <= 1.0 for c in col)
        n_verts = len(mesh_part.vertices)
        for tri in mesh_part.triangles:
            assert all(0 <= idx < n_verts for idx in tri)

    # 복합 사망 → 부활 → 묘비 회수(interact_pressed=True) → Save/Load v3 비직렬화 확인
    sim = _make_sim(slot_id="compound_rt")
    sim.inventory.add_item("wood", 20)
    sim.vehicles["v_rt"] = VehicleEntity("v_rt", "minecart", sim.player.pos.copy())
    sim.player.riding_vehicle_id = "v_rt"
    sim.player.in_water = True
    sim.player.dash_timer = 0.14
    sim.fishing.active = True
    sim.fishing.phase = "waiting"
    sim.fishing.bobber_pos = sim.player.pos.copy()
    boss = MonsterEntity("b_rt", "forest_guardian", sim.player.pos.copy(), hp=100.0, max_hp=200.0)
    boss.telegraph_timer = 0.5
    boss.telegraph_radius = 4.5
    sim.monsters.append(boss)

    sim.player.hp = 0.0
    sim.step(0.05, InputState())
    assert sim.mode == GameMode.DEAD
    assert sim.player.riding_vehicle_id is None
    assert not sim.fishing.active
    assert sim.player.in_water is False
    assert sim.player.dash_timer == 0.0
    assert len(sim.gravestones) >= 1

    assert sim.respawn_player().ok
    grave_pos = sim.gravestones[0].pos.copy()
    sim.player.pos = grave_pos.copy()
    evs_rec = sim.step(0.05, InputState(interact_pressed=True))
    assert any(e.kind == EventKind.GRAVESTONE_RECOVERED for e in evs_rec)
    assert len(sim.gravestones) == 0

    store = SaveStore(tmp_path / "vf_home" / "saves")
    assert store.save_world(sim.meta, sim.export_snapshot()).ok
    player_json = json.loads((tmp_path / "vf_home" / "saves" / "compound_rt" / "player.json").read_text(encoding="utf-8"))
    for transient_key in ("impulse_x", "impulse_z", "jump_buffer_timer", "swim_submersion", "land_impact"):
        assert transient_key not in player_json
    loaded = store.load_world("compound_rt")
    assert loaded is not None and loaded[0].schema_version == CURRENT_SCHEMA_VERSION


# ===========================================================================
# 2. 셰이더 · 렌더러 · HUD · App 브리지 Tier 5 회귀 테스트 (Challenger 2 F-P2-01~03)
# ===========================================================================

def test_t5_update_world_shader_inputs_hostile_sequences_fail_closed() -> None:
    """F-P2-02: update_world_shader_inputs는 None/빈 튜플/단축 시퀀스/오염 point_lights에서 fail-closed한다."""
    with _isolated_render_env(minimal=False):
        shaders = importlib.import_module("voxel_frontier.render.shaders")
        root = _RichEntity()
        hostile_cases = (
            dict(sun_dir=None, sun_color=(1, 1, 1), sky_ambient=(1, 1, 1), ground_ambient=(1, 1, 1), fog_color=(1, 1, 1), player_pos=(0, 0, 0)),
            dict(sun_dir=(), sun_color=(), sky_ambient=(), ground_ambient=None, fog_color=(), player_pos=None, fog_range=()),
            dict(sun_dir=(1.0,), sun_color=(1.0, 2.0), sky_ambient="bad", ground_ambient={"a": 1}, fog_color=(float("nan"), 10**400, float("-inf")), player_pos=(10**400, float("nan"), float("inf")), fog_range=(1.0,)),
            dict(sun_dir=(1e200, 1e200, 1e200), sun_color=(1, 1, 1), sky_ambient=(1, 1, 1), ground_ambient=(1, 1, 1), fog_color=(1, 1, 1), player_pos=(0, 0, 0), point_lights=None),
            dict(sun_dir=(0, 1, 0), sun_color=(1, 1, 1), sky_ambient=(1, 1, 1), ground_ambient=(1, 1, 1), fog_color=(1, 1, 1), player_pos=(0, 0, 0), point_lights=[None, (1, 2), ("x",) * 8, (10**400, float("nan"), 0, 5, 1, 1, 1, 1)]),
        )
        for kwargs in hostile_cases:
            shaders.update_world_shader_inputs(root, time_sec=float("nan"), **kwargs)  # type: ignore[arg-type]
            for val in root.shader_inputs.values():
                if isinstance(val, (tuple, list)):
                    assert all(isinstance(x, (int, float)) and math.isfinite(float(x)) for x in val)
                else:
                    assert isinstance(val, (int, float)) and math.isfinite(float(val))


def test_t5_world_renderer_minimal_stub_bare_clear_none_world_and_bigint_struct(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F-P2-03: 초경량 스텁, bare object.__new__.clear(), sim.world=None, 10**400 구조물 좌표 내성."""
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(tmp_path / "vf_home"))
    with _isolated_render_env(minimal=True):
        wr_mod = importlib.import_module("voxel_frontier.render.world_renderer")
        hud_mod = importlib.import_module("voxel_frontier.render.hud")
        atlas_path = tmp_path / "vf_home" / "atlas.png"
        atlas_path.parent.mkdir(parents=True, exist_ok=True)
        atlas_path.write_bytes(b"stub")

        # 1) setTransparency가 없는 초경량 스텁에서 VoxelWorldRenderer 생성·동기화 성공
        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        sim = _make_sim()
        # 2) StructureInstance x=10**400 좌표 삽입 시 OverflowError 없이 건너뜀
        sim.structures[(10**400, 16, 0)] = StructureInstance("big_st", "campfire", 10**400, 16, 0, activated=True)
        wr.sync(sim, initial_burst=True)
        assert "big_st" not in wr.struct_nodes

        # 3) bare object.__new__(VoxelWorldRenderer).clear() 무예외
        bare_wr = object.__new__(wr_mod.VoxelWorldRenderer)
        bare_wr.clear()

        # 4) sim.world is None 에서 wr.sync 및 hud.update_hud 무예외
        fake_none_world_sim = types.SimpleNamespace(
            world=None,
            player=sim.player,
            clock=sim.clock,
            inventory=sim.inventory,
            meta=sim.meta,
            structures={},
            crops={},
            gravestones=[],
            monsters=[],
            vehicles={},
            play_seconds=1.0,
            active_boss=lambda: None,
            active_item_stack=lambda: None,
            effective_max_hp=lambda: 100.0,
            nearest_interactable=lambda: None,
            nearest_biome_direction=lambda _b: None,
            boss_progress=lambda: [],
            trophy_buff_summary=lambda: {},
        )
        wr.sync(fake_none_world_sim)
        hud = hud_mod.HudController(
            on_start_menu=lambda: None,
            on_quit=lambda: None,
            on_create_world=lambda _n, _s: None,
            on_load_world=lambda _sid: None,
            on_delete_world=lambda _sid: None,
            on_resume=lambda: None,
            on_save_now=lambda: None,
            on_to_title=lambda: None,
            on_respawn=lambda: None,
            on_craft=lambda _r: None,
            on_select_hotbar=lambda _i: None,
            on_inv_click=lambda _c, _i: None,
            on_chest_click=lambda _i: None,
            on_waypoint_teleport=lambda _s: None,
            on_upgrade_gear=lambda _k: None,
            on_toggle_mute=lambda: False,
            on_graphics_quality=lambda _q: None,
        )
        hud.update_hud(fake_none_world_sim, 0.016)
        wr.clear()


def test_t5_respawn_reenter_and_teleport_reset_hud_camera_and_cues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F-P2-01: respawn_player/_enter_world/teleport_waypoint에서 비네트·플래시·히트스톱·쉐이크·큐 누수 차단."""
    vf_home = tmp_path / "vf_home"
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(vf_home))
    with _isolated_render_env(minimal=False):
        app_mod = importlib.import_module("voxel_frontier.app")
        app = app_mod.VoxelFrontierApp(vf_home, smoke_frames=1, auto_start=False, no_save=True)
        app._enter_world(_make_meta(slot_id="w1", seed=4242), None)
        assert app.sim is not None

        # 저체력 비네트 + 피격 플래시 활성화 후 사망 → show_dead()은 비네트 유지, respawn_player()는 초기화
        app.sim.player.hp = 5.0
        app.hud.flash_hurt()
        app.hud.update_hud(app.sim, 0.2)
        assert app.hud._vignette.enabled is True
        assert app.hud._vignette_alpha > 0.05
        assert app.hud._hurt_flash_timer > 0.0

        app.hud.show_dead(app.sim)
        assert app.hud._vignette.enabled is True

        app.sim.mode = GameMode.DEAD
        app.respawn_player()
        assert app.hud._vignette.enabled is False
        assert app.hud._vignette_alpha == 0.0
        assert app.hud._hurt_flash_timer == 0.0

        # 직접 _enter_world() 재진입 시 이전 월드의 비네트·플래시·토스트 정리
        app.sim.player.hp = 5.0
        app.hud.flash_hurt()
        app.hud.show_toast("이전 월드 알림")
        app.hud.update_hud(app.sim, 0.2)
        assert app.hud._vignette.enabled is True
        app._enter_world(_make_meta(slot_id="w2", seed=4243), None)
        assert app.hud._vignette.enabled is False
        assert app.hud._vignette_alpha == 0.0
        assert app.hud._hurt_flash_timer == 0.0
        assert app.hud._toast_queue == []

        # teleport_waypoint() 시 _hit_stop, _shake_timer, _shake_amp, 대기 PhysicsCue 정리 + TELEPORT 정상 디스패치
        assert app.sim is not None
        sy = app.sim.world.get_surface_y(8, 0)
        app.sim.structures[(8, sy, 0)] = StructureInstance("wp_t5", "waypoint_obelisk", 8, sy, 0)
        app._hit_stop = 0.2
        app._shake_timer = 0.3
        app._shake_amp = 0.8
        app.sim.emit_physics_cue(PhysicsCue(kind="land", pos=app.sim.player.pos.copy(), intensity=1.0))
        assert len(app.sim._physics_cues) == 1

        dispatched_kinds: list[EventKind] = []
        orig_dispatch = app._dispatch_events

        def _spy_dispatch(evs: list[Any]) -> None:
            dispatched_kinds.extend(ev.kind for ev in evs)
            orig_dispatch(evs)

        app._dispatch_events = _spy_dispatch  # type: ignore[method-assign]
        app.teleport_waypoint("wp_t5")
        assert app._hit_stop == 0.0
        assert app._shake_timer == 0.0
        assert app._shake_amp == 0.0
        assert len(app.sim._physics_cues) == 0
        assert EventKind.TELEPORT in dispatched_kinds

        app.return_to_title()


def test_t5_all_34_events_and_physics_cues_hostile_payloads_plus_zero_entity_leaks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """전 34종 EventKind + 전 10종 PhysicsCue 적대적 페이로드 퍼징 및 2회 생명주기 엔티티 무누수 검증."""
    vf_home = tmp_path / "vf_home"
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(vf_home))
    with _isolated_render_env(minimal=False):
        app_mod = importlib.import_module("voxel_frontier.app")
        app = app_mod.VoxelFrontierApp(vf_home, smoke_frames=1, auto_start=False, no_save=True)
        baseline_count = len(_MinEntity.live_registry)

        cue_kinds = (
            "land", "jump", "footstep", "water_splash", "water_wake",
            "proj_impact", "drop_bounce", "rail_spark", "mining_chip", "telegraph",
        )
        for cycle in range(2):
            app._enter_world(_make_meta(slot_id=f"cyc_{cycle}", seed=4242 + cycle), None)
            assert app.sim is not None
            app.set_graphics_quality("medium" if cycle == 0 else "high")
            app.set_graphics_quality("invalid_quality")

            hostile_events = [
                make_event(
                    kind,
                    pos=[float("nan"), 10**400, float("-inf")],
                    origin=[float("inf"), None, True],
                    target=[float("nan"), 0.0, 0.0],
                    damage=float("nan"),
                    radius=10**400,
                    hit_stop=float("inf"),
                    knock_dir=[float("nan"), float("inf")],
                    knock_mag=float("inf"),
                    color_hex=None,
                    text=None,
                )
                for kind in EventKind
            ]
            app.entity_renderer.handle_events(hostile_events)
            app._dispatch_events(hostile_events)

            hostile_cues = [
                PhysicsCue(
                    kind=ck,
                    pos=Vec3(float("nan"), float("inf"), float("-inf")),
                    normal=Vec3(float("nan"), 0.0, 0.0),
                    vel=Vec3(1e308, float("nan"), 0.0),
                    intensity=float("inf"),
                    material="stone",
                    color_hex="#ZZZZZZ",
                    radius=float("nan"),
                )
                for ck in cue_kinds
            ]
            app.entity_renderer.handle_physics_cues(hostile_cues, world=app.sim.world)
            app._handle_physics_cues(hostile_cues, 0.016)
            app.entity_renderer.sync(app.sim, 0.016, None, None)
            app._update_camera(0.016)
            assert all(
                c is not None and math.isfinite(c)
                for c in (app._cam_focus_x, app._cam_focus_y, app._cam_focus_z)
            )
            assert math.isfinite(app._shake_timer) and math.isfinite(app._shake_amp)
            app.return_to_title()
            assert len(_MinEntity.live_registry) == baseline_count
            assert app.hud._vignette.enabled is False
            assert len(app.entity_renderer.particles) == 0
            assert len(app.entity_renderer.float_texts) == 0
