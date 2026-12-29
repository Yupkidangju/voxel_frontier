"""Phase 3 100만+ 폴리곤 풀리깅 GLB 임포트 인프라 & 128×128 시각 통일 종합 검증 스위트.

대상 명세: docs/design/v0.8.0_expansion_spec.md (§5, §7)
- 기본값 불변식: src/voxel_frontier/data/models/registry.json == {"schema_version": 1, "models": {}},
  번들 .glb 0건, 기본 절차적 모델 100% 유지, --self-check models=0, voxel_frontier.spec 번들링
- tools/import_glb.py 5단계 변환 파이프라인(합성 리깅 20k+ tris -> 1,000~2,500 tris, 스킨 가중치 합 1.0,
  min_y=0/target_height/facing_yaw, 128x128 단일·2x2 멀티머티리얼 아틀라스 베이크, --verify, --remove, 보안 거부)
- render/model_loader.py & EntityRenderer 옵트인 로드, 클립 정규식 매핑, 누락 클립 보빙 폴백,
  SHA 불일치/손상/누락/심볼릭링크/경로탈출 시 절차적 모델 무손실 폴백
- 128×128 절차적 캐릭터/몬스터(40종)/NPC(5역할) 텍스처 통일 및 캐시 상한(128)
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock, patch

from PIL import Image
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

from voxel_frontier.core.types import CURRENT_SCHEMA_VERSION, ItemStack, Vec3, WorldMeta
from voxel_frontier.data.catalog import ENEMIES, ITEMS
from voxel_frontier.game.entities import MonsterEntity, NpcEntity
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render import atlas, model_loader

SRC_ROOT = _REPO_ROOT / "src" / "voxel_frontier"
TOOLS_GLB_PATH = _REPO_ROOT / "tools" / "import_glb.py"


def _load_import_glb_module():
    """tools/import_glb.py를 sys.path 오염 없이 안전 로드한다."""
    spec = importlib.util.spec_from_file_location("vf_tools_import_glb", TOOLS_GLB_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["vf_tools_import_glb"] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.modules.pop("vf_tools_import_glb", None)
    return mod


def _make_sim(seed: int = 4242) -> SimulationEngine:
    meta = WorldMeta(
        schema_version=CURRENT_SCHEMA_VERSION,
        slot_id="p3_glb",
        world_name="Phase3GLB",
        seed=seed,
        created_at="2026-12-29T00:00:00+00:00",
        updated_at="2026-12-29T00:00:00+00:00",
    )
    return SimulationEngine(meta)


# ---------------------------------------------------------------------------
# 1. 기본값 불변식(빈 registry.json, 번들 .glb 0건), 스펙, --self-check, AST 격리
# ---------------------------------------------------------------------------


def test_p3_default_empty_registry_zero_bundled_glb_spec_and_self_check(tmp_path: Path) -> None:
    models_dir = SRC_ROOT / "data" / "models"
    reg_path = models_dir / "registry.json"
    assert models_dir.is_dir() and reg_path.is_file()

    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    assert reg == {"schema_version": 1, "models": {}}

    # 배포 패키지에 실제 .glb 파일이 번들되지 않아야 함
    assert list(models_dir.rglob("*.glb")) == []

    model_loader.reset_model_loader_cache()
    count, errs = model_loader.validate_model_registry()
    assert count == 0 and errs == []
    assert model_loader.try_build_glb_rig("player", "default") is None
    assert model_loader.try_build_glb_rig("monster", "goblin_warlord") is None
    assert model_loader.try_build_glb_rig("npc", "shopkeeper") is None

    # voxel_frontier.spec가 data/models 번들 및 numpy 제외를 유지
    spec_text = (_REPO_ROOT / "voxel_frontier.spec").read_text(encoding="utf-8")
    assert "data/models" in spec_text
    assert '"numpy"' in spec_text or "'numpy'" in spec_text

    # model_loader.py 최상위 엔진/numpy import 0건 & tools/import_glb.py numpy/위험 호출 0건
    banned_engine = {"ursina", "panda3d", "direct", "numpy"}
    ml_tree = ast.parse((SRC_ROOT / "render" / "model_loader.py").read_text(encoding="utf-8"))
    for stmt in ml_tree.body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                assert alias.name.split(".")[0] not in banned_engine
        elif isinstance(stmt, ast.ImportFrom) and stmt.module:
            assert stmt.module.split(".")[0] not in banned_engine

    cli_tree = ast.parse(TOOLS_GLB_PATH.read_text(encoding="utf-8"))
    for node in ast.walk(cli_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in {"numpy", "pickle", "marshal", "shelve"}
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in {"numpy", "pickle", "marshal", "shelve"}
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"eval", "exec", "__import__"}

    # 격리 서브프로세스 --self-check가 models=0, exit 0, saves 미생성을 보장
    env = os.environ.copy()
    env["VOXEL_FRONTIER_HOME"] = str(tmp_path)
    env["PYTHONPATH"] = str(_REPO_ROOT / "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "voxel_frontier", "--self-check"],
        cwd=str(_REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0, combined
    assert "self-check OK:" in combined
    assert "models=0" in combined
    assert not (tmp_path / "saves").exists()


# ---------------------------------------------------------------------------
# 2. tools/import_glb.py 합성 리깅 GLB 5단계 변환 · 멀티머티리얼 · 보안 거부 · --remove
# ---------------------------------------------------------------------------


def test_p3_import_glb_rigged_decimation_multimat_verify_remove_and_security(tmp_path: Path) -> None:
    glb_cli = _load_import_glb_module()
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "registry.json").write_text('{"schema_version": 1, "models": {}}\n', encoding="utf-8")

    # 1) 고폴리곤(20,480 tris) 리깅 + 애니메이션 합성 GLB 생성 & CLI 변환 (--verify 포함)
    src_glb = tmp_path / "hero_hi.glb"
    glb_cli.build_synthetic_rigged_glb(
        src_glb,
        subdivisions=80,
        height=3.5,
        num_joints=4,
        tex_size=256,
        with_texture=True,
        with_animations=True,
        multi_material=False,
    )
    rc = glb_cli.main([
        "--input", str(src_glb),
        "--role", "player",
        "--id", "default",
        "--target-height", "1.75",
        "--target-tris", "1800",
        "--tex-size", "128",
        "--facing-yaw", "90",
        "--backend", "pure",
        "--verify",
        "--models-dir", str(models_dir),
    ])
    assert rc == 0

    out_dir = models_dir / "player" / "default"
    model_path = out_dir / "model.glb"
    albedo_path = out_dir / "albedo_128.png"
    manifest_path = out_dir / "manifest.json"
    assert model_path.is_file() and albedo_path.is_file() and manifest_path.is_file()

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["source_tris"] == 20480
    assert 1000 <= manifest["output_tris"] <= 2500
    assert manifest["tex_size"] == 128
    assert manifest["joints"] == 4
    assert manifest["height"] == pytest.approx(1.75, abs=0.05)
    assert manifest["target_height"] == pytest.approx(1.75, abs=1e-4)
    assert {"Idle", "Walk", "Attack"}.issubset(set(manifest["clips"]))
    assert manifest["sha256"] == hashlib.sha256(model_path.read_bytes()).hexdigest()

    # 128x128 RGBA PNG 및 출력 GLB AABB(min_y=0, height=1.75)·스킨 가중치 합 == 1.0 검증
    with Image.open(albedo_path) as img:
        assert img.format == "PNG" and img.mode == "RGBA" and img.size == (128, 128)

    out_gltf, out_bin = glb_cli.parse_glb(model_path)
    out_bufs = glb_cli._resolve_buffers(out_gltf, out_bin)
    _min_x, min_y, _min_z, _max_x, max_y, _max_z, _vcount = glb_cli._measure_glb_aabb(out_gltf, out_bufs)
    assert min_y == pytest.approx(0.0, abs=0.05)
    assert (max_y - min_y) == pytest.approx(1.75, abs=0.05)
    assert len(out_gltf.get("skins", [])) == 1
    assert len(out_gltf.get("animations", [])) == 3
    prim = out_gltf["meshes"][0]["primitives"][0]
    w_acc = prim["attributes"]["WEIGHTS_0"]
    weights, n_comp = glb_cli._read_accessor_floats(out_gltf, out_bufs, w_acc)
    assert n_comp == 4 and len(weights) > 0
    for i in range(0, len(weights), 4):
        w_sum = weights[i] + weights[i + 1] + weights[i + 2] + weights[i + 3]
        assert w_sum == pytest.approx(1.0, abs=1e-3)

    # model_loader.validate_model_registry 교차 검증
    model_loader.reset_model_loader_cache()
    cnt, v_errs = model_loader.validate_model_registry(models_dir=models_dir)
    assert cnt == 1 and v_errs == []

    # 2) 멀티머티리얼 2x2 아틀라스 + 몬스터 자동 높이 조회(goblin_warlord)
    mm_glb = tmp_path / "boss_mm.glb"
    glb_cli.build_synthetic_rigged_glb(
        mm_glb,
        subdivisions=24,
        height=4.0,
        num_joints=4,
        tex_size=128,
        with_texture=True,
        with_animations=True,
        multi_material=True,
    )
    mm_manifest = glb_cli.convert_glb(
        mm_glb,
        "monster",
        "goblin_warlord",
        target_tris=1200,
        tex_size=128,
        backend="pure",
        models_dir=models_dir,
        verify=True,
    )
    exp_h = float(ENEMIES["goblin_warlord"].size[1])
    assert mm_manifest["height"] == pytest.approx(exp_h, abs=0.05)
    assert mm_manifest["output_tris"] <= 2500
    v_info = glb_cli.verify_registered_model("monster", "goblin_warlord", models_dir=models_dir)
    assert v_info["key"] == "monster:goblin_warlord"
    assert v_info["min_y"] == pytest.approx(0.0, abs=0.05)
    assert v_info["tex_size"] == 128

    # 3) 보안 거부 검증: 잘못된 role/id, 심볼릭 링크 입력/출력, 손상 매직
    for bad_role, bad_id in (("weapon", "sword"), ("player", "../escape"), ("player", "BadUpper"), ("player", "")):
        with pytest.raises(ValueError):
            glb_cli.convert_glb(src_glb, bad_role, bad_id, models_dir=models_dir)

    sym_in = tmp_path / "sym_input.glb"
    os.symlink(src_glb, sym_in)
    with pytest.raises(ValueError):
        glb_cli.convert_glb(sym_in, "player", "sym_test", models_dir=models_dir)

    bad_magic = tmp_path / "not_glb.glb"
    bad_magic.write_bytes(b"NOPE" + b"\x00" * 64)
    with pytest.raises(ValueError):
        glb_cli.convert_glb(bad_magic, "player", "bad_magic", models_dir=models_dir)

    # 4) --remove로 등록 해제 후 빈 registry 복원 검증
    assert glb_cli.main(["--remove", "--role", "player", "--id", "default", "--models-dir", str(models_dir)]) == 0
    assert glb_cli.main(["--remove", "--role", "monster", "--id", "goblin_warlord", "--models-dir", str(models_dir)]) == 0
    assert not (models_dir / "player" / "default").exists()
    assert json.loads((models_dir / "registry.json").read_text(encoding="utf-8")) == {"schema_version": 1, "models": {}}


# ---------------------------------------------------------------------------
# 3. model_loader.py & EntityRenderer 옵트인 로드, 클립 매핑, 폴백, 손상/SHA 방어
# ---------------------------------------------------------------------------


def test_p3_model_loader_clips_opt_in_tamper_fallback_and_entity_renderer(tmp_path: Path) -> None:
    # 1) 클립 정규식 매핑 검증
    mapped = model_loader.map_animation_clips(["Idle_01", "Run_Fast", "Slash_Attack", "Hit_React", "Death_Fall"])
    assert mapped == {
        "idle": "Idle_01",
        "walk": "Run_Fast",
        "attack": "Slash_Attack",
        "hurt": "Hit_React",
        "die": "Death_Fall",
    }

    # 2) 임시 모델 등록 후 실제 panda3d-gltf/Actor 또는 안전 핸들 검증 + 변조 폴백
    glb_cli = _load_import_glb_module()
    models_dir = tmp_path / "rt_models"
    models_dir.mkdir(parents=True, exist_ok=True)
    src_glb = tmp_path / "mob_rig.glb"
    glb_cli.build_synthetic_rigged_glb(src_glb, subdivisions=20, height=2.2, num_joints=4, with_animations=True)
    glb_cli.convert_glb(src_glb, "monster", "goblin_warlord", target_tris=800, backend="pure", models_dir=models_dir, verify=True)

    model_loader.reset_model_loader_cache()
    cnt, errs = model_loader.validate_model_registry(models_dir=models_dir)
    assert cnt == 1 and errs == []

    # SHA-256 변조 시 validate_model_registry가 오류 감지 & try_build_glb_rig는 None 폴백
    glb_file = models_dir / "monster" / "goblin_warlord" / "model.glb"
    orig_bytes = glb_file.read_bytes()
    glb_file.write_bytes(orig_bytes[:-4] + b"\xff\xff\xff\xff")
    model_loader.reset_model_loader_cache()
    _, sha_errs = model_loader.validate_model_registry(models_dir=models_dir)
    assert sha_errs, "SHA-256 변조를 감지하지 못함"
    assert model_loader.try_build_glb_rig("monster", "goblin_warlord", models_dir=models_dir) is None

    # 경로 탈출 및 심볼릭 링크 거부 검증
    reg_file = models_dir / "registry.json"
    reg_file.write_text(
        json.dumps({
            "schema_version": 1,
            "models": {
                "monster:escape_mob": {
                    "role": "monster",
                    "id": "escape_mob",
                    "glb": "../../outside.glb",
                    "albedo": "monster/goblin_warlord/albedo_128.png",
                    "sha256": "0" * 64,
                }
            },
        }),
        encoding="utf-8",
    )
    model_loader.reset_model_loader_cache()
    _, trav_errs = model_loader.validate_model_registry(models_dir=models_dir)
    assert trav_errs
    assert model_loader.try_build_glb_rig("monster", "escape_mob", models_dir=models_dir) is None

    # 3) EntityRenderer: 기본(미등록) -> 100% 절차적 모델, 등록 시 옵트인 GLB + 누락 클립 보빙 폴백 + destroy()
    with load_with_render_stubs(["voxel_frontier.render.entity_renderer"]) as (mods, _env):
        er_mod = mods["voxel_frontier.render.entity_renderer"]
        sim = _make_sim()
        sy = sim.world.get_surface_y(0, 0)
        sim.player.pos = Vec3(0.5, float(sy) + 0.05, 0.5)
        sim.monsters = [
            MonsterEntity("m_proc", "goblin", Vec3(2.5, float(sy) + 0.05, 0.5), hp=45.0, max_hp=45.0),
        ]
        sim.npcs = {
            "npc_shop_p3": NpcEntity(
                npc_id="npc_shop_p3",
                settlement_id="start_city",
                role="shopkeeper",
                name_key="label.npc_shopkeeper",
                pos=Vec3(1.5, float(sy) + 0.05, 2.5),
            ),
        }

        # 기본 빈 레지스트리 -> 절차적 모델만 사용
        model_loader.reset_model_loader_cache()
        er_default = er_mod.EntityRenderer()
        er_default.sync(sim, 0.05, None, None)
        assert getattr(er_default.mob_nodes["m_proc"], "_glb_rig", None) is None
        assert getattr(er_default.npc_nodes["npc_shop_p3"], "_glb_rig", None) is None

        # 옵트인 GLB 핸들 주입 -> play_state 호출, 누락 클립 시 False 반환(보빙 폴백), 제거 시 destroy() 호출
        destroyed: list[str] = []
        played: list[tuple[str, str]] = []

        class _FakeRigHandle(model_loader.GlbRigHandle):
            def play_state(self, state: str, *, loop: bool | None = None) -> bool:
                played.append((f"{self.role}:{self.entity_id}", state))
                return state == "idle"

            def destroy(self) -> None:
                destroyed.append(f"{self.role}:{self.entity_id}")

        def _fake_try_build(role: str, entity_id: str, parent=None, *, models_dir=None):
            if (role, entity_id) in (("monster", "goblin"), ("npc", "shopkeeper")):
                root = er_mod.Entity(parent=parent)
                return _FakeRigHandle(
                    role=role,
                    entity_id=entity_id,
                    root=root,
                    actor=None,
                    clips={"idle": "Idle_01"},
                    height=1.75,
                    texture_applied=True,
                )
            return None

        with patch("voxel_frontier.render.model_loader.try_build_glb_rig", side_effect=_fake_try_build):
            er_opt = er_mod.EntityRenderer()
            er_opt.sync(sim, 0.05, None, None)
            assert getattr(er_opt.mob_nodes["m_proc"], "_glb_rig", None) is not None
            assert getattr(er_opt.npc_nodes["npc_shop_p3"], "_glb_rig", None) is not None
            assert "m_proc" in er_opt._mob_shadows
            assert "npc_shop_p3" in er_opt._npc_shadows
            assert any(k == "monster:goblin" for k, _ in played)

            # 엔티티 제거 시 rig.destroy() 호출 검증
            sim.monsters.clear()
            er_opt.sync(sim, 0.05, None, None)
            assert "monster:goblin" in destroyed


# ---------------------------------------------------------------------------
# 4. 128×128 절차적 텍스처 통일(히어로 · 40몬스터 · 5 NPC 역할) & 캐시 상한
# ---------------------------------------------------------------------------


def test_p3_procedural_128_texture_unification_cache_cap_and_mesh_builders() -> None:
    assert atlas.CHARACTER_TEX_SIZE == 128
    atlas._CHAR_TEX_CACHE.clear()

    # 히어로·몬스터 아키타입·5 NPC 역할 모두 결정적 128x128 불투명 RGBA 텍스처 생성
    kinds = (
        "hero",
        "slime",
        "beast",
        "stone",
        "crystal",
        "mid_boss",
        "rare_boss",
        "main_boss",
        "shopkeeper",
        "innkeeper",
        "portal_keeper",
        "guard",
        "villager",
    )
    digests: set[bytes] = set()
    for i, kind in enumerate(kinds):
        img1 = atlas.build_character_texture_128(kind, ("#5A82C8", "#D9A84E", "#2C3546"), seed=i + 1)
        img2 = atlas.build_character_texture_128(kind, ("#5A82C8", "#D9A84E", "#2C3546"), seed=i + 1)
        assert img1.mode == "RGBA" and img1.size == (128, 128)
        assert img1.tobytes() == img2.tobytes()
        # 모든 픽셀 불투명 + 단색 아님
        raw = img1.tobytes()
        assert all(raw[k] == 255 for k in range(3, len(raw), 4))
        digests.add(raw)
    assert len(digests) == len(kinds)

    # 적대적 입력 안전 처리
    hostile = atlas.build_character_texture_128("", (None, "not_hex", 123), seed=float("nan"))  # type: ignore[arg-type]
    assert hostile.mode == "RGBA" and hostile.size == (128, 128)

    # 캐시 상한(<= 128) 준수 검증
    for s in range(160):
        atlas.build_character_texture_128("regular", ("#667788",), seed=1000 + s)
    assert len(atlas._CHAR_TEX_CACHE) <= 128

    # 스텁 환경에서 히어로(장비 조합)·40종 몬스터·5종 NPC 역할 모두 128x128 텍스처 훅과 함께 무에러 빌드
    with load_with_render_stubs(["voxel_frontier.render.entity_renderer"]) as (mods, _env):
        from voxel_frontier.render import mesh_builders as mb

        er_mod = mods["voxel_frontier.render.entity_renderer"]
        parent = MagicMock()

        # 히어로 장비 변경 128x128 텍스처 리졸버
        sim = _make_sim()
        sim.inventory.equipment["body"] = ItemStack("crystal_armor", 1)
        mb.resolve_hero_texture_128(ITEMS["crystal_armor"].color_hex)
        hero_parts = mb.build_hero_arms(parent)
        assert isinstance(hero_parts, dict) and len(hero_parts) > 0

        # 40종 몬스터
        for idx, (eid, edef) in enumerate(ENEMIES.items()):
            mob = MonsterEntity(f"m128_{idx}", eid, Vec3(0.0, 17.0, 0.0), hp=float(edef.max_hp), max_hp=float(edef.max_hp), tier=edef.tier)
            ent = mb.build_monster_model(parent, mob)
            assert ent is not None

        # 5종 NPC 역할
        for idx, role in enumerate(("shopkeeper", "innkeeper", "portal_keeper", "guard", "villager")):
            npc = NpcEntity(f"n128_{idx}", "start_city", role, f"label.npc_{role}", Vec3(0.0, 17.0, 0.0))
            ent = mb.build_npc_model(parent, npc)
            assert ent is not None
        assert er_mod.EntityRenderer() is not None
