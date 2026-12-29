# 복셀 프론티어 (Voxel Frontier) — 설계 의사결정 기록 (`DESIGN_DECISIONS.md`)

> 문서 버전: `0.7.1` + `v0.8.0` `[Unreleased]` (Phases 1~4 구현 및 Turn 12 감사 보완 완료, `ADR-015`~`ADR-018`) | 기준 문서: `spec.md`

---

## ADR-001: 렌더링 엔진으로 Ursina (Panda3D 기반) 선택
- **맥락**: 파이썬으로 진짜 3D 복셀 그래픽과 쿼터뷰 직교 카메라, 조명·그림자, 90° 회전을 지원해야 한다.
- **결정**: Ursina (`panda3d` 위 래퍼)를 렌더링/UI 계층으로 사용한다.
- **검토한 대안 및 기각 사유**:
  - `pygame-ce` 2.5D 아이소메트릭: 호환성은 좋으나 자유로운 90° 회전, 3D 조명, 진짜 복셀 메시 표현에 한계가 있음.
  - 순수 `Panda3D`: 제어권은 높지만 UI·엔티티 보일러플레이트가 길어 초기 개발 속도가 저하됨.
  - `ModernGL + pygame`: 셰이더 성능은 우수하나 UI/폰트/입력 계층을 처음부터 작성해야 하는 복잡도가 큼.
- **결과**: Ursina의 `Entity`/`Mesh`/`Orthographic` 카메라로 빠르게 구축하고, 성능이 필요한 청크 메시만 Panda3D 친화 단일 버퍼 `Mesh`로 최적화한다.

## ADR-002: 헤드리스 코어 / 렌더링 계층 완전 분리
- **맥락**: Ursina/Panda3D는 GPU·디스플레이 드라이버 의존성이 있다. 로직 안정성과 자동 테스트 가능성을 확보해야 한다.
- **결정**: `core/`, `world/`, `game/`, `data/`, `audio/`에서 `ursina`/`panda3d` import를 금지하고, `SimulationEngine.step(dt, inp) -> list[GameEvent]` 계약을 통해 렌더러와 연결한다.
- **대안**: Ursina `Entity` 서브클래스에 모든 전투·인벤토리·월드 생성을 직접 구현 → 헤드리스 단위 테스트 불가 및 유지보수 난이도 급증으로 기각.
- **결과**: 모든 핵심 로직을 `pytest`로 디스플레이 없이 결정론적 검증 가능하다.

## ADR-003: 청크 기반 무한 월드 + 노출면 컬링 & 4단계 코너 AO
- **맥락**: 무한 월드의 모든 블록을 개별 Ursina `Entity`로 생성하면 수만 개 드로우콜로 실행 불가능해진다.
- **결정**: `16×16×48` 청크 단위로 불투명 노출면과 물 표면을 각각 단일 `Mesh`로 병합(culled meshing)하고, 인접 이웃 블록 점유 여부에 따라 정점 컬러에 4단계 코너 AO(`1.0, 0.84, 0.68, 0.54`)를 베이킹한다. 프레임당 최대 `2`개 청크 리빌드(단, 플레이어가 직접 수정한 청크는 즉시 동기 리빌드).
- **대안**: 블록별 개별 `Entity` (성능 붕괴로 기각) / 풀 그리디 메싱 + 커스텀 UV 타일링 셰이더 (Phase 1에서 구현 복잡도 대비 이득이 적어 추후 확장 후보로 보류).
- **결과**: `7×7=49` 활성 청크가 단 수십~백 개 이하 드로우콜로 안정 렌더링된다.

## ADR-004: 다중 슬롯 JSON 델타 저장 (원자적 교체)
- **맥락**: 무한 월드의 전체 복셀 데이터를 매번 저장하면 파일이 급격히 커지고 저장 지연이 생긴다.
- **결정**: 시드(`seed`)는 고정하고, 플레이어가 수정한 블록(`world_delta.json`), 구조물, 보관함, 묘비, 플레이어 상태만 슬롯별 JSON에 저장한다. `*.tmp` 쓰기 + `os.replace`로 원자적 교체를 보장한다.
- **대안**: `pickle` (보안·버전 호환 취약으로 기각) / 전체 청크 바이너리 덤프 (초기 용량 과다로 기각).
- **결과**: 저장 파일이 가볍고 사람이 읽고 디버깅하기 쉬우며, 크래시 손상 위험이 낮다.

## ADR-005: 절차적 텍스처 아틀라스 & 절차적 WAV 오디오
- **맥락**: 외부 에셋 파일 없이 단일 저장소에서 즉시 실행·검증 가능해야 하며, 복셀 표면과 타격/채굴 손맛을 제공해야 한다.
- **결정**: `render/atlas.py`에서 Pillow로 픽셀 노이즈가 입혀진 타일 아틀라스(`voxel_atlas.png`)를 생성하고, `audio/synth.py`에서 순수 Python(`wave`, `struct`, `math`)으로 16-bit 22050Hz SFX 및 잔잔한 앰비언트 루프를 `.cache/audio/`에 생성한다.
- **대안**: 무음/단색 폴백 (타격감·시각 완성도 부족으로 기각) / 외부 다운로드 에셋 (라이선스·오프라인 재현성 리스크로 기각).
- **결과**: 별도 에셋 설치 없이 즉시 실행되며, 추후 외부 에셋으로 파일 교체도 용이하다.

