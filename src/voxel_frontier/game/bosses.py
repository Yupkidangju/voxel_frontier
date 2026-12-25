"""몬스터 스폰, 노을/습격/새벽 퇴각, 보스 AI·투사체 3D 조준 및 증표 제단 가호 모듈.

Spec: spec.md §9.3, §10, §13, PROJECT.md §3 #5, #13, §5.5
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from voxel_frontier.core.events import EventKind, GameEvent, make_event
from voxel_frontier.core.math_utils import normalize_2d
from voxel_frontier.core.types import BiomeId, DayPhase, Vec3
from voxel_frontier.data.catalog import ENEMIES, EnemyDef, ITEMS, SKILLS, STRUCTURES, tr
from voxel_frontier.game.combat import (
    COMBO_HIT_STOP,
    COMBO_KNOCKBACK,
    COMBO_MULTS,
    COMBO_WINDOW,
    HEAVY_ATTACK_MULT,
    HEAVY_STAMINA_COST,
    HIT_INV_DURATION,
    compute_damage,
    in_melee_arc,
)
from voxel_frontier.game.day_night import compute_raid_composition
from voxel_frontier.game.defense import (
    DESTRUCTIBLE_DEFENSE_TYPES,
    find_blocking_defense_structure,
    prune_proj_ignore_cells,
    try_raider_attack_structure,
)
from voxel_frontier.game.entities import MonsterEntity, ProjectileEntity
from voxel_frontier.game.lifestyle import apply_timed_buff
from voxel_frontier.world.physics import default_solid_query, move_and_collide, raycast_voxel

if TYPE_CHECKING:
    from voxel_frontier.game.simulation import BossStatus, SimulationEngine


GRAVITY: float = 24.0
MAX_AMBIENT_MOBS: int = 12
PICKUP_RADIUS: float = 2.1
MAGNET_RADIUS: float = 4.2
MAGNET_SPEED: float = 7.5

# 카탈로그에서 동적으로 보스 집합·제단 매핑을 파생 (하드코딩 방지)
BOSS_IDS: frozenset[str] = frozenset(eid for eid, edef in ENEMIES.items() if edef.is_boss)

_BOSS_TOTEM_MAP: dict[str, str] = {
    idef.summon_boss: idef.item_id
    for idef in ITEMS.values()
    if idef.summon_boss is not None and idef.summon_boss in BOSS_IDS
}

PEDESTAL_SPECS: tuple[tuple[str, str, str, str], ...] = tuple(
    (
        bid,
        ENEMIES[bid].biome.value if ENEMIES[bid].biome is not None else "",
        _BOSS_TOTEM_MAP.get(bid, ""),
        ped_id,
    )
    for bid in sorted(BOSS_IDS)
    if (ped_id := f"{bid.split('_', 1)[0]}_pedestal") in STRUCTURES
)

PEDESTAL_BOSS_MAP: dict[str, str] = {ped_id: bid for bid, _, _, ped_id in PEDESTAL_SPECS}

PEDESTAL_AURAS: dict[str, dict[str, float]] = {
    "forest_pedestal": {"max_hp_bonus": 20.0},
    "mountain_pedestal": {"defense_bonus": 6.0},
    "crystal_pedestal": {"attack_bonus": 6.0},
}
CHAMPION_BONUS: dict[str, float] = {
    "max_hp_bonus": 15.0,
    "defense_bonus": 4.0,
    "attack_bonus": 4.0,
}


def aim_velocity_3d(src: Vec3, dst: Vec3, speed: float, spread_yaw: float = 0.0) -> Vec3:
    """출발점에서 목표점 중심까지 3차원 방향을 유지하며 수평 확산각을 적용한 속도 벡터를 반환한다."""
    dx = dst.x - src.x
    dy = dst.y - src.y
    dz = dst.z - src.z
    if spread_yaw != 0.0:
        cos_a = math.cos(spread_yaw)
        sin_a = math.sin(spread_yaw)
        rx = dx * cos_a + dz * sin_a
        rz = -dx * sin_a + dz * cos_a
        dx, dz = rx, rz
    ln = max(1e-5, math.hypot(dx, dy, dz))
    return Vec3(dx / ln * speed, dy / ln * speed, dz / ln * speed)


def seed_initial_mobs(sim: SimulationEngine) -> None:
    """초기 스폰 주변에 친숙한 초원 슬라임을 배치한다."""
    for _ in range(3):
        angle = sim.rng.uniform(0.0, math.tau)
        dist = sim.rng.uniform(11.0, 17.0)
        mx = int(round(math.cos(angle) * dist))
        mz = int(round(math.sin(angle) * dist))
        spawn_monster(sim, "slime", mx, mz, is_raider=False)


def spawn_monster(
    sim: SimulationEngine,
    enemy_id: str,
    wx: int,
    wz: int,
    is_raider: bool,
) -> MonsterEntity | None:
    """지형 실제 지표면 높이(수목 제외)에 수중 여부를 검증한 뒤 일반 몬스터를 스폰한다."""
    edef = ENEMIES.get(enemy_id)
    if edef is None or edef.is_boss:
        return None
    sy = sim.world.get_terrain_surface_y(wx, wz)
    if sim.world.is_water(wx, sy, wz):
        return None
    sim._mob_seq += 1
    mob = MonsterEntity(
        entity_id=f"mob_{sim._mob_seq}",
        enemy_id=enemy_id,
        pos=Vec3(wx + 0.5, float(sy) + 0.05, wz + 0.5),
        hp=float(edef.max_hp),
        max_hp=float(edef.max_hp),
        is_raider=is_raider,
    )
    sim.monsters.append(mob)
    return mob


def grant_dawn_flawless_bonus(sim: SimulationEngine, events: list[GameEvent]) -> None:
    """무피격으로 야간 습격을 버틴 경우 경험치와 보급품(인벤 만석 시 드랍)을 지급한다."""
    sim.grant_xp(60, events)
    ration_left = sim.inventory.add_item("ration", 1)
    if ration_left > 0:
        sim.spawn_drop("ration", ration_left, sim.player.pos.copy())
    bonus_ore = "iron_ingot" if sim.clock.day_number <= 1 else "crystal_shard"
    ore_left = sim.inventory.add_item(bonus_ore, 1)
    if ore_left > 0:
        sim.spawn_drop(bonus_ore, ore_left, sim.player.pos.copy())
    events.append(make_event(EventKind.TOAST, text=tr("toast.flawless_raid")))


def handle_day_cycle_events(
    sim: SimulationEngine,
    raid_trigger: bool,
    dawn_trigger: bool,
    was_raid_active: bool,
    was_raid_spawned: bool,
    pre_raid_damage: float,
    events: list[GameEvent],
) -> None:
    """노을 경고, 야간 습격 스폰, 새벽 습격자 퇴각 및 생존/무피격 보상을 처리한다."""
    p = sim.player
    if sim.clock.phase == DayPhase.DUSK and not sim.clock.dusk_warned_today:
        sim.clock.dusk_warned_today = True
        events.append(make_event(EventKind.DUSK_WARNING, day=sim.clock.day_number))

    if raid_trigger:
        wave = compute_raid_composition(sim.clock.day_number)
        anchor = (
            p.respawn_anchor
            if math.hypot(p.respawn_anchor.x - p.pos.x, p.respawn_anchor.z - p.pos.z) < 28.0
            else p.pos
        )
        for enemy_id in wave:
            ang = sim.rng.uniform(0.0, math.tau)
            dist = sim.rng.uniform(14.0, 21.0)
            sx = int(round(anchor.x + math.cos(ang) * dist))
            sz = int(round(anchor.z + math.sin(ang) * dist))
            spawn_monster(sim, enemy_id, sx, sz, is_raider=True)
        events.append(make_event(EventKind.RAID_START, day=sim.clock.day_number, count=len(wave)))
        events.append(make_event(EventKind.TOAST, text=tr("toast.raid_start", day=sim.clock.day_number, count=len(wave))))

    if dawn_trigger:
        # 새벽이 오면 보스를 제외한 모든 습격 몬스터를 퇴각시킨다
        sim.monsters = [m for m in sim.monsters if not m.is_raider or m.enemy_id in BOSS_IDS]
        if was_raid_active or was_raid_spawned:
            p.raids_survived += 1
            if pre_raid_damage == 0.0:
                grant_dawn_flawless_bonus(sim, events)


def update_ambient_spawns(sim: SimulationEngine, dt: float) -> None:
    """카탈로그의 EnemyDef.biome 데이터를 기반으로 주변 몬스터를 스폰한다."""
    sim._mob_spawn_timer -= dt
    if sim._mob_spawn_timer > 0.0:
        return
    is_night = sim.clock.phase == DayPhase.NIGHT
    sim._mob_spawn_timer = 7.5 if is_night else 11.0
    cap = MAX_AMBIENT_MOBS + (4 if is_night else 0)
    if len(sim.monsters) >= cap:
        return
    p = sim.player
    ang = sim.rng.uniform(0.0, math.tau)
    dist = sim.rng.uniform(16.0, 26.0)
    wx = int(round(p.pos.x + math.cos(ang) * dist))
    wz = int(round(p.pos.z + math.sin(ang) * dist))
    biome = sim.world.get_biome(wx, wz)

    if is_night and biome == BiomeId.MEADOW_RIVER:
        eid = "goblin"
    else:
        candidates = [
            enemy_id
            for enemy_id, edef in ENEMIES.items()
            if not edef.is_boss and edef.biome == biome
        ]
        eid = sim.rng.choice(candidates) if candidates else "slime"
    spawn_monster(sim, eid, wx, wz, is_raider=False)


def update_monsters(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """일반·습격·보스 몬스터 AI, 구조물 파괴, 3D 원거리 사격 및 이동을 갱신한다."""
    p = sim.player
    blocked = sim._blocked_structure_cells()
    is_solid = default_solid_query(sim.world, blocked)

    for mob in list(sim.monsters):
        edef = ENEMIES[mob.enemy_id]
        mob.hurt_flash = max(0.0, mob.hurt_flash - dt)
        mob.slow_timer = max(0.0, mob.slow_timer - dt)
        mob.attack_cooldown = max(0.0, mob.attack_cooldown - dt)
        mob.ai_timer -= dt

        dist_p = math.hypot(p.pos.x - mob.pos.x, p.pos.z - mob.pos.z)
        if not (dist_p <= 52.0) and not mob.is_raider and not edef.is_boss:
            sim.monsters.remove(mob)
            continue

        if edef.is_boss:
            update_boss_ai(sim, mob, edef, dt, dist_p, events)

        spd_mult = 0.42 if mob.slow_timer > 0.0 else 1.0
        blocking_struct = None
        if mob.hurt_flash > 0.0:
            mob.vel.x *= max(0.0, 1.0 - 6.0 * dt)
            mob.vel.z *= max(0.0, 1.0 - 6.0 * dt)
        elif dist_p <= edef.aggro_range or mob.is_raider or edef.is_boss:
            nx, nz = normalize_2d(p.pos.x - mob.pos.x, p.pos.z - mob.pos.z)
            mob.facing_x, mob.facing_z = nx, nz
            if mob.is_raider and not edef.is_boss:
                blocking_struct = find_blocking_defense_structure(sim, mob, nx, nz, edef.attack_range)
            if blocking_struct is not None:
                mob.vel.x = 0.0
                mob.vel.z = 0.0
                try_raider_attack_structure(sim, mob, edef, blocking_struct, blocked, events)
            else:
                if dist_p > (edef.attack_range * 0.85):
                    mob.vel.x = nx * edef.move_speed * spd_mult
                    mob.vel.z = nz * edef.move_speed * spd_mult
                else:
                    mob.vel.x = 0.0
                    mob.vel.z = 0.0
                if dist_p <= edef.attack_range and mob.attack_cooldown <= 0.0:
                    mob.attack_cooldown = edef.attack_cooldown
                    if edef.is_ranged:
                        src = Vec3(mob.pos.x, mob.pos.y + 0.9, mob.pos.z)
                        dst = Vec3(p.pos.x, p.pos.y + 0.9, p.pos.z)
                        sim._proj_seq += 1
                        sim.projectiles.append(
                            ProjectileEntity(
                                proj_id=f"e_{sim._proj_seq}",
                                owner="enemy",
                                pos=src,
                                vel=aim_velocity_3d(src, dst, 11.0),
                                damage=edef.atk,
                                ttl=1.5,
                                color_hex="#F43F5E",
                            )
                        )
                    elif abs(p.pos.y - mob.pos.y) <= 1.8:
                        sim._damage_player(edef.atk, events)
        else:
            if mob.ai_timer <= 0.0:
                mob.ai_timer = sim.rng.uniform(2.0, 4.5)
                ang = sim.rng.uniform(0.0, math.tau)
                if sim.rng.random() < 0.55:
                    mob.wander_x = math.cos(ang) * edef.move_speed * 0.4
                    mob.wander_z = math.sin(ang) * edef.move_speed * 0.4
                else:
                    mob.wander_x, mob.wander_z = 0.0, 0.0
            mob.vel.x = mob.wander_x
            mob.vel.z = mob.wander_z

        # 습격자는 닫힌 문·목재/석재 성벽을 뛰어넘지 않고 공격으로 돌파한다
        if mob.hurt_flash <= 0.0 and blocking_struct is None and (abs(mob.vel.x) > 0.2 or abs(mob.vel.z) > 0.2):
            fx = math.floor(mob.pos.x + (mob.facing_x * 0.7))
            fz = math.floor(mob.pos.z + (mob.facing_z * 0.7))
            fy = math.floor(mob.pos.y + 0.2)
            st_ahead = sim.structures.get((fx, fy, fz))
            is_defense_wall = (
                mob.is_raider
                and st_ahead is not None
                and st_ahead.structure_type in DESTRUCTIBLE_DEFENSE_TYPES
                and not (st_ahead.structure_type == "wood_door" and st_ahead.is_open)
            )
            if not is_defense_wall and is_solid(fx, fy, fz) and not is_solid(fx, fy + 1, fz) and mob.vel.y == 0.0:
                mob.vel.y = 7.4

        mob.vel.y = max(-24.0, mob.vel.y - GRAVITY * dt)
        move_and_collide(mob.pos, mob.vel, dt, 0.36, edef.size[1], is_solid)


def use_summon_item(sim: SimulationEngine, boss_id: str, events: list[GameEvent]) -> None:
    """보스 소환 아이템을 소비해 보스를 소환한다(이미 활성 보스가 있으면 차단)."""
    if any(m.enemy_id in BOSS_IDS for m in sim.monsters):
        events.append(make_event(EventKind.TOAST, text=tr("toast.boss_already_active")))
        return
    if not sim.inventory.consume_slot("hotbar", sim.player.active_hotbar, 1):
        return
    summon_boss(sim, boss_id, events)


def summon_boss(sim: SimulationEngine, boss_id: str, events: list[GameEvent]) -> MonsterEntity | None:
    """보스를 실제 지형 높이에 소환하고 고유 바이옴 소환 시 공명 보너스를 부여한다."""
    edef = ENEMIES.get(boss_id)
    if edef is None or not edef.is_boss:
        return None
    p = sim.player
    bx = int(round(p.pos.x + p.facing_x * 12.0))
    bz = int(round(p.pos.z + p.facing_z * 12.0))
    sy = sim.world.get_terrain_surface_y(bx, bz)
    sim._mob_seq += 1
    boss = MonsterEntity(
        entity_id=f"boss_{sim._mob_seq}",
        enemy_id=boss_id,
        pos=Vec3(bx + 0.5, float(sy) + 0.1, bz + 0.5),
        hp=float(edef.max_hp),
        max_hp=float(edef.max_hp),
        boss_phase=1,
        boss_skill_timer=4.5,
    )
    sim.monsters.append(boss)
    bname = tr(edef.name_key)
    player_biome = sim.world.get_biome(int(math.floor(p.pos.x)), int(math.floor(p.pos.z)))
    native_biome = edef.biome is not None and player_biome == edef.biome

    toast_text = tr("toast.boss_spawn", name=bname)
    if native_biome:
        p.buff_attack_mult, p.buff_attack_timer = apply_timed_buff(
            p.buff_attack_mult, p.buff_attack_timer, 1.10, 20.0
        )
        sim.grant_xp(50, events)
        left = sim.inventory.add_item("crystal_shard", 1)
        if left > 0:
            sim.spawn_drop("crystal_shard", left, p.pos.copy())
        toast_text = f"{toast_text} (고유 바이옴 공명: 공격력 +10%, +50 XP, 수정 파편 +1!)"

    events.append(make_event(EventKind.BOSS_SPAWN, enemy_id=boss_id, pos=boss.pos.to_list(), native_biome=native_biome))
    events.append(make_event(EventKind.TOAST, text=toast_text))
    return boss


def update_boss_ai(
    sim: SimulationEngine,
    mob: MonsterEntity,
    edef: EnemyDef,
    dt: float,
    dist_p: float,
    events: list[GameEvent],
) -> None:
    """보스 2페이즈 전환과 3D 조준 탄막/광역기 패턴을 갱신한다."""
    p = sim.player
    if mob.boss_phase == 1 and mob.hp <= mob.max_hp * 0.5:
        mob.boss_phase = 2
        mob.boss_skill_timer = 1.5
        events.append(make_event(EventKind.BOSS_AOE, enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=5.0))
        events.append(make_event(EventKind.TOAST, text=tr("toast.boss_phase2", name=tr(edef.name_key))))

    mob.boss_skill_timer -= dt
    if mob.boss_skill_timer > 0.0:
        return

    mob.boss_skill_timer = 4.2 if mob.boss_phase == 2 else 6.2
    player_center = Vec3(p.pos.x, p.pos.y + 0.9, p.pos.z)
    if mob.enemy_id == "forest_guardian":
        events.append(make_event(EventKind.BOSS_AOE, enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=4.5))
        if dist_p <= 4.5:
            sim._damage_player(edef.atk * 1.25, events)
        if mob.boss_phase == 2 and len(sim.monsters) < 16:
            for offset_x in (-3, 3):
                spawn_monster(sim, "goblin" if offset_x > 0 else "slime", int(mob.pos.x) + offset_x, int(mob.pos.z), is_raider=True)
    elif mob.enemy_id == "mountain_golem_boss":
        events.append(make_event(EventKind.BOSS_AOE, enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=4.2))
        if dist_p <= 4.2:
            sim._damage_player(edef.atk * 1.3, events)
        if mob.boss_phase == 2:
            src = Vec3(mob.pos.x, mob.pos.y + 1.4, mob.pos.z)
            for delta in (-0.38, 0.0, 0.38):
                sim._proj_seq += 1
                sim.projectiles.append(
                    ProjectileEntity(
                        proj_id=f"b_{sim._proj_seq}",
                        owner="enemy",
                        pos=src.copy(),
                        vel=aim_velocity_3d(src, player_center, 12.0, spread_yaw=delta),
                        damage=int(edef.atk * 0.85),
                        ttl=2.0,
                        color_hex="#94A3B8",
                    )
                )
    elif mob.enemy_id == "crystal_lord":
        src = Vec3(mob.pos.x, mob.pos.y + 1.6, mob.pos.z)
        spread = (-0.5, -0.25, 0.0, 0.25, 0.5) if mob.boss_phase == 2 else (-0.25, 0.0, 0.25)
        for delta in spread:
            sim._proj_seq += 1
            sim.projectiles.append(
                ProjectileEntity(
                    proj_id=f"b_{sim._proj_seq}",
                    owner="enemy",
                    pos=src.copy(),
                    vel=aim_velocity_3d(src, player_center, 13.5, spread_yaw=delta),
                    damage=int(edef.atk * 0.9),
                    ttl=2.2,
                    color_hex="#A78BFA",
                )
            )
        events.append(make_event(EventKind.BOSS_AOE, enemy_id=mob.enemy_id, pos=mob.pos.to_list(), radius=3.5))
        if mob.boss_phase == 2 and len(sim.monsters) < 16:
            spawn_monster(sim, "crystal_wisp", int(mob.pos.x) + 4, int(mob.pos.z), is_raider=True)


def active_boss(sim: SimulationEngine, max_dist: float = 60.0) -> MonsterEntity | None:
    """플레이어 반경 max_dist 내 활성 보스를 반환한다(없거나 비유한·음수·비수치 거리면 None)."""
    if isinstance(max_dist, bool) or not isinstance(max_dist, (int, float)):
        return None
    try:
        limit = float(max_dist)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(limit) or limit < 0.0:
        return None
    p = sim.player.pos
    for mob in sim.monsters:
        if mob.enemy_id in BOSS_IDS:
            try:
                dist = math.hypot(mob.pos.x - p.x, mob.pos.z - p.z)
            except (TypeError, ValueError, OverflowError):
                continue
            if dist <= limit:
                return mob
    return None


def _placed_pedestal_types(sim: SimulationEngine) -> set[str]:
    return {
        st.structure_type
        for st in sim.structures.values()
        if st.structure_type in PEDESTAL_BOSS_MAP
    }


def on_pedestal_placed(
    sim: SimulationEngine,
    structure_type: str,
    prev_placed_count: int,
    events: list[GameEvent],
) -> None:
    """증표 제단 배치 시 TROPHY_PLACED 이벤트와 챔피언 완성 토스트를 발행한다."""
    boss_id = PEDESTAL_BOSS_MAP.get(structure_type)
    if boss_id is None:
        return
    placed_count = len(_placed_pedestal_types(sim))
    events.append(
        make_event(
            EventKind.TROPHY_PLACED,
            pedestal_id=structure_type,
            boss_id=boss_id,
            placed_count=placed_count,
        )
    )
    events.append(
        make_event(
            EventKind.TOAST,
            text=tr("toast.trophy_placed", name=tr(STRUCTURES[structure_type].name_key), count=placed_count),
        )
    )
    if placed_count == len(PEDESTAL_BOSS_MAP) and prev_placed_count < len(PEDESTAL_BOSS_MAP):
        events.append(make_event(EventKind.TOAST, text=tr("toast.trophy_champion")))


def trophy_buff_summary(sim: SimulationEngine) -> dict[str, float]:
    """배치된 증표 제단에 따른 파생 가호 보너스를 계산한다(원본 스탯 미변조)."""
    placed = _placed_pedestal_types(sim)
    summary: dict[str, float] = {
        "max_hp_bonus": 0.0,
        "defense_bonus": 0.0,
        "attack_bonus": 0.0,
        "champion": 0.0,
    }
    for ped_id in placed:
        for key, val in PEDESTAL_AURAS.get(ped_id, {}).items():
            summary[key] += val
    if PEDESTAL_BOSS_MAP and len(placed) >= len(PEDESTAL_BOSS_MAP):
        summary["champion"] = 1.0
        for key, val in CHAMPION_BONUS.items():
            summary[key] += val
    return summary


def boss_progress(sim: SimulationEngine, status_cls: type[Any]) -> list[BossStatus]:
    """카탈로그 기반 보스 토벌 및 제단 배치 진행도를 반환한다."""
    placed = _placed_pedestal_types(sim)
    defeated = set(sim.player.defeated_bosses)
    return [
        status_cls(
            boss_id=bid,
            biome_id=biome_id,
            totem_item_id=totem_id,
            pedestal_item_id=ped_id,
            defeated=(bid in defeated),
            pedestal_placed=(ped_id in placed),
        )
        for bid, biome_id, totem_id, ped_id in PEDESTAL_SPECS
    ]


def kill_monster(sim: SimulationEngine, mob: MonsterEntity, events: list[GameEvent]) -> None:
    """몬스터 처치 보상 드랍, 경험치 및 보스 토벌 상태를 갱신한다."""
    if mob in sim.monsters:
        sim.monsters.remove(mob)
    edef = ENEMIES[mob.enemy_id]
    for drop_id, drop_qty, prob in edef.drops:
        if sim.rng.random() <= prob:
            sim.spawn_drop(drop_id, drop_qty, mob.pos.copy())
    sim.grant_xp(edef.xp_reward, events)
    if edef.is_boss:
        bname = tr(edef.name_key)
        events.append(make_event(EventKind.BOSS_DEFEATED, enemy_id=edef.enemy_id, pos=mob.pos.to_list()))
        events.append(make_event(EventKind.TOAST, text=tr("toast.boss_defeated", name=bname)))
        if edef.enemy_id not in sim.player.defeated_bosses:
            sim.player.defeated_bosses.append(edef.enemy_id)
        if not (BOSS_IDS - set(sim.player.defeated_bosses)):
            events.append(make_event(EventKind.TOAST, text=tr("toast.all_bosses_cleared")))


def perform_attack(sim: SimulationEngine, is_heavy: bool, events: list[GameEvent]) -> None:
    """근접 콤보 부채꼴 또는 원거리 투사체 공격을 수행한다."""
    p = sim.player
    if p.attack_cooldown > 0.0:
        return
    weapon_atk, kind, speed, rng_dist, stam_cost = sim.effective_weapon()
    req_stam = HEAVY_STAMINA_COST if is_heavy else stam_cost
    if req_stam > 0.0 and p.stamina < req_stam:
        events.append(make_event(EventKind.TOAST, text=tr("toast.no_stamina")))
        return
    p.stamina = max(0.0, p.stamina - req_stam)
    p.out_of_combat_timer = 0.0
    step = p.combo_step
    combo_mult, atk_mult = COMBO_MULTS[step], (HEAVY_ATTACK_MULT if is_heavy else 1.0)
    p.attack_cooldown = speed * (1.28 if is_heavy else 1.0)
    p.combo_step, p.combo_timer = (step + 1) % 3, COMBO_WINDOW
    events.append(make_event(EventKind.ATTACK_SWING, weapon_kind=kind, combo_step=step, is_heavy=is_heavy))

    atk_buff = p.buff_attack_mult if p.buff_attack_timer > 0.0 else 1.0
    if kind in ("weapon_bow", "weapon_staff"):
        raw_dmg = float(p.base_attack + weapon_atk) * combo_mult * atk_mult * atk_buff
        spd = 20.0 if kind == "weapon_bow" else 14.0
        sim._proj_seq += 1
        sim.projectiles.append(
            ProjectileEntity(
                proj_id=f"p_{sim._proj_seq}",
                owner="player",
                pos=Vec3(p.pos.x + p.facing_x * 0.7, p.pos.y + 1.15, p.pos.z + p.facing_z * 0.7),
                vel=Vec3(p.facing_x * spd, 0.0, p.facing_z * spd),
                damage=max(1, round(raw_dmg)),
                ttl=rng_dist / spd,
                splash_radius=0.0 if kind == "weapon_bow" else 1.6,
                color_hex="#FDE047" if kind == "weapon_bow" else "#A78BFA",
                raw_damage=raw_dmg,
                apply_defense=True,
            )
        )
        return

    arc_deg = 140.0 if kind == "weapon_axe" else 120.0
    hit_stop = COMBO_HIT_STOP[step]
    knock = COMBO_KNOCKBACK[step] * (1.25 if is_heavy else 1.0)
    for mob in list(sim.monsters):
        if abs(mob.pos.y - p.pos.y) > 2.2:
            continue
        if in_melee_arc(p.pos.x, p.pos.z, p.facing_x, p.facing_z, mob.pos.x, mob.pos.z, rng_dist, arc_deg):
            dmg = compute_damage(
                p.base_attack, weapon_atk, ENEMIES[mob.enemy_id].defense,
                combo_mult=combo_mult, attack_type_mult=atk_mult, buff_mult=atk_buff,
            )
            damage_monster(sim, mob, dmg, knock, p.pos.x, p.pos.z, hit_stop, step == 2 or is_heavy, events)


def cast_skill(sim: SimulationEngine, skill_id: str, events: list[GameEvent]) -> None:
    """전투 스킬을 발동한다(vital_surge는 독립 공격/이동 버프 타이머 갱신)."""
    sdef = SKILLS[skill_id]
    p = sim.player
    if p.skill_cooldowns.get(skill_id, 0.0) > 0.0:
        events.append(make_event(EventKind.TOAST, text=tr("toast.skill_cd")))
        return
    if p.stamina < sdef.stamina_cost:
        events.append(make_event(EventKind.TOAST, text=tr("toast.no_stamina")))
        return
    p.stamina -= sdef.stamina_cost
    p.skill_cooldowns[skill_id] = sdef.cooldown
    p.out_of_combat_timer = 0.0
    events.append(make_event(EventKind.SKILL_CAST, skill_id=skill_id, pos=p.pos.to_list(), radius=sdef.radius))

    if skill_id == "vital_surge":
        max_hp = sim.effective_max_hp()
        p.hp = min(max_hp, p.hp + max_hp * sdef.heal_ratio)
        p.buff_attack_mult, p.buff_attack_timer = apply_timed_buff(
            p.buff_attack_mult, p.buff_attack_timer, sdef.buff_mult, sdef.buff_duration
        )
        p.buff_speed_mult, p.buff_speed_timer = apply_timed_buff(
            p.buff_speed_mult, p.buff_speed_timer, sdef.buff_mult, sdef.buff_duration
        )
        return

    weapon_atk = sim.effective_weapon()[0]
    atk_buff = p.buff_attack_mult if p.buff_attack_timer > 0.0 else 1.0
    for mob in list(sim.monsters):
        if math.hypot(mob.pos.x - p.pos.x, mob.pos.z - p.pos.z) <= sdef.radius and abs(mob.pos.y - p.pos.y) <= 2.6:
            dmg = compute_damage(
                p.base_attack, weapon_atk, ENEMIES[mob.enemy_id].defense,
                combo_mult=1.0, attack_type_mult=sdef.damage_mult, buff_mult=atk_buff,
            )
            damage_monster(sim, mob, dmg, sdef.knockback, p.pos.x, p.pos.z, 0.055, True, events)


def damage_monster(
    sim: SimulationEngine,
    mob: MonsterEntity,
    dmg: int,
    knock: float,
    src_x: float,
    src_z: float,
    hit_stop: float,
    is_crit: bool,
    events: list[GameEvent],
) -> None:
    """몬스터에 피해·넉백을 적용하고 처치 시 kill_monster를 호출한다."""
    mob.hp -= dmg
    mob.hurt_flash = 0.12
    kx, kz = normalize_2d(mob.pos.x - src_x, mob.pos.z - src_z)
    mob.vel.x, mob.vel.z, mob.vel.y = kx * knock, kz * knock, max(mob.vel.y, 2.2)
    events.append(make_event(EventKind.HIT, pos=mob.pos.to_list(), damage=dmg, is_crit=is_crit, hit_stop=hit_stop, is_enemy=True))
    if mob.hp <= 0.0:
        kill_monster(sim, mob, events)


def damage_player(sim: SimulationEngine, raw_atk: float, events: list[GameEvent]) -> None:
    """방어력을 경감해 플레이어에게 피해를 주고 습격 중이면 피격량을 누적한다."""
    p = sim.player
    if p.dash_inv_timer > 0.0 or p.hit_inv_timer > 0.0:
        return
    dmg = compute_damage(raw_atk, 0.0, sim.effective_armor_defense())
    p.hp = max(0.0, p.hp - dmg)
    p.hit_inv_timer = HIT_INV_DURATION
    p.out_of_combat_timer = 0.0
    if sim.clock.raid_active:
        sim.clock.raid_damage_taken += dmg
    events.append(make_event(EventKind.PLAYER_HURT, damage=dmg, pos=p.pos.to_list()))


def update_projectiles(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """플레이어·포탑·적 투사체의 이동과 충돌·스플래시 피해를 갱신한다."""
    prune_proj_ignore_cells(sim)
    p = sim.player
    blocked = sim._blocked_structure_cells()
    ignore_map = getattr(sim, "_proj_ignore_cells", None)
    has_ignore_map = isinstance(ignore_map, dict)
    for proj in list(sim.projectiles):
        proj.ttl -= dt
        prev_pos = proj.pos.copy()
        move_x = proj.vel.x * dt
        move_y = proj.vel.y * dt
        move_z = proj.vel.z * dt
        proj.pos.x += move_x
        proj.pos.y += move_y
        proj.pos.z += move_z

        proj_key = id(proj)
        ignore_cell: tuple[int, int, int] | None = None
        if has_ignore_map and proj.owner == "turret":
            entry = ignore_map.get(proj_key)
            if entry is not None:
                if isinstance(entry, tuple) and len(entry) == 2 and entry[0] is proj:
                    ignore_cell = entry[1]
                else:
                    ignore_map.pop(proj_key, None)
        check_blocked = blocked - {ignore_cell} if (ignore_cell is not None and ignore_cell in blocked) else blocked

        cell = (math.floor(proj.pos.x), math.floor(proj.pos.y), math.floor(proj.pos.z))
        move_dist = math.hypot(move_x, move_y, move_z)
        hit = proj.ttl <= 0.0 or sim.world.is_solid(*cell) or cell in check_blocked
        if not hit and move_dist > 1e-6:
            # 대각선 모서리 벽을 한 틱에 통과하는 터널링 방지
            ray_hit = raycast_voxel(
                prev_pos,
                Vec3(move_x, move_y, move_z),
                move_dist,
                sim.world,
                include_non_solid=False,
                extra_targets=check_blocked,
            )
            if ray_hit is not None:
                hit = True
        if not hit and proj.owner in ("player", "turret"):
            for mob in list(sim.monsters):
                if math.hypot(mob.pos.x - proj.pos.x, mob.pos.z - proj.pos.z) < 0.85 and abs((mob.pos.y + 0.6) - proj.pos.y) < 1.35:
                    targets = (
                        [m2 for m2 in list(sim.monsters) if math.hypot(m2.pos.x - proj.pos.x, m2.pos.z - proj.pos.z) <= proj.splash_radius]
                        if proj.splash_radius > 0.0 else [mob]
                    )
                    knock = 3.0 if proj.splash_radius > 0.0 else 2.2
                    hstop = 0.025 if proj.splash_radius > 0.0 else 0.02
                    for tgt in targets:
                        raw = proj.raw_damage if proj.raw_damage is not None else proj.damage
                        dmg = compute_damage(raw, 0.0, ENEMIES[tgt.enemy_id].defense) if proj.apply_defense else proj.damage
                        damage_monster(sim, tgt, dmg, knock, proj.pos.x, proj.pos.z, hstop, False, events)
                    hit = True
                    break
        elif not hit and proj.owner == "enemy":
            if math.hypot(p.pos.x - proj.pos.x, p.pos.z - proj.pos.z) < 0.72 and abs((p.pos.y + 0.9) - proj.pos.y) < 1.2:
                damage_player(sim, proj.damage, events)
                hit = True

        if hit:
            if has_ignore_map:
                ignore_map.pop(proj_key, None)
            if proj in sim.projectiles:
                sim.projectiles.remove(proj)
        elif ignore_cell is not None and (
            cell[0] != ignore_cell[0] or cell[2] != ignore_cell[2] or proj.pos.y < ignore_cell[1]
        ):
            # 발사한 포탑 칸의 수평 범위 또는 하단을 벗어나면 예외 해제
            ignore_map.pop(proj_key, None)


def update_drops(sim: SimulationEngine, dt: float, events: list[GameEvent]) -> None:
    """지면 드랍 아이템의 수명·자석 끌림·자동 획득을 갱신한다."""
    p = sim.player
    for drop in list(sim.drops):
        drop.ttl -= dt
        drop.bob_phase += dt * 3.0
        if drop.ttl <= 0.0:
            sim.drops.remove(drop)
            continue
        dx, dy, dz = p.pos.x - drop.pos.x, (p.pos.y + 0.7) - drop.pos.y, p.pos.z - drop.pos.z
        dist = math.hypot(dx, dy, dz)
        if dist <= PICKUP_RADIUS:
            left = sim.inventory.add_item(drop.item_id, drop.quantity)
            if left < drop.quantity:
                events.append(make_event(EventKind.PICKUP, item_id=drop.item_id, qty=drop.quantity - left))
            if left <= 0:
                sim.drops.remove(drop)
            else:
                drop.quantity = left
        elif dist <= MAGNET_RADIUS and dist > 0.05:
            drop.pos.x += dx / dist * MAGNET_SPEED * dt
            drop.pos.y += dy / dist * MAGNET_SPEED * dt
            drop.pos.z += dz / dist * MAGNET_SPEED * dt

