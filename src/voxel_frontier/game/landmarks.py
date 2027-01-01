"""바이옴별 고대 유적 생성(지형 안전/기둥 접지/상공 정화) 및 근접 발견 모듈.

Spec: spec.md §14, PROJECT.md §3 #11
"""

from __future__ import annotations

from collections import deque
import math
from typing import TYPE_CHECKING

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.math_utils import hash2i
from voxel_frontier.core.types import (
    BiomeId,
    BlockId,
    CHUNK_SIZE,
    ItemStack,
    StructureInstance,
    WORLD_HEIGHT,
)
from voxel_frontier.data.catalog import tr
from voxel_frontier.game.inventory import make_empty_chest

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import SimulationEngine


LANDMARK_DISCOVERY_RADIUS: float = 18.0
LANDMARK_MIN_SPAWN_DIST: float = 28.0
LANDMARK_SETTLEMENT_MARGIN: int = 6

_CORNER_OFFSETS: tuple[tuple[int, int], ...] = ((-2, -2), (2, -2), (-2, 2), (2, 2))
_LOG_BLOCKS: frozenset[BlockId] = frozenset(
    (
        BlockId.WOOD_LOG,
        BlockId.PINE_LOG,
        BlockId.FROST_LOG,
        BlockId.CRYSTAL_LOG,
    )
)


def _conflicts_with_settlement_or_road(plan: object | None, wx: int, wz: int) -> bool:
    """유적 중심 (wx, wz)가 안전지대 내부이거나 거점 부지·도로로부터 6블록 이내인지 판정한다."""
    if plan is None:
        return False
    is_safe = getattr(plan, "is_in_safe_zone", None)
    if callable(is_safe) and is_safe(float(wx), float(wz)):
        return True
    for rec in getattr(plan, "settlements", ()):
        fp_limit = int(rec.footprint_radius) + LANDMARK_SETTLEMENT_MARGIN
        if abs(wx - int(rec.center_x)) <= fp_limit and abs(wz - int(rec.center_z)) <= fp_limit:
            return True
    road_kind = getattr(plan, "road_cell_kind", None)
    if callable(road_kind):
        r = LANDMARK_SETTLEMENT_MARGIN
        r2 = r * r
        for dz in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if dx * dx + dz * dz <= r2 and road_kind(wx + dx, wz + dz) is not None:
                    return True
    return False

# 바이옴별 차별화된 보물 상자 전리품 (초원 유적에서 철 광석 초반 스킵 제거, v0.8.1 신규 3광석 보조 공급)
BIOME_LOOT_TABLES: dict[BiomeId, tuple[tuple[str, int], ...]] = {
    BiomeId.MEADOW_RIVER: (("berry", 5), ("wheat_seed", 4), ("fiber", 4), ("coal", 3)),
    BiomeId.FOREST: (("wood_log", 6), ("copper_ore", 3), ("tin_ore", 3), ("raw_meat", 2), ("slime_gel", 3)),
    BiomeId.ROCK_SNOW_MOUNTAIN: (("iron_ingot", 4), ("silver_ore", 3), ("coal", 6), ("hp_potion", 2), ("cobblestone", 8)),
    BiomeId.ANCIENT_CRYSTAL: (("crystal_shard", 4), ("rune_stone_ore", 3), ("power_elixir", 1), ("ration", 2), ("crystal_block", 1)),
}


def _set_block_dirty(sim: SimulationEngine, x: int, y: int, z: int, bid: BlockId) -> None:
    if not (1 <= y < WORLD_HEIGHT):
        return
    if sim.world.get_block(x, y, z) == bid:
        return
    sim.world.set_block(x, y, z, bid, record_delta=True)
    sim._mark_chunk_dirty_for_pos(x, z)


