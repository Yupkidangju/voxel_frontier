"""바이옴, 개척 마일스톤 및 시작 핫바 카탈로그.

Spec: docs/design/v0.8.0_expansion_spec.md §2.1
Invariant: 본 모듈은 ursina / panda3d / numpy 를 import 하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass

from voxel_frontier.core.types import BiomeId


@dataclass(frozen=True, slots=True)
class BiomeDef:
    biome_id: BiomeId
    name_key: str
    ground_color: str


@dataclass(frozen=True, slots=True)
class MilestoneDef:
    """개척 마일스톤 순수 데이터 정의."""

    milestone_id: str
    title_key: str
    hint_key: str
    metric: str
    target: int
    xp_reward: int
    bonus_item: str | None = None
    bonus_qty: int = 0


BIOMES: dict[BiomeId, BiomeDef] = {
    BiomeId.MEADOW_RIVER: BiomeDef(BiomeId.MEADOW_RIVER, "biome.meadow_river", "#60B24C"),
    BiomeId.FOREST: BiomeDef(BiomeId.FOREST, "biome.forest", "#3B7A3E"),
    BiomeId.ROCK_SNOW_MOUNTAIN: BiomeDef(BiomeId.ROCK_SNOW_MOUNTAIN, "biome.rock_snow_mountain", "#94A3B8"),
    BiomeId.ANCIENT_CRYSTAL: BiomeDef(BiomeId.ANCIENT_CRYSTAL, "biome.ancient_crystal", "#6D5CE7"),
}


MILESTONES: tuple[MilestoneDef, ...] = (
    MilestoneDef("first_timber", "milestone.first_timber.title", "milestone.first_timber.hint", "wood_gathered", 5, 40, "torch", 4),
    MilestoneDef("base_camp", "milestone.base_camp.title", "milestone.base_camp.hint", "base_stations_placed", 1, 60, "berry", 6),
    MilestoneDef("metal_age", "milestone.metal_age.title", "milestone.metal_age.hint", "metal_smelted", 3, 90, "coal", 6),
    MilestoneDef("homestead", "milestone.homestead.title", "milestone.homestead.hint", "lifestyle_actions", 2, 100, "wheat_seed", 4),
    MilestoneDef("night_watch", "milestone.night_watch.title", "milestone.night_watch.hint", "raids_survived", 1, 120, "hp_potion", 2),
    MilestoneDef("ruin_seeker", "milestone.ruin_seeker.title", "milestone.ruin_seeker.hint", "landmarks_discovered", 1, 140, "ration", 2),
    MilestoneDef("wayfarer", "milestone.wayfarer.title", "milestone.wayfarer.hint", "waypoints_placed", 2, 160, "power_elixir", 1),
    MilestoneDef("frontier_champion", "milestone.frontier_champion.title", "milestone.frontier_champion.hint", "bosses_defeated", 3, 350, "crystal_shard", 10),
)

MILESTONE_MAP: dict[str, MilestoneDef] = {m.milestone_id: m for m in MILESTONES}


STARTER_HOTBAR: list[tuple[str, int]] = [
    ("wood_sword", 1),
    ("wood_pickaxe", 1),
    ("wood_axe", 1),
    ("torch", 4),
    ("berry", 6),
    ("planks", 12),
    ("campfire", 1),
]
