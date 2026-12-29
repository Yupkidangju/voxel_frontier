"""M5 애플리케이션 통합(app.py) 회귀·연동 테스트.

`tests/e2e/_render_fakes.py`의 타입 스텁과 격리 컨텍스트를 사용해
`ursina`/`panda3d` 창 생성 없이 `VoxelFrontierApp`의 이벤트·오디오·HUD·입력·CLI 계약을 검증한다.
"""

from __future__ import annotations

import logging
from pathlib import Path
import sys
import types

import pytest

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
    try:
        from tests.e2e._render_fakes import FakeFilename, load_with_render_stubs
    finally:
        sys.path.remove(_REPO_ROOT)
else:
    from tests.e2e._render_fakes import FakeFilename, load_with_render_stubs

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.types import (
    CHEST_SIZE,
    CURRENT_SCHEMA_VERSION,
    ActionResult,
    GameMode,
    ItemStack,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import ITEMS, tr
from voxel_frontier.game.entities import VehicleEntity
from voxel_frontier.game.save_store import SaveStore
from voxel_frontier.game.simulation import BossStatus, InteractPrompt, SimulationEngine


def _make_meta(slot_id: str = "m5_test", seed: int = 4242) -> WorldMeta:
    now = "2026-12-24T00:00:00+00:00"
    return WorldMeta(CURRENT_SCHEMA_VERSION, slot_id, "M5 테스트", seed, now, now, 1, 0.15, 0.0)


def _make_sim(seed: int = 4242) -> SimulationEngine:
    sim = SimulationEngine(_make_meta(seed=seed), None)
    sim.mode = GameMode.PLAYING
    return sim


def _make_recorder_app(app_mod: types.ModuleType, sim: SimulationEngine | None = None):
    """VoxelFrontierApp 메서드를 직접 실행할 수 있는 기록용 경량 인스턴스를 구성한다."""
    inst = object.__new__(app_mod.VoxelFrontierApp)
    sfx_calls: list[tuple[str, float]] = []
    ambient_calls: list[str] = []
    stop_ambient_calls: list[bool] = []
    toasts: list[str] = []
    hud_events: list[tuple] = []
    world_syncs: list[bool] = []
    entity_events: list[list] = []
    entity_syncs: list[int] = []
    cam_snaps: list[bool] = []

    inst.project_root = Path(".")
    inst.saves_dir = Path("saves")
    inst.cache_dir = Path(".cache")
    inst.smoke_frames = 0
    inst.screenshot_path = None
    inst.demo_phase23 = False
    inst.no_save = False
    inst._frame_count = 0
    inst._smoke_failed = False
    inst.save_store = None
    inst.sim = sim
    inst.mode = GameMode.PLAYING if sim is not None else GameMode.TITLE
    inst.cam_yaw_target = 45.0
    inst.cam_yaw = 45.0
    inst.cam_pitch = 38.0
    inst.cam_dist = 42.0
    inst._shake_timer = 0.0
    inst._shake_amp = 0.0
    inst._hit_stop = 0.0
    inst._victory_shown = False
    inst._edges = {}

    inst.audio = types.SimpleNamespace(
        play=lambda name, volume_scale=1.0: sfx_calls.append((name, float(volume_scale))),
        set_ambient=lambda track: ambient_calls.append(track),
        stop_ambient=lambda: stop_ambient_calls.append(True),
        set_sfx_volume=lambda v: hud_events.append(("sfx_vol", v)),
        set_bgm_volume=lambda v: hud_events.append(("bgm_vol", v)),
        toggle_mute=lambda: True,
    )
    inst.hud = types.SimpleNamespace(
        screen_root=types.SimpleNamespace(children=[]),
        _keybinds_open=False,
        _milestones_open=False,
        _victory_open=False,
        show_toast=lambda text, duration=2.6: (toasts.append(text), hud_events.append(("toast", text))),
        show_title=lambda: hud_events.append(("show_title",)),
        show_world_select=lambda slots: hud_events.append(("show_world_select", len(slots))),
        show_playing=lambda: hud_events.append(("show_playing",)),
        show_paused=lambda: hud_events.append(("show_paused",)),
        show_inventory=lambda s: hud_events.append(("show_inventory", s)),
        open_inventory=lambda initial_category=None, sim=None: hud_events.append(("open_inventory", initial_category, sim)),
        show_storage=lambda s: hud_events.append(("show_storage", s)),
        show_waypoint=lambda s: hud_events.append(("show_waypoint", s)),
        show_dead=lambda s: hud_events.append(("show_dead", s)),
        show_victory_modal=lambda s: hud_events.append(("show_victory_modal", s)),
        clear_transient_state=lambda: hud_events.append(("clear_transient_state",)),
        toggle_milestones=lambda s: hud_events.append(("toggle_milestones", s)),
        toggle_minimap_size=lambda: hud_events.append(("toggle_minimap_size",)),
        flash_hurt=lambda: hud_events.append(("flash_hurt",)),
        update_hud=lambda s, dt: hud_events.append(("update_hud", dt)),
    )
    inst.world_renderer = types.SimpleNamespace(
        clear=lambda: hud_events.append(("world_clear",)),
        sync=lambda _s, initial_burst=False: world_syncs.append(bool(initial_burst)),
    )
    inst.entity_renderer = types.SimpleNamespace(
        clear=lambda: hud_events.append(("entity_clear",)),
        handle_events=lambda evs: entity_events.append(list(evs)),
        sync=lambda _s, _dt, _tb, _pb: entity_syncs.append(1),
    )
    inst.app = types.SimpleNamespace(
        loader=None,
        win=types.SimpleNamespace(saveScreenshot=lambda _fn: True),
        run=lambda: None,
    )
    rec = {
        "sfx": sfx_calls,
        "ambient": ambient_calls,
        "stop_ambient": stop_ambient_calls,
        "toasts": toasts,
        "hud": hud_events,
        "world_syncs": world_syncs,
        "entity_events": entity_events,
        "entity_syncs": entity_syncs,
        "cam_snaps": cam_snaps,
    }
    return inst, rec


def test_dispatch_events_all_34_event_kinds_and_sfx_mapping() -> None:
    """34개 전체 EventKind 처리, SFX/토스트 매핑, 거리 기반 음량 감쇠·카메라 흔들림 차단을 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        sim.player.pos = Vec3(0.0, 10.0, 0.0)
        app, rec = _make_recorder_app(app_mod, sim)

        sample_events = [
            make_event(EventKind.ATTACK_SWING),
            make_event(EventKind.BLOCK_BROKEN, x=0, y=10, z=0, block_id=1),
            make_event(EventKind.BLOCK_PLACED, x=0, y=10, z=0, block_id=1),
            make_event(EventKind.BOSS_AOE, pos=[0.0, 10.0, 0.0], radius=4.0),
            make_event(EventKind.BOSS_DEFEATED, enemy_id="forest_guardian", pos=[0.0, 10.0, 0.0]),
            make_event(EventKind.BOSS_SPAWN, enemy_id="forest_guardian", pos=[0.0, 10.0, 0.0]),
            make_event(EventKind.CROP_HARVEST, x=0, y=10, z=0, qty=1),
            make_event(EventKind.DASH, pos=[0.0, 10.0, 0.0], dir=[0.0, 1.0]),
            make_event(EventKind.DOOR_TOGGLE, x=0, y=10, z=0, is_open=True),
            make_event(EventKind.FISHING_BITE, pos=[0.0, 10.0, 0.0]),
            make_event(EventKind.FISHING_CAST, pos=[0.0, 10.0, 0.0]),
            make_event(EventKind.FISHING_CATCH, pos=[0.0, 10.0, 0.0], item_id="raw_fish"),
            make_event(EventKind.HIT, pos=[0.0, 10.0, 0.0], damage=10, is_crit=True, hit_stop=0.05),
            make_event(EventKind.LEVEL_UP, level=2),
            make_event(EventKind.PICKUP, item_id="wood_log", qty=1),
            make_event(EventKind.PLAYER_DEAD, gravestone_pos=[0.0, 10.0, 0.0]),
            make_event(EventKind.PLAYER_HURT, damage=5, pos=[0.0, 10.0, 0.0]),
            make_event(EventKind.RAID_START, day=2, count=3),
            make_event(EventKind.SKILL_CAST, skill_id="whirlwind", pos=[0.0, 10.0, 0.0], radius=3.2),
            make_event(EventKind.TELEPORT, origin=[0.0, 10.0, 0.0], target=[10.0, 10.0, 0.0]),
            make_event(EventKind.TOAST, text="테스트 알림"),
            make_event(EventKind.TRAP_TRIGGER, x=0, y=10, z=0, kind="spike_trap"),
            make_event(EventKind.TURRET_SHOT, origin=[0.0, 10.0, 0.0], target=[2.0, 10.0, 0.0]),
            make_event(EventKind.VEHICLE_TOGGLE, kind="minecart", mounted=True),
            make_event(EventKind.CONSUME, item_id="bread", qty=1, kind="food"),
            make_event(EventKind.GRAVESTONE_RECOVERED, count=2, pos=[0.0, 10.0, 0.0]),
            make_event(EventKind.STARVATION_WARNING, hp=10),
            make_event(EventKind.DUSK_WARNING, day=1),
            make_event(EventKind.CRAFT_DONE, recipe_id="craft_torch", item_id="torch", qty=4),
            make_event(EventKind.UPGRADE_DONE, slot_key="weapon", level=1),
            make_event(EventKind.MILESTONE_COMPLETED, milestone_id="first_timber", title="개척의 첫걸음", xp=40),
            make_event(EventKind.TROPHY_PLACED, pedestal_id="forest_pedestal", boss_id="forest_guardian", placed_count=1),
            make_event(EventKind.STRUCTURE_DAMAGED, structure_id="s1", structure_type="wood_wall", pos=[0.0, 10.0, 0.0], hp=50, max_hp=100),
            make_event(EventKind.VEHICLE_RECLAIMED, vehicle_type="minecart", pos=[0.0, 10.0, 0.0]),
        ]
        assert {ev.kind for ev in sample_events} == set(EventKind)
        assert len(sample_events) == 34

        app._dispatch_events(sample_events)

        played = [name for name, _ in rec["sfx"]]
        for expected in (
            "swing",
            "mine",
            "place",
            "dead",
            "eat",
            "craft",
            "upgrade",
            "milestone",
            "boss_roar",
            "fishing_bite",
            "harvest",
            "waypoint",
            "hurt",
            "turret_shot",
        ):
            assert expected in played, f"누락된 SFX: {expected}"
        assert "테스트 알림" in rec["toasts"]
        assert "허기가 바닥났습니다! 음식을 섭취하세요." in rec["toasts"]
        assert "해가 저뭅니다. 곧 밤이 찾아옵니다!" in rec["toasts"]
        assert f"{tr(ITEMS['minecart'].name_key)} 회수 완료" in rec["toasts"]
        assert ("flash_hurt",) in rec["hud"]

        # 거리 기반 음량 감쇠 및 원거리 흔들림/히트스톱 억제 검증
        rec["sfx"].clear()
        app._shake_timer = 0.0
        app._shake_amp = 0.0
        app._hit_stop = 0.0
        app._dispatch_events([make_event(EventKind.HIT, pos=[0.0, 10.0, 0.0], damage=5, hit_stop=0.03)])
        assert rec["sfx"][-1] == ("hit", pytest.approx(1.0))
        assert app._shake_timer > 0.0 and app._hit_stop > 0.0

        rec["sfx"].clear()
        app._shake_timer = 0.0
        app._shake_amp = 0.0
        app._hit_stop = 0.0
        app._dispatch_events([make_event(EventKind.HIT, pos=[14.0, 10.0, 0.0], damage=5, hit_stop=0.05)])
        assert rec["sfx"][-1] == ("hit", pytest.approx(0.5))
        assert app._shake_timer == 0.0 and app._hit_stop == 0.0

        rec["sfx"].clear()
        app._dispatch_events([make_event(EventKind.HIT, pos=[30.0, 10.0, 0.0], damage=5, hit_stop=0.05)])
        assert rec["sfx"][-1] == ("hit", pytest.approx(0.0))
        assert app._shake_timer == 0.0

        # 원거리 BOSS_AOE / TURRET_SHOT / TRAP_TRIGGER / STRUCTURE_DAMAGED 무진동 검증
        rec["sfx"].clear()
        app._shake_timer = 0.0
        app._dispatch_events([
            make_event(EventKind.BOSS_AOE, pos=[20.0, 10.0, 0.0], radius=4.0),
            make_event(EventKind.TURRET_SHOT, origin=[5.0, 10.0, 0.0], target=[9.0, 10.0, 0.0]),
            make_event(EventKind.TRAP_TRIGGER, x=5, y=10, z=0, kind="spike_trap"),
            make_event(EventKind.STRUCTURE_DAMAGED, pos=[5.0, 10.0, 0.0]),
        ])
        assert app._shake_timer == 0.0
        assert rec["sfx"][0][0] == "raid_horn" and 0.0 < rec["sfx"][0][1] < 0.85

        # 3번째 제단 안치 시 milestone 효과음 확인
        rec["sfx"].clear()
        app._dispatch_events([make_event(EventKind.TROPHY_PLACED, placed_count=3)])
        assert rec["sfx"][-1][0] == "milestone"


def test_victory_modal_fires_once_and_skips_already_cleared_load(monkeypatch: pytest.MonkeyPatch) -> None:
    """3대 보스 전원 토벌 시 승리 모달이 1회만 열리고, 이미 클리어된 월드 로드는 건너뛴다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)
        app._edges["r"] = True

        # 빈 boss_progress()는 오동작으로 승리 모달을 열면 안 됨
        monkeypatch.setattr(sim, "boss_progress", lambda: [])
        app._dispatch_events([make_event(EventKind.BOSS_DEFEATED, enemy_id="forest_guardian")])
        assert not any(ev[0] == "show_victory_modal" for ev in rec["hud"])
        assert rec["sfx"][-1][0] == "levelup"

        # 3대 보스 전부 처치 상태 → 1회 승리 모달 + 일시정지 + 입력 버퍼 비움
        cleared = [
            BossStatus("forest_guardian", "forest", "forest_totem", "forest_pedestal", True, False),
            BossStatus("mountain_golem_boss", "rock_snow_mountain", "mountain_totem", "mountain_pedestal", True, False),
            BossStatus("crystal_lord", "ancient_crystal", "crystal_totem", "crystal_pedestal", True, False),
        ]
        monkeypatch.setattr(sim, "boss_progress", lambda: cleared)
        rec["sfx"].clear()
        app._dispatch_events([make_event(EventKind.BOSS_DEFEATED, enemy_id="crystal_lord")])
        assert app._victory_shown is True
        assert app.mode == GameMode.PAUSED and sim.mode == GameMode.PAUSED
        assert app._edges == {}
        assert rec["sfx"][-1][0] == "victory"
        assert sum(1 for ev in rec["hud"] if ev[0] == "show_victory_modal") == 1

        # 재호출 시 중복 모달 금지
        app._dispatch_events([make_event(EventKind.BOSS_DEFEATED, enemy_id="crystal_lord")])
        assert sum(1 for ev in rec["hud"] if ev[0] == "show_victory_modal") == 1

        # 이미 3대 보스 처치된 스냅샷 진입 시 _victory_shown=True로 초기화
        monkeypatch.setattr(app_mod.SimulationEngine, "boss_progress", lambda _self: cleared)
        app._enter_world(_make_meta("cleared_world"), None)
        assert app._victory_shown is True
        rec["hud"].clear()
        rec["sfx"].clear()
        app._dispatch_events([make_event(EventKind.BOSS_DEFEATED, enemy_id="crystal_lord")])
        assert not any(ev[0] == "show_victory_modal" for ev in rec["hud"])
        assert rec["sfx"][-1][0] == "levelup"


