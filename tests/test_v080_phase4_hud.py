"""Phase 4 HUD/UI 확장(7슬롯 장비·54칸 가방·36칸 상자·8제작대·15스킬 모달·상태이상 바·보스/미니맵·성능 불변식) 종합 검증 스위트.

대상 명세: docs/design/v0.8.0_expansion_spec.md (§6, §7)
- 7슬롯 장비 패널 + 세트 보너스 요약 + 확장 스탯 + app.handle_unequip() 7슬롯/'armor' 별칭/IMP-F009 빈 슬롯 무동작
- 54칸 백팩(페이지네이션·4필터 탭·정렬/병합 콜백) & 36칸 보관함(deposit_all)
- 8제작대 제작 모달(카테고리 탭·제작대 전용 토글·검색 필터·페이지네이션·신규 제작대 3종 자동 탭) & 상점 카테고리 필터
- 4슬롯 동적 스킬 바(R/V/C/X), show_skills(sim) 모달(K/Esc, _skills_open 핫바/입력 잠금, 15스킬 장착/해제), 활성 상태이상 바
- 중간보스/레어보스 HUD 보스 바(등급 배지 + 잔여 부하 수) & 미니맵 픽셀(엘리트 캠프 주황, 레어보스 금/보라, seed=42 (3,0) 수역 보존)
- Win10 성능(유휴 프레임 play_root .text 쓰기 0회) & Ursina 8.3 엄격 Button(on_click=None) 금지 & Pause 8버튼 불변식
"""

from __future__ import annotations

import math
from pathlib import Path
import sys
from types import SimpleNamespace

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

