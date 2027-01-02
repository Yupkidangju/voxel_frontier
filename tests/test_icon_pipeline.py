"""Pixel-art icon pipeline, atlas integrity, security hardening, HUD smoke, and packaging tests."""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import threading
import tomllib
import types
import warnings
import zlib

from PIL import Image
import pytest

from voxel_frontier.core.types import EQUIP_SLOTS, ItemStack, StructureInstance, WorldMeta
from voxel_frontier.data import catalog
from voxel_frontier.game.simulation import SimulationEngine
from voxel_frontier.render import icon_loader

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = REPO_ROOT / "tools"
ICONS_DIR = REPO_ROOT / "src" / "voxel_frontier" / "data" / "icons"
ATLAS_PATH = ICONS_DIR / "atlas.png"
REGISTRY_PATH = ICONS_DIR / "registry.json"
ICO_PATH = REPO_ROOT / "packaging" / "icon.ico"
SPEC_PATH = REPO_ROOT / "voxel_frontier.spec"
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"
KO_JSON_PATH = REPO_ROOT / "src" / "voxel_frontier" / "data" / "i18n" / "ko.json"
HUD_PATH = REPO_ROOT / "src" / "voxel_frontier" / "render" / "hud.py"
ICON_LOADER_PATH = REPO_ROOT / "src" / "voxel_frontier" / "render" / "icon_loader.py"
GENERATE_ICONS_PATH = TOOLS_DIR / "generate_icons.py"
ICON_ART_DIR = TOOLS_DIR / "icon_art"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
if str(REPO_ROOT / "tests" / "e2e") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tests" / "e2e"))

import generate_icons  # noqa: E402
from icon_art import manifest  # noqa: E402
import _render_fakes  # noqa: E402


_VERSION_TAG_RE = re.compile(r"\[v\d+\.\d+\.\d+\]")
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_ICO_SIZES = ((16, 16), (32, 32), (48, 48), (256, 256))
_SLOT_BG_RGB = (0x18, 0x21, 0x32)
_BANNED_CALL_NAMES = frozenset({"eval", "exec", "__import__"})
_BANNED_IMPORT_ROOTS = frozenset(
    {"numpy", "importlib", "pickle", "marshal", "shelve", "runpy"}
)
_ENGINE_IMPORT_ROOTS = frozenset({"ursina", "panda3d", "direct"})


@pytest.fixture(autouse=True)
def _isolate_icon_loader_cache():
    icon_loader.reset_icon_loader_cache()
    yield
    icon_loader.reset_icon_loader_cache()


def _srgb_channel_to_lin(c: int) -> float:
    s = c / 255.0
    if s <= 0.04045:
        return s / 12.92
    return ((s + 0.055) / 1.055) ** 2.4


def _rel_luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return (
        0.2126 * _srgb_channel_to_lin(r)
        + 0.7152 * _srgb_channel_to_lin(g)
        + 0.0722 * _srgb_channel_to_lin(b)
    )


def _contrast_ratio(rgb_a: tuple[int, int, int], rgb_b: tuple[int, int, int]) -> float:
    la = _rel_luminance(rgb_a)
    lb = _rel_luminance(rgb_b)
    hi, lo = (la, lb) if la >= lb else (lb, la)
    return (hi + 0.05) / (lo + 0.05)


def _png_chunk(ctype: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)


def _make_minimal_png(
    width: int,
    height: int,
    *,
    extra_chunks_after_ihdr: list[tuple[bytes, bytes]] | None = None,
    extra_chunks_after_iend: list[tuple[bytes, bytes]] | None = None,
    include_iend: bool = True,
    trailing_bytes: bytes = b"",
) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    raw_scanline = b"\x00" + b"\x00\x00\x00\x00" * width
    # For huge header bombs keep IDAT tiny and syntactically valid zlib
    idat_payload = zlib.compress(raw_scanline if height <= 64 else b"\x00\x00\x00\x00\x00")
    parts = [_PNG_SIG, _png_chunk(b"IHDR", ihdr)]
    if extra_chunks_after_ihdr:
        for ctype, data in extra_chunks_after_ihdr:
            parts.append(_png_chunk(ctype, data))
    parts.append(_png_chunk(b"IDAT", idat_payload))
    if include_iend:
        parts.append(_png_chunk(b"IEND", b""))
    if extra_chunks_after_iend:
        for ctype, data in extra_chunks_after_iend:
            parts.append(_png_chunk(ctype, data))
    if trailing_bytes:
        parts.append(trailing_bytes)
    return b"".join(parts)


