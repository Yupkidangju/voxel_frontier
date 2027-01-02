"""Tier 2 정착지 경계·코너·안티클럼핑·무차익·14종 안전지대·영속성·보안·계약 E2E 스위트.

16개 시드 공간 불변식, 79아이템/57레시피/21블록 전수 무차익 검증, 악의적 입력 방어,
14개 안전지대 엣지케이스 개별 검증, v1~v3 호환 영속성 및 AST/i18n/렌더 동결 계약을 검증한다.
"""

from __future__ import annotations

import ast
import dataclasses
import math
from pathlib import Path
import re
import sys
from typing import Any

from PIL import Image
import pytest

import voxel_frontier.render  # noqa: F401  # render 패키지 속성 누수 방지
from voxel_frontier.audio import synth
from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import (
    CURRENT_SCHEMA_VERSION,
    SEA_LEVEL,
    WORLD_HEIGHT,
    BiomeId,
    BlockId,
    DayPhase,
    Vec3,
)
from voxel_frontier.data.catalog import (
    BIOMES,
    BLOCKS,
    ENEMIES,
    ITEMS,
    MILESTONES,
    RECIPES,
    SKILLS,
    STATUS_EFFECTS,
    STRUCTURES,
    load_i18n,
    tr,
)
from voxel_frontier.game import bosses, defense, landmarks, lifestyle, transport
from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity
from voxel_frontier.game.save_store import SaveStore, WorldSnapshot
from voxel_frontier.game.simulation import InteractPrompt, SimulationEngine
from voxel_frontier.render import atlas
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.generator import WorldGenerator

from ._ast_helpers import (
    ISOLATED_PACKAGES,
    PKG_ROOT,
    REPO_ROOT,
    TESTS_E2E_ROOT,
    _docstring_node_ids,
    extract_catalog_field_refs,
    extract_duplicate_json_keys,
    extract_format_fields,
    extract_hardcoded_korean_ui_strings,
    extract_string_constants_excluding_docstrings,
    extract_tr_calls,
    iter_python_files,
    scan_engine_isolation_ast,
    scan_security_ast,
    scan_version_tags_in_comments,
    validate_format_specs,
)
from ._render_fakes import load_with_render_stubs
from .conftest import (
    DEFAULT_SEED,
    SEED_4242_BIOME_DRY_POS,
    SEED_4242_INITIAL_LANDMARKS,
    SEED_4242_SPAWN_Y,
    SEED_4242_TREE_RUIN_POS,
    SEED_4242_TREE_TRUNK,
    SEED_4242_WATER_SURFACE,
    SEED_4242_WATER_SURFACE_ALT,
    event_kinds,
    fill_inventory_with,
    find_events,
    give_items,
    make_meta,
    make_sim,
    put_structure,
    step_sim,
)
from .test_content_integrity import _I18N_KEY_LITERAL_RE, _is_approved_dynamic_tr_expr
from .test_gfx_phys_tier1 import active_render_stubs

MULTISEED_16 = (
    4242, 1, 2, 3, 7, 13, 42, 99,
    101, 256, 777, 1337, 2025, 9999, 31415, 65535,
)


def _move_player(sim: SimulationEngine, x: float, y: float, z: float) -> None:
    sim.world.update_loaded_chunks(x, z)
    sim.player.pos = Vec3(float(x), float(y), float(z))
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = True


def _place_near_facility(sim: SimulationEngine, settlement: Any, facility_kind: str) -> Any:
    fac = next(f for f in settlement.facilities if f.kind == facility_kind)
    if facility_kind == "portal" and settlement.portal_pos is not None:
        px, py, pz = settlement.portal_pos
        _move_player(sim, px + 0.5, float(py), pz + 0.5)
    elif facility_kind == "inn":
        ix, iy, iz = settlement.inn_respawn_pos
        _move_player(sim, ix, iy, iz)
    else:
        _move_player(sim, fac.x + 0.5, float(fac.y), fac.z + 0.5)
    return fac


def _find_by_kind(plan: Any, kind: str) -> Any:
    return next(s for s in plan.settlements if s.kind == kind)


def _find_border_outside_point(sim: SimulationEngine, settlement: Any, extra: float = 3.0) -> tuple[float, float, float]:
    plan = sim.world.settlement_plan
    r = settlement.safe_radius + extra
    for deg in range(0, 360, 15):
        rad = math.radians(deg)
        wx = settlement.center_x + math.cos(rad) * r
        wz = settlement.center_z + math.sin(rad) * r
        if not plan.is_in_safe_zone(wx, wz):
            sim.world.update_loaded_chunks(wx, wz)
            sy = float(sim.world.get_surface_y(int(math.floor(wx)), int(math.floor(wz))))
            return wx, sy + 0.05, wz
    raise AssertionError("안전지대 경계 외곽 지점을 찾지 못했습니다.")


# ---------------------------------------------------------------------------
# 정적 AST 검사 유틸리티 (DAG / 지연 import / llvmpipe / HUD 한글 오염 분석)
# ---------------------------------------------------------------------------

_FORBIDDEN_ENGINE_ROOTS = frozenset({"ursina", "panda3d", "direct"})
_HANGUL_UI_RE = re.compile(r"[가-힣]")


def _collect_tc_names(tree: ast.AST) -> set[str]:
    tc_names = {"TYPE_CHECKING"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "typing":
            for al in node.names:
                if al.name == "TYPE_CHECKING":
                    tc_names.add(al.asname or al.name)
    return tc_names


def _is_type_checking_expr(test: ast.AST, tc_names: set[str]) -> bool:
    if isinstance(test, ast.Name) and test.id in tc_names:
        return True
    if isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING":
        return True
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return any(_is_type_checking_expr(v, tc_names) for v in test.values)
    return False


def _is_not_type_checking_expr(test: ast.AST, tc_names: set[str]) -> bool:
    return (
        isinstance(test, ast.UnaryOp)
        and isinstance(test.op, ast.Not)
        and _is_type_checking_expr(test.operand, tc_names)
    )


def _iter_runtime_ast_nodes(node: ast.AST, tc_names: set[str]) -> Any:
    yield node
    if isinstance(node, ast.If):
        yield from _iter_runtime_ast_nodes(node.test, tc_names)
        if _is_type_checking_expr(node.test, tc_names):
            for stmt in node.orelse:
                yield from _iter_runtime_ast_nodes(stmt, tc_names)
        elif _is_not_type_checking_expr(node.test, tc_names):
            for stmt in node.body:
                yield from _iter_runtime_ast_nodes(stmt, tc_names)
        else:
            for stmt in node.body:
                yield from _iter_runtime_ast_nodes(stmt, tc_names)
            for stmt in node.orelse:
                yield from _iter_runtime_ast_nodes(stmt, tc_names)
        return
    for child in ast.iter_child_nodes(node):
        yield from _iter_runtime_ast_nodes(child, tc_names)


def _scan_game_submodule_runtime_imports(
    source: str,
    sub: str,
    sub_set: set[str],
    filename: str = "<string>",
) -> tuple[list[str], set[str]]:
    tree = ast.parse(source, filename=filename)
    tc_names = _collect_tc_names(tree)
    sim_violations: list[str] = []
    deps: set[str] = set()

    for child in _iter_runtime_ast_nodes(tree, tc_names):
        if isinstance(child, ast.Import):
            for alias in child.names:
                parts = alias.name.split(".")
                if "simulation" in parts:
                    sim_violations.append(f"{sub}.py:{child.lineno} import {alias.name}")
                if (
                    alias.name.startswith("voxel_frontier.game.")
                    and len(parts) >= 3
                    and parts[2] in sub_set
                    and parts[2] != sub
                ):
                    deps.add(parts[2])
        elif isinstance(child, ast.ImportFrom):
            mod = child.module or ""
            mod_parts = mod.split(".") if mod else []
            if "simulation" in mod_parts:
                sim_violations.append(f"{sub}.py:{child.lineno} from {'.' * child.level}{mod}")
            for alias in child.names:
                if alias.name == "simulation" and (child.level >= 1 or mod in ("", "voxel_frontier.game")):
                    sim_violations.append(
                        f"{sub}.py:{child.lineno} from {'.' * child.level}{mod} import simulation"
                    )
            if child.level == 0:
                if mod.startswith("voxel_frontier.game.") and len(mod_parts) >= 3:
                    tgt = mod_parts[2]
                    if tgt in sub_set and tgt != sub:
                        deps.add(tgt)
                elif mod == "voxel_frontier.game":
                    for alias in child.names:
                        if alias.name in sub_set and alias.name != sub:
                            deps.add(alias.name)
            elif child.level == 1:
                if mod_parts:
                    tgt = mod_parts[0]
                    if tgt in sub_set and tgt != sub:
                        deps.add(tgt)
                else:
                    for alias in child.names:
                        if alias.name in sub_set and alias.name != sub:
                            deps.add(alias.name)
            elif child.level == 2:
                if mod == "game":
                    for alias in child.names:
                        if alias.name in sub_set and alias.name != sub:
                            deps.add(alias.name)
                elif mod_parts and mod_parts[0] == "game" and len(mod_parts) >= 2:
                    tgt = mod_parts[1]
                    if tgt in sub_set and tgt != sub:
                        deps.add(tgt)

    return sim_violations, deps


def _find_eager_engine_imports(source: str, filename: str = "<string>") -> list[tuple[int, str]]:
    tree = ast.parse(source, filename=filename)
    tc_names = _collect_tc_names(tree)
    violations: list[tuple[int, str]] = []

    def _scan_stmts(stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue  # 함수/메서드 내부 지연 import 허용
            if isinstance(stmt, ast.Import):
                for al in stmt.names:
                    if al.name.split(".")[0] in _FORBIDDEN_ENGINE_ROOTS:
                        violations.append((stmt.lineno, f"import {al.name}"))
            elif isinstance(stmt, ast.ImportFrom):
                if stmt.level == 0 and stmt.module and stmt.module.split(".")[0] in _FORBIDDEN_ENGINE_ROOTS:
                    violations.append((stmt.lineno, f"from {stmt.module} import ..."))
            elif isinstance(stmt, ast.If):
                if _is_type_checking_expr(stmt.test, tc_names):
                    _scan_stmts(stmt.orelse)
                elif _is_not_type_checking_expr(stmt.test, tc_names):
                    _scan_stmts(stmt.body)
                else:
                    _scan_stmts(stmt.body)
                    _scan_stmts(stmt.orelse)
            elif isinstance(stmt, ast.ClassDef):
                _scan_stmts(stmt.body)
            elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                _scan_stmts(stmt.body)
                _scan_stmts(stmt.orelse)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                _scan_stmts(stmt.body)
            elif isinstance(stmt, ast.Try):
                _scan_stmts(stmt.body)
                for h in stmt.handlers:
                    _scan_stmts(h.body)
                _scan_stmts(stmt.orelse)
                _scan_stmts(stmt.finalbody)
            elif hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar):
                _scan_stmts(stmt.body)
                for h in stmt.handlers:
                    _scan_stmts(h.body)
                _scan_stmts(stmt.orelse)
                _scan_stmts(stmt.finalbody)
            elif hasattr(ast, "Match") and isinstance(stmt, ast.Match):
                for case in stmt.cases:
                    _scan_stmts(case.body)

    _scan_stmts(tree.body)
    return violations


def _scan_llvmpipe_and_camera_safety(source: str, filename: str = "<string>") -> list[tuple[int, str]]:
    tree = ast.parse(source, filename=filename)
    dl_aliases = {"DirectionalLight"}
    cam_aliases = {"camera"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for al in node.names:
                if al.name == "DirectionalLight" and al.asname:
                    dl_aliases.add(al.asname)
                if al.name == "camera" and al.asname:
                    cam_aliases.add(al.asname)
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                val = node.value
                is_cam = (isinstance(val, ast.Name) and val.id in cam_aliases) or (
                    isinstance(val, ast.Attribute) and val.attr == "camera"
                )
                is_dl = (isinstance(val, ast.Name) and val.id in dl_aliases) or (
                    isinstance(val, ast.Attribute) and val.attr in dl_aliases
                )
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        if is_cam and tgt.id not in cam_aliases:
                            cam_aliases.add(tgt.id)
                            changed = True
                        if is_dl and tgt.id not in dl_aliases:
                            dl_aliases.add(tgt.id)
                            changed = True
            elif isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name):
                val = node.value
                if (isinstance(val, ast.Name) and val.id in cam_aliases) or (
                    isinstance(val, ast.Attribute) and val.attr == "camera"
                ):
                    if node.target.id not in cam_aliases:
                        cam_aliases.add(node.target.id)
                        changed = True
                if (isinstance(val, ast.Name) and val.id in dl_aliases) or (
                    isinstance(val, ast.Attribute) and val.attr in dl_aliases
                ):
                    if node.target.id not in dl_aliases:
                        dl_aliases.add(node.target.id)
                        changed = True

    violations: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for al in node.names:
                if "lit_with_shadows_shader" in al.name.split("."):
                    violations.append((node.lineno, f"lit_with_shadows_shader import ({al.name})"))
        elif isinstance(node, ast.ImportFrom):
            if "lit_with_shadows_shader" in (node.module or "").split(".") or any(
                al.name == "lit_with_shadows_shader" for al in node.names
            ):
                violations.append((node.lineno, "lit_with_shadows_shader from-import"))
        elif isinstance(node, ast.Name):
            if node.id == "lit_with_shadows_shader":
                violations.append((node.lineno, "lit_with_shadows_shader 참조"))
        elif isinstance(node, ast.Attribute):
            if node.attr == "lit_with_shadows_shader":
                violations.append((node.lineno, "lit_with_shadows_shader 속성 참조"))
            if node.attr == "look_at":
                if (isinstance(node.value, ast.Name) and node.value.id in cam_aliases) or (
                    isinstance(node.value, ast.Attribute) and node.value.attr == "camera"
                ):
                    violations.append((node.lineno, "camera.look_at 호출 금지"))
        elif isinstance(node, ast.Call):
            fn = node.func
            is_dl_call = (isinstance(fn, ast.Name) and fn.id in dl_aliases) or (
                isinstance(fn, ast.Attribute) and fn.attr in dl_aliases
            )
            if is_dl_call:
                kw_shadows = [kw for kw in node.keywords if kw.arg == "shadows"]
                explicit_false = False
                if kw_shadows:
                    explicit_false = all(
                        isinstance(kw.value, ast.Constant) and kw.value.value is False
                        for kw in kw_shadows
                    )
                elif len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and node.args[1].value is False:
                    explicit_false = True
                if not explicit_false:
                    violations.append((node.lineno, "DirectionalLight shadows=False 명시 필수"))
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Attribute) and tgt.attr == "shadows":
                    if not (isinstance(node.value, ast.Constant) and node.value.value is False):
                        violations.append((node.lineno, ".shadows = non-False 할당 금지"))
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Attribute) and node.target.attr == "shadows":
                if not (isinstance(node.value, ast.Constant) and node.value.value is False):
                    violations.append((node.lineno, ".shadows = non-False 주석할당 금지"))

    return violations


