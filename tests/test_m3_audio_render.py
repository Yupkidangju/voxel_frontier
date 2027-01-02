"""Milestone M3 단위·스텁 테스트: 절차적 오디오, 아틀라스 캐시, 월드/엔티티 3D 렌더러."""

from __future__ import annotations

import ast
from contextlib import contextmanager
import os
from pathlib import Path
import struct
import sys
import types
from unittest.mock import patch
import wave
import zlib

from PIL import Image
import pytest

from voxel_frontier.audio import synth
from voxel_frontier.core.events import EventKind, make_event
from voxel_frontier.core.types import BlockId, ItemStack, StructureInstance, Vec3
from voxel_frontier.data.catalog import BLOCKS, ITEMS, STRUCTURES
from voxel_frontier.game.entities import CropState, GravestoneEntity, MonsterEntity, VehicleEntity
from voxel_frontier.game.save_store import SaveStore
from voxel_frontier.game.simulation import STATION_RADIUS, SimulationEngine
from voxel_frontier.render import atlas


EXPECTED_AMBIENT = {
    "ambient_meadow",
    "ambient_forest",
    "ambient_mountain",
    "ambient_crystal",
    "ambient_night",
    "ambient_boss",
}

EXPECTED_SFX = {
    "swing", "hit", "mine", "place", "pickup", "dash", "skill", "levelup",
    "hurt", "turret_shot", "ui_click", "raid_horn",
    "eat", "dead", "error", "boss_roar", "victory", "craft", "upgrade",
    "waypoint", "fishing_bite", "harvest", "milestone",
    "boss_slam", "crit_hit",
}

ALL_EXPECTED_TRACKS = EXPECTED_AMBIENT | EXPECTED_SFX
REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src" / "voxel_frontier"


# ---------------- 경량 테스트 스텁 (엔진 미설치/헤드리스 환경용) ----------------


class _FakeColor:
    def __init__(self, r: float, g: float, b: float, a: float = 1.0) -> None:
        self.r = float(r)
        self.g = float(g)
        self.b = float(b)
        self.a = float(a)

    def __iter__(self):
        return iter((self.r, self.g, self.b, self.a))

    def rgb_tuple(self) -> tuple[float, float, float]:
        return (round(self.r, 4), round(self.g, 4), round(self.b, 4))


class _FakeColorNS:
    white = _FakeColor(1.0, 1.0, 1.0, 1.0)
    black = _FakeColor(0.0, 0.0, 0.0, 1.0)
    red = _FakeColor(1.0, 0.0, 0.0, 1.0)
    green = _FakeColor(0.0, 1.0, 0.0, 1.0)
    blue = _FakeColor(0.0, 0.0, 1.0, 1.0)

    @staticmethod
    def rgba(r: float, g: float, b: float, a: float = 1.0) -> _FakeColor:
        return _FakeColor(r, g, b, a)

    @staticmethod
    def rgb32(r: int, g: int, b: int) -> _FakeColor:
        return _FakeColor(r / 255.0, g / 255.0, b / 255.0, 1.0)

    @staticmethod
    def rgba32(r: int, g: int, b: int, a: int = 255) -> _FakeColor:
        return _FakeColor(r / 255.0, g / 255.0, b / 255.0, a / 255.0)

    @staticmethod
    def hex(value: str) -> _FakeColor:
        h = value.lstrip("#")
        return _FakeColor(int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0, 1.0)


class _FakeVec3:
    def __init__(self, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> None:
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)

    def __add__(self, other):
        return _FakeVec3(self.x + other.x, self.y + other.y, self.z + other.z)

    def __iadd__(self, other):
        self.x += other.x
        self.y += other.y
        self.z += other.z
        return self


def _to_vec3(val) -> _FakeVec3:
    if val is None:
        return _FakeVec3()
    if isinstance(val, _FakeVec3):
        return _FakeVec3(val.x, val.y, val.z)
    if isinstance(val, (int, float)):
        return _FakeVec3(val, val, val)
    if len(val) == 2:
        return _FakeVec3(val[0], val[1], 1.0)
    return _FakeVec3(val[0], val[1], val[2])


class _FakeEntity:
    def __init__(self, **kwargs) -> None:
        self.parent = kwargs.get("parent")
        self.children: list[_FakeEntity] = []
        self.model = kwargs.get("model")
        self.texture = kwargs.get("texture")
        self.color = kwargs.get("color", _FakeColor(1.0, 1.0, 1.0, 1.0))
        self.enabled = bool(kwargs.get("enabled", True))
        self.visible = bool(kwargs.get("visible", True))
        self.unlit = bool(kwargs.get("unlit", False))
        self.rotation_x = float(kwargs.get("rotation_x", 0.0))
        self.rotation_y = float(kwargs.get("rotation_y", 0.0))
        self.rotation_z = float(kwargs.get("rotation_z", 0.0))
        self.destroyed = False
        self.transparent = False
        self.look_target = None
        self._pos = _to_vec3(kwargs.get("position"))
        self._scale = _to_vec3(kwargs.get("scale", (1.0, 1.0, 1.0)))
        if self.parent is not None and hasattr(self.parent, "children"):
            self.parent.children.append(self)

    @property
    def position(self) -> _FakeVec3:
        return self._pos

    @position.setter
    def position(self, val) -> None:
        self._pos = _to_vec3(val)

    @property
    def x(self) -> float:
        return self._pos.x

    @property
    def y(self) -> float:
        return self._pos.y

    @y.setter
    def y(self, val: float) -> None:
        self._pos.y = float(val)

    @property
    def z(self) -> float:
        return self._pos.z

    @property
    def scale(self) -> _FakeVec3:
        return self._scale

    @scale.setter
    def scale(self, val) -> None:
        self._scale = _to_vec3(val)

    @property
    def scale_x(self) -> float:
        return self._scale.x

    @scale_x.setter
    def scale_x(self, val: float) -> None:
        self._scale.x = float(val)

    def setTransparency(self, flag) -> None:  # noqa: N802
        self.transparent = bool(flag)

    def look_at(self, target) -> None:
        self.look_target = target

    def iter_descendants(self) -> list[_FakeEntity]:
        out: list[_FakeEntity] = []
        for ch in self.children:
            out.append(ch)
            out.extend(ch.iter_descendants())
        return out


class _FakeText(_FakeEntity):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.text = kwargs.get("text", "")


class _FakeTexture:
    def __init__(self, source) -> None:
        self.source = source
        self.filtering = "default"


