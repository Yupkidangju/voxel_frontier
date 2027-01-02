"""Regression tests for Track 1-4 UI/UX, water shader/atlas/mesher, combat VFX, boss visibility, audio, and status effects."""

from __future__ import annotations

import ast
import json
import math
import re
import struct
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from voxel_frontier.audio import synth
from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.types import BlockId, GameMode, Vec3, WorldMeta
from voxel_frontier.data.catalog import ENEMIES, ITEMS, SKILLS, STATUS_EFFECTS, STRUCTURES
from voxel_frontier.data.catalog.i18n import load_i18n, tr
from voxel_frontier.game import bosses, combat
from voxel_frontier.game.entities import MonsterEntity
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.mesher import (
    WATER_OPEN_ALPHA,
    WATER_SHORE_CORNER_ALPHA,
    WATER_SHORE_EDGE_ALPHA,
    build_chunk_mesh,
)

from e2e._render_fakes import FakeButton, FakeEntity, FakeText, load_with_render_stubs

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src" / "voxel_frontier"
KO_JSON_PATH = SRC_ROOT / "data" / "i18n" / "ko.json"
HUD_PATH = SRC_ROOT / "render" / "hud.py"


def _make_sim() -> SimulationEngine:
    meta = WorldMeta(
        schema_version=1,
        slot_id="s0",
        world_name="테스트월드",
        seed=4242,
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
        day_number=1,
        time_of_day=0.25,
        play_seconds=10.0,
    )
    sim = SimulationEngine(meta)
    sim.mode = GameMode.PLAYING
    return sim


def _make_hud(hud_mod: Any) -> Any:
    noop = lambda *_a, **_k: None
    return hud_mod.HudController(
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
        on_upgrade_gear=noop,
        on_toggle_mute=noop,
        on_unequip=noop,
        on_deposit_all=noop,
        on_sfx_volume=noop,
        on_bgm_volume=noop,
        on_toggle_fullscreen=noop,
        on_toggle_fps=noop,
        on_use_skill=noop,
        on_graphics_quality=noop,
        on_shop_buy=noop,
        on_shop_sell=noop,
        on_portal_travel=noop,
        on_inn_rest=noop,
        on_sort_backpack=noop,
        on_consolidate_backpack=noop,
        on_equip_skill=noop,
        on_unequip_skill=noop,
        on_open_skills=noop,
    )


def _all_descendants(root: Any) -> list[Any]:
    out: list[Any] = []
    stack = list(getattr(root, "children", ()))
    while stack:
        cur = stack.pop()
        out.append(cur)
        stack.extend(getattr(cur, "children", ()))
    return out


# ---------------------------------------------------------------------------
# Track 1 — ko.json terminology, disambiguation, compact hint, new keys
# ---------------------------------------------------------------------------


def test_t1_ko_json_terminology_disambiguation_and_new_keys() -> None:
    raw = KO_JSON_PATH.read_text(encoding="utf-8")
    ko = json.loads(raw)
    assert len(ko) == 1282
    assert len(load_i18n("ko")) == 1282

    banned_substrings = ("벽정", "창공", "빙철", "흑요석석", "기력", "스태미나을", "스태미나과")
    bare_obsidian_re = re.compile(r"흑요(?!석)")
    for key, val in ko.items():
        for bad in banned_substrings:
            assert bad not in val, f"Deprecated term {bad!r} found in {key}: {val!r}"
        assert bare_obsidian_re.search(val) is None, f"Bare '흑요' found in {key}: {val!r}"

    assert ko["item.crystal_sword"] == "수정 검"
    assert "대검" not in ko["desc.crystal_sword"]
    assert ko["item.crystal_greatsword"] == "수정 대검"

    hint = ko["label.controls_hint"]
    assert len(hint) <= 80, f"controls_hint too long: {len(hint)}"
    assert "K" in hint and "X" in hint
    assert ko["label.keybinds_body"].strip()

    assert "{name}" in ko["toast.boss_phase3"]
    assert ko["toast.boss_phase3"].format(name="보스").strip()
    assert "{dmg}" in ko["label.crit_hit"]
    assert ko["label.crit_hit"].format(dmg=123).strip() == "123!"

    for cname, catalog in (("ITEMS", ITEMS), ("STRUCTURES", STRUCTURES), ("ENEMIES", ENEMIES)):
        full_names = [ko[entry.name_key].replace(" ", "") for entry in catalog.values()]
        assert len(full_names) == len(set(full_names)), f"{cname} full-name collision"
        ns = (4, 5) if cname == "ITEMS" else (3, 4, 5)
        for n in ns:
            shorts = [nm[:n] for nm in full_names]
            assert len(shorts) == len(set(shorts)), f"{cname} n={n} collision"


