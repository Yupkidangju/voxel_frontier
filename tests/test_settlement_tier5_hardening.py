"""Final Milestone F16 Tier 5 정착지·경제·안전지대·HUD·렌더 적대적 강화 회귀 테스트.

Phase 2 White-Box Challenger 1·2 및 2차 검증(V1)이 식별한 결함(`C1-B1`..`C1-B9`,
`C2-B1`..`C2-B7`, `V1-B1`..`V1-B5`)과 적대적 커버리지 공백(`C1-G1`..`C1-G9`,
`C2-G1`..`C2-G8`)을 자급자족 단위·통합 회귀 테스트로 영구 고정한다.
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
from typing import Any

import pytest

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    CURRENT_SCHEMA_VERSION,
    DayPhase,
    GameMode,
    InputState,
    ItemStack,
    MAX_DAY_NUMBER,
    SEA_LEVEL,
    StructureInstance,
    Vec3,
    WORLD_HEIGHT,
    WorldMeta,
)
from voxel_frontier.data.catalog import tr
from voxel_frontier.game import (
    bosses,
    defense,
    landmarks,
    lifestyle,
    persistence,
    settlements_runtime,
    transport,
)
from voxel_frontier.game.entities import (
    CropState,
    DropEntity,
    GravestoneEntity,
    MonsterEntity,
    NpcEntity,
    ProjectileEntity,
    VehicleEntity,
)
from voxel_frontier.game.save_store import SaveStore
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.generator import WorldGenerator
from voxel_frontier.world.settlements import build_settlement_plan


REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_meta(slot_id: str = "t5_settle", seed: int = 4242) -> WorldMeta:
    now = "2026-12-27T00:00:00+00:00"
    return WorldMeta(CURRENT_SCHEMA_VERSION, slot_id, "Tier5Settlement", seed, now, now, 1, 0.25, 0.0)


def _make_sim(seed: int = 4242, slot_id: str = "t5_settle") -> SimulationEngine:
    sim = SimulationEngine(_make_meta(slot_id=slot_id, seed=seed), None)
    sim.mode = GameMode.PLAYING
    return sim


# ---------------------------------------------------------------------------
# 자급자족 Strict Ursina 8.3.0 / Panda3D 스텁 (sys.modules 및 부모 속성 무누수)
# ---------------------------------------------------------------------------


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


class _StubColorNS:
    clear = _StubColor(0.0, 0.0, 0.0, 0.0)
    white = _StubColor(1.0, 1.0, 1.0, 1.0)

    @staticmethod
    def hex(h: str) -> _StubColor:
        s = h.strip().lstrip("#")
        if len(s) == 6:
            return _StubColor(int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0, 1.0)
        return _StubColor(1.0, 1.0, 1.0, 1.0)

    @staticmethod
    def rgba(r: float, g: float, b: float, a: float = 1.0) -> _StubColor:
        return _StubColor(r, g, b, a)

    @staticmethod
    def rgb32(r: int, g: int, b: int) -> _StubColor:
        return _StubColor(r / 255.0, g / 255.0, b / 255.0, 1.0)

    @staticmethod
    def rgba32(r: int, g: int, b: int, a: int = 255) -> _StubColor:
        return _StubColor(r / 255.0, g / 255.0, b / 255.0, a / 255.0)


class _StubTexture:
    def __init__(self, img: Any = None) -> None:
        self._cached_image = img
        self.filtering: Any = None
        self.apply_count = 0

    def apply(self) -> None:
        self.apply_count += 1


class _StubMesh:
    def __init__(self, **kwargs: Any) -> None:
        self.vertices = list(kwargs.get("vertices", ()))
        self.triangles = list(kwargs.get("triangles", ()))
        self.normals = list(kwargs.get("normals", ()))
        self.uvs = list(kwargs.get("uvs", ()))
        self.colors = list(kwargs.get("colors", ()))
        self.mode = kwargs.get("mode", "triangle")


class _StubNode:
    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        self.parent = parent
        self.children: list[_StubNode] = []
        self.destroyed = False
        self.enabled = kwargs.get("enabled", True)
        self.visible = kwargs.get("visible", True)
        self.name = kwargs.get("name", "")
        self.model = kwargs.get("model")
        self.texture = kwargs.get("texture")
        self.color = kwargs.get("color", _StubColorNS.white)
        self.text_color = kwargs.get("text_color", _StubColorNS.white)
        self.disabled = bool(kwargs.get("disabled", False))
        self.on_click = kwargs.get("on_click", None)
        self.position = kwargs.get("position", (0.0, 0.0, 0.0))
        self.scale = kwargs.get("scale", (1.0, 1.0, 1.0))
        self.rotation = kwargs.get("rotation", (0.0, 0.0, 0.0))
        self.background: Any = None
        self._text_val = str(kwargs["text"]) if "text" in kwargs else ""
        if kwargs.get("background"):
            self.background = _StubNode(parent=self, color=_StubColor(0.0, 0.0, 0.0, 0.66))
        if parent is not None and hasattr(parent, "children"):
            parent.children.append(self)

    @property
    def text(self) -> str:
        return self._text_val

    @text.setter
    def text(self, val: str) -> None:
        self._text_val = str(val)

    @property
    def position(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)

    @position.setter
    def position(self, val: Any) -> None:
        if isinstance(val, (tuple, list)):
            self.x = float(val[0]) if len(val) > 0 else 0.0
            self.y = float(val[1]) if len(val) > 1 else 0.0
            self.z = float(val[2]) if len(val) > 2 else 0.0
        elif hasattr(val, "x"):
            self.x, self.y, self.z = float(val.x), float(val.y), float(val.z)
        else:
            self.x = self.y = self.z = 0.0

    @property
    def scale(self) -> tuple[float, float, float]:
        return (self.scale_x, self.scale_y, self.scale_z)

    @scale.setter
    def scale(self, val: Any) -> None:
        if isinstance(val, (tuple, list)):
            self.scale_x = float(val[0]) if len(val) > 0 else 1.0
            self.scale_y = float(val[1]) if len(val) > 1 else self.scale_x
            self.scale_z = float(val[2]) if len(val) > 2 else 1.0
        else:
            self.scale_x = self.scale_y = self.scale_z = float(val)

    def create_background(self, padding: tuple[float, float] = (0.025, 0.010), color: Any = None, **kwargs: Any) -> None:
        if self.background is None:
            self.background = _StubNode(parent=self, color=color or _StubColor(0.0, 0.0, 0.0, 0.66))

    def setTransparency(self, val: Any) -> None:
        self._transparency = val

    def setDepthWrite(self, val: Any) -> None:
        self._depth_write = val

    def setBin(self, *args: Any) -> None:
        self._bin = args

    def setAttrib(self, *args: Any) -> None:
        self._attrib = args

    def look_at(self, *args: Any) -> None:
        self._look_at = args


class _StubText(_StubNode):
    default_font: Any = None
    default_resolution: Any = None
    size = 0.025


class _StrictUrsina8Button(_StubNode):
    """실제 Ursina 8.3.0 Entity.on_click_setter(ursina/entity.py:478)의 TypeError 계약을 재현한다."""

    def __init__(self, parent: Any = None, **kwargs: Any) -> None:
        if "on_click" in kwargs and not callable(kwargs["on_click"]):
            raise TypeError(f"on_click must be a callabe, not {type(kwargs['on_click'])}")
        super().__init__(parent=parent, **kwargs)


class _StubInputField(_StubNode):
    pass


def _stub_destroy(node: Any) -> None:
    if node is None:
        return
    node.destroyed = True
    parent = getattr(node, "parent", None)
    if parent is not None and hasattr(parent, "children") and node in parent.children:
        parent.children.remove(node)


@contextmanager
def _strict_render_stubs():
    """엄격한 Ursina 8.x 스텁을 주입하고 종료 시 sys.modules·패키지 속성을 무누수 복원한다."""
    mod_names = (
        "ursina",
        "panda3d",
        "panda3d.core",
        "voxel_frontier.render.ui_theme",
        "voxel_frontier.render.shaders",
        "voxel_frontier.render.mesh_builders",
        "voxel_frontier.render.vfx",
        "voxel_frontier.render.hud",
        "voxel_frontier.render.world_renderer",
    )
    saved_mods = {name: sys.modules.get(name) for name in mod_names}
    render_attrs = ("ui_theme", "shaders", "mesh_builders", "vfx", "hud", "world_renderer")
    render_pkg = sys.modules.get("voxel_frontier.render")
    saved_render_attrs = (
        {attr: render_pkg.__dict__[attr] for attr in render_attrs if attr in render_pkg.__dict__}
        if render_pkg is not None
        else {}
    )
    try:
        ursina_mod = types.ModuleType("ursina")
        ursina_mod.Entity = _StubNode
        ursina_mod.Text = _StubText
        ursina_mod.Button = _StrictUrsina8Button
        ursina_mod.InputField = _StubInputField
        ursina_mod.Texture = _StubTexture
        ursina_mod.Mesh = _StubMesh
        ursina_mod.Vec3 = _StubVec3
        ursina_mod.color = _StubColorNS
        ursina_mod.camera = SimpleNamespace(
            ui=_StubNode(),
            position=_StubVec3(0.0, 20.0, 0.0),
            rotation=_StubVec3(45.0, 45.0, 0.0),
        )
        ursina_mod.destroy = _stub_destroy
        ursina_mod.DirectionalLight = _StubNode
        ursina_mod.AmbientLight = _StubNode
        ursina_mod.PointLight = _StubNode
        ursina_mod.Shader = SimpleNamespace(load=lambda **kw: None)
        ursina_mod.load_texture = lambda *a, **kw: _StubTexture()
        ursina_mod.scene = SimpleNamespace(fog_color=None, fog_density=None)
        ursina_mod.window = SimpleNamespace(color=_StubColor(0.0, 0.0, 0.0, 1.0))

        p3d_mod = types.ModuleType("panda3d")
        p3d_core = types.ModuleType("panda3d.core")

        class _StubFilename:
            @staticmethod
            def fromOsSpecific(p: str) -> str:
                return str(p)

        p3d_core.Filename = _StubFilename
        p3d_core.TransparencyAttrib = SimpleNamespace(MAlpha=1, MDual=2, MNone=0)
        p3d_core.ColorBlendAttrib = SimpleNamespace(
            MAdd=1,
            OIncomingAlpha=2,
            OOne=3,
            make=lambda *a, **kw: ("blend", a, kw),
        )
        p3d_mod.core = p3d_core

        sys.modules["ursina"] = ursina_mod
        sys.modules["panda3d"] = p3d_mod
        sys.modules["panda3d.core"] = p3d_core
        for m in (
            "voxel_frontier.render.ui_theme",
            "voxel_frontier.render.shaders",
            "voxel_frontier.render.mesh_builders",
            "voxel_frontier.render.vfx",
            "voxel_frontier.render.hud",
            "voxel_frontier.render.world_renderer",
        ):
            sys.modules.pop(m, None)

        ui_theme = importlib.import_module("voxel_frontier.render.ui_theme")
        hud_mod = importlib.import_module("voxel_frontier.render.hud")
        wr_mod = importlib.import_module("voxel_frontier.render.world_renderer")
        yield SimpleNamespace(ursina=ursina_mod, ui_theme=ui_theme, hud=hud_mod, world_renderer=wr_mod)
    finally:
        for name, old in saved_mods.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old
        render_pkg_after = sys.modules.get("voxel_frontier.render")
        if render_pkg_after is not None:
            for attr in render_attrs:
                if attr in saved_render_attrs:
                    render_pkg_after.__dict__[attr] = saved_render_attrs[attr]
                else:
                    render_pkg_after.__dict__.pop(attr, None)


def _make_stub_hud(hud_mod: Any) -> Any:
    return hud_mod.HudController(
        on_start_menu=lambda: None,
        on_load_world=lambda sid: None,
        on_create_world=lambda name, seed: None,
        on_delete_world=lambda sid: None,
        on_resume=lambda: None,
        on_save_now=lambda: None,
        on_to_title=lambda: None,
        on_quit=lambda: None,
        on_respawn=lambda: None,
        on_inv_click=lambda s, i: None,
        on_chest_click=lambda i: None,
        on_craft=lambda rid: None,
        on_select_hotbar=lambda i: None,
        on_use_skill=lambda s: None,
        on_unequip=lambda k: None,
        on_upgrade_gear=lambda k: None,
        on_deposit_all=lambda: None,
        on_waypoint_teleport=lambda sid: None,
        on_shop_buy=lambda iid, qty: None,
        on_shop_sell=lambda iid, qty: None,
        on_portal_travel=lambda sid: None,
        on_inn_rest=lambda sid, morning: None,
    )


# ---------------------------------------------------------------------------
# C1-G1: 극한 시드 월드 생성·도로·다리·행인/보트 통과 불변식
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [-1, -(2**31), -(2**63), 0, 2**63 - 1, 2**128])
def test_t5_c1_g1_extreme_seeds_worldgen_invariants(seed: int) -> None:
    """극한 시드에서 거점 개수·안티클럼핑·스폰 성역·도로·다리·보트 통과·적대적 쿼리를 검증한다."""
    gen = WorldGenerator(seed)
    plan = build_settlement_plan(seed, gen)
    # 동일 시드 재호출 결정론성 검증
    assert plan is build_settlement_plan(seed, gen)

    cities = [s for s in plan.settlements if s.kind == "city"]
    villages = [s for s in plan.settlements if s.kind == "village"]
    inns = [s for s in plan.settlements if s.kind == "inn"]
    assert len(cities) >= 2
    assert len(villages) >= 4
    assert len(inns) >= 2

    # 안티클럼핑 & 안전지대 비중첩
    for i, a in enumerate(plan.settlements):
        for b in plan.settlements[i + 1 :]:
            d = math.hypot(a.center_x - b.center_x, a.center_z - b.center_z)
            assert d > a.safe_radius + b.safe_radius + 6.0
            if a.kind == "city" and b.kind == "city":
                assert d >= 150.0
            elif a.kind in ("city", "village") and b.kind in ("city", "village"):
                assert d >= 85.0
            elif a.kind == "inn" and b.kind == "inn":
                assert d >= 60.0
            else:
                assert d >= 45.0

    # 스폰 성역 박스(x in [-8, 12], z in [-5, 8]) 보호 검증
    for sx in range(-8, 13):
        for sz in range(-5, 9):
            assert plan.safe_zone_at(float(sx), float(sz)) is None
            assert plan.road_cell_kind(sx, sz) is None

    # 도로 4-연결성 & |dy| <= 1
    for edge in plan.roads:
        assert len(edge.centerline) >= 2
        for (x0, y0, z0), (x1, y1, z1) in zip(edge.centerline, edge.centerline[1:]):
            assert abs(x1 - x0) + abs(z1 - z0) == 1
            assert abs(y1 - y0) <= 1

    # 실제 청크 기반 포탈/여관/NPC/시설 발판 및 머리 위 공간 + 다리 교각/보트 통과 검증
    wmap = WorldMap(seed)
    for rec in plan.settlements:
        if rec.portal_pos is not None:
            px, py, pz = rec.portal_pos
            assert wmap.is_solid(px, py - 1, pz)
            assert not wmap.is_solid(px, py, pz)
            assert not wmap.is_solid(px, py + 1, pz)
        rx, ry, rz = rec.inn_respawn_pos
        irx, iry, irz = math.floor(rx), math.floor(ry), math.floor(rz)
        assert wmap.is_solid(irx, iry - 1, irz)
        assert not wmap.is_solid(irx, iry, irz)
        assert not wmap.is_solid(irx, iry + 1, irz)
        for npc in rec.npcs:
            nx, ny, nz = math.floor(npc.x), math.floor(npc.y), math.floor(npc.z)
            assert wmap.is_solid(nx, ny - 1, nz)
            assert not wmap.is_solid(nx, ny, nz)

    for br in plan.bridges:
        for px, by, ty, pz in br.pier_columns:
            assert 1 <= by <= ty < WORLD_HEIGHT
            assert wmap.is_solid(px, by, pz)
        if len(br.cells) >= 4:
            # 수면 위 4블록 이상 다리는 최소 1개 이상의 아치 내측 수면 칸에서 y=SEA_LEVEL+1, +2 보트 통과 공간 확보
            water_cells = [c for c in br.cells if gen.sample_column(c[0], c[2])[1] < SEA_LEVEL]
            if len(water_cells) >= 4:
                assert any(
                    dy >= SEA_LEVEL + 3
                    and not wmap.is_solid(bx, SEA_LEVEL + 1, bz)
                    and not wmap.is_solid(bx, SEA_LEVEL + 2, bz)
                    for bx, dy, bz in water_cells
                )

    # SettlementPlan 공개 조회 메서드의 적대적 입력 무예외 검증
    hostile_non_numeric = (float("nan"), float("inf"), float("-inf"), 10**400, True, False, None, "123", [], {})
    for bad in hostile_non_numeric:
        assert plan.safe_zone_at(bad, 0.0) is None  # type: ignore[arg-type]
        assert plan.is_in_safe_zone(0.0, bad) is False  # type: ignore[arg-type]
        assert plan.is_protected_block(bad, 16, 0) is False  # type: ignore[arg-type]
        assert plan.is_road_step(bad, 16, 0) is False  # type: ignore[arg-type]
        assert plan.road_cell_kind(bad, 0) is None  # type: ignore[arg-type]
        assert plan.nearby_station_types(bad, 16.0, 0.0, 4.5) == set()  # type: ignore[arg-type]
        assert plan.nearest_settlement(bad, 0.0) is None  # type: ignore[arg-type]
    # 1.5e308 유한 극한값에서도 무예외(유한 거리 또는 None 반환)
    near_far = plan.nearest_settlement(1.5e308, 0.0)
    assert near_far is None or math.isfinite(near_far[1])


# ---------------------------------------------------------------------------
# C1-G2 (C1-B1): 거점 보호 구역 내 구조물 배치 차단 & 외곽 안전지대 링 허용
# ---------------------------------------------------------------------------


def test_t5_c1_g2_structure_placement_protected_and_outer_ring_allowed() -> None:
    """거점 보호 셀(portal/shop/inn/plaza)에 모든 구조물 배치를 차단하고 외곽 안전지대 링은 허용한다."""
    sim = _make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    assert sc.portal_pos is not None
    px, py, pz = sc.portal_pos
    shop_fac = next(f for f in sc.facilities if f.kind == "shop")
    inn_fac = next(f for f in sc.facilities if f.kind == "inn")
    protected_targets = [
        (px, py, pz),
        (shop_fac.x, shop_fac.y, shop_fac.z),
        (inn_fac.x, inn_fac.y, inn_fac.z),
        (sc.center_x, sc.base_y + 1, sc.center_z),
    ]
    struct_items = ("stone_wall", "wood_wall", "chest", "campfire", "arrow_turret", "spike_trap")

    for target in protected_targets:
        tx, ty, tz = target
        assert sim.world.settlement_plan.is_protected_block(tx, ty, tz) is True
        sim.player.pos = Vec3(tx + 2.2, float(ty), tz + 0.5)
        for item_id in struct_items:
            sim.inventory.hotbar[0] = ItemStack(item_id, 5)
            sim.player.active_hotbar = 0
            sim._safe_zone_toast_cd = 0.0
            assert sim.can_place_active_at(target) is False
            evs = sim.step(0.05, InputState(secondary_pressed=True, place_block=target))
            assert target not in sim.structures
            assert sim.inventory.hotbar[0] is not None and sim.inventory.hotbar[0].quantity == 5
            assert any(
                e.kind == EventKind.TOAST and e.payload.get("text") == tr("toast.settlement_protected")
                for e in evs
            )

    # 외곽 안전지대 링(footprint_radius < dist <= safe_radius)은 구조물 배치 허용 유지
    outer_cell = None
    for dx in range(-int(sc.safe_radius), int(sc.safe_radius) + 1):
        for dz in range(-int(sc.safe_radius), int(sc.safe_radius) + 1):
            d = math.hypot(dx, dz)
            if not (sc.footprint_radius + 1.5 <= d <= sc.safe_radius - 1.0):
                continue
            cx, cz = sc.center_x + dx, sc.center_z + dz
            sy = sim.world.get_surface_y(cx, cz)
            if (
                1 <= sy < WORLD_HEIGHT - 2
                and not sim.world.is_water(cx, sy - 1, cz)
                and not sim.world.is_solid(cx, sy, cz)
                and not sim.world.settlement_plan.is_protected_block(cx, sy, cz)
                and (cx, sy, cz) not in sim.structures
                and (cx, sy, cz) not in sim.crops
            ):
                outer_cell = (cx, sy, cz)
                break
        if outer_cell is not None:
            break
    assert outer_cell is not None
    ox, oy, oz = outer_cell
    sim.player.pos = Vec3(ox + 2.2, float(oy), oz + 0.5)
    sim.inventory.hotbar[0] = ItemStack("campfire", 2)
    sim.player.active_hotbar = 0
    assert sim.can_place_active_at(outer_cell) is True
    sim.step(0.05, InputState(secondary_pressed=True, place_block=outer_cell))
    assert outer_cell in sim.structures
    assert sim.inventory.hotbar[0] is not None and sim.inventory.hotbar[0].quantity == 1


# ---------------------------------------------------------------------------
# C1-G3 (C1-B2): 근접·조회·도달 거리 적대적 좌표 & _MAX_PLAYER_COORD 정합성
# ---------------------------------------------------------------------------


def test_t5_c1_g3_proximity_query_reach_hostile_coords() -> None:
    """near_station 및 형제 조회/상호작용/도달 헬퍼가 NaN/Inf/10**400/5e7 좌표에서 안전하다."""
    sim = _make_sim()
    sim.structures[(1, 16, 1)] = StructureInstance("wb_1", "workbench", 1, 16, 1)
    sim.structures[(50_000_000, 16, 50_000_000)] = StructureInstance("wb_far", "workbench", 50_000_000, 16, 50_000_000)

    # _MAX_PLAYER_COORD(1e7) 경계 일관성: 5e7에서 near_station과 nearest_interactable 모두 거부
    sim.player.pos = Vec3(50_000_000.5, 16.0, 50_000_000.5)
    assert sim.near_station("workbench") is False
    assert sim.near_stations() == frozenset()
    assert sim.nearest_interactable() is None

    # NaN / Inf / -Inf / 10**400 플레이어 좌표 무예외 검증
    for bad_pos in (
        Vec3(float("nan"), 16.0, 0.0),
        Vec3(float("inf"), 16.0, 0.0),
        Vec3(float("-inf"), 16.0, 0.0),
        Vec3(10**400, 16.0, 0.0),  # type: ignore[arg-type]
    ):
        sim.player.pos = bad_pos
        assert sim.near_station("workbench") is False
        assert sim.near_station(None) is False  # type: ignore[arg-type]
        assert sim.near_stations() == frozenset()
        assert sim.nearest_biome_direction("forest") is None
        assert sim.active_ambient_track() in ("ambient_meadow", "ambient_night", "ambient_boss")
        assert sim._in_reach((0, 16, 0)) is False
        assert sim.nearest_interactable() is None
        res, _ = sim.interact_nearest()
        assert res.ok is False
        landmarks.update_landmark_discovery(sim, [])

    # _in_reach / can_place_active_at / step(place_block=(10**400, 16, 0)) 무예외
    sim2 = _make_sim()
    sim2.inventory.hotbar[0] = ItemStack("cobblestone", 5)
    sim2.player.active_hotbar = 0
    for bad_bpos in ((10**400, 16, 0), (float("nan"), 16, 0), (True, 16, 0), (0, 16)):
        assert sim2._in_reach(bad_bpos) is False  # type: ignore[arg-type]
        assert sim2.can_place_active_at(bad_bpos) is False  # type: ignore[arg-type]
    sim2.step(0.05, InputState(place_block=(10**400, 16, 0), secondary_pressed=True))  # type: ignore[arg-type]

    # 오염된 엔티티(NPC/탈것/묘비/작물/구조물/유적상자) 좌표 내성 검증
    sc = sim2.world.settlement_plan.settlement_by_id["start_city"]
    sim2.npcs["bad_npc"] = NpcEntity("bad_npc", sc.settlement_id, "shopkeeper", "label.npc_shopkeeper", Vec3(10**400, 16.0, 0.0), 0.0, "shop")  # type: ignore[arg-type]
    sim2.vehicles["bad_v"] = VehicleEntity("bad_v", "rowboat", Vec3(10**400, 16.0, 0.0))  # type: ignore[arg-type]
    sim2.gravestones.append(GravestoneEntity("bad_g", Vec3(10**400, 16.0, 0.0), []))  # type: ignore[arg-type]
    sim2.crops[(10**400, 16, 0)] = CropState("wheat", 10**400, 16, 0, 100.0, 3)  # type: ignore[arg-type]
    sim2.structures[(10**400, 16, 0)] = StructureInstance("loot_99_99", "chest", 10**400, 16, 0)  # type: ignore[arg-type]

    d = settlements_runtime._dist_to_settlement_facility(sim2, sc, "shop")
    assert isinstance(d, float)
    sim2.nearest_interactable()
    sim2.interact_nearest()
    landmarks.update_landmark_discovery(sim2, [])


# ---------------------------------------------------------------------------
# C1-G4 (C1-B3): list_settlements / list_portals 유한 거리 계약
# ---------------------------------------------------------------------------


def test_t5_c1_g4_list_settlements_portals_finite_distances() -> None:
    """DBL_MAX 근접(1.5e308)·NaN·10**400 좌표에서도 거점/포탈 목록의 모든 거리가 유한하다."""
    sim = _make_sim()
    for pos in (
        Vec3(1.5e308, 16.0, 1.5e308),
        Vec3(-1.5e308, 16.0, 1.5e308),
        Vec3(float("nan"), 16.0, float("nan")),
        Vec3(10**400, 16.0, 0.0),  # type: ignore[arg-type]
    ):
        sim.player.pos = pos
        setts = sim.list_settlements()
        portals = sim.list_portals()
        assert len(setts) >= 8
        assert len(portals) >= 6
        assert all(math.isfinite(s.distance) and s.distance >= 0.0 for s in setts)
        assert all(math.isfinite(p.distance) and p.distance >= 0.0 for p in portals)


# ---------------------------------------------------------------------------
# C1-G5 (C1-B4, C1-B8): 영속성 1e7 좌표 상한 일치 & restore_snapshot 모드 초기화
# ---------------------------------------------------------------------------


def test_t5_c1_g5_persistence_coord_cap_and_mode_reset(tmp_path: Path) -> None:
    """1e7 초과 조작 세이브를 로드 시 정제해 원거리 청크 생성을 막고, restore_snapshot이 모드를 PLAYING으로 초기화한다."""
    # CropState.from_dict 1e7 상한 일치 검증
    with pytest.raises(ValueError):
        CropState.from_dict({"crop_id": "wheat", "x": 50_000_000, "y": 16, "z": 0, "growth": 0.0})
    assert CropState.from_dict({"crop_id": "wheat", "x": 10_000_000, "y": 16, "z": -10_000_000, "growth": 50.0}).x == 10_000_000

    store = SaveStore(tmp_path / "saves")
    sim = _make_sim(slot_id="cap_slot")
    snap = sim.export_snapshot()
    snap.player["pos"] = [50_000_000.0, 16.0, 50_000_000.0]
    snap.player["respawn_anchor"] = [50_000_000.0, 16.0, 50_000_000.0]
    snap.vehicles = [{"vehicle_id": "veh_far", "kind": "rowboat", "pos": [50_000_000.0, 16.0, 50_000_000.0], "yaw": 0.0}]
    snap.riding_vehicle_id = "veh_far"
    snap.active_boss = {"entity_id": "boss_far", "enemy_id": "forest_guardian", "pos": [50_000_000.0, 16.0, 50_000_000.0], "hp": 300.0, "max_hp": 300.0}
    snap.drops = [{"drop_id": "d_far", "item_id": "wood", "quantity": 1, "pos": [50_000_000.0, 16.0, 50_000_000.0], "ttl": 60.0}]
    snap.structures = [StructureInstance("st_far", "workbench", 50_000_000, 16, 50_000_000)]
    snap.crops = [{"crop_id": "wheat", "x": 50_000_000, "y": 16, "z": 50_000_000, "growth": 10.0, "stage": 0}]
    assert store.save_world(sim.meta, snap).ok is True

    loaded = store.load_world("cap_slot")
    assert loaded is not None
    loaded_meta, loaded_snap = loaded
    restored = SimulationEngine(loaded_meta, loaded_snap)
    assert max(abs(restored.player.pos.x), abs(restored.player.pos.z)) <= 10_000_000
    assert max(abs(restored.player.respawn_anchor.x), abs(restored.player.respawn_anchor.z)) <= 10_000_000
    assert "veh_far" not in restored.vehicles
    assert restored.player.riding_vehicle_id is None
    assert not any(m.entity_id == "boss_far" for m in restored.monsters)
    assert not any(d.drop_id == "d_far" for d in restored.drops)
    assert (50_000_000, 16, 50_000_000) not in restored.structures
    assert (50_000_000, 16, 50_000_000) not in restored.crops
    assert all(abs(cx) < 1000 and abs(cz) < 1000 for cx, cz in restored.world.chunks)

    # C1-B8: restore_snapshot이 잔류 모달/사망 모드를 PLAYING으로 초기화
    clean_snap = restored.export_snapshot()
    for stale_mode in (GameMode.SHOP, GameMode.PORTAL, GameMode.INN, GameMode.STORAGE, GameMode.DEAD):
        restored.mode = stale_mode
        restored.active_settlement_id = "start_city"
        restored.active_chest_id = "chest_1"
        persistence.restore_snapshot(restored, clean_snap)
        assert restored.mode == GameMode.PLAYING
        assert restored.active_settlement_id is None
        assert restored.active_chest_id is None


# ---------------------------------------------------------------------------
# C1-G6: SaveStore 오염(NaN/Inf/거대정수/깊은중첩/심볼릭링크/경로탈출) & 원자적 저장
# ---------------------------------------------------------------------------


def test_t5_c1_g6_savestore_poisoning_and_atomicity(tmp_path: Path) -> None:
    """SaveStore가 오염 JSON·심볼릭 링크·경로 탈출을 안전하게 거부하고 저장 원자성을 보장한다."""
    saves_root = tmp_path / "saves"
    store = SaveStore(saves_root)
    sim = _make_sim(slot_id="good_slot")
    good_snap = sim.export_snapshot()
    assert store.save_world(sim.meta, good_snap).ok is True

    # 1) 심볼릭 링크 슬롯 및 경로 탈출 차단
    outside = tmp_path / "outside_target"
    outside.mkdir()
    secret_file = outside / "keep.txt"
    secret_file.write_text("intact", encoding="utf-8")
    sym_slot = saves_root / "sym_slot"
    sym_slot.symlink_to(outside, target_is_directory=True)
    assert all(m.slot_id != "sym_slot" for m in store.list_slots())
    assert store.load_world("sym_slot") is None
    assert store.delete_world("sym_slot") is False
    assert secret_file.exists() and secret_file.read_text(encoding="utf-8") == "intact"
    for bad_sid in ("../outside_target", "a/b", "..", ".hidden"):
        assert store.load_world(bad_sid) is None

    # 2) NaN/Infinity, >4300자리 정수(10**5000), 깊이 2000 중첩 JSON 거부
    poison_cases = {
        "nan_slot": '{"schema_version": 3, "slot_id": "nan_slot", "world_name": "W", "seed": NaN, "created_at": "", "updated_at": "", "day_number": 1, "time_of_day": 0.25, "play_seconds": 0.0}',
        "big5000_slot": '{"schema_version": 3, "slot_id": "big5000_slot", "world_name": "W", "seed": ' + ("9" * 5000) + ', "created_at": "", "updated_at": "", "day_number": 1, "time_of_day": 0.25, "play_seconds": 0.0}',
        "deep_slot": ("[" * 2000) + "0" + ("]" * 2000),
    }
    for sid, raw_json in poison_cases.items():
        sdir = saves_root / sid
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "meta.json").write_text(raw_json, encoding="utf-8")
        (sdir / "player.json").write_text("{}", encoding="utf-8")
        (sdir / "world_delta.json").write_text("{}", encoding="utf-8")
        assert store.load_world(sid) is None
    # 4000자리 정수(10**4000)는 list_slots/load_world를 크래시시키지 않아야 함
    s4000 = saves_root / "big4000_slot"
    s4000.mkdir(parents=True, exist_ok=True)
    (s4000 / "meta.json").write_text(
        '{"schema_version": 3, "slot_id": "big4000_slot", "world_name": "W", "seed": ' + ("1" + "0" * 4000) + ', "created_at": "", "updated_at": "", "day_number": 1, "time_of_day": 0.25, "play_seconds": 0.0}',
        encoding="utf-8",
    )
    (s4000 / "player.json").write_text('{"pos": [0.0, 16.0, 0.0], "gold": ' + ("1" + "0" * 4000) + "}", encoding="utf-8")
    (s4000 / "world_delta.json").write_text("{}", encoding="utf-8")
    listed = store.list_slots()
    assert any(m.slot_id == "good_slot" for m in listed)
    loaded_4000 = store.load_world("big4000_slot")
    if loaded_4000 is not None:
        m4, s4 = loaded_4000
        sim4 = SimulationEngine(m4, s4)
        assert 0 <= sim4.player.gold <= 1_000_000_000

    # 3) save_world 원자성: NaN/순환 참조 실패 시 기존 good_slot 무손상 및 .tmp 잔여 0건
    before_player = (saves_root / "good_slot" / "player.json").read_text(encoding="utf-8")
    bad_nan_snap = sim.export_snapshot()
    bad_nan_snap.player["hp"] = float("nan")
    assert store.save_world(sim.meta, bad_nan_snap).ok is False
    circular_snap = sim.export_snapshot()
    circ: dict[str, Any] = {}
    circ["self"] = circ
    circular_snap.player["bad"] = circ
    assert store.save_world(sim.meta, circular_snap).ok is False
    assert (saves_root / "good_slot" / "player.json").read_text(encoding="utf-8") == before_player
    assert list((saves_root / "good_slot").glob("*.tmp*")) == []


# ---------------------------------------------------------------------------
# C1-G7 (C1-B5, C1-B6): 직접 호출 dt 및 적대적 엔티티 좌표 방어
# ---------------------------------------------------------------------------


def test_t5_c1_g7_direct_call_dt_and_entity_guards() -> None:
    """update_ambient_spawns 등 직접 호출 업데이터와 전투/퇴거 헬퍼가 비정상 dt·좌표를 안전히 차단한다."""
    sim = _make_sim()
    sim._mob_spawn_timer = 4.0
    for bad_dt in (0.0, -1.0, float("nan"), float("inf"), float("-inf"), 10**400, "0.1", None, True):
        bosses.update_ambient_spawns(sim, bad_dt)  # type: ignore[arg-type]
        assert sim._mob_spawn_timer == 4.0
        bosses.update_monsters(sim, bad_dt, [])  # type: ignore[arg-type]
        bosses.update_projectiles(sim, bad_dt, [])  # type: ignore[arg-type]
        bosses.update_drops(sim, bad_dt, [])  # type: ignore[arg-type]
        defense.update_turrets(sim, bad_dt, [])  # type: ignore[arg-type]
        defense.update_traps(sim, bad_dt, [])  # type: ignore[arg-type]
        lifestyle.update_survival(sim, bad_dt, [])  # type: ignore[arg-type]
        lifestyle.update_crops(sim, bad_dt)  # type: ignore[arg-type]
        transport.update_vehicles(sim, bad_dt)  # type: ignore[arg-type]

    # 비유한 플레이어 좌표에서 update_ambient_spawns / handle_day_cycle_events / summon_boss / cast_skill / update_drops / find_blocking_defense_structure 무예외
    sim.drops.append(DropEntity("d1", "wood", 1, Vec3(0.0, 16.0, 0.0)))
    sim.monsters = [MonsterEntity("m1", "slime", Vec3(10**400, 16.0, 0.0))]  # type: ignore[arg-type]
    sim.player.pos = Vec3(float("nan"), 16.0, float("nan"))
    sim.player.respawn_anchor = Vec3(float("nan"), 16.0, float("nan"))
    sim._mob_spawn_timer = 0.0
    bosses.update_ambient_spawns(sim, 0.05)
    bosses.handle_day_cycle_events(sim, True, False, False, False, 0.0, [])
    assert bosses.summon_boss(sim, "forest_guardian", []) is None
    bosses.cast_skill(sim, "whirlwind", [])
    bosses.update_drops(sim, 0.05, [])
    assert defense.find_blocking_defense_structure(sim, sim.monsters[0], 1.0, 0.0, 2.0) is None

    # 정상 플레이어 + 10**400 몬스터 조합
    sim2 = _make_sim()
    sim2.monsters = [MonsterEntity("m_big", "slime", Vec3(10**400, 16.0, 0.0))]  # type: ignore[arg-type]
    bosses.cast_skill(sim2, "whirlwind", [])
    assert defense.find_blocking_defense_structure(sim2, sim2.monsters[0], 1.0, 0.0, 2.0) is None

    # _evict_monsters_from_safe_zone: 부유 몹 Y=10**400 / Y=NaN이 천장(46.25)으로 발사되지 않고 정상 고도로 퇴거
    sc = sim2.world.settlement_plan.settlement_by_id["start_city"]
    wisp_big = MonsterEntity("w_big", "crystal_wisp", Vec3(float(sc.center_x), 10**400, float(sc.center_z)))  # type: ignore[arg-type]
    wisp_nan = MonsterEntity("w_nan", "crystal_wisp", Vec3(float(sc.center_x), float("nan"), float(sc.center_z)))
    sim2.monsters = [wisp_big, wisp_nan]
    settlements_runtime._evict_monsters_from_safe_zone(sim2, sc)
    for w in (wisp_big, wisp_nan):
        assert math.isfinite(w.pos.x) and math.isfinite(w.pos.y) and math.isfinite(w.pos.z)
        assert not sim2.is_in_safe_zone(w.pos.x, w.pos.z)
        assert w.pos.y < float(WORLD_HEIGHT) - 5.0


# ---------------------------------------------------------------------------
# C1-G8: 안전지대 경계·고도 극단·고속 투사체 터널링·교차 광역·넉백·습격 피신 저장왕복
# ---------------------------------------------------------------------------


def test_t5_c1_g8_safe_zone_cross_border_and_anti_save_scum(tmp_path: Path) -> None:
    """안전지대 경계 정밀도, 고도 극단, 240m/s 투사체 터널링, 교차 AoE/넉백, 습격 피신 저장 내성을 검증한다."""
    sim = _make_sim(slot_id="sz_corner")
    inn = next(s for s in sim.world.settlement_plan.settlements if s.kind == "inn")

    # 1) 경계 정밀도(dist == safe_radius vs safe_radius + 1e-6) & 고도 극단(y=1, 46)
    assert sim.is_in_safe_zone(float(inn.center_x) + inn.safe_radius, float(inn.center_z)) is True
    assert sim.is_in_safe_zone(float(inn.center_x) + inn.safe_radius + 1e-5, float(inn.center_z)) is False
    for alt_y in (1.0, 46.0):
        sim.player.pos = Vec3(float(inn.center_x), alt_y, float(inn.center_z))
        assert sim.is_in_safe_zone() is True

    # 2) 240 m/s 고속 투사체가 여관 안전지대를 가로지르는 현(chord) 터널링 차단
    start_x = float(inn.center_x) - inn.safe_radius - 2.0
    sim.projectiles.append(
        ProjectileEntity(
            proj_id="fast_chord",
            owner="player",
            pos=Vec3(start_x, float(inn.base_y + 2), float(inn.center_z)),
            vel=Vec3(240.0, 0.0, 0.0),
            damage=30,
            ttl=2.0,
        )
    )
    bosses.update_projectiles(sim, 0.25, [])
    assert not any(pr.proj_id == "fast_chord" for pr in sim.projectiles)

    # 3) 안전지대 외부에서 ground_slam 시전 시 경계 내부 몹 피해 차단 + 고속 넉백 침입 차단
    out_x = float(inn.center_x) + inn.safe_radius + 1.2
    in_x = float(inn.center_x) + inn.safe_radius - 0.8
    sim.player.pos = Vec3(out_x, float(inn.base_y + 1), float(inn.center_z))
    sim.player.stamina = sim.player.max_stamina
    sim.player.skill_cooldowns.clear()
    inside_mob = MonsterEntity("in_slime", "slime", Vec3(in_x, float(inn.base_y + 1), float(inn.center_z)), hp=50.0, max_hp=50.0)
    outside_mob = MonsterEntity("kb_slime", "slime", Vec3(out_x + 1.5, float(inn.base_y + 1), float(inn.center_z)), hp=50.0, max_hp=50.0, kb_vel_x=-64.0)
    sim.monsters = [inside_mob, outside_mob]
    bosses.cast_skill(sim, "ground_slam", [])
    assert inside_mob.hp == 50.0
    bosses.update_monsters(sim, 0.05, [])
    assert not sim.is_in_safe_zone(outside_mob.pos.x, outside_mob.pos.z)

    # 4) 야간 습격 중 안전지대 피신 플래그가 저장·복원 왕복 후에도 새벽 무료 생존 보상을 차단
    store = SaveStore(tmp_path / "saves")
    sim.clock.day_number = 2
    sim.clock.time_of_day = 0.86
    assert sim.clock.phase == DayPhase.NIGHT
    sim.clock.raid_active = True
    sim.clock.raid_spawned_today = True
    sim.player.pos = Vec3(float(inn.center_x), float(inn.base_y + 1), float(inn.center_z))
    sim.player.raids_survived = 0
    bosses.handle_day_cycle_events(sim, False, False, True, True, 0.0, [])
    assert sim._raid_sheltered_in_safe_zone is True

    assert store.save_world(sim.meta, sim.export_snapshot()).ok is True
    loaded_sz = store.load_world("sz_corner")
    assert loaded_sz is not None
    meta2, snap2 = loaded_sz
    sim_reloaded = SimulationEngine(meta2, snap2)
    sim_reloaded.player.pos = Vec3(float(inn.center_x), float(inn.base_y + 1), float(inn.center_z))
    bosses.handle_day_cycle_events(sim_reloaded, False, True, True, True, 0.0, [])
    assert sim_reloaded.player.raids_survived == 0


# ---------------------------------------------------------------------------
# C1-G9 (C1-B7, C1-B9): 여관 0-HP 거부·MAX_DAY 숙박·막힌 포탈 착지·탑승물 하차 동기화
# ---------------------------------------------------------------------------


def test_t5_c1_g9_inn_dead_hp_max_day_blocked_portal_and_vehicle_dismount() -> None:
    """여관 0/음수/NaN HP 부활 차단, MAX_DAY 숙박 안전성, 벽에 막힌 포탈 착지, 탑승물 텔레포트 하차 동기화를 검증한다."""
    sim = _make_sim()
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    v1 = sim.world.settlement_plan.settlement_by_id["village_1"]
    assert sc.portal_pos is not None and v1.portal_pos is not None
    inn_fac = next(f for f in sc.facilities if f.kind == "inn")
    sim.player.pos = Vec3(inn_fac.x + 0.5, float(inn_fac.y), inn_fac.z + 0.5)

    # C1-B7: hp <= 0 / NaN 상태에서 여관 휴식 거부
    for bad_hp in (0.0, -10.0, float("nan")):
        sim.player.hp = bad_hp
        res, _ = sim.rest_at_inn()
        assert res.ok is False

    # MAX_DAY_NUMBER 숙박 시 날짜 상한 유지, 보스/일반 몹 보존, 비보스 습격자 제거, 무료 raids_survived 0
    sim.player.hp = 50.0
    sim.player.raids_survived = 0
    sim.clock.day_number = MAX_DAY_NUMBER
    sim.clock.time_of_day = 0.85
    assert sim.clock.phase == DayPhase.NIGHT
    sim.clock.raid_active = True
    sim.clock.raid_spawned_today = True
    sim.monsters = [
        MonsterEntity("raider_1", "goblin", Vec3(100.0, 16.0, 100.0), is_raider=True),
        MonsterEntity("boss_1", "forest_guardian", Vec3(105.0, 16.0, 105.0), is_raider=False),
        MonsterEntity("amb_1", "slime", Vec3(110.0, 16.0, 110.0), is_raider=False),
    ]
    res, _ = sim.rest_at_inn(advance_to_morning=True)
    assert res.ok is True
    assert sim.clock.day_number == MAX_DAY_NUMBER
    assert sim.player.raids_survived == 0
    ids_after = {m.entity_id for m in sim.monsters}
    assert "raider_1" not in ids_after
    assert "boss_1" in ids_after and "amb_1" in ids_after

    # C1-B9 + 막힌 목적지 포탈 착지: 중심+4방위가 벽으로 막혀도 AABB-free 상단에 안전 착지, 탑승물 정지+이벤트 발행
    vx, vy, vz = v1.portal_pos
    sim.world.update_loaded_chunks(vx + 0.5, vz + 0.5)
    for ox, oz in ((0, 0), (0, 1), (0, 2), (0, -1), (0, -2), (1, 0), (2, 0), (-1, 0), (-2, 0)):
        for dy in (0, 1):
            sim.world.set_block(vx + ox, vy + dy, vz + oz, BlockId.STONE, record_delta=True)

    px, py, pz = sc.portal_pos
    boat = VehicleEntity("b1", "rowboat", Vec3(px + 0.5, float(py), pz + 0.5), vel_x=9.0, vel_z=-4.0, speed=9.8)
    sim.vehicles["b1"] = boat
    sim.player.pos = Vec3(px + 0.5, float(py) + 0.35, pz + 0.5)
    sim.player.riding_vehicle_id = "b1"
    sim.player.dash_inv_timer = 0.25
    sim._portal_cooldown = 0.0
    res_tp, evs_tp = sim.teleport_to_portal(v1.settlement_id)
    assert res_tp.ok is True
    assert sim.player.riding_vehicle_id is None
    assert sim.player.dash_inv_timer == 0.0
    assert boat.vel_x == 0.0 and boat.vel_z == 0.0 and boat.speed == 0.0
    assert any(
        e.kind == EventKind.VEHICLE_TOGGLE and e.payload.get("mounted") is False and e.payload.get("kind") == "rowboat"
        for e in evs_tp
    )
    assert sim.player.pos.y >= float(vy + 2)


# ---------------------------------------------------------------------------
# C2-G1 (C2-B1): Strict Ursina 8.3.0 Button(on_click=None) 전 모달 계약 검증
# ---------------------------------------------------------------------------


def test_t5_c2_g1_strict_ursina8_button_on_click_all_modals() -> None:
    """실제 Ursina 8.3.0의 on_click=None TypeError를 강제하는 스텁으로 전 모달·부분 인스턴스를 검증한다."""
    sim = _make_sim()
    with _strict_render_stubs() as st:
        hud = _make_stub_hud(st.hud)
        # 1) 새 월드 show_inventory (빈 장비·강화 불가·제작 불가 레시피 포함)
        hud.show_inventory(sim)
        # 장비 장착 상태 show_inventory
        sim.inventory.equipment["weapon"] = ItemStack("wood_sword", 1)
        hud.show_inventory(sim)

        # 2) show_shop (0G 구매 불가 + 수량<5 판매 탭), show_portal (현재 위치 비활성), show_inn
        sim.player.gold = 0
        sim.inventory.backpack[0] = ItemStack("wood", 2)
        hud._shop_tab = "buy"
        hud.show_shop(sim)
        hud._shop_tab = "sell"
        hud.show_shop(sim)

        sc = sim.world.settlement_plan.settlement_by_id["start_city"]
        sim.active_settlement_id = sc.settlement_id
        sim.mode = GameMode.PORTAL
        hud.show_portal(sim)
        sim.mode = GameMode.INN
        hud.show_inn(sim)

        # 3) object.__new__(HudController) 부분 인스턴스 (모든 콜백 미설정 → None)
        partial = object.__new__(st.hud.HudController)
        partial.screen_root = _StubNode()
        partial.modal_root = _StubNode()
        partial.play_root = _StubNode()
        partial._craft_category = "all"
        partial._craft_page = 0
        partial._selected_info_id = None
        partial.show_title()
        partial.show_paused()
        partial.show_dead(sim)
        partial.show_inventory(sim)
        partial.show_shop(sim)
        partial.show_portal(sim)
        partial.show_inn(sim)


# ---------------------------------------------------------------------------
# C2-G2 (C2-B3): >4,300자리 정수(10**5000) & 1e308 골드·XP·시드 HUD 클램프
# ---------------------------------------------------------------------------


def test_t5_c2_g2_hud_huge_int_gold_xp_clamping() -> None:
    """10**5000 거대 정수·1e308 골드·10**400 XP가 HUD/모달에서 ValueError/OverflowError 없이 클램프된다."""
    sim = _make_sim()
    with _strict_render_stubs() as st:
        assert st.hud._safe_gold_value(10**5000) == 1_000_000_000
        assert st.hud._safe_gold_value(-(10**5000)) == 0
        assert st.hud._safe_gold_value(1e308) == 1_000_000_000
        assert st.hud._safe_int_value(10**5000) == 1_000_000_000
        assert st.hud._safe_int_value(-(10**5000)) == -1_000_000_000
        assert st.hud._safe_int_value("9" * 5000) is None

        hud = _make_stub_hud(st.hud)
        sim.player.gold = 10**5000
        sim.player.xp = 10**400
        sim.player.level = 10**5000
        sim.clock.day_number = 10**5000
        sim.inventory.hotbar[0] = ItemStack("wood", 10**5000)
        hud.update_hud(sim, 0.016)
        assert len(hud._gold_txt.text) < 40

        sim.player.gold = 1e308  # type: ignore[assignment]
        hud.update_hud(sim, 0.016)
        assert len(hud._gold_txt.text) < 40
        hud.show_inn(sim)

        # show_shop / show_portal / show_world_select 적대적 거대 정수
        fake_shop_sim = SimpleNamespace(
            player=SimpleNamespace(gold=10**5000, hp=100.0, max_hp=100.0, stamina=100.0, max_stamina=100.0, hunger=100.0, max_hunger=100.0),
            inventory=SimpleNamespace(count_item=lambda iid: 10**5000, hotbar=[ItemStack("wood", 10**5000)], backpack=[]),
            shop_catalog=lambda: [SimpleNamespace(item_id="wood", category="material", buy_price=10**5000, sell_price=10**5000)],
            shop_sell_price=lambda iid: 10**5000,
        )
        hud._shop_tab = "buy"
        hud.show_shop(fake_shop_sim)
        hud._shop_tab = "sell"
        hud.show_shop(fake_shop_sim)

        fake_portal_sim = SimpleNamespace(
            list_portals=lambda: [
                SimpleNamespace(
                    settlement_id="city_big",
                    kind="city",
                    name="거대성채",
                    biome=BiomeId.MEADOW_RIVER,
                    x=10**5000,
                    y=16,
                    z=-(10**5000),
                    distance=1e308,
                    discovered=True,
                    is_current=False,
                )
            ]
        )
        hud.show_portal(fake_portal_sim)

        huge_meta = WorldMeta(
            CURRENT_SCHEMA_VERSION,
            "huge_seed",
            "HugeWorld",
            10**5000,
            "2026-12-27T00:00:00",
            "2026-12-27T00:00:00",
            10**5000,
            0.25,
            10.0,
        )
        hud.show_world_select([huge_meta])


# ---------------------------------------------------------------------------
# C2-G3, C2-G4, C2-G5 (C2-B2, C2-B4, C2-B6): 미니맵 ±1e308 / 공격력 inf / 부분 스텁
# ---------------------------------------------------------------------------


def test_t5_c2_g3_g4_g5_minimap_overflow_attack_inf_and_partial_stubs() -> None:
    """±1e308 미니맵 뺄셈 오버플로, _cardinal_dir(NaN), ATK inf 오버플로, 부분 스텁 내성을 검증한다."""
    with _strict_render_stubs() as st:
        assert st.hud._cardinal_dir(float("nan"), float("nan")) == tr("label.dir_n")
        assert st.hud._cardinal_dir(float("inf"), float("-inf")) == tr("label.dir_n")

        hud = _make_stub_hud(st.hud)
        fake_gen = SimpleNamespace(sample_column=lambda x, z: (BiomeId.MEADOW_RIVER, 16, False))
        fake_plan = SimpleNamespace(
            settlements=[
                SimpleNamespace(kind="city", center_x=-1e308, center_z=-1e308, has_portal=True, portal_pos=(-1e308, 17, -1e308)),
                SimpleNamespace(kind="village", center_x=1e308, center_z=-1e308, has_portal=False, portal_pos=None),
            ],
            road_cell_kind=lambda x, z: None,
        )
        fake_world = SimpleNamespace(
            generator=fake_gen,
            settlement_plan=fake_plan,
            block_deltas={},
            get_biome=lambda x, z: BiomeId.MEADOW_RIVER,
        )

        # C2-G3: 양극단 ±1e308 대칭 배치
        for px, pz in ((1e308, 1e308), (-1e308, -1e308)):
            sim_mm = SimpleNamespace(
                player=SimpleNamespace(pos=Vec3(px, 17.0, pz), respawn_anchor=None),
                world=fake_world,
                meta=_make_meta(),
                structures={},
                vehicles={},
                gravestones=[],
                monsters=[],
                nearest_biome_direction=lambda b: (1.0, 0.0, 1e308),
                nearest_settlement=lambda: SimpleNamespace(kind="city", center_x=-px, center_z=-pz, distance=1e308),
            )
            hud._refresh_minimap(sim_mm)

        # C2-G5: .x/.z가 누락된 부분 스텁 엔티티에서도 AttributeError 0건
        partial_sim = SimpleNamespace(
            player=SimpleNamespace(pos=Vec3(0.5, 17.0, 0.5), respawn_anchor=SimpleNamespace()),
            world=fake_world,
            meta=_make_meta(),
            structures={
                "s1": SimpleNamespace(structure_type="campfire", struct_id="s1"),
                "s2": SimpleNamespace(structure_type="chest", struct_id="loot_1_1"),
            },
            vehicles={"v1": SimpleNamespace(pos=SimpleNamespace())},
            gravestones=[SimpleNamespace(pos=SimpleNamespace())],
            monsters=[
                SimpleNamespace(enemy_id="slime", pos=SimpleNamespace()),
                SimpleNamespace(enemy_id="forest_guardian", pos=SimpleNamespace()),
            ],
            nearest_biome_direction=lambda b: None,
            nearest_settlement=lambda: None,
        )
        hud._refresh_minimap(partial_sim)

        # C2-G4: base_attack + w_atk = inf 오버플로 방어
        sim = _make_sim()
        sim.player.base_attack = 1e308
        sim.player.buff_attack_timer = 10.0
        sim.player.buff_attack_mult = 2.0
        sim.effective_weapon = lambda: (1e308, "weapon_sword", 0.3, 2.2, 0.0)  # type: ignore[method-assign]
        hud.update_hud(sim, 0.016)
        assert "ATK " in hud._atk_txt.text


# ---------------------------------------------------------------------------
# C2-G6 (C2-B5): VoxelWorldRenderer float32 좌표 클램핑 & None 묘비 방어
# ---------------------------------------------------------------------------


def test_t5_c2_g6_world_renderer_float32_coord_clamping() -> None:
    """_sync_gravestones 및 _build_ward_ring이 1e308 좌표를 Panda3D float32 안전 범위([-1e6, 1e6])로 제한한다."""
    sim = _make_sim()
    with _strict_render_stubs() as st:
        wr = object.__new__(st.world_renderer.VoxelWorldRenderer)
        wr.root = _StubNode()
        wr.grave_nodes = {}
        wr._grave_anim = {}
        wr._shadow_tex = _StubTexture()

        wr._sync_gravestones(
            [
                SimpleNamespace(stone_id="g_none", pos=None),
                SimpleNamespace(stone_id=None, pos=Vec3(0.0, 16.0, 0.0)),
                SimpleNamespace(stone_id="g_big", pos=Vec3(1e308, -1e308, 1e308)),
            ]
        )
        assert "g_none" not in wr.grave_nodes
        assert "g_big" in wr.grave_nodes
        g_node = wr.grave_nodes["g_big"]
        assert all(math.isfinite(c) and abs(c) <= 1e6 for c in g_node.position)

        ring = wr._build_ward_ring(
            sim.world,
            SimpleNamespace(center_x=1e308, center_z=-1e308, base_y=1e308, safe_radius=1e308),
            "s1:ward_ring",
        )
        assert all(math.isfinite(c) and abs(c) <= 1e6 + 1.0 for c in ring.position)
        for child in ring.children:
            if isinstance(child.model, _StubMesh):
                assert all(
                    math.isfinite(vx) and math.isfinite(vy) and math.isfinite(vz)
                    for vx, vy, vz in child.model.vertices
                )


# ---------------------------------------------------------------------------
# C2-G7: 한글 경로 안전성(SaveStore / VOXEL_FRONTIER_HOME / Filename.fromOsSpecific)
# ---------------------------------------------------------------------------


def test_t5_c2_g7_hangul_path_safety_and_screenshot_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """한글 디렉터리 경로에서 SaveStore 저장·로드와 Panda3D Filename.fromOsSpecific 변환이 무손실로 동작한다."""
    hangul_home = tmp_path / "한글경로_검증" / "세이브홈"
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(hangul_home))

    store = SaveStore(hangul_home / "saves")
    sim = _make_sim(slot_id="hangul_slot")
    assert store.save_world(sim.meta, sim.export_snapshot()).ok is True
    loaded_h = store.load_world("hangul_slot")
    assert loaded_h is not None
    meta_loaded, snap_loaded = loaded_h
    assert meta_loaded.slot_id == "hangul_slot"
    assert snap_loaded is not None and meta_loaded.seed == 4242

    hangul_png = tmp_path / "한글스샷경로" / "스샷_캡처.png"
    hangul_png.parent.mkdir(parents=True, exist_ok=True)
    # Panda3D가 설치된 환경에서는 실제 Filename.fromOsSpecific의 UTF-8 한글 경로 왕복을 직접 검증
    from panda3d.core import Filename

    p3d_fn = Filename.fromOsSpecific(str(hangul_png))
    assert Path(p3d_fn.toOsSpecific()) == hangul_png


# ---------------------------------------------------------------------------
# C2-G8 (C2-B7): v0.7.0 신규 테스트 스위트 미사용 import 0건 정적 위생 검증
# ---------------------------------------------------------------------------


def test_t5_c2_g8_v070_tests_zero_unused_imports() -> None:
    """v0.7.0 신규 테스트(S1~S4 + E2E Tiers 1~4 + Tier 5)에 죽은 top-level import가 0건인지 AST 검증한다."""
    target_files = [
        REPO_ROOT / "tests" / "test_s1_settlements_worldgen.py",
        REPO_ROOT / "tests" / "test_s2_gameplay_economy_safezone.py",
        REPO_ROOT / "tests" / "test_s3_render_settlements_npcs.py",
        REPO_ROOT / "tests" / "test_s4_hud_modals_app_smoke.py",
        REPO_ROOT / "tests" / "test_settlement_tier5_hardening.py",
        REPO_ROOT / "tests" / "e2e" / "test_settlement_tier1.py",
        REPO_ROOT / "tests" / "e2e" / "test_settlement_tier2.py",
        REPO_ROOT / "tests" / "e2e" / "test_settlement_tier3.py",
        REPO_ROOT / "tests" / "e2e" / "test_settlement_tier4.py",
    ]
    unused_report: list[str] = []
    for path in target_files:
        src = path.read_text(encoding="utf-8")
        lines = src.splitlines()
        tree = ast.parse(src, filename=str(path))
        referenced: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                referenced.add(node.id)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                # forward-ref 타입 주석 문자열 내 심볼 이름도 보수적으로 참조로 인정
                for tok in node.value.replace("[", " ").replace("]", " ").replace("|", " ").replace(",", " ").split():
                    referenced.add(tok.split(".")[0])

        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__":
                continue
            if not isinstance(stmt, (ast.Import, ast.ImportFrom)):
                continue
            stmt_lines = "\n".join(lines[stmt.lineno - 1 : (stmt.end_lineno or stmt.lineno)])
            if "noqa: F401" in stmt_lines:
                continue
            for alias in stmt.names:
                if alias.name == "*":
                    continue
                bound = alias.asname or alias.name.split(".")[0]
                if bound not in referenced:
                    unused_report.append(f"{path.relative_to(REPO_ROOT)}:{stmt.lineno} ({bound})")

    assert unused_report == [], f"미사용 import 발견: {unused_report}"


# ---------------------------------------------------------------------------
# V1-B1: _in_reach() 엄격 정수 블록 좌표 검증(float/bool/범위초과 차단)
# ---------------------------------------------------------------------------


def test_t5_v1_b1_in_reach_rejects_float_and_bool_block_tuples() -> None:
    """float·bool·범위초과 블록 튜플이 _in_reach/can_place_active_at/step에서 안전하게 차단된다."""
    sim = _make_sim(slot_id="v1_b1")
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    assert sc.portal_pos is not None
    px, py, pz = sc.portal_pos
    sim.player.pos = Vec3(px + 2.2, float(py), pz + 0.5)
    sim.inventory.hotbar[0] = ItemStack("stone_wall", 5)
    sim.player.active_hotbar = 0

    ftarget = (float(px), float(py), float(pz))
    for bad in (ftarget, (True, py, pz), (px, False, pz), (10_000_001, py, pz)):
        assert sim._in_reach(bad) is False  # type: ignore[arg-type]

    assert sim.can_place_active_at(ftarget) is False  # type: ignore[arg-type]
    sim.step(0.05, InputState(secondary_pressed=True, place_block=ftarget))  # type: ignore[arg-type]
    assert sim.inventory.hotbar[0] is not None and sim.inventory.hotbar[0].quantity == 5
    assert (px, py, pz) not in sim.structures

    fmine = (float(sc.center_x), float(sc.base_y), float(sc.center_z))
    sim.step(0.05, InputState(primary_held=True, target_block=fmine))  # type: ignore[arg-type]
    assert sim.player.mining_target is None

    # 양성 대조군: 정상 int 좌표는 사거리 내 판정되며 정착지 보호로 배치가 거부된다
    assert sim._in_reach((px, py, pz)) is True
    assert sim.can_place_active_at((px, py, pz)) is False


# ---------------------------------------------------------------------------
# V1-B2: 정착지 화로 회복(_near_settlement_hearth / update_survival) 비정상 Y 방어
# ---------------------------------------------------------------------------


def test_t5_v1_b2_settlement_hearth_rejects_hostile_player_y() -> None:
    """비정상 player.pos.y에서도 _near_settlement_hearth와 update_survival이 예외 없이 방어한다."""
    sim = _make_sim(slot_id="v1_b2")
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    sim.player.hunger = 80.0
    sim.player.out_of_combat_timer = 0.0

    for bad_y in (10**400, None, "16", 1 + 2j, float("nan"), float("inf"), True, 1e8):
        sim.player.hp = 50.0
        sim.player.pos = Vec3(float(sc.center_x) + 7.0, bad_y, float(sc.center_z))  # type: ignore[arg-type]
        assert lifestyle._near_settlement_hearth(sc, float(sc.center_x) + 7.0, bad_y, float(sc.center_z)) is False  # type: ignore[arg-type]
        lifestyle.update_survival(sim, 0.05, [])
        assert sim.player.hp == 50.0

    # 양성 대조군: 정상 좌표에서는 화로 온기 회복이 정상 작동한다
    sim.player.hp = 50.0
    sim.player.pos = Vec3(float(sc.center_x) + 0.5, float(sc.base_y + 1), float(sc.center_z) + 0.5)
    assert lifestyle._near_settlement_hearth(sc, sim.player.pos.x, sim.player.pos.y, sim.player.pos.z) is True
    lifestyle.update_survival(sim, 0.2, [])
    assert sim.player.hp > 50.0


# ---------------------------------------------------------------------------
# V1-B3: 보스 소환 아이템 보호 및 초대형 facing_x 정규화 방어
# ---------------------------------------------------------------------------


def test_t5_v1_b3_boss_summon_preserves_totem_and_normalizes_huge_facing() -> None:
    """비정상 좌표에서 보스 토템이 소멸하지 않으며 facing_x=1e308에서도 소환이 안전하다."""
    for bad_x in (float("nan"), float("inf"), 10**400):
        sim = _make_sim(slot_id="v1_b3_a")
        sim.player.pos = Vec3(bad_x, 16.0, 0.0)  # type: ignore[arg-type]
        sim.inventory.hotbar[0] = ItemStack("forest_totem", 1)
        sim.player.active_hotbar = 0
        bosses.use_summon_item(sim, "forest_guardian", [])
        assert sim.inventory.hotbar[0] is not None
        assert sim.inventory.hotbar[0].item_id == "forest_totem"
        assert sim.inventory.hotbar[0].quantity == 1
        assert not any(m.enemy_id == "forest_guardian" for m in sim.monsters)

    sim2 = _make_sim(slot_id="v1_b3_b")
    sim2.player.pos = Vec3(0.5, float(sim2.world.get_surface_y(0, 0)) + 0.1, 0.5)
    sim2.player.facing_x = 1e308
    sim2.player.facing_z = 0.0
    boss = bosses.summon_boss(sim2, "forest_guardian", [])
    assert boss is not None
    assert all(math.isfinite(c) and abs(c) <= 1e6 for c in (boss.pos.x, boss.pos.y, boss.pos.z))
    assert not sim2.is_in_safe_zone(boss.pos.x, boss.pos.z)


# ---------------------------------------------------------------------------
# V1-B4: 직접 호출 전투·방어·시뮬레이션 OverflowError 형제 경로 방어
# ---------------------------------------------------------------------------


def test_t5_v1_b4_direct_combat_defense_and_simulation_overflow_guards() -> None:
    """직접 호출되는 포탑·함정·공격·몬스터 AI·피격·스폰·지표 재질이 10**400/NaN에서 무크래시 방어한다."""
    sim = _make_sim(slot_id="v1_b4_def")
    sim.structures[(0, 16, 0)] = StructureInstance("t1", "arrow_turret", 0, 16, 0, cooldown=0.0)
    sim.structures[(2, 16, 0)] = StructureInstance("tr1", "spike_trap", 2, 16, 0, cooldown=0.0)
    sim.structures[(10**400, 16, 0)] = StructureInstance("t_big", "arrow_turret", 10**400, 16, 0, cooldown=0.0)
    sim.structures[(10**400, 16, 2)] = StructureInstance("tr_big", "spike_trap", 10**400, 16, 2, cooldown=0.0)
    sim.monsters = [MonsterEntity("m_big", "slime", Vec3(10**400, 16.0, 0.0))]  # type: ignore[arg-type]
    evs_def: list[Any] = []
    defense.update_turrets(sim, 0.05, evs_def)
    defense.update_traps(sim, 0.05, evs_def)
    assert sim.projectiles == []
    assert evs_def == []

    sim2 = _make_sim(slot_id="v1_b4_atk")
    sim2.player.pos = Vec3(0.5, float(sim2.world.get_surface_y(0, 0)) + 0.1, 0.5)
    sim2.monsters = [MonsterEntity("m_y", "slime", Vec3(1.0, 10**400, 0.5))]  # type: ignore[arg-type]
    bosses.perform_attack(sim2, False, [])
    assert sim2._has_melee_target_in_arc(3.0, 120.0) is False

    sim2.inventory.hotbar[0] = ItemStack("bow", 1)
    sim2.player.active_hotbar = 0
    sim2.player.attack_cooldown = 0.0
    sim2.player.pos = Vec3(float("nan"), 16.0, 0.0)
    bosses.perform_attack(sim2, False, [])
    assert sim2.projectiles == []

    sim3 = _make_sim(slot_id="v1_b4_mob")
    sim3.player.pos = Vec3(10**400, 16.0, 0.0)  # type: ignore[arg-type]
    sim3.monsters = [MonsterEntity("r1", "goblin", Vec3(2.0, 16.0, 2.0), is_raider=True)]
    bosses.update_monsters(sim3, 0.05, [])
    bosses.damage_player(sim3, 10.0, [], src_x=0.0, src_z=0.0, knock=5.0)
    assert sim3._has_melee_target_in_arc(3.0, 120.0) is False
    smat = sim3._ground_surface_material(Vec3(10**400, 16.0, 0.0))  # type: ignore[arg-type]
    assert smat.name == "stone"

    for bad_wx, bad_wz in ((10**400, 0), (float("nan"), 0), (1.5, 0), (True, 0), (10_000_001, 0)):
        assert bosses.spawn_monster(sim3, "slime", bad_wx, bad_wz, is_raider=False) is None  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# V1-B5: settlements_runtime / landmarks / transport 입력 검증 및 Y 상한 정합성
# ---------------------------------------------------------------------------


def test_t5_v1_b5_input_validation_and_y_bound_parity() -> None:
    """rest_at_inn 문자열 HP 거부, max_dist/radius 검증, Y 1e7 상한 정합성 및 웨이포인트 좌표 검증을 확인한다."""
    sim = _make_sim(slot_id="v1_b5")
    sc = sim.world.settlement_plan.settlement_by_id["start_city"]
    ix, iy, iz = sc.inn_respawn_pos
    sim.player.pos = Vec3(ix, iy, iz)

    for bad_hp in ("50", True, False, None, 10**400, float("nan"), 0.0, -5.0):
        sim.player.hp = bad_hp  # type: ignore[assignment]
        res_bad, _ = settlements_runtime.rest_at_inn(sim)
        assert res_bad.ok is False

    sim.player.hp = 50.0
    res_ok, _ = settlements_runtime.rest_at_inn(sim)
    assert res_ok.ok is True

    for bad_dist in (None, "5", True, False, 0.0, -1.0, float("nan"), float("inf"), 10**400):
        assert settlements_runtime.find_nearby_facility(sim, "inn", bad_dist) is None  # type: ignore[arg-type]
        assert settlements_runtime.find_nearest_settlement_interactable(sim, bad_dist) is None  # type: ignore[arg-type]

    # Y-bound 1e7 정합성 검증
    sim.player.pos = Vec3(ix, 1e7 + 1.0, iz)
    assert settlements_runtime.find_nearby_facility(sim, "inn", 10.0) is None
    assert settlements_runtime.find_nearest_settlement_interactable(sim, 10.0) is None

    sim.player.pos = Vec3(ix, iy, iz)
    sim.npcs["bad_npc"] = NpcEntity("bad_npc", sc.settlement_id, "villager", "label.npc_villager", Vec3(ix, 1e7 + 1.0, iz))
    cand = settlements_runtime.find_nearest_settlement_interactable(sim, 10.0)
    assert cand is None or cand.npc_id != "bad_npc"

    # landmarks.update_landmark_discovery 비정상 radius 무크래시 방어
    sim.structures[(2, 16, 2)] = StructureInstance("loot_0_0", "chest", 2, 16, 2)
    sim.player.pos = Vec3(2.5, 16.0, 2.5)
    for bad_r in (None, "5", True, False, 0.0, -2.0, float("nan"), float("inf"), 10**400):
        evs_lm: list[Any] = []
        landmarks.update_landmark_discovery(sim, evs_lm, radius=bad_r)  # type: ignore[arg-type]
        assert evs_lm == []
    assert "0,0" not in sim.player.discovered_landmarks

    # transport.teleport_to_waypoint 비정상 좌표 구조물 방어
    sim.structures[(10**400, 16, 0)] = StructureInstance("wp_bad", "waypoint_obelisk", 10**400, 16, 0)
    before_pos = sim.player.pos.copy()
    wp_res, wp_evs = transport.teleport_to_waypoint(sim, "wp_bad")
    assert wp_res.ok is False
    assert wp_res.reason == "toast.out_of_range"
    assert wp_evs == []
    assert sim.player.pos == before_pos
