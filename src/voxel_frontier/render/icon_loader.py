"""자체 도트 픽셀아트 아이콘 아틀라스 런타임 로더 및 검증기.

Spec: docs/design/pixel_icon_spec.md
Invariant:
- 기본 빈 `data/icons/registry.json`(`icons == {}`)은 오류 0건으로 안전 통과하며,
  누락·손상·변조·심볼릭 링크·경로 탈출 시 예외 없이 `None`/`False`로 폴백한다.
- 모든 `ursina`/`panda3d`/`direct` import는 함수 내부 지연 import만 허용한다.
- `numpy` 및 동적 코드 실행(`eval`/`exec`/`pickle` 등)을 금지한다.
- `Texture` 캐시 키에 `id(Texture)`와 `id(P3DTexture)`를 포함해 테스트 스텁 교체
  오염을 방지하고, 매 프레임 텍스처 재생성/할당을 막는다.
"""

from __future__ import annotations

import errno
import hashlib
import io
import json
import logging
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import struct
from typing import Any
import weakref

from PIL import Image


logger = logging.getLogger(__name__)

DEFAULT_ICONS_DIR: Path = Path(__file__).resolve().parent.parent / "data" / "icons"
_ORIG_DEFAULT_ICONS_DIR: Path = DEFAULT_ICONS_DIR
_DEFAULT_ICONS_DIR_STR: str = str(DEFAULT_ICONS_DIR)
REGISTRY_FILENAME: str = "registry.json"
ATLAS_FILENAME: str = "atlas.png"
REGISTRY_SCHEMA_VERSION: int = 1

_ICON_ID_RE = re.compile(r"\A[a-z0-9_]+:[a-z0-9_]+\Z")
_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")
_PNG_SIG: bytes = b"\x89PNG\r\n\x1a\n"
_IEND_TRAILER: bytes = b"\x00\x00\x00\x00IEND\xaeB`\x82"
_DISALLOWED_PNG_CHUNKS: frozenset[bytes] = frozenset({b"zTXt", b"iTXt", b"iCCP"})
_MAX_PNG_TEXT_BYTES: int = 65_536
_MAX_PNG_CHUNKS: int = 256

_MAX_ICON_ID_LEN: int = 96
_MAX_ATLAS_SIDE: int = 2048
_MAX_ATLAS_PIXELS: int = 2_097_152
_MAX_TILE_SIDE: int = 256
_MAX_REGISTRY_BYTES: int = 2 * 1024 * 1024
_MAX_ATLAS_FILE_BYTES: int = 16 * 1024 * 1024

_MAX_REGISTRY_CACHE: int = 16
_MAX_IMAGE_CACHE: int = 1024
_MAX_REGISTRY_ICONS: int = _MAX_IMAGE_CACHE
_MAX_TEXTURE_CACHE: int = 1024

_COLOR_WHITE: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
_COLOR_CLEAR: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)

_StatFP = tuple[int, int, int, int, int, int]
# abs dir_str -> (resolved_cache_key, reg_str, atlas_subdirs, atlas_str, (dir_fp, reg_fp, atlas_fp))
_BUNDLE_FP: dict[
    str,
    tuple[Path, str, tuple[str, ...], str, tuple[_StatFP, _StatFP | None, _StatFP | None]],
] = {}
# resolved icons_dir -> dict[icon_id, entry_meta] | None
_REGISTRY_CACHE: dict[Path, dict[str, dict[str, Any]] | None] = {}
# (resolved icons_dir, icon_id) -> cropped RGBA PIL.Image
_IMAGE_CACHE: dict[tuple[Path, str], Image.Image] = {}
# (resolved icons_dir, icon_id, id(Texture), id(p3d_tex_cls)) -> (Texture, tex_cls_token, p3d_cls_token)
_TEXTURE_CACHE: dict[tuple[Path, str, int, int], tuple[Any, tuple[bool, Any], tuple[bool, Any]]] = {}
_WARNED_KEYS: set[tuple[Path, str]] = set()


def reset_icon_loader_cache() -> None:
    """레지스트리·이미지·텍스처·경고 캐시를 모두 초기화한다(테스트 격리용)."""
    _BUNDLE_FP.clear()
    _REGISTRY_CACHE.clear()
    _IMAGE_CACHE.clear()
    _TEXTURE_CACHE.clear()
    _WARNED_KEYS.clear()


def _warn_once(base_dir: Path, key: str, message: str, *args: object) -> None:
    token = (base_dir, key)
    if token in _WARNED_KEYS:
        return
    if len(_WARNED_KEYS) >= 1024:
        _WARNED_KEYS.clear()
    _WARNED_KEYS.add(token)
    logger.warning(message, *args)


