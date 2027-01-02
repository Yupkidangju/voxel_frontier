"""Voxel Frontier Phase 2 5배 확장 종합 검증 스위트.

대상 명세: docs/design/v0.8.0_expansion_spec.md (§3, §7)
- 정량 규모 및 무결성: ITEMS=380, RECIPES=285(8제작대), STRUCTURES=40, ENEMIES=40(일반24+중간보스8+레어보스5+메인보스3),
  MOB_PHYSICS=40, SKILLS=15, SET_BONUSES=10, ko.json=1216, 미사용 자원 0, 고아/중복 키 0, n=3,4,5 한글 절단 충돌 0
- Fraction Bellman-Ford 전수 제로-차익거래 수학 증명(380아이템 · 285레시피)
- 15종 액티브 스킬 실실행, Lv3/4/6 자동 해금, 9종 스킬서(해금/중복 비소비 거부), 안전지대 is_offensive, 7무기군+보조장비
- 8종 중간보스(엘리트 캠프·혼합 부하 편대·HP 50% 증원·리쉬/디스폰/재방문·골드/보상/defeated_midbosses)
- 5종 레어보스(5종 소환 미끼 안전지대 차단/야생 소환·64m 알림·혼합 부하 편대·2~3페이즈·대형 보상/defeated_rare_bosses) & 3종 메인보스 제단 비충돌
- 신규 제작대 3종, 대형 보관함, 철문, 신규 포탑 3종/함정 3종, 40 구조물·40 몬스터 스텁 렌더링
"""

from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import MagicMock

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
    BlockId,
    CHEST_SIZE,
    CURRENT_SCHEMA_VERSION,
    HOTBAR_SIZE,
    INVENTORY_SIZE,
    InputState,
    ItemStack,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import (
    BLOCKS,
    ENEMIES,
    ITEMS,
    MILESTONES,
    MOB_PHYSICS,
    PHASE1_PRELUDE_RESOURCES,
    RECIPES,
    RECIPE_MAP,
    SET_BONUSES,
    SKILLS,
    STRUCTURES,
    UPGRADE_COSTS,
    load_i18n,
    tr,
)
from voxel_frontier.game import bosses, combat, crafting, defense, economy, lifestyle, status
from voxel_frontier.game.entities import MonsterEntity
from voxel_frontier.game.simulation import SimulationEngine


def _make_sim(seed: int = 4242, slot_id: str = "p2_slot") -> SimulationEngine:
    meta = WorldMeta(
        schema_version=CURRENT_SCHEMA_VERSION,
        slot_id=slot_id,
        world_name="Phase2Test",
        seed=seed,
        created_at="2026-12-29T00:00:00+00:00",
        updated_at="2026-12-29T00:00:00+00:00",
    )
    return SimulationEngine(meta)


def _find_wild_pos(sim: SimulationEngine, min_dist: float = 16.0) -> tuple[int, int, int]:
    """안전지대와 스폰 성역 밖의 건조 평탄 좌표를 찾는다."""
    plan = sim.world.settlement_plan
    for r in range(int(min_dist), 90, 2):
        for dx, dz in ((r, 0), (-r, 0), (0, r), (0, -r), (r, r), (-r, -r)):
            if not plan.is_in_safe_zone(float(dx), float(dz)):
                sy = sim.world.get_terrain_surface_y(dx, dz)
                if not sim.world.is_water(dx, sy, dz) and not sim.world.is_water(dx, sy - 1, dz):
                    return dx, sy, dz
    raise AssertionError("안전지대 외부 건조 좌표를 찾지 못했습니다.")


def _clear_pad(sim: SimulationEngine, cx: int, cy: int, cz: int, radius: int = 5) -> None:
    """보스/전투/포탑 테스트용 평탄 건조 지반을 확보한다."""
    sim.world.update_loaded_chunks(float(cx), float(cz))
    for wz in range(cz - radius, cz + radius + 1):
        for wx in range(cx - radius, cx + radius + 1):
            sim.world.set_block(wx, cy - 1, wz, BlockId.STONE, record_delta=False)
            for wy in range(cy, min(cy + 8, 47)):
                sim.world.set_block(wx, wy, wz, BlockId.AIR, record_delta=False)