def test_craft_upgrade_reclaim_flush_pending_no_double_sfx() -> None:
    """제작·강화·탈것 회수가 pending 이벤트를 플러시하며 중복 효과음 없이 동작하는지 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)

        # 제작 성공 (중복 ui_click 없음) — DBG-F052: INVENTORY 모드에서만 제작/강화 허용
        app.mode = GameMode.INVENTORY
        sim.inventory.add_item("wood_log", 4)
        app.craft_recipe("craft_planks")
        sfx_names = [n for n, _ in rec["sfx"]]
        assert "craft" in sfx_names
        assert "ui_click" not in sfx_names
        assert rec["entity_events"]

        # 제작 실패
        rec["sfx"].clear()
        app.craft_recipe("craft_iron_sword")
        assert [n for n, _ in rec["sfx"]] == ["error"]

        # 강화 성공 (중복 levelup 없음)
        sy = int(sim.world.get_surface_y(0, 0))
        sim.player.pos = Vec3(0.5, float(sy), 0.5)
        sim.structures[(0, sy, 0)] = StructureInstance("wb", "workbench", 0, sy, 0)
        sim.inventory.add_item("copper_ingot", 4)
        rec["sfx"].clear()
        app.upgrade_gear("weapon")
        sfx_names = [n for n, _ in rec["sfx"]]
        assert sfx_names == ["upgrade"]

        # 강화 실패
        rec["sfx"].clear()
        app.upgrade_gear("weapon")
        assert [n for n, _ in rec["sfx"]] == ["error"]

        # 탈것 회수 성공/실패
        app.mode = GameMode.PLAYING
        sim.vehicles["v1"] = VehicleEntity("v1", "minecart", Vec3(1.0, float(sy), 0.5))
        rec["sfx"].clear()
        rec["toasts"].clear()
        app.reclaim_vehicle("v1")
        assert [n for n, _ in rec["sfx"]] == ["pickup"]
        assert f"{tr(ITEMS['minecart'].name_key)} 회수 완료" in rec["toasts"]

        rec["sfx"].clear()
        app.reclaim_vehicle("missing_vehicle")
        assert [n for n, _ in rec["sfx"]] == ["error"]


def test_return_to_title_stops_ambient_checks_save_clears_edges_and_hud() -> None:
    """타이틀 복귀 시 앰비언트 중지·상태 초기화·clear_transient_state 선행 호출 및 저장 실패 안내를 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)
        app._edges["space"] = True
        app._hit_stop = 0.2
        app._shake_timer = 0.3
        app._shake_amp = 0.4
        app._victory_shown = True
        app.save_store = types.SimpleNamespace(
            save_world=lambda _m, _s: ActionResult(False, "INTERNAL_OS_ERROR_DETAIL")
        )

        app.return_to_title()

        assert rec["stop_ambient"] == [True]
        assert app._edges == {}
        assert app._hit_stop == 0.0 and app._shake_timer == 0.0 and app._shake_amp == 0.0
        assert app._victory_shown is False
        assert app.sim is None and app.mode == GameMode.TITLE

        # clear_transient_state가 show_title보다 먼저 호출되고, 실패 토스트는 show_title 이후 출력
        clear_idx = next(i for i, e in enumerate(rec["hud"]) if e[0] == "clear_transient_state")
        title_idx = next(i for i, e in enumerate(rec["hud"]) if e[0] == "show_title")
        toast_idx = next(i for i, e in enumerate(rec["hud"]) if e[0] == "toast")
        assert clear_idx < title_idx < toast_idx
        assert rec["sfx"][-1][0] == "error"
        assert "INTERNAL_OS_ERROR_DETAIL" not in rec["toasts"][-1]
        assert "로그 파일" in rec["toasts"][-1]


