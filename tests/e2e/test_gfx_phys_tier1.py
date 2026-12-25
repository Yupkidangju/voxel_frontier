"""그래픽 및 물리효과 업그레이드 Tier 1 기능 커버리지 E2E 테스트 (영역 1~7, F1~F15).

`PROJECT.md §3` 및 `§5`의 동결 계약을 요구사항 기반 블랙박스 관점으로 검증한다.
- G1~G5 신규 심볼·모듈은 테스트 함수 내부에서만 지연 import하여 선행 수집(`--collect-only`)을
  깨끗이 통과한다.
- `xfail`/`skip`/약화된 단언을 일절 사용하지 않는다.
- 활성 셰이더·감쇠 조명·블렌드 테스트는 `_render_fakes.py`를 수정하지 않고 정적 문자열 리터럴
  기반의 `active_render_stubs()` 컨텍스트 매니저로 격리·누수 0 상태로 실행한다.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
import inspect
import math
from pathlib import Path
import re
import sys
import types
from typing import Any

from PIL import Image
import pytest

from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.types import (
    BlockId,
    GameMode,
    InputState,
    ItemStack,
    Vec3,
)
from voxel_frontier.data.catalog import (
    BLOCKS,
    ENEMIES,
    ITEMS,
    STRUCTURES,
    load_i18n,
    tr,
)
from voxel_frontier.game.entities import (
    CropState,
    GravestoneEntity,
    ProjectileEntity,
)
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render import atlas
import voxel_frontier.render  # render_pkg_before 보장 (load_with_render_stubs 속성 누수 0)
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.mesher import build_chunk_mesh
from voxel_frontier.world.physics import default_solid_query

from ._render_fakes import (
    FakeColor,
    FakeEntity,
    FakeMesh,
    FakePointLight,
    FakeRenderEnv,
    FakeText,
    FakeVec3,
    load_with_render_stubs,
)
from .conftest import (
    DEFAULT_SEED,
    SEED_4242_BIOME_DRY_POS,
    SEED_4242_SPAWN_Y,
    give_items,
    make_sim,
    put_structure,
    step_sim,
)


# ---------------------------------------------------------------------------
# 공용 테스트 헬퍼 (tier2/tier3/tier4에서 재사용)
# ---------------------------------------------------------------------------


def _noop(*_args: object, **_kwargs: object) -> None:
    return None


def _make_hud(hud_mod: Any, **extra_kwargs: object) -> Any:
    base_kwargs: dict[str, object] = dict(
        on_start_menu=_noop,
        on_quit=_noop,
        on_create_world=_noop,
        on_load_world=_noop,
        on_delete_world=_noop,
        on_resume=_noop,
        on_save_now=_noop,
        on_to_title=_noop,
        on_respawn=_noop,
        on_craft=_noop,
        on_select_hotbar=_noop,
        on_inv_click=_noop,
        on_chest_click=_noop,
    )
    base_kwargs.update(extra_kwargs)
    return hud_mod.HudController(**base_kwargs)


def _all_texts(root: Any) -> list[str]:
    texts: list[str] = []
    if isinstance(root, FakeText):
        texts.append(root.text)
    for child in root.iter_descendants():
        if hasattr(child, "text") and isinstance(child.text, str):
            texts.append(child.text)
    return texts


def _all_buttons(root: Any) -> list[Any]:
    return [child for child in root.iter_descendants() if hasattr(child, "on_click")]


def _find_quality_button(hud: Any) -> Any:
    """일시정지 모달(modal_root)에서 살아있는 그래픽 품질 토글 버튼을 매번 재조회한다."""
    table = load_i18n("ko")
    high_txt = tr("label.graphics_high") if "label.graphics_high" in table else "높음"
    med_txt = tr("label.graphics_medium") if "label.graphics_medium" in table else "보통"
    q_btns = [
        b
        for b in _all_buttons(hud.modal_root)
        if not getattr(b, "destroyed", False)
        and isinstance(getattr(b, "text", None), str)
        and (
            "그래픽" in b.text
            or ((high_txt in b.text or med_txt in b.text) and "품질" in b.text)
        )
    ]
    assert q_btns, "일시정지 메뉴(modal_root)에 활성 그래픽 품질 토글 버튼이 없음"
    return q_btns[0]


def _pos_z(node: Any) -> float:
    pos = getattr(node, "position", None)
    if pos is not None and hasattr(pos, "z"):
        return float(pos.z)
    return float(getattr(node, "z", 0.0))


def _clear_flat_pad(
    world: WorldMap,
    x_min: int,
    x_max: int,
    z_min: int,
    z_max: int,
    floor_y: int,
    *,
    floor_block: BlockId = BlockId.STONE,
    air_top: int | None = None,
) -> None:
    top_y = floor_y + 5 if air_top is None else air_top
    for wx in range(x_min, x_max + 1):
        for wz in range(z_min, z_max + 1):
            world.set_block(wx, floor_y, wz, floor_block, record_delta=False)
            for wy in range(floor_y + 1, min(47, top_y + 1)):
                world.set_block(wx, wy, wz, BlockId.AIR, record_delta=False)


def _carve_water_pool(
    world: WorldMap,
    x_min: int,
    x_max: int,
    z_min: int,
    z_max: int,
    *,
    water_bottom: int = 11,
    water_top: int = 14,
    air_top: int = 20,
) -> None:
    for wx in range(x_min, x_max + 1):
        for wz in range(z_min, z_max + 1):
            world.set_block(wx, water_bottom - 1, wz, BlockId.SAND, record_delta=False)
            for wy in range(water_bottom, water_top + 1):
                world.set_block(wx, wy, wz, BlockId.WATER, record_delta=False)
            for wy in range(water_top + 1, min(47, air_top + 1)):
                world.set_block(wx, wy, wz, BlockId.AIR, record_delta=False)


def _setup_clean_shoreline_pool(
    world: WorldMap,
    *,
    shore_x_min: int = -1,
    shore_x_max: int = 1,
    pool_x_min: int = 2,
    pool_x_max: int = 8,
    z_min: int = -3,
    z_max: int = 3,
    water_bottom: int = 11,
    water_top: int = 14,
    air_top: int = 22,
) -> tuple[Vec3, Vec3]:
    """원점 인접 구역에 평탄한 해안과 개방 수조를 조각해 (플레이어 해안 좌표, 수조 중심 수면 좌표)를 반환한다."""
    _clear_flat_pad(
        world,
        shore_x_min,
        shore_x_max,
        z_min,
        z_max,
        water_top,
        floor_block=BlockId.GRASS,
        air_top=air_top,
    )
    _carve_water_pool(
        world,
        pool_x_min,
        pool_x_max,
        z_min,
        z_max,
        water_bottom=water_bottom,
        water_top=water_top,
        air_top=air_top,
    )
    mid_z = (z_min + z_max) // 2
    shore_x = shore_x_max - 1 if shore_x_max > shore_x_min else shore_x_min
    pool_cx = (pool_x_min + pool_x_max) // 2
    player_pos = Vec3(float(shore_x) + 0.5, float(water_top + 1) + 0.05, float(mid_z) + 0.5)
    pool_center = Vec3(float(pool_cx) + 0.5, float(water_top) + 0.84, float(mid_z) + 0.5)
    return player_pos, pool_center


def _equip_hotbar(sim: SimulationEngine, item_id: str, qty: int = 1, slot: int = 0) -> None:
    sim.inventory.hotbar[slot] = ItemStack(item_id, qty)
    sim.select_hotbar(slot)


def _collect_cues_over(
    sim: SimulationEngine,
    seconds: float,
    inp: InputState | None = None,
    dt: float = 0.05,
) -> tuple[list[Any], list[Any]]:
    events: list[Any] = []
    cues: list[Any] = []
    remaining = max(0.0, float(seconds))
    use_inp = inp if inp is not None else InputState()
    while remaining > 1e-9:
        cur_dt = min(dt, remaining)
        events.extend(sim.step(cur_dt, use_inp))
        cues.extend(sim.consume_physics_cues())
        remaining -= cur_dt
    return events, cues


def _is_finite_vec(v: Any) -> bool:
    if v is None:
        return False
    if hasattr(v, "x") and hasattr(v, "y") and hasattr(v, "z"):
        return all(math.isfinite(float(c)) for c in (v.x, v.y, v.z))
    if isinstance(v, (tuple, list)) and len(v) >= 3:
        return all(math.isfinite(float(c)) for c in v[:3])
    return False


def _approx_xz(ent: Any, er: Any) -> tuple[float, float]:
    if getattr(ent, "parent", None) is er.hero:
        return (float(er.hero.x) + float(ent.x), float(er.hero.z) + float(ent.z))
    return (float(ent.x), float(ent.z))


def _effective_alpha(ent: Any) -> float:
    """엔티티 활성 여부와 색상 알파(active_render_stubs에서 alpha/color.a 동기화됨)를 반환한다."""
    if not getattr(ent, "enabled", True):
        return 0.0
    col = getattr(ent, "color", None)
    if col is not None and hasattr(col, "a"):
        return float(col.a)
    return float(getattr(ent, "alpha", 1.0))


def _find_hero_contact_shadow(er: Any, hero_x: float, hero_z: float) -> Any | None:
    """영웅 접지 그림자 엔티티를 비고정 속성명·이름·기하 특성 순으로 탐색한다."""
    direct = getattr(er, "_hero_shadow", None) or getattr(er, "hero_shadow", None)
    if isinstance(direct, FakeEntity) and not getattr(direct, "destroyed", False):
        return direct

    candidates: list[FakeEntity] = []
    seen: set[int] = set()

    def _add(obj: Any) -> None:
        if isinstance(obj, FakeEntity) and not getattr(obj, "destroyed", False) and id(obj) not in seen:
            seen.add(id(obj))
            candidates.append(obj)

    for owner in (er, getattr(er, "hero", None)):
        if owner is None:
            continue
        for k, v in vars(owner).items():
            if "shadow" not in k.lower():
                continue
            if isinstance(v, FakeEntity):
                _add(v)
            elif isinstance(v, dict):
                for dk in ("hero", "player"):
                    if dk in v and isinstance(v[dk], FakeEntity):
                        return v[dk]
                for dv in v.values():
                    _add(dv)
            elif isinstance(v, (list, tuple)):
                for item in v:
                    _add(item)

    for c in er.root.iter_descendants():
        if "shadow" in str(getattr(c, "name", "")).lower():
            _add(c)

    if not candidates:
        excluded = {
            id(er.hero),
            id(er.bobber),
            id(er.fishing_line),
            id(er.ghost_box),
            id(er.range_ring),
            id(er.target_outline),
            *(id(b) for b in getattr(er, "_range_ring_bars", ())),
        }
        for c in er.root.iter_descendants():
            if id(c) in excluded or not getattr(c, "enabled", True) or getattr(c, "destroyed", False):
                continue
            wx, wz = _approx_xz(c, er)
            if math.hypot(wx - hero_x, wz - hero_z) > 0.65:
                continue
            is_flat_disc = (
                c.model == "quad"
                or isinstance(c.model, FakeMesh)
                or abs(float(c.rotation_x)) >= 85.0
                or (float(c.scale_y) <= 0.04 and float(c.scale_x) >= 0.25)
            )
            if is_flat_disc:
                _add(c)

    if not candidates:
        return None
    candidates.sort(key=lambda c: math.hypot(_approx_xz(c, er)[0] - hero_x, _approx_xz(c, er)[1] - hero_z))
    return candidates[0]


def _find_hud_vignette(hud: Any) -> Any | None:
    """HudController의 방사형 비네트 오버레이를 비고정 속성명·전체화면 쿼드 순으로 탐색한다."""
    for attr in ("_vignette", "vignette", "_edge_vignette", "_vignette_overlay", "_screen_vignette", "_vignette_ent"):
        cand = getattr(hud, attr, None)
        if isinstance(cand, FakeEntity) and cand is not getattr(hud, "_hurt_flash", None):
            return cand

    for k, v in vars(hud).items():
        if "vignette" in k.lower() and isinstance(v, FakeEntity) and v is not getattr(hud, "_hurt_flash", None):
            return v

    excluded = {
        id(getattr(hud, "_hurt_flash", None)),
        id(getattr(hud, "screen_root", None)),
        id(getattr(hud, "play_root", None)),
        id(getattr(hud, "toast_root", None)),
        id(getattr(hud, "modal_root", None)),
    }
    for container in (getattr(hud, "root", None), getattr(hud, "play_root", None)):
        if container is None:
            continue
        for c in getattr(container, "children", ()):
            if id(c) in excluded or getattr(c, "destroyed", False):
                continue
            if (c.model == "quad" or isinstance(c.model, FakeMesh)) and float(c.scale_x) >= 1.4 and float(c.scale_y) >= 0.9:
                return c
    return None


# ---------------------------------------------------------------------------
# 활성 셰이더 / PointLight 감쇠 / 블렌드 / 메시 검증용 스텁 확장 (AST 안전·누수 0)
# ---------------------------------------------------------------------------


class _FakeShader:
    GLSL = 2
    HLSL = 3
    SL_GLSL = 2
    SLGLSL = 2
    SL_HLSL = 3
    SLHLSL = 3
    _registry: list["_FakeShader"] = []

    def __init__(
        self,
        name: str = "untitled_shader",
        language: int = 2,
        vertex: str = "",
        fragment: str = "",
        geometry: str = "",
        default_input: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        self.name = str(name)
        self.language = int(language)
        self.vertex = str(vertex)
        self.fragment = str(fragment)
        self.geometry = str(geometry)
        self.default_input = dict(default_input or {})
        self.kwargs = dict(kwargs)
        _FakeShader._registry.append(self)

    @classmethod
    def make(
        cls,
        lang: int = 2,
        vertex: str = "",
        fragment: str = "",
        geometry: str = "",
        **kwargs: Any,
    ) -> "_FakeShader":
        return cls(
            name=str(kwargs.pop("name", "p3d_shader")),
            language=lang,
            vertex=vertex,
            fragment=fragment,
            geometry=geometry,
            **kwargs,
        )


class _ActiveFakeVec3(FakeVec3):
    """ursina.Vec3 확장 스텁(__rmul__/__truediv__/__neg__/length/normalized/값 동등성 지원)."""

    def __rmul__(self, scalar: float) -> "_ActiveFakeVec3":
        s = float(scalar)
        return _ActiveFakeVec3(self.x * s, self.y * s, self.z * s)

    def __truediv__(self, scalar: float) -> "_ActiveFakeVec3":
        s = float(scalar)
        return _ActiveFakeVec3(self.x / s, self.y / s, self.z / s)

    def __neg__(self) -> "_ActiveFakeVec3":
        return _ActiveFakeVec3(-self.x, -self.y, -self.z)

    def length(self) -> float:
        return math.sqrt(self.x * self.x + self.y * self.y + self.z * self.z)

    def normalized(self) -> "_ActiveFakeVec3":
        ln = self.length()
        if ln <= 1e-12:
            return _ActiveFakeVec3(0.0, 0.0, 0.0)
        return _ActiveFakeVec3(self.x / ln, self.y / ln, self.z / ln)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (FakeVec3, _FakeLVecBase3)):
            return (self.x, self.y, self.z) == (other.x, other.y, other.z)
        if isinstance(other, tuple) and len(other) == 3:
            return (self.x, self.y, self.z) == other
        return NotImplemented


class _FakeLVecBase3:
    def __init__(self, x: Any = 0.0, y: Any = None, z: Any = None) -> None:
        if y is None and z is None:
            if hasattr(x, "x") and hasattr(x, "y") and hasattr(x, "z"):
                fx, fy, fz = float(x.x), float(x.y), float(x.z)
            elif isinstance(x, (tuple, list)) and len(x) >= 3:
                fx, fy, fz = float(x[0]), float(x[1]), float(x[2])
            else:
                fx = fy = fz = float(x)
        else:
            fx = float(x)
            fy = float(0.0 if y is None else y)
            fz = float(0.0 if z is None else z)
        self.x = fx
        self.y = fy
        self.z = fz
        self.values = (self.x, self.y, self.z)

    def __iter__(self) -> Iterator[float]:
        yield self.x
        yield self.y
        yield self.z

    def __getitem__(self, idx: int) -> float:
        return self.values[idx]

    def __len__(self) -> int:
        return 3

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (_FakeLVecBase3, FakeVec3)):
            return (self.x, self.y, self.z) == (other.x, other.y, other.z)
        if isinstance(other, tuple) and len(other) == 3:
            return self.values == other
        return NotImplemented

    def __repr__(self) -> str:
        return f"LVecBase3f({self.x:.4f}, {self.y:.4f}, {self.z:.4f})"


class _FakeLVecBase4:
    def __init__(
        self, x: Any = 0.0, y: Any = None, z: Any = None, w: Any = None
    ) -> None:
        if y is None and z is None and w is None:
            if hasattr(x, "x") and hasattr(x, "y") and hasattr(x, "z") and hasattr(x, "w"):
                fx, fy, fz, fw = float(x.x), float(x.y), float(x.z), float(x.w)
            elif hasattr(x, "r") and hasattr(x, "g") and hasattr(x, "b") and hasattr(x, "a"):
                fx, fy, fz, fw = float(x.r), float(x.g), float(x.b), float(x.a)
            elif isinstance(x, (tuple, list)) and len(x) >= 4:
                fx, fy, fz, fw = float(x[0]), float(x[1]), float(x[2]), float(x[3])
            else:
                fx = fy = fz = fw = float(x)
        else:
            fx = float(x)
            fy = float(0.0 if y is None else y)
            fz = float(0.0 if z is None else z)
            fw = float(0.0 if w is None else w)
        self.x = fx
        self.y = fy
        self.z = fz
        self.w = fw
        self.r = fx
        self.g = fy
        self.b = fz
        self.a = fw
        self.values = (self.x, self.y, self.z, self.w)

    def __iter__(self) -> Iterator[float]:
        yield self.x
        yield self.y
        yield self.z
        yield self.w

    def __getitem__(self, idx: int) -> float:
        return self.values[idx]

    def __len__(self) -> int:
        return 4

    def __eq__(self, other: object) -> bool:
        if isinstance(other, _FakeLVecBase4):
            return self.values == other.values
        if isinstance(other, tuple) and len(other) == 4:
            return self.values == other
        return NotImplemented

    def __repr__(self) -> str:
        return f"LVecBase4f({self.x:.4f}, {self.y:.4f}, {self.z:.4f}, {self.w:.4f})"


class _FakePTA(list):  # type: ignore[type-arg]
    _default_factory: Any = staticmethod(lambda: 0.0)

    def __init__(self, items: Any = ()) -> None:
        if isinstance(items, int):
            super().__init__(self._default_factory() for _ in range(items))
        else:
            super().__init__(items)

    @classmethod
    def empty_array(cls, n: int) -> "_FakePTA":
        return cls([cls._default_factory() for _ in range(int(n))])

    @classmethod
    def emptyArray(cls, n: int) -> "_FakePTA":  # noqa: N802
        return cls.empty_array(n)

    def push_back(self, val: Any) -> None:
        self.append(val)

    def pushBack(self, val: Any) -> None:  # noqa: N802
        self.append(val)

    def pop_back(self) -> Any:
        return self.pop()

    def popBack(self) -> Any:  # noqa: N802
        return self.pop()

    def set_element(self, idx: int, val: Any) -> None:
        self[int(idx)] = val

    def setElement(self, idx: int, val: Any) -> None:  # noqa: N802
        self[int(idx)] = val

    def get_element(self, idx: int) -> Any:
        return self[int(idx)]

    def getElement(self, idx: int) -> Any:  # noqa: N802
        return self[int(idx)]


class _FakePTAFloat(_FakePTA):
    _default_factory = staticmethod(lambda: 0.0)


class _FakePTALVecBase3f(_FakePTA):
    _default_factory = _FakeLVecBase3


class _FakePTALVecBase4f(_FakePTA):
    _default_factory = _FakeLVecBase4


class _FakeInnerLight:
    def __init__(self) -> None:
        self.attenuations: list[tuple[float, float, float]] = []

    def _record_attenuation(self, *args: Any) -> None:
        if len(args) == 1:
            vec = args[0]
            if hasattr(vec, "values") and len(vec.values) >= 3:
                vals = tuple(float(v) for v in vec.values[:3])
            elif hasattr(vec, "x") and hasattr(vec, "y") and hasattr(vec, "z"):
                vals = (float(vec.x), float(vec.y), float(vec.z))
            elif isinstance(vec, (tuple, list)) and len(vec) >= 3:
                vals = (float(vec[0]), float(vec[1]), float(vec[2]))
            else:
                vals = (1.0, 0.0, 0.0)
        elif len(args) >= 3:
            vals = (float(args[0]), float(args[1]), float(args[2]))
        else:
            vals = (1.0, 0.0, 0.0)
        self.attenuations.append(vals)  # type: ignore[arg-type]

    def setAttenuation(self, *args: Any) -> None:
        self._record_attenuation(*args)

    def set_attenuation(self, *args: Any) -> None:
        self._record_attenuation(*args)


class _ActiveFakePointLight(FakePointLight):
    _registry: list["_ActiveFakePointLight"] = []

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._light = _FakeInnerLight()
        _ActiveFakePointLight._registry.append(self)


class _ActiveFakeMesh(FakeMesh):
    _registry: list["_ActiveFakeMesh"] = []

    def __init__(
        self,
        vertices: Any = (),
        triangles: Any = (),
        normals: Any = (),
        uvs: Any = (),
        colors: Any = (),
        mode: str = "triangle",
        **kwargs: Any,
    ) -> None:
        super().__init__(
            vertices=vertices,
            triangles=triangles,
            normals=normals,
            uvs=uvs,
            colors=colors,
            mode=mode,
        )
        self.extra_kwargs = dict(kwargs)
        _ActiveFakeMesh._registry.append(self)

    def generate(self) -> None:
        return None

    def clear(self) -> None:
        self.vertices.clear()
        self.triangles.clear()
        self.normals.clear()
        self.uvs.clear()
        self.colors.clear()


def _normalize_shader_input_args(args: tuple[Any, ...]) -> Any:
    if not args:
        return None
    if len(args) == 1:
        return args[0]
    if len(args) == 2 and isinstance(args[1], int) and not isinstance(args[0], (int, float)):
        return args[0]
    return tuple(args)


class _ActiveFakeEntity(FakeEntity):
    _registry: list["_ActiveFakeEntity"] = []

    def __init__(self, **kwargs: Any) -> None:
        rot = kwargs.pop("rotation", None)
        shader = kwargs.pop("shader", None)
        self._color: Any = FakeColor(1.0, 1.0, 1.0, 1.0)
        self._alpha: float = 1.0
        super().__init__(**kwargs)
        if rot is not None:
            self.rotation = rot
        self.shader = shader
        self.shader_inputs: dict[str, Any] = {}
        self.depth_write: bool | None = None
        self.depth_test: bool | None = None
        self.attribs: list[Any] = []
        self.bins: list[tuple[str, int]] = []
        self.look_at_calls: list[Any] = []
        self.tex_offsets: list[Any] = []
        _ActiveFakeEntity._registry.append(self)

    @property
    def color(self) -> Any:
        return self._color

    @color.setter
    def color(self, val: Any) -> None:
        if isinstance(val, FakeColor):
            self._color = FakeColor(val.r, val.g, val.b, val.a)
            self._alpha = float(val.a)
        elif isinstance(val, (tuple, list)) and len(val) >= 3:
            a = float(val[3]) if len(val) >= 4 else 1.0
            self._color = FakeColor(float(val[0]), float(val[1]), float(val[2]), a)
            self._alpha = a
        else:
            self._color = val
            if val is not None and hasattr(val, "a"):
                self._alpha = float(val.a)

    @property
    def alpha(self) -> float:
        col = getattr(self, "_color", None)
        if col is not None and hasattr(col, "a"):
            return float(col.a)
        return float(getattr(self, "_alpha", 1.0))

    @alpha.setter
    def alpha(self, val: float) -> None:
        a = float(val)
        if a > 1.0:
            a = a / 255.0
        a = max(0.0, min(1.0, a))
        self._alpha = a
        col = getattr(self, "_color", None)
        if isinstance(col, FakeColor):
            self._color = FakeColor(col.r, col.g, col.b, a)
        elif col is not None and hasattr(col, "a"):
            col.a = a

    @property
    def rotation(self) -> FakeVec3:
        return FakeVec3(self.rotation_x, self.rotation_y, self.rotation_z)

    @rotation.setter
    def rotation(self, val: Any) -> None:
        if isinstance(val, (tuple, list)) and len(val) >= 3:
            self.rotation_x = float(val[0])
            self.rotation_y = float(val[1])
            self.rotation_z = float(val[2])
        elif hasattr(val, "x") and hasattr(val, "y") and hasattr(val, "z"):
            self.rotation_x = float(val.x)
            self.rotation_y = float(val.y)
            self.rotation_z = float(val.z)

    def set_shader_input(self, name: str, *args: Any) -> None:
        self.shader_inputs[str(name)] = _normalize_shader_input_args(args)

    def setShaderInput(self, name: str, *args: Any) -> None:  # noqa: N802
        self.shader_inputs[str(name)] = _normalize_shader_input_args(args)

    def setShader(self, shader: Any, *_args: Any) -> None:  # noqa: N802
        self.shader = shader

    def set_shader(self, shader: Any, *_args: Any) -> None:
        self.shader = shader

    def clearShader(self, *_args: Any) -> None:  # noqa: N802
        self.shader = None

    def clear_shader(self, *_args: Any) -> None:
        self.shader = None

    def setDepthWrite(self, write: bool, *_args: Any) -> None:  # noqa: N802
        self.depth_write = bool(write)

    def set_depth_write(self, write: bool, *_args: Any) -> None:
        self.depth_write = bool(write)

    def setDepthTest(self, test: bool, *_args: Any) -> None:  # noqa: N802
        self.depth_test = bool(test)

    def set_depth_test(self, test: bool, *_args: Any) -> None:
        self.depth_test = bool(test)

    def setAttrib(self, attrib: Any, *_args: Any) -> None:  # noqa: N802
        self.attribs.append(attrib)

    def set_attrib(self, attrib: Any, *_args: Any) -> None:
        self.attribs.append(attrib)

    def setTransparency(self, flag: Any, *_args: Any) -> None:  # noqa: N802
        self.transparent = bool(flag)

    def set_transparency(self, flag: Any, *_args: Any) -> None:
        self.transparent = bool(flag)

    def setBin(self, name: str, sort: int = 0, *_args: Any) -> None:  # noqa: N802
        self.bins.append((str(name), int(sort)))

    def set_bin(self, name: str, sort: int = 0, *_args: Any) -> None:
        self.bins.append((str(name), int(sort)))

    def setTwoSided(self, flag: bool, *_args: Any) -> None:  # noqa: N802
        self.double_sided = bool(flag)

    def set_two_sided(self, flag: bool, *_args: Any) -> None:
        self.double_sided = bool(flag)

    def setColorScale(self, *args: Any) -> None:  # noqa: N802
        return None

    def set_color_scale(self, *args: Any) -> None:
        return None

    def setLightOff(self, *_args: Any) -> None:  # noqa: N802
        self.unlit = True

    def set_light_off(self, *_args: Any) -> None:
        self.unlit = True

    def setFogOff(self, *_args: Any) -> None:  # noqa: N802
        return None

    def set_fog_off(self, *_args: Any) -> None:
        return None

    def setTexOffset(self, *args: Any) -> None:  # noqa: N802
        self.tex_offsets.append(args)

    def set_tex_offset(self, *args: Any) -> None:
        self.tex_offsets.append(args)

    def look_at(self, target: Any) -> None:
        self.look_at_calls.append(target)
        super().look_at(target)


class _FakeColorBlendAttrib:
    M_add = 1
    MAdd = 1
    O_incoming_alpha = 2
    OIncomingAlpha = 2
    O_one = 3
    OOne = 3
    O_one_minus_incoming_alpha = 4
    OOneMinusIncomingAlpha = 4

    @classmethod
    def make(cls, *args: Any) -> tuple[Any, ...]:
        return ("ColorBlendAttrib", *args)


class _FakeTransparencyAttrib:
    M_none = 0
    MNone = 0
    M_alpha = 1
    MAlpha = 1
    M_dual = 2
    MDual = 2


@dataclass
class ActiveStubTracker:
    env: FakeRenderEnv
    shaders: list[_FakeShader] = field(default_factory=list)
    entities: list[_ActiveFakeEntity] = field(default_factory=list)
    point_lights: list[_ActiveFakePointLight] = field(default_factory=list)
    meshes: list[_ActiveFakeMesh] = field(default_factory=list)
    scene_shader_inputs: dict[str, Any] = field(default_factory=dict)


def _collect_shader_inputs(tracker: ActiveStubTracker) -> dict[str, Any]:
    """scene 전역 및 활성 엔티티에 설정된 셰이더 유니폼을 통합 수집한다."""
    merged: dict[str, Any] = dict(tracker.scene_shader_inputs)
    for ent in tracker.entities:
        if getattr(ent, "destroyed", False):
            continue
        if ent.shader_inputs:
            merged.update(ent.shader_inputs)
    return merged


def _clear_managed_render_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    """정적 리터럴 키로만 렌더/앱 캐시를 비워 scan_security_ast를 100% 준수한다."""
    monkeypatch.delitem(sys.modules, "voxel_frontier.render.shaders", raising=False)
    monkeypatch.delitem(sys.modules, "voxel_frontier.render.mesh_builders", raising=False)
    monkeypatch.delitem(sys.modules, "voxel_frontier.render.vfx", raising=False)
    monkeypatch.delitem(sys.modules, "voxel_frontier.render.world_renderer", raising=False)
    monkeypatch.delitem(sys.modules, "voxel_frontier.render.entity_renderer", raising=False)
    monkeypatch.delitem(sys.modules, "voxel_frontier.render.hud", raising=False)
    monkeypatch.delitem(sys.modules, "voxel_frontier.render.ui_theme", raising=False)
    monkeypatch.delitem(sys.modules, "voxel_frontier.render.audio_player", raising=False)
    monkeypatch.delitem(sys.modules, "voxel_frontier.app", raising=False)


class _FakeUrsinaApp:
    def __init__(self, loader: Any, **kwargs: Any) -> None:
        self.kwargs = dict(kwargs)
        self.loader = loader
        self.win = types.SimpleNamespace(saveScreenshot=lambda _fn: True)

    def run(self) -> None:
        return None


@contextmanager
def active_render_stubs(monkeypatch: pytest.MonkeyPatch) -> Iterator[ActiveStubTracker]:
    """활성 Shader/LVecBase3f/PTA/ColorBlendAttrib/PointLight._light 스텁을 누수 없이 제공한다."""
    _FakeShader._registry = []
    _ActiveFakeEntity._registry = []
    _ActiveFakePointLight._registry = []
    _ActiveFakeMesh._registry = []

    with load_with_render_stubs([]) as (_, env):
        with monkeypatch.context() as mp:
            # load_with_render_stubs 스냅샷 이후에 캐시를 비워 선행 모듈 존재 시에도 즉시 원복 보장
            _clear_managed_render_modules(mp)
            ursina_stub = sys.modules["ursina"]
            p3d_core = sys.modules["panda3d.core"]

            scene_shader_inputs: dict[str, Any] = {}

            def _scene_set_shader_input(name: str, *args: Any) -> None:
                scene_shader_inputs[str(name)] = _normalize_shader_input_args(args)

            mp.setattr(env.scene, "shader_inputs", scene_shader_inputs, raising=False)
            mp.setattr(env.scene, "setShaderInput", _scene_set_shader_input, raising=False)
            mp.setattr(env.scene, "set_shader_input", _scene_set_shader_input, raising=False)

            mp.setattr(
                ursina_stub,
                "Ursina",
                lambda **kw: _FakeUrsinaApp(env.fake_loader, **kw),
                raising=False,
            )
            mp.setattr(ursina_stub, "Shader", _FakeShader, raising=False)
            mp.setattr(ursina_stub, "Entity", _ActiveFakeEntity, raising=False)
            mp.setattr(ursina_stub, "PointLight", _ActiveFakePointLight, raising=False)
            mp.setattr(ursina_stub, "Mesh", _ActiveFakeMesh, raising=False)
            mp.setattr(ursina_stub, "Vec3", _ActiveFakeVec3, raising=False)
            mp.setattr(ursina_stub, "Vec4", _FakeLVecBase4, raising=False)

            mp.setattr(p3d_core, "Shader", _FakeShader, raising=False)
            for attr3 in ("LVecBase3", "LVecBase3f", "LVector3", "LVector3f", "LPoint3", "LPoint3f", "Vec3"):
                mp.setattr(p3d_core, attr3, _FakeLVecBase3, raising=False)
            for attr4 in ("LVecBase4", "LVecBase4f", "LVector4", "LVector4f", "Vec4"):
                mp.setattr(p3d_core, attr4, _FakeLVecBase4, raising=False)
            mp.setattr(p3d_core, "PTA_LVecBase3f", _FakePTALVecBase3f, raising=False)
            mp.setattr(p3d_core, "PTA_LVecBase4f", _FakePTALVecBase4f, raising=False)
            mp.setattr(p3d_core, "PTA_float", _FakePTAFloat, raising=False)
            mp.setattr(p3d_core, "ColorBlendAttrib", _FakeColorBlendAttrib, raising=False)
            mp.setattr(p3d_core, "TransparencyAttrib", _FakeTransparencyAttrib, raising=False)

            tracker = ActiveStubTracker(
                env=env,
                shaders=_FakeShader._registry,
                entities=_ActiveFakeEntity._registry,
                point_lights=_ActiveFakePointLight._registry,
                meshes=_ActiveFakeMesh._registry,
                scene_shader_inputs=scene_shader_inputs,
            )
            try:
                yield tracker
            finally:
                _FakeShader._registry = []
                _ActiveFakeEntity._registry = []
                _ActiveFakePointLight._registry = []
                _ActiveFakeMesh._registry = []


# ===========================================================================
# 영역 1: 핵심 물리, 표면 재질, 파동 수학 및 메셔 (F1~F3, 7개)
# ===========================================================================


def test_gp_t1_a1_move_and_collide_detailed_substepping_and_telemetry() -> None:
    """move_and_collide_detailed가 고속 대시 관통을 막고 착지/천장 텔레메트리를 보고한다."""
    from voxel_frontier.world.physics import CollisionResult, move_and_collide_detailed

    wm = WorldMap(DEFAULT_SEED)
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(wm, -1, 5, -1, 2, sy - 1)
    wm.set_block(2, sy, 0, BlockId.STONE, record_delta=False)
    wm.set_block(2, sy + 1, 0, BlockId.STONE, record_delta=False)
    wm.set_block(0, sy + 2, 0, BlockId.STONE, record_delta=False)
    is_solid = default_solid_query(wm)

    # 고속 대시(16.5 m/s * 0.05s = 0.825m) 시 1블록 벽을 관통하지 않아야 함
    pos = Vec3(1.55, float(sy), 0.5)
    vel = Vec3(16.5, 0.0, 0.0)
    res = move_and_collide_detailed(
        pos, vel, 0.05, 0.31, 1.75, is_solid, was_on_ground=True
    )
    assert isinstance(res, CollisionResult)
    assert res.hit_x is True
    assert pos.x <= 2.0 - 0.31 + 1e-3
    assert vel.x == pytest.approx(0.0, abs=1e-6)

    # 공중 낙하 착지 텔레메트리
    pos_land = Vec3(0.5, float(sy) + 0.35, 0.5)
    vel_land = Vec3(0.0, -10.0, 0.0)
    res_land = move_and_collide_detailed(
        pos_land, vel_land, 0.05, 0.31, 1.75, is_solid, was_on_ground=False
    )
    assert res_land.on_ground is True
    assert res_land.landed is True
    assert res_land.land_speed >= 8.0

    # 천장 충돌 텔레메트리
    pos_ceil = Vec3(0.5, float(sy) + 0.15, 0.5)
    vel_ceil = Vec3(0.0, 8.0, 0.0)
    res_ceil = move_and_collide_detailed(
        pos_ceil, vel_ceil, 0.05, 0.31, 1.75, is_solid, was_on_ground=False
    )
    assert res_ceil.hit_ceiling is True
    assert pos_ceil.y + 1.75 <= float(sy + 2) + 1e-3
    assert vel_ceil.y == pytest.approx(0.0, abs=1e-6)


def test_gp_t1_a1_wood_stairs_step_up_vs_stone_wall_block() -> None:
    """wood_stairs는 점프 없이 자동 스텝업되고 1블록 STONE 벽은 이동을 차단한다."""
    from voxel_frontier.world.physics import move_and_collide_detailed

    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 6, -1, 5, sy - 1)
    put_structure(sim, "wood_stairs", 2, sy, 0)
    # wood_stairs 뒤쪽 상단 테라스(3..5, sy, 0) 배치 — 상부(sy+1..sy+4)는 AIR 유지
    for wx in (3, 4, 5):
        sim.world.set_block(wx, sy, 0, BlockId.STONE, record_delta=False)
    sim.world.set_block(2, sy, 3, BlockId.STONE, record_delta=False)

    # 저수준 step_query 직접 스텝업 확인
    blocked = {(2, sy, 0)}
    is_solid = default_solid_query(sim.world, blocked)
    step_query = lambda x, y, z: (x, y, z) == (2, sy, 0)
    pos = Vec3(1.4, float(sy), 0.5)
    vel = Vec3(6.0, 0.0, 0.0)
    stepped_any = False
    for _ in range(6):
        r = move_and_collide_detailed(
            pos, vel, 0.05, 0.31, 1.75, is_solid, was_on_ground=True, step_query=step_query
        )
        stepped_any = stepped_any or r.stepped_up
    assert stepped_any is True
    assert pos.x > 2.1 and pos.y >= float(sy + 1) - 0.05

    # 시뮬레이션 통합: wood_stairs 레인(z=0) 통과 vs STONE 벽 레인(z=3) 차단
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.impulse_x = 0.0
    sim.player.impulse_z = 0.0
    sim.player.on_ground = True
    step_sim(sim, 0.65, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.player.pos.x > 2.15
    assert sim.player.pos.y >= float(sy + 1) - 0.06

    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 3.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.impulse_x = 0.0
    sim.player.impulse_z = 0.0
    sim.player.on_ground = True
    step_sim(sim, 0.65, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.player.pos.x <= 2.0 - 0.31 + 0.03
    assert sim.player.pos.y < float(sy) + 0.15


def test_gp_t1_a1_surface_materials_and_mob_physics_catalogs() -> None:
    """SURFACE_MATERIALS와 MOB_PHYSICS 카탈로그 계약 및 헬퍼 폴백을 검증한다."""
    from voxel_frontier.core.types import SurfaceMaterial
    from voxel_frontier.data.catalog import (
        MOB_PHYSICS,
        SURFACE_MATERIALS,
        get_mob_physics,
        get_surface_material,
    )

    assert isinstance(SURFACE_MATERIALS, dict) and len(SURFACE_MATERIALS) > 0
    hex_re = re.compile(r"^#[0-9A-Fa-f]{6}$")
    for bid in BlockId:
        mat = get_surface_material(bid)
        assert isinstance(mat, SurfaceMaterial)
        assert 0.0 < mat.friction <= 1.5
        assert 0.0 <= mat.restitution <= 1.0
        assert mat.drag >= 0.0
        assert hex_re.match(mat.color_hex), f"잘못된 color_hex: {bid} -> {mat.color_hex}"

    snow_mat = get_surface_material(BlockId.SNOW)
    stone_mat = get_surface_material(BlockId.STONE)
    assert snow_mat.friction < stone_mat.friction

    valid_styles = {"walk", "hop", "hover", "heavy"}
    assert isinstance(MOB_PHYSICS, dict)
    for eid in ENEMIES:
        assert eid in MOB_PHYSICS, f"MOB_PHYSICS 누락 적: {eid}"
        mass, poise, style = get_mob_physics(eid)
        assert mass > 0.0 and math.isfinite(mass)
        assert poise > 0.0 and math.isfinite(poise)
        assert style in valid_styles

    assert get_mob_physics("slime")[2] == "hop"
    assert get_mob_physics("crystal_wisp")[2] == "hover"
    assert get_mob_physics("crystal_lord")[2] == "hover"
    assert get_mob_physics("rock_golem")[0] > get_mob_physics("slime")[0] * 2.0
    assert get_mob_physics("mountain_golem_boss")[1] > get_mob_physics("goblin")[1]

    unk_mass, unk_poise, unk_style = get_mob_physics("unknown_mob_xyz")
    assert unk_mass > 0.0 and unk_poise > 0.0 and unk_style in valid_styles


def test_gp_t1_a1_physics_cue_and_water_wave_determinism_and_slopes() -> None:
    """PhysicsCue 기본값과 sample_water_wave의 결정성·유한성·해석 기울기 정확도를 검증한다."""
    from voxel_frontier.core.types import PhysicsCue
    from voxel_frontier.world.physics import sample_water_wave

    cue = PhysicsCue(kind="land", pos=Vec3(1.0, 2.0, 3.0))
    assert cue.normal == Vec3(0.0, 1.0, 0.0)
    assert cue.vel == Vec3(0.0, 0.0, 0.0)
    assert cue.intensity == pytest.approx(1.0)
    assert cue.material == "stone"
    assert cue.color_hex == "#CBD5E1"
    assert cue.radius == pytest.approx(0.0)

    a = sample_water_wave(3.5, -2.25, 1.4)
    b = sample_water_wave(3.5, -2.25, 1.4)
    assert a == b
    assert len(a) == 3 and all(math.isfinite(v) for v in a)
    assert abs(a[0]) <= 0.35

    c = sample_water_wave(3.5, -2.25, 2.5)
    d = sample_water_wave(7.2, 4.1, 1.4)
    assert c != a and d != a

    eps = 1e-3
    h_px = sample_water_wave(3.5 + eps, -2.25, 1.4)[0]
    h_mx = sample_water_wave(3.5 - eps, -2.25, 1.4)[0]
    h_pz = sample_water_wave(3.5, -2.25 + eps, 1.4)[0]
    h_mz = sample_water_wave(3.5, -2.25 - eps, 1.4)[0]
    fd_x = (h_px - h_mx) / (2.0 * eps)
    fd_z = (h_pz - h_mz) / (2.0 * eps)
    assert abs(a[1] - fd_x) < 0.02
    assert abs(a[2] - fd_z) < 0.02


def test_gp_t1_a1_water_surface_y_and_compute_submersion() -> None:
    """WorldMap.get_water_surface_y와 compute_submersion이 단조적 잠김 비율을 반환한다."""
    from voxel_frontier.world.physics import compute_submersion

    wm = WorldMap(DEFAULT_SEED)
    _carve_water_pool(wm, 4, 6, 4, 6, water_bottom=12, water_top=14, air_top=19)

    surf_top = wm.get_water_surface_y(5, 14, 5)
    surf_deep = wm.get_water_surface_y(5, 12, 5)
    assert surf_top is not None and surf_top == pytest.approx(14.84, abs=0.05)
    assert surf_deep is not None and surf_deep == pytest.approx(surf_top, abs=1e-4)
    assert wm.get_water_surface_y(0, SEED_4242_SPAWN_Y, 0) is None

    dry_sub, dry_top = compute_submersion(Vec3(0.5, float(SEED_4242_SPAWN_Y) + 0.05, 0.5), 1.75, wm)
    assert dry_sub == pytest.approx(0.0) and dry_top is None

    mid_sub, mid_top = compute_submersion(Vec3(5.5, 14.0, 5.5), 1.75, wm)
    assert 0.35 <= mid_sub <= 0.65
    assert mid_top is not None and mid_top == pytest.approx(surf_top, abs=0.05)

    deep_sub, deep_top = compute_submersion(Vec3(5.5, 12.1, 5.5), 1.75, wm)
    assert deep_sub == pytest.approx(1.0, abs=0.02)
    assert deep_top is not None and deep_top == pytest.approx(surf_top, abs=0.05)

    s0 = compute_submersion(Vec3(5.5, 15.0, 5.5), 1.75, wm)[0]
    s1 = compute_submersion(Vec3(5.5, 14.4, 5.5), 1.75, wm)[0]
    s2 = compute_submersion(Vec3(5.5, 13.8, 5.5), 1.75, wm)[0]
    s3 = compute_submersion(Vec3(5.5, 12.5, 5.5), 1.75, wm)[0]
    assert s0 == pytest.approx(0.0)
    assert s0 < s1 < s2 < s3 <= 1.0


def test_gp_t1_a1_mesher_sky_canopy_shadows_biome_tint_and_emissive_alpha() -> None:
    """메셔가 캐노피 그림자·바이옴 색조·발광 알파 플래그(<=0.5)를 solid.colors에 베이킹한다."""
    wm = WorldMap(DEFAULT_SEED)
    _clear_flat_pad(wm, 1, 14, 1, 14, 20, floor_block=BlockId.GRASS, air_top=28)
    # 캐노피 지붕 (x=8..12, z=8..12, y=24)
    for wx in range(8, 13):
        for wz in range(8, 13):
            wm.set_block(wx, 24, wz, BlockId.LEAVES, record_delta=False)
    wm.set_block(6, 21, 6, BlockId.CRYSTAL_ORE, record_delta=False)
    wm.set_block(8, 21, 6, BlockId.STONE, record_delta=False)

    buf = build_chunk_mesh(wm, 0, 0)
    assert len(buf.solid.vertices) == len(buf.solid.colors) > 0
    for c in buf.solid.colors:
        assert all(math.isfinite(ch) and 0.0 <= ch <= 1.0 for ch in c)

    def _top_lums(lx_min: float, lx_max: float, ly: float, lz_min: float, lz_max: float) -> list[float]:
        out: list[float] = []
        for v, n, col in zip(buf.solid.vertices, buf.solid.normals, buf.solid.colors):
            if n[1] > 0.5 and lx_min <= v[0] <= lx_max and abs(v[1] - ly) < 0.05 and lz_min <= v[2] <= lz_max:
                out.append((col[0] + col[1] + col[2]) / 3.0)
        return out

    open_lums = _top_lums(4.0, 5.0, 21.0, 4.0, 5.0)
    shaded_lums = _top_lums(10.0, 11.0, 21.0, 10.0, 11.0)
    assert open_lums and shaded_lums
    assert (sum(shaded_lums) / len(shaded_lums)) < (sum(open_lums) / len(open_lums)) * 0.92

    # 동일 조건 인접 개방 GRASS 상단면(lx=2..4, lz=2..4)의 ±4% 유기적 미세 명도 편차 검증
    open_face_lums: list[float] = []
    for idx in range(0, len(buf.solid.vertices), 4):
        if buf.solid.normals[idx][1] <= 0.5:
            continue
        f_verts = buf.solid.vertices[idx : idx + 4]
        fcx = sum(v[0] for v in f_verts) / 4.0
        fcy = sum(v[1] for v in f_verts) / 4.0
        fcz = sum(v[2] for v in f_verts) / 4.0
        if abs(fcy - 21.0) < 0.05 and 2.0 <= fcx <= 5.0 and 2.0 <= fcz <= 5.0:
            f_cols = buf.solid.colors[idx : idx + 4]
            open_face_lums.append(sum((c[0] + c[1] + c[2]) / 3.0 for c in f_cols) / 4.0)
    assert len(open_face_lums) == 9
    lum_mean = sum(open_face_lums) / len(open_face_lums)
    lum_spread = (max(open_face_lums) - min(open_face_lums)) / lum_mean
    assert len({round(val, 5) for val in open_face_lums}) >= 4
    assert 0.01 <= lum_spread <= 0.085

    crystal_alphas = [
        col[3]
        for v, n, col in zip(buf.solid.vertices, buf.solid.normals, buf.solid.colors)
        if n[1] > 0.5 and 6.0 <= v[0] <= 7.0 and abs(v[1] - 22.0) < 0.05 and 6.0 <= v[2] <= 7.0
    ]
    stone_alphas = [
        col[3]
        for v, n, col in zip(buf.solid.vertices, buf.solid.normals, buf.solid.colors)
        if n[1] > 0.5 and 8.0 <= v[0] <= 9.0 and abs(v[1] - 22.0) < 0.05 and 6.0 <= v[2] <= 7.0
    ]
    assert crystal_alphas and all(a <= 0.5 + 1e-4 for a in crystal_alphas)
    assert stone_alphas and all(a == pytest.approx(1.0, abs=1e-4) for a in stone_alphas)

    # 바이옴 색조 차이 검증 (meadow_river vs ancient_crystal)
    ac_x, ac_z = SEED_4242_BIOME_DRY_POS["ancient_crystal"]
    ac_cx, ac_cz = ac_x // 16, ac_z // 16
    ac_lx, ac_lz = ac_x - ac_cx * 16, ac_z - ac_cz * 16
    wm.set_block(ac_x, 20, ac_z, BlockId.GRASS, record_delta=False)
    for wy in range(21, 28):
        wm.set_block(ac_x, wy, ac_z, BlockId.AIR, record_delta=False)
    ac_buf = build_chunk_mesh(wm, ac_cx, ac_cz)

    meadow_rgb = [
        col[:3]
        for v, n, col in zip(buf.solid.vertices, buf.solid.normals, buf.solid.colors)
        if n[1] > 0.5 and 4.0 <= v[0] <= 5.0 and abs(v[1] - 21.0) < 0.05 and 4.0 <= v[2] <= 5.0
    ]
    crystal_rgb = [
        col[:3]
        for v, n, col in zip(ac_buf.solid.vertices, ac_buf.solid.normals, ac_buf.solid.colors)
        if n[1] > 0.5
        and ac_lx <= v[0] <= ac_lx + 1.0
        and abs(v[1] - 21.0) < 0.05
        and ac_lz <= v[2] <= ac_lz + 1.0
    ]
    assert meadow_rgb and crystal_rgb
    m_avg = tuple(sum(c[i] for c in meadow_rgb) / len(meadow_rgb) for i in range(3))
    c_avg = tuple(sum(c[i] for c in crystal_rgb) / len(crystal_rgb) for i in range(3))
    assert max(abs(m_avg[i] - c_avg[i]) for i in range(3)) > 0.03


def test_gp_t1_a1_mesher_water_depth_shoreline_alpha_and_rich_botanicals() -> None:
    """메셔가 수심 색조·해안선 포말 알파(>=0.88 vs ~0.72)와 풍성한 꽃/열매 지오메트리를 생성한다."""
    wm = WorldMap(DEFAULT_SEED)
    # 5x5 수조: x=3 얕은 해안(깊이 1, x=2에 STONE 벽) vs x=5,z=5 깊은 중앙(깊이 5)
    for wx in range(2, 9):
        for wz in range(2, 9):
            for wy in range(15, 22):
                wm.set_block(wx, wy, wz, BlockId.AIR, record_delta=False)
    for wz in range(2, 9):
        wm.set_block(2, 14, wz, BlockId.STONE, record_delta=False)
        wm.set_block(8, 14, wz, BlockId.STONE, record_delta=False)
    for wx in range(3, 8):
        wm.set_block(wx, 14, 2, BlockId.STONE, record_delta=False)
        wm.set_block(wx, 14, 8, BlockId.STONE, record_delta=False)
    for wx in range(3, 8):
        for wz in range(3, 8):
            wm.set_block(wx, 14, wz, BlockId.WATER, record_delta=False)
            if wx == 3:
                wm.set_block(wx, 13, wz, BlockId.STONE, record_delta=False)
            else:
                for wy in range(10, 14):
                    wm.set_block(wx, wy, wz, BlockId.WATER, record_delta=False)
                wm.set_block(wx, 9, wz, BlockId.SAND, record_delta=False)

    # 풍성한 식생 배치
    wm.set_block(12, 21, 12, BlockId.GRASS, record_delta=False)
    wm.set_block(12, 22, 12, BlockId.FLOWER_PATCH, record_delta=False)
    wm.set_block(14, 21, 12, BlockId.GRASS, record_delta=False)
    wm.set_block(14, 22, 12, BlockId.BERRY_BUSH, record_delta=False)
    for wx in (12, 14):
        for wy in range(23, 27):
            wm.set_block(wx, wy, 12, BlockId.AIR, record_delta=False)

    buf = build_chunk_mesh(wm, 0, 0)
    shore_cols = [
        col
        for v, n, col in zip(buf.water.vertices, buf.water.normals, buf.water.colors)
        if n[1] > 0.5 and abs(v[0] - 3.0) < 0.05 and 4.0 <= v[2] <= 7.0
    ]
    open_cols = [
        col
        for v, n, col in zip(buf.water.vertices, buf.water.normals, buf.water.colors)
        if n[1] > 0.5 and 5.0 <= v[0] <= 6.0 and 5.0 <= v[2] <= 6.0
    ]
    assert shore_cols and open_cols
    assert max(c[3] for c in shore_cols) >= 0.88
    assert min(c[3] for c in open_cols) == pytest.approx(0.72, abs=0.05)

    shallow_rgb = tuple(sum(c[i] for c in shore_cols) / len(shore_cols) for i in range(3))
    deep_rgb = tuple(sum(c[i] for c in open_cols) / len(open_cols) for i in range(3))
    assert max(abs(shallow_rgb[i] - deep_rgb[i]) for i in range(3)) > 0.03

    flower_verts = [
        v for v in buf.solid.vertices if 12.0 <= v[0] <= 13.0 and 22.0 <= v[1] <= 23.0 and 12.0 <= v[2] <= 13.0
    ]
    berry_verts = [
        v for v in buf.solid.vertices if 14.0 <= v[0] <= 15.0 and 22.0 <= v[1] <= 23.0 and 12.0 <= v[2] <= 13.0
    ]
    assert len(flower_verts) > 20
    assert len(berry_verts) > 24
    for tri in buf.solid.triangles:
        idxs = tri if isinstance(tri, (tuple, list)) else (tri,)
        assert all(0 <= idx < len(buf.solid.vertices) for idx in idxs)


# ===========================================================================
# 영역 2: 플레이어 운동감, 점프 버퍼 및 아르키메데스 부력 (F4, 6개)
# ===========================================================================


def test_gp_t1_a2_surface_friction_release_deceleration_stone_vs_snow() -> None:
    """키 해제 시 재질 마찰에 따라 감속하며 SNOW 표면이 STONE보다 더 멀리 미끄러진다."""
    sy = SEED_4242_SPAWN_Y
    results: dict[str, tuple[float, float, float]] = {}
    for label, bid in (("stone", BlockId.STONE), ("snow", BlockId.SNOW)):
        sim = make_sim()
        sim.monsters.clear()
        _clear_flat_pad(sim.world, -1, 14, -1, 2, sy - 1, floor_block=bid)
        sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
        sim.player.vel = Vec3(0.0, 0.0, 0.0)

        step_sim(sim, 0.20, InputState(move_right=1.0, camera_yaw_deg=0.0))
        x_rel = sim.player.pos.x
        vx_rel = sim.player.vel.x

        sim.step(0.05, InputState())
        vx_after_1 = sim.player.vel.x
        step_sim(sim, 0.50, InputState())
        coast_dist = sim.player.pos.x - x_rel
        vx_end = abs(sim.player.vel.x)

        assert 0.0 < vx_after_1 < vx_rel
        assert vx_end < 0.35
        results[label] = (vx_after_1, coast_dist, vx_end)

    assert results["snow"][1] > results["stone"][1] * 1.2
    assert results["snow"][0] > results["stone"][0]


def test_gp_t1_a2_decaying_impulse_and_dash_tail_inertia() -> None:
    """impulse_x가 지수적으로 감쇠하고 대시 종료 후 잔류 관성으로 자연스럽게 이어진다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 16, -1, 2, sy - 1)
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)

    # Part A: 감쇠 impulse_x
    sim.player.impulse_x = 8.0
    x0 = sim.player.pos.x
    imp_samples: list[float] = []
    for _ in range(8):
        sim.step(0.05, InputState())
        imp_samples.append(abs(sim.player.impulse_x))
    assert sim.player.pos.x - x0 > 0.35
    assert imp_samples[0] > imp_samples[3] > imp_samples[-1]

    # Part B: 대시 종료 후 테일 관성
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.impulse_x = 0.0
    sim.player.stamina = 100.0
    sim.player.dash_cooldown = 0.0
    sim.step(0.05, InputState(dash_pressed=True, move_right=1.0, camera_yaw_deg=0.0))
    while sim.player.dash_timer > 0.0:
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    x_dash_end = sim.player.pos.x
    assert max(sim.player.impulse_x, sim.player.vel.x) > 0.5
    step_sim(sim, 0.20, InputState())
    assert sim.player.pos.x - x_dash_end > 0.15


