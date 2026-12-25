"""인라인 GLSL 130 지형·수면 셰이더 및 스텁 안전 Panda3D 렌더 상태 유틸리티.

Spec: PROJECT.md §5.6, F9 & F11
Invariant: 모듈 최상위에서 ursina/panda3d를 import하지 않는다(지연 임포트로 스텁 격리 유지).
"""

from __future__ import annotations

import math
from typing import Any, Sequence

from voxel_frontier.world.physics import WATER_WAVE_PARAMS


MAX_SHADER_POINT_LIGHTS = 6
DEFAULT_FOG_DENSITY: tuple[float, float] = (56.0, 118.0)
DEFAULT_RADIAL_FOG_RANGE: tuple[float, float] = (34.0, 68.0)
POINT_LIGHT_ATTENUATION: tuple[float, float, float] = (1.0, 0.08, 0.028)

# WATER_WAVE_PARAMS의 각주파수(1.65, 2.25) 및 셰이더 구름/리플 주파수의 정확한 공배수 주기
# 1.65 * P = 110 * tau, 2.25 * P = 150 * tau, 0.03 * P = 2 * tau
SHADER_TIME_PERIOD: float = 400.0 * math.pi / 3.0


def _wave_constants() -> tuple[float, float, float, float, float, float, float, float]:
    """physics.WATER_WAVE_PARAMS에서 2중 사인파 계수를 안전하게 추출한다."""
    w1 = WATER_WAVE_PARAMS[0] if len(WATER_WAVE_PARAMS) > 0 else (0.045, 0.62, 0.36, 1.65)
    w2 = WATER_WAVE_PARAMS[1] if len(WATER_WAVE_PARAMS) > 1 else (0.028, -0.44, 0.78, 2.25)
    return (
        float(w1[0]),
        float(w1[1]),
        float(w1[2]),
        float(w1[3]),
        float(w2[0]),
        float(w2[1]),
        float(w2[2]),
        float(w2[3]),
    )


_W1_AMP, _W1_KX, _W1_KZ, _W1_OM, _W2_AMP, _W2_KX, _W2_KZ, _W2_OM = _wave_constants()


TERRAIN_VERTEX_GLSL: str = """#version 130
uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_ModelMatrix;

in vec4 p3d_Vertex;
in vec3 p3d_Normal;
in vec4 p3d_Color;
in vec2 p3d_MultiTexCoord0;

out vec3 v_world_pos;
out vec3 v_normal;
out vec4 v_color;
out vec2 v_uv;

void main() {
    vec4 wp = p3d_ModelMatrix * p3d_Vertex;
    v_world_pos = wp.xyz;
    vec3 wn = mat3(p3d_ModelMatrix) * p3d_Normal;
    v_normal = wn / max(length(wn), 0.0001);
    v_color = p3d_Color;
    v_uv = p3d_MultiTexCoord0;
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
}
"""