def test_manual_save_error_localized_and_no_save_mode_clean(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """manual_save 실패 시 원시 예외 미노출 및 --no-save 모드에서 saves/ 미생성을 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)
        app.save_store = types.SimpleNamespace(
            save_world=lambda _m, _s: ActionResult(False, "SECRET_RAW_TRACEBACK_DISK_ERR")
        )

        with caplog.at_level(logging.WARNING, logger="voxel_frontier"):
            app.manual_save()

        assert rec["sfx"][-1][0] == "error"
        assert rec["toasts"][-1] == "월드 저장에 실패했습니다. 로그 파일을 확인하세요."
        assert "SECRET_RAW_TRACEBACK_DISK_ERR" not in rec["toasts"][-1]
        assert "SECRET_RAW_TRACEBACK_DISK_ERR" in caplog.text

        # no_save=True, auto_start=True 실제 __init__ 실행 시 saves/ 미생성 확인
        class _DummyUrsina:
            def __init__(self, **_kwargs):
                self.loader = env.fake_loader
                self.win = types.SimpleNamespace(saveScreenshot=lambda _fn: True)

            def run(self) -> None:
                pass

        monkeypatch.setattr(app_mod, "Ursina", _DummyUrsina)
        monkeypatch.setattr(app_mod, "ensure_voxel_atlas", lambda p: p)
        monkeypatch.setattr(app_mod, "ensure_audio_assets", lambda _p: {})
        monkeypatch.setattr(app_mod, "install_korean_font", lambda: None)
        monkeypatch.setattr(app_mod, "VoxelWorldRenderer", lambda _p: types.SimpleNamespace(clear=lambda: None, sync=lambda *_a, **_kw: None))
        monkeypatch.setattr(app_mod, "EntityRenderer", lambda: types.SimpleNamespace(clear=lambda: None, handle_events=lambda _e: None, sync=lambda *_a, **_kw: None))
        monkeypatch.setattr(app_mod, "AudioPlayer", lambda *_a, **_kw: types.SimpleNamespace(play=lambda *_x, **_k: None, set_ambient=lambda _t: None, stop_ambient=lambda: None, set_sfx_volume=lambda _v: None, set_bgm_volume=lambda _v: None, toggle_mute=lambda: True))

        no_save_root = tmp_path / "nosave_root"
        real_app = app_mod.VoxelFrontierApp(no_save_root, auto_start=True, no_save=True)
        assert real_app.save_store is None
        assert not (no_save_root / "saves").exists()
        real_app.manual_save()
        assert not (no_save_root / "saves").exists()
        real_app.return_to_title()
        assert not (no_save_root / "saves").exists()


def test_teleport_and_respawn_camera_snap_initial_burst_and_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """웨이포인트 이동/부활 시 initial_burst 동기화, 카메라 스냅, 앰비언트 갱신, 실패 토스트를 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)
        monkeypatch.setattr(app, "_update_camera", lambda _dt, snap=False: rec["cam_snaps"].append(bool(snap)))

        sy = int(sim.world.get_surface_y(0, 0))
        sim.structures[(6, sy, 0)] = StructureInstance("wp1", "waypoint_obelisk", 6, sy, 0)
        app._edges["f"] = True

        # 이동 성공: 중복 ui_click 없음
        app.teleport_waypoint("wp1")
        assert rec["world_syncs"][-1] is True
        assert rec["cam_snaps"][-1] is True
        assert rec["ambient"]
        assert app._edges == {}
        assert [n for n, _ in rec["sfx"]] == ["waypoint"]

        # 이동 실패
        rec["sfx"].clear()
        rec["toasts"].clear()
        app.teleport_waypoint("nonexistent_wp")
        assert [n for n, _ in rec["sfx"]] == ["error"]
        assert rec["toasts"] == [tr("toast.out_of_range")]

        # 부활 성공
        rec["world_syncs"].clear()
        rec["cam_snaps"].clear()
        rec["ambient"].clear()
        app._edges["space"] = True
        sim.mode = GameMode.DEAD
        app.mode = GameMode.DEAD
        app.respawn_player()
        assert rec["world_syncs"][-1] is True
        assert rec["cam_snaps"][-1] is True
        assert rec["ambient"]
        assert app._edges == {}
        assert app.mode == GameMode.PLAYING

        # 부활 실패
        monkeypatch.setattr(sim, "respawn_player", lambda: ActionResult(False, "toast.out_of_range"))
        rec["sfx"].clear()
        rec["toasts"].clear()
        app.mode = GameMode.DEAD
        app.respawn_player()
        assert app.mode == GameMode.DEAD
        assert [n for n, _ in rec["sfx"]] == ["error"]
        assert rec["toasts"] == [tr("toast.out_of_range")]


