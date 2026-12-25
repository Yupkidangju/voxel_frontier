"""Milestone G2(F4~F8) 헤드리스 운동학·탄도학·탈것·낚시·영속성 단위 테스트."""

from __future__ import annotations

import ast
import json
import math
from pathlib import Path
import re
import time

import pytest

from voxel_frontier.core.events import EventKind
from voxel_frontier.core.types import (
    BlockId,
    CURRENT_SCHEMA_VERSION,
    InputState,
    ItemStack,
    PhysicsCue,
    StructureInstance,
    Vec3,
    WorldMeta,
)
from voxel_frontier.data.catalog import ENEMIES, STRUCTURES, get_mob_physics
from voxel_frontier.game import bosses, defense, lifestyle, persistence, transport
from voxel_frontier.game.entities import (
    CropState,
    DropEntity,
    FishingState,
    GravestoneEntity,
    MonsterEntity,
    PlayerState,
    ProjectileEntity,
    VehicleEntity,
)
from voxel_frontier.game.simulation import (
    MAX_PHYSICS_CUES_PER_TICK,
    PLAYER_HEIGHT,
    SimulationEngine,
)
from voxel_frontier.world.chunk import WATER_SURFACE_OFFSET
from voxel_frontier.world.physics import sample_water_wave


_REPO_ROOT = Path(__file__).resolve().parent.parent
_GAME_DIR = _REPO_ROOT / "src" / "voxel_frontier" / "game"


def _make_sim(seed: int = 4242) -> SimulationEngine:
    meta = WorldMeta(CURRENT_SCHEMA_VERSION, f"g2_{seed}", "G2 테스트", seed, "2026-01-01", "2026-01-01")
    sim = SimulationEngine(meta)
    sim.monsters.clear()
    sim.projectiles.clear()
    sim.drops.clear()
    sim.structures.clear()
    sim.vehicles.clear()
    sim.crops.clear()
    sim.consume_physics_cues()
    return sim


def _prepare_flat_arena(
    sim: SimulationEngine,
    cx: int = 0,
    cz: int = 0,
    radius: int = 8,
    floor_y: int = 16,
    floor_block: BlockId = BlockId.STONE,
) -> int:
    """테스트용 평탄 지형(floor_y 고체 바닥, 위쪽 6칸 공기)을 조성한다."""
    for dz in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            wx, wz = cx + dx, cz + dz
            sim.world.set_block(wx, floor_y - 1, wz, BlockId.STONE)
            sim.world.set_block(wx, floor_y, wz, floor_block)
            for y in range(floor_y + 1, floor_y + 8):
                sim.world.set_block(wx, y, wz, BlockId.AIR)
    return floor_y + 1


def _place_player_on_arena(sim: SimulationEngine, x: float, y: float, z: float) -> None:
    sim.player.pos = Vec3(x, y, z)
    sim.player.vel = Vec3(0.0, 0.0, 0.0)
    sim.player.on_ground = True
    sim.player.was_on_ground = True
    sim.player.in_water = False
    sim.player.impulse_x = 0.0
    sim.player.impulse_z = 0.0
    sim._move_vel_x = 0.0
    sim._move_vel_z = 0.0
    sim.consume_physics_cues()


# ---------------------------------------------------------------------------
# 1. 엔티티 일시적 필드 기본값 및 PhysicsCue 큐 계약 (§5.5)
# ---------------------------------------------------------------------------


def test_entity_transient_kinematic_defaults_and_isolation() -> None:
    """모든 엔티티의 신규 일시적 물리 필드가 유한 기본값을 가지며 가변 필드가 공유되지 않는다."""
    p = PlayerState(pos=Vec3(0.5, 17.0, 0.5))
    assert p.impulse_x == 0.0 and p.impulse_z == 0.0
    assert p.jump_buffer_timer == 0.0
    assert p.was_on_ground is True
    assert p.air_time == 0.0
    assert p.last_land_speed == 0.0
    assert p.land_impact == 0.0
    assert p.swim_submersion == 0.0
    assert p.step_distance == 0.0

    m = MonsterEntity("m1", "slime", Vec3(1.0, 17.0, 1.0))
    assert m.kb_vel_x == 0.0 and m.kb_vel_z == 0.0
    assert m.hover_offset == 0.0 and m.hop_timer == 0.0
    assert m.attack_windup == 0.0 and m.telegraph_timer == 0.0 and m.telegraph_radius == 0.0

    pr = ProjectileEntity("p1", "player", Vec3(0.0, 1.0, 0.0), Vec3(1.0, 0.0, 0.0), 10, 1.0)
    assert pr.prev_pos is None and pr.gravity == 0.0 and pr.drag == 0.0 and pr.age == 0.0 and pr.kind == "bolt"

    d1 = DropEntity("d1", "wood_log", 1, Vec3(0.0, 1.0, 0.0))
    d2 = DropEntity("d2", "wood_log", 1, Vec3(1.0, 1.0, 0.0))
    d1.vel.y = 5.0
    assert d2.vel.y == 0.0
    assert d1.on_ground is False and d1.in_water is False and d1.bounce_count == 0

    v = VehicleEntity("v1", "minecart", Vec3(0.5, 17.1, 0.5))
    assert v.vel_x == 0.0 and v.vel_z == 0.0
    assert v.pitch_deg == 0.0 and v.roll_deg == 0.0 and v.bob_offset == 0.0 and v.speed == 0.0
    assert set(v.to_dict().keys()) == {"vehicle_id", "kind", "pos", "yaw"}

    fs = FishingState()
    assert fs.cast_origin is None and fs.cast_target is None and fs.cast_progress == 1.0
    assert fs.bobber_dip == 0.0 and fs.bobber_vel_y == 0.0 and fs.line_tension == 0.0
    fs.active = True
    fs.phase = "bite"
    fs.cast_progress = 0.4
    fs.line_tension = 0.9
    fs.reset()
    assert fs.active is False and fs.phase == "idle" and fs.cast_progress == 1.0 and fs.line_tension == 0.0

    assert CURRENT_SCHEMA_VERSION == 3
    assert len(EventKind) == 34


def test_physics_cue_queue_fifo_cap_64_and_sanitization() -> None:
    """PhysicsCue 큐는 FIFO·64개 상한을 지키고 비유한·bool 입력을 안전 차단/정제한다."""
    sim = _make_sim()
    # 비유한/극단/bool 좌표는 조용히 거부
    sim.emit_physics_cue(PhysicsCue(kind="land", pos=Vec3(float("nan"), 1.0, 0.0)))
    sim.emit_physics_cue(PhysicsCue(kind="land", pos=Vec3(float("inf"), 1.0, 0.0)))
    sim.emit_physics_cue(PhysicsCue(kind="land", pos=Vec3(1e9, 1.0, 0.0)))
    sim.emit_physics_cue(PhysicsCue(kind="land", pos=Vec3(True, 1.0, 0.0)))  # type: ignore[arg-type]
    sim.emit_physics_cue(PhysicsCue(kind="", pos=Vec3(0.0, 1.0, 0.0)))
    assert sim.consume_physics_cues() == []

    # 정상 좌표 + 비유한 부가 필드는 유한 기본값으로 정제
    sim.emit_physics_cue(
        PhysicsCue(
            kind="footstep",
            pos=Vec3(1.0, 2.0, 3.0),
            normal=Vec3(float("nan"), float("inf"), 0.0),
            vel=Vec3(float("inf"), -1e9, float("nan")),
            intensity=float("nan"),
            radius=float("inf"),
        )
    )
    cues = sim.consume_physics_cues()
    assert len(cues) == 1
    assert cues[0].normal == Vec3(0.0, 1.0, 0.0)
    assert math.isfinite(cues[0].vel.x) and math.isfinite(cues[0].vel.y) and math.isfinite(cues[0].vel.z)
    assert 0.0 <= cues[0].intensity <= 5.0 and 0.0 <= cues[0].radius <= 64.0
    assert sim.consume_physics_cues() == []

    # 100개 적재 시 MAX_PHYSICS_CUES_PER_TICK(64) 상한 유지
    for i in range(100):
        sim.emit_physics_cue(PhysicsCue(kind="footstep", pos=Vec3(float(i), 1.0, 0.0)))
    capped = sim.consume_physics_cues()
    assert len(capped) == MAX_PHYSICS_CUES_PER_TICK == 64
    assert capped[0].pos.x == 0.0 and capped[-1].pos.x == 63.0


# ---------------------------------------------------------------------------
# 2. F4: 플레이어 운동학·마찰 감속·계단 스텝업·점프 버퍼·수중 부력
# ---------------------------------------------------------------------------


