"""Milestone G4 (F13–F14) 단위·스텁·적대적 회귀 테스트.

검증 범위:
- F13: 절차적 링/베기 아크 메시, 다관절 영웅(팔·호흡·스쿼시/스트레치·대시 잔상·좌석 -80° 계약),
       5종 몬스터·3종 보스 고유 다관절 실루엣·원형 모션·색상 우선순위,
       상세 탈것(기울기·바퀴/노), 방향 정렬 투사체, 높이 비례 감쇠 접지 그림자
- F14: 지형(world.is_solid) 바운스 3D 회전 파편(BLOCK_BROKEN 마지막 색상 계약 보존),
       무기 티어별 가산 베기 아크, 정확히 1개의 kind=="ring" 계약,
       10종 PhysicsCue 처리 및 품질 스케일링('high'|'medium'),
       보스 AoE 지상 예고 링, 6세그먼트 카테너리 낚싯줄, 진행도 비례 채굴 균열 오버레이
- 안전성: 최소 스텁 호환성, object.__new__ 부분 인스턴스, 비유한/초대형 입력,
          풀 상한(MAX_PARTICLES/MAX_FLOAT_TEXTS), AST 격리/보안/무-numpy/무-누수
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import importlib
import math
from pathlib import Path
import re
import sys
import types
from typing import Any

import pytest

from voxel_frontier.core.events import EventKind, GameEvent
from voxel_frontier.core.types import (
    BlockId,
    ItemStack,
    PhysicsCue,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import BLOCKS, STRUCTURES
from voxel_frontier.game.entities import DropEntity, ProjectileEntity, VehicleEntity
from voxel_frontier.game.simulation import SimulationEngine


REPO_ROOT = Path(__file__).resolve().parent.parent
RENDER_DIR = REPO_ROOT / "src" / "voxel_frontier" / "render"
G4_SOURCE_FILES = (
    RENDER_DIR / "mesh_builders.py",
    RENDER_DIR / "vfx.py",
    RENDER_DIR / "entity_renderer.py",
)


def _make_sim(seed: int = 4242) -> SimulationEngine:
    return SimulationEngine(
        WorldMeta(
            schema_version=3,
            slot_id="g4_test",
            world_name="G4 테스트",
            seed=seed,
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
    )


class _StubVec3:
    def __init__(self, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> None:
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)

    def __iter__(self):
        yield self.x
        yield self.y
        yield self.z


class _StubColor:
    def __init__(self, r: float, g: float, b: float, a: float = 1.0) -> None:
        self.r = float(r)
        self.g = float(g)
        self.b = float(b)
        self.a = float(a)

    def rgb_tuple(self) -> tuple[float, float, float]:
        return (self.r, self.g, self.b)


class _StubColorNS:
    """minimal_mode=True일 때 white/black/clear 등 named 상수를 제거해 방어 코드를 검증한다."""

    def __init__(self, *, minimal: bool = False) -> None:
        if not minimal:
            self.white = _StubColor(1.0, 1.0, 1.0, 1.0)
            self.black = _StubColor(0.0, 0.0, 0.0, 1.0)

    @staticmethod
    def rgba(r: float, g: float, b: float, a: float = 1.0) -> _StubColor:
        return _StubColor(r, g, b, a)

    @staticmethod
    def rgb32(r: int, g: int, b: int) -> _StubColor:
        return _StubColor(r / 255.0, g / 255.0, b / 255.0, 1.0)

    @staticmethod
    def rgba32(r: int, g: int, b: int, a: int) -> _StubColor:
        return _StubColor(r / 255.0, g / 255.0, b / 255.0, a / 255.0)

    @staticmethod
    def hex(code: str) -> _StubColor:
        h = code.lstrip("#")
        return _StubColor(int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0, 1.0)


class _StubMesh:
    """FakeMesh와 동일하게 정확히 6개 표준 키워드 인자만 허용한다."""

    def __init__(
        self,
        vertices=(),
        triangles=(),
        normals=(),
        uvs=(),
        colors=(),
        mode: str = "triangle",
    ) -> None:
        self.vertices = list(vertices)
        self.triangles = list(triangles)
        self.normals = list(normals)
        self.uvs = list(uvs)
        self.colors = list(colors)
        self.mode = mode


class _StubTexture:
    def __init__(self, source: Any) -> None:
        self.source = source
        self.filtering = None


class _StubEntity:
    def __init__(self, *, minimal: bool = False, **kwargs: Any) -> None:
        self._minimal = minimal
        self.name = kwargs.get("name", "")
        self.parent = kwargs.get("parent")
        self.model = kwargs.get("model")
        self.texture = kwargs.get("texture")
        self.color = kwargs.get("color", _StubColor(1.0, 1.0, 1.0, 1.0))
        self.unlit = bool(kwargs.get("unlit", False))
        self.enabled = bool(kwargs.get("enabled", True))
        self.visible = bool(kwargs.get("visible", True))
        self.text = kwargs.get("text", "")
        self.destroyed = False
        self.children: list[_StubEntity] = []
        self.look_at_calls: list[Any] = []
        self.depth_write_calls: list[bool] = []
        self.attribs: list[Any] = []
        self.transparency_modes: list[Any] = []

        pos = kwargs.get("position", (0.0, 0.0, 0.0))
        self._pos = _StubVec3(*pos) if isinstance(pos, (tuple, list)) else _StubVec3(pos.x, pos.y, pos.z)
        sc = kwargs.get("scale", (1.0, 1.0, 1.0))
        if isinstance(sc, (int, float)):
            self._scale = _StubVec3(sc, sc, sc)
        elif isinstance(sc, (tuple, list)):
            self._scale = _StubVec3(sc[0], sc[1], sc[2] if len(sc) > 2 else 1.0)
        else:
            self._scale = _StubVec3(sc.x, sc.y, sc.z)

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
        if isinstance(val, (tuple, list)):
            self._pos = _StubVec3(val[0], val[1], val[2])
        else:
            self._pos = _StubVec3(val.x, val.y, val.z)

    @property
    def x(self) -> float:
        return self._pos.x

    @property
    def y(self) -> float:
        return self._pos.y

    @y.setter
    def y(self, val: float) -> None:
        self._pos.y = float(val)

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
        elif isinstance(val, (tuple, list)):
            self._scale = _StubVec3(val[0], val[1], val[2] if len(val) > 2 else 1.0)
        else:
            self._scale = _StubVec3(val.x, val.y, val.z)

    @property
    def scale_x(self) -> float:
        return self._scale.x

    @scale_x.setter
    def scale_x(self, val: float) -> None:
        self._scale.x = float(val)

    def iter_descendants(self):
        for child in list(self.children):
            yield child
            yield from child.iter_descendants()

    def setTransparency(self, mode: Any, *extra: Any) -> None:
        if self._minimal and extra:
            raise TypeError("1-arg stub only")
        self.transparency_modes.append(mode)

    def look_at(self, target: Any) -> None:
        if self._minimal:
            raise AttributeError("minimal entity has no look_at")
        self.look_at_calls.append(target)


class _ActiveStubEntity(_StubEntity):
    @property
    def scale_y(self) -> float:
        return self._scale.y

    @property
    def scale_z(self) -> float:
        return self._scale.z

    def setDepthWrite(self, flag: bool, *extra: Any) -> None:
        self.depth_write_calls.append(bool(flag))

    def setAttrib(self, attrib: Any, *extra: Any) -> None:
        self.attribs.append(attrib)


@contextmanager
def _g4_render_stubs(*, active_api: bool = True):
    """G4 렌더 모듈을 완전 격리된 스텁 환경으로 로드하고 종료 시 sys.modules를 완벽 복원한다."""
    managed = (
        "ursina",
        "panda3d",
        "panda3d.core",
        "voxel_frontier.render.shaders",
        "voxel_frontier.render.mesh_builders",
        "voxel_frontier.render.vfx",
        "voxel_frontier.render.entity_renderer",
    )
    saved_modules = {name: sys.modules.get(name) for name in managed}
    render_pkg = sys.modules.get("voxel_frontier.render")
    saved_pkg_attrs = {
        attr: getattr(render_pkg, attr)
        for attr in ("shaders", "mesh_builders", "vfx", "entity_renderer")
        if render_pkg is not None and hasattr(render_pkg, attr)
    }

    ursina_mod = types.ModuleType("ursina")
    p3d_mod = types.ModuleType("panda3d")
    p3d_core = types.ModuleType("panda3d.core")

    if active_api:
        ursina_mod.Entity = lambda **kw: _ActiveStubEntity(minimal=False, **kw)  # type: ignore[attr-defined]
        ursina_mod.Text = lambda **kw: _ActiveStubEntity(minimal=False, **kw)  # type: ignore[attr-defined]
        ursina_mod.Mesh = _StubMesh  # type: ignore[attr-defined]
        ursina_mod.Texture = _StubTexture  # type: ignore[attr-defined]
        ursina_mod.Vec3 = _StubVec3  # type: ignore[attr-defined]
        ursina_mod.color = _StubColorNS(minimal=False)  # type: ignore[attr-defined]

        def _destroy(ent: Any) -> None:
            if ent is None:
                return
            ent.destroyed = True
            parent = getattr(ent, "parent", None)
            if parent is not None and hasattr(parent, "children") and ent in parent.children:
                parent.children.remove(ent)

        ursina_mod.destroy = _destroy  # type: ignore[attr-defined]

        class _TransparencyAttrib:
            M_alpha = "M_alpha"

        class _ColorBlendAttrib:
            M_add = "M_add"
            O_incoming_alpha = "O_incoming_alpha"
            O_one = "O_one"

            @staticmethod
            def make(*args: Any) -> tuple[Any, ...]:
                return ("ColorBlendAttrib", *args)

        p3d_core.TransparencyAttrib = _TransparencyAttrib  # type: ignore[attr-defined]
        p3d_core.ColorBlendAttrib = _ColorBlendAttrib  # type: ignore[attr-defined]
    else:
        # 가장 까다로운 최소 스텁 조합(m3 + tier5 동시 모사)
        ursina_mod.Entity = lambda **kw: _StubEntity(minimal=True, **kw)  # type: ignore[attr-defined]
        ursina_mod.Text = lambda **kw: _StubEntity(minimal=True, **kw)  # type: ignore[attr-defined]
        ursina_mod.Mesh = lambda **kw: dict(kw)  # type: ignore[attr-defined]
        ursina_mod.Texture = types.SimpleNamespace  # type: ignore[attr-defined]
        ursina_mod.Vec3 = types.SimpleNamespace  # type: ignore[attr-defined]
        ursina_mod.color = _StubColorNS(minimal=True)  # type: ignore[attr-defined]

        def _strict_destroy(ent: Any) -> None:
            # destroy(None)이 AttributeError를 던지는 test_m3_audio_render 규약 모사
            setattr(ent, "destroyed", True)

        ursina_mod.destroy = _strict_destroy  # type: ignore[attr-defined]

    p3d_mod.core = p3d_core  # type: ignore[attr-defined]

    try:
        for name in managed:
            sys.modules.pop(name, None)
        sys.modules["ursina"] = ursina_mod
        sys.modules["panda3d"] = p3d_mod
        sys.modules["panda3d.core"] = p3d_core

        mb_mod = importlib.import_module("voxel_frontier.render.mesh_builders")
        vfx_mod = importlib.import_module("voxel_frontier.render.vfx")
        er_mod = importlib.import_module("voxel_frontier.render.entity_renderer")
        yield mb_mod, vfx_mod, er_mod
    finally:
        for name in managed:
            orig = saved_modules[name]
            if orig is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = orig
        render_pkg_after = sys.modules.get("voxel_frontier.render")
        if render_pkg_after is not None:
            for attr in ("shaders", "mesh_builders", "vfx", "entity_renderer"):
                if attr in saved_pkg_attrs:
                    setattr(render_pkg_after, attr, saved_pkg_attrs[attr])
                elif hasattr(render_pkg_after, attr):
                    delattr(render_pkg_after, attr)


# ===========================================================================
# 1. mesh_builders.py 지연 임포트·기하학·스텁 폴백 테스트
# ===========================================================================


def test_g4_mesh_builders_and_vfx_zero_top_level_engine_imports() -> None:
    """mesh_builders.py와 vfx.py는 모듈 최상위에서 ursina/panda3d/direct를 import하지 않는다."""
    forbidden = ("ursina", "panda3d", "direct")
    for path in (RENDER_DIR / "mesh_builders.py", RENDER_DIR / "vfx.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_pkg = alias.name.split(".")[0]
                    assert root_pkg not in forbidden, f"{path.name} 최상위 금지 import: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_pkg = node.module.split(".")[0]
                assert root_pkg not in forbidden, f"{path.name} 최상위 금지 from-import: {node.module}"


def test_g4_ring_and_slash_arc_mesh_geometry_and_sanitization() -> None:
    """16세그먼트 링(32 verts, 32 tris)과 베기 아크(22 verts, 20 tris) 기하·방어·폴백을 검증한다."""
    with _g4_render_stubs(active_api=True) as (mb_mod, _vfx_mod, _er_mod):
        ring = mb_mod.build_ring_mesh()
        assert isinstance(ring, _StubMesh)
        assert len(ring.vertices) == 32
        assert len(ring.triangles) == 32
        assert len(ring.normals) == len(ring.vertices)
        assert len(ring.uvs) == len(ring.vertices)
        assert len(ring.colors) == len(ring.vertices)
        for v in ring.vertices:
            assert all(math.isfinite(c) for c in v)
            rad = math.hypot(v[0], v[2])
            assert 0.77 <= rad <= 1.01
        for tri in ring.triangles:
            assert len(tri) == 3
            assert all(0 <= idx < len(ring.vertices) for idx in tri)

        # 호출마다 독립 Mesh 인스턴스 생성 (실엔진 NodePath 탈취 방지)
        ring2 = mb_mod.build_ring_mesh()
        assert ring2 is not ring

        slash = mb_mod.build_slash_arc_mesh()
        assert isinstance(slash, _StubMesh)
        assert len(slash.vertices) == 22
        assert len(slash.triangles) == 20
        for v in slash.vertices:
            assert all(math.isfinite(c) for c in v)
        for tri in slash.triangles:
            assert len(tri) == 3
            assert all(0 <= idx < len(slash.vertices) for idx in tri)

        # 호스타일 인자(0, 음수, NaN, Inf, 10**400, bool, 숫자 str/bytes, inner >= outer) fail-closed
        for bad_seg in (0, -5, True, "bad", "16", b"16", float("nan"), float("inf"), 10**400):
            m_r = mb_mod.build_ring_mesh(segments=bad_seg, inner_r=2.0, outer_r=1.0)
            m_s = mb_mod.build_slash_arc_mesh(segments=bad_seg, arc_deg=float("nan"), inner_r=5.0, outer_r=1.0)
            assert isinstance(m_r, _StubMesh) and len(m_r.vertices) >= 16
            assert isinstance(m_s, _StubMesh) and len(m_s.vertices) >= 10
        assert mb_mod._safe_float("3.5", 1.0) == pytest.approx(1.0)
        assert mb_mod._safe_float(b"3.5", 1.0) == pytest.approx(1.0)
        assert mb_mod._safe_int("16", 8) == 8
        assert mb_mod._safe_int(b"16", 8) == 8
        assert mb_mod._clamp_byte("200") == 0
        assert mb_mod._clamp_byte(b"200") == 0

    # 최소 스텁(Mesh가 dict 반환)에서는 안전하게 'quad'로 폴백
    with _g4_render_stubs(active_api=False) as (mb_mod, _vfx_mod, _er_mod):
        assert mb_mod.build_ring_mesh() == "quad"
        assert mb_mod.build_slash_arc_mesh() == "quad"


def test_g4_contact_shadow_builder_and_texture_fallback() -> None:
    """접지 그림자 빌더가 활성 PIL 텍스처와 SimpleNamespace 스텁 폴백 모두에서 동작한다."""
    from voxel_frontier.render.atlas import build_radial_shadow_image

    img = build_radial_shadow_image(32)
    with _g4_render_stubs(active_api=True) as (mb_mod, _vfx_mod, _er_mod):
        tex = mb_mod.pil_to_texture(img, filtering="bilinear")
        assert isinstance(tex, _StubTexture)
        assert tex.filtering == "bilinear"
        root = _ActiveStubEntity()
        sh = mb_mod.build_contact_shadow_entity(root, tex, radius=0.6, alpha=160)
        assert sh.texture is tex
        assert sh.scale.x == pytest.approx(1.2)
        assert False in sh.depth_write_calls

    with _g4_render_stubs(active_api=False) as (mb_mod, _vfx_mod, _er_mod):
        assert mb_mod.pil_to_texture(img) is None
        root = _StubEntity(minimal=True)
        sh = mb_mod.build_contact_shadow_entity(root, None, radius=0.5, alpha=140)
        assert sh.texture is None
        assert sh.scale.x == pytest.approx(1.0)


# ===========================================================================
# 2. F13 다관절 영웅·5종 몬스터·3종 보스·탈것·투사체·접지 그림자 테스트
# ===========================================================================


def test_g4_hero_articulated_arms_breathing_squash_stretch_dash_and_seated() -> None:
    """영웅 다관절 팔·방어구 소매·점프 신장/착지 스쿼시·대시 잔상·수영·좌석 -80° 계약을 검증한다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, _vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sim.monsters.clear()

        assert hasattr(er, "_hero_arm_l") and hasattr(er, "_hero_arm_r")
        assert len(list(er.hero.iter_descendants())) >= 24

        # 방어구 장착 시 소매 색상 동기화
        sim.inventory.equipment["armor"] = ItemStack("crystal_armor", 1)
        er.sync(sim, 0.05, None, None)
        assert er._hero_shoulder_l.enabled is True
        assert er._hero_sleeve_l.color.rgb_tuple() == pytest.approx(er._hero_torso.color.rgb_tuple())

        # 공중 상승 스트레치 vs 착지 스쿼시
        sim.player.on_ground = False
        sim.player.in_water = False
        sim.player.vel = Vec3(0.0, 6.5, 0.0)
        sim.player.land_impact = 0.0
        er.sync(sim, 0.05, None, None)
        air_sy = er.hero.scale.y

        sim.player.on_ground = True
        sim.player.vel = Vec3(0.0, 0.0, 0.0)
        sim.player.land_impact = 1.0
        er.sync(sim, 0.05, None, None)
        land_sy = er.hero.scale.y
        assert air_sy > 1.0
        assert land_sy < 1.0
        assert land_sy < air_sy

        # 대시 전경 및 청록 잔상 생성
        sim.player.land_impact = 0.0
        sim.player.dash_timer = 0.16
        er.clear()
        er.sync(sim, 0.05, None, None)
        assert er._hero_torso.rotation_x > 10.0
        assert any(pt.kind == "afterimage" for pt in er.particles)

        # 탈것 탑승 시 다리 -80.0 계약 보존 및 영웅 중복 그림자 비활성화
        sim.player.dash_timer = 0.0
        veh = VehicleEntity("v_cart", "minecart", Vec3(1.5, 16.0, 1.5), yaw=90.0)
        sim.vehicles[veh.vehicle_id] = veh
        sim.player.riding_vehicle_id = veh.vehicle_id
        er.sync(sim, 0.05, None, None)
        assert er._hero_leg_l.rotation_x == pytest.approx(-80.0)
        assert er._hero_leg_r.rotation_x == pytest.approx(-80.0)
        assert er._hero_shadow.enabled is False