from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.types import (
    CHEST_SIZE,
    CURRENT_SCHEMA_VERSION,
    EQUIP_SLOTS,
    GameMode,
    HOTBAR_SIZE,
    INVENTORY_SIZE,
    ItemStack,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import ENEMIES, ITEMS, SKILLS, tr
from voxel_frontier.game import status
from voxel_frontier.game.entities import MonsterEntity
from voxel_frontier.game.simulation import SimulationEngine


def _make_sim(seed: int = 4242, slot_id: str = "p4_hud") -> SimulationEngine:
    meta = WorldMeta(
        schema_version=CURRENT_SCHEMA_VERSION,
        slot_id=slot_id,
        world_name="Phase4Hud",
        seed=seed,
        created_at="2026-12-29T00:00:00+00:00",
        updated_at="2026-12-29T00:00:00+00:00",
    )
    return SimulationEngine(meta)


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


def _all_texts(root, text_cls) -> list[str]:
    return [str(getattr(n, "text", "")) for n in _walk_nodes(root) if isinstance(n, text_cls)]


def _all_buttons(root, btn_cls) -> list:
    return [n for n in _walk_nodes(root) if isinstance(n, btn_cls)]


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


# ---------------------------------------------------------------------------
# 1. 7슬롯 장비 패널 · 세트 보너스 · 확장 스탯 · app.handle_unequip 7슬롯/'armor'/IMP-F009
# ---------------------------------------------------------------------------


def test_p4_seven_slot_equipment_panel_set_summary_and_app_unequip() -> None:
    with load_with_render_stubs(["voxel_frontier.render.hud", "voxel_frontier.app"]) as (mods, env):
        hud_mod = mods["voxel_frontier.render.hud"]
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        sim.inventory.hotbar = [None] * HOTBAR_SIZE
        sim.inventory.backpack = [None] * INVENTORY_SIZE

        unequipped_calls: list[str] = []
        hud = _make_hud(hud_mod, on_unequip=unequipped_calls.append)

        # 빈 7슬롯 렌더링 확인
        hud.show_inventory(sim)
        eq_btns = [b for b in _all_buttons(hud.modal_root, hud_mod.Button) if tr("label.eq_default") in b.text]
        assert len(eq_btns) == 7

        # 7슬롯 풀장착(세트 아이템 포함) -> 세트 요약 & 확장 스탯 렌더링 확인
        head_id = next(iid for iid, d in ITEMS.items() if d.equip_slot == "head" and d.set_id == "crystal")
        boots_id = next(iid for iid, d in ITEMS.items() if d.equip_slot == "boots" and d.set_id == "crystal")
        offhand_id = next(iid for iid, d in ITEMS.items() if d.equip_slot == "offhand")
        acc_id = next(iid for iid, d in ITEMS.items() if d.equip_slot == "accessory")

        sim.inventory.equipment["weapon"] = ItemStack("crystal_sword", 1)
        sim.inventory.equipment["offhand"] = ItemStack(offhand_id, 1)
        sim.inventory.equipment["tool"] = ItemStack("iron_pickaxe", 1)
        sim.inventory.equipment["head"] = ItemStack(head_id, 1)
        sim.inventory.equipment["body"] = ItemStack("crystal_armor", 1)
        sim.inventory.equipment["boots"] = ItemStack(boots_id, 1)
        sim.inventory.equipment["accessory"] = ItemStack(acc_id, 1)
        sim.on_equipment_changed()

        hud.show_inventory(sim)
        joined = " ".join(_all_texts(hud.modal_root, hud_mod.Text))
        assert tr("label.equipment_title") in joined or tr("label.eq_head") in " ".join(b.text for b in _all_buttons(hud.modal_root, hud_mod.Button))
        assert tr("label.eq_sets_none") not in joined and "(3)" in joined

        # app.handle_unequip(): 7슬롯 + 'armor' 별칭 + IMP-F009 빈 슬롯 무동작(toast.inv_full 미발생)
        toasts: list[str] = []
        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim
        app.mode = GameMode.INVENTORY
        app.hud = hud
        app.hud.show_toast = toasts.append  # type: ignore[method-assign]
        app.audio = SimpleNamespace(play=lambda *a, **kw: None)
        app.entity_renderer = SimpleNamespace(sync_hero_equipment=lambda *a, **kw: None)

        # 'armor' 별칭으로 'body' 해제
        app.handle_unequip("armor")
        assert sim.inventory.equipment["body"] is None
        assert sim.inventory.count_item("crystal_armor") == 1

        # 빈 슬롯 해제 시 toast.inv_full 미발생 (IMP-F009)
        toasts.clear()
        app.handle_unequip("body")
        assert tr("toast.inv_full") not in toasts

        # 나머지 6슬롯 전수 해제 검증
        for slot_key in ("weapon", "offhand", "tool", "head", "boots", "accessory"):
            app.handle_unequip(slot_key)
            assert sim.inventory.equipment[slot_key] is None


# ---------------------------------------------------------------------------
# 2. 54칸 백팩(페이지·4필터·정렬/병합 콜백) & 36칸 보관함(deposit_all)
# ---------------------------------------------------------------------------


def test_p4_backpack_54_pagination_filters_sort_consolidate_and_storage_36() -> None:
    with load_with_render_stubs(["voxel_frontier.render.hud", "voxel_frontier.app"]) as (mods, env):
        hud_mod = mods["voxel_frontier.render.hud"]
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        sim.inventory.hotbar = [None] * HOTBAR_SIZE
        sim.inventory.backpack = [None] * INVENTORY_SIZE

        # 30개 슬롯 채워 2페이지 유도 + 중복 스택 2개 배치
        sim.inventory.backpack[0] = ItemStack("dirt", 10)
        sim.inventory.backpack[1] = ItemStack("dirt", 5)
        sim.inventory.backpack[2] = ItemStack("iron_sword", 1)
        sim.inventory.backpack[3] = ItemStack("hp_potion", 3)
        for i in range(4, 30):
            sim.inventory.backpack[i] = ItemStack("cobblestone", 2)

        sorted_hits: list[bool] = []
        consolidated_hits: list[bool] = []
        deposited_hits: list[bool] = []
        hud = _make_hud(
            hud_mod,
            on_sort_backpack=lambda: sorted_hits.append(True),
            on_consolidate_backpack=lambda: consolidated_hits.append(True),
            on_deposit_all=lambda: deposited_hits.append(True),
        )
        hud.show_inventory(sim)
        joined = " ".join(_all_texts(hud.modal_root, hud_mod.Text))
        assert tr("label.page_indicator", page=1, total=2) in joined

        # 정렬/병합 버튼 클릭 콜백 호출 검증
        btns = _all_buttons(hud.modal_root, hud_mod.Button)
        sort_btn = next(b for b in btns if b.text == tr("btn.sort_backpack"))
        cons_btn = next(b for b in btns if b.text == tr("btn.consolidate_backpack"))
        sort_btn.on_click()
        cons_btn.on_click()
        assert sorted_hits == [True]
        assert consolidated_hits == [True]

        # 4개 백팩 필터 탭(all/gear/resource/consumable) 전환 검증 (좌측 패널 x < -0.15)
        for fkey, flabel in (
            ("gear", tr("btn.filter_gear")),
            ("resource", tr("btn.filter_resource")),
            ("consumable", tr("btn.filter_consumable")),
            ("all", tr("btn.filter_all")),
        ):
            btn = next(
                b for b in _all_buttons(hud.modal_root, hud_mod.Button)
                if b.text == flabel and getattr(b, "x", getattr(b, "position", (0.0,))[0]) < -0.15
            )
            btn.on_click()
            assert hud._backpack_filter == fkey

        # app.handle_consolidate_backpack() / handle_sort_backpack() 실동작 검증
        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim
        app.mode = GameMode.INVENTORY
        app.hud = hud
        app.audio = SimpleNamespace(play=lambda *a, **kw: None)
        app.handle_consolidate_backpack()
        assert sim.inventory.count_item("dirt") == 15
        dirt_slots = [s for s in sim.inventory.backpack if s is not None and s.item_id == "dirt"]
        assert len(dirt_slots) == 1
        app.handle_sort_backpack()
        assert sim.inventory.backpack[0] is not None and sim.inventory.backpack[0].item_id == "iron_sword"

        # 36칸 보관함(show_storage): 2페이지(18/page) + deposit_all 콜백
        sim.active_chest_id = "c_p4"
        sim.chests["c_p4"] = [ItemStack("coal", 3) if i < 20 else None for i in range(CHEST_SIZE)]
        hud.show_storage(sim)
        st_joined = " ".join(_all_texts(hud.modal_root, hud_mod.Text))
        assert f"(20/{CHEST_SIZE})" in st_joined
        dep_btn = next(b for b in _all_buttons(hud.modal_root, hud_mod.Button) if b.text == tr("btn.deposit_all"))
        dep_btn.on_click()
        assert deposited_hits == [True]


# ---------------------------------------------------------------------------
# 3. 8제작대 제작 모달(카테고리·제작대전용·검색·신규3종 자동탭) & 상점 카테고리 필터
# ---------------------------------------------------------------------------


def test_p4_eight_station_crafting_search_filter_and_shop_category_tabs() -> None:
    with load_with_render_stubs(["voxel_frontier.render.hud", "voxel_frontier.app"]) as (mods, env):
        hud_mod = mods["voxel_frontier.render.hud"]
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        hud = _make_hud(hud_mod)

        # 신규 3제작대 탭(smithy/loom/rune) 오픈 & 검색 필터·제작대 전용 토글 검증
        for cat in ("smithy", "loom", "rune"):
            hud.open_inventory(initial_category=cat, sim=sim)
            assert hud._craft_category == cat
            info_btns = [b for b in _all_buttons(hud.modal_root, hud_mod.Button) if b.text == tr("btn.info")]
            assert len(info_btns) >= 1

        # 제작대 전용 토글 & 검색 쿼리 필터링
        hud._craft_station_only = True
        hud._craft_search_query = "수정"
        hud.show_inventory(sim)
        assert hud._craft_station_only is True
        assert hud._craft_search_query == "수정"

        # app._station_tab_from_events 신규 제작대 3종 자동 탭 매핑
        for st_id, exp_tab in (("smithy_anvil", "smithy"), ("loom_tannery", "loom"), ("rune_altar", "rune")):
            evs = [make_event(EventKind.TOAST, station=st_id)]
            assert app_mod._station_tab_from_events(evs) == exp_tab

        # 상점 카테고리 필터 탭(all/gear/resource/consumable) 동작 검증
        city = sim.world.settlement_plan.settlement_by_id["start_city"]
        sim.active_settlement_id = city.settlement_id
        sim.inventory.add_item("iron_sword", 1)
        sim.inventory.add_item("hp_potion", 2)
        hud.show_shop(sim)
        for fkey, flabel in (
            ("resource", tr("btn.filter_resource")),
            ("consumable", tr("btn.filter_consumable")),
            ("all", tr("btn.filter_all")),
        ):
            btn = next(b for b in _all_buttons(hud.modal_root, hud_mod.Button) if b.text == flabel)
            btn.on_click()
            assert getattr(hud, "_shop_category", "all") == fkey


# ---------------------------------------------------------------------------
# 4. 4슬롯 스킬 바(R/V/C/X), show_skills(K/Esc/_skills_open 잠금), 상태이상 바
# ---------------------------------------------------------------------------


def test_p4_four_slot_skill_bar_skills_modal_k_esc_lock_and_status_bar() -> None:
    with load_with_render_stubs(["voxel_frontier.render.hud", "voxel_frontier.app"]) as (mods, env):
        hud_mod = mods["voxel_frontier.render.hud"]
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        sim.mode = GameMode.PLAYING
        sim.player.unlocked_skills = set(SKILLS.keys())
        sim.player.equipped_skills = ["whirlwind", "ground_slam", "vital_surge", "meteor_strike"]

        # 상태이상 3종(부정1 + 긍정2) 적용 -> update_hud에서 4슬롯 스킬 바 + 상태이상 바 렌더링
        status.apply_status(sim.player, "bleed", 6.0, power=5.0)
        status.apply_status(sim.player, "bleed", 6.0, power=5.0)
        status.apply_status(sim.player, "shield", 8.0, power=40.0, max_hp=120.0)
        status.apply_status(sim.player, "haste", 7.0)

        hud = _make_hud(hud_mod)
        hud.show_playing()
        hud.update_hud(sim, 0.05)

        skill_texts = " ".join(str(btn.text) for _, _, btn in hud._skill_btns)
        for hk in ("R", "V", "C", "X"):
            assert f"[{hk}]" in skill_texts
        play_texts = " ".join(_all_texts(hud.play_root, hud_mod.Text))
        assert tr("label.status_bleed") in play_texts
        assert tr("label.status_shield") in play_texts
        assert tr("label.status_haste") in play_texts

        # show_skills 모달 + app K/Esc 토글 + _skills_open 핫바 잠금(DBG-F035) + equip/unequip 콜백
        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim
        app.mode = GameMode.PLAYING
        app._edges = {}
        app._victory_shown = False
        app._hit_stop = 0.0
        app._shake_timer = 0.0
        app._shake_amp = 0.0
        app.audio = SimpleNamespace(play=lambda *a, **kw: None)
        app.hud = _make_hud(
            hud_mod,
            on_equip_skill=app.handle_equip_skill,
            on_unequip_skill=app.handle_unequip_skill,
            on_open_skills=app.open_skills_modal,
        )
        app.hud.show_playing()

        # K 입력 -> 스킬 모달 열기
        app._on_input("k")
        assert app.hud._skills_open is True
        skills_text = " ".join(_all_texts(app.hud.modal_root, hud_mod.Text))
        assert tr("label.skills_title") in skills_text

        # _skills_open 중 핫바 변경 차단 (DBG-F035)
        before_hb = sim.player.active_hotbar
        app.select_hotbar((before_hb + 1) % HOTBAR_SIZE)
        assert sim.player.active_hotbar == before_hb

        # 스킬 장착/해제 콜백 실동작
        app.handle_equip_skill(3, "frost_nova")
        assert sim.player.equipped_skills[3] == "frost_nova"
        app.handle_unequip_skill(3)
        assert sim.player.equipped_skills[3] == ""

        # Esc 입력 -> 스킬 모달 닫기
        app._on_input("escape")
        assert app.hud._skills_open is False
        assert app.mode == GameMode.PLAYING


# ---------------------------------------------------------------------------
# 5. 중간보스/레어보스 HUD 보스 바(등급 배지·잔여 부하) & 미니맵 픽셀(seed=42 보호)
# ---------------------------------------------------------------------------


def test_p4_mid_rare_boss_hud_bar_and_minimap_pips_preserve_seed42() -> None:
    with load_with_render_stubs(["voxel_frontier.render.hud", "voxel_frontier.render.ui_theme"]) as (mods, env):
        hud_mod = mods["voxel_frontier.render.hud"]
        ui_theme = mods["voxel_frontier.render.ui_theme"]

        sim = _make_sim(seed=42)
        sim.mode = GameMode.PLAYING
        sy = sim.world.get_surface_y(0, 0)
        sim.player.pos = Vec3(0.5, float(sy) + 0.05, 0.5)
        sim.monsters.clear()

        hud = _make_hud(hud_mod)
        hud.show_playing()

        # 1) 중간보스 + 부하 2명 -> [중간보스] 배지 & 부하 수 표시
        mb = MonsterEntity("mb_hud", "goblin_warlord", Vec3(5.5, float(sy) + 0.05, 0.5), hp=280.0, max_hp=420.0, tier="mid_boss")
        e1 = MonsterEntity("e1", "goblin", Vec3(6.5, float(sy) + 0.05, 0.5), hp=45.0, max_hp=45.0, escort_leader_id="mb_hud")
        e2 = MonsterEntity("e2", "goblin", Vec3(6.5, float(sy) + 0.05, 1.5), hp=45.0, max_hp=45.0, escort_leader_id="mb_hud")
        sim.monsters = [mb, e1, e2]
        hud.update_hud(sim, 0.05)
        assert hud._boss_root.enabled is True
        assert tr("label.boss_tier_mid") in hud._boss_name_txt.text
        assert "2" in hud._boss_name_txt.text

        # 2) 레어보스 -> [레어보스] 배지 & 미니맵 금/보라 픽셀 + 엘리트 캠프 주황 픽셀 + seed=42 (3,0) 수역 픽셀 보존
        rb = MonsterEntity("rb_hud", "void_architect", Vec3(8.5, float(sy) + 0.05, 2.5), hp=900.0, max_hp=1800.0, tier="rare_boss")
        sim.monsters = [rb]
        sim.elite_camps["camp_mm"] = {
            "enemy_id": "goblin_warlord",
            "home_pos": [-8.5, float(sy), -6.5],
            "defeated_day": None,
            "respawn_ready": True,
        }
        hud._minimap_timer = 0.0
        hud.update_hud(sim, 0.05)
        assert tr("label.boss_tier_rare") in hud._boss_name_txt.text

        px = hud._minimap_img.load()
        assert px[3, 0] == ui_theme.MINIMAP_WATER_RGBA
        all_px = {px[x, y] for y in range(32) for x in range(32)}
        assert ui_theme.MINIMAP_ELITE_CAMP_RGBA in all_px
        assert (ui_theme.MINIMAP_RARE_BOSS_RGBA in all_px) or (ui_theme.MINIMAP_RARE_BOSS_ALT_RGBA in all_px)


# ---------------------------------------------------------------------------
# 6. Win10 성능(유휴 프레임 .text 쓰기 0회), Ursina 8.3 엄격 Button(on_click=None) 금지, Pause 8버튼
# ---------------------------------------------------------------------------


def test_p4_zero_steady_frame_text_writes_strict_button_click_kw_and_pause_8_buttons() -> None:
    with load_with_render_stubs(["voxel_frontier.render.hud"]) as (mods, env):
        hud_mod = mods["voxel_frontier.render.hud"]

        # Ursina 8.3 엄격 Button(on_click=None) 호출 거부 래퍼
        orig_btn = hud_mod.Button

        def _strict_button(*args, **kwargs):
            if "on_click" in kwargs and kwargs["on_click"] is None:
                raise TypeError("Ursina 8.3 rejects explicit Button(on_click=None)")
            return orig_btn(*args, **kwargs)

        hud_mod.Button = _strict_button
        try:
            sim = _make_sim()
            sim.mode = GameMode.PLAYING
            sy = sim.world.get_surface_y(0, 0)
            sim.player.pos = Vec3(0.5, float(sy) + 0.05, 0.5)
            sim.player.unlocked_skills = set(SKILLS.keys())
            sim.player.equipped_skills = ["whirlwind", "ground_slam", "vital_surge", "frost_nova"]
            status.apply_status(sim.player, "haste", 10.0)
            sim.active_chest_id = "c_strict"
            sim.chests["c_strict"] = [None] * CHEST_SIZE
            sim.active_settlement_id = sim.world.settlement_plan.settlement_by_id["start_city"].settlement_id

            hud = _make_hud(hud_mod)
            # 모든 모달(신규 show_skills 포함)에서 Button(on_click=None) 0건 검증
            hud.show_inventory(sim)
            hud.show_storage(sim)
            hud.show_shop(sim)
            hud.show_portal(sim)
            hud.show_inn(sim)
            hud.show_waypoint(sim)
            hud.show_skills(sim)
            hud.show_dead(sim)
            hud.show_paused()

            # Pause 메뉴 8개 와이드 버튼 불변식
            pause_btns = _all_buttons(hud.modal_root, orig_btn)
            wide_btns = [b for b in pause_btns if getattr(b, "scale_x", 0.0) >= 0.30]
            assert len(wide_btns) == 8

            # 유휴 프레임 play_root .text 쓰기 0회 (dirty-check 검증)
            hud.show_playing()
            hud.update_hud(sim, 0.0)
            text_nodes = [n for n in _walk_nodes(hud.play_root) if isinstance(n, hud_mod.Text)]
            assert len(text_nodes) >= 20

            writes: list[str] = []
            for tn in text_nodes:
                orig_cls = type(tn)
                break

            class _WriteSpyText(orig_cls):  # type: ignore[misc,valid-type]
                def __setattr__(self, name: str, value) -> None:
                    if name == "text":
                        writes.append(str(value))
                    super().__setattr__(name, value)

            for tn in text_nodes:
                tn.__class__ = _WriteSpyText
            writes.clear()

            # 동일 상태로 5회 연속 update_hud(dt=0.0) 호출 -> .text 쓰기 정확히 0회
            for _ in range(5):
                hud.update_hud(sim, 0.0)
            assert writes == [], f"유휴 프레임 .text 재할당 발생({len(writes)}건): {writes[:5]}"
        finally:
            hud_mod.Button = orig_btn
