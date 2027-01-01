"""Voxel Frontier Phase 1 확장 기반 종합 검증 스위트.

대상 명세: docs/design/v0.8.0_expansion_spec.md (§2, §4, §7)
- data/catalog/ 패키지 분할 100% 재수출 & 40 BlockId + 40 SURFACE_MATERIALS
- ATLAS_VERSION=4 (8x8, 512x512, 64 고유 타일, v3->v4 재생성), mesher 40블록/약초 교차폴리곤, generator 신규 광석/원목/약초 & sample_column 비트 동일성
- 6작물 재배·수확 및 12어종 바이옴·시간대 낚시(초기 들판 주간 raw_fish 보장)
- 7슬롯 장비 + 'armor'<->'body' 별칭 + 2pc/3pc 세트 보너스 + 스탯 상한 + 캐시 무효화/HP·스태미나 클램프
- 9종 StatusEffect, 보스 빙결/기절 내성 규칙, 안전지대/여관 부정 상태 정화
- 4슬롯 스킬 로드아웃(R/V/C/X) 및 X 키 탈것 회수 공존 규칙
- 54칸 가방(정렬/자동합치기/필터) + 36칸 상자 + v1/v2/v3 -> v4 무손실 마이그레이션
- 몬스터 3단계 리쉬/귀환/고착 텔레포트(비로드 청크 미생성)/원거리 디스폰(64/96/120m)/엘리트 캠프 재방문 복원(52m)/MAX_ACTIVE_MOBS=36 캡 정리
"""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, PngImagePlugin
import pytest

_REPO_ROOT_STR = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT_STR not in sys.path:
    sys.path.insert(0, _REPO_ROOT_STR)
    try:
        from tests.e2e._render_fakes import load_with_render_stubs
    finally:
        sys.path.remove(_REPO_ROOT_STR)
else:
    from tests.e2e._render_fakes import load_with_render_stubs

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    CHEST_SIZE,
    CURRENT_SCHEMA_VERSION,
    DayPhase,
    EQUIP_SLOTS,
    GameMode,
    HOTBAR_SIZE,
    INVENTORY_SIZE,
    InputState,
    ItemStack,
    MAX_ACTIVE_MOBS,
    StatusEffectId,
    StatusEffectInstance,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data import catalog
from voxel_frontier.data.catalog import (
    ATLAS_GRID,
    ATLAS_TILE_COUNT,
    BIOMES,
    BLOCKS,
    CROPS,
    DEFAULT_EQUIPPED_SKILLS,
    DEFAULT_UNLOCKED_SKILLS,
    ENEMIES,
    FISHING_LOOT_TABLE,
    ITEMS,
    ItemDef,
    MILESTONES,
    PHASE1_PRELUDE_RESOURCES,
    RECIPES,
    SEED_TO_CROP,
    SET_BONUSES,
    SKILLS,
    STATUS_EFFECTS,
    STRUCTURES,
    SURFACE_MATERIALS,
    get_mob_physics,
    get_surface_material,
    load_i18n,
    tr,
)
from voxel_frontier.game import bosses, combat, economy, lifestyle, persistence, status
from voxel_frontier.game.entities import CropState, MonsterEntity, PlayerState, VehicleEntity
from voxel_frontier.game.inventory import EquipmentMap, InventoryState, make_empty_chest
from voxel_frontier.game.save_store import SaveStore, WorldSnapshot
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render import atlas
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.generator import WorldGenerator
from voxel_frontier.world.mesher import ATLAS_GRID as MESHER_ATLAS_GRID, build_chunk_mesh

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src" / "voxel_frontier"


def _make_meta(slot_id: str = "p1_slot", seed: int = 4242, schema_version: int = CURRENT_SCHEMA_VERSION) -> WorldMeta:
    return WorldMeta(
        schema_version=schema_version,
        slot_id=slot_id,
        world_name="Phase1Test",
        seed=seed,
        created_at="2026-12-29T00:00:00+00:00",
        updated_at="2026-12-29T00:00:00+00:00",
    )


def _make_sim(seed: int = 4242, snapshot: WorldSnapshot | None = None) -> SimulationEngine:
    return SimulationEngine(_make_meta(seed=seed), snapshot=snapshot)


def _find_wild_pos(sim: SimulationEngine, min_dist: float = 12.0) -> tuple[int, int, int]:
    """안전지대 밖의 건조 지면 좌표를 찾는다."""
    plan = sim.world.settlement_plan
    for r in range(int(min_dist), 80, 2):
        for dx, dz in ((r, 0), (-r, 0), (0, r), (0, -r), (r, r), (-r, -r)):
            if not plan.is_in_safe_zone(float(dx), float(dz)):
                sy = sim.world.get_terrain_surface_y(dx, dz)
                if not sim.world.is_water(dx, sy, dz) and not sim.world.is_water(dx, sy - 1, dz):
                    return dx, sy, dz
    raise AssertionError("안전지대 외부 건조 좌표를 찾지 못했습니다.")


# ---------------------------------------------------------------------------
# 1. data/catalog/ 패키지 재수출 & 40 BlockId / 40 SURFACE_MATERIALS / 9 StatusEffect
# ---------------------------------------------------------------------------


