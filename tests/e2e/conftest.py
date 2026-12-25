"""E2E 테스트 공용 픽스처, 격리 환경, 시드 4242 좌표 및 청크 복사 캐시.

`LOAD_RADIUS=3` 실제 동작을 그대로 유지하면서 결정론적 청크 버퍼만 세션 단위로
불변 `bytes` 캐싱해 매 호출마다 새 `bytearray` 복사본을 반환한다.
원시 생성기 검증 테스트는 `@pytest.mark.uncached_world` 마커로 캐시를 우회한다.
"""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from voxel_frontier.core.events import GameEvent
from voxel_frontier.core.types import (
    CURRENT_SCHEMA_VERSION,
    InputState,
    ItemStack,
    StructureInstance,
    WorldMeta,
)
from voxel_frontier.data.catalog import STRUCTURES
from voxel_frontier.game.save_store import WorldSnapshot
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.world.generator import WorldGenerator

# 시드 4242 검증 기준 좌표 (TEST_INFRA.md §3)
DEFAULT_SEED = 4242
SEED_4242_SPAWN_Y = 17
SEED_4242_INITIAL_LANDMARKS = (
    "-2,2",
    "-3,-3",
    "1,2",
    "2,-2",
    "2,-3",
    "2,1",
    "3,0",
    "3,1",
)
SEED_4242_TREE_RUIN_POS = (-40, -40)
SEED_4242_BIOME_DRY_POS = {
    "meadow_river": (0, 0),
    "forest": (18, 2),
    "rock_snow_mountain": (22, -8),
    "ancient_crystal": (-60, 66),
}
SEED_4242_LANDMARK_CHUNKS = {
    "meadow_river": ((2, -2), (40, -24)),
    "forest": ((2, 1), (40, 24)),
    "rock_snow_mountain": ((-8, -9), (-120, -136)),
    "ancient_crystal": ((-13, -14), (-200, -216)),
}
SEED_4242_WATER_SURFACE = (-6, 14, 3)
SEED_4242_WATER_SURFACE_ALT = (6, 14, -3)
SEED_4242_TREE_TRUNK = (2, 17, -4)
SEED_4242_SNOW_PEAK = (-96, -52)
SEED_4242_ORES = {
    "copper": (0, 1, 0),
    "iron": (10, 1, 2),
    "coal": (1, 1, 6),
}

_ORIG_GENERATE_CHUNK_BLOCKS = WorldGenerator.generate_chunk_blocks
_ORIG_GENERATE_CHUNK_DATA = WorldGenerator.generate_chunk_data
_CHUNK_CACHE: dict[tuple[int, int, int], bytes] = {}
_CHUNK_DATA_CACHE: dict[tuple[int, int, int], tuple[bytes, tuple[Any, ...], tuple[int, ...]]] = {}
_CACHE_BYPASS = False


def _cached_generate_chunk_data(self: WorldGenerator, cx: int, cz: int) -> tuple[bytearray, list[Any], list[int]]:
    """결정론적 청크 데이터(블록·바이옴·지표면)를 불변 복사 캐싱하고 새 가변 복사본을 반환한다."""
    if _CACHE_BYPASS:
        return _ORIG_GENERATE_CHUNK_DATA(self, cx, cz)
    key = (int(self.seed), int(cx), int(cz))
    cached = _CHUNK_DATA_CACHE.get(key)
    if cached is None:
        blocks, biomes, surfaces = _ORIG_GENERATE_CHUNK_DATA(self, cx, cz)
        raw = bytes(blocks)
        _CHUNK_CACHE[key] = raw
        _CHUNK_DATA_CACHE[key] = (raw, tuple(biomes), tuple(surfaces))
        return blocks, biomes, surfaces
    raw, biomes_t, surfaces_t = cached
    return bytearray(raw), list(biomes_t), list(surfaces_t)


def _cached_generate_chunk_blocks(self: WorldGenerator, cx: int, cz: int) -> bytearray:
    """결정론적 청크 바이트를 불변 bytes로 캐싱하고 새 bytearray 복사본을 반환한다."""
    if _CACHE_BYPASS:
        return _ORIG_GENERATE_CHUNK_BLOCKS(self, cx, cz)
    key = (int(self.seed), int(cx), int(cz))
    raw = _CHUNK_CACHE.get(key)
    if raw is None:
        blocks, _, _ = _cached_generate_chunk_data(self, cx, cz)
        return blocks
    return bytearray(raw)


