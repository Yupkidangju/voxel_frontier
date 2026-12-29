#!/usr/bin/env python3
"""Offline GLB 2.0 conversion, decimation, texture-baking, and registry CLI.

Converts high-poly (up to 1M+ triangle, rigged & animated) GLB 2.0 assets into
lightweight Voxel Frontier runtime assets under
``src/voxel_frontier/data/models/<role>/<id>/`` and registers them atomically in
``registry.json``.

Pure Python stdlib + Pillow only (zero numpy dependency). Lives outside ``src/``
so runtime packaging and AST security/isolation invariants stay untouched.

Usage:
    # Convert & register
    python3 tools/import_glb.py \\
        --input model.glb --role monster --id goblin_warlord --verify

    # Remove & unregister (restores procedural fallback)
    python3 tools/import_glb.py --remove --role monster --id goblin_warlord
"""

from __future__ import annotations

import argparse
import array
import base64
import hashlib
import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

# ---------------------------------------------------------------------------
# Constants & Safety Limits
# ---------------------------------------------------------------------------

VALID_ROLES: tuple[str, ...] = ("player", "monster", "npc")
ID_PATTERN = re.compile(r"\A[a-z0-9_]{1,48}\Z")
MAX_INPUT_BYTES: int = 512 * 1024 * 1024  # 512 MB cap
MAX_OUTPUT_TRIS: int = 4000
DEFAULT_TARGET_TRIS: int = 1800
DEFAULT_TEX_SIZE: int = 128
REGISTRY_SCHEMA_VERSION: int = 1

GLB_MAGIC: bytes = b"glTF"
GLB_VERSION: int = 2
CHUNK_JSON: int = 0x4E4F534A  # b"JSON"
CHUNK_BIN: int = 0x004E4942   # b"BIN\x00"

REPO_ROOT: Path = Path(__file__).resolve().parent.parent
DEFAULT_MODELS_DIR: Path = REPO_ROOT / "src" / "voxel_frontier" / "data" / "models"

# glTF 2.0 componentType -> (struct/array code, byte size, norm divisor)
_COMP_INFO: dict[int, tuple[str, int, float]] = {
    5120: ("b", 1, 127.0),    # BYTE
    5121: ("B", 1, 255.0),    # UNSIGNED_BYTE
    5122: ("h", 2, 32767.0),  # SHORT
    5123: ("H", 2, 65535.0),  # UNSIGNED_SHORT
    5125: ("I", 4, 4294967295.0),  # UNSIGNED_INT
    5126: ("f", 4, 1.0),      # FLOAT
}

_TYPE_COUNTS: dict[str, int] = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT2": 4,
    "MAT3": 9,
    "MAT4": 16,
}

# Blender headless decimation script (written to temp dir only when blender backend used)
_BLENDER_DECIMATE_SCRIPT = """import bpy
import sys

argv = sys.argv
argv = argv[argv.index("--") + 1 :]
in_path, out_path, target_tris = argv[0], argv[1], int(argv[2])

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=in_path)

meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
total_tris = 0
for obj in meshes:
    total_tris += sum(max(0, len(p.vertices) - 2) for p in obj.data.polygons)

if total_tris > target_tris and total_tris > 0:
    ratio = max(0.0005, min(1.0, float(target_tris) / float(total_tris)))
    for obj in meshes:
        mod = obj.modifiers.new(name="VFDecimate", type="DECIMATE")
        mod.decimate_type = "COLLAPSE"
        mod.ratio = ratio
        mod.use_collapse_triangulate = True
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_apply(modifier=mod.name)

bpy.ops.export_scene.gltf(
    filepath=out_path,
    export_format="GLB",
    export_apply=False,
    export_skins=True,
    export_animations=True,
    export_texcoords=True,
    export_normals=True,
)
"""


# ---------------------------------------------------------------------------
# Path & Validation Helpers
# ---------------------------------------------------------------------------


def validate_role_and_id(role: str, target_id: str) -> tuple[str, str]:
    """Validate model role and identifier against strict allowlists."""
    if not isinstance(role, str) or role not in VALID_ROLES:
        raise ValueError(f"Invalid role {role!r}; expected one of {VALID_ROLES}")
    if not isinstance(target_id, str) or not ID_PATTERN.fullmatch(target_id):
        raise ValueError(
            f"Invalid id {target_id!r}; must match \\A[a-z0-9_]{{1,48}}\\Z"
        )
    return role, target_id


def _reject_symlink(path: Path) -> None:
    """Raise ValueError if ``path`` is a symbolic link."""
    if path.is_symlink():
        raise ValueError(f"Symlink path is not allowed: {path}")


