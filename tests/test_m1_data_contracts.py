"""M1 헤드리스 데이터·계약·보안·익스플로잇 수정 단위 테스트."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import time

import pytest

from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.types import (
    ActionResult,
    BlockId,
    CURRENT_SCHEMA_VERSION,
    DayPhase,
    ItemStack,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import (
    BIOMES,
    BLOCKS,
    ENEMIES,
    ITEMS,
    MAX_UPGRADE_LEVEL,
    MILESTONES,
    MILESTONE_MAP,
    RECIPES,
    RECIPE_MAP,
    SKILLS,
    STRUCTURES,
    UPGRADE_COSTS,
    load_i18n,
    tr,
)
from voxel_frontier.game.crafting import CraftAvailability, can_craft, craft_availability, execute_craft
from voxel_frontier.game.day_night import DayNightClock, compute_raid_composition
from voxel_frontier.game.entities import CropState, PlayerState, VehicleEntity
from voxel_frontier.game.inventory import (
    InventoryState,
    make_empty_chest,
    transfer_to_chest,
)
from voxel_frontier.game.save_store import SaveStore, WorldSnapshot, _now_iso
from voxel_frontier.world.chunk import WorldMap


def test_event_kind_enum_compatibility() -> None:
    expected_existing = {
        "attack_swing", "block_broken", "block_placed", "boss_aoe",
        "boss_defeated", "boss_spawn", "crop_harvest", "dash",
        "door_toggle", "fishing_bite", "fishing_cast", "fishing_catch",
        "hit", "level_up", "pickup", "player_dead", "player_hurt",
        "raid_start", "skill_cast", "teleport", "toast",
        "trap_trigger", "turret_shot", "vehicle_toggle",
    }
    expected_new = {
        "consume", "gravestone_recovered", "starvation_warning", "dusk_warning",
        "craft_done", "upgrade_done", "milestone_completed", "trophy_placed",
        "structure_damaged", "vehicle_reclaimed",
    }
    actual_values = {k.value for k in EventKind}
    assert actual_values == expected_existing | expected_new

    ev = make_event(EventKind.TROPHY_PLACED, pedestal_id="forest_pedestal", placed_count=1)
    assert isinstance(ev.kind, str)
    assert isinstance(ev.kind, EventKind)
    assert ev.kind == "trophy_placed"
    assert json.loads(json.dumps({"kind": ev.kind}))["kind"] == "trophy_placed"


def test_catalog_ssot_constants_and_stations() -> None:
    assert CURRENT_SCHEMA_VERSION == 4
    assert MAX_UPGRADE_LEVEL == 5
    assert list(sorted(UPGRADE_COSTS.keys())) == [0, 1, 2, 3, 4]
    assert UPGRADE_COSTS[0] == (("copper_ingot", 2),)

    station_map = {sid: sdef.craft_category for sid, sdef in STRUCTURES.items() if sdef.is_station}
    assert station_map == {
        "workbench": "gear",
        "furnace": "smelt",
        "cooking_pot": "cook",
        "alchemy_bench": "alchemy",
        "smithy_anvil": "smithy",
        "loom_tannery": "loom",
        "rune_altar": "rune",
    }
    for rec in RECIPES:
        assert rec.output_item in ITEMS
        for ing_id, ing_qty in rec.ingredients:
            assert ing_id in ITEMS
            assert ing_qty > 0
        if rec.station is not None:
            assert STRUCTURES[rec.station].is_station is True


def test_block_and_recipe_conservation_no_bridge_plank_dupe() -> None:
    assert BLOCKS[BlockId.BRIDGE_PLANK].drop_item == "bridge_plank"
    assert BLOCKS[BlockId.BRIDGE_PLANK].drop_qty == 1

    # 배치 가능한 모든 블록이 더 가치 있는 기본 자원으로 역증식되지 않는지 검증
    for item_id, idef in ITEMS.items():
        if idef.place_block_id is None:
            continue
        bdef = BLOCKS[idef.place_block_id]
        if bdef.drop_item is None:
            continue
        if bdef.drop_item == item_id:
            assert bdef.drop_qty <= 1
        else:
            # 예: crystal_block -> crystal_shard x2, 관련 레시피가 더 많은 입력을 요구해야 함
            for rec in RECIPES:
                if rec.output_item == item_id and len(rec.ingredients) == 1:
                    ing_id, ing_qty = rec.ingredients[0]
                    if ing_id == bdef.drop_item:
                        assert bdef.drop_qty * rec.output_qty <= ing_qty

    # 페데스탈 레시피는 증표 1개를 소비하고 페데스탈 1개를 반환해 복제 불가
    for boss_key in ("forest", "mountain", "crystal"):
        ped_id = f"{boss_key}_pedestal"
        trophy_id = f"{boss_key}_trophy"
        assert ITEMS[trophy_id].kind == "trophy"
        assert ped_id in STRUCTURES
        assert ITEMS[ped_id].place_structure == ped_id
        rec = RECIPE_MAP[f"craft_{ped_id}"]
        assert rec.output_item == ped_id
        assert rec.output_qty == 1
        assert dict(rec.ingredients)[trophy_id] == 1


def test_copper_gear_progression_and_food_balance() -> None:
    assert ITEMS["stone_pickaxe"].tool_power < ITEMS["copper_pickaxe"].tool_power < ITEMS["iron_pickaxe"].tool_power
    assert ITEMS["leather_armor"].defense < ITEMS["copper_armor"].defense < ITEMS["iron_armor"].defense
    assert RECIPE_MAP["craft_copper_pickaxe"].station == "workbench"
    assert RECIPE_MAP["craft_copper_armor"].station == "workbench"

    # 요리/연금 카테고리와 시설 일관성
    assert RECIPE_MAP["cook_meat"].category == "cook"
    assert RECIPE_MAP["cook_meat"].station == "cooking_pot"
    assert RECIPE_MAP["cook_fish"].category == "cook"
    assert RECIPE_MAP["cook_fish"].station == "cooking_pot"
    assert RECIPE_MAP["cook_bread"].category == "cook"
    assert RECIPE_MAP["cook_berry_jam"].category == "cook"
    assert RECIPE_MAP["cook_hearty_stew"].category == "cook"
    assert RECIPE_MAP["smelt_copper"].category == "smelt"
    assert RECIPE_MAP["smelt_iron"].category == "smelt"
    assert RECIPE_MAP["brew_hp_potion"].category == "alchemy"
    assert RECIPE_MAP["brew_stamina_potion"].category == "alchemy"
    assert RECIPE_MAP["brew_power_elixir"].category == "alchemy"

    # 비상 식량이 요리 솥/화덕 상위 요리를 압도하지 않아야 함
    ration = ITEMS["ration"]
    assert ration.buff_attack_mult == 1.0
    assert ration.buff_duration == 0.0
    assert ITEMS["cooked_meat"].hunger_restore > ration.hunger_restore
    assert ITEMS["cooked_meat"].hp_restore > ration.hp_restore
    assert ITEMS["cooked_meat"].buff_attack_mult > 1.0
    assert ITEMS["bread"].hunger_restore > ration.hunger_restore
    assert ITEMS["berry_jam"].buff_speed_mult > 1.0
    assert ITEMS["hearty_stew"].hunger_restore > ITEMS["cooked_meat"].hunger_restore


def test_i18n_complete_coverage() -> None:
    table = load_i18n("ko")
    assert table["cat.smelt"] == "제련"
    assert table["cat.cook"] == "요리"
    assert table["cat.alchemy"] == "연금"
    assert table["world.default_name"] == "새 모험 월드"
    assert "장착" in table["label.hotbar_move_hint"]
    assert "모두 토벌" in table["toast.all_bosses_cleared"]
    assert "완벽한 방어" in table["toast.flawless_raid"]
    assert "toast.milestone_completed" in table
    assert "toast.trophy_placed" in table
    assert "toast.trophy_champion" in table

    for item_id, idef in ITEMS.items():
        assert idef.name_key in table, item_id
        assert idef.desc_key == f"desc.{item_id}"
        assert idef.desc_key in table and table[idef.desc_key].strip(), item_id

    for sdef in STRUCTURES.values():
        assert sdef.name_key in table
    for edef in ENEMIES.values():
        assert edef.name_key in table
    for skdef in SKILLS.values():
        assert skdef.name_key in table
    for bdef in BIOMES.values():
        assert bdef.name_key in table

    assert len(MILESTONES) == 8
    assert len(MILESTONE_MAP) == 8
    for mdef in MILESTONES:
        assert mdef.title_key in table and table[mdef.title_key].strip()
        assert mdef.hint_key in table and table[mdef.hint_key].strip()
        if mdef.bonus_item is not None:
            assert mdef.bonus_item in ITEMS
            assert mdef.bonus_qty > 0


def test_get_terrain_surface_y_skips_trees_seed_4242() -> None:
    wmap = WorldMap(seed=4242)
    sy = wmap.get_surface_y(-40, -40)
    ty = wmap.get_terrain_surface_y(-40, -40)
    assert wmap.get_block(-40, sy - 1, -40) == BlockId.WOOD_LOG
    assert wmap.get_block(-40, ty - 1, -40) not in (BlockId.LEAVES, BlockId.WOOD_LOG)
    assert ty < sy

    # 나뭇잎을 올려도 get_terrain_surface_y는 지형 높이를 유지한다.
    ty2 = wmap.get_terrain_surface_y(2, 2)
    wmap.set_block(2, ty2, 2, BlockId.WOOD_LOG)
    wmap.set_block(2, ty2 + 1, 2, BlockId.LEAVES)
    base_ty = wmap.get_terrain_surface_y(2, 2)
    assert base_ty == ty2
    assert wmap.get_block(2, base_ty - 1, 2) not in (BlockId.LEAVES, BlockId.WOOD_LOG)


def test_day_night_clock_serde_rollover_and_late_raids() -> None:
    assert compute_raid_composition(1) == ["slime", "goblin"]
    assert len(compute_raid_composition(3)) == 5
    assert "crystal_wisp" not in compute_raid_composition(3)
    wave4 = compute_raid_composition(4)
    assert "crystal_wisp" in wave4
    assert "rock_golem" in wave4
    assert compute_raid_composition(6).count("crystal_wisp") == 2
    for d in range(1, 10):
        for eid in compute_raid_composition(d):
            assert eid in ENEMIES and not ENEMIES[eid].is_boss

    clock = DayNightClock(
        day_number=4,
        time_of_day=0.72,
        raid_spawned_today=True,
        raid_active=True,
        raid_damage_taken=12.5,
        dusk_warned_today=True,
    )
    restored = DayNightClock.from_dict(clock.to_dict())
    assert restored == clock
    assert restored.phase == DayPhase.NIGHT

    # 비정상/레거시 입력 방어 검증
    assert DayNightClock.from_dict("bad") == DayNightClock()
    legacy = DayNightClock.from_dict({
        "day_count": 3,
        "time_of_day": float("nan"),
        "raid_spawned_today": "false",
        "raid_active": 1,
        "raid_damage_taken": -5.0,
        "dusk_warned_today": "false",
    })
    assert legacy.day_number == 3
    assert legacy.time_of_day == 0.15
    assert legacy.raid_spawned_today is False
    assert legacy.raid_active is True
    assert legacy.raid_damage_taken == 0.0
    assert legacy.dusk_warned_today is False
    assert DayNightClock.from_dict({"day_number": True}).day_number == 1
    assert DayNightClock.from_dict({"day_number": float("inf")}).day_number == 1

    # 다중 일차 롤오버 및 비유한 dt 무시
    roll = DayNightClock(day_number=1, time_of_day=0.5, raid_spawned_today=True, dusk_warned_today=True)
    assert roll.advance(float("nan")) == (False, False)
    assert roll.advance(-10.0) == (False, False)
    res = roll.advance(360.0 * 2.1)
    assert len(res) == 2
    assert roll.day_number == 3
    assert 0.0 <= roll.time_of_day < 1.0
    assert roll.raid_spawned_today is False
    assert roll.dusk_warned_today is False


def test_player_buff_timers_and_entity_serde_hardening() -> None:
    p = PlayerState(pos=Vec3(0.0, 16.0, 0.0))
    assert p.buff_timer == 0.0
    assert p.completed_milestones == []
    assert p.discovered_landmarks == []
    assert (p.wood_gathered, p.metal_smelted, p.crops_harvested, p.fish_caught, p.raids_survived) == (0, 0, 0, 0, 0)

    # 공격 전용 버프
    p.buff_attack_mult = 1.35
    p.buff_timer = 35.0
    assert p.buff_attack_timer == 35.0
    assert p.buff_speed_timer == 0.0
    assert p.buff_timer == 35.0

    # 감소 틱은 양쪽 독립 차감
    p.buff_speed_timer = 10.0
    p.buff_timer = 30.0
    assert math.isclose(p.buff_attack_timer, 30.0)
    assert math.isclose(p.buff_speed_timer, 5.0)

    # NaN / Inf / 0 대입 방어
    p.buff_timer = float("nan")
    assert p.buff_attack_timer == 0.0 and p.buff_speed_timer == 0.0
    p.buff_timer = 5.0
    p.buff_timer = float("inf")
    assert p.buff_attack_timer == 0.0 and p.buff_speed_timer == 0.0

    # CropState & VehicleEntity 안전 복원
    crop = CropState.from_dict({"x": 1, "y": 2, "z": 3, "growth": float("nan"), "stage": 9})
    assert crop.growth == 0.0 and crop.stage == 0
    crop_bad = CropState.from_dict({"x": 1, "y": 2, "z": 3, "growth": "oops", "stage": "bad"})
    assert crop_bad.growth == 0.0 and crop_bad.stage == 0
    veh = VehicleEntity.from_dict({"vehicle_id": "v1", "kind": "rowboat", "pos": [1, 2, 3], "yaw": 90.0})
    assert veh.vel_x == 0.0 and veh.vel_z == 0.0


def test_inventory_hotbar_direct_equip_trophy_and_chest_partial() -> None:
    inv = InventoryState()
    # 백팩을 가득 채워도 핫바에서 직접 장착/교체 가능해야 함
    inv.hotbar[0] = ItemStack("copper_armor", 1)
    inv.equipment["armor"] = ItemStack("leather_armor", 1)
    for i in range(len(inv.backpack)):
        inv.backpack[i] = ItemStack("dirt", 1)
    assert inv.swap_or_equip("hotbar", 0) is True
    assert inv.equipment["armor"] is not None and inv.equipment["armor"].item_id == "copper_armor"
    assert inv.hotbar[0] is not None and inv.hotbar[0].item_id == "leather_armor"

    # 트로피는 사망 드랍에서 제외되며 ratio는 [0, 1] 범위로 클램프
    drop_inv = InventoryState()
    drop_inv.add_item("forest_trophy", 3)
    drop_inv.add_item("planks", 10)
    assert drop_inv.extract_death_drop(ratio=float("nan")) == []
    dropped = drop_inv.extract_death_drop(ratio=2.0)
    assert {s.item_id: s.quantity for s in dropped} == {"planks": 10}
    assert drop_inv.count_item("forest_trophy") == 3

    # 보관함 부분 병합 시 True 반환 및 미등록 아이템 안전 처리
    chest = make_empty_chest()
    for i in range(len(chest)):
        chest[i] = ItemStack("dirt", 99)
    chest[0] = ItemStack("planks", 95)
    c_inv = InventoryState()
    c_inv.hotbar[0] = ItemStack("planks", 10)
    assert transfer_to_chest(c_inv, "hotbar", 0, chest) is True
    assert chest[0].quantity == 99
    assert c_inv.hotbar[0] is not None and c_inv.hotbar[0].quantity == 6

    c_inv.hotbar[1] = ItemStack("nonexistent_item", 1)
    assert transfer_to_chest(c_inv, "hotbar", 1, chest) is False


def test_craft_availability_and_backward_compat() -> None:
    inv = InventoryState()
    inv.add_item("copper_ore", 1)
    rec = RECIPE_MAP["smelt_copper"]

    avail = craft_availability(inv, rec, near_stations=set(), count=2)
    assert isinstance(avail, CraftAvailability)
    assert avail.ok is False
    assert avail.missing_station == "furnace"
    assert avail.missing_items == {"copper_ore": (1, 2), "coal": (0, 2)}

    # can_craft는 기존 ActionResult 계약을 유지
    res_no_station = can_craft(rec, inv, near_workbench=True, near_furnace=False, count=2)
    assert isinstance(res_no_station, ActionResult)
    assert res_no_station.ok is False
    assert res_no_station.reason == "toast.need_furnace"

    inv.add_item("copper_ore", 1)
    inv.add_item("coal", 2)
    ok_res = execute_craft("smelt_copper", inv, count=2, near_stations={"furnace"})
    assert ok_res.ok is True
    assert inv.count_item("copper_ingot") == 2


def test_save_store_v3_fields_and_legacy_tolerance(tmp_path: Path) -> None:
    store = SaveStore(tmp_path)
    default_meta = store.create_world("   ", seed=101)
    assert default_meta.world_name == tr("world.default_name")
    assert default_meta.schema_version == CURRENT_SCHEMA_VERSION

    dn = DayNightClock(day_number=3, time_of_day=0.75, raid_spawned_today=True, raid_active=True, dusk_warned_today=True)
    snap = WorldSnapshot(
        player={"hp": 90.0},
        deltas={"0,0": {"0,15,0": 2}},
        structures=[StructureInstance("s1", "campfire", 0, 16, 0)],
        day_night_state=dn.to_dict(),
        drops=[{"drop_id": "d1", "item_id": "berry", "quantity": 2, "pos": [0.5, 16.0, 0.5]}],
        active_boss={"enemy_id": "forest_guardian", "hp": 300.0},
        riding_vehicle_id="v1",
    )
    assert store.save_world(default_meta, snap).ok is True
    loaded = store.load_world(default_meta.slot_id)
    assert loaded is not None
    _, lsnap = loaded
    assert lsnap is not None
    assert lsnap.day_night_state == dn.to_dict()
    assert lsnap.drops == snap.drops
    assert lsnap.active_boss == snap.active_boss
    assert lsnap.riding_vehicle_id == "v1"

    # 구버전 v1/v2 delta JSON(신규 키 누락) 로드 호환
    legacy_meta = store.create_world("legacy", seed=202)
    legacy_dir = tmp_path / legacy_meta.slot_id
    (legacy_dir / "meta.json").write_text(
        json.dumps(WorldMeta(1, legacy_meta.slot_id, "legacy", 202, "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00").to_dict()),
        encoding="utf-8",
    )
    (legacy_dir / "player.json").write_text(json.dumps({"hp": 80.0}), encoding="utf-8")
    (legacy_dir / "world_delta.json").write_text(json.dumps({"schema_version": 1, "deltas": {}}), encoding="utf-8")
    leg_loaded = store.load_world(legacy_meta.slot_id)
    assert leg_loaded is not None and leg_loaded[1] is not None
    assert leg_loaded[1].day_night_state is None
    assert leg_loaded[1].drops == []
    assert leg_loaded[1].active_boss is None
    assert leg_loaded[1].riding_vehicle_id is None

    # 변조된 타입 필드 방어 정제
    (legacy_dir / "world_delta.json").write_text(
        json.dumps({
            "schema_version": 3,
            "day_night_state": "corrupt",
            "drops": ["bad", {"ok": 1}],
            "active_boss": [1, 2, 3],
            "riding_vehicle_id": 999,
        }),
        encoding="utf-8",
    )
    tampered = store.load_world(legacy_meta.slot_id)
    assert tampered is not None and tampered[1] is not None
    assert tampered[1].day_night_state is None
    assert tampered[1].drops == [{"ok": 1}]
    assert tampered[1].active_boss is None
    assert tampered[1].riding_vehicle_id is None


def test_day_night_o1_rollover_bounds_and_fallbacks() -> None:
    # 초대형 dt에서도 O(1)로 즉시 종료되며 유한한 [0, 1) 범위를 유지한다.
    huge = DayNightClock(day_number=1, time_of_day=0.5, raid_spawned_today=True, dusk_warned_today=True)
    t0 = time.monotonic()
    huge.advance(1e20)
    assert time.monotonic() - t0 < 0.5
    assert 0.0 <= huge.time_of_day < 1.0
    assert huge.day_number > 1
    assert huge.raid_spawned_today is False
    assert huge.dusk_warned_today is False

    extreme = DayNightClock(day_number=1, time_of_day=0.1)
    extreme.advance(1e308)
    assert 0.0 <= extreme.time_of_day < 1.0
    assert extreme.day_number == 1_000_000

    # 일반 다중 일차 진행 정확성
    normal = DayNightClock(day_number=1, time_of_day=0.25)
    normal.advance(360.0)
    assert normal.day_number == 2
    assert math.isclose(normal.time_of_day, 0.25, abs_tol=1e-6)
    normal.advance(1000.0)
    assert normal.day_number == 5
    assert 0.0 <= normal.time_of_day < 1.0

    # to_dict 반올림으로 1.0 롤백이 발생하지 않아야 한다.
    c_end = DayNightClock(day_number=2, time_of_day=0.999999)
    serialized = c_end.to_dict()
    assert 0.0 <= serialized["time_of_day"] < 1.0
    reloaded = DayNightClock.from_dict(serialized)
    assert reloaded.day_number == 2
    assert reloaded.time_of_day == 0.999999
    assert reloaded.phase == DayPhase.DAWN

    # 미세 음수 float의 % 1.0 == 1.0 현상 차단
    c_neg = DayNightClock.from_dict({"day_number": 2, "time_of_day": -1e-17})
    assert c_neg.time_of_day == 0.0

    # day_number 누락/None/비정상 시 day_count 폴백 및 상한 캡
    assert DayNightClock.from_dict({"day_number": None, "day_count": 4}).day_number == 4
    assert DayNightClock.from_dict({"day_number": "oops", "day_count": 4}).day_number == 4
    assert DayNightClock.from_dict({"day_number": 1e308}).day_number == 1_000_000
    assert DayNightClock.from_dict({"day_number": True, "day_count": 5}).day_number == 5
    assert DayNightClock.from_dict({"day_number": True}).day_number == 1


def test_core_types_safe_int_and_world_meta_bounds() -> None:
    assert ItemStack.from_dict({"item_id": "dirt", "quantity": True}) is None
    assert ItemStack.from_dict({"item_id": "dirt", "quantity": float("inf")}) is None
    assert ItemStack.from_dict({"item_id": "dirt", "quantity": float("-inf")}) is None
    assert ItemStack.from_dict({"item_id": "dirt", "quantity": float("nan")}) is None
    assert ItemStack.from_dict({"item_id": "dirt", "quantity": 0}) is None
    assert ItemStack.from_dict({"item_id": "dirt", "quantity": -3}) is None
    assert ItemStack.from_dict({"item_id": "", "quantity": 3}) is None

    for bad in (True, float("inf"), float("-inf"), float("nan"), "oops"):
        with pytest.raises(ValueError):
            StructureInstance.from_dict({"struct_id": "s1", "structure_type": "chest", "x": bad, "y": 10, "z": 0})
        with pytest.raises(ValueError):
            StructureInstance.from_dict({"struct_id": "s1", "structure_type": "chest", "x": 0, "y": 10, "z": 0, "hp": bad})
        with pytest.raises(ValueError):
            WorldMeta.from_dict({
                "schema_version": 3, "slot_id": "s", "world_name": "w", "seed": bad,
                "created_at": "t", "updated_at": "t",
            })
        with pytest.raises(ValueError):
            WorldMeta.from_dict({
                "schema_version": bad, "slot_id": "s", "world_name": "w", "seed": 1,
                "created_at": "t", "updated_at": "t",
            })
        with pytest.raises(ValueError):
            WorldMeta.from_dict({
                "schema_version": 3, "slot_id": "s", "world_name": "w", "seed": 1,
                "created_at": "t", "updated_at": "t", "day_number": bad,
            })

    wm = WorldMeta.from_dict({
        "schema_version": 3, "slot_id": "s", "world_name": "w", "seed": 1,
        "created_at": "t", "updated_at": "t", "time_of_day": -1e-18,
    })
    assert wm.time_of_day == 0.0
    assert wm.to_dict()["time_of_day"] == 0.0
    wm_end = WorldMeta(3, "s", "w", 1, "t", "t", day_number=2, time_of_day=0.999999)
    assert wm_end.to_dict()["time_of_day"] < 1.0


def test_save_store_newline_nan_infinity_and_strip(tmp_path: Path) -> None:
    store = SaveStore(tmp_path / "saves")

    # 개행 포함 slot_id 전면 거부
    nl_meta = WorldMeta(CURRENT_SCHEMA_VERSION, "valid_slot\n", "NL", 1, "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00")
    assert store.save_world(nl_meta, WorldSnapshot(player={"hp": 100.0})).ok is False
    assert store.load_world("valid_slot\n") is None
    assert store.delete_world("valid_slot\n") is False
    assert list(store.root.iterdir()) == []

    # allow_nan=False로 NaN 저장 거부
    good = store.create_world("Good", seed=77)
    bad_save = store.save_world(good, WorldSnapshot(player={"hp": float("nan")}))
    assert bad_save.ok is False

    # Infinity 포함 chests / structures 손상 엔트리만 건너뛰고 정상 로드
    gdir = store.root / good.slot_id
    (gdir / "player.json").write_text('{"hp": 100}', encoding="utf-8")
    (gdir / "world_delta.json").write_text(
        '{"schema_version":3,'
        '"structures":[{"struct_id":"bad","structure_type":"chest","x":Infinity,"y":10,"z":0},'
        '{"struct_id":"ok","structure_type":"chest","x":1,"y":10,"z":2}],'
        '"chests":{"c1":[{"item_id":"dirt","quantity":Infinity},{"item_id":"planks","quantity":5}]},'
        '"riding_vehicle_id":"   "}',
        encoding="utf-8",
    )
    loaded = store.load_world(good.slot_id)
    assert loaded is not None and loaded[1] is not None
    lsnap = loaded[1]
    assert [s.struct_id for s in lsnap.structures] == ["ok"]
    assert lsnap.chests["c1"][0] is None
    assert lsnap.chests["c1"][1] == ItemStack("planks", 5)
    assert lsnap.riding_vehicle_id is None

    # 공백 포함 riding_vehicle_id 정리
    (gdir / "world_delta.json").write_text('{"schema_version":3,"riding_vehicle_id":"  v1  "}', encoding="utf-8")
    loaded2 = store.load_world(good.slot_id)
    assert loaded2 is not None and loaded2[1] is not None
    assert loaded2[1].riding_vehicle_id == "v1"

    # meta.json day_number Infinity 슬롯 건너뛰기
    inf_dir = store.root / "inf_slot"
    inf_dir.mkdir()
    (inf_dir / "meta.json").write_text(
        '{"schema_version":3,"slot_id":"inf_slot","world_name":"inf","seed":1,"created_at":"t","updated_at":"t","day_number":Infinity}',
        encoding="utf-8",
    )
    assert [m.slot_id for m in store.list_slots()] == [good.slot_id]


def test_crafting_strict_count_and_near_stations_str_guard() -> None:
    inv = InventoryState()
    inv.add_item("wood_log", 10)
    rec = RECIPE_MAP["craft_planks"]
    for bad_count in (float("nan"), float("inf"), float("-inf"), 1.5, True, False, 0, -3, "1"):
        avail = craft_availability(inv, rec, count=bad_count)  # type: ignore[arg-type]
        assert avail.ok is False
        assert can_craft(rec, inv, count=bad_count).ok is False  # type: ignore[arg-type]
        assert execute_craft("craft_planks", inv, count=bad_count).ok is False  # type: ignore[arg-type]
    assert inv.count_item("wood_log") == 10
    assert inv.count_item("planks") == 0

    smelt_rec = RECIPE_MAP["smelt_copper"]
    inv.add_item("copper_ore", 1)
    inv.add_item("coal", 1)
    assert craft_availability(inv, smelt_rec, near_stations="furnace").missing_station == "furnace"  # type: ignore[arg-type]
    assert craft_availability(inv, smelt_rec, near_stations=b"furnace").missing_station == "furnace"  # type: ignore[arg-type]
    assert can_craft(smelt_rec, inv, near_stations="furnace").ok is False  # type: ignore[arg-type]
    assert execute_craft("smelt_copper", inv, near_stations="furnace").ok is False  # type: ignore[arg-type]


def test_chunk_bedrock_guard_and_top_layer_surface() -> None:
    wm = WorldMap(seed=42, deltas={"0,0": {"0,0,0": int(BlockId.AIR), "0,15,0": float("inf"), "1,15,0": True}})  # type: ignore[dict-item]
    assert wm.get_block(0, 0, 0) == BlockId.SLATE_STONE

    wm.set_block(5, 47, 5, BlockId.STONE)
    assert wm.get_surface_y(5, 5) == 48
    assert wm.get_terrain_surface_y(5, 5) == 48


def test_entities_crop_stage_bool_and_overflow_guards() -> None:
    assert CropState.from_dict({"x": 0, "y": 0, "z": 0, "growth": 100.0}).stage == 3
    assert CropState.from_dict({"x": 0, "y": 0, "z": 0, "growth": 100.0, "stage": "bad"}).stage == 3
    bool_crop = CropState.from_dict({"x": 1, "y": 2, "z": 3, "growth": True, "stage": True})
    assert bool_crop.growth == 0.0 and bool_crop.stage == 0
    clamped = CropState.from_dict({"x": 1, "y": 2, "z": 3, "growth": float("nan"), "stage": 9})
    assert clamped.growth == 0.0 and clamped.stage == 0

    p = PlayerState(pos=Vec3(0.0, 16.0, 0.0))
    p.buff_attack_timer = 12.0
    p.buff_timer = 10**400  # type: ignore[assignment]
    assert p.buff_attack_timer == 0.0 and p.buff_speed_timer == 0.0

    for bad_yaw in (True, False, "bad", None, 10**400, float("nan"), float("inf")):
        v = VehicleEntity.from_dict({"vehicle_id": "v1", "kind": "rowboat", "pos": [1, 2, 3], "yaw": bad_yaw})
        assert v.yaw == 0.0


def test_event_kind_str_python312() -> None:
    assert str(EventKind.TOAST) == "toast"
    assert f"{EventKind.TOAST}" == "toast"
    assert isinstance(EventKind.TOAST, str)
    assert EventKind.TOAST == "toast"
    assert hash(EventKind.TOAST) == hash("toast")
    assert json.loads(json.dumps({"k": EventKind.TOAST})) == {"k": "toast"}


def test_inventory_hardening_containers_zero_qty_ratio_and_equipment() -> None:
    inv = InventoryState()
    inv.backpack[0] = ItemStack("wood_sword", 1)
    inv.backpack[1] = ItemStack("dirt", 5)
    assert inv.swap_or_equip("INVALID", 0) is False
    assert inv.swap_or_equip("equipment", 0) is False
    assert inv.swap_or_equip("hotbar", 0, target_container="INVALID", target_index=0) is False
    assert inv.consume_slot("INVALID", 1, 1) is False
    assert inv.backpack[1] is not None and inv.backpack[1].quantity == 5

    chest = make_empty_chest()
    assert transfer_to_chest(inv, "INVALID", 1, chest) is False
    inv.hotbar[0] = ItemStack("dirt", 0)
    assert transfer_to_chest(inv, "hotbar", 0, chest) is False
    inv.hotbar[1] = ItemStack("dirt", -5)
    assert transfer_to_chest(inv, "hotbar", 1, chest) is False

    inv.hotbar[2] = ItemStack("planks", 10)
    assert inv.extract_death_drop(ratio="0.5") == []  # type: ignore[arg-type]
    assert inv.extract_death_drop(ratio=True) == []  # type: ignore[arg-type]
    assert inv.extract_death_drop(ratio=False) == []  # type: ignore[arg-type]
    assert inv.count_item("planks") == 10

    restored = InventoryState.from_dict({
        "hotbar": [],
        "backpack": [],
        "equipment": {
            "weapon": {"item_id": "wood_pickaxe", "quantity": 1},
            "tool": {"item_id": "wood_sword", "quantity": 1},
            "armor": {"item_id": "dirt", "quantity": 5},
        },
    })
    assert restored.equipment["weapon"] is None
    assert restored.equipment["tool"] is None
    assert restored.equipment["armor"] is None

    valid_eq = InventoryState.from_dict({
        "equipment": {
            "weapon": {"item_id": "wood_bow", "quantity": 1},
            "tool": {"item_id": "copper_pickaxe", "quantity": 1},
            "armor": {"item_id": "copper_armor", "quantity": 1},
        },
    })
    assert valid_eq.equipment["weapon"] is not None and valid_eq.equipment["weapon"].item_id == "wood_bow"
    assert valid_eq.equipment["tool"] is not None and valid_eq.equipment["tool"].item_id == "copper_pickaxe"
    assert valid_eq.equipment["armor"] is not None and valid_eq.equipment["armor"].item_id == "copper_armor"


def test_ration_recipe_roi_and_polished_ko_descriptions() -> None:
    ration_rec = RECIPE_MAP["craft_ration"]
    assert ration_rec.ingredients == (("cooked_berry", 1), ("slime_gel", 1))
    assert ITEMS["ration"].hunger_restore > ITEMS["cooked_berry"].hunger_restore
    assert ITEMS["ration"].hp_restore > ITEMS["cooked_berry"].hp_restore
    assert ITEMS["bread"].hunger_restore > ITEMS["ration"].hunger_restore
    assert ITEMS["cooked_meat"].hunger_restore > ITEMS["ration"].hunger_restore
    assert ITEMS["hearty_stew"].hunger_restore > ITEMS["cooked_meat"].hunger_restore

    table = load_i18n("ko")
    assert table["desc.wood_stick"] == "도구 자루와 횃불, 활·포탑 제작에 쓰이는 나뭇가지."
    assert table["desc.copper_ingot"] == "초중반 무기·도구·방어구·강화에 쓰이는 구리 주괴."
    assert table["desc.chest"] == "물품을 18칸 보관할 수 있는 보관함."


def test_save_store_atomicity_struct_cooldown_and_slot_mismatch(tmp_path: Path) -> None:
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("Atomic", seed=123)
    slot_dir = store.root / meta.slot_id
    init_snap = WorldSnapshot(
        player={"hp": 50.0, "bag": "gold"},
        chests={"c1": [ItemStack("dirt", 10)]},
        drops=[{"item_id": "berry", "qty": 1}],
    )
    assert store.save_world(meta, init_snap).ok is True

    meta_before = (slot_dir / "meta.json").read_text(encoding="utf-8")
    player_before = (slot_dir / "player.json").read_text(encoding="utf-8")
    delta_before = (slot_dir / "world_delta.json").read_text(encoding="utf-8")

    # player에 NaN 포함 시 meta.json 및 메모리 meta가 변하지 않아야 한다.
    copy_meta = WorldMeta(**meta.to_dict())
    copy_meta.day_number = 99
    copy_meta.schema_version = 1
    orig_updated = copy_meta.updated_at
    bad_player = store.save_world(copy_meta, WorldSnapshot(player={"hp": float("nan")}))
    assert bad_player.ok is False
    assert (slot_dir / "meta.json").read_text(encoding="utf-8") == meta_before
    assert (slot_dir / "player.json").read_text(encoding="utf-8") == player_before
    assert (slot_dir / "world_delta.json").read_text(encoding="utf-8") == delta_before
    assert copy_meta.updated_at == orig_updated
    assert copy_meta.schema_version == 1

    # drops에 NaN 포함 시 세 파일 모두 변경되지 않아야 한다.
    bad_drops = store.save_world(
        meta,
        WorldSnapshot(
            player={"hp": 10.0, "bag": "empty"},
            chests={"c1": [ItemStack("dirt", 10), ItemStack("wood_log", 5)]},
            drops=[{"qty": float("nan")}],
        ),
    )
    assert bad_drops.ok is False
    assert (slot_dir / "meta.json").read_text(encoding="utf-8") == meta_before
    assert (slot_dir / "player.json").read_text(encoding="utf-8") == player_before
    assert (slot_dir / "world_delta.json").read_text(encoding="utf-8") == delta_before

    # StructureInstance.cooldown=inf는 _finite_float로 0.0으로 정규화되어 저장 성공해야 한다.
    inf_struct = StructureInstance("s_inf", "arrow_turret", 1, 16, 1, cooldown=float("inf"))
    assert inf_struct.to_dict()["cooldown"] == 0.0
    ok_res = store.save_world(meta, WorldSnapshot(player={"hp": 80.0}, structures=[inf_struct]))
    assert ok_res.ok is True
    loaded_ok = store.load_world(meta.slot_id)
    assert loaded_ok is not None and loaded_ok[1] is not None
    assert loaded_ok[1].structures[0].cooldown == 0.0

    # meta.slot_id 변조 슬롯은 load_world / list_slots 모두에서 거부되어야 한다.
    tampered_dir = store.root / "slot_one"
    tampered_dir.mkdir()
    (tampered_dir / "meta.json").write_text(
        json.dumps(
            WorldMeta(
                CURRENT_SCHEMA_VERSION,
                "slot_two",
                "Tampered",
                9,
                "2026-01-01T00:00:00+00:00",
                "2026-01-01T00:00:00+00:00",
            ).to_dict()
        ),
        encoding="utf-8",
    )
    assert store.load_world("slot_one") is None
    assert [m.slot_id for m in store.list_slots()] == [meta.slot_id]


def test_world_meta_and_item_stack_overflow_bool_and_whitespace() -> None:
    wm_huge = WorldMeta(
        CURRENT_SCHEMA_VERSION,
        "s",
        "w",
        1,
        "t",
        "t",
        time_of_day=10**400,  # type: ignore[arg-type]
        play_seconds=True,  # type: ignore[arg-type]
    )
    d = wm_huge.to_dict()
    assert d["time_of_day"] == 0.0
    assert d["play_seconds"] == 0.0
    assert isinstance(d["play_seconds"], float)

    wm_ps_huge = WorldMeta(
        CURRENT_SCHEMA_VERSION,
        "s",
        "w",
        1,
        "t",
        "t",
        play_seconds=10**400,  # type: ignore[arg-type]
    )
    assert wm_ps_huge.to_dict()["play_seconds"] == 0.0

    wm_capped = WorldMeta.from_dict({
        "schema_version": 3,
        "slot_id": "s",
        "world_name": "w",
        "seed": 1,
        "created_at": "t",
        "updated_at": "t",
        "day_number": 10**400,
    })
    assert wm_capped.day_number == 1_000_000
    assert ItemStack.from_dict({"item_id": "   ", "quantity": 1}) is None


def test_crop_coords_and_vehicle_to_dict_guards() -> None:
    for bad in (float("inf"), float("-inf"), float("nan"), True, 10**400):
        for axis in ("x", "y", "z"):
            payload = {"crop_id": "wheat", "x": 1, "y": 15, "z": 2}
            payload[axis] = bad
            with pytest.raises(ValueError):
                CropState.from_dict(payload)

    veh = VehicleEntity(
        "v1",
        "rowboat",
        Vec3(10**400, float("nan"), float("inf")),  # type: ignore[arg-type]
        yaw=10**400,  # type: ignore[arg-type]
    )
    vd = veh.to_dict()
    assert vd["pos"] == [0.0, 0.0, 0.0]
    assert vd["yaw"] == 0.0


def test_day_night_advance_and_to_dict_huge_int_and_bool() -> None:
    clock = DayNightClock(day_number=2, time_of_day=0.15)
    for bad_dt in (10**400, 10**309, -(10**400), True):
        assert clock.advance(bad_dt) == (False, False)  # type: ignore[arg-type]
    assert clock.day_number == 2
    assert clock.time_of_day == 0.15

    huge_clock = DayNightClock(
        day_number=3,
        time_of_day=10**400,  # type: ignore[arg-type]
        raid_damage_taken=10**400,  # type: ignore[arg-type]
    )
    serialized = huge_clock.to_dict()
    assert serialized["time_of_day"] == 0.0
    assert serialized["raid_damage_taken"] == 0.0


def test_chunk_strict_bid_and_cross_chunk_delta_rejected() -> None:
    base = WorldMap(seed=42).get_block(5, 1, 5)
    base_origin = WorldMap(seed=42).get_block(0, 25, 0)
    for bad_bid in (0.9, 1.5, 20.9, "1", " 1 "):
        wm = WorldMap(seed=42, deltas={"0,0": {"5,1,5": bad_bid}})  # type: ignore[dict-item]
        wm.ensure_chunk(0, 0)
        assert wm.get_block(5, 1, 5) == base

    cross_wm = WorldMap(seed=42, deltas={"0,0": {"16,25,16": int(BlockId.CRYSTAL_BLOCK)}})
    cross_wm.ensure_chunk(0, 0)
    assert cross_wm.get_block(0, 25, 0) == base_origin


def test_crafting_rejects_mapping_near_stations() -> None:
    inv = InventoryState()
    inv.add_item("copper_ore", 1)
    inv.add_item("coal", 1)
    smelt_rec = RECIPE_MAP["smelt_copper"]
    assert craft_availability(inv, smelt_rec, near_stations={"furnace": False}).missing_station == "furnace"  # type: ignore[arg-type]
    assert can_craft(smelt_rec, inv, near_stations={"furnace": False}).ok is False  # type: ignore[arg-type]
    assert execute_craft("smelt_copper", inv, near_stations={"furnace": False}).ok is False  # type: ignore[arg-type]
    assert inv.count_item("copper_ingot") == 0


def test_inventory_consume_transfer_and_death_drop_guards() -> None:
    inv = InventoryState()
    inv.hotbar[0] = ItemStack("dirt", 5)
    for bad_qty in (-5, 0, float("nan"), 1.5, True):
        assert inv.consume_slot("hotbar", 0, bad_qty) is False  # type: ignore[arg-type]
    assert inv.hotbar[0] is not None and inv.hotbar[0].quantity == 5

    chest = make_empty_chest()
    inv.hotbar[1] = ItemStack("dirt", float("nan"))  # type: ignore[arg-type]
    assert transfer_to_chest(inv, "hotbar", 1, chest) is False
    assert all(slot is None for slot in chest)

    inv.hotbar[2] = ItemStack("planks", 10)
    assert inv.extract_death_drop(ratio=bytearray(b"0.5")) == []  # type: ignore[arg-type]
    assert inv.count_item("planks") == 10


@pytest.mark.parametrize("sym_name", ("player.json.tmp", "world_delta.json.tmp"))
def test_save_store_rejects_tmp_symlink_without_torn_write(tmp_path: Path, sym_name: str) -> None:
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("SymTmp", seed=11)
    slot_dir = store.root / meta.slot_id
    init_snap = WorldSnapshot(player={"hp": 77, "tag": "base"}, drops=[{"item_id": "berry", "qty": 1}])
    assert store.save_world(meta, init_snap).ok is True

    before = {fn: (slot_dir / fn).read_bytes() for fn in ("meta.json", "player.json", "world_delta.json")}
    orig_updated_at = meta.updated_at
    meta.schema_version = 1
    outside = tmp_path / "victim.txt"
    outside.write_text("KEEP", encoding="utf-8")
    (slot_dir / sym_name).symlink_to(outside)

    res = store.save_world(
        meta,
        WorldSnapshot(player={"hp": 1, "tag": "OVERWRITTEN"}, drops=[{"item_id": "berry", "qty": 5}]),
    )
    assert res.ok is False
    assert sym_name in res.reason
    for fn, raw in before.items():
        assert (slot_dir / fn).read_bytes() == raw
    assert outside.read_text(encoding="utf-8") == "KEEP"
    assert meta.updated_at == orig_updated_at
    assert meta.schema_version == 1
    assert {p.name for p in slot_dir.glob("*.tmp")} == {sym_name}


def test_save_store_stage_oserror_cleans_tmp_without_modifying_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("DiskFull", seed=22)
    slot_dir = store.root / meta.slot_id
    assert store.save_world(
        meta,
        WorldSnapshot(player={"hp": 88, "tag": "base"}, drops=[{"item_id": "berry", "qty": 1}]),
    ).ok is True

    before = {fn: (slot_dir / fn).read_bytes() for fn in ("meta.json", "player.json", "world_delta.json")}
    orig_updated_at = meta.updated_at
    meta.day_number = 77
    meta.schema_version = 1

    real_fsync = os.fsync
    calls = 0

    def fail_second_fsync(fd: int) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            assert (slot_dir / "meta.json.tmp").is_file()
            assert (slot_dir / "player.json.tmp").is_file()
            raise OSError("disk full")
        real_fsync(fd)

    monkeypatch.setattr("voxel_frontier.game.save_store.os.fsync", fail_second_fsync)
    res = store.save_world(
        meta,
        WorldSnapshot(player={"hp": 5, "tag": "NEW"}, drops=[{"item_id": "berry", "qty": 9}]),
    )
    assert res.ok is False
    assert "disk full" in res.reason
    assert calls == 2
    for fn, raw in before.items():
        assert (slot_dir / fn).read_bytes() == raw
    assert list(slot_dir.glob("*.tmp")) == []
    assert meta.updated_at == orig_updated_at
    assert meta.schema_version == 1


def test_save_store_now_iso_fixed_microseconds_and_same_second_sort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live_ts = _now_iso()
    assert len(live_ts) == 32
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00", live_ts)

    ticks = iter([
        datetime(2026, 12, 24, 13, 56, 44, 0, tzinfo=timezone.utc),
        datetime(2026, 12, 24, 13, 56, 44, 200_000, tzinfo=timezone.utc),
        datetime(2026, 12, 24, 13, 56, 44, 500_000, tzinfo=timezone.utc),
    ])

    class _FakeDateTime:
        @staticmethod
        def now(tz: timezone | None = None) -> datetime:
            assert tz == timezone.utc
            return next(ticks)

    monkeypatch.setattr("voxel_frontier.game.save_store.datetime", _FakeDateTime)
    store = SaveStore(tmp_path / "saves")
    alpha = store.create_world("alpha", seed=1)
    assert alpha.created_at == "2026-12-24T13:56:44.000000+00:00"
    assert len(alpha.created_at) == 32

    assert store.save_world(alpha, WorldSnapshot(player={"hp": 100.0})).ok is True
    assert alpha.updated_at == "2026-12-24T13:56:44.200000+00:00"

    beta = store.create_world("beta", seed=2)
    assert beta.updated_at == "2026-12-24T13:56:44.500000+00:00"
    assert [m.slot_id for m in store.list_slots()] == [beta.slot_id, alpha.slot_id]
