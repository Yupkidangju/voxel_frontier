"""Opt-in 경량 리깅 `.glb` 런타임 로더 및 레지스트리 검증기.

Spec: docs/design/v0.8.0_expansion_spec.md §1.2, §5.2, §5.4; DESIGN_DECISIONS.md ADR-017
Invariant:
- 기본 `data/models/registry.json`이 비어(`models == {}`) 있으면 즉시 no-op(`None`)을 반환해
  기존 절차적 다관절 모델을 100% 유지한다(런타임 오버헤드 0ms).
- 모든 `ursina`/`panda3d`/`direct`/`gltf` import는 함수 내부 지연 import만 허용한다.
- `numpy` 및 동적 코드 실행(`eval`/`exec`/`pickle`)을 금지한다.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any


logger = logging.getLogger(__name__)

DEFAULT_MODELS_DIR: Path = Path(__file__).resolve().parent.parent / "data" / "models"
REGISTRY_FILENAME: str = "registry.json"
REGISTRY_SCHEMA_VERSION: int = 1
VALID_ROLES: frozenset[str] = frozenset({"player", "monster", "npc"})

_ID_RE = re.compile(r"\A[a-z0-9_]{1,48}\Z")
_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")
_MAX_TEXTURE_CACHE: int = 128

_CLIP_STATE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("idle", re.compile(r"(?:idle|stand|breath)", re.IGNORECASE)),
    ("walk", re.compile(r"(?:walk|run|move)", re.IGNORECASE)),
    ("attack", re.compile(r"(?:attack|slash|swing|cast)", re.IGNORECASE)),
    ("hurt", re.compile(r"(?:hurt|hit|damage)", re.IGNORECASE)),
    ("die", re.compile(r"(?:die|death)", re.IGNORECASE)),
)
_LOOPING_STATES: frozenset[str] = frozenset({"idle", "walk"})

# resolved models_dir -> dict[key, entry] or None (empty/missing fast-path)
_REGISTRY_CACHE: dict[Path, dict[str, dict[str, Any]] | None] = {}
_WARNED_KEYS: set[tuple[Path, str]] = set()
_TEXTURE_CACHE: dict[Path, Any] = {}


def reset_model_loader_cache() -> None:
    """레지스트리·경고·텍스처 캐시를 모두 초기화한다(테스트 격리용)."""
    _REGISTRY_CACHE.clear()
    _WARNED_KEYS.clear()
    _TEXTURE_CACHE.clear()


def _warn_once(base_dir: Path, key: str, message: str, *args: object) -> None:
    token = (base_dir, key)
    if token in _WARNED_KEYS:
        return
    _WARNED_KEYS.add(token)
    logger.warning(message, *args)


def _has_symlink_to_root(target: Path, root: Path) -> bool:
    """`target`부터 `root`까지의 경로 구성요소에 심볼릭 링크가 있는지 검사한다."""
    cur = target
    while True:
        if cur.is_symlink():
            return True
        if cur == root or cur.parent == cur:
            break
        cur = cur.parent
    return root.is_symlink()


def _safe_resolve_under(base_dir: Path, rel_path: Any) -> Path | None:
    """상대 경로를 심볼릭 링크와 디렉터리 탈출 없이 `base_dir` 하위로 해석한다."""
    if not isinstance(rel_path, str):
        return None
    cleaned = rel_path.strip()
    if not cleaned or "\x00" in cleaned or "\\" in cleaned:
        return None
    candidate_rel = Path(cleaned)
    if candidate_rel.is_absolute() or ".." in candidate_rel.parts:
        return None
    if base_dir.is_symlink():
        return None
    raw_target = base_dir / candidate_rel
    if _has_symlink_to_root(raw_target, base_dir):
        return None
    try:
        resolved_base = base_dir.resolve()
        resolved_target = raw_target.resolve()
    except OSError:
        return None
    if not resolved_target.is_relative_to(resolved_base):
        return None
    return resolved_target


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def map_animation_clips(clip_names: Any) -> dict[str, str]:
    """GLB 애니메이션 클립 목록을 표준 상태(`idle`/`walk`/`attack`/`hurt`/`die`)로 매핑한다."""
    if not clip_names:
        return {}
    clean_names: list[str] = []
    for raw in clip_names:
        if isinstance(raw, str):
            name = raw.strip()
            if name:
                clean_names.append(name)
    if not clean_names:
        return {}

    mapped: dict[str, str] = {}
    lower_lookup = {name.lower(): name for name in clean_names}
    for state, pattern in _CLIP_STATE_PATTERNS:
        if state in lower_lookup:
            mapped[state] = lower_lookup[state]
            continue
        for name in clean_names:
            if pattern.search(name):
                mapped[state] = name
                break
    return mapped


class GlbRigHandle:
    """로드된 Opt-in `.glb` 모델/액터 및 애니메이션 상태 래퍼."""

    __slots__ = ("role", "entity_id", "root", "actor", "clips", "current_state", "height", "texture_applied")

    def __init__(
        self,
        role: str,
        entity_id: str,
        root: Any,
        actor: Any | None = None,
        clips: dict[str, str] | None = None,
        height: float = 1.75,
        texture_applied: bool = False,
    ) -> None:
        self.role = role
        self.entity_id = entity_id
        self.root = root
        self.actor = actor
        self.clips: dict[str, str] = dict(clips) if clips else {}
        self.current_state: str = ""
        self.height = float(height)
        self.texture_applied = bool(texture_applied)

    def play_state(self, state: str, *, loop: bool | None = None) -> bool:
        """표준 애니메이션 상태를 재생한다. 클립이 없거나 정적 모델이면 `False`를 반환한다."""
        if not isinstance(state, str):
            return False
        clip = self.clips.get(state)
        if self.actor is None or not clip:
            return False
        should_loop = (state in _LOOPING_STATES) if loop is None else bool(loop)
        if should_loop and self.current_state == state:
            return True
        try:
            if should_loop:
                self.actor.loop(clip)
            else:
                self.actor.play(clip)
            self.current_state = state
            return True
        except Exception:  # noqa: BLE001
            return False

    def destroy(self) -> None:
        """액터 및 씬 그래프 노드를 안전하게 해제한다."""
        actor = self.actor
        self.actor = None
        if actor is not None:
            try:
                cleanup = getattr(actor, "cleanup", None)
                if callable(cleanup):
                    cleanup()
            except Exception:  # noqa: BLE001
                pass
            try:
                remove_node = getattr(actor, "removeNode", None)
                if callable(remove_node):
                    remove_node()
            except Exception:  # noqa: BLE001
                pass

        root = self.root
        self.root = None
        if root is not None:
            try:
                remove_node = getattr(root, "removeNode", None)
                if callable(remove_node):
                    remove_node()
                else:
                    from ursina import destroy as _ursina_destroy

                    _ursina_destroy(root)
            except Exception:  # noqa: BLE001
                pass
        self.current_state = ""


def _load_registry(models_dir: Path | None = None) -> tuple[Path, dict[str, dict[str, Any]] | None]:
    base_dir = models_dir if models_dir is not None else DEFAULT_MODELS_DIR
    try:
        cache_key = base_dir.resolve()
    except OSError:
        return base_dir, None
    if cache_key in _REGISTRY_CACHE:
        return cache_key, _REGISTRY_CACHE[cache_key]

    if not base_dir.exists() or base_dir.is_symlink():
        _REGISTRY_CACHE[cache_key] = None
        return cache_key, None
    reg_path = base_dir / REGISTRY_FILENAME
    if not reg_path.exists():
        _REGISTRY_CACHE[cache_key] = None
        return cache_key, None
    if reg_path.is_symlink():
        _warn_once(cache_key, "__registry__", "Symlink model registry rejected: %s", reg_path)
        _REGISTRY_CACHE[cache_key] = None
        return cache_key, None

    try:
        raw = json.loads(reg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _warn_once(cache_key, "__registry__", "Failed to parse model registry (%s): %s", reg_path, exc)
        _REGISTRY_CACHE[cache_key] = None
        return cache_key, None

    if not isinstance(raw, dict) or raw.get("schema_version") != REGISTRY_SCHEMA_VERSION:
        _warn_once(cache_key, "__registry__", "Unsupported model registry schema: %s", reg_path)
        _REGISTRY_CACHE[cache_key] = None
        return cache_key, None

    models_obj = raw.get("models")
    if not isinstance(models_obj, dict) or not models_obj:
        _REGISTRY_CACHE[cache_key] = None
        return cache_key, None

    entries: dict[str, dict[str, Any]] = {}
    for k, v in models_obj.items():
        if isinstance(k, str) and isinstance(v, dict):
            entries[k] = v
    result = entries if entries else None
    _REGISTRY_CACHE[cache_key] = result
    return cache_key, result


def validate_model_registry(models_dir: Path | None = None) -> tuple[int, list[str]]:
    """`registry.json` 스키마·경로 경계·파일 존재·SHA-256 해시를 검증한다.

    반환: `(등록된 모델 수, 오류 메시지 목록)`. 기본 빈 레지스트리는 `(0, [])`을 반환한다.
    """
    base_dir = models_dir if models_dir is not None else DEFAULT_MODELS_DIR
    errors: list[str] = []

    if base_dir.is_symlink():
        return 0, [f"models_dir is a symlink: {base_dir}"]
    if not base_dir.exists():
        return 0, []

    reg_path = base_dir / REGISTRY_FILENAME
    if reg_path.is_symlink():
        return 0, [f"registry.json is a symlink: {reg_path}"]
    if not reg_path.exists():
        return 0, []

    try:
        raw = json.loads(reg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return 0, [f"registry.json parse error: {exc}"]

    if not isinstance(raw, dict):
        return 0, ["registry.json root must be a JSON object"]
    if raw.get("schema_version") != REGISTRY_SCHEMA_VERSION:
        return 0, [f"unsupported registry schema_version: {raw.get('schema_version')!r}"]

    models_obj = raw.get("models")
    if not isinstance(models_obj, dict):
        return 0, ["registry.json 'models' must be a JSON object"]

    if not models_obj:
        return 0, []

    for key, entry in sorted(models_obj.items()):
        if not isinstance(key, str) or not isinstance(entry, dict):
            errors.append(f"invalid registry entry: {key!r}")
            continue
        role = entry.get("role")
        eid = entry.get("id")
        if role not in VALID_ROLES:
            errors.append(f"{key}: invalid role {role!r}")
            continue
        if not isinstance(eid, str) or not _ID_RE.fullmatch(eid):
            errors.append(f"{key}: invalid id {eid!r}")
            continue
        expected_key = f"{role}:{eid}"
        if key != expected_key:
            errors.append(f"{key}: key mismatch expected {expected_key!r}")

        glb_path = _safe_resolve_under(base_dir, entry.get("glb"))
        if glb_path is None or not glb_path.is_file() or glb_path.stat().st_size <= 0:
            errors.append(f"{key}: missing or unsafe glb path {entry.get('glb')!r}")
        else:
            expected_sha = entry.get("sha256")
            if expected_sha is not None:
                if not isinstance(expected_sha, str) or not _SHA256_RE.fullmatch(expected_sha):
                    errors.append(f"{key}: malformed sha256 {expected_sha!r}")
                else:
                    actual_sha = _sha256_file(glb_path)
                    if actual_sha != expected_sha:
                        errors.append(f"{key}: sha256 mismatch")

        albedo_rel = entry.get("albedo")
        if albedo_rel is not None:
            albedo_path = _safe_resolve_under(base_dir, albedo_rel)
            if albedo_path is None or not albedo_path.is_file() or albedo_path.stat().st_size <= 0:
                errors.append(f"{key}: missing or unsafe albedo path {albedo_rel!r}")

        manifest_rel = entry.get("manifest")
        if manifest_rel is not None:
            manifest_path = _safe_resolve_under(base_dir, manifest_rel)
            if manifest_path is None or not manifest_path.is_file():
                errors.append(f"{key}: missing or unsafe manifest path {manifest_rel!r}")
            else:
                try:
                    mdata = json.loads(manifest_path.read_text(encoding="utf-8"))
                    if not isinstance(mdata, dict):
                        errors.append(f"{key}: manifest root is not object")
                except (OSError, ValueError) as exc:
                    errors.append(f"{key}: manifest parse error: {exc}")

    return len(models_obj), errors


def _load_panda_texture(albedo_path: Path, *, tex_filter: str = "nearest") -> Any | None:
    if albedo_path in _TEXTURE_CACHE:
        return _TEXTURE_CACHE[albedo_path]
    try:
        from panda3d.core import Filename, SamplerState, Texture
    except Exception:  # noqa: BLE001
        return None
    try:
        tex = Texture()
        if not tex.read(Filename.fromOsSpecific(str(albedo_path))):
            return None
        if tex_filter == "linear":
            tex.setMagfilter(SamplerState.FT_linear)
            tex.setMinfilter(SamplerState.FT_linear_mipmap_linear)
        else:
            tex.setMagfilter(SamplerState.FT_nearest)
            tex.setMinfilter(SamplerState.FT_nearest)
        if len(_TEXTURE_CACHE) >= _MAX_TEXTURE_CACHE:
            _TEXTURE_CACHE.clear()
        _TEXTURE_CACHE[albedo_path] = tex
        return tex
    except Exception:  # noqa: BLE001
        return None


def _reparent_to_parent(node: Any, parent: Any) -> None:
    if parent is None:
        return
    if hasattr(node, "reparentTo"):
        try:
            node.reparentTo(parent)
            return
        except Exception:  # noqa: BLE001
            pass
    if hasattr(node, "reparent_to"):
        try:
            node.reparent_to(parent)
            return
        except Exception:  # noqa: BLE001
            pass
    if hasattr(node, "parent"):
        try:
            node.parent = parent
        except Exception:  # noqa: BLE001
            pass


def try_build_glb_rig(
    role: str,
    entity_id: str,
    parent: Any = None,
    *,
    models_dir: Path | None = None,
) -> GlbRigHandle | None:
    """등록된 Opt-in `.glb` 모델이 있으면 로드해 `GlbRigHandle`을 반환하고, 미등록·오류 시 `None`을 반환한다."""
    if role not in VALID_ROLES or not isinstance(entity_id, str) or not _ID_RE.fullmatch(entity_id):
        return None

    base_dir, registry = _load_registry(models_dir)
    if registry is None:
        return None

    key = f"{role}:{entity_id}"
    entry = registry.get(key)
    if entry is None:
        return None

    if entry.get("role") != role or entry.get("id") != entity_id:
        _warn_once(base_dir, key, "Model registry metadata mismatch (%s); falling back to procedural model.", key)
        return None

    glb_path = _safe_resolve_under(base_dir, entry.get("glb"))
    if glb_path is None or not glb_path.is_file() or glb_path.stat().st_size <= 0:
        _warn_once(base_dir, key, "Registered GLB missing or blocked (%s); falling back to procedural model.", key)
        return None

    expected_sha = entry.get("sha256")
    if expected_sha is not None:
        if not isinstance(expected_sha, str) or not _SHA256_RE.fullmatch(expected_sha):
            _warn_once(base_dir, key, "Malformed GLB sha256 (%s); falling back to procedural model.", key)
            return None
        try:
            actual_sha = _sha256_file(glb_path)
        except OSError as exc:
            _warn_once(base_dir, key, "Failed to hash GLB (%s): %s", key, exc)
            return None
        if actual_sha != expected_sha:
            _warn_once(base_dir, key, "GLB sha256 mismatch (%s); falling back to procedural model.", key)
            return None

    albedo_path: Path | None = None
    albedo_rel = entry.get("albedo")
    if albedo_rel is not None:
        albedo_path = _safe_resolve_under(base_dir, albedo_rel)
        if albedo_path is None or not albedo_path.is_file():
            albedo_path = None

    raw_joints = entry.get("joints", 0)
    joints = raw_joints if (isinstance(raw_joints, int) and not isinstance(raw_joints, bool)) else 0
    raw_clips = entry.get("clips", ())
    entry_clips = list(raw_clips) if isinstance(raw_clips, (list, tuple)) else []
    raw_height = entry.get("height", 1.75)
    height = float(raw_height) if (isinstance(raw_height, (int, float)) and not isinstance(raw_height, bool)) else 1.75
    tex_filter = str(entry.get("texture_filter", "nearest"))

    try:
        from panda3d.core import Filename

        try:
            import gltf as _gltf_mod  # noqa: F401
        except Exception:  # noqa: BLE001
            _gltf_mod = None

        panda_fn = Filename.fromOsSpecific(str(glb_path))
        actor: Any | None = None
        root: Any | None = None
        runtime_clips: list[str] = list(entry_clips)

        if joints > 0 or entry_clips:
            try:
                from direct.actor.Actor import Actor

                actor = Actor(panda_fn)
                root = actor
                get_anims = getattr(actor, "getAnimNames", None)
                if callable(get_anims):
                    found_anims = list(get_anims() or ())
                    if found_anims:
                        runtime_clips = found_anims
            except Exception:  # noqa: BLE001
                actor = None
                root = None

        if root is None:
            from ursina import application

            base_loader = getattr(getattr(application, "base", None), "loader", None)
            if base_loader is not None:
                root = base_loader.loadModel(panda_fn)
            else:
                from ursina import load_model

                root = load_model(str(glb_path))

        if root is None:
            _warn_once(base_dir, key, "GLB load returned None (%s); falling back to procedural model.", key)
            return None

        _reparent_to_parent(root, parent)

        texture_applied = False
        if albedo_path is not None:
            tex = _load_panda_texture(albedo_path, tex_filter=tex_filter)
            if tex is not None and hasattr(root, "setTexture"):
                try:
                    root.setTexture(tex, 1)
                    texture_applied = True
                except Exception:  # noqa: BLE001
                    texture_applied = False

        mapped_clips = map_animation_clips(runtime_clips)
        return GlbRigHandle(
            role=role,
            entity_id=entity_id,
            root=root,
            actor=actor,
            clips=mapped_clips,
            height=height,
            texture_applied=texture_applied,
        )
    except Exception as exc:  # noqa: BLE001
        _warn_once(base_dir, key, "GLB load exception (%s): %s; falling back to procedural model.", key, exc)
        return None