def test_player_single_tick_speed_and_exact_2x_buff_ratio() -> None:
    """단일 틱 지상 속도(6.0±5%)와 dt=0.01 2.0x 이동 버프 비율 계약이 정확히 유지된다."""
    sim = _make_sim()
    ground_y = _prepare_flat_arena(sim)
    _place_player_on_arena(sim, 0.5, float(ground_y), 0.5)
    inp = InputState(move_forward=1.0, camera_yaw_deg=0.0)
    before = sim.player.pos.copy()
    sim.step(0.05, inp)
    moved = math.hypot(sim.player.pos.x - before.x, sim.player.pos.z - before.z)
    assert math.isclose(moved / 0.05, 6.0, rel_tol=0.05)

    # test_tier5_hardening.py:326-338 동일 조건(vel 미초기화·공중 0.05 오프셋) 2.0x 검증
    sim.player.buff_speed_mult = 2.0
    sim.player.buff_speed_timer = 0.0
    sim.player.pos = Vec3(0.5, float(ground_y) + 0.05, 0.5)
    p0 = sim.player.pos.copy()
    sim._update_player_movement(0.01, inp, [])
    spd_expired = math.hypot(sim.player.pos.x - p0.x, sim.player.pos.z - p0.z) / 0.01

    sim.player.buff_speed_timer = 5.0
    sim.player.pos = Vec3(0.5, float(ground_y) + 0.05, 0.5)
    p1 = sim.player.pos.copy()
    sim._update_player_movement(0.01, inp, [])
    spd_active = math.hypot(sim.player.pos.x - p1.x, sim.player.pos.z - p1.z) / 0.01
    assert spd_active == pytest.approx(spd_expired * 2.0, rel=1e-3)


def test_player_surface_friction_release_deceleration_snow_vs_stone() -> None:
    """입력 해제 시 표면 마찰에 따라 감속하며, SNOW가 STONE보다 멀리 미끄러진다."""
    def run_coast(block: BlockId) -> tuple[float, float]:
        sim = _make_sim()
        gy = _prepare_flat_arena(sim, floor_block=block)
        _place_player_on_arena(sim, 0.5, float(gy), 0.5)
        for _ in range(4):
            sim.step(0.05, InputState(move_forward=1.0, camera_yaw_deg=0.0))
        start_pos = sim.player.pos.copy()
        sim.step(0.05, InputState(camera_yaw_deg=0.0))
        first_tick_spd = math.hypot(sim.player.vel.x, sim.player.vel.z)
        for _ in range(12):
            sim.step(0.05, InputState(camera_yaw_deg=0.0))
        slide_dist = math.hypot(sim.player.pos.x - start_pos.x, sim.player.pos.z - start_pos.z)
        return first_tick_spd, slide_dist

    snow_spd, snow_dist = run_coast(BlockId.SNOW)
    stone_spd, stone_dist = run_coast(BlockId.STONE)
    assert snow_spd > 0.5 and stone_spd > 0.5
    assert snow_spd > stone_spd
    assert snow_dist > stone_dist * 1.8


def test_player_impulse_channel_and_dash_tail_inertia() -> None:
    """독립 impulse 채널이 방향 입력에 덮어쓰이지 않으며, 대시 종료 꼬리 관성과 벽 비터널링을 만족한다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=10)
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)
    sim.player.impulse_x = 8.0
    sim.step(0.05, InputState(move_forward=1.0, camera_yaw_deg=0.0))
    assert sim.player.pos.x > 0.7
    assert 0.0 < sim.player.impulse_x < 8.0

    # 개방 지형 대시 후 꼬리 관성 확인
    _place_player_on_arena(sim, -4.5, float(gy), 0.5)
    sim.player.dash_cooldown = 0.0
    sim.player.stamina = 100.0
    sim.step(0.05, InputState(dash_pressed=True, aim_dir_x=1.0, aim_dir_z=0.0, camera_yaw_deg=0.0))
    for _ in range(3):
        sim.step(0.05, InputState(aim_dir_x=1.0, aim_dir_z=0.0, camera_yaw_deg=0.0))
    assert sim.player.dash_timer == 0.0
    assert sim.player.impulse_x > 2.0
    tail_start_x = sim.player.pos.x
    sim.step(0.05, InputState(aim_dir_x=1.0, aim_dir_z=0.0, camera_yaw_deg=0.0))
    assert sim.player.pos.x > tail_start_x + 0.1

    # 1블록 STONE 벽 정면 고속 대시 시 터널링 금지
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)
    for y in (gy, gy + 1):
        sim.world.set_block(2, y, 0, BlockId.STONE)
    sim.player.dash_cooldown = 0.0
    sim.player.stamina = 100.0
    sim.step(0.05, InputState(dash_pressed=True, aim_dir_x=1.0, aim_dir_z=0.0, camera_yaw_deg=0.0))
    for _ in range(5):
        sim.step(0.05, InputState(aim_dir_x=1.0, aim_dir_z=0.0, camera_yaw_deg=0.0))
    assert sim.player.pos.x <= 2.0 - 0.30
    assert sim.player.impulse_x == 0.0


def test_player_wood_stairs_step_up_vs_stone_wall_block() -> None:
    """설치된 wood_stairs는 점프 없이 오르고 1블록 STONE 벽은 차단된다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=8)
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)
    sim.structures[(2, gy, 0)] = StructureInstance("st_1", "wood_stairs", 2, gy, 0)
    for bx in (3, 4, 5):
        sim.world.set_block(bx, gy, 0, BlockId.STONE)
    # +X 이동: camera_yaw_deg=0.0 에서 move_right=1.0 -> wx=+1.0
    for _ in range(12):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.player.pos.y >= float(gy + 1) - 0.02

    # 1블록 STONE 벽은 여전히 통과 불가
    sim.structures.clear()
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)
    sim.world.set_block(2, gy, 0, BlockId.STONE)
    for _ in range(12):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert sim.player.pos.x <= 2.0 - 0.30
    assert sim.player.pos.y == pytest.approx(float(gy), abs=0.05)


def test_player_jump_buffer_and_variable_jump_cut() -> None:
    """착지 직전 점프 버퍼가 접지 즉시 점프를 발동하며, 조기 해제가 낮은 정점을 만든다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim)
    # 착지 0.05~0.10s 전 공중 낙하 상태에서 점프 입력
    _place_player_on_arena(sim, 0.5, float(gy) + 0.35, 0.5)
    sim.player.on_ground = False
    sim.player.was_on_ground = False
    sim.player.vel.y = -5.0
    sim.step(0.05, InputState(jump_pressed=True, jump_held=True, camera_yaw_deg=0.0))
    # 다음 틱 착지 후 버퍼가 즉시 점프 발동
    jumped = False
    for _ in range(3):
        sim.step(0.05, InputState(jump_held=True, camera_yaw_deg=0.0))
        if sim.player.vel.y > 5.0:
            jumped = True
            break
    assert jumped

    # 짧은 탭 vs 홀드 점프 정점 비교
    def measure_peak(hold_ticks: int) -> float:
        s = _make_sim()
        g = _prepare_flat_arena(s)
        _place_player_on_arena(s, 0.5, float(g), 0.5)
        peak = float(g)
        for i in range(16):
            inp = InputState(jump_pressed=(i == 0), jump_held=(i < hold_ticks), camera_yaw_deg=0.0)
            s.step(0.05, inp)
            peak = max(peak, s.player.pos.y)
        return peak - float(g)

    short_peak = measure_peak(hold_ticks=1)
    full_peak = measure_peak(hold_ticks=12)
    assert full_peak > short_peak + 0.35


def test_player_landing_impact_zero_fall_damage_footstep_and_mining_chip() -> None:
    """강한 착지 시 HP 낙하 피해 없이 land 단서와 충격량이 갱신되고, 발걸음·채굴 파편 단서가 발행된다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, floor_block=BlockId.GRASS)
    _place_player_on_arena(sim, 0.5, float(gy) + 4.0, 0.5)
    sim.player.on_ground = False
    sim.player.was_on_ground = False
    start_hp = sim.player.hp
    for _ in range(20):
        sim.step(0.05, InputState(camera_yaw_deg=0.0))
        if sim.player.on_ground:
            break
    cues = sim.consume_physics_cues()
    assert sim.player.hp == start_hp
    assert sim.player.last_land_speed > 4.0
    assert sim.player.land_impact > 0.0
    land_cues = [c for c in cues if c.kind == "land"]
    assert land_cues and land_cues[0].material == "grass"

    # 발걸음 단서
    sim.consume_physics_cues()
    for _ in range(12):
        sim.step(0.05, InputState(move_forward=1.0, camera_yaw_deg=0.0))
    step_cues = [c for c in sim.consume_physics_cues() if c.kind == "footstep"]
    assert len(step_cues) >= 1 and step_cues[0].material == "grass"

    # 채굴 진행 중 mining_chip 단서
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)
    sim.world.set_block(2, gy, 0, BlockId.STONE)
    sim.consume_physics_cues()
    for _ in range(5):
        sim.step(0.05, InputState(primary_held=True, target_block=(2, gy, 0), camera_yaw_deg=0.0))
    chip_cues = [c for c in sim.consume_physics_cues() if c.kind == "mining_chip"]
    assert len(chip_cues) >= 1 and chip_cues[0].material == "stone"


