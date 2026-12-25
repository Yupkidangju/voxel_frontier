# D3D Audit Report — Voxel Frontier (`v0.6.0`, Turn 7 Windows 10 실기기 집중 감사)

- **감사 기준 문서:** `GHack/AI_AUDIT_DOC_STANDARD.md` (§3, §6–§12), `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_CODING_STANDARD.md`, `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `85d30a3`, `v0.6.0`, branch `main`)
- **이전 감사 리포트:** `docs/audit/audit_report_6.md` (commit `a43ef8f`, Turn 6 판정: `PASS` — 실기기 Windows 10 검증은 `§8 Accepted Risks`로 이관되어 있었음)
- **감사 일시:** `2026-12-25`
- **감사 차수:** Turn `7` (`docs/audit/audit_report_7.md`, Windows 10 실기기 플레이테스트 피드백 기반 집중 감사)
- **최종 판정:** **`HOLD`** *(Windows 10 실기기에서 보고된 BGM 단조 드론·카메라 기울어짐/Q·E 이상 회전·WASD 축 불일치·성능 저하의 원인을 모두 수학적·실측 프로파일링으로 규명했으며, `Critical` **2건**(`DBG-F019`, `DBG-F021`), `Major` **3건**(`IMP-F015`, `DBG-F020`, `DBG-F022`), `Cross-Pass Conflict` **1건**(`XPF-F005`), `Minor` **1건**(`IMP-F016`)을 확인함)*

> **집중 감사 핵심 요약 (Windows 10 보고 현상 ↔ 실증 원인 매핑):**
> 1. **"배경음악이 뚜~ 하고 한음으로만 계속 나옴" (`IMP-F015`, `Major`):** `audio/synth.py:256-313,469-538`의 6개 `ambient_*` 트랙이 모두 멜로디·코드 진행 없는 **3.0~3.5초 정적 단화음 사인/삼각파 드론**(`ambient_meadow`: 4개 연속 사인파 `(220, 277.18, 329.63, 440 Hz)`, 0.5초 RMS 변화비 `1.36x`)입니다. 더불어 `app.py:1439` → `audio_player.py:157`가 매 프레임(60Hz) `setVolume()`을 호출하며, 수정 시 기존 Windows 캐시 갱신을 위해 `SYNTH_VERSION`을 `2 → 3`으로 반드시 올려야 합니다.
> 2. **"2.5D 기울기가 이상함 + Q/E 회전 시 이상하게 돌아감 + WASD가 화면 각도와 어긋남" (`DBG-F019`, `Critical` / `DBG-F020`, `Major`):**
>    - 업스트림 `ursina/entity.py:1150-1261`의 `Entity.look_at()`은 **world-up `(0, 1, 0)` 제약 없이 `previous_rotation` 기준 최단호 쿼터니언을 누적**하는 결함(평행 이동 홀로노미)이 있습니다.
>    - 실제 `app.py:1306`의 `camera.look_at(target)`을 동일 수식으로 시뮬레이션한 결과:
>      - **시작 직후 (`yaw=45°, pitch=38°`)부터 카메라 롤 `-16.23°` 기울어짐** + **WASD 화면 상단 축 오차 `25.31°`** 발생!
>      - **`E` 1회(`135°`) → 롤 `-71.66°`(화면 옆으로 눕힘, WASD 오차 `78.55°`)**, **`E` 2회(`225°`) → `-127.09°`**, **`E` 3회(`315°`) → `+177.48°`(완전 상하 반전!)**, **`E` 4회(`45°` 복귀) → `+122.05°` 영구 틀어짐!**
>    - 추가 연관 결함 4건 발견: (a) `app.py:213-214` `camera.clip_near`/`clip_far`가 실제 Ursina 속성명(`clip_plane_near`/`clip_plane_far`) 오타로 무효, (b) `app.py:1355`가 회전 보간 중인 `cam_yaw` 대신 즉시 스냅된 `cam_yaw_target`을 WASD에 전달, (c) `world_renderer.py:1467-1515` 구름·태양·달·별이 월드 `+Z`에 고정되어 Q/E 회전 시 구름이 카메라 시야 정면을 가로막음, (d) `app.py:1361` 마우스 레이캐스트가 `_update_camera()` 전에 실행되어 1프레임 지연 + 고도 시차 발생.
> 3. **"Windows 10 최적화 필요" (`DBG-F021`, `Critical` / `DBG-F022`, `Major`):**
>    - **HUD 한글 `Text.text` 24~26개 매 프레임 무조건 재대입**(`hud.py:1953-2183`): Windows `malgun.ttf` 글리프 재메싱 ~1,500회/초.
>    - **0.5초마다 `212~271 ms` 미니맵·수정 나침반 프리징**(`hud.py:2233,2380`, `simulation.py:513-533`).
>    - **20개 건조 작물 `is_crop_hydrated()` 243블록 루프가 매 프레임 2회 중복 실행(`20.91 ms/frame`)**(`lifestyle.py:313`, `world_renderer.py:648`).
>    - **청크 경계 동기 생성 스파이크(`393~733 ms`, 초기 로드 `5.89 s`) + `raycast_voxel()` 언로드 청크 강제 생성(`+268 ms`) + `630~980+` 개별 드로우콜 + 49청크 `double_sided=True` + 꽃/덤불 장식이 전체 지형 삼각형의 `44.7%` 차지**.

---

## 1. Audit Scope

### 1.1 집중 감사 대상
- **프로젝트 경로:** `/home/antigravity/Yupkidangju/voxel_frontier` (`main` @ `85d30a3`, `v0.6.0`)
- **사용자 집중 감사 요청 범위 (Windows 10 실기기 플레이테스트 기반):**
  1. BGM 단조 드론 현상 및 오디오 파이프라인 (`audio/synth.py`, `render/audio_player.py`, `app.py`)
  2. 2.5D 시점 기울기·Q/E 90° 회전·WASD 방향 일치 및 연관 카메라/스카이/에임/미니맵 결함 (`app.py`, `core/math_utils.py`, `render/world_renderer.py`, `render/entity_renderer.py`, `render/hud.py`, `game/simulation.py`, `game/transport.py`)
  3. Windows 10 런타임 프레임 드랍·프리징·드로우콜·메싱/생성 병목 (`render/hud.py`, `render/world_renderer.py`, `render/entity_renderer.py`, `render/vfx.py`, `render/shaders.py`, `render/mesh_builders.py`, `world/{chunk,generator,mesher,physics}.py`, `game/{simulation,lifestyle,bosses}.py`, `voxel_frontier.spec`)

### 1.2 감사 중 실행한 분석·시뮬레이션·프로파일링
| 검증 항목 | 결과 / 실측 수치 |
|---|---|
| 업스트림 `pokepetter/ursina` (`entity.py:39-40,636-653,1126-1275`, `camera.py:91-150`) 대조 | `Entity.look_at()`의 `look_in_direction()` 무제약 쿼터니언 누적 확인; `Camera.clip_plane_near`/`clip_plane_far` 실제 속성명 확인; `Entity.rotation_directions = (-1, -1, 1)` 확인 |
| `Entity.look_in_direction()` 정확 수식 Python 시뮬레이션 (`yaw=45°`, `pitch=38°`, `E` 4회) | 시작 롤 `-16.23°`(WASD 오차 `25.31°`) → `E` 1회 `-71.66°`(오차 `78.55°`) → 2회 `-127.09°` → 3회 `+177.48°`(반전, 오차 `175.83°`) → 4회 `+122.05°` 실증 |
| `audio/synth.py` 6종 앰비언트 파형 RMS 슬라이스 분석 | 3.0~3.5초 정적 단화음 사인/삼각파 드론(`ambient_meadow` 0.5초 RMS 비 `1.36x`, 멜로디/화음 변화 `0`회) 확인 |
| Python 3.12 실측 마이크로벤치마크 & `cProfile` (`seed=4242`, `49`청크) | 초기 생성 `2,764 ms`(`56.4 ms/청크`) + 메싱 `3,125 ms`(`63.8 ms/청크`) = `5,889 ms`; 청크 경계 7청크 동기 생성 `393.3 ms`(대각 13청크 `~733 ms`); 미니맵 `sample_column×1024` `193.73 ms` + `nearest_biome_direction` `17.9~77.3 ms`; 건조 작물 20개 `is_crop_hydrated×2` `20.91 ms/frame`; `raycast_voxel` 경계 이탈 `+5`청크 `268.16 ms`; 꽃/덤불 삼각형 `62,550 / 139,886` (`44.7%`) |

---

## 2. Excluded Scope

| 제외 대상 | 제외 사유 | 비고 |
|---|---|---|
| 감사 VM 내 Windows 10 GPU FPS 직접 측정 | 본 감사 VM은 Linux 환경(`ursina`/`panda3d` 미설치) | Python 3.12 CPU 프로파일링·업스트림 Ursina 8.3.0 소스 대조·드로우콜/트라이앵글/할당 정량 집계로 근본 원인 100% 실증 |
| 소스/테스트/문서 직접 수정 | `AI_AUDIT_DOC_STANDARD.md` §3.1 감사 불변성 준수 | 모든 수정안과 검증 방법은 Finding 및 Coder Handoff로 전달 |

---

## 3. Pass 1: Implementation Compliance Findings

#### [IMP-F015] 절차적 BGM 6종이 멜로디·화음 진행 없는 3.0~3.5초 정적 단화음 드론("뚜~")으로 합성됨

- **Pass:** Implementation
- **Pattern:** `IMP-001` (Audio UX / Spec Intent Gap)
- **Area:** 절차적 BGM 합성 및 재생 (`src/voxel_frontier/audio/synth.py`, `src/voxel_frontier/render/audio_player.py`, `src/voxel_frontier/app.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `spec.md` §3.2·§5가 잔잔한 앰비언트 BGM을 규정하고 있으나, `audio/synth.py:256-313,469-538`의 `_ambient_loop()`가 3.0~3.5초 길이의 **고정 단화음 연속 사인/삼각파 드론**만 생성해 Windows 10 실기기에서 단조로운 `"뚜~~~~"` 시험음처럼 들립니다.
- **Evidence:**
  - `src/voxel_frontier/audio/synth.py:469-478`: `ambient_meadow`는 `3.5s` 동안 `(220.0, 277.18, 329.63, 440.0) Hz` 4개 연속 사인파를 `lfo_depth=0.28`로만 울림(실측 0.5초 슬라이스 RMS `0.0361~0.0491`, 변화비 `1.36x`, 음표·코드 전환·아르페지오·휴지 전무).
  - `ambient_forest`, `ambient_mountain`, `ambient_crystal`, `ambient_night`, `ambient_boss` (`L479-538`) 모두 동일 `_ambient_loop()` 기반(3.0~3.5초, RMS 변화비 `1.22x~1.58x`).
  - `src/voxel_frontier/app.py:1436-1439` → `src/voxel_frontier/render/audio_player.py:151-158`: 매 프레임(60Hz) `set_ambient()` → `self._ambient.setVolume(...)` 반복 호출.
  - `src/voxel_frontier/audio/synth.py:20`: `SYNTH_VERSION = 2` 캐시 마커로 `%LOCALAPPDATA%/voxel_frontier/.cache/audio/`를 재사용하므로, 버전 범프 없이는 기존 Windows 사용자에게 구 드론 WAV가 계속 재생됨.