TERRAIN_FRAGMENT_GLSL: str = """#version 130
uniform sampler2D p3d_Texture0;
uniform mat4 p3d_ViewMatrixInverse;

uniform float u_time;
uniform vec3 u_sun_dir;
uniform vec3 u_sun_color;
uniform vec3 u_sky_ambient;
uniform vec3 u_ground_ambient;
uniform vec3 u_fog_color;
uniform vec3 u_fog_range;
uniform vec3 u_player_pos;
uniform float u_cloud_strength;

uniform vec4 u_pl_pos0;
uniform vec4 u_pl_col0;
uniform vec4 u_pl_pos1;
uniform vec4 u_pl_col1;
uniform vec4 u_pl_pos2;
uniform vec4 u_pl_col2;
uniform vec4 u_pl_pos3;
uniform vec4 u_pl_col3;
uniform vec4 u_pl_pos4;
uniform vec4 u_pl_col4;
uniform vec4 u_pl_pos5;
uniform vec4 u_pl_col5;

in vec3 v_world_pos;
in vec3 v_normal;
in vec4 v_color;
in vec2 v_uv;

out vec4 frag_color;

vec3 eval_point_light(vec4 pl_pos, vec4 pl_col, vec3 wp, vec3 n) {
    float max_r = pl_pos.w;
    if (max_r <= 0.001 || pl_col.w <= 0.001) {
        return vec3(0.0);
    }
    vec3 diff = pl_pos.xyz - wp;
    float dist2 = dot(diff, diff);
    float max_r2 = max_r * max_r;
    if (dist2 >= max_r2) {
        return vec3(0.0);
    }
    float dist = sqrt(max(dist2, 0.0001));
    vec3 ldir = diff / dist;
    float atten = 1.0 / (1.0 + 0.08 * dist + 0.028 * dist2);
    float edge = clamp(1.0 - dist / max_r, 0.0, 1.0);
    float wrap_ndl = max(dot(n, ldir), 0.22);
    return pl_col.rgb * (pl_col.w * atten * edge * edge * wrap_ndl);
}

void main() {
    vec4 tex = texture(p3d_Texture0, v_uv);
    vec3 albedo = tex.rgb * v_color.rgb;
    vec3 n = v_normal / max(length(v_normal), 0.0001);
    vec3 sun_d = u_sun_dir / max(length(u_sun_dir), 0.0001);

    // 반구 하늘/지면 환경광
    float hemi = clamp(n.y * 0.5 + 0.5, 0.0, 1.0);
    vec3 ambient = mix(u_ground_ambient, u_sky_ambient, hemi);

    // 흐르는 절차적 구름 그림자 (고품질 모드)
    float cloud_shadow = 1.0;
    if (u_cloud_strength > 0.001) {
        vec2 cp = v_world_pos.xz * 0.042 + vec2(u_time * 0.03, u_time * 0.015);
        float c1 = sin(cp.x) * cos(cp.y);
        float c2 = sin(cp.x * 1.9 - cp.y * 1.3 + 1.4) * 0.5;
        float cmask = smoothstep(0.18, 0.82, (c1 + c2) * 0.5 + 0.5);
        float up_factor = clamp(n.y * 0.75 + 0.25, 0.0, 1.0);
        cloud_shadow = 1.0 - cmask * 0.24 * u_cloud_strength * up_factor;
    }

    // 태양광 난반사
    float ndl = max(dot(n, sun_d), 0.0);
    vec3 sun_lit = u_sun_color * (0.20 + 0.80 * ndl) * cloud_shadow;

    // 은은한 시점 기반 림 라이트
    vec3 cam_pos = p3d_ViewMatrixInverse[3].xyz;
    vec3 to_cam = cam_pos - v_world_pos;
    vec3 view_dir = to_cam / max(length(to_cam), 0.0001);
    float rim_pow = pow(max(1.0 - max(dot(n, view_dir), 0.0), 1e-5), 3.0);
    vec3 rim_col = mix(u_sky_ambient, u_sun_color, clamp(dot(sun_d, -view_dir) * 0.5 + 0.5, 0.0, 1.0));
    vec3 rim = rim_col * (rim_pow * 0.14);

    // 최대 6개 2차 감쇠 점광원 합산
    vec3 pl_sum = vec3(0.0);
    pl_sum += eval_point_light(u_pl_pos0, u_pl_col0, v_world_pos, n);
    pl_sum += eval_point_light(u_pl_pos1, u_pl_col1, v_world_pos, n);
    pl_sum += eval_point_light(u_pl_pos2, u_pl_col2, v_world_pos, n);
    pl_sum += eval_point_light(u_pl_pos3, u_pl_col3, v_world_pos, n);
    pl_sum += eval_point_light(u_pl_pos4, u_pl_col4, v_world_pos, n);
    pl_sum += eval_point_light(u_pl_pos5, u_pl_col5, v_world_pos, n);

    vec3 lit = albedo * (ambient * 0.56 + sun_lit * 0.78 + pl_sum) + rim * albedo;

    // 발광 블록(수정 광석·수정 블록: v_color.a < 0.75) 야간 휘도 보존
    float is_emissive = 1.0 - step(0.75, v_color.a);
    if (is_emissive > 0.5) {
        float pulse = 0.90 + 0.10 * sin(u_time * 3.0 + v_world_pos.x * 0.7 + v_world_pos.z * 0.7);
        vec3 emissive_col = albedo * (1.28 * pulse) + vec3(0.04, 0.10, 0.14) * pulse;
        lit = max(lit, emissive_col);
    }

    // 플레이어 중심 방사형 원거리 안개
    float fog_d = length(v_world_pos.xz - u_player_pos.xz);
    float fog_span = max(u_fog_range.y - u_fog_range.x, 1.0);
    float fog_t = clamp((fog_d - u_fog_range.x) / fog_span, 0.0, 1.0);
    float fog_f = fog_t * fog_t * (3.0 - 2.0 * fog_t);
    vec3 final_col = mix(lit, u_fog_color, fog_f * 0.88);

    frag_color = vec4(clamp(final_col, 0.0, 1.0), 1.0);
}
"""


