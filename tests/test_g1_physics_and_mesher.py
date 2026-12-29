"""Milestone G1 단위 테스트 — 물리 재질, 세부 AABB 충돌, 파도 수학 및 메셔 업그레이드."""

from __future__ import annotations

import ast
import dataclasses
import math
from pathlib import Path
import re

import pytest

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    CHUNK_SIZE,
    CURRENT_SCHEMA_VERSION,
    PhysicsCue,
    SurfaceMaterial,
    Vec3,
    WORLD_HEIGHT,
)
from voxel_frontier.data.catalog import (
    BLOCKS,
    ENEMIES,
    MOB_PHYSICS,
    SURFACE_MATERIALS,
    get_mob_physics,
    get_surface_material,
)
from voxel_frontier.world.chunk import Chunk, WATER_SURFACE_OFFSET, WorldMap
from voxel_frontier.world.mesher import (
    ChunkMeshData,
    EMISSIVE_ALPHA,
    WATER_OPEN_ALPHA,
    _append_decor_cross,
    build_chunk_mesh,
)
from voxel_frontier.world.physics import (
    CollisionResult,
    collides_aabb,
    compute_submersion,
    move_and_collide,
    move_and_collide_detailed,
    sample_water_wave,
)


def _make_empty_chunk_world(seed: int = 4242, coords: tuple[tuple[int, int], ...] = ((0, 0),)) -> WorldMap:
    """테스트용 빈 청크가 사전 적재된 WorldMap을 생성한다."""
    world = WorldMap(seed)
    for cx, cz in coords:
        world.chunks[(cx, cz)] = Chunk(cx, cz, bytearray(CHUNK_SIZE * CHUNK_SIZE * WORLD_HEIGHT))
    return world


def _find_top_face_colors(
    mesh: ChunkMeshData,
    lx: int,
    y: int,
    lz: int,
) -> list[tuple[float, float, float, float]]:
    """지정 로컬 셀 (lx, y, lz)의 +Y 윗면 정점 색상 4개를 추출한다."""
    target_y = float(y + 1)
    out: list[tuple[float, float, float, float]] = []
    for i in range(0, len(mesh.vertices), 4):
        if mesh.normals[i] != (0.0, 1.0, 0.0):
            continue
        verts = mesh.vertices[i : i + 4]
        if all(
            lx - 1e-5 <= v[0] <= lx + 1.0 + 1e-5
            and abs(v[1] - target_y) <= 1e-5
            and lz - 1e-5 <= v[2] <= lz + 1.0 + 1e-5
            for v in verts
        ):
            xs = {round(v[0], 4) for v in verts}
            zs = {round(v[2], 4) for v in verts}
            if xs == {float(lx), float(lx + 1)} and zs == {float(lz), float(lz + 1)}:
                out.extend(mesh.colors[i : i + 4])
    return out


# ---------------------------------------------------------------------------
# 1. core/types.py & data/catalog.py 계약 검증
# ---------------------------------------------------------------------------


def test_physics_cue_dataclass_contract_and_isolated_defaults() -> None:
    assert dataclasses.is_dataclass(PhysicsCue)
    assert PhysicsCue.__dataclass_params__.frozen is False
    assert "__slots__" in PhysicsCue.__dict__
    assert tuple(f.name for f in dataclasses.fields(PhysicsCue)) == (
        "kind",
        "pos",
        "normal",
        "vel",
        "intensity",
        "material",
        "color_hex",
        "radius",
    )

    c1 = PhysicsCue("land", Vec3(1.0, 2.0, 3.0))
    assert c1.normal == Vec3(0.0, 1.0, 0.0)
    assert c1.vel == Vec3(0.0, 0.0, 0.0)
    assert c1.intensity == 1.0
    assert c1.material == "stone"
    assert c1.color_hex == "#CBD5E1"
    assert c1.radius == 0.0

    c2 = PhysicsCue("jump", Vec3(0.0, 0.0, 0.0))
    c1.normal.y = -1.0
    c1.vel.x = 5.0
    assert c2.normal == Vec3(0.0, 1.0, 0.0)
    assert c2.vel == Vec3(0.0, 0.0, 0.0)


def test_surface_material_dataclass_frozen_and_hashable() -> None:
    assert dataclasses.is_dataclass(SurfaceMaterial)
    assert SurfaceMaterial.__dataclass_params__.frozen is True
    assert "__slots__" in SurfaceMaterial.__dict__
    assert tuple(f.name for f in dataclasses.fields(SurfaceMaterial)) == (
        "name",
        "friction",
        "restitution",
        "drag",
        "color_hex",
    )

    mat = SurfaceMaterial("stone", 1.0, 0.42, 0.0, "#828892")
    with pytest.raises(dataclasses.FrozenInstanceError):
        mat.friction = 0.5  # type: ignore[misc]
    assert len({mat, SurfaceMaterial("stone", 1.0, 0.42, 0.0, "#828892")}) == 1


def test_locked_schema_and_event_kind_contracts_unchanged() -> None:
    assert CURRENT_SCHEMA_VERSION == 4
    assert len(EventKind) == 34
    assert len(BlockId) == 40
    assert set(BLOCKS.keys()) == set(BlockId)


def test_surface_materials_full_block_coverage_and_fallback() -> None:
    assert set(SURFACE_MATERIALS.keys()) == set(BlockId)

    for bid, mat in SURFACE_MATERIALS.items():
        assert isinstance(mat, SurfaceMaterial)
        assert isinstance(mat.name, str) and mat.name and "." not in mat.name
        assert math.isfinite(mat.friction) and 0.55 <= mat.friction <= 1.0
        assert math.isfinite(mat.restitution) and 0.20 <= mat.restitution <= 0.50
        assert math.isfinite(mat.drag) and 0.0 <= mat.drag <= 1.0
        assert re.fullmatch(r"#[0-9A-Fa-f]{6}", mat.color_hex) is not None
        assert get_surface_material(bid) == mat

    assert SURFACE_MATERIALS[BlockId.SNOW].friction == pytest.approx(0.55)
    assert SURFACE_MATERIALS[BlockId.STONE].friction == pytest.approx(1.0)
    assert (
        SURFACE_MATERIALS[BlockId.SNOW].friction
        < SURFACE_MATERIALS[BlockId.SAND].friction
        < SURFACE_MATERIALS[BlockId.GRASS].friction
        < SURFACE_MATERIALS[BlockId.STONE].friction
    )
    assert SURFACE_MATERIALS[BlockId.WATER].drag > SURFACE_MATERIALS[BlockId.STONE].drag
    assert (
        SURFACE_MATERIALS[BlockId.CRYSTAL_BLOCK].restitution
        >= SURFACE_MATERIALS[BlockId.STONE].restitution
        > SURFACE_MATERIALS[BlockId.SAND].restitution
    )

    assert get_surface_material(int(BlockId.SNOW)) == SURFACE_MATERIALS[BlockId.SNOW]  # type: ignore[arg-type]

    for bad in (True, False, -1, 999, None, "stone", float("nan")):
        res = get_surface_material(bad)  # type: ignore[arg-type]
        assert isinstance(res, SurfaceMaterial)
        assert res.name == "stone"
        assert res.friction == pytest.approx(1.0)


