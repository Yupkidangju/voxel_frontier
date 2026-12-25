"""Ursina 청크 메시·GLSL 셰이더·물 레이어·살아있는 복셀 구조물·제단·묘비·대기 입자·조명 렌더러.

Spec: spec.md §7, designs.md §1, ADR-003, PROJECT.md §5.6
"""

from __future__ import annotations

import math
from pathlib import Path
import types
from typing import Any

from panda3d.core import Filename
from ursina import AmbientLight, DirectionalLight, Entity, Mesh, PointLight, Texture, Vec3 as UVec3, color, destroy, scene, window

from voxel_frontier.core.math_utils import floor_div_mod
from voxel_frontier.core.types import BiomeId, CHUNK_SIZE, StructureInstance
from voxel_frontier.data.catalog import BIOMES, STRUCTURES
from voxel_frontier.game.day_night import compute_ambient_rgb
from voxel_frontier.game.entities import GravestoneEntity
from voxel_frontier.game.lifestyle import is_crop_hydrated
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render.atlas import build_radial_shadow_image
from voxel_frontier.render.shaders import (
    DEFAULT_FOG_DENSITY,
    DEFAULT_RADIAL_FOG_RANGE,
    POINT_LIGHT_ATTENUATION,
    SHADER_TIME_PERIOD,
    apply_additive_blend,
    apply_alpha_transparency,
    apply_depth_write,
    build_terrain_shader,
    build_water_shader,
    init_world_shader_inputs,
    set_point_light_attenuation,
    set_shader_input_safe,
    update_world_shader_inputs,
)
from voxel_frontier.world.mesher import ChunkMeshData, build_chunk_mesh


MAX_REBUILDS_PER_FRAME = 2
MAX_POINT_LIGHTS = 6
FOG_LINEAR_RANGE: tuple[float, float] = DEFAULT_FOG_DENSITY

MAX_AMBIENT_MOTES_HIGH = 36
MAX_AMBIENT_MOTES_MEDIUM = 14
NUM_FIRE_EMBERS_HIGH = 12
NUM_FIRE_EMBERS_MEDIUM = 4
NUM_CLOUD_CLUSTERS_HIGH = 10
NUM_CLOUD_CLUSTERS_MEDIUM = 5
NUM_SKY_STARS = 18

# 바이옴별 대기/안개 틴트 (목표 RGB 0..1, 블렌드 강도)
_BIOME_TINTS: dict[BiomeId, tuple[tuple[float, float, float], float]] = {
    BiomeId.MEADOW_RIVER: ((0.49, 0.78, 0.95), 0.0),
    BiomeId.FOREST: ((0.26, 0.56, 0.36), 0.18),
    BiomeId.ROCK_SNOW_MOUNTAIN: ((0.64, 0.74, 0.86), 0.22),
    BiomeId.ANCIENT_CRYSTAL: ((0.42, 0.32, 0.78), 0.28),
}

_BOSS_TINTS: dict[str, tuple[float, float, float]] = {
    "forest_guardian": (0.14, 0.42, 0.22),
    "mountain_golem_boss": (0.30, 0.34, 0.48),
    "crystal_lord": (0.42, 0.16, 0.62),
}

_FLAME_STRUCTURES = ("campfire", "torch", "furnace", "cooking_pot")
_PULSE_STRUCTURES = ("forest_pedestal", "mountain_pedestal", "crystal_pedestal", "waypoint_obelisk")


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _clamp_byte(v: float) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return 0
    try:
        fv = float(v)
    except (TypeError, ValueError, OverflowError):
        return 0
    if not math.isfinite(fv):
        return 0
    return int(max(0, min(255, round(fv))))