@pytest.mark.parametrize(
    ("station_id", "expected_tab"),
    [
        ("workbench", "gear"),
        ("furnace", "smelt"),
        ("cooking_pot", "cook"),
        ("alchemy_bench", "alchemy"),
    ],
)
def test_station_f_opens_matching_craft_tab(
    station_id: str,
    expected_tab: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """시설 앞에서 F 입력 시 대응 제작 탭으로 인벤토리가 열리고 입력 버퍼가 비워진다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)
        app._edges["f"] = True
        app._edges["space"] = True

        monkeypatch.setattr(app, "_compute_mouse_aim_and_target", lambda: (0.0, 1.0, None, None))
        monkeypatch.setattr(
            sim,
            "nearest_interactable",
            lambda: InteractPrompt("station", station_id, "F", station_tab=expected_tab),
        )

        def _fake_step(_dt, inp):
            assert inp.interact_pressed is True
            sim.mode = GameMode.INVENTORY
            return []

        monkeypatch.setattr(sim, "step", _fake_step)
        monkeypatch.setattr(app, "_update_camera", lambda _dt, snap=False: None)
        app._update()

        assert app.mode == GameMode.INVENTORY
        assert app._edges == {}
        assert ("open_inventory", expected_tab, sim) in rec["hud"]


def test_input_world_select_esc_enter_paused_keybinds_and_milestones_j() -> None:
    """WORLD_SELECT Esc/Enter, PAUSED 키 안내 Esc, PLAYING J 토글 및 모달 Esc 우선순위를 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)

        # 월드 선택 화면에서 Esc 입력 시 임시 상태 초기화 후 타이틀 복귀
        app.mode = GameMode.WORLD_SELECT
        app._on_input("escape")
        assert app.mode == GameMode.TITLE
        assert ("clear_transient_state",) in rec["hud"]
        assert ("show_title",) in rec["hud"]

        # WORLD_SELECT Enter -> Text 헤더를 건너뛰고 실제 Button.on_click() 호출
        submitted: list[bool] = []
        app.mode = GameMode.WORLD_SELECT
        app.hud.screen_root.children = [
            types.SimpleNamespace(text=tr("btn.create_world")),
            types.SimpleNamespace(text=tr("btn.create_world"), on_click=lambda: submitted.append(True)),
        ]
        app._on_input("enter")
        assert submitted == [True]

        # PAUSED + _keybinds_open=True -> Esc가 재개가 아닌 show_paused() 호출
        rec["hud"].clear()
        app.mode = GameMode.PAUSED
        app.hud._keybinds_open = True
        app._on_input("escape")
        assert app.mode == GameMode.PAUSED
        assert ("show_paused",) in rec["hud"]

        # 플레이 중 J 입력 시 마일스톤 패널 토글
        rec["hud"].clear()
        app.mode = GameMode.PLAYING
        app.hud._keybinds_open = False
        app._on_input("j")
        assert ("toggle_milestones", sim) in rec["hud"]

        # PLAYING + _milestones_open=True -> Esc가 일시정지 대신 마일스톤 닫기
        rec["hud"].clear()
        app.hud._milestones_open = True
        app._on_input("escape")
        assert app.mode == GameMode.PLAYING
        assert ("toggle_milestones", sim) in rec["hud"]

        # PLAYING + I 진입 시 _edges 초기화
        app.hud._milestones_open = False
        app._edges["space"] = True
        app._on_input("i")
        assert app.mode == GameMode.INVENTORY
        assert app._edges == {}