@contextmanager
def bypass_chunk_cache() -> Iterator[None]:
    """컨텍스트 내부에서 청크 복사 캐시를 비활성화하고 원본 생성기를 호출한다."""
    global _CACHE_BYPASS
    prev = _CACHE_BYPASS
    _CACHE_BYPASS = True
    try:
        yield
    finally:
        _CACHE_BYPASS = prev


def pytest_configure(config: pytest.Config) -> None:
    """E2E 전용 커스텀 마커를 등록한다."""
    config.addinivalue_line(
        "markers",
        "uncached_world: 세션 청크 복사 캐시를 우회해 WorldGenerator를 직접 검증한다.",
    )


@pytest.fixture(scope="session", autouse=True)
def _install_chunk_copy_cache() -> Generator[None, None, None]:
    """세션 동안 불변 청크 복사 캐시를 활성화하고 종료 시 복원한다."""
    WorldGenerator.generate_chunk_blocks = _cached_generate_chunk_blocks  # type: ignore[method-assign]
    WorldGenerator.generate_chunk_data = _cached_generate_chunk_data  # type: ignore[method-assign]
    try:
        yield
    finally:
        WorldGenerator.generate_chunk_blocks = _ORIG_GENERATE_CHUNK_BLOCKS  # type: ignore[method-assign]
        WorldGenerator.generate_chunk_data = _ORIG_GENERATE_CHUNK_DATA  # type: ignore[method-assign]
        _CHUNK_CACHE.clear()
        _CHUNK_DATA_CACHE.clear()


@pytest.fixture(autouse=True)
def _apply_uncached_world_marker(request: pytest.FixtureRequest) -> Generator[None, None, None]:
    """`@pytest.mark.uncached_world` 테스트에서는 청크 캐시를 우회한다."""
    if request.node.get_closest_marker("uncached_world") is not None:
        with bypass_chunk_cache():
            yield
    else:
        yield


@pytest.fixture(autouse=True)
def isolate_runtime_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """모든 E2E 테스트가 저장소 saves/logs 대신 임시 경로를 사용하도록 격리한다."""
    home = tmp_path / "vf_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(home))
    return home


def make_meta(
    seed: int = DEFAULT_SEED,
    slot_id: str = "e2e_slot",
    world_name: str = "테스트월드",
    schema_version: int = CURRENT_SCHEMA_VERSION,
) -> WorldMeta:
    """결정론적 테스트용 WorldMeta를 생성한다."""
    return WorldMeta(
        schema_version=schema_version,
        slot_id=slot_id,
        world_name=world_name,
        seed=seed,
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
    )


def make_sim(
    seed: int = DEFAULT_SEED,
    slot_id: str = "e2e_slot",
    world_name: str = "테스트월드",
    snapshot: WorldSnapshot | None = None,
) -> SimulationEngine:
    """실제 `LOAD_RADIUS=3`을 사용하는 SimulationEngine 인스턴스를 생성한다."""
    meta = make_meta(seed=seed, slot_id=slot_id, world_name=world_name)
    return SimulationEngine(meta, snapshot=snapshot)


def step_sim(
    sim: SimulationEngine,
    seconds: float,
    inp: InputState | None = None,
    dt: float = 0.05,
) -> list[GameEvent]:
    """SimulationEngine.step의 0.05초 클램프에 맞춰 지정 시간만큼 진행하고 이벤트를 모은다.

    단일 프레임 엣지 입력(jump_pressed 등)은 `sim.step(dt, inp)`를 직접 호출해야 하며,
    본 헬퍼는 지속 입력(이동/채굴 유지) 또는 무입력 시간 경과에 사용한다.
    """
    events: list[GameEvent] = []
    remaining = max(0.0, float(seconds))
    step_dt = min(0.05, max(0.001, float(dt)))
    use_inp = inp if inp is not None else InputState()
    while remaining > 1e-9:
        cur_dt = min(step_dt, remaining)
        events.extend(sim.step(cur_dt, use_inp))
        remaining -= cur_dt
    return events