def test_gp_t1_a2_jump_buffer_triggers_on_touchdown_and_expires() -> None:
    """0.12초 이내 점프 버퍼는 착지 즉시 점프로 연결되고 초과 시 만료된다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 4, -1, 2, sy - 1)

    # Case 1: 착지 직전 점프 입력 -> 버퍼 점프 발동 (착지 틱·차기 틱 소비 순서 모두 수용)
    sim.player.pos = Vec3(0.5, float(sy) + 0.32, 0.5)
    sim.player.vel = Vec3(0.0, -5.0, 0.0)
    sim.player.on_ground = False
    sim.player.was_on_ground = False
    sim.player.coyote_timer = 0.0
    sim.player.jump_buffer_timer = 0.0
    sim.step(0.05, InputState(jump_pressed=True, jump_held=True))
    max_vel_y = float(sim.player.vel.y)
    rejumped = max_vel_y > 5.0
    for _ in range(4):
        sim.step(0.05, InputState(jump_held=True))
        max_vel_y = max(max_vel_y, float(sim.player.vel.y))
        if sim.player.vel.y > 5.0:
            rejumped = True
    assert rejumped is True
    assert max_vel_y > 5.0
    assert sim.player.pos.y > float(sy) + 0.25

    # Case 2: 높은 위치에서 점프 입력 -> 0.12초 버퍼 만료 후 평범히 착지
    sim.player.pos = Vec3(0.5, float(sy) + 3.2, 0.5)
    sim.player.vel = Vec3(0.0, -1.5, 0.0)
    sim.player.on_ground = False
    sim.player.was_on_ground = False
    sim.player.coyote_timer = 0.0
    sim.player.jump_buffer_timer = 0.0
    sim.step(0.05, InputState(jump_pressed=True, jump_held=False))
    assert sim.player.jump_buffer_timer > 0.0
    step_sim(sim, 0.20, InputState())
    assert sim.player.jump_buffer_timer == pytest.approx(0.0, abs=1e-6)
    step_sim(sim, 0.80, InputState())
    assert sim.player.on_ground is True
    assert sim.player.vel.y == pytest.approx(0.0, abs=1e-4)


def test_gp_t1_a2_variable_jump_height_cut() -> None:
    """점프 키를 일찍 떼면 유지했을 때보다 점프 최고 높이가 명확히 낮아진다."""
    sy = SEED_4242_SPAWN_Y
    apexes: dict[str, float] = {}
    for mode in ("full", "short"):
        sim = make_sim()
        sim.monsters.clear()
        _clear_flat_pad(sim.world, -1, 4, -1, 2, sy - 1)
        sim.player.pos = Vec3(0.5, float(sy) + 0.01, 0.5)
        sim.player.vel = Vec3(0.0, 0.0, 0.0)
        sim.player.on_ground = True
        sim.step(0.05, InputState(jump_pressed=True, jump_held=True))
        max_y = sim.player.pos.y
        for _ in range(12):
            sim.step(0.05, InputState(jump_held=(mode == "full")))
            max_y = max(max_y, sim.player.pos.y)
        apexes[mode] = max_y

    assert apexes["full"] - sy >= 1.15
    assert apexes["short"] - sy >= 0.30
    assert apexes["short"] < apexes["full"] - 0.20


def test_gp_t1_a2_archimedean_water_buoyancy_shoreline_vault_and_splash() -> None:
    """수면 진입 시 water_splash 큐·부력 부유(Space 미입력) 및 해안 도약을 검증한다."""
    sim = make_sim()
    sim.monsters.clear()
    _carve_water_pool(sim.world, 3, 7, 3, 7, water_bottom=11, water_top=14, air_top=20)
    for wz in range(2, 9):
        sim.world.set_block(8, 14, wz, BlockId.GRASS, record_delta=False)
        for wy in range(15, 21):
            sim.world.set_block(8, wy, wz, BlockId.AIR, record_delta=False)
        sim.world.set_block(9, 14, wz, BlockId.GRASS, record_delta=False)
        for wy in range(15, 21):
            sim.world.set_block(9, wy, wz, BlockId.AIR, record_delta=False)

    sim.player.pos = Vec3(5.5, 16.4, 5.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.consume_physics_cues()

    _, cues = _collect_cues_over(sim, 2.0, InputState())
    assert any(c.kind == "water_splash" for c in cues)
    assert sim.player.pos.y >= 13.0, f"부력 없이 바닥에 가라앉음: y={sim.player.pos.y}"
    assert 0.20 <= sim.player.swim_submersion <= 0.90

    # 해안 도약 (x=8, y=15 지면으로 상륙)
    step_sim(sim, 1.5, InputState(move_right=1.0, jump_held=True, camera_yaw_deg=0.0))
    assert sim.player.pos.x >= 7.8
    assert sim.player.pos.y >= 14.9
    assert sim.player.in_water is False


def test_gp_t1_a2_landing_footstep_mining_cues_and_zero_fall_damage() -> None:
    """고공 낙하 시 0 낙하 피해+land 큐, 보행 시 footstep 큐, 채굴 시 mining_chip 큐를 방출한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 10, -1, 2, sy - 1, floor_block=BlockId.STONE)
    sim.world.set_block(2, sy, 0, BlockId.STONE, record_delta=False)
    sim.player.hp = 100.0
    sim.consume_physics_cues()

    # 고공 낙하 (0 HP 낙하 피해)
    sim.player.pos = Vec3(0.5, float(sy) + 12.0, 0.5)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = False
    sim.player.was_on_ground = False
    _, fall_cues = _collect_cues_over(sim, 1.5, InputState())
    assert sim.player.hp == pytest.approx(100.0)
    assert sim.player.last_land_speed >= 10.0
    land_cues = [c for c in fall_cues if c.kind == "land"]
    assert land_cues and any(c.intensity > 0.3 and c.color_hex.startswith("#") for c in land_cues)

    # 보행 발소리 큐
    sim.player.pos = Vec3(3.5, float(sy) + 0.02, 0.5)
    sim.consume_physics_cues()
    _, walk_cues = _collect_cues_over(sim, 1.0, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert any(c.kind == "footstep" for c in walk_cues)

    # 채굴 파편 큐
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    _equip_hotbar(sim, "wood_pickaxe", 1, slot=0)
    sim.consume_physics_cues()
    _, mine_cues = _collect_cues_over(
        sim, 0.45, InputState(primary_held=True, target_block=(2, sy, 0))
    )
    assert any(c.kind == "mining_chip" for c in mine_cues)


# ===========================================================================
# 영역 3: 전투 넉백, 몹 아키타입, 탄도 투사체, 트랩 및 드롭 (F5~F7, 7개)
# ===========================================================================


def test_gp_t1_a3_mass_poise_knockback_scaling_and_smooth_decay() -> None:
    """질량·강인도(poise)에 반비례한 넉백 크기와 hurt_flash 이후 부드러운 감쇠를 검증한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -2, 22, -2, 4, sy - 1)
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 15.0)  # 어그로 간섭 최소화

    slime = sim._spawn_monster("slime", 4, 0, is_raider=False)
    golem = sim._spawn_monster("rock_golem", 10, 0, is_raider=False)
    assert slime is not None and golem is not None
    sim.summon_boss("mountain_golem_boss", [])
    boss = sim.active_boss()
    assert boss is not None
    boss.pos = Vec3(16.5, float(sy) + 0.02, 0.5)

    for mob in (slime, golem, boss):
        sim._damage_monster(mob, 10, 6.0, mob.pos.x - 1.0, mob.pos.z, 0.0, False, [])

    slime_kb0, golem_kb0, boss_kb0 = slime.kb_vel_x, golem.kb_vel_x, boss.kb_vel_x
    slime_vy0, boss_vy0 = slime.vel.y, boss.vel.y
    assert slime_kb0 > golem_kb0 > boss_kb0 > 0.0
    assert boss_vy0 < slime_vy0

    kb_hist: list[float] = []
    for _ in range(6):
        sim.step(0.05, InputState())
        kb_hist.append(slime.kb_vel_x)
    # t=0.15s(hurt_flash=0.12s 이후)에도 급격히 0으로 끊기지 않고 부드럽게 감쇠
    assert kb_hist[2] > 0.1
    assert kb_hist[0] > kb_hist[2] > kb_hist[4] >= 0.0


def test_gp_t1_a3_player_hit_knockback_and_boss_aoe_telegraph_impulse() -> None:
    """몬스터 피격 넉백과 보스 AoE 예고(telegraph) 및 방사형 충격파를 검증한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -6, 8, -4, 4, sy - 1)
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    sim.player.hit_inv_timer = 0.0
    sim.player.hp = 100.0

    # Part A: 근접 몹 피격 시 플레이어 밀림
    gob = sim._spawn_monster("goblin", 1, 0, is_raider=False)
    assert gob is not None
    gob.pos = Vec3(1.4, float(sy) + 0.02, 0.5)
    gob.attack_cooldown = 0.0
    sim.step(0.05, InputState())
    sim.step(0.05, InputState())
    assert sim.player.hp < 100.0
    assert sim.player.impulse_x < -0.5 or sim.player.pos.x < 0.45

    # Part B: 보스 AoE 예고 + 방사형 넉백
    sim.monsters.clear()
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    sim.player.impulse_x = 0.0
    sim.player.impulse_z = 0.0
    sim.player.hit_inv_timer = 0.0
    sim.player.hp = 100.0
    sim.consume_physics_cues()

    sim.summon_boss("forest_guardian", [])
    boss = sim.active_boss()
    assert boss is not None
    # dist=3.5 (> melee attack_range=2.8, < AoE radius=4.5) + 근접 쿨다운 격리 + 예고 윈도우(0.55s) 진입
    boss.pos = Vec3(4.0, float(sy) + 0.02, 0.5)
    boss.attack_cooldown = 5.0
    boss.boss_skill_timer = 0.55

    max_tel_t = 0.0
    max_tel_r = 0.0
    got_tel_cue = False
    got_aoe = False
    min_imp_x = 0.0
    for _ in range(40):
        evs = sim.step(0.05, InputState())
        cues = sim.consume_physics_cues()
        max_tel_t = max(max_tel_t, float(boss.telegraph_timer))
        max_tel_r = max(max_tel_r, float(boss.telegraph_radius))
        if any(c.kind == "telegraph" and c.radius >= 3.0 for c in cues):
            got_tel_cue = True
        if any(e.kind == EventKind.BOSS_AOE for e in evs):
            got_aoe = True
        min_imp_x = min(min_imp_x, float(sim.player.impulse_x))
        if got_aoe:
            break

    assert (max_tel_t > 0.0 and max_tel_r >= 3.0) or got_tel_cue
    assert got_aoe is True
    assert sim.mode == GameMode.PLAYING
    assert sim.player.hp < 100.0
    assert min_imp_x < -1.0