class _FakeSound:
    READY = 1
    PLAYING = 2

    def __init__(self, path: str) -> None:
        self.path = path
        self.volume = 1.0
        self.loop = False
        self.play_count = 0
        self.stop_count = 0
        self.played_volumes: list[float] = []
        self._status = self.READY

    def setLoop(self, flag: bool) -> None:  # noqa: N802
        self.loop = bool(flag)

    def setVolume(self, vol: float) -> None:  # noqa: N802
        self.volume = float(vol)

    def play(self) -> None:
        self.play_count += 1
        self.played_volumes.append(self.volume)
        self._status = self.PLAYING

    def stop(self) -> None:
        self.stop_count += 1
        self._status = self.READY

    def status(self) -> int:
        return self._status


class _FakeLoader:
    def __init__(self, fail_stems: set[str] | None = None) -> None:
        self.sounds: dict[str, _FakeSound] = {}
        self.load_calls: list[object] = []
        self.fail_stems = fail_stems or set()

    def loadSfx(self, p3d_path):  # noqa: N802
        self.load_calls.append(p3d_path)
        stem = Path(str(p3d_path)).stem
        if stem in self.fail_stems:
            raise RuntimeError(f"load failed: {stem}")
        snd = _FakeSound(str(p3d_path))
        self.sounds[stem] = snd
        return snd


@contextmanager
def _load_m3_modules(mod_names: list[str], with_texture_pool: bool = False):
    """금지 내장함수 없이 importlib 로 M3 렌더·오디오 모듈을 격리 로드한다."""
    import importlib

    managed = [
        "ursina", "panda3d", "panda3d.core",
        "voxel_frontier.render.audio_player",
        "voxel_frontier.render.world_renderer",
        "voxel_frontier.render.entity_renderer",
    ]
    saved = {k: sys.modules.get(k) for k in managed}
    render_pkg = sys.modules.get("voxel_frontier.render")
    attr_names = ("audio_player", "world_renderer", "entity_renderer")
    saved_has = {a: (render_pkg is not None and a in render_pkg.__dict__) for a in attr_names}
    saved_vals = {a: render_pkg.__dict__.get(a) for a in attr_names} if render_pkg is not None else {}

    filename_calls: list[str] = []
    pool_calls: list[object] = []

    class _FakeFilename:
        def __init__(self, raw: str) -> None:
            self.raw = raw

        def __str__(self) -> str:
            return self.raw

        @classmethod
        def fromOsSpecific(cls, path: str):  # noqa: N802
            filename_calls.append(path)
            return cls(path)

    class _FakeScene:
        fog_density = 0.0
        fog_color = _FakeColor(0.0, 0.0, 0.0, 1.0)

    class _FakeWindow:
        color = _FakeColor(0.0, 0.0, 0.0, 1.0)

    fake_scene = _FakeScene()
    fake_window = _FakeWindow()

    ursina_mod = types.ModuleType("ursina")
    ursina_mod.AmbientLight = _FakeEntity
    ursina_mod.DirectionalLight = _FakeEntity
    ursina_mod.Entity = _FakeEntity
    ursina_mod.Mesh = lambda **kw: kw
    ursina_mod.PointLight = _FakeEntity
    ursina_mod.Text = _FakeText
    ursina_mod.Texture = _FakeTexture
    ursina_mod.Vec3 = _FakeVec3
    ursina_mod.color = _FakeColorNS
    ursina_mod.destroy = lambda ent: setattr(ent, "destroyed", True)
    ursina_mod.scene = fake_scene
    ursina_mod.window = fake_window

    p3d_mod = types.ModuleType("panda3d")
    p3d_core = types.ModuleType("panda3d.core")
    p3d_core.Filename = _FakeFilename
    if with_texture_pool:
        class _FakeTexturePool:
            @classmethod
            def loadTexture(cls, fn):  # noqa: N802
                pool_calls.append(fn)
                return ("panda_tex", str(fn))

        p3d_core.TexturePool = _FakeTexturePool
    p3d_mod.core = p3d_core

    env = types.SimpleNamespace(
        scene=fake_scene,
        window=fake_window,
        filename_calls=filename_calls,
        pool_calls=pool_calls,
    )
    try:
        sys.modules["ursina"] = ursina_mod
        sys.modules["panda3d"] = p3d_mod
        sys.modules["panda3d.core"] = p3d_core
        for m in mod_names:
            sys.modules.pop(m, None)
        loaded = {m: importlib.import_module(m) for m in mod_names}
        yield loaded, env
    finally:
        for k, prev in saved.items():
            if prev is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = prev
        if render_pkg is not None:
            for a in attr_names:
                if saved_has[a]:
                    setattr(render_pkg, a, saved_vals[a])
                elif a in render_pkg.__dict__:
                    delattr(render_pkg, a)


def _make_sim(tmp_path: Path) -> SimulationEngine:
    store = SaveStore(tmp_path / "saves")
    meta = store.create_world("테스트 월드", seed=4242)
    return SimulationEngine(meta)


# ---------------- 1. synth.py 테스트 ----------------