def _build_biome_ruin(
    sim: SimulationEngine,
    biome: BiomeId,
    wx: int,
    sy: int,
    wz: int,
    cx: int,
    cz: int,
    ground_ys: dict[tuple[int, int], int],
) -> None:
    """바이옴 특성에 맞는 기둥·장식·횃불 구조를 짓고 경사면 기둥을 바닥까지 접지한다."""
    if biome == BiomeId.ANCIENT_CRYSTAL:
        base_bid = BlockId.SLATE_STONE
        heights = {(-2, -2): 2, (2, -2): 2, (-2, 2): 2, (2, 2): 2}
        cap_bid: BlockId | None = BlockId.CRYSTAL_BLOCK
        torch_dy = 3
    elif biome == BiomeId.ROCK_SNOW_MOUNTAIN:
        base_bid = BlockId.COBBLESTONE
        heights = {(-2, -2): 3, (2, -2): 3, (-2, 2): 3, (2, 2): 3}
        cap_bid = BlockId.STONE
        torch_dy = 3
    elif biome == BiomeId.FOREST:
        base_bid = BlockId.COBBLESTONE
        heights = {(-2, -2): 2, (2, -2): 2, (-2, 2): 2, (2, 2): 2}
        cap_bid = BlockId.WOOD_LOG
        torch_dy = 3
    else:
        base_bid = BlockId.COBBLESTONE
        heights = {(-2, -2): 2, (2, -2): 1, (-2, 2): 1, (2, 2): 2}
        cap_bid = None
        torch_dy = 2

    for ox, oz in _CORNER_OFFSETS:
        px, pz = wx + ox, wz + oz
        # 경사/절벽 아래로 기둥을 접지해 공중 부유를 방지
        start_y = max(1, min(sy, ground_ys[(ox, oz)]))
        for gy in range(start_y, sy):
            _set_block_dirty(sim, px, gy, pz, base_bid)
        h = heights[(ox, oz)]
        for dy in range(h):
            bid = cap_bid if (cap_bid is not None and biome == BiomeId.ROCK_SNOW_MOUNTAIN and dy == h - 1) else base_bid
            _set_block_dirty(sim, px, sy + dy, pz, bid)
        if cap_bid is not None and biome != BiomeId.ROCK_SNOW_MOUNTAIN:
            _set_block_dirty(sim, px, sy + h, pz, cap_bid)

    ty = sy + torch_dy
    if 1 <= ty < WORLD_HEIGHT:
        torch_id = f"lt_{cx}_{cz}"
        sim.structures[(wx + 2, ty, wz + 2)] = StructureInstance(
            torch_id, "torch", wx + 2, ty, wz + 2, hp=40, max_hp=40
        )