def test_player_archimedean_buoyancy_shoreline_vault_and_water_cues() -> None:
    """깊은 물에서 부력으로 가슴 높이까지 떠오르며, 수영 속도·스플래시·물결·수변 도약이 동작한다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=10, floor_y=12)
    # 반경 5, 깊이 4(y=13..16) 수영장 조성, x=6은 y=16까지 육지 턱(상면 y=17)
    for dz in range(-5, 6):
        for dx in range(-5, 6):
            for y in range(13, 17):
                sim.world.set_block(dx, y, dz, BlockId.WATER)
    for dz in range(-5, 6):
        for bx in range(6, 12):
            for y in range(13, 17):
                sim.world.set_block(bx, y, dz, BlockId.STONE)

    # 입수 및 부력 확인
    _place_player_on_arena(sim, 0.5, 13.5, 0.5)
    sim.player.on_ground = False
    sim.player.was_on_ground = False
    sim.player.vel.y = -4.0
    for _ in range(35):
        sim.step(0.05, InputState(camera_yaw_deg=0.0))
    cues = sim.consume_physics_cues()
    assert any(c.kind == "water_splash" for c in cues)
    assert sim.player.in_water is True
    assert 0.35 <= sim.player.swim_submersion <= 0.85

    # 0.2s 수영 거리 < 육지 거리 * 0.85 및 water_wake 확인
    _place_player_on_arena(sim, -2.5, 15.8, 0.5)
    sim.player.in_water = True
    w0 = sim.player.pos.copy()
    for _ in range(4):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    water_dist = math.hypot(sim.player.pos.x - w0.x, sim.player.pos.z - w0.z)
    for _ in range(6):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    wake_cues = [c for c in sim.consume_physics_cues() if c.kind == "water_wake"]
    assert len(wake_cues) >= 1

    sim_land = _make_sim()
    gy_l = _prepare_flat_arena(sim_land)
    _place_player_on_arena(sim_land, 0.5, float(gy_l), 0.5)
    l0 = sim_land.player.pos.copy()
    for _ in range(4):
        sim_land.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    land_dist = math.hypot(sim_land.player.pos.x - l0.x, sim_land.player.pos.z - l0.z)
    assert 0.0 < water_dist < land_dist * 0.85

    # 수변 도약(1블록 해안 턱 오르기)
    _place_player_on_arena(sim, 5.2, 15.7, 0.5)
    sim.player.in_water = True
    for _ in range(25):
        sim.step(0.05, InputState(move_right=1.0, jump_held=True, camera_yaw_deg=0.0))
    assert sim.player.pos.x > 6.0 and sim.player.pos.y >= 16.9


# ---------------------------------------------------------------------------
# 3. F5 & F6: 전투 넉백·보스 예고·몬스터 개체군 물리·탄도학·방어
# ---------------------------------------------------------------------------


def test_mass_poise_scaled_mob_knockback_and_smooth_decay() -> None:
    """질량·강인도에 따라 넉백 크기와 띄움이 엄격히 감소하며, hurt_flash 이후에도 부드럽게 감쇠한다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim)
    results: dict[str, tuple[float, float]] = {}
    for eid in ("slime", "rock_golem", "forest_guardian"):
        mob = MonsterEntity(f"m_{eid}", eid, Vec3(2.5, float(gy), 0.5), hp=500.0, max_hp=500.0)
        events = []
        bosses.damage_monster(sim, mob, 10, 6.0, 0.5, 0.5, 0.02, False, events)
        kb_mag = math.hypot(mob.kb_vel_x, mob.kb_vel_z)
        results[eid] = (kb_mag, mob.vel.y)
        hit_ev = [e for e in events if e.kind == EventKind.HIT][0]
        assert "knock_dir" in hit_ev.payload and "knock_mag" in hit_ev.payload
        assert hit_ev.payload["knock_mag"] == pytest.approx(kb_mag, rel=1e-3)

    assert results["slime"][0] > results["rock_golem"][0] > results["forest_guardian"][0]
    assert results["slime"][1] > results["rock_golem"][1] > results["forest_guardian"][1]

    # hurt_flash(0.12s) 이후에도 kb_vel이 즉시 0으로 끊기지 않고 부드럽게 감쇠
    slime = MonsterEntity("m_decay", "slime", Vec3(2.5, float(gy), 0.5), hp=100.0, max_hp=100.0)
    sim.monsters.append(slime)
    _place_player_on_arena(sim, -6.0, float(gy), 0.5)
    bosses.damage_monster(sim, slime, 5, 8.0, 0.5, 0.5, 0.0, False, [])
    init_kb = slime.kb_vel_x
    for _ in range(3):
        bosses.update_monsters(sim, 0.05, [])
    assert slime.hurt_flash == 0.0
    assert 0.5 < slime.kb_vel_x < init_kb


def test_player_hit_knockback_and_boss_aoe_telegraph_radial_impulse() -> None:
    """피격 넉백과 보스 예고(텔레그래프)→폭발 충격파가 동작하며 perform_attack은 impulse를 오염시키지 않는다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim)
    _place_player_on_arena(sim, 3.0, float(gy), 0.5)

    # 기존 3인자 하위 호환
    evs_legacy = []
    bosses.damage_player(sim, 10.0, evs_legacy)
    assert sim.player.impulse_x == 0.0
    sim.player.hit_inv_timer = 0.0

    # 방향성 넉백
    evs_kb = []
    bosses.damage_player(sim, 10.0, evs_kb, src_x=1.0, src_z=0.5, knock=6.0)
    assert sim.player.impulse_x > 5.0
    hurt_ev = [e for e in evs_kb if e.kind == EventKind.PLAYER_HURT][0]
    assert hurt_ev.payload["knock_dir"] == [1.0, 0.0]
    assert hurt_ev.payload["knock_mag"] == pytest.approx(6.0, rel=1e-3)

    # perform_attack(활)이 impulse를 건드리지 않음
    sim.player.impulse_x = 0.0
    sim.player.impulse_z = 0.0
    sim.inventory.hotbar[0] = ItemStack("wood_bow", 1)
    sim.player.active_hotbar = 0
    bosses.perform_attack(sim, False, [])
    assert sim.player.impulse_x == 0.0 and sim.player.impulse_z == 0.0

    # 보스 AoE 선행 예고(0.85s 창) -> 0 도달 시 폭발 + 방사 넉백
    sim.player.hit_inv_timer = 0.0
    boss = MonsterEntity(
        "boss_fg", "forest_guardian", Vec3(0.5, float(gy), 0.5),
        hp=420.0, max_hp=420.0, boss_phase=1, boss_skill_timer=0.5,
    )
    sim.monsters = [boss]
    sim.consume_physics_cues()
    evs_tel: list = []
    bosses.update_monsters(sim, 0.05, evs_tel)
    assert boss.telegraph_timer > 0.0
    assert boss.telegraph_radius == pytest.approx(4.5)
    assert boss.attack_windup > 0.0
    assert any(c.kind == "telegraph" for c in sim.consume_physics_cues())

    evs_boom: list = []
    for _ in range(10):
        bosses.update_monsters(sim, 0.05, evs_boom)
    assert any(e.kind == EventKind.BOSS_AOE for e in evs_boom)
    assert boss.telegraph_timer == 0.0
    assert sim.player.impulse_x > 4.0

    # 2페이즈 전환 시 즉각 BOSS_AOE 발행 유지
    boss.hp = boss.max_hp * 0.4
    boss.boss_skill_timer = 5.0
    evs_p2: list = []
    bosses.update_monsters(sim, 0.05, evs_p2)
    assert boss.boss_phase == 2
    assert any(e.kind == EventKind.BOSS_AOE for e in evs_p2)


def test_mob_archetypes_slime_hop_wisp_hover_water_and_boss_aabb() -> None:
    """슬라임 도약, 수정 정령/군주 부유, 수중 부력/감속, 보스 대형 AABB(일반 몹 0.36 유지)를 검증한다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=10)
    _place_player_on_arena(sim, 6.5, float(gy), 0.5)

    slime = MonsterEntity("m_slime", "slime", Vec3(0.5, float(gy), 0.5), hp=30.0, max_hp=30.0)
    wisp = MonsterEntity("m_wisp", "crystal_wisp", Vec3(0.5, float(gy) + 0.1, 2.5), hp=50.0, max_hp=50.0)
    lord = MonsterEntity("boss_cl", "crystal_lord", Vec3(0.5, float(gy) + 0.1, -2.5), hp=650.0, max_hp=650.0, boss_skill_timer=5.0)
    sim.monsters = [slime, wisp, lord]

    slime_hopped = False
    for _ in range(12):
        sim.play_seconds += 0.05
        bosses.update_monsters(sim, 0.05, [])
        if slime.vel.y > 2.5:
            slime_hopped = True
    assert slime_hopped and slime.hop_timer > 0.0
    assert wisp.hover_offset > 0.3 and wisp.pos.y > float(gy) + 0.25
    assert lord.hover_offset > 0.5 and lord.pos.y > float(gy) + 0.45

    # 수중 몬스터 부력(부상) 및 수중 저항 감속(지상 대비 이동 속도 감소) 검증
    sim_land = _make_sim()
    gy_l = _prepare_flat_arena(sim_land, radius=10)
    _place_player_on_arena(sim_land, 8.5, float(gy_l), 0.5)
    gob_land = MonsterEntity("m_gob_land", "goblin", Vec3(0.5, float(gy_l), 0.5), hp=40.0, max_hp=40.0)
    sim_land.monsters = [gob_land]
    for _ in range(8):
        sim_land.play_seconds += 0.05
        bosses.update_monsters(sim_land, 0.05, [])
    land_dx = gob_land.pos.x - 0.5

    sim_water = _make_sim()
    _prepare_flat_arena(sim_water, radius=10, floor_y=12)
    for dz in range(-4, 5):
        for dx in range(-4, 10):
            for wy in (13, 14, 15):
                sim_water.world.set_block(dx, wy, dz, BlockId.WATER)
    _place_player_on_arena(sim_water, 8.5, 16.0, 0.5)
    gob_water = MonsterEntity("m_gob_water", "goblin", Vec3(0.5, 13.8, 0.5), hp=40.0, max_hp=40.0)
    sim_water.monsters = [gob_water]
    for _ in range(12):
        sim_water.play_seconds += 0.05
        bosses.update_monsters(sim_water, 0.05, [])
    assert gob_water.pos.y > 14.5  # 부력으로 수면 쪽으로 부상
    # 동일 8틱 구간 수평 이동 거리 비교(0.70배 수중 저항 적용)
    wx_start = gob_water.pos.x
    for _ in range(8):
        sim_water.play_seconds += 0.05
        bosses.update_monsters(sim_water, 0.05, [])
    water_dx = gob_water.pos.x - wx_start
    assert 0.0 < water_dx < land_dx * 0.85

    # 보스 대형 AABB vs 일반 몹 0.36(CASE1 호환)
    sim.monsters.clear()
    sim.structures[(0, gy, 0)] = StructureInstance("w_1", "stone_wall", 0, gy, 0)
    golem = MonsterEntity("m_rg", "rock_golem", Vec3(1.37, float(gy), 0.5), hp=95.0, max_hp=95.0)
    sim.monsters = [golem]
    _place_player_on_arena(sim, 5.0, float(gy), 0.5)
    bosses.update_monsters(sim, 0.05, [])
    assert golem.pos.x > 1.37  # half_w=0.36이라 x=0 벽에 끼지 않고 전진

    # 보스는 스케일 AABB(forest_guardian 2.2*0.36=0.792)로 x=0 벽(끝 1.0)에 막혀 1.79 미만 접근 불가
    fg = MonsterEntity("b_fg", "forest_guardian", Vec3(2.0, float(gy), 0.5), hp=420.0, max_hp=420.0, boss_skill_timer=5.0)
    sim.monsters = [fg]
    _place_player_on_arena(sim, -2.0, float(gy), 0.5)
    for _ in range(15):
        bosses.update_monsters(sim, 0.05, [])
    assert fg.pos.x >= 1.75