def test_g4_five_monsters_and_three_bosses_distinct_silhouettes_status_and_motion() -> None:
    """5종 몬스터와 3종 보스가 모두 고유 다관절 실루엣·상태 색상·원형 모션을 갖춘다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, _vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sim.monsters.clear()

        mob_ids = ("slime", "goblin", "wolf", "rock_golem", "crystal_wisp")
        mob_sigs: set[tuple[int, tuple[float, ...]]] = set()
        for i, eid in enumerate(mob_ids):
            m = sim._spawn_monster(eid, 2 + i * 3, 2, is_raider=False)
            assert m is not None
            m.vel = Vec3(2.5, 1.8 if eid == "slime" else 0.0, 0.0)

        er.sync(sim, 0.05, None, None)
        for m in sim.monsters:
            node = er.mob_nodes[m.entity_id]
            hp_root, hp_fill = node._hp_bar
            hp_ids = {id(hp_root), *(id(d) for d in hp_root.iter_descendants())}
            body_parts = [d for d in node.iter_descendants() if id(d) not in hp_ids]
            assert len(body_parts) >= 5
            sig = (len(body_parts), tuple(sorted(round(c.scale.y, 2) for c in body_parts[:6])))
            mob_sigs.add(sig)
            assert m.entity_id in er._mob_shadows
        assert len(mob_sigs) == 5

        # 상태 색상 우선순위: hurt_flash(흰색) > slow_timer(파란빛) > 기본색
        slime = next(m for m in sim.monsters if m.enemy_id == "slime")
        slime.slow_timer = 2.0
        slime.hurt_flash = 0.0
        er.sync(sim, 0.05, None, None)
        slow_col = er.mob_nodes[slime.entity_id]._body.color
        assert slow_col.b > slow_col.r

        slime.hurt_flash = 0.2
        er.sync(sim, 0.05, None, None)
        hurt_col = er.mob_nodes[slime.entity_id]._body.color
        assert hurt_col.rgb_tuple() == pytest.approx((1.0, 1.0, 1.0))

        # 늑대 꼬리·수정 정령 공전 모션 변화 확인
        wisp = next(m for m in sim.monsters if m.enemy_id == "crystal_wisp")
        orbit_before = er.mob_nodes[wisp.entity_id]._anim_parts["orbit_root"].rotation_y
        sim.play_seconds += 0.4
        er.sync(sim, 0.05, None, None)
        orbit_after = er.mob_nodes[wisp.entity_id]._anim_parts["orbit_root"].rotation_y
        assert orbit_after != pytest.approx(orbit_before)

        # 3종 보스 고유 실루엣 + _hp_bar is None + P2 오라/왕관
        boss_sigs: set[tuple[int, tuple[float, ...]]] = set()
        for bid in ("forest_guardian", "mountain_golem_boss", "crystal_lord"):
            sim.monsters.clear()
            sim.summon_boss(bid, [])
            boss = sim.active_boss()
            assert boss is not None
            boss.boss_phase = 2
            boss.hp = boss.max_hp * 0.4
            er.sync(sim, 0.05, None, None)
            node = er.mob_nodes[boss.entity_id]
            descs = list(node.iter_descendants())
            assert len(descs) >= 12
            assert node._hp_bar is None
            assert node._p2_aura.enabled is True
            assert node._crown.color.r > node._crown.color.g
            boss_sigs.add((len(descs), tuple(sorted(round(c.scale.y, 2) for c in descs[:6]))))
        assert len(boss_sigs) == 3

        # 보스 디스폰 시 그림자 및 예고 링 누수 없음
        sim.monsters.clear()
        er.sync(sim, 0.05, None, None)
        assert not er.mob_nodes
        assert not er._mob_shadows
        assert not er._telegraph_nodes


def test_g4_detailed_vehicles_oriented_projectiles_and_dynamic_contact_shadows() -> None:
    """탈것 기울기·바퀴/노, 투사체 4종 정렬·궤적, 높이 비례 접지 그림자 및 드랍 소유 그림자를 검증한다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, _vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sim.monsters.clear()
        sy = int(sim.player.pos.y)

        cart = VehicleEntity("v_cart", "minecart", Vec3(2.5, float(sy), 1.5), yaw=45.0, pitch_deg=12.0, roll_deg=6.0, speed=6.0)
        boat = VehicleEntity("v_boat", "rowboat", Vec3(5.5, float(sy), 1.5), yaw=0.0, bob_offset=0.12, speed=4.0)
        sim.vehicles[cart.vehicle_id] = cart
        sim.vehicles[boat.vehicle_id] = boat

        sim.projectiles.extend([
            ProjectileEntity("p_arrow", "player", Vec3(3.0, float(sy) + 1.5, 1.0), Vec3(12.0, 2.5, 0.0), 12, 1.5, color_hex="#D97706", kind="arrow"),
            ProjectileEntity("p_boulder", "enemy", Vec3(4.0, float(sy) + 2.0, 1.0), Vec3(6.0, 1.0, 4.0), 20, 1.5, color_hex="#64748B", kind="boulder", age=0.5),
            ProjectileEntity("p_orb", "player", Vec3(5.0, float(sy) + 1.5, 2.0), Vec3(0.0, 0.0, 10.0), 18, 1.5, color_hex="#A855F7", kind="orb"),
            ProjectileEntity("p_bolt", "turret", Vec3(6.0, float(sy) + 1.5, 2.0), Vec3(-8.0, 0.0, 2.0), 18, 1.5, color_hex="#38BDF8", kind="bolt"),
        ])

        drop = DropEntity("d_1", "cobblestone", 2, Vec3(1.5, float(sy) + 0.1, 1.5), bob_phase=0.5)
        sim.drops.append(drop)

        # 지면 vs 공중(+3.2m) 영웅 그림자 축소/투명화 비교
        sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
        er.sync(sim, 0.05, None, None)
        sx_ground = er._hero_shadow.scale.x
        a_ground = er._hero_shadow.color.a

        assert len(list(er.vehicle_nodes["v_cart"].iter_descendants())) >= 8
        assert len(list(er.vehicle_nodes["v_boat"].iter_descendants())) >= 8
        assert abs(er.vehicle_nodes["v_cart"].rotation_x) > 1.0
        assert abs(er.vehicle_nodes["v_cart"].rotation_z) > 1.0
        assert er.vehicle_nodes["v_boat"].position.y == pytest.approx(float(sy) + 0.12)

        assert abs(er.proj_nodes["p_arrow"].rotation_y) > 1.0
        assert abs(er.proj_nodes["p_arrow"].rotation_x) > 1.0
        assert abs(er.proj_nodes["p_boulder"].rotation_x) > 1.0
        assert len(er.particles) >= 1  # 투사체 궤적 스파크

        # 드랍 그림자는 반드시 drop_nodes[did]의 자식이어야 한다(Tier 3 비-FX 카운트 계약)
        d_node = er.drop_nodes["d_1"]
        assert getattr(d_node, "_shadow", None) in list(d_node.iter_descendants())

        sim.player.pos = Vec3(0.5, float(sy) + 3.2, 0.5)
        er.sync(sim, 0.05, None, None)
        assert er._hero_shadow.scale.x < sx_ground
        assert er._hero_shadow.color.a < a_ground

        # 디스폰 시 탈것/투사체/드랍/그림자 정리
        sim.vehicles.clear()
        sim.projectiles.clear()
        sim.drops.clear()
        er.sync(sim, 0.05, None, None)
        assert not er.vehicle_nodes and not er._vehicle_shadows
        assert not er.proj_nodes and not er._proj_trail_timers
        assert not er.drop_nodes


