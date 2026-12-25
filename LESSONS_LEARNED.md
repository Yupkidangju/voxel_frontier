# 복셀 프론티어 (Voxel Frontier) — 교훈 및 엔지니어링 회고 (`LESSONS_LEARNED.md`)

> 문서 버전: `0.5.0` (`[Unreleased]` 그래픽·물리 업그레이드 및 Turn 4~5 감사 보완 반영) | 기준 문서: `spec.md`, `DESIGN_DECISIONS.md`, `CHANGELOG.md`

본 문서는 Phase 1~4 개발, Turn 1~5 독립 감사(`docs/audit/audit_report_1.md`~`audit_report_5.md`), Windows PyInstaller 패키징(`c799600`), `v0.5.0` 유기적 연결성·완성도 업그레이드(M1~M5 + E2E + Final F22), 그리고 `[Unreleased]` 그래픽·물리 표현 업그레이드(G1~G5 + E2E `gfx-phys-v1` + Final `F18`) 및 Turn 4~5 감사 보완 과정에서 실제로 발견·해결한 핵심 엔지니어링 교훈을 정리합니다.

---

## 1. 단일 진실 원천(SSoT)과 중복 상수 제거
- **문제**: 초기에는 `UPGRADE_COSTS`, `MAX_UPGRADE_LEVEL`, `CURRENT_SCHEMA_VERSION`, `MAX_DAY_NUMBER`, 보스 ID 집합, 스테이션 카테고리 매핑, 이벤트 문자열이 여러 모듈에 흩어져 있어 수정 시 불일치(예: `toast.station_ready`, `waypoints[:6]` 절단, `bridge_plank` 증식)가 반복 발생했습니다.
- **교훈**:
  - 모든 게임 수치·비용·제단·마일스톤·스테이션 메타(`is_station`, `craft_category`)는 `data/catalog.py` 단일 진실 원천으로 모읍니다.
  - 이벤트 식별자는 자유 문자열 대신 `EventKind(str, Enum)`(`34`종)으로 통합해 `str` 직렬화 호환성과 정적/자동 전수 검증을 동시에 달성합니다.
  - 레시피→설치→파괴 보너스 드랍까지 포함한 보존(conservation) 검사를 자동 테스트에 넣어 무한 복사 루프를 구조적으로 차단합니다.

## 2. 대형 도메인 모듈 분해와 비순환 DAG
- **문제**: `game/simulation.py`가 `1,761` LOC까지 비대해지며 농사·방어·탈것·보스·유적·직렬화가 한 파일에 강결합되어 변경 영향 범위 추적이 어려웠습니다.
- **교훈**:
  - 도메인 경계(`persistence.py`, `landmarks.py`, `lifestyle.py`, `defense.py`, `transport.py`, `bosses.py`, `milestones.py`)로 순수 함수/헬퍼를 분리하고, `if TYPE_CHECKING:` 타입 참조로 순환 import 없는 DAG를 유지했습니다(`v0.5.0` 기준 `simulation.py` `1,761 → 888` LOC, `-49.6%`; 이후 G2 운동학/`PhysicsCue`, F18 Tier 5 강화 및 Turn 4 보완 후 `1,403` LOC로 여전히 비순환 DAG 유지).
  - UI/렌더러가 내부 상태를 직접 뒤지지 않도록 `UpgradeInfo`, `InteractPrompt`, `BossStatus`, `MilestoneStatus` 등 읽기 전용 프레젠테이션 쿼리 헬퍼를 계약화하면 헤드리스 테스트와 UI 연동이 모두 단순해집니다.

## 3. 경계 조건 · 부동소수점 · Python `bool` 함정
- **문제**:
  - Python에서 `isinstance(True, int)`가 `True`이므로 변조 JSON의 `true`/`false`가 정수 `1`/`0`으로 통과합니다.
  - `10**400` 같은 극단적 정수는 `float()` 변환 시 `OverflowError`를 발생시킵니다.
  - 작물 성장 `stage = min(3, int(growth // 33.4))`는 `3 * 33.4 = 100.2 > 100.0` 때문에 `growth == 100.0`에서도 영원히 `stage == 2`에 멈췄습니다.
  - 2D 거리(`math.hypot(dx, dz)`)로 수직 오차를 놓치거나 `is_water(wx, sy-1, wz)`로 지형 표면을 오판하고, 나무 잎 위에 유적이 스폰되는 결함이 있었습니다.
  - 동일 초 내 저장된 월드 슬롯은 초 단위 ISO 타임스탬프에서 정렬 순서가 역전될 수 있었습니다.
- **교훈**:
  - 역직렬화 헬퍼(`_safe_int`, `_finite_float`)는 `bool` 배제, `OverflowError` 포착, `math.isfinite()` 검증을 기본으로 둡니다.
  - 부동소수점 경계는 명시적 조건(`3 if crop.growth >= 100.0 else ...`)으로 처리합니다.
  - 3D 거리 계산은 3인자 `math.hypot(dx, dy, dz)`를 사용하고, 유적/지형 배치는 `LEAVES`/`WOOD_LOG`를 건너뛰는 `get_terrain_surface_y()`를 기준으로 합니다.
  - 정렬용 ISO 타임스탬프에는 `timespec="microseconds"`를 지정합니다.