def test_spike_trap_launch_and_arrow_turret_fixed_18_dmg() -> None:
    """가시 함정이 14 피해+수직 도약(vy>=4.0)을 주고, 화살 포탑이 고정 18 피해 kind='arrow'를 발사한다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim)
    _place_player_on_arena(sim, -6.0, float(gy), 0.5)

    sim.structures[(2, gy, 0)] = StructureInstance("tr_1", "spike_trap", 2, gy, 0)
    golem = MonsterEntity("m_g", "rock_golem", Vec3(2.5, float(gy), 0.5), hp=95.0, max_hp=95.0)
    sim.monsters = [golem]
    evs: list = []
    defense.update_traps(sim, 0.05, evs)
    assert golem.hp == pytest.approx(95.0 - 14.0)
    assert golem.vel.y >= 4.2
    assert any(e.kind == EventKind.TRAP_TRIGGER for e in evs)

    # 화살 포탑: 고저차 포함 고정 18 피해(apply_defense=False), kind='arrow', gravity=0.0
    sim.structures.clear()
    sim.projectiles.clear()
    sim.world.set_block(0, gy, 0, BlockId.STONE)
    sim.structures[(0, gy + 1, 0)] = StructureInstance("tu_1", "arrow_turret", 0, gy + 1, 0)
    target = MonsterEntity("m_t", "rock_golem", Vec3(5.5, float(gy), 0.5), hp=95.0, max_hp=95.0)
    sim.monsters = [target]
    defense.update_turrets(sim, 0.05, [])
    assert len(sim.projectiles) == 1
    proj = sim.projectiles[0]
    assert proj.kind == "arrow" and proj.gravity == 0.0 and proj.apply_defense is False and proj.damage == 18
    for _ in range(20):
        bosses.update_projectiles(sim, 0.05, [])
        if target.hp < 95.0:
            break
    assert target.hp == pytest.approx(95.0 - 18.0)


def test_wood_bow_ballistic_arc_and_midrange_rock_golem_parity() -> None:
    """wood_bow 화살은 중력 포물선을 그리면서도 1.5m·4.5m 바위 골렘에 정확히 18 피해를 입힌다."""
    for dist_m in (1.5, 4.5):
        sim = _make_sim()
        gy = _prepare_flat_arena(sim, radius=12)
        _place_player_on_arena(sim, 0.5, float(gy), 0.5)
        sim.player.facing_x, sim.player.facing_z = 1.0, 0.0
        sim.inventory.hotbar[0] = ItemStack("wood_bow", 1)
        sim.player.active_hotbar = 0
        golem = MonsterEntity("m_rg", "rock_golem", Vec3(0.5 + dist_m, float(gy), 0.5), hp=95.0, max_hp=95.0)
        sim.monsters = [golem]
        bosses.perform_attack(sim, False, [])
        assert len(sim.projectiles) == 1
        p = sim.projectiles[0]
        assert p.kind == "arrow" and p.gravity > 0.0 and p.vel.y > 0.0
        for _ in range(15):
            bosses.update_projectiles(sim, 0.05, [])
            if golem.hp < 95.0:
                break
        assert golem.hp == pytest.approx(95.0 - 18.0)

    # 장거리(0.65s) 하강 포물선 확인
    sim_arc = _make_sim()
    gy = _prepare_flat_arena(sim_arc, radius=16)
    _place_player_on_arena(sim_arc, -10.0, float(gy), 0.5)
    sim_arc.player.facing_x, sim_arc.player.facing_z = 1.0, 0.0
    sim_arc.inventory.hotbar[0] = ItemStack("wood_bow", 1)
    sim_arc.player.active_hotbar = 0
    bosses.perform_attack(sim_arc, False, [])
    arrow = sim_arc.projectiles[0]
    y0 = arrow.pos.y
    for _ in range(13):
        bosses.update_projectiles(sim_arc, 0.05, [])
    assert arrow.prev_pos is not None
    assert arrow.pos.y < y0 - 0.15


def test_mountain_golem_boulder_barrage_ballistic_lob() -> None:
    """mountain_golem_boss 2페이즈 바위 투척이 중력 보정 탄도각(vy>0, gravity=9.0)으로 발사된다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=14)
    _place_player_on_arena(sim, 10.5, float(gy), 0.5)
    boss = MonsterEntity(
        "b_mg", "mountain_golem_boss", Vec3(0.5, float(gy), 0.5),
        hp=200.0, max_hp=560.0, boss_phase=2, boss_skill_timer=0.02,
    )
    sim.monsters = [boss]
    bosses.update_monsters(sim, 0.05, [])
    boulders = [p for p in sim.projectiles if p.kind == "boulder"]
    assert len(boulders) == 3
    for b in boulders:
        assert b.gravity == pytest.approx(9.0)
        assert b.vel.y > 1.0
        assert b.prev_pos is not None


