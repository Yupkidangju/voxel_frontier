# 복셀 프론티어 (Voxel Frontier) — 감사 및 로드맵 (`audit_roadmap.md`)

> 문서 버전: `0.9.0` (자체 `32×32` 도트 픽셀아트 아이콘 아틀라스 + UI/문구/물 셰이더/전투 연출 Phase A~C 완료, `888/888 PASS`) | 기준 문서: `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `SECURITY.md`

## 1. Phase별 목표 및 검증 포인트

### Phase 1: 핵심 플레이어블 버전 (완료 — `v0.1.0`)
- [x] `core/`, `data/`, `world/`, `game/`, `audio/`, `render/`, `app.py`, `__main__.py`, `tests/` 7개 모듈
- 통과 게이트: 헤드리스 엔진 격리 `0`건, `22 passed`, `xvfb-run` 스모크 `0`, 저장 경로 검증 PASS.

### Phase 2: 생활·방어 확장 (완료 — `v0.2.0`)
- [x] 농사(`farmland_plot`, `hoe`, `wheat_seed`), 요리(`cooking_pot`), 연금(`alchemy_bench`), 낚시(`fishing_rod`), 함정(`spike_trap`, `slow_trap`).

### Phase 3: 수송·보스 토벌 (완료 — `v0.3.0`)
- [x] 철로/광산 수레(`minecart`), 나룻배(`rowboat`), 웨이포인트 석상(`waypoint_obelisk`), 보스 3종 토템·2페이즈 AI·증표, `flawless_raid_clear`, 저장 스키마 `v2`.

### Phase 4: 탐험·강화·시각 마감·CI/CD (완료 — `v0.4.0`)
- [x] 바이옴 유적 랜드마크(`claimed_landmarks`, 저장 스키마 `v3`), 장비 강화(`+0~+5`), 제작 카테고리 필터, 몬스터 미니 HP 바, 채굴 게이지, 미니맵 동적 마커, 태양 회전·광원 플리커·음소거 토글, `.gitlab-ci.yml`.
- 통과 게이트 (`c799600` 시점): `PYTHONPATH=src pytest -v` **`56 passed`** (`53` Turn 2/Minor 폴리시 + `test_windows_packaging.py` `3`개).

### Turn 1 독립 감사 보완 (`docs/audit/audit_report_1.md` — 완료, `887a4bf`)
- [x] `Critical` 1건(`DBG-F001`), `Major` 11건(`DBG-F002~F005`, `IMP-F001~F005`, `SEC-F001~F002`), `Minor` 6건(`IMP-F006~F008`, `DBG-F006~F007`, `SEC-F003`), `Cross-Pass Conflict` 2건(`XPF-F001`, `XPF-F002`) 전량 해소.

### Turn 2 재감사 (`docs/audit/audit_report_2.md`, `a153a8b` — **`PASS`**) 및 Minor 폴리시 (`b473db1`)
- **최종 판정:** **`PASS`** (대상 커밋 `887a4bf` — Turn 1 항목 전량 `Verified`, 감사 환경 `51 passed in 76.10s`).
- [x] `IMP-F009`: `app.py:handle_unequip` 빈 장비 슬롯 클릭 무반응 가드.
- [x] `SEC-F004`: `simulation.py`(`active_hotbar`/`build_rotation` 예외 폴백 `0`), `world/chunk.py`(비-dict `deltas` 필터), `data/catalog.py`(`__import__("re")` → 상단 `import re`).
- [x] 회귀 테스트 `2`건 추가(`test_audit_regressions.py` `18`개 → **`53 passed in 91.32s`**).

### Windows 데스크톱 패키징 & GitHub Actions 릴리스 (완료 — `c799600`, 태그 `v0.4.0`)
- [x] PyInstaller `--onedir` 스펙(`voxel_frontier.spec`, `upx=False`, `console=False`, `VF_BUILD_CONSOLE=1`, `tkinter` 제외) 및 `packaging/pyinstaller_entry.py`.
- [x] GitHub Actions 릴리스 워크플로(`.github/workflows/windows-release.yml`: `test` → `smoke` → `build-windows` → `release`).
- [x] `core/config.py` `sys.frozen` 분기 및 `app.py` `<runtime_root>/logs/voxel_frontier.log` 로깅, `tests/test_windows_packaging.py`(`3`개 → **`56 passed`**).

### 유기적 연결성·완성도 업그레이드 (완료 — `v0.5.0`, M1~M5 + E2E + Final F22)
- [x] **M1 (`87 passed`)**: `EventKind(str, Enum)` `34`종, `catalog.py` SSoT(`UPGRADE_COSTS`, `MAX_UPGRADE_LEVEL`, 구리 티어 2종, 증표 제단 3종, `MILESTONES` 8종), `bridge_plank` 증식 방지, `trophy` 드랍 면제, `CraftAvailability`, `get_terrain_surface_y()`, `DayNightClock` 직렬화.
- [x] **M2 (`107` non-E2E)**: `simulation.py` `1,761 → 888` LOC(`-49.6%`), 신규 서브모듈 7종(`persistence`, `landmarks`, `lifestyle`, `defense`, `transport`, `bosses`, `milestones`), 읽기 전용 쿼리/액션 헬퍼 13종, `crop.stage`·유적 BFS·포탑 LOS·실시간 벽/문 HP·탈것 회수 수정.
- [x] **M3 (`29` WAV, `13/13` 스텁)**: `SYNTH_VERSION=2` 6 앰비언트+23 SFX, `AudioPlayer` 채널 분리/볼륨 드리프트 차단, `ATLAS_VERSION=2`(`256×256`), 바이옴/습격/보스 대기 틴트, 제단/묘비/수분 작물/실루엣/고스트 범위 링/이벤트 FX, `Filename.fromOsSpecific`.
- [x] **M4 (`401` `ko.json` 키, `0` 약어 충돌)**: FIFO 토스트 큐(최대 4개), 8 제작 탭(`전체`/`기초`/`시설`/`건축`/`제련`/`요리`/`연금`/`장비`), 비율/비활성 사유/강화 미리보기/79종 툴팁, 야간 습격 배너, `WORLD_SELECT`/`WAYPOINT` 페이지네이션, `백팩 모두 넣기`, 일시정지 설정(SFX/BGM/전체화면/FPS 기본 OFF/키 안내).
- [x] **M5 (완료 — 2차 경계 방어 포함)**: `app.py` 34 `EventKind` 전수 처리·거리 감쇠·원거리/비정상 좌표 진동 억제·동시 사망 `DEAD` 우선·승리 모달 1회·시설 `F` 사후 `_station_tab_from_events` 우선 매칭·중복 SFX 제거·오류 원문 비노출·시드/이름/저장 예외 방어·모달 단축키 차단/모드 가드·`--no-save`(`main()` 및 `__init__()` 공통 `smoke_frames > 0` 기본값)·`Filename.fromOsSpecific` 스크린샷·`win32` `frozen` `MessageBoxW` 폴백·`held_keys.get()`, `.gitignore`(`.agents/`), `pyproject.toml`(`setuptools>=77.0`, `license = "Apache-2.0"`), CI 스모크(`ci_smoke.png`, `.exe` 스모크 경합 가드, `.gitlab-ci.yml` `compileall`), `test_m5_app_integration.py`(`24`항목/`21`함수), D3D 문서 10종 정합화(`LESSONS_LEARNED.md`, `SECURITY.md` 포함).
- [x] **E2E 트랙 (`144`개 수집, `144/144 PASS`)**: `test_content_integrity.py`(`8`), `test_contracts_and_security.py`(`14`), `test_presentation_stubs.py`(`13`), `test_tier1..4_*.py`(`109`, stale 픽스처 `5`건 정합화 완료).
- [x] **Final (F22) Tier 5 경계 강화 및 정합화**: `floor_div_mod` 정확한 정수 `divmod`, `world/chunk.py` 정규 ASCII 델타, `bosses.py`(`active_boss` 비수치/`bool`/비유한/`OverflowError` 가드, 버프 타이머 게이트, `NaN` 거리 정리), `simulation.py`(`step(dt)` `OverflowError`, `buff_speed_timer` 게이트, 구조물 철거 `structure=`), `transport.py`/`combat.py`/`lifestyle.py` `NaN` fail-closed, `world_renderer.py` 예외 범위 축소, `app.py` `R1`/`R3`/`R4`/`R6`/`R7`/`R9`, `.github/workflows/windows-release.yml` `Win32Exception` 포착, `test_m5_app_integration.py` `CHEST_SIZE`/`"cobblestone"`/`"개척의 첫걸음"` 정합화, `tests/test_tier5_hardening.py`(`9`) 추가.
- **최종 통과 게이트 (Final F22 실측, 총 `328`개)**:
  1. `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -p no:cacheprovider -v`: **`328 passed in 118.61s (0:01:58)`** (`0 failed, 0 skipped, 0 xfailed`). (PASS)
  2. `PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests` exit `0`, Ruby YAML 검증 2건 OK, `pyproject.toml`(`0.4.0`, `Apache-2.0`) 확인, `git diff --check` exit `0`. (PASS)
  3. `xvfb-run --smoke-frames 12 --auto-start --demo-phase23 --no-save` (Final 편집 후 실측): exit `0`, `996,004` bytes (`1280×720` RGBA), `SAVES_EXISTS: False`. (PASS)

### Turn 3 독립 감사 보완 (`docs/audit/audit_report_3.md`, `cb5faf1` — **`HOLD`** → `v0.5.0` `76e338d` 릴리스 완료)
- **이전 항목 재감사 결과 (`b473db1`):** `IMP-F009`, `SEC-F004` 전량 **`Verified`**.
- [x] `DBG-F008` / `XPF-F003` (`Major`, 게이트 차단): `app.py` `--self-check` 결정론적 자가진단 모드 추가 + `windows-release.yml` `build-windows`에서 `Compress-Archive` 전에 `dist/VoxelFrontier/VoxelFrontier.exe --self-check` 실행(종료 코드 `0`, `logs/voxel_frontier.log` `self-check OK`, 오류/트레이스백/`saves/` 부재 검증).
- [x] `DBG-F009` (`Minor`): `packaging/pyinstaller_entry.py`에서 `from voxel_frontier.app import main` 이전에 `sys.frozen` stdio 보정(`os.devnull`) 및 심볼릭 링크 거부 회전 로그 초기화·초기 import 예외 로깅 선행.
- [x] `DBG-F010` (`Minor`): `Compress-Archive -Path "dist/VoxelFrontier"` 단일 루트 폴더 포함 + ZIP 엔트리 검증 + 태그 푸시 시 `REF_NAME == v<pyproject.toml version>` 강제.
- [x] `SEC-F005` (`Minor`): `.github/workflows/windows-release.yml` Node 24 호환 40자리 커밋 SHA 핀닝 + `app.py:_configure_logging()` `logs/`·`voxel_frontier.log` 심볼릭 링크/경계 거부 및 `RotatingFileHandler(maxBytes=2_000_000, backupCount=3)`.
- [x] `IMP-F010` (`Minor`): `CHANGELOG.md`, `spec.md`(§6/§7/§8/§15), `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`(`ADR-010`), `audit_roadmap.md`, `BUILD_GUIDE.md`, `README.md` 동기화.
- **Turn 3 수정 후 통과 게이트 (`0bcc197`)**:
  1. `PYTHONPATH=src pytest -v`: **`331 passed in 175.25s (0:02:55)`** (`test_windows_packaging.py` `6`개 포함). (PASS)
  2. `python3 -m compileall -q src tests packaging`, Ruby `YAML.safe_load_file` 2건, `git diff --check`, `--self-check`(`self-check OK: i18n=401 wavs=29 atlas=8276 bytes frozen=False`, `saves/` 미생성). (PASS)
  3. GitHub Actions `51704816887` (`main`): `Headless Tests` `1m16s` / `Offscreen Smoke` `51s` / `Build Windows Desktop App` `1m12s` 전량 **`success`**, `VoxelFrontier.exe --self-check` 실측(`self-check OK: i18n=401 wavs=29 atlas=8221 bytes frozen=True`, `109` bytes 로그), `VoxelFrontier-v0.4.0-windows-x64.zip` (`71,439,224` bytes, `sha256sum OK`, 최상위 `VoxelFrontier/` 단일 폴더), Node.js 20 경고 `0`건. (PASS)

### 그래픽 및 물리 표현 업그레이드 (완료 — `v0.6.0`, G1~G5 + E2E `gfx-phys-v1` + Final `F18`)
- [x] **G1 (`29` 신규 테스트, 감사 `CLEAN`)**: `core/types.py` `PhysicsCue`/`SurfaceMaterial`, `data/catalog.py` `SURFACE_MATERIALS`/`MOB_PHYSICS`, `world/chunk.py` `get_water_surface_y`, `world/physics.py` `CollisionResult`·서브스테핑·`wood_stairs` 스텝업·`compute_submersion`·`sample_water_wave`, `world/mesher.py` 수관 그림자·바이옴 틴트·수심/해안·자발광·LUT 성능 최적화.
- [x] **G2 (`37` 신규 테스트, 감사 `CLEAN`)**: `PhysicsCue` 큐(`MAX_PHYSICS_CUES_PER_TICK=64`), 표면 마찰 해제 감속·점프 버퍼·가변 점프·아르키메데스 부력, 질량/강인도 넉백·보스 AoE 예고, 포물선 활/바위 탄도·DDA 법선, 바운스/부유/유도 드랍, 관성 수레/나룻배, 포물선 낚시(전부 비직렬화 `v1–v3` 호환).
- [x] **G3 (`20` 신규 테스트, 감사 `CLEAN`)**: `ATLAS_VERSION=3` (`32×32×2` = `256×256` RGBA, `25,110` bytes) + 순수 PIL 그림자/비네트, `render/shaders.py` 인라인 GLSL 130 지형·수면 셰이더(구형 GPU/스텁 자동 폴백), 선형 안개 `(56.0, 118.0)`, 2차 감쇠 점광원 `(1.0, 0.08, 0.028)`, 살아있는 구조물·바이옴 부유 입자·고고도 구름·`set_quality()`.
- [x] **G4 (`21` 신규 테스트, 감사 `CLEAN`)**: `render/mesh_builders.py` + `render/vfx.py` 신규, 다관절 영웅·몬스터 5종·보스 3종·상세 탈것·지향 투사체·높이 감쇠 접지 그림자, 복셀 바운스 3D 파편·무기 티어 슬래시 호·16분할 충격파·보스 AoE 예고 링·현수선 낚싯줄·채굴 균열·`handle_physics_cues()`.
- [x] **G5 (`20` 신규 테스트, A7 `6/6` PASS, 비-E2E `gfx-phys` `458/458` PASS)**: `app.py` 스프링 추종·룩어헤드·부드러운 FOV·대시/보스/치명타 킥·착지 딥·방향성 트라우마 쉐이크·`PhysicsCue` 브리지·품질 연동·적대적 경계/빈 인스턴스 방어, `ui_theme.py` 비네트 토큰·방어적 `rgba_with_alpha`, `hud.py` 단일 텍스처 방사형 비네트(fail-closed)·Pause `그래픽 품질` 토글(`ko.json` `404`키)·적대적 `update_hud`/빈 인스턴스 방어, D3D 루트 문서 10종 동기화.
- [x] **E2E (`gfx-phys-v1`, `94` 수집 항목, `94/94 PASS`, 감사 `CLEAN`)**: `tests/e2e/test_gfx_phys_tier{1..4}.py` (Tier 1 `46` / Tier 2 `32` / Tier 3 `10` / Tier 4 `6`).
- [x] **Final 마일스톤 (`F18`, Phase 1~2 완료)**:
  - **Phase 1**: `world/physics.py` `_is_finite_num` `10**400` `OverflowError` 가드, `tests/e2e/test_gfx_phys_tier4.py:445` 묘비 회수 `interact_pressed=True`, `core/types.py`/`world/mesher.py` EOF 빈 줄 2건 해소 → `552/552` 100% 통과 & 저장소 전체 `git diff --check` 종료 코드 `0`.
  - **Phase 2 Tier 5 적대적 보강**: 화이트박스 챌린저 결함 14건 전량 수정(오염 탈것·이중 `NaN` 앵커·`NaN` HP/0 HP 재생·변조 `world_delta.json`·수영/대시 상태 누수·`normalize_2d`/`combat`/`bosses`/`chunk`/`transport`/`lifestyle`/`defense`/`persistence` 경계·`app`/`hud`/`shaders`/`world_renderer` 리셋·초경량 스텁·보안 문구 정합화) + `tests/test_gfx_phys_tier5_hardening.py`(`13`개) 추가.
  - **최종 통과 게이트 (`F18` 실측)**: `PYTHONPATH=src pytest -v` **`565 passed`** (`0 failed, 0 errors, 0 skipped`, `35` 모듈), `python3 -m compileall -q src tests packaging` exit `0`, 저장소 전체 `git diff --check` exit `0`, `--self-check` exit `0` (`self-check OK: i18n=404 wavs=29 atlas=25110 bytes frozen=False`, `saves/` 미생성), `xvfb-run` 12프레임 스모크 exit `0` (`1,232,288` bytes, `1280×720` RGBA, `STDERR_BYTES=0`, `SAVES_EXISTS=no`).

### Turn 4 독립 감사 보완 (`docs/audit/audit_report_4.md`, `1374a58` — **`HOLD`** → 전량 수정 완료)
- **이전 항목 재감사 결과 (`76e338d`):** Turn 3 6건(`DBG-F008`~`DBG-F010`, `XPF-F003`, `SEC-F005`, `IMP-F010`) 전량 **`Verified`**.
- [x] `IMP-F011` / `XPF-F004` (`Major`, 게이트 차단): `transport.nearest_reclaimable_vehicle()` + `SimulationEngine.nearest_reclaimable_vehicle()` + `app.reclaim_nearest_vehicle()` + `PLAYING` `X` 키(`_on_input("x")`, 모달 오픈 차단) + HUD `[F] {탈것}  |  [X] 회수` 프롬프트·`ko.json` 키 안내 배선 및 입력 경유 통합 테스트 추가.
- [x] `DBG-F011` (`Major`, 게이트 차단): `lifestyle.is_crop_hydrated()`·`find_nearby_water()` `get_block_if_loaded() == BlockId.WATER` 전환 및 `world_renderer._sync_crops()` 언로드 청크 재평가 차단.
- [x] `DBG-F012` (`Major`, 게이트 차단): `simulation.step()` `interact_nearest()` 직후 `self.mode != GameMode.PLAYING` 조기 종료(`p.hp <= 0.0 and self.mode != GameMode.DEAD` 안전 사망 확인 포함), 틱 종료 사망 가드 `self.mode != GameMode.DEAD`, `lifestyle.update_survival()` `0.0 < p.hp` 가드.
- [x] `DBG-F013` (`Minor`): `SimulationEngine.respawn_player()`에 `update_loaded_chunks()` + `_populate_chunk_landmarks()` 즉시 선로드 추가.
- [x] `DBG-F014` (`Minor`): `--self-check` 실행 전 `saves/` 존재 여부 보존(`had_saves`), `pyinstaller_entry.py` `--smoke-frames=N`/닫힌·`os.devnull` `stderr` 감지, `app.py:_is_usable_stderr()` 중복 `devnull` 핸들러 차단, `.gitlab-ci.yml` `compileall -q src tests packaging` 및 `pyproject.toml` 태그-버전 패리티 보강.
- [x] `SEC-F006` (`Minor`): `SaveStore.__init__`·`atlas.py`·`synth.py` 디렉터리/파일/`.tmp` 심볼릭 링크 거부, `catalog.py:_LANG_RE` `\A...\Z`, `SECURITY.md` `SEC-F005`/`SEC-F006` 동기화.
- [x] `IMP-F013` / `IMP-F012` (`Minor`): 잔여 하드코딩 한국어 UI 문자열 `ko.json`(`430`키) 전수 외부화(`deposit_all_to_chest` `"toast.backpack_empty"` 통일) 및 전 문서 버전·실측 수치·`vf-exe-selfcheck`·`spec.md` §8 동기화.
- **Turn 4 수정 후 통과 게이트 (`v0.6.0` 개발 중 실측)**:
  1. `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider`: **`572 passed in 359.03s (0:05:59)`** (`0 failed, 0 skipped, 0 xfailed`, `tests/test_turn4_audit_regressions.py` `7`건 포함). (PASS)
  2. `python3 -m compileall -q src tests packaging`, Ruby `YAML.safe_load_file` 2건, `git diff --check`, `--self-check`(빈 디렉터리 + 기존 `saves/` 디렉터리 각 `self-check OK: i18n=430 wavs=29 atlas=25110 bytes frozen=False`), `xvfb-run` 12프레임 스모크(`1,233,281` bytes, `1280×720` RGBA, `saves=False`, `stderr_bytes=0`). (PASS)
  3. GitHub Actions `51778087889` (`main`, 커밋 `2aa7d70`): `Headless Tests` `2m39s` / `Offscreen Smoke` `43s` / `Build Windows Desktop App` `1m13s` 전량 **`success`**, `VoxelFrontier.exe --self-check` 실측(`self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True`, `110` bytes 로그), `VoxelFrontier-v0.5.0-windows-x64.zip` (`71,636,147` bytes, 최상위 단일 폴더 `VoxelFrontier/`), Node.js 20 경고 `0`건. (PASS)

### Turn 5 독립 감사 보완 (`docs/audit/audit_report_5.md`, `6afa1fa` — **`HOLD`** → 전량 수정 완료)
- **이전 항목 재감사 결과 (`db86350`):** Turn 4 9건(`IMP-F011`~`F013`, `DBG-F011`~`F014`, `SEC-F006`, `XPF-F004`) 전량 **`Verified`**, Pass 3 보안 **0건(완전 통과)**.
- [x] `DBG-F015` (`Major`, 게이트 차단): `WorldMap` 로드 전용 조회 헬퍼(`is_chunk_loaded_at`, `is_solid_if_loaded`, `is_water_if_loaded`, `get_water_surface_y_if_loaded`) 추가 및 `transport.py`, `bosses.py`, `entity_renderer.py`, `vfx.py` 언로드 청크 재생성 스래싱 차단.
- [x] `DBG-F016` (`Major`, 게이트 차단): `bosses.py:_find_clear_boss_spawn()`으로 보스 실제 AABB(`half_w`, `height`) 기준 `collides_aabb()` 검증 및 충돌 자유 인근/수직 소환 위치 탐색 추가(기본 시드 `4242`·밀집 숲 3대 보스 비충돌·정상 이동 검증).
- [x] `DBG-F017` (`Minor`): `entity_renderer.py`에서 `bob_offset`/`-bobber_dip`/`+hover_offset` 중복 가감 제거(시뮬레이션 위치 단일 기준 통일).
- [x] `DBG-F018` (`Minor`): `entity_renderer.py:708`에서 `pl.get("knock_dir")` 우선 조회(레거시 `"knockback_dir"` 폴백)로 `EventKind.HIT` 방향성 피격 스파크 연결.
- [x] `IMP-F014` (`Minor`) + Info 폴리시: `spec.md`/`designs.md`/`LESSONS_LEARNED.md`/`SECURITY.md` 잔여 수치·`nearest_reclaimable_vehicle` 시그니처 동기화, `shaders.py` `pow(max(..., 1e-5))` 방어, `.gitlab-ci.yml` 버전 정규식 점 이스케이프, `test_gfx_phys_tier1.py` Pillow 14 경고 16건 제거.
- **Turn 5 수정 후 통과 게이트 (`9a311c8` / `475f84e` 실측)**:
  1. `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider`: **`580 passed in 369.43s (0:06:09)`** (`0 failed, 0 skipped, 0 warnings`, `tests/test_turn5_audit_regressions.py` `8`건 포함). (PASS)
  2. `python3 -m compileall -q src tests packaging`, Ruby `YAML.safe_load_file` 2건, `git diff --check`, `xvfb-run` 12프레임 스모크(`1,233,403` bytes, `1280×720` RGBA, `saves=False`, `stderr_bytes=0`). (PASS)
  3. GitHub Actions `51787438900` (`main`, 커밋 `9a311c8`): `Headless Tests` `3m26s`(`580 passed in 193.16s`, 경고 `0`건) / `Offscreen Smoke` `32s` / `Build Windows Desktop App` `2m1s` 전량 **`success`**, `VoxelFrontier.exe --self-check` 실측(`self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True`, `110` bytes 로그), `VoxelFrontier-v0.5.0-windows-x64.zip` (`71,641,121` bytes, 최상위 단일 폴더 `VoxelFrontier/`), Node.js 20 경고 `0`건. (PASS)

### Turn 6 독립 재감사 (`docs/audit/audit_report_6.md`, `a43ef8f` — **`PASS`** → `v0.6.0` 릴리스)
- **최종 판정:** **`PASS`** (대상 커밋 `475f84e`, CI 런 `51787438900` — Turn 5 항목 5건(`DBG-F015`~`DBG-F018`, `IMP-F014`) + Info 폴리시 4건 전량 **`Verified`**, Pass 1·2·3 잔여 차단·비차단 이슈 **`0`건**, `580 passed, 0 warnings`).
- **릴리스 조치:** `pyproject.toml`, `src/voxel_frontier/__init__.py`, `CHANGELOG.md` 및 D3D 문서 일괄 `0.6.0` 동기화 후 `v0.6.0` 태그 푸시로 Windows 데스크톱 GitHub Release 발행 (`85d30a3`, CI 런 `51795618242` PASS).

### Turn 7 Windows 10 실기기 집중 감사 보완 (`docs/audit/audit_report_7.md`, `7e4bfb2` — **`HOLD`** → 전량 보완, Turn 8 재감사 대기)
- [x] `DBG-F019` / `XPF-F005` (`Critical`): `app.py`에서 `camera.look_at()` 완전 제거 → 제로-롤 명시 회전 `camera.rotation = (35.2644°, self.cam_yaw, 0.0)` + 평행이동 전용 셰이크 적용 + 오프스크린 스모크(`--smoke-frames`) 실엔진 Ursina 카메라 불변식(4방향 제로-롤, `clip_near < 0`, `WASD` 일치, 구름 비차폐) 단언 추가.
- [x] `DBG-F020` (`Major`): `camera.clip_plane_near = -80.0` / `clip_plane_far = 220.0` 오타 수정, `_update_camera(dt)` 선행 실행 + 시각 `self.cam_yaw`를 `InputState`/`world_renderer`/`hud`에 전달, 전투 조준 수평면(`y = p.y + 0.9`) 교차점 전환, `world_renderer._animate_clouds_and_sky()` `cam_yaw` 기준 회전.
- [x] `IMP-F015` (`Major`): `audio/synth.py` `SYNTH_VERSION=3` 멀티바(12.8~16.0s) 화성·베이스·아르페지오·멜로디·보스 타악 루프 전면 개편 + 인메모리 WAV 캐시, `audio_player.py` `_last_ambient_applied_vol` 60Hz `setVolume()` 중복 차단.
- [x] `DBG-F021` (`Critical`) / `IMP-F016` (`Minor`): `hud.py` 24~26개 위젯 dirty-check 및 유휴 `_hurt_flash` 비활성화, 미니맵 4블록 양자화 + `Chunk` 컬럼 캐시 + 단일 패스 델타 파싱 + `cam_yaw` 흰색 시야 화살표(`MINIMAP_ARROW_RGBA`), `simulation.nearest_biome_direction()` 청크 캐시, `CropState.hydrated` (`edit_version` + 1.5s) 캐시.
- [x] `DBG-F022` (`Major`): `raycast_voxel()` `get_block_if_loaded()` 및 `extra_targets_2`, `generator.py` 공유 노이즈 + `Chunk` `biomes`/`surfaces` 캐시, `update_loaded_chunks(max_new_chunks=2)`, `mesher.py` Panda3D `y-up-left` 전면 와인딩 교정 및 청크 `double_sided=False`(스모크 스크린샷 육안 검증 완료)·`FLOWER_PATCH`/`BERRY_BUSH` `-84%` 경량화, `shaders.py` 벡터 클래스 캐시, `vfx.py`/플로팅 텍스트 엔티티 풀링, 정적 구조물 `flatten_strong()`, 정지 그림자·영웅 장비 dirty-check, `tests/test_turn7_audit_regressions.py`(`6`건) 추가.
- **Turn 7 수정 후 통과 게이트 (`a63fcf1` / `84ed3c2` 실측 — Turn 8 재감사 `7/7 Verified`)**:
  1. `PYTHONPATH=src pytest -q`: **`586 passed in 262.81s (0:04:22)`** (`0 failed, 0 skipped, 0 warnings`, `tests/test_turn7_audit_regressions.py` `6`건 포함). (PASS)
  2. `python3 -m compileall -q src tests packaging`, Ruby `YAML.safe_load_file` 2건, `git diff --check`, `--self-check`(`saves/` 미생성, 로그 정상), `xvfb-run` 12프레임 실엔진 스모크(`스모크 실제 Ursina 카메라 불변식 통과 (4방향 제로-롤, clip_near=-80.0, clip_far=220.0, WASD 일치)`, `1.2M` PNG 육안 검증). (PASS)
  3. GitHub Actions `51815560108` (`main`, 커밋 `84ed3c2`): `Headless Tests` `1m51s`(`586 passed in 96.89s`, 경고 `0`건) / `Offscreen Smoke` `36s`(실엔진 카메라 불변식 통과 + `ci_smoke.png` 업로드) / `Build Windows Desktop App` `1m27s` 전량 **`success`**, `VoxelFrontier.exe --self-check` 실측(`self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True`, `110` bytes 로그), `VoxelFrontier-v0.6.0-windows-x64.zip` (`71,668,681` bytes, 최상위 단일 폴더 `VoxelFrontier/`), Node.js 20 경고 `0`건. (PASS)

### Turn 8 전 기능 실실행 종합 감사 보완 (`docs/audit/audit_report_8.md`, `9423bee` — **`HOLD`** → 전량 보완, Turn 9 재감사 대기)
- **이전 항목 재감사 결과 (`bc15b3e`):** Turn 7 Windows 10 지적 사항 **7/7건(`DBG-F019`, `XPF-F005`, `DBG-F020`, `IMP-F015`, `DBG-F021`, `DBG-F022`, `IMP-F016`) 전량 `Verified`**, 프레젠테이션 레이어·보안 AST **`0`건 결함**.
- [x] `IMP-F017` (`Major`, 게이트 차단): `simulation.py:_handle_primary_secondary()`에 `_has_melee_target_in_arc()`·`_is_axe_mine_target()` 추가 → `wood_axe`/`iron_axe` 좌클릭 시 전방 근접 몬스터 타격 우선 및 비전투 목재/구조물 벌목 유지.
- [x] `DBG-F023` (`Major`, Turn 7 회귀): `simulation.py:_mine_block()`·`_try_place_active()` 구조물 변경 직후 `_invalidate_step_caches()` 즉시 호출 + `lifestyle.py:update_survival()` `p.hp > max_hp` 안전 클램프.
- [x] `DBG-F024` (`Major`, 게이트 차단): `lifestyle.py:find_nearby_water()` 실수 중심 거리 통일(`<= max_dist`, `6.5 < 6.8`)로 동시 틱 낚시 자가 취소 제거.
- [x] `DBG-F025` (`Major`, 게이트 차단): `bosses.py:handle_day_cycle_events()` 16각도 + 다중 반경 안전 지상 재시도 도입 및 실제 스폰 수(`spawned_count > 0`) 기준 `RAID_START` 발행(0마리 빈 습격 방지).
- [x] `IMP-F018` / `IMP-F019` (`Minor`): 신규 배치 `campfire` 미활성(`activated=False`) 시작 및 최초 `F` `+20 HP` 회복 복원; 4개 문서 `SYNTH_VERSION=3`·`designs.md` 피치 `35.264°`·상단 배너 동기화.
- [x] `DBG-F026` / `DBG-F027` / `DBG-F028` (`Minor`): 유적 횃불(`40/40`)·상자(`180/180`) HP 명시 및 텔레포트 청크·랜드마크 선로드, 나룻배(`water_y+1..+2`)·광산 수레(`rail_y..+1`) 고체 벽 충돌 차단, `execute_craft()` 원자적 슬롯 스냅샷 롤백, 3대 보스 AoE·2페이즈 충격파 수직 `abs(dy) <= 3.5` 제한.
- [x] `SEC-F007` (`Minor`) & `XPF-F006` (`Major`): `CropState`/`VehicleEntity`/`GravestoneEntity` 역직렬화 경계 강화, `restore_snapshot()` 고아 `chests` 정리, `InventoryState` `bool`/비양수 거부, `chunk.py:update_loaded_chunks()` `math.floor()` 정렬, `tests/test_turn8_audit_regressions.py`(`9`건) 추가.
- **Turn 8 수정 후 통과 게이트 (`15692f2` 실측)**:
  1. `PYTHONPATH=src pytest -v` (CI 실측): **`595 passed in 117.98s (0:01:57)`** (`0 failed, 0 skipped, 0 warnings`, `tests/test_turn8_audit_regressions.py` `9`건 포함). (PASS)
  2. `python3 -m compileall -q src tests packaging`, Ruby `YAML.safe_load_file` 2건, `git diff --check`, `--self-check`(`self-check OK: i18n=430 wavs=29 atlas=25110 bytes frozen=False`, `saves/` 미생성), `IMP-F019` 잔여 표기 `0`건. (PASS)
  3. GitHub Actions `51833111394` (`main`, 커밋 `15692f2`): `Headless Tests` `2m13s`(`595 passed in 117.98s`, 경고 `0`건) / `Offscreen Smoke` `52s`(실엔진 카메라 불변식 통과 + `ci_smoke.png` 업로드) / `Build Windows Desktop App` `1m16s` 전량 **`success`**, `VoxelFrontier.exe --self-check` 실측(`self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True`, `110` bytes 로그), `VoxelFrontier-v0.6.0-windows-x64.zip` (`71,673,390` bytes, 최상위 단일 폴더 `VoxelFrontier/`), Node.js 20 경고 `0`건. (PASS)

### 거점·도로·다리·포탈·상점·안전지대 업그레이드 (완료 — `v0.7.0`, S1~S4 + E2E + Final F16 + 독립 Victory Audit `VICTORY CONFIRMED`)
- [x] **S1 (`37` 신규 테스트, 감사 `CLEAN`)**: `core/types.py`(`GameMode.SHOP`/`PORTAL`/`INN`), `world/settlements.py`(LRU-32 `SettlementPlan`, 시작 도시 + 링1 마을 2 + 링2 변경 도시 1·마을 2 + 길가 여관 `2~4`, 스폰 보호 구역 제외, 밀집 방지 최소 거리, MST+루프 6블록 A* 도로·1-Lipschitz 경사·나룻배 통항 아치형 다리, 4-레이어 `ChunkOverlay`), `world/{generator,chunk}.py`, `tests/test_s1_settlements_worldgen.py` (`632 passed`, 96+38 시드 스트레스 결함 0건).
- [x] **S2 (`9` 신규 테스트, 감사 `CLEAN`)**: `game/{economy,settlements_runtime}.py` 신규 등 11개 `game/` 모듈 — `PlayerState.gold`/`discovered_settlements` v3 하위 호환, `Fraction` 정확 유리수 제로-차익거래(22구매/73판매/6보호), 무료 포탈/여관·아침 스킵 습격 무임승차 차단, 14점 안전지대 봉쇄(`1,145/1,145` 매트릭스), `tests/test_s2_gameplay_economy_safezone.py` (`641 passed`).
- [x] **S3 (`10` 신규 테스트, 감사 `CLEAN`)**: `render/{mesh_builders,world_renderer,entity_renderer}.py` — `build_npc_model` 5역할 지연 import, `settlement_nodes`/`_settlement_anim` 9종 시설·포탈 소용돌이·결계 링·6슬롯 `PointLight` 통합, `npc_nodes`/`_npc_shadows` 16m 이름표·접지 그림자, `tests/test_s3_render_settlements_npcs.py` (`99/99` 렌더 스위트 + `3/3` S3 E2E, `xvfb-run` 실엔진 스모크 `RC=0` `1.27MB`).
- [x] **E2E (`SETTLEMENT_E2E_READY: v0.7.0`, `114` 수집 항목, 감사 `CLEAN`)**: `tests/e2e/test_settlement_tier{1..4}.py` (Tier 1 `48` / Tier 2 `48` / Tier 3 `12` / Tier 4 `6`, `758` 단언).
- [x] **S4 (`10` 신규 테스트, `775/775 PASS`)**: `render/{ui_theme,hud}.py`(11토큰, 안전지대 배지·골드·거점 나침반·미니맵 도로/다리/거점/포탈/외곽 핍·`show_shop`/`show_portal`/`show_inn`), `app.py`(4콜백·Esc/단축키 격리·포탈 스냅·29 WAV 재사용), `data/i18n/ko.json`(`536`키), `tests/test_s4_hud_modals_app_smoke.py`(`10`), D3D 루트 문서 10종 동기화.
- [x] **Final (`F16`, Phase 1 + Phase 2 Tier 5 강화, 최종 `800/800 PASS`)**: Phase 1 경계 보완(`775/775`) + Phase 2 화이트박스 적대적 감사 21건 전량 수정(거점 보호 셀 구조물 배치 차단 및 `_in_reach` 엄격 정수 블록 검증, 조회/도달/전투/방어/화로/소환/퇴거 `1e7` 유한 가드·토템 보존·`summon_boss` 방향 정규화, `persistence`/`CropState` `1e7` 정렬·`restore_snapshot` `GameMode.PLAYING` 초기화, `rest_at_inn` 비수치/`<= 0` HP 거부·`max_dist`/`radius`/`teleport_to_waypoint` 검증 및 `Y` `1e7` 정합, `_teleport_player_to` 탑승물 정지·하차 이벤트, `hud.py` 실엔진 Ursina 8.3 `_click_kw()` 전 모달 확장·`>4,300`자리 정수/`MAX_GOLD`/XP/`±1e308`/공격력/부분 스텁 방어, `world_renderer.py` float32 `[-1e6, 1e6]` 클램프, 미사용 import `12`건 제거) + `tests/test_settlement_tier5_hardening.py`(`25`건) 추가, 최종 게이트(`48` 모듈 `800/800 PASS`, `45` `.py`/`31,530` LOC, `compileall`, `--self-check` `i18n=536`, `xvfb-run` 12프레임 스모크 + 실엔진 모달/한글 스샷 프로브, `git diff --check`) 전량 통과. (`v0.7.0` 릴리스 `fb722ef`, GitHub Actions `52063236755` 4/4 `success`).

### Turn 9 전 기능 실실행 종합 감사 보완 (`docs/audit/audit_report_9.md`, `a4db2ce` — Turn 8 `11/11 Verified`, `v0.7.0` 신규 5 Major + 5 Minor + Info 보완 완료)
- [x] **Turn 8 `11/11 Verified` 확인**: `fb722ef` 기준 Turn 8 전 항목 회귀 `0`건, AST 보안/격리 `0`건, 경제 제로-차익거래 증명, 메셔 `bad_winding=0 / 334,724`.
- [x] `IMP-F020` (`Major`): `bosses.py` 야간 안전지대 대피 `_raid_sheltered_in_safe_zone=True` 유지(새벽 임박 `tod >= 0.87` 유예 스폰 차단) 및 `persistence.py` `DayPhase.NIGHT` 대피 이력 복원.
- [x] `DBG-F029` (`Major`): `defense.py` 포탑·LOS·함정 `is_chunk_loaded_at()` 가드 및 `bosses.py:update_projectiles()` 미로드 투사체 즉시 정리 + `*_if_loaded` 전환.
- [x] `DBG-F030` (`Major`): `app.py` `DEAD`/`hp <= 0` 자동저장 차단 및 `_enter_world` `DEAD` 복원, `persistence.py` `hp <= 0` 시 `GameMode.DEAD` 유지, `transport.py`/`settlements_runtime.py`/`economy.py` `hp > 0` 가드 통일.
- [x] `DBG-F031` (`Major`): `world/settlements.py` `spur:start_city:spawn` 건조 강둑(`z = -6` 등) 완전 접지 종점 탐색 및 `allow_wet_end=False` 전환.
- [x] `DBG-F032` (`Major`): `world/settlements.py` `_prepare_deck_maps_and_finalize_piers()` O(|V|) 버킷 큐 2D 4-인접 1-Lipschitz(`|dy| <= 1`) 완화 및 중심선·교량·연석·교각 동기화.
- [x] `IMP-F021` / `IMP-F022` / `DBG-F033` / `DBG-F034` / `DBG-F035` (`Minor` 5건) & `SEC-F008` (`Info`): 여관 4방위 3폭 입구 개방·`signpost_approach` 보호, `BUILD_GUIDE.md` `v0.7.0` 태그 동기화·`hud.py` `show_storage`/`show_waypoint` `_click_kw()`, `_sync_npcs` 로드 청크 가드·`_cached_ground_y` 미로드 비캐시, 미니맵 `_minimap_road_cache`·2-패스 `dilate_no_foliage()`, `app.select_hotbar()` 모달 가드·`economy.py` `MAX_GOLD` 초과 판매 거부, `world/chunk.py` 보호 블록 델타 필터(`SEC-F008`), `lifestyle.py` 화로 수직 `|dy| <= 4.0`.
- [x] `XPF-F007` (`Major`): `tests/test_turn9_audit_regressions.py` (`11`건) 추가 및 전체 `811` 테스트·CI 검증 완료 (`9aacac2`, GitHub Actions `52433738492` & `52434616380`: `Headless Tests` `811 passed` / `Offscreen Smoke` / `Build Windows Desktop App` `self-check OK: i18n=536 wavs=29 frozen=True` 전량 `success`).

### Turn 10 독립 재감사 (`docs/audit/audit_report_10.md`, `1c07310` — **`PASS`**, `v0.7.1` 릴리스)
- [x] **Turn 9 전 항목 `12/12 Verified` + 보너스 `Info` 검증 완료**: 신규 `Critical`/`Major`/`Minor` 및 회귀 `0`건, AST 보안·격리 `0`위반, 미공개 7시드 포함 20-시드 스트레스 `0`결함(`bad_spurs=0`, `bad_cliffs=0`, `bad_inns=0`, `unprotected_signs=0`), 웜 미니맵 베이스 재구축 `-60.4%`(`11.11 → 4.40 ms`).
- [x] **`IMP-F023` (비차단 `Info`) 정리 & `v0.7.1` 패치 릴리스**: `spec.md` §8 디렉터리 트리 주석 4줄(`L129, 134, 188, 221`) 동기화 및 `0.7.1` 버전 범프·`v0.7.1` 태그 릴리스 발행 (`9854cf1`).

### Turn 11 `v0.7.1` 릴리스 최종 승인 감사 (`docs/audit/audit_report_11.md`, `6cbc631` — **`PASS` 최종 승인**)
- [x] **`IMP-F023` `Verified` & `v0.7.1` 6중 교차 일치**: `pyproject.toml == __version__ == "0.7.1"`, `tag v0.7.1 == 9854cf1`, 10종 루트 문서·`BUILD_GUIDE.md` 태그(`0.7.0` `0`건)·`spec.md` §8 수치(`45` `.py`/`31,856` LOC, `49` 모듈/`811` 테스트) 100% 일치, 강화된 `test_turn9_dbg_f034` (`road_kind_calls == 0`) 포함 `33/33` 로컬 회귀·콘텐츠·AST 보안 PASS.
- [x] **CI/CD & 릴리스 ZIP 포렌식 무결성 최종 승인**: GitHub Actions `52443606883`(`v0.7.1`, 4/4 `success`) & `52443603300`(`main`, 3/3 `success`) 전량 `811 passed, 0 warnings` · `Offscreen Smoke` PASS · `VoxelFrontier.exe --self-check OK`; 발행된 `VoxelFrontier-v0.7.1-windows-x64.zip` (`71,830,831 B`) `sha256sum -c OK` (`2cbcdf370eafc6ba412c955f07d83f9f56ff7a8cfe50770171090bd45b8d836d`), 단일 루트 `VoxelFrontier/` `500` 엔트리, 금지 항목 `0`건, `PYZ.pyz` `44/44` 모듈 + 바이트코드 `__version__ == '0.7.1'` 확인. 신규 결함 **`0`건**.

### `v0.8.0` 컨텐츠 5배 확장 & 풀리깅 `.glb` 호환 준비 (`docs/design/v0.8.0_expansion_spec.md`, `ADR-015`~`ADR-018` — Phases 1~4 구현·검증 완료, `v0.8.0`)
- [x] **마스터 설계 확정 (`docs/design/v0.8.0_expansion_spec.md`, `ADR-015`~`ADR-018`)**: 채집·내부 시스템 소요 계산, 5배 컨텐츠 매트릭스(`380` 아이템 / `285` 레시피 / `15` 스킬 / `40` 몬스터: 중간보스 `8` + 레어보스 `5` 혼합 부하 편대), 3단계 몬스터 리쉬·원점복귀·원거리 디스폰, **Opt-in 전용** 100만+ 폴리곤 `.glb` 변환 CLI(`tools/import_glb.py`, 기본 미적용·`registry.json` 초기 비움) 및 `128×128` 텍스처 통일 명세 완료.
- [x] **Phase 1 — 내부 시스템 · 채집 기반 · 몬스터 리쉬 AI (`822/822 PASS`, `test_v080_phase1.py` `11/11`)**: `data/catalog/` `12`모듈 분할(100% 재수출), `BlockId` `21→40` & `ATLAS_VERSION=4`(`8×8`, `512×512`), 작물 `6`종·낚시 `12`종, 장비 `7`슬롯(`EquipmentMap` `"armor"↔"body"` 별칭)+세트효과, 공용 `StatusEffect` `9`종(`game/status.py`), 스킬 `4`슬롯(`R/V/C/X`) 로드아웃, `54`칸 가방/`36`칸 상자, `schema_version=4`(`v1~v3 → v4` 마이그레이션), 전 몬스터 3단계 리쉬/원점복귀/원거리 디스폰 + `elite_camps` + `MAX_ACTIVE_MOBS=36`.
- [x] **Phase 2 — 5배 컨텐츠 & 중간보스(`8`)·레어보스(`5`) 부하 편대 (`830/830 PASS`, `test_v080_phase2.py` `8/8`)**: `380` 아이템, `285` 레시피(`8`제작대, 엄격 DAG, 미사용 자원 `0`), `40` 구조물, `15` 스킬(Lv3/4/6 해금 + `9`스킬서), `40` 몬스터(`24`일반 + `8`중간보스 + `5`레어보스 + `3`메인보스, 혼합 부하 편대·전용 패턴·보상·`MAIN_BOSS_IDS` 제단 분리), `ko.json` 전수 번역(`1,216`키, `n=3,4,5` 약어 충돌 `0`), `380`아이템 `Fraction` Bellman-Ford 제로-차익거래(`SELL_PRICES=374`, `PROTECTED=6`, 중앙 마진 `1.2800`) 자동 검증.
- [x] **Phase 3 — 100만+ `.glb` 준비 인프라 & `128×128` 시각 통일 (`834/834 PASS`, `test_glb_pipeline.py` `4/4`)**: `tools/import_glb.py`(`src/` 외부, `1,003,520 → 1,772` tris 리깅·클립 보존 + `128×128` 베이크 + `--verify`/`--remove`), `data/models/registry.json`(초기 `{}` · 번들 `.glb` `0`건), `render/model_loader.py`(Opt-in `Actor` 로더 + 심링크/경계/SHA-256 + `0ms` 폴백), 절차적 모델 `128×128` 텍스처 통일(`build_character_texture_128`), `voxel_frontier.spec` 연동, `--self-check` `models=0` 및 Xvfb 스모크 PASS.
- [x] **Phase 4 — UI/HUD 전면 개편 · `app.py` 배선 · 문서 전수 동기화 (`840/840 PASS`, `53` 모듈, `test_v080_phase4_hud.py` `6/6`)**: `7`슬롯 장비창·세트/확장 스탯·`54`칸 탭/정렬/병합 가방·`36`칸 보관함·`8`제작대 `11`카테고리/검색·상점 필터·`4`스킬바(`R/V/C/X`)·`K` 스킬 로드아웃 모달·상태이상 바·중간/레어보스 티어/호위 보스바·미니맵 정예/레어보스 핍(정상 프레임 `.text` 쓰기 `0`회, 전 `9`모달 `_click_kw`), `ko.json` `1,260`키, `compileall`/`YAML OK`/`AST_SEC=0`/`AST_ISO=0`/격리 `--self-check`(`models=0`)/Xvfb 12프레임 스모크(`1,273,028` bytes, 4방향 제로-롤) 전량 PASS.
- [x] **CI 실측 통과 (`main` 커밋 `977ca97`, GitHub Actions 런 `52538992254` 활성 3/3 `success`)**: `Headless Tests` (`162551579904`, `840 passed in 228.86s`, 경고 `0`건), `Offscreen Smoke` (`162554456184`, 4방향 제로-롤 불변식 통과 · `ci-smoke-screenshot` `1,273,404` bytes), `Build Windows Desktop App` (`162554456244`, Windows `--self-check OK: i18n=1260 wavs=29 atlas=75499 bytes models=0 frozen=True`, `VoxelFrontier-v0.7.1-windows-x64.zip` `72,080,446` bytes).

### Turn 12 전수 실실행 종합 감사 보완 (`docs/audit/audit_report_12.md`, `eb219cd` — **`HOLD`** → `2 Critical + 17 Major + 11 Minor + XPF-F008` 전량 보완 완료)
- [x] **`DBG-F036` (`Critical`)**: `simulation.py:_mine_block()` `world.deltas` 배치 셀 `harvest_yield_bonus` 0 차단 + `economy.py:HARVEST_YIELD_ELIGIBLE_BLOCKS`(천연 비설치 22종) 화이트리스트 + `hyb=0.0`/`1.0` Bellman-Ford `verify_zero_arbitrage()` 차익 `0`건(중앙 마진 `1.2797`).
- [x] **`DBG-F037` (`Critical`)**: `persistence.py:restore_snapshot()` `valid_chest_ids`에 `_CHEST_STRUCTURE_TYPES = frozenset({"chest", "large_chest"})` 적용해 `large_chest` 36칸 디스크 왕복 100% 보존.
- [x] **`IMP-F024`~`F026` (`Major` 3건)**: 죽은 아이템 `13`종 레시피 추가(`RECIPES` `285 → 298`, 비보호 `295`, `380/380` 전량 도달 가능), 특수 화살 `6`종 활 사격 연동 + 투척 폭탄 `3`종(`frost_bomb`/`fire_bomb`/`shock_orb`, 안전지대 차단) 구현, `ProjectileEntity` 확장으로 투사체 `hunters_mark`(+30%)·`berserk_roar`(+12% 실피해 흡혈)·`arrow_volley` 관통·`shadow_step` 확정 치명타 통합.
- [x] **`DBG-F038`~`F044` (`Major` 7건)**: `damage_monster() -> float` 실피해 반환으로 안전지대 경계 디버프·무료 흡혈 및 `venom_rain`/`meteor_strike`/`piercing_lunge`/`shadow_step` 안전지대 진입 차단, 치사 DoT 즉시 사망 및 `DEAD` 직접 호출 가드, `grappling_hook` LOS/안전지대/스웹트 충돌/지면 검사, 원거리 적/보스 `8/8`종 투사체 `on_hit_status` 전파, 3페이즈 레어보스 + 다중 보스(`active_bosses` 8체)·호위(`active_boss_escorts` 24체) 영속화, `_append_herb_cross` 법선 교정(`bad_winding == 0`), 신규 5작물 미성숙 시 고유 `seed_item` 반환.
- [x] **`DBG-F045`~`F046` (`Major` 2건)**: `inventory.classify_item_category()`로 `380/380` 가방·상점 필터(포션 32종·`consumable` 24종 포함) 및 정렬 버킷 통일, `_craft_search_field.active` 동안 `app._on_input()` 전역 단축키 억제(`Enter` 적용/`Esc` 닫기).
- [x] **`DBG-F047`~`F049`, `SEC-F009`~`F010` (`Major` 5건)**: `GlbRigHandle.set_local_offset()`/`set_tint()` Panda3D `NodePath`/`Actor` 실호환(텍스처 GLB 중립 `(1,1,1,1)` 틴트), `model_loader.py` 필수 64-hex `sha256` Fail-Closed, `tools/import_glb.py` 퇴화 높이(`raw_h < 1e-4`) 거부·임시 스테이징 `--verify` 원자적 교체/롤백·`NaN`/`Inf`/OOB 인덱스 차단·bufferless `accessor.count` OOM 폭탄 방어(`<= 4_000_000`, `<= 64 MB`)·반복 스택 DFS(`depth <= 256` + 순환 탐지)·`bool`-as-`int` 거부(`registry.json` 빈 `{}` 유지).
- [x] **`IMP-F027`~`F030`, `DBG-F050`~`F053`, `SEC-F011`~`F013` (`Minor` 11건) & `XPF-F008`**: `ko.json` `1,280`키(`status.*` `9`키 + `X`/`K` 힌트 + `label.shop_empty_filter` + `label.tt_*` `10`키), `INVENTORY` `K` 전환, 툴팁 확장 스탯 `10`종 + 전 `7`슬롯 `[정보]`, `STATUS_NEG_BG`/`STATUS_POS_BG`, `pyproject.toml` `"data/models/*.json"`, `poison` `3.5` SSoT · `crystal_fishing_rod` `7.5`/`0.25` · `venom_rain` `4s` 장판 · `meteor_strike` `0.6s` 예고, 수중 캠프/원거리 DoT 전 디스폰/`36`캡/경계 `stuck_timer`/탑승 대시 하차, `shield` 언클램프/포탑 명중 상태이상/호위 재로드, HUD·여관 `effective_max_stamina()`/오버레이 `[X]`/`craft_recipe`·`upgrade_gear` 가드, `model_loader` SHA·템플릿 캐시·이중 `removeNode` 방지, `height`/`schema_version`/`StatusEffectInstance`/`persistence` 화이트리스트/`hud.py` `±1e308`·`10**5000` 정제, 루트 D3D 문서 10종 동기화 및 `tests/test_turn12_audit_regressions.py`(`17`건) + `380/380` 도달성(`1`건) 추가.
- [x] **Turn 12 수정 후 로컬 게이트 실측 통과 (`54` 모듈 `858/858 PASS`)**: `pytest` **`858 passed, 0 failed, 0 errors, 0 skipped, 0 warnings`**(`1,455.74s`), `compileall -q src tests packaging tools` / `YAML OK` / `AST_SEC=0` / `AST_ISO=0` / `registry.json == {}` / 격리 `--self-check` (`self-check OK: i18n=1280 wavs=29 atlas=77133 bytes models=0 frozen=False`, `saves/` 미생성) / Xvfb 12프레임 실엔진 스모크(4방향 제로-롤 불변식 통과, `1,274,034` bytes PNG, `saves/` 미생성) 전량 PASS.
- [x] **Turn 12 GitHub Actions CI 실측 통과 (`main` 커밋 `7bad685`/`8ee2183`, 런 `52595384383` & `52597132871` 활성 3/3 `success`)**: `Headless Tests` (`162747259210`, `6m15s`, **`858 passed in 360.08s`**, `0 warnings`), `Offscreen Smoke` (`162751150619`, `32s`, 4방향 제로-롤 불변식 통과 · `ci_smoke.png` `1,274,317` bytes, 아티팩트 `18177076137`), `Build Windows Desktop App` (`162751150716`, `1m32s`, Windows `--self-check OK: i18n=1280 wavs=29 atlas=75499 bytes models=0 frozen=True`, `PYZ.pyz` `57/57` 모듈).

### Turn 13 독립 재감사 (`docs/audit/audit_report_13.md`, `a588469` — **`PASS`**, `v0.8.0` 정식 릴리스 발행)
- [x] **Turn 12 전 항목 `31/31 Verified` + 보너스 `5`건 검증 완료**: Critical 2건(`DBG-F036`~`F037`), 교차-패스 Critical 1건(`XPF-F008`), Major 17건(`IMP-F024`~`F026`, `DBG-F038`~`F049`, `SEC-F009`~`F010`), Minor 11건(`IMP-F027`~`F030`, `DBG-F050`~`F053`, `SEC-F011`~`F013`) 전량 독립 적대 프로브로 `Verified` 확인; 회귀 및 신규 Critical/Major/Minor 결함 **`0`건**, AST 보안·격리 **`0`위반**, `src/` `numpy=0`, 웜 미니맵 `4.25 ms`, `data/models/registry.json == {}` (번들 `.glb` `0`건).
- [x] **`v0.8.0` 정식 릴리스 발행**: `pyproject.toml`, `src/voxel_frontier/__init__.py`, `CHANGELOG.md`(`## [0.8.0] - 2026-12-30`) 및 루트 D3D 문서 10종 일괄 `0.8.0` 동기화 후 `v0.8.0` 태그 푸시로 GitHub Actions Windows Release(`4/4` jobs, `VoxelFrontier-v0.8.0-windows-x64.zip` + `.sha256`, 런 `52652364200`) 자동 발행.

