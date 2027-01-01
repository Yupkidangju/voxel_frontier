"""시드 기반 무한 절차적 바이옴/지형/강/산/나무/광석/유적 생성기.

Spec: spec.md §10, §14
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from voxel_frontier.core.math_utils import clamp, fbm2d, gradient_noise_2d, hash2f, hash3f, lerp
from voxel_frontier.core.types import BiomeId, BlockId, CHUNK_SIZE, SEA_LEVEL, WORLD_HEIGHT

if TYPE_CHECKING:
    from voxel_frontier.world.settlements import SettlementPlan

# 스폰 보호 구역(settlements.py SPAWN_SANCTUARY_* 와 동일 경계, 신규 약초/수종 침범 차단)
_SPAWN_SANCTUARY_MIN_X = -12
_SPAWN_SANCTUARY_MAX_X = 18
_SPAWN_SANCTUARY_MIN_Z = -5
_SPAWN_SANCTUARY_MAX_Z = 17

_HERB_GROUND_BLOCKS: frozenset[int] = frozenset(
    (
        int(BlockId.GRASS),
        int(BlockId.SNOW),
        int(BlockId.STONE),
        int(BlockId.SLATE_STONE),
        int(BlockId.CRYSTAL_BLOCK),
    )
)


class WorldGenerator:
    """동일한 seed 와 청크 좌표에 대해 항상 동일한 지형을 생성한다."""

    def __init__(self, seed: int) -> None:
        self.seed = int(seed)
        self._settlement_plan: SettlementPlan | None = None

    @property
    def settlement_plan(self) -> SettlementPlan:
        if self._settlement_plan is None:
            from voxel_frontier.world.settlements import build_settlement_plan

            self._settlement_plan = build_settlement_plan(self.seed, self)
        return self._settlement_plan

    def _mountain_noise_oct3_and_oct4(self, wx: int, wz: int) -> tuple[float, float]:
        """seed+53 산악 fBm의 3옥타브(능선)와 4옥타브(바이옴)를 단일 패스로 계산해 중복 노이즈를 제거한다."""
        x = wx * 0.011
        z = wz * 0.011
        seed = self.seed + 53
        total = 0.0
        amp = 0.5
        freq = 1.0
        norm = 0.0
        for i in range(3):
            total += gradient_noise_2d(x * freq, z * freq, seed + i * 1013) * amp
            norm += amp
            freq *= 2.0
            amp *= 0.5
        oct3 = total / norm
        total += gradient_noise_2d(x * freq, z * freq, seed + 3 * 1013) * amp
        norm += amp
        oct4 = total / norm
        return oct3, oct4

    def _sample_biome_and_ridge(self, wx: int, wz: int) -> tuple[BiomeId, float]:
        dist = math.hypot(wx, wz)
        oct3, oct4 = self._mountain_noise_oct3_and_oct4(wx, wz)
        mountain_ridge = 1.0 - abs(oct3)
        # 스폰 주변(반경 18블록)은 안전한 들판·강변으로 고정
        if dist < 18.0:
            return BiomeId.MEADOW_RIVER, mountain_ridge

        temp = fbm2d(wx * 0.008, wz * 0.008, self.seed + 11, octaves=3)
        moist = fbm2d(wx * 0.009, wz * 0.009, self.seed + 37, octaves=3)
        crystal_n = fbm2d(wx * 0.007, wz * 0.007, self.seed + 91, octaves=2)

        if dist >= 88.0 and crystal_n > 0.24:
            return BiomeId.ANCIENT_CRYSTAL, mountain_ridge

        # 높은 능선은 바위·설산 바이옴으로 판정
        if oct4 > 0.28 and temp < 0.25:
            return BiomeId.ROCK_SNOW_MOUNTAIN, mountain_ridge
        if moist > 0.06:
            return BiomeId.FOREST, mountain_ridge
        return BiomeId.MEADOW_RIVER, mountain_ridge

    def sample_biome(self, wx: int, wz: int) -> BiomeId:
        dist = math.hypot(wx, wz)
        # 스폰 주변(반경 18블록)은 안전한 들판·강변으로 고정
        if dist < 18.0:
            return BiomeId.MEADOW_RIVER

        temp = fbm2d(wx * 0.008, wz * 0.008, self.seed + 11, octaves=3)
        moist = fbm2d(wx * 0.009, wz * 0.009, self.seed + 37, octaves=3)
        crystal_n = fbm2d(wx * 0.007, wz * 0.007, self.seed + 91, octaves=2)

        if dist >= 88.0 and crystal_n > 0.24:
            return BiomeId.ANCIENT_CRYSTAL

        # 높은 능선은 바위·설산 바이옴으로 판정
        mountain_n = fbm2d(wx * 0.011, wz * 0.011, self.seed + 53, octaves=4)
        if mountain_n > 0.28 and temp < 0.25:
            return BiomeId.ROCK_SNOW_MOUNTAIN
        if moist > 0.06:
            return BiomeId.FOREST
        return BiomeId.MEADOW_RIVER

    def sample_column(self, wx: int, wz: int) -> tuple[BiomeId, int, bool]:
        """(바이옴, 지표면 y, 강 여부)를 반환한다."""
        biome, mountain_ridge = self._sample_biome_and_ridge(wx, wz)
        dist = math.hypot(wx, wz)

        base_n = fbm2d(wx * 0.014, wz * 0.014, self.seed + 3, octaves=4)
        detail_n = fbm2d(wx * 0.045, wz * 0.045, self.seed + 19, octaves=2)

        if biome == BiomeId.ROCK_SNOW_MOUNTAIN:
            height_f = SEA_LEVEL + 6.0 + base_n * 8.0 + (mountain_ridge ** 2) * 18.0 + detail_n * 2.5
        elif biome == BiomeId.ANCIENT_CRYSTAL:
            height_f = SEA_LEVEL + 3.0 + base_n * 6.0 + detail_n * 2.2
        elif biome == BiomeId.FOREST:
            height_f = SEA_LEVEL + 2.8 + base_n * 5.2 + detail_n * 1.8
        else:
            height_f = SEA_LEVEL + 2.2 + base_n * 3.8 + detail_n * 1.2

        # 도메인 워프 강(River) 마스크
        warp_x = fbm2d(wx * 0.018, wz * 0.018, self.seed + 211, octaves=2) * 14.0
        warp_z = fbm2d(wx * 0.018, wz * 0.018, self.seed + 257, octaves=2) * 14.0
        river_val = abs(fbm2d((wx + warp_x) * 0.0085, (wz + warp_z) * 0.0085, self.seed + 307, octaves=2))

        is_river = False
        # 스폰 바로 중앙(반경 6)은 물이 아니도록 보호하되, 반경 10~16에 강이 가까이 흐르게 유도
        if dist > 6.5 and river_val < 0.088 and biome != BiomeId.ROCK_SNOW_MOUNTAIN:
            is_river = True
            t = clamp(river_val / 0.088, 0.0, 1.0)
            bed_h = SEA_LEVEL - 3.0 + t * 3.6
            height_f = lerp(bed_h, height_f, t ** 2)
        elif dist <= 14.0:
            # 원점 주변 평탄화
            blend = clamp((dist - 5.0) / 9.0, 0.0, 1.0)
            height_f = lerp(SEA_LEVEL + 2.0, height_f, blend)

        height = int(round(clamp(height_f, 3.0, WORLD_HEIGHT - 8.0)))
        return biome, height, is_river

    def generate_chunk_data(self, cx: int, cz: int) -> tuple[bytearray, list[BiomeId], list[int]]:
        """16×16×48 청크 원시 블록 배열과 16×16 캐시 바이옴·지표면 높이를 함께 생성한다."""
        blocks = bytearray(CHUNK_SIZE * CHUNK_SIZE * WORLD_HEIGHT)
        base_x = cx * CHUNK_SIZE
        base_z = cz * CHUNK_SIZE

        columns: list[tuple[BiomeId, int, bool]] = []
        biomes: list[BiomeId] = []
        surfaces: list[int] = []
        for lz in range(CHUNK_SIZE):
            wz = base_z + lz
            for lx in range(CHUNK_SIZE):
                wx = base_x + lx
                biome, h, is_river = self.sample_column(wx, wz)
                columns.append((biome, h, is_river))
                biomes.append(biome)
                surfaces.append(h)

                # 수직 지층 채우기
                col_base = lz * CHUNK_SIZE + lx
                blocks[col_base] = BlockId.SLATE_STONE
                for y in range(1, h + 1):
                    blocks[y * 256 + col_base] = self._pick_terrain_block(wx, y, wz, h, biome, is_river)
                if h < SEA_LEVEL:
                    for y in range(h + 1, SEA_LEVEL + 1):
                        blocks[y * 256 + col_base] = BlockId.WATER

        # 청크 내부 장식/자원 배치 + 거점/도로/다리 오버레이 적용 (영향 없는 청크는 O(1) 패스트패스)
        overlay = self.settlement_plan.affected_chunks.get((cx, cz))
        if overlay is None:
            self._populate_features(blocks, base_x, base_z, columns)
            return blocks, biomes, surfaces

        self._populate_features(
            blocks,
            base_x,
            base_z,
            columns,
            no_foliage_mask=overlay.no_foliage,
        )

        # 1) 지형 정지·기초 석축 스커트 (자연 surfaces[col_idx] 재활용, y=0 기반암 보호)
        for lx, lz, floor_y, clear_top_y, fill_bid in overlay.column_grades:
            col_idx = lz * CHUNK_SIZE + lx
            nat_h = surfaces[col_idx]
            if fill_bid != 0 and nat_h < floor_y:
                start_y = max(1, nat_h + 1)
                end_y = min(WORLD_HEIGHT - 1, floor_y)
                for y in range(start_y, end_y + 1):
                    blocks[y * 256 + col_idx] = fill_bid
            top_clear = min(WORLD_HEIGHT - 1, max(nat_h, clear_top_y))
            for y in range(max(1, floor_y + 1), top_clear + 1):
                blocks[y * 256 + col_idx] = BlockId.AIR

        # 2) 거점·도로·다리 복셀 스탬핑 (y=0 기반암 보호)
        for lx, y, lz, bid in overlay.voxels:
            if 1 <= y < WORLD_HEIGHT and 0 <= lx < CHUNK_SIZE and 0 <= lz < CHUNK_SIZE:
                blocks[(y * CHUNK_SIZE + lz) * CHUNK_SIZE + lx] = bid

        # 3) 건조 정지 지형용 surfaces 갱신 (수상 다리는 미갱신해 미니맵 수면 유지)
        for lx, lz, sy in overlay.surface_overrides:
            if 0 <= lx < CHUNK_SIZE and 0 <= lz < CHUNK_SIZE:
                surfaces[lz * CHUNK_SIZE + lx] = sy

        return blocks, biomes, surfaces

    def generate_chunk_blocks(self, cx: int, cz: int) -> bytearray:
        """16×16×48 청크의 원시 블록 배열(index = (y * 16 + z) * 16 + x) 생성."""
        blocks, _, _ = self.generate_chunk_data(cx, cz)
        return blocks

    def _pick_terrain_block(
        self, wx: int, y: int, wz: int, surface_y: int, biome: BiomeId, is_river: bool
    ) -> int:
        depth = surface_y - y
        if biome == BiomeId.ROCK_SNOW_MOUNTAIN:
            if depth == 0:
                if surface_y >= 29:
                    return BlockId.SNOW
                if surface_y >= 24:
                    return BlockId.STONE
                return BlockId.GRASS if surface_y > SEA_LEVEL else BlockId.SAND
            if depth <= 2 and surface_y < 28:
                return BlockId.DIRT
            return self._pick_stone_or_ore(wx, y, wz, biome)

        if biome == BiomeId.ANCIENT_CRYSTAL:
            if depth == 0:
                r = hash2f(wx, wz, self.seed + 501)
                return BlockId.CRYSTAL_BLOCK if r > 0.94 else BlockId.SLATE_STONE
            if depth <= 1:
                return BlockId.SLATE_STONE
            return self._pick_stone_or_ore(wx, y, wz, biome)

        # 들판·강변 / 숲
        if is_river or surface_y <= SEA_LEVEL:
            if depth <= 2:
                return BlockId.SAND
            return self._pick_stone_or_ore(wx, y, wz, biome)

        if depth == 0:
            return BlockId.GRASS
        if depth <= 3:
            return BlockId.DIRT
        return self._pick_stone_or_ore(wx, y, wz, biome)

    def _pick_stone_or_ore(self, wx: int, y: int, wz: int, biome: BiomeId) -> int:
        r = hash3f(wx, y, wz, self.seed + 777)
        if biome == BiomeId.ANCIENT_CRYSTAL and r > 0.965:
            return BlockId.CRYSTAL_ORE
        if y <= 14 and r > 0.972:
            return BlockId.IRON_ORE
        if y <= 20 and 0.950 < r <= 0.972:
            return BlockId.COPPER_ORE
        if y <= 26 and 0.922 < r <= 0.950:
            return BlockId.COAL_ORE

        # 신규 8종 광석: 기존 광맥 판정(seed+777) 폴백(r <= 0.922) 내부에서만 별도 솔트(seed+787)로 바이옴·심도별 계층 분포
        r2 = hash3f(wx, y, wz, self.seed + 787)
        if biome == BiomeId.ANCIENT_CRYSTAL:
            if y <= 10 and r2 > 0.978:
                return BlockId.AETHER_ORE
            if y <= 20 and 0.952 < r2 <= 0.978:
                return BlockId.RUNE_STONE_ORE
            if y <= 12 and 0.924 < r2 <= 0.952:
                return BlockId.ANCIENT_GOLD_ORE
            if y <= 8 and 0.900 < r2 <= 0.924:
                return BlockId.OBSIDIAN_ORE
            return BlockId.SLATE_STONE

        if biome == BiomeId.ROCK_SNOW_MOUNTAIN:
            if y <= 26 and r2 > 0.972:
                return BlockId.FROST_IRON_ORE
            if 6 <= y <= 18 and 0.946 < r2 <= 0.972:
                return BlockId.SILVER_ORE
            if y <= 12 and 0.924 < r2 <= 0.946:
                return BlockId.ANCIENT_GOLD_ORE
            if y <= 10 and 0.900 < r2 <= 0.924:
                return BlockId.OBSIDIAN_ORE
            return BlockId.STONE

        if biome == BiomeId.FOREST:
            if 8 <= y <= 22 and r2 > 0.970:
                return BlockId.TIN_ORE
            if 6 <= y <= 18 and 0.946 < r2 <= 0.970:
                return BlockId.SILVER_ORE
            if 4 <= y <= 16 and 0.924 < r2 <= 0.946:
                return BlockId.AMBER_ORE
            if y <= 8 and 0.900 < r2 <= 0.924:
                return BlockId.OBSIDIAN_ORE
            return BlockId.STONE

        # 들판·강변 (MEADOW_RIVER)
        if 8 <= y <= 22 and r2 > 0.970:
            return BlockId.TIN_ORE
        if y <= 8 and 0.900 < r2 <= 0.924:
            return BlockId.OBSIDIAN_ORE
        return BlockId.STONE

    def _populate_features(
        self,
        blocks: bytearray,
        base_x: int,
        base_z: int,
        columns: list[tuple[BiomeId, int, bool]],
        no_foliage_mask: frozenset[int] | None = None,
    ) -> None:
        def set_local(lx: int, y: int, lz: int, bid: int, overwrite: bool = False) -> None:
            if 0 <= lx < CHUNK_SIZE and 0 <= lz < CHUNK_SIZE and 1 <= y < WORLD_HEIGHT:
                idx = (y * CHUNK_SIZE + lz) * CHUNK_SIZE + lx
                if overwrite or blocks[idx] == BlockId.AIR:
                    blocks[idx] = bid

        # 수관이 청크 경계에 어색하게 잘리지 않도록 안쪽 마진에서 나무 생성
        for lz in range(CHUNK_SIZE):
            wz = base_z + lz
            for lx in range(CHUNK_SIZE):
                wx = base_x + lx
                col_idx = lz * CHUNK_SIZE + lx
                if no_foliage_mask is not None and col_idx in no_foliage_mask:
                    continue
                biome, h, is_river = columns[col_idx]
                if is_river or h <= SEA_LEVEL or h >= WORLD_HEIGHT - 8:
                    continue
                if math.hypot(wx, wz) < 3.5:
                    continue

                roll = hash2f(wx, wz, self.seed + 991)
                in_tree_margin = 2 <= lx <= CHUNK_SIZE - 3 and 2 <= lz <= CHUNK_SIZE - 3
                in_sanctuary = (
                    _SPAWN_SANCTUARY_MIN_X <= wx <= _SPAWN_SANCTUARY_MAX_X
                    and _SPAWN_SANCTUARY_MIN_Z <= wz <= _SPAWN_SANCTUARY_MAX_Z
                )

                if biome == BiomeId.FOREST and in_tree_margin and roll > 0.925:
                    log_bid = (
                        BlockId.PINE_LOG
                        if (not in_sanctuary and hash2f(wx, wz, self.seed + 1301) > 0.45)
                        else BlockId.WOOD_LOG
                    )
                    self._place_tree(set_local, lx, h + 1, lz, wx, wz, tall=True, log_block=log_bid)
                elif biome == BiomeId.MEADOW_RIVER and in_tree_margin and roll > 0.972:
                    self._place_tree(set_local, lx, h + 1, lz, wx, wz, tall=False, log_block=BlockId.WOOD_LOG)
                elif biome == BiomeId.MEADOW_RIVER and 0.04 < roll < 0.085:
                    set_local(lx, h + 1, lz, BlockId.FLOWER_PATCH)
                elif biome in (BiomeId.MEADOW_RIVER, BiomeId.FOREST) and 0.0 < roll <= 0.022:
                    set_local(lx, h + 1, lz, BlockId.BERRY_BUSH)
                elif biome == BiomeId.ROCK_SNOW_MOUNTAIN and 20 <= h <= 31 and roll > 0.965:
                    # 지표 노출 석탄/구리/철 광맥
                    ore = BlockId.IRON_ORE if h >= 26 else (BlockId.COPPER_ORE if roll > 0.982 else BlockId.COAL_ORE)
                    set_local(lx, h, lz, ore, overwrite=True)
                elif (
                    biome == BiomeId.ROCK_SNOW_MOUNTAIN
                    and not in_sanctuary
                    and in_tree_margin
                    and 18 <= h <= 35
                    and 0.935 < roll <= 0.965
                ):
                    self._place_tree(set_local, lx, h + 1, lz, wx, wz, tall=False, log_block=BlockId.FROST_LOG)
                elif biome == BiomeId.ANCIENT_CRYSTAL and in_tree_margin and roll > 0.958:
                    spire_h = 3 + int(hash2f(wx, wz, self.seed + 1234) * 4)
                    for dy in range(spire_h):
                        bid = BlockId.CRYSTAL_BLOCK if dy >= 1 else BlockId.CRYSTAL_ORE
                        set_local(lx, h + 1 + dy, lz, bid)
                elif (
                    biome == BiomeId.ANCIENT_CRYSTAL
                    and not in_sanctuary
                    and in_tree_margin
                    and 0.932 < roll <= 0.958
                ):
                    self._place_tree(set_local, lx, h + 1, lz, wx, wz, tall=False, log_block=BlockId.CRYSTAL_LOG)
                elif not in_sanctuary and 0.100 < roll <= 0.165:
                    # 바이옴별 채집 약초(32..39): 스폰 보호 구역·no_foliage 외부의 건조 지반 위 AIR 셀에만 배치
                    ground_bid = blocks[(h * CHUNK_SIZE + lz) * CHUNK_SIZE + lx]
                    if ground_bid in _HERB_GROUND_BLOCKS:
                        herb_bid = self._pick_biome_herb(biome, roll)
                        if herb_bid is not None:
                            set_local(lx, h + 1, lz, herb_bid, overwrite=False)
                elif not in_sanctuary and 0.172 < roll <= 0.212:
                    # META-F002: 2.5D 직교 시점(무동굴·무단면투시)에서 신규 8종 광석의 지표 발견·피킹을 보장하는 바이옴별 지표 노두
                    if blocks[((h + 1) * CHUNK_SIZE + lz) * CHUNK_SIZE + lx] == BlockId.AIR:
                        ore_roll = hash2f(wx, wz, self.seed + 1451)
                        outcrop_bid = self._pick_biome_surface_ore(biome, h, ore_roll)
                        if outcrop_bid is not None:
                            set_local(lx, h, lz, outcrop_bid, overwrite=True)

    @staticmethod
    def _pick_biome_surface_ore(biome: BiomeId, h: int, ore_roll: float) -> BlockId | None:
        """바이옴별 신규 8종 광석 지표 노두를 결정론적으로 선택한다(sample_column 무손상)."""
        if biome == BiomeId.MEADOW_RIVER:
            if h >= SEA_LEVEL + 2:
                return BlockId.TIN_ORE if ore_roll <= 0.78 else BlockId.OBSIDIAN_ORE
            return BlockId.TIN_ORE if ore_roll <= 0.55 else None
        if biome == BiomeId.FOREST:
            if ore_roll <= 0.44:
                return BlockId.TIN_ORE
            if ore_roll <= 0.74:
                return BlockId.SILVER_ORE
            return BlockId.AMBER_ORE
        if biome == BiomeId.ROCK_SNOW_MOUNTAIN:
            if ore_roll <= 0.34:
                return BlockId.FROST_IRON_ORE
            if ore_roll <= 0.62:
                return BlockId.SILVER_ORE
            if ore_roll <= 0.82:
                return BlockId.ANCIENT_GOLD_ORE
            return BlockId.OBSIDIAN_ORE
        if biome == BiomeId.ANCIENT_CRYSTAL:
            if ore_roll <= 0.40:
                return BlockId.RUNE_STONE_ORE
            if ore_roll <= 0.68:
                return BlockId.AETHER_ORE
            if ore_roll <= 0.85:
                return BlockId.ANCIENT_GOLD_ORE
            return BlockId.OBSIDIAN_ORE
        return None

    @staticmethod
    def _pick_biome_herb(biome: BiomeId, roll: float) -> BlockId | None:
        if biome == BiomeId.MEADOW_RIVER:
            if roll <= 0.138:
                return BlockId.HERB_SUNLEAF
            if roll <= 0.156:
                return BlockId.HERB_STARFLOWER
            return None
        if biome == BiomeId.FOREST:
            if roll <= 0.132:
                return BlockId.HERB_BRIAR
            if roll <= 0.160:
                return BlockId.HERB_MOONSHROOM
            return None
        if biome == BiomeId.ROCK_SNOW_MOUNTAIN:
            if roll <= 0.132:
                return BlockId.HERB_FROSTMINT
            if roll <= 0.160:
                return BlockId.HERB_SULFURMOSS
            return None
        if biome == BiomeId.ANCIENT_CRYSTAL:
            if roll <= 0.125:
                return BlockId.HERB_CRYSTALLOTUS
            if roll <= 0.145:
                return BlockId.HERB_STARFLOWER
            return BlockId.HERB_BLOODTHORN
        return None

    def _place_tree(
        self,
        set_local,
        lx: int,
        y0: int,
        lz: int,
        wx: int,
        wz: int,
        tall: bool,
        log_block: BlockId = BlockId.WOOD_LOG,
    ) -> None:
        trunk_h = (5 if tall else 4) + int(hash2f(wx, wz, self.seed + 443) * 2)
        for dy in range(trunk_h):
            set_local(lx, y0 + dy, lz, log_block, overwrite=True)

        top_y = y0 + trunk_h - 1
        for dy in (-1, 0, 1, 2):
            radius = 2 if dy <= 0 else 1
            for dz in range(-radius, radius + 1):
                for dx in range(-radius, radius + 1):
                    if dy == 2 and (abs(dx) + abs(dz) > 1):
                        continue
                    if dy == -1 and abs(dx) == 2 and abs(dz) == 2:
                        continue
                    set_local(lx + dx, top_y + dy, lz + dz, BlockId.LEAVES, overwrite=False)