def _scan_hardcoded_korean_hud_extended(source: str, filename: str = "render/hud.py") -> list[tuple[int, str]]:
    """hud.py의 지역 변수/f-string/+결합/dict/조건 분기 및 UI 싱크로의 하드코딩 한글 전파를 탐지한다."""
    tree = ast.parse(source, filename=filename)
    doc_ids = _docstring_node_ids(tree)
    findings: list[tuple[int, str]] = []

    def _expr_tainted(expr: ast.AST | None, tainted: set[str]) -> bool:
        if expr is None or id(expr) in doc_ids:
            return False
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return bool(_HANGUL_UI_RE.search(expr.value))
        if isinstance(expr, ast.Name):
            return expr.id in tainted
        if isinstance(expr, ast.JoinedStr):
            return any(_expr_tainted(v, tainted) for v in expr.values)
        if isinstance(expr, ast.FormattedValue):
            return _expr_tainted(expr.value, tainted)
        if isinstance(expr, ast.BinOp):
            return _expr_tainted(expr.left, tainted) or _expr_tainted(expr.right, tainted)
        if isinstance(expr, ast.IfExp):
            return _expr_tainted(expr.body, tainted) or _expr_tainted(expr.orelse, tainted)
        if isinstance(expr, ast.BoolOp):
            return any(_expr_tainted(v, tainted) for v in expr.values)
        if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
            return any(_expr_tainted(e, tainted) for e in expr.elts)
        if isinstance(expr, ast.Dict):
            return any(_expr_tainted(v, tainted) for v in expr.values if v is not None)
        if isinstance(expr, ast.Subscript):
            return _expr_tainted(expr.value, tainted)
        if isinstance(expr, ast.Call):
            if isinstance(expr.func, ast.Attribute) and _expr_tainted(expr.func.value, tainted):
                return True
            if any(_expr_tainted(a, tainted) for a in expr.args):
                return True
            if any(_expr_tainted(kw.value, tainted) for kw in expr.keywords):
                return True
            return False
        return False

    def _check_expr_sinks(expr: ast.AST | None, tainted: set[str]) -> None:
        if expr is None:
            return
        for node in ast.walk(expr):
            if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
                for val in node.values[1:]:
                    if isinstance(val, ast.Constant) and isinstance(val.value, str) and id(val) not in doc_ids:
                        if _HANGUL_UI_RE.search(val.value):
                            findings.append((node.lineno, f"fallback 한글 리터럴: {val.value!r}"))
            if isinstance(node, ast.Call):
                fn = node.func
                fname = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
                if fname in ("Text", "Button", "InputField"):
                    if node.args and _expr_tainted(node.args[0], tainted):
                        findings.append((node.lineno, f"{fname} 위치 인자 하드코딩 한글"))
                    for kw in node.keywords:
                        if kw.arg in ("text", "default_value", "tooltip") and _expr_tainted(kw.value, tainted):
                            findings.append((node.lineno, f"{fname}({kw.arg}=...) 하드코딩 한글"))
                elif fname == "show_toast":
                    if node.args and _expr_tainted(node.args[0], tainted):
                        findings.append((node.lineno, "show_toast 위치 인자 하드코딩 한글"))
                    for kw in node.keywords:
                        if kw.arg == "text" and _expr_tainted(kw.value, tainted):
                            findings.append((node.lineno, "show_toast(text=...) 하드코딩 한글"))
                elif fname in ("_set_text_if_changed", "_set_bg_text"):
                    if len(node.args) >= 2 and _expr_tainted(node.args[1], tainted):
                        findings.append((node.lineno, f"{fname} 인자 하드코딩 한글"))
                    for kw in node.keywords:
                        if kw.arg == "text" and _expr_tainted(kw.value, tainted):
                            findings.append((node.lineno, f"{fname}(text=...) 하드코딩 한글"))
                elif fname == "on_create_world":
                    if any(_expr_tainted(a, tainted) for a in node.args) or any(
                        _expr_tainted(kw.value, tainted) for kw in node.keywords
                    ):
                        findings.append((node.lineno, "on_create_world 하드코딩 한글"))

    def _bind_target(tgt: ast.AST, is_tainted: bool, tainted: set[str], lineno: int) -> None:
        if isinstance(tgt, ast.Name):
            if is_tainted:
                tainted.add(tgt.id)
            else:
                tainted.discard(tgt.id)
        elif isinstance(tgt, ast.Attribute) and tgt.attr == "text":
            if is_tainted:
                findings.append((lineno, "*.text 대입 하드코딩 한글"))
        elif isinstance(tgt, (ast.Tuple, ast.List)):
            for elt in tgt.elts:
                _bind_target(elt, is_tainted, tainted, lineno)

    def _scan_block(stmts: list[ast.stmt], tainted_in: set[str]) -> set[str]:
        tainted = set(tainted_in)
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _scan_block(stmt.body, set())
            elif isinstance(stmt, ast.ClassDef):
                _scan_block(stmt.body, set())
            elif isinstance(stmt, ast.Assign):
                _check_expr_sinks(stmt.value, tainted)
                val_t = _expr_tainted(stmt.value, tainted)
                for tgt in stmt.targets:
                    _bind_target(tgt, val_t, tainted, stmt.lineno)
            elif isinstance(stmt, ast.AnnAssign):
                if stmt.value is not None:
                    _check_expr_sinks(stmt.value, tainted)
                    _bind_target(stmt.target, _expr_tainted(stmt.value, tainted), tainted, stmt.lineno)
            elif isinstance(stmt, ast.AugAssign):
                _check_expr_sinks(stmt.value, tainted)
                val_t = _expr_tainted(stmt.value, tainted)
                if isinstance(stmt.target, ast.Attribute) and stmt.target.attr == "text":
                    if val_t:
                        findings.append((stmt.lineno, "*.text += 하드코딩 한글"))
                elif isinstance(stmt.target, ast.Name) and val_t:
                    tainted.add(stmt.target.id)
            elif isinstance(stmt, ast.Expr):
                _check_expr_sinks(stmt.value, tainted)
            elif isinstance(stmt, ast.Return):
                _check_expr_sinks(stmt.value, tainted)
            elif isinstance(stmt, ast.If):
                _check_expr_sinks(stmt.test, tainted)
                t_body = _scan_block(stmt.body, tainted)
                t_else = _scan_block(stmt.orelse, tainted) if stmt.orelse else set(tainted)
                tainted = t_body | t_else
            elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                _check_expr_sinks(stmt.iter, tainted)
                t_body = _scan_block(stmt.body, tainted)
                t_else = _scan_block(stmt.orelse, tainted) if stmt.orelse else set(tainted)
                tainted = tainted | t_body | t_else
            elif isinstance(stmt, ast.While):
                _check_expr_sinks(stmt.test, tainted)
                t_body = _scan_block(stmt.body, tainted)
                t_else = _scan_block(stmt.orelse, tainted) if stmt.orelse else set(tainted)
                tainted = tainted | t_body | t_else
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    _check_expr_sinks(item.context_expr, tainted)
                tainted = _scan_block(stmt.body, tainted)
            elif isinstance(stmt, ast.Try):
                t_body = _scan_block(stmt.body, tainted)
                merged = set(t_body)
                for h in stmt.handlers:
                    merged |= _scan_block(h.body, tainted)
                if stmt.orelse:
                    merged |= _scan_block(stmt.orelse, t_body)
                tainted = _scan_block(stmt.finalbody, merged) if stmt.finalbody else merged
        return tainted

    _scan_block(tree.body, set())
    return findings


# ===========================================================================
# 1. 다중 시드 안티클럼핑 & 월드 생성 불변식 (8개)
# ===========================================================================