def test_projectile_dda_normal_impact_and_water_splash_cues() -> None:
    """수직 벽 충돌 시 정확한 면 법선의 proj_impact 단서가, 수면 통과 시 water_splash 단서가 발행된다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=10)
    _place_player_on_arena(sim, -8.0, float(gy), 0.5)
    # x=3에 수직 석재 벽
    for y in (gy, gy + 1, gy + 2):
        sim.world.set_block(3, y, 0, BlockId.STONE)
    sim.projectiles.append(
        ProjectileEntity("p_wall", "player", Vec3(1.5, float(gy) + 1.0, 0.5), Vec3(20.0, 0.0, 0.0), 10, 1.0)
    )
    for _ in range(5):
        bosses.update_projectiles(sim, 0.05, [])
    cues = sim.consume_physics_cues()
    impacts = [c for c in cues if c.kind == "proj_impact"]
    assert len(impacts) == 1
    assert impacts[0].normal.x == pytest.approx(-1.0, abs=1e-3)
    assert impacts[0].pos.x == pytest.approx(3.0, abs=0.05)

    # 수면 통과 시 water_splash(비차단)
    sim.world.set_block(3, gy, 2, BlockId.WATER)
    sim.world.set_block(3, gy + 1, 2, BlockId.AIR)
    sim.projectiles.append(
        ProjectileEntity("p_water", "player", Vec3(2.5, float(gy) + 1.2, 2.5), Vec3(8.0, -8.0, 0.0), 10, 1.0)
    )
    for _ in range(4):
        bosses.update_projectiles(sim, 0.05, [])
    assert any(c.kind == "water_splash" for c in sim.consume_physics_cues())


# ---------------------------------------------------------------------------
# 4. F7: 드랍 분수 사출·탄성 바운스·수면 부유·곡선 자석 유도
# ---------------------------------------------------------------------------


def test_drop_fountain_pop_gravity_voxel_bounce_and_rest() -> None:
    """드랍이 분수 속도로 사출되어 바닥에서 바운스(drop_bounce) 후 안정 정착한다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=10)
    _place_player_on_arena(sim, -8.0, float(gy), 0.5)
    sim.spawn_drop("wood_log", 1, Vec3(2.5, float(gy) + 0.5, 0.5))
    drop = sim.drops[0]
    assert drop.vel.y >= 2.8
    bounced = False
    for _ in range(50):
        bosses.update_drops(sim, 0.05, [])
        if drop.bounce_count >= 1:
            bounced = True
    cues = sim.consume_physics_cues()
    assert bounced
    assert any(c.kind == "drop_bounce" for c in cues)
    assert drop.on_ground is True
    assert drop.pos.y >= float(gy) - 0.02


def test_drop_water_surface_float_and_splash() -> None:
    """물 위로 낙하한 드랍이 water_splash를 내며 수면 파도 높이에 부유한다."""
    sim = _make_sim()
    _prepare_flat_arena(sim, radius=8, floor_y=12)
    for dz in range(-2, 3):
        for dx in range(-2, 3):
            for y in range(13, 16):
                sim.world.set_block(dx, y, dz, BlockId.WATER)
    _place_player_on_arena(sim, -7.0, 16.0, 0.5)
    drop = DropEntity("d_w", "wood_log", 1, Vec3(0.5, 16.8, 0.5), vel=Vec3(0.0, -3.5, 0.0))
    sim.drops.append(drop)
    for _ in range(30):
        sim.play_seconds += 0.05
        bosses.update_drops(sim, 0.05, [])
    cues = sim.consume_physics_cues()
    assert any(c.kind == "water_splash" for c in cues)
    assert drop.in_water is True
    expected_y = 15.0 + WATER_SURFACE_OFFSET - 0.12 + sample_water_wave(drop.pos.x, drop.pos.z, sim.play_seconds)[0]
    assert drop.pos.y == pytest.approx(expected_y, abs=0.20)


def test_drop_curved_homing_and_boss_trophy_quick_pickup() -> None:
    """자석 반경 내 드랍이 곡선 유도로 흡수되며, 보스 증표 드랍은 0.15s 내 즉시 획득된다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=10)
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)
    drop = DropEntity("d_mag", "cobblestone", 2, Vec3(3.8, float(gy) + 0.2, 0.5), vel=Vec3(0.0, 3.0, 2.0))
    sim.drops.append(drop)
    for _ in range(25):
        bosses.update_drops(sim, 0.05, [])
        if not sim.drops:
            break
    assert not sim.drops

    # 보스 증표 0.15s 내 획득 (test_tier4_journeys.py 호환)
    sim.spawn_drop("forest_trophy", 1, Vec3(0.5, float(gy), 0.5))
    trophy = sim.drops[0]
    sim.player.pos = trophy.pos.copy()
    for _ in range(3):
        sim.step(0.05, InputState(camera_yaw_deg=0.0))
    assert sim.inventory.count_item("forest_trophy") >= 1


# ---------------------------------------------------------------------------
# 5. F8: 관성 광산 수레·나룻배 및 포물선·스프링 낚시
# ---------------------------------------------------------------------------


def test_minecart_inertial_accel_coasting_and_speed_contract() -> None:
    """광산 수레는 점진 가속·0.25s 1.5m 초과 이동·초기 y=by+0.1·무입력 관성 감속을 만족한다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=12)
    for dx in range(0, 10):
        sim.structures[(dx, gy, 0)] = StructureInstance(f"r_{dx}", "rail_track", dx, gy, 0)
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)
    sim.inventory.hotbar[0] = ItemStack("minecart", 1)
    sim.player.active_hotbar = 0
    assert transport.try_place_vehicle(sim, "minecart", (0, gy, 0), [])
    veh = next(iter(sim.vehicles.values()))
    assert veh.pos.y == pytest.approx(float(gy) + 0.1)
    sim.player.riding_vehicle_id = veh.vehicle_id

    # 1틱째 점진 가속(즉시 12.5 아님)
    start_x = veh.pos.x
    sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert 1.0 < veh.speed < 8.0
    for _ in range(4):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert veh.pos.x - start_x > 1.5

    # 입력 해제 시 관성 활주 후 정지
    coast_start = veh.pos.x
    sim.step(0.05, InputState(camera_yaw_deg=0.0))
    assert veh.pos.x > coast_start + 0.2 and veh.speed > 0.0
    for _ in range(50):
        sim.step(0.05, InputState(camera_yaw_deg=0.0))
    assert veh.speed == 0.0


def test_minecart_slopes_pitch_banking_and_rail_spark_cues() -> None:
    """오르막/내리막 레일 피치각과 급제동·레일 끝 정지 시 rail_spark 단서가 동작한다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=12)
    # x=0..2 평지(gy), x=3 오르막(gy+1), x=4 오르막(gy+2)
    sim.structures[(0, gy, 0)] = StructureInstance("r0", "rail_track", 0, gy, 0)
    sim.structures[(1, gy, 0)] = StructureInstance("r1", "rail_track", 1, gy, 0)
    sim.structures[(2, gy + 1, 0)] = StructureInstance("r2", "rail_track", 2, gy + 1, 0)
    sim.structures[(3, gy + 2, 0)] = StructureInstance("r3", "rail_track", 3, gy + 2, 0)
    veh = VehicleEntity("mc_slope", "minecart", Vec3(0.5, float(gy) + 0.1, 0.5))
    sim.vehicles[veh.vehicle_id] = veh
    sim.player.riding_vehicle_id = veh.vehicle_id
    for _ in range(6):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert veh.pitch_deg > 5.0

    # 내리막 + 역방향 급제동 불꽃
    sim.structures.clear()
    sim.structures[(0, gy + 2, 0)] = StructureInstance("d0", "rail_track", 0, gy + 2, 0)
    sim.structures[(1, gy + 1, 0)] = StructureInstance("d1", "rail_track", 1, gy + 1, 0)
    sim.structures[(2, gy, 0)] = StructureInstance("d2", "rail_track", 2, gy, 0)
    sim.structures[(3, gy, 0)] = StructureInstance("d3", "rail_track", 3, gy, 0)
    veh.pos = Vec3(0.5, float(gy + 2) + 0.1, 0.5)
    veh.vel_x, veh.vel_z, veh.pitch_deg = 6.0, 0.0, 0.0
    sim.consume_physics_cues()
    sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert veh.pitch_deg < -5.0
    # 역방향 제동으로 rail_spark 발행
    veh.vel_x = 10.0
    sim.step(0.05, InputState(move_right=-1.0, camera_yaw_deg=0.0))
    assert any(c.kind == "rail_spark" for c in sim.consume_physics_cues())


def test_rowboat_inertial_thrust_drift_wave_buoyancy_and_wake() -> None:
    """나룻배는 0.20s 1.0m 초과 이동·선회 뱅크·파도 부력·water_wake·해안 정지를 만족한다."""
    sim = _make_sim()
    _prepare_flat_arena(sim, radius=12, floor_y=12)
    for dz in range(-6, 7):
        for dx in range(-6, 7):
            sim.world.set_block(dx, 15, dz, BlockId.WATER)
    veh = VehicleEntity("rb_1", "rowboat", Vec3(0.5, 15.85, 0.5))
    sim.vehicles[veh.vehicle_id] = veh
    sim.player.riding_vehicle_id = veh.vehicle_id

    start_x = veh.pos.x
    for _ in range(4):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
    assert veh.pos.x - start_x > 1.0
    assert abs(veh.bob_offset - sample_water_wave(veh.pos.x, veh.pos.z, sim.play_seconds)[0]) < 1e-6

    # 90도 선회 시 뱅크(roll_deg) 및 water_wake 발생
    for _ in range(6):
        sim.step(0.05, InputState(move_forward=1.0, camera_yaw_deg=0.0))
    assert abs(veh.roll_deg) > 0.1
    assert any(c.kind == "water_wake" for c in sim.consume_physics_cues())

    # 무입력 수면 저항 감속
    v_before = veh.speed
    for _ in range(6):
        sim.step(0.05, InputState(camera_yaw_deg=0.0))
    assert veh.speed < v_before


def test_unmanned_vehicle_coasting_bobbing_and_hostile_coords() -> None:
    """하차 후 무인 탈것이 관성 감속·파도 출렁임을 수행하며 비유한/극단 좌표에서 안전 차단된다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=10)
    for dx in range(0, 8):
        sim.structures[(dx, gy, 0)] = StructureInstance(f"ur_{dx}", "rail_track", dx, gy, 0)
    cart = VehicleEntity("mc_u", "minecart", Vec3(1.5, float(gy) + 0.1, 0.5), vel_x=8.0)
    sim.vehicles[cart.vehicle_id] = cart
    sim.player.riding_vehicle_id = None
    _place_player_on_arena(sim, -5.0, float(gy), 0.5)
    sim.step(0.05, InputState(camera_yaw_deg=0.0))
    assert cart.pos.x > 1.7 and 0.0 < cart.vel_x < 8.0

    # 비유한/초대형 좌표 탈것 안전 처리
    bad = VehicleEntity("mc_bad", "minecart", Vec3(float("nan"), 1e308, 0.5), vel_x=5.0)
    sim.vehicles[bad.vehicle_id] = bad
    transport.update_vehicles(sim, 0.05)
    assert bad.vel_x == 0.0 and bad.speed == 0.0