def test_synth_generates_29_valid_non_clipping_seamless_wavs(tmp_path: Path) -> None:
    """31종 WAV 가 모두 16-bit 모노 22050Hz 유효 포맷이며 클리핑 및 팝이 없어야 한다."""
    hangul_dir = tmp_path / "한글_오디오_캐시"
    paths = synth.ensure_audio_assets(hangul_dir)
    assert set(paths.keys()) == ALL_EXPECTED_TRACKS
    assert len(paths) == 31

    for name, wav_path in paths.items():
        assert wav_path.is_file(), f"누락된 WAV: {name}"
        with wave.open(str(wav_path), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() == synth.SAMPLE_RATE
            nframes = wf.getnframes()
            assert nframes > 100
            raw = wf.readframes(nframes)
            assert len(raw) == nframes * 2
        samples = struct.unpack(f"<{nframes}h", raw)
        peak = max(abs(s) for s in samples)
        assert 100 < peak < 32767, f"{name} 피크 비정상: {peak}"
        if name.startswith("ambient_"):
            seam_delta = abs(samples[0] - samples[-1]) / 32767.0
            assert seam_delta < 0.06, f"{name} 루프 경계 불연속: {seam_delta:.4f}"


def test_synth_regenerates_corrupt_truncated_and_version_stale_cache(tmp_path: Path) -> None:
    """손상/잘린 WAV 및 버전 마커 불일치 시 원자적으로 재생성하고 유효 캐시는 재사용한다."""
    cache_dir = tmp_path / "audio_cache"
    paths = synth.ensure_audio_assets(cache_dir)
    hit_path = paths["hit"]
    mtime_valid = hit_path.stat().st_mtime_ns

    # 유효 캐시 재사용 확인
    synth.ensure_audio_assets(cache_dir)
    assert hit_path.stat().st_mtime_ns == mtime_valid

    # 단일 파일 손상 시 해당 파일만 복구
    hit_path.write_bytes(b"NOT_A_WAV")
    paths2 = synth.ensure_audio_assets(cache_dir)
    assert synth._is_valid_wav(paths2["hit"])

    # 초단문/잘린 WAV 복구
    with wave.open(str(paths2["eat"]), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(synth.SAMPLE_RATE)
        wf.writeframes(b"\x00\x00" * 10)
    assert not synth._is_valid_wav(paths2["eat"])
    synth.ensure_audio_assets(cache_dir)
    assert synth._is_valid_wav(paths2["eat"])

    # 버전 마커 불일치 시 전체 재생성
    marker = cache_dir / synth._VERSION_MARKER
    marker.write_text("1\n", encoding="utf-8")
    os.utime(hit_path, ns=(mtime_valid - 10_000_000_000, mtime_valid - 10_000_000_000))
    old_ns = hit_path.stat().st_mtime_ns
    synth.ensure_audio_assets(cache_dir)
    assert hit_path.stat().st_mtime_ns > old_ns
    assert marker.read_text(encoding="utf-8").strip() == str(synth.SYNTH_VERSION)

    # 손상된 비-UTF-8 버전 마커 바이트도 예외 없이 재생성 복구
    marker.write_bytes(b"\xff\xfe\x00\x80")
    assert synth._read_version_marker(marker) is None
    os.utime(hit_path, ns=(mtime_valid - 10_000_000_000, mtime_valid - 10_000_000_000))
    old_ns2 = hit_path.stat().st_mtime_ns
    synth.ensure_audio_assets(cache_dir)
    assert hit_path.stat().st_mtime_ns > old_ns2
    assert marker.read_text(encoding="utf-8").strip() == str(synth.SYNTH_VERSION)

    # fmt 청크 크기 바이트 손상 시 wave.py RuntimeError 포착 후 재생성
    for byte_idx in (16, 17):
        corrupt_wav = bytearray(hit_path.read_bytes())
        corrupt_wav[byte_idx] ^= 0xFF
        hit_path.write_bytes(bytes(corrupt_wav))
        assert not synth._is_valid_wav(hit_path)
        synth.ensure_audio_assets(cache_dir)
        assert synth._is_valid_wav(hit_path)


def test_synth_ast_isolation_and_security() -> None:
    """synth.py 는 엔진 import 및 동적 실행/직렬화 API 를 포함하지 않는다."""
    src = (SRC_ROOT / "audio" / "synth.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in {"ursina", "panda3d", "direct"}
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in {"ursina", "panda3d", "direct"}
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"__import__", "exec", "eval"}
        elif isinstance(node, ast.Name):
            assert node.id not in {"pickle", "marshal", "shelve"}


# ---------------- 2. AudioPlayer 테스트 ----------------


def test_audio_player_multi_ambient_channels_mute_and_safety(tmp_path: Path) -> None:
    """한글 경로, 6종 루프, 즉시 전환, 동일 트랙 무시, 볼륨 클램프, 음소거, 결함 로더를 검증한다."""
    hangul_dir = tmp_path / "한글_사운드"
    hangul_dir.mkdir()
    wavs = {}
    for name in ("hit", "broken_track") + tuple(sorted(EXPECTED_AMBIENT)):
        p = hangul_dir / f"{name}.wav"
        p.write_bytes(b"RIFF")
        wavs[name] = p

    with _load_m3_modules(["voxel_frontier.render.audio_player"]) as (mods, env):
        ap_cls = mods["voxel_frontier.render.audio_player"].AudioPlayer

        # loader 없음 안전 폴백
        disabled = ap_cls(wavs, loader=None)
        assert disabled.enabled is False
        disabled.set_ambient("ambient_meadow")
        disabled.play("hit")
        disabled.stop_ambient()

        loader = _FakeLoader(fail_stems={"broken_track"})
        ap = ap_cls(wavs, loader=loader)
        assert len(env.filename_calls) == len(wavs)
        assert all("한글_사운드" in c for c in env.filename_calls)
        assert "broken_track" not in ap.sounds
        assert "hit" in ap.sounds

        # __init__ 자동 재생 금지 및 모든 ambient_* 루프 설정
        for amb in EXPECTED_AMBIENT:
            assert loader.sounds[amb].loop is True
            assert loader.sounds[amb].play_count == 0

        # 유휴 stop_ambient() 안전
        ap.stop_ambient()

        # 전환, 동일 트랙 no-op, 정지 후 start_ambient 재개
        ap.set_ambient("ambient_forest")
        forest = loader.sounds["ambient_forest"]
        assert forest.play_count == 1
        ap.set_ambient("ambient_forest")
        assert forest.play_count == 1

        ap.set_bgm_volume(float("nan"))
        assert ap.bgm_volume == 0.0
        ap.set_bgm_volume(float("inf"))
        assert ap.bgm_volume == 1.0
        ap.set_bgm_volume(float("-inf"))
        assert ap.bgm_volume == 0.0
        # bgm_volume == 0.0 이어도 비음소거 상태의 set_ambient 는 동기 play() 호출
        ap.set_ambient("ambient_crystal")
        crystal = loader.sounds["ambient_crystal"]
        assert forest.stop_count == 1
        assert crystal.play_count == 1
        assert crystal.volume == pytest.approx(0.0)

        ap.set_bgm_volume(0.5)
        v_half = crystal.volume
        ap.set_bgm_volume(1.8)
        assert crystal.volume == pytest.approx(v_half * 2.0, rel=1e-4)

        # 정지 상태에서 음소거 토글해도 자동 재생되지 않음
        ap.stop_ambient()
        assert crystal.stop_count >= 1
        assert ap.toggle_mute() is True
        assert ap.toggle_mute() is False
        assert crystal.play_count == 1
        ap.start_ambient()
        assert crystal.play_count == 2

        # 음소거 상태에서 새 트랙 요청 -> 해제 시 재생
        assert ap.toggle_mute() is True
        ap.set_ambient("ambient_boss")
        boss = loader.sounds["ambient_boss"]
        assert boss.play_count == 0
        assert ap.toggle_mute() is False
        assert boss.play_count == 1

        # 존재하지 않는 트랙 안전 무시
        ap.set_ambient("ambient_missing")
        assert boss.stop_count == 0

        # SFX 볼륨 클램프, 바닥값(0.05) 제거, NaN/Inf, 드리프트 없음
        ap.set_sfx_volume(1.0)
        ap.play("hit", volume_scale=1.0)
        hit = loader.sounds["hit"]
        v_ref = hit.played_volumes[-1]
        assert v_ref > 0.0

        for bad_vol in (-0.5, float("nan"), float("-inf")):
            ap.set_sfx_volume(bad_vol)
            assert ap.sfx_volume == 0.0
            before = hit.play_count
            ap.play("hit", volume_scale=1.0)
            assert hit.play_count == before

        ap.set_sfx_volume(float("inf"))
        assert ap.sfx_volume == 1.0
        before = hit.play_count
        ap.play("hit", volume_scale=float("nan"))
        assert hit.play_count == before
        ap.play("hit", volume_scale=float("inf"))
        assert hit.played_volumes[-1] == pytest.approx(v_ref, rel=1e-4)
        ap.play("hit", volume_scale=0.25)
        assert hit.played_volumes[-1] == pytest.approx(v_ref * 0.25, rel=1e-4)
        ap.play("hit", volume_scale=1.0)
        assert hit.played_volumes[-1] == pytest.approx(v_ref, rel=1e-4)

        # play() 로 ambient_* 호출 시 BGM 볼륨 덮어쓰기/루프 누수 차단
        ap.set_bgm_volume(0.5)
        ap.set_ambient("ambient_forest")
        forest_vol_before = forest.volume
        forest_plays_before = forest.play_count
        ap.play("ambient_forest", volume_scale=1.0)
        assert forest.volume == pytest.approx(forest_vol_before)
        assert forest.play_count == forest_plays_before

        ap.stop_ambient()
        meadow = loader.sounds["ambient_meadow"]
        meadow_plays_before = meadow.play_count
        ap.set_bgm_volume(0.0)
        ap.set_sfx_volume(1.0)
        ap.play("ambient_meadow", volume_scale=1.0)
        assert meadow.play_count == meadow_plays_before
        assert meadow.status() != _FakeSound.PLAYING

        # 초대형 정수(10**400) OverflowError 없이 0.0 처리
        ap.set_sfx_volume(10**400)
        assert ap.sfx_volume == 0.0
        ap.set_bgm_volume(10**400)
        assert ap.bgm_volume == 0.0
        ap.set_sfx_volume(1.0)
        before = hit.play_count
        ap.play("hit", volume_scale=10**400)
        assert hit.play_count == before

        # 비문자열 트랙 키/인자 안전 방어
        mixed_loader = _FakeLoader()
        ap_mixed = ap_cls({123: wavs["hit"], "hit": wavs["hit"]}, loader=mixed_loader)
        assert ap_mixed.enabled is True
        assert "hit" in ap_mixed.sounds and 123 not in ap_mixed.sounds
        ap.set_sfx_volume(1.0)
        for bad_name in (None, 123, 3.14, b"ambient_meadow", ("ambient_meadow",), ["ambient_meadow"], {"a": 1}):
            ap.play(bad_name)
        for bad_amb in (None, 123, ["ambient_meadow"], {"a": 1}):
            ap.set_ambient(bad_amb)


# ---------------- 3. atlas.py 테스트 ----------------


def test_atlas_versioned_cache_corruption_and_hangul_path(tmp_path: Path) -> None:
    """512×512 RGBA PNG 생성, 버전 메타데이터, 캐시 히트 보존, 손상/규격오류 재생성을 검증한다."""
    target = tmp_path / "한글_아틀라스" / "voxel_atlas.png"
    out = atlas.ensure_voxel_atlas(target)
    with Image.open(out) as img:
        assert img.format == "PNG"
        assert img.mode == "RGBA"
        assert img.size == (512, 512)
        assert img.info.get(atlas.ATLAS_VERSION_KEY) == str(atlas.ATLAS_VERSION)

    mtime1 = out.stat().st_mtime_ns
    assert atlas.ensure_voxel_atlas(target).stat().st_mtime_ns == mtime1

    # 잘못된 모드/크기 -> 재생성
    bad_img = Image.new("RGB", (64, 64), (10, 20, 30))
    bad_img.save(target, format="PNG")
    atlas.ensure_voxel_atlas(target)
    with Image.open(target) as img:
        assert img.mode == "RGBA" and img.size == (512, 512)

    # 손상 바이트 -> 재생성
    target.write_bytes(b"CORRUPT_DATA")
    atlas.ensure_voxel_atlas(target)
    with Image.open(target) as img:
        assert img.format == "PNG" and img.mode == "RGBA" and img.size == (512, 512)

    # 구버전 메타데이터 -> 재생성
    old_img = Image.new("RGBA", (512, 512), (10, 20, 30, 255))
    from PIL import PngImagePlugin
    info = PngImagePlugin.PngInfo()
    info.add_text(atlas.ATLAS_VERSION_KEY, "1")
    old_img.save(target, format="PNG", pnginfo=info)
    atlas.ensure_voxel_atlas(target)
    with Image.open(target) as img:
        assert img.info.get(atlas.ATLAS_VERSION_KEY) == str(atlas.ATLAS_VERSION)

    # IEND 12바이트 절단 PNG -> verify()로 감지 후 재생성
    valid_bytes = target.read_bytes()
    target.write_bytes(valid_bytes[:-12])
    assert atlas._is_valid_atlas(target) is False
    atlas.ensure_voxel_atlas(target)
    assert atlas._is_valid_atlas(target) is True
    assert target.read_bytes() == valid_bytes

    # IDAT CRC 1비트 손상 PNG -> verify()로 감지 후 재생성
    idat_pos = valid_bytes.find(b"IDAT")
    assert idat_pos >= 4
    idat_len = struct.unpack(">I", valid_bytes[idat_pos - 4 : idat_pos])[0]
    crc_idx = idat_pos + 4 + idat_len
    corrupt_crc = bytearray(valid_bytes)
    corrupt_crc[crc_idx] ^= 0xFF
    target.write_bytes(bytes(corrupt_crc))
    assert atlas._is_valid_atlas(target) is False
    atlas.ensure_voxel_atlas(target)
    assert atlas._is_valid_atlas(target) is True
    assert target.read_bytes() == valid_bytes

    # DecompressionBombError 예외 안전 처리
    with patch("voxel_frontier.render.atlas.Image.open", side_effect=Image.DecompressionBombError("bomb")):
        assert atlas._is_valid_atlas(target) is False

    # 말단 IEND CRC 절단/손상 및 초단문 파일 거부 후 재생성
    bad_crc_tail = bytearray(valid_bytes)
    bad_crc_tail[-1] ^= 0xFF
    for bad_png in (valid_bytes[:8], valid_bytes[:-1], valid_bytes[:-4], bytes(bad_crc_tail)):
        target.write_bytes(bad_png)
        assert atlas._is_valid_atlas(target) is False
    atlas.ensure_voxel_atlas(target)
    assert target.read_bytes() == valid_bytes

    # IDAT 청크 누락 PNG (IHDR + 선택적 tEXt + IEND) IndexError 포착 후 재생성
    def _png_chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 512, 512, 8, 6, 0, 0, 0))
    text_v2 = _png_chunk(b"tEXt", f"{atlas.ATLAS_VERSION_KEY}\x00{atlas.ATLAS_VERSION}".encode("ascii"))
    iend = _png_chunk(b"IEND", b"")
    for no_idat_png in (b"\x89PNG\r\n\x1a\n" + ihdr + iend, b"\x89PNG\r\n\x1a\n" + ihdr + text_v2 + iend):
        target.write_bytes(no_idat_png)
        assert atlas._is_valid_atlas(target) is False
        atlas.ensure_voxel_atlas(target)
        assert target.read_bytes() == valid_bytes


