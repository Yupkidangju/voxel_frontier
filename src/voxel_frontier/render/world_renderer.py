"""Ursina 청크 메시·물 레이어·복셀 구조물·제단·묘비 신호기·바이옴/레이드/보스 조명 렌더러.

Spec: spec.md §7, designs.md §1, ADR-003
"""

from __future__ import annotations

import math
from pathlib import Path

from panda3d.core import Filename
from ursina import AmbientLight, DirectionalLight, Entity, Mesh, PointLight, Texture, Vec3 as UVec3, color, destroy, scene, window

from voxel_frontier.core.math_utils import floor_div_mod
from voxel_frontier.core.types import BiomeId, CHUNK_SIZE, StructureInstance
from voxel_frontier.data.catalog import BIOMES, STRUCTURES
from voxel_frontier.game.day_night import compute_ambient_rgb
from voxel_frontier.game.entities import GravestoneEntity
from voxel_frontier.game.lifestyle import is_crop_hydrated
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.mesher import ChunkMeshData, build_chunk_mesh


MAX_REBUILDS_PER_FRAME = 2
MAX_POINT_LIGHTS = 6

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
    if isinstance(v, bool):
        return 0
    try:
        fv = float(v)
    except (TypeError, ValueError, OverflowError):
        return 0
    if not math.isfinite(fv):
        return 0
    return int(max(0, min(255, round(fv))))


def _safe_finite(v: object, fallback: float) -> float:
    if isinstance(v, bool):
        return fallback
    try:
        fv = float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return fallback
    if not math.isfinite(fv):
        return fallback
    return fv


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
    try:
        return Texture(resolved)
    except (AttributeError, OSError, ValueError) as exc:
        raise RuntimeError(f"아틀라스 텍스처 로드 실패: {resolved}") from exc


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


