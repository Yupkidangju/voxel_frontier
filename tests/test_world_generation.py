"""시드 결정론성, 바이옴 다양성, 강/산 생성 및 스폰 안전성 테스트."""

from voxel_frontier.core.types import BiomeId, BlockId, SEA_LEVEL
from voxel_frontier.world.generator import WorldGenerator


def test_generator_is_deterministic_for_same_seed():
    g1 = WorldGenerator(12345)
    g2 = WorldGenerator(12345)
    assert g1.generate_chunk_blocks(0, 0) == g2.generate_chunk_blocks(0, 0)
    assert g1.generate_chunk_blocks(-2, 3) == g2.generate_chunk_blocks(-2, 3)


def test_spawn_area_is_safe_meadow():
    gen = WorldGenerator(4242)
    biome, height, is_river = gen.sample_column(0, 0)
    assert biome == BiomeId.MEADOW_RIVER
    assert not is_river
    assert height > SEA_LEVEL


def test_world_contains_multiple_biomes_and_rivers():
    gen = WorldGenerator(777)
    found_biomes = set()
    found_river = False
    for z in range(-180, 181, 12):
        for x in range(-180, 181, 12):
            b, _, is_river = gen.sample_column(x, z)
            found_biomes.add(b)
            if is_river:
                found_river = True
    assert BiomeId.MEADOW_RIVER in found_biomes
    assert BiomeId.FOREST in found_biomes
    assert BiomeId.ROCK_SNOW_MOUNTAIN in found_biomes
    assert BiomeId.ANCIENT_CRYSTAL in found_biomes
    assert found_river


def test_different_seeds_produce_different_terrain():
    g1 = WorldGenerator(101)
    g2 = WorldGenerator(202)
    assert g1.generate_chunk_blocks(2, 2) != g2.generate_chunk_blocks(2, 2)


def test_bedrock_floor_is_solid_slate():
    gen = WorldGenerator(99)
    raw = gen.generate_chunk_blocks(0, 0)
    assert raw[0] == BlockId.SLATE_STONE
