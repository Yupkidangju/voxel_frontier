"""Turn 1 독립 감사(docs/audit/audit_report_1.md) 전 항목 회귀 테스트 스위트.

Covers: IMP-F001~F008, DBG-F001~F007, SEC-F001~F003, XPF-F001~F002.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
import sys

import pytest

from voxel_frontier.core.config import resolve_runtime_root
from voxel_frontier.core.math_utils import compute_ortho_ray_origin, deterministic_seed
from voxel_frontier.core.types import BlockId, InputState, ItemStack, StructureInstance, Vec3, WorldMeta
from voxel_frontier.data.catalog import BIOMES, ENEMIES, ITEMS, SKILLS, STRUCTURES, load_i18n
from voxel_frontier.game.entities import CropState, MonsterEntity
from voxel_frontier.game.inventory import make_empty_chest
from voxel_frontier.game.save_store import SaveStore, WorldSnapshot
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.mesher import build_chunk_mesh
from voxel_frontier.world.physics import raycast_voxel


REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_sim(seed: int = 4242) -> SimulationEngine:
    meta = WorldMeta(3, "audit_reg", "AuditReg", seed, "2026-12-21T00:00:00+00:00", "2026-12-21T00:00:00+00:00")
    return SimulationEngine(meta)


def test_imp_f001_equipped_tool_used_for_mining_and_unequip():
    sim = _make_sim()
    sim.inventory.backpack[0] = ItemStack("iron_pickaxe", 1)
    assert sim.inventory.swap_or_equip("backpack", 0)
    assert sim.inventory.equipment["tool"] is not None
    assert sim.inventory.equipment["tool"].item_id == "iron_pickaxe"

    # 빈 핫바 슬롯 선택 시에도 장착 도구(equipment["tool"])가 채굴 파워/상성에 반영됨
    sim.inventory.hotbar[8] = None
    sim.select_hotbar(8)
    power, kind = sim.effective_tool()
    assert power == ITEMS["iron_pickaxe"].tool_power
    assert kind == "tool_pickaxe"

    tx, ty, tz = int(sim.player.pos.x) + 1, int(sim.player.pos.y) - 1, int(sim.player.pos.z)
    sim.world.set_block(tx, ty, tz, BlockId.STONE, record_delta=True)
    sim.step(0.05, InputState(primary_held=True, target_block=(tx, ty, tz)))
    expected_time = 1.40 / (3.2 * 2.5)
    assert math.isclose(sim.player.mining_needed, expected_time, rel_tol=1e-3)

    # 해제 시 백팩으로 복귀
    assert sim.inventory.unequip("tool") is True
    assert sim.inventory.equipment["tool"] is None
    assert sim.inventory.count_item("iron_pickaxe") == 1


def test_imp_f002_storage_ui_renders_backpack_and_domain_transfer():
    hud_src = (REPO_ROOT / "src" / "voxel_frontier" / "render" / "hud.py").read_text(encoding="utf-8")
    storage_section = hud_src.split("def show_storage", 1)[1].split("def show_waypoint", 1)[0]
    assert "sim.inventory.backpack" in storage_section
    assert 'on_inv_click("backpack"' in storage_section
    assert 'on_inv_click("hotbar"' in storage_section

    sim = _make_sim()
    sim.chests["c_test"] = make_empty_chest()
    sim.active_chest_id = "c_test"
    sim.inventory.backpack[0] = ItemStack("crystal_shard", 5)
    assert sim.transfer_item_to_active_chest("backpack", 0)
    assert sim.inventory.backpack[0] is None
    assert sim.chests["c_test"][0] is not None and sim.chests["c_test"][0].quantity == 5


def test_imp_f003_vital_surge_speed_buff_and_ranged_defense_and_turret_fixed():
    sim = _make_sim()
    sim.player.hp = 50.0
    sim.step(0.016, InputState(skill_3_pressed=True))
    assert sim.player.buff_attack_mult == pytest.approx(1.20)
    assert sim.player.buff_speed_mult == pytest.approx(1.20)

    # wood_bow (13) + base_attack (8) = 21 vs rock_golem (DEF 14) -> round(21 * 100 / 114) = 18
    sim.monsters.clear()
    golem = MonsterEntity(
        "g_test", "rock_golem",
        pos=Vec3(sim.player.pos.x + 1.5, sim.player.pos.y, sim.player.pos.z),
        hp=95.0, max_hp=95.0,
    )
    sim.monsters.append(golem)
    sim.inventory.hotbar[0] = ItemStack("wood_bow", 1)
    sim.select_hotbar(0)
    sim.player.buff_attack_mult = 1.0
    sim.player.buff_speed_mult = 1.0
    sim.player.buff_timer = 0.0
    sim.player.facing_x, sim.player.facing_z = 1.0, 0.0
    sim.step(0.02, InputState(primary_pressed=True, aim_dir_x=1.0, aim_dir_z=0.0))
    # 투사체 비행 후 명중
    for _ in range(5):
        sim.step(0.03, InputState())
    assert golem.hp == pytest.approx(95.0 - 18.0)

    # 방어 포탑(arrow_turret)은 고정 피해 18 (apply_defense=False)
    sim.projectiles.clear()
    golem.hp = 95.0
    sy = int(sim.player.pos.y)
    tx, tz = int(sim.player.pos.x), int(sim.player.pos.z)
    sim.structures[(tx, sy, tz)] = StructureInstance("tur_1", "arrow_turret", tx, sy, tz, cooldown=0.0)
    for _ in range(15):
        sim.step(0.02, InputState())
    assert golem.hp == pytest.approx(95.0 - 18.0)


def test_imp_f004_initial_spawn_landmarks_created_without_manual_call(tmp_path: Path):
    for seed in (1, 2, 3):
        sim = _make_sim(seed=seed)
        assert len(sim.claimed_landmarks) >= 1
        assert any(sid.startswith("loot_") for sid in sim.chests)

    # 세이브 복원 시 중복 생성 없음
    sim = _make_sim(seed=2)
    loot_before = sorted(sid for sid in sim.chests if sid.startswith("loot_"))
    store = SaveStore(tmp_path / "saves")
    assert store.save_world(sim.meta, sim.export_snapshot()).ok
    loaded = store.load_world(sim.meta.slot_id)
    assert loaded is not None and loaded[1] is not None
    sim2 = SimulationEngine(loaded[0], loaded[1])
    loot_after = sorted(sid for sid in sim2.chests if sid.startswith("loot_"))
    assert loot_after == loot_before


def test_imp_f005_breaking_chest_drops_items_and_clears_orphan_and_campfire_anchor():
    sim = _make_sim()
    cpos = (int(sim.player.pos.x) + 1, int(sim.player.pos.y), int(sim.player.pos.z))
    sim.structures[cpos] = StructureInstance("ch_1", "chest", cpos[0], cpos[1], cpos[2])
    slots = make_empty_chest()
    slots[0] = ItemStack("crystal_shard", 10)
    sim.chests["ch_1"] = slots
    sim.active_chest_id = "ch_1"

    events = []
    sim._mine_block(0.1, cpos, 2.0, "tool_pickaxe", events)
    assert cpos not in sim.structures
    assert "ch_1" not in sim.chests
    assert sim.active_chest_id is None
    dropped_ids = {(d.item_id, d.quantity) for d in sim.drops}
    assert ("crystal_shard", 10) in dropped_ids
    assert ("chest", 1) in dropped_ids

    # 활성 모닥불 철거 시 부활 앵커가 사라진 좌표에 남지 않고 스폰으로 복구됨
    cf_pos = (int(sim.player.pos.x) + 2, int(sim.player.pos.y), int(sim.player.pos.z))
    sim.structures[cf_pos] = StructureInstance("cf_1", "campfire", cf_pos[0], cf_pos[1], cf_pos[2], activated=True)
    sim.player.respawn_anchor = Vec3(cf_pos[0] + 0.5, float(cf_pos[1]) + 0.2, cf_pos[2] + 0.5)
    sim._mine_block(0.1, cf_pos, 2.0, "none", events)
    assert math.hypot(sim.player.respawn_anchor.x - (cf_pos[0] + 0.5), sim.player.respawn_anchor.z - (cf_pos[2] + 0.5)) > 1.0


def test_imp_f006_i18n_covers_all_catalog_keys():
    table = load_i18n("ko")
    assert "item.alchemy_bench" in table
    for group in (ITEMS, STRUCTURES, ENEMIES, SKILLS, BIOMES):
        for entry in group.values():
            assert entry.name_key in table, f"Missing i18n key: {entry.name_key}"


def test_imp_f008_campfire_instant_heal_first_activation_only():
    sim = _make_sim()
    cf_pos = (int(sim.player.pos.x) + 1, int(sim.player.pos.y), int(sim.player.pos.z))
    sim.structures[cf_pos] = StructureInstance("cf_once", "campfire", cf_pos[0], cf_pos[1], cf_pos[2], activated=False)
    sim.player.hp = 10.0

    res1, _ = sim.interact_nearest()
    assert res1.ok and res1.data.get("healed") is True
    assert sim.player.hp == pytest.approx(30.0)

    res2, _ = sim.interact_nearest()
    assert res2.ok and res2.data.get("healed") is False
    assert sim.player.hp == pytest.approx(30.0)


def test_dbg_f001_ortho_ray_origin_no_double_aspect():
    # 16:9 우측 끝 mouse.x = 0.5 * (16/9), fov = 22.0 -> sx = 0.5 * (16/9) * 22.0
    fov = 22.0
    for aspect in (16.0 / 9.0, 4.0 / 3.0):
        mx = 0.5 * aspect
        my = -0.5
        ox, oy, oz = compute_ortho_ray_origin((10.0, 20.0, 30.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), mx, my, fov)
        assert ox == pytest.approx(10.0 + mx * fov)
        assert oy == pytest.approx(20.0 + my * fov)
        assert oz == pytest.approx(30.0)


def test_dbg_f002_raycast_hits_structures_crops_and_water_surface():
    world = WorldMap(seed=100)
    # 2블록 깊이 강물 생성: y=12 SAND, y=13 WATER, y=14 WATER, y=15..22 AIR
    world.set_block(3, 12, 0, BlockId.SAND, record_delta=True)
    world.set_block(3, 13, 0, BlockId.WATER, record_delta=True)
    world.set_block(3, 14, 0, BlockId.WATER, record_delta=True)
    for ay in range(15, 23):
        world.set_block(3, ay, 0, BlockId.AIR, record_delta=True)

    hit_no_water = raycast_voxel(Vec3(3.5, 20.0, 0.5), Vec3(0.0, -1.0, 0.0), 30.0, world, include_water=False)
    assert hit_no_water is not None and hit_no_water.block_pos == (3, 12, 0)

    hit_water = raycast_voxel(Vec3(3.5, 20.0, 0.5), Vec3(0.0, -1.0, 0.0), 30.0, world, include_water=True)
    assert hit_water is not None
    assert hit_water.block_pos == (3, 14, 0)
    assert hit_water.place_pos == (3, 15, 0)

    # 구조물/작물 셀(AIR 위치) 피킹 확인
    world.set_block(5, 20, 0, BlockId.AIR, record_delta=True)
    hit_struct = raycast_voxel(
        Vec3(5.5, 25.0, 0.5), Vec3(0.0, -1.0, 0.0), 30.0, world, extra_targets={(5, 20, 0)}
    )
    assert hit_struct is not None and hit_struct.block_pos == (5, 20, 0)


def test_dbg_f003_deterministic_seed_across_hashseeds():
    outputs = []
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    for hs in ("1", "2"):
        env["PYTHONHASHSEED"] = hs
        out = subprocess.check_output(
            [sys.executable, "-c", "from voxel_frontier.core.math_utils import deterministic_seed; print(deterministic_seed('frontier'))"],
            env=env,
            text=True,
        ).strip()
        outputs.append(int(out))
    assert outputs[0] == outputs[1]
    assert outputs[0] == deterministic_seed("frontier")


def test_dbg_f004_minimap_uses_texture_apply_and_cache():
    hud_src = (REPO_ROOT / "src" / "voxel_frontier" / "render" / "hud.py").read_text(encoding="utf-8")
    minimap_sec = hud_src.split("def _refresh_minimap", 1)[1]
    assert "self._minimap_tex.apply()" in minimap_sec
    assert "_minimap_cache_key" in minimap_sec
    assert "Texture(img)" not in minimap_sec


def test_dbg_f005_config_path_and_dependency_parity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(tmp_path / "custom_home"))
    assert resolve_runtime_root() == (tmp_path / "custom_home").resolve()

    pyproj = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    reqs = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
    reqs_dev = (REPO_ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    assert "numpy" not in pyproj.lower()
    assert "numpy" not in reqs.lower()
    assert "pytest" not in reqs.lower()
    assert "pytest" in reqs_dev.lower()


def test_dbg_f007_chunk_neighbor_dirty_water_sides_and_mining_needed_reset():
    world = WorldMap(seed=77)
    c0 = world.ensure_chunk(0, 0)
    build_chunk_mesh(world, 0, 0)
    assert c0.dirty is False
    world.ensure_chunk(1, 0)
    assert c0.dirty is True

    # 물 옆이 AIR 이면 측면 메시가 생성됨
    world.set_block(4, 20, 4, BlockId.WATER, record_delta=True)
    world.set_block(5, 20, 4, BlockId.AIR, record_delta=True)
    world.set_block(4, 21, 4, BlockId.AIR, record_delta=True)
    buf = build_chunk_mesh(world, 0, 0)
    assert any(n == (1.0, 0.0, 0.0) for n in buf.water.normals)

    # 마우스 해제 시 mining_needed 초기화
    sim = _make_sim()
    sim.player.mining_target = (1, 15, 0)
    sim.player.mining_progress = 0.2
    sim.player.mining_needed = 1.5
    sim.step(0.016, InputState(primary_held=False))
    assert sim.player.mining_target is None
    assert sim.player.mining_progress == 0.0
    assert sim.player.mining_needed == 0.0


def test_sec_f001_save_store_rejects_dir_and_file_symlinks(tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "meta.json").write_text(
        json.dumps({
            "schema_version": 3,
            "slot_id": "evil_link",
            "world_name": "ESCAPED",
            "seed": 1,
            "created_at": "2026-12-21T00:00:00+00:00",
            "updated_at": "2026-12-21T00:00:00+00:00",
        }),
        encoding="utf-8",
    )
    leaked_player = outside / "leaked.json"
    leaked_player.write_text(json.dumps({"pos": [0, 18, 0], "hp": 1}), encoding="utf-8")

    store = SaveStore(tmp_path / "saves")
    evil_dir = store.root / "evil_link"
    evil_dir.symlink_to(outside, target_is_directory=True)
    assert store.list_slots() == []
    assert store.load_world("evil_link") is None
    assert store.delete_world("evil_link") is False

    meta = store.create_world("ValidSlot", seed=123)
    pfile = store.root / meta.slot_id / "player.json"
    pfile.symlink_to(leaked_player)
    assert store.load_world(meta.slot_id) is None
    assert not store.save_world(meta, WorldSnapshot(player={})).ok


def test_sec_f002_corrupt_json_and_tampered_snapshot_sanitized(tmp_path: Path):
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("Corrupt", seed=55)
    (store.root / meta.slot_id / "player.json").write_text("{broken json", encoding="utf-8")
    assert store.load_world(meta.slot_id) is None

    # 변조 스냅샷 정규화 검증
    tampered = WorldSnapshot(
        player={
            "pos": [float("nan"), float("inf"), 0.0],
            "respawn_anchor": [0.0, 20.0, 0.0],
            "hp": 9999.0,
            "max_hp": 100.0,
            "gear_upgrades": {"weapon": 99, "tool": -5, "armor": 2},
            "defeated_bosses": ["forest_guardian", "fake_boss"],
            "inventory": {
                "hotbar": [{"item_id": "evil_item", "quantity": 5}, {"item_id": "berry", "quantity": 9999}],
                "backpack": [],
                "equipment": {"weapon": {"item_id": "unknown_sword", "quantity": 1}},
            },
        },
        deltas={"0,0": {"0,15,0": 9999, "bad_coord": 1}},
        structures=[
            StructureInstance("bad_s", "evil_struct", 0, 18, 0),
            StructureInstance("c1", "chest", 1, 18, 0),
        ],
        chests={"c1": [ItemStack("evil_item", 3), ItemStack("berry", 999)]},
        crops=[{"crop_id": "wheat", "x": 1, "y": 16, "z": 1, "growth": float("nan"), "stage": 9}],
        vehicles=[{"vehicle_id": "bad_v", "kind": "ufo", "pos": [0, 18, 0]}],
        claimed_landmarks=["0,0"],
    )
    sim = SimulationEngine(meta, tampered)
    assert math.isfinite(sim.player.pos.x) and math.isfinite(sim.player.pos.y)
    assert sim.player.hp == 100.0
    assert sim.player.gear_upgrades == {"weapon": 5, "tool": 0, "armor": 2}
    assert sim.player.defeated_bosses == ["forest_guardian"]
    assert sim.inventory.hotbar[0] is None
    assert sim.inventory.hotbar[1] is not None and sim.inventory.hotbar[1].quantity == ITEMS["berry"].max_stack
    assert sim.inventory.equipment["weapon"] is None
    assert (0, 18, 0) not in sim.structures
    assert all(s.struct_id != "bad_s" and s.structure_type != "evil_struct" for s in sim.structures.values())
    assert sim.chests["c1"][0] is None
    assert sim.chests["c1"][1] is not None and sim.chests["c1"][1].quantity == ITEMS["berry"].max_stack
    assert sim.crops[(1, 16, 1)].growth == 0.0 and sim.crops[(1, 16, 1)].stage == 0
    assert len(sim.vehicles) == 0


def test_sec_f003_load_i18n_rejects_traversal():
    for bad in ("../ko", "ko/../../x", "", "ko.json", "a" * 30):
        with pytest.raises(ValueError):
            load_i18n(bad)


def test_imp_f009_handle_unequip_noop_on_empty_slot(monkeypatch: pytest.MonkeyPatch):
    import importlib
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from voxel_frontier.data.catalog import tr

    # 헤드리스 환경(ursina/panda3d 미설치 포함)에서도 app.VoxelFrontierApp.handle_unequip을 직접 검증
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
    handle_unequip = app_mod.VoxelFrontierApp.handle_unequip

    sim = _make_sim()
    toasts: list[str] = []
    sfx: list[str] = []
    refreshed: list[bool] = []
    stub = SimpleNamespace(
        sim=sim,
        hud=SimpleNamespace(show_toast=toasts.append, show_inventory=lambda _s: refreshed.append(True)),
        audio=SimpleNamespace(play=sfx.append),
    )

    # 1) 빈 장비 슬롯 클릭 -> 무반응 (토스트/효과음 없음)
    sim.inventory.equipment["weapon"] = None
    handle_unequip(stub, "weapon")
    assert toasts == [] and sfx == [] and refreshed == []

    # 2) 장착 아이템 + 빈 칸 존재 -> 해제 및 ui_click
    sim.inventory.equipment["weapon"] = ItemStack("iron_sword", 1)
    handle_unequip(stub, "weapon")
    assert sim.inventory.equipment["weapon"] is None
    assert sfx == ["ui_click"] and toasts == [] and len(refreshed) == 1

    # 3) 장착 아이템 + 백팩/핫바 만석 -> toast.inv_full 표시
    sim.inventory.equipment["weapon"] = ItemStack("iron_sword", 1)
    for i in range(len(sim.inventory.hotbar)):
        sim.inventory.hotbar[i] = ItemStack("dirt", 1)
    for i in range(len(sim.inventory.backpack)):
        sim.inventory.backpack[i] = ItemStack("dirt", 1)
    handle_unequip(stub, "weapon")
    assert sim.inventory.equipment["weapon"] is not None
    assert toasts == [tr("toast.inv_full")]


def test_sec_f004_residual_tampered_fields_and_no_dunder_import():
    meta = WorldMeta(3, "sec4", "Sec4", 99, "2026-12-21T00:00:00+00:00", "2026-12-21T00:00:00+00:00")
    tampered = WorldSnapshot(
        player={
            "pos": [0.5, 18.0, 0.5],
            "active_hotbar": "not_int",
            "build_rotation": ["bad"],
            "inventory": {"hotbar": [], "backpack": [], "equipment": {}},
        },
        deltas={"0,0": "not_dict", "1,0": {"16,15,0": 9}},  # type: ignore[dict-item]
    )
    sim = SimulationEngine(meta, tampered)
    assert sim.player.active_hotbar == 0
    assert sim.player.build_rotation == 0
    assert "0,0" not in sim.world.deltas
    assert sim.world.deltas.get("1,0") == {"16,15,0": 9}

    wm_bad = WorldMap(seed=1, deltas="not_dict")  # type: ignore[arg-type]
    assert wm_bad.deltas == {}

    src_root = REPO_ROOT / "src" / "voxel_frontier"
    for py in src_root.rglob("*.py"):
        assert "__import__(" not in py.read_text(encoding="utf-8"), f"Found __import__ in {py}"