WATER_VERTEX_GLSL: str = f"""#version 130
uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_ModelMatrix;
uniform float u_time;

in vec4 p3d_Vertex;
in vec3 p3d_Normal;
in vec4 p3d_Color;
in vec2 p3d_MultiTexCoord0;

out vec3 v_world_pos;
out vec3 v_normal;
out vec4 v_color;
out vec2 v_uv;

void main() {{
    vec4 local_pos = p3d_Vertex;
    vec4 wp = p3d_ModelMatrix * local_pos;

    // 수면 상단(y + 0.84)과 측면 상단 가장자리만 파동 변위 적용, 바닥(정수 y)은 고정
    float is_top_edge = step(0.4, fract(local_pos.y + 0.01));
    float ph1 = {_W1_KX:.6f} * wp.x + {_W1_KZ:.6f} * wp.z + {_W1_OM:.6f} * u_time;
    float ph2 = {_W2_KX:.6f} * wp.x + {_W2_KZ:.6f} * wp.z + {_W2_OM:.6f} * u_time;
    float wave_h = {_W1_AMP:.6f} * sin(ph1) + {_W2_AMP:.6f} * sin(ph2);
    float sx = {_W1_AMP * _W1_KX:.6f} * cos(ph1) + {_W2_AMP * _W2_KX:.6f} * cos(ph2);
    float sz = {_W1_AMP * _W1_KZ:.6f} * cos(ph1) + {_W2_AMP * _W2_KZ:.6f} * cos(ph2);

    local_pos.y += wave_h * is_top_edge;
    wp.y += wave_h * is_top_edge;

    vec3 wn = mat3(p3d_ModelMatrix) * p3d_Normal;
    if (p3d_Normal.y > 0.5) {{
        wn = vec3(-sx * 2.4, 1.0, -sz * 2.4);
    }}
    v_world_pos = wp.xyz;
    v_normal = wn / max(length(wn), 0.0001);
    v_color = p3d_Color;
    v_uv = p3d_MultiTexCoord0;
    gl_Position = p3d_ModelViewProjectionMatrix * local_pos;
}}
"""


