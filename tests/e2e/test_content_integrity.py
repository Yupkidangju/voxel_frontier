"""콘텐츠 무결성, 자원 보존, 이벤트 커버리지, 번역(i18n) 및 오디오 팔레트 검증 스위트.

TEST_INFRA.md §5.5의 정적·데이터 무결성 요구사항을 엄격히 검사한다.
"""

from __future__ import annotations

from fractions import Fraction
import math
from pathlib import Path
import re
import tempfile

from voxel_frontier.audio import synth
from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import DayPhase
from voxel_frontier.data.catalog import (
    BIOMES,
    BLOCKS,
    CROPS,
    ENEMIES,
    FISHING_LOOT_TABLE,
    ITEMS,
    MILESTONES,
    RECIPES,
    SKILLS,
    STARTER_HOTBAR,
    STATUS_EFFECTS,
    STRUCTURES,
    load_i18n,
)

from ._ast_helpers import (
    PKG_ROOT,
    REPO_ROOT,
    _const_str,
    extract_catalog_field_refs,
    extract_direct_game_event_calls,
    extract_duplicate_json_keys,
    extract_format_fields,
    extract_handled_event_kinds,
    extract_hardcoded_korean_ui_strings,
    extract_make_event_calls,
    extract_string_constants_excluding_docstrings,
    extract_tr_calls,
    iter_python_files,
    validate_format_specs,
)

# 동적 생성 소스(작물 수확, 낚시)는 정적 드랍 표에 없어도 정상이다.
_DYNAMIC_SOURCE_ITEMS = frozenset({"wheat", "raw_fish"})
_EVENT_ENUM_MAP = {m.name: m.value for m in EventKind}
_I18N_KEY_LITERAL_RE = re.compile(r"^(?:toast|label|btn|cat|phase|game|milestone)\.[a-z0-9_]+$")


def _is_approved_dynamic_tr_expr(expr: str) -> bool:
    """동적 `tr(expr)` 호출 식이 검증된 카탈로그/열거형 패턴인지 확인한다."""
    stripped = expr.strip()
    if stripped.endswith((".name_key", ".desc_key", ".title_key", ".hint_key")):
        return True
    if stripped == "res.reason" or stripped.endswith(".reason"):
        return True
    approved_prefixes = (
        "f'label.eq_{",
        'f"label.eq_{',
        "f'label.riding_{",
        'f"label.riding_{',
        "f'cat.{",
        'f"cat.{',
        "f'phase.{",
        'f"phase.{',
        "f'item.{",
        'f"item.{',
        "f'struct.{",
        'f"struct.{',
        "'struct.' +",
        '"struct." +',
        "f'toast.need_{",
        'f"toast.need_{',
    )
    return any(stripped.startswith(p) for p in approved_prefixes)


