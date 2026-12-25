"""그래픽 및 물리효과 업그레이드 Tier 4 실전 엔드투엔드 시나리오 테스트 (6개).

실제 `LOAD_RADIUS=3` 멀티시스템 헤드리스 루프와 `SimulationEngine` + `VoxelWorldRenderer` +
`EntityRenderer` + `HudController` + `VoxelFrontierApp` + `SaveStore` 전체 프레임
프레젠테이션 통합 파이프라인 및 `--self-check` 서브프로세스 검증을 수행한다.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from PIL import Image
import pytest

from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.types import (
    CURRENT_SCHEMA_VERSION,
    BlockId,
    GameMode,
    InputState,
    ItemStack,
    Vec3,
)
from voxel_frontier.data.catalog import ITEMS, tr
from voxel_frontier.game.entities import CropState
from voxel_frontier.game.save_store import SaveStore
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render import atlas
from voxel_frontier.world.mesher import build_chunk_mesh

from ._ast_helpers import REPO_ROOT
from .conftest import (
    DEFAULT_SEED,
    SEED_4242_BIOME_DRY_POS,
    SEED_4242_SPAWN_Y,
    give_items,
    make_sim,
    put_structure,
    step_sim,
)
from .test_gfx_phys_tier1 import (
    _carve_water_pool,
    _clear_flat_pad,
    _collect_cues_over,
    _effective_alpha,
    _equip_hotbar,
    _find_hud_vignette,
    _find_quality_button,
    _is_finite_vec,
    _make_full_stub_app,
    _pos_z,
    active_render_stubs,
)


def test_gp_t4_scenario_kinetic_traversal_water_combat_boss_and_save_roundtrip(
    tmp_path: Path,
) -> None:
    """실전 시나리오 1: 계단/눈 활주/무낙하피해 → 강 부력·도약 → 근접/탄도 활 전투 → 보스 P2 격파 → SaveStore 왕복."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y

    # 1. 지형 코스: wood_stairs + SNOW 테라스 + STONE 벽
    _clear_flat_pad(sim.world, -2, 12, -2, 4, sy - 1, floor_block=BlockId.SNOW, air_top=sy + 6)
    put_structure(sim, "wood_stairs", 3, sy, 0)
    for wx in range(4, 10):
        sim.world.set_block(wx, sy, 0, BlockId.SNOW, record_delta=False)
    sim.world.set_block(10, sy + 1, 0, BlockId.STONE, record_delta=False)
    sim.world.set_block(10, sy + 2, 0, BlockId.STONE, record_delta=False)

    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    step_sim(sim, 1.2, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.player.pos.y >= float(sy + 1) - 0.06
    assert sim.player.pos.x <= 10.0 - 0.31 + 0.03

    # 고공 낙하: 0 HP 피해 + land 큐
    sim.player.hp = 100.0
    sim.player.pos = Vec3(0.5, float(sy) + 14.0, 0.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = False
    sim.consume_physics_cues()
    _, fall_cues = _collect_cues_over(sim, 1.5, InputState())
    assert sim.player.hp == pytest.approx(100.0)
    assert any(c.kind == "land" for c in fall_cues)

    # 2. 수중 부력 + 스플래시 + 해안 도약
    _carve_water_pool(sim.world, 3, 7, 6, 10, water_bottom=11, water_top=14, air_top=20)
    for wz in range(6, 11):
        sim.world.set_block(8, 14, wz, BlockId.GRASS, record_delta=False)
        for wy in range(15, 20):
            sim.world.set_block(8, wy, wz, BlockId.AIR, record_delta=False)
    sim.player.pos = Vec3(5.5, 16.2, 8.5)
    sim.consume_physics_cues()
    _, swim_cues = _collect_cues_over(sim, 1.5, InputState())
    assert any(c.kind == "water_splash" for c in swim_cues)
    assert sim.player.pos.y >= 13.0
    step_sim(sim, 1.4, InputState(move_right=1.0, jump_held=True, camera_yaw_deg=0.0))
    assert sim.player.pos.y >= 14.9 and sim.player.in_water is False

    # 3. 근접 넉백 + 드롭 바운스/호밍 + 탄도 wood_bow(18 dmg)
    _clear_flat_pad(sim.world, -2, 16, -2, 16, sy - 1)
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    _equip_hotbar(sim, "iron_sword", 1, slot=0)
    slime = sim._spawn_monster("slime", 2, 0, is_raider=False)
    assert slime is not None
    slime.pos = Vec3(1.8, float(sy) + 0.02, 0.5)
    sim.step(0.05, InputState(primary_pressed=True, aim_dir_x=1.0, aim_dir_z=0.0))
    assert slime.kb_vel_x > 0.5 or slime.hp <= 0

    sim.monsters.clear()
    golem = sim._spawn_monster("rock_golem", 0, 5, is_raider=False)
    assert golem is not None
    golem.pos = Vec3(0.5, float(sy) + 0.02, 5.0)
    golem_hp0 = golem.hp
    _equip_hotbar(sim, "wood_bow", 1, slot=0)
    sim.player.attack_cooldown = 0.0
    sim.player.combo_step = 0
    sim.player.combo_timer = 0.0
    sim.player.stamina = 100.0
    sim.step(0.05, InputState(primary_pressed=True, aim_dir_x=0.0, aim_dir_z=1.0))
    step_sim(sim, 0.50, InputState())
    assert golem_hp0 - golem.hp == 18

    # 4. 산악 골렘 보스 P2 바위 탄막·AoE 격파 및 트로피 획득
    sim.monsters.clear()
    sim.summon_boss("mountain_golem_boss", [])
    boss = sim.active_boss()
    assert boss is not None
    boss.pos = Vec3(0.5, float(sy) + 0.02, 6.0)
    boss.hp = boss.max_hp * 0.40
    boss.boss_phase = 2
    boss.boss_skill_timer = 0.01
    step_sim(sim, 0.25, InputState())
    assert any(p.owner == "enemy" and p.gravity > 0.0 for p in sim.projectiles)

    # 보스 처치 후 트로피 드롭 수집
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 5.5)
    defeat_evs: list[Any] = []
    sim._damage_monster(boss, 5000, 1.0, 0.5, 5.5, 0.0, False, defeat_evs)
    assert any(e.kind == EventKind.BOSS_DEFEATED for e in defeat_evs)
    assert "mountain_golem_boss" in sim.player.defeated_bosses
    step_sim(sim, 0.40, InputState())
    assert sim.inventory.count_item("mountain_trophy") >= 1

    # 5. SaveStore 저장 및 재로드 검증 (스키마 v3 + 임시 필드 0 + 상태 연속성)
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("시나리오1", seed=DEFAULT_SEED)
    snap = sim.export_snapshot()
    assert CURRENT_SCHEMA_VERSION == 3
    assert "impulse_x" not in snap.player and "swim_submersion" not in snap.player
    assert store.save_world(meta, snap).ok is True

    loaded = store.load_world(meta.slot_id)
    assert loaded is not None
    rt = SimulationEngine(loaded[0], snapshot=loaded[1])
    assert "mountain_golem_boss" in rt.player.defeated_bosses
    assert rt.inventory.count_item("mountain_trophy") >= 1
    assert rt.player.impulse_x == pytest.approx(0.0)
    assert rt.player.land_impact == pytest.approx(0.0)


def test_gp_t4_scenario_vehicles_fishing_defense_siege_and_mesher_buffers() -> None:
    """실전 시나리오 2: 경사 광산 수레 + 나룻배 + 물리 낚시 + 메셔 시각 버퍼 + 야간 습격 방어 통합 루프."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y

    # 1. 경사 광산 수레 가속/기울기/스파크/무인 활주
    _clear_flat_pad(sim.world, -1, 16, -1, 2, sy - 1, air_top=sy + 6)
    for rx in range(0, 4):
        sim.world.set_block(rx, sy, 0, BlockId.STONE, record_delta=False)
        put_structure(sim, "rail_track", rx, sy + 1, 0)
    for rx in range(4, 15):
        put_structure(sim, "rail_track", rx, sy, 0)
    sim.player.pos = Vec3(1.5, float(sy + 1) + 0.02, 0.5)
    _equip_hotbar(sim, "minecart", 1, slot=0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(1, sy + 1, 0)))
    cart = next(iter(sim.vehicles.values()))
    sim.interact_nearest()
    cx0 = cart.pos.x
    step_sim(sim, 0.25, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert cart.pos.x - cx0 > 1.5
    step_sim(sim, 0.40, InputState(move_right=1.0, camera_yaw_deg=0.0))
    sim.interact_nearest()
    cx_dis = cart.pos.x
    step_sim(sim, 0.60, InputState())
    assert cart.pos.x > cx_dis + 0.15

    # 2. 나룻배 물보라·부유 + 낚시 포물선·입질·포획
    _carve_water_pool(sim.world, 2, 12, 4, 12, water_bottom=11, water_top=14, air_top=20)
    for wz in range(4, 13):
        sim.world.set_block(1, 14, wz, BlockId.GRASS, record_delta=False)
        for wy in range(15, 20):
            sim.world.set_block(1, wy, wz, BlockId.AIR, record_delta=False)
    sim.player.pos = Vec3(4.5, 15.0, 8.5)
    _equip_hotbar(sim, "rowboat", 1, slot=0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(4, 14, 8)))
    boat = [v for v in sim.vehicles.values() if v.kind == "rowboat"][0]
    sim.interact_nearest()
    bx0 = boat.pos.x
    _, boat_cues = _collect_cues_over(sim, 0.25, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert boat.pos.x - bx0 > 1.0
    assert any(c.kind == "water_wake" for c in boat_cues)
    sim.interact_nearest()

    sim.player.pos = Vec3(1.5, 15.05, 8.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = True
    _equip_hotbar(sim, "fishing_rod", 1, slot=0)
    sim.step(0.05, InputState(secondary_pressed=True, aim_dir_x=1.0, aim_dir_z=0.0))
    assert sim.fishing.phase == "waiting"
    step_sim(sim, 0.45, InputState())
    idle_tension = float(sim.fishing.line_tension)
    sim.fishing.wait_timer = 0.01
    max_bite_tension = 0.0
    for _ in range(6):
        sim.step(0.05, InputState())
        max_bite_tension = max(max_bite_tension, float(sim.fishing.line_tension))
    assert sim.fishing.phase == "bite"
    assert max_bite_tension > 0.25
    assert max_bite_tension > idle_tension
    assert max_bite_tension <= 1.0 + 1e-6
    fish_before = sim.inventory.count_item("raw_fish")
    sim.interact_nearest()
    assert sim.inventory.count_item("raw_fish") == fish_before + 1

    # 3. 메셔 버퍼(캐노피 그림자·발광 수정·해안선 물·풍성한 식생)
    sim.world.set_block(12, 20, 12, BlockId.GRASS, record_delta=False)
    sim.world.set_block(12, 21, 12, BlockId.FLOWER_PATCH, record_delta=False)
    sim.world.set_block(14, 20, 12, BlockId.CRYSTAL_BLOCK, record_delta=False)
    for wx in (12, 14):
        for wy in range(22, 27):
            sim.world.set_block(wx, wy, 12, BlockId.AIR, record_delta=False)
    buf = build_chunk_mesh(sim.world, 0, 0)
    crys_a = [
        c[3] for v, n, c in zip(buf.solid.vertices, buf.solid.normals, buf.solid.colors)
        if n[1] > 0.5 and 14.0 <= v[0] <= 15.0 and abs(v[1] - 21.0) < 0.05 and 12.0 <= v[2] <= 13.0
    ]
    assert crys_a and all(a <= 0.5 + 1e-4 for a in crys_a)
    assert any(c[3] >= 0.88 for c in buf.water.colors)

    # 4. 방어 습격전: 포탑 18 고정 피해 + 가시 도약 + 감속 + 큐 상한 <= 64
    sim.structures.clear()
    sim.monsters.clear()
    _clear_flat_pad(sim.world, -1, 10, -2, 2, sy - 1)
    put_structure(sim, "arrow_turret", 0, sy, 0)
    put_structure(sim, "spike_trap", 5, sy, 0)
    put_structure(sim, "slow_trap", 4, sy, 0)
    raider = sim._spawn_monster("rock_golem", 5, 0, is_raider=True)
    assert raider is not None
    raider.pos = Vec3(5.5, float(sy) + 0.02, 0.5)
    hp0 = raider.hp
    step_sim(sim, 1.0, InputState())
    assert hp0 - raider.hp >= 32
    assert len(sim.consume_physics_cues()) <= 64


def test_gp_t4_scenario_full_presentation_showcase_lifecycle_stubbed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """실전 시나리오 3: 스텁 전체 프레임 VoxelFrontierApp 라이프사이클(_enter_world → 25프레임 쇼케이스 → 품질 토글 → return_to_title)."""
    before_ursina = sys.modules.get("ursina")
    before_p3d = sys.modules.get("panda3d")
    before_p3d_core = sys.modules.get("panda3d.core")
    before_app = sys.modules.get("voxel_frontier.app")
    before_wr = sys.modules.get("voxel_frontier.render.world_renderer")
    before_er = sys.modules.get("voxel_frontier.render.entity_renderer")

    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.app as app_mod
        import voxel_frontier.render.entity_renderer as er_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        assert tracker.env.scene.fog_density == (56.0, 118.0)
        assert app.world_renderer.sun.shadows is False
        assert all(len(pl._light.attenuations) >= 1 for pl in app.world_renderer.light_pool)

        # 쇼케이스 요소 배치 후 다중 프레임 시뮬레이션 + 렌더링 + HUD + 카메라
        app._populate_demo_showcase()
        sim = app.sim
        sy = SEED_4242_SPAWN_Y
        wp = put_structure(sim, "waypoint_obelisk", 12, sy, 0)

        ursina_stub = sys.modules["ursina"]
        for frame in range(25):
            ursina_stub.time.dt = 0.04
            if frame == 2:
                app._edges["space"] = True
            elif frame == 5:
                app._edges["shift"] = True
                ursina_stub.held_keys["d"] = 1
            elif frame == 8:
                ursina_stub.held_keys["d"] = 0
                app._edges["r"] = True  # whirlwind
            elif frame == 12:
                sim.player.hp = 20.0
                app._dispatch_events([make_event(EventKind.BOSS_AOE, pos=[sim.player.pos.x, sim.player.pos.y, sim.player.pos.z], radius=5.0)])
            elif frame == 16:
                app.hud.show_paused()
                btn = _find_quality_button(app.hud)
                btn.on_click()  # medium
                btn = _find_quality_button(app.hud)
                btn.on_click()  # high
                app.resume_playing(play_sfx=False)
            elif frame == 20:
                app.teleport_waypoint(wp.struct_id)

            app._update()
            assert _is_finite_vec(tracker.env.camera.position)
            assert math.isfinite(float(tracker.env.camera.fov))
            assert len(app.entity_renderer.particles) <= getattr(app.entity_renderer, "MAX_PARTICLES", er_mod.MAX_PARTICLES)
            assert len(app.entity_renderer.float_texts) <= getattr(app.entity_renderer, "MAX_FLOAT_TEXTS", er_mod.MAX_FLOAT_TEXTS)
            assert sim.consume_physics_cues() == []

        # Z-정렬 불변식 유지
        play_min_z = min(_pos_z(c) for c in app.hud.play_root.iter_descendants())
        assert _pos_z(app.hud.modal_root) < play_min_z
        assert _pos_z(app.hud.toast_root) < _pos_z(app.hud.modal_root) - 0.05
        assert _pos_z(app.hud._hurt_flash) < _pos_z(app.hud.toast_root)

        # 타이틀 복귀 및 정확한 리셋 계약 검증
        app.return_to_title()
        assert app.sim is None and app.mode == GameMode.TITLE
        assert len(app.entity_renderer.particles) == 0
        assert len(app.world_renderer.chunk_nodes) == 0
        assert (
            app.world_renderer.sun.color.r,
            app.world_renderer.sun.color.g,
            app.world_renderer.sun.color.b,
        ) == pytest.approx((255 / 255.0, 248 / 255.0, 232 / 255.0), abs=1e-3)

    # 컨텍스트 종료 후 sys.modules 실행 순서 무관 원복(누수 0)
    assert sys.modules.get("ursina") is before_ursina
    assert sys.modules.get("panda3d") is before_p3d
    assert sys.modules.get("panda3d.core") is before_p3d_core
    assert sys.modules.get("voxel_frontier.app") is before_app
    assert sys.modules.get("voxel_frontier.render.world_renderer") is before_wr
    assert sys.modules.get("voxel_frontier.render.entity_renderer") is before_er


def test_gp_t4_scenario_biome_expedition_and_dynamic_atmosphere_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """실전 시나리오 4: 4개 바이옴 원정 및 낮→황혼→밤→새벽 순환에 따른 조명·안개·셰이더·살아있는 구조물·발걸음 파이프라인."""
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        sim = app.sim
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y

        put_structure(sim, "campfire", 1, sy, 0, activated=True)
        sim.world.set_block(2, sy - 1, 2, BlockId.FARMLAND, record_delta=False)
        sim.crops[(2, sy, 2)] = CropState("wheat", 2, sy, 2, stage=2, growth=0.5)

        ambient_samples: set[tuple[int, int, int]] = set()
        biome_order = ("meadow_river", "forest", "rock_snow_mountain", "ancient_crystal")
        tods = (0.20, 0.62, 0.80, 0.05)

        for bname, tod in zip(biome_order, tods):
            bx, bz = SEED_4242_BIOME_DRY_POS[bname]
            sim.clock.time_of_day = tod
            sim.player.pos = Vec3(float(bx) + 0.5, float(sim.world.get_surface_y(bx, bz)) + 0.05, float(bz) + 0.5)
            for _ in range(3):
                sim.play_seconds += 0.25
                app.world_renderer.sync(sim, initial_burst=False)
                app.entity_renderer.sync(sim, 0.05, None, None)
                app._update_camera(0.05, snap=False)
                app.hud.update_hud(sim, 0.05)
            ac = app.world_renderer.ambient.color
            ambient_samples.add((round(ac.r * 255), round(ac.g * 255), round(ac.b * 255)))

        assert len(ambient_samples) >= 3, f"바이옴/시간대별 조명 변화 부족: {ambient_samples}"
        assert tracker.env.scene.fog_density == (56.0, 118.0)


def test_gp_t4_scenario_combat_siege_presentation_and_death_recovery_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """실전 시나리오 5: 보스전 저체력 비네트 → 사망·묘비 단일 비컨 → 모닥불 부활(snap=True·트라우마 초기화) → 묘비 회수."""
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        sim = app.sim
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y
        _clear_flat_pad(sim.world, -4, 10, -4, 10, sy - 1)

        # 모닥불 앵커 활성화 + 자원 보유
        put_structure(sim, "campfire", 1, sy, 0, activated=False)
        sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
        sim.interact_nearest()
        give_items(sim, {"planks": 20})

        # 저체력 -> 비네트 확인(8틱 감쇠 수렴) -> 치명적 피해 -> 사망 및 묘비 생성
        sim.player.pos = Vec3(5.5, float(sy) + 0.02, 5.5)
        sim.player.hp = 15.0
        sim.player.hit_inv_timer = 0.0
        for _ in range(8):
            app.hud.update_hud(sim, 0.05)
        vignette = _find_hud_vignette(app.hud)
        assert vignette is not None and _effective_alpha(vignette) > 0.05

        dead_evs: list[Any] = []
        sim._damage_player(50, dead_evs)
        dead_evs.extend(sim.step(0.05, InputState()))
        app.entity_renderer.handle_events(dead_evs)
        app._dispatch_events(dead_evs)
        assert sim.mode == GameMode.DEAD
        assert len(sim.gravestones) == 1

        # 저체력/사망 프레젠테이션 비네트 유지 검증 (G5 계약)
        assert _find_hud_vignette(app.hud) is vignette

        app.world_renderer.sync(sim, initial_burst=False)
        gid = sim.gravestones[0].stone_id
        beacons = [
            c for c in app.world_renderer.grave_nodes[gid].iter_descendants()
            if c.scale.y >= 5.0 and c.transparent and c.unlit
        ]
        assert len(beacons) == 1

        # 부활: 트라우마/흔들림 초기화 + 카메라 snap=True 복귀
        app.respawn_player()
        assert app.mode == GameMode.PLAYING
        assert app._shake_timer == pytest.approx(0.0)
        assert app._hit_stop == pytest.approx(0.0)
        assert _is_finite_vec(tracker.env.camera.position)

        # 묘비 위치로 이동해 F 상호작용으로 회수
        gpos = sim.gravestones[0].pos
        sim.player.pos = Vec3(gpos.x, gpos.y + 0.02, gpos.z)
        rec_evs = sim.step(0.05, InputState(interact_pressed=True))
        rec_evs.extend(step_sim(sim, 0.10, InputState()))
        assert any(e.kind == EventKind.GRAVESTONE_RECOVERED for e in rec_evs)
        assert len(sim.gravestones) == 0


def test_gp_t4_scenario_headless_self_check_atlas_v3_audio_29_and_clean_logs(
    tmp_path: Path,
) -> None:
    """실전 시나리오 6: 깨끗한 서브프로세스 `--self-check`가 v3 아틀라스(256x256 RGBA)·29 WAV·클린 로그를 검증한다."""
    sc_home = tmp_path / "sc_home"
    env = dict(os.environ)
    env["VOXEL_FRONTIER_HOME"] = str(sc_home)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    proc = subprocess.run(
        [sys.executable, "-m", "voxel_frontier", "--self-check"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"--self-check 실패(rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    log_file = sc_home / "logs" / "voxel_frontier.log"
    assert log_file.exists(), "self-check 로그 파일이 생성되지 않음"
    log_text = log_file.read_text(encoding="utf-8")
    assert "self-check OK" in log_text
    assert "Traceback" not in log_text
    assert "[ERROR]" not in log_text and "[CRITICAL]" not in log_text
    assert not (sc_home / "saves").exists(), "--self-check에서 saves/ 디렉터리가 생성되어서는 안 됨"

    atlas_file = sc_home / ".cache" / "voxel_atlas.png"
    assert atlas_file.exists(), ".cache/voxel_atlas.png 미생성"
    with Image.open(atlas_file) as img:
        assert img.format == "PNG" and img.mode == "RGBA" and img.size == (256, 256)
        assert img.info.get(atlas.ATLAS_VERSION_KEY) == "3"

    audio_dir = sc_home / ".cache" / "audio"
    wavs = sorted(audio_dir.glob("*.wav"))
    assert len(wavs) == 29, f"오디오 WAV 개수 불일치: {len(wavs)}"
    for w in wavs:
        raw = w.read_bytes()
        assert len(raw) > 44 and raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"