## ADR-006: 소프트코어 사망 페널티 & 액티브 스킬 키 분리
- **맥락**: `Q`/`E`가 카메라 회전, `1~9`가 핫바 선택으로 예약되어 있어 스킬 단축키 충돌을 피해야 한다. 사망 페널티는 생존 긴장감과 핵&슬래시 쾌적함의 균형이 필요하다.
- **결정**: 액티브 스킬 3종을 왼손 접근성이 좋은 `R`(회오리), `V`(대지 강타), `C`(활력 파동)에 배치하고, 사망 시 장비/레벨 보존 + 비장착 자원 `35%` 묘비 드랍 + 모닥불 부활(소프트코어)로 확정한다.
- **결과**: 조작 충돌이 없으며, 죽어도 진행도가 완전히 초기화되는 좌절을 방지한다.

## ADR-007: Phase 2~3 작물·탈것·보스 상태 통합 및 저장 스키마 v2 하위 호환
- **맥락**: Phase 2(농사·요리·낚시·함정)와 Phase 3(철로/수레·나룻배·웨이포인트·보스 3종)을 헤드리스 시뮬레이션 계층 안에 일관되게 편입해야 한다.
- **결정**: `CropState`, `FishingState`, `VehicleEntity`를 `game/entities.py`에 추가하고, `world_delta.json`에 `crops`/`vehicles` 필드를 추가한다(`schema_version: 2`). 기존 v1 저장 파일은 해당 필드를 빈 리스트로 폴백해 로드한다. 보스 소환은 3종의 제작형 토템 아이템(`forest_totem`, `mountain_core`, `crystal_sigil`)으로 명시적 트리거해 원치 않는 조기 보스전을 방지한다.
- **결과**: Phase 2~3 모든 로직을 기존과 동일하게 `pytest`로 완전 검증 가능하며, 기존 세이브와의 호환성을 유지한다.

## ADR-008: 결정론적 유적 랜드마크(중복 방지), 슬롯형 강화 메타, GitLab CI/CD 구성
- **맥락**: 무한 월드 탐험 동기 부여, 장기 장비 성장 목표, 그리고 향후 GitLab 기반 자동 테스트/릴리스 파이프라인이 필요하다.
- **결정**:
  1. 유적 보물 상자는 `claimed_landmarks` 집합(`world_delta.json` `schema_version: 3`)으로 1회 생성을 보장한다.
  2. 장비 강화 수치(`+0~+5`)는 `ItemStack` 구조를 깨뜨리지 않고 `PlayerState.gear_upgrades` 맵(`weapon`/`tool`/`armor`)에 저장해 기존 세이브 호환성을 100% 유지한다.
  3. `.gitlab-ci.yml`에 `test` → `smoke`(`xvfb-run`) → `build` → `release`(`v*` 태그) 4단계를 정의한다.
- **결과**: 리로드 시 보물 무한 복사 버그가 없으며, 장비 교체 시에도 강화 숙련이 유지되어 핵&슬래시 성장 쾌적도가 높아지고, GitLab push 즉시 CI/CD 릴리스가 가능하다.

## ADR-009: Turn 1 독립 감사 보완 (직교 레이·보안 경계·경로 중앙화·의존성 경량화)
- **맥락**: Turn 1 독립 감사(`docs/audit/audit_report_1.md`)에서 직교 카메라 수평 `aspect_ratio` 이중 곱셈, 심볼릭 링크/손상 JSON 미방어, 미사용 `numpy` 선언 및 `cwd` 경로 의존, 모닥불 즉시 회복 악용, 사망 드랍 범위 모호성이 지적되었다.
- **결정**:
  1. 직교 마우스 레이 원점 계산을 `core/math_utils.py:compute_ortho_ray_origin()` 순수 함수로 분리해 `mouse.x * fov`만 곱한다.
  2. `SaveStore`의 디렉터리·파일 모든 연산에서 심볼릭 링크를 거부하고 `_safe_slot_file()`로 경계를 검증하며, 손상/변조 JSON은 예외를 포착해 안전 복구(`None`)하고 `_restore_snapshot()`/`ensure_chunk()`에서 카탈로그 ID·범위·유한 좌표를 검증한다.
  3. 미사용 `numpy`를 제거하고 `requirements.txt`(런타임)와 `requirements-dev.txt`(`pytest`)를 분리하며, `core/config.py:resolve_runtime_root()`로 `VOXEL_FRONTIER_HOME` → 개발 루트 → OS 사용자 데이터 경로 순 해석을 중앙화한다.
  4. 모닥불 `F` 상호작용의 즉시 `+20 HP` 회복은 최초 활성화 1회로 제한하고, 사망 35% 드랍 대상은 `resource`/`block`/`food`(`qty >= 2`)로 `spec.md`에 명문화한다. 방어 포탑 피해(`18`)는 고정 피해로 명시한다.
- **결과**: 데스크톱 에임/채굴/보관함/보안 경계가 일치하고, 패키징 설치 실행 시 읽기 전용 CWD에서도 안전하게 동작한다.

