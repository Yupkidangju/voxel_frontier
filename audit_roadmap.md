# 복셀 프론티어 (Voxel Frontier) — 감사 및 로드맵 (`audit_roadmap.md`)

> 문서 버전: `0.4.0` (`[Unreleased]` 유기적 연결성·완성도 업그레이드 반영) | 기준 문서: `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `SECURITY.md`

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

### 유기적 연결성·완성도 업그레이드 (완료 — `[Unreleased]`, M1~M5 + E2E + Final F22)
- [x] **M1 (`87 passed`)**: `EventKind(str, Enum)` `34`종, `catalog.py` SSoT(`UPGRADE_COSTS`, `MAX_UPGRADE_LEVEL`, 구리 티어 2종, 증표 제단 3종, `MILESTONES` 8종), `bridge_plank` 증식 방지, `trophy` 드랍 면제, `CraftAvailability`, `get_terrain_surface_y()`, `DayNightClock` 직렬화.
- [x] **M2 (`107` non-E2E)**: `simulation.py` `1,761 → 888` LOC(`-49.6%`), 신규 서브모듈 7종(`persistence`, `landmarks`, `lifestyle`, `defense`, `transport`, `bosses`, `milestones`), 읽기 전용 쿼리/액션 헬퍼 13종, `crop.stage`·유적 지형/BFS·포탑 LOS·실시간 벽/문 HP·탈것 회수 수정.
- [x] **M3 (`29` WAV, `13/13` 스텁)**: `SYNTH_VERSION=2` 6 앰비언트+23 SFX, `AudioPlayer` 채널 분리/볼륨 드리프트 차단, `ATLAS_VERSION=2`(`256×256`), 바이옴/습격/보스 대기 틴트, 제단/묘비/수분 작물/실루엣/고스트 범위 링/이벤트 FX, `Filename.fromOsSpecific`.
- [x] **M4 (`401` `ko.json` 키, `0` 약어 충돌)**: FIFO 토스트 큐(최대 4개), 8 제작 탭(`전체`/`기초`/`시설`/`건축`/`제련`/`요리`/`연금`/`장비`), 비율/비활성 사유/강화 미리보기/79종 툴팁, 야간 습격 배너, `WORLD_SELECT`/`WAYPOINT` 페이지네이션, `백팩 모두 넣기`, 일시정지 설정(SFX/BGM/전체화면/FPS 기본 OFF/키 안내).
- [x] **M5 (완료 — 2차 경계 방어 포함)**: `app.py` 34 `EventKind` 전수 처리·거리 감쇠·원거리/비정상 좌표 진동 억제·동시 사망 `DEAD` 우선·승리 모달 1회·시설 `F` 사후 `_station_tab_from_events` 우선 매칭·중복 SFX 제거·오류 원문 비노출·시드/이름/저장 예외 방어·모달 단축키 차단/모드 가드·`--no-save`(`main()` 및 `__init__()` 공통 `smoke_frames > 0` 기본값)·`Filename.fromOsSpecific` 스크린샷·`win32` `frozen` `MessageBoxW` 폴백·`held_keys.get()`, `.gitignore`(`.agents/`), `pyproject.toml`(`setuptools>=77.0`, `license = "Apache-2.0"`), CI 스모크(`ci_smoke.png`, `.exe` 스모크 경합 가드, `.gitlab-ci.yml` `compileall`), `test_m5_app_integration.py`(`24`항목/`21`함수), D3D 문서 10종 정합화(`LESSONS_LEARNED.md`, `SECURITY.md` 포함).
- [x] **E2E 트랙 (`144`개 수집, `144/144 PASS`)**: `test_content_integrity.py`(`8`), `test_contracts_and_security.py`(`14`), `test_presentation_stubs.py`(`13`), `test_tier1..4_*.py`(`109`, stale 픽스처 `5`건 정합화 완료).
- [x] **Final (F22) Tier 5 경계 강화 및 정합화**: `floor_div_mod` 정확한 정수 `divmod`, `world/chunk.py` 정규 ASCII `pos_str` 검증, `bosses.py`(`active_boss` 비수치/`bool`/비유한/`OverflowError` 가드, 버프 타이머 게이트, `NaN` 거리 정리), `simulation.py`(`step(dt)` `OverflowError`, `buff_speed_timer` 게이트, 구조물 철거 `structure=`), `transport.py`/`combat.py`/`lifestyle.py` `NaN` fail-closed, `world_renderer.py` 예외 범위 축소, `app.py` `R1`/`R3`/`R4`/`R6`/`R7`/`R9`, `.github/workflows/windows-release.yml` `Win32Exception` 포착, `test_m5_app_integration.py` `CHEST_SIZE`/`"cobblestone"`/`"개척의 첫걸음"` 정합화, `tests/test_tier5_hardening.py`(`9`) 추가.
- **최종 통과 게이트 (Final F22 실측, 총 `328`개)**:
  1. `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -p no:cacheprovider -v`: **`328 passed in 118.61s (0:01:58)`** (`0 failed, 0 skipped, 0 xfailed`). (PASS)
  2. `PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests` exit `0`, Ruby YAML 검증 2건 OK, `pyproject.toml`(`0.4.0`, `Apache-2.0`) 확인, `git diff --check` exit `0`. (PASS)
  3. `xvfb-run --smoke-frames 12 --auto-start --demo-phase23 --no-save` (Final 편집 후 실측): exit `0`, `996,004` bytes (`1280×720` RGBA), `SAVES_EXISTS: False`. (PASS)

### Turn 3 독립 감사 보완 (`docs/audit/audit_report_3.md`, `cb5faf1` — **`HOLD`** → 수정 완료)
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

### Phase 5 후보 (추후 진행 예정)
- [ ] 실기기 Windows에서 릴리스 ZIP(`VoxelFrontier.exe`) 실행·한글 폰트(`malgun.ttf`)·OpenAL 오디오·마우스 피킹 검증
- [ ] `windows-latest` 러너의 GDI Generic OpenGL 1.1 제약 하에서 `.exe` 스모크 단계 실측 검증
- [ ] 필요 시 `packaging/icon.ico`, 오픈 라이선스 한글 `.ttf` 내장, Inno Setup 설치파일 또는 GitLab 미러링(`release.assets.links`) 확장
- [ ] `WorldSnapshot` v4 후보: 비보스 일반 습격자 개체 영속화 및 `O_NOFOLLOW`/하드링크 검사

## 2. 핵심 리스크 및 완화
| 리스크 | 심각도 | 완화 전략 |
|---|---|---|
| 실기기 Windows OpenAL/`malgun.ttf`/GPU 및 `windows-latest` OpenGL 1.1 | 중 | `--onedir` + `upx=False` + `<runtime_root>/logs/voxel_frontier.log` + 비-`tkinter` `MessageBoxW` 폴백; 실기기 및 CI 실측 필요 |
| 3파일 순차 `os.replace()` 전원 차단 창 | 하 | 3파일 사전 심볼릭 링크 검사 + `allow_nan=False` 사전 직렬화 + `.tmp` `fsync` 후 커밋 (`SECURITY.md` §5) |
| 비보스 습격자 `WorldSnapshot` v3 미저장 | 하 | 습격 플래그(`raid_spawned_today`, `raid_active`, `raid_damage_taken`, `dusk_warned_today`) 및 활성 보스/드랍/탑승 탈것은 v3에 보존 |
| 무한 청크 생성/메싱 프레임 드랍 | 중 | 노출면 컬링 + 인접 청크 `dirty` 전파 + 프레임당 리빌드 `2`청크 제한 + 미니맵 캐싱 |
| 세이브 손상 및 경로 트래버설 | 하 | `SLOT_ID_RE` `\A...\Z` + 심볼릭 링크 거부 + `meta.slot_id` 일치 + `persistence.py` 상한 검증 + 정규 ASCII 델타 검증 + AST 보안 테스트 |
