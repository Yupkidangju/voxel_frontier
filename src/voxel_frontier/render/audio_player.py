"""오디오 재생 어댑터 (오디오 장치 없을 때 안전하게 무음 폴백).

Spec: BUILD_GUIDE.md §5
"""

from __future__ import annotations

import logging
from pathlib import Path

from panda3d.core import Filename


logger = logging.getLogger(__name__)


class AudioPlayer:
    def __init__(self, wav_paths: dict[str, Path], loader=None) -> None:
        self.sounds = {}
        self.enabled = True
        self.muted = False
        self._ambient = None

        try:
            if loader is None:
                self.enabled = False
                return
            for name, path in wav_paths.items():
                is_loop = name == "ambient_meadow"
                p3d_path = Filename.fromOsSpecific(str(path.resolve()))
                snd = loader.loadSfx(p3d_path)
                if snd is None:
                    continue
                snd.setLoop(is_loop)
                snd.setVolume(0.22 if is_loop else 0.42)
                self.sounds[name] = snd
                if is_loop:
                    self._ambient = snd
        except Exception as exc:  # noqa: BLE001
            logger.warning("오디오 초기화 실패(무음 모드): %s", exc)
            self.enabled = False

    def toggle_mute(self) -> bool:
        self.muted = not self.muted
        if self._ambient is not None:
            try:
                if self.muted:
                    self._ambient.stop()
                else:
                    self._ambient.play()
            except Exception:  # noqa: BLE001
                pass
        return self.muted

    def start_ambient(self) -> None:
        if self.enabled and not self.muted and self._ambient is not None:
            try:
                if self._ambient.status() != self._ambient.PLAYING:
                    self._ambient.play()
            except Exception:  # noqa: BLE001
                pass

    def play(self, name: str, volume_scale: float = 1.0) -> None:
        if not self.enabled or self.muted:
            return
        snd = self.sounds.get(name)
        if snd is None:
            return
        try:
            snd.setVolume(max(0.05, min(1.0, 0.40 * volume_scale)))
            snd.play()
        except Exception:  # noqa: BLE001
            pass