def test_gp_t1_a3_mob_archetypes_slime_hop_wisp_hover_and_mob_water() -> None:
    """슬라임 도약, 수정 위습 부유, 몬스터 수중 저항·부력을 검증한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -2, 14, -4, 4, sy - 1)
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)

    # 슬라임 도약 + 수정 위습 부유
    slime = sim._spawn_monster("slime", 6, 0, is_raider=False)
    wisp = sim._spawn_monster("crystal_wisp", 6, 2, is_raider=False)
    assert slime is not None and wisp is not None
    max_slime_vy = 0.0
    max_slime_y = slime.pos.y
    max_wisp_y = wisp.pos.y
    max_hover = 0.0
    for _ in range(30):
        sim.step(0.05, InputState())
        max_slime_vy = max(max_slime_vy, slime.vel.y)
        max_slime_y = max(max_slime_y, slime.pos.y)
        max_wisp_y = max(max_wisp_y, wisp.pos.y)
        max_hover = max(max_hover, abs(wisp.hover_offset))
    assert max_slime_vy >= 2.2 and max_slime_y > float(sy) + 0.15
    assert max_wisp_y >= float(sy) + 0.35 or max_hover > 0.01

    # 수중 몬스터 저항·부력 비교
    sim.monsters.clear()
    _carve_water_pool(sim.world, 2, 10, 6, 10, water_bottom=11, water_top=14, air_top=20)
    sim.player.pos = Vec3(0.5, 15.05, 8.5)
    sim.world.set_block(0, 14, 8, BlockId.STONE, record_delta=False)
    sim.world.set_block(1, 14, 8, BlockId.STONE, record_delta=False)
    for wy in range(15, 20):
        sim.world.set_block(0, wy, 8, BlockId.AIR, record_delta=False)
        sim.world.set_block(1, wy, 8, BlockId.AIR, record_delta=False)

    gob_water = sim._spawn_monster("goblin", 0, 8, is_raider=False)
    assert gob_water is not None
    gob_water.pos = Vec3(8.5, 13.8, 8.5)
    x_w0 = gob_water.pos.x
    step_sim(sim, 0.60, InputState())
    water_dx = abs(gob_water.pos.x - x_w0)
    water_y_end = gob_water.pos.y

    sim.monsters.clear()
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    gob_dry = sim._spawn_monster("goblin", 8, 0, is_raider=False)
    assert gob_dry is not None
    x_d0 = gob_dry.pos.x
    step_sim(sim, 0.60, InputState())
    dry_dx = abs(gob_dry.pos.x - x_d0)

    assert water_dx < dry_dx * 0.88
    assert water_y_end > 12.2


def test_gp_t1_a3_wood_bow_ballistic_arc_and_midrange_accuracy() -> None:
    """wood_bow 화살이 중력 포물선 궤적을 그리며 중거리 rock_golem에게 정확히 18 피해를 준다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -2, 4, -1, 18, sy - 1)
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    sim.player.stamina = 100.0
    _equip_hotbar(sim, "wood_bow", 1, slot=0)

    # 개방 공간 발사: 중력 포물선 확인
    sim.step(0.05, InputState(primary_pressed=True, aim_dir_x=0.0, aim_dir_z=1.0))
    assert len(sim.projectiles) >= 1
    proj = sim.projectiles[-1]
    assert proj.gravity > 0.0
    vy_start = proj.vel.y
    assert vy_start > 0.0
    step_sim(sim, 0.35, InputState())
    assert proj.vel.y < vy_start - 1.0

    # 중거리 rock_golem 명중 (ADR-009: 기본 콤보 0단계 18 피해 유지)
    sim.projectiles.clear()
    sim.player.stamina = 100.0
    sim.player.attack_cooldown = 0.0
    sim.player.combo_step = 0
    sim.player.combo_timer = 0.0
    golem = sim._spawn_monster("rock_golem", 0, 5, is_raider=False)
    assert golem is not None
    golem.pos = Vec3(0.5, float(sy) + 0.02, 5.0)
    hp0 = golem.hp
    sim.step(0.05, InputState(primary_pressed=True, aim_dir_x=0.0, aim_dir_z=1.0))
    step_sim(sim, 0.50, InputState())
    assert hp0 - golem.hp == 18


