"""Phase 4 검증: 유적 랜드마크 중복 방지 생성, 장비 강화(+0~+5), 채굴 진행도, 스키마 v3 왕복, .gitlab-ci.yml 존재 확인."""

from pathlib import Path

from voxel_frontier.core.types import InputState, ItemStack, StructureInstance, WorldMeta
from voxel_frontier.game.save_store import SaveStore
from voxel_frontier.game.simulation import SimulationEngine


def _make_sim(seed: int = 4040) -> SimulationEngine:
    meta = WorldMeta(3, "p4", "Phase4Test", seed, "2026-12-21T00:00:00+00:00", "2026-12-21T00:00:00+00:00")
    return SimulationEngine(meta)


def test_gear_upgrades_station_gate_costs_and_stat_bonuses():
    sim = _make_sim()
    base_atk, _, _, _, _ = sim.effective_weapon()
    base_def = sim.effective_armor_defense()

    # 작업대/용광로 없이 실패
    sim.inventory.add_item("copper_ingot", 4)
    res = sim.upgrade_gear("weapon")
    assert not res.ok and res.reason == "toast.upgrade_need_station"

    # 작업대 설치 후 무기/갑옷 강화 성공
    sy = int(sim.player.pos.y)
    sim.structures[(int(sim.player.pos.x) + 1, sy, int(sim.player.pos.z))] = StructureInstance(
        "wb_up", "workbench", int(sim.player.pos.x) + 1, sy, int(sim.player.pos.z)
    )
    assert sim.upgrade_gear("weapon").ok
    new_atk, _, _, _, _ = sim.effective_weapon()
    assert new_atk == base_atk + 4

    sim.inventory.add_item("copper_ingot", 2)
    assert sim.upgrade_gear("armor").ok
    assert sim.effective_armor_defense() == base_def + 4

    # 재료 부족 시 실패
    res_fail = sim.upgrade_gear("weapon")
    assert not res_fail.ok and res_fail.reason == "toast.no_materials"

    # 최대 강화 도달 시 차단
    sim.player.gear_upgrades["tool"] = 5
    res_max = sim.upgrade_gear("tool")
    assert not res_max.ok and res_max.reason == "toast.upgrade_max"


def test_landmarks_spawn_once_with_loot_chest_and_persist_v3(tmp_path: Path):
    sim = _make_sim(seed=7777)
    # 넓은 범위 청크 탐색으로 최소 1개 이상 유적 랜드마크 확인
    events = []
    chunks = [(cx, cz) for cz in range(-8, 9) for cx in range(-8, 9)]
    for cx, cz in chunks:
        sim.world.ensure_chunk(cx, cz)
    sim._populate_chunk_landmarks(chunks, events)

    assert len(sim.claimed_landmarks) >= 1
    loot_chests = [sid for sid in sim.chests if sid.startswith("loot_")]
    assert len(loot_chests) >= 1
    assert any(slot is not None for slot in sim.chests[loot_chests[0]])

    # 동일 청크 재호출 시 중복 생성되지 않음
    count_before = len(loot_chests)
    sim._populate_chunk_landmarks(chunks, events)
    assert len([sid for sid in sim.chests if sid.startswith("loot_")]) == count_before

    # v3 저장/불러오기 왕복
    store = SaveStore(tmp_path / "saves")
    sim.player.gear_upgrades["weapon"] = 2
    assert store.save_world(sim.meta, sim.export_snapshot()).ok
    loaded = store.load_world(sim.meta.slot_id)
    assert loaded is not None and loaded[1] is not None
    sim2 = SimulationEngine(loaded[0], loaded[1])
    assert sim2.claimed_landmarks == sim.claimed_landmarks
    assert sim2.player.gear_upgrades["weapon"] == 2


def test_mining_progress_tracks_needed_time():
    sim = _make_sim()
    sy = int(sim.player.pos.y)
    target = (1, sy - 1, 0)
    sim.inventory.hotbar[0] = ItemStack("wood_pickaxe", 1)
    sim.player.active_hotbar = 0
    sim.step(0.05, InputState(primary_held=True, target_block=target))
    assert sim.player.mining_needed > 0.0
    assert sim.player.mining_progress > 0.0


def test_gitlab_ci_config_has_required_stages():
    ci_path = Path(__file__).resolve().parents[1] / ".gitlab-ci.yml"
    assert ci_path.is_file()
    text = ci_path.read_text(encoding="utf-8")
    for token in ("test_headless:", "smoke_offscreen:", "build_package:", "release_tag:", "pytest", "xvfb-run"):
        assert token in text