### Meta-Audit #1 & Meta Re-Audit #1 (`docs/audit/meta_audit_report_1.md` → `meta_audit_report_2.md`, `v0.8.1` 패치 릴리스)
- [x] **`META-F001` (설산 어종 도달성 — `Verified`)**: `SEA_LEVEL=14` 유지 + `lifestyle.py:_resolve_fishing_biome()`(수면/플레이어/반경 12 설산 경계 강) + `find_nearby_water()` 하향 `dy=-12..0` 확장으로 `30/30` 시드 실월드에서 `glacier_salmon`/`frost_cod` 및 요리 3종 획득 복원.
- [x] **`META-F002` (신규 8종 광석 지표 노두 · 설산 `SNOW` — `Verified`)**: `generator.py:_populate_features()` 바이옴별 지표 광석 노두(`surf > 0` 전 8종, `in_sanctuary`/`no_foliage_mask` 준수, `sample_column()` 비트 동일), `SNOW` 임계 `33 → 29`(`23.3~24.3%`), `tin_ore`/`silver_ore`/`rune_stone_ore` 몬스터·유적 보조 드랍(`verify_zero_arbitrage(0.0 & 1.0)` 유지).
- [x] **`META-F003` (모달 일시정지 일관화 — `Verified`)**: `app.py:_update()`에서 `modal_open`(`_skills_open`/`_milestones_open`/`_victory_open`) 시 `sim.step()`·렌더러 동기화·자동저장 중단.
- [x] **`META-F004` (`MAX_ELITE_CAMPS=256` 포화 & `96m` 호위 무한 파밍 — `Verified`)**: 처치된 `rare_boss` 즉시 제거, 상한 도달 시 비쿨다운 최원거리 항목 우선 축출(활성 3일 `mid_boss` 쿨다운 보존), `remaining_escorts`/`escorts_day` 영속화로 `96m+` 호위 무한 재생성 차단.
- [x] **`META-F005` (`128×128` 텍스처 첫 도시 프리즈 — `Verified`)**: NPC 텍스처 시드 `f"{canonical_role}:{variant_idx}"` 통합 + `atlas.py:build_character_texture_128()` 최적화(텍스처당 `58.65 → 2.99 ms`, 5 NPC 첫 도시 `294.7 → 15.41 ms`, `numpy` 미사용).
- [x] **`META-F006` (`sim.step()` 핫스팟 — `Verified`)**: `bosses.py:update_elite_camps()` `0.5s` (2 Hz) 쓰로틀 + `entity_id` $O(1)$ 조회 + `chunk.py` 정수 조회 테이블(`_SOLID_BLOCK_IDS_INT`/`_BLOCK_ID_BY_INT`) + `physics.py` 고속 유한 가드(`24`몹+`256`캠프 `6.54 → 3.47 ms/tick`, `25`몹+`256`캠프 `7.44 → 3.87 ms/tick`).
- [x] **`META-F007`~`META-F009` & `META-F011` (`Verified` + 1줄 수정 완료)**: `tests/e2e/test_content_integrity.py` 실월드 도달성 테스트 + CI `compileall ... tools`(`META-F007`), `app.py` `X` 키 안전지대 외곽 비탑승 전투 시 4번 스킬 우선(`META-F008`), Meta Re-Audit #1(`cea53ae`) 적발 `META-F011`(`app.py:1328` `current_safe_zone` → `is_in_safe_zone()`/`safe_zone_at()` 폴백 수정 + 안전지대 내부 주차 탈것 회수 회귀 단언 추가), `persistence.py` `v1~v3 → v4` 레벨 해금 스킬 소급 해금(`META-F009`), 회귀 스위트 `tests/test_meta_audit_1_regressions.py`(`9`건) 추가.
- [x] **`v0.8.1` 패치 릴리스 발행**: `pyproject.toml`, `src/voxel_frontier/__init__.py`, `CHANGELOG.md`(`## [0.8.1] - 2027-01-01`) 및 루트 D3D 문서 10종 `0.8.1` 동기화 (`7f0bba9` CI 런 `53158068118` `868 passed, 0 warnings` 3/3 `success`, `registry.json == {}`, `AST_SEC=0`, `AST_ISO=0`), `v0.8.1` annotated 태그 푸시 및 GitHub Actions Windows Release 4/4 `success` 확정 (`53165983058`).