def test_fishing_parabolic_cast_arc_immediate_waiting_and_splashdown() -> None:
    """낚시 투척 즉시 phase=='waiting'이며, 0.35s 포물선 비행 후 착수 시 water_splash를 발행한다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=8)
    sim.world.set_block(3, gy - 1, 0, BlockId.WATER)
    sim.world.set_block(3, gy, 0, BlockId.AIR)
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)
    sim.player.facing_x, sim.player.facing_z = 1.0, 0.0
    sim.inventory.hotbar[0] = ItemStack("fishing_rod", 1)
    sim.player.active_hotbar = 0

    events: list = []
    lifestyle.handle_fishing_action(sim, events)
    fs = sim.fishing
    assert fs.active is True and fs.phase == "waiting"
    assert fs.cast_progress == 0.0
    assert fs.cast_origin is not None and fs.cast_target is not None

    # 비행 중반(0.15s) 찌 높이가 선형 보간선보다 위(포물선 정점)
    for _ in range(3):
        sim.step(0.05, InputState(camera_yaw_deg=0.0))
    assert 0.0 < fs.cast_progress < 1.0
    u = fs.cast_progress
    chord_y = fs.cast_origin.y + (fs.cast_target.y - fs.cast_origin.y) * u
    assert fs.bobber_pos is not None and fs.bobber_pos.y > chord_y + 0.3

    # 0.35s 착수 완료 및 water_splash 발행
    for _ in range(5):
        sim.step(0.05, InputState(camera_yaw_deg=0.0))
    assert fs.cast_progress == 1.0
    assert any(c.kind == "water_splash" for c in sim.consume_physics_cues())


def test_fishing_wave_bobbing_bite_spring_tension_and_nan_reset() -> None:
    """입질 전환(투척 중 즉시 전환 포함) 시 스프링 침강·장력 상승이 동작하고 NaN 입력 시 안전 초기화된다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=8)
    sim.world.set_block(3, gy - 1, 0, BlockId.WATER)
    sim.world.set_block(3, gy, 0, BlockId.AIR)
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)
    sim.inventory.hotbar[0] = ItemStack("fishing_rod", 1)
    sim.player.active_hotbar = 0

    # 투척 직후 wait_timer=0.01 -> 다음 0.05s 틱에 즉시 입질 전환 (기존 테스트 호환)
    lifestyle.handle_fishing_action(sim, [])
    sim.fishing.wait_timer = 0.01
    evs = sim.step(0.05, InputState(camera_yaw_deg=0.0))
    assert sim.fishing.phase == "bite"
    assert sim.fishing.cast_progress == 1.0
    assert any(e.kind == EventKind.FISHING_BITE for e in evs)
    assert sim.fishing.line_tension >= 0.85
    assert sim.fishing.bobber_vel_y < 0.0 or sim.fishing.bobber_dip < 0.0

    # 포획 시 reset 완료
    evs_catch: list = []
    lifestyle.handle_fishing_action(sim, evs_catch)
    assert sim.fishing.active is False and sim.fishing.phase == "idle"
    assert sim.fishing.cast_origin is None and sim.fishing.line_tension == 0.0
    assert any(e.kind == EventKind.FISHING_CATCH for e in evs_catch)

    # NaN 좌표 안전 초기화
    sim.fishing.active = True
    sim.fishing.phase = "waiting"
    sim.fishing.bobber_pos = Vec3(float("nan"), 16.0, 0.0)
    lifestyle.update_fishing(sim, 0.05, [])
    assert sim.fishing.active is False and sim.fishing.bobber_pos is None


# ---------------------------------------------------------------------------
# 6. 영속성 비직렬화·복원 초기화 및 DAG/AST 아키텍처 불변 검증
# ---------------------------------------------------------------------------


