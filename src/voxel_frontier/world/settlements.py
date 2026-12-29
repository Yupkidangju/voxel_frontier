"""절차적 거점(도시·마을·길가 여관), 도로망, 아치형 다리 및 안전지대 공간 계획기.

Spec: spec.md / designs.md / PROJECT.md §5.2
Invariant: 본 모듈은 ursina / panda3d / direct / numpy 를 import 하지 않는다.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import heapq
import math
from typing import TYPE_CHECKING, Literal

from voxel_frontier.core.math_utils import clamp, floor_div_mod, hash2f, hash2i
from voxel_frontier.core.types import BiomeId, BlockId, CHUNK_SIZE, SEA_LEVEL, WORLD_HEIGHT
from voxel_frontier.data.catalog import load_i18n

if TYPE_CHECKING:
    from voxel_frontier.world.generator import WorldGenerator


SettlementKind = Literal["city", "village", "inn"]
FacilityKind = Literal[
    "portal",
    "shop",
    "inn",
    "workbench",
    "furnace",
    "cooking_pot",
    "alchemy_bench",
    "boundary_post",
    "signpost",
]
NpcRole = Literal["shopkeeper", "innkeeper", "portal_keeper", "villager", "guard"]

_VALID_SETTLEMENT_KINDS: frozenset[str] = frozenset({"city", "village", "inn"})
_CRAFTING_STATION_KINDS: frozenset[str] = frozenset(
    {"workbench", "furnace", "cooking_pot", "alchemy_bench"}
)

# 스폰 보호 구역(전투·채집·보스·포탑·수역·시작 나무 회귀 테스트 보존)
SPAWN_SANCTUARY_MIN_X = -12
SPAWN_SANCTUARY_MAX_X = 18
SPAWN_SANCTUARY_MIN_Z = -5
SPAWN_SANCTUARY_MAX_Z = 17

# 도로 A* 탐색 시 보호 구역 주변 여유 여백(3블록 도로 폭 + 2블록 수관 억제 마진)
_ASTAR_SANCTUARY_MIN_X = SPAWN_SANCTUARY_MIN_X - 4
_ASTAR_SANCTUARY_MAX_X = SPAWN_SANCTUARY_MAX_X + 4
_ASTAR_SANCTUARY_MIN_Z = SPAWN_SANCTUARY_MIN_Z - 4
_ASTAR_SANCTUARY_MAX_Z = SPAWN_SANCTUARY_MAX_Z + 4

# 거점 유형별 규격
_CITY_FOOTPRINT_R = 12
_CITY_SAFE_R = 18.0
_VILLAGE_FOOTPRINT_R = 8
_VILLAGE_SAFE_R = 14.0
_INN_FOOTPRINT_R = 5
_INN_SAFE_R = 10.0

# 밀집 방지 최소 이격 거리
_MIN_CITY_CITY_DIST = 150.0
_MIN_TOWN_TOWN_DIST = 85.0
_MIN_TOWN_INN_DIST = 45.0
_MIN_INN_INN_DIST = 60.0
_SAFE_ZONE_BUFFER = 6.0

# LRU 캐시 용량(시드 기준)
_MAX_CACHED_PLANS = 32

# 한국어 거점 명칭 i18n 키 풀 (ko.json 단일 진실 원천, 시드당 고유 이름 보장)
_START_CITY_NAMES: tuple[str, ...] = (
    "label.settlement_name_start_1",
    "label.settlement_name_start_2",
    "label.settlement_name_start_3",
    "label.settlement_name_start_4",
    "label.settlement_name_start_5",
)
_FRONTIER_CITY_NAMES_BY_BIOME: dict[BiomeId, tuple[str, ...]] = {
    BiomeId.ANCIENT_CRYSTAL: (
        "label.settlement_name_crystal_1",
        "label.settlement_name_crystal_2",
    ),
    BiomeId.ROCK_SNOW_MOUNTAIN: (
        "label.settlement_name_mountain_1",
        "label.settlement_name_mountain_2",
    ),
    BiomeId.FOREST: (
        "label.settlement_name_forest_1",
        "label.settlement_name_forest_2",
    ),
    BiomeId.MEADOW_RIVER: (
        "label.settlement_name_meadow_1",
        "label.settlement_name_meadow_2",
    ),
}
_FRONTIER_CITY_FALLBACK_NAMES: tuple[str, ...] = (
    "label.settlement_name_city_1",
    "label.settlement_name_city_2",
    "label.settlement_name_city_3",
    "label.settlement_name_city_4",
)
_VILLAGE_NAMES: tuple[str, ...] = (
    "label.settlement_name_village_1",
    "label.settlement_name_village_2",
    "label.settlement_name_village_3",
    "label.settlement_name_village_4",
    "label.settlement_name_village_5",
    "label.settlement_name_village_6",
    "label.settlement_name_village_7",
    "label.settlement_name_village_8",
    "label.settlement_name_village_9",
    "label.settlement_name_village_10",
    "label.settlement_name_village_11",
    "label.settlement_name_village_12",
)
_INN_NAMES: tuple[str, ...] = (
    "label.settlement_name_inn_1",
    "label.settlement_name_inn_2",
    "label.settlement_name_inn_3",
    "label.settlement_name_inn_4",
    "label.settlement_name_inn_5",
    "label.settlement_name_inn_6",
    "label.settlement_name_inn_7",
    "label.settlement_name_inn_8",
    "label.settlement_name_inn_9",
    "label.settlement_name_inn_10",
)


@dataclass(frozen=True, slots=True)
class SettlementFacility:
    facility_id: str
    settlement_id: str
    kind: FacilityKind
    x: int
    y: int
    z: int
    yaw: float = 0.0


@dataclass(frozen=True, slots=True)
class NpcBlueprint:
    npc_id: str
    settlement_id: str
    role: NpcRole
    name_key: str
    x: float
    y: float
    z: float
    yaw: float = 0.0
    facility_kind: str = ""


@dataclass(frozen=True, slots=True)
class SettlementRecord:
    settlement_id: str
    kind: SettlementKind
    name: str
    center_x: int
    center_z: int
    base_y: int
    footprint_radius: int
    safe_radius: float
    biome: BiomeId
    has_portal: bool
    has_shop: bool
    has_inn: bool
    portal_pos: tuple[int, int, int] | None
    inn_respawn_pos: tuple[float, float, float]
    facilities: tuple[SettlementFacility, ...]
    npcs: tuple[NpcBlueprint, ...]


@dataclass(frozen=True, slots=True)
class BridgeSpan:
    edge_id: str
    cells: tuple[tuple[int, int, int], ...]
    min_deck_y: int
    pier_columns: tuple[tuple[int, int, int, int], ...]


@dataclass(frozen=True, slots=True)
class RoadEdge:
    edge_id: str
    from_id: str
    to_id: str
    centerline: tuple[tuple[int, int, int], ...]
    bridges: tuple[BridgeSpan, ...]


@dataclass(frozen=True, slots=True)
class ChunkOverlay:
    """단일 16×16 청크에 적용되는 거점/도로/다리 복셀 및 지형 보정 오버레이."""

    # (lx, lz, floor_y, clear_top_y, fill_bid): fill_bid == 0 이면 상부 정리만 수행
    column_grades: tuple[tuple[int, int, int, int, int], ...]
    # (lx, y, lz, block_id): 우선순위 순(기초/교각 -> 바닥/노면 -> 벽/지붕/난간 -> 상공 AIR)
    voxels: tuple[tuple[int, int, int, int], ...]
    # (lx, lz, surface_y): 건조 정지 지형용 chunk.surfaces 갱신(수상 다리 제외)
    surface_overrides: tuple[tuple[int, int, int], ...]
    # 청크 로컬 열 인덱스(lz * 16 + lx): 나무·꽃·덤불·수정기둥 생성 억제
    no_foliage: frozenset[int]


def _parse_finite_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def _parse_strict_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


class SettlementPlan:
    """시드별로 결정론적으로 생성되는 불변 거점·도로·다리·안전지대 공간 계획."""

    __slots__ = (
        "seed",
        "settlements",
        "settlement_by_id",
        "roads",
        "spurs",
        "bridges",
        "affected_chunks",
        "_road_cells_xz",
        "_road_step_cells",
        "_bridge_protected_cells",
        "_facility_protected_cells",
        "_portal_settlements",
    )

    def __init__(
        self,
        *,
        seed: int,
        settlements: tuple[SettlementRecord, ...],
        roads: tuple[RoadEdge, ...],
        spurs: tuple[RoadEdge, ...],
        bridges: tuple[BridgeSpan, ...],
        affected_chunks: dict[tuple[int, int], ChunkOverlay],
        road_cells_xz: dict[tuple[int, int], str],
        road_step_cells: frozenset[tuple[int, int, int]],
        bridge_protected_cells: frozenset[tuple[int, int, int]],
        facility_protected_cells: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> None:
        self.seed = int(seed)
        self.settlements = settlements
        self.settlement_by_id: dict[str, SettlementRecord] = {
            s.settlement_id: s for s in settlements
        }
        self.roads = roads
        self.spurs = spurs
        self.bridges = bridges
        self.affected_chunks = affected_chunks
        self._road_cells_xz = road_cells_xz
        self._road_step_cells = road_step_cells
        self._bridge_protected_cells = bridge_protected_cells
        self._facility_protected_cells = facility_protected_cells
        self._portal_settlements = tuple(
            s for s in settlements if s.has_portal and s.portal_pos is not None
        )

    def safe_zone_at(self, x: float, z: float) -> SettlementRecord | None:
        """좌표 (x, z)가 속한 안전지대의 거점 정보를 반환한다(외부/비정상 입력 시 None)."""
        fx = _parse_finite_float(x)
        fz = _parse_finite_float(z)
        if fx is None or fz is None:
            return None
        for rec in self.settlements:
            if math.hypot(fx - rec.center_x, fz - rec.center_z) <= rec.safe_radius:
                return rec
        return None

    def is_in_safe_zone(self, x: float, z: float) -> bool:
        """좌표 (x, z)가 어떤 거점의 안전지대 내부인지 반환한다."""
        return self.safe_zone_at(x, z) is not None

    def is_protected_block(self, x: int, y: int, z: int) -> bool:
        """채굴 보호 대상인 거점 구조물 또는 다리 블록인지 반환한다."""
        ix = _parse_strict_int(x)
        iy = _parse_strict_int(y)
        iz = _parse_strict_int(z)
        if ix is None or iy is None or iz is None:
            return False
        if iy < 1 or iy >= WORLD_HEIGHT:
            return False
        if (ix, iy, iz) in self._bridge_protected_cells:
            return True
        if (ix, iy, iz) in self._facility_protected_cells:
            return True
        for rec in self.settlements:
            if (
                abs(ix - rec.center_x) <= rec.footprint_radius
                and abs(iz - rec.center_z) <= rec.footprint_radius
                and iy >= rec.base_y - 1
            ):
                return True
        return False

    def is_road_step(self, x: int, y: int, z: int) -> bool:
        """플레이어 자동 1블록 단차 오름(step-up)을 허용할 도로·다리 상판 복셀인지 반환한다."""
        ix = _parse_strict_int(x)
        iy = _parse_strict_int(y)
        iz = _parse_strict_int(z)
        if ix is None or iy is None or iz is None:
            return False
        return (ix, iy, iz) in self._road_step_cells

    def road_cell_kind(self, x: int, z: int) -> str | None:
        """지정 XZ 열의 도로 유형("road" | "bridge" | None)을 O(1)으로 반환한다."""
        ix = _parse_strict_int(x)
        iz = _parse_strict_int(z)
        if ix is None or iz is None:
            return None
        return self._road_cells_xz.get((ix, iz))

    def nearby_station_types(
        self, x: float, y: float, z: float, radius: float
    ) -> set[str]:
        """지정 3D 반경 내 도시 공용 제작 시설 유형 집합을 반환한다."""
        fx = _parse_finite_float(x)
        fy = _parse_finite_float(y)
        fz = _parse_finite_float(z)
        fr = _parse_finite_float(radius)
        if fx is None or fy is None or fz is None or fr is None or fr < 0.0:
            return set()
        found: set[str] = set()
        for rec in self.settlements:
            if not rec.has_shop:
                # 공용 제작 시설은 도시에만 배치됨
                continue
            max_reach = rec.footprint_radius + fr + 2.0
            if math.hypot(fx - rec.center_x, fz - rec.center_z) > max_reach:
                continue
            for fac in rec.facilities:
                if fac.kind not in _CRAFTING_STATION_KINDS:
                    continue
                dx = (fac.x + 0.5) - fx
                dy = fac.y - fy
                dz = (fac.z + 0.5) - fz
                if math.hypot(dx, dy, dz) <= fr:
                    found.add(fac.kind)
        return found

    def list_portal_settlements(self) -> tuple[SettlementRecord, ...]:
        """포탈을 보유한 모든 거점(도시·마을)을 결정론적 순서로 반환한다."""
        return self._portal_settlements

    def nearest_settlement(
        self,
        x: float,
        z: float,
        *,
        kind: SettlementKind | None = None,
    ) -> tuple[SettlementRecord, float] | None:
        """좌표 (x, z)에서 가장 가까운 거점과 수평 거리를 반환한다."""
        fx = _parse_finite_float(x)
        fz = _parse_finite_float(z)
        if fx is None or fz is None:
            return None
        if kind is not None and (not isinstance(kind, str) or kind not in _VALID_SETTLEMENT_KINDS):
            return None
        best_rec: SettlementRecord | None = None
        best_dist = math.inf
        for rec in self.settlements:
            if kind is not None and rec.kind != kind:
                continue
            dist = math.hypot(fx - rec.center_x, fz - rec.center_z)
            if not math.isfinite(dist):
                continue
            if best_rec is None or dist < best_dist - 1e-9 or (
                abs(dist - best_dist) <= 1e-9 and rec.settlement_id < best_rec.settlement_id
            ):
                best_rec = rec
                best_dist = dist
        if best_rec is None or not math.isfinite(best_dist):
            return None
        return best_rec, best_dist


# ---------------------------------------------------------------------------
# 내부 공간 헬퍼 (시드 결정론, 보호 구역/유적 회피, 밀집 방지)
# ---------------------------------------------------------------------------


def _dist_to_box(
    x: float, z: float, min_x: float, max_x: float, min_z: float, max_z: float
) -> float:
    dx = min_x - x if x < min_x else (x - max_x if x > max_x else 0.0)
    dz = min_z - z if z < min_z else (z - max_z if z > max_z else 0.0)
    return math.hypot(dx, dz)


def _in_sanctuary(wx: int, wz: int) -> bool:
    return (
        SPAWN_SANCTUARY_MIN_X <= wx <= SPAWN_SANCTUARY_MAX_X
        and SPAWN_SANCTUARY_MIN_Z <= wz <= SPAWN_SANCTUARY_MAX_Z
    )


def _clears_sanctuary(cx: float, cz: float, safe_r: float) -> bool:
    return (
        _dist_to_box(
            cx,
            cz,
            SPAWN_SANCTUARY_MIN_X,
            SPAWN_SANCTUARY_MAX_X,
            SPAWN_SANCTUARY_MIN_Z,
            SPAWN_SANCTUARY_MAX_Z,
        )
        > safe_r + 1.0
    )


def _build_landmark_index(seed: int, chunk_radius: int = 18) -> dict[tuple[int, int], tuple[int, int]]:
    """landmarks.py와 동일한 결정론적 공식으로 주변 고대 유적 청크 중심을 사전 색인한다."""
    lm_by_chunk: dict[tuple[int, int], tuple[int, int]] = {}
    salt = seed + 4099
    for lcz in range(-chunk_radius, chunk_radius + 1):
        lwz = lcz * CHUNK_SIZE + 8
        for lcx in range(-chunk_radius, chunk_radius + 1):
            lwx = lcx * CHUNK_SIZE + 8
            if math.hypot(lwx, lwz) >= 28.0 and (hash2i(lcx, lcz, salt) % 10 == 0):
                lm_by_chunk[(lcx, lcz)] = (lwx, lwz)
    return lm_by_chunk


def _min_landmark_dist(
    wx: float,
    wz: float,
    lm_by_chunk: dict[tuple[int, int], tuple[int, int]],
    search_chunks: int = 2,
) -> float:
    ccx, _ = floor_div_mod(int(round(wx)), CHUNK_SIZE)
    ccz, _ = floor_div_mod(int(round(wz)), CHUNK_SIZE)
    best = math.inf
    for dcz in range(-search_chunks, search_chunks + 1):
        for dcx in range(-search_chunks, search_chunks + 1):
            lm = lm_by_chunk.get((ccx + dcx, ccz + dcz))
            if lm is not None:
                d = math.hypot(wx - lm[0], wz - lm[1])
                if d < best:
                    best = d
    return best


def _min_required_spacing(kind_a: SettlementKind, safe_a: float, kind_b: SettlementKind, safe_b: float) -> float:
    safe_min = safe_a + safe_b + _SAFE_ZONE_BUFFER
    if kind_a == "city" and kind_b == "city":
        return max(_MIN_CITY_CITY_DIST, safe_min)
    if kind_a != "inn" and kind_b != "inn":
        return max(_MIN_TOWN_TOWN_DIST, safe_min)
    if kind_a == "inn" and kind_b == "inn":
        return max(_MIN_INN_INN_DIST, safe_min)
    return max(_MIN_TOWN_INN_DIST, safe_min)


@dataclass(slots=True)
class _PlacedSite:
    settlement_id: str
    kind: SettlementKind
    center_x: int
    center_z: int
    base_y: int
    footprint_radius: int
    safe_radius: float
    biome: BiomeId


def _clears_anti_clump(
    cx: int,
    cz: int,
    kind: SettlementKind,
    safe_r: float,
    placed: list[_PlacedSite],
) -> bool:
    for other in placed:
        req = _min_required_spacing(kind, safe_r, other.kind, other.safe_radius)
        if math.hypot(cx - other.center_x, cz - other.center_z) <= req:
            return False
    return True


def _pick_unique_name(
    pool: tuple[str, ...],
    seed: int,
    slot_idx: int,
    salt: int,
    used_names: set[str],
    fallback_pool: tuple[str, ...] = (),
) -> str:
    table = load_i18n("ko")
    combined = pool + tuple(k for k in fallback_pool if k not in pool)
    n_len = len(combined)
    start = hash2i(seed, slot_idx, salt) % n_len
    for offset in range(n_len):
        key = combined[(start + offset) % n_len]
        cand = table.get(key, key)
        if cand not in used_names:
            used_names.add(cand)
            return cand
    # 이론상 도달하지 않지만 안전 보장
    suffix = 2
    base = table.get(combined[0], combined[0])
    while f"{base} {suffix}" in used_names:
        suffix += 1
    unique = f"{base} {suffix}"
    used_names.add(unique)
    return unique


# ---------------------------------------------------------------------------
# 다중 링 배치 파이프라인 (Ring 0 시작 도시, Ring 1 마을×2, Ring 2 도시+마을×2)
# ---------------------------------------------------------------------------


def _evaluate_site_5pt(
    cx: int,
    cz: int,
    probe_r: int,
    sample_fn,
) -> tuple[int, int, int, int, BiomeId]:
    """중심 + 4방위 5점 프로브로 (wet_count, mtn_count, height_span, base_y, center_biome) 계산."""
    pts = (
        (cx, cz),
        (cx - probe_r, cz),
        (cx + probe_r, cz),
        (cx, cz - probe_r),
        (cx, cz + probe_r),
    )
    hs: list[int] = []
    dry_hs: list[int] = []
    wet = 0
    mtn = 0
    center_biome = BiomeId.MEADOW_RIVER
    for idx, (px, pz) in enumerate(pts):
        biome, h, is_river = sample_fn(px, pz)
        if idx == 0:
            center_biome = biome
        hs.append(h)
        if is_river or h < SEA_LEVEL:
            wet += 1
        else:
            dry_hs.append(h)
        if biome == BiomeId.ROCK_SNOW_MOUNTAIN:
            mtn += 1
    span = max(hs) - min(hs)
    if dry_hs:
        dry_hs.sort()
        med_dry = dry_hs[len(dry_hs) // 2]
    else:
        med_dry = SEA_LEVEL + 2
    base_y = max(SEA_LEVEL + 2, min(WORLD_HEIGHT - 10, med_dry))
    return wet, mtn, span, base_y, center_biome


def _place_start_city(
    seed: int,
    sample_fn,
    lm_by_chunk: dict[tuple[int, int], tuple[int, int]],
) -> _PlacedSite:
    candidates: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    # 4블록 격자 + 핵심 기준점
    for cz in range(-30, 31, 4):
        for cx in range(-30, 31, 4):
            d = math.hypot(cx, cz)
            if 22.0 <= d <= 30.0 and _clears_sanctuary(cx, cz, _CITY_SAFE_R):
                if (cx, cz) not in seen:
                    seen.add((cx, cz))
                    candidates.append((cx, cz))
    for anchor in ((0, -28), (0, -26), (-4, -26), (4, -26), (0, -25), (-8, -26), (8, -26)):
        d = math.hypot(anchor[0], anchor[1])
        if 22.0 <= d <= 30.0 and _clears_sanctuary(anchor[0], anchor[1], _CITY_SAFE_R):
            if anchor not in seen:
                seen.add(anchor)
                candidates.append(anchor)

    best_score = math.inf
    best_site: _PlacedSite | None = None
    for cx, cz in candidates:
        wet, mtn, span, base_y, biome = _evaluate_site_5pt(cx, cz, 8, sample_fn)
        d = math.hypot(cx, cz)
        d_lm = _min_landmark_dist(cx, cz, lm_by_chunk, search_chunks=2)
        lm_pen = 0.0
        if d_lm <= _CITY_SAFE_R + 4.0:
            lm_pen = 900.0
        elif d_lm <= _CITY_SAFE_R + 7.0:
            lm_pen = 400.0
        score = (
            wet * 120.0
            + mtn * 25.0
            + span * 6.0
            + lm_pen
            + abs(d - 27.0) * 0.5
            + hash2f(cx, cz, seed + 1009) * 0.1
        )
        if score < best_score:
            best_score = score
            best_site = _PlacedSite(
                settlement_id="start_city",
                kind="city",
                center_x=cx,
                center_z=cz,
                base_y=base_y,
                footprint_radius=_CITY_FOOTPRINT_R,
                safe_radius=_CITY_SAFE_R,
                biome=biome,
            )

    if best_site is None:
        # 절대 폴백 (모든 시드에서 (0, -28)은 보호 구역과 23블록 이격)
        _, _, _, base_y, biome = _evaluate_site_5pt(0, -28, 8, sample_fn)
        best_site = _PlacedSite(
            settlement_id="start_city",
            kind="city",
            center_x=0,
            center_z=-28,
            base_y=base_y,
            footprint_radius=_CITY_FOOTPRINT_R,
            safe_radius=_CITY_SAFE_R,
            biome=biome,
        )
    return best_site


def _place_ring_settlement(
    *,
    settlement_id: str,
    kind: SettlementKind,
    footprint_r: int,
    safe_r: float,
    radii: tuple[int, ...],
    r_min: float,
    r_max: float,
    sector_center_rad: float,
    sector_half_rad: float,
    angle_steps: int,
    seed: int,
    sample_fn,
    lm_by_chunk: dict[tuple[int, int], tuple[int, int]],
    placed: list[_PlacedSite],
    seen_biomes: set[BiomeId],
) -> _PlacedSite:
    probe_r = 8 if kind == "city" else 6

    def _collect_candidates(half_rad: float, n_angles: int) -> list[tuple[int, int]]:
        pts: list[tuple[int, int]] = []
        used_xy: set[tuple[int, int]] = set()
        for r in radii:
            for i in range(n_angles):
                if n_angles == 1:
                    ang = sector_center_rad
                elif half_rad >= math.pi - 1e-6:
                    ang = sector_center_rad + (2.0 * math.pi * i) / n_angles
                else:
                    frac = -1.0 + 2.0 * (i / (n_angles - 1))
                    ang = sector_center_rad + frac * half_rad
                # 8블록 격자로 스냅하여 캐시 히트율 극대화
                cx = int(round((math.cos(ang) * r) / 8.0)) * 8
                cz = int(round((math.sin(ang) * r) / 8.0)) * 8
                if (cx, cz) in used_xy:
                    continue
                used_xy.add((cx, cz))
                dist_o = math.hypot(cx, cz)
                if dist_o < r_min or dist_o > r_max:
                    continue
                if not _clears_sanctuary(cx, cz, safe_r):
                    continue
                if not _clears_anti_clump(cx, cz, kind, safe_r, placed):
                    continue
                pts.append((cx, cz))
        return pts

    def _pick_best(cands: list[tuple[int, int]]) -> _PlacedSite | None:
        if not cands:
            return None
        # Stage A: 중심 건조 후보 우선 필터링
        dry_cands: list[tuple[int, int]] = []
        for cx, cz in cands:
            _, h, is_river = sample_fn(cx, cz)
            if not is_river and h >= SEA_LEVEL:
                dry_cands.append((cx, cz))
        eval_list = dry_cands if dry_cands else cands

        best_score = math.inf
        best_site: _PlacedSite | None = None
        for cx, cz in eval_list:
            wet, mtn, span, base_y, biome = _evaluate_site_5pt(cx, cz, probe_r, sample_fn)
            if wet == 0 and span <= 4 and mtn == 0:
                tier = 0
            elif wet == 0 and span <= 8:
                tier = 1
            elif wet <= 1 and span <= 12:
                tier = 2
            else:
                tier = 3

            d_lm = _min_landmark_dist(cx, cz, lm_by_chunk, search_chunks=2)
            lm_pen = 0.0
            if d_lm <= safe_r + 5.0:
                lm_pen = 950.0
            elif d_lm <= safe_r + 8.0:
                lm_pen = 420.0

            biome_bonus = -14.0 if biome not in seen_biomes else 0.0
            score = (
                tier * 1000.0
                + wet * 100.0
                + mtn * 15.0
                + span * 5.0
                + lm_pen
                + biome_bonus
                + hash2f(cx, cz, seed + 2029) * 0.25
            )
            if score < best_score:
                best_score = score
                best_site = _PlacedSite(
                    settlement_id=settlement_id,
                    kind=kind,
                    center_x=cx,
                    center_z=cz,
                    base_y=base_y,
                    footprint_radius=footprint_r,
                    safe_radius=safe_r,
                    biome=biome,
                )
        return best_site

    primary = _pick_best(_collect_candidates(sector_half_rad, angle_steps))
    if primary is not None:
        return primary

    # 360도 링 비상 폴백 (하드 밀집 방지 규칙 엄격 유지)
    fallback = _pick_best(_collect_candidates(math.pi, 24))
    if fallback is not None:
        return fallback

    # 최후 안전장치: 바깥쪽으로 확장 탐색
    r_base = radii[-1]
    for extra_r in (r_base + 16, r_base + 32, r_base + 48):
        for i in range(36):
            ang = sector_center_rad + (2.0 * math.pi * i) / 36.0
            cx = int(round((math.cos(ang) * extra_r) / 8.0)) * 8
            cz = int(round((math.sin(ang) * extra_r) / 8.0)) * 8
            if _clears_sanctuary(cx, cz, safe_r) and _clears_anti_clump(
                cx, cz, kind, safe_r, placed
            ):
                _, _, _, base_y, biome = _evaluate_site_5pt(cx, cz, probe_r, sample_fn)
                return _PlacedSite(
                    settlement_id=settlement_id,
                    kind=kind,
                    center_x=cx,
                    center_z=cz,
                    base_y=base_y,
                    footprint_radius=footprint_r,
                    safe_radius=safe_r,
                    biome=biome,
                )
    raise RuntimeError(f"거점 배치 실패: {settlement_id}")


# ---------------------------------------------------------------------------
# 도로 그래프(MST + 순환선), 가중 Coarse A*, 1-Lipschitz 구배/교량 엔진
# ---------------------------------------------------------------------------


def _in_sanctuary_margin(wx: int, wz: int, margin: int) -> bool:
    return (
        SPAWN_SANCTUARY_MIN_X - margin <= wx <= SPAWN_SANCTUARY_MAX_X + margin
        and SPAWN_SANCTUARY_MIN_Z - margin <= wz <= SPAWN_SANCTUARY_MAX_Z + margin
    )


def _in_site_box(wx: int, wz: int, site: _PlacedSite, margin: int) -> bool:
    r_box = site.footprint_radius + margin
    return abs(wx - site.center_x) <= r_box and abs(wz - site.center_z) <= r_box


def _astar_node_blocked(
    wx: int,
    wz: int,
    blocked_sites: list[_PlacedSite],
    site_margin: int = 6,
) -> bool:
    if (
        _ASTAR_SANCTUARY_MIN_X <= wx <= _ASTAR_SANCTUARY_MAX_X
        and _ASTAR_SANCTUARY_MIN_Z <= wz <= _ASTAR_SANCTUARY_MAX_Z
    ):
        return True
    for site in blocked_sites:
        if _in_site_box(wx, wz, site, site_margin):
            return True
    return False


def _astar_edge_clear(
    cx: int,
    cz: int,
    nx: int,
    nz: int,
    blocked_sites: list[_PlacedSite],
    *,
    goal_node: tuple[int, int],
) -> bool:
    if (nx, nz) != goal_node and _astar_node_blocked(nx, nz, blocked_sites):
        return False
    if cx != nx and cz != nz:
        mx = (cx + nx) // 2
        mz = (cz + nz) // 2
        if _in_sanctuary_margin(mx, mz, 3):
            return False
        if _in_sanctuary_margin(nx, cz, 3) and _in_sanctuary_margin(cx, nz, 3):
            return False
        for site in blocked_sites:
            if _in_site_box(mx, mz, site, 3):
                return False
            if _in_site_box(nx, cz, site, 3) or _in_site_box(cx, nz, site, 3):
                return False
    return True


def _snap_outward_grid(
    ap: tuple[int, int], ox: int, oz: int, step: int
) -> tuple[int, int]:
    ax, az = ap
    if ox > 0:
        gx = int(math.ceil(ax / step)) * step
    elif ox < 0:
        gx = int(math.floor(ax / step)) * step
    else:
        gx = int(round(ax / step)) * step

    if oz > 0:
        gz = int(math.ceil(az / step)) * step
    elif oz < 0:
        gz = int(math.floor(az / step)) * step
    else:
        gz = int(round(az / step)) * step
    return (gx, gz)


def _settlement_gate_facing(site: _PlacedSite, target_x: float, target_z: float) -> tuple[int, int, int, int]:
    """거점에서 목표 지점을 향하는 주 출입문 (gx, gz, out_dx, out_dz)을 반환한다."""
    dx = target_x - site.center_x
    dz = target_z - site.center_z
    r = site.footprint_radius
    if abs(dx) >= abs(dz):
        sign = 1 if dx >= 0 else -1
        return site.center_x + sign * r, site.center_z, sign, 0
    sign = 1 if dz >= 0 else -1
    return site.center_x, site.center_z + sign * r, 0, sign


def _choose_clear_gate(
    site: _PlacedSite,
    target_x: float,
    target_z: float,
    blocked_sites: list[_PlacedSite],
    lm_by_chunk: dict[tuple[int, int], tuple[int, int]] | None = None,
    step: int = 6,
) -> tuple[int, int, int, int, tuple[int, int], tuple[int, int]]:
    """보호 구역·타 거점 부지·고대 유적과 충돌하지 않는 최적 출입문과 외측 스냅 진입점을 선택한다."""
    r = site.footprint_radius
    stem_len = 7
    cardinals = (
        (site.center_x, site.center_z - r, 0, -1),
        (site.center_x, site.center_z + r, 0, 1),
        (site.center_x - r, site.center_z, -1, 0),
        (site.center_x + r, site.center_z, 1, 0),
    )
    step_dirs = (
        (step, 0),
        (-step, 0),
        (0, step),
        (0, -step),
        (step, step),
        (step, -step),
        (-step, step),
        (-step, -step),
    )

    ranked: list[tuple[int, float, int, int, int, int, tuple[int, int], tuple[int, int]]] = []
    for gx, gz, ox, oz in cardinals:
        ap = (gx + ox * stem_len, gz + oz * stem_len)
        grid_node = _snap_outward_grid(ap, ox, oz, step)
        stem_pts = _upsample_4conn([(gx, gz), ap, grid_node])

        hits_sanctuary = any(_in_sanctuary_margin(px, pz, 3) for px, pz in stem_pts)
        hits_other_site = False
        for px, pz in stem_pts:
            for other in blocked_sites:
                if other is site:
                    continue
                if _in_site_box(px, pz, other, 4):
                    hits_other_site = True
                    break
            if hits_other_site:
                break

        hits_lm = False
        if lm_by_chunk:
            for px, pz in stem_pts:
                if _min_landmark_dist(px, pz, lm_by_chunk, search_chunks=1) <= 9.0:
                    hits_lm = True
                    break

        node_blocked = _astar_node_blocked(grid_node[0], grid_node[1], blocked_sites)
        has_free_neighbor = any(
            _astar_edge_clear(
                grid_node[0],
                grid_node[1],
                grid_node[0] + dx,
                grid_node[1] + dz,
                blocked_sites,
                goal_node=(-999999, -999999),
            )
            for dx, dz in step_dirs
        )
        # 우선순위: 0(완전 청정) < 1(유적 근접/이웃 협소) < 2(보호 구역/타 거점 충돌)
        if (
            not hits_sanctuary
            and not hits_other_site
            and not hits_lm
            and not node_blocked
            and has_free_neighbor
        ):
            tier = 0
        elif not hits_sanctuary and not hits_other_site and has_free_neighbor:
            tier = 1
        else:
            tier = 2

        dist_to_target = math.hypot(grid_node[0] - target_x, grid_node[1] - target_z)
        ranked.append((tier, dist_to_target, gx, gz, ox, oz, ap, grid_node))

    ranked.sort(key=lambda item: (item[0], item[1]))
    _, _, gx, gz, ox, oz, ap, grid_node = ranked[0]
    return gx, gz, ox, oz, ap, grid_node


def _build_road_topology(towns: list[_PlacedSite]) -> list[tuple[int, int]]:
    """6개 도시/마을을 잇는 최소 신장 트리(MST) + 최대 2개 단거리 순환 간선을 생성한다."""
    n = len(towns)
    if n < 2:
        return []
    in_tree = [False] * n
    in_tree[0] = True
    edges: list[tuple[int, int]] = []
    edge_set: set[tuple[int, int]] = set()

    for _ in range(n - 1):
        best_u = -1
        best_v = -1
        best_d = math.inf
        for u in range(n):
            if not in_tree[u]:
                continue
            for v in range(n):
                if in_tree[v]:
                    continue
                d = math.hypot(
                    towns[u].center_x - towns[v].center_x,
                    towns[u].center_z - towns[v].center_z,
                )
                if d < best_d:
                    best_d = d
                    best_u = u
                    best_v = v
        if best_v < 0:
            break
        in_tree[best_v] = True
        pair = (min(best_u, best_v), max(best_u, best_v))
        edges.append(pair)
        edge_set.add(pair)

    # 남은 비-MST 간선 중 거리 <= 220인 최단 1~2개를 순환선으로 추가
    extra_cands: list[tuple[float, int, int]] = []
    for u in range(n):
        for v in range(u + 1, n):
            if (u, v) in edge_set:
                continue
            d = math.hypot(
                towns[u].center_x - towns[v].center_x,
                towns[u].center_z - towns[v].center_z,
            )
            if d <= 220.0:
                extra_cands.append((d, u, v))
    extra_cands.sort(key=lambda item: (item[0], item[1], item[2]))
    for _, u, v in extra_cands[:2]:
        edges.append((u, v))
        edge_set.add((u, v))
    return edges


def _astar_geometric_fallback(
    start_node: tuple[int, int],
    goal_node: tuple[int, int],
    *,
    step: int,
    blocked_sites: list[_PlacedSite],
    max_expansions: int = 30_000,
) -> list[tuple[int, int]]:
    """지형 샘플링 없이 보호 구역과 거점 사각 부지를 엄격히 우회하는 결정론적 폴백 A*."""
    if start_node == goal_node:
        return [start_node]

    min_x = min(start_node[0], goal_node[0], _ASTAR_SANCTUARY_MIN_X) - 144
    max_x = max(start_node[0], goal_node[0], _ASTAR_SANCTUARY_MAX_X) + 144
    min_z = min(start_node[1], goal_node[1], _ASTAR_SANCTUARY_MIN_Z) - 144
    max_z = max(start_node[1], goal_node[1], _ASTAR_SANCTUARY_MAX_Z) + 144

    neighbors = (
        (step, 0, float(step)),
        (-step, 0, float(step)),
        (0, step, float(step)),
        (0, -step, float(step)),
        (step, step, step * 1.41421356),
        (step, -step, step * 1.41421356),
        (-step, step, step * 1.41421356),
        (-step, -step, step * 1.41421356),
    )

    h_weight = 1.40
    g_score: dict[tuple[int, int], float] = {start_node: 0.0}
    came_from: dict[tuple[int, int], tuple[int, int]] = {}
    heap: list[tuple[float, float, int, int]] = [
        (
            h_weight * math.hypot(goal_node[0] - start_node[0], goal_node[1] - start_node[1]),
            0.0,
            start_node[0],
            start_node[1],
        )
    ]
    closed: set[tuple[int, int]] = set()
    expansions = 0

    while heap and expansions < max_expansions:
        _, cur_g, cx, cz = heapq.heappop(heap)
        cur = (cx, cz)
        if cur in closed:
            continue
        if cur == goal_node:
            path: list[tuple[int, int]] = [goal_node]
            node = goal_node
            while node in came_from:
                node = came_from[node]
                path.append(node)
            path.reverse()
            return path
        closed.add(cur)
        expansions += 1
        for ox, oz, sdist in neighbors:
            nx = cx + ox
            nz = cz + oz
            if nx < min_x or nx > max_x or nz < min_z or nz > max_z:
                continue
            nxt = (nx, nz)
            if nxt in closed:
                continue
            if not _astar_edge_clear(cx, cz, nx, nz, blocked_sites, goal_node=goal_node):
                continue
            cand_g = cur_g + sdist
            if cand_g < g_score.get(nxt, math.inf):
                g_score[nxt] = cand_g
                came_from[nxt] = cur
                h_est = math.hypot(goal_node[0] - nx, goal_node[1] - nz)
                heapq.heappush(heap, (cand_g + h_weight * h_est, cand_g, nx, nz))

    # 최후 보호 구역 우회 직교 경유점 (실전에서는 위 기하 A*가 항상 성공)
    sx, sz = start_node
    gx, gz = goal_node
    detour_x = _ASTAR_SANCTUARY_MIN_X - 6 if (sx + gx) < 0 else _ASTAR_SANCTUARY_MAX_X + 6
    return [start_node, (detour_x, sz), (detour_x, gz), goal_node]


def _astar_coarse_route(
    start_node: tuple[int, int],
    goal_node: tuple[int, int],
    *,
    step: int,
    sample_fn,
    lm_by_chunk: dict[tuple[int, int], tuple[int, int]],
    reused_coarse: set[tuple[int, int]],
    blocked_sites: list[_PlacedSite],
    max_expansions: int = 12_000,
) -> list[tuple[int, int]]:
    """6블록 격자 가중 A*로 절벽·수역·유적·보호 구역·타 거점 사각 부지를 회피하며 도로 경로를 탐색한다."""
    if start_node == goal_node:
        return [start_node]

    min_x = min(start_node[0], goal_node[0]) - 96
    max_x = max(start_node[0], goal_node[0]) + 96
    min_z = min(start_node[1], goal_node[1]) - 96
    max_z = max(start_node[1], goal_node[1]) + 96

    h_weight = 1.60
    neighbors = (
        (step, 0, float(step)),
        (-step, 0, float(step)),
        (0, step, float(step)),
        (0, -step, float(step)),
        (step, step, step * 1.41421356),
        (step, -step, step * 1.41421356),
        (-step, step, step * 1.41421356),
        (-step, -step, step * 1.41421356),
    )

    g_score: dict[tuple[int, int], float] = {start_node: 0.0}
    came_from: dict[tuple[int, int], tuple[int, int]] = {}
    heap: list[tuple[float, float, int, int]] = [
        (h_weight * math.hypot(goal_node[0] - start_node[0], goal_node[1] - start_node[1]), 0.0, start_node[0], start_node[1])
    ]
    closed: set[tuple[int, int]] = set()
    expansions = 0

    while heap and expansions < max_expansions:
        _, cur_g, cx, cz = heapq.heappop(heap)
        cur = (cx, cz)
        if cur in closed:
            continue
        if cur == goal_node:
            path: list[tuple[int, int]] = [goal_node]
            node = goal_node
            while node in came_from:
                node = came_from[node]
                path.append(node)
            path.reverse()
            return path

        closed.add(cur)
        expansions += 1
        _, ha, _ = sample_fn(cx, cz)
        ha_eff = max(ha, SEA_LEVEL)

        for ox, oz, sdist in neighbors:
            nx = cx + ox
            nz = cz + oz
            if nx < min_x or nx > max_x or nz < min_z or nz > max_z:
                continue
            nxt = (nx, nz)
            if nxt in closed:
                continue
            if not _astar_edge_clear(cx, cz, nx, nz, blocked_sites, goal_node=goal_node):
                continue

            _, hb, is_river_b = sample_fn(nx, nz)
            cost = sdist
            if is_river_b or hb < SEA_LEVEL:
                cost += 3.5 * sdist
            dh = abs(max(hb, SEA_LEVEL) - ha_eff)
            if dh == 2:
                cost += 1.2
            elif dh in (3, 4):
                cost += 4.0 * dh
            elif dh >= 5:
                cost += 25.0 * dh

            # 고대 유적 주변 회피 가중치 (대각 중간점 포함, 유적 반경 12블록 강력 회피)
            mx_lm = (cx + nx) // 2
            mz_lm = (cz + nz) // 2
            ccx, _ = floor_div_mod(nx, CHUNK_SIZE)
            ccz, _ = floor_div_mod(nz, CHUNK_SIZE)
            near_lm = False
            for dcz in (-1, 0, 1):
                for dcx in (-1, 0, 1):
                    lm = lm_by_chunk.get((ccx + dcx, ccz + dcz))
                    if lm is not None:
                        ldx = nx - lm[0]
                        ldz = nz - lm[1]
                        if ldx * ldx + ldz * ldz < 144:
                            near_lm = True
                            break
                        mdx = mx_lm - lm[0]
                        mdz = mz_lm - lm[1]
                        if mdx * mdx + mdz * mdz < 100:
                            near_lm = True
                            break
                if near_lm:
                    break
            if near_lm:
                cost += 450.0

            if nxt in reused_coarse:
                cost *= 0.45

            cand_g = cur_g + cost
            if cand_g < g_score.get(nxt, math.inf):
                g_score[nxt] = cand_g
                came_from[nxt] = cur
                h_est = math.hypot(goal_node[0] - nx, goal_node[1] - nz)
                heapq.heappush(heap, (cand_g + h_weight * h_est, cand_g, nx, nz))

    # 확장 한도 도달 시 보호 구역·거점 우회 기하 폴백 A* 실행 (직선 관통 금지)
    return _astar_geometric_fallback(
        start_node,
        goal_node,
        step=step,
        blocked_sites=blocked_sites,
    )


def _upsample_4conn(waypoints: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """다중 제어점을 모든 인접 칸이 |dx|+|dz|==1인 4-연결 1블록 중심선으로 확장한다."""
    if not waypoints:
        return []
    out: list[tuple[int, int]] = [waypoints[0]]
    for idx in range(1, len(waypoints)):
        x0, z0 = out[-1]
        x1, z1 = waypoints[idx]
        if x0 == x1 and z0 == z1:
            continue
        dx = abs(x1 - x0)
        dz = abs(z1 - z0)
        sx = 1 if x1 > x0 else -1
        sz = 1 if z1 > z0 else -1
        err = dx - dz
        cx, cz = x0, z0
        while cx != x1 or cz != z1:
            e2 = 2 * err
            step_x = e2 > -dz
            step_z = e2 < dx
            if step_x and step_z:
                # 대각 이동을 두 번의 4-연결 이동으로 분할
                err -= dz
                cx += sx
                if not out or out[-1] != (cx, cz):
                    out.append((cx, cz))
                err += dx
                cz += sz
                if not out or out[-1] != (cx, cz):
                    out.append((cx, cz))
            elif step_x:
                err -= dz
                cx += sx
                if not out or out[-1] != (cx, cz):
                    out.append((cx, cz))
            else:
                err += dx
                cz += sz
                if not out or out[-1] != (cx, cz):
                    out.append((cx, cz))

    # 자기 교차 루프 및 1블록 왕복 제거로 깔끔한 단순 중심선 보장
    cleaned: list[tuple[int, int]] = []
    pos_index: dict[tuple[int, int], int] = {}
    for pt in out:
        prev_idx = pos_index.get(pt)
        if prev_idx is not None:
            while len(cleaned) - 1 > prev_idx:
                removed = cleaned.pop()
                pos_index.pop(removed, None)
        else:
            pos_index[pt] = len(cleaned)
            cleaned.append(pt)
    return cleaned


def _sample_path_heights_adaptive(
    pts: list[tuple[int, int]],
    sample_fn,
    stride: int = 4,
) -> list[int]:
    """스트라이드 4로 성글게 샘플링하고 수변·급경사 구간만 1블록 정밀 보강한다."""
    n = len(pts)
    if n == 0:
        return []
    heights: list[int | None] = [None] * n
    anchors = list(range(0, n, stride))
    if anchors[-1] != n - 1:
        anchors.append(n - 1)
    for idx in anchors:
        _, h, _ = sample_fn(pts[idx][0], pts[idx][1])
        heights[idx] = h

    for a_i in range(len(anchors) - 1):
        i0 = anchors[a_i]
        i1 = anchors[a_i + 1]
        h0 = heights[i0]
        h1 = heights[i1]
        assert h0 is not None and h1 is not None
        if i1 - i0 <= 1:
            continue
        if h0 <= SEA_LEVEL + 1 or h1 <= SEA_LEVEL + 1 or abs(h0 - h1) >= 3:
            for k in range(i0 + 1, i1):
                _, hk, _ = sample_fn(pts[k][0], pts[k][1])
                heights[k] = hk
        else:
            span = i1 - i0
            for k in range(i0 + 1, i1):
                frac = (k - i0) / span
                heights[k] = int(round(h0 + (h1 - h0) * frac))

    return [h if h is not None else SEA_LEVEL + 2 for h in heights]


def _tangent_perp(pts: list[tuple[int, int]], idx: int) -> tuple[int, int]:
    """경로 인덱스 idx에서의 수직 단위 축((0,1) 또는 (1,0))을 반환한다."""
    n = len(pts)
    if n <= 1:
        return (1, 0)
    i0 = max(0, idx - 1)
    i1 = min(n - 1, idx + 1)
    tx = pts[i1][0] - pts[i0][0]
    tz = pts[i1][1] - pts[i0][1]
    if abs(tx) >= abs(tz):
        return (0, 1)
    return (1, 0)


def _grade_and_bridge(
    edge_id: str,
    from_id: str,
    to_id: str,
    pts: list[tuple[int, int]],
    start_y: int,
    end_y: int,
    sample_fn,
    *,
    allow_wet_end: bool = False,
) -> tuple[RoadEdge, list[tuple[int, int, bool]]]:
    """1-Lipschitz(|dy|<=1) 구배 보정 + 아치형 다리 구간 검출 + 교각 계산을 수행한다.

    반환: (RoadEdge, spans) — spans 각 원소는 (s, e, is_water_bridge)
    """
    n = len(pts)
    if n == 0:
        return RoadEdge(edge_id, from_id, to_id, (), ()), []
    if n == 1:
        x0, z0 = pts[0]
        return RoadEdge(edge_id, from_id, to_id, ((x0, start_y, z0),), ()), []

    nat_h = _sample_path_heights_adaptive(pts, sample_fn, stride=4)

    # 수역 판정 (중심 및 수변 ±1 측면 포함)
    is_w = [False] * n
    end_limit = n if allow_wet_end else n - 1
    for k in range(1, end_limit):
        if nat_h[k] < SEA_LEVEL:
            is_w[k] = True
        elif nat_h[k] == SEA_LEVEL:
            px, pz = _tangent_perp(pts, k)
            x, z = pts[k]
            _, h_l, _ = sample_fn(x - px, z - pz)
            _, h_r, _ = sample_fn(x + px, z + pz)
            if h_l < SEA_LEVEL or h_r < SEA_LEVEL:
                is_w[k] = True
    is_w[0] = False
    if not allow_wet_end:
        is_w[-1] = False

    # 1~2블록 소규모 모래톱(수역 사이 육지 섬)을 하나의 연속 다리로 병합
    k = 1
    while k < end_limit:
        if not is_w[k] and is_w[k - 1]:
            end_dry = k
            while end_dry < end_limit and not is_w[end_dry]:
                end_dry += 1
            if end_dry < end_limit and is_w[end_dry] and (end_dry - k) <= 2:
                for m in range(k, end_dry):
                    is_w[m] = True
            k = end_dry
        else:
            k += 1

    # 연속 수역 구간 추출
    water_spans: list[tuple[int, int]] = []
    k = 1
    while k < end_limit:
        if is_w[k]:
            s = k
            while k < end_limit and is_w[k]:
                k += 1
            e = k - 1
            water_spans.append((s, e))
        else:
            k += 1

    # 하한선 req_y 설정 (길이 >= 4 수역 다리는 전 구간 deck_y >= 17 보장 -> 3폭 전체 y=15,16 보트 통과)
    req_y = [SEA_LEVEL + 1] * n
    req_y[0] = start_y
    req_y[-1] = max(end_y, SEA_LEVEL + 2) if (allow_wet_end and is_w[-1]) else end_y
    for s, e in water_spans:
        span_len = e - s + 1
        if span_len >= 4:
            for m in range(s, e + 1):
                req_y[m] = max(req_y[m], SEA_LEVEL + 3)
        else:
            for m in range(s, e + 1):
                req_y[m] = max(req_y[m], SEA_LEVEL + 2)

    eff_end_y = max(end_y, req_y[-1]) if (allow_wet_end and is_w[-1]) else end_y
    if allow_wet_end and is_w[-1]:
        eff_end_y = min(eff_end_y, start_y + (n - 1), WORLD_HEIGHT - 6)

    # 초기 목표 고도 + 3패스 이동평균 스무딩 (건조 구간)
    deck_f = [float(max(req_y[k], nat_h[k])) for k in range(n)]
    deck_f[0] = float(start_y)
    deck_f[-1] = float(eff_end_y)
    for _ in range(3):
        nxt_f = list(deck_f)
        for m in range(1, n - 1):
            if not is_w[m]:
                avg = (deck_f[m - 1] + deck_f[m] + deck_f[m + 1]) / 3.0
                nxt_f[m] = max(float(req_y[m]), avg)
        deck_f = nxt_f

    deck_i = [int(round(v)) for v in deck_f]
    deck_i[0] = start_y
    deck_i[-1] = eff_end_y

    # 양 끝점 도달 가능 원뿔(ub) 및 최소 요구 고도(req_y) 클램프
    for m in range(n):
        ub = min(start_y + m, eff_end_y + (n - 1 - m))
        val = min(deck_i[m], ub)
        if val < req_y[m]:
            val = min(req_y[m], ub)
        deck_i[m] = max(SEA_LEVEL + 1, min(WORLD_HEIGHT - 6, val))
    deck_i[0] = start_y
    deck_i[-1] = eff_end_y

    # 정확 1-Lipschitz 전진·후진 이완 (|deck_i[m] - deck_i[m-1]| <= 1 수학적 보장)
    for m in range(1, n):
        if deck_i[m] < deck_i[m - 1] - 1:
            deck_i[m] = deck_i[m - 1] - 1
    for m in range(n - 2, -1, -1):
        if deck_i[m] < deck_i[m + 1] - 1:
            deck_i[m] = deck_i[m + 1] - 1

    # 협곡 고가교(건조 지형 대비 +3 이상 상승이 2블록 이상 연속) 검출
    in_water_span = [False] * n
    for s, e in water_spans:
        for m in range(s, e + 1):
            in_water_span[m] = True

    all_spans: list[tuple[int, int, bool]] = [(s, e, True) for s, e in water_spans]
    k = 1
    while k < n - 1:
        if not in_water_span[k] and deck_i[k] >= nat_h[k] + 3 and deck_i[k] >= SEA_LEVEL + 2:
            s = k
            while (
                k < n - 1
                and not in_water_span[k]
                and deck_i[k] >= nat_h[k] + 3
                and deck_i[k] >= SEA_LEVEL + 2
            ):
                k += 1
            e = k - 1
            if e - s + 1 >= 2:
                all_spans.append((s, e, False))
        else:
            k += 1
    all_spans.sort(key=lambda item: item[0])

    centerline = tuple((pts[m][0], deck_i[m], pts[m][1]) for m in range(n))

    # BridgeSpan 및 바닥 접지 교각 계산 (최종 상판 고도 동기화는 _finalize_bridge_piers에서 확정)
    bridge_spans: list[BridgeSpan] = []
    for s, e, is_water_bridge in all_spans:
        span_len = e - s + 1
        span_cells = tuple(centerline[m] for m in range(s, e + 1))
        min_dy = min(c[1] for c in span_cells)

        # 중앙 항로 및 중심선 보호: L >= 4 수역 다리의 모든 내부 중심선과 중앙 3블록 채널은 교각 배치 금지
        protected_channel_xz: set[tuple[int, int]] = set()
        if is_water_bridge and span_len >= 4:
            mid = (s + e) // 2
            for m in range(s + 1, e):
                cx_m, cz_m = pts[m]
                protected_channel_xz.add((cx_m, cz_m))
                if abs(m - mid) <= 1:
                    px, pz = _tangent_perp(pts, m)
                    for off in (-1, 0, 1):
                        protected_channel_xz.add((cx_m + px * off, cz_m + pz * off))

        pier_indices: list[int] = [s]
        if e != s:
            pier_indices.append(e)
        if span_len >= 10:
            mid = (s + e) // 2
            k_p = s + 6
            while k_p <= e - 4:
                chosen = k_p
                if abs(chosen - mid) <= 1:
                    if mid + 2 <= e - 4:
                        chosen = mid + 2
                    elif mid - 2 >= s + 4:
                        chosen = mid - 2
                    else:
                        chosen = -1
                if chosen >= 0 and chosen not in pier_indices:
                    pier_indices.append(chosen)
                k_p += 6
        pier_indices.sort()

        pier_cols: list[tuple[int, int, int, int]] = []
        seen_pier_xz: set[tuple[int, int]] = set()
        for m in pier_indices:
            cx_m, dy_m, cz_m = centerline[m]
            px, pz = _tangent_perp(pts, m)
            for off in (-1, 1):
                wx = cx_m + px * off
                wz = cz_m + pz * off
                if (wx, wz) in seen_pier_xz or _in_sanctuary(wx, wz):
                    continue
                # 사선/꺾임 교량에서 교각이 중심선 또는 중앙 보트 항로를 막으면 외측 ±2로 이동
                if (wx, wz) in protected_channel_xz:
                    wx = cx_m + px * (off * 2)
                    wz = cz_m + pz * (off * 2)
                    if (wx, wz) in seen_pier_xz or _in_sanctuary(wx, wz) or (wx, wz) in protected_channel_xz:
                        continue
                _, bed_h, _ = sample_fn(wx, wz)
                top_y = dy_m - 1
                if is_water_bridge:
                    bottom_y = max(1, min(bed_h, SEA_LEVEL, top_y))
                else:
                    bottom_y = max(1, min(bed_h, top_y))
                if top_y >= bottom_y:
                    seen_pier_xz.add((wx, wz))
                    pier_cols.append((wx, bottom_y, top_y, wz))

        bridge_spans.append(
            BridgeSpan(
                edge_id=edge_id,
                cells=span_cells,
                min_deck_y=min_dy,
                pier_columns=tuple(pier_cols),
            )
        )

    edge = RoadEdge(
        edge_id=edge_id,
        from_id=from_id,
        to_id=to_id,
        centerline=centerline,
        bridges=tuple(bridge_spans),
    )
    return edge, all_spans


# ---------------------------------------------------------------------------
# 길가 여관(Roadside Inn) 배치 & 진입 지선 연결
# ---------------------------------------------------------------------------


def _place_roadside_inns(
    seed: int,
    main_roads: list[RoadEdge],
    towns: list[_PlacedSite],
    sample_fn,
    lm_by_chunk: dict[tuple[int, int], tuple[int, int]],
) -> list[tuple[_PlacedSite, tuple[int, int, int]]]:
    """장거리 도로변에 2~4개의 길가 여관(>=2 보장)과 도로 접속점을 결정한다."""
    all_placed: list[_PlacedSite] = list(towns)
    chosen_inns: list[tuple[_PlacedSite, tuple[int, int, int]]] = []
    target_max = 4

    sorted_roads = sorted(
        main_roads,
        key=lambda e: (-len(e.centerline), e.edge_id),
    )

    # 모든 주 도로 중심선 좌표를 청크 버킷으로 색인해 여관 부지(±5)가 도로와 겹치지 않도록 보장
    road_buckets: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for edge in main_roads:
        for rx_c, _, rz_c in edge.centerline:
            bx, _ = floor_div_mod(rx_c, CHUNK_SIZE)
            bz, _ = floor_div_mod(rz_c, CHUNK_SIZE)
            road_buckets.setdefault((bx, bz), []).append((rx_c, rz_c))

    def _clears_all_main_roads(ix: int, iz: int, margin: int = _INN_FOOTPRINT_R + 2) -> bool:
        bx, _ = floor_div_mod(ix, CHUNK_SIZE)
        bz, _ = floor_div_mod(iz, CHUNK_SIZE)
        for dbz in (-1, 0, 1):
            for dbx in (-1, 0, 1):
                pts_b = road_buckets.get((bx + dbx, bz + dbz))
                if not pts_b:
                    continue
                for rx_c, rz_c in pts_b:
                    if abs(rx_c - ix) <= margin and abs(rz_c - iz) <= margin:
                        return False
        return True

    def _run_pass(
        roads_to_scan: list[RoadEdge],
        t_min: float,
        t_max: float,
        offsets: tuple[int, ...],
        strict_lm: bool,
        skip_bridges: bool,
        min_len: int,
        limit: int,
    ) -> None:
        for edge in roads_to_scan:
            if len(chosen_inns) >= limit:
                return
            cl = edge.centerline
            n = len(cl)
            if n < min_len:
                continue
            i_start = max(3, int(n * t_min))
            i_end = min(n - 4, int(n * t_max))
            if i_end < i_start:
                continue

            # 교량 및 교량 진입부(±4블록) 제외 집합 계산
            bridge_near: set[int] = set()
            if skip_bridges and edge.bridges:
                bridge_xz = {(bx, bz) for sp in edge.bridges for (bx, _, bz) in sp.cells}
                for m, (cx_m, _, cz_m) in enumerate(cl):
                    if (cx_m, cz_m) in bridge_xz:
                        for dm in range(-4, 5):
                            bridge_near.add(m + dm)

            # 8개 균등 지점 탐색
            step_i = max(1, (i_end - i_start) // 7)
            sample_indices = list(range(i_start, i_end + 1, step_i))

            best_score = math.inf
            best_cand: tuple[_PlacedSite, tuple[int, int, int]] | None = None
            for idx in sample_indices:
                if skip_bridges and idx in bridge_near:
                    continue
                rx, ry, rz = cl[idx]
                tx = cl[min(n - 1, idx + 2)][0] - cl[max(0, idx - 2)][0]
                tz = cl[min(n - 1, idx + 2)][2] - cl[max(0, idx - 2)][2]
                tlen = math.hypot(tx, tz)
                if tlen < 1e-6:
                    nx_f, nz_f = 0.0, 1.0
                else:
                    nx_f, nz_f = -tz / tlen, tx / tlen

                for off in offsets:
                    for side in (-1, 1):
                        ix = int(round(rx + nx_f * side * off))
                        iz = int(round(rz + nz_f * side * off))
                        if not _clears_sanctuary(ix, iz, _INN_SAFE_R):
                            continue
                        if not _clears_all_main_roads(ix, iz):
                            continue
                        if not _clears_anti_clump(ix, iz, "inn", _INN_SAFE_R, all_placed):
                            continue
                        d_lm = _min_landmark_dist(ix, iz, lm_by_chunk, search_chunks=2)
                        if strict_lm and d_lm <= _INN_SAFE_R + 6.0:
                            continue
                        lm_pen = 800.0 if d_lm <= _INN_SAFE_R + 6.0 else 0.0

                        wet, mtn, span, base_y, biome = _evaluate_site_5pt(ix, iz, 4, sample_fn)
                        # 진입 지선이 1-Lipschitz 연결되도록 도로 고도 근처로 클램프
                        dist_to_road = max(2, int(math.hypot(ix - rx, iz - rz)) - _INN_FOOTPRINT_R)
                        max_delta = max(1, dist_to_road)
                        clamped_y = max(
                            SEA_LEVEL + 2,
                            min(WORLD_HEIGHT - 10, max(ry - max_delta, min(ry + max_delta, base_y))),
                        )
                        score = (
                            wet * 100.0
                            + mtn * 20.0
                            + span * 5.0
                            + abs(clamped_y - ry) * 3.0
                            + lm_pen
                            + hash2f(ix, iz, seed + 3037) * 0.2
                        )
                        if score < best_score:
                            best_score = score
                            inn_id = f"inn_{len(chosen_inns) + 1}"
                            best_cand = (
                                _PlacedSite(
                                    settlement_id=inn_id,
                                    kind="inn",
                                    center_x=ix,
                                    center_z=iz,
                                    base_y=clamped_y,
                                    footprint_radius=_INN_FOOTPRINT_R,
                                    safe_radius=_INN_SAFE_R,
                                    biome=biome,
                                ),
                                (rx, ry, rz),
                            )

            if best_cand is not None:
                site, anchor = best_cand
                chosen_inns.append((site, anchor))
                all_placed.append(site)

    # 1차 패스: 길이 >= 85 건조 도로 중앙부(t in [0.35, 0.65], 교량·도로 겹침 회피)에 최대 4개 배치
    _run_pass(sorted_roads, 0.35, 0.65, (8, 9, 10), True, True, 85, target_max)

    # 2차 보장 폴백: 2개 미만이면 전체 도로로 구간·오프셋 확장하여 최소 2개 확보
    if len(chosen_inns) < 2:
        _run_pass(sorted_roads, 0.20, 0.80, (8, 9, 10, 11), True, True, 30, 2)
    if len(chosen_inns) < 2:
        _run_pass(sorted_roads, 0.15, 0.85, (8, 9, 10, 11), False, False, 20, 2)

    return chosen_inns


# ---------------------------------------------------------------------------
# 오픈-코트야드 거점 복셀 설계도 & 시설/NPC 레코드 빌더
# ---------------------------------------------------------------------------


def _build_settlement_record(
    site: _PlacedSite,
    name: str,
    extra_facilities: tuple[SettlementFacility, ...] = (),
) -> SettlementRecord:
    sid = site.settlement_id
    cx = site.center_x
    cz = site.center_z
    by = site.base_y
    y_stand = by + 1

    if site.kind == "city":
        facilities: list[SettlementFacility] = [
            SettlementFacility(f"{sid}:portal", sid, "portal", cx + 0, y_stand, cz - 1, 0.0),
            SettlementFacility(f"{sid}:shop", sid, "shop", cx + 7, y_stand, cz - 6, 0.0),
            SettlementFacility(f"{sid}:inn", sid, "inn", cx - 7, y_stand, cz - 6, 0.0),
            SettlementFacility(f"{sid}:workbench", sid, "workbench", cx - 9, y_stand, cz + 4, 0.0),
            SettlementFacility(f"{sid}:furnace", sid, "furnace", cx - 7, y_stand, cz + 4, 0.0),
            SettlementFacility(f"{sid}:cooking_pot", sid, "cooking_pot", cx - 5, y_stand, cz + 4, 0.0),
            SettlementFacility(f"{sid}:alchemy_bench", sid, "alchemy_bench", cx - 4, y_stand, cz + 6, 90.0),
            SettlementFacility(f"{sid}:signpost", sid, "signpost", cx + 2, y_stand, cz + 2, 0.0),
            SettlementFacility(f"{sid}:boundary_nw", sid, "boundary_post", cx - 11, y_stand, cz - 11, 0.0),
            SettlementFacility(f"{sid}:boundary_ne", sid, "boundary_post", cx + 11, y_stand, cz - 11, 0.0),
            SettlementFacility(f"{sid}:boundary_sw", sid, "boundary_post", cx - 11, y_stand, cz + 11, 0.0),
            SettlementFacility(f"{sid}:boundary_se", sid, "boundary_post", cx + 11, y_stand, cz + 11, 0.0),
        ]
        facilities.extend(extra_facilities)
        npcs = (
            NpcBlueprint(
                f"{sid}:shopkeeper",
                sid,
                "shopkeeper",
                "label.npc_shopkeeper",
                cx + 8.5,
                float(y_stand),
                cz - 4.5,
                0.0,
                "shop",
            ),
            NpcBlueprint(
                f"{sid}:innkeeper",
                sid,
                "innkeeper",
                "label.npc_innkeeper",
                cx - 7.5,
                float(y_stand),
                cz - 4.5,
                0.0,
                "inn",
            ),
            NpcBlueprint(
                f"{sid}:portal_keeper",
                sid,
                "portal_keeper",
                "label.npc_portal_keeper",
                cx - 1.5,
                float(y_stand),
                cz + 0.5,
                90.0,
                "portal",
            ),
            NpcBlueprint(
                f"{sid}:guard",
                sid,
                "guard",
                "label.npc_guard",
                cx + 2.5,
                float(y_stand),
                cz + 10.5,
                0.0,
                "",
            ),
            NpcBlueprint(
                f"{sid}:villager",
                sid,
                "villager",
                "label.npc_villager",
                cx + 4.5,
                float(y_stand),
                cz + 4.5,
                225.0,
                "",
            ),
        )
        return SettlementRecord(
            settlement_id=sid,
            kind="city",
            name=name,
            center_x=cx,
            center_z=cz,
            base_y=by,
            footprint_radius=site.footprint_radius,
            safe_radius=site.safe_radius,
            biome=site.biome,
            has_portal=True,
            has_shop=True,
            has_inn=True,
            portal_pos=(cx + 0, y_stand, cz + 1),
            inn_respawn_pos=(cx - 5.5, by + 1.05, cz - 3.5),
            facilities=tuple(facilities),
            npcs=npcs,
        )

    if site.kind == "village":
        facilities = [
            SettlementFacility(f"{sid}:portal", sid, "portal", cx + 0, y_stand, cz - 1, 0.0),
            SettlementFacility(f"{sid}:inn", sid, "inn", cx - 5, y_stand, cz - 5, 0.0),
            SettlementFacility(f"{sid}:signpost", sid, "signpost", cx + 3, y_stand, cz + 3, 0.0),
            SettlementFacility(f"{sid}:boundary_nw", sid, "boundary_post", cx - 2, y_stand, cz - 7, 0.0),
            SettlementFacility(f"{sid}:boundary_ne", sid, "boundary_post", cx + 2, y_stand, cz - 7, 0.0),
            SettlementFacility(f"{sid}:boundary_sw", sid, "boundary_post", cx - 2, y_stand, cz + 7, 0.0),
            SettlementFacility(f"{sid}:boundary_se", sid, "boundary_post", cx + 2, y_stand, cz + 7, 0.0),
        ]
        npcs = (
            NpcBlueprint(
                f"{sid}:innkeeper",
                sid,
                "innkeeper",
                "label.npc_innkeeper",
                cx - 5.5,
                float(y_stand),
                cz - 3.5,
                0.0,
                "inn",
            ),
            NpcBlueprint(
                f"{sid}:portal_keeper",
                sid,
                "portal_keeper",
                "label.npc_portal_keeper",
                cx - 1.5,
                float(y_stand),
                cz + 0.5,
                90.0,
                "portal",
            ),
            NpcBlueprint(
                f"{sid}:villager",
                sid,
                "villager",
                "label.npc_villager",
                cx + 4.5,
                float(y_stand),
                cz + 3.5,
                225.0,
                "",
            ),
        )
        return SettlementRecord(
            settlement_id=sid,
            kind="village",
            name=name,
            center_x=cx,
            center_z=cz,
            base_y=by,
            footprint_radius=site.footprint_radius,
            safe_radius=site.safe_radius,
            biome=site.biome,
            has_portal=True,
            has_shop=False,
            has_inn=True,
            portal_pos=(cx + 0, y_stand, cz + 1),
            inn_respawn_pos=(cx - 3.5, by + 1.05, cz - 3.5),
            facilities=tuple(facilities),
            npcs=npcs,
        )

    # Roadside Inn
    facilities = [
        SettlementFacility(f"{sid}:inn", sid, "inn", cx - 2, y_stand, cz - 2, 0.0),
        SettlementFacility(f"{sid}:signpost", sid, "signpost", cx + 2, y_stand, cz + 3, 0.0),
        SettlementFacility(f"{sid}:boundary_nw", sid, "boundary_post", cx - 5, y_stand, cz - 5, 0.0),
        SettlementFacility(f"{sid}:boundary_ne", sid, "boundary_post", cx + 5, y_stand, cz - 5, 0.0),
        SettlementFacility(f"{sid}:boundary_sw", sid, "boundary_post", cx - 5, y_stand, cz + 5, 0.0),
        SettlementFacility(f"{sid}:boundary_se", sid, "boundary_post", cx + 5, y_stand, cz + 5, 0.0),
    ]
    npcs = (
        NpcBlueprint(
            f"{sid}:innkeeper",
            sid,
            "innkeeper",
            "label.npc_innkeeper",
            cx - 1.5,
            float(y_stand),
            cz + 0.5,
            0.0,
            "inn",
        ),
    )
    return SettlementRecord(
        settlement_id=sid,
        kind="inn",
        name=name,
        center_x=cx,
        center_z=cz,
        base_y=by,
        footprint_radius=site.footprint_radius,
        safe_radius=site.safe_radius,
        biome=site.biome,
        has_portal=False,
        has_shop=False,
        has_inn=True,
        portal_pos=None,
        inn_respawn_pos=(cx + 0.5, by + 1.05, cz + 1.5),
        facilities=tuple(facilities),
        npcs=npcs,
    )


# ---------------------------------------------------------------------------
# 4계층 청크 오버레이 베이커 (부유 WOOD_LOG·부유 LEAVES·y=0 덮어쓰기 원천 차단)
# ---------------------------------------------------------------------------


class _OverlayAccumulator:
    """청크별 지형 정지, 우선순위 계층 복셀, 지표면 갱신, 수목 억제 마스크를 누적한다."""

    __slots__ = (
        "grades",
        "layers",
        "surfaces",
        "no_foliage",
        "touched_xz",
    )

    def __init__(self) -> None:
        # ckey -> dict[(lx, lz), (floor_y, clear_top_y, fill_bid)]
        self.grades: dict[tuple[int, int], dict[tuple[int, int], tuple[int, int, int]]] = {}
        # layer 0..3 -> ckey -> dict[(lx, y, lz), bid]
        self.layers: tuple[
            dict[tuple[int, int], dict[tuple[int, int, int], int]],
            dict[tuple[int, int], dict[tuple[int, int, int], int]],
            dict[tuple[int, int], dict[tuple[int, int, int], int]],
            dict[tuple[int, int], dict[tuple[int, int, int], int]],
        ] = ({}, {}, {}, {})
        # ckey -> dict[(lx, lz), sy]
        self.surfaces: dict[tuple[int, int], dict[tuple[int, int], int]] = {}
        # ckey -> set[col_idx]
        self.no_foliage: dict[tuple[int, int], set[int]] = {}
        # 모든 편집된 월드 XZ 좌표 (수목 억제 2블록 팽창용)
        self.touched_xz: set[tuple[int, int]] = set()

    def set_grade(
        self, wx: int, wz: int, floor_y: int, clear_top_y: int, fill_bid: int
    ) -> None:
        if _in_sanctuary(wx, wz):
            return
        cx, lx = floor_div_mod(wx, CHUNK_SIZE)
        cz, lz = floor_div_mod(wz, CHUNK_SIZE)
        bucket = self.grades.setdefault((cx, cz), {})
        key = (lx, lz)
        prev = bucket.get(key)
        if prev is None:
            bucket[key] = (floor_y, clear_top_y, fill_bid)
        else:
            # fill_bid != 0 우선, 더 넓은 상부 정리 유지
            p_floor, p_clear, p_fill = prev
            new_fill = fill_bid if fill_bid != 0 else p_fill
            new_floor = max(p_floor, floor_y) if new_fill != 0 else min(p_floor, floor_y)
            bucket[key] = (new_floor, max(p_clear, clear_top_y), new_fill)
        self.touched_xz.add((wx, wz))

    def set_voxel(self, layer: int, wx: int, y: int, wz: int, bid: int) -> None:
        if _in_sanctuary(wx, wz):
            return
        if y < 1 or y >= WORLD_HEIGHT:
            return
        cx, lx = floor_div_mod(wx, CHUNK_SIZE)
        cz, lz = floor_div_mod(wz, CHUNK_SIZE)
        bucket = self.layers[layer].setdefault((cx, cz), {})
        bucket[(lx, y, lz)] = int(bid)
        self.touched_xz.add((wx, wz))

    def set_surface(self, wx: int, wz: int, sy: int) -> None:
        if _in_sanctuary(wx, wz):
            return
        cx, lx = floor_div_mod(wx, CHUNK_SIZE)
        cz, lz = floor_div_mod(wz, CHUNK_SIZE)
        bucket = self.surfaces.setdefault((cx, cz), {})
        bucket[(lx, lz)] = max(1, min(WORLD_HEIGHT - 2, int(sy)))

    def dilate_no_foliage(self, radius: int = 2) -> None:
        """모든 편집 열에 대해 _place_tree 최대 수관 반경(2)만큼 수목 생성을 억제한다."""
        if not self.touched_xz:
            return
        r_range = range(-radius, radius + 1)
        horiz: set[tuple[int, int]] = set()
        for wx, wz in self.touched_xz:
            for dx in r_range:
                horiz.add((wx + dx, wz))
        dilated: set[tuple[int, int]] = set()
        for hx, hz in horiz:
            for dz in r_range:
                dilated.add((hx, hz + dz))
        min_x, max_x = SPAWN_SANCTUARY_MIN_X, SPAWN_SANCTUARY_MAX_X
        min_z, max_z = SPAWN_SANCTUARY_MIN_Z, SPAWN_SANCTUARY_MAX_Z
        no_fol = self.no_foliage
        for nx, nz in dilated:
            if min_x <= nx <= max_x and min_z <= nz <= max_z:
                continue
            cx = nx >> 4
            lx = nx & 15
            cz = nz >> 4
            lz = nz & 15
            ckey = (cx, cz)
            bucket = no_fol.get(ckey)
            if bucket is None:
                bucket = set()
                no_fol[ckey] = bucket
            bucket.add((lz << 4) | lx)

    def freeze(self) -> dict[tuple[int, int], ChunkOverlay]:
        self.dilate_no_foliage(radius=2)
        all_ckeys: set[tuple[int, int]] = set(self.grades.keys())
        all_ckeys.update(self.surfaces.keys())
        all_ckeys.update(self.no_foliage.keys())
        for layer_map in self.layers:
            all_ckeys.update(layer_map.keys())

        frozen: dict[tuple[int, int], ChunkOverlay] = {}
        for ckey in sorted(all_ckeys):
            g_map = self.grades.get(ckey)
            col_grades = (
                tuple(
                    (lx, lz, fy, cty, fbid)
                    for (lx, lz), (fy, cty, fbid) in sorted(g_map.items())
                )
                if g_map
                else ()
            )
            # 우선순위 0 -> 1 -> 2 -> 3 순으로 병합 (상위 계층이 하위 계층을 덮어씀)
            merged_vox: dict[tuple[int, int, int], int] = {}
            for layer_map in self.layers:
                l_bucket = layer_map.get(ckey)
                if l_bucket:
                    merged_vox.update(l_bucket)
            voxels = (
                tuple(
                    (lx, y, lz, bid)
                    for (lx, y, lz), bid in sorted(merged_vox.items())
                )
                if merged_vox
                else ()
            )
            s_map = self.surfaces.get(ckey)
            surf_ov = (
                tuple((lx, lz, sy) for (lx, lz), sy in sorted(s_map.items()))
                if s_map
                else ()
            )
            nf = frozenset(self.no_foliage.get(ckey, ()))
            frozen[ckey] = ChunkOverlay(
                column_grades=col_grades,
                voxels=voxels,
                surface_overrides=surf_ov,
                no_foliage=nf,
            )
        return frozen


def _stamp_open_building(
    acc: _OverlayAccumulator,
    cx: int,
    cz: int,
    by: int,
    x_min: int,
    x_max: int,
    z_min: int,
    z_max: int,
    *,
    back_west: bool,
    back_east: bool,
    back_north: bool,
    back_south: bool,
    roof_z_range: tuple[int, int],
    floor_bid: int = int(BlockId.PLANKS),
    wall_bid: int = int(BlockId.PLANKS),
    roof_bid: int = int(BlockId.SLATE_STONE),
) -> None:
    """쿼터뷰 시인성을 위해 앞면이 개방된 오픈-코트야드 건물 복셀을 배치한다.

    Invariant: WOOD_LOG는 바닥(by)에 접지된 수직 모서리 기둥에만 사용하여 부유 원목을 방지한다.
    """
    for dz in range(z_min, z_max + 1):
        for dx in range(x_min, x_max + 1):
            wx, wz = cx + dx, cz + dz
            acc.set_voxel(1, wx, by, wz, floor_bid)

            on_w = back_west and dx == x_min
            on_e = back_east and dx == x_max
            on_n = back_north and dz == z_min
            on_s = back_south and dz == z_max
            is_wall = on_w or on_e or on_n or on_s
            is_corner = (dx in (x_min, x_max)) and (dz in (z_min, z_max))

            if is_wall:
                for dy in (1, 2, 3):
                    bid = int(BlockId.WOOD_LOG) if is_corner else wall_bid
                    acc.set_voxel(2, wx, by + dy, wz, bid)

            if roof_z_range[0] <= dz <= roof_z_range[1]:
                acc.set_voxel(2, wx, by + 4, wz, roof_bid)


def _stamp_settlement(
    acc: _OverlayAccumulator,
    rec: SettlementRecord,
    road_step_cells: set[tuple[int, int, int]],
) -> None:
    cx = rec.center_x
    cz = rec.center_z
    by = rec.base_y
    r = rec.footprint_radius

    # 1) 전체 부지 평탄화 및 기초 석축 스커트 + 건조 지표면 갱신
    for dz in range(-r, r + 1):
        for dx in range(-r, r + 1):
            wx, wz = cx + dx, cz + dz
            acc.set_grade(wx, wz, by, by + 6, int(BlockId.COBBLESTONE))
            acc.set_surface(wx, wz, by)
            # 기본 포장: 조약돌
            acc.set_voxel(1, wx, by, wz, int(BlockId.COBBLESTONE))

    # 4방위 출입문 문턱을 도로 스텝으로 등록해 원활한 단차 오름 지원
    for gate_dx, gate_dz in ((0, -r), (0, r), (-r, 0), (r, 0)):
        for off in (-1, 0, 1):
            if gate_dx == 0:
                gx, gz = cx + off, cz + gate_dz
            else:
                gx, gz = cx + gate_dx, cz + off
            if not _in_sanctuary(gx, gz):
                road_step_cells.add((gx, by, gz))

    if rec.kind == "city":
        # 중앙 7x7 광장 점판암 테두리
        for dz in range(-3, 4):
            for dx in range(-3, 4):
                if abs(dx) == 3 or abs(dz) == 3:
                    acc.set_voxel(1, cx + dx, by, cz + dz, int(BlockId.SLATE_STONE))

        # 포탈 아치 (dz = -2, 기둥 ±2, 상인방 y = by+4, 중앙 수정 키스톤)
        for px in (-2, 2):
            for dy in (1, 2, 3):
                acc.set_voxel(2, cx + px, by + dy, cz - 2, int(BlockId.SLATE_STONE))
        for lx in range(-2, 3):
            bid = int(BlockId.CRYSTAL_BLOCK) if lx == 0 else int(BlockId.SLATE_STONE)
            acc.set_voxel(2, cx + lx, by + 4, cz - 2, bid)

        # 북서(NW) 여관 본채 ([-10..-4, -10..-4], 남쪽 베란다 개방)
        _stamp_open_building(
            acc, cx, cz, by, -10, -4, -10, -4,
            back_west=True, back_east=False, back_north=True, back_south=False,
            roof_z_range=(-10, -8),
            floor_bid=int(BlockId.PLANKS),
            wall_bid=int(BlockId.PLANKS),
            roof_bid=int(BlockId.SLATE_STONE),
        )
        # 북동(NE) 상점 파빌리온 ([4..10, -10..-4], 남쪽 매대 광장 개방)
        _stamp_open_building(
            acc, cx, cz, by, 4, 10, -10, -4,
            back_west=False, back_east=False, back_north=True, back_south=False,
            roof_z_range=(-10, -8),
            floor_bid=int(BlockId.PLANKS),
            wall_bid=int(BlockId.COBBLESTONE),
            roof_bid=int(BlockId.PLANKS),
        )
        # 상점 전면 접지 기둥 (4, -6), (10, -6)
        for px in (4, 10):
            for dy in (1, 2, 3):
                acc.set_voxel(2, cx + px, by + dy, cz - 6, int(BlockId.WOOD_LOG))

        # 남서(SW) 공용 제작 지구(dz in [3..6] 노천 석재) + 민가 #2 ([-10..-6, 7..10])
        _stamp_open_building(
            acc, cx, cz, by, -10, -6, 7, 10,
            back_west=True, back_east=False, back_north=False, back_south=True,
            roof_z_range=(9, 10),
            floor_bid=int(BlockId.PLANKS),
            wall_bid=int(BlockId.PLANKS),
            roof_bid=int(BlockId.SLATE_STONE),
        )

        # 남동(SE) 민가 #1 ([6..10, 6..10], 북서 광장 방향 개방)
        _stamp_open_building(
            acc, cx, cz, by, 6, 10, 6, 10,
            back_west=False, back_east=True, back_north=False, back_south=True,
            roof_z_range=(9, 10),
            floor_bid=int(BlockId.PLANKS),
            wall_bid=int(BlockId.PLANKS),
            roof_bid=int(BlockId.SLATE_STONE),
        )

        # 외곽 성벽(±12) 및 4방위 3블록 개방 성문
        for d in range(-r, r + 1):
            for edge_dx, edge_dz in ((d, -r), (d, r), (-r, d), (r, d)):
                if abs(edge_dx) <= 1 or abs(edge_dz) <= 1:
                    continue
                wx, wz = cx + edge_dx, cz + edge_dz
                is_corner = abs(edge_dx) == r and abs(edge_dz) == r
                is_gatepost = (abs(edge_dx) == 2 and abs(edge_dz) == r) or (
                    abs(edge_dz) == 2 and abs(edge_dx) == r
                )
                acc.set_voxel(2, wx, by + 1, wz, int(BlockId.COBBLESTONE))
                if is_corner:
                    acc.set_voxel(2, wx, by + 2, wz, int(BlockId.COBBLESTONE))
                    acc.set_voxel(2, wx, by + 3, wz, int(BlockId.SLATE_STONE))
                elif is_gatepost:
                    acc.set_voxel(2, wx, by + 2, wz, int(BlockId.WOOD_LOG))
                    acc.set_voxel(2, wx, by + 3, wz, int(BlockId.SLATE_STONE))

    elif rec.kind == "village":
        # 중앙 5x5 광장 테두리
        for dz in range(-2, 3):
            for dx in range(-2, 3):
                if abs(dx) == 2 or abs(dz) == 2:
                    acc.set_voxel(1, cx + dx, by, cz + dz, int(BlockId.SLATE_STONE))

        # 포탈 아치 (dz = -2, 기둥 ±2, 상인방 y = by+4, 중앙 수정 키스톤 — 3폭 중앙 도로 보존)
        for px in (-2, 2):
            for dy in (1, 2, 3):
                acc.set_voxel(2, cx + px, by + dy, cz - 2, int(BlockId.SLATE_STONE))
        for lx in range(-2, 3):
            bid = int(BlockId.CRYSTAL_BLOCK) if lx == 0 else int(BlockId.SLATE_STONE)
            acc.set_voxel(2, cx + lx, by + 4, cz - 2, bid)

        # 북서(NW) 마을 여관 ([-7..-3, -7..-3])
        _stamp_open_building(
            acc, cx, cz, by, -7, -3, -7, -3,
            back_west=True, back_east=False, back_north=True, back_south=False,
            roof_z_range=(-7, -6),
            floor_bid=int(BlockId.PLANKS),
            wall_bid=int(BlockId.PLANKS),
            roof_bid=int(BlockId.PLANKS),
        )
        # 북동(NE) 민가 #1 ([3..7, -7..-4])
        _stamp_open_building(
            acc, cx, cz, by, 3, 7, -7, -4,
            back_west=False, back_east=True, back_north=True, back_south=False,
            roof_z_range=(-7, -6),
            floor_bid=int(BlockId.PLANKS),
            wall_bid=int(BlockId.PLANKS),
            roof_bid=int(BlockId.PLANKS),
        )
        # 남서(SW) 민가 #2 ([-7..-3, 4..7])
        _stamp_open_building(
            acc, cx, cz, by, -7, -3, 4, 7,
            back_west=True, back_east=False, back_north=False, back_south=True,
            roof_z_range=(6, 7),
            floor_bid=int(BlockId.PLANKS),
            wall_bid=int(BlockId.PLANKS),
            roof_bid=int(BlockId.PLANKS),
        )

        # 외곽 목책(±8) 및 4방위 3블록 개방 문
        for d in range(-r, r + 1):
            for edge_dx, edge_dz in ((d, -r), (d, r), (-r, d), (r, d)):
                if abs(edge_dx) <= 1 or abs(edge_dz) <= 1:
                    continue
                wx, wz = cx + edge_dx, cz + edge_dz
                is_post = ((edge_dx + edge_dz) % 2 == 0) or (
                    abs(edge_dx) == 2 or abs(edge_dz) == 2
                )
                bid = int(BlockId.WOOD_LOG) if is_post else int(BlockId.PLANKS)
                acc.set_voxel(2, wx, by + 1, wz, bid)

    else:
        # 길가 여관 (11x11 마당 + 북서 아담한 본채 [-4..-2, -4..-2], 4방위 3폭 진입로 상시 개방)
        _stamp_open_building(
            acc, cx, cz, by, -4, -2, -4, -2,
            back_west=True, back_east=False, back_north=True, back_south=False,
            roof_z_range=(-4, -3),
            floor_bid=int(BlockId.PLANKS),
            wall_bid=int(BlockId.PLANKS),
            roof_bid=int(BlockId.PLANKS),
        )

    # 최종 상공 헤드룸(+4 AIR) 보장: 포탈, 여관 리스폰, 모든 NPC, 모든 시설 타일, 중앙 십자 도로
    clear_tiles: set[tuple[int, int]] = set()
    for d in range(-r, r + 1):
        for off in (-1, 0, 1):
            clear_tiles.add((cx + off, cz + d))
            clear_tiles.add((cx + d, cz + off))
    if rec.portal_pos is not None:
        clear_tiles.add((rec.portal_pos[0], rec.portal_pos[2]))
    clear_tiles.add((math.floor(rec.inn_respawn_pos[0]), math.floor(rec.inn_respawn_pos[2])))
    for npc in rec.npcs:
        clear_tiles.add((math.floor(npc.x), math.floor(npc.z)))
    for fac in rec.facilities:
        # start_city 외부 지선 이정표는 별도 지선 고도 기준
        if abs(fac.x - cx) <= r and abs(fac.z - cz) <= r:
            clear_tiles.add((fac.x, fac.z))

    # 포탈 아치 키스톤 위치(0, -2)는 헤드룸 정리에서 보존
    arch_z = cz - 2
    for tx, tz in clear_tiles:
        max_dy = 3 if (rec.kind in ("city", "village") and tz == arch_z and abs(tx - cx) <= 2) else 4
        for dy in range(1, max_dy + 1):
            acc.set_voxel(3, tx, by + dy, tz, int(BlockId.AIR))


def _align_intersecting_roads(
    edges_with_spans: list[tuple[RoadEdge, list[tuple[int, int, bool]]]],
) -> list[tuple[RoadEdge, list[tuple[int, int, bool]]]]:
    """Y자 분기·교차점 및 여관 지선 접속점에서 공유 중심선 셀 고도를 일치시키며 1-Lipschitz 구배를 유지한다."""
    mutable: list[tuple[RoadEdge, list[tuple[int, int, bool]], list[int]]] = [
        (edge, spans, [c[1] for c in edge.centerline])
        for edge, spans in edges_with_spans
    ]

    for _ in range(6):
        max_cl_y: dict[tuple[int, int], int] = {}
        for edge, _, ys in mutable:
            for (x, _, z), y in zip(edge.centerline, ys):
                prev = max_cl_y.get((x, z))
                if prev is None or y > prev:
                    max_cl_y[(x, z)] = y

        changed = False
        for edge, _, ys in mutable:
            n = len(ys)
            if n <= 1:
                continue
            start_y = ys[0]
            edge_changed = False
            # 여관 진입 지선의 도로 접속 종점(to_id == "road_junction")은 주 도로 확정 고도에 맞춤
            if edge.to_id == "road_junction":
                ex, _, ez = edge.centerline[-1]
                target_end = max_cl_y[(ex, ez)]
                lifted_end = min(target_end, start_y + (n - 1), WORLD_HEIGHT - 6)
                if lifted_end > ys[-1]:
                    ys[-1] = lifted_end
                    edge_changed = True
            end_y = ys[-1]
            for m in range(1, n - 1):
                x, _, z = edge.centerline[m]
                target = max_cl_y[(x, z)]
                ub = min(start_y + m, end_y + (n - 1 - m))
                lifted = min(target, ub, WORLD_HEIGHT - 6)
                if lifted > ys[m]:
                    ys[m] = lifted
                    edge_changed = True
            if edge_changed:
                for m in range(1, n):
                    if ys[m] < ys[m - 1] - 1:
                        ys[m] = ys[m - 1] - 1
                for m in range(n - 2, -1, -1):
                    if ys[m] < ys[m + 1] - 1:
                        ys[m] = ys[m + 1] - 1
                changed = True
        if not changed:
            break

    aligned: list[tuple[RoadEdge, list[tuple[int, int, bool]]]] = []
    for edge, spans, ys in mutable:
        orig_ys = [c[1] for c in edge.centerline]
        if ys == orig_ys:
            aligned.append((edge, spans))
            continue

        new_cl = tuple(
            (edge.centerline[m][0], ys[m], edge.centerline[m][2])
            for m in range(len(ys))
        )
        new_bridges: list[BridgeSpan] = []
        for bspan, (s_idx, e_idx, _) in zip(edge.bridges, spans):
            new_cells = tuple(new_cl[m] for m in range(s_idx, e_idx + 1))
            new_min_y = min(c[1] for c in new_cells)
            new_bridges.append(
                BridgeSpan(
                    edge_id=bspan.edge_id,
                    cells=new_cells,
                    min_deck_y=new_min_y,
                    pier_columns=bspan.pier_columns,
                )
            )
        aligned.append(
            (
                RoadEdge(
                    edge_id=edge.edge_id,
                    from_id=edge.from_id,
                    to_id=edge.to_id,
                    centerline=new_cl,
                    bridges=tuple(new_bridges),
                ),
                spans,
            )
        )
    return aligned


@dataclass(slots=True)
class _RoadDeckMaps:
    centerline_y_xz: dict[tuple[int, int], int]
    walkable_xz: set[tuple[int, int]]
    top_deck_xz: dict[tuple[int, int], int]
    bridge_deck_xz: set[tuple[int, int]]
    water_bridge_extra_xz: set[tuple[int, int]]
    curb_deck_xz: dict[tuple[int, int], int]
    interior_water_channel_xz: set[tuple[int, int]]


def _prepare_deck_maps_and_finalize_piers(
    edges_with_spans: list[tuple[RoadEdge, list[tuple[int, int, bool]]]],
    sites: list[_PlacedSite],
    sample_fn,
) -> tuple[list[tuple[RoadEdge, list[tuple[int, int, bool]]]], _RoadDeckMaps]:
    """모든 도로·교량 확정 상판 고도를 계산하고, 모든 교각 상·하단을 실제 상판 및 하상에 정확히 동기화한다."""

    def _in_any_site(wx: int, wz: int) -> bool:
        for s in sites:
            if (
                abs(wx - s.center_x) <= s.footprint_radius
                and abs(wz - s.center_z) <= s.footprint_radius
            ):
                return True
        return False

    # 1) 모든 중심선 셀 및 교량 중심선 셀 수집
    centerline_y_xz: dict[tuple[int, int], int] = {}
    bridge_centerline_xz: set[tuple[int, int]] = set()
    for edge, spans in edges_with_spans:
        cl = edge.centerline
        span_indices: set[int] = set()
        for s_idx, e_idx, _ in spans:
            for m in range(s_idx, e_idx + 1):
                span_indices.add(m)
        for m, (x, deck_y, z) in enumerate(cl):
            if not _in_sanctuary(x, z) and not _in_any_site(x, z):
                prev_y = centerline_y_xz.get((x, z))
                if prev_y is None or deck_y > prev_y:
                    centerline_y_xz[(x, z)] = deck_y
                if m in span_indices:
                    bridge_centerline_xz.add((x, z))

    # 2) 3폭 주행 가능 상판(top_deck_xz), 교량 상판(bridge_deck_xz), 중앙 항로 및 보트 보호 항로 수집
    walkable_xz: set[tuple[int, int]] = set()
    top_deck_xz: dict[tuple[int, int], int] = dict(centerline_y_xz)
    bridge_deck_xz: set[tuple[int, int]] = set()
    interior_water_channel_xz: set[tuple[int, int]] = set()
    water_cleared_xz: set[tuple[int, int]] = set()
    global_protected_channel_xz: set[tuple[int, int]] = set()

    for edge, spans in edges_with_spans:
        cl = edge.centerline
        pts = [(c[0], c[2]) for c in cl]
        span_at: dict[int, tuple[int, int, bool]] = {}
        for span in spans:
            s_idx, e_idx, is_wb = span
            for m in range(s_idx, e_idx + 1):
                span_at[m] = span
            if is_wb and (e_idx - s_idx + 1) >= 4:
                mid = (s_idx + e_idx) // 2
                for m in range(s_idx + 1, e_idx):
                    cx_m, _, cz_m = cl[m]
                    global_protected_channel_xz.add((cx_m, cz_m))
                    px_m, pz_m = _tangent_perp(pts, m)
                    if abs(m - mid) <= 1:
                        for off in (-1, 0, 1):
                            global_protected_channel_xz.add((cx_m + px_m * off, cz_m + pz_m * off))
                    for off in (-2, -1, 0, 1, 2):
                        wx, wz = cx_m + px_m * off, cz_m + pz_m * off
                        if not _in_sanctuary(wx, wz) and not _in_any_site(wx, wz):
                            interior_water_channel_xz.add((wx, wz))

        for m, (x, deck_y, z) in enumerate(cl):
            px, pz = _tangent_perp(pts, m)
            span_info = span_at.get(m)
            for off in (-1, 0, 1):
                wx, wz = x + px * off, z + pz * off
                if _in_sanctuary(wx, wz):
                    continue
                walkable_xz.add((wx, wz))
                if _in_any_site(wx, wz):
                    continue
                if (wx, wz) not in centerline_y_xz:
                    prev_y = top_deck_xz.get((wx, wz))
                    if prev_y is None or deck_y > prev_y:
                        top_deck_xz[(wx, wz)] = deck_y
                if span_info is not None and (
                    off == 0
                    or (wx, wz) not in centerline_y_xz
                    or (wx, wz) in bridge_centerline_xz
                ):
                    bridge_deck_xz.add((wx, wz))
                    if span_info[2]:
                        water_cleared_xz.add((wx, wz))

    # 중앙 항로 XZ에 겹친 비-교량 도로 셀 중 실제 수역(nat_h < SEA_LEVEL)만 교량 상판 승격
    water_bridge_extra_xz: set[tuple[int, int]] = set()
    for wx, wz in interior_water_channel_xz:
        if (wx, wz) in top_deck_xz and (wx, wz) not in bridge_deck_xz:
            _, col_h, _ = sample_fn(wx, wz)
            if col_h < SEA_LEVEL:
                water_bridge_extra_xz.add((wx, wz))
                bridge_deck_xz.add((wx, wz))
                water_cleared_xz.add((wx, wz))

    # 2.5) 2D 4-인접 1-Lipschitz(|dy| <= 1) 완화: 거점 게이트·스폰 지선 상한을 보존하며 전 차선 수직 절벽 제거
    if top_deck_xz:
        max_cap = WORLD_HEIGHT - 6
        ub_xz: dict[tuple[int, int], int] = {cell: max_cap for cell in top_deck_xz}
        for wx, wz in top_deck_xz:
            for nx, nz in ((wx + 1, wz), (wx - 1, wz), (wx, wz + 1), (wx, wz - 1)):
                for s in sites:
                    if (
                        abs(nx - s.center_x) <= s.footprint_radius
                        and abs(nz - s.center_z) <= s.footprint_radius
                        and (abs(nx - s.center_x) <= 1 or abs(nz - s.center_z) <= 1)
                    ):
                        cap_y = min(max_cap, s.base_y + 1)
                        if cap_y < ub_xz[(wx, wz)]:
                            ub_xz[(wx, wz)] = cap_y
                        break
        for edge, _ in edges_with_spans:
            if edge.edge_id == "spur:start_city:spawn" and edge.centerline:
                ex, _, ez = edge.centerline[-1]
                if (ex, ez) in top_deck_xz:
                    cap_y = min(max_cap, top_deck_xz[(ex, ez)])
                    if cap_y < ub_xz[(ex, ez)]:
                        ub_xz[(ex, ez)] = cap_y

        ub_buckets: dict[int, list[tuple[int, int]]] = {}
        min_ub = max_cap
        for cell_xz, uval in ub_xz.items():
            if uval < max_cap:
                ub_buckets.setdefault(uval, []).append(cell_xz)
                if uval < min_ub:
                    min_ub = uval
        cur_u = min_ub
        while cur_u < max_cap:
            layer = ub_buckets.pop(cur_u, None)
            if not layer:
                cur_u += 1
                continue
            nxt_u = cur_u + 1
            nxt_bucket = ub_buckets.setdefault(nxt_u, [])
            for cx_i, cz_i in layer:
                if ub_xz[(cx_i, cz_i)] != cur_u:
                    continue
                for nx, nz in ((cx_i + 1, cz_i), (cx_i - 1, cz_i), (cx_i, cz_i + 1), (cx_i, cz_i - 1)):
                    prev_nu = ub_xz.get((nx, nz))
                    if prev_nu is not None and prev_nu > nxt_u:
                        ub_xz[(nx, nz)] = nxt_u
                        nxt_bucket.append((nx, nz))
            cur_u += 1

        for cell_xz, y_val in list(top_deck_xz.items()):
            cap_y = ub_xz[cell_xz]
            if y_val > cap_y:
                top_deck_xz[cell_xz] = cap_y

        deck_buckets: dict[int, list[tuple[int, int]]] = {}
        max_h = 0
        for cell_xz, y_val in top_deck_xz.items():
            deck_buckets.setdefault(y_val, []).append(cell_xz)
            if y_val > max_h:
                max_h = y_val
        cur_y = max_h
        while cur_y > 1:
            layer = deck_buckets.pop(cur_y, None)
            if not layer:
                cur_y -= 1
                continue
            nxt_y = cur_y - 1
            nxt_bucket = deck_buckets.setdefault(nxt_y, [])
            for cx_i, cz_i in layer:
                if top_deck_xz[(cx_i, cz_i)] != cur_y:
                    continue
                for nx, nz in ((cx_i + 1, cz_i), (cx_i - 1, cz_i), (cx_i, cz_i + 1), (cx_i, cz_i - 1)):
                    ny = top_deck_xz.get((nx, nz))
                    if ny is not None and ny < nxt_y:
                        top_deck_xz[(nx, nz)] = nxt_y
                        nxt_bucket.append((nx, nz))
            cur_y -= 1

        for cell_xz in list(centerline_y_xz.keys()):
            if cell_xz in top_deck_xz:
                centerline_y_xz[cell_xz] = top_deck_xz[cell_xz]

    # 3) 교량 연석(off in {-2, 2}) 확정 고도 및 하부 정리 대상 수집
    curb_deck_xz: dict[tuple[int, int], int] = {}
    for edge, spans in edges_with_spans:
        cl = edge.centerline
        pts = [(c[0], c[2]) for c in cl]
        for s_idx, e_idx, is_wb in spans:
            span_len = e_idx - s_idx + 1
            for m in range(s_idx, e_idx + 1):
                x, deck_y, z = cl[m]
                px, pz = _tangent_perp(pts, m)
                for off in (-2, 2):
                    wx, wz = x + px * off, z + pz * off
                    if _in_sanctuary(wx, wz) or _in_any_site(wx, wz) or (wx, wz) in walkable_xz:
                        continue
                    inner_off = 1 if off > 0 else -1
                    lane_y = top_deck_xz.get(
                        (x + px * inner_off, z + pz * inner_off),
                        top_deck_xz.get((x, z), deck_y),
                    )
                    prev_c = curb_deck_xz.get((wx, wz))
                    if prev_c is None or lane_y > prev_c:
                        curb_deck_xz[(wx, wz)] = lane_y
                    if is_wb and span_len >= 4 and s_idx < m < e_idx:
                        water_cleared_xz.add((wx, wz))

    # 4) 모든 중심선·교량 셀 및 BridgeSpan.pier_columns 상단을 확정 상판(top_deck_xz/curb_deck_xz)에 동기화
    finalized: list[tuple[RoadEdge, list[tuple[int, int, bool]]]] = []
    for edge, spans in edges_with_spans:
        new_cl = tuple(
            (cx_c, top_deck_xz.get((cx_c, cz_c), cy_c), cz_c)
            for cx_c, cy_c, cz_c in edge.centerline
        )
        if not edge.bridges:
            if new_cl == edge.centerline:
                finalized.append((edge, spans))
            else:
                finalized.append(
                    (
                        RoadEdge(
                            edge_id=edge.edge_id,
                            from_id=edge.from_id,
                            to_id=edge.to_id,
                            centerline=new_cl,
                            bridges=edge.bridges,
                        ),
                        spans,
                    )
                )
            continue
        new_bridges: list[BridgeSpan] = []
        for bspan, (s_idx, e_idx, is_wb) in zip(edge.bridges, spans):
            new_cells = tuple(new_cl[m] for m in range(s_idx, e_idx + 1))
            new_min_y = min((c[1] for c in new_cells), default=bspan.min_deck_y)
            new_piers: list[tuple[int, int, int, int]] = []
            seen_pier_xz: set[tuple[int, int]] = set()
            for p_x, _bot_y, _top_y, p_z in bspan.pier_columns:
                if (
                    (p_x, p_z) in seen_pier_xz
                    or _in_sanctuary(p_x, p_z)
                    or _in_any_site(p_x, p_z)
                    or (p_x, p_z) in global_protected_channel_xz
                ):
                    continue
                deck_y = top_deck_xz.get((p_x, p_z))
                if deck_y is None:
                    deck_y = curb_deck_xz.get((p_x, p_z))
                if deck_y is None:
                    continue
                final_top = deck_y - 1
                if final_top < 1 or final_top >= WORLD_HEIGHT:
                    continue
                _, bed_h, _ = sample_fn(p_x, p_z)
                if is_wb or (p_x, p_z) in water_cleared_xz:
                    final_bot = max(1, min(bed_h, SEA_LEVEL, final_top))
                else:
                    final_bot = max(1, min(bed_h, final_top))
                if final_top >= final_bot:
                    seen_pier_xz.add((p_x, p_z))
                    new_piers.append((p_x, final_bot, final_top, p_z))
            new_bridges.append(
                BridgeSpan(
                    edge_id=bspan.edge_id,
                    cells=new_cells,
                    min_deck_y=new_min_y,
                    pier_columns=tuple(new_piers),
                )
            )
        finalized.append(
            (
                RoadEdge(
                    edge_id=edge.edge_id,
                    from_id=edge.from_id,
                    to_id=edge.to_id,
                    centerline=new_cl,
                    bridges=tuple(new_bridges),
                ),
                spans,
            )
        )

    deck_maps = _RoadDeckMaps(
        centerline_y_xz=centerline_y_xz,
        walkable_xz=walkable_xz,
        top_deck_xz=top_deck_xz,
        bridge_deck_xz=bridge_deck_xz,
        water_bridge_extra_xz=water_bridge_extra_xz,
        curb_deck_xz=curb_deck_xz,
        interior_water_channel_xz=interior_water_channel_xz,
    )
    return finalized, deck_maps


def _stamp_roads_and_bridges(
    acc: _OverlayAccumulator,
    edges_with_spans: list[tuple[RoadEdge, list[tuple[int, int, bool]]]],
    settlements: tuple[SettlementRecord, ...],
    deck_maps: _RoadDeckMaps,
    seed: int,
    road_cells_xz: dict[tuple[int, int], str],
    road_step_cells: set[tuple[int, int, int]],
    bridge_protected_cells: set[tuple[int, int, int]],
) -> None:
    def _settlement_at(wx: int, wz: int) -> SettlementRecord | None:
        for s in settlements:
            if (
                abs(wx - s.center_x) <= s.footprint_radius
                and abs(wz - s.center_z) <= s.footprint_radius
            ):
                return s
        return None

    centerline_y_xz = deck_maps.centerline_y_xz
    walkable_xz = deck_maps.walkable_xz
    top_deck_xz = deck_maps.top_deck_xz
    bridge_deck_xz = deck_maps.bridge_deck_xz
    water_bridge_extra_xz = deck_maps.water_bridge_extra_xz
    curb_deck_xz = deck_maps.curb_deck_xz

    # 실제 스탬핑
    for edge, spans in edges_with_spans:
        cl = edge.centerline
        n = len(cl)
        if n == 0:
            continue
        pts = [(c[0], c[2]) for c in cl]

        # 인덱스별 다리 구간 매핑
        span_at: dict[int, tuple[int, int, bool]] = {}
        for span in spans:
            s, e, is_wb = span
            for m in range(s, e + 1):
                span_at[m] = span

        # 1) 도로 및 다리 상판·정지
        for m, (x, deck_y, z) in enumerate(cl):
            px, pz = _tangent_perp(pts, m)
            span_info = span_at.get(m)
            is_bridge = span_info is not None

            for off in (-1, 0, 1):
                wx, wz = x + px * off, z + pz * off
                if _in_sanctuary(wx, wz):
                    continue
                # 거점 내부는 이미 광장/성문으로 정지됨(성벽·울타리에는 road_step_cells 절대 등록 금지)
                inside_rec = _settlement_at(wx, wz)
                if inside_rec is not None:
                    if (
                        abs(wx - inside_rec.center_x) <= 1
                        or abs(wz - inside_rec.center_z) <= 1
                    ) and (wx, wz) not in road_cells_xz:
                        road_cells_xz[(wx, wz)] = "road"
                    continue
                # 측면 오프셋이 다른 중심선 셀 위에 겹치면 중심선 고도/재질을 보존
                if off != 0 and (wx, wz) in centerline_y_xz:
                    continue

                eff_y = top_deck_xz[(wx, wz)]
                road_step_cells.add((wx, eff_y, wz))

                if is_bridge:
                    assert span_info is not None
                    _, _, is_wb = span_info
                    road_cells_xz[(wx, wz)] = "bridge"
                    bridge_protected_cells.add((wx, eff_y, wz))
                    # fill_bid=0: 하부 수면/하상 보존, 상부 절개만 수행
                    acc.set_grade(wx, wz, eff_y, eff_y + 4, 0)
                    acc.set_voxel(1, wx, eff_y, wz, int(BlockId.BRIDGE_PLANK))
                    # 다리 하부 보트 통행 공간 확보 (계층 0: 교각 계층 1보다 낮아 교각을 지우지 않음)
                    if is_wb:
                        for cy in range(SEA_LEVEL + 1, eff_y):
                            acc.set_voxel(0, wx, cy, wz, int(BlockId.AIR))
                else:
                    # 다른 교량 상판과 겹치는 열은 건조 도로로 덮어쓰지 않음 (BRIDGE_PLANK 보존)
                    if (wx, wz) in bridge_deck_xz:
                        if (wx, wz) in water_bridge_extra_xz:
                            road_cells_xz[(wx, wz)] = "bridge"
                            bridge_protected_cells.add((wx, eff_y, wz))
                            acc.set_grade(wx, wz, eff_y, eff_y + 4, 0)
                            acc.set_voxel(1, wx, eff_y, wz, int(BlockId.BRIDGE_PLANK))
                            for cy in range(SEA_LEVEL + 1, eff_y):
                                acc.set_voxel(0, wx, cy, wz, int(BlockId.AIR))
                        continue
                    road_cells_xz[(wx, wz)] = "road"
                    # 모든 비-교량 도로는 항상 성토/지표 접지 보장 (부유 조약돌 도로 0건)
                    acc.set_grade(wx, wz, eff_y, eff_y + 4, int(BlockId.COBBLESTONE))
                    acc.set_surface(wx, wz, eff_y)
                    # 85% 조약돌 / 10% 점판암 / 5% 흙 자연스러운 질감 혼합
                    r_val = hash2f(wx, wz, seed + 5107)
                    if r_val < 0.85:
                        road_bid = int(BlockId.COBBLESTONE)
                    elif r_val < 0.95:
                        road_bid = int(BlockId.SLATE_STONE)
                    else:
                        road_bid = int(BlockId.DIRT)
                    acc.set_voxel(1, wx, eff_y, wz, road_bid)

            # 2) 다리 좌우 연석 및 낮은 난간 (offset in {-2, +2})
            if is_bridge:
                assert span_info is not None
                s_idx, e_idx, is_wb = span_info
                is_post = m == s_idx or m == e_idx or ((m - s_idx) % 4 == 0)
                for off in (-2, 2):
                    wx, wz = x + px * off, z + pz * off
                    if _in_sanctuary(wx, wz) or _settlement_at(wx, wz) is not None:
                        continue
                    # 90도 교차/꺾임 시 주행 차선을 가로막지 않음
                    if (wx, wz) in walkable_xz:
                        continue
                    curb_y = curb_deck_xz[(wx, wz)]
                    acc.set_grade(wx, wz, curb_y, curb_y + 4, 0)
                    if is_wb and (e_idx - s_idx + 1) >= 4 and s_idx < m < e_idx:
                        for cy in range(SEA_LEVEL + 1, curb_y):
                            acc.set_voxel(0, wx, cy, wz, int(BlockId.AIR))
                    acc.set_voxel(1, wx, curb_y, wz, int(BlockId.BRIDGE_PLANK))
                    rail_bid = int(BlockId.WOOD_LOG) if is_post else int(BlockId.PLANKS)
                    acc.set_voxel(2, wx, curb_y + 1, wz, rail_bid)
                    bridge_protected_cells.add((wx, curb_y, wz))
                    bridge_protected_cells.add((wx, curb_y + 1, wz))

    # 3) 바닥 접지 교각 일괄 배치 (계층 1: 하부 AIR 정리 계층 0보다 우선해 모든 교각 연속성 보장)
    for edge, _ in edges_with_spans:
        for bspan in edge.bridges:
            for p_x, bottom_y, top_y, p_z in bspan.pier_columns:
                if _in_sanctuary(p_x, p_z):
                    continue
                for py in range(max(1, bottom_y), min(WORLD_HEIGHT - 1, top_y) + 1):
                    bid = int(BlockId.COBBLESTONE) if py <= SEA_LEVEL else int(BlockId.WOOD_LOG)
                    acc.set_voxel(1, p_x, py, p_z, bid)
                    bridge_protected_cells.add((p_x, py, p_z))

    # 4) 계층 3 (최우선): 모든 주행 도로·교량 상판 최상단(top_deck_xz) 위로 +4 AIR 헤드룸 일괄 정리
    for (wx, wz), eff_y in top_deck_xz.items():
        for dy in range(1, 5):
            acc.set_voxel(3, wx, eff_y + dy, wz, int(BlockId.AIR))


# ---------------------------------------------------------------------------
# 계획 생성 파이프라인 및 LRU-32 시드 캐시
# ---------------------------------------------------------------------------


def _compute_settlement_plan(seed: int, generator: WorldGenerator) -> SettlementPlan:
    col_cache: dict[tuple[int, int], tuple[BiomeId, int, bool]] = {}

    def sample(wx: int, wz: int) -> tuple[BiomeId, int, bool]:
        key = (wx, wz)
        val = col_cache.get(key)
        if val is None:
            val = generator.sample_column(wx, wz)
            col_cache[key] = val
        return val

    lm_by_chunk = _build_landmark_index(seed, chunk_radius=18)

    # 1) Ring 0: 시작 도시 (dist in [22, 30])
    placed_towns: list[_PlacedSite] = []
    seen_biomes: set[BiomeId] = set()
    start_city = _place_start_city(seed, sample, lm_by_chunk)
    placed_towns.append(start_city)
    seen_biomes.add(start_city.biome)

    # 2) Ring 1: 마을 2개 (dist in [92, 130], 180도 대칭 섹터)
    base_angle = hash2f(seed, 7, 9007) * (2.0 * math.pi)
    r1_radii = (96, 112, 124)
    for idx in range(2):
        sec_ang = base_angle + idx * math.pi
        v_site = _place_ring_settlement(
            settlement_id=f"village_{idx + 1}",
            kind="village",
            footprint_r=_VILLAGE_FOOTPRINT_R,
            safe_r=_VILLAGE_SAFE_R,
            radii=r1_radii,
            r_min=92.0,
            r_max=130.0,
            sector_center_rad=sec_ang,
            sector_half_rad=math.radians(65.0),
            angle_steps=6,
            seed=seed + idx * 17,
            sample_fn=sample,
            lm_by_chunk=lm_by_chunk,
            placed=placed_towns,
            seen_biomes=seen_biomes,
        )
        placed_towns.append(v_site)
        seen_biomes.add(v_site.biome)

    # 3) Ring 2: 변경 도시 1개 + 마을 2개 (dist in [175, 235], 3x120도 교차 섹터)
    r2_angles = [base_angle + math.radians(60.0 + k * 120.0) for k in range(3)]
    # 시작 도시에서 가장 먼 섹터를 변경 도시(city_1)에 배정해 City<->City >= 150 확보
    r2_angles.sort(
        key=lambda ang: math.hypot(
            math.cos(ang) * 205.0 - start_city.center_x,
            math.sin(ang) * 205.0 - start_city.center_z,
        ),
        reverse=True,
    )
    r2_radii = (184, 208, 228)
    r2_specs: tuple[tuple[str, SettlementKind, int, float, float], ...] = (
        ("city_1", "city", _CITY_FOOTPRINT_R, _CITY_SAFE_R, r2_angles[0]),
        ("village_3", "village", _VILLAGE_FOOTPRINT_R, _VILLAGE_SAFE_R, r2_angles[1]),
        ("village_4", "village", _VILLAGE_FOOTPRINT_R, _VILLAGE_SAFE_R, r2_angles[2]),
    )
    for idx, (sid, skind, fr, sr, sec_ang) in enumerate(r2_specs):
        site = _place_ring_settlement(
            settlement_id=sid,
            kind=skind,
            footprint_r=fr,
            safe_r=sr,
            radii=r2_radii,
            r_min=175.0,
            r_max=235.0,
            sector_center_rad=sec_ang,
            sector_half_rad=math.radians(50.0),
            angle_steps=6,
            seed=seed + 100 + idx * 29,
            sample_fn=sample,
            lm_by_chunk=lm_by_chunk,
            placed=placed_towns,
            seen_biomes=seen_biomes,
        )
        placed_towns.append(site)
        seen_biomes.add(site.biome)

    # 4) MST + 순환선 주 도로망 A* 탐색 및 1-Lipschitz 구배/교량 생성
    topology = _build_road_topology(placed_towns)
    reused_coarse: set[tuple[int, int]] = set()
    main_edges_with_spans: list[tuple[RoadEdge, list[tuple[int, int, bool]]]] = []

    for u, v in topology:
        site_u = placed_towns[u]
        site_v = placed_towns[v]
        gx0, gz0, _, _, ap0, node0 = _choose_clear_gate(
            site_u, float(site_v.center_x), float(site_v.center_z), placed_towns, lm_by_chunk, step=6
        )
        gx1, gz1, _, _, ap1, node1 = _choose_clear_gate(
            site_v, float(site_u.center_x), float(site_u.center_z), placed_towns, lm_by_chunk, step=6
        )

        coarse = _astar_coarse_route(
            node0,
            node1,
            step=6,
            sample_fn=sample,
            lm_by_chunk=lm_by_chunk,
            reused_coarse=reused_coarse,
            blocked_sites=placed_towns,
        )
        for pt in coarse:
            reused_coarse.add((int(round(pt[0] / 6.0)) * 6, int(round(pt[1] / 6.0)) * 6))

        waypoints = [(gx0, gz0), ap0] + coarse + [ap1, (gx1, gz1)]
        pts_4 = _upsample_4conn(waypoints)
        edge_id = f"road:{site_u.settlement_id}:{site_v.settlement_id}"
        edge, spans = _grade_and_bridge(
            edge_id,
            site_u.settlement_id,
            site_v.settlement_id,
            pts_4,
            site_u.base_y,
            site_v.base_y,
            sample,
        )
        main_edges_with_spans.append((edge, spans))

    # 5) 시작 도시 -> 스폰 보호 구역 가장자리 진입 도로 지선 (dist <= 12m, 건조 강둑 완전 접지 보장)
    sgx, sgz, sox, soz = _settlement_gate_facing(start_city, 0.0, 0.0)
    if sgz <= -10:
        base_tx = int(clamp(sgx, -6, 6))
        base_tz = SPAWN_SANCTUARY_MIN_Z - 1  # -6 (스폰 보호 구역 z=-5 직전 건조 강둑 우선)
        step_dx, step_dz = 0, 1
        dx_order = sorted(range(-10, 11), key=lambda x: (abs(x - base_tx), abs(x)))
        cand_targets = [
            (cx_t, cz_t)
            for cz_t in (
                SPAWN_SANCTUARY_MIN_Z - 1,
                SPAWN_SANCTUARY_MIN_Z - 2,
                SPAWN_SANCTUARY_MIN_Z - 3,
            )
            for cx_t in dx_order
            if not _in_sanctuary(cx_t, cz_t)
            and not _in_site_box(cx_t, cz_t, start_city, 1)
            and math.hypot(cx_t, cz_t) <= 11.8
        ]
    elif sgz >= 12:
        base_tx = int(clamp(sgx, -4, 4))
        base_tz = SPAWN_SANCTUARY_MAX_Z + 1  # 18
        step_dx, step_dz = 0, -1
        dx_order = sorted(range(-6, 7), key=lambda x: (abs(x - base_tx), abs(x)))
        cand_targets = [
            (cx_t, cz_t)
            for cz_t in (
                SPAWN_SANCTUARY_MAX_Z + 1,
                SPAWN_SANCTUARY_MAX_Z + 2,
                SPAWN_SANCTUARY_MAX_Z + 3,
            )
            for cx_t in dx_order
            if not _in_sanctuary(cx_t, cz_t)
            and not _in_site_box(cx_t, cz_t, start_city, 1)
        ]
    elif sox >= 0:
        base_tx = SPAWN_SANCTUARY_MIN_X - 1  # -13
        base_tz = int(clamp(sgz, -4, 4))
        step_dx, step_dz = 1, 0
        dz_order = sorted(range(-5, 6), key=lambda z: (abs(z - base_tz), abs(z)))
        cand_targets = [
            (cx_t, cz_t)
            for cx_t in (
                SPAWN_SANCTUARY_MIN_X - 1,
                SPAWN_SANCTUARY_MIN_X - 2,
                SPAWN_SANCTUARY_MIN_X - 3,
            )
            for cz_t in dz_order
            if not _in_sanctuary(cx_t, cz_t)
            and not _in_site_box(cx_t, cz_t, start_city, 1)
        ]
    else:
        base_tx = SPAWN_SANCTUARY_MAX_X + 1  # 19
        base_tz = int(clamp(sgz, -4, 4))
        step_dx, step_dz = -1, 0
        dz_order = sorted(range(-5, 6), key=lambda z: (abs(z - base_tz), abs(z)))
        cand_targets = [
            (cx_t, cz_t)
            for cx_t in (
                SPAWN_SANCTUARY_MAX_X + 1,
                SPAWN_SANCTUARY_MAX_X + 2,
                SPAWN_SANCTUARY_MAX_X + 3,
            )
            for cz_t in dz_order
            if not _in_sanctuary(cx_t, cz_t)
            and not _in_site_box(cx_t, cz_t, start_city, 1)
        ]

    def _eval_spawn_landing(cx_t: int, cz_t: int, sdx: int, sdz: int) -> tuple[bool, bool, int]:
        """종점 (cx_t, cz_t)에서 스폰 보호 구역 경계까지 물·절벽 없이 보행 가능한지 평가한다."""
        _, h0, riv0 = sample(cx_t, cz_t)
        if h0 < SEA_LEVEL:
            return False, False, h0
        clean = not riv0
        prev_h = h0
        next_h = h0
        px_i, pz_i = cx_t, cz_t
        for step_k in range(1, 6):
            px_i += sdx
            pz_i += sdz
            _, hk, rivk = sample(px_i, pz_i)
            if hk < SEA_LEVEL or abs(hk - prev_h) > 1:
                return False, False, hk
            if step_k == 1:
                next_h = hk
            if rivk:
                clean = False
            prev_h = hk
            if _in_sanctuary(px_i, pz_i):
                break
        # 종점 목표 고도(>= SEA_LEVEL+1)와 스폰 측 인접 지면 단차 <= 1 확인
        goal_y = max(SEA_LEVEL + 1, min(WORLD_HEIGHT - 8, next_h))
        if abs(goal_y - next_h) > 1:
            return False, False, next_h
        return clean, True, next_h

    tx, tz = base_tx, base_tz
    landing_bank_h: int | None = None
    picked_dry = False
    for require_clean in (True, False):
        for cx_t, cz_t in cand_targets:
            is_clean, is_walkable, bank_h = _eval_spawn_landing(cx_t, cz_t, step_dx, step_dz)
            if is_walkable and (is_clean or not require_clean):
                tx, tz = cx_t, cz_t
                landing_bank_h = bank_h
                picked_dry = True
                break
        if picked_dry:
            break
    if not picked_dry:
        # 2차 폴백: 보호 구역 북측 직전(z=-6) 전체 범위 확장 탐색
        for cx_t in sorted(range(SPAWN_SANCTUARY_MIN_X, SPAWN_SANCTUARY_MAX_X + 1), key=lambda x: abs(x - sgx)):
            cz_t = SPAWN_SANCTUARY_MIN_Z - 1
            if _in_site_box(cx_t, cz_t, start_city, 1) or math.hypot(cx_t, cz_t) > 12.0:
                continue
            _, is_walkable, bank_h = _eval_spawn_landing(cx_t, cz_t, 0, 1)
            if is_walkable:
                tx, tz = cx_t, cz_t
                landing_bank_h = bank_h
                picked_dry = True
                break
    if not picked_dry:
        for cx_t, cz_t in cand_targets:
            _, h_t, _ = sample(cx_t, cz_t)
            if h_t >= SEA_LEVEL:
                tx, tz = cx_t, cz_t
                landing_bank_h = h_t
                picked_dry = True
                break

    # 성문에서 2~3블록 직진 진출 후 횡이동하여 성벽과 3폭 도로 간섭 원천 차단
    if soz > 0:
        turn_z = min(tz, sgz + 3)
        spur_wps = [(sgx, sgz), (sgx, turn_z), (tx, turn_z), (tx, tz)]
    elif soz < 0:
        turn_z = max(tz, sgz - 3)
        spur_wps = [(sgx, sgz), (sgx, turn_z), (tx, turn_z), (tx, tz)]
    elif sox > 0:
        turn_x = min(tx, sgx + 3)
        spur_wps = [(sgx, sgz), (turn_x, sgz), (turn_x, tz), (tx, tz)]
    else:
        turn_x = max(tx, sgx - 3)
        spur_wps = [(sgx, sgz), (turn_x, sgz), (turn_x, tz), (tx, tz)]

    spur_pts = _upsample_4conn(spur_wps)
    _, target_nat_h, _ = sample(tx, tz)
    goal_end_h = target_nat_h
    if landing_bank_h is not None and landing_bank_h >= SEA_LEVEL:
        goal_end_h = int(clamp(target_nat_h, max(SEA_LEVEL + 1, landing_bank_h - 1), landing_bank_h + 1))
    max_spur_step = max(1, len(spur_pts) - 1)
    spur_end_y = max(
        SEA_LEVEL + 1,
        min(
            WORLD_HEIGHT - 8,
            max(start_city.base_y - max_spur_step, min(start_city.base_y + max_spur_step, goal_end_h)),
        ),
    )
    start_spur, start_spur_spans = _grade_and_bridge(
        "spur:start_city:spawn",
        "start_city",
        "spawn_approach",
        spur_pts,
        start_city.base_y,
        spur_end_y,
        sample,
        allow_wet_end=False,
    )

    # 주 도로 + 시작 지선을 먼저 고도 정렬하여 여관 배치 시 최종 주 도로 고도 반영
    n_main = len(main_edges_with_spans)
    pre_aligned = _align_intersecting_roads(
        main_edges_with_spans + [(start_spur, start_spur_spans)]
    )
    aligned_main_roads = [edge for edge, _ in pre_aligned[:n_main]]

    # 6) 길가 여관 2~4개 배치 및 도로 지선 연결 (문 외측 직진 진출로 여관 부지 재진입 방지)
    placed_inns = _place_roadside_inns(seed, aligned_main_roads, placed_towns, sample, lm_by_chunk)
    inn_edges_with_spans: list[tuple[RoadEdge, list[tuple[int, int, bool]]]] = []
    for inn_site, (rx, ry, rz) in placed_inns:
        igx, igz, iox, ioz = _settlement_gate_facing(inn_site, float(rx), float(rz))
        axis_gap = abs(rx - igx) if iox != 0 else abs(rz - igz)
        step_out = min(2, max(1, axis_gap))
        exit_pt = (igx + iox * step_out, igz + ioz * step_out)
        inn_spur_pts = _upsample_4conn([(igx, igz), exit_pt, (rx, rz)])
        inn_spur, inn_spur_spans = _grade_and_bridge(
            f"spur:{inn_site.settlement_id}:road",
            inn_site.settlement_id,
            "road_junction",
            inn_spur_pts,
            inn_site.base_y,
            ry,
            sample,
        )
        inn_edges_with_spans.append((inn_spur, inn_spur_spans))

    # 전체 도로·지선 최종 고도 정렬 + 확정 상판 고도 계산 및 교각 상·하단 최종 동기화
    all_sites: list[_PlacedSite] = list(placed_towns) + [s for s, _ in placed_inns]
    all_edges_with_spans = _align_intersecting_roads(pre_aligned + inn_edges_with_spans)
    all_edges_with_spans, deck_maps = _prepare_deck_maps_and_finalize_piers(
        all_edges_with_spans, all_sites, sample
    )
    main_roads = [edge for edge, _ in all_edges_with_spans[:n_main]]
    spurs = [edge for edge, _ in all_edges_with_spans[n_main:]]
    final_start_spur = spurs[0]

    # 시작 도시 진입 지선 끝자락 환영 이정표 (모든 도로·연석 외부에 배치해 Layer 3 헤드룸 침범 원천 차단)
    def _in_any_placed_site(wx: int, wz: int) -> bool:
        for s in all_sites:
            if (
                abs(wx - s.center_x) <= s.footprint_radius
                and abs(wz - s.center_z) <= s.footprint_radius
            ):
                return True
        return False

    sign_candidates = [
        (tx + dx, tz + dz)
        for dz in (0, -1, 1, -2, 2)
        for dx in (2, -2, 3, -3, 1, -1, 4, -4, 0)
    ]
    sign_x, sign_z = tx, tz
    sign_on_road = True
    # 1순위: 도로·연석·보호구역·거점 외부 건조 지형
    for sx_c, sz_c in sign_candidates:
        if (
            not _in_sanctuary(sx_c, sz_c)
            and not _in_any_placed_site(sx_c, sz_c)
            and (sx_c, sz_c) not in deck_maps.walkable_xz
            and (sx_c, sz_c) not in deck_maps.curb_deck_xz
            and math.hypot(sx_c, sz_c) <= 14.5
        ):
            _, sh_c, _ = sample(sx_c, sz_c)
            if sh_c >= SEA_LEVEL:
                sign_x, sign_z = sx_c, sz_c
                sign_on_road = False
                break
    # 2순위: 도로·연석·보호구역·거점 외부(성토 접지 가능)
    if sign_on_road:
        for sx_c, sz_c in sign_candidates:
            if (
                not _in_sanctuary(sx_c, sz_c)
                and not _in_any_placed_site(sx_c, sz_c)
                and (sx_c, sz_c) not in deck_maps.walkable_xz
                and (sx_c, sz_c) not in deck_maps.curb_deck_xz
            ):
                sign_x, sign_z = sx_c, sz_c
                sign_on_road = False
                break

    if sign_on_road:
        sign_y = deck_maps.top_deck_xz.get(
            (sign_x, sign_z),
            final_start_spur.centerline[-1][1] if final_start_spur.centerline else start_city.base_y,
        )
    else:
        spur_end_aligned = (
            final_start_spur.centerline[-1][1] if final_start_spur.centerline else start_city.base_y
        )
        _, sh_sign, _ = sample(sign_x, sign_z)
        sign_y = max(SEA_LEVEL + 1, min(WORLD_HEIGHT - 8, max(sh_sign, spur_end_aligned)))

    start_welcome_sign = SettlementFacility(
        facility_id="start_city:signpost_approach",
        settlement_id="start_city",
        kind="signpost",
        x=sign_x,
        y=sign_y + 1,
        z=sign_z,
        yaw=0.0,
    )

    # 7) 결정론적 고유 한국어 거점 명칭 부여 및 SettlementRecord 조립
    used_names: set[str] = set()
    records: list[SettlementRecord] = []
    village_slot = 0
    for idx, site in enumerate(placed_towns):
        if site.settlement_id == "start_city":
            name = _pick_unique_name(_START_CITY_NAMES, seed, 0, 7001, used_names)
            rec = _build_settlement_record(site, name, extra_facilities=(start_welcome_sign,))
        elif site.kind == "city":
            biome_pool = _FRONTIER_CITY_NAMES_BY_BIOME.get(site.biome, _FRONTIER_CITY_FALLBACK_NAMES)
            name = _pick_unique_name(
                biome_pool, seed, idx, 7103, used_names, _FRONTIER_CITY_FALLBACK_NAMES
            )
            rec = _build_settlement_record(site, name)
        else:
            name = _pick_unique_name(_VILLAGE_NAMES, seed, village_slot, 7207, used_names)
            village_slot += 1
            rec = _build_settlement_record(site, name)
        records.append(rec)

    for inn_idx, (inn_site, _) in enumerate(placed_inns):
        name = _pick_unique_name(_INN_NAMES, seed, inn_idx, 7309, used_names)
        records.append(_build_settlement_record(inn_site, name))

    settlements_tuple = tuple(records)

    # 8) 4계층 청크 오버레이 베이킹
    acc = _OverlayAccumulator()
    road_cells_xz: dict[tuple[int, int], str] = {}
    road_step_cells: set[tuple[int, int, int]] = set()
    bridge_protected_cells: set[tuple[int, int, int]] = set()

    for rec in settlements_tuple:
        _stamp_settlement(acc, rec, road_step_cells)

    _stamp_roads_and_bridges(
        acc,
        all_edges_with_spans,
        settlements_tuple,
        deck_maps,
        seed,
        road_cells_xz,
        road_step_cells,
        bridge_protected_cells,
    )

    # 시작 도시 환영 이정표 바닥 포장 및 상공 정리 (도로 외부 배치 시 전용 기초 스탬프)
    if not sign_on_road and not _in_sanctuary(sign_x, sign_z):
        acc.set_grade(sign_x, sign_z, sign_y, sign_y + 4, int(BlockId.COBBLESTONE))
        acc.set_surface(sign_x, sign_z, sign_y)
        acc.set_voxel(1, sign_x, sign_y, sign_z, int(BlockId.COBBLESTONE))
        for dy in range(1, 5):
            acc.set_voxel(3, sign_x, sign_y + dy, sign_z, int(BlockId.AIR))

    facility_protected_cells: set[tuple[int, int, int]] = set()
    if not _in_sanctuary(sign_x, sign_z):
        for py_sign in range(max(1, sign_y), min(WORLD_HEIGHT, sign_y + 3)):
            facility_protected_cells.add((sign_x, py_sign, sign_z))

    affected_chunks = acc.freeze()

    all_bridges: list[BridgeSpan] = []
    for edge in main_roads:
        all_bridges.extend(edge.bridges)
    for spur in spurs:
        all_bridges.extend(spur.bridges)

    return SettlementPlan(
        seed=seed,
        settlements=settlements_tuple,
        roads=tuple(main_roads),
        spurs=tuple(spurs),
        bridges=tuple(all_bridges),
        affected_chunks=affected_chunks,
        road_cells_xz=road_cells_xz,
        road_step_cells=frozenset(road_step_cells),
        bridge_protected_cells=frozenset(bridge_protected_cells),
        facility_protected_cells=frozenset(facility_protected_cells),
    )


_PLAN_CACHE: OrderedDict[int, SettlementPlan] = OrderedDict()


def build_settlement_plan(seed: int, generator: WorldGenerator) -> SettlementPlan:
    """시드 기반 거점·도로·다리·안전지대 공간 계획을 생성(또는 LRU-32 캐시에서 반환)한다."""
    from voxel_frontier.world.generator import WorldGenerator as _RealWorldGenerator

    seed_int = int(seed)
    use_cache = (
        type(generator) is _RealWorldGenerator
        and getattr(generator, "seed", None) == seed_int
    )
    if use_cache:
        cached = _PLAN_CACHE.get(seed_int)
        if cached is not None:
            _PLAN_CACHE.move_to_end(seed_int)
            return cached

    plan = _compute_settlement_plan(seed_int, generator)
    if use_cache:
        _PLAN_CACHE[seed_int] = plan
        while len(_PLAN_CACHE) > _MAX_CACHED_PLANS:
            _PLAN_CACHE.popitem(last=False)
    return plan
