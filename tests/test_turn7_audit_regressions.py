"""Turn 7 Windows 10 집중 감사(audit_report_7.md) 회귀 테스트 모음.

검증 범위:
- DBG-F019 / XPF-F005: 2.5D 카메라 look_at 제거, zero-roll 명시 회전, translation-only 셰이크
- DBG-F020: clip_plane_near/far, 시각 cam_yaw 입력 전달, 수평면 전투 조준, Q/E 구름/하늘 비차폐
- IMP-F015: SYNTH_VERSION=3 멀티바 음악 루프(동적 RMS·루프 심) 및 AudioPlayer 60Hz setVolume 가드
- DBG-F021 / IMP-F016: HUD 24~26개 텍스트 dirty-check, 유휴 _hurt_flash 비활성, 미니맵 양자화·캐시·시야 화살표
- DBG-F022: 작물 수분 캐시, raycast_voxel 비로드 청크 보호, 청크 생성 버짓, 경량 장식·double_sided=False, 셰이더/VFX/그림자 캐싱·풀링
"""

from __future__ import annotations

import ast
import importlib.util
import math
from pathlib import Path
import sys
import time
import types

import pytest

from voxel_frontier.audio import synth
from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    CURRENT_SCHEMA_VERSION,
    GameMode,
    Vec3,
    WorldMeta,
)
from voxel_frontier.game.entities import CropState
from voxel_frontier.game.lifestyle import update_crops
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.mesher import build_chunk_mesh
from voxel_frontier.world.physics import raycast_voxel


REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src" / "voxel_frontier"


