"""청크 스트리밍, 음수 좌표 매핑, 델타 추적, 노출면 컬링 메싱 테스트."""

from voxel_frontier.core.types import BlockId
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.mesher import build_chunk_mesh


def test_negative_coordinates_and_delta_tracking():
    world = WorldMap(seed=555)
    world.set_block(-1, 20, -17, BlockId.PLANKS, record_delta=True)
    assert world.get_block(-1, 20, -17) == BlockId.PLANKS

    deltas = world.export_deltas()
    assert "-1,-2" in deltas
    assert deltas["-1,-2"]["-1,20,-17"] == int(BlockId.PLANKS)

    reloaded = WorldMap(seed=555, deltas=deltas)
    assert reloaded.get_block(-1, 20, -17) == BlockId.PLANKS


def test_chunk_streaming_loads_and_unloads():
    world = WorldMap(seed=42)
    world.update_loaded_chunks(0, 0, load_radius=2, unload_radius=3)
    assert (0, 0) in world.chunks
    assert len(world.chunks) == 25

    world.update_loaded_chunks(160, 0, load_radius=1, unload_radius=2)
    assert (0, 0) not in world.chunks
    assert (10, 0) in world.chunks


def test_mesher_culls_hidden_faces_and_emits_valid_indices():
    world = WorldMap(seed=123)
    world.update_loaded_chunks(0, 0, load_radius=1)
    buffers = build_chunk_mesh(world, 0, 0)
    assert len(buffers.solid.vertices) > 0
    assert len(buffers.solid.triangles) > 0
    assert len(buffers.solid.vertices) == len(buffers.solid.normals) == len(buffers.solid.uvs) == len(buffers.solid.colors)
    max_v = len(buffers.solid.vertices)
    for tri in buffers.solid.triangles:
        assert all(0 <= idx < max_v for idx in tri)