def _reject_non_finite_json(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant rejected: {token}")


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON object key rejected: {key!r}")
        obj[key] = val
    return obj


def _is_valid_schema_version(value: Any) -> bool:
    return type(value) is int and value == REGISTRY_SCHEMA_VERSION


def _parse_strict_int(value: Any, *, min_val: int, max_val: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < min_val or value > max_val:
        return None
    return value


def _has_control_chars(text: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in text)


def _has_symlink_to_root(target: Path, root: Path) -> bool:
    """`target`부터 `root`까지의 모든 경로 구성요소에 심볼릭 링크가 있는지 검사한다."""
    cur = target
    while True:
        if cur.is_symlink():
            return True
        if cur == root or cur.parent == cur:
            break
        cur = cur.parent
    return root.is_symlink()


def _has_symlink_ancestor(path: Path) -> bool:
    """`path`와 모든 기존 상위 경로 구성요소에 심볼릭 링크가 있는지 검사한다."""
    cur = path if path.is_absolute() else (Path.cwd() / path)
    while True:
        if cur.is_symlink():
            return True
        if cur.parent == cur:
            break
        cur = cur.parent
    return False


def _validate_icons_dir(base_dir: Path) -> str | None:
    """`icons_dir`의 `..` 우회, 심볼릭 링크(상위 포함), 비-디렉터리 경로를 차단한다."""
    if ".." in base_dir.parts:
        return f"icons_dir contains '..' component: {base_dir}"
    if base_dir.is_symlink() or _has_symlink_ancestor(base_dir):
        return f"icons_dir is a symlink or traverses a symlink: {base_dir}"
    if base_dir.exists() and not base_dir.is_dir():
        return f"icons_dir is not a directory: {base_dir}"
    return None


def _safe_resolve_under(base_dir: Path, rel_path: Any) -> Path | None:
    """상대 경로를 심볼릭 링크 및 경로 탈출 없이 `base_dir` 하위로 안전 해석한다."""
    if not isinstance(rel_path, str):
        return None
    if not rel_path or rel_path != rel_path.strip() or _has_control_chars(rel_path) or "\\" in rel_path:
        return None
    candidate_rel = Path(rel_path)
    if (
        candidate_rel.is_absolute()
        or candidate_rel.drive
        or PureWindowsPath(rel_path).drive
        or ".." in candidate_rel.parts
    ):
        return None
    if _validate_icons_dir(base_dir) is not None:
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


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _rgba_sha256(img: Image.Image) -> str:
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    return hashlib.sha256(rgba.tobytes()).hexdigest()


def _stat_fp(st: os.stat_result) -> _StatFP:
    return (st.st_mode, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _read_bounded_bytes_fp(path: Path, max_bytes: int) -> tuple[bytes | None, _StatFP | None]:
    chunks: list[bytes] = []
    total = 0
    chunk_size = 65_536
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
    )
    eloop = getattr(errno, "ELOOP", None)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if eloop is not None and exc.errno == eloop:
            raise ValueError(f"Symlink rejected: {path}") from exc
        if isinstance(exc, PermissionError):
            raise
        return None, None
    try:
        st = os.fstat(fd)
    except BaseException:
        os.close(fd)
        raise
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        raise ValueError(f"Non-regular file rejected: {path}")
    fp = _stat_fp(st)
    fd_owned = False
    try:
        fh = os.fdopen(fd, "rb")
        fd_owned = True
        with fh:
            while total <= max_bytes:
                chunk = fh.read(min(chunk_size, max_bytes + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
    except PermissionError:
        if not fd_owned:
            try:
                os.close(fd)
            except OSError:
                pass
        raise
    except OSError:
        if not fd_owned:
            try:
                os.close(fd)
            except OSError:
                pass
        return None, None
    except BaseException:
        if not fd_owned:
            try:
                os.close(fd)
            except OSError:
                pass
        raise
    if total == 0 or total > max_bytes:
        return None, None
    return b"".join(chunks), fp


def _read_bounded_bytes(path: Path, max_bytes: int) -> bytes | None:
    data, _fp = _read_bounded_bytes_fp(path, max_bytes)
    return data


def _validate_png_chunks(
    png_bytes: bytes,
    *,
    expected_width: int,
    expected_height: int,
) -> str | None:
    """`Image.open()` 호출 전에 PNG 시그니처, IHDR 해상도, 텍스트/압축 청크 폭탄을 차단한다."""
    total_len = len(png_bytes)
    if total_len < len(_PNG_SIG) + 12 + len(_IEND_TRAILER):
        return "PNG file too short"
    if png_bytes[: len(_PNG_SIG)] != _PNG_SIG:
        return "missing valid PNG signature"
    if png_bytes[-len(_IEND_TRAILER) :] != _IEND_TRAILER:
        return "missing valid PNG IEND trailer"

    offset = len(_PNG_SIG)
    saw_ihdr = False
    saw_iend = False
    text_bytes = 0
    chunk_count = 0

    while offset < total_len:
        if saw_iend:
            return "unexpected PNG chunk after IEND"
        if offset + 12 > total_len:
            return "truncated PNG chunk header"
        chunk_count += 1
        if chunk_count > _MAX_PNG_CHUNKS:
            return f"PNG chunk count exceeds {_MAX_PNG_CHUNKS}"
        length = struct.unpack_from(">I", png_bytes, offset)[0]
        ctype = png_bytes[offset + 4 : offset + 8]
        chunk_end = offset + 12 + length
        if chunk_end > total_len:
            return f"truncated PNG chunk {ctype!r}"

        if not saw_ihdr:
            if ctype != b"IHDR" or length != 13:
                return "first PNG chunk must be a 13-byte IHDR"
            width, height = struct.unpack_from(">II", png_bytes, offset + 8)
            if width <= 0 or height <= 0:
                return f"invalid PNG IHDR dimensions {(width, height)}"
            if width > _MAX_ATLAS_SIDE or height > _MAX_ATLAS_SIDE:
                return f"atlas dimension exceeds {_MAX_ATLAS_SIDE}px"
            if width * height > _MAX_ATLAS_PIXELS:
                return f"atlas pixel count exceeds {_MAX_ATLAS_PIXELS}"
            if (width, height) != (expected_width, expected_height):
                return f"atlas size {(width, height)} != {(expected_width, expected_height)}"
            saw_ihdr = True
        elif ctype == b"IHDR":
            return "duplicate PNG IHDR chunk"
        elif ctype in _DISALLOWED_PNG_CHUNKS:
            return f"disallowed PNG chunk {ctype.decode('ascii', errors='replace')!r}"
        elif ctype == b"tEXt":
            text_bytes += length
            if text_bytes > _MAX_PNG_TEXT_BYTES:
                return f"PNG text chunks exceed {_MAX_PNG_TEXT_BYTES} bytes"
        elif ctype == b"IEND":
            if length != 0 or chunk_end != total_len:
                return "invalid PNG IEND chunk placement or trailing bytes"
            saw_iend = True

        offset = chunk_end

    if not saw_ihdr or not saw_iend:
        return "missing required PNG IHDR or IEND chunk"
    return None


def _decode_verified_atlas_png(
    png_bytes: bytes,
    *,
    expected_width: int,
    expected_height: int,
) -> tuple[Image.Image | None, str | None]:
    """PNG 청크 사전 검증, Pillow verify, RGBA 모드, 해상도, 픽셀 디코딩을 엄격 검증한다."""
    chunk_err = _validate_png_chunks(
        png_bytes,
        expected_width=expected_width,
        expected_height=expected_height,
    )
    if chunk_err is not None:
        return None, chunk_err
    try:
        with Image.open(io.BytesIO(png_bytes)) as vimg:
            vimg.verify()
        with Image.open(io.BytesIO(png_bytes)) as img:
            if img.format != "PNG":
                return None, f"unexpected format {img.format!r}"
            if img.mode != "RGBA":
                return None, f"unexpected mode {img.mode!r}"
            if img.size[0] > _MAX_ATLAS_SIDE or img.size[1] > _MAX_ATLAS_SIDE:
                return None, f"atlas dimension exceeds {_MAX_ATLAS_SIDE}px"
            if img.size[0] * img.size[1] > _MAX_ATLAS_PIXELS:
                return None, f"atlas pixel count exceeds {_MAX_ATLAS_PIXELS}"
            if img.size != (expected_width, expected_height):
                return None, f"atlas size {img.size} != {(expected_width, expected_height)}"
            img.load()
            return img.copy(), None
    except (
        OSError,
        SyntaxError,
        ValueError,
        IndexError,
        Image.UnidentifiedImageError,
        Image.DecompressionBombError,
    ) as exc:
        return None, f"PNG decode error: {exc}"


def _parse_and_validate_bundle_with_meta(
    base_dir: Path,
) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, Image.Image],
    list[str],
    tuple[tuple[str, ...] | None, _StatFP | None, _StatFP | None],
]:
    """디스크에서 `registry.json` 및 `atlas.png`를 엄격히 읽고 검증한다."""
    errors: list[str] = []
    dir_err = _validate_icons_dir(base_dir)
    if dir_err is not None:
        return {}, {}, [dir_err], (None, None, None)
    if not base_dir.exists():
        return {}, {}, [], (None, None, None)

    reg_path = _safe_resolve_under(base_dir, REGISTRY_FILENAME)
    if reg_path is None:
        return {}, {}, [f"registry.json is unsafe or a symlink under: {base_dir}"], (None, None, None)
    if not reg_path.exists():
        return {}, {}, [], (None, None, None)
    if not reg_path.is_file():
        return {}, {}, [f"registry.json is not a regular file: {reg_path}"], (None, None, None)

    try:
        reg_bytes, reg_fp = _read_bounded_bytes_fp(reg_path, _MAX_REGISTRY_BYTES)
    except (ValueError, OSError):
        reg_bytes, reg_fp = None, None
    if reg_bytes is None:
        return {}, {}, [f"registry.json unreadable or exceeds {_MAX_REGISTRY_BYTES} bytes"], (None, None, None)

    try:
        raw = json.loads(
            reg_bytes.decode("utf-8"),
            parse_constant=_reject_non_finite_json,
            object_pairs_hook=_reject_duplicate_json_keys,
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        return {}, {}, [f"registry.json parse error: {exc}"], (None, None, None)

    if not isinstance(raw, dict):
        return {}, {}, ["registry.json root must be a JSON object"], (None, None, None)

    sv = raw.get("schema_version")
    if not _is_valid_schema_version(sv):
        return {}, {}, [f"unsupported registry schema_version: {sv!r}"], (None, None, None)

    icons_obj = raw.get("icons")
    if not isinstance(icons_obj, dict):
        return {}, {}, ["registry.json 'icons' must be a JSON object"], (None, None, None)
    if len(icons_obj) > _MAX_REGISTRY_ICONS:
        return {}, {}, [f"registry.json 'icons' count {len(icons_obj)} exceeds {_MAX_REGISTRY_ICONS}"], (None, None, None)

    atlas_rel = raw.get("atlas", ATLAS_FILENAME)
    atlas_path = _safe_resolve_under(base_dir, atlas_rel)
    if atlas_path is None:
        return {}, {}, [f"unsafe or symlink atlas path: {atlas_rel!r}"], (None, None, None)
    atlas_rel_parts = Path(atlas_rel).parts or None

    tile_size_raw = raw.get("tile_size")
    tile_size: int | None = None
    if tile_size_raw is not None:
        tile_size = _parse_strict_int(tile_size_raw, min_val=1, max_val=_MAX_TILE_SIDE)
        if tile_size is None:
            errors.append(f"invalid tile_size: {tile_size_raw!r}")

    atlas_w = _parse_strict_int(raw.get("atlas_width"), min_val=1, max_val=_MAX_ATLAS_SIDE)
    atlas_h = _parse_strict_int(raw.get("atlas_height"), min_val=1, max_val=_MAX_ATLAS_SIDE)

    # 초기 빈 레지스트리(icons == {})는 아틀라스 PNG·해시 없이 정상 통과하되
    # 명시된 해상도/해시 필드의 형식과 픽셀 상한은 검증한다.
    if not icons_obj:
        if raw.get("atlas_width") is not None and atlas_w is None:
            errors.append(f"invalid atlas_width: {raw.get('atlas_width')!r}")
        if raw.get("atlas_height") is not None and atlas_h is None:
            errors.append(f"invalid atlas_height: {raw.get('atlas_height')!r}")
        if atlas_w is not None and atlas_h is not None and atlas_w * atlas_h > _MAX_ATLAS_PIXELS:
            errors.append(f"atlas pixel count exceeds {_MAX_ATLAS_PIXELS}")
        if "atlas_sha256" in raw:
            empty_sha = raw.get("atlas_sha256")
            if not isinstance(empty_sha, str) or not _SHA256_RE.fullmatch(empty_sha):
                errors.append(f"missing or malformed atlas_sha256: {empty_sha!r}")
        return {}, {}, errors, (atlas_rel_parts, reg_fp, None)

    if atlas_w is None or atlas_h is None:
        return {}, {}, errors + ["missing or invalid atlas_width / atlas_height"], (None, None, None)
    if atlas_w * atlas_h > _MAX_ATLAS_PIXELS:
        return {}, {}, errors + [f"atlas pixel count exceeds {_MAX_ATLAS_PIXELS}"], (None, None, None)

    expected_atlas_sha = raw.get("atlas_sha256")
    if not isinstance(expected_atlas_sha, str) or not _SHA256_RE.fullmatch(expected_atlas_sha):
        return {}, {}, errors + [f"missing or malformed atlas_sha256: {expected_atlas_sha!r}"], (None, None, None)

    if not atlas_path.is_file():
        return {}, {}, errors + [f"missing atlas file: {atlas_rel!r}"], (None, None, None)
    try:
        png_bytes, atlas_fp = _read_bounded_bytes_fp(atlas_path, _MAX_ATLAS_FILE_BYTES)
    except (ValueError, OSError):
        png_bytes, atlas_fp = None, None
    if png_bytes is None:
        return {}, {}, errors + [f"atlas file unreadable or exceeds {_MAX_ATLAS_FILE_BYTES} bytes"], (None, None, None)
    if _sha256_bytes(png_bytes) != expected_atlas_sha:
        return {}, {}, errors + ["atlas_sha256 mismatch"], (None, None, None)

    atlas_img, decode_err = _decode_verified_atlas_png(
        png_bytes,
        expected_width=atlas_w,
        expected_height=atlas_h,
    )
    if atlas_img is None:
        return {}, {}, errors + [f"invalid atlas PNG: {decode_err}"], (None, None, None)

    valid_entries: dict[str, dict[str, Any]] = {}
    crops: dict[str, Image.Image] = {}
    coord_owner: dict[tuple[int, int], str] = {}
    canonical_rects: list[tuple[int, int, int, int, str]] = []
    pending_aliases: list[tuple[str, dict[str, Any], str]] = []

    for icon_id in sorted(icons_obj.keys()):
        entry = icons_obj[icon_id]
        if (
            not isinstance(icon_id, str)
            or len(icon_id) > _MAX_ICON_ID_LEN
            or not _ICON_ID_RE.fullmatch(icon_id)
        ):
            errors.append(f"invalid icon id: {icon_id!r}")
            continue
        if not isinstance(entry, dict):
            errors.append(f"{icon_id}: entry must be an object")
            continue

        x = _parse_strict_int(entry.get("x"), min_val=0, max_val=atlas_w)
        y = _parse_strict_int(entry.get("y"), min_val=0, max_val=atlas_h)
        w = _parse_strict_int(entry.get("w"), min_val=1, max_val=_MAX_TILE_SIDE)
        h = _parse_strict_int(entry.get("h"), min_val=1, max_val=_MAX_TILE_SIDE)
        sha = entry.get("sha256")
        if None in (x, y, w, h):
            errors.append(f"{icon_id}: invalid rect fields")
            continue
        assert x is not None and y is not None and w is not None and h is not None
        if tile_size is not None and (w != tile_size or h != tile_size):
            errors.append(f"{icon_id}: rect size {(w, h)} != tile_size {tile_size}")
            continue
        if tile_size is not None and (x % tile_size != 0 or y % tile_size != 0):
            errors.append(f"{icon_id}: unaligned tile coordinate {(x, y)}")
            continue
        if x + w > atlas_w or y + h > atlas_h:
            errors.append(f"{icon_id}: rect out of bounds {(x, y, w, h)}")
            continue
        if not isinstance(sha, str) or not _SHA256_RE.fullmatch(sha):
            errors.append(f"{icon_id}: missing or malformed sha256")
            continue

        if "alias_of" in entry:
            alias_of = entry["alias_of"]
            if (
                not isinstance(alias_of, str)
                or len(alias_of) > _MAX_ICON_ID_LEN
                or not _ICON_ID_RE.fullmatch(alias_of)
                or alias_of == icon_id
            ):
                errors.append(f"{icon_id}: invalid alias_of {alias_of!r}")
                continue
            pending_aliases.append((icon_id, {"x": x, "y": y, "w": w, "h": h, "sha256": sha, "alias_of": alias_of}, alias_of))
            continue

        coord = (x, y)
        if coord in coord_owner:
            errors.append(f"{icon_id}: duplicate coordinate {coord} (conflicts with {coord_owner[coord]})")
            continue

        x2, y2 = x + w, y + h
        overlap_with: str | None = None
        for ox1, oy1, ox2, oy2, oid in canonical_rects:
            if x < ox2 and x2 > ox1 and y < oy2 and y2 > oy1:
                overlap_with = oid
                break
        if overlap_with is not None:
            errors.append(f"{icon_id}: overlapping rect {(x, y, w, h)} (conflicts with {overlap_with})")
            continue

        crop = atlas_img.crop((x, y, x2, y2)).convert("RGBA")
        if _rgba_sha256(crop) != sha:
            errors.append(f"{icon_id}: crop sha256 mismatch")
            continue

        coord_owner[coord] = icon_id
        canonical_rects.append((x, y, x2, y2, icon_id))
        valid_entries[icon_id] = {"x": x, "y": y, "w": w, "h": h, "sha256": sha}
        crops[icon_id] = crop

    for icon_id, meta, target_id in pending_aliases:
        target_meta = valid_entries.get(target_id)
        if target_meta is None or "alias_of" in target_meta:
            errors.append(f"{icon_id}: alias_of target {target_id!r} missing or invalid")
            continue
        if any(target_meta[k] != meta[k] for k in ("x", "y", "w", "h", "sha256")):
            errors.append(f"{icon_id}: alias_of metadata mismatch vs {target_id!r}")
            continue
        valid_entries[icon_id] = meta
        crops[icon_id] = crops[target_id]

    return valid_entries, crops, errors, (atlas_rel_parts, reg_fp, atlas_fp)


def _parse_and_validate_bundle(
    base_dir: Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, Image.Image], list[str]]:
    entries, crops, errors, _meta = _parse_and_validate_bundle_with_meta(base_dir)
    return entries, crops, errors


def validate_icon_registry(icons_dir: Path | None = None) -> tuple[int, list[str]]:
    """`registry.json` 및 `atlas.png`의 스키마·경계·심볼릭 링크·SHA-256을 검증한다.

    반환: `(검증된 아이콘 수, 오류 메시지 목록)`. 빈 레지스트리는 `(0, [])`.
    """
    base_dir = icons_dir if icons_dir is not None else DEFAULT_ICONS_DIR
    entries, _crops, errors = _parse_and_validate_bundle(base_dir)
    return len(entries), errors


def _clear_data_caches() -> None:
    _BUNDLE_FP.clear()
    _REGISTRY_CACHE.clear()
    _IMAGE_CACHE.clear()
    _TEXTURE_CACHE.clear()


def _evict_cache_key(cache_key: Path) -> None:
    _REGISTRY_CACHE.pop(cache_key, None)
    for k in [key for key in _IMAGE_CACHE if key[0] == cache_key]:
        _IMAGE_CACHE.pop(k, None)
    for k in [key for key in _TEXTURE_CACHE if key[0] == cache_key]:
        _TEXTURE_CACHE.pop(k, None)
    for k in [key for key, val in _BUNDLE_FP.items() if val[0] == cache_key]:
        _BUNDLE_FP.pop(k, None)


def _has_symlink_ancestor_str(path_str: str) -> bool:
    """문자열 슬라이싱(`os.path.dirname`)과 `os.lstat`만으로 상위 심볼릭 링크를 검사한다."""
    cur = path_str if os.path.isabs(path_str) else os.path.abspath(path_str)
    while True:
        try:
            if stat.S_ISLNK(os.lstat(cur).st_mode):
                return True
        except OSError:
            pass
        parent = os.path.dirname(cur)
        if parent == cur:
            return False
        cur = parent


def _matches_file_fp(path_str: str, expected: _StatFP | None) -> bool:
    if expected is None:
        try:
            os.lstat(path_str)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        return False
    try:
        st = os.lstat(path_str)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return False
    return _stat_fp(st) == expected


def _atlas_subdirs_safe(subdir_strs: tuple[str, ...], *, must_exist: bool) -> bool:
    for subdir in subdir_strs:
        try:
            st = os.lstat(subdir)
        except FileNotFoundError:
            if must_exist:
                return False
            break
        except OSError:
            return False
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return False
    return True


def _bundle_fp_matches(
    dir_str: str,
    reg_str: str,
    atlas_subdirs: tuple[str, ...],
    atlas_str: str,
    dir_fp: _StatFP,
    reg_fp: _StatFP | None,
    atlas_fp: _StatFP | None,
) -> bool:
    try:
        dir_st = os.lstat(dir_str)
    except OSError:
        return False
    if stat.S_ISLNK(dir_st.st_mode) or not stat.S_ISDIR(dir_st.st_mode):
        return False
    if _stat_fp(dir_st) != dir_fp:
        return False
    if not _matches_file_fp(reg_str, reg_fp):
        return False
    if atlas_subdirs and not _atlas_subdirs_safe(atlas_subdirs, must_exist=atlas_fp is not None):
        return False
    return _matches_file_fp(atlas_str, atlas_fp)


def _capture_dir_fp(dir_str: str) -> _StatFP | None:
    try:
        dir_st = os.lstat(dir_str)
    except OSError:
        return None
    if stat.S_ISLNK(dir_st.st_mode) or not stat.S_ISDIR(dir_st.st_mode):
        return None
    return _stat_fp(dir_st)


def _load_bundle(icons_dir: Path | None = None) -> tuple[Path, dict[str, dict[str, Any]] | None]:
    is_default = icons_dir is None and DEFAULT_ICONS_DIR is _ORIG_DEFAULT_ICONS_DIR
    if is_default:
        base_dir = _ORIG_DEFAULT_ICONS_DIR
        dir_str = _DEFAULT_ICONS_DIR_STR
    else:
        base_dir = icons_dir if icons_dir is not None else DEFAULT_ICONS_DIR
        raw_str = str(base_dir)
        if ".." in base_dir.parts:
            dir_str = ""
        else:
            dir_str = raw_str if os.path.isabs(raw_str) else os.path.abspath(raw_str)

    if dir_str:
        fp_entry = _BUNDLE_FP.get(dir_str)
        if fp_entry is not None:
            cached_key, reg_str, atlas_subdirs, atlas_str, (dir_fp, reg_fp, atlas_fp) = fp_entry
            if (
                cached_key in _REGISTRY_CACHE
                and (is_default or not _has_symlink_ancestor_str(dir_str))
                and _bundle_fp_matches(dir_str, reg_str, atlas_subdirs, atlas_str, dir_fp, reg_fp, atlas_fp)
            ):
                return cached_key, _REGISTRY_CACHE[cached_key]
            _evict_cache_key(cached_key)

    dir_err = _validate_icons_dir(base_dir)
    if dir_err is not None:
        _warn_once(base_dir, "__icons_dir__", "Unsafe icons_dir rejected: %s", dir_err)
        return base_dir, None
    try:
        cache_key = base_dir.resolve()
    except OSError:
        return base_dir, None

    dir_fp_before = _capture_dir_fp(dir_str) if dir_str else None
    entries, crops, errors, (atlas_rel_parts, reg_fp, atlas_fp) = _parse_and_validate_bundle_with_meta(base_dir)
    if errors:
        _warn_once(cache_key, "__bundle__", "Icon registry validation failed (%s): %s", base_dir, "; ".join(errors[:3]))
        if cache_key in _REGISTRY_CACHE:
            _evict_cache_key(cache_key)
        return cache_key, None

    fp_entry_new: tuple[Path, str, tuple[str, ...], str, tuple[_StatFP, _StatFP | None, _StatFP | None]] | None = None
    if dir_str and dir_fp_before is not None and atlas_rel_parts is not None:
        if not entries or (reg_fp is not None and atlas_fp is not None):
            reg_str = os.path.join(dir_str, REGISTRY_FILENAME)
            subdir_strs = tuple(
                os.path.join(dir_str, *atlas_rel_parts[:i])
                for i in range(1, len(atlas_rel_parts))
            )
            atlas_str = os.path.join(dir_str, *atlas_rel_parts)
            if _bundle_fp_matches(dir_str, reg_str, subdir_strs, atlas_str, dir_fp_before, reg_fp, atlas_fp):
                fp_entry_new = (cache_key, reg_str, subdir_strs, atlas_str, (dir_fp_before, reg_fp, atlas_fp))

    if not entries:
        if fp_entry_new is not None:
            if len(_REGISTRY_CACHE) >= _MAX_REGISTRY_CACHE or len(_BUNDLE_FP) >= _MAX_REGISTRY_CACHE:
                _clear_data_caches()
            _REGISTRY_CACHE[cache_key] = None
            _BUNDLE_FP[dir_str] = fp_entry_new
        elif cache_key in _REGISTRY_CACHE:
            _evict_cache_key(cache_key)
        return cache_key, None

    if fp_entry_new is None:
        if cache_key in _REGISTRY_CACHE:
            _evict_cache_key(cache_key)
        return cache_key, None

    if (
        len(_REGISTRY_CACHE) >= _MAX_REGISTRY_CACHE
        or len(_BUNDLE_FP) >= _MAX_REGISTRY_CACHE
        or len(_IMAGE_CACHE) + len(crops) > _MAX_IMAGE_CACHE
    ):
        _clear_data_caches()
    for icon_id, img in crops.items():
        _IMAGE_CACHE[(cache_key, icon_id)] = img
    _REGISTRY_CACHE[cache_key] = entries
    _BUNDLE_FP[dir_str] = fp_entry_new
    return cache_key, entries


# ---------------------------------------------------------------------------
# 네임스페이스 ID 헬퍼
# ---------------------------------------------------------------------------


def _ns_icon_id(prefix: str, raw_id: Any) -> str | None:
    if raw_id is None:
        return None
    val = getattr(raw_id, "value", raw_id)
    if not isinstance(val, str):
        return None
    if not val or val != val.strip() or _has_control_chars(val):
        return None
    candidate = f"{prefix}:{val}"
    if len(candidate) > _MAX_ICON_ID_LEN:
        return None
    return candidate if _ICON_ID_RE.fullmatch(candidate) else None


def item_icon_id(item_id: str | None) -> str | None:
    return _ns_icon_id("item", item_id)


def skill_icon_id(skill_id: str | None) -> str | None:
    return _ns_icon_id("skill", skill_id)


def status_icon_id(status_id: Any) -> str | None:
    return _ns_icon_id("status", status_id)


def slot_icon_id(slot_id: str | None) -> str | None:
    return _ns_icon_id("slot", slot_id)


def craft_cat_icon_id(cat_id: str | None) -> str | None:
    return _ns_icon_id("craft_cat", cat_id)


def filter_icon_id(filter_id: str | None) -> str | None:
    return _ns_icon_id("filter", filter_id)


def milestone_icon_id(milestone_id: str | None) -> str | None:
    return _ns_icon_id("milestone", milestone_id)


def set_icon_id(set_id: str | None) -> str | None:
    return _ns_icon_id("set", set_id)


def ui_icon_id(ui_id: str | None) -> str | None:
    return _ns_icon_id("ui", ui_id)


# ---------------------------------------------------------------------------
# 런타임 조회 · 텍스처 캐싱 · HUD 바인딩 헬퍼
# ---------------------------------------------------------------------------


def _identity_token(obj: Any) -> tuple[bool, Any]:
    if obj is None:
        return (False, None)
    try:
        return (True, weakref.ref(obj))
    except TypeError:
        return (False, obj)


def _identity_matches(token: tuple[bool, Any], obj: Any) -> bool:
    is_weak, target = token
    if is_weak:
        return target() is obj
    return target is obj


def _is_valid_icon_id(icon_id: Any) -> bool:
    return isinstance(icon_id, str) and len(icon_id) <= _MAX_ICON_ID_LEN and bool(_ICON_ID_RE.fullmatch(icon_id))


def has_icon(icon_id: str | None, *, icons_dir: Path | None = None) -> bool:
    if not _is_valid_icon_id(icon_id):
        return False
    _key, entries = _load_bundle(icons_dir)
    return bool(entries and icon_id in entries)


def get_icon_image(icon_id: str | None, *, icons_dir: Path | None = None) -> Image.Image | None:
    """검증·크롭된 아이콘 `PIL.Image`(RGBA) 사본을 반환한다. 없거나 오류 시 `None`."""
    if not _is_valid_icon_id(icon_id):
        return None
    assert isinstance(icon_id, str)
    cache_key, entries = _load_bundle(icons_dir)
    if not entries or icon_id not in entries:
        return None
    img = _IMAGE_CACHE.get((cache_key, icon_id))
    return img.copy() if img is not None else None


def get_icon_texture(
    icon_id: str | None,
    *,
    icons_dir: Path | None = None,
    texture_cls: Any = None,
) -> Any | None:
    """캐시된 nearest-neighbor `ursina.Texture`를 반환한다(실패 시 `None`).

    `Texture(pil_img)`는 위치 인자 1개만 전달하며, `tex.filtering`을 읽기 전에
    직접 `None`으로 설정해 모든 헤드리스 테스트 스텁과 호환되도록 유지한다.
    `texture_cls`를 지정하면 지연 `from ursina import Texture` 대신 해당 클래스를 사용한다.
    """
    if not _is_valid_icon_id(icon_id):
        return None
    assert isinstance(icon_id, str)
    cache_key, entries = _load_bundle(icons_dir)
    if not entries or icon_id not in entries:
        return None
    img = _IMAGE_CACHE.get((cache_key, icon_id))
    if img is None:
        return None

    resolved_texture_cls = texture_cls
    if resolved_texture_cls is None:
        try:
            from ursina import Texture as resolved_texture_cls
        except Exception:  # noqa: BLE001
            return None

    p3d_tex_cls: Any = None
    sampler_cls: Any = None
    try:
        from panda3d.core import SamplerState, Texture as P3DTexture

        p3d_tex_cls = P3DTexture
        sampler_cls = SamplerState
    except Exception:  # noqa: BLE001
        p3d_tex_cls = None
        sampler_cls = None

    tex_key = (cache_key, icon_id, id(resolved_texture_cls), id(p3d_tex_cls))
    cached = _TEXTURE_CACHE.get(tex_key)
    if cached is not None:
        cached_tex, tex_tok, p3d_tok = cached
        if _identity_matches(tex_tok, resolved_texture_cls) and _identity_matches(p3d_tok, p3d_tex_cls):
            return cached_tex

    try:
        tex = resolved_texture_cls(img.copy())
    except Exception:  # noqa: BLE001
        return None

    try:
        tex.filtering = None
    except Exception:  # noqa: BLE001
        pass

    if sampler_cls is not None:
        try:
            inner = getattr(tex, "_texture", None)
            if inner is not None:
                if hasattr(inner, "setMagfilter"):
                    inner.setMagfilter(sampler_cls.FT_nearest)
                if hasattr(inner, "setMinfilter"):
                    inner.setMinfilter(sampler_cls.FT_nearest)
        except Exception:  # noqa: BLE001
            pass

    if len(_TEXTURE_CACHE) >= _MAX_TEXTURE_CACHE:
        dead_keys = [
            k
            for k, (_t, t_tok, p_tok) in _TEXTURE_CACHE.items()
            if (t_tok[0] and t_tok[1]() is None) or (p_tok[0] and p_tok[1]() is None)
        ]
        for dk in dead_keys:
            _TEXTURE_CACHE.pop(dk, None)
        if len(_TEXTURE_CACHE) >= _MAX_TEXTURE_CACHE:
            active_cls_id = id(resolved_texture_cls)
            active_p3d_id = id(p3d_tex_cls)
            evict_key = next(
                (
                    k
                    for k, (_t, t_tok, p_tok) in _TEXTURE_CACHE.items()
                    if k[2] != active_cls_id
                    or k[3] != active_p3d_id
                    or not _identity_matches(t_tok, resolved_texture_cls)
                    or not _identity_matches(p_tok, p3d_tex_cls)
                ),
                None,
            )
            if evict_key is None:
                evict_key = next(iter(_TEXTURE_CACHE), None)
            if evict_key is not None:
                _TEXTURE_CACHE.pop(evict_key, None)
    _TEXTURE_CACHE[tex_key] = (tex, _identity_token(resolved_texture_cls), _identity_token(p3d_tex_cls))
    return tex


def set_texture_if_changed(node: Any, tex: Any | None) -> None:
    """객체 동일성(`is not`) 기반으로 dirty-check 후 텍스처를 갱신한다."""
    if node is None:
        return
    if getattr(node, "texture", None) is not tex:
        node.texture = tex


def _safe_ursina_color(
    attr_name: str,
    fallback: tuple[float, float, float, float],
    *,
    color_ns: Any = None,
) -> Any:
    if color_ns is not None:
        val = getattr(color_ns, attr_name, None)
        return val if val is not None else fallback
    try:
        from ursina import color as _ucolor

        val = getattr(_ucolor, attr_name, None)
        if val is not None:
            return val
    except Exception:  # noqa: BLE001
        pass
    return fallback


def _set_color_if_changed(node: Any, col: Any) -> None:
    if getattr(node, "color", None) is not col:
        node.color = col


def apply_icon_to_entity(
    node: Any,
    icon_id: str | None,
    *,
    fallback_color: Any = None,
    empty_color: Any = None,
    tint: Any = None,
    icons_dir: Path | None = None,
    texture_cls: Any = None,
    color_ns: Any = None,
) -> bool:
    """엔티티에 캐시된 아이콘 텍스처를 dirty-check로 적용한다.

    - 아이콘 로드 성공: `texture=tex`, `color=tint or color.white`, `True` 반환.
    - `icon_id` 없음: `texture=None`, `color=empty_color or color.clear`, `False` 반환.
    - 아이콘 누락/손상: `texture=None`, `color=fallback_color or empty_color or color.clear`, `False` 반환.
    """
    if node is None:
        return False
    if not icon_id:
        set_texture_if_changed(node, None)
        col = empty_color if empty_color is not None else _safe_ursina_color("clear", _COLOR_CLEAR, color_ns=color_ns)
        _set_color_if_changed(node, col)
        return False

    tex = get_icon_texture(icon_id, icons_dir=icons_dir, texture_cls=texture_cls)
    if tex is not None:
        set_texture_if_changed(node, tex)
        col = tint if tint is not None else _safe_ursina_color("white", _COLOR_WHITE, color_ns=color_ns)
        _set_color_if_changed(node, col)
        return True

    set_texture_if_changed(node, None)
    if fallback_color is not None:
        col = fallback_color
    elif empty_color is not None:
        col = empty_color
    else:
        col = _safe_ursina_color("clear", _COLOR_CLEAR, color_ns=color_ns)
    _set_color_if_changed(node, col)
    return False


def make_icon_quad(
    parent: Any,
    icon_id: str | None,
    *,
    scale: tuple[float, float] | float,
    position: tuple[float, float, float],
    fallback_color: Any = None,
    tint: Any = None,
    empty_color: Any = None,
    enabled: bool = True,
    icons_dir: Path | None = None,
    entity_cls: Any = None,
    texture_cls: Any = None,
    color_ns: Any = None,
) -> Any:
    """캐시된 아이콘 텍스처(또는 안전 색상 폴백)를 적용한 UI 쿼드 `Entity`를 생성한다.

    모든 헤드리스 테스트 스텁 호환을 위해 `parent`, `model`, `texture`, `color`,
    `scale`, `position`, `enabled` 키워드만 전달한다.
    """
    resolved_entity_cls = entity_cls
    if resolved_entity_cls is None:
        from ursina import Entity as resolved_entity_cls

    tex: Any | None = None
    if icon_id:
        tex = get_icon_texture(icon_id, icons_dir=icons_dir, texture_cls=texture_cls)

    if tex is not None:
        col = tint if tint is not None else _safe_ursina_color("white", _COLOR_WHITE, color_ns=color_ns)
    elif not icon_id:
        col = empty_color if empty_color is not None else _safe_ursina_color("clear", _COLOR_CLEAR, color_ns=color_ns)
    elif fallback_color is not None:
        col = fallback_color
    elif empty_color is not None:
        col = empty_color
    else:
        col = _safe_ursina_color("clear", _COLOR_CLEAR, color_ns=color_ns)

    node = resolved_entity_cls(
        parent=parent,
        model="quad",
        texture=tex,
        color=col,
        scale=scale,
        position=position,
        enabled=enabled,
    )
    if tex is not None:
        set_texture_if_changed(node, tex)
    elif not hasattr(node, "texture"):
        node.texture = None
    return node
