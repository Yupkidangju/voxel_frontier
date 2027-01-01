"""Meta-Audit #1 (docs/audit/meta_audit_report_1.md) 회귀 테스트 스위트.

대상: META-F001 ~ META-F009.
"""

from __future__ import annotations

import math
from pathlib import Path
import random
import sys
import time
from types import SimpleNamespace

import pytest

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
    try:
        from tests.e2e._render_fakes import load_with_render_stubs
    finally:
        sys.path.remove(_REPO_ROOT)
else:
    from tests.e2e._render_fakes import load_with_render_stubs

from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    CURRENT_SCHEMA_VERSION,
    DayPhase,
    GameMode,
    InputState,
    SEA_LEVEL,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import BLOCKS, ENEMIES, SKILLS
from voxel_frontier.game import bosses, economy, landmarks, lifestyle, persistence
from voxel_frontier.game.entities import MonsterEntity, VehicleEntity
from voxel_frontier.game.save_store import SaveStore, WorldSnapshot
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render import atlas
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.generator import WorldGenerator

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_sim(seed: int = 4242) -> SimulationEngine:
    meta = WorldMeta(
        CURRENT_SCHEMA_VERSION,
        f"meta1_{seed}",
        f"MetaAudit1_{seed}",
        seed,
        "2027-01-01T00:00:00+00:00",
        "2027-01-01T00:00:00+00:00",
    )
    return SimulationEngine(meta)


# ---------------------------------------------------------------------------
# META-F001: 설산 어종(glacier_salmon, frost_cod) 실월드 포획 가능성
# ---------------------------------------------------------------------------


def test_meta_f001_mountain_fish_catchable_on_real_worlds() -> None:
    """SEA_LEVEL=14을 유지한 채 10개 실생성 월드에서 설산 어종 2종을 합법 낚시로 포획할 수 있어야 한다."""
    assert SEA_LEVEL == 14
    for seed in range(1, 11):
        wm = WorldMap(seed)
        g = wm.generator
        spot: tuple[int, int, int, int] | None = None
        for x in range(-180, 181, 4):
            if spot is not None:
                break
            for z in range(-180, 181, 4):
                if math.hypot(x, z) < 26.0:
                    continue
                b, _, _ = g.sample_column(x, z)
                if b == BiomeId.ROCK_SNOW_MOUNTAIN:
                    for ox in range(-6, 7, 2):
                        for oz in range(-6, 7, 2):
                            _, h2, _ = g.sample_column(x + ox, z + oz)
                            if h2 < SEA_LEVEL:
                                spot = (x, z, x + ox, z + oz)
                                break
                        if spot is not None:
                            break
        assert spot is not None, f"seed={seed}: 설산 접경 강 미발견"
        mx, mz, wx, wz = spot
        wm.update_loaded_chunks(wx, wz, load_radius=1, unload_radius=2)

        best_p: Vec3 | None = None
        best_d = 999.0
        for dx in range(-6, 7):
            for dz in range(-6, 7):
                cx, cz = wx + dx, wz + dz
                if wm.get_block_if_loaded(cx, SEA_LEVEL, cz) != BlockId.WATER:
                    sy = wm.get_surface_y(cx, cz)
                    if sy <= SEA_LEVEL + 10 and math.hypot(dx, dz) <= 5.5:
                        dm = math.hypot(cx - mx, cz - mz)
                        if dm < best_d:
                            best_d = dm
                            best_p = Vec3(cx + 0.5, float(sy) + 0.05, cz + 0.5)
        assert best_p is not None
        sim_stub = SimpleNamespace(
            world=wm,
            player=SimpleNamespace(pos=best_p, fish_caught=1),
            clock=SimpleNamespace(phase=DayPhase.DAY),
            rng=random.Random(seed * 1013),
        )
        wpos = lifestyle.find_nearby_water(sim_stub)
        assert wpos is not None, f"seed={seed}: find_nearby_water 실패"
        caught = set()
        for ph in (DayPhase.DAY, DayPhase.NIGHT):
            sim_stub.clock.phase = ph
            for _ in range(80):
                caught.add(lifestyle.select_fishing_catch(sim_stub, wpos).item_id)
        assert {"glacier_salmon", "frost_cod"}.issubset(caught), (
            f"seed={seed}: 설산 어종 미포획 ({caught})"
        )