def test_p1_catalog_package_reexports_isolation_and_40_blocks() -> None:
    cat_dir = SRC_ROOT / "data" / "catalog"
    assert cat_dir.is_dir() and not (SRC_ROOT / "data" / "catalog.py").exists()
    py_files = sorted(p.name for p in cat_dir.glob("*.py"))
    expected_mods = {
        "__init__.py",
        "i18n.py",
        "blocks.py",
        "status_effects.py",
        "items_gathering.py",
        "items_consumables.py",
        "items_equipment.py",
        "items_structures.py",
        "recipes.py",
        "enemies.py",
        "skills.py",
        "milestones.py",
    }
    assert expected_mods.issubset(set(py_files))

    # 모든 카탈로그 모듈에 엔진/numpy 임포트 금지
    banned = {"ursina", "panda3d", "direct", "numpy"}
    for mod_path in cat_dir.glob("*.py"):
        tree = ast.parse(mod_path.read_text(encoding="utf-8"), filename=str(mod_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in banned
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in banned

    # 기존 공개 심볼 100% 재수출 및 상수 계약
    assert len(BlockId) == 40
    assert int(BlockId.AIR) == 0 and int(BlockId.BRIDGE_PLANK) == 20
    assert int(BlockId.TIN_ORE) == 21 and int(BlockId.AETHER_ORE) == 28
    assert int(BlockId.PINE_LOG) == 29 and int(BlockId.CRYSTAL_LOG) == 31
    assert int(BlockId.HERB_SUNLEAF) == 32 and int(BlockId.HERB_BLOODTHORN) == 39
    assert set(BLOCKS.keys()) == set(BlockId)
    assert set(SURFACE_MATERIALS.keys()) == set(BlockId)
    assert ATLAS_GRID == 8 and ATLAS_TILE_COUNT == 64
    assert len(ITEMS) >= 119
    assert len(PHASE1_PRELUDE_RESOURCES) == 0
    assert set(economy.SELL_PRICES) | economy.PROTECTED_ITEMS == set(ITEMS)
    assert len(STATUS_EFFECTS) == 9
    assert {e.value for e in StatusEffectId} == set(STATUS_EFFECTS.keys())
    assert len(CROPS) == 6 and len(SEED_TO_CROP) == 6
    assert len(FISHING_LOOT_TABLE) == 12
    assert DEFAULT_UNLOCKED_SKILLS == ("whirlwind", "ground_slam", "vital_surge")
    assert DEFAULT_EQUIPPED_SKILLS == ("whirlwind", "ground_slam", "vital_surge", "")
    assert callable(get_surface_material) and callable(get_mob_physics)
    assert callable(tr) and callable(load_i18n)
    assert len(RECIPES) >= 57 and len(STRUCTURES) >= 20 and len(ENEMIES) >= 8
    assert len(SKILLS) >= 3 and len(MILESTONES) == 8 and len(BIOMES) == 4

    # StatusEffectInstance 직렬화/역직렬화 살균 검증
    inst = StatusEffectInstance(StatusEffectId.BLEED, 4.5, stacks=2, power=6.0, source="dagger")
    rt = StatusEffectInstance.from_dict(inst.to_dict())
    assert rt is not None and rt.effect_id == StatusEffectId.BLEED and rt.stacks == 2
    assert StatusEffectInstance.from_dict({"effect_id": "unknown", "remaining": 5.0}) is None
    assert StatusEffectInstance.from_dict({"effect_id": "bleed", "remaining": float("nan")}) is None
    assert StatusEffectInstance.from_dict({"effect_id": "bleed", "remaining": True}) is None


# ---------------------------------------------------------------------------
# 2. ATLAS_VERSION=4 (8x8, 512x512, 64 타일) + mesher 40블록/약초 + generator
# ---------------------------------------------------------------------------


def test_p1_atlas_v4_512x512_64_tiles_v3_regen_and_mesher_40_blocks(tmp_path: Path) -> None:
    assert atlas.ATLAS_VERSION == 4
    assert atlas.GRID == 8 and atlas.TILE_PX == 32 and atlas.UPSCALE == 2
    assert MESHER_ATLAS_GRID == 8

    out_path = tmp_path / "voxel_atlas.png"
    atlas.ensure_voxel_atlas(out_path)
    with Image.open(out_path) as img:
        assert img.size == (512, 512) and img.mode == "RGBA"
        assert img.info.get(atlas.ATLAS_VERSION_KEY) == "4"
        tile_hashes: set[bytes] = set()
        for idx in range(64):
            gx, gy = idx % 8, idx // 8
            crop = img.crop((gx * 64, gy * 64, (gx + 1) * 64, (gy + 1) * 64))
            tile_hashes.add(crop.tobytes())
        assert len(tile_hashes) == 64

    # v3 캐시 -> v4 자동 재생성
    old_meta = PngImagePlugin.PngInfo()
    old_meta.add_text(atlas.ATLAS_VERSION_KEY, "3")
    Image.new("RGBA", (256, 256), (10, 20, 30, 255)).save(out_path, format="PNG", pnginfo=old_meta)
    atlas.ensure_voxel_atlas(out_path)
    with Image.open(out_path) as img2:
        assert img2.size == (512, 512) and img2.info.get(atlas.ATLAS_VERSION_KEY) == "4"

    # mesher: 40개 BlockId 모두 안전 메싱 + 약초(32..39) 교차 폴리곤 16v/8t 검증
    wm = WorldMap(seed=4242)
    ch = wm.ensure_chunk(0, 0)
    ch.blocks[:] = bytes(len(ch.blocks))
    for i, bid in enumerate(BlockId):
        if bid == BlockId.AIR:
            continue
        lx = (i % 7) * 2 + 1
        lz = ((i // 7) % 7) * 2 + 1
        ly = 6 + (i // 49) * 3
        ch.set(lx, ly, lz, bid)
    res = build_chunk_mesh(wm, 0, 0)
    assert len(res.solid.vertices) > 0 and len(res.solid.triangles) > 0

    # 단일 약초 블록은 16정점/8삼각형 교차 폴리곤 생성
    for herb_bid in (BlockId.HERB_SUNLEAF, BlockId.HERB_CRYSTALLOTUS, BlockId.HERB_BLOODTHORN):
        ch.blocks[:] = bytes(len(ch.blocks))
        ch.set(6, 10, 6, herb_bid)
        hmesh = build_chunk_mesh(wm, 0, 0)
        assert len(hmesh.solid.vertices) == 16
        assert len(hmesh.solid.triangles) == 8


def test_p1_generator_new_ores_logs_herbs_preserve_sample_column_and_log_hooks() -> None:
    gen = WorldGenerator(4242)
    assert gen.sample_column(0, 0) == (BiomeId.MEADOW_RIVER, 16, False)

    wm = WorldMap(4242)
    assert wm.get_surface_y(0, 0) == 17
    assert wm.get_block(0, 16, 0) == BlockId.GRASS
    assert wm.get_block(2, 17, -4) == BlockId.WOOD_LOG
    assert wm.get_block(-40, 19, -40) == BlockId.WOOD_LOG

    # 스캔을 통해 신규 광석(21..28), 원목(29..31), 약초(32..39)가 월드에 실제 생성됨을 확인
    found_ids: set[int] = set()
    sample_chunks = [
        (0, 0), (1, 0), (2, 1), (-3, -3),
        (1, -1), (-6, -3), (-8, -9), (5, -5),
        (-4, 4), (-6, 6), (-10, 6), (-13, -14),
    ]
    for cx, cz in sample_chunks:
        raw = gen.generate_chunk_blocks(cx, cz)
        found_ids.update(raw)
    new_ores = {int(b) for b in BlockId if 21 <= int(b) <= 28}
    new_logs = {int(b) for b in BlockId if 29 <= int(b) <= 31}
    new_herbs = {int(b) for b in BlockId if 32 <= int(b) <= 39}
    assert len(new_ores & found_ids) >= 6, f"신규 광석 생성 부족: {new_ores & found_ids}"
    assert len(new_logs & found_ids) >= 2, f"신규 원목 생성 부족: {new_logs & found_ids}"
    assert len(new_herbs & found_ids) >= 5, f"신규 약초 생성 부족: {new_herbs & found_ids}"

    # chunk.get_terrain_surface_y가 신규 3종 원목도 모두 스킵
    wm_test = WorldMap(4242)
    wm_test.ensure_chunk(0, 0)
    for idx, log_bid in enumerate((BlockId.WOOD_LOG, BlockId.PINE_LOG, BlockId.FROST_LOG, BlockId.CRYSTAL_LOG)):
        tx = 3 + idx
        wm_test.set_block(tx, 15, 3, BlockId.GRASS, record_delta=False)
        for y in range(16, 24):
            wm_test.set_block(tx, y, 3, BlockId.AIR, record_delta=False)
        wm_test.set_block(tx, 16, 3, log_bid, record_delta=False)
        wm_test.set_block(tx, 17, 3, log_bid, record_delta=False)
        assert wm_test.get_terrain_surface_y(tx, 3) == 16

    # simulation wood_gathered가 신규 3종 원목 벌목 시에도 정상 누적
    sim = _make_sim()
    sim.player.wood_gathered = 0
    for idx, log_bid in enumerate((BlockId.PINE_LOG, BlockId.FROST_LOG, BlockId.CRYSTAL_LOG)):
        tx, ty, tz = 4 + idx, 17, 2
        sim.world.set_block(tx, ty, tz, log_bid, record_delta=False)
        sim.player.pos = Vec3(float(tx), float(ty), float(tz) + 1.5)
        sim.inventory.hotbar[0] = ItemStack("iron_axe", 1)
        sim.select_hotbar(0)
        before = sim.player.wood_gathered
        for _ in range(30):
            if sim.world.get_block(tx, ty, tz) == BlockId.AIR:
                break
            sim.step(0.1, InputState(primary_held=True, target_block=(tx, ty, tz)))
        assert sim.world.get_block(tx, ty, tz) == BlockId.AIR
        assert sim.player.wood_gathered > before


# ---------------------------------------------------------------------------
# 3. 6작물 재배/수확 & 12어종 바이옴/시간대 낚시
# ---------------------------------------------------------------------------


def test_p1_six_crops_lifecycle_and_twelve_fishing_loot_table() -> None:
    sim = _make_sim()
    sy = sim.world.get_surface_y(0, 0)
    sim.player.pos = Vec3(1.5, float(sy) + 0.05, 1.5)
    sim.inventory.hotbar = [None] * HOTBAR_SIZE
    sim.inventory.backpack = [None] * INVENTORY_SIZE

    for idx, (crop_id, cdef) in enumerate(CROPS.items()):
        cx, cz = 1 + idx, 2
        sim.world.set_block(cx, sy - 1, cz, BlockId.FARMLAND, record_delta=False)
        sim.world.set_block(cx, sy, cz, BlockId.AIR, record_delta=False)
        sim.inventory.hotbar[0] = ItemStack(cdef.seed_item, 1)
        sim.select_hotbar(0)
        evs: list = []
        assert lifestyle.try_plant_seed(sim, (cx, sy - 1, cz), evs) is True
        crop = sim.crops.get((cx, sy, cz))
        assert crop is not None and crop.crop_id == crop_id
        # 성장 완료 후 수확 (드랍 엔티티 생성 확인)
        crop.growth = 100.0
        crop.stage = 3
        sim.drops.clear()
        assert lifestyle.harvest_crop(sim, (cx, sy, cz), evs) is True
        assert any(d.item_id == cdef.harvest_item and d.quantity >= cdef.min_yield for d in sim.drops)
        assert (cx, sy, cz) not in sim.crops

    # 낚시 12어종: MEADOW_RIVER 주간 첫 어획은 결정론적으로 raw_fish 보장
    sim_fish = _make_sim(seed=4242)
    sim_fish.player.fish_caught = 0
    sim_fish.clock.time_of_day = 0.25  # DAY
    first = lifestyle.select_fishing_catch(sim_fish, Vec3(0.5, 14.0, 0.5))
    assert first.item_id == "raw_fish"

    # 모든 바이옴/시간대 샘플링으로 12어종 전수 도달 확인
    sim_fish.player.fish_caught = 1
    seen_items: set[str] = set()
    biome_probes = {
        BiomeId.MEADOW_RIVER: (0, 0),
        BiomeId.FOREST: (18, 2),
        BiomeId.ROCK_SNOW_MOUNTAIN: (22, -8),
        BiomeId.ANCIENT_CRYSTAL: (-60, 66),
    }
    for biome_id, (bx, bz) in biome_probes.items():
        with patch.object(lifestyle, "_resolve_fishing_biome", return_value=biome_id):
            for tod in (0.25, 0.85):  # DAY, NIGHT
                sim_fish.clock.time_of_day = tod
                for _ in range(250):
                    seen_items.add(lifestyle.select_fishing_catch(sim_fish, Vec3(float(bx), 14.0, float(bz))).item_id)
    expected_fish_items = {e.item_id for e in FISHING_LOOT_TABLE}
    assert len(expected_fish_items) == 12
    assert expected_fish_items == seen_items


# ---------------------------------------------------------------------------
# 4. 7슬롯 장비 + 'armor'<->'body' 별칭 + 2pc/3pc 세트 보너스 + 스탯 상한/클램프
# ---------------------------------------------------------------------------


def test_p1_seven_slot_equipment_armor_alias_sets_caps_and_hp_clamp() -> None:
    assert EQUIP_SLOTS == ("weapon", "offhand", "tool", "head", "body", "boots", "accessory")

    inv = InventoryState()
    assert isinstance(inv.equipment, EquipmentMap)
    assert list(inv.equipment.keys()) == list(EQUIP_SLOTS)

    # 'armor' <-> 'body' 투명 별칭
    inv.equipment["armor"] = ItemStack("copper_armor", 1)
    assert inv.equipment["body"] is not None and inv.equipment["body"].item_id == "copper_armor"
    assert inv.equipment.get("armor") is inv.equipment["body"]
    assert "armor" in inv.equipment
    serialized = inv.to_dict()
    assert set(serialized["equipment"].keys()) == set(EQUIP_SLOTS)
    assert "armor" not in serialized["equipment"]

    # 레거시 'armor' -> 'body' 역직렬화 이관
    restored = InventoryState.from_dict({"equipment": {"armor": {"item_id": "iron_armor", "quantity": 1}}})
    assert restored.equipment["body"] is not None and restored.equipment["body"].item_id == "iron_armor"
    assert restored.equipment["armor"] is restored.equipment["body"]
    assert restored.unequip_slot("armor") is True
    assert restored.equipment["body"] is None

    # 7슬롯 전수 + 2pc/3pc 세트 보너스 + 스탯 상한(crit<=0.60, lifesteal<=0.25, thorns<=0.40, move_speed_mult<=[-0.5, 0.8])
    synth_items = {
        "_p1_test_head": ItemDef(
            "_p1_test_head", "item.iron_armor", "armor", 1, defense=10,
            equip_slot="head", set_id="crystal", max_hp_bonus=40.0, max_stamina_bonus=20.0,
            crit_chance=0.45, lifesteal=0.20, thorns=0.30, move_speed_mult=0.55,
        ),
        "_p1_test_boots": ItemDef(
            "_p1_test_boots", "item.iron_armor", "armor", 1, defense=8,
            equip_slot="boots", set_id="crystal", max_hp_bonus=30.0, max_stamina_bonus=15.0,
            crit_chance=0.35, lifesteal=0.15, thorns=0.25, move_speed_mult=0.50,
        ),
        "_p1_test_offhand": ItemDef(
            "_p1_test_offhand", "item.iron_sword", "offhand", 1, atk=5, defense=6,
            equip_slot="offhand", crit_mult=0.25, harvest_yield_bonus=0.5,
        ),
        "_p1_test_acc": ItemDef(
            "_p1_test_acc", "item.iron_sword", "accessory", 1, atk=3, defense=4,
            equip_slot="accessory", on_hit_effect="bleed", on_hit_chance=1.0, on_hit_duration=4.0,
        ),
    }
    with patch.dict(ITEMS, synth_items, clear=False):
        sim = _make_sim()
        sim.inventory.hotbar = [None] * HOTBAR_SIZE
        sim.inventory.backpack = [None] * INVENTORY_SIZE
        sim.inventory.equipment["body"] = ItemStack("crystal_armor", 1)
        sim.inventory.equipment["head"] = ItemStack("_p1_test_head", 1)
        sim.inventory.equipment["boots"] = ItemStack("_p1_test_boots", 1)
        sim.inventory.equipment["offhand"] = ItemStack("_p1_test_offhand", 1)
        sim.inventory.equipment["accessory"] = ItemStack("_p1_test_acc", 1)
        sim.on_equipment_changed()

        bonuses = sim.equipment_bonuses()
        assert bonuses["active_sets"].get("crystal") == 3
        assert bonuses["crit_chance"] == pytest.approx(0.60)
        assert bonuses["lifesteal"] == pytest.approx(0.25)
        assert bonuses["thorns"] == pytest.approx(0.40)
        assert bonuses["move_speed_mult"] == pytest.approx(0.80)
        assert bonuses["harvest_yield_bonus"] >= 0.5
        # 2pc + 3pc crystal set bonuses 누적 확인
        crystal_set_def = sum(sb.defense_bonus for sb in SET_BONUSES["crystal"])
        crystal_set_hp = sum(sb.max_hp_bonus for sb in SET_BONUSES["crystal"])
        assert bonuses["defense"] == ITEMS["crystal_armor"].defense + 10 + 8 + 6 + 4 + crystal_set_def
        assert bonuses["max_hp_bonus"] == pytest.approx(40.0 + 30.0 + crystal_set_hp)

        # 최대 HP/스태미나로 채운 뒤 장비 해제 시 즉시 캐시 무효화 & 클램프(DBG-F023)
        boosted_hp = sim.effective_max_hp()
        boosted_sta = sim.effective_max_stamina()
        sim.player.hp = boosted_hp
        sim.player.stamina = boosted_sta
        assert sim.inventory.unequip_slot("head") is True
        assert sim.inventory.unequip_slot("boots") is True
        sim.on_equipment_changed()
        assert sim.effective_max_hp() < boosted_hp
        assert sim.effective_max_stamina() < boosted_sta
        assert sim.player.hp == pytest.approx(sim.effective_max_hp())
        assert sim.player.stamina == pytest.approx(sim.effective_max_stamina())


# ---------------------------------------------------------------------------
# 5. 9종 StatusEffect, 보스 내성, 안전지대/여관 정화
# ---------------------------------------------------------------------------


def test_p1_all_nine_status_effects_boss_immunities_and_sanitization() -> None:
    # 1) bleed: 최대 3중첩, 방어 50% 무시, 지속 갱신
    mob = MonsterEntity("m1", "rock_golem", Vec3(0.0, 17.0, 0.0), hp=200.0, max_hp=200.0)
    for _ in range(5):
        assert status.apply_status(mob, "bleed", 4.0, power=10.0) is True
    assert mob.status_effects["bleed"]["stacks"] == 3
    dot_bleed, _ = status.tick_statuses(mob, 1.0, defense=10.0)
    # 3중첩 * 10 = 30, 방어 50% 무시 -> 유효 방어 5 -> 30 * 100 / 105
    assert dot_bleed == pytest.approx(30.0 * 100.0 / 105.0)
    assert dot_bleed > 30.0 * 100.0 / 110.0

    # 2) burn: DoT + 공격력 -10%
    mob_burn = MonsterEntity("m2", "goblin", Vec3(0.0, 17.0, 0.0), hp=100.0, max_hp=100.0)
    assert status.apply_status(mob_burn, "burn", 3.0, power=6.0) is True
    assert status.attack_damage_multiplier(mob_burn) == pytest.approx(0.90)
    dot_burn, _ = status.tick_statuses(mob_burn, 1.0, defense=0.0)
    assert dot_burn == pytest.approx(6.0)

    # 3) chill: 이속 -35%, 공속 -20%, slow_timer 동기화
    mob_chill = MonsterEntity("m3", "wolf", Vec3(0.0, 17.0, 0.0), hp=80.0, max_hp=80.0)
    assert status.apply_status(mob_chill, "chill", 4.0) is True
    assert status.move_speed_multiplier(mob_chill) == pytest.approx(0.65)
    assert status.attack_speed_multiplier(mob_chill) == pytest.approx(0.80)
    assert mob_chill.slow_timer >= 4.0

    # 4) freeze: 일반 몹 완전 정지 vs 보스 chill 치환 + 8초 내성
    mob_frz = MonsterEntity("m4", "goblin", Vec3(0.0, 17.0, 0.0), hp=80.0, max_hp=80.0)
    assert status.apply_status(mob_frz, "freeze", 1.5, is_boss=False) is True
    assert status.is_immobilized(mob_frz) is True

    boss = MonsterEntity("b1", "forest_guardian", Vec3(0.0, 17.0, 0.0), hp=680.0, max_hp=680.0, tier="main_boss")
    assert status.apply_status(boss, "freeze", 1.5, is_boss=True) is True
    assert status.has_status(boss, "freeze") is False
    assert status.has_status(boss, "chill") is True
    assert boss.freeze_immune_timer == pytest.approx(8.0)
    assert status.apply_status(boss, "freeze", 1.5, is_boss=True) is False

    # 5) poison: 최대 3중첩 + 회복 -40%
    p = PlayerState(pos=Vec3(0.0, 17.0, 0.0))
    for _ in range(4):
        assert status.apply_status(p, "poison", 5.0, power=3.0) is True
    assert p.status_effects["poison"]["stacks"] == 3
    assert status.healing_multiplier(p) == pytest.approx(0.60)
    assert combat.compute_lifesteal_heal(100, 0.20, target=p) == pytest.approx(12.0)

    # 6) stun: 일반 몹 행동 중단 vs 보스 0.4s 경직 + 10초 내성
    mob_stun = MonsterEntity("m5", "goblin", Vec3(0.0, 17.0, 0.0), hp=80.0, max_hp=80.0)
    assert status.apply_status(mob_stun, "stun", 1.2, is_boss=False) is True
    assert status.is_immobilized(mob_stun) is True

    assert status.apply_status(boss, "stun", 1.5, is_boss=True) is True
    assert boss.status_effects["stun"]["remaining"] == pytest.approx(0.4)
    assert boss.stun_immune_timer == pytest.approx(10.0)
    assert status.apply_status(boss, "stun", 1.5, is_boss=True) is False

    # 7) shield: max_hp 50% 상한 + 피해 선흡수
    p_sh = PlayerState(pos=Vec3(0.0, 17.0, 0.0))
    assert status.apply_status(p_sh, "shield", 8.0, power=999.0, max_hp=120.0) is True
    assert status.shield_value(p_sh) == pytest.approx(60.0)
    rem, absorbed = status.absorb_with_shield(p_sh, 45.0)
    assert rem == pytest.approx(0.0) and absorbed == pytest.approx(45.0)
    assert status.shield_value(p_sh) == pytest.approx(15.0)
    rem2, absorbed2 = status.absorb_with_shield(p_sh, 25.0)
    assert rem2 == pytest.approx(10.0) and absorbed2 == pytest.approx(15.0)
    assert not status.has_status(p_sh, "shield")

    # 8) haste: 이속/공속 +25%
    assert status.apply_status(p_sh, "haste", 6.0) is True
    assert status.move_speed_multiplier(p_sh) == pytest.approx(1.25)
    assert status.attack_speed_multiplier(p_sh) == pytest.approx(1.25)

    # 9) armor_break: 방어 -35%, 보스에도 적용
    assert status.apply_status(boss, "armor_break", 6.0, is_boss=True) is True
    assert status.defense_multiplier(boss) == pytest.approx(0.65)
    assert combat.compute_damage(30, 0, 20, target=boss) > combat.compute_damage(30, 0, 20)

    # 악성 상태이상 맵 살균
    sanitized = status.sanitize_status_map({
        "bleed": {"effect_id": "bleed", "remaining": 3.0, "stacks": 2, "power": 5.0},
        "burn": {"effect_id": "burn", "remaining": float("nan"), "stacks": 1, "power": 5.0},
        "poison": {"effect_id": "poison", "remaining": True, "stacks": 1, "power": 5.0},
        "unknown": {"effect_id": "unknown", "remaining": 5.0, "stacks": 1, "power": 5.0},
        "shield": {"effect_id": "shield", "remaining": 5.0, "stacks": 1, "power": 0.0},
    })
    assert list(sanitized.keys()) == ["bleed"]


def test_p1_safe_zone_and_inn_rest_cleanse_negative_statuses_only() -> None:
    sim = _make_sim()
    city = sim.world.settlement_plan.settlement_by_id["start_city"]
    sy = sim.world.get_surface_y(city.center_x, city.center_z)

    # 안전지대 진입 시 부정 상태이상 정화 + 긍정 버프(shield/haste) 유지
    sim.player.pos = Vec3(float(city.center_x) + 0.5, float(sy) + 0.05, float(city.center_z) + 0.5)
    status.apply_status(sim.player, "bleed", 5.0, power=4.0)
    status.apply_status(sim.player, "burn", 5.0, power=4.0)
    status.apply_status(sim.player, "chill", 5.0)
    status.apply_status(sim.player, "poison", 5.0, power=4.0)
    status.apply_status(sim.player, "shield", 10.0, power=30.0, max_hp=120.0)
    status.apply_status(sim.player, "haste", 10.0)
    sim.step(0.05, InputState())
    for neg in ("bleed", "burn", "chill", "poison"):
        assert not status.has_status(sim.player, neg)
    assert status.has_status(sim.player, "shield")
    assert status.has_status(sim.player, "haste")

    # 여관 휴식 시에도 부정 상태이상 정화 + 긍정 버프 유지
    sim.player.gold = 500
    status.apply_status(sim.player, "bleed", 5.0, power=4.0)
    status.apply_status(sim.player, "poison", 5.0, power=4.0)
    innkeeper = next(npc for npc in sim.npcs.values() if npc.settlement_id == city.settlement_id and npc.role == "innkeeper")
    sim.player.pos = Vec3(innkeeper.pos.x, innkeeper.pos.y, innkeeper.pos.z)
    res, _ = sim.rest_at_inn(city.settlement_id)
    assert res.ok is True
    assert not status.has_status(sim.player, "bleed")
    assert not status.has_status(sim.player, "poison")
    assert status.has_status(sim.player, "haste")


# ---------------------------------------------------------------------------
# 6. 4슬롯 스킬 로드아웃(R/V/C/X) & app.py X 키 탈것 회수 공존
# ---------------------------------------------------------------------------


def test_p1_four_slot_skill_loadout_and_app_x_key_coexistence() -> None:
    sim = _make_sim()
    assert sim.player.equipped_skills == ["whirlwind", "ground_slam", "vital_surge", ""]
    assert sim.equip_skill(3, "locked_fake_skill").ok is False
    assert sim.equip_skill(9, "whirlwind").ok is False

    # 4번 슬롯에 해금된 스킬 장착 후 skill_4_pressed로 발동
    assert sim.equip_skill(3, "vital_surge").ok is True
    assert sim.player.equipped_skills[3] == "vital_surge"
    sim.player.hp = 40.0
    sim.player.stamina = 100.0
    evs = sim.step(0.05, InputState(skill_4_pressed=True))
    assert any(e.kind == EventKind.SKILL_CAST and e.payload.get("skill_id") == "vital_surge" for e in evs)
    assert sim.player.hp > 40.0
    assert sim.unequip_skill(3).ok is True
    assert sim.player.equipped_skills[3] == ""

    # app.py X 키 공존 검증: 탈것 우선 -> 없으면 4번 스킬 -> 둘 다 없으면 toast.no_vehicle_nearby
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim2 = _make_sim()
        sim2.vehicles.clear()
        sy = sim2.world.get_surface_y(0, 0)
        sim2.player.pos = Vec3(0.5, float(sy) + 0.05, 0.5)
        sim2.inventory.hotbar = [None] * HOTBAR_SIZE
        sim2.inventory.backpack = [None] * INVENTORY_SIZE

        toasts: list[str] = []
        sfx: list[str] = []
        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim2
        app.mode = GameMode.PLAYING
        app._edges = {}
        app._victory_shown = False
        app._hit_stop = 0.0
        app._shake_timer = 0.0
        app._shake_amp = 0.0
        app.hud = SimpleNamespace(
            show_toast=toasts.append,
            _milestones_open=False,
            _victory_open=False,
            _keybinds_open=False,
        )
        app.audio = SimpleNamespace(play=lambda name, **kw: sfx.append(name))
        app.entity_renderer = SimpleNamespace(handle_events=lambda _evs: None)

        # (a) 탈것 없고 4번 슬롯 비어 있음 -> toast.no_vehicle_nearby
        app._on_input("x")
        assert toasts[-1] == tr("toast.no_vehicle_nearby")
        assert app._edges.get("x") is not True

        # (b) 탈것 없고 4번 슬롯 장착됨 -> skill_4 엣지 세팅
        sim2.equip_skill(3, "whirlwind")
        toasts.clear()
        app._on_input("x")
        assert app._edges.get("x") is True
        assert toasts == []

        # (c) 4번 슬롯 장착 상태여도 근처 탈것이 있으면 탈것 회수 우선
        app._edges.clear()
        sim2.vehicles["mc_p1"] = VehicleEntity("mc_p1", "minecart", Vec3(1.8, float(sy) + 0.1, 0.5))
        app._on_input("x")
        assert "mc_p1" not in sim2.vehicles
        assert sim2.inventory.count_item("minecart") == 1
        assert app._edges.get("x") is not True


# ---------------------------------------------------------------------------
# 7. 54칸 가방/36칸 상자 유틸 & v1/v2/v3 -> v4 무손실 마이그레이션
# ---------------------------------------------------------------------------


def test_p1_backpack_54_chest_36_utils_and_v1_v2_v3_to_v4_migration(tmp_path: Path) -> None:
    assert INVENTORY_SIZE == 54
    assert CHEST_SIZE == 36
    assert CURRENT_SCHEMA_VERSION == 4

    inv = InventoryState()
    assert len(inv.backpack) == 54
    assert len(make_empty_chest()) == 36

    # consolidate_stacks / sort_backpack / filter_indices
    inv.backpack[0] = ItemStack("dirt", 10)
    inv.backpack[5] = ItemStack("dirt", 15)
    inv.backpack[12] = ItemStack("iron_sword", 1)
    inv.backpack[20] = ItemStack("hp_potion", 3)
    freed = inv.consolidate_stacks()
    assert freed == 1
    assert inv.backpack[0] is not None and inv.backpack[0].quantity == 25
    assert inv.backpack[5] is None

    inv.sort_backpack()
    assert len(inv.backpack) == 54
    assert inv.backpack[0] is not None and inv.backpack[0].item_id == "iron_sword"
    assert inv.backpack[1] is not None and inv.backpack[1].item_id == "hp_potion"
    assert inv.backpack[2] is not None and inv.backpack[2].item_id == "dirt"
    assert inv.filter_indices("equipment") == [0]
    assert inv.filter_indices("consumable") == [1]
    assert inv.filter_indices("material") == [2]
    assert len(inv.filter_indices("all")) == 54

    # v1/v2/v3 레거시 스냅샷 -> v4 무손실 마이그레이션
    for old_ver in (1, 2, 3):
        legacy_bp = [{"item_id": "wood_log", "quantity": 7}] + [None] * 26  # 27칸
        legacy_chest: list[ItemStack | None] = [ItemStack("coal", 5)] + [None] * 17  # 18칸
        legacy_snap = WorldSnapshot(
            player={
                "hp": 84.0,
                "level": 3,
                "inventory": {
                    "hotbar": [{"item_id": "iron_sword", "quantity": 1}],
                    "backpack": legacy_bp,
                    "equipment": {"armor": {"item_id": "copper_armor", "quantity": 1}},
                },
            },
            structures=[StructureInstance("c_legacy", "chest", 2, 17, 2)],
            chests={"c_legacy": legacy_chest},
            active_boss={
                "entity_id": "boss_legacy",
                "enemy_id": "forest_guardian",
                "pos": [15.5, 18.0, 15.5],
                "hp": 450.0,
                "max_hp": 680.0,
            },
        )
        sim_mig = SimulationEngine(_make_meta(schema_version=old_ver), snapshot=legacy_snap)
        assert len(sim_mig.inventory.backpack) == 54
        assert sim_mig.inventory.count_item("wood_log") == 7
        assert len(sim_mig.chests["c_legacy"]) == 36
        assert sim_mig.chests["c_legacy"][0] is not None and sim_mig.chests["c_legacy"][0].item_id == "coal"
        assert sim_mig.chests["c_legacy"][0].quantity == 5
        assert sim_mig.inventory.equipment["body"] is not None
        assert sim_mig.inventory.equipment["body"].item_id == "copper_armor"
        # META-F009: 구버전(v1~v3) level=3 세이브 마이그레이션 시 Lv3 스킬(piercing_lunge)도 즉시 소급 해금
        assert sim_mig.player.unlocked_skills == (set(DEFAULT_UNLOCKED_SKILLS) | {"piercing_lunge"})
        assert sim_mig.player.equipped_skills == list(DEFAULT_EQUIPPED_SKILLS)
        boss = sim_mig.active_boss(max_dist=200.0)
        assert boss is not None and boss.home_pos == Vec3(15.5, 18.0, 15.5)
        assert boss.ai_state == "idle"

    # SaveStore v4 디스크 왕복 (status_effects, elite_camps, defeated_midbosses/rare_bosses, 256 상한)
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("v4_roundtrip", seed=4242)
    assert meta.schema_version == 4
    sim_save = SimulationEngine(meta)
    status.apply_status(sim_save.player, "haste", 7.5)
    sim_save.player.defeated_midbosses.add("goblin_warlord")
    sim_save.player.defeated_rare_bosses.add("golden_slime_king")
    sim_save.elite_camps["camp_1"] = {
        "enemy_id": "forest_guardian",
        "home_pos": [30.5, 17.0, 30.5],
        "defeated_day": None,
        "respawn_ready": True,
    }
    # 적대적 300개 캠프 및 NaN/초대형 좌표 주입 -> export_snapshot + SaveStore 왕복 시 256 상한 & 살균 검증
    for i in range(300):
        sim_save.elite_camps[f"extra_{i}"] = {
            "enemy_id": "rock_golem",
            "home_pos": [float(i), 17.0, 0.0],
            "defeated_day": None,
            "respawn_ready": True,
        }
    sim_save.elite_camps["bad_nan"] = {"enemy_id": "rock_golem", "home_pos": [float("nan"), 17.0, 0.0]}
    sim_save.elite_camps["bad_huge"] = {"enemy_id": "rock_golem", "home_pos": [1e9, 17.0, 0.0]}
    snap_out = persistence.export_snapshot(sim_save)
    assert "bad_nan" not in snap_out.elite_camps and "bad_huge" not in snap_out.elite_camps
    assert len(snap_out.elite_camps) <= 256
    assert store.save_world(meta, snap_out).ok is True
    loaded = store.load_world(meta.slot_id)
    assert loaded is not None and loaded[0].schema_version == 4 and loaded[1] is not None
    # restore_snapshot 직접 적대적 입력 살균 검증
    loaded[1].elite_camps["bad_restore_nan"] = {"enemy_id": "rock_golem", "home_pos": [float("nan"), 17.0, 0.0]}
    loaded[1].elite_camps["bad_restore_huge"] = {"enemy_id": "rock_golem", "home_pos": [1e9, 17.0, 0.0]}
    sim_rt = SimulationEngine(loaded[0], snapshot=loaded[1])
    assert status.has_status(sim_rt.player, "haste")
    assert "goblin_warlord" in sim_rt.player.defeated_midbosses
    assert "golden_slime_king" in sim_rt.player.defeated_rare_bosses
    assert "camp_1" in sim_rt.elite_camps
    assert "bad_restore_nan" not in sim_rt.elite_camps and "bad_restore_huge" not in sim_rt.elite_camps
    assert len(sim_rt.elite_camps) <= 256


# ---------------------------------------------------------------------------
# 8. 몬스터 3단계 리쉬/귀환/고착 텔레포트/원거리 디스폰/엘리트 캠프/36캡
# ---------------------------------------------------------------------------


def test_p1_monster_leash_escort_sync_return_regen_and_stuck_teleport() -> None:
    sim = _make_sim()
    sim.monsters.clear()
    wx, sy, wz = _find_wild_pos(sim, min_dist=14.0)
    home = Vec3(float(wx) + 0.5, float(sy) + 0.05, float(wz) + 0.5)

    # 리더 + 18m 이내 부하 편대
    leader = MonsterEntity(
        "lead_1", "goblin", home.copy(), hp=45.0, max_hp=45.0,
        home_pos=home.copy(), ai_state="idle", tier="mid_boss",
    )
    escort = MonsterEntity(
        "esc_1", "wolf", Vec3(home.x + 5.0, home.y, home.z), hp=40.0, max_hp=40.0,
        home_pos=home.copy(), ai_state="idle", tier="regular", escort_leader_id="lead_1",
    )
    sim.monsters.extend([leader, escort])

    # 1) idle -> chase + 18m 부하 동시 chase 전환
    sim.player.pos = Vec3(home.x + 4.0, home.y, home.z)
    sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
    bosses.update_monsters(sim, 0.05, [])
    assert leader.ai_state == "chase"
    assert escort.ai_state == "chase"

    # 2) leash_radius 초과 시 즉시 returning 전환 + 보스 티어 HP 12%/s 회복 + 넉백 내성
    leader.pos = Vec3(home.x + 35.0, home.y, home.z)
    leader.hp = 20.0
    sim.player.pos = Vec3(home.x + 37.0, home.y, home.z)
    sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
    bosses.update_monsters(sim, 0.1, [])
    assert leader.ai_state == "returning"
    hp_after_return_tick = leader.hp
    bosses.update_monsters(sim, 0.25, [])
    assert leader.hp > hp_after_return_tick

    # 3) 원점 2.2m 이내 복귀 완료 -> idle 전환
    leader.pos = Vec3(home.x + 1.0, home.y, home.z)
    sim.player.pos = Vec3(home.x + 25.0, home.y, home.z)
    bosses.update_monsters(sim, 0.05, [])
    assert leader.ai_state == "idle"

    # 4) returning 고착(stuck_timer >= 6.0s): 로드된 원점으로 텔레포트 + 비로드 원점은 ensure_chunk 미호출
    leader.ai_state = "returning"
    leader.pos = Vec3(home.x + 12.0, home.y, home.z)
    leader.stuck_timer = 6.1
    sim.player.pos = Vec3(home.x + 2.0, home.y, home.z)
    sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
    bosses.update_monsters(sim, 0.05, [])
    assert leader.ai_state == "idle"
    assert abs(leader.pos.x - home.x) < 2.5

    # 비로드 원점에서는 ensure_chunk가 호출되지 않아야 함
    far_home = Vec3(800.5, 17.0, 800.5)
    stuck_far = MonsterEntity(
        "m_far_stuck", "goblin", Vec3(home.x + 6.0, home.y, home.z),
        hp=45.0, max_hp=45.0, home_pos=far_home, ai_state="returning",
    )
    stuck_far.stuck_timer = 6.5
    sim.monsters.append(stuck_far)
    chunks_before = set(sim.world.chunks.keys())
    bosses.update_monsters(sim, 0.05, [])
    assert set(sim.world.chunks.keys()) == chunks_before


def test_p1_far_despawn_elite_camp_revisit_and_max_active_mobs_36() -> None:
    sim = _make_sim()
    sim.monsters.clear()
    wx, sy, wz = _find_wild_pos(sim, min_dist=14.0)
    camp_home = Vec3(float(wx) + 0.5, float(sy) + 0.05, float(wz) + 0.5)

    # 1) 일반 몹 64m 초과 원거리 디스폰
    reg_far = MonsterEntity(
        "reg_far", "slime", Vec3(camp_home.x + 150.0, camp_home.y, camp_home.z),
        hp=32.0, max_hp=32.0, home_pos=Vec3(camp_home.x + 150.0, camp_home.y, camp_home.z),
        tier="regular",
    )
    sim.monsters.append(reg_far)
    sim.player.pos = camp_home.copy()
    sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
    bosses.update_monsters(sim, 0.05, [])
    assert all(m.entity_id != "reg_far" for m in sim.monsters)

    # 2) 중간보스(96m) + 부하 편대 원거리 디스폰 -> elite_camps 경량 보존 -> 52m 이내 재방문 복원
    mid_edef = replace(
        ENEMIES["rock_golem"],
        tier="mid_boss",
        despawn_radius=96.0,
        escort_squad=(("goblin", 2),),
    )
    with patch.dict(ENEMIES, {"rock_golem": mid_edef}, clear=False):
        leader = bosses.spawn_elite_camp(sim, "camp_mid_1", "rock_golem", camp_home)
        assert leader is not None
        assert len([m for m in sim.monsters if m.camp_id == "camp_mid_1"]) == 3

        # 120m 이동 -> 중간보스+부하 디스폰, elite_camps 메타 보존
        sim.player.pos = Vec3(camp_home.x + 120.0, camp_home.y, camp_home.z)
        bosses.update_monsters(sim, 0.05, [])
        assert not any(m.camp_id == "camp_mid_1" for m in sim.monsters)
        assert "camp_mid_1" in sim.elite_camps and sim.elite_camps["camp_mid_1"]["respawn_ready"] is True

        # 20m 이내 재방문 + 청크 로드 -> 캠프 자동 재활성화
        sim.player.pos = Vec3(camp_home.x + 20.0, camp_home.y, camp_home.z)
        sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
        bosses.update_elite_camps(sim, [])
        assert len([m for m in sim.monsters if m.camp_id == "camp_mid_1"]) == 3

    # 3) MAX_ACTIVE_MOBS = 36 (일반 24 + 보스/부하 예약 12) 정리 검증
    assert MAX_ACTIVE_MOBS == 36
    sim.monsters.clear()
    sim.player.pos = camp_home.copy()
    boss_keep = MonsterEntity("b_keep", "forest_guardian", camp_home.copy(), hp=680.0, max_hp=680.0, tier="main_boss")
    esc_keep = MonsterEntity(
        "esc_keep", "goblin", camp_home.copy(), hp=45.0, max_hp=45.0,
        tier="regular", escort_leader_id="b_keep",
    )
    sim.monsters.extend([boss_keep, esc_keep])
    # 일반 몹 30마리 추가 (가까운 10 + 먼 20)
    for i in range(30):
        dist = 5.0 + float(i) * 2.0
        sim.monsters.append(
            MonsterEntity(
                f"reg_{i}", "slime", Vec3(camp_home.x + dist, camp_home.y, camp_home.z),
                hp=32.0, max_hp=32.0, ai_state="idle", tier="regular",
            )
        )
    removed = bosses.prune_excess_mobs(sim)
    assert removed == 6
    assert len(sim.monsters) == 26  # 보스 1 + 부하 1 + 일반 24
    assert boss_keep in sim.monsters and esc_keep in sim.monsters
    surviving_ids = {m.entity_id for m in sim.monsters if m.entity_id.startswith("reg_")}
    assert "reg_0" in surviving_ids and "reg_29" not in surviving_ids