def _write_bundle(
    target_dir: Path,
    reg_bytes: bytes,
    png_bytes: bytes | None = None,
) -> tuple[Path, Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    reg_path = target_dir / "registry.json"
    reg_path.write_bytes(reg_bytes)
    atlas_path = target_dir / "atlas.png"
    if png_bytes is not None:
        atlas_path.write_bytes(png_bytes)
    return reg_path, atlas_path


def _make_valid_temp_bundle(target_dir: Path, icon_id: str = "item:wood_log") -> tuple[dict, bytes]:
    img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    for y in range(4, 28):
        for x in range(4, 28):
            img.putpixel((x, y), (40 + x * 4, 80 + y * 3, 180, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=9)
    png_bytes = buf.getvalue()
    crop_sha = hashlib.sha256(img.tobytes()).hexdigest()
    reg = {
        "schema_version": 1,
        "atlas": "atlas.png",
        "atlas_sha256": hashlib.sha256(png_bytes).hexdigest(),
        "tile_size": 32,
        "atlas_width": 32,
        "atlas_height": 32,
        "icons": {
            icon_id: {"x": 0, "y": 0, "w": 32, "h": 32, "sha256": crop_sha},
        },
    }
    _write_bundle(target_dir, json.dumps(reg).encode("utf-8"), png_bytes)
    return reg, png_bytes


def _make_sim() -> SimulationEngine:
    meta = WorldMeta(
        schema_version=4,
        slot_id="slot_icon_test",
        world_name="아이콘 테스트",
        seed=42,
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-02T00:00:00+00:00",
        day_number=1,
        time_of_day=0.25,
        play_seconds=90.0,
    )
    return SimulationEngine(meta)


def _clear_inventory(sim: SimulationEngine) -> None:
    sim.inventory.backpack = [None] * len(sim.inventory.backpack)
    sim.inventory.hotbar = [None] * len(sim.inventory.hotbar)
    for k in list(sim.inventory.equipment):
        sim.inventory.equipment[k] = None


def _make_hud(hud_mod, **extra):
    def _noop(*_args, **_kwargs):
        return None

    kwargs = dict(
        on_start_menu=_noop,
        on_quit=_noop,
        on_create_world=_noop,
        on_load_world=_noop,
        on_delete_world=_noop,
        on_resume=_noop,
        on_save_now=_noop,
        on_to_title=_noop,
        on_respawn=_noop,
        on_craft=_noop,
        on_select_hotbar=_noop,
        on_inv_click=_noop,
        on_chest_click=_noop,
    )
    kwargs.update(extra)
    return hud_mod.HudController(**kwargs)


# ---------------------------------------------------------------------------
# 1. Live catalog mapping coverage
# ---------------------------------------------------------------------------


def test_live_catalog_mapping_coverage() -> None:
    assert manifest.verify_manifest_matches_hud_source(HUD_PATH) is True

    reg = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    icons = reg["icons"]
    reg_ids = set(icons.keys())

    canonical_ids = manifest.get_canonical_icon_ids()
    alias_map = manifest.get_alias_map()
    expected_ids = manifest.get_expected_icon_ids()

    assert len(canonical_ids) == 465
    assert len(alias_map) == 8
    assert len(expected_ids) == 473
    assert len(reg_ids) == 473
    assert 512 - len(canonical_ids) == 47
    assert reg_ids == set(expected_ids), (
        f"missing={sorted(set(expected_ids) - reg_ids)[:5]} orphan={sorted(reg_ids - set(expected_ids))[:5]}"
    )

    assert len(catalog.ITEMS) == 380
    for iid in catalog.ITEMS:
        assert f"item:{iid}" in icons

    assert len(catalog.STRUCTURES) == 40
    for sid in catalog.STRUCTURES:
        assert sid in catalog.ITEMS
        assert f"item:{sid}" in icons

    assert len(catalog.SKILLS) == 15
    for sid in catalog.SKILLS:
        assert f"skill:{sid}" in icons

    assert len(catalog.STATUS_EFFECTS) == 9
    for st in catalog.STATUS_EFFECTS:
        st_name = str(getattr(st, "value", st))
        assert f"status:{st_name}" in icons

    assert len(EQUIP_SLOTS) == 7
    for eq in EQUIP_SLOTS:
        assert f"slot:{eq}" in icons

    assert len(manifest.CRAFT_CATEGORIES) == 11
    for cat in manifest.CRAFT_CATEGORIES:
        assert f"craft_cat:{cat}" in icons

    assert len(manifest.FILTER_CATEGORIES) == 4
    for fcat in manifest.FILTER_CATEGORIES:
        assert f"filter:{fcat}" in icons

    assert len(catalog.MILESTONES) == 8
    for ms in catalog.MILESTONES:
        assert f"milestone:{ms.milestone_id}" in icons

    assert len(catalog.SET_BONUSES) == 10
    for set_id in catalog.SET_BONUSES:
        assert f"set:{set_id}" in icons

    assert len(manifest.UI_ICON_IDS) == 29
    for ui_id in manifest.UI_ICON_IDS:
        assert f"ui:{ui_id}" in icons

    count, errs = icon_loader.validate_icon_registry(ICONS_DIR)
    assert count == 473
    assert errs == []


# ---------------------------------------------------------------------------
# 2. Atlas integrity & art-quality invariants
# ---------------------------------------------------------------------------


def test_atlas_integrity_art_quality_and_ico() -> None:
    png_bytes = ATLAS_PATH.read_bytes()
    reg = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    assert reg["schema_version"] == 1
    assert reg["tile_size"] == 32
    assert reg["atlas_width"] == 1024
    assert reg["atlas_height"] == 512
    assert reg["atlas_sha256"] == hashlib.sha256(png_bytes).hexdigest()

    with Image.open(io.BytesIO(png_bytes)) as atlas:
        assert atlas.format == "PNG"
        assert atlas.mode == "RGBA"
        assert atlas.size == (1024, 512)
        atlas.load()

        icons = reg["icons"]
        canonical_coords: dict[tuple[int, int], str] = {}
        canonical_digests: set[str] = set()
        silhouettes: set[bytes] = set()
        occupied_slots: set[tuple[int, int]] = set()
        occupied_rects: list[tuple[int, int, int, int, str]] = []

        for icon_id, meta in sorted(icons.items()):
            x, y, w, h = meta["x"], meta["y"], meta["w"], meta["h"]
            assert (w, h) == (32, 32)
            assert x % 32 == 0 and y % 32 == 0
            assert 0 <= x and x + w <= 1024
            assert 0 <= y and y + h <= 512

            crop = atlas.crop((x, y, x + w, y + h)).convert("RGBA")
            raw = crop.tobytes()
            sha = hashlib.sha256(raw).hexdigest()
            assert sha == meta["sha256"], f"sha mismatch on {icon_id}"

            if "alias_of" in meta:
                target_id = meta["alias_of"]
                assert target_id in icons and "alias_of" not in icons[target_id]
                target = icons[target_id]
                for field in ("x", "y", "w", "h", "sha256"):
                    assert meta[field] == target[field]
                continue

            coord = (x, y)
            assert coord not in canonical_coords, f"duplicate coord {coord}: {icon_id} vs {canonical_coords[coord]}"
            for ox1, oy1, ox2, oy2, oid in occupied_rects:
                assert not (x < ox2 and x + w > ox1 and y < oy2 and y + h > oy1), f"overlap {icon_id} vs {oid}"
            canonical_coords[coord] = icon_id
            occupied_rects.append((x, y, x + w, y + h, icon_id))
            occupied_slots.add((x // 32, y // 32))
            canonical_digests.add(sha)

            vis_colors: set[tuple[int, int, int, int]] = set()
            contrasts: list[float] = []
            mask = bytearray(1024)
            for idx in range(0, len(raw), 4):
                r, g, b, a = raw[idx], raw[idx + 1], raw[idx + 2], raw[idx + 3]
                if a > 0:
                    assert (r, g, b) != (0, 0, 0), f"pure black pixel in {icon_id}"
                if a >= 16:
                    mask[idx // 4] = 1
                    vis_colors.add((r, g, b, a))
                    contrasts.append(_contrast_ratio((r, g, b), _SLOT_BG_RGB))

            assert len(contrasts) > 0, f"transparent icon {icon_id}"
            assert len(vis_colors) >= 4, f"low color count {len(vis_colors)} in {icon_id}"
            contrasts.sort()
            p90 = contrasts[min(len(contrasts) - 1, int(0.9 * (len(contrasts) - 1)))]
            assert p90 >= 3.0, f"low contrast p90={p90:.2f} in {icon_id}"
            silhouettes.add(bytes(mask))

        assert len(canonical_digests) == 465
        assert len(silhouettes) >= 100

        free_count = 0
        for row in range(16):
            for col in range(32):
                if (col, row) not in occupied_slots:
                    free_count += 1
                    slot = atlas.crop((col * 32, row * 32, (col + 1) * 32, (row + 1) * 32))
                    assert slot.tobytes() == b"\x00" * (32 * 32 * 4), f"non-empty free slot {(col, row)}"
        assert free_count == 47

    # Validate packaging/icon.ico directory entries: 4 PNG-in-ICO RGBA entries (16/32/48/256)
    ico_bytes = ICO_PATH.read_bytes()
    reserved, img_type, count = struct.unpack_from("<HHH", ico_bytes, 0)
    assert (reserved, img_type, count) == (0, 1, 4)

    found_dims: set[tuple[int, int]] = set()
    for i in range(count):
        b_w, b_h, _colors, _res, _planes, _bpp, byte_size, offset = struct.unpack_from(
            "<BBBBHHII", ico_bytes, 6 + i * 16
        )
        dim = (256 if b_w == 0 else b_w, 256 if b_h == 0 else b_h)
        entry_data = ico_bytes[offset : offset + byte_size]
        assert entry_data[:8] == _PNG_SIG, f"ICO entry {dim} is not embedded PNG"
        ihdr_w, ihdr_h = struct.unpack_from(">II", entry_data, 16)
        assert (ihdr_w, ihdr_h) == dim
        found_dims.add(dim)
        with Image.open(io.BytesIO(entry_data)) as png_img:
            assert png_img.format == "PNG"
            assert png_img.mode == "RGBA"
            assert png_img.size == dim
            png_img.load()
    assert found_dims == set(_ICO_SIZES)

    for sz in _ICO_SIZES:
        with Image.open(ICO_PATH) as ico_img:
            ico_img.size = sz
            assert ico_img.mode == "RGBA"
            ico_img.load()


# ---------------------------------------------------------------------------
# 3. Cross-PYTHONHASHSEED determinism
# ---------------------------------------------------------------------------


def test_build_determinism_across_hash_seeds(tmp_path: Path) -> None:
    outputs: dict[str, tuple[bytes, bytes, bytes]] = {}
    for seed in ("1", "99999"):
        out_icons = tmp_path / f"seed_{seed}" / "icons"
        out_ico = tmp_path / f"seed_{seed}" / "icon.ico"
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = seed
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONFAULTHANDLER"] = "1"
        env["PYTHONPATH"] = str(REPO_ROOT / "src")
        proc = subprocess.run(
            [
                sys.executable,
                str(GENERATE_ICONS_PATH),
                "--build",
                "--icons-dir",
                str(out_icons),
                "--ico-path",
                str(out_ico),
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, f"seed={seed} failed: {proc.stderr}"
        outputs[seed] = (
            (out_icons / "atlas.png").read_bytes(),
            (out_icons / "registry.json").read_bytes(),
            out_ico.read_bytes(),
        )

    assert outputs["1"] == outputs["99999"]
    assert outputs["1"][0] == ATLAS_PATH.read_bytes()
    assert outputs["1"][1] == REGISTRY_PATH.read_bytes()
    assert outputs["1"][2] == ICO_PATH.read_bytes()


# ---------------------------------------------------------------------------
# 4. Security & fail-closed fallbacks
# ---------------------------------------------------------------------------


def test_symlink_and_path_traversal_rejected(tmp_path: Path) -> None:
    real_dir = tmp_path / "real_icons"
    reg, png_bytes = _make_valid_temp_bundle(real_dir)

    # 1. Directory symlink
    dir_link = tmp_path / "dir_link"
    dir_link.symlink_to(real_dir, target_is_directory=True)
    cnt, errs = icon_loader.validate_icon_registry(dir_link)
    assert cnt == 0 and errs
    assert icon_loader.get_icon_image("item:wood_log", icons_dir=dir_link) is None

    # 2. Leaf file symlinks (atlas.png, registry.json)
    leaf_reg_dir = tmp_path / "leaf_reg"
    leaf_reg_dir.mkdir()
    (leaf_reg_dir / "registry.json").symlink_to(real_dir / "registry.json")
    (leaf_reg_dir / "atlas.png").write_bytes(png_bytes)
    assert icon_loader.validate_icon_registry(leaf_reg_dir)[1]
    assert icon_loader.get_icon_image("item:wood_log", icons_dir=leaf_reg_dir) is None

    leaf_atlas_dir = tmp_path / "leaf_atlas"
    leaf_atlas_dir.mkdir()
    (leaf_atlas_dir / "registry.json").write_bytes((real_dir / "registry.json").read_bytes())
    (leaf_atlas_dir / "atlas.png").symlink_to(real_dir / "atlas.png")
    assert icon_loader.validate_icon_registry(leaf_atlas_dir)[1]
    assert icon_loader.get_icon_image("item:wood_log", icons_dir=leaf_atlas_dir) is None

    # 3. Intermediate subdir symlink for atlas path
    sub_base = tmp_path / "sub_base"
    sub_base.mkdir()
    outside_sub = tmp_path / "outside_sub"
    outside_sub.mkdir()
    (outside_sub / "atlas.png").write_bytes(png_bytes)
    (sub_base / "nested").symlink_to(outside_sub, target_is_directory=True)
    nested_reg = dict(reg, atlas="nested/atlas.png")
    (sub_base / "registry.json").write_text(json.dumps(nested_reg), encoding="utf-8")
    assert icon_loader.validate_icon_registry(sub_base)[1]
    assert icon_loader.get_icon_image("item:wood_log", icons_dir=sub_base) is None

    # 4. Ancestor symlink (non-default icons_dir)
    real_parent = tmp_path / "real_parent"
    (real_parent / "icons").mkdir(parents=True)
    _make_valid_temp_bundle(real_parent / "icons")
    parent_link = tmp_path / "parent_link"
    parent_link.symlink_to(real_parent, target_is_directory=True)
    assert icon_loader.validate_icon_registry(parent_link / "icons")[1]
    assert icon_loader.get_icon_image("item:wood_log", icons_dir=parent_link / "icons") is None

    # 5. Traversal via sym/sub/..
    sym_sub = tmp_path / "sym_sub"
    (real_parent / "sub").mkdir()
    sym_sub.symlink_to(real_parent, target_is_directory=True)
    dotdot_dir = sym_sub / "sub" / ".." / "icons"
    assert icon_loader.validate_icon_registry(dotdot_dir)[1]
    assert icon_loader.get_icon_image("item:wood_log", icons_dir=dotdot_dir) is None

    # 6. Unsafe atlas paths in registry.json
    for bad_atlas in ("../atlas.png", "sub\\atlas.png", "atlas\x00.png", "/etc/passwd", "C:/atlas.png", "C:\\atlas.png"):
        bad_dir = tmp_path / f"bad_atlas_{hashlib.sha1(bad_atlas.encode()).hexdigest()[:8]}"
        bad_reg = dict(reg, atlas=bad_atlas)
        _write_bundle(bad_dir, json.dumps(bad_reg).encode("utf-8"), png_bytes)
        assert icon_loader.validate_icon_registry(bad_dir)[1], f"accepted {bad_atlas!r}"
        assert icon_loader.get_icon_image("item:wood_log", icons_dir=bad_dir) is None


def test_corrupt_json_variants_fail_closed(tmp_path: Path) -> None:
    base_dir = tmp_path / "base"
    base_reg, png_bytes = _make_valid_temp_bundle(base_dir)
    valid_sha = base_reg["icons"]["item:wood_log"]["sha256"]

    # Deeply nested JSON (RecursionError)
    nested_bytes = (b'{"a":' * 1500) + b"1" + (b"}" * 1500)
    d = tmp_path / "deep"
    _write_bundle(d, nested_bytes, png_bytes)
    assert icon_loader.validate_icon_registry(d)[1]

    # Duplicate keys
    dup_bytes = b'{"schema_version": 1, "schema_version": 1, "icons": {}}'
    d = tmp_path / "dup"
    _write_bundle(d, dup_bytes, png_bytes)
    assert icon_loader.validate_icon_registry(d)[1]

    # NaN / Infinity
    for token in ("NaN", "Infinity", "-Infinity"):
        d = tmp_path / f"nonfinite_{token}"
        _write_bundle(d, f'{{"schema_version": 1, "atlas_width": {token}, "icons": {{}}}}'.encode("utf-8"))
        assert icon_loader.validate_icon_registry(d)[1]

    # bool / float schema_version
    for bad_sv in (True, 1.0, "1", 2):
        d = tmp_path / f"sv_{type(bad_sv).__name__}_{bad_sv}"
        _write_bundle(d, json.dumps({"schema_version": bad_sv, "icons": {}}).encode("utf-8"))
        assert icon_loader.validate_icon_registry(d)[1]

    # Huge integer 10**400
    d = tmp_path / "huge_int"
    _write_bundle(
        d,
        f'{{"schema_version": 1, "atlas_width": {10**400}, "atlas_height": 32, "icons": {{}}}}'.encode("utf-8"),
    )
    assert icon_loader.validate_icon_registry(d)[1]

    # Duplicate coordinates with valid tile_size=32
    d = tmp_path / "dup_coords"
    dup_reg = dict(
        base_reg,
        tile_size=32,
        icons={
            "item:a": {"x": 0, "y": 0, "w": 32, "h": 32, "sha256": valid_sha},
            "item:b": {"x": 0, "y": 0, "w": 32, "h": 32, "sha256": valid_sha},
        },
    )
    _write_bundle(d, json.dumps(dup_reg).encode("utf-8"), png_bytes)
    dup_errs = icon_loader.validate_icon_registry(d)[1]
    assert any("duplicate" in e.lower() for e in dup_errs), f"expected duplicate error, got {dup_errs}"

    # Distinct partially overlapping canonical tiles (omit tile_size so alignment does not short-circuit overlap)
    d = tmp_path / "partial_overlap"
    wide_img = Image.new("RGBA", (64, 32), (0, 0, 0, 0))
    for y in range(4, 28):
        for x in range(4, 60):
            wide_img.putpixel((x, y), ((x * 3) % 256, 120, 190, 255))
    wbuf = io.BytesIO()
    wide_img.save(wbuf, format="PNG", compress_level=9)
    wide_png = wbuf.getvalue()
    sha_a = hashlib.sha256(wide_img.crop((0, 0, 32, 32)).tobytes()).hexdigest()
    sha_b = hashlib.sha256(wide_img.crop((16, 0, 48, 32)).tobytes()).hexdigest()
    partial_reg = {
        "schema_version": 1,
        "atlas": "atlas.png",
        "atlas_sha256": hashlib.sha256(wide_png).hexdigest(),
        "atlas_width": 64,
        "atlas_height": 32,
        "icons": {
            "item:a": {"x": 0, "y": 0, "w": 32, "h": 32, "sha256": sha_a},
            "item:b": {"x": 16, "y": 0, "w": 32, "h": 32, "sha256": sha_b},
        },
    }
    _write_bundle(d, json.dumps(partial_reg).encode("utf-8"), wide_png)
    ov_errs = icon_loader.validate_icon_registry(d)[1]
    assert any("overlap" in e.lower() for e in ov_errs), f"expected overlap error, got {ov_errs}"

    # alias_of: null, dangling alias, chained alias
    for name, icons_patch in (
        ("alias_null", {"item:x": {"x": 0, "y": 0, "w": 32, "h": 32, "sha256": valid_sha, "alias_of": None}}),
        ("alias_dangling", {"item:x": {"x": 0, "y": 0, "w": 32, "h": 32, "sha256": valid_sha, "alias_of": "item:missing"}}),
        (
            "alias_chained",
            {
                "item:wood_log": base_reg["icons"]["item:wood_log"],
                "item:mid": {"x": 0, "y": 0, "w": 32, "h": 32, "sha256": valid_sha, "alias_of": "item:wood_log"},
                "item:end": {"x": 0, "y": 0, "w": 32, "h": 32, "sha256": valid_sha, "alias_of": "item:mid"},
            },
        ),
    ):
        d = tmp_path / name
        _write_bundle(d, json.dumps(dict(base_reg, icons=icons_patch)).encode("utf-8"), png_bytes)
        assert icon_loader.validate_icon_registry(d)[1], f"{name} unexpectedly accepted"

    # tile_size mismatch
    d = tmp_path / "tile_mismatch"
    _write_bundle(d, json.dumps(dict(base_reg, tile_size=16)).encode("utf-8"), png_bytes)
    assert icon_loader.validate_icon_registry(d)[1]

    # Missing required keys
    for missing_key in ("atlas_width", "atlas_height", "atlas_sha256", "icons"):
        d = tmp_path / f"missing_{missing_key}"
        bad = dict(base_reg)
        bad.pop(missing_key)
        _write_bundle(d, json.dumps(bad).encode("utf-8"), png_bytes)
        assert icon_loader.validate_icon_registry(d)[1]


def test_corrupt_png_and_chunk_hardening(tmp_path: Path) -> None:
    def _check_both_validators(png_data: bytes, expected_w: int = 32, expected_h: int = 32, substr: str = "") -> None:
        err_loader = icon_loader._validate_png_chunks(png_data, expected_width=expected_w, expected_height=expected_h)
        err_gen = generate_icons._validate_png_chunks(png_data, expected_width=expected_w, expected_height=expected_h)
        assert err_loader is not None, "icon_loader accepted corrupt PNG"
        assert err_gen is not None, "generate_icons accepted corrupt PNG"
        if substr:
            assert substr in err_loader.lower(), f"unexpected loader err: {err_loader}"
            assert substr in err_gen.lower(), f"unexpected gen err: {err_gen}"

    # Missing IEND
    _check_both_validators(_make_minimal_png(32, 32, include_iend=False))
    # Trailing bytes after IEND
    _check_both_validators(_make_minimal_png(32, 32, trailing_bytes=b"junk"))
    # Duplicate IHDR
    dup_ihdr = struct.pack(">IIBBBBB", 32, 32, 8, 6, 0, 0, 0)
    _check_both_validators(
        _make_minimal_png(32, 32, extra_chunks_after_ihdr=[(b"IHDR", dup_ihdr)]),
        substr="duplicate",
    )
    # Chunk after IEND (rejected by IEND placement / trailing-bytes check before loop continues)
    post_iend = _make_minimal_png(
        32,
        32,
        extra_chunks_after_iend=[(b"tEXt", b"k\x00v"), (b"IEND", b"")],
    )
    _check_both_validators(post_iend, substr="iend")

    # Exact chunk-count cap boundary: IHDR (1) + 253 tEXt + IDAT (1) + IEND (1) = 256 (accept), 257 (reject)
    exact_256 = _make_minimal_png(32, 32, extra_chunks_after_ihdr=[(b"tEXt", b"a\x00b") for _ in range(253)])
    assert icon_loader._validate_png_chunks(exact_256, expected_width=32, expected_height=32) is None
    assert generate_icons._validate_png_chunks(exact_256, expected_width=32, expected_height=32) is None
    ok_256_img, ok_256_err = icon_loader._decode_verified_atlas_png(exact_256, expected_width=32, expected_height=32)
    assert ok_256_img is not None and ok_256_err is None

    exact_257 = _make_minimal_png(32, 32, extra_chunks_after_ihdr=[(b"tEXt", b"a\x00b") for _ in range(254)])
    _check_both_validators(exact_257, substr="chunk count")

    # Disallowed metadata chunks
    for bad_chunk in (b"zTXt", b"iTXt", b"iCCP"):
        _check_both_validators(
            _make_minimal_png(32, 32, extra_chunks_after_ihdr=[(bad_chunk, b"key\x00\x00payload")]),
            substr="disallowed",
        )

    # Oversized tEXt (> 65536)
    _check_both_validators(
        _make_minimal_png(32, 32, extra_chunks_after_ihdr=[(b"tEXt", b"k\x00" + b"x" * 65_540)]),
        substr="text",
    )

    # 10000x10000 decompression bomb with ZERO DecompressionBombWarning
    bomb = _make_minimal_png(10_000, 10_000)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        img, err = icon_loader._decode_verified_atlas_png(bomb, expected_width=10_000, expected_height=10_000)
        assert img is None and err is not None
        assert generate_icons._validate_png_chunks(bomb, expected_width=10_000, expected_height=10_000) is not None
    bomb_warns = [w for w in caught if "DecompressionBomb" in w.category.__name__ or "DecompressionBomb" in str(w.message)]
    assert bomb_warns == []

    # Single-pixel SHA tamper
    tamper_dir = tmp_path / "tamper"
    reg, png_bytes = _make_valid_temp_bundle(tamper_dir)
    with Image.open(io.BytesIO(png_bytes)) as img:
        r, g, b, a = img.getpixel((10, 10))
        img.putpixel((10, 10), ((r + 1) % 256, g, b, a))
        buf = io.BytesIO()
        img.save(buf, format="PNG", compress_level=9)
        tampered_png = buf.getvalue()
    # Even if atlas_sha256 is recomputed, per-tile sha256 catches the 1-pixel tamper
    reg["atlas_sha256"] = hashlib.sha256(tampered_png).hexdigest()
    _write_bundle(tamper_dir, json.dumps(reg).encode("utf-8"), tampered_png)
    assert any("crop sha256 mismatch" in e for e in icon_loader.validate_icon_registry(tamper_dir)[1])


def test_cli_build_and_check_hardening(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    icons_dir = tmp_path / "icons"
    ico_path = tmp_path / "icon.ico"
    sentinel_atlas = b"SENTINEL_ATLAS"
    sentinel_reg = b'{"sentinel": true}'
    icons_dir.mkdir()
    (icons_dir / "atlas.png").write_bytes(sentinel_atlas)
    (icons_dir / "registry.json").write_bytes(sentinel_reg)

    # 1. --build with missing/None app_icon must fail and leave pre-existing files untouched
    fake_all, _app_icon, fake_per_batch = generate_icons._render_all_batches()
    monkeypatch.setattr(
        generate_icons,
        "_render_all_batches",
        lambda: (fake_all, None, fake_per_batch),
    )
    rc = generate_icons.main(["--build", "--icons-dir", str(icons_dir), "--ico-path", str(ico_path)])
    assert rc == 1
    assert (icons_dir / "atlas.png").read_bytes() == sentinel_atlas
    assert (icons_dir / "registry.json").read_bytes() == sentinel_reg
    assert not ico_path.exists()
    capsys.readouterr()

    # 2. --build with '..' in --ico-path must fail and leave pre-existing files untouched
    monkeypatch.undo()
    sub = tmp_path / "sub"
    sub.mkdir()
    traversal_ico = sub / ".." / "escaped.ico"
    rc = generate_icons.main(["--build", "--icons-dir", str(icons_dir), "--ico-path", str(traversal_ico)])
    assert rc == 1
    assert (icons_dir / "atlas.png").read_bytes() == sentinel_atlas
    assert (icons_dir / "registry.json").read_bytes() == sentinel_reg
    assert not (tmp_path / "escaped.ico").exists()
    capsys.readouterr()

    # 3. --build pre-validates all target paths before writing any file (no partial clobber, no traceback)
    reg_dir_case = tmp_path / "reg_is_dir"
    reg_dir_case.mkdir()
    (reg_dir_case / "atlas.png").write_bytes(sentinel_atlas)
    (reg_dir_case / "registry.json").mkdir()
    reg_dir_ico = tmp_path / "reg_dir.ico"
    rc = generate_icons.main(["--build", "--icons-dir", str(reg_dir_case), "--ico-path", str(reg_dir_ico)])
    err_out = capsys.readouterr().err
    assert rc == 1 and "Traceback" not in err_out
    assert (reg_dir_case / "atlas.png").read_bytes() == sentinel_atlas
    assert not reg_dir_ico.exists()
    assert list(reg_dir_case.glob("*.tmp")) == []

    atlas_dir_case = tmp_path / "atlas_is_dir"
    atlas_dir_case.mkdir()
    (atlas_dir_case / "atlas.png").mkdir()
    (atlas_dir_case / "registry.json").write_bytes(sentinel_reg)
    atlas_dir_ico = tmp_path / "atlas_dir.ico"
    rc = generate_icons.main(["--build", "--icons-dir", str(atlas_dir_case), "--ico-path", str(atlas_dir_ico)])
    err_out = capsys.readouterr().err
    assert rc == 1 and "Traceback" not in err_out
    assert (atlas_dir_case / "registry.json").read_bytes() == sentinel_reg
    assert not atlas_dir_ico.exists()
    assert list(atlas_dir_case.glob("*.tmp")) == []

    icons_file = tmp_path / "icons_is_file"
    icons_file.write_bytes(b"NOT_A_DIR")
    icons_file_ico = tmp_path / "icons_file.ico"
    rc = generate_icons.main(["--build", "--icons-dir", str(icons_file), "--ico-path", str(icons_file_ico)])
    err_out = capsys.readouterr().err
    assert rc == 1 and "Traceback" not in err_out
    assert icons_file.read_bytes() == b"NOT_A_DIR"
    assert not icons_file_ico.exists()

    # --preview / --only --preview reject traversal '..' in --preview-dir cleanly
    traversal_preview = sub / ".." / "escaped_previews"
    rc = generate_icons.main(["--preview", "--preview-dir", str(traversal_preview)])
    err_out = capsys.readouterr().err
    assert rc != 0 and "Traceback" not in err_out
    assert not (tmp_path / "escaped_previews").exists()

    rc = generate_icons.main(["--only", "equipment", "--preview", "--preview-dir", str(traversal_preview)])
    err_out = capsys.readouterr().err
    assert rc != 0 and "Traceback" not in err_out
    assert not (tmp_path / "escaped_previews").exists()

    # 4. --check rejects oversized --ico-path (> 4 MiB) cleanly
    big_ico = tmp_path / "big.ico"
    big_ico.write_bytes(b"\x00" * (4 * 1024 * 1024 + 1))
    rc = generate_icons.main(["--check", "--icons-dir", str(ICONS_DIR), "--ico-path", str(big_ico)])
    assert rc == 1
    capsys.readouterr()

    # 5. Real FIFO must fail closed immediately via O_NONBLOCK + fstat S_ISREG (never hangs!)
    if hasattr(os, "mkfifo"):
        fifo_path = tmp_path / "trap.fifo"
        os.mkfifo(fifo_path)

        def _assert_nonblocking_fifo_reject(fn, label: str) -> None:
            outcome: dict[str, BaseException | object] = {}

            def _runner() -> None:
                try:
                    outcome["value"] = fn(fifo_path, 1024)
                except BaseException as exc:  # noqa: BLE001
                    outcome["exc"] = exc

            t = threading.Thread(target=_runner, daemon=True)
            t.start()
            t.join(timeout=2.0)
            assert not t.is_alive(), f"{label} hung on real FIFO"
            assert isinstance(outcome.get("exc"), ValueError), f"{label} expected ValueError on FIFO, got {outcome!r}"

        _assert_nonblocking_fifo_reject(icon_loader._read_bounded_bytes_fp, "icon_loader._read_bounded_bytes_fp")
        _assert_nonblocking_fifo_reject(generate_icons._read_bounded_bytes, "generate_icons._read_bounded_bytes")

    # 6. Direct symlink passed to bounded readers must fail closed via O_NOFOLLOW
    sym_target = tmp_path / "target.bin"
    sym_target.write_bytes(b"SECRET_TARGET_BYTES")
    sym_path = tmp_path / "link.bin"
    sym_path.symlink_to(sym_target)
    with pytest.raises(ValueError, match="Symlink"):
        icon_loader._read_bounded_bytes_fp(sym_path, 1024)
    with pytest.raises(ValueError, match="Symlink"):
        generate_icons._read_bounded_bytes(sym_path, 1024)

    # 7. PermissionError propagates from direct bounded readers, while validate_icon_registry fails closed
    perm_dir = tmp_path / "perm_bundle"
    _make_valid_temp_bundle(perm_dir)
    real_open = os.open

    def _deny_open(p, flags, *args, **kwargs):
        if Path(p) == perm_dir / "registry.json":
            raise PermissionError(13, "Permission denied", str(p))
        return real_open(p, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", _deny_open)
    with pytest.raises(PermissionError):
        icon_loader._read_bounded_bytes_fp(perm_dir / "registry.json", 1024 * 1024)
    with pytest.raises(PermissionError):
        generate_icons._read_bounded_bytes(perm_dir / "registry.json", 1024 * 1024)
    assert icon_loader.validate_icon_registry(perm_dir)[1]
    assert generate_icons.validate_atlas_bundle(perm_dir, manifest.get_expected_icon_ids(), manifest.get_alias_map())


def test_loader_api_safety_cache_and_copy_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Returned image copy isolation
    img1 = icon_loader.get_icon_image("item:wood_log")
    assert img1 is not None
    orig_px = img1.getpixel((16, 16))
    img1.putpixel((16, 16), (255, 0, 255, 255))
    img2 = icon_loader.get_icon_image("item:wood_log")
    assert img2 is not None and img2.getpixel((16, 16)) == orig_px

    # ursina=None fails closed cleanly
    monkeypatch.setitem(sys.modules, "ursina", None)
    assert icon_loader.get_icon_texture("item:wood_log") is None
    monkeypatch.delitem(sys.modules, "ursina", raising=False)

    # OddColor / OddTex safety
    class _RaisingTex:
        def __init__(self, _img):
            raise RuntimeError("boom")

    class _ReadOnlyFilteringTex:
        def __init__(self, src):
            self.src = src

        @property
        def filtering(self):
            return "locked"

        @filtering.setter
        def filtering(self, _val):
            raise AttributeError("read-only")

    class _OddColorNS:
        @property
        def white(self):
            return None

        @property
        def clear(self):
            return None

    node = types.SimpleNamespace(texture=None, color=None)
    assert icon_loader.get_icon_texture("item:wood_log", texture_cls=_RaisingTex) is None
    tex_ro = icon_loader.get_icon_texture("item:wood_log", texture_cls=_ReadOnlyFilteringTex)
    assert isinstance(tex_ro, _ReadOnlyFilteringTex)
    assert icon_loader.apply_icon_to_entity(node, "item:wood_log", texture_cls=_ReadOnlyFilteringTex, color_ns=_OddColorNS()) is True
    assert node.texture is tex_ro and node.color == (1.0, 1.0, 1.0, 1.0)
    assert icon_loader.apply_icon_to_entity(node, None, texture_cls=_ReadOnlyFilteringTex, color_ns=_OddColorNS()) is False
    assert node.texture is None and node.color == (0.0, 0.0, 0.0, 0.0)

    # Weakref identity safety (even if id() is reused after GC/drop)
    icon_loader.reset_icon_loader_cache()

    class _TexA:
        def __init__(self, src):
            self.src = src
            self.filtering = "init"

    class _TexB:
        def __init__(self, src):
            self.src = src
            self.filtering = "init"

    t_a = icon_loader.get_icon_texture("item:wood_log", texture_cls=_TexA)
    t_b = icon_loader.get_icon_texture("item:wood_log", texture_cls=_TexB)
    assert isinstance(t_a, _TexA) and isinstance(t_b, _TexB) and t_a is not t_b
    assert t_a.filtering is None and t_b.filtering is None

    # Deterministic id()-reuse check: stale entry with dead weakref token under same key is bypassed
    import gc
    import weakref

    class _EphemeralTex:
        def __init__(self, src):
            self.src = src
            self.filtering = None

    stale_cls = type("_StaleTex", (), {"__init__": lambda self, src: setattr(self, "src", src)})
    stale_tok = (True, weakref.ref(stale_cls))
    del stale_cls
    gc.collect()
    assert stale_tok[1]() is None
    cache_key = ICONS_DIR.resolve()
    p3d_cls = None
    try:
        from panda3d.core import Texture as p3d_cls  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        p3d_cls = None
    colliding_key = (cache_key, "item:wood_log", id(_EphemeralTex), id(p3d_cls))
    sentinel_stale_tex = object()
    icon_loader._TEXTURE_CACHE[colliding_key] = (
        sentinel_stale_tex,
        stale_tok,
        icon_loader._identity_token(p3d_cls),
    )
    fresh_tex = icon_loader.get_icon_texture("item:wood_log", texture_cls=_EphemeralTex)
    assert isinstance(fresh_tex, _EphemeralTex) and fresh_tex is not sentinel_stale_tex

    # Cache eviction coherence across 3x473 distinct classes (cap == 1024)
    icon_loader.reset_icon_loader_cache()
    assert icon_loader._MAX_TEXTURE_CACHE == 1024
    all_ids = manifest.get_expected_icon_ids()
    assert len(all_ids) == 473

    class _TexC:
        def __init__(self, src):
            self.src = src
            self.filtering = None

    c_created: dict[str, object] = {}
    for cls in (_TexA, _TexB, _TexC):
        for iid in all_ids:
            tex = icon_loader.get_icon_texture(iid, texture_cls=cls)
            assert isinstance(tex, cls)
            assert len(icon_loader._TEXTURE_CACHE) <= 1024
            if cls is _TexC:
                c_created[iid] = tex

    # All 473 entries for the latest active class (_TexC) stay cached and return identical instances
    for iid in all_ids:
        t = icon_loader.get_icon_texture(iid, texture_cls=_TexC)
        assert t is c_created[iid]

    # 1025-icon registry rejected cleanly
    big_dir = tmp_path / "too_many_icons"
    big_icons = {f"item:i{i}": {"x": 0, "y": 0, "w": 32, "h": 32, "sha256": "0" * 64} for i in range(1025)}
    _write_bundle(
        big_dir,
        json.dumps({"schema_version": 1, "atlas_width": 32, "atlas_height": 32, "icons": big_icons}).encode("utf-8"),
    )
    assert any("1025" in e for e in icon_loader.validate_icon_registry(big_dir)[1])


# ---------------------------------------------------------------------------
# 5. Headless HUD smoke across all 8 UI/HUD screens + graceful fallback
# ---------------------------------------------------------------------------


def _count_descendant_textures(root, tex_cls) -> list:
    found = []
    if isinstance(getattr(root, "texture", None), tex_cls):
        found.append(root.texture)
    for ch in root.iter_descendants():
        tex = getattr(ch, "texture", None)
        if isinstance(tex, tex_cls):
            found.append(tex)
    return found


def test_headless_hud_smoke_all_8_screens_and_dirty_check() -> None:
    with _render_fakes.load_with_render_stubs(["voxel_frontier.render.hud"]) as (loaded, _env):
        hud_mod = loaded["voxel_frontier.render.hud"]
        orig_tex_cls = hud_mod.Texture
        tex_allocs = 0

        class _CountingTexture(orig_tex_cls):
            def __init__(self, source):
                nonlocal tex_allocs
                tex_allocs += 1
                super().__init__(source)

        hud_mod.Texture = _CountingTexture
        icon_loader.reset_icon_loader_cache()

        sim = _make_sim()
        _clear_inventory(sim)
        hud = _make_hud(hud_mod)
        init_allocs = tex_allocs
        assert init_allocs >= 400

        # Screen 1 & 2 & 3: Play HUD empty steady-state zero alloc / zero writes
        hud.update_hud(sim, 0.016)
        hud.update_hud(sim, 0.016)
        allocs_before_idle = tex_allocs
        writes: list[str] = []
        direct_writes: list[tuple[str, str]] = []
        record_direct = False

        base_entity_cls = hud_mod.Entity
        had_setattr = "__setattr__" in base_entity_cls.__dict__
        prev_setattr = base_entity_cls.__dict__.get("__setattr__")

        def _spy_setattr(obj, name, value):
            if record_direct and name in ("texture", "text"):
                direct_writes.append((type(obj).__name__, name))
            if had_setattr and prev_setattr is not None:
                prev_setattr(obj, name, value)
            else:
                object.__setattr__(obj, name, value)

        orig_set_tex = icon_loader.set_texture_if_changed

        def _spy_set_tex(node, tex):
            if node is not None and getattr(node, "texture", None) is not tex:
                writes.append("texture")
            orig_set_tex(node, tex)

        orig_loader_set_color = icon_loader._set_color_if_changed

        def _spy_loader_set_color(node, col):
            if node is not None and getattr(node, "color", None) is not col:
                writes.append("color")
            orig_loader_set_color(node, col)

        orig_set_text = hud_mod._set_text_if_changed

        def _spy_set_text(node, text):
            if node is not None and getattr(node, "text", None) != text:
                writes.append("text")
            orig_set_text(node, text)

        assert not hasattr(hud_mod, "set_texture_if_changed")
        icon_loader.set_texture_if_changed = _spy_set_tex
        icon_loader._set_color_if_changed = _spy_loader_set_color
        hud_mod._set_text_if_changed = _spy_set_text
        base_entity_cls.__setattr__ = _spy_setattr
        try:
            record_direct = True
            for _ in range(10):
                hud.update_hud(sim, 0.016)
            record_direct = False
            assert tex_allocs == allocs_before_idle
            assert writes == []
            assert direct_writes == []

            # Populate hotbar, skills, and all 9 statuses + 1 unknown status (verify spy fires on transition!)
            sample_items = list(catalog.ITEMS.keys())[:9]
            for idx, iid in enumerate(sample_items):
                sim.inventory.hotbar[idx] = ItemStack(iid, 3)
            sample_skills = list(catalog.SKILLS.keys())[:4]
            for idx, sid in enumerate(sample_skills):
                sim.player.equipped_skills[idx] = sid
            all_status_names = [str(getattr(st, "value", st)) for st in catalog.STATUS_EFFECTS]
            sim.player.status_effects = {
                st_name: {"remaining": 10.0, "power": 25.0, "stacks": 2}
                for st_name in all_status_names
            }
            sim.player.status_effects["unknown_future_status"] = {"remaining": 5.0, "power": 1.0, "stacks": 1}

            writes.clear()
            direct_writes.clear()
            record_direct = True
            hud.update_hud(sim, 0.016)
            record_direct = False
            assert "texture" in writes
            assert "color" in writes
            assert "text" in writes
            assert any(attr == "texture" for _cls, attr in direct_writes)
            assert any(attr == "text" for _cls, attr in direct_writes)

            hud.update_hud(sim, 0.016)
            # Check unknown status was skipped (exact 9 real statuses occupy the 9-slot pool)
            assert len(hud._status_icons) == 9
            assert all(isinstance(ico.texture, _CountingTexture) and ico.texture.filtering is None for ico in hud._status_icons)
            assert all(ico.enabled for ico in hud._status_icons)
            # Test unknown status alone leaves all 9 icon slots disabled
            sim.player.status_effects = {"unknown_future_status": {"remaining": 5.0, "power": 1.0, "stacks": 1}}
            hud.update_hud(sim, 0.016)
            assert all(not ico.enabled for ico in hud._status_icons)

            # Re-populate for steady-state populated idle check
            sim.player.status_effects = {
                st_name: {"remaining": 10.0, "power": 25.0, "stacks": 2}
                for st_name in all_status_names
            }
            hud.update_hud(sim, 0.016)
            writes.clear()
            direct_writes.clear()
            allocs_pop = tex_allocs
            record_direct = True
            for _ in range(10):
                hud.update_hud(sim, 0.016)
            record_direct = False
            assert tex_allocs == allocs_pop
            assert writes == []
            assert direct_writes == []

            # Verify hotbar + skill + phase textures all resolved with filtering=None
            for sw in hud._hotbar_swatches:
                assert isinstance(sw.texture, _CountingTexture)
                assert sw.texture.filtering is None
            for sk_ico in hud._skill_icons:
                if sk_ico.enabled:
                    assert isinstance(sk_ico.texture, _CountingTexture)
                    assert sk_ico.texture.filtering is None
            assert isinstance(hud._phase_icon.texture, _CountingTexture)
            assert hud._phase_icon.texture.filtering is None
        finally:
            icon_loader.set_texture_if_changed = orig_set_tex
            icon_loader._set_color_if_changed = orig_loader_set_color
            hud_mod._set_text_if_changed = orig_set_text
            if had_setattr:
                base_entity_cls.__setattr__ = prev_setattr
            else:
                delattr(base_entity_cls, "__setattr__")
            assert not hasattr(hud_mod, "set_texture_if_changed")

        # Screen 4: Inventory & Crafting (empty equip slots show silhouettes!)
        hud.show_inventory(sim)
        inv_textures = _count_descendant_textures(hud.modal_root, _CountingTexture)
        assert len(inv_textures) >= 20
        assert all(t.filtering is None for t in inv_textures)
        slot_tex_ids = {
            id(icon_loader.get_icon_texture(f"slot:{slot_k}", texture_cls=_CountingTexture))
            for slot_k in EQUIP_SLOTS
        }
        found_tex_ids = {id(t) for t in inv_textures}
        assert slot_tex_ids.issubset(found_tex_ids)

        # Recipe header formatting invariant across live RECIPES
        assert len(catalog.RECIPES) == 298
        for rec in catalog.RECIPES:
            out_name = catalog.tr(catalog.ITEMS[rec.output_item].name_key)
            st_tag = f"[{catalog.tr('struct.' + rec.station)}]" if rec.station else ""
            for have_qty in (0, 99, 999):
                ings = [(catalog.tr(catalog.ITEMS[iid].name_key), have_qty, qty) for iid, qty in rec.ingredients]
                header = hud_mod._format_recipe_header(out_name, rec.output_qty, st_tag, ings)
                assert "×" in header and "(" in header and ")" in header
                if st_tag:
                    assert st_tag in header

        # Screen 5: Storage modal (populated real chest + backpack + hotbar)
        sim.structures[(0, 0, 0)] = StructureInstance(struct_id="chest_1", structure_type="chest", x=0, y=0, z=0)
        sim.active_chest_id = "chest_1"
        chest_items = list(catalog.ITEMS.keys())[9:15]
        bp_items = list(catalog.ITEMS.keys())[15:21]
        sim.chests["chest_1"] = [ItemStack(iid, 2) for iid in chest_items] + [None] * (36 - len(chest_items))
        for idx, iid in enumerate(bp_items):
            sim.inventory.backpack[idx] = ItemStack(iid, 4)
        hud.show_storage(sim)
        storage_textures = _count_descendant_textures(hud.modal_root, _CountingTexture)
        assert len(storage_textures) >= len(chest_items) + len(bp_items) + len(sample_items)
        assert all(t.filtering is None for t in storage_textures)
        expected_storage_tex_ids = {
            id(icon_loader.get_icon_texture(f"item:{iid}", texture_cls=_CountingTexture))
            for iid in (*chest_items, *bp_items, *sample_items)
        }
        assert expected_storage_tex_ids.issubset({id(t) for t in storage_textures})

        # Screen 6: Shop modal
        hud.show_shop(sim)
        shop_textures = _count_descendant_textures(hud.modal_root, _CountingTexture)
        assert len(shop_textures) >= 4
        assert all(t.filtering is None for t in shop_textures)

        # Screen 7: Skill Loadout modal
        hud.show_skills(sim)
        sk_textures = _count_descendant_textures(hud.modal_root, _CountingTexture)
        assert len(sk_textures) >= 5
        assert all(t.filtering is None for t in sk_textures)

        # Screen 8: Tier 2 Milestones + Pause modal
        hud.toggle_milestones(sim)
        ms_textures = _count_descendant_textures(hud.modal_root, _CountingTexture)
        assert len(ms_textures) >= len(catalog.MILESTONES)
        assert all(t.filtering is None for t in ms_textures)

        hud.show_paused()
        pause_textures = _count_descendant_textures(hud.modal_root, _CountingTexture)
        assert len(pause_textures) >= 3
        assert all(t.filtering is None for t in pause_textures)


def test_hud_graceful_fallback_when_icons_missing_or_corrupt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing_dir = tmp_path / "does_not_exist"
    corrupt_dir = tmp_path / "corrupt"
    corrupt_dir.mkdir()
    (corrupt_dir / "registry.json").write_text("{invalid json", encoding="utf-8")
    (corrupt_dir / "atlas.png").write_bytes(b"not a png")
    first_item = next(iter(catalog.ITEMS))
    expected_hex = catalog.ITEMS[first_item].color_hex

    for bad_dir in (missing_dir, corrupt_dir):
        icon_loader.reset_icon_loader_cache()
        monkeypatch.setattr(icon_loader, "DEFAULT_ICONS_DIR", bad_dir)
        with _render_fakes.load_with_render_stubs(["voxel_frontier.render.hud"]) as (loaded, _env):
            hud_mod = loaded["voxel_frontier.render.hud"]
            sim = _make_sim()
            _clear_inventory(sim)
            sim.inventory.hotbar[0] = ItemStack(first_item, 5)
            sim.inventory.backpack[0] = ItemStack(first_item, 3)
            sim.structures[(0, 0, 0)] = StructureInstance(struct_id="chest_1", structure_type="chest", x=0, y=0, z=0)
            sim.active_chest_id = "chest_1"
            sim.chests["chest_1"] = [ItemStack(first_item, 2)] + [None] * 35

            hud = _make_hud(hud_mod)
            hud.update_hud(sim, 0.016)
            sw = hud._hotbar_swatches[0]
            assert sw.texture is None
            assert sw.color == hud_mod.color.hex(expected_hex)

            hud.show_inventory(sim)
            hud.show_storage(sim)
            assert _count_descendant_textures(hud.modal_root, hud_mod.Texture) == []
            expected_slot_bg = hud_mod.hex_color(expected_hex, 0.35)
            fallback_buttons = [
                ch for ch in hud.modal_root.iter_descendants()
                if isinstance(ch, hud_mod.Button) and getattr(ch, "color", None) == expected_slot_bg
            ]
            assert len(fallback_buttons) >= 3

            hud.show_shop(sim)
            hud.show_skills(sim)
            hud.toggle_milestones(sim)
            hud.show_paused()


# ---------------------------------------------------------------------------
# 6. Packaging, AST, and hygiene contracts
# ---------------------------------------------------------------------------


def test_packaging_and_ast_contracts() -> None:
    spec_text = SPEC_PATH.read_text(encoding="utf-8")
    assert "voxel_frontier/data/icons" in spec_text
    assert 'ICON_PATH = ROOT / "packaging" / "icon.ico"' in spec_text
    assert "icon=str(ICON_PATH) if ICON_PATH.is_file() else None" in spec_text

    pyproject = tomllib.loads(PYPROJECT_PATH.read_text(encoding="utf-8"))
    patterns = pyproject["tool"]["setuptools"]["package-data"]["voxel_frontier"]
    pkg_root = REPO_ROOT / "src" / "voxel_frontier"
    icon_files = [p for p in ICONS_DIR.iterdir() if p.is_file()]
    assert len(icon_files) >= 2
    for fp in icon_files:
        rel = fp.relative_to(pkg_root).as_posix()
        assert any(fnmatch.fnmatch(rel, pat) for pat in patterns), f"{rel} not covered by package-data {patterns}"

    # Pure-Python AST checks: zero numpy, banned calls/imports, and engine import constraints
    strict_zero_engine_files = [GENERATE_ICONS_PATH] + sorted(ICON_ART_DIR.glob("*.py"))
    for py_file in [ICON_LOADER_PATH] + strict_zero_engine_files:
        src = py_file.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(py_file))
        allow_lazy_engine = py_file == ICON_LOADER_PATH

        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in _ENGINE_IMPORT_ROOTS, f"top-level engine import {root} in {py_file}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                assert root not in _ENGINE_IMPORT_ROOTS, f"top-level engine import {root} in {py_file}"

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in _BANNED_IMPORT_ROOTS, f"banned import {root} in {py_file}"
                    if not allow_lazy_engine:
                        assert root not in _ENGINE_IMPORT_ROOTS, f"engine import {root} in {py_file}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                assert root not in _BANNED_IMPORT_ROOTS, f"banned import {root} in {py_file}"
                if not allow_lazy_engine:
                    assert root not in _ENGINE_IMPORT_ROOTS, f"engine import {root} in {py_file}"
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in _BANNED_CALL_NAMES:
                    raise AssertionError(f"banned call {node.func.id} in {py_file}")
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        raise AssertionError(f"shell=True forbidden in {py_file}")

    # Zero bracketed version-tag notes in icon_loader.py, generate_icons.py, and this test file
    for clean_file in (ICON_LOADER_PATH, GENERATE_ICONS_PATH, Path(__file__)):
        text = clean_file.read_text(encoding="utf-8")
        assert _VERSION_TAG_RE.search(text) is None, f"found forbidden version tag in {clean_file}"

    # ko.json key count preserved
    ko = json.loads(KO_JSON_PATH.read_text(encoding="utf-8"))
    assert len(ko) == 1282
