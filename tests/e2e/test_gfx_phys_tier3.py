"""그래픽 및 물리효과 업그레이드 Tier 3 교차 기능 쌍별 상호작용 E2E 테스트 (10개).

물리 시뮬레이션(F1~F8)과 렌더링·셰이더·VFX·카메라·HUD·저장(F9~F15) 계층 간의
유기적 결합 상호작용을 요구사항 기반 블랙박스 관점으로 검증한다.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.types import BlockId, GameMode, InputState, Vec3
from voxel_frontier.data.catalog import BLOCKS, tr
from voxel_frontier.game.entities import CropState, ProjectileEntity
from voxel_frontier.render import atlas
from voxel_frontier.world.mesher import build_chunk_mesh

from .conftest import (
    SEED_4242_BIOME_DRY_POS,
    SEED_4242_SPAWN_Y,
    make_sim,
    put_structure,
    snapshot_roundtrip,
    step_sim,
)
from .test_gfx_phys_tier1 import (
    _carve_water_pool,
    _clear_flat_pad,
    _collect_cues_over,
    _collect_shader_inputs,
    _effective_alpha,
    _equip_hotbar,
    _find_hud_vignette,
    _find_quality_button,
    _is_finite_vec,
    _make_full_stub_app,
    _pos_z,
    active_render_stubs,
)


def test_gp_t3_water_wave_sync_rowboat_bobber_drops_and_mesher_shader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """파동 함수(sample_water_wave) ↔ 나룻배 부유 ↔ 낚시 찌 ↔ 부유 드롭 ↔ 수면 메셔/셰이더 연동을 검증한다."""
    from voxel_frontier.world.physics import sample_water_wave

    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "voxel_atlas.png")
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.render.world_renderer as wr_mod

        sim = make_sim()
        sim.monsters.clear()
        _carve_water_pool(sim.world, 2, 11, 2, 11, water_bottom=11, water_top=14, air_top=20)
        for wz in range(2, 12):
            sim.world.set_block(1, 14, wz, BlockId.GRASS, record_delta=False)
            for wy in range(15, 20):
                sim.world.set_block(1, wy, wz, BlockId.AIR, record_delta=False)

        # 나룻배 운행 + 물보라 + 파동 부유
        sim.player.pos = Vec3(4.5, 15.0, 6.5)
        _equip_hotbar(sim, "rowboat", 1, slot=0)
        sim.step(0.05, InputState(secondary_pressed=True, target_block=(4, 14, 6)))
        boat = next(iter(sim.vehicles.values()))
        sim.interact_nearest()
        sim.consume_physics_cues()

        bobs: list[float] = []
        wake_cues: list[Any] = []
        for _ in range(10):
            sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
            wake_cues.extend(sim.consume_physics_cues())
            bobs.append(boat.bob_offset)
        assert any(c.kind == "water_wake" for c in wake_cues)
        assert max(bobs) - min(bobs) > 0.002

        # 수면 부유 드롭 + 낚시 찌 파동 동기화
        sim.interact_nearest()
        sim.spawn_drop("wood_log", 1, Vec3(8.5, 16.0, 6.5))
        drop = sim.drops[-1]
        sim.player.pos = Vec3(1.5, 15.05, 6.5)
        _equip_hotbar(sim, "fishing_rod", 1, slot=0)
        sim.step(0.05, InputState(secondary_pressed=True, aim_dir_x=1.0, aim_dir_z=0.0))
        step_sim(sim, 1.5, InputState())
        assert drop.in_water is True and 14.2 <= drop.pos.y <= 15.3
        assert sim.fishing.active is True and sim.fishing.bobber_pos is not None
        assert math.isfinite(sample_water_wave(boat.pos.x, boat.pos.z, sim.play_seconds)[0])

        # 수면 메셔(해안선 포말 알파 >= 0.88 vs 내부 ~0.72) & 물 셰이더 동기화
        buf = build_chunk_mesh(sim.world, 0, 0)
        shore_a = [c[3] for v, n, c in zip(buf.water.vertices, buf.water.normals, buf.water.colors) if n[1] > 0.5 and abs(v[0] - 2.0) < 0.05]
        open_a = [c[3] for v, n, c in zip(buf.water.vertices, buf.water.normals, buf.water.colors) if n[1] > 0.5 and 5.0 <= v[0] <= 8.0 and 5.0 <= v[2] <= 8.0]
        assert shore_a and max(shore_a) >= 0.88
        assert open_a and min(open_a) == pytest.approx(0.72, abs=0.05)

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        wr.sync(sim, initial_burst=True)
        water_shaded = [e for e in tracker.entities if e.shader is not None]
        assert len({id(e.shader) for e in water_shaded}) >= 2


def test_gp_t3_boss_aoe_knockback_telegraph_trauma_shake_vignette_and_shockwave(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """보스 AoE ↔ 플레이어 방사형 넉백 ↔ 예고 링 ↔ 트라우마 흔들림 ↔ 저체력/보스 비네트 ↔ 충격파 계약을 통합 검증한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        sim = app.sim
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y
        _clear_flat_pad(sim.world, -6, 10, -6, 10, sy - 1)
        sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
        sim.player.hp = 100.0
        sim.player.impulse_x = 0.0
        sim.player.impulse_z = 0.0
        sim.player.hit_inv_timer = 0.0
        sim.consume_physics_cues()

        sim.summon_boss("forest_guardian", [])
        boss = sim.active_boss()
        assert boss is not None
        # dist=3.5 (> melee 2.8, < AoE 4.5) + 근접 공격 쿨다운으로 순수 AoE 검증
        boss.pos = Vec3(4.0, float(sy) + 0.02, 0.5)
        boss.attack_cooldown = 5.0
        boss.boss_phase = 2
        boss.hp = boss.max_hp * 0.40
        boss.boss_skill_timer = 0.55

        saw_telegraph = False
        saw_aoe_ring = False
        min_imp_x = 0.0
        shake_triggered = False

        for _ in range(40):
            evs = sim.step(0.05, InputState())
            cues = sim.consume_physics_cues()
            app.entity_renderer.handle_events(evs)
            app.entity_renderer.handle_physics_cues(cues, sim.world)
            app._dispatch_events(evs)
            app.world_renderer.sync(sim, initial_burst=False)
            app.entity_renderer.sync(sim, 0.05, None, None)
            app._update_camera(0.05, snap=False)
            app.hud.update_hud(sim, 0.05)

            if boss.telegraph_timer > 0.0 or any(c.kind == "telegraph" for c in cues):
                saw_telegraph = True
            min_imp_x = min(min_imp_x, float(sim.player.impulse_x))
            if any(e.kind == EventKind.BOSS_AOE for e in evs):
                rings = [pt for pt in app.entity_renderer.particles if pt.kind == "ring"]
                assert len(rings) == 1
                saw_aoe_ring = True
                if app._shake_timer > 0.0:
                    shake_triggered = True
                break

        assert saw_telegraph is True
        assert saw_aoe_ring is True
        assert sim.mode == GameMode.PLAYING
        assert sim.player.hp < 100.0
        assert min_imp_x < -1.0
        assert shake_triggered is True

        # 저체력(20%) + 활성 보스 상태 비네트 검증 (부드러운 알파 감쇠 수렴을 위해 8틱 갱신)
        sim.player.hp = sim.player.max_hp * 0.20
        for _ in range(8):
            app.hud.update_hud(sim, 0.05)
        vignette = _find_hud_vignette(app.hud)
        assert vignette is not None and _effective_alpha(vignette) > 0.05
        # Z-정렬 불변식 유지
        play_min_z = min(_pos_z(c) for c in app.hud.play_root.iter_descendants())
        assert _pos_z(app.hud.modal_root) < play_min_z