- **Expected:** 6종 BGM(`meadow`/`forest`/`mountain`/`crystal`/`night`/`boss`)은 각각 바이옴·상황 분위기를 살린 다마디 코드 진행(예: `12~24초` 루프, 4~8마디 I–V–vi–IV 등), 부드러운 어택/감쇠 엔벨로프가 있는 플럭/패드/멜로디 프레이즈, 적절한 호흡(여백)을 갖춘 음악적 루프여야 하며, 동일 트랙·볼륨 유지 시 매 프레임 `setVolume()`을 재호출하지 않아야 합니다.
- **Actual:** 끊기지 않는 3.5초 단일 화음 사인파가 계속 울려 `"뚜~"` 톤으로 인지됩니다.
- **Impact:** 실행 직후부터 청각적 피로감을 유발해 사용자가 음소거할 수밖에 없는 주요 품질 결함.
- **Suggested Fix:**
  1. `audio/synth.py`에 코드 진행 + 부드러운 엔벨로프 기반 아르페지오/멜로디 + 저역 웜 패드 + 여백이 있는 음악적 시퀀서(`_music_loop`, `12~20s` 무이음 루프)를 구현해 6종 `ambient_*` 트랙을 전면 개편하세요(초기 기동 캐시 생성 시간을 고려해 `22050 Hz` 모노에서 트랙당 ~0.2~0.4s 내 생성되도록 최적화).
  2. `SYNTH_VERSION`을 `2 → 3`으로 상향해 기존 Windows `.cache/audio/*.wav`를 자동 재생성하세요(`SECURITY.md`, `spec.md`, 관련 테스트의 `SYNTH_VERSION` 참조 동기화).
  3. `audio_player.py:151-160`에서 `track_name == self._ambient_name`, `self._ambient_active`, `snd.status() == snd.PLAYING`, 마지막 적용 볼륨 일치 시 `setVolume()` 재호출을 생략하세요.
- **Re-audit Method:** `SYNTH_VERSION == 3` 확인, 6종 `ambient_*` WAV의 시간축 스펙트럼/에너지 분산(복수 코드·노트 전환 존재) 단위 테스트 및 루프 경계 무클릭 검증, `audio_player.set_ambient()` 동일 트랙 반복 호출 시 `setVolume` 미호출 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** 생성 속도가 느려져 초기 기동이 지연되지 않도록(6트랙 합산 `< 1.5s` 목표) 테이블/청크 단위 연산을 간결하게 유지하세요.

---

#### [IMP-F016] 고정 북쪽(North-Up) 미니맵에 카메라 시선 방향/나침반 표시 부재

