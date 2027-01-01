"""청크 데이터 구조 및 무한 월드 블록 관리자(델타 추적 포함).

Spec: spec.md §10, §12
"""

from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING

from voxel_frontier.core.math_utils import floor_div_mod
from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    CHUNK_SIZE,
    LOAD_RADIUS,
    SEA_LEVEL,
    UNLOAD_RADIUS,
    WORLD_HEIGHT,
)
from voxel_frontier.data.catalog import BLOCKS
from voxel_frontier.world.generator import WorldGenerator

if TYPE_CHECKING:
    from voxel_frontier.world.settlements import SettlementPlan

_CANON_INT_RE = re.compile(r"\A-?(?:0|[1-9][0-9]*)\Z")
_MAX_CANON_INT_LEN = 300
_MAX_WORLD_COORD = 10_000_000
WATER_SURFACE_OFFSET: float = 0.84
_TERRAIN_SKIP_BLOCKS: frozenset[BlockId] = frozenset(
    (
        BlockId.LEAVES,
        BlockId.WOOD_LOG,
        BlockId.PINE_LOG,
        BlockId.FROST_LOG,
        BlockId.CRYSTAL_LOG,
    )
)
# META-F006: AABB/레이캐스트 핫 루프에서 BlockId Enum 반복 생성을 제거하는 원시 정수 테이블
_SOLID_BLOCK_IDS_INT: frozenset[int] = frozenset(int(bid) for bid, bdef in BLOCKS.items() if bdef.solid)
_WATER_BLOCK_INT: int = int(BlockId.WATER)
_MAX_BLOCK_INT: int = max(int(bid) for bid in BlockId)
_BLOCK_ID_BY_INT: tuple[BlockId, ...] = tuple(
    BlockId(i) if i in BlockId._value2member_map_ else BlockId.AIR
    for i in range(_MAX_BLOCK_INT + 1)
)


def _parse_canon_ints(raw: object, expected_count: int) -> tuple[int, ...] | None:
    if not isinstance(raw, str):
        return None
    parts = raw.split(",")
    if len(parts) != expected_count or not all(
        len(part) <= _MAX_CANON_INT_LEN and _CANON_INT_RE.match(part)
        for part in parts
    ):
        return None
    try:
        nums = tuple(int(part) for part in parts)
    except (ValueError, TypeError, OverflowError):
        return None
    if ",".join(str(n) for n in nums) != raw:
        return None
    return nums


def sanitize_world_deltas(deltas: object) -> dict[str, dict[str, int]]:
    """월드 델타 딕셔너리에서 비정규 키·범위 밖 좌표·비유효 블록 ID를 제거한다."""
    if not isinstance(deltas, dict):
        return {}
    cleaned: dict[str, dict[str, int]] = {}
    for ckey, raw_bucket in deltas.items():
        if not isinstance(raw_bucket, dict):
            continue
        parsed_chunk = _parse_canon_ints(ckey, 2)
        if parsed_chunk is None:
            continue
        cx, cz = parsed_chunk
        if abs(cx) > _MAX_WORLD_COORD or abs(cz) > _MAX_WORLD_COORD:
            continue
        clean_bucket: dict[str, int] = {}
        for pos_str, bid in raw_bucket.items():
            if not isinstance(bid, int) or isinstance(bid, bool):
                continue
            parsed_pos = _parse_canon_ints(pos_str, 3)
            if parsed_pos is None:
                continue
            wx, wy, wz = parsed_pos
            if not (1 <= wy < WORLD_HEIGHT):
                continue
            if abs(wx) > _MAX_WORLD_COORD or abs(wz) > _MAX_WORLD_COORD:
                continue
            key_cx, _ = floor_div_mod(wx, CHUNK_SIZE)
            key_cz, _ = floor_div_mod(wz, CHUNK_SIZE)
            if key_cx != cx or key_cz != cz:
                continue
            try:
                block_id = BlockId(bid)
            except (ValueError, TypeError, OverflowError):
                continue
            clean_bucket[pos_str] = int(block_id)
        if clean_bucket:
            cleaned[ckey] = clean_bucket
    return cleaned


