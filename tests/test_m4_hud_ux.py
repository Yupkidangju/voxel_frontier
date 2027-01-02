"""Milestone M4 HUD/UX/i18n/미니맵 단위 및 스텁 검증 테스트."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
import sys
import types

from voxel_frontier.core.types import (
    BlockId,
    CHEST_SIZE,
    CHUNK_SIZE,
    GameMode,
    ItemStack,
    SEA_LEVEL,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import (
    BLOCKS,
    ENEMIES,
    ITEMS,
    MAX_UPGRADE_LEVEL,
    RECIPES,
    STRUCTURES,
    tr,
)
from voxel_frontier.game.entities import GravestoneEntity, MonsterEntity, VehicleEntity
from voxel_frontier.game.simulation import SimulationEngine


class _FakeColor:
    def __init__(self, r: float = 1.0, g: float = 1.0, b: float = 1.0, a: float = 1.0) -> None:
        self.r = float(r)
        self.g = float(g)
        self.b = float(b)
        self.a = float(a)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _FakeColor):
            return False
        return (self.r, self.g, self.b, self.a) == (other.r, other.g, other.b, other.a)


class _ColorNS:
    white = _FakeColor(1, 1, 1, 1)
    black = _FakeColor(0, 0, 0, 1)
    clear = _FakeColor(0, 0, 0, 0)
    red = _FakeColor(1, 0, 0, 1)
    green = _FakeColor(0, 1, 0, 1)
    blue = _FakeColor(0, 0, 1, 1)
    yellow = _FakeColor(1, 1, 0, 1)
    cyan = _FakeColor(0, 1, 1, 1)
    gray = _FakeColor(0.5, 0.5, 0.5, 1)
    orange = _FakeColor(1, 0.65, 0, 1)

    @staticmethod
    def rgba(r: float, g: float, b: float, a: float = 1.0) -> _FakeColor:
        return _FakeColor(r, g, b, a)

    @staticmethod
    def rgb32(r: int, g: int, b: int) -> _FakeColor:
        return _FakeColor(r / 255.0, g / 255.0, b / 255.0, 1.0)

    @staticmethod
    def rgba32(r: int, g: int, b: int, a: int = 255) -> _FakeColor:
        return _FakeColor(r / 255.0, g / 255.0, b / 255.0, a / 255.0)

    @staticmethod
    def hex(val: str) -> _FakeColor:
        raw = val.strip().lstrip("#")
        if len(raw) == 6:
            return _FakeColor(int(raw[0:2], 16) / 255.0, int(raw[2:4], 16) / 255.0, int(raw[4:6], 16) / 255.0, 1.0)
        return _FakeColor(1, 1, 1, 1)


class _FakeEntity:
    def __init__(self, parent=None, **kwargs) -> None:
        self.parent = parent
        self.children: list[_FakeEntity] = []
        self.enabled = kwargs.get("enabled", True)
        self.color = kwargs.get("color", _ColorNS.white)
        self.position = kwargs.get("position", (0.0, 0.0, 0.0))
        self.scale = kwargs.get("scale", (1.0, 1.0))
        self.scale_x = self.scale[0] if isinstance(self.scale, tuple) else float(self.scale)
        self.texture = kwargs.get("texture", None)
        self.destroyed = False
        if parent is not None and hasattr(parent, "children"):
            parent.children.append(self)

    def iter_descendants(self):
        for child in list(self.children):
            yield child
            yield from child.iter_descendants()


class _FakeText(_FakeEntity):
    default_font = ""
    default_resolution = 0.0
    size = 0.025

    def __init__(self, parent=None, text: str = "", **kwargs) -> None:
        super().__init__(parent=parent, **kwargs)
        self.text = text


class _FakeButton(_FakeEntity):
    def __init__(self, parent=None, text: str = "", on_click=None, disabled: bool = False, **kwargs) -> None:
        super().__init__(parent=parent, **kwargs)
        self.text = text
        self.text_color = kwargs.get("text_color", _ColorNS.white)
        self.highlight_color = kwargs.get("highlight_color", _ColorNS.gray)
        self.on_click = on_click
        self.disabled = bool(disabled)


class _FakeInputField(_FakeEntity):
    def __init__(self, parent=None, default_value: str = "", **kwargs) -> None:
        super().__init__(parent=parent, **kwargs)
        self.default_value = default_value
        self.text = default_value


class _FakeTexture:
    def __init__(self, source) -> None:
        self.source = source
        self._cached_image = source
        self.apply_count = 0

    def apply(self) -> None:
        self.apply_count += 1


def _fake_destroy(ent: _FakeEntity) -> None:
    ent.destroyed = True
    if ent.parent is not None and ent in ent.parent.children:
        ent.parent.children.remove(ent)


class _BgFakeText(_FakeText):
    """실제 Ursina 의 background_entity / create_background 동작을 흉내 내는 Text 스텁."""

    def __init__(self, parent=None, text: str = "", **kwargs) -> None:
        self.background_entity: _FakeEntity | None = None
        self.origin = kwargs.get("origin", (-0.5, 0.5))
        self.bg_calls: list[tuple[object, object]] = []
        super().__init__(parent=parent, text=text, **kwargs)
        if kwargs.get("background", False):
            self.create_background(padding=0.05, radius=0.1, color=_ColorNS.rgba(0.0, 0.0, 0.0, 0.66))

    def create_background(self, padding=0.05, radius=0.1, color=None) -> None:
        if self.background_entity is not None:
            _fake_destroy(self.background_entity)
        bg_col = color if color is not None else _ColorNS.rgba(0.0, 0.0, 0.0, 0.66)
        self.background_entity = _FakeEntity(parent=self, position=(0.0, 0.0, 0.01), color=bg_col)
        self.bg_calls.append((padding, radius))


def _load_hud_module(text_cls=None):
    """ursina 스텁을 격리 주입해 정적 import로 ui_theme 및 hud 모듈을 로드한다."""
    fake_ursina = types.ModuleType("ursina")
    fake_ursina.Entity = _FakeEntity
    fake_ursina.Text = text_cls if text_cls is not None else _FakeText
    fake_ursina.Button = _FakeButton
    fake_ursina.InputField = _FakeInputField
    fake_ursina.Texture = _FakeTexture
    fake_ursina.color = _ColorNS
    fake_ursina.destroy = _fake_destroy
    fake_ursina.camera = types.SimpleNamespace(ui=_FakeEntity())
    fake_ursina.application = types.SimpleNamespace(fonts_folder=None, quit=lambda: None)

    saved_ursina = sys.modules.get("ursina")
    saved_render = sys.modules.get("voxel_frontier.render")
    saved_theme = sys.modules.get("voxel_frontier.render.ui_theme")
    saved_hud = sys.modules.get("voxel_frontier.render.hud")
    vf_pkg = sys.modules.get("voxel_frontier")
    had_vf_render_attr = vf_pkg is not None and "render" in vf_pkg.__dict__
    saved_vf_render_attr = vf_pkg.__dict__["render"] if had_vf_render_attr else None
    had_theme_attr = saved_render is not None and "ui_theme" in saved_render.__dict__
    saved_theme_attr = saved_render.__dict__["ui_theme"] if had_theme_attr else None
    had_hud_attr = saved_render is not None and "hud" in saved_render.__dict__
    saved_hud_attr = saved_render.__dict__["hud"] if had_hud_attr else None

    try:
        sys.modules["ursina"] = fake_ursina
        sys.modules.pop("voxel_frontier.render.ui_theme", None)
        sys.modules.pop("voxel_frontier.render.hud", None)
        import voxel_frontier.render.ui_theme as theme_mod
        import voxel_frontier.render.hud as hud_mod

        return hud_mod, theme_mod
    finally:
        if saved_ursina is None:
            sys.modules.pop("ursina", None)
        else:
            sys.modules["ursina"] = saved_ursina
        if saved_theme is None:
            sys.modules.pop("voxel_frontier.render.ui_theme", None)
        else:
            sys.modules["voxel_frontier.render.ui_theme"] = saved_theme
        if saved_hud is None:
            sys.modules.pop("voxel_frontier.render.hud", None)
        else:
            sys.modules["voxel_frontier.render.hud"] = saved_hud
        if saved_render is None:
            sys.modules.pop("voxel_frontier.render", None)
        else:
            sys.modules["voxel_frontier.render"] = saved_render
            if had_theme_attr:
                setattr(saved_render, "ui_theme", saved_theme_attr)
            elif "ui_theme" in saved_render.__dict__:
                delattr(saved_render, "ui_theme")
            if had_hud_attr:
                setattr(saved_render, "hud", saved_hud_attr)
            elif "hud" in saved_render.__dict__:
                delattr(saved_render, "hud")
        vf_pkg_after = sys.modules.get("voxel_frontier")
        if vf_pkg_after is not None:
            if had_vf_render_attr:
                setattr(vf_pkg_after, "render", saved_vf_render_attr)
            elif "render" in vf_pkg_after.__dict__:
                delattr(vf_pkg_after, "render")


def _make_sim() -> SimulationEngine:
    meta = WorldMeta(
        schema_version=3,
        slot_id="slot_test",
        world_name="테스트 월드",
        seed=42,
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-02T00:00:00+00:00",
        day_number=1,
        time_of_day=0.2,
        play_seconds=120.0,
    )
    return SimulationEngine(meta)


def _clear_inventory(sim: SimulationEngine) -> None:
    sim.inventory.backpack = [None] * len(sim.inventory.backpack)
    sim.inventory.hotbar = [None] * len(sim.inventory.hotbar)
    for k in list(sim.inventory.equipment):
        sim.inventory.equipment[k] = None


def _make_hud(hud_mod, **extra):
    def _noop(*_args, **_kwargs):
        return None

    kwargs = dict(
        on_start_menu=_noop,
        on_quit=_noop,
        on_create_world=_noop,
        on_load_world=_noop,
        on_delete_world=_noop,
        on_resume=_noop,
        on_save_now=_noop,
        on_to_title=_noop,
        on_respawn=_noop,
        on_craft=_noop,
        on_select_hotbar=_noop,
        on_inv_click=_noop,
        on_chest_click=_noop,
    )
    kwargs.update(extra)
    return hud_mod.HudController(**kwargs)


def _all_texts(root: _FakeEntity) -> list[str]:
    out: list[str] = []
    if isinstance(root, _FakeText) or hasattr(root, "text"):
        txt = getattr(root, "text", None)
        if isinstance(txt, str):
            out.append(txt)
    for ch in root.iter_descendants():
        txt = getattr(ch, "text", None)
        if isinstance(txt, str):
            out.append(txt)
    return out


def _all_buttons(root: _FakeEntity) -> list[_FakeButton]:
    return [ch for ch in root.iter_descendants() if isinstance(ch, _FakeButton)]


def _place_structure(sim: SimulationEngine, st_id: str, st_type: str, x: int, y: int, z: int) -> None:
    sim.structures[(x, y, z)] = StructureInstance(
        struct_id=st_id,
        structure_type=st_type,
        x=x,
        y=y,
        z=z,
    )


def test_toast_fifo_max4_fade_and_expiry() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()

    for i in range(6):
        hud.show_toast(f"msg_{i}", duration=2.0)

    msgs = [t for t in _all_texts(hud.toast_root) if t.startswith("msg_")]
    assert msgs == ["msg_2", "msg_3", "msg_4", "msg_5"]

    hud.update_hud(sim, 1.8)
    nodes = [n for n in hud.toast_root.iter_descendants() if getattr(n, "text", "").startswith("msg_")]
    assert len(nodes) == 4
    assert all(n.color.a < 0.8 for n in nodes)

    hud.update_hud(sim, 0.4)
    assert not [n for n in hud.toast_root.iter_descendants() if n.enabled and getattr(n, "text", "").startswith("msg_")]


def test_open_inventory_alchemy_includes_crystal_sigil_and_all_8_tabs() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()

    hud.open_inventory(initial_category="alchemy", sim=sim)
    assert hud._craft_category == "alchemy"

    texts = " ".join(_all_texts(hud.modal_root))
    assert tr("item.crystal_sigil") in texts
    assert tr("item.hp_potion") in texts

    btn_texts = [b.text for b in _all_buttons(hud.modal_root)]
    for cid in ("all", "basic", "station", "build", "smelt", "cook", "alchemy", "gear"):
        assert tr(f"cat.{cid}") in btn_texts

    hud.open_inventory(initial_category="gear", sim=sim)
    gear_texts = " ".join(_all_texts(hud.modal_root))
    assert tr("item.wood_bow") in gear_texts or tr("item.stone_sword") in gear_texts


def test_korean_truncation_zero_collisions_items_and_structures() -> None:
    item_full = [tr(idef.name_key).replace(" ", "") for idef in ITEMS.values()]
    assert len(item_full) == len(set(item_full)), "ITEMS 전체명 충돌"
    for n in (4, 5):
        item_seen: dict[str, list[str]] = {}
        for iid, idef in ITEMS.items():
            short = tr(idef.name_key).replace(" ", "")[:n]
            item_seen.setdefault(short, []).append(iid)
        assert not {k: v for k, v in item_seen.items() if len(v) > 1}, f"ITEMS n={n} 충돌"

    for n in (3, 4, 5):
        struct_seen: dict[str, list[str]] = {}
        for sid, sdef in STRUCTURES.items():
            short = tr(sdef.name_key).replace(" ", "")[:n]
            struct_seen.setdefault(short, []).append(sid)
        assert not {k: v for k, v in struct_seen.items() if len(v) > 1}, f"STRUCTURES n={n} 충돌"


def test_craft_availability_ratios_and_disabled_reasons() -> None:
    hud_mod, _ = _load_hud_module()
    crafted: list[str] = []
    hud = _make_hud(hud_mod, on_craft=crafted.append)
    sim = _make_sim()
    _clear_inventory(sim)
    sim.inventory.add_item("planks", 2)

    # 건축 탭에서 craft_wood_wall (planks 4개 필요) 의 2/4 → 4/4 비율 전환과 비활성 사유 검증
    hud.open_inventory(initial_category="build", sim=sim)
    texts = " ".join(_all_texts(hud.modal_root))
    assert "2/4" in texts
    assert tr("label.craft_need_mats") in texts
    assert tr("label.craft_need_station", station=tr("struct.workbench")) in texts

    craft_btns = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.craft")]
    assert craft_btns
    assert all(b.disabled is True for b in craft_btns)

    # 제작 가능 상태: planks 4개 추가
    sim.inventory.add_item("planks", 2)
    hud.open_inventory(initial_category="build", sim=sim)
    texts2 = " ".join(_all_texts(hud.modal_root))
    assert "4/4" in texts2
    enabled_btns = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.craft") and not b.disabled]
    assert enabled_btns
    assert enabled_btns[0].on_click is not None
    enabled_btns[0].on_click()
    assert len(crafted) == 1


def test_upgrade_info_gating_deltas_and_maxed() -> None:
    hud_mod, _ = _load_hud_module()
    upgraded: list[str] = []
    hud = _make_hud(hud_mod, on_upgrade_gear=upgraded.append)
    sim = _make_sim()
    _clear_inventory(sim)

    # 작업대 없음 + 재료 없음
    hud.show_inventory(sim)
    up_btns = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.enhance")]
    assert len(up_btns) == 3
    assert all(b.disabled is True for b in up_btns)
    assert tr("label.upgrade_need_station") in " ".join(_all_texts(hud.modal_root))

    # 작업대 설치 + 재료 충분 -> 활성화 + 스탯 증가량 표기
    px, py, pz = int(sim.player.pos.x), int(sim.player.pos.y), int(sim.player.pos.z)
    _place_structure(sim, "wb_1", "workbench", px + 1, py, pz)
    sim.inventory.add_item("copper_ingot", 2)
    hud.show_inventory(sim)
    joined = " ".join(_all_texts(hud.modal_root))
    assert "공격력 +4" in joined
    assert "채굴력 +0.25" in joined
    assert "방어력 +4" in joined
    up_btns = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.enhance")]
    assert all(not b.disabled for b in up_btns)
    up_btns[0].on_click()
    assert upgraded == ["weapon"]

    # 최대 강화 상태
    sim.player.gear_upgrades["weapon"] = MAX_UPGRADE_LEVEL
    hud.show_inventory(sim)
    joined_max = " ".join(_all_texts(hud.modal_root))
    assert tr("label.upgrade_maxed", max_lv=MAX_UPGRADE_LEVEL) in joined_max
    up_btns_max = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.enhance")]
    assert up_btns_max[0].disabled is True


def test_tooltip_renders_desc_and_structured_stats() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()

    cases = (
        ("crystal_sword", [tr("desc.crystal_sword"), "공격력 42"]),
        ("crystal_armor", [tr("desc.crystal_armor"), "방어력 38"]),
        ("iron_pickaxe", [tr("desc.iron_pickaxe"), "채굴력 3.2"]),
        ("hearty_stew", [tr("desc.hearty_stew"), "체력 +52", "허기 +70", "공격×1.25"]),
        ("crystal_sigil", [tr("desc.crystal_sigil"), tr("enemy.crystal_lord"), tr("biome.ancient_crystal")]),
    )
    for item_id, expected_tokens in cases:
        hud._selected_info_id = item_id
        hud.show_inventory(sim)
        joined = " ".join(_all_texts(hud.modal_root))
        for tok in expected_tokens:
            assert tok in joined, f"{item_id}: 누락된 툴팁 토큰 {tok}"

    # 레시피 상세 버튼 클릭 시 선택 아이템 갱신
    hud._selected_info_id = None
    hud.open_inventory(initial_category="smelt", sim=sim)
    info_btns = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.info")]
    assert info_btns
    info_btns[-1].on_click()
    smelt_outputs = {r.output_item for r in RECIPES if r.category == "smelt"}
    assert hud._selected_info_id in smelt_outputs
    assert tr(ITEMS[hud._selected_info_id].desc_key) in " ".join(_all_texts(hud.modal_root))


def test_storage_modal_deposit_all_guards_and_callback() -> None:
    hud_mod, _ = _load_hud_module()
    deposited: list[bool] = []
    hud = _make_hud(hud_mod, on_deposit_all=lambda: deposited.append(True))
    sim = _make_sim()
    _clear_inventory(sim)
    sim.active_chest_id = "c1"
    sim.chests["c1"] = [None] * CHEST_SIZE

    # 백팩 비어 있음 -> 안내 토스트, 콜백 미호출
    hud.show_storage(sim)
    joined = " ".join(_all_texts(hud.modal_root))
    assert tr("label.hotbar_storage_hint") in joined
    assert f"{tr('label.storage')} (0/{CHEST_SIZE})" in joined
    dep_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.deposit_all")][0]
    dep_btn.on_click()
    assert deposited == []
    assert tr("toast.backpack_empty") in _all_texts(hud.toast_root)

    # 보관함 꽉 참(머지 불가) -> 가득 참 토스트
    sim.chests["c1"] = [ItemStack("cobblestone", 99) for _ in range(CHEST_SIZE)]
    sim.inventory.backpack[0] = ItemStack("berry", 3)
    hud.show_storage(sim)
    dep_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.deposit_all")][0]
    dep_btn.on_click()
    assert deposited == []
    assert tr("toast.chest_full") in _all_texts(hud.toast_root)

    # 부분 스택 머지 가능 -> 콜백 호출 허용
    sim.chests["c1"][0] = ItemStack("berry", 5)
    hud.show_storage(sim)
    dep_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.deposit_all")][0]
    dep_btn.on_click()
    assert deposited == [True]


def test_playing_hud_vitals_buffed_atk_boss_raid_tracker_interact_skills() -> None:
    hud_mod, _ = _load_hud_module()
    used_skills: list[str] = []
    hud = _make_hud(hud_mod, on_use_skill=used_skills.append)
    sim = _make_sim()
    sim.mode = GameMode.PLAYING
    px, py, pz = int(sim.player.pos.x), int(sim.player.pos.y), int(sim.player.pos.z)

    # 증표 제단 3종 설치 -> 챔피언 가호 + effective_max_hp 반영
    _place_structure(sim, "fp1", "forest_pedestal", px + 2, py, pz)
    _place_structure(sim, "mp1", "mountain_pedestal", px + 3, py, pz)
    _place_structure(sim, "cp1", "crystal_pedestal", px + 4, py, pz)

    # 공격/이속 버프 분리 활성
    sim.player.buff_attack_mult = 1.25
    sim.player.buff_attack_timer = 12.0
    sim.player.buff_speed_mult = 1.20
    sim.player.buff_speed_timer = 6.0

    # 보스 + 습격 적 추가 + 낚시 활성
    sim.monsters.append(MonsterEntity("b1", "forest_guardian", Vec3(px + 5, py, pz), Vec3(0, 0, 0), 300.0, 680.0, boss_phase=2))
    sim.monsters.append(MonsterEntity("r1", "goblin", Vec3(px + 4, py, pz), Vec3(0, 0, 0), 40.0, 48.0, is_raider=True))
    sim.clock.raid_active = True
    sim.clock.raid_damage_taken = 0.0
    sim.fishing.active = True
    sim.fishing.phase = "bite"
    sim.player.skill_cooldowns["whirlwind"] = 2.5
    sim.player.stamina = 10.0  # ground_slam(32), vital_surge(20) 부족

    hud.update_hud(sim, 0.016)
    all_t = " ".join(_all_texts(hud.play_root))
    assert tr("label.hp") in all_t
    assert tr("label.stamina") in all_t
    assert tr("label.hunger") in all_t
    assert f"/{int(sim.effective_max_hp())}" in hud._hp_txt.text
    assert tr("label.tracker_champion") in all_t
    assert hud._buff_atk_txt.enabled and "공격 +12s" in hud._buff_atk_txt.text
    assert hud._buff_spd_txt.enabled and "이속 +6s" in hud._buff_spd_txt.text
    assert hud._boss_root.enabled and tr("enemy.forest_guardian") in hud._boss_name_txt.text
    assert hud._raid_root.enabled and "1마리" in hud._raid_txt.text and tr("label.raid_flawless") in hud._raid_txt.text
    assert hud._interact_txt.enabled and "입질" in hud._interact_txt.text
    assert hud._active_item_txt.enabled and hud._active_item_txt.text == tr(ITEMS[sim.active_item_stack().item_id].name_key)

    # 스킬 버튼 클릭 및 쿨타임/스태미나 표시
    skill_btns = [btn for _, _, btn in hud._skill_btns]
    assert "2.5s" in skill_btns[0].text
    assert "스태미나 32" in skill_btns[1].text
    skill_btns[2].on_click()
    assert used_skills == ["vital_surge"]

    # on_use_skill 미연결 시 키 힌트 토스트 폴백 확인
    hud.on_use_skill = None
    skill_btns[2].on_click()
    assert tr("toast.skill_key_hint", hotkey="C") in _all_texts(hud.toast_root)


def test_toggle_milestones_and_modal_flag_resets() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()

    # sim 없이 호출해도 정상 렌더링
    hud.toggle_milestones()
    assert hud._milestones_open is True
    assert tr("label.milestones_title") in _all_texts(hud.modal_root)
    hud.toggle_milestones()
    assert hud._milestones_open is False
    assert not hud.modal_root.children

    # sim 연결 후 보스/마일스톤 모두 표시
    sim.player.defeated_bosses.append("forest_guardian")
    hud.toggle_milestones(sim)
    joined = " ".join(_all_texts(hud.modal_root))
    assert tr("label.boss_done") in joined
    assert tr("milestone.first_timber.title") in joined

    # 다른 모달 열기 시 플래그 리셋
    hud.show_paused()
    assert hud._milestones_open is False
    hud.toggle_milestones(sim)
    hud.show_title()
    assert hud._milestones_open is False


def test_show_victory_modal_stats_and_continue() -> None:
    hud_mod, _ = _load_hud_module()
    resumed: list[bool] = []
    hud = _make_hud(hud_mod, on_resume=lambda: resumed.append(True))
    sim = _make_sim()
    sim.player.defeated_bosses = ["forest_guardian", "mountain_golem_boss", "crystal_lord"]
    sim.clock.day_number = 7

    hud.show_victory_modal(sim)
    joined = " ".join(_all_texts(hud.modal_root))
    assert "프론티어" in joined and "토벌" in joined and "7일차" in joined and "3/3" in joined

    cont = [b for b in _all_buttons(hud.modal_root) if "계속" in b.text][0]
    cont.on_click()
    assert hud._victory_open is False
    assert not hud.modal_root.children
    assert resumed == [True]


def test_world_select_pagination_meta_default_name_and_confirm_clear() -> None:
    @dataclass
    class _RichMeta(WorldMeta):
        level: int | None = 5
        defeated_bosses: list[str] | None = None

    hud_mod, _ = _load_hud_module()
    created: list[tuple[str, int | None]] = []
    hud = _make_hud(hud_mod, on_create_world=lambda name, seed: created.append((name, seed)))

    slots = [
        _RichMeta(
            schema_version=3,
            slot_id=f"s{i}",
            world_name=f"월드_{i}",
            seed=100 + i,
            created_at="2026-01-01T00:00:00+00:00",
            updated_at=f"2026-02-0{i + 1}T00:00:00+00:00",
            day_number=i + 1,
            play_seconds=3720.0 if i == 0 else 120.0 * (i + 1),
            level=5 if i == 0 else None,
            defeated_bosses=["forest_guardian"] if i == 0 else None,
        )
        for i in range(7)
    ]
    hud.show_world_select(slots)
    p1 = " ".join(_all_texts(hud.screen_root))
    assert "월드_0" in p1 and "월드_6" not in p1
    assert "2026-02-01" in p1 and "1시간 02분" in p1 and "Lv.5" in p1 and "보스 1/3" in p1

    # 신규 월드 기본 이름이 ko.json world.default_name 과 일치
    fields = [c for c in hud.screen_root.iter_descendants() if isinstance(c, _FakeInputField)]
    assert fields[0].default_value == tr("world.default_name")
    fields[0].text = ""
    create_btn = [b for b in _all_buttons(hud.screen_root) if b.text == tr("btn.create_world")][0]
    create_btn.on_click()
    assert created == [(tr("world.default_name"), None)]

    # 삭제 확인 상태가 뒤로 버튼에서 초기화됨
    hud._confirm_delete_slot = "s0"
    back_btn = [b for b in _all_buttons(hud.screen_root) if b.text == tr("btn.back")][0]
    back_btn.on_click()
    assert hud._confirm_delete_slot is None

    # 페이지 이동
    hud.show_world_select(slots)
    next_btn = [b for b in _all_buttons(hud.screen_root) if b.text == tr("btn.next")][0]
    next_btn.on_click()
    p2 = " ".join(_all_texts(hud.screen_root))
    assert "월드_6" in p2


def test_show_waypoint_pagination_biome_distance_and_empty_single_hints() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()

    hud.show_waypoint(sim)
    assert tr("label.waypoint_empty") in _all_texts(hud.modal_root)

    _place_structure(sim, "wp0", "waypoint_obelisk", 0, 16, 4)
    hud.show_waypoint(sim)
    assert tr("label.waypoint_single") in _all_texts(hud.modal_root)

    for i in range(1, 8):
        _place_structure(sim, f"wp{i}", "waypoint_obelisk", i * 5, 16, 4)
    hud.show_waypoint(sim)
    p1 = " ".join(_all_texts(hud.modal_root))
    assert "35" not in p1
    assert re.search(r"\b\d+m\b", p1)

    next_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.next")][0]
    next_btn.on_click()
    p2 = " ".join(_all_texts(hud.modal_root))
    assert "30" in p2 and "35" in p2


def test_show_dead_gravestone_guard() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    sim.player.pos = Vec3(45.5, 17.0, -33.5)

    sim.gravestones.clear()
    hud.show_dead(sim)
    empty_t = " ".join(_all_texts(hud.modal_root))
    assert tr("label.dead_no_gravestone") in empty_t
    assert "45" not in empty_t and "-33" not in empty_t

    sim.gravestones.append(GravestoneEntity("g1", Vec3(12.2, 17.0, -8.7), [ItemStack("planks", 4)]))
    hud.show_dead(sim)
    with_t = " ".join(_all_texts(hud.modal_root))
    assert "12" in with_t and "-8" in with_t and "45" not in with_t


def test_show_paused_settings_and_keybinds_overlay() -> None:
    hud_mod, _ = _load_hud_module()
    sfx_calls: list[float] = []
    bgm_calls: list[float] = []
    fs_calls: list[int] = []
    fps_calls: list[int] = []
    hud = _make_hud(
        hud_mod,
        on_sfx_volume=sfx_calls.append,
        on_bgm_volume=bgm_calls.append,
        on_toggle_fullscreen=lambda: (fs_calls.append(1) or True),
        on_toggle_fps=lambda: (fps_calls.append(1) or True),
    )

    assert hud._fps_enabled is False
    hud.show_paused()
    minus_btns = [b for b in _all_buttons(hud.modal_root) if b.text == "-"]
    assert len(minus_btns) == 2
    minus_btns[0].on_click()
    assert sfx_calls == [0.75]
    minus_btns = [b for b in _all_buttons(hud.modal_root) if b.text == "-"]
    minus_btns[1].on_click()
    assert bgm_calls == [0.75]

    fs_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.fullscreen_off")][0]
    fs_btn.on_click()
    assert fs_calls == [1] and hud._fullscreen is True

    fps_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.fps_off")][0]
    fps_btn.on_click()
    assert fps_calls == [1] and hud._fps_enabled is True

    kb_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.keybinds")][0]
    kb_btn.on_click()
    assert hud._keybinds_open is True
    assert tr("label.keybinds_title") in _all_texts(hud.modal_root)

    back_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.back")][0]
    back_btn.on_click()
    assert hud._keybinds_open is False
    assert tr("label.paused") in _all_texts(hud.modal_root)


def test_clear_transient_state_resets_everything() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    hud._last_sim = sim
    hud._confirm_delete_slot = "slot_x"
    hud._world_page = 2
    hud._waypoint_page = 1
    hud._craft_page = 3
    hud._craft_category = "cook"
    hud._selected_info_id = "iron_sword"
    hud.toggle_milestones(sim)
    hud.show_toast("임시 토스트", duration=5.0)
    hud.flash_hurt()

    hud.clear_transient_state()
    assert hud._confirm_delete_slot is None
    assert hud._milestones_open is False
    assert hud._victory_open is False
    assert hud._keybinds_open is False
    assert hud._selected_info_id is None
    assert hud._world_page == 0 and hud._waypoint_page == 0 and hud._craft_page == 0
    assert hud._craft_category == "all"
    assert hud._last_sim is None
    assert not hud.modal_root.children
    assert not hud.toast_root.children
    assert hud._hurt_flash_timer == 0.0


def test_minimap_deltas_markers_biome_palette_cache_and_compass() -> None:
    hud_mod, theme_mod = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    cx, cz = int(sim.player.pos.x), int(sim.player.pos.z)

    # 첫 렌더링
    hud._refresh_minimap(sim)
    assert hud._minimap_tex.apply_count == 1
    assert hud._minimap_north_txt.text == tr("label.compass_n")
    assert hud._minimap_biome_hint_txt.enabled is True
    assert "수정" in hud._minimap_biome_hint_txt.text
    key_before = hud._minimap_cache_key

    # 동일 상태 재호출 시 캐시 키 유지
    hud._refresh_minimap(sim)
    assert hud._minimap_cache_key == key_before
    assert hud._minimap_tex.apply_count == 2

    # 델타(다리 판자) 반영 시 캐시 키 무효화 및 픽셀 색상 변경
    wx, wz = cx + 6, cz + 6
    ck = sim.world.chunk_key(wx // CHUNK_SIZE, wz // CHUNK_SIZE)
    sim.world.deltas.setdefault(ck, {})[f"{wx},40,{wz}"] = int(BlockId.BRIDGE_PLANK)

    # 마커 등록: 유적 보물 상자, 시설, 제단, 탈것, 부활 앵커, 묘비, 적, 보스
    _place_structure(sim, "loot_ruin_1", "chest", cx + 12, 16, cz)
    _place_structure(sim, "wb_1", "workbench", cx - 12, 16, cz)
    _place_structure(sim, "ped_1", "forest_pedestal", cx, 16, cz - 12)
    sim.vehicles["v1"] = VehicleEntity("v1", "minecart", Vec3(cx - 12, 16, cz + 12))
    sim.player.respawn_anchor = Vec3(cx + 12, 16, cz + 12)
    sim.gravestones.append(GravestoneEntity("g1", Vec3(cx, 16, cz + 15), []))
    sim.monsters.append(MonsterEntity("m1", "slime", Vec3(cx - 15, 16, cz - 12), Vec3(0, 0, 0), 20.0, 32.0))
    sim.monsters.append(MonsterEntity("b1", "forest_guardian", Vec3(cx + 15, 16, cz - 12), Vec3(0, 0, 0), 500.0, 680.0))

    hud._refresh_minimap(sim)
    assert hud._minimap_cache_key != key_before
    px = hud._minimap_img.load()
    assert px[16, 16] == theme_mod.MINIMAP_PLAYER_RGBA
    assert px[18, 14] == (*BLOCKS[BlockId.BRIDGE_PLANK].base_color, 255)
    assert px[20, 16] == theme_mod.MINIMAP_RUIN_LOOT_RGBA
    assert px[12, 16] == theme_mod.MINIMAP_STATION_RGBA
    assert px[16, 20] == theme_mod.MINIMAP_PEDESTAL_RGBA
    assert px[12, 12] == theme_mod.MINIMAP_VEHICLE_RGBA
    assert px[20, 12] == theme_mod.MINIMAP_ANCHOR_RGBA
    assert px[16, 11] == theme_mod.MINIMAP_GRAVESTONE_RGBA
    assert px[11, 20] == theme_mod.MINIMAP_ENEMY_RGBA
    assert px[21, 20] == theme_mod.MINIMAP_BOSS_RGBA

    # 미니맵 크기 토글 시 나침반/방향 라벨 동기화 확인
    pos_before = hud._minimap_north_txt.position
    hud.toggle_minimap_size()
    assert hud._minimap_north_txt.position != pos_before


def _pos_z(ent: _FakeEntity) -> float:
    pos = ent.position
    return float(pos[2]) if len(pos) >= 3 else 0.0


def test_world_select_nonfinite_playtime_invalid_bosses_and_page_turn_clears_confirm() -> None:
    @dataclass
    class _DuckMeta(WorldMeta):
        level: object = None
        defeated_bosses: object = None

    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)

    for bad_sec in (float("nan"), float("inf"), float("-inf"), -12.0, True, "bad"):
        slot = _DuckMeta(
            schema_version=3,
            slot_id="s_bad",
            world_name="테스트월드",
            seed=7,
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-02T00:00:00+00:00",
            day_number=1,
            play_seconds=bad_sec,  # type: ignore[arg-type]
            level=5,
            defeated_bosses="abc",
        )
        hud.show_world_select([slot])
        texts = " ".join(_all_texts(hud.screen_root))
        assert tr("label.play_time_min", m=0, s=0) in texts
        assert "Lv.5" in texts
        assert "보스" not in texts

    # level=None, defeated_bosses="abc"/bool/frozenset/음수 케이스 안전 렌더링 + 2줄 레이아웃 확인
    mixed = [
        _DuckMeta(
            schema_version=3,
            slot_id="s0",
            world_name="월드0",
            seed=1,
            created_at="",
            updated_at="2026-03-01T00:00:00+00:00",
            day_number=2,
            time_of_day=0.2,
            play_seconds=60.0,
            level=None,
            defeated_bosses="abc",
        ),
        _DuckMeta(
            schema_version=3,
            slot_id="s1",
            world_name="월드1",
            seed=2,
            created_at="",
            updated_at="2026-03-02T00:00:00+00:00",
            day_number=3,
            time_of_day=0.2,
            play_seconds=60.0,
            level=True,
            defeated_bosses=frozenset({"forest_guardian", "crystal_lord"}),
        ),
        _DuckMeta(
            schema_version=3,
            slot_id="s2",
            world_name="월드2",
            seed=3,
            created_at="",
            updated_at="2026-03-03T00:00:00+00:00",
            day_number=4,
            time_of_day=0.2,
            play_seconds=60.0,
            level=7,
            defeated_bosses=-3,
        ),
        *[
            _DuckMeta(
                schema_version=3,
                slot_id=f"s{i}",
                world_name=f"월드{i}",
                seed=i,
                created_at="",
                updated_at="2026-03-04T00:00:00+00:00",
                day_number=1,
                time_of_day=0.2,
                play_seconds=60.0,
            )
            for i in range(3, 7)
        ],
    ]
    hud.show_world_select(mixed)
    row_nodes = [c for c in hud.screen_root.iter_descendants() if isinstance(c, _FakeText) and "월드0" in c.text]
    assert row_nodes and "\n" in row_nodes[0].text
    joined = " ".join(_all_texts(hud.screen_root))
    assert "보스 2/3" in joined
    assert "보스 0/3" in joined

    # 삭제 확인 상태가 다음/이전 페이지 전환 시 모두 해제됨
    del_btn = [b for b in _all_buttons(hud.screen_root) if b.text == tr("btn.delete")][0]
    del_btn.on_click()
    assert hud._confirm_delete_slot == "s0"
    next_btn = [b for b in _all_buttons(hud.screen_root) if b.text == tr("btn.next")][0]
    next_btn.on_click()
    assert hud._confirm_delete_slot is None

    del_btn2 = [b for b in _all_buttons(hud.screen_root) if b.text == tr("btn.delete")][0]
    del_btn2.on_click()
    assert hud._confirm_delete_slot == "s5"
    prev_btn = [b for b in _all_buttons(hud.screen_root) if b.text == tr("btn.prev")][0]
    prev_btn.on_click()
    assert hud._confirm_delete_slot is None


def test_toast_dt_duration_guards_short_fade_and_background_entity_fade() -> None:
    hud_mod, _ = _load_hud_module(text_cls=_BgFakeText)
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    sim.mode = GameMode.PLAYING

    # 비유한/bool duration -> 기본 2.6초, 음수 finite -> 0.1초 클램프
    hud.show_toast("inf_msg", duration=float("inf"))
    assert hud._toast_queue[-1][1] == 2.6
    hud.show_toast("bool_msg", duration=True)  # type: ignore[arg-type]
    assert hud._toast_queue[-1][1] == 2.6
    hud.show_toast("neg_msg", duration=-5.0)
    assert hud._toast_queue[-1][1] == 0.1

    # 음수/NaN dt 방어 + background_entity 비누적 알파 페이드 검증
    hud.clear_transient_state()
    hud.show_toast("bg_fade", duration=2.0)
    hud.flash_hurt()
    hud.update_hud(sim, -5.0)
    assert hud._toast_queue[0][1] <= 2.0
    assert hud._hurt_flash_timer <= 0.25
    assert 0.0 <= hud._hurt_flash.color.a <= 1.0

    hud.update_hud(sim, float("nan"))
    assert math.isfinite(hud._toast_queue[0][1])
    assert math.isfinite(hud._hurt_flash_timer)
    assert 0.0 <= hud._hurt_flash.color.a <= 1.0

    # 1.6초 경과 -> 남은 0.4초 / fade_window 0.8초 = alpha 0.5, 배경 알파 0.33 (재갱신해도 비누적)
    hud.update_hud(sim, 1.6)
    node = hud._toast_nodes[0]
    assert isinstance(node, _BgFakeText) and node.background_entity is not None
    assert math.isclose(node.color.a, 0.5, abs_tol=1e-4)
    assert math.isclose(node.background_entity.color.a, 0.33, abs_tol=1e-4)
    hud.update_hud(sim, 0.0)
    assert math.isclose(node.background_entity.color.a, 0.33, abs_tol=1e-4)
    assert node.bg_calls[-1][0] == (0.03, 0.012)

    # 짧은 duration (0.05s) 연속 선형 페이드 검증 (계단 점프 없음)
    assert math.isclose(hud_mod._toast_alpha(0.02, 0.05), 1.0, abs_tol=1e-4)
    assert math.isclose(hud_mod._toast_alpha(0.01, 0.05), 0.5, abs_tol=1e-4)

    # 6종 동적 배경 Text 갱신 시 create_background 재호출 검증
    sim.player.buff_attack_timer = 0.2
    sim.player.buff_attack_mult = 1.25
    sim.player.buff_speed_timer = 0.2
    sim.player.buff_speed_mult = 1.20
    sim.fishing.active = True
    sim.fishing.phase = "wait"
    hud.update_hud(sim, 0.016)
    assert hud._buff_atk_txt.enabled and "+1s" in hud._buff_atk_txt.text
    assert hud._buff_spd_txt.enabled and "+1s" in hud._buff_spd_txt.text
    assert len(hud._buff_atk_txt.bg_calls) >= 2
    assert len(hud._status_badge.bg_calls) >= 2
    assert len(hud._active_item_txt.bg_calls) >= 2


def test_storage_missing_and_stale_chest_show_unavailable_toast() -> None:
    hud_mod, _ = _load_hud_module()
    deposited: list[bool] = []
    hud = _make_hud(hud_mod, on_deposit_all=lambda: deposited.append(True))
    sim = _make_sim()
    _clear_inventory(sim)
    sim.inventory.backpack[0] = ItemStack("berry", 3)

    # active_chest_id 없음 / 미존재 ID -> chest_unavailable (chest_full 아님)
    for bad_id in (None, "missing_chest"):
        hud.clear_transient_state()
        sim.active_chest_id = bad_id
        hud.show_storage(sim)
        dep_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.deposit_all")][0]
        dep_btn.on_click()
        assert deposited == []
        toasts = _all_texts(hud.toast_root)
        assert tr("toast.chest_unavailable") in toasts
        assert tr("toast.chest_full") not in toasts

    # 보관함 연 뒤 철거(삭제)된 상태의 버튼 클릭 -> stale 클로저 없이 chest_unavailable
    hud.clear_transient_state()
    sim.active_chest_id = "c1"
    sim.chests["c1"] = [None] * CHEST_SIZE
    hud.show_storage(sim)
    dep_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.deposit_all")][0]
    sim.chests.pop("c1")
    sim.active_chest_id = None
    dep_btn.on_click()
    assert deposited == []
    toasts = _all_texts(hud.toast_root)
    assert tr("toast.chest_unavailable") in toasts
    assert tr("toast.chest_full") not in toasts


def test_waypoint_empty_resets_page_and_pause_mute_fallback() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()

    for i in range(13):
        _place_structure(sim, f"wp_{i}", "waypoint_obelisk", i * 5, 16, 4)
    hud.show_waypoint(sim)
    next_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.next")][0]
    next_btn.on_click()
    next_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.next")][0]
    next_btn.on_click()
    assert hud._waypoint_page == 2

    sim.structures.clear()
    hud.show_waypoint(sim)
    assert hud._waypoint_page == 0

    for i in range(7):
        _place_structure(sim, f"wpn_{i}", "waypoint_obelisk", i * 5, 16, 4)
    hud.show_waypoint(sim)
    assert hud._waypoint_page == 0
    assert tr("label.page_indicator", page=1, total=2) in _all_texts(hud.modal_root)

    # show_paused: on_toggle_mute=None 일 때 로컬 음소거 상태 토글
    assert hud._is_muted is False
    hud.show_paused()
    mute_btn = [b for b in _all_buttons(hud.modal_root) if b.text == tr("btn.mute_off")][0]
    mute_btn.on_click()
    assert hud._is_muted is True
    assert tr("btn.mute_on") in [b.text for b in _all_buttons(hud.modal_root)]


def test_tooltip_copper_pickaxe_precision_upgrade_2line_and_empty_eq_disabled() -> None:
    hud_mod, _ = _load_hud_module()
    unequipped: list[str] = []
    hud = _make_hud(hud_mod, on_unequip=unequipped.append)
    sim = _make_sim()
    _clear_inventory(sim)

    hud._selected_info_id = "copper_pickaxe"
    hud.show_inventory(sim)
    joined = " ".join(_all_texts(hud.modal_root))
    assert "채굴력 2.75" in joined and "채굴력 2.8" not in joined

    hud._selected_info_id = "iron_axe"
    hud.show_inventory(sim)
    assert "채굴력 3" in " ".join(_all_texts(hud.modal_root))

    # 작업대 없음 상태에서도 강화 meta_txt 는 2줄로 delta·비용·스테이션 필요 문구를 함께 표시
    meta_nodes = [
        c for c in hud.modal_root.iter_descendants()
        if isinstance(c, _FakeText) and tr("label.upgrade_need_station") in c.text
    ]
    assert len(meta_nodes) == 3
    assert all("\n" in n.text and "0/2" in n.text for n in meta_nodes)
    assert any("공격력 +4" in n.text for n in meta_nodes)

    # 빈 장비 슬롯(7슬롯)은 disabled=True, on_click=None
    eq_btns = [b for b in _all_buttons(hud.modal_root) if tr("label.eq_default") in b.text]
    assert len(eq_btns) == 7
    assert all(b.disabled is True and b.on_click is None for b in eq_btns)
    assert unequipped == []

    # 장비 장착 시 해제 버튼 활성화
    sim.inventory.equipment["weapon"] = ItemStack("iron_sword", 1)
    hud.show_inventory(sim)
    w_btn = [b for b in _all_buttons(hud.modal_root) if b.text.startswith(tr("label.eq_weapon"))][0]
    assert w_btn.disabled is False and w_btn.on_click is not None
    w_btn.on_click()
    assert unequipped == ["weapon"]


def test_z_order_nested_panels_dead_wrap_recipe_and_hotbar_scales() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()

    # 레이어 z-정렬 불변식 (작은 z가 앞쪽)
    play_min_z = min(_pos_z(c) for c in hud.play_root.iter_descendants())
    assert _pos_z(hud.modal_root) < play_min_z
    assert _pos_z(hud.toast_root) < _pos_z(hud.modal_root) - 0.05
    assert _pos_z(hud._hurt_flash) < _pos_z(hud.toast_root)

    # 핫바 텍스트 z 분리 및 scale 0.52
    assert all(t.scale == 0.52 and _pos_z(t) < 0.0 for t in hud._hotbar_texts)

    # show_dead 오버레이 월드 z < play_min_z, 2줄 줄바꿈 및 scale 0.72
    sim.gravestones.clear()
    hud.show_dead(sim)
    overlay_z = max(_pos_z(hud.modal_root) + _pos_z(c) for c in hud.modal_root.children if not isinstance(c, (_FakeText, _FakeButton)))
    assert overlay_z < play_min_z
    dead_desc = [c for c in hud.modal_root.iter_descendants() if isinstance(c, _FakeText) and "유지됩니다." in c.text][0]
    assert "\n" in dead_desc.text and dead_desc.scale == 0.72

    # 중첩 패널 z < 외부 패널 bg z (show_world_select, show_inventory 툴팁)
    slot = WorldMeta(3, "s0", "월드", 1, "", "2026-01-01T00:00:00+00:00", 1, 10.0)
    hud.show_world_select([slot])
    ws_quads = [c for c in hud.screen_root.children if not isinstance(c, (_FakeText, _FakeButton, _FakeInputField))]
    outer_bg_z = 0.010
    assert any(_pos_z(q) < outer_bg_z for q in ws_quads)

    hud.show_inventory(sim)
    inv_quads = [c for c in hud.modal_root.children if not isinstance(c, (_FakeText, _FakeButton, _FakeInputField))]
    assert any(_pos_z(q) < outer_bg_z for q in inv_quads)
    recipe_nodes = [c for c in hud.modal_root.iter_descendants() if isinstance(c, _FakeText) and "×" in c.text and "(" in c.text]
    assert recipe_nodes and all(0.52 <= n.scale <= 0.58 for n in recipe_nodes)


def test_unknown_catalog_ids_and_stale_buff_mult_safe() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    sim.mode = GameMode.PLAYING
    _clear_inventory(sim)

    # 알 수 없는 아이템이 인벤토리/보관함에 있어도 안전 렌더
    sim.inventory.backpack[0] = ItemStack("unknown_item_x", 5)
    sim.inventory.hotbar[0] = ItemStack("unknown_item_y", 2)
    sim.active_chest_id = "c_unk"
    sim.chests["c_unk"] = [ItemStack("unknown_item_z", 1)] + [None] * (CHEST_SIZE - 1)
    hud.show_inventory(sim)
    hud.show_storage(sim)

    # 알 수 없는 몬스터 및 만료된 버프 배율 안전 처리
    sim.player.buff_attack_timer = 0.0
    sim.player.buff_attack_mult = 2.0
    base_atk = max(1, round(sim.player.base_attack))
    sim.clock.raid_active = True
    sim.monsters.append(MonsterEntity("u1", "unknown_mob", Vec3(0, 16, 0), Vec3(0, 0, 0), 10.0, 10.0, is_raider=True))
    hud.update_hud(sim, 0.016)
    assert f"ATK {base_atk} " in hud._atk_txt.text
    assert "0마리" in hud._raid_txt.text
    hud._refresh_minimap(sim)


def test_minimap_hardening_deltas_chest_nan_plot_and_clear_resets_timer() -> None:
    hud_mod, theme_mod = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    cx, cz = int(sim.player.pos.x), int(sim.player.pos.z)

    # 기준 렌더링
    hud._refresh_minimap(sim)
    base_key = hud._minimap_cache_key
    base_px = hud._minimap_img.copy().load()

    # 유효하지 않은 청크 키/블록 ID -> 캐시 무효화 없음
    ck = sim.world.chunk_key(cx // CHUNK_SIZE, cz // CHUNK_SIZE)
    sim.world.deltas["bad_key"] = {"0,16,0": int(BlockId.COBBLESTONE)}
    sim.world.deltas["1" + "0" * 400 + ",0"] = {"0,16,0": int(BlockId.COBBLESTONE)}
    sim.world.deltas.setdefault(ck, {})[f"{cx},16,{cz}"] = 9999
    hud._refresh_minimap(sim)
    assert hud._minimap_cache_key == base_key

    # 초대형 좌표(>= 10**309) 델타 -> OverflowError 없이 안전 무시
    huge_x = "1" + "0" * 400
    sim.world.deltas[ck][f"{huge_x},16,{cz}"] = int(BlockId.COBBLESTONE)
    hud._refresh_minimap(sim)
    assert hud._minimap_img.load()[16, 16] == theme_mod.MINIMAP_PLAYER_RGBA

    # 지하 비-AIR 델타와 지상 위(h+2) AIR 델타는 표면을 덮어쓰거나 어둡게 만들지 않음
    dry_sample: tuple[int, int, int, int, int] | None = None
    water_sample: tuple[int, int, int, int] | None = None
    for my in range(32):
        wz = cz + (16 - my) * 3
        for mx in range(32):
            if abs(mx - 16) <= 2 and abs(my - 16) <= 2:
                continue
            wx = cx + (mx - 16) * 3
            _, col_h, col_river = sim.world.generator.sample_column(wx, wz)
            if dry_sample is None and not col_river and col_h > SEA_LEVEL:
                dry_sample = (mx, my, wx, wz, col_h)
            elif water_sample is None and col_h < SEA_LEVEL:
                water_sample = (mx, my, wx, wz)
            if dry_sample is not None and water_sample is not None:
                break
        if dry_sample is not None and water_sample is not None:
            break

    assert dry_sample is not None and water_sample is not None
    dmx, dmy, dry_wx, dry_wz, dry_h = dry_sample
    d_ck = sim.world.chunk_key(dry_wx // CHUNK_SIZE, dry_wz // CHUNK_SIZE)
    orig_dry_px = base_px[dmx, dmy]
    sim.world.deltas.setdefault(d_ck, {})[f"{dry_wx},{dry_h - 3},{dry_wz}"] = int(BlockId.COBBLESTONE)
    sim.world.deltas[d_ck][f"{dry_wx},{dry_h + 2},{dry_wz}"] = int(BlockId.AIR)
    hud._refresh_minimap(sim)
    assert hud._minimap_img.load()[dmx, dmy] == orig_dry_px

    # 수면 위(y=SEA_LEVEL) 다리 판자 델타는 표시되고, 수면 AIR 델타는 물을 어둡게 만들지 않음
    wmx, wmy, wwx, wwz = water_sample
    w_ck = sim.world.chunk_key(wwx // CHUNK_SIZE, wwz // CHUNK_SIZE)
    sim.world.deltas.setdefault(w_ck, {})[f"{wwx},{SEA_LEVEL},{wwz}"] = int(BlockId.AIR)
    hud._refresh_minimap(sim)
    assert hud._minimap_img.load()[wmx, wmy] == theme_mod.MINIMAP_WATER_RGBA
    sim.world.deltas[w_ck][f"{wwx},{SEA_LEVEL},{wwz}"] = int(BlockId.BRIDGE_PLANK)
    hud._refresh_minimap(sim)
    assert hud._minimap_img.load()[wmx, wmy] == (*BLOCKS[BlockId.BRIDGE_PLANK].base_color, 255)

    # 플레이어 설치 보관함("chest") 마커 및 NaN 좌표 마커 방어 (3x3 플레이어 마커 외부)
    _place_structure(sim, "player_chest_1", "chest", cx + 9, 16, cz + 9)
    sim.monsters.append(MonsterEntity("m_nan", "slime", Vec3(float("nan"), 16.0, float("inf")), Vec3(0, 0, 0), 10.0, 10.0))
    hud._refresh_minimap(sim)
    assert hud._minimap_img.load()[19, 13] == theme_mod.MINIMAP_CHEST_RGBA

    # clear_transient_state 가 미니맵 타이머와 캐시도 초기화
    hud._minimap_timer = 0.42
    hud.clear_transient_state()
    assert hud._minimap_timer == 0.0
    assert hud._minimap_cache_key is None
    assert hud._minimap_base_img is None


def test_korean_truncation_extended_catalogs() -> None:
    for table_name, coll in (("ENEMIES", ENEMIES),):
        for n in (3, 4, 5):
            seen: dict[str, list[str]] = {}
            for eid, edef in coll.items():
                short = tr(edef.name_key).replace(" ", "")[:n]
                seen.setdefault(short, []).append(eid)
            assert not {k: v for k, v in seen.items() if len(v) > 1}, f"{table_name} n={n} 충돌"


def test_minimap_north_label_z_separation_normal_and_expanded() -> None:
    hud_mod, _ = _load_hud_module(text_cls=_BgFakeText)
    hud = _make_hud(hud_mod)

    for expanded in (False, True):
        if expanded:
            hud.toggle_minimap_size()
        north_z = _pos_z(hud._minimap_north_txt)
        bg = hud._minimap_north_txt.background_entity
        assert bg is not None
        bg_world_z = north_z + _pos_z(bg)
        minimap_z = _pos_z(hud._minimap_ent)
        assert math.isclose(north_z, -0.015, abs_tol=1e-9)
        assert math.isclose(bg_world_z, -0.005, abs_tol=1e-9)
        assert bg_world_z < minimap_z
        assert north_z > -0.070


def test_hostile_player_pos_and_buff_finiteness_guards() -> None:
    hud_mod, _ = _load_hud_module(text_cls=_BgFakeText)
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    sim.mode = GameMode.PLAYING
    _clear_inventory(sim)
    base_atk = max(1, round(sim.player.base_attack))

    hostile_coords = (10**309, -10**309, float("nan"), float("inf"), float("-inf"), True)
    for bad_val in hostile_coords:
        sim.player.pos = Vec3(bad_val, bad_val, bad_val)  # type: ignore[arg-type]
        hud.update_hud(sim, 0.016)
        hud._refresh_minimap(sim)
        assert "X 0  Y 0  Z 0" == hud._coord_txt.text

    # 정상 위치 복원 후 buff_attack_timer=inf 및 buff_attack_mult=nan/inf/-2.0 검증
    sim.player.pos = Vec3(0.0, 17.0, 0.0)
    sim.player.buff_attack_timer = float("inf")
    sim.player.buff_attack_mult = 2.0
    hud.update_hud(sim, 0.016)
    assert hud._buff_atk_txt.enabled is False
    assert f"ATK {base_atk} " in hud._atk_txt.text

    for bad_mult in (float("nan"), float("inf"), float("-inf"), -2.0, 0.0):
        sim.player.buff_attack_timer = 5.0
        sim.player.buff_attack_mult = bad_mult
        hud.update_hud(sim, 0.016)
        assert f"ATK {base_atk} " in hud._atk_txt.text
        assert hud._buff_atk_txt.enabled is True
        assert "×1.00" in hud._buff_atk_txt.text

    # buff_speed_timer=inf 도 숨김 처리
    sim.player.buff_speed_timer = float("inf")
    sim.player.buff_speed_mult = float("nan")
    hud.update_hud(sim, 0.016)
    assert hud._buff_spd_txt.enabled is False


def test_milestones_boss_header_uses_dynamic_boss_total() -> None:
    from voxel_frontier.game.simulation import BossStatus

    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()

    five_bosses = [
        BossStatus(
            boss_id=f"boss_{i}",
            biome_id="meadow_river",
            totem_item_id="forest_totem",
            pedestal_item_id="forest_pedestal",
            defeated=(i < 2),
            pedestal_placed=False,
        )
        for i in range(5)
    ]
    sim.boss_progress = lambda: five_bosses  # type: ignore[method-assign]
    hud.toggle_milestones(sim)
    joined = " ".join(_all_texts(hud.modal_root))
    assert "2/5" in joined
    assert "0/5" in joined
    assert "/3" not in joined


def test_minimap_malformed_pos_str_preserves_cache_and_skips_rebuild() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    sim.mode = GameMode.PLAYING
    cx, cz = int(sim.player.pos.x), int(sim.player.pos.z)
    ck = sim.world.chunk_key(cx // CHUNK_SIZE, cz // CHUNK_SIZE)

    orig_sample = sim.world.generator.sample_column
    sample_calls = 0

    def _counting_sample(wx: int, wz: int):
        nonlocal sample_calls
        sample_calls += 1
        return orig_sample(wx, wz)

    sim.world.generator.sample_column = _counting_sample  # type: ignore[method-assign]
    hud._minimap_timer = 0.0
    hud.update_hud(sim, 0.016)
    base_key = hud._minimap_cache_key
    calls_after_init = sample_calls
    applies_after_init = hud._minimap_tex.apply_count
    assert 0 <= calls_after_init <= 32 * 32

    bad_pos_keys = (
        "10000000000000000000000000000",
        "-1000000000000000000000000000",
        "0,1000000000000000000000000000",
        "0,16,1000000000000000000000000000",
        f"{cx},{'1' + '0' * 400},{cz}",
        "True,16,0",
        "0,True,0",
        "0.5,16,0",
        "0,16.0,0",
        "bad,pos",
        "1,2,3,4",
        None,
        (0, 16, 0),
    )
    bucket = sim.world.deltas.setdefault(ck, {})
    for pk in bad_pos_keys:
        bucket[pk] = int(BlockId.COBBLESTONE)  # type: ignore[index]

    # 스로틀 창 내 update_hud 호출 -> apply_count 유지
    hud.update_hud(sim, 0.016)
    assert hud._minimap_tex.apply_count == applies_after_init
    # 직접 _refresh_minimap 호출 -> 캐시 키 불변 및 32x32 sample_column 재빌드 0회
    hud._refresh_minimap(sim)
    assert hud._minimap_cache_key == base_key
    assert sample_calls == calls_after_init


def test_minimap_dry_river_bank_uses_ground_color() -> None:
    from voxel_frontier.data.catalog import BIOMES

    hud_mod, theme_mod = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    cx, cz = int(sim.player.pos.x), int(sim.player.pos.z)

    bank_sample: tuple[int, int, int, int, object] | None = None
    for my in range(32):
        wz = cz + (16 - my) * 3
        for mx in range(32):
            if abs(mx - 16) <= 2 and abs(my - 16) <= 2:
                continue
            wx = cx + (mx - 16) * 3
            biome, h, is_river = sim.world.generator.sample_column(wx, wz)
            if is_river and h > SEA_LEVEL:
                bank_sample = (mx, my, wx, wz, biome)
                break
        if bank_sample is not None:
            break

    if bank_sample is None:
        # 시드 42 주변에 마른 강변이 없을 경우 generator 계약을 직접 스텁 검증
        mx, my, wx, wz, biome = 22, 16, cx + 18, cz, sim.world.get_biome(cx + 18, cz)
        orig_sample = sim.world.generator.sample_column
        sim.world.generator.sample_column = (  # type: ignore[method-assign]
            lambda x, z: (biome, SEA_LEVEL + 3, True) if (x, z) == (wx, wz) else orig_sample(x, z)
        )
    else:
        mx, my, wx, wz, biome = bank_sample
        bcx, lx = divmod(wx, CHUNK_SIZE)
        bcz, lz = divmod(wz, CHUNK_SIZE)
        raw = sim.world.generator.generate_chunk_blocks(bcx, bcz)
        idx = (SEA_LEVEL * CHUNK_SIZE + lz) * CHUNK_SIZE + lx
        assert raw[idx] != BlockId.WATER

    hud._refresh_minimap(sim)
    expected_rgba = hud_mod._hex_to_rgba(BIOMES[biome].ground_color)
    got_rgba = hud._minimap_img.load()[mx, my]
    assert got_rgba == expected_rgba
    assert got_rgba != theme_mod.MINIMAP_WATER_RGBA


def test_duck_meta_rejects_bytes_float_str_neg_level_and_toast_alpha_nan() -> None:
    @dataclass
    class _DuckMeta(WorldMeta):
        level: object = None
        defeated_bosses: object = None

    hud_mod, _ = _load_hud_module(text_cls=_BgFakeText)
    hud = _make_hud(hud_mod)

    cases = (
        (-3, b"2"),
        (b"4", bytearray(b"2")),
        ("2.5", "2.5"),
    )
    for lv_val, boss_val in cases:
        slot = _DuckMeta(
            schema_version=3,
            slot_id="s_duck",
            world_name="덕타입",
            seed=1234,
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-02T00:00:00+00:00",
            day_number=2,
            play_seconds=b"120",  # type: ignore[arg-type]
            level=lv_val,
            defeated_bosses=boss_val,
        )
        hud.show_world_select([slot])
        joined = " ".join(_all_texts(hud.screen_root))
        assert "Lv." not in joined
        assert "보스" not in joined
        assert tr("label.play_time_min", m=0, s=0) in joined

    # _apply_toast_alpha 직접 NaN / inf / 음수 입력 시 0.0 으로 클램프
    node = _BgFakeText(parent=hud.toast_root, text="alpha_test", background=True)
    for bad_alpha in (float("nan"), float("inf"), float("-inf"), -1.0, True):
        hud_mod._apply_toast_alpha(node, bad_alpha)  # type: ignore[arg-type]
        assert node.color.a == 0.0
        assert node.background_entity is not None and node.background_entity.color.a == 0.0


def test_strict_pos_guards_recovery_and_modal_coords() -> None:
    hud_mod, _ = _load_hud_module(text_cls=_BgFakeText)
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    sim.mode = GameMode.PLAYING
    _clear_inventory(sim)
    _place_structure(sim, "wp_home", "waypoint_obelisk", 20, 17, 20)

    # 정상 기준 렌더 후 비정상 좌표(문자열/None/결측 속성) 차단 확인
    sim.player.pos = Vec3(10.0, 17.0, 10.0)
    hud._minimap_timer = 0.0
    hud.update_hud(sim, 0.016)
    base_map_key = hud._minimap_cache_key
    assert hud._coord_txt.text == "X 10  Y 17  Z 10"

    hostile_pos_objs: tuple[object, ...] = (
        Vec3("10", "10", "10"),  # type: ignore[arg-type]
        None,
        types.SimpleNamespace(),
        types.SimpleNamespace(x=10.0, z=10.0),
        types.SimpleNamespace(x=10.0, y=17.0),
        types.SimpleNamespace(y=17.0, z=10.0),
    )
    for bad_pos in hostile_pos_objs:
        sim.player.pos = bad_pos  # type: ignore[assignment]
        hud.update_hud(sim, 0.016)
        hud._refresh_minimap(sim)
        assert hud._coord_txt.text == "X 0  Y 0  Z 0"
        assert hud._boss_root.enabled is False
        assert hud._interact_txt.enabled is False
        assert hud._minimap_cache_key == base_map_key

    # player.pos 속성 자체 결측
    orig_player = sim.player
    sim.player = types.SimpleNamespace()  # type: ignore[assignment]
    hud._refresh_minimap(sim)
    assert hud._minimap_cache_key == base_map_key
    sim.player = orig_player

    # 정상 좌표 복원 시 즉시 회복
    sim.player.pos = Vec3(24.0, 17.0, 32.0)
    hud._minimap_timer = 0.0
    hud.update_hud(sim, 0.016)
    assert hud._coord_txt.text == "X 24  Y 17  Z 32"
    assert hud._minimap_cache_key is not None and hud._minimap_cache_key[:2] == (24, 32)

    # show_waypoint 비정상 player.pos -> 거리 생략 및 무예외
    for bad_wp_pos in (
        Vec3(float("nan"), 17.0, 0.0),
        Vec3(10**309, 17.0, 0.0),  # type: ignore[arg-type]
        Vec3(float("inf"), 17.0, 0.0),
        Vec3("10", "10", "10"),  # type: ignore[arg-type]
        None,
    ):
        sim.player.pos = bad_wp_pos  # type: ignore[assignment]
        hud.show_waypoint(sim)
        joined = " ".join(_all_texts(hud.modal_root))
        assert "(X 20, Y 17, Z 20)" in joined
        assert "m  (" not in joined

    # show_dead 비정상 gravestone.pos -> label.dead_no_gravestone 폴백
    for bad_gpos in (
        Vec3(float("inf"), 16.0, 0.0),
        Vec3(float("nan"), 16.0, 0.0),
        None,
    ):
        sim.gravestones = [GravestoneEntity("g_bad", bad_gpos, [])]  # type: ignore[arg-type]
        hud.show_dead(sim)
        joined = " ".join(_all_texts(hud.modal_root))
        assert tr("label.dead_no_gravestone") in joined


def test_buff_attack_mult_overflow_and_toast_bg_color_none() -> None:
    hud_mod, _ = _load_hud_module(text_cls=_BgFakeText)
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    sim.mode = GameMode.PLAYING
    _clear_inventory(sim)
    base_atk = max(1, round(sim.player.base_attack))

    # 1e308 배율 곱셈 오버플로 시 배지 숨김 및 기본 ATK 유지
    sim.player.buff_attack_timer = 12.0
    sim.player.buff_attack_mult = 1e308
    hud.update_hud(sim, 0.016)
    assert f"ATK {base_atk} " in hud._atk_txt.text
    assert hud._buff_atk_txt.enabled is False
    assert hud._buff_atk_txt.text == ""

    # background_entity.color 가 None 이어도 AttributeError 없이 알파 갱신
    node = _BgFakeText(parent=hud.toast_root, text="none_bg", background=True)
    node.background_entity.color = None  # type: ignore[union-attr]
    hud_mod._apply_toast_alpha(node, 0.5)
    assert math.isclose(node.color.a, 0.5, abs_tol=1e-9)
    assert node.background_entity.color is None  # type: ignore[union-attr]


def test_minimap_canonical_keys_ownership_and_height_bounds() -> None:
    hud_mod, _ = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    sim.mode = GameMode.PLAYING
    sim.player.pos = Vec3(0.0, 17.0, 0.0)
    hud._minimap_timer = 0.0
    hud.update_hud(sim, 0.016)
    base_key = hud._minimap_cache_key
    applies_after_init = hud._minimap_tex.apply_count

    # 비정규 청크 키, 비정규 pos_str, 잘못된 청크 소유권, 범위 밖 wy 모두 차단
    bridge_bid = int(BlockId.BRIDGE_PLANK)
    bad_deltas = {
        " 0, 0 ": {"9,25,9": bridge_bid},
        "+0,+0": {"9,25,9": bridge_bid},
        "-0,0": {"9,25,9": bridge_bid},
        "0,0": {
            "1, 2, 3": bridge_bid,
            "1_0,15,0": bridge_bid,
            "\u0661,\u0661\u0665,\u0662": bridge_bid,
            "1,15,2\n": bridge_bid,
            "30,25,30": bridge_bid,
            "0,0,0": bridge_bid,
            "0,-5,0": bridge_bid,
            "0,48,0": bridge_bid,
            "0,15,-0": bridge_bid,
            "00,15,0": bridge_bid,
        },
    }
    for ck_bad, entries_bad in bad_deltas.items():
        bucket = sim.world.deltas.setdefault(ck_bad, {})
        bucket.update(entries_bad)
    hud.update_hud(sim, 0.016)
    assert hud._minimap_tex.apply_count == applies_after_init
    hud._refresh_minimap(sim)
    assert hud._minimap_cache_key == base_key

    # 정규 키 + 올바른 청크 소유권 + 유효 높이(1 <= wy < 48) 델타만 정상 표시
    sim.world.deltas.setdefault("0,0", {})["9,25,9"] = bridge_bid
    hud._refresh_minimap(sim)
    assert hud._minimap_cache_key != base_key
    assert hud._minimap_img.load()[19, 13] == (*BLOCKS[BlockId.BRIDGE_PLANK].base_color, 255)


def test_minimap_exact_sea_level_dry_sand_and_bridge_seed42() -> None:
    from voxel_frontier.data.catalog import BIOMES

    hud_mod, theme_mod = _load_hud_module()
    hud = _make_hud(hud_mod)
    sim = _make_sim()
    assert sim.meta.seed == 42
    sim.player.pos = Vec3(0.0, 17.0, 0.0)
    cx, cz = 0, 0

    shore_sample: tuple[int, int, int, int, object] | None = None
    water_sample: tuple[int, int, int, int] | None = None
    for my in range(32):
        wz = cz + (16 - my) * 3
        for mx in range(32):
            if abs(mx - 16) <= 2 and abs(my - 16) <= 2:
                continue
            wx = cx + (mx - 16) * 3
            biome, h, _ = sim.world.generator.sample_column(wx, wz)
            if shore_sample is None and h == SEA_LEVEL:
                shore_sample = (mx, my, wx, wz, biome)
            elif water_sample is None and h < SEA_LEVEL:
                water_sample = (mx, my, wx, wz)
            if shore_sample is not None and water_sample is not None:
                break
        if shore_sample is not None and water_sample is not None:
            break

    assert shore_sample is not None and water_sample is not None
    smx, smy, swx, swz, sbiome = shore_sample
    wmx, wmy, wwx, wwz = water_sample

    # 실제 시드 42 생성 지형에서 h == SEA_LEVEL 은 WATER 가 없고, h < SEA_LEVEL 은 WATER 존재
    sbcx, slx = divmod(swx, CHUNK_SIZE)
    sbcz, slz = divmod(swz, CHUNK_SIZE)
    sraw = sim.world.generator.generate_chunk_blocks(sbcx, sbcz)
    assert sraw[(SEA_LEVEL * CHUNK_SIZE + slz) * CHUNK_SIZE + slx] == BlockId.SAND
    wbcx, wlx = divmod(wwx, CHUNK_SIZE)
    wbcz, wlz = divmod(wwz, CHUNK_SIZE)
    wraw = sim.world.generator.generate_chunk_blocks(wbcx, wbcz)
    assert wraw[(SEA_LEVEL * CHUNK_SIZE + wlz) * CHUNK_SIZE + wlx] == BlockId.WATER

    hud._refresh_minimap(sim)
    expected_ground = hud_mod._hex_to_rgba(BIOMES[sbiome].ground_color)
    assert hud._minimap_img.load()[smx, smy] == expected_ground
    assert hud._minimap_img.load()[smx, smy] != theme_mod.MINIMAP_WATER_RGBA
    assert hud._minimap_img.load()[wmx, wmy] == theme_mod.MINIMAP_WATER_RGBA

    # h == SEA_LEVEL 모래를 AIR 로 파면 어두워지고, 물 위 y=15 다리 판자는 다리 색상으로 표시
    s_ck = sim.world.chunk_key(sbcx, sbcz)
    w_ck = sim.world.chunk_key(wbcx, wbcz)
    sim.world.deltas.setdefault(s_ck, {})[f"{swx},{SEA_LEVEL},{swz}"] = int(BlockId.AIR)
    sim.world.deltas.setdefault(w_ck, {})[f"{wwx},{SEA_LEVEL + 1},{wwz}"] = int(BlockId.BRIDGE_PLANK)
    hud._refresh_minimap(sim)
    dark_ground = (int(expected_ground[0] * 0.72), int(expected_ground[1] * 0.72), int(expected_ground[2] * 0.72), expected_ground[3])
    assert hud._minimap_img.load()[smx, smy] == dark_ground
    assert hud._minimap_img.load()[wmx, wmy] == (*BLOCKS[BlockId.BRIDGE_PLANK].base_color, 255)