## ADR-010: Windows PyInstaller `--onedir` 데스크톱 패키징 및 GitHub Actions 릴리스 병행
- **맥락**: Turn 2 재감사 `PASS`(`a153a8b`) 이후 일반 Windows 사용자가 Python 환경 없이 실행 가능한 배포판과 자동 릴리스 파이프라인을 구축했고(`c799600`), Turn 3 감사(`docs/audit/audit_report_3.md`, `HOLD`)에서 미실행 `.exe` 배포(`DBG-F008`/`XPF-F003`), 초기 import 전 stdio/로깅 부재(`DBG-F009`), 평면 ZIP·태그 버전 검증 누락(`DBG-F010`), Actions 가변 태그/Node 20 deprecation·무제한 로그(`SEC-F005`)가 지적되었다.
- **결정**:
  1. `voxel_frontier.spec`(`--onedir`, `upx=False`, 기본 `console=False`, 디버그 시 `VF_BUILD_CONSOLE=1`, `tkinter` 제외)과 `packaging/pyinstaller_entry.py`를 통해 `ursina`/`panda3d`/`gltf`/`direct`/`data/i18n/ko.json`을 번들링한다.
  2. `packaging/pyinstaller_entry.py`는 `from voxel_frontier.app import main`(및 `ursina`/`panda3d` import) **이전**에 `sys.frozen` stdio 보정(`os.devnull`)과 심볼릭 링크·경계 검사가 적용된 `RotatingFileHandler(maxBytes=2_000_000, backupCount=3)` 부트스트랩 로깅을 먼저 설정한다. `core/config.py:resolve_runtime_root()`는 `sys.frozen` 실행 시 개발 체크아웃 탐색을 건너뛰고 `%LOCALAPPDATA%/voxel_frontier`로 고정하며, `app.py:_configure_logging()`도 동일한 심볼릭 링크·경계 검사 및 `RotatingFileHandler`를 적용한다. 치명적 오류 시 `win32` + `frozen` + 비대화형(`--smoke-frames`/`--self-check`)이 아닌 경우에만 `ctypes.windll.user32.MessageBoxW`로 안내한다.
  3. `.github/workflows/windows-release.yml`의 모든 액션을 Node 24 호환 전체 40자리 커밋 SHA로 핀닝하고, `test`(Linux `compileall src tests packaging` + `pytest`) → `smoke`(`xvfb-run` + `--no-save` + `ci_smoke.png` 크기 검사) → `build-windows`(태그 `vX.Y.Z == v<pyproject.toml version>` 일치 강제 → PyInstaller → `dist/VoxelFrontier/VoxelFrontier.exe --self-check` 결정론적 기동/로그 검증(종료 코드 `0`, `self-check OK`, 트레이스백/오류/`saves/` 부재) → `VoxelFrontier/` 최상위 폴더 포함 `Compress-Archive` + 엔트리 검증 + `.sha256`) → `release`(`v*.*.*` 태그 푸시 시 `gh release create`)를 자동화하며 `.gitlab-ci.yml`을 병행 유지한다.
- **검토한 대안 및 기각 사유**: `--onefile`+`UPX`(추출 지연 및 백신 오탐 증가로 기각), `tkinter` 오류 다이얼로그(번들 용량 증가 및 `spec` 제외 충돌로 기각), `windows-latest`에서 OpenGL 창 생성 의존 스모크만 단독 강제(GDI Generic OpenGL 1.1 불안정으로 기각 → 결정론적 `--self-check` 필수 게이트 + Linux `xvfb-run` 실렌더 스모크 이원화).
- **결과**: 태그-버전 불일치·기동 불능 바이너리·평면 ZIP·로그 무제한 증가·가변 Action 태그 리스크를 구조적으로 차단하며, 실기기 GPU/OpenAL/`malgun.ttf` 체감 및 SmartScreen 코드 서명은 잔여 리스크(`audit_report_3.md` §8)로 관리한다.

## ADR-011: 유기적 연결성·모듈화 아키텍처 개편 (`v0.5.0`)
- **맥락**: Phase 1~4 구현 완료 후 기능 간 단절(제작/강화/이벤트/오디오/HUD 불일치), `simulation.py` 비대화(`1,761` LOC), 중복 상수, 증표 용도 부재, 일부 익스플로잇(`bridge_plank` 복사, `crop.stage` 미도달, 야간 리로드)이 확인되었다.
- **결정**:
  1. `game/simulation.py`를 비순환 DAG 헤드리스 서브모듈 7종(`persistence.py`, `landmarks.py`, `lifestyle.py`, `defense.py`, `transport.py`, `bosses.py`, `milestones.py`)으로 분해해 `888` LOC(`-49.6%`) 얇은 코디네이터로 유지하고, 읽기 전용 프레젠테이션 쿼리/액션 헬퍼 13종 및 frozen 데이터클래스 4종(`UpgradeInfo`, `InteractPrompt`, `BossStatus`, `MilestoneStatus`)을 노출한다.
  2. 자유 문자열 이벤트를 `EventKind(str, Enum)` `34`종으로 통합하고, `app.py`에서 전수 처리 + `consume_pending_events()` 단일 플러시(중복 SFX 제거) + 3D 거리 기반 음량 감쇠·원거리 카메라 흔들림 억제를 적용한다.
  3. `data/catalog.py` 단일 진실 원천을 강화한다(`UPGRADE_COSTS`, `MAX_UPGRADE_LEVEL`, `StructureDef.is_station`/`craft_category`, 구리 티어 장비 2종, 증표 제단 3종 가호/챔피언 보너스, 개척 마일스톤 8종). `core/types.py`에 `CURRENT_SCHEMA_VERSION=3`, `MAX_DAY_NUMBER=1_000_000`을 중앙화한다.
  4. `audio/synth.py`(`SYNTH_VERSION=2`, `29` WAV: 앰비언트 `6` + SFX `23`)와 `render/atlas.py`(`ATLAS_VERSION=2`, `256×256` 자체 검증 캐시)를 버전 마커 기반으로 관리하며, `AudioPlayer`는 불변 `_base_volumes`로 볼륨 드리프트를 차단하고 `SFX`/`BGM` 채널을 분리한다.
  5. `WorldSnapshot` v3에 하위 호환 선택 필드(`day_night_state`, `drops`, `active_boss`, `riding_vehicle_id`)를 추가하고, `SaveStore`는 3파일 사전 심볼릭 링크 검사 + `allow_nan=False` 사전 직렬화 + `.tmp` `fsync` 후 `os.replace` 커밋으로 원자성을 강화한다.
  6. `pyproject.toml`은 PEP 639 `license = "Apache-2.0"` 및 `[build-system].requires = ["setuptools>=77.0"]`를 함께 채택하고, Turn 3 보완과 함께 `v0.5.0`으로 릴리스한다.