def test_mob_physics_full_enemy_coverage_and_fallback() -> None:
    assert set(MOB_PHYSICS.keys()) == set(ENEMIES.keys())
    valid_styles = {"walk", "hop", "hover", "heavy"}

    for eid, spec in MOB_PHYSICS.items():
        assert isinstance(spec, tuple) and len(spec) == 3
        mass, poise, style = spec
        assert math.isfinite(mass) and mass > 0.0
        assert math.isfinite(poise) and poise > 0.0
        assert style in valid_styles
        assert get_mob_physics(eid) == spec

    assert get_mob_physics("slime")[2] == "hop"
    assert get_mob_physics("crystal_wisp")[2] == "hover"
    assert get_mob_physics("crystal_lord")[2] == "hover"
    assert get_mob_physics("rock_golem")[2] == "heavy"
    assert get_mob_physics("forest_guardian")[2] == "heavy"
    assert get_mob_physics("mountain_golem_boss")[2] == "heavy"
    assert get_mob_physics("goblin")[2] == "walk"
    assert get_mob_physics("wolf")[2] == "walk"

    light_ids = ("slime", "goblin", "wolf", "crystal_wisp")
    for eid, edef in ENEMIES.items():
        if edef.is_boss:
            b_mass, b_poise, _ = get_mob_physics(eid)
            for lid in light_ids:
                l_mass, l_poise, _ = get_mob_physics(lid)
                assert b_mass > l_mass
                assert b_poise > l_poise

    for bad in ("unknown_enemy", "", None, 123):
        assert get_mob_physics(bad) == (1.0, 1.0, "walk")  # type: ignore[arg-type]


def test_g1_modules_zero_engine_or_numpy_imports() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "voxel_frontier"
    banned = {"ursina", "panda3d", "direct", "numpy"}
    targets = (
        root / "core" / "types.py",
        *sorted((root / "data" / "catalog").glob("*.py")),
        root / "world" / "chunk.py",
        root / "world" / "physics.py",
        root / "world" / "mesher.py",
    )
    for path in targets:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in banned, f"Forbidden import {alias.name} in {path}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in banned, f"Forbidden import {node.module} in {path}"


# ---------------------------------------------------------------------------
# 2. world/chunk.py & world/physics.py 계약 검증
# ---------------------------------------------------------------------------


def test_world_get_water_surface_y_columns_and_bounds() -> None:
    world = _make_empty_chunk_world(coords=((0, 0), (-2, -3)))

    # 연속 물 기둥 (y=11..14 WATER, 10 SAND, 15.. AIR)
    world.set_block(4, 10, 4, BlockId.SAND, record_delta=False)
    for y in range(11, 15):
        world.set_block(4, y, 4, BlockId.WATER, record_delta=False)
    assert world.get_water_surface_y(4, 11, 4) == pytest.approx(14.0 + WATER_SURFACE_OFFSET)
    assert world.get_water_surface_y(4, 14, 4) == pytest.approx(14.84)
    assert world.get_water_surface_y(4, 15, 4) == pytest.approx(14.84)
    assert world.get_water_surface_y(4, 18, 4) == pytest.approx(14.84)
    assert world.get_water_surface_y(4, 10, 4) is None

    # 물 위 다리(고체 차단)
    world.set_block(6, 14, 4, BlockId.WATER, record_delta=False)
    world.set_block(6, 15, 4, BlockId.BRIDGE_PLANK, record_delta=False)
    assert world.get_water_surface_y(6, 16, 4) is None
    assert world.get_water_surface_y(6, 15, 4) is None
    assert world.get_water_surface_y(6, 14, 4) == pytest.approx(14.84)

    # 분리된 이중 수층 (10..11 WATER, 12 AIR, 13..14 WATER)
    for y in (10, 11, 13, 14):
        world.set_block(8, y, 4, BlockId.WATER, record_delta=False)
    assert world.get_water_surface_y(8, 10, 4) == pytest.approx(11.84)
    assert world.get_water_surface_y(8, 12, 4) == pytest.approx(11.84)
    assert world.get_water_surface_y(8, 13, 4) == pytest.approx(14.84)
    assert world.get_water_surface_y(8, 16, 4) == pytest.approx(14.84)

    # 마른 지면
    world.set_block(10, 15, 4, BlockId.GRASS, record_delta=False)
    assert world.get_water_surface_y(10, 15, 4) is None
    assert world.get_water_surface_y(10, 16, 4) is None
    assert world.get_water_surface_y(10, 21, 4) is None

    # 최상단 경계(WORLD_HEIGHT - 1) & 범위 밖
    world.set_block(12, WORLD_HEIGHT - 1, 4, BlockId.WATER, record_delta=False)
    assert world.get_water_surface_y(12, WORLD_HEIGHT - 1, 4) == pytest.approx(float(WORLD_HEIGHT - 1) + 0.84)
    assert world.get_water_surface_y(4, -1, 4) is None
    assert world.get_water_surface_y(4, WORLD_HEIGHT, 4) is None
    assert world.get_water_surface_y(4, 999, 4) is None

    # 음수 좌표 청크 경계
    world.set_block(-20, 13, -35, BlockId.WATER, record_delta=False)
    assert world.get_water_surface_y(-20, 13, -35) == pytest.approx(13.84)
    assert world.get_water_surface_y(-20, 16, -35) == pytest.approx(13.84)


def test_move_and_collide_detailed_dash_substepping_blocks_1block_wall() -> None:
    sy = 10
    # +X 벽
    wall_px = {(2, sy, 0), (2, sy + 1, 0)}

    def is_solid_px(x: int, y: int, z: int) -> bool:
        return y < sy or (x, y, z) in wall_px

    pos = Vec3(1.5, float(sy), 0.5)
    vel = Vec3(16.5, 0.0, 0.0)
    res = move_and_collide_detailed(pos, vel, 0.10, 0.31, 1.75, is_solid_px, was_on_ground=True)
    assert res.hit_x is True
    assert vel.x == 0.0
    assert pos.x <= 2.0 - 0.31
    assert not collides_aabb(pos, 0.31, 1.75, is_solid_px)

    # -X 벽
    wall_nx = {(-2, sy, 0), (-2, sy + 1, 0)}

    def is_solid_nx(x: int, y: int, z: int) -> bool:
        return y < sy or (x, y, z) in wall_nx

    pos_nx = Vec3(-0.5, float(sy), 0.5)
    vel_nx = Vec3(-16.5, 0.0, 0.0)
    res_nx = move_and_collide_detailed(pos_nx, vel_nx, 0.10, 0.31, 1.75, is_solid_nx, was_on_ground=True)
    assert res_nx.hit_x is True
    assert vel_nx.x == 0.0
    assert pos_nx.x >= -1.0 + 0.31
    assert not collides_aabb(pos_nx, 0.31, 1.75, is_solid_nx)

    # ±Z 벽
    wall_pz = {(0, sy, 2), (0, sy + 1, 2)}

    def is_solid_pz(x: int, y: int, z: int) -> bool:
        return y < sy or (x, y, z) in wall_pz

    pos_pz = Vec3(0.5, float(sy), 1.5)
    vel_pz = Vec3(0.0, 0.0, 16.5)
    res_pz = move_and_collide_detailed(pos_pz, vel_pz, 0.10, 0.31, 1.75, is_solid_pz, was_on_ground=True)
    assert res_pz.hit_z is True
    assert vel_pz.z == 0.0
    assert pos_pz.z <= 2.0 - 0.31
    assert not collides_aabb(pos_pz, 0.31, 1.75, is_solid_pz)

    wall_nz = {(0, sy, -2), (0, sy + 1, -2)}

    def is_solid_nz(x: int, y: int, z: int) -> bool:
        return y < sy or (x, y, z) in wall_nz

    pos_nz = Vec3(0.5, float(sy), -0.5)
    vel_nz = Vec3(0.0, 0.0, -16.5)
    res_nz = move_and_collide_detailed(pos_nz, vel_nz, 0.10, 0.31, 1.75, is_solid_nz, was_on_ground=True)
    assert res_nz.hit_z is True
    assert vel_nz.z == 0.0
    assert pos_nz.z >= -1.0 + 0.31
    assert not collides_aabb(pos_nz, 0.31, 1.75, is_solid_nz)

    # 극단 속도 (500 m/s): 서브스텝 상한 내에서도 1블록 벽 관통 없음
    pos_ext = Vec3(1.5, float(sy), 0.5)
    vel_ext = Vec3(500.0, 0.0, 0.0)
    res_ext = move_and_collide_detailed(pos_ext, vel_ext, 0.05, 0.31, 1.75, is_solid_px, was_on_ground=True)
    assert res_ext.hit_x is True
    assert pos_ext.x <= 2.0 - 0.31
    assert not collides_aabb(pos_ext, 0.31, 1.75, is_solid_px)