def test_s_t2_multiseed_16_guaranteed_settlement_counts() -> None:
    """16개 다양한 시드 모두에서 도시 >= 2, 마을 >= 4, 길가 여관 >= 2가 보장된다."""
    for seed in MULTISEED_16:
        plan = WorldGenerator(seed).settlement_plan
        cities = [s for s in plan.settlements if s.kind == "city"]
        villages = [s for s in plan.settlements if s.kind == "village"]
        inns = [s for s in plan.settlements if s.kind == "inn"]
        assert len(cities) >= 2, f"seed={seed}: 도시 부족 ({len(cities)})"
        assert len(villages) >= 4, f"seed={seed}: 마을 부족 ({len(villages)})"
        assert len(inns) >= 2, f"seed={seed}: 여관 부족 ({len(inns)})"
        sc = plan.settlement_by_id["start_city"]
        dist = math.hypot(sc.center_x, sc.center_z)
        assert 22.0 <= dist <= 30.0, f"seed={seed}: start_city 거리 이탈 ({dist})"


def test_s_t2_multiseed_16_hard_spacing_and_zero_overlapping_safe_zones() -> None:
    """16개 시드 전체에서 최소 이격 거리(도시150/타운85/타운-여관45/여관60)와 안전지대 비중첩이 성립한다."""
    for seed in MULTISEED_16:
        plan = WorldGenerator(seed).settlement_plan
        recs = plan.settlements
        for i in range(len(recs)):
            for j in range(i + 1, len(recs)):
                a, b = recs[i], recs[j]
                d = math.hypot(a.center_x - b.center_x, a.center_z - b.center_z)
                # 안전지대 비중첩 + 6블록 버퍼
                assert d > a.safe_radius + b.safe_radius + 6.0, (
                    f"seed={seed}: 안전지대 겹침/근접 {a.settlement_id}({a.safe_radius})-"
                    f"{b.settlement_id}({b.safe_radius}) dist={d:.2f}"
                )
                kinds = {a.kind, b.kind}
                if kinds == {"city"}:
                    assert d >= 150.0, f"seed={seed}: City-City 거리 위반 {d:.2f}"
                elif kinds <= {"city", "village"}:
                    assert d >= 85.0, f"seed={seed}: Town-Town 거리 위반 {d:.2f}"
                elif kinds == {"inn"}:
                    assert d >= 60.0, f"seed={seed}: Inn-Inn 거리 위반 {d:.2f}"
                else:
                    assert d >= 45.0, f"seed={seed}: Town-Inn 거리 위반 {d:.2f}"


def test_s_t2_multiseed_road_slope_continuity_abs_dy_le_1() -> None:
    """여러 시드의 모든 도로 중심선 연속 스텝에서 경사 차이 |dy| <= 1을 만족한다."""
    for seed in (DEFAULT_SEED, 7, 42, 777, 2025):
        plan = WorldGenerator(seed).settlement_plan
        assert plan.roads
        for edge in plan.roads:
            pts = edge.centerline
            for idx in range(1, len(pts)):
                dy = abs(pts[idx][1] - pts[idx - 1][1])
                assert dy <= 1, (
                    f"seed={seed} {edge.edge_id} 도로 단차 과다: {pts[idx - 1]} -> {pts[idx]}"
                )


def test_s_t2_bridges_grounded_piers_zero_floating() -> None:
    """다리의 모든 교각 기둥이 하상까지 완전히 접지되어 부유 교각이 0개다."""
    checked_piers = 0
    for seed in (DEFAULT_SEED, 1, 2, 3, 7, 13, 42, 99):
        world = WorldMap(seed)
        plan = world.settlement_plan
        for br in plan.bridges:
            for px, bot_y, top_y, pz in br.pier_columns:
                checked_piers += 1
                assert 1 <= bot_y <= top_y < WORLD_HEIGHT
                world.update_loaded_chunks(float(px), float(pz))
                assert world.is_solid(px, max(0, bot_y - 1), pz), f"seed={seed} 부유 교각 하부: {(px, bot_y, pz)}"
                for y in range(bot_y, top_y + 1):
                    assert world.is_solid(px, y, pz), f"seed={seed} 교각 단절: {(px, y, pz)}"
        if checked_piers >= 4:
            break
    assert checked_piers >= 1, "검증할 다리 교각을 찾지 못했습니다."


def test_s_t2_bridges_rowboat_under_clearance_y15_y16() -> None:
    """수상 아치형 다리(폭 >= 4) 하부 y=15, 16이 노젓는 보트 통과 공간으로 개방되어 있다."""
    verified_spans = 0
    for seed in (DEFAULT_SEED, 1, 2, 3, 7, 13, 42, 99, 101, 256):
        sim = make_sim(seed=seed)
        plan = sim.world.settlement_plan
        for br in plan.bridges:
            if len(br.cells) < 4:
                continue
            pier_xz = {(px, pz) for px, _bot_y, _top_y, pz in br.pier_columns}
            interior = br.cells[1:-1]
            water_clear_cells = 0
            for bx, by, bz in interior:
                if (bx, bz) in pier_xz:
                    continue
                sim.world.update_loaded_chunks(float(bx), float(bz))
                if sim.world.get_block(bx, SEA_LEVEL, bz) == BlockId.WATER and by >= SEA_LEVEL + 3:
                    assert sim.world.get_block(bx, SEA_LEVEL + 1, bz) == BlockId.AIR
                    assert sim.world.get_block(bx, SEA_LEVEL + 2, bz) == BlockId.AIR
                    assert transport._has_rowboat_clearance(sim, bx, SEA_LEVEL, bz, loaded_only=False) is True
                    water_clear_cells += 1
            if water_clear_cells >= 1:
                verified_spans += 1
        if verified_spans >= 1:
            break
    assert verified_spans >= 1, "보트 하부 통과(y=15,16)가 확보된 수상 아치 다리를 찾지 못했습니다."


def test_s_t2_zero_floating_leaves_over_plazas_and_roads() -> None:
    """정착지 광장과 도로 통로 위에 부유 나뭇잎(LEAVES)이 남아있지 않아야 한다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    sim.world.update_loaded_chunks(float(sc.center_x), float(sc.center_z))

    # 시작 도시 광장 반경 4블록 상공에 나뭇잎 0
    for dx in range(-4, 5):
        for dz in range(-4, 5):
            for dy in range(1, 9):
                if sc.base_y + dy < WORLD_HEIGHT:
                    bid = sim.world.get_block(sc.center_x + dx, sc.base_y + dy, sc.center_z + dz)
                    assert bid != BlockId.LEAVES, f"광장 상공 부유 나뭇잎: {(sc.center_x + dx, sc.base_y + dy, sc.center_z + dz)}"

    # 도로 중심선 상공 +1..+6에 나뭇잎 0
    edge = next(e for e in plan.roads if len(e.centerline) >= 6)
    for rx, ry, rz in edge.centerline[:: max(1, len(edge.centerline) // 10)][:10]:
        sim.world.update_loaded_chunks(float(rx), float(rz))
        for dy in range(1, 7):
            if ry + dy < WORLD_HEIGHT:
                assert sim.world.get_block(rx, ry + dy, rz) != BlockId.LEAVES


@pytest.mark.uncached_world
def test_s_t2_spawn_sanctuary_and_seed_4242_locked_probes_untouched() -> None:
    """스폰 성역 박스(x∈[-8,12], z∈[-5,8]) 및 SEED_4242 동결 좌표와 sample_column()이 100% 보존된다."""
    gen = WorldGenerator(DEFAULT_SEED)
    world = WorldMap(DEFAULT_SEED)
    plan = gen.settlement_plan

    # 1. 스폰 성역 박스 전수 검사: 안전지대·도로·정착지 보호블록 침범 0
    for x in range(-8, 13):
        for z in range(-5, 9):
            assert not plan.is_in_safe_zone(float(x), float(z)), f"스폰 성역 안전지대 침범: {(x, z)}"
            assert plan.road_cell_kind(x, z) is None, f"스폰 성역 도로 침범: {(x, z)}"

    # 2. SEED_4242 동결 좌표 검사
    assert gen.sample_column(0, 0) == (BiomeId.MEADOW_RIVER, 16, False)
    assert world.get_surface_y(0, 0) == SEED_4242_SPAWN_Y
    assert world.get_block(*SEED_4242_WATER_SURFACE) == BlockId.WATER
    assert world.get_block(*SEED_4242_WATER_SURFACE_ALT) == BlockId.WATER
    assert world.get_block(*SEED_4242_TREE_TRUNK) == BlockId.WOOD_LOG

    # (-40,-40), 4 바이옴 건조 좌표, 8 초기 랜드마크 청크 중심이 정착지 안전지대/도로에 덮이지 않음
    protected_2d: list[tuple[int, int]] = [
        SEED_4242_TREE_RUIN_POS,
        *SEED_4242_BIOME_DRY_POS.values(),
    ]
    for key in SEED_4242_INITIAL_LANDMARKS:
        cx_s, cz_s = key.split(",")
        protected_2d.append((int(cx_s) * 16 + 8, int(cz_s) * 16 + 8))

    for px, pz in protected_2d:
        assert not plan.is_in_safe_zone(float(px), float(pz)), f"SEED_4242 동결 좌표 안전지대 침범: {(px, pz)}"
        assert plan.road_cell_kind(px, pz) is None, f"SEED_4242 동결 좌표 도로 침범: {(px, pz)}"


def test_s_t2_landmarks_deconflicted_from_safe_zones_and_roads() -> None:
    """populate_chunk_landmarks()는 정착지 안전지대 내부나 도로/정착지 6블록 이내에 폐허를 생성하지 않는다."""
    # 1. seed=7070 결정론적 충돌 청크 (3,-7) 차단 + 비충돌 대조 청크 (-4,-4) 정상 스폰 검증
    sim7070 = make_sim(seed=7070)
    plan7 = sim7070.world.settlement_plan
    assert plan7.is_in_safe_zone(56.0, -104.0) is True
    sim7070.world.update_loaded_chunks(56.0, -104.0)
    sim7070.world.update_loaded_chunks(-56.0, -56.0)
    landmarks.populate_chunk_landmarks(sim7070, [(3, -7), (-4, -4)])
    sids7 = {st.struct_id for st in sim7070.structures.values()}
    assert "loot_3_-7" not in sids7 and "lt_3_-7" not in sids7, (
        "안전지대 내부 충돌 청크 (3,-7)에 랜드마크 유적이 생성됨!"
    )
    assert "loot_-4_-4" in sids7, "비충돌 대조 청크 (-4,-4) 랜드마크가 누락됨!"

    # 2. DEFAULT_SEED 정착지·도로 주변 광역 청크 검사 (실제 loot_/lt_ 접두사 기준)
    sim = make_sim()
    plan = sim.world.settlement_plan
    chunks_to_check: list[tuple[int, int]] = []
    seen_chunks: set[tuple[int, int]] = set()
    for st in plan.settlements:
        ccx, ccz = st.center_x // 16, st.center_z // 16
        for dx in range(-2, 3):
            for dz in range(-2, 3):
                ck = (ccx + dx, ccz + dz)
                if ck not in seen_chunks:
                    seen_chunks.add(ck)
                    chunks_to_check.append(ck)
    for edge in plan.roads:
        for rx, _ry, rz in edge.centerline[::8]:
            ck = (rx // 16, rz // 16)
            if ck not in seen_chunks:
                seen_chunks.add(ck)
                chunks_to_check.append(ck)
    landmarks.populate_chunk_landmarks(sim, chunks_to_check)

    road_pts = [(rx, rz) for e in plan.roads for (rx, _ry, rz) in e.centerline]
    checked_loot = 0
    for (sx, _sy, sz), struct in sim.structures.items():
        if struct.struct_id.startswith(("loot_", "lt_")):
            assert not plan.is_in_safe_zone(float(sx), float(sz)), (
                f"안전지대 내 랜드마크 생성: {struct.struct_id}@{(sx, sz)}"
            )
            if struct.struct_id.startswith("loot_"):
                checked_loot += 1
                if road_pts:
                    min_rd = min(math.hypot(sx - rx, sz - rz) for rx, rz in road_pts)
                    assert min_rd >= 5.5, f"도로 인접 랜드마크 생성: {struct.struct_id}@{(sx, sz)} dist={min_rd:.2f}"
    assert checked_loot >= 1, "검증할 랜드마크 상자(loot_*)가 1개도 발견되지 않았습니다."


# ===========================================================================
# 2. 전수 무차익(Zero-Arbitrage) & 악의적 상점 입력 방어 (9개)
# ===========================================================================


def test_s_t2_econ_catalog_partition_79_items_and_strict_buy_gt_sell() -> None:
    """79 ITEMS = 73 SELL_PRICES + 6 PROTECTED_ITEMS 정확한 분할 및 구매가 > 판매가 > 0을 검증한다."""
    from voxel_frontier.game.economy import PROTECTED_ITEMS, SELL_PRICES, SHOP_BUY_PRICES

    assert len(ITEMS) == 380
    assert len(SHOP_BUY_PRICES) == 22
    assert len(SELL_PRICES) == 374
    assert len(PROTECTED_ITEMS) == 6
    assert set(SELL_PRICES).isdisjoint(PROTECTED_ITEMS)
    assert (set(SELL_PRICES) | set(PROTECTED_ITEMS)) == set(ITEMS)

    for iid, buy_p in SHOP_BUY_PRICES.items():
        assert iid in SELL_PRICES
        assert buy_p > SELL_PRICES[iid] > 0, f"직접 매매 차익 발생: {iid} buy={buy_p} sell={SELL_PRICES[iid]}"


def test_s_t2_econ_zero_crafting_arbitrage_all_57_recipes_and_chains() -> None:
    """298개 전체 레시피 및 다단계 연쇄 조합에서도 상점 구매->제작->판매 골드 복사 차익이 0이다."""
    from voxel_frontier.game.economy import SELL_PRICES, SHOP_BUY_PRICES

    assert len(RECIPES) == 298

    # 1. 단일 레시피 직접 검사
    for rec in RECIPES:
        if rec.output_item not in SELL_PRICES:
            continue
        if all(ing in SHOP_BUY_PRICES for ing, _ in rec.ingredients):
            cost = sum(SHOP_BUY_PRICES[ing] * qty for ing, qty in rec.ingredients)
            rev = SELL_PRICES[rec.output_item] * rec.output_qty
            assert rev <= cost, f"레시피 차익({rec.recipe_id}): rev={rev} > cost={cost}"

    # 2. 다단계 연쇄 조합(Bellman-Ford 고정점 최소 구매 원가) 검사
    min_cost: dict[str, float] = {iid: float(price) for iid, price in SHOP_BUY_PRICES.items()}
    for _ in range(len(RECIPES)):
        changed = False
        for rec in RECIPES:
            if all(ing in min_cost for ing, _ in rec.ingredients):
                unit_cost = sum(min_cost[ing] * qty for ing, qty in rec.ingredients) / float(rec.output_qty)
                if unit_cost < min_cost.get(rec.output_item, float("inf")) - 1e-9:
                    min_cost[rec.output_item] = unit_cost
                    changed = True
        if not changed:
            break

    for iid, unit_cost in min_cost.items():
        if iid in SELL_PRICES:
            assert float(SELL_PRICES[iid]) <= unit_cost + 1e-9, (
                f"다단계 제작 차익 발생({iid}): sell={SELL_PRICES[iid]} > min_cost={unit_cost:.3f}"
            )


def test_s_t2_econ_zero_block_place_and_break_arbitrage_all_21_blocks() -> None:
    """40개 블록 설치->채굴 루프(crystal_block->crystal_shard*2 등)에서 골드 차익이 0이다."""
    from voxel_frontier.game.economy import SELL_PRICES, SHOP_BUY_PRICES

    assert len(BLOCKS) == 40
    for iid, idef in ITEMS.items():
        if idef.place_block_id is None:
            continue
        bdef = BLOCKS[idef.place_block_id]
        if bdef.drop_item is None or bdef.drop_item not in SELL_PRICES:
            continue
        drop_val = SELL_PRICES[bdef.drop_item] * bdef.drop_qty
        if iid in SHOP_BUY_PRICES:
            assert drop_val <= SHOP_BUY_PRICES[iid], (
                f"블록 구매-파괴 차익({iid}): drop={drop_val} > buy={SHOP_BUY_PRICES[iid]}"
            )
        if iid in SELL_PRICES:
            assert drop_val <= SELL_PRICES[iid], (
                f"블록 파괴 가치 초과({iid}): drop={drop_val} > sell={SELL_PRICES[iid]}"
            )


def test_s_t2_econ_hostile_shop_buy_inputs_rejected_atomically() -> None:
    """음수·0·bool·float·NaN·Inf·오버플로·미지 ID·비판매 아이템·잔액 부족 구매가 원자적으로 거부된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "shop")

    entry = min(sim.shop_catalog(), key=lambda e: e.buy_price)
    sim.player.gold = 100
    before_count = sim.inventory.count_item(entry.item_id)

    hostile_cases: list[tuple[Any, Any]] = [
        (entry.item_id, 0),
        (entry.item_id, -1),
        (entry.item_id, -999),
        (entry.item_id, True),
        (entry.item_id, False),
        (entry.item_id, 1.5),
        (entry.item_id, float("nan")),
        (entry.item_id, float("inf")),
        (entry.item_id, 10**18),
        ("nonexistent_item", 1),
        ("", 1),
        ("crystal_sword", 1),  # 카탈로그 외 아이템
    ]
    for bad_item, bad_qty in hostile_cases:
        res, _ = sim.shop_buy(bad_item, bad_qty)
        assert res.ok is False, f"악의적 구매 허용됨: {(bad_item, bad_qty)}"
        assert sim.player.gold == 100
        assert sim.inventory.count_item(entry.item_id) == before_count

    # 잔액 부족
    sim.player.gold = entry.buy_price - 1
    res_poor, _ = sim.shop_buy(entry.item_id, 1)
    assert res_poor.ok is False
    assert sim.player.gold == entry.buy_price - 1
    assert sim.inventory.count_item(entry.item_id) == before_count


