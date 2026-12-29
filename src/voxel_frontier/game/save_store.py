"""다중 월드 슬롯 JSON 델타 저장/불러오기 (원자적 교체 & 경로 경계 검증).

Spec: spec.md §12, §17
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import random
import re
import shutil
from typing import Any

from voxel_frontier.core.types import (
    CURRENT_SCHEMA_VERSION,
    ActionResult,
    ItemStack,
    StructureInstance,
    WorldMeta,
)
from voxel_frontier.data.catalog import tr
from voxel_frontier.world.chunk import sanitize_world_deltas


logger = logging.getLogger(__name__)
SLOT_ID_RE = re.compile(r"\A[a-zA-Z0-9_-]{1,40}\Z")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def sanitize_slot_id(raw_name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw_name.strip().lower()).strip("_-")
    if not cleaned:
        cleaned = f"world_{random.randint(1000, 9999)}"
    return cleaned[:36]


@dataclass(slots=True)
class WorldSnapshot:
    player: dict[str, Any]
    deltas: dict[str, dict[str, int]] = field(default_factory=dict)
    structures: list[StructureInstance] = field(default_factory=list)
    chests: dict[str, list[ItemStack | None]] = field(default_factory=dict)
    gravestones: list[dict[str, Any]] = field(default_factory=list)
    crops: list[dict[str, Any]] = field(default_factory=list)
    vehicles: list[dict[str, Any]] = field(default_factory=list)
    claimed_landmarks: list[str] = field(default_factory=list)
    day_night_state: dict[str, Any] | None = None
    drops: list[dict[str, Any]] = field(default_factory=list)
    active_boss: dict[str, Any] | None = None
    riding_vehicle_id: str | None = None
    elite_camps: dict[str, dict[str, Any]] = field(default_factory=dict)
    active_bosses: list[dict[str, Any]] = field(default_factory=list)
    active_boss_escorts: list[dict[str, Any]] = field(default_factory=list)


def _stage_tmp_text(path: Path, text: str) -> Path:
    """대상 및 임시 파일의 심볼릭 링크를 검증한 뒤 UTF-8 임시 파일을 기록·동기화한다."""
    if path.is_symlink():
        raise ValueError(f"심볼릭 링크 대상에 쓸 수 없습니다: {path.name!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    if tmp_path.is_symlink():
        raise ValueError(f"심볼릭 링크 임시 파일에 쓸 수 없습니다: {tmp_path.name!r}")
    opened = False
    try:
        with tmp_path.open("w", encoding="utf-8") as fp:
            opened = True
            fp.write(text)
            fp.flush()
            os.fsync(fp.fileno())
    except BaseException:
        if opened:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return tmp_path


def _atomic_write_text(path: Path, text: str) -> None:
    tmp_path = _stage_tmp_text(path, text)
    try:
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    _atomic_write_text(path, text)


class SaveStore:
    def __init__(self, saves_root: Path | str) -> None:
        raw_root = Path(saves_root)
        if raw_root.is_symlink():
            raise ValueError(f"심볼릭 링크 저장 루트 디렉터리는 허용되지 않습니다: {saves_root!r}")
        self.root = raw_root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _slot_dir(self, slot_id: str) -> Path:
        if not isinstance(slot_id, str) or not SLOT_ID_RE.fullmatch(slot_id):
            raise ValueError(f"유효하지 않은 slot_id: {slot_id!r}")
        raw_target = self.root / slot_id
        if raw_target.is_symlink():
            raise ValueError(f"심볼릭 링크 슬롯 디렉터리는 허용되지 않습니다: {slot_id!r}")
        target = raw_target.resolve()
        if target.parent != self.root or not target.is_relative_to(self.root):
            raise ValueError(f"허용된 저장 디렉터리 외부 경로: {slot_id!r}")
        return target

    def _safe_slot_file(self, slot_dir: Path, filename: str) -> Path:
        raw_path = slot_dir / filename
        if raw_path.is_symlink():
            raise ValueError(f"심볼릭 링크 세이브 파일은 허용되지 않습니다: {filename!r}")
        resolved = raw_path.resolve()
        if resolved.parent != slot_dir or not resolved.is_relative_to(self.root):
            raise ValueError(f"허용된 슬롯 외부 파일 경로: {filename!r}")
        return resolved

    def list_slots(self) -> list[WorldMeta]:
        metas: list[WorldMeta] = []
        if not self.root.exists():
            return metas
        for child in self.root.iterdir():
            if child.is_symlink() or not child.is_dir() or not SLOT_ID_RE.fullmatch(child.name):
                continue
            try:
                slot_dir = self._slot_dir(child.name)
                meta_path = self._safe_slot_file(slot_dir, "meta.json")
                if not meta_path.is_file():
                    continue
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                meta = WorldMeta.from_dict(data)
                if meta.slot_id != child.name:
                    logger.warning("슬롯 ID 불일치로 슬롯을 건너뜁니다: dir=%s meta=%s", child.name, meta.slot_id)
                    continue
                metas.append(meta)
            except (OSError, json.JSONDecodeError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
                logger.warning("손상되었거나 허용되지 않은 슬롯을 건너뜁니다: %s", child.name)
                continue
        metas.sort(key=lambda m: m.updated_at, reverse=True)
        return metas

    def create_world(self, world_name: str, seed: int | None = None) -> WorldMeta:
        clean_name = world_name.strip() or tr("world.default_name")
        base_id = sanitize_slot_id(clean_name)
        slot_id = base_id
        suffix = 1
        while (self.root / slot_id).exists() or (self.root / slot_id).is_symlink():
            slot_id = f"{base_id[:32]}_{suffix}"
            suffix += 1
        if seed is None:
            seed = random.randint(1, 999_999)
        now = _now_iso()
        meta = WorldMeta(
            schema_version=CURRENT_SCHEMA_VERSION,
            slot_id=slot_id,
            world_name=clean_name,
            seed=int(seed),
            created_at=now,
            updated_at=now,
            day_number=1,
            time_of_day=0.15,
            play_seconds=0.0,
        )
        slot_dir = self._slot_dir(slot_id)
        _atomic_write_json(self._safe_slot_file(slot_dir, "meta.json"), meta.to_dict())
        return meta

    def save_world(self, meta: WorldMeta, snapshot: WorldSnapshot) -> ActionResult:
        try:
            slot_dir = self._slot_dir(meta.slot_id)
            meta_path = self._safe_slot_file(slot_dir, "meta.json")
            player_path = self._safe_slot_file(slot_dir, "player.json")
            delta_path = self._safe_slot_file(slot_dir, "world_delta.json")
            target_paths = (meta_path, player_path, delta_path)
            tmp_paths = tuple(p.with_suffix(p.suffix + ".tmp") for p in target_paths)
            # 어떤 임시 파일도 생성·기록하기 전에 세 대상 및 임시 파일의 심볼릭 링크 여부를 먼저 검증한다.
            for target_path, tmp_path in zip(target_paths, tmp_paths):
                if target_path.is_symlink():
                    raise ValueError(f"심볼릭 링크 대상에 쓸 수 없습니다: {target_path.name!r}")
                if tmp_path.is_symlink():
                    raise ValueError(f"심볼릭 링크 임시 파일에 쓸 수 없습니다: {tmp_path.name!r}")
            # 디스크 쓰기 및 원본 meta 변경 전에 세 파일 페이로드를 모두 직렬화·검증한다.
            new_updated_at = _now_iso()
            meta_payload = meta.to_dict()
            meta_payload["updated_at"] = new_updated_at
            meta_payload["schema_version"] = CURRENT_SCHEMA_VERSION
            delta_payload = {
                "schema_version": CURRENT_SCHEMA_VERSION,
                "deltas": snapshot.deltas,
                "structures": [s.to_dict() for s in snapshot.structures],
                "chests": {
                    sid: [it.to_dict() if it else None for it in slots]
                    for sid, slots in snapshot.chests.items()
                },
                "gravestones": snapshot.gravestones,
                "crops": snapshot.crops,
                "vehicles": snapshot.vehicles,
                "claimed_landmarks": snapshot.claimed_landmarks,
                "day_night_state": snapshot.day_night_state,
                "drops": snapshot.drops,
                "active_boss": snapshot.active_boss,
                "active_bosses": snapshot.active_bosses,
                "active_boss_escorts": snapshot.active_boss_escorts,
                "riding_vehicle_id": snapshot.riding_vehicle_id,
                "elite_camps": snapshot.elite_camps,
            }
            meta_text = json.dumps(meta_payload, ensure_ascii=False, indent=2, allow_nan=False)
            player_text = json.dumps(snapshot.player, ensure_ascii=False, indent=2, allow_nan=False)
            delta_text = json.dumps(delta_payload, ensure_ascii=False, indent=2, allow_nan=False)
            # 1단계: 세 임시 파일을 모두 기록·동기화하고 실패 시 생성된 임시 파일을 정리한다.
            staged: list[tuple[Path, Path]] = []
            committed_count = 0
            try:
                for target_path, text in zip(target_paths, (meta_text, player_text, delta_text)):
                    staged_tmp = _stage_tmp_text(target_path, text)
                    staged.append((staged_tmp, target_path))
                # 2단계: 세 임시 파일이 모두 준비된 뒤에만 원본 파일을 원자적으로 교체한다.
                for staged_tmp, target_path in staged:
                    os.replace(staged_tmp, target_path)
                    committed_count += 1
            except BaseException:
                for staged_tmp, _ in staged[committed_count:]:
                    try:
                        staged_tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                raise
            meta.updated_at = new_updated_at
            meta.schema_version = CURRENT_SCHEMA_VERSION
        except (OSError, ValueError, TypeError, OverflowError, RecursionError) as exc:
            return ActionResult(False, str(exc))
        return ActionResult(True, data={"slot_id": meta.slot_id})

    def load_world(self, slot_id: str) -> tuple[WorldMeta, WorldSnapshot | None] | None:
        try:
            slot_dir = self._slot_dir(slot_id)
            meta_path = self._safe_slot_file(slot_dir, "meta.json")
            player_path = self._safe_slot_file(slot_dir, "player.json")
            delta_path = self._safe_slot_file(slot_dir, "world_delta.json")
        except ValueError as exc:
            logger.warning("허용되지 않은 슬롯 경로 거부(%s): %s", slot_id, exc)
            return None
        if not meta_path.is_file():
            return None
        try:
            raw_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta = WorldMeta.from_dict(raw_meta)
            if meta.slot_id != slot_id:
                raise ValueError(f"meta.json slot_id 불일치: expected={slot_id!r}, actual={meta.slot_id!r}")
            if not player_path.is_file():
                return meta, None
            player_data = json.loads(player_path.read_text(encoding="utf-8"))
            if not isinstance(player_data, dict):
                raise ValueError("player.json 형식이 dict가 아닙니다.")
            deltas: dict[str, dict[str, int]] = {}
            structures: list[StructureInstance] = []
            chests: dict[str, list[ItemStack | None]] = {}
            gravestones: list[dict[str, Any]] = []
            crops: list[dict[str, Any]] = []
            vehicles: list[dict[str, Any]] = []
            claimed_landmarks: list[str] = []
            day_night_state: dict[str, Any] | None = None
            drops: list[dict[str, Any]] = []
            active_boss: dict[str, Any] | None = None
            active_bosses: list[dict[str, Any]] = []
            active_boss_escorts: list[dict[str, Any]] = []
            riding_vehicle_id: str | None = None
            elite_camps: dict[str, dict[str, Any]] = {}
            if delta_path.is_file():
                raw_delta = json.loads(delta_path.read_text(encoding="utf-8"))
                if not isinstance(raw_delta, dict):
                    raise ValueError("world_delta.json 형식이 dict가 아닙니다.")
                raw_dmap = raw_delta.get("deltas", {})
                if isinstance(raw_dmap, dict):
                    deltas = sanitize_world_deltas(raw_dmap)
                raw_structs = raw_delta.get("structures", [])
                if isinstance(raw_structs, list):
                    for s in raw_structs:
                        try:
                            structures.append(StructureInstance.from_dict(s))
                        except (KeyError, TypeError, ValueError, OverflowError):
                            continue
                raw_chests = raw_delta.get("chests", {})
                if isinstance(raw_chests, dict):
                    for sid, slots in raw_chests.items():
                        if isinstance(slots, list):
                            parsed_slots: list[ItemStack | None] = []
                            for it in slots:
                                try:
                                    parsed_slots.append(ItemStack.from_dict(it))
                                except (KeyError, TypeError, ValueError, OverflowError):
                                    parsed_slots.append(None)
                            chests[str(sid)] = parsed_slots
                raw_graves = raw_delta.get("gravestones", [])
                if isinstance(raw_graves, list):
                    gravestones = [g for g in raw_graves if isinstance(g, dict)]
                raw_crops = raw_delta.get("crops", [])
                if isinstance(raw_crops, list):
                    crops = [c for c in raw_crops if isinstance(c, dict)]
                raw_vehicles = raw_delta.get("vehicles", [])
                if isinstance(raw_vehicles, list):
                    vehicles = [v for v in raw_vehicles if isinstance(v, dict)]
                raw_claims = raw_delta.get("claimed_landmarks", [])
                if isinstance(raw_claims, list):
                    claimed_landmarks = [str(x) for x in raw_claims if isinstance(x, str)]
                # 신규 확장 필드는 구버전(v1/v2/v3) 세이브에서 누락되거나 변조되어도 안전하게 기본값 처리
                raw_dn = raw_delta.get("day_night_state")
                if isinstance(raw_dn, dict):
                    day_night_state = raw_dn
                raw_drops = raw_delta.get("drops", [])
                if isinstance(raw_drops, list):
                    drops = [d for d in raw_drops if isinstance(d, dict)]
                raw_boss = raw_delta.get("active_boss")
                if isinstance(raw_boss, dict):
                    active_boss = raw_boss
                raw_bosses = raw_delta.get("active_bosses", [])
                if isinstance(raw_bosses, list):
                    active_bosses = [b for b in raw_bosses[:16] if isinstance(b, dict)]
                raw_escorts = raw_delta.get("active_boss_escorts", [])
                if isinstance(raw_escorts, list):
                    active_boss_escorts = [e for e in raw_escorts[:48] if isinstance(e, dict)]
                raw_ride = raw_delta.get("riding_vehicle_id")
                if isinstance(raw_ride, str):
                    clean_ride = raw_ride.strip()
                    riding_vehicle_id = clean_ride or None
                raw_camps = raw_delta.get("elite_camps")
                if isinstance(raw_camps, dict):
                    elite_camps = {
                        str(k): v
                        for k, v in raw_camps.items()
                        if isinstance(k, str) and isinstance(v, dict)
                    }
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError, OverflowError, RecursionError) as exc:
            logger.warning("세이브 로드 실패(%s): %s", slot_id, exc)
            return None
        snapshot = WorldSnapshot(
            player=player_data,
            deltas=deltas,
            structures=structures,
            chests=chests,
            gravestones=gravestones,
            crops=crops,
            vehicles=vehicles,
            claimed_landmarks=claimed_landmarks,
            day_night_state=day_night_state,
            drops=drops,
            active_boss=active_boss,
            riding_vehicle_id=riding_vehicle_id,
            elite_camps=elite_camps,
            active_bosses=active_bosses,
            active_boss_escorts=active_boss_escorts,
        )
        return meta, snapshot

    def delete_world(self, slot_id: str) -> bool:
        try:
            slot_dir = self._slot_dir(slot_id)
        except ValueError:
            return False
        if not slot_dir.exists() or slot_dir.is_symlink() or not slot_dir.is_dir():
            return False
        shutil.rmtree(slot_dir)
        return True
