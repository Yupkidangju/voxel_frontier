"""프레젠테이션 계층 스텁 테스트(HudController, EntityRenderer, VoxelWorldRenderer, AudioPlayer, atlas.py).

`atlas.py`는 스텁 없이 직접 테스트하며, 나머지 렌더/오디오 모듈은
`load_with_render_stubs()`로 격리 로드해 전역 `sys.modules` 및 패키지 속성 누수를 0으로 유지한다.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
from unittest.mock import patch

from PIL import Image
import pytest

from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.types import BlockId, ItemStack, Vec3, WorldMeta
from voxel_frontier.data.catalog import ITEMS, load_i18n, tr
from voxel_frontier.game.entities import GravestoneEntity
from voxel_frontier.render import atlas

from ._render_fakes import FakeText, load_with_render_stubs
from .conftest import (
    SEED_4242_BIOME_DRY_POS,
    SEED_4242_SPAWN_Y,
    clear_inventory,
    make_sim,
    put_structure,
)


def _noop(*_args: object, **_kwargs: object) -> None:
    return None


def _make_hud(hud_mod, **extra_kwargs: object):
    base_kwargs = dict(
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
    base_kwargs.update(extra_kwargs)
    return hud_mod.HudController(**base_kwargs)


def _all_texts(root) -> list[str]:
    texts: list[str] = []
    if isinstance(root, FakeText):
        texts.append(root.text)
    for child in root.iter_descendants():
        if hasattr(child, "text") and isinstance(child.text, str):
            texts.append(child.text)
    return texts


def _all_buttons(root) -> list:
    return [child for child in root.iter_descendants() if hasattr(child, "on_click")]


# ---------------- 1. HudController 스텁 테스트 ----------------


def test_stub_hud_toast_fifo_queue_max4_and_fade() -> None:
    """토스트 큐가 최대 4개를 FIFO 순서로 보존하고 update_hud(dt) 경과 시 페이드 및 만료 제거된다."""
    with load_with_render_stubs(["voxel_frontier.render.hud"]) as (mods, _):
        hud = _make_hud(mods["voxel_frontier.render.hud"])
        for i in range(5):
            hud.show_toast(f"msg_{i}", duration=2.0)
        texts = _all_texts(hud.toast_root)
        visible = [t for t in texts if t.startswith("msg_")]
        assert visible == ["msg_1", "msg_2", "msg_3", "msg_4"], f"토스트 FIFO 순서/개수 위반: {visible}"

        sim = make_sim()
        hud.update_hud(sim, 1.8)
        faded_nodes = [
            c for c in hud.toast_root.iter_descendants() if getattr(c, "text", "").startswith("msg_")
        ]
        assert faded_nodes, "페이드 대상 토스트 노드가 사라짐"
        assert all(getattr(getattr(n, "color", None), "a", 1.0) < 0.8 for n in faded_nodes), (
            f"토스트 페이드 알파 부족: {[getattr(getattr(n, 'color', None), 'a', 1.0) for n in faded_nodes]}"
        )

        hud.update_hud(sim, 0.5)
        expired_active = [
            c
            for c in hud.toast_root.iter_descendants()
            if getattr(c, "enabled", True) and getattr(c, "text", "").startswith("msg_")
        ]
        assert not expired_active, f"만료된 토스트가 제거되지 않음: {[c.text for c in expired_active]}"


def test_stub_hud_optional_callbacks_and_new_methods() -> None:
    """HudController가 §5.7 선택 콜백 5종과 open_inventory/toggle_milestones/show_victory_modal/clear_transient_state를 제공한다."""
    with load_with_render_stubs(["voxel_frontier.render.hud"]) as (mods, _):
        hud = _make_hud(
            mods["voxel_frontier.render.hud"],
            on_deposit_all=_noop,
            on_sfx_volume=_noop,
            on_bgm_volume=_noop,
            on_toggle_fullscreen=_noop,
            on_toggle_fps=_noop,
        )
        sim = make_sim()
        hud.update_hud(sim, 0.016)

        hud.open_inventory(initial_category="alchemy")
        assert getattr(hud, "_craft_category", None) == "alchemy"
        hud.show_inventory(sim)
        assert "연금" in " ".join(_all_texts(hud.modal_root))

        hud.toggle_milestones()
        ms_texts = " ".join(_all_texts(hud.modal_root))
        assert "마일스톤" in ms_texts or "개척의 첫걸음" in ms_texts, (
            f"toggle_milestones 열기 시 UI 텍스트 누락: {ms_texts!r}"
        )
        hud.toggle_milestones()
        assert not hud.modal_root.children, "toggle_milestones 두 번째 호출 시 패널이 닫히지 않음"

        hud.show_victory_modal()
        vic_texts = " ".join(_all_texts(hud.modal_root))
        assert any(tok in vic_texts for tok in ("영웅", "토벌", "승리", "프론티어")), (
            f"show_victory_modal 승리 문구 누락: {vic_texts!r}"
        )
        cont_btns = [
            b for b in _all_buttons(hud.modal_root) if b.on_click is not None and "계속" in b.text
        ]
        assert cont_btns, "show_victory_modal 자유 플레이 계속 버튼 누락"

        hud.show_toast("temp_toast", duration=5.0)
        hud._confirm_delete_slot = "slot_a"
        hud.clear_transient_state()
        assert hud._confirm_delete_slot is None
        assert not hud.modal_root.children, "clear_transient_state가 modal_root를 비우지 않음"
        leftover_toasts = [
            c
            for c in hud.toast_root.iter_descendants()
            if getattr(c, "enabled", True) and getattr(c, "text", "") == "temp_toast"
        ]
        assert not leftover_toasts, "clear_transient_state가 토스트 큐를 비우지 않음"


def test_stub_hud_show_dead_no_gravestone_guard() -> None:
    """묘비가 없으면 죽음 좌표를 묘비처럼 표시하지 않고, 묘비가 있으면 실제 묘비 좌표를 표시한다."""
    with load_with_render_stubs(["voxel_frontier.render.hud"]) as (mods, _):
        hud = _make_hud(mods["voxel_frontier.render.hud"])
        sim = make_sim()
        sim.player.pos = Vec3(37.5, 17.0, -29.5)
        sim.gravestones.clear()
        hud.show_dead(sim)
        joined_empty = " ".join(_all_texts(hud.modal_root))
        assert "(37, -29)" not in joined_empty and "37, -29" not in joined_empty

        # 양성 케이스: 실제 묘비 존재 시 플레이어 위치(37, -29)가 아닌 묘비 좌표(12, -8) 표시
        sim.gravestones.append(GravestoneEntity("g1", Vec3(12.5, 17.0, -8.5), [ItemStack("planks", 5)]))
        hud.show_dead(sim)
        joined_with = " ".join(_all_texts(hud.modal_root))
        assert "12" in joined_with and "-8" in joined_with, f"묘비 좌표가 사망 화면에 표시되지 않음: {joined_with!r}"


def test_stub_hud_show_waypoint_pagination_over_6() -> None:
    """웨이포인트가 7개 이상일 때 show_waypoint(sim)가 1페이지에 7번째 이상을 숨기고 다음 페이지에서 노출한다."""
    with load_with_render_stubs(["voxel_frontier.render.hud"]) as (mods, _):
        hud = _make_hud(mods["voxel_frontier.render.hud"], on_waypoint_teleport=_noop)
        sim = make_sim()
        sy = SEED_4242_SPAWN_Y
        for i in range(8):
            put_structure(sim, "waypoint_obelisk", i * 5, sy, 4, activated=True)
        hud.show_waypoint(sim)
        page1_texts = " ".join(_all_texts(hud.modal_root))
        assert "35" not in page1_texts, f"웨이포인트 1페이지에 8번째 석상(x=35)이 노출됨: {page1_texts!r}"
        next_btns = [b for b in _all_buttons(hud.modal_root) if "다음" in b.text or ">" in b.text]
        assert next_btns, "7개 이상 웨이포인트 페이지네이션 버튼 누락"
        next_btns[0].on_click()
        page2_texts = " ".join(_all_texts(hud.modal_root))
        assert "35" in page2_texts and "30" in page2_texts, f"2페이지에 7·8번째 석상 누락: {page2_texts!r}"
        assert ("들판" in page2_texts) or bool(re.search(r"\d+(?:\.\d+)?m", page2_texts)), (
            f"웨이포인트 행에 바이옴/거리 메타 누락: {page2_texts!r}"
        )


def test_stub_hud_world_select_pagination_and_meta() -> None:
    """저장 월드가 6개 이상일 때 show_world_select가 screen_root에 페이지네이션과 메타 정보를 표시한다."""
    with load_with_render_stubs(["voxel_frontier.render.hud"]) as (mods, _):
        hud = _make_hud(mods["voxel_frontier.render.hud"])
        slots = [
            WorldMeta(
                3,
                f"slot_{i}",
                f"월드_{i}",
                100 + i,
                "2026-01-01T00:00:00+00:00",
                f"2026-01-0{i + 1}T00:00:00+00:00",
                day_number=i + 1,
                play_seconds=120.0 * (i + 1),
            )
            for i in range(7)
        ]
        hud.show_world_select(slots)
        page1_texts = " ".join(_all_texts(hud.screen_root))
        assert "월드_0" in page1_texts
        assert "월드_6" not in page1_texts, f"월드 선택 1페이지에 7번째 슬롯이 노출됨: {page1_texts!r}"
        assert "1일차" in page1_texts
        assert any(tok in page1_texts for tok in ("2026-01-01", "분", "02:00", "2m")), (
            f"월드 선택 행에 갱신 시각/플레이 시간 메타 누락: {page1_texts!r}"
        )

        next_btns = [b for b in _all_buttons(hud.screen_root) if "다음" in b.text or ">" in b.text]
        assert next_btns, "6개 이상 월드 슬롯 페이지네이션 버튼 누락(screen_root 기준)"
        next_btns[0].on_click()
        page2_texts = " ".join(_all_texts(hud.screen_root))
        assert "월드_6" in page2_texts, f"2페이지 전환 후 월드_6 누락: {page2_texts!r}"


def test_stub_hud_category_tab_and_korean_truncation_collisions() -> None:
    """제작 카테고리 탭(제련/요리/연금 등)은 잘림이 없고 n=3/4/5 기준 한글 아이템명 충돌이 없어야 한다."""
    table = load_i18n("ko")
    for cid in ("all", "basic", "station", "build", "smelt", "cook", "alchemy", "gear"):
        key = f"cat.{cid}"
        assert key in table, f"카테고리 키 누락: {key}"
        limit = 2 if cid in ("smelt", "cook", "alchemy") else 4
        assert len(table[key]) <= limit, f"탭 라벨 길이 초과({limit}자 제한): {key}={table[key]!r}"

    with load_with_render_stubs(["voxel_frontier.render.hud"]) as (mods, _):
        hud = _make_hud(mods["voxel_frontier.render.hud"])
        sim = make_sim()
        hud.show_inventory(sim)
        btn_texts = [b.text for b in _all_buttons(hud.modal_root)]
        for expected_label in ("제련", "요리", "연금"):
            assert any(expected_label in t for t in btn_texts), (
                f"인벤토리 탭 버튼에서 {expected_label!r} 누락: {btn_texts}"
            )

    full_names = [tr(ITEMS[iid].name_key).replace(" ", "") for iid in ITEMS]
    assert len(full_names) == len(set(full_names)), "전체명 중복 한글 아이템명 존재"
    for n in (4, 5):
        seen: dict[str, list[str]] = {}
        for iid in ITEMS:
            short = tr(ITEMS[iid].name_key).replace(" ", "")[:n]
            seen.setdefault(short, []).append(iid)
        dupes = {k: v for k, v in seen.items() if len(v) > 1}
        assert not dupes, f"{n}자 축약 시 충돌하는 한글 아이템명: {dupes}"


def test_stub_hud_upgrade_info_gating() -> None:
    """강화 버튼은 작업대 미근접/재료 부족 상태에서 모두 disabled=True이고 비용·사유 텍스트를 표시한다."""
    with load_with_render_stubs(["voxel_frontier.render.hud"]) as (mods, _):
        hud = _make_hud(mods["voxel_frontier.render.hud"], on_upgrade_gear=_noop)
        sim = make_sim()
        assert hasattr(sim, "upgrade_info"), "SimulationEngine.upgrade_info 계약 누락"
        clear_inventory(sim)
        hud.show_inventory(sim)
        joined = " ".join(_all_texts(hud.modal_root))
        assert "강화" in joined
        up_btns = [b for b in _all_buttons(hud.modal_root) if "강화" in b.text]
        assert up_btns, "강화 버튼 누락"
        assert all(b.disabled is True for b in up_btns), (
            f"조건 미충족 강화 버튼이 비활성화되지 않음: {[(b.text, b.disabled) for b in up_btns]}"
        )
        assert ("구리" in joined) or ("작업대" in joined), f"강화 비용/스테이션 안내 누락: {joined!r}"


# ---------------- 2. EntityRenderer 스텁 테스트 ----------------


def test_stub_entity_renderer_ghost_box_delegates_to_can_place() -> None:
    """ghost_box 색상은 sim.can_place_active_at(...)에 위임되며 불가=적색(R>G), 가능=녹색(G>R)을 표시한다."""
    with load_with_render_stubs(["voxel_frontier.render.entity_renderer"]) as (mods, _):
        er = mods["voxel_frontier.render.entity_renderer"].EntityRenderer()
        sim = make_sim()
        sim.player.build_mode = True
        slot_pos = (2, SEED_4242_SPAWN_Y, 0)
        sim.inventory.hotbar[0] = ItemStack("planks", 5)
        sim.select_hotbar(0)
        with patch.object(sim, "can_place_active_at", return_value=False) as spy:
            er.sync(sim, 0.016, target_block=None, place_block=slot_pos)
            assert spy.called, "EntityRenderer.sync가 sim.can_place_active_at을 호출하지 않음"
        c_false = (er.ghost_box.color.r, er.ghost_box.color.g)
        with patch.object(sim, "can_place_active_at", return_value=True) as spy2:
            er.sync(sim, 0.016, target_block=None, place_block=slot_pos)
            assert spy2.called
        c_true = (er.ghost_box.color.r, er.ghost_box.color.g)
        assert c_false[0] > c_false[1], f"배치 불가 ghost_box가 적색이 아님: {c_false}"
        assert c_true[1] > c_true[0], f"배치 가능 ghost_box가 녹색이 아님: {c_true}"


def test_stub_entity_renderer_weapon_reset_and_events() -> None:
    """빈 핫바 슬롯 시 무기 색상이 잔존하지 않고, 11종 개별 이벤트가 각각 FX/플로팅 텍스트를 생성한다."""
    with load_with_render_stubs(["voxel_frontier.render.entity_renderer"]) as (mods, _):
        er = mods["voxel_frontier.render.entity_renderer"].EntityRenderer()
        sim = make_sim()
        clear_inventory(sim)
        sim.inventory.hotbar[0] = ItemStack("berry", 5)
        sim.select_hotbar(0)
        er.sync(sim, 0.016, None, None)
        berry_col = (er._weapon_blade.color.r, er._weapon_blade.color.g, er._weapon_blade.color.b)
        sim.inventory.hotbar[0] = None
        er.sync(sim, 0.016, None, None)
        empty_col = (er._weapon_blade.color.r, er._weapon_blade.color.g, er._weapon_blade.color.b)
        assert empty_col != berry_col or not er._weapon_blade.enabled

        def reset_fx() -> None:
            er.particles.clear()
            er.float_texts.clear()

        # BLOCK_BROKEN: 잔디 색조 파티클 확인
        reset_fx()
        er.handle_events([make_event(EventKind.BLOCK_BROKEN, x=1, y=16, z=1, block_id=int(BlockId.GRASS))])
        assert len(er.particles) >= 1, "BLOCK_BROKEN 파티클 누락"
        pc = er.particles[-1].ent.color
        generic_slate = (203 / 255.0, 213 / 255.0, 225 / 255.0)
        assert (
            abs(pc.r - generic_slate[0]) > 0.05
            or abs(pc.g - generic_slate[1]) > 0.05
            or abs(pc.b - generic_slate[2]) > 0.05
        ), f"BLOCK_BROKEN이 블록 색상이 아닌 기본 회색(#CBD5E1)을 사용함: {pc}"

        # BLOCK_PLACED / SKILL_CAST / BOSS_AOE / TURRET_SHOT
        for ev in (
            make_event(EventKind.BLOCK_PLACED, x=1, y=17, z=1, block_id=int(BlockId.PLANKS)),
            make_event(EventKind.SKILL_CAST, skill_id="whirlwind", pos=[0.5, 17.0, 0.5], radius=3.2),
            make_event(EventKind.BOSS_AOE, enemy_id="forest_guardian", pos=[0.5, 17.0, 0.5], radius=5.0),
            make_event(EventKind.TURRET_SHOT, origin=[0.5, 18.15, 0.5], target=[5.5, 17.0, 0.5]),
        ):
            reset_fx()
            er.handle_events([ev])
            assert len(er.particles) >= 1, f"{ev.kind} 파티클/트레이서 FX 누락"

        # PLAYER_HURT: 적색 플로팅 텍스트 +1
        reset_fx()
        er.handle_events([make_event(EventKind.PLAYER_HURT, damage=12, pos=[0.5, 17.0, 0.5])])
        assert len(er.float_texts) == 1, "PLAYER_HURT 플로팅 텍스트 누락"
        hurt_col = er.float_texts[0].ent.color
        assert hurt_col.r > hurt_col.g, f"PLAYER_HURT 텍스트가 적색이 아님: {hurt_col}"

        # PLAYER_DEAD
        reset_fx()
        er.handle_events([make_event(EventKind.PLAYER_DEAD, gravestone_pos=[0.5, 17.0, 0.5])])
        assert len(er.float_texts) >= 1 or len(er.particles) >= 1, "PLAYER_DEAD FX 누락"

        # PICKUP
        reset_fx()
        er.handle_events([make_event(EventKind.PICKUP, item_id="iron_ingot", qty=2)])
        assert len(er.float_texts) == 1, "PICKUP 플로팅 텍스트 누락"

        # CONSUME
        reset_fx()
        er.handle_events([make_event(EventKind.CONSUME, item_id="hp_potion", qty=1, kind="potion")])
        assert len(er.float_texts) >= 1 or len(er.particles) >= 1, "CONSUME FX 누락"

        # LEVEL_UP
        reset_fx()
        er.handle_events([make_event(EventKind.LEVEL_UP, level=2)])
        assert len(er.float_texts) == 1 and len(er.particles) >= 1, "LEVEL_UP 텍스트/파티클 누락"

        # MILESTONE_COMPLETED
        reset_fx()
        er.handle_events([
            make_event(
                EventKind.MILESTONE_COMPLETED,
                milestone_id="base_camp",
                title="안전한 거점",
                xp=60,
                item_id="berry",
                qty=6,
            )
        ])
        assert len(er.float_texts) == 1, "MILESTONE_COMPLETED 플로팅 텍스트 누락"


# ---------------- 3. VoxelWorldRenderer 스텁 테스트 ----------------


def _node_brightness_sum(root) -> float:
    return sum(
        (c.color.r + c.color.g + c.color.b) * c.color.a
        for c in root.iter_descendants()
        if c.enabled
    )


def _node_color_signature(root) -> tuple[tuple[float, float, float], ...]:
    return tuple(
        sorted(
            (round(c.color.r, 2), round(c.color.g, 2), round(c.color.b, 2))
            for c in root.iter_descendants()
        )
    )


def test_stub_world_renderer_filename_sig_pedestal_and_lighting(tmp_path: Path) -> None:
    """atlas 로드에 Filename.fromOsSpecific을 쓰고, sig·모닥불·제단·조명 틴트를 모두 검증한다."""
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "atlas.png")
    with load_with_render_stubs(["voxel_frontier.render.world_renderer"]) as (mods, env):
        wr = mods["voxel_frontier.render.world_renderer"].VoxelWorldRenderer(atlas_path)
        assert env.filename_cls.calls, "VoxelWorldRenderer가 Filename.fromOsSpecific을 사용하지 않음"

        sim = make_sim()
        sy = SEED_4242_SPAWN_Y
        cf = put_structure(sim, "campfire", 2, sy, 0, activated=False, rotation=0)
        wr._sync_structures(sim.structures)
        node1, sig1 = wr.struct_nodes[cf.struct_id]
        assert len(sig1) >= 6, f"구조물 캐시 sig에 rotation/activated가 누락됨: {sig1}"
        unlit_brightness = _node_brightness_sum(node1)

        cf.activated = True
        wr._sync_structures(sim.structures)
        node2, sig2 = wr.struct_nodes[cf.struct_id]
        assert node2 is not node1 and sig2 != sig1
        lit_brightness = _node_brightness_sum(node2)
        assert unlit_brightness < lit_brightness, (
            f"미점화 모닥불이 점화 상태보다 어둡지 않음: unlit={unlit_brightness:.3f}, lit={lit_brightness:.3f}"
        )

        cf.rotation = 1
        wr._sync_structures(sim.structures)
        node3, sig3 = wr.struct_nodes[cf.struct_id]
        assert node3 is not node2 and sig3 != sig2, "구조물 rotation 변경 시 재구축되지 않음"

        # 트로피 제단 3종이 자식 지오메트리 색상 기준 모두 서로 달라야 한다.
        ped_ents = [
            put_structure(sim, pid, 4 + i, sy, 0)
            for i, pid in enumerate(("forest_pedestal", "mountain_pedestal", "crystal_pedestal"))
        ]
        wr._sync_structures(sim.structures)
        ped_sigs = {_node_color_signature(wr.struct_nodes[p.struct_id][0]) for p in ped_ents}
        assert len(ped_sigs) == 3, f"트로피 제단 3종 색상이 고유하지 않음: {ped_sigs}"

        # 낮 vs 밤 / 바이옴 2종 / 활성 보스 조명 틴트 차이 확인
        sim.clock.time_of_day = 0.20
        wr._sync_lighting(sim)
        day_col = (env.scene.fog_color.r, env.scene.fog_color.g, env.scene.fog_color.b)

        sim.clock.time_of_day = 0.78
        wr._sync_lighting(sim)
        night_col = (env.scene.fog_color.r, env.scene.fog_color.g, env.scene.fog_color.b)
        assert day_col != night_col

        sim.clock.time_of_day = 0.20
        cx, cz = SEED_4242_BIOME_DRY_POS["ancient_crystal"]
        sim.player.pos = Vec3(float(cx), float(sim.world.get_surface_y(cx, cz)), float(cz))
        wr._sync_lighting(sim)
        crystal_col = (env.scene.fog_color.r, env.scene.fog_color.g, env.scene.fog_color.b)
        assert crystal_col != day_col, "초원 대비 고대 수정지대 조명 틴트 차이가 없음"

        sim.player.pos = Vec3(0.5, float(sy) + 0.05, 0.5)
        sim.summon_boss("forest_guardian", [])
        wr._sync_lighting(sim)
        boss_col = (env.scene.fog_color.r, env.scene.fog_color.g, env.scene.fog_color.b)
        assert boss_col != day_col, "보스 활성 시 환경 조명 틴트 차이가 없음"


# ---------------- 4. AudioPlayer 스텁 테스트 ----------------


def test_stub_audio_player_ambient_volume_clamp_and_no_drift(tmp_path: Path) -> None:
    """AudioPlayer가 유휴 stop_ambient, ambient 전환, 기준 비율 볼륨 클램프, 무드리프트를 보장한다."""
    wavs = {}
    for name in ("hit", "ambient_meadow", "ambient_night", "ambient_boss"):
        p = tmp_path / f"{name}.wav"
        p.write_bytes(b"RIFF")
        wavs[name] = p

    with load_with_render_stubs(["voxel_frontier.render.audio_player"]) as (mods, env):
        ap = mods["voxel_frontier.render.audio_player"].AudioPlayer(wavs, loader=env.fake_loader)
        # 유휴 상태 stop_ambient() 호출 시 예외 없이 안전해야 한다.
        ap.stop_ambient()

        ap.set_ambient("ambient_meadow")
        meadow = env.fake_loader.sounds["ambient_meadow"]
        assert meadow.loop is True and meadow.play_count == 1

        # set_bgm_volume 클램프 및 실시간 반영
        ap.set_bgm_volume(1.0)
        v_bgm_ref = meadow.volume
        assert 0.0 < v_bgm_ref <= 1.0
        ap.set_bgm_volume(0.5)
        assert meadow.volume == pytest.approx(v_bgm_ref * 0.5, rel=1e-4)
        ap.set_bgm_volume(1.8)
        assert meadow.volume == pytest.approx(v_bgm_ref, rel=1e-4) and meadow.volume <= 1.0
        ap.set_bgm_volume(-0.5)
        assert meadow.volume == pytest.approx(0.0)

        ap.set_ambient("ambient_night")
        night = env.fake_loader.sounds["ambient_night"]
        assert meadow.stop_count >= 1
        assert night.loop is True and night.play_count == 1
        ap.stop_ambient()
        assert night.stop_count >= 1

        # set_sfx_volume 0.0 하한(0.05 floor 금지) 및 1.8->1.0 상한 클램프
        ap.set_sfx_volume(1.0)
        ap.play("hit", volume_scale=1.0)
        hit_snd = env.fake_loader.sounds["hit"]
        v_ref = hit_snd.played_volumes[-1]
        assert v_ref > 0.0

        ap.set_sfx_volume(-0.5)
        before_cnt = hit_snd.play_count
        ap.play("hit", volume_scale=0.5)
        assert (hit_snd.play_count == before_cnt) or (hit_snd.played_volumes[-1] == pytest.approx(0.0))

        ap.set_sfx_volume(1.8)
        ap.play("hit", volume_scale=1.0)
        assert hit_snd.played_volumes[-1] == pytest.approx(v_ref, rel=1e-4)

        # sfx_volume * volume_scale 곱셈 및 공유 Sound 볼륨 영구 드리프트 없음
        ap.set_sfx_volume(0.5)
        ap.play("hit", volume_scale=0.4)
        assert hit_snd.played_volumes[-1] == pytest.approx(v_ref * 0.2, rel=1e-4)
        ap.set_sfx_volume(1.0)
        ap.play("hit", volume_scale=0.2)
        assert hit_snd.played_volumes[-1] == pytest.approx(v_ref * 0.2, rel=1e-4)
        ap.play("hit", volume_scale=1.0)
        assert hit_snd.played_volumes[-1] == pytest.approx(v_ref, rel=1e-4)


# ---------------- 5. atlas.py 직접 테스트 (스텁 없음) ----------------


def test_atlas_direct_unstubbed_256_rgba_and_cache(tmp_path: Path) -> None:
    """atlas.py는 엔진 스텁 없이 256×256 RGBA PNG를 생성하고 캐시 히트(mtime 유지) 및 손상 재생성을 처리한다."""
    target = tmp_path / "voxel_atlas.png"
    out = atlas.ensure_voxel_atlas(target)
    assert out.is_file() and out.stat().st_size > 100
    with Image.open(out) as img:
        assert img.format == "PNG"
        assert img.mode == "RGBA"
        assert img.size == (512, 512)
    mtime1 = out.stat().st_mtime_ns
    out2 = atlas.ensure_voxel_atlas(target)
    assert out2 == out
    assert out2.stat().st_mtime_ns == mtime1, "유효 캐시가 있는데도 아틀라스를 불필요하게 재생성함"

    # 손상 바이트 덮어쓰기 후 자동 재생성 검증
    out.write_bytes(b"CORRUPT")
    out3 = atlas.ensure_voxel_atlas(target)
    assert out3 == out and out3.stat().st_size > 100
    with Image.open(out3) as img:
        assert img.format == "PNG"
        assert img.mode == "RGBA"
        assert img.size == (512, 512)


# ---------------- 6. sys.modules 및 부모 패키지 속성 누수 가드 ----------------


def test_stub_sys_modules_zero_leak_guard() -> None:
    """스텁 컨텍스트 종료 후 ursina/panda3d, 렌더·앱 모듈, 부모 패키지 속성이 모두 원복되어야 한다."""
    before_ursina = sys.modules.get("ursina")
    before_p3d = sys.modules.get("panda3d")
    before_hud = sys.modules.get("voxel_frontier.render.hud")
    before_app = sys.modules.get("voxel_frontier.app")
    vf_pkg = sys.modules.get("voxel_frontier")
    before_vf_has_app = vf_pkg is not None and "app" in vf_pkg.__dict__
    before_vf_app = vf_pkg.__dict__.get("app") if vf_pkg is not None else None
    render_pkg = sys.modules.get("voxel_frontier.render")
    before_pkg_hud = getattr(render_pkg, "hud", None) if render_pkg is not None else None
    with load_with_render_stubs(
        ["voxel_frontier.render.hud", "voxel_frontier.render.entity_renderer", "voxel_frontier.app"]
    ):
        assert "ursina" in sys.modules
        assert "voxel_frontier.render.hud" in sys.modules
        assert "voxel_frontier.app" in sys.modules
        assert sys.modules["voxel_frontier"].app is sys.modules["voxel_frontier.app"]
    assert sys.modules.get("ursina") is before_ursina
    assert sys.modules.get("panda3d") is before_p3d
    assert sys.modules.get("voxel_frontier.render.hud") is before_hud
    assert sys.modules.get("voxel_frontier.app") is before_app
    vf_pkg_after = sys.modules.get("voxel_frontier")
    after_vf_has_app = vf_pkg_after is not None and "app" in vf_pkg_after.__dict__
    assert after_vf_has_app == before_vf_has_app, "부모 패키지 voxel_frontier.app 속성이 누수됨"
    if before_vf_has_app and vf_pkg_after is not None:
        assert vf_pkg_after.__dict__.get("app") is before_vf_app
    render_pkg_after = sys.modules.get("voxel_frontier.render")
    after_pkg_hud = getattr(render_pkg_after, "hud", None) if render_pkg_after is not None else None
    assert after_pkg_hud is before_pkg_hud, "부모 패키지 voxel_frontier.render.hud 속성이 누수됨"
