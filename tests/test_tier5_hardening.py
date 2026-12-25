"""Final Tier 5 경계·보안·안정성 회귀 테스트.

`tests.e2e`에 의존하지 않는 독립 테스트로, 초대형 정수 오버플로우, NaN 거리 우회,
만료된 버프 배수 누수, 정규 ASCII 델타 파싱, `app.py` 입력/히트스톱/모달/시드 가드,
`world_renderer._sync_lighting` 예외 범위 축소를 검증한다.
"""

from __future__ import annotations

from contextlib import contextmanager
import importlib
import math
from pathlib import Path
import sys
import types

import pytest

from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.math_utils import floor_div_mod
from voxel_frontier.core.types import (
    CURRENT_SCHEMA_VERSION,
    ActionResult,
    BlockId,
    GameMode,
    InputState,
    ItemStack,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.game import bosses, lifestyle, transport
from voxel_frontier.game.combat import in_melee_arc
from voxel_frontier.game.entities import FishingState, MonsterEntity, VehicleEntity
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.chunk import WorldMap


def _make_sim(seed: int = 4242) -> SimulationEngine:
    now = "2026-12-24T00:00:00+00:00"
    meta = WorldMeta(CURRENT_SCHEMA_VERSION, "tier5_slot", "Tier5", seed, now, now, 1, 0.25, 0.0)
    return SimulationEngine(meta, None)


class _DummyColor:
    @staticmethod
    def rgb32(r: int, g: int, b: int) -> types.SimpleNamespace:
        return types.SimpleNamespace(r=r / 255.0, g=g / 255.0, b=b / 255.0, a=1.0)

    @staticmethod
    def rgba32(r: int, g: int, b: int, a: int = 255) -> types.SimpleNamespace:
        return types.SimpleNamespace(r=r / 255.0, g=g / 255.0, b=b / 255.0, a=a / 255.0)

    @staticmethod
    def hex(value: str) -> types.SimpleNamespace:
        hv = value.lstrip("#")
        if len(hv) == 6:
            return types.SimpleNamespace(
                r=int(hv[0:2], 16) / 255.0,
                g=int(hv[2:4], 16) / 255.0,
                b=int(hv[4:6], 16) / 255.0,
                a=1.0,
            )
        return types.SimpleNamespace(r=1.0, g=1.0, b=1.0, a=1.0)

    @staticmethod
    def rgba(r: float, g: float, b: float, a: float = 1.0) -> types.SimpleNamespace:
        return types.SimpleNamespace(r=r, g=g, b=b, a=a)


class _DummyEntity:
    def __init__(self, **kwargs) -> None:
        self.__dict__.update(kwargs)
        self.children: list[object] = []

    def setTransparency(self, _flag: bool) -> None:
        pass


class _DummyFilename:
    def __init__(self, raw: str) -> None:
        self.raw = raw

    @classmethod
    def fromOsSpecific(cls, path_str: str) -> _DummyFilename:
        return cls(path_str)


@contextmanager
def _stubbed_render_modules(*module_names: str):
    """엔진 모듈 없이 `app.py`/`world_renderer.py`를 격리 로드하고 `sys.modules`를 복원한다."""
    stub_ursina = types.ModuleType("ursina")
    stub_ursina.Entity = _DummyEntity
    stub_ursina.Ursina = lambda **_kw: types.SimpleNamespace(
        loader=types.SimpleNamespace(loadTexture=lambda _p: None),
        win=types.SimpleNamespace(saveScreenshot=lambda _fn: True),
        run=lambda: None,
    )
    stub_ursina.Vec3 = lambda x=0.0, y=0.0, z=0.0: types.SimpleNamespace(x=x, y=y, z=z)
    stub_ursina.Mesh = lambda **_kw: types.SimpleNamespace()
    stub_ursina.AmbientLight = _DummyEntity
    stub_ursina.DirectionalLight = _DummyEntity
    stub_ursina.PointLight = _DummyEntity
    stub_ursina.Texture = types.SimpleNamespace
    stub_ursina.color = _DummyColor()
    stub_ursina.application = types.SimpleNamespace(quit=lambda: None)
    stub_ursina.camera = types.SimpleNamespace(
        ui=_DummyEntity(),
        orthographic=False,
        fov=22.0,
        world_position=Vec3(0.0, 20.0, 0.0),
        right=Vec3(1.0, 0.0, 0.0),
        up=Vec3(0.0, 1.0, 0.0),
        forward=Vec3(0.0, -1.0, 0.0),
        position=Vec3(0.0, 20.0, 0.0),
    )
    stub_ursina.held_keys = {}
    stub_ursina.mouse = types.SimpleNamespace(x=0.0, y=0.0)
    stub_ursina.scene = types.SimpleNamespace(fog_color=None, fog_density=0.0)
    stub_ursina.time = types.SimpleNamespace(dt=0.016)
    stub_ursina.window = types.SimpleNamespace(
        fullscreen=False,
        color=None,
        exit_button=types.SimpleNamespace(visible=True),
        fps_counter=types.SimpleNamespace(enabled=False),
        entity_counter=types.SimpleNamespace(enabled=False),
        collider_counter=types.SimpleNamespace(enabled=False),
    )
    stub_ursina.Text = _DummyEntity
    stub_ursina.Button = _DummyEntity
    stub_ursina.InputField = _DummyEntity
    stub_ursina.load_texture = lambda _p: None
    stub_ursina.destroy = lambda _e: None

    stub_panda = types.ModuleType("panda3d")
    stub_panda_core = types.ModuleType("panda3d.core")
    stub_panda_core.Filename = _DummyFilename
    stub_panda_core.TransparencyAttrib = types.SimpleNamespace(MAlpha=1)
    stub_panda_core.SamplerState = types.SimpleNamespace(FT_nearest=0, WM_clamp=0)
    stub_panda_core.Texture = types.SimpleNamespace()
    stub_panda.core = stub_panda_core

    stub_direct = types.ModuleType("direct")
    stub_direct_showbase = types.ModuleType("direct.showbase")

    fake_map = {
        "ursina": stub_ursina,
        "panda3d": stub_panda,
        "panda3d.core": stub_panda_core,
        "direct": stub_direct,
        "direct.showbase": stub_direct_showbase,
    }
    before_keys = set(sys.modules.keys())
    saved_modules: dict[str, object] = {}
    pre_targets = {
        k
        for k in before_keys
        if k in fake_map or k in module_names or k == "voxel_frontier.app" or k.startswith("voxel_frontier.render.")
    }
    for key in pre_targets:
        saved_modules[key] = sys.modules[key]
    saved_attrs: dict[str, tuple[bool, object]] = {}
    for mod_name in (*module_names, "voxel_frontier.app"):
        if "." in mod_name:
            parent_name, attr = mod_name.rsplit(".", 1)
            parent = sys.modules.get(parent_name)
            if parent is not None:
                saved_attrs[mod_name] = (hasattr(parent, attr), getattr(parent, attr, None))
    render_pkg = sys.modules.get("voxel_frontier.render")
    saved_render_attrs = dict(vars(render_pkg)) if render_pkg is not None else None

    try:
        sys.modules.update(fake_map)
        for mod_name in pre_targets:
            if mod_name not in fake_map:
                sys.modules.pop(mod_name, None)
        loaded = {mod_name: importlib.import_module(mod_name) for mod_name in module_names}
        yield loaded, stub_ursina
    finally:
        added_targets = {
            k
            for k in set(sys.modules.keys()) - before_keys
            if k in fake_map or k in module_names or k == "voxel_frontier.app" or k.startswith("voxel_frontier.render.")
        }
        for key in added_targets | pre_targets | set(fake_map.keys()) | set(module_names):
            sys.modules.pop(key, None)
        sys.modules.update(saved_modules)
        for mod_name, (had, val) in saved_attrs.items():
            parent_name, attr = mod_name.rsplit(".", 1)
            parent = sys.modules.get(parent_name)
            if parent is None:
                continue
            if had:
                setattr(parent, attr, val)
            elif hasattr(parent, attr):
                delattr(parent, attr)
        if render_pkg is not None and saved_render_attrs is not None:
            for attr in list(vars(render_pkg).keys()):
                if attr not in saved_render_attrs:
                    delattr(render_pkg, attr)
            for attr, val in saved_render_attrs.items():
                setattr(render_pkg, attr, val)


def test_floor_div_mod_exact_big_and_boundary_ints() -> None:
    """floor_div_mod는 초대형 정수와 IEEE-754 경계에서도 정확한 divmod 결과를 반환한다."""
    for coord in (10**400, -(10**400), 2**57 - 1, -(2**57 + 1), -1, -16, -17, 0, 15, 16):
        assert floor_div_mod(coord, 16) == divmod(coord, 16)
    cx, lx = floor_div_mod(2**57 - 1, 16)
    assert cx == (2**57 - 1) // 16 and lx == 15


def test_chunk_ensure_chunk_rejects_noncanonical_delta_keys() -> None:
    """ensure_chunk는 비정규·비ASCII·초대형 델타 키를 무시하고 정규 키만 반영한다."""
    deltas = {
        "0,0": {
            f"{10**400},10,0": int(BlockId.STONE),
            "01,10,0": int(BlockId.STONE),
            "+2,10,0": int(BlockId.STONE),
            " 3,10,0": int(BlockId.STONE),
            "４,10,0": int(BlockId.STONE),
            "5,10,0": int(BlockId.IRON_ORE),
            123: int(BlockId.STONE),  # type: ignore[dict-item]
        }
    }
    wmap = WorldMap(42, deltas=deltas)
    chunk = wmap.ensure_chunk(0, 0)
    assert chunk.get(5, 10, 0) == BlockId.IRON_ORE
    # 비정규 키의 블록은 강제 덮어쓰기가 발생하지 않아야 한다.
    raw_base = WorldMap(42).ensure_chunk(0, 0)
    for lx in (1, 2, 3, 4):
        assert chunk.get(lx, 10, 0) == raw_base.get(lx, 10, 0)


def test_active_boss_rejects_overflow_bool_and_nonfinite() -> None:
    """active_boss는 bool·비유한·음수 한계와 초대형 플레이어 좌표에서도 예외 없이 동작한다."""
    sim = _make_sim()
    sim.monsters.clear()
    boss = MonsterEntity(
        "b1", "forest_guardian", Vec3(1.0, 18.0, 1.0), Vec3(0.0, 0.0, 0.0), 100.0, 100.0, 0.0, 0.0, 0.0, 1, 0.0
    )
    sim.monsters.append(boss)

    sim.player.pos = Vec3(0.0, 18.0, 0.0)
    assert bosses.active_boss(sim, 10.0) is boss
    for bad_limit in (True, False, float("inf"), float("nan"), -1.0, 10**400, "60"):
        assert bosses.active_boss(sim, bad_limit) is None  # type: ignore[arg-type]

    sim.player.pos = Vec3(10**400, 18.0, 0.0)
    assert bosses.active_boss(sim, 60.0) is None


def test_expired_buff_multipliers_ignored_in_combat_skills_and_movement() -> None:
    """타이머가 0 이하인 공격/이동 버프 배수는 원거리·근접·스킬·이동 계산에 반영되지 않는다."""
    sim = _make_sim()
    sy = int(sim.world.get_surface_y(0, 0))
    sim.player.pos = Vec3(0.5, float(sy) + 0.05, 0.5)
    sim.player.facing_x, sim.player.facing_z = 1.0, 0.0

    # 원거리(활) 버프 만료 vs 활성
    sim.inventory.hotbar[0] = ItemStack("wood_bow", 1)
    sim.select_hotbar(0)
    sim.player.stamina = 100.0
    sim.player.buff_attack_mult = 2.0
    sim.player.buff_attack_timer = 0.0
    sim.projectiles.clear()
    bosses.perform_attack(sim, False, [])
    expired_raw = sim.projectiles[-1].raw_damage

    sim.player.buff_attack_timer = 5.0
    sim.player.attack_cooldown = 0.0
    sim.player.combo_step = 0
    sim.player.stamina = 100.0
    sim.projectiles.clear()
    bosses.perform_attack(sim, False, [])
    active_raw = sim.projectiles[-1].raw_damage
    assert active_raw == pytest.approx(expired_raw * 2.0)

    # 근접(검) 버프 만료 vs 활성
    sim.inventory.hotbar[0] = ItemStack("wood_sword", 1)
    sim.player.attack_cooldown = 0.0
    sim.player.combo_step = 0
    mob1 = MonsterEntity(
        "m1", "slime", Vec3(1.5, float(sy) + 0.05, 0.5), Vec3(0.0, 0.0, 0.0), 500.0, 500.0, 0.0, 0.0, 0.0, 1, 0.0
    )
    sim.monsters = [mob1]
    sim.player.buff_attack_timer = 0.0
    sim.player.stamina = 100.0
    bosses.perform_attack(sim, False, [])
    dmg_expired = 500.0 - mob1.hp

    sim.player.attack_cooldown = 0.0
    sim.player.combo_step = 0
    mob2 = MonsterEntity(
        "m2", "slime", Vec3(1.5, float(sy) + 0.05, 0.5), Vec3(0.0, 0.0, 0.0), 500.0, 500.0, 0.0, 0.0, 0.0, 1, 0.0
    )
    sim.monsters = [mob2]
    sim.player.buff_attack_timer = 5.0
    sim.player.stamina = 100.0
    bosses.perform_attack(sim, False, [])
    dmg_active = 500.0 - mob2.hp
    assert dmg_active > dmg_expired

    # 스킬(whirlwind) 버프 만료 vs 활성
    sim.player.skill_cooldowns["whirlwind"] = 0.0
    mob3 = MonsterEntity(
        "m3", "slime", Vec3(1.5, float(sy) + 0.05, 0.5), Vec3(0.0, 0.0, 0.0), 500.0, 500.0, 0.0, 0.0, 0.0, 1, 0.0
    )
    sim.monsters = [mob3]
    sim.player.buff_attack_timer = 0.0
    sim.player.stamina = 100.0
    bosses.cast_skill(sim, "whirlwind", [])
    sk_expired = 500.0 - mob3.hp

    sim.player.skill_cooldowns["whirlwind"] = 0.0
    mob4 = MonsterEntity(
        "m4", "slime", Vec3(1.5, float(sy) + 0.05, 0.5), Vec3(0.0, 0.0, 0.0), 500.0, 500.0, 0.0, 0.0, 0.0, 1, 0.0
    )
    sim.monsters = [mob4]
    sim.player.buff_attack_timer = 5.0
    sim.player.stamina = 100.0
    bosses.cast_skill(sim, "whirlwind", [])
    sk_active = 500.0 - mob4.hp
    assert sk_active > sk_expired

    # 이동 속도 버프 만료 vs 활성
    sim.player.buff_speed_mult = 2.0
    sim.player.buff_speed_timer = 0.0
    sim.player.dash_timer = 0.0
    sim.player.in_water = False
    sim._update_player_movement(0.01, InputState(move_forward=1.0, camera_yaw_deg=0.0), [])
    spd_expired = math.hypot(sim.player.vel.x, sim.player.vel.z)

    sim.player.buff_speed_timer = 5.0
    sim.player.pos = Vec3(0.5, float(sy) + 0.05, 0.5)
    sim._update_player_movement(0.01, InputState(move_forward=1.0, camera_yaw_deg=0.0), [])
    spd_active = math.hypot(sim.player.vel.x, sim.player.vel.z)
    assert spd_active == pytest.approx(spd_expired * 2.0, rel=1e-3)


def test_step_dt_overflow_and_player_mined_structure_event() -> None:
    """step(10**400)은 크래시 없이 무시되고, 구조물 철거 시 structure 페이로드가 포함된다."""
    sim = _make_sim()
    t0 = sim.play_seconds
    sim._pending_events.append(make_event(EventKind.TOAST, text="대기"))
    evs = sim.step(10**400, InputState())  # type: ignore[arg-type]
    assert sim.play_seconds == t0
    assert len(evs) == 1 and evs[0].kind == EventKind.TOAST

    sy = int(sim.world.get_surface_y(0, 0))
    sim.structures[(2, sy, 0)] = StructureInstance("wb_t5", "workbench", 2, sy, 0)
    mine_evs: list = []
    for _ in range(10):
        sim._mine_block(0.1, (2, sy, 0), 2.0, "weapon_axe", mine_evs)
        if (2, sy, 0) not in sim.structures:
            break
    broken = [e for e in mine_evs if e.kind == EventKind.BLOCK_BROKEN]
    assert broken
    assert broken[0].payload.get("structure") == "workbench"


def test_nan_distance_guards_combat_transport_fishing_and_monsters() -> None:
    """NaN 및 오버플로우 거리 입력은 전투·탈것 회수·낚시·몬스터 정리에서 안전하게 fail-closed 된다."""
    assert in_melee_arc(float("nan"), 0.0, 1.0, 0.0, 0.0, 0.0, 2.5, 120.0) is False
    assert in_melee_arc(0.0, 0.0, 1.0, 0.0, float("nan"), 0.0, 2.5, 120.0) is False
    assert in_melee_arc(0.0, 0.0, 1.0, 0.0, 1.0, 0.0, float("nan"), 120.0) is False

    sim = _make_sim()
    sim.player.pos = Vec3(0.0, 18.0, 0.0)
    sim.vehicles["v_nan"] = VehicleEntity("v_nan", "minecart", Vec3(float("nan"), 18.0, 0.0), 0.0)
    sim.vehicles["v_big"] = VehicleEntity("v_big", "minecart", Vec3(10**400, 18.0, 0.0), 0.0)
    for vid in ("v_nan", "v_big"):
        res = transport.reclaim_vehicle(sim, vid)
        assert res.ok is False and res.reason == "toast.out_of_range"
        assert vid in sim.vehicles

    sim.fishing = FishingState(active=True, phase="waiting", wait_timer=1.0, bobber_pos=Vec3(float("nan"), 14.0, 0.0))
    lifestyle.update_fishing(sim, 0.05, [])
    assert sim.fishing.active is False and sim.fishing.bobber_pos is None

    nan_mob = MonsterEntity(
        "m_nan", "slime", Vec3(float("nan"), 18.0, 0.0), Vec3(0.0, 0.0, 0.0), 20.0, 20.0, 0.0, 0.0, 0.0, 1, 0.0
    )
    sim.monsters = [nan_mob]
    bosses.update_monsters(sim, 0.05, [])
    assert nan_mob not in sim.monsters


def test_world_renderer_sync_lighting_narrows_get_biome_except() -> None:
    """_sync_lighting은 예상된 바이옴 조회 오류만 폴백하고 RuntimeError는 전파한다."""
    with _stubbed_render_modules("voxel_frontier.render.world_renderer") as (mods, _ursina):
        wr_mod = mods["voxel_frontier.render.world_renderer"]
        wr = object.__new__(wr_mod.VoxelWorldRenderer)
        wr.sun = types.SimpleNamespace(color=None, look_at=lambda _v: None)
        wr.ambient = types.SimpleNamespace(color=None)
        wr.light_pool = []
        wr.struct_nodes = {}
        wr._flame_flicker_phase = {}
        sim = _make_sim()

        def _raise_value(_x: int, _z: int):
            raise ValueError("bad biome")

        sim.world.get_biome = _raise_value  # type: ignore[method-assign]
        wr._sync_lighting(sim)
        assert wr.ambient.color is not None

        def _raise_runtime(_x: int, _z: int):
            raise RuntimeError("unexpected bug")

        sim.world.get_biome = _raise_runtime  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="unexpected bug"):
            wr._sync_lighting(sim)


