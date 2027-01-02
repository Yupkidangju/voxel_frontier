"""Milestone G3 (F9–F12) 단위·스텁·적대적 회귀 테스트.

검증 범위:
- F10: 32×32×2(256×256) v3 절차적 아틀라스, 16타일 디테일/색상 보정, 결정성, 손상 복구, 접지 그림자/비네트 순수 PIL 빌더
- F11: 인라인 GLSL 130 지형/수면 셰이더 계약, WATER_WAVE_PARAMS 일치, 지연 임포트, 빈 default_input, 스텁 안전 헬퍼
- F9: 선형 안개 범위 튜플(56, 118), PointLight 2차 감쇠, clear() 기준 RGB 복원
- F12: 구조물/작물/묘비 비파괴 애니메이션, 7-튜플/3-튜플/단일 신호기 계약, 바이옴 대기 입자/구름/하늘, 품질 토글, 풀 상한
- 안전성: object.__new__ 부분 픽스처, 비유한/초대형 입력, AST 보안/격리/무-numpy/무-shadow-crash
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import importlib
import math
from pathlib import Path
import sys
import types
from unittest.mock import patch

from PIL import Image
import pytest

from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import (
    TILE_CRYSTAL,
    TILE_DECOR,
    TILE_GRASS_SIDE,
    TILE_GRASS_TOP,
    TILE_LEAVES,
    TILE_ORE,
    TILE_WATER,
)
from voxel_frontier.game.entities import CropState, GravestoneEntity, MonsterEntity
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render import atlas as atlas_mod
from voxel_frontier.world.physics import WATER_WAVE_PARAMS


def _make_sim(seed: int = 4242) -> SimulationEngine:
    return SimulationEngine(
        WorldMeta(
            schema_version=3,
            slot_id="g3_test",
            world_name="G3 테스트",
            seed=seed,
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
    )


REPO_ROOT = Path(__file__).resolve().parent.parent
RENDER_DIR = REPO_ROOT / "src" / "voxel_frontier" / "render"


class _FakeVec3:
    def __init__(self, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> None:
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)

    def __iter__(self):
        yield self.x
        yield self.y
        yield self.z


class _FakeVec4:
    def __init__(self, x: float = 0.0, y: float = 0.0, z: float = 0.0, w: float = 0.0) -> None:
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)
        self.w = float(w)

    def __iter__(self):
        yield self.x
        yield self.y
        yield self.z
        yield self.w


class _FakeColor:
    def __init__(self, r: float, g: float, b: float, a: float = 1.0) -> None:
        self.r = float(r)
        self.g = float(g)
        self.b = float(b)
        self.a = float(a)

    def rgb_tuple(self) -> tuple[float, float, float]:
        return (self.r, self.g, self.b)


class _FakeColorNS:
    white = _FakeColor(1.0, 1.0, 1.0, 1.0)
    black = _FakeColor(0.0, 0.0, 0.0, 1.0)

    @staticmethod
    def rgba(r: float, g: float, b: float, a: float = 1.0) -> _FakeColor:
        return _FakeColor(r, g, b, a)

    @staticmethod
    def rgb32(r: int, g: int, b: int) -> _FakeColor:
        return _FakeColor(r / 255.0, g / 255.0, b / 255.0, 1.0)

    @staticmethod
    def rgba32(r: int, g: int, b: int, a: int) -> _FakeColor:
        return _FakeColor(r / 255.0, g / 255.0, b / 255.0, a / 255.0)

    @staticmethod
    def hex(code: str) -> _FakeColor:
        h = code.lstrip("#")
        return _FakeColor(int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0, 1.0)


class _FakeShader:
    GLSL = "GLSL"

    def __init__(self, *, language=None, vertex: str = "", fragment: str = "", default_input=None) -> None:
        self.language = language
        self.vertex = vertex
        self.fragment = fragment
        self.default_input = {} if default_input is None else dict(default_input)
        self.compiled = False
        self._shader = None

    def compile(self, shader_includes: bool = True):
        self.compiled = True
        self._shader = ("compiled", len(self.vertex), len(self.fragment), shader_includes)
        return self._shader


class _FakeEntity:
    def __init__(self, active_api: bool = True, **kwargs) -> None:
        self._active_api = active_api
        self.name = kwargs.get("name", "")
        self.parent = kwargs.get("parent")
        self.model = kwargs.get("model")
        self.texture = kwargs.get("texture")
        self.color = kwargs.get("color", _FakeColor(1.0, 1.0, 1.0, 1.0))
        self.unlit = bool(kwargs.get("unlit", False))
        self.enabled = bool(kwargs.get("enabled", True))
        self.transparent = False
        self.destroyed = False
        self.children: list[_FakeEntity] = []
        self.shader = None
        self.shader_inputs: dict[str, object] = {}
        self.depth_write_calls: list[bool] = []
        self.attribs: list[object] = []
        self.transparency_modes: list[object] = []

        pos = kwargs.get("position", (0.0, 0.0, 0.0))
        self._pos = _FakeVec3(*pos) if isinstance(pos, (tuple, list)) else _FakeVec3(pos.x, pos.y, pos.z)
        sc = kwargs.get("scale", (1.0, 1.0, 1.0))
        if isinstance(sc, (int, float)):
            self._scale = _FakeVec3(sc, sc, sc)
        elif isinstance(sc, (tuple, list)):
            self._scale = _FakeVec3(*sc)
        else:
            self._scale = _FakeVec3(sc.x, sc.y, sc.z)

        self.rotation_x = float(kwargs.get("rotation_x", 0.0))
        self.rotation_y = float(kwargs.get("rotation_y", 0.0))
        self.rotation_z = float(kwargs.get("rotation_z", 0.0))
        if self.parent is not None and hasattr(self.parent, "children"):
            self.parent.children.append(self)

    @property
    def position(self) -> _FakeVec3:
        return self._pos

    @position.setter
    def position(self, val) -> None:
        if isinstance(val, (tuple, list)):
            self._pos = _FakeVec3(*val)
        else:
            self._pos = _FakeVec3(val.x, val.y, val.z)

    @property
    def x(self) -> float:
        return self._pos.x

    @property
    def y(self) -> float:
        return self._pos.y

    @property
    def z(self) -> float:
        return self._pos.z

    @property
    def scale(self) -> _FakeVec3:
        return self._scale

    @scale.setter
    def scale(self, val) -> None:
        if isinstance(val, (int, float)):
            self._scale = _FakeVec3(val, val, val)
        elif isinstance(val, (tuple, list)):
            self._scale = _FakeVec3(*val)
        else:
            self._scale = _FakeVec3(val.x, val.y, val.z)

    def setTransparency(self, mode, priority: int | None = None) -> None:
        if not self._active_api and priority is not None:
            raise TypeError("minimal stub accepts 1 arg")
        self.transparent = bool(mode)
        self.transparency_modes.append(mode)

    def setShaderInput(self, name: str, val) -> None:
        if not self._active_api:
            raise AttributeError("minimal stub has no setShaderInput")
        self.shader_inputs[name] = val

    def setDepthWrite(self, flag: bool, priority: int | None = None) -> None:
        if not self._active_api:
            raise AttributeError("minimal stub has no setDepthWrite")
        self.depth_write_calls.append(bool(flag))

    def setAttrib(self, attrib, priority: int | None = None) -> None:
        if not self._active_api:
            raise AttributeError("minimal stub has no setAttrib")
        self.attribs.append(attrib)

    def iter_descendants(self) -> list[_FakeEntity]:
        out: list[_FakeEntity] = []
        for child in self.children:
            if not child.destroyed:
                out.append(child)
                out.extend(child.iter_descendants())
        return out


class _FakeInnerPointLight:
    def __init__(self) -> None:
        self.attenuations: list[object] = []

    def setAttenuation(self, vec) -> None:
        self.attenuations.append(vec)


class _FakePointLight:
    def __init__(self, active_api: bool = True, **kwargs) -> None:
        self.color = kwargs.get("color", _FakeColor(1.0, 1.0, 1.0, 1.0))
        self.enabled = True
        self.position = (0.0, 0.0, 0.0)
        if active_api:
            self._light = _FakeInnerPointLight()


class _FakeTexture:
    def __init__(self, source) -> None:
        self.source = source
        self.filtering = None


@contextmanager
def _g3_render_stubs(*, active_shaders: bool = True):
    """스텁 유출 없이 shaders/world_renderer를 테스트하기 위한 컨텍스트 매니저."""
    managed = (
        "ursina",
        "panda3d",
        "panda3d.core",
        "voxel_frontier.render.shaders",
        "voxel_frontier.render.world_renderer",
    )
    saved_modules = {name: sys.modules.get(name) for name in managed}
    render_pkg = sys.modules.get("voxel_frontier.render")
    saved_pkg_attrs = {}
    if render_pkg is not None:
        for attr in ("shaders", "world_renderer"):
            saved_pkg_attrs[attr] = (hasattr(render_pkg, attr), getattr(render_pkg, attr, None))

    for name in managed:
        sys.modules.pop(name, None)

    stub_ursina = types.ModuleType("ursina")
    stub_ursina.Vec3 = _FakeVec3
    stub_ursina.color = _FakeColorNS
    stub_ursina.Entity = lambda **kw: _FakeEntity(active_api=active_shaders, **kw)
    stub_ursina.Mesh = lambda **kw: dict(kw)
    stub_ursina.Texture = _FakeTexture
    stub_ursina.PointLight = lambda **kw: _FakePointLight(active_api=active_shaders, **kw)

    class _FakeDirLight:
        def __init__(self, shadows: bool = False, **kwargs) -> None:
            self.shadows = shadows
            self.color = kwargs.get("color", _FakeColor(1.0, 1.0, 1.0, 1.0))
            self.target = None

        def look_at(self, target) -> None:
            self.target = target

    class _FakeAmbLight:
        def __init__(self, **kwargs) -> None:
            self.color = kwargs.get("color", _FakeColor(0.6, 0.6, 0.6, 1.0))

    def _destroy(ent) -> None:
        if ent is not None:
            ent.destroyed = True
            parent = getattr(ent, "parent", None)
            if parent is not None and hasattr(parent, "children") and ent in parent.children:
                parent.children.remove(ent)

    stub_ursina.DirectionalLight = _FakeDirLight
    stub_ursina.AmbientLight = _FakeAmbLight
    stub_ursina.destroy = _destroy
    stub_ursina.scene = types.SimpleNamespace(fog_density=None, fog_color=None)
    stub_ursina.window = types.SimpleNamespace(color=None)
    if active_shaders:
        stub_ursina.Shader = _FakeShader

    stub_p3d = types.ModuleType("panda3d")
    stub_p3d_core = types.ModuleType("panda3d.core")

    class _FakeFilename:
        @staticmethod
        def fromOsSpecific(path_str: str) -> str:
            return f"p3d://{path_str}"

    stub_p3d_core.Filename = _FakeFilename
    if active_shaders:
        stub_p3d_core.LVecBase3f = _FakeVec3
        stub_p3d_core.LVecBase4f = _FakeVec4

        class _FakeTransparencyAttrib:
            M_alpha = 2

        class _FakeColorBlendAttrib:
            M_add = 1
            O_incoming_alpha = 2
            O_one = 3

            @classmethod
            def make(cls, mode, src, dst):
                return ("ColorBlendAttrib", mode, src, dst)

        stub_p3d_core.TransparencyAttrib = _FakeTransparencyAttrib
        stub_p3d_core.ColorBlendAttrib = _FakeColorBlendAttrib
    stub_p3d.core = stub_p3d_core

    sys.modules["ursina"] = stub_ursina
    sys.modules["panda3d"] = stub_p3d
    sys.modules["panda3d.core"] = stub_p3d_core

    try:
        shaders_mod = importlib.import_module("voxel_frontier.render.shaders")
        wr_mod = importlib.import_module("voxel_frontier.render.world_renderer")
        yield types.SimpleNamespace(
            ursina=stub_ursina,
            p3d_core=stub_p3d_core,
            shaders=shaders_mod,
            world_renderer=wr_mod,
        )
    finally:
        for name, old in saved_modules.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old
        if render_pkg is not None:
            for attr, (existed, val) in saved_pkg_attrs.items():
                if existed:
                    setattr(render_pkg, attr, val)
                elif hasattr(render_pkg, attr):
                    delattr(render_pkg, attr)


def _assert_finite_vec(val) -> None:
    if isinstance(val, (int, float)):
        assert math.isfinite(float(val))
        return
    if hasattr(val, "__iter__"):
        for item in val:
            assert math.isfinite(float(item))
        return
    raise AssertionError(f"Unexpected numeric type: {type(val)}")


# ---------------------------------------------------------------------------
# F10 — Procedural Atlas v3 & Pure-PIL Helpers
# ---------------------------------------------------------------------------


def test_atlas_v3_constants_size_metadata_determinism_and_recovery(tmp_path: Path) -> None:
    assert atlas_mod.TILE_PX == 32
    assert atlas_mod.GRID == 8
    assert atlas_mod.UPSCALE == 2
    assert atlas_mod.ATLAS_VERSION == 5

    target = tmp_path / "한글폴더" / "voxel_atlas.png"
    out = atlas_mod.ensure_voxel_atlas(target)
    assert out == target
    assert target.is_file()

    with Image.open(target) as img:
        assert img.format == "PNG"
        assert img.mode == "RGBA"
        assert img.size == (512, 512)
        assert img.info.get(atlas_mod.ATLAS_VERSION_KEY) == "5"

    valid_bytes = target.read_bytes()
    mtime_before = target.stat().st_mtime_ns
    # 유효 캐시 히트 시 mtime 유지
    atlas_mod.ensure_voxel_atlas(target)
    assert target.stat().st_mtime_ns == mtime_before

    # 다른 경로에 재생성해도 바이트 단위 100% 결정적 일치
    second = tmp_path / "second_atlas.png"
    atlas_mod.ensure_voxel_atlas(second)
    assert second.read_bytes() == valid_bytes

    # 구버전(v3) 캐시 자동 재생성
    old_img = Image.new("RGBA", (256, 256), (120, 120, 120, 255))
    from PIL import PngImagePlugin

    v3_meta = PngImagePlugin.PngInfo()
    v3_meta.add_text(atlas_mod.ATLAS_VERSION_KEY, "3")
    old_img.save(target, format="PNG", pnginfo=v3_meta)
    atlas_mod.ensure_voxel_atlas(target)
    assert target.read_bytes() == valid_bytes

    # 말단 IEND 손상 복구
    target.write_bytes(valid_bytes[:-4] + b"\x00\x00\x00\x00")
    atlas_mod.ensure_voxel_atlas(target)
    assert target.read_bytes() == valid_bytes


def test_atlas_v3_all_16_tiles_craft_luminance_and_grass_side_orientation(tmp_path: Path) -> None:
    out = atlas_mod.ensure_voxel_atlas(tmp_path / "atlas.png")
    grid = atlas_mod.GRID
    tile_span = atlas_mod.TILE_PX * atlas_mod.UPSCALE  # 64px in final 512×512 PNG
    tile_signatures: set[bytes] = set()

    with Image.open(out) as img:
        for idx in range(grid * grid):
            tx = (idx % grid) * tile_span
            ty = (idx // grid) * tile_span
            crop = img.crop((tx, ty, tx + tile_span, ty + tile_span))
            pixels = list(crop.get_flattened_data())
            tile_signatures.add(crop.tobytes())
            # 모든 타일은 불투명(alpha=255)이며 단색이 아닌 풍부한 픽셀 디테일을 가진다
            assert all(p[3] == 255 for p in pixels)
            unique_rgb = {(p[0], p[1], p[2]) for p in pixels}
            assert len(unique_rgb) >= 10, f"tile {idx} lacks detail: {len(unique_rgb)} colors"

            lums = [(p[0] + p[1] + p[2]) / 3.0 for p in pixels]
            mean_lum = sum(lums) / len(lums)
            if idx in (TILE_GRASS_TOP, TILE_LEAVES, TILE_CRYSTAL, TILE_DECOR, TILE_WATER):
                assert mean_lum >= 200.0, f"tile {idx} too dark for vertex tinting: {mean_lum:.1f}"
            if idx in (TILE_ORE, TILE_CRYSTAL):
                assert max(max(p[0], p[1], p[2]) for p in pixels) >= 250

            if idx == TILE_GRASS_SIDE:
                # PIL y=0 상단(잔디 오버행)은 녹색 우세, 하단(흙 단면)은 갈색 보정(R > G)
                top_rows = [crop.getpixel((x, y)) for y in range(6) for x in range(tile_span)]
                bot_rows = [crop.getpixel((x, y)) for y in range(36, tile_span) for x in range(tile_span)]
                top_g_ratio = sum(p[1] for p in top_rows) / max(1, sum(p[0] for p in top_rows))
                bot_r_ratio = sum(p[0] for p in bot_rows) / max(1, sum(p[1] for p in bot_rows))
                assert top_g_ratio > 1.0
                assert bot_r_ratio > 1.35

    assert len(tile_signatures) == grid * grid


def test_build_radial_shadow_image_invariants_and_hostile_inputs() -> None:
    img = atlas_mod.build_radial_shadow_image()
    assert img.mode == "RGBA"
    assert img.size == (64, 64)
    assert img.tobytes() == atlas_mod.build_radial_shadow_image(64).tobytes()

    # 중앙은 어둡고 불투명, 네 모서리와 4변 테두리는 정확히 alpha == 0
    center = img.getpixel((32, 32))
    assert center[:3] == (12, 16, 26)
    assert center[3] >= 180
    for bx in range(64):
        assert img.getpixel((bx, 0))[3] == 0
        assert img.getpixel((bx, 63))[3] == 0
    for by in range(64):
        assert img.getpixel((0, by))[3] == 0
        assert img.getpixel((63, by))[3] == 0

    # 중앙에서 바깥쪽으로 단조 비증가 알파 곡선
    alphas = [img.getpixel((x, 32))[3] for x in range(32, 64)]
    assert all(alphas[i] >= alphas[i + 1] for i in range(len(alphas) - 1))

    # 적대적/경계값 크기 안전 클램핑
    for hostile in (0, -10, 1, 999999, float("nan"), float("inf"), float("-inf"), True, "bad", None):
        out = atlas_mod.build_radial_shadow_image(hostile)  # type: ignore[arg-type]
        assert out.mode == "RGBA"
        assert 4 <= out.size[0] <= 512 and out.size[0] == out.size[1]
        assert out.getpixel((0, 0))[3] == 0


def test_build_vignette_image_invariants_and_hostile_inputs() -> None:
    img = atlas_mod.build_vignette_image()
    assert img.mode == "RGBA"
    assert img.size == (128, 128)
    assert img.tobytes() == atlas_mod.build_vignette_image(128).tobytes()

    # 중앙은 완전 투명, 네 모서리는 어둡고 높은 불투명도
    assert img.getpixel((64, 64))[3] == 0
    for cx, cy in ((0, 0), (127, 0), (0, 127), (127, 127)):
        p = img.getpixel((cx, cy))
        assert p[:3] == (16, 20, 30)
        assert p[3] >= 220

    # 중앙에서 대각선 모서리 방향으로 단조 비감소 알파 곡선
    diag = [img.getpixel((64 + k, 64 + k))[3] for k in range(64)]
    assert all(diag[i] <= diag[i + 1] for i in range(len(diag) - 1))

    # G5 HUD 틴트 마스크 모드(rgb=(255,255,255)) 지원 확인
    white_mask = atlas_mod.build_vignette_image(64, rgb=(255, 255, 255))
    assert white_mask.getpixel((0, 0))[:3] == (255, 255, 255)
    assert white_mask.getpixel((32, 32))[3] == 0

    for hostile in (0, -5, 2, 10**9, float("nan"), float("inf"), False, "oops", None):
        out = atlas_mod.build_vignette_image(hostile)  # type: ignore[arg-type]
        assert out.mode == "RGBA"
        assert 4 <= out.size[0] <= 512 and out.size[0] == out.size[1]
        assert out.getpixel((out.size[0] // 2, out.size[1] // 2))[3] == 0


# ---------------------------------------------------------------------------
# F11 — GLSL 130 Shaders & Lazy Defensive Helpers
# ---------------------------------------------------------------------------


def test_shaders_glsl130_source_contracts_and_wave_parity() -> None:
    from voxel_frontier.render import shaders as sh

    for src in (sh.TERRAIN_VERTEX_GLSL, sh.TERRAIN_FRAGMENT_GLSL, sh.WATER_VERTEX_GLSL, sh.WATER_FRAGMENT_GLSL):
        assert src.startswith("#version 130\n")
        assert "#version 450" not in src
        assert "gl_FragColor" not in src
        assert "texture2D(" not in src

    # 지형 셰이더 핵심 심볼·유니폼·발광/6점광원/방사형 안개 확인
    assert "p3d_Vertex" in sh.TERRAIN_VERTEX_GLSL
    assert "p3d_Normal" in sh.TERRAIN_VERTEX_GLSL
    assert "p3d_Color" in sh.TERRAIN_VERTEX_GLSL
    assert "p3d_ModelMatrix" in sh.TERRAIN_VERTEX_GLSL
    for token in (
        "p3d_Texture0",
        "p3d_ViewMatrixInverse",
        "u_cloud_strength",
        "u_player_pos",
        "u_fog_color",
        "u_fog_range",
        "u_pl_pos0",
        "u_pl_pos5",
        "u_pl_col5",
        "0.75",
    ):
        assert token in sh.TERRAIN_FRAGMENT_GLSL

    # 수면 셰이더 WATER_WAVE_PARAMS 정확한 상수 일치 및 해안 거품/프레넬/스페큘러 확인
    for amp, kx, kz, om in WATER_WAVE_PARAMS:
        assert f"{amp:.6f}" in sh.WATER_VERTEX_GLSL
        assert f"{kx:.6f}" in sh.WATER_VERTEX_GLSL
        assert f"{kz:.6f}" in sh.WATER_VERTEX_GLSL
        assert f"{om:.6f}" in sh.WATER_VERTEX_GLSL
    for token in ("p3d_ViewMatrixInverse", "0.80", "fresnel", "u_fog_color", "u_player_pos", "u_pl_pos5"):
        assert token in sh.WATER_FRAGMENT_GLSL


def test_shaders_lazy_imports_and_empty_default_input() -> None:
    # ursina 없이도 shaders.py를 순수하게 임포트하고 None으로 안전 폴백해야 한다
    saved_u = sys.modules.pop("ursina", None)
    saved_sh = sys.modules.pop("voxel_frontier.render.shaders", None)
    try:
        sys.modules["ursina"] = None  # type: ignore[assignment]
        sh = importlib.import_module("voxel_frontier.render.shaders")
        assert sh.build_terrain_shader() is None
        assert sh.build_water_shader() is None
    finally:
        sys.modules.pop("voxel_frontier.render.shaders", None)
        if saved_u is None:
            sys.modules.pop("ursina", None)
        else:
            sys.modules["ursina"] = saved_u
        if saved_sh is not None:
            sys.modules["voxel_frontier.render.shaders"] = saved_sh

    # 활성 스텁 주입 시 빈 default_input={}으로 별개 셰이더 인스턴스를 컴파일한다
    with _g3_render_stubs(active_shaders=True) as env:
        t_sh = env.shaders.build_terrain_shader()
        w_sh = env.shaders.build_water_shader()
        assert t_sh is not None and w_sh is not None
        assert id(t_sh) != id(w_sh)
        assert t_sh.default_input == {}
        assert w_sh.default_input == {}
        assert t_sh.compiled and w_sh.compiled


def test_shaders_defensive_helpers_active_and_minimal_fallback() -> None:
    with _g3_render_stubs(active_shaders=True) as env:
        ent = _FakeEntity(active_api=True)
        env.shaders.apply_additive_blend(ent)
        assert ent.transparent is True
        assert ent.attribs and ent.attribs[-1][0] == "ColorBlendAttrib"
        assert ent.depth_write_calls[-1] is False

        env.shaders.apply_depth_write(ent, True)
        assert ent.depth_write_calls[-1] is True

        pl = _FakePointLight(active_api=True)
        env.shaders.set_point_light_attenuation(pl, 1.0, 0.08, 0.028)
        assert len(pl._light.attenuations) == 1
        att = pl._light.attenuations[0]
        assert (att.x, att.y, att.z) == pytest.approx((1.0, 0.08, 0.028))

        # 비유한 입력은 거부되고, 유한 3/4-튜플은 2-인자로 안전 전달
        assert env.shaders.set_shader_input_safe(ent, "u_bad", float("nan")) is False
        assert env.shaders.set_shader_input_safe(ent, "u_bad_vec", (1.0, float("inf"), 0.0)) is False
        assert env.shaders.set_shader_input_safe(ent, "u_ok_vec", (1.0, 2.0, 3.0)) is True
        assert "u_ok_vec" in ent.shader_inputs

    with _g3_render_stubs(active_shaders=False) as env:
        ent_min = _FakeEntity(active_api=False)
        pl_min = _FakePointLight(active_api=False)
        env.shaders.apply_additive_blend(ent_min)
        env.shaders.apply_depth_write(ent_min, False)
        env.shaders.set_point_light_attenuation(pl_min)
        env.shaders.apply_additive_blend(None)
        env.shaders.apply_depth_write(None, False)
        env.shaders.set_point_light_attenuation(None)
        assert env.shaders.build_terrain_shader() is None
        assert env.shaders.build_water_shader() is None


# ---------------------------------------------------------------------------
# F9 & F11 — Fog Tuple, PointLight Attenuation, Shaders & clear()
# ---------------------------------------------------------------------------


def test_world_renderer_fog_tuple_attenuation_and_clear_exact_rgb(tmp_path: Path) -> None:
    atlas_path = atlas_mod.ensure_voxel_atlas(tmp_path / "atlas.png")
    with _g3_render_stubs(active_shaders=True) as env:
        wr = env.world_renderer.VoxelWorldRenderer(atlas_path)
        assert env.ursina.scene.fog_density == (56.0, 118.0)
        assert wr.sun.shadows is False
        assert len(wr.light_pool) == 6
        for pl in wr.light_pool:
            assert len(pl._light.attenuations) == 1
            att = pl._light.attenuations[0]
            assert (att.x, att.y, att.z) == pytest.approx((1.0, 0.08, 0.028))

        sim = _make_sim(4242)
        sim.clock.time_of_day = 0.80
        sim.clock.raid_active = True
        wr.sync(sim, initial_burst=True)

        # clear() 시 기준 RGB + 선형 안개 튜플 정확 복원 및 풀 비활성화(재사용 가능)
        wr.clear()
        assert wr.sun.color.rgb_tuple() == pytest.approx((255 / 255.0, 248 / 255.0, 232 / 255.0))
        assert (wr.ambient.color.r, wr.ambient.color.g, wr.ambient.color.b, wr.ambient.color.a) == pytest.approx(
            (165 / 255.0, 178 / 255.0, 200 / 255.0, 1.0)
        )
        assert env.ursina.scene.fog_color.rgb_tuple() == pytest.approx((126 / 255.0, 200 / 255.0, 242 / 255.0))
        assert env.ursina.window.color.rgb_tuple() == pytest.approx((126 / 255.0, 200 / 255.0, 242 / 255.0))
        assert env.ursina.scene.fog_density == (56.0, 118.0)
        assert all(not item["ent"].enabled for item in wr._mote_pool)
        assert all(not e.enabled for e in wr._ember_pool)
        assert all(not item["ent"].enabled for item in wr._cloud_nodes)


def test_world_renderer_chunk_shaders_and_root_uniform_sync(tmp_path: Path) -> None:
    atlas_path = atlas_mod.ensure_voxel_atlas(tmp_path / "atlas.png")
    with _g3_render_stubs(active_shaders=True) as env:
        wr = env.world_renderer.VoxelWorldRenderer(atlas_path)
        sim = _make_sim(4242)
        # (0, 0) 청크에 물 블록을 확실히 보장
        sim.world.set_block(2, 10, 2, BlockId.WATER)
        sim.play_seconds = 3.25
        wr.sync(sim, initial_burst=True)

        solid_shaders = {id(s.shader) for s, _w in wr.chunk_nodes.values() if s.shader is not None}
        water_shaders = {id(w.shader) for _s, w in wr.chunk_nodes.values() if w is not None and w.shader is not None}
        assert len(solid_shaders) == 1
        assert len(water_shaders) == 1
        assert solid_shaders != water_shaders

        # world_root에 모든 핵심 유니폼이 유한 값으로 전파됨
        expected_uniforms = (
            "u_time",
            "u_sun_dir",
            "u_sun_color",
            "u_sky_ambient",
            "u_ground_ambient",
            "u_fog_color",
            "u_fog_range",
            "u_player_pos",
            "u_cloud_strength",
            "u_pl_pos0",
            "u_pl_col0",
            "u_pl_pos5",
            "u_pl_col5",
        )
        for uname in expected_uniforms:
            assert uname in wr.root.shader_inputs
            _assert_finite_vec(wr.root.shader_inputs[uname])

    # 최소 스텁(셰이더 None) 폴백에서도 예외 없이 정상 동기화
    with _g3_render_stubs(active_shaders=False) as env:
        wr = env.world_renderer.VoxelWorldRenderer(atlas_path)
        assert wr._terrain_shader is None and wr._water_shader is None
        sim = _make_sim(4242)
        wr.sync(sim, initial_burst=True)
        assert len(wr.chunk_nodes) > 0


# ---------------------------------------------------------------------------
# F12 — Living Structures, Crops, Gravestones, Atmosphere & Quality
# ---------------------------------------------------------------------------


def test_living_structures_animate_without_rebuild_and_preserve_contracts(tmp_path: Path) -> None:
    atlas_path = atlas_mod.ensure_voxel_atlas(tmp_path / "atlas.png")
    with _g3_render_stubs(active_shaders=True) as env:
        wr = env.world_renderer.VoxelWorldRenderer(atlas_path)
        sim = _make_sim(4242)
        sy = sim.world.get_surface_y(0, 0) + 1
        sim.structures.clear()

        structs = [
            StructureInstance("cf_lit", "campfire", 0, sy, 0, activated=True),
            StructureInstance("cf_off", "campfire", 2, sy, 0, activated=False),
            StructureInstance("torch_1", "torch", 4, sy, 0),
            StructureInstance("furn_1", "furnace", 6, sy, 0),
            StructureInstance("pot_1", "cooking_pot", 8, sy, 0),
            StructureInstance("obelisk_1", "waypoint_obelisk", 0, sy, 4),
            StructureInstance("ped_f", "forest_pedestal", 2, sy, 4),
            StructureInstance("ped_m", "mountain_pedestal", 4, sy, 4),
            StructureInstance("ped_c", "crystal_pedestal", 6, sy, 4),
            StructureInstance("door_1", "wood_door", 8, sy, 4, is_open=False),
            StructureInstance("turret_1", "arrow_turret", 0, sy, 8, rotation=0),
        ]
        for st in structs:
            sim.structures[(st.x, st.y, st.z)] = st

        # 포탑 조준 대상 몬스터 배치 (+X 방향)
        sim.monsters = [
            MonsterEntity(
                entity_id="m_target",
                enemy_id="slime",
                pos=Vec3(6.5, float(sy), 8.5),
                hp=30,
                max_hp=30,
            )
        ]

        sim.play_seconds = 0.1
        wr.sync(sim, initial_burst=True)

        # 7-튜플 시그니처 및 초기 상태 검증
        for st in structs:
            node, sig = wr.struct_nodes[st.struct_id]
            assert len(sig) == 7
            assert node.rotation_y == st.rotation * 90

        # 미점화 모닥불 < 점화 모닥불 밝기 합 계약
        lit_sum = sum(c.color.r + c.color.g + c.color.b for c in wr.struct_nodes["cf_lit"][0].iter_descendants())
        off_sum = sum(c.color.r + c.color.g + c.color.b for c in wr.struct_nodes["cf_off"][0].iter_descendants())
        assert off_sum < lit_sum

        # 3개 보스 제단 색상 시그니처 구별 및 unlit 자식 존재 계약
        ped_sigs = []
        for pid in ("ped_f", "ped_m", "ped_c"):
            pnode = wr.struct_nodes[pid][0]
            descs = pnode.iter_descendants()
            assert any(c.unlit for c in descs)
            ped_sigs.append(tuple(sorted((round(c.color.r, 2), round(c.color.g, 2), round(c.color.b, 2)) for c in descs)))
        assert len(set(ped_sigs)) == 3

        # 재생성 없이 불꽃/수정/포탑이 시간에 따라 애니메이션되는지 검증
        ob_root_before = wr.struct_nodes["obelisk_1"][0]
        cf_root_before = wr.struct_nodes["cf_lit"][0]
        turret_root_before = wr.struct_nodes["turret_1"][0]
        ob_crystal = wr._struct_anim["obelisk_1"]["crystal"]
        cf_flame = wr._struct_anim["cf_lit"]["flames"][0]
        turret_pivot = wr._struct_anim["turret_1"]["head_pivot"]

        rot_before = ob_crystal.rotation_y
        y_before = ob_crystal.position.y
        flame_sy_before = cf_flame.scale.y
        turret_yaw_before = turret_pivot.rotation_y

        sim.play_seconds = 0.6
        wr.sync(sim)
        assert wr.struct_nodes["obelisk_1"][0] is ob_root_before
        assert wr.struct_nodes["cf_lit"][0] is cf_root_before
        assert wr.struct_nodes["turret_1"][0] is turret_root_before
        assert ob_crystal.rotation_y != rot_before
        assert ob_crystal.position.y != y_before
        assert cf_flame.scale.y != flame_sy_before
        # +X 방향 몬스터를 향해 포탑 헤드가 양의 yaw(+90° 방향)로 회전 추적
        assert turret_pivot.rotation_y > turret_yaw_before

        # 나무 문 열림 토글 시 부드러운 경첩 보간 확인
        sim.structures[(8, sy, 4)].is_open = True
        sim.play_seconds = 0.65
        wr.sync(sim)
        mid_angle = wr._struct_anim["door_1"]["pivot"].rotation_y
        assert 0.0 < mid_angle < 85.0
        for step in range(12):
            sim.play_seconds = 0.65 + (step + 1) * 0.06
            wr.sync(sim)
        assert wr._struct_anim["door_1"]["pivot"].rotation_y == pytest.approx(85.0, abs=0.5)


def test_living_crops_and_gravestone_single_beacon_contract(tmp_path: Path) -> None:
    atlas_path = atlas_mod.ensure_voxel_atlas(tmp_path / "atlas.png")
    with _g3_render_stubs(active_shaders=True) as env:
        wr = env.world_renderer.VoxelWorldRenderer(atlas_path)
        sim = _make_sim(4242)
        sy = sim.world.get_surface_y(0, 0) + 1
        sim.crops = {(1, sy, 1): CropState("wheat", 1, sy, 1, growth=0.5, stage=2)}
        sim.gravestones = [GravestoneEntity("g_1", Vec3(3.5, float(sy), 3.5), [])]

        with patch("voxel_frontier.render.world_renderer.is_crop_hydrated", return_value=True):
            sim.play_seconds = 0.1
            wr.sync(sim, initial_burst=True)
            crop_tuple = wr.crop_nodes[(1, sy, 1)]
            assert len(crop_tuple) == 3
            crop_root_before, stage, hydrated = crop_tuple
            assert stage == 2 and hydrated is True
            stalk0 = wr._crop_stalks[(1, sy, 1)][0][0]
            sway_before = stalk0.rotation_z

            # 묘비 신호기는 scale.y >= 5.0 & transparent & unlit 조건을 정확히 1개만 만족
            groot = wr.grave_nodes["g_1"]
            beacons_before = [c for c in groot.iter_descendants() if c.scale.y >= 5.0 and c.transparent and c.unlit]
            assert len(beacons_before) == 1
            beacon_h_before = beacons_before[0].scale.y

            sim.play_seconds = 0.9
            wr.sync(sim)
            # 작물 루트 재생성 없이 흔들림 애니메이션 동작
            assert wr.crop_nodes[(1, sy, 1)][0] is crop_root_before
            assert stalk0.rotation_z != sway_before

            # 묘비 신호기 펄스 후에도 정확히 1개 유지
            beacons_after = [c for c in groot.iter_descendants() if c.scale.y >= 5.0 and c.transparent and c.unlit]
            assert len(beacons_after) == 1
            assert beacons_after[0].scale.y != beacon_h_before


def test_biome_motes_clouds_sky_and_zero_node_leak(tmp_path: Path) -> None:
    atlas_path = atlas_mod.ensure_voxel_atlas(tmp_path / "atlas.png")
    with _g3_render_stubs(active_shaders=True) as env:
        wr = env.world_renderer.VoxelWorldRenderer(atlas_path)
        sim = _make_sim(4242)
        sim.clock.time_of_day = 0.25
        sim.play_seconds = 1.0
        wr.sync(sim, initial_burst=True)

        # 초기 동기화 후 월드 루트 하위 노드 수가 충분함
        base_nodes = len(wr.root.iter_descendants())
        assert base_nodes > len(wr.chunk_nodes) + 5

        # 정오에는 별 숨김, 야간(0.80)에는 별 표시
        assert all(not s.enabled for s, _, _, _ in wr._sky_stars)
        cloud_x_before = wr._cloud_nodes[0]["ent"].position.x

        # 바이옴별 대기 입자 색상 변별 확인
        biome_colors: dict[str, tuple[float, float, float]] = {}
        for label, biome, tod in (
            ("meadow_day", BiomeId.MEADOW_RIVER, 0.25),
            ("meadow_night", BiomeId.MEADOW_RIVER, 0.80),
            ("forest", BiomeId.FOREST, 0.25),
            ("mountain", BiomeId.ROCK_SNOW_MOUNTAIN, 0.25),
            ("crystal", BiomeId.ANCIENT_CRYSTAL, 0.25),
        ):
            sim.clock.time_of_day = tod
            sim.play_seconds += 0.5
            with patch.object(sim.world, "get_biome", return_value=biome):
                wr.sync(sim)
            mote0 = wr._mote_pool[0]["ent"]
            assert mote0.enabled is True
            biome_colors[label] = (round(mote0.color.r, 2), round(mote0.color.g, 2), round(mote0.color.b, 2))
            if label == "meadow_night":
                assert all(s.enabled for s, _, _, _ in wr._sky_stars)

        assert len(set(biome_colors.values())) == 5
        assert wr._cloud_nodes[0]["ent"].position.x != cloud_x_before

        # 50프레임 연속 sync 후 노드 누수 0개
        for i in range(50):
            sim.play_seconds += 0.05
            wr.sync(sim)
        after_nodes = len(wr.root.iter_descendants())
        assert after_nodes == base_nodes


def test_set_quality_high_medium_and_invalid_inputs(tmp_path: Path) -> None:
    atlas_path = atlas_mod.ensure_voxel_atlas(tmp_path / "atlas.png")
    with _g3_render_stubs(active_shaders=True) as env:
        wr = env.world_renderer.VoxelWorldRenderer(atlas_path)
        sim = _make_sim(4242)
        sim.clock.time_of_day = 0.25
        wr.sync(sim, initial_burst=True)

        assert wr.quality == "high"
        assert sum(1 for item in wr._mote_pool if item["ent"].enabled) == env.world_renderer.MAX_AMBIENT_MOTES_HIGH
        assert wr.root.shader_inputs["u_cloud_strength"] > 0.5

        wr.set_quality("medium")
        assert wr.quality == "medium"
        assert wr.root.shader_inputs["u_cloud_strength"] == 0.0
        assert sum(1 for item in wr._mote_pool if item["ent"].enabled) == env.world_renderer.MAX_AMBIENT_MOTES_MEDIUM
        assert sum(1 for item in wr._cloud_nodes if item["ent"].enabled) == env.world_renderer.NUM_CLOUD_CLUSTERS_MEDIUM

        # 잘못된 입력은 무시되고 현재 품질 유지
        for bad in ("ultra", "", "  ", 123, None):
            wr.set_quality(bad)  # type: ignore[arg-type]
            assert wr.quality == "medium"

        wr.set_quality("HIGH")
        assert wr.quality == "high"

        # object.__new__ 부분 인스턴스에서도 안전 동작
        partial = object.__new__(env.world_renderer.VoxelWorldRenderer)
        assert partial.quality == "high"
        partial.set_quality("medium")
        assert partial.quality == "medium"


# ---------------------------------------------------------------------------
# Adversarial & AST Hygiene
# ---------------------------------------------------------------------------


def test_partial_object_new_and_hostile_nonfinite_inputs(tmp_path: Path) -> None:
    atlas_path = atlas_mod.ensure_voxel_atlas(tmp_path / "atlas.png")
    with _g3_render_stubs(active_shaders=True) as env:
        # 정확히 5개 속성만 가진 object.__new__ 부분 픽스처에서 _sync_lighting 안전 동작 + RuntimeError 전파 보존
        partial = object.__new__(env.world_renderer.VoxelWorldRenderer)
        partial.sun = env.ursina.DirectionalLight(shadows=False)
        partial.ambient = env.ursina.AmbientLight()
        partial.light_pool = []
        partial.struct_nodes = {}
        partial._flame_flicker_phase = {}

        sim = _make_sim(4242)
        partial._sync_lighting(sim)

        with patch.object(sim.world, "get_biome", side_effect=RuntimeError("boom")):
            with pytest.raises(RuntimeError, match="boom"):
                partial._sync_lighting(sim)

        # 비유한/초대형 입력에서도 모든 노드 좌표와 셰이더 유니폼이 유한 값으로 안전 유지
        wr = env.world_renderer.VoxelWorldRenderer(atlas_path)
        sy = sim.world.get_surface_y(0, 0) + 1
        sim.structures[(0, sy, 0)] = StructureInstance("t_hostile", "arrow_turret", 0, sy, 0)
        sim.monsters = [MonsterEntity("m_nan", "slime", Vec3(float("nan"), float("inf"), 1e308), hp=10, max_hp=10)]
        for bad_t in (float("nan"), float("inf"), float("-inf"), 1e308, 10**400):
            sim.clock.time_of_day = bad_t  # type: ignore[assignment]
            sim.play_seconds = bad_t  # type: ignore[assignment]
            sim.player.pos = Vec3(float("nan"), float("inf"), float("-inf"))
            wr._sync_lighting(sim)
            wr._animate_world(sim)
            for uname, val in wr.root.shader_inputs.items():
                _assert_finite_vec(val)
            for item in wr._mote_pool:
                if item["ent"].enabled:
                    _assert_finite_vec(item["ent"].position)


def test_load_atlas_texture_simple_namespace_stub_and_error_contract(tmp_path: Path) -> None:
    atlas_path = atlas_mod.ensure_voxel_atlas(tmp_path / "atlas.png")
    resolved_path = Path(str(atlas_path.resolve()))

    # F-01: Texture = types.SimpleNamespace (TexturePool 미존재)에서도 __init__가 정상 완료
    with _g3_render_stubs(active_shaders=True) as env:
        with patch.object(env.world_renderer, "Texture", types.SimpleNamespace):
            wr = env.world_renderer.VoxelWorldRenderer(atlas_path)
            assert isinstance(wr.atlas, types.SimpleNamespace)
            assert wr.atlas.path == resolved_path
            assert wr.atlas._cached_image is None
            assert wr.atlas.filtering is None

    # F-01: Texture = types.SimpleNamespace + TexturePool 존재 조합에서도 정상 완료
    with _g3_render_stubs(active_shaders=True) as env:
        pool_calls: list[object] = []

        class _FakeTexturePool:
            @staticmethod
            def loadTexture(p3d_path):
                pool_calls.append(p3d_path)
                return ("panda_tex", p3d_path)

        env.p3d_core.TexturePool = _FakeTexturePool
        with patch.object(env.world_renderer, "Texture", types.SimpleNamespace):
            wr = env.world_renderer.VoxelWorldRenderer(atlas_path)
            assert pool_calls
            assert isinstance(wr.atlas, types.SimpleNamespace)
            assert wr.atlas.path == resolved_path
            assert wr.atlas._cached_image is None
            assert wr.atlas.filtering is None

    # 기존 오류 계약 보존: AttributeError / OSError / ValueError -> RuntimeError("아틀라스 텍스처 로드 실패: ...")
    with _g3_render_stubs(active_shaders=True) as env:
        for exc_type in (AttributeError, OSError, ValueError):
            with patch.object(env.world_renderer, "Texture", side_effect=exc_type("broken")):
                with pytest.raises(RuntimeError, match="아틀라스 텍스처 로드 실패"):
                    env.world_renderer.VoxelWorldRenderer(atlas_path)


def test_turret_ignores_nonfinite_and_invalid_monster_hp(tmp_path: Path) -> None:
    atlas_path = atlas_mod.ensure_voxel_atlas(tmp_path / "atlas.png")
    with _g3_render_stubs(active_shaders=True) as env:
        wr_mod = env.world_renderer
        # F-02b: 숫자 문자열·바이트는 비수치로 거부되어 폴백/0 반환
        assert wr_mod._safe_finite("100", 0.0) == 0.0
        assert wr_mod._safe_finite(b"100", 0.0) == 0.0
        assert wr_mod._safe_finite("5.5", -1.0) == -1.0
        assert wr_mod._clamp_byte("100") == 0
        assert wr_mod._clamp_byte(b"100") == 0
        assert wr_mod._clamp_byte(100) == 100

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        sim = _make_sim(4242)
        sy = sim.world.get_surface_y(0, 0) + 1
        sim.structures.clear()
        sim.structures[(0, sy, 0)] = StructureInstance("t_guard", "arrow_turret", 0, sy, 0, rotation=0)

        # F-02 / F-02b: NaN / None / bool / 문자열·바이트 / ±Inf / 0 / 음수 / 초대형 정수 hp 및 문자열 pos 몬스터는 추적 제외
        sim.monsters = [
            MonsterEntity("m_nan", "slime", Vec3(5.5, float(sy), 0.5), hp=float("nan"), max_hp=10),  # type: ignore[arg-type]
            MonsterEntity("m_none", "slime", Vec3(5.5, float(sy), 0.5), hp=None, max_hp=10),  # type: ignore[arg-type]
            MonsterEntity("m_bool_t", "slime", Vec3(5.5, float(sy), 0.5), hp=True, max_hp=10),  # type: ignore[arg-type]
            MonsterEntity("m_bool_f", "slime", Vec3(5.5, float(sy), 0.5), hp=False, max_hp=10),  # type: ignore[arg-type]
            MonsterEntity("m_str_bad", "slime", Vec3(5.5, float(sy), 0.5), hp="bad", max_hp=10),  # type: ignore[arg-type]
            MonsterEntity("m_str_num", "slime", Vec3(5.5, float(sy), 0.5), hp="100", max_hp=10),  # type: ignore[arg-type]
            MonsterEntity("m_bytes_num", "slime", Vec3(5.5, float(sy), 0.5), hp=b"100", max_hp=10),  # type: ignore[arg-type]
            MonsterEntity("m_inf", "slime", Vec3(5.5, float(sy), 0.5), hp=float("inf"), max_hp=10),  # type: ignore[arg-type]
            MonsterEntity("m_ninf", "slime", Vec3(5.5, float(sy), 0.5), hp=-float("inf"), max_hp=10),  # type: ignore[arg-type]
            MonsterEntity("m_zero", "slime", Vec3(5.5, float(sy), 0.5), hp=0.0, max_hp=10),
            MonsterEntity("m_neg", "slime", Vec3(5.5, float(sy), 0.5), hp=-5.0, max_hp=10),
            MonsterEntity("m_big", "slime", Vec3(5.5, float(sy), 0.5), hp=10**400, max_hp=10),  # type: ignore[arg-type]
            MonsterEntity("m_str_pos", "slime", Vec3("5.5", float(sy), "0.5"), hp=50.0, max_hp=50.0),  # type: ignore[arg-type]
        ]

        sim.play_seconds = 0.0
        wr.sync(sim, initial_burst=True)
        for step in range(1, 20):
            sim.play_seconds = step * 0.08
            wr.sync(sim)
        turret_pivot = wr._struct_anim["t_guard"]["head_pivot"]
        assert math.isfinite(turret_pivot.rotation_y)
        # 유휴 스캔 범위(±16°) 내에 머물며 +90° 방향 몬스터를 조준하지 않아야 한다
        assert abs(turret_pivot.rotation_y) <= 16.5

        # F-02c: sim.monsters = None 또는 비이터러블에서도 _animate_structures가 예외 없이 안전 동작
        sim.monsters = None  # type: ignore[assignment]
        sim.play_seconds = 1.8
        wr._animate_structures(sim, 1.8, 0.05)
        assert math.isfinite(turret_pivot.rotation_y)
        assert abs(turret_pivot.rotation_y) <= 16.5

        sim.monsters = 12345  # type: ignore[assignment]
        wr._animate_structures(sim, 1.9, 0.05)
        assert math.isfinite(turret_pivot.rotation_y)

        # 정상 양수 hp 몬스터 추가 시에는 +X(+90°) 방향으로 정상 추적
        sim.monsters = [MonsterEntity("m_live", "slime", Vec3(5.5, float(sy), 0.5), hp=25, max_hp=25)]
        for step in range(20, 40):
            sim.play_seconds = step * 0.08
            wr.sync(sim)
        assert turret_pivot.rotation_y > 60.0


def test_clear_preserves_medium_quality_and_resets_lighting_state(tmp_path: Path) -> None:
    atlas_path = atlas_mod.ensure_voxel_atlas(tmp_path / "atlas.png")
    with _g3_render_stubs(active_shaders=True) as env:
        wr = env.world_renderer.VoxelWorldRenderer(atlas_path)
        sim = _make_sim(4242)
        wr.set_quality("medium")
        sim.clock.time_of_day = 0.80  # 야간 (intensity ~= 0.30)
        sim.play_seconds = 12.0
        with patch.object(sim.world, "get_biome", return_value=BiomeId.FOREST):
            wr.sync(sim, initial_burst=True)

        assert wr.quality == "medium"
        assert wr._last_biome == BiomeId.FOREST
        assert wr._last_intensity < 0.5

        # F-03: clear() 후 medium 품질의 u_cloud_strength=0.0 유지 + 조명 캐시 상태 초기화
        wr.clear()
        assert wr.quality == "medium"
        assert wr.root.shader_inputs["u_cloud_strength"] == pytest.approx(0.0)
        assert wr._last_biome == BiomeId.MEADOW_RIVER
        assert wr._last_intensity == pytest.approx(1.0)
        assert wr._last_tod == pytest.approx(0.25)
        assert wr._last_sky == pytest.approx((0.494, 0.784, 0.949))

        # 이후 set_quality("high") 호출 시 야간 잔류 intensity(0.30)가 아닌 1.0으로 깔끔히 복원
        wr.set_quality("high")
        assert wr.root.shader_inputs["u_cloud_strength"] == pytest.approx(1.0)

        # high 품질 상태에서의 clear()는 u_cloud_strength=1.0 유지
        wr.clear()
        assert wr.root.shader_inputs["u_cloud_strength"] == pytest.approx(1.0)


def test_set_shader_input_safe_handles_bigint_overflow_and_mixed_hostile_vectors() -> None:
    with _g3_render_stubs(active_shaders=True) as env:
        ent = _FakeEntity(active_api=True)
        # M-01: Python 임의 정밀도 초대형 정수(10**400)가 OverflowError 없이 안전 거부됨
        assert env.shaders.set_shader_input_safe(ent, "u_big", 10**400) is False
        assert env.shaders.set_shader_input_safe(ent, "u_neg_big", -(10**400)) is False
        assert env.shaders.set_shader_input_safe(ent, "u_big_v3", (10**400, 0.0, 0.0)) is False
        assert env.shaders.set_shader_input_safe(ent, "u_mix_v3", (10**400, float("nan"), float("inf"))) is False
        assert env.shaders.set_shader_input_safe(ent, "u_big_v4", (0.0, 0.0, 0.0, 10**400)) is False
        assert env.shaders.set_shader_input_safe(ent, "u_str_v3", ("1.0", 2.0, 3.0)) is False
        assert env.shaders.set_shader_input_safe(ent, "u_bool_v4", (True, 0.0, 0.0, 1.0)) is False

        # M-02: None / 문자열 / 바이트 / 비지원 길이 튜플(1·2·5-튜플) / 임의 객체는 스텁으로도 전달하지 않고 False 반환
        assert env.shaders.set_shader_input_safe(ent, "u_none", None) is False
        assert env.shaders.set_shader_input_safe(ent, "u_str", "bad") is False
        assert env.shaders.set_shader_input_safe(ent, "u_num_str", "100") is False
        assert env.shaders.set_shader_input_safe(ent, "u_bytes", b"100") is False
        assert env.shaders.set_shader_input_safe(ent, "u_v1", (1.0,)) is False
        assert env.shaders.set_shader_input_safe(ent, "u_v2_nan", (float("nan"), 1.0)) is False
        assert env.shaders.set_shader_input_safe(ent, "u_v2", (1.0, 2.0)) is False
        assert env.shaders.set_shader_input_safe(ent, "u_v5", (1.0, 2.0, 3.0, 4.0, 5.0)) is False
        assert env.shaders.set_shader_input_safe(ent, "u_obj", object()) is False
        assert env.shaders.set_shader_input_safe(ent, "u_nan_vec3", Vec3(float("nan"), 1.0, 2.0)) is False
        assert ent.shader_inputs == {}

        assert env.shaders.set_shader_input_safe(ent, "u_ok_s", 2.5) is True
        assert env.shaders.set_shader_input_safe(ent, "u_ok_bool", True) is True
        assert env.shaders.set_shader_input_safe(ent, "u_ok_v3", (1, 2, 3)) is True
        assert env.shaders.set_shader_input_safe(ent, "u_ok_v4", (1, 2, 3, 4)) is True
        assert env.shaders.set_shader_input_safe(ent, "u_ok_vec3_obj", Vec3(1.5, 2.5, 3.5)) is True
        assert ent.shader_inputs["u_ok_s"] == pytest.approx(2.5)
        assert ent.shader_inputs["u_ok_bool"] == pytest.approx(1.0)

        # M-02: update_world_shader_inputs의 fog_range가 극단값(1e308, 음수)에서도 float32 안전 범위 [0, 1e6]으로 클램프됨
        env.shaders.update_world_shader_inputs(
            ent,
            time_sec=1.0,
            sun_dir=(0.0, 1.0, 0.0),
            sun_color=(1.0, 1.0, 1.0),
            sky_ambient=(0.6, 0.7, 0.8),
            ground_ambient=(0.3, 0.3, 0.3),
            fog_color=(0.5, 0.7, 0.9),
            player_pos=(0.0, 10.0, 0.0),
            fog_range=(1e308, 1e308),
        )
        fr_hi = ent.shader_inputs["u_fog_range"]
        assert 0.0 <= fr_hi.x <= 1e6 and 0.0 <= fr_hi.y <= 1e6
        assert fr_hi.y >= fr_hi.x + 1.0

        env.shaders.update_world_shader_inputs(
            ent,
            time_sec=1.0,
            sun_dir=(0.0, 1.0, 0.0),
            sun_color=(1.0, 1.0, 1.0),
            sky_ambient=(0.6, 0.7, 0.8),
            ground_ambient=(0.3, 0.3, 0.3),
            fog_color=(0.5, 0.7, 0.9),
            player_pos=(0.0, 10.0, 0.0),
            fog_range=(-50.0, -10.0),
        )
        fr_lo = ent.shader_inputs["u_fog_range"]
        assert 0.0 <= fr_lo.x <= 1e6 and 0.0 <= fr_lo.y <= 1e6
        assert fr_lo.y >= fr_lo.x + 1.0


def test_g3_ast_hygiene_security_and_no_shadow_crash() -> None:
    g3_files = (
        RENDER_DIR / "atlas.py",
        RENDER_DIR / "shaders.py",
        RENDER_DIR / "world_renderer.py",
    )
    banned_calls = {"__import__", "exec", "eval"}
    banned_modules = {"numpy", "pickle", "_pickle", "cPickle", "marshal", "shelve", "runpy"}
    allowed_pil = {"Image", "ImageDraw", "PngImagePlugin"}

    # src/ 내부에 외부 .glsl/.vert/.frag 파일이 없어야 한다(PyInstaller 인라인 유지)
    for ext in ("*.glsl", "*.vert", "*.frag"):
        assert list((REPO_ROOT / "src").rglob(ext)) == []

    for path in g3_files:
        text = path.read_text(encoding="utf-8")
        assert "[v0." not in text and "[v1." not in text
        assert "lit_with_shadows_shader" not in text
        assert "shadows=True" not in text

        tree = ast.parse(text, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_mod = alias.name.split(".")[0]
                    assert root_mod not in banned_modules
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_mod = node.module.split(".")[0]
                assert root_mod not in banned_modules
                if path.name == "atlas.py" and root_mod == "PIL":
                    for alias in node.names:
                        assert alias.name in allowed_pil
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in banned_calls

        # atlas.py와 shaders.py는 모듈 최상위에서 ursina/panda3d/direct를 임포트하지 않는다
        if path.name in ("atlas.py", "shaders.py"):
            for top_node in tree.body:
                if isinstance(top_node, ast.Import):
                    for alias in top_node.names:
                        assert alias.name.split(".")[0] not in {"ursina", "panda3d", "direct"}
                elif isinstance(top_node, ast.ImportFrom) and top_node.module:
                    assert top_node.module.split(".")[0] not in {"ursina", "panda3d", "direct"}


def test_g3_stub_harness_leaves_zero_sys_modules_leak() -> None:
    before_keys = set(sys.modules.keys())
    with _g3_render_stubs(active_shaders=True):
        pass
    assert set(sys.modules.keys()) == before_keys