def test_hud_callbacks_deposit_all_skill_volume_fullscreen_fps(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HudController 6개 콜백 연결, FPS 기본 OFF, 일괄 보관, 스킬 버퍼, 슬롯 클릭 피드백을 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, env):
        app_mod = mods["voxel_frontier.app"]
        captured_hud_kwargs: dict[str, object] = {}

        class _DummyUrsina:
            def __init__(self, **_kwargs):
                self.loader = env.fake_loader
                self.win = types.SimpleNamespace(saveScreenshot=lambda _fn: True)

        def _capture_hud(**kwargs):
            captured_hud_kwargs.update(kwargs)
            return types.SimpleNamespace(
                screen_root=types.SimpleNamespace(children=[]),
                show_title=lambda: None,
                show_playing=lambda: None,
            )

        env.window.fps_counter.enabled = True
        monkeypatch.setattr(app_mod, "Ursina", _DummyUrsina)
        monkeypatch.setattr(app_mod, "HudController", _capture_hud)
        monkeypatch.setattr(app_mod, "ensure_voxel_atlas", lambda p: p)
        monkeypatch.setattr(app_mod, "ensure_audio_assets", lambda _p: {})
        monkeypatch.setattr(app_mod, "install_korean_font", lambda: None)
        monkeypatch.setattr(app_mod, "VoxelWorldRenderer", lambda _p: types.SimpleNamespace(clear=lambda: None, sync=lambda *_a, **_kw: None))
        monkeypatch.setattr(app_mod, "EntityRenderer", lambda: types.SimpleNamespace(clear=lambda: None, handle_events=lambda _e: None, sync=lambda *_a, **_kw: None))
        monkeypatch.setattr(app_mod, "AudioPlayer", lambda *_a, **_kw: types.SimpleNamespace(play=lambda *_x, **_k: None, set_ambient=lambda _t: None, stop_ambient=lambda: None, set_sfx_volume=lambda _v: None, set_bgm_volume=lambda _v: None, toggle_mute=lambda: True))

        real_app = app_mod.VoxelFrontierApp(tmp_path / "cb_root", no_save=True)
        assert env.window.fps_counter.enabled is False
        for cb_name in (
            "on_deposit_all",
            "on_sfx_volume",
            "on_bgm_volume",
            "on_toggle_fullscreen",
            "on_toggle_fps",
            "on_use_skill",
        ):
            assert callable(captured_hud_kwargs[cb_name])

        assert real_app.toggle_fullscreen() is True
        assert env.window.fullscreen is True
        assert real_app.toggle_fps() is True
        assert env.window.fps_counter.enabled is True

        # deposit_all 시나리오 (성공 / 부분 / 빈 백팩 / 만석 / 범위 밖)
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)
        sy = int(sim.world.get_surface_y(0, 0))
        sim.player.pos = Vec3(0.5, float(sy), 0.5)
        sim.structures[(1, sy, 0)] = StructureInstance("c1", "chest", 1, sy, 0)
        sim.chests["c1"] = [None] * CHEST_SIZE
        sim.active_chest_id = "c1"

        # 빈 백팩 (STORAGE 모드 가드 적용)
        app.mode = GameMode.STORAGE
        app.deposit_all()
        assert rec["sfx"][-1][0] == "error"
        assert rec["toasts"][-1] == tr("toast.backpack_empty")

        # 성공
        sim.inventory.backpack[0] = ItemStack("dirt", 5)
        app.deposit_all()
        assert rec["sfx"][-1][0] == "pickup"
        assert "5개" in rec["toasts"][-1]

        # 만석 (보관함 가득 참 + 남은 칸 있음)
        sim.chests["c1"] = [ItemStack("cobblestone", 99) for _ in range(CHEST_SIZE)]
        sim.inventory.backpack[0] = ItemStack("dirt", 3)
        app.deposit_all()
        assert rec["sfx"][-1][0] == "error"
        assert rec["toasts"][-1] == tr("toast.chest_full")

        # 범위 밖
        sim.active_chest_id = "missing"
        app.deposit_all()
        assert rec["sfx"][-1][0] == "error"
        assert rec["toasts"][-1] == tr("toast.out_of_range")

        # 스킬 버튼 버퍼링은 PLAYING에서만 허용
        app.mode = GameMode.PAUSED
        app.use_skill("whirlwind")
        assert app._edges == {}
        app.mode = GameMode.PLAYING
        app.use_skill("whirlwind")
        app.use_skill("ground_slam")
        app.use_skill("vital_surge")
        assert app._edges == {"r": True, "v": True, "c": True}

        # 인벤토리/보관함 슬롯 클릭 피드백
        rec["sfx"].clear()
        rec["toasts"].clear()
        app.mode = GameMode.INVENTORY
        sim.inventory.backpack[1] = None
        app.handle_inv_click("backpack", 1)
        assert rec["sfx"] == [] and rec["toasts"] == []

        sim.active_chest_id = "c1"
        sim.chests["c1"] = [ItemStack("cobblestone", 99) for _ in range(CHEST_SIZE)]
        app.mode = GameMode.STORAGE
        app.handle_inv_click("backpack", 0)
        assert rec["sfx"][-1][0] == "error"
        assert rec["toasts"][-1] == tr("toast.chest_full")

        for i in range(len(sim.inventory.hotbar)):
            sim.inventory.hotbar[i] = ItemStack("dirt", 99)
        for i in range(len(sim.inventory.backpack)):
            sim.inventory.backpack[i] = ItemStack("dirt", 99)
        app.handle_chest_click(0)
        assert rec["sfx"][-1][0] == "error"
        assert rec["toasts"][-1] == tr("toast.inv_full")


def test_screenshot_uses_filename_from_os_specific_with_hangul_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """한글 경로 스크린샷 캡처 시 Filename.fromOsSpecific 사용 및 실패 시 종료 코드 1 설정을 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        app, _rec = _make_recorder_app(app_mod, None)
        hangul_shot = tmp_path / "한글_스모크" / "캡처.png"
        app.smoke_frames = 1
        app.screenshot_path = hangul_shot

        seen_args: list[object] = []

        def _ok_save(arg: object) -> bool:
            seen_args.append(arg)
            return True

        app.app.win = types.SimpleNamespace(saveScreenshot=_ok_save)
        app._update()
        assert hangul_shot.parent.is_dir()
        assert isinstance(seen_args[0], FakeFilename)
        assert str(hangul_shot.resolve()) in FakeFilename.calls
        assert app._smoke_failed is False

        # saveScreenshot False 반환 시 _smoke_failed=True
        app._frame_count = 0
        app.app.win = types.SimpleNamespace(saveScreenshot=lambda _arg: False)
        app._update()
        assert app._smoke_failed is True


def test_frozen_fatal_error_dialog_and_cli_no_save_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--no-save 플래그, smoke+auto-start 기본 no_save=True, frozen Win32 오류 대화상자 폴백을 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        init_calls: list[dict[str, object]] = []

        class _FakeApp:
            def __init__(self, **kwargs):
                init_calls.append(kwargs)
                self._smoke_failed = False

            def run(self) -> None:
                pass

        monkeypatch.setattr(app_mod, "resolve_runtime_root", lambda: tmp_path)
        monkeypatch.setattr(app_mod, "_configure_logging", lambda _root, enable_stream=None: tmp_path / "logs" / "voxel_frontier.log")
        monkeypatch.setattr(app_mod, "VoxelFrontierApp", _FakeApp)

        assert app_mod.main(["--smoke-frames", "1", "--no-save"]) == 0
        assert init_calls[-1]["no_save"] is True

        # --no-save 미지정이어도 --smoke-frames + --auto-start면 기본 no_save=True
        assert app_mod.main(["--smoke-frames", "5", "--auto-start"]) == 0
        assert init_calls[-1]["no_save"] is True

        # save 실패 플래그 시 main() 반환 코드 1
        class _FailSmokeApp(_FakeApp):
            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self._smoke_failed = True

        monkeypatch.setattr(app_mod, "VoxelFrontierApp", _FailSmokeApp)
        assert app_mod.main(["--smoke-frames", "1", "--no-save"]) == 1

        # frozen + win32 + smoke_frames=0 → ctypes MessageBoxW 호출 후 1 반환
        dialog_calls: list[tuple] = []
        fake_ctypes = types.SimpleNamespace(
            windll=types.SimpleNamespace(
                user32=types.SimpleNamespace(
                    MessageBoxW=lambda hwnd, msg, title, flags: dialog_calls.append((hwnd, msg, title, flags))
                )
            )
        )
        monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "platform", "win32")

        class _BoomApp:
            def __init__(self, **_kwargs):
                raise RuntimeError("boom-secret-detail")

        monkeypatch.setattr(app_mod, "VoxelFrontierApp", _BoomApp)
        assert app_mod.main([]) == 1
        assert len(dialog_calls) == 1
        assert dialog_calls[0][2] == tr("game.title")
        assert "RuntimeError" in dialog_calls[0][1]
        assert "boom-secret-detail" not in dialog_calls[0][1]

        # smoke_frames > 0이면 CI 행 방지를 위해 대화상자 억제
        dialog_calls.clear()
        with pytest.raises(RuntimeError, match="boom-secret-detail"):
            app_mod.main(["--smoke-frames", "1"])
        assert dialog_calls == []


def test_ambient_switches_dynamically_in_update(monkeypatch: pytest.MonkeyPatch) -> None:
    """_update()가 바이옴/시간대/보스 상태 변화에 따라 audio.set_ambient를 호출하는지 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)
        monkeypatch.setattr(app, "_compute_mouse_aim_and_target", lambda: (0.0, 1.0, None, None))
        monkeypatch.setattr(sim, "step", lambda _dt, _inp: [])
        monkeypatch.setattr(app, "_update_camera", lambda _dt, snap=False: None)

        tracks = iter(["ambient_meadow", "ambient_night", "ambient_crystal", "ambient_boss"])
        monkeypatch.setattr(sim, "active_ambient_track", lambda: next(tracks))

        for _ in range(4):
            app._update()

        assert rec["ambient"] == [
            "ambient_meadow",
            "ambient_night",
            "ambient_crystal",
            "ambient_boss",
        ]


