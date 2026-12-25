"""순수 Python 기반 복셀풍 효과음 및 다중 바이옴/상황 앰비언트 루프 WAV 생성기.

Spec: DESIGN_DECISIONS.md ADR-005
Invariant: 외부 음원/엔진 의존성 없이 표준 라이브러리만으로 16-bit 모노 WAV 파일을 원자적으로 생성한다.
"""

from __future__ import annotations

from collections.abc import Callable
import math
import os
from pathlib import Path
import random
import struct
import tempfile
import wave


SAMPLE_RATE = 22050
SYNTH_VERSION = 2
_VERSION_MARKER = ".synth_version"
_MIN_VALID_FRAMES = 101


def _reject_symlink_cache_dir(base: Path) -> Path:
    """오디오 캐시 디렉터리 및 상위 캐시 디렉터리의 심볼릭 링크를 거부한다."""
    if base.parent.is_symlink():
        raise ValueError(f"심볼릭 링크 상위 캐시 디렉터리는 허용되지 않습니다: {base.parent!r}")
    if base.is_symlink():
        raise ValueError(f"심볼릭 링크 오디오 캐시 디렉터리는 허용되지 않습니다: {base!r}")
    base.mkdir(parents=True, exist_ok=True)
    if base.is_symlink():
        raise ValueError(f"심볼릭 링크 오디오 캐시 디렉터리는 허용되지 않습니다: {base!r}")
    return base.resolve()