WATER_FRAGMENT_GLSL: str = """#version 130
uniform sampler2D p3d_Texture0;
uniform mat4 p3d_ViewMatrixInverse;

uniform float u_time;
uniform vec3 u_sun_dir;
uniform vec3 u_sun_color;
uniform vec3 u_sky_ambient;
uniform vec3 u_ground_ambient;
uniform vec3 u_fog_color;
uniform vec3 u_fog_range;
uniform vec3 u_player_pos;

uniform vec4 u_pl_pos0;
uniform vec4 u_pl_col0;
uniform vec4 u_pl_pos1;
uniform vec4 u_pl_col1;
uniform vec4 u_pl_pos2;
uniform vec4 u_pl_col2;
uniform vec4 u_pl_pos3;
uniform vec4 u_pl_col3;
uniform vec4 u_pl_pos4;
uniform vec4 u_pl_col4;
uniform vec4 u_pl_pos5;
uniform vec4 u_pl_col5;

in vec3 v_world_pos;
in vec3 v_normal;
in vec4 v_color;
in vec2 v_uv;

out vec4 frag_color;

vec3 eval_water_pl(vec4 pl_pos, vec4 pl_col, vec3 wp, vec3 n, vec3 view_dir) {
    float max_r = pl_pos.w;
    if (max_r <= 0.001 || pl_col.w <= 0.001) {
        return vec3(0.0);
    }
    vec3 diff = pl_pos.xyz - wp;
    float dist2 = dot(diff, diff);
    float max_r2 = max_r * max_r;
    if (dist2 >= max_r2) {
        return vec3(0.0);
    }
    float dist = sqrt(max(dist2, 0.0001));
    vec3 ldir = diff / dist;
    float atten = 1.0 / (1.0 + 0.08 * dist + 0.028 * dist2);
    float edge = clamp(1.0 - dist / max_r, 0.0, 1.0);
    vec3 half_v = ldir + view_dir;
    half_v = half_v / max(length(half_v), 0.0001);
    float spec = pow(max(dot(n, half_v), 1e-5), 28.0);
    float diff_term = max(dot(n, ldir), 0.15) * 0.45 + spec * 0.85;
    return pl_col.rgb * (pl_col.w * atten * edge * edge * diff_term);
}

void main() {
    vec3 n = v_normal / max(length(v_normal), 0.0001);
    if (n.y > 0.4) {
        float rx = cos(v_world_pos.x * 2.8 + v_world_pos.z * 1.9 + u_time * 2.7) * 0.07;
        float rz = sin(v_world_pos.x * 2.1 - v_world_pos.z * 3.1 + u_time * 2.1) * 0.07;
        vec3 perturbed = vec3(n.x + rx, n.y, n.z + rz);
        n = perturbed / max(length(perturbed), 0.0001);
    }

    vec4 tex = texture(p3d_Texture0, v_uv);
    vec3 depth_albedo = v_color.rgb * mix(vec3(0.86), tex.rgb, 0.45);

    vec3 sun_d = u_sun_dir / max(length(u_sun_dir), 0.0001);
    vec3 cam_pos = p3d_ViewMatrixInverse[3].xyz;
    vec3 to_cam = cam_pos - v_world_pos;
    vec3 view_dir = to_cam / max(length(to_cam), 0.0001);

    float ndl = max(dot(n, sun_d), 0.0);
    vec3 hemi = mix(u_ground_ambient, u_sky_ambient, clamp(n.y * 0.5 + 0.5, 0.0, 1.0));
    vec3 base_lit = depth_albedo * (hemi * 0.58 + u_sun_color * (0.28 + 0.72 * ndl) * 0.78);

    // 프레넬 하늘 반사광
    float fresnel = pow(max(1.0 - max(dot(n, view_dir), 0.0), 1e-5), 3.0);
    vec3 sky_refl = mix(u_sky_ambient, u_fog_color, 0.65);
    vec3 lit = mix(base_lit, sky_refl, fresnel * 0.36);

    // 태양 수면 반짝임 (넓은 광택 + 날카로운 파도 마루 스파클)
    vec3 half_sun = sun_d + view_dir;
    half_sun = half_sun / max(length(half_sun), 0.0001);
    float ndh = max(dot(n, half_sun), 1e-5);
    float spec_broad = pow(ndh, 36.0) * 0.42;
    float spec_sparkle = pow(ndh, 110.0) * 0.74;
    lit += u_sun_color * (spec_broad + spec_sparkle);

    // 6개 점광원 수면 반사
    lit += eval_water_pl(u_pl_pos0, u_pl_col0, v_world_pos, n, view_dir);
    lit += eval_water_pl(u_pl_pos1, u_pl_col1, v_world_pos, n, view_dir);
    lit += eval_water_pl(u_pl_pos2, u_pl_col2, v_world_pos, n, view_dir);
    lit += eval_water_pl(u_pl_pos3, u_pl_col3, v_world_pos, n, view_dir);
    lit += eval_water_pl(u_pl_pos4, u_pl_col4, v_world_pos, n, view_dir);
    lit += eval_water_pl(u_pl_pos5, u_pl_col5, v_world_pos, n, view_dir);

    // 해안선 인접 정점(v_color.a > 0.80) 애니메이션 흰 물거품
    float shore_mask = smoothstep(0.80, 0.93, v_color.a);
    float foam_wave = 0.55 + 0.45 * sin(v_world_pos.x * 3.4 - v_world_pos.z * 2.6 + u_time * 3.0);
    float foam = shore_mask * smoothstep(0.28, 0.86, foam_wave * shore_mask + 0.22);
    vec3 foam_col = mix(vec3(0.86, 0.95, 1.0), vec3(1.0, 1.0, 1.0), clamp(u_sun_color.r, 0.0, 1.0));
    lit = mix(lit, foam_col, foam * 0.72);

    // 플레이어 중심 방사형 안개
    float fog_d = length(v_world_pos.xz - u_player_pos.xz);
    float fog_span = max(u_fog_range.y - u_fog_range.x, 1.0);
    float fog_t = clamp((fog_d - u_fog_range.x) / fog_span, 0.0, 1.0);
    float fog_f = fog_t * fog_t * (3.0 - 2.0 * fog_t);
    lit = mix(lit, u_fog_color, fog_f * 0.88);

    float out_alpha = clamp(0.70 + fresnel * 0.16 + foam * 0.24, 0.68, 0.96);
    frag_color = vec4(clamp(lit, 0.0, 1.0), out_alpha);
}
"""