- **결과**: 핵심 게임 루프(채집→제작→강화→생활→방어→유적→웨이포인트→3대 보스→제단→마일스톤)가 단일 계약으로 연결되었고, `tests/e2e/` AST 보안·무결성·스텁 스위트와 결합해 회귀를 조기에 차단한다.

## ADR-012: 순수 절차적 그래픽·셰이더·물리 표현 업그레이드 아키텍처 (`v0.6.0`)
- **맥락**: `v0.5.0` 기준으로 기능·구조 연결성은 완성되었으나, 스칼라 `scene.fog_density`로 인한 안개 워시아웃, 단조로운 16×16 텍스처·단순 블록형 캐릭터/몬스터/보스, 즉각 정지·직선 탄도·무관성 탈것 등 그래픽과 물리 연출 표현력에 한계가 존재했다. 동시에 외부 에셋·`numpy` 금지, 헤드리스 AST 격리, `EventKind` 34종·`synth.py` 29트랙·`256×256` 아틀라스·`CURRENT_SCHEMA_VERSION=3`·5개 렌더 스텁 로더 호환, Linux `xvfb-run` Mesa `llvmpipe` 안정성을 무손상으로 유지해야 했다.
- **결정**:
  1. **인라인 GLSL 130 셰이더 & `llvmpipe` 안전 그림자 정책**: `DirectionalLight(shadows=True)` 및 `lit_with_shadows_shader`는 Mesa `llvmpipe`에서 세그폴트(exit `139`)를 유발하므로 영구 금지한다. 대신 `render/shaders.py`에 인라인 GLSL 130 지형/수면 셰이더(`default_input={}`, 구형 드라이버/스텁 자동 폴백)를 두고, `world/mesher.py` 컬럼 하늘/수관 그림자 베이킹 + `render/atlas.py` 순수 PIL 방사형 접지 그림자(`build_radial_shadow_image`) + 선형 안개 범위 튜플 `(56.0, 118.0)` + 2차 감쇠 점광원 `(1.0, 0.08, 0.028)`을 조합한다.
  2. **고밀도 `ATLAS_VERSION=3` (`32×32×2` = `256×256` RGBA) & 순수 PIL 마스크**: 기존 `256×256` RGBA 출력 계약을 유지하면서 네이티브 타일 해상도를 4배(`32×32`)로 높이고, 접지 그림자·화면 비네트도 `PIL.Image`/`PIL.ImageDraw` 인메모리 이미지로 생성해 추가 PyInstaller `datas`나 `numpy` 의존성을 만들지 않는다.
  3. **`PhysicsCue` 제로-엔진-import 이벤트 버스 & 비직렬화 운동학 필드**: `EventKind`(34종), `synth.py`(29트랙), `CURRENT_SCHEMA_VERSION=3` 직렬화 계약을 보존하기 위해, 물리 미세 연출(10종)은 `core/types.py:PhysicsCue`와 `SimulationEngine.consume_physics_cues()`(틱당 `64` 상한, fail-closed)로 분리하고 모든 신규 물리·운동학 필드는 비직렬화(transient)로 설계한다.
  4. **CPU↔GPU 수면 파동 단일 진실 원천 (`WATER_WAVE_PARAMS`)**: `world/physics.py:sample_water_wave()`와 `render/shaders.py` 수면 버텍스 셰이더가 동일한 이중 사인 파동 계수와 주기 래핑(`SHADER_TIME_PERIOD`)을 공유한다.
  5. **제로-파괴 계약·스텁 격리 아키텍처**: `shaders.py`/`mesh_builders.py`/`vfx.py`는 최상위 엔진 import를 금지(지연 import)하고 `app.py`/`hud.py`에서 직접 import하지 않아 5개 테스트 스텁 로더와 `object.__new__` 부분 픽스처, `world_renderer.sync`(2인자)/`entity_renderer.sync`(4인자), 첫 틱 이동 `2.0x` 버프 비율, `arrow_turret` 고정 `18` 피해, `BLOCK_BROKEN`/`SKILL_CAST`/`BOSS_AOE`/`range_ring` 계약을 100% 보존한다. 일시정지 메뉴 `그래픽 품질`(`높음`/`보통`) 토글로 중·저사양 환경 대응을 제공한다.
- **검토한 대안 및 기각 사유**:
  - Panda3D 섀도우 맵(`shadows=True` / `lit_with_shadows_shader`): Mesa `llvmpipe` 세그폴트(exit `139`)로 CI 오프스크린 스모크와 소프트웨어 OpenGL 환경이 파손되어 기각.
  - `512×512` 아틀라스 또는 `EventKind` 35+ 확장 / 30번째 WAV 추가: 기존 E2E·스텁·오디오 계약을 불필요하게 파손하므로 기각.
  - 외부 `.glsl`/`.png` 번들 파일: PyInstaller `datas`·한글 경로 로딩 복잡도와 실패 표면을 늘리므로 인라인 문자열·순수 PIL 인메모리 생성으로 대체.
  - 고정 가속 클램프 기반 이동 관성: `dt=0.01` 첫 틱 `buff_speed_mult=2.0` 속도 비율(`2.0x`) 계약을 깨뜨리므로 목표 속도 비례 지수 감쇠 + 해제 시 표면 마찰 감속 모델로 대체.