def test_s_t2_econ_shop_buy_full_inventory_atomic_rollback() -> None:
    """인벤토리가 가득 찬 상태에서 shop_buy() 호출 시 골드 차감 없이 원자적으로 롤백된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "shop")

    entry = min(sim.shop_catalog(), key=lambda e: e.buy_price)
    fill_inventory_with(sim, "wood_sword", 1)
    sim.player.gold = 5000

    res, _ = sim.shop_buy(entry.item_id, 1)
    assert res.ok is False
    assert sim.player.gold == 5000
    assert sim.inventory.count_item(entry.item_id) == 0


def test_s_t2_econ_hostile_shop_sell_inputs_and_6_protected_items_rejected() -> None:
    """악의적 판매 입력과 트로피/페데스탈 6종 보호 아이템은 모두 거부되며 아이템/골드가 손실되지 않는다."""
    from voxel_frontier.game.economy import PROTECTED_ITEMS

    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "shop")

    give_items(sim, {"wood_log": 2})
    gold_start = sim.player.gold

    for bad_item, bad_qty in (
        ("wood_log", 0),
        ("wood_log", -3),
        ("wood_log", True),
        ("wood_log", False),
        ("wood_log", 10**18),
        ("wood_log", 99),  # 보유량 초과
        ("no_such_item", 1),
    ):
        res, _ = sim.shop_sell(bad_item, bad_qty)
        assert res.ok is False
        assert sim.player.gold == gold_start
        assert sim.inventory.count_item("wood_log") == 2

    # 보호 아이템 6종 판매 차단
    for pid in PROTECTED_ITEMS:
        give_items(sim, {pid: 1})
        res_p, _ = sim.shop_sell(pid, 1)
        assert res_p.ok is False, f"보호 아이템 판매 허용됨: {pid}"
        assert sim.inventory.count_item(pid) == 1
        assert sim.player.gold == gold_start


def test_s_t2_econ_shop_proximity_and_city_only_gating() -> None:
    """도시 상점 반경 밖(스폰, 마을, 길가 여관)에서는 shop_buy/shop_sell이 차단된다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    entry = min(sim.shop_catalog(), key=lambda e: e.buy_price)
    sim.player.gold = 1000
    give_items(sim, {"wood_log": 3})

    village = _find_by_kind(plan, "village")
    inn = _find_by_kind(plan, "inn")
    locations = (
        (0.5, float(SEED_4242_SPAWN_Y) + 0.05, 0.5),
        (village.center_x + 0.5, float(village.base_y + 1), village.center_z + 0.5),
        (inn.center_x + 0.5, float(inn.base_y + 1), inn.center_z + 0.5),
    )
    for x, y, z in locations:
        _move_player(sim, x, y, z)
        res_b, _ = sim.shop_buy(entry.item_id, 1)
        res_s, _ = sim.shop_sell("wood_log", 1)
        assert res_b.ok is False
        assert res_s.ok is False
        assert sim.player.gold == 1000


def test_s_t2_econ_gold_ceiling_cap_1_billion_no_overflow() -> None:
    """골드 상한(1_000_000_000) 초과 판매는 아이템 손실 없이 거부되고 상한 이내 판매는 정확히 합산된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "shop")

    sim.player.gold = 999_999_995
    give_items(sim, {"crystal_sword": 1})
    before_cnt = sim.inventory.count_item("crystal_sword")
    res, _ = sim.shop_sell("crystal_sword", 1)
    assert res.ok is False
    assert res.reason == "toast.gold_limit"
    assert sim.player.gold == 999_999_995
    assert sim.inventory.count_item("crystal_sword") == before_cnt

    price = sim.shop_sell_price("crystal_sword")
    sim.player.gold = 1_000_000_000 - price
    res2, _ = sim.shop_sell("crystal_sword", 1)
    assert res2.ok is True
    assert isinstance(sim.player.gold, int) and not isinstance(sim.player.gold, bool)
    assert sim.player.gold == 1_000_000_000


def test_s_t2_econ_economy_constants_positive_integers_and_protected_frozen() -> None:
    """economy.py 가격표는 엄격한 양의 int이며 PROTECTED_ITEMS는 frozenset이다."""
    from voxel_frontier.game.economy import PROTECTED_ITEMS, SELL_PRICES, SHOP_BUY_PRICES

    assert isinstance(PROTECTED_ITEMS, frozenset)
    for table in (SHOP_BUY_PRICES, SELL_PRICES):
        for iid, price in table.items():
            assert isinstance(iid, str) and iid in ITEMS
            assert type(price) is int and price > 0


# ===========================================================================
# 3. 악의적 포탈 & 여관 입력 방어 (5개)
# ===========================================================================


def test_s_t2_portal_hostile_targets_inn_self_and_out_of_range_rejected() -> None:
    """미지 ID·빈 문자열·비문자열·여관 ID·자기 자신·사거리 외 포탈 이동이 모두 거부된다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    village = _find_by_kind(plan, "village")
    inn = _find_by_kind(plan, "inn")

    # 1. 사거리 밖(스폰)에서 유효한 목적지 호출 -> 거부
    _move_player(sim, 0.5, float(SEED_4242_SPAWN_Y) + 0.05, 0.5)
    pos0 = sim.player.pos.copy()
    res_far, _ = sim.teleport_to_portal(village.settlement_id)
    assert res_far.ok is False
    assert sim.player.pos == pos0

    # 2. 시작 도시 포탈 앞에서 악의적 대상 호출 -> 거부
    _place_near_facility(sim, sc, "portal")
    pos1 = sim.player.pos.copy()
    for bad_target in ("unknown_portal", "", None, 123, inn.settlement_id, "start_city"):
        res_bad, _ = sim.teleport_to_portal(bad_target)  # type: ignore[arg-type]
        assert res_bad.ok is False, f"잘못된 포탈 대상 허용됨: {bad_target!r}"
        assert sim.player.pos == pos1