# ---------------------------------------------------------------------------
# Track 2 — Modal isolation, backdrop, font floor, crafting density, skill bar
# ---------------------------------------------------------------------------


def test_t2_all_12_modals_dim_backdrop_and_play_root_isolation() -> None:
    hud_tree = ast.parse(HUD_PATH.read_text(encoding="utf-8"))
    begin_fn = next(
        n for n in ast.walk(hud_tree)
        if isinstance(n, ast.FunctionDef) and n.name == "_begin_modal"
    )
    has_box_collider_entity = any(
        isinstance(c, ast.Call)
        and isinstance(c.func, ast.Name) and c.func.id == "Entity"
        and any(kw.arg == "collider" and isinstance(kw.value, ast.Constant) and kw.value.value == "box" for kw in c.keywords)
        for c in ast.walk(begin_fn)
    )
    assert has_box_collider_entity, "_begin_modal must construct Entity(..., collider='box')"

    with load_with_render_stubs(["voxel_frontier.render.hud"]) as (mods, _env):
        hud_mod = mods["voxel_frontier.render.hud"]
        hud = _make_hud(hud_mod)
        sim = _make_sim()

        modal_calls = [
            ("show_inventory", lambda: hud.show_inventory(sim)),
            ("show_storage", lambda: hud.show_storage(sim)),
            ("show_shop", lambda: hud.show_shop(sim)),
            ("show_portal", lambda: hud.show_portal(sim)),
            ("show_inn", lambda: hud.show_inn(sim)),
            ("show_waypoint", lambda: hud.show_waypoint(sim)),
            ("show_skills", lambda: hud.show_skills(sim)),
            ("toggle_milestones", lambda: hud.toggle_milestones(sim)),
            ("show_victory_modal", lambda: hud.show_victory_modal(sim)),
            ("show_paused", lambda: hud.show_paused()),
            ("show_dead", lambda: hud.show_dead(sim)),
            ("_show_keybinds_overlay", lambda: hud._show_keybinds_overlay()),
        ]
        assert len(modal_calls) == 12

        for name, opener in modal_calls:
            hud.play_root.enabled = True
            opener()
            assert hud.play_root.enabled is False, f"{name} did not hide play_root"
            dim_candidates = []
            for c in hud.modal_root.children:
                if (
                    type(c) is FakeEntity
                    and not isinstance(c, FakeButton)
                    and getattr(c, "model", None) == "quad"
                ):
                    sc = getattr(c, "scale", None)
                    sx = sc[0] if isinstance(sc, (tuple, list)) else getattr(sc, "x", 0.0)
                    sy = sc[1] if isinstance(sc, (tuple, list)) else getattr(sc, "y", 0.0)
                    if sx >= 1.8 and sy >= 1.0:
                        dim_candidates.append(c)
            assert dim_candidates, f"{name} missing Entity dim backdrop quad"
            if name == "toggle_milestones":
                hud.toggle_milestones(sim)
                assert hud.play_root.enabled is True, "toggle_milestones close did not restore play_root"

        # clear_transient_state must leave play_root.enabled untouched in both states
        hud.play_root.enabled = False
        hud.clear_transient_state()
        assert hud.play_root.enabled is False
        hud.play_root.enabled = True
        hud.clear_transient_state()
        assert hud.play_root.enabled is True