def test_gp_t3_dash_substepping_stairs_wall_afterimage_and_fov_kick(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """대시 ↔ 서브스텝 충돌 ↔ wood_stairs 스텝업 ↔ STONE 벽 차단 ↔ SNOW 마찰 ↔ 잔상·FOV 킥 연동을 검증한다."""
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        sim = app.sim
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y

        _clear_flat_pad(sim.world, -1, 12, -1, 2, sy - 1, floor_block=BlockId.SNOW, air_top=sy + 6)
        put_structure(sim, "wood_stairs", 5, sy, 0)
        for wx in range(6, 11):
            sim.world.set_block(wx, sy, 0, BlockId.SNOW, record_delta=False)
        sim.world.set_block(10, sy + 1, 0, BlockId.STONE, record_delta=False)
        sim.world.set_block(10, sy + 2, 0, BlockId.STONE, record_delta=False)

        sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
        sim.player.stamina = 100.0
        sim.player.dash_cooldown = 0.0
        app._update_camera(0.0, snap=True)
        fov_before = float(tracker.env.camera.fov)
        pt_before = len(app.entity_renderer.particles)

        # 대시 시작: FOV 킥 + 잔상/기울기
        evs = sim.step(0.05, InputState(dash_pressed=True, move_right=1.0, camera_yaw_deg=0.0))
        app.entity_renderer.handle_events(evs)
        app.entity_renderer.sync(sim, 0.05, None, None)
        app._update_camera(0.05, snap=False)
        for _ in range(3):
            sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
            app.entity_renderer.sync(sim, 0.05, None, None)
            app._update_camera(0.05, snap=False)
        fov_during_dash = float(tracker.env.camera.fov)
        assert abs(fov_during_dash - fov_before) > 0.10
        assert (len(app.entity_renderer.particles) > pt_before) or abs(app.entity_renderer._hero_torso.rotation_x) > 1.0

        # 계속 전진하여 wood_stairs 스텝업 -> STONE 벽에서 관통 없이 정지
        step_sim(sim, 1.4, InputState(move_right=1.0, camera_yaw_deg=0.0))
        assert sim.player.pos.y >= float(sy + 1) - 0.06
        assert sim.player.pos.x <= 10.0 - 0.31 + 0.03

        # SNOW 위에서 역방향 이동 후 키 해제 -> 미끄러짐 활주 확인
        step_sim(sim, 0.20, InputState(move_right=-1.0, camera_yaw_deg=0.0))
        x_rel = sim.player.pos.x
        step_sim(sim, 0.40, InputState())
        assert x_rel - sim.player.pos.x > 0.12


def test_gp_t3_biome_transition_mesher_tint_motes_fog_shader_and_lighting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """바이옴 전환(meadow_river -> forest -> ancient_crystal) ↔ 메셔 잔디 색조 ↔ 환경 입자 ↔ 조명/셰이더 유니폼을 검증한다."""
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "voxel_atlas.png")
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.render.world_renderer as wr_mod

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        sim = make_sim()
        sim.monsters.clear()

        palette_by_biome: dict[str, tuple[float, float, float]] = {}
        grass_rgb_by_biome: dict[str, tuple[float, float, float]] = {}

        for bname in ("meadow_river", "forest", "ancient_crystal"):
            bx, bz = SEED_4242_BIOME_DRY_POS[bname]
            sim.world.set_block(bx, 20, bz, BlockId.GRASS, record_delta=False)
            for wy in range(21, 27):
                sim.world.set_block(bx, wy, bz, BlockId.AIR, record_delta=False)
            cx, cz = bx // 16, bz // 16
            lx, lz = bx - cx * 16, bz - cz * 16
            buf = build_chunk_mesh(sim.world, cx, cz)
            tops = [
                c[:3]
                for v, n, c in zip(buf.solid.vertices, buf.solid.normals, buf.solid.colors)
                if n[1] > 0.5 and lx <= v[0] <= lx + 1.0 and abs(v[1] - 21.0) < 0.05 and lz <= v[2] <= lz + 1.0
            ]
            assert tops
            grass_rgb_by_biome[bname] = tuple(sum(c[i] for c in tops) / len(tops) for i in range(3))

            sim.player.pos = Vec3(float(bx) + 0.5, 21.05, float(bz) + 0.5)
            for _ in range(3):
                sim.play_seconds += 0.25
                wr.sync(sim, initial_burst=False)
            palette_by_biome[bname] = (wr.ambient.color.r, wr.ambient.color.g, wr.ambient.color.b)

        assert tracker.env.scene.fog_density == (56.0, 118.0)
        assert len(set(palette_by_biome.values())) >= 2
        assert max(
            abs(grass_rgb_by_biome["meadow_river"][i] - grass_rgb_by_biome["ancient_crystal"][i])
            for i in range(3)
        ) > 0.03


