"""노출면 컬링 + 4단계 코너 AO + 물 레이어 메시 버퍼 빌더.

Spec: DESIGN_DECISIONS.md ADR-003
Invariant: Ursina/Panda3D 를 import 하지 않고 순수 파이썬 리스트/튜플 버퍼를 반환한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from voxel_frontier.core.types import BiomeId, BlockId, CHUNK_SIZE, WORLD_HEIGHT
from voxel_frontier.data.catalog import (
    BLOCKS,
    TILE_DECOR,
    TILE_LEAVES,
    TILE_WOOD_SIDE,
)
from voxel_frontier.world.chunk import WATER_SURFACE_OFFSET, WorldMap


AO_CURVE = (0.54, 0.68, 0.84, 1.0)
ATLAS_GRID = 4
UV_EPS = 0.002

# 수관/오버행 하늘광 음영 및 4방향 1블록 소프트 블리드 상수
SKY_CANOPY_SHADE = 0.72
SKY_OVERHANG_SHADE = 0.58
SKY_CENTER_WEIGHT = 0.68
SKY_BLEED_WEIGHT = 0.32

# 수면 깊이/해안선 인코딩 및 발광 알파 상수 (PROJECT.md §5.4)
WATER_OPEN_ALPHA = 0.72
WATER_SHORE_EDGE_ALPHA = 0.94
WATER_SHORE_CORNER_ALPHA = 0.88
_WATER_SHALLOW_RGB = (0.26, 0.78, 0.86)
_WATER_DEEP_RGB = (0.08, 0.34, 0.68)
EMISSIVE_ALPHA = 0.5

_AIR_ID = int(BlockId.AIR)
_GRASS_ID = int(BlockId.GRASS)
_WATER_ID = int(BlockId.WATER)
_LEAVES_ID = int(BlockId.LEAVES)
_FLOWER_ID = int(BlockId.FLOWER_PATCH)
_BERRY_ID = int(BlockId.BERRY_BUSH)

_BLOCK_LUT_SIZE = 256
_OPAQUE_BY_ID: tuple[bool, ...] = tuple(
    BLOCKS[BlockId(i)].opaque if i in BlockId._value2member_map_ else False
    for i in range(_BLOCK_LUT_SIZE)
)
_SOLID_BY_ID: tuple[bool, ...] = tuple(
    BLOCKS[BlockId(i)].solid if i in BlockId._value2member_map_ else False
    for i in range(_BLOCK_LUT_SIZE)
)
_BLOCK_DEFS_BY_ID: tuple[object | None, ...] = tuple(
    BLOCKS[BlockId(i)] if i in BlockId._value2member_map_ else None
    for i in range(_BLOCK_LUT_SIZE)
)
_BASE_RGB_BY_ID: tuple[tuple[float, float, float], ...] = tuple(
    (
        BLOCKS[BlockId(i)].base_color[0] / 255.0,
        BLOCKS[BlockId(i)].base_color[1] / 255.0,
        BLOCKS[BlockId(i)].base_color[2] / 255.0,
    )
    if i in BlockId._value2member_map_
    else (1.0, 1.0, 1.0)
    for i in range(_BLOCK_LUT_SIZE)
)

_BIOME_GRASS_TINT: dict[BiomeId, tuple[float, float, float]] = {
    BiomeId.MEADOW_RIVER: (1.06, 1.05, 0.94),
    BiomeId.FOREST: (0.76, 0.90, 0.78),
    BiomeId.ROCK_SNOW_MOUNTAIN: (0.86, 0.90, 1.06),
    BiomeId.ANCIENT_CRYSTAL: (0.84, 0.86, 1.18),
}
_BIOME_LEAVES_TINT: dict[BiomeId, tuple[float, float, float]] = {
    BiomeId.MEADOW_RIVER: (1.04, 1.04, 0.95),
    BiomeId.FOREST: (0.74, 0.92, 0.80),
    BiomeId.ROCK_SNOW_MOUNTAIN: (0.78, 0.88, 1.04),
    BiomeId.ANCIENT_CRYSTAL: (0.78, 0.84, 1.22),
}

_FLOWER_PALETTES: tuple[tuple[tuple[float, float, float], tuple[float, float, float]], ...] = (
    ((0.98, 0.80, 0.22), (0.92, 0.48, 0.12)),  # 골드
    ((0.95, 0.42, 0.46), (0.98, 0.86, 0.30)),  # 코랄
    ((0.44, 0.76, 0.98), (0.98, 0.92, 0.48)),  # 스카이
    ((0.76, 0.56, 0.96), (0.98, 0.88, 0.44)),  # 라벤더
)
_FLOWER_STALKS: tuple[tuple[float, float, float], ...] = (
    (-0.16, 0.14, 0.48),
    (0.18, -0.10, 0.38),
    (-0.04, -0.20, 0.30),
)
_BERRY_OFFSETS: tuple[tuple[float, float, float], ...] = (
    (0.39, 0.34, 0.14),
    (-0.39, 0.30, -0.12),
    (0.12, 0.38, 0.39),
    (-0.14, 0.32, -0.39),
    (0.22, 0.64, -0.22),
    (-0.20, 0.68, 0.20),
)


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


_TILE_UVS: tuple[tuple[tuple[float, float], ...], ...] = tuple(
    _tile_uv(i) for i in range(ATLAS_GRID * ATLAS_GRID)
)
_WATER_UVS = _TILE_UVS[BLOCKS[BlockId.WATER].atlas_top]
_WATER_CORNERS = ((-1, 1), (1, 1), (1, -1), (-1, -1))


def _vertex_ao(side1: bool, side2: bool, corner: bool) -> float:
    if side1 and side2:
        return AO_CURVE[0]
    occ = int(side1) + int(side2) + int(corner)
    return AO_CURVE[3 - occ]


def _block_hash_u32(wx: int, wy: int, wz: int) -> int:
    """좌표 기반 순수 32비트 결정론적 정수 해시."""
    h = (wx * 374761393 + wy * 2246822519 + wz * 668265263 + 1442695041) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return (h ^ (h >> 16)) & 0xFFFFFFFF


def _block_micro_variation(wx: int, wy: int, wz: int) -> float:
    """[-4%, +4%] 범위([0.96, 1.04])의 순수 정수 해시 기반 결정론적 명도 편차."""
    return 0.96 + ((_block_hash_u32(wx, wy, wz) & 0xFFFF) / 65535.0) * 0.08


def _clamp01(v: float) -> float:
    if v <= 0.0:
        return 0.0
    if v >= 1.0:
        return 1.0
    return v


def _rotate_quarter(ox: float, oz: float, rot: int) -> tuple[float, float]:
    r = rot & 3
    if r == 1:
        return -oz, ox
    if r == 2:
        return -ox, -oz
    if r == 3:
        return oz, -ox
    return ox, oz


def _extract_raw_blocks(chunk_obj: object | None) -> bytes | bytearray | None:
    if chunk_obj is None:
        return None
    raw = getattr(chunk_obj, "blocks", None)
    if isinstance(raw, (bytes, bytearray)) and len(raw) == CHUNK_SIZE * CHUNK_SIZE * WORLD_HEIGHT:
        return raw
    return None


def build_chunk_mesh(world: WorldMap, cx: int, cz: int) -> ChunkRenderBuffers:
    """지정한 청크의 불투명 지형/장식 메시와 반투명 물 메시를 생성한다."""
    chunk = world.ensure_chunk(cx, cz)
    solid = ChunkMeshData()
    water = ChunkMeshData()
    base_x = cx * CHUNK_SIZE
    base_z = cz * CHUNK_SIZE
    end_x = base_x + CHUNK_SIZE
    end_z = base_z + CHUNK_SIZE
    layer_stride = CHUNK_SIZE * CHUNK_SIZE

    raw_blocks = _extract_raw_blocks(chunk)
    world_chunks = getattr(world, "chunks", None)
    has_chunks_dict = isinstance(world_chunks, dict)
    nb_xm = world_chunks.get((cx - 1, cz)) if has_chunks_dict else None
    nb_xp = world_chunks.get((cx + 1, cz)) if has_chunks_dict else None
    nb_zm = world_chunks.get((cx, cz - 1)) if has_chunks_dict else None
    nb_zp = world_chunks.get((cx, cz + 1)) if has_chunks_dict else None
    raw_xm = _extract_raw_blocks(nb_xm)
    raw_xp = _extract_raw_blocks(nb_xp)
    raw_zm = _extract_raw_blocks(nb_zm)
    raw_zp = _extract_raw_blocks(nb_zp)
    get_xm = getattr(nb_xm, "get", None) if (nb_xm is not None and raw_xm is None) else None
    get_xp = getattr(nb_xp, "get", None) if (nb_xp is not None and raw_xp is None) else None
    get_zm = getattr(nb_zm, "get", None) if (nb_zm is not None and raw_zm is None) else None
    get_zp = getattr(nb_zp, "get", None) if (nb_zp is not None and raw_zp is None) else None

    opaque_by_id = _OPAQUE_BY_ID
    solid_by_id = _SOLID_BY_ID

    def get_block_id(wx: int, wy: int, wz: int) -> int:
        if wy < 0 or wy >= WORLD_HEIGHT:
            return _AIR_ID
        if base_x <= wx < end_x and base_z <= wz < end_z:
            lx_i = wx - base_x
            lz_i = wz - base_z
            if raw_blocks is not None:
                return raw_blocks[(wy * CHUNK_SIZE + lz_i) * CHUNK_SIZE + lx_i]
            return int(chunk.get(lx_i, wy, lz_i))
        if has_chunks_dict:
            if base_z <= wz < end_z:
                if wx == base_x - 1:
                    if raw_xm is not None:
                        return raw_xm[(wy * CHUNK_SIZE + (wz - base_z)) * CHUNK_SIZE + (CHUNK_SIZE - 1)]
                    if nb_xm is not None:
                        if callable(get_xm):
                            return int(get_xm(CHUNK_SIZE - 1, wy, wz - base_z))
                        return int(world.get_block_if_loaded(wx, wy, wz))
                    return _AIR_ID
                if wx == end_x:
                    if raw_xp is not None:
                        return raw_xp[(wy * CHUNK_SIZE + (wz - base_z)) * CHUNK_SIZE]
                    if nb_xp is not None:
                        if callable(get_xp):
                            return int(get_xp(0, wy, wz - base_z))
                        return int(world.get_block_if_loaded(wx, wy, wz))
                    return _AIR_ID
            elif base_x <= wx < end_x:
                if wz == base_z - 1:
                    if raw_zm is not None:
                        return raw_zm[(wy * CHUNK_SIZE + (CHUNK_SIZE - 1)) * CHUNK_SIZE + (wx - base_x)]
                    if nb_zm is not None:
                        if callable(get_zm):
                            return int(get_zm(wx - base_x, wy, CHUNK_SIZE - 1))
                        return int(world.get_block_if_loaded(wx, wy, wz))
                    return _AIR_ID
                if wz == end_z:
                    if raw_zp is not None:
                        return raw_zp[(wy * CHUNK_SIZE) * CHUNK_SIZE + (wx - base_x)]
                    if nb_zp is not None:
                        if callable(get_zp):
                            return int(get_zp(wx - base_x, wy, 0))
                        return int(world.get_block_if_loaded(wx, wy, wz))
                    return _AIR_ID
        return int(world.get_block_if_loaded(wx, wy, wz))

    def is_opaque_world(wx: int, wy: int, wz: int) -> bool:
        if wy < 0:
            return True
        if wy >= WORLD_HEIGHT:
            return False
        bid_i = get_block_id(wx, wy, wz)
        return opaque_by_id[bid_i] if 0 <= bid_i < _BLOCK_LUT_SIZE else False

    def is_solid_world(wx: int, wy: int, wz: int) -> bool:
        if wy < 0:
            return True
        if wy >= WORLD_HEIGHT:
            return False
        bid_i = get_block_id(wx, wy, wz)
        return solid_by_id[bid_i] if 0 <= bid_i < _BLOCK_LUT_SIZE else False

    # O(N) 18x18 패딩 컬럼 하늘광/수관 높이맵 구축 (인접 청크 1블록 경계 포함, 미로드 청크 생성 없음)
    grid_w = CHUNK_SIZE + 2  # 18
    solid_top = [-1] * (grid_w * grid_w)
    canopy_top = [-1] * (grid_w * grid_w)

    def _scan_column_raw(buf: bytes | bytearray, lx_c: int, lz_c: int, g_idx: int) -> None:
        col_off = lz_c * CHUNK_SIZE + lx_c
        c_top = -1
        for sy in range(WORLD_HEIGHT - 1, -1, -1):
            b_id = buf[sy * layer_stride + col_off]
            if b_id == _AIR_ID:
                continue
            if b_id == _LEAVES_ID:
                if c_top < 0:
                    c_top = sy
            elif opaque_by_id[b_id]:
                solid_top[g_idx] = sy
                break
        canopy_top[g_idx] = c_top

    def _scan_column_fallback(wx_c: int, wz_c: int, g_idx: int) -> None:
        c_top = -1
        for sy in range(WORLD_HEIGHT - 1, -1, -1):
            b_id = get_block_id(wx_c, sy, wz_c)
            if b_id == _AIR_ID:
                continue
            if b_id == _LEAVES_ID:
                if c_top < 0:
                    c_top = sy
            elif 0 <= b_id < _BLOCK_LUT_SIZE and opaque_by_id[b_id]:
                solid_top[g_idx] = sy
                break
        canopy_top[g_idx] = c_top

    # 내부 16x16 컬럼
    if raw_blocks is not None:
        for lz_c in range(CHUNK_SIZE):
            row_base = (lz_c + 1) * grid_w + 1
            for lx_c in range(CHUNK_SIZE):
                _scan_column_raw(raw_blocks, lx_c, lz_c, row_base + lx_c)
    else:
        for lz_c in range(CHUNK_SIZE):
            row_base = (lz_c + 1) * grid_w + 1
            wz_c = base_z + lz_c
            for lx_c in range(CHUNK_SIZE):
                _scan_column_fallback(base_x + lx_c, wz_c, row_base + lx_c)

    # 4방향 1블록 이웃 경계 컬럼 (미로드 청크는 기본 -1 유지로 O(1) 처리)
    if has_chunks_dict:
        if raw_xm is not None:
            for lz_c in range(CHUNK_SIZE):
                _scan_column_raw(raw_xm, CHUNK_SIZE - 1, lz_c, (lz_c + 1) * grid_w)
        elif nb_xm is not None:
            for lz_c in range(CHUNK_SIZE):
                _scan_column_fallback(base_x - 1, base_z + lz_c, (lz_c + 1) * grid_w)
        if raw_xp is not None:
            for lz_c in range(CHUNK_SIZE):
                _scan_column_raw(raw_xp, 0, lz_c, (lz_c + 1) * grid_w + (CHUNK_SIZE + 1))
        elif nb_xp is not None:
            for lz_c in range(CHUNK_SIZE):
                _scan_column_fallback(end_x, base_z + lz_c, (lz_c + 1) * grid_w + (CHUNK_SIZE + 1))
        if raw_zm is not None:
            for lx_c in range(CHUNK_SIZE):
                _scan_column_raw(raw_zm, lx_c, CHUNK_SIZE - 1, lx_c + 1)
        elif nb_zm is not None:
            for lx_c in range(CHUNK_SIZE):
                _scan_column_fallback(base_x + lx_c, base_z - 1, lx_c + 1)
        if raw_zp is not None:
            top_row = (CHUNK_SIZE + 1) * grid_w + 1
            for lx_c in range(CHUNK_SIZE):
                _scan_column_raw(raw_zp, lx_c, 0, top_row + lx_c)
        elif nb_zp is not None:
            top_row = (CHUNK_SIZE + 1) * grid_w + 1
            for lx_c in range(CHUNK_SIZE):
                _scan_column_fallback(base_x + lx_c, end_z, top_row + lx_c)
    else:
        for lz_c in range(CHUNK_SIZE):
            wz_c = base_z + lz_c
            _scan_column_fallback(base_x - 1, wz_c, (lz_c + 1) * grid_w)
            _scan_column_fallback(end_x, wz_c, (lz_c + 1) * grid_w + (CHUNK_SIZE + 1))
        top_row = (CHUNK_SIZE + 1) * grid_w + 1
        for lx_c in range(CHUNK_SIZE):
            wx_c = base_x + lx_c
            _scan_column_fallback(wx_c, base_z - 1, lx_c + 1)
            _scan_column_fallback(wx_c, end_z, top_row + lx_c)

    def _col_sky(gx: int, gz: int, y_ref: int) -> float:
        g_idx = gz * grid_w + gx
        if solid_top[g_idx] >= y_ref:
            return SKY_OVERHANG_SHADE
        if canopy_top[g_idx] >= y_ref:
            return SKY_CANOPY_SHADE
        return 1.0

    def _sample_sky_light(lx_s: int, lz_s: int, y_ref: int) -> float:
        gx = lx_s + 1
        if gx < 0:
            gx = 0
        elif gx > CHUNK_SIZE + 1:
            gx = CHUNK_SIZE + 1
        gz = lz_s + 1
        if gz < 0:
            gz = 0
        elif gz > CHUNK_SIZE + 1:
            gz = CHUNK_SIZE + 1

        center = _col_sky(gx, gz, y_ref)
        gx_m = gx - 1 if gx > 0 else 0
        gx_p = gx + 1 if gx < CHUNK_SIZE + 1 else CHUNK_SIZE + 1
        gz_m = gz - 1 if gz > 0 else 0
        gz_p = gz + 1 if gz < CHUNK_SIZE + 1 else CHUNK_SIZE + 1
        nb_avg = 0.25 * (
            _col_sky(gx_m, gz, y_ref)
            + _col_sky(gx_p, gz, y_ref)
            + _col_sky(gx, gz_m, y_ref)
            + _col_sky(gx, gz_p, y_ref)
        )
        return center * SKY_CENTER_WEIGHT + nb_avg * SKY_BLEED_WEIGHT

    # 지연 평가(lazy) 16x16 바이옴 캐시 (목 월드 폴백 안전)
    biome_fn = getattr(world, "get_biome", None)
    if not callable(biome_fn):
        gen = getattr(world, "generator", None)
        biome_fn = getattr(gen, "sample_biome", None) if gen is not None else None
    biome_cache: list[BiomeId | None] = [None] * (CHUNK_SIZE * CHUNK_SIZE)

    def get_col_biome(lx_b: int, lz_b: int) -> BiomeId:
        c_idx = lz_b * CHUNK_SIZE + lx_b
        cached = biome_cache[c_idx]
        if cached is not None:
            return cached
        if biome_fn is None:
            res = BiomeId.MEADOW_RIVER
        else:
            try:
                raw_b = biome_fn(base_x + lx_b, base_z + lz_b)
                res = raw_b if isinstance(raw_b, BiomeId) else BiomeId.MEADOW_RIVER
            except Exception:
                res = BiomeId.MEADOW_RIVER
        biome_cache[c_idx] = res
        return res

    w_shallow_r, w_shallow_g, w_shallow_b = _WATER_SHALLOW_RGB
    w_deep_r, w_deep_g, w_deep_b = _WATER_DEEP_RGB

    for y in range(WORLD_HEIGHT):
        y_off = y * layer_stride
        for lz in range(CHUNK_SIZE):
            wz = base_z + lz
            row_off = y_off + lz * CHUNK_SIZE
            for lx in range(CHUNK_SIZE):
                bid = raw_blocks[row_off + lx] if raw_blocks is not None else int(chunk.get(lx, y, lz))
                if bid == _AIR_ID:
                    continue
                wx = base_x + lx

                if bid == _WATER_ID:
                    top_y = y + WATER_SURFACE_OFFSET
                    # 수심(1..4+) 기반 얕은 청록 -> 깊은 사파이어 보간
                    depth = 1
                    for dy in range(1, 4):
                        if get_block_id(wx, y - dy, wz) == _WATER_ID:
                            depth += 1
                        else:
                            break
                    depth_t = (depth - 1) / 3.0
                    wr = w_shallow_r + (w_deep_r - w_shallow_r) * depth_t
                    wg = w_shallow_g + (w_deep_g - w_shallow_g) * depth_t
                    wb = w_shallow_b + (w_deep_b - w_shallow_b) * depth_t

                    # 위가 공기일 때 반투명 수면 생성 + 해안선 고체 인접 알파 인코딩
                    if get_block_id(wx, y + 1, wz) == _AIR_ID:
                        w_sky = 0.78 + 0.22 * _sample_sky_light(lx, lz, y + 1)
                        tr = _clamp01(wr * w_sky)
                        tg = _clamp01(wg * w_sky)
                        tb = _clamp01(wb * w_sky)
                        idx = len(water.vertices)
                        water.vertices.extend((
                            (lx, top_y, lz + 1),
                            (lx + 1, top_y, lz + 1),
                            (lx + 1, top_y, lz),
                            (lx, top_y, lz),
                        ))
                        water.normals.extend(((0.0, 1.0, 0.0),) * 4)
                        water.uvs.extend(_WATER_UVS)
                        for cdx, cdz in _WATER_CORNERS:
                            if is_solid_world(wx + cdx, y, wz) or is_solid_world(wx, y, wz + cdz):
                                wa = WATER_SHORE_EDGE_ALPHA
                            elif is_solid_world(wx + cdx, y, wz + cdz):
                                wa = WATER_SHORE_CORNER_ALPHA
                            else:
                                wa = WATER_OPEN_ALPHA
                            water.colors.append((tr, tg, tb, wa))
                        water.triangles.append((idx, idx + 1, idx + 2))
                        water.triangles.append((idx, idx + 2, idx + 3))

                    # 인접 공기 방향 측면 생성 (정확한 법선 계약 유지)
                    side_col = (
                        _clamp01(wr * 0.84),
                        _clamp01(wg * 0.84),
                        _clamp01(wb * 0.84),
                        WATER_OPEN_ALPHA,
                    )
                    side_defs = (
                        ((1, 0, 0), ((lx + 1, y, lz + 1), (lx + 1, y, lz), (lx + 1, top_y, lz), (lx + 1, top_y, lz + 1))),
                        ((-1, 0, 0), ((lx, y, lz), (lx, y, lz + 1), (lx, top_y, lz + 1), (lx, top_y, lz))),
                        ((0, 0, 1), ((lx, y, lz + 1), (lx + 1, y, lz + 1), (lx + 1, top_y, lz + 1), (lx, top_y, lz + 1))),
                        ((0, 0, -1), ((lx + 1, y, lz), (lx, y, lz), (lx, top_y, lz), (lx + 1, top_y, lz))),
                    )
                    for (snx, sny, snz), verts in side_defs:
                        if get_block_id(wx + snx, y + sny, wz + snz) == _AIR_ID:
                            idx = len(water.vertices)
                            water.vertices.extend(verts)
                            water.normals.extend(((float(snx), float(sny), float(snz)),) * 4)
                            water.uvs.extend(_WATER_UVS)
                            water.colors.extend((side_col,) * 4)
                            water.triangles.append((idx, idx + 1, idx + 2))
                            water.triangles.append((idx, idx + 2, idx + 3))
                    continue

                if bid == _FLOWER_ID or bid == _BERRY_ID:
                    col_biome = get_col_biome(lx, lz)
                    leaf_tint = _BIOME_LEAVES_TINT.get(col_biome, (1.0, 1.0, 1.0))
                    decor_sky = _sample_sky_light(lx, lz, y + 1)
                    micro_var = _block_micro_variation(wx, y, wz)
                    _append_decor_cross(
                        solid,
                        lx,
                        y,
                        lz,
                        BlockId(bid),
                        wx=wx,
                        wz=wz,
                        sky=decor_sky,
                        leaf_tint=leaf_tint,
                        micro_var=micro_var,
                    )
                    continue

                bdef = _BLOCK_DEFS_BY_ID[bid] if 0 <= bid < _BLOCK_LUT_SIZE else None
                if bdef is None:
                    continue
                br, bg, bb = _BASE_RGB_BY_ID[bid]
                is_emissive = bdef.emissive
                alpha = EMISSIVE_ALPHA if is_emissive else 1.0
                micro_var = _block_micro_variation(wx, y, wz)

                # 바이옴 잔디/나뭇잎 틴트 (GRASS bottom은 흙 타일이므로 제외)
                grass_tint: tuple[float, float, float] | None = None
                leaves_tint: tuple[float, float, float] | None = None
                if bid == _GRASS_ID:
                    grass_tint = _BIOME_GRASS_TINT.get(get_col_biome(lx, lz), (1.0, 1.0, 1.0))
                elif bid == _LEAVES_ID:
                    leaves_tint = _BIOME_LEAVES_TINT.get(get_col_biome(lx, lz), (1.0, 1.0, 1.0))

                for (nx, ny, nz), corners, face_kind, face_shade, axis_a, axis_b in _FACES:
                    if is_opaque_world(wx + nx, y + ny, wz + nz):
                        continue

                    tile_idx = (
                        bdef.atlas_top if face_kind == "top"
                        else (bdef.atlas_bottom if face_kind == "bottom" else bdef.atlas_side)
                    )
                    uvs = _TILE_UVS[tile_idx]
                    base_idx = len(solid.vertices)

                    if grass_tint is not None and face_kind != "bottom":
                        fr, fg, fb = br * grass_tint[0], bg * grass_tint[1], bb * grass_tint[2]
                    elif leaves_tint is not None:
                        fr, fg, fb = br * leaves_tint[0], bg * leaves_tint[1], bb * leaves_tint[2]
                    else:
                        fr, fg, fb = br, bg, bb

                    if is_emissive:
                        face_base = face_shade * 1.05 * micro_var
                        r_val = _clamp01(fr * face_base)
                        g_val = _clamp01(fg * face_base)
                        b_val = _clamp01(fb * face_base)
                        em_col = (r_val, g_val, b_val, alpha)
                        norm = (float(nx), float(ny), float(nz))
                        for vx, vy, vz in corners:
                            solid.vertices.append((lx + vx, y + vy, lz + vz))
                        solid.normals.extend((norm,) * 4)
                        solid.colors.extend((em_col,) * 4)
                        solid.uvs.extend(uvs)
                        solid.triangles.append((base_idx, base_idx + 1, base_idx + 2))
                        solid.triangles.append((base_idx, base_idx + 2, base_idx + 3))
                        continue

                    sky = _sample_sky_light(lx + nx, lz + nz, y + ny)
                    face_mult = face_shade * sky * micro_var
                    norm = (float(nx), float(ny), float(nz))
                    ao_vals: list[float] = []

                    ax0, ax1, ax2 = axis_a
                    bx0, bx1, bx2 = axis_b
                    f_wx, f_wy, f_wz = wx + nx, y + ny, wz + nz

                    for vx, vy, vz in corners:
                        solid.vertices.append((lx + vx, y + vy, lz + vz))
                        solid.normals.append(norm)

                        # 각 코너에 접한 이웃 오클루더 3개 검사
                        sa = 1 if (vx * ax0 + vy * ax1 + vz * ax2) > 0 else -1
                        sb = 1 if (vx * bx0 + vy * bx1 + vz * bx2) > 0 else -1
                        s1 = is_opaque_world(f_wx + ax0 * sa, f_wy + ax1 * sa, f_wz + ax2 * sa)
                        s2 = is_opaque_world(f_wx + bx0 * sb, f_wy + bx1 * sb, f_wz + bx2 * sb)
                        cn = is_opaque_world(
                            f_wx + ax0 * sa + bx0 * sb,
                            f_wy + ax1 * sa + bx1 * sb,
                            f_wz + ax2 * sa + bx2 * sb,
                        )
                        ao = _vertex_ao(s1, s2, cn)
                        ao_vals.append(ao)
                        shade = face_mult * ao
                        solid.colors.append((
                            _clamp01(fr * shade),
                            _clamp01(fg * shade),
                            _clamp01(fb * shade),
                            alpha,
                        ))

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


def _append_box(
    mesh: ChunkMeshData,
    x0: float,
    y0: float,
    z0: float,
    x1: float,
    y1: float,
    z1: float,
    uvs: tuple[tuple[float, float], ...],
    r: float,
    g: float,
    b: float,
    sky: float = 1.0,
) -> None:
    """바닥면을 제외한 5면 CCW 복셀 박스를 메시에 추가한다(20 정점, 10 삼각형)."""
    quads = (
        ((x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0), (0.0, 1.0, 0.0), 1.00),
        ((x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (1.0, 0.0, 0.0), 0.86),
        ((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0), (-1.0, 0.0, 0.0), 0.74),
        ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), (0.0, 0.0, 1.0), 0.90),
        ((x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (0.0, 0.0, -1.0), 0.78),
    )
    for v0, v1, v2, v3, norm, face_shade in quads:
        idx = len(mesh.vertices)
        mesh.vertices.extend((v0, v1, v2, v3))
        mesh.normals.extend((norm,) * 4)
        mesh.uvs.extend(uvs)
        s = face_shade * sky
        col = (_clamp01(r * s), _clamp01(g * s), _clamp01(b * s), 1.0)
        mesh.colors.extend((col,) * 4)
        mesh.triangles.append((idx, idx + 1, idx + 2))
        mesh.triangles.append((idx, idx + 2, idx + 3))


def _append_decor_cross(
    mesh: ChunkMeshData,
    lx: int,
    y: int,
    lz: int,
    bid: BlockId,
    *,
    wx: int | None = None,
    wz: int | None = None,
    sky: float = 1.0,
    leaf_tint: tuple[float, float, float] = (1.0, 1.0, 1.0),
    micro_var: float = 1.0,
) -> None:
    """꽃 군락(다줄기·다꽃잎)과 산딸기 덤불(계층형 수관·입체 열매)을 복셀 메시로 추가한다."""
    hx = lx if wx is None else wx
    hz = lz if wz is None else wz
    h = _block_hash_u32(hx, y, hz)
    cx, cz = lx + 0.5, lz + 0.5
    yf = float(y)
    lt_r, lt_g, lt_b = leaf_tint
    leaves_uvs = _TILE_UVS[TILE_LEAVES]
    decor_uvs = _TILE_UVS[TILE_DECOR]

    if bid == BlockId.BERRY_BUSH:
        rot = h & 3
        wood_uvs = _TILE_UVS[TILE_WOOD_SIDE]
        # 목질 줄기 기반
        _append_box(
            mesh, cx - 0.11, yf, cz - 0.11, cx + 0.11, yf + 0.18, cz + 0.11,
            wood_uvs, 0.42 * micro_var, 0.28 * micro_var, 0.16 * micro_var, sky,
        )
        # 3단 계층형 덤불 수관
        _append_box(
            mesh, cx - 0.40, yf + 0.12, cz - 0.40, cx + 0.40, yf + 0.52, cz + 0.40,
            leaves_uvs, 0.20 * lt_r * micro_var, 0.49 * lt_g * micro_var, 0.22 * lt_b * micro_var, sky,
        )
        _append_box(
            mesh, cx - 0.29, yf + 0.48, cz - 0.29, cx + 0.29, yf + 0.78, cz + 0.29,
            leaves_uvs, 0.24 * lt_r * micro_var, 0.58 * lt_g * micro_var, 0.26 * lt_b * micro_var, sky,
        )
        _append_box(
            mesh, cx - 0.15, yf + 0.74, cz - 0.15, cx + 0.15, yf + 0.86, cz + 0.15,
            leaves_uvs, 0.26 * lt_r * micro_var, 0.62 * lt_g * micro_var, 0.28 * lt_b * micro_var, sky,
        )
        # 6개 입체 산딸기 열매 클러스터
        for i, (ox, oy, oz) in enumerate(_BERRY_OFFSETS):
            rx, rz = _rotate_quarter(ox, oz, rot)
            bx = cx + rx
            by = yf + oy
            bz = cz + rz
            if (i & 1) == 0:
                br_c, bg_c, bb_c = 0.92 * micro_var, 0.18 * micro_var, 0.30 * micro_var
            else:
                br_c, bg_c, bb_c = 0.98 * micro_var, 0.26 * micro_var, 0.36 * micro_var
            _append_box(
                mesh, bx - 0.06, by - 0.06, bz - 0.06, bx + 0.06, by + 0.06, bz + 0.06,
                decor_uvs, br_c, bg_c, bb_c, sky,
            )
        return

    # FLOWER_PATCH: 기저 잎 다발 + 3개 줄기(각 줄기·십자 꽃잎 2장·중앙 꽃술)
    primary_idx = h & 3
    accent_idx = ((h >> 2) + (1 if (h & 16) else 0)) & 3
    rot = (h >> 5) & 3

    stem_r = 0.26 * lt_r * micro_var
    stem_g = 0.56 * lt_g * micro_var
    stem_b = 0.24 * lt_b * micro_var

    # 기저 잎 다발
    _append_box(
        mesh, cx - 0.28, yf, cz - 0.28, cx + 0.28, yf + 0.09, cz + 0.28,
        leaves_uvs, stem_r, stem_g, stem_b, sky,
    )

    for idx_s, (ox, oz, sh) in enumerate(_FLOWER_STALKS):
        rx, rz = _rotate_quarter(ox, oz, rot)
        sx = cx + rx
        sz = cz + rz
        pal_idx = accent_idx if idx_s == 2 else primary_idx
        (pr, pg, pb), (sr, sg, sb) = _FLOWER_PALETTES[pal_idx]

        # 가느다란 줄기
        _append_box(
            mesh, sx - 0.032, yf, sz - 0.032, sx + 0.032, yf + sh, sz + 0.032,
            leaves_uvs, stem_r, stem_g, stem_b, sky,
        )
        # 동서/남북 십자 꽃잎
        _append_box(
            mesh, sx - 0.13, yf + sh - 0.03, sz - 0.055, sx + 0.13, yf + sh + 0.04, sz + 0.055,
            decor_uvs, pr * micro_var, pg * micro_var, pb * micro_var, sky,
        )
        _append_box(
            mesh, sx - 0.055, yf + sh - 0.03, sz - 0.13, sx + 0.055, yf + sh + 0.04, sz + 0.13,
            decor_uvs, pr * micro_var, pg * micro_var, pb * micro_var, sky,
        )
        # 중앙 꽃술 봉오리
        _append_box(
            mesh, sx - 0.048, yf + sh + 0.02, sz - 0.048, sx + 0.048, yf + sh + 0.07, sz + 0.048,
            decor_uvs, sr * micro_var, sg * micro_var, sb * micro_var, sky,
        )