def _safe_float(v: object, fallback: float = 0.0) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return fallback
    try:
        fv = float(v)
    except (TypeError, ValueError, OverflowError):
        return fallback
    if not math.isfinite(fv):
        return fallback
    return fv


_P3D_VEC_CACHE: tuple[Any, Any, Any] | None = None


def _get_p3d_vec_classes() -> tuple[Any, Any]:
    global _P3D_VEC_CACHE
    import sys

    cur_mod = sys.modules.get("panda3d.core")
    if _P3D_VEC_CACHE is not None and _P3D_VEC_CACHE[0] is cur_mod and cur_mod is not None:
        return _P3D_VEC_CACHE[1], _P3D_VEC_CACHE[2]
    try:
        if cur_mod is None:
            import panda3d.core as cur_mod
        vec3_cls = getattr(cur_mod, "LVecBase3f", getattr(cur_mod, "LVecBase3", None))
        vec4_cls = getattr(cur_mod, "LVecBase4f", getattr(cur_mod, "LVecBase4", None))
        _P3D_VEC_CACHE = (cur_mod, vec3_cls, vec4_cls)
        return vec3_cls, vec4_cls
    except Exception:  # noqa: BLE001
        return None, None


def _make_vec3(x: float, y: float, z: float) -> Any:
    vx = _safe_float(x, 0.0)
    vy = _safe_float(y, 0.0)
    vz = _safe_float(z, 0.0)
    vec_cls, _ = _get_p3d_vec_classes()
    if vec_cls is not None:
        try:
            return vec_cls(vx, vy, vz)
        except Exception:  # noqa: BLE001
            pass
    return (vx, vy, vz)


def _make_vec4(x: float, y: float, z: float, w: float) -> Any:
    vx = _safe_float(x, 0.0)
    vy = _safe_float(y, 0.0)
    vz = _safe_float(z, 0.0)
    vw = _safe_float(w, 0.0)
    _, vec_cls = _get_p3d_vec_classes()
    if vec_cls is not None:
        try:
            return vec_cls(vx, vy, vz, vw)
        except Exception:  # noqa: BLE001
            pass
    return (vx, vy, vz, vw)


def _compile_ursina_shader(vertex: str, fragment: str) -> Any | None:
    """빈 default_input으로 Ursina GLSL 130 셰이더를 안전하게 생성·컴파일한다."""
    try:
        from ursina import Shader
    except Exception:  # noqa: BLE001
        return None
    if Shader is None:
        return None

    lang = getattr(Shader, "GLSL", None)
    shader = None
    try:
        if lang is not None:
            shader = Shader(language=lang, vertex=vertex, fragment=fragment, default_input={})
        else:
            shader = Shader(vertex=vertex, fragment=fragment, default_input={})
    except TypeError:
        try:
            shader = Shader(vertex=vertex, fragment=fragment)
        except Exception:  # noqa: BLE001
            return None
    except Exception:  # noqa: BLE001
        return None

    # 실엔진 Ursina에서는 명시적으로 compile(shader_includes=False)를 호출해 문법 오류를 조기 감지한다
    compile_fn = getattr(shader, "compile", None)
    if callable(compile_fn):
        try:
            try:
                compiled_obj = compile_fn(shader_includes=False)
            except TypeError:
                compiled_obj = compile_fn()
            if getattr(shader, "compiled", False) and compiled_obj is None and getattr(shader, "_shader", True) is None:
                return None
        except Exception:  # noqa: BLE001
            return None
    return shader


def build_terrain_shader() -> Any | None:
    """지형 청크용 GLSL 130 셰이더를 생성한다(스텁/미지원 환경에서는 None 반환)."""
    return _compile_ursina_shader(TERRAIN_VERTEX_GLSL, TERRAIN_FRAGMENT_GLSL)


def build_water_shader() -> Any | None:
    """애니메이션 수면 청크용 GLSL 130 셰이더를 생성한다(스텁/미지원 환경에서는 None 반환)."""
    return _compile_ursina_shader(WATER_VERTEX_GLSL, WATER_FRAGMENT_GLSL)


