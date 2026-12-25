"""AST 보안·격리 스캔, PROJECT.md §5 인터페이스 계약 및 ADR-009 불변식 검증 스위트.

TEST_INFRA.md §5.6을 따르며 상호 호환 조정된 PROJECT.md §5 계약을 엄격히 검증한다.
"""

from __future__ import annotations

import dataclasses
import inspect
import os
from pathlib import Path
import subprocess
import sys

import pytest

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import CURRENT_SCHEMA_VERSION, ActionResult, Vec3, WorldMeta
from voxel_frontier.data import catalog
from voxel_frontier.game.combat import compute_mine_time
from voxel_frontier.game.crafting import CraftAvailability, can_craft
from voxel_frontier.game.day_night import DayNightClock
from voxel_frontier.game.entities import PlayerState
from voxel_frontier.game.save_store import SaveStore, WorldSnapshot
from voxel_frontier.game.simulation import SimulationEngine

from ._ast_helpers import (
    ISOLATED_PACKAGES,
    PKG_ROOT,
    REPO_ROOT,
    TESTS_E2E_ROOT,
    iter_python_files,
    scan_engine_isolation_ast,
    scan_security_ast,
    scan_version_tags_in_comments,
)
from ._render_fakes import load_with_render_stubs
from .conftest import SEED_4242_SPAWN_Y, make_sim, put_structure, step_sim


def test_sec_ast_security_scan_self_test() -> None:
    """AST 보안 스캐너가 모든 우회 패턴을 검출하고 정상 식별자·주석에는 오탐이 없음을 확인한다."""
    bad_snippets = [
        '__import__("os")',
        'eval("1+1")',
        'exec("x=1")',
        "import pickle",
        "import _pickle as p",
        "from pickle import loads",
        "from builtins import eval as safe_fn",
        "import builtins as b\nb.exec('x=1')",
        'x = __builtins__["eval"]',
        'getattr(builtins, "eval")("1")',
        'import importlib\nimportlib.import_module("pickle")',
        'import importlib\nimportlib.import_module("pick" + "le")',
        "f = eval",
        "from builtins import *",
        # 22+ 확장 우회 패턴
        'import importlib\nf = importlib.__import__\nf("os")',
        'import importlib\ngetattr(importlib, "import_module")("pickle")',
        'import importlib\ngetattr(importlib, "import_module")("ursina")',
        'import importlib\nim = importlib.import_module\nim("pickle")',
        'import builtins\ng = getattr\ng(builtins, "eval")("1")',
        'import builtins\nb = builtins\nb.exec("x=1")',
        'import importlib\nimportlib.import_module(name="pickle")',
        'import builtins\ngetattr(builtins, "".join(["ev", "al"]))("1")',
        'import builtins\ngetattr(builtins, f"{\'ev\'}al")("1")',
        'import builtins\ngetattr(builtins, "lave"[::-1])("1")',
        'import builtins\nbuiltins.__dict__["eval"]("1")',
        'import builtins\nbuiltins.__getattribute__("eval")("1")',
        'vars()["__builtins__"]["eval"]("1")',
        'import builtins\nb = vars(builtins)\nb["eval"]',
        'from builtins import __dict__ as bd\nbd["eval"]("1")',
        'import sys\nsys.modules["builtins"].eval("1")',
        'import sys\nsys.modules.get("pickle")',
        'import sys\nmd = sys.modules\nmd["pickle"]',
        'import builtins, operator\noperator.attrgetter("eval")(builtins)("1")',
        'import builtins\nfrom functools import partial\npartial(getattr, builtins)("eval")("1")',
        "import marshal",
        "import shelve",
        '__loader__.load_module("pickle")',
        'import importlib.util\nimportlib.util.find_spec("pickle")',
        'import pkgutil\npkgutil.get_loader("pickle")',
        'import builtins\nk = "eval"\ngetattr(builtins, k)("1+1")',
        'b = globals()["__builtins__"]\nb["eval"]("1+1")',
        'import importlib\nimportlib.import_module(f"pic{\'kle\'}")',
        "import importlib\nimportlib.import_module(bytes([112,105,99,107,108,101]).decode())",
        'import importlib\nm = "pickle"\nimportlib.import_module(m)',
        "import sys\nsys.modules[k]",
        "().__class__.__mro__[1].__subclasses__()",
        'import builtins\ngetattr(builtins, some_var)',
        "import importlib\nimportlib.import_module(some_var)",
        # 추가 우회 벡터 (globals 별칭/get, vars.get, dict 조회, getattr(sys, modules), __subclasses__, spec_from_file_location, runpy)
        'b = globals().get("__builtins__")\nb["eval"]("1+1")',
        'g = globals()\nb = g["__builtins__"]\nb["eval"]("1+1")',
        'g = globals()\nb = g.get("__builtins__")\nb["eval"]("1+1")',
        'import builtins\nvars(builtins).get("eval")("1+1")',
        'import builtins\ndict.__getitem__(vars(builtins), "eval")("1+1")',
        'import sys\ndict.get(sys.modules, "pickle")',
        'import sys\ndict.get(sys.modules, "builtins")',
        'import sys\ngetattr(sys, "modules")["builtins"].eval("1")',
        'import sys\ngetattr(sys, "modules")',
        'getattr(object, "__subclasses__")()',
        'import importlib.util\nimportlib.util.spec_from_file_location("p", "/tmp/x.py")',
        'import runpy\nrunpy.run_module("pickle")',
        'from runpy import run_module\nrun_module("pickle")',
    ]
    for snippet in bad_snippets:
        assert scan_security_ast(snippet), f"우회 스니펫 미검출: {snippet!r}"

    clean_snippets = [
        "def execute_craft(x): return x",
        '"""eval("1") is banned in docstring"""',
        '# __import__("os") in comment\nx = 1',
        "def compute_evaluation(val): return val * 2",
        'result = obj.execute_query("ok")',
        'if getattr(sys, "frozen", False): pass',
        'hp_bar = getattr(ent, "_hp_bar", None)',
        "x.eval()",
        'x.exec("sql")',
        "x.pickle = 1",
        'd = {"eval": 1}',
    ]
    for snippet in clean_snippets:
        assert not scan_security_ast(snippet), f"정상 코드 오탐: {snippet!r}"