def test_gp_t3_graphics_quality_toggle_world_entity_hud_and_ko_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """일시정지 메뉴 그래픽 품질 토글(높음↔보통)이 VoxelWorldRenderer·EntityRenderer·HudController·ko.json을 일괄 동기화한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        wr_calls: list[str] = []
        er_calls: list[str] = []
        orig_wr_q = app.world_renderer.set_quality
        orig_er_q = app.entity_renderer.set_quality

        def _spy_wr(lvl: str) -> None:
            wr_calls.append(lvl)
            orig_wr_q(lvl)

        def _spy_er(lvl: str) -> None:
            er_calls.append(lvl)
            orig_er_q(lvl)

        app.world_renderer.set_quality = _spy_wr  # type: ignore[method-assign]
        app.entity_renderer.set_quality = _spy_er  # type: ignore[method-assign]

        app.hud.show_paused()
        high_txt = tr("label.graphics_high")
        med_txt = tr("label.graphics_medium")
        btn = _find_quality_button(app.hud)
        assert high_txt in btn.text

        btn.on_click()
        assert wr_calls[-1] == "medium" and er_calls[-1] == "medium"
        btn = _find_quality_button(app.hud)
        assert med_txt in btn.text

        btn.on_click()
        assert wr_calls[-1] == "high" and er_calls[-1] == "high"
        btn = _find_quality_button(app.hud)
        assert high_txt in btn.text


def test_gp_t3_mining_stairs_chip_cracks_bouncing_debris_and_drop_homing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """채굴 ↔ wood_stairs 접근 ↔ mining_chip 큐 ↔ 균열 오버레이 ↔ 3D 파편(particles[-1] 색상) ↔ 드롭 튕김·호밍을 검증한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod

        er = er_mod.EntityRenderer()
        sim = make_sim()
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y
        _clear_flat_pad(sim.world, -1, 8, -1, 3, sy - 1)
        put_structure(sim, "wood_stairs", 2, sy, 0)
        sim.world.set_block(3, sy, 0, BlockId.STONE, record_delta=False)
        sim.world.set_block(4, sy, 0, BlockId.STONE, record_delta=False)
        sim.world.set_block(5, sy, 0, BlockId.STONE, record_delta=False)
        sim.world.set_block(4, sy + 1, 0, BlockId.STONE, record_delta=False)

        # 계단 자동 스텝업으로 고지대 접근
        sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
        step_sim(sim, 0.70, InputState(move_right=1.0, camera_yaw_deg=0.0))
        assert sim.player.pos.y >= float(sy + 1) - 0.06

        # 채굴 진행 -> mining_chip + 균열 오버레이(동일 target_block, FX 제외) + BLOCK_BROKEN 색상 계약 + 드롭
        target_cell = (4, sy + 1, 0)
        _equip_hotbar(sim, "wood_pickaxe", 1, slot=0)
        before_cobble = sim.inventory.count_item("cobblestone")
        sim.consume_physics_cues()
        saw_chip = False
        broken_events: list[Any] = []

        def _non_fx_enabled_count() -> int:
            fx_ids: set[int] = set()
            for pt in er.particles:
                fx_ids.add(id(pt.ent))
                fx_ids.update(id(d) for d in pt.ent.iter_descendants())
            for ft in er.float_texts:
                fx_ids.add(id(ft.ent))
                fx_ids.update(id(d) for d in ft.ent.iter_descendants())
            for d_ent in er.drop_nodes.values():
                fx_ids.add(id(d_ent))
                fx_ids.update(id(d) for d in d_ent.iter_descendants())
            return sum(1 for c in er.root.iter_descendants() if c.enabled and id(c) not in fx_ids)

        # 동일 target_block 기준선 측정 (target_outline 활성 상태 고정)
        er.sync(sim, 0.05, target_cell, None)
        assert er.target_outline.enabled is True
        idle_same_target = _non_fx_enabled_count()
        max_mining_enabled = 0

        for _ in range(15):
            evs = sim.step(0.05, InputState(primary_held=True, target_block=target_cell))
            cues = sim.consume_physics_cues()
            if any(c.kind == "mining_chip" for c in cues):
                saw_chip = True
            er.handle_physics_cues(cues, sim.world)
            er.handle_events(evs)
            er.sync(sim, 0.05, target_cell, None)
            if sim.player.mining_target is not None:
                max_mining_enabled = max(max_mining_enabled, _non_fx_enabled_count())
            b_ev = [e for e in evs if e.kind == EventKind.BLOCK_BROKEN]
            if b_ev:
                broken_events.extend(b_ev)
                exp_rgb = tuple(ch / 255.0 for ch in BLOCKS[BlockId.STONE].base_color)
                last_col = er.particles[-1].ent.color
                assert (last_col.r, last_col.g, last_col.b) == pytest.approx(exp_rgb, abs=0.05)
                break

        assert broken_events
        assert saw_chip is True, "STONE 다중 틱 채굴 중 mining_chip 물리 큐가 방출되지 않음"
        assert max_mining_enabled > idle_same_target, (
            f"채굴 균열 오버레이가 활성화되지 않음: mining={max_mining_enabled}, idle={idle_same_target}"
        )
        # 채굴 완료 후 동일 target_block 기준선으로 균열 오버레이 해제 확인
        er.sync(sim, 0.05, target_cell, None)
        post_mining_enabled = _non_fx_enabled_count()
        assert post_mining_enabled == idle_same_target

        # 드롭 수집 확인 (채굴 시작 전 before_cobble 대비 +1 이상 증가)
        step_sim(sim, 0.60, InputState(move_right=1.0, camera_yaw_deg=0.0))
        assert sim.inventory.count_item("cobblestone") >= before_cobble + 1