def test_ci_recipe_place_break_conservation_no_dupe_cycles() -> None:
    """모든 레시피 입력과 기대값(EV) 보너스 드랍을 포함해 임의 길이 제작→설치→파괴 증식 사이클을 차단한다."""
    # (u, v) -> (min_weight, best_ratio, label)
    best_edges: dict[tuple[str, str], tuple[float, Fraction, str]] = {}
    nodes: set[str] = set()

    def add_edge(u: str, v: str, ratio: Fraction, label: str) -> None:
        if ratio <= 0:
            return
        nodes.add(u)
        nodes.add(v)
        w = -math.log(float(ratio))
        prev = best_edges.get((u, v))
        if prev is None or w < prev[0]:
            best_edges[(u, v)] = (w, ratio, label)

    for rec in RECIPES:
        for ing_id, ing_qty in rec.ingredients:
            add_edge(ing_id, rec.output_item, Fraction(rec.output_qty, ing_qty), rec.recipe_id)

    for idef in ITEMS.values():
        if idef.place_block_id is not None:
            bdef = BLOCKS[idef.place_block_id]
            expected_drops: dict[str, Fraction] = {}
            if bdef.drop_item and bdef.drop_qty > 0:
                expected_drops[bdef.drop_item] = expected_drops.get(bdef.drop_item, Fraction(0)) + Fraction(bdef.drop_qty, 1)
            for b_id, b_qty, b_prob in bdef.bonus_drops:
                if b_qty > 0 and b_prob > 0.0:
                    ev_qty = Fraction(b_qty, 1) * Fraction(str(b_prob))
                    expected_drops[b_id] = expected_drops.get(b_id, Fraction(0)) + ev_qty
            for tgt_id, ev_ratio in expected_drops.items():
                add_edge(idef.item_id, tgt_id, ev_ratio, f"break_ev:{bdef.code}")

    # 1-간선 자기 순환 즉시 검출
    dupes: list[str] = []
    for (u, v), (_, ratio, label) in sorted(best_edges.items()):
        if u == v and ratio > 1:
            dupes.append(f"self-loop {u} --({label}, x{float(ratio):.4f})--> {v}")

    # 벨먼-포드 음수 사이클 검출 (임의 길이 사이클 1..|V| 탐지)
    node_list = sorted(nodes)
    edge_list = [(u, v, w, ratio, label) for (u, v), (w, ratio, label) in sorted(best_edges.items())]
    dist: dict[str, float] = {n: 0.0 for n in node_list}
    pred: dict[str, tuple[str, Fraction, str]] = {}

    for _ in range(max(0, len(node_list) - 1)):
        updated = False
        for u, v, w, ratio, label in edge_list:
            if dist[u] + w < dist[v] - 1e-12:
                dist[v] = dist[u] + w
                pred[v] = (u, ratio, label)
                updated = True
        if not updated:
            break

    cycle_hit: str | None = None
    for u, v, w, ratio, label in edge_list:
        if dist[u] + w < dist[v] - 1e-12:
            pred[v] = (u, ratio, label)
            cur = v
            for _ in range(len(node_list)):
                if cur in pred:
                    cur = pred[cur][0]
            start = cur
            steps: list[str] = []
            seen: set[str] = set()
            node = start
            prod = Fraction(1, 1)
            while node in pred and node not in seen:
                seen.add(node)
                pu, eratio, elabel = pred[node]
                steps.append(f"{pu} --({elabel}, x{float(eratio):.4f})--> {node}")
                prod *= eratio
                node = pu
                if node == start:
                    break
            steps.reverse()
            cycle_hit = f"{' | '.join(steps)} (ratio={float(prod):.4f})"
            break

    if cycle_hit is not None:
        dupes.append(cycle_hit)

    assert not dupes, "제작→설치→파괴 복제 사이클 발견:\n" + "\n".join(dupes)


def test_ci_item_structure_parity_and_reference_integrity() -> None:
    """구조물 17+종과 아이템이 1:1 대응하고 블록/레시피/적 드랍 참조가 모두 유효해야 한다."""
    struct_items = {
        idef.place_structure: iid
        for iid, idef in ITEMS.items()
        if idef.place_structure is not None
    }
    assert set(STRUCTURES) == set(struct_items), (
        f"구조물/아이템 불일치: extra_struct={set(STRUCTURES) - set(struct_items)}, "
        f"extra_item={set(struct_items) - set(STRUCTURES)}"
    )
    for bdef in BLOCKS.values():
        if bdef.drop_item is not None:
            assert bdef.drop_item in ITEMS, f"블록 드랍 미등록: {bdef.code} -> {bdef.drop_item}"
        for b_id, b_qty, b_prob in bdef.bonus_drops:
            assert b_id in ITEMS and b_qty > 0 and 0.0 < b_prob <= 1.0
    for rec in RECIPES:
        assert rec.output_item in ITEMS and rec.output_qty > 0
        if rec.station is not None:
            assert rec.station in STRUCTURES
        for ing_id, ing_qty in rec.ingredients:
            assert ing_id in ITEMS and ing_qty > 0
    for edef in ENEMIES.values():
        for drop_id, drop_qty, drop_prob in edef.drops:
            assert drop_id in ITEMS and drop_qty > 0 and 0.0 < drop_prob <= 1.0


