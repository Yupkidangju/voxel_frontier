"""청크 데이터 구조 및 무한 월드 블록 관리자(델타 추적 포함).

Spec: spec.md §10, §12
"""

from __future__ import annotations

import re

from voxel_frontier.core.math_utils import floor_div_mod
from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    CHUNK_SIZE,
    LOAD_RADIUS,
    UNLOAD_RADIUS,
    WORLD_HEIGHT,
)
from voxel_frontier.data.catalog import BLOCKS
from voxel_frontier.world.generator import WorldGenerator

_CANON_INT_RE = re.compile(r"\A-?(?:0|[1-9][0-9]*)\Z")
_MAX_CANON_INT_LEN = 300


class Chunk:
    __slots__ = ("cx", "cz", "blocks", "dirty", "version")

    def __init__(self, cx: int, cz: int, blocks: bytearray) -> None:
        self.cx = cx
        self.cz = cz
        self.blocks = blocks
        self.dirty = True
        self.version = 0

    def get(self, lx: int, y: int, lz: int) -> BlockId:
        if y < 0 or y >= WORLD_HEIGHT or lx < 0 or lx >= CHUNK_SIZE or lz < 0 or lz >= CHUNK_SIZE:
            return BlockId.AIR
        return BlockId(self.blocks[(y * CHUNK_SIZE + lz) * CHUNK_SIZE + lx])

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
        self.deltas: dict[str, dict[str, int]] = {
            str(k): dict(v)
            for k, v in (deltas.items() if isinstance(deltas, dict) else ())
            if isinstance(v, dict)
        }

    def chunk_key(self, cx: int, cz: int) -> str:
        return f"{cx},{cz}"

    def ensure_chunk(self, cx: int, cz: int) -> Chunk:
        coord = (cx, cz)
        chunk = self.chunks.get(coord)
        if chunk is not None:
            return chunk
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
                    chunk.set(lx, wy, lz, block_id)
        self.chunks[coord] = chunk
        for ncoord in ((cx - 1, cz), (cx + 1, cz), (cx, cz - 1), (cx, cz + 1)):
            nchunk = self.chunks.get(ncoord)
            if nchunk is not None:
                nchunk.dirty = True
        return chunk

    def update_loaded_chunks(
        self, center_x: float, center_z: float, load_radius: int = LOAD_RADIUS, unload_radius: int = UNLOAD_RADIUS
    ) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        """플레이어 주변 청크를 로드하고 먼 청크를 언로드한다. (추가됨, 제거됨) 반환."""
        ccx, _ = floor_div_mod(int(round(center_x)), CHUNK_SIZE)
        ccz, _ = floor_div_mod(int(round(center_z)), CHUNK_SIZE)

        added: list[tuple[int, int]] = []
        for dz in range(-load_radius, load_radius + 1):
            for dx in range(-load_radius, load_radius + 1):
                coord = (ccx + dx, ccz + dz)
                if coord not in self.chunks:
                    self.ensure_chunk(coord[0], coord[1])
                    added.append(coord)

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
        if y < 1 or y >= WORLD_HEIGHT:
            return
        cx, lx = floor_div_mod(x, CHUNK_SIZE)
        cz, lz = floor_div_mod(z, CHUNK_SIZE)
        chunk = self.ensure_chunk(cx, cz)
        chunk.set(lx, y, lz, block_id)

        if record_delta:
            ckey = self.chunk_key(cx, cz)
            bucket = self.deltas.setdefault(ckey, {})
            bucket[f"{x},{y},{z}"] = int(block_id)

        # 청크 경계 블록 변경 시 인접 청크도 메시 재생성 표시
        if lx == 0 and (cx - 1, cz) in self.chunks:
            self.chunks[(cx - 1, cz)].dirty = True
        elif lx == CHUNK_SIZE - 1 and (cx + 1, cz) in self.chunks:
            self.chunks[(cx + 1, cz)].dirty = True
        if lz == 0 and (cx, cz - 1) in self.chunks:
            self.chunks[(cx, cz - 1)].dirty = True
        elif lz == CHUNK_SIZE - 1 and (cx, cz + 1) in self.chunks:
            self.chunks[(cx, cz + 1)].dirty = True

    def is_solid(self, x: int, y: int, z: int) -> bool:
        return BLOCKS[self.get_block(x, y, z)].solid

    def is_water(self, x: int, y: int, z: int) -> bool:
        return self.get_block(x, y, z) == BlockId.WATER

    def get_biome(self, x: int, z: int) -> BiomeId:
        return self.generator.sample_biome(x, z)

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
            if BLOCKS[bid].solid and bid not in (BlockId.LEAVES, BlockId.WOOD_LOG):
                return y + 1
        return 16

    def export_deltas(self) -> dict[str, dict[str, int]]:
        return {k: dict(v) for k, v in self.deltas.items() if v}