def set_shader_input_safe(node: Any, name: str, value: Any) -> bool:
    """노드에 2-인자 setShaderInput(name, val)을 안전하게 전달한다."""
    if node is None or not isinstance(name, str) or not name:
        return False
    if value is None or isinstance(value, (str, bytes, bytearray, dict, set, frozenset)):
        return False

    packed: Any
    if isinstance(value, bool):
        packed = 1.0 if value else 0.0
    elif isinstance(value, (int, float)):
        fv = _safe_float(value, math.nan)
        if not math.isfinite(fv):
            return False
        packed = fv
    elif isinstance(value, (tuple, list)):
        n = len(value)
        if n not in (3, 4):
            return False
        if not all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in value):
            return False
        coords = tuple(_safe_float(c, math.nan) for c in value)
        if not all(math.isfinite(c) for c in coords):
            return False
        if n == 3:
            packed = _make_vec3(coords[0], coords[1], coords[2])
        else:
            packed = _make_vec4(coords[0], coords[1], coords[2], coords[3])
    elif type(value).__module__.startswith("panda3d"):
        if hasattr(value, "__len__") and hasattr(value, "__getitem__"):
            try:
                n = len(value)
                if n in (2, 3, 4):
                    for idx in range(n):
                        c = value[idx]
                        if isinstance(c, (int, float)) and not math.isfinite(float(c)):
                            return False
            except Exception:  # noqa: BLE001
                return False
        packed = value
    elif all(hasattr(value, attr) for attr in ("x", "y", "z")):
        if hasattr(value, "w"):
            raw = (getattr(value, "x"), getattr(value, "y"), getattr(value, "z"), getattr(value, "w"))
        else:
            raw = (getattr(value, "x"), getattr(value, "y"), getattr(value, "z"))
        if not all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in raw):
            return False
        coords = tuple(_safe_float(c, math.nan) for c in raw)
        if not all(math.isfinite(c) for c in coords):
            return False
        packed = _make_vec4(*coords) if len(coords) == 4 else _make_vec3(*coords)
    else:
        return False

    setter = getattr(node, "setShaderInput", None)
    if callable(setter):
        try:
            setter(name, packed)
            return True
        except Exception:  # noqa: BLE001
            pass
    setter_snake = getattr(node, "set_shader_input", None)
    if callable(setter_snake):
        try:
            setter_snake(name, packed)
            return True
        except Exception:  # noqa: BLE001
            pass
    return False


def init_world_shader_inputs(root: Any) -> None:
    """월드 루트 노드에 모든 지형·수면 셰이더 유니폼의 안전한 초기 기본값을 설정한다."""
    if root is None:
        return
    update_world_shader_inputs(
        root,
        time_sec=0.0,
        sun_dir=(-0.488, 0.781, -0.390),
        sun_color=(1.0, 0.973, 0.910),
        sky_ambient=(0.647, 0.698, 0.784),
        ground_ambient=(0.380, 0.360, 0.340),
        fog_color=(0.494, 0.784, 0.949),
        player_pos=(0.0, 12.0, 0.0),
        fog_range=DEFAULT_RADIAL_FOG_RANGE,
        cloud_strength=1.0,
        point_lights=(),
    )


def _safe_vec(
    seq: Any,
    expected_len: int,
    defaults: tuple[float, ...],
) -> tuple[float, ...]:
    """시퀀스 벡터 인자를 안전하게 추출해 비정상·누락·단축 입력에서 기본값으로 폴백한다."""
    if seq is None or isinstance(seq, (str, bytes, bytearray, dict)):
        return defaults
    try:
        if len(seq) < expected_len:
            return defaults
        return tuple(_safe_float(seq[i], defaults[i]) for i in range(expected_len))
    except (TypeError, IndexError, KeyError):
        return defaults