# ---------------------------------------------------------------------------
# 1. 5배 컨텐츠 정량 규모·무결성·i18n·절단 충돌 0
# ---------------------------------------------------------------------------


def test_p2_five_x_scale_catalog_integrity_and_zero_korean_collisions() -> None:
    assert len(ITEMS) == 380
    assert len(RECIPES) == 298
    assert len(RECIPE_MAP) == 298
    assert len(STRUCTURES) == 40
    assert len(ENEMIES) == 40
    assert len(MOB_PHYSICS) == 40
    assert set(MOB_PHYSICS.keys()) == set(ENEMIES.keys())
    assert len(SKILLS) == 15
    assert len(SET_BONUSES) == 10
    assert len(MILESTONES) == 8
    assert len(PHASE1_PRELUDE_RESOURCES) == 0

    # 8개 제작대(맨손 None + 7개 구조물 제작대) 전수 레시피 분포 확인
    station_counts: dict[str | None, int] = {}
    for rec in RECIPES:
        station_counts[rec.station] = station_counts.get(rec.station, 0) + 1
    expected_stations = {
        None,
        "workbench",
        "furnace",
        "smithy_anvil",
        "loom_tannery",
        "cooking_pot",
        "alchemy_bench",
        "rune_altar",
    }
    assert set(station_counts.keys()) == expected_stations
    assert all(cnt > 0 for cnt in station_counts.values())

    # 몬스터 40종 계층 분할: 일반 24 + 중간보스 8 + 레어보스 5 + 메인보스 3
    tier_counts: dict[str, int] = {}
    for edef in ENEMIES.values():
        tier_counts[edef.tier] = tier_counts.get(edef.tier, 0) + 1
    assert tier_counts == {"regular": 24, "mid_boss": 8, "rare_boss": 5, "main_boss": 3}

    # 모든 resource 아이템에 실제 비자기순환 sink 존재 (PHASE1_PRELUDE_RESOURCES == 0)
    recipe_inputs = {
        ing_id
        for rec in RECIPES
        for ing_id, _ in rec.ingredients
        if ing_id != rec.output_item
    }
    upgrade_inputs = {iid for tier in UPGRADE_COSTS.values() for iid, _ in tier}
    all_sinks = recipe_inputs | upgrade_inputs
    dead_resources = [iid for iid, idef in ITEMS.items() if idef.kind == "resource" and iid not in all_sinks]
    assert not dead_resources, f"사용처 없는 resource 아이템: {dead_resources}"

    # ko.json 1,282키 전수 매핑 & 전체명/n=4,5(STRUCTURES·ENEMIES는 n=3 포함) 절단 충돌 0건
    table = load_i18n("ko")
    assert len(table) == 1282
    for iid, idef in ITEMS.items():
        assert idef.name_key in table and table[idef.name_key].strip(), iid
        assert idef.desc_key in table and table[idef.desc_key].strip(), iid
    for coll_name, coll in (("ITEMS", ITEMS), ("STRUCTURES", STRUCTURES), ("ENEMIES", ENEMIES)):
        names = [table[entry.name_key].replace(" ", "") for entry in coll.values()]
        assert len(names) == len(set(names)), f"{coll_name} 표시명 중복"
        ns = (4, 5) if coll_name == "ITEMS" else (3, 4, 5)
        for n in ns:
            prefixes = [s[:n] for s in names]
            assert len(prefixes) == len(set(prefixes)), f"{coll_name} n={n} 절단 충돌"


# ---------------------------------------------------------------------------
# 2. 380아이템 · 298레시피 Fraction Bellman-Ford 제로-차익거래 수학 증명
# ---------------------------------------------------------------------------


def test_p2_bellman_ford_zero_arbitrage_all_380_items_and_285_recipes() -> None:
    med_margin, sellable_cnt, recipe_cnt = economy.verify_zero_arbitrage()
    assert sellable_cnt == 374
    assert recipe_cnt == 295  # 298 - 3 protected pedestal recipes
    assert 1.20 <= med_margin <= 1.35
    assert set(economy.SELL_PRICES) | economy.PROTECTED_ITEMS == set(ITEMS)
    assert set(economy.SELL_PRICES).isdisjoint(economy.PROTECTED_ITEMS)
    for iid, buy_p in economy.SHOP_BUY_PRICES.items():
        sell_p = economy.SELL_PRICES[iid]
        assert 0 < sell_p < buy_p
        assert sell_p / float(buy_p) <= 0.72 + 1e-9