def test_gp_t3_ballistic_bow_boulder_dda_normal_and_oriented_projectiles_vfx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """탄도 활/바위 ↔ DDA 법선 proj_impact·water_splash ↔ 방향 정렬 투사체·VFX ↔ 포탑 18 피해 & 가시 트랩 도약을 검증한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod

        er = er_mod.EntityRenderer()
        sim = make_sim()
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y
        _clear_flat_pad(sim.world, -3, 10, -2, 18, sy - 1, air_top=sy + 10)
        # 3.6m 산악 골렘 P2 포물선 바위 탄막(±0.38rad 확산)을 확실히 포착하는 6x9 STONE 벽 (z=5)
        for wx in range(-2, 4):
            for wy in range(sy, sy + 9):
                sim.world.set_block(wx, wy, 5, BlockId.STONE, record_delta=False)

        # 산악 골렘 P2 바위 탄막 -> STONE 벽(z=5)에 명중, 법선 +Z (0,0,1)
        sim.player.pos = Vec3(0.5, float(sy) + 0.02, 2.0)
        sim.summon_boss("mountain_golem_boss", [])
        boss = sim.active_boss()
        assert boss is not None
        boss.pos = Vec3(0.5, float(sy) + 0.02, 10.5)
        boss.hp = boss.max_hp * 0.40
        boss.boss_phase = 2
        boss.boss_skill_timer = 0.01
        boss.attack_cooldown = 5.0
        sim.consume_physics_cues()

        saw_oriented_boulder = False
        saw_pillar_impact = False
        boulder_start_y: dict[str, float] = {}
        boulder_max_y: dict[str, float] = {}
        for _ in range(40):
            evs = sim.step(0.05, InputState())
            cues = sim.consume_physics_cues()
            for proj in sim.projectiles:
                if proj.owner == "enemy" and proj.gravity > 0.0:
                    py = float(proj.pos.y)
                    boulder_start_y.setdefault(proj.proj_id, py)
                    boulder_max_y[proj.proj_id] = max(boulder_max_y.get(proj.proj_id, py), py)
            er.handle_events(evs)
            er.handle_physics_cues(cues, sim.world)
            er.sync(sim, 0.05, None, None)
            if er.proj_nodes:
                saw_oriented_boulder = True
            for c in cues:
                if c.kind == "proj_impact" and c.normal.z > 0.8:
                    saw_pillar_impact = True
            if saw_oriented_boulder and saw_pillar_impact:
                break

        assert saw_oriented_boulder is True
        assert any(
            boulder_max_y[pid] > boulder_start_y[pid] + 0.05 for pid in boulder_start_y
        ), f"바위 탄막 상승 포물선 미확인: start={boulder_start_y}, max={boulder_max_y}"
        assert saw_pillar_impact is True
        assert len(er.particles) > 0

        # 방어 계층: 고지대 화살 포탑 고정 18 피해(rock_golem) + 가시 함정 상방 도약(golem + goblin)
        sim.monsters.clear()
        sim.projectiles.clear()
        sim.structures.clear()
        _clear_flat_pad(sim.world, -3, 10, -2, 18, sy - 1, air_top=sy + 10)
        sim.player.pos = Vec3(0.5, float(sy) + 0.02, 16.0)  # aggro_range(12.0) 밖 격리
        sim.world.set_block(0, sy, 0, BlockId.STONE, record_delta=False)
        put_structure(sim, "arrow_turret", 0, sy + 1, 0)
        put_structure(sim, "spike_trap", 5, sy, 0)
        put_structure(sim, "spike_trap", 5, sy, 3)

        golem = sim._spawn_monster("rock_golem", 5, 0, is_raider=False)
        gob = sim._spawn_monster("goblin", 5, 3, is_raider=False)
        assert golem is not None and gob is not None
        golem.pos = Vec3(5.5, float(sy) + 0.02, 0.5)
        gob.pos = Vec3(5.5, float(sy) + 0.02, 3.5)
        golem.ai_timer = 5.0
        gob.ai_timer = 5.0
        hp0 = golem.hp
        gob_hp0 = gob.hp
        max_golem_vy = 0.0
        max_gob_vy = 0.0
        max_gob_y = float(gob.pos.y)
        for _ in range(20):
            sim.step(0.05, InputState())
            max_golem_vy = max(max_golem_vy, float(golem.vel.y))
            max_gob_vy = max(max_gob_vy, float(gob.vel.y))
            max_gob_y = max(max_gob_y, float(gob.pos.y))
        assert hp0 - golem.hp >= 32  # 14(가시) + 18(고지대 포탑 고정 피해)
        assert max_golem_vy > 0.8
        assert gob_hp0 - gob.hp >= 14
        assert max_gob_vy >= 1.8 or max_gob_y > float(sy) + 0.14


def test_gp_t3_rail_minecart_slope_coasting_sparks_and_articulated_vehicle_vfx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """경사 레일 광산 수레 ↔ rail_spark 큐 ↔ 다관절 수레 기울기·좌석 -80° 계약·무인 활주·웨이포인트 텔레포트를 검증한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod

        er = er_mod.EntityRenderer()
        sim = make_sim()
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y
        _clear_flat_pad(sim.world, -1, 16, -1, 2, sy - 1, air_top=sy + 6)

        # 내리막 경사 레일
        for rx in range(0, 4):
            sim.world.set_block(rx, sy, 0, BlockId.STONE, record_delta=False)
            put_structure(sim, "rail_track", rx, sy + 1, 0)
        for rx in range(4, 14):
            put_structure(sim, "rail_track", rx, sy, 0)
        wp = put_structure(sim, "waypoint_obelisk", 14, sy, 2)

        sim.player.pos = Vec3(1.5, float(sy + 1) + 0.02, 0.5)
        _equip_hotbar(sim, "minecart", 1, slot=0)
        sim.step(0.05, InputState(secondary_pressed=True, target_block=(1, sy + 1, 0)))
        cart = next(iter(sim.vehicles.values()))
        sim.interact_nearest()
        sim.consume_physics_cues()

        saw_pitch = False
        saw_spark = False
        for _ in range(18):
            sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
            cues = sim.consume_physics_cues()
            er.handle_physics_cues(cues, sim.world)
            er.sync(sim, 0.05, None, None)
            if abs(cart.pitch_deg) > 4.0:
                saw_pitch = True
            assert er._hero_leg_l.rotation_x == pytest.approx(-80.0)
            assert er._hero_leg_r.rotation_x == pytest.approx(-80.0)

        # 급제동으로 rail_spark + VFX 스폰 확인
        for _ in range(8):
            sim.step(0.05, InputState(move_right=-1.0, camera_yaw_deg=0.0))
            cues = sim.consume_physics_cues()
            if any(c.kind == "rail_spark" for c in cues):
                saw_spark = True
            er.handle_physics_cues(cues, sim.world)
            er.sync(sim, 0.05, None, None)

        assert saw_pitch is True
        assert saw_spark is True
        assert len(er.particles) > 0

        # 하차 무인 활주 + 웨이포인트 텔레포트 + 왕복 저장 속도 초기화
        step_sim(sim, 0.25, InputState(move_right=1.0, camera_yaw_deg=0.0))
        sim.interact_nearest()
        x_dis = cart.pos.x
        step_sim(sim, 0.50, InputState())
        assert cart.pos.x > x_dis + 0.15

        res, _ = sim.teleport_to_waypoint(wp.struct_id)
        assert res.ok is True and sim.player.riding_vehicle_id is None
        rt = snapshot_roundtrip(sim)
        assert rt.vehicles[cart.vehicle_id].speed == pytest.approx(0.0)