class Chunk:
    __slots__ = ("cx", "cz", "blocks", "dirty", "version", "biomes", "surfaces")

    def __init__(
        self,
        cx: int,
        cz: int,
        blocks: bytearray,
        biomes: list[BiomeId] | None = None,
        surfaces: list[int] | None = None,
    ) -> None:
        self.cx = cx
        self.cz = cz
        self.blocks = blocks
        self.dirty = True
        self.version = 0
        self.biomes = biomes
        self.surfaces = surfaces

    def get(self, lx: int, y: int, lz: int) -> BlockId:
        if y < 0 or y >= WORLD_HEIGHT or lx < 0 or lx >= CHUNK_SIZE or lz < 0 or lz >= CHUNK_SIZE:
            return BlockId.AIR
        raw = self.blocks[(y * CHUNK_SIZE + lz) * CHUNK_SIZE + lx]
        return _BLOCK_ID_BY_INT[raw] if raw <= _MAX_BLOCK_INT else BlockId.AIR

    def set(self, lx: int, y: int, lz: int, block_id: BlockId) -> None:
        if y < 0 or y >= WORLD_HEIGHT or lx < 0 or lx >= CHUNK_SIZE or lz < 0 or lz >= CHUNK_SIZE:
            return
        self.blocks[(y * CHUNK_SIZE + lz) * CHUNK_SIZE + lx] = int(block_id)
        self.dirty = True
        self.version += 1