def test_move_and_collide_detailed_single_tick_speed_and_legacy_parity() -> None:
    sy = 10

    def flat_floor(x: int, y: int, z: int) -> bool:
        return y < sy

    # 단일 틱 버프 배율 정확히 2.0x (substeps == 1, 드리프트 없음)
    p1 = Vec3(0.5, float(sy), 0.5)
    v1 = Vec3(0.0, 0.0, 6.0)
    move_and_collide_detailed(p1, v1, 0.01, 0.31, 1.75, flat_floor, was_on_ground=True)

    p2 = Vec3(0.5, float(sy), 0.5)
    v2 = Vec3(0.0, 0.0, 12.0)
    move_and_collide_detailed(p2, v2, 0.01, 0.31, 1.75, flat_floor, was_on_ground=True)

    assert (p2.z - 0.5) / (p1.z - 0.5) == pytest.approx(2.0, rel=1e-12)
    assert v2.z / v1.z == pytest.approx(2.0, rel=1e-12)

    # 일반 걷기 0.05s 정확 변위
    p3 = Vec3(0.5, float(sy), 0.5)
    v3 = Vec3(6.0, 0.0, 0.0)
    r3 = move_and_collide_detailed(p3, v3, 0.05, 0.31, 1.75, flat_floor, was_on_ground=True)
    assert p3.x - 0.5 == pytest.approx(0.30, rel=1e-12)
    assert r3.on_ground is True

    # 레거시 6인자 move_and_collide 시그니처 및 1블록 STONE 벽 차단 유지
    wall = {(2, sy, 0)}

    def solid_with_wall(x: int, y: int, z: int) -> bool:
        return y < sy or (x, y, z) in wall

    pl = Vec3(1.6, float(sy), 0.5)
    vl = Vec3(6.0, 0.0, 0.0)
    on_g = move_and_collide(pl, vl, 0.05, 0.31, 1.75, solid_with_wall)
    assert isinstance(on_g, bool) and on_g is True
    assert vl.x == 0.0
    assert pl.x <= 2.0 - 0.31


def test_move_and_collide_detailed_selective_wood_stairs_step_up() -> None:
    sy = 10
    stairs = {(2, sy, 0), (0, sy, 2)}
    solids = set(stairs) | {(2, sy, 4)}

    def is_solid(x: int, y: int, z: int) -> bool:
        return y < sy or (x, y, z) in solids

    def step_query(x: int, y: int, z: int) -> bool:
        return (x, y, z) in stairs

    # X축 wood_stairs 자동 오르기 성공
    p_st = Vec3(1.65, float(sy), 0.5)
    v_st = Vec3(6.0, 0.0, 0.0)
    r_st = move_and_collide_detailed(
        p_st, v_st, 0.05, 0.31, 1.75, is_solid, was_on_ground=True, step_query=step_query
    )
    assert r_st.stepped_up is True
    assert r_st.hit_x is False
    assert r_st.on_ground is True
    assert p_st.y == pytest.approx(float(sy + 1))
    assert v_st.x > 0.0

    # 동일 step_query로 일반 STONE 블록(z=4) 접근 시 절대 오르지 않음
    p_wall = Vec3(1.65, float(sy), 4.5)
    v_wall = Vec3(6.0, 0.0, 0.0)
    r_wall = move_and_collide_detailed(
        p_wall, v_wall, 0.05, 0.31, 1.75, is_solid, was_on_ground=True, step_query=step_query
    )
    assert r_wall.stepped_up is False
    assert r_wall.hit_x is True
    assert v_wall.x == 0.0
    assert p_wall.y == pytest.approx(float(sy))
    assert p_wall.x <= 2.0 - 0.31

    # 목적지 머리 위 천장 차단
    solids_dest_ceil = set(solids) | {(2, sy + 2, 0)}
    p_dc = Vec3(1.65, float(sy), 0.5)
    v_dc = Vec3(6.0, 0.0, 0.0)
    r_dc = move_and_collide_detailed(
        p_dc, v_dc, 0.05, 0.31, 1.75,
        lambda x, y, z: y < sy or (x, y, z) in solids_dest_ceil,
        was_on_ground=True, step_query=step_query,
    )
    assert r_dc.stepped_up is False
    assert r_dc.hit_x is True
    assert p_dc.y == pytest.approx(float(sy))

    # 출발지 머리 위 천장 차단
    solids_src_ceil = set(solids) | {(1, sy + 2, 0)}
    p_sc = Vec3(1.65, float(sy), 0.5)
    v_sc = Vec3(6.0, 0.0, 0.0)
    r_sc = move_and_collide_detailed(
        p_sc, v_sc, 0.05, 0.31, 1.75,
        lambda x, y, z: y < sy or (x, y, z) in solids_src_ceil,
        was_on_ground=True, step_query=step_query,
    )
    assert r_sc.stepped_up is False
    assert r_sc.hit_x is True

    # 2블록 적층 계단(step_height=1.05 초과) 차단
    stairs_2 = {(2, sy, 0), (2, sy + 1, 0)}
    p_2 = Vec3(1.65, float(sy), 0.5)
    v_2 = Vec3(6.0, 0.0, 0.0)
    r_2 = move_and_collide_detailed(
        p_2, v_2, 0.05, 0.31, 1.75,
        lambda x, y, z: y < sy or (x, y, z) in stairs_2,
        was_on_ground=True,
        step_query=lambda x, y, z: (x, y, z) in stairs_2,
    )
    assert r_2.stepped_up is False
    assert r_2.hit_x is True

    # Z축 wood_stairs 자동 오르기 성공
    p_z = Vec3(0.5, float(sy), 1.65)
    v_z = Vec3(0.0, 0.0, 6.0)
    r_z = move_and_collide_detailed(
        p_z, v_z, 0.05, 0.31, 1.75, is_solid, was_on_ground=True, step_query=step_query
    )
    assert r_z.stepped_up is True
    assert r_z.hit_z is False
    assert p_z.y == pytest.approx(float(sy + 1))