def test_gp_t3_living_structures_crops_pointlight_attenuation_and_shader_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """살아있는 구조물(모닥불/횃불/오벨리스크)·작물 애니메이션 ↔ PointLight 이차 감쇠 ↔ 셰이더 조명 유니폼·튜플 계약을 검증한다."""
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "voxel_atlas.png")
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.render.world_renderer as wr_mod

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        sim = make_sim()
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y

        cf = put_structure(sim, "campfire", 1, sy, 0, activated=True)
        tc = put_structure(sim, "torch", 3, sy, 0)
        ob = put_structure(sim, "waypoint_obelisk", 5, sy, 0)
        sim.world.set_block(2, sy - 1, 2, BlockId.FARMLAND, record_delta=False)
        sim.world.set_block(3, sy - 1, 2, BlockId.WATER, record_delta=False)
        sim.crops[(2, sy, 2)] = CropState("wheat", 2, sy, 2, stage=2, growth=0.6)

        sim.play_seconds = 1.0
        wr.sync(sim, initial_burst=True)

        assert all(len(pl._light.attenuations) >= 1 for pl in wr.light_pool)
        assert len(wr.struct_nodes[cf.struct_id][1]) == 7
        assert len(wr.struct_nodes[tc.struct_id][1]) == 7
        assert len(wr.struct_nodes[ob.struct_id][1]) == 7
        assert len(wr.crop_nodes[(2, sy, 2)]) == 3

        cf_root = wr.struct_nodes[cf.struct_id][0]
        crop_root = wr.crop_nodes[(2, sy, 2)][0]
        sim.play_seconds = 1.85
        wr.sync(sim, initial_burst=False)
        assert wr.struct_nodes[cf.struct_id][0] is cf_root
        assert wr.crop_nodes[(2, sy, 2)][0] is crop_root

        # 셰이더 입력이 scene 또는 활성 엔티티에 갱신됨
        assert _collect_shader_inputs(tracker)