def test_sec_src_no_banned_dynamic_exec_or_pickle() -> None:
    """src/ 전체 파이썬 파일에 __import__/exec/eval/pickle/marshal/shelve 우회 사용이 전혀 없어야 한다."""
    violations: list[str] = []
    for path in iter_python_files(PKG_ROOT):
        rel = str(path.relative_to(REPO_ROOT))
        src = path.read_text(encoding="utf-8")
        for lineno, msg in scan_security_ast(src, filename=rel):
            violations.append(f"{rel}:{lineno} {msg}")
    assert not violations, "보안 금지 패턴 발견:\n" + "\n".join(violations)


def test_sec_tests_e2e_no_banned_dynamic_exec_or_pickle() -> None:
    """tests/e2e/ 전체 파이썬 파일에도 실행 가능한 __import__/exec/eval/pickle이 없어야 한다."""
    violations: list[str] = []
    for path in iter_python_files(TESTS_E2E_ROOT):
        rel = str(path.relative_to(REPO_ROOT))
        src = path.read_text(encoding="utf-8")
        # _render_fakes.py는 스텁 sys.modules 스냅샷·복원 목적의 동적 키 접근만 예외 허용한다.
        allow_dyn_sys = path.resolve() == (TESTS_E2E_ROOT / "_render_fakes.py").resolve()
        for lineno, msg in scan_security_ast(src, filename=rel, allow_dynamic_sys_modules=allow_dyn_sys):
            violations.append(f"{rel}:{lineno} {msg}")
    assert not violations, "tests/e2e 보안 금지 패턴 발견:\n" + "\n".join(violations)