# ---------------- 4. VoxelWorldRenderer 테스트 ----------------


def test_world_renderer_texture_pool_and_fallback(tmp_path: Path) -> None:
    """TexturePool 존재 시 Panda 텍스처로 래핑하고 부재 시 resolved 문자열로 폴백한다."""
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "한글_텍스처" / "atlas.png")
    with _load_m3_modules(["voxel_frontier.render.world_renderer"], with_texture_pool=True) as (mods, env):
        wr = mods["voxel_frontier.render.world_renderer"].VoxelWorldRenderer(atlas_path)
        assert env.filename_calls and "한글_텍스처" in env.filename_calls[0]
        assert env.pool_calls
        assert isinstance(wr.atlas.source, tuple) and wr.atlas.source[0] == "panda_tex"
        assert wr.atlas.path == Path(str(atlas_path.resolve()))
        assert wr.atlas._cached_image is None

    with _load_m3_modules(["voxel_frontier.render.world_renderer"], with_texture_pool=False) as (mods, env):
        wr = mods["voxel_frontier.render.world_renderer"].VoxelWorldRenderer(atlas_path)
        assert env.filename_calls and "한글_텍스처" in env.filename_calls[0]
        assert wr.atlas.source == str(atlas_path.resolve())

    # 실엔진처럼 Texture(resolved)가 AttributeError를 발생시키면 컨텍스트 RuntimeError로 변환
    with _load_m3_modules(["voxel_frontier.render.world_renderer"], with_texture_pool=False) as (mods, _):
        wr_mod = mods["voxel_frontier.render.world_renderer"]

        def _broken_texture(_src):
            raise AttributeError("'NoneType' object has no attribute 'setMagfilter'")

        with patch.object(wr_mod, "Texture", side_effect=_broken_texture):
            with pytest.raises(RuntimeError, match="아틀라스 텍스처 로드 실패"):
                wr_mod.VoxelWorldRenderer(atlas_path)