def test_t2_hud_font_floor_craft_density_skill_bar_controls_and_short_name() -> None:
    hud_src = HUD_PATH.read_text(encoding="utf-8")
    tree = ast.parse(hud_src)

    tiny_hits: list[tuple[int, str, float]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg in ("scale", "text_size") and isinstance(kw.value, ast.Constant):
                    if isinstance(kw.value.value, (int, float)) and not isinstance(kw.value.value, bool):
                        if float(kw.value.value) < 0.52:
                            tiny_hits.append((node.lineno, kw.arg, float(kw.value.value)))
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Attribute) and tgt.attr in ("scale", "text_size"):
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, (int, float)) and not isinstance(node.value.value, bool):
                        if float(node.value.value) < 0.52:
                            tiny_hits.append((node.lineno, tgt.attr, float(node.value.value)))
    assert not tiny_hits, f"Found scalar scale/text_size < 0.52 in hud.py: {tiny_hits}"

    # _short_name restricted strictly to its definition + _format_recipe_header + _slot_visual
    allowed_callers = {"_format_recipe_header", "_slot_visual"}
    def_count = 0
    bad_calls: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            if node.name == "_short_name":
                def_count += 1
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "_short_name":
                    if node.name not in allowed_callers:
                        bad_calls.append((node.name, sub.lineno))
    assert def_count == 1
    assert not bad_calls, f"Unexpected _short_name callers: {bad_calls}"

    with load_with_render_stubs(["voxel_frontier.render.ui_theme", "voxel_frontier.render.hud"]) as (mods, _env):
        ui_theme = mods["voxel_frontier.render.ui_theme"]
        assert ui_theme.SKILL_READY_BG != ui_theme.SKILL_CD_BG
        assert ui_theme.SKILL_READY_BORDER != ui_theme.SKILL_CD_BORDER
        assert ui_theme.SKILL_CD_TEXT is not None

        hud_mod = mods["voxel_frontier.render.hud"]
        assert hud_mod._CRAFT_PER_PAGE == 8

        hud = _make_hud(hud_mod)
        assert len(hud._skill_btn_borders) == 4
        hint_text = tr("label.controls_hint")
        hint_nodes = [
            c for c in _all_descendants(hud.play_root)
            if isinstance(c, FakeText) and c.text == hint_text
        ]
        assert hint_nodes and all(
            float(n.scale.x if hasattr(n.scale, "x") else n.scale) >= 0.58
            for n in hint_nodes
        )


# ---------------------------------------------------------------------------
# Track 3 — Water shaders (GLSL 130), dual-phase periodic wrap, atlas v5, mesher
# ---------------------------------------------------------------------------


def _fract(x: float) -> float:
    return x - math.floor(x)


def _vf_hash21(px: float, py: float) -> float:
    x = _fract(px * 0.1031)
    y = _fract(py * 0.1030)
    d = x * (y + 33.33) + y * (x + 33.33)
    x += d
    y += d
    return _fract((x + y) * x)


def _vf_vnoise(px: float, py: float) -> float:
    ix, iy = math.floor(px), math.floor(py)
    fx, fy = px - ix, py - iy
    ux = fx * fx * (3.0 - 2.0 * fx)
    uy = fy * fy * (3.0 - 2.0 * fy)
    a = _vf_hash21(ix, iy)
    b = _vf_hash21(ix + 1.0, iy)
    c = _vf_hash21(ix, iy + 1.0)
    d = _vf_hash21(ix + 1.0, iy + 1.0)
    return (a + (b - a) * ux) + ((c + (d - c) * ux) - (a + (b - a) * ux)) * uy


def _vf_flow_noise(px: float, py: float, vx: float, vy: float, t: float, cycles: float) -> float:
    from voxel_frontier.render import shaders
    inv_period = 1.0 / shaders.SHADER_TIME_PERIOD
    phase = t * inv_period * cycles
    p0 = _fract(phase)
    p1 = _fract(phase + 0.5)
    w0 = 1.0 - abs(2.0 * p0 - 1.0)
    n0 = _vf_vnoise(px + vx * p0, py + vy * p0)
    n1 = _vf_vnoise(px + vx * p1, py + vy * p1)
    return n1 + (n0 - n1) * w0


