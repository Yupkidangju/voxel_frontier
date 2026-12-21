"""노출면 컬링 + 4단계 코너 AO + 물 레이어 메시 버퍼 빌더.

Spec: DESIGN_DECISIONS.md ADR-003
Invariant: Ursina/Panda3D 를 import 하지 않고 순수 파이썬 리스트/튜플 버퍼를 반환한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from voxel_frontier.core.types import BlockId, CHUNK_SIZE, WORLD_HEIGHT
from voxel_frontier.data.catalog import BLOCKS
from voxel_frontier.world.chunk import WorldMap


AO_CURVE = (0.54, 0.68, 0.84, 1.0)
ATLAS_GRID = 4
UV_EPS = 0.002


@dataclass(slots=True)
class ChunkMeshData:
    vertices: list[tuple[float, float, float]] = field(default_factory=list)
    triangles: list[tuple[int, int, int]] = field(default_factory=list)
    normals: list[tuple[float, float, float]] = field(default_factory=list)
    uvs: list[tuple[float, float]] = field(default_factory=list)
    colors: list[tuple[float, float, float, float]] = field(default_factory=list)


@dataclass(slots=True)
class ChunkRenderBuffers:
    solid: ChunkMeshData
    water: ChunkMeshData


# 각 면의 (방향 법선, 4개 정점 오프셋, 면 종류, 기본 명암, AO 탄젠트 축 A/B)
# 오른손 좌표계(Y-up)에서 바깥쪽을 바라보았을 때 반시계(CCW) 와인딩으로 구성.
_FACES = (
    # +Y (위)
    ((0, 1, 0), ((0, 1, 1), (1, 1, 1), (1, 1, 0), (0, 1, 0)), "top", 1.00, (1, 0, 0), (0, 0, 1)),
    # -Y (아래)
    ((0, -1, 0), ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)), "bottom", 0.56, (1, 0, 0), (0, 0, 1)),
    # +X (동)
    ((1, 0, 0), ((1, 0, 1), (1, 0, 0), (1, 1, 0), (1, 1, 1)), "side", 0.86, (0, 1, 0), (0, 0, 1)),
    # -X (서)
    ((-1, 0, 0), ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0)), "side", 0.74, (0, 1, 0), (0, 0, 1)),
    # +Z (북)
    ((0, 0, 1), ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)), "side", 0.90, (1, 0, 0), (0, 1, 0)),
    # -Z (남)
    ((0, 0, -1), ((1, 0, 0), (0, 0, 0), (0, 1, 0), (1, 1, 0)), "side", 0.78, (1, 0, 0), (0, 1, 0)),
)


def _tile_uv(tile_idx: int) -> tuple[tuple[float, float], ...]:
    col = tile_idx % ATLAS_GRID
    row = tile_idx // ATLAS_GRID
    step = 1.0 / ATLAS_GRID
    u0 = col * step + UV_EPS
    u1 = (col + 1) * step - UV_EPS
    # PIL 상단 좌측 원점을 OpenGL/Panda3D 하단 좌측 UV 로 반전
    v1 = 1.0 - row * step - UV_EPS
    v0 = 1.0 - (row + 1) * step + UV_EPS
    return ((u0, v0), (u1, v0), (u1, v1), (u0, v1))


def _vertex_ao(side1: bool, side2: bool, corner: bool) -> float:
    if side1 and side2:
        return AO_CURVE[0]
    occ = int(side1) + int(side2) + int(corner)
    return AO_CURVE[3 - occ]


def build_chunk_mesh(world: WorldMap, cx: int, cz: int) -> ChunkRenderBuffers:
    """지정한 청크의 불투명 지형/장식 메시와 반투명 물 메시를 생성한다."""
    chunk = world.ensure_chunk(cx, cz)
    solid = ChunkMeshData()
    water = ChunkMeshData()
    base_x = cx * CHUNK_SIZE
    base_z = cz * CHUNK_SIZE

    def is_opaque_world(wx: int, wy: int, wz: int) -> bool:
        if wy < 0:
            return True
        if wy >= WORLD_HEIGHT:
            return False
        if base_x <= wx < base_x + CHUNK_SIZE and base_z <= wz < base_z + CHUNK_SIZE:
            bid = chunk.get(wx - base_x, wy, wz - base_z)
        else:
            bid = world.get_block_if_loaded(wx, wy, wz)
        return BLOCKS[bid].opaque

    def get_block_fast(wx: int, wy: int, wz: int) -> BlockId:
        if wy < 0 or wy >= WORLD_HEIGHT:
            return BlockId.AIR
        if base_x <= wx < base_x + CHUNK_SIZE and base_z <= wz < base_z + CHUNK_SIZE:
            return chunk.get(wx - base_x, wy, wz - base_z)
        return world.get_block_if_loaded(wx, wy, wz)

    for y in range(WORLD_HEIGHT):
        for lz in range(CHUNK_SIZE):
            wz = base_z + lz
            for lx in range(CHUNK_SIZE):
                bid = chunk.get(lx, y, lz)
                if bid == BlockId.AIR:
                    continue
                wx = base_x + lx

                if bid == BlockId.WATER:
                    top_y = y + 0.84
                    w_uvs = _tile_uv(BLOCKS[BlockId.WATER].atlas_top)
                    w_col = (0.22, 0.65, 0.88, 0.72)
                    # 위가 공기일 때 반투명 수면 생성
                    if get_block_fast(wx, y + 1, wz) == BlockId.AIR:
                        idx = len(water.vertices)
                        water.vertices.extend((
                            (lx, top_y, lz + 1),
                            (lx + 1, top_y, lz + 1),
                            (lx + 1, top_y, lz),
                            (lx, top_y, lz),
                        ))
                        water.normals.extend(((0.0, 1.0, 0.0),) * 4)
                        water.uvs.extend(w_uvs)
                        water.colors.extend((w_col,) * 4)
                        water.triangles.append((idx, idx + 1, idx + 2))
                        water.triangles.append((idx, idx + 2, idx + 3))
                    # 인접 공기 방향 측면 생성 (굴착 시 빈 공간 노출 방지)
                    side_defs = (
                        ((1, 0, 0), ((lx + 1, y, lz + 1), (lx + 1, y, lz), (lx + 1, top_y, lz), (lx + 1, top_y, lz + 1))),
                        ((-1, 0, 0), ((lx, y, lz), (lx, y, lz + 1), (lx, top_y, lz + 1), (lx, top_y, lz))),
                        ((0, 0, 1), ((lx, y, lz + 1), (lx + 1, y, lz + 1), (lx + 1, top_y, lz + 1), (lx, top_y, lz + 1))),
                        ((0, 0, -1), ((lx + 1, y, lz), (lx, y, lz), (lx, top_y, lz), (lx + 1, top_y, lz))),
                    )
                    for (snx, sny, snz), verts in side_defs:
                        if get_block_fast(wx + snx, y + sny, wz + snz) == BlockId.AIR:
                            idx = len(water.vertices)
                            water.vertices.extend(verts)
                            water.normals.extend(((float(snx), float(sny), float(snz)),) * 4)
                            water.uvs.extend(w_uvs)
                            water.colors.extend(((0.18, 0.56, 0.80, 0.72),) * 4)
                            water.triangles.append((idx, idx + 1, idx + 2))
                            water.triangles.append((idx, idx + 2, idx + 3))
                    continue

                if bid in (BlockId.FLOWER_PATCH, BlockId.BERRY_BUSH):
                    _append_decor_cross(solid, lx, y, lz, bid)
                    continue

                bdef = BLOCKS[bid]
                br = bdef.base_color[0] / 255.0
                bg = bdef.base_color[1] / 255.0
                bb = bdef.base_color[2] / 255.0

                for (nx, ny, nz), corners, face_kind, face_shade, axis_a, axis_b in _FACES:
                    if is_opaque_world(wx + nx, y + ny, wz + nz):
                        continue

                    tile_idx = (
                        bdef.atlas_top if face_kind == "top"
                        else (bdef.atlas_bottom if face_kind == "bottom" else bdef.atlas_side)
                    )
                    uvs = _tile_uv(tile_idx)
                    base_idx = len(solid.vertices)
                    ao_vals: list[float] = []

                    for vx, vy, vz in corners:
                        solid.vertices.append((lx + vx, y + vy, lz + vz))
                        solid.normals.append((float(nx), float(ny), float(nz)))

                        if bdef.emissive:
                            ao = 1.05
                        else:
                            # 각 코너에 접한 이웃 오클루더 3개 검사
                            sa = 1 if (vx * axis_a[0] + vy * axis_a[1] + vz * axis_a[2]) > 0 else -1
                            sb = 1 if (vx * axis_b[0] + vy * axis_b[1] + vz * axis_b[2]) > 0 else -1
                            s1 = is_opaque_world(wx + nx + axis_a[0] * sa, y + ny + axis_a[1] * sa, wz + nz + axis_a[2] * sa)
                            s2 = is_opaque_world(wx + nx + axis_b[0] * sb, y + ny + axis_b[1] * sb, wz + nz + axis_b[2] * sb)
                            cn = is_opaque_world(
                                wx + nx + axis_a[0] * sa + axis_b[0] * sb,
                                y + ny + axis_a[1] * sa + axis_b[1] * sb,
                                wz + nz + axis_a[2] * sa + axis_b[2] * sb,
                            )
                            ao = _vertex_ao(s1, s2, cn)

                        ao_vals.append(ao)
                        shade = face_shade * ao
                        solid.colors.append((min(1.0, br * shade), min(1.0, bg * shade), min(1.0, bb * shade), 1.0))

                    solid.uvs.extend(uvs)
                    # AO 보간 아티팩트를 줄이기 위한 대각선 플립
                    if ao_vals[0] + ao_vals[2] > ao_vals[1] + ao_vals[3]:
                        solid.triangles.append((base_idx, base_idx + 1, base_idx + 2))
                        solid.triangles.append((base_idx, base_idx + 2, base_idx + 3))
                    else:
                        solid.triangles.append((base_idx + 1, base_idx + 2, base_idx + 3))
                        solid.triangles.append((base_idx + 1, base_idx + 3, base_idx))

    chunk.dirty = False
    return ChunkRenderBuffers(solid=solid, water=water)


def _append_decor_cross(mesh: ChunkMeshData, lx: int, y: int, lz: int, bid: BlockId) -> None:
    """꽃/산딸기 덤불을 소형 복셀 박스 형태로 깔끔하게 추가."""
    if bid == BlockId.BERRY_BUSH:
        s = 0.34
        h = 0.62
        cr, cg, cb = 0.22, 0.56, 0.24
    else:
        s = 0.18
        h = 0.32
        cr, cg, cb = 0.96, 0.78, 0.24

    cx, cz = lx + 0.5, lz + 0.5
    x0, x1 = cx - s, cx + s
    z0, z1 = cz - s, cz + s
    y0, y1 = float(y), float(y) + h
    uvs = _tile_uv(BLOCKS[bid].atlas_top)

    quads = (
        ((x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0), (0.0, 1.0, 0.0), 1.0),
        ((x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (1.0, 0.0, 0.0), 0.86),
        ((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0), (-1.0, 0.0, 0.0), 0.78),
        ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), (0.0, 0.0, 1.0), 0.90),
        ((x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (0.0, 0.0, -1.0), 0.80),
    )
    for v0, v1, v2, v3, norm, shade in quads:
        idx = len(mesh.vertices)
        mesh.vertices.extend((v0, v1, v2, v3))
        mesh.normals.extend((norm,) * 4)
        mesh.uvs.extend(uvs)
        mesh.colors.extend(((cr * shade, cg * shade, cb * shade, 1.0),) * 4)
        mesh.triangles.append((idx, idx + 1, idx + 2))
        mesh.triangles.append((idx, idx + 2, idx + 3))

    if bid == BlockId.BERRY_BUSH:
        # 덤불 상단 열매 포인트 1개 추가
        idx = len(mesh.vertices)
        mesh.vertices.extend((
            (cx - 0.12, y1 + 0.02, cz + 0.12),
            (cx + 0.12, y1 + 0.02, cz + 0.12),
            (cx + 0.12, y1 + 0.02, cz - 0.12),
            (cx - 0.12, y1 + 0.02, cz - 0.12),
        ))
        mesh.normals.extend(((0.0, 1.0, 0.0),) * 4)
        mesh.uvs.extend(uvs)
        mesh.colors.extend(((0.90, 0.22, 0.36, 1.0),) * 4)
        mesh.triangles.append((idx, idx + 1, idx + 2))
        mesh.triangles.append((idx, idx + 2, idx + 3))