def test_ci_resource_and_trophy_sinks_with_dynamic_sources() -> None:
    """모든 자원/트로피는 자기 순환이 아닌 레시피·강화·제단 등의 실제 사용처(sink)를 가져야 한다."""
    from voxel_frontier.data import catalog

    # 자기 순환 레시피(예: forest_trophy -> forest_trophy)는 유효한 sink에서 제외한다.
    recipe_inputs = {
        ing_id
        for rec in RECIPES
        for ing_id, _ in rec.ingredients
        if ing_id != rec.output_item
    }
    upgrade_inputs = {
        iid
        for tier in catalog.UPGRADE_COSTS.values()
        for iid, _ in tier
    }
    all_sinks = recipe_inputs | upgrade_inputs | catalog.PHASE1_PRELUDE_RESOURCES

    dead_resources = [
        iid
        for iid, idef in ITEMS.items()
        if idef.kind == "resource" and iid not in all_sinks
    ]
    assert not dead_resources, f"사용처 없는 resource 아이템 발견(트로피는 kind='trophy'여야 함): {dead_resources}"

    trophy_items = [iid for iid, idef in ITEMS.items() if idef.kind == "trophy"]
    assert {"forest_trophy", "mountain_trophy", "crystal_trophy"}.issubset(trophy_items)
    dead_trophies = [tid for tid in trophy_items if tid not in recipe_inputs]
    assert not dead_trophies, f"제단 레시피 sink가 없는 trophy 아이템: {dead_trophies}"

    for dyn_id in _DYNAMIC_SOURCE_ITEMS:
        assert dyn_id in ITEMS and dyn_id in all_sinks


def test_ci_all_380_items_reachable_closure() -> None:
    """IMP-F024: 380/380 전 아이템이 시작/상점/채굴/작물/낚시/드랍/유적/마일스톤/레시피 클로저로 도달 가능해야 한다."""
    from voxel_frontier.game.economy import SHOP_BUY_PRICES
    from voxel_frontier.game.landmarks import BIOME_LOOT_TABLES

    assert len(ITEMS) == 380
    reachable: set[str] = set()
    for iid, _ in STARTER_HOTBAR:
        reachable.add(iid)
    reachable.update(SHOP_BUY_PRICES.keys())
    for bdef in BLOCKS.values():
        if bdef.drop_item:
            reachable.add(bdef.drop_item)
        for bid_drop, bqty, bprob in bdef.bonus_drops:
            if bqty > 0 and bprob > 0.0:
                reachable.add(bid_drop)
    for entry in FISHING_LOOT_TABLE:
        reachable.add(entry.item_id)
    for edef in ENEMIES.values():
        for drop_id, dqty, dprob in edef.drops:
            if dqty > 0 and dprob > 0.0:
                reachable.add(drop_id)
    for loot_rows in BIOME_LOOT_TABLES.values():
        for loot_id, lqty in loot_rows:
            if lqty > 0:
                reachable.add(loot_id)
    for ms in MILESTONES:
        if ms.bonus_item and ms.bonus_qty > 0:
            reachable.add(ms.bonus_item)

    changed = True
    while changed:
        changed = False
        for cdef in CROPS.values():
            if cdef.seed_item in reachable and cdef.harvest_item not in reachable:
                reachable.add(cdef.harvest_item)
                changed = True
        for rec in RECIPES:
            if rec.output_item in reachable:
                continue
            if all(ing_id in reachable for ing_id, _ in rec.ingredients):
                reachable.add(rec.output_item)
                changed = True

    unobtainable = sorted(set(ITEMS) - reachable)
    assert not unobtainable, f"도달 불가 아이템 발견 ({len(unobtainable)}종): {unobtainable}"


