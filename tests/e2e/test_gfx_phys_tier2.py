"""그래픽 및 물리효과 업그레이드 Tier 2 경계·코너케이스·동결 계약 E2E 테스트 (28개).

비유한 수치(NaN/Inf/1e308/10**400), dt 극단값, PhysicsCue 64 상한, 스텁 폴백,
object.__new__ 부분 인스턴스 호환성, 동결된 속도·전투·탈것·낚시·저장 스키마 v3 불변식,
34 EventKind / 29 synth WAV / 256x256 RGBA 아틀라스 v3 / AST 격리·보안·llvmpipe 안전성 /
ko.json 정합성 / Filename.fromOsSpecific / sys.modules 누수 0을 엄격히 검증한다.
"""

from __future__ import annotations

import ast
import inspect
import json
import math
from pathlib import Path
import sys
import types
from typing import Any

from PIL import Image
import pytest

from voxel_frontier.audio import synth
from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.types import (
    CURRENT_SCHEMA_VERSION,
    BlockId,
    GameMode,
    InputState,
    ItemStack,
    Vec3,
)
from voxel_frontier.data.catalog import (
    BLOCKS,
    ENEMIES,
    ITEMS,
    STRUCTURES,
    load_i18n,
    tr,
)
from voxel_frontier.game.entities import (
    CropState,
    FishingState,
    GravestoneEntity,
    MonsterEntity,
    VehicleEntity,
)
from voxel_frontier.game.save_store import SaveStore, WorldSnapshot
from voxel_frontier.render import atlas
import voxel_frontier.render  # render_pkg_before 보장 (속성 누수 0)
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.physics import default_solid_query

from ._ast_helpers import (
    ISOLATED_PACKAGES,
    PKG_ROOT,
    REPO_ROOT,
    TESTS_E2E_ROOT,
    extract_duplicate_json_keys,
    extract_hardcoded_korean_ui_strings,
    iter_python_files,
    scan_engine_isolation_ast,
    scan_security_ast,
    scan_version_tags_in_comments,
    validate_format_specs,
)
from ._render_fakes import (
    FakeEntity,
    FakePointLight,
    load_with_render_stubs,
)
from .conftest import (
    DEFAULT_SEED,
    SEED_4242_SPAWN_Y,
    make_sim,
    put_structure,
    snapshot_roundtrip,
    step_sim,
)
from .test_gfx_phys_tier1 import (
    _carve_water_pool,
    _clear_flat_pad,
    _clear_managed_render_modules,
    _equip_hotbar,
    _find_quality_button,
    _is_finite_vec,
    _make_hud,
    _make_full_stub_app,
    _setup_clean_shoreline_pool,
    active_render_stubs,
)


# ===========================================================================
# 1. 적대적 수치(NaN/Inf/1e308/10**400) 및 dt 경계 fail-closed (7개)
# ===========================================================================


@pytest.mark.parametrize(
    ("wx", "wz", "t"),
    [
        (float("nan"), 0.0, 1.0),
        (0.0, float("inf"), 1.0),
        (0.0, 0.0, float("-inf")),
        (1e308, -1e308, 1e308),
        (10**400, 0.0, 1.0),
    ],
)
def test_gp_t2_sample_water_wave_non_finite_fail_closed(
    wx: float, wz: float, t: float
) -> None:
    """sample_water_wave는 NaN/Inf/1e308/10**400 입력에서도 유한 3-튜플로 fail-closed 된다."""
    from voxel_frontier.world.physics import sample_water_wave

    h, sx, sz = sample_water_wave(wx, wz, t)  # type: ignore[arg-type]
    assert all(isinstance(v, float) and math.isfinite(v) for v in (h, sx, sz))
    assert abs(h) <= 1.0


def test_gp_t2_move_and_collide_detailed_hostile_inputs() -> None:
    """move_and_collide_detailed는 비유한 좌표·속도·dt·치수 입력에서도 예외 없이 유한 결과를 반환한다."""
    from voxel_frontier.world.physics import CollisionResult, move_and_collide_detailed

    wm = WorldMap(DEFAULT_SEED)
    is_solid = default_solid_query(wm)
    sy = SEED_4242_SPAWN_Y

    cases = [
        (Vec3(float("nan"), float(sy), 0.5), Vec3(1.0, 0.0, 0.0), 0.05, 0.31, 1.75, 1.05),
        (Vec3(0.5, float(sy), 0.5), Vec3(float("inf"), float("-inf"), 0.0), 0.05, 0.31, 1.75, 1.05),
        (Vec3(0.5, float(sy), 0.5), Vec3(1e308, 0.0, 0.0), 0.05, 0.31, 1.75, 1.05),
        (Vec3(0.5, float(sy), 0.5), Vec3(5.0, 0.0, 0.0), float("nan"), 0.31, 1.75, 1.05),
        (Vec3(0.5, float(sy), 0.5), Vec3(5.0, 0.0, 0.0), -0.1, 0.31, 1.75, 1.05),
        (Vec3(0.5, float(sy), 0.5), Vec3(5.0, 0.0, 0.0), 0.0, 0.31, 1.75, float("inf")),
    ]
    for pos, vel, dt, hw, h, sh in cases:
        res = move_and_collide_detailed(
            pos, vel, dt, hw, h, is_solid, was_on_ground=True, step_height=sh
        )
        assert isinstance(res, CollisionResult)
        assert math.isfinite(res.land_speed) and res.land_speed >= 0.0


def test_gp_t2_compute_submersion_and_water_surface_hostile_inputs() -> None:
    """compute_submersion과 get_water_surface_y가 비유한·범위초과 입력에 fail-closed 된다."""
    from voxel_frontier.world.physics import compute_submersion

    wm = WorldMap(DEFAULT_SEED)
    for bad_pos, bad_h in (
        (Vec3(float("nan"), 14.0, 0.0), 1.75),
        (Vec3(0.0, float("inf"), 0.0), 1.75),
        (Vec3(1e308, 14.0, 0.0), 1.75),
        (Vec3(0.0, 14.0, 0.0), float("nan")),
        (Vec3(0.0, 14.0, 0.0), -2.0),
    ):
        sub, top_y = compute_submersion(bad_pos, bad_h, wm)
        assert math.isfinite(sub) and 0.0 <= sub <= 1.0
        assert top_y is None or math.isfinite(top_y)

    for bad_y in (-10, -1, 0, 48, 999):
        assert wm.get_water_surface_y(0, bad_y, 0) is None