def test_persistence_excludes_transient_physics_and_resets_on_load() -> None:
    """일시적 물리 필드는 스냅샷에 저장되지 않으며 복원 시 깨끗한 유한 기본값으로 초기화된다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim)
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)
    sim.player.impulse_x = 9.5
    sim.player.land_impact = 0.85
    sim.player.jump_buffer_timer = 0.1
    sim.player.step_distance = 1.2
    sim._move_vel_x = 4.0
    sim.emit_physics_cue(PhysicsCue(kind="land", pos=Vec3(0.5, float(gy), 0.5)))

    boss = MonsterEntity(
        "boss_fg", "forest_guardian", Vec3(5.5, float(gy), 0.5),
        hp=300.0, max_hp=420.0, kb_vel_x=5.0, telegraph_timer=0.5, telegraph_radius=4.5,
    )
    sim.monsters = [boss]
    sim.drops = [DropEntity("d_1", "wood_log", 2, Vec3(1.5, float(gy), 1.5), vel=Vec3(2.0, 3.0, -1.0), bounce_count=2)]
    sim.vehicles["mc_1"] = VehicleEntity("mc_1", "minecart", Vec3(2.5, float(gy) + 0.1, 0.5), vel_x=9.0, pitch_deg=18.0, speed=9.0)
    sim.fishing.active = True
    sim.fishing.phase = "bite"
    sim.fishing.line_tension = 0.95

    snap = persistence.export_snapshot(sim)
    assert CURRENT_SCHEMA_VERSION == 3
    for banned_key in ("impulse_x", "impulse_z", "land_impact", "jump_buffer_timer", "swim_submersion", "step_distance"):
        assert banned_key not in snap.player
    assert "vel" not in snap.drops[0] and "bounce_count" not in snap.drops[0]
    assert snap.active_boss is not None and "kb_vel_x" not in snap.active_boss and "telegraph_timer" not in snap.active_boss
    assert set(snap.vehicles[0].keys()) == {"vehicle_id", "kind", "pos", "yaw"}

    # 악성 일시 필드 주입 후 복원해도 안전 무시·초기화
    snap.player["impulse_x"] = float("nan")
    snap.drops[0]["vel"] = [10**400, 0, 0]
    snap.active_boss["kb_vel_x"] = True
    snap.vehicles[0]["vel_x"] = float("inf")

    restored = SimulationEngine(
        WorldMeta(CURRENT_SCHEMA_VERSION, "g2_restore", "복원", 4242, "2026-01-01", "2026-01-01"),
        snapshot=snap,
    )
    assert restored.player.impulse_x == 0.0 and restored.player.land_impact == 0.0
    assert restored._move_vel_x == 0.0 and restored.consume_physics_cues() == []
    assert restored.fishing.active is False and restored.fishing.line_tension == 0.0
    assert restored.drops[0].vel == Vec3(0.0, 0.0, 0.0) and restored.drops[0].bounce_count == 0
    restored_boss = next(m for m in restored.monsters if m.enemy_id == "forest_guardian")
    assert restored_boss.kb_vel_x == 0.0 and restored_boss.telegraph_timer == 0.0
    assert restored.vehicles["mc_1"].vel_x == 0.0 and restored.vehicles["mc_1"].pitch_deg == 0.0


def test_game_7_submodule_acyclic_dag_and_simulation_ast_rules() -> None:
    """7개 game 하위 모듈의 비순환 DAG, runtime simulation import 금지, _mine_block/tr AST 규칙을 검증한다."""
    submods = ("persistence", "landmarks", "lifestyle", "defense", "transport", "bosses", "milestones")
    graph: dict[str, set[str]] = {m: set() for m in submods}

    for mod in submods:
        tree = ast.parse((_GAME_DIR / f"{mod}.py").read_text(encoding="utf-8"))

        def walk_runtime(stmts: list[ast.stmt]) -> None:
            for node in stmts:
                if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING":
                    continue
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert not alias.name.startswith("voxel_frontier.game.simulation"), f"{mod} runtime imports simulation"
                        for other in submods:
                            if alias.name == f"voxel_frontier.game.{other}":
                                graph[mod].add(other)
                elif isinstance(node, ast.ImportFrom):
                    mod_name = node.module or ""
                    assert not mod_name.startswith("voxel_frontier.game.simulation"), f"{mod} runtime imports simulation"
                    if mod_name == "voxel_frontier.game":
                        for alias in node.names:
                            assert alias.name != "simulation", f"{mod} runtime imports simulation"
                            if alias.name in submods:
                                graph[mod].add(alias.name)
                    for other in submods:
                        if mod_name == f"voxel_frontier.game.{other}":
                            graph[mod].add(other)
                for child_field in ("body", "orelse", "finalbody"):
                    sub_list = getattr(node, child_field, None)
                    if isinstance(sub_list, list):
                        walk_runtime(sub_list)

        walk_runtime(tree.body)

    # DFS 순환 검사
    state: dict[str, int] = {m: 0 for m in submods}

    def dfs(u: str) -> None:
        state[u] = 1
        for v in graph[u]:
            assert state[v] != 1, f"DAG cycle detected: {u} -> {v}"
            if state[v] == 0:
                dfs(v)
        state[u] = 2

    for m in submods:
        if state[m] == 0:
            dfs(m)

    # simulation.py: _mine_block 내부 import 금지 & tr() 첫 인자 삼항식 금지
    sim_tree = ast.parse((_GAME_DIR / "simulation.py").read_text(encoding="utf-8"))
    for node in ast.walk(sim_tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_mine_block":
            for inner in ast.walk(node):
                assert not isinstance(inner, (ast.Import, ast.ImportFrom)), "_mine_block must not contain local imports"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr":
            if node.args:
                assert not isinstance(node.args[0], ast.IfExp), "tr() first arg must not be ternary"


def test_g2_game_package_headless_and_security_ast_isolation() -> None:
    """game/ 패키지 전체에 엔진/numpy/금지 내장함수/버전 주석 태그/직접 GameEvent 생성이 없음을 검증한다."""
    banned_imports = {"ursina", "panda3d", "direct", "numpy", "pickle", "_pickle", "cPickle", "marshal", "shelve", "runpy"}
    banned_calls = {"__import__", "exec", "eval"}
    ver_tag = re.compile(r"\[v\d+\.\d+(?:\.\d+)?\]")

    for py_file in sorted(_GAME_DIR.glob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        assert not ver_tag.search(src), f"Version tag found in {py_file.name}"
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in banned_imports, f"Forbidden import {alias.name} in {py_file.name}"
            elif isinstance(node, ast.ImportFrom):
                root = (node.module or "").split(".")[0]
                assert root not in banned_imports, f"Forbidden import {node.module} in {py_file.name}"
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    assert node.func.id not in banned_calls, f"Forbidden call {node.func.id} in {py_file.name}"
                    assert node.func.id != "GameEvent", f"Direct GameEvent() call in {py_file.name}"


# ---------------------------------------------------------------------------
# 7. Iteration 2 하드닝 회귀 검증 (C1/C2 챌린저 발견 사항)
# ---------------------------------------------------------------------------


def test_hostile_aim_dir_and_buff_speed_mult_sanitization() -> None:
    """NaN/Inf aim_dir과 buff_speed_mult가 플레이어 방향·대시·속도·DASH 이벤트를 오염시키지 않는다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim)
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)

    evs = sim.step(0.05, InputState(aim_dir_x=float("nan"), aim_dir_z=1.0, dash_pressed=True))
    p = sim.player
    assert math.isfinite(p.facing_x) and math.isfinite(p.facing_z)
    assert math.isfinite(p.dash_dir_x) and math.isfinite(p.dash_dir_z)
    assert math.isfinite(p.vel.x) and math.isfinite(p.vel.y) and math.isfinite(p.vel.z)
    dash_evs = [e for e in evs if e.kind == EventKind.DASH]
    assert len(dash_evs) == 1
    assert all(math.isfinite(v) for v in dash_evs[0].payload["dir"])

    # Inf aim_dir도 무시되고 facing은 유한 유지
    sim.step(0.05, InputState(aim_dir_x=float("inf"), aim_dir_z=float("inf")))
    assert math.isfinite(p.facing_x) and math.isfinite(p.facing_z)

    # _update_player_movement 직접 호출 시 오염된 facing/dash_dir/buff_speed_mult 방어
    p.dash_timer = 0.0
    p.facing_x = float("nan")
    p.facing_z = float("inf")
    p.dash_dir_x = float("nan")
    p.dash_dir_z = float("nan")
    p.buff_speed_timer = 5.0
    p.buff_speed_mult = float("nan")
    sim._update_player_movement(0.05, InputState(move_forward=1.0, camera_yaw_deg=0.0), [])
    assert math.isfinite(p.facing_x) and math.isfinite(p.facing_z)
    assert math.isfinite(p.dash_dir_x) and math.isfinite(p.dash_dir_z)
    assert math.isfinite(p.vel.x) and math.isfinite(p.vel.z)
    assert math.isfinite(sim._move_vel_x) and math.isfinite(sim._move_vel_z)


def test_export_snapshot_poisoned_fallbacks_json_compliant() -> None:
    """오염된 hp/max_hp·CropState.growth·GravestoneEntity.pos가 있어도 strict JSON 직렬화에 성공한다."""
    sim = _make_sim()
    sim.player.hp, sim.player.max_hp = float("nan"), float("inf")
    sim.player.stamina, sim.player.max_stamina = float("nan"), float("inf")
    sim.player.hunger, sim.player.max_hunger = float("nan"), float("inf")
    sim.crops[(0, 21, 0)] = CropState("wheat", 0, 21, 0, growth=float("nan"), stage=1)
    sim.gravestones.append(
        GravestoneEntity("g_bad", Vec3(float("nan"), float("inf"), -float("inf")), [ItemStack("wood_log", 1)])
    )
    snap = sim.export_snapshot()
    json.dumps(snap.player, allow_nan=False)
    json.dumps(snap.crops, allow_nan=False)
    json.dumps(snap.gravestones, allow_nan=False)
    assert snap.player["hp"] == 100.0 and snap.player["max_hp"] == 100.0
    assert snap.crops[0]["growth"] == 0.0
    assert snap.gravestones[0]["pos"] == [0.0, 0.0, 0.0]


def test_variable_jump_cut_fps_parity() -> None:
    """가변 점프 컷이 20/60/100/144 FPS 전반에서 일관된 소점프 높이를 유지하고 풀 점프보다 낮다."""
    tap_peaks: list[float] = []
    full_peaks: list[float] = []
    for fps in (20, 60, 100, 144):
        dt = 1.0 / float(fps)

        # 풀 점프(jump_held 유지)
        sim_full = _make_sim()
        gy = _prepare_flat_arena(sim_full)
        _place_player_on_arena(sim_full, 0.5, float(gy), 0.5)
        peak_full = 0.0
        steps = int(round(1.0 / dt))
        for i in range(steps):
            sim_full.step(dt, InputState(jump_pressed=(i == 0), jump_held=True, camera_yaw_deg=0.0))
            peak_full = max(peak_full, sim_full.player.pos.y - float(gy))
        full_peaks.append(peak_full)

        # 단타 점프(첫 틱만 jump_pressed=True, 이후 jump_held=False)
        sim_tap = _make_sim()
        gy_t = _prepare_flat_arena(sim_tap)
        _place_player_on_arena(sim_tap, 0.5, float(gy_t), 0.5)
        peak_tap = 0.0
        for i in range(steps):
            sim_tap.step(dt, InputState(jump_pressed=(i == 0), jump_held=False, camera_yaw_deg=0.0))
            if i == 0:
                # 이륙 첫 틱은 속도 컷 면제
                assert sim_tap.player.vel.y > 6.5
            peak_tap = max(peak_tap, sim_tap.player.pos.y - float(gy_t))
        tap_peaks.append(peak_tap)
        assert peak_tap < peak_full - 0.5

    assert min(tap_peaks) >= 0.38
    assert max(tap_peaks) / min(tap_peaks) < 1.7


def test_emit_physics_cue_whitespace_rejection_and_fallbacks() -> None:
    """공백만 있는 PhysicsCue.kind는 거부되고 공백 material/color_hex는 기본값으로 대체된다."""
    sim = _make_sim()
    sim.emit_physics_cue(PhysicsCue(kind="   \t  ", pos=Vec3(1.0, 2.0, 3.0)))
    assert sim.consume_physics_cues() == []

    sim.emit_physics_cue(
        PhysicsCue(kind="  land  ", pos=Vec3(1.0, 2.0, 3.0), material="   ", color_hex=" \n ")
    )
    cues = sim.consume_physics_cues()
    assert len(cues) == 1
    assert cues[0].kind == "land"
    assert cues[0].material == "stone"
    assert cues[0].color_hex == "#CBD5E1"