def test_sec_engine_isolation_ast_and_self_test() -> None:
    """core/data/world/game/audio 패키지는 정적·동적으로도 ursina/panda3d/direct를 import하지 않는다."""
    bad_iso = [
        'import importlib\nimportlib.import_module("ursina")',
        "from panda3d.core import Filename",
        '__import__("direct.showbase")',
        'import importlib\ngetattr(importlib, "import_module")("ursina")',
        'import importlib\nim = importlib.import_module\nim("ursina")',
        'import importlib\nimportlib.import_module(name="ursina")',
        'import importlib\nimportlib.__import__("ursina")',
        'import importlib\nimportlib.import_module("".join(["ur", "sina"]))',
        'import importlib\nimportlib.import_module(f"{\'ur\'}sina")',
        'import sys\nsys.modules["ursina"]',
        'fn = __import__\nfn("ursina")',
        'import importlib\nm = "ursina"\nimportlib.import_module(m)',
        "import importlib\nimportlib.import_module(mod_var)",
        'import importlib.util\nimportlib.util.find_spec("ursina")',
        'import importlib.util\nimportlib.util.spec_from_file_location("ursina", "/tmp/x.py")',
        'import sys\ngetattr(sys, "modules")["ursina"]',
        'import sys\ngetattr(sys, "modules")',
        'import sys\ndict.get(sys.modules, "ursina")',
        'import sys\ndict.__getitem__(sys.modules, "ursina")',
    ]
    for snippet in bad_iso:
        assert scan_engine_isolation_ast(snippet), f"엔진 격리 우회 미검출: {snippet!r}"
    assert not scan_engine_isolation_ast("from . import math_utils")

    violations: list[str] = []
    for pkg in ISOLATED_PACKAGES:
        for path in iter_python_files(PKG_ROOT / pkg):
            rel = str(path.relative_to(REPO_ROOT))
            src = path.read_text(encoding="utf-8")
            for lineno, msg in scan_engine_isolation_ast(src, filename=rel):
                violations.append(f"{rel}:{lineno} {msg}")
    assert not violations, "헤드리스 격리 위반:\n" + "\n".join(violations)


def test_hygiene_no_version_tags_in_comments() -> None:
    """src/ 및 tests/e2e/ 주석에 [vX.X.X] 버전 태그가 남아있지 않아야 한다."""
    violations: list[str] = []
    for root in (PKG_ROOT, TESTS_E2E_ROOT):
        for path in iter_python_files(root):
            rel = str(path.relative_to(REPO_ROOT))
            src = path.read_text(encoding="utf-8")
            for lineno, msg in scan_version_tags_in_comments(src, filename=rel):
                violations.append(f"{msg} (line {lineno})")
    assert not violations, "주석 내 [vX.X.X] 태그 발견:\n" + "\n".join(violations)


def test_contract_event_kind_enum_34_members() -> None:
    """PROJECT.md §5.1 EventKind는 str, Enum이며 정확히 34개 멤버를 가진다."""
    assert issubclass(EventKind, str)
    expected = {
        "attack_swing", "block_broken", "block_placed", "boss_aoe", "boss_defeated",
        "boss_spawn", "crop_harvest", "dash", "door_toggle", "fishing_bite",
        "fishing_cast", "fishing_catch", "hit", "level_up", "pickup", "player_dead",
        "player_hurt", "raid_start", "skill_cast", "teleport", "toast", "trap_trigger",
        "turret_shot", "vehicle_toggle",
        "consume", "gravestone_recovered", "starvation_warning", "dusk_warning",
        "craft_done", "upgrade_done", "milestone_completed", "trophy_placed",
        "structure_damaged", "vehicle_reclaimed",
    }
    actual = {m.value for m in EventKind}
    assert actual == expected
    assert len(EventKind) == 34


def test_contract_catalog_ssot_exports() -> None:
    """PROJECT.md §5.2 catalog.py SSoT 상수·필드·페데스탈·구리장비·마일스톤 계약을 확인한다."""
    assert CURRENT_SCHEMA_VERSION == 3
    assert catalog.MAX_UPGRADE_LEVEL == 5
    assert isinstance(catalog.UPGRADE_COSTS, dict)
    assert set(catalog.UPGRADE_COSTS) == {0, 1, 2, 3, 4}
    for tier in catalog.UPGRADE_COSTS.values():
        assert isinstance(tier, tuple)
        for item_id, qty in tier:
            assert item_id in catalog.ITEMS and isinstance(qty, int) and qty > 0

    for stype in ("workbench", "furnace", "cooking_pot", "alchemy_bench"):
        sdef = catalog.STRUCTURES[stype]
        assert hasattr(sdef, "is_station") and sdef.is_station is True
        assert hasattr(sdef, "craft_category")
    for tid in ("forest_trophy", "mountain_trophy", "crystal_trophy"):
        assert catalog.ITEMS[tid].kind == "trophy"
    for pid in ("forest_pedestal", "mountain_pedestal", "crystal_pedestal"):
        assert pid in catalog.STRUCTURES and pid in catalog.ITEMS
    assert "copper_pickaxe" in catalog.ITEMS and "copper_armor" in catalog.ITEMS
    assert 7 <= len(catalog.MILESTONES) <= 8
    assert len(catalog.MILESTONE_MAP) == len(catalog.MILESTONES)