def _reject_symlink_cache_file(path: Path, base_resolved: Path | None = None) -> None:
    """오디오 캐시 파일 및 부모 디렉터리의 심볼릭 링크·경계 이탈을 거부한다."""
    if path.parent.is_symlink():
        raise ValueError(f"심볼릭 링크 오디오 캐시 디렉터리는 허용되지 않습니다: {path.parent!r}")
    if path.is_symlink():
        raise ValueError(f"심볼릭 링크 오디오 캐시 파일은 허용되지 않습니다: {path!r}")
    if path.parent.exists():
        root = base_resolved if base_resolved is not None else path.parent.resolve()
        resolved = path.resolve()
        if resolved.parent != root or not resolved.is_relative_to(root):
            raise ValueError(f"허용된 오디오 캐시 디렉터리 외부 경로: {path!r}")


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    """임시 파일을 거쳐 원자적으로 바이트 데이터를 기록한다."""
    base_resolved = _reject_symlink_cache_dir(path.parent)
    _reject_symlink_cache_file(path, base_resolved)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tf:
            tmp_path = Path(tf.name)
            tf.write(data)
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _write_wav(path: Path, samples: list[float]) -> None:
    """정규화 부동소수 샘플 목록을 16-bit 모노 PCM WAV 파일로 원자적으로 저장한다."""
    base_resolved = _reject_symlink_cache_dir(path.parent)
    _reject_symlink_cache_file(path, base_resolved)
    frames = bytearray(len(samples) * 2)
    idx = 0
    for s in samples:
        if not math.isfinite(s):
            s = 0.0
        val = max(-1.0, min(1.0, s))
        struct.pack_into("<h", frames, idx, int(val * 32767))
        idx += 2

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tf:
            tmp_path = Path(tf.name)
            with wave.open(tf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(frames)
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _is_valid_wav(path: Path) -> bool:
    """기존 WAV 캐시 파일의 헤더·포맷·프레임 무결성을 검증한다."""
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        return False
    try:
        with path.open("rb") as fh:
            with wave.open(fh, "rb") as wf:
                if wf.getnchannels() != 1:
                    return False
                if wf.getsampwidth() != 2:
                    return False
                if wf.getframerate() != SAMPLE_RATE:
                    return False
                nframes = wf.getnframes()
                if nframes < _MIN_VALID_FRAMES:
                    return False
                raw = wf.readframes(nframes)
                if len(raw) != nframes * 2:
                    return False
    except (OSError, wave.Error, EOFError, ValueError, RuntimeError):
        return False
    return True


def _read_version_marker(marker_path: Path) -> str | None:
    """캐시 디렉터리 버전 마커를 안전하게 읽는다."""
    if not marker_path.is_file():
        return None
    try:
        return marker_path.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None


def _osc(phase: float, mode: str) -> float:
    """기본 파형(사인·삼각·부드러운 사각파) 값을 반환한다."""
    s = math.sin(phase)
    if mode == "triangle":
        return (2.0 / math.pi) * math.asin(s)
    if mode == "soft_square":
        return math.tanh(2.4 * s)
    return s


def _tone_sweep(
    f0: float,
    f1: float,
    dur: float,
    amp: float = 0.45,
    noise: float = 0.0,
    seed: int = 1,
    attack: float = 0.015,
    decay_pow: float = 1.6,
    wave_mode: str = "sine",
) -> list[float]:
    """주파수 스윕과 노이즈 혼합 기반의 단일 효과음을 합성한다."""
    n = max(1, int(SAMPLE_RATE * dur))
    rng = random.Random(seed)
    out: list[float] = []
    phase = 0.0
    for i in range(n):
        t = i / max(1, n - 1)
        att_env = min(1.0, t / max(1e-4, attack)) if attack > 0.0 else 1.0
        rel_env = (1.0 - t) ** decay_pow
        env = att_env * rel_env
        freq = f0 + (f1 - f0) * t
        phase += math.tau * freq / SAMPLE_RATE
        sig = _osc(phase, wave_mode)
        if noise > 0.0:
            sig = sig * (1.0 - noise) + rng.uniform(-1.0, 1.0) * noise
        out.append(sig * env * amp)
    return out


def _silence(dur: float) -> list[float]:
    """짧은 무음 구간 샘플을 반환한다."""
    return [0.0] * max(1, int(SAMPLE_RATE * dur))


def _mix_layers(layers: list[tuple[float, list[float]]], gain: float = 1.0) -> list[float]:
    """오프셋(초)이 있는 여러 레이어를 클리핑 없이 합산한다."""
    total_len = 0
    for offset, buf in layers:
        end_idx = int(SAMPLE_RATE * offset) + len(buf)
        if end_idx > total_len:
            total_len = end_idx
    if total_len <= 0:
        return []
    out = [0.0] * total_len
    for offset, buf in layers:
        start = max(0, int(SAMPLE_RATE * offset))
        for i, val in enumerate(buf):
            out[start + i] += val
    peak = max((abs(v) for v in out), default=0.0)
    scale = gain
    if peak * scale > 0.92:
        scale = 0.92 / peak
    return [v * scale for v in out]


def _chord_arpeggio(
    notes: list[float],
    note_dur: float,
    amp: float = 0.32,
    wave_mode: str = "sine",
    overtone: float = 0.15,
) -> list[float]:
    """음표 목록을 배음과 함께 아르페지오로 연결한다."""
    out: list[float] = []
    for i, freq in enumerate(notes):
        base = _tone_sweep(freq, freq * 1.004, note_dur, amp=amp, noise=0.0, seed=10 + i, wave_mode=wave_mode)
        if overtone > 0.0:
            hi = _tone_sweep(freq * 2.0, freq * 2.008, note_dur, amp=amp * overtone, noise=0.0, seed=30 + i)
            out.extend([max(-0.95, min(0.95, a + b)) for a, b in zip(base, hi)])
        else:
            out.extend(base)
    return out


def _quantize_freq(freq: float, dur: float) -> float:
    """루프 경계 위상 불연속을 없애기 위해 정수 주기로 주파수를 양자화한다."""
    cycles = max(1, round(freq * dur))
    return cycles / dur


def _apply_loop_crossfade(samples: list[float], xfade_sec: float = 0.12) -> list[float]:
    """루프 말단 샘플을 선두에 코사인 페이드로 블렌딩하여 팝/클릭을 제거한다."""
    xfade = min(len(samples) // 4, max(8, int(SAMPLE_RATE * xfade_sec)))
    if xfade <= 0:
        return samples
    n = len(samples)
    out = list(samples)
    for i in range(xfade):
        t = i / xfade
        w = 0.5 - 0.5 * math.cos(math.pi * t)
        out[i] = samples[n - xfade + i] * (1.0 - w) + samples[i] * w
    return out[: n - xfade] if n > xfade + _MIN_VALID_FRAMES else out


def _ambient_loop(
    dur: float,
    freqs: tuple[float, ...],
    amp: float = 0.12,
    lfo_cycles: int = 1,
    lfo_depth: float = 0.30,
    noise_amp: float = 0.0,
    smooth_alpha: float = 0.04,
    pulse_cycles: int = 0,
    pulse_amp: float = 0.0,
    pulse_freq: float = 0.0,
    shimmer_freqs: tuple[float, ...] = (),
    shimmer_amp: float = 0.0,
    wave_mode: str = "sine",
    seed: int = 100,
) -> list[float]:
    """정수 주기 패드와 필터링된 환경음을 결합한 무이음(seamless) 루프를 생성한다."""
    xfade_sec = 0.12
    total_dur = dur + xfade_sec
    n_total = int(SAMPLE_RATE * total_dur)
    q_freqs = tuple(_quantize_freq(f, dur) for f in freqs)
    q_shimmer = tuple(_quantize_freq(f, dur) for f in shimmer_freqs)
    q_pulse_f = _quantize_freq(pulse_freq, dur) if pulse_freq > 0.0 else 0.0
    rng = random.Random(seed)
    filtered_noise = 0.0
    raw: list[float] = []

    for i in range(n_total):
        sec = i / SAMPLE_RATE
        cyc = sec / dur
        lfo = (1.0 - lfo_depth * 0.5) + (lfo_depth * 0.5) * math.sin(math.tau * lfo_cycles * cyc)
        pad = 0.0
        for idx, f in enumerate(q_freqs):
            detune_phase = idx * 0.7
            pad += _osc(math.tau * f * sec + detune_phase, wave_mode)
        pad /= max(1, len(q_freqs))
        val = pad * amp * lfo

        if q_shimmer and shimmer_amp > 0.0:
            shim = 0.0
            for idx, f in enumerate(q_shimmer):
                gate = 0.5 + 0.5 * math.sin(math.tau * (idx + 1) * cyc + idx * 1.1)
                shim += math.sin(math.tau * f * sec) * (gate ** 2.2)
            val += (shim / len(q_shimmer)) * shimmer_amp

        if pulse_cycles > 0 and pulse_amp > 0.0 and q_pulse_f > 0.0:
            beat = 0.5 + 0.5 * math.sin(math.tau * pulse_cycles * cyc)
            env = beat ** 5.0
            val += math.sin(math.tau * q_pulse_f * sec) * env * pulse_amp

        if noise_amp > 0.0:
            filtered_noise += (rng.uniform(-1.0, 1.0) - filtered_noise) * smooth_alpha
            wind_lfo = 0.65 + 0.35 * math.sin(math.tau * 2 * cyc + 0.4)
            val += filtered_noise * noise_amp * wind_lfo

        raw.append(val)

    return _apply_loop_crossfade(raw, xfade_sec=xfade_sec)


def _synth_eat() -> list[float]:
    """아삭한 두 번의 씹는 소리."""
    return _mix_layers(
        [
            (0.0, _tone_sweep(300.0, 170.0, 0.07, amp=0.34, noise=0.70, seed=21, wave_mode="triangle")),
            (0.09, _tone_sweep(340.0, 190.0, 0.08, amp=0.36, noise=0.68, seed=22, wave_mode="triangle")),
        ],
        gain=0.95,
    )


def _synth_dead() -> list[float]:
    """전투 불능 시 하강하는 장엄한 단조 화음."""
    return _mix_layers(
        [
            (0.0, _chord_arpeggio([293.66, 261.63, 220.0, 146.83], 0.14, amp=0.32, wave_mode="triangle")),
            (0.18, _tone_sweep(110.0, 58.0, 0.52, amp=0.35, noise=0.10, seed=23, decay_pow=1.2)),
        ],
        gain=0.92,
    )


def _synth_error() -> list[float]:
    """불가/거부 피드백용 짧은 저음 이중 버즈."""
    first = _tone_sweep(220.0, 185.0, 0.075, amp=0.28, wave_mode="soft_square", decay_pow=1.2)
    second = _tone_sweep(185.0, 150.0, 0.095, amp=0.30, wave_mode="soft_square", decay_pow=1.2)
    return first + _silence(0.03) + second


def _synth_boss_roar() -> list[float]:
    """보스 등장/포효용 저역 그로울과 거친 노이즈."""
    return _mix_layers(
        [
            (0.0, _tone_sweep(118.0, 48.0, 0.62, amp=0.46, noise=0.42, seed=24, attack=0.05, decay_pow=1.0, wave_mode="soft_square")),
            (0.04, _tone_sweep(210.0, 74.0, 0.54, amp=0.28, noise=0.25, seed=25, attack=0.06, decay_pow=1.3, wave_mode="triangle")),
        ],
        gain=0.95,
    )


def _synth_victory() -> list[float]:
    """보스 전원 토벌/승리 팡파르."""
    return _mix_layers(
        [
            (0.0, _chord_arpeggio([523.25, 659.25, 783.99, 1046.50], 0.11, amp=0.34, wave_mode="triangle", overtone=0.22)),
            (0.38, _tone_sweep(523.25, 523.25, 0.42, amp=0.22, decay_pow=1.2)),
            (0.38, _tone_sweep(659.25, 659.25, 0.42, amp=0.20, decay_pow=1.2)),
            (0.38, _tone_sweep(783.99, 783.99, 0.42, amp=0.20, decay_pow=1.2)),
            (0.38, _tone_sweep(1046.50, 1046.50, 0.42, amp=0.22, decay_pow=1.2)),
        ],
        gain=0.95,
    )


def _synth_craft() -> list[float]:
    """제작대/모루 타격 느낌의 경쾌한 금속 이중음."""
    return _mix_layers(
        [
            (0.0, _tone_sweep(880.0, 760.0, 0.09, amp=0.28, noise=0.18, seed=26, wave_mode="triangle")),
            (0.0, _tone_sweep(1320.0, 1280.0, 0.14, amp=0.18, noise=0.0, seed=27)),
            (0.11, _tone_sweep(1046.5, 987.77, 0.12, amp=0.30, noise=0.12, seed=28, wave_mode="triangle")),
        ],
        gain=0.92,
    )


def _synth_upgrade() -> list[float]:
    """장비 강화 성공용 상승하는 대장간 차임."""
    return _mix_layers(
        [
            (0.0, _chord_arpeggio([392.0, 587.33, 783.99, 1174.66], 0.095, amp=0.32, overtone=0.25)),
            (0.0, _tone_sweep(196.0, 293.66, 0.34, amp=0.20, noise=0.08, seed=29, wave_mode="triangle")),
        ],
        gain=0.95,
    )


def _synth_waypoint() -> list[float]:
    """거점석 순간이동용 공명하는 아르페지오 시머."""
    return _mix_layers(
        [
            (0.0, _tone_sweep(329.63, 493.88, 0.32, amp=0.26, attack=0.04, decay_pow=1.4)),
            (0.07, _tone_sweep(493.88, 659.25, 0.32, amp=0.24, attack=0.04, decay_pow=1.4)),
            (0.14, _tone_sweep(659.25, 987.77, 0.36, amp=0.24, attack=0.04, decay_pow=1.5)),
        ],
        gain=0.92,
    )


def _synth_fishing_bite() -> list[float]:
    """수면 첨벙음과 밝은 입질 알림 이중음."""
    return _mix_layers(
        [
            (0.0, _tone_sweep(420.0, 680.0, 0.09, amp=0.28, noise=0.38, seed=31)),
            (0.06, _tone_sweep(987.77, 1020.0, 0.08, amp=0.28)),
            (0.15, _tone_sweep(1318.51, 1340.0, 0.11, amp=0.32)),
        ],
        gain=0.92,
    )


def _synth_harvest() -> list[float]:
    """잎 스치는 소리와 산뜻한 수확 플럭."""
    return _mix_layers(
        [
            (0.0, _tone_sweep(480.0, 260.0, 0.08, amp=0.22, noise=0.65, seed=32)),
            (0.02, _chord_arpeggio([349.23, 523.25], 0.075, amp=0.28, wave_mode="triangle")),
        ],
        gain=0.92,
    )


def _synth_milestone() -> list[float]:
    """개척 목표 달성용 따뜻한 화음 차임."""
    return _mix_layers(
        [
            (0.0, _chord_arpeggio([523.25, 659.25, 783.99, 1046.5], 0.10, amp=0.30, overtone=0.20)),
            (0.22, _tone_sweep(659.25, 659.25, 0.32, amp=0.18, decay_pow=1.4)),
            (0.22, _tone_sweep(1046.5, 1046.5, 0.32, amp=0.18, decay_pow=1.4)),
        ],
        gain=0.94,
    )


def _build_specs() -> dict[str, Callable[[], list[float]]]:
    """전체 29종 효과음 및 앰비언트 합성 명세 사전을 반환한다."""
    return {
        # 기존 효과음 12종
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
        "raid_horn": lambda: _tone_sweep(146.83, 138.59, 0.65, amp=0.44, noise=0.06, seed=9, wave_mode="triangle"),
        # 신규 효과음 11종
        "eat": _synth_eat,
        "dead": _synth_dead,
        "error": _synth_error,
        "boss_roar": _synth_boss_roar,
        "victory": _synth_victory,
        "craft": _synth_craft,
        "upgrade": _synth_upgrade,
        "waypoint": _synth_waypoint,
        "fishing_bite": _synth_fishing_bite,
        "harvest": _synth_harvest,
        "milestone": _synth_milestone,
        # 앰비언트 루프 6종 (정수 주기 + 코사인 크로스페이드로 무이음 루프)
        "ambient_meadow": lambda: _ambient_loop(
            3.5,
            (220.0, 277.18, 329.63, 440.0),
            amp=0.14,
            lfo_cycles=1,
            lfo_depth=0.28,
            noise_amp=0.05,
            smooth_alpha=0.03,
            seed=101,
        ),
        "ambient_forest": lambda: _ambient_loop(
            3.5,
            (146.83, 174.61, 220.0, 261.63),
            amp=0.13,
            lfo_cycles=1,
            lfo_depth=0.35,
            noise_amp=0.08,
            smooth_alpha=0.06,
            shimmer_freqs=(587.33, 659.25),
            shimmer_amp=0.02,
            wave_mode="triangle",
            seed=102,
        ),
        "ambient_mountain": lambda: _ambient_loop(
            3.5,
            (130.81, 196.0, 293.66, 392.0),
            amp=0.11,
            lfo_cycles=1,
            lfo_depth=0.38,
            noise_amp=0.14,
            smooth_alpha=0.025,
            seed=103,
        ),
        "ambient_crystal": lambda: _ambient_loop(
            3.5,
            (164.81, 246.94, 329.63, 369.99),
            amp=0.11,
            lfo_cycles=2,
            lfo_depth=0.30,
            shimmer_freqs=(659.25, 987.77, 1318.51),
            shimmer_amp=0.055,
            seed=104,
        ),
        "ambient_night": lambda: _ambient_loop(
            3.5,
            (110.0, 164.81, 196.0, 261.63),
            amp=0.11,
            lfo_cycles=1,
            lfo_depth=0.40,
            noise_amp=0.04,
            smooth_alpha=0.05,
            pulse_cycles=7,
            pulse_amp=0.025,
            pulse_freq=2200.0,
            seed=105,
        ),
        "ambient_boss": lambda: _ambient_loop(
            3.0,
            (82.41, 116.54, 155.56, 164.81),
            amp=0.16,
            lfo_cycles=2,
            lfo_depth=0.32,
            noise_amp=0.05,
            smooth_alpha=0.09,
            pulse_cycles=6,
            pulse_amp=0.14,
            pulse_freq=65.41,
            wave_mode="soft_square",
            seed=106,
        ),
    }


def ensure_audio_assets(cache_dir: Path | str) -> dict[str, Path]:
    """캐시 디렉터리에 모든 효과음/BGM WAV 를 생성(무결성·버전 확인 후 재사용)하고 경로 맵을 반환한다."""
    base = Path(cache_dir)
    base_resolved = _reject_symlink_cache_dir(base)
    marker_path = base / _VERSION_MARKER
    _reject_symlink_cache_file(marker_path, base_resolved)
    expected_ver = str(SYNTH_VERSION)
    version_match = _read_version_marker(marker_path) == expected_ver

    specs = _build_specs()
    paths: dict[str, Path] = {}
    all_reused = True
    for name, fn in specs.items():
        wav_path = base / f"{name}.wav"
        _reject_symlink_cache_file(wav_path, base_resolved)
        if not version_match or not _is_valid_wav(wav_path):
            _write_wav(wav_path, fn())
            all_reused = False
        paths[name] = wav_path

    if not version_match or not all_reused:
        _write_bytes_atomic(marker_path, f"{expected_ver}\n".encode("utf-8"))
    return paths