- **결과**: 외부 에셋과 `numpy` 없이 3D 조명·안개·수면·그림자·다관절 모델·물리 VFX·카메라·비네트 표현력을 대폭 끌어올리면서도, 헤드리스 AST 격리, `v1–v3` 세이브 호환, PyInstaller `--onedir` 배포, Mesa `llvmpipe` 오프스크린 스모크(`STDERR=0`)를 모두 유지한다.

## ADR-013: 제로-롤 2.5D 아이소메트릭 카메라 · 멀티바 절차적 BGM(`SYNTH_VERSION=3`) · Windows 10 프레임 예산 최적화 (`Turn 7`)
- **맥락**: 실제 Windows 10 플레이테스트 기반 Turn 7 집중 감사(`docs/audit/audit_report_7.md`)에서 Ursina `camera.look_at()`(내부 `look_in_direction`)의 `-16.23°` 초기 롤 및 `Q`/`E` 90° 회전 시 최대 `+177.48°` 상하 반전(`DBG-F019`/`XPF-F005`), `clip_near`/`clip_far` 오타·`cam_yaw_target` 이동 불일치·구름 시야 차폐·고도 시차 조준(`DBG-F020`), 3초 정적 사인 드론 BGM 및 60Hz `setVolume()` 스팸(`IMP-F015`), 매 프레임 HUD `TextNode` 24~26개 재빌드·0.5초 212~271ms 미니맵/나침반 프리징·작물 수분 반복 스캔·양면 청크 메시/고폴리곤 식생·비로드 `raycast_voxel` 청크 생성(`DBG-F021`/`DBG-F022`)이 확인되었다.
- **결정**:
  1. **제로-롤 명시적 오일러 카메라 & 실엔진 스모크 불변식**: `camera.look_at()`을 완전 제거하고 `camera.rotation = (35.2644°, self.cam_yaw, 0.0)`(정통 아이소메트릭 피치 `atan(1/√2)`, Z롤 `0.0` 고정) 및 평행이동 전용 셰이크, `camera.clip_plane_near = -80.0`, `camera.clip_plane_far = 220.0`을 적용한다. 매 프레임 `_update_camera(dt)`를 마우스 조준·입력 계산보다 먼저 실행하고 시각 각도 `self.cam_yaw`를 `InputState`·`world_renderer`·`hud`에 일관 전달하며, 전투 조준은 플레이어 수평면(`y = p.y + 0.9`) 교차점으로 계산한다. 오프스크린 스모크(`--smoke-frames`)가 실제 Ursina 8.3.0 런타임에서 4각 회전 제로-롤·클립 평면·WASD 일치·구름 비차폐를 직접 단언한다.
  2. **멀티바 화성 진행·아르페지오·멜로디 BGM (`SYNTH_VERSION=3`)**: 웨이브테이블 시퀀서(`_music_loop`)로 6개 상황별 12.8~16.0초 무심(wrap-around) 루프를 생성하고, `AudioPlayer._apply_ambient_volume()`에 `_last_ambient_applied_vol` dirty-check를 두어 60Hz 중복 OpenAL 호출을 제거한다.
  3. **Windows 10 핫 패스 병목 제거**: HUD 24~26개 위젯 dirty-check 및 유휴 `_hurt_flash` 비활성화, 미니맵 4블록 양자화 + `Chunk` `biomes`/`surfaces` O(1) 캐시 + `nearest_biome_direction` 청크 캐시 + `cam_yaw` 시야 화살표(`MINIMAP_ARROW_RGBA`), `CropState.hydrated` (`edit_version` + 1.5s) 캐시, `raycast_voxel` 로드 전용 조회, 보행 중 청크 생성 버짓(`max_new_chunks=2`), Panda3D `y-up-left` 전면 와인딩 교정 및 청크 `double_sided=False`, `FLOWER_PATCH`/`BERRY_BUSH` `-84%` 경량화, `shaders.py` 벡터 클래스 캐시, VFX/플로팅 텍스트 엔티티 풀링, 정적 구조물 `flatten_strong()` 병합, 정지 그림자·영웅 장비 dirty-check를 일괄 적용한다.
- **결과**: Windows 10 실기기 및 Linux `xvfb-run` 모두에서 수평이 완벽히 맞고 `Q`/`E` 4방향 회전·WASD·미니맵 화살표가 일관되게 동작하며, 프레임 드랍과 0.5초 프리징을 구조적으로 제거했다.

