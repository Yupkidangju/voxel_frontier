"""전역 `sys.modules` 오염 없는 `ursina` / `panda3d` 타입 스텁 및 컨텍스트 매니저.

모듈 import 시점에 어떠한 엔진 패키지도 로드하지 않으며,
`load_with_render_stubs()` 종료 시 스냅샷된 `sys.modules`를 100% 원복한다.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import sys
import types
from typing import Any


@dataclass
class FakeColor:
    """`ursina.color` 반환 색상 값 타입."""

    r: float
    g: float
    b: float
    a: float = 1.0

    @classmethod
    def hex(cls, value: str) -> FakeColor:
        clean = value.strip().lstrip("#")
        if len(clean) == 6:
            r = int(clean[0:2], 16) / 255.0
            g = int(clean[2:4], 16) / 255.0
            b = int(clean[4:6], 16) / 255.0
            return cls(r, g, b, 1.0)
        if len(clean) == 8:
            r = int(clean[0:2], 16) / 255.0
            g = int(clean[2:4], 16) / 255.0
            b = int(clean[4:6], 16) / 255.0
            a = int(clean[6:8], 16) / 255.0
            return cls(r, g, b, a)
        return cls(1.0, 1.0, 1.0, 1.0)

    @classmethod
    def rgba(cls, r: float, g: float, b: float, a: float = 1.0) -> FakeColor:
        return cls(float(r), float(g), float(b), float(a))

    @classmethod
    def rgb32(cls, r: int, g: int, b: int) -> FakeColor:
        return cls(r / 255.0, g / 255.0, b / 255.0, 1.0)

    @classmethod
    def rgba32(cls, r: int, g: int, b: int, a: int = 255) -> FakeColor:
        return cls(r / 255.0, g / 255.0, b / 255.0, a / 255.0)

    def __iter__(self) -> Iterator[float]:
        yield self.r
        yield self.g
        yield self.b
        yield self.a


class _FakeColorNamespace:
    white = FakeColor(1.0, 1.0, 1.0, 1.0)
    black = FakeColor(0.0, 0.0, 0.0, 1.0)
    clear = FakeColor(0.0, 0.0, 0.0, 0.0)
    red = FakeColor(1.0, 0.0, 0.0, 1.0)
    green = FakeColor(0.0, 1.0, 0.0, 1.0)
    blue = FakeColor(0.0, 0.0, 1.0, 1.0)
    yellow = FakeColor(1.0, 1.0, 0.0, 1.0)
    cyan = FakeColor(0.0, 1.0, 1.0, 1.0)
    gray = FakeColor(0.5, 0.5, 0.5, 1.0)
    orange = FakeColor(1.0, 0.5, 0.0, 1.0)

    @staticmethod
    def hex(value: str) -> FakeColor:
        return FakeColor.hex(value)

    @staticmethod
    def rgba(r: float, g: float, b: float, a: float = 1.0) -> FakeColor:
        return FakeColor.rgba(r, g, b, a)

    @staticmethod
    def rgb32(r: int, g: int, b: int) -> FakeColor:
        return FakeColor.rgb32(r, g, b)

    @staticmethod
    def rgba32(r: int, g: int, b: int, a: int = 255) -> FakeColor:
        return FakeColor.rgba32(r, g, b, a)


class FakeVec3:
    """가변 3차원 벡터 스텁."""

    def __init__(self, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> None:
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)

    def _unpack(self, other: Any) -> tuple[float, float, float]:
        if isinstance(other, FakeVec3):
            return other.x, other.y, other.z
        if isinstance(other, (tuple, list)) and len(other) >= 3:
            return float(other[0]), float(other[1]), float(other[2])
        raise TypeError(f"FakeVec3 연산 미지원 타입: {type(other)!r}")

    def __add__(self, other: Any) -> FakeVec3:
        ox, oy, oz = self._unpack(other)
        return FakeVec3(self.x + ox, self.y + oy, self.z + oz)

    def __sub__(self, other: Any) -> FakeVec3:
        ox, oy, oz = self._unpack(other)
        return FakeVec3(self.x - ox, self.y - oy, self.z - oz)

    def __iadd__(self, other: Any) -> FakeVec3:
        ox, oy, oz = self._unpack(other)
        self.x += ox
        self.y += oy
        self.z += oz
        return self

    def __mul__(self, scalar: float) -> FakeVec3:
        return FakeVec3(self.x * scalar, self.y * scalar, self.z * scalar)

    def __iter__(self) -> Iterator[float]:
        yield self.x
        yield self.y
        yield self.z

    def __getitem__(self, idx: int) -> float:
        return (self.x, self.y, self.z)[idx]

    def __repr__(self) -> str:
        return f"FakeVec3({self.x:.3f}, {self.y:.3f}, {self.z:.3f})"


def _to_vec3(val: Any, default: tuple[float, float, float]) -> FakeVec3:
    if isinstance(val, FakeVec3):
        return FakeVec3(val.x, val.y, val.z)
    if isinstance(val, (int, float)):
        f = float(val)
        return FakeVec3(f, f, f)
    if isinstance(val, (tuple, list)):
        xs = [float(v) for v in val]
        if len(xs) == 2:
            return FakeVec3(xs[0], xs[1], default[2])
        if len(xs) >= 3:
            return FakeVec3(xs[0], xs[1], xs[2])
    return FakeVec3(*default)


class FakeEntity:
    """`position`/`x,y,z` 및 `scale`/`scale_x,y,z`를 동기화하는 Entity 스텁."""

    def __init__(self, **kwargs: Any) -> None:
        self.parent: FakeEntity | None = kwargs.get("parent")
        self.children: list[FakeEntity] = []
        self.model: Any = kwargs.get("model")
        self.texture: Any = kwargs.get("texture")
        self.name: str = str(kwargs.get("name", ""))
        self.origin: Any = kwargs.get("origin", (0, 0, 0))
        self.color: FakeColor = kwargs.get("color", FakeColor(1.0, 1.0, 1.0, 1.0))
        self.enabled: bool = bool(kwargs.get("enabled", True))
        self.visible: bool = bool(kwargs.get("visible", True))
        self.billboard: bool = bool(kwargs.get("billboard", False))
        self.unlit: bool = bool(kwargs.get("unlit", False))
        self.double_sided: bool = bool(kwargs.get("double_sided", False))
        self.rotation_x: float = float(kwargs.get("rotation_x", 0.0))
        self.rotation_y: float = float(kwargs.get("rotation_y", 0.0))
        self.rotation_z: float = float(kwargs.get("rotation_z", 0.0))
        self.alpha: float = float(kwargs.get("alpha", getattr(self.color, "a", 1.0)))
        self.destroyed: bool = False
        self.transparent: bool = False
        self._pos = _to_vec3(kwargs.get("position"), (0.0, 0.0, 0.0))
        self._scale = _to_vec3(kwargs.get("scale"), (1.0, 1.0, 1.0))
        if "x" in kwargs:
            self._pos.x = float(kwargs["x"])
        if "y" in kwargs:
            self._pos.y = float(kwargs["y"])
        if "z" in kwargs:
            self._pos.z = float(kwargs["z"])
        if "scale_x" in kwargs:
            self._scale.x = float(kwargs["scale_x"])
        if "scale_y" in kwargs:
            self._scale.y = float(kwargs["scale_y"])
        if "scale_z" in kwargs:
            self._scale.z = float(kwargs["scale_z"])
        if self.parent is not None and hasattr(self.parent, "children"):
            self.parent.children.append(self)

    @property
    def position(self) -> FakeVec3:
        return self._pos

    @position.setter
    def position(self, val: Any) -> None:
        self._pos = _to_vec3(val, (0.0, 0.0, 0.0))

    @property
    def x(self) -> float:
        return self._pos.x

    @x.setter
    def x(self, val: float) -> None:
        self._pos.x = float(val)

    @property
    def y(self) -> float:
        return self._pos.y

    @y.setter
    def y(self, val: float) -> None:
        self._pos.y = float(val)

    @property
    def z(self) -> float:
        return self._pos.z

    @z.setter
    def z(self, val: float) -> None:
        self._pos.z = float(val)

    @property
    def scale(self) -> FakeVec3:
        return self._scale

    @scale.setter
    def scale(self, val: Any) -> None:
        self._scale = _to_vec3(val, (1.0, 1.0, 1.0))

    @property
    def scale_x(self) -> float:
        return self._scale.x

    @scale_x.setter
    def scale_x(self, val: float) -> None:
        self._scale.x = float(val)

    @property
    def scale_y(self) -> float:
        return self._scale.y

    @scale_y.setter
    def scale_y(self, val: float) -> None:
        self._scale.y = float(val)

    @property
    def scale_z(self) -> float:
        return self._scale.z

    @scale_z.setter
    def scale_z(self, val: float) -> None:
        self._scale.z = float(val)

    def setTransparency(self, flag: Any) -> None:  # noqa: N802
        self.transparent = bool(flag)

    def look_at(self, target: Any) -> None:
        self._look_target = target

    def enable(self) -> None:
        self.enabled = True

    def disable(self) -> None:
        self.enabled = False

    def iter_descendants(self) -> Iterator[FakeEntity]:
        for child in list(self.children):
            yield child
            yield from child.iter_descendants()


class FakeText(FakeEntity):
    """`ursina.Text` 스텁."""

    default_font: str = ""
    default_resolution: float = 0.0
    size: float = 0.025

    def __init__(self, text: str = "", **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.text = str(text)
        self.background = bool(kwargs.get("background", False))
        self.text_size = kwargs.get("text_size", FakeText.size)


class FakeButton(FakeEntity):
    """`ursina.Button` 스텁."""

    def __init__(self, text: str = "", **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.text = str(text)
        self.text_color = kwargs.get("text_color", FakeColor(1.0, 1.0, 1.0, 1.0))
        self.text_size = kwargs.get("text_size", 1.0)
        self.highlight_color = kwargs.get("highlight_color", self.color)
        self.disabled = bool(kwargs.get("disabled", False))
        self.on_click = kwargs.get("on_click")


class FakeInputField(FakeEntity):
    """`ursina.InputField` 스텁."""

    def __init__(self, default_value: str = "", **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.default_value = str(default_value)
        self.text = str(default_value)


class FakeTexture:
    """`ursina.Texture` 스텁."""

    def __init__(self, source: Any) -> None:
        self.source = source
        self.filtering: Any = None
        self._cached_image: Any = None
        self.apply_count = 0

    def apply(self) -> None:
        self.apply_count += 1


class FakeMesh:
    """`ursina.Mesh` 스텁."""

    def __init__(
        self,
        vertices: Any = (),
        triangles: Any = (),
        normals: Any = (),
        uvs: Any = (),
        colors: Any = (),
        mode: str = "triangle",
    ) -> None:
        self.vertices = list(vertices)
        self.triangles = list(triangles)
        self.normals = list(normals)
        self.uvs = list(uvs)
        self.colors = list(colors)
        self.mode = mode


class FakeAmbientLight(FakeEntity):
    pass


class FakeDirectionalLight(FakeEntity):
    def __init__(self, shadows: bool = False, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.shadows = shadows


class FakePointLight(FakeEntity):
    pass


class FakeFilename:
    """`panda3d.core.Filename` 스텁 (원본 str과 구분해 fromOsSpecific 호출 검증)."""

    calls: list[str] = []

    def __init__(self, raw: str) -> None:
        self.raw = str(raw)

    @classmethod
    def fromOsSpecific(cls, path: str) -> FakeFilename:  # noqa: N802
        cls.calls.append(str(path))
        return cls(str(path))

    def __str__(self) -> str:
        return self.raw

    def __repr__(self) -> str:
        return f"FakeFilename({self.raw!r})"


class _FakeFontObj:
    def is_valid(self) -> bool:
        return True


class FakeFontPool:
    @staticmethod
    def load_font(_name: str) -> _FakeFontObj:
        return _FakeFontObj()


class FakeModelPath:
    def __init__(self) -> None:
        self.paths: list[str] = []

    def append_path(self, path: str) -> None:
        self.paths.append(str(path))


class FakeSound:
    """`panda3d` AudioSound 스텁."""

    READY = 1
    PLAYING = 2

    def __init__(self, path: str) -> None:
        self.path = str(path)
        self.volume = 1.0
        self.volume_history: list[float] = []
        self.played_volumes: list[float] = []
        self.loop = False
        self.play_count = 0
        self.stop_count = 0
        self._status = self.READY

    def setLoop(self, loop: bool) -> None:  # noqa: N802
        self.loop = bool(loop)

    def setVolume(self, vol: float) -> None:  # noqa: N802
        self.volume = float(vol)
        self.volume_history.append(self.volume)

    def play(self) -> None:
        self._status = self.PLAYING
        self.play_count += 1
        self.played_volumes.append(self.volume)

    def stop(self) -> None:
        self._status = self.READY
        self.stop_count += 1

    def status(self) -> int:
        return self._status


class FakeLoader:
    """`loader.loadSfx` 스텁."""

    def __init__(self) -> None:
        self.sounds: dict[str, FakeSound] = {}
        self.load_calls: list[Any] = []

    def loadSfx(self, p3d_path: Any) -> FakeSound:  # noqa: N802
        self.load_calls.append(p3d_path)
        key = Path(str(p3d_path)).stem
        if key not in self.sounds:
            self.sounds[key] = FakeSound(str(p3d_path))
        return self.sounds[key]


@dataclass
class FakeRenderEnv:
    """스텁 실행 중 관찰 가능한 fake 전역 상태 묶음."""

    camera: types.SimpleNamespace
    scene: types.SimpleNamespace
    window: types.SimpleNamespace
    application: types.SimpleNamespace
    destroy_calls: list[FakeEntity]
    filename_cls: type[FakeFilename]
    model_path: FakeModelPath
    fake_loader: FakeLoader


def _build_stub_modules() -> tuple[dict[str, types.ModuleType], FakeRenderEnv]:
    FakeFilename.calls = []
    destroy_calls: list[FakeEntity] = []

    def fake_destroy(ent: Any) -> None:
        if ent is None:
            return
        destroy_calls.append(ent)
        if hasattr(ent, "destroyed"):
            ent.destroyed = True
        parent = getattr(ent, "parent", None)
        if parent is not None and hasattr(parent, "children"):
            if ent in parent.children:
                parent.children.remove(ent)

    model_path = FakeModelPath()
    camera = types.SimpleNamespace(
        ui=FakeEntity(name="camera_ui"),
        orthographic=True,
        fov=22.0,
        clip_plane_near=-80.0,
        clip_plane_far=220.0,
        position=FakeVec3(0, 0, 0),
        world_position=FakeVec3(0, 0, 0),
        rotation=(35.2644, 45.0, 0.0),
        right=FakeVec3(1, 0, 0),
        up=FakeVec3(0, 1, 0),
        forward=FakeVec3(0, 0, 1),
        look_at=lambda _t: None,
    )
    scene = types.SimpleNamespace(fog_density=0.0, fog_color=None)
    window = types.SimpleNamespace(
        color=None,
        fullscreen=False,
        exit_button=types.SimpleNamespace(visible=True),
        fps_counter=types.SimpleNamespace(enabled=False),
    )
    application = types.SimpleNamespace(fonts_folder=None, quit=lambda: None)

    ursina_mod = types.ModuleType("ursina")
    ursina_mod.Entity = FakeEntity  # type: ignore[attr-defined]
    ursina_mod.Text = FakeText  # type: ignore[attr-defined]
    ursina_mod.Button = FakeButton  # type: ignore[attr-defined]
    ursina_mod.InputField = FakeInputField  # type: ignore[attr-defined]
    ursina_mod.Texture = FakeTexture  # type: ignore[attr-defined]
    ursina_mod.Mesh = FakeMesh  # type: ignore[attr-defined]
    ursina_mod.AmbientLight = FakeAmbientLight  # type: ignore[attr-defined]
    ursina_mod.DirectionalLight = FakeDirectionalLight  # type: ignore[attr-defined]
    ursina_mod.PointLight = FakePointLight  # type: ignore[attr-defined]
    ursina_mod.Vec3 = FakeVec3  # type: ignore[attr-defined]
    ursina_mod.color = _FakeColorNamespace  # type: ignore[attr-defined]
    ursina_mod.destroy = fake_destroy  # type: ignore[attr-defined]
    ursina_mod.camera = camera  # type: ignore[attr-defined]
    ursina_mod.scene = scene  # type: ignore[attr-defined]
    ursina_mod.window = window  # type: ignore[attr-defined]
    ursina_mod.application = application  # type: ignore[attr-defined]
    ursina_mod.Ursina = object  # type: ignore[attr-defined]
    ursina_mod.held_keys = {}  # type: ignore[attr-defined]
    ursina_mod.mouse = types.SimpleNamespace(left=False, right=False, x=0.0, y=0.0)  # type: ignore[attr-defined]
    ursina_mod.time = types.SimpleNamespace(dt=0.016)  # type: ignore[attr-defined]

    panda3d_mod = types.ModuleType("panda3d")
    panda3d_core = types.ModuleType("panda3d.core")
    panda3d_core.Filename = FakeFilename  # type: ignore[attr-defined]
    panda3d_core.FontPool = FakeFontPool  # type: ignore[attr-defined]
    panda3d_core.getModelPath = lambda: model_path  # type: ignore[attr-defined]
    panda3d_mod.core = panda3d_core  # type: ignore[attr-defined]

    stubs = {
        "ursina": ursina_mod,
        "panda3d": panda3d_mod,
        "panda3d.core": panda3d_core,
    }
    env = FakeRenderEnv(
        camera=camera,
        scene=scene,
        window=window,
        application=application,
        destroy_calls=destroy_calls,
        filename_cls=FakeFilename,
        model_path=model_path,
        fake_loader=FakeLoader(),
    )
    return stubs, env


_MANAGED_PREFIXES = (
    "voxel_frontier.app",
    "voxel_frontier.render.",
    "ursina",
    "panda3d",
    "direct",
)


def _is_managed_module(name: str) -> bool:
    if name == "voxel_frontier.render.atlas":
        return False
    return any(name == p or name.startswith(p) for p in _MANAGED_PREFIXES)


_RENDER_PKG_CHILD_ATTRS = (
    "ui_theme",
    "hud",
    "entity_renderer",
    "world_renderer",
    "audio_player",
)


def _import_managed_render_module(mod_name: str) -> types.ModuleType:
    """동적 importlib 대신 정적 import 분기로 스텁 바인딩 렌더 모듈을 로드한다."""
    if mod_name == "voxel_frontier.render.ui_theme":
        import voxel_frontier.render.ui_theme as mod

        return mod
    if mod_name == "voxel_frontier.render.hud":
        import voxel_frontier.render.hud as mod

        return mod
    if mod_name == "voxel_frontier.render.entity_renderer":
        import voxel_frontier.render.entity_renderer as mod

        return mod
    if mod_name == "voxel_frontier.render.world_renderer":
        import voxel_frontier.render.world_renderer as mod

        return mod
    if mod_name == "voxel_frontier.render.audio_player":
        import voxel_frontier.render.audio_player as mod

        return mod
    if mod_name == "voxel_frontier.app":
        import voxel_frontier.app as mod

        return mod
    raise ValueError(f"지원하지 않는 스텁 모듈: {mod_name}")


@contextmanager
def load_with_render_stubs(
    module_names: Sequence[str],
) -> Iterator[tuple[dict[str, types.ModuleType], FakeRenderEnv]]:
    """지정 모듈을 타입 스텁과 함께 격리 import하고 종료 시 `sys.modules`와 패키지 속성을 완전 복원한다."""
    pre_keys = set(sys.modules)
    prev_filename_calls = list(FakeFilename.calls)
    snapshot: dict[str, types.ModuleType] = {
        k: sys.modules[k] for k in list(sys.modules) if _is_managed_module(k)
    }
    vf_pkg_before = sys.modules.get("voxel_frontier")
    vf_pkg_had_app = vf_pkg_before is not None and "app" in vf_pkg_before.__dict__
    vf_pkg_app_val = vf_pkg_before.__dict__["app"] if vf_pkg_had_app else None
    render_pkg_before = sys.modules.get("voxel_frontier.render")
    render_pkg_attrs: dict[str, Any] = {}
    render_pkg_absent: set[str] = set()
    if render_pkg_before is not None:
        for attr in _RENDER_PKG_CHILD_ATTRS:
            if attr in render_pkg_before.__dict__:
                render_pkg_attrs[attr] = render_pkg_before.__dict__[attr]
            else:
                render_pkg_absent.add(attr)
        for attr in list(render_pkg_before.__dict__):
            if attr in snapshot or f"voxel_frontier.render.{attr}" in snapshot:
                if attr not in render_pkg_attrs:
                    render_pkg_attrs[attr] = render_pkg_before.__dict__[attr]

    stubs, env = _build_stub_modules()
    to_reload = list(module_names)
    if "voxel_frontier.render.hud" in to_reload and "voxel_frontier.render.ui_theme" not in to_reload:
        to_reload.insert(0, "voxel_frontier.render.ui_theme")

    try:
        for mod_name in list(snapshot):
            if mod_name in stubs or mod_name in to_reload:
                sys.modules.pop(mod_name, None)
        for mod_name, mod_obj in stubs.items():
            sys.modules[mod_name] = mod_obj
        for mod_name in to_reload:
            sys.modules.pop(mod_name, None)
        loaded: dict[str, types.ModuleType] = {}
        for mod_name in to_reload:
            loaded[mod_name] = _import_managed_render_module(mod_name)
        yield loaded, env
    finally:
        FakeFilename.calls = prev_filename_calls
        for k in list(sys.modules):
            if k not in pre_keys and _is_managed_module(k):
                sys.modules.pop(k, None)
        for k in list(sys.modules):
            if k in stubs and k not in snapshot:
                sys.modules.pop(k, None)
        for k, mod_obj in snapshot.items():
            sys.modules[k] = mod_obj
        vf_pkg_after = sys.modules.get("voxel_frontier")
        if vf_pkg_after is not None:
            if vf_pkg_had_app:
                setattr(vf_pkg_after, "app", vf_pkg_app_val)
            elif "app" in vf_pkg_after.__dict__:
                delattr(vf_pkg_after, "app")
        render_pkg_after = sys.modules.get("voxel_frontier.render")
        if render_pkg_after is not None:
            for attr, old_val in render_pkg_attrs.items():
                setattr(render_pkg_after, attr, old_val)
            for attr in render_pkg_absent:
                if attr in render_pkg_after.__dict__:
                    delattr(render_pkg_after, attr)
            if render_pkg_before is None:
                for attr in _RENDER_PKG_CHILD_ATTRS:
                    if attr in render_pkg_after.__dict__:
                        delattr(render_pkg_after, attr)
            else:
                for attr, val in list(render_pkg_after.__dict__.items()):
                    if attr.startswith("_") or not isinstance(val, types.ModuleType):
                        continue
                    child_mod = f"voxel_frontier.render.{attr}"
                    if (
                        child_mod not in pre_keys
                        and _is_managed_module(child_mod)
                        and attr not in render_pkg_attrs
                    ):
                        delattr(render_pkg_after, attr)