def populate_chunk_landmarks(sim: SimulationEngine, added_chunks: list[tuple[int, int]]) -> None:
    """새로 로드된 청크 중 조건을 만족하는 지형에 바이옴별 유적과 보물 상자를 배치한다."""
    plan = getattr(sim.world, "settlement_plan", None)
    for cx, cz in added_chunks:
        ckey = f"{cx},{cz}"
        if ckey in sim.claimed_landmarks:
            continue
        wx = cx * CHUNK_SIZE + CHUNK_SIZE // 2
        wz = cz * CHUNK_SIZE + CHUNK_SIZE // 2
        if math.hypot(wx, wz) < LANDMARK_MIN_SPAWN_DIST:
            continue
        if hash2i(cx, cz, sim.meta.seed + 4099) % 10 != 0:
            continue
        if _conflicts_with_settlement_or_road(plan, wx, wz):
            continue
        sy = sim.world.get_terrain_surface_y(wx, wz)
        if sy < 1 or sy >= WORLD_HEIGHT - 6 or sim.world.is_water(wx, sy, wz):
            continue

        ground_ys = {
            (ox, oz): sim.world.get_terrain_surface_y(wx + ox, wz + oz)
            for ox, oz in _CORNER_OFFSETS
        }
        # 나무·잎사귀·돌출 지형 간섭 제거를 위해 상공 5x5x8 공간을 정화
        top_y = min(WORLD_HEIGHT, sy + 8)
        erased_trunks: dict[tuple[int, int], int] = {}
        for dz in range(-2, 3):
            for dx in range(-2, 3):
                tx, tz = wx + dx, wz + dz
                max_log_y = -1
                for y in range(sy, top_y):
                    if sim.world.get_block(tx, y, tz) in _LOG_BLOCKS:
                        max_log_y = y
                    _set_block_dirty(sim, tx, y, tz, BlockId.AIR)
                if max_log_y >= 0:
                    cur_y = max_log_y
                    if max_log_y == top_y - 1:
                        y = top_y
                        while y < WORLD_HEIGHT and sim.world.get_block(tx, y, tz) in _LOG_BLOCKS:
                            _set_block_dirty(sim, tx, y, tz, BlockId.AIR)
                            cur_y = y
                            y += 1
                    erased_trunks[(tx, tz)] = cur_y

        # 잘린 줄기 주변 수관 중 생존한 원목 블록과 6-연결되지 않은 고아 잎사귀만 제거
        if erased_trunks:
            candidates: set[tuple[int, int, int]] = set()
            max_erased_top = 0
            for (tx, tz), top_log_y in erased_trunks.items():
                if top_log_y > max_erased_top:
                    max_erased_top = top_log_y
                for cy in range(max(sy, top_log_y - 1), min(WORLD_HEIGHT, top_log_y + 3)):
                    radius = 2 if cy <= top_log_y else 1
                    for cdz in range(-radius, radius + 1):
                        for cdx in range(-radius, radius + 1):
                            lx, lz = tx + cdx, tz + cdz
                            if sim.world.get_block_if_loaded(lx, cy, lz) == BlockId.LEAVES:
                                candidates.add((lx, cy, lz))
            if candidates:
                min_x, max_x = wx - 8, wx + 8
                min_z, max_z = wz - 8, wz + 8
                min_y = max(1, sy - 1)
                max_y = min(WORLD_HEIGHT, max_erased_top + 6)
                queue: deque[tuple[int, int, int]] = deque()
                reachable: set[tuple[int, int, int]] = set()
                for y in range(min_y, max_y):
                    for z in range(min_z, max_z + 1):
                        for x in range(min_x, max_x + 1):
                            if sim.world.get_block_if_loaded(x, y, z) in _LOG_BLOCKS:
                                queue.append((x, y, z))
                while queue:
                    cx0, cy0, cz0 = queue.popleft()
                    for dx0, dy0, dz0 in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                        nx0, ny0, nz0 = cx0 + dx0, cy0 + dy0, cz0 + dz0
                        if not (min_x <= nx0 <= max_x and min_z <= nz0 <= max_z and min_y <= ny0 < max_y):
                            continue
                        coord = (nx0, ny0, nz0)
                        if coord in reachable:
                            continue
                        if sim.world.get_block_if_loaded(nx0, ny0, nz0) == BlockId.LEAVES:
                            reachable.add(coord)
                            queue.append(coord)
                for lx, ly, lz in candidates:
                    if (lx, ly, lz) not in reachable:
                        _set_block_dirty(sim, lx, ly, lz, BlockId.AIR)

        sim.claimed_landmarks.add(ckey)
        biome = sim.world.get_biome(wx, wz)
        _build_biome_ruin(sim, biome, wx, sy, wz, cx, cz, ground_ys)

        chest_id = f"loot_{cx}_{cz}"
        sim.structures[(wx, sy, wz)] = StructureInstance(
            chest_id, "chest", wx, sy, wz, hp=180, max_hp=180
        )
        slots = make_empty_chest()
        loot = BIOME_LOOT_TABLES.get(biome, BIOME_LOOT_TABLES[BiomeId.MEADOW_RIVER])
        for idx, (iid, qty) in enumerate(loot):
            slots[idx] = ItemStack(iid, qty)
        sim.chests[chest_id] = slots


def _is_valid_xz(x: object, z: object) -> bool:
    if isinstance(x, bool) or isinstance(z, bool):
        return False
    if not isinstance(x, (int, float)) or not isinstance(z, (int, float)):
        return False
    try:
        fx, fz = float(x), float(z)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(fx) and math.isfinite(fz) and max(abs(fx), abs(fz)) <= 1e7


def update_landmark_discovery(
    sim: SimulationEngine,
    events: list[GameEvent],
    radius: float = LANDMARK_DISCOVERY_RADIUS,
) -> None:
    """플레이어가 유적 보물 상자 근처에 접근했을 때 1회 발견 알림을 발행한다."""
    if isinstance(radius, bool) or not isinstance(radius, (int, float)):
        return
    try:
        rad = float(radius)
    except (TypeError, ValueError, OverflowError):
        return
    if not math.isfinite(rad) or rad <= 0.0:
        return
    p = sim.player
    if not _is_valid_xz(p.pos.x, p.pos.z):
        return
    px, pz = float(p.pos.x), float(p.pos.z)
    for st in sim.structures.values():
        if not st.struct_id.startswith("loot_"):
            continue
        if not _is_valid_xz(st.x, st.z):
            continue
        try:
            cx_s, cz_s = st.struct_id[5:].rsplit("_", 1)
            ckey = f"{int(cx_s)},{int(cz_s)}"
        except ValueError:
            continue
        if ckey in p.discovered_landmarks:
            continue
        if math.hypot(float(st.x) + 0.5 - px, float(st.z) + 0.5 - pz) <= rad:
            p.discovered_landmarks.append(ckey)
            events.append(make_event(EventKind.TOAST, text=tr("toast.landmark_found", x=st.x, z=st.z)))