def test_ci_catalog_fields_consumed_via_scoped_ast() -> None:
    """EnemyDef.biome, BiomeDef.ground_color, StructureDef.is_station/craft_category가 실제로 소비되어야 한다."""
    catalog_paths = set((PKG_ROOT / "data" / "catalog").glob("*.py"))
    refs = extract_catalog_field_refs(exclude_paths=catalog_paths)
    required_pairs = [
        ("EnemyDef", "biome"),
        ("BiomeDef", "ground_color"),
        ("StructureDef", "is_station"),
        ("StructureDef", "craft_category"),
    ]
    missing = [f"{dt}.{fld}" for dt, fld in required_pairs if not refs.get((dt, fld))]
    assert not missing, f"catalog 패키지 외부에서 미사용된 카탈로그 필드: {missing}"


def test_ci_event_kind_registration_and_handler_coverage() -> None:
    """make_event 외 직접 GameEvent 호출을 금하고 app.py·entity_renderer 처리 및 가짜 berry 제거를 검증한다."""
    valid_kinds = set(_EVENT_ENUM_MAP.values())
    emitted_kinds: set[str] = set()
    invalid_calls: list[str] = []
    direct_calls: list[str] = []
    events_file = (PKG_ROOT / "core" / "events.py").resolve()

    for path in iter_python_files(PKG_ROOT):
        rel = str(path.relative_to(REPO_ROOT))
        src = path.read_text(encoding="utf-8")
        if path.resolve() != events_file:
            for lineno, expr in extract_direct_game_event_calls(src, filename=rel):
                direct_calls.append(f"{rel}:{lineno} -> {expr}")
        for lineno, kind, _keys, kw_map in extract_make_event_calls(src, _EVENT_ENUM_MAP, filename=rel):
            if kind is None or kind not in valid_kinds:
                invalid_calls.append(f"{rel}:{lineno} -> {kind!r}")
            else:
                emitted_kinds.add(kind)
            # game/ 내부 가짜 pickup(item_id="berry") 해킹 AST 차단
            if "game" in path.relative_to(PKG_ROOT).parts and kind == "pickup":
                item_id_val = _const_str(kw_map.get("item_id"))
                assert item_id_val != "berry", f"{rel}:{lineno} 가짜 pickup(item_id='berry') 호출 발견"

    assert not direct_calls, f"core/events.py 외부 직접 GameEvent(...) 호출 금지: {direct_calls}"
    assert not invalid_calls, f"미등록/동적 make_event 호출: {invalid_calls}"

    app_src = (PKG_ROOT / "app.py").read_text(encoding="utf-8")
    app_handled = extract_handled_event_kinds(app_src, "_dispatch_events", _EVENT_ENUM_MAP, filename="app.py")
    assert "player_dead" in app_handled, "app.py._dispatch_events에서 player_dead가 누락됨"
    unhandled = sorted(emitted_kinds - app_handled)
    assert not unhandled, f"app.py._dispatch_events 미처리 이벤트: {unhandled}"

    er_src = (PKG_ROOT / "render" / "entity_renderer.py").read_text(encoding="utf-8")
    er_handled = extract_handled_event_kinds(er_src, "handle_events", _EVENT_ENUM_MAP, filename="entity_renderer.py")
    fx_required = {
        "hit",
        "attack_swing",
        "block_broken",
        "block_placed",
        "dash",
        "skill_cast",
        "level_up",
        "fishing_bite",
        "fishing_catch",
        "crop_harvest",
        "trap_trigger",
        "turret_shot",
        "boss_spawn",
        "boss_aoe",
        "boss_defeated",
        "teleport",
        "player_hurt",
        "player_dead",
        "consume",
        "milestone_completed",
    }
    er_missing = sorted(fx_required - er_handled)
    assert not er_missing, f"entity_renderer.handle_events FX 누락: {er_missing}"


