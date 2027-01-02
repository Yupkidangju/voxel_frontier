"""순수 Python 기반 복셀풍 효과음 및 다중 바이옴/상황 앰비언트 루프 WAV 생성기.

Spec: DESIGN_DECISIONS.md ADR-005
Invariant: 외부 음원/엔진 의존성 없이 표준 라이브러리만으로 16-bit 모노 WAV 파일을 원자적으로 생성한다.
"""

from __future__ import annotations

from array import array
from collections.abc import Callable
import math
import os
from pathlib import Path
import random
import struct
import sys
import tempfile
import wave


SAMPLE_RATE = 22050
SYNTH_VERSION = 3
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


_WAV_BYTES_CACHE: dict[tuple[int, str], bytes] = {}


def _render_wav_bytes(samples: list[float]) -> bytes:
    """정규화 부동소수 샘플 목록을 16-bit 모노 PCM WAV 바이트열로 인코딩한다."""
    import io

    isfinite = math.isfinite
    pcm = array(
        "h",
        (
            int((1.0 if s > 1.0 else (-1.0 if s < -1.0 else s)) * 32767) if isfinite(s) else 0
            for s in samples
        ),
    )
    if sys.byteorder != "little":
        pcm.byteswap()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def _write_wav(path: Path, samples: list[float]) -> None:
    """정규화 부동소수 샘플 목록을 16-bit 모노 PCM WAV 파일로 원자적으로 저장한다."""
    _write_bytes_atomic(path, _render_wav_bytes(samples))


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


_WT_BITS = 10
_WT_SIZE = 1 << _WT_BITS  # 1024
_WT_FRAC_BITS = 16
_WT_MASK = (_WT_SIZE << _WT_FRAC_BITS) - 1
_WT_SCALE = (_WT_SIZE << _WT_FRAC_BITS) / float(SAMPLE_RATE)


def _make_wavetable(harmonics: tuple[tuple[int, float], ...]) -> list[float]:
    """배음 조합으로부터 정규화된 단일 주기 웨이브테이블(1024샘플)을 생성한다."""
    tbl = [0.0] * _WT_SIZE
    peak = 0.0
    for i in range(_WT_SIZE):
        theta = (math.tau * i) / _WT_SIZE
        val = 0.0
        for h, w in harmonics:
            val += math.sin(theta * h) * w
        tbl[i] = val
        av = abs(val)
        if av > peak:
            peak = av
    if peak > 1e-6:
        inv = 1.0 / peak
        for i in range(_WT_SIZE):
            tbl[i] *= inv
    return tbl


_WT_PAD = _make_wavetable(((1, 1.0), (2, 0.28), (3, 0.09), (4, 0.03)))
_WT_PLUCK = _make_wavetable(((1, 1.0), (2, 0.46), (3, 0.24), (4, 0.12), (5, 0.05)))
_WT_BELL = _make_wavetable(((1, 1.0), (2, 0.14), (3, 0.34), (5, 0.16), (6, 0.06)))
_WT_BASS = _make_wavetable(((1, 1.0), (2, 0.38), (3, 0.14)))
_WT_STRINGS = _make_wavetable(((1, 1.0), (2, 0.52), (3, 0.30), (4, 0.18), (5, 0.10), (6, 0.06)))

_WAVETABLES: dict[str, list[float]] = {
    "pad": _WT_PAD,
    "pluck": _WT_PLUCK,
    "bell": _WT_BELL,
    "bass": _WT_BASS,
    "strings": _WT_STRINGS,
}


def _midi_hz(midi: float) -> float:
    return 440.0 * (2.0 ** ((midi - 69.0) / 12.0))