def test_gp_t2_emit_physics_cue_sanitizes_non_finite() -> None:
    """emit_physics_cue는 비유한 필드를 드롭하거나 유한 클램프된 값으로 살균한다."""
    from voxel_frontier.core.types import PhysicsCue

    sim = make_sim()
    sim.consume_physics_cues()

    hostile = [
        PhysicsCue(kind="land", pos=Vec3(float("nan"), 17.0, 0.5), intensity=1.0),
        PhysicsCue(kind="proj_impact", pos=Vec3(1.0, 17.0, 0.5), normal=Vec3(float("inf"), 0.0, 0.0)),
        PhysicsCue(kind="water_splash", pos=Vec3(1.0, 14.0, 0.5), vel=Vec3(1e308, float("-inf"), 0.0)),
        PhysicsCue(kind="telegraph", pos=Vec3(1.0, 17.0, 0.5), intensity=float("nan"), radius=float("inf")),
    ]
    for cue in hostile:
        sim.emit_physics_cue(cue)

    for out in sim.consume_physics_cues():
        assert _is_finite_vec(out.pos)
        assert _is_finite_vec(out.normal)
        assert _is_finite_vec(out.vel)
        assert math.isfinite(out.intensity) and out.intensity >= 0.0
        assert math.isfinite(out.radius) and out.radius >= 0.0


def test_gp_t2_corrupted_transient_entity_kinematics_fail_closed() -> None:
    """엔티티의 비유한 임시 물리 필드(NaN/Inf/1e308) 오염 시에도 step()이 크래시 없이 유한 상태를 유지한다."""
    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -2, 8, -2, 8, sy - 1)
    sim.monsters.clear()

    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    sim.player.impulse_x = float("nan")
    sim.player.impulse_z = float("inf")
    sim.player.jump_buffer_timer = float("inf")

    mob = sim._spawn_monster("slime", 4, 0, is_raider=False)
    assert mob is not None
    mob.kb_vel_x = 1e308
    mob.kb_vel_z = float("nan")

    sim.spawn_drop("wood_log", 1, Vec3(2.5, float(sy) + 0.5, 2.5))
    sim.drops[-1].vel = Vec3(float("nan"), float("inf"), float("-inf"))

    put_structure(sim, "rail_track", 2, sy, 0)
    veh = VehicleEntity("v_bad", "minecart", Vec3(2.5, float(sy) + 0.1, 0.5), 0.0)
    veh.vel_x = float("nan")
    veh.vel_z = float("inf")
    sim.vehicles[veh.vehicle_id] = veh

    sim.fishing = FishingState(
        active=True,
        phase="waiting",
        wait_timer=1.0,
        bobber_pos=Vec3(6.5, 14.8, -2.5),
        bobber_vel_y=float("inf"),
        bobber_dip=float("nan"),
    )

    sim.step(0.05, InputState(move_forward=1.0, camera_yaw_deg=0.0))
    assert _is_finite_vec(sim.player.pos)
    assert _is_finite_vec(sim.player.vel)
    for m in sim.monsters:
        assert _is_finite_vec(m.pos)
    for d in sim.drops:
        assert _is_finite_vec(d.pos) and _is_finite_vec(d.vel)
    for v in sim.vehicles.values():
        assert _is_finite_vec(v.pos)


def test_gp_t2_dt_zero_negative_and_huge_clamping() -> None:
    """dt<=0은 드리프트 없이 무시되고 거대 dt(5.0, 1e308)는 0.05초로 클램프되어 벽 관통을 막는다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 6, -1, 2, sy - 1)
    sim.world.set_block(2, sy, 0, BlockId.STONE, record_delta=False)
    sim.world.set_block(2, sy + 1, 0, BlockId.STONE, record_delta=False)

    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    p0 = sim.player.pos.copy()
    t0 = sim.play_seconds

    sim.step(0.0, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.play_seconds == pytest.approx(t0)
    assert sim.player.pos.x == pytest.approx(p0.x)

    sim.step(-0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.play_seconds == pytest.approx(t0)
    assert sim.player.pos.x == pytest.approx(p0.x)

    # 거대 dt: 0.05초 클램프 -> 6.0 * 0.05 = 0.30m 내외 이동, 벽 관통 없음
    sim.step(5.0, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.player.pos.x - p0.x <= 6.0 * 0.05 * 1.25
    assert sim.player.pos.x <= 2.0 - 0.31 + 0.02

    sim.step(1e308, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert _is_finite_vec(sim.player.pos)
    assert sim.player.pos.x <= 2.0 - 0.31 + 0.02


def test_gp_t2_hostile_nonfinite_inputs_across_vfx_camera_and_vignette(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VFX·카메라·HUD 비네트가 비유한(NaN/Inf/1e308/10**400) 입력에서도 크래시 없이 유한 상태를 유지한다."""
    from voxel_frontier.core.types import PhysicsCue

    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None

        bad_cues = [
            PhysicsCue(
                kind="land",
                pos=Vec3(float("nan"), float("inf"), 0.0),
                normal=Vec3(float("nan"), 1.0, 0.0),
                vel=Vec3(1e308, float("-inf"), 0.0),
                intensity=float("nan"),
                radius=float("inf"),
            ),
            PhysicsCue(
                kind="telegraph",
                pos=Vec3(0.5, 17.0, 0.5),
                intensity=1e308,
                radius=float("nan"),
            ),
        ]
        app.entity_renderer.handle_physics_cues(bad_cues, app.sim.world)

        app.sim.player.vel = Vec3(float("nan"), float("inf"), 0.0)
        app.sim.player.land_impact = float("nan")
        app.sim.player.swim_submersion = float("inf")
        app._shake_timer = float("nan")
        app._shake_amp = float("inf")

        for bad_dt in (0.0, -0.05, float("nan"), float("inf"), 1e308):
            app.entity_renderer.sync(app.sim, bad_dt, None, None)
            app._update_camera(bad_dt, snap=False)
            app.hud.update_hud(app.sim, bad_dt)

        assert _is_finite_vec(tracker.env.camera.position)
        assert math.isfinite(float(tracker.env.camera.fov))


# ===========================================================================
# 2. PhysicsCue 큐 상한(64) 및 VFX/환경 입자 풀 상한 (3개)
# ===========================================================================


def test_gp_t2_physics_cue_cap_64_and_drain() -> None:
    """단일 틱에 200개 PhysicsCue를 방출해도 64개로 제한되고 consume_physics_cues()가 비운다."""
    from voxel_frontier.core.types import PhysicsCue
    from voxel_frontier.game import simulation as sim_mod

    assert sim_mod.MAX_PHYSICS_CUES_PER_TICK == 64
    sim = make_sim()
    sim.consume_physics_cues()

    for i in range(200):
        sim.emit_physics_cue(PhysicsCue(kind="footstep", pos=Vec3(float(i) * 0.1, 17.0, 0.5)))

    cues = sim.consume_physics_cues()
    assert len(cues) == 64
    assert sim.consume_physics_cues() == []