def test_ci_i18n_tr_calls_placeholders_and_no_unused_or_duplicate_keys() -> None:
    """ko.json 중복 키 0개, 정확한 카탈로그/열거형 참조, 서식 검증, 미사용 키 0개를 강제한다."""
    ko_path = PKG_ROOT / "data" / "i18n" / "ko.json"
    raw = ko_path.read_text(encoding="utf-8")
    dupes = extract_duplicate_json_keys(raw)
    assert not dupes, f"ko.json 중복 키 발견: {dupes}"
    table = load_i18n("ko")

    used_keys: set[str] = set()
    missing_keys: list[str] = []
    placeholder_mismatches: list[str] = []
    format_spec_errors: list[str] = []
    unapproved_dynamic_calls: list[str] = []

    for key, tmpl in table.items():
        bad_specs = validate_format_specs(tmpl)
        if bad_specs:
            format_spec_errors.append(f"{key}: {bad_specs}")

    # 정확한 카탈로그 및 열거형 기반 사용 키 수집 (맹목적 접두사 화이트리스트 금지)
    for coll in (ITEMS, STRUCTURES, ENEMIES, SKILLS, BIOMES, STATUS_EFFECTS):
        for entry in coll.values():
            assert entry.name_key in table, f"카탈로그 name_key 누락: {entry.name_key}"
            used_keys.add(entry.name_key)
    for ms in MILESTONES:
        assert ms.title_key in table, f"마일스톤 title_key 누락: {ms.title_key}"
        assert ms.hint_key in table, f"마일스톤 hint_key 누락: {ms.hint_key}"
        used_keys.add(ms.title_key)
        used_keys.add(ms.hint_key)
    for rec in RECIPES:
        ckey = f"cat.{rec.category}"
        assert ckey in table, f"레시피 카테고리 키 누락: {ckey}"
        used_keys.add(ckey)
    assert "cat.all" in table
    used_keys.add("cat.all")
    for phase in DayPhase:
        pkey = f"phase.{phase.value}"
        assert pkey in table, f"시간대 키 누락: {pkey}"
        used_keys.add(pkey)
    for ek in ("weapon", "tool", "armor", "default"):
        ekey = f"label.eq_{ek}"
        assert ekey in table, f"장비 라벨 키 누락: {ekey}"
        used_keys.add(ekey)
    for vk in ("minecart", "rowboat"):
        for k in (f"label.riding_{vk}", f"item.{vk}"):
            assert k in table, f"탈것 키 누락: {k}"
            used_keys.add(k)
    for sid, sdef in STRUCTURES.items():
        if sdef.is_station:
            for k in (f"toast.need_{sid}", f"struct.{sid}"):
                assert k in table, f"스테이션 키 누락: {k}"
                used_keys.add(k)

    # desc.* (ItemDef.desc_key)는 실제로 catalog 패키지 외부 AST에서 소비된 경우에만 사용됨으로 인정한다.
    catalog_paths = set((PKG_ROOT / "data" / "catalog").glob("*.py"))
    refs = extract_catalog_field_refs(exclude_paths=catalog_paths)
    if refs.get(("ItemDef", "desc_key")):
        for idef in ITEMS.values():
            assert idef.desc_key in table, f"ItemDef.desc_key 누락: {idef.desc_key}"
            used_keys.add(idef.desc_key)

    # 소스 내 정적/동적 tr(...) 호출 및 독스트링 제외 키 리터럴 AST 스캔
    for path in iter_python_files(PKG_ROOT):
        rel = str(path.relative_to(REPO_ROOT))
        src = path.read_text(encoding="utf-8")
        static_calls, dynamic_calls = extract_tr_calls(src, filename=rel)
        for lineno, key, kwargs in static_calls:
            used_keys.add(key)
            if key not in table:
                missing_keys.append(f"{rel}:{lineno} -> {key}")
                continue
            expected = extract_format_fields(table[key])
            if expected != kwargs:
                placeholder_mismatches.append(f"{rel}:{lineno} {key}: expected={sorted(expected)} got={sorted(kwargs)}")
        for lineno, expr in dynamic_calls:
            if not _is_approved_dynamic_tr_expr(expr):
                unapproved_dynamic_calls.append(f"{rel}:{lineno} -> tr({expr})")
        for lineno, sval in extract_string_constants_excluding_docstrings(src, filename=rel):
            if _I18N_KEY_LITERAL_RE.match(sval):
                if sval not in table:
                    missing_keys.append(f"{rel}:{lineno} literal -> {sval}")
                else:
                    used_keys.add(sval)

    assert not format_spec_errors, f"ko.json 잘못된 format_spec: {format_spec_errors}"
    assert not unapproved_dynamic_calls, f"미검증 동적 tr() 호출: {unapproved_dynamic_calls}"
    assert not missing_keys, f"누락된 tr()/리터럴 키: {missing_keys}"
    assert not placeholder_mismatches, f"tr() 플레이스홀더 불일치: {placeholder_mismatches}"
    unused = sorted(set(table) - used_keys)
    assert not unused, f"미사용 dead ko.json 키: {unused}"