def test_t3_water_shader_tokens_periodic_continuity_and_zero_uv_offset() -> None:
    from voxel_frontier.render import shaders
    frag = shaders.WATER_FRAGMENT_GLSL
    assert frag.startswith("#version 130\n")
    assert "vf_flow_noise" in frag
    assert "vf_hash21" in frag
    assert "sin(v_world_pos.x * 3.4 - v_world_pos.z * 2.6 + u_time * 3.0)" not in frag
    assert "texture(p3d_Texture0, v_uv)" in frag

    tex_calls = re.findall(r"texture\s*\(\s*p3d_Texture0\s*,\s*([^)]+)\)", frag)
    assert tex_calls and all(arg.strip() == "v_uv" for arg in tex_calls), f"Unexpected UV offset: {tex_calls}"

    period = shaders.SHADER_TIME_PERIOD
    max_diff = 0.0
    for wx, wz in ((0.0, 0.0), (12.3, -7.4), (55.1, 31.8)):
        for cycles in (16.0, 22.0, 28.0):
            a = _vf_flow_noise(wx, wz, 2.3, -1.7, 0.0, cycles)
            b = _vf_flow_noise(wx, wz, 2.3, -1.7, period - 1e-4, cycles)
            max_diff = max(max_diff, abs(a - b))

            t_half = period * 0.5 / cycles
            h0 = _vf_flow_noise(wx, wz, 2.3, -1.7, t_half - 1e-4, cycles)
            h1 = _vf_flow_noise(wx, wz, 2.3, -1.7, t_half + 1e-4, cycles)
            max_diff = max(max_diff, abs(h0 - h1))
    assert max_diff < 1e-3, f"Dual-phase flow noise wrap discontinuity too large: {max_diff}"


def test_t3_glsl130_offscreen_panda3d_compile() -> None:
    try:
        from direct.showbase.ShowBase import ShowBase
        from panda3d.core import CardMaker, Shader as P3DShader, loadPrcFileData
    except Exception as exc:
        pytest.skip(f"Panda3D unavailable: {exc}")

    from voxel_frontier.render import shaders
    loadPrcFileData("", "window-type offscreen")
    loadPrcFileData("", "audio-library-name null")
    loadPrcFileData("", "notify-level error")
    try:
        base = ShowBase(windowType="offscreen")
    except Exception as exc:
        pytest.skip(f"Offscreen GL context unavailable: {exc}")

    try:
        gsg = base.win.getGsg()
        if gsg is None:
            pytest.skip("No GSG created for offscreen window")
        cm = CardMaker("vf_shader_test")
        for label, vsrc, fsrc in (
            ("terrain", shaders.TERRAIN_VERTEX_GLSL, shaders.TERRAIN_FRAGMENT_GLSL),
            ("water", shaders.WATER_VERTEX_GLSL, shaders.WATER_FRAGMENT_GLSL),
        ):
            sh = P3DShader.make(P3DShader.SL_GLSL, vsrc, fsrc)
            assert sh is not None, f"{label} shader failed to parse"
            np = base.render.attachNewNode(cm.generate())
            np.setPos(0, 5, 0)
            np.setShader(sh)
            shaders.init_world_shader_inputs(np)
            base.graphicsEngine.renderFrame()
            assert sh.isPrepared(gsg.getPreparedObjects()), f"{label} shader not prepared"
            assert not sh.getErrorFlag(), f"{label} shader error flag set"
            np.removeNode()
    finally:
        base.destroy()