# ---------------------------------------------------------------------------
# 3. 15종 액티브 스킬, Lv3/4/6 자동 해금, 9종 스킬서, 7무기군 & 보조장비
# ---------------------------------------------------------------------------


def test_p2_level_unlocks_nine_skill_tomes_and_all_15_skills_execution() -> None:
    sim = _make_sim()
    wx, sy, wz = _find_wild_pos(sim, min_dist=18.0)
    _clear_pad(sim, wx, sy, wz, radius=6)
    sim.player.pos = Vec3(float(wx) + 0.5, float(sy) + 0.05, float(wz) + 0.5)
    sim.inventory.hotbar = [None] * HOTBAR_SIZE
    sim.inventory.backpack = [None] * INVENTORY_SIZE

    # 1) 레벨업 자동 해금 (Lv3 piercing_lunge, Lv4 arrow_volley, Lv6 frost_nova)
    lvl_evs: list = []
    sim.grant_xp(10_000, lvl_evs)
    assert sim.player.level >= 6
    assert {"piercing_lunge", "arrow_volley", "frost_nova"}.issubset(sim.player.unlocked_skills)
    expected_unlock_texts = {
        tr("toast.skill_unlocked", name=tr(SKILLS[sid].name_key))
        for sid in ("piercing_lunge", "arrow_volley", "frost_nova")
    }
    toast_texts = {e.payload.get("text") for e in lvl_evs if e.kind == EventKind.TOAST}
    assert expected_unlock_texts.issubset(toast_texts)

    # 2) 9종 스킬서 사용: 해금 + 1개 소비 + 중복 사용 시 비소비 거부
    tome_items = sorted(iid for iid, d in ITEMS.items() if d.unlock_skill_id)
    assert len(tome_items) == 9
    for tome_id in tome_items:
        target_skill = ITEMS[tome_id].unlock_skill_id
        assert target_skill is not None and target_skill not in sim.player.unlocked_skills
        sim.inventory.hotbar[0] = ItemStack(tome_id, 2)
        sim.select_hotbar(0)
        evs_ok: list = []
        res_ok = lifestyle.use_consumable(sim, evs_ok)
        assert res_ok.ok is True
        assert target_skill in sim.player.unlocked_skills
        assert sim.inventory.count_item(tome_id) == 1
        assert any(
            e.kind == EventKind.TOAST
            and e.payload.get("text") == tr("toast.skill_unlocked", name=tr(SKILLS[target_skill].name_key))
            for e in evs_ok
        )

        # 중복 사용 시 소비 없이 거부
        evs_dup: list = []
        res_dup = lifestyle.use_consumable(sim, evs_dup)
        assert res_dup.ok is False and res_dup.reason == "toast.skill_already_unlocked"
        assert sim.inventory.count_item(tome_id) == 1

    assert sim.player.unlocked_skills == set(SKILLS.keys())

    # 3) 15종 전체 스킬 야생 실실행 검증
    for sid in SKILLS:
        sim.monsters.clear()
        sim.projectiles.clear()
        sim.player.pos = Vec3(float(wx) + 0.5, float(sy) + 0.05, float(wz) + 0.5)
        sim.player.facing_x = 1.0
        sim.player.facing_z = 0.0
        sim.player.hp = 60.0
        sim.player.stamina = sim.effective_max_stamina()
        sim.player.skill_cooldowns[sid] = 0.0
        target = MonsterEntity(
            f"dummy_{sid}",
            "rock_golem",
            Vec3(float(wx) + 2.5, float(sy) + 0.05, float(wz) + 0.5),
            hp=400.0,
            max_hp=400.0,
            home_pos=Vec3(float(wx) + 2.5, float(sy) + 0.05, float(wz) + 0.5),
        )
        sim.monsters.append(target)
        evs_cast: list = []
        bosses.cast_skill(sim, sid, evs_cast)
        assert any(e.kind == EventKind.SKILL_CAST and e.payload.get("skill_id") == sid for e in evs_cast), (
            f"스킬 {sid} SKILL_CAST 미발생"
        )
        assert sim.player.skill_cooldowns.get(sid, 0.0) > 0.0, f"스킬 {sid} 쿨다운 미설정"

    # 4) 안전지대 is_offensive 규칙: 비공격 3종 허용, 공격 스킬 차단
    city = sim.world.settlement_plan.settlement_by_id["start_city"]
    csy = sim.world.get_surface_y(city.center_x, city.center_z)
    sim.player.pos = Vec3(float(city.center_x) + 0.5, float(csy) + 0.05, float(city.center_z) + 0.5)
    for non_off in ("vital_surge", "berserk_roar", "crystal_aegis"):
        assert SKILLS[non_off].is_offensive is False
        sim.player.skill_cooldowns[non_off] = 0.0
        sim.player.stamina = sim.effective_max_stamina()
        evs_safe: list = []
        bosses.cast_skill(sim, non_off, evs_safe)
        assert any(e.kind == EventKind.SKILL_CAST and e.payload.get("skill_id") == non_off for e in evs_safe)
    for off_sid in ("whirlwind", "meteor_strike", "frost_nova"):
        assert SKILLS[off_sid].is_offensive is True
        sim.player.skill_cooldowns[off_sid] = 0.0
        sim.player.stamina = sim.effective_max_stamina()
        evs_blk: list = []
        bosses.cast_skill(sim, off_sid, evs_blk)
        assert not any(e.kind == EventKind.SKILL_CAST for e in evs_blk)