# ===========================================================================
# 3. F14 물리 VFX·바운스 파편·베기 아크·링 계약·PhysicsCue·예고 링·카테너리·균열
# ===========================================================================


def test_g4_bouncing_3d_debris_and_block_broken_last_color_contract() -> None:
    """BLOCK_BROKEN 3D 파편이 회전하며 world.is_solid 바닥에서 튕기고 마지막 파편 색상을 정확히 유지한다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sy = int(sim.player.pos.y)

        # 블록 파괴 색상 계약
        er.handle_events([GameEvent(EventKind.BLOCK_BROKEN, {"x": 1, "y": sy, "z": 0, "block_id": int(BlockId.GRASS)})])
        assert er.particles
        exp_rgb = tuple(c / 255.0 for c in BLOCKS[BlockId.GRASS].base_color)
        assert er.particles[-1].ent.color.rgb_tuple() == pytest.approx(exp_rgb, abs=0.005)
        assert er.particles[-1].kind == "debris"

        # 구조물 파괴 색상 계약
        er.clear()
        er.handle_events([GameEvent(EventKind.BLOCK_BROKEN, {"x": 2, "y": sy, "z": 0, "block_id": 0, "structure": "wood_door"})])
        st_hex = STRUCTURES["wood_door"].color_hex.lstrip("#")
        st_rgb = tuple(int(st_hex[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
        assert er.particles[-1].ent.color.rgb_tuple() == pytest.approx(st_rgb, abs=0.005)

        # 결정적 바닥 바운스 검증: y=10.3에서 하강 중인 파편이 y=9 고체 블록 위에서 반발(restitution=0.42)
        class _FlatWorld:
            @staticmethod
            def is_solid(bx: int, by: int, bz: int) -> bool:
                return by <= 9

        er.clear()
        vfx_mod.spawn_debris_burst(er.root, er.particles, 0.5, 10.2, 0.5, "#94A3B8", 1, max_particles=120)
        pt = er.particles[0]
        pt.px, pt.py, pt.pz = 0.5, 10.12, 0.5
        pt.vx, pt.vy, pt.vz = 4.0, -6.0, 0.0
        pt.rot_vx, pt.rot_vy, pt.rot_vz = 180.0, 120.0, 90.0
        rot_x_before = pt.rot_x

        vfx_mod.update_particles(er.particles, 0.05, world=_FlatWorld())
        assert pt.bounces >= 1
        assert pt.vy > 0.0  # 바닥에서 위쪽으로 반발
        assert pt.vx < 4.0  # 수평 마찰 감쇠
        assert pt.rot_x != pytest.approx(rot_x_before)  # 3D 텀블링 회전


def test_g4_slash_arc_tiers_and_exact_single_ring_contract() -> None:
    """ATTACK_SWING 무기 티어별 베기 아크와 SKILL_CAST/BOSS_AOE 단일 kind=='ring' 계약을 검증한다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, _vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        er.sync(sim, 0.05, None, None)

        er.handle_events([
            GameEvent(EventKind.ATTACK_SWING, {"weapon_kind": "weapon_sword", "weapon_id": "wood_sword", "combo_step": 0, "is_heavy": False}),
        ])
        wood_arcs = [pt for pt in er.particles if pt.kind == "slash_arc"]
        assert len(wood_arcs) == 1
        wood_col = wood_arcs[0].ent.color.rgb_tuple()
        wood_scale = wood_arcs[0].base_scale

        er.clear()
        er.handle_events([
            GameEvent(EventKind.ATTACK_SWING, {"weapon_kind": "weapon_sword", "weapon_id": "crystal_sword", "combo_step": 2, "is_heavy": True}),
        ])
        crys_arcs = [pt for pt in er.particles if pt.kind == "slash_arc"]
        assert len(crys_arcs) == 1
        assert crys_arcs[0].ent.color.rgb_tuple() != pytest.approx(wood_col, abs=0.05)
        assert crys_arcs[0].base_scale > wood_scale

        # SKILL_CAST / BOSS_AOE: 정확히 1개의 kind=="ring" + 보조 kind=="shockwave"
        for ev, expected_r in (
            (GameEvent(EventKind.SKILL_CAST, {"skill_id": "ground_slam", "pos": [0.5, 16.0, 0.5], "radius": 3.8}), 3.8),
            (GameEvent(EventKind.BOSS_AOE, {"pos": [0.5, 16.0, 0.5], "radius": 5.0}), 5.0),
        ):
            er.clear()
            er.handle_events([ev])
            rings = [pt for pt in er.particles if pt.kind == "ring"]
            shockwaves = [pt for pt in er.particles if pt.kind == "shockwave"]
            assert len(rings) == 1
            assert rings[0].target_radius == pytest.approx(expected_r)
            assert len(shockwaves) == 1