def test_restore_snapshot_idempotent_on_dirty_engine() -> None:
    """기존 오염된 엔진 인스턴스에 restore_snapshot을 직접 호출해도 이전 컬렉션이 모두 비워진다."""
    clean_sim = _make_sim()
    clean_sim.chests.clear()
    clean_sim.gravestones.clear()
    clean_sim.claimed_landmarks.clear()
    clean_snap = clean_sim.export_snapshot()

    dirty = _make_sim()
    gy = _prepare_flat_arena(dirty)
    dirty.structures[(1, gy, 1)] = StructureInstance("st_dirty", "chest", 1, gy, 1)
    dirty.chests["st_dirty"] = [ItemStack("wood_log", 3)] + [None] * 19
    dirty.gravestones.append(GravestoneEntity("g_dirty", Vec3(1.0, float(gy), 1.0), [ItemStack("wood_log", 1)]))
    dirty.crops[(2, gy, 2)] = CropState("wheat", 2, gy, 2, growth=50.0, stage=1)
    dirty.vehicles["v_dirty"] = VehicleEntity("v_dirty", "minecart", Vec3(1.5, float(gy) + 0.1, 1.5))
    dirty.drops.append(DropEntity("d_dirty", "wood_log", 1, Vec3(1.5, float(gy), 1.5)))
    dirty.monsters.append(MonsterEntity("m_dirty", "slime", Vec3(2.5, float(gy), 2.5)))
    dirty.projectiles.append(ProjectileEntity("p_dirty", "player", Vec3(1.0, float(gy), 1.0), Vec3(1.0, 0.0, 0.0), 5, 1.0))
    dirty.claimed_landmarks.add("lm_dirty")
    dirty.active_chest_id = "st_dirty"

    persistence.restore_snapshot(dirty, clean_snap)
    assert dirty.structures == {}
    assert dirty.chests == {}
    assert dirty.gravestones == []
    assert dirty.crops == {}
    assert dirty.vehicles == {}
    assert dirty.drops == []
    assert dirty.monsters == []
    assert dirty.projectiles == []
    assert dirty.claimed_landmarks == set()
    assert dirty.active_chest_id is None


def test_nan_inf_mob_eviction_regular_raider_and_boss_and_kb_clamp() -> None:
    """일반(y=NaN)·습격대·보스 비유한 좌표 몬스터가 모두 제거되고 kb_vel 및 극단 play_seconds가 안전 처리된다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim)
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)

    m_nan_y = MonsterEntity("m_nan_y", "slime", Vec3(2.5, float("nan"), 0.5), hp=20.0, max_hp=20.0)
    m_raider = MonsterEntity("m_raid_inf", "goblin", Vec3(float("inf"), float(gy), 0.5), hp=40.0, max_hp=40.0, is_raider=True)
    b_nan = MonsterEntity("b_nan", "forest_guardian", Vec3(float("nan"), float(gy), 0.5), hp=420.0, max_hp=420.0)
    wisp_ok = MonsterEntity("m_wisp_ok", "crystal_wisp", Vec3(4.5, float(gy) + 0.5, 0.5), hp=50.0, max_hp=50.0, kb_vel_x=1e308)
    sim.monsters = [m_nan_y, m_raider, b_nan, wisp_ok]
    sim.play_seconds = 1e308

    bosses.update_monsters(sim, 0.05, [])
    assert m_nan_y not in sim.monsters
    assert m_raider not in sim.monsters
    assert b_nan not in sim.monsters
    assert wisp_ok in sim.monsters
    assert abs(wisp_ok.kb_vel_x) <= 64.0
    assert math.isfinite(wisp_ok.hover_offset)


def test_update_fishing_non_finite_timers_fail_closed() -> None:
    """update_fishing은 NaN/Inf/초대형 bite_timer·wait_timer에서 예외 없이 fail-closed 처리한다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim, radius=8)
    sim.world.set_block(3, gy - 1, 0, BlockId.WATER)
    sim.world.set_block(3, gy, 0, BlockId.AIR)
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)

    for bad_timer in (float("nan"), float("inf"), -float("inf")):
        lifestyle.handle_fishing_action(sim, [])
        sim.fishing.phase = "bite"
        sim.fishing.bite_timer = bad_timer
        lifestyle.update_fishing(sim, 0.05, [])
        assert sim.fishing.active is False

        lifestyle.handle_fishing_action(sim, [])
        sim.fishing.phase = "waiting"
        sim.fishing.wait_timer = bad_timer
        lifestyle.update_fishing(sim, 0.05, [])
        assert sim.fishing.active is False

    # 유한 초대형 bite_timer(1e308)는 60s 상한으로 클램프되어 OverflowError 없이 갱신
    lifestyle.handle_fishing_action(sim, [])
    sim.fishing.phase = "bite"
    sim.fishing.bite_timer = 1e308
    lifestyle.update_fishing(sim, 0.05, [])
    assert sim.fishing.active is True and sim.fishing.bite_timer <= 60.0


def test_hostile_projectiles_and_nan_ttl_drops_evicted() -> None:
    """극단 중력·항력·초고속 레이캐스트 DoS·NaN ttl 투사체와 NaN ttl 드랍이 즉시 안전 제거된다."""
    sim = _make_sim()
    gy = _prepare_flat_arena(sim)
    _place_player_on_arena(sim, 0.5, float(gy), 0.5)
    sim.projectiles = [
        ProjectileEntity("p_grav", "player", Vec3(1.5, float(gy) + 1.0, 0.5), Vec3(10.0, 0.0, 0.0), 10, 1.0, gravity=1e308),
        ProjectileEntity("p_drag", "player", Vec3(1.5, float(gy) + 1.0, 0.5), Vec3(10.0, 0.0, 0.0), 10, 1.0, drag=1e308),
        ProjectileEntity("p_dos", "player", Vec3(1.5, float(gy) + 1.0, 0.5), Vec3(1e6, 0.0, 0.0), 10, 1.0),
        ProjectileEntity("p_ttl_nan", "player", Vec3(1.5, float(gy) + 1.0, 0.5), Vec3(10.0, 0.0, 0.0), 10, float("nan")),
        ProjectileEntity("p_ttl_inf", "player", Vec3(1.5, float(gy) + 1.0, 0.5), Vec3(10.0, 0.0, 0.0), 10, float("inf")),
    ]
    t0 = time.monotonic()
    bosses.update_projectiles(sim, 0.05, [])
    elapsed = time.monotonic() - t0
    assert sim.projectiles == []
    assert elapsed < 0.2

    sim.drops = [
        DropEntity("d_ttl_nan", "wood_log", 1, Vec3(6.5, float(gy) + 0.5, 0.5), ttl=float("nan")),
        DropEntity("d_ttl_inf", "wood_log", 1, Vec3(6.5, float(gy) + 0.5, 0.5), ttl=float("inf")),
    ]
    bosses.update_drops(sim, 0.05, [])
    assert sim.drops == []


def test_rowboat_extreme_play_seconds_and_minecart_smooth_uphill_slope() -> None:
    """play_seconds=1e308 나룻배 무오버플로우 및 연속 오르막 레일 속도 상한·피치 단조성을 검증한다."""
    # 나룻배 play_seconds=1e308 OverflowError 방어
    sim_boat = _make_sim()
    _prepare_flat_arena(sim_boat, radius=10, floor_y=12)
    for dz in range(-2, 4):
        for dx in range(-2, 5):
            sim_boat.world.set_block(dx, 15, dz, BlockId.WATER)
    sim_boat.play_seconds = 1e308
    sim_boat.vehicles["rb_huge"] = VehicleEntity("rb_huge", "rowboat", Vec3(1.5, 15.85, 1.5), vel_x=5.0)
    transport.update_vehicles(sim_boat, 0.05)
    assert math.isfinite(sim_boat.vehicles["rb_huge"].pos.x)
    assert math.isfinite(sim_boat.vehicles["rb_huge"].speed)

    # 광산 수레 연속 오르막 레일: 속도 <= MINECART_UPHILL_MAX(9.5) & 피치 진동 없음
    sim_cart = _make_sim()
    gy = _prepare_flat_arena(sim_cart, radius=14, floor_y=12)
    for i in range(12):
        sim_cart.structures[(i, gy + i, 0)] = StructureInstance(f"up_{i}", "rail_track", i, gy + i, 0)
    cart = VehicleEntity("mc_up", "minecart", Vec3(0.5, float(gy) + 0.1, 0.5))
    sim_cart.vehicles[cart.vehicle_id] = cart
    sim_cart.player.riding_vehicle_id = cart.vehicle_id

    speeds: list[float] = []
    pitches: list[float] = []
    for _ in range(18):
        sim_cart.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0))
        speeds.append(cart.speed)
        pitches.append(cart.pitch_deg)
    assert max(speeds) <= transport.MINECART_UPHILL_MAX + 1e-6
    for idx in range(1, len(pitches)):
        assert pitches[idx] >= pitches[idx - 1] - 1e-6
    assert pitches[-1] > 24.0