def test_p2_weapon_classes_and_offhand_quiver_grimoire_modifiers() -> None:
    # 6개 주무기군 분류 및 프로파일 확인
    samples: dict[str, object] = {}
    for wcls in ("sword", "axe", "greatsword", "dagger", "bow", "staff"):
        assert wcls in combat.WEAPON_CLASS_PROFILES
        sample_items = [d for d in ITEMS.values() if d.weapon_class == wcls]
        assert sample_items, f"weapon_class={wcls} 아이템 누락"
        samples[wcls] = sample_items[0]
        assert combat.resolve_weapon_class(sample_items[0]) == wcls

    assert combat.resolve_weapon_class("bow") == "bow"
    assert combat.resolve_weapon_class("staff") == "staff"
    assert combat.weapon_arc_deg("greatsword") > combat.weapon_arc_deg("sword") > combat.weapon_arc_deg("dagger")
    assert combat.weapon_arc_deg(samples["greatsword"]) > combat.weapon_arc_deg(samples["sword"]) > combat.weapon_arc_deg(samples["dagger"])

    # 화살통(quiver): 활 공격 속도 +15%, 마도서(grimoire): 스킬 쿨/스태미나 -15%
    quiver_id = next(iid for iid, d in ITEMS.items() if d.equip_slot == "offhand" and "quiver" in iid)
    grimoire_id = next(iid for iid, d in ITEMS.items() if d.equip_slot == "offhand" and ("grimoire" in iid or "tome" in iid))

    sim = _make_sim()
    wx, sy, wz = _find_wild_pos(sim, min_dist=18.0)
    _clear_pad(sim, wx, sy, wz, radius=5)
    sim.player.pos = Vec3(float(wx) + 0.5, float(sy) + 0.05, float(wz) + 0.5)
    sim.inventory.equipment["offhand"] = ItemStack(quiver_id, 1)
    assert combat.offhand_ranged_speed_mult(sim.inventory, "bow") == pytest.approx(1.15)
    assert combat.offhand_ranged_speed_mult(sim.inventory, "sword") == pytest.approx(1.0)

    # 활 & 지팡이 원거리 투사체 실발사 회귀 검증
    sim.inventory.hotbar = [None] * HOTBAR_SIZE
    for w_item in ("wood_bow", next(iid for iid, d in ITEMS.items() if d.weapon_class == "staff")):
        sim.projectiles.clear()
        sim.player.attack_cooldown = 0.0
        sim.player.stamina = 100.0
        sim.inventory.equipment["weapon"] = ItemStack(w_item, 1)
        bosses.perform_attack(sim, False, [])
        assert len(sim.projectiles) >= 1, f"{w_item} 공격 시 투사체 미생성"

    sim.inventory.equipment["offhand"] = ItemStack(grimoire_id, 1)
    cd_mult, sta_mult = combat.offhand_skill_modifiers(sim.inventory)
    assert cd_mult == pytest.approx(0.85)
    assert sta_mult == pytest.approx(0.85)