def put_structure(
    sim: SimulationEngine,
    structure_type: str,
    x: int,
    y: int,
    z: int,
    *,
    struct_id: str | None = None,
    activated: bool = False,
    rotation: int = 0,
    is_open: bool = False,
) -> StructureInstance:
    """테스트 세팅용으로 시뮬레이션 월드에 구조물을 직접 배치한다."""
    sdef = STRUCTURES[structure_type]
    sid = struct_id or f"test_{structure_type}_{x}_{y}_{z}"
    inst = StructureInstance(
        struct_id=sid,
        structure_type=structure_type,
        x=x,
        y=y,
        z=z,
        rotation=rotation % 4,
        is_open=is_open,
        hp=sdef.max_hp,
        max_hp=sdef.max_hp,
        activated=activated,
    )
    sim.structures[(x, y, z)] = inst
    if structure_type == "chest" and sid not in sim.chests:
        from voxel_frontier.game.inventory import make_empty_chest

        sim.chests[sid] = make_empty_chest()
    return inst


def give_items(sim: SimulationEngine, items: dict[str, int]) -> None:
    """테스트 준비를 위해 인벤토리에 아이템 묶음을 추가한다."""
    for item_id, qty in items.items():
        leftover = sim.inventory.add_item(item_id, qty)
        assert leftover == 0, f"인벤토리 공간 부족으로 {item_id}×{qty} 지급 실패(잔여 {leftover})"


def find_slot(sim: SimulationEngine, item_id: str) -> tuple[str, int] | None:
    """핫바/백팩에서 지정 아이템이 들어있는 첫 슬롯 `(container, index)`를 찾는다."""
    for i, slot in enumerate(sim.inventory.hotbar):
        if slot and slot.item_id == item_id:
            return ("hotbar", i)
    for i, slot in enumerate(sim.inventory.backpack):
        if slot and slot.item_id == item_id:
            return ("backpack", i)
    return None


def clear_inventory(sim: SimulationEngine) -> None:
    """테스트 격리를 위해 인벤토리의 모든 칸과 장비를 비운다."""
    sim.inventory.hotbar = [None] * len(sim.inventory.hotbar)
    sim.inventory.backpack = [None] * len(sim.inventory.backpack)
    for key in list(sim.inventory.equipment):
        sim.inventory.equipment[key] = None


def fill_inventory_with(sim: SimulationEngine, item_id: str, qty: int | None = None) -> None:
    """핫바와 백팩의 모든 슬롯을 지정 아이템으로 가득 채운다."""
    from voxel_frontier.data.catalog import ITEMS

    stack_qty = qty if qty is not None else ITEMS[item_id].max_stack
    for i in range(len(sim.inventory.hotbar)):
        sim.inventory.hotbar[i] = ItemStack(item_id, stack_qty)
    for i in range(len(sim.inventory.backpack)):
        sim.inventory.backpack[i] = ItemStack(item_id, stack_qty)


def event_kinds(events: list[GameEvent]) -> list[str]:
    """이벤트 목록에서 kind 문자열 리스트를 추출한다."""
    return [str(ev.kind.value if hasattr(ev.kind, "value") else ev.kind) for ev in events]


def find_events(events: list[GameEvent], kind: str) -> list[GameEvent]:
    """이벤트 목록에서 지정 kind와 일치하는 이벤트만 반환한다."""
    return [
        ev
        for ev in events
        if str(ev.kind.value if hasattr(ev.kind, "value") else ev.kind) == kind
    ]


def snapshot_roundtrip(sim: SimulationEngine, slot_id: str = "rt_slot") -> SimulationEngine:
    """현재 시뮬레이션 스냅샷을 새 SimulationEngine으로 왕복 복원한다."""
    snap = sim.export_snapshot()
    meta = make_meta(
        seed=sim.meta.seed,
        slot_id=slot_id,
        world_name=sim.meta.world_name,
        schema_version=sim.meta.schema_version,
    )
    meta.day_number = sim.meta.day_number
    meta.time_of_day = sim.meta.time_of_day
    meta.play_seconds = sim.meta.play_seconds
    return SimulationEngine(meta, snapshot=snap)