def test_mutual_kill_player_dead_takes_precedence_over_victory(monkeypatch: pytest.MonkeyPatch) -> None:
    """같은 틱에 마지막 보스 처치와 플레이어 사망이 겹치면 DEAD가 승리 모달을 덮어쓰지 않고 우선한다."""
    cleared = [
        BossStatus("forest_guardian", "forest", "forest_totem", "forest_pedestal", True, False),
        BossStatus("mountain_golem_boss", "rock_snow_mountain", "mountain_totem", "mountain_pedestal", True, False),
        BossStatus("crystal_lord", "ancient_crystal", "crystal_totem", "crystal_pedestal", True, False),
    ]
    for ev_order in (
        [
            make_event(EventKind.BOSS_DEFEATED, enemy_id="crystal_lord"),
            make_event(EventKind.PLAYER_DEAD, gravestone_pos=[0, 10, 0]),
        ],
        [
            make_event(EventKind.PLAYER_DEAD, gravestone_pos=[0, 10, 0]),
            make_event(EventKind.BOSS_DEFEATED, enemy_id="crystal_lord"),
        ],
    ):
        with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
            app_mod = mods["voxel_frontier.app"]
            sim = _make_sim()
            app, rec = _make_recorder_app(app_mod, sim)
            monkeypatch.setattr(app, "_compute_mouse_aim_and_target", lambda: (0.0, 1.0, None, None))
            monkeypatch.setattr(app, "_update_camera", lambda _dt, snap=False: None)
            monkeypatch.setattr(sim, "boss_progress", lambda: cleared)

            def _mutual_step(_dt, _inp, _evs=ev_order):
                sim.player.hp = 0.0
                sim.mode = GameMode.DEAD
                return list(_evs)

            monkeypatch.setattr(sim, "step", _mutual_step)
            app._update()

            assert app.mode == GameMode.DEAD
            assert sim.mode == GameMode.DEAD
            assert app._victory_shown is False
            assert any(e[0] == "show_dead" for e in rec["hud"])
            assert not any(e[0] == "show_victory_modal" for e in rec["hud"])
            assert "dead" in [n for n, _ in rec["sfx"]]
            assert "victory" not in [n for n, _ in rec["sfx"]]


def test_hit_stop_malformed_and_smoke_never_stalls(monkeypatch: pytest.MonkeyPatch) -> None:
    """비정상/비유한 hit_stop은 안전 무시·상한 제한되며 스모크 종료 프레임을 지연시키지 않는다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)
        monkeypatch.setattr(app, "_compute_mouse_aim_and_target", lambda: (0.0, 1.0, None, None))
        monkeypatch.setattr(sim, "step", lambda _dt, _inp: [])
        monkeypatch.setattr(app, "_update_camera", lambda _dt, snap=False: None)

        sy = float(sim.player.pos.y)
        for bad_hs in (None, "bad", 10**400, float("inf"), float("nan"), True, -1.0):
            app._hit_stop = 0.0
            app._dispatch_events([make_event(EventKind.HIT, pos=(0.0, sy, 0.0), hit_stop=bad_hs)])
            assert app._hit_stop == 0.0

        app._hit_stop = 0.0
        app._dispatch_events([make_event(EventKind.HIT, pos=(0.0, sy, 0.0), hit_stop=5.0)])
        assert app._hit_stop == pytest.approx(app_mod._MAX_HIT_STOP)

        # 유한 hit_stop 중에도 목표 smoke_frames에서 즉시 quit 호출
        quit_calls: list[bool] = []
        monkeypatch.setattr(app_mod.application, "quit", lambda: quit_calls.append(True))
        monkeypatch.setattr(app_mod.utime, "dt", 0.016, raising=False)
        app.smoke_frames = 2
        app._frame_count = 0
        app._hit_stop = 0.05
        app._update()
        assert app._frame_count == 1 and quit_calls == []
        app._update()
        assert app._frame_count == 2 and quit_calls == [True]

        # 직접 주입된 inf hit_stop 및 nan dt도 안전 복구
        app._hit_stop = float("inf")
        monkeypatch.setattr(app_mod.utime, "dt", float("nan"), raising=False)
        app.smoke_frames = 0
        app._update()
        assert app._hit_stop == 0.0
        assert rec["hud"][-1] == ("update_hud", 0.016)


def test_malformed_toast_and_trophy_placed_payloads() -> None:
    """누락·비정상 페이로드를 가진 TOAST/TROPHY_PLACED 및 비정상 이벤트 항목을 크래시 없이 무시한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)

        app._dispatch_events(
            ev
            for ev in [
                GameEvent(EventKind.TOAST, {}),
                GameEvent(EventKind.TOAST, None),
                GameEvent(EventKind.TOAST, {"text": 123}),
                GameEvent(EventKind.TOAST, {"text": ""}),
                GameEvent(EventKind.TOAST, {"text": "정상 알림"}),
                "not_an_event",
                types.SimpleNamespace(kind=None, payload={}),
            ]
        )
        assert rec["toasts"] == ["정상 알림"]

        for bad_count in ("bad", None, float("nan"), float("inf"), True):
            rec["sfx"].clear()
            app._dispatch_events([make_event(EventKind.TROPHY_PLACED, placed_count=bad_count)])
            assert [n for n, _ in rec["sfx"]] == ["upgrade"]

        for triple_count in (3, 3.0, 10**400):
            rec["sfx"].clear()
            app._dispatch_events([make_event(EventKind.TROPHY_PLACED, placed_count=triple_count)])
            assert [n for n, _ in rec["sfx"]] == ["milestone"]


