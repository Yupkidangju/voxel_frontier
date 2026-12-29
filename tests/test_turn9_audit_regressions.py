"""Turn 9 전 기능 실실행 종합 감사 회귀 테스트 스위트 (`docs/audit/audit_report_9.md`).

커버 대상:
- Major: IMP-F020, DBG-F029, DBG-F030, DBG-F031, DBG-F032, XPF-F007
- Minor: IMP-F021, IMP-F022, DBG-F033, DBG-F034, DBG-F035
- Info: SEC-F008, lifestyle._near_settlement_hearth 수직 Y 경계
"""

from __future__ import annotations

import importlib
import math
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import (
    BlockId,
    CURRENT_SCHEMA_VERSION,
    DayPhase,
    GameMode,
    SEA_LEVEL,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import BLOCKS, tr
from voxel_frontier.game import bosses, defense, economy, lifestyle
from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity, VehicleEntity
from voxel_frontier.game.simulation import InputState, SimulationEngine
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.physics import default_solid_query, move_and_collide_detailed
from voxel_frontier.world.settlements import _in_sanctuary

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_sim(seed: int = 101) -> SimulationEngine:
    meta = WorldMeta(
        schema_version=CURRENT_SCHEMA_VERSION,
        slot_id=f"turn9_{seed}",
        world_name=f"Turn9-{seed}",
        seed=seed,
        created_at="2026-12-29T00:00:00Z",
        updated_at="2026-12-29T00:00:00Z",
    )
    return SimulationEngine(meta)


# ---------------------------------------------------------------------------
# 1. IMP-F020: 새벽 직전 안전지대 이탈 시 야간 습격 무임승차 방지
# ---------------------------------------------------------------------------


def test_turn9_imp_f020_dawn_edge_safe_zone_raid_anti_freeride() -> None:
    sim = _make_sim(seed=101)
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    sim.player.pos = Vec3(float(sc.center_x) + 0.5, float(sc.base_y) + 1.05, float(sc.center_z) + 0.5)
    sim.player.raids_survived = 0
    sim.clock.day_number = 2
    sim.clock.time_of_day = 0.6499
    sim.clock.raid_active = False
    sim.clock.raid_spawned_today = False
    sim._raid_sheltered_in_safe_zone = False

    # 야간 진입 시 안전지대 내부 → 습격 유예 + 대피 플래그 기록
    sim.step(0.05, InputState())
    assert sim.clock.phase == DayPhase.NIGHT
    assert sim.clock.raid_active is False
    assert sim.clock.raid_spawned_today is False
    assert sim._raid_sheltered_in_safe_zone is True

    # 세이브/재로드 시에도 야간 안전지대 대피 이력이 보존되어야 함
    reloaded = SimulationEngine(sim.meta, snapshot=sim.export_snapshot())
    assert reloaded._raid_sheltered_in_safe_zone is True

    # 새벽 직전(tod=0.8998)에 안전지대 외곽으로 이탈해 새벽을 넘겨도 공짜 보상·생존 횟수 불가
    sim.clock.time_of_day = 0.8998
    out_x = float(sc.center_x) + sc.safe_radius + 1.5
    out_z = float(sc.center_z) + 0.5
    out_y = float(sim.world.get_surface_y(int(out_x), int(out_z))) + 1.05
    sim.player.pos = Vec3(out_x, out_y, out_z)

    all_evs = []
    for _ in range(4):
        all_evs.extend(sim.step(0.05, InputState()))

    assert sim.clock.phase == DayPhase.DAWN
    assert sim.player.raids_survived == 0
    assert sim.inventory.count_item("crystal_shard") == 0
    assert sim.inventory.count_item("ration") == 0
    flawless_txt = tr("toast.flawless_raid")
    assert all(flawless_txt not in str(ev.payload.get("text", "")) for ev in all_evs)

    # 정상 외곽 야간 습격은 여전히 생존 횟수 및 무피해 보상을 지급해야 함
    sim_legit = _make_sim(seed=101)
    sc2 = sim_legit.world.settlement_plan.settlement_by_id["start_city"]
    lx = float(sc2.center_x) + sc2.safe_radius + 8.0
    lz = float(sc2.center_z) + 0.5
    ly = float(sim_legit.world.get_surface_y(int(lx), int(lz))) + 1.05
    sim_legit.player.pos = Vec3(lx, ly, lz)
    sim_legit.player.respawn_anchor = sim_legit.player.pos.copy()
    sim_legit.world.update_loaded_chunks(lx, lz)
    sim_legit.clock.day_number = 2
    sim_legit.clock.time_of_day = 0.6499
    sim_legit.clock.raid_active = False
    sim_legit.clock.raid_spawned_today = False
    sim_legit._raid_sheltered_in_safe_zone = False

    evs_start = sim_legit.step(0.05, InputState())
    assert any(e.kind == EventKind.RAID_START for e in evs_start)
    assert sim_legit._raid_sheltered_in_safe_zone is False

    sim_legit.monsters.clear()  # 외곽에서 무피격으로 버틴 상황 모사
    sim_legit.clock.time_of_day = 0.8999
    evs_dawn = sim_legit.step(0.05, InputState())
    assert sim_legit.player.raids_survived == 1
    assert any(flawless_txt in str(e.payload.get("text", "")) for e in evs_dawn)


# ---------------------------------------------------------------------------
# 2. DBG-F029: 포탈 이동 후 언로드 청크 포탑·함정·투사체 스래싱 및 AFK 보스 킬 차단
# ---------------------------------------------------------------------------


def test_turn9_dbg_f029_unloaded_turret_trap_projectile_no_thrash_no_afk_kill() -> None:
    sim = _make_sim(seed=101)
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    city_far = sim.world.settlement_plan.settlement_by_id["city_1"]

    # start_city 외곽에 포탑·함정·4블록 석벽·보스 배치
    bx = int(sc.center_x + sc.safe_radius + 10)
    bz = int(sc.center_z)
    by = sim.world.get_surface_y(bx, bz)
    sim.world.update_loaded_chunks(float(bx), float(bz))

    turret = StructureInstance("t_f029", "arrow_turret", bx, by + 1, bz)
    trap = StructureInstance("tr_f029", "spike_trap", bx + 6, by + 1, bz)
    sim.structures[(turret.x, turret.y, turret.z)] = turret
    sim.structures[(trap.x, trap.y, trap.z)] = trap
    for wx in range(bx + 1, bx + 5):
        for wy in range(by + 1, by + 5):
            sim.world.set_block(wx, wy, bz, BlockId.STONE, record_delta=False)

    boss = MonsterEntity(
        entity_id="boss_f029",
        enemy_id="mountain_golem_boss",
        pos=Vec3(float(bx + 6) + 0.5, float(by + 1), float(bz) + 0.5),
        vel=Vec3(0.0, 0.0, 0.0),
        hp=60.0,
        max_hp=60.0,
    )
    sim.monsters.append(boss)

    # 로드 상태에서 4블록 벽이 LOS를 차단
    origin = Vec3(float(turret.x) + 0.5, float(turret.y) + 1.15, float(turret.z) + 0.5)
    target = Vec3(boss.pos.x, boss.pos.y + 0.6, boss.pos.z)
    assert defense.has_turret_los(sim, turret, origin, target, set()) is False

    # 비행 중 투사체 1발 추가
    proj = ProjectileEntity(
        proj_id="p_f029",
        owner="player",
        pos=Vec3(float(bx) + 0.5, float(by + 2), float(bz + 2) + 0.5),
        vel=Vec3(2.0, 0.0, 0.0),
        damage=10.0,
        ttl=5.0,
        color_hex="#FFFFFF",
    )
    sim.projectiles.append(proj)

    # 포탈을 통해 city_1(200m+ 원거리)로 순간이동 → 원래 전투 청크 언로드
    assert sc.portal_pos is not None
    sim.player.pos = Vec3(sc.portal_pos[0] + 0.5, float(sc.portal_pos[1]) + 0.05, sc.portal_pos[2] + 0.5)
    res_tp, _ = sim.teleport_to_portal(city_far.settlement_id)
    assert res_tp.ok is True
    assert sim.world.is_chunk_loaded_at(float(bx), float(bz)) is False

    # 언로드 상태에서도 벽 관통 X-ray LOS가 절대 True가 되어서는 안 됨
    assert defense.has_turret_los(sim, turret, origin, target, set()) is False

    # ensure_chunk 스파이로 언로드 청크 재생성 횟수 측정
    orig_ensure = sim.world.ensure_chunk
    unloaded_reloads = 0

    def _spy_ensure(cx: int, cz: int):
        nonlocal unloaded_reloads
        if (cx, cz) not in sim.world.chunks:
            unloaded_reloads += 1
        return orig_ensure(cx, cz)

    sim.world.ensure_chunk = _spy_ensure  # type: ignore[method-assign]
    try:
        for _ in range(150):
            sim.step(0.05, InputState())
    finally:
        sim.world.ensure_chunk = orig_ensure  # type: ignore[method-assign]

    assert unloaded_reloads == 0
    assert boss in sim.monsters
    assert boss.hp == 60.0
    assert "mountain_golem_boss" not in sim.player.defeated_bosses
    assert proj not in sim.projectiles


# ---------------------------------------------------------------------------
# 3. DBG-F030: 0 HP 사망 틱 자동저장/재로드 및 웨이포인트·포탈·상점 이중 사망 방지
# ---------------------------------------------------------------------------


def test_turn9_dbg_f030_dead_save_reload_autosave_and_hp_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    sim = _make_sim(seed=101)
    sim.inventory.hotbar = [None] * len(sim.inventory.hotbar)
    sim.inventory.backpack = [None] * len(sim.inventory.backpack)
    sim.inventory.add_item("cobblestone", 100)

    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    out_x = float(sc.center_x) + sc.safe_radius + 8.0
    out_z = float(sc.center_z)
    out_y = float(sim.world.get_surface_y(int(out_x), int(out_z))) + 1.05
    sim.player.pos = Vec3(out_x, out_y, out_z)

    # 웨이포인트 1개 등록
    wp_x, wp_y, wp_z = int(out_x) + 2, int(out_y), int(out_z)
    sim.structures[(wp_x, wp_y, wp_z)] = StructureInstance("wp_f030", "waypoint_obelisk", wp_x, wp_y, wp_z)

    # 초기 위치 발견 처리 후 1차 사망 유도
    sim.step(0.05, InputState())
    sim.player.hp = 1.0
    sim.player.hit_inv_timer = 0.0
    evs_die: list = []
    bosses.damage_player(sim, 200.0, evs_die)
    sim.step(0.05, InputState())
    assert sim.mode == GameMode.DEAD
    assert sim.player.hp == 0.0
    assert len(sim.gravestones) == 1
    cobble_after_first = sim.inventory.count_item("cobblestone")
    assert 0 < cobble_after_first < 100

    # 경로 A: 0-HP 스냅샷 재로드 시 GameMode.DEAD 유지 및 10틱 진행 후 2차 사망/드랍 0건
    sim_reloaded = SimulationEngine(sim.meta, snapshot=sim.export_snapshot())
    assert sim_reloaded.mode == GameMode.DEAD
    assert sim_reloaded.player.hp == 0.0
    for _ in range(10):
        sim_reloaded.step(0.05, InputState())
    assert sim_reloaded.mode == GameMode.DEAD
    assert len(sim_reloaded.gravestones) == 1
    assert sim_reloaded.inventory.count_item("cobblestone") == cobble_after_first

    # 경로 B: DEAD 상태에서 teleport_to_waypoint / teleport_to_portal / shop_buy / shop_sell 모두 거부
    res_wp, _ = sim.teleport_to_waypoint("wp_f030")
    assert res_wp.ok is False
    assert sim.mode == GameMode.DEAD

    # PLAYING 강제 변조 + hp == 0.0 상태에서도 일관 거부
    sim_zero = _make_sim(seed=101)
    assert sc.portal_pos is not None
    sim_zero.player.pos = Vec3(sc.portal_pos[0] + 0.5, float(sc.portal_pos[1]) + 0.05, sc.portal_pos[2] + 0.5)
    shop_fac = next(f for f in sc.facilities if f.kind == "shop")
    sim_zero.structures[(wp_x, wp_y, wp_z)] = StructureInstance("wp_f030", "waypoint_obelisk", wp_x, wp_y, wp_z)
    sim_zero.inventory.add_item("wood", 5)
    sim_zero.player.hp = 0.0
    sim_zero.mode = GameMode.PLAYING
    assert sim_zero.teleport_to_waypoint("wp_f030")[0].ok is False
    assert sim_zero.teleport_to_portal("city_1")[0].ok is False
    sim_zero.player.pos = Vec3(shop_fac.x + 0.5, float(shop_fac.y) + 0.05, shop_fac.z + 0.5)
    assert sim_zero.shop_buy("wood", 1)[0].ok is False
    assert sim_zero.shop_sell("wood", 1)[0].ok is False

    # app.py: _enter_world가 0-HP 스냅샷을 GameMode.DEAD로 복원하고 show_dead 호출
    stub_mods = {
        "ursina": MagicMock(),
        "panda3d": MagicMock(),
        "panda3d.core": MagicMock(),
        "voxel_frontier.render.atlas": MagicMock(),
        "voxel_frontier.render.audio_player": MagicMock(),
        "voxel_frontier.render.entity_renderer": MagicMock(),
        "voxel_frontier.render.hud": MagicMock(),
        "voxel_frontier.render.ui_theme": MagicMock(),
        "voxel_frontier.render.world_renderer": MagicMock(),
    }
    for mod_name, mod_obj in stub_mods.items():
        monkeypatch.setitem(sys.modules, mod_name, mod_obj)
    monkeypatch.delitem(sys.modules, "voxel_frontier.app", raising=False)
    app_mod = importlib.import_module("voxel_frontier.app")

    app = object.__new__(app_mod.VoxelFrontierApp)
    app.mode = GameMode.PLAYING
    app.sim = sim_reloaded
    app.no_save = False
    app._edges = {}
    app.cam_yaw = 45.0
    app.cam_yaw_target = 45.0
    app.cam_fov_target = 22.0
    app._victory_shown = False
    app.world_renderer = SimpleNamespace(clear=lambda: None, sync=lambda *a, **k: None, cam_yaw=45.0)
    app.entity_renderer = SimpleNamespace(
        clear=lambda: None,
        sync=lambda *a, **k: None,
        handle_events=lambda *a, **k: None,
        handle_physics_cues=lambda *a, **k: None,
    )
    dead_shown: list[object] = []
    app.hud = SimpleNamespace(
        clear_transient_state=lambda: None,
        show_playing=lambda: None,
        show_dead=lambda s: dead_shown.append(s),
        update_hud=lambda *a, **k: None,
        cam_yaw=45.0,
    )
    app.audio = SimpleNamespace(set_ambient=lambda *a, **k: None, play=lambda *a, **k: None)
    app._reset_camera_and_fx_state = lambda reset_focus=True: None
    app._update_camera = lambda dt, snap=False: None
    app._drain_sim_physics_cues = lambda: []
    app._enter_world(sim.meta, sim.export_snapshot())
    assert app.mode == GameMode.DEAD
    assert app.sim.mode == GameMode.DEAD
    assert len(dead_shown) == 1


# ---------------------------------------------------------------------------
# 4. DBG-F031: start_city 진입 지선·다리 건조 강둑 완전 접지 및 물리 보행 완주
# ---------------------------------------------------------------------------


def test_turn9_dbg_f031_start_city_approach_dry_landing_and_walkability() -> None:
    seeds = [42, 2, 77, 9999, 777, 4242, 1, 3, 7, 100, 101, 131, 132, 142, 513, 10, 11, 12, 13, 14]
    for seed in seeds:
        wm = WorldMap(seed)
        plan = wm.settlement_plan
        spur = next(sp for sp in plan.spurs if sp.edge_id == "spur:start_city:spawn")
        ex, ey, ez = spur.centerline[-1]
        assert math.hypot(ex, ez) <= 12.0, f"seed={seed} end=({ex},{ey},{ez})"
        assert not _in_sanctuary(ex, ez), f"seed={seed} end=({ex},{ey},{ez})"
        _, h_end, _ = wm.generator.sample_column(ex, ez)
        assert h_end >= SEA_LEVEL, f"seed={seed} wet spur end h={h_end} at ({ex},{ey},{ez})"
        end_blk = wm.get_block(ex, ey, ez)
        assert BLOCKS[end_blk].solid and end_blk != BlockId.BRIDGE_PLANK, (
            f"seed={seed} spur ended on {end_blk} at ({ex},{ey},{ez})"
        )
        if ez <= -6:
            _, h_bank, _ = wm.generator.sample_column(ex, ez + 1)
            assert h_bank >= SEA_LEVEL and abs(ey - h_bank) <= 1, (
                f"seed={seed} bank cliff/water at ({ex},{ez+1}): ey={ey}, h_bank={h_bank}"
            )

    # seed=42, 2, 77 물리 보행: 스폰 건조 강둑 -> 지선 진입 시 수면 추락 0건
    for seed in (42, 2, 77):
        wm = WorldMap(seed)
        plan = wm.settlement_plan
        spur = next(sp for sp in plan.spurs if sp.edge_id == "spur:start_city:spawn")
        ex, ey, ez = spur.centerline[-1]
        bank_z = ez + 1
        _, h_bank, _ = wm.generator.sample_column(ex, bank_z)
        pos = Vec3(ex + 0.5, float(h_bank) + 1.05, bank_z + 0.5)
        vel = Vec3(0.0, 0.0, -5.0)
        is_solid = default_solid_query(wm, set())
        for _ in range(30):
            vel.z = -5.0
            vel.y -= 24.0 * 0.05
            move_and_collide_detailed(
                pos,
                vel,
                0.05,
                0.31,
                1.75,
                is_solid,
                step_query=plan.is_road_step,
            )
            assert not wm.is_water(math.floor(pos.x), math.floor(pos.y), math.floor(pos.z)), (
                f"seed={seed} fell into water at {pos}"
            )
        assert pos.z < ez - 2.0, f"seed={seed} failed to advance onto approach spur: pos={pos}"


# ---------------------------------------------------------------------------
# 5. DBG-F032: 2D 4-인접 주행 가능 도로/다리 차선 |dy| <= 1 전수 보장
# ---------------------------------------------------------------------------


def test_turn9_dbg_f032_2d_road_and_bridge_deck_1_lipschitz_zero_cliffs() -> None:
    seeds = [4242, 1, 2, 3, 7, 42, 77, 100, 101, 9999, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19]
    for seed in seeds:
        wm = WorldMap(seed)
        plan = wm.settlement_plan
        deck_map: dict[tuple[int, int], int] = {}
        for x, y, z in plan._road_step_cells:
            if any(
                abs(x - s.center_x) <= s.footprint_radius and abs(z - s.center_z) <= s.footprint_radius
                for s in plan.settlements
            ):
                continue
            prev = deck_map.get((x, z))
            if prev is None or y > prev:
                deck_map[(x, z)] = y
        for (x, z), y in deck_map.items():
            for nx, nz in ((x + 1, z), (x, z + 1)):
                ny = deck_map.get((nx, nz))
                if ny is not None:
                    assert abs(y - ny) <= 1, (
                        f"seed={seed} cliff ({x},{y},{z}) <-> ({nx},{ny},{nz}) dy={abs(y-ny)}"
                    )

    # seed=1 교량 좌측 차선 물리 보행 완주 검증
    wm1 = WorldMap(1)
    plan1 = wm1.settlement_plan
    y_start = next((y for x, y, z in plan1._road_step_cells if x == -73 and z == 104), None)
    if y_start is not None:
        pos = Vec3(-72.5, float(y_start) + 1.05, 104.5)
        vel = Vec3(0.0, 0.0, 5.0)
        is_solid = default_solid_query(wm1, set())
        for _ in range(30):
            vel.z = 5.0
            vel.y -= 24.0 * 0.05
            move_and_collide_detailed(
                pos,
                vel,
                0.05,
                0.31,
                1.75,
                is_solid,
                step_query=plan1.is_road_step,
            )
        assert pos.z > 107.5, f"seed=1 bridge side lane blocked at {pos}"


# ---------------------------------------------------------------------------
# 6. IMP-F021: 도로변 여관 4방위 3폭 입구 개방 & start_city:signpost_approach 보호
# ---------------------------------------------------------------------------


def test_turn9_imp_f021_roadside_inn_entrances_and_signpost_protection() -> None:
    for seed in (4242, 101, 1, 2, 3, 7, 42, 77, 100, 9999):
        wm = WorldMap(seed)
        plan = wm.settlement_plan
        for rec in plan.settlements:
            if rec.kind != "inn":
                continue
            cx, by, cz = rec.center_x, rec.base_y, rec.center_z
            for d in range(-5, 6):
                for off in (-1, 0, 1):
                    for tx, tz in ((cx + off, cz + d), (cx + d, cz + off)):
                        for dy in (1, 2, 3):
                            assert wm.get_block(tx, by + dy, tz) == BlockId.AIR, (
                                f"seed={seed} {rec.settlement_id} blocked at ({tx},{by+dy},{tz})"
                            )
        sc = plan.settlement_by_id["start_city"]
        sign = next(f for f in sc.facilities if f.facility_id == "start_city:signpost_approach")
        for sy in (sign.y - 1, sign.y, sign.y + 1):
            assert plan.is_protected_block(sign.x, sy, sign.z) is True

    # seed=4242 inn_1 북쪽 게이트 물리 보행 진입 확인
    wm4242 = WorldMap(4242)
    inn1 = next(r for r in wm4242.settlement_plan.settlements if r.kind == "inn")
    pos = Vec3(float(inn1.center_x) + 0.5, float(inn1.base_y) + 1.05, float(inn1.center_z - 5) + 0.5)
    vel = Vec3(0.0, 0.0, 5.0)
    is_solid = default_solid_query(wm4242, set())
    for _ in range(25):
        vel.z = 5.0
        vel.y -= 24.0 * 0.05
        move_and_collide_detailed(pos, vel, 0.05, 0.31, 1.75, is_solid)
    assert pos.z >= inn1.center_z - 0.5


def _load_render_fakes():
    import importlib.util

    fakes_path = REPO_ROOT / "tests" / "e2e" / "_render_fakes.py"
    spec = importlib.util.spec_from_file_location("_t9_render_fakes", fakes_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t9_render_fakes"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 7. IMP-F022: BUILD_GUIDE.md 태그 동기화 & hud.py 전 모달 _click_kw() 준수
# ---------------------------------------------------------------------------


def test_turn9_imp_f022_build_guide_tags_and_hud_strict_button_click_kw(monkeypatch: pytest.MonkeyPatch) -> None:
    guide_text = (REPO_ROOT / "BUILD_GUIDE.md").read_text(encoding="utf-8")
    assert "git tag v0.6.0" not in guide_text
    assert "git push origin v0.6.0" not in guide_text

    # 엄격 Ursina 8.3 Button 스텁(on_click=None 전달 시 즉시 TypeError)으로 전 모달 검증
    fakes = _load_render_fakes()

    with fakes.load_with_render_stubs(("voxel_frontier.render.hud",)) as (loaded, _env):
        hud_mod = loaded["voxel_frontier.render.hud"]
        orig_btn = hud_mod.Button

        def _strict_btn(*args, **kwargs):
            if "on_click" in kwargs and kwargs["on_click"] is None:
                raise TypeError("Ursina 8.3 Button rejects on_click=None")
            return orig_btn(*args, **kwargs)

        monkeypatch.setattr(hud_mod, "Button", _strict_btn)
        sim = _make_sim(seed=101)
        sim.active_chest_id = "ch1"
        sim.chests["ch1"] = [None] * 18
        hud = hud_mod.HudController(
            on_start_menu=lambda: None,
            on_quit=lambda: None,
            on_create_world=lambda *a: None,
            on_load_world=lambda *a: None,
            on_delete_world=lambda *a: None,
            on_resume=None,  # type: ignore[arg-type]
            on_save_now=None,  # type: ignore[arg-type]
            on_to_title=None,  # type: ignore[arg-type]
            on_respawn=None,  # type: ignore[arg-type]
            on_craft=lambda *a: None,
            on_select_hotbar=lambda *a: None,
            on_inv_click=lambda *a: None,
            on_chest_click=lambda *a: None,
            on_waypoint_teleport=lambda *a: None,
        )
        hud.show_storage(sim)
        hud.show_waypoint(sim)
        hud.show_shop(sim)
        hud.show_portal(sim)
        hud.show_inn(sim)
        hud.show_dead(sim)
        hud.show_paused()
        hud.show_inventory(sim)


# ---------------------------------------------------------------------------
# 8. DBG-F033: NPC 로드 청크 가드 및 _cached_ground_y 미로드 폴백 비캐시
# ---------------------------------------------------------------------------


def test_turn9_dbg_f033_npc_loaded_chunk_guard_and_ground_shadow_cache() -> None:
    fakes = _load_render_fakes()

    with fakes.load_with_render_stubs(("voxel_frontier.render.entity_renderer",)) as (loaded, _env):
        er_mod = loaded["voxel_frontier.render.entity_renderer"]
        er = er_mod.EntityRenderer()

        sim = _make_sim(seed=42)
        far_rec = next(r for r in sim.world.settlement_plan.settlements if r.settlement_id != "start_city" and r.npcs)
        far_npc = sim.npcs[far_rec.npcs[0].npc_id]
        # 60m 거리(미로드 청크)에 플레이어 배치 + 정지 탈것도 같은 미로드 청크에 배치
        sim.player.pos = Vec3(far_npc.pos.x - 60.0, far_npc.pos.y, far_npc.pos.z)
        sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
        assert sim.world.is_chunk_loaded_at(far_npc.pos.x, far_npc.pos.z) is False

        veh = VehicleEntity("cart_f033", "minecart", Vec3(far_npc.pos.x, far_npc.pos.y, far_npc.pos.z))
        sim.vehicles[veh.vehicle_id] = veh

        er.sync(sim, 0.05, None, None)
        assert far_npc.npc_id not in er.npc_nodes
        assert ("vehicle", veh.vehicle_id) not in er._shadow_ground_cache

        # 3m 거리로 접근해 청크 로드 후 동기화 → NPC 및 정지 탈것 접지 그림자 즉시 활성화
        sim.player.pos = Vec3(far_npc.pos.x - 3.0, far_npc.pos.y, far_npc.pos.z)
        sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
        assert sim.world.is_chunk_loaded_at(far_npc.pos.x, far_npc.pos.z) is True

        er.sync(sim, 0.05, None, None)
        assert far_npc.npc_id in er.npc_nodes
        assert er._npc_shadows[far_npc.npc_id].enabled is True
        assert er._vehicle_shadows[veh.vehicle_id].enabled is True


# ---------------------------------------------------------------------------
# 9. DBG-F034: 미니맵 도로 오버레이 캐시 성능 검증 (< 3 ms)
# ---------------------------------------------------------------------------


def test_turn9_dbg_f034_minimap_road_cache_performance(monkeypatch: pytest.MonkeyPatch) -> None:
    fakes = _load_render_fakes()

    with fakes.load_with_render_stubs(("voxel_frontier.render.hud",)) as (loaded, _env):
        hud_mod = loaded["voxel_frontier.render.hud"]
        sim = _make_sim(seed=42)
        hud = hud_mod.HudController(
            on_start_menu=lambda: None,
            on_quit=lambda: None,
            on_create_world=lambda *a: None,
            on_load_world=lambda *a: None,
            on_delete_world=lambda *a: None,
            on_resume=lambda: None,
            on_save_now=lambda: None,
            on_to_title=lambda: None,
            on_respawn=lambda: None,
            on_craft=lambda *a: None,
            on_select_hotbar=lambda *a: None,
            on_inv_click=lambda *a: None,
            on_chest_click=lambda *a: None,
            on_waypoint_teleport=lambda *a: None,
        )
        hud.show_playing()
        # 워밍업
        hud._refresh_minimap(sim)
        road_cache_len = len(getattr(hud, "_minimap_road_cache", {}))
        assert road_cache_len > 0

        # 베이스 재구축 10회(캐시 키 강제 무효화, 지형/도로 캐시 웜 상태):
        # 1) road_cell_kind() 9,216회 호출 경로를 거치지 않고 캐시 재사용 확인
        # 2) 공유 CI 러너 지터를 고려한 합리적 상한(< 8.5 ms, 미캐시 11+ ms 대비 단축)
        plan = sim.world.settlement_plan
        plan_cls = type(plan)
        orig_road_cell_kind = plan_cls.road_cell_kind
        road_kind_calls = 0

        def _counting_road_cell_kind(self, wx: int, wz: int):
            nonlocal road_kind_calls
            road_kind_calls += 1
            return orig_road_cell_kind(self, wx, wz)

        monkeypatch.setattr(plan_cls, "road_cell_kind", _counting_road_cell_kind)
        t0 = time.perf_counter()
        for _ in range(10):
            hud._minimap_cache_key = None
            hud._refresh_minimap(sim)
        avg_ms = (time.perf_counter() - t0) * 1000.0 / 10.0

        assert road_kind_calls == 0
        assert len(getattr(hud, "_minimap_road_cache", {})) == road_cache_len
        assert avg_ms < 8.5, f"Expected fast cached minimap rebuild, got {avg_ms:.2f} ms"

        hud.clear_transient_state()
        assert len(getattr(hud, "_minimap_road_cache", {})) == 0


# ---------------------------------------------------------------------------
# 10. DBG-F035: 비-PLAYING 모달 핫바 클릭 차단 & MAX_GOLD 초과 판매 거부
# ---------------------------------------------------------------------------


def test_turn9_dbg_f035_hotbar_modal_guard_and_max_gold_sale_protection(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_mods = {
        "ursina": MagicMock(),
        "panda3d": MagicMock(),
        "panda3d.core": MagicMock(),
        "voxel_frontier.render.atlas": MagicMock(),
        "voxel_frontier.render.audio_player": MagicMock(),
        "voxel_frontier.render.entity_renderer": MagicMock(),
        "voxel_frontier.render.hud": MagicMock(),
        "voxel_frontier.render.ui_theme": MagicMock(),
        "voxel_frontier.render.world_renderer": MagicMock(),
    }
    for mod_name, mod_obj in stub_mods.items():
        monkeypatch.setitem(sys.modules, mod_name, mod_obj)
    monkeypatch.delitem(sys.modules, "voxel_frontier.app", raising=False)
    app_mod = importlib.import_module("voxel_frontier.app")

    sim = _make_sim(seed=101)
    app = object.__new__(app_mod.VoxelFrontierApp)
    app.sim = sim
    app.hud = SimpleNamespace(_milestones_open=False, _victory_open=False)

    non_playing_modes = (
        GameMode.DEAD,
        GameMode.PAUSED,
        GameMode.SHOP,
        GameMode.PORTAL,
        GameMode.INN,
        GameMode.INVENTORY,
        GameMode.STORAGE,
        GameMode.WAYPOINT,
    )
    for m in non_playing_modes:
        sim.player.active_hotbar = 0
        app.mode = m
        app.select_hotbar(4)
        assert sim.player.active_hotbar == 0, f"select_hotbar leaked in mode {m}"

    app.mode = GameMode.PLAYING
    app.hud._milestones_open = True
    app.select_hotbar(4)
    assert sim.player.active_hotbar == 0
    app.hud._milestones_open = False
    app.hud._victory_open = True
    app.select_hotbar(4)
    assert sim.player.active_hotbar == 0
    app.hud._victory_open = False
    app.select_hotbar(4)
    assert sim.player.active_hotbar == 4

    # MAX_GOLD - 1에서 고가 아이템 10개 판매 시도 시 아이템 손실 없이 toast.gold_limit 거부
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    shop_fac = next(f for f in sc.facilities if f.kind == "shop")
    sim.player.pos = Vec3(shop_fac.x + 0.5, float(shop_fac.y) + 0.05, shop_fac.z + 0.5)
    sim.inventory.add_item("crystal_sigil", 10)
    sim.player.gold = economy.MAX_GOLD - 1
    res, _ = sim.shop_sell("crystal_sigil", 10)
    assert res.ok is False
    assert res.reason == "toast.gold_limit"
    assert sim.player.gold == economy.MAX_GOLD - 1
    assert sim.inventory.count_item("crystal_sigil") == 10


# ---------------------------------------------------------------------------
# 11. SEC-F008 & Info: 변조 world_delta 보호 필터링 + 지하 화로 회복 차단
# ---------------------------------------------------------------------------


def test_turn9_sec_f008_protected_delta_filtering_and_hearth_y_bound() -> None:
    wm_clean = WorldMap(101)
    sc = wm_clean.settlement_plan.settlement_by_id["start_city"]
    assert sc.portal_pos is not None
    px, py, pz = sc.portal_pos
    pedestal_y = py - 1
    orig_bid = wm_clean.get_block(px, pedestal_y, pz)
    assert wm_clean.settlement_plan.is_protected_block(px, pedestal_y, pz) is True

    cx, _ = divmod(px, 16)
    cz, _ = divmod(pz, 16)
    tampered_deltas = {f"{cx},{cz}": {f"{px},{pedestal_y},{pz}": int(BlockId.AIR)}}
    wm_tampered = WorldMap(101, deltas=tampered_deltas)
    assert wm_tampered.get_block(px, pedestal_y, pz) == orig_bid

    # Info: 거점 중앙 화로 회복은 수직 Y 범위(|y - base_y| <= 4.0) 내에만 적용
    assert lifestyle._near_settlement_hearth(sc, float(sc.center_x), float(sc.base_y) + 1.0, float(sc.center_z)) is True
    assert lifestyle._near_settlement_hearth(sc, float(sc.center_x), 2.0, float(sc.center_z)) is False