def update_world_shader_inputs(
    root: Any,
    *,
    time_sec: float,
    sun_dir: tuple[float, float, float],
    sun_color: tuple[float, float, float],
    sky_ambient: tuple[float, float, float],
    ground_ambient: tuple[float, float, float],
    fog_color: tuple[float, float, float],
    player_pos: tuple[float, float, float],
    fog_range: tuple[float, float] = DEFAULT_RADIAL_FOG_RANGE,
    cloud_strength: float = 1.0,
    point_lights: Sequence[tuple[float, float, float, float, float, float, float, float]] = (),
) -> None:
    """월드 루트에 O(1)/프레임으로 지형·수면 셰이더 유니폼을 일괄 갱신한다."""
    if root is None:
        return
    t_safe = _safe_float(time_sec, 0.0) % SHADER_TIME_PERIOD
    sx, sy, sz = _safe_vec(sun_dir, 3, (0.0, 1.0, 0.0))
    slen = math.hypot(sx, sy, sz)
    if slen < 1e-5 or not math.isfinite(slen):
        sx, sy, sz = 0.0, 1.0, 0.0
    else:
        sx, sy, sz = sx / slen, sy / slen, sz / slen

    fr0, fr1 = _safe_vec(fog_range, 2, DEFAULT_RADIAL_FOG_RANGE)
    fog_start = max(0.0, min(1e6 - 1.0, fr0))
    fog_end = max(fog_start + 1.0, min(1e6, fr1))
    cloud_s = max(0.0, min(1.0, _safe_float(cloud_strength, 1.0)))

    px_r, py_r, pz_r = _safe_vec(player_pos, 3, (0.0, 0.0, 0.0))
    px = max(-1e6, min(1e6, px_r))
    py = max(-1e6, min(1e6, py_r))
    pz = max(-1e6, min(1e6, pz_r))

    sc0, sc1, sc2 = _safe_vec(sun_color, 3, (1.0, 0.96, 0.88))
    sa0, sa1, sa2 = _safe_vec(sky_ambient, 3, (0.65, 0.70, 0.78))
    ga0, ga1, ga2 = _safe_vec(ground_ambient, 3, (0.38, 0.36, 0.34))
    fc0, fc1, fc2 = _safe_vec(fog_color, 3, (0.494, 0.784, 0.949))

    set_shader_input_safe(root, "u_time", t_safe)
    set_shader_input_safe(root, "u_sun_dir", (sx, sy, sz))
    set_shader_input_safe(
        root,
        "u_sun_color",
        (
            max(0.0, min(2.0, sc0)),
            max(0.0, min(2.0, sc1)),
            max(0.0, min(2.0, sc2)),
        ),
    )
    set_shader_input_safe(
        root,
        "u_sky_ambient",
        (
            max(0.0, min(2.0, sa0)),
            max(0.0, min(2.0, sa1)),
            max(0.0, min(2.0, sa2)),
        ),
    )
    set_shader_input_safe(
        root,
        "u_ground_ambient",
        (
            max(0.0, min(2.0, ga0)),
            max(0.0, min(2.0, ga1)),
            max(0.0, min(2.0, ga2)),
        ),
    )
    set_shader_input_safe(
        root,
        "u_fog_color",
        (
            max(0.0, min(1.0, fc0)),
            max(0.0, min(1.0, fc1)),
            max(0.0, min(1.0, fc2)),
        ),
    )
    set_shader_input_safe(root, "u_fog_range", (fog_start, fog_end, 1.0))
    set_shader_input_safe(root, "u_player_pos", (px, py, pz))
    set_shader_input_safe(root, "u_cloud_strength", cloud_s)

    pl_seq: tuple[Any, ...]
    if point_lights is None or isinstance(point_lights, (str, bytes, bytearray, dict)):
        pl_seq = ()
    else:
        try:
            pl_seq = tuple(point_lights)
        except TypeError:
            pl_seq = ()

    for idx in range(MAX_SHADER_POINT_LIGHTS):
        pl = pl_seq[idx] if idx < len(pl_seq) else None
        valid_pl = False
        if pl is not None and not isinstance(pl, (str, bytes, bytearray, dict)):
            try:
                valid_pl = len(pl) >= 8
            except TypeError:
                valid_pl = False
        if valid_pl:
            try:
                lx = max(-1e6, min(1e6, _safe_float(pl[0], 0.0)))
                ly = max(-1e6, min(1e6, _safe_float(pl[1], 0.0)))
                lz = max(-1e6, min(1e6, _safe_float(pl[2], 0.0)))
                lr = max(0.0, min(64.0, _safe_float(pl[3], 0.0)))
                cr = max(0.0, min(2.0, _safe_float(pl[4], 0.0)))
                cg = max(0.0, min(2.0, _safe_float(pl[5], 0.0)))
                cb = max(0.0, min(2.0, _safe_float(pl[6], 0.0)))
                ci = max(0.0, min(4.0, _safe_float(pl[7], 0.0)))
            except (TypeError, IndexError, KeyError):
                lx = ly = lz = lr = cr = cg = cb = ci = 0.0
            set_shader_input_safe(root, f"u_pl_pos{idx}", (lx, ly, lz, lr))
            set_shader_input_safe(root, f"u_pl_col{idx}", (cr, cg, cb, ci))
        else:
            set_shader_input_safe(root, f"u_pl_pos{idx}", (0.0, 0.0, 0.0, 0.0))
            set_shader_input_safe(root, f"u_pl_col{idx}", (0.0, 0.0, 0.0, 0.0))