def test_deposit_all_masks_raw_error_mode_guards_and_missing_chest(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """보관함 원시 오류 마스킹, 모달 콜백 모드 가드, active_chest_id 부재 시 out_of_range 처리를 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)

        # PLAYING 모드에서는 보관함/해제 콜백이 모달을 열지 않아야 함
        app.mode = GameMode.PLAYING
        sim.inventory.equipment["weapon"] = ItemStack("iron_sword", 1)
        app.deposit_all()
        app.handle_chest_click(0)
        app.handle_unequip("weapon")
        assert rec["hud"] == [] and rec["sfx"] == [] and rec["toasts"] == []

        # STORAGE 원시 내부 오류 문자열 마스킹 및 경고 로그 기록
        app.mode = GameMode.STORAGE
        monkeypatch.setattr(
            sim,
            "deposit_all_to_chest",
            lambda _cid: ActionResult(False, r"RAW_INTERNAL_REASON_C:\secret"),
        )
        with caplog.at_level(logging.WARNING, logger="voxel_frontier"):
            app.deposit_all()
        assert rec["sfx"][-1][0] == "error"
        assert rec["toasts"][-1] == app_mod._STORAGE_FALLBACK_TOAST
        assert r"RAW_INTERNAL_REASON_C:\secret" not in rec["toasts"][-1]
        assert r"RAW_INTERNAL_REASON_C:\secret" in caplog.text

        # STORAGE active_chest_id 누락 시 비어 있지 않은 슬롯은 out_of_range 안내
        rec["sfx"].clear()
        rec["toasts"].clear()
        sim.active_chest_id = None
        sim.inventory.backpack[0] = ItemStack("dirt", 2)
        app.handle_inv_click("backpack", 0)
        assert rec["sfx"][-1][0] == "error"
        assert rec["toasts"][-1] == tr("toast.out_of_range")

        # 빈 슬롯 클릭은 무반응
        rec["sfx"].clear()
        rec["toasts"].clear()
        sim.inventory.backpack[1] = None
        app.handle_inv_click("backpack", 1)
        assert rec["sfx"] == [] and rec["toasts"] == []


def test_station_f_movement_race_uses_post_step_event_tab(monkeypatch: pytest.MonkeyPatch) -> None:
    """실제 SimulationEngine에서 F 입력과 이동이 동시 발생할 때 실제 상호작용한 시설 탭을 연다."""
    # 사례 A: 이동 전 용광로 근접 -> 이동 후 작업대 상호작용
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        sy = int(sim.world.get_surface_y(0, 0))
        sim.structures[(-4, sy, 0)] = StructureInstance("fn_race", "furnace", -4, sy, 0)
        sim.structures[(4, sy, 0)] = StructureInstance("wb_race", "workbench", 4, sy, 0)
        sim.player.pos = Vec3(0.29, float(sy), 0.5)
        sim.player.buff_speed_timer = 5.0
        sim.player.buff_speed_mult = 5.0
        app, rec = _make_recorder_app(app_mod, sim)
        app.cam_yaw = 0.0
        app.cam_yaw_target = 0.0
        monkeypatch.setitem(app_mod.held_keys, "d", 1)
        monkeypatch.setattr(app_mod.utime, "dt", 0.016, raising=False)
        monkeypatch.setattr(app, "_compute_mouse_aim_and_target", lambda: (1.0, 0.0, None, None))
        monkeypatch.setattr(app, "_update_camera", lambda _dt, snap=False: None)

        pre_prompt = sim.nearest_interactable()
        assert pre_prompt is not None and pre_prompt.station_tab == "smelt"
        app._on_input("f")
        app._update()

        assert app.mode == GameMode.INVENTORY
        assert ("open_inventory", "gear", sim) in rec["hud"]
        assert tr("toast.station_ready", name=tr("struct.workbench")) in rec["toasts"]

    # 사례 B: 이동 전 범위 밖(None) -> 이동 후 작업대 상호작용
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        sy = int(sim.world.get_surface_y(0, 0))
        sim.structures[(4, sy, 0)] = StructureInstance("wb_only", "workbench", 4, sy, 0)
        sim.player.pos = Vec3(0.50, float(sy), 0.5)
        sim.player.buff_speed_timer = 5.0
        sim.player.buff_speed_mult = 5.0
        app, rec = _make_recorder_app(app_mod, sim)
        app.cam_yaw = 0.0
        app.cam_yaw_target = 0.0
        monkeypatch.setitem(app_mod.held_keys, "d", 1)
        monkeypatch.setattr(app_mod.utime, "dt", 0.016, raising=False)
        monkeypatch.setattr(app, "_compute_mouse_aim_and_target", lambda: (1.0, 0.0, None, None))
        monkeypatch.setattr(app, "_update_camera", lambda _dt, snap=False: None)

        assert sim.nearest_interactable() is None
        app._on_input("f")
        app._update()

        assert app.mode == GameMode.INVENTORY
        assert ("open_inventory", "gear", sim) in rec["hud"]


def test_save_exceptions_contained_and_cleanup_completes(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """manual_save/return_to_title가 저장·스냅샷 예외를 안전 포착하고 타이틀 복귀 정리를 끝낸다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)

        def _boom_save(_m, _s):
            raise OSError(r"C:\secret\disk_full")

        app.save_store = types.SimpleNamespace(save_world=_boom_save)
        with caplog.at_level(logging.ERROR, logger="voxel_frontier"):
            app.manual_save()
        assert rec["sfx"][-1][0] == "error"
        assert rec["toasts"][-1] == app_mod._SAVE_FAILURE_TOAST
        assert r"C:\secret\disk_full" not in rec["toasts"][-1]

        # return_to_title: save_world 예외 시에도 정리 완료
        rec["hud"].clear()
        rec["sfx"].clear()
        rec["toasts"].clear()
        app._edges["space"] = True
        app._victory_shown = True
        app.return_to_title()
        assert rec["stop_ambient"] == [True]
        assert app._edges == {} and app._victory_shown is False
        assert app.sim is None and app.mode == GameMode.TITLE
        clear_idx = next(i for i, e in enumerate(rec["hud"]) if e[0] == "clear_transient_state")
        title_idx = next(i for i, e in enumerate(rec["hud"]) if e[0] == "show_title")
        toast_idx = next(i for i, e in enumerate(rec["hud"]) if e[0] == "toast")
        assert clear_idx < title_idx < toast_idx
        assert rec["toasts"][-1] == app_mod._SAVE_FAILURE_TOAST

        # return_to_title: export_snapshot 예외 시에도 정리 완료
        sim2 = _make_sim()
        app2, rec2 = _make_recorder_app(app_mod, sim2)
        monkeypatch.setattr(sim2, "export_snapshot", lambda: (_ for _ in ()).throw(RuntimeError("snapshot boom")))
        app2.save_store = types.SimpleNamespace(save_world=lambda _m, _s: ActionResult(True))
        app2.return_to_title()
        assert rec2["stop_ambient"] == [True]
        assert app2.sim is None and app2.mode == GameMode.TITLE
        assert rec2["toasts"][-1] == app_mod._SAVE_FAILURE_TOAST