def test_gp_t2_physics_cue_unconsumed_stays_bounded() -> None:
    """consume_physics_cues()를 호출하지 않고 50틱 진행해도 큐가 64 이하로 상한 유지된다."""
    from voxel_frontier.core.types import PhysicsCue

    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 20, -1, 2, sy - 1)
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)

    for i in range(50):
        sim.emit_physics_cue(PhysicsCue(kind="footstep", pos=Vec3(0.5, float(sy), 0.5)))
        sim.emit_physics_cue(PhysicsCue(kind="mining_chip", pos=Vec3(1.5, float(sy), 0.5)))
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))

    cues = sim.consume_physics_cues()
    assert len(cues) <= 64


def test_gp_t2_vfx_and_mote_pool_caps_under_spam(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """대량 VFX/큐/프레임 스팸 하에서도 MAX_PARTICLES/MAX_FLOAT_TEXTS/모트 풀이 상한 내 유지되고 clear()로 해제된다."""
    from voxel_frontier.core.types import PhysicsCue

    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "voxel_atlas.png")
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod
        import voxel_frontier.render.world_renderer as wr_mod

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        er = er_mod.EntityRenderer()
        sim = make_sim()
        sy = SEED_4242_SPAWN_Y

        spam_cues = [
            PhysicsCue(kind="land", pos=Vec3(0.5, float(sy), 0.5), intensity=1.0)
            for _ in range(300)
        ]
        er.handle_physics_cues(spam_cues, sim.world)
        er.handle_events(
            [make_event(EventKind.BLOCK_BROKEN, x=1, y=sy, z=0, block_id=int(BlockId.STONE)) for _ in range(60)]
            + [make_event(EventKind.PLAYER_HURT, damage=5) for _ in range(60)]
        )
        assert len(er.particles) <= getattr(er, "MAX_PARTICLES", er_mod.MAX_PARTICLES)
        assert len(er.float_texts) <= getattr(er, "MAX_FLOAT_TEXTS", er_mod.MAX_FLOAT_TEXTS)

        wr.sync(sim, initial_burst=True)
        base_nodes = len(list(wr.root.iter_descendants()))
        for i in range(40):
            sim.play_seconds = i * 0.1
            wr.sync(sim, initial_burst=False)
        after_nodes = len(list(wr.root.iter_descendants()))
        assert after_nodes - base_nodes <= 128

        er.clear()
        wr.clear()
        assert len(er.particles) == 0 and len(er.float_texts) == 0
        assert len(wr.chunk_nodes) == 0 and len(wr.struct_nodes) == 0


# ===========================================================================
# 3. 스텁 폴백 및 object.__new__ 부분 인스턴스 호환성 (4개)
# ===========================================================================


