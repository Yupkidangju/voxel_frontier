"""한국어 UI/HUD·메뉴·인벤토리·제작·보관함·미니맵 렌더러.

Spec: designs.md §3, §4
"""

from __future__ import annotations

from typing import Callable

from PIL import Image, ImageDraw
from ursina import Button, Entity, InputField, Text, Texture, camera, color, destroy

from voxel_frontier.core.math_utils import deterministic_seed
from voxel_frontier.core.types import BiomeId, CHEST_SIZE, GameMode, HOTBAR_SIZE, INVENTORY_SIZE, WorldMeta
from voxel_frontier.data.catalog import BIOMES, ITEMS, RECIPES, SKILLS, tr
from voxel_frontier.game.crafting import can_craft
from voxel_frontier.game.entities import xp_to_next_level
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render.ui_theme import (
    ACCENT_CRAFT,
    ACCENT_DANGER,
    BG_PANEL,
    BG_PANEL_DARK,
    BORDER_GOLD,
    BORDER_PANEL,
    BTN_DEFAULT,
    BTN_DISABLED,
    HP_BAR,
    HUNGER_BAR,
    STAMINA_BAR,
    TEXT_MUTED,
    TEXT_PRIMARY,
    XP_BAR,
    hex_color,
)


def _short_name(name: str, max_len: int = 5) -> str:
    clean = name.replace(" ", "")
    return clean[:max_len]


def _make_panel(parent: Entity, scale: tuple[float, float], pos: tuple[float, float], bg=BG_PANEL, border=BORDER_PANEL) -> Entity:
    outer = Entity(parent=parent, model="quad", scale=(scale[0] + 0.006, scale[1] + 0.006), position=(pos[0], pos[1], 0.02), color=border)
    inner = Entity(parent=parent, model="quad", scale=scale, position=(pos[0], pos[1], 0.01), color=bg)
    return inner