def _add_note_wrap(
    buf: list[float],
    n_total: int,
    start_idx: int,
    dur_samples: int,
    freq: float,
    amp: float,
    wt: list[float],
    *,
    attack_sec: float = 0.015,
    decay_rate: float = 2.8,
    release_sec: float = 0.08,
    phase_init: int = 0,
) -> None:
    """단일 음표를 무이음 루프 버퍼에 wrap-around 가산한다 (초월함수 없는 고속 루프)."""
    if dur_samples <= 0 or amp <= 0.0 or freq <= 0.0:
        return
    atk_n = max(1, min(dur_samples // 2, int(attack_sec * SAMPLE_RATE)))
    rel_n = max(1, min(dur_samples - atk_n, int(release_sec * SAMPLE_RATE)))
    body_n = max(0, dur_samples - atk_n - rel_n)
    inc = int(freq * _WT_SCALE)
    if inc <= 0:
        return
    decay_mul = math.exp(-decay_rate / SAMPLE_RATE) if decay_rate > 0.0 else 1.0
    mask = _WT_MASK
    shift = _WT_FRAC_BITS
    phase = phase_init & mask
    pos = start_idx % n_total

    # 1) Attack ramp
    atk_step = amp / atk_n
    env = 0.0
    for _ in range(atk_n):
        env += atk_step
        buf[pos] += wt[phase >> shift] * env
        phase = (phase + inc) & mask
        pos += 1
        if pos == n_total:
            pos = 0

    # 2) Exponential sustain/decay body
    for _ in range(body_n):
        buf[pos] += wt[phase >> shift] * env
        env *= decay_mul
        phase = (phase + inc) & mask
        pos += 1
        if pos == n_total:
            pos = 0

    # 3) Smooth release to zero
    rel_step = env / rel_n
    for _ in range(rel_n):
        env -= rel_step
        if env < 0.0:
            env = 0.0
        buf[pos] += wt[phase >> shift] * env
        phase = (phase + inc) & mask
        pos += 1
        if pos == n_total:
            pos = 0


def _add_drum_wrap(
    buf: list[float],
    n_total: int,
    start_idx: int,
    f0: float,
    f1: float,
    dur_sec: float,
    amp: float,
) -> None:
    """보스/리듬 트랙용 피치 스윕 킥·탐 타악음을 버퍼에 wrap-around 가산한다."""
    n = max(1, int(dur_sec * SAMPLE_RATE))
    wt = _WT_BASS
    mask = _WT_MASK
    shift = _WT_FRAC_BITS
    phase = 0
    pos = start_idx % n_total
    inc0 = f0 * _WT_SCALE
    inc1 = f1 * _WT_SCALE
    inc_delta = (inc1 - inc0) / n
    inc_f = inc0
    decay_mul = math.exp(-10.0 / (dur_sec * SAMPLE_RATE))
    env = amp
    for i in range(n):
        fade = 1.0 if i > 16 else (i / 16.0)
        buf[pos] += wt[phase >> shift] * (env * fade)
        env *= decay_mul
        phase = (phase + int(inc_f)) & mask
        inc_f += inc_delta
        pos += 1
        if pos == n_total:
            pos = 0


def _add_chord_pad_wrap(
    buf: list[float],
    n_total: int,
    start_idx: int,
    dur_samples: int,
    freqs: tuple[float, ...],
    amp: float,
    wt: list[float],
    *,
    attack_sec: float = 0.35,
    decay_rate: float = 0.45,
    release_sec: float = 0.45,
) -> None:
    """화음 패드를 단일 패스(2샘플 보간)로 합산해 저주파 따뜻함은 유지하면서 생성 속도를 4배 높인다."""
    if dur_samples < 4 or amp <= 0.0 or not freqs:
        return
    n_pairs = dur_samples // 2
    atk_n = max(1, min(n_pairs // 2, int(attack_sec * SAMPLE_RATE) // 2))
    rel_n = max(1, min(n_pairs - atk_n, int(release_sec * SAMPLE_RATE) // 2))
    body_n = max(0, n_pairs - atk_n - rel_n)
    per_v = amp / len(freqs)
    mask = _WT_MASK
    shift = _WT_FRAC_BITS
    # 2샘플 단위 위상 증가량
    incs = [int(f * _WT_SCALE * 2.0) for f in freqs]
    phases = [(i * 17000) & mask for i in range(len(freqs))]
    n_voices = len(incs)
    decay_mul = math.exp(-decay_rate * 2.0 / SAMPLE_RATE) if decay_rate > 0.0 else 1.0
    pos = start_idx % n_total
    prev_val = 0.0

    def _step_voices() -> float:
        s = 0.0
        for vi in range(n_voices):
            p = phases[vi]
            s += wt[p >> shift]
            phases[vi] = (p + incs[vi]) & mask
        return s

    # 1) Attack
    atk_step = per_v / atk_n
    env = 0.0
    for _ in range(atk_n):
        env += atk_step
        cur = _step_voices() * env
        buf[pos] += 0.5 * (prev_val + cur)
        pos += 1
        if pos == n_total:
            pos = 0
        buf[pos] += cur
        pos += 1
        if pos == n_total:
            pos = 0
        prev_val = cur

    # 2) Sustain/decay
    for _ in range(body_n):
        cur = _step_voices() * env
        env *= decay_mul
        buf[pos] += 0.5 * (prev_val + cur)
        pos += 1
        if pos == n_total:
            pos = 0
        buf[pos] += cur
        pos += 1
        if pos == n_total:
            pos = 0
        prev_val = cur

    # 3) Release
    rel_step = env / rel_n
    for _ in range(rel_n):
        env -= rel_step
        if env < 0.0:
            env = 0.0
        cur = _step_voices() * env
        buf[pos] += 0.5 * (prev_val + cur)
        pos += 1
        if pos == n_total:
            pos = 0
        buf[pos] += cur
        pos += 1
        if pos == n_total:
            pos = 0
        prev_val = cur


def _music_loop(
    *,
    bar_sec: float,
    chords: tuple[tuple[int, ...], ...],
    bass_notes: tuple[int | None, ...],
    arp_pattern: tuple[int | None, ...],
    melody: tuple[tuple[float, int, float, float], ...],
    pad_amp: float = 0.055,
    pad_wave: str = "pad",
    bass_amp: float = 0.085,
    bass_steps_per_bar: int = 2,
    arp_amp: float = 0.055,
    arp_wave: str = "pluck",
    arp_decay: float = 4.2,
    mel_amp: float = 0.085,
    mel_wave: str = "pluck",
    mel_decay: float = 3.2,
    drum_steps: tuple[tuple[float, float, float, float], ...] = (),
    breeze_amp: float = 0.0,
    seed: int = 100,
) -> list[float]:
    """다마디 코드 진행·저역 베이스·부드러운 패드 스웰·아르페지오/멜로디·여백으로 구성된 무이음 BGM 루프를 합성한다."""
    num_bars = len(chords)
    dur = bar_sec * num_bars
    n_total = max(_MIN_VALID_FRAMES + 16, int(round(dur * SAMPLE_RATE)))
    buf = [0.0] * n_total

    wt_pad = _WAVETABLES.get(pad_wave, _WT_PAD)
    wt_arp = _WAVETABLES.get(arp_wave, _WT_PLUCK)
    wt_mel = _WAVETABLES.get(mel_wave, _WT_PLUCK)
    wt_bass = _WT_BASS

    bar_samples = n_total / num_bars
    steps_per_bar = max(1, len(arp_pattern))
    step_samples = bar_samples / steps_per_bar

    for bar_idx, chord in enumerate(chords):
        bar_start = int(round(bar_idx * bar_samples))

        # 1) 부드럽게 숨 쉬는 코드 패드 (단일 패스 보간 합산으로 '뚜~' 평탄 드론 제거 + 고속 생성)
        if pad_amp > 0.0 and chord:
            pad_len = int(round(bar_samples * 0.92))
            _add_chord_pad_wrap(
                buf,
                n_total,
                bar_start,
                pad_len,
                tuple(_midi_hz(m) for m in chord),
                pad_amp,
                wt_pad,
                attack_sec=min(0.42, bar_sec * 0.25),
                decay_rate=0.45,
                release_sec=min(0.55, bar_sec * 0.30),
            )

        # 2) 따뜻한 저역 베이스 펄스 (마디 내 호흡감 있는 리듬)
        b_midi = bass_notes[bar_idx] if bar_idx < len(bass_notes) else None
        if bass_amp > 0.0 and b_midi is not None:
            b_step_len = bar_samples / max(1, bass_steps_per_bar)
            b_note_len = int(round(b_step_len * 0.72))
            for bs in range(bass_steps_per_bar):
                accent = 1.0 if bs == 0 else (0.76 if bs % 2 == 0 else 0.58)
                b_start = int(round(bar_idx * bar_samples + bs * b_step_len))
                _add_note_wrap(
                    buf,
                    n_total,
                    b_start,
                    b_note_len,
                    _midi_hz(b_midi),
                    bass_amp * accent,
                    wt_bass,
                    attack_sec=0.018,
                    decay_rate=2.6,
                    release_sec=0.08,
                )

        # 3) 코드 톤 아르페지오/플럭 (None 스텝은 자연스러운 쉼표)
        if arp_amp > 0.0 and chord:
            arp_len = int(round(step_samples * 1.25))
            for s_idx, degree in enumerate(arp_pattern):
                if degree is None:
                    continue
                oct_shift = 12 * (degree // len(chord))
                midi = chord[degree % len(chord)] + oct_shift
                accent = 1.0 if s_idx % 2 == 0 else 0.78
                a_start = int(round(bar_idx * bar_samples + s_idx * step_samples))
                _add_note_wrap(
                    buf,
                    n_total,
                    a_start,
                    arp_len,
                    _midi_hz(midi),
                    arp_amp * accent,
                    wt_arp,
                    attack_sec=0.008,
                    decay_rate=arp_decay,
                    release_sec=0.09,
                )

    # 4) 독립 프레이즈 멜로디 (beat_offset, midi, dur_beats, vel_scale) — 4박=1마디 기준
    beat_samples = bar_samples / 4.0
    if mel_amp > 0.0:
        for beat_pos, midi, dur_beats, vel in melody:
            m_start = int(round(beat_pos * beat_samples))
            m_len = int(round(dur_beats * beat_samples))
            _add_note_wrap(
                buf,
                n_total,
                m_start,
                m_len,
                _midi_hz(midi),
                mel_amp * vel,
                wt_mel,
                attack_sec=0.012,
                decay_rate=mel_decay,
                release_sec=0.12,
            )

    # 5) 선택적 리듬 타악음 (보스전 등)
    for beat_pos, f0, f1, vel in drum_steps:
        d_start = int(round(beat_pos * beat_samples))
        _add_drum_wrap(buf, n_total, d_start, f0, f1, 0.14, vel)

    # 6) 극히 부드러운 산들바람/대기 질감 (저대역 필터링, 완만한 호흡)
    if breeze_amp > 0.0:
        rng = random.Random(seed)
        lp = 0.0
        alpha = 0.025
        # 64샘플 단위로 저역 노이즈를 보간해 고속 생성
        step_blk = 16
        lfo_scale = math.tau * 2.0 / n_total
        for base_i in range(0, n_total, step_blk):
            end_i = min(n_total, base_i + step_blk)
            env = breeze_amp * (0.45 + 0.55 * (0.5 - 0.5 * math.cos(base_i * lfo_scale)))
            lp += (rng.uniform(-1.0, 1.0) - lp) * (alpha * 4.0)
            v = lp * env
            for j in range(base_i, end_i):
                buf[j] += v

    # 소프트 클리핑 및 안전 헤드룸 정규화
    peak = 0.0
    for s in buf:
        av = abs(s)
        if av > peak:
            peak = av
    if peak > 0.42:
        scale = 0.42 / peak
        for i in range(n_total):
            buf[i] *= scale
    return buf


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


def _synth_boss_slam() -> list[float]:
    """보스 AoE 강타/충격파용 저역 피치 드롭과 저역 통과 서브 텀프 노이즈."""
    dur = 0.52
    n_noise = max(1, int(SAMPLE_RATE * 0.32))
    rng = random.Random(41)
    lp = 0.0
    thump_noise: list[float] = []
    for i in range(n_noise):
        t = i / max(1, n_noise - 1)
        white = rng.uniform(-1.0, 1.0)
        lp += 0.08 * (white - lp)
        env = min(1.0, t / 0.012) * ((1.0 - t) ** 1.7)
        thump_noise.append(lp * env * 1.15)
    return _mix_layers(
        [
            (0.0, _tone_sweep(135.0, 36.0, dur, amp=0.62, noise=0.0, seed=42, attack=0.012, decay_pow=1.35, wave_mode="triangle")),
            (0.0, _tone_sweep(190.0, 48.0, 0.34, amp=0.34, noise=0.0, seed=43, attack=0.008, decay_pow=2.0, wave_mode="soft_square")),
            (0.0, thump_noise),
        ],
        gain=0.95,
    )


def _synth_crit_hit() -> list[float]:
    """치명타 적중용 선명한 고역 금속성 스냅과 배음 핑."""
    n_tick = max(1, int(SAMPLE_RATE * 0.042))
    rng = random.Random(44)
    prev = 0.0
    snap_noise: list[float] = []
    for i in range(n_tick):
        t = i / max(1, n_tick - 1)
        cur = rng.uniform(-1.0, 1.0)
        hp = (cur - prev) * 0.5
        prev = cur
        env = min(1.0, t / 0.04) * ((1.0 - t) ** 2.1)
        snap_noise.append(hp * env * 0.62)
    return _mix_layers(
        [
            (0.0, _tone_sweep(1180.0, 420.0, 0.14, amp=0.44, noise=0.0, seed=45, attack=0.006, decay_pow=2.3, wave_mode="triangle")),
            (0.0, _tone_sweep(2360.0, 1480.0, 0.12, amp=0.30, noise=0.0, seed=46, attack=0.004, decay_pow=2.6, wave_mode="sine")),
            (0.0, _tone_sweep(3540.0, 2600.0, 0.09, amp=0.18, noise=0.0, seed=47, attack=0.003, decay_pow=3.0, wave_mode="sine")),
            (0.0, snap_noise),
        ],
        gain=0.95,
    )


def _build_specs() -> dict[str, Callable[[], list[float]]]:
    """전체 31종 효과음 및 앰비언트 합성 명세 사전을 반환한다."""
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
        # 전용 전투 효과음 2종
        "boss_slam": _synth_boss_slam,
        "crit_hit": _synth_crit_hit,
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
        # 앰비언트 BGM 루프 6종 (다마디 코드 진행·아르페지오·멜로디·여백의 무이음 음악 루프)
        "ambient_meadow": lambda: _music_loop(
            # 밝은 목가적 모험 (C장조 I-V-vi-IV / I-V-IV-V, 8마디 16.0s)
            bar_sec=2.0,
            chords=(
                (60, 64, 67),  # C
                (55, 59, 62),  # G
                (57, 60, 64),  # Am
                (53, 57, 60),  # F
                (60, 64, 67),  # C
                (55, 59, 62),  # G
                (53, 57, 60),  # F
                (55, 59, 62),  # G
            ),
            bass_notes=(48, 43, 45, 41, 48, 43, 41, 43),
            arp_pattern=(0, 1, 2, None, 1, 2, 3, None),
            melody=(
                # 마디 1~2 (C -> G)
                (0.0, 76, 1.0, 0.95), (1.0, 79, 1.0, 0.90), (2.0, 81, 1.5, 1.00), (3.5, 79, 0.5, 0.78),
                (4.0, 76, 1.0, 0.92), (5.0, 74, 1.5, 0.85), (6.5, 71, 1.0, 0.75),
                # 마디 3~4 (Am -> F, 여백 포함)
                (8.0, 72, 1.0, 0.90), (9.0, 76, 1.0, 0.92), (10.0, 79, 1.5, 0.96),
                (12.0, 77, 1.0, 0.90), (13.0, 76, 1.0, 0.86), (14.0, 72, 1.5, 0.80),
                # 마디 5~6 (C -> G)
                (16.0, 79, 1.0, 0.95), (17.0, 81, 1.0, 0.98), (18.0, 84, 1.5, 1.00), (19.5, 81, 0.5, 0.82),
                (20.0, 79, 1.5, 0.92), (21.5, 76, 1.0, 0.85), (22.5, 74, 1.0, 0.80),
                # 마디 7~8 (F -> G, 마무리 해결)
                (24.0, 72, 1.0, 0.88), (25.0, 74, 1.0, 0.90), (26.0, 76, 1.5, 0.92),
                (28.0, 74, 1.5, 0.88), (29.5, 71, 1.5, 0.78),
            ),
            pad_amp=0.050,
            pad_wave="pad",
            bass_amp=0.085,
            bass_steps_per_bar=2,
            arp_amp=0.055,
            arp_wave="pluck",
            arp_decay=4.2,
            mel_amp=0.095,
            mel_wave="pluck",
            mel_decay=3.0,
            breeze_amp=0.012,
            seed=101,
        ),
        "ambient_forest": lambda: _music_loop(
            # 신비로운 숲길 (D 도리안 Dm-C-Bb-Am / Dm-F-Gm-Am, 8마디 16.0s)
            bar_sec=2.0,
            chords=(
                (50, 53, 57),  # Dm
                (48, 52, 55),  # C
                (46, 50, 53),  # Bb
                (45, 48, 52),  # Am
                (50, 53, 57),  # Dm
                (53, 57, 60),  # F
                (55, 58, 62),  # Gm
                (57, 60, 64),  # Am
            ),
            bass_notes=(38, 36, 34, 33, 38, 41, 43, 45),
            arp_pattern=(0, None, 1, 2, None, 2, 1, None),
            melody=(
                (0.5, 69, 1.5, 0.90), (2.0, 72, 1.0, 0.92), (3.0, 74, 1.0, 0.95),
                (4.0, 72, 1.5, 0.88), (6.0, 67, 1.5, 0.80),
                (8.5, 69, 1.0, 0.86), (9.5, 70, 1.5, 0.92), (11.0, 69, 1.0, 0.84),
                (12.5, 64, 2.0, 0.80),
                (16.0, 74, 1.5, 0.95), (17.5, 76, 0.5, 0.85), (18.0, 77, 1.5, 0.98),
                (20.0, 76, 1.0, 0.90), (21.0, 72, 1.5, 0.86),
                (24.0, 74, 1.0, 0.90), (25.0, 70, 1.5, 0.86), (27.0, 69, 1.0, 0.82),
                (28.5, 67, 1.5, 0.80), (30.0, 64, 1.5, 0.75),
            ),
            pad_amp=0.048,
            pad_wave="pad",
            bass_amp=0.075,
            bass_steps_per_bar=2,
            arp_amp=0.052,
            arp_wave="pluck",
            arp_decay=4.8,
            mel_amp=0.088,
            mel_wave="bell",
            mel_decay=2.8,
            breeze_amp=0.020,
            seed=102,
        ),
        "ambient_mountain": lambda: _music_loop(
            # 광활한 고산·설원 (G장조/E단조 5도 화성 G-D-Em-C / G-D-C-D, 8마디 16.0s)
            bar_sec=2.0,
            chords=(
                (55, 62, 67),  # G5
                (50, 57, 62),  # D5
                (52, 59, 64),  # Em5
                (48, 55, 60),  # C5
                (55, 62, 67),  # G5
                (50, 57, 62),  # D5
                (48, 55, 60),  # C5
                (50, 57, 62),  # D5
            ),
            bass_notes=(43, 38, 40, 36, 43, 38, 36, 38),
            arp_pattern=(0, None, None, 1, None, 2, None, None),
            melody=(
                (0.0, 74, 2.0, 0.92), (2.0, 79, 1.5, 0.96),
                (4.0, 78, 1.5, 0.90), (6.0, 74, 1.5, 0.82),
                (8.0, 71, 2.0, 0.88), (10.5, 74, 1.5, 0.84),
                (12.0, 72, 2.5, 0.86),
                (16.0, 79, 2.0, 0.98), (18.0, 83, 1.5, 1.00),
                (20.0, 81, 1.5, 0.92), (22.0, 78, 1.5, 0.84),
                (24.0, 76, 1.5, 0.88), (26.0, 74, 1.5, 0.84),
                (28.0, 74, 2.5, 0.86),
            ),
            pad_amp=0.058,
            pad_wave="strings",
            bass_amp=0.080,
            bass_steps_per_bar=1,
            arp_amp=0.045,
            arp_wave="bell",
            arp_decay=2.6,
            mel_amp=0.088,
            mel_wave="pad",
            mel_decay=1.8,
            breeze_amp=0.028,
            seed=103,
        ),
        "ambient_crystal": lambda: _music_loop(
            # 영롱한 고대 수정지대 (E 리디안 Emaj7-F#-G#m7-B / Emaj7-C#m7-A-B, 8마디 14.4s)
            bar_sec=1.8,
            chords=(
                (64, 68, 71, 75),  # Emaj7
                (66, 70, 73),      # F#
                (68, 71, 75),      # G#m
                (59, 63, 66),      # B
                (64, 68, 71, 75),  # Emaj7
                (61, 64, 68),      # C#m
                (57, 61, 64),      # A
                (59, 63, 66),      # B
            ),
            bass_notes=(40, 42, 44, 47, 40, 37, 45, 47),
            arp_pattern=(0, 2, 1, 3, None, 2, 3, None),
            melody=(
                (0.0, 83, 1.5, 0.90), (2.0, 87, 1.5, 0.94),
                (4.0, 85, 1.5, 0.88), (6.0, 82, 1.5, 0.82),
                (8.5, 83, 1.5, 0.92), (10.5, 87, 1.0, 0.86),
                (12.0, 83, 2.0, 0.84),
                (16.0, 88, 1.5, 0.96), (18.0, 87, 1.0, 0.90),
                (20.0, 85, 1.5, 0.90), (22.0, 80, 1.5, 0.82),
                (24.0, 81, 1.5, 0.88), (26.0, 83, 1.5, 0.90),
                (28.0, 78, 2.0, 0.84),
            ),
            pad_amp=0.044,
            pad_wave="pad",
            bass_amp=0.070,
            bass_steps_per_bar=2,
            arp_amp=0.058,
            arp_wave="bell",
            arp_decay=3.6,
            mel_amp=0.082,
            mel_wave="bell",
            mel_decay=2.4,
            breeze_amp=0.008,
            seed=104,
        ),
        "ambient_night": lambda: _music_loop(
            # 고요하고 긴장감 있는 밤 (A단조 Am-Fmaj7-Dm-Em / Am-G-F-E, 8마디 16.0s)
            bar_sec=2.0,
            chords=(
                (57, 60, 64),  # Am
                (53, 57, 60),  # F
                (50, 53, 57),  # Dm
                (52, 55, 59),  # Em
                (57, 60, 64),  # Am
                (55, 59, 62),  # G
                (53, 57, 60),  # F
                (52, 56, 59),  # E
            ),
            bass_notes=(45, 41, 38, 40, 45, 43, 41, 40),
            arp_pattern=(0, None, 2, None, 1, None, None, None),
            melody=(
                (0.5, 76, 1.5, 0.82), (2.5, 72, 1.5, 0.78),
                (4.5, 74, 2.0, 0.84),
                (8.5, 72, 1.5, 0.82), (10.5, 69, 1.5, 0.76),
                (12.5, 71, 2.0, 0.78),
                (16.5, 76, 1.0, 0.84), (17.5, 79, 1.5, 0.88),
                (20.0, 74, 2.0, 0.82),
                (24.5, 72, 1.5, 0.80), (26.5, 71, 1.5, 0.78),
                (28.5, 68, 2.0, 0.82),
            ),
            pad_amp=0.042,
            pad_wave="pad",
            bass_amp=0.072,
            bass_steps_per_bar=1,
            arp_amp=0.044,
            arp_wave="bell",
            arp_decay=4.4,
            mel_amp=0.078,
            mel_wave="bell",
            mel_decay=3.2,
            breeze_amp=0.015,
            seed=105,
        ),
        "ambient_boss": lambda: _music_loop(
            # 박진감 있는 보스 전투 (E단조 Em-C-D-B / Em-G-Am-B, 8마디 12.8s @ 150 BPM)
            bar_sec=1.6,
            chords=(
                (52, 55, 59),  # Em
                (48, 52, 55),  # C
                (50, 54, 57),  # D
                (47, 51, 54),  # B
                (52, 55, 59),  # Em
                (55, 59, 62),  # G
                (57, 60, 64),  # Am
                (59, 63, 66),  # B
            ),
            bass_notes=(40, 36, 38, 35, 40, 43, 45, 47),
            arp_pattern=(0, 2, 1, 2, 0, 2, 3, 2),
            melody=(
                # 마디 1~4
                (0.0, 76, 0.75, 1.00), (1.0, 79, 0.75, 0.96), (2.0, 78, 1.0, 0.94), (3.0, 76, 0.75, 0.90),
                (4.0, 72, 1.25, 0.94), (5.5, 74, 0.5, 0.86), (6.0, 76, 1.5, 0.96),
                (8.0, 74, 1.0, 0.92), (9.0, 78, 1.0, 0.96), (10.0, 81, 1.5, 1.00),
                (12.0, 79, 0.75, 0.92), (13.0, 78, 0.75, 0.92), (14.0, 75, 1.5, 0.96),
                # 마디 5~8
                (16.0, 76, 0.75, 1.00), (17.0, 79, 0.75, 0.96), (18.0, 83, 1.25, 1.00), (19.5, 81, 0.5, 0.88),
                (20.0, 79, 1.25, 0.96), (21.5, 76, 0.5, 0.86), (22.0, 74, 1.5, 0.92),
                (24.0, 76, 0.75, 0.94), (25.0, 79, 0.75, 0.96), (26.0, 81, 1.5, 1.00),
                (28.0, 79, 0.75, 0.94), (29.0, 78, 0.75, 0.94), (30.0, 75, 1.5, 0.98),
            ),
            pad_amp=0.050,
            pad_wave="strings",
            bass_amp=0.115,
            bass_steps_per_bar=4,
            arp_amp=0.058,
            arp_wave="pluck",
            arp_decay=6.0,
            mel_amp=0.105,
            mel_wave="strings",
            mel_decay=3.6,
            drum_steps=tuple(
                step
                for bar in range(8)
                for step in (
                    (bar * 4.0 + 0.0, 128.0, 44.0, 0.17),
                    (bar * 4.0 + 1.5, 110.0, 48.0, 0.11),
                    (bar * 4.0 + 2.0, 155.0, 62.0, 0.14),
                    (bar * 4.0 + 3.0, 120.0, 44.0, 0.15),
                )
            ),
            breeze_amp=0.0,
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
            cache_key = (SYNTH_VERSION, name)
            wav_bytes = _WAV_BYTES_CACHE.get(cache_key)
            if wav_bytes is None:
                wav_bytes = _render_wav_bytes(fn())
                _WAV_BYTES_CACHE[cache_key] = wav_bytes
            _write_bytes_atomic(wav_path, wav_bytes)
            all_reused = False
        paths[name] = wav_path

    if not version_match or not all_reused:
        _write_bytes_atomic(marker_path, f"{expected_ver}\n".encode("utf-8"))
    return paths