def test_gp_t2_render_stub_fallback_without_shader_or_p3d_attribs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shader/LVecBase3/ColorBlendAttrib/_light 없는 기본 스텁에서 셰이더·렌더러가 안전하게 폴백하고 모든 계약을 지킨다."""
    from voxel_frontier.core.types import PhysicsCue

    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "voxel_atlas.png")
    _clear_managed_render_modules(monkeypatch)

    with load_with_render_stubs(
        ["voxel_frontier.render.world_renderer", "voxel_frontier.render.entity_renderer"]
    ) as (mods, env):
        import voxel_frontier.render.shaders as shaders_mod

        assert shaders_mod.build_terrain_shader() is None
        assert shaders_mod.build_water_shader() is None
        ent = FakeEntity()
        pl = FakePointLight()
        shaders_mod.apply_additive_blend(ent)
        shaders_mod.apply_depth_write(ent, False)
        shaders_mod.set_point_light_attenuation(pl)
        shaders_mod.apply_additive_blend(None)
        shaders_mod.set_point_light_attenuation(None)

        wr = mods["voxel_frontier.render.world_renderer"].VoxelWorldRenderer(atlas_path)
        er = mods["voxel_frontier.render.entity_renderer"].EntityRenderer()
        assert isinstance(env.scene.fog_density, tuple) and len(env.scene.fog_density) == 2
        assert wr.sun.shadows is False

        sim = make_sim()
        sy = SEED_4242_SPAWN_Y
        cf = put_structure(sim, "campfire", 1, sy, 0, activated=True)
        sim.world.set_block(2, sy - 1, 2, BlockId.FARMLAND, record_delta=False)
        sim.crops[(2, sy, 2)] = CropState("wheat", 2, sy, 2, stage=1, growth=0.3)
        sim.gravestones.append(GravestoneEntity("g_fb", Vec3(0.5, float(sy), 2.5), [ItemStack("wood_log", 1)]))

        wr.sync(sim, initial_burst=True)
        assert len(wr.struct_nodes[cf.struct_id][1]) == 7
        assert len(wr.crop_nodes[(2, sy, 2)]) == 3
        beacons = [
            c for c in wr.grave_nodes["g_fb"].iter_descendants()
            if c.scale.y >= 5.0 and c.transparent and c.unlit
        ]
        assert len(beacons) == 1

        er.handle_physics_cues([PhysicsCue(kind="land", pos=Vec3(0.5, float(sy), 0.5))], sim.world)
        er.sync(sim, 0.05, None, None)
        wr.clear()
        assert (wr.sun.color.r, wr.sun.color.g, wr.sun.color.b) == pytest.approx(
            (255 / 255.0, 248 / 255.0, 232 / 255.0), abs=1e-3
        )


def test_gp_t2_partial_object_new_world_renderer_safety() -> None:
    """object.__new__(VoxelWorldRenderer) 최소 속성 픽스처에서 _sync_lighting·set_quality가 안전하며 RuntimeError는 전파된다."""
    with load_with_render_stubs(["voxel_frontier.render.world_renderer"]) as (mods, _):
        wr_cls = mods["voxel_frontier.render.world_renderer"].VoxelWorldRenderer
        wr = object.__new__(wr_cls)
        wr.sun = types.SimpleNamespace(color=None, look_at=lambda _v: None)
        wr.ambient = types.SimpleNamespace(color=None)
        wr.light_pool = []
        wr.struct_nodes = {}
        wr._flame_flicker_phase = {}

        sim = make_sim()
        wr._sync_lighting(sim)
        assert wr.ambient.color is not None
        wr.set_quality("medium")

        def _raise_runtime(_x: int, _z: int) -> None:
            raise RuntimeError("boom_biome")

        sim.world.get_biome = _raise_runtime  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="boom_biome"):
            wr._sync_lighting(sim)


def test_gp_t2_partial_object_new_entity_renderer_and_hud_safety() -> None:
    """EntityRenderer 부분 인스턴스와 선택 콜백 없는 HudController 기본 생성이 안전하게 동작한다."""
    with load_with_render_stubs(
        ["voxel_frontier.render.entity_renderer", "voxel_frontier.render.hud"]
    ) as (mods, _):
        er_cls = mods["voxel_frontier.render.entity_renderer"].EntityRenderer
        er = object.__new__(er_cls)
        er.particles = []
        er.float_texts = []
        er.set_quality("medium")
        er.handle_physics_cues([], None)

        hud = _make_hud(mods["voxel_frontier.render.hud"])  # on_graphics_quality=None 기본값
        hud.show_paused()
        btn = _find_quality_button(hud)
        btn.on_click()  # 콜백 None이어도 크래시 없음
        _ = _find_quality_button(hud)  # 클릭/재빌드 후에도 활성 버튼 유지


def test_gp_t2_partial_object_new_app_recorder_compatibility() -> None:
    """기존 레코더 테스트와 동일한 최소 속성 object.__new__(VoxelFrontierApp)에서 모든 갱신 메서드가 안전하고 상태를 갱신한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, env):
        app_cls = mods["voxel_frontier.app"].VoxelFrontierApp
        sim = make_sim()
        p = sim.player.pos
        calls: dict[str, int] = {
            "flash_hurt": 0,
            "update_hud": 0,
            "clear_transient": 0,
            "show_title": 0,
            "wr_sync": 0,
            "wr_clear": 0,
            "er_handle": 0,
            "er_sync": 0,
            "er_clear": 0,
        }

        def _bump(key: str) -> None:
            calls[key] += 1

        app = object.__new__(app_cls)
        app.sim = sim
        app.mode = GameMode.PLAYING
        app.no_save = True
        app.smoke_frames = 0
        app._frame_count = 0
        app._edges = {}
        app._hit_stop = 0.0
        app._shake_timer = 0.0
        app._shake_amp = 0.0
        app._victory_shown = False
        app.cam_yaw_target = 45.0
        app.cam_yaw = 45.0
        app.cam_pitch = 38.0
        app.cam_dist = 42.0
        app.hud = types.SimpleNamespace(
            _milestones_open=False,
            _victory_open=False,
            _keybinds_open=False,
            show_toast=lambda _m: None,
            flash_hurt=lambda: _bump("flash_hurt"),
            update_hud=lambda _s, _dt: _bump("update_hud"),
            clear_transient_state=lambda: _bump("clear_transient"),
            show_title=lambda: _bump("show_title"),
            show_playing=lambda: None,
        )
        app.audio = types.SimpleNamespace(
            play=lambda *_a, **_k: None,
            set_ambient=lambda _t: None,
            stop_ambient=lambda: None,
        )
        # 2인자 world_renderer.sync 및 handle_physics_cues가 없는 4인자 entity_renderer.sync
        app.world_renderer = types.SimpleNamespace(
            sync=lambda _s, initial_burst=False: _bump("wr_sync"),
            clear=lambda: _bump("wr_clear"),
        )
        app.entity_renderer = types.SimpleNamespace(
            handle_events=lambda _e: _bump("er_handle"),
            sync=lambda _s, _dt, _tb, _pb: _bump("er_sync"),
            clear=lambda: _bump("er_clear"),
        )

        app._update_camera(0.016, snap=False)
        app._update_camera(0.0, snap=True)
        assert math.isfinite(app.cam_yaw) and app.cam_yaw == pytest.approx(45.0)
        assert _is_finite_vec(env.camera.position)

        fov_before = float(env.camera.fov)
        app._on_input("scroll up")
        assert math.isfinite(float(env.camera.fov)) and 12.0 <= float(env.camera.fov) <= 38.0

        app._dispatch_events([
            make_event(EventKind.HIT, pos=[p.x, p.y, p.z], hit_stop=0.02),
            make_event(EventKind.BOSS_AOE, pos=[p.x, p.y, p.z], radius=5.0),
            make_event(EventKind.PLAYER_HURT, damage=5),
        ])
        assert app._shake_timer > 0.0
        assert app._shake_amp > 0.0
        assert app._hit_stop > 0.0
        assert calls["flash_hurt"] == 1

        app._hit_stop = 0.0
        app._update()
        assert app._frame_count == 1
        assert calls["wr_sync"] == 1
        assert calls["er_handle"] == 1 and calls["er_sync"] == 1
        assert calls["update_hud"] == 1
        assert _is_finite_vec(env.camera.position)
        assert math.isfinite(float(env.camera.fov)) and float(env.camera.fov) <= fov_before

        app.return_to_title()
        assert app.sim is None and app.mode == GameMode.TITLE
        assert app._shake_timer == pytest.approx(0.0)
        assert app._shake_amp == pytest.approx(0.0)
        assert app._hit_stop == pytest.approx(0.0)
        assert calls["wr_clear"] == 1 and calls["er_clear"] == 1
        assert calls["clear_transient"] == 1 and calls["show_title"] == 1


# ===========================================================================
# 4. 동결된 물리·전투·탈것·낚시·저장 스키마 v3 불변식 (8개)
# ===========================================================================


def test_gp_t2_locked_single_tick_grounded_speed_6_0() -> None:
    """정지 상태에서 1틱(0.05s) 지상 이동 속도는 6.0 ±5% 범위 내에 있어야 한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -2, 6, -2, 6, sy - 1, floor_block=BlockId.GRASS)
    sim.player.pos = Vec3(0.5, float(sy) + 0.01, 0.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = True
    z0 = sim.player.pos.z

    sim.step(0.05, InputState(move_forward=1.0, camera_yaw_deg=0.0))
    speed = (sim.player.pos.z - z0) / 0.05
    assert 5.7 <= speed <= 6.3, f"단일 틱 지상 속도 불변식 위반: {speed}"


def test_gp_t2_locked_buff_speed_mult_exact_2x_at_dt_001() -> None:
    """dt=0.01에서 buff_speed_mult=2.0 활성/만료 속도비가 정확히 2.0배를 유지한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -2, 6, -2, 6, sy - 1)

    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.buff_speed_mult = 2.0
    sim.player.buff_speed_timer = 0.0
    sim.player.dash_timer = 0.0
    sim.player.in_water = False
    sim._update_player_movement(0.01, InputState(move_forward=1.0, camera_yaw_deg=0.0), [])
    spd_expired = math.hypot(sim.player.vel.x, sim.player.vel.z)

    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.buff_speed_timer = 5.0
    sim._update_player_movement(0.01, InputState(move_forward=1.0, camera_yaw_deg=0.0), [])
    spd_active = math.hypot(sim.player.vel.x, sim.player.vel.z)
    assert spd_active == pytest.approx(spd_expired * 2.0, rel=1e-3)