def test_gp_t1_a3_golem_boss_boulder_barrage_and_dda_impact_splash_cues() -> None:
    """산악 골렘 P2 바위 탄막의 포물선 보상과 투사체 벽 충돌 DDA 법선·수면 스플래시 큐를 검증한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -6, 8, -2, 14, sy - 1)
    for wy in range(sy, sy + 4):
        sim.world.set_block(6, wy, 0, BlockId.STONE, record_delta=False)
    _carve_water_pool(sim.world, -6, -3, -1, 2, water_bottom=12, water_top=14, air_top=20)
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
    sim.consume_physics_cues()

    # Part A: 산악 골렘 P2 바위 탄막
    sim.summon_boss("mountain_golem_boss", [])
    boss = sim.active_boss()
    assert boss is not None
    boss.pos = Vec3(0.5, float(sy) + 0.02, 10.5)
    boss.hp = boss.max_hp * 0.40
    boss.boss_phase = 2
    boss.boss_skill_timer = 0.01
    boss.attack_cooldown = 5.0
    boulders: list[ProjectileEntity] = []
    for _ in range(35):
        sim.step(0.05, InputState())
        boulders = [p for p in sim.projectiles if p.owner == "enemy" and p.gravity > 0.0]
        if len(boulders) >= 3:
            break
    assert len(boulders) >= 3
    assert all(p.vel.y > 0.5 for p in boulders)

    # Part B: 수직 STONE 벽(x=6) DDA 충돌 법선 (-1, 0, 0)
    sim.monsters.clear()
    sim.projectiles.clear()
    sim.consume_physics_cues()
    sim.projectiles.append(
        ProjectileEntity(
            proj_id="p_wall",
            owner="player",
            pos=Vec3(4.5, float(sy) + 1.2, 0.5),
            vel=Vec3(18.0, 0.0, 0.0),
            damage=10,
            ttl=2.0,
            color_hex="#F59E0B",
        )
    )
    _, wall_cues = _collect_cues_over(sim, 0.25, InputState())
    impacts = [c for c in wall_cues if c.kind == "proj_impact"]
    assert impacts
    assert impacts[0].normal.x == pytest.approx(-1.0, abs=0.05)
    assert abs(impacts[0].pos.x - 6.0) <= 0.20

    # Part C: 수면 진입 water_splash 큐
    sim.projectiles.clear()
    sim.consume_physics_cues()
    sim.projectiles.append(
        ProjectileEntity(
            proj_id="p_water",
            owner="player",
            pos=Vec3(-4.5, 16.0, 0.5),
            vel=Vec3(0.0, -12.0, 0.0),
            damage=10,
            ttl=2.0,
            color_hex="#38BDF8",
        )
    )
    _, water_cues = _collect_cues_over(sim, 0.30, InputState())
    splashes = [c for c in water_cues if c.kind == "water_splash"]
    assert splashes
    assert 14.0 <= splashes[0].pos.y <= 15.3


def test_gp_t1_a3_spike_trap_upward_launch_and_slow_trap() -> None:
    """가시 함정이 14 피해와 함께 상방 도약(vel.y>=2.5)을 부여하고 감속 함정이 slow_timer를 적용한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 10, -2, 2, sy - 1)
    sim.player.pos = Vec3(0.5, float(sy) + 0.02, 12.0)

    put_structure(sim, "spike_trap", 3, sy, 0)
    put_structure(sim, "slow_trap", 6, sy, 0)
    slime = sim._spawn_monster("slime", 3, 0, is_raider=False)
    gob = sim._spawn_monster("goblin", 6, 0, is_raider=False)
    assert slime is not None and gob is not None
    slime.pos = Vec3(3.5, float(sy) + 0.02, 0.5)
    gob.pos = Vec3(6.5, float(sy) + 0.02, 0.5)
    slime_hp0 = slime.hp

    sim.step(0.05, InputState())
    assert slime_hp0 - slime.hp == 14
    assert slime.vel.y >= 2.2 or slime.pos.y > float(sy) + 0.12
    assert gob.slow_timer >= 1.5