## 4. 크로스 플랫폼 한글 경로와 렌더링 엔진 특성
- **문제**:
  - Windows 한글 사용자 경로를 Panda3D `loadTexture`/`loadSfx`/`saveScreenshot`에 일반 `str`로 넘기면 경로 인코딩 실패가 발생할 수 있습니다.
  - Ursina 8.3.0에서 `color.rgb`는 0~1 스케일이며(`rgb32`/`rgba32` 사용 필요), `Button.text_entity`는 `z - 0.01`, `Text.create_background`는 `z + 0.01`을 사용해 Z-레이어링이 틀어지면 텍스트/배경이 뒤집힙니다.
  - `window.aspect_ratio`는 `mouse.x`에 이미 반영되어 있어 직교 레이 원점에서 이중 곱셈하면 화면 좌우 끝 피킹이 크게 어긋났습니다(`DBG-F001`).
  - PyInstaller `--onedir` GUI 모드(`console=False`)에서는 `sys.stdout`/`sys.stderr`가 `None`이 되고 `tkinter`가 제외되어 있으므로 표준 스트림 대체와 파일 로깅, 비-`tkinter` Win32 오류 안내(`ctypes.windll.user32.MessageBoxW`)가 필요합니다.
- **교훈**:
  - 모든 Panda3D 파일 I/O 경계(`world_renderer.py`, `audio_player.py`, `app.py`)에서 `Filename.fromOsSpecific()`을 통일 사용하고, `saveScreenshot()` 반환 `bool`을 반드시 검사합니다.
  - 직교 카메라 레이 계산은 순수 함수(`compute_ortho_ray_origin`)로 분리해 단위 테스트합니다.
  - 스모크 실행은 `--no-save`(및 `main()`/`VoxelFrontierApp.__init__()` 공통 `smoke_frames > 0` 기본값)로 `saves/` 오염을 차단합니다.

## 5. 한국어 UI 가독성 · 약어 충돌 · 오디오 채널 분리
- **문제**:
  - `제련/요리`처럼 긴 카테고리 탭을 자르면 `"제련/요"`로 절단되고, 3~5글자 한국어 약어(`n=3,4,5`)에서 서로 다른 아이템/구조물이 동일한 라벨로 충돌했습니다.
  - `AudioPlayer`가 공유 `Sound` 객체의 볼륨을 직접 변경하면 효과음을 재생할 때마다 볼륨이 드리프트하고, `ambient_*`가 일반 SFX처럼 호출될 위험이 있었습니다.
  - 제작·강화·텔레포트 시 `app.py`가 수동으로 `"ui_click"`/`"levelup"`을 재생하면서 동시에 `GameEvent` 사운드가 발생해 중복 효과음이 났으며, 원거리 포탑 타격이 카메라를 흔들었습니다.
- **교훈**:
  - 제작 탭을 `전체/기초/시설/건축/제련/요리/연금/장비`로 분리하고 공백 제거 기준 한국어 약어 충돌 검사를 자동화합니다.
  - `AudioPlayer`는 불변 `_base_volumes`로 볼륨 드리프트를 원천 차단하고, `SFX`/`BGM` 채널과 `ambient_*` 트랙을 명확히 분리합니다.
  - 이벤트 기반 효과음은 `consume_pending_events()` 단일 경로로 플러시해 중복 SFX를 제거하고, 원거리 타격/포탑/함정 이벤트에는 3D 거리 기반 음량 감쇠와 카메라 흔들림 억제를 적용합니다.

## 6. AST 기반 보안 · 엔진 격리 · 정적 검증
- **문제**: 단순 문자열 검색(`grep`)은 `execute_craft` 같은 정상 식별자에서 오탐을 내는 반면, `builtins`/`sys.modules`/`importlib`/`runpy` 우회는 놓칠 수 있습니다.
- **교훈**:
  - `tests/e2e/test_contracts_and_security.py`와 `_ast_helpers.py`에서 AST 수준으로 금지 호출(`__import__`, `exec`, `eval`), 위험 직렬화 모듈(`pickle`, `_pickle`, `cPickle`, `marshal`, `shelve`, `runpy`), 헤드리스 패키지(`core`, `data`, `world`, `game`, `audio`)의 `ursina`/`panda3d`/`direct` import를 강제합니다.
  - `app.py`의 `tr()` 호출과 `ko.json` 키 일치 검사, 34개 `EventKind` 핸들러 커버리지 검사도 AST로 자동 검증해 문서/코드 드리프트를 조기에 차단합니다.
  - 사용자 토스트에는 내부 예외 문자열을 그대로 노출하지 않고 로그 파일(`logs/voxel_frontier.log`)에만 상세 사유를 남깁니다.

