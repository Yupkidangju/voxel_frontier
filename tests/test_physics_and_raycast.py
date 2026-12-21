"""AABB 충돌, 착지/벽 막힘, DDA 레이캐스트 테스트."""

from voxel_frontier.core.types import BlockId, Vec3
from voxel_frontier.world.chunk import WorldMap
from voxel_frontier.world.physics import default_solid_query, move_and_collide, raycast_voxel


def test_move_and_collide_lands_on_ground_and_stops_at_wall():
    world = WorldMap(seed=1)
    sy = world.get_surface_y(0, 0)
    world.set_block(2, sy, 0, BlockId.STONE_WALL if hasattr(BlockId, "STONE_WALL") else BlockId.STONE)

    pos = Vec3(0.5, float(sy) + 0.5, 0.5)
    vel = Vec3(0.0, -10.0, 0.0)
    solid = default_solid_query(world)
    grounded = False
    for _ in range(10):
        grounded = move_and_collide(pos, vel, 0.05, 0.31, 1.75, solid)
    assert grounded
    assert abs(pos.y - float(sy)) < 0.1

    # 벽을 향해 이동 시 벽 안으로 침투하지 않음
    vel = Vec3(10.0, 0.0, 0.0)
    for _ in range(10):
        move_and_collide(pos, vel, 0.05, 0.31, 1.75, solid)
    assert pos.x <= 2.0 - 0.31 + 0.02


def test_voxel_raycast_hits_placed_block_with_normal():
    world = WorldMap(seed=7)
    sy = world.get_surface_y(0, 0)
    world.set_block(3, sy + 1, 0, BlockId.COBBLESTONE)
    hit = raycast_voxel(Vec3(0.5, sy + 1.5, 0.5), Vec3(1.0, 0.0, 0.0), max_dist=10.0, world=world)
    assert hit is not None
    assert hit.block_pos == (3, sy + 1, 0)
    assert hit.normal == (-1, 0, 0)
    assert hit.place_pos == (2, sy + 1, 0)
