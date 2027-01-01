# 복셀 프론티어 (Voxel Frontier) — 교훈 및 엔지니어링 회고 (`LESSONS_LEARNED.md`)

> 문서 버전: `0.8.1` (`v0.8.0` Phases 1~4 + Turn 12~13 재감사 `PASS` + Meta-Audit #1 & Meta Re-Audit #1 하드닝 완료) | 기준 문서: `spec.md`, `DESIGN_DECISIONS.md`, `CHANGELOG.md`

본 문서는 Phase 1~4 개발, Turn 1~13 독립 감사(`docs/audit/audit_report_1.md`~`audit_report_13.md`), Windows PyInstaller 패키징(`c799600`), `v0.5.0` 유기적 연결성·완성도 업그레이드(M1~M5 + E2E + Final F22), `v0.6.0` 그래픽·물리 표현 업그레이드(G1~G5 + E2E `gfx-phys-v1` + Final `F18`), `v0.7.0` 거점·도로·다리·포탈·상점·안전지대 업그레이드(S1~S4 + E2E + Final `F16`), `v0.7.1` Turn 9~11 감사 보완(`PASS` 최종 승인), 그리고 `v0.8.0` Phases 1~4 및 Turn 12~13 감사 보완(`PASS` 최종 승인) 과정에서 실제로 발견·해결한 핵심 엔지니어링 교훈을 정리합니다.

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
  - 도메인 경계(`persistence.py`, `landmarks.py`, `lifestyle.py`, `defense.py`, `transport.py`, `bosses.py`, `milestones.py`, `economy.py`, `settlements_runtime.py` — 총 9개 서브모듈)로 순수 함수/헬퍼를 분리하고, `if TYPE_CHECKING:` 타입 참조로 순환 import 없는 DAG를 유지했습니다(`v0.5.0` 기준 `simulation.py` `1,761 → 888` LOC, `-49.6%`; 이후 G2 운동학/`PhysicsCue`, Turn 4~8 보완 및 `v0.7.0` 거점·경제·안전지대·Final `F16` 강화 후 `1,660` LOC로 여전히 비순환 DAG 유지).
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

## 10. 절차적 거점·도로·다리·경제·안전지대 설계 교훈 (`v0.7.0`)
- **원시 지형 불변성과 오버레이 계층 분리 (Option A)**:
  - `WorldGenerator.sample_column()`을 직접 평탄화하면 시드 기반 기존 테스트·유적·스폰 불변식이 연쇄 파손됩니다.
  - 스폰 보호 구역(`x ∈ [-12, 18], z ∈ [-5, 17]`)을 명시적으로 비우고 4-레이어 `ChunkOverlay`(정지·복셀·표면 캐시·수관 억제)를 `generate_chunk_data()` 마지막에 적용하면 `world_delta` 비대화 없이 기존 시드 호환과 사실적 거점·도로·다리를 동시에 달성할 수 있습니다.
- **지형-물리-수송 교차 검증**:
  - 다리 높이만 올리면 경사로에 1블록 초과 단차가 생기고, 낮추면 나룻배 통항(`y=15, 16`)이 막히며, 교각이 강바닥에 접지되지 않거나 `is_road_step`이 건물 벽에 오탐되면 플레이어가 벽을 타고 오르는 결함이 발생합니다. 실제 `move_and_collide_detailed()`와 `transport._has_rowboat_clearance()`를 멀티 시드(30~96시드) 청크 생성 위에서 직접 교차 검증해야 합니다.
- **정확 유리수(`Fraction`) 제로-차익거래 & 14점 안전지대 봉쇄**:
  - 경제 시스템은 부동소수점 근사 대신 `fractions.Fraction` 벨만-포드 검증으로 모든 79아이템·57레시피·21블록 보너스 드랍 조합의 차익거래 부재를 수학적으로 증명해야 합니다.
  - 안전지대는 스폰만 막으면 투사체 터널링·사전 몹 피격·여관 아침 스킵 습격 무임승차·보스 세이브 복원 우회가 생기므로 14개 경로 전수 매트릭스 테스트가 필수적입니다.
- **스텁 격리·광원 풀 통합·HUD/미니맵 경계 보존**:
  - 3D 거점 시설과 NPC를 추가할 때도 `world_renderer.settlement_nodes`/`entity_renderer.npc_nodes`를 기존 계약 구조체(`struct_nodes`/`crop_nodes`/`grave_nodes`)와 엄격히 분리하고 6슬롯 `PointLight` 풀을 결정론적 점수로 통합했습니다.
  - `hud.py` 신규 모달(`show_shop`/`show_portal`/`show_inn`)은 `show_waypoint` 이후·`update_hud` 이전에 배치해 기존 소스 분할·Z-순서·Pause 8버튼 계약을 보존하고, 미니맵 외곽 방향 핍은 종류별 최인접 1개씩만 그려 `seed=42` 기존 픽셀 단언(`(3, 0)` `water_sample`) 충돌을 예방했습니다.
- **Final `F16` Tier 5 화이트박스 적대적 검증 교훈**:
  - **스텁이 가리는 실엔진 Ursina 8.3 계약**: 스텁 `Button`이 `on_click=None`을 묵묵히 허용하면 `show_inventory`·`show_title`·`show_paused`·`show_dead`의 실제 Ursina 8.3 `TypeError`가 단위 테스트에서 가려집니다. 모든 nullable `on_click`에 `_click_kw()`를 일관 적용하고 `_StrictUrsina8Button`으로 회귀를 고정해야 합니다.
  - **Python 3.11+ `4,300`자리 정수 제한 · `±1e308` 뺄셈 오버플로 · Panda3D float32 `TransformState`**: `10**5000` 정수는 `str()`/`f"{v:,}"` 단계에서 `ValueError`, `10**400` XP는 `int / int` 나눗셈에서 `OverflowError`, 양극단 `±1e308` 뺄셈은 `inf`, `1e308` 3D 좌표는 Panda3D C++ float32 `TransformState` `AssertionError`를 유발합니다. HUD 정수/골드/XP 상한 클램프, 미니맵 델타 유한 검사, 렌더러 `[-1e6, 1e6]` 좌표 클램프, 영속성-런타임 단일 `1e7` 상한 일치로 전 경계를 닫아야 합니다.

## 11. Turn 9~11 실실행 종합 감사 및 `v0.7.1` 최종 승인 교훈
- **1D 중심선 평활화 vs 2D 4-인접 1-Lipschitz(`|dy| <= 1`) 불변식**:
  - 도로 중심선만 1차원으로 평활화하면 다중 차선(좌/우 1블록)과 근접 도로 합류부에서 `2~6`블록 수직 절벽이 잔존합니다. `top_deck_xz` 조립 직후 거점 게이트·스폰 지선 상한을 고정한 $O(|V|)$ 버킷 큐 2D 4-인접 1-Lipschitz 완화를 적용하면 20/20 시드(미공개 7시드 포함)에서 도로·교량 절벽을 `0`건으로 수학적 보장할 수 있습니다.
- **언로드 청크 가드의 전 도메인 일관성 (`DBG-F015` → `DBG-F029` / `DBG-F033`)**:
  - 포탈 이동으로 플레이어가 원거리로 점프하면 포탑·함정·비행 투사체·NPC·접지 그림자 캐시 중 하나만 `ensure_chunk()`를 호출하거나 미로드 폴백 높이를 캐시해도 청크 스래싱·원격 AFK 보스 처치·그림자 영구 소실이 발생합니다. 모든 월드 조회를 `is_chunk_loaded_at()` + `*_if_loaded` 계열로 통일하고 미로드 폴백은 캐시하지 않아야 합니다.
- **결정론적 회귀 단언 vs 공유 CI 러너 벽시계 지터**:
  - 미니맵 최적화(`DBG-F034`, `11.11 → 4.40 ms`)를 순수 `< 5.0 ms` 벽시계 임계치로만 검증하면 공유 VM CPU 지터(`5.09 ms`)에 간헐적 실패가 발생할 수 있습니다. `road_cell_kind()` `0`회 호출 카운터와 `_minimap_road_cache` 크기 불변성을 주 단언으로 잠그고 CI-안전 상한(`< 8.5 ms`)을 병행해야 결정론적 안정성과 성능 회귀 방어를 동시에 달성합니다.
- **릴리스 아티팩트 6중 포렌식 교차 검증**:
  - `pyproject.toml` · `__version__` · Git 태그 · 10종 루트 문서 · GitHub Actions CI(`--self-check OK`) · 발행된 ZIP의 `sha256sum -c` 및 `PYZ.pyz` 바이트코드 버전/모듈 TOC(`44/44`)까지 확인해야 배포 패키지 무결성이 완전히 닫힙니다.

## 12. `v0.8.0` 5배 확장 · 3단계 리쉬 · Opt-in `.glb` · HUD 개편 교훈
- **패키지 분할 시 `i18n` 상대 경로 & 100% 재수출 패리티**:
  - `data/catalog.py`를 `data/catalog/` 12모듈 패키지로 분할할 때 `Path(__file__).parent / "i18n"`은 한 단계 깊어지므로 `parent.parent / "i18n"`으로 교정해야 하며, `_DEFAULT_SURFACE_MATERIAL`/`_DEFAULT_MOB_PHYSICS`/`_LANG_RE` 같은 내부 심볼까지 `__init__.py`에서 재수출해야 기존 테스트 회귀를 0건으로 유지할 수 있습니다.
- **380아이템 규모의 `n=3,4,5` 한국어 약어 충돌 & 2계층 자동 경제 검증**:
  - 380개 아이템에서 `"서리철 검/도끼/대검"` 같은 3음절 티어 접두사는 즉시 `n=3` 충돌을 일으킵니다. 2음절 어근(`청동/백은/빙철/흑요/창공/벽정/수렵/설수`)과 스킬명 선행 명명으로 자연스러운 한국어와 `0` 충돌을 동시에 달성했고, 엄격 비순환 DAG 레시피 + 2계층 `Fraction` Bellman-Ford(`verify_zero_arbitrage()`, 중앙 마진 `1.2800`)로 수작업 가격표 유지 한계를 제거했습니다.
- **bare 클래스명 정규화 & 보스 제단 `MAIN_BOSS_IDS` 격리**:
  - `resolve_weapon_class()`가 `"weapon_bow"`뿐 아니라 `"bow"`도 인식하지 않으면 이중 호출 시 모든 원거리 무기가 `"sword"`로 축소되어 투사체가 발사되지 않습니다. 또한 중간보스 `crystal_arbiter` 추가 시 `PEDESTAL_SPECS`가 `BOSS_IDS` 대신 `MAIN_BOSS_IDS`를 순회하도록 격리해야 `crystal_pedestal ↔ crystal_lord` 매핑이 깨지지 않습니다.
- **렌더 모듈 AST 한국어 스캔(`IMP-F013`) & Opt-in `.glb` 무해 폴백**:
  - `render/*.py` 내부의 헬퍼 함수(`_warn_once(...)`)에 한국어 로그 문자열을 넘기면 `test_imp_f013`이 하드코딩 UI 문자열로 감지하므로 진단 로그는 ASCII 영문으로 유지합니다. `tools/import_glb.py`를 `src/` 외부에 격리하고 기본 `data/models/registry.json`을 `{}`로 비워 두어 100만+ 폴리곤 `.glb` 변환 준비와 Windows `.exe` 경량성·보안 불변식을 양립시켰습니다.
- **Phase 4 HUD 정상 프레임 `0`회 `.text` 쓰기 & `K` 스킬 모달 격리**:
  - 7슬롯 장비·54칸 배낭·8제작대·4스킬바·9상태이상·중간/레어보스 보스바·미니맵 정예 핍을 추가하면서도 모든 상시 `play_root` 위젯에 dirty-check를 일관 적용해 정상 프레임 `.text` 쓰기를 `0`회로 유지하고, 전 모달 버튼에 `**_click_kw(...)`를 강제해 Ursina 8.3 호환성을 보존했습니다.

## 13. Turn 12~13 종합 실실행 감사 보완 및 최종 승인 교훈 (`docs/audit/audit_report_12.md` → `audit_report_13.md` `PASS`)
- **`harvest_yield_bonus` 보존 불변식 & `large_chest` 상자 유형 단일 원천 (`DBG-F036`, `DBG-F037`)**:
  - `harvest_yield_bonus = 0` 기준 경제 검증만으로는 초반 `bronze_pickaxe`(+5%)부터 성립하는 배치→채굴 무한 블록 복제(`34`개 골드 차익거래 루프)를 발견할 수 없습니다. `_mine_block()`에서 `world.deltas` 배치 셀을 사전 검사해 보너스를 차단하고 `HARVEST_YIELD_ELIGIBLE_BLOCKS`(천연 비설치 22종) 화이트리스트와 `hyb=1.0` Bellman-Ford 검증을 상시 강제해야 합니다.
  - 또한 `simulation.py`와 `persistence.py`가 상자 구조물 유형을 따로 열거하면 신규 `large_chest`의 36칸 내용물이 재로드 시 조용히 삭제되므로 공용 상수 `_CHEST_STRUCTURE_TYPES = frozenset({"chest", "large_chest"})`와 디스크 왕복 테스트로 묶어야 합니다.
- **느슨한 `FakeEntity` 스텁 vs 엄격 Panda3D `NodePath`/`Actor` 계약 (`DBG-F047`, `DBG-F053`)**:
  - `FakeEntity` 스텁이 `.color`/`.position` 임의 속성을 허용하면 실제 C++ Panda3D `NodePath`의 `AttributeError` 크래시와 `Actor`의 죽은 파이썬 속성(보빙·틴트 무작동)이 테스트에서 가려집니다. `GlbRigHandle`에 `set_local_offset()`(`setPos` 우선)과 `set_tint()`(`setColorScale` 우선, 텍스처 GLB 중립 `(1,1,1,1)` 기준)을 캡슐화하고 `__slots__` 엄격 스텁으로 검증하며, `(resolved_path, mtime_ns, size)` SHA·템플릿 캐시와 `actor is not root` 가드로 중복 디스크 해싱·이중 `removeNode()`를 제거해야 합니다.
- **비신뢰 바이너리(bufferless glTF OOM DoS) & 원자적 스테이징 검증 (`SEC-F009`~`F011`, `DBG-F048`~`F049`)**:
  - glTF 2.0 `bufferView` 생략(제로-초기화) 접근자는 단 `240 B` 파일로 `2.24 GiB` 할당을 유발할 수 있고, `--verify` 이전에 산출물과 `registry.json`을 덮어쓰면 실패 시 영구 오염이 잔존합니다. 사전 할당 상한(`count <= 4_000_000`, `<= 64 MB`)·반복 스택 DFS(`depth <= 256`)·`math.isfinite`/OOB 인덱스 검사·`bool`-as-`int` 차단·필수 64-hex `sha256` Fail-Closed를 강제하고, 임시 스테이징에서 `--verify`를 통과한 뒤에만 원자적 교체·커밋해야 합니다.
- **전투·투사체·UI 교차 경계 패리티 (`IMP-F024`~`F029`, `DBG-F038`~`F046`, `SEC-F012`~`F013`)**:
  - 근접 경로에만 적용한 스킬 시너지(`hunters_mark`/`berserk_roar`/`shadow_step`)·안전지대 가드·치사 DoT 사망 판정이 투사체/스킬/직접 API 호출에서 누락되기 쉽고, 가방과 상점이 별도 필터 규칙을 쓰면 `380`종 중 `86`종(포션 `32`종 포함)이 UI에서 사라집니다. `damage_monster() -> float` 실피해 반환, 단일 `inventory.classify_item_category()` 분류, 활성 `InputField` 단축키 억제, 그리고 `380/380` 전 아이템 도달성 클로저 회귀 테스트로 모든 교차 경계를 잠가야 합니다.

## 14. Meta-Audit #1 교차-시스템 플레이 가능성·프레임 안정성 교훈 (`docs/audit/meta_audit_report_1.md`)
- **카탈로그 자기참조 도달성 vs 실제 생성 지형·카메라 도달성 (`META-F001`, `META-F002`, `META-F007`)**:
  - `FISHING_LOOT_TABLE`과 `BLOCK_DEFS`만 그래프 닫힘으로 검사하면, 실제 지형에서 설산 고도(`min_h=21 > SEA_LEVEL=14`)에 수면 타일이 0개여서 설산 어종이 100% 미획득이거나, 신규 8종 광석이 전부 지하에만 매립되어 `35.2644°` 직교 카메라 레이캐스트로 채굴할 수 없는 교차-시스템 사각지대가 가려집니다. `tests/e2e/test_content_integrity.py`에 실제 `WorldMap` 지형 기반 도달성 테스트를 상시 편입해야 합니다.
- **오버레이 모달의 시뮬레이션 일시정지 패리티 & 캠프 상한 축출 정책 (`META-F003`, `META-F004`)**:
  - `INVENTORY`처럼 `sim.mode != PLAYING`으로 일시정지되는 화면과 `_skills_open`/`_milestones_open`처럼 `PLAYING` 위에 뜨는 오버레이를 다르게 처리하면 `INVENTORY → K` 클릭 한 번으로 조용히 일시정지가 해제되어 플레이어가 무방비로 사망합니다. 모든 입력-차단 오버레이는 `modal_open` 단일 조건으로 `sim.step()`을 멈춰야 하며, 상한(`MAX_ELITE_CAMPS=256`)이 있는 영속 테이블은 처치된 1회성 레어보스를 즉시 회수하고 활성 쿨다운 항목을 보존하는 축출 규칙 + 호위 잔여 상태 영속화가 필수입니다.
- **핫 루프의 숨은 $O(N^2)$ 데이터클래스 비교 · `Enum(int)` 생성 · 텍스처 캐시 키 (`META-F005`, `META-F006`)**:
  - 프로파일링 결과 `sim.step()` `7.44 ms/tick` 병목의 핵심은 60 Hz 256-캠프 스캔, 매 충돌 호출마다 `BlockId(int)` `IntEnum` 생성, 그리고 `if mob not in sim.monsters:`의 $O(N^2)$ 데이터클래스 값 비교였습니다. 2 Hz 쓰로틀 + 정수 룩업 테이블 + `entity_id` 집합 조회로 **`3.14 ms/tick`**까지 절감했고, `128×128` NPC 텍스처를 `(role, variant)`로 공유 + `32×32` 노이즈 테이블 기반으로 전환해 첫 도시 프리즈를 **`294.7 ms → 16.10 ms`**로 단축했습니다.