def _check_containment(base_dir: Path, target: Path) -> Path:
    """Ensure ``target`` (and every existing component below ``base_dir``) is not a symlink and stays within ``base_dir``."""
    _reject_symlink(base_dir)
    base_resolved = base_dir.resolve()
    # Walk relative components from base_dir down to target checking for symlinks
    try:
        rel = target.relative_to(base_dir)
    except ValueError:
        resolved_t = target.resolve()
        if not resolved_t.is_relative_to(base_resolved):
            raise ValueError(f"Path escapes models directory: {target}")
        rel = resolved_t.relative_to(base_resolved)

    cur = base_dir
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Symlink component rejected inside models dir: {cur}")

    resolved = target.resolve()
    if not resolved.is_relative_to(base_resolved):
        raise ValueError(f"Resolved path escapes models directory: {target}")
    return resolved


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    """Write bytes atomically via sibling temp file + fsync + os.replace."""
    _reject_symlink(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    _reject_symlink(tmp_path)
    try:
        with open(tmp_path, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists() and not tmp_path.is_symlink():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _atomic_write_json(path: Path, obj: dict[str, Any]) -> None:
    """Serialize JSON deterministically (allow_nan=False) and write atomically."""
    encoded = (json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode(
        "utf-8"
    )
    _atomic_write_bytes(path, encoded)


def resolve_default_target_height(role: str, target_id: str) -> float:
    """Determine default world height (meters) for a role/id pair."""
    validate_role_and_id(role, target_id)
    if role in ("player", "npc"):
        return 1.75
    # role == "monster": try catalog lookup first
    src_dir = str(REPO_ROOT / "src")
    added = False
    if src_dir not in sys.path and (REPO_ROOT / "src" / "voxel_frontier").is_dir():
        sys.path.insert(0, src_dir)
        added = True
    try:
        from voxel_frontier.data.catalog.enemies import ENEMIES  # type: ignore

        edef = ENEMIES.get(target_id)
        if edef is not None and hasattr(edef, "size") and len(edef.size) >= 2:
            h = float(edef.size[1])
            if math.isfinite(h) and h > 0.05:
                return h
    except Exception:
        pass
    finally:
        if added and src_dir in sys.path:
            try:
                sys.path.remove(src_dir)
            except ValueError:
                pass
    return 1.5


# ---------------------------------------------------------------------------
# Pure-Python 4x4 Matrix & Quaternion Math (row-major internal layout)
# ---------------------------------------------------------------------------

Mat4 = list[float]  # length 16, row-major


def _mat4_identity() -> Mat4:
    return [
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]


def _mat4_mul(a: Mat4, b: Mat4) -> Mat4:
    out = [0.0] * 16
    for r in range(4):
        r4 = r * 4
        a0, a1, a2, a3 = a[r4], a[r4 + 1], a[r4 + 2], a[r4 + 3]
        out[r4]     = a0 * b[0] + a1 * b[4] + a2 * b[8]  + a3 * b[12]
        out[r4 + 1] = a0 * b[1] + a1 * b[5] + a2 * b[9]  + a3 * b[13]
        out[r4 + 2] = a0 * b[2] + a1 * b[6] + a2 * b[10] + a3 * b[14]
        out[r4 + 3] = a0 * b[3] + a1 * b[7] + a2 * b[11] + a3 * b[15]
    return out


def _mat4_from_col_major(cm: list[float] | tuple[float, ...]) -> Mat4:
    return [
        cm[0], cm[4], cm[8],  cm[12],
        cm[1], cm[5], cm[9],  cm[13],
        cm[2], cm[6], cm[10], cm[14],
        cm[3], cm[7], cm[11], cm[15],
    ]


def _mat4_to_col_major(rm: Mat4) -> list[float]:
    return [
        rm[0], rm[4], rm[8],  rm[12],
        rm[1], rm[5], rm[9],  rm[13],
        rm[2], rm[6], rm[10], rm[14],
        rm[3], rm[7], rm[11], rm[15],
    ]


def _mat4_from_trs(
    t: tuple[float, float, float] | list[float],
    q: tuple[float, float, float, float] | list[float],
    s: tuple[float, float, float] | list[float],
) -> Mat4:
    qx, qy, qz, qw = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if n > 1e-12:
        qx /= n
        qy /= n
        qz /= n
        qw /= n
    else:
        qx, qy, qz, qw = 0.0, 0.0, 0.0, 1.0
    sx, sy, sz = float(s[0]), float(s[1]), float(s[2])
    tx, ty, tz = float(t[0]), float(t[1]), float(t[2])

    r00 = 1.0 - 2.0 * (qy * qy + qz * qz)
    r01 = 2.0 * (qx * qy - qz * qw)
    r02 = 2.0 * (qx * qz + qy * qw)

    r10 = 2.0 * (qx * qy + qz * qw)
    r11 = 1.0 - 2.0 * (qx * qx + qz * qz)
    r12 = 2.0 * (qy * qz - qx * qw)

    r20 = 2.0 * (qx * qz - qy * qw)
    r21 = 2.0 * (qy * qz + qx * qw)
    r22 = 1.0 - 2.0 * (qx * qx + qy * qy)

    return [
        r00 * sx, r01 * sy, r02 * sz, tx,
        r10 * sx, r11 * sy, r12 * sz, ty,
        r20 * sx, r21 * sy, r22 * sz, tz,
        0.0,      0.0,      0.0,      1.0,
    ]


def _mat4_inv(m: Mat4) -> Mat4:
    """Invert a 4x4 row-major matrix via Gauss-Jordan with partial pivoting."""
    aug = [
        [m[0],  m[1],  m[2],  m[3],  1.0, 0.0, 0.0, 0.0],
        [m[4],  m[5],  m[6],  m[7],  0.0, 1.0, 0.0, 0.0],
        [m[8],  m[9],  m[10], m[11], 0.0, 0.0, 1.0, 0.0],
        [m[12], m[13], m[14], m[15], 0.0, 0.0, 0.0, 1.0],
    ]
    for col in range(4):
        pivot_row = max(range(col, 4), key=lambda r: abs(aug[r][col]))
        pivot_val = aug[pivot_row][col]
        if abs(pivot_val) < 1e-14:
            return _mat4_identity()
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]
        inv_p = 1.0 / pivot_val
        row_c = aug[col]
        for j in range(8):
            row_c[j] *= inv_p
        for r in range(4):
            if r == col:
                continue
            factor = aug[r][col]
            if factor != 0.0:
                row_r = aug[r]
                for j in range(8):
                    row_r[j] -= factor * row_c[j]
    return [
        aug[0][4], aug[0][5], aug[0][6], aug[0][7],
        aug[1][4], aug[1][5], aug[1][6], aug[1][7],
        aug[2][4], aug[2][5], aug[2][6], aug[2][7],
        aug[3][4], aug[3][5], aug[3][6], aug[3][7],
    ]


def _mat4_normal_mat3(m: Mat4) -> list[float]:
    """Inverse-transpose of the upper-left 3x3 of ``m`` (9 floats, row-major)."""
    a, b, c = m[0], m[1], m[2]
    d, e, f = m[4], m[5], m[6]
    g, h, i = m[8], m[9], m[10]
    c00 = e * i - f * h
    c01 = -(d * i - f * g)
    c02 = d * h - e * g
    c10 = -(b * i - c * h)
    c11 = a * i - c * g
    c12 = -(a * h - b * g)
    c20 = b * f - c * e
    c21 = -(a * f - c * d)
    c22 = a * e - b * d
    det = a * c00 + b * c01 + c * c02
    if abs(det) < 1e-14:
        return [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    inv_det = 1.0 / det
    # Cofactor matrix divided by det IS inverse-transpose!
    return [
        c00 * inv_det, c01 * inv_det, c02 * inv_det,
        c10 * inv_det, c11 * inv_det, c12 * inv_det,
        c20 * inv_det, c21 * inv_det, c22 * inv_det,
    ]


def _node_local_matrix(node: dict[str, Any]) -> Mat4:
    if "matrix" in node:
        raw_m = node["matrix"]
        if len(raw_m) != 16:
            raise ValueError("Node matrix must have 16 floats")
        return _mat4_from_col_major([float(v) for v in raw_m])
    t = node.get("translation", (0.0, 0.0, 0.0))
    r = node.get("rotation", (0.0, 0.0, 0.0, 1.0))
    s = node.get("scale", (1.0, 1.0, 1.0))
    return _mat4_from_trs(t, r, s)


def _mat4_max_diff(a: Mat4, b: Mat4) -> float:
    return max(abs(x - y) for x, y in zip(a, b))


# ---------------------------------------------------------------------------
# Stage 1: GLB 2.0 Parsing, Validation & Packing
# ---------------------------------------------------------------------------


def _decode_data_uri(uri: str) -> bytes:
    if not uri.startswith("data:"):
        raise ValueError(f"External non-embedded URI is not supported: {uri!r}")
    comma = uri.find(",")
    if comma < 0:
        raise ValueError("Malformed data URI")
    header = uri[:comma]
    body = uri[comma + 1 :]
    if ";base64" in header:
        return base64.b64decode(body)
    return body.encode("utf-8")


def _resolve_buffers(gltf: dict[str, Any], bin_chunk: bytes) -> list[bytes]:
    buffers_spec = gltf.get("buffers", [])
    if not isinstance(buffers_spec, list):
        raise ValueError("glTF 'buffers' must be a list")
    resolved: list[bytes] = []
    for idx, bspec in enumerate(buffers_spec):
        if not isinstance(bspec, dict):
            raise ValueError(f"buffer[{idx}] must be an object")
        byte_length = bspec.get("byteLength")
        if not isinstance(byte_length, int) or byte_length < 0:
            raise ValueError(f"buffer[{idx}] has invalid byteLength")
        uri = bspec.get("uri")
        if uri is None:
            if idx != 0:
                raise ValueError(f"buffer[{idx}] missing uri and not BIN chunk")
            buf_bytes = bin_chunk
        else:
            if not isinstance(uri, str):
                raise ValueError(f"buffer[{idx}] uri must be a string")
            buf_bytes = _decode_data_uri(uri)
        if byte_length > len(buf_bytes):
            raise ValueError(
                f"buffer[{idx}] byteLength ({byte_length}) exceeds actual bytes ({len(buf_bytes)})"
            )
        resolved.append(buf_bytes)
    return resolved


def _validate_gltf_ranges(gltf: dict[str, Any], buffers: list[bytes]) -> None:
    """Validate every bufferView and accessor byte range against BIN/buffer lengths."""
    bvs = gltf.get("bufferViews", [])
    if not isinstance(bvs, list):
        raise ValueError("glTF 'bufferViews' must be a list")

    for idx, bv in enumerate(bvs):
        if not isinstance(bv, dict):
            raise ValueError(f"bufferView[{idx}] must be an object")
        b_idx = bv.get("buffer")
        if not isinstance(b_idx, int) or b_idx < 0 or b_idx >= len(buffers):
            raise ValueError(f"bufferView[{idx}] references invalid buffer {b_idx}")
        b_off = bv.get("byteOffset", 0)
        b_len = bv.get("byteLength")
        if not isinstance(b_off, int) or b_off < 0:
            raise ValueError(f"bufferView[{idx}] invalid byteOffset {b_off}")
        if not isinstance(b_len, int) or b_len < 0:
            raise ValueError(f"bufferView[{idx}] invalid byteLength {b_len}")
        if b_off + b_len > len(buffers[b_idx]):
            raise ValueError(
                f"bufferView[{idx}] range [{b_off}, {b_off + b_len}) exceeds buffer[{b_idx}] ({len(buffers[b_idx])})"
            )
        stride = bv.get("byteStride")
        if stride is not None:
            if not isinstance(stride, int) or stride < 4 or stride > 252 or stride % 4 != 0:
                raise ValueError(f"bufferView[{idx}] invalid byteStride {stride}")

    accs = gltf.get("accessors", [])
    if not isinstance(accs, list):
        raise ValueError("glTF 'accessors' must be a list")

    for idx, acc in enumerate(accs):
        if not isinstance(acc, dict):
            raise ValueError(f"accessor[{idx}] must be an object")
        ctype = acc.get("componentType")
        atype = acc.get("type")
        count = acc.get("count")
        a_off = acc.get("byteOffset", 0)
        if ctype not in _COMP_INFO:
            raise ValueError(f"accessor[{idx}] unsupported componentType {ctype}")
        if atype not in _TYPE_COUNTS:
            raise ValueError(f"accessor[{idx}] unsupported type {atype}")
        if not isinstance(count, int) or count < 0:
            raise ValueError(f"accessor[{idx}] invalid count {count}")
        if not isinstance(a_off, int) or a_off < 0:
            raise ValueError(f"accessor[{idx}] invalid byteOffset {a_off}")

        bv_idx = acc.get("bufferView")
        if bv_idx is not None:
            if not isinstance(bv_idx, int) or bv_idx < 0 or bv_idx >= len(bvs):
                raise ValueError(f"accessor[{idx}] invalid bufferView {bv_idx}")
            bv = bvs[bv_idx]
            _, comp_size, _ = _COMP_INFO[ctype]
            num_comps = _TYPE_COUNTS[atype]
            elem_bytes = comp_size * num_comps
            stride = bv.get("byteStride") or elem_bytes
            if stride < elem_bytes:
                raise ValueError(
                    f"accessor[{idx}] byteStride ({stride}) < element size ({elem_bytes})"
                )
            if count > 0:
                end_off = a_off + (count - 1) * stride + elem_bytes
                if end_off > bv["byteLength"]:
                    raise ValueError(
                        f"accessor[{idx}] end offset ({end_off}) exceeds bufferView[{bv_idx}] byteLength ({bv['byteLength']})"
                    )


def parse_glb(
    path_or_bytes: Path | bytes,
    *,
    max_bytes: int = MAX_INPUT_BYTES,
) -> tuple[dict[str, Any], bytes]:
    """Parse and validate a GLB 2.0 file or raw bytes.

    Returns ``(gltf_json_dict, bin_chunk_bytes)``.
    """
    if isinstance(path_or_bytes, (bytes, bytearray, memoryview)):
        raw = bytes(path_or_bytes)
        if len(raw) > max_bytes:
            raise ValueError(
                f"GLB size ({len(raw)} bytes) exceeds limit ({max_bytes} bytes)"
            )
    else:
        path = Path(path_or_bytes)
        _reject_symlink(path)
        if not path.is_file():
            raise FileNotFoundError(f"GLB file not found: {path}")
        size = path.stat().st_size
        if size > max_bytes:
            raise ValueError(
                f"GLB file {path} ({size} bytes) exceeds {max_bytes} byte limit"
            )
        raw = path.read_bytes()
        if len(raw) > max_bytes:
            raise ValueError(
                f"GLB file {path} ({len(raw)} bytes) exceeds {max_bytes} byte limit"
            )

    if len(raw) < 12:
        raise ValueError("GLB too short: missing 12-byte header")

    magic, version, total_length = struct.unpack_from("<4sII", raw, 0)
    if magic != GLB_MAGIC:
        raise ValueError(f"Invalid GLB magic {magic!r}; expected {GLB_MAGIC!r}")
    if version != GLB_VERSION:
        raise ValueError(f"Unsupported GLB version {version}; expected {GLB_VERSION}")
    if total_length < 12 or total_length > len(raw):
        raise ValueError(
            f"GLB header length ({total_length}) inconsistent with file size ({len(raw)})"
        )
    if total_length % 4 != 0:
        raise ValueError(f"GLB total length ({total_length}) is not 4-byte aligned")

    offset = 12
    gltf_json: dict[str, Any] | None = None
    bin_chunk: bytes = b""
    chunk_index = 0

    while offset < total_length:
        if offset + 8 > total_length:
            raise ValueError(f"Truncated chunk header at byte offset {offset}")
        chunk_len, chunk_type = struct.unpack_from("<II", raw, offset)
        offset += 8
        if chunk_len % 4 != 0:
            raise ValueError(
                f"Chunk {chunk_index} length ({chunk_len}) is not 4-byte aligned"
            )
        if offset + chunk_len > total_length:
            raise ValueError(
                f"Chunk {chunk_index} exceeds GLB length ({offset + chunk_len} > {total_length})"
            )
        chunk_bytes = raw[offset : offset + chunk_len]
        offset += chunk_len

        if chunk_index == 0:
            if chunk_type != CHUNK_JSON:
                raise ValueError(f"First GLB chunk must be JSON, got 0x{chunk_type:08X}")
            try:
                parsed = json.loads(chunk_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"Malformed glTF JSON chunk: {exc}") from exc
            if not isinstance(parsed, dict):
                raise ValueError("glTF JSON root must be an object")
            gltf_json = parsed
        elif chunk_type == CHUNK_BIN:
            if bin_chunk:
                raise ValueError("Duplicate BIN chunk in GLB")
            bin_chunk = chunk_bytes
        chunk_index += 1

    if gltf_json is None:
        raise ValueError("GLB missing JSON chunk")

    buffers = _resolve_buffers(gltf_json, bin_chunk)
    _validate_gltf_ranges(gltf_json, buffers)
    return gltf_json, bin_chunk


def pack_glb(gltf_json: dict[str, Any], bin_data: bytes) -> bytes:
    """Pack a glTF JSON dict and binary buffer into a 4-byte-aligned GLB 2.0 byte string."""
    json_bytes = json.dumps(
        gltf_json, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")
    json_pad = (-len(json_bytes)) % 4
    if json_pad:
        json_bytes += b" " * json_pad

    bin_pad = (-len(bin_data)) % 4
    bin_padded = bin_data + (b"\x00" * bin_pad) if bin_pad else bin_data

    total_len = 12 + 8 + len(json_bytes)
    if bin_padded:
        total_len += 8 + len(bin_padded)

    out = bytearray()
    out += struct.pack("<4sII", GLB_MAGIC, GLB_VERSION, total_len)
    out += struct.pack("<II", len(json_bytes), CHUNK_JSON)
    out += json_bytes
    if bin_padded:
        out += struct.pack("<II", len(bin_padded), CHUNK_BIN)
        out += bin_padded
    return bytes(out)


# ---------------------------------------------------------------------------
# Streaming Accessor Readers (pure stdlib array/struct)
# ---------------------------------------------------------------------------


def _read_accessor_floats(
    gltf: dict[str, Any], buffers: list[bytes], acc_idx: int
) -> tuple[array.array, int]:
    """Read an accessor into a flat ``array('f')`` and return ``(values, num_components)``."""
    acc = gltf["accessors"][acc_idx]
    ctype = acc["componentType"]
    num_comps = _TYPE_COUNTS[acc["type"]]
    count = acc["count"]
    normalized = bool(acc.get("normalized", False))

    if count == 0:
        return array.array("f"), num_comps

    bv_idx = acc.get("bufferView")
    if bv_idx is None:
        return array.array("f", [0.0]) * (count * num_comps), num_comps

    bv = gltf["bufferViews"][bv_idx]
    buf = buffers[bv["buffer"]]
    code, comp_size, norm_div = _COMP_INFO[ctype]
    elem_bytes = comp_size * num_comps
    stride = bv.get("byteStride") or elem_bytes
    base_off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)

    if stride == elem_bytes and ctype == 5126 and sys.byteorder == "little":
        arr = array.array("f")
        arr.frombytes(memoryview(buf)[base_off : base_off + count * elem_bytes])
        return arr, num_comps

    if stride == elem_bytes and sys.byteorder == "little":
        raw_arr = array.array(code)
        raw_arr.frombytes(memoryview(buf)[base_off : base_off + count * elem_bytes])
        if normalized and ctype != 5126:
            inv_d = 1.0 / norm_div
            if ctype in (5120, 5122):
                out = array.array("f", (max(-1.0, v * inv_d) for v in raw_arr))
            else:
                out = array.array("f", (v * inv_d for v in raw_arr))
            return out, num_comps
        return array.array("f", raw_arr), num_comps

    # Strided / interleaved path
    unpack_from = struct.Struct("<" + code * num_comps).unpack_from
    out = array.array("f")
    if normalized and ctype != 5126:
        inv_d = 1.0 / norm_div
        signed = ctype in (5120, 5122)
        for off in range(base_off, base_off + count * stride, stride):
            vals = unpack_from(buf, off)
            if signed:
                out.extend(max(-1.0, v * inv_d) for v in vals)
            else:
                out.extend(v * inv_d for v in vals)
    else:
        for off in range(base_off, base_off + count * stride, stride):
            out.extend(unpack_from(buf, off))
    return out, num_comps


def _read_accessor_ints(
    gltf: dict[str, Any], buffers: list[bytes], acc_idx: int
) -> tuple[array.array, int]:
    """Read an integer accessor (indices / JOINTS_0) into a flat ``array('I')``."""
    acc = gltf["accessors"][acc_idx]
    ctype = acc["componentType"]
    num_comps = _TYPE_COUNTS[acc["type"]]
    count = acc["count"]
    if count == 0:
        return array.array("I"), num_comps

    bv_idx = acc.get("bufferView")
    if bv_idx is None:
        return array.array("I", [0]) * (count * num_comps), num_comps

    bv = gltf["bufferViews"][bv_idx]
    buf = buffers[bv["buffer"]]
    code, comp_size, _ = _COMP_INFO[ctype]
    elem_bytes = comp_size * num_comps
    stride = bv.get("byteStride") or elem_bytes
    base_off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)

    if stride == elem_bytes and sys.byteorder == "little":
        if code == "I":
            arr = array.array("I")
            arr.frombytes(memoryview(buf)[base_off : base_off + count * elem_bytes])
            return arr, num_comps
        raw_arr = array.array(code)
        raw_arr.frombytes(memoryview(buf)[base_off : base_off + count * elem_bytes])
        return array.array("I", (max(0, int(v)) for v in raw_arr)), num_comps

    unpack_from = struct.Struct("<" + code * num_comps).unpack_from
    out = array.array("I")
    for off in range(base_off, base_off + count * stride, stride):
        out.extend(max(0, int(v)) for v in unpack_from(buf, off))
    return out, num_comps


# ---------------------------------------------------------------------------
# Stage 4 Helper: Texture Extraction & 128x128 Atlas Baking (Pillow)
# ---------------------------------------------------------------------------


def _extract_material_image(
    gltf: dict[str, Any],
    buffers: list[bytes],
    mat_idx: int | None,
    fallback_size: int,
) -> Image.Image:
    """Resolve a glTF material's baseColorTexture (or baseColorFactor) into an RGBA PIL Image."""
    mats = gltf.get("materials", [])
    if mat_idx is None or mat_idx < 0 or mat_idx >= len(mats):
        return Image.new("RGBA", (fallback_size, fallback_size), (200, 200, 200, 255))

    mat = mats[mat_idx]
    pbr = mat.get("pbrMetallicRoughness", {})
    factor = pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
    fr = max(0.0, min(1.0, float(factor[0]))) if len(factor) > 0 else 1.0
    fg = max(0.0, min(1.0, float(factor[1]))) if len(factor) > 1 else 1.0
    fb = max(0.0, min(1.0, float(factor[2]))) if len(factor) > 2 else 1.0
    fa = max(0.0, min(1.0, float(factor[3]))) if len(factor) > 3 else 1.0

    bct = pbr.get("baseColorTexture")
    if isinstance(bct, dict) and isinstance(bct.get("index"), int):
        textures = gltf.get("textures", [])
        t_idx = bct["index"]
        if 0 <= t_idx < len(textures):
            src_idx = textures[t_idx].get("source")
            images = gltf.get("images", [])
            if isinstance(src_idx, int) and 0 <= src_idx < len(images):
                img_spec = images[src_idx]
                raw_img: bytes | None = None
                if "bufferView" in img_spec:
                    bv = gltf["bufferViews"][img_spec["bufferView"]]
                    b_off = bv.get("byteOffset", 0)
                    b_len = bv["byteLength"]
                    raw_img = buffers[bv["buffer"]][b_off : b_off + b_len]
                elif isinstance(img_spec.get("uri"), str) and img_spec["uri"].startswith("data:"):
                    raw_img = _decode_data_uri(img_spec["uri"])
                if raw_img:
                    img = Image.open(io.BytesIO(raw_img)).convert("RGBA")
                    if (fr, fg, fb, fa) != (1.0, 1.0, 1.0, 1.0):
                        r_ch, g_ch, b_ch, a_ch = img.split()
                        r_ch = r_ch.point(lambda v: int(round(v * fr)))
                        g_ch = g_ch.point(lambda v: int(round(v * fg)))
                        b_ch = b_ch.point(lambda v: int(round(v * fb)))
                        a_ch = a_ch.point(lambda v: int(round(v * fa)))
                        img = Image.merge("RGBA", (r_ch, g_ch, b_ch, a_ch))
                    return img

    rgba = (
        int(round(fr * 255.0)),
        int(round(fg * 255.0)),
        int(round(fb * 255.0)),
        int(round(fa * 255.0)),
    )
    return Image.new("RGBA", (fallback_size, fallback_size), rgba)


def _bake_albedo_atlas(
    gltf: dict[str, Any],
    buffers: list[bytes],
    mat_tri_counts: dict[int | None, int],
    tex_size: int,
) -> tuple[Image.Image, dict[int | None, tuple[int, float, float, float, float]]]:
    """Bake up to 4 material textures into a single ``tex_size x tex_size`` RGBA image.

    Returns ``(atlas_image, uv_map)`` where ``uv_map[mat_idx]`` is
    ``(slot_id, u_offset, v_offset, u_scale, v_scale)``.
    """
    # Order materials by triangle count descending so the 4 most prominent materials get dedicated tiles
    ordered_mats = sorted(
        mat_tri_counts.keys(), key=lambda m: (-mat_tri_counts[m], -1 if m is None else m)
    )
    if not ordered_mats:
        ordered_mats = [None]

    if len(ordered_mats) == 1:
        m0 = ordered_mats[0]
        src_img = _extract_material_image(gltf, buffers, m0, tex_size)
        if src_img.size != (tex_size, tex_size):
            baked = src_img.resize((tex_size, tex_size), resample=Image.Resampling.BOX)
        else:
            baked = src_img.copy()
        return baked, {m0: (0, 0.0, 0.0, 1.0, 1.0)}

    # Multi-material: pack up to 4 materials into 2x2 atlas
    half = max(1, tex_size // 2)
    atlas = Image.new("RGBA", (tex_size, tex_size), (0, 0, 0, 255))
    offsets = ((0, 0), (half, 0), (0, half), (half, half))
    inset = 0.5 / float(tex_size)
    tile_span = 0.5 - 2.0 * inset

    uv_map: dict[int | None, tuple[int, float, float, float, float]] = {}
    for slot_idx in range(min(4, len(ordered_mats))):
        mat_id = ordered_mats[slot_idx]
        src_img = _extract_material_image(gltf, buffers, mat_id, half)
        tile = src_img.resize((half, half), resample=Image.Resampling.BOX)
        ox, oy = offsets[slot_idx]
        atlas.paste(tile, (ox, oy))
        tx = 0.5 if (slot_idx % 2 == 1) else 0.0
        ty = 0.5 if (slot_idx >= 2) else 0.0
        uv_map[mat_id] = (slot_idx, tx + inset, ty + inset, tile_span, tile_span)

    # Fold any additional materials (>4) onto tile 3
    for extra_mat in ordered_mats[4:]:
        uv_map[extra_mat] = uv_map[ordered_mats[3]]

    return atlas, uv_map


# ---------------------------------------------------------------------------
# Stage 2 & 3: Scene Graph Evaluation, Normalization & Adaptive Clustering
# ---------------------------------------------------------------------------


def _compute_world_matrices(gltf: dict[str, Any]) -> tuple[list[Mat4], list[int | None], list[int]]:
    """Compute world transform matrices for all nodes, parent index list, and scene roots."""
    nodes = gltf.get("nodes", [])
    n_nodes = len(nodes)
    parents: list[int | None] = [None] * n_nodes
    for idx, node in enumerate(nodes):
        for child in node.get("children", ()):
            if not isinstance(child, int) or child < 0 or child >= n_nodes:
                raise ValueError(f"Node {idx} has invalid child index {child}")
            if parents[child] is not None:
                raise ValueError(f"Node {child} has multiple parents (not a tree)")
            parents[child] = idx

    scenes = gltf.get("scenes", [])
    scene_idx = gltf.get("scene", 0)
    if scenes and 0 <= scene_idx < len(scenes):
        roots = [int(r) for r in scenes[scene_idx].get("nodes", [])]
    else:
        roots = [i for i in range(n_nodes) if parents[i] is None]

    world_mats: list[Mat4] = [_mat4_identity() for _ in range(n_nodes)]
    visited: set[int] = set()
    in_stack: set[int] = set()

    def _dfs(nid: int, parent_mat: Mat4) -> None:
        if nid in in_stack:
            raise ValueError(f"Cycle detected in glTF node hierarchy at node {nid}")
        if nid in visited:
            return
        in_stack.add(nid)
        local_m = _node_local_matrix(nodes[nid])
        wm = _mat4_mul(parent_mat, local_m)
        world_mats[nid] = wm
        for ch in nodes[nid].get("children", ()):
            _dfs(ch, wm)
        in_stack.remove(nid)
        visited.add(nid)

    ident = _mat4_identity()
    for r in roots:
        _dfs(r, ident)
    # Also compute matrices for any unreferenced orphan nodes (e.g. detached joints)
    for i in range(n_nodes):
        if i not in visited and parents[i] is None:
            _dfs(i, ident)

    return world_mats, parents, roots


def _triangulate_indices(raw_indices: array.array, mode: int, vert_count: int) -> array.array:
    """Convert primitive indices (or implicit vertex sequence) into TRIANGLES index array."""
    if mode not in (4, 5, 6):
        return array.array("I")
    if len(raw_indices) == 0:
        seq = array.array("I", range(vert_count))
    else:
        seq = raw_indices
    n = len(seq)
    if mode == 4:
        usable = (n // 3) * 3
        return seq[:usable] if usable != n else seq
    out = array.array("I")
    if mode == 5:  # TRIANGLE_STRIP
        for i in range(n - 2):
            a, b, c = seq[i], seq[i + 1], seq[i + 2]
            if i & 1:
                out.extend((a, c, b))
            else:
                out.extend((a, b, c))
    elif mode == 6:  # TRIANGLE_FAN
        if n >= 3:
            v0 = seq[0]
            for i in range(1, n - 1):
                out.extend((v0, seq[i], seq[i + 1]))
    return out


def _compute_smooth_normals(pos: array.array, indices: array.array) -> array.array:
    """Compute area-weighted smooth vertex normals from triangle mesh."""
    n_verts = len(pos) // 3
    nrm = array.array("f", [0.0]) * (n_verts * 3)
    for ti in range(0, len(indices), 3):
        ia = indices[ti] * 3
        ib = indices[ti + 1] * 3
        ic = indices[ti + 2] * 3
        ax, ay, az = pos[ia], pos[ia + 1], pos[ia + 2]
        ex1 = pos[ib] - ax
        ey1 = pos[ib + 1] - ay
        ez1 = pos[ib + 2] - az
        ex2 = pos[ic] - ax
        ey2 = pos[ic + 1] - ay
        ez2 = pos[ic + 2] - az
        nx = ey1 * ez2 - ez1 * ey2
        ny = ez1 * ex2 - ex1 * ez2
        nz = ex1 * ey2 - ey1 * ex2
        nrm[ia] += nx
        nrm[ia + 1] += ny
        nrm[ia + 2] += nz
        nrm[ib] += nx
        nrm[ib + 1] += ny
        nrm[ib + 2] += nz
        nrm[ic] += nx
        nrm[ic + 1] += ny
        nrm[ic + 2] += nz

    for vi in range(0, n_verts * 3, 3):
        nx, ny, nz = nrm[vi], nrm[vi + 1], nrm[vi + 2]
        ln = math.sqrt(nx * nx + ny * ny + nz * nz)
        if ln > 1e-8:
            inv = 1.0 / ln
            nrm[vi] = nx * inv
            nrm[vi + 1] = ny * inv
            nrm[vi + 2] = nz * inv
        else:
            nrm[vi] = 0.0
            nrm[vi + 1] = 1.0
            nrm[vi + 2] = 0.0
    return nrm


def _cluster_probe(
    pos: array.array,
    mat_slots: array.array,
    indices: array.array,
    min_x: float,
    min_y: float,
    min_z: float,
    inv_cell: float,
    grid_n: int,
) -> tuple[int, array.array, int]:
    """Map vertices to grid cells at resolution ``grid_n`` and count deduplicated non-degenerate triangles."""
    n_verts = len(pos) // 3
    vert_to_cell = array.array("I", [0]) * n_verts
    cell_map: dict[int, int] = {}
    next_cell = 0

    for v in range(n_verts):
        v3 = v * 3
        gx = int((pos[v3] - min_x) * inv_cell)
        gy = int((pos[v3 + 1] - min_y) * inv_cell)
        gz = int((pos[v3 + 2] - min_z) * inv_cell)
        if gx < 0:
            gx = 0
        elif gx > grid_n:
            gx = grid_n
        if gy < 0:
            gy = 0
        elif gy > grid_n:
            gy = grid_n
        if gz < 0:
            gz = 0
        elif gz > grid_n:
            gz = grid_n
        key = (((mat_slots[v] << 18) | gx) << 18 | gy) << 18 | gz
        cid = cell_map.get(key)
        if cid is None:
            cid = next_cell
            cell_map[key] = cid
            next_cell += 1
        vert_to_cell[v] = cid

    seen_tris: set[int] = set()
    tri_count = 0
    for ti in range(0, len(indices), 3):
        a = vert_to_cell[indices[ti]]
        b = vert_to_cell[indices[ti + 1]]
        c = vert_to_cell[indices[ti + 2]]
        if a == b or b == c or a == c:
            continue
        # Canonical sorted triple packed into a single int for fast dedup
        if a > b:
            u, v_i = b, a
        else:
            u, v_i = a, b
        if c < u:
            w = v_i
            v_i = u
            u = c
        elif c < v_i:
            w = v_i
            v_i = c
        else:
            w = c
        tkey = ((u << 21) | v_i) << 21 | w
        if tkey not in seen_tris:
            seen_tris.add(tkey)
            tri_count += 1

    return tri_count, vert_to_cell, next_cell


def _decimate_adaptive_grid(
    pos: array.array,
    nrm: array.array,
    uv: array.array,
    mat_slots: array.array,
    joints: array.array | None,
    weights: array.array | None,
    indices: array.array,
    target_tris: int,
) -> tuple[
    array.array,
    array.array,
    array.array,
    array.array | None,
    array.array | None,
    array.array,
]:
    """Adaptive 3D spatial-grid vertex clustering preserving skin weights (top-4 re-normalized)."""
    source_tris = len(indices) // 3
    goal_tris = min(target_tris, MAX_OUTPUT_TRIS)

    if source_tris <= goal_tris:
        # Keep geometry intact (still drop strictly degenerate zero-area index repeats)
        clean_idx = array.array("I")
        for ti in range(0, len(indices), 3):
            a, b, c = indices[ti], indices[ti + 1], indices[ti + 2]
            if a != b and b != c and a != c:
                clean_idx.extend((a, b, c))
        return pos, nrm, uv, joints, weights, clean_idx

    n_verts = len(pos) // 3
    xs = pos[0::3]
    ys = pos[1::3]
    zs = pos[2::3]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    min_z, max_z = min(zs), max(zs)
    span = max(max_x - min_x, max_y - min_y, max_z - min_z, 1e-4)

    cache: dict[int, tuple[int, array.array, int]] = {}

    def _eval(n_grid: int) -> int:
        if n_grid not in cache:
            cache[n_grid] = _cluster_probe(
                pos, mat_slots, indices, min_x, min_y, min_z, float(n_grid) / span, n_grid
            )
        return cache[n_grid][0]

    # Binary search N in [16, 160] first, widening if mesh density demands it
    lo, hi = 16, 160
    best_n = lo
    best_score = (1, 10**9)  # (exceeds_hard_cap, abs_error)

    def _record(n_grid: int, tc: int) -> None:
        nonlocal best_n, best_score
        if tc == 0:
            return
        exceeds = 1 if tc > MAX_OUTPUT_TRIS else 0
        score = (exceeds, abs(tc - goal_tris))
        if score < best_score:
            best_score = score
            best_n = n_grid

    # Probe endpoints / binary search in [16, 160]
    lo_tc = _eval(lo)
    _record(lo, lo_tc)
    if lo_tc > int(goal_tris * 1.25):
        # Very dense mesh: widen downward to [4, 16]
        hi = lo
        lo = 4
    else:
        hi_tc = _eval(hi)
        _record(hi, hi_tc)
        if hi_tc < int(goal_tris * 0.75) and hi_tc < source_tris:
            # Sparse/thin geometry: widen upward to [160, 512]
            lo = hi
            hi = 512

    low_tol = int(goal_tris * 0.75)
    high_tol = min(MAX_OUTPUT_TRIS, int(goal_tris * 1.25))

    while lo <= hi:
        mid = (lo + hi) // 2
        tc = _eval(mid)
        _record(mid, tc)
        if low_tol <= tc <= high_tol:
            best_n = mid
            break
        if tc < goal_tris:
            lo = mid + 1
        else:
            hi = mid - 1

    # Final hard-cap safety guard: never exceed MAX_OUTPUT_TRIS
    while cache[best_n][0] > MAX_OUTPUT_TRIS and best_n > 2:
        best_n = max(2, best_n - 1)
        _eval(best_n)

    _, vert_to_cell, num_cells = cache[best_n]

    # Single full attribute accumulation pass for best_n
    acc_pos = array.array("f", [0.0]) * (num_cells * 3)
    acc_nrm = array.array("f", [0.0]) * (num_cells * 3)
    acc_uv = array.array("f", [0.0]) * (num_cells * 2)
    counts = array.array("I", [0]) * num_cells
    has_skin = joints is not None and weights is not None
    skin_acc: list[dict[int, float]] | None = (
        [{} for _ in range(num_cells)] if has_skin else None
    )

    for v in range(n_verts):
        c = vert_to_cell[v]
        counts[c] += 1
        c3 = c * 3
        v3 = v * 3
        acc_pos[c3] += pos[v3]
        acc_pos[c3 + 1] += pos[v3 + 1]
        acc_pos[c3 + 2] += pos[v3 + 2]

        acc_nrm[c3] += nrm[v3]
        acc_nrm[c3 + 1] += nrm[v3 + 1]
        acc_nrm[c3 + 2] += nrm[v3 + 2]

        c2 = c * 2
        v2 = v * 2
        acc_uv[c2] += uv[v2]
        acc_uv[c2 + 1] += uv[v2 + 1]

        if skin_acc is not None and joints is not None and weights is not None:
            v4 = v * 4
            sdict = skin_acc[c]
            for k in range(4):
                w = weights[v4 + k]
                if w > 0.0:
                    j = joints[v4 + k]
                    sdict[j] = sdict.get(j, 0.0) + w

    # Rebuild deduplicated triangles and compact referenced cells
    cell_remap = array.array("i", [-1]) * num_cells
    out_indices = array.array("I")
    seen_tris: set[int] = set()
    used_cells: list[int] = []

    for ti in range(0, len(indices), 3):
        a = vert_to_cell[indices[ti]]
        b = vert_to_cell[indices[ti + 1]]
        c = vert_to_cell[indices[ti + 2]]
        if a == b or b == c or a == c:
            continue
        if a > b:
            u, v_i = b, a
        else:
            u, v_i = a, b
        if c < u:
            w = v_i
            v_i = u
            u = c
        elif c < v_i:
            w = v_i
            v_i = c
        else:
            w = c
        tkey = ((u << 21) | v_i) << 21 | w
        if tkey in seen_tris:
            continue
        seen_tris.add(tkey)
        for cid in (a, b, c):
            mapped = cell_remap[cid]
            if mapped < 0:
                mapped = len(used_cells)
                cell_remap[cid] = mapped
                used_cells.append(cid)
            out_indices.append(mapped)

    m = len(used_cells)
    out_pos = array.array("f", [0.0]) * (m * 3)
    out_nrm = array.array("f", [0.0]) * (m * 3)
    out_uv = array.array("f", [0.0]) * (m * 2)
    out_joints = array.array("H", [0]) * (m * 4) if has_skin else None
    out_weights = array.array("f", [0.0]) * (m * 4) if has_skin else None

    for new_i, cid in enumerate(used_cells):
        inv_cnt = 1.0 / float(max(1, counts[cid]))
        n3 = new_i * 3
        c3 = cid * 3
        out_pos[n3] = acc_pos[c3] * inv_cnt
        out_pos[n3 + 1] = acc_pos[c3 + 1] * inv_cnt
        out_pos[n3 + 2] = acc_pos[c3 + 2] * inv_cnt

        nx = acc_nrm[c3]
        ny = acc_nrm[c3 + 1]
        nz = acc_nrm[c3 + 2]
        nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nlen > 1e-8:
            inv_n = 1.0 / nlen
            out_nrm[n3] = nx * inv_n
            out_nrm[n3 + 1] = ny * inv_n
            out_nrm[n3 + 2] = nz * inv_n
        else:
            out_nrm[n3] = 0.0
            out_nrm[n3 + 1] = 1.0
            out_nrm[n3 + 2] = 0.0

        n2 = new_i * 2
        c2 = cid * 2
        out_uv[n2] = acc_uv[c2] * inv_cnt
        out_uv[n2 + 1] = acc_uv[c2 + 1] * inv_cnt

        if skin_acc is not None and out_joints is not None and out_weights is not None:
            n4 = new_i * 4
            items = sorted(skin_acc[cid].items(), key=lambda kv: -kv[1])[:4]
            w_sum = sum(w for _, w in items)
            if w_sum > 1e-8:
                inv_w = 1.0 / w_sum
                for k, (j_idx, w_val) in enumerate(items):
                    out_joints[n4 + k] = min(65535, int(j_idx))
                    out_weights[n4 + k] = w_val * inv_w
            else:
                out_joints[n4] = 0
                out_weights[n4] = 1.0

    return out_pos, out_nrm, out_uv, out_joints, out_weights, out_indices


def _thin_animation_sampler(
    times: array.array,
    values: array.array,
    num_comps: int,
    interpolation: str,
) -> tuple[array.array, array.array]:
    """Thin dense keyframes to ~20 Hz when sampler has > 120 keyframes and > 25 Hz."""
    n_keys = len(times)
    if n_keys <= 120 or interpolation == "CUBICSPLINE":
        return times, values
    duration = float(times[-1] - times[0])
    if duration <= 1e-4:
        return times, values
    hz = float(n_keys - 1) / duration
    if hz <= 25.0:
        return times, values

    min_dt = 1.0 / 20.0
    keep_indices = [0]
    last_t = float(times[0])
    for i in range(1, n_keys - 1):
        t = float(times[i])
        if t - last_t >= min_dt:
            keep_indices.append(i)
            last_t = t
    if keep_indices[-1] != n_keys - 1:
        keep_indices.append(n_keys - 1)

    new_t = array.array("f", (times[i] for i in keep_indices))
    new_v = array.array("f")
    for i in keep_indices:
        base = i * num_comps
        new_v.extend(values[base : base + num_comps])
    return new_t, new_v


# ---------------------------------------------------------------------------
# Binary Buffer Builder for Output GLB
# ---------------------------------------------------------------------------


class _GlbBinBuilder:
    """Append-only 4-byte-aligned GLB binary buffer & accessor table builder."""

    def __init__(self) -> None:
        self.buf = bytearray()
        self.buffer_views: list[dict[str, Any]] = []
        self.accessors: list[dict[str, Any]] = []

    def _align4(self) -> None:
        pad = (-len(self.buf)) % 4
        if pad:
            self.buf.extend(b"\x00" * pad)

    def add_bytes(self, data: bytes, *, target: int | None = None) -> int:
        self._align4()
        off = len(self.buf)
        self.buf.extend(data)
        bv: dict[str, Any] = {
            "buffer": 0,
            "byteOffset": off,
            "byteLength": len(data),
        }
        if target is not None:
            bv["target"] = target
        idx = len(self.buffer_views)
        self.buffer_views.append(bv)
        return idx

    def add_accessor(
        self,
        data_arr: array.array,
        *,
        component_type: int,
        acc_type: str,
        count: int,
        target: int | None = None,
        with_minmax: bool = False,
    ) -> int:
        if sys.byteorder != "little":
            arr_copy = array.array(data_arr.typecode, data_arr)
            arr_copy.byteswap()
            raw = arr_copy.tobytes()
        else:
            raw = data_arr.tobytes()
        bv_idx = self.add_bytes(raw, target=target)
        acc: dict[str, Any] = {
            "bufferView": bv_idx,
            "componentType": component_type,
            "count": count,
            "type": acc_type,
        }
        if with_minmax and count > 0:
            nc = _TYPE_COUNTS[acc_type]
            mins = [float("inf")] * nc
            maxs = [float("-inf")] * nc
            for i in range(count):
                base = i * nc
                for c in range(nc):
                    v = float(data_arr[base + c])
                    if v < mins[c]:
                        mins[c] = v
                    if v > maxs[c]:
                        maxs[c] = v
            acc["min"] = mins
            acc["max"] = maxs
        idx = len(self.accessors)
        self.accessors.append(acc)
        return idx


# ---------------------------------------------------------------------------
# Core Conversion Pipeline (Stages 1 -> 5)
# ---------------------------------------------------------------------------


def _run_blender_decimate(
    blender_bin: str, input_path: Path, target_tris: int
) -> bytes:
    """Invoke Blender headless Decimate (Collapse) and return decimated GLB bytes."""
    with tempfile.TemporaryDirectory(prefix="vf_glb_blender_") as tmpdir:
        tmp = Path(tmpdir)
        script_path = tmp / "decimate.py"
        out_path = tmp / "decimated.glb"
        script_path.write_text(_BLENDER_DECIMATE_SCRIPT, encoding="utf-8")
        cmd = [
            blender_bin,
            "--background",
            "--factory-startup",
            "--python",
            str(script_path),
            "--",
            str(input_path),
            str(out_path),
            str(target_tris),
        ]
        subprocess.run(
            cmd,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=300,
        )
        if not out_path.is_file():
            raise RuntimeError("Blender decimation produced no output GLB")
        return out_path.read_bytes()


def _extract_bind_pose_geometry(
    gltf: dict[str, Any],
    buffers: list[bytes],
    world_mats: list[Mat4],
) -> tuple[
    array.array,
    array.array,
    array.array,
    array.array,
    array.array | None,
    array.array | None,
    array.array,
    list[int],
    dict[int | None, int],
    int,
    bool,
]:
    """Extract all scene mesh primitives into bind-pose world coordinates with unified joint indices.

    Returns ``(pos, nrm, uv, mat_slots, joints, weights, indices, unified_joint_nodes, mat_tri_counts, source_tris, had_normals)``.
    """
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    skins = gltf.get("skins", [])
    if not meshes:
        raise ValueError("GLB contains no meshes")

    # Collect (node_idx_or_None, mesh_idx, skin_idx_or_None)
    mesh_instances: list[tuple[int | None, int, int | None]] = []
    for n_idx, node in enumerate(nodes):
        if "mesh" in node:
            m_idx = int(node["mesh"])
            if 0 <= m_idx < len(meshes):
                s_idx = node.get("skin")
                if s_idx is not None:
                    s_idx = int(s_idx)
                mesh_instances.append((n_idx, m_idx, s_idx))
    if not mesh_instances:
        for m_idx in range(len(meshes)):
            mesh_instances.append((None, m_idx, None))

    # Build unified joint list across all used skins
    unified_joint_nodes: list[int] = []
    joint_node_to_unified: dict[int, int] = {}
    skin_joint_remaps: dict[int, list[int]] = {}
    skin_bind_mats: dict[int, list[Mat4]] = {}

    for _, _, s_idx in mesh_instances:
        if s_idx is None or s_idx in skin_joint_remaps:
            continue
        if s_idx < 0 or s_idx >= len(skins):
            continue
        skin = skins[s_idx]
        s_joints = [int(j) for j in skin.get("joints", [])]
        remap: list[int] = []
        for j_node in s_joints:
            if j_node not in joint_node_to_unified:
                joint_node_to_unified[j_node] = len(unified_joint_nodes)
                unified_joint_nodes.append(j_node)
            remap.append(joint_node_to_unified[j_node])
        skin_joint_remaps[s_idx] = remap

        # Read inverseBindMatrices for bind-pose evaluation
        ibms: list[Mat4] = []
        ibm_acc = skin.get("inverseBindMatrices")
        if ibm_acc is not None:
            ibm_floats, nc = _read_accessor_floats(gltf, buffers, int(ibm_acc))
            if nc != 16:
                raise ValueError("inverseBindMatrices accessor must be MAT4")
            for ji in range(len(s_joints)):
                base = ji * 16
                if base + 16 <= len(ibm_floats):
                    ibms.append(_mat4_from_col_major(list(ibm_floats[base : base + 16])))
                else:
                    ibms.append(_mat4_identity())
        else:
            ibms = [_mat4_identity() for _ in s_joints]

        bmats: list[Mat4] = []
        for j_node, ibm in zip(s_joints, ibms):
            wm = world_mats[j_node] if 0 <= j_node < len(world_mats) else _mat4_identity()
            bmats.append(_mat4_mul(wm, ibm))
        skin_bind_mats[s_idx] = bmats

    has_any_skin = len(unified_joint_nodes) > 0

    # First pass: collect material triangle counts for atlas planning
    mat_tri_counts: dict[int | None, int] = {}
    for _, m_idx, _ in mesh_instances:
        for prim in meshes[m_idx].get("primitives", []):
            mode = int(prim.get("mode", 4))
            if mode not in (4, 5, 6):
                continue
            attrs = prim.get("attributes", {})
            if "POSITION" not in attrs:
                continue
            pos_count = gltf["accessors"][attrs["POSITION"]]["count"]
            if "indices" in prim:
                idx_count = gltf["accessors"][prim["indices"]]["count"]
            else:
                idx_count = pos_count
            tris = idx_count // 3 if mode == 4 else max(0, idx_count - 2)
            mat_id = prim.get("material")
            mat_tri_counts[mat_id] = mat_tri_counts.get(mat_id, 0) + tris

    # Wait: return raw material IDs in mat_slots? No, we bake atlas right after or pass uv_map in.
    # Let's map mat_id -> integer tag here and let caller remap UVs using mat_ids_per_prim?
    # Better: bake atlas before extracting or store mat_id per vertex!
    # Storing mat_id_index (mapping None -> 0, mat_idx -> mat_idx + 1) lets us do everything cleanly.
    all_pos = array.array("f")
    all_nrm = array.array("f")
    all_uv = array.array("f")
    all_mat_tags = array.array("I")  # 0 for None, mat_idx + 1 otherwise
    all_joints = array.array("H") if has_any_skin else None
    all_weights = array.array("f") if has_any_skin else None
    all_indices = array.array("I")

    source_tris = 0
    had_normals_all = True
    vert_offset = 0

    for n_idx, m_idx, s_idx in mesh_instances:
        node_mat = (
            world_mats[n_idx]
            if (n_idx is not None and 0 <= n_idx < len(world_mats))
            else _mat4_identity()
        )
        node_nmat = _mat4_normal_mat3(node_mat)

        for prim in meshes[m_idx].get("primitives", []):
            mode = int(prim.get("mode", 4))
            if mode not in (4, 5, 6):
                continue
            attrs = prim.get("attributes", {})
            if "POSITION" not in attrs:
                continue

            p_arr, p_nc = _read_accessor_floats(gltf, buffers, int(attrs["POSITION"]))
            if p_nc != 3:
                raise ValueError("POSITION accessor must be VEC3")
            v_count = len(p_arr) // 3
            if v_count == 0:
                continue

            if "NORMAL" in attrs:
                n_arr, n_nc = _read_accessor_floats(gltf, buffers, int(attrs["NORMAL"]))
                if n_nc != 3 or len(n_arr) != v_count * 3:
                    had_normals_all = False
                    n_arr = array.array("f", [0.0, 1.0, 0.0]) * v_count
            else:
                had_normals_all = False
                n_arr = array.array("f", [0.0, 1.0, 0.0]) * v_count

            if "TEXCOORD_0" in attrs:
                uv_arr, uv_nc = _read_accessor_floats(gltf, buffers, int(attrs["TEXCOORD_0"]))
                if uv_nc != 2 or len(uv_arr) != v_count * 2:
                    uv_arr = array.array("f", [0.5, 0.5]) * v_count
            else:
                uv_arr = array.array("f", [0.5, 0.5]) * v_count

            prim_skinned = (
                s_idx is not None
                and s_idx in skin_joint_remaps
                and "JOINTS_0" in attrs
                and "WEIGHTS_0" in attrs
            )
            if prim_skinned:
                j_raw, j_nc = _read_accessor_ints(gltf, buffers, int(attrs["JOINTS_0"]))
                w_raw, w_nc = _read_accessor_floats(gltf, buffers, int(attrs["WEIGHTS_0"]))
                if j_nc != 4 or w_nc != 4 or len(j_raw) != v_count * 4:
                    prim_skinned = False
            else:
                j_raw = array.array("I")
                w_raw = array.array("f")

            # Transform vertices to bind-pose world space
            if prim_skinned and s_idx is not None:
                bmats = skin_bind_mats[s_idx]
                remap = skin_joint_remaps[s_idx]
                n_skin_j = len(bmats)
                # Fast path: check if all bind matrices B_j = M_world(j) @ IBM[j] are identical
                uniform_bmat: Mat4 | None = bmats[0] if bmats else _mat4_identity()
                if uniform_bmat is not None:
                    for bm in bmats[1:]:
                        if _mat4_max_diff(bm, uniform_bmat) > 1e-3:
                            uniform_bmat = None
                            break

                if uniform_bmat is not None:
                    is_ident = _mat4_max_diff(uniform_bmat, _mat4_identity()) < 1e-5
                    if is_ident:
                        all_pos.extend(p_arr)
                        all_nrm.extend(n_arr)
                    else:
                        m = uniform_bmat
                        nm = _mat4_normal_mat3(m)
                        m0, m1, m2, m3 = m[0], m[1], m[2], m[3]
                        m4, m5, m6, m7 = m[4], m[5], m[6], m[7]
                        m8, m9, m10, m11 = m[8], m[9], m[10], m[11]
                        nm0, nm1, nm2, nm3, nm4, nm5, nm6, nm7, nm8 = nm
                        for vi in range(0, v_count * 3, 3):
                            x, y, z = p_arr[vi], p_arr[vi + 1], p_arr[vi + 2]
                            all_pos.append(m0 * x + m1 * y + m2 * z + m3)
                            all_pos.append(m4 * x + m5 * y + m6 * z + m7)
                            all_pos.append(m8 * x + m9 * y + m10 * z + m11)
                            nx, ny, nz = n_arr[vi], n_arr[vi + 1], n_arr[vi + 2]
                            rx = nm0 * nx + nm1 * ny + nm2 * nz
                            ry = nm3 * nx + nm4 * ny + nm5 * nz
                            rz = nm6 * nx + nm7 * ny + nm8 * nz
                            ln = math.sqrt(rx * rx + ry * ry + rz * rz)
                            if ln > 1e-8:
                                inv = 1.0 / ln
                                all_nrm.extend((rx * inv, ry * inv, rz * inv))
                            else:
                                all_nrm.extend((0.0, 1.0, 0.0))
                else:
                    # General per-vertex skin blend at bind pose
                    for v in range(v_count):
                        v3 = v * 3
                        v4 = v * 4
                        x, y, z = p_arr[v3], p_arr[v3 + 1], p_arr[v3 + 2]
                        nx, ny, nz = n_arr[v3], n_arr[v3 + 1], n_arr[v3 + 2]
                        px = py = pz = 0.0
                        rx = ry = rz = 0.0
                        w_tot = 0.0
                        for k in range(4):
                            w = w_raw[v4 + k]
                            if w <= 0.0:
                                continue
                            ji = j_raw[v4 + k]
                            if ji >= n_skin_j:
                                ji = 0
                            bm = bmats[ji]
                            px += w * (bm[0] * x + bm[1] * y + bm[2] * z + bm[3])
                            py += w * (bm[4] * x + bm[5] * y + bm[6] * z + bm[7])
                            pz += w * (bm[8] * x + bm[9] * y + bm[10] * z + bm[11])
                            rx += w * (bm[0] * nx + bm[1] * ny + bm[2] * nz)
                            ry += w * (bm[4] * nx + bm[5] * ny + bm[6] * nz)
                            rz += w * (bm[8] * nx + bm[9] * ny + bm[10] * nz)
                            w_tot += w
                        if w_tot > 1e-8:
                            inv_w = 1.0 / w_tot
                            all_pos.extend((px * inv_w, py * inv_w, pz * inv_w))
                            ln = math.sqrt(rx * rx + ry * ry + rz * rz)
                            if ln > 1e-8:
                                inv_n = 1.0 / ln
                                all_nrm.extend((rx * inv_n, ry * inv_n, rz * inv_n))
                            else:
                                all_nrm.extend((0.0, 1.0, 0.0))
                        else:
                            all_pos.extend((x, y, z))
                            all_nrm.extend((nx, ny, nz))

                assert all_joints is not None and all_weights is not None
                for v in range(v_count):
                    v4 = v * 4
                    w0, w1, w2, w3 = (
                        max(0.0, w_raw[v4]),
                        max(0.0, w_raw[v4 + 1]),
                        max(0.0, w_raw[v4 + 2]),
                        max(0.0, w_raw[v4 + 3]),
                    )
                    ws = w0 + w1 + w2 + w3
                    if ws > 1e-8:
                        inv_ws = 1.0 / ws
                        w0 *= inv_ws
                        w1 *= inv_ws
                        w2 *= inv_ws
                        w3 *= inv_ws
                        j0 = remap[j_raw[v4]] if j_raw[v4] < n_skin_j else 0
                        j1 = remap[j_raw[v4 + 1]] if j_raw[v4 + 1] < n_skin_j else 0
                        j2 = remap[j_raw[v4 + 2]] if j_raw[v4 + 2] < n_skin_j else 0
                        j3 = remap[j_raw[v4 + 3]] if j_raw[v4 + 3] < n_skin_j else 0
                    else:
                        j0 = j1 = j2 = j3 = 0
                        w0, w1, w2, w3 = 1.0, 0.0, 0.0, 0.0
                    all_joints.extend((j0, j1, j2, j3))
                    all_weights.extend((w0, w1, w2, w3))
            else:
                # Unskinned primitive: transform by node_mat
                is_ident = _mat4_max_diff(node_mat, _mat4_identity()) < 1e-5
                if is_ident:
                    all_pos.extend(p_arr)
                    all_nrm.extend(n_arr)
                else:
                    m = node_mat
                    nm = node_nmat
                    m0, m1, m2, m3 = m[0], m[1], m[2], m[3]
                    m4, m5, m6, m7 = m[4], m[5], m[6], m[7]
                    m8, m9, m10, m11 = m[8], m[9], m[10], m[11]
                    nm0, nm1, nm2, nm3, nm4, nm5, nm6, nm7, nm8 = nm
                    for vi in range(0, v_count * 3, 3):
                        x, y, z = p_arr[vi], p_arr[vi + 1], p_arr[vi + 2]
                        all_pos.append(m0 * x + m1 * y + m2 * z + m3)
                        all_pos.append(m4 * x + m5 * y + m6 * z + m7)
                        all_pos.append(m8 * x + m9 * y + m10 * z + m11)
                        nx, ny, nz = n_arr[vi], n_arr[vi + 1], n_arr[vi + 2]
                        rx = nm0 * nx + nm1 * ny + nm2 * nz
                        ry = nm3 * nx + nm4 * ny + nm5 * nz
                        rz = nm6 * nx + nm7 * ny + nm8 * nz
                        ln = math.sqrt(rx * rx + ry * ry + rz * rz)
                        if ln > 1e-8:
                            inv = 1.0 / ln
                            all_nrm.extend((rx * inv, ry * inv, rz * inv))
                        else:
                            all_nrm.extend((0.0, 1.0, 0.0))

                if all_joints is not None and all_weights is not None:
                    # Unskinned part inside a skinned model binds to joint 0
                    all_joints.extend([0, 0, 0, 0] * v_count)
                    all_weights.extend([1.0, 0.0, 0.0, 0.0] * v_count)

            all_uv.extend(uv_arr)
            mat_id = prim.get("material")
            mat_tag = 0 if mat_id is None else (int(mat_id) + 1)
            all_mat_tags.extend([mat_tag] * v_count)

            if "indices" in prim:
                raw_idx, _ = _read_accessor_ints(gltf, buffers, int(prim["indices"]))
            else:
                raw_idx = array.array("I")
            tri_idx = _triangulate_indices(raw_idx, mode, v_count)
            source_tris += len(tri_idx) // 3
            if vert_offset == 0:
                all_indices.extend(tri_idx)
            else:
                all_indices.extend(idx + vert_offset for idx in tri_idx)
            vert_offset += v_count

    if source_tris == 0 or len(all_pos) == 0:
        raise ValueError("GLB contains no valid triangle geometry")

    return (
        all_pos,
        all_nrm,
        all_uv,
        all_mat_tags,
        all_joints,
        all_weights,
        all_indices,
        unified_joint_nodes,
        mat_tri_counts,
        source_tris,
        had_normals_all,
    )


def _apply_similarity_inplace(
    pos: array.array,
    nrm: array.array,
    *,
    cx: float,
    min_y: float,
    cz: float,
    scale: float,
    facing_yaw_deg: float,
) -> tuple[tuple[float, float, float], tuple[float, float, float, float], float]:
    """Transform positions and normals in-place by normalization similarity transform S.

    Returns ``(translation, quat_xyzw, scale)`` for ``S``.
    """
    yaw_rad = math.radians(facing_yaw_deg)
    cy = math.cos(yaw_rad)
    sy = math.sin(yaw_rad)

    for i in range(0, len(pos), 3):
        dx = (pos[i] - cx) * scale
        dy = (pos[i + 1] - min_y) * scale
        dz = (pos[i + 2] - cz) * scale
        pos[i] = cy * dx + sy * dz
        pos[i + 1] = dy
        pos[i + 2] = -sy * dx + cy * dz

    if abs(facing_yaw_deg) > 1e-6:
        for i in range(0, len(nrm), 3):
            nx, ny, nz = nrm[i], nrm[i + 1], nrm[i + 2]
            rx = cy * nx + sy * nz
            rz = -sy * nx + cy * nz
            ln = math.sqrt(rx * rx + ny * ny + rz * rz)
            if ln > 1e-8:
                inv = 1.0 / ln
                nrm[i] = rx * inv
                nrm[i + 1] = ny * inv
                nrm[i + 2] = rz * inv
            else:
                nrm[i] = 0.0
                nrm[i + 1] = 1.0
                nrm[i + 2] = 0.0

    t_x = cy * (-cx * scale) + sy * (-cz * scale)
    t_y = -min_y * scale
    t_z = -sy * (-cx * scale) + cy * (-cz * scale)
    q = (0.0, math.sin(yaw_rad * 0.5), 0.0, math.cos(yaw_rad * 0.5))
    return (t_x, t_y, t_z), q, scale


def _measure_glb_aabb(gltf: dict[str, Any], buffers: list[bytes]) -> tuple[float, float, float, float, float, float, int]:
    """Compute normalized bind-pose world AABB and triangle count from a parsed GLB."""
    world_mats, _, _ = _compute_world_matrices(gltf)
    pos, _, _, _, _, _, indices, _, _, source_tris, _ = _extract_bind_pose_geometry(
        gltf, buffers, world_mats
    )
    xs = pos[0::3]
    ys = pos[1::3]
    zs = pos[2::3]
    return min(xs), min(ys), min(zs), max(xs), max(ys), max(zs), source_tris


def _load_registry(models_dir: Path) -> dict[str, Any]:
    reg_path = models_dir / "registry.json"
    if reg_path.is_symlink():
        raise ValueError(f"Symlink registry.json rejected: {reg_path}")
    if not reg_path.exists():
        return {"schema_version": REGISTRY_SCHEMA_VERSION, "models": {}}
    data = json.loads(reg_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("registry.json root must be a JSON object")
    if data.get("schema_version") != REGISTRY_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported registry.json schema_version: {data.get('schema_version')}"
        )
    models = data.get("models")
    if not isinstance(models, dict):
        raise ValueError("registry.json 'models' must be a JSON object")
    return {"schema_version": REGISTRY_SCHEMA_VERSION, "models": dict(models)}


def convert_glb(
    input_path: Path,
    role: str,
    target_id: str,
    *,
    target_height: float | None = None,
    target_tris: int = DEFAULT_TARGET_TRIS,
    tex_size: int = DEFAULT_TEX_SIZE,
    facing_yaw: float = 0.0,
    backend: str = "auto",
    models_dir: Path | None = None,
    verify: bool = False,
) -> dict[str, Any]:
    """Run the 5-stage GLB conversion pipeline and register the model."""
    validate_role_and_id(role, target_id)
    if backend not in ("auto", "pure", "blender"):
        raise ValueError(f"Invalid backend {backend!r}; expected 'auto', 'pure', or 'blender'")
    if target_tris < 12 or target_tris > MAX_OUTPUT_TRIS:
        raise ValueError(f"target_tris must be in [12, {MAX_OUTPUT_TRIS}], got {target_tris}")
    if tex_size < 16 or tex_size > 1024 or (tex_size & (tex_size - 1)) != 0:
        raise ValueError(f"tex_size must be a power of 2 in [16, 1024], got {tex_size}")
    if not math.isfinite(facing_yaw):
        raise ValueError("facing_yaw must be finite")

    resolved_height = (
        float(target_height)
        if target_height is not None
        else resolve_default_target_height(role, target_id)
    )
    if not math.isfinite(resolved_height) or resolved_height <= 0.05 or resolved_height > 50.0:
        raise ValueError(f"Invalid target_height {resolved_height}")

    in_path = Path(input_path)
    out_models_dir = Path(models_dir) if models_dir is not None else DEFAULT_MODELS_DIR
    _reject_symlink(in_path)
    _reject_symlink(out_models_dir)

    # Stage 1: Parse & validate original GLB (also captures original source_tris)
    orig_gltf, orig_bin = parse_glb(in_path)
    orig_buffers = _resolve_buffers(orig_gltf, orig_bin)
    orig_world_mats, _, _ = _compute_world_matrices(orig_gltf)
    _, _, _, _, _, _, _, _, _, orig_source_tris, _ = _extract_bind_pose_geometry(
        orig_gltf, orig_buffers, orig_world_mats
    )

    # Optional Blender acceleration
    used_backend = "pure"
    active_gltf = orig_gltf
    active_bin = orig_bin
    blender_bin = shutil.which("blender")
    if backend == "blender":
        if blender_bin is None:
            raise RuntimeError(
                "Blender executable not found on PATH; use --backend pure or --backend auto"
            )
        dec_bytes = _run_blender_decimate(blender_bin, in_path, target_tris)
        active_gltf, active_bin = parse_glb(dec_bytes)
        used_backend = "blender"
    elif backend == "auto" and blender_bin is not None and orig_source_tris > target_tris:
        try:
            dec_bytes = _run_blender_decimate(blender_bin, in_path, target_tris)
            active_gltf, active_bin = parse_glb(dec_bytes)
            used_backend = "blender"
        except Exception:
            used_backend = "pure"

    buffers = _resolve_buffers(active_gltf, active_bin)
    world_mats, parents, _ = _compute_world_matrices(active_gltf)

    (
        pos,
        nrm,
        uv,
        mat_tags,
        joints,
        weights,
        indices,
        unified_joint_nodes,
        mat_tri_counts,
        _,
        had_normals,
    ) = _extract_bind_pose_geometry(active_gltf, buffers, world_mats)

    # Stage 4 (prepare): Bake 128x128 RGBA texture atlas & remap UVs before clustering
    albedo_img, uv_map = _bake_albedo_atlas(active_gltf, buffers, mat_tri_counts, tex_size)
    n_verts = len(pos) // 3
    mat_slots = array.array("I", [0]) * n_verts
    if len(uv_map) > 1:
        # Multi-material atlas: remap each vertex UV into its dedicated 2x2 sub-tile
        tag_to_uv: dict[int, tuple[int, float, float, float, float]] = {}
        for m_key, info in uv_map.items():
            tag = 0 if m_key is None else (int(m_key) + 1)
            tag_to_uv[tag] = info
        default_uv_info = next(iter(tag_to_uv.values()))
        for v in range(n_verts):
            slot_id, u_off, v_off, u_sc, v_sc = tag_to_uv.get(mat_tags[v], default_uv_info)
            mat_slots[v] = slot_id
            v2 = v * 2
            u_val = uv[v2]
            v_val = uv[v2 + 1]
            if u_val < 0.0 or u_val > 1.0:
                u_val = u_val % 1.0
            if v_val < 0.0 or v_val > 1.0:
                v_val = v_val % 1.0
            uv[v2] = u_off + u_val * u_sc
            uv[v2 + 1] = v_off + v_val * v_sc

    # Stage 2: Bind-pose AABB normalization
    xs = pos[0::3]
    ys = pos[1::3]
    zs = pos[2::3]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    min_z, max_z = min(zs), max(zs)
    raw_h = max_y - min_y
    scale1 = resolved_height / max(1e-4, raw_h)
    cx1 = 0.5 * (min_x + max_x)
    cz1 = 0.5 * (min_z + max_z)

    t1, q_norm, _ = _apply_similarity_inplace(
        pos,
        nrm,
        cx=cx1,
        min_y=min_y,
        cz=cz1,
        scale=scale1,
        facing_yaw_deg=facing_yaw,
    )

    # Stage 3: Adaptive 3D spatial-grid vertex clustering (pure backend / hard-cap safety)
    pos, nrm, uv, joints, weights, indices = _decimate_adaptive_grid(
        pos, nrm, uv, mat_slots, joints, weights, indices, target_tris
    )
    if len(indices) < 3:
        raise ValueError("Decimation produced zero triangles")

    # Post-clustering micro AABB snap so final feet Y == 0.0, height == target_height, XZ centered
    xs2 = pos[0::3]
    ys2 = pos[1::3]
    zs2 = pos[2::3]
    min_x2, max_x2 = min(xs2), max(xs2)
    min_y2, max_y2 = min(ys2), max(ys2)
    min_z2, max_z2 = min(zs2), max(zs2)
    h2 = max_y2 - min_y2
    scale2 = resolved_height / max(1e-4, h2)
    cx2 = 0.5 * (min_x2 + max_x2)
    cz2 = 0.5 * (min_z2 + max_z2)

    t2, _, _ = _apply_similarity_inplace(
        pos,
        nrm,
        cx=cx2,
        min_y=min_y2,
        cz=cz2,
        scale=scale2,
        facing_yaw_deg=0.0,
    )

    # Combine similarity transform S_total = S2 @ S1 for skeleton root & inverseBindMatrices
    s_total = scale2 * scale1
    t_total = (
        t1[0] * scale2 + t2[0],
        t1[1] * scale2 + t2[1],
        t1[2] * scale2 + t2[2],
    )
    s_total_mat = _mat4_from_trs(t_total, q_norm, (s_total, s_total, s_total))

    if not had_normals:
        nrm = _compute_smooth_normals(pos, indices)

    # Re-encode albedo_128.png bytes (also embedded inside output model.glb)
    png_buf = io.BytesIO()
    albedo_img.save(png_buf, format="PNG", optimize=True)
    albedo_png_bytes = png_buf.getvalue()

    # Build output GLB 2.0 binary & JSON
    bb = _GlbBinBuilder()
    out_v_count = len(pos) // 3
    out_tri_count = len(indices) // 3

    pos_acc = bb.add_accessor(
        pos, component_type=5126, acc_type="VEC3", count=out_v_count, target=34962, with_minmax=True
    )
    nrm_acc = bb.add_accessor(
        nrm, component_type=5126, acc_type="VEC3", count=out_v_count, target=34962
    )
    uv_acc = bb.add_accessor(
        uv, component_type=5126, acc_type="VEC2", count=out_v_count, target=34962
    )

    prim_attrs: dict[str, int] = {
        "POSITION": pos_acc,
        "NORMAL": nrm_acc,
        "TEXCOORD_0": uv_acc,
    }
    has_skin = bool(unified_joint_nodes) and joints is not None and weights is not None
    if has_skin and joints is not None and weights is not None:
        j_acc = bb.add_accessor(
            joints, component_type=5123, acc_type="VEC4", count=out_v_count, target=34962
        )
        w_acc = bb.add_accessor(
            weights, component_type=5126, acc_type="VEC4", count=out_v_count, target=34962
        )
        prim_attrs["JOINTS_0"] = j_acc
        prim_attrs["WEIGHTS_0"] = w_acc

    if out_v_count <= 65535:
        idx_arr = array.array("H", indices)
        idx_acc = bb.add_accessor(
            idx_arr, component_type=5123, acc_type="SCALAR", count=len(idx_arr), target=34963
        )
    else:
        idx_acc = bb.add_accessor(
            indices, component_type=5125, acc_type="SCALAR", count=len(indices), target=34963
        )

    img_bv = bb.add_bytes(albedo_png_bytes)

    # Build output nodes, skin, and animations (preserving skeleton hierarchy under shared vf_scene_root)
    out_nodes: list[dict[str, Any]] = []
    out_skins: list[dict[str, Any]] = []
    out_animations: list[dict[str, Any]] = []
    clip_names: list[str] = []

    if has_skin:
        orig_nodes = active_gltf.get("nodes", [])
        orig_anims = active_gltf.get("animations", [])

        # Determine all nodes to keep for skeleton + animations
        keep_set: set[int] = set(unified_joint_nodes)
        for anim in orig_anims:
            for ch in anim.get("channels", []):
                tn = ch.get("target", {}).get("node")
                if isinstance(tn, int) and 0 <= tn < len(orig_nodes):
                    keep_set.add(tn)

        # Add all ancestors of kept nodes
        for nid in list(keep_set):
            cur = parents[nid] if 0 <= nid < len(parents) else None
            while cur is not None:
                keep_set.add(cur)
                cur = parents[cur]

        keep_sorted = sorted(keep_set)
        # Node 0: vf_scene_root (common ancestor of mesh + skeleton for panda3d-gltf!)
        # Node 1: vf_mesh (identity, mesh=0, skin=0)
        # Node 2: vf_norm_root (TRS = S_total, parent of original skeleton roots)
        old_to_new: dict[int, int] = {old_i: 3 + k for k, old_i in enumerate(keep_sorted)}
        skel_roots = [
            old_to_new[old_i]
            for old_i in keep_sorted
            if parents[old_i] is None or parents[old_i] not in keep_set
        ]

        out_nodes.append({"name": "vf_scene_root", "children": [1, 2]})
        out_nodes.append({"name": "vf_mesh", "mesh": 0, "skin": 0})
        out_nodes.append(
            {
                "name": "vf_norm_root",
                "translation": [float(t_total[0]), float(t_total[1]), float(t_total[2])],
                "rotation": [float(q_norm[0]), float(q_norm[1]), float(q_norm[2]), float(q_norm[3])],
                "scale": [float(s_total), float(s_total), float(s_total)],
                "children": skel_roots,
            }
        )

        used_bone_names: set[str] = {"vf_scene_root", "vf_mesh", "vf_norm_root"}
        for old_i in keep_sorted:
            src_n = orig_nodes[old_i]
            raw_name = str(src_n.get("name") or f"joint_{old_i}")
            name = raw_name
            suffix = 1
            while name in used_bone_names:
                name = f"{raw_name}_{suffix}"
                suffix += 1
            used_bone_names.add(name)

            new_n: dict[str, Any] = {"name": name}
            if "matrix" in src_n:
                new_n["matrix"] = [float(v) for v in src_n["matrix"]]
            else:
                if "translation" in src_n:
                    new_n["translation"] = [float(v) for v in src_n["translation"]]
                if "rotation" in src_n:
                    new_n["rotation"] = [float(v) for v in src_n["rotation"]]
                if "scale" in src_n:
                    new_n["scale"] = [float(v) for v in src_n["scale"]]
            kept_children = [old_to_new[ch] for ch in src_n.get("children", []) if ch in keep_set]
            if kept_children:
                new_n["children"] = kept_children
            out_nodes.append(new_n)

        # Compute exact normalized inverseBindMatrices: IBM'[j] = inv(S_total @ orig_world_mat[j])
        ibm_floats = array.array("f")
        new_joint_indices: list[int] = []
        for j_old in unified_joint_nodes:
            new_joint_indices.append(old_to_new[j_old])
            new_world_j = _mat4_mul(s_total_mat, world_mats[j_old])
            new_ibm = _mat4_inv(new_world_j)
            ibm_floats.extend(_mat4_to_col_major(new_ibm))

        ibm_acc = bb.add_accessor(
            ibm_floats, component_type=5126, acc_type="MAT4", count=len(new_joint_indices)
        )
        out_skins.append(
            {
                "name": "vf_skin",
                "inverseBindMatrices": ibm_acc,
                "joints": new_joint_indices,
                "skeleton": 2,
            }
        )

        # Copy animations with remapped target nodes & optional dense keyframe thinning
        for a_idx, anim in enumerate(orig_anims):
            orig_samplers = anim.get("samplers", [])
            orig_channels = anim.get("channels", [])
            new_samplers: list[dict[str, Any]] = []
            new_channels: list[dict[str, Any]] = []
            sampler_map: dict[int, int] = {}

            for ch in orig_channels:
                target = ch.get("target", {})
                t_node = target.get("node")
                t_path = target.get("path")
                s_idx = ch.get("sampler")
                if (
                    not isinstance(t_node, int)
                    or t_node not in old_to_new
                    or t_path not in ("translation", "rotation", "scale")
                    or not isinstance(s_idx, int)
                    or not (0 <= s_idx < len(orig_samplers))
                ):
                    continue
                if s_idx not in sampler_map:
                    smp = orig_samplers[s_idx]
                    interp = str(smp.get("interpolation", "LINEAR"))
                    t_arr, _ = _read_accessor_floats(active_gltf, buffers, int(smp["input"]))
                    v_arr, v_nc = _read_accessor_floats(active_gltf, buffers, int(smp["output"]))
                    t_arr, v_arr = _thin_animation_sampler(t_arr, v_arr, v_nc, interp)
                    out_type = "VEC4" if t_path == "rotation" else "VEC3"
                    if v_nc != _TYPE_COUNTS[out_type]:
                        continue
                    in_acc = bb.add_accessor(
                        t_arr,
                        component_type=5126,
                        acc_type="SCALAR",
                        count=len(t_arr),
                        with_minmax=True,
                    )
                    out_acc = bb.add_accessor(
                        v_arr,
                        component_type=5126,
                        acc_type=out_type,
                        count=len(v_arr) // v_nc,
                    )
                    sampler_map[s_idx] = len(new_samplers)
                    new_samplers.append(
                        {
                            "input": in_acc,
                            "interpolation": interp,
                            "output": out_acc,
                        }
                    )
                new_channels.append(
                    {
                        "sampler": sampler_map[s_idx],
                        "target": {
                            "node": old_to_new[t_node],
                            "path": t_path,
                        },
                    }
                )

            if new_channels:
                cname = str(anim.get("name") or f"clip_{a_idx}")
                clip_names.append(cname)
                out_animations.append(
                    {
                        "name": cname,
                        "channels": new_channels,
                        "samplers": new_samplers,
                    }
                )
    else:
        out_nodes.append({"name": "vf_scene_root", "children": [1]})
        out_nodes.append({"name": "vf_mesh", "mesh": 0})

    out_gltf: dict[str, Any] = {
        "asset": {
            "version": "2.0",
            "generator": "voxel_frontier/tools/import_glb.py",
        },
        "scene": 0,
        "scenes": [{"name": "Scene", "nodes": [0]}],
        "nodes": out_nodes,
        "meshes": [
            {
                "name": f"{role}_{target_id}",
                "primitives": [
                    {
                        "attributes": prim_attrs,
                        "indices": idx_acc,
                        "material": 0,
                        "mode": 4,
                    }
                ],
            }
        ],
        "materials": [
            {
                "name": "vf_albedo",
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": 0},
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.85,
                },
            }
        ],
        "textures": [{"sampler": 0, "source": 0}],
        "samplers": [
            {
                "magFilter": 9728,  # NEAREST for crisp 128x128 pixel art
                "minFilter": 9729,  # LINEAR for anti-aliased distance sampling
                "wrapS": 10497,     # REPEAT
                "wrapT": 10497,     # REPEAT
            }
        ],
        "images": [{"bufferView": img_bv, "mimeType": "image/png"}],
        "accessors": bb.accessors,
        "bufferViews": bb.buffer_views,
        "buffers": [{"byteLength": len(bb.buf)}],
    }
    if out_skins:
        out_gltf["skins"] = out_skins
    if out_animations:
        out_gltf["animations"] = out_animations

    out_glb_bytes = pack_glb(out_gltf, bytes(bb.buf))
    sha256_hex = hashlib.sha256(out_glb_bytes).hexdigest()

    # Final measured height from output vertex array
    out_ys = pos[1::3]
    final_height = round(float(max(out_ys) - min(out_ys)), 5)

    # Stage 5: Write artifacts, manifest.json, and atomically update registry.json
    out_models_dir.mkdir(parents=True, exist_ok=True)
    target_dir = out_models_dir / role / target_id
    _check_containment(out_models_dir, target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    glb_path = target_dir / "model.glb"
    albedo_path = target_dir / "albedo_128.png"
    manifest_path = target_dir / "manifest.json"
    registry_path = out_models_dir / "registry.json"

    for p in (glb_path, albedo_path, manifest_path, registry_path):
        _check_containment(out_models_dir, p)

    _atomic_write_bytes(glb_path, out_glb_bytes)
    _atomic_write_bytes(albedo_path, albedo_png_bytes)

    manifest: dict[str, Any] = {
        "schema_version": REGISTRY_SCHEMA_VERSION,
        "role": role,
        "id": target_id,
        "source_tris": int(orig_source_tris),
        "output_tris": int(out_tri_count),
        "joints": int(len(unified_joint_nodes)),
        "clips": list(clip_names),
        "height": final_height,
        "target_height": round(resolved_height, 5),
        "tex_size": int(tex_size),
        "facing_yaw": float(facing_yaw),
        "backend": used_backend,
        "sha256": sha256_hex,
    }
    _atomic_write_json(manifest_path, manifest)

    registry = _load_registry(out_models_dir)
    reg_key = f"{role}:{target_id}"
    registry["models"][reg_key] = {
        "role": role,
        "id": target_id,
        "glb": f"{role}/{target_id}/model.glb",
        "albedo": f"{role}/{target_id}/albedo_128.png",
        "manifest": f"{role}/{target_id}/manifest.json",
        "sha256": sha256_hex,
        "height": final_height,
        "output_tris": int(out_tri_count),
        "joints": int(len(unified_joint_nodes)),
        "clips": list(clip_names),
    }
    _atomic_write_json(registry_path, registry)

    if verify:
        verify_registered_model(
            role,
            target_id,
            models_dir=out_models_dir,
            expected_height=resolved_height,
            expected_tex_size=tex_size,
        )

    return manifest


def verify_registered_model(
    role: str,
    target_id: str,
    *,
    models_dir: Path | None = None,
    expected_height: float | None = None,
    expected_tex_size: int | None = None,
    height_tol: float = 0.05,
) -> dict[str, Any]:
    """Re-parse and verify a registered model's GLB, PNG, SHA-256, tris, and normalized AABB."""
    validate_role_and_id(role, target_id)
    base_dir = Path(models_dir) if models_dir is not None else DEFAULT_MODELS_DIR
    _reject_symlink(base_dir)
    registry = _load_registry(base_dir)
    reg_key = f"{role}:{target_id}"
    entry = registry["models"].get(reg_key)
    if not isinstance(entry, dict):
        raise ValueError(f"Model {reg_key!r} is not registered in {base_dir / 'registry.json'}")

    glb_path = base_dir / entry["glb"]
    albedo_path = base_dir / entry["albedo"]
    manifest_path = base_dir / entry["manifest"]
    for p in (glb_path, albedo_path, manifest_path):
        _check_containment(base_dir, p)
        if not p.is_file():
            raise FileNotFoundError(f"Missing registered artifact: {p}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    glb_bytes = glb_path.read_bytes()
    actual_sha = hashlib.sha256(glb_bytes).hexdigest()
    if actual_sha != entry.get("sha256") or actual_sha != manifest.get("sha256"):
        raise ValueError(f"SHA-256 mismatch for {reg_key}: actual={actual_sha}")

    # Re-parse GLB & measure bind-pose AABB
    parsed_gltf, parsed_bin = parse_glb(glb_bytes)
    parsed_bufs = _resolve_buffers(parsed_gltf, parsed_bin)
    min_x, min_y, min_z, max_x, max_y, max_z, tri_count = _measure_glb_aabb(
        parsed_gltf, parsed_bufs
    )
    if tri_count < 1 or tri_count > MAX_OUTPUT_TRIS:
        raise ValueError(f"Output triangle count {tri_count} out of bounds [1, {MAX_OUTPUT_TRIS}]")
    if tri_count != int(entry["output_tris"]) or tri_count != int(manifest["output_tris"]):
        raise ValueError(
            f"Triangle count mismatch: glb={tri_count}, registry={entry['output_tris']}, manifest={manifest['output_tris']}"
        )

    measured_height = max_y - min_y
    target_h = (
        float(expected_height)
        if expected_height is not None
        else float(manifest.get("target_height", entry["height"]))
    )
    tol = max(height_tol, target_h * 0.05)
    if abs(min_y) > tol:
        raise ValueError(f"Model feet not grounded at Y=0: min_y={min_y:.4f}")
    if abs(measured_height - target_h) > tol:
        raise ValueError(
            f"Normalized height {measured_height:.4f} differs from target {target_h:.4f} (tol={tol:.4f})"
        )

    # Verify albedo PNG dimensions and RGBA mode
    want_tex = (
        int(expected_tex_size)
        if expected_tex_size is not None
        else int(manifest.get("tex_size", DEFAULT_TEX_SIZE))
    )
    with Image.open(albedo_path) as img:
        if img.mode != "RGBA":
            raise ValueError(f"albedo_128.png must be RGBA, got {img.mode}")
        if img.size != (want_tex, want_tex):
            raise ValueError(f"albedo_128.png size {img.size} != ({want_tex}, {want_tex})")

    # Verify joints & clips counts match
    parsed_skins = parsed_gltf.get("skins", [])
    parsed_joints = len(parsed_skins[0].get("joints", [])) if parsed_skins else 0
    if parsed_joints != int(entry["joints"]):
        raise ValueError(f"Joint count mismatch: glb={parsed_joints}, registry={entry['joints']}")

    parsed_clips = [str(a.get("name", "")) for a in parsed_gltf.get("animations", [])]
    if parsed_clips != list(entry["clips"]):
        raise ValueError(f"Clip list mismatch: glb={parsed_clips}, registry={entry['clips']}")

    return {
        "key": reg_key,
        "sha256": actual_sha,
        "output_tris": tri_count,
        "height": round(measured_height, 5),
        "min_y": round(min_y, 5),
        "center_xz": (round(0.5 * (min_x + max_x), 5), round(0.5 * (min_z + max_z), 5)),
        "tex_size": want_tex,
        "joints": parsed_joints,
        "clips": parsed_clips,
    }


def remove_registered_model(
    role: str,
    target_id: str,
    *,
    models_dir: Path | None = None,
) -> bool:
    """Safely delete ``<models_dir>/<role>/<id>`` and remove ``<role>:<id>`` from ``registry.json``."""
    validate_role_and_id(role, target_id)
    base_dir = Path(models_dir) if models_dir is not None else DEFAULT_MODELS_DIR
    _reject_symlink(base_dir)
    if not base_dir.exists():
        return False

    base_resolved = base_dir.resolve()
    role_dir = base_dir / role
    target_dir = role_dir / target_id

    _check_containment(base_dir, role_dir)
    resolved_target = _check_containment(base_dir, target_dir)
    if resolved_target == base_resolved:
        raise ValueError("Refusing to delete models_dir root")

    removed_anything = False
    if target_dir.exists():
        # Verify no symlinks anywhere inside target_dir before deleting
        for root, dirs, files in os.walk(target_dir, followlinks=False):
            root_p = Path(root)
            _reject_symlink(root_p)
            for name in dirs + files:
                _reject_symlink(root_p / name)
        shutil.rmtree(target_dir)
        removed_anything = True

    # Clean up empty role directory so repo stays pristine
    if role_dir.is_dir() and not role_dir.is_symlink():
        try:
            next(role_dir.iterdir())
        except StopIteration:
            role_dir.rmdir()

    reg_path = base_dir / "registry.json"
    if reg_path.exists():
        _check_containment(base_dir, reg_path)
        registry = _load_registry(base_dir)
        reg_key = f"{role}:{target_id}"
        if reg_key in registry["models"]:
            del registry["models"][reg_key]
            if not registry["models"]:
                _atomic_write_bytes(
                    reg_path,
                    (
                        json.dumps(
                            {"schema_version": REGISTRY_SCHEMA_VERSION, "models": {}},
                            ensure_ascii=False,
                            allow_nan=False,
                        )
                        + "\n"
                    ).encode("utf-8"),
                )
            else:
                _atomic_write_json(reg_path, registry)
            removed_anything = True

    return removed_anything


# ---------------------------------------------------------------------------
# Synthetic Rigged Animated GLB Generator (for Tests & Benchmarks)
# ---------------------------------------------------------------------------


def build_synthetic_rigged_glb(
    out_path: Path | None = None,
    *,
    subdivisions: int = 80,
    height: float = 3.5,
    num_joints: int = 4,
    tex_size: int = 256,
    with_texture: bool = True,
    with_animations: bool = True,
    multi_material: bool = False,
) -> bytes:
    """Build a valid rigged & animated GLB 2.0 humanoid capsule mesh for testing & benchmarking.

    With default ``subdivisions=80``, generates ``80 * 128 * 2 = 20,480`` triangles
    offset in space (``y in [-0.5, -0.5 + height]``, ``xz`` shifted by ``(1.8, -1.2)``)
    so AABB normalization, vertex clustering, skin-weight re-normalization, texture
    baking, and animation preservation are all thoroughly exercised.
    """
    rings = max(4, int(subdivisions))
    segs = max(6, int(round(subdivisions * 1.6)))
    n_joints = max(1, min(16, int(num_joints)))

    offset_x, offset_y, offset_z = 1.8, -0.5, -1.2
    radius = height * 0.22

    pos = array.array("f")
    nrm = array.array("f")
    uv = array.array("f")
    joints = array.array("H")
    weights = array.array("f")

    for r in range(rings + 1):
        v_frac = float(r) / float(rings)  # 0 at feet, 1 at head
        # Taper at bottom and top like a capsule
        profile = math.sin(v_frac * math.pi)
        rad = max(0.02 * radius, radius * (0.25 + 0.75 * profile))
        y = offset_y + v_frac * height

        # Smooth 2-bone blend along vertical spine
        bone_pos = v_frac * float(n_joints - 1)
        b0 = min(n_joints - 1, int(math.floor(bone_pos)))
        b1 = min(n_joints - 1, b0 + 1)
        frac = bone_pos - float(b0)
        w0 = 1.0 - frac
        w1 = frac

        for s in range(segs + 1):
            u_frac = float(s) / float(segs)
            ang = u_frac * 2.0 * math.pi
            ca = math.cos(ang)
            sa = math.sin(ang)
            x = offset_x + rad * ca
            z = offset_z + rad * sa
            pos.extend((x, y, z))
            # Outward normal
            ny = (v_frac - 0.5) * 0.3
            ln = math.sqrt(ca * ca + ny * ny + sa * sa)
            nrm.extend((ca / ln, ny / ln, sa / ln))
            uv.extend((u_frac, 1.0 - v_frac))
            joints.extend((b0, b1, 0, 0))
            weights.extend((w0, w1, 0.0, 0.0))

    idx_a = array.array("I")
    idx_b = array.array("I")
    mid_ring = rings // 2
    stride = segs + 1
    for r in range(rings):
        target_idx = idx_b if (multi_material and r >= mid_ring) else idx_a
        row0 = r * stride
        row1 = (r + 1) * stride
        for s in range(segs):
            i0 = row0 + s
            i1 = row0 + s + 1
            i2 = row1 + s
            i3 = row1 + s + 1
            target_idx.extend((i0, i1, i2, i1, i3, i2))

    v_count = len(pos) // 3
    bb = _GlbBinBuilder()
    pos_acc = bb.add_accessor(
        pos, component_type=5126, acc_type="VEC3", count=v_count, target=34962, with_minmax=True
    )
    nrm_acc = bb.add_accessor(
        nrm, component_type=5126, acc_type="VEC3", count=v_count, target=34962
    )
    uv_acc = bb.add_accessor(
        uv, component_type=5126, acc_type="VEC2", count=v_count, target=34962
    )
    j_acc = bb.add_accessor(
        joints, component_type=5123, acc_type="VEC4", count=v_count, target=34962
    )
    w_acc = bb.add_accessor(
        weights, component_type=5126, acc_type="VEC4", count=v_count, target=34962
    )

    primitives: list[dict[str, Any]] = []
    idx_acc_a = bb.add_accessor(
        idx_a, component_type=5125, acc_type="SCALAR", count=len(idx_a), target=34963
    )
    primitives.append(
        {
            "attributes": {
                "POSITION": pos_acc,
                "NORMAL": nrm_acc,
                "TEXCOORD_0": uv_acc,
                "JOINTS_0": j_acc,
                "WEIGHTS_0": w_acc,
            },
            "indices": idx_acc_a,
            "material": 0,
            "mode": 4,
        }
    )
    if multi_material and len(idx_b) > 0:
        idx_acc_b = bb.add_accessor(
            idx_b, component_type=5125, acc_type="SCALAR", count=len(idx_b), target=34963
        )
        primitives.append(
            {
                "attributes": {
                    "POSITION": pos_acc,
                    "NORMAL": nrm_acc,
                    "TEXCOORD_0": uv_acc,
                    "JOINTS_0": j_acc,
                    "WEIGHTS_0": w_acc,
                },
                "indices": idx_acc_b,
                "material": 1,
                "mode": 4,
            }
        )

    # Skeleton nodes: Node 0 = scene_root, Node 1 = mesh_node, Nodes 2..2+n_joints-1 = bone chain
    nodes: list[dict[str, Any]] = [
        {"name": "synth_root", "children": [1, 2]},
        {"name": "synth_mesh", "mesh": 0, "skin": 0},
    ]
    step_y = height / float(max(1, n_joints - 1)) if n_joints > 1 else 0.0
    joint_node_ids: list[int] = []
    ibm_floats = array.array("f")
    for j in range(n_joints):
        nid = 2 + j
        joint_node_ids.append(nid)
        n_dict: dict[str, Any] = {"name": f"bone_{j}"}
        if j == 0:
            n_dict["translation"] = [offset_x, offset_y, offset_z]
            wx, wy, wz = offset_x, offset_y, offset_z
        else:
            n_dict["translation"] = [0.0, step_y, 0.0]
            wx, wy, wz = offset_x, offset_y + j * step_y, offset_z
        if j + 1 < n_joints:
            n_dict["children"] = [nid + 1]
        nodes.append(n_dict)
        # Inverse bind matrix for pure translation (wx, wy, wz)
        ibm = _mat4_from_trs((-wx, -wy, -wz), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0))
        ibm_floats.extend(_mat4_to_col_major(ibm))

    ibm_acc = bb.add_accessor(
        ibm_floats, component_type=5126, acc_type="MAT4", count=n_joints
    )

    # Materials & optional textures
    materials: list[dict[str, Any]] = []
    textures: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    if with_texture:
        for m_i in range(2 if multi_material else 1):
            img = Image.new("RGBA", (tex_size, tex_size), (0, 0, 0, 255))
            px = img.load()
            for yy in range(tex_size):
                for xx in range(tex_size):
                    checker = ((xx // 16) + (yy // 16)) % 2 == 0
                    if m_i == 0:
                        px[xx, yy] = (72, 168, 96, 255) if checker else (44, 112, 64, 255)
                    else:
                        px[xx, yy] = (200, 120, 60, 255) if checker else (140, 75, 40, 255)
            buf_io = io.BytesIO()
            img.save(buf_io, format="PNG")
            bv_i = bb.add_bytes(buf_io.getvalue())
            images.append({"bufferView": bv_i, "mimeType": "image/png"})
            textures.append({"source": m_i})
            materials.append(
                {
                    "name": f"mat_{m_i}",
                    "pbrMetallicRoughness": {"baseColorTexture": {"index": m_i}},
                }
            )
    else:
        materials.append(
            {
                "name": "solid_mat_0",
                "pbrMetallicRoughness": {"baseColorFactor": [0.3, 0.7, 0.4, 1.0]},
            }
        )
        if multi_material:
            materials.append(
                {
                    "name": "solid_mat_1",
                    "pbrMetallicRoughness": {"baseColorFactor": [0.8, 0.3, 0.2, 1.0]},
                }
            )

    # Optional animations: Idle, Walk, Attack
    animations: list[dict[str, Any]] = []
    if with_animations:
        target_bone = joint_node_ids[min(1, n_joints - 1)]
        for clip_name, amp in (("Idle", 0.08), ("Walk", 0.32), ("Attack", 0.65)):
            t_arr = array.array("f", [0.0, 0.25, 0.5, 0.75, 1.0])
            r_arr = array.array("f")
            for t in t_arr:
                ang = math.sin(t * 2.0 * math.pi) * amp
                r_arr.extend((math.sin(ang * 0.5), 0.0, 0.0, math.cos(ang * 0.5)))
            t_acc = bb.add_accessor(
                t_arr, component_type=5126, acc_type="SCALAR", count=len(t_arr), with_minmax=True
            )
            r_acc = bb.add_accessor(
                r_arr, component_type=5126, acc_type="VEC4", count=len(t_arr)
            )
            animations.append(
                {
                    "name": clip_name,
                    "samplers": [{"input": t_acc, "interpolation": "LINEAR", "output": r_acc}],
                    "channels": [
                        {
                            "sampler": 0,
                            "target": {"node": target_bone, "path": "rotation"},
                        }
                    ],
                }
            )

    gltf: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "voxel_frontier_synthetic_glb"},
        "scene": 0,
        "scenes": [{"name": "Scene", "nodes": [0]}],
        "nodes": nodes,
        "meshes": [{"name": "synth_capsule", "primitives": primitives}],
        "skins": [
            {
                "name": "synth_skin",
                "inverseBindMatrices": ibm_acc,
                "joints": joint_node_ids,
                "skeleton": joint_node_ids[0],
            }
        ],
        "materials": materials,
        "accessors": bb.accessors,
        "bufferViews": bb.buffer_views,
        "buffers": [{"byteLength": len(bb.buf)}],
    }
    if textures:
        gltf["textures"] = textures
    if images:
        gltf["images"] = images
    if animations:
        gltf["animations"] = animations

    glb_bytes = pack_glb(gltf, bytes(bb.buf))
    if out_path is not None:
        out_p = Path(out_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes(glb_bytes)
    return glb_bytes


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="import_glb.py",
        description="Convert, normalize, decimate, bake 128x128 albedo, and register/remove GLB 2.0 models.",
    )
    p.add_argument("--input", type=Path, help="Path to source .glb file (required unless --remove)")
    p.add_argument(
        "--role",
        required=True,
        choices=VALID_ROLES,
        help="Target entity role (player, monster, npc)",
    )
    p.add_argument("--id", required=True, dest="target_id", help="Target entity id ([a-z0-9_]{1,48})")
    p.add_argument(
        "--target-height",
        type=float,
        default=None,
        help="Normalized height in meters (default: 1.75 for player/npc, EnemyDef.size[1] for monster)",
    )
    p.add_argument(
        "--target-tris",
        type=int,
        default=DEFAULT_TARGET_TRIS,
        help=f"Target triangle count (default: {DEFAULT_TARGET_TRIS}, max: {MAX_OUTPUT_TRIS})",
    )
    p.add_argument(
        "--tex-size",
        type=int,
        default=DEFAULT_TEX_SIZE,
        help=f"Baked RGBA albedo texture size in pixels (default: {DEFAULT_TEX_SIZE})",
    )
    p.add_argument(
        "--facing-yaw",
        type=float,
        default=0.0,
        help="Yaw rotation around Y axis in degrees (default: 0)",
    )
    p.add_argument(
        "--backend",
        choices=("auto", "pure", "blender"),
        default="auto",
        help="Decimation backend (default: auto)",
    )
    p.add_argument(
        "--verify",
        action="store_true",
        help="Re-parse and verify output GLB, PNG, SHA-256, triangle cap, and height after conversion",
    )
    p.add_argument(
        "--remove",
        action="store_true",
        help="Remove & unregister <role>:<id> instead of converting",
    )
    p.add_argument(
        "--models-dir",
        type=Path,
        default=DEFAULT_MODELS_DIR,
        help=f"Override models registry directory (default: {DEFAULT_MODELS_DIR})",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)
    try:
        if args.remove:
            removed = remove_registered_model(
                args.role, args.target_id, models_dir=args.models_dir
            )
            print(
                json.dumps(
                    {
                        "action": "remove",
                        "key": f"{args.role}:{args.target_id}",
                        "removed": removed,
                    },
                    ensure_ascii=False,
                )
            )
            return 0

        if args.input is None:
            parser.error("--input is required unless --remove is specified")

        manifest = convert_glb(
            args.input,
            args.role,
            args.target_id,
            target_height=args.target_height,
            target_tris=args.target_tris,
            tex_size=args.tex_size,
            facing_yaw=args.facing_yaw,
            backend=args.backend,
            models_dir=args.models_dir,
            verify=args.verify,
        )
        print(json.dumps(manifest, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