## ADR-014: 절차적 거점·도로망·아치형 다리·포탈·제로-차익거래 상점·14점 안전지대 아키텍처 (`v0.7.0`)
- **맥락**: 무한 복셀 월드에 시작 지점 인근 및 원거리 거점(도시·마을·길가 여관), 거점 간 사실적 도로와 다리, 도시·마을 포탈 이동, 채집 재료 구매 및 생산물 판매 상점, 전투·몬스터 침입 차단 안전지대를 추가하면서도 기존 `v0.6.0` + Turn 7·8의 모든 계약(`BlockId == 21`, `EventKind == 34`, `SYNTH_VERSION == 3`/`29` WAV, `CURRENT_SCHEMA_VERSION == 3`, `STRUCTURES == 20`, `list_waypoints()`, 4개 frozen 데이터클래스, `WorldGenerator.sample_column()` 시드 호환, `5`개 렌더 스텁 로더, Mesa `llvmpipe` 안정성)을 100% 보존해야 한다.
- **결정**:
  1. **스폰 보호 구역 & Option A 결정론적 공간 계획 (`world/settlements.py`, LRU-32)**: 원시 지형 `WorldGenerator.sample_column()`을 비트 동일 유지하고, 스폰 보호 구역(`x ∈ [-12, 18], z ∈ [-5, 17]`)과 `SEED_4242_*` 8개 유적 청크를 제외한 4-레이어 `ChunkOverlay`(정지·복셀·표면 캐시·수관 억제)를 `generate_chunk_data()` 마지막에 적용한다. 시작 도시(`start_city`, `dist ∈ [22, 30]` + 진입로/이정표) + 다중 링 도시/마을 + 길가 여관(`2~4`)을 밀집 방지 최소 거리(`150/85/45/60`, 안전지대 `+6.0`)로 배치하고, MST + 루프 6블록 A* 도로(`|dy| ≤ 1`)와 강바닥 접지 교각·나룻배 통항(`y=15, 16`) 아치형 `BRIDGE_PLANK` 다리를 결정론적으로 생성한다.
  2. **계약 보존 경제·포탈·여관·비순환 9-서브모듈 DAG (`game/economy.py`, `game/settlements_runtime.py`)**: 골드를 `ITEMS` 자원이 아닌 `PlayerState.gold`(`default=50`, 사망 시 비드랍, `0..1_000_000_000`)로 분리해 자원/드랍/죽음 회귀를 차단하고, 도시·마을 포탈을 `waypoint_obelisk`/`list_waypoints()`와 완전히 분리된 전용 레지스트리로 관리한다. 구매 `22`종·판매 `73`종·보호 `6`종 가격표는 정확 유리수(`fractions.Fraction`) 벨만-포드 검증으로 79아이템·57레시피·21블록 전체에서 수학적 제로-차익거래(최대 비율 `61/87 ≈ 0.7011`)를 보장한다. `game/economy.py`와 `game/settlements_runtime.py`는 런타임에 `simulation.py`를 import하지 않는 리프 서브모듈로 구성해 비순환 9-서브모듈 DAG를 유지한다.
  3. **14점 안전지대 봉쇄 & 여관 아침 스킵 무임승차 차단**: 스폰/야간 습격/보스 소환·복원 재배치/어그로 해제/경계 밀어내기/공격·공격 스킬(`vital_surge` 허용)/투사체 2D 선분-원 관통 차단/포탑·함정·공성/거점·다리 보호 블록(`is_protected_block`)/아사 클램프 및 화로 회복을 14개 경로 전수에 적용하고, `DayNightClock.advance_to_morning()`은 `raids_survived`/`flawless_raid` 보상을 부여하지 않는다.
  4. **렌더·HUD 격리 및 스텁·미니맵 호환**: `VoxelWorldRenderer.settlement_nodes`/`_settlement_anim`과 `EntityRenderer.npc_nodes`/`_npc_shadows`를 기존 `struct_nodes`/`crop_nodes`/`grave_nodes`와 엄격히 분리하고 거점 등불을 6슬롯 `PointLight` 풀에 통합한다. `HudController` 신규 모달(`show_shop`/`show_portal`/`show_inn`)은 `show_waypoint` 이후·`update_hud` 이전에 배치해 `show_storage..show_waypoint` 소스 분할·Z-순서·Pause 8버튼·기본값 `None` 콜백 호환을 보존하며, 미니맵 외곽 방향 핍은 종류별 최인접 1개씩만 그려 `seed=42` 기존 픽셀 단언(`(3, 0)` `water_sample`)을 침범하지 않는다.
- **검토한 대안 및 기각 사유**:
  - `sample_column()` 직접 평탄화: 기존 시드 지형·유적·스폰 불변식 테스트가 연쇄 파손되므로 기각.
  - 포탈을 `waypoint_obelisk`로 삽입: `sim.list_waypoints()` 개수·웨이포인트 마일스톤 및 구조물 패리티를 오염시키므로 기각.
  - 골드를 `ITEMS` `kind="resource"`로 추가: 인벤토리 슬롯 점유·사망 35% 묘비 드랍·미사용 자원 무결성 검사와 충돌하므로 기각.
  - `CURRENT_SCHEMA_VERSION = 4` 상향: 선택 필드 기본값으로 `v1–v3` 완벽 호환이 가능하므로 불필요한 스키마 분리 기각.
- **결과**: 기존 595개 회귀 테스트·5개 스텁 로더·Mesa `llvmpipe` 오프스크린 스모크를 무손상 유지하면서도 9개 사용자 요구사항(거점·도로·다리·포탈·상점·안전지대)을 유기적으로 통합하고, Final `F16` Tier 5 화이트박스 강화(전 모달 실엔진 Ursina 8.x `_click_kw()` 정합, `1e7` 영속성-런타임 상한 일치, `_in_reach` 엄격 정수 검증, `>4,300`자리 정수/`±1e308`/float32 클램프, `tests/test_settlement_tier5_hardening.py` `25`건)까지 `800/800` 통과로 마감했다.