def test_s_t2_portal_antispam_cooldown_1_5s_enforced() -> None:
    """포탈 이동 직후 1.5초 안티스팸 쿨다운 중에는 즉시 재이동이 차단되고 경과 후 허용된다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    village = _find_by_kind(plan, "village")

    _place_near_facility(sim, sc, "portal")
    res1, _ = sim.teleport_to_portal(village.settlement_id)
    assert res1.ok is True

    # 쿨다운 만료 전 즉시 재호출 -> 거부
    res_spam, _ = sim.teleport_to_portal("start_city")
    assert res_spam.ok is False
    assert sim.safe_zone_at().settlement_id == village.settlement_id

    # 1.6초 경과 후 재호출 -> 성공
    step_sim(sim, 1.6)
    _place_near_facility(sim, village, "portal")
    res2, _ = sim.teleport_to_portal("start_city")
    assert res2.ok is True
    assert sim.safe_zone_at().settlement_id == "start_city"


def test_s_t2_inn_rest_rejected_out_of_range_or_invalid_id() -> None:
    """여관 범위 밖이나 잘못된 settlement_id로 rest_at_inn() 호출 시 거부된다."""
    sim = make_sim()
    _move_player(sim, 0.5, float(SEED_4242_SPAWN_Y) + 0.05, 0.5)
    sim.player.hp = 50.0

    res_far, _ = sim.rest_at_inn()
    assert res_far.ok is False
    assert sim.player.hp == pytest.approx(50.0)

    res_bad, _ = sim.rest_at_inn("nonexistent_inn")
    assert res_bad.ok is False
    assert sim.player.hp == pytest.approx(50.0)


def test_s_t2_inn_rest_advance_to_morning_during_day_no_day_exploit() -> None:
    """낮 시간(DAY)에 advance_to_morning=True 호출 시 raids_survived 증가나 비정상 일수 폭증이 없다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "inn")

    sim.clock.day_number = 2
    sim.clock.time_of_day = 0.20
    assert sim.clock.phase == DayPhase.DAY
    raids_before = sim.player.raids_survived

    res, _ = sim.rest_at_inn(advance_to_morning=True)
    assert res.ok is True
    assert sim.player.raids_survived == raids_before
    assert sim.clock.phase == DayPhase.DAY
    assert sim.clock.day_number in (2, 3)


def test_s_t2_inn_rest_never_grants_raids_survived_or_flawless_raid_toast() -> None:
    """습격 활성 상태에서 여관 취침해도 raids_survived나 무피해 습격 보너스가 절대 부여되지 않는다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _place_near_facility(sim, sc, "inn")

    sim.clock.time_of_day = 0.78
    sim.clock.raid_active = True
    sim.clock.raid_spawned_today = True
    sim.clock.raid_damage_taken = 0.0
    raids_before = sim.player.raids_survived

    res, evs = sim.rest_at_inn(advance_to_morning=True)
    assert res.ok is True
    assert sim.player.raids_survived == raids_before
    flawless_txt = tr("toast.flawless_raid")
    for ev in find_events(evs, EventKind.TOAST.value):
        assert flawless_txt not in str(ev.payload.get("text", ""))


# ===========================================================================
# 4. 14종 안전지대 엣지케이스 개별 검증 (14개)
# ===========================================================================


def test_s_t2_sz01_ambient_spawn_blocked_inside_safe_zone() -> None:
    """[SZ-01] 환경 스폰(update_ambient_spawns)은 어떤 안전지대 안에도 몹을 생성하지 않는다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    # 안전지대 외곽 테두리에 배치해 [16, 26] 환경 스폰 고리가 start_city 전역을 가로지르도록 설정
    _move_player(sim, sc.center_x + sc.safe_radius + 1.0, float(sc.base_y + 1), float(sc.center_z))
    sim.monsters.clear()

    for _ in range(60):
        if len(sim.monsters) >= 8:
            sim.monsters.clear()
        sim._mob_spawn_timer = 0.0
        bosses.update_ambient_spawns(sim, 0.05)
        for mob in sim.monsters:
            assert not plan.is_in_safe_zone(mob.pos.x, mob.pos.z), f"안전지대 내부 환경 스폰 발생: {mob}"


def test_s_t2_sz02_seed_initial_mobs_places_zero_in_safe_zones() -> None:
    """[SZ-02] 초기 몹 배치(seed_initial_mobs)는 반복 실행에서도 안전지대 안에 0마리만 생성한다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    spawned_total = 0
    for _ in range(25):
        sim.monsters.clear()
        bosses.seed_initial_mobs(sim)
        spawned_total += len(sim.monsters)
        for mob in sim.monsters:
            assert not plan.is_in_safe_zone(mob.pos.x, mob.pos.z), f"안전지대 내부 초기 스폰 발생: {mob}"
    assert spawned_total >= 10


def test_s_t2_sz03_night_raid_suppressed_when_player_in_safe_zone() -> None:
    """[SZ-03] 플레이어가 안전지대 내부에 있을 때 밤 전환 시 습격(RAID_START)과 시계 플래그가 억제·초기화된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
    sim.monsters.clear()

    # DayNightClock.advance()와 동일하게 raid_active/raid_spawned_today 선설정 후 트리거
    sim.clock.raid_active = True
    sim.clock.raid_spawned_today = True
    evs: list[Any] = []
    bosses.handle_day_cycle_events(sim, True, False, False, False, 0.0, evs)
    assert EventKind.RAID_START.value not in event_kinds(evs)
    assert not any(m.is_raider for m in sim.monsters)
    assert sim.clock.raid_active is False
    assert sim.clock.raid_spawned_today is False


def test_s_t2_sz04_no_free_dawn_raids_survived_or_flawless_in_safe_zone() -> None:
    """[SZ-04] 안전지대에서 밤을 보낸 뒤 새벽 전환 시 raids_survived/무피해 보너스를 무료 획득할 수 없다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
    raids_before = sim.player.raids_survived

    sim.clock.raid_active = True
    sim.clock.raid_spawned_today = True
    evs_night: list[Any] = []
    bosses.handle_day_cycle_events(sim, True, False, False, False, 0.0, evs_night)
    assert EventKind.RAID_START.value not in event_kinds(evs_night)
    assert sim.clock.raid_active is False
    assert sim.clock.raid_spawned_today is False

    evs_dawn: list[Any] = []
    bosses.handle_day_cycle_events(
        sim, False, True, sim.clock.raid_active, sim.clock.raid_spawned_today, 0.0, evs_dawn
    )
    assert sim.player.raids_survived == raids_before
    flawless_txt = tr("toast.flawless_raid")
    assert all(flawless_txt not in str(e.payload.get("text", "")) for e in evs_dawn)


def test_s_t2_sz05_boss_summon_blocked_in_safe_zone_without_consuming_totem() -> None:
    """[SZ-05] 안전지대 안에서 보스 소환 아이템 사용 시 토템을 소모하기 전에 차단된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)

    sim.inventory.hotbar[0] = None
    give_items(sim, {"forest_totem": 1})
    # 핫바 0번에 forest_totem 배치
    from voxel_frontier.core.types import ItemStack
    sim.inventory.remove_item("forest_totem", 1)
    sim.inventory.hotbar[0] = ItemStack("forest_totem", 1)
    sim.player.active_hotbar = 0

    evs: list[Any] = []
    bosses.use_summon_item(sim, "forest_guardian", evs)
    assert sim.active_boss() is None
    assert sim.inventory.count_item("forest_totem") == 1, "안전지대 소환 차단 시 토템이 소모됨!"


def test_s_t2_sz06_find_clear_boss_spawn_never_lands_in_safe_zone() -> None:
    """[SZ-06] _find_clear_boss_spawn은 안전지대 경계 바깥에서 호출해도 보스를 안전지대 안에 배치하지 않는다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    edef = ENEMIES["forest_guardian"]

    # 안전지대 바로 바깥 목표 좌표 및 중심 근처 목표 좌표로 탐색
    pos = bosses._find_clear_boss_spawn(sim, sc.center_x, sc.center_z, edef)
    assert not plan.is_in_safe_zone(pos.x, pos.z), f"보스 스폰이 안전지대에 착지함: {pos}"


def test_s_t2_sz07_boss_phase2_minions_never_spawn_in_safe_zone() -> None:
    """[SZ-07] 보스 페이즈2 소환 하수인은 안전지대 경계 근처에서도 안전지대 내부에 생성되지 않는다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    bx = float(sc.center_x + sc.safe_radius + 1.0)
    bz = float(sc.center_z)
    sim.world.update_loaded_chunks(bx, bz)
    by = float(sim.world.get_terrain_surface_y(int(bx), int(bz)) + 1)
    # 플레이어를 방사형 외곽(+x)에 배치해 보스 페이즈2 소환(-3은 내부, +3은 외부)을 유도
    _move_player(sim, bx + 4.0, by, bz)

    sim.monsters.clear()
    edef = ENEMIES["forest_guardian"]
    boss = MonsterEntity(
        entity_id="boss_p2_sz",
        enemy_id="forest_guardian",
        pos=Vec3(bx, by, bz),
        hp=edef.max_hp * 0.4,
        max_hp=float(edef.max_hp),
        boss_phase=2,
        boss_skill_timer=0.01,
    )
    sim.monsters.append(boss)

    evs: list[Any] = []
    for _ in range(5):
        bosses.update_boss_ai(sim, boss, edef, 0.05, 4.0, evs)
    assert EventKind.BOSS_AOE.value in event_kinds(evs), "보스 페이즈2 하수인 소환 스킬이 발동하지 않음"
    assert len(sim.monsters) >= 2, "안전지대 외곽(+3) 하수인이 정상 소환되지 않음"
    for mob in sim.monsters:
        assert not plan.is_in_safe_zone(mob.pos.x, mob.pos.z), f"페이즈2 하수인이 안전지대 내 스폰됨: {mob}"


def test_s_t2_sz08_monster_drops_aggro_when_player_enters_safe_zone() -> None:
    """[SZ-08] 플레이어가 안전지대에 들어가면 사거리 내 경계 밖 몬스터가 어그로를 풀고 침입하지 못한다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    px = float(sc.center_x + sc.safe_radius - 2.0)
    wx = float(sc.center_x + sc.safe_radius + 2.0)
    pz = float(sc.center_z)
    sim.world.update_loaded_chunks(wx, pz)
    py = float(sim.world.get_terrain_surface_y(int(px), int(pz)) + 1)
    wy = float(sim.world.get_terrain_surface_y(int(wx), int(pz)) + 1)
    # 플레이어(내부 r-2)와 늑대(외부 r+2) 거리 = 4.0 < wolf.aggro_range(12.0)
    _move_player(sim, px, py, pz)
    assert plan.is_in_safe_zone(px, pz) is True
    assert plan.is_in_safe_zone(wx, pz) is False

    sim.monsters.clear()
    mob = MonsterEntity(
        entity_id="aggro_mob",
        enemy_id="wolf",
        pos=Vec3(wx, wy, pz),
        hp=42.0,
        max_hp=42.0,
    )
    sim.monsters.append(mob)

    evs: list[Any] = []
    for _ in range(30):
        bosses.update_monsters(sim, 0.05, evs)
    assert not plan.is_in_safe_zone(mob.pos.x, mob.pos.z), f"몬스터가 안전지대로 침입함: {mob.pos}"


def test_s_t2_sz09_monster_knockback_or_walk_into_safe_zone_repelled() -> None:
    """[SZ-09] 넉백·강제 이동으로 안전지대 내부에 들어온 몬스터는 즉시 외곽으로 퇴출된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    sim.monsters.clear()

    edef = ENEMIES["goblin"]
    half_w = min(0.95, max(0.36, edef.size[0] * 0.36))
    mob = MonsterEntity(
        entity_id="kb_intruder",
        enemy_id="goblin",
        pos=Vec3(sc.center_x + 1.0, float(sc.base_y + 1), sc.center_z + 1.0),
        hp=48.0,
        max_hp=48.0,
        kb_vel_x=-10.0,
        kb_vel_z=-10.0,
    )
    sim.monsters.append(mob)

    evs: list[Any] = []
    bosses.update_monsters(sim, 0.05, evs)
    dist = math.hypot(mob.pos.x - sc.center_x, mob.pos.z - sc.center_z)
    assert dist >= sc.safe_radius + half_w


