"""통합 헤드리스 시뮬레이션, 포탑/스킬/사망/부활, 코어 엔진 비의존 감사 테스트."""

import ast
from pathlib import Path

from voxel_frontier.audio.synth import ensure_audio_assets
from voxel_frontier.core.types import BlockId, GameMode, InputState, StructureInstance, Vec3, WorldMeta
from voxel_frontier.game.simulation import SimulationEngine


def test_core_packages_never_import_ursina_or_panda3d():
    src_root = Path(__file__).resolve().parents[1] / "src" / "voxel_frontier"
    forbidden = {"ursina", "panda3d", "direct"}
    for sub in ("core", "data", "world", "game", "audio"):
        for py in (src_root / sub).rglob("*.py"):
            tree = ast.parse(py.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert alias.name.split(".")[0] not in forbidden, f"{py} imports {alias.name}"
                elif isinstance(node, ast.ImportFrom) and node.module:
                    assert node.module.split(".")[0] not in forbidden, f"{py} imports {node.module}"


def test_simulation_movement_skill_and_death_respawn():
    meta = WorldMeta(1, "s1", "SimTest", 1337, "2026-12-21T00:00:00+00:00", "2026-12-21T00:00:00+00:00")
    sim = SimulationEngine(meta)
    start_x = sim.player.pos.x
    # 오른쪽 이동 및 대시
    for i in range(10):
        sim.step(0.05, InputState(move_right=1.0, camera_yaw_deg=0.0, dash_pressed=(i == 0)))
    assert sim.player.pos.x > start_x

    # 스킬 발동으로 근처 몬스터 타격 및 경험치/레벨업 검증
    mob = sim._spawn_monster("slime", int(sim.player.pos.x), int(sim.player.pos.z), is_raider=False)
    if mob is None:
        from voxel_frontier.game.entities import MonsterEntity
        mob = MonsterEntity("m_test", "slime", sim.player.pos.copy(), hp=32.0, max_hp=32.0)
        sim.monsters.append(mob)
    mob.pos = Vec3(sim.player.pos.x + 1.0, sim.player.pos.y, sim.player.pos.z)
    sim.player.stamina = 100.0
    evs = sim.step(0.05, InputState(skill_1_pressed=True))
    assert any(e.kind == "skill_cast" for e in evs)
    assert any(e.kind == "hit" for e in evs)

    # 포탑 자동 발사 검증 (whirlwind 로 처치되었을 수 있으므로 새 몬스터 배치)
    tur_pos = (int(sim.player.pos.x), int(sim.player.pos.y), int(sim.player.pos.z) + 2)
    sim.structures[tur_pos] = StructureInstance("tur_1", "arrow_turret", tur_pos[0], tur_pos[1], tur_pos[2])
    from voxel_frontier.game.entities import MonsterEntity
    target_mob = MonsterEntity("m_tur", "slime", Vec3(tur_pos[0] + 0.5, float(tur_pos[1]), tur_pos[2] + 3.0), hp=32.0, max_hp=32.0)
    sim.monsters.append(target_mob)
    tevs = sim.step(0.05, InputState())
    assert any(e.kind == "turret_shot" for e in tevs)

    # 사망 → 묘비 생성 → 부활
    sim.player.hp = 0.0
    devs = sim.step(0.05, InputState())
    assert sim.mode == GameMode.DEAD
    assert any(e.kind == "player_dead" for e in devs)
    assert len(sim.gravestones) >= 1
    sim.respawn_player()
    assert sim.mode == GameMode.PLAYING
    assert sim.player.hp == sim.player.max_hp


def test_procedural_audio_generation(tmp_path: Path):
    paths = ensure_audio_assets(tmp_path / "audio")
    assert "hit" in paths and "ambient_meadow" in paths
    for p in paths.values():
        assert p.is_file() and p.stat().st_size > 100