def test_g4_handle_physics_cues_all_ten_kinds_and_quality_scaling() -> None:
    """10종 PhysicsCue 처리, 법선 정렬 proj_impact 및 high/medium 품질 스케일링을 검증한다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, _vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sy = float(int(sim.player.pos.y))

        cue_kinds = (
            "land",
            "jump",
            "footstep",
            "water_splash",
            "water_wake",
            "proj_impact",
            "drop_bounce",
            "rail_spark",
            "mining_chip",
            "telegraph",
        )
        cues = [
            PhysicsCue(
                kind=k,
                pos=Vec3(0.5 + i * 0.2, sy + 0.4, 0.5),
                normal=Vec3(1.0, 0.0, 0.0) if k == "proj_impact" else Vec3(0.0, 1.0, 0.0),
                vel=Vec3(2.0, 1.0, 0.0),
                intensity=1.0,
                material="stone",
                color_hex="#CBD5E1",
                radius=4.0 if k == "telegraph" else 0.0,
            )
            for i, k in enumerate(cue_kinds)
        ]

        er.set_quality("high")
        er.handle_physics_cues(cues, sim.world)
        high_n = len(er.particles)
        assert 0 < high_n <= er_mod.MAX_PARTICLES

        # 법선 방향(+X) 편향 확인
        er.clear()
        er.handle_physics_cues(
            [PhysicsCue(kind="proj_impact", pos=Vec3(1.0, sy + 1.0, 1.0), normal=Vec3(1.0, 0.0, 0.0), intensity=1.0)],
            sim.world,
        )
        sparks = [pt for pt in er.particles if pt.kind == "spark"]
        assert sparks and (sum(pt.vx for pt in sparks) / len(sparks)) > 1.0

        # medium 품질 스케일링 & 잘못된 품질 문자열 무시
        er.clear()
        er.set_quality("medium")
        er.set_quality("ultra_invalid")
        assert er._quality == "medium"
        er.handle_physics_cues(cues, sim.world)
        med_n = len(er.particles)
        assert 0 < med_n <= high_n


def test_g4_boss_telegraph_ring_catenary_fishing_and_mining_cracks() -> None:
    """보스 예고 링, 6세그먼트 카테너리 낚싯줄(장력 반응), 진행도 비례 채굴 균열을 검증한다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, _vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sim.monsters.clear()
        sy = int(sim.player.pos.y)

        # 1. 보스 예고 링 활성화 / 해제
        sim.summon_boss("forest_guardian", [])
        boss = sim.active_boss()
        assert boss is not None
        boss.telegraph_timer = 0.65
        boss.telegraph_radius = 5.2
        er.sync(sim, 0.05, None, None)
        outer, inner, _ = er._telegraph_nodes[boss.entity_id]
        assert outer.enabled is True and inner.enabled is True
        assert outer.scale.x == pytest.approx(5.2)

        boss.telegraph_timer = 0.0
        er.sync(sim, 0.05, None, None)
        assert outer.enabled is False and inner.enabled is False

        # 2. 6세그먼트 카테너리 낚싯줄(장력에 따른 처짐 변화 + fishing_line 계약 유지)
        sim.fishing.active = True
        sim.fishing.phase = "waiting"
        sim.fishing.bobber_pos = Vec3(sim.player.pos.x + 4.0, float(sy) - 1.5, sim.player.pos.z)
        sim.fishing.line_tension = 0.0
        er.sync(sim, 0.05, None, None)
        assert er.fishing_line.enabled is True and er.fishing_line.scale.z > 1.0
        assert all(seg.enabled for seg in er._fishing_segments)
        mid_y_slack = er._fishing_segments[2].position.y

        sim.fishing.line_tension = 1.0
        er.sync(sim, 0.05, None, None)
        mid_y_taut = er._fishing_segments[2].position.y
        assert mid_y_taut > mid_y_slack  # 장력이 높아지면 중앙 처짐이 줄어들어 Y가 올라감

        sim.fishing.active = False
        er.sync(sim, 0.05, None, None)
        assert er.fishing_line.enabled is False
        assert all(not seg.enabled for seg in er._fishing_segments)

        # 3. 진행도 비례 채굴 균열 오버레이 (0.15 -> 0.85 -> 해제)
        target = (1, sy - 1, 0)
        sim.player.mining_target = None
        er.sync(sim, 0.05, target, None)
        assert er._mining_crack_root.enabled is False
        assert all(not b.enabled for b in er._mining_crack_bars)

        sim.player.mining_target = target
        sim.player.mining_needed = 1.0
        sim.player.mining_progress = 0.15
        er.sync(sim, 0.05, target, None)
        early_bars = sum(1 for b in er._mining_crack_bars if b.enabled)
        early_alpha = er._mining_crack_shell.color.a

        sim.player.mining_progress = 0.85
        er.sync(sim, 0.05, target, None)
        late_bars = sum(1 for b in er._mining_crack_bars if b.enabled)
        late_alpha = er._mining_crack_shell.color.a
        assert late_bars > early_bars
        assert late_alpha > early_alpha

        sim.player.mining_target = None
        er.sync(sim, 0.05, target, None)
        assert er._mining_crack_root.enabled is False
        assert er._mining_crack_shell.enabled is False
        assert all(not b.enabled for b in er._mining_crack_bars)


