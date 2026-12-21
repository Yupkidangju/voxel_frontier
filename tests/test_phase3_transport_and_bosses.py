"""Phase 3 검증: 철로/광산 수레, 나룻배, 웨이포인트 텔레포트, 3대 보스 페이즈/토벌, 무피격 습격 보상, v1->v2 저장 호환."""

from pathlib import Path

from voxel_frontier.core.types import BlockId, GameMode, InputState, ItemStack, StructureInstance, Vec3, WorldMeta
from voxel_frontier.game.entities import CropState, VehicleEntity
from voxel_frontier.game.save_store import SaveStore, WorldSnapshot
from voxel_frontier.game.simulation import SimulationEngine


def _make_sim() -> SimulationEngine:
    meta = WorldMeta(2, "p3", "Phase3Test", 3030, "2026-12-21T00:00:00+00:00", "2026-12-21T00:00:00+00:00")
    return SimulationEngine(meta)


def test_minecart_riding_on_rails_and_rowboat_on_water():
    sim = _make_sim()
    sy = int(sim.player.pos.y)
    px, pz = int(sim.player.pos.x), int(sim.player.pos.z)
    for dx in range(6):
        sim.structures[(px + dx, sy, pz)] = StructureInstance(f"r_{dx}", "rail_track", px + dx, sy, pz)
    sim.vehicles["c1"] = VehicleEntity("c1", "minecart", Vec3(px + 0.5, float(sy) + 0.1, pz + 0.5))

    _, evs = sim.interact_nearest()
    assert sim.player.riding_vehicle_id == "c1"
    start_x = sim.player.pos.x
    for _ in range(5):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.player.pos.x > start_x + 1.5
    _, evs = sim.interact_nearest()
    assert sim.player.riding_vehicle_id is None

    # 나룻배 물 위 고속 이동
    bx, bz = px + 10, pz + 10
    for dx in range(6):
        sim.world.set_block(bx + dx, sy - 1, bz, BlockId.WATER)
    sim.player.pos = Vec3(bx + 0.5, float(sy), bz + 0.5)
    sim.vehicles["b1"] = VehicleEntity("b1", "rowboat", Vec3(bx + 0.5, float(sy) - 0.1, bz + 0.5))
    sim.interact_nearest()
    assert sim.player.riding_vehicle_id == "b1"
    b_start = sim.player.pos.x
    for _ in range(4):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.player.pos.x > b_start + 1.0


def test_waypoint_teleport_flow():
    sim = _make_sim()
    sy = int(sim.player.pos.y)
    px, pz = int(sim.player.pos.x), int(sim.player.pos.z)
    sim.structures[(px + 1, sy, pz)] = StructureInstance("wp_1", "waypoint_obelisk", px + 1, sy, pz, activated=True)
    sim.structures[(px + 40, sy, pz + 40)] = StructureInstance("wp_2", "waypoint_obelisk", px + 40, sy, pz + 40, activated=True)

    sim.interact_nearest()
    assert sim.mode == GameMode.WAYPOINT
    res, evs = sim.teleport_to_waypoint("wp_2")
    assert res.ok and sim.mode == GameMode.PLAYING
    assert sim.player.pos.x > px + 35
    assert any(e.kind == "teleport" for e in evs)


def test_boss_summon_phase2_and_all_cleared_victory():
    sim = _make_sim()
    evs = []
    b1 = sim.summon_boss("forest_guardian", evs)
    assert b1 is not None and any(e.kind == "boss_spawn" for e in evs)

    # 2페이즈 돌입 검증
    b1.hp = b1.max_hp * 0.4
    p2_evs = sim.step(0.05, InputState())
    assert b1.boss_phase == 2
    assert any(e.kind == "boss_aoe" for e in p2_evs)

    # 3대 보스 토벌 완료 검증
    kill_evs = []
    sim._kill_monster(b1, kill_evs)
    b2 = sim.summon_boss("mountain_golem_boss", kill_evs)
    assert b2 is not None
    sim._kill_monster(b2, kill_evs)
    b3 = sim.summon_boss("crystal_lord", kill_evs)
    assert b3 is not None
    sim._kill_monster(b3, kill_evs)
    assert set(sim.player.defeated_bosses) == {"forest_guardian", "mountain_golem_boss", "crystal_lord"}
    assert any("모두 토벌" in e.payload.get("text", "") for e in kill_evs if e.kind == "toast")


def test_flawless_raid_clear_bonus_on_dawn():
    sim = _make_sim()
    sim.clock.day_number = 1
    sim.clock.time_of_day = 0.89995
    sim.clock.raid_active = True
    sim.clock.raid_spawned_today = True
    sim.clock.raid_damage_taken = 0.0
    evs = sim.step(0.05, InputState())
    assert any("완벽한 방어" in e.payload.get("text", "") for e in evs if e.kind == "toast")
    assert sim.inventory.count_item("ration") >= 1


def test_save_schema_v2_roundtrip_crops_and_vehicles(tmp_path: Path):
    store = SaveStore(tmp_path / "saves")
    sim = _make_sim()
    sim.crops[(2, 17, 2)] = CropState("wheat", 2, 17, 2, growth=55.0, stage=1)
    sim.vehicles["v1"] = VehicleEntity("v1", "minecart", Vec3(3.5, 17.1, 3.5), yaw=90.0)
    sim.player.defeated_bosses.append("forest_guardian")

    res = store.save_world(sim.meta, sim.export_snapshot())
    assert res.ok
    loaded = store.load_world(sim.meta.slot_id)
    assert loaded is not None and loaded[1] is not None
    sim2 = SimulationEngine(loaded[0], loaded[1])
    assert (2, 17, 2) in sim2.crops and sim2.crops[(2, 17, 2)].stage == 1
    assert "v1" in sim2.vehicles and sim2.vehicles["v1"].kind == "minecart"
    assert "forest_guardian" in sim2.player.defeated_bosses