def test_gp_t3_underwater_submersion_buoyancy_vault_splashes_vignette_and_save_hygiene(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """수중 잠김 ↔ 아르키메데스 부력·해안 도약 ↔ water_splash VFX ↔ 수중 청록 비네트 ↔ 저장 임시필드 미직렬화를 검증한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        sim = app.sim
        sim.monsters.clear()
        _carve_water_pool(sim.world, 3, 7, 3, 7, water_bottom=11, water_top=14, air_top=20)
        for wz in range(2, 9):
            sim.world.set_block(8, 14, wz, BlockId.GRASS, record_delta=False)
            for wy in range(15, 20):
                sim.world.set_block(8, wy, wz, BlockId.AIR, record_delta=False)

        sim.player.pos = Vec3(5.5, 16.3, 5.5)
        sim.player.vel = Vec3(0.0, 0.0, 0.0)
        sim.consume_physics_cues()

        splashes = 0
        for _ in range(30):
            evs = sim.step(0.05, InputState())
            cues = sim.consume_physics_cues()
            splashes += sum(1 for c in cues if c.kind == "water_splash")
            app.entity_renderer.handle_events(evs)
            app.entity_renderer.handle_physics_cues(cues, sim.world)
            app.entity_renderer.sync(sim, 0.05, None, None)
            app.hud.update_hud(sim, 0.05)

        assert splashes >= 1
        assert sim.player.in_water is True and sim.player.swim_submersion > 0.2
        assert sim.player.pos.y >= 13.0

        vignette = _find_hud_vignette(app.hud)
        assert vignette is not None
        assert _effective_alpha(vignette) > 0.04
        assert max(float(vignette.color.g), float(vignette.color.b)) > float(vignette.color.r)

        # 저장 시 swim_submersion 등 임시 필드 미직렬화 & 왕복 후 깨끗이 초기화
        snap = sim.export_snapshot()
        assert "swim_submersion" not in snap.player
        rt = snapshot_roundtrip(sim)
        assert rt.player.swim_submersion == pytest.approx(0.0)

        # 해안 도약으로 육지 상륙
        step_sim(sim, 1.5, InputState(move_right=1.0, jump_held=True, camera_yaw_deg=0.0))
        assert sim.player.pos.y >= 14.9 and sim.player.in_water is False