def _load_render_fakes():
    fakes_path = REPO_ROOT / "tests" / "e2e" / "_render_fakes.py"
    spec = importlib.util.spec_from_file_location("_t7_render_fakes", fakes_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_FAKES = _load_render_fakes()
load_with_render_stubs = _FAKES.load_with_render_stubs


def _make_meta(seed: int = 4242) -> WorldMeta:
    return WorldMeta(
        slot_id="t7_slot",
        world_name="T7",
        seed=seed,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
        schema_version=CURRENT_SCHEMA_VERSION,
    )


def _make_sim(seed: int = 4242) -> SimulationEngine:
    return SimulationEngine(_make_meta(seed))


def _patch_app_ursina(app_mod, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_mod, "ensure_audio_assets", lambda _p: {})
    monkeypatch.setattr(
        app_mod,
        "Ursina",
        lambda **_kw: types.SimpleNamespace(run=lambda: None, loader=None),
    )
    monkeypatch.setattr(app_mod, "install_korean_font", lambda: None)


def test_t7_camera_zero_roll_clip_planes_and_no_look_at_in_app_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DBG-F019 / XPF-F005 / DBG-F020: app.py AST에 camera.look_at 호출 및 clip_near 오타가 없고, 4각 회전·셰이크에서 롤 0을 유지한다."""
    app_src = (SRC_ROOT / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(app_src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if (
                node.func.attr == "look_at"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "camera"
            ):
                raise AssertionError(f"app.py:{node.lineno}에 금지된 camera.look_at() 호출 존재")
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "camera":
            assert node.attr not in ("clip_near", "clip_far"), f"app.py:{node.lineno}에 오타 속성 camera.{node.attr}"
    assert "camera.clip_plane_near = -80.0" in app_src
    assert "camera.clip_plane_far = 220.0" in app_src

    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, env):
        app_mod = mods["voxel_frontier.app"]
        _patch_app_ursina(app_mod, monkeypatch)
        app = app_mod.VoxelFrontierApp(
            tmp_path,
            smoke_frames=0,
            auto_start=True,
            no_save=True,
        )
        assert env.camera.clip_plane_near == -80.0
        assert env.camera.clip_plane_far == 220.0

        # 4각 Q/E 회전 + 강한 카메라 셰이크 중에도 Z롤이 0으로 유지되고 셰이크는 평행이동만 적용된다
        for _ in range(4):
            app._on_input("e")
            app.cam_trauma = 1.0
            app.cam_shake_timer = 0.5
            app.cam_shake_amp = 0.45
            for _step in range(30):
                app._update_camera(0.05)
            rot = env.camera.rotation
            assert isinstance(rot, tuple) and len(rot) == 3
            assert 34.0 <= rot[0] <= 36.0
            assert abs(rot[2]) < 1e-6
            assert getattr(env.camera, "last_look_at", None) is None


def test_t7_visual_cam_yaw_horizontal_aim_plane_and_sky_orientation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DBG-F020: 보간 중 시각 cam_yaw 전달, 수평면 전투 조준(고지대 기둥 시차 차단), 4각 Q/E 하늘 구름 비차폐를 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, env):
        app_mod = mods["voxel_frontier.app"]
        _patch_app_ursina(app_mod, monkeypatch)
        app = app_mod.VoxelFrontierApp(
            tmp_path,
            smoke_frames=0,
            auto_start=True,
            no_save=True,
        )
        assert app.sim is not None

        # 1) 보간 중 cam_yaw(90) != cam_yaw_target(135): InputState에 시각 cam_yaw(90)가 전달되어야 함
        captured_yaws: list[float] = []
        orig_step = app.sim.step

        def _spy_step(dt, inp):
            captured_yaws.append(inp.camera_yaw_deg)
            return orig_step(dt, inp)

        monkeypatch.setattr(app.sim, "step", _spy_step)
        monkeypatch.setattr(app, "_update_camera", lambda _dt: None)
        app.cam_yaw = 90.0
        app.cam_yaw_target = 135.0
        app._update()
        assert captured_yaws and captured_yaws[-1] == pytest.approx(90.0, abs=1e-6)

        # 2) 수평면 전투 조준: 플레이어 앞 높은 기둥이 레이를 가로막아도 전투 조준점은 y = p.y + 0.9 평면 교차점을 반환
        p = app.sim.player
        px, py, pz = p.pos.x, p.pos.y, p.pos.z
        pillar_x, pillar_z = int(math.floor(px)) + 2, int(math.floor(pz))
        for dy in range(0, 6):
            app.sim.world.set_block(pillar_x, int(math.floor(py)) + dy, pillar_z, BlockId.COBBLESTONE)

        plane_y = py + 0.9
        target_x, target_z = px + 5.0, pz
        origin_y = plane_y + 6.0
        origin_x = px - 1.0
        dx, dy, dz = target_x - origin_x, plane_y - origin_y, target_z - pz
        dlen = math.sqrt(dx * dx + dy * dy + dz * dz)
        app_mod.mouse.x = 0.0
        app_mod.mouse.y = 0.0
        app_mod.camera.world_position = Vec3(origin_x, origin_y, pz)
        app_mod.camera.right = Vec3(0.0, 0.0, 1.0)
        app_mod.camera.up = Vec3(0.0, 1.0, 0.0)
        app_mod.camera.forward = Vec3(dx / dlen, dy / dlen, dz / dlen)

        ax, az, target_block, _place = app._compute_mouse_aim_and_target()
        assert target_block is not None and target_block[0] == pillar_x
        assert ax == pytest.approx(target_x - px, abs=0.05)
        assert az == pytest.approx(target_z - pz, abs=0.05)

        # 3) 4각 Q/E 회전 시 모든 활성 구름이 플레이어 전방(카메라 맞은편, rel_fwd > 0)에 배치되어야 함
        for yaw_deg in (45.0, 135.0, 225.0, 315.0):
            app.world_renderer.cam_yaw = yaw_deg
            app.world_renderer.sync(app.sim, initial_burst=False)
            yaw_rad = math.radians(yaw_deg)
            fwd_x, fwd_z = math.sin(yaw_rad), math.cos(yaw_rad)
            clouds = getattr(app.world_renderer, "_cloud_nodes", ())
            assert len(clouds) > 0
            for entry in clouds:
                c_ent = entry["ent"]
                if not getattr(c_ent, "enabled", True):
                    continue
                rel_fwd = (c_ent.x - px) * fwd_x + (c_ent.z - pz) * fwd_z
                assert rel_fwd > 0.0, f"yaw={yaw_deg}: 구름이 카메라 앞쪽을 가림 (rel_fwd={rel_fwd:.2f})"


def test_t7_musical_bgm_v3_and_audio_player_volume_dirty_check(
    tmp_path: Path,
) -> None:
    """IMP-F015: SYNTH_VERSION=3 멀티바 음악 루프 품질(길이·동적 RMS·루프 심) 및 60Hz setVolume 중복 차단을 검증한다."""
    assert synth.SYNTH_VERSION == 3
    specs = synth._build_specs()
    ambient_names = (
        "ambient_meadow",
        "ambient_forest",
        "ambient_mountain",
        "ambient_crystal",
        "ambient_night",
        "ambient_boss",
    )
    for name in ambient_names:
        samples = specs[name]()
        dur = len(samples) / synth.SAMPLE_RATE
        assert dur >= 12.0, f"{name} 길이가 너무 짧음: {dur:.2f}s"
        assert abs(samples[0] - samples[-1]) < 0.03, f"{name} 루프 경계 불연속: {abs(samples[0] - samples[-1]):.4f}"
        win = synth.SAMPLE_RATE // 2
        rms_vals = []
        for start in range(0, len(samples) - win, win):
            chunk = samples[start : start + win]
            rms_vals.append(math.sqrt(sum(v * v for v in chunk) / win))
        assert max(rms_vals) / max(1e-6, min(rms_vals)) >= 1.5, f"{name} RMS 변화 부족(정적 드론 의심)"

    # AudioPlayer 60Hz 중복 setVolume 호출 차단 검증
    with load_with_render_stubs(["voxel_frontier.render.audio_player"]) as (mods, _env):
        ap_mod = mods["voxel_frontier.render.audio_player"]
        vol_calls: list[float] = []

        class _SpyClip:
            READY = 1
            PLAYING = 2

            def __init__(self) -> None:
                self.volume = 0.0
                self.playing = False
                self.loop = False

            def status(self) -> int:
                return self.PLAYING if self.playing else self.READY

            def setLoop(self, flag: bool) -> None:
                self.loop = flag

            def play(self) -> None:
                self.playing = True

            def stop(self) -> None:
                self.playing = False

            def setVolume(self, v: float) -> None:
                self.volume = v
                vol_calls.append(v)

        class _SpyLoader:
            def __init__(self) -> None:
                self.clip = _SpyClip()

            def loadSfx(self, _path):
                return self.clip

        wav_path = tmp_path / "ambient_meadow.wav"
        wav_path.write_bytes(b"RIFF")
        loader = _SpyLoader()
        player = ap_mod.AudioPlayer({"ambient_meadow": wav_path}, loader=loader)
        vol_calls.clear()

        player.set_ambient("ambient_meadow")
        initial_calls = len(vol_calls)
        assert initial_calls == 1
        for _ in range(60):
            player.set_ambient("ambient_meadow")
        assert len(vol_calls) == initial_calls, f"동일 트랙/볼륨 60회 호출에서 setVolume 중복 발생: {len(vol_calls)}"

        player.set_bgm_volume(0.5)
        assert len(vol_calls) == initial_calls + 1


def test_t7_hud_dirty_check_idle_hurt_flash_and_minimap_facing_arrow() -> None:
    """DBG-F021 / IMP-F016: HUD .text dirty-check 0쓰기, _hurt_flash 유휴 비활성, 미니맵 4방향 시야 화살표·양자화 캐시를 검증한다."""
    with load_with_render_stubs(["voxel_frontier.render.ui_theme", "voxel_frontier.render.hud"]) as (mods, _env):
        hud_mod = mods["voxel_frontier.render.hud"]
        theme_mod = mods["voxel_frontier.render.ui_theme"]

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
            on_craft=lambda _rid: None,
            on_select_hotbar=lambda _idx: None,
            on_inv_click=lambda _sec, _idx: None,
            on_chest_click=lambda _idx: None,
            on_waypoint_teleport=lambda _sid: None,
            on_upgrade_gear=lambda _slot: None,
            on_toggle_mute=lambda: False,
            on_unequip=lambda _slot: None,
            on_sfx_volume=lambda _d: None,
            on_bgm_volume=lambda _d: None,
            on_toggle_fullscreen=lambda: False,
            on_toggle_fps=lambda: False,
            on_use_skill=lambda _sid: None,
        )
        sim = _make_sim()
        sim.monsters.clear()
        sim.mode = GameMode.PLAYING
        hud.show_playing()

        # 1) _hurt_flash 초기 비활성 -> flash_hurt() 활성 -> 타이머 만료 후 비활성
        assert hud._hurt_flash.enabled is False
        hud.flash_hurt()
        assert hud._hurt_flash.enabled is True
        hud.update_hud(sim, 0.30)
        hud.update_hud(sim, 0.016)
        assert hud._hurt_flash.enabled is False

        # 2) 연속 프레임 동일 상태에서 모든 HUD Text/Button의 .text 대입 0회
        hud.update_hud(sim, 0.016)
        writes = 0

        class _CountingProxy:
            def __init__(self, inner) -> None:
                object.__setattr__(self, "_inner", inner)

            def __getattr__(self, name):
                return getattr(object.__getattribute__(self, "_inner"), name)

            def __setattr__(self, name, value):
                nonlocal writes
                if name == "text":
                    writes += 1
                setattr(object.__getattribute__(self, "_inner"), name, value)

        hud._lv_txt = _CountingProxy(hud._lv_txt)
        hud._atk_txt = _CountingProxy(hud._atk_txt)
        hud._hp_txt = _CountingProxy(hud._hp_txt)
        hud._coord_txt = _CountingProxy(hud._coord_txt)
        hud._tracker_txt = _CountingProxy(hud._tracker_txt)
        hud._day_txt = _CountingProxy(hud._day_txt)
        hud._hotbar_texts = [_CountingProxy(n) for n in hud._hotbar_texts]
        hud._skill_btns = [(sid, kl, _CountingProxy(btn)) for sid, kl, btn in hud._skill_btns]

        hud.update_hud(sim, 0.016)
        assert writes == 0, f"동일 상태 연속 프레임에서 .text가 {writes}회 재대입됨"

        # 3) 미니맵 4방향 cam_yaw 시야 화살표 검증 (중앙 [16,16]은 플레이어 마커 유지, 3x3 내부 3픽셀 화살촉 표시)
        sim.player.pos = Vec3(0.0, 17.0, 0.0)
        expected_chevrons = {
            45.0: frozenset({(17, 15), (17, 16), (16, 15)}),   # NE (+X, -my)
            135.0: frozenset({(17, 17), (17, 16), (16, 17)}),  # SE (+X, +my)
            225.0: frozenset({(15, 17), (15, 16), (16, 17)}),  # SW (-X, +my)
            315.0: frozenset({(15, 15), (15, 16), (16, 15)}),  # NW (-X, -my)
        }
        arrow_sets: list[frozenset[tuple[int, int]]] = []
        for yaw_deg, expected_pts in expected_chevrons.items():
            hud.cam_yaw = yaw_deg
            hud._refresh_minimap(sim)
            px = hud._minimap_img.load()
            assert px[16, 16] == theme_mod.MINIMAP_PLAYER_RGBA
            arrow_pixels = frozenset(
                (x, y)
                for y in range(14, 19)
                for x in range(14, 19)
                if px[x, y] == theme_mod.MINIMAP_ARROW_RGBA
            )
            assert arrow_pixels == expected_pts
            arrow_sets.append(arrow_pixels)
        assert len(set(arrow_sets)) == 4

        # 4) 4블록 양자화: 1~2블록 보행은 베이스 지형 캐시 키를 무효화하지 않음
        hud._refresh_minimap(sim)
        key0 = hud._minimap_cache_key
        sim.player.pos = Vec3(2.0, 17.0, 2.0)
        hud._refresh_minimap(sim)
        assert hud._minimap_cache_key == key0

        # 5) nearest_biome_direction 청크 캐시 히트 검증
        sim.nearest_biome_direction(BiomeId.ANCIENT_CRYSTAL)
        t0 = time.perf_counter()
        for _ in range(20):
            sim.nearest_biome_direction(BiomeId.ANCIENT_CRYSTAL)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert elapsed_ms < 5.0, f"바이옴 나침반 캐시 20회 호출이 너무 느림: {elapsed_ms:.2f}ms"


def test_t7_crop_hydration_cache_raycast_unloaded_and_chunk_budget() -> None:
    """DBG-F021 / DBG-F022: 작물 수분 캐시(물 배치 시 즉시 무효화), raycast_voxel 비로드 청크 보호, 청크 생성 버짓을 검증한다."""
    sim = _make_sim(4242)
    sim.monsters.clear()
    base_x, base_z = 2, 2
    sy = sim.world.get_surface_y(base_x, base_z)

    for i in range(20):
        cx, cz = base_x + (i % 5), base_z + (i // 5)
        sim.world.set_block(cx, sy - 1, cz, BlockId.DIRT)
        sim.world.set_block(cx, sy, cz, BlockId.AIR)
        sim.crops[(cx, sy, cz)] = CropState(x=cx, y=sy, z=cz, crop_id="wheat_seed", stage=0)

    update_crops(sim, 0.05)
    t0 = time.perf_counter()
    for _ in range(60):
        update_crops(sim, 1.0 / 60.0)
    assert (time.perf_counter() - t0) * 1000.0 < 15.0

    crop0 = sim.crops[(base_x, sy, base_z)]
    assert crop0.hydrated is False
    sim.world.set_block(base_x - 1, sy - 1, base_z, BlockId.WATER)
    update_crops(sim, 0.016)
    assert crop0.hydrated is True

    before_chunks = set(sim.world.chunks.keys())
    raycast_voxel(Vec3(400.0, 20.0, 400.0), Vec3(1.0, -0.2, 0.0), 32.0, sim.world)
    assert set(sim.world.chunks.keys()) == before_chunks

    world2 = WorldMap(seed=4242)
    added, _ = world2.update_loaded_chunks(0.0, 0.0, load_radius=3, max_new_chunks=2)
    assert len(added) == 2
    assert len(world2.chunks) == 2


def test_t7_mesher_decor_budget_double_sided_false_shader_cache_and_vfx_pooling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DBG-F022: 경량 꽃/덤불 메시, 청크 double_sided=False, 셰이더 벡터 캐시, VFX 엔티티 풀링 및 정지 그림자 캐시를 검증한다."""
    world = WorldMap(seed=4242)
    world.update_loaded_chunks(0.0, 0.0, load_radius=2)
    total_tris = 0
    for chunk in world.chunks.values():
        bufs = build_chunk_mesh(world, chunk.cx, chunk.cz)
        total_tris += len(bufs.solid.triangles)
    assert total_tris > 0

    single_w = WorldMap(seed=99)
    ch = single_w.ensure_chunk(0, 0)
    ch.blocks[:] = bytearray(len(ch.blocks))
    ch.set(8, 10, 8, BlockId.FLOWER_PATCH)
    flower_bufs = build_chunk_mesh(single_w, 0, 0)
    assert len(flower_bufs.solid.triangles) <= 24

    ch.blocks[:] = bytearray(len(ch.blocks))
    ch.set(8, 10, 8, BlockId.BERRY_BUSH)
    berry_bufs = build_chunk_mesh(single_w, 0, 0)
    assert len(berry_bufs.solid.triangles) <= 24

    with load_with_render_stubs(
        [
            "voxel_frontier.render.world_renderer",
            "voxel_frontier.render.entity_renderer",
        ]
    ) as (mods, env):
        from voxel_frontier.render import atlas, shaders as sh_mod, vfx as vfx_mod

        wr_mod = mods["voxel_frontier.render.world_renderer"]
        er_mod = mods["voxel_frontier.render.entity_renderer"]

        atlas_path = atlas.ensure_voxel_atlas(tmp_path / "atlas.png")
        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        sim = _make_sim()
        wr.sync(sim, initial_burst=True)
        assert len(wr.chunk_nodes) > 0
        for solid_ent, water_ent in wr.chunk_nodes.values():
            if solid_ent is not None:
                assert solid_ent.double_sided is False
            if water_ent is not None:
                assert water_ent.double_sided is False

        c1 = sh_mod._get_p3d_vec_classes()
        c2 = sh_mod._get_p3d_vec_classes()
        assert c1 == c2 and sh_mod._P3D_VEC_CACHE is not None

        er = er_mod.EntityRenderer()
        root = er.root
        particles: list = []
        vfx_mod.spawn_burst(root, particles, 0.0, 1.0, 0.0, "#FACC15", 8)
        vfx_mod.spawn_ring_vfx(root, particles, 0.0, 1.0, 0.0, "#38BDF8", 2.5)
        vfx_mod.spawn_slash_arc(root, particles, 0.0, 1.0, 0.0, 45.0, "iron_sword")
        assert len(particles) == 10
        first_ids = {id(pt.ent) for pt in particles}

        vfx_mod.update_particles(particles, 5.0)
        assert len(particles) == 0

        vfx_mod.spawn_burst(root, particles, 1.0, 1.0, 1.0, "#FACC15", 8)
        vfx_mod.spawn_ring_vfx(root, particles, 1.0, 1.0, 1.0, "#38BDF8", 2.5)
        vfx_mod.spawn_slash_arc(root, particles, 1.0, 1.0, 1.0, 90.0, "iron_sword")
        second_ids = {id(pt.ent) for pt in particles}
        assert second_ids == first_ids
        vfx_mod.clear_pool(root)

        sim.monsters.clear()
        er.sync(sim, 0.016, None, None)
        ground_calls = 0
        orig_find = er_mod._find_ground_y_below

        def _spy_find(*args, **kwargs):
            nonlocal ground_calls
            ground_calls += 1
            return orig_find(*args, **kwargs)

        monkeypatch.setattr(er_mod, "_find_ground_y_below", _spy_find)
        er.sync(sim, 0.016, None, None)
        assert ground_calls == 0
        er.clear()