def test_move_and_collide_detailed_ceiling_flush_and_landing_telemetry() -> None:
    sy = 10

    def with_ceiling(x: int, y: int, z: int) -> bool:
        return y < sy or (x == 0 and y == sy + 2 and z == 0)

    # 천장 충돌 시 밀착 정렬
    p_c = Vec3(0.5, float(sy), 0.5)
    v_c = Vec3(0.0, 8.4, 0.0)
    r_c = move_and_collide_detailed(p_c, v_c, 0.05, 0.31, 1.75, with_ceiling, was_on_ground=False)
    assert r_c.hit_ceiling is True
    assert v_c.y == 0.0
    assert r_c.on_ground is False
    assert r_c.landed is False
    assert (float(sy + 2) - 1.75 - 0.01) <= p_c.y < (float(sy + 2) - 1.75)
    assert not collides_aabb(p_c, 0.31, 1.75, with_ceiling)

    # 공중 낙하 착지 텔레메트리
    p_l = Vec3(0.5, float(sy) + 0.3, 0.5)
    v_l = Vec3(0.0, -14.5, 0.0)
    r_l = move_and_collide_detailed(p_l, v_l, 0.05, 0.31, 1.75, lambda x, y, z: y < sy, was_on_ground=False)
    assert r_l.on_ground is True
    assert r_l.landed is True
    assert r_l.land_speed == pytest.approx(14.5)
    assert v_l.y == 0.0
    assert p_l.y == pytest.approx(float(sy))

    # 이미 접지 상태에서는 landed=False
    p_g = Vec3(0.5, float(sy), 0.5)
    v_g = Vec3(0.0, -1.2, 0.0)
    r_g = move_and_collide_detailed(p_g, v_g, 0.05, 0.31, 1.75, lambda x, y, z: y < sy, was_on_ground=True)
    assert r_g.on_ground is True
    assert r_g.landed is False
    assert r_g.land_speed == 0.0

    # 미세 dt 상승 점프가 4cm 바닥 프로브에 삼켜지지 않음
    p_j = Vec3(0.5, float(sy), 0.5)
    v_j = Vec3(0.0, 8.4, 0.0)
    r_j = move_and_collide_detailed(p_j, v_j, 0.002, 0.31, 1.75, lambda x, y, z: y < sy, was_on_ground=False)
    assert r_j.on_ground is False
    assert r_j.landed is False