def test_invalid_and_bool_pos_attenuated_and_no_shake() -> None:
    """비유한·변환 불가·bool 좌표는 무음(0.0) 및 진동/히트스톱 억제, 좌표 생략 시 레거시 폴백을 유지한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)

        for bad_pos in (
            (float("nan"), 0.0, 0.0),
            (float("inf"), 0.0, 0.0),
            (10**400, 0.0, 0.0),
            ("bad", 1.0, 2.0),
            (True, False, True),
        ):
            rec["sfx"].clear()
            app._shake_timer = 0.0
            app._hit_stop = 0.0
            app._dispatch_events([make_event(EventKind.HIT, pos=bad_pos, hit_stop=0.05)])
            assert rec["sfx"][-1] == ("hit", pytest.approx(0.0))
            assert app._shake_timer == 0.0 and app._hit_stop == 0.0

            rec["sfx"].clear()
            app._shake_timer = 0.0
            app._dispatch_events([make_event(EventKind.BOSS_AOE, pos=bad_pos, radius=4.0)])
            assert rec["sfx"][-1] == ("raid_horn", pytest.approx(0.0))
            assert app._shake_timer == 0.0

        for bad_coord in ("bad", float("nan"), True):
            rec["sfx"].clear()
            app._dispatch_events([make_event(EventKind.BLOCK_BROKEN, x=bad_coord)])
            assert rec["sfx"][-1] == ("mine", pytest.approx(0.0))
            rec["sfx"].clear()
            app._dispatch_events([make_event(EventKind.TRAP_TRIGGER, x=bad_coord)])
            assert rec["sfx"][-1] == ("hit", pytest.approx(0.0))

        # pos 완전히 생략(None)된 레거시 이벤트는 근접 기본값 유지
        rec["sfx"].clear()
        app._shake_timer = 0.0
        app._hit_stop = 0.0
        app._dispatch_events([make_event(EventKind.HIT, damage=5, hit_stop=0.03)])
        assert rec["sfx"][-1] == ("hit", pytest.approx(1.0))
        assert app._shake_timer > 0.0 and app._hit_stop > 0.0


def test_create_world_validation_and_smoke_no_save_defaults(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """월드 이름/시드 검증, SaveStore 생성 예외 방어, 스모크 no_save 기본값 및 음수 클램프를 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, env):
        app_mod = mods["voxel_frontier.app"]
        app, rec = _make_recorder_app(app_mod, None)
        app.no_save = True

        # no_save: None 이름·시드 기본값 처리
        app.create_and_start_world(None, None)
        assert app.sim is not None
        assert app.sim.meta.world_name == tr("world.default_name")
        assert app.sim.meta.seed == 4242

        # no_save: 잘못된 시드 거부
        for bad_seed in ("abc", float("nan"), float("inf"), True, "42.5"):
            app.sim = None
            rec["sfx"].clear()
            rec["toasts"].clear()
            app.create_and_start_world("BadSeed", bad_seed)
            assert app.sim is None
            assert [n for n, _ in rec["sfx"]] == ["error"]
            assert rec["toasts"][-1] == app_mod._INVALID_SEED_TOAST

        # 실제 SaveStore 경로: None 이름 정상화 및 잘못된 시드 거부
        store_dir = tmp_path / "real_saves"
        app.no_save = False
        app.save_store = SaveStore(store_dir)
        app.sim = None
        app.create_and_start_world(None, None)
        assert app.sim is not None
        assert app.sim.meta.world_name == tr("world.default_name")

        app.sim = None
        rec["toasts"].clear()
        app.create_and_start_world("Bad", "abc")
        assert app.sim is None
        assert rec["toasts"][-1] == app_mod._INVALID_SEED_TOAST

        # SaveStore.create_world 예외 포착
        def _boom_create(_name, seed=None):
            raise OSError("disk read only")

        monkeypatch.setattr(app.save_store, "create_world", _boom_create)
        rec["toasts"].clear()
        app.create_and_start_world("Ok", 123)
        assert app.sim is None
        assert rec["toasts"][-1] == app_mod._SAVE_FAILURE_TOAST

        # VoxelFrontierApp 직접 호출 시 smoke_frames+auto_start 기본 no_save=True 및 음수 클램프
        class _DummyUrsina:
            def __init__(self, **_kwargs):
                self.loader = env.fake_loader
                self.win = types.SimpleNamespace(saveScreenshot=lambda _fn: True)

            def run(self) -> None:
                pass

        monkeypatch.setattr(app_mod, "Ursina", _DummyUrsina)
        monkeypatch.setattr(app_mod, "ensure_voxel_atlas", lambda p: p)
        monkeypatch.setattr(app_mod, "ensure_audio_assets", lambda _p: {})
        monkeypatch.setattr(app_mod, "install_korean_font", lambda: None)
        monkeypatch.setattr(app_mod, "VoxelWorldRenderer", lambda _p: types.SimpleNamespace(clear=lambda: None, sync=lambda *_a, **_kw: None))
        monkeypatch.setattr(app_mod, "EntityRenderer", lambda: types.SimpleNamespace(clear=lambda: None, handle_events=lambda _e: None, sync=lambda *_a, **_kw: None))
        monkeypatch.setattr(app_mod, "AudioPlayer", lambda *_a, **_kw: types.SimpleNamespace(play=lambda *_x, **_k: None, set_ambient=lambda _t: None, stop_ambient=lambda: None, set_sfx_volume=lambda _v: None, set_bgm_volume=lambda _v: None, toggle_mute=lambda: True))

        auto_root = tmp_path / "auto_smoke"
        direct_app = app_mod.VoxelFrontierApp(auto_root, smoke_frames=2, auto_start=True)
        assert direct_app.no_save is True
        assert not (auto_root / "saves").exists()

        neg_app = app_mod.VoxelFrontierApp(tmp_path / "neg_smoke", smoke_frames=-3, no_save=True)
        assert neg_app.smoke_frames == 0

        # main() 플래그 기본값/음수 클램프 검증
        init_calls: list[dict[str, object]] = []

        class _CaptureApp:
            def __init__(self, **kwargs):
                init_calls.append(kwargs)
                self._smoke_failed = False

            def run(self) -> None:
                pass

        monkeypatch.setattr(app_mod, "resolve_runtime_root", lambda: tmp_path / "cli_root")
        monkeypatch.setattr(app_mod, "_configure_logging", lambda _root, enable_stream=None: None)
        monkeypatch.setattr(app_mod, "VoxelFrontierApp", _CaptureApp)
        assert app_mod.main(["--smoke-frames", "2"]) == 0
        assert init_calls[-1]["smoke_frames"] == 2
        assert init_calls[-1]["no_save"] is True
        assert app_mod.main(["--smoke-frames", "-1", "--auto-start"]) == 0
        assert init_calls[-1]["smoke_frames"] == 0
        assert init_calls[-1]["no_save"] is False


def test_modal_hotkey_blocking_respawn_reset_and_reason_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    """모달 오버레이 뒤 단축키 차단, 부활 시 진동/히트스톱 초기화, craft/upgrade reason 안전 폴백을 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        app, rec = _make_recorder_app(app_mod, sim)
        monkeypatch.setattr(app, "_update_camera", lambda _dt, snap=False: None)

        blocked_keys = (
            "tab",
            "b",
            "m",
            "i",
            "r",
            "v",
            "c",
            "space",
            "left mouse down",
            "right mouse down",
            "1",
            "f",
            "q",
            "e",
            "t",
            "f5",
            "shift",
        )
        # 마일스톤 오버레이 활성 시 차단 + J 토글 허용
        app.mode = GameMode.PLAYING
        app.hud._milestones_open = True
        for k in blocked_keys:
            app._on_input(k)
        assert app.mode == GameMode.PLAYING
        assert app._edges == {}
        assert app.cam_yaw_target == 45.0
        assert rec["hud"] == []
        app._on_input("j")
        assert ("toggle_milestones", sim) in rec["hud"]

        # 승리 오버레이 활성 시 차단 + Esc 복귀 허용
        rec["hud"].clear()
        app.hud._milestones_open = False
        app.hud._victory_open = True
        for k in (*blocked_keys, "j"):
            app._on_input(k)
        assert app.mode == GameMode.PLAYING
        assert app._edges == {}
        assert rec["hud"] == []
        app._on_input("escape")
        assert ("show_playing",) in rec["hud"]

        # respawn_player: 사망 시 잔류 흔들림/히트스톱 초기화
        app._hit_stop = 0.05
        app._shake_timer = 0.25
        app._shake_amp = 0.30
        app.mode = GameMode.DEAD
        sim.mode = GameMode.DEAD
        app.respawn_player()
        assert app._hit_stop == 0.0 and app._shake_timer == 0.0 and app._shake_amp == 0.0

        # craft_recipe / upgrade_gear: reason=None 또는 비-toast 문자열 시 안전 폴백
        app.mode = GameMode.INVENTORY
        for bad_reason in (None, "RAW_SECRET_INTERNAL"):
            monkeypatch.setattr(sim, "craft_item", lambda _rid, _r=bad_reason: ActionResult(False, _r))
            monkeypatch.setattr(sim, "upgrade_gear", lambda _sk, _r=bad_reason: ActionResult(False, _r))
            rec["toasts"].clear()
            app.craft_recipe("craft_planks")
            app.upgrade_gear("weapon")
            assert rec["toasts"] == [app_mod._ACTION_FALLBACK_TOAST, app_mod._ACTION_FALLBACK_TOAST]

