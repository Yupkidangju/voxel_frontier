"""복셀 캐릭터·몬스터·무기 스윙·투사체·드랍·파티클·건축 고스트 프리뷰 렌더러.

Spec: designs.md §5 타격 피드백·모션
"""

from __future__ import annotations

import math
import random

from ursina import Entity, Text, Vec3 as UVec3, color, destroy

from voxel_frontier.core.events import GameEvent
from voxel_frontier.data.catalog import ENEMIES, ITEMS
from voxel_frontier.game.entities import MonsterEntity
from voxel_frontier.game.simulation import SimulationEngine


class _Particle:
    __slots__ = ("ent", "vx", "vy", "vz", "ttl")

    def __init__(self, ent: Entity, vx: float, vy: float, vz: float, ttl: float) -> None:
        self.ent = ent
        self.vx = vx
        self.vy = vy
        self.vz = vz
        self.ttl = ttl


class _FloatingText:
    __slots__ = ("ent", "ttl", "vy")

    def __init__(self, ent: Text, ttl: float) -> None:
        self.ent = ent
        self.ttl = ttl
        self.vy = 1.6


class EntityRenderer:
    def __init__(self) -> None:
        self.root = Entity(name="entity_root")
        self.hero = self._build_hero()
        self.hero.enabled = False
        self.mob_nodes: dict[str, Entity] = {}
        self.vehicle_nodes: dict[str, Entity] = {}
        self.proj_nodes: dict[str, Entity] = {}
        self.drop_nodes: dict[str, Entity] = {}
        self.particles: list[_Particle] = []
        self.float_texts: list[_FloatingText] = []

        self.bobber = Entity(parent=self.root, model="cube", color=color.hex("#EF4444"), scale=(0.22, 0.28, 0.22), enabled=False, unlit=True)

        self.ghost_box = Entity(
            parent=self.root,
            model="cube",
            color=color.rgba32(56, 224, 148, 110),
            scale=(1.02, 1.02, 1.02),
            enabled=False,
        )
        self.ghost_box.setTransparency(True)

        self.target_outline = Entity(
            parent=self.root,
            model="cube",
            color=color.rgba32(255, 255, 255, 65),
            scale=(1.03, 1.03, 1.03),
            enabled=False,
        )
        self.target_outline.setTransparency(True)

        self._swing_timer = 0.0
        self._swing_dir = 1.0
        self._walk_phase = 0.0

    def _build_hero(self) -> Entity:
        root = Entity(parent=self.root)
        # 발 원점 기준 복셀 용사
        self._hero_leg_l = Entity(parent=root, model="cube", color=color.hex("#334155"), scale=(0.22, 0.56, 0.22), position=(-0.14, 0.28, 0))
        self._hero_leg_r = Entity(parent=root, model="cube", color=color.hex("#334155"), scale=(0.22, 0.56, 0.22), position=(0.14, 0.28, 0))
        Entity(parent=root, model="cube", color=color.hex("#2563EB"), scale=(0.56, 0.62, 0.34), position=(0, 0.86, 0))
        Entity(parent=root, model="cube", color=color.hex("#EAB308"), scale=(0.60, 0.12, 0.38), position=(0, 0.62, 0))
        # 배낭
        Entity(parent=root, model="cube", color=color.hex("#92400E"), scale=(0.44, 0.46, 0.22), position=(0, 0.90, -0.24))
        # 머리 / 눈
        Entity(parent=root, model="cube", color=color.hex("#FDE68A"), scale=(0.50, 0.50, 0.50), position=(0, 1.42, 0))
        Entity(parent=root, model="cube", color=color.hex("#1E293B"), scale=(0.52, 0.18, 0.52), position=(0, 1.62, 0))
        Entity(parent=root, model="cube", color=color.hex("#0F172A"), scale=(0.08, 0.08, 0.05), position=(-0.11, 1.42, 0.25))
        Entity(parent=root, model="cube", color=color.hex("#0F172A"), scale=(0.08, 0.08, 0.05), position=(0.11, 1.42, 0.25))
        # 무기 피벗
        self._weapon_pivot = Entity(parent=root, position=(0.34, 0.96, 0.12))
        self._weapon_blade = Entity(parent=self._weapon_pivot, model="cube", color=color.hex("#E2E8F0"), scale=(0.12, 0.14, 1.05), position=(0, 0, 0.52))
        return root

    def _build_monster_entity(self, mob: MonsterEntity) -> Entity:
        edef = ENEMIES[mob.enemy_id]
        root = Entity(parent=self.root, position=(mob.pos.x, mob.pos.y, mob.pos.z))
        sx, sy, sz = edef.size
        base_col = color.hex(edef.body_color)
        body = Entity(parent=root, model="cube", color=base_col, scale=(sx, sy, sz), position=(0, sy * 0.5, 0))
        # 눈 포인트
        eye_c = color.hex("#FACC15") if edef.is_boss else (color.hex("#F43F5E") if mob.is_raider else color.hex("#0F172A"))
        Entity(parent=root, model="cube", color=eye_c, scale=(0.14 if edef.is_boss else 0.12, 0.14 if edef.is_boss else 0.12, 0.06), position=(-sx * 0.2, sy * 0.68, sz * 0.5 + 0.02))
        Entity(parent=root, model="cube", color=eye_c, scale=(0.14 if edef.is_boss else 0.12, 0.14 if edef.is_boss else 0.12, 0.06), position=(sx * 0.2, sy * 0.68, sz * 0.5 + 0.02))
        if edef.is_boss:
            Entity(parent=root, model="cube", color=color.hex("#FACC15"), scale=(sx * 0.65, 0.26, sz * 0.65), position=(0, sy + 0.16, 0), unlit=True)
            root._hp_bar = None  # type: ignore[attr-defined]
        else:
            hp_root = Entity(parent=root, position=(0, sy + 0.35, 0), billboard=True, enabled=False)
            Entity(parent=hp_root, model="quad", color=color.hex("#0F172A"), scale=(0.92, 0.12), position=(0, 0, 0.01), unlit=True)
            hp_fill = Entity(parent=hp_root, model="quad", color=color.hex("#EF4444"), scale=(0.86, 0.08), position=(-0.43, 0, 0.0), origin=(-0.5, 0), unlit=True)
            root._hp_bar = (hp_root, hp_fill)  # type: ignore[attr-defined]
        root._body = body  # type: ignore[attr-defined]
        root._base_color = base_col  # type: ignore[attr-defined]
        return root

    def _build_vehicle_entity(self, kind: str) -> Entity:
        root = Entity(parent=self.root)
        if kind == "minecart":
            Entity(parent=root, model="cube", color=color.hex("#475569"), scale=(0.95, 0.58, 1.25), position=(0, 0.36, 0))
            Entity(parent=root, model="cube", color=color.hex("#1E293B"), scale=(0.76, 0.32, 1.02), position=(0, 0.52, 0))
        else:
            Entity(parent=root, model="cube", color=color.hex("#92400E"), scale=(1.15, 0.36, 1.95), position=(0, 0.18, 0))
            Entity(parent=root, model="cube", color=color.hex("#B47B44"), scale=(0.95, 0.14, 0.36), position=(0, 0.40, 0))
        return root

    def clear(self) -> None:
        self.hero.enabled = False
        self.bobber.enabled = False
        self.ghost_box.enabled = False
        self.target_outline.enabled = False
        for d in (self.mob_nodes, self.vehicle_nodes, self.proj_nodes, self.drop_nodes):
            for ent in d.values():
                destroy(ent)
            d.clear()
        for pt in self.particles:
            destroy(pt.ent)
        self.particles.clear()
        for ft in self.float_texts:
            destroy(ft.ent)
        self.float_texts.clear()

    def handle_events(self, events: list[GameEvent]) -> None:
        for ev in events:
            if ev.kind == "attack_swing":
                self._swing_timer = 0.18
                self._swing_dir = -1.0 if (ev.payload.get("combo_step", 0) % 2 == 1) else 1.0
            elif ev.kind == "hit":
                pos = ev.payload["pos"]
                dmg = ev.payload["damage"]
                is_crit = ev.payload.get("is_crit", False)
                self._spawn_burst(pos[0], pos[1] + 0.8, pos[2], "#FDE047" if is_crit else "#F8FAFC", 7)
                self._spawn_damage_text(pos[0], pos[1] + 1.4, pos[2], str(dmg), is_crit)
            elif ev.kind == "block_broken":
                x, y, z = ev.payload["x"], ev.payload["y"], ev.payload["z"]
                self._spawn_burst(x + 0.5, y + 0.5, z + 0.5, "#CBD5E1", 6)
            elif ev.kind == "dash":
                pos = ev.payload["pos"]
                self._spawn_burst(pos[0], pos[1] + 0.4, pos[2], "#60A5FA", 6)
            elif ev.kind == "skill_cast":
                pos = ev.payload["pos"]
                sid = ev.payload["skill_id"]
                col = "#38BDF8" if sid == "whirlwind" else ("#F97316" if sid == "ground_slam" else "#4ADE80")
                self._spawn_burst(pos[0], pos[1] + 0.5, pos[2], col, 14)
            elif ev.kind == "level_up":
                self._spawn_burst(self.hero.x, self.hero.y + 1.0, self.hero.z, "#FACC15", 18)
            elif ev.kind in ("fishing_bite", "fishing_catch"):
                pos = ev.payload["pos"]
                self._spawn_burst(pos[0], pos[1] + 0.2, pos[2], "#38BDF8", 10)
            elif ev.kind == "crop_harvest":
                x, y, z = ev.payload["x"], ev.payload["y"], ev.payload["z"]
                self._spawn_burst(x + 0.5, y + 0.4, z + 0.5, "#FACC15", 10)
            elif ev.kind == "trap_trigger":
                x, y, z = ev.payload["x"], ev.payload["y"], ev.payload["z"]
                col = "#22C55E" if ev.payload.get("kind") == "slow_trap" else "#EF4444"
                self._spawn_burst(x + 0.5, y + 0.2, z + 0.5, col, 6)
            elif ev.kind in ("boss_spawn", "boss_aoe", "boss_defeated"):
                pos = ev.payload["pos"]
                self._spawn_burst(pos[0], pos[1] + 0.8, pos[2], "#A855F7" if ev.kind == "boss_spawn" else "#F43F5E", 20)
            elif ev.kind == "teleport":
                pos = ev.payload["target"]
                self._spawn_burst(pos[0], pos[1] + 0.8, pos[2], "#38E0F0", 16)

    def _spawn_burst(self, x: float, y: float, z: float, hex_col: str, count: int) -> None:
        if len(self.particles) > 70:
            return
        c = color.hex(hex_col)
        for _ in range(count):
            ent = Entity(parent=self.root, model="cube", color=c, scale=0.14, position=(x, y, z), unlit=True)
            ang = random.uniform(0.0, math.tau)
            spd = random.uniform(1.8, 4.6)
            self.particles.append(_Particle(ent, math.cos(ang) * spd, random.uniform(2.0, 4.8), math.sin(ang) * spd, random.uniform(0.24, 0.48)))

    def _spawn_damage_text(self, x: float, y: float, z: float, txt: str, is_crit: bool) -> None:
        if len(self.float_texts) > 20:
            return
        t = Text(
            text=txt,
            parent=self.root,
            position=(x + random.uniform(-0.2, 0.2), y, z + random.uniform(-0.2, 0.2)),
            scale=12 if is_crit else 9,
            color=color.hex("#FACC15") if is_crit else color.hex("#F8FAFC"),
            billboard=True,
            unlit=True,
        )
        self.float_texts.append(_FloatingText(t, 0.65))

    def sync(
        self,
        sim: SimulationEngine,
        dt: float,
        target_block: tuple[int, int, int] | None,
        place_block: tuple[int, int, int] | None,
    ) -> None:
        p = sim.player
        self.hero.enabled = True
        self.hero.position = (p.pos.x, p.pos.y, p.pos.z)
        yaw = math.degrees(math.atan2(p.facing_x, p.facing_z))
        self.hero.rotation_y = yaw

        # 걷기 다리 스윙
        spd = math.hypot(p.vel.x, p.vel.z)
        if spd > 0.3:
            self._walk_phase += dt * spd * 2.2
            swing = math.sin(self._walk_phase) * 30.0
        else:
            swing = 0.0
        self._hero_leg_l.rotation_x = swing
        self._hero_leg_r.rotation_x = -swing

        # 무기 색상 / 스윙 애니메이션
        active = sim.active_item_stack()
        if active and active.item_id in ITEMS:
            self._weapon_blade.color = color.hex(ITEMS[active.item_id].color_hex)
        if self._swing_timer > 0.0:
            self._swing_timer = max(0.0, self._swing_timer - dt)
            prog = 1.0 - self._swing_timer / 0.18
            self._weapon_pivot.rotation_y = self._swing_dir * (-65.0 + prog * 135.0)
        else:
            self._weapon_pivot.rotation_y = 0.0

        # 피격 무적 깜빡임
        self.hero.visible = not (p.hit_inv_timer > 0.0 and int(p.hit_inv_timer * 20) % 2 == 0)

        # 타겟 아웃라인 / 건축 고스트
        if p.build_mode and place_block is not None:
            bx, by, bz = place_block
            self.ghost_box.enabled = True
            self.ghost_box.position = (bx + 0.5, by + 0.5, bz + 0.5)
            valid = (not sim.world.is_solid(bx, by, bz)) and ((bx, by, bz) not in sim.structures)
            self.ghost_box.color = color.rgba32(56, 224, 148, 120) if valid else color.rgba32(239, 68, 68, 120)
            self.target_outline.enabled = False
        elif target_block is not None:
            tx, ty, tz = target_block
            self.target_outline.enabled = True
            self.target_outline.position = (tx + 0.5, ty + 0.5, tz + 0.5)
            self.ghost_box.enabled = False
        else:
            self.target_outline.enabled = False
            self.ghost_box.enabled = False

        # 탈것(광산 수레/나룻배) 동기화
        v_ids = set(sim.vehicles.keys())
        for vid in list(self.vehicle_nodes.keys()):
            if vid not in v_ids:
                destroy(self.vehicle_nodes.pop(vid))
        for veh in sim.vehicles.values():
            ent = self.vehicle_nodes.get(veh.vehicle_id)
            if ent is None:
                ent = self._build_vehicle_entity(veh.kind)
                self.vehicle_nodes[veh.vehicle_id] = ent
            ent.position = (veh.pos.x, veh.pos.y, veh.pos.z)
            ent.rotation_y = veh.yaw

        # 낚시 찌 동기화
        if sim.fishing.active and sim.fishing.bobber_pos is not None:
            bp = sim.fishing.bobber_pos
            self.bobber.enabled = True
            bob = 0.22 * math.sin(self._walk_phase * 2.5 + sim.play_seconds * 12.0) if sim.fishing.phase == "bite" else 0.04 * math.sin(sim.play_seconds * 3.0)
            self.bobber.position = (bp.x, bp.y + bob, bp.z)
            self.bobber.color = color.hex("#FACC15") if sim.fishing.phase == "bite" else color.hex("#EF4444")
        else:
            self.bobber.enabled = False

        # 몬스터 동기화
        m_ids = {m.entity_id for m in sim.monsters}
        for mid in list(self.mob_nodes.keys()):
            if mid not in m_ids:
                destroy(self.mob_nodes.pop(mid))
        for mob in sim.monsters:
            ent = self.mob_nodes.get(mob.entity_id)
            if ent is None:
                ent = self._build_monster_entity(mob)
                self.mob_nodes[mob.entity_id] = ent
            ent.position = (mob.pos.x, mob.pos.y, mob.pos.z)
            ent.rotation_y = math.degrees(math.atan2(mob.facing_x, mob.facing_z))
            body = ent._body  # type: ignore[attr-defined]
            body.color = color.white if mob.hurt_flash > 0.0 else ent._base_color  # type: ignore[attr-defined]
            hp_bar = getattr(ent, "_hp_bar", None)
            if hp_bar is not None:
                hp_root, hp_fill = hp_bar
                if mob.hp < mob.max_hp:
                    hp_root.enabled = True
                    hp_fill.scale_x = 0.86 * max(0.0, min(1.0, mob.hp / max(1.0, mob.max_hp)))
                else:
                    hp_root.enabled = False

        # 투사체 동기화
        p_ids = {pr.proj_id for pr in sim.projectiles}
        for pid in list(self.proj_nodes.keys()):
            if pid not in p_ids:
                destroy(self.proj_nodes.pop(pid))
        for pr in sim.projectiles:
            ent = self.proj_nodes.get(pr.proj_id)
            if ent is None:
                ent = Entity(parent=self.root, model="cube", color=color.hex(pr.color_hex), scale=(0.24, 0.24, 0.42), unlit=True)
                self.proj_nodes[pr.proj_id] = ent
            ent.position = (pr.pos.x, pr.pos.y, pr.pos.z)

        # 드랍 아이템 동기화
        d_ids = {d.drop_id for d in sim.drops}
        for did in list(self.drop_nodes.keys()):
            if did not in d_ids:
                destroy(self.drop_nodes.pop(did))
        for d in sim.drops:
            ent = self.drop_nodes.get(d.drop_id)
            if ent is None:
                c = ITEMS[d.item_id].color_hex if d.item_id in ITEMS else "#F8FAFC"
                ent = Entity(parent=self.root, model="cube", color=color.hex(c), scale=0.30, unlit=True)
                self.drop_nodes[d.drop_id] = ent
            ent.position = (d.pos.x, d.pos.y + 0.14 * math.sin(d.bob_phase), d.pos.z)
            ent.rotation_y = (d.bob_phase * 55.0) % 360.0

        # 파티클 및 플로팅 텍스트 갱신
        for pt in list(self.particles):
            pt.ttl -= dt
            if pt.ttl <= 0.0:
                destroy(pt.ent)
                self.particles.remove(pt)
                continue
            pt.vy -= 11.0 * dt
            pt.ent.position += UVec3(pt.vx * dt, pt.vy * dt, pt.vz * dt)
            pt.ent.scale = max(0.02, pt.ttl * 0.35)

        for ft in list(self.float_texts):
            ft.ttl -= dt
            if ft.ttl <= 0.0:
                destroy(ft.ent)
                self.float_texts.remove(ft)
                continue
            ft.ent.y += ft.vy * dt