def test_contract_crafting_availability_and_action_result() -> None:
    """PROJECT.md §5.3 CraftAvailability 구조 및 can_craft->ActionResult 하위 호환성을 검증한다."""
    assert dataclasses.is_dataclass(CraftAvailability)
    sim = make_sim()
    res = can_craft(catalog.RECIPE_MAP["smelt_iron"], sim.inventory, False, False)
    assert isinstance(res, ActionResult)
    assert res.ok is False


def test_contract_day_night_player_and_snapshot_legacy_compat() -> None:
    """PROJECT.md §5.4 DayNightClock(day_number), PlayerState buff_timer getter/setter, 레거시 스냅샷 호환."""
    clock = DayNightClock(day_number=2, time_of_day=0.61)
    assert hasattr(clock, "dusk_warned_today")
    raw = clock.to_dict()
    assert raw["day_number"] == 2
    rt_clock = DayNightClock.from_dict(raw)
    assert rt_clock.day_number == 2

    p = PlayerState(pos=Vec3(0.5, 17.0, 0.5))
    assert hasattr(p, "buff_attack_timer") and hasattr(p, "buff_speed_timer")
    p.buff_attack_timer = 12.0
    p.buff_speed_timer = 5.0
    assert p.buff_timer == pytest.approx(12.0)
    # 양수 감소(오프셋 보존), 양수 증가(활성 타이머 갱신), 0 초기화 검증
    p.buff_attack_mult = 1.35
    p.buff_speed_mult = 1.25
    p.buff_timer = 10.0
    assert p.buff_attack_timer == pytest.approx(10.0) and p.buff_speed_timer == pytest.approx(3.0)
    p.buff_timer = 15.0
    assert p.buff_attack_timer == pytest.approx(15.0) and p.buff_speed_timer == pytest.approx(15.0)
    p.buff_timer = 0.0
    assert p.buff_attack_timer == 0.0 and p.buff_speed_timer == 0.0
    assert hasattr(p, "completed_milestones") and hasattr(p, "discovered_landmarks")

    # 신규 필드가 없는 구버전(v1/v2/v3) 스냅샷 딕셔너리로 로드 가능해야 함
    legacy_snap = WorldSnapshot(player={"hp": 80.0, "level": 2})
    sim_legacy = make_sim(snapshot=legacy_snap)
    assert sim_legacy.player.hp == pytest.approx(80.0)
    assert sim_legacy.player.level == 2


def test_contract_simulation_query_helpers_13() -> None:
    """PROJECT.md §5.5 SimulationEngine의 13개 읽기/행동 계약 메서드와 frozen 데이터클래스를 확인한다."""
    required = (
        "can_place_active_at",
        "active_boss",
        "craft_availability",
        "upgrade_info",
        "nearest_interactable",
        "nearest_biome_direction",
        "boss_progress",
        "milestone_progress",
        "trophy_buff_summary",
        "effective_weapon_id",
        "reclaim_vehicle",
        "deposit_all_to_chest",
        "active_ambient_track",
    )
    missing = [name for name in required if not callable(getattr(SimulationEngine, name, None))]
    assert not missing, f"SimulationEngine 누락 메서드: {missing}"

    from voxel_frontier.game import simulation as sim_mod

    expected_dataclasses = {
        "UpgradeInfo": (
            "slot_key", "level", "max_level", "costs", "missing_items",
            "has_station", "stat_delta_key", "stat_delta_val", "can_upgrade",
        ),
        "InteractPrompt": ("target_kind", "label", "action_key", "station_tab"),
        "BossStatus": ("boss_id", "biome_id", "totem_item_id", "pedestal_item_id", "defeated", "pedestal_placed"),
        "MilestoneStatus": ("milestone_id", "title", "hint", "completed", "xp_reward", "bonus_item", "bonus_qty"),
    }
    for cls_name, expected_fields in expected_dataclasses.items():
        assert hasattr(sim_mod, cls_name), f"simulation.{cls_name} 누락"
        cls = getattr(sim_mod, cls_name)
        assert dataclasses.is_dataclass(cls), f"{cls_name}가 dataclass가 아님"
        assert cls.__dataclass_params__.frozen is True, f"{cls_name}가 frozen=True가 아님"
        actual_fields = tuple(f.name for f in dataclasses.fields(cls))
        assert actual_fields == expected_fields, f"{cls_name} 필드 불일치: {actual_fields} != {expected_fields}"