def test_t3_atlas_v5_water_tile_and_mesher_corner_depth_smoothing(tmp_path: Path) -> None:
    from voxel_frontier.render import atlas
    assert atlas.ATLAS_VERSION == 5
    out_path = tmp_path / "voxel_atlas.png"
    atlas.ensure_voxel_atlas(out_path)
    with Image.open(out_path) as img:
        assert img.size == (512, 512) and img.mode == "RGBA"
        assert img.info.get(atlas.ATLAS_VERSION_KEY) == "5"
        tile_idx = atlas.TILE_WATER
        gx, gy = tile_idx % atlas.GRID, tile_idx // atlas.GRID
        cell = atlas.TILE_PX * atlas.UPSCALE
        crop = img.crop((gx * cell, gy * cell, (gx + 1) * cell, (gy + 1) * cell))
        px = crop.load()
        lums: list[float] = []
        rgbs: set[tuple[int, int, int]] = set()
        for y in range(cell):
            for x in range(cell):
                r, g, b, a = px[x, y]
                assert a == 255
                rgbs.add((r, g, b))
                lums.append(0.299 * r + 0.587 * g + 0.114 * b)
        assert sum(lums) / len(lums) >= 200.0
        assert len(rgbs) >= 10

        v_edge = sum(
            abs(px[0, y][0] - px[cell - 1, y][0]) + abs(px[0, y][1] - px[cell - 1, y][1]) + abs(px[0, y][2] - px[cell - 1, y][2])
            for y in range(cell)
        ) / cell
        h_edge = sum(
            abs(px[x, 0][0] - px[x, cell - 1][0]) + abs(px[x, 0][1] - px[x, cell - 1][1]) + abs(px[x, 0][2] - px[x, cell - 1][2])
            for x in range(cell)
        ) / cell
        interior = sum(
            abs(px[x, y][0] - px[x + 1, y][0]) + abs(px[x, y][1] - px[x + 1, y][1]) + abs(px[x, y][2] - px[x + 1, y][2])
            for y in range(cell) for x in range(cell - 1)
        ) / (cell * (cell - 1))
        assert v_edge <= max(12.0, interior * 2.5)
        assert h_edge <= max(12.0, interior * 2.5)

    # Mesher corner depth smoothing + alpha/normal/winding/unloaded neighbor safety
    wm = WorldMap(seed=77)
    ch = wm.ensure_chunk(0, 0)
    ch.blocks[:] = bytes(len(ch.blocks))
    ch.set(4, 9, 4, BlockId.STONE)
    ch.set(4, 10, 4, BlockId.WATER)
    ch.set(5, 4, 4, BlockId.STONE)
    for wy in range(5, 11):
        ch.set(5, wy, 4, BlockId.WATER)
    ch.set(15, 9, 4, BlockId.STONE)
    ch.set(15, 10, 4, BlockId.WATER)

    chunks_before = set(wm.chunks.keys())
    water = build_chunk_mesh(wm, 0, 0).water
    assert set(wm.chunks.keys()) == chunks_before, "mesher force-loaded unloaded neighbor chunk"

    assert len(water.vertices) > 0
    allowed_alphas = {WATER_OPEN_ALPHA, WATER_SHORE_EDGE_ALPHA, WATER_SHORE_CORNER_ALPHA}
    top_colors_by_xz: dict[tuple[float, float], list[tuple[float, float, float]]] = {}
    for v, n, c in zip(water.vertices, water.normals, water.colors):
        assert any(abs(c[3] - aa) < 1e-5 for aa in allowed_alphas), f"Unexpected alpha {c[3]}"
        if abs(n[1] - 1.0) < 1e-4:
            top_colors_by_xz.setdefault((round(v[0], 2), round(v[2], 2)), []).append((c[0], c[1], c[2]))
        else:
            assert (abs(n[0]) == 1.0 and n[1] == 0.0 and n[2] == 0.0) or (n[0] == 0.0 and n[1] == 0.0 and abs(n[2]) == 1.0)

    shared_pts = [
        (x, z) for (x, z), cols in top_colors_by_xz.items()
        if abs(x - 5.0) < 0.05 and 4.0 <= z <= 5.0 and len(cols) >= 2
    ]
    assert shared_pts, "Expected shared top vertices between shallow and deep water"
    for pt in shared_pts:
        cols = top_colors_by_xz[pt]
        for ch_idx in range(3):
            assert max(col[ch_idx] for col in cols) - min(col[ch_idx] for col in cols) < 1e-4


# ---------------------------------------------------------------------------
# Track 4 — Skills, weapons, bosses, hit feel, audio, and 9 status effects
# ---------------------------------------------------------------------------