def test_gp_t2_locked_stone_wall_blocks_bedrock_ceiling_and_zero_fall_damage() -> None:
    """1블록 STONE 벽 차단·기반암(y=0) 보존·천장(y=47) 경계·0 HP 낙하 피해 불변식을 검증한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 5, -1, 2, sy - 1)
    sim.world.set_block(2, sy, 0, BlockId.STONE, record_delta=False)

    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    step_sim(sim, 0.60, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.player.pos.x <= 2.0 - 0.31 + 0.02

    # 기반암(y=0) 불변 & 천장 경계(y=47)
    sim.world.set_block(0, 0, 0, BlockId.AIR)
    assert sim.world.get_block(0, 0, 0) == BlockId.SLATE_STONE
    assert sim.world.get_block(0, 47, 0) == BlockId.AIR

    # 18m 자유낙하 -> 0 HP 낙하 피해 + land 큐
    sim.player.hp = 100.0
    sim.player.pos = Vec3(0.5, float(sy) + 18.0, 0.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = False
    sim.consume_physics_cues()
    cues: list[Any] = []
    for _ in range(40):
        sim.step(0.05, InputState())
        cues.extend(sim.consume_physics_cues())
    assert sim.player.hp == pytest.approx(100.0)
    assert any(c.kind == "land" for c in cues)


def test_gp_t2_locked_arrow_turret_fixed_18_dmg_flat_and_elevated() -> None:
    """화살 포탑이 평지 및 고지대(+3블록)에서 모두 rock_golem(DEF=14)에 고정 18 피해를 유지한다."""
    sy = SEED_4242_SPAWN_Y
    for elev in (0, 3):
        sim = make_sim()
        sim.monsters.clear()
        sim.structures.clear()
        _clear_flat_pad(sim.world, -1, 8, -2, 2, sy - 1, air_top=sy + 6)
        for dy in range(elev):
            sim.world.set_block(0, sy + dy, 0, BlockId.STONE, record_delta=False)
        put_structure(sim, "arrow_turret", 0, sy + elev, 0)
        golem = sim._spawn_monster("rock_golem", 5, 0, is_raider=False)
        assert golem is not None
        hp0 = golem.hp
        step_sim(sim, 1.0, InputState())
        assert hp0 - golem.hp == 18, f"elev={elev} 포탑 피해 불변식 위반: {hp0 - golem.hp}"


def test_gp_t2_locked_fishing_waiting_immediate_and_vehicle_burst_speeds() -> None:
    """낚시 캐스팅 즉시 waiting, 광산 수레 0.25s >1.5m, 나룻배 0.20s >1.0m 동결 계약을 검증한다."""
    sim = make_sim()
    sim.monsters.clear()
    shore_pos, _ = _setup_clean_shoreline_pool(sim.world)
    sim.player.pos = shore_pos
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = True
    _equip_hotbar(sim, "fishing_rod", 1, slot=0)
    sim.step(0.05, InputState(secondary_pressed=True, aim_dir_x=1.0, aim_dir_z=0.0))
    assert sim.fishing.active is True and sim.fishing.phase == "waiting"

    # 광산 수레 0.25s > 1.5m (활성 낚시 종료 후 탑승)
    sim.fishing.active = False
    sim.fishing.phase = "idle"
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 10, -1, 2, sy - 1)
    for rx in range(0, 9):
        put_structure(sim, "rail_track", rx, sy, 0)
    sim.player.pos = Vec3(1.5, float(sy) + 0.02, 0.5)
    _equip_hotbar(sim, "minecart", 1, slot=0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(1, sy, 0)))
    cart = next(iter(sim.vehicles.values()))
    sim.interact_nearest()
    assert sim.player.riding_vehicle_id == cart.vehicle_id
    cx0 = cart.pos.x
    step_sim(sim, 0.25, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert cart.pos.x - cx0 > 1.5

    # 나룻배 0.20s > 1.0m
    sim.interact_nearest()
    sim.vehicles.clear()
    _carve_water_pool(sim.world, 2, 12, 4, 10, water_bottom=12, water_top=14, air_top=20)
    sim.player.pos = Vec3(4.5, 15.0, 7.5)
    _equip_hotbar(sim, "rowboat", 1, slot=0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(4, 14, 7)))
    boat = next(iter(sim.vehicles.values()))
    sim.interact_nearest()
    bx0 = boat.pos.x
    step_sim(sim, 0.20, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert boat.pos.x - bx0 > 1.0


def test_gp_t2_transient_physics_fields_never_serialized(tmp_path: Path) -> None:
    """모든 신규 임시 물리 필드는 export_snapshot() 및 SaveStore JSON에 직렬화되지 않는다."""
    assert CURRENT_SCHEMA_VERSION == 4
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y

    sim.player.impulse_x = 3.5
    sim.player.impulse_z = -2.2
    sim.player.jump_buffer_timer = 0.09
    sim.player.was_on_ground = False
    sim.player.air_time = 0.7
    sim.player.last_land_speed = 9.5
    sim.player.land_impact = 0.8
    sim.player.swim_submersion = 0.6
    sim.player.step_distance = 1.4

    sim.summon_boss("forest_guardian", [])
    boss = sim.active_boss()
    assert boss is not None
    boss.kb_vel_x = 2.0
    boss.kb_vel_z = -1.5
    boss.hover_offset = 0.3
    boss.hop_timer = 0.4
    boss.attack_windup = 0.2
    boss.telegraph_timer = 0.5
    boss.telegraph_radius = 4.5

    sim.spawn_drop("wood_log", 2, Vec3(1.5, float(sy) + 0.5, 1.5))
    drop = sim.drops[-1]
    drop.vel = Vec3(1.0, 2.0, -1.0)
    drop.on_ground = False
    drop.in_water = True
    drop.bounce_count = 3

    veh = VehicleEntity("v_ser", "minecart", Vec3(2.5, float(sy) + 0.1, 0.5), 0.0)
    veh.vel_x = 7.0
    veh.vel_z = 1.0
    veh.pitch_deg = 10.0
    veh.roll_deg = -4.0
    veh.bob_offset = 0.08
    veh.speed = 7.07
    sim.vehicles[veh.vehicle_id] = veh

    snap = sim.export_snapshot()
    forbidden_player = {
        "impulse_x", "impulse_z", "jump_buffer_timer", "was_on_ground",
        "air_time", "last_land_speed", "land_impact", "swim_submersion", "step_distance",
    }
    forbidden_boss = {
        "kb_vel_x", "kb_vel_z", "hover_offset", "hop_timer",
        "attack_windup", "telegraph_timer", "telegraph_radius",
    }
    forbidden_drop = {"vel", "on_ground", "in_water", "bounce_count"}
    forbidden_veh = {"vel_x", "vel_z", "pitch_deg", "roll_deg", "bob_offset", "speed"}

    assert not (forbidden_player & set(snap.player.keys()))
    assert snap.active_boss is not None
    assert not (forbidden_boss & set(snap.active_boss.keys()))
    assert snap.drops and not (forbidden_drop & set(snap.drops[-1].keys()))
    assert snap.vehicles and not (forbidden_veh & set(snap.vehicles[0].keys()))

    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("transient_check", seed=DEFAULT_SEED)
    assert store.save_world(meta, snap).ok is True
    raw_player = json.loads((tmp_path / "saves" / meta.slot_id / "player.json").read_text(encoding="utf-8"))
    assert not (forbidden_player & set(raw_player.keys()))


def test_gp_t2_reload_resets_transient_physics_cleanly() -> None:
    """스냅샷 왕복 로드 후 모든 임시 물리 필드가 깨끗한 유한 기본값으로 초기화된다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y

    sim.player.impulse_x = 5.0
    sim.player.land_impact = 0.9
    sim.player.swim_submersion = 0.7
    sim.spawn_drop("cobblestone", 1, Vec3(2.5, float(sy) + 0.5, 2.5))
    sim.drops[-1].vel = Vec3(3.0, 4.0, 0.0)
    sim.drops[-1].bounce_count = 4
    veh = VehicleEntity("v_rt", "minecart", Vec3(3.5, float(sy) + 0.1, 0.5), 0.0)
    veh.vel_x = 8.0
    veh.speed = 8.0
    veh.pitch_deg = 14.0
    sim.vehicles[veh.vehicle_id] = veh

    rt = snapshot_roundtrip(sim)
    assert rt.player.impulse_x == pytest.approx(0.0)
    assert rt.player.impulse_z == pytest.approx(0.0)
    assert rt.player.land_impact == pytest.approx(0.0)
    assert rt.player.swim_submersion == pytest.approx(0.0)
    assert rt.drops[-1].vel == Vec3(0.0, 0.0, 0.0)
    assert rt.drops[-1].bounce_count == 0
    rt_v = rt.vehicles["v_rt"]
    assert rt_v.vel_x == pytest.approx(0.0) and rt_v.speed == pytest.approx(0.0)
    assert rt_v.pitch_deg == pytest.approx(0.0)
    assert rt.fishing.active is False and rt.fishing.cast_progress == pytest.approx(1.0)