### `v0.9.0` 도트 픽셀아트 아이콘 전수 제작 · UI 가독성/레이아웃/문구 정비 · 물 셰이더 & 전투 연출 개선 (완료 — `VICTORY CONFIRMED`)
- [x] **자체 도트 픽셀아트 아이콘 (`090e447`, Tier 1+2 일괄)**: `tools/generate_icons.py` + `tools/icon_art/` (순수 Python+Pillow, `numpy`/Aseprite 미사용), `32×32 px` `1024×512` 아틀라스(`465` 고유 + `8` 별칭 = `473` ID, 여유 `47`슬롯), `packaging/icon.ico`(`16/32/48/256 px`), `render/icon_loader.py` 보안/지연 로더, `hud.py` 8개 화면 연동, `tests/test_icon_pipeline.py`, `docs/design/icon_previews/` 7종 (`879/879 PASS`, 독립 Victory Audit `VICTORY CONFIRMED`).
- [x] **UI/문구 정비 (Track 1·2 + Polish)**: `ko.json` `1,280 → 1,282`키(`벽정`/`창공`/`빙철`/`흑요`/`기력` 오타·용어 불일치 `0`건, `crystal_sword` `"수정 검"`, `controls_hint` `154 → 68자`, `toast.boss_phase3`·`label.crit_hit`), `hud.py` `12/12` 모달 `BG_MODAL_DIM`+`play_root` 분리, `< 0.52` 초소형 폰트 `34 → 0`개소, 스킬 바 `(0.214, 0.052)`/`text_size=0.58`, `_CRAFT_PER_PAGE = 8`(`38p`)+2줄 제작대 상태, `_short_name` 호출 `9 → 3`곳.
- [x] **물 셰이더 · 전투 연출 · 보스 시인성 · 상태이상 3D 표시 · 오디오 (Track 3·4 + Polish)**: GLSL `#version 130` 주기 연속 도메인 워핑 노이즈·4방향 파동·`ATLAS_VERSION=5` 토로이달 보로노이 커스틱·수심 코너 스무딩/수중 AO 완화, 스킬 `15/15` 전용 색+보조 VFX, 무기 베기 `49/49` 티어, 보스 `16/16` 테마+수직 경고 광휘+`toast.boss_phase3`, 몬스터 상태이상 `9/9` 3D 시각화, `_CAM_CRIT_FOV_PUNCH=-1.4`, `boss_slam.wav`/`crit_hit.wav`(`SYNTH_VERSION=3`, `31`트랙), `tests/test_ui_vfx_phase_abc.py`(`9`건), `docs/screenshots/*` 4장 전체 최신화 (`57` 모듈 **`888/888 PASS`**, 독립 Victory Audit `VICTORY CONFIRMED`).