class WorldMap:
    """청크 스트리밍, 수정 델타 기록, 이웃 청크 dirty 전파를 담당."""

    def __init__(self, seed: int, deltas: dict[str, dict[str, int]] | None = None) -> None:
        self.seed = int(seed)
        self.generator = WorldGenerator(self.seed)
        self.chunks: dict[tuple[int, int], Chunk] = {}
        # "cx,cz" -> {"x,y,z": block_id}
        self.deltas: dict[str, dict[str, int]] = sanitize_world_deltas(deltas)
        self.edit_version: int = 0

    @property
    def settlement_plan(self) -> SettlementPlan:
        return self.generator.settlement_plan

    def chunk_key(self, cx: int, cz: int) -> str:
        return f"{cx},{cz}"

    def ensure_chunk(self, cx: int, cz: int) -> Chunk:
        coord = (cx, cz)
        chunk = self.chunks.get(coord)
        if chunk is not None:
            return chunk
        gen_data = getattr(self.generator, "generate_chunk_data", None)
        if callable(gen_data):
            raw, biomes, surfaces = gen_data(cx, cz)
            chunk = Chunk(cx, cz, raw, biomes=biomes, surfaces=surfaces)
        else:
            raw = self.generator.generate_chunk_blocks(cx, cz)
            chunk = Chunk(cx, cz, raw)
        ckey = self.chunk_key(cx, cz)
        if ckey in self.deltas:
            raw_bucket = self.deltas[ckey]
            if isinstance(raw_bucket, dict):
                for pos_str, bid in raw_bucket.items():
                    if not isinstance(bid, int) or isinstance(bid, bool):
                        continue
                    if not isinstance(pos_str, str):
                        continue
                    parts = pos_str.split(",")
                    if len(parts) != 3 or not all(
                        len(part) <= _MAX_CANON_INT_LEN and _CANON_INT_RE.match(part)
                        for part in parts
                    ):
                        continue
                    try:
                        wx, wy, wz = int(parts[0]), int(parts[1]), int(parts[2])
                        if f"{wx},{wy},{wz}" != pos_str:
                            continue
                        block_id = BlockId(bid)
                    except (ValueError, TypeError, OverflowError):
                        continue
                    if not (1 <= wy < WORLD_HEIGHT):
                        continue
                    key_cx, lx = floor_div_mod(wx, CHUNK_SIZE)
                    key_cz, lz = floor_div_mod(wz, CHUNK_SIZE)
                    if key_cx != cx or key_cz != cz:
                        continue
                    plan = self.settlement_plan
                    if (
                        plan is not None
                        and plan.is_protected_block(wx, wy, wz)
                        and chunk.get(lx, wy, lz) != BlockId.AIR
                    ):
                        continue
                    chunk.set(lx, wy, lz, block_id)
        self.chunks[coord] = chunk
        for ncoord in ((cx - 1, cz), (cx + 1, cz), (cx, cz - 1), (cx, cz + 1)):
            nchunk = self.chunks.get(ncoord)
            if nchunk is not None:
                nchunk.dirty = True
        return chunk

    def update_loaded_chunks(
        self,
        center_x: float,
        center_z: float,
        load_radius: int = LOAD_RADIUS,
        unload_radius: int = UNLOAD_RADIUS,
        max_new_chunks: int | None = None,
    ) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        """플레이어 주변 청크를 로드하고 먼 청크를 언로드한다. (추가됨, 제거됨) 반환.

        `max_new_chunks`가 지정되면 플레이어 중앙 청크를 우선 보장한 뒤 가장 가까운 청크부터
        프레임당 최대 `max_new_chunks`개만 생성해 이동 중 청크 경계 스파이크를 분산한다.
        """
        ccx, _ = floor_div_mod(math.floor(center_x), CHUNK_SIZE)
        ccz, _ = floor_div_mod(math.floor(center_z), CHUNK_SIZE)

        missing: list[tuple[int, int, int]] = []
        for dz in range(-load_radius, load_radius + 1):
            for dx in range(-load_radius, load_radius + 1):
                coord = (ccx + dx, ccz + dz)
                if coord not in self.chunks:
                    missing.append((dx * dx + dz * dz, coord[0], coord[1]))

        added: list[tuple[int, int]] = []
        if missing:
            if max_new_chunks is not None:
                budget = max(1, int(max_new_chunks))
                missing.sort(key=lambda item: item[0])
                selected = missing[:budget]
            else:
                selected = missing
            for _, cx, cz in selected:
                self.ensure_chunk(cx, cz)
                added.append((cx, cz))

        removed: list[tuple[int, int]] = []
        for coord in list(self.chunks.keys()):
            if max(abs(coord[0] - ccx), abs(coord[1] - ccz)) > unload_radius:
                del self.chunks[coord]
                removed.append(coord)

        return added, removed

    def get_block(self, x: int, y: int, z: int) -> BlockId:
        if y < 0:
            return BlockId.SLATE_STONE
        if y >= WORLD_HEIGHT:
            return BlockId.AIR
        cx, lx = floor_div_mod(x, CHUNK_SIZE)
        cz, lz = floor_div_mod(z, CHUNK_SIZE)
        chunk = self.chunks.get((cx, cz))
        if chunk is None:
            chunk = self.ensure_chunk(cx, cz)
        return chunk.get(lx, y, lz)

    def get_block_if_loaded(self, x: int, y: int, z: int) -> BlockId:
        if y < 0:
            return BlockId.SLATE_STONE
        if y >= WORLD_HEIGHT:
            return BlockId.AIR
        cx, lx = floor_div_mod(x, CHUNK_SIZE)
        cz, lz = floor_div_mod(z, CHUNK_SIZE)
        chunk = self.chunks.get((cx, cz))
        if chunk is None:
            return BlockId.AIR
        return chunk.get(lx, y, lz)

    def set_block(self, x: int, y: int, z: int, block_id: BlockId, record_delta: bool = True) -> None:
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (x, y, z)):
            return
        if y < 1 or y >= WORLD_HEIGHT or abs(x) > _MAX_WORLD_COORD or abs(z) > _MAX_WORLD_COORD:
            return
        if isinstance(block_id, bool) or not isinstance(block_id, int):
            return
        try:
            valid_bid = BlockId(block_id)
        except (ValueError, TypeError, OverflowError):
            return
        cx, lx = floor_div_mod(x, CHUNK_SIZE)
        cz, lz = floor_div_mod(z, CHUNK_SIZE)
        chunk = self.ensure_chunk(cx, cz)
        chunk.set(lx, y, lz, valid_bid)
        self.edit_version += 1

        if record_delta:
            ckey = self.chunk_key(cx, cz)
            bucket = self.deltas.setdefault(ckey, {})
            bucket[f"{x},{y},{z}"] = int(valid_bid)

        # 청크 경계 블록 변경 시 인접 청크도 메시 재생성 표시
        if lx == 0 and (cx - 1, cz) in self.chunks:
            self.chunks[(cx - 1, cz)].dirty = True
        elif lx == CHUNK_SIZE - 1 and (cx + 1, cz) in self.chunks:
            self.chunks[(cx + 1, cz)].dirty = True
        if lz == 0 and (cx, cz - 1) in self.chunks:
            self.chunks[(cx, cz - 1)].dirty = True
        elif lz == CHUNK_SIZE - 1 and (cx, cz + 1) in self.chunks:
            self.chunks[(cx, cz + 1)].dirty = True

    def is_chunk_loaded_at(self, x: int | float, z: int | float) -> bool:
        """좌표 (x, z)가 속한 청크가 현재 메모리에 로드되어 있는지 반환한다(청크 생성 없음)."""
        if isinstance(x, bool) or isinstance(z, bool):
            return False
        if not isinstance(x, (int, float)) or not isinstance(z, (int, float)):
            return False
        try:
            fx = float(x)
            fz = float(z)
        except (TypeError, ValueError, OverflowError):
            return False
        if not (math.isfinite(fx) and math.isfinite(fz)):
            return False
        if abs(fx) > _MAX_WORLD_COORD or abs(fz) > _MAX_WORLD_COORD:
            return False
        cx, _ = floor_div_mod(math.floor(fx), CHUNK_SIZE)
        cz, _ = floor_div_mod(math.floor(fz), CHUNK_SIZE)
        return (cx, cz) in self.chunks

    def is_solid(self, x: int, y: int, z: int) -> bool:
        if type(x) is int and type(y) is int and type(z) is int:
            if y < 0:
                return True
            if y >= WORLD_HEIGHT:
                return False
            cx = x >> 4
            cz = z >> 4
            chunk = self.chunks.get((cx, cz))
            if chunk is None:
                chunk = self.ensure_chunk(cx, cz)
            return chunk.blocks[((y << 4) | (z & 15)) << 4 | (x & 15)] in _SOLID_BLOCK_IDS_INT
        return BLOCKS[self.get_block(x, y, z)].solid

    def is_solid_if_loaded(self, x: int, y: int, z: int) -> bool:
        if type(x) is int and type(y) is int and type(z) is int:
            if y < 0:
                return True
            if y >= WORLD_HEIGHT:
                return False
            chunk = self.chunks.get((x >> 4, z >> 4))
            if chunk is None:
                return False
            return chunk.blocks[((y << 4) | (z & 15)) << 4 | (x & 15)] in _SOLID_BLOCK_IDS_INT
        return BLOCKS[self.get_block_if_loaded(x, y, z)].solid

    def is_water(self, x: int, y: int, z: int) -> bool:
        if type(x) is int and type(y) is int and type(z) is int:
            if y < 0 or y >= WORLD_HEIGHT:
                return False
            cx = x >> 4
            cz = z >> 4
            chunk = self.chunks.get((cx, cz))
            if chunk is None:
                chunk = self.ensure_chunk(cx, cz)
            return chunk.blocks[((y << 4) | (z & 15)) << 4 | (x & 15)] == _WATER_BLOCK_INT
        return self.get_block(x, y, z) == BlockId.WATER

    def is_water_if_loaded(self, x: int, y: int, z: int) -> bool:
        if type(x) is int and type(y) is int and type(z) is int:
            if y < 0 or y >= WORLD_HEIGHT:
                return False
            chunk = self.chunks.get((x >> 4, z >> 4))
            if chunk is None:
                return False
            return chunk.blocks[((y << 4) | (z & 15)) << 4 | (x & 15)] == _WATER_BLOCK_INT
        return self.get_block_if_loaded(x, y, z) == BlockId.WATER

    def _water_surface_y_in_chunk(self, chunk: Chunk, lx: int, wy: int, lz: int) -> float | None:
        start_bid = chunk.get(lx, wy, lz)
        if start_bid == BlockId.WATER:
            top_y = wy
            while top_y + 1 < WORLD_HEIGHT and chunk.get(lx, top_y + 1, lz) == BlockId.WATER:
                top_y += 1
            return float(top_y) + WATER_SURFACE_OFFSET

        if start_bid == BlockId.AIR:
            y = wy - 1
            while y >= 0:
                bid = chunk.get(lx, y, lz)
                if bid == BlockId.WATER:
                    return float(y) + WATER_SURFACE_OFFSET
                if bid != BlockId.AIR:
                    return None
                y -= 1
            return None

        return None

    def get_water_surface_y(self, wx: int, wy: int, wz: int) -> float | None:
        """주어진 복셀 좌표 (wx, wy, wz)의 수면 높이(y + 0.84)를 반환한다.

        - wy가 월드 범위 [0, WORLD_HEIGHT) 밖이면 None 반환.
        - (wx, wy, wz)가 WATER이면 연속된 WATER 기둥 최상단까지 위로 스캔해 top_y + 0.84 반환.
        - (wx, wy, wz)가 AIR이면 연속된 AIR를 따라 아래로 스캔하여 첫 비공기 블록이 WATER이면
          y + 0.84, 그 외(고체/장식 등)이면 None 반환.
        - 그 외(고체/비물 블록 내부)이면 None 반환.
        """
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (wx, wy, wz)):
            return None
        if wy < 0 or wy >= WORLD_HEIGHT or abs(wx) > _MAX_WORLD_COORD or abs(wz) > _MAX_WORLD_COORD:
            return None
        cx, lx = floor_div_mod(wx, CHUNK_SIZE)
        cz, lz = floor_div_mod(wz, CHUNK_SIZE)
        chunk = self.ensure_chunk(cx, cz)
        return self._water_surface_y_in_chunk(chunk, lx, wy, lz)

    def get_water_surface_y_if_loaded(self, wx: int, wy: int, wz: int) -> float | None:
        """로드된 청크에 한해 주어진 복셀 좌표 (wx, wy, wz)의 수면 높이(y + 0.84)를 반환한다."""
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (wx, wy, wz)):
            return None
        if wy < 0 or wy >= WORLD_HEIGHT or abs(wx) > _MAX_WORLD_COORD or abs(wz) > _MAX_WORLD_COORD:
            return None
        cx, lx = floor_div_mod(wx, CHUNK_SIZE)
        cz, lz = floor_div_mod(wz, CHUNK_SIZE)
        chunk = self.chunks.get((cx, cz))
        if chunk is None:
            return None
        return self._water_surface_y_in_chunk(chunk, lx, wy, lz)

    def get_biome(self, x: int, z: int) -> BiomeId:
        if not (isinstance(x, bool) or isinstance(z, bool)) and isinstance(x, int) and isinstance(z, int):
            cx, lx = floor_div_mod(x, CHUNK_SIZE)
            cz, lz = floor_div_mod(z, CHUNK_SIZE)
            chunk = self.chunks.get((cx, cz))
            if chunk is not None and chunk.biomes is not None:
                return chunk.biomes[lz * CHUNK_SIZE + lx]
        return self.generator.sample_biome(x, z)

    def get_cached_column(self, x: int, z: int) -> tuple[BiomeId, int, bool] | None:
        """로드된 청크의 캐시된 (바이옴, 지표면 y, 수면 여부)를 반환한다(미로드 시 None)."""
        cx, lx = floor_div_mod(x, CHUNK_SIZE)
        cz, lz = floor_div_mod(z, CHUNK_SIZE)
        chunk = self.chunks.get((cx, cz))
        if chunk is None or chunk.biomes is None or chunk.surfaces is None:
            return None
        c_idx = lz * CHUNK_SIZE + lx
        biome = chunk.biomes[c_idx]
        h = chunk.surfaces[c_idx]
        # SEA_LEVEL 아래이면 강/수역
        is_water = h <= SEA_LEVEL and chunk.get(lx, min(SEA_LEVEL, WORLD_HEIGHT - 1), lz) == BlockId.WATER
        return biome, h, is_water

    def get_surface_y(self, x: int, z: int) -> int:
        """해당 (x, z)에서 플레이어가 발을 디딜 수 있는 가장 높은 solid 블록 바로 위 y 반환."""
        for y in range(WORLD_HEIGHT - 1, 0, -1):
            bid = self.get_block(x, y, z)
            if BLOCKS[bid].solid and bid not in (BlockId.LEAVES,):
                return y + 1
        return 16

    def get_terrain_surface_y(self, x: int, z: int) -> int:
        """나뭇잎·원목을 제외한 지형 표면 바로 위 y 좌표를 반환한다.

        물 블록은 비고체(solid=False)이므로 수중 여부를 판별하려는 호출자는
        반환된 sy 좌표에서 ``self.is_water(x, sy, z)``를 직접 확인해야 한다.
        """
        for y in range(WORLD_HEIGHT - 1, 0, -1):
            bid = self.get_block(x, y, z)
            if BLOCKS[bid].solid and bid not in _TERRAIN_SKIP_BLOCKS:
                return y + 1
        return 16

    def export_deltas(self) -> dict[str, dict[str, int]]:
        return sanitize_world_deltas(self.deltas)