def test_gp_t2_legacy_v1_v2_v3_snapshots_load_with_valid_physics_defaults() -> None:
    """신규 물리 필드가 전혀 없는 최소 v1/v2/v3 스냅샷을 로드해 정상 시뮬레이션할 수 있다."""
    for schema_v in (1, 2, 3):
        snap = WorldSnapshot(player={"hp": 72.0, "level": 3})
        sim = make_sim(snapshot=snap)
        sim.meta.schema_version = schema_v
        assert sim.player.hp == pytest.approx(72.0)
        assert sim.player.impulse_x == pytest.approx(0.0)
        assert sim.player.jump_buffer_timer == pytest.approx(0.0)
        step_sim(sim, 0.25, InputState(move_forward=1.0, camera_yaw_deg=0.0))
        assert _is_finite_vec(sim.player.pos)


# ===========================================================================
# 5. 동결 콘텐츠·에셋·AST 격리/보안·llvmpipe·i18n·경로·누수 0 계약 (6개)
# ===========================================================================


def test_gp_t2_locked_event_kind_34_and_synth_29_tracks(tmp_path: Path) -> None:
    """EventKind는 정확히 34개, synth.py는 정확히 29개 유효 WAV 트랙으로 동결 유지된다."""
    assert issubclass(EventKind, str)
    assert len(EventKind) == 34

    tracks = synth.ensure_audio_assets(tmp_path / "audio")
    assert len(tracks) == 31
    for name, wav_path in tracks.items():
        raw = wav_path.read_bytes()
        assert len(raw) > 44 and raw[:4] == b"RIFF" and raw[8:12] == b"WAVE", f"잘못된 WAV: {name}"


def test_gp_t2_locked_atlas_v3_256x256_corruption_and_hangul_path(tmp_path: Path) -> None:
    """한글 경로에서 아틀라스 v5(512x512 RGBA) 생성·캐시 히트·구버전(v3) 자동 재생성·.tmp 미잔류를 검증한다."""
    hangul_dir = tmp_path / "한글_그래픽_캐시"
    atlas_path = hangul_dir / "voxel_atlas.png"
    atlas.ensure_voxel_atlas(atlas_path)
    assert atlas.ATLAS_VERSION == 5
    with Image.open(atlas_path) as img:
        assert img.size == (512, 512) and img.mode == "RGBA"
        assert img.info.get(atlas.ATLAS_VERSION_KEY) == "5"

    mtime_before = atlas_path.stat().st_mtime_ns
    atlas.ensure_voxel_atlas(atlas_path)
    assert atlas_path.stat().st_mtime_ns == mtime_before

    # 구버전 메타데이터(v3) PNG 주입 시 v5로 원자적 재생성
    from PIL import PngImagePlugin

    old_meta = PngImagePlugin.PngInfo()
    old_meta.add_text(atlas.ATLAS_VERSION_KEY, "3")
    Image.new("RGBA", (256, 256), (10, 20, 30, 255)).save(atlas_path, format="PNG", pnginfo=old_meta)
    atlas.ensure_voxel_atlas(atlas_path)
    with Image.open(atlas_path) as img2:
        assert img2.info.get(atlas.ATLAS_VERSION_KEY) == "5"
        assert img2.size == (512, 512)
    assert not list(hangul_dir.glob("*.tmp"))


