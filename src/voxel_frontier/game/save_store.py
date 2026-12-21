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

from voxel_frontier.core.types import ActionResult, ItemStack, StructureInstance, WorldMeta


logger = logging.getLogger(__name__)
SLOT_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,40}$")


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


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


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    if path.is_symlink():
        raise ValueError(f"심볼릭 링크 대상에 쓸 수 없습니다: {path.name!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    if tmp_path.is_symlink():
        raise ValueError(f"심볼릭 링크 임시 파일에 쓸 수 없습니다: {tmp_path.name!r}")
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    with tmp_path.open("w", encoding="utf-8") as fp:
        fp.write(text)
        fp.flush()
        os.fsync(fp.fileno())
    os.replace(tmp_path, path)


class SaveStore:
    def __init__(self, saves_root: Path | str) -> None:
        self.root = Path(saves_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _slot_dir(self, slot_id: str) -> Path:
        if not isinstance(slot_id, str) or not SLOT_ID_RE.match(slot_id):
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
            if child.is_symlink() or not child.is_dir() or not SLOT_ID_RE.match(child.name):
                continue
            try:
                slot_dir = self._slot_dir(child.name)
                meta_path = self._safe_slot_file(slot_dir, "meta.json")
                if not meta_path.is_file():
                    continue
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                metas.append(WorldMeta.from_dict(data))
            except (OSError, json.JSONDecodeError, ValueError, KeyError, TypeError):
                logger.warning("손상되었거나 허용되지 않은 슬롯을 건너뜁니다: %s", child.name)
                continue
        metas.sort(key=lambda m: m.updated_at, reverse=True)
        return metas

    def create_world(self, world_name: str, seed: int | None = None) -> WorldMeta:
        clean_name = world_name.strip() or "새 모험 월드"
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
            schema_version=3,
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
            meta.updated_at = _now_iso()
            meta.schema_version = 3
            _atomic_write_json(meta_path, meta.to_dict())
            _atomic_write_json(player_path, snapshot.player)
            delta_payload = {
                "schema_version": 3,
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
            }
            _atomic_write_json(delta_path, delta_payload)
        except (OSError, ValueError, TypeError) as exc:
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
            if delta_path.is_file():
                raw_delta = json.loads(delta_path.read_text(encoding="utf-8"))
                if not isinstance(raw_delta, dict):
                    raise ValueError("world_delta.json 형식이 dict가 아닙니다.")
                raw_dmap = raw_delta.get("deltas", {})
                if isinstance(raw_dmap, dict):
                    deltas = raw_dmap
                raw_structs = raw_delta.get("structures", [])
                if isinstance(raw_structs, list):
                    for s in raw_structs:
                        try:
                            structures.append(StructureInstance.from_dict(s))
                        except (KeyError, TypeError, ValueError):
                            continue
                raw_chests = raw_delta.get("chests", {})
                if isinstance(raw_chests, dict):
                    for sid, slots in raw_chests.items():
                        if isinstance(slots, list):
                            chests[str(sid)] = [ItemStack.from_dict(it) for it in slots]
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
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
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
