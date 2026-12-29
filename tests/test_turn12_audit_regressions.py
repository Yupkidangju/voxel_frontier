"""Turn 12 D3D 종합 감사 전수 회귀 스위트 (XPF-F008).

docs/audit/audit_report_12.md의 모든 결함(Critical 2 + Major 17 + Minor 11 + XPF-F008)을
실실행 · 적대적 입력 · 엄격 스텁으로 영구 잠근다.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
from pathlib import Path
import struct
import sys
import tracemalloc
from types import SimpleNamespace
from unittest.mock import patch

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT_STR = str(_REPO_ROOT)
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
    BlockId,
    CHEST_SIZE,
    CURRENT_SCHEMA_VERSION,
    GameMode,
    HOTBAR_SIZE,
    INVENTORY_SIZE,
    InputState,
    ItemStack,
    MAX_ACTIVE_MOBS,
    SEA_LEVEL,
    StatusEffectInstance,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import (
    BLOCKS,
    CROPS,
    ENEMIES,
    FISHING_LOOT_TABLE,
    ITEMS,
    MILESTONES,
    RECIPES,
    SKILLS,
    STARTER_HOTBAR,
    STATUS_EFFECTS,
    load_i18n,
    tr,
)
from voxel_frontier.game import bosses, combat, defense, economy, inventory, landmarks, lifestyle, persistence, status
from voxel_frontier.game.entities import CropState, MonsterEntity, NpcEntity, ProjectileEntity, VehicleEntity
from voxel_frontier.game.save_store import SaveStore
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render import model_loader
from voxel_frontier.world import mesher

TOOLS_GLB_PATH = _REPO_ROOT / "tools" / "import_glb.py"


def _make_sim(seed: int = 4242, slot_id: str = "t12_reg") -> SimulationEngine:
    meta = WorldMeta(
        schema_version=CURRENT_SCHEMA_VERSION,
        slot_id=slot_id,
        world_name="Turn12Reg",
        seed=seed,
        created_at="2026-12-29T00:00:00+00:00",
        updated_at="2026-12-29T00:00:00+00:00",
    )
    return SimulationEngine(meta)


def _find_wilderness_xz(sim: SimulationEngine, start_x: int = 60, start_z: int = 60) -> tuple[int, int, int]:
    """안전지대와 충분히 떨어진 평탄 야외 좌표를 찾아 청크를 로드하고 평탄화한다."""
    plan = sim.world.settlement_plan
    wx, wz = start_x, start_z
    for off in range(0, 160, 8):
        cx, cz = start_x + off, start_z + off
        if not plan.is_in_safe_zone(float(cx), float(cz)) and not plan.is_protected_block(cx, 20, cz):
            wx, wz = cx, cz
            break
    for dcx in range(-2, 3):
        for dcz in range(-2, 3):
            sim.world.ensure_chunk((wx // 16) + dcx, (wz // 16) + dcz)
    base_y = 22
    for x in range(wx - 12, wx + 13):
        for z in range(wz - 12, wz + 13):
            sim.world.set_block(x, base_y - 2, z, BlockId.STONE, record_delta=False)
            sim.world.set_block(x, base_y - 1, z, BlockId.GRASS, record_delta=False)
            for y in range(base_y, base_y + 10):
                sim.world.set_block(x, y, z, BlockId.AIR, record_delta=False)
    return wx, base_y, wz


def _spawn_mob(sim: SimulationEngine, enemy_id: str, x: float, y: float, z: float, entity_id: str | None = None) -> MonsterEntity:
    edef = ENEMIES[enemy_id]
    mid = entity_id or f"m_{enemy_id}_{len(sim.monsters)}"
    mob = MonsterEntity(
        entity_id=mid,
        enemy_id=enemy_id,
        pos=Vec3(x, y, z),
        hp=float(edef.max_hp),
        max_hp=float(edef.max_hp),
        tier=edef.tier,
        home_pos=Vec3(x, y, z),
    )
    sim.monsters.append(mob)
    return mob


def _walk_nodes(root):
    stack = [root]
    seen = set()
    while stack:
        node = stack.pop()
        if node is None or id(node) in seen:
            continue
        seen.add(id(node))
        yield node
        for ch in getattr(node, "children", ()) or ():
            stack.append(ch)


def _make_hud(hud_mod, **extra_cbs):
    noop = lambda *a, **kw: None
    kwargs = dict(
        on_start_menu=noop,
        on_quit=noop,
        on_create_world=noop,
        on_load_world=noop,
        on_delete_world=noop,
        on_resume=noop,
        on_save_now=noop,
        on_to_title=noop,
        on_respawn=noop,
        on_craft=noop,
        on_select_hotbar=noop,
        on_inv_click=noop,
        on_chest_click=noop,
        on_waypoint_teleport=noop,
    )
    kwargs.update(extra_cbs)
    return hud_mod.HudController(**kwargs)


def _load_import_glb_module():
    spec = importlib.util.spec_from_file_location("vf_t12_import_glb", TOOLS_GLB_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["vf_t12_import_glb"] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.modules.pop("vf_t12_import_glb", None)
    return mod


def _pack_glb(gltf_obj: dict, bin_bytes: bytes = b"") -> bytes:
    jbytes = json.dumps(gltf_obj, separators=(",", ":")).encode("utf-8")
    while len(jbytes) % 4 != 0:
        jbytes += b" "
    chunks = struct.pack("<II", len(jbytes), 0x4E4F534A) + jbytes
    if bin_bytes:
        padded = bin_bytes + (b"\x00" * ((4 - len(bin_bytes) % 4) % 4))
        chunks += struct.pack("<II", len(padded), 0x004E4942) + padded
    total = 12 + len(chunks)
    return struct.pack("<III", 0x46546C67, 2, total) + chunks


def _build_simple_glb(
    positions: list[tuple[float, float, float]],
    indices: list[int],
    *,
    normals: list[tuple[float, float, float]] | None = None,
    uvs: list[tuple[float, float]] | None = None,
    weights: list[tuple[float, float, float, float]] | None = None,
    joints: list[tuple[int, int, int, int]] | None = None,
    extra_gltf: dict | None = None,
) -> bytes:
    buf = bytearray()
    bvs: list[dict] = []
    accs: list[dict] = []
    attrs: dict[str, int] = {}

    def _add_f32(vals: list[float], acc_type: str, count: int) -> int:
        while len(buf) % 4:
            buf.append(0)
        off = len(buf)
        buf.extend(struct.pack(f"<{len(vals)}f", *vals))
        bv_idx = len(bvs)
        bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(buf) - off})
        acc_idx = len(accs)
        accs.append({"bufferView": bv_idx, "componentType": 5126, "count": count, "type": acc_type})
        return acc_idx

    pos_flat = [c for p in positions for c in p]
    attrs["POSITION"] = _add_f32(pos_flat, "VEC3", len(positions))
    if normals is not None:
        attrs["NORMAL"] = _add_f32([c for n in normals for c in n], "VEC3", len(normals))
    if uvs is not None:
        attrs["TEXCOORD_0"] = _add_f32([c for u in uvs for c in u], "VEC2", len(uvs))
    if weights is not None:
        attrs["WEIGHTS_0"] = _add_f32([c for w in weights for c in w], "VEC4", len(weights))
    if joints is not None:
        while len(buf) % 4:
            buf.append(0)
        off = len(buf)
        buf.extend(struct.pack(f"<{len(joints) * 4}H", *[c for j in joints for c in j]))
        bv_idx = len(bvs)
        bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(buf) - off})
        acc_idx = len(accs)
        accs.append({"bufferView": bv_idx, "componentType": 5123, "count": len(joints), "type": "VEC4"})
        attrs["JOINTS_0"] = acc_idx

    while len(buf) % 4:
        buf.append(0)
    idx_off = len(buf)
    buf.extend(struct.pack(f"<{len(indices)}I", *indices))
    idx_bv = len(bvs)
    bvs.append({"buffer": 0, "byteOffset": idx_off, "byteLength": len(buf) - idx_off})
    idx_acc = len(accs)
    accs.append({"bufferView": idx_bv, "componentType": 5125, "count": len(indices), "type": "SCALAR"})

    gltf: dict = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": attrs, "indices": idx_acc}]}],
        "buffers": [{"byteLength": len(buf)}],
        "bufferViews": bvs,
        "accessors": accs,
    }
    if extra_gltf:
        gltf.update(extra_gltf)
    return _pack_glb(gltf, bytes(buf))


def _collect_all_drops(sim: SimulationEngine) -> None:
    """월드에 생성된 모든 드랍을 인벤토리로 회수한다."""
    for d in list(sim.drops):
        sim.inventory.add_item(d.item_id, d.quantity)
    sim.drops.clear()


# ---------------------------------------------------------------------------
# 1. DBG-F036 (Critical): harvest_yield_bonus 배치 블록 복제 금지 & 0-차익거래
# ---------------------------------------------------------------------------


def test_t12_dbg_f036_harvest_yield_bonus_zero_duplication_and_zero_arbitrage() -> None:
    sim = _make_sim()
    wx, wy, wz = _find_wilderness_xz(sim)
    sim.player.pos = Vec3(float(wx) + 0.5, float(wy), float(wz) + 0.5)

    # 합법 장비 조합으로 harvest_yield_bonus >= 1.0 장착
    sim.inventory.equipment["tool"] = ItemStack("aether_pickaxe", 1)
    sim.inventory.equipment["head"] = ItemStack("golden_crown", 1)
    sim.inventory.equipment["body"] = ItemStack("copper_armor", 1)
    sim.inventory.equipment["boots"] = ItemStack("copper_boots", 1)
    sim.inventory.equipment["accessory"] = ItemStack("lucky_ring", 1)
    bonuses = sim.equipment_bonuses()
    assert bonuses["harvest_yield_bonus"] >= 1.0 - 1e-9

    placeables = [
        "wood_log",
        "pine_log",
        "frost_log",
        "crystal_log",
        "planks",
        "cobblestone",
        "bridge_plank",
        "dirt",
        "sand",
        "snow",
    ]
    target_pos = (wx + 2, wy, wz)
    for item_id in placeables:
        sim.inventory.hotbar = [None] * HOTBAR_SIZE
        sim.inventory.backpack = [None] * INVENTORY_SIZE
        sim.drops.clear()
        sim.inventory.hotbar[0] = ItemStack(item_id, 10)
        sim.player.active_hotbar = 0
        start_total = sim.inventory.count_item(item_id)
        for _ in range(50):
            events: list = []
            sim._try_place_active(target_pos, events)
            assert sim.world.get_block(*target_pos) == ITEMS[item_id].place_block_id
            sim._mine_block(10.0, target_pos, 50.0, "pickaxe", events)
            assert sim.world.get_block(*target_pos) == BlockId.AIR
            _collect_all_drops(sim)
        assert sim.inventory.count_item(item_id) == start_total, f"{item_id} 배치->채굴 복제 발생"

    # 자연 생성(비-delta) 광석 & 약초는 여전히 harvest_yield_bonus(+1) 적용 확인
    for bid, drop_id in ((BlockId.IRON_ORE, "iron_ore"), (BlockId.HERB_SUNLEAF, "herb_sunleaf")):
        sim.inventory.hotbar = [None] * HOTBAR_SIZE
        sim.inventory.backpack = [None] * INVENTORY_SIZE
        sim.drops.clear()
        nat_pos = (wx + 3, wy, wz)
        sim.world.set_block(*nat_pos, bid, record_delta=False)
        sim.world.deltas.pop(nat_pos, None)
        sim._mine_block(10.0, nat_pos, 50.0, "pickaxe", [])
        _collect_all_drops(sim)
        assert sim.inventory.count_item(drop_id) >= 2, f"자연 {drop_id} 보너스 미적용"

    # 경제: placeable과 HARVEST_YIELD_ELIGIBLE_BLOCKS 완전 분리 & hyb=0.0/1.0 모두 0 차익거래
    placeable_bids = {idef.place_block_id for idef in ITEMS.values() if idef.place_block_id is not None}
    assert placeable_bids.isdisjoint(economy.HARVEST_YIELD_ELIGIBLE_BLOCKS)
    for hyb in (0.0, 1.0):
        med, sellable, rec_cnt = economy.verify_zero_arbitrage(harvest_yield_bonus=hyb)
        assert sellable == 374
        assert rec_cnt == 295
        assert 1.20 <= med <= 1.35


# ---------------------------------------------------------------------------
# 2. DBG-F037 (Critical): large_chest 36칸 SaveStore 디스크 왕복 100% 보존
# ---------------------------------------------------------------------------


def test_t12_dbg_f037_large_chest_36_slots_save_store_roundtrip(tmp_path: Path) -> None:
    sim = _make_sim()
    wx, wy, wz = _find_wilderness_xz(sim)
    lc_pos = (wx + 1, wy, wz)
    sc_pos = (wx + 2, wy, wz)
    lc = StructureInstance("lc_uid_1", "large_chest", *lc_pos)
    sc = StructureInstance("sc_uid_1", "chest", *sc_pos)
    sim.structures[lc_pos] = lc
    sim.structures[sc_pos] = sc
    lc_slots = [None] * CHEST_SIZE
    lc_slots[0] = ItemStack("architect_aether_blade", 1)
    lc_slots[35] = ItemStack("crystal_shard", 50)
    sc_slots = [None] * 18
    sc_slots[0] = ItemStack("wood_log", 10)
    sim.chests[lc.struct_id] = lc_slots
    sim.chests[sc.struct_id] = sc_slots

    store = SaveStore(tmp_path)
    snap = persistence.export_snapshot(sim)
    save_res = store.save_world(sim.meta, snap)
    assert save_res.ok, save_res
    loaded = store.load_world(sim.meta.slot_id)
    assert loaded is not None
    loaded_meta, loaded_snap = loaded
    assert loaded_snap is not None

    sim_re = SimulationEngine(loaded_meta, snapshot=loaded_snap)
    assert lc.struct_id in sim_re.chests
    assert len(sim_re.chests[lc.struct_id]) == CHEST_SIZE
    assert sim_re.chests[lc.struct_id][0] == ItemStack("architect_aether_blade", 1)
    assert sim_re.chests[lc.struct_id][35] == ItemStack("crystal_shard", 50)
    assert sc.struct_id in sim_re.chests
    assert sim_re.chests[sc.struct_id][0] == ItemStack("wood_log", 10)


# ---------------------------------------------------------------------------
# 3. IMP-F024: 380/380 전 아이템 도달성 클로저
# ---------------------------------------------------------------------------


def test_t12_imp_f024_all_380_items_reachability_closure() -> None:
    assert len(ITEMS) == 380
    assert len(RECIPES) == 298
    previously_dead = {
        "amber_grimoire",
        "amber_staff",
        "bleed_blade_oil",
        "crystal_grimoire",
        "frost_staff",
        "hunters_tonic",
        "mana_draft",
        "moonlight_draught",
        "recall_scroll",
        "sunleaf_brew",
        "treant_staff",
        "void_elixir",
        "warding_salve",
    }
    recipe_outputs = {r.output_item for r in RECIPES}
    assert previously_dead.issubset(recipe_outputs)

    reachable: set[str] = {iid for iid, _ in STARTER_HOTBAR} | set(economy.SHOP_BUY_PRICES)
    for bdef in BLOCKS.values():
        if bdef.drop_item:
            reachable.add(bdef.drop_item)
        for drop_id, qty, prob in bdef.bonus_drops:
            if qty > 0 and prob > 0.0:
                reachable.add(drop_id)
    for entry in FISHING_LOOT_TABLE:
        reachable.add(entry.item_id)
    for edef in ENEMIES.values():
        for drop_id, qty, prob in edef.drops:
            if qty > 0 and prob > 0.0:
                reachable.add(drop_id)
    for rows in landmarks.BIOME_LOOT_TABLES.values():
        for loot_id, qty in rows:
            if qty > 0:
                reachable.add(loot_id)
    for ms in MILESTONES:
        if ms.bonus_item and ms.bonus_qty > 0:
            reachable.add(ms.bonus_item)

    changed = True
    while changed:
        changed = False
        for cdef in CROPS.values():
            if cdef.seed_item in reachable and cdef.harvest_item not in reachable:
                reachable.add(cdef.harvest_item)
                changed = True
        for rec in RECIPES:
            if rec.output_item not in reachable and all(ing in reachable for ing, _ in rec.ingredients):
                reachable.add(rec.output_item)
                changed = True

    assert set(ITEMS) - reachable == set()


# ---------------------------------------------------------------------------
# 4. IMP-F025: 특수 화살 6종 소비+보너스/상태이상 & 전투 폭탄 3종 투척+안전지대 차단
# ---------------------------------------------------------------------------


def test_t12_imp_f025_six_special_arrows_and_three_throwable_bombs() -> None:
    sim = _make_sim()
    wx, wy, wz = _find_wilderness_xz(sim)
    sim.player.pos = Vec3(float(wx) + 0.5, float(wy), float(wz) + 0.5)
    sim.player.facing_x = 0.0
    sim.player.facing_z = 1.0

    # 기준선: 특수 화살 없이 wood_bow 기본 사격 피해 측정
    sim.inventory.hotbar = [None] * HOTBAR_SIZE
    sim.inventory.backpack = [None] * INVENTORY_SIZE
    sim.inventory.hotbar[0] = ItemStack("wood_bow", 1)
    sim.player.active_hotbar = 0
    sim.player.attack_cooldown = 0.0
    mob_base = _spawn_mob(sim, "rock_golem", float(wx) + 0.5, float(wy), float(wz) + 5.5, entity_id="m_base")
    mob_base.hp = mob_base.max_hp = 500.0
    with patch.object(sim.rng, "random", return_value=0.99):
        bosses.perform_attack(sim, False, [])
        for _ in range(30):
            bosses.update_projectiles(sim, 0.05, [])
    base_dmg = 500.0 - mob_base.hp
    assert base_dmg > 0.0
    sim.monsters.clear()
    sim.projectiles.clear()

    # 6종 특수 화살 전수: 소비 + 보너스 피해 + 해당 상태이상 부여
    arrow_expected_status = {
        "iron_arrow": None,
        "silver_arrow": None,
        "frost_arrow": "chill",
        "fire_arrow": "burn",
        "venom_arrow": "poison",
        "crystal_arrow": None,
    }
    for aid, expected_st in arrow_expected_status.items():
        sim.inventory.hotbar = [None] * HOTBAR_SIZE
        sim.inventory.backpack = [None] * INVENTORY_SIZE
        sim.inventory.hotbar[0] = ItemStack("wood_bow", 1)
        sim.inventory.hotbar[1] = ItemStack(aid, 3)
        sim.player.active_hotbar = 0
        sim.player.attack_cooldown = 0.0
        sim.projectiles.clear()
        sim.monsters.clear()
        mob = _spawn_mob(sim, "rock_golem", float(wx) + 0.5, float(wy), float(wz) + 5.5, entity_id=f"m_{aid}")
        mob.hp = mob.max_hp = 500.0
        with patch.object(sim.rng, "random", return_value=0.0):
            bosses.perform_attack(sim, False, [])
            assert sim.inventory.count_item(aid) == 2, f"{aid} 미소모"
            for _ in range(30):
                bosses.update_projectiles(sim, 0.05, [])
        dmg = 500.0 - mob.hp
        assert dmg > base_dmg, f"{aid} 추가 피해 없음: {dmg} <= {base_dmg}"
        if expected_st is not None:
            assert expected_st in mob.status_effects, f"{aid} 상태이상 {expected_st} 미적용: {list(mob.status_effects)}"

    # 폭탄 3종: 야외 투척 AoE + 상태이상 + 소모 & 안전지대 차단(미소모)
    bomb_expected = {
        "frost_bomb": "freeze",
        "fire_bomb": "burn",
        "shock_orb": "stun",
    }
    for bid, exp_st in bomb_expected.items():
        sim.inventory.hotbar = [None] * HOTBAR_SIZE
        sim.inventory.backpack = [None] * INVENTORY_SIZE
        sim.inventory.hotbar[0] = ItemStack(bid, 2)
        sim.player.active_hotbar = 0
        sim.player.pos = Vec3(float(wx) + 0.5, float(wy), float(wz) + 0.5)
        sim.player.facing_x = 0.0
        sim.player.facing_z = 1.0
        sim.player.stamina = sim.effective_max_stamina()
        sim.monsters.clear()
        mob = _spawn_mob(sim, "rock_golem", float(wx) + 0.5, float(wy), float(wz) + 4.0, entity_id=f"mb_{bid}")
        mob.hp = mob.max_hp = 500.0
        res = lifestyle.use_consumable(sim, [])
        assert res.ok, f"{bid} 투척 실패: {res}"
        assert sim.inventory.count_item(bid) == 1
        assert mob.hp < 500.0
        assert exp_st in mob.status_effects, f"{bid} 상태이상 {exp_st} 누락: {list(mob.status_effects)}"

        # 안전지대 내부 투척 시 차단 + 미소모
        sc = sim.world.settlement_plan.settlements[0]
        sy = int(sim.world.get_surface_y(sc.center_x, sc.center_z))
        sim.player.pos = Vec3(float(sc.center_x) + 0.5, float(sy), float(sc.center_z) + 0.5)
        before_cnt = sim.inventory.count_item(bid)
        res_safe = lifestyle.use_consumable(sim, [])
        assert not res_safe.ok
        assert sim.inventory.count_item(bid) == before_cnt


# ---------------------------------------------------------------------------
# 5. IMP-F026: 원거리 투사체 hunters_mark(+30%) · berserk_roar(+12% 흡혈) · arrow_volley 관통 · shadow_step 치명타
# ---------------------------------------------------------------------------


def test_t12_imp_f026_ranged_synergies_mark_berserk_pierce_and_crit() -> None:
    sim = _make_sim()
    wx, wy, wz = _find_wilderness_xz(sim)
    sim.player.pos = Vec3(float(wx) + 0.5, float(wy), float(wz) + 0.5)
    sim.player.facing_x = 0.0
    sim.player.facing_z = 1.0
    sim.player.unlocked_skills.update({"hunters_mark", "berserk_roar", "arrow_volley", "shadow_step"})

    def _shoot_once(weapon_id: str, *, mark: bool = False, skill_id: str | None = None) -> float:
        sim.monsters.clear()
        sim.projectiles.clear()
        sim.inventory.hotbar = [ItemStack(weapon_id, 1)] + [None] * (HOTBAR_SIZE - 1)
        sim.inventory.backpack = [None] * INVENTORY_SIZE
        sim.player.active_hotbar = 0
        sim.player.attack_cooldown = 0.0
        sim.player.stamina = sim.effective_max_stamina()
        sim.player.skill_cooldowns.clear()
        sim._guaranteed_crit_timer = 0.0
        sim._hunters_mark_target_id = None
        sim._hunters_mark_timer = 0.0
        mob = _spawn_mob(sim, "rock_golem", float(wx) + 0.5, float(wy), float(wz) + 5.5, entity_id="m_syn")
        mob.hp = mob.max_hp = 1000.0
        if mark:
            assert combat.execute_skill(sim, "hunters_mark", [])
            sim.player.stamina = sim.effective_max_stamina()
            sim.player.skill_cooldowns.clear()
        with patch.object(sim.rng, "random", return_value=0.99):
            if skill_id:
                assert combat.execute_skill(sim, skill_id, [])
            else:
                bosses.perform_attack(sim, False, [])
            for _ in range(40):
                bosses.update_projectiles(sim, 0.05, [])
        return 1000.0 - mob.hp

    # hunters_mark (+30%) on bow, staff, arrow_volley
    for w_id, sk_id in (("wood_bow", None), ("amber_staff", None), ("wood_bow", "arrow_volley")):
        d0 = _shoot_once(w_id, mark=False, skill_id=sk_id)
        d1 = _shoot_once(w_id, mark=True, skill_id=sk_id)
        assert d0 > 0.0
        assert d1 >= d0 * 1.25, f"hunters_mark 미적용({w_id}/{sk_id}): {d0} -> {d1}"

    # berserk_roar (+12% 흡혈) on real bow hit
    sim.monsters.clear()
    sim.projectiles.clear()
    sim.inventory.hotbar = [ItemStack("wood_bow", 1)] + [None] * (HOTBAR_SIZE - 1)
    sim.player.active_hotbar = 0
    sim.player.hp = 50.0
    sim.player.stamina = sim.effective_max_stamina()
    sim.player.skill_cooldowns.clear()
    sim.player.attack_cooldown = 0.0
    assert combat.execute_skill(sim, "berserk_roar", [])
    mob_ls = _spawn_mob(sim, "rock_golem", float(wx) + 0.5, float(wy), float(wz) + 5.5, entity_id="m_ls")
    mob_ls.hp = mob_ls.max_hp = 500.0
    bosses.perform_attack(sim, False, [])
    for _ in range(30):
        bosses.update_projectiles(sim, 0.05, [])
    assert mob_ls.hp < 500.0
    assert sim.player.hp > 50.0, "berserk_roar 활 적중 흡혈 미발동"

    # arrow_volley 일렬 2체 관통 + shadow_step 확정 치명타 소모
    sim.monsters.clear()
    sim.projectiles.clear()
    sim.player.skill_cooldowns.clear()
    sim.player.stamina = sim.effective_max_stamina()
    sim._berserk_lifesteal_timer = 0.0
    sim._guaranteed_crit_timer = 4.0
    m_front = _spawn_mob(sim, "rock_golem", float(wx) + 0.5, float(wy), float(wz) + 5.0, entity_id="m_front")
    m_back = _spawn_mob(sim, "rock_golem", float(wx) + 0.5, float(wy), float(wz) + 8.0, entity_id="m_back")
    m_front.hp = m_front.max_hp = 500.0
    m_back.hp = m_back.max_hp = 500.0
    assert combat.execute_skill(sim, "arrow_volley", [])
    assert sim._guaranteed_crit_timer == 0.0, "shadow_step 확정 치명타 미소모"
    assert any(pr.piercing and pr.is_crit for pr in sim.projectiles)
    for _ in range(50):
        bosses.update_projectiles(sim, 0.05, [])
    assert m_front.hp < 500.0 and m_back.hp < 500.0, f"arrow_volley 2체 관통 실패: front={m_front.hp}, back={m_back.hp}"


# ---------------------------------------------------------------------------
# 6. DBG-F038: 안전지대 경계 너머 근접 · 7공격스킬 · 지팡이 스플래시 전면 차단
# ---------------------------------------------------------------------------


def test_t12_dbg_f038_safe_zone_border_blocks_debuffs_lifesteal_and_aoe() -> None:
    sim = _make_sim()
    sc = sim.world.settlement_plan.settlements[0]
    r_safe = float(sc.safe_radius)
    bx = int(sc.center_x)
    bz = int(math.floor(sc.center_z + r_safe))
    for dcx in range(-2, 3):
        for dcz in range(-2, 3):
            sim.world.ensure_chunk((bx // 16) + dcx, (bz // 16) + dcz)
    y = 22
    for x in range(bx - 10, bx + 11):
        for z in range(bz - 10, bz + 11):
            sim.world.set_block(x, y - 1, z, BlockId.GRASS, record_delta=False)
            for yy in range(y, y + 6):
                sim.world.set_block(x, yy, z, BlockId.AIR, record_delta=False)

    out_z = float(sc.center_z) + r_safe + 1.0
    in_z = float(sc.center_z) + r_safe - 1.0
    assert not sim.world.settlement_plan.is_in_safe_zone(float(bx), out_z)
    assert sim.world.settlement_plan.is_in_safe_zone(float(bx), in_z)

    sim.player.pos = Vec3(float(bx), float(y), out_z)
    sim.player.facing_x = 0.0
    sim.player.facing_z = -1.0  # 안전지대 안쪽 방향
    sim.inventory.hotbar = [ItemStack("obsidian_sword", 1)] + [None] * (HOTBAR_SIZE - 1)
    sim.inventory.equipment["weapon"] = ItemStack("obsidian_sword", 1)
    sim.inventory.equipment["cloak"] = ItemStack("vampire_cloak", 1)
    sim.player.active_hotbar = 0
    sim.player.unlocked_skills.update(SKILLS.keys())

    mob_in = _spawn_mob(sim, "rock_golem", float(bx), float(y), in_z, entity_id="m_inside_safe")
    mob_in.hp = mob_in.max_hp = 400.0

    # 근접 스윙 5회: 피해 0, 상태이상 0, 흡혈 0
    sim.player.hp = 50.0
    for _ in range(5):
        sim.player.attack_cooldown = 0.0
        bosses.perform_attack(sim, False, [])
    assert mob_in.hp == 400.0
    assert mob_in.status_effects == {}
    assert sim.player.hp == 50.0

    # 7개 공격 스킬 전수: 피해 0, 상태이상 0, 흡혈 0, 돌진/장판 안전지대 진입 차단
    off_skills = (
        "whirlwind",
        "ground_slam",
        "piercing_lunge",
        "shield_bash",
        "venom_rain",
        "frost_nova",
        "meteor_strike",
    )
    for sk in off_skills:
        sim.player.pos = Vec3(float(bx), float(y), out_z)
        sim.player.facing_x = 0.0
        sim.player.facing_z = -1.0
        sim.player.hp = 50.0
        sim.player.stamina = sim.effective_max_stamina()
        sim.player.skill_cooldowns.clear()
        sim._hazard_zones.clear()
        mob_in.hp = 400.0
        mob_in.status_effects.clear()
        res = combat.execute_skill(sim, sk, [])
        if sk in ("venom_rain", "meteor_strike"):
            assert res is False, f"{sk}가 안전지대 착탄을 허용함"
        if sk == "piercing_lunge":
            assert not sim.world.settlement_plan.is_in_safe_zone(sim.player.pos.x, sim.player.pos.z)
        bosses.update_hazard_zones(sim, 1.0, [])
        assert mob_in.hp == 400.0, f"{sk} 안전지대 몹 피해 발생"
        assert mob_in.status_effects == {}, f"{sk} 안전지대 몹 상태이상 주입: {mob_in.status_effects}"
        assert sim.player.hp == 50.0, f"{sk} 안전지대 공짜 흡혈 발생: {sim.player.hp}"

    # 지팡이 스플래시: 외부 몹 적중 시 경계 너머 내부 몹에 피해/상태이상 0
    sim.inventory.hotbar[0] = ItemStack("frost_staff", 1)
    sim.player.pos = Vec3(float(bx), float(y), out_z + 2.5)
    sim.player.facing_x = 0.0
    sim.player.facing_z = -1.0
    sim.player.hp = 50.0
    sim.player.attack_cooldown = 0.0
    mob_out = _spawn_mob(sim, "rock_golem", float(bx), float(y), out_z + 0.2, entity_id="m_outside")
    mob_out.hp = mob_out.max_hp = 400.0
    mob_in.hp = 400.0
    mob_in.status_effects.clear()
    bosses.perform_attack(sim, False, [])
    for _ in range(30):
        bosses.update_projectiles(sim, 0.05, [])
    assert mob_out.hp < 400.0
    assert mob_in.hp == 400.0
    assert mob_in.status_effects == {}


# ---------------------------------------------------------------------------
# 7. DBG-F039: 치사 DoT 동일 틱 즉시 사망 & DEAD 상태 직접 API 거부
# ---------------------------------------------------------------------------


def test_t12_dbg_f039_lethal_dot_immediate_death_and_dead_guards() -> None:
    sim = _make_sim()
    wx, wy, wz = _find_wilderness_xz(sim)

    def _reset_live(s: SimulationEngine) -> None:
        s.mode = GameMode.PLAYING
        s.player.pos = Vec3(float(wx) + 0.5, float(wy), float(wz) + 0.5)
        s.player.vel = Vec3(0.0, 0.0, 0.0)
        s.player.hp = 0.2
        s.player.stamina = s.effective_max_stamina()
        s.player.hunger = 100.0
        s.player.status_effects.clear()
        s.player.skill_cooldowns.clear()
        s.player.attack_cooldown = 0.0
        s.monsters.clear()
        s.projectiles.clear()
        s.structures.clear()

    for dot_id in ("burn", "bleed", "poison"):
        # (a) 치사 DoT + 동일 틱 vital_surge
        _reset_live(sim)
        sim.player.unlocked_skills.add("vital_surge")
        sim.player.equipped_skills = ["vital_surge", None, None, None]
        status.apply_status(sim.player, dot_id, 5.0, power=50.0)
        evs = sim.step(0.05, InputState(skill_1_pressed=True))
        assert sim.mode == GameMode.DEAD, f"{dot_id}+vital_surge 부활 발생 (hp={sim.player.hp})"
        assert sim.player.hp == 0.0
        assert any(e.kind == EventKind.PLAYER_DEAD for e in evs)

        # (b) 치사 DoT + 동일 틱 hp_potion
        _reset_live(sim)
        sim.inventory.hotbar = [ItemStack("hp_potion", 3)] + [None] * (HOTBAR_SIZE - 1)
        sim.inventory.backpack = [None] * INVENTORY_SIZE
        sim.player.active_hotbar = 0
        status.apply_status(sim.player, dot_id, 5.0, power=50.0)
        evs2 = sim.step(0.05, InputState(secondary_pressed=True))
        assert sim.mode == GameMode.DEAD
        assert sim.player.hp == 0.0
        assert sim.inventory.count_item("hp_potion") == 3
        assert any(e.kind == EventKind.PLAYER_DEAD for e in evs2)

        # (c) 치사 DoT + 동일 틱 모닥불 상호작용
        _reset_live(sim)
        sim.structures[(wx + 1, wy, wz)] = StructureInstance("cf1", "campfire", wx + 1, wy, wz, activated=False)
        status.apply_status(sim.player, dot_id, 5.0, power=50.0)
        evs3 = sim.step(0.05, InputState(interact_pressed=True))
        assert sim.mode == GameMode.DEAD
        assert sim.player.hp == 0.0
        assert any(e.kind == EventKind.PLAYER_DEAD for e in evs3)

    # DEAD 직접 호출 전량 거부
    sim.mode = GameMode.DEAD
    sim.player.hp = 0.0
    sim.player.unlocked_skills.add("vital_surge")
    sim.inventory.hotbar = [ItemStack("hp_potion", 2)] + [None] * (HOTBAR_SIZE - 1)
    sim.inventory.backpack = [None] * INVENTORY_SIZE
    sim.player.attack_cooldown = 0.0
    assert combat.execute_skill(sim, "vital_surge", []) is False
    assert sim.player.hp == 0.0
    sim.player.active_hotbar = 0
    res_pot = lifestyle.use_consumable(sim, [])
    assert not res_pot.ok
    assert sim.player.hp == 0.0
    assert sim.inventory.count_item("hp_potion") == 2
    bosses.perform_attack(sim, False, [])
    assert sim.player.attack_cooldown == 0.0


# ---------------------------------------------------------------------------
# 8. DBG-F040: grappling_hook 4블록 석벽 LOS 및 공허 구덩이 차단
# ---------------------------------------------------------------------------


def test_t12_dbg_f040_grappling_hook_wall_los_and_void_pit_block() -> None:
    sim = _make_sim()
    wx, wy, wz = _find_wilderness_xz(sim)
    sim.player.unlocked_skills.add("grappling_hook")

    # (a) 4블록 높이 고체 STONE 벽 너머 몹 견인 차단
    for z in range(wz - 3, wz + 4):
        for y in range(wy, wy + 4):
            sim.world.set_block(wx + 3, y, z, BlockId.STONE, record_delta=False)
            sim.world.set_block(wx + 4, y, z, BlockId.STONE, record_delta=False)
    sim.player.pos = Vec3(float(wx) + 0.5, float(wy), float(wz) + 0.5)
    sim.player.facing_x = 1.0
    sim.player.facing_z = 0.0
    sim.player.stamina = sim.effective_max_stamina()
    mob_w = _spawn_mob(sim, "rock_golem", float(wx) + 6.5, float(wy), float(wz) + 0.5, entity_id="m_wall")
    combat.execute_skill(sim, "grappling_hook", [])
    assert mob_w.pos.x >= float(wx) + 5.0, f"석벽 관통 텔레포트 발생: x={mob_w.pos.x}"

    # (b) 공허 구덩이 위 몹 견인 차단
    sim.monsters.clear()
    sim.player.skill_cooldowns.clear()
    for x in range(wx + 1, wx + 6):
        for z in range(wz - 3, wz + 4):
            for y in range(0, wy + 4):
                sim.world.set_block(x, y, z, BlockId.AIR, record_delta=False)
    sim.player.pos = Vec3(float(wx) + 0.5, float(wy), float(wz) + 0.5)
    sim.player.facing_x = 1.0
    sim.player.facing_z = 0.0
    sim.player.stamina = sim.effective_max_stamina()
    mob_v = _spawn_mob(sim, "rock_golem", float(wx) + 6.5, float(wy), float(wz) + 0.5, entity_id="m_void")
    combat.execute_skill(sim, "grappling_hook", [])
    assert mob_v.pos.x >= float(wx) + 6.0, f"공허 구덩이 위로 텔레포트 발생: x={mob_v.pos.x}"


# ---------------------------------------------------------------------------
# 9. DBG-F041: 원거리 적/보스 8/8종 투사체 on_hit_status 전파 (안전지대 0%)
# ---------------------------------------------------------------------------


def test_t12_dbg_f041_all_8_ranged_enemies_propagate_on_hit_status() -> None:
    ranged_status_enemies = [
        eid
        for eid, edef in ENEMIES.items()
        if edef.is_ranged and edef.on_hit_status is not None
    ]
    assert len(ranged_status_enemies) == 8

    sim = _make_sim()
    wx, wy, wz = _find_wilderness_xz(sim)
    sc = sim.world.settlement_plan.settlements[0]
    sy_safe = int(sim.world.get_surface_y(sc.center_x, sc.center_z))

    for eid in ranged_status_enemies:
        edef = ENEMIES[eid]
        assert edef.on_hit_status is not None
        sim.monsters.clear()
        sim.projectiles.clear()
        sim.mode = GameMode.PLAYING
        sim.player.pos = Vec3(float(wx) + 0.5, float(wy), float(wz) + 0.5)
        sim.player.hp = sim.effective_max_hp()
        sim.player.hit_inv_timer = 0.0
        sim.player.status_effects.clear()
        mob = _spawn_mob(sim, eid, float(wx) + 0.5, float(wy), float(wz) + 6.5, entity_id=f"r_{eid}")
        mob.attack_cooldown = 0.0
        mob.ai_state = "chase"

        with patch.object(sim.rng, "random", return_value=0.0):
            bosses.update_monsters(sim, 0.05, [])
            enemy_projs = [pr for pr in sim.projectiles if pr.owner == "enemy"]
            assert enemy_projs, f"{eid} 투사체 미발사"
            assert any(pr.on_hit_status == edef.on_hit_status for pr in enemy_projs), f"{eid} on_hit_status 미전파"
            for _ in range(40):
                bosses.update_projectiles(sim, 0.05, [])
        assert edef.on_hit_status in sim.player.status_effects, f"{eid} 투사체 적중 시 {edef.on_hit_status} 미부여"

        # 안전지대 내부 플레이어는 0% 피격/상태이상
        sim.monsters.clear()
        sim.projectiles.clear()
        sim.player.pos = Vec3(float(sc.center_x) + 0.5, float(sy_safe), float(sc.center_z) + 0.5)
        sim.player.hp = sim.effective_max_hp()
        sim.player.status_effects.clear()
        sim.projectiles.append(
            ProjectileEntity(
                proj_id=f"ps_{eid}",
                owner="enemy",
                pos=Vec3(sim.player.pos.x, sim.player.pos.y + 0.8, sim.player.pos.z),
                vel=Vec3(0.0, 0.0, 0.1),
                damage=20,
                ttl=1.0,
                on_hit_status=edef.on_hit_status,
                on_hit_duration=4.0,
                on_hit_chance=1.0,
            )
        )
        with patch.object(sim.rng, "random", return_value=0.0):
            bosses.update_projectiles(sim, 0.05, [])
        assert sim.player.status_effects == {}, f"{eid} 안전지대 내부 상태이상 부여됨"


# ---------------------------------------------------------------------------
# 10. DBG-F042 + DBG-F051: 3페이즈 레어보스·다중 보스·호위 왕복 · 포탑 착탄 디버프 · 방패 클램프
# ---------------------------------------------------------------------------


def test_t12_dbg_f042_and_f051_phase3_multiboss_escorts_turrets_and_shield_clamp(tmp_path: Path) -> None:
    sim = _make_sim()
    wx, wy, wz = _find_wilderness_xz(sim)

    # (a) void_architect Phase 3 + goblin_warlord + forest_guardian + 살아있는 호위 부하 왕복
    va = _spawn_mob(sim, "void_architect", float(wx) + 2.0, float(wy), float(wz) + 2.0, entity_id="boss_va")
    va.boss_phase = 3
    gw = _spawn_mob(sim, "goblin_warlord", float(wx) + 4.0, float(wy), float(wz) + 4.0, entity_id="boss_gw")
    gw.boss_phase = 2
    fg = _spawn_mob(sim, "forest_guardian", float(wx) + 6.0, float(wy), float(wz) + 6.0, entity_id="boss_fg")
    fg.boss_phase = 2
    esc = _spawn_mob(sim, "goblin_archer", float(wx) + 4.5, float(wy), float(wz) + 5.0, entity_id="esc_1")
    esc.escort_leader_id = gw.entity_id

    store = SaveStore(tmp_path)
    save_res = store.save_world(sim.meta, persistence.export_snapshot(sim))
    assert save_res.ok, save_res
    loaded = store.load_world(sim.meta.slot_id)
    assert loaded is not None
    loaded_meta, loaded_snap = loaded
    assert loaded_snap is not None
    sim_re = SimulationEngine(loaded_meta, snapshot=loaded_snap)
    by_id = {m.enemy_id: m for m in sim_re.monsters}
    assert "void_architect" in by_id and by_id["void_architect"].boss_phase == 3
    assert "goblin_warlord" in by_id
    assert "forest_guardian" in by_id
    assert any(m.escort_leader_id == gw.entity_id for m in sim_re.monsters)

    # (b) 포탑(frost_turret/flame_turret) 디버프는 발사 틱 히트스캔이 아니라 착탄 시 적용
    for st_type, exp_st in (("frost_turret", "chill"), ("flame_turret", "burn")):
        sim_t = _make_sim()
        tx, ty, tz = _find_wilderness_xz(sim_t)
        sim_t.structures[(tx, ty, tz)] = StructureInstance(f"t_{st_type}", st_type, tx, ty, tz)
        mob_t = _spawn_mob(sim_t, "rock_golem", float(tx) + 8.0, float(ty), float(tz) + 0.5, entity_id=f"mt_{st_type}")
        mob_t.hp = mob_t.max_hp = 500.0
        defense.update_turrets(sim_t, 2.0, [])
        assert sim_t.projectiles, f"{st_type} 투사체 미생성"
        assert sim_t.projectiles[0].source_is_turret is True
        assert sim_t.projectiles[0].on_hit_status == exp_st
        assert exp_st not in mob_t.status_effects, f"{st_type} 발사 틱 즉시 히트스캔 디버프 발생"
        for _ in range(40):
            bosses.update_projectiles(sim_t, 0.05, [])
        assert exp_st in mob_t.status_effects, f"{st_type} 착탄 후 {exp_st} 미적용"

    # (c) 방어구 해제 시 on_equipment_changed()가 활성 shield를 새 effective_max_hp*0.50으로 클램프
    sim_sh = _make_sim()
    sim_sh.inventory.equipment["body"] = ItemStack("aether_armor", 1)
    sim_sh.inventory.equipment["head"] = ItemStack("aether_helm", 1)
    sim_sh.inventory.equipment["boots"] = ItemStack("aether_boots", 1)
    high_cap = sim_sh.effective_max_hp() * 0.50
    status.apply_status(sim_sh.player, "shield", 15.0, power=high_cap, max_hp=sim_sh.effective_max_hp())
    assert float(sim_sh.player.status_effects["shield"]["power"]) == pytest.approx(high_cap)
    sim_sh.inventory.equipment["body"] = None
    sim_sh.inventory.equipment["head"] = None
    sim_sh.inventory.equipment["boots"] = None
    sim_sh.on_equipment_changed()
    low_cap = sim_sh.effective_max_hp() * 0.50
    assert low_cap < high_cap
    assert float(sim_sh.player.status_effects["shield"]["power"]) <= low_cap + 1e-6


# ---------------------------------------------------------------------------
# 11. DBG-F043: 40블록 & seed=4242 49청크 bad_winding == 0
# ---------------------------------------------------------------------------


def _count_bad_winding(buf) -> int:
    verts = buf.vertices
    norms = buf.normals
    tris = buf.triangles
    bad = 0
    for tri in tris:
        i0, i1, i2 = tri
        v0, v1, v2 = verts[i0], verts[i1], verts[i2]
        n = norms[i0]
        ax, ay, az = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
        bx, by, bz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
        cx = ay * bz - az * by
        cy = az * bx - ax * bz
        cz = ax * by - ay * bx
        dot = cx * n[0] + cy * n[1] + cz * n[2]
        # Panda3D y-up-left 불변식: (v1-v0)x(v2-v0)·n < 0
        if dot >= 0.0:
            bad += 1
    return bad


def test_t12_dbg_f043_all_40_blocks_and_49_chunks_zero_bad_winding() -> None:
    sim = _make_sim(seed=4242)
    sim.world.ensure_chunk(10, 10)
    bx0, bz0 = 10 * 16, 10 * 16
    for x in range(bx0, bx0 + 16):
        for z in range(bz0, bz0 + 16):
            for y in range(20, 32):
                sim.world.set_block(x, y, z, BlockId.AIR, record_delta=False)
    for idx, bid in enumerate(BlockId):
        if bid == BlockId.AIR:
            continue
        gx = bx0 + 1 + (idx % 7) * 2
        gz = bz0 + 1 + (idx // 7) * 2
        sim.world.set_block(gx, 24, gz, bid, record_delta=False)
    bufs = mesher.build_chunk_mesh(sim.world, 10, 10)
    assert _count_bad_winding(bufs.solid) == 0
    assert _count_bad_winding(bufs.water) == 0

    total_solid_bad = 0
    total_water_bad = 0
    for cx in range(-3, 4):
        for cz in range(-3, 4):
            sim.world.ensure_chunk(cx, cz)
    for cx in range(-3, 4):
        for cz in range(-3, 4):
            cb = mesher.build_chunk_mesh(sim.world, cx, cz)
            total_solid_bad += _count_bad_winding(cb.solid)
            total_water_bad += _count_bad_winding(cb.water)
    assert total_solid_bad == 0
    assert total_water_bad == 0


# ---------------------------------------------------------------------------
# 12. DBG-F044: 6종 작물 미성숙(stage=0) 채굴 시 고유 seed_item 반환
# ---------------------------------------------------------------------------


def test_t12_dbg_f044_all_6_crops_immature_mine_returns_own_seed() -> None:
    assert len(CROPS) == 6
    sim = _make_sim()
    wx, wy, wz = _find_wilderness_xz(sim)
    for idx, (cid, cdef) in enumerate(CROPS.items()):
        sim.drops.clear()
        cpos = (wx + 1 + idx, wy, wz)
        sim.world.set_block(cpos[0], wy - 1, cpos[2], BlockId.DIRT, record_delta=False)
        sim.crops[cpos] = CropState(crop_id=cid, x=cpos[0], y=cpos[1], z=cpos[2], stage=0, growth=0.0)
        sim._mine_block(5.0, cpos, 10.0, "pickaxe", [])
        dropped = [(d.item_id, d.quantity) for d in sim.drops]
        assert dropped == [(cdef.seed_item, 1)], f"{cid} 미성숙 채굴 시 {cdef.seed_item} 미반환: {dropped}"


# ---------------------------------------------------------------------------
# 13. DBG-F045 + DBG-F046: 380/380 가방·상점 필터 분할 & 검색창 포커스 핫키 차단
# ---------------------------------------------------------------------------


def test_t12_dbg_f045_and_f046_filter_partition_and_search_hotkey_guard() -> None:
    with load_with_render_stubs(["voxel_frontier.render.hud", "voxel_frontier.app"]) as (mods, _env):
        hud_mod = mods["voxel_frontier.render.hud"]
        app_mod = mods["voxel_frontier.app"]

        buckets: dict[str, list[str]] = {"gear": [], "resource": [], "consumable": []}
        for iid, idef in ITEMS.items():
            cat = inventory.classify_item_category(idef)
            assert cat in buckets
            buckets[cat].append(iid)
            matches = [c for c in ("gear", "resource", "consumable") if hud_mod._item_matches_filter(iid, c)]
            assert matches == [cat], f"{iid}: HUD filter={matches} vs inventory={cat}"
            assert inventory._item_matches_filter(idef, cat) is True
            if cat == "resource":
                assert inventory._item_matches_filter(idef, "material") is True
                assert hud_mod._item_matches_filter(iid, "material") is True
        assert len(buckets["gear"]) == 120
        assert len(buckets["resource"]) == 146
        assert len(buckets["consumable"]) == 114
        assert sum(len(v) for v in buckets.values()) == 380

        potions = [iid for iid, idef in ITEMS.items() if idef.kind == "potion"]
        assert len(potions) == 32
        assert all(hud_mod._item_matches_filter(pid, "consumable") for pid in potions)
        consumable_kind = [iid for iid, idef in ITEMS.items() if idef.kind == "consumable"]
        assert len(consumable_kind) == 24
        assert all(hud_mod._item_matches_filter(cid, "consumable") for cid in consumable_kind)

        sim = _make_sim()
        sim.inventory.backpack = [None] * INVENTORY_SIZE
        sim.inventory.backpack[0] = ItemStack("wood_log", 5)
        sim.inventory.backpack[1] = ItemStack("tome_shield_bash", 1)
        sim.inventory.backpack[2] = ItemStack("hp_potion", 2)
        sim.inventory.sort_backpack()
        ids_sorted = [s.item_id for s in sim.inventory.backpack if s is not None]
        assert ids_sorted.index("tome_shield_bash") < ids_sorted.index("wood_log")
        assert ids_sorted.index("hp_potion") < ids_sorted.index("wood_log")

        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim
        app.mode = GameMode.INVENTORY
        app.hud = _make_hud(hud_mod)
        app.audio = SimpleNamespace(play=lambda *a, **kw: None)
        app._pending_events = []
        app.hud.show_inventory(sim)
        sf = app.hud._craft_search_field
        assert sf is not None
        sf.active = True
        sf.text = "iron"

        closed_called: list[bool] = []
        skills_called: list[bool] = []
        app.resume_playing = lambda: closed_called.append(True)
        app.toggle_inventory = lambda: closed_called.append(True)
        app.open_skills_modal = lambda: skills_called.append(True)

        for key in ("i", "k", "e", "1"):
            app._on_input(key)
        assert app.mode == GameMode.INVENTORY
        assert not closed_called and not skills_called

        app._on_input("enter")
        assert app.hud._craft_search_query == "iron"

        sf2 = app.hud._craft_search_field
        assert sf2 is not None
        sf2.active = True
        app._on_input("escape")
        assert closed_called == [True]
        assert sf2.active is False


# ---------------------------------------------------------------------------
# 14. DBG-F047 + DBG-F053 + SEC-F009 + SEC-F011: 엄격 __slots__ Panda3D + SHA 캐시 + Fail-Closed
# ---------------------------------------------------------------------------


class _StrictPandaNodePath:
    """실제 C++ Panda3D NodePath처럼 .color/.position 속성이 없는 __slots__ 스텁."""

    __slots__ = ("pos_calls", "color_calls", "copy_count", "remove_calls", "parent", "tex", "scale", "hpr")

    def __init__(self) -> None:
        self.pos_calls: list[tuple[float, float, float]] = []
        self.color_calls: list[tuple[float, float, float, float]] = []
        self.copy_count: int = 0
        self.remove_calls: int = 0
        self.parent = None
        self.tex = None
        self.scale = (1.0, 1.0, 1.0)
        self.hpr = (0.0, 0.0, 0.0)

    def setPos(self, x: float, y: float, z: float) -> None:
        self.pos_calls.append((x, y, z))

    def setColorScale(self, r: float, g: float, b: float, a: float) -> None:
        self.color_calls.append((r, g, b, a))

    def setScale(self, *args) -> None:
        self.scale = args

    def setHpr(self, *args) -> None:
        self.hpr = args

    def setTexture(self, tex, prio: int = 1) -> None:
        self.tex = tex

    def reparentTo(self, parent) -> None:
        self.parent = parent

    def copyTo(self, parent) -> _StrictPandaNodePath:
        self.copy_count += 1
        clone = _StrictPandaNodePath()
        clone.parent = parent
        return clone

    def removeNode(self) -> None:
        self.remove_calls += 1


class _StrictPandaActor(_StrictPandaNodePath):
    """리깅 Actor 스텁(__slots__ 고정, dead attr 주입 방지)."""

    __slots__ = ("anims", "looped", "played", "cleaned")

    def __init__(self, anims: list[str] | None = None) -> None:
        super().__init__()
        self.anims = list(anims or ["Idle", "Walk", "Attack"])
        self.looped: list[str] = []
        self.played: list[str] = []
        self.cleaned: int = 0

    def getAnimNames(self) -> list[str]:
        return list(self.anims)

    def loop(self, name: str) -> None:
        self.looped.append(name)

    def play(self, name: str) -> None:
        self.played.append(name)

    def cleanup(self) -> None:
        self.cleaned += 1


def test_t12_dbg_f047_f053_sec_f009_f011_glb_strict_panda_cache_and_fail_closed(tmp_path: Path) -> None:
    model_loader.reset_model_loader_cache()
    glb_bytes = _build_simple_glb(
        [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.75, 0.0)],
        [0, 1, 2],
    )
    glb_rel = "monster/slime/model.glb"
    glb_path = tmp_path / glb_rel
    glb_path.parent.mkdir(parents=True, exist_ok=True)
    glb_path.write_bytes(glb_bytes)
    good_sha = hashlib.sha256(glb_bytes).hexdigest()

    # SEC-F009: 누락 / null / 빈문자열 / 오형식 sha256 모두 Fail-Closed
    for bad_sha in ("__OMIT__", None, "", "deadbeef", "g" * 64):
        entry = {"role": "monster", "id": "slime", "glb": glb_rel, "height": 1.2}
        if bad_sha != "__OMIT__":
            entry["sha256"] = bad_sha
        (tmp_path / "registry.json").write_text(
            json.dumps({"schema_version": 1, "models": {"monster:slime": entry}}),
            encoding="utf-8",
        )
        model_loader.reset_model_loader_cache()
        _, errs = model_loader.validate_model_registry(models_dir=tmp_path)
        assert errs, f"bad sha256={bad_sha!r} 통과됨"
        assert model_loader.try_build_glb_rig("monster", "slime", models_dir=tmp_path) is None

    # SEC-F011 + Info #6: 악의적 height (10**400, NaN, Inf, bool, <=0, >100) 및 schema_version: true 거부
    for bad_h in (10**400, float("nan"), float("inf"), -1.0, 0.0, 100.5, True, "1.5"):
        raw = (
            f'{{"schema_version":1,"models":{{"monster:slime":{{"role":"monster","id":"slime",'
            f'"glb":"{glb_rel}","sha256":"{good_sha}","height":{bad_h if isinstance(bad_h, int) and not isinstance(bad_h, bool) else json.dumps(bad_h, allow_nan=True)}}}}}}}'
        )
        (tmp_path / "registry.json").write_text(raw, encoding="utf-8")
        model_loader.reset_model_loader_cache()
        _, errs = model_loader.validate_model_registry(models_dir=tmp_path)
        assert errs, f"bad height={bad_h!r} 통과됨"
        assert model_loader.try_build_glb_rig("monster", "slime", models_dir=tmp_path) is None

    (tmp_path / "registry.json").write_text(
        json.dumps({"schema_version": True, "models": {}}),
        encoding="utf-8",
    )
    model_loader.reset_model_loader_cache()
    _, errs_sv = model_loader.validate_model_registry(models_dir=tmp_path)
    assert errs_sv, "schema_version: true 통과됨"

    # DBG-F053: 5회 스폰 시 디스크 SHA 해시 1회, loadModel 1회, copyTo 5회 + root is actor removeNode 1회
    (tmp_path / "registry.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "models": {
                    "monster:slime": {
                        "role": "monster",
                        "id": "slime",
                        "glb": glb_rel,
                        "sha256": good_sha,
                        "height": 1.2,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    model_loader.reset_model_loader_cache()
    template = _StrictPandaNodePath()
    load_calls = 0
    hash_calls = 0
    real_sha = model_loader._sha256_file

    def _counting_sha(p: Path) -> str:
        nonlocal hash_calls
        hash_calls += 1
        return real_sha(p)

    def _counting_load_model(_fn):
        nonlocal load_calls
        load_calls += 1
        return template

    fake_p3d_core = SimpleNamespace(Filename=SimpleNamespace(fromOsSpecific=lambda s: s))
    fake_ursina = SimpleNamespace(application=SimpleNamespace(base=SimpleNamespace(loader=SimpleNamespace(loadModel=_counting_load_model))))
    with (
        patch.dict(sys.modules, {"panda3d.core": fake_p3d_core, "ursina": fake_ursina}),
        patch.object(model_loader, "_sha256_file", side_effect=_counting_sha),
    ):
        rigs = [model_loader.try_build_glb_rig("monster", "slime", parent=object(), models_dir=tmp_path) for _ in range(5)]
    assert all(r is not None for r in rigs)
    assert hash_calls == 1
    assert load_calls == 1
    assert template.copy_count == 5

    actor_same = _StrictPandaActor()
    h_same = model_loader.GlbRigHandle("monster", "slime", root=actor_same, actor=actor_same, texture_applied=True)
    h_same.destroy()
    assert actor_same.remove_calls == 1
    assert actor_same.cleaned == 1

    # DBG-F047: 엄격 __slots__ Panda3D NodePath/Actor에서 EntityRenderer.sync() 20틱 무크래시 + setPos/setColorScale 호출
    with load_with_render_stubs(["voxel_frontier.render.entity_renderer"]) as (mods, _env):
        er_mod = mods["voxel_frontier.render.entity_renderer"]
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        wx, wy, wz = _find_wilderness_xz(sim)
        sim.player.pos = Vec3(float(wx), float(wy), float(wz))
        m_static = _spawn_mob(sim, "slime", float(wx) + 3.0, float(wy), float(wz), entity_id="ms_1")
        _spawn_mob(sim, "goblin_warlord", float(wx) + 5.0, float(wy), float(wz), entity_id="ma_1")
        sim.npcs["npc_glb_1"] = NpcEntity("npc_glb_1", "start_city", "shopkeeper", "label.npc_shopkeeper", Vec3(float(wx) + 2.0, float(wy), float(wz) + 2.0))

        created_nodes: dict[str, _StrictPandaNodePath] = {}

        def _fake_glb(role: str, eid: str, parent=None, **kw):
            key = f"{role}:{eid}"
            if eid == "slime":
                np = _StrictPandaNodePath()
                created_nodes[key] = np
                return model_loader.GlbRigHandle(role, eid, root=np, actor=None, texture_applied=True)
            act = _StrictPandaActor()
            created_nodes[key] = act
            return model_loader.GlbRigHandle(role, eid, root=act, actor=act, clips={"idle": "Idle", "walk": "Walk"}, texture_applied=True)

        with patch.object(er_mod, "_try_build_glb_rig", side_effect=_fake_glb):
            for i in range(20):
                m_static.hurt_flash = 0.2 if i < 5 else 0.0
                er.sync(sim, 0.05, None, None)
        assert "monster:slime" in created_nodes
        assert "monster:goblin_warlord" in created_nodes
        assert created_nodes["monster:slime"].pos_calls
        assert created_nodes["monster:slime"].color_calls
        assert created_nodes["monster:slime"].color_calls[-1] == (1.0, 1.0, 1.0, 1.0)
        assert created_nodes["monster:goblin_warlord"].pos_calls


# ---------------------------------------------------------------------------
# 15. DBG-F048 + DBG-F049 + SEC-F010: tools/import_glb.py 평면 거부 · 스테이징 롤백 · NaN/Inf/OOB · OOM 폭탄
# ---------------------------------------------------------------------------


def test_t12_dbg_f048_f049_sec_f010_import_glb_hardening_and_rollback(tmp_path: Path) -> None:
    mod = _load_import_glb_module()
    models_root = tmp_path / "models"
    models_root.mkdir()
    reg_path = models_root / "registry.json"
    reg_path.write_text('{"schema_version": 1, "models": {}}', encoding="utf-8")

    # DBG-F048 (a): 평면 메쉬(raw_h < 1e-4) verify=False/True 모두 ValueError + 무오염
    flat_glb = tmp_path / "flat.glb"
    flat_glb.write_bytes(_build_simple_glb([(0.0, 5.0, 0.0), (1.0, 5.0, 0.0), (0.0, 5.0, 1.0)], [0, 1, 2]))
    for vflag in (False, True):
        with pytest.raises(ValueError):
            mod.convert_glb(
                flat_glb,
                role="player",
                target_id="flat_test",
                models_dir=models_root,
                backend="pure",
                verify=vflag,
            )
        assert json.loads(reg_path.read_text(encoding="utf-8")) == {"schema_version": 1, "models": {}}
        assert not (models_root / "player" / "flat_test").exists()

    # DBG-F048 (b): 정상 GLB라도 --verify 강제 실패 시 스테이징 롤백으로 registry/디렉터리 무오염
    valid_glb = tmp_path / "valid.glb"
    valid_glb.write_bytes(_build_simple_glb([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.75, 0.5)], [0, 1, 2]))
    with patch.object(mod, "verify_registered_model", side_effect=ValueError("forced verify failure")):
        with pytest.raises(ValueError, match="forced verify failure"):
            mod.convert_glb(
                valid_glb,
                role="player",
                target_id="rollback_test",
                models_dir=models_root,
                backend="pure",
                verify=True,
            )
    assert json.loads(reg_path.read_text(encoding="utf-8")) == {"schema_version": 1, "models": {}}
    assert not (models_root / "player" / "rollback_test").exists()

    # DBG-F049: NaN/Inf 정점·가중치·법선·UV 및 범위초과 인덱스 전부 ValueError
    bad_glbs = {
        "nan_pos": _build_simple_glb([(float("nan"), 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.5, 0.0)], [0, 1, 2]),
        "inf_nrm": _build_simple_glb(
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.5, 0.0)],
            [0, 1, 2],
            normals=[(float("inf"), 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)],
        ),
        "nan_uv": _build_simple_glb(
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.5, 0.0)],
            [0, 1, 2],
            uvs=[(float("nan"), 0.0), (1.0, 0.0), (0.0, 1.0)],
        ),
        "inf_weights": _build_simple_glb(
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.5, 0.0)],
            [0, 1, 2],
            weights=[(float("inf"), 0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0)],
            joints=[(0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0)],
        ),
        "oob_idx": _build_simple_glb([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.5, 0.0)], [0, 1, 50]),
    }
    for name, raw_b in bad_glbs.items():
        p = tmp_path / f"{name}.glb"
        p.write_bytes(raw_b)
        with pytest.raises(ValueError):
            mod.convert_glb(p, role="monster", target_id=name, models_dir=models_root, backend="pure", verify=True)

    # SEC-F010 (a): 240B bufferless OOM 폭탄 (count=10M / 200M) -> ValueError & < 1 MB RAM
    for huge_cnt in (10_000_000, 200_000_000):
        bomb_gltf = {
            "asset": {"version": "2.0"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
            "accessors": [{"componentType": 5126, "count": huge_cnt, "type": "VEC3"}],
        }
        bomb_path = tmp_path / f"oom_{huge_cnt}.glb"
        bomb_path.write_bytes(_pack_glb(bomb_gltf))
        tracemalloc.start()
        try:
            with pytest.raises(ValueError):
                mod.convert_glb(bomb_path, role="monster", target_id="oom", models_dir=models_root, backend="pure", verify=False)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert peak < 1_000_000, f"OOM 폭탄 메모리 초과: {peak} bytes"

    # SEC-F010 (b): images.bufferView=999, short WEIGHTS_0, 1500-depth 노드 트리, bool-as-int
    img_oob = tmp_path / "img_oob.glb"
    img_oob.write_bytes(
        _build_simple_glb(
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.5, 0.0)],
            [0, 1, 2],
            extra_gltf={"images": [{"bufferView": 999, "mimeType": "image/png"}]},
        )
    )
    with pytest.raises(ValueError):
        mod.convert_glb(img_oob, role="monster", target_id="img_oob", models_dir=models_root, backend="pure", verify=False)

    short_w = tmp_path / "short_w.glb"
    short_w.write_bytes(
        _build_simple_glb(
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.5, 0.0)],
            [0, 1, 2],
            weights=[(1.0, 0.0, 0.0, 0.0)],
            joints=[(0, 0, 0, 0)],
        )
    )
    with pytest.raises(ValueError):
        mod.convert_glb(short_w, role="monster", target_id="short_w", models_dir=models_root, backend="pure", verify=False)

    deep_nodes = [{"children": [i + 1]} for i in range(1499)] + [{"mesh": 0}]
    deep_glb = tmp_path / "deep.glb"
    deep_glb.write_bytes(
        _build_simple_glb(
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.5, 0.0)],
            [0, 1, 2],
            extra_gltf={"nodes": deep_nodes},
        )
    )
    with pytest.raises(ValueError):
        mod.convert_glb(deep_glb, role="monster", target_id="deep", models_dir=models_root, backend="pure", verify=False)

    bool_gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "buffers": [{"byteLength": 16}],
        "bufferViews": [{"buffer": 0, "byteOffset": True, "byteLength": 12}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 1, "type": "VEC3"}],
    }
    bool_glb = tmp_path / "bool_int.glb"
    bool_glb.write_bytes(_pack_glb(bool_gltf, b"\x00" * 16))
    with pytest.raises(ValueError):
        mod.convert_glb(bool_glb, role="monster", target_id="bool_int", models_dir=models_root, backend="pure", verify=False)


# ---------------------------------------------------------------------------
# 16. Minor IMP-F027 ~ IMP-F030: i18n/K/Shop, crystal_fishing_rod/poison/hazards, 툴팁/7[정보], pyproject
# ---------------------------------------------------------------------------


def test_t12_minor_imp_f027_to_f030_hud_fishing_hazards_and_packaging() -> None:
    table = load_i18n("ko")
    assert len(table) == 1280
    for _sid, sdef in STATUS_EFFECTS.items():
        assert sdef.name_key in table
        assert tr(sdef.name_key) != sdef.name_key
    assert "K" in table["label.controls_hint"] and "X" in table["label.controls_hint"]
    assert "K" in table["label.keybinds_body"] and "X" in table["label.keybinds_body"]
    assert "label.shop_empty_filter" in table

    # IMP-F028: poison SSoT 3.5 + crystal_fishing_rod(7.5/0.25) + venom_rain 4s 장판 + meteor_strike 0.6s 지연
    assert status.DEFAULT_STATUS_POWER[status.STATUS_POISON] == pytest.approx(STATUS_EFFECTS["poison"].dot_per_sec)
    assert status.DEFAULT_STATUS_POWER[status.STATUS_POISON] == pytest.approx(3.5)
    sim = _make_sim()
    sim.inventory.hotbar = [ItemStack("crystal_fishing_rod", 1)] + [None] * (HOTBAR_SIZE - 1)
    assert sim.inventory.equip_item("hotbar", 0)
    rod = sim.inventory.equipped_fishing_rod()
    assert rod is not None and rod.item_id == "crystal_fishing_rod"
    assert rod.attack_range == pytest.approx(7.5)
    assert sim.equipment_bonuses()["harvest_yield_bonus"] >= 0.25 - 1e-9

    wx, wy, wz = _find_wilderness_xz(sim)
    sim.player.pos = Vec3(float(wx) + 0.5, float(wy), float(wz) + 0.5)
    sim.player.facing_x = 0.0
    sim.player.facing_z = 1.0
    sim.player.unlocked_skills.update({"venom_rain", "meteor_strike"})
    sim.player.stamina = sim.effective_max_stamina()
    m_hz = _spawn_mob(sim, "rock_golem", float(wx) + 0.5, float(wy), float(wz) + 4.5, entity_id="m_hz")
    m_hz.hp = m_hz.max_hp = 500.0
    assert combat.execute_skill(sim, "meteor_strike", [])
    assert any(z["kind"] == "meteor_strike" for z in sim._hazard_zones)
    assert m_hz.hp == 500.0
    for _ in range(6):  # 0.30s < 0.60s
        bosses.update_hazard_zones(sim, 0.05, [])
    assert m_hz.hp == 500.0
    for _ in range(8):  # 누적 0.70s >= 0.60s -> 폭발
        bosses.update_hazard_zones(sim, 0.05, [])
    assert m_hz.hp < 500.0 and "burn" in m_hz.status_effects

    sim.player.skill_cooldowns.clear()
    sim.player.stamina = sim.effective_max_stamina()
    hp_before_vr = m_hz.hp
    assert combat.execute_skill(sim, "venom_rain", [])
    assert any(z["kind"] == "venom_rain" and z["remaining"] >= 3.9 for z in sim._hazard_zones)
    hp_after_cast = m_hz.hp
    assert hp_after_cast < hp_before_vr
    for _ in range(15):  # 0.75s >= 0.50s 틱 간격
        bosses.update_hazard_zones(sim, 0.05, [])
    assert m_hz.hp < hp_after_cast

    pyproject_text = (_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"data/models/*.json"' in pyproject_text or "'data/models/*.json'" in pyproject_text

    with load_with_render_stubs(["voxel_frontier.render.hud", "voxel_frontier.app"]) as (mods, _env):
        hud_mod = mods["voxel_frontier.render.hud"]
        app_mod = mods["voxel_frontier.app"]
        hud = _make_hud(hud_mod)
        # 7개 전 슬롯 장착 상태에서 7개 모두 [상세] 버튼 노출 확인
        sim.inventory.equipment["weapon"] = ItemStack("obsidian_sword", 1)
        sim.inventory.equipment["tool"] = ItemStack("crystal_fishing_rod", 1)
        sim.inventory.equipment["body"] = ItemStack("aether_armor", 1)
        sim.inventory.equipment["offhand"] = ItemStack("amber_grimoire", 1)
        sim.inventory.equipment["head"] = ItemStack("aether_helm", 1)
        sim.inventory.equipment["boots"] = ItemStack("aether_boots", 1)
        sim.inventory.equipment["accessory"] = ItemStack("amber_amulet", 1)
        hud.show_inventory(sim)
        info_btns = [
            b for b in _walk_nodes(hud.modal_root)
            if isinstance(b, hud_mod.Button) and str(getattr(b, "text", "")) == tr("btn.info")
        ]
        assert len(info_btns) >= 7, f"7슬롯 [상세] 버튼 부족: {len(info_btns)}"

        for iid, expected_token in (
            ("amber_amulet", "25"),
            ("vampire_cloak", "12"),
            ("lucky_ring", "30"),
            ("aether_boots", "%"),
        ):
            before_n = len(hud.modal_root.children)
            hud._render_item_tooltip(iid)
            new_children = hud.modal_root.children[before_n:]
            tt_texts = [
                str(getattr(n, "text", ""))
                for ch in new_children
                for n in _walk_nodes(ch)
                if isinstance(n, hud_mod.Text)
            ]
            joined = " ".join(tt_texts)
            assert expected_token in joined, f"{iid} 툴팁에 확장 스탯 누락: {joined!r}"

        hud._shop_tab = "buy"
        hud._shop_category = "gear"
        hud.show_shop(sim)
        shop_texts = [str(getattr(n, "text", "")) for n in _walk_nodes(hud.modal_root) if isinstance(n, hud_mod.Text)]
        assert any(tr("label.shop_empty_filter") in t for t in shop_texts)

        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim
        app.mode = GameMode.INVENTORY
        app.hud = hud
        app.audio = SimpleNamespace(play=lambda *a, **kw: None)
        app._pending_events = []
        hud.show_inventory(sim)
        assert hud._craft_search_field is not None
        hud._craft_search_field.active = False
        opened_skills: list[bool] = []
        app.open_skills_modal = lambda: opened_skills.append(True)
        app._on_input("k")
        assert opened_skills == [True]

        hud._status_effect_txt.background_entity = SimpleNamespace(color=None)
        sim.player.status_effects = {}
        status.apply_status(sim.player, "burn", 5.0, power=4.0)
        hud.show_playing()
        hud.update_hud(sim, 0.05)
        assert hud._status_effect_txt.background_entity.color == hud_mod.STATUS_NEG_BG
        sim.player.status_effects = {}
        status.apply_status(sim.player, "haste", 5.0, power=0.25)
        hud.update_hud(sim, 0.05)
        assert hud._status_effect_txt.background_entity.color == hud_mod.STATUS_POS_BG


# ---------------------------------------------------------------------------
# 17. Minor DBG-F050, DBG-F052, SEC-F012, SEC-F013: 엣지케이스 & 적대적 퍼징
# ---------------------------------------------------------------------------


def test_t12_minor_dbg_f050_f052_sec_f012_f013_edge_cases_and_fuzz() -> None:
    # DBG-F050 (a): 수중(_find_clear_loaded_pos) 거부 & safe_margin 유지
    sim = _make_sim()
    wx, wy, wz = _find_wilderness_xz(sim)
    cx, cz = 8, 8
    sim.world.ensure_chunk(cx, cz)
    for lx in range(16):
        for lz in range(16):
            x, z = cx * 16 + lx, cz * 16 + lz
            for y in range(1, SEA_LEVEL + 6):
                sim.world.set_block(x, y, z, BlockId.WATER if y <= SEA_LEVEL else BlockId.AIR, record_delta=False)
    res_water = bosses._find_clear_loaded_pos(
        sim,
        float(cx * 16 + 8),
        float(cz * 16 + 8),
        float(SEA_LEVEL),
        0.5,
        1.8,
        lambda bx, by, bz: BLOCKS[sim.world.get_block(bx, by, bz)].solid,
        safe_margin=6.0,
    )
    assert res_water is None

    # DBG-F050 (b): >700m 언로드 원거리 몹은 DoT 사망 전에 far-despawn 되어 BOSS_DEFEATED/골드 미지급
    sim.player.pos = Vec3(float(wx), float(wy), float(wz))
    sim.player.gold = 0
    far_mob = _spawn_mob(sim, "goblin_warlord", float(wx) + 800.0, float(wy), float(wz), entity_id="far_gw")
    far_mob.hp = 0.5
    status.apply_status(far_mob, "burn", 5.0, power=50.0)
    evs_far: list = []
    bosses.update_monsters(sim, 0.1, evs_far)
    assert far_mob not in sim.monsters
    assert sim.player.gold == 0
    assert not any(e.kind == EventKind.BOSS_DEFEATED for e in evs_far)

    # DBG-F050 (c): 반복 레어 보스 소환 시 MAX_ACTIVE_MOBS(36) 절대 미초과
    sim.monsters.clear()
    for _ in range(15):
        bosses.summon_rare_boss(sim, "void_architect", [])
        assert len(sim.monsters) <= MAX_ACTIVE_MOBS

    # DBG-F050 (d): 안전지대 경계에 막힌 추적 몹 stuck_timer 증가 -> returning 전환
    sim_b = _make_sim()
    sc = sim_b.world.settlement_plan.settlements[0]
    r_safe = float(sc.safe_radius)
    bx = int(sc.center_x)
    bz = int(math.floor(sc.center_z + r_safe))
    for dcx in range(-2, 3):
        for dcz in range(-2, 3):
            sim_b.world.ensure_chunk((bx // 16) + dcx, (bz // 16) + dcz)
    y = 22
    for x in range(bx - 6, bx + 7):
        for z in range(bz - 6, bz + 7):
            sim_b.world.set_block(x, y - 1, z, BlockId.GRASS, record_delta=False)
            for yy in range(y, y + 6):
                sim_b.world.set_block(x, yy, z, BlockId.AIR, record_delta=False)
    sim_b.player.pos = Vec3(float(bx), float(y), float(sc.center_z) + r_safe - 3.0)
    m_border = _spawn_mob(sim_b, "rock_golem", float(bx), float(y), float(sc.center_z) + r_safe + 0.6, entity_id="m_br")
    m_border.home_pos = Vec3(float(bx), float(y), float(sc.center_z) + r_safe + 10.0)
    m_border.ai_state = "chase"
    for _ in range(90):
        bosses.update_monsters(sim_b, 0.05, [])
        if m_border.ai_state == "returning":
            break
    assert m_border.ai_state == "returning"

    # DBG-F050 (e): 탈것 탑승 중 shadow_step / piercing_lunge 시 깔끔히 하차
    sim_m = _make_sim()
    mx, my, mz = _find_wilderness_xz(sim_m)
    sim_m.player.pos = Vec3(float(mx) + 0.5, float(my), float(mz) + 0.5)
    sim_m.player.unlocked_skills.update({"shadow_step", "piercing_lunge"})
    for sk in ("shadow_step", "piercing_lunge"):
        sim_m.vehicles["v_m"] = VehicleEntity("v_m", "minecart", Vec3(sim_m.player.pos.x, sim_m.player.pos.y, sim_m.player.pos.z))
        sim_m.player.riding_vehicle_id = "v_m"
        sim_m.player.skill_cooldowns.clear()
        sim_m.player.stamina = sim_m.effective_max_stamina()
        assert combat.execute_skill(sim_m, sk, [])
        assert sim_m.player.riding_vehicle_id is None

    # SEC-F012: StatusEffectInstance.from_dict() 10**400/NaN/Inf 무예외 거부 + 유한 초과값 클램프 & persistence 화이트리스트/방패 클램프
    assert StatusEffectInstance.from_dict({"effect_id": "burn", "remaining": 10**400, "stacks": 9999, "power": 10**400}) is None
    assert StatusEffectInstance.from_dict({"effect_id": "poison", "remaining": float("nan"), "stacks": True, "power": float("inf")}) is None
    st_clamped = StatusEffectInstance.from_dict({"effect_id": "burn", "remaining": 99_999.0, "stacks": 9999, "power": 999_999.0})
    assert st_clamped is not None
    assert st_clamped.remaining <= 3600.0
    assert st_clamped.stacks <= 99
    assert st_clamped.power <= 10_000.0
    assert StatusEffectInstance.from_dict({"effect_id": "poison", "remaining": 5.0, "stacks": True, "power": 1.0}) is None
    assert StatusEffectInstance.from_dict({"effect_id": "poison", "remaining": 5.0, "stacks": 1, "power": True}) is None

    snap = persistence.export_snapshot(sim)
    snap.player["unlocked_skills"] = ["whirlwind", "FAKE_SKILL_999"]
    snap.player["equipped_skills"] = ["whirlwind", "whirlwind", "FAKE_SKILL_999", ""]
    snap.player["defeated_midbosses"] = ["goblin_warlord", "FAKE_BOSS"]
    snap.player["defeated_rare_bosses"] = ["void_architect", "FAKE_RARE"]
    snap.elite_camps = {"0,0": {"enemy_id": "FAKE_CAMP_MOB", "x": 10, "y": 20, "z": 10}}
    snap.player["status_effects"] = {"shield": {"effect_id": "shield", "remaining": 10.0, "stacks": 1, "power": 9999.0}}
    sim_san = SimulationEngine(sim.meta, snapshot=snap)
    assert "FAKE_SKILL_999" not in sim_san.player.unlocked_skills
    assert sim_san.player.equipped_skills.count("whirlwind") == 1
    assert "FAKE_SKILL_999" not in sim_san.player.equipped_skills
    assert "FAKE_BOSS" not in sim_san.player.defeated_midbosses
    assert "FAKE_RARE" not in sim_san.player.defeated_rare_bosses
    assert "0,0" not in sim_san.elite_camps
    assert float(sim_san.player.status_effects["shield"]["power"]) <= sim_san.effective_max_hp() * 0.50 + 1e-6

    # DBG-F052 + SEC-F013: HUD/Inn effective_max_stamina, 오버레이 [X] 차단, craft/upgrade 가드 & "body" 별칭, hud.py 퍼징
    with load_with_render_stubs(["voxel_frontier.render.hud", "voxel_frontier.app"]) as (mods, _env):
        hud_mod = mods["voxel_frontier.render.hud"]
        app_mod = mods["voxel_frontier.app"]

        sim_st = _make_sim()
        sim_st.inventory.equipment["offhand"] = ItemStack("frost_quiver", 1)
        eff_st = int(round(sim_st.effective_max_stamina()))
        assert eff_st > int(round(sim_st.player.max_stamina))
        sim_st.player.stamina = float(eff_st)

        skill_clicks: list[str] = []
        hud = _make_hud(
            hud_mod,
            on_open_skills=lambda: skill_clicks.append("open_skills"),
            on_use_skill=lambda sid: skill_clicks.append(sid),
        )
        hud.show_playing()
        hud.update_hud(sim_st, 0.05)
        assert f"/{eff_st}" in str(hud._st_txt.text)

        hud.show_inn(sim_st)
        inn_texts = " ".join(str(getattr(n, "text", "")) for n in _walk_nodes(hud.modal_root) if isinstance(n, hud_mod.Text))
        assert f"/{eff_st}" in inn_texts

        hud.show_playing()
        for flag in ("_milestones_open", "_victory_open", "_skills_open"):
            setattr(hud, flag, True)
            hud._trigger_skill_slot_click(3, "X")
            setattr(hud, flag, False)
        assert skill_clicks == []

        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim_st
        app.hud = hud
        app.audio = SimpleNamespace(play=lambda *a, **kw: None)
        app._pending_events = []
        app._flush_pending_events = lambda: None
        sim_st.inventory.add_item("wood_log", 10)
        app.mode = GameMode.PLAYING
        before_planks = sim_st.inventory.count_item("planks")
        app.craft_recipe("craft_planks")
        assert sim_st.inventory.count_item("planks") == before_planks
        app.mode = GameMode.INVENTORY
        sim_st.player.hp = 0.0
        app.craft_recipe("craft_planks")
        assert sim_st.inventory.count_item("planks") == before_planks
        sim_st.player.hp = sim_st.effective_max_hp()
        sy = int(sim_st.world.get_surface_y(0, 0))
        sim_st.player.pos = Vec3(0.5, float(sy), 0.5)
        sim_st.structures[(0, sy, 0)] = StructureInstance("wb_b", "workbench", 0, sy, 0)
        sim_st.inventory.add_item("copper_ingot", 4)
        before_lv = sim_st.player.gear_upgrades.get("armor", 0)
        app.upgrade_gear("body")
        assert sim_st.player.gear_upgrades.get("armor", 0) == before_lv + 1

        hostile_vals = (1e308, -1e308, float("nan"), float("inf"), float("-inf"), 10**5000, None, True, False, [], "bad")
        for hv in hostile_vals:
            assert isinstance(hud_mod._cardinal_dir(hv, hv), str)
            assert isinstance(hud_mod._upgrade_delta_label("atk", hv), str)
            vol = hud_mod._clamp_vol(hv)
            assert 0.0 <= vol <= 1.0
            assert isinstance(hud_mod._safe_clamped_int(hv), int)
            assert isinstance(hud_mod._safe_pct_int(hv), int)
            assert math.isfinite(hud_mod._safe_finite_float(hv))

        sim_st.play_seconds = 1e308
        _spawn_mob(sim_st, "void_architect", sim_st.player.pos.x + 5.0, sim_st.player.pos.y, sim_st.player.pos.z, entity_id="rb_fuzz")
        hud.show_playing()
        hud.update_hud(sim_st, 0.05)