def test_world_renderer_structures_lighting_hydration_and_beacon(tmp_path: Path) -> None:
    """구조물 sig, 모닥불 점화 대비, 제단 3종, 플리커 위상, 레이드/보스P2 조명, 작물 수분, 묘비 빛기둥 검증."""
    atlas_path = atlas.ensure_voxel_atlas(tmp_path / "atlas.png")
    with _load_m3_modules(["voxel_frontier.render.world_renderer"]) as (mods, env):
        wr = mods["voxel_frontier.render.world_renderer"].VoxelWorldRenderer(atlas_path)
        sim = _make_sim(tmp_path)
        sy = int(round(sim.player.pos.y))

        # 모닥불 미점화 vs 점화 + 광원 풀 제외 + 회전 sig
        cf = StructureInstance("cf_1", "campfire", 2, sy, 0, rotation=0, is_open=False, activated=False)
        sim.structures[(2, sy, 0)] = cf
        wr._sync_structures(sim.structures)
        wr._sync_lighting(sim)
        node1, sig1 = wr.struct_nodes["cf_1"]
        assert len(sig1) == 7
        assert all(not pl.enabled for pl in wr.light_pool)
        unlit_sum = sum((c.color.r + c.color.g + c.color.b) * c.color.a for c in node1.iter_descendants() if c.enabled)

        cf.activated = True
        wr._sync_structures(sim.structures)
        wr._sync_lighting(sim)
        node2, sig2 = wr.struct_nodes["cf_1"]
        assert node2 is not node1 and sig2 != sig1
        assert any(pl.enabled for pl in wr.light_pool)
        lit_sum = sum((c.color.r + c.color.g + c.color.b) * c.color.a for c in node2.iter_descendants() if c.enabled)
        assert unlit_sum < lit_sum

        cf.rotation = 2
        wr._sync_structures(sim.structures)
        node3, sig3 = wr.struct_nodes["cf_1"]
        assert node3 is not node2 and sig3 != sig2 and node3.rotation_y == 180

        # 제단 3종(activated=False 에서도 밝고 서로 고유한 팔레트)
        ped_colors = set()
        for idx, pid in enumerate(("forest_pedestal", "mountain_pedestal", "crystal_pedestal")):
            st = StructureInstance(f"ped_{idx}", pid, 5 + idx, sy, 0, activated=False)
            sim.structures[(5 + idx, sy, 0)] = st
        wr._sync_structures(sim.structures)
        for idx in range(3):
            pnode = wr.struct_nodes[f"ped_{idx}"][0]
            sig = tuple(sorted(c.color.rgb_tuple() for c in pnode.iter_descendants()))
            ped_colors.add(sig)
            assert any(c.unlit for c in pnode.iter_descendants())
        assert len(ped_colors) == 3

        # 서로 다른 좌표 모닥불 2개 -> 결정적 비동기 플리커 위상
        sim.structures[(8, sy, 3)] = StructureInstance("cf_2", "campfire", 8, sy, 3, activated=True)
        sim.play_seconds = 0.25
        wr._sync_lighting(sim)
        active_lights = [pl.color.rgb_tuple() for pl in wr.light_pool if pl.enabled and pl.color.r > 0.9]
        assert len(active_lights) >= 2
        assert len(set(active_lights)) >= 2

        # 낮 vs 레이드 vs 보스 P1 vs 보스 P2 조명(fog_color, window.color, ambient.color)
        sim.clock.time_of_day = 0.20
        sim.clock.raid_active = False
        wr._sync_lighting(sim)
        day_fog = env.scene.fog_color.rgb_tuple()
        day_amb = wr.ambient.color.rgb_tuple()
        assert env.window.color.rgb_tuple() == day_fog

        sim.clock.raid_active = True
        wr._sync_lighting(sim)
        raid_fog = env.scene.fog_color.rgb_tuple()
        assert raid_fog != day_fog
        assert wr.ambient.color.rgb_tuple() != day_amb

        sim.clock.raid_active = False
        boss = sim.summon_boss("forest_guardian", [])
        wr._sync_lighting(sim)
        p1_fog = env.scene.fog_color.rgb_tuple()
        assert p1_fog != day_fog

        boss.boss_phase = 2
        wr._sync_lighting(sim)
        p2_fog = env.scene.fog_color.rgb_tuple()
        assert p2_fog != p1_fog

        # 작물 수분 상태 반영
        crop_pos = (0, sy, 0)
        crop = CropState("c_1", crop_pos[0], crop_pos[1], crop_pos[2], growth=50.0, stage=1)
        sim.crops[crop_pos] = crop
        with patch("voxel_frontier.render.world_renderer.is_crop_hydrated", return_value=False):
            wr._sync_crops(sim.crops, sim=sim)
            dry_root, dry_stage, dry_flag = wr.crop_nodes[crop_pos]
            dry_colors = {c.color.rgb_tuple() for c in dry_root.iter_descendants()}
            assert dry_stage == 1 and dry_flag is False
        with patch("voxel_frontier.render.world_renderer.is_crop_hydrated", return_value=True):
            wr._sync_crops(sim.crops, sim=sim)
            wet_root, wet_stage, wet_flag = wr.crop_nodes[crop_pos]
            wet_colors = {c.color.rgb_tuple() for c in wet_root.iter_descendants()}
            assert wet_root is not dry_root and wet_stage == 1 and wet_flag is True
            assert wet_colors != dry_colors

        # 묘비 빛기둥 신호기
        grave = GravestoneEntity("g_1", Vec3(1.0, float(sy), 1.0), [ItemStack("berry", 1)])
        wr._sync_gravestones([grave])
        gnode = wr.grave_nodes["g_1"]
        beacons = [c for c in gnode.iter_descendants() if c.scale.y >= 5.0 and c.transparent and c.unlit]
        assert len(beacons) == 1

        # 비유한 time_of_day / play_seconds(nan, inf, -inf, 초대형 유한값) 방어
        wr_mod = mods["voxel_frontier.render.world_renderer"]
        assert wr_mod._clamp_byte(float("nan")) == 0
        assert wr_mod._clamp_byte(float("inf")) == 0
        assert wr_mod._clamp_byte(True) == 0
        assert wr_mod._clamp_byte(10**400) == 0
        for bad_tod in (float("nan"), float("inf"), float("-inf")):
            sim.clock.time_of_day = bad_tod
            for bad_pt in (float("nan"), float("inf"), 1e308):
                sim.play_seconds = bad_pt
                wr._sync_lighting(sim)
        sim.clock.time_of_day = 0.25
        sim.play_seconds = 0.0

        # 비유한/초대형 플레이어 좌표가 sync() 및 _sync_lighting()에서 예외를 일으키지 않아야 한다
        orig_pos = sim.player.pos
        for bad_pos in (Vec3(float("nan"), float(sy), float("inf")), Vec3(10**400, float(sy), 0.0)):
            sim.player.pos = bad_pos
            wr.sync(sim)
        sim.player.pos = orig_pos

        # clear()가 조명 전역 상태를 __init__ 기본값으로 복구하는지 검증
        sim.clock.raid_active = True
        wr._sync_lighting(sim)
        assert env.scene.fog_color.rgb_tuple() != _FakeColorNS.rgb32(126, 200, 242).rgb_tuple()
        wr.clear()
        default_bg = _FakeColorNS.rgb32(126, 200, 242).rgb_tuple()
        assert wr.sun.color.rgb_tuple() == _FakeColorNS.rgb32(255, 248, 232).rgb_tuple()
        assert wr.ambient.color.rgb_tuple() == _FakeColorNS.rgba32(165, 178, 200, 255).rgb_tuple()
        assert env.scene.fog_color.rgb_tuple() == default_bg
        assert env.window.color.rgb_tuple() == default_bg