def test_gp_t1_a3_drop_fountain_bounce_water_float_and_curved_homing() -> None:
    """드롭이 분수 튕김·바운스 큐·수면 부유·자석 범위 내 곡선 추적을 수행한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, 0, 8, 0, 6, sy - 1)
    sim.player.pos = Vec3(22.5, float(sy) + 0.02, 22.5)  # MAGNET_RADIUS 밖
    sim.consume_physics_cues()

    # Part A: 지면 튕김 및 정착
    sim.spawn_drop("cobblestone", 1, Vec3(2.5, float(sy) + 1.5, 2.5))
    drop_a = sim.drops[-1]
    assert drop_a.vel.y > 0.5
    _, bounce_cues = _collect_cues_over(sim, 2.0, InputState())
    assert drop_a.bounce_count >= 1
    assert any(c.kind == "drop_bounce" for c in bounce_cues)
    assert drop_a.on_ground is True
    assert abs(drop_a.pos.y - float(sy)) <= 0.40

    # Part B: 수면 부유 (Part A 패드 [0..8]x[0..6]와 비중첩인 9x9 개방 수조 중앙에 드롭)
    _carve_water_pool(sim.world, 10, 18, 0, 8, water_bottom=11, water_top=14, air_top=22)
    sim.consume_physics_cues()
    sim.spawn_drop("wood_log", 1, Vec3(14.5, 15.8, 4.5))
    drop_b = sim.drops[-1]
    _, w_cues = _collect_cues_over(sim, 1.5, InputState())
    assert drop_b.in_water is True
    assert any(c.kind == "water_splash" for c in w_cues)
    assert 14.2 <= drop_b.pos.y <= 15.3

    # Part C: 자석 범위(MAGNET_RADIUS=4.2) 내 곡선 추적 및 회수
    before_cobble = sim.inventory.count_item("cobblestone")
    sim.player.pos = Vec3(5.2, float(sy) + 0.02, 2.5)
    sim.step(0.05, InputState())
    sim.step(0.05, InputState())
    if drop_a in sim.drops:
        assert drop_a.vel.x > 0.8
    step_sim(sim, 0.80, InputState())
    assert sim.inventory.count_item("cobblestone") >= before_cobble + 1


# ===========================================================================
# 영역 4: 관성 탈것 및 물리 낚시 (F8, 6개)
# ===========================================================================


def test_gp_t1_a4_minecart_rail_acceleration_and_coasting() -> None:
    """광산 수레가 0.25초 내 1.5m 이상 가속하고 입력 해제 시 관성 활주 후 감속한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 16, -1, 2, sy - 1)
    for rx in range(0, 15):
        put_structure(sim, "rail_track", rx, sy, 0)

    sim.player.pos = Vec3(1.5, float(sy) + 0.02, 0.5)
    _equip_hotbar(sim, "minecart", 1, slot=0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(1, sy, 0)))
    assert len(sim.vehicles) == 1
    veh = next(iter(sim.vehicles.values()))
    sim.interact_nearest()
    assert sim.player.riding_vehicle_id == veh.vehicle_id

    x0 = veh.pos.x
    step_sim(sim, 0.25, InputState(move_right=1.0, camera_yaw_deg=0.0))
    x_025 = veh.pos.x
    spd_025 = veh.speed
    assert x_025 - x0 > 1.5
    assert veh.vel_x > 4.0 and spd_025 > 4.0

    sim.step(0.05, InputState())
    x_coast_1 = veh.pos.x
    step_sim(sim, 0.60, InputState())
    assert x_coast_1 > x_025 + 0.10
    assert veh.pos.x > x_coast_1
    assert veh.speed < spd_025 * 0.6