def test_app_parse_seed_strict_float_ascii_and_length() -> None:
    """_parse_seed는 비정수 float, 전각 숫자, 밑줄, 길이 초과 문자열을 거부한다."""
    with _stubbed_render_modules("voxel_frontier.app") as (mods, _ursina):
        parse_seed = mods["voxel_frontier.app"]._parse_seed
        assert parse_seed(None, default=4242) == (True, 4242)
        assert parse_seed("", default=4242) == (True, 4242)
        assert parse_seed(12.0, default=4242) == (True, 12)
        assert parse_seed("-12", default=4242) == (True, -12)
        assert parse_seed("007", default=4242) == (True, 7)
        assert parse_seed("+42", default=4242) == (True, 42)
        for bad in (12.7, "１２３", "42_0", "1" * 21, "42.5", True, float("nan"), float("inf")):
            assert parse_seed(bad, default=4242) == (False, None)


def test_app_no_save_hit_stop_nan_modal_gating_r3_and_r4(tmp_path: Path) -> None:
    """app.py의 no_save 통일, _hit_stop NaN 복구, 모달 이동 차단, reason 타입 가드, R4 예외 방어를 검증한다."""
    with _stubbed_render_modules("voxel_frontier.app") as (mods, ursina):
        app_mod = mods["voxel_frontier.app"]
        app_mod.ensure_voxel_atlas = lambda p: p
        app_mod.ensure_audio_assets = lambda _p: {}
        app_mod.install_korean_font = lambda: None
        app_mod.VoxelWorldRenderer = lambda _p: types.SimpleNamespace(clear=lambda: None, sync=lambda *_a, **_kw: None)
        app_mod.EntityRenderer = lambda: types.SimpleNamespace(clear=lambda: None, handle_events=lambda _e: None, sync=lambda *_a, **_kw: None)
        app_mod.AudioPlayer = lambda *_a, **_kw: types.SimpleNamespace(
            play=lambda *_x, **_k: None,
            set_ambient=lambda _t: None,
            stop_ambient=lambda: None,
            set_sfx_volume=lambda _v: None,
            set_bgm_volume=lambda _v: None,
            toggle_mute=lambda: True,
        )

        app_mod.HudController = lambda **_kw: types.SimpleNamespace(
            show_title=lambda: None,
            clear_transient_state=lambda: None,
            update_hud=lambda _s, _dt: None,
        )

        # R9: auto_start=False 여도 smoke_frames > 0이면 no_save=True
        direct_app = app_mod.VoxelFrontierApp(tmp_path / "smoke_no_auto", smoke_frames=3, auto_start=False)
        assert direct_app.no_save is True
        assert not (tmp_path / "smoke_no_auto" / "saves").exists()

        sim = _make_sim()
        toasts: list[str] = []
        captured_inputs: list[InputState] = []
        orig_step = sim.step

        def _spy_step(dt: float, inp: InputState):
            captured_inputs.append(inp)
            return orig_step(dt, inp)

        sim.step = _spy_step  # type: ignore[method-assign]

        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim
        app.mode = GameMode.PLAYING
        app.no_save = True
        app.smoke_frames = 0
        app._frame_count = 0
        app._edges = {"space": True}
        app._hit_stop = float("nan")
        app._shake_timer = 0.0
        app._shake_amp = 0.0
        app.cam_yaw_target = 45.0
        app.cam_yaw = 45.0
        app.hud = types.SimpleNamespace(
            _milestones_open=True,
            _victory_open=False,
            _keybinds_open=False,
            show_toast=lambda msg: toasts.append(msg),
            toggle_milestones=lambda _s: None,
            update_hud=lambda _s, _dt: None,
        )
        app.audio = types.SimpleNamespace(play=lambda *_a, **_k: None, set_ambient=lambda _t: None)
        app.world_renderer = types.SimpleNamespace(sync=lambda *_a, **_k: None)
        app.entity_renderer = types.SimpleNamespace(handle_events=lambda _e: None, sync=lambda *_a, **_k: None)
        app._update_camera = lambda _dt, snap=False: None

        # R1 + R4(utime.dt OverflowError) + R6(_hit_stop NaN 복구)
        ursina.held_keys["w"] = 1
        ursina.held_keys["space"] = True
        ursina.held_keys["left mouse"] = True
        ursina.time.dt = 10**400
        app._update()
        assert app._hit_stop == 0.0
        assert app._edges == {}
        assert captured_inputs[-1].move_forward == 0.0
        assert captured_inputs[-1].jump_held is False
        assert captured_inputs[-1].primary_held is False

        # j 토글 시 잔류 _edges 초기화 및 승리 모달에서도 이동 차단
        app.hud._milestones_open = False
        app._edges = {"f": True}
        app._on_input("j")
        assert app._edges == {}

        app.hud._victory_open = True
        app._edges = {"f": True}
        app._update()
        assert app._edges == {}
        assert captured_inputs[-1].move_forward == 0.0
        assert captured_inputs[-1].jump_held is False
        assert captured_inputs[-1].primary_held is False
        app.hud._victory_open = False

        # R6: _dispatch_events(HIT) 직전 _hit_stop NaN 복구
        app._hit_stop = float("nan")
        app._dispatch_events([make_event(EventKind.HIT, hit_stop=0.04)])
        assert app._hit_stop == pytest.approx(0.04)

        # R4: mouse.x 비정상 값 방어
        ursina.mouse.x = 10**400
        ax, az, tgt, plc = app._compute_mouse_aim_and_target()
        assert math.isfinite(ax) and math.isfinite(az) and tgt is None and plc is None

        # R3: 비-문자열 reason 안전 폴백
        sim.reclaim_vehicle = lambda _vid: ActionResult(False, 123)  # type: ignore[method-assign,arg-type]
        sim.respawn_player = lambda: ActionResult(False, 456)  # type: ignore[method-assign,arg-type]
        sim.teleport_to_waypoint = lambda _sid: (ActionResult(False, 789), [])  # type: ignore[method-assign,arg-type]
        toasts.clear()
        app.reclaim_vehicle("v1")
        app.respawn_player()
        app.teleport_waypoint("wp1")
        assert toasts == [
            "탈것을 회수할 수 없습니다.",
            "부활할 수 없습니다.",
            "웨이포인트로 이동할 수 없습니다.",
        ]