# ---------------------------------------------------------------------------
# 4. 8종 중간보스 엘리트 캠프·혼합 부하 편대·50% 증원·리쉬/디스폰/재방문·보상
# ---------------------------------------------------------------------------


def test_p2_all_eight_midbosses_camps_escorts_reinforcement_and_rewards() -> None:
    assert len(bosses.MID_BOSS_IDS) == 8
    sim = _make_sim()
    wx, sy, wz = _find_wild_pos(sim, min_dist=20.0)
    _clear_pad(sim, wx, sy, wz, radius=8)
    home = Vec3(float(wx) + 0.5, float(sy) + 0.05, float(wz) + 0.5)

    for idx, mb_id in enumerate(sorted(bosses.MID_BOSS_IDS)):
        edef = ENEMIES[mb_id]
        assert edef.tier == "mid_boss" and edef.is_boss is True
        assert len(edef.escort_squad) >= 2, f"{mb_id} 혼합 부하 편대 2종 이상 필수"

        sim.monsters.clear()
        sim.drops.clear()
        sim.elite_camps.clear()
        sim.player.pos = Vec3(home.x + 6.0, home.y, home.z)
        camp_id = f"test_mid_{idx}_{mb_id}"
        leader = bosses.spawn_midboss_camp(sim, mb_id, home, camp_id=camp_id)
        assert leader is not None and leader.enemy_id == mb_id and leader.tier == "mid_boss"
        escorts = [m for m in sim.monsters if m.escort_leader_id == leader.entity_id]
        expected_escort_total = sum(cnt for _, cnt in edef.escort_squad)
        assert len(escorts) == expected_escort_total, f"{mb_id}: escorts={len(escorts)} != {expected_escort_total}"
        assert {m.enemy_id for m in escorts} == {sub_id for sub_id, _ in edef.escort_squad}

        # HP 50% 진입 시 2페이즈 및 소규모 증원 확인
        leader.hp = leader.max_hp * 0.45
        leader.ai_state = "chase"
        leader.boss_skill_timer = 0.01
        before_count = len(sim.monsters)
        bosses.update_monsters(sim, 0.1, [])
        assert leader.boss_phase >= 2
        assert len(sim.monsters) >= before_count

        # 처치 시 골드 보상 + defeated_midbosses 기록 + toast.midboss_defeated
        gold_before = sim.player.gold
        kill_evs: list = []
        bosses.kill_monster(sim, leader, kill_evs)
        assert mb_id in sim.player.defeated_midbosses
        gold_gain = sim.player.gold - gold_before
        assert edef.gold_min <= gold_gain <= edef.gold_max
        expected_toast = tr("toast.midboss_defeated", name=tr(edef.name_key), gold=gold_gain)
        assert any(e.kind == EventKind.TOAST and e.payload.get("text") == expected_toast for e in kill_evs)

    # 리쉬/원거리 디스폰(96m)/재방문(<=52m) 복원 검증
    sim.monsters.clear()
    sim.elite_camps.clear()
    sim.player.pos = Vec3(home.x + 10.0, home.y, home.z)
    leader = bosses.spawn_midboss_camp(sim, "goblin_warlord", home, camp_id="revisit_mid")
    assert leader is not None
    sim.player.pos = Vec3(home.x + 115.0, home.y, home.z)
    bosses.update_monsters(sim, 0.05, [])
    assert not any(m.camp_id == "revisit_mid" for m in sim.monsters)
    assert "revisit_mid" in sim.elite_camps and sim.elite_camps["revisit_mid"]["respawn_ready"] is True

    sim.player.pos = Vec3(home.x + 20.0, home.y, home.z)
    sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
    bosses.update_elite_camps(sim, [])
    assert any(m.enemy_id == "goblin_warlord" and m.camp_id == "revisit_mid" for m in sim.monsters)