class VoxelWorldRenderer:
    """복셀 청크 메시, 구조물, 작물 수분 상태, 묘비 신호기, 대기 조명을 동기화한다."""

    def __init__(self, atlas_path: Path) -> None:
        self.atlas = _load_atlas_texture(atlas_path)
        try:
            self.atlas.filtering = None  # 선명한 픽셀 아트 필터링
        except Exception:  # noqa: BLE001
            pass

        self.root = Entity(name="world_root")
        self.chunk_nodes: dict[tuple[int, int], tuple[Entity, Entity | None]] = {}
        self.struct_nodes: dict[str, tuple[Entity, tuple[str, int, int, int, int, bool, bool]]] = {}
        self.crop_nodes: dict[tuple[int, int, int], tuple[Entity, int, bool]] = {}
        self.grave_nodes: dict[str, Entity] = {}

        # 조명: 태양광 + 환경광 + 가까운 광원 풀
        self.sun = DirectionalLight(shadows=False)
        self.sun.look_at(UVec3(1.0, -1.6, 0.8))
        self.sun.color = color.rgb32(255, 248, 232)
        self.ambient = AmbientLight(color=color.rgba32(165, 178, 200, 255))

        self.light_pool: list[PointLight] = []
        for _ in range(MAX_POINT_LIGHTS):
            pl = PointLight(color=color.rgba32(255, 185, 95, 255))
            pl.enabled = False
            self.light_pool.append(pl)

        # 안개 (원거리 경계만 은은하게 처리하고 중앙 색감 선명 유지)
        scene.fog_density = 0.0022
        scene.fog_color = color.rgb32(126, 200, 242)

    def clear(self) -> None:
        """현재 월드 렌더 노드와 동적 광원 풀을 모두 정리한다."""
        for solid_ent, water_ent in self.chunk_nodes.values():
            destroy(solid_ent)
            if water_ent is not None:
                destroy(water_ent)
        self.chunk_nodes.clear()
        for ent, _ in self.struct_nodes.values():
            destroy(ent)
        self.struct_nodes.clear()
        for ent, _, _ in self.crop_nodes.values():
            destroy(ent)
        self.crop_nodes.clear()
        for ent in self.grave_nodes.values():
            destroy(ent)
        self.grave_nodes.clear()
        for pl in self.light_pool:
            pl.enabled = False
        # 레이드/보스/바이옴 틴트가 타이틀 화면으로 잔류하지 않도록 기본 조명으로 복구한다
        self.sun.color = color.rgb32(255, 248, 232)
        self.ambient.color = color.rgba32(165, 178, 200, 255)
        default_bg = color.rgb32(126, 200, 242)
        scene.fog_color = default_bg
        window.color = default_bg

    def rebuild_chunk_now(self, sim: SimulationEngine, coord: tuple[int, int]) -> None:
        """지정한 청크 좌표의 고체/물 메시를 즉시 재구축한다."""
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
            double_sided=True,  # 카메라 회전/반사 환경에서도 면 누락 방지
        )

        water_ent: Entity | None = None
        water_mesh = _to_ursina_mesh(buffers.water)
        if water_mesh is not None:
            water_ent = Entity(
                parent=self.root,
                model=water_mesh,
                texture=self.atlas,
                position=(cx * CHUNK_SIZE, 0, cz * CHUNK_SIZE),
                double_sided=True,
                color=color.rgba32(255, 255, 255, 195),
            )
            water_ent.setTransparency(True)

        self.chunk_nodes[coord] = (solid_ent, water_ent)

    def sync(self, sim: SimulationEngine, initial_burst: bool = False) -> None:
        """청크 메시, 구조물, 작물, 묘비, 대기 조명을 시뮬레이션 상태와 동기화한다."""
        world = sim.world
        p = sim.player.pos

        # 1) 언로드된 청크 제거
        for coord in list(self.chunk_nodes.keys()):
            if coord not in world.chunks:
                solid_ent, water_ent = self.chunk_nodes.pop(coord)
                destroy(solid_ent)
                if water_ent is not None:
                    destroy(water_ent)

        # 2) 플레이어가 직접 수정한 청크는 즉시 동기 리빌드
        for pri in sim.consume_priority_chunks():
            if pri in world.chunks:
                self.rebuild_chunk_now(sim, pri)

        # 3) 나머지 dirty/미생성 청크는 거리순 예산 내 리빌드
        px = _safe_finite(p.x, 0.0)
        pz = _safe_finite(p.z, 0.0)
        ccx, _ = floor_div_mod(int(round(px)), CHUNK_SIZE)
        ccz, _ = floor_div_mod(int(round(pz)), CHUNK_SIZE)
        pending = [
            coord for coord, ch in world.chunks.items()
            if ch.dirty or coord not in self.chunk_nodes
        ]
        pending.sort(key=lambda c: (c[0] - ccx) ** 2 + (c[1] - ccz) ** 2)
        budget = len(pending) if initial_burst else MAX_REBUILDS_PER_FRAME
        for coord in pending[:budget]:
            self.rebuild_chunk_now(sim, coord)

        # 4) 구조물·작물 및 묘비 동기화
        self._sync_structures(sim.structures)
        self._sync_crops(sim.crops, sim=sim)
        self._sync_gravestones(sim.gravestones)

        # 5) 낮/밤/바이옴/레이드/보스 하늘 및 가까운 광원 조명
        self._sync_lighting(sim)

    def _sync_crops(self, crops, sim: SimulationEngine | None = None) -> None:
        """작물 성장 단계와 수분 공급 여부에 따라 색조와 밑면 습기 표시를 갱신한다."""
        active = set(crops.keys())
        for key in list(self.crop_nodes.keys()):
            if key not in active:
                destroy(self.crop_nodes.pop(key)[0])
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
        for key, crop in crops.items():
            hydrated = is_crop_hydrated(sim, crop.x, crop.y, crop.z) if sim is not None else False
            existing = self.crop_nodes.get(key)
            if existing is not None and existing[1] == crop.stage and existing[2] == hydrated:
                continue
            if existing is not None:
                destroy(existing[0])
            specs = wet_specs if hydrated else dry_specs
            h, col_hex = specs[min(3, max(0, crop.stage))]
            root = Entity(parent=self.root, position=(crop.x + 0.5, crop.y, crop.z + 0.5))
            if hydrated:
                Entity(parent=root, model="cube", color=color.hex("#3B2618"), scale=(0.86, 0.05, 0.86), position=(0, 0.025, 0))
            c = color.hex(col_hex)
            for ox, oz in ((-0.20, -0.20), (0.20, -0.20), (-0.20, 0.20), (0.20, 0.20)):
                Entity(parent=root, model="cube", color=c, scale=(0.18, h, 0.18), position=(ox, h * 0.5, oz))
            self.crop_nodes[key] = (root, crop.stage, hydrated)

    def _sync_structures(self, structures: dict[tuple[int, int, int], StructureInstance]) -> None:
        """구조물 위치·회전·개폐·점화·종류 시그니처 기반으로 엔티티를 재구축한다."""
        active_ids = {st.struct_id for st in structures.values()}
        for sid in list(self.struct_nodes.keys()):
            if sid not in active_ids:
                destroy(self.struct_nodes.pop(sid)[0])

        for st in structures.values():
            sig = (st.structure_type, st.x, st.y, st.z, st.rotation, st.is_open, st.activated)
            existing = self.struct_nodes.get(st.struct_id)
            if existing is not None and existing[1] == sig:
                continue
            if existing is not None:
                destroy(existing[0])
            ent = self._build_structure_entity(st)
            self.struct_nodes[st.struct_id] = (ent, sig)

    def _build_structure_entity(self, st: StructureInstance) -> Entity:
        """구조물 종류별 복셀 지오메트리를 생성한다."""
        root = Entity(parent=self.root, position=(st.x + 0.5, st.y, st.z + 0.5), rotation_y=st.rotation * 90)
        t = st.structure_type
        if t == "campfire":
            log_col = color.hex("#5C4033") if st.activated else color.hex("#3E2D24")
            Entity(parent=root, model="cube", color=log_col, scale=(0.75, 0.16, 0.18), position=(0, 0.10, 0), rotation_y=25)
            Entity(parent=root, model="cube", color=log_col, scale=(0.75, 0.16, 0.18), position=(0, 0.10, 0), rotation_y=-25)
            if st.activated:
                Entity(parent=root, model="cube", color=color.hex("#F97316"), scale=(0.34, 0.48, 0.34), position=(0, 0.34, 0), unlit=True)
                Entity(parent=root, model="cube", color=color.hex("#FDE047"), scale=(0.18, 0.32, 0.18), position=(0, 0.54, 0), unlit=True)
            else:
                # 미점화 상태에서는 어두운 숯더미만 남겨 점화 상태와 시각 대비를 분명히 한다
                Entity(parent=root, model="cube", color=color.hex("#44403C"), scale=(0.24, 0.08, 0.24), position=(0, 0.14, 0))
        elif t == "forest_pedestal":
            # 제단은 activated 와 무관하게 상시 가호를 발산하므로 항상 선명하게 표시한다
            Entity(parent=root, model="cube", color=color.hex("#14532D"), scale=(0.90, 0.32, 0.90), position=(0, 0.16, 0))
            Entity(parent=root, model="cube", color=color.hex("#16A34A"), scale=(0.62, 0.72, 0.62), position=(0, 0.68, 0))
            Entity(parent=root, model="cube", color=color.hex("#4ADE80"), scale=(0.36, 0.46, 0.36), position=(0, 1.32, 0), rotation_y=45, unlit=True)
            Entity(parent=root, model="cube", color=color.hex("#86EFAC"), scale=(0.56, 0.10, 0.56), position=(0, 1.06, 0))
        elif t == "mountain_pedestal":
            Entity(parent=root, model="cube", color=color.hex("#334155"), scale=(0.92, 0.34, 0.92), position=(0, 0.17, 0))
            Entity(parent=root, model="cube", color=color.hex("#64748B"), scale=(0.64, 0.78, 0.64), position=(0, 0.73, 0))
            Entity(parent=root, model="cube", color=color.hex("#E2E8F0"), scale=(0.38, 0.48, 0.38), position=(0, 1.38, 0), rotation_y=45, unlit=True)
            Entity(parent=root, model="cube", color=color.hex("#CBD5E1"), scale=(0.58, 0.10, 0.58), position=(0, 1.12, 0))
        elif t == "crystal_pedestal":
            Entity(parent=root, model="cube", color=color.hex("#3B0764"), scale=(0.90, 0.32, 0.90), position=(0, 0.16, 0))
            Entity(parent=root, model="cube", color=color.hex("#8B5CF6"), scale=(0.58, 0.76, 0.58), position=(0, 0.70, 0))
            Entity(parent=root, model="cube", color=color.hex("#38E0F0"), scale=(0.32, 0.56, 0.32), position=(0, 1.42, 0), rotation_y=45, unlit=True)
            Entity(parent=root, model="cube", color=color.hex("#C084FC"), scale=(0.54, 0.10, 0.54), position=(0, 1.10, 0))
        elif t == "workbench":
            Entity(parent=root, model="cube", color=color.hex("#B47B44"), scale=(0.94, 0.30, 0.84), position=(0, 0.72, 0))
            for lx, lz in ((-0.34, -0.30), (0.34, -0.30), (-0.34, 0.30), (0.34, 0.30)):
                Entity(parent=root, model="cube", color=color.hex("#7A4F2B"), scale=(0.16, 0.62, 0.16), position=(lx, 0.31, lz))
            Entity(parent=root, model="cube", color=color.hex("#9CA3AF"), scale=(0.24, 0.08, 0.24), position=(0.2, 0.90, 0.1))
        elif t == "furnace":
            Entity(parent=root, model="cube", color=color.hex("#6B7280"), scale=(0.94, 0.94, 0.94), position=(0, 0.47, 0))
            Entity(parent=root, model="cube", color=color.hex("#F97316"), scale=(0.44, 0.34, 0.12), position=(0, 0.32, 0.44), unlit=True)
        elif t == "cooking_pot":
            Entity(parent=root, model="cube", color=color.hex("#374151"), scale=(0.76, 0.52, 0.76), position=(0, 0.46, 0))
            Entity(parent=root, model="cube", color=color.hex("#EA580C"), scale=(0.56, 0.14, 0.56), position=(0, 0.74, 0), unlit=True)
            Entity(parent=root, model="cube", color=color.hex("#F97316"), scale=(0.46, 0.18, 0.46), position=(0, 0.10, 0), unlit=True)
        elif t == "alchemy_bench":
            Entity(parent=root, model="cube", color=color.hex("#6D28D9"), scale=(0.92, 0.28, 0.78), position=(0, 0.68, 0))
            for lx, lz in ((-0.32, -0.26), (0.32, -0.26), (-0.32, 0.26), (0.32, 0.26)):
                Entity(parent=root, model="cube", color=color.hex("#4C1D95"), scale=(0.14, 0.58, 0.14), position=(lx, 0.29, lz))
            Entity(parent=root, model="cube", color=color.hex("#38E0F0"), scale=(0.18, 0.28, 0.18), position=(-0.2, 0.94, 0.05), unlit=True)
            Entity(parent=root, model="cube", color=color.hex("#F43F5E"), scale=(0.18, 0.24, 0.18), position=(0.2, 0.92, -0.05), unlit=True)
        elif t == "farmland_plot":
            Entity(parent=root, model="cube", color=color.hex("#6D4424"), scale=(0.96, 0.24, 0.96), position=(0, 0.12, 0))
            Entity(parent=root, model="cube", color=color.hex("#8A603E"), scale=(0.84, 0.08, 0.20), position=(0, 0.26, -0.24))
            Entity(parent=root, model="cube", color=color.hex("#8A603E"), scale=(0.84, 0.08, 0.20), position=(0, 0.26, 0.24))
        elif t == "spike_trap":
            Entity(parent=root, model="cube", color=color.hex("#475569"), scale=(0.92, 0.10, 0.92), position=(0, 0.05, 0))
            for ox, oz in ((-0.26, -0.26), (0.26, -0.26), (0, 0), (-0.26, 0.26), (0.26, 0.26)):
                Entity(parent=root, model="cube", color=color.hex("#E2E8F0"), scale=(0.12, 0.34, 0.12), position=(ox, 0.22, oz))
        elif t == "slow_trap":
            Entity(parent=root, model="cube", color=color.hex("#15803D"), scale=(0.94, 0.10, 0.94), position=(0, 0.05, 0))
            Entity(parent=root, model="cube", color=color.hex("#4ADE80"), scale=(0.68, 0.08, 0.68), position=(0, 0.12, 0))
        elif t == "rail_track":
            Entity(parent=root, model="cube", color=color.hex("#78350F"), scale=(0.88, 0.06, 0.16), position=(0, 0.03, -0.26))
            Entity(parent=root, model="cube", color=color.hex("#78350F"), scale=(0.88, 0.06, 0.16), position=(0, 0.03, 0.26))
            Entity(parent=root, model="cube", color=color.hex("#94A3B8"), scale=(0.10, 0.10, 0.98), position=(-0.28, 0.08, 0))
            Entity(parent=root, model="cube", color=color.hex("#94A3B8"), scale=(0.10, 0.10, 0.98), position=(0.28, 0.08, 0))
        elif t == "waypoint_obelisk":
            Entity(parent=root, model="cube", color=color.hex("#334155"), scale=(0.88, 0.28, 0.88), position=(0, 0.14, 0))
            Entity(parent=root, model="cube", color=color.hex("#475569"), scale=(0.48, 1.55, 0.48), position=(0, 1.02, 0))
            Entity(parent=root, model="cube", color=color.hex("#38E0F0"), scale=(0.34, 0.46, 0.34), position=(0, 2.02, 0), unlit=True)
        elif t == "chest":
            Entity(parent=root, model="cube", color=color.hex("#A46B30"), scale=(0.82, 0.58, 0.62), position=(0, 0.29, 0))
            Entity(parent=root, model="cube", color=color.hex("#E6B84C"), scale=(0.16, 0.18, 0.08), position=(0, 0.38, 0.32))
        elif t == "torch":
            Entity(parent=root, model="cube", color=color.hex("#7A4F2B"), scale=(0.14, 0.78, 0.14), position=(0, 0.39, 0))
            Entity(parent=root, model="cube", color=color.hex("#FBBF24"), scale=(0.24, 0.24, 0.24), position=(0, 0.82, 0), unlit=True)
        elif t in ("wood_wall", "stone_wall"):
            c = "#9C6639" if t == "wood_wall" else "#848B96"
            Entity(parent=root, model="cube", color=color.hex(c), scale=(0.98, 1.35, 0.44), position=(0, 0.675, 0))
        elif t == "wood_door":
            hinge_rot = 85 if st.is_open else 0
            door_pivot = Entity(parent=root, position=(-0.44, 0, 0), rotation_y=hinge_rot)
            Entity(parent=door_pivot, model="cube", color=color.hex("#B07D4F"), scale=(0.88, 1.35, 0.18), position=(0.44, 0.675, 0))
        elif t == "wood_stairs":
            Entity(parent=root, model="cube", color=color.hex("#C49A6C"), scale=(0.96, 0.34, 0.96), position=(0, 0.17, 0))
            Entity(parent=root, model="cube", color=color.hex("#B08858"), scale=(0.96, 0.34, 0.64), position=(0, 0.50, -0.16))
            Entity(parent=root, model="cube", color=color.hex("#A07648"), scale=(0.96, 0.34, 0.32), position=(0, 0.83, -0.32))
        elif t == "arrow_turret":
            Entity(parent=root, model="cube", color=color.hex("#64748B"), scale=(0.82, 0.72, 0.82), position=(0, 0.36, 0))
            Entity(parent=root, model="cube", color=color.hex("#38BDF8"), scale=(0.56, 0.38, 0.56), position=(0, 0.92, 0))
            Entity(parent=root, model="cube", color=color.hex("#1E293B"), scale=(0.16, 0.16, 0.72), position=(0, 0.94, 0.38))
        else:
            sdef = STRUCTURES.get(t)
            fallback_hex = sdef.color_hex if sdef is not None else "#A88255"
            Entity(parent=root, model="cube", color=color.hex(fallback_hex), scale=(0.8, 0.8, 0.8), position=(0, 0.4, 0))
        return root

    def _sync_gravestones(self, gravestones: list[GravestoneEntity]) -> None:
        """묘비 석재와 원거리에서도 식별 가능한 반투명 수직 빛기둥 신호기를 동기화한다."""
        active = {g.stone_id for g in gravestones}
        for gid in list(self.grave_nodes.keys()):
            if gid not in active:
                destroy(self.grave_nodes.pop(gid))
        for g in gravestones:
            if g.stone_id not in self.grave_nodes:
                root = Entity(parent=self.root, position=(g.pos.x, g.pos.y, g.pos.z))
                Entity(parent=root, model="cube", color=color.hex("#64748B"), scale=(0.56, 0.88, 0.22), position=(0, 0.44, 0))
                Entity(parent=root, model="cube", color=color.hex("#475569"), scale=(0.74, 0.16, 0.42), position=(0, 0.08, 0))
                Entity(parent=root, model="cube", color=color.hex("#67E8F9"), scale=(0.24, 0.12, 0.24), position=(0, 0.94, 0), unlit=True)
                beacon = Entity(
                    parent=root,
                    model="cube",
                    color=color.rgba32(56, 224, 240, 88),
                    scale=(0.18, 9.5, 0.18),
                    position=(0, 4.85, 0),
                    unlit=True,
                )
                beacon.setTransparency(True)
                self.grave_nodes[g.stone_id] = root

    def _sync_lighting(self, sim: SimulationEngine) -> None:
        """낮/밤 기본 조명에 바이옴·야간 레이드·보스(2페이즈 포함) 틴트와 개별 위상 플리커를 적용한다."""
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
        self.sun.look_at(UVec3(math.cos(sun_angle), -max(0.35, 1.4 * abs(math.sin(sun_angle * 0.5)) + 0.35), math.sin(sun_angle)))

        sun_mul = 0.25 + 0.75 * intensity
        self.sun.color = color.rgb32(_clamp_byte(255.0 * sun_mul), _clamp_byte(244.0 * sun_mul), _clamp_byte(224.0 * sun_mul))
        self.ambient.color = color.rgb32(_clamp_byte(amb[0] * 255.0), _clamp_byte(amb[1] * 255.0), _clamp_byte(amb[2] * 255.0))

        # 플레이어 근처 활성 광원 구조물 최대 6개 활성화 (미점화 모닥불 제외, 좌표 기반 위상 오프셋)
        px = _safe_finite(p.x, 0.0)
        pz = _safe_finite(p.z, 0.0)
        light_structs: list[tuple[float, StructureInstance]] = []
        for st in sim.structures.values():
            if st.structure_type == "campfire" and not st.activated:
                continue
            sdef = STRUCTURES.get(st.structure_type)
            if sdef and sdef.light_radius > 0.0:
                d = math.hypot(st.x + 0.5 - px, st.z + 0.5 - pz)
                if d < 28.0:
                    light_structs.append((d, st))
        light_structs.sort(key=lambda pair: pair[0])

        # 9.5·3.0 모두 4π(2τ) 주기에 정확히 정렬되어 장시간/초대형 유한 값에서도 위상이 유지된다
        play_t = _safe_finite(sim.play_seconds, 0.0) % (2.0 * math.tau)
        for i, pl in enumerate(self.light_pool):
            if i < len(light_structs):
                st = light_structs[i][1]
                sdef = STRUCTURES[st.structure_type]
                pl.enabled = True
                pl.position = (st.x + 0.5, st.y + 1.1, st.z + 0.5)
                phase = st.x * 1.73 + st.z * 2.31 + st.y * 0.91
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
            else:
                pl.enabled = False