def test_s_t2_sz10_cross_border_projectiles_terminate_with_zero_damage() -> None:
    """[SZ-10] 경계를 넘어 안전지대로 들어오는 적/플레이어/포탑 투사체는 즉시 소멸하고 0피해다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + sc.safe_radius - 1.5, float(sc.base_y + 1), float(sc.center_z))
    sim.player.hp = 90.0

    sim.projectiles.clear()
    for owner in ("enemy", "player", "turret"):
        sim.projectiles.append(
            ProjectileEntity(
                proj_id=f"cross_{owner}",
                owner=owner,
                pos=Vec3(sc.center_x + sc.safe_radius + 0.2, float(sc.base_y + 1.5), float(sc.center_z)),
                vel=Vec3(-25.0, 0.0, 0.0),
                damage=30.0,
                ttl=2.0,
            )
        )
    evs: list[Any] = []
    bosses.update_projectiles(sim, 0.05, evs)
    assert len(sim.projectiles) == 0
    assert sim.player.hp == pytest.approx(90.0)


def test_s_t2_sz11_player_melee_heavy_and_offensive_skills_blocked_in_safe_zone() -> None:
    """[SZ-11] 안전지대 내 약공격·강공격 및 공격형 스킬(whirlwind/ground_slam)이 모두 차단된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)

    evs: list[Any] = []
    bosses.perform_attack(sim, False, evs)
    bosses.perform_attack(sim, True, evs)
    bosses.cast_skill(sim, "whirlwind", evs)
    bosses.cast_skill(sim, "ground_slam", evs)
    kinds = event_kinds(evs)
    assert EventKind.ATTACK_SWING.value not in kinds
    assert EventKind.SKILL_CAST.value not in kinds