## ADR-015: `v0.8.0` 5배 컨텐츠 확장 선행 아키텍처 — 모듈형 카탈로그, 7슬롯 장비, 상태이상, 4슬롯 스킬, 스키마 `v4` (`구현 완료`, `[Unreleased]`)
- **맥락**: 아이템(`79 → 380`), 제작(`57 → 298`), 스킬(`3 → 15`), 몬스터(`8 → 40`)를 약 5배 규모로 확장할 때 단일 `catalog.py`·`3`슬롯 장비(`weapon/tool/armor`)·`27`칸 가방·평면 페이지 UI·수동 상점 가격표·`4×4` 16타일 아틀라스가 구조적 병목으로 작용한다(`docs/design/v0.8.0_expansion_spec.md`).
- **결정**:
  1. `src/voxel_frontier/data/catalog/` 패키지로 도메인 분할하되 `__init__.py`에서 기존 모든 공개 심볼을 100% 재수출해 기존 `811` 테스트 호환성을 보존한다.
  2. 채집 기반(`BlockId` `21 → 40`, `ATLAS_VERSION=4` `8×8` 타일, 작물 `6`종, 바이옴·시간대별 낚시 `12`종, 약초 `8`종)을 선행 확충하고, 장비 `7`슬롯(`weapon/offhand/tool/head/body/boots/accessory`) + 2/3피스 세트효과 + 공용 `StatusEffect` `9`종 + 스킬 `15`종 중 `4`슬롯(`R/V/C/X`) 로드아웃 + `54`칸 가방/`36`칸 상자·카테고리/검색 UI로 동반 확장한다.
  3. `CURRENT_SCHEMA_VERSION = 4`로 상향하되 `v1/v2/v3 → v4` 자동 마이그레이션(`armor → body`, 가방 `27 → 54` 패딩, `chest`/`large_chest` 공용 보존, 기본 3스킬 해금 유지)과 `Fraction` Bellman-Ford 자동 제로-차익거래 검증(`harvest_yield_bonus=0.0` 및 `1.0` 모두)을 전 `380`아이템·`298`레시피에 강제한다.
- **검토한 대안 및 기각 사유**: 기존 3슬롯 장비·27칸 가방·평면 페이지 유지 시 380종 아이템/298레시피의 플레이어블 탐색성과 빌드 다양성이 급감하므로 기각.
- **구현 결과**: `data/catalog/` `12`모듈(`__init__`, `i18n`, `blocks`, `status_effects`, `items_gathering`, `items_consumables`, `items_equipment`, `items_structures`, `recipes`, `enemies`, `skills`, `milestones`) 100% 재수출, `40` `BlockId`/`SURFACE_MATERIALS`, `ATLAS_VERSION=4` (`8×8`, `512×512`), `380` `ITEMS`(`380/380` 전량 도달 가능), `298` `RECIPES`(`8` 제작대, 엄격 DAG, 비보호 `295`), `40` `STRUCTURES`, `15` `SKILLS`, `10` `SET_BONUSES`, `game/status.py` `9`종 상태이상(`poison=3.5` SSoT 통일), `EquipmentMap` `"armor"↔"body"` 투명 별칭, `v1~v3 → v4` 무손실 마이그레이션(`large_chest` 36칸 보존 + `SKILLS`/`ENEMIES` 화이트리스트·`shield` 클램프), `HARVEST_YIELD_ELIGIBLE_BLOCKS`(천연 22종 화이트리스트) + `economy.verify_zero_arbitrage()` (`SELL_PRICES=374`, `PROTECTED_ITEMS=6`, `hyb=0.0`/`1.0` 차익 `0`건, 중앙 마진 `1.2797`), `ko.json` `1,280`키(약어 충돌 `0`건), `pyproject.toml` `"data/models/*.json"` 패키징 포함 구현 완료.

## ADR-016: 중간보스(8)·레어보스(5) 부하 편대 및 전 몬스터 3단계 리쉬·원점복귀·원거리 디스폰 수명주기 (`구현 완료`, `[Unreleased]`)
- **맥락**: 현행 `game/bosses.py`는 일반 몹이 `52m`에서 즉시 삭제되고 보스는 원점 복귀 없이 무한 추격한다. 몬스터가 `40`종(혼합 부하 편대를 대동한 중간보스 `8`종·레어보스 `5`종 포함)으로 늘어나면 무한 잔류로 인한 성능 저하와 리쉬 경계 카이팅 악용을 동시에 방지해야 한다.
- **결정**:
  1. `MonsterEntity`에 `home_pos`, `ai_state`(`idle`/`chase`/`returning`), `tier`, `escort_leader_id`, `camp_id`를 도입하고 모든 비-습격 몬스터에 3단계 거리 상태 머신(`aggro_range` → `leash_radius`/`chase_drop_range` 초과 또는 안전지대 진입 시 원점 복귀 → `despawn_radius` 초과 시 정리)을 적용한다.
  2. 중간보스(`96m`)·레어보스(`120m`)는 원거리 디스폰 시 활성 엔티티와 소속 부하 편대를 일괄 해제해 Windows 10 60 FPS(`MAX_ACTIVE_MOBS = 36`)를 유지하되, 경량 `elite_camps` 레코드만 보관해 플레이어 재방문 시 미처치 캠프를 자연스럽게 복원한다.
  3. 보스/중간보스는 원점 복귀 완료 시 점진 HP 회복을 수행해 리쉬 경계 카이팅 꼼수를 차단하며, 부하 편대는 리더의 `home_pos`/귀환/디스폰 수명주기에 동기화한다.