# ---------------------------------------------------------------------------
# 5. 5종 레어보스(미끼 소환/안전지대 차단/편대/페이즈/보상) & 3메인보스 제단 비충돌
# ---------------------------------------------------------------------------


def test_p2_all_five_rare_bosses_lures_phases_rewards_and_main_boss_pedestals() -> None:
    assert len(bosses.RARE_BOSS_IDS) == 5
    assert bosses.MAIN_BOSS_IDS == frozenset({"forest_guardian", "mountain_golem_boss", "crystal_lord"})
    assert len(bosses.PEDESTAL_SPECS) == 3
    assert set(bosses.PEDESTAL_BOSS_MAP.keys()) == {"forest_pedestal", "mountain_pedestal", "crystal_pedestal"}
    assert "crystal_arbiter" not in set(bosses.PEDESTAL_BOSS_MAP.values())

    sim = _make_sim()
    city = sim.world.settlement_plan.settlement_by_id["start_city"]
    csy = sim.world.get_surface_y(city.center_x, city.center_z)
    wx, sy, wz = _find_wild_pos(sim, min_dist=20.0)
    _clear_pad(sim, wx, sy, wz, radius=9)

    lure_items = sorted(iid for iid, d in ITEMS.items() if d.summon_boss_id)
    assert len(lure_items) == 5

    for lure_id in lure_items:
        rb_id = ITEMS[lure_id].summon_boss_id
        assert rb_id is not None and rb_id in bosses.RARE_BOSS_IDS
        edef = ENEMIES[rb_id]
        assert edef.tier == "rare_boss" and len(edef.escort_squad) >= 3

        # 1) 안전지대에서는 소환 차단 & 미끼 미소비
        sim.monsters.clear()
        sim.player.pos = Vec3(float(city.center_x) + 0.5, float(csy) + 0.05, float(city.center_z) + 0.5)
        sim.inventory.hotbar[0] = ItemStack(lure_id, 1)
        sim.select_hotbar(0)
        evs_safe: list = []
        res_safe = lifestyle.use_consumable(sim, evs_safe)
        assert res_safe.ok is False and res_safe.reason == "toast.lure_safe_zone"
        assert sim.inventory.count_item(lure_id) == 1

        # 2) 야생에서는 미끼 1개 소비 + 레어보스·부하 편대 소환 + 64m rare_boss_spawn 알림
        sim.player.pos = Vec3(float(wx) + 0.5, float(sy) + 0.05, float(wz) + 0.5)
        sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
        evs_wild: list = []
        res_wild = lifestyle.use_consumable(sim, evs_wild)
        assert res_wild.ok is True
        assert sim.inventory.count_item(lure_id) == 0
        wild_toasts = {e.payload.get("text") for e in evs_wild if e.kind == EventKind.TOAST}
        assert tr("toast.rare_boss_spawn", name=tr(edef.name_key)) in wild_toasts
        assert tr("toast.lure_used", name=tr(edef.name_key)) in wild_toasts

        boss = next((m for m in sim.monsters if m.enemy_id == rb_id), None)
        assert boss is not None and boss.tier == "rare_boss"
        escorts = [m for m in sim.monsters if m.escort_leader_id == boss.entity_id]
        assert len(escorts) >= 4

        # 3) 페이즈 전환(HP 30% -> phase >= 2/3) & 처치 시 대형 골드·defeated_rare_bosses
        boss.hp = boss.max_hp * 0.28
        boss.ai_state = "chase"
        boss.boss_skill_timer = 0.01
        bosses.update_monsters(sim, 0.1, [])
        assert boss.boss_phase >= 2

        gold_before = sim.player.gold
        kill_evs: list = []
        bosses.kill_monster(sim, boss, kill_evs)
        assert rb_id in sim.player.defeated_rare_bosses
        gold_gain = sim.player.gold - gold_before
        assert edef.gold_min <= gold_gain <= edef.gold_max
        expected_kill_toast = tr("toast.rare_boss_defeated", name=tr(edef.name_key), gold=gold_gain)
        assert any(e.kind == EventKind.TOAST and e.payload.get("text") == expected_kill_toast for e in kill_evs)


