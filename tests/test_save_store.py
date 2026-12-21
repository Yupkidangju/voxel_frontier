"""멀티 슬롯 JSON 델타 저장·불러오기·삭제 및 경로 트래버설 방어 테스트."""

from pathlib import Path

from voxel_frontier.core.types import StructureInstance
from voxel_frontier.game.save_store import SaveStore, WorldSnapshot


def test_save_load_delete_roundtrip(tmp_path: Path):
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("Test Frontier", seed=2026)
    snap = WorldSnapshot(
        player={"pos": [1.5, 18.0, -2.5], "hp": 88.0, "level": 3, "inventory": {"hotbar": [], "backpack": [], "equipment": {}}},
        deltas={"0,0": {"1,16,2": 9}},
        structures=[StructureInstance("wb_1", "workbench", 2, 17, 2, rotation=1)],
    )
    res = store.save_world(meta, snap)
    assert res.ok

    listed = store.list_slots()
    assert len(listed) == 1 and listed[0].seed == 2026

    loaded = store.load_world(meta.slot_id)
    assert loaded is not None
    l_meta, l_snap = loaded
    assert l_meta.world_name == "Test Frontier"
    assert l_snap is not None
    assert l_snap.deltas["0,0"]["1,16,2"] == 9
    assert l_snap.structures[0].structure_type == "workbench"

    assert store.delete_world(meta.slot_id) is True
    assert store.list_slots() == []


def test_path_traversal_slot_id_is_rejected(tmp_path: Path):
    store = SaveStore(tmp_path / "saves")
    assert store.load_world("../etc") is None
    assert store.delete_world("../../tmp") is False