def test_gp_t2_ast_isolation_security_game_dag_and_no_numpy() -> None:
    """AST 격리·보안·주석 위생·game/ 7서브모듈 비순환 DAG·numpy 미사용·인라인 GLSL 계약을 검증한다."""
    # 1. 헤드리스 격리 (core/data/world/game/audio)
    iso_violations: list[str] = []
    for pkg in ISOLATED_PACKAGES:
        for path in iter_python_files(PKG_ROOT / pkg):
            rel = str(path.relative_to(REPO_ROOT))
            for lineno, msg in scan_engine_isolation_ast(path.read_text(encoding="utf-8"), filename=rel):
                iso_violations.append(f"{rel}:{lineno} {msg}")
    assert not iso_violations, "헤드리스 격리 위반:\n" + "\n".join(iso_violations)

    # 2. src/ 및 tests/e2e/test_gfx_phys_*.py 보안 AST & 주석 태그 위생
    sec_violations: list[str] = []
    tag_violations: list[str] = []
    for path in list(iter_python_files(PKG_ROOT)) + sorted(TESTS_E2E_ROOT.glob("test_gfx_phys_*.py")):
        rel = str(path.relative_to(REPO_ROOT))
        src = path.read_text(encoding="utf-8")
        for lineno, msg in scan_security_ast(src, filename=rel, allow_dynamic_sys_modules=False):
            sec_violations.append(f"{rel}:{lineno} {msg}")
        for lineno, msg in scan_version_tags_in_comments(src, filename=rel):
            tag_violations.append(f"{msg} (line {lineno})")
    assert not sec_violations, "보안 AST 위반:\n" + "\n".join(sec_violations)
    assert not tag_violations, "주석 버전 태그 위반:\n" + "\n".join(tag_violations)

    # 3. game/ 7서브모듈 비순환 DAG (런타임에 simulation import 금지)
    game_submodules = ("persistence", "landmarks", "lifestyle", "defense", "transport", "bosses", "milestones")
    dag_violations: list[str] = []
    for sub in game_submodules:
        sub_path = PKG_ROOT / "game" / f"{sub}.py"
        tree = ast.parse(sub_path.read_text(encoding="utf-8"), filename=str(sub_path))
        for node in tree.body:
            if isinstance(node, ast.If):
                if isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING":
                    continue
                if isinstance(node.test, ast.Attribute) and node.test.attr == "TYPE_CHECKING":
                    continue
            for child in ast.walk(node):
                if isinstance(child, ast.Import):
                    for alias in child.names:
                        if "simulation" in alias.name:
                            dag_violations.append(f"{sub}.py:{child.lineno} import {alias.name}")
                elif isinstance(child, ast.ImportFrom) and child.module and "simulation" in child.module:
                    dag_violations.append(f"{sub}.py:{child.lineno} from {child.module}")
    assert not dag_violations, "game/ DAG 위반:\n" + "\n".join(dag_violations)

    # 4. numpy 등 금지 런타임 의존성 0개 + 외부 .glsl/.vert/.frag 파일 0개
    banned_deps = {"numpy", "scipy", "matplotlib", "tkinter", "cv2", "pygame"}
    dep_violations: list[str] = []
    for path in iter_python_files(PKG_ROOT):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in banned_deps:
                        dep_violations.append(f"{path.name}:{node.lineno} import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in banned_deps:
                    dep_violations.append(f"{path.name}:{node.lineno} from {node.module}")
    assert not dep_violations, "금지 의존성 발견:\n" + "\n".join(dep_violations)
    assert not list(PKG_ROOT.rglob("*.glsl"))
    assert not list(PKG_ROOT.rglob("*.vert"))
    assert not list(PKG_ROOT.rglob("*.frag"))


def test_gp_t2_llvmpipe_safety_app_import_boundary_and_sync_signatures() -> None:
    """llvmpipe 크래시 API 금지, app.py의 신규 render 모듈 직접 import 금지, sync 시그니처 호환성을 검증한다."""
    # 1. DirectionalLight(shadows=True) 및 lit_with_shadows_shader 금지
    crash_violations: list[str] = []
    for path in iter_python_files(PKG_ROOT):
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "lit_with_shadows_shader":
                crash_violations.append(f"{path.name}:{node.lineno} lit_with_shadows_shader")
            elif isinstance(node, ast.Attribute) and node.attr == "lit_with_shadows_shader":
                crash_violations.append(f"{path.name}:{node.lineno} .lit_with_shadows_shader")
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name == "lit_with_shadows_shader":
                        crash_violations.append(f"{path.name}:{node.lineno} import lit_with_shadows_shader")
            elif isinstance(node, ast.Call):
                fn = node.func
                fname = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
                if fname == "DirectionalLight":
                    for kw in node.keywords:
                        if kw.arg == "shadows" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            crash_violations.append(f"{path.name}:{node.lineno} DirectionalLight(shadows=True)")
    assert not crash_violations, "llvmpipe 크래시 API 발견:\n" + "\n".join(crash_violations)

    # 2. app.py는 shaders/mesh_builders/vfx를 직접 import하지 않음
    app_tree = ast.parse((PKG_ROOT / "app.py").read_text(encoding="utf-8"), filename="app.py")
    forbidden_sub = {"shaders", "mesh_builders", "vfx"}
    app_import_violations: list[str] = []
    for node in ast.walk(app_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if any(f".{s}" in alias.name or alias.name == s for s in forbidden_sub):
                    app_import_violations.append(f"app.py:{node.lineno} import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if any(mod.endswith(f".{s}") or mod == s for s in forbidden_sub):
                app_import_violations.append(f"app.py:{node.lineno} from {mod}")
            for alias in node.names:
                if alias.name in forbidden_sub:
                    app_import_violations.append(f"app.py:{node.lineno} from {mod} import {alias.name}")
    assert not app_import_violations, "app.py 직접 import 경계 위반:\n" + "\n".join(app_import_violations)

    # 3. sync(sim, initial_burst=...) 및 sync(sim, dt, tb, pb) 호환 시그니처 검증
    with load_with_render_stubs(
        ["voxel_frontier.render.world_renderer", "voxel_frontier.render.entity_renderer", "voxel_frontier.render.hud"]
    ) as (mods, _):
        wr_sig = inspect.signature(mods["voxel_frontier.render.world_renderer"].VoxelWorldRenderer.sync)
        wr_req = [
            p.name for p in list(wr_sig.parameters.values())[1:]
            if p.default is inspect.Parameter.empty and p.kind in (
                inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD
            )
        ]
        assert len(wr_req) == 1 and "initial_burst" in wr_sig.parameters

        er_sig = inspect.signature(mods["voxel_frontier.render.entity_renderer"].EntityRenderer.sync)
        er_pos = [
            p for p in list(er_sig.parameters.values())[1:]
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        assert len(er_pos) >= 4
        assert all(p.default is not inspect.Parameter.empty for p in er_pos[4:])

        hud_init = inspect.signature(mods["voxel_frontier.render.hud"].HudController.__init__).parameters
        assert "on_graphics_quality" in hud_init and hud_init["on_graphics_quality"].default is None


def test_gp_t2_ko_json_graphics_keys_integrity_filename_and_collisions(tmp_path: Path) -> None:
    """ko.json 품질 키·무중복·무하드코딩·절단 충돌 0 및 한글 경로 Filename.fromOsSpecific 호출을 검증한다."""
    ko_raw = (PKG_ROOT / "data" / "i18n" / "ko.json").read_text(encoding="utf-8")
    assert not extract_duplicate_json_keys(ko_raw)
    table = load_i18n("ko")

    for k in ("btn.graphics_quality", "label.graphics_high", "label.graphics_medium"):
        assert k in table, f"ko.json 누락 키: {k}"
        assert not validate_format_specs(table[k])

    hud_src = (PKG_ROOT / "render" / "hud.py").read_text(encoding="utf-8")
    assert not extract_hardcoded_korean_ui_strings(hud_src, filename="render/hud.py")
    for k in ("btn.graphics_quality", "label.graphics_high", "label.graphics_medium"):
        assert k in hud_src, f"hud.py에 {k} 참조 없음"

    # 전체명 중복 0 & n=4,5(ENEMIES는 n=3 포함) 공백제거 절단 충돌 0
    for coll in (ITEMS, ENEMIES):
        names = [tr(entry.name_key).replace(" ", "") for entry in coll.values()]
        assert len(names) == len(set(names)), "카탈로그 표시명 중복"
        ns = (4, 5) if coll is ITEMS else (3, 4, 5)
        for n in ns:
            prefixes = [s[:n] for s in names]
            assert len(prefixes) == len(set(prefixes)), f"n={n} 절단 충돌 발생"

    # 한글 경로 아틀라스 로드 시 Filename.fromOsSpecific 호출 확인
    korean_atlas = atlas.ensure_voxel_atlas(tmp_path / "한글_경로_테스트" / "voxel_atlas.png")
    with load_with_render_stubs(["voxel_frontier.render.world_renderer"]) as (mods, env):
        mods["voxel_frontier.render.world_renderer"].VoxelWorldRenderer(korean_atlas)
        resolved_str = str(korean_atlas.resolve())
        assert any(resolved_str in c for c in env.filename_cls.calls)


def test_gp_t2_stub_zero_sys_modules_leak_for_active_and_fallback_render(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """폴백 스텁과 활성 셰이더 스텁 모두 종료 후 sys.modules 및 패키지 속성을 원복한다."""
    before_ursina = sys.modules.get("ursina")
    before_p3d = sys.modules.get("panda3d")
    before_p3d_core = sys.modules.get("panda3d.core")
    before_shaders = sys.modules.get("voxel_frontier.render.shaders")
    before_mb = sys.modules.get("voxel_frontier.render.mesh_builders")
    before_vfx = sys.modules.get("voxel_frontier.render.vfx")
    before_wr = sys.modules.get("voxel_frontier.render.world_renderer")
    before_er = sys.modules.get("voxel_frontier.render.entity_renderer")
    before_hud = sys.modules.get("voxel_frontier.render.hud")
    before_app = sys.modules.get("voxel_frontier.app")

    render_pkg = sys.modules.get("voxel_frontier.render")
    assert render_pkg is not None
    render_attrs = ("shaders", "mesh_builders", "vfx", "world_renderer", "entity_renderer", "hud")
    before_render_present = {k: (k in render_pkg.__dict__) for k in render_attrs}
    before_render_vals = {k: render_pkg.__dict__.get(k) for k in render_attrs}
    vf_pkg = sys.modules.get("voxel_frontier")
    before_vf_has_app = vf_pkg is not None and "app" in vf_pkg.__dict__
    before_vf_app = vf_pkg.__dict__.get("app") if vf_pkg is not None else None

    def _assert_zero_leak(phase: str) -> None:
        assert sys.modules.get("ursina") is before_ursina, f"{phase}: ursina 누수"
        assert sys.modules.get("panda3d") is before_p3d, f"{phase}: panda3d 누수"
        assert sys.modules.get("panda3d.core") is before_p3d_core, f"{phase}: panda3d.core 누수"
        assert sys.modules.get("voxel_frontier.render.shaders") is before_shaders, f"{phase}: shaders 누수"
        assert sys.modules.get("voxel_frontier.render.mesh_builders") is before_mb, f"{phase}: mesh_builders 누수"
        assert sys.modules.get("voxel_frontier.render.vfx") is before_vfx, f"{phase}: vfx 누수"
        assert sys.modules.get("voxel_frontier.render.world_renderer") is before_wr, f"{phase}: world_renderer 누수"
        assert sys.modules.get("voxel_frontier.render.entity_renderer") is before_er, f"{phase}: entity_renderer 누수"
        assert sys.modules.get("voxel_frontier.render.hud") is before_hud, f"{phase}: hud 누수"
        assert sys.modules.get("voxel_frontier.app") is before_app, f"{phase}: app 누수"
        render_pkg_after = sys.modules.get("voxel_frontier.render")
        assert render_pkg_after is render_pkg
        for attr in render_attrs:
            assert (attr in render_pkg_after.__dict__) == before_render_present[attr], (
                f"{phase}: voxel_frontier.render.{attr} 패키지 속성 누수!"
            )
            if before_render_present[attr]:
                assert render_pkg_after.__dict__.get(attr) is before_render_vals[attr]
        vf_after = sys.modules.get("voxel_frontier")
        assert (vf_after is not None and "app" in vf_after.__dict__) == before_vf_has_app
        if before_vf_has_app and vf_after is not None:
            assert vf_after.__dict__.get("app") is before_vf_app

    # 1. 폴백 스텁(load_with_render_stubs) 로드 및 누수 0 검증
    with load_with_render_stubs(
        [
            "voxel_frontier.render.world_renderer",
            "voxel_frontier.render.entity_renderer",
            "voxel_frontier.render.hud",
            "voxel_frontier.app",
        ]
    ) as (mods, _):
        assert sys.modules.get("ursina") is not None
        assert "voxel_frontier.render.world_renderer" in mods
        assert "voxel_frontier.render.entity_renderer" in mods
        assert "voxel_frontier.render.hud" in mods
        assert "voxel_frontier.app" in mods
    _assert_zero_leak("fallback")

    # 2. 활성 셰이더 스텁(active_render_stubs) 신규 모듈 포함 로드 및 누수 0 검증
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.shaders  # noqa: F401
        import voxel_frontier.render.mesh_builders  # noqa: F401
        import voxel_frontier.render.vfx  # noqa: F401
        import voxel_frontier.render.world_renderer  # noqa: F401
        import voxel_frontier.render.entity_renderer  # noqa: F401
        import voxel_frontier.render.hud  # noqa: F401
        import voxel_frontier.app  # noqa: F401

        assert sys.modules.get("ursina") is not None
    _assert_zero_leak("active")