# ---------------------------------------------------------------------------
# META-F002: 신규 8광석 지표 노두 + SNOW 임계치 + 보조 드랍 + 제로 차익거래
# ---------------------------------------------------------------------------


def test_meta_f002_new_ores_surface_outcrops_snow_and_fallbacks() -> None:
    """신규 8종 광석 모두 지표 노출(surf > 0) 및 SNOW >= 29 노출, 보조 드랍·유적·제로차익을 검증한다."""
    new_ores = (
        BlockId.TIN_ORE,
        BlockId.SILVER_ORE,
        BlockId.FROST_IRON_ORE,
        BlockId.OBSIDIAN_ORE,
        BlockId.AMBER_ORE,
        BlockId.ANCIENT_GOLD_ORE,
        BlockId.RUNE_STONE_ORE,
        BlockId.AETHER_ORE,
    )
    surf_counts = {o: 0 for o in new_ores}
    snow_cols = 0
    mtn_cols = 0
    for seed in (4242, 7, 1337):
        gen = WorldGenerator(seed)
        for cx in range(-6, 7, 2):
            for cz in range(-6, 7, 2):
                blocks, biomes, surfaces = gen.generate_chunk_data(cx, cz)
                for lz in range(16):
                    for lx in range(16):
                        ci = lz * 16 + lx
                        h = surfaces[ci]
                        if biomes[ci] == BiomeId.ROCK_SNOW_MOUNTAIN:
                            mtn_cols += 1
                        bid = blocks[(h * 16 + lz) * 16 + lx]
                        if bid == int(BlockId.SNOW):
                            snow_cols += 1
                        for ore in new_ores:
                            if bid == int(ore):
                                surf_counts[ore] += 1

    for ore, cnt in surf_counts.items():
        assert cnt > 0, f"{ore.name} 지표 노두가 생성되지 않음"
    assert snow_cols > 0 and (snow_cols / max(1, mtn_cols)) >= 0.10

    # 스폰 성역(-12..18, -5..17) 내에는 신규 광석 노두가 침범하지 않는다
    gen4242 = WorldGenerator(4242)
    b0, _, s0 = gen4242.generate_chunk_data(0, 0)
    new_ore_ints = {int(o) for o in new_ores}
    for lz in range(16):
        for lx in range(16):
            h = s0[lz * 16 + lx]
            assert b0[(h * 16 + lz) * 16 + lx] not in new_ore_ints

    # tin_ore / silver_ore / rune_stone_ore 보조 드랍 및 유적 전리품 확인
    ruin_items = {iid for rows in landmarks.BIOME_LOOT_TABLES.values() for iid, _ in rows}
    mob_drops = {did for edef in ENEMIES.values() for did, _, _ in edef.drops}
    for required_ore in ("tin_ore", "silver_ore", "rune_stone_ore"):
        assert required_ore in ruin_items
        assert required_ore in mob_drops

    # 경제 제로-차익거래 불변식 (hyb=0.0 & hyb=1.0)
    economy.verify_zero_arbitrage(harvest_yield_bonus=0.0)
    economy.verify_zero_arbitrage(harvest_yield_bonus=1.0)


# ---------------------------------------------------------------------------
# META-F003: K / J / Victory 모달 및 INVENTORY -> K 전환 중 시뮬레이션 완전 일시정지
# ---------------------------------------------------------------------------


