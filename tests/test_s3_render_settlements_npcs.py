"""Milestone S3 회귀 테스트: 3D 거점 시설, 우호 NPC 모델/렌더링, 통합 점광원 풀.

Spec: PROJECT.md §3 F9–F10, §5.4
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import importlib
import math
from pathlib import Path
import sys
import types
from types import SimpleNamespace
from typing import Any, Iterator

import pytest

from voxel_frontier.core.events import EventKind, GameEvent
from voxel_frontier.core.types import BiomeId, BlockId, StructureInstance, Vec3, WorldMeta
from voxel_frontier.data.catalog import BLOCKS, load_i18n
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render.atlas import ensure_voxel_atlas
from voxel_frontier.world import mesher as _world_mesher  # noqa: F401
from voxel_frontier.world.settlements import NpcBlueprint, SettlementFacility, SettlementRecord


REPO_ROOT = Path(__file__).resolve().parents[1]
RENDER_DIR = REPO_ROOT / "src" / "voxel_frontier" / "render"
ALL_NPC_ROLES = ("shopkeeper", "innkeeper", "portal_keeper", "guard", "villager")
ALL_FACILITY_KINDS = (
    "portal",
    "shop",
    "inn",
    "workbench",
    "furnace",
    "cooking_pot",
    "alchemy_bench",
    "boundary_post",
    "signpost",
)


class _StubVec3:
    def __init__(self, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> None:
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)

    def __iter__(self) -> Iterator[float]:
        yield self.x
        yield self.y
        yield self.z

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (tuple, list)) and len(other) == 3:
            return (
                math.isclose(self.x, float(other[0]), abs_tol=1e-6)
                and math.isclose(self.y, float(other[1]), abs_tol=1e-6)
                and math.isclose(self.z, float(other[2]), abs_tol=1e-6)
            )
        if isinstance(other, _StubVec3):
            return (
                math.isclose(self.x, other.x, abs_tol=1e-6)
                and math.isclose(self.y, other.y, abs_tol=1e-6)
                and math.isclose(self.z, other.z, abs_tol=1e-6)
            )
        return NotImplemented


class _StubColor:
    def __init__(self, r: float, g: float, b: float, a: float = 1.0) -> None:
        self.r = float(r)
        self.g = float(g)
        self.b = float(b)
        self.a = float(a)

    def __iter__(self) -> Iterator[float]:
        yield self.r
        yield self.g
        yield self.b
        yield self.a


class _StrictColorNS:
    """의도적으로 white/black/clear 명명 상수를 생략하고 4인자 rgba32만 허용하는 엄격한 색상 스텁."""

    def rgb32(self, r: int, g: int, b: int) -> _StubColor:
        return _StubColor(r / 255.0, g / 255.0, b / 255.0, 1.0)

    def rgba32(self, r: int, g: int, b: int, a: int) -> _StubColor:
        return _StubColor(r / 255.0, g / 255.0, b / 255.0, a / 255.0)

    def rgba(self, r: float, g: float, b: float, a: float = 1.0) -> _StubColor:
        return _StubColor(r, g, b, a)

    def hex(self, h: str) -> _StubColor:
        s = h.lstrip("#")
        return _StubColor(int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0, 1.0)


class _StrictMesh:
    def __init__(
        self,
        *,
        vertices: list[Any],
        triangles: list[Any],
        normals: list[Any],
        uvs: list[Any],
        colors: list[Any],
        mode: str = "triangle",
    ) -> None:
        self.vertices = list(vertices)
        self.triangles = list(triangles)
        self.normals = list(normals)
        self.uvs = list(uvs)
        self.colors = list(colors)
        self.mode = mode


class _StrictEntity:
    """최소 스텁 제약(3-튜플 position/scale, scale_y 금지, look_at 금지, flatten 추적)을 강제한다."""

    def __init__(self, **kwargs: Any) -> None:
        self.parent = kwargs.get("parent")
        self.children: list[_StrictEntity] = []
        self.destroyed = False
        self.enabled = kwargs.get("enabled", True)
        self.visible = kwargs.get("visible", True)
        self.model = kwargs.get("model")
        self.texture = kwargs.get("texture")
        self.color = kwargs.get("color")
        self.name = kwargs.get("name", "")
        self.unlit = kwargs.get("unlit", False)
        self.double_sided = kwargs.get("double_sided", False)
        self.billboard = kwargs.get("billboard", False)
        self.origin = kwargs.get("origin")
        self.text = kwargs.get("text", "")
        self.transparent = False
        self.depth_write = True
        self.attribs: list[Any] = []
        self.shader: Any = None
        self.shader_inputs: dict[str, Any] = {}
        self.flatten_calls = 0
        self.clear_model_nodes_calls = 0

        pos = kwargs.get("position", (0.0, 0.0, 0.0))
        self._pos = _StubVec3(*pos)
        sc = kwargs.get("scale", (1.0, 1.0, 1.0))
        if isinstance(sc, (int, float)):
            self._scale = _StubVec3(sc, sc, sc)
        else:
            self._scale = _StubVec3(*sc)
        self.rotation_x = float(kwargs.get("rotation_x", 0.0))
        self.rotation_y = float(kwargs.get("rotation_y", 0.0))
        self.rotation_z = float(kwargs.get("rotation_z", 0.0))
        if self.parent is not None and hasattr(self.parent, "children"):
            self.parent.children.append(self)

    @property
    def position(self) -> _StubVec3:
        return self._pos

    @position.setter
    def position(self, val: Any) -> None:
        self._pos = _StubVec3(*val)

    @property
    def x(self) -> float:
        return self._pos.x

    @property
    def y(self) -> float:
        return self._pos.y

    @y.setter
    def y(self, v: float) -> None:
        self._pos.y = float(v)

    @property
    def z(self) -> float:
        return self._pos.z

    @property
    def scale(self) -> _StubVec3:
        return self._scale

    @scale.setter
    def scale(self, val: Any) -> None:
        if isinstance(val, (int, float)):
            self._scale = _StubVec3(val, val, val)
        else:
            self._scale = _StubVec3(*val)

    @property
    def scale_x(self) -> float:
        return self._scale.x

    @scale_x.setter
    def scale_x(self, v: float) -> None:
        self._scale.x = float(v)

    def setTransparency(self, mode: Any, priority: int = 0) -> None:  # noqa: N802
        self.transparent = bool(mode)

    def setDepthWrite(self, write: bool, priority: int = 0) -> None:  # noqa: N802
        self.depth_write = bool(write)

    def setAttrib(self, attrib: Any, priority: int = 0) -> None:  # noqa: N802
        self.attribs.append(attrib)

    def setShaderInput(self, name: str, val: Any) -> None:  # noqa: N802
        self.shader_inputs[name] = val

    def clear_model_nodes(self) -> None:
        self.clear_model_nodes_calls += 1

    def flatten_strong(self) -> None:
        self.flatten_calls += 1

    def look_at(self, target: Any) -> None:
        raise AssertionError("NPC/렌더러는 look_at() 대신 rotation_y 각도 연산을 사용해야 한다")

    def iter_descendants(self) -> Iterator[_StrictEntity]:
        for ch in list(self.children):
            if not ch.destroyed:
                yield ch
                yield from ch.iter_descendants()


class _StrictLight(_StrictEntity):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.shadows = kwargs.get("shadows", False)
        self.attenuation: tuple[float, float, float] | None = None
        self._light = SimpleNamespace(setAttenuation=self._set_attenuation)

    def _set_attenuation(self, val: Any) -> None:
        self.attenuation = tuple(val)

    def look_at(self, target: Any) -> None:
        self.looked_at = target


class _KeywordOnlyText(_StrictEntity):
    def __init__(self, **kwargs: Any) -> None:
        if "background" in kwargs:
            raise AssertionError("3D 빌보드 Text에 background 인자를 전달하면 안 된다")
        super().__init__(**kwargs)


@contextmanager
def _s3_render_stubs(
    *,
    include_text: bool = True,
    dict_mesh: bool = False,
) -> Iterator[dict[str, Any]]:
    """sys.modules 누수 0으로 render 모듈을 엄격한 스텁 환경에서 로드한다."""
    managed = (
        "ursina",
        "panda3d",
        "panda3d.core",
        "voxel_frontier.render.shaders",
        "voxel_frontier.render.mesh_builders",
        "voxel_frontier.render.vfx",
        "voxel_frontier.render.world_renderer",
        "voxel_frontier.render.entity_renderer",
    )
    saved = {k: sys.modules.get(k) for k in managed}
    before_keys = set(sys.modules.keys())

    created: list[_StrictEntity] = []
    destroyed: list[_StrictEntity] = []

    def _make_entity(**kwargs: Any) -> _StrictEntity:
        ent = _StrictEntity(**kwargs)
        created.append(ent)
        return ent

    def _make_text(**kwargs: Any) -> _KeywordOnlyText:
        ent = _KeywordOnlyText(**kwargs)
        created.append(ent)
        return ent

    def _strict_destroy(ent: Any) -> None:
        if ent is None:
            raise AttributeError("destroy(None)은 허용되지 않는다")
        ent.destroyed = True
        destroyed.append(ent)
        parent = getattr(ent, "parent", None)
        if parent is not None and hasattr(parent, "children") and ent in parent.children:
            parent.children.remove(ent)

    scene_ns = SimpleNamespace(fog_density=None, fog_color=None)
    window_ns = SimpleNamespace(color=None)

    p3d_mod = types.ModuleType("panda3d")
    p3d_core = types.ModuleType("panda3d.core")
    p3d_core.Filename = SimpleNamespace(fromOsSpecific=lambda s: s)
    p3d_core.TexturePool = SimpleNamespace(loadTexture=lambda _p: None)
    p3d_core.TransparencyAttrib = SimpleNamespace(M_alpha=1)
    p3d_core.ColorBlendAttrib = SimpleNamespace(
        M_add=1,
        O_incoming_alpha=2,
        O_one=3,
        make=lambda m, a, b: ("blend", m, a, b),
    )
    p3d_core.LVecBase2f = lambda x, y: (float(x), float(y))
    p3d_core.LVecBase3f = lambda x, y, z: (float(x), float(y), float(z))
    p3d_core.LVecBase4f = lambda x, y, z, w: (float(x), float(y), float(z), float(w))
    p3d_mod.core = p3d_core

    ursina_mod = types.ModuleType("ursina")
    ursina_mod.Entity = _make_entity
    if include_text:
        ursina_mod.Text = _make_text
    ursina_mod.color = _StrictColorNS()
    ursina_mod.Mesh = (lambda **kw: dict(kw)) if dict_mesh else _StrictMesh
    ursina_mod.Texture = lambda img=None, **kw: SimpleNamespace(img=img, filtering=None, **kw)
    ursina_mod.Vec3 = _StubVec3
    ursina_mod.AmbientLight = _StrictLight
    ursina_mod.DirectionalLight = _StrictLight
    ursina_mod.PointLight = _StrictLight
    ursina_mod.Shader = SimpleNamespace(
        GLSL=1,
        make=lambda _lang, _v, _f: SimpleNamespace(kind="glsl_shader"),
    )
    ursina_mod.destroy = _strict_destroy
    ursina_mod.scene = scene_ns
    ursina_mod.window = window_ns

    try:
        for name in managed:
            sys.modules.pop(name, None)
        sys.modules["panda3d"] = p3d_mod
        sys.modules["panda3d.core"] = p3d_core
        sys.modules["ursina"] = ursina_mod

        shaders = importlib.import_module("voxel_frontier.render.shaders")
        mesh_builders = importlib.import_module("voxel_frontier.render.mesh_builders")
        world_renderer = importlib.import_module("voxel_frontier.render.world_renderer")
        entity_renderer = (
            importlib.import_module("voxel_frontier.render.entity_renderer")
            if include_text
            else None
        )

        yield {
            "shaders": shaders,
            "mesh_builders": mesh_builders,
            "world_renderer": world_renderer,
            "entity_renderer": entity_renderer,
            "scene": scene_ns,
            "window": window_ns,
            "created": created,
            "destroyed": destroyed,
            "before_keys": before_keys,
        }
    finally:
        for name in managed:
            sys.modules.pop(name, None)
        for name, mod in saved.items():
            if mod is not None:
                sys.modules[name] = mod
        # render 패키지 속성 참조 복구
        render_pkg = sys.modules.get("voxel_frontier.render")
        if render_pkg is not None:
            for short in ("shaders", "mesh_builders", "vfx", "world_renderer", "entity_renderer"):
                full = f"voxel_frontier.render.{short}"
                if full in sys.modules:
                    setattr(render_pkg, short, sys.modules[full])
                elif hasattr(render_pkg, short):
                    delattr(render_pkg, short)


def _find_eager_engine_imports(path: Path) -> list[str]:
    """함수 본문 밖(모듈/클래스/분기/예외 블록)의 ursina/panda3d/direct 임포트를 재귀 탐지한다."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    banned = ("ursina", "panda3d", "direct")
    hits: list[str] = []

    def _visit(nodes: list[ast.stmt]) -> None:
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if any(alias.name == b or alias.name.startswith(b + ".") for b in banned):
                        hits.append(f"L{node.lineno}:{alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if any(mod == b or mod.startswith(b + ".") for b in banned):
                    hits.append(f"L{node.lineno}:{mod}")
            elif isinstance(node, ast.If):
                is_tc = isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING"
                if not is_tc:
                    _visit(node.body)
                _visit(node.orelse)
            elif isinstance(node, (ast.ClassDef, ast.For, ast.While, ast.With, ast.Try)):
                for attr in ("body", "orelse", "finalbody"):
                    sub = getattr(node, attr, None)
                    if isinstance(sub, list):
                        _visit(sub)
                for h in getattr(node, "handlers", ()):
                    _visit(h.body)

    _visit(tree.body)
    return hits


# =============================================================================
# 1. mesh_builders.build_npc_model() 테스트
# =============================================================================


def test_s3_mesh_builders_zero_eager_engine_imports_and_no_module_leak() -> None:
    """mesh_builders.py는 최상위/클래스/블록 수준의 엔진 임포트가 0개이며 스텁 격리 후 누수가 없다."""
    assert _find_eager_engine_imports(RENDER_DIR / "mesh_builders.py") == []

    # world_renderer.py가 Text/mesh_builders/vfx를 임포트하지 않음을 AST로 검증
    wr_tree = ast.parse((RENDER_DIR / "world_renderer.py").read_text(encoding="utf-8"))
    for node in ast.walk(wr_tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert not mod.endswith(("mesh_builders", "vfx"))
            if mod == "ursina":
                assert all(alias.name != "Text" for alias in node.names)

    before = set(sys.modules.keys())
    with _s3_render_stubs() as env:
        mb = env["mesh_builders"]
        root = _StrictEntity(name="probe")
        node = mb.build_npc_model(root, SimpleNamespace(npc_id="n1", role="shopkeeper", name_key="label.npc_shopkeeper"))
        assert node is not None
    assert set(sys.modules.keys()) == before


def test_s3_build_npc_model_all_5_roles_distinct_localized_and_friendly() -> None:
    """5개 NPC 역할 모두 고유 실루엣·팔레트·엠블럼·한국어 빌보드 이름표를 갖추고 HP바가 없다."""
    table = load_i18n("ko")
    with _s3_render_stubs() as env:
        mb = env["mesh_builders"]
        parent = _StrictEntity(name="npc_parent")
        signatures: dict[str, tuple[int, tuple[float, float, float], float]] = {}

        for idx, role in enumerate(ALL_NPC_ROLES):
            key = f"label.npc_{role}"
            bp = NpcBlueprint(
                npc_id=f"city:{role}",
                settlement_id="start_city",
                role=role,  # type: ignore[arg-type]
                name_key=key,
                x=float(idx * 3) + 0.5,
                y=17.0,
                z=2.5,
                yaw=45.0 * idx,
                facility_kind="",
            )
            node = mb.build_npc_model(parent, bp, init_pos=(bp.x, bp.y, bp.z))
            assert node.parent is parent
            assert node.scale == (1.0, 1.0, 1.0)
            assert node.position == (bp.x, bp.y, bp.z)
            assert node._npc_role == role
            assert node._npc_id == bp.npc_id
            assert not hasattr(node, "_hp_bar")
            assert node._emblem is not None
            assert node._torso is not None
            assert isinstance(node._anim_parts, dict) and node._anim_parts["role"] == role

            desc = list(node.iter_descendants())
            assert len(desc) >= 12
            # 빌보드 이름표 검증: 한국어 로컬라이즈 텍스트, 초기 비활성, billboard/unlit
            np_txt = node._nameplate
            assert np_txt is not None
            assert np_txt.text == table[key]
            assert np_txt.billboard is True
            assert np_txt.unlit is True
            assert np_txt.enabled is False
            assert np_txt.position.y > 2.0

            torso_col = (round(node._torso.color.r, 3), round(node._torso.color.g, 3), round(node._torso.color.b, 3))
            signatures[role] = (len(desc), torso_col, node._emblem_base_y)

        # 5개 역할 모두 서로 다른 색상/실루엣 시그니처 보유
        assert len(set(signatures.values())) == 5
        assert len({sig[1] for sig in signatures.values()}) == 5


def test_s3_build_npc_model_fallback_sanitization_and_missing_text_guard() -> None:
    """알 수 없는 역할·비유한 좌표/각도·손상 name_key·Text 부재 스텁에서도 안전하게 폴백한다."""
    table = load_i18n("ko")
    with _s3_render_stubs(include_text=True) as env:
        mb = env["mesh_builders"]
        parent = _StrictEntity(name="root")
        weird = SimpleNamespace(
            npc_id="villager_a",
            role="blacksmith_unknown",
            name_key="label.does_not_exist_xyz",
            yaw=float("nan"),
        )
        n1 = mb.build_npc_model(parent, weird, init_pos=(float("inf"), 1e9, float("nan")))
        assert n1._npc_role == "villager"
        assert n1.position == (0.0, 0.0, 0.0)
        assert math.isfinite(n1._base_yaw)
        assert n1._nameplate is not None
        assert n1._nameplate.text == table["label.npc_villager"]

        # 결정적 주민 튜닉 색상 검증 (동일 npc_id → 동일 RGB)
        n2 = mb.build_npc_model(parent, SimpleNamespace(npc_id="villager_a", role="villager", name_key=None))
        assert tuple(n1._torso.color) == tuple(n2._torso.color)

        # None npc 입력도 안전
        n3 = mb.build_npc_model(parent, None)
        assert n3._npc_role == "villager"
        assert n3._nameplate.text == table["label.npc_villager"]

    # ursina.Text가 없는 극소 스텁에서도 크래시 없이 생성
    with _s3_render_stubs(include_text=False) as env:
        mb = env["mesh_builders"]
        parent = _StrictEntity(name="root")
        node = mb.build_npc_model(parent, SimpleNamespace(npc_id="k1", role="guard", name_key="label.npc_guard"))
        assert node._npc_role == "guard"
        assert node._nameplate is None


# =============================================================================
# 2. VoxelWorldRenderer 거점 3D 시설·결계 링·통합 점광원 풀 테스트
# =============================================================================


def _make_sim_at(tmp_path: Path, x: float, y: float, z: float, *, seed: int = 4242) -> SimulationEngine:
    sim = SimulationEngine(
        WorldMeta(
            schema_version=3,
            slot_id="s3_test",
            world_name="S3 테스트",
            seed=seed,
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
    )
    sim.player.pos = Vec3(x, y, z)
    sim.world.update_loaded_chunks(x, z)
    return sim


def test_s3_world_renderer_all_9_facilities_portal_align_flatten_and_anim(tmp_path: Path) -> None:
    """9종 FacilityKind + ward_ring 생성, 포탈 local_z=-1.0 정렬, 정적/동적 flatten 규칙, 애니메이션을 검증한다."""
    atlas_path = ensure_voxel_atlas(tmp_path / "atlas.png")
    with _s3_render_stubs() as env:
        wr_mod = env["world_renderer"]
        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        assert isinstance(wr.settlement_nodes, dict) and len(wr.settlement_nodes) == 0
        assert isinstance(wr._settlement_anim, dict) and len(wr._settlement_anim) == 0

        sim = _make_sim_at(tmp_path, 0.5, 17.0, 0.5)
        facilities = tuple(
            SettlementFacility(
                facility_id=f"test_city:{kind}",
                settlement_id="test_city",
                kind=kind,  # type: ignore[arg-type]
                x=idx * 2 - 8,
                y=17,
                z=4,
                yaw=0.0,
            )
            for idx, kind in enumerate(ALL_FACILITY_KINDS)
        )
        rec = SettlementRecord(
            settlement_id="test_city",
            kind="city",
            name="테스트 도시",
            center_x=0,
            center_z=4,
            base_y=16,
            footprint_radius=12,
            safe_radius=18.0,
            biome=BiomeId.MEADOW_RIVER,
            has_portal=True,
            has_shop=True,
            has_inn=True,
            portal_pos=(-8, 17, 6),
            inn_respawn_pos=(0.5, 17.0, 4.5),
            facilities=facilities,
            npcs=(),
        )
        fake_plan = SimpleNamespace(settlements=(rec,))
        sim.world.generator._settlement_plan = fake_plan  # type: ignore[attr-defined]
        sim.structures.clear()

        # 1) 모든 9종 시설 + ward_ring 생성 확인
        wr.sync(sim, initial_burst=True)
        expected_keys = {f"test_city:{k}" for k in ALL_FACILITY_KINDS} | {"test_city:ward_ring"}
        assert set(wr.settlement_nodes.keys()) == expected_keys
        # struct_nodes / crop_nodes / grave_nodes 격리 확인
        assert len(wr.struct_nodes) == 0
        assert len(wr.crop_nodes) == 0
        assert len(wr.grave_nodes) == 0

        # 2) 포탈 아치 정렬(local_z == -1.0) 및 높이 상한(< 4.2, 묘비 신호기 >= 5.0과 혼동 불가)
        portal_info = wr._settlement_anim["test_city:portal"]
        assert math.isclose(portal_info["outer"].position.z, -1.0, abs_tol=1e-6)
        assert math.isclose(portal_info["inner"].position.z, -1.0, abs_tol=1e-6)
        assert math.isclose(portal_info["diamond"].position.z, -1.0, abs_tol=1e-6)
        assert math.isclose(portal_info["keystone"].position.z, -1.0, abs_tol=1e-6)
        for node in wr.settlement_nodes.values():
            for ch in node.iter_descendants():
                assert ch.scale.y < 4.2

        # 3) 정적 시설만 flatten_strong 호출, 애니메이션 시설은 절대 미호출
        static_kinds = {"workbench", "alchemy_bench", "signpost"}
        for kind in ALL_FACILITY_KINDS:
            node = wr.settlement_nodes[f"test_city:{kind}"]
            if kind in static_kinds:
                assert node.flatten_calls == 1
                assert node.clear_model_nodes_calls == 1
            else:
                assert node.flatten_calls == 0
        assert wr.settlement_nodes["test_city:ward_ring"].flatten_calls == 0

        # 4) ward_ring 32세그먼트 메시(64 정점, 64 삼각형) + depth_write=False 확인
        ring_ent = wr._settlement_anim["test_city:ward_ring"]["ring"]
        assert isinstance(ring_ent.model, _StrictMesh)
        assert len(ring_ent.model.vertices) == 64
        assert len(ring_ent.model.triangles) == 64
        assert ring_ent.depth_write is False

        # 5) _animate_world 실행 시 포탈 다이아몬드·등불·화로·솥·경계 수정·결계 링이 유한하게 변화
        rot0 = portal_info["diamond"].rotation_y
        lan0 = wr._settlement_anim["test_city:inn"]["pivot"].rotation_z
        sim.play_seconds = 1.75
        wr.sync(sim)
        assert portal_info["diamond"].rotation_y != rot0
        assert wr._settlement_anim["test_city:inn"]["pivot"].rotation_z != lan0
        for key, info in wr._settlement_anim.items():
            for val in info.values():
                if isinstance(val, _StrictEntity):
                    assert all(math.isfinite(c) for c in val.position)
                    assert all(math.isfinite(c) for c in val.scale)

        # 6) 30프레임 정지 동기화 시 노드 누수 0
        base_created = len(env["created"])
        for step in range(30):
            sim.play_seconds = 2.0 + step * 0.05
            wr.sync(sim)
        assert len(env["created"]) == base_created


def test_s3_world_renderer_chunk_distance_gating_eviction_and_dict_mesh_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """청크·거리 게이팅 및 이탈 시 제거와 dict/예외 Mesh 스텁 폴백(scale.y < 5.0, 묘비 신호기 무혼동)을 검증한다."""
    atlas_path = ensure_voxel_atlas(tmp_path / "atlas.png")
    for mode in ("dict_mesh", "raising_mesh"):
        with _s3_render_stubs(dict_mesh=(mode == "dict_mesh")) as env:
            wr_mod = env["world_renderer"]
            wr = wr_mod.VoxelWorldRenderer(atlas_path)
            sim = _make_sim_at(tmp_path, 0.5, 17.0, 0.5, seed=4242)
            sc = sim.world.settlement_plan.settlement_by_id["start_city"]

            # start_city로 이동(청크 로드 포함) + 묘비 1개 배치 → 폴백 결계 링은 수평 평판(scale.y < 5.0)
            sim.player.pos = Vec3(sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
            sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
            sim.gravestones = [
                SimpleNamespace(
                    stone_id="grave_1",
                    pos=Vec3(sc.center_x + 2.5, float(sc.base_y + 1), sc.center_z + 2.5),
                )
            ]
            if mode == "raising_mesh":
                def _boom_mesh(**_kw: Any) -> Any:
                    raise RuntimeError("mesh_ctor_boom")
                monkeypatch.setattr(wr_mod, "Mesh", _boom_mesh)
                wr._sync_gravestones(sim.gravestones)
                wr._sync_settlements(sim, sim.player.pos.x, sim.player.pos.z)
            else:
                wr.sync(sim, initial_burst=True)

            assert f"{sc.settlement_id}:portal" in wr.settlement_nodes
            assert f"{sc.settlement_id}:ward_ring" in wr.settlement_nodes
            ring_ent = wr._settlement_anim[f"{sc.settlement_id}:ward_ring"]["ring"]
            assert ring_ent.model == "cube"
            assert math.isclose(ring_ent.scale.y, 0.06, abs_tol=1e-6)
            assert ring_ent.scale.y < 5.0
            assert ring_ent.depth_write is False

            # 모든 거점 노드의 하위 엔티티가 묘비 신호기 술어(scale.y >= 5.0 and transparent and unlit)를 절대 만족하지 않음
            for node in wr.settlement_nodes.values():
                for ch in node.iter_descendants():
                    assert ch.scale.y < 5.0
                    assert not (ch.scale.y >= 5.0 and ch.transparent and ch.unlit)

            # wr.root 전체에서 묘비 신호기 술어를 만족하는 엔티티는 정확히 1개(묘비 1개)뿐
            beacons = [
                ch for ch in wr.root.iter_descendants()
                if ch.scale.y >= 5.0 and ch.transparent and ch.unlit
            ]
            assert len(beacons) == 1

            # 폴백 결계 링도 _animate_settlements에서 정상 펄스 동작
            col_before = tuple(ring_ent.color)
            if mode == "raising_mesh":
                wr._animate_settlements(1.4)
            else:
                sim.play_seconds = 1.4
                wr.sync(sim)
            assert tuple(ring_ent.color) != col_before

            # 청크 미로드 원거리 텔레포트 시 기존 거점 제거 및 미로드 거점 미생성
            sim.player.pos = Vec3(sc.center_x + 200.0, 17.0, sc.center_z + 200.0)
            if mode == "raising_mesh":
                wr._sync_settlements(sim, sim.player.pos.x, sim.player.pos.z)
            else:
                wr.sync(sim)
            assert len(wr.settlement_nodes) == 0
            assert len(wr._settlement_anim) == 0


def test_s3_world_renderer_point_lights_spawn_zero_city_active_cap6_and_purity(tmp_path: Path) -> None:
    """스폰 0광원, 도시/마을/여관 활성 광원, 6슬롯 상한, 셰이더 유니폼, 결정적 정렬, _last_light_structs 순수성을 검증한다."""
    atlas_path = ensure_voxel_atlas(tmp_path / "atlas.png")
    with _s3_render_stubs() as env:
        wr = env["world_renderer"].VoxelWorldRenderer(atlas_path)
        sim = _make_sim_at(tmp_path, 0.5, 17.05, 0.5, seed=4242)
        sim.structures.clear()

        # 1) seed=4242 스폰(0.5, 17.05, 0.5)에서 거점 광원 0개 활성 (test_m3_audio_render.py:740 계약)
        wr._sync_lighting(sim)
        assert len(wr.light_pool) == 6
        assert all(not pl.enabled for pl in wr.light_pool)
        assert wr._last_light_structs == []

        # 2) start_city 중심 이동 시 포탈/여관/상점 점광원 활성화 + GLSL 유니폼 동기화
        sc = sim.world.settlement_plan.settlement_by_id["start_city"]
        sim.player.pos = Vec3(sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
        sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
        wr.sync(sim, initial_burst=True)
        enabled_city = [pl for pl in wr.light_pool if pl.enabled]
        assert 3 <= len(enabled_city) <= 6
        assert wr._last_light_structs == []  # 거점 등불은 _last_light_structs에 혼입되지 않음
        # GLSL u_pl_pos0..5 / u_pl_col0..5 검증
        pos0 = wr.root.shader_inputs["u_pl_pos0"]
        col0 = wr.root.shader_inputs["u_pl_col0"]
        assert pos0[3] > 0.0 and col0[3] > 0.0

        # 동일 프레임 조건 반복 시 슬롯 순서 결정적 일치 (스래싱 0)
        order_a = [tuple(pl.position) for pl in wr.light_pool if pl.enabled]
        wr._sync_lighting(sim)
        order_b = [tuple(pl.position) for pl in wr.light_pool if pl.enabled]
        assert order_a == order_b

        # 3) 플레이어 모닥불 4개 + 거점 등불 혼재 시 최대 6슬롯 상한 및 플레이어 광원 우선순위 + _last_light_structs 순수성
        for i in range(4):
            cx, cy, cz = sc.center_x + i - 1, sc.base_y + 1, sc.center_z
            st = StructureInstance(
                struct_id=f"camp_{i}",
                structure_type="campfire",
                x=cx,
                y=cy,
                z=cz,
                activated=True,
            )
            sim.structures[(cx, cy, cz)] = st
        wr.sync(sim)
        assert sum(1 for pl in wr.light_pool if pl.enabled) == 6
        assert len(wr._last_light_structs) == 4
        assert all(isinstance(st, StructureInstance) for st in wr._last_light_structs)

        # 4) 마을 및 길가 여관에서도 등불 광원 활성화
        sim.structures.clear()
        village = next(r for r in sim.world.settlement_plan.settlements if r.kind == "village")
        sim.player.pos = Vec3(village.center_x + 0.5, float(village.base_y + 1), village.center_z + 0.5)
        wr._sync_lighting(sim)
        assert sum(1 for pl in wr.light_pool if pl.enabled) >= 2

        inn = next(r for r in sim.world.settlement_plan.settlements if r.kind == "inn")
        sim.player.pos = Vec3(inn.center_x + 0.5, float(inn.base_y + 1), inn.center_z + 0.5)
        wr._sync_lighting(sim)
        assert sum(1 for pl in wr.light_pool if pl.enabled) >= 1


def test_s3_world_renderer_clear_bare_instance_and_locked_contracts(tmp_path: Path) -> None:
    """wr.clear() 정리·정확한 RGB 복구, bare object.__new__ 안전성, get_biome RuntimeError 전파를 검증한다."""
    atlas_path = ensure_voxel_atlas(tmp_path / "atlas.png")
    with _s3_render_stubs() as env:
        wr_mod = env["world_renderer"]
        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        sim = _make_sim_at(tmp_path, 0.5, 17.0, 0.5, seed=4242)
        sc = sim.world.settlement_plan.settlement_by_id["start_city"]
        sim.player.pos = Vec3(sc.center_x + 0.5, float(sc.base_y + 1), sc.center_z + 0.5)
        sim.world.update_loaded_chunks(sim.player.pos.x, sim.player.pos.z)
        wr.sync(sim, initial_burst=True)
        assert len(wr.settlement_nodes) >= 1

        wr.clear()
        assert len(wr.settlement_nodes) == 0
        assert len(wr._settlement_anim) == 0
        assert all(not pl.enabled for pl in wr.light_pool)
        assert (round(wr.sun.color.r * 255), round(wr.sun.color.g * 255), round(wr.sun.color.b * 255)) == (255, 248, 232)
        assert (
            round(wr.ambient.color.r * 255),
            round(wr.ambient.color.g * 255),
            round(wr.ambient.color.b * 255),
            round(wr.ambient.color.a * 255),
        ) == (165, 178, 200, 255)
        assert (
            round(env["scene"].fog_color.r * 255),
            round(env["scene"].fog_color.g * 255),
            round(env["scene"].fog_color.b * 255),
        ) == (126, 200, 242)
        assert env["scene"].fog_density == (56.0, 118.0)

        # Bare object.__new__ 안전성(_sync_lighting 포함) + get_biome RuntimeError 미삼킴 검증
        bare = object.__new__(wr_mod.VoxelWorldRenderer)
        bare.clear()
        bare._sync_settlements(sim, 0.0, 0.0)
        bare._animate_settlements(1.0)
        bare._sync_lighting(sim)

        boom_world = SimpleNamespace(
            get_biome=lambda _x, _z: (_ for _ in ()).throw(RuntimeError("boom")),
            settlement_plan=None,
        )
        boom_sim = SimpleNamespace(
            clock=SimpleNamespace(time_of_day=0.25, raid_active=False),
            player=SimpleNamespace(pos=Vec3(0.0, 17.0, 0.0)),
            world=boom_world,
            active_boss=lambda: None,
            structures={},
            play_seconds=1.0,
        )
        with pytest.raises(RuntimeError, match="boom"):
            bare._sync_lighting(boom_sim)

        partial = object.__new__(wr_mod.VoxelWorldRenderer)
        partial.sun = _StrictLight()
        partial.ambient = _StrictLight()
        partial.light_pool = []
        partial.struct_nodes = {}
        partial._flame_flicker_phase = {}
        with pytest.raises(RuntimeError, match="boom"):
            partial._sync_lighting(boom_sim)


def test_s3_world_renderer_hostile_facility_id_player_pos_none_and_cross_seed_switch(tmp_path: Path) -> None:
    """D2(악성 facility_id), D4(player.pos=None), 시드 전환 시 구 거점 노드 자동 정리를 검증한다."""
    atlas_path = ensure_voxel_atlas(tmp_path / "atlas.png")

    class _EvilStr:
        def __str__(self) -> str:
            raise RuntimeError("evil_str_boom")

    class _EvilStrSub(str):
        def __str__(self) -> str:
            raise RuntimeError("evil_str_sub_boom")

    with _s3_render_stubs() as env:
        wr = env["world_renderer"].VoxelWorldRenderer(atlas_path)
        sim = _make_sim_at(tmp_path, 0.5, 17.0, 0.5, seed=4242)
        sim.structures.clear()

        # 1) D2: EvilStr / unhashable / empty facility_id는 _sync_lighting에서 안전하게 스킵
        bad_facs = (
            SimpleNamespace(facility_id=_EvilStr(), kind="portal", x=1, y=17, z=1, yaw=0.0),
            SimpleNamespace(facility_id=["unhashable"], kind="inn", x=1, y=17, z=2, yaw=0.0),
            SimpleNamespace(facility_id={"k": "v"}, kind="shop", x=2, y=17, z=1, yaw=0.0),
            SimpleNamespace(facility_id="", kind="portal", x=0, y=17, z=2, yaw=0.0),
            SimpleNamespace(facility_id=None, kind="inn", x=0, y=17, z=3, yaw=0.0),
        )
        bad_rec = SimpleNamespace(
            settlement_id="bad_city",
            center_x=1,
            center_z=1,
            base_y=16,
            safe_radius=12.0,
            facilities=bad_facs,
        )
        orig_plan = sim.world.generator._settlement_plan  # type: ignore[attr-defined]
        sim.world.generator._settlement_plan = SimpleNamespace(seed=101, settlements=(bad_rec,))  # type: ignore[attr-defined]
        wr.sync(sim)
        assert len(wr.settlement_nodes) == 1  # bad_city:ward_ring만 생성, 악성 시설은 0건
        assert all(not pl.enabled for pl in wr.light_pool)

        # str 서브클래스의 __str__ 예외도 안전하게 처리
        sub_fac = SimpleNamespace(facility_id=_EvilStrSub("sub_city:portal"), kind="portal", x=1, y=17, z=1, yaw=0.0)
        sub_rec = SimpleNamespace(
            settlement_id="sub_city",
            center_x=1,
            center_z=1,
            base_y=16,
            safe_radius=12.0,
            facilities=(sub_fac,),
        )
        sim.world.generator._settlement_plan = SimpleNamespace(seed=102, settlements=(sub_rec,))  # type: ignore[attr-defined]
        wr.sync(sim)
        assert sum(1 for pl in wr.light_pool if pl.enabled) == 1
        sim.world.generator._settlement_plan = orig_plan  # type: ignore[attr-defined]
        wr.clear()

        # 2) D4: sim.player.pos = None 및 sim.player = None에서도 sync/_sync_lighting/_animate_world 크래시 0
        sim.player.pos = None  # type: ignore[assignment]
        wr.sync(sim)
        wr._sync_lighting(sim)
        wr._animate_world(sim)

        orig_player = sim.player
        sim.player = None  # type: ignore[assignment]
        wr.sync(sim)
        wr._sync_lighting(sim)
        wr._animate_world(sim)
        sim.player = orig_player

        # 3) Cross-seed plan switch: clear() 없이 다른 시드 월드로 교체 시 이전 거점 노드가 파괴·재배치됨
        sim_a = _make_sim_at(tmp_path, 0.5, 17.0, 0.5, seed=4242)
        sc_a = sim_a.world.settlement_plan.settlement_by_id["start_city"]
        sim_a.player.pos = Vec3(sc_a.center_x + 0.5, float(sc_a.base_y + 1), sc_a.center_z + 0.5)
        sim_a.world.update_loaded_chunks(sim_a.player.pos.x, sim_a.player.pos.z)
        wr.sync(sim_a, initial_burst=True)
        old_portal = wr.settlement_nodes["start_city:portal"]
        assert old_portal.destroyed is False

        # 다른 시드(7777)로 clear() 없이 바로 동기화
        sim_b = _make_sim_at(tmp_path, 0.5, 17.0, 0.5, seed=7777)
        sc_b = sim_b.world.settlement_plan.settlement_by_id["start_city"]
        sim_b.player.pos = Vec3(sc_b.center_x + 0.5, float(sc_b.base_y + 1), sc_b.center_z + 0.5)
        sim_b.world.update_loaded_chunks(sim_b.player.pos.x, sim_b.player.pos.z)
        wr.sync(sim_b, initial_burst=True)
        assert old_portal.destroyed is True
        new_portal = wr.settlement_nodes["start_city:portal"]
        assert new_portal is not old_portal
        fac_b = next(f for f in sc_b.facilities if f.facility_id == "start_city:portal")
        assert new_portal.position == (fac_b.x + 0.5, float(fac_b.y), fac_b.z + 0.5)


# =============================================================================
# 3. EntityRenderer NPC 렌더링·그림자 캐시·애니메이션·회전·이름표·호스타일 입력 테스트
# =============================================================================


def _make_duck_npc(
    npc_id: str,
    role: str,
    x: float,
    y: float,
    z: float,
    *,
    yaw: float = 0.0,
    name_key: str | None = None,
    use_vec3: bool = True,
) -> Any:
    nk = name_key if name_key is not None else f"label.npc_{role}"
    if use_vec3:
        return SimpleNamespace(
            npc_id=npc_id,
            settlement_id="start_city",
            role=role,
            name_key=nk,
            pos=Vec3(x, y, z),
            yaw=yaw,
            facility_kind="",
        )
    return NpcBlueprint(
        npc_id=npc_id,
        settlement_id="start_city",
        role=role,  # type: ignore[arg-type]
        name_key=nk,
        x=x,
        y=y,
        z=z,
        yaw=yaw,
        facility_kind="",
    )


def test_s3_entity_renderer_npcs_all_roles_shadow_cache_turn_nameplate_and_anim(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """5개 NPC 동기화, 정지 시 지면 스캔 0회 캐시, 근접 회전(<=5m), 이름표 게이팅(<=16m), 호흡/엠블럼 애니메이션을 검증한다."""
    with _s3_render_stubs() as env:
        er_mod = env["entity_renderer"]
        er = er_mod.EntityRenderer()
        assert isinstance(er.npc_nodes, dict) and len(er.npc_nodes) == 0
        assert isinstance(er._npc_shadows, dict) and len(er._npc_shadows) == 0

        sim = _make_sim_at(tmp_path, 0.5, 17.0, 0.5, seed=4242)
        sim.npcs = {
            f"n_{role}": _make_duck_npc(
                f"n_{role}",
                role,
                0.5 + idx * 4.0,
                17.0,
                3.5,
                yaw=0.0,
                use_vec3=(idx % 2 == 0),
            )
            for idx, role in enumerate(ALL_NPC_ROLES)
        }

        # 1) 첫 동기화에서 5개 NPC 및 접지 그림자 생성
        er.sync(sim, 0.05, None, None)
        assert set(er.npc_nodes.keys()) == set(sim.npcs.keys())
        assert set(er._npc_shadows.keys()) == set(sim.npcs.keys())

        # 2) 정지 프레임에서 _find_ground_y_below 호출 0회 (test_turn7_audit_regressions 계약)
        ground_calls = 0
        orig_find = er_mod._find_ground_y_below

        def _spy_ground(*args: Any, **kwargs: Any) -> float:
            nonlocal ground_calls
            ground_calls += 1
            return orig_find(*args, **kwargs)

        monkeypatch.setattr(er_mod, "_find_ground_y_below", _spy_ground)
        sim.play_seconds = 0.5
        er.sync(sim, 0.05, None, None)
        assert ground_calls == 0

        # 3) 호흡 애니메이션은 child torso만 변조하고 root.scale=(1,1,1) 유지, 엠블럼 회전/부유 확인
        shop_node = er.npc_nodes["n_shopkeeper"]
        assert shop_node.scale == (1.0, 1.0, 1.0)
        emb_rot0 = shop_node._emblem.rotation_y
        torso_sy0 = shop_node._torso.scale.y
        sim.play_seconds = 1.15
        er.sync(sim, 0.05, None, None)
        assert shop_node.scale == (1.0, 1.0, 1.0)
        assert shop_node._emblem.rotation_y != emb_rot0
        assert shop_node._torso.scale.y != torso_sy0

        # 4) 근접 회전(<= 5.0m → 플레이어 방향) 및 원거리 복귀(> 5.0m → base_yaw)
        # n_shopkeeper 위치 (0.5, 17.0, 3.5), 플레이어 (3.5, 17.0, 3.5) → +X(+90°) 방향
        sim.player.pos = Vec3(3.5, 17.0, 3.5)
        for _ in range(12):
            sim.play_seconds += 0.1
            er.sync(sim, 0.1, None, None)
        diff_90 = ((shop_node.rotation_y - 90.0 + 180.0) % 360.0) - 180.0
        assert abs(diff_90) < 5.0
        assert shop_node._nameplate.enabled is True

        # 10m 거리(5 < d <= 16): base_yaw(0°) 복귀, 이름표는 여전히 활성
        sim.player.pos = Vec3(0.5, 17.0, 13.5)
        for _ in range(15):
            sim.play_seconds += 0.1
            er.sync(sim, 0.1, None, None)
        diff_0 = ((shop_node.rotation_y + 180.0) % 360.0) - 180.0
        assert abs(diff_0) < 5.0
        assert shop_node._nameplate.enabled is True

        # 20m 거리(16 < d <= 64): 이름표 비활성, 모델은 활성
        sim.player.pos = Vec3(0.5, 17.0, 23.5)
        er.sync(sim, 0.05, None, None)
        assert shop_node.enabled is True
        assert shop_node._nameplate.enabled is False

        # 5) 동적 role 변경 시 모델 자동 교체
        sim.npcs["n_shopkeeper"].role = "guard"
        er.sync(sim, 0.05, None, None)
        assert er.npc_nodes["n_shopkeeper"]._npc_role == "guard"
        assert shop_node.destroyed is True

        # 6) 범위 초과(> 64m) 및 제거 시 깔끔한 정리
        sim.player.pos = Vec3(0.5, 17.0, 120.0)
        er.sync(sim, 0.05, None, None)
        assert len(er.npc_nodes) == 0
        assert len(er._npc_shadows) == 0


def test_s3_entity_renderer_hostile_npcs_clear_bare_and_locked_contracts(tmp_path: Path) -> None:
    """호스타일/손상 sim.npcs 입력 방어, er.clear() 정리, bare 인스턴스 안전성, 기존 용사/VFX 계약을 검증한다."""
    with _s3_render_stubs() as env:
        er_mod = env["entity_renderer"]
        er = er_mod.EntityRenderer()
        sim = _make_sim_at(tmp_path, 0.5, 17.0, 0.5, seed=4242)

        # 비정상 컨테이너들 fail-closed
        for bad_container in (None, 42, "not_npcs", b"bytes", object()):
            sim.npcs = bad_container
            er.sync(sim, 0.05, None, None)
            assert len(er.npc_nodes) == 0

        # 혼합 정상 + 호스타일 항목(리스트 입력, unhashable id, 빈 id, NaN/Inf/초대형 좌표, bool 좌표, 비유한 yaw)
        sim.npcs = [
            None,
            SimpleNamespace(npc_id=["unhashable"], role="guard", pos=Vec3(1.0, 17.0, 1.0)),
            SimpleNamespace(npc_id="", role="guard", pos=Vec3(1.0, 17.0, 1.0)),
            SimpleNamespace(npc_id="nan_npc", role="shopkeeper", pos=Vec3(float("nan"), 17.0, 1.0)),
            SimpleNamespace(npc_id="inf_npc", role="innkeeper", pos=Vec3(float("inf"), 17.0, 1.0)),
            SimpleNamespace(npc_id="huge_npc", role="villager", pos=Vec3(1e9, 17.0, 1.0)),
            SimpleNamespace(npc_id="bool_npc", role="villager", pos=SimpleNamespace(x=True, y=17.0, z=1.0)),
            SimpleNamespace(
                npc_id="ok_npc",
                role="unknown_role",
                name_key=123,
                pos=Vec3(2.5, 17.0, 2.5),
                yaw=float("nan"),
            ),
        ]
        er.sync(sim, 0.05, None, None)
        assert list(er.npc_nodes.keys()) == ["ok_npc"]
        assert er.npc_nodes["ok_npc"]._npc_role == "villager"
        assert math.isfinite(er.npc_nodes["ok_npc"].rotation_y)

        # 기존 정상 NPC 좌표가 NaN으로 오염되면 즉시 제거
        sim.npcs[-1].pos = Vec3(float("nan"), 17.0, 2.5)
        er.sync(sim, 0.05, None, None)
        assert len(er.npc_nodes) == 0
        assert len(er._npc_shadows) == 0

        # er.clear() 정리 확인
        sim.npcs = {"g1": _make_duck_npc("g1", "guard", 2.0, 17.0, 2.0)}
        er.sync(sim, 0.05, None, None)
        g_node = er.npc_nodes["g1"]
        g_sh = er._npc_shadows["g1"]
        er.clear()
        assert len(er.npc_nodes) == 0
        assert len(er._npc_shadows) == 0
        assert g_node.destroyed is True
        assert g_sh.destroyed is True

        # bare object.__new__(EntityRenderer) 안전성
        bare = object.__new__(er_mod.EntityRenderer)
        bare.clear()
        bare.sync(sim, 0.05, None, None)

        # 잠금 계약 4건 보존 확인
        # 1) _range_ring_bars 4-튜플, 두께 0.06
        assert len(er._range_ring_bars) == 4
        assert math.isclose(er._range_ring_thickness, 0.06, abs_tol=1e-6)
        # 2) 탑승 시 다리 -80.0
        sim.vehicles["v1"] = SimpleNamespace(
            vehicle_id="v1",
            kind="rowboat",
            pos=Vec3(0.5, 14.5, 0.5),
            yaw=0.0,
            pitch_deg=0.0,
            roll_deg=0.0,
            speed=0.0,
        )
        sim.player.riding_vehicle_id = "v1"
        er.sync(sim, 0.05, None, None)
        assert er._hero_leg_l.rotation_x == -80.0
        assert er._hero_leg_r.rotation_x == -80.0
        # 3) BLOCK_BROKEN particles[-1].ent.color
        er.handle_events(
            [GameEvent(EventKind.BLOCK_BROKEN, {"pos": (1, 17, 1), "block_id": int(BlockId.STONE)})],
        )
        base_rgb = BLOCKS[BlockId.STONE].base_color
        er_col = er.particles[-1].ent.color
        exp_rgb = tuple(c / 255.0 for c in base_rgb)
        assert math.isclose(er_col.r, exp_rgb[0], abs_tol=0.02)
        assert math.isclose(er_col.g, exp_rgb[1], abs_tol=0.02)
        assert math.isclose(er_col.b, exp_rgb[2], abs_tol=0.02)
        # 4) SKILL_CAST 단일 kind=="ring"
        er.particles.clear()
        er.handle_events(
            [GameEvent(EventKind.SKILL_CAST, {"pos": (1.0, 17.0, 1.0), "radius": 3.5, "skill": "whirlwind"})],
        )
        rings = [pt for pt in er.particles if pt.kind == "ring"]
        assert len(rings) == 1

        # 5) 반부분 object.__new__(EntityRenderer) 및 비공개 _sync_npcs 직접 극단값(1e308/NaN) 안전성
        sim.npcs = {"g_direct": _make_duck_npc("g_direct", "shopkeeper", 2.0, 17.0, 2.0)}

        partial_no_root = object.__new__(er_mod.EntityRenderer)
        partial_no_root.npc_nodes = {}
        partial_no_root._npc_shadows = {}
        partial_no_root._sync_npcs(sim, sim.world, 0.5, 17.0, 0.5, 1.0, 0.05)
        assert len(partial_no_root.npc_nodes) == 0

        partial_no_tex = object.__new__(er_mod.EntityRenderer)
        partial_no_tex.root = _StrictEntity(name="partial_root")
        partial_no_tex.npc_nodes = {}
        partial_no_tex._npc_shadows = {}
        partial_no_tex._sync_npcs(sim, sim.world, 0.5, 17.0, 0.5, 1.0, 0.05)
        assert "g_direct" in partial_no_tex.npc_nodes
        assert "g_direct" in partial_no_tex._npc_shadows

        # _sync_npcs 직접 호출 시 극대/비유한 play_t, phys_dt에서도 math domain error 및 NaN 전파 0
        for bad_t, bad_dt in ((1e308, 0.05), (-1e308, 1000.0), (float("nan"), float("nan")), (float("inf"), -5.0)):
            er._sync_npcs(sim, sim.world, 0.5, 17.0, 0.5, bad_t, bad_dt)
            node = er.npc_nodes["g_direct"]
            assert math.isfinite(node.rotation_y)
            assert all(math.isfinite(c) for c in node._torso.scale)
            assert all(math.isfinite(c) for c in node._emblem.position)
            assert math.isfinite(node._emblem.rotation_y)