class HudController:
    def __init__(
        self,
        on_start_menu: Callable[[], None],
        on_quit: Callable[[], None],
        on_create_world: Callable[[str, int | None], None],
        on_load_world: Callable[[str], None],
        on_delete_world: Callable[[str], None],
        on_resume: Callable[[], None],
        on_save_now: Callable[[], None],
        on_to_title: Callable[[], None],
        on_respawn: Callable[[], None],
        on_craft: Callable[[str], None],
        on_select_hotbar: Callable[[int], None],
        on_inv_click: Callable[[str, int], None],
        on_chest_click: Callable[[int], None],
        on_waypoint_teleport: Callable[[str], None] | None = None,
        on_upgrade_gear: Callable[[str], None] | None = None,
        on_toggle_mute: Callable[[], bool] | None = None,
        on_unequip: Callable[[str], None] | None = None,
    ) -> None:
        self.on_start_menu = on_start_menu
        self.on_quit = on_quit
        self.on_create_world = on_create_world
        self.on_load_world = on_load_world
        self.on_delete_world = on_delete_world
        self.on_resume = on_resume
        self.on_save_now = on_save_now
        self.on_to_title = on_to_title
        self.on_respawn = on_respawn
        self.on_craft = on_craft
        self.on_select_hotbar = on_select_hotbar
        self.on_inv_click = on_inv_click
        self.on_chest_click = on_chest_click
        self.on_waypoint_teleport = on_waypoint_teleport
        self.on_upgrade_gear = on_upgrade_gear
        self.on_toggle_mute = on_toggle_mute
        self.on_unequip = on_unequip
        self._is_muted = False

        self.root = Entity(parent=camera.ui)
        self.screen_root = Entity(parent=self.root)
        self.play_root = Entity(parent=self.root, enabled=False)
        self.toast_root = Entity(parent=self.root)
        self.modal_root = Entity(parent=self.root)

        self._toast_text = Text(
            parent=self.toast_root,
            text="",
            position=(0, 0.36),
            origin=(0, 0),
            scale=1.05,
            color=BORDER_GOLD,
            background=True,
        )
        self._toast_text.enabled = False
        self._toast_timer = 0.0

        self._confirm_delete_slot: str | None = None
        self._craft_page = 0
        self._craft_category = "all"
        self._minimap_expanded = False
        self._minimap_timer = 0.0
        self._minimap_img = Image.new("RGBA", (32, 32), (22, 27, 38, 255))
        self._minimap_base_img: Image.Image | None = None
        self._minimap_cache_key: tuple[int, int, int] | None = None
        self._minimap_tex = Texture(self._minimap_img)

        self._hurt_flash = Entity(
            parent=self.root,
            model="quad",
            scale=(2.0, 1.2),
            position=(0, 0, -0.05),
            color=color.rgba32(220, 38, 38, 0),
        )
        self._hurt_flash_timer = 0.0

        self._build_playing_hud()

    def _clear_children(self, parent: Entity) -> None:
        for child in list(parent.children):
            destroy(child)

    def show_toast(self, text: str, duration: float = 2.6) -> None:
        self._toast_text.text = text
        self._toast_text.enabled = True
        self._toast_timer = duration

    def flash_hurt(self) -> None:
        self._hurt_flash_timer = 0.25

    def toggle_minimap_size(self) -> None:
        self._minimap_expanded = not self._minimap_expanded
        if self._minimap_expanded:
            self._minimap_ent.scale = (0.30, 0.30)
            self._minimap_ent.position = (0.68, 0.16, 0.0)
        else:
            self._minimap_ent.scale = (0.16, 0.16)
            self._minimap_ent.position = (0.76, 0.24, 0.0)

    def _build_playing_hud(self) -> None:
        # 좌상단 상태 카드 (하단 XP 바 여백 확보)
        _make_panel(self.play_root, (0.36, 0.225), (-0.67, 0.36))
        self._lv_txt = Text(parent=self.play_root, text="Lv.1", position=(-0.83, 0.445), scale=0.95, color=BORDER_GOLD)
        self._atk_txt = Text(parent=self.play_root, text="", position=(-0.72, 0.445), scale=0.80, color=TEXT_MUTED)
        self._buff_txt = Text(parent=self.play_root, text="", position=(-0.83, 0.225), scale=0.72, color=STAMINA_BAR, background=True)
        self._buff_txt.enabled = False

        # 상단 중앙 보스 HP 바
        self._boss_root = Entity(parent=self.play_root, enabled=False)
        _make_panel(self._boss_root, (0.58, 0.072), (0, 0.435), bg=BG_PANEL_DARK, border=ACCENT_DANGER)
        self._boss_name_txt = Text(parent=self._boss_root, text="", position=(0, 0.452), origin=(0, 0), scale=0.82, color=BORDER_GOLD)
        Entity(parent=self._boss_root, model="quad", scale=(0.52, 0.022), position=(0, 0.418, 0.005), color=color.hex("#0F172A"))
        self._boss_hp_fill = Entity(parent=self._boss_root, model="quad", scale=(0.52, 0.022), position=(-0.26, 0.418, 0.002), origin=(-0.5, 0), color=color.hex("#A855F7"))

        # 중앙 하단 상태 배지 (낚시 / 탈것) & 채굴 진행 바
        self._status_badge = Text(parent=self.play_root, text="", position=(0, -0.225), origin=(0, 0), scale=0.88, color=BORDER_GOLD, background=True)
        self._status_badge.enabled = False
        self._mine_root = Entity(parent=self.play_root, enabled=False)
        Entity(parent=self._mine_root, model="quad", scale=(0.24, 0.018), position=(0, -0.185, 0.006), color=color.hex("#0F172A"))
        self._mine_fill = Entity(parent=self._mine_root, model="quad", scale=(0.24, 0.014), position=(-0.12, -0.185, 0.002), origin=(-0.5, 0), color=BORDER_GOLD)

        def make_bar(y: float, bar_col) -> tuple[Entity, Text]:
            Entity(parent=self.play_root, model="quad", scale=(0.24, 0.022), position=(-0.63, y, 0.005), color=color.hex("#0F172A"))
            fill = Entity(parent=self.play_root, model="quad", scale=(0.24, 0.022), position=(-0.75, y, 0.002), origin=(-0.5, 0), color=bar_col)
            txt = Text(parent=self.play_root, text="", position=(-0.83, y + 0.011), scale=0.72, color=TEXT_PRIMARY)
            return fill, txt

        self._hp_fill, self._hp_txt = make_bar(0.398, HP_BAR)
        self._st_fill, self._st_txt = make_bar(0.358, STAMINA_BAR)
        self._hg_fill, self._hg_txt = make_bar(0.318, HUNGER_BAR)
        self._xp_fill, self._xp_txt = make_bar(0.280, XP_BAR)

        # 우상단 정보 카드 + 미니맵
        _make_panel(self.play_root, (0.32, 0.12), (0.69, 0.405))
        self._day_txt = Text(parent=self.play_root, text="", position=(0.55, 0.44), scale=0.92, color=TEXT_PRIMARY)
        self._biome_txt = Text(parent=self.play_root, text="", position=(0.55, 0.40), scale=0.82, color=BORDER_GOLD)
        self._coord_txt = Text(parent=self.play_root, text="", position=(0.55, 0.365), scale=0.76, color=TEXT_MUTED)

        self._minimap_ent = Entity(
            parent=self.play_root,
            model="quad",
            texture=self._minimap_tex,
            scale=(0.16, 0.16),
            position=(0.76, 0.24, 0.0),
        )

        # 하단 건축 모드 배지 & 조작 힌트 (가독성 배경 추가)
        Entity(parent=self.play_root, model="quad", scale=(0.38, 0.032), position=(0, -0.325, 0.008), color=BG_PANEL)
        self._build_badge = Text(parent=self.play_root, text="", position=(0, -0.325), origin=(0, 0), scale=0.78, color=TEXT_MUTED)
        Entity(parent=self.play_root, model="quad", scale=(1.12, 0.028), position=(0, -0.468, 0.008), color=BG_PANEL)
        Text(
            parent=self.play_root,
            text=tr("label.controls_hint"),
            position=(0, -0.468),
            origin=(0, 0),
            scale=0.66,
            color=TEXT_PRIMARY,
        )

        # 액티브 스킬 3슬롯 (R/V/C)
        self._skill_btns: list[tuple[str, Entity, Text]] = []
        skill_keys = (("whirlwind", "R"), ("ground_slam", "V"), ("vital_surge", "C"))
        for i, (sid, key_lbl) in enumerate(skill_keys):
            x = -0.14 + i * 0.14
            bg = Entity(parent=self.play_root, model="quad", scale=(0.128, 0.042), position=(x, -0.275, 0.005), color=BG_PANEL_DARK)
            lbl = Text(parent=self.play_root, text=f"[{key_lbl}] {_short_name(tr(SKILLS[sid].name_key), 5)}", position=(x, -0.275, 0.0), origin=(0, 0), scale=0.68, color=TEXT_PRIMARY)
            self._skill_btns.append((sid, bg, lbl))

        # 핫바 9슬롯
        self._hotbar_bgs: list[Entity] = []
        self._hotbar_swatches: list[Entity] = []
        self._hotbar_texts: list[Text] = []
        for i in range(HOTBAR_SIZE):
            x = -0.36 + i * 0.09
            border = Entity(parent=self.play_root, model="quad", scale=(0.084, 0.084), position=(x, -0.395, 0.01), color=BORDER_PANEL)
            Entity(parent=self.play_root, model="quad", scale=(0.076, 0.076), position=(x, -0.395, 0.005), color=BG_PANEL_DARK)
            swatch = Entity(parent=self.play_root, model="quad", scale=(0.030, 0.030), position=(x, -0.382, 0.002), color=color.clear)
            txt = Text(parent=self.play_root, text=str(i + 1), position=(x, -0.415, 0.0), origin=(0, 0), scale=0.58, color=TEXT_PRIMARY)
            btn = Button(parent=self.play_root, scale=(0.080, 0.080), position=(x, -0.395, 0.0), color=color.clear, on_click=lambda idx=i: self.on_select_hotbar(idx))
            btn.highlight_color = color.rgba32(255, 255, 255, 25)
            self._hotbar_bgs.append(border)
            self._hotbar_swatches.append(swatch)
            self._hotbar_texts.append(txt)

    def show_title(self) -> None:
        self.play_root.enabled = False
        self._clear_children(self.modal_root)
        self._clear_children(self.screen_root)

        _make_panel(self.screen_root, (0.64, 0.50), (0, 0.02))
        Text(parent=self.screen_root, text=tr("game.title"), position=(0, 0.16), origin=(0, 0), scale=2.2, color=BORDER_GOLD)
        Text(parent=self.screen_root, text=tr("game.subtitle"), position=(0, 0.07), origin=(0, 0), scale=0.95, color=TEXT_MUTED)
        Button(parent=self.screen_root, text=tr("btn.start"), scale=(0.30, 0.075), position=(0, -0.05), color=ACCENT_CRAFT, text_color=TEXT_PRIMARY, on_click=self.on_start_menu)
        Button(parent=self.screen_root, text=tr("btn.quit"), scale=(0.30, 0.07), position=(0, -0.145), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=self.on_quit)

    def show_world_select(self, slots: list[WorldMeta]) -> None:
        self.play_root.enabled = False
        self._clear_children(self.modal_root)
        self._clear_children(self.screen_root)

        _make_panel(self.screen_root, (1.18, 0.72), (0, 0.0))
        Text(parent=self.screen_root, text=tr("label.saved_worlds"), position=(-0.52, 0.31), scale=1.15, color=BORDER_GOLD)

        # 저장 슬롯 리스트 (최대 5개 노출)
        if not slots:
            Text(parent=self.screen_root, text=tr("label.no_worlds"), position=(-0.52, 0.18), scale=0.88, color=TEXT_MUTED)
        for i, meta in enumerate(slots[:5]):
            y = 0.21 - i * 0.105
            _make_panel(self.screen_root, (0.62, 0.085), (-0.23, y), bg=BG_PANEL_DARK)
            Text(
                parent=self.screen_root,
                text=tr("label.world_row_meta", name=meta.world_name, day=meta.day_number, seed=meta.seed),
                position=(-0.52, y + 0.014),
                scale=0.82,
                color=TEXT_PRIMARY,
            )
            Button(
                parent=self.screen_root,
                text=tr("btn.load"),
                scale=(0.11, 0.052),
                position=(-0.09, y),
                color=ACCENT_CRAFT,
                text_color=TEXT_PRIMARY,
                on_click=lambda sid=meta.slot_id: self.on_load_world(sid),
            )
            confirming = self._confirm_delete_slot == meta.slot_id
            Button(
                parent=self.screen_root,
                text=tr("btn.delete_confirm") if confirming else tr("btn.delete"),
                scale=(0.115, 0.052),
                position=(0.03, y),
                color=ACCENT_DANGER if confirming else BTN_DEFAULT,
                text_color=TEXT_PRIMARY,
                on_click=lambda sid=meta.slot_id, slots_ref=slots: self._handle_delete_click(sid, slots_ref),
            )

        # 신규 월드 생성 폼
        _make_panel(self.screen_root, (0.42, 0.50), (0.34, 0.03), bg=BG_PANEL_DARK)
        Text(parent=self.screen_root, text=tr("btn.create_world"), position=(0.34, 0.23), origin=(0, 0), scale=1.08, color=TEXT_PRIMARY)
        Text(parent=self.screen_root, text=tr("label.world_name"), position=(0.16, 0.14), scale=0.80, color=TEXT_MUTED)
        name_field = InputField(parent=self.screen_root, default_value="모험의 들판", scale=(0.35, 0.055), position=(0.34, 0.085))
        Text(parent=self.screen_root, text=tr("label.world_seed"), position=(0.16, 0.01), scale=0.80, color=TEXT_MUTED)
        seed_field = InputField(parent=self.screen_root, default_value="", scale=(0.35, 0.055), position=(0.34, -0.045))

        def _submit() -> None:
            raw_seed = seed_field.text.strip()
            seed_val: int | None = None
            if raw_seed:
                try:
                    seed_val = int(raw_seed)
                except ValueError:
                    seed_val = deterministic_seed(raw_seed)
            self.on_create_world(name_field.text.strip() or "모험의 들판", seed_val)

        Button(parent=self.screen_root, text=tr("btn.create_world"), scale=(0.30, 0.065), position=(0.34, -0.145), color=ACCENT_CRAFT, text_color=TEXT_PRIMARY, on_click=_submit)
        Button(parent=self.screen_root, text=tr("btn.back"), scale=(0.16, 0.058), position=(-0.44, -0.295), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=self.on_to_title)

    def _handle_delete_click(self, slot_id: str, slots: list[WorldMeta]) -> None:
        if self._confirm_delete_slot == slot_id:
            self._confirm_delete_slot = None
            self.on_delete_world(slot_id)
        else:
            self._confirm_delete_slot = slot_id
            self.show_world_select(slots)

    def show_playing(self) -> None:
        self._clear_children(self.screen_root)
        self._clear_children(self.modal_root)
        self.play_root.enabled = True

    def show_paused(self) -> None:
        self._clear_children(self.modal_root)
        _make_panel(self.modal_root, (0.44, 0.50), (0, 0.02))
        Text(parent=self.modal_root, text=tr("label.paused"), position=(0, 0.195), origin=(0, 0), scale=1.5, color=BORDER_GOLD)
        Button(parent=self.modal_root, text=tr("btn.resume"), scale=(0.28, 0.062), position=(0, 0.09), color=ACCENT_CRAFT, text_color=TEXT_PRIMARY, on_click=self.on_resume)
        Button(parent=self.modal_root, text=tr("btn.save_now"), scale=(0.28, 0.062), position=(0, 0.01), color=BTN_DEFAULT, text_color=TEXT_PRIMARY, on_click=self.on_save_now)

        def _toggle_mute() -> None:
            if self.on_toggle_mute is not None:
                self._is_muted = bool(self.on_toggle_mute())
            self.show_paused()

        Button(
            parent=self.modal_root,
            text=tr("btn.mute_on") if self._is_muted else tr("btn.mute_off"),
            scale=(0.28, 0.062),
            position=(0, -0.07),
            color=BTN_DEFAULT,
            text_color=TEXT_PRIMARY,
            on_click=_toggle_mute,
        )
        Button(parent=self.modal_root, text=tr("btn.to_title"), scale=(0.28, 0.062), position=(0, -0.15), color=ACCENT_DANGER, text_color=TEXT_PRIMARY, on_click=self.on_to_title)

    def show_dead(self, sim: SimulationEngine) -> None:
        self._clear_children(self.modal_root)
        Entity(parent=self.modal_root, model="quad", scale=(2.0, 1.2), position=(0, 0, 0.03), color=color.rgba32(70, 12, 18, 175))
        _make_panel(self.modal_root, (0.64, 0.36), (0, 0.02), border=ACCENT_DANGER)
        Text(parent=self.modal_root, text=tr("label.dead_title"), position=(0, 0.12), origin=(0, 0), scale=1.6, color=HP_BAR)
        gx, gz = int(sim.player.pos.x), int(sim.player.pos.z)
        Text(parent=self.modal_root, text=tr("label.dead_desc", x=gx, z=gz), position=(0, 0.02), origin=(0, 0), scale=0.84, color=TEXT_PRIMARY)
        Button(parent=self.modal_root, text=tr("btn.respawn"), scale=(0.26, 0.068), position=(0, -0.09), color=ACCENT_CRAFT, text_color=TEXT_PRIMARY, on_click=self.on_respawn)

    def show_inventory(self, sim: SimulationEngine) -> None:
        self._clear_children(self.modal_root)
        _make_panel(self.modal_root, (1.36, 0.78), (0, 0.02))
        Text(parent=self.modal_root, text=tr("label.inventory"), position=(-0.62, 0.36), scale=1.15, color=BORDER_GOLD)
        Button(parent=self.modal_root, text="X", scale=(0.055, 0.05), position=(0.63, 0.36), color=ACCENT_DANGER, text_color=TEXT_PRIMARY, on_click=self.on_resume)

        # 장비 슬롯 3칸 (클릭 시 해제) + 강화 버튼 (+0~+5)
        eq_keys = ("weapon", "tool", "armor")
        for i, ek in enumerate(eq_keys):
            elbl = tr(f"label.eq_{ek}")
            st = sim.inventory.equipment.get(ek)
            up_lv = sim.player.gear_upgrades.get(ek, 0)
            name = tr(ITEMS[st.item_id].name_key) if st and st.item_id in ITEMS else tr("label.eq_default")
            Button(
                parent=self.modal_root,
                text=f"{elbl}+{up_lv}: {_short_name(name, 4)}",
                scale=(0.195, 0.038),
                position=(-0.53 + i * 0.215, 0.305),
                color=hex_color(ITEMS[st.item_id].color_hex, 0.35) if (st and st.item_id in ITEMS) else BG_PANEL_DARK,
                text_color=TEXT_PRIMARY,
                text_size=0.58,
                on_click=lambda k=ek: self.on_unequip and self.on_unequip(k),
            )
            Button(
                parent=self.modal_root,
                text=tr("btn.enhance"),
                scale=(0.085, 0.036),
                position=(-0.53 + i * 0.215, 0.264),
                color=ACCENT_CRAFT if up_lv < 5 else BTN_DISABLED,
                text_color=TEXT_PRIMARY,
                text_size=0.62,
                on_click=lambda k=ek: self.on_upgrade_gear and self.on_upgrade_gear(k),
            )

        # 백팩 27칸 (9×3)
        for idx in range(INVENTORY_SIZE):
            col = idx % 9
            row = idx // 9
            x = -0.58 + col * 0.068
            y = 0.19 - row * 0.088
            st = sim.inventory.backpack[idx]
            txt = f"{_short_name(tr(ITEMS[st.item_id].name_key), 3)}\n{st.quantity}" if st else ""
            bg = hex_color(ITEMS[st.item_id].color_hex, 0.35) if st else BG_PANEL_DARK
            Button(
                parent=self.modal_root,
                text=txt,
                scale=(0.062, 0.078),
                position=(x, y),
                color=bg,
                text_color=TEXT_PRIMARY,
                text_size=0.58,
                on_click=lambda i=idx: self.on_inv_click("backpack", i),
            )

        # 핫바 9칸
        Text(parent=self.modal_root, text=tr("label.hotbar_move_hint"), position=(-0.62, -0.095), scale=0.76, color=TEXT_MUTED)
        for idx in range(HOTBAR_SIZE):
            x = -0.58 + idx * 0.068
            y = -0.175
            st = sim.inventory.hotbar[idx]
            txt = f"{_short_name(tr(ITEMS[st.item_id].name_key), 3)}\n{st.quantity}" if st else ""
            bg = hex_color(ITEMS[st.item_id].color_hex, 0.35) if st else BG_PANEL_DARK
            Button(
                parent=self.modal_root,
                text=txt,
                scale=(0.062, 0.078),
                position=(x, y),
                color=bg,
                text_color=TEXT_PRIMARY,
                text_size=0.58,
                on_click=lambda i=idx: self.on_inv_click("hotbar", i),
            )

        # 제작 스테이션 상태 (작업대 / 용광로 / 요리 솥 / 연금대)
        near_wb = sim.near_station("workbench")
        near_fn = sim.near_station("furnace")
        near_cp = sim.near_station("cooking_pot")
        near_ab = sim.near_station("alchemy_bench")
        Text(
            parent=self.modal_root,
            text=tr(
                "label.station_status",
                wb="OK" if near_wb else "-",
                fn="OK" if near_fn else "-",
                cp="OK" if near_cp else "-",
                ab="OK" if near_ab else "-",
            ),
            position=(0.06, 0.315),
            scale=0.70,
            color=STAMINA_BAR if (near_wb or near_fn or near_cp or near_ab) else TEXT_MUTED,
        )

        # 카테고리 필터 탭
        cats = ("all", "basic", "station", "build", "smelt", "gear")
        def _set_cat(cat_id: str) -> None:
            self._craft_category = cat_id
            self._craft_page = 0
            self.show_inventory(sim)
        for ci, cid in enumerate(cats):
            lbl = tr(f"cat.{cid}")[:4]
            Button(
                parent=self.modal_root,
                text=lbl,
                scale=(0.090, 0.036),
                position=(0.105 + ci * 0.096, 0.272),
                color=BORDER_GOLD if self._craft_category == cid else BTN_DEFAULT,
                text_color=color.hex("#0F172A") if self._craft_category == cid else TEXT_PRIMARY,
                text_size=0.60,
                on_click=lambda c=cid: _set_cat(c),
            )

        filtered = RECIPES if self._craft_category == "all" else [r for r in RECIPES if r.category == self._craft_category]
        # 레시피 페이지네이션 (페이지당 7개)
        per_page = 7
        total_pages = max(1, (len(filtered) + per_page - 1) // per_page)
        self._craft_page = self._craft_page % total_pages
        start = self._craft_page * per_page
        for i, rec in enumerate(filtered[start : start + per_page]):
            y = 0.205 - i * 0.070
            out_name = tr(ITEMS[rec.output_item].name_key)
            ings = ", ".join(f"{tr(ITEMS[iid].name_key)}×{q}" for iid, q in rec.ingredients)
            st_tag = f"[{tr('struct.' + rec.station)}]" if rec.station else ""
            Text(
                parent=self.modal_root,
                text=f"{out_name}×{rec.output_qty} {st_tag} ({ings})",
                position=(0.06, y + 0.01),
                scale=0.64,
                color=TEXT_PRIMARY,
            )
            ok = can_craft(
                rec, sim.inventory, near_wb, near_fn,
                near_cooking_pot=near_cp, near_alchemy_bench=near_ab,
            ).ok
            Button(
                parent=self.modal_root,
                text=tr("btn.craft"),
                scale=(0.095, 0.046),
                position=(0.59, y),
                color=ACCENT_CRAFT if ok else BTN_DISABLED,
                text_color=TEXT_PRIMARY if ok else TEXT_MUTED,
                on_click=lambda rid=rec.recipe_id: self.on_craft(rid),
            )

        def _turn(delta: int) -> None:
            self._craft_page = (self._craft_page + delta) % total_pages
            self.show_inventory(sim)

        Button(parent=self.modal_root, text="<", scale=(0.06, 0.045), position=(0.24, -0.305), color=BTN_DEFAULT, on_click=lambda: _turn(-1))
        Text(parent=self.modal_root, text=f"{self._craft_page + 1} / {total_pages}", position=(0.35, -0.305), origin=(0, 0), scale=0.82, color=TEXT_PRIMARY)
        Button(parent=self.modal_root, text=">", scale=(0.06, 0.045), position=(0.46, -0.305), color=BTN_DEFAULT, on_click=lambda: _turn(1))

    def show_storage(self, sim: SimulationEngine) -> None:
        self._clear_children(self.modal_root)
        _make_panel(self.modal_root, (1.36, 0.72), (0, 0.02))
        Text(parent=self.modal_root, text=tr("label.storage"), position=(-0.62, 0.32), scale=1.15, color=BORDER_GOLD)
        Button(parent=self.modal_root, text="X", scale=(0.055, 0.05), position=(0.63, 0.32), color=ACCENT_DANGER, text_color=TEXT_PRIMARY, on_click=self.on_resume)

        # 좌측: 보관함 18슬롯 (6×3)
        chest = sim.chests.get(sim.active_chest_id or "", [])
        for idx in range(min(CHEST_SIZE, len(chest))):
            col = idx % 6
            row = idx // 6
            x = -0.58 + col * 0.072
            y = 0.14 - row * 0.095
            st = chest[idx]
            txt = f"{_short_name(tr(ITEMS[st.item_id].name_key), 3)}\n{st.quantity}" if st else ""
            bg = hex_color(ITEMS[st.item_id].color_hex, 0.35) if st else BG_PANEL_DARK
            Button(parent=self.modal_root, text=txt, scale=(0.066, 0.082), position=(x, y), color=bg, text_color=TEXT_PRIMARY, text_size=0.58, on_click=lambda i=idx: self.on_chest_click(i))

        # 우측: 백팩 27슬롯 (9×3) + 핫바 9슬롯 (9×1)
        Text(parent=self.modal_root, text=tr("label.backpack_label"), position=(-0.01, 0.235), scale=0.76, color=TEXT_MUTED)
        for idx in range(INVENTORY_SIZE):
            col = idx % 9
            row = idx // 9
            x = 0.02 + col * 0.068
            y = 0.16 - row * 0.088
            st = sim.inventory.backpack[idx]
            txt = f"{_short_name(tr(ITEMS[st.item_id].name_key), 3)}\n{st.quantity}" if st else ""
            bg = hex_color(ITEMS[st.item_id].color_hex, 0.35) if st else BG_PANEL_DARK
            Button(parent=self.modal_root, text=txt, scale=(0.062, 0.078), position=(x, y), color=bg, text_color=TEXT_PRIMARY, text_size=0.58, on_click=lambda i=idx: self.on_inv_click("backpack", i))

        Text(parent=self.modal_root, text=tr("label.hotbar_move_hint"), position=(-0.01, -0.09), scale=0.76, color=TEXT_MUTED)
        for idx in range(HOTBAR_SIZE):
            x = 0.02 + idx * 0.068
            y = -0.165
            st = sim.inventory.hotbar[idx]
            txt = f"{_short_name(tr(ITEMS[st.item_id].name_key), 3)}\n{st.quantity}" if st else ""
            bg = hex_color(ITEMS[st.item_id].color_hex, 0.35) if st else BG_PANEL_DARK
            Button(parent=self.modal_root, text=txt, scale=(0.062, 0.078), position=(x, y), color=bg, text_color=TEXT_PRIMARY, text_size=0.58, on_click=lambda i=idx: self.on_inv_click("hotbar", i))

    def show_waypoint(self, sim: SimulationEngine) -> None:
        self._clear_children(self.modal_root)
        _make_panel(self.modal_root, (0.62, 0.56), (0, 0.02))
        Text(parent=self.modal_root, text=tr("label.waypoint_title"), position=(-0.26, 0.24), scale=1.15, color=BORDER_GOLD)
        Button(parent=self.modal_root, text="X", scale=(0.055, 0.05), position=(0.25, 0.24), color=ACCENT_DANGER, text_color=TEXT_PRIMARY, on_click=self.on_resume)
        waypoints = sim.list_waypoints()
        for i, wp in enumerate(waypoints[:6]):
            y = 0.14 - i * 0.075
            label = tr("label.waypoint_row", idx=i + 1, x=wp.x, y=wp.y, z=wp.z)
            Button(
                parent=self.modal_root,
                text=label,
                scale=(0.48, 0.060),
                position=(0, y),
                color=ACCENT_CRAFT,
                text_color=TEXT_PRIMARY,
                on_click=lambda sid=wp.struct_id: self.on_waypoint_teleport and self.on_waypoint_teleport(sid),
            )

    def update_hud(self, sim: SimulationEngine, dt: float) -> None:
        if self._toast_timer > 0.0:
            self._toast_timer -= dt
            if self._toast_timer <= 0.0:
                self._toast_text.enabled = False

        if self._hurt_flash_timer > 0.0:
            self._hurt_flash_timer = max(0.0, self._hurt_flash_timer - dt)
            self._hurt_flash.color = color.rgba32(220, 38, 38, int(115 * (self._hurt_flash_timer / 0.25)))
        else:
            self._hurt_flash.color = color.rgba32(220, 38, 38, 0)

        if sim.mode != GameMode.PLAYING:
            return

        p = sim.player
        self._lv_txt.text = tr("label.level", lv=p.level)
        eq_def = sim.effective_armor_defense()
        w_atk, _, _, _, _ = sim.effective_weapon()
        self._atk_txt.text = f"ATK {p.base_attack + w_atk}  DEF {eq_def}"

        # 채굴 진행 게이지
        if p.mining_target is not None and p.mining_needed > 0.0:
            self._mine_root.enabled = True
            self._mine_fill.scale_x = 0.24 * max(0.0, min(1.0, p.mining_progress / p.mining_needed))
        else:
            self._mine_root.enabled = False

        # 버프 배지
        if p.buff_timer > 0.0:
            self._buff_txt.enabled = True
            self._buff_txt.text = tr("label.buff_badge", sec=p.buff_timer, atk=p.buff_attack_mult, spd=p.buff_speed_mult)
        else:
            self._buff_txt.enabled = False

        # 상단 중앙 보스 HP 바
        from voxel_frontier.data.catalog import ENEMIES
        import math
        active_boss = next(
            (m for m in sim.monsters if ENEMIES[m.enemy_id].is_boss and math.hypot(m.pos.x - p.pos.x, m.pos.z - p.pos.z) <= 60.0),
            None,
        )
        if active_boss is not None:
            bdef = ENEMIES[active_boss.enemy_id]
            self._boss_root.enabled = True
            self._boss_name_txt.text = f"{tr(bdef.name_key)} [P{active_boss.boss_phase}]  {int(active_boss.hp)}/{int(active_boss.max_hp)}"
            self._boss_hp_fill.scale_x = 0.52 * max(0.0, min(1.0, active_boss.hp / max(1.0, active_boss.max_hp)))
            self._boss_hp_fill.color = color.hex("#F43F5E") if active_boss.boss_phase >= 2 else color.hex("#A855F7")
        else:
            self._boss_root.enabled = False

        # 낚시 / 탈것 상태 배지
        if sim.fishing.active:
            self._status_badge.enabled = True
            if sim.fishing.phase == "bite":
                self._status_badge.text = tr("label.fishing_bite")
                self._status_badge.color = BORDER_GOLD
            else:
                self._status_badge.text = tr("label.fishing_wait")
                self._status_badge.color = XP_BAR
        elif p.riding_vehicle_id is not None and p.riding_vehicle_id in sim.vehicles:
            veh = sim.vehicles[p.riding_vehicle_id]
            self._status_badge.enabled = True
            self._status_badge.text = tr(f"label.riding_{veh.kind}")
            self._status_badge.color = STAMINA_BAR
        else:
            self._status_badge.enabled = False

        self._hp_fill.scale_x = 0.24 * max(0.0, min(1.0, p.hp / max(1.0, p.max_hp)))
        self._hp_txt.text = f"{int(p.hp)}/{int(p.max_hp)}"
        self._st_fill.scale_x = 0.24 * max(0.0, min(1.0, p.stamina / max(1.0, p.max_stamina)))
        self._st_txt.text = f"{int(p.stamina)}"
        self._hg_fill.scale_x = 0.24 * max(0.0, min(1.0, p.hunger / max(1.0, p.max_hunger)))
        self._hg_txt.text = f"{int(p.hunger)}"
        req_xp = xp_to_next_level(p.level)
        self._xp_fill.scale_x = 0.24 * max(0.0, min(1.0, p.xp / max(1, req_xp)))
        self._xp_txt.text = f"XP {p.xp}/{req_xp}"

        phase_str = tr(f"phase.{sim.clock.phase.value}")
        self._day_txt.text = tr("label.day_phase", day=sim.clock.day_number, phase=phase_str)
        biome = sim.world.get_biome(int(p.pos.x), int(p.pos.z))
        self._biome_txt.text = tr(BIOMES[biome].name_key)
        self._coord_txt.text = f"X {int(p.pos.x)}  Y {int(p.pos.y)}  Z {int(p.pos.z)}"

        self._build_badge.text = tr("label.build_on") if p.build_mode else tr("label.build_off")
        self._build_badge.color = BORDER_GOLD if p.build_mode else TEXT_MUTED

        # 스킬 쿨타임 표시
        for sid, bg, lbl in self._skill_btns:
            cd = p.skill_cooldowns.get(sid, 0.0)
            bg.color = color.hex("#1E293B") if cd > 0 else color.hex("#134E4A")
            short = _short_name(tr(SKILLS[sid].name_key), 5)
            key = "R" if sid == "whirlwind" else ("V" if sid == "ground_slam" else "C")
            lbl.text = f"[{key}] {cd:.1f}s" if cd > 0 else f"[{key}] {short}"

        # 핫바 갱신
        for i in range(HOTBAR_SIZE):
            self._hotbar_bgs[i].color = BORDER_GOLD if i == p.active_hotbar else BORDER_PANEL
            st = sim.inventory.hotbar[i]
            if st and st.item_id in ITEMS:
                idef = ITEMS[st.item_id]
                self._hotbar_swatches[i].color = color.hex(idef.color_hex)
                self._hotbar_texts[i].text = f"{_short_name(tr(idef.name_key), 4)} {st.quantity}"
            else:
                self._hotbar_swatches[i].color = color.clear
                self._hotbar_texts[i].text = str(i + 1)

        # 미니맵 (0.5초마다 갱신)
        self._minimap_timer -= dt
        if self._minimap_timer <= 0.0:
            self._minimap_timer = 0.5
            self._refresh_minimap(sim)

    def _refresh_minimap(self, sim: SimulationEngine) -> None:
        from voxel_frontier.data.catalog import ENEMIES
        cx, cz = int(sim.player.pos.x), int(sim.player.pos.z)
        cache_key = (cx, cz, int(sim.meta.seed))
        if self._minimap_base_img is None or self._minimap_cache_key != cache_key:
            base = Image.new("RGBA", (32, 32), (22, 27, 38, 255))
            bpx = base.load()
            palette = {
                BiomeId.MEADOW_RIVER: (96, 178, 76, 255),
                BiomeId.FOREST: (52, 118, 60, 255),
                BiomeId.ROCK_SNOW_MOUNTAIN: (148, 163, 184, 255),
                BiomeId.ANCIENT_CRYSTAL: (124, 92, 238, 255),
            }
            for my in range(32):
                wz = cz + (16 - my) * 3
                for mx in range(32):
                    wx = cx + (mx - 16) * 3
                    b, h, is_river = sim.world.generator.sample_column(wx, wz)
                    if is_river or h <= 14:
                        bpx[mx, my] = (48, 152, 214, 255)
                    else:
                        bpx[mx, my] = palette[b]
            self._minimap_base_img = base
            self._minimap_cache_key = cache_key

        img = self._minimap_img
        img.paste(self._minimap_base_img)
        px = img.load()

        def _plot(wx: float, wz: float, rgba: tuple[int, int, int, int], size: int = 1) -> None:
            mx = int(round((wx - cx) / 3.0)) + 16
            my = 16 - int(round((wz - cz) / 3.0))
            for dy in range(size):
                for dx in range(size):
                    if 0 <= mx + dx < 32 and 0 <= my + dy < 32:
                        px[mx + dx, my + dy] = rgba

        # 모닥불(주황), 웨이포인트(시안), 묘비(백색), 몬스터(적색), 보스(자홍)
        for st in sim.structures.values():
            if st.structure_type == "campfire":
                _plot(st.x, st.z, (249, 115, 22, 255), 2)
            elif st.structure_type == "waypoint_obelisk":
                _plot(st.x, st.z, (56, 224, 240, 255), 2)
        for g in sim.gravestones:
            _plot(g.pos.x, g.pos.z, (248, 250, 252, 255), 2)
        for mob in sim.monsters:
            if ENEMIES[mob.enemy_id].is_boss:
                _plot(mob.pos.x, mob.pos.z, (232, 121, 249, 255), 2)
            else:
                _plot(mob.pos.x, mob.pos.z, (239, 68, 68, 255), 1)

        # 중앙 플레이어 마커
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                px[16 + dx, 16 + dy] = (250, 204, 21, 255)
        self._minimap_tex._cached_image = img
        self._minimap_tex.apply()