def test_meta_f003_skills_milestones_victory_modals_pause_simulation() -> None:
    """K/J/승리 모달 및 INVENTORY->K 전환 동안 sim.step()이 중단되어 늑대 인접 60틱 생존을 보장한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        ursina = sys.modules["ursina"]
        sim = _make_sim()
        sim.mode = GameMode.PLAYING
        sy = sim.world.get_surface_y(70, 70)
        sim.world.update_loaded_chunks(70, 70)
        sim.player.pos = Vec3(70.5, float(sy) + 0.05, 70.5)
        sim.player.hp = 20.0
        sim.monsters.clear()
        wolf = MonsterEntity(
            entity_id="wolf_modal_test",
            enemy_id="wolf",
            pos=Vec3(71.2, float(sy) + 0.05, 70.5),
            hp=42.0,
            max_hp=42.0,
        )
        wolf.ai_state = "chase"
        sim.monsters.append(wolf)

        step_calls = 0
        orig_step = sim.step

        def _spy_step(dt: float, inp: InputState):
            nonlocal step_calls
            step_calls += 1
            return orig_step(dt, inp)

        sim.step = _spy_step  # type: ignore[method-assign]

        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim
        app.mode = GameMode.INVENTORY
        sim.mode = GameMode.INVENTORY
        app.no_save = True
        app.smoke_frames = 0
        app._frame_count = 0
        app._edges = {"left mouse down": True}
        app._hit_stop = 0.0
        app._shake_timer = 0.0
        app._shake_amp = 0.0
        app.cam_yaw = 45.0
        app.cam_yaw_target = 45.0

        def _show_skills(_s) -> None:
            app.hud._skills_open = True

        app.hud = SimpleNamespace(
            _skills_open=False,
            _milestones_open=False,
            _victory_open=False,
            _keybinds_open=False,
            show_skills=_show_skills,
            show_playing=lambda: None,
            update_hud=lambda _s, _dt: None,
        )
        app.audio = SimpleNamespace(play=lambda *_a, **_k: None, set_ambient=lambda *_a: None)
        app.world_renderer = SimpleNamespace(sync=lambda *_a, **_k: None)
        app.entity_renderer = SimpleNamespace(handle_events=lambda *_a: None, sync=lambda *_a, **_k: None)
        app._update_camera = lambda _dt, snap=False: None

        # 1) INVENTORY -> [스킬 (K)] 전환 후 60틱 경과해도 sim.step 미실행 & HP 20.0 유지
        app.open_skills_modal()
        assert app.hud._skills_open is True
        ursina.time.dt = 1.0 / 20.0
        for _ in range(60):
            app._update()
        assert step_calls == 0
        assert sim.player.hp == pytest.approx(20.0)
        assert sim.mode != GameMode.DEAD

        # 2) MILESTONES(J) 및 VICTORY 모달에서도 동일하게 sim.step 중단
        app.hud._skills_open = False
        app.hud._milestones_open = True
        for _ in range(20):
            app._update()
        assert step_calls == 0

        app.hud._milestones_open = False
        app.hud._victory_open = True
        for _ in range(20):
            app._update()
        assert step_calls == 0

        # 3) 모든 모달 닫으면 정상적으로 sim.step 재개
        app.hud._victory_open = False
        app._update()
        assert step_calls == 1


# ---------------------------------------------------------------------------
# META-F004: MAX_ELITE_CAMPS=256 포화 시 쿨타임 보존 + rare_boss 정리 + 호위 무한 파밍 차단
# ---------------------------------------------------------------------------


def test_meta_f004_elite_camp_saturation_cooldown_and_escort_anti_farm(tmp_path: Path) -> None:
    """256캠프 포화에도 중간보스 3일 쿨타임이 유지되고, 처치된 rare_boss 정리 및 96m 호위 리스폰 파밍이 차단된다."""
    sim = _make_sim(4242)
    sim.world.update_loaded_chunks(90, 90)
    sy = sim.world.get_surface_y(90, 90)
    sim.player.pos = Vec3(90.5, float(sy) + 0.05, 90.5)
    sim.monsters.clear()
    sim.elite_camps.clear()

    # A) 256개 포화 (비쿨타임 원거리 캠프 + 구세이브 잔존 rare_boss)
    for i in range(bosses.MAX_ELITE_CAMPS):
        if i < 5:
            sim.elite_camps[f"stale_rare_{i}"] = {
                "enemy_id": "void_architect",
                "home_pos": [600.0 + i * 20.0, 20.0, 600.0],
                "defeated_day": 1,
                "respawn_ready": False,
            }
        else:
            sim.elite_camps[f"far_open_{i}"] = {
                "enemy_id": "goblin_warlord",
                "home_pos": [700.0 + i * 10.0, 20.0, 700.0],
                "defeated_day": None,
                "respawn_ready": True,
            }
    assert len(sim.elite_camps) == bosses.MAX_ELITE_CAMPS

    # 신규 중간보스 처치 -> 256 상한 유지하면서도 쿨타임 기록이 절대 버려지지 않음
    cid_mid = "mid_cell_saturated_test"
    mid_mob = MonsterEntity(
        entity_id="mid_sat_1",
        enemy_id="alpha_bloodwolf",
        pos=Vec3(94.5, float(sy) + 0.05, 90.5),
        hp=1.0,
        max_hp=float(ENEMIES["alpha_bloodwolf"].max_hp),
    )
    mid_mob.home_pos = mid_mob.pos.copy()
    mid_mob.tier = "mid_boss"
    mid_mob.camp_id = cid_mid
    sim.monsters.append(mid_mob)
    bosses.kill_monster(sim, mid_mob, [])
    assert len(sim.elite_camps) <= bosses.MAX_ELITE_CAMPS
    assert cid_mid in sim.elite_camps
    assert sim.elite_camps[cid_mid]["respawn_ready"] is False
    assert sim.elite_camps[cid_mid]["defeated_day"] == sim.clock.day_number

    # 레어보스 처치 -> elite_camps에서 즉시 pop되어 슬롯 누수 없음
    cid_rare = "rare_void_test"
    sim.elite_camps[cid_rare] = {
        "enemy_id": "void_architect",
        "home_pos": [95.0, float(sy), 90.0],
        "defeated_day": None,
        "respawn_ready": True,
    }
    rare_mob = MonsterEntity(
        entity_id="rare_sat_1",
        enemy_id="void_architect",
        pos=Vec3(95.0, float(sy) + 0.05, 90.0),
        hp=1.0,
        max_hp=float(ENEMIES["void_architect"].max_hp),
    )
    rare_mob.home_pos = rare_mob.pos.copy()
    rare_mob.tier = "rare_boss"
    rare_mob.camp_id = cid_rare
    sim.monsters.append(rare_mob)
    bosses.kill_monster(sim, rare_mob, [])
    assert cid_rare not in sim.elite_camps

    # B) 96m+ 이탈·복귀 시 기처치 호위 무한 재생성 차단 (SaveStore 왕복 포함)
    sim.monsters.clear()
    sim.elite_camps.clear()
    farm_cid = "mid_farm_anti_test"
    home = Vec3(92.5, float(sy) + 0.05, 92.5)
    leader = bosses.spawn_midboss_camp(sim, "goblin_warlord", home, camp_id=farm_cid, events=[])
    assert leader is not None
    escorts = [m for m in sim.monsters if m is not leader and getattr(m, "camp_id", None) == farm_cid]
    assert len(escorts) >= 3

    # 호위 전원 처치 (리더는 생존)
    for esc in escorts:
        bosses.kill_monster(sim, esc, [])
    assert sim.elite_camps[farm_cid]["remaining_escorts"] == []

    # 120m 이탈 -> 리더 디스폰
    sim.player.pos = Vec3(home.x + 120.0, float(sy) + 0.05, home.z)
    bosses.update_monsters(sim, 0.05, [])
    assert leader not in sim.monsters
    assert sim.elite_camps[farm_cid]["remaining_escorts"] == []

    # 디스크 저장/재로드 후 40m 이내 복귀 -> 리더만 재활성화, 호위는 0체!
    store = SaveStore(tmp_path)
    store.save_world(sim.meta, sim.export_snapshot())
    meta_loaded, snap_loaded = store.load_world(sim.meta.slot_id)
    sim2 = SimulationEngine(meta_loaded, snapshot=snap_loaded)
    assert sim2.elite_camps[farm_cid]["remaining_escorts"] == []

    sim2.world.update_loaded_chunks(home.x, home.z)
    sim2.player.pos = Vec3(home.x + 18.0, float(sy) + 0.05, home.z)
    bosses.update_elite_camps(sim2, [])
    reactivated_leaders = [
        m for m in sim2.monsters if getattr(m, "camp_id", None) == farm_cid and getattr(m, "tier", "") == "mid_boss"
    ]
    reactivated_escorts = [
        m for m in sim2.monsters if getattr(m, "camp_id", None) == farm_cid and getattr(m, "tier", "") != "mid_boss"
    ]
    assert len(reactivated_leaders) == 1
    assert len(reactivated_escorts) == 0, f"기처치 호위가 무한 재생성됨: {len(reactivated_escorts)}"

    # 리더까지 처치 후 3일 경과 시에는 호위 편대가 정상 초기화되어 재스폰된다
    bosses.kill_monster(sim2, reactivated_leaders[0], [])
    sim2.clock.day_number += 3
    bosses.update_elite_camps(sim2, [])
    fresh_escorts = [
        m for m in sim2.monsters if getattr(m, "camp_id", None) == farm_cid and getattr(m, "tier", "") != "mid_boss"
    ]
    assert len(fresh_escorts) >= 3


# ---------------------------------------------------------------------------
# META-F005: 128x128 캐릭터 텍스처 고속화 및 NPC (canonical_role, variant_idx) 시드 통합
# ---------------------------------------------------------------------------


def test_meta_f005_character_texture_speed_and_npc_role_seed_dedup() -> None:
    """NPC 26+개체 빌드 시 역할/변형 기준 최대 8종 텍스처만 생성되고 5명 도시 진입이 < 80ms 이내여야 한다."""
    atlas._CHAR_TEX_CACHE.clear()
    atlas._CHAR_P3D_TEX_CACHE.clear()

    # 1) 5종 도시 NPC 콜드 생성 < 80ms (기존 294.7ms)
    t0 = time.perf_counter()
    for role in ("shopkeeper", "innkeeper", "portal_keeper", "guard", "villager"):
        img = atlas.build_character_texture_128(
            f"npc_{role}",
            ((100, 140, 110), (80, 110, 90), (230, 200, 90)),
            seed=sum(ord(c) for c in f"{role}:0") & 0xFFFF,
        )
        assert img.size == (128, 128) and img.mode == "RGBA"
    city_ms = (time.perf_counter() - t0) * 1000.0
    assert city_ms < 80.0, f"5 NPC 128x128 텍스처 생성 시간 과다: {city_ms:.2f}ms"

    # 2) mesh_builders.build_npc_model 26개 고유 npc_id -> 캐시 엔트리 <= 8개
    with load_with_render_stubs(["voxel_frontier.render.entity_renderer"]) as (_mods, _env):
        import voxel_frontier.render.mesh_builders as mb

        atlas._CHAR_TEX_CACHE.clear()
        roles = ("shopkeeper", "innkeeper", "portal_keeper", "guard", "villager")
        for idx in range(30):
            role = roles[idx % len(roles)]
            npc = SimpleNamespace(role=role, npc_id=f"settlement_{idx // 5}:npc_{role}_{idx}", yaw=0.0)
            mb.build_npc_model(npc, (0.0, 0.0, 0.0))
        assert len(atlas._CHAR_TEX_CACHE) <= 8, (
            f"개체별 npc_id 시드 누수 발생: {len(atlas._CHAR_TEX_CACHE)} textures"
        )


# ---------------------------------------------------------------------------
# META-F006: update_elite_camps 2Hz 스로틀링 & 원시 정수 고체/수면 조회 동등성·성능
# ---------------------------------------------------------------------------


def test_meta_f006_elite_camp_throttle_and_raw_int_solid_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    """원시 정수 chunk 조회가 BlockId Enum 조회와 100% 일치하고, update_elite_camps가 2Hz로 스로틀링된다."""
    sim = _make_sim(4242)
    sim.world.update_loaded_chunks(0, 0)

    # 1) 음수/양수/경계/미로드 좌표 전수 동등성 검증
    sample_coords = [
        (0, -1, 0),
        (0, 0, 0),
        (0, 14, 0),
        (0, 47, 0),
        (0, 48, 0),
        (-1, 16, -1),
        (-16, 15, -16),
        (-17, 15, -17),
        (15, 16, 15),
        (9999, 10, 9999),  # unloaded chunk
    ]
    for x, y, z in sample_coords:
        expected_solid = BLOCKS[sim.world.get_block_if_loaded(x, y, z)].solid
        assert sim.world.is_solid_if_loaded(x, y, z) is expected_solid
        expected_water = sim.world.get_block_if_loaded(x, y, z) == BlockId.WATER
        assert sim.world.is_water_if_loaded(x, y, z) is expected_water

    # 2) update_elite_camps 2Hz 스로틀링 확인 (60틱 = 1.0초 동안 2~3회 호출)
    calls = 0
    orig_update = bosses.update_elite_camps

    def _spy_update(s, evs):
        nonlocal calls
        calls += 1
        return orig_update(s, evs)

    monkeypatch.setattr(bosses, "update_elite_camps", _spy_update)
    sim._elite_camp_scan_timer = 0.0
    sim.monsters.clear()
    for _ in range(60):
        bosses.update_monsters(sim, 1.0 / 60.0, [])
    assert 2 <= calls <= 3, f"update_elite_camps 2Hz 스로틀링 실패: {calls} calls in 1.0s"


# ---------------------------------------------------------------------------
# META-F007: CI 워크플로 compileall에 tools 포함 확인
# ---------------------------------------------------------------------------


def test_meta_f007_ci_workflows_compileall_includes_tools() -> None:
    """GitHub Actions 및 GitLab CI compileall 명령이 tools/ 디렉터리를 포함해야 한다."""
    gh_wf = (REPO_ROOT / ".github" / "workflows" / "windows-release.yml").read_text(encoding="utf-8")
    gl_ci = (REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8")
    assert "compileall -q src tests packaging tools" in gh_wf
    assert "compileall -q src tests packaging tools" in gl_ci


# ---------------------------------------------------------------------------
# META-F008: X 키 전투 중 4번 스킬 우선 / 비전투·탑승 중 탈것 회수
# ---------------------------------------------------------------------------


def test_meta_f008_x_key_combat_prioritizes_skill4_over_vehicle_reclaim() -> None:
    """안전지대 외부 전투 중(비탑승 + 4번 스킬 장착) X 키는 탈것 철거 대신 4번 스킬을 우선 발동한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim(4242)
        sim.world.update_loaded_chunks(80, 80)
        sy = sim.world.get_surface_y(80, 80)
        sim.player.pos = Vec3(80.5, float(sy) + 0.05, 80.5)
        sim.player.unlocked_skills.add("frost_nova")
        sim.player.equipped_skills = ["whirlwind", "ground_slam", "vital_surge", "frost_nova"]
        sim.vehicles.clear()
        sim.vehicles["mc_combat"] = VehicleEntity("mc_combat", "minecart", Vec3(82.0, float(sy) + 0.1, 80.5))
        sim.monsters.clear()

        wolf = MonsterEntity(
            entity_id="wolf_x_test",
            enemy_id="wolf",
            pos=Vec3(85.0, float(sy) + 0.05, 80.5),
            hp=42.0,
            max_hp=42.0,
        )
        wolf.ai_state = "chase"
        sim.monsters.append(wolf)

        reclaimed: list[bool] = []
        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim
        app.mode = GameMode.PLAYING
        app._edges = {}
        app.hud = SimpleNamespace(
            _milestones_open=False,
            _victory_open=False,
            _keybinds_open=False,
            _skills_open=False,
        )
        app.reclaim_nearest_vehicle = lambda: reclaimed.append(True)

        # 1) 비탑승 전투 중 -> X 키는 4번 스킬 우선 (탈것 유지)
        app._on_input("x")
        assert app._edges.get("x") is True
        assert reclaimed == []

        # 2) 적 처치 후 비전투 -> X 키는 근처 탈것 회수 우선
        app._edges.clear()
        sim.monsters.clear()
        app._on_input("x")
        assert reclaimed == [True]
        assert app._edges.get("x") is not True

        # 3) META-F011: start_city 안전지대 내부에 주차된 탈것(<=6m) + 성벽 바깥 16m 이내 추적/습격 몹
        #    -> 안전지대 내부이므로 4번 스킬이 가로채지 않고 탈것 회수가 정상 실행되어야 한다
        plan = sim.world.settlement_plan
        start_city = next(s for s in plan.settlements if s.settlement_id == "start_city")
        safe_r = float(start_city.safe_radius)
        in_x = float(start_city.center_x) + max(0.0, safe_r - 2.0)
        in_z = float(start_city.center_z)
        out_x = float(start_city.center_x) + safe_r + 4.0
        out_z = float(start_city.center_z)
        sim.world.update_loaded_chunks(int(math.floor(in_x)), int(math.floor(in_z)))
        in_sy = float(sim.world.get_surface_y(int(math.floor(in_x)), int(math.floor(in_z))))
        out_sy = float(sim.world.get_surface_y(int(math.floor(out_x)), int(math.floor(out_z))))

        sim.player.pos = Vec3(in_x, in_sy + 0.05, in_z)
        assert sim.is_in_safe_zone() is True
        assert sim.is_in_safe_zone(out_x, out_z) is False
        assert math.hypot(out_x - in_x, out_z - in_z) <= 16.0

        sim.vehicles.clear()
        sim.vehicles["mc_safe"] = VehicleEntity(
            "mc_safe", "minecart", Vec3(in_x - 1.5, in_sy + 0.1, in_z)
        )
        raider = MonsterEntity(
            entity_id="raider_border_test",
            enemy_id="wolf",
            pos=Vec3(out_x, out_sy + 0.05, out_z),
            hp=42.0,
            max_hp=42.0,
            is_raider=True,
        )
        raider.ai_state = "chase"
        sim.monsters = [raider]

        reclaimed.clear()
        app._edges.clear()
        app._on_input("x")
        assert reclaimed == [True], "안전지대 내부에서는 성벽 밖 몹이 있어도 X 키가 탈것 회수를 우선해야 함"
        assert app._edges.get("x") is not True