def _safe_finite(v: object, fallback: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return fallback
    try:
        fv = float(v)
    except (TypeError, ValueError, OverflowError):
        return fallback
    if not math.isfinite(fv):
        return fallback
    return fv


def _safe_set_transparency(ent: Any, enabled: bool = True) -> None:
    fn = getattr(ent, "setTransparency", None)
    if callable(fn):
        try:
            fn(enabled)
        except Exception:  # noqa: BLE001
            pass


def _safe_struct_coords(st: object) -> tuple[float, float, float] | None:
    sx = _safe_finite(getattr(st, "x", None), math.nan)
    sy = _safe_finite(getattr(st, "y", None), math.nan)
    sz = _safe_finite(getattr(st, "z", None), math.nan)
    if not (math.isfinite(sx) and math.isfinite(sy) and math.isfinite(sz)):
        return None
    if max(abs(sx), abs(sy), abs(sz)) > 1e7:
        return None
    return (sx, sy, sz)


def _blend_rgb(
    base: tuple[float, float, float],
    target: tuple[float, float, float],
    weight: float,
) -> tuple[float, float, float]:
    w = max(0.0, min(1.0, weight))
    return (
        _lerp(base[0], target[0], w),
        _lerp(base[1], target[1], w),
        _lerp(base[2], target[2], w),
    )


def _hex_to_rgb01(hex_col: str) -> tuple[float, float, float]:
    h = hex_col.lstrip("#")
    if len(h) != 6:
        return (0.5, 0.5, 0.5)
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


def _shortest_angle_delta(current_deg: float, target_deg: float) -> float:
    return ((target_deg - current_deg + 180.0) % 360.0) - 180.0


def _load_atlas_texture(atlas_path: Path) -> Texture:
    """한글 Windows 경로에서도 안전하게 아틀라스 텍스처를 로드한다."""
    resolved = str(Path(atlas_path).resolve())
    p3d_path = Filename.fromOsSpecific(resolved)
    try:
        from panda3d.core import TexturePool

        panda_tex = TexturePool.loadTexture(p3d_path)
        if panda_tex is not None:
            tex = Texture(panda_tex)
            # 실엔진 Texture(panda_tex)는 path/_cached_image를 생략하므로 직접 초기화한다
            tex.path = Path(resolved)
            tex._cached_image = None
            return tex
    except Exception:  # noqa: BLE001
        pass
    is_namespace_stub = Texture is types.SimpleNamespace or (
        isinstance(Texture, type) and issubclass(Texture, types.SimpleNamespace)
    )
    if is_namespace_stub:
        return Texture(path=Path(resolved), _cached_image=None, filtering=None)
    try:
        return Texture(resolved)
    except (AttributeError, OSError, ValueError) as exc:
        raise RuntimeError(f"아틀라스 텍스처 로드 실패: {resolved}") from exc


def _pil_to_texture(pil_img: object, *, filtering: str | None = "bilinear") -> Texture | None:
    """메모리 PIL 이미지를 스텁·실엔진 겸용으로 안전하게 Ursina Texture로 변환한다."""
    try:
        tex = Texture(pil_img)
    except Exception:  # noqa: BLE001
        return None
    if filtering is not None:
        try:
            tex.filtering = filtering
        except Exception:  # noqa: BLE001
            pass
    return tex


def _to_ursina_mesh(data: ChunkMeshData) -> Mesh | None:
    if not data.vertices or not data.triangles:
        return None
    # Ursina Mesh 는 triangle 인덱스 시퀀스를 평탄화 또는 3-튜플 리스트로 수용
    return Mesh(
        vertices=data.vertices,
        triangles=data.triangles,
        normals=data.normals,
        uvs=data.uvs,
        colors=data.colors,
        mode="triangle",
    )


def _safe_set_fog_density(value: tuple[float, float]) -> None:
    try:
        scene.fog_density = value
    except Exception:  # noqa: BLE001
        pass


class VoxelWorldRenderer:
    """복셀 청크 메시, GLSL 셰이더, 살아있는 구조물·작물·묘비, 대기 입자, 조명을 동기화한다."""

    def __init__(self, atlas_path: Path) -> None:
        self.atlas = _load_atlas_texture(atlas_path)
        try:
            self.atlas.filtering = None  # 선명한 픽셀 아트 필터링
        except Exception:  # noqa: BLE001
            pass

        self._shadow_tex: Texture | None = _pil_to_texture(build_radial_shadow_image(64), filtering="bilinear")
        self._terrain_shader: Any | None = build_terrain_shader()
        self._water_shader: Any | None = build_water_shader()
        self._quality: str = "high"

        self.root = Entity(name="world_root")
        self.chunk_nodes: dict[tuple[int, int], tuple[Entity, Entity | None]] = {}
        self.struct_nodes: dict[str, tuple[Entity, tuple[str, int, int, int, int, bool, bool]]] = {}
        self.crop_nodes: dict[tuple[int, int, int], tuple[Entity, int, bool]] = {}
        self.grave_nodes: dict[str, Entity] = {}

        # 프레임별 경량 애니메이션 핸들 (구조물/작물/묘비 재생성 없이 동적 표현 유지)
        self._struct_anim: dict[str, dict[str, Any]] = {}
        self._crop_stalks: dict[tuple[int, int, int], list[tuple[Entity, int]]] = {}
        self._grave_anim: dict[str, dict[str, Any]] = {}
        self._door_angles: dict[str, float] = {}
        self._turret_yaws: dict[str, float] = {}
        self._last_play_t: float | None = None
        self._last_biome: BiomeId = BiomeId.MEADOW_RIVER
        self._last_intensity: float = 1.0
        self._last_tod: float = 0.25
        self._last_sky: tuple[float, float, float] = (0.494, 0.784, 0.949)
        self._last_light_structs: list[StructureInstance] = []
        self.cam_yaw: float = 45.0

        # 조명: 태양광 + 환경광 + 2차 감쇠 점광원 풀
        self.sun = DirectionalLight(shadows=False)
        self.sun.look_at(UVec3(1.0, -1.6, 0.8))
        self.sun.color = color.rgb32(255, 248, 232)
        self.ambient = AmbientLight(color=color.rgba32(165, 178, 200, 255))

        self.light_pool: list[PointLight] = []
        for _ in range(MAX_POINT_LIGHTS):
            pl = PointLight(color=color.rgba32(255, 185, 95, 255))
            set_point_light_attenuation(pl, *POINT_LIGHT_ATTENUATION)
            pl.enabled = False
            self.light_pool.append(pl)

        # 선형 안개 범위 튜플 적용 (중앙 42m 시야를 선명하게 보존하고 원거리 경계만 자연스럽게 페이드)
        _safe_set_fog_density(FOG_LINEAR_RANGE)
        scene.fog_color = color.rgb32(126, 200, 242)

        # 고정 크기 대기/불티/구름/하늘 풀 사전 할당 (프레임당 노드 생성 0개)
        self._mote_pool: list[dict[str, Any]] = []
        self._ember_pool: list[Entity] = []
        self._cloud_nodes: list[dict[str, Any]] = []
        self._sky_stars: list[tuple[Entity, float, float, float]] = []
        self._sky_sun: Entity | None = None
        self._sky_moon: Entity | None = None
        self._init_atmosphere_pools()

        init_world_shader_inputs(self.root)

    def _init_atmosphere_pools(self) -> None:
        """바이옴 대기 입자, 모닥불 불티, 원거리 복셀 구름, 천체/별빛 고정 풀을 초기화한다."""
        for idx in range(MAX_AMBIENT_MOTES_HIGH):
            ent = Entity(
                parent=self.root,
                model="cube",
                color=color.rgba32(254, 240, 138, 195),
                scale=(0.08, 0.08, 0.08),
                position=(0.0, -40.0, 0.0),
                unlit=True,
                enabled=False,
            )
            _safe_set_transparency(ent, True)
            apply_alpha_transparency(ent)
            apply_depth_write(ent, False)
            # 결정적 골든 앵글 분산 시드
            self._mote_pool.append(
                {
                    "ent": ent,
                    "ox": ((idx * 7.31) % 28.0) - 14.0,
                    "oy": ((idx * 1.93) % 5.6) + 0.6,
                    "oz": ((idx * 11.17) % 28.0) - 14.0,
                    "phase": idx * 0.73,
                    "speed": 0.45 + (idx % 5) * 0.14,
                }
            )

        for _ in range(NUM_FIRE_EMBERS_HIGH):
            ember = Entity(
                parent=self.root,
                model="cube",
                color=color.rgba32(253, 186, 116, 210),
                scale=(0.06, 0.06, 0.06),
                position=(0.0, -40.0, 0.0),
                unlit=True,
                enabled=False,
            )
            _safe_set_transparency(ember, True)
            apply_additive_blend(ember)
            self._ember_pool.append(ember)

        for idx in range(NUM_CLOUD_CLUSTERS_HIGH):
            sx = 5.2 + (idx % 4) * 1.8
            sz = 3.2 + (idx % 3) * 1.4
            cloud = Entity(
                parent=self.root,
                model="cube",
                color=color.rgba32(246, 250, 255, 86),
                scale=(sx, 0.65, sz),
                position=(0.0, 32.0, 48.0),
                unlit=True,
                enabled=False,
            )
            _safe_set_transparency(cloud, True)
            apply_alpha_transparency(cloud)
            apply_depth_write(cloud, False)
            self._cloud_nodes.append(
                {
                    "ent": cloud,
                    "ox": ((idx * 19.7) % 92.0) - 46.0,
                    "oz": 28.0 + ((idx * 11.3) % 38.0),
                    "oy": 27.0 + (idx % 4) * 1.8,
                    "speed": 0.45 + (idx % 3) * 0.18,
                    "base_scale": (sx, 0.65, sz),
                }
            )

        self._sky_sun = Entity(
            parent=self.root,
            model="cube",
            color=color.rgba32(255, 244, 184, 220),
            scale=(3.2, 3.2, 0.5),
            position=(0.0, 32.0, 68.0),
            unlit=True,
            enabled=False,
        )
        _safe_set_transparency(self._sky_sun, True)
        apply_additive_blend(self._sky_sun)

        self._sky_moon = Entity(
            parent=self.root,
            model="cube",
            color=color.rgba32(214, 232, 255, 210),
            scale=(2.4, 2.4, 0.5),
            position=(0.0, 32.0, 68.0),
            unlit=True,
            enabled=False,
        )
        _safe_set_transparency(self._sky_moon, True)
        apply_additive_blend(self._sky_moon)

        for idx in range(NUM_SKY_STARS):
            star = Entity(
                parent=self.root,
                model="cube",
                color=color.rgba32(236, 246, 255, 205),
                scale=(0.30, 0.30, 0.30),
                position=(0.0, 34.0, 64.0),
                unlit=True,
                enabled=False,
            )
            _safe_set_transparency(star, True)
            apply_additive_blend(star)
            sx_off = ((idx * 13.7) % 88.0) - 44.0
            sy_off = 27.0 + ((idx * 3.1) % 10.0)
            sz_off = 44.0 + ((idx * 7.9) % 24.0)
            self._sky_stars.append((star, sx_off, sy_off, sz_off))

    @property
    def quality(self) -> str:
        """현재 그래픽 품질 단계('high' | 'medium')를 반환한다."""
        return str(getattr(self, "_quality", "high"))

    def set_quality(self, level: str) -> None:
        """그래픽 품질('high' | 'medium')에 따라 구름 그림자 및 대기 입자 예산을 조정한다."""
        if not isinstance(level, str):
            return
        norm = level.strip().lower()
        if norm not in ("high", "medium"):
            return
        self._quality = norm
        root = getattr(self, "root", None)
        if root is not None:
            intensity = _safe_finite(getattr(self, "_last_intensity", 1.0), 1.0)
            cloud_s = (1.0 if norm == "high" else 0.0) * max(0.0, min(1.0, intensity))
            set_shader_input_safe(root, "u_cloud_strength", cloud_s)
        self._apply_quality_budgets()

    def _apply_quality_budgets(self) -> None:
        is_high = getattr(self, "_quality", "high") == "high"
        mote_cap = MAX_AMBIENT_MOTES_HIGH if is_high else MAX_AMBIENT_MOTES_MEDIUM
        ember_cap = NUM_FIRE_EMBERS_HIGH if is_high else NUM_FIRE_EMBERS_MEDIUM
        cloud_cap = NUM_CLOUD_CLUSTERS_HIGH if is_high else NUM_CLOUD_CLUSTERS_MEDIUM

        for idx, item in enumerate(getattr(self, "_mote_pool", ())):
            if idx >= mote_cap:
                item["ent"].enabled = False
        for idx, ember in enumerate(getattr(self, "_ember_pool", ())):
            if idx >= ember_cap:
                ember.enabled = False
        for idx, item in enumerate(getattr(self, "_cloud_nodes", ())):
            if idx >= cloud_cap:
                item["ent"].enabled = False

    def clear(self) -> None:
        """현재 월드 렌더 노드와 동적 광원/대기 풀을 모두 정리하고 기본 조명으로 복구한다."""
        chunk_nodes = getattr(self, "chunk_nodes", None)
        if isinstance(chunk_nodes, dict):
            for solid_ent, water_ent in chunk_nodes.values():
                destroy(solid_ent)
                if water_ent is not None:
                    destroy(water_ent)
            chunk_nodes.clear()
        struct_nodes = getattr(self, "struct_nodes", None)
        if isinstance(struct_nodes, dict):
            for ent, _ in struct_nodes.values():
                destroy(ent)
            struct_nodes.clear()
        crop_nodes = getattr(self, "crop_nodes", None)
        if isinstance(crop_nodes, dict):
            for ent, _, _ in crop_nodes.values():
                destroy(ent)
            crop_nodes.clear()
        grave_nodes = getattr(self, "grave_nodes", None)
        if isinstance(grave_nodes, dict):
            for ent in grave_nodes.values():
                destroy(ent)
            grave_nodes.clear()

        for attr in ("_struct_anim", "_crop_stalks", "_grave_anim", "_door_angles", "_turret_yaws"):
            d = getattr(self, attr, None)
            if isinstance(d, dict):
                d.clear()
        self._last_play_t = None
        self._last_biome = BiomeId.MEADOW_RIVER
        self._last_intensity = 1.0
        self._last_tod = 0.25
        self._last_sky = (0.494, 0.784, 0.949)
        self._last_light_structs = []

        for pl in getattr(self, "light_pool", ()):
            pl.enabled = False
        for item in getattr(self, "_mote_pool", ()):
            item["ent"].enabled = False
        for ember in getattr(self, "_ember_pool", ()):
            ember.enabled = False
        for item in getattr(self, "_cloud_nodes", ()):
            item["ent"].enabled = False
        for star, _, _, _ in getattr(self, "_sky_stars", ()):
            star.enabled = False
        sky_sun = getattr(self, "_sky_sun", None)
        if sky_sun is not None:
            sky_sun.enabled = False
        sky_moon = getattr(self, "_sky_moon", None)
        if sky_moon is not None:
            sky_moon.enabled = False

        # 레이드/보스/바이옴 틴트가 타이틀 화면으로 잔류하지 않도록 기본 조명으로 복구한다
        sun = getattr(self, "sun", None)
        if sun is not None:
            sun.color = color.rgb32(255, 248, 232)
        ambient = getattr(self, "ambient", None)
        if ambient is not None:
            ambient.color = color.rgba32(165, 178, 200, 255)
        default_bg = color.rgb32(126, 200, 242)
        scene.fog_color = default_bg
        _safe_set_fog_density(FOG_LINEAR_RANGE)
        window.color = default_bg

        root = getattr(self, "root", None)
        if root is not None:
            init_world_shader_inputs(root)
            set_shader_input_safe(root, "u_cloud_strength", 1.0 if self.quality == "high" else 0.0)

    def _attach_contact_shadow(
        self,
        parent: Entity,
        sx: float,
        sz: float,
        *,
        alpha: int = 92,
    ) -> Entity:
        """구조물/묘비 밑면에 부드러운 원형 접지 그림자 쿼드를 부착한다."""
        shadow = Entity(
            parent=parent,
            model="quad",
            rotation_x=90,
            position=(0.0, 0.022, 0.0),
            scale=(sx, sz, 1.0),
            color=color.rgba32(12, 16, 26, alpha),
            unlit=True,
            double_sided=True,
        )
        shadow_tex = getattr(self, "_shadow_tex", None)
        if shadow_tex is not None:
            try:
                shadow.texture = shadow_tex
            except Exception:  # noqa: BLE001
                pass
        _safe_set_transparency(shadow, True)
        apply_alpha_transparency(shadow)
        apply_depth_write(shadow, False)
        return shadow

    def rebuild_chunk_now(self, sim: SimulationEngine, coord: tuple[int, int]) -> None:
        """지정한 청크 좌표의 고체/물 메시를 즉시 재구축하고 GLSL 셰이더를 연결한다."""
        if coord not in sim.world.chunks:
            return
        cx, cz = coord
        buffers = build_chunk_mesh(sim.world, cx, cz)

        old = self.chunk_nodes.pop(coord, None)
        if old is not None:
            destroy(old[0])
            if old[1] is not None:
                destroy(old[1])

        solid_mesh = _to_ursina_mesh(buffers.solid)
        if solid_mesh is None:
            return
        solid_ent = Entity(
            parent=self.root,
            model=solid_mesh,
            texture=self.atlas,
            position=(cx * CHUNK_SIZE, 0, cz * CHUNK_SIZE),
            double_sided=False,
        )
        terrain_shader = getattr(self, "_terrain_shader", None)
        if terrain_shader is not None:
            try:
                solid_ent.shader = terrain_shader
            except Exception:  # noqa: BLE001
                pass

        water_ent: Entity | None = None
        water_mesh = _to_ursina_mesh(buffers.water)
        if water_mesh is not None:
            water_ent = Entity(
                parent=self.root,
                model=water_mesh,
                texture=self.atlas,
                position=(cx * CHUNK_SIZE, 0, cz * CHUNK_SIZE),
                double_sided=False,
                color=color.rgba32(255, 255, 255, 195),
            )
            _safe_set_transparency(water_ent, True)
            apply_alpha_transparency(water_ent)
            water_shader = getattr(self, "_water_shader", None)
            if water_shader is not None:
                try:
                    water_ent.shader = water_shader
                except Exception:  # noqa: BLE001
                    pass

        self.chunk_nodes[coord] = (solid_ent, water_ent)

    def sync(self, sim: SimulationEngine, initial_burst: bool = False, cam_yaw: float | None = None) -> None:
        """청크 메시, 구조물, 작물, 묘비, 대기 조명, 프레임 애니메이션을 동기화한다."""
        if cam_yaw is not None:
            self.cam_yaw = _safe_finite(cam_yaw, getattr(self, "cam_yaw", 45.0))
        if sim is None:
            return
        world = getattr(sim, "world", None)
        chunks = getattr(world, "chunks", None)
        if world is None or not isinstance(chunks, dict):
            return
        player = getattr(sim, "player", None)
        p = getattr(player, "pos", None)

        # 1) 언로드된 청크 제거
        for coord in list(self.chunk_nodes.keys()):
            if coord not in chunks:
                solid_ent, water_ent = self.chunk_nodes.pop(coord)
                destroy(solid_ent)
                if water_ent is not None:
                    destroy(water_ent)

        # 2) 플레이어가 직접 수정한 청크는 즉시 동기 리빌드
        consume_pri = getattr(sim, "consume_priority_chunks", None)
        pri_list = consume_pri() if callable(consume_pri) else ()
        for pri in pri_list:
            if pri in chunks:
                self.rebuild_chunk_now(sim, pri)

        # 3) 나머지 dirty/미생성 청크는 거리순 예산 내 리빌드
        px = _safe_finite(getattr(p, "x", 0.0), 0.0)
        pz = _safe_finite(getattr(p, "z", 0.0), 0.0)
        ccx, _ = floor_div_mod(int(round(px)), CHUNK_SIZE)
        ccz, _ = floor_div_mod(int(round(pz)), CHUNK_SIZE)
        pending = [
            coord for coord, ch in chunks.items()
            if ch.dirty or coord not in self.chunk_nodes
        ]
        pending.sort(key=lambda c: (c[0] - ccx) ** 2 + (c[1] - ccz) ** 2)
        budget = len(pending) if initial_burst else MAX_REBUILDS_PER_FRAME
        for coord in pending[:budget]:
            self.rebuild_chunk_now(sim, coord)

        # 4) 구조물·작물 및 묘비 동기화
        self._sync_structures(getattr(sim, "structures", None) or {})
        self._sync_crops(getattr(sim, "crops", None) or {}, sim=sim)
        self._sync_gravestones(getattr(sim, "gravestones", None) or ())

        # 5) 낮/밤/바이옴/레이드/보스 하늘·광원 및 셰이더 유니폼 갱신
        self._sync_lighting(sim)

        # 6) 구조물·작물·묘비·대기 입자·구름·하늘 프레임별 경량 애니메이션
        self._animate_world(sim)

    def _sync_crops(self, crops, sim: SimulationEngine | None = None) -> None:
        """작물 성장 단계와 수분 공급 여부에 따라 색조와 밑면 습기 표시를 갱신한다."""
        if not isinstance(crops, dict):
            crops = {}
        active = set(crops.keys())
        crop_stalks = getattr(self, "_crop_stalks", None)
        for key in list(self.crop_nodes.keys()):
            if key not in active:
                destroy(self.crop_nodes.pop(key)[0])
                if isinstance(crop_stalks, dict):
                    crop_stalks.pop(key, None)
        dry_specs = (
            (0.22, "#9A9B3B"),
            (0.42, "#80852F"),
            (0.66, "#B6B846"),
            (0.86, "#E5B928"),
        )
        wet_specs = (
            (0.22, "#4ADE80"),
            (0.42, "#22C55E"),
            (0.66, "#84CC16"),
            (0.86, "#FACC15"),
        )
        from voxel_frontier.game.lifestyle import is_crop_hydrated as _orig_is_crop_hydrated

        use_hyd_cache = is_crop_hydrated is _orig_is_crop_hydrated
        world = getattr(sim, "world", None) if sim is not None else None
        loaded_chunks = getattr(world, "chunks", None) if world is not None else None
        world_edit_ver = int(getattr(world, "edit_version", 0)) if world is not None else 0
        for key, crop in crops.items():
            existing = self.crop_nodes.get(key)
            if sim is None:
                hydrated = False
            elif isinstance(loaded_chunks, dict):
                crop_cx = floor_div_mod(int(crop.x), CHUNK_SIZE)[0]
                crop_cz = floor_div_mod(int(crop.z), CHUNK_SIZE)[0]
                if (crop_cx, crop_cz) in loaded_chunks:
                    if use_hyd_cache and getattr(crop, "hydration_world_ver", -1) == world_edit_ver:
                        hydrated = bool(getattr(crop, "hydrated", False))
                    else:
                        hydrated = is_crop_hydrated(sim, crop.x, crop.y, crop.z)
                        if use_hyd_cache and hasattr(crop, "hydrated"):
                            crop.hydrated = hydrated
                            crop.hydration_world_ver = world_edit_ver
                            crop.hydration_timer = 1.5
                else:
                    hydrated = existing[2] if existing is not None else bool(getattr(crop, "hydrated", False))
            else:
                if use_hyd_cache and getattr(crop, "hydration_world_ver", -1) == world_edit_ver:
                    hydrated = bool(getattr(crop, "hydrated", False))
                else:
                    hydrated = is_crop_hydrated(sim, crop.x, crop.y, crop.z)
                    if use_hyd_cache and hasattr(crop, "hydrated"):
                        crop.hydrated = hydrated
                        crop.hydration_world_ver = world_edit_ver
                        crop.hydration_timer = 1.5
            if existing is not None and existing[1] == crop.stage and existing[2] == hydrated:
                continue
            if existing is not None:
                destroy(existing[0])
            specs = wet_specs if hydrated else dry_specs
            h, col_hex = specs[min(3, max(0, crop.stage))]
            root = Entity(parent=self.root, position=(crop.x + 0.5, crop.y, crop.z + 0.5))
            if hydrated:
                Entity(parent=root, model="cube", color=color.hex("#3B2618"), scale=(0.86, 0.05, 0.86), position=(0.0, 0.025, 0.0))
                sheen = Entity(
                    parent=root,
                    model="cube",
                    color=color.rgba32(96, 185, 240, 68),
                    scale=(0.74, 0.015, 0.74),
                    position=(0.0, 0.055, 0.0),
                    unlit=True,
                )
                _safe_set_transparency(sheen, True)
                apply_alpha_transparency(sheen)
                apply_depth_write(sheen, False)
            c = color.hex(col_hex)
            stalk_list: list[tuple[Entity, int]] = []
            for idx, (ox, oz) in enumerate(((-0.20, -0.20), (0.20, -0.20), (-0.20, 0.20), (0.20, 0.20))):
                stalk = Entity(parent=root, model="cube", color=c, scale=(0.18, h, 0.18), position=(ox, h * 0.5, oz))
                stalk_list.append((stalk, idx))
            self.crop_nodes[key] = (root, crop.stage, hydrated)
            if isinstance(crop_stalks, dict):
                crop_stalks[key] = stalk_list

    def _sync_structures(self, structures: dict[tuple[int, int, int], StructureInstance]) -> None:
        """구조물 위치·회전·개폐·점화·종류 시그니처 기반으로 엔티티를 재구축한다."""
        if not isinstance(structures, dict):
            structures = {}
        active_ids = {st.struct_id for st in structures.values()}
        struct_anim = getattr(self, "_struct_anim", None)
        door_angles = getattr(self, "_door_angles", None)
        turret_yaws = getattr(self, "_turret_yaws", None)
        for sid in list(self.struct_nodes.keys()):
            if sid not in active_ids:
                destroy(self.struct_nodes.pop(sid)[0])
                if isinstance(struct_anim, dict):
                    struct_anim.pop(sid, None)
                if isinstance(door_angles, dict):
                    door_angles.pop(sid, None)
                if isinstance(turret_yaws, dict):
                    turret_yaws.pop(sid, None)

        for st in structures.values():
            if _safe_struct_coords(st) is None:
                existing_bad = self.struct_nodes.pop(st.struct_id, None)
                if existing_bad is not None:
                    destroy(existing_bad[0])
                if isinstance(struct_anim, dict):
                    struct_anim.pop(st.struct_id, None)
                continue
            sig = (st.structure_type, st.x, st.y, st.z, st.rotation, st.is_open, st.activated)
            existing = self.struct_nodes.get(st.struct_id)
            if existing is not None and existing[1] == sig:
                continue
            if existing is not None:
                destroy(existing[0])
                if isinstance(struct_anim, dict):
                    struct_anim.pop(st.struct_id, None)
            ent = self._build_structure_entity(st)
            self.struct_nodes[st.struct_id] = (ent, sig)

    def _build_structure_entity(self, st: StructureInstance) -> Entity:
        """구조물 종류별 복셀 지오메트리·접지 그림자·애니메이션 핸들을 생성한다."""
        coords = _safe_struct_coords(st)
        sx, sy, sz = coords if coords is not None else (0.0, 0.0, 0.0)
        rot_deg = _safe_finite(getattr(st, "rotation", 0), 0.0) * 90.0
        root = Entity(parent=self.root, position=(sx + 0.5, sy, sz + 0.5), rotation_y=rot_deg)
        t = st.structure_type
        phase = sx * 1.73 + sz * 2.31 + sy * 0.91
        struct_anim = getattr(self, "_struct_anim", None)
        door_angles = getattr(self, "_door_angles", None)
        turret_yaws = getattr(self, "_turret_yaws", None)

        if t == "campfire":
            self._attach_contact_shadow(root, 1.08, 1.08, alpha=88)
            log_col = color.hex("#5C4033") if st.activated else color.hex("#3E2D24")
            Entity(parent=root, model="cube", color=log_col, scale=(0.75, 0.16, 0.18), position=(0.0, 0.10, 0.0), rotation_y=25)
            Entity(parent=root, model="cube", color=log_col, scale=(0.75, 0.16, 0.18), position=(0.0, 0.10, 0.0), rotation_y=-25)
            if st.activated:
                halo = Entity(
                    parent=root,
                    model="cube",
                    color=color.rgba32(249, 115, 22, 72),
                    scale=(0.56, 0.16, 0.56),
                    position=(0.0, 0.14, 0.0),
                    unlit=True,
                )
                _safe_set_transparency(halo, True)
                apply_additive_blend(halo)
                f_outer = Entity(parent=root, model="cube", color=color.hex("#EA580C"), scale=(0.36, 0.48, 0.36), position=(0.0, 0.34, 0.0), unlit=True)
                f_mid = Entity(parent=root, model="cube", color=color.hex("#F97316"), scale=(0.26, 0.42, 0.26), position=(0.04, 0.44, -0.03), rotation_y=35, unlit=True)
                f_tip = Entity(parent=root, model="cube", color=color.hex("#FDE047"), scale=(0.17, 0.32, 0.17), position=(0.0, 0.58, 0.0), unlit=True)
                if isinstance(struct_anim, dict):
                    struct_anim[st.struct_id] = {
                        "kind": "campfire",
                        "phase": phase,
                        "flames": (f_outer, f_mid, f_tip),
                        "halo": halo,
                    }
            else:
                # 미점화 상태에서는 어두운 숯더미만 남겨 점화 상태와 시각 대비를 분명히 한다
                Entity(parent=root, model="cube", color=color.hex("#44403C"), scale=(0.24, 0.08, 0.24), position=(0.0, 0.14, 0.0))
        elif t == "forest_pedestal":
            self._attach_contact_shadow(root, 1.24, 1.24, alpha=96)
            # 제단은 activated 와 무관하게 상시 가호를 발산하므로 항상 선명하게 표시한다
            Entity(parent=root, model="cube", color=color.hex("#14532D"), scale=(0.90, 0.32, 0.90), position=(0.0, 0.16, 0.0))
            Entity(parent=root, model="cube", color=color.hex("#16A34A"), scale=(0.62, 0.72, 0.62), position=(0.0, 0.68, 0.0))
            crystal = Entity(parent=root, model="cube", color=color.hex("#4ADE80"), scale=(0.36, 0.46, 0.36), position=(0.0, 1.32, 0.0), rotation_y=45, unlit=True)
            Entity(parent=root, model="cube", color=color.hex("#86EFAC"), scale=(0.56, 0.10, 0.56), position=(0.0, 1.06, 0.0))
            shaft = Entity(
                parent=root,
                model="cube",
                color=color.rgba32(74, 222, 128, 56),
                scale=(0.24, 1.50, 0.24),
                position=(0.0, 1.85, 0.0),
                unlit=True,
            )
            _safe_set_transparency(shaft, True)
            apply_additive_blend(shaft)
            if isinstance(struct_anim, dict):
                struct_anim[st.struct_id] = {"kind": "crystal", "phase": phase, "crystal": crystal, "base_y": 1.32, "shaft": shaft}
        elif t == "mountain_pedestal":
            self._attach_contact_shadow(root, 1.26, 1.26, alpha=96)
            Entity(parent=root, model="cube", color=color.hex("#334155"), scale=(0.92, 0.34, 0.92), position=(0.0, 0.17, 0.0))
            Entity(parent=root, model="cube", color=color.hex("#64748B"), scale=(0.64, 0.78, 0.64), position=(0.0, 0.73, 0.0))
            crystal = Entity(parent=root, model="cube", color=color.hex("#E2E8F0"), scale=(0.38, 0.48, 0.38), position=(0.0, 1.38, 0.0), rotation_y=45, unlit=True)
            Entity(parent=root, model="cube", color=color.hex("#CBD5E1"), scale=(0.58, 0.10, 0.58), position=(0.0, 1.12, 0.0))
            shaft = Entity(
                parent=root,
                model="cube",
                color=color.rgba32(226, 232, 240, 56),
                scale=(0.24, 1.55, 0.24),
                position=(0.0, 1.92, 0.0),
                unlit=True,
            )
            _safe_set_transparency(shaft, True)
            apply_additive_blend(shaft)
            if isinstance(struct_anim, dict):
                struct_anim[st.struct_id] = {"kind": "crystal", "phase": phase, "crystal": crystal, "base_y": 1.38, "shaft": shaft}
        elif t == "crystal_pedestal":
            self._attach_contact_shadow(root, 1.24, 1.24, alpha=96)
            Entity(parent=root, model="cube", color=color.hex("#3B0764"), scale=(0.90, 0.32, 0.90), position=(0.0, 0.16, 0.0))
            Entity(parent=root, model="cube", color=color.hex("#8B5CF6"), scale=(0.58, 0.76, 0.58), position=(0.0, 0.70, 0.0))
            crystal = Entity(parent=root, model="cube", color=color.hex("#38E0F0"), scale=(0.32, 0.56, 0.32), position=(0.0, 1.42, 0.0), rotation_y=45, unlit=True)
            Entity(parent=root, model="cube", color=color.hex("#C084FC"), scale=(0.54, 0.10, 0.54), position=(0.0, 1.10, 0.0))
            shaft = Entity(
                parent=root,
                model="cube",
                color=color.rgba32(56, 224, 240, 62),
                scale=(0.24, 1.62, 0.24),
                position=(0.0, 1.98, 0.0),
                unlit=True,
            )
            _safe_set_transparency(shaft, True)
            apply_additive_blend(shaft)
            if isinstance(struct_anim, dict):
                struct_anim[st.struct_id] = {"kind": "crystal", "phase": phase, "crystal": crystal, "base_y": 1.42, "shaft": shaft}
        elif t == "workbench":
            self._attach_contact_shadow(root, 1.18, 1.06, alpha=92)
            Entity(parent=root, model="cube", color=color.hex("#B47B44"), scale=(0.94, 0.30, 0.84), position=(0.0, 0.72, 0.0))
            for lx, lz in ((-0.34, -0.30), (0.34, -0.30), (-0.34, 0.30), (0.34, 0.30)):
                Entity(parent=root, model="cube", color=color.hex("#7A4F2B"), scale=(0.16, 0.62, 0.16), position=(lx, 0.31, lz))
            Entity(parent=root, model="cube", color=color.hex("#9CA3AF"), scale=(0.24, 0.08, 0.24), position=(0.2, 0.90, 0.1))
        elif t == "furnace":
            self._attach_contact_shadow(root, 1.22, 1.22, alpha=96)
            Entity(parent=root, model="cube", color=color.hex("#6B7280"), scale=(0.94, 0.94, 0.94), position=(0.0, 0.47, 0.0))
            hearth = Entity(parent=root, model="cube", color=color.hex("#F97316"), scale=(0.44, 0.34, 0.12), position=(0.0, 0.32, 0.44), unlit=True)
            ember = Entity(parent=root, model="cube", color=color.hex("#FDE047"), scale=(0.26, 0.16, 0.14), position=(0.0, 0.28, 0.45), unlit=True)
            if isinstance(struct_anim, dict):
                struct_anim[st.struct_id] = {"kind": "furnace", "phase": phase, "hearth": hearth, "ember": ember}
        elif t == "cooking_pot":
            self._attach_contact_shadow(root, 1.06, 1.06, alpha=90)
            Entity(parent=root, model="cube", color=color.hex("#374151"), scale=(0.76, 0.52, 0.76), position=(0.0, 0.46, 0.0))
            broth = Entity(parent=root, model="cube", color=color.hex("#EA580C"), scale=(0.56, 0.14, 0.56), position=(0.0, 0.74, 0.0), unlit=True)
            bubble = Entity(parent=root, model="cube", color=color.hex("#FDBA74"), scale=(0.12, 0.08, 0.12), position=(0.10, 0.83, -0.08), unlit=True)
            fire_outer = Entity(parent=root, model="cube", color=color.hex("#F97316"), scale=(0.46, 0.18, 0.46), position=(0.0, 0.10, 0.0), unlit=True)
            fire_inner = Entity(parent=root, model="cube", color=color.hex("#FDE047"), scale=(0.24, 0.14, 0.24), position=(0.0, 0.12, 0.0), unlit=True)
            if isinstance(struct_anim, dict):
                struct_anim[st.struct_id] = {
                    "kind": "cooking_pot",
                    "phase": phase,
                    "flames": (fire_outer, fire_inner),
                    "broth": broth,
                    "bubble": bubble,
                }
        elif t == "alchemy_bench":
            self._attach_contact_shadow(root, 1.16, 1.02, alpha=90)
            Entity(parent=root, model="cube", color=color.hex("#6D28D9"), scale=(0.92, 0.28, 0.78), position=(0.0, 0.68, 0.0))
            for lx, lz in ((-0.32, -0.26), (0.32, -0.26), (-0.32, 0.26), (0.32, 0.26)):
                Entity(parent=root, model="cube", color=color.hex("#4C1D95"), scale=(0.14, 0.58, 0.14), position=(lx, 0.29, lz))
            Entity(parent=root, model="cube", color=color.hex("#38E0F0"), scale=(0.18, 0.28, 0.18), position=(-0.2, 0.94, 0.05), unlit=True)
            Entity(parent=root, model="cube", color=color.hex("#F43F5E"), scale=(0.18, 0.24, 0.18), position=(0.2, 0.92, -0.05), unlit=True)
        elif t == "farmland_plot":
            Entity(parent=root, model="cube", color=color.hex("#6D4424"), scale=(0.96, 0.24, 0.96), position=(0.0, 0.12, 0.0))
            Entity(parent=root, model="cube", color=color.hex("#8A603E"), scale=(0.84, 0.08, 0.20), position=(0.0, 0.26, -0.24))
            Entity(parent=root, model="cube", color=color.hex("#8A603E"), scale=(0.84, 0.08, 0.20), position=(0.0, 0.26, 0.24))
        elif t == "spike_trap":
            Entity(parent=root, model="cube", color=color.hex("#475569"), scale=(0.92, 0.10, 0.92), position=(0.0, 0.05, 0.0))
            for ox, oz in ((-0.26, -0.26), (0.26, -0.26), (0.0, 0.0), (-0.26, 0.26), (0.26, 0.26)):
                Entity(parent=root, model="cube", color=color.hex("#E2E8F0"), scale=(0.12, 0.34, 0.12), position=(ox, 0.22, oz))
        elif t == "slow_trap":
            Entity(parent=root, model="cube", color=color.hex("#15803D"), scale=(0.94, 0.10, 0.94), position=(0.0, 0.05, 0.0))
            Entity(parent=root, model="cube", color=color.hex("#4ADE80"), scale=(0.68, 0.08, 0.68), position=(0.0, 0.12, 0.0))
        elif t == "rail_track":
            Entity(parent=root, model="cube", color=color.hex("#78350F"), scale=(0.88, 0.06, 0.16), position=(0.0, 0.03, -0.26))
            Entity(parent=root, model="cube", color=color.hex("#78350F"), scale=(0.88, 0.06, 0.16), position=(0.0, 0.03, 0.26))
            Entity(parent=root, model="cube", color=color.hex("#94A3B8"), scale=(0.10, 0.10, 0.98), position=(-0.28, 0.08, 0.0))
            Entity(parent=root, model="cube", color=color.hex("#94A3B8"), scale=(0.10, 0.10, 0.98), position=(0.28, 0.08, 0.0))
        elif t == "waypoint_obelisk":
            self._attach_contact_shadow(root, 1.24, 1.24, alpha=98)
            Entity(parent=root, model="cube", color=color.hex("#334155"), scale=(0.88, 0.28, 0.88), position=(0.0, 0.14, 0.0))
            Entity(parent=root, model="cube", color=color.hex("#475569"), scale=(0.48, 1.55, 0.48), position=(0.0, 1.02, 0.0))
            crystal = Entity(parent=root, model="cube", color=color.hex("#38E0F0"), scale=(0.34, 0.46, 0.34), position=(0.0, 2.02, 0.0), unlit=True)
            shaft = Entity(
                parent=root,
                model="cube",
                color=color.rgba32(56, 224, 240, 62),
                scale=(0.24, 1.75, 0.24),
                position=(0.0, 2.55, 0.0),
                unlit=True,
            )
            _safe_set_transparency(shaft, True)
            apply_additive_blend(shaft)
            if isinstance(struct_anim, dict):
                struct_anim[st.struct_id] = {"kind": "crystal", "phase": phase, "crystal": crystal, "base_y": 2.02, "shaft": shaft}
        elif t == "chest":
            self._attach_contact_shadow(root, 1.06, 0.86, alpha=90)
            Entity(parent=root, model="cube", color=color.hex("#A46B30"), scale=(0.82, 0.58, 0.62), position=(0.0, 0.29, 0.0))
            Entity(parent=root, model="cube", color=color.hex("#E6B84C"), scale=(0.16, 0.18, 0.08), position=(0.0, 0.38, 0.32))
        elif t == "torch":
            Entity(parent=root, model="cube", color=color.hex("#7A4F2B"), scale=(0.14, 0.78, 0.14), position=(0.0, 0.39, 0.0))
            f_outer = Entity(parent=root, model="cube", color=color.hex("#F97316"), scale=(0.24, 0.26, 0.24), position=(0.0, 0.82, 0.0), unlit=True)
            f_inner = Entity(parent=root, model="cube", color=color.hex("#FDE047"), scale=(0.14, 0.18, 0.14), position=(0.0, 0.90, 0.0), unlit=True)
            if isinstance(struct_anim, dict):
                struct_anim[st.struct_id] = {"kind": "torch", "phase": phase, "flames": (f_outer, f_inner)}
        elif t in ("wood_wall", "stone_wall"):
            c = "#9C6639" if t == "wood_wall" else "#848B96"
            Entity(parent=root, model="cube", color=color.hex(c), scale=(0.98, 1.35, 0.44), position=(0.0, 0.675, 0.0))
        elif t == "wood_door":
            target_rot = 85.0 if st.is_open else 0.0
            if isinstance(door_angles, dict) and st.struct_id in door_angles:
                start_rot = door_angles[st.struct_id]
            else:
                start_rot = target_rot
                if isinstance(door_angles, dict):
                    door_angles[st.struct_id] = target_rot
            door_pivot = Entity(parent=root, position=(-0.44, 0.0, 0.0), rotation_y=start_rot)
            Entity(parent=door_pivot, model="cube", color=color.hex("#B07D4F"), scale=(0.88, 1.35, 0.18), position=(0.44, 0.675, 0.0))
            if isinstance(struct_anim, dict):
                struct_anim[st.struct_id] = {
                    "kind": "door",
                    "pivot": door_pivot,
                    "target_rot": target_rot,
                }
        elif t == "wood_stairs":
            Entity(parent=root, model="cube", color=color.hex("#C49A6C"), scale=(0.96, 0.34, 0.96), position=(0.0, 0.17, 0.0))
            Entity(parent=root, model="cube", color=color.hex("#B08858"), scale=(0.96, 0.34, 0.64), position=(0.0, 0.50, -0.16))
            Entity(parent=root, model="cube", color=color.hex("#A07648"), scale=(0.96, 0.34, 0.32), position=(0.0, 0.83, -0.32))
        elif t == "arrow_turret":
            self._attach_contact_shadow(root, 1.12, 1.12, alpha=94)
            Entity(parent=root, model="cube", color=color.hex("#64748B"), scale=(0.82, 0.72, 0.82), position=(0.0, 0.36, 0.0))
            init_yaw = turret_yaws.get(st.struct_id, 0.0) if isinstance(turret_yaws, dict) else 0.0
            head_pivot = Entity(parent=root, position=(0.0, 0.92, 0.0), rotation_y=init_yaw)
            Entity(parent=head_pivot, model="cube", color=color.hex("#38BDF8"), scale=(0.56, 0.38, 0.56), position=(0.0, 0.0, 0.0))
            Entity(parent=head_pivot, model="cube", color=color.hex("#1E293B"), scale=(0.16, 0.16, 0.72), position=(0.0, 0.02, 0.38))
            if isinstance(struct_anim, dict):
                struct_anim[st.struct_id] = {
                    "kind": "turret",
                    "phase": phase,
                    "head_pivot": head_pivot,
                    "wx": sx + 0.5,
                    "wz": sz + 0.5,
                    "base_rot": rot_deg,
                }
        else:
            sdef = STRUCTURES.get(t)
            fallback_hex = sdef.color_hex if sdef is not None else "#A88255"
            Entity(parent=root, model="cube", color=color.hex(fallback_hex), scale=(0.8, 0.8, 0.8), position=(0.0, 0.4, 0.0))

        # 비애니메이션 정적 구조물 하위 트리는 Panda3D 실엔진에서 flatten_strong 으로 드로우콜 병합
        if t in (
            "workbench",
            "alchemy_bench",
            "farmland_plot",
            "spike_trap",
            "slow_trap",
            "rail_track",
            "chest",
            "wood_wall",
            "stone_wall",
            "wood_stairs",
        ):
            clear_mn = getattr(root, "clear_model_nodes", None)
            flatten_fn = getattr(root, "flatten_strong", None)
            if callable(clear_mn) and callable(flatten_fn):
                try:
                    clear_mn()
                    flatten_fn()
                except Exception:  # noqa: BLE001
                    pass
        return root

    def _sync_gravestones(self, gravestones: list[GravestoneEntity]) -> None:
        """묘비 석재와 원거리에서도 식별 가능한 반투명 수직 빛기둥 신호기를 동기화한다."""
        if isinstance(gravestones, (list, tuple)):
            grave_list = gravestones
        elif gravestones is None or isinstance(gravestones, (str, bytes, bytearray, dict)):
            grave_list = ()
        else:
            try:
                grave_list = tuple(gravestones)
            except TypeError:
                grave_list = ()
        active = {g.stone_id for g in grave_list}
        grave_anim = getattr(self, "_grave_anim", None)
        for gid in list(self.grave_nodes.keys()):
            if gid not in active:
                destroy(self.grave_nodes.pop(gid))
                if isinstance(grave_anim, dict):
                    grave_anim.pop(gid, None)
        for g in grave_list:
            if g.stone_id not in self.grave_nodes:
                gx = _safe_finite(g.pos.x, 0.0)
                gy = _safe_finite(g.pos.y, 0.0)
                gz = _safe_finite(g.pos.z, 0.0)
                root = Entity(parent=self.root, position=(gx, gy, gz))
                self._attach_contact_shadow(root, 0.96, 0.72, alpha=86)
                Entity(parent=root, model="cube", color=color.hex("#64748B"), scale=(0.56, 0.88, 0.22), position=(0.0, 0.44, 0.0))
                Entity(parent=root, model="cube", color=color.hex("#475569"), scale=(0.74, 0.16, 0.42), position=(0.0, 0.08, 0.0))
                Entity(parent=root, model="cube", color=color.hex("#67E8F9"), scale=(0.24, 0.12, 0.24), position=(0.0, 0.94, 0.0), unlit=True)
                beacon = Entity(
                    parent=root,
                    model="cube",
                    color=color.rgba32(56, 224, 240, 88),
                    scale=(0.18, 9.5, 0.18),
                    position=(0.0, 4.85, 0.0),
                    unlit=True,
                )
                _safe_set_transparency(beacon, True)
                apply_additive_blend(beacon)

                # 묘비 주변을 선회하는 작은 영혼 불빛 2개 (scale.y=0.09로 단일 신호기 계약 보존)
                motes: list[Entity] = []
                for idx in range(2):
                    mote = Entity(
                        parent=root,
                        model="cube",
                        color=color.rgba32(103, 232, 249, 190),
                        scale=(0.09, 0.09, 0.09),
                        position=(0.35 if idx == 0 else -0.35, 1.2 + idx * 0.6, 0.0),
                        unlit=True,
                    )
                    _safe_set_transparency(mote, True)
                    apply_additive_blend(mote)
                    motes.append(mote)

                self.grave_nodes[g.stone_id] = root
                if isinstance(grave_anim, dict):
                    grave_anim[g.stone_id] = {
                        "beacon": beacon,
                        "motes": tuple(motes),
                        "phase": gx * 1.13 + gz * 1.71,
                    }

    def _sync_lighting(self, sim: SimulationEngine) -> None:
        """낮/밤 기본 조명에 바이옴·야간 레이드·보스(2페이즈 포함) 틴트, 개별 플리커 및 셰이더 유니폼을 적용한다."""
        tod = _safe_finite(sim.clock.time_of_day, 0.25) % 1.0
        r, g, b, intensity = compute_ambient_rgb(tod)
        sky = (r, g, b)

        amb_base = 0.42 + 0.38 * intensity
        amb = (
            amb_base * (0.85 if intensity < 0.5 else 1.0),
            amb_base * (0.90 if intensity < 0.5 else 1.0),
            min(1.0, amb_base * (1.15 if intensity < 0.5 else 1.0)),
        )

        # 활성 바이옴 대기 틴트
        p = sim.player.pos
        try:
            biome = sim.world.get_biome(math.floor(p.x), math.floor(p.z))
        except (AttributeError, TypeError, ValueError, OverflowError):
            biome = BiomeId.MEADOW_RIVER
        b_target, b_weight = _BIOME_TINTS.get(biome, ((r, g, b), 0.0))
        if b_weight > 0.0:
            bdef = BIOMES.get(biome)
            if bdef is not None:
                ground_rgb = _hex_to_rgb01(bdef.ground_color)
                b_target = _blend_rgb(b_target, ground_rgb, 0.20)
            sky = _blend_rgb(sky, b_target, b_weight)
            amb = _blend_rgb(amb, b_target, b_weight * 0.65)

        # 야간 레이드 긴장감 틴트
        if sim.clock.raid_active:
            raid_tint = (0.58, 0.14, 0.18)
            sky = _blend_rgb(sky, raid_tint, 0.26)
            amb = _blend_rgb(amb, raid_tint, 0.22)

        # 보스 활성 및 2페이즈 틴트 (비정상 초대형 좌표의 거리 계산 OverflowError 방어)
        try:
            boss = sim.active_boss()
        except (TypeError, ValueError, OverflowError):
            boss = None
        if boss is not None:
            boss_tint = _BOSS_TINTS.get(boss.enemy_id, (0.35, 0.18, 0.32))
            if boss.boss_phase >= 2:
                boss_tint = _blend_rgb(boss_tint, (0.64, 0.10, 0.22), 0.62)
                weight = 0.42
            else:
                weight = 0.30
            sky = _blend_rgb(sky, boss_tint, weight)
            amb = _blend_rgb(amb, boss_tint, weight * 0.72)

        bg = color.rgb32(_clamp_byte(sky[0] * 255.0), _clamp_byte(sky[1] * 255.0), _clamp_byte(sky[2] * 255.0))
        window.color = bg
        scene.fog_color = bg

        sun_angle = tod * math.tau
        look_x = math.cos(sun_angle)
        look_y = -max(0.35, 1.4 * abs(math.sin(sun_angle * 0.5)) + 0.35)
        look_z = math.sin(sun_angle)
        self.sun.look_at(UVec3(look_x, look_y, look_z))

        sun_mul = 0.25 + 0.75 * intensity
        self.sun.color = color.rgb32(_clamp_byte(255.0 * sun_mul), _clamp_byte(244.0 * sun_mul), _clamp_byte(224.0 * sun_mul))
        self.ambient.color = color.rgb32(_clamp_byte(amb[0] * 255.0), _clamp_byte(amb[1] * 255.0), _clamp_byte(amb[2] * 255.0))

        # 플레이어 근처 활성 광원 구조물 최대 6개 활성화 (미점화 모닥불 제외, 좌표 기반 위상 오프셋)
        px = _safe_finite(p.x, 0.0)
        py = _safe_finite(p.y, 10.0)
        pz = _safe_finite(p.z, 0.0)
        light_structs: list[tuple[float, StructureInstance]] = []
        raw_structs = getattr(sim, "structures", None)
        struct_iter = raw_structs.values() if isinstance(raw_structs, dict) else ()
        for st in struct_iter:
            if st.structure_type == "campfire" and not st.activated:
                continue
            sdef = STRUCTURES.get(st.structure_type)
            if sdef and sdef.light_radius > 0.0:
                coords = _safe_struct_coords(st)
                if coords is None:
                    continue
                sx, _sy, sz = coords
                d = math.hypot(sx + 0.5 - px, sz + 0.5 - pz)
                if d < 28.0:
                    light_structs.append((d, st))
        light_structs.sort(key=lambda pair: pair[0])

        # 9.5·3.0 모두 4π(2τ) 주기에 정확히 정렬되어 장시간/초대형 유한 값에서도 위상이 유지된다
        play_sec_safe = _safe_finite(sim.play_seconds, 0.0)
        play_t = play_sec_safe % (2.0 * math.tau)
        shader_point_lights: list[tuple[float, float, float, float, float, float, float, float]] = []
        for i, pl in enumerate(self.light_pool):
            if i < len(light_structs):
                st = light_structs[i][1]
                coords = _safe_struct_coords(st)
                if coords is None:
                    pl.enabled = False
                    continue
                sx, sy, sz = coords
                sdef = STRUCTURES[st.structure_type]
                pl.enabled = True
                lx = sx + 0.5
                ly = sy + 1.1
                lz = sz + 0.5
                pl.position = (lx, ly, lz)
                phase = sx * 1.73 + sz * 2.31 + sy * 0.91
                if st.structure_type in _FLAME_STRUCTURES:
                    fm = 0.88 + 0.12 * math.sin(play_t * 9.5 + phase)
                elif st.structure_type in _PULSE_STRUCTURES:
                    fm = 0.92 + 0.08 * math.sin(play_t * 3.0 + phase)
                else:
                    fm = 1.0
                pl.color = color.rgba32(
                    _clamp_byte(sdef.light_color[0] * 255.0 * fm),
                    _clamp_byte(sdef.light_color[1] * 255.0 * fm),
                    _clamp_byte(sdef.light_color[2] * 255.0 * fm),
                    255,
                )
                shader_point_lights.append(
                    (
                        lx,
                        ly,
                        lz,
                        float(sdef.light_radius),
                        float(sdef.light_color[0] * fm),
                        float(sdef.light_color[1] * fm),
                        float(sdef.light_color[2] * fm),
                        1.55,
                    )
                )
            else:
                pl.enabled = False

        # 프레임 애니메이션과 품질 토글이 참조할 최신 환경 상태 기록
        self._last_biome = biome
        self._last_intensity = intensity
        self._last_tod = tod
        self._last_sky = sky
        self._last_light_structs = [pair[1] for pair in light_structs[:MAX_POINT_LIGHTS]]

        # O(1)/프레임으로 world_root에 지형·수면 셰이더 유니폼 전파
        root = getattr(self, "root", None)
        if root is not None:
            inv_len = 1.0 / max(1e-5, math.sqrt(look_x * look_x + look_y * look_y + look_z * look_z))
            sun_dir = (-look_x * inv_len, -look_y * inv_len, -look_z * inv_len)
            sun_col = (sun_mul, (244.0 / 255.0) * sun_mul, (224.0 / 255.0) * sun_mul)
            sky_amb = (amb[0] * 0.86, amb[1] * 0.90, min(1.0, amb[2] * 0.96))
            ground_amb = (amb[0] * 0.48 + 0.04, amb[1] * 0.44 + 0.03, amb[2] * 0.40 + 0.02)
            quality_high = getattr(self, "_quality", "high") == "high"
            cloud_strength = (1.0 if quality_high else 0.0) * max(0.0, min(1.0, intensity))
            update_world_shader_inputs(
                root,
                time_sec=play_sec_safe % SHADER_TIME_PERIOD,
                sun_dir=sun_dir,
                sun_color=sun_col,
                sky_ambient=sky_amb,
                ground_ambient=ground_amb,
                fog_color=sky,
                player_pos=(px, py, pz),
                fog_range=DEFAULT_RADIAL_FOG_RANGE,
                cloud_strength=cloud_strength,
                point_lights=shader_point_lights,
            )

    def _animate_world(self, sim: SimulationEngine) -> None:
        """구조물·작물·묘비·불티·바이옴 대기 입자·구름·하늘의 경량 프레임 애니메이션을 갱신한다."""
        play_sec = _safe_finite(sim.play_seconds, 0.0)
        anim_t = play_sec % SHADER_TIME_PERIOD
        last_t = getattr(self, "_last_play_t", None)
        if last_t is None or not math.isfinite(last_t):
            dt_anim = 1.0 / 30.0
        else:
            raw_dt = play_sec - last_t
            dt_anim = max(0.008, min(0.25, raw_dt)) if (math.isfinite(raw_dt) and raw_dt > 0.0) else (1.0 / 30.0)
        self._last_play_t = play_sec

        p = sim.player.pos
        px = max(-1e6, min(1e6, _safe_finite(p.x, 0.0)))
        py = max(-1e6, min(1e6, _safe_finite(p.y, 10.0)))
        pz = max(-1e6, min(1e6, _safe_finite(p.z, 0.0)))

        self._animate_structures(sim, anim_t, dt_anim)
        self._animate_crops(anim_t)
        self._animate_gravestones(anim_t)
        self._animate_embers(anim_t)
        self._animate_biome_motes(anim_t, px, py, pz)
        self._animate_clouds_and_sky(anim_t, px, py, pz)

    def _animate_structures(self, sim: SimulationEngine, anim_t: float, dt_anim: float) -> None:
        struct_anim = getattr(self, "_struct_anim", None)
        if not isinstance(struct_anim, dict) or not struct_anim:
            return
        door_angles = getattr(self, "_door_angles", None)
        turret_yaws = getattr(self, "_turret_yaws", None)
        raw_monsters = getattr(sim, "monsters", None)
        if isinstance(raw_monsters, (list, tuple)):
            monsters: list[object] | tuple[object, ...] = raw_monsters
        elif raw_monsters is None or isinstance(raw_monsters, (str, bytes, bytearray, dict)):
            monsters = ()
        else:
            try:
                monsters = tuple(raw_monsters)
            except TypeError:
                monsters = ()

        for sid, info in struct_anim.items():
            kind = info.get("kind")
            phase = float(info.get("phase", 0.0))

            if kind == "campfire":
                f_outer, f_mid, f_tip = info["flames"]
                halo = info["halo"]
                w1 = math.sin(anim_t * 10.5 + phase)
                w2 = math.cos(anim_t * 14.1 + phase * 1.7)
                w3 = math.sin(anim_t * 17.4 + phase * 2.3)
                f_outer.scale = (0.34 + 0.04 * w1, 0.46 + 0.09 * w2, 0.34 - 0.03 * w1)
                f_outer.position = (0.02 * w2, 0.34 + 0.03 * w1, 0.02 * w1)
                f_mid.scale = (0.24 + 0.03 * w2, 0.40 + 0.08 * w3, 0.24 + 0.03 * w1)
                f_mid.position = (0.03 + 0.025 * w1, 0.44 + 0.04 * w2, -0.02 + 0.025 * w3)
                f_tip.scale = (0.15 + 0.03 * w3, 0.30 + 0.08 * w1, 0.15 + 0.03 * w2)
                f_tip.position = (0.03 * w3, 0.58 + 0.05 * w2, 0.03 * w1)
                halo.scale = (0.54 + 0.06 * w1, 0.16, 0.54 + 0.06 * w2)

            elif kind == "torch":
                f_outer, f_inner = info["flames"]
                w1 = math.sin(anim_t * 11.4 + phase)
                w2 = math.cos(anim_t * 15.6 + phase * 1.5)
                f_outer.scale = (0.22 + 0.03 * w1, 0.25 + 0.06 * w2, 0.22 + 0.03 * w2)
                f_outer.position = (0.015 * w1, 0.82 + 0.02 * w2, 0.015 * w2)
                f_inner.scale = (0.13 + 0.02 * w2, 0.17 + 0.05 * w1, 0.13 + 0.02 * w1)
                f_inner.position = (0.012 * w2, 0.90 + 0.03 * w1, 0.012 * w1)

            elif kind == "furnace":
                hearth = info["hearth"]
                ember = info["ember"]
                pulse = 0.5 + 0.5 * math.sin(anim_t * 6.3 + phase)
                hearth.scale = (0.43 + 0.03 * pulse, 0.33 + 0.03 * pulse, 0.12)
                ember.scale = (0.24 + 0.05 * pulse, 0.15 + 0.04 * pulse, 0.14)

            elif kind == "cooking_pot":
                f_outer, f_inner = info["flames"]
                broth = info["broth"]
                bubble = info["bubble"]
                w1 = math.sin(anim_t * 10.2 + phase)
                w2 = math.cos(anim_t * 7.5 + phase)
                f_outer.scale = (0.44 + 0.04 * w1, 0.17 + 0.04 * w2, 0.44 + 0.04 * w2)
                f_inner.scale = (0.22 + 0.03 * w2, 0.13 + 0.04 * w1, 0.22 + 0.03 * w1)
                broth.position = (0.0, 0.74 + 0.018 * w2, 0.0)
                b_frac = (anim_t * 1.25 + phase * 0.2) % 1.0
                b_rad = 0.07 + 0.05 * math.sin(b_frac * math.pi)
                bubble.scale = (b_rad, b_rad * 0.7, b_rad)
                bubble.position = (0.12 * math.cos(phase + b_frac * 2.0), 0.79 + 0.08 * b_frac, 0.12 * math.sin(phase + b_frac * 2.0))

            elif kind == "crystal":
                crystal = info["crystal"]
                shaft = info["shaft"]
                base_y = float(info["base_y"])
                bob = 0.08 * math.sin(anim_t * 2.7 + phase)
                crystal.position = (0.0, base_y + bob, 0.0)
                crystal.rotation_y = (anim_t * 64.0 + phase * 42.0) % 360.0
                sh_pulse = 0.5 + 0.5 * math.sin(anim_t * 3.0 + phase)
                shaft.scale = (0.21 + 0.06 * sh_pulse, 1.50 + 0.22 * sh_pulse, 0.21 + 0.06 * sh_pulse)

            elif kind == "door":
                pivot = info["pivot"]
                target_rot = float(info["target_rot"])
                curr = door_angles.get(sid, target_rot) if isinstance(door_angles, dict) else target_rot
                step_alpha = min(1.0, dt_anim * 12.0)
                nxt = curr + (target_rot - curr) * step_alpha
                if abs(target_rot - nxt) < 0.25:
                    nxt = target_rot
                pivot.rotation_y = nxt
                if isinstance(door_angles, dict):
                    door_angles[sid] = nxt

            elif kind == "turret":
                head_pivot = info["head_pivot"]
                wx = float(info["wx"])
                wz = float(info["wz"])
                base_rot = float(info["base_rot"])
                best_d2 = 14.5 * 14.5
                target_local_yaw: float | None = None
                for mob in monsters:
                    if _safe_finite(getattr(mob, "hp", 0.0), 0.0) <= 0.0:
                        continue
                    mp = getattr(mob, "pos", None)
                    if mp is None:
                        continue
                    mx = _safe_finite(getattr(mp, "x", None), math.nan)
                    mz = _safe_finite(getattr(mp, "z", None), math.nan)
                    if not (math.isfinite(mx) and math.isfinite(mz)):
                        continue
                    dx = mx - wx
                    dz = mz - wz
                    d2 = dx * dx + dz * dz
                    if 1e-4 < d2 < best_d2:
                        best_d2 = d2
                        world_yaw = math.degrees(math.atan2(dx, dz))
                        target_local_yaw = world_yaw - base_rot
                if target_local_yaw is None:
                    target_local_yaw = 16.0 * math.sin(anim_t * 0.9 + phase)
                curr_yaw = turret_yaws.get(sid, 0.0) if isinstance(turret_yaws, dict) else 0.0
                delta = _shortest_angle_delta(curr_yaw, target_local_yaw)
                nxt_yaw = curr_yaw + delta * min(1.0, dt_anim * 9.0)
                head_pivot.rotation_y = nxt_yaw
                if isinstance(turret_yaws, dict):
                    turret_yaws[sid] = nxt_yaw

    def _animate_crops(self, anim_t: float) -> None:
        crop_stalks = getattr(self, "_crop_stalks", None)
        if not isinstance(crop_stalks, dict) or not crop_stalks:
            return
        for (cx, _cy, cz), stalks in crop_stalks.items():
            base_phase = cx * 0.72 + cz * 0.54
            for stalk, idx in stalks:
                sway = math.sin(anim_t * 2.1 + base_phase + idx * 0.65)
                stalk.rotation_z = sway * 5.2
                stalk.rotation_x = math.cos(anim_t * 1.65 + base_phase + idx * 0.45) * 3.4

    def _animate_gravestones(self, anim_t: float) -> None:
        grave_anim = getattr(self, "_grave_anim", None)
        if not isinstance(grave_anim, dict) or not grave_anim:
            return
        for info in grave_anim.values():
            beacon = info["beacon"]
            motes = info["motes"]
            phase = float(info["phase"])
            pulse = math.sin(anim_t * 3.0 + phase)
            w = 0.17 + 0.03 * (0.5 + 0.5 * pulse)
            h = 9.5 + 0.28 * pulse  # 항상 >= 9.2 >= 5.0 유지
            beacon.scale = (w, h, w)
            for idx, mote in enumerate(motes):
                ang = anim_t * 1.8 + phase + idx * math.pi
                rise = ((anim_t * 0.45 + idx * 0.5) % 1.0) * 2.4 + 0.8
                mote.position = (math.cos(ang) * 0.38, rise, math.sin(ang) * 0.38)

    def _animate_embers(self, anim_t: float) -> None:
        ember_pool = getattr(self, "_ember_pool", ())
        if not ember_pool:
            return
        is_high = getattr(self, "_quality", "high") == "high"
        budget = NUM_FIRE_EMBERS_HIGH if is_high else NUM_FIRE_EMBERS_MEDIUM
        flame_sources = [
            st for st in getattr(self, "_last_light_structs", ())
            if st.structure_type in _FLAME_STRUCTURES
        ]
        if not flame_sources:
            for ember in ember_pool:
                ember.enabled = False
            return
        n_src = len(flame_sources)
        for idx, ember in enumerate(ember_pool):
            if idx >= budget:
                ember.enabled = False
                continue
            st = flame_sources[idx % n_src]
            coords = _safe_struct_coords(st)
            if coords is None:
                ember.enabled = False
                continue
            sx, sy, sz = coords
            seed = idx * 0.37 + sx * 0.19 + sz * 0.23
            frac = (anim_t * 0.65 + seed) % 1.0
            swirl = anim_t * 2.8 + idx * 1.7
            rad = 0.08 + 0.16 * frac
            ex = sx + 0.5 + math.cos(swirl) * rad
            ey = sy + 0.42 + frac * 1.45
            ez = sz + 0.5 + math.sin(swirl) * rad
            sz = max(0.025, 0.075 * (1.0 - frac * 0.65))
            ember.enabled = True
            ember.position = (ex, ey, ez)
            ember.scale = (sz, sz, sz)
            ember.color = color.rgba32(253, 214 if frac < 0.45 else 146, 92, _clamp_byte(215.0 * (1.0 - frac * 0.72)))

    def _animate_biome_motes(self, anim_t: float, px: float, py: float, pz: float) -> None:
        mote_pool = getattr(self, "_mote_pool", ())
        if not mote_pool:
            return
        is_high = getattr(self, "_quality", "high") == "high"
        budget = MAX_AMBIENT_MOTES_HIGH if is_high else MAX_AMBIENT_MOTES_MEDIUM
        biome = getattr(self, "_last_biome", BiomeId.MEADOW_RIVER)
        intensity = _safe_finite(getattr(self, "_last_intensity", 1.0), 1.0)
        is_night = intensity < 0.62

        span_xz = 28.0
        half_xz = span_xz * 0.5
        span_y = 6.0

        for idx, item in enumerate(mote_pool):
            ent = item["ent"]
            if idx >= budget:
                ent.enabled = False
                continue
            ent.enabled = True
            ox = float(item["ox"])
            oy = float(item["oy"])
            oz = float(item["oz"])
            ph = float(item["phase"])
            spd = float(item["speed"])

            if biome == BiomeId.MEADOW_RIVER:
                if is_night:
                    # 야간 반딧불이: 부드러운 부유 비행 + 명멸
                    rx = ((ox + math.sin(anim_t * spd + ph) * 2.2) % span_xz) - half_xz
                    rz = ((oz + math.cos(anim_t * spd * 0.85 + ph) * 2.2) % span_xz) - half_xz
                    ry = 0.7 + ((oy + math.sin(anim_t * 1.8 + ph) * 0.85) % 4.2)
                    glow = 0.45 + 0.55 * (0.5 + 0.5 * math.sin(anim_t * 4.5 + ph * 2.0))
                    sz = 0.08 + 0.04 * glow
                    ent.scale = (sz, sz, sz)
                    ent.color = color.rgba32(196, 245, 98, _clamp_byte(225.0 * glow))
                else:
                    # 낮 초원 꽃가루: 온화한 바람 드리프트
                    rx = ((ox + anim_t * (0.55 * spd) + math.sin(anim_t + ph) * 0.6) % span_xz) - half_xz
                    rz = ((oz + anim_t * (0.28 * spd)) % span_xz) - half_xz
                    ry = 0.6 + ((oy + math.sin(anim_t * 1.2 + ph) * 0.45) % span_y)
                    ent.scale = (0.065, 0.065, 0.065)
                    ent.color = color.rgba32(254, 240, 138, 175)
                ent.rotation_y = (anim_t * 25.0 + ph * 40.0) % 360.0
                ent.rotation_z = 0.0

            elif biome == BiomeId.FOREST:
                # 숲 낙엽/나뭇잎: 흔들리며 하강
                rx = ((ox + anim_t * 0.42 + math.sin(anim_t * 1.8 + ph) * 1.1) % span_xz) - half_xz
                rz = ((oz + math.cos(anim_t * 1.4 + ph) * 0.9) % span_xz) - half_xz
                ry = 0.5 + ((oy - anim_t * (0.72 * spd)) % span_y)
                ent.scale = (0.11, 0.03, 0.08)
                ent.rotation_y = (anim_t * 58.0 + ph * 50.0) % 360.0
                ent.rotation_z = math.sin(anim_t * 3.0 + ph) * 32.0
                if idx % 3 == 0:
                    ent.color = color.rgba32(74, 222, 128, 200)
                elif idx % 3 == 1:
                    ent.color = color.rgba32(163, 230, 53, 195)
                else:
                    ent.color = color.rgba32(245, 158, 11, 195)

            elif biome == BiomeId.ROCK_SNOW_MOUNTAIN:
                # 설산 눈송이: 바람에 기울어 내리는 눈발
                rx = ((ox + anim_t * (0.95 * spd)) % span_xz) - half_xz
                rz = ((oz + anim_t * (0.45 * spd) + math.sin(anim_t * 2.1 + ph) * 0.35) % span_xz) - half_xz
                ry = 0.4 + ((oy - anim_t * (1.55 * spd)) % span_y)
                ent.scale = (0.08, 0.08, 0.08)
                ent.rotation_y = (anim_t * 35.0 + ph * 30.0) % 360.0
                ent.rotation_z = 12.0
                ent.color = color.rgba32(241, 245, 249, 215)

            else:
                # 고대 수정 지대: 위로 나선 상승하는 비전 입자
                ang = anim_t * 1.5 + ph
                rx = ((ox + math.cos(ang) * 0.85) % span_xz) - half_xz
                rz = ((oz + math.sin(ang) * 0.85) % span_xz) - half_xz
                ry = 0.5 + ((oy + anim_t * (0.68 * spd)) % span_y)
                pulse = 0.65 + 0.35 * math.sin(anim_t * 3.6 + ph)
                sz = 0.075 + 0.03 * pulse
                ent.scale = (sz, sz * 1.25, sz)
                ent.rotation_y = (anim_t * 72.0 + ph * 45.0) % 360.0
                ent.rotation_z = 0.0
                if idx % 2 == 0:
                    ent.color = color.rgba32(56, 224, 240, _clamp_byte(210.0 * pulse))
                else:
                    ent.color = color.rgba32(192, 132, 252, _clamp_byte(205.0 * pulse))

            ent.position = (px + rx, py + ry, pz + rz)

    def _animate_clouds_and_sky(
        self,
        anim_t: float,
        px: float,
        py: float,
        pz: float,
        cam_yaw: float | None = None,
    ) -> None:
        is_high = getattr(self, "_quality", "high") == "high"
        cloud_cap = NUM_CLOUD_CLUSTERS_HIGH if is_high else NUM_CLOUD_CLUSTERS_MEDIUM
        sky = getattr(self, "_last_sky", (0.494, 0.784, 0.949))
        intensity = _safe_finite(getattr(self, "_last_intensity", 1.0), 1.0)
        tod = _safe_finite(getattr(self, "_last_tod", 0.25), 0.25)

        yaw_deg = _safe_finite(cam_yaw if cam_yaw is not None else getattr(self, "cam_yaw", 45.0), 45.0)
        yaw_rad = math.radians(yaw_deg)
        fwd_x = math.sin(yaw_rad)
        fwd_z = math.cos(yaw_rad)
        rgt_x = math.cos(yaw_rad)
        rgt_z = -math.sin(yaw_rad)

        # 카메라 전방(+fwd) 원거리 하늘 띠(+28..+66)에 배치해 어떤 Q/E 각도에서도 카메라-플레이어 시야를 가리지 않음
        cloud_tint = _blend_rgb((0.96, 0.98, 1.0), sky, 0.38 if intensity >= 0.5 else 0.68)
        cr = _clamp_byte(cloud_tint[0] * 255.0)
        cg = _clamp_byte(cloud_tint[1] * 255.0)
        cb = _clamp_byte(cloud_tint[2] * 255.0)
        ca = _clamp_byte(62.0 + 36.0 * intensity)

        for idx, item in enumerate(getattr(self, "_cloud_nodes", ())):
            ent = item["ent"]
            if idx >= cloud_cap:
                ent.enabled = False
                continue
            ent.enabled = True
            drift_r = ((float(item["ox"]) + anim_t * float(item["speed"]) + 46.0) % 92.0) - 46.0
            fwd_off = float(item["oz"])
            ent.position = (
                px + rgt_x * drift_r + fwd_x * fwd_off,
                py + float(item["oy"]),
                pz + rgt_z * drift_r + fwd_z * fwd_off,
            )
            ent.rotation_y = yaw_deg
            ent.color = color.rgba32(cr, cg, cb, ca)

        # 태양·달 시각적 천체 표식 (카메라 전방 원거리 하늘 호)
        sun_angle = tod * math.tau
        sky_sun = getattr(self, "_sky_sun", None)
        if sky_sun is not None:
            sun_elev = math.sin(sun_angle)
            if sun_elev > -0.05:
                sky_sun.enabled = True
                sun_r = math.cos(sun_angle) * 44.0
                sky_sun.position = (
                    px + rgt_x * sun_r + fwd_x * 68.0,
                    py + 24.0 + max(0.0, sun_elev) * 14.0,
                    pz + rgt_z * sun_r + fwd_z * 68.0,
                )
            else:
                sky_sun.enabled = False

        sky_moon = getattr(self, "_sky_moon", None)
        if sky_moon is not None:
            moon_elev = -math.sin(sun_angle)
            if moon_elev > -0.05:
                sky_moon.enabled = True
                moon_r = -math.cos(sun_angle) * 44.0
                sky_moon.position = (
                    px + rgt_x * moon_r + fwd_x * 68.0,
                    py + 24.0 + max(0.0, moon_elev) * 14.0,
                    pz + rgt_z * moon_r + fwd_z * 68.0,
                )
            else:
                sky_moon.enabled = False

        # 황혼/야간 별빛 반짝임 (카메라 전방 원거리 반구)
        star_vis = max(0.0, min(1.0, (0.72 - intensity) / 0.42))
        for idx, (star, sx_off, sy_off, sz_off) in enumerate(getattr(self, "_sky_stars", ())):
            if star_vis <= 0.02:
                star.enabled = False
            else:
                star.enabled = True
                twinkle = 0.55 + 0.45 * math.sin(anim_t * (2.4 + (idx % 4) * 0.6) + idx * 1.9)
                sz = 0.22 + 0.14 * twinkle
                star.scale = (sz, sz, sz)
                star.position = (
                    px + rgt_x * sx_off + fwd_x * sz_off,
                    py + sy_off,
                    pz + rgt_z * sx_off + fwd_z * sz_off,
                )
                star.color = color.rgba32(236, 246, 255, _clamp_byte(225.0 * star_vis * twinkle))