def _call_with_priority_fallback(fn: Any, value: Any) -> None:
    """실엔진 Panda3D 2-인자(value, 1) 우선 적용 후 스텁 1-인자(value)로 폴백한다."""
    try:
        fn(value, 1)
    except TypeError:
        try:
            fn(value)
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        pass


def apply_alpha_transparency(entity: Any) -> None:
    """엔티티와 모델 노드에 알파 블렌드 투명도(M_alpha)를 안전하게 적용한다."""
    if entity is None:
        return
    mode: Any = True
    try:
        from panda3d.core import TransparencyAttrib

        mode = getattr(TransparencyAttrib, "M_alpha", getattr(TransparencyAttrib, "MAlpha", True))
    except Exception:  # noqa: BLE001
        mode = True

    targets = [entity]
    model = getattr(entity, "model", None)
    if model is not None and model is not entity:
        targets.append(model)
    for target in targets:
        fn = getattr(target, "setTransparency", None)
        if callable(fn):
            _call_with_priority_fallback(fn, mode)


def apply_depth_write(entity: Any, write: bool) -> None:
    """엔티티와 모델 노드의 깊이 버퍼 쓰기 여부를 안전하게 설정한다."""
    if entity is None:
        return
    flag = bool(write)
    targets = [entity]
    model = getattr(entity, "model", None)
    if model is not None and model is not entity:
        targets.append(model)
    for target in targets:
        fn = getattr(target, "setDepthWrite", None)
        if callable(fn):
            _call_with_priority_fallback(fn, flag)


def apply_additive_blend(entity: Any) -> None:
    """빛기둥·광휘·이펙트용 가산 블렌딩(M_add)과 깊이 쓰기 비활성화를 안전하게 적용한다."""
    if entity is None:
        return
    apply_alpha_transparency(entity)
    try:
        from panda3d.core import ColorBlendAttrib

        m_add = getattr(ColorBlendAttrib, "M_add", getattr(ColorBlendAttrib, "MAdd", None))
        o_in_a = getattr(ColorBlendAttrib, "O_incoming_alpha", getattr(ColorBlendAttrib, "OIncomingAlpha", None))
        o_one = getattr(ColorBlendAttrib, "O_one", getattr(ColorBlendAttrib, "OOne", None))
        if m_add is not None and o_in_a is not None and o_one is not None:
            attrib = ColorBlendAttrib.make(m_add, o_in_a, o_one)
            set_attrib = getattr(entity, "setAttrib", None)
            if callable(set_attrib):
                _call_with_priority_fallback(set_attrib, attrib)
    except Exception:  # noqa: BLE001
        pass
    apply_depth_write(entity, False)


def set_point_light_attenuation(
    light: Any,
    const: float = POINT_LIGHT_ATTENUATION[0],
    linear: float = POINT_LIGHT_ATTENUATION[1],
    quad: float = POINT_LIGHT_ATTENUATION[2],
) -> None:
    """PointLight에 2차 거리 감쇠 계수(const, linear, quad)를 안전하게 적용한다."""
    if light is None:
        return
    c = max(0.0, _safe_float(const, POINT_LIGHT_ATTENUATION[0]))
    l_val = max(0.0, _safe_float(linear, POINT_LIGHT_ATTENUATION[1]))
    q = max(0.0, _safe_float(quad, POINT_LIGHT_ATTENUATION[2]))

    inner = getattr(light, "_light", None)
    target = inner if (inner is not None and callable(getattr(inner, "setAttenuation", None))) else light
    fn = getattr(target, "setAttenuation", None)
    if not callable(fn):
        return

    vec = _make_vec3(c, l_val, q)
    try:
        fn(vec)
    except TypeError:
        try:
            fn((c, l_val, q))
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        pass
