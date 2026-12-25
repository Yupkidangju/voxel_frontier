"""결정론적 해시/노이즈/수학 헬퍼 (외부 C 확장 불필요).

Spec: spec.md §6 시드 기반 결정론적 월드 생성
"""

from __future__ import annotations

import hashlib
import math


def clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else (hi if value > hi else value)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def smoothstep(t: float) -> float:
    t = clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def floor_div_mod(coord: int, size: int) -> tuple[int, int]:
    """음수 좌표에서도 일관된 (청크 인덱스, 로컬 인덱스) 반환."""
    if isinstance(coord, int) and isinstance(size, int):
        return divmod(coord, size)
    chunk = math.floor(coord / size)
    local = coord - chunk * size
    return chunk, local


def deterministic_seed(raw_seed: str) -> int:
    """문자열 시드를 프로세스·OS와 무관한 결정론적 정수 시드([0, 999998])로 변환한다."""
    digest = hashlib.blake2b(raw_seed.encode("utf-8"), digest_size=4).digest()
    return int.from_bytes(digest, "big") % 999_999


def compute_ortho_ray_origin(
    cam_pos: tuple[float, float, float],
    cam_right: tuple[float, float, float],
    cam_up: tuple[float, float, float],
    mouse_x: float,
    mouse_y: float,
    fov: float,
) -> tuple[float, float, float]:
    """직교 카메라 마우스 레이 원점을 계산한다.

    Ursina mouse.x는 이미 window.aspect_ratio가 곱해진 UI 좌표계([-0.5*aspect, +0.5*aspect])이므로
    aspect_ratio를 중복 곱하지 않는다.
    """
    sx = mouse_x * fov
    sy = mouse_y * fov
    return (
        cam_pos[0] + cam_right[0] * sx + cam_up[0] * sy,
        cam_pos[1] + cam_right[1] * sx + cam_up[1] * sy,
        cam_pos[2] + cam_right[2] * sx + cam_up[2] * sy,
    )


def hash2i(x: int, z: int, seed: int) -> int:
    """빠르고 결정론적인 32-bit 정수 해시."""
    h = (x * 374761393 + z * 668265263 + seed * 1442695041) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return (h ^ (h >> 16)) & 0xFFFFFFFF


def hash2f(x: int, z: int, seed: int) -> float:
    """[0.0, 1.0) 범위의 결정론적 실수 해시."""
    return hash2i(x, z, seed) / 4294967296.0


def hash3f(x: int, y: int, z: int, seed: int) -> float:
    h = (x * 374761393 + y * 2246822519 + z * 668265263 + seed * 1442695041) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFFFFFF) / 4294967296.0


def _grad2(ix: int, iz: int, fx: float, fz: float, seed: int) -> float:
    h = hash2i(ix, iz, seed) & 7
    if h == 0:
        return fx + fz
    if h == 1:
        return -fx + fz
    if h == 2:
        return fx - fz
    if h == 3:
        return -fx - fz
    if h == 4:
        return fx * 1.4142
    if h == 5:
        return -fx * 1.4142
    if h == 6:
        return fz * 1.4142
    return -fz * 1.4142


def gradient_noise_2d(x: float, z: float, seed: int) -> float:
    """약 [-1.0, 1.0] 범위의 부드러운 2D 그라데이션 노이즈."""
    ix = math.floor(x)
    iz = math.floor(z)
    fx = x - ix
    fz = z - iz
    u = smoothstep(fx)
    v = smoothstep(fz)

    n00 = _grad2(ix, iz, fx, fz, seed)
    n10 = _grad2(ix + 1, iz, fx - 1.0, fz, seed)
    n01 = _grad2(ix, iz + 1, fx, fz - 1.0, seed)
    n11 = _grad2(ix + 1, iz + 1, fx - 1.0, fz - 1.0, seed)

    nx0 = lerp(n00, n10, u)
    nx1 = lerp(n01, n11, u)
    return clamp(lerp(nx0, nx1, v) * 0.85, -1.0, 1.0)


def fbm2d(x: float, z: float, seed: int, octaves: int = 4, lacunarity: float = 2.0, gain: float = 0.5) -> float:
    """프랙탈 브라운 운동(fBm) 2D 노이즈."""
    total = 0.0
    amp = 0.5
    freq = 1.0
    norm = 0.0
    for i in range(octaves):
        total += gradient_noise_2d(x * freq, z * freq, seed + i * 1013) * amp
        norm += amp
        freq *= lacunarity
        amp *= gain
    return total / norm if norm > 0.0 else 0.0


def normalize_2d(dx: float, dz: float) -> tuple[float, float]:
    if isinstance(dx, bool) or isinstance(dz, bool):
        return 0.0, 0.0
    if not isinstance(dx, (int, float)) or not isinstance(dz, (int, float)):
        return 0.0, 0.0
    try:
        fx = float(dx)
        fz = float(dz)
    except (TypeError, ValueError, OverflowError):
        return 0.0, 0.0
    if not (math.isfinite(fx) and math.isfinite(fz)):
        return 0.0, 0.0
    length = math.hypot(fx, fz)
    if not math.isfinite(length) or length < 1e-6:
        return 0.0, 0.0
    nx, nz = fx / length, fz / length
    if not (math.isfinite(nx) and math.isfinite(nz)):
        return 0.0, 0.0
    return nx, nz


def camera_to_world_move(forward: float, right: float, yaw_deg: float) -> tuple[float, float]:
    """쿼터뷰 직교 카메라 Yaw 기준 이동 벡터를 월드 (dx, dz)로 변환.

    Ursina/Panda3D `y-up-left` 좌표계에서 `yaw=0`은 `+Z` 방향, `right`는 `+X` 방향을 향한다.
    """
    rad = math.radians(yaw_deg)
    fwd_x = math.sin(rad)
    fwd_z = math.cos(rad)
    rgt_x = math.cos(rad)
    rgt_z = -math.sin(rad)
    wx = fwd_x * forward + rgt_x * right
    wz = fwd_z * forward + rgt_z * right
    mag = math.hypot(wx, wz)
    if mag > 1.0:
        wx /= mag
        wz /= mag
    return wx, wz