# ===========================================================================
# 4. 적대적 강건성·최소 스텁·부분 인스턴스·AST 보안 및 무-누수 테스트
# ===========================================================================


def test_g4_minimal_stub_compatibility_and_partial_object_new_safety() -> None:
    """최소 스텁(no .white, no scale_y/z, 1-arg setTransparency, dict Mesh, SimpleNamespace Texture)과 object.__new__ 안전성을 검증한다."""
    with _g4_render_stubs(active_api=False) as (_mb_mod, _vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sim.summon_boss("crystal_lord", [])
        boss = sim.active_boss()
        assert boss is not None
        boss.boss_phase = 2
        boss.hurt_flash = 0.2
        boss.telegraph_timer = 0.5
        boss.telegraph_radius = 4.5
        sim.player.mining_target = (1, 15, 0)
        sim.player.mining_needed = 1.0
        sim.player.mining_progress = 0.6
        sim.fishing.active = True
        sim.fishing.phase = "bite"
        sim.fishing.bobber_pos = Vec3(3.0, 14.0, 2.0)

        er.handle_events([
            GameEvent(EventKind.ATTACK_SWING, {"weapon_kind": "weapon_sword", "is_heavy": True}),
            GameEvent(EventKind.BLOCK_BROKEN, {"x": 1, "y": 15, "z": 0, "block_id": int(BlockId.STONE)}),
            GameEvent(EventKind.BOSS_AOE, {"pos": [0.5, 16.0, 0.5], "radius": 4.5}),
            GameEvent(EventKind.TURRET_SHOT, {"origin": [0.0, 16.0, 0.0], "target": [3.0, 16.0, 0.0]}),
        ])
        er.handle_physics_cues([PhysicsCue(kind="land", pos=Vec3(0.5, 16.0, 0.5), intensity=1.0)], sim.world)
        er.sync(sim, 0.05, (1, 15, 0), None)
        er.clear()
        assert not er.particles and not er.float_texts

        # object.__new__(EntityRenderer) 부분 인스턴스 안전성
        partial = object.__new__(er_mod.EntityRenderer)
        partial.particles = []
        partial.float_texts = []
        partial.set_quality("medium")
        partial.handle_physics_cues([PhysicsCue(kind="land", pos=Vec3(0.0, 0.0, 0.0))], None)
        partial.clear()


def test_g4_hostile_nonfinite_inputs_and_pool_caps() -> None:
    """NaN/Inf/1e308/10**400/bool/str/None 입력에서도 크래시 없이 유한 상태를 유지하고 풀 상한을 강제한다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, _vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()

        hostile_cues = [
            PhysicsCue(kind="land", pos=Vec3(float("nan"), 16.0, 0.0), intensity=float("inf")),
            PhysicsCue(kind="proj_impact", pos=Vec3(float("inf"), -float("inf"), 1e308), normal=Vec3(float("nan"), 1.0, 0.0)),
            PhysicsCue(kind="telegraph", pos=Vec3(0.5, 16.0, 0.5), radius=float("nan"), intensity=True),  # type: ignore[arg-type]
            PhysicsCue(kind=None, pos=Vec3(0.5, 16.0, 0.5)),  # type: ignore[arg-type]
            None,  # type: ignore[list-item]
        ]
        er.handle_physics_cues(hostile_cues, sim.world)

        # 스팸 시 MAX_PARTICLES / MAX_FLOAT_TEXTS 상한 엄격 준수
        spam_cues = [PhysicsCue(kind="land", pos=Vec3(0.5, 16.0, 0.5), intensity=1.2) for _ in range(180)]
        er.handle_physics_cues(spam_cues, sim.world)
        er.handle_events([GameEvent(EventKind.PLAYER_HURT, {"pos": [0.5, 16.0, 0.5], "damage": 5}) for _ in range(50)])
        assert len(er.particles) <= er_mod.MAX_PARTICLES
        assert len(er.float_texts) <= er_mod.MAX_FLOAT_TEXTS

        # 비유한/음수/초대형 dt는 기존 파티클 TTL을 깨뜨리지 않음
        first_ttl = er.particles[0].ttl
        for bad_dt in (-0.5, float("nan"), float("inf"), 10**400, True, "bad", None):
            er.sync(sim, bad_dt, None, None)  # type: ignore[arg-type]
        assert er.particles[0].ttl == pytest.approx(first_ttl)

        # 호스타일 플레이어·보스 상태 동기화
        sim.play_seconds = float("nan")
        sim.player.vel = Vec3(float("inf"), float("nan"), 1e308)
        sim.player.land_impact = float("nan")
        sim.player.swim_submersion = float("inf")
        er.sync(sim, 0.05, None, None)
        assert math.isfinite(er.hero.scale.y)
        assert math.isfinite(er._hero_leg_l.rotation_x)

        er.clear()
        assert len(er.particles) == 0 and len(er.float_texts) == 0


def test_g4_ast_security_hygiene_and_zero_sys_modules_leak() -> None:
    """G4 소스 3개 파일의 보안 AST·무-numpy·무-[vX.X.X]·무-llvmpipe 크래시 및 sys.modules 무-누수를 검증한다."""
    banned_calls = {"__import__", "exec", "eval"}
    banned_imports = {"pickle", "_pickle", "cPickle", "marshal", "shelve", "runpy", "numpy", "scipy", "tkinter"}
    version_tag_re = re.compile(r"\[v\d+\.\d+\.\d+\]")

    for path in G4_SOURCE_FILES:
        src = path.read_text(encoding="utf-8")
        assert not version_tag_re.search(src), f"{path.name}에 금지된 [vX.X.X] 태그 존재"
        assert "lit_with_shadows_shader" not in src, f"{path.name}에 llvmpipe 크래시 유발 셰이더 존재"
        assert "shadows=True" not in src, f"{path.name}에 DirectionalLight(shadows=True) 존재"

        tree = ast.parse(src, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in banned_imports
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in banned_imports
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in banned_calls

    # 스텁 컨텍스트 종료 후 sys.modules / render 패키지 속성 누수 없음
    before_keys = set(sys.modules.keys())
    with _g4_render_stubs(active_api=True) as (_mb, _vfx, er_mod):
        _ = er_mod.EntityRenderer()
    after_keys = set(sys.modules.keys())
    leaked = {k for k in (after_keys - before_keys) if k.startswith(("ursina", "panda3d", "voxel_frontier.render."))}
    assert not leaked, f"스텁 종료 후 누수된 모듈: {leaked}"


# ===========================================================================
# 5. Iteration 2 회귀 테스트 (바닥 안착·엄격 살균·오염 컬렉션·초최소 스텁·천장 그림자)
# ===========================================================================


def test_g4_debris_and_impact_sparks_settle_on_solid_floor_past_max_bounces() -> None:
    """파편과 proj_impact 스파크는 max_bounces 도달 이후에도 고체 바닥 아래로 관통하지 않고 안착한다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        floor_removed = False

        class _ToggleFloorWorld:
            @staticmethod
            def is_solid(bx: int, by: int, bz: int) -> bool:
                if floor_removed:
                    return by <= 5
                return by <= 9

        world = _ToggleFloorWorld()

        # 단일 파편: max_bounces=3 이후에도 70프레임 이상 y=10.0 바닥 위에 유지
        vfx_mod.spawn_debris_burst(er.root, er.particles, 0.5, 10.6, 0.5, "#94A3B8", 1, max_particles=120)
        pt = er.particles[0]
        pt.px, pt.py, pt.pz = 0.5, 10.6, 0.5
        pt.vx, pt.vy, pt.vz = 2.0, -4.0, 0.0
        pt.ttl = 2.0
        pt.max_ttl = 2.0
        half_s = max(0.03, pt.base_scale * 0.5)

        for _ in range(70):
            vfx_mod.update_particles(er.particles, 1.0 / 60.0, world=world)
            assert pt.py >= 10.0 + half_s - 1e-6

        assert pt.vy == pytest.approx(0.0)
        assert pt.py == pytest.approx(10.0 + half_s, abs=1e-4)

        # 바닥 블록 제거 시 다시 자연 낙하
        floor_removed = True
        vfx_mod.update_particles(er.particles, 0.1, world=world)
        assert pt.py < 10.0

        # mining_chip + proj_impact 실게임 큐 60프레임 동안 단 하나의 바운스 파티클도 바닥(y=10.0) 아래 관통 없음
        floor_removed = False
        er.clear()
        er.handle_physics_cues(
            [
                PhysicsCue(kind="mining_chip", pos=Vec3(0.5, 10.5, 0.5), normal=Vec3(0.0, 1.0, 0.0), intensity=1.5),
                PhysicsCue(kind="proj_impact", pos=Vec3(0.5, 10.5, 0.5), normal=Vec3(0.0, 1.0, 0.0), intensity=1.5),
            ],
            world,
        )
        bouncing = [p for p in er.particles if p.bounce_world]
        assert bouncing
        for _ in range(60):
            vfx_mod.update_particles(er.particles, 1.0 / 60.0, world=world)
            for p in er.particles:
                if p.bounce_world:
                    assert p.py >= 10.0


def test_g4_strict_str_bytes_rejection_float32_world_bounds_and_zero_dt_no_spawn() -> None:
    """숫자 str/bytes 거절, 1e308 float32 좌표 경계 fail-closed, 0/호스타일 dt 무-스폰을 검증한다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sim.monsters.clear()
        er.sync(sim, 0.05, None, None)

        # 숫자 str / bytes는 vfx._finite_opt 및 entity_renderer dt/mining_target에서 엄격 거절
        assert vfx_mod._finite_opt("5.0") is None
        assert vfx_mod._finite_opt(b"5.0") is None
        assert er_mod._safe_int_triple(("1", b"15", "0")) is None
        assert er_mod._safe_int_triple((1.5, 15, 0)) is None
        assert er_mod._safe_int_triple((True, 15, 0)) is None
        assert er_mod._safe_int_triple((10**400, 15, 0)) is None

        er.handle_events([GameEvent(EventKind.BLOCK_BROKEN, {"x": 1, "y": 16, "z": 0, "block_id": int(BlockId.STONE)})])
        before_cnt = len(er.particles)
        before_ttl = er.particles[0].ttl
        for bad_dt in ("0.5", b"1", b"0.5", "10.0"):
            er.sync(sim, bad_dt, None, None)  # type: ignore[arg-type]
        assert len(er.particles) == before_cnt
        assert er.particles[0].ttl == pytest.approx(before_ttl)

        # 0 또는 호스타일 dt에서는 대시 잔상·낚시 물결이 생성되지 않음
        er.clear()
        sim.player.dash_timer = 0.2
        sim.fishing.active = True
        sim.fishing.phase = "waiting"
        sim.fishing.bobber_pos = Vec3(sim.player.pos.x + 3.0, sim.player.pos.y - 1.0, sim.player.pos.z)
        for bad_dt in (0.0, -0.1, float("nan"), "0.5", b"1"):
            er.sync(sim, bad_dt, None, None)  # type: ignore[arg-type]
        assert len(er.particles) == 0

        # player.pos = Vec3(1e308, ...)는 float32 경계 초과로 fail-closed 되어 이전 유한 좌표를 보존
        sim.player.dash_timer = 0.0
        sim.fishing.active = False
        sim.player.pos = Vec3(2.5, 16.0, 3.5)
        er.sync(sim, 0.05, None, None)
        assert er.hero.position.x == pytest.approx(2.5)

        sim.player.pos = Vec3(1e308, 16.0, 3.5)
        er.sync(sim, 0.05, None, None)
        assert er.hero.position.x == pytest.approx(2.5)
        assert abs(er.hero.position.x) <= 1e6

        # PhysicsCue(pos=1e308)는 fail-closed 드롭
        er.clear()
        er.handle_physics_cues([PhysicsCue(kind="land", pos=Vec3(1e308, 16.0, 0.0), intensity=1.0)], sim.world)
        assert len(er.particles) == 0


def test_g4_vfx_helpers_direct_hostile_type_poisoning() -> None:
    """vfx.py의 모든 공개 헬퍼가 직접 호출 시 호스타일 수치/타입 입력에도 크래시하지 않는다."""
    hostile_vals = (
        float("nan"),
        float("inf"),
        float("-inf"),
        1e308,
        10**400,
        -(10**400),
        True,
        False,
        "bad",
        "100",
        b"1",
        None,
        {},
        [],
    )
    with _g4_render_stubs(active_api=True) as (_mb_mod, vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        for hv in hostile_vals:
            assert vfx_mod.scale_count(hv, hv, min_count=hv) >= 0  # type: ignore[arg-type]
            col = vfx_mod.resolve_slash_color(hv, hv, is_heavy=hv, combo_step=hv)  # type: ignore[arg-type]
            assert isinstance(col, str) and col.startswith("#")
            vfx_mod.evict_particles(er.particles, hv, hv)  # type: ignore[arg-type]
            pt = vfx_mod.Particle(
                er.root,
                hv,
                hv,
                hv,
                hv,
                hv,
                kind=hv,
                target_radius=hv,
                extra_bars=hv,
                pos=hv,
                rot=hv,
                rot_vel=hv,
                gravity=hv,
                restitution=hv,
                friction=hv,
                bounce_world=hv,
                max_bounces=hv,
                base_scale=hv,
                start_radius=hv,
                base_alpha=hv,
                yaw_spin=hv,
            )  # type: ignore[arg-type]
            assert math.isfinite(pt.px) and math.isfinite(pt.vx) and math.isfinite(pt.ttl)
            vfx_mod.spawn_burst(
                er.root,
                er.particles,
                hv,
                hv,
                hv,
                hv,
                hv,
                max_particles=hv,
                kind=hv,
                gravity=hv,
                speed_range=hv,
                up_range=hv,
                scale=hv,
                ttl_range=hv,
                alpha=hv,
            )  # type: ignore[arg-type]
            vfx_mod.spawn_debris_burst(
                er.root,
                er.particles,
                hv,
                hv,
                hv,
                hv,
                hv,
                max_particles=hv,
                normal=hv,
                speed_scale=hv,
                scale_range=hv,
            )  # type: ignore[arg-type]
            vfx_mod.spawn_slash_arc(
                er.root,
                er.particles,
                hv,
                hv,
                hv,
                hv,
                weapon_id=hv,
                weapon_kind=hv,
                is_heavy=hv,
                combo_step=hv,
                swing_dir=hv,
                max_particles=hv,
            )  # type: ignore[arg-type]
            vfx_mod.spawn_directional_sparks(
                er.root,
                er.particles,
                hv,
                hv,
                hv,
                hv,
                hv,
                hv,
                hv,
                kind=hv,
                gravity=hv,
                speed=hv,
                scale=hv,
                ttl_range=hv,
                alpha=hv,
                max_particles=hv,
            )  # type: ignore[arg-type]
        er.clear()


def test_g4_partial_handle_events_poisoned_sim_nan_boss_telegraph_idle_fishing_and_low_ceiling_shadow() -> None:
    """부분 인스턴스 handle_events, 오염 sim 컬렉션/필드, 비유한 보스 예고 링, idle 낚시, 저천장 그림자를 검증한다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, _vfx_mod, er_mod):
        # 1. object.__new__(EntityRenderer) 부분 인스턴스 handle_events / sync 안전
        partial = object.__new__(er_mod.EntityRenderer)
        partial.handle_events([])
        partial.handle_events([GameEvent(EventKind.ATTACK_SWING, {})])
        partial.handle_events(None)  # type: ignore[arg-type]
        partial.sync(None, 0.05, None, None)  # type: ignore[arg-type]

        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sim.monsters.clear()

        # 2. handle_events(None / non-iterable / [None] / non-dict payload)
        er.handle_events(None)  # type: ignore[arg-type]
        er.handle_events(123)  # type: ignore[arg-type]
        er.handle_events([None, types.SimpleNamespace(kind=EventKind.HIT, payload="bad")])  # type: ignore[list-item]

        # 3. 비유한 보스 위치 시 예고 링(outer + inner) fail-closed 숨김
        sim.summon_boss("forest_guardian", [])
        boss = sim.active_boss()
        assert boss is not None
        boss.telegraph_timer = 0.8
        boss.telegraph_radius = 4.5
        er.sync(sim, 0.05, None, None)
        outer, inner, _ = er._telegraph_nodes[boss.entity_id]
        assert outer.enabled is True and inner.enabled is True

        boss.pos = Vec3(float("nan"), 16.0, 5.0)
        er.sync(sim, 0.05, None, None)
        assert outer.enabled is False and inner.enabled is False
        assert er._mob_shadows[boss.entity_id].enabled is False
        assert er.mob_nodes[boss.entity_id].enabled is False

        # 4. 오염된 몬스터·플레이어 필드 및 잘못된 target_block/place_block
        boss.pos = Vec3(3.0, 16.0, 3.0)
        boss.hurt_flash = "0.5"  # type: ignore[assignment]
        boss.slow_timer = None  # type: ignore[assignment]
        boss.boss_phase = "2"  # type: ignore[assignment]
        sim.player.build_mode = True
        sim.player.build_rotation = "1"  # type: ignore[assignment]
        for bad_blk in ((1, 2), "bad", (None, 1, 2), (float("nan"), 1, 2), (1.5, 1, 2)):
            er.sync(sim, 0.05, bad_blk, bad_blk)  # type: ignore[arg-type]
            assert er.ghost_box.enabled is False
            assert er.target_outline.enabled is False

        # 5. fishing.active=True + phase="idle" 시 낚시 시각 요소 전부 숨김
        sim.fishing.active = True
        sim.fishing.phase = "idle"
        sim.fishing.bobber_pos = Vec3(4.0, 15.0, 4.0)
        er.sync(sim, 0.05, None, None)
        assert er.bobber.enabled is False
        assert er.fishing_line.enabled is False
        assert all(not seg.enabled for seg in er._fishing_segments)

        # 6. 저천장 방(바닥 by<=15, 천장 by==18)에서 y=17.75 드랍 그림자가 천장(19.026)이 아닌 바닥(16.026)에 유지
        class _LowCeilingWorld:
            @staticmethod
            def is_solid(bx: int, by: int, bz: int) -> bool:
                return by <= 15 or by == 18

        sim.world = _LowCeilingWorld()  # type: ignore[assignment]
        sim.drops = [DropEntity("d_low", "cobblestone", 1, Vec3(1.5, 17.75, 1.5), bob_phase=0.0)]
        er.sync(sim, 0.05, None, None)
        d_node = er.drop_nodes["d_low"]
        shadow_world_y = d_node.position.y + d_node._shadow.position.y
        assert shadow_world_y == pytest.approx(16.026, abs=0.01)

        # 7. 오염된 sim 컬렉션(None) 안전 처리 및 기존 노드 정리
        sim.vehicles = None  # type: ignore[assignment]
        sim.monsters = None  # type: ignore[assignment]
        sim.projectiles = None  # type: ignore[assignment]
        sim.drops = None  # type: ignore[assignment]
        sim.fishing = None  # type: ignore[assignment]
        er.sync(sim, 0.05, None, None)
        assert not er.mob_nodes and not er.vehicle_nodes and not er.proj_nodes and not er.drop_nodes
        assert er.bobber.enabled is False and er.fishing_line.enabled is False

        # 8. clear()에서 _last_weapon_id / _last_world 참조 해제
        er.clear()
        assert er._last_weapon_id is None
        assert er._last_world is None


