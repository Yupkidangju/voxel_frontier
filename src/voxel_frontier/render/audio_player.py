"""오디오 재생 어댑터 (다중 앰비언트 전환·채널 볼륨 분리·무음 안전 폴백).

Spec: BUILD_GUIDE.md §5, PROJECT.md §5.6
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any

from panda3d.core import Filename


logger = logging.getLogger(__name__)

DEFAULT_SFX_BASE_VOL = 0.42
DEFAULT_BGM_BASE_VOL = 0.22


def _clamp_unit(value: float, fallback: float = 0.0) -> float:
    """볼륨 수치를 안전하게 [0.0, 1.0] 구간으로 클램프한다."""
    if isinstance(value, bool):
        return fallback
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    if math.isnan(v):
        return fallback
    if v == float("inf") or v > 1.0:
        return 1.0
    if v == float("-inf") or v < 0.0:
        return 0.0
    return v


def _safe_scale(value: float) -> float:
    """효과음 배율을 안전하게 비음수 유한 실수로 정규화한다."""
    if isinstance(value, bool):
        return 0.0
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    if math.isnan(v) or v <= 0.0:
        return 0.0
    if math.isinf(v):
        return 1.0
    return v


class AudioPlayer:
    """Panda3D AudioSound 기반의 효과음 및 앰비언트 채널 재생기."""

    def __init__(self, wav_paths: dict[str, Path], loader=None) -> None:
        self.sounds: dict[str, Any] = {}
        self._ambient_tracks: dict[str, Any] = {}
        self._base_volumes: dict[str, float] = {}
        self.enabled = True
        self.muted = False
        self.sfx_volume = 1.0
        self.bgm_volume = 1.0
        self._ambient: Any = None
        self._ambient_name: str | None = None
        self._ambient_active = False
        self._last_ambient_applied_vol: float | None = None

        if loader is None:
            self.enabled = False
            return

        loaded_any = False
        try:
            for name, path in wav_paths.items():
                if not isinstance(name, str):
                    continue
                try:
                    is_loop = name.startswith("ambient_")
                    resolved = str(Path(path).resolve())
                    p3d_path = Filename.fromOsSpecific(resolved)
                    snd = loader.loadSfx(p3d_path)
                    if snd is None:
                        continue
                    snd.setLoop(is_loop)
                    base_vol = DEFAULT_BGM_BASE_VOL if is_loop else DEFAULT_SFX_BASE_VOL
                    snd.setVolume(base_vol)
                    self.sounds[name] = snd
                    self._base_volumes[name] = base_vol
                    if is_loop:
                        self._ambient_tracks[name] = snd
                    loaded_any = True
                except Exception as exc:  # noqa: BLE001
                    logger.warning("오디오 트랙 로드 실패(%s): %s", name, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("오디오 초기화 실패(무음 모드): %s", exc)
            self.enabled = False
            return

        if not loaded_any and wav_paths:
            self.enabled = False

    def _ambient_effective_volume(self, track_name: str) -> float:
        if self.muted:
            return 0.0
        base = self._base_volumes.get(track_name, DEFAULT_BGM_BASE_VOL)
        return max(0.0, min(1.0, base * self.bgm_volume))

    def _apply_ambient_volume(self, *, force: bool = False) -> None:
        if self._ambient is None or self._ambient_name is None:
            return
        target_vol = self._ambient_effective_volume(self._ambient_name)
        if not force and self._last_ambient_applied_vol is not None and abs(target_vol - self._last_ambient_applied_vol) < 1e-6:
            return
        try:
            self._ambient.setVolume(target_vol)
            self._last_ambient_applied_vol = target_vol
        except Exception:  # noqa: BLE001
            pass

    def toggle_mute(self) -> bool:
        """전체 음소거 상태를 토글하고 활성 앰비언트 볼륨/재생 상태를 즉시 갱신한다."""
        self.muted = not self.muted
        if self._ambient is not None:
            try:
                if self.muted:
                    self._ambient.setVolume(0.0)
                    self._last_ambient_applied_vol = 0.0
                    if self._ambient_active:
                        self._ambient.stop()
                else:
                    self._apply_ambient_volume(force=True)
                    if self._ambient_active and self._ambient.status() != self._ambient.PLAYING:
                        self._ambient.play()
            except Exception:  # noqa: BLE001
                pass
        return self.muted

    def set_sfx_volume(self, vol: float) -> None:
        """효과음 채널 볼륨을 [0.0, 1.0] 범위로 설정한다."""
        self.sfx_volume = _clamp_unit(vol, fallback=0.0)

    def set_bgm_volume(self, vol: float) -> None:
        """배경음 채널 볼륨을 [0.0, 1.0] 범위로 설정하고 활성 앰비언트에 즉시 반영한다."""
        self.bgm_volume = _clamp_unit(vol, fallback=0.0)
        self._apply_ambient_volume()

    def set_ambient(self, track_name: str) -> None:
        """지정한 앰비언트 트랙으로 즉시 전환한다(동일 트랙 재생 중·볼륨 동일 시 중복 호출 생략)."""
        if not self.enabled or not isinstance(track_name, str):
            return
        snd = self._ambient_tracks.get(track_name)
        if snd is None:
            return

        if self._ambient_name == track_name and self._ambient is snd and self._ambient_active:
            if self.muted:
                self._apply_ambient_volume()
                return
            try:
                if snd.status() == snd.PLAYING:
                    self._apply_ambient_volume()
                    return
            except Exception:  # noqa: BLE001
                pass

        if self._ambient is not None and self._ambient is not snd:
            try:
                self._ambient.stop()
            except Exception:  # noqa: BLE001
                pass

        self._ambient_name = track_name
        self._ambient = snd
        self._ambient_active = True
        self._last_ambient_applied_vol = None
        try:
            snd.setLoop(True)
            self._apply_ambient_volume(force=True)
            if not self.muted:
                snd.play()
        except Exception:  # noqa: BLE001
            pass

    def stop_ambient(self) -> None:
        """현재 재생 중인 앰비언트 트랙을 정지한다(유휴 상태 호출 안전)."""
        self._ambient_active = False
        if self._ambient is None:
            return
        try:
            self._ambient.stop()
        except Exception:  # noqa: BLE001
            pass

    def start_ambient(self) -> None:
        """기존 호출부 호환용: 마지막(또는 기본 초원) 앰비언트 재생을 시작한다."""
        self.set_ambient(self._ambient_name or "ambient_meadow")

    def play(self, name: str, volume_scale: float = 1.0) -> None:
        """불변 기준 볼륨 × SFX 채널 볼륨 × 배율로 효과음을 재생한다(영구 드리프트/최소 바닥값 없음)."""
        if not self.enabled or self.muted:
            return
        if self.sfx_volume <= 0.0:
            return
        if not isinstance(name, str):
            return
        if name in self._ambient_tracks or name.startswith("ambient_"):
            return
        snd = self.sounds.get(name)
        if snd is None:
            return
        scale = _safe_scale(volume_scale)
        if scale <= 0.0:
            return
        base_vol = self._base_volumes.get(name, DEFAULT_SFX_BASE_VOL)
        eff_vol = max(0.0, min(1.0, base_vol * self.sfx_volume * scale))
        if eff_vol <= 0.0:
            return
        try:
            snd.setVolume(eff_vol)
            snd.play()
        except Exception:  # noqa: BLE001
            pass