def test_t4_skills_15_weapons_49_bosses_16_themes_and_vfx_contracts() -> None:
    with load_with_render_stubs(["voxel_frontier.render.entity_renderer"]) as (mods, _env):
        er_mod = mods["voxel_frontier.render.entity_renderer"]
        vfx = er_mod.vfx
        assert len(SKILLS) == 15
        skill_primaries = {vfx.resolve_skill_vfx_theme(sid)[0] for sid in SKILLS}
        assert len(skill_primaries) == 15, f"Skill primary color collision: {len(skill_primaries)}/15"

        weapons = [iid for iid, idef in ITEMS.items() if getattr(idef, "weapon_class", "")]
        assert len(weapons) == 49
        assert len(vfx._WEAPON_TIER_COLORS) == 21
        matched_prefixes: set[str] = set()
        for wid in weapons:
            base_col = vfx.resolve_slash_color(wid, ITEMS[wid].weapon_class, is_heavy=False, combo_step=0)
            fin_col = vfx.resolve_slash_color(wid, ITEMS[wid].weapon_class, is_heavy=True, combo_step=2)
            assert base_col != fin_col, f"Weapon {wid} finisher color matches base color {base_col}"
            for pref, _, _ in vfx._WEAPON_TIER_COLORS:
                if wid.startswith(pref):
                    matched_prefixes.add(pref)
                    break
        assert len(matched_prefixes) == 21, f"Unmatched weapon prefixes: {len(matched_prefixes)}/21"

        boss_ids = [eid for eid, edef in ENEMIES.items() if getattr(edef, "is_boss", False)]
        assert len(boss_ids) == 16
        boss_primaries = {
            vfx.resolve_boss_vfx_theme(
                bid,
                body_color=ENEMIES[bid].body_color,
                pattern=getattr(ENEMIES[bid], "special_pattern", "") or "",
            )[0]
            for bid in boss_ids
        }
        assert len(boss_primaries) == 16, f"Boss primary color collision: {len(boss_primaries)}/16"

        er = er_mod.EntityRenderer()

        seen_ring_rgb: set[tuple[int, int, int]] = set()
        for sid in SKILLS:
            er.clear()
            er.handle_events([make_event(EventKind.SKILL_CAST, skill_id=sid, pos=[0.0, 10.0, 0.0], radius=4.5)])
            rings = [p for p in er.particles if p.kind == "ring"]
            sws = [p for p in er.particles if p.kind == "shockwave"]
            assert len(rings) == 1 and math.isclose(rings[0].target_radius, 4.5, rel_tol=1e-5)
            assert len(sws) == (1 if sid in ("whirlwind", "ground_slam") else 0)
            c = rings[0].ent.color
            seen_ring_rgb.add((round(c.r * 255), round(c.g * 255), round(c.b * 255)))
        assert len(seen_ring_rgb) == 15

        boss_ring_rgb: set[tuple[int, int, int]] = set()
        for bid in boss_ids:
            edef = ENEMIES[bid]
            er.clear()
            er.handle_events([make_event(
                EventKind.BOSS_AOE,
                enemy_id=bid,
                pos=[0.0, 10.0, 0.0],
                radius=5.0,
                color=edef.body_color,
                pattern=getattr(edef, "special_pattern", "") or "",
                phase=2,
            )])
            rings = [p for p in er.particles if p.kind == "ring"]
            sws = [p for p in er.particles if p.kind == "shockwave"]
            assert len(rings) == 1 and math.isclose(rings[0].target_radius, 5.0, rel_tol=1e-5)
            assert len(sws) == 1
            c = rings[0].ent.color
            boss_ring_rgb.add((round(c.r * 255), round(c.g * 255), round(c.b * 255)))
        assert len(boss_ring_rgb) == 16

        # Bow/staff tier tint
        er.clear()
        er.handle_events([make_event(
            EventKind.ATTACK_SWING,
            origin=[0.0, 10.0, 0.0],
            forward=[0.0, 0.0, 1.0],
            weapon_kind="weapon_bow",
            weapon_id="frost_bow",
        )])
        assert er.particles
        frost_hex = vfx.resolve_slash_color("frost_bow", "bow")
        exp_rgb = vfx._hex_to_rgb255(frost_hex)
        assert any(
            abs(p.ent.color.r * 255 - exp_rgb[0]) <= 2
            and abs(p.ent.color.g * 255 - exp_rgb[1]) <= 2
            and abs(p.ent.color.b * 255 - exp_rgb[2]) <= 2
            for p in er.particles
        )

        # Crit floating text uses label.crit_hit
        er.clear()
        er.handle_events([make_event(
            EventKind.HIT,
            pos=[1.0, 10.0, 1.0],
            damage=77,
            is_crit=True,
            killed=False,
            combo_step=1,
            is_heavy=False,
            enemy_id="slime",
        )])
        assert any(ft.ent.text == tr("label.crit_hit", dmg=77) for ft in er.float_texts)

        # Boss telegraph 3-tuple + separate _telegraph_beacons cleanup
        sim = _make_sim()
        boss_mob = MonsterEntity(
            entity_id="b1",
            enemy_id="ancient_rune_sentinel",
            pos=Vec3(2.0, 16.0, 2.0),
            hp=100.0,
            max_hp=500.0,
            tier="rare_boss",
            boss_phase=3,
            telegraph_timer=0.8,
            telegraph_radius=4.0,
        )
        sim.monsters = [boss_mob]
        er.clear()
        er.sync(sim, 0.05, None, None)
        assert "b1" in er._telegraph_nodes
        t_node = er._telegraph_nodes["b1"]
        assert isinstance(t_node, tuple) and len(t_node) == 3
        assert t_node[0].position.y >= 16.05
        assert "b1" in er._telegraph_beacons
        sim.monsters.clear()
        er.sync(sim, 0.05, None, None)
        assert "b1" not in er._telegraph_nodes
        assert "b1" not in er._telegraph_beacons