def test_g4_ultra_minimal_stub_without_set_transparency_or_default_rotations() -> None:
    """setTransparency 메서드와 기본 rotation_x/y가 없는 초최소 엔티티 스텁에서도 크래시 없이 동작한다."""
    managed = (
        "ursina",
        "panda3d",
        "panda3d.core",
        "voxel_frontier.render.shaders",
        "voxel_frontier.render.mesh_builders",
        "voxel_frontier.render.vfx",
        "voxel_frontier.render.entity_renderer",
    )
    saved = {name: sys.modules.get(name) for name in managed}
    render_pkg = sys.modules.get("voxel_frontier.render")
    saved_pkg = {
        a: getattr(render_pkg, a)
        for a in ("shaders", "mesh_builders", "vfx", "entity_renderer")
        if render_pkg is not None and hasattr(render_pkg, a)
    }

    class _UltraBareEntity:
        def __init__(self, **kw: Any) -> None:
            self.__dict__.update(kw)
            self.enabled = bool(kw.get("enabled", True))
            self.visible = bool(kw.get("visible", True))
            self.children: list[Any] = []

    ursina_mod = types.ModuleType("ursina")
    ursina_mod.Entity = _UltraBareEntity  # type: ignore[attr-defined]
    ursina_mod.Text = _UltraBareEntity  # type: ignore[attr-defined]
    ursina_mod.Mesh = lambda **kw: dict(kw)  # type: ignore[attr-defined]
    ursina_mod.Texture = types.SimpleNamespace  # type: ignore[attr-defined]
    ursina_mod.Vec3 = types.SimpleNamespace  # type: ignore[attr-defined]
    ursina_mod.color = _StubColorNS(minimal=True)  # type: ignore[attr-defined]
    ursina_mod.destroy = lambda _e: None  # type: ignore[attr-defined]

    try:
        for name in managed:
            sys.modules.pop(name, None)
        sys.modules["ursina"] = ursina_mod
        er_mod = importlib.import_module("voxel_frontier.render.entity_renderer")
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sim.monsters.clear()
        sim.player.facing_x = float("nan")
        cart = VehicleEntity("v_bare", "minecart", Vec3(1.5, 16.0, 1.5), yaw=float("nan"), speed=5.0)
        sim.vehicles[cart.vehicle_id] = cart
        er.sync(sim, 0.05, (1, 15, 0), (1, 16, 0))
        er.clear()
    finally:
        for name in managed:
            orig = saved[name]
            if orig is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = orig
        render_pkg_after = sys.modules.get("voxel_frontier.render")
        if render_pkg_after is not None:
            for a in ("shaders", "mesh_builders", "vfx", "entity_renderer"):
                if a in saved_pkg:
                    setattr(render_pkg_after, a, saved_pkg[a])
                elif hasattr(render_pkg_after, a):
                    delattr(render_pkg_after, a)