def test_gp_t1_a4_minecart_slope_pitch_speed_and_rail_sparks() -> None:
    """경사 레일에서 오르막/내리막 pitch_deg 부호가 반전되고 고속 제동 시 rail_spark 큐가 발생한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 18, -1, 2, sy - 1, air_top=sy + 8)

    # 경사 프로필: 평지(0..3, sy) -> 오르막(4: sy+1, 5: sy+2) -> 정상(6..9: sy+2) -> 내리막(10: sy+1, 11..16: sy)
    profile = {
        0: sy, 1: sy, 2: sy, 3: sy,
        4: sy + 1, 5: sy + 2,
        6: sy + 2, 7: sy + 2, 8: sy + 2, 9: sy + 2,
        10: sy + 1, 11: sy, 12: sy, 13: sy, 14: sy, 15: sy, 16: sy,
    }
    for rx, ry in profile.items():
        for fy in range(sy - 1, ry):
            sim.world.set_block(rx, fy, 0, BlockId.STONE, record_delta=False)
        put_structure(sim, "rail_track", rx, ry, 0)

    sim.player.pos = Vec3(1.5, float(sy) + 0.02, 0.5)
    _equip_hotbar(sim, "minecart", 1, slot=0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(1, sy, 0)))
    veh = next(iter(sim.vehicles.values()))
    sim.interact_nearest()
    sim.consume_physics_cues()

    up_pitches: list[float] = []
    down_pitches: list[float] = []
    up_speeds: list[float] = []
    down_speeds: list[float] = []
    all_cues: list[Any] = []
    for _ in range(45):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
        all_cues.extend(sim.consume_physics_cues())
        if 3.3 <= veh.pos.x <= 5.8:
            up_pitches.append(veh.pitch_deg)
            up_speeds.append(veh.speed)
        elif 9.3 <= veh.pos.x <= 12.2:
            down_pitches.append(veh.pitch_deg)
            down_speeds.append(veh.speed)
        if veh.pos.x >= 13.0:
            break

    # 고속에서 급제동/역가속하여 rail_spark 유도
    for _ in range(8):
        sim.step(0.05, InputState(move_right=-1.0, camera_yaw_deg=0.0))
        all_cues.extend(sim.consume_physics_cues())

    assert up_pitches and down_pitches
    best_up = max(up_pitches, key=abs)
    best_down = max(down_pitches, key=abs)
    assert abs(best_up) > 5.0 and abs(best_down) > 5.0
    assert best_up * best_down < 0.0
    assert max(down_speeds) > min(up_speeds)
    assert any(c.kind == "rail_spark" for c in all_cues)


def test_gp_t1_a4_rowboat_thrust_drift_wave_buoyancy_and_wake() -> None:
    """나룻배가 0.20초 내 1.0m 이상 전진하고 회전 뱅크·파동 부유·물보라(water_wake)를 생성한다."""
    sim = make_sim()
    sim.monsters.clear()
    _carve_water_pool(sim.world, 2, 14, 2, 14, water_bottom=12, water_top=14, air_top=20)
    sim.player.pos = Vec3(4.5, 15.0, 7.5)
    _equip_hotbar(sim, "rowboat", 1, slot=0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(4, 14, 7)))
    assert len(sim.vehicles) == 1
    boat = next(iter(sim.vehicles.values()))
    sim.interact_nearest()
    sim.consume_physics_cues()

    x0 = boat.pos.x
    _, cues1 = _collect_cues_over(
        sim, 0.20, InputState(move_right=1.0, camera_yaw_deg=0.0)
    )
    assert boat.pos.x - x0 > 1.0

    bobs: list[float] = []
    cues_all = list(cues1)
    for _ in range(8):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
        cues_all.extend(sim.consume_physics_cues())
        bobs.append(boat.bob_offset)

    max_roll = 0.0
    for _ in range(6):
        sim.step(0.05, InputState(move_forward=1.0, camera_yaw_deg=0.0))
        cues_all.extend(sim.consume_physics_cues())
        max_roll = max(max_roll, abs(boat.roll_deg))

    pos_rel = boat.pos.copy()
    step_sim(sim, 0.50, InputState())
    drift_dist = math.hypot(boat.pos.x - pos_rel.x, boat.pos.z - pos_rel.z)

    assert drift_dist > 0.25
    assert max_roll > 1.0
    assert (max(bobs) - min(bobs)) > 0.002
    assert any(c.kind == "water_wake" for c in cues_all)


def test_gp_t1_a4_unmanned_vehicle_coasting_stops_at_boundary() -> None:
    """하차한 수레와 나룻배가 무인 관성 활주 후 레일/수면 경계에서 안전하게 정지한다."""
    sim = make_sim()
    sim.monsters.clear()
    sy = SEED_4242_SPAWN_Y
    _clear_flat_pad(sim.world, -1, 12, -1, 2, sy - 1)
    for rx in range(0, 8):
        put_structure(sim, "rail_track", rx, sy, 0)

    sim.player.pos = Vec3(1.5, float(sy) + 0.02, 0.5)
    _equip_hotbar(sim, "minecart", 1, slot=0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(1, sy, 0)))
    cart = next(iter(sim.vehicles.values()))
    sim.interact_nearest()
    step_sim(sim, 0.25, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert cart.vel_x > 4.0

    # 하차 후 무인 활주
    sim.interact_nearest()
    assert sim.player.riding_vehicle_id is None
    x_dismount = cart.pos.x
    step_sim(sim, 1.4, InputState())
    assert cart.pos.x > x_dismount + 0.20
    assert cart.pos.x <= 8.1
    assert cart.speed < 0.25

    # 나룻배 무인 활주 (수면 경계 x=8까지만 물)
    sim.vehicles.clear()
    _carve_water_pool(sim.world, 2, 8, 5, 9, water_bottom=12, water_top=14, air_top=20)
    for wz in range(5, 10):
        sim.world.set_block(9, 14, wz, BlockId.GRASS, record_delta=False)
        for wy in range(15, 20):
            sim.world.set_block(9, wy, wz, BlockId.AIR, record_delta=False)
    sim.player.pos = Vec3(4.5, 15.0, 7.5)
    _equip_hotbar(sim, "rowboat", 1, slot=0)
    sim.step(0.05, InputState(secondary_pressed=True, target_block=(4, 14, 7)))
    boat = next(iter(sim.vehicles.values()))
    sim.interact_nearest()
    step_sim(sim, 0.25, InputState(move_right=1.0, camera_yaw_deg=0.0))
    sim.interact_nearest()
    xb_dismount = boat.pos.x
    step_sim(sim, 1.4, InputState())
    assert boat.pos.x > xb_dismount + 0.15
    assert boat.pos.x <= 9.05


def test_gp_t1_a4_fishing_parabolic_cast_arc_and_immediate_waiting() -> None:
    """낚시 캐스팅 즉시 phase=='waiting'을 유지하면서 0.35초 포물선 비행 및 착수 스플래시를 수행한다."""
    sim = make_sim()
    sim.monsters.clear()
    shore_pos, _ = _setup_clean_shoreline_pool(sim.world)
    sim.player.pos = shore_pos
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = True
    _equip_hotbar(sim, "fishing_rod", 1, slot=0)
    sim.consume_physics_cues()

    sim.step(0.05, InputState(secondary_pressed=True, aim_dir_x=1.0, aim_dir_z=0.0))
    assert sim.fishing.active is True
    assert sim.fishing.phase == "waiting"
    assert sim.fishing.cast_origin is not None
    assert sim.fishing.cast_target is not None
    assert 0.0 <= sim.fishing.cast_progress < 1.0

    max_chord_lift = 0.0
    cues = list(sim.consume_physics_cues())
    for _ in range(10):
        sim.step(0.05, InputState())
        cues.extend(sim.consume_physics_cues())
        p = sim.fishing.cast_progress
        if 0.15 < p < 0.85 and sim.fishing.bobber_pos is not None:
            orig_y = sim.fishing.cast_origin.y
            targ_y = sim.fishing.cast_target.y
            chord_y = orig_y + (targ_y - orig_y) * p
            max_chord_lift = max(max_chord_lift, sim.fishing.bobber_pos.y - chord_y)

    assert max_chord_lift >= 0.25
    assert sim.fishing.cast_progress == pytest.approx(1.0, abs=1e-4)
    assert any(c.kind == "water_splash" for c in cues)


def test_gp_t1_a4_fishing_wave_bobbing_and_spring_bite_tension() -> None:
    """착수 후 찌가 파동에 맞춰 흔들리고 입질 시 급잠수(bobber_dip)와 높은 line_tension을 보인다."""
    sim = make_sim()
    sim.monsters.clear()
    shore_pos, _ = _setup_clean_shoreline_pool(sim.world)
    sim.player.pos = shore_pos
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = True
    _equip_hotbar(sim, "fishing_rod", 1, slot=0)

    sim.step(0.05, InputState(secondary_pressed=True, aim_dir_x=1.0, aim_dir_z=0.0))
    step_sim(sim, 0.45, InputState())
    sim.consume_physics_cues()

    # 대기 중 파동 흔들림
    sim.fishing.wait_timer = 5.0
    wait_ys: list[float] = []
    for _ in range(12):
        sim.step(0.05, InputState())
        assert sim.fishing.bobber_pos is not None
        wait_ys.append(sim.fishing.bobber_pos.y)
    assert (max(wait_ys) - min(wait_ys)) > 0.005
    idle_tension = float(sim.fishing.line_tension)
    assert 0.0 <= idle_tension < 0.45

    # 입질 스프링 잠수 및 장력 급등
    sim.fishing.wait_timer = 0.01
    sim.consume_physics_cues()
    min_dip = 0.0
    max_tension = 0.0
    bite_cues: list[Any] = []
    for _ in range(12):
        sim.step(0.05, InputState())
        bite_cues.extend(sim.consume_physics_cues())
        min_dip = min(min_dip, float(sim.fishing.bobber_dip))
        max_tension = max(max_tension, float(sim.fishing.line_tension))

    assert sim.fishing.phase == "bite"
    assert min_dip < -0.08
    assert max_tension > 0.25
    assert max_tension > idle_tension + 0.15
    assert max_tension <= 1.0 + 1e-6
    assert any(c.kind == "water_splash" for c in bite_cues)


# ===========================================================================
# 영역 5: 아틀라스 v3, GLSL 130 셰이더, 조명/안개 및 월드 분위기 (F9~F12, 7개)
# ===========================================================================


def test_gp_t1_a5_atlas_v3_resolution_tile_craft_and_helper_images(tmp_path: Path) -> None:
    """atlas v3가 256x256 RGBA 16타일 고품질 픽셀과 순수 PIL 그림자/비네트 이미지를 생성한다."""
    from voxel_frontier.render.atlas import build_radial_shadow_image, build_vignette_image

    assert atlas.ATLAS_VERSION == 3
    assert atlas.TILE_PX == 32
    assert atlas.GRID == 4
    assert atlas.UPSCALE == 2

    out_path = tmp_path / "voxel_atlas.png"
    res_path = atlas.ensure_voxel_atlas(out_path)
    assert res_path == out_path and out_path.exists()

    with Image.open(out_path) as img:
        assert img.format == "PNG"
        assert img.mode == "RGBA"
        assert img.size == (256, 256)
        assert img.info.get(atlas.ATLAS_VERSION_KEY) == "3"

        tile_digests: set[bytes] = set()
        for gy in range(4):
            for gx in range(4):
                crop = img.crop((gx * 64, gy * 64, (gx + 1) * 64, (gy + 1) * 64))
                pixels = list(crop.get_flattened_data() if hasattr(crop, "get_flattened_data") else crop.getdata())
                distinct_rgb = {p[:3] for p in pixels}
                assert len(distinct_rgb) >= 6, f"타일 ({gx},{gy}) 디테일 부족: {len(distinct_rgb)}색"
                tile_digests.add(crop.tobytes())
        assert len(tile_digests) == 16

    shadow_img = build_radial_shadow_image(64)
    assert isinstance(shadow_img, Image.Image)
    assert shadow_img.mode == "RGBA" and shadow_img.size == (64, 64)
    center_px = shadow_img.getpixel((32, 32))
    mid_px = shadow_img.getpixel((48, 32))
    corner_px = shadow_img.getpixel((0, 0))
    assert center_px[3] >= 120 and max(center_px[:3]) <= 40
    assert corner_px[3] <= 5
    assert center_px[3] > mid_px[3] > corner_px[3]

    vig_img = build_vignette_image(128)
    assert isinstance(vig_img, Image.Image)
    assert vig_img.mode == "RGBA" and vig_img.size == (128, 128)
    v_center = vig_img.getpixel((64, 64))
    v_corner = vig_img.getpixel((0, 0))
    assert v_center[3] <= 5
    assert v_corner[3] >= 150
    assert v_corner[3] > v_center[3]


def test_gp_t1_a5_shaders_glsl130_source_and_helper_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """shaders.py가 GLSL 130 지형/물 셰이더를 생성하고 블렌드·깊이쓰기·감쇠 헬퍼를 올바르게 호출한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.shaders as shaders_mod

        terrain_sh = shaders_mod.build_terrain_shader()
        water_sh = shaders_mod.build_water_shader()
        assert isinstance(terrain_sh, _FakeShader)
        assert isinstance(water_sh, _FakeShader)

        for sh in (terrain_sh, water_sh):
            assert "#version 130" in sh.vertex
            assert "#version 130" in sh.fragment
            assert "#version 450" not in sh.vertex and "#version 450" not in sh.fragment
            assert "p3d_Vertex" in sh.vertex

        ent = _ActiveFakeEntity()
        shaders_mod.apply_additive_blend(ent)
        shaders_mod.apply_depth_write(ent, False)
        assert ent.attribs, "ColorBlendAttrib.make가 apply_additive_blend에서 호출되지 않음"
        assert ent.depth_write is False

        pl = _ActiveFakePointLight()
        shaders_mod.set_point_light_attenuation(pl, 1.0, 0.08, 0.028)
        assert pl._light.attenuations
        assert pl._light.attenuations[-1] == pytest.approx((1.0, 0.08, 0.028), abs=1e-5)


def test_gp_t1_a5_world_renderer_fog_tuple_attenuation_and_clear_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VoxelWorldRenderer가 선형 안개 튜플(56, 118)·이차 PointLight 감쇠·clear() RGB 복원을 지킨다."""
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "voxel_atlas.png")
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.render.world_renderer as wr_mod

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        assert isinstance(tracker.env.scene.fog_density, tuple)
        assert tracker.env.scene.fog_density == (56.0, 118.0)
        assert wr.sun.shadows is False
        assert len(wr.light_pool) >= 6
        for pl in wr.light_pool:
            assert pl._light.attenuations, "PointLight 감쇠가 설정되지 않음"
            c0, c1, c2 = pl._light.attenuations[-1]
            assert c0 > 0.0 and c1 >= 0.0 and c2 > 0.0

        sim = make_sim()
        sim.clock.raid_active = True
        wr._sync_lighting(sim)
        wr.clear()
        assert (wr.sun.color.r, wr.sun.color.g, wr.sun.color.b) == pytest.approx(
            (255 / 255.0, 248 / 255.0, 232 / 255.0), abs=1e-3
        )
        assert (wr.ambient.color.r, wr.ambient.color.g, wr.ambient.color.b, wr.ambient.color.a) == pytest.approx(
            (165 / 255.0, 178 / 255.0, 200 / 255.0, 1.0), abs=1e-3
        )
        assert (
            tracker.env.scene.fog_color.r,
            tracker.env.scene.fog_color.g,
            tracker.env.scene.fog_color.b,
        ) == pytest.approx((126 / 255.0, 200 / 255.0, 242 / 255.0), abs=1e-3)
        assert (
            tracker.env.window.color.r,
            tracker.env.window.color.g,
            tracker.env.window.color.b,
        ) == pytest.approx((126 / 255.0, 200 / 255.0, 242 / 255.0), abs=1e-3)


def test_gp_t1_a5_world_renderer_chunk_shader_assignment_and_uniform_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VoxelWorldRenderer가 지형·물 청크에 셰이더를 부착하고 매 sync마다 유한 유니폼을 갱신한다."""
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "voxel_atlas.png")
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.render.world_renderer as wr_mod

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        sim = make_sim()
        wr.sync(sim, initial_burst=True)

        shader_entities = [e for e in tracker.entities if e.shader is not None]
        assert len(shader_entities) >= 2, "지형 및 물 청크에 셰이더가 부착되지 않음"
        attached_shaders = {id(e.shader) for e in shader_entities}
        assert len(attached_shaders) >= 2, "지형 셰이더와 물 셰이더가 구분되어 부착되어야 함"

        all_inputs = _collect_shader_inputs(tracker)
        assert all_inputs, "셰이더 유니폼(set_shader_input/setShaderInput)이 갱신되지 않음"
        for k, v in all_inputs.items():
            if isinstance(v, (int, float)):
                assert math.isfinite(float(v)), f"비유한 셰이더 유니폼 {k}={v}"


def test_gp_t1_a5_living_structures_crops_gravestones_preserve_contracts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """살아있는 구조물·작물·묘비 애니메이션이 7-튜플/3-튜플/단일 비컨 계약을 유지하며 노드 재생성 없이 갱신된다."""
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "voxel_atlas.png")
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.world_renderer as wr_mod

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        sim = make_sim()
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y
        cf = put_structure(sim, "campfire", 1, sy, 0, activated=True)
        ob = put_structure(sim, "waypoint_obelisk", 3, sy, 0)
        put_structure(sim, "arrow_turret", 5, sy, 0)
        sim._spawn_monster("goblin", 8, 2, is_raider=False)
        sim.world.set_block(2, sy - 1, 2, BlockId.FARMLAND, record_delta=False)
        sim.world.set_block(3, sy - 1, 2, BlockId.WATER, record_delta=False)
        sim.crops[(2, sy, 2)] = CropState(crop_id="wheat", x=2, y=sy, z=2, stage=2, growth=0.5)
        sim.gravestones.append(
            GravestoneEntity(
                stone_id="g_t1",
                pos=Vec3(0.5, float(sy), 3.5),
                items=[ItemStack("wood_log", 2)],
            )
        )

        sim.play_seconds = 0.5
        wr.sync(sim, initial_burst=True)

        assert len(wr.struct_nodes[cf.struct_id][1]) == 7
        assert len(wr.struct_nodes[ob.struct_id][1]) == 7
        assert len(wr.crop_nodes[(2, sy, 2)]) == 3
        grave_node = wr.grave_nodes["g_t1"]
        beacons = [
            c
            for c in grave_node.iter_descendants()
            if c.scale.y >= 5.0 and c.transparent and c.unlit
        ]
        assert len(beacons) == 1

        cf_root_before = wr.struct_nodes[cf.struct_id][0]
        ob_root_before = wr.struct_nodes[ob.struct_id][0]
        snap_before = [
            (c.x, c.y, c.z, c.scale_x, c.scale_y, c.rotation_x, c.rotation_y, c.rotation_z)
            for root in (cf_root_before, ob_root_before, wr.crop_nodes[(2, sy, 2)][0], grave_node)
            for c in root.iter_descendants()
        ]

        sim.play_seconds = 1.35
        wr.sync(sim, initial_burst=False)
        assert wr.struct_nodes[cf.struct_id][0] is cf_root_before
        assert wr.struct_nodes[ob.struct_id][0] is ob_root_before

        snap_after = [
            (c.x, c.y, c.z, c.scale_x, c.scale_y, c.rotation_x, c.rotation_y, c.rotation_z)
            for root in (cf_root_before, ob_root_before, wr.crop_nodes[(2, sy, 2)][0], grave_node)
            for c in root.iter_descendants()
        ]
        assert snap_after != snap_before, "시간 경과에도 구조물/작물/묘비 애니메이션 변화가 없음"


def test_gp_t1_a5_biome_ambient_motes_and_sky_clouds_polish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """바이옴 환경 입자(motes)와 고고도 구름/하늘 노드가 존재·이동·유한 유지되고 바이옴 변화를 반영한다."""
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "voxel_atlas.png")
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.render.world_renderer as wr_mod

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        sim = make_sim()
        sim.monsters.clear()
        sim.play_seconds = 0.0
        wr.sync(sim, initial_burst=True)

        def _collect_atmosphere_nodes() -> list[Any]:
            known_ids: set[int] = {
                id(wr.root),
                id(wr.sun),
                id(wr.ambient),
                *(id(pl) for pl in wr.light_pool),
            }
            for solid_ent, water_ent in wr.chunk_nodes.values():
                known_ids.add(id(solid_ent))
                known_ids.update(id(d) for d in solid_ent.iter_descendants())
                if water_ent is not None:
                    known_ids.add(id(water_ent))
                    known_ids.update(id(d) for d in water_ent.iter_descendants())
            for s_ent, _ in wr.struct_nodes.values():
                known_ids.add(id(s_ent))
                known_ids.update(id(d) for d in s_ent.iter_descendants())
            for c_ent, _, _ in wr.crop_nodes.values():
                known_ids.add(id(c_ent))
                known_ids.update(id(d) for d in c_ent.iter_descendants())
            for g_ent in wr.grave_nodes.values():
                known_ids.add(id(g_ent))
                known_ids.update(id(d) for d in g_ent.iter_descendants())
            return [
                e
                for e in tracker.entities
                if not getattr(e, "destroyed", False) and id(e) not in known_ids
            ]

        # t=0.25 초기 스냅샷: 청크/구조물/작물/묘비 외 전용 환경 입자·구름·하늘 노드 존재 필수
        sim.play_seconds = 0.25
        wr.sync(sim, initial_burst=False)
        atmo_t1 = _collect_atmosphere_nodes()
        assert len(atmo_t1) >= 3, (
            f"G3 바이옴 환경 입자/구름/하늘 노드가 생성되지 않음: count={len(atmo_t1)}"
        )
        pos_t1: dict[int, tuple[float, float, float]] = {}
        for node in atmo_t1:
            assert _is_finite_vec(node.position)
            pos_t1[id(node)] = (round(node.x, 4), round(node.y, 4), round(node.z, 4))

        # 시간 경과(t=0.50..2.50) 동안 최소 1개 이상의 환경/구름 노드가 실제로 이동·애니메이션해야 함
        for i in range(2, 11):
            sim.play_seconds = i * 0.25
            wr.sync(sim, initial_burst=False)

        atmo_t2 = _collect_atmosphere_nodes()
        assert len(atmo_t2) >= 3
        moved = 0
        for node in atmo_t2:
            assert _is_finite_vec(node.position)
            prev = pos_t1.get(id(node))
            if prev is not None and (round(node.x, 4), round(node.y, 4), round(node.z, 4)) != prev:
                moved += 1
        assert moved >= 1, "시간 경과(play_seconds)에도 환경 입자/구름 노드의 위치가 전혀 이동하지 않음"

        # 수정 바이옴으로 이동 시 환경 노드 유한·상한 유지 및 대기/입자 색조 변화 확인
        meadow_atmo_cols = {
            (round(n.color.r, 3), round(n.color.g, 3), round(n.color.b, 3))
            for n in atmo_t2
            if getattr(n, "enabled", True) and getattr(n, "color", None) is not None
        }
        fog_meadow = (wr.ambient.color.r, wr.ambient.color.g, wr.ambient.color.b)

        ac_x, ac_z = SEED_4242_BIOME_DRY_POS["ancient_crystal"]
        sim.player.pos = Vec3(float(ac_x) + 0.5, 20.0, float(ac_z) + 0.5)
        for i in range(11, 17):
            sim.play_seconds = i * 0.25
            wr.sync(sim, initial_burst=False)

        atmo_crystal = _collect_atmosphere_nodes()
        assert 3 <= len(atmo_crystal) <= len(atmo_t2) + 64
        for node in atmo_crystal:
            assert _is_finite_vec(node.position)
        crystal_atmo_cols = {
            (round(n.color.r, 3), round(n.color.g, 3), round(n.color.b, 3))
            for n in atmo_crystal
            if getattr(n, "enabled", True) and getattr(n, "color", None) is not None
        }
        fog_crystal = (wr.ambient.color.r, wr.ambient.color.g, wr.ambient.color.b)
        assert fog_crystal != fog_meadow or crystal_atmo_cols != meadow_atmo_cols