# ---------------- 5. EntityRenderer 테스트 ----------------


def test_entity_renderer_preview_gear_pose_fishing_and_status(tmp_path: Path) -> None:
    """ghost_box 위임·회전·범위링, 무기 실루엣·빈슬롯 초기화, 방어구, 탑승, 낚싯줄, 둔화/보스P2 검증."""
    with _load_m3_modules(["voxel_frontier.render.entity_renderer"]) as (mods, _):
        er = mods["voxel_frontier.render.entity_renderer"].EntityRenderer()
        sim = _make_sim(tmp_path)
        sy = int(round(sim.player.pos.y))
        sim.inventory.hotbar = [None] * len(sim.inventory.hotbar)
        sim.inventory.backpack = [None] * len(sim.inventory.backpack)
        sim.inventory.equipment = {"weapon": None, "tool": None, "armor": None}

        # ghost_box + build_rotation + 범위 링 4종
        sim.player.build_mode = True
        sim.player.build_rotation = 3
        expected_ranges = {
            "arrow_turret": STRUCTURES["arrow_turret"].turret_range,
            "spike_trap": STRUCTURES["spike_trap"].trap_range,
            "slow_trap": STRUCTURES["slow_trap"].trap_range,
            "campfire": STATION_RADIUS,
        }
        thicknesses: list[float] = []
        for item_id, rng in expected_ranges.items():
            sim.inventory.hotbar[0] = ItemStack(item_id, 1)
            sim.select_hotbar(0)
            with patch.object(sim, "can_place_active_at", return_value=True) as spy:
                er.sync(sim, 0.016, target_block=(1, sy - 1, 0), place_block=(1, sy, 0))
                assert spy.called
            assert er.ghost_box.rotation_y == 270
            assert er.ghost_box.color.g > er.ghost_box.color.r
            assert er.range_ring.enabled is True
            assert er.range_ring.scale.x == pytest.approx(1.0)
            assert er.range_ring.scale.z == pytest.approx(1.0)
            n_bar, s_bar, e_bar, w_bar = er._range_ring_bars
            assert n_bar.position.z == pytest.approx(rng)
            assert s_bar.position.z == pytest.approx(-rng)
            assert e_bar.position.x == pytest.approx(rng)
            assert w_bar.position.x == pytest.approx(-rng)
            assert n_bar.scale.z == pytest.approx(0.06)
            assert e_bar.scale.x == pytest.approx(0.06)
            thicknesses.append(n_bar.scale.z)
            # 배치 불가 타깃에서는 고스트 박스는 적색으로 유지하되 범위 링은 숨긴다
            with patch.object(sim, "can_place_active_at", return_value=False):
                er.sync(sim, 0.016, target_block=(1, sy - 1, 0), place_block=(1, sy, 0))
            assert er.ghost_box.color.r > er.ghost_box.color.g
            assert er.range_ring.enabled is False
        assert all(t == pytest.approx(thicknesses[0]) for t in thicknesses)

        # 다른 아이템 선택 시 범위 링 숨김
        sim.inventory.hotbar[0] = ItemStack("planks", 5)
        with patch.object(sim, "can_place_active_at", return_value=False):
            er.sync(sim, 0.016, target_block=None, place_block=(1, sy, 0))
        assert er.ghost_box.color.r > er.ghost_box.color.g
        assert er.range_ring.enabled is False

        # 무기/도구 실루엣 및 빈 슬롯 초기화
        sim.player.build_mode = False
        sim.inventory.hotbar[0] = ItemStack("iron_sword", 1)
        er.sync(sim, 0.016, None, None)
        assert er._weapon_blade.enabled and er._weapon_guard.enabled

        sim.inventory.hotbar[0] = ItemStack("wood_bow", 1)
        er.sync(sim, 0.016, None, None)
        assert er._weapon_arc_top.enabled and er._weapon_arc_bot.enabled

        sim.inventory.hotbar[0] = ItemStack("crystal_staff", 1)
        er.sync(sim, 0.016, None, None)
        assert er._weapon_tip.enabled

        sim.inventory.hotbar[0] = ItemStack("stone_pickaxe", 1)
        er.sync(sim, 0.016, None, None)
        assert er._weapon_head.enabled

        sim.inventory.hotbar[0] = ItemStack("berry", 3)
        er.sync(sim, 0.016, None, None)
        berry_rgb = er._weapon_blade.color.rgb_tuple()

        sim.inventory.hotbar[0] = None
        er.sync(sim, 0.016, None, None)
        assert (not er._weapon_blade.enabled) or (er._weapon_blade.color.rgb_tuple() != berry_rgb)

        # 방어구 틴트 (sim.inventory.equipment["armor"])
        sim.inventory.equipment["armor"] = ItemStack("crystal_armor", 1)
        er.sync(sim, 0.016, None, None)
        assert er._hero_shoulder_l.enabled and er._hero_shoulder_r.enabled
        expected_armor = _FakeColorNS.hex(ITEMS["crystal_armor"].color_hex).rgb_tuple()
        assert er._hero_torso.color.rgb_tuple() == expected_armor

        # 탑승 좌석 자세
        veh = VehicleEntity("veh_1", "minecart", Vec3(sim.player.pos.x, sim.player.pos.y, sim.player.pos.z))
        sim.vehicles["veh_1"] = veh
        sim.player.riding_vehicle_id = "veh_1"
        er.sync(sim, 0.016, None, None)
        assert er._hero_leg_l.rotation_x == pytest.approx(-80.0)
        assert er._hero_leg_r.rotation_x == pytest.approx(-80.0)

        # 낚싯줄 표시/숨김
        sim.fishing.active = True
        sim.fishing.phase = "waiting"
        sim.fishing.bobber_pos = Vec3(sim.player.pos.x + 3.0, sim.player.pos.y, sim.player.pos.z)
        er.sync(sim, 0.016, None, None)
        assert er.fishing_line.enabled is True and er.fishing_line.scale.z > 1.0
        sim.fishing.active = False
        er.sync(sim, 0.016, None, None)
        assert er.fishing_line.enabled is False

        # 몬스터 둔화 색조 vs 피격 백색 우선순위 + 보스 2페이즈 맥동/진홍 오라
        mob = MonsterEntity("m_slow", "slime", Vec3(sim.player.pos.x + 2.0, sim.player.pos.y, sim.player.pos.z), hp=32.0, max_hp=32.0)
        sim.monsters.append(mob)
        mob.slow_timer = 1.5
        mob.hurt_flash = 0.0
        er.sync(sim, 0.016, None, None)
        slow_rgb = er.mob_nodes[mob.entity_id]._body.color.rgb_tuple()
        assert slow_rgb[2] > slow_rgb[0]
        mob.hurt_flash = 0.2
        er.sync(sim, 0.016, None, None)
        assert er.mob_nodes[mob.entity_id]._body.color.rgb_tuple() == (1.0, 1.0, 1.0)

        boss = sim.summon_boss("forest_guardian", [])
        boss.boss_phase = 2
        sim.play_seconds = 0.2
        er.sync(sim, 0.016, None, None)
        bnode = er.mob_nodes[boss.entity_id]
        assert bnode._p2_aura.enabled is True
        assert bnode._crown.color.r > bnode._crown.color.g

        # 보스 2페이즈 비유한 play_seconds 및 초대형 값 안전성
        import math as _math
        for bad_pt in (float("nan"), float("inf"), 1e308):
            sim.play_seconds = bad_pt
            er.sync(sim, 0.016, None, None)
            assert _math.isfinite(bnode.scale.x)
            assert 0.0 <= bnode._p2_aura.color.a <= 1.0

        # NaN bobber_pos 및 NaN facing_x 전파 차단
        sim.fishing.active = True
        sim.fishing.bobber_pos = Vec3(float("nan"), float(sy), 1.0)
        sim.player.facing_x = float("nan")
        er.sync(sim, 0.016, None, None)
        assert er.bobber.enabled is False and er.fishing_line.enabled is False
        assert _math.isfinite(er.hero.rotation_y)

        # 초대형 유한 dt / 속도 / hit_inv_timer 및 비유한 몬스터 HP 방어
        sim.player.riding_vehicle_id = None
        sim.player.vel = Vec3(10.0, 0.0, 0.0)
        sim.player.hit_inv_timer = 1e308
        er.sync(sim, 1e308, None, None)
        assert _math.isfinite(er._walk_phase) and _math.isfinite(er._hero_leg_l.rotation_x)
        sim.player.vel = Vec3(1e308, 0.0, 0.0)
        sim.fishing.active = True
        sim.fishing.phase = "bite"
        sim.fishing.bobber_pos = Vec3(float(sim.player.pos.x) + 2.0, float(sy), float(sim.player.pos.z))
        er.sync(sim, 1.0, None, None)
        assert _math.isfinite(er._walk_phase)
        assert _math.isfinite(er._hero_leg_l.rotation_x)
        assert _math.isfinite(er.bobber.position.y)
        mob.hp = float("nan")
        mob.max_hp = 0.0
        er.sync(sim, 0.016, None, None)
        hp_fill_scale = er.mob_nodes[mob.entity_id]._hp_bar[1].scale_x
        assert _math.isfinite(hp_fill_scale) and 0.0 <= hp_fill_scale <= 0.86