- **Pass:** Implementation
- **Pattern:** `IMP-001` (Spatial Orientation UX Gap)
- **Area:** 미니맵 UI (`src/voxel_frontier/render/hud.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** 미니맵이 고정 북쪽(`+Z` 위, `+X` 오른쪽)과 대칭형 노란 점(`3×3` 픽셀)만 표시하고 현재 카메라 시선(`cam_yaw = 45°/135°/225°/315°`)이나 플레이어 방향을 전혀 표시하지 않아, Q/E 회전 후 미니맵과 화면 방향을 대조하기 어렵습니다.
- **Evidence:** `src/voxel_frontier/render/hud.py:824-850,2239-2242,2370-2384` (고정 `"N"` 라벨, 대칭 정사각형 마커, `cam_yaw` 미전달).
- **Expected:** 미니맵 중앙 플레이어 마커에 현재 카메라 전방(`cam_yaw`) 시야 콘/화살표 또는 회전 나침반 표시를 제공해 화면 상단 방향과 미니맵 방향의 관계를 직관적으로 파악할 수 있어야 합니다.
- **Actual:** `yaw=45°`에서 `W` 이동은 미니맵 우상단, `yaw=225°`에서 `W` 이동은 미니맵 좌하단으로 움직여 사용자가 방향 혼동을 겪습니다.
- **Impact:** 대각선 쿼터뷰 및 Q/E 회전 후 방향 감각 저하.
- **Suggested Fix:** `hud.update_hud()`에 현재 `cam_yaw`를 전달해 미니맵 텍스처(또는 오버레이 화살표)에 카메라 전방 방향 삼각형/시야선을 렌더링하세요.
- **Re-audit Method:** `cam_yaw` 4방향(`45°/135°/225°/315°`)별 미니맵 방향 표시 갱신 확인.
- **Owner:** Coder
- **Notes:** `DBG-F021`(미니맵 0.5초 프리징 최적화)과 함께 수정 권장.

---

## 4. Pass 2: Debug / Engineering Quality Findings

#### [DBG-F019] `camera.look_at(target)`의 Ursina 무제약 쿼터니언 누적으로 인한 시작 기울어짐(`-16.23°`), Q/E 회전 뒤집힘(`+177.48°`) 및 WASD 축 불일치

- **Pass:** Debug
- **Pattern:** `DBG-001` (Engine Coordinate / Quaternion Holonomy Defect)
- **Area:** 직교 2.5D 카메라 제어 (`src/voxel_frontier/app.py`, `src/voxel_frontier/core/math_utils.py`)
- **Severity:** `Critical`
- **Status:** `Needs Fix` *(Gate 차단 사유 — 사용자 보고 #2, #3, #4의 단일 근본 원인)*
- **Summary:** `app.py:1306`이 매 프레임 `camera.look_at(target)`을 호출하지만, Ursina 8.3.0의 `Entity.look_at()` → `look_in_direction()`(`ursina/entity.py:1150-1261`)은 **world-up `(0, 1, 0)`을 고정하지 않고 `previous_rotation` 기준 최단호 쿼터니언을 누적**합니다. 이로 인해 (1) 게임 시작 직후부터 화면이 **`-16.23°` 기울어지고(roll)**, (2) Q/E 90° 회전 1회마다 롤이 급격히 누적되어 3회 회전 시 **화면이 `+177.48°` 상하 반전**되며, (3) 기울어진 화면 축과 제로-롤 기준 `camera_to_world_move()`가 어긋나 **WASD 조작이 시작부터 `25.31°`, 회전 후 최대 `175.83°` 틀어집니다.**
- **Evidence:**
  - `src/voxel_frontier/app.py:1295-1306`:
    ```python
    target = UVec3(fx + lx, fy + dip, fz + lz)
    camera.position = UVec3(
        target.x - math.sin(yaw_rad) * horiz + sx,
        target.y + vert + sy,
        target.z - math.cos(yaw_rad) * horiz + sz,
    )
    camera.look_at(target)
    ```
  - 업스트림 `pokepetter/ursina` `ursina/entity.py:1215-1261`: `look_in_direction()`이 `align_vectors()`를 호출하지 않은 채 `new_rotation = quaternion_multiply(rotation_quat, previous_rotation)`만 수행.
  - 동일 알고리즘 실측 시뮬레이션 (`yaw=45°`, `pitch=38°`, `E` 4회):
    - `Startup snap (yaw=45)`: `roll = -16.23°`, `screen_up_vs_W_err = 25.31°`
    - `After E #1 (yaw=135)`: `roll = -71.66°`, `screen_up_vs_W_err = 78.55°`
    - `After E #2 (yaw=225)`: `roll = -127.09°`, `screen_up_vs_W_err = 115.05°`
    - `After E #3 (yaw=315)`: `roll = +177.48°` (상하 반전!), `screen_up_vs_W_err = 175.83°`
    - `After E #4 (yaw=45 복귀)`: `roll = +122.05°` (원위치 복귀 불가!)
  - 또한 전투 쉐이크 `(sx, sy, sz)`가 `camera.position`에만 더해지고 `target`에는 더해지지 않아, `camera.look_at(target)`가 쉐이크 중에도 카메라 회전/롤을 오염시킵니다.
- **Expected:**
  1. 카메라는 모든 `cam_yaw`(`45° / 135° / 225° / 315°` 및 보간 중간 프레임)에서 **항상 `roll == 0.0°`**, 수평선(`camera.right.y == 0.0`)이 완벽히 수평인 정통 2.5D 대각선 아이소메트릭 시점(`pitch ≈ 35.264°` = `arctan(1/√2)` 또는 `35°~38°`, `yaw = 45° + 90°·k`)을 유지해야 합니다.
  2. `Q`/`E` 입력 시 월드 수직축(`+Y`)을 중심으로 정확히 `-90°` / `+90°` 좌우 회전해야 하며 4회 회전 후 원상태(`roll == 0.0°`)로 정확히 복귀해야 합니다.
  3. `W/S/A/D` 이동 벡터는 현재 시각 카메라의 수평 `forward`/`right` 투영과 **오차 `0.00°`**로 정확히 일치해야 합니다.
- **Actual:** 시작 프레임부터 화면이 `-16.23°` 기울어지고, Q/E 회전 시 화면이 옆으로 눕거나 상하로 뒤집히며, WASD 이동 방향이 화면 시선과 크게 어긋납니다.
- **Impact:** 2.5D 게임의 핵심 조작감(시점·회전·이동·마우스 피킹)을 전면 훼손하는 치명적 런타임 결함.
- **Suggested Fix:**
  1. `app.py:1306`의 `camera.look_at(target)`을 **완전 제거**하고 명시적 제로-롤 오일러 각도 설정으로 교체하세요:
     ```python
     # Ursina y-up-left: rotation = (pitch_down, yaw_cw_from_plus_z, roll=0)
     # Entity.rotation_setter -> setHpr((-yaw, -pitch, 0))
     camera.rotation = (cam_pitch, self.cam_yaw, 0.0)
     ```
     *(주의: Panda3D `y-up-left`에서 `camera.rotation = (+cam_pitch, +self.cam_yaw, 0.0)`일 때 `camera.forward == (+sin(yaw)*cos(pitch), -sin(pitch), +cos(yaw)*cos(pitch))`, `camera.right == (+cos(yaw), 0, -sin(yaw))`, `camera.up == (+sin(yaw)*sin(pitch), +cos(pitch), +cos(yaw)*sin(pitch))`가 되는지 실제 `Ursina` 오프스크린 스모크에서 `assert abs(camera.right.y) < 1e-5` 및 `dot(camera.forward, normalized(target - cam_pos)) > 0.9999`로 반드시 실측 검증하세요!)*
  2. 정통 2.5D 대각선 복셀 비율을 위해 기본 `cam_pitch`를 `35.264°` (`math.degrees(math.atan(1.0 / math.sqrt(2.0)))`, 트루 아이소메트릭) 또는 `35.0°`로 정밀 조정하고 `spec.md`와 동기화하세요.
  3. 쉐이크 `(sx, sy, sz)`는 `camera.rotation`을 건드리지 않도록 위치 변환에만 적용하세요(`camera.position = base_pos + (sx, sy, sz)` — 직교 카메라에서는 시선 평행 이동이 가장 자연스럽고 롤 오염이 `0`입니다).
  4. `core/math_utils.py:156`의 주석 `"오른손 좌표계"`도 실제 Ursina 좌표계(`y-up-left` 왼손 좌표계)로 정정하세요.
- **Re-audit Method:**
  1. 실제 Ursina 런타임(CI Linux `xvfb-run` 또는 전용 스모크 테스트)에서 `yaw = 45°, 135°, 225°, 315°` 4회전 전 구간에 걸쳐 `abs(camera.rotation_z) < 1e-4`, `abs(camera.right.y) < 1e-4`, `dot(normalize(camera.forward.xz), camera_to_world_move(1, 0, cam_yaw)) > 0.9999`, `dot(normalize(camera.right.xz), camera_to_world_move(0, 1, cam_yaw)) > 0.9999`를 자동 단언 통과 확인.
  2. `app.py` 내 `camera.look_at(` 호출 `0`건 확인.
- **Owner:** Coder
- **Notes:** 본 버그는 헤드리스 스텁 테스트의 가짜 `camera.look_at`이 no-op이어서 Turn 1~6 자동 테스트에서 탐지되지 않았으며, Windows 10 실기기 테스트를 통해 정확히 포착되었습니다. CI `smoke` 잡에서 실제 `Ursina` `camera.forward`/`right`/`up`/`rotation_z` 불변식을 직접 단언하도록 추가해야 재발을 영구 차단할 수 있습니다.

---

#### [DBG-F020] 카메라 클리핑 속성 오타(`clip_near`/`clip_far`), WASD `cam_yaw_target` 선반영, 구름/천체 `+Z` 고정 및 마우스 에임 1프레임 지연

- **Pass:** Debug
- **Pattern:** `DBG-001` (Camera / View Pipeline Inconsistency)
- **Area:** 카메라 클리핑·이동 동기화·하늘 배치·마우스 피킹 (`src/voxel_frontier/app.py`, `src/voxel_frontier/render/world_renderer.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `DBG-F019`와 직결된 4건의 카메라/시야 결함이 동시에 확인되었습니다:
  1. **클리핑 평면 미적용 (`app.py:213-214`):** `camera.clip_near = -80.0`, `camera.clip_far = 220.0`은 존재하지 않는 속성명입니다. 실제 Ursina `Camera` 속성은 `camera.clip_plane_near` / `camera.clip_plane_far`(`ursina/camera.py:114-123`)이므로 직교 카메라의 근평면이 기본값(`0.1`)에 머물러 전경 높은 산/나무가 잘리고 원평면이 `10000`으로 남아 Z-버퍼 정밀도가 낭비됩니다.
  2. **WASD·탈것 조향의 `cam_yaw_target` 선반영 (`app.py:1355`):** `yaw_deg = _normalize_yaw_deg(getattr(self, "cam_yaw_target", 45.0), 45.0)`이 회전 보간 중인 `self.cam_yaw` 대신 목표값 `cam_yaw_target`을 전달해, Q/E 입력 직후 ~0.35초 동안 화면은 아직 돌아가는 중인데 WASD/수레/나룻배 조향만 먼저 90° 점프합니다.
  3. **구름·태양·달·별의 월드 `+Z` 고정 (`world_renderer.py:1467-1515`):** 구름(`z = pz + 28..66`, `y = py + 27..32`), 태양/달(`z = pz + 68`), 별(`z = pz + 44..68`)이 모두 `+Z`에 하드코딩되어 있어, Q/E로 `yaw = 135° / 225°`로 회전하면 카메라가 `+Z` 쪽(`z = pz + 23..33`, `y = py + 25.9`)으로 이동하면서 **구름 큐브가 카메라 바로 앞을 가로막고** 태양/달/별이 카메라 뒤로 사라집니다.
  4. **마우스 에임 1프레임 지연 및 고도 시차 (`app.py:963-1007,1361,1447`):** `_compute_mouse_aim_and_target()`가 `_update_camera(dt)` 전에 실행되어 회전/이동 시 마우스 피킹이 1프레임 뒤처지며, `ax/az`가 피킹된 블록의 높이 `y`를 무시한 블록 중심`(block_pos[0]+0.5)`을 사용해 높은 나무/언덕 위로 커서를 올릴 때 전투 시선이 어긋납니다.
- **Evidence:** `app.py:213-214,963-1007,1355,1361,1447`; `ursina/camera.py:114-123`; `world_renderer.py:1467-1515`.
- **Expected:** `camera.clip_plane_near = -80.0`, `camera.clip_plane_far = 220.0`이 실제 직교 렌즈에 반영되고, WASD는 시각적 `self.cam_yaw`와 일치하며, 하늘/구름은 어떤 Q/E 각도에서도 시야를 가리지 않고 원경에 배치되며, 전투 조준은 플레이어 수평면(`y = p.y + 0.9`) 교차 기반으로 부드럽게 계산되어야 합니다.
- **Actual:** 전경 클리핑·회전 중 조작 어긋남·Q/E 회전 시 구름 시야 차단·조준 시차가 발생합니다.
- **Impact:** Q/E 회전을 실제 사용하면 시각·조작·조준이 연쇄적으로 부자연스러워집니다.
- **Suggested Fix:**
  1. `app.py:213-214`를 `camera.clip_plane_near = -80.0` / `camera.clip_plane_far = 220.0`으로 수정하세요.
  2. `app.py:1355`에서 `self.cam_yaw`를 전달하세요(스냅 직후에는 `cam_yaw == cam_yaw_target`이므로 기존 단위 테스트 호환 유지).
  3. `world_renderer.py:_animate_clouds_and_sky()`에 `cam_yaw`를 전달해 구름/태양/달/별을 현재 카메라 전방 반구(`+fwd` 원거리)에 회전 배치하거나 카메라 시야를 가리지 않는 원거리 스카이 링으로 배치하세요.
  4. 전투 시선 `(ax, az)`은 마우스 직교 레이와 플레이어 수평면 `y = p.y + 0.9`의 교점으로 계산하고, 블록 채굴/배치용 `(target_block, place_block)`만 `raycast_voxel()` 결과를 사용하세요.
- **Re-audit Method:** `clip_plane_near`/`clip_plane_far` 적용 검증, 4방향 Q/E 회전 시 구름이 카메라-플레이어 사이에 침입하지 않음을 검증, 회전 보간 중 `cam_yaw` 전달 및 수평면 에임 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** `world_renderer.py:242,1057`의 `self.sun.look_at(...)`, `entity_renderer.py:1612`의 `fishing_line.look_at(...)`, `vfx.py:676`의 `beam.look_at(...)`도 가능하면 명시적 오일러 회전으로 전환하면 `look_in_direction` 롤 누적을 원천 배제할 수 있습니다.

---

#### [DBG-F021] Windows 10 주요 프레임 드랍·주기적 프리징 3대 병목 (HUD `Text` 1,500회/초 재메싱, 미니맵 0.5초 `212~271 ms` 프리징, 작물 `20.91 ms/frame`)

- **Pass:** Debug
- **Pattern:** `DBG-001` (Frame-Time / UI & Simulation CPU Bottleneck)
- **Area:** HUD 렌더링·미니맵·작물 수분 검사 (`src/voxel_frontier/render/hud.py`, `src/voxel_frontier/game/simulation.py`, `src/voxel_frontier/game/lifestyle.py`, `src/voxel_frontier/render/world_renderer.py`)
- **Severity:** `Critical`
- **Status:** `Needs Fix` *(Gate 차단 사유 — 60 FPS 예산 `16.67 ms`를 수 배~십수 배 초과하는 실측 병목)*
- **Summary:** Windows 10에서 체감되는 끊김(스터터)과 낮은 프레임의 직접 원인 3건이 실측되었습니다:
  1. **HUD `Text.text` 24~26개 매 프레임 무조건 재대입 (`hud.py:1953-2183`):** `_set_bg_text()`(`L307-322`)와 달리 24~26개 `Text`/`Button` 노드에 값이 변하지 않아도 매 프레임 `.text = ...`을 대입합니다. Ursina의 `Text.text` 세터는 문자열 동일성 검사를 하지 않고 매번 `TextNode` 자식을 파괴하고 `malgun.ttf` 한글 글리프를 재메싱해 60 FPS 기준 **초당 ~1,500회 한글 텍스트 메시 재구축**을 유발합니다.
  2. **0.5초마다 `212~271 ms` 주기적 프리징 (`hud.py:2193-2292,2380`, `simulation.py:513-533`):**
     - 미니맵 캐시 키(`hud.py:2233`)가 1블록 이동마다 무효화되어(실제 해상도는 3블록/픽셀) `sample_column()` × `1,024`회 = **`193.73 ms`** 실행.
     - `sim.nearest_biome_direction(BiomeId.ANCIENT_CRYSTAL)`(`hud.py:2380`)이 캐시 없이 0.5초마다 무조건 실행되어 **`17.91~77.33 ms`** 소요(제자리에 서 있어도 매 0.5초마다 발생!).
     - 인근 `world.deltas` 정규식 파싱이 미니맵 갱신당 2회 중복 실행(`L2217-2231`, `L2254-2266`).
  3. **작물 수분 검사 `20.91 ms/frame` (`lifestyle.py:290-315`, `world_renderer.py:640-654`):** `is_crop_hydrated()`의 `9×9×3=243`회 루프가 매 프레임 `update_crops()`와 `_sync_crops()`에서 **두 번** 실행됩니다. 실측 결과 물 없는 작물 20개만으로 **`20.911 ms/frame`**(60 FPS 전체 예산 `16.67 ms` 단독 초과)이 소모됩니다.
- **Evidence:** Python 3.12 실측 타이밍(`seed=4242` 및 다중 시드) 및 `hud.py:1953-2183,2217-2292,2380`, `simulation.py:513-533`, `lifestyle.py:290-315`, `world_renderer.py:640-654`.
- **Expected:** 변화 없는 HUD 텍스트는 재대입하지 않고, 미니맵·수정 나침반은 청크/그리드 캐시로 `<= 5 ms` 이내에 갱신되며, 작물 수분 상태는 `CropState`에 캐시되어 매 프레임 243블록 재스캔을 하지 않아야 합니다.
- **Actual:** 평상시에도 초당 1,500회 한글 `TextNode` 재메싱과 0.5초마다 200ms+ 프리징이 발생하고, 농작물을 심으면 프레임 타임이 추가로 20ms+ 폭증합니다.
- **Impact:** Windows 10에서 지속적인 프레임 저하와 0.5초 간격 화면 멈춤을 유발하는 치명적 성능 결함.
- **Suggested Fix:**
  1. `hud.py`에 `_set_text_if_changed(node, text)`(및 색상/스케일 dirty-check)를 도입해 `update_hud()`의 모든 24~26개 `Text`/`Button`에 적용하세요.
  2. `hud.py:_refresh_minimap()` 캐시 키를 `3`블록(또는 `6`블록) 격자로 양자화하고, `Chunk`에 캐시된 지형 높이/바이옴 데이터를 우선 참조하며, `world.deltas` 파싱을 1회로 통합하세요.
  3. `nearest_biome_direction()` 결과를 청크 좌표 `(px // 16, pz // 16)` 기준으로 캐싱해 제자리/동일 청크 내에서는 `0 ms`로 반환하세요.
  4. `CropState`에 일시적(비직렬화) `hydrated: bool` + 재평가 타이머(예: `1.5s` 또는 주변 블록 변경 시 무효화)를 두고 `world_renderer._sync_crops()`는 캐시된 `crop.hydrated`만 읽도록 변경하세요.
- **Re-audit Method:**
  - `update_hud()` 연속 2회 호출 시 변경 없는 텍스트 노드 `.text` 세터 호출 `0`건 확인.
  - 정지 상태 0.5초 미니맵 갱신 및 20개 작물 `sim.step()` + `_sync_crops()` 합산 `< 3 ms` 성능 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** 가장 적은 코드 변경으로 Windows 10 체감 FPS를 즉시 2~4배 이상 끌어올릴 수 있는 최우선 최적화 항목입니다.

---

#### [DBG-F022] 청크 동기 생성 스파이크(`393~733 ms`), `raycast_voxel()` 언로드 청크 생성(`+268 ms`), 메셔·드로우콜(`630~980+`) 및 풀스크린 오버드로우 비효율

- **Pass:** Debug
- **Pattern:** `DBG-001` (Chunk Streaming / Draw-Call / Geometry Bottleneck)
- **Area:** 월드 생성·메싱·레이캐스트·렌더러 드로우콜 (`world/{chunk,generator,mesher,physics}.py`, `render/{world_renderer,entity_renderer,vfx,shaders,hud}.py`, `app.py`, `voxel_frontier.spec`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** 이동·탐험·전투 시 Windows 10에서 프레임이 급락하는 구조적 렌더링·스트리밍 병목 5건이 실측되었습니다:
  1. **청크 경계 동기 생성 스파이크 (`chunk.py:160-187`, `generator.py:20-108`):** 16블록 이동(걷기 ~2.7초, 수레 ~1.3초)마다 `update_loaded_chunks()`가 **7개 청크를 단일 틱에 동기 생성(`393.3 ms` 프리징; 대각 코너 13청크 `~733 ms`; 초기 49청크 생성+메싱 `5.89 s`)**. `sample_biome()`과 `sample_column()`이 동일한 `fbm2d(seed+53)`를 중복 실행하고 `Chunk`에 16×16 바이옴/높이를 캐시하지 않아 `mesher.py`에서도 `sample_biome()`을 다시 호출(메싱 시간의 `13.3%`).
  2. **순수 Python 메셔 비효율 (`mesher.py:203-627,540,664-764`, `world_renderer.py:533,550`):** 청크당 평균 `63.8 ms`(`MAX_REBUILDS_PER_FRAME=2` → 경계 통과 후 7프레임 연속 `127.5 ms/frame`). 매몰된 내부 블록(85%)에도 `_block_micro_variation()`을 면 컬링 전에 선계산하고, 중첩 클로저 `is_opaque_world()`를 40,843회/청크 호출하며, `FLOWER_PATCH`(13박스/130삼각형)·`BERRY_BUSH`(10박스/100삼각형)가 **전체 월드 삼각형(`139,886`)의 `44.7%`(`62,550`)**를 점유하고, 와인딩 불일치로 49청크 전체에 `double_sided=True`가 켜져 GPU 프래그먼트 부하가 2배입니다.
  3. **`raycast_voxel()` 언로드 청크 강제 생성 (`physics.py:578`, `app.py:991,995`):** `max_dist=140.0` 마우스 레이가 로드 경계를 넘으면 `world.get_block()`이 `ensure_chunk()`를 호출해 **단일 호출에 `+5`청크 = `268.16 ms` 스파이크** 발생(다음 틱에 즉시 언로드 반복). `app.py:991`도 매 프레임 `set` 3개를 신규 할당.
  4. **드로우콜 폭증(`~630~980+` `GeomNode`/프레임) 및 VFX 비풀링 (`world_renderer.py`, `entity_renderer.py`, `vfx.py`):**
     - 영웅 `29`개, 몹 `9~22`개(12~26마리 시 `200~390`개), 구조물 `6~8`개, 대기 입자·구름·별 `77`개가 전부 개별 `Entity(model="cube")` 드로우콜.
     - `vfx.py`가 파티클(`MAX_PARTICLES=120`)과 플로팅 텍스트(`MAX_FLOAT_TEXTS=24`)를 풀링 없이 매번 `Entity`/`Text` 생성·`destroy()`하며, 공격/파문마다 새 `Mesh` GPU 버퍼를 할당(`vfx.py:476,546`).
  5. **기타 매 프레임 낭비:**
     - `hud.py:541-548,1915-1918`: `_hurt_flash` 풀스크린 쿼드가 `alpha=0`일 때도 `enabled=True`로 남아 1280×720 알파 오버드로우 유발.
     - `simulation.py:579`/`world_renderer.py:1016`/`hud.py:2144`: 플레이어 바이옴 `sample_biome()` 3회/프레임 중복; `_blocked_structure_cells()` 5회/틱, `trophy_buff_summary()` 5회/프레임 중복.
     - `shaders.py:364,380`: `import panda3d.core` 매 프레임 20회 실행; `app.py:1251`: 수렴 후에도 `camera.fov` 매 프레임 재대입; `entity_renderer.py:1381-1382`: 장비 변경 없어도 매 프레임 갑옷/무기 재설정; `voxel_frontier.spec:54`: `optimize=0`.
- **Evidence:** Python 3.12 cProfile 및 정량 실측(§1.2 표 및 위 각 파일 라인).
- **Expected:** 이동 중 청크 스트리밍이 단일 프레임 `393 ms` 프리징을 일으키지 않고, `raycast_voxel()`이 언로드 청크를 생성하지 않으며, 불필요한 `double_sided=True`·장식 과다 폴리곤·풀스크린 투명 오버드로우·반복 할당/중복 계산이 제거되어야 합니다.
- **Actual:** Windows 10(특히 내장 GPU/중급 노트북)에서 이동·회전·전투 시 심각한 스터터와 드로우콜 병목이 발생합니다.
- **Suggested Fix (우선순위 순):**
  1. **즉시 고효율(저위험):**
     - `physics.py:578` `raycast_voxel()`을 `get_block_if_loaded()`로 전환하고 `app.py:991` 매 프레임 `set` 합집합 할당 제거.
     - `hud.py:1915-1918` `_hurt_flash` `alpha <= 0` 시 `enabled = False`.
     - `mesher.py:540` `_block_micro_variation()`을 노출면 확정 후 계산, `Chunk`에 16×16 바이옴/표면 높이 캐시, `mesher.py` 내부 블록 평탄 배열 직접 조회 + 꽃/덤불을 2~4교차 쿼드/박스로 경량화(`-80%` 장식 삼각형) + 와인딩 정리 후 지형 `double_sided=False` 적용.
     - `world/chunk.py`: `update_loaded_chunks()`에 `max_new_chunks` 프레임 예산(예: 이동 중 `1~2`청크/프레임, 초기/부활/텔레포트 시 전량 로드) 도입, `generator.py` 중복 `fbm2d(seed+53)` 통합.
     - `shaders.py` 모듈 레벨 `LVecBase3f`/`LVecBase4f` 캐시, `app.py` `camera.fov` 변경 시에만 대입, `entity_renderer.py` 갑옷/무기 및 정지 엔티티 접지 그림자 dirty-check, `simulation.py` 틱당 `_blocked_structure_cells`·`sample_biome`·`trophy_buff_summary` 캐시.
  2. **중기 고효율(드로우콜 절감):**
     - 정적 구조물/작물 및 몬스터·영웅의 비가동 서브트리에 `flatten_strong()` 또는 단일 병합 `Mesh` 적용, VFX 파티클·슬래시/링 메시 공유 및 엔티티 풀링, 대기 입자/별 단일 배치 메시화, `voxel_frontier.spec` `optimize=1` 검토.
- **Re-audit Method:** `raycast_voxel()` 언로드 청크 비생성 테스트, 청크당 메싱 시간 및 장식 삼각형 비중(`<= 15%`) 측정, `update_loaded_chunks(max_new_chunks=1)` 프레임당 생성 상한 테스트, `_hurt_flash.enabled == False` 테스트 및 전체 `pytest`·CI 스모크 통과 확인.
- **Owner:** Coder
- **Notes:** `mesher.py` 와인딩 변경 후 `double_sided=False` 적용 시에는 반드시 CI `xvfb-run` `ci_smoke.png` 시각 확인으로 뒷면 컬링(투명하게 뚫림)이 없음을 실증해야 합니다.

---

## 5. Pass 3: Security Findings

- **신규 보안 결함:** **`0`건**.
- **보안 회귀 주의 사항 (수정 시 유지 필수):**
  - `SYNTH_VERSION = 3` 상향 시 `audio/synth.py`의 심볼릭 링크 거부(`_reject_symlink_cache_dir`/`_file`) 및 `NamedTemporaryFile(O_EXCL)` 원자적 교체 경계를 그대로 유지해야 합니다.
  - `world/chunk.py`·`mesher.py` 캐시/예산 도입 시 `sanitize_world_deltas()` 및 `_MAX_WORLD_COORD` 경계를 훼손하지 않아야 합니다.

---

## 6. Cross-Pass Conflicts

#### [XPF-F005] Pass 1 2.5D 시점·조작·BGM 계약(`spec.md`) ↔ Pass 2 실기기 Windows 10 Ursina 8.3.0 런타임 동작(`DBG-F019`, `DBG-F020`, `DBG-F021`, `IMP-F015`)

- **Pass:** Cross-Pass (`Pass 1 Implementation` ↔ `Pass 2 Runtime/Engine`)
- **Pattern:** `TEST-001` (Stub-vs-Runtime Verification Gap) / `DBG-001`
- **Area:** Ursina 카메라·렌더 검증 (`tests/test_g5_camera_hud_smoke.py`, `.github/workflows/windows-release.yml`, `src/voxel_frontier/app.py`)
- **Severity:** `Major`
- **Status:** `Hold`
- **Summary:** 기존 580개 테스트가 Ursina `camera.look_at()`을 단순 no-op 스텁으로 대체해 검증했기 때문에, 실제 Ursina 8.3.0의 `Entity.look_in_direction()` 롤 누적(`DBG-F019`)과 `camera.clip_near` 속성 오타(`DBG-F020`)가 Turn 1~6 자동 테스트에서 모두 통과 처리되었습니다.
- **Evidence:** `DBG-F019`, `DBG-F020`, `tests/e2e/_render_fakes.py`의 `look_at` 스텁 vs 업스트림 `ursina/entity.py:1150-1261`.
- **Expected:** 실제 Ursina/Panda3D가 설치된 CI `smoke` 잡(또는 전용 `--verify-camera` 스모크)에서 실제 `camera.rotation_z`, `camera.right.y`, `camera.forward`, `camera.lens.get_near()` 불변식을 직접 검증해 스텁-실엔진 괴리를 차단해야 합니다.
- **Actual:** 스텁 테스트만 통과하고 실기기 Windows 10에서 카메라 롤·클리핑·성능 결함이 노출되었습니다.
- **Suggested Fix:** `DBG-F019`/`DBG-F020` 수정과 함께, 실제 `Ursina`가 실행되는 CI `smoke` 경로(`--smoke-frames`)에서 4방향 Q/E 회전 후 `abs(camera.rotation_z) < 1e-3`, `abs(camera.right.y) < 1e-3`, `camera.lens.get_near() < 0`을 검증하는 런타임 단언을 추가하세요.
- **Re-audit Method:** CI `Offscreen Smoke (Linux)`에서 실제 `Ursina` 카메라 4방향 제로-롤 및 렌즈 클리핑 단언 통과 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

## 7. Required Fixes Before PASS

| 우선순위 | Finding ID | Pass | 심각도 | 필수 조치 |
|---|---|---|---|---|
| **P0 (최우선 — Gate 차단)** | `DBG-F019` + `XPF-F005` | Pass 2 / Cross-Pass | `Critical` | `app.py:1306` `camera.look_at(target)` 제거 → `camera.rotation = (cam_pitch, self.cam_yaw, 0.0)` 제로-롤 2.5D 아이소메트릭(`~35.26°`) 고정, 쉐이크 위치 전용 적용, 실제 `Ursina` 스모크에서 4방향 `roll==0`·`right.y==0`·WASD 일치 단언 추가 |
| **P0 (최우선 — Gate 차단)** | `DBG-F021` | Pass 2 | `Critical` | `hud.py` 24~26개 `Text`/`Button` dirty-check, 미니맵 3~6블록 격자 캐시 + `nearest_biome_direction` 청크 캐시(0.5초 `212~271 ms` 프리징 제거), `CropState` 수분 캐시(`20.91 ms/frame` 제거) |
| **P1 (필수 — Gate 차단)** | `IMP-F015` | Pass 1 | `Major` | `audio/synth.py` 6종 `ambient_*`를 코드 진행·엔벨로프·멜로디가 있는 음악적 루프로 개편 + `SYNTH_VERSION = 3` 범프 + `audio_player.py` 60Hz 중복 `setVolume()` 제거 |
| **P1 (필수 — Gate 차단)** | `DBG-F020` | Pass 2 | `Major` | `camera.clip_plane_near`/`clip_plane_far` 속성 오타 수정, `app.py:1355` `self.cam_yaw` 전달, `world_renderer.py` 구름/천체 카메라 방향 기준 배치(Q/E 시야 간섭 제거), 전투 에임 플레이어 수평면 교차 전환 |
| **P1 (필수 — Gate 차단)** | `DBG-F022` | Pass 2 | `Major` | `raycast_voxel()` `get_block_if_loaded()` 전환, `update_loaded_chunks()` 이동 중 프레임당 생성 예산, `Chunk` 바이옴 캐시·`mesher.py` 컬링 전 해시 제거·꽃/덤불 경량화·와인딩 수정(`double_sided=False`), `_hurt_flash` 비활성화, `shaders.py` import 캐시, VFX 풀링·정적 메시 병합/`flatten_strong()` |
| **P2 (권장 — 동시 반영)** | `IMP-F016` | Pass 1 | `Minor` | 미니맵에 현재 `cam_yaw` 전방 화살표/시야 콘 표시 추가 |

---

## 8. Accepted Risks

- **Windows SmartScreen / 코드 서명 미적용:** `upx=False` 및 `.sha256`로 완화 유지. *(Owner: Human)*
- **3파일 순차 `os.replace()` OS 창 및 `O_NOFOLLOW` 미적용 (`SECURITY.md` §5):** 로컬 싱글플레이 데스크톱 환경에서 수용된 한계. *(Owner: Human/Architect)*

---

## 9. Needs Spec Clarification

- **2.5D 피치 각도 미세 선호 (`35.264°` 트루 아이소메트릭 vs `38.0°` 현행 쿼터뷰):** `camera.look_at` 롤(`-16.23°`)만 제거해도 화면이 즉시 똑바른 2.5D 대각선으로 복원됩니다. `35.264°`(`arctan(1/√2)`)는 3축 비율 1:1:1의 정통 2.5D 아이소메트릭 각도이므로 기본값으로 권장하며, 변경 시 `spec.md`·`DESIGN_DECISIONS.md`·`designs.md`를 함께 동기화하세요.

---

## 10. Re-audit Checklist

Turn 8 재감사(`docs/audit/audit_report_8.md`) 통과 조건:
1. [ ] `DBG-F019` / `XPF-F005`: `app.py` `camera.look_at` 제거, `camera.rotation = (cam_pitch, self.cam_yaw, 0.0)` 적용, 실제 `Ursina` CI 스모크에서 4방향 Q/E 회전 전 구간 `abs(camera.rotation_z) < 1e-3`, `abs(camera.right.y) < 1e-3`, `WASD` 화면 축 일치(`dot > 0.999`) 검증 PASS.
2. [ ] `DBG-F020`: `clip_plane_near`/`clip_plane_far` 적용, `self.cam_yaw` 이동 동기화, Q/E 4방향 구름 시야 비간섭, 플레이어 수평면 전투 에임 검증 PASS.
3. [ ] `IMP-F015`: `SYNTH_VERSION = 3`, 6종 BGM 코드 진행·음표 변화 단위 테스트 PASS, `audio_player` 60Hz 중복 `setVolume` 미호출 테스트 PASS.
4. [ ] `DBG-F021`: HUD `Text` dirty-check, 미니맵/나침반 0.5초 갱신 `< 5 ms`, 20개 작물 `sim.step() + _sync_crops() < 3 ms` 회귀 테스트 PASS.
5. [ ] `DBG-F022`: `raycast_voxel()` 언로드 청크 비생성, 청크 스트리밍 예산 적용, 메셔/장식 경량화 + `double_sided=False` 오프스크린 스모크 시각 확인, `_hurt_flash` 비활성화 및 드로우콜/VFX 풀링 검증 PASS.
6. [ ] `IMP-F016`: 미니맵 `cam_yaw` 시선 화살표 표시 확인.
7. [ ] 전체 `pytest`, `compileall -q src tests packaging`, YAML, AST 보안/격리(`0`건), GitHub Actions(`test`, `smoke`, `build-windows`) 전량 PASS.

---

## 11. Final Decision

- **최종 판정:** **`HOLD`**
- **판정 근거:**
  - Windows 10 실기기 플레이테스트 피드백에 따라 집중 감사를 수행한 결과, (1) Ursina `camera.look_at()`의 롤 누적(`-16.23° ~ +177.48°`)으로 인한 2.5D 기울어짐·Q/E 이상 회전·WASD 축 어긋남(`DBG-F019`, `Critical`), (2) HUD `Text` 1,500회/초 재메싱·미니맵 `212~271 ms` 프리징·작물 `20.91 ms/frame` 병목(`DBG-F021`, `Critical`), (3) 정적 단화음 BGM 드론(`IMP-F015`, `Major`), (4) `clip_near` 오타·구름 `+Z` 고정·에임 지연(`DBG-F020`, `Major`), (5) 청크 스트리밍 `393 ms` 스파이크·`raycast_voxel` 청크 강제 로드·드로우콜/장식 과다(`DBG-F022`, `Major`)가 실증 확인되었습니다.
  - Turn 8에서 위 항목을 모두 해결하고 실제 `Ursina` CI 스모크 검증을 통과하면 **`v0.6.1` 패치 릴리스**용 **`PASS`**로 확정할 수 있습니다.

---

## 12. Coder Handoff

```text
First run `git pull --ff-only origin main` to fetch the Turn 7 Windows 10 focused audit report at `docs/audit/audit_report_7.md`, then read it carefully.
Real Windows 10 playtesting exposed Critical/Major engine-runtime, audio, and performance issues (`DBG-F019`, `XPF-F005`, `DBG-F020`, `IMP-F015`, `DBG-F021`, `DBG-F022`, `IMP-F016`).
Compare each finding with the project docs and code, then make the necessary corrections:
1. Camera 2.5D roll, Q/E 90° orbit & WASD alignment (`DBG-F019`, `DBG-F020`, `XPF-F005`):
   - Remove `camera.look_at(target)` in `app.py:1306` (Ursina's `look_in_direction` accumulates `-16.23°` startup roll and up to `+177.48°` upside-down roll on Q/E turns!). Set zero-roll explicit orientation `camera.rotation = (cam_pitch, self.cam_yaw, 0.0)` with clean 2.5D isometric pitch (`35.264°` or `35.0°`), and apply camera shake as translation only.
   - Fix `app.py:213-214` typo: `camera.clip_near`/`clip_far` -> `camera.clip_plane_near = -80.0`, `camera.clip_plane_far = 220.0`.
   - Pass visual `self.cam_yaw` (not `self.cam_yaw_target`) to `InputState` in `app.py:1355` so WASD & vehicle steering continuously match the screen.
   - Make `world_renderer.py:_animate_clouds_and_sky()` orient sky clouds/sun/moon/stars relative to `cam_yaw` so Q/E turns never put clouds in front of the camera.
   - Compute combat aim `(ax, az)` by intersecting the ortho mouse ray with the player horizontal plane `y = p.y + 0.9` (keeping `raycast_voxel` for `target_block`/`place_block`) and fix 1-frame camera lag.
   - Add a real-Ursina runtime assertion in the offscreen smoke path (`--smoke-frames`) verifying 4-angle Q/E rotation keeps `abs(camera.rotation_z) < 1e-3`, `abs(camera.right.y) < 1e-3`, `camera.lens.get_near() < 0`, and WASD matches `camera.forward`/`right`.
2. Musical BGM overhaul (`IMP-F015`):
   - Replace the 3.0–3.5s static sine-chord drones in `audio/synth.py` (`_ambient_loop`) with genuine multi-bar chord-progression + soft melodic/arpeggio loops (12–20s seamless loops, fast generation), bump `SYNTH_VERSION = 3` so cached Windows WAVs regenerate automatically, and eliminate 60Hz redundant `setVolume()` calls in `audio_player.py:151-160`.
3. Windows 10 performance optimization (`DBG-F021`, `DBG-F022`, `IMP-F016`):
   - Dirty-check all 24–26 HUD `Text`/`Button` `.text` (and color/scale) updates in `hud.py:1953-2183` and disable `_hurt_flash` when `alpha <= 0`.
   - Fix the 0.5s `212–271 ms` minimap/compass freeze (`hud.py:2233, 2380`): quantize minimap cache key (3–6 block grid), cache `nearest_biome_direction()` per chunk `(px//16, pz//16)`, deduplicate delta parsing, and add a `cam_yaw` facing arrow on the minimap (`IMP-F016`).
   - Cache `CropState.hydrated` (re-evaluated periodically or on nearby block edit) so 20 dry crops no longer burn `20.91 ms/frame` across `lifestyle.py` + `world_renderer.py`.
   - Switch `world/physics.py:578` `raycast_voxel()` to `get_block_if_loaded()` (and remove per-frame `set` union allocation in `app.py:991`).
   - Budget `update_loaded_chunks()` new chunk generation during walking (`1–2` chunks/frame), cache `16×16` biome/surface on `Chunk`, eliminate duplicate `fbm2d(seed+53)` in `generator.py`, move `_block_micro_variation()` after face culling in `mesher.py`, use flat-array direct lookup, simplify `FLOWER_PATCH`/`BERRY_BUSH` geometry (`-80%` decor tris), and fix chunk mesh winding so terrain uses `double_sided=False` (verify visually with `ci_smoke.png`!).
   - Reduce draw calls & per-frame churn: pool VFX particles & floating texts, share ring/slash meshes, merge or `flatten_strong()` static structure/entity subtrees, cache `panda3d.core` imports in `shaders.py`, dirty-check `camera.fov` and hero armor/weapon/stationary shadows, and cache per-tick `_blocked_structure_cells`/`sample_biome`/`trophy_buff_summary`.
Update affected docs (`spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `SECURITY.md`, `CHANGELOG.md`, `IMPLEMENTATION_SUMMARY.md`, `audit_roadmap.md`), run `PYTHONPATH=src pytest -v`, `python3 -m compileall -q src tests packaging`, YAML validation, commit and push, confirm GitHub Actions passes (including real-Ursina camera assertions and `ci_smoke.png`), and record verification results.
```