## 7. 패키징 · CI 계약 보호
- **문제**: `pyproject.toml`에 PEP 639 `license = "Apache-2.0"`을 추가하면서 `requires = ["setuptools>=68.0"]`를 유지하면 구버전 `setuptools 68.1.2`에서 빌드가 즉시 실패합니다. 반대로 `license = {text = ...}`는 `setuptools 84+`에서 `2027-Feb-18` 제거 경고를 발생시킵니다.
- **교훈**:
  - PEP 639 `license = "Apache-2.0"` 사용 시 `[build-system].requires = ["setuptools>=77.0"]`로 함께 상향해 경고와 호환성 실패를 모두 제거합니다.
  - CI 스모크 단계는 `--no-save`, `VOXEL_FRONTIER_HOME` 격리, `test -s ci_smoke.png` 검사를 포함해 빈/실패 스크린샷을 조용히 통과시키지 않습니다.

## 8. GLSL 130 · Mesa `llvmpipe` · Ursina/Panda3D 렌더링 함정
- **문제**:
  - Ursina에서 `DirectionalLight(shadows=True)` 또는 `lit_with_shadows_shader`를 활성화하면 Linux `xvfb-run` Mesa `llvmpipe` 소프트웨어 GL 환경에서 C++ 세그폴트(exit `139`)가 발생했습니다.
  - `scene.fog_density = 0.0022`(스칼라)는 Ursina 선형 안개 범위 설정에서 의도대로 동작하지 않아 근경·원경 전체가 뿌옇게 워시아웃되었고, `Shader(default_input=...)`를 비워 두지 않으면 `world_root.setShaderInput()` 전파를 자식 노드가 기본값으로 덮어썼습니다.
  - Panda3D에서 동일 `Mesh` 인스턴스를 여러 엔티티가 공유하거나, `dt=1e308`을 회전/위상 곱셈에 그대로 넘기면 씬 그래프 행렬에 `NaN`이 유입되어 렌더링이 파손됩니다.
- **교훈**:
  - `llvmpipe` 안전을 위해 섀도우 맵을 영구 배제하고, `world/mesher.py` 컬럼 하늘/수관 그림자 + `render/atlas.py` 순수 PIL 방사형 접지 그림자 + `render/shaders.py` 인라인 GLSL 130(`default_input={}`, 구형 드라이버/스텁 자동 폴백) + 선형 안개 범위 튜플 `(56.0, 118.0)` + 2차 감쇠 점광원 `(1.0, 0.08, 0.028)`을 조합합니다.
  - 메시 빌더는 엔티티마다 독립 `Mesh` 인스턴스를 생성하고, 모든 카메라/위상/셰이더 유니폼 입력은 `safe_dt` 클램프(`[0.0, 0.1]`)와 float32 유한 클램프(`[0.0, 1e6]`)를 거쳐 `1e308`/`10**400` 오버플로를 차단합니다.

## 9. 5-스텁 로더 격리 · 비례 감쇠 운동학 · CPU↔GPU 단일 진실 원천
- **문제**:
  - 테스트 스위트에 존재하는 5개의 독립 렌더 스텁 로더와 `object.__new__` 부분 픽스처는 모듈 스냅샷 범위가 각각 달라, `app.py`나 `hud.py`가 새 `render/*` 엔진 모듈을 직접 import하면 스텁 경계가 깨집니다.
  - 이동 관성에 고정 가속 클램프를 적용하면 `dt=0.01` 첫 틱 `buff_speed_mult=2.0` 속도 비율(`2.0x`) 계약이 깨지며, 수면 파동 상수를 Python과 GLSL에 이중 정의하면 나룻배·찌·드랍과 수면 메시 높이가 어긋납니다.
  - 바운스 3D 파편을 단순 평면 `y=0` 판정으로 처리하면 고지대 지형을 관통하거나 지지 블록이 파괴된 뒤 공중에 떠 있었습니다.
- **교훈**:
  - 신규 `render/{shaders,mesh_builders,vfx}.py`는 최상위 엔진 import를 두지 않고 지연 import로 격리하며, `app.py`와 `hud.py`는 이 모듈들을 직접 import하지 않습니다(`hud.py`는 순수 PIL인 `atlas.build_vignette_image`만 import). 모든 신규 필드·메서드는 `getattr(..., default)`/`callable(...)`로 방어합니다.
  - 플레이어 이동은 목표 속도 비례 지수 감쇠 + 해제 시 표면 마찰 감속(`SURFACE_MATERIALS`) 모델을 사용해 첫 틱 `2.0x` 버프 비율과 자연스러운 제동감을 동시에 만족합니다.
  - `world/physics.py:WATER_WAVE_PARAMS`를 CPU `sample_water_wave()`와 GPU 수면 셰이더의 단일 진실 원천으로 공유하고, 3D 파편은 `world.is_solid` 스윕 충돌과 정착 후 재낙하 검사로 지형 정합성을 유지합니다.