def test_move_and_collide_detailed_nonfinite_and_invalid_inputs_fail_closed() -> None:
    def flat_floor(x: int, y: int, z: int) -> bool:
        return y < 10

    sample_res = CollisionResult(on_ground=True)
    assert not hasattr(sample_res, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        sample_res.on_ground = False  # type: ignore[misc]

    bad_cases = [
        (Vec3(0.5, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), float("nan"), 0.31, 1.75),
        (Vec3(0.5, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), float("inf"), 0.31, 1.75),
        (Vec3(0.5, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), float("-inf"), 0.31, 1.75),
        (Vec3(0.5, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), -0.05, 0.31, 1.75),
        (Vec3(float("nan"), 10.0, 0.5), Vec3(1.0, 0.0, 0.0), 0.05, 0.31, 1.75),
        (Vec3(1e308, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), 0.05, 0.31, 1.75),
        (Vec3(0.5, 10.0, 0.5), Vec3(float("inf"), 0.0, 0.0), 0.05, 0.31, 1.75),
        (Vec3(0.5, 10.0, 0.5), Vec3(1e308, 0.0, 0.0), 0.05, 0.31, 1.75),
        (Vec3(0.5, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), 0.05, 0.0, 1.75),
        (Vec3(0.5, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), 0.05, -0.5, 1.75),
        (Vec3(0.5, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), 0.05, float("nan"), 1.75),
        (Vec3(0.5, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), 0.05, 1e308, 1.75),
        (Vec3(0.5, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), 0.05, 0.31, 0.0),
        (Vec3(0.5, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), 0.05, 0.31, -1.0),
        (Vec3(0.5, 10.0, 0.5), Vec3(1.0, 0.0, 0.0), 0.05, 0.31, float("nan")),
    ]
    for p, v, dt, hw, h in bad_cases:
        orig_x, orig_y, orig_z = p.x, p.y, p.z
        res = move_and_collide_detailed(p, v, dt, hw, h, flat_floor)
        assert isinstance(res, CollisionResult)
        assert math.isfinite(res.land_speed)
        if math.isfinite(orig_x) and math.isfinite(orig_y) and math.isfinite(orig_z):
            assert (p.x, p.y, p.z) == (orig_x, orig_y, orig_z)

    # dt == 0.0 은 현재 바닥 접지 여부만 안전하게 판별
    p_zero = Vec3(0.5, 10.0, 0.5)
    r_zero = move_and_collide_detailed(p_zero, Vec3(0.0, 0.0, 0.0), 0.0, 0.31, 1.75, flat_floor)
    assert r_zero.on_ground is True


def test_compute_submersion_profiles_and_edge_cases() -> None:
    world = _make_empty_chunk_world(coords=((0, 0), (-1, -1)))

    # 마른 땅
    world.set_block(2, 15, 2, BlockId.GRASS, record_delta=False)
    assert compute_submersion(Vec3(2.5, 16.0, 2.5), 1.75, world) == (0.0, None)

    # 깊은 수조 (y=10..14 WATER)
    for y in range(10, 15):
        world.set_block(5, y, 5, BlockId.WATER, record_delta=False)

    # 수면 위 공중
    assert compute_submersion(Vec3(5.5, 15.5, 5.5), 1.75, world) == (0.0, None)
    # 블록 14 내부지만 시각 수면(14.84) 위
    assert compute_submersion(Vec3(5.5, 14.90, 5.5), 1.75, world) == (0.0, None)

    # 얕은 1블록 물
    world.set_block(7, 13, 5, BlockId.SAND, record_delta=False)
    world.set_block(7, 14, 5, BlockId.WATER, record_delta=False)
    ratio_s, surf_s = compute_submersion(Vec3(7.5, 14.0, 5.5), 1.75, world)
    assert ratio_s == pytest.approx(0.84 / 1.75)
    assert surf_s == pytest.approx(14.84)

    # 가슴 깊이 부력 평형
    ratio_m, surf_m = compute_submersion(Vec3(5.5, 13.75, 5.5), 1.75, world)
    assert ratio_m == pytest.approx(1.09 / 1.75)
    assert surf_m == pytest.approx(14.84)

    # 완전 잠김
    ratio_d, surf_d = compute_submersion(Vec3(5.5, 11.0, 5.5), 1.75, world)
    assert ratio_d == pytest.approx(1.0)
    assert surf_d == pytest.approx(14.84)

    # 음수 좌표
    world.set_block(-4, 14, -6, BlockId.WATER, record_delta=False)
    ratio_n, surf_n = compute_submersion(Vec3(-3.2, 14.0, -5.8), 1.75, world)
    assert ratio_n == pytest.approx(0.84 / 1.75)
    assert surf_n == pytest.approx(14.84)

    # 비정상/비유한 입력
    assert compute_submersion(Vec3(float("nan"), 14.0, 5.5), 1.75, world) == (0.0, None)
    assert compute_submersion(Vec3(5.5, 14.0, 5.5), 0.0, world) == (0.0, None)
    assert compute_submersion(Vec3(1e308, 14.0, 5.5), 1.75, world) == (0.0, None)


def test_sample_water_wave_determinism_derivatives_and_huge_floats() -> None:
    # 결정론성
    assert sample_water_wave(3.5, -7.25, 12.4) == sample_water_wave(3.5, -7.25, 12.4)

    # 진폭/기울기 상한 검증
    for wx in (-25.3, -1.2, 0.0, 4.7, 19.8):
        for wz in (-14.1, 0.0, 3.3, 11.9):
            for t in (0.0, 0.75, 5.2, 100.0):
                h, sx, sz = sample_water_wave(wx, wz, t)
                assert abs(h) <= 0.073 + 1e-9
                assert abs(sx) <= 0.041
                assert abs(sz) <= 0.039

    # 중심 유한 차분 미분 일치 검증
    eps = 1e-5
    for wx, wz, t in ((0.0, 0.0, 0.0), (2.4, -3.7, 1.8), (-11.2, 6.5, 9.3)):
        _, sx, sz = sample_water_wave(wx, wz, t)
        num_sx = (sample_water_wave(wx + eps, wz, t)[0] - sample_water_wave(wx - eps, wz, t)[0]) / (2.0 * eps)
        num_sz = (sample_water_wave(wx, wz + eps, t)[0] - sample_water_wave(wx, wz - eps, t)[0]) / (2.0 * eps)
        assert num_sx == pytest.approx(sx, abs=1e-6)
        assert num_sz == pytest.approx(sz, abs=1e-6)

    # 극단 float (1e308) 오버플로우 없음
    h_big, sx_big, sz_big = sample_water_wave(1e308, -1e308, 1e308)
    assert math.isfinite(h_big) and abs(h_big) <= 0.073 + 1e-9
    assert math.isfinite(sx_big) and abs(sx_big) <= 0.041
    assert math.isfinite(sz_big) and abs(sz_big) <= 0.039

    # 비유한 입력은 (0.0, 0.0, 0.0)
    for args in (
        (float("nan"), 0.0, 0.0),
        (0.0, float("inf"), 0.0),
        (0.0, 0.0, float("-inf")),
    ):
        assert sample_water_wave(*args) == (0.0, 0.0, 0.0)


# ---------------------------------------------------------------------------
# 3. world/mesher.py 조명·바이옴·수면 인코딩·발광·식생 검증
# ---------------------------------------------------------------------------


def test_mesher_canopy_and_overhang_shadow_with_bleed() -> None:
    world = _make_empty_chunk_world()
    world.get_biome = lambda x, z: BiomeId.MEADOW_RIVER  # type: ignore[method-assign]
    for lz in range(CHUNK_SIZE):
        for lx in range(CHUNK_SIZE):
            world.set_block(lx, 10, lz, BlockId.GRASS, record_delta=False)

    buf_open = build_chunk_mesh(world, 0, 0)
    open_c = _find_top_face_colors(buf_open.solid, 8, 10, 8)
    assert len(open_c) == 4
    open_g = open_c[0][1]

    # 3x3 수관(LEAVES) 배치
    for lz in range(7, 10):
        for lx in range(7, 10):
            world.set_block(lx, 15, lz, BlockId.LEAVES, record_delta=False)
    buf_canopy = build_chunk_mesh(world, 0, 0)
    under_canopy_g = _find_top_face_colors(buf_canopy.solid, 8, 10, 8)[0][1]
    edge_bleed_g = _find_top_face_colors(buf_canopy.solid, 10, 10, 8)[0][1]
    open_edge_g = _find_top_face_colors(buf_open.solid, 10, 10, 8)[0][1]

    assert under_canopy_g / open_g == pytest.approx(0.72, abs=0.02)
    assert under_canopy_g < edge_bleed_g < open_edge_g

    # 3x3 고체 지붕(STONE) 교체 -> 수관보다 더 어두움
    for lz in range(7, 10):
        for lx in range(7, 10):
            world.set_block(lx, 15, lz, BlockId.STONE, record_delta=False)
    buf_overhang = build_chunk_mesh(world, 0, 0)
    overhang_g = _find_top_face_colors(buf_overhang.solid, 8, 10, 8)[0][1]
    assert overhang_g < under_canopy_g


def test_mesher_chunk_boundary_shadow_bleed_and_unloaded_neighbor_safety() -> None:
    world = _make_empty_chunk_world(coords=((0, 0),))
    world.get_biome = lambda x, z: BiomeId.MEADOW_RIVER  # type: ignore[method-assign]
    for lz in range(CHUNK_SIZE):
        for lx in range(CHUNK_SIZE):
            world.set_block(lx, 10, lz, BlockId.GRASS, record_delta=False)

    assert (1, 0) not in world.chunks
    buf_before = build_chunk_mesh(world, 0, 0)
    assert (1, 0) not in world.chunks
    before_g = _find_top_face_colors(buf_before.solid, 15, 10, 8)[0][1]

    # 인접 청크 (1, 0)을 로드하고 경계 바로 너머 (16, 15, 8)에 수관 배치
    world.chunks[(1, 0)] = Chunk(1, 0, bytearray(CHUNK_SIZE * CHUNK_SIZE * WORLD_HEIGHT))
    world.set_block(16, 10, 8, BlockId.GRASS, record_delta=False)
    world.set_block(16, 15, 8, BlockId.LEAVES, record_delta=False)

    buf_after = build_chunk_mesh(world, 0, 0)
    after_g = _find_top_face_colors(buf_after.solid, 15, 10, 8)[0][1]
    assert after_g < before_g


def test_mesher_micro_variation_deterministic_and_bounded() -> None:
    world = _make_empty_chunk_world()
    for lz in range(CHUNK_SIZE):
        for lx in range(CHUNK_SIZE):
            world.set_block(lx, 10, lz, BlockId.STONE, record_delta=False)

    buf1 = build_chunk_mesh(world, 0, 0)
    buf2 = build_chunk_mesh(world, 0, 0)
    assert buf1.solid.colors == buf2.solid.colors

    base_r = BLOCKS[BlockId.STONE].base_color[0] / 255.0
    ratios: list[float] = []
    for lz in range(2, 14):
        for lx in range(2, 14):
            cols = _find_top_face_colors(buf1.solid, lx, 10, lz)
            assert len(cols) == 4
            ratio = cols[0][0] / base_r
            assert 0.96 - 1e-6 <= ratio <= 1.04 + 1e-6
            ratios.append(ratio)

    assert len({round(r, 6) for r in ratios}) > 10


def test_mesher_biome_tinting_and_mock_world_fallback() -> None:
    def _sample_grass_rgb(biome: BiomeId) -> tuple[float, float, float]:
        w = _make_empty_chunk_world()
        w.get_biome = lambda x, z: biome  # type: ignore[method-assign]
        w.set_block(8, 10, 8, BlockId.GRASS, record_delta=False)
        w.set_block(5, 10, 5, BlockId.LEAVES, record_delta=False)
        buf = build_chunk_mesh(w, 0, 0)
        c = _find_top_face_colors(buf.solid, 8, 10, 8)[0]
        return c[0], c[1], c[2]

    meadow = _sample_grass_rgb(BiomeId.MEADOW_RIVER)
    forest = _sample_grass_rgb(BiomeId.FOREST)
    mountain = _sample_grass_rgb(BiomeId.ROCK_SNOW_MOUNTAIN)
    crystal = _sample_grass_rgb(BiomeId.ANCIENT_CRYSTAL)

    assert meadow[0] > forest[0] and meadow[1] > forest[1]
    assert (mountain[2] / mountain[1]) > (meadow[2] / meadow[1])
    assert (crystal[2] / crystal[1]) > (meadow[2] / meadow[1])

    # get_biome / generator가 없거나 예외를 던지는 목 월드 폴백 안전성
    class _MockWorldNoBiome:
        def __init__(self) -> None:
            self._chunk = Chunk(0, 0, bytearray(CHUNK_SIZE * CHUNK_SIZE * WORLD_HEIGHT))
            self._chunk.set(4, 10, 4, BlockId.GRASS)
            self._chunk.set(5, 10, 4, BlockId.LEAVES)

        def ensure_chunk(self, cx: int, cz: int) -> Chunk:
            return self._chunk

        def get_block_if_loaded(self, x: int, y: int, z: int) -> BlockId:
            return BlockId.AIR

    class _MockWorldBrokenBiome(_MockWorldNoBiome):
        def get_biome(self, x: int, z: int) -> BiomeId:
            raise ValueError("broken biome provider")

    for mock_w in (_MockWorldNoBiome(), _MockWorldBrokenBiome()):
        buf = build_chunk_mesh(mock_w, 0, 0)  # type: ignore[arg-type]
        assert len(buf.solid.vertices) > 0
        for r, g, b, a in buf.solid.colors:
            assert 0.0 <= r <= 1.0 and 0.0 <= g <= 1.0 and 0.0 <= b <= 1.0 and 0.0 <= a <= 1.0


def test_mesher_water_depth_gradient_shoreline_alpha_and_normals() -> None:
    world = _make_empty_chunk_world()
    # 얕은 물 (depth=1): (3, 14, 3) 옆 (2, 14, 3)에 고체 해안선, (4, 14, 3)는 공기(+X 측면 노출)
    world.set_block(2, 14, 3, BlockId.STONE, record_delta=False)
    world.set_block(3, 13, 3, BlockId.SAND, record_delta=False)
    world.set_block(3, 14, 3, BlockId.WATER, record_delta=False)

    # 깊은 개방 수면 (depth=4): 3x3 풀 중앙 (10, 11..14, 10)
    for lz in range(9, 12):
        for lx in range(9, 12):
            for y in range(11, 15):
                world.set_block(lx, y, lz, BlockId.WATER, record_delta=False)

    buf = build_chunk_mesh(world, 0, 0)
    w = buf.water
    assert len(w.vertices) == len(w.normals) == len(w.uvs) == len(w.colors)
    assert all(0 <= i < len(w.vertices) for tri in w.triangles for i in tri)

    # +X 측면 법선 계약 보존
    assert (1.0, 0.0, 0.0) in w.normals

    # 얕은 해안선 타일과 깊은 중앙 타일의 윗면 정점 추출
    shallow_top_cols: list[tuple[float, float, float, float]] = []
    deep_top_cols: list[tuple[float, float, float, float]] = []
    for i in range(0, len(w.vertices), 4):
        if w.normals[i] != (0.0, 1.0, 0.0):
            continue
        verts = w.vertices[i : i + 4]
        assert all(v[1] == pytest.approx(14.0 + WATER_SURFACE_OFFSET) for v in verts)
        min_x = min(v[0] for v in verts)
        min_z = min(v[2] for v in verts)
        if min_x == 3 and min_z == 3:
            shallow_top_cols = w.colors[i : i + 4]
        elif min_x == 10 and min_z == 10:
            deep_top_cols = w.colors[i : i + 4]

    assert len(shallow_top_cols) == 4
    assert len(deep_top_cols) == 4

    # 얕은 물이 깊은 물보다 밝은 청록
    assert shallow_top_cols[0][0] > deep_top_cols[0][0]
    assert shallow_top_cols[0][1] > deep_top_cols[0][1]

    # 개방 수면 알파 == 0.72, 해안선 인접 정점 알파 >= 0.88
    assert all(c[3] == pytest.approx(WATER_OPEN_ALPHA) for c in deep_top_cols)
    assert any(c[3] >= 0.88 for c in shallow_top_cols)
    assert any(c[3] == pytest.approx(WATER_OPEN_ALPHA) for c in shallow_top_cols)


def test_mesher_emissive_alpha_flag_and_color_clamping() -> None:
    world = _make_empty_chunk_world()
    # 개방 하늘 및 지붕 아래 CRYSTAL_ORE / CRYSTAL_BLOCK / STONE 배치
    world.set_block(4, 10, 4, BlockId.CRYSTAL_ORE, record_delta=False)
    world.set_block(6, 10, 4, BlockId.CRYSTAL_BLOCK, record_delta=False)
    world.set_block(8, 10, 4, BlockId.STONE, record_delta=False)

    # 지붕 없이 측정
    buf_open = build_chunk_mesh(world, 0, 0)
    ore_open = _find_top_face_colors(buf_open.solid, 4, 10, 4)
    cblk_open = _find_top_face_colors(buf_open.solid, 6, 10, 4)
    stone_open = _find_top_face_colors(buf_open.solid, 8, 10, 4)
    assert all(c[3] == pytest.approx(EMISSIVE_ALPHA) for c in ore_open)
    assert all(c[3] == pytest.approx(EMISSIVE_ALPHA) for c in cblk_open)
    assert all(c[3] == pytest.approx(1.0) for c in stone_open)

    # 위에 고체 지붕 설치 후에도 발광 블록은 어두워지지 않음
    for lx in range(3, 10):
        for lz in range(3, 6):
            world.set_block(lx, 15, lz, BlockId.STONE, record_delta=False)
    buf_roof = build_chunk_mesh(world, 0, 0)
    ore_roof = _find_top_face_colors(buf_roof.solid, 4, 10, 4)
    cblk_roof = _find_top_face_colors(buf_roof.solid, 6, 10, 4)
    stone_roof = _find_top_face_colors(buf_roof.solid, 8, 10, 4)
    assert ore_roof == ore_open
    assert cblk_roof == cblk_open
    assert stone_roof[0][0] < stone_open[0][0]

    for r, g, b, a in buf_roof.solid.colors:
        assert 0.0 <= r <= 1.0 and 0.0 <= g <= 1.0 and 0.0 <= b <= 1.0
        assert a in (EMISSIVE_ALPHA, 1.0)


def test_mesher_rich_botanicals_flower_patch_and_berry_bush() -> None:
    # 1) FLOWER_PATCH 검증 (경량화 -86%: 44 정점, 18 삼각형, 단위 복셀 내부)
    observed_petal_hues: set[tuple[int, int, int]] = set()
    for lx in range(1, 9):
        world = _make_empty_chunk_world()
        world.set_block(lx, 10, 5, BlockId.FLOWER_PATCH, record_delta=False)
        buf = build_chunk_mesh(world, 0, 0)
        s = buf.solid
        assert len(s.vertices) == 44
        assert len(s.triangles) == 18
        assert len(s.vertices) == len(s.normals) == len(s.uvs) == len(s.colors)
        assert all(0 <= i < len(s.vertices) for tri in s.triangles for i in tri)
        for vx, vy, vz in s.vertices:
            assert lx <= vx <= lx + 1.0
            assert 10.0 <= vy <= 10.60
            assert 5.0 <= vz <= 6.0
        assert all(c[3] == pytest.approx(1.0) for c in s.colors)
        assert any(c[1] > c[0] and c[1] > c[2] for c in s.colors)  # 녹색 줄기/잎
        bright_petals = [c for c in s.colors if max(c[0], c[1], c[2]) > 0.7]
        assert len(bright_petals) >= 20
        for r, g, b, _ in bright_petals:
            observed_petal_hues.add((round(r * 10), round(g * 10), round(b * 10)))

    assert len(observed_petal_hues) >= 3

    # 2) BERRY_BUSH 검증 (경량화 -82%: 36 정점, 18 삼각형)
    world_b = _make_empty_chunk_world()
    world_b.set_block(6, 10, 6, BlockId.BERRY_BUSH, record_delta=False)
    buf_b = build_chunk_mesh(world_b, 0, 0)
    sb = buf_b.solid
    assert len(sb.vertices) == 36
    assert len(sb.triangles) == 18
    assert len(sb.vertices) == len(sb.normals) == len(sb.uvs) == len(sb.colors)
    assert all(0 <= i < len(sb.vertices) for tri in sb.triangles for i in tri)
    for vx, vy, vz in sb.vertices:
        assert 6.0 <= vx <= 7.0
        assert 10.0 <= vy <= 10.90
        assert 6.0 <= vz <= 7.0
    assert all(c[3] == pytest.approx(1.0) for c in sb.colors)
    red_verts = [c for c in sb.colors if c[0] > 0.6 and c[0] > c[1] * 2.0]
    assert len(red_verts) >= 16

    # 3) _append_decor_cross 5인자 하위 호환 직접 호출 확인
    direct_mesh = ChunkMeshData()
    _append_decor_cross(direct_mesh, 2, 10, 3, BlockId.FLOWER_PATCH)
    assert len(direct_mesh.vertices) == 44


# ---------------------------------------------------------------------------
# 4. Iteration 2 엣지케이스 회귀 검증
# ---------------------------------------------------------------------------


def test_jump_into_wood_stairs_no_superjump_and_never_midair_on_ground() -> None:
    sy = 10
    stairs = {(2, sy, 0), (0, sy, 2)}

    def is_solid(x: int, y: int, z: int) -> bool:
        return y < sy or (x, y, z) in stairs

    def step_query(x: int, y: int, z: int) -> bool:
        return (x, y, z) in stairs

    # X축 점프 진입 (다양한 dt)
    for dt in (0.01, 0.02, 0.03, 0.05):
        p = Vec3(1.65, float(sy), 0.5)
        v = Vec3(6.0, 8.4, 0.0)
        r = move_and_collide_detailed(
            p, v, dt, 0.31, 1.75, is_solid, was_on_ground=True, step_query=step_query
        )
        assert r.stepped_up is False
        assert r.hit_x is True
        assert r.on_ground is False
        assert v.x == 0.0
        assert v.y == pytest.approx(8.4)
        assert p.y == pytest.approx(float(sy) + 8.4 * dt)

    # Z축 점프 진입
    p_z = Vec3(0.5, float(sy), 1.65)
    v_z = Vec3(0.0, 8.4, 6.0)
    r_z = move_and_collide_detailed(
        p_z, v_z, 0.03, 0.31, 1.75, is_solid, was_on_ground=True, step_query=step_query
    )
    assert r_z.stepped_up is False
    assert r_z.hit_z is True
    assert r_z.on_ground is False
    assert p_z.y == pytest.approx(float(sy) + 8.4 * 0.03)

    # 천장 동시 존재 시 on_ground와 hit_ceiling 동시 True 불가
    def is_solid_with_ceil(x: int, y: int, z: int) -> bool:
        return is_solid(x, y, z) or (x in (1, 2) and y == sy + 2 and z == 0)

    p_c = Vec3(1.65, float(sy), 0.5)
    v_c = Vec3(6.0, 8.4, 0.0)
    r_c = move_and_collide_detailed(
        p_c, v_c, 0.05, 0.31, 1.75, is_solid_with_ceil, was_on_ground=True, step_query=step_query
    )
    assert r_c.stepped_up is False
    assert r_c.hit_ceiling is True
    assert r_c.on_ground is False

    # 1틱 중력 누적 상태(vel.y = -2.4)에서의 정상 보행은 여전히 계단 오르기 성공 + vel.y == 0.0
    p_walk = Vec3(1.65, float(sy), 0.5)
    v_walk = Vec3(6.0, -2.4, 0.0)
    r_walk = move_and_collide_detailed(
        p_walk, v_walk, 0.05, 0.31, 1.75, is_solid, was_on_ground=True, step_query=step_query
    )
    assert r_walk.stepped_up is True
    assert r_walk.on_ground is True
    assert r_walk.landed is False
    assert r_walk.land_speed == 0.0
    assert v_walk.y == 0.0
    assert p_walk.y == pytest.approx(float(sy + 1))


def test_step_up_on_x_then_slide_off_stair_edge_on_z_is_airborne() -> None:
    sy = 10
    stairs = {(2, sy, 0)}

    def is_solid(x: int, y: int, z: int) -> bool:
        return y < sy or (x, y, z) in stairs

    def step_query(x: int, y: int, z: int) -> bool:
        return (x, y, z) in stairs

    p = Vec3(1.65, float(sy), 1.05)
    v = Vec3(5.0, 0.0, 5.0)
    r = move_and_collide_detailed(
        p, v, 0.06, 0.31, 1.75, is_solid, was_on_ground=True, step_query=step_query
    )
    assert r.stepped_up is True
    assert r.on_ground is False
    assert p.y == pytest.approx(float(sy + 1))
    assert not collides_aabb(Vec3(p.x, p.y - 0.04, p.z), 0.31, 1.75, is_solid)


def test_fast_fall_near_floor_into_wood_stairs_side_lands_without_step_up() -> None:
    sy = 10
    stairs = {(2, sy, 0)}

    def is_solid(x: int, y: int, z: int) -> bool:
        return y < sy or (x, y, z) in stairs

    def step_query(x: int, y: int, z: int) -> bool:
        return (x, y, z) in stairs

    for fall_vy in (-15.0, -18.0):
        p = Vec3(1.65, float(sy) + 0.05, 0.5)
        v = Vec3(6.0, fall_vy, 0.0)
        r = move_and_collide_detailed(
            p, v, 0.05, 0.31, 1.75, is_solid, was_on_ground=False, step_query=step_query
        )
        assert r.stepped_up is False
        assert r.on_ground is True
        assert r.landed is True
        assert r.land_speed >= abs(fall_vy) - 0.1
        assert v.y == 0.0
        assert p.y == pytest.approx(float(sy))


def test_ground_probe_landing_catch_zeros_vy_and_snaps_pos_y() -> None:
    def flat_floor(x: int, y: int, z: int) -> bool:
        return y <= 9

    p = Vec3(0.5, 10.92, 0.5)
    v = Vec3(0.0, -18.0, 0.0)
    r = move_and_collide_detailed(p, v, 0.05, 0.35, 1.75, flat_floor, was_on_ground=False)
    assert r.on_ground is True
    assert r.landed is True
    assert r.land_speed >= 17.9
    assert v.y == 0.0
    assert p.y == pytest.approx(10.0)

    # 절벽 가장자리에서 바닥 프로브로 착지한 뒤 다음 틱에 절벽 밖으로 걸어 나가도 -18 m/s 추락 금지
    def ledge_floor(x: int, y: int, z: int) -> bool:
        return y <= 9 and x <= 0

    p2 = Vec3(1.24, 10.92, 0.5)
    v2 = Vec3(2.0, -18.0, 0.0)
    r1 = move_and_collide_detailed(p2, v2, 0.05, 0.35, 1.75, ledge_floor, was_on_ground=False)
    assert r1.on_ground is True
    assert r1.landed is True
    assert r1.land_speed >= 17.9
    assert v2.y == 0.0
    assert p2.y == pytest.approx(10.0)

    v2.x = 6.0
    r2 = move_and_collide_detailed(p2, v2, 0.05, 0.35, 1.75, ledge_floor, was_on_ground=r1.on_ground)
    assert r2.on_ground is False
    assert v2.y == 0.0
    assert p2.y == pytest.approx(10.0)


def test_collides_aabb_ultra_thin_half_width_on_integer_plane() -> None:
    def wall_x5(x: int, y: int, z: int) -> bool:
        return x == 5

    assert collides_aabb(Vec3(5.0, 10.0, 0.5), 5e-5, 1.75, wall_x5) is True
    assert collides_aabb(Vec3(5.0 - 5e-5, 10.0, 0.5), 5e-5, 1.75, wall_x5) is False
    assert collides_aabb(Vec3(5.5, 10.0, 0.5), 0.2, 5e-5, lambda x, y, z: y == 10) is True


def test_get_water_surface_y_rejects_hostile_floats() -> None:
    world = _make_empty_chunk_world()
    world.set_block(4, 14, 4, BlockId.WATER, record_delta=False)
    for bad_coord in (
        (float("nan"), 14, 4),
        (4, float("nan"), 4),
        (4, 14, float("nan")),
        (1.5, 14, 4),
        (4, 14.5, 4),
        (4, 14, 4.0),
        (float("inf"), 14, 4),
        (True, 14, 4),
    ):
        assert world.get_water_surface_y(*bad_coord) is None  # type: ignore[arg-type]


def test_get_surface_material_rejects_float_coercion() -> None:
    for bad_float in (0.0, 1.0, 6.0, 1.5, float("nan"), float("inf"), float("-inf")):
        mat = get_surface_material(bad_float)  # type: ignore[arg-type]
        assert mat.name == "stone"
        assert mat.friction == pytest.approx(1.0)


def test_mesher_runtime_error_biome_duck_typed_neighbor_and_out_of_range_bytes() -> None:
    class _MinimalChunk:
        def __init__(self, blocks: dict[tuple[int, int, int], BlockId]) -> None:
            self._map = dict(blocks)
            self.dirty = True

        def get(self, lx: int, y: int, lz: int) -> BlockId:
            return self._map.get((lx, y, lz), BlockId.AIR)

    class _DuckWorld:
        def __init__(self, chunks: dict[tuple[int, int], _MinimalChunk]) -> None:
            self.chunks = chunks

        def ensure_chunk(self, cx: int, cz: int) -> _MinimalChunk:
            return self.chunks[(cx, cz)]

        def get_block_if_loaded(self, wx: int, wy: int, wz: int) -> BlockId:
            return BlockId.AIR

        def get_biome(self, x: int, z: int) -> BiomeId:
            raise RuntimeError("simulated biome lookup failure")

    # 1) 이웃 청크 없이 먼저 메싱 -> RuntimeError 폴백 + (15,10,8) +X 면 노출
    c0 = _MinimalChunk({(15, 10, 8): BlockId.GRASS})
    w_solo = _DuckWorld({(0, 0): c0})
    buf_solo = build_chunk_mesh(w_solo, 0, 0)  # type: ignore[arg-type]
    assert list(w_solo.chunks.keys()) == [(0, 0)]
    solo_px_faces = [
        i for i in range(0, len(buf_solo.solid.vertices), 4)
        if buf_solo.solid.normals[i] == (1.0, 0.0, 0.0)
    ]
    assert len(solo_px_faces) == 1
    solo_top_g = _find_top_face_colors(buf_solo.solid, 15, 10, 8)[0][1]

    # 2) .blocks 없는 덕타이핑 이웃 청크 (1, 0) 로드 -> +X 면 컬링 + 수관 그림자 블리드 유지
    c1 = _MinimalChunk({
        (0, 10, 8): BlockId.STONE,
        (0, 15, 8): BlockId.LEAVES,
    })
    w_pair = _DuckWorld({(0, 0): c0, (1, 0): c1})
    buf_pair = build_chunk_mesh(w_pair, 0, 0)  # type: ignore[arg-type]
    assert set(w_pair.chunks.keys()) == {(0, 0), (1, 0)}
    pair_px_faces = [
        i for i in range(0, len(buf_pair.solid.vertices), 4)
        if buf_pair.solid.normals[i] == (1.0, 0.0, 0.0)
    ]
    assert len(pair_px_faces) == 0
    pair_top_g = _find_top_face_colors(buf_pair.solid, 15, 10, 8)[0][1]
    assert pair_top_g < solo_top_g

    # 3) Z축 청크 경계 간 꽃 군락 wz 해시 비주기성 확인
    w_z = _make_empty_chunk_world(coords=((0, 0), (0, 1)))
    w_z.get_biome = lambda x, z: BiomeId.MEADOW_RIVER  # type: ignore[method-assign]
    w_z.set_block(4, 10, 5, BlockId.FLOWER_PATCH, record_delta=False)
    w_z.set_block(4, 10, 21, BlockId.FLOWER_PATCH, record_delta=False)
    buf_z0 = build_chunk_mesh(w_z, 0, 0)
    buf_z1 = build_chunk_mesh(w_z, 0, 1)
    assert buf_z0.solid.vertices != buf_z1.solid.vertices or buf_z0.solid.colors != buf_z1.solid.colors

    # 4) 임의의 범위 밖 바이트(255)가 있어도 IndexError 없이 안전하게 무시
    w_bad = _make_empty_chunk_world()
    raw = w_bad.chunks[(0, 0)].blocks
    raw[(10 * CHUNK_SIZE + 5) * CHUNK_SIZE + 5] = 255
    raw[(10 * CHUNK_SIZE + 5) * CHUNK_SIZE + 6] = int(BlockId.STONE)
    buf_bad = build_chunk_mesh(w_bad, 0, 0)
    assert len(buf_bad.solid.vertices) > 0