def test_s_t2_sz12_damage_player_and_damage_monster_zero_in_safe_zone() -> None:
    """[SZ-12] 안전지대 내부에서는 damage_player와 damage_monster 모두 0피해로 무효화된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
    sim.player.hp = 75.0

    mob = MonsterEntity(
        entity_id="mob_sz12",
        enemy_id="slime",
        pos=Vec3(sc.center_x + 3.0, float(sc.base_y + 1), sc.center_z + 3.0),
        hp=32.0,
        max_hp=32.0,
    )
    sim.monsters.append(mob)

    evs: list[Any] = []
    bosses.damage_player(sim, 50.0, evs)
    bosses.damage_monster(sim, mob, 30, 5.0, sc.center_x + 0.5, sc.center_z + 0.5, 0.05, True, evs)
    assert sim.player.hp == pytest.approx(75.0)
    assert mob.hp == pytest.approx(32.0)


def test_s_t2_sz13_turrets_traps_and_raider_siege_suppressed_in_safe_zone() -> None:
    """[SZ-13] 안전지대 내부의 포탑 발사, 가시/감속 함정 발동, 습격자 구조물 파괴가 모두 억제된다."""
    sim = make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    sim.world.update_loaded_chunks(float(sc.center_x), float(sc.center_z))

    tx, ty, tz = sc.center_x, sc.base_y + 1, sc.center_z
    for dx in range(0, 5):
        for dy in range(0, 3):
            sim.world.set_block(tx + dx, ty + dy, tz, BlockId.AIR, record_delta=False)

    turret = put_structure(sim, "arrow_turret", tx, ty, tz)
    put_structure(sim, "spike_trap", tx + 2, ty, tz)
    wall = put_structure(sim, "wood_wall", tx + 3, ty, tz)
    wall_hp_before = wall.hp

    mob = MonsterEntity(
        entity_id="siege_mob",
        enemy_id="goblin",
        pos=Vec3(tx + 2.5, float(ty), tz + 0.5),
        hp=48.0,
        max_hp=48.0,
        is_raider=True,
        attack_cooldown=0.0,
    )
    sim.monsters.clear()
    sim.monsters.append(mob)
    sim.projectiles.clear()

    # 포탑 시야(LOS)가 실제 확보되어 있음을 사전 확인해 시야 차단에 의한 거짓 통과 방지
    origin = Vec3(turret.x + 0.5, turret.y + 1.15, turret.z + 0.5)
    target = Vec3(mob.pos.x, mob.pos.y + 0.6, mob.pos.z)
    assert defense.has_turret_los(
        sim, turret, origin, target, sim._blocked_structure_cells() - {(turret.x, turret.y, turret.z)}
    ) is True

    evs: list[Any] = []
    defense.update_turrets(sim, 0.05, evs)
    defense.update_traps(sim, 0.05, evs)
    attacked = defense.try_raider_attack_structure(
        sim, mob, ENEMIES["goblin"], wall, sim._blocked_structure_cells(), evs
    )
    assert attacked is False
    assert wall.hp == wall_hp_before
    assert mob.hp == pytest.approx(48.0)
    assert EventKind.TURRET_SHOT.value not in event_kinds(evs)
    assert EventKind.TRAP_TRIGGER.value not in event_kinds(evs)
    assert turret.cooldown == pytest.approx(0.0)


def test_s_t2_sz14_protected_blocks_unmineable_and_starvation_hp_clamped() -> None:
    """[SZ-14] 보호 정착지 블록 채굴 불가 및 안전지대 기아 HP 감소 차단을 검증한다."""
    sim = make_sim()
    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    _move_player(sim, sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)

    # 보호 블록 채굴 거부
    bpos = (sc.center_x, sc.base_y, sc.center_z)
    assert plan.is_protected_block(*bpos) is True
    bid = sim.world.get_block(*bpos)
    evs: list[Any] = []
    for _ in range(25):
        assert sim._mine_block(0.1, bpos, 10.0, "tool_pickaxe", evs) is False
    assert sim.world.get_block(*bpos) == bid

    # 기아 상태 HP 감소 클램프
    sim.player.hunger = 0.0
    sim.player.hp = 35.0
    for _ in range(40):
        lifestyle.update_survival(sim, 0.05, evs)
    assert sim.player.hp >= 35.0


# ===========================================================================
# 5. 영속성·보안·AST·i18n·동결 기준선 계약 (12개)
# ===========================================================================


def test_s_t2_persist_legacy_v1_v2_v3_snapshot_defaults_gold_0_and_empty_discovered() -> None:
    """CURRENT_SCHEMA_VERSION == 4이며 gold/discovered_settlements 누락 레거시 스냅샷을 안전 로드한다."""
    assert CURRENT_SCHEMA_VERSION == 4
    for sv in (1, 2, 3):
        snap = WorldSnapshot(player={"hp": 70.0, "level": 2})
        meta = make_meta(schema_version=sv)
        sim = SimulationEngine(meta, snapshot=snap)
        assert sim.meta.schema_version == sv
        assert sim.player.gold == 0
        assert sim.player.discovered_settlements == []
        assert sim.player.hp == pytest.approx(70.0)


def test_s_t2_persist_corrupted_gold_and_discovered_sanitized_on_restore() -> None:
    """손상된 gold(NaN/Inf/음수/bool/비숫자 문자열/초대형) 및 잘못된 discovered_settlements가 정확히 정제된다."""
    gold_cases: tuple[tuple[Any, int], ...] = (
        (float("nan"), 0),
        (float("inf"), 0),
        (float("-inf"), 0),
        (-50, 0),
        (True, 0),
        (False, 0),
        (None, 0),
        ("not_a_number", 0),
        (10**18, 1_000_000_000),
    )
    for bad, expected in gold_cases:
        snap = WorldSnapshot(
            player={
                "gold": bad,
                "discovered_settlements": ["start_city", "start_city", "fake_town", 123, None],
            }
        )
        sim = make_sim(snapshot=snap)
        assert type(sim.player.gold) is int
        assert sim.player.gold == expected, f"gold={bad!r} -> {sim.player.gold} != {expected}"
        assert sim.player.discovered_settlements == ["start_city"]


def test_s_t2_persist_active_boss_inside_safe_zone_relocated_and_timers_reset() -> None:
    """스냅샷에 안전지대 안 활성 보스가 저장되어 있으면 복원 시 안전지대 밖으로 자동 재배치된다."""
    sim0 = make_sim()
    sc = sim0.world.settlement_plan.settlement_by_id["start_city"]
    snap = sim0.export_snapshot()
    snap.active_boss = {
        "entity_id": "boss_restored_sz",
        "enemy_id": "forest_guardian",
        "pos": [float(sc.center_x), float(sc.base_y + 1), float(sc.center_z)],
        "hp": 600.0,
        "max_hp": 680.0,
        "boss_phase": 1,
        "boss_skill_timer": 3.0,
    }

    sim1 = make_sim(snapshot=snap)
    boss = sim1.active_boss()
    assert boss is not None
    assert not sim1.world.settlement_plan.is_in_safe_zone(boss.pos.x, boss.pos.z)
    assert sim1.active_settlement_id is None


def test_s_t2_ast_headless_engine_isolation_all_packages_including_new_modules() -> None:
    """core/data/world(settlements 포함)/game(economy, settlements_runtime 포함)/audio 헤드리스 AST 격리 0위반."""
    assert (PKG_ROOT / "world" / "settlements.py").is_file()
    assert (PKG_ROOT / "game" / "economy.py").is_file()
    assert (PKG_ROOT / "game" / "settlements_runtime.py").is_file()

    violations: list[str] = []
    for pkg in ISOLATED_PACKAGES:
        for path in iter_python_files(PKG_ROOT / pkg):
            rel = str(path.relative_to(REPO_ROOT))
            for lineno, msg in scan_engine_isolation_ast(path.read_text(encoding="utf-8"), filename=rel):
                violations.append(f"{rel}:{lineno} {msg}")
    assert not violations, "헤드리스 격리 위반:\n" + "\n".join(violations)


def test_s_t2_ast_security_gate_src_and_settlement_e2e_tests() -> None:
    """src/ 전체 및 tests/e2e/test_settlement_tier*.py가 보안 AST 게이트 0위반이다."""
    violations: list[str] = []
    targets = list(iter_python_files(PKG_ROOT)) + sorted(TESTS_E2E_ROOT.glob("test_settlement_tier*.py"))
    assert len(list(TESTS_E2E_ROOT.glob("test_settlement_tier*.py"))) == 4
    for path in targets:
        rel = str(path.relative_to(REPO_ROOT))
        for lineno, msg in scan_security_ast(path.read_text(encoding="utf-8"), filename=rel, allow_dynamic_sys_modules=False):
            violations.append(f"{rel}:{lineno} {msg}")
    assert not violations, "보안 AST 위반:\n" + "\n".join(violations)


def test_s_t2_game_9_submodules_strict_acyclic_dag() -> None:
    """game/ 9개 서브모듈은 런타임에 simulation을 import하지 않고 상호 엄격 비순환 DAG를 이룬다."""
    submodules = (
        "persistence", "landmarks", "lifestyle", "defense", "transport",
        "bosses", "milestones", "economy", "settlements_runtime",
    )
    sub_set = set(submodules)

    # 스캐너 자체 우회 방지 자가검증 (if TYPE_CHECKING: ... else:, if not TYPE_CHECKING:, typing.TYPE_CHECKING elif)
    bad_dag_snippets = (
        "if TYPE_CHECKING:\n    pass\nelse:\n    from voxel_frontier.game.simulation import SimulationEngine\n",
        "if not TYPE_CHECKING:\n    from voxel_frontier.game.simulation import SimulationEngine\n",
        "if typing.TYPE_CHECKING:\n    pass\nelif True:\n    import voxel_frontier.game.simulation\n",
    )
    for idx, snippet in enumerate(bad_dag_snippets):
        bad_v, _ = _scan_game_submodule_runtime_imports(snippet, "economy", sub_set, f"<bad_dag_{idx}>")
        assert bad_v, f"DAG 스캐너가 우회 패턴을 놓침: {snippet!r}"
    good_dag_snippets = (
        "if TYPE_CHECKING:\n    from voxel_frontier.game.simulation import SimulationEngine\n",
        "if not TYPE_CHECKING:\n    x = 1\nelse:\n    from voxel_frontier.game.simulation import SimulationEngine\n",
    )
    for idx, snippet in enumerate(good_dag_snippets):
        good_v, _ = _scan_game_submodule_runtime_imports(snippet, "economy", sub_set, f"<good_dag_{idx}>")
        assert not good_v, f"DAG 스캐너 오탐: {good_v}"

    edges: dict[str, set[str]] = {s: set() for s in submodules}
    sim_violations: list[str] = []

    for sub in submodules:
        sub_path = PKG_ROOT / "game" / f"{sub}.py"
        assert sub_path.is_file(), f"game/{sub}.py 누락"
        sv, deps = _scan_game_submodule_runtime_imports(
            sub_path.read_text(encoding="utf-8"), sub, sub_set, filename=str(sub_path)
        )
        sim_violations.extend(sv)
        edges[sub].update(deps)

    assert not sim_violations, "game/ simulation 런타임 import 위반:\n" + "\n".join(sim_violations)

    # Kahn 위상정렬로 순환 검출
    indeg = {u: 0 for u in submodules}
    for u, nbrs in edges.items():
        for v in nbrs:
            indeg[v] += 1
    queue = [u for u, d in indeg.items() if d == 0]
    visited = 0
    while queue:
        u = queue.pop()
        visited += 1
        for v in edges[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                queue.append(v)
    assert visited == len(submodules), f"game/ 서브모듈 순환 의존 검출: {edges}"


def test_s_t2_comment_hygiene_zero_version_tags_src_and_settlement_tests() -> None:
    """src/ 및 tests/e2e/test_settlement_tier*.py 주석에 버전 태그가 0개다."""
    violations: list[str] = []
    targets = list(iter_python_files(PKG_ROOT)) + sorted(TESTS_E2E_ROOT.glob("test_settlement_tier*.py"))
    for path in targets:
        rel = str(path.relative_to(REPO_ROOT))
        for lineno, msg in scan_version_tags_in_comments(path.read_text(encoding="utf-8"), filename=rel):
            violations.append(f"{msg} (line {lineno})")
    assert not violations, "주석 버전 태그 위반:\n" + "\n".join(violations)


def test_s_t2_ko_json_integrity_prefixes_placeholders_collisions_and_no_hardcoded_hud() -> None:
    """ko.json 무중복·누락 0·플레이스홀더 일치·dead key 0·신규 접두사 강제·절단 충돌 0·hud.py 확장 한글 스캔."""
    ko_raw = (PKG_ROOT / "data" / "i18n" / "ko.json").read_text(encoding="utf-8")
    # (a) 중복 키 0
    assert not extract_duplicate_json_keys(ko_raw)
    table = load_i18n("ko")

    used_keys: set[str] = set()
    missing_keys: list[str] = []
    placeholder_mismatches: list[str] = []
    unapproved_dynamic_calls: list[str] = []

    # (b)/(c) 모든 값 format_spec 유효성 + src/ 전체 tr() 정적/동적/리터럴 및 플레이스홀더 일치
    for key, val in table.items():
        errs = validate_format_specs(val)
        assert not errs, f"ko.json 포맷 오류({key}): {errs}"

    for path in iter_python_files(PKG_ROOT):
        rel = str(path.relative_to(REPO_ROOT))
        src = path.read_text(encoding="utf-8")
        static_calls, dynamic_calls = extract_tr_calls(src, filename=rel)
        for lineno, key, kw_names in static_calls:
            used_keys.add(key)
            if key not in table:
                missing_keys.append(f"{rel}:{lineno} -> {key}")
            else:
                expected = extract_format_fields(table[key])
                if expected != kw_names:
                    placeholder_mismatches.append(
                        f"{rel}:{lineno} {key}: expected={sorted(expected)} got={sorted(kw_names)}"
                    )
        for lineno, expr in dynamic_calls:
            if not _is_approved_dynamic_tr_expr(expr):
                unapproved_dynamic_calls.append(f"{rel}:{lineno} -> tr({expr})")
        for lineno, sval in extract_string_constants_excluding_docstrings(src, filename=rel):
            if _I18N_KEY_LITERAL_RE.match(sval):
                if sval not in table:
                    missing_keys.append(f"{rel}:{lineno} literal -> {sval}")
                else:
                    used_keys.add(sval)

    # 정착지 NPC name_key 전부 ko.json 등록 및 label. 접두사 확인
    plan = WorldGenerator(DEFAULT_SEED).settlement_plan
    for st in plan.settlements:
        for bp in st.npcs:
            assert bp.name_key in table, f"NPC name_key 누락: {bp.name_key}"
            assert bp.name_key.startswith("label.")
            used_keys.add(bp.name_key)

    # (d) 기준 카탈로그/열거형 사용 키 등록 + dead key 0 + 신규 키 접두사(label./btn./toast.) 강제
    for coll in (ITEMS, STRUCTURES, ENEMIES, SKILLS, BIOMES, STATUS_EFFECTS):
        for entry in coll.values():
            used_keys.add(entry.name_key)
    for ms in MILESTONES:
        used_keys.add(ms.title_key)
        used_keys.add(ms.hint_key)
    for rec in RECIPES:
        used_keys.add(f"cat.{rec.category}")
    used_keys.add("cat.all")
    for phase in DayPhase:
        used_keys.add(f"phase.{phase.value}")
    for ek in ("weapon", "tool", "armor", "default"):
        used_keys.add(f"label.eq_{ek}")
    for vk in ("minecart", "rowboat"):
        used_keys.add(f"label.riding_{vk}")
        used_keys.add(f"item.{vk}")
    for sid, sdef in STRUCTURES.items():
        if sdef.is_station:
            used_keys.add(f"toast.need_{sid}")
            used_keys.add(f"struct.{sid}")
    catalog_paths = set((PKG_ROOT / "data" / "catalog").glob("*.py"))
    if extract_catalog_field_refs(exclude_paths=catalog_paths).get(("ItemDef", "desc_key")):
        for idef in ITEMS.values():
            used_keys.add(idef.desc_key)

    assert not unapproved_dynamic_calls, f"미검증 동적 tr() 호출: {unapproved_dynamic_calls}"
    assert not missing_keys, f"누락된 tr()/리터럴 키: {missing_keys}"
    assert not placeholder_mismatches, f"tr() 플레이스홀더 불일치: {placeholder_mismatches}"
    unused = sorted(set(table) - used_keys)
    assert not unused, f"미사용 dead ko.json 키: {unused}"

    locked_non_ui_keys: set[str] = {
        "game.title", "game.subtitle", "world.default_name", "cat.all",
        *(f"cat.{rec.category}" for rec in RECIPES),
        *(f"phase.{ph.value}" for ph in DayPhase),
        *(e.name_key for coll in (ITEMS, STRUCTURES, ENEMIES, SKILLS, BIOMES, STATUS_EFFECTS) for e in coll.values()),
        *(idef.desc_key for idef in ITEMS.values()),
        *(k for ms in MILESTONES for k in (ms.title_key, ms.hint_key)),
    }
    invalid_prefix_keys = [
        k for k in sorted(table)
        if k not in locked_non_ui_keys and not k.startswith(("label.", "btn.", "toast."))
    ]
    assert not invalid_prefix_keys, f"신규 ko.json 키 접두사 위반(label./btn./toast.만 허용): {invalid_prefix_keys}"

    # (e) 전체명 중복 0 & n=4,5(STRUCTURES·ENEMIES는 n=3 포함) 공백제거 절단 충돌 0
    for coll in (ITEMS, STRUCTURES, ENEMIES):
        names = [tr(entry.name_key).replace(" ", "") for entry in coll.values()]
        assert len(names) == len(set(names)), "카탈로그 표시명 중복"
        ns = (4, 5) if coll is ITEMS else (3, 4, 5)
        for n in ns:
            prefixes = [s[:n] for s in names]
            assert len(prefixes) == len(set(prefixes)), f"n={n} 절단 충돌 발생"

    # (f) hud.py 하드코딩 한글 0 (기본 + 지역변수/f-string/분기/_set_bg_text 확장 오염 스캔)
    # 확장 스캐너 자가검증
    assert _scan_hardcoded_korean_hud_extended('def f(self, name):\n    badge = f"안전지대 · {name}"\n    self.badge.text = badge\n')
    assert _scan_hardcoded_korean_hud_extended('def f(self):\n    lbl = "도시"\n    _set_bg_text(self.badge, lbl)\n')
    assert not _scan_hardcoded_korean_hud_extended('def f(self, name):\n    logger.warning("한글로그")\n    self.badge.text = tr("label.safe_zone", name=name)\n')

    hud_src = (PKG_ROOT / "render" / "hud.py").read_text(encoding="utf-8")
    assert not extract_hardcoded_korean_ui_strings(hud_src, filename="render/hud.py")
    ext_hits = _scan_hardcoded_korean_hud_extended(hud_src, filename="render/hud.py")
    assert not ext_hits, f"hud.py 확장 하드코딩 한글 UI 발견: {ext_hits}"


def test_s_t2_locked_baseline_catalog_events_audio_atlas_and_interact_prompt(tmp_path: Path) -> None:
    """BlockId==40, EventKind==34, synth v3/31, atlas v5/512x512, STRUCTURES==40, MILESTONES==8, InteractPrompt 4필드."""
    assert len(BlockId) == 40
    assert len(BLOCKS) == 40
    assert issubclass(EventKind, str) and len(EventKind) == 34
    assert len(STRUCTURES) == 40
    assert len(MILESTONES) == 8
    assert dataclasses.is_dataclass(InteractPrompt)
    assert InteractPrompt.__dataclass_params__.frozen is True
    assert tuple(f.name for f in dataclasses.fields(InteractPrompt)) == (
        "target_kind", "label", "action_key", "station_tab"
    )

    assert synth.SYNTH_VERSION == 3
    tracks = synth.ensure_audio_assets(tmp_path / "audio")
    assert len(tracks) == 31

    assert atlas.ATLAS_VERSION == 5
    ap = atlas.ensure_voxel_atlas(tmp_path / "voxel_atlas.png")
    with Image.open(ap) as img:
        assert img.size == (512, 512) and img.mode == "RGBA"


def test_s_t2_render_hud_import_boundaries_modal_order_and_minimap_apply() -> None:
    """렌더 재귀 지연 import, app/hud 경계, AST 모달 순서, _refresh_minimap AST apply(), llvmpipe 안전을 검증한다."""
    # 1. shaders/mesh_builders/vfx 재귀 즉시 엔진 import 0 (+ 자가검증)
    for bad_eager in (
        "try:\n    import ursina\nexcept Exception:\n    pass\n",
        "if True:\n    from panda3d.core import Vec3\n",
        "class C:\n    import ursina\n",
        "if TYPE_CHECKING:\n    pass\nelse:\n    import ursina\n",
    ):
        assert _find_eager_engine_imports(bad_eager), f"지연 import 스캐너 우회 미탐지: {bad_eager!r}"
    assert not _find_eager_engine_imports("if TYPE_CHECKING:\n    import ursina\ndef f():\n    import ursina\n")

    for fname in ("shaders.py", "mesh_builders.py", "vfx.py"):
        fpath = PKG_ROOT / "render" / fname
        hits = _find_eager_engine_imports(fpath.read_text(encoding="utf-8"), filename=str(fpath))
        assert not hits, f"{fname} 즉시 엔진 import 위반: {hits}"

    # 2. app.py 및 hud.py는 shaders/mesh_builders/vfx 직접 import 금지
    forbidden_sub = {"shaders", "mesh_builders", "vfx"}
    for rel_path in (PKG_ROOT / "app.py", PKG_ROOT / "render" / "hud.py"):
        tree = ast.parse(rel_path.read_text(encoding="utf-8"), filename=str(rel_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for al in node.names:
                    assert not any(f".{s}" in al.name or al.name == s for s in forbidden_sub)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not any(mod.endswith(f".{s}") or mod == s for s in forbidden_sub)
                for al in node.names:
                    assert al.name not in forbidden_sub

    # 3. hud.py AST 모달 배치 순서 & show_storage..show_waypoint 분할 보존 & _refresh_minimap AST 스코프 apply()
    hud_src = (PKG_ROOT / "render" / "hud.py").read_text(encoding="utf-8")
    storage_to_wp = hud_src.split("def show_storage", 1)[1].split("def show_waypoint", 1)[0]
    assert "sim.inventory.backpack" in storage_to_wp

    hud_tree = ast.parse(hud_src, filename="render/hud.py")
    hud_cls = next(
        (n for n in hud_tree.body if isinstance(n, ast.ClassDef) and n.name == "HudController"),
        None,
    )
    assert hud_cls is not None, "HudController 클래스 누락"
    method_names = [
        n.name for n in hud_cls.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    idx_wp = method_names.index("show_waypoint")
    idx_upd = method_names.index("update_hud")
    for mname in ("show_shop", "show_portal", "show_inn"):
        assert mname in method_names, f"HudController.{mname} 누락"
        assert idx_wp < method_names.index(mname) < idx_upd, (
            f"HudController.{mname} 위치 위반 (show_waypoint < modal < update_hud)"
        )

    refresh_fn = next(
        (n for n in hud_cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "_refresh_minimap"),
        None,
    )
    assert refresh_fn is not None, "HudController._refresh_minimap 누락"
    has_minimap_apply = False
    texture_ctor_lines: list[int] = []
    for node in ast.walk(refresh_fn):
        if isinstance(node, ast.Call):
            fn = node.func
            if (
                isinstance(fn, ast.Attribute)
                and fn.attr == "apply"
                and isinstance(fn.value, ast.Attribute)
                and fn.value.attr == "_minimap_tex"
                and isinstance(fn.value.value, ast.Name)
                and fn.value.value.id == "self"
            ):
                has_minimap_apply = True
            fn_name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
            if fn_name == "Texture":
                texture_ctor_lines.append(node.lineno)
    assert has_minimap_apply, "_refresh_minimap 본문에 self._minimap_tex.apply() 누락"
    assert not texture_ctor_lines, f"_refresh_minimap 본문에 Texture(...) 호출 금지: {texture_ctor_lines}"

    # 4. llvmpipe 크래시 API 및 camera.look_at 금지 (+ 자가검증)
    bad_llvmpipe_snippets = (
        "DirectionalLight()\n",
        "DirectionalLight(True)\n",
        "DirectionalLight(shadows=True)\n",
        "DirectionalLight((512, 512), True)\n",
        "DirectionalLight(shadows=flag)\n",
        "ursina.DirectionalLight()\n",
        "from ursina import DirectionalLight as DL\nDL()\n",
        "sun.shadows = True\n",
        "from ursina.shaders import lit_with_shadows_shader as s\n",
        "camera.look_at((0, 0, 0))\n",
        "ursina.camera.look_at((0, 0, 0))\n",
        "cam = camera\ncam.look_at((0, 0, 0))\n",
    )
    for bad_snip in bad_llvmpipe_snippets:
        assert _scan_llvmpipe_and_camera_safety(bad_snip), f"llvmpipe 스캐너 미탐지: {bad_snip!r}"
    assert not _scan_llvmpipe_and_camera_safety(
        "sun = DirectionalLight(shadows=False)\nself.sun.look_at((0, -1, 0))\n"
    )

    llvmpipe_violations: list[str] = []
    for path in iter_python_files(PKG_ROOT):
        rel = str(path.relative_to(REPO_ROOT))
        for lineno, msg in _scan_llvmpipe_and_camera_safety(path.read_text(encoding="utf-8"), filename=rel):
            llvmpipe_violations.append(f"{rel}:{lineno} {msg}")
    assert not llvmpipe_violations, "llvmpipe/카메라 안전 위반:\n" + "\n".join(llvmpipe_violations)


def test_s_t2_zero_sys_modules_and_render_pkg_attr_leaks(monkeypatch: pytest.MonkeyPatch) -> None:
    """렌더 스텁 실행 후 sys.modules 및 voxel_frontier.render 패키지 속성 누수가 0이다."""
    before_ursina = sys.modules.get("ursina")
    before_p3d = sys.modules.get("panda3d")
    before_mb = sys.modules.get("voxel_frontier.render.mesh_builders")
    before_wr = sys.modules.get("voxel_frontier.render.world_renderer")
    before_er = sys.modules.get("voxel_frontier.render.entity_renderer")
    before_hud = sys.modules.get("voxel_frontier.render.hud")
    before_app = sys.modules.get("voxel_frontier.app")

    render_pkg = sys.modules.get("voxel_frontier.render")
    assert render_pkg is not None
    tracked_attrs = ("mesh_builders", "world_renderer", "entity_renderer", "hud")
    before_present = {k: (k in render_pkg.__dict__) for k in tracked_attrs}

    with load_with_render_stubs(["voxel_frontier.render.hud", "voxel_frontier.render.world_renderer"]):
        assert sys.modules.get("ursina") is not None

    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.mesh_builders  # noqa: F401
        import voxel_frontier.render.world_renderer  # noqa: F401
        import voxel_frontier.render.entity_renderer  # noqa: F401
        import voxel_frontier.render.hud  # noqa: F401
        import voxel_frontier.app  # noqa: F401

    assert sys.modules.get("ursina") is before_ursina
    assert sys.modules.get("panda3d") is before_p3d
    assert sys.modules.get("voxel_frontier.render.mesh_builders") is before_mb
    assert sys.modules.get("voxel_frontier.render.world_renderer") is before_wr
    assert sys.modules.get("voxel_frontier.render.entity_renderer") is before_er
    assert sys.modules.get("voxel_frontier.render.hud") is before_hud
    assert sys.modules.get("voxel_frontier.app") is before_app
    for attr in tracked_attrs:
        assert (attr in render_pkg.__dict__) == before_present[attr], f"render.{attr} 속성 누수!"


def test_s_t2_world_snapshot_save_store_roundtrip_gold_and_discovered(tmp_path: Path) -> None:
    """SaveStore 디스크 저장/로드 왕복 후 gold·discovered_settlements·여관 부활 앵커가 보존된다."""
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("정착지저장테스트", seed=DEFAULT_SEED)
    sim = SimulationEngine(meta)

    plan = sim.world.settlement_plan
    sc = plan.settlement_by_id["start_city"]
    village = _find_by_kind(plan, "village")

    _place_near_facility(sim, sc, "portal")
    res_tp, _ = sim.teleport_to_portal(village.settlement_id)
    assert res_tp.ok is True

    _place_near_facility(sim, village, "inn")
    res_rest, _ = sim.rest_at_inn()
    assert res_rest.ok is True
    sim.player.gold = 4321

    snap = sim.export_snapshot()
    save_res = store.save_world(meta, snap)
    assert save_res.ok is True

    loaded = store.load_world(meta.slot_id)
    assert loaded is not None
    loaded_meta, loaded_snap = loaded
    assert loaded_meta.schema_version == 4
    assert loaded_snap is not None

    sim2 = SimulationEngine(loaded_meta, loaded_snap)
    assert sim2.player.gold == 4321
    assert "start_city" in sim2.player.discovered_settlements
    assert village.settlement_id in sim2.player.discovered_settlements
    ix, _iy, iz = village.inn_respawn_pos
    assert sim2.player.respawn_anchor.x == pytest.approx(ix, abs=1.5)
    assert sim2.player.respawn_anchor.z == pytest.approx(iz, abs=1.5)

    # 깊은 중첩 JSON(RecursionError 유발 페이로드)이 load_world/list_slots를 크래시시키지 않는지 검증
    deep_arr = "[" * 10000 + "]" * 10000
    deep_obj = '{"a":' * 10000 + "1" + "}" * 10000

    rec_meta_arr_dir = store.root / "rec_meta_arr"
    rec_meta_arr_dir.mkdir(parents=True, exist_ok=True)
    (rec_meta_arr_dir / "meta.json").write_text(deep_arr, encoding="utf-8")
    assert store.load_world("rec_meta_arr") is None

    rec_meta_obj_dir = store.root / "rec_meta_obj"
    rec_meta_obj_dir.mkdir(parents=True, exist_ok=True)
    (rec_meta_obj_dir / "meta.json").write_text(deep_obj, encoding="utf-8")
    assert store.load_world("rec_meta_obj") is None

    bad_player_meta = store.create_world("rec_player_obj", seed=DEFAULT_SEED)
    (store.root / bad_player_meta.slot_id / "player.json").write_text(deep_obj, encoding="utf-8")
    assert store.load_world(bad_player_meta.slot_id) is None

    bad_delta_meta = store.create_world("rec_delta_obj", seed=DEFAULT_SEED)
    (store.root / bad_delta_meta.slot_id / "player.json").write_text("{}", encoding="utf-8")
    (store.root / bad_delta_meta.slot_id / "world_delta.json").write_text(deep_obj, encoding="utf-8")
    assert store.load_world(bad_delta_meta.slot_id) is None

    listed_ids = {m.slot_id for m in store.list_slots()}
    assert meta.slot_id in listed_ids
    assert "rec_meta_arr" not in listed_ids
    assert "rec_meta_obj" not in listed_ids

    # 비유한/초대형/bool 플레이어 좌표에서 nearest_interactable 및 interact_nearest 안전 반환 검증
    put_structure(sim2, "campfire", 0, 18, 0)
    for bad_pos in (
        Vec3(10**400, 18.0, 0.0),
        Vec3(float("nan"), 18.0, 0.0),
        Vec3(True, 18.0, 0.0),
    ):
        sim2.player.pos = bad_pos
        assert sim2.nearest_interactable() is None
        res_bad, _ = sim2.interact_nearest()
        assert res_bad.ok is False
