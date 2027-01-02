#!/usr/bin/env python3
"""Voxel Frontier 자체 도트 픽셀아트 아이콘 생성·패킹·검증·프리뷰 CLI.

규격: docs/design/pixel_icon_spec.md
- 순수 Python + Pillow(`PIL.Image`, `PIL.ImageDraw`, `PIL.ImageFont`)만 사용한다.
- `numpy`, `importlib`, `eval`, `exec`, `pickle`, `marshal`, `shelve`, `runpy`,
  `__import__`, `shell=True`, 엔진(`ursina`/`panda3d`/`direct`) 임포트 금지.
- 모든 산출물(PNG/JSON/ICO)은 타임스탬프 없이 결정적(deterministic) 바이트로
  심볼릭 링크 차단 + 임시파일 `fsync` + 원자적 `os.replace` 저장된다.

사용 예:
  python3 tools/generate_icons.py --build --preview
  python3 tools/generate_icons.py --only equipment --check --preview
  python3 tools/generate_icons.py --check
  python3 tools/generate_icons.py --self-test-pipeline
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
import tempfile
from typing import Any

from PIL import Image, ImageDraw, ImageFont


REPO_ROOT: Path = Path(__file__).resolve().parents[1]
TOOLS_DIR: Path = Path(__file__).resolve().parent
SRC_DIR: Path = REPO_ROOT / "src"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from icon_art import manifest, palette  # noqa: E402


DEFAULT_ICONS_DIR: Path = SRC_DIR / "voxel_frontier" / "data" / "icons"
DEFAULT_ICO_PATH: Path = REPO_ROOT / "packaging" / "icon.ico"
DEFAULT_PREVIEW_DIR: Path = REPO_ROOT / "docs" / "design" / "icon_previews"
REGISTRY_SCHEMA_VERSION: int = 1
ATLAS_FILENAME: str = "atlas.png"
REGISTRY_FILENAME: str = "registry.json"
ICO_SIZES: tuple[tuple[int, int], ...] = ((16, 16), (32, 32), (48, 48), (256, 256))

_PNG_SIG: bytes = b"\x89PNG\r\n\x1a\n"
_IEND_TRAILER: bytes = b"\x00\x00\x00\x00IEND\xaeB`\x82"
_DISALLOWED_PNG_CHUNKS: frozenset[bytes] = frozenset({b"zTXt", b"iTXt", b"iCCP"})
_MAX_PNG_TEXT_BYTES: int = 65_536
_MAX_PNG_CHUNKS: int = 256
_MAX_ATLAS_SIDE: int = 2048
_MAX_ATLAS_PIXELS: int = 2_097_152
_MAX_REGISTRY_BYTES: int = 2 * 1024 * 1024
_MAX_ATLAS_FILE_BYTES: int = 16 * 1024 * 1024
_MAX_ICO_FILE_BYTES: int = 4 * 1024 * 1024
_MAX_REGISTRY_ICONS: int = 1024
_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")
_ICON_ID_RE = re.compile(r"\A[a-z0-9_]+:[a-z0-9_]+\Z")
_MIN_VISIBLE_COLORS: int = 3


# ---------------------------------------------------------------------------
# 보안 경로 가드 · 원자적 쓰기 · 결정적 직렬화
# ---------------------------------------------------------------------------


def _has_symlink_to_root(target: Path, root: Path) -> bool:
    cur = target
    while True:
        if cur.is_symlink():
            return True
        if cur == root or cur.parent == cur:
            break
        cur = cur.parent
    return root.is_symlink()


def _has_symlink_ancestor(path: Path) -> bool:
    cur = path if path.is_absolute() else (Path.cwd() / path)
    while True:
        if cur.is_symlink():
            return True
        if cur.parent == cur:
            break
        cur = cur.parent
    return False


def _reject_symlink_output(target: Path, root: Path) -> None:
    if root.is_symlink() or _has_symlink_ancestor(root):
        raise ValueError(f"Symlink output directory rejected: {root}")
    if _has_symlink_to_root(target, root) or _has_symlink_ancestor(target):
        raise ValueError(f"Symlink output path rejected: {target}")
    norm_root = Path(os.path.normpath(str(root if root.is_absolute() else (Path.cwd() / root))))
    norm_target = Path(os.path.normpath(str(target if target.is_absolute() else (Path.cwd() / target))))
    if not norm_target.is_relative_to(norm_root):
        raise ValueError(f"Output path escapes allowed root: {target}")
    if root.exists():
        resolved_root = root.resolve()
        resolved_target = target.resolve()
        if not resolved_target.is_relative_to(resolved_root):
            raise ValueError(f"Output path escapes allowed root: {target}")


def _write_bytes_atomic(out: Path, data: bytes, *, root: Path | None = None) -> None:
    base = root if root is not None else out.parent
    _reject_symlink_output(out, base)
    base.mkdir(parents=True, exist_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    _reject_symlink_output(out, base)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=out.parent,
            prefix=f".{out.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tf:
            tmp_path = Path(tf.name)
            tf.write(data)
            tf.flush()
            os.fsync(tf.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, out)
    except BaseException:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def encode_png_deterministic(img: Image.Image) -> bytes:
    """타임스탬프·가변 메타데이터 없이 결정적 RGBA PNG 바이트를 생성한다."""
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    buf = io.BytesIO()
    rgba.save(buf, format="PNG", optimize=False, compress_level=9)
    return buf.getvalue()


def encode_json_deterministic(obj: dict[str, Any]) -> bytes:
    text = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    return text.encode("utf-8")


def build_app_ico_bytes(base_img: Image.Image) -> bytes:
    """앱 아이콘(`16/32/48/256 px` RGBA)을 결정적 ICO 바이트로 인코딩한다."""
    rgba = base_img if base_img.mode == "RGBA" else base_img.convert("RGBA")
    if rgba.size == (256, 256):
        master = rgba
    else:
        master = rgba.resize((256, 256), Image.Resampling.NEAREST)
    # 32x32 원본 기반일 때 NEAREST로 16/32/48을 선명하게 리샘플링한다.
    # Pillow ICO writer는 sizes 목록을 직접 리사이즈하므로, 픽셀아트 선명도를 위해
    # 정수배 리사이즈 가능한 경우 256x256 마스터에서 내보낸다.
    sub_images: list[Image.Image] = []
    for sz in ((16, 16), (32, 32), (48, 48)):
        sub_images.append(master.resize(sz, Image.Resampling.NEAREST))
    buf = io.BytesIO()
    # bitmap_format="png" 은 모든 크기에서 무손실·결정적 RGBA PNG 엔트리를 저장한다.
    master.save(
        buf,
        format="ICO",
        bitmap_format="png",
        sizes=list(ICO_SIZES),
        append_images=sub_images,
    )
    return buf.getvalue()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _reject_non_finite_json(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant rejected: {token}")


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON object key rejected: {key!r}")
        obj[key] = val
    return obj


def _parse_strict_int(value: Any, *, min_val: int, max_val: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < min_val or value > max_val:
        return None
    return value


def _read_bounded_bytes(path: Path, max_bytes: int) -> bytes | None:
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
        return None
    try:
        st = os.fstat(fd)
    except BaseException:
        os.close(fd)
        raise
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        raise ValueError(f"Non-regular file rejected: {path}")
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
        return None
    except BaseException:
        if not fd_owned:
            try:
                os.close(fd)
            except OSError:
                pass
        raise
    if total == 0 or total > max_bytes:
        return None
    return b"".join(chunks)


def _validate_build_targets(icons_dir: Path, ico_path: Path) -> str | None:
    if ".." in icons_dir.parts or ".." in ico_path.parts:
        return "Output path contains unsafe '..' component"
    atlas_path = icons_dir / ATLAS_FILENAME
    registry_path = icons_dir / REGISTRY_FILENAME
    try:
        _reject_symlink_output(atlas_path, icons_dir)
        _reject_symlink_output(registry_path, icons_dir)
        _reject_symlink_output(ico_path, ico_path.parent)
    except ValueError as exc:
        return str(exc)
    try:
        if os.path.lexists(icons_dir):
            st_dir = os.lstat(icons_dir)
            if stat.S_ISLNK(st_dir.st_mode) or not stat.S_ISDIR(st_dir.st_mode):
                return f"Icons output directory path is not a directory: {icons_dir}"
        if os.path.lexists(ico_path.parent):
            st_ico_dir = os.lstat(ico_path.parent)
            if stat.S_ISLNK(st_ico_dir.st_mode) or not stat.S_ISDIR(st_ico_dir.st_mode):
                return f"App icon output directory path is not a directory: {ico_path.parent}"
        for target, label in (
            (atlas_path, "Atlas output path"),
            (registry_path, "Registry output path"),
            (ico_path, "App icon output path"),
        ):
            if os.path.lexists(target):
                st = os.lstat(target)
                if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                    return f"{label} is not a regular file: {target}"
    except OSError as exc:
        return f"Output path validation error: {exc}"
    return None


def _validate_preview_targets(preview_dir: Path, preview_files: list[str]) -> str | None:
    if ".." in preview_dir.parts:
        return f"Preview directory contains unsafe '..' component: {preview_dir}"
    if preview_dir.is_symlink() or _has_symlink_ancestor(preview_dir):
        return f"Symlink output directory rejected: {preview_dir}"
    try:
        if os.path.lexists(preview_dir):
            st_dir = os.lstat(preview_dir)
            if stat.S_ISLNK(st_dir.st_mode) or not stat.S_ISDIR(st_dir.st_mode):
                return f"Preview output directory path is not a directory: {preview_dir}"
        for fname in preview_files:
            target = preview_dir / fname
            _reject_symlink_output(target, preview_dir)
            if os.path.lexists(target):
                st = os.lstat(target)
                if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                    return f"Preview output path is not a regular file: {target}"
    except (ValueError, OSError) as exc:
        return str(exc)
    return None


def _validate_png_chunks(
    png_bytes: bytes,
    *,
    expected_width: int,
    expected_height: int,
) -> str | None:
    """`Image.open()` 호출 전에 PNG 시그니처, IHDR 해상도, 텍스트/압축 청크 폭탄, IEND 배치를 검증한다."""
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


# ---------------------------------------------------------------------------
# 정적 배치 모듈 로더 (`importlib` 미사용, `--only` 격리 보장)
# ---------------------------------------------------------------------------


def _load_batch_module(batch_name: str) -> Any:
    if batch_name == "equipment":
        from icon_art import equipment as mod

        return mod
    if batch_name == "resources":
        from icon_art import resources as mod

        return mod
    if batch_name == "consumables":
        from icon_art import consumables as mod

        return mod
    if batch_name == "world_items":
        from icon_art import world_items as mod

        return mod
    if batch_name == "skills_status":
        from icon_art import skills_status as mod

        return mod
    if batch_name == "ui_tier2":
        from icon_art import ui_tier2 as mod

        return mod
    raise ValueError(f"Unknown batch name: {batch_name!r}")


def _render_single_batch(batch_name: str) -> tuple[dict[str, Image.Image], Any]:
    mod = _load_batch_module(batch_name)
    render_fn = getattr(mod, "render_batch", None)
    if not callable(render_fn):
        raise RuntimeError(f"Batch module {batch_name!r} does not expose callable render_batch()")
    rendered = render_fn()
    if not isinstance(rendered, dict):
        raise RuntimeError(f"Batch module {batch_name!r}.render_batch() must return dict[str, Image.Image]")
    return rendered, mod


def _render_all_batches() -> tuple[dict[str, Image.Image], Image.Image | None, dict[str, dict[str, Image.Image]]]:
    all_icons: dict[str, Image.Image] = {}
    per_batch: dict[str, dict[str, Image.Image]] = {}
    app_icon: Image.Image | None = None
    for batch_name in manifest.BATCH_NAMES:
        batch_icons, mod = _render_single_batch(batch_name)
        per_batch[batch_name] = batch_icons
        for icon_id, img in batch_icons.items():
            if icon_id in all_icons:
                raise ValueError(f"Duplicate icon ID across batches: {icon_id!r} (in {batch_name})")
            all_icons[icon_id] = img
        if batch_name == "ui_tier2":
            app_fn = getattr(mod, "render_app_icon", None)
            if callable(app_fn):
                app_icon = app_fn()
    return all_icons, app_icon, per_batch


# ---------------------------------------------------------------------------
# 패킹 · 유효성 검증
# ---------------------------------------------------------------------------


def _count_visible_colors(img: Image.Image) -> tuple[int, int]:
    """(불투명/가시 픽셀 수, 서로 다른 가시 RGBA 색상 수)를 반환한다."""
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    raw = rgba.tobytes()
    visible_pixels = 0
    colors: set[int] = set()
    for i in range(0, len(raw), 4):
        a = raw[i + 3]
        if a >= 16:
            visible_pixels += 1
            colors.add((raw[i] << 24) | (raw[i + 1] << 16) | (raw[i + 2] << 8) | a)
    return visible_pixels, len(colors)


def validate_rendered_icons(
    icons: dict[str, Image.Image],
    expected_ids: list[str],
    *,
    tile_size: int = manifest.TILE_SIZE,
    min_visible_colors: int = _MIN_VISIBLE_COLORS,
) -> list[str]:
    """렌더링된 개별 아이콘 딕셔너리를 누락/고아/규격/투명/단색 퇴화 기준으로 검증한다."""
    errors: list[str] = []
    expected_set = set(expected_ids)
    actual_set = set(icons.keys())

    missing = sorted(expected_set - actual_set)
    orphan = sorted(actual_set - expected_set)
    if missing:
        errors.append(f"Missing {len(missing)} icon(s): {missing[:10]}")
    if orphan:
        errors.append(f"Orphan {len(orphan)} icon(s): {orphan[:10]}")

    for icon_id in sorted(expected_set & actual_set):
        if not _ICON_ID_RE.fullmatch(icon_id):
            errors.append(f"Invalid icon ID format: {icon_id!r}")
        img = icons[icon_id]
        if not isinstance(img, Image.Image):
            errors.append(f"{icon_id}: expected PIL.Image.Image, got {type(img).__name__}")
            continue
        if img.mode != "RGBA":
            errors.append(f"{icon_id}: expected RGBA mode, got {img.mode!r}")
            continue
        if img.size != (tile_size, tile_size):
            errors.append(f"{icon_id}: expected size {(tile_size, tile_size)}, got {img.size}")
            continue
        vis_count, color_count = _count_visible_colors(img)
        if vis_count == 0:
            errors.append(f"{icon_id}: completely transparent image")
        elif color_count < min_visible_colors:
            errors.append(
                f"{icon_id}: degenerate icon with only {color_count} visible color(s) (min {min_visible_colors})"
            )
    return errors


def pack_atlas(
    icons: dict[str, Image.Image],
    canonical_ids: list[str],
    aliases: dict[str, str],
    *,
    tile_size: int = manifest.TILE_SIZE,
    cols: int = manifest.ATLAS_COLS,
    rows: int = manifest.ATLAS_ROWS,
) -> tuple[Image.Image, dict[str, Any], bytes, bytes]:
    """고유 아이콘을 row-major 결정적 순서로 아틀라스에 패킹하고 PNG/JSON 바이트를 생성한다."""
    capacity = cols * rows
    if len(canonical_ids) > capacity:
        raise ValueError(f"Atlas overflow: {len(canonical_ids)} canonical icons exceed capacity {capacity}")
    if len(set(canonical_ids)) != len(canonical_ids):
        raise ValueError("canonical_ids contains duplicates")

    atlas_w = cols * tile_size
    atlas_h = rows * tile_size
    atlas = Image.new("RGBA", (atlas_w, atlas_h), (0, 0, 0, 0))
    entries: dict[str, dict[str, Any]] = {}

    for idx, icon_id in enumerate(canonical_ids):
        if icon_id not in icons:
            raise ValueError(f"Missing canonical icon during pack: {icon_id!r}")
        img = icons[icon_id]
        rgba = img if img.mode == "RGBA" else img.convert("RGBA")
        if rgba.size != (tile_size, tile_size):
            raise ValueError(f"Icon {icon_id!r} has wrong size {rgba.size}, expected {(tile_size, tile_size)}")
        x = (idx % cols) * tile_size
        y = (idx // cols) * tile_size
        atlas.paste(rgba, (x, y))
        entries[icon_id] = {
            "x": x,
            "y": y,
            "w": tile_size,
            "h": tile_size,
            "sha256": palette.canvas_sha256(rgba),
        }

    for alias_id, target_id in sorted(aliases.items()):
        if alias_id in entries:
            raise ValueError(f"Alias ID collides with canonical entry: {alias_id!r}")
        target = entries.get(target_id)
        if target is None or target.get("alias_of") is not None:
            raise ValueError(f"Invalid alias target: {alias_id!r} -> {target_id!r}")
        entries[alias_id] = {
            "x": target["x"],
            "y": target["y"],
            "w": target["w"],
            "h": target["h"],
            "sha256": target["sha256"],
            "alias_of": target_id,
        }

    atlas_png_bytes = encode_png_deterministic(atlas)
    registry: dict[str, Any] = {
        "schema_version": REGISTRY_SCHEMA_VERSION,
        "atlas": ATLAS_FILENAME,
        "atlas_sha256": _sha256_bytes(atlas_png_bytes),
        "tile_size": tile_size,
        "atlas_width": atlas_w,
        "atlas_height": atlas_h,
        "icons": entries,
    }
    registry_json_bytes = encode_json_deterministic(registry)
    return atlas, registry, atlas_png_bytes, registry_json_bytes


def validate_atlas_bundle(
    icons_dir: Path,
    expected_ids: list[str],
    expected_aliases: dict[str, str],
    *,
    tile_size: int = manifest.TILE_SIZE,
    expected_width: int = manifest.ATLAS_WIDTH,
    expected_height: int = manifest.ATLAS_HEIGHT,
    expected_png_bytes: bytes | None = None,
    expected_reg_bytes: bytes | None = None,
    min_visible_colors: int = _MIN_VISIBLE_COLORS,
) -> list[str]:
    """디스크 상의 `atlas.png` + `registry.json` 무결성·경계·중복·투명·결정성을 검증한다."""
    errors: list[str] = []
    if ".." in icons_dir.parts or icons_dir.is_symlink() or _has_symlink_ancestor(icons_dir):
        return [f"icons_dir is a symlink or traverses unsafe component: {icons_dir}"]
    if icons_dir.exists() and not icons_dir.is_dir():
        return [f"icons_dir is not a directory: {icons_dir}"]
    reg_path = icons_dir / REGISTRY_FILENAME
    atlas_path = icons_dir / ATLAS_FILENAME

    if reg_path.is_symlink() or not reg_path.is_file():
        return [f"Missing or symlink registry.json: {reg_path}"]
    if atlas_path.is_symlink() or not atlas_path.is_file():
        return [f"Missing or symlink atlas.png: {atlas_path}"]

    try:
        reg_bytes = _read_bounded_bytes(reg_path, _MAX_REGISTRY_BYTES)
    except (ValueError, OSError) as exc:
        return [f"registry.json unreadable, unsafe, empty, or exceeds {_MAX_REGISTRY_BYTES} bytes: {exc}"]
    if reg_bytes is None:
        return [f"registry.json unreadable, empty, or exceeds {_MAX_REGISTRY_BYTES} bytes"]
    try:
        png_bytes = _read_bounded_bytes(atlas_path, _MAX_ATLAS_FILE_BYTES)
    except (ValueError, OSError) as exc:
        return [f"atlas.png unreadable, unsafe, empty, or exceeds {_MAX_ATLAS_FILE_BYTES} bytes: {exc}"]
    if png_bytes is None:
        return [f"atlas.png unreadable, empty, or exceeds {_MAX_ATLAS_FILE_BYTES} bytes"]

    if expected_reg_bytes is not None and reg_bytes != expected_reg_bytes:
        errors.append("Determinism check failed: registry.json on disk differs from freshly built bytes")
    if expected_png_bytes is not None and png_bytes != expected_png_bytes:
        errors.append("Determinism check failed: atlas.png on disk differs from freshly built bytes")

    try:
        raw = json.loads(
            reg_bytes.decode("utf-8"),
            parse_constant=_reject_non_finite_json,
            object_pairs_hook=_reject_duplicate_json_keys,
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        return errors + [f"registry.json parse error: {exc}"]

    if not isinstance(raw, dict):
        return errors + ["registry.json root must be a JSON object"]

    sv = raw.get("schema_version")
    if type(sv) is not int or sv != REGISTRY_SCHEMA_VERSION:
        errors.append(f"Unsupported schema_version: {sv!r}")

    if raw.get("atlas") != ATLAS_FILENAME:
        errors.append(f"Unexpected atlas filename: {raw.get('atlas')!r}")

    reg_tile = _parse_strict_int(raw.get("tile_size"), min_val=1, max_val=256)
    reg_w = _parse_strict_int(raw.get("atlas_width"), min_val=1, max_val=_MAX_ATLAS_SIDE)
    reg_h = _parse_strict_int(raw.get("atlas_height"), min_val=1, max_val=_MAX_ATLAS_SIDE)
    if reg_tile != tile_size:
        errors.append(f"tile_size mismatch: {raw.get('tile_size')!r} != {tile_size}")
    if reg_w != expected_width or reg_h != expected_height:
        errors.append(f"atlas size mismatch: {(reg_w, reg_h)} != {(expected_width, expected_height)}")

    atlas_sha = raw.get("atlas_sha256")
    actual_atlas_sha = _sha256_bytes(png_bytes)
    if not isinstance(atlas_sha, str) or not _SHA256_RE.fullmatch(atlas_sha):
        errors.append(f"Malformed atlas_sha256: {atlas_sha!r}")
    elif atlas_sha != actual_atlas_sha:
        errors.append("atlas_sha256 mismatch against atlas.png")

    chunk_err = _validate_png_chunks(
        png_bytes,
        expected_width=expected_width,
        expected_height=expected_height,
    )
    if chunk_err is not None:
        return errors + [f"atlas.png invalid PNG structure: {chunk_err}"]

    try:
        with Image.open(io.BytesIO(png_bytes)) as vimg:
            vimg.verify()
        with Image.open(io.BytesIO(png_bytes)) as img:
            if img.format != "PNG":
                return errors + [f"atlas.png format is {img.format!r}, expected PNG"]
            if img.mode != "RGBA":
                return errors + [f"atlas.png mode is {img.mode!r}, expected RGBA"]
            if img.size != (expected_width, expected_height):
                return errors + [f"atlas.png pixel size {img.size} != {(expected_width, expected_height)}"]
            img.load()
            atlas_img = img.copy()
    except (OSError, SyntaxError, ValueError, IndexError, Image.UnidentifiedImageError, Image.DecompressionBombError) as exc:
        return errors + [f"atlas.png decode error: {exc}"]

    icons_obj = raw.get("icons")
    if not isinstance(icons_obj, dict):
        return errors + ["registry.json 'icons' must be a JSON object"]
    if len(icons_obj) > _MAX_REGISTRY_ICONS:
        return errors + [f"registry.json 'icons' count {len(icons_obj)} exceeds {_MAX_REGISTRY_ICONS}"]

    expected_set = set(expected_ids)
    actual_set = set(icons_obj.keys())
    missing = sorted(expected_set - actual_set)
    orphan = sorted(actual_set - expected_set)
    if missing:
        errors.append(f"Missing {len(missing)} registry ID(s): {missing[:10]}")
    if orphan:
        errors.append(f"Orphan {len(orphan)} registry ID(s): {orphan[:10]}")

    canonical_coords: dict[tuple[int, int], str] = {}
    canonical_rects: list[tuple[int, int, int, int, str]] = []
    for icon_id in sorted(icons_obj.keys()):
        entry = icons_obj[icon_id]
        if not isinstance(icon_id, str) or not _ICON_ID_RE.fullmatch(icon_id):
            errors.append(f"Invalid icon ID key: {icon_id!r}")
            continue
        if not isinstance(entry, dict):
            errors.append(f"{icon_id}: entry must be an object")
            continue

        x = _parse_strict_int(entry.get("x"), min_val=0, max_val=expected_width)
        y = _parse_strict_int(entry.get("y"), min_val=0, max_val=expected_height)
        w = _parse_strict_int(entry.get("w"), min_val=1, max_val=tile_size)
        h = _parse_strict_int(entry.get("h"), min_val=1, max_val=tile_size)
        sha = entry.get("sha256")
        if None in (x, y, w, h):
            errors.append(f"{icon_id}: invalid rect fields {entry!r}")
            continue
        assert x is not None and y is not None and w is not None and h is not None
        if w != tile_size or h != tile_size:
            errors.append(f"{icon_id}: unexpected tile size {(w, h)} != {(tile_size, tile_size)}")
        if x % tile_size != 0 or y % tile_size != 0:
            errors.append(f"{icon_id}: unaligned tile coordinate {(x, y)}")
        if x + w > expected_width or y + h > expected_height:
            errors.append(f"{icon_id}: tile rect out of bounds {(x, y, w, h)}")
            continue
        if not isinstance(sha, str) or not _SHA256_RE.fullmatch(sha):
            errors.append(f"{icon_id}: missing or malformed sha256 {sha!r}")
            continue

        has_alias_key = "alias_of" in entry
        alias_of = entry.get("alias_of")
        if has_alias_key:
            if alias_of is None:
                errors.append(f"{icon_id}: explicit null alias_of is not allowed")
                continue
            if not isinstance(alias_of, str) or alias_of == icon_id or alias_of not in icons_obj:
                errors.append(f"{icon_id}: invalid alias_of {alias_of!r}")
                continue
            target = icons_obj[alias_of]
            if not isinstance(target, dict) or target.get("alias_of") is not None:
                errors.append(f"{icon_id}: alias_of target {alias_of!r} is missing or chained")
                continue
            if icon_id not in expected_aliases:
                errors.append(f"{icon_id}: unexpected alias_of {alias_of!r}")
            elif expected_aliases[icon_id] != alias_of:
                errors.append(f"{icon_id}: alias_of {alias_of!r} != expected {expected_aliases[icon_id]!r}")
            for field in ("x", "y", "w", "h", "sha256"):
                if target.get(field) != entry.get(field):
                    errors.append(f"{icon_id}: alias {field} mismatch vs {alias_of!r}")
        else:
            if icon_id in expected_aliases:
                errors.append(f"{icon_id}: expected alias_of {expected_aliases[icon_id]!r}")
            coord = (x, y)
            if coord in canonical_coords:
                errors.append(f"{icon_id}: duplicate tile coordinate {coord} already used by {canonical_coords[coord]!r}")
            else:
                x2, y2 = x + w, y + h
                for ox1, oy1, ox2, oy2, oid in canonical_rects:
                    if x < ox2 and x2 > ox1 and y < oy2 and y2 > oy1:
                        errors.append(f"{icon_id}: overlapping tile rect {(x, y, w, h)} conflicts with {oid!r}")
                        break
                else:
                    canonical_coords[coord] = icon_id
                    canonical_rects.append((x, y, x2, y2, icon_id))

        crop = atlas_img.crop((x, y, x + w, y + h)).convert("RGBA")
        crop_sha = palette.canvas_sha256(crop)
        if crop_sha != sha:
            errors.append(f"{icon_id}: tile crop sha256 mismatch")
        if not has_alias_key:
            vis_count, color_count = _count_visible_colors(crop)
            if vis_count == 0:
                errors.append(f"{icon_id}: tile crop is completely transparent")
            elif color_count < min_visible_colors:
                errors.append(f"{icon_id}: degenerate tile crop ({color_count} visible color(s))")

    return errors


# ---------------------------------------------------------------------------
# 프리뷰 콘택트 시트 렌더러 (1× 실제 크기 + 4× nearest-neighbor)
# ---------------------------------------------------------------------------


def _load_preview_font() -> ImageFont.ImageFont:
    return ImageFont.load_default()


def render_contact_sheet(
    icons: dict[str, Image.Image],
    ids: list[str],
    title: str,
    *,
    cols: int = 6,
) -> Image.Image:
    """각 아이콘을 `SLOT_BG #182132` 위 1×(32px)와 4×(128px) nearest-neighbor로 배치한다."""
    bg_outer = palette.hex_rgba(palette.UI_BG_COLORS["bg_tooltip"])
    bg_card = palette.hex_rgba(palette.UI_BG_COLORS["bg_panel_dark"])
    bg_slot = palette.hex_rgba(palette.UI_BG_COLORS["slot_bg"])
    border = palette.hex_rgba(palette.UI_BG_COLORS["border_panel"])
    border_hi = palette.hex_rgba(palette.UI_BG_COLORS["border_gold"])
    text_main = palette.hex_rgba(palette.UI_BG_COLORS["text_primary"])
    text_muted = palette.hex_rgba(palette.UI_BG_COLORS["text_muted"])

    eff_cols = max(1, cols)
    rows = max(1, (len(ids) + eff_cols - 1) // eff_cols)
    cell_w = 192
    cell_h = 166
    pad = 12
    header_h = 40
    sheet_w = pad + eff_cols * (cell_w + pad)
    sheet_h = header_h + pad + rows * (cell_h + pad)

    sheet = Image.new("RGBA", (sheet_w, sheet_h), bg_outer)
    draw = ImageDraw.Draw(sheet)
    font = _load_preview_font()

    draw.rectangle((0, 0, sheet_w - 1, header_h - 1), fill=bg_card)
    draw.line((0, header_h - 1, sheet_w - 1, header_h - 1), fill=border_hi)
    draw.text((pad, 14), f"{title}  ({len(ids)} icons | 1x=32px, 4x=128px NN)", fill=text_main, font=font)

    for idx, icon_id in enumerate(ids):
        col = idx % eff_cols
        row = idx // eff_cols
        cx = pad + col * (cell_w + pad)
        cy = header_h + pad + row * (cell_h + pad)

        draw.rectangle((cx, cy, cx + cell_w - 1, cy + cell_h - 1), fill=bg_card, outline=border)

        # 좌측 1x 슬롯 박스 (32x32)
        s1_x, s1_y = cx + 10, cy + 12
        draw.rectangle((s1_x - 2, s1_y - 2, s1_x + 33, s1_y + 33), fill=bg_slot, outline=border)
        draw.text((s1_x + 6, s1_y + 38), "1x", fill=text_muted, font=font)

        # 우측 4x 확대 슬롯 박스 (128x128)
        s4_x, s4_y = cx + 54, cy + 10
        draw.rectangle((s4_x - 2, s4_y - 2, s4_x + 129, s4_y + 129), fill=bg_slot, outline=border)

        img = icons.get(icon_id)
        if img is not None:
            rgba = img if img.mode == "RGBA" else img.convert("RGBA")
            sheet.alpha_composite(rgba, (s1_x, s1_y))
            zoom = rgba.resize((128, 128), Image.Resampling.NEAREST)
            sheet.alpha_composite(zoom, (s4_x, s4_y))

        label = icon_id if len(icon_id) <= 28 else (icon_id[:25] + "...")
        draw.text((cx + 8, cy + 146), label, fill=text_main, font=font)

    return sheet


def render_atlas_overview(atlas_img: Image.Image, *, used_slots: int, total_slots: int) -> Image.Image:
    """전체 `1024×512` 아틀라스를 `SLOT_BG #182132` 그리드 배경 위에 시각화한다."""
    bg_outer = palette.hex_rgba(palette.UI_BG_COLORS["bg_tooltip"])
    bg_card = palette.hex_rgba(palette.UI_BG_COLORS["bg_panel_dark"])
    bg_slot = palette.hex_rgba(palette.UI_BG_COLORS["slot_bg"])
    grid_col = palette.hex_rgba("#2A354B")
    border_hi = palette.hex_rgba(palette.UI_BG_COLORS["border_gold"])
    text_main = palette.hex_rgba(palette.UI_BG_COLORS["text_primary"])

    pad = 12
    header_h = 38
    w = atlas_img.width + pad * 2
    h = atlas_img.height + header_h + pad * 2
    out = Image.new("RGBA", (w, h), bg_outer)
    draw = ImageDraw.Draw(out)
    font = _load_preview_font()

    draw.rectangle((0, 0, w - 1, header_h - 1), fill=bg_card)
    draw.line((0, header_h - 1, w - 1, header_h - 1), fill=border_hi)
    draw.text(
        (pad, 13),
        f"Voxel Frontier Icon Atlas 1024x512  ({used_slots}/{total_slots} slots, {total_slots - used_slots} free)",
        fill=text_main,
        font=font,
    )

    ox, oy = pad, header_h + pad
    draw.rectangle((ox, oy, ox + atlas_img.width - 1, oy + atlas_img.height - 1), fill=bg_slot)
    for gx in range(0, atlas_img.width, manifest.TILE_SIZE):
        draw.line((ox + gx, oy, ox + gx, oy + atlas_img.height - 1), fill=grid_col)
    for gy in range(0, atlas_img.height, manifest.TILE_SIZE):
        draw.line((ox, oy + gy, ox + atlas_img.width - 1, oy + gy), fill=grid_col)
    out.alpha_composite(atlas_img.convert("RGBA"), (ox, oy))
    return out


# ---------------------------------------------------------------------------
# 파이프라인 합성 셀프 테스트 (repo 데이터 무변경, 임시 디렉터리 격리)
# ---------------------------------------------------------------------------


def _make_synthetic_icon(seed: int) -> Image.Image:
    ramp_names = ("copper", "iron", "gold", "frost_iron", "obsidian", "crystal", "aether", "emerald")
    ramp = palette.RAMPS[ramp_names[seed % len(ramp_names)]]
    if seed % 5 == 0:
        img = palette.draw_iso_cube(
            ramp.light[:3],
            ramp.base[:3],
            ramp.dark[:3],
            style=("ore" if seed % 10 == 0 else "crystal"),
            accent_rgb=palette.RAMPS["amber"].light[:3],
            emissive=(seed % 10 != 0),
            seed=seed,
        )
    else:
        img = palette.new_canvas(32)
        palette.fill_circle(img, 15.5, 15.5, 8 + (seed % 3), ramp.base)
        img = palette.apply_shading_pass(img, ramp, rim_color=ramp.spec)
        img = palette.apply_outline(img, ramp.outline)
        if seed % 3 == 0:
            img = palette.overlay_gem(img, 16, 16, palette.RAMPS["ruby"], radius=2)
    return img


def run_self_test_pipeline() -> None:
    """`palette`, `manifest`, 패커, `--check`, 프리뷰, ICO 결정성을 임시 폴더에서 검증한다."""
    # 1. manifest 정합성 & HUD AST 비교
    manifest.verify_manifest_matches_hud_source()
    canon = manifest.get_canonical_icon_ids()
    aliases = manifest.get_alias_map()
    expected = manifest.get_expected_icon_ids()
    assert len(canon) == 465, f"Expected 465 canonical IDs, got {len(canon)}"
    assert len(aliases) == 8, f"Expected 8 aliases, got {len(aliases)}"
    assert len(expected) == 473, f"Expected 473 total IDs, got {len(expected)}"
    assert len(set(expected)) == 473

    # 2. palette 프리미티브 결정성 & 기본 기능
    c_a = _make_synthetic_icon(1)
    c_b = _make_synthetic_icon(1)
    assert palette.canvas_sha256(c_a) == palette.canvas_sha256(c_b)
    slotted = palette.draw_slot_silhouette(c_a)
    assert slotted.mode == "RGBA" and slotted.size == (32, 32)
    framed = palette.draw_emblem_frame(c_a, palette.RAMPS["ui_gold"], palette.hex_rgba("#182132"), shape="shield")
    assert framed.mode == "RGBA" and framed.size == (32, 32)
    for elem in ("fire", "frost", "poison", "lightning", "bleed", "rune", "aether", "holy", "shadow", "nature"):
        ov = palette.overlay_element(c_a, elem)
        assert ov.size == (32, 32) and ov.mode == "RGBA"

    # 3. 합성 465종 아이콘 패킹 -> 디스크 기록 -> 검증 -> 변조 검출
    synth_icons = {icon_id: _make_synthetic_icon(i + 1) for i, icon_id in enumerate(canon)}
    errs = validate_rendered_icons(synth_icons, canon)
    assert not errs, f"Synthetic render validation failed: {errs}"

    # 퇴화/투명 검출 확인
    bad_icons = dict(synth_icons)
    bad_icons[canon[0]] = palette.new_canvas(32)
    flat_img = palette.new_canvas(32)
    palette.fill_rect(flat_img, 4, 4, 20, 20, (255, 0, 0, 255))
    bad_icons[canon[1]] = flat_img
    bad_errs = validate_rendered_icons(bad_icons, canon)
    assert any("transparent" in e for e in bad_errs), bad_errs
    assert any("degenerate" in e for e in bad_errs), bad_errs

    atlas_1, reg_1, png_1, reg_b1 = pack_atlas(synth_icons, canon, aliases)
    atlas_2, reg_2, png_2, reg_b2 = pack_atlas(synth_icons, canon, aliases)
    assert png_1 == png_2, "PNG encoding is not deterministic"
    assert reg_b1 == reg_b2, "JSON encoding is not deterministic"
    assert atlas_1.size == (1024, 512) and atlas_2.size == (1024, 512)
    assert len(reg_1["icons"]) == 473 and len(reg_2["icons"]) == 473

    with tempfile.TemporaryDirectory(prefix="vf_icon_selftest_") as td:
        root = Path(td)
        out_dir = root / "icons"
        _write_bytes_atomic(out_dir / ATLAS_FILENAME, png_1, root=root)
        _write_bytes_atomic(out_dir / REGISTRY_FILENAME, reg_b1, root=root)
        bundle_errs = validate_atlas_bundle(
            out_dir,
            expected,
            aliases,
            expected_png_bytes=png_1,
            expected_reg_bytes=reg_b1,
        )
        assert not bundle_errs, f"Bundle check failed: {bundle_errs}"

        # 중복 좌표 변조 검출
        tampered_reg = json.loads(reg_b1.decode("utf-8"))
        tampered_reg["icons"][canon[1]]["x"] = tampered_reg["icons"][canon[0]]["x"]
        tampered_reg["icons"][canon[1]]["y"] = tampered_reg["icons"][canon[0]]["y"]
        _write_bytes_atomic(out_dir / REGISTRY_FILENAME, encode_json_deterministic(tampered_reg), root=root)
        dup_errs = validate_atlas_bundle(out_dir, expected, aliases)
        assert any("duplicate tile coordinate" in e for e in dup_errs), dup_errs

        # 복구 후 SHA 불일치 변조 검출
        _write_bytes_atomic(out_dir / REGISTRY_FILENAME, reg_b1, root=root)
        tampered_png = bytearray(png_1)
        tampered_png[len(tampered_png) // 2] ^= 0xFF
        _write_bytes_atomic(out_dir / ATLAS_FILENAME, bytes(tampered_png), root=root)
        sha_errs = validate_atlas_bundle(out_dir, expected, aliases)
        assert any("mismatch" in e or "decode" in e for e in sha_errs), sha_errs

        # 프리뷰 콘택트 시트 & 오버뷰
        sheet = render_contact_sheet(synth_icons, canon[:12], "self-test")
        assert sheet.mode == "RGBA" and sheet.width > 1000 and sheet.height > 200
        overview = render_atlas_overview(atlas_1, used_slots=len(canon), total_slots=manifest.ATLAS_SLOTS)
        assert overview.size == (1048, 574)

        # ICO 4종 사이즈 & 결정성 확인
        ico_base = _make_synthetic_icon(7).resize((256, 256), Image.Resampling.NEAREST)
        ico_1 = build_app_ico_bytes(ico_base)
        ico_2 = build_app_ico_bytes(ico_base)
        assert ico_1 == ico_2, "ICO encoding is not deterministic"
        ico_path = root / "icon.ico"
        _write_bytes_atomic(ico_path, ico_1, root=root)
        with Image.open(ico_path) as ico_img:
            found_sizes = set(ico_img.info.get("sizes", ()))
            assert set(ICO_SIZES).issubset(found_sizes), f"ICO missing sizes: {found_sizes}"

    print("SELF-TEST PIPELINE OK: canonical=465 aliases=8 total=473 free=47 ico_sizes=16/32/48/256")


# ---------------------------------------------------------------------------
# CLI 진입점
# ---------------------------------------------------------------------------


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Voxel Frontier custom pixel-art icon pipeline")
    parser.add_argument("--build", action="store_true", help="Build atlas.png, registry.json, and packaging/icon.ico")
    parser.add_argument(
        "--only",
        choices=manifest.BATCH_NAMES,
        default=None,
        help="Operate on a single batch in memory (never modifies shared atlas/registry/ico)",
    )
    parser.add_argument("--check", action="store_true", help="Validate icons, atlas integrity, and determinism")
    parser.add_argument("--preview", action="store_true", help="Write contact-sheet previews under preview dir")
    parser.add_argument("--self-test-pipeline", action="store_true", help="Run synthetic pipeline self-test in temp dir")
    parser.add_argument("--icons-dir", type=Path, default=DEFAULT_ICONS_DIR, help="Output/check dir for atlas & registry")
    parser.add_argument("--ico-path", type=Path, default=DEFAULT_ICO_PATH, help="Output path for packaging/icon.ico")
    parser.add_argument("--preview-dir", type=Path, default=DEFAULT_PREVIEW_DIR, help="Output dir for contact sheets")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    if args.self_test_pipeline:
        run_self_test_pipeline()
        return 0

    if not (args.build or args.check or args.preview or args.only):
        parser.print_help()
        return 2

    # HUD AST drift sanity check
    manifest.verify_manifest_matches_hud_source()

    try:
        if args.only is not None:
            batch_name: str = args.only
            if args.build:
                parser.error("--build cannot be combined with --only (partial builds must not overwrite shared atlas)")
            batch_expected = manifest.get_batch_ids(batch_name)
            batch_icons, _ = _render_single_batch(batch_name)
            errs = validate_rendered_icons(batch_icons, batch_expected)
            if args.check:
                batch_icons_2, _ = _render_single_batch(batch_name)
                if set(batch_icons.keys()) != set(batch_icons_2.keys()):
                    errs.append(f"{batch_name}: non-deterministic icon key set across renders")
                else:
                    for iid in batch_expected:
                        if iid in batch_icons and iid in batch_icons_2:
                            if palette.canvas_sha256(batch_icons[iid]) != palette.canvas_sha256(batch_icons_2[iid]):
                                errs.append(f"{batch_name}: non-deterministic pixels for {iid}")
            if args.preview:
                preview_err = _validate_preview_targets(args.preview_dir, [f"{batch_name}.png"])
                if preview_err is not None:
                    print(f"ERROR: {preview_err}", file=sys.stderr)
                    return 1
                sheet = render_contact_sheet(batch_icons, batch_expected, f"Batch: {batch_name}")
                out_path = args.preview_dir / f"{batch_name}.png"
                _write_bytes_atomic(out_path, encode_png_deterministic(sheet), root=args.preview_dir)
                print(f"Wrote preview: {out_path}")
            if errs:
                for e in errs:
                    print(f"ERROR: {e}", file=sys.stderr)
                return 1
            print(f"BATCH OK: {batch_name} ({len(batch_expected)} icons)")
            return 0

        canonical_ids = manifest.get_canonical_icon_ids()
        aliases = manifest.get_alias_map()
        expected_ids = manifest.get_expected_icon_ids()

        all_icons, app_icon, per_batch = _render_all_batches()
    except ImportError as exc:
        print(f"ERROR: Missing required module: {exc}", file=sys.stderr)
        return 1

    render_errs = validate_rendered_icons(all_icons, canonical_ids)
    if render_errs:
        for e in render_errs:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1

    atlas_img, _reg, png_bytes, reg_bytes = pack_atlas(all_icons, canonical_ids, aliases)

    ico_bytes: bytes | None = None
    if app_icon is not None:
        ico_bytes = build_app_ico_bytes(app_icon)

    if args.build:
        if ico_bytes is None:
            print("ERROR: ui_tier2.render_app_icon() missing; cannot build packaging/icon.ico", file=sys.stderr)
            return 1
        target_err = _validate_build_targets(args.icons_dir, args.ico_path)
        if target_err is not None:
            print(f"ERROR: {target_err}", file=sys.stderr)
            return 1
        _write_bytes_atomic(args.icons_dir / ATLAS_FILENAME, png_bytes, root=args.icons_dir)
        _write_bytes_atomic(args.icons_dir / REGISTRY_FILENAME, reg_bytes, root=args.icons_dir)
        _write_bytes_atomic(args.ico_path, ico_bytes, root=args.ico_path.parent)
        print(
            f"Built atlas ({len(canonical_ids)} canonical, {len(aliases)} aliases, "
            f"{manifest.ATLAS_SLOTS - len(canonical_ids)} free): {args.icons_dir}"
        )
        print(f"Built app icon: {args.ico_path}")

    if args.check:
        check_errs = validate_atlas_bundle(
            args.icons_dir,
            expected_ids,
            aliases,
            expected_png_bytes=png_bytes,
            expected_reg_bytes=reg_bytes,
        )
        if ico_bytes is None:
            check_errs.append("ui_tier2.render_app_icon() missing; cannot verify packaging/icon.ico")
        if ".." in args.ico_path.parts or args.ico_path.is_symlink() or _has_symlink_ancestor(args.ico_path) or not args.ico_path.is_file():
            check_errs.append(f"Missing or symlink app icon: {args.ico_path}")
        else:
            try:
                disk_ico = _read_bounded_bytes(args.ico_path, _MAX_ICO_FILE_BYTES)
            except (ValueError, OSError) as exc:
                check_errs.append(f"App icon unreadable, unsafe, or non-regular file: {exc}")
            else:
                if disk_ico is None:
                    check_errs.append(f"App icon unreadable, empty, or exceeds {_MAX_ICO_FILE_BYTES} bytes")
                else:
                    if ico_bytes is not None and disk_ico != ico_bytes:
                        check_errs.append(f"Determinism check failed: {args.ico_path} differs from freshly built ICO")
                    try:
                        with Image.open(io.BytesIO(disk_ico)) as ico_img:
                            sizes = set(ico_img.info.get("sizes", ()))
                            if not set(ICO_SIZES).issubset(sizes):
                                check_errs.append(f"App icon missing required sizes {ICO_SIZES}, found {sorted(sizes)}")
                        for sz in ICO_SIZES:
                            with Image.open(io.BytesIO(disk_ico)) as sz_img:
                                sz_img.size = sz
                                sz_img.load()
                    except (OSError, ValueError, SyntaxError, Image.UnidentifiedImageError) as exc:
                        check_errs.append(f"App icon decode error: {exc}")

        if check_errs:
            for e in check_errs:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(
            f"CHECK OK: canonical={len(canonical_ids)} aliases={len(aliases)} "
            f"total={len(expected_ids)} free={manifest.ATLAS_SLOTS - len(canonical_ids)}"
        )

    if args.preview:
        preview_files = [f"{b}.png" for b in manifest.BATCH_NAMES] + ["atlas_overview.png"]
        preview_err = _validate_preview_targets(args.preview_dir, preview_files)
        if preview_err is not None:
            print(f"ERROR: {preview_err}", file=sys.stderr)
            return 1
        for batch_name in manifest.BATCH_NAMES:
            batch_ids = manifest.get_batch_ids(batch_name)
            sheet = render_contact_sheet(per_batch[batch_name], batch_ids, f"Batch: {batch_name}")
            out_path = args.preview_dir / f"{batch_name}.png"
            _write_bytes_atomic(out_path, encode_png_deterministic(sheet), root=args.preview_dir)
        overview = render_atlas_overview(
            atlas_img,
            used_slots=len(canonical_ids),
            total_slots=manifest.ATLAS_SLOTS,
        )
        ov_path = args.preview_dir / "atlas_overview.png"
        _write_bytes_atomic(ov_path, encode_png_deterministic(overview), root=args.preview_dir)
        print(f"Wrote contact-sheet previews to: {args.preview_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