def test_entity_renderer_event_fx_payloads_and_caps() -> None:
    """다형성 페이로드, 링/트레이서 FX, 손상된 입력 방어, 파티클/텍스트 상한을 검증한다."""
    with _load_m3_modules(["voxel_frontier.render.entity_renderer"]) as (mods, _):
        er = mods["voxel_frontier.render.entity_renderer"].EntityRenderer()
        er.hero.enabled = True
        er.hero.position = (0.0, 16.0, 0.0)

        # BLOCK_BROKEN: block_id > 0, structure, block_id=0 폴백
        er.handle_events([make_event(EventKind.BLOCK_BROKEN, x=1, y=16, z=1, block_id=int(BlockId.GRASS))])
        grass_rgb = tuple(round(c / 255.0, 4) for c in BLOCKS[BlockId.GRASS].base_color)
        assert er.particles[-1].ent.color.rgb_tuple() == grass_rgb

        er.particles.clear()
        er.handle_events([make_event(EventKind.BLOCK_BROKEN, x=1, y=16, z=1, block_id=0, structure="wood_door")])
        assert er.particles[-1].ent.color.rgb_tuple() == _FakeColorNS.hex(STRUCTURES["wood_door"].color_hex).rgb_tuple()

        # BLOCK_PLACED 다형성 페이로드
        for ev in (
            make_event(EventKind.BLOCK_PLACED, x=1, y=16, z=1, block_id=int(BlockId.PLANKS)),
            make_event(EventKind.BLOCK_PLACED, x=1, y=16, z=1, structure="workbench"),
            make_event(EventKind.BLOCK_PLACED, x=1, y=16, z=1, crop="wheat"),
            make_event(EventKind.BLOCK_PLACED, x=1, y=16, z=1, vehicle="rowboat"),
        ):
            er.particles.clear()
            er.handle_events([ev])
            assert len(er.particles) >= 1

        # SKILL_CAST / BOSS_AOE 반경 링 + TURRET_SHOT 트레이서
        er.particles.clear()
        er.handle_events([make_event(EventKind.SKILL_CAST, skill_id="whirlwind", pos=[0, 16, 0], radius=3.2)])
        rings = [pt for pt in er.particles if pt.kind == "ring"]
        assert len(rings) == 1 and rings[0].target_radius == pytest.approx(3.2)

        er.particles.clear()
        er.handle_events([make_event(EventKind.BOSS_AOE, enemy_id="forest_guardian", pos=[0, 16, 0], radius=5.0)])
        rings = [pt for pt in er.particles if pt.kind == "ring"]
        assert len(rings) == 1 and rings[0].target_radius == pytest.approx(5.0)

        er.particles.clear()
        er.handle_events([make_event(EventKind.TURRET_SHOT, origin=[0, 17, 0], target=[4, 16, 0])])
        assert any(pt.kind == "tracer" for pt in er.particles)

        # 악성/누락 페이로드 안전성 (FISHING_CATCH 비문자열 item_id 포함)
        er.float_texts.clear()
        er.handle_events([
            make_event(EventKind.SKILL_CAST, pos=[float("nan"), float("inf"), None], radius=float("nan")),
            make_event(EventKind.BLOCK_PLACED),
            make_event(EventKind.PLAYER_HURT, damage=5, pos="bad"),
            make_event(EventKind.TURRET_SHOT),
            make_event(EventKind.FISHING_CATCH, pos=[1, 17, 1], item_id=["bad"]),
            make_event(EventKind.FISHING_CATCH, pos=[1, 17, 1], item_id=123),
        ])
        assert all("+123" not in ft.ent.text for ft in er.float_texts)

        # origin == target 영길이 트레이서 생략
        er.particles.clear()
        er.handle_events([make_event(EventKind.TURRET_SHOT, origin=[2, 17, 2], target=[2, 17, 2])])
        assert not any(pt.kind == "tracer" for pt in er.particles)

        # 음수/비유한/초대형 dt 가 파티클/텍스트 ttl 을 늘리거나 오염시키지 않음
        import tempfile as _tf
        with _tf.TemporaryDirectory() as _td:
            sim_dt = _make_sim(Path(_td))
            er.particles.clear()
            er.float_texts.clear()
            er.handle_events([make_event(EventKind.PLAYER_HURT, damage=7, pos=[0, 16, 0])])
            p_ttl0 = er.particles[0].ttl
            t_ttl0 = er.float_texts[0].ttl
            for bad_dt in (-0.5, float("nan"), float("inf"), 10**400):
                er.sync(sim_dt, bad_dt, None, None)
            assert er.particles[0].ttl == pytest.approx(p_ttl0)
            assert er.float_texts[0].ttl == pytest.approx(t_ttl0)

        # 파티클 / 플로팅 텍스트 상한 준수
        for _ in range(30):
            er.handle_events([make_event(EventKind.BOSS_AOE, enemy_id="forest_guardian", pos=[0, 16, 0], radius=4.0)])
            er.handle_events([make_event(EventKind.PLAYER_HURT, damage=3, pos=[0, 16, 0])])
        assert len(er.particles) <= mods["voxel_frontier.render.entity_renderer"].MAX_PARTICLES
        assert len(er.float_texts) <= mods["voxel_frontier.render.entity_renderer"].MAX_FLOAT_TEXTS

        # clear() 전체 정리
        er.clear()
        assert not er.particles and not er.float_texts
        assert er.fishing_line.enabled is False and er.range_ring.enabled is False