# ===========================================================================
# 6. Iteration 3 회귀 테스트 (float32 각도/지면 경계·init_pos 살균·오염 ID·반부분 인스턴스)
# ===========================================================================


def test_g4_it3_safe_angle_deg_vehicle_yaw_and_ground_y_world_bounds() -> None:
    """veh.yaw ±1e308/NaN/str/bool 및 _find_ground_y_below/get_water_surface_y 1e308이 float32 안전 경계로 살균된다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, _vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sim.monsters.clear()
        sy = float(int(sim.player.pos.y))

        veh = VehicleEntity("v_cart", "minecart", Vec3(2.5, sy, 1.5), yaw=45.0, speed=3.0)
        sim.vehicles[veh.vehicle_id] = veh
        er.sync(sim, 0.05, None, None)
        assert er.vehicle_nodes["v_cart"].rotation_y == pytest.approx(45.0)

        # 호스타일 yaw 값은 이전 유한 각도(45.0)를 보존하며 float32 경계 내에 유지
        for bad_yaw in (1e308, -1e308, float("nan"), float("inf"), float("-inf"), "90", b"90", True, 10**400, None):
            veh.yaw = bad_yaw  # type: ignore[assignment]
            er.sync(sim, 0.05, None, None)
            ry = er.vehicle_nodes["v_cart"].rotation_y
            assert math.isfinite(ry) and abs(ry) <= 360.0
            assert ry == pytest.approx(45.0)

        # 범위 내 큰 유한 각도(720.0 -> 0.0, -450.0 -> -90.0)는 안전 래핑
        veh.yaw = 720.0
        er.sync(sim, 0.05, None, None)
        assert er.vehicle_nodes["v_cart"].rotation_y == pytest.approx(0.0)

        veh.yaw = -450.0
        er.sync(sim, 0.05, None, None)
        assert er.vehicle_nodes["v_cart"].rotation_y == pytest.approx(-90.0)

        # 영웅 기존 rotation_y가 1e308로 오염되고 facing이 NaN이어도 안전 복구
        er.hero.rotation_y = 1e308
        sim.player.facing_x = float("nan")
        er.sync(sim, 0.05, None, None)
        assert math.isfinite(er.hero.rotation_y) and abs(er.hero.rotation_y) <= 360.0

        # _find_ground_y_below: 호스타일 wy 입력 및 get_water_surface_y 호스타일 반환값 방어
        class _HostileWaterWorld:
            def __init__(self, bad_wy: Any) -> None:
                self._bad_wy = bad_wy

            @staticmethod
            def is_solid(_bx: int, _by: int, _bz: int) -> bool:
                return False

            def get_water_surface_y(self, _bx: int, _by: int, _bz: int) -> Any:
                return self._bad_wy

        for bad_coord in (1e308, -1e308, float("nan"), float("inf"), 10**400, True, "16", b"16", None):
            gy_in = er_mod._find_ground_y_below(sim.world, 0.5, bad_coord, 0.5)  # type: ignore[arg-type]
            assert math.isfinite(gy_in) and abs(gy_in) <= er_mod._WORLD_BOUND
            gy_w = er_mod._find_ground_y_below(_HostileWaterWorld(bad_coord), 0.5, 16.0, 0.5)
            assert math.isfinite(gy_w) and abs(gy_w) <= er_mod._WORLD_BOUND
            assert gy_w == pytest.approx(4.0)

        # _update_world_shadow: 1e308 ground_y 전달 시 비활성화(fail-closed)
        er_mod._update_world_shadow(er._hero_shadow, 0.5, 16.0, 0.5, 1e308, 0.5)
        assert er._hero_shadow.enabled is False


def test_g4_it3_mesh_builders_hostile_init_pos_and_unhashable_ids() -> None:
    """build_monster_model의 호스타일 init_pos·언해셔블 enemy_id 및 기타 빌더 호스타일 인자가 안전 살균된다."""
    with _g4_render_stubs(active_api=True) as (mb_mod, _vfx_mod, _er_mod):
        parent = _ActiveStubEntity()

        # 정상 튜플·Vec3 init_pos는 그대로 보존
        ok_t = mb_mod.build_monster_model(parent, types.SimpleNamespace(enemy_id="slime"), init_pos=(3.5, 16.0, -2.5))
        assert (ok_t.position.x, ok_t.position.y, ok_t.position.z) == pytest.approx((3.5, 16.0, -2.5))
        ok_v = mb_mod.build_monster_model(parent, types.SimpleNamespace(enemy_id="wolf"), init_pos=Vec3(1.0, 12.0, 4.0))
        assert (ok_v.position.x, ok_v.position.y, ok_v.position.z) == pytest.approx((1.0, 12.0, 4.0))

        # 호스타일 init_pos 및 언해셔블 enemy_id=[] / {} / mob=None -> 모두 (0, 0, 0)의 유한 엔티티 반환
        hostile_positions: tuple[Any, ...] = (
            (float("nan"), 0.0, 0.0),
            (float("inf"), 0.0, 0.0),
            (10**400, 0.0, 0.0),
            (1e308, 0.0, 0.0),
            (-1e308, 0.0, 0.0),
            None,
            "bad",
            b"123",
            (1, 2),
            (1, 2, 3, 4),
            (True, 0.0, 0.0),
            ("1.0", 0.0, 0.0),
            Vec3(float("nan"), 1.0, 2.0),
            Vec3(1e308, 1.0, 2.0),
        )
        for bad_pos in hostile_positions:
            ent = mb_mod.build_monster_model(parent, types.SimpleNamespace(enemy_id=[]), init_pos=bad_pos)
            assert (ent.position.x, ent.position.y, ent.position.z) == pytest.approx((0.0, 0.0, 0.0))
            assert math.isfinite(ent.position.x) and math.isfinite(ent.position.y) and math.isfinite(ent.position.z)

        ent_none = mb_mod.build_monster_model(parent, None, init_pos=None)  # type: ignore[arg-type]
        assert (ent_none.position.x, ent_none.position.y, ent_none.position.z) == pytest.approx((0.0, 0.0, 0.0))

        # 기타 공개 빌더의 호스타일 타입 입력 방어
        sh = mb_mod.build_contact_shadow_entity(parent, None, radius=1e308, alpha=10**400, name=123)  # type: ignore[arg-type]
        assert isinstance(sh.name, str) and sh.name
        assert math.isfinite(sh.scale.x) and sh.scale.x <= 40.0
        veh = mb_mod.build_vehicle_model(parent, [])  # type: ignore[arg-type]
        assert veh._anim_parts["kind"] == "rowboat"
        proj = mb_mod.build_projectile_model(parent, [], [])  # type: ignore[arg-type]
        assert proj._proj_kind == "bolt"


def test_g4_it3_poisoned_sim_unhashable_ids_missing_attrs_and_semi_partial_sync() -> None:
    """언해셔블 ID/속성 누락 sim 컬렉션과 반부분 object.__new__(EntityRenderer)가 sync/handle_events에서 크래시하지 않는다."""
    with _g4_render_stubs(active_api=True) as (_mb_mod, _vfx_mod, er_mod):
        er = er_mod.EntityRenderer()
        sim = _make_sim()
        sy = float(int(sim.player.pos.y))

        # 1. 언해셔블 ID·속성 누락 엔트리와 정상 엔트리가 혼재된 sim
        sim.monsters = [  # type: ignore[assignment]
            types.SimpleNamespace(),
            types.SimpleNamespace(entity_id=[], enemy_id=[]),
            types.SimpleNamespace(entity_id="", enemy_id="slime"),
            types.SimpleNamespace(entity_id="m_ok", enemy_id=[], pos=Vec3(2.0, sy, 2.0)),
        ]
        sim.vehicles = {  # type: ignore[assignment]
            "v_empty": types.SimpleNamespace(),
            "v_list": types.SimpleNamespace(vehicle_id=[], kind=[]),
            "v_ok": types.SimpleNamespace(vehicle_id="v_ok", kind=[], pos=Vec3(4.0, sy, 2.0), yaw=1e308),
        }
        sim.projectiles = [  # type: ignore[assignment]
            types.SimpleNamespace(),
            types.SimpleNamespace(proj_id=[], kind=[]),
            types.SimpleNamespace(proj_id="p_ok", kind=[], pos=Vec3(5.0, sy + 1.0, 2.0), vel=Vec3(4.0, 0.0, 0.0)),
        ]
        sim.drops = [  # type: ignore[assignment]
            types.SimpleNamespace(),
            types.SimpleNamespace(drop_id=[], item_id=[]),
            types.SimpleNamespace(drop_id="d_ok", item_id=[], pos=Vec3(3.0, sy + 0.5, 2.0), bob_phase=1e308),
        ]
        sim.player.riding_vehicle_id = []  # type: ignore[assignment]
        sim.player.build_mode = True
        sim.inventory.equipment["armor"] = types.SimpleNamespace(item_id=[])  # type: ignore[assignment]
        sim.active_item_stack = lambda: types.SimpleNamespace(item_id=[])  # type: ignore[method-assign,assignment]
        er.sync(sim, 0.05, (1, int(sy) - 1, 0), (1, int(sy), 0))

        sim.effective_weapon_id = lambda: []  # type: ignore[method-assign,assignment]
        er.sync(sim, 0.05, (1, int(sy) - 1, 0), (1, int(sy), 0))
        assert list(er.mob_nodes.keys()) == ["m_ok"]
        assert list(er.vehicle_nodes.keys()) == ["v_ok"]
        assert list(er.proj_nodes.keys()) == ["p_ok"]
        assert list(er.drop_nodes.keys()) == ["d_ok"]
        assert math.isfinite(er.vehicle_nodes["v_ok"].rotation_y)
        assert abs(er.vehicle_nodes["v_ok"].rotation_y) <= 360.0

        # 2. handle_events에 언해셔블/오염 payload 전달 시 무크래시
        poisoned_events = [
            GameEvent(EventKind.ATTACK_SWING, {"weapon_kind": [], "weapon_id": []}),
            GameEvent(EventKind.SKILL_CAST, {"skill_id": [], "pos": [1.0, sy, 1.0]}),
            GameEvent(EventKind.BLOCK_BROKEN, {"block_id": [], "structure": []}),
            GameEvent(EventKind.BLOCK_PLACED, {"block_id": [], "structure": [], "vehicle": []}),
            GameEvent(EventKind.PICKUP, {"item_id": [], "qty": 1}),
            GameEvent(EventKind.CONSUME, {"item_id": []}),
            GameEvent(EventKind.MILESTONE_COMPLETED, {"title": []}),
            GameEvent(EventKind.TRAP_TRIGGER, {"kind": []}),
            GameEvent(EventKind.TROPHY_PLACED, {"pedestal_id": []}),
            GameEvent(EventKind.STRUCTURE_DAMAGED, {"structure_type": []}),
            types.SimpleNamespace(kind=[], payload={"item_id": []}),
        ]
        er.handle_events(poisoned_events)  # type: ignore[arg-type]

        # 3. 반부분(semi-partial) object.__new__(EntityRenderer) 인스턴스: root/hero/particles/float_texts만 설정
        semi = object.__new__(er_mod.EntityRenderer)
        semi.root = _ActiveStubEntity()
        semi.hero = _ActiveStubEntity()
        semi.particles = []
        semi.float_texts = []
        semi.sync(sim, 0.05, None, None)  # _initialized 미설정으로 안전 조기 반환 (AttributeError 없음)
        semi.set_quality("medium")
        semi.handle_events([GameEvent(EventKind.ATTACK_SWING, {"weapon_kind": "weapon_sword"})])
        semi.handle_physics_cues([PhysicsCue(kind="land", pos=Vec3(0.5, sy, 0.5))], sim.world)
        semi.clear()
        assert not semi.particles and not semi.float_texts
