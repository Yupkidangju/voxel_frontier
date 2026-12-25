"""Turn 5 독립 감사(docs/audit/audit_report_5.md) 회귀 테스트.

대상: DBG-F015, DBG-F016, DBG-F017, DBG-F018, IMP-F014.
"""

from __future__ import annotations

import math
from pathlib import Path
import sys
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

from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.types import (
    BlockId,
    CURRENT_SCHEMA_VERSION,
    InputState,
    ItemStack,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import ENEMIES
from voxel_frontier.game import bosses
from voxel_frontier.game.entities import DropEntity, MonsterEntity, VehicleEntity
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.physics import collides_aabb, default_solid_query


REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_sim(seed: int = 4242) -> SimulationEngine:
    meta = WorldMeta(
        CURRENT_SCHEMA_VERSION,
        f"turn5_{seed}",
        "Turn5 테스트",
        seed,
        "2026-12-25T00:00:00+00:00",
        "2026-12-25T00:00:00+00:00",
        1,
        0.15,
        0.0,
    )
    return SimulationEngine(meta)


def test_dbg_f015_distant_vehicles_drops_boss_shadows_and_particles_do_not_reload_unloaded_chunks() -> None:
    """원거리 탈것·드랍·보스·접지 그림자·파티클이 언로드된 청크 (0, 0)을 재생성하지 않아야 한다."""
    sim = _make_sim(4242)
    sim.monsters.clear()
    sim.drops.clear()
    sim.vehicles.clear()

    sy0 = sim.world.get_surface_y(0, 0)
    # 원거리 (0, 0) 청크에 나룻배·광산수레·드랍·보스 배치
    sim.vehicles["rb_far"] = VehicleEntity("rb_far", "rowboat", Vec3(0.5, float(sy0) + 0.1, 0.5))
    sim.vehicles["mc_far"] = VehicleEntity("mc_far", "minecart", Vec3(2.5, float(sy0) + 0.1, 2.5))
    sim.drops.append(
        DropEntity("d_far", "wood_log", 1, Vec3(1.5, float(sy0) + 0.5, 1.5), vel=Vec3(0.2, -1.0, 0.0), ttl=60.0)
    )
    edef = ENEMIES["crystal_lord"]
    sim.monsters.append(
        MonsterEntity(
            entity_id="boss_far",
            enemy_id="crystal_lord",
            pos=Vec3(3.5, float(sy0) + 1.0, 3.5),
            hp=float(edef.max_hp),
            max_hp=float(edef.max_hp),
            boss_phase=1,
            boss_skill_timer=4.5,
        )
    )

    # 플레이어를 멀리 이동해 (0, 0) 청크를 언로드
    sy_far = sim.world.get_surface_y(200, 200)
    sim.player.pos = Vec3(200.5, float(sy_far) + 0.05, 200.5)
    sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
    assert (0, 0) not in sim.world.chunks

    # 시뮬레이션 5틱 진행 후에도 (0, 0)은 재로드되지 않아야 함
    for _ in range(5):
        sim.step(0.05, InputState())
    assert (0, 0) not in sim.world.chunks

    # 렌더러 접지 그림자 탐색 및 VFX 바운스 파티클도 (0, 0)을 재로드하지 않아야 함
    with load_with_render_stubs(["voxel_frontier.render.entity_renderer"]) as (mods, _env):
        import voxel_frontier.render.vfx as vfx_mod

        er_mod = mods["voxel_frontier.render.entity_renderer"]

        gy = er_mod._find_ground_y_below(sim.world, 0.5, float(sy0) + 1.0, 0.5)
        assert (0, 0) not in sim.world.chunks
        assert gy <= float(sy0) + 1.0 - 12.0

        er = er_mod.EntityRenderer()
        er.sync(sim, 0.05, None, None)
        assert (0, 0) not in sim.world.chunks
        assert er._vehicle_shadows["rb_far"].enabled is False
        assert er._mob_shadows["boss_far"].enabled is False

        particles: list = []
        vfx_mod.spawn_debris_burst(er.root, particles, 0.5, float(sy0) + 1.0, 0.5, "#94A3B8", count=4)
        for pt in particles:
            pt.vy = -4.0
        vfx_mod.update_particles(particles, 0.05, world=sim.world)
        assert (0, 0) not in sim.world.chunks


@pytest.mark.parametrize("boss_id", ("forest_guardian", "mountain_golem_boss", "crystal_lord"))
def test_dbg_f016_all_three_bosses_spawn_collision_free_and_move_on_seed_4242(boss_id: str) -> None:
    """기본 시드 4242에서 보스 3종 모두 소환 즉시 비충돌이며 40틱(2.0s) 동안 정상 이동해야 한다."""
    sim = _make_sim(4242)
    sim.monsters.clear()
    sim.player.hp = 9999.0
    sim.player.max_hp = 9999.0

    boss = sim.summon_boss(boss_id, [])
    assert boss is not None

    edef = ENEMIES[boss_id]
    half_w = min(0.95, max(0.36, edef.size[0] * 0.36))
    is_solid = default_solid_query(sim.world, sim._blocked_structure_cells())
    assert not collides_aabb(boss.pos, half_w, edef.size[1], is_solid)

    start = boss.pos.copy()
    for _ in range(40):
        sim.step(0.05, InputState())
    moved = math.hypot(boss.pos.x - start.x, boss.pos.y - start.y, boss.pos.z - start.z)
    assert moved > 0.5, f"{boss_id} stuck at {start} -> {boss.pos} (moved={moved:.6f})"


def test_dbg_f016_boss_spawn_avoids_dense_leaf_canopy() -> None:
    """소환 예정 지점에 인위적 나뭇잎 밀집 캐노피가 있어도 충돌 없는 인근/수직 위치로 소환되어야 한다."""
    sim = _make_sim(4242)
    sim.monsters.clear()
    sim.player.hp = 9999.0
    sim.player.max_hp = 9999.0

    bx = int(round(sim.player.pos.x + sim.player.facing_x * 12.0))
    bz = int(round(sim.player.pos.z + sim.player.facing_z * 12.0))
    sy = sim.world.get_terrain_surface_y(bx, bz)
    for dx in range(-2, 3):
        for dz in range(-2, 3):
            for dy in range(1, 4):
                sim.world.set_block(bx + dx, sy + dy, bz + dz, BlockId.LEAVES, record_delta=False)

    boss = sim.summon_boss("forest_guardian", [])
    assert boss is not None
    edef = ENEMIES["forest_guardian"]
    half_w = min(0.95, max(0.36, edef.size[0] * 0.36))
    is_solid = default_solid_query(sim.world, sim._blocked_structure_cells())
    assert not collides_aabb(boss.pos, half_w, edef.size[1], is_solid)

    start = boss.pos.copy()
    for _ in range(40):
        sim.step(0.05, InputState())
    moved = math.hypot(boss.pos.x - start.x, boss.pos.y - start.y, boss.pos.z - start.z)
    assert moved > 0.5


def test_dbg_f017_bobber_dive_hover_mob_and_rowboat_render_y_match_simulation_ssot() -> None:
    """낚시 찌 잠수, 부유 몹, 나룻배 렌더 Y가 시뮬레이션 위치 단일 기준과 일치해야 한다."""
    with load_with_render_stubs(["voxel_frontier.render.entity_renderer"]) as (mods, _env):
        er_mod = mods["voxel_frontier.render.entity_renderer"]
        er = er_mod.EntityRenderer()
        sim = _make_sim(4242)
        sim.monsters.clear()
        sim.vehicles.clear()
        sy = float(sim.world.get_surface_y(0, 0))

        # 1) 낚시 입질 잠수: bobber_pos.y = anchor_y + bobber_dip (< anchor_y)
        anchor_y = 14.84
        sim.fishing.active = True
        sim.fishing.phase = "bite"
        sim.fishing.bobber_dip = -0.30
        sim.fishing.bobber_pos = Vec3(2.5, anchor_y - 0.30, 2.5)

        # 2) 부유 몬스터: mob.pos.y가 이미 hover_offset을 포함
        wisp = MonsterEntity("m_wisp", "crystal_wisp", Vec3(4.5, sy + 0.85, 2.5), hp=40.0, max_hp=40.0)
        wisp.hover_offset = 0.85
        sim.monsters.append(wisp)

        # 3) 나룻배: veh.pos.y가 이미 bob_offset을 포함
        boat = VehicleEntity("v_boat", "rowboat", Vec3(6.5, 14.98, 2.5), bob_offset=0.14, speed=3.0)
        sim.vehicles[boat.vehicle_id] = boat

        er.sync(sim, 0.05, None, None)

        assert er.bobber.position.y == pytest.approx(sim.fishing.bobber_pos.y)
        assert er.bobber.position.y < anchor_y
        assert er.mob_nodes["m_wisp"].position.y == pytest.approx(wisp.pos.y)
        assert er.vehicle_nodes["v_boat"].position.y == pytest.approx(boat.pos.y)


def test_dbg_f018_bosses_hit_event_knock_dir_fires_directional_sparks_in_entity_renderer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """bosses.py가 발행한 EventKind.HIT(knock_dir)가 EntityRenderer에서 spawn_directional_sparks를 호출해야 한다."""
    sim = _make_sim(4242)
    sim.monsters.clear()
    sy = float(sim.world.get_surface_y(0, 0))
    sim.player.pos = Vec3(0.5, sy + 0.05, 0.5)
    sim.player.facing_x = 1.0
    sim.player.facing_z = 0.0
    sim.inventory.hotbar[0] = ItemStack("iron_sword", 1)
    sim.player.active_hotbar = 0
    mob = MonsterEntity("m_hit", "goblin", Vec3(2.0, sy + 0.05, 0.5), hp=100.0, max_hp=100.0)
    sim.monsters.append(mob)

    events: list = []
    bosses.perform_attack(sim, is_heavy=False, events=events)
    hit_events = [e for e in events if e.kind == EventKind.HIT]
    assert hit_events, "perform_attack가 EventKind.HIT를 발행해야 함"
    assert "knock_dir" in hit_events[0].payload

    with load_with_render_stubs(["voxel_frontier.render.entity_renderer"]) as (mods, _env):
        import voxel_frontier.render.vfx as vfx_mod

        er_mod = mods["voxel_frontier.render.entity_renderer"]
        er = er_mod.EntityRenderer()

        calls: list[tuple] = []
        orig = vfx_mod.spawn_directional_sparks

        def _spy(*args, **kwargs):
            calls.append((args, kwargs))
            return orig(*args, **kwargs)

        monkeypatch.setattr(vfx_mod, "spawn_directional_sparks", _spy)

        er.handle_events(hit_events)
        assert len(calls) == 1

        # 레거시 knockback_dir 키도 계속 호환되어야 함
        er.handle_events([make_event(EventKind.HIT, pos=[2.0, sy, 0.5], damage=12, is_crit=False, knockback_dir=[0.0, 1.0])])
        assert len(calls) == 2


def test_imp_f014_shaders_pow_guard_and_doc_parity() -> None:
    """GLSL pow(0.0, y) 가드 및 Turn 5 잔여 문서 수치·시그니처 정합성을 검증한다."""
    shaders_src = (REPO_ROOT / "src" / "voxel_frontier" / "render" / "shaders.py").read_text(encoding="utf-8")
    assert "pow(max(1.0 - max(dot(n, view_dir), 0.0), 1e-5), 3.0)" in shaders_src
    assert "pow(max(dot(n, half_v), 1e-5), 28.0)" in shaders_src
    assert "float ndh = max(dot(n, half_sun), 1e-5);" in shaders_src
    assert "pow(max(1.0 - max(dot(n, view_dir), 0.0), 0.0)" not in shaders_src
    assert "pow(max(dot(n, half_v), 0.0)" not in shaders_src

    spec_text = (REPO_ROOT / "spec.md").read_text(encoding="utf-8")
    designs_text = (REPO_ROOT / "designs.md").read_text(encoding="utf-8")
    lessons_text = (REPO_ROOT / "LESSONS_LEARNED.md").read_text(encoding="utf-8")

    assert "404키" not in spec_text
    assert "1,391 LOC" not in spec_text
    assert "1,391 LOC" not in designs_text
    assert "1,391 LOC" not in lessons_text
    assert "nearest_reclaimable_vehicle(" in spec_text