def test_t4_boss_phase3_toast_hit_feel_events_and_audio(tmp_path: Path) -> None:
    assert len(EventKind) == 34
    assert combat.COMBO_HIT_STOP[0] < combat.COMBO_HIT_STOP[1] < combat.COMBO_HIT_STOP[2]
    assert combat.COMBO_HIT_STOP[2] >= 0.07

    # Boss phase 3 toast via real bosses.update_boss_ai
    sim = _make_sim()
    sim.player.pos = Vec3(100.0, 16.0, 100.0)
    boss_id = next(
        eid for eid, edef in ENEMIES.items()
        if getattr(edef, "tier", "") == "rare_boss" and getattr(edef, "phase", 0) >= 3
    )
    edef = ENEMIES[boss_id]
    mob = MonsterEntity(
        entity_id="rb3",
        enemy_id=boss_id,
        pos=Vec3(102.0, 16.0, 100.0),
        hp=100.0,
        max_hp=500.0,
        tier="rare_boss",
        boss_phase=2,
        boss_skill_timer=0.0,
    )
    events: list[Any] = []
    bosses.update_boss_ai(sim, mob, edef, 0.016, 2.0, events)
    assert mob.boss_phase == 3
    expected_p3 = tr("toast.boss_phase3", name=tr(edef.name_key))
    assert any(ev.kind == EventKind.TOAST and ev.payload.get("text") == expected_p3 for ev in events)
    assert any(ev.kind == EventKind.BOSS_AOE and ev.payload.get("phase") == 3 for ev in events)

    boss_src = (SRC_ROOT / "game" / "bosses.py").read_text(encoding="utf-8")
    assert "killed=" in boss_src and "combo_step=" in boss_src and "is_heavy=" in boss_src

    # Synth v3, 31 tracks, valid/non-clipping WAVs with distinct spectra
    assert synth.SYNTH_VERSION == 3
    tracks = synth.ensure_audio_assets(tmp_path / "audio")
    assert len(tracks) == 31
    assert "boss_slam" in tracks and "crit_hit" in tracks

    def _wav_stats(path: Path) -> tuple[float, float]:
        with wave.open(str(path), "rb") as wf:
            assert wf.getnchannels() == 1 and wf.getsampwidth() == 2
            raw = wf.readframes(wf.getnframes())
        samples = struct.unpack(f"<{len(raw) // 2}h", raw)
        peak = max(abs(s) for s in samples) / 32768.0
        zcr = sum(1 for i in range(1, len(samples)) if (samples[i - 1] < 0) != (samples[i] < 0)) / max(1, len(samples))
        return peak, zcr

    slam_peak, slam_zcr = _wav_stats(tracks["boss_slam"])
    horn_peak, horn_zcr = _wav_stats(tracks["raid_horn"])
    crit_peak, crit_zcr = _wav_stats(tracks["crit_hit"])
    hit_peak, hit_zcr = _wav_stats(tracks["hit"])
    assert 0.1 < slam_peak < 0.99 and 0.1 < crit_peak < 0.99
    assert slam_zcr < horn_zcr, f"Expected boss_slam ({slam_zcr:.4f}) darker than raid_horn ({horn_zcr:.4f})"
    assert abs(crit_zcr - hit_zcr) > 0.005 or crit_peak > hit_peak

    # app.py constants and SFX routing
    with load_with_render_stubs(["voxel_frontier.app"]) as (mods, _env):
        app_mod = mods["voxel_frontier.app"]
        assert -2.0 <= app_mod._CAM_CRIT_FOV_PUNCH <= -1.0

        sfx_log: list[tuple[str, float]] = []
        app = object.__new__(app_mod.VoxelFrontierApp)
        app.sim = sim
        app.audio = SimpleNamespace(play=lambda name, volume_scale=1.0: sfx_log.append((name, volume_scale)))
        app.hud = SimpleNamespace(show_toast=lambda *_a, **_k: None, flash_hurt=lambda: None)
        app.entities = None
        app.world_renderer = None
        app._hit_stop = 0.0
        app._shake_timer = 0.0
        app._shake_amp = 0.0
        app._fov_kick = 0.0
        app._spatial_volume_scale = lambda *_a, **_k: 1.0
        app._resolve_event_dist = lambda *_a, **_k: (True, 1.0)
        app._extract_event_shake_dir = lambda *_a, **_k: (1.0, 0.0)
        app._trigger_shake = lambda *_a, **_k: None

        app._dispatch_events([
            make_event(EventKind.BOSS_AOE, pos=[100.0, 16.0, 100.0], radius=4.0),
            make_event(EventKind.DUSK_WARNING),
            make_event(EventKind.HIT, pos=[100.0, 16.0, 100.0], damage=50, is_crit=True, killed=True, combo_step=2),
        ])
        names = [n for n, _ in sfx_log]
        assert "boss_slam" in names
        assert "raid_horn" in names
        assert "crit_hit" in names
        assert app._fov_kick <= app_mod._CAM_CRIT_FOV_PUNCH


