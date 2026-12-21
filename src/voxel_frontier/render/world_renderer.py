"""Ursina 청크 메시·물 레이어·복셀 구조물·묘비·낮/밤 조명 렌더러.

Spec: spec.md §7, designs.md §1, ADR-003
"""

from __future__ import annotations

import math
from pathlib import Path

from ursina import AmbientLight, DirectionalLight, Entity, Mesh, PointLight, Texture, Vec3 as UVec3, color, destroy, scene, window

from voxel_frontier.core.math_utils import floor_div_mod
from voxel_frontier.core.types import CHUNK_SIZE, StructureInstance
from voxel_frontier.data.catalog import STRUCTURES
from voxel_frontier.game.day_night import compute_ambient_rgb
from voxel_frontier.game.entities import GravestoneEntity
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.mesher import ChunkMeshData, build_chunk_mesh


MAX_REBUILDS_PER_FRAME = 2
MAX_POINT_LIGHTS = 6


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
    def __init__(self, atlas_path: Path) -> None:
        self.atlas = Texture(str(atlas_path))
        try:
            self.atlas.filtering = None  # 선명한 픽셀 아트 필터링
        except Exception:  # noqa: BLE001
            pass

        self.root = Entity(name="world_root")
        self.chunk_nodes: dict[tuple[int, int], tuple[Entity, Entity | None]] = {}
        self.struct_nodes: dict[str, tuple[Entity, tuple[int, int, int, bool]]] = {}
        self.crop_nodes: dict[tuple[int, int, int], tuple[Entity, int]] = {}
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
        for solid_ent, water_ent in self.chunk_nodes.values():
            destroy(solid_ent)
            if water_ent is not None:
                destroy(water_ent)
        self.chunk_nodes.clear()
        for ent, _ in self.struct_nodes.values():
            destroy(ent)
        self.struct_nodes.clear()
        for ent, _ in self.crop_nodes.values():
            destroy(ent)
        self.crop_nodes.clear()
        for ent in self.grave_nodes.values():
            destroy(ent)
        self.grave_nodes.clear()
        for pl in self.light_pool:
            pl.enabled = False

    def rebuild_chunk_now(self, sim: SimulationEngine, coord: tuple[int, int]) -> None:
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
        ccx, _ = floor_div_mod(int(round(p.x)), CHUNK_SIZE)
        ccz, _ = floor_div_mod(int(round(p.z)), CHUNK_SIZE)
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
        self._sync_crops(sim.crops)
        self._sync_gravestones(sim.gravestones)

        # 5) 낮/밤 하늘 및 가까운 횃불/모닥불 조명
        self._sync_lighting(sim)

    def _sync_crops(self, crops) -> None:
        active = set(crops.keys())
        for key in list(self.crop_nodes.keys()):
            if key not in active:
                destroy(self.crop_nodes.pop(key)[0])
        stage_specs = (
            (0.22, "#84CC16"),
            (0.42, "#65A30D"),
            (0.66, "#A3E635"),
            (0.86, "#FACC15"),
        )
        for key, crop in crops.items():
            existing = self.crop_nodes.get(key)
            if existing is not None and existing[1] == crop.stage:
                continue
            if existing is not None:
                destroy(existing[0])
            h, col_hex = stage_specs[min(3, max(0, crop.stage))]
            root = Entity(parent=self.root, position=(crop.x + 0.5, crop.y, crop.z + 0.5))
            c = color.hex(col_hex)
            for ox, oz in ((-0.20, -0.20), (0.20, -0.20), (-0.20, 0.20), (0.20, 0.20)):
                Entity(parent=root, model="cube", color=c, scale=(0.18, h, 0.18), position=(ox, h * 0.5, oz))
            self.crop_nodes[key] = (root, crop.stage)

    def _sync_structures(self, structures: dict[tuple[int, int, int], StructureInstance]) -> None:
        active_ids = {st.struct_id for st in structures.values()}
        for sid in list(self.struct_nodes.keys()):
            if sid not in active_ids:
                destroy(self.struct_nodes.pop(sid)[0])

        for st in structures.values():
            sig = (st.x, st.y, st.z, st.is_open)
            existing = self.struct_nodes.get(st.struct_id)
            if existing is not None and existing[1] == sig:
                continue
            if existing is not None:
                destroy(existing[0])
            ent = self._build_structure_entity(st)
            self.struct_nodes[st.struct_id] = (ent, sig)

    def _build_structure_entity(self, st: StructureInstance) -> Entity:
        root = Entity(parent=self.root, position=(st.x + 0.5, st.y, st.z + 0.5), rotation_y=st.rotation * 90)
        t = st.structure_type
        if t == "campfire":
            Entity(parent=root, model="cube", color=color.hex("#5C4033"), scale=(0.75, 0.16, 0.18), position=(0, 0.10, 0), rotation_y=25)
            Entity(parent=root, model="cube", color=color.hex("#5C4033"), scale=(0.75, 0.16, 0.18), position=(0, 0.10, 0), rotation_y=-25)
            Entity(parent=root, model="cube", color=color.hex("#F97316"), scale=(0.34, 0.48, 0.34), position=(0, 0.34, 0), unlit=True)
            Entity(parent=root, model="cube", color=color.hex("#FDE047"), scale=(0.18, 0.32, 0.18), position=(0, 0.54, 0), unlit=True)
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
            Entity(parent=root, model="cube", color=color.hex("#A88255"), scale=(0.8, 0.8, 0.8), position=(0, 0.4, 0))
        return root

    def _sync_gravestones(self, gravestones: list[GravestoneEntity]) -> None:
        active = {g.stone_id for g in gravestones}
        for gid in list(self.grave_nodes.keys()):
            if gid not in active:
                destroy(self.grave_nodes.pop(gid))
        for g in gravestones:
            if g.stone_id not in self.grave_nodes:
                root = Entity(parent=self.root, position=(g.pos.x, g.pos.y, g.pos.z))
                Entity(parent=root, model="cube", color=color.hex("#64748B"), scale=(0.56, 0.88, 0.22), position=(0, 0.44, 0))
                Entity(parent=root, model="cube", color=color.hex("#475569"), scale=(0.74, 0.16, 0.42), position=(0, 0.08, 0))
                self.grave_nodes[g.stone_id] = root

    def _sync_lighting(self, sim: SimulationEngine) -> None:
        r, g, b, intensity = compute_ambient_rgb(sim.clock.time_of_day)
        bg = color.rgb32(int(r * 255), int(g * 255), int(b * 255))
        window.color = bg
        scene.fog_color = bg

        sun_angle = sim.clock.time_of_day * math.tau
        self.sun.look_at(UVec3(math.cos(sun_angle), -max(0.35, 1.4 * abs(math.sin(sun_angle * 0.5)) + 0.35), math.sin(sun_angle)))

        sun_mul = 0.25 + 0.75 * intensity
        self.sun.color = color.rgb32(int(255 * sun_mul), int(244 * sun_mul), int(224 * sun_mul))
        amb_base = 0.42 + 0.38 * intensity
        self.ambient.color = color.rgb32(
            int(255 * amb_base * (0.85 if intensity < 0.5 else 1.0)),
            int(255 * amb_base * (0.90 if intensity < 0.5 else 1.0)),
            int(255 * min(1.0, amb_base * (1.15 if intensity < 0.5 else 1.0))),
        )

        # 플레이어 근처 광원 구조물 최대 6개 활성화 (미세 플리커)
        p = sim.player.pos
        light_structs: list[tuple[float, StructureInstance]] = []
        for st in sim.structures.values():
            sdef = STRUCTURES.get(st.structure_type)
            if sdef and sdef.light_radius > 0.0:
                d = math.hypot(st.x + 0.5 - p.x, st.z + 0.5 - p.z)
                if d < 28.0:
                    light_structs.append((d, st))
        light_structs.sort(key=lambda pair: pair[0])

        flicker = 0.90 + 0.10 * math.sin(sim.play_seconds * 9.5)
        for i, pl in enumerate(self.light_pool):
            if i < len(light_structs):
                st = light_structs[i][1]
                sdef = STRUCTURES[st.structure_type]
                pl.enabled = True
                pl.position = (st.x + 0.5, st.y + 1.1, st.z + 0.5)
                fm = flicker if st.structure_type in ("campfire", "torch", "furnace", "cooking_pot") else 1.0
                pl.color = color.rgba32(
                    int(min(255, sdef.light_color[0] * 255 * fm)),
                    int(min(255, sdef.light_color[1] * 255 * fm)),
                    int(min(255, sdef.light_color[2] * 255 * fm)),
                    255,
                )
            else:
                pl.enabled = False