### Phase 5 후보 (추후 진행 예정)
- [ ] 실기기 Windows에서 릴리스 ZIP(`VoxelFrontier.exe`) 실행·한글 폰트(`malgun.ttf`)·OpenAL 오디오·마우스 피킹 검증
- [ ] `windows-latest` 러너의 GDI Generic OpenGL 1.1 제약 하에서 `.exe` 스모크 단계 실측 검증
- [ ] 필요 시 오픈 라이선스 한글 `.ttf` 내장, Inno Setup 설치파일 또는 GitLab 미러링(`release.assets.links`) 확장
- [ ] `O_NOFOLLOW`/하드링크 검사 및 사용자 제공 `.glb` 실에셋 선택 적용

## 2. 핵심 리스크 및 완화
| 리스크 | 심각도 | 완화 전략 |
|---|---|---|
| GLSL 130 미지원 구형 GPU / Mesa `llvmpipe` 드라이버 제약 | 중 | `DirectionalLight(shadows=True)`/`lit_with_shadows_shader` 영구 배제, `shaders.py` 예외 포착 시 고정 파이프라인 자동 폴백, Pause `그래픽 품질`(`높음`/`보통`) 토글 제공 |
| 실기기 Windows OpenAL/`malgun.ttf`/GPU 및 `windows-latest` OpenGL 1.1 | 중 | `--onedir` + `upx=False` + `<runtime_root>/logs/voxel_frontier.log` + 비-`tkinter` `MessageBoxW` 폴백; 실기기 및 CI 실측 필요 |
| 3파일 순차 `os.replace()` 전원 차단 창 | 하 | 3파일 사전 심볼릭 링크 검사 + `allow_nan=False` 사전 직렬화 + `.tmp` `fsync` 후 커밋 (`SECURITY.md` §5) |
| 비보스 습격자 `WorldSnapshot` `v4` 미저장 | 하 | 습격 플래그(`raid_spawned_today`, `raid_active`, `raid_damage_taken`, `dusk_warned_today`) 및 다중 활성 보스(최대 `8`체·3페이즈)·호위 부하(최대 `24`체)·`elite_camps`/드랍/탑승 탈것은 `v4`에 보존 |
| 무한 청크 생성/메싱 프레임 드랍 | 중 | 노출면 컬링 + LUT/지연 바이옴 캐시 + 인접 청크 `dirty` 전파 + 프레임당 리빌드 `2`청크 제한 + 미니맵 캐싱 |
| 절차적 거점·도로 생성 지연 | 중 | `SettlementPlan` 시드별 LRU-32 캐시 + 6블록 거친 A* 탐색 + 4-레이어 `ChunkOverlay` 지연 적용(`sample_column()` 무손상) |
| 상점 경제 차익거래 · 안전지대 우회 (`v0.8.0` 380아이템 확장 포함) | 하 | 천연 `HARVEST_YIELD_ELIGIBLE_BLOCKS` 화이트리스트 + 정확 유리수(`Fraction`) `hyb=0.0`/`1.0` 제로-차익거래 전수 자동 검증 + 원자적 스냅샷 롤백 + 14개 경로 안전지대 봉쇄(경계 디버프/흡혈 차단 포함) + 2D 선분-원 투사체 차단 |
| 세이브 손상 및 경로 트래버설 (`schema_version=4` 마이그레이션 포함) | 하 | `SLOT_ID_RE` `\A...\Z` + 심볼릭 링크 거부 + `meta.slot_id` 일치 + `persistence.py` 상한·`SKILLS`/`ENEMIES` 화이트리스트·`chest`/`large_chest` 보존 + `v1~v3 → v4` 무손실 마이그레이션 + AST 보안 테스트 |
| 40종 몬스터·중간/레어보스 부하 편대 누적에 의한 성능 저하 | 중 | 전 몬스터 3단계 리쉬·원점복귀·원거리 디스폰(`64/96/120/128m`) + 경량 `elite_camps` 재방문 복원 + `MAX_ACTIVE_MOBS = 36` 하드 캡 |
| 100만+ 폴리곤 `.glb` 변환 부하·런타임 용량/보안 오염 | 중 | `tools/import_glb.py`를 `src/` 외부 개발 도구로 격리(`numpy` 런타임 배제, bufferless OOM 상한·반복 DFS·원자적 스테이징 `--verify`), `1,000~2,500` tris + `128×128` PNG 사전 베이크, `registry.json` 초기 비움(Opt-in)·필수 64-hex `sha256` Fail-Closed 및 절차적 모델 무해 폴백 강제 |