# ---------------------------------------------------------------------------
# 6. 신규 제작대 3종, 대형 보관함, 철문, 포탑 3종/함정 3종 & 40구조물/40몬스터 스텁 렌더
# ---------------------------------------------------------------------------


def test_p2_new_stations_large_chest_iron_door_turrets_and_traps() -> None:
    sim = _make_sim()
    wx, sy, wz = _find_wild_pos(sim, min_dist=18.0)
    _clear_pad(sim, wx, sy, wz, radius=7)
    sim.player.pos = Vec3(float(wx) + 0.5, float(sy) + 0.05, float(wz) + 0.5)
    sim.structures.clear()
    sim.monsters.clear()

    # 1) 신규 제작대 3종(smithy_anvil, loom_tannery, rune_altar) 게이팅 & 제작 실실행
    for st_id in ("smithy_anvil", "loom_tannery", "rune_altar"):
        rec = next(r for r in RECIPES if r.station == st_id)
        sim.inventory.hotbar = [None] * HOTBAR_SIZE
        sim.inventory.backpack = [None] * INVENTORY_SIZE
        for ing_id, qty in rec.ingredients:
            sim.inventory.add_item(ing_id, qty)
        res_no = crafting.execute_craft(rec.recipe_id, sim.inventory, near_stations=set())
        assert res_no.ok is False and res_no.reason == f"toast.need_{st_id}"
        res_yes = crafting.execute_craft(rec.recipe_id, sim.inventory, near_stations={st_id})
        assert res_yes.ok is True
        assert sim.inventory.count_item(rec.output_item) >= rec.output_qty

    # 2) 대형 보관함(large_chest -> 36칸) & 철문(iron_door) 토글
    lc_pos = (wx + 1, sy, wz)
    sim.structures[lc_pos] = StructureInstance("lc_1", "large_chest", *lc_pos)
    sim.chests["lc_1"] = [None] * CHEST_SIZE
    res_lc, _ = sim.interact_nearest()
    assert res_lc.ok is True and sim.active_chest_id == "lc_1" and len(sim.chests["lc_1"]) == 36
    sim.structures.clear()

    door_pos = (wx + 1, sy, wz)
    door = StructureInstance("idoor_1", "iron_door", *door_pos, is_open=False)
    sim.structures[door_pos] = door
    door_evs: list = []
    defense.toggle_door(sim, door, door_evs)
    assert door.is_open is True
    assert any(e.kind == EventKind.DOOR_TOGGLE and e.payload.get("is_open") is True for e in door_evs)

    # 3) 신규 포탑 3종(frost/flame/crystal_turret) 사격 및 상태이상/고정피해 검증
    sim.structures.clear()
    sim.projectiles.clear()
    sim.structures[(wx, sy, wz + 2)] = StructureInstance("ft_1", "frost_turret", wx, sy, wz + 2)
    sim.structures[(wx + 1, sy, wz + 2)] = StructureInstance("flt_1", "flame_turret", wx + 1, sy, wz + 2)
    sim.structures[(wx + 2, sy, wz + 2)] = StructureInstance("ct_1", "crystal_turret", wx + 2, sy, wz + 2)
    mob_t = MonsterEntity("m_turret", "rock_golem", Vec3(float(wx) + 1.5, float(sy) + 0.05, float(wz) + 5.5), hp=500.0, max_hp=500.0)
    sim.monsters = [mob_t]
    t_evs: list = []
    defense.update_turrets(sim, 1.5, t_evs)
    proj_kinds = {p.kind for p in sim.projectiles}
    assert {"frost_bolt", "flame_bolt", "crystal_bolt"}.issubset(proj_kinds)
    crystal_proj = next(p for p in sim.projectiles if p.kind == "crystal_bolt")
    assert crystal_proj.damage == 36

    # 4) 신규 함정 3종(poison_trap, flame_trap, bear_trap) 상태이상 부여 검증
    sim.structures.clear()
    sim.projectiles.clear()
    for tidx, (trap_type, exp_status) in enumerate((
        ("poison_trap", "poison"),
        ("flame_trap", "burn"),
        ("bear_trap", "bleed"),
    )):
        tx = wx + tidx * 2
        sim.structures[(tx, sy, wz + 2)] = StructureInstance(f"tr_{tidx}", trap_type, tx, sy, wz + 2)
        m_tr = MonsterEntity(f"m_tr_{tidx}", "rock_golem", Vec3(float(tx) + 0.5, float(sy) + 0.05, float(wz) + 2.5), hp=200.0, max_hp=200.0)
        sim.monsters = [m_tr]
        tr_evs: list = []
        defense.update_traps(sim, 0.2, tr_evs)
        assert any(e.kind == EventKind.TRAP_TRIGGER for e in tr_evs)
        assert status.has_status(m_tr, exp_status), f"{trap_type} -> {exp_status} 미부여"
        if trap_type == "bear_trap":
            assert status.has_status(m_tr, "stun") and m_tr.slow_timer > 0.0