def test_ci_hud_no_hardcoded_korean_ui_strings() -> None:
    """hud.py의 UI 위젯 문자열은 tr()을 거쳐야 하며 '모험의 들판' 같은 하드코딩 한글이 없어야 한다."""
    hud_path = PKG_ROOT / "render" / "hud.py"
    src = hud_path.read_text(encoding="utf-8")
    findings = extract_hardcoded_korean_ui_strings(src, filename="render/hud.py")
    assert not findings, f"hud.py 하드코딩 한글 UI 문자열 발견: {findings}"


def test_ci_synth_track_inventory_complete() -> None:
    """audio/synth.py가 모든 SFX 및 바이옴·야간·보스 앰비언트 트랙을 등록해야 한다."""
    with tempfile.TemporaryDirectory() as td:
        tracks = synth.ensure_audio_assets(Path(td))
    expected_ambient = {
        "ambient_meadow",
        "ambient_forest",
        "ambient_mountain",
        "ambient_crystal",
        "ambient_night",
        "ambient_boss",
    }
    expected_sfx = {
        "swing", "hit", "mine", "place", "pickup", "dash", "skill", "levelup",
        "hurt", "turret_shot", "ui_click", "raid_horn",
        "eat", "dead", "error", "boss_roar", "victory", "craft", "upgrade",
        "waypoint", "fishing_bite", "harvest", "milestone",
    }
    missing = (expected_ambient | expected_sfx) - set(tracks)
    assert not missing, f"synth.py 누락 오디오 트랙: {sorted(missing)}"


