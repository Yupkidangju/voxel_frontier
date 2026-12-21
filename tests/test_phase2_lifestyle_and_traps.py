"""Phase 2 검증: 농사 경작/성장/수확, 요리·연금 스테이션 및 버프, 낚시, 가시/감속 함정."""

from voxel_frontier.core.types import BlockId, InputState, ItemStack, StructureInstance, Vec3, WorldMeta
from voxel_frontier.game.crafting import execute_craft
from voxel_frontier.game.entities import MonsterEntity
from voxel_frontier.game.inventory import InventoryState
from voxel_frontier.game.simulation import SimulationEngine


def _make_sim() -> SimulationEngine:
    meta = WorldMeta(2, "p2", "Phase2Test", 2026, "2026-12-21T00:00:00+00:00", "2026-12-21T00:00:00+00:00")
    return SimulationEngine(meta)


def test_farming_till_plant_grow_and_harvest():
    sim = _make_sim()
    sy = sim.world.get_surface_y(0, 0)
    target = (1, sy - 1, 0)
    sim.world.set_block(target[0], target[1], target[2], BlockId.GRASS)
    sim.world.set_block(target[0], target[1] + 1, target[2], BlockId.AIR)

    sim.inventory.hotbar[0] = ItemStack("hoe", 1)
    sim.player.active_hotbar = 0
    sim.step(0.05, InputState(primary_pressed=True, target_block=target))
    assert sim.world.get_block(*target) == BlockId.FARMLAND

    sim.inventory.hotbar[0] = ItemStack("wheat_seed", 3)
    sim.step(0.05, InputState(primary_pressed=True, target_block=target))
    cpos = (target[0], target[1] + 1, target[2])
    assert cpos in sim.crops
    assert sim.inventory.count_item("wheat_seed") == 2

    # 성장 가속 검증 (단계 3 도달)
    sim.crops[cpos].growth = 99.5
    sim.step(0.05, InputState())
    sim.crops[cpos].growth = 100.0
    sim.crops[cpos].stage = 3
    sim.step(0.05, InputState())

    _, evs = sim.interact_nearest()
    assert cpos not in sim.crops
    assert any(e.kind == "crop_harvest" for e in evs)
    assert any(d.item_id == "wheat" and d.quantity == 2 for d in sim.drops)


def test_cooking_pot_and_alchemy_bench_stations_and_buffs():
    inv = InventoryState()
    inv.add_item("raw_fish", 1)
    assert execute_craft("cook_fish", inv, near_workbench=False, near_furnace=False).reason == "toast.need_cooking_pot"
    assert execute_craft("cook_fish", inv, near_workbench=False, near_furnace=False, near_cooking_pot=True).ok

    inv.add_item("slime_gel", 2)
    inv.add_item("crystal_shard", 2)
    inv.add_item("raw_meat", 1)
    assert execute_craft("brew_power_elixir", inv, False, False).reason == "toast.need_alchemy_bench"
    assert execute_craft("brew_power_elixir", inv, False, False, near_alchemy_bench=True).ok

    sim = _make_sim()
    sim.inventory.hotbar[0] = ItemStack("power_elixir", 1)
    sim.player.active_hotbar = 0
    sim.step(0.05, InputState(primary_pressed=True))
    assert sim.player.buff_attack_mult >= 1.35
    assert sim.player.buff_timer > 30.0


def test_fishing_cast_bite_and_catch_flow():
    sim = _make_sim()
    px, py, pz = int(sim.player.pos.x), int(sim.player.pos.y), int(sim.player.pos.z)
    sim.world.set_block(px + 2, py - 1, pz, BlockId.WATER)
    sim.inventory.hotbar[0] = ItemStack("fishing_rod", 1)
    sim.player.active_hotbar = 0

    evs = sim.step(0.05, InputState(primary_pressed=True))
    assert sim.fishing.active and sim.fishing.phase == "waiting"
    assert any(e.kind == "fishing_cast" for e in evs)

    sim.fishing.wait_timer = 0.01
    evs = sim.step(0.05, InputState())
    assert sim.fishing.phase == "bite"
    assert any(e.kind == "fishing_bite" for e in evs)

    evs = sim.step(0.05, InputState(interact_pressed=True))
    assert not sim.fishing.active
    assert sim.inventory.count_item("raw_fish") == 1
    assert any(e.kind == "fishing_catch" for e in evs)


def test_spike_and_slow_traps_affect_monsters():
    sim = _make_sim()
    sy = int(sim.player.pos.y)
    tx, tz = int(sim.player.pos.x) + 4, int(sim.player.pos.z)
    sim.structures[(tx, sy, tz)] = StructureInstance("sp_1", "spike_trap", tx, sy, tz)
    sim.structures[(tx, sy, tz + 1)] = StructureInstance("sl_1", "slow_trap", tx, sy, tz + 1)

    mob = MonsterEntity("m_trap", "rock_golem", Vec3(tx + 0.5, float(sy), tz + 0.5), hp=95.0, max_hp=95.0)
    sim.monsters.append(mob)
    evs = sim.step(0.05, InputState())
    assert mob.hp < 95.0
    assert mob.slow_timer > 0.0
    assert any(e.kind == "trap_trigger" for e in evs)