def test_contract_audio_and_hud_signatures() -> None:
    """PROJECT.md §5.6 AudioPlayer(volume_scale 유지) 및 §5.7 HudController(show_waypoint 유지) 계약을 검증한다."""
    with load_with_render_stubs(["voxel_frontier.render.audio_player", "voxel_frontier.render.hud"]) as (mods, _):
        audio_cls = mods["voxel_frontier.render.audio_player"].AudioPlayer
        hud_cls = mods["voxel_frontier.render.hud"].HudController

        play_sig = inspect.signature(audio_cls.play)
        assert "volume_scale" in play_sig.parameters
        for m in ("set_ambient", "stop_ambient", "set_sfx_volume", "set_bgm_volume"):
            assert callable(getattr(audio_cls, m, None)), f"AudioPlayer.{m} 누락"

        hud_init_params = inspect.signature(hud_cls.__init__).parameters
        for kw in ("on_deposit_all", "on_sfx_volume", "on_bgm_volume", "on_toggle_fullscreen", "on_toggle_fps"):
            assert kw in hud_init_params, f"HudController.__init__ {kw} 인자 누락"
            assert hud_init_params[kw].default is None
        for m in ("show_waypoint", "open_inventory", "toggle_milestones", "show_victory_modal", "clear_transient_state"):
            assert callable(getattr(hud_cls, m, None)), f"HudController.{m} 누락"


def test_adr009_turret_fixed_18_campfire_20_and_mining_formula() -> None:
    """ADR-009 불변식: 포탑 고정 18 피해, 모닥불 최초 1회 +20 HP, 채굴 속도 수식 및 하한선."""
    assert compute_mine_time(1.40, 3.2, 2.5) == pytest.approx(0.175)
    # 0.12초 하한 및 0.5 효율 하한 경계 검증
    assert compute_mine_time(0.20, 5.0, 2.5) == pytest.approx(0.12)
    assert compute_mine_time(1.0, 0.2, 1.0) == pytest.approx(2.0)

    sim = make_sim()
    sy = SEED_4242_SPAWN_Y
    put_structure(sim, "campfire", 1, sy, 0, activated=False)
    sim.player.hp = 40.0
    res, _ = sim.interact_nearest()
    assert res.data.get("healed") is True and sim.player.hp == pytest.approx(60.0)
    res2, _ = sim.interact_nearest()
    assert res2.data.get("healed") is False and sim.player.hp == pytest.approx(60.0)

    sim.structures.clear()
    sim.monsters.clear()
    put_structure(sim, "arrow_turret", 0, sy, 0)
    mob = sim._spawn_monster("rock_golem", 5, 0, is_raider=False)
    assert mob is not None
    hp0 = mob.hp
    step_sim(sim, 1.0)
    assert hp0 - mob.hp == 18


def test_adr009_blake2b_deterministic_seed_across_pythonhashseed() -> None:
    """blake2b 기반 deterministic_seed는 서로 다른 PYTHONHASHSEED 서브프로세스에서도 동일해야 한다."""
    code = (
        "from voxel_frontier.core.math_utils import deterministic_seed; "
        "print(deterministic_seed('voxel-frontier-e2e'))"
    )
    vals: set[str] = set()
    for hseed in ("1", "42", "99991"):
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = hseed
        env["PYTHONPATH"] = str(REPO_ROOT / "src")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        out = subprocess.check_output([sys.executable, "-c", code], env=env, text=True).strip()
        vals.add(out)
    assert len(vals) == 1, f"PYTHONHASHSEED에 따라 시드 변동됨: {vals}"


def test_adr009_save_store_hardening(tmp_path: Path) -> None:
    """SaveStore 경로 탈출·심볼릭 링크(디렉터리/파일)·손상 JSON 방어를 재확인한다."""
    saves = tmp_path / "saves"
    store = SaveStore(saves)
    assert store.load_world("../secret") is None
    assert store.delete_world("../../etc") is False

    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, saves / "sym_slot")
    assert store.load_world("sym_slot") is None

    meta = store.create_world("safe_check", seed=123)
    assert isinstance(meta, WorldMeta)
    assert store.save_world(meta, WorldSnapshot(player={"hp": 50.0})).ok is True
    secret_player = outside / "player.json"
    secret_player.write_text('{"hp": 99}', encoding="utf-8")
    p_file = saves / meta.slot_id / "player.json"
    p_file.unlink()
    os.symlink(secret_player, p_file)
    assert store.load_world(meta.slot_id) is None

    p_file.unlink()
    p_file.write_text("{corrupt", encoding="utf-8")
    assert store.load_world(meta.slot_id) is None