def test_ci_real_world_reachability_mountain_fish_and_surface_ores() -> None:
    """META-F007: 카탈로그 자가참조를 넘어 실제 생성 월드에서 설산 어종·신규 8광석 지표 노두·눈·제로차익을 검증한다."""
    import math
    import random
    from types import SimpleNamespace

    from voxel_frontier.core.types import BiomeId, BlockId, DayPhase, SEA_LEVEL, Vec3
    from voxel_frontier.game import economy, lifestyle
    from voxel_frontier.world.chunk import WorldMap
    from voxel_frontier.world.generator import WorldGenerator

    # 1) 실제 월드 생성기 3시드에서 신규 8종 광석 지표 노출(surf > 0) 및 설산 눈 블록 존재 확인
    new_ores = (
        BlockId.TIN_ORE,
        BlockId.SILVER_ORE,
        BlockId.FROST_IRON_ORE,
        BlockId.OBSIDIAN_ORE,
        BlockId.AMBER_ORE,
        BlockId.ANCIENT_GOLD_ORE,
        BlockId.RUNE_STONE_ORE,
        BlockId.AETHER_ORE,
    )
    surf_counts = {o: 0 for o in new_ores}
    snow_cols = 0
    mtn_cols = 0
    for seed in (4242, 7, 1337):
        gen = WorldGenerator(seed)
        for cx in range(-6, 7, 2):
            for cz in range(-6, 7, 2):
                blocks, biomes, surfaces = gen.generate_chunk_data(cx, cz)
                for lz in range(16):
                    for lx in range(16):
                        ci = lz * 16 + lx
                        h = surfaces[ci]
                        if biomes[ci] == BiomeId.ROCK_SNOW_MOUNTAIN:
                            mtn_cols += 1
                        bid = blocks[(h * 16 + lz) * 16 + lx]
                        if bid == int(BlockId.SNOW):
                            snow_cols += 1
                        for ore in new_ores:
                            if bid == int(ore):
                                surf_counts[ore] += 1

    zero_ores = [ore.name for ore, cnt in surf_counts.items() if cnt <= 0]
    assert not zero_ores, f"실월드 지표 노출이 0인 신규 광석 발견: {zero_ores}"
    assert mtn_cols > 0 and (snow_cols / mtn_cols) >= 0.10, (
        f"설산 눈 블록 노출 비율 부족: {snow_cols}/{mtn_cols}"
    )

    # 2) 실제 WorldMap 5시드에서 find_nearby_water() -> select_fishing_catch() 경로로 설산 어종 2종 포획 가능 확인
    for seed in (1, 7, 13, 42, 4242):
        wm = WorldMap(seed)
        g = wm.generator
        bank_spot: tuple[int, int] | None = None
        for x in range(-180, 181, 4):
            if bank_spot is not None:
                break
            for z in range(-180, 181, 4):
                if math.hypot(x, z) < 26.0:
                    continue
                b, _, _ = g.sample_column(x, z)
                if b == BiomeId.ROCK_SNOW_MOUNTAIN:
                    for ox in range(-6, 7, 2):
                        for oz in range(-6, 7, 2):
                            _, h2, _ = g.sample_column(x + ox, z + oz)
                            if h2 < SEA_LEVEL:
                                bank_spot = (x, z)
                                break
                        if bank_spot is not None:
                            break
        assert bank_spot is not None, f"seed={seed} 설산 인접 강을 찾지 못함"
        mx, mz = bank_spot
        wm.update_loaded_chunks(mx, mz, load_radius=1, unload_radius=2)
        best_p: Vec3 | None = None
        best_d = 999.0
        for dx in range(-6, 7):
            for dz in range(-6, 7):
                cx, cz = mx + dx, mz + dz
                if wm.get_block_if_loaded(cx, SEA_LEVEL, cz) != BlockId.WATER:
                    sy = wm.get_surface_y(cx, cz)
                    if sy <= SEA_LEVEL + 10:
                        d_m = math.hypot(dx, dz)
                        if d_m < best_d:
                            best_d = d_m
                            best_p = Vec3(cx + 0.5, float(sy) + 0.05, cz + 0.5)
        assert best_p is not None
        sim_stub = SimpleNamespace(
            world=wm,
            player=SimpleNamespace(pos=best_p, fish_caught=1),
            clock=SimpleNamespace(phase=DayPhase.DAY),
            rng=random.Random(seed * 997),
        )
        wpos = lifestyle.find_nearby_water(sim_stub)
        assert wpos is not None, f"seed={seed} 설산 접경 수면 탐색 실패"
        caught = set()
        for ph in (DayPhase.DAY, DayPhase.NIGHT):
            sim_stub.clock.phase = ph
            for _ in range(80):
                caught.add(lifestyle.select_fishing_catch(sim_stub, wpos).item_id)
        assert {"glacier_salmon", "frost_cod"}.issubset(caught), (
            f"seed={seed} 설산 어종 포획 실패: {caught}"
        )

    # 3) 제로-차익거래 불변식 (hyb=0.0 및 1.0)
    economy.verify_zero_arbitrage(harvest_yield_bonus=0.0)
    economy.verify_zero_arbitrage(harvest_yield_bonus=1.0)