# ---------------------------------------------------------------------------
# META-F009: 구버전(v1~v3) 고레벨 세이브 v4 마이그레이션 시 레벨 해금 스킬 소급 해금
# ---------------------------------------------------------------------------


def test_meta_f009_legacy_v3_high_level_save_retroactively_unlocks_level_skills() -> None:
    """schema_version=3, level=8 세이브 로드 시 Lv3/4/6 스킬이 즉시 소급 해금되어야 한다."""
    legacy_meta = WorldMeta(
        3,
        "legacy_v3_lv8",
        "LegacyV3",
        4242,
        "2026-12-27T00:00:00+00:00",
        "2026-12-27T00:00:00+00:00",
    )
    snap = WorldSnapshot(
        player={
            "pos": [0.5, 18.0, 0.5],
            "respawn_anchor": [0.5, 18.0, 0.5],
            "hp": 100.0,
            "max_hp": 100.0,
            "level": 8,
            "xp": 10,
            # v3 세이브에는 unlocked_skills 키가 없음
        },
        day_night_state={"day_number": 3, "time_of_day": 0.25},
    )
    sim = SimulationEngine(legacy_meta, snapshot=snap)
    expected_lv_skills = {
        sid for sid, sdef in SKILLS.items()
        if isinstance(sdef.unlock_level, int) and 0 < sdef.unlock_level <= 8
    }
    assert {"piercing_lunge", "arrow_volley", "frost_nova"}.issubset(expected_lv_skills)
    assert expected_lv_skills.issubset(sim.player.unlocked_skills)

    # 반대로 명시적 v4 세이브의 커스텀 unlocked_skills 부분집합은 덮어쓰지 않고 보존한다
    v4_meta = WorldMeta(
        CURRENT_SCHEMA_VERSION,
        "v4_custom",
        "V4Custom",
        4242,
        "2027-01-01T00:00:00+00:00",
        "2027-01-01T00:00:00+00:00",
    )
    v4_snap = WorldSnapshot(
        player={
            "pos": [0.5, 18.0, 0.5],
            "respawn_anchor": [0.5, 18.0, 0.5],
            "hp": 100.0,
            "max_hp": 100.0,
            "level": 8,
            "unlocked_skills": ["whirlwind"],
        },
        day_night_state={"day_number": 3, "time_of_day": 0.25},
    )
    sim_v4 = SimulationEngine(v4_meta, snapshot=v4_snap)
    assert sim_v4.player.unlocked_skills == {"whirlwind"}