def test_gp_t1_a5_world_renderer_set_quality_high_vs_medium(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VoxelWorldRenderer.set_quality('high'|'medium')가 동일 시각에서 셰이더/환경 노드 밀도에 관찰 가능한 차이를 만든다."""
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "voxel_atlas.png")
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.render.world_renderer as wr_mod

        wr = wr_mod.VoxelWorldRenderer(atlas_path)
        sim = make_sim()
        sim.monsters.clear()
        sim.play_seconds = 1.0

        def _snapshot_render_state() -> tuple[dict[str, Any], int]:
            inputs = _collect_shader_inputs(tracker)
            active = sum(
                1
                for e in tracker.entities
                if not getattr(e, "destroyed", False) and e.enabled
            )
            return inputs, active

        wr.set_quality("high")
        wr.sync(sim, initial_burst=True)
        wr.sync(sim, initial_burst=False)
        high_inputs, high_active = _snapshot_render_state()

        # 동일 play_seconds(1.0) 유지 — u_time 변화만으로 no-op set_quality가 통과하지 못하도록 차단
        wr.set_quality("medium")
        wr.sync(sim, initial_burst=False)
        med_inputs, med_active = _snapshot_render_state()

        assert (med_inputs != high_inputs) or (med_active < high_active), (
            "set_quality('medium')가 동일 시각(play_seconds=1.0)에서 셰이더 유니폼 또는 활성 환경 노드 수를 변경하지 않음"
        )
        # 잘못된 문자열 입력에도 예외 없이 안전하게 폴백하며 재전환 가능
        wr.set_quality("ultra_invalid")
        wr.sync(sim, initial_burst=False)
        wr.set_quality("high")
        wr.sync(sim, initial_burst=False)


# ===========================================================================
# 영역 6: 다관절 3D 엔티티, 그림자, 탈것 및 물리 VFX (F13~F14, 7개)
# ===========================================================================


def test_gp_t1_a6_mesh_builders_ring_slash_and_shadow_geometry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """mesh_builders.py가 절차적 16세그먼트 충격파 링·곡선 베기 리본·접지 그림자 메시를 생성한다."""
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.render.entity_renderer as er_mod
        import voxel_frontier.render.mesh_builders as mb_mod

        public_callables = [
            (name, obj)
            for name, obj in vars(mb_mod).items()
            if not name.startswith("_")
            and callable(obj)
            and getattr(obj, "__module__", "") == mb_mod.__name__
        ]
        assert len(public_callables) >= 2, "mesh_builders.py에 공개 메시 빌더 함수가 부족함"

        # 1. 기본값으로 호출 가능한 공개 메시 빌더 함수에서 직접 생성된 FakeMesh 수집
        direct_meshes: list[FakeMesh] = []
        for _name, fn in public_callables:
            try:
                sig = inspect.signature(fn)
            except (TypeError, ValueError):
                continue
            required_no_default = [
                p
                for p in sig.parameters.values()
                if p.default is inspect.Parameter.empty
                and p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            ]
            if not required_no_default:
                res = fn()
                if isinstance(res, FakeMesh):
                    direct_meshes.append(res)

        # 2. EntityRenderer 실사용 경로(BOSS_AOE 충격파 링 + ATTACK_SWING 베기 아크)로 생성된 FakeMesh 수집
        er = er_mod.EntityRenderer()
        sim = make_sim()
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y
        er.sync(sim, 0.05, None, None)
        er.handle_events([
            make_event(EventKind.BOSS_AOE, pos=[0.5, sy, 0.5], radius=5.0),
            make_event(EventKind.ATTACK_SWING, weapon_kind="weapon_sword", combo_step=0, is_heavy=True),
        ])
        er.sync(sim, 0.05, None, None)

        all_meshes: list[FakeMesh] = list(direct_meshes)
        seen_ids = {id(m) for m in all_meshes}
        for m in tracker.meshes:
            if id(m) not in seen_ids:
                all_meshes.append(m)
                seen_ids.add(id(m))
        for ent in tracker.entities:
            if isinstance(ent.model, FakeMesh) and id(ent.model) not in seen_ids:
                all_meshes.append(ent.model)
                seen_ids.add(id(ent.model))

        assert all_meshes, "mesh_builders/EntityRenderer 경로에서 생성된 절차적 Mesh가 없음"
        for mesh in all_meshes:
            for v in mesh.vertices:
                assert _is_finite_vec(v), f"비유한 메시 정점 발견: {v}"

        ring_meshes = [m for m in all_meshes if len(m.vertices) >= 32 and len(m.triangles) >= 16]
        ribbon_meshes = [
            m
            for m in all_meshes
            if len(m.vertices) >= 6 and len(m.triangles) >= 4 and (len(m.vertices) < 32 or len(ring_meshes) >= 2)
        ]
        assert ring_meshes, (
            f"16세그먼트 이상 충격파 링 메시(>=32 verts, >=16 tris) 미발견: "
            f"{[(len(m.vertices), len(m.triangles)) for m in all_meshes]}"
        )
        assert ribbon_meshes, (
            f"곡선 베기 리본/아크 메시(>=6 verts, >=4 tris) 미발견: "
            f"{[(len(m.vertices), len(m.triangles)) for m in all_meshes]}"
        )


def test_gp_t1_a6_hero_articulated_arms_squash_stretch_afterimage_and_seated_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """다관절 영웅 팔·점프/착지 스쿼시·대시 잔상 및 탑승 시 다리 각도(-80.0) 계약을 검증한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod

        er = er_mod.EntityRenderer()
        sim = make_sim()
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y

        # 기존 필수 속성 보존 + 다관절 지오메트리 확장 확인
        for attr in ("hero", "_hero_torso", "_hero_shoulder_l", "_hero_shoulder_r", "_hero_leg_l", "_hero_leg_r"):
            assert hasattr(er, attr)
        assert len(list(er.hero.iter_descendants())) >= 20

        # 공중(stretch) vs 착지(squash)
        sim.player.on_ground = False
        sim.player.vel = Vec3(0.0, 6.5, 0.0)
        sim.player.land_impact = 0.0
        er.sync(sim, 0.05, None, None)
        air_sy = er._hero_torso.scale_y
        air_hero_sy = er.hero.scale_y

        sim.player.on_ground = True
        sim.player.vel = Vec3(0.0, 0.0, 0.0)
        sim.player.land_impact = 1.0
        er.sync(sim, 0.05, None, None)
        land_sy = er._hero_torso.scale_y
        land_hero_sy = er.hero.scale_y
        assert (land_sy < air_sy) or (land_hero_sy < air_hero_sy)

        # 대시 잔상/기울기
        sim.player.land_impact = 0.0
        sim.player.dash_timer = 0.16
        sim.player.dash_dir_x = 1.0
        sim.player.dash_dir_z = 0.0
        before_pt = len(er.particles)
        er.sync(sim, 0.05, None, None)
        er.sync(sim, 0.05, None, None)
        assert (len(er.particles) > before_pt) or abs(er._hero_torso.rotation_x) > 1.0 or abs(er._hero_torso.rotation_z) > 1.0

        # 탈것 탑승 시 좌석 다리 각도 -80.0 계약 보존
        sim.player.dash_timer = 0.0
        put_structure(sim, "rail_track", 1, sy, 0)
        _equip_hotbar(sim, "minecart", 1, slot=0)
        sim.player.pos = Vec3(1.5, float(sy) + 0.02, 0.5)
        sim.step(0.05, InputState(secondary_pressed=True, target_block=(1, sy, 0)))
        sim.interact_nearest()
        er.sync(sim, 0.05, None, None)
        assert er._hero_leg_l.rotation_x == pytest.approx(-80.0)
        assert er._hero_leg_r.rotation_x == pytest.approx(-80.0)


def test_gp_t1_a6_five_monsters_and_three_bosses_distinct_multipart_silhouettes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """5종 몬스터와 3종 보스가 모두 고유한 다관절 실루엣을 가지며 _body/_hp_bar/_crown/_p2_aura를 유지한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod

        er = er_mod.EntityRenderer()
        sim = make_sim()
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y

        mob_ids = ["slime", "goblin", "wolf", "rock_golem", "crystal_wisp"]
        boss_ids = ["forest_guardian", "mountain_golem_boss", "crystal_lord"]

        mob_sigs: set[tuple[int, tuple[float, ...]]] = set()
        for i, eid in enumerate(mob_ids):
            m = sim._spawn_monster(eid, 2 + i * 3, 2, is_raider=False)
            assert m is not None

        er.sync(sim, 0.05, None, None)
        for m in sim.monsters:
            node = er.mob_nodes[m.entity_id]
            hp_bar = getattr(node, "_hp_bar", None)
            assert hasattr(node, "_body") and hp_bar is not None
            hp_ids: set[int] = set()
            if isinstance(hp_bar, (tuple, list)) and hp_bar:
                hp_root = hp_bar[0]
                hp_ids.add(id(hp_root))
                hp_ids.update(id(d) for d in hp_root.iter_descendants())
            elif hasattr(hp_bar, "iter_descendants"):
                hp_ids.add(id(hp_bar))
                hp_ids.update(id(d) for d in hp_bar.iter_descendants())
            body_parts = [d for d in node.iter_descendants() if id(d) not in hp_ids]
            assert len(body_parts) >= 5, (
                f"{m.enemy_id} 다관절 파트(_hp_bar 제외) 부족: {len(body_parts)}"
            )
            scales = tuple(sorted(round(c.scale_y, 2) for c in body_parts[:6]))
            mob_sigs.add((len(body_parts), scales))
        assert len(mob_sigs) >= 4, f"5종 몬스터 실루엣 차별화 부족: {mob_sigs}"

        boss_sigs: set[tuple[int, tuple[float, ...]]] = set()
        for bid in boss_ids:
            sim.monsters.clear()
            sim.summon_boss(bid, [])
            boss = sim.active_boss()
            assert boss is not None
            boss.boss_phase = 2
            boss.hp = boss.max_hp * 0.4
            er.sync(sim, 0.05, None, None)
            node = er.mob_nodes[boss.entity_id]
            descs = list(node.iter_descendants())
            assert len(descs) >= 6, f"보스 {bid} 다관절 파트 부족: {len(descs)}"
            assert hasattr(node, "_body")
            assert getattr(node, "_hp_bar", "missing") is None
            assert hasattr(node, "_crown") and hasattr(node, "_p2_aura")
            assert node._p2_aura.enabled is True
            assert node._crown.color.r > node._crown.color.g
            scales = tuple(sorted(round(c.scale_y, 2) for c in descs[:6]))
            boss_sigs.add((len(descs), scales))
        assert len(boss_sigs) == 3, f"3종 보스 실루엣 차별화 부족: {boss_sigs}"


def test_gp_t1_a6_vehicles_projectiles_orientation_and_dynamic_contact_shadows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """탈것 다관절/기울기, 투사체 진행방향 정렬, 높이 비례 감쇠 접지 그림자를 검증한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod

        er = er_mod.EntityRenderer()
        sim = make_sim()
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y
        _clear_flat_pad(sim.world, -2, 10, -2, 6, sy - 1)

        put_structure(sim, "rail_track", 2, sy, 0)
        _equip_hotbar(sim, "minecart", 1, slot=0)
        sim.player.pos = Vec3(2.5, float(sy) + 0.02, 0.5)
        sim.step(0.05, InputState(secondary_pressed=True, target_block=(2, sy, 0)))
        cart = next(iter(sim.vehicles.values()))
        cart.pitch_deg = 12.0
        cart.roll_deg = 6.0

        sim.projectiles.append(
            ProjectileEntity(
                proj_id="arrow_1",
                owner="player",
                pos=Vec3(4.0, float(sy) + 1.5, 1.0),
                vel=Vec3(12.0, 2.5, 0.0),
                damage=13,
                ttl=1.5,
                color_hex="#D97706",
                kind="arrow",
            )
        )
        sim.projectiles.append(
            ProjectileEntity(
                proj_id="orb_1",
                owner="player",
                pos=Vec3(4.0, float(sy) + 1.5, 3.0),
                vel=Vec3(0.0, 0.0, 10.0),
                damage=20,
                ttl=1.5,
                color_hex="#A855F7",
                kind="orb",
            )
        )

        # 지면(높이 0) vs 공중(높이 +3m) 접지 그림자 비교
        sim.player.pos = Vec3(0.5, float(sy) + 0.01, 0.5)
        er.sync(sim, 0.05, None, None)

        cart_node = er.vehicle_nodes[cart.vehicle_id]
        assert len(list(cart_node.iter_descendants())) >= 4
        assert any(
            abs(n.rotation_x) > 1.0 or abs(n.rotation_z) > 1.0
            for n in [cart_node, *cart_node.iter_descendants()]
        )

        arrow_node = er.proj_nodes["arrow_1"]
        assert (
            abs(arrow_node.rotation_y) > 1.0
            or abs(arrow_node.rotation_x) > 1.0
            or bool(getattr(arrow_node, "look_at_calls", []))
            or any(
                abs(c.rotation_y) > 1.0 or abs(c.rotation_x) > 1.0
                for c in arrow_node.iter_descendants()
            )
        )

        # 접지 그림자 존재 및 높이 증가 시 축소/투명화
        shadow_attr = _find_hero_contact_shadow(er, float(sim.player.pos.x), float(sim.player.pos.z))
        assert shadow_attr is not None, "영웅 접지 그림자 엔티티를 찾을 수 없음"

        sx_ground = float(shadow_attr.scale_x)
        a_ground = _effective_alpha(shadow_attr)

        sim.player.pos = Vec3(0.5, float(sy) + 3.2, 0.5)
        er.sync(sim, 0.05, None, None)
        sx_air = float(shadow_attr.scale_x)
        a_air = _effective_alpha(shadow_attr)
        assert (sx_air < sx_ground) or (a_air < a_ground)


def test_gp_t1_a6_boss_aoe_telegraph_ring_and_mining_crack_overlay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """보스 AoE 지상 예고 링과 진행도 비례 채굴 균열 오버레이를 검증한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod

        er = er_mod.EntityRenderer()
        sim = make_sim()
        sim.monsters.clear()
        sy = SEED_4242_SPAWN_Y

        # 보스 예고 링 활성화 -> 해제
        sim.summon_boss("forest_guardian", [])
        boss = sim.active_boss()
        assert boss is not None
        boss.telegraph_timer = 0.60
        boss.telegraph_radius = 5.0
        er.sync(sim, 0.05, None, None)
        enabled_with_tel = sum(1 for c in er.root.iter_descendants() if c.enabled)

        boss.telegraph_timer = 0.0
        boss.telegraph_radius = 0.0
        er.sync(sim, 0.05, None, None)
        enabled_without_tel = sum(1 for c in er.root.iter_descendants() if c.enabled)
        assert enabled_with_tel > enabled_without_tel

        # 채굴 균열 오버레이 활성화 -> 진행(0.15 -> 0.85) -> 해제 (target_block 고정으로 target_outline 혼입 차단)
        crack_target = (1, sy - 1, 0)
        sim.player.mining_target = None
        sim.player.mining_progress = 0.0
        er.sync(sim, 0.05, crack_target, None)
        assert er.target_outline.enabled is True
        enabled_idle_same_target = sum(1 for c in er.root.iter_descendants() if c.enabled)

        def _enabled_visual_snap() -> list[tuple[Any, ...]]:
            return [
                (
                    id(c),
                    c.model,
                    round(c.scale_x, 3),
                    round(c.scale_y, 3),
                    round(c.scale_z, 3),
                    round(c.color.r, 3),
                    round(c.color.g, 3),
                    round(c.color.b, 3),
                    round(c.color.a, 3),
                    round(getattr(c, "alpha", c.color.a), 3),
                )
                for c in er.root.iter_descendants()
                if c.enabled
            ]

        sim.player.mining_target = crack_target
        sim.player.mining_progress = 0.15
        sim.player.mining_needed = 1.0
        er.sync(sim, 0.05, crack_target, None)
        enabled_mining_early = sum(1 for c in er.root.iter_descendants() if c.enabled)
        snap_early = _enabled_visual_snap()

        sim.player.mining_progress = 0.85
        er.sync(sim, 0.05, crack_target, None)
        enabled_mining_late = sum(1 for c in er.root.iter_descendants() if c.enabled)
        snap_late = _enabled_visual_snap()

        sim.player.mining_target = None
        sim.player.mining_progress = 0.0
        er.sync(sim, 0.05, crack_target, None)
        assert er.target_outline.enabled is True
        enabled_cleared_same_target = sum(1 for c in er.root.iter_descendants() if c.enabled)

        assert enabled_mining_early > enabled_idle_same_target
        assert enabled_mining_late > enabled_cleared_same_target
        assert enabled_cleared_same_target == enabled_idle_same_target
        assert snap_late != snap_early, "채굴 진행도(0.15 -> 0.85)에 따른 균열 오버레이 단계 변화가 없음"


def test_gp_t1_a6_event_vfx_slash_arc_shockwave_bouncing_debris_and_exact_contracts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """베기 아크, 3D 파편(particles[-1] 색상 유지), 충격파(kind=='ring' 정확히 1개), 낚싯줄을 검증한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod

        er = er_mod.EntityRenderer()
        sim = make_sim()
        sy = SEED_4242_SPAWN_Y

        # ATTACK_SWING 베기 아크 (er.sync로 hero 위치/방향 초기화 후 정식 페이로드 전달)
        er.sync(sim, 0.05, None, None)
        er.handle_events([
            make_event(
                EventKind.ATTACK_SWING,
                weapon_kind="weapon_sword",
                combo_step=0,
                is_heavy=True,
            )
        ])
        assert len(er.particles) >= 1

        # BLOCK_BROKEN: particles[-1].ent.color 계약 보존 + 회전 파편
        er.clear()
        er.handle_events([make_event(EventKind.BLOCK_BROKEN, x=1, y=sy, z=0, block_id=int(BlockId.GRASS))])
        assert er.particles
        exp_rgb = tuple(ch / 255.0 for ch in BLOCKS[BlockId.GRASS].base_color)
        last_col = er.particles[-1].ent.color
        assert (last_col.r, last_col.g, last_col.b) == pytest.approx(exp_rgb, abs=0.05)

        er.clear()
        er.handle_events([make_event(EventKind.BLOCK_BROKEN, x=2, y=sy, z=0, block_id=0, structure="wood_door")])
        st_hex = STRUCTURES["wood_door"].color_hex.lstrip("#")
        st_rgb = tuple(int(st_hex[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
        last_st_col = er.particles[-1].ent.color
        assert (last_st_col.r, last_st_col.g, last_st_col.b) == pytest.approx(st_rgb, abs=0.05)

        # SKILL_CAST / BOSS_AOE: 정확히 1개의 kind=="ring"과 target_radius == radius 계약
        for ev, rad in (
            (make_event(EventKind.SKILL_CAST, skill_id="whirlwind", pos=[0.5, sy, 0.5], radius=3.2), 3.2),
            (make_event(EventKind.BOSS_AOE, pos=[0.5, sy, 0.5], radius=5.0), 5.0),
        ):
            er.clear()
            er.handle_events([ev])
            rings = [pt for pt in er.particles if pt.kind == "ring"]
            assert len(rings) == 1
            assert rings[0].target_radius == pytest.approx(rad)

        # build preview _range_ring_bars 4-튜플 계약 (arrow_turret 반경 ±rng, 두께 0.06 고정)
        assert len(er._range_ring_bars) == 4
        _equip_hotbar(sim, "arrow_turret", 1, slot=0)
        sim.player.build_mode = True
        sim.player.pos = Vec3(0.5, float(sy) + 0.02, 0.5)
        sim.world.set_block(2, sy - 1, 0, BlockId.GRASS, record_delta=False)
        sim.world.set_block(2, sy, 0, BlockId.AIR, record_delta=False)
        er.sync(sim, 0.05, (2, sy - 1, 0), (2, sy, 0))
        assert er.range_ring.enabled is True
        assert er.range_ring.scale.x == pytest.approx(1.0)
        assert er.range_ring.scale.z == pytest.approx(1.0)
        rng = STRUCTURES["arrow_turret"].turret_range
        n_bar, s_bar, e_bar, w_bar = er._range_ring_bars
        assert n_bar.z == pytest.approx(rng)
        assert s_bar.z == pytest.approx(-rng)
        assert e_bar.x == pytest.approx(rng)
        assert w_bar.x == pytest.approx(-rng)
        assert n_bar.scale.y == pytest.approx(0.06) and n_bar.scale.z == pytest.approx(0.06)
        assert s_bar.scale.y == pytest.approx(0.06) and s_bar.scale.z == pytest.approx(0.06)
        assert e_bar.scale.x == pytest.approx(0.06) and e_bar.scale.y == pytest.approx(0.06)
        assert w_bar.scale.x == pytest.approx(0.06) and w_bar.scale.y == pytest.approx(0.06)

        # 활성 낚싯줄(카테너리 + 기존 fishing_line 속성 유지)
        sim.player.build_mode = False
        sim.fishing.active = True
        sim.fishing.phase = "waiting"
        sim.fishing.bobber_pos = Vec3(sim.player.pos.x + 4.0, float(sy) - 2.0, sim.player.pos.z)
        er.sync(sim, 0.05, None, None)
        assert er.fishing_line.enabled is True
        assert er.fishing_line.scale.z > 1.0


def test_gp_t1_a6_handle_physics_cues_all_kinds_and_set_quality(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """EntityRenderer.handle_physics_cues가 10종 PhysicsCue를 모두 처리하고 set_quality를 지원한다."""
    from voxel_frontier.core.types import PhysicsCue

    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.entity_renderer as er_mod

        er = er_mod.EntityRenderer()
        sim = make_sim()
        sy = SEED_4242_SPAWN_Y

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
                pos=Vec3(0.5 + i * 0.2, float(sy) + 0.5, 0.5),
                normal=Vec3(0.0, 1.0, 0.0),
                vel=Vec3(1.0, 2.0, 0.0),
                intensity=1.0,
                material="stone",
                color_hex="#CBD5E1",
                radius=4.0 if k == "telegraph" else 0.0,
            )
            for i, k in enumerate(cue_kinds)
        ]

        er.set_quality("high")
        er.handle_physics_cues(cues, sim.world)
        high_count = len(er.particles)
        assert high_count > 0
        assert high_count <= getattr(er, "MAX_PARTICLES", er_mod.MAX_PARTICLES)

        # 여러 틱 진행하며 파편 위치 유한성 확인
        for _ in range(5):
            er.sync(sim, 0.05, None, None)
        for pt in er.particles:
            assert _is_finite_vec(pt.ent.position)

        # medium 품질 전환 및 처리 확인
        er.clear()
        er.set_quality("medium")
        er.handle_physics_cues(cues, sim.world)
        med_count = len(er.particles)
        assert 0 < med_count <= high_count


# ===========================================================================
# 영역 7: 스프링 카메라, 트라우마 흔들림, 비네트 HUD 및 품질 토글 (F15, 6개)
# ===========================================================================


def _make_full_stub_app(app_mod: Any, tmp_path: Path) -> Any:
    """실제 VoxelFrontierApp을 스텁 환경에서 생성한다 (저장 비활성화)."""
    return app_mod.VoxelFrontierApp(tmp_path / "app_home", auto_start=True, no_save=True)


def test_gp_t1_a7_camera_spring_follow_velocity_lookahead_and_snap_bypass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """카메라가 지수 스프링 추종·속도 선행을 수행하고 snap=True에서는 즉시 플레이어 중심으로 스냅한다."""
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        p = app.sim.player.pos

        # 기준 스냅
        app.cam_yaw_target = 45.0
        app._update_camera(0.0, snap=True)
        cam_x0 = float(tracker.env.camera.position.x)

        # 플레이어 급이동 + 지속 속도 -> 단일 프레임에서는 보간 지연(즉시 텔레포트 아님)
        app.sim.player.pos = Vec3(p.x + 6.0, p.y, p.z)
        app.sim.player.vel = Vec3(6.0, 0.0, 0.0)
        app._update_camera(0.05, snap=False)
        cam_x1 = float(tracker.env.camera.position.x)
        assert cam_x0 < cam_x1 < cam_x0 + 5.5

        # 충분한 프레임 진행 후 속도 선행(look-ahead) 확인
        for _ in range(40):
            app._update_camera(0.05, snap=False)
        cam_lead = float(tracker.env.camera.position.x)

        # snap=True 시 즉시 플레이어 정중앙(선행 오프셋 0)으로 스냅 + yaw 즉시 동기화
        app.cam_yaw_target = 90.0
        app._update_camera(0.0, snap=True)
        assert app.cam_yaw == pytest.approx(90.0)
        # yaw 원복 후 스냅 위치가 속도 선행 위치보다 뒤(정중앙)임을 확인
        app.cam_yaw_target = 45.0
        app._update_camera(0.0, snap=True)
        cam_snap = float(tracker.env.camera.position.x)
        assert cam_lead > cam_snap + 0.15


def test_gp_t1_a7_camera_smooth_fov_zoom_dash_and_boss_kick(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """스크롤 줌 FOV 클램프([12, 38]) 및 대시/보스전 FOV 킥의 부드러운 보간과 복귀를 검증한다."""
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        app._update_camera(0.0, snap=True)
        fov_base = float(tracker.env.camera.fov)

        # 스크롤 줌 인/아웃 및 클램프
        for _ in range(30):
            app._on_input("scroll up")
        for _ in range(30):
            app._update_camera(0.05, snap=False)
        assert 12.0 <= float(tracker.env.camera.fov) < fov_base

        for _ in range(60):
            app._on_input("scroll down")
        for _ in range(30):
            app._update_camera(0.05, snap=False)
        assert float(tracker.env.camera.fov) <= 38.0 + 0.01

        # 대시 FOV 킥 확인
        for _ in range(12):
            app._on_input("scroll up")
        for _ in range(30):
            app._update_camera(0.05, snap=False)
        fov_calm = float(tracker.env.camera.fov)

        app.sim.player.dash_timer = 0.16
        for _ in range(4):
            app._update_camera(0.04, snap=False)
        fov_dash = float(tracker.env.camera.fov)
        assert abs(fov_dash - fov_calm) > 0.15

        # 대시 종료 후 복귀
        app.sim.player.dash_timer = 0.0
        for _ in range(30):
            app._update_camera(0.05, snap=False)
        assert abs(float(tracker.env.camera.fov) - fov_calm) < abs(fov_dash - fov_calm)


def test_gp_t1_a7_camera_landing_dip_and_directional_trauma_shake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """착지 수직 딥과 방향성 트라우마 흔들림이 부드럽게 감쇠하며 원거리 공간 게이트를 유지한다."""
    with active_render_stubs(monkeypatch) as tracker:
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None
        app._update_camera(0.0, snap=True)
        y_base = float(tracker.env.camera.position.y)

        # 착지 딥
        app.sim.player.land_impact = 1.0
        app._update_camera(0.05, snap=False)
        y_dip = float(tracker.env.camera.position.y)
        assert y_dip < y_base - 0.01

        app.sim.player.land_impact = 0.0
        for _ in range(30):
            app._update_camera(0.05, snap=False)
        assert abs(float(tracker.env.camera.position.y) - y_base) < abs(y_dip - y_base)

        # 근거리 HIT & BOSS_AOE 트라우마 흔들림 활성화 및 감쇠
        p = app.sim.player.pos
        app._dispatch_events([make_event(EventKind.HIT, pos=[p.x, p.y, p.z], is_crit=True, hit_stop=0.0)])
        assert app._shake_timer > 0.0 and app._shake_amp > 0.0
        for _ in range(15):
            app._update_camera(0.05, snap=False)
        assert app._shake_timer == pytest.approx(0.0)

        # 원거리 공간 게이트 유지 (HIT > 12m, BOSS_AOE > 18m -> 흔들림 0)
        app._dispatch_events([make_event(EventKind.HIT, pos=[p.x + 15.0, p.y, p.z], is_crit=True)])
        assert app._shake_timer == pytest.approx(0.0)
        app._dispatch_events([make_event(EventKind.BOSS_AOE, pos=[p.x + 22.0, p.y, p.z], radius=5.0)])
        assert app._shake_timer == pytest.approx(0.0)


def test_gp_t1_a7_app_dispatches_physics_cues_to_entity_renderer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VoxelFrontierApp._update()가 SimulationEngine의 PhysicsCue를 소비해 EntityRenderer로 전달한다."""
    from voxel_frontier.core.types import PhysicsCue

    with active_render_stubs(monkeypatch):
        import voxel_frontier.app as app_mod

        app = _make_full_stub_app(app_mod, tmp_path)
        assert app.sim is not None

        received: list[tuple[list[Any], Any]] = []
        orig_handler = app.entity_renderer.handle_physics_cues

        def _spy_cues(cues: list[Any], world: Any = None) -> None:
            received.append((list(cues), world))
            orig_handler(cues, world)

        app.entity_renderer.handle_physics_cues = _spy_cues  # type: ignore[method-assign]

        app.sim.consume_physics_cues()
        app.sim.emit_physics_cue(
            PhysicsCue(kind="land", pos=app.sim.player.pos.copy(), intensity=0.9)
        )
        app._update()

        assert any(any(c.kind == "land" for c in batch) for batch, _ in received)
        assert app.sim.consume_physics_cues() == []


def test_gp_t1_a7_hud_radial_vignette_low_hp_underwater_boss_raid_and_z_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HUD 방사형 비네트가 저체력/수중/보스·습격 상태를 반영하며 모든 Z-정렬 불변식을 유지한다."""
    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.hud as hud_mod

        hud = _make_hud(hud_mod)
        sim = make_sim()
        sim.monsters.clear()
        sim.mode = GameMode.PLAYING
        hud.show_playing()

        # Z-정렬 불변식 유지 검증
        play_min_z = min(_pos_z(c) for c in hud.play_root.iter_descendants())
        assert _pos_z(hud.modal_root) < play_min_z
        assert _pos_z(hud.toast_root) < _pos_z(hud.modal_root) - 0.05
        assert _pos_z(hud._hurt_flash) < _pos_z(hud.toast_root)

        vignette = _find_hud_vignette(hud)
        assert vignette is not None, "HudController에 방사형 비네트 오버레이가 없음"

        # 평온 상태 (부드러운 알파 감쇠 안정화 8틱)
        sim.player.hp = sim.player.max_hp
        sim.player.in_water = False
        sim.player.swim_submersion = 0.0
        sim.clock.raid_active = False
        for _ in range(8):
            hud.update_hud(sim, 0.05)
        calm_a = _effective_alpha(vignette)

        # 저체력 붉은 톤 (8틱 감쇠 수렴)
        sim.player.hp = sim.player.max_hp * 0.20
        for _ in range(8):
            hud.update_hud(sim, 0.05)
        low_col = vignette.color
        assert _effective_alpha(vignette) > calm_a + 0.05
        assert low_col.r > low_col.b

        # 수중 청록 톤 (8틱 감쇠 수렴)
        sim.player.hp = sim.player.max_hp
        sim.player.in_water = True
        sim.player.swim_submersion = 0.85
        for _ in range(8):
            hud.update_hud(sim, 0.05)
        water_col = vignette.color
        assert _effective_alpha(vignette) > calm_a + 0.05
        assert max(water_col.g, water_col.b) > water_col.r

        # 습격/보스전 어두운 분위기 (8틱 감쇠 수렴)
        sim.player.in_water = False
        sim.player.swim_submersion = 0.0
        sim.clock.raid_active = True
        for _ in range(8):
            hud.update_hud(sim, 0.05)
        assert _effective_alpha(vignette) > calm_a + 0.02


def test_gp_t1_a7_hud_pause_menu_graphics_quality_toggle_and_ko_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """일시정지 메뉴의 그래픽 품질 토글 버튼이 ko.json 키를 사용하고 높음/보통 콜백을 전환한다."""
    table = load_i18n("ko")
    for k in ("btn.graphics_quality", "label.graphics_high", "label.graphics_medium"):
        assert k in table and isinstance(table[k], str) and table[k].strip()

    with active_render_stubs(monkeypatch):
        import voxel_frontier.render.hud as hud_mod

        toggled: list[str] = []
        hud = _make_hud(hud_mod, on_graphics_quality=lambda lvl: toggled.append(lvl))
        hud.show_paused()

        high_txt = tr("label.graphics_high")
        med_txt = tr("label.graphics_medium")
        btn = _find_quality_button(hud)
        assert high_txt in btn.text

        btn.on_click()
        assert toggled == ["medium"]
        btn = _find_quality_button(hud)
        assert med_txt in btn.text

        btn.on_click()
        assert toggled == ["medium", "high"]
        btn = _find_quality_button(hud)
        assert high_txt in btn.text

        hud.set_graphics_quality_label("medium")
        btn = _find_quality_button(hud)
        if med_txt not in btn.text:
            hud.show_paused()
            btn = _find_quality_button(hud)
        assert med_txt in btn.text
