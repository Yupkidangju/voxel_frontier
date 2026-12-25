"""Turn 4 독립 감사(docs/audit/audit_report_4.md) 회귀 테스트.

대상: IMP-F011/XPF-F004, DBG-F011, DBG-F012, DBG-F013, DBG-F014, SEC-F006, IMP-F013.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import logging
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
    try:
        from tests.e2e._render_fakes import load_with_render_stubs
    finally:
        sys.path.remove(_REPO_ROOT)
else:
    from tests.e2e._render_fakes import load_with_render_stubs
from voxel_frontier.audio.synth import ensure_audio_assets
from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import (
    CURRENT_SCHEMA_VERSION,
    GameMode,
    InputState,
    ItemStack,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import ITEMS, tr
from voxel_frontier.game import lifestyle
from voxel_frontier.game.entities import CropState, ProjectileEntity, VehicleEntity
from voxel_frontier.game.save_store import SaveStore
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render.atlas import ensure_voxel_atlas


REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_sim(seed: int = 4242) -> SimulationEngine:
    meta = WorldMeta(
        CURRENT_SCHEMA_VERSION,
        "t4_audit",
        "Turn4Audit",
        seed,
        "2026-12-25T00:00:00+00:00",
        "2026-12-25T00:00:00+00:00",
    )
    return SimulationEngine(meta)


def test_imp_f011_xpf_f004_vehicle_reclaim_via_live_x_input_and_hud_prompt() -> None:
    """X 키 입력(_on_input)으로 배치/탑승 탈것을 회수하고, 모달 중 차단 및 HUD [X] 힌트를 검증한다."""
    with load_with_render_stubs(["voxel_frontier.app", "voxel_frontier.render.hud"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        sim = _make_sim()
        sim.vehicles.clear()
        p = sim.player
        sy = sim.world.get_surface_y(int(p.pos.x), int(p.pos.z))
        p.pos = Vec3(0.5, float(sy) + 0.05, 0.5)
        sim.inventory.hotbar = [None] * len(sim.inventory.hotbar)
        sim.inventory.backpack = [None] * len(sim.inventory.backpack)

        toasts: list[str] = []
        sfx: list[str] = []
        handled_events: list = []
        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim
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
        app.entity_renderer = SimpleNamespace(handle_events=handled_events.extend)

        # 1) 근처 탈것 없음 -> X 입력 시 오류 SFX + 안내 토스트
        app._on_input("x")
        assert toasts[-1] == tr("toast.no_vehicle_nearby")
        assert sfx[-1] == "error"

        # 2) 근처 비탑승 광산 수레 -> X 입력으로 인벤토리 회수 + VEHICLE_RECLAIMED 이벤트
        sim.vehicles["mc_1"] = VehicleEntity("mc_1", "minecart", Vec3(2.0, float(sy) + 0.1, 0.5))
        app._on_input("x")
        assert "mc_1" not in sim.vehicles
        assert sim.inventory.count_item("minecart") == 1
        assert any(e.kind == EventKind.VEHICLE_RECLAIMED for e in handled_events)
        assert toasts[-1] == tr("toast.vehicle_reclaimed", name=tr(ITEMS["minecart"].name_key))

        # 3) 탑승 중인 나룻배 -> X 입력으로 하차 + 원자적 회수
        sim.vehicles["rb_1"] = VehicleEntity("rb_1", "rowboat", Vec3(0.5, float(sy) + 0.1, 0.5))
        p.riding_vehicle_id = "rb_1"
        app._on_input("x")
        assert "rb_1" not in sim.vehicles
        assert p.riding_vehicle_id is None
        assert sim.inventory.count_item("rowboat") == 1

        # 4) 모달 오픈 중에는 X 입력 차단
        sim.vehicles["mc_2"] = VehicleEntity("mc_2", "minecart", Vec3(1.5, float(sy) + 0.1, 0.5))
        app.hud._milestones_open = True
        app._on_input("x")
        assert "mc_2" in sim.vehicles

        # 5) HUD 프롬프트가 탈것 대상일 때 [X] 회수 힌트를 함께 표시
        hud_mod = mods["voxel_frontier.render.hud"]
        hud = hud_mod.HudController(
            on_start_menu=lambda: None,
            on_quit=lambda: None,
            on_create_world=lambda _n, _s: None,
            on_load_world=lambda _id: None,
            on_delete_world=lambda _id: None,
            on_resume=lambda: None,
            on_save_now=lambda: None,
            on_to_title=lambda: None,
            on_respawn=lambda: None,
            on_craft=lambda _r: None,
            on_select_hotbar=lambda _i: None,
            on_inv_click=lambda _c, _i: None,
            on_chest_click=lambda _i: None,
            on_waypoint_teleport=lambda _s: None,
            on_upgrade_gear=lambda _s: None,
        )
        hud.update_hud(sim, 0.016)
        assert "[X]" in hud._interact_txt.text
        assert tr("item.minecart") in hud._interact_txt.text
        assert "X" in tr("label.keybinds_body")


def test_dbg_f011_distant_crop_does_not_reload_unloaded_chunks() -> None:
    """원거리 작물 존재 시 sim.step(), is_crop_hydrated(), _sync_crops()가 언로드 청크를 재생성하지 않는다."""
    sim = _make_sim()
    sy = sim.world.get_surface_y(0, 0)
    sim.crops[(0, sy, 0)] = CropState("wheat", 0, sy, 0, growth=10.0, stage=0)

    # 원거리 이동으로 (0, 0) 청크 언로드
    far_y = float(sim.world.get_surface_y(200, 200)) + 0.05
    sim.player.pos = Vec3(200.5, far_y, 200.5)
    sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
    assert (0, 0) not in sim.world.chunks

    # sim.step() + 직접 is_crop_hydrated() + find_nearby_water() 모두 (0, 0) 미재생성
    sim.step(0.05, InputState())
    assert (0, 0) not in sim.world.chunks
    assert lifestyle.is_crop_hydrated(sim, 0, sy, 0) is False
    assert (0, 0) not in sim.world.chunks
    lifestyle.find_nearby_water(sim, 6.5)
    assert (0, 0) not in sim.world.chunks

    # world_renderer._sync_crops()도 언로드된 원거리 작물 청크를 재생성하지 않음
    with load_with_render_stubs(["voxel_frontier.render.world_renderer"]) as (mods, _env):
        wr_mod = mods["voxel_frontier.render.world_renderer"]
        wr = object.__new__(wr_mod.VoxelWorldRenderer)
        wr.root = MagicMock()
        wr.crop_nodes = {}
        wr._crop_stalks = {}
        wr._sync_crops(sim.crops, sim=sim)
        assert (0, 0) not in sim.world.chunks


def test_dbg_f012_same_tick_interact_and_lethal_damage_cannot_bypass_death() -> None:
    """같은 틱 모달 전환(interact_pressed)과 치명 피해 조합으로 사망 우회/0 HP 부활이 불가능하다."""
    sim = _make_sim()
    p = sim.player
    sy = sim.world.get_surface_y(0, 0)
    p.pos = Vec3(0.5, float(sy) + 0.05, 0.5)
    p.hp = 1.0
    p.hit_inv_timer = 0.0
    p.hunger = 90.0
    p.out_of_combat_timer = 10.0
    sim.structures.clear()
    sim.structures[(1, sy, 0)] = StructureInstance("wb_1", "workbench", 1, sy, 0)
    sim.structures[(0, sy, 1)] = StructureInstance("cf_1", "campfire", 0, sy, 1, activated=True)
    sim.projectiles.append(
        ProjectileEntity(
            proj_id="lethal_1",
            owner="enemy",
            pos=Vec3(0.5, float(sy) + 0.9, 0.5),
            vel=Vec3(0.0, 0.0, 0.0),
            damage=50.0,
            ttl=1.0,
            color_hex="#F43F5E",
        )
    )

    evs1 = sim.step(0.05, InputState(interact_pressed=True))
    # 모달 진입 시 같은 틱 전투가 중단되므로 0 HP 좀비 상태가 될 수 없음
    assert not (sim.mode != GameMode.DEAD and p.hp <= 0.0)
    if sim.mode == GameMode.INVENTORY:
        assert p.hp > 0.0
        # 모달을 닫고 복귀하면 다음 틱에서 정상 피격/사망 처리됨
        sim.mode = GameMode.PLAYING
        evs2 = sim.step(0.05, InputState())
        assert sim.mode == GameMode.DEAD
        assert p.hp == 0.0
        assert any(e.kind == EventKind.PLAYER_DEAD for e in evs2)
    else:
        assert sim.mode == GameMode.DEAD
        assert any(e.kind == EventKind.PLAYER_DEAD for e in evs1)

    # 방어 불변식: 0 HP 상태에서는 모닥불/포만감이 있어도 update_survival이 회복시키지 않음
    p.hp = 0.0
    lifestyle.update_survival(sim, 0.05, [])
    assert p.hp == 0.0


def test_dbg_f013_respawn_player_preloads_anchor_chunks() -> None:
    """원거리 사망 후 respawn_player()가 즉시 respawn_anchor 주변 청크를 선로드한다."""
    sim = _make_sim()
    anchor_y = float(sim.world.get_surface_y(0, 0)) + 0.1
    sim.player.respawn_anchor = Vec3(0.5, anchor_y, 0.5)

    far_y = float(sim.world.get_surface_y(200, 200)) + 0.1
    sim.player.pos = Vec3(200.5, far_y, 200.5)
    sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
    assert (0, 0) not in sim.world.chunks

    sim.player.hp = 0.0
    sim.mode = GameMode.DEAD
    res = sim.respawn_player()
    assert res.ok is True
    assert (0, 0) in sim.world.chunks
    assert sim.mode == GameMode.PLAYING


def test_dbg_f014_self_check_existing_saves_devnull_and_gitlab_parity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """기존 saves/ 존재 시 --self-check 통과, devnull 스트림 핸들러 미부착, --smoke-frames=N, GitLab 패리티 검증."""
    (tmp_path / "saves").mkdir()
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(tmp_path))
    monkeypatch.setitem(sys.modules, "pyperclip", MagicMock())
    monkeypatch.setitem(sys.modules, "screeninfo", MagicMock())
    monkeypatch.setitem(sys.modules, "PIL", MagicMock())

    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]

        def _fake_atlas(path: Path) -> Path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"PNGDATA")
            return path

        def _fake_audio(out_dir: Path) -> dict[str, Path]:
            out_dir.mkdir(parents=True, exist_ok=True)
            wav = out_dir / "swing.wav"
            wav.write_bytes(b"RIFFWAVE")
            return {"swing": wav}

        monkeypatch.setattr(app_mod, "ensure_voxel_atlas", _fake_atlas)
        monkeypatch.setattr(app_mod, "ensure_audio_assets", _fake_audio)

        root_logger = logging.getLogger()
        old_handlers = list(root_logger.handlers)
        devnull_fp = open(os.devnull, "w", encoding="utf-8")
        try:
            with monkeypatch.context() as mp:
                mp.setattr(sys, "stderr", devnull_fp)
                assert app_mod.main(["--self-check"]) == 0
                # stderr가 os.devnull이면 일반 StreamHandler(FileHandler 제외)를 부착하지 않아야 함
                plain_stream = [
                    h for h in root_logger.handlers
                    if type(h) is logging.StreamHandler
                ]
                assert plain_stream == []
        finally:
            for h in list(root_logger.handlers):
                if h not in old_handlers:
                    h.close()
            root_logger.handlers = old_handlers
            devnull_fp.close()

    # pyinstaller_entry.py: --smoke-frames=12(= 구문) 시 Win32 대화상자 미호출
    entry_path = REPO_ROOT / "packaging" / "pyinstaller_entry.py"
    spec = importlib.util.spec_from_file_location("vf_entry_dbg14", entry_path)
    assert spec is not None and spec.loader is not None
    entry_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry_mod)

    dialog_called: list[bool] = []
    monkeypatch.setattr(entry_mod, "_show_bootstrap_error_dialog", lambda _e, _l: dialog_called.append(True))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "voxel_frontier.app", None)  # type: ignore[arg-type]
    root_logger = logging.getLogger()
    old_handlers = list(root_logger.handlers)
    try:
        assert entry_mod.run_entry(["--smoke-frames=12"]) == 1
        assert dialog_called == []
    finally:
        for h in list(root_logger.handlers):
            if h not in old_handlers:
                h.close()
        root_logger.handlers = old_handlers

    # .gitlab-ci.yml 패리티 확인
    gl = (REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8")
    assert "python -m compileall -q src tests packaging" in gl
    assert "pyproject.toml" in gl


def test_sec_f006_atlas_synth_and_save_store_reject_symlinks(tmp_path: Path) -> None:
    """atlas.py, synth.py, SaveStore.__init__ 모두 디렉터리/파일 심볼릭 링크를 거부한다."""
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_file = outside / "target.bin"
    outside_file.write_bytes(b"original")

    # 1) SaveStore.__init__ 심볼릭 링크 루트 거부
    saves_link = tmp_path / "saves_link"
    saves_link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        SaveStore(saves_link)

    # 2) atlas.py 심볼릭 링크 디렉터리/파일 거부
    atlas_dir_link = tmp_path / "atlas_dir_link"
    atlas_dir_link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        ensure_voxel_atlas(atlas_dir_link / "voxel_atlas.png")

    atlas_dir = tmp_path / "atlas_real"
    atlas_dir.mkdir()
    (atlas_dir / "voxel_atlas.png").symlink_to(outside_file)
    with pytest.raises(ValueError):
        ensure_voxel_atlas(atlas_dir / "voxel_atlas.png")

    # 3) synth.py 심볼릭 링크 디렉터리/상위 디렉터리/파일 거부
    audio_dir_link = tmp_path / "audio_dir_link"
    audio_dir_link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        ensure_audio_assets(audio_dir_link)

    audio_parent_link = tmp_path / "cache_link"
    audio_parent_link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        ensure_audio_assets(audio_parent_link / "audio")

    audio_real = tmp_path / "audio_real"
    audio_real.mkdir()
    (audio_real / "swing.wav").symlink_to(outside_file)
    with pytest.raises(ValueError):
        ensure_audio_assets(audio_real)
    assert outside_file.read_bytes() == b"original"


def test_imp_f013_no_residual_hardcoded_korean_ui_strings() -> None:
    """Win32 치명 오류 폴백을 제외한 src/ 전체에서 일반 UI 한국어 리터럴 잔존 0건을 검증한다."""
    kr = re.compile(r"[가-힣]")
    allowed_funcs = {"_show_fatal_error_dialog"}
    findings: list[str] = []

    for py in sorted((REPO_ROOT / "src" / "voxel_frontier").rglob("*.py")):
        if py.name == "shaders.py":
            continue
        src = py.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(py))
        ignore_ids: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if (
                    node.body
                    and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)
                ):
                    ignore_ids.add(id(node.body[0].value))
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in allowed_funcs:
                    for sub in ast.walk(node):
                        ignore_ids.add(id(sub))
            if isinstance(node, ast.Call):
                fn = node.func
                name = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
                if name in (
                    "debug",
                    "info",
                    "warning",
                    "error",
                    "exception",
                    "critical",
                    "add_argument",
                    "ValueError",
                    "RuntimeError",
                    "TypeError",
                ):
                    for sub in ast.walk(node):
                        ignore_ids.add(id(sub))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in ignore_ids
                and kr.search(node.value)
            ):
                findings.append(f"{py.relative_to(REPO_ROOT)}:{node.lineno}: {node.value!r}")

    assert findings == [], f"잔여 하드코딩 한국어 UI 문자열 발견: {findings}"