def test_t4_status_effects_9_tint_priority_hostile_guard_and_particle_headroom() -> None:
    assert len(STATUS_EFFECTS) == 9
    with load_with_render_stubs(["voxel_frontier.render.entity_renderer"]) as (mods, _env):
        er_mod = mods["voxel_frontier.render.entity_renderer"]
        er = er_mod.EntityRenderer()
        sim = _make_sim()

        def _make_mob(status_effects: Any, *, hurt_flash: float = 0.0, slow_timer: float = 0.0) -> MonsterEntity:
            return MonsterEntity(
                entity_id="m1",
                enemy_id="slime",
                pos=Vec3(2.0, 16.0, 2.0),
                hp=50.0,
                max_hp=50.0,
                hurt_flash=hurt_flash,
                slow_timer=slow_timer,
                status_effects=status_effects,
            )

        sim.monsters = [_make_mob({})]
        er.sync(sim, 0.05, None, None)
        base_col = er.mob_nodes["m1"]._body.color
        base_rgb = (base_col.r, base_col.g, base_col.b)

        for sid in STATUS_EFFECTS:
            er._status_vfx_timers.clear()
            entry = {"remaining": 3.0, "stacks": 1, "power": 25.0}
            sim.monsters = [_make_mob({str(sid): entry})]
            er.sync(sim, 0.5, None, None)
            c = er.mob_nodes["m1"]._body.color
            assert (c.r, c.g, c.b) != base_rgb, f"Status {sid} did not tint"

        sim.monsters = [_make_mob({"burn": {"remaining": 3.0}, "freeze": {"remaining": 3.0}}, hurt_flash=0.2)]
        er.sync(sim, 0.05, None, None)
        wc = er.mob_nodes["m1"]._body.color
        assert wc.r == pytest.approx(1.0) and wc.g == pytest.approx(1.0) and wc.b == pytest.approx(1.0)

        sim.monsters = [_make_mob({"burn": {"remaining": 3.0}, "chill": {"remaining": 3.0}}, slow_timer=1.0)]
        er.sync(sim, 0.05, None, None)
        cc = er.mob_nodes["m1"]._body.color
        assert cc.b > cc.r

        for bad_se in (None, "burn", 123, {"burn": "bad"}, {"burn": {"remaining": float("nan")}}):
            hmob = _make_mob({})
            hmob.status_effects = bad_se
            sim.monsters = [hmob]
            er.sync(sim, 0.05, None, None)

        er.clear()
        filler_count = er_mod.MAX_PARTICLES - 12
        for _ in range(filler_count):
            er.particles.append(er_mod.vfx.Particle(FakeEntity(), 0.0, 0.0, 0.0, 10.0, (255, 255, 255), kind="spark"))
        sim.monsters = [_make_mob({"burn": {"remaining": 3.0}, "poison": {"remaining": 3.0}})]
        er.sync(sim, 1.0, None, None)
        assert len(er.particles) == filler_count

        er._status_vfx_timers["m1"] = 0.5
        sim.monsters.clear()
        er.sync(sim, 0.05, None, None)
        assert "m1" not in er._status_vfx_timers