- **구현 결과**: `ENEMIES` `40`종(`24` 일반 + `8` 중간보스 + `5` 레어보스 + `3` 메인보스) 및 `MOB_PHYSICS` `40`종 1:1 매핑, `bosses.py` 3단계 리쉬/부하 `18m` 동기화/보스 귀환 `12%/s` HP 회복/`6s` 끼임 로드 지상 복귀(미로드 `ensure_chunk` 금지·안전지대 경계 `stuck_timer` 동작)/원거리 디스폰(`64/96/120m`, 언로드 DoT 선행 차단) + `elite_camps`(상한 `256`, `<=52m` 재방문 복원·수중/안전마진 위배 스폰 차단)/`MAX_ACTIVE_MOBS=36`(`24+12`, 레어 미끼 소환 캡 적용), `5`종 레어보스 미끼(`lure_*`), `PEDESTAL_SPECS` `MAIN_BOSS_IDS` 분리, Turn 12 영속화 확장(`boss_phase` 3페이즈 보존 + `active_bosses` 최대 8체 + `active_boss_escorts` 최대 24체) 및 원거리 적/보스 `8/8`종 투사체 `on_hit_status` 전파 구현 완료.

## ADR-017: 100만+ 폴리곤 풀리깅 `.glb` 개발환경 에이전트 변환 CLI (`tools/import_glb.py`) 및 Opt-in 런타임 로더 (`구현 완료`, `[Unreleased]`)
- **맥락**: 100만+ 폴리곤 풀리깅 `.glb`(50~300 MB)를 런타임에 직접 로드·축소하면 Windows `.exe` 용량 비대화(`numpy`/C 데시메이터 번들 불가, `SECURITY.md` 위반) 및 치명적 프레임 정지를 유발한다. 또한 `v0.8.0`에서는 실제 `.glb`를 적용하지 않고 **구조와 도구만 사전 준비**하며, 추후 사용자가 `.glb`를 첨부해 특정 대상을 지정할 때만 선택 적용해야 한다.
- **결정**:
  1. 변환 도구 `tools/import_glb.py`를 `src/` 외부 개발 도구로 배치해 런타임 `numpy` 금지·AST 보안 `0`위반·Windows `.exe` 경량성을 100% 보존한다.
  2. `tools/import_glb.py`는 순수 Python(`struct`/`array`/`json`) + `Pillow` 스트리밍 기반 적응형 3D 격자 정점 클러스터링(`JOINTS_0`/`WEIGHTS_0` 상위 4본 병합·재정규화 및 `skins`/`animations` 보존, 설치 시 Blender QEM 자동 가속 지원)으로 100만+ 삼각형을 `1,000~2,500` 삼각형 + 현재 게임 크기(`target_height`, 발바닥 `Y=0`) 정규화 + `128×128` PNG 텍스처로 변환해 `src/voxel_frontier/data/models/<role>/<id>/` 및 `registry.json`에 등록한다.
  3. 런타임 `render/model_loader.py`는 `registry.json`을 Opt-in 조회(초기값 `{"schema_version": 1, "models": {}}` — 기본 적용 `0`건)해 등록된 대상만 이미 번들된 `panda3d-gltf` + `direct.actor.Actor`로 로드하며, 미등록·누락·오류 시 기존 절차적 다관절 모델로 100% 무해 폴백한다.
- **구현 결과**: `tools/import_glb.py`(`3,263` LOC, `1,024,000 → 1,382` tris `50.7 KB` 스트리밍 변환·중복 추출 제거·`JOINTS_0/WEIGHTS_0` 합 `1.0` 보존·`2×2` 아틀라스·퇴화 높이 `raw_h < 1e-4` 거부·임시 스테이징 `--verify` 원자적 커밋/롤백·`NaN`/`Inf`/OOB 인덱스 차단·bufferless `accessor.count` OOM 폭탄 방어·반복 스택 DFS `depth <= 256`·`bool`-as-`int` 거부), `src/voxel_frontier/data/models/registry.json`(`{"schema_version": 1, "models": {}}`, 번들 `.glb` `0`건), `render/model_loader.py`(지연 엔진 import·심링크/경계/필수 64-hex `sha256`·`height`/`schema_version` Fail-Closed 검증·`(path, mtime_ns, size)` SHA·템플릿 캐시·`setPos`/`setColorScale` Panda3D `NodePath`/`Actor` 호환 + 텍스처 GLB 중립 `(1,1,1,1)` 틴트·이중 `removeNode` 방지·`0ms` 빈 레지스트리 폴백), `voxel_frontier.spec` `data/models` 번들링, `--self-check` `models=0` 검증 완료.

## ADR-018: 플레이어·몬스터·NPC 기본 절차적 모델 `128×128` 텍스처 해상도 통일 (`구현 완료`, `[Unreleased]`)
- **맥락**: 향후 사용자가 일부 캐릭터/몬스터/NPC에만 `128×128` 텍스처 기반 경량 `.glb`를 선택 적용할 때, 기존 단색 프리미티브 절차적 모델과 한 화면에서 시각적 이질감이 발생하지 않아야 한다.
- **결정**: `render/atlas.py`에 캐시 기반 `build_character_texture_128()`을 추가해 기본 절차적 히어로·40종 몬스터·5종 NPC 모델도 기존 크기/히트박스를 유지한 채 `128×128` 해상도 표면 텍스처를 적용한다. 이로써 `.glb` 미지정 상태에서도 시각 밀도가 일관되게 향상되며, 향후 부분 `.glb` 교체 시 자연스럽게 조화된다.
- **구현 결과**: `render/atlas.py` `build_character_texture_128()`/`load_character_texture_128()`(상한 `128` 캐시, 순수 PIL, `numpy` `0`), `render/mesh_builders.py` 영웅 팔·`40`종 몬스터(중간보스 왕관/레어보스 신화 문양)·`5`역할 NPC 적용, `render/entity_renderer.py` Opt-in `try_build_glb_rig()` 훅 + `GlbRigHandle.set_local_offset`/`set_tint` Panda3D 실호환 + 절차적 폴백/장비 텍스처 갱신 완료.