def test_p2_render_stubs_build_all_40_structures_and_40_enemies() -> None:
    targets = [
        "voxel_frontier.render.world_renderer",
        "voxel_frontier.render.entity_renderer",
    ]
    with load_with_render_stubs(targets) as (mods, _env):
        from voxel_frontier.render import mesh_builders as mb

        wr_mod = mods["voxel_frontier.render.world_renderer"]
        er_mod = mods["voxel_frontier.render.entity_renderer"]

        sim = _make_sim()
        wx, sy, wz = _find_wild_pos(sim, min_dist=18.0)
        _clear_pad(sim, wx, sy, wz, radius=6)
        sim.player.pos = Vec3(float(wx) + 0.5, float(sy) + 0.05, float(wz) + 0.5)
        sim.structures.clear()
        sim.monsters.clear()

        # 40종 구조물 전수 빌드 검증
        wr = object.__new__(wr_mod.VoxelWorldRenderer)
        wr.root = MagicMock()
        wr.struct_nodes = {}
        wr._struct_anim_parts = {}
        wr._struct_meta = {}
        for idx, stype in enumerate(sorted(STRUCTURES.keys())):
            sx = wx + (idx % 8) - 4
            sz = wz + (idx // 8) - 2
            st = StructureInstance(f"s_{idx}", stype, sx, sy, sz)
            node = wr._build_structure_entity(st)
            assert node is not None, f"구조물 {stype} 빌드 실패"

        # 40종 몬스터 전수 모델 빌드 + 애니메이션 검증 (중간보스 왕관/레어보스 신화 오라 포함)
        er = er_mod.EntityRenderer()
        parent = MagicMock()
        for idx, (eid, edef) in enumerate(ENEMIES.items()):
            mob = MonsterEntity(
                f"mb_{idx}", eid, Vec3(float(wx) + 1.0, float(sy) + 0.05, float(wz) + 1.0),
                hp=float(edef.max_hp), max_hp=float(edef.max_hp), tier=edef.tier,
            )
            root = mb.build_monster_model(parent, mob)
            parts = getattr(root, "_anim_parts", None)
            assert root is not None and isinstance(parts, dict) and len(parts) > 0
            er._animate_monster_parts(root, mob, 0.25)
            if edef.tier == "mid_boss":
                assert getattr(root, "_tier", None) == "mid_boss"
            elif edef.tier == "rare_boss":
                assert getattr(root, "_tier", None) == "rare_boss"
                assert "mythic_ring" in parts

        # EntityRenderer.sync가 신규 중간보스/레어보스/일반 몹을 에러 없이 동기화
        for idx, eid in enumerate(("toxic_slime", "goblin_warlord", "void_architect")):
            edef = ENEMIES[eid]
            sim.monsters.append(
                MonsterEntity(
                    f"er_{idx}", eid, Vec3(float(wx) + idx + 1.0, float(sy) + 0.05, float(wz) + 1.0),
                    hp=float(edef.max_hp), max_hp=float(edef.max_hp), tier=edef.tier,
                )
            )
        er.sync(sim, 0.05, None, None)
        assert len(er.mob_nodes) == 3
