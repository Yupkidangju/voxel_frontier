"""순수 Python 기반 복셀풍 효과음 및 잔잔한 앰비언트 루프 WAV 생성기.

Spec: DESIGN_DECISIONS.md ADR-005
Invariant: 외부 음원 의존성 없이 wave/struct/math 만으로 WAV 파일을 생성한다.
"""

from __future__ import annotations

import math
from pathlib import Path
import random
import struct
import wave


SAMPLE_RATE = 22050


def _write_wav(path: Path, samples: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for s in samples:
            val = max(-1.0, min(1.0, s))
            frames.extend(struct.pack("<h", int(val * 32767)))
        wf.writeframes(frames)


def _tone_sweep(f0: float, f1: float, dur: float, amp: float = 0.45, noise: float = 0.0, seed: int = 1) -> list[float]:
    n = int(SAMPLE_RATE * dur)
    rng = random.Random(seed)
    out: list[float] = []
    phase = 0.0
    for i in range(n):
        t = i / max(1, n - 1)
        env = (1.0 - t) ** 1.6
        freq = f0 + (f1 - f0) * t
        phase += math.tau * freq / SAMPLE_RATE
        sig = math.sin(phase)
        if noise > 0.0:
            sig = sig * (1.0 - noise) + rng.uniform(-1.0, 1.0) * noise
        out.append(sig * env * amp)
    return out


def _chord_arpeggio(notes: list[float], note_dur: float, amp: float = 0.32) -> list[float]:
    out: list[float] = []
    for freq in notes:
        out.extend(_tone_sweep(freq, freq * 1.005, note_dur, amp=amp, noise=0.0))
    return out


def _ambient_meadow_loop(dur: float = 8.0) -> list[float]:
    """부드럽고 조용한 판타지 초원 패드 루프."""
    n = int(SAMPLE_RATE * dur)
    freqs = (220.0, 277.18, 329.63, 440.0)
    out: list[float] = []
    for i in range(n):
        sec = i / SAMPLE_RATE
        lfo = 0.65 + 0.35 * math.sin(math.tau * sec / dur)
        s = sum(math.sin(math.tau * f * sec) for f in freqs) / len(freqs)
        # 루프 경계 클릭 방지
        fade = min(1.0, sec * 4.0, (dur - sec) * 4.0)
        out.append(s * 0.11 * lfo * fade)
    return out


def ensure_audio_assets(cache_dir: Path | str) -> dict[str, Path]:
    """캐시 디렉터리에 모든 효과음/BGM WAV 를 생성(존재 시 재사용)하고 경로 맵 반환."""
    base = Path(cache_dir)
    base.mkdir(parents=True, exist_ok=True)
    specs: dict[str, callable] = {
        "swing": lambda: _tone_sweep(420.0, 140.0, 0.11, amp=0.28, noise=0.45, seed=2),
        "hit": lambda: _tone_sweep(210.0, 75.0, 0.12, amp=0.52, noise=0.35, seed=3),
        "mine": lambda: _tone_sweep(580.0, 240.0, 0.09, amp=0.38, noise=0.40, seed=4),
        "place": lambda: _tone_sweep(240.0, 320.0, 0.07, amp=0.30, noise=0.10, seed=5),
        "pickup": lambda: _chord_arpeggio([523.25, 659.25], 0.06, amp=0.25),
        "dash": lambda: _tone_sweep(340.0, 160.0, 0.16, amp=0.26, noise=0.75, seed=6),
        "skill": lambda: _chord_arpeggio([330.0, 493.88, 659.25], 0.09, amp=0.32),
        "levelup": lambda: _chord_arpeggio([440.0, 554.37, 659.25, 880.0], 0.11, amp=0.36),
        "hurt": lambda: _tone_sweep(170.0, 68.0, 0.18, amp=0.50, noise=0.30, seed=7),
        "turret_shot": lambda: _tone_sweep(720.0, 280.0, 0.08, amp=0.28, noise=0.25, seed=8),
        "ui_click": lambda: _tone_sweep(640.0, 480.0, 0.045, amp=0.22, noise=0.0),
        "raid_horn": lambda: _tone_sweep(146.83, 138.59, 0.65, amp=0.44, noise=0.06, seed=9),
        "ambient_meadow": lambda: _ambient_meadow_loop(8.0),
    }
    paths: dict[str, Path] = {}
    for name, fn in specs.items():
        wav_path = base / f"{name}.wav"
        if not wav_path.is_file():
            _write_wav(wav_path, fn())
        paths[name] = wav_path
    return paths
