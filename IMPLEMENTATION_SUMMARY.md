# 복셀 프론티어 (Voxel Frontier) — 구현 요약 (`IMPLEMENTATION_SUMMARY.md`)

> 문서 버전: `0.4.0` (`c799600` + `[Unreleased]` 유기적 연결성·완성도 업그레이드 + Turn 3 감사 보완) | 최신 동기화: `2026-12-25` | 기준 문서: `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `docs/audit/audit_report_1.md`, `docs/audit/audit_report_2.md`, `docs/audit/audit_report_3.md`, `SECURITY.md`

## 1. 전체 런타임 흐름
1. `python3 -m voxel_frontier` (또는 설치형 `voxel-frontier`, Windows 번들 `VoxelFrontier/VoxelFrontier.exe` → `packaging/pyinstaller_entry.py`) → `voxel_frontier.app.main()` 실행
2. Windows 번들은 `voxel_frontier.app`/`ursina`/`panda3d` import **이전**에 `sys.frozen` stdio 보정(`os.devnull`)과 심볼릭 링크 거부 회전 로그(`RotatingFileHandler`, `2 MB × 3`, `<runtime_root>/logs/voxel_frontier.log`)를 구성하며, `app.main()`도 `core/config.py:resolve_runtime_root()` 해석 후 동일한 로깅 경계를 적용한다.
3. `--self-check` 플래그 시 창 생성 없이 번들 import·`load_i18n("ko")`·아틀라스/오디오 생성·`SimulationEngine` 1틱·`saves/` 미생성을 검증해 `self-check OK` 로그를 남기고 종료 코드 `0` 반환(실패 시 대화상자 없이 `1`). `--no-save` 플래그(또는 `main()`/`VoxelFrontierApp.__init__()` 공통 `smoke_frames > 0` 기본값) 시 `SaveStore` 미초기화(`saves/` 미생성)
4. `.cache/voxel_atlas.png`(`ATLAS_VERSION=2`, `256×256` RGBA PNG, 메타·CRC 검증) 및 `.cache/audio/*.wav`(`SYNTH_VERSION=2`, `29` WAV: 앰비언트 `6` + SFX `23`) 자동 생성/복구
5. Ursina 8.3.0 / Panda3D 1.10.16 창(`1280×720`, `window.fps_counter.enabled = False`) 초기화, 직교 카메라(`fov=22`, 피치 `38°`, 요 `45°`) 설정, 한글 폰트(`NotoSansCJK-Regular.ttc` 등) 적용, `HudController` 확장 콜백 `6`종 연결
6. `TITLE` ↔ `WORLD_SELECT`(페이지네이션 `>5`, `Esc`/`Enter`) → `PLAYING` 진입(`_victory_shown` 보스 클리어 초기화, `initial_burst=True`, 카메라 스냅, 동적 앰비언트 시작)
7. 매 프레임 직교 마우스 레이캐스트(`compute_ortho_ray_origin`) → `F` 입력 시 `step()` 직전 예비 시설 탭(`pending_station_tab`) 확보 후 `SimulationEngine.step(dt, InputState)` 실행 → `step()` 이후 `_station_tab_from_events(events)` 결과를 우선 적용(미일치 시 `pending_station_tab` 폴백) → `entity_renderer.handle_events()` & `app._dispatch_events()`(`34`종 `EventKind` 전수 처리, 거리 감쇠 오디오, 원거리 흔들림 억제) → 동적 앰비언트 전환(`active_ambient_track()`) → `not no_save` 시 `60s` 자동 저장
8. `return_to_title()` 시 저장 시도(실패 사유는 로그만 기록, 토스트는 원문 비노출 안내), `stop_ambient()`, 입력/연출/승리 플래그 초기화, `clear_transient_state()` 선행 호출

## 2. `src/voxel_frontier/` 아키텍처 및 실측 LOC (`39` `.py` 파일 / `ko.json` 포함 `40`, `12,730` LOC)

| 패키지 | 파일 수 | 패키지 LOC | 주요 모듈 및 책임 (`파일: LOC`) |
|---|---:|---:|---|
| `(root)` | 3 | 1,207 | `__init__.py` (`3`), `__main__.py` (`6`), `app.py` (`1,198`: Ursina 루프, 34 `EventKind`, 동시 사망 우선, 공간 감쇠, `--no-save`, `--self-check`, 회전·심링크 차단 로깅, 입력/모달/시드/히트스톱 방어, Win32 `MessageBoxW` 폴백) |
| `audio` | 2 | 536 | `__init__.py` (`1`), `synth.py` (`535`: `SYNTH_VERSION=2`, 6 앰비언트 + 23 SFX = `29` WAV) |
| `core` | 5 | 570 | `__init__.py` (`1`), `config.py` (`47`), `events.py` (`64`: `EventKind` 34종), `math_utils.py` (`155`: 정수 `divmod` 분기 포함), `types.py` (`303`: `CURRENT_SCHEMA_VERSION=3`, `MAX_DAY_NUMBER=1_000_000`) |
| `data` | 2 | 668 | `__init__.py` (`1`), `catalog.py` (`667`: 21 블록/20 구조물/79 아이템/57 레시피/8 적/3 스킬/4 바이옴/8 마일스톤/`UPGRADE_COSTS`) + `i18n/ko.json` (`401`키) |
| `game` | 15 | 4,826 | `__init__.py` (`1`), `bosses.py` (`763`), `combat.py` (`67`), `crafting.py` (`170`), `day_night.py` (`181`), `defense.py` (`265`), `entities.py` (`295`), `inventory.py` (`307`), `landmarks.py` (`222`), `lifestyle.py` (`361`), `milestones.py` (`91`), `persistence.py` (`630`), `save_store.py` (`350`), `simulation.py` (`888`, 기존 `1,761`에서 `-49.6%`), `transport.py` (`235`) |
| `render` | 7 | 4,050 | `__init__.py` (`1`), `atlas.py` (`227`), `audio_player.py` (`217`), `entity_renderer.py` (`978`), `hud.py` (`1,982`), `ui_theme.py` (`114`), `world_renderer.py` (`531`) |
| `world` | 5 | 873 | `__init__.py` (`1`), `chunk.py` (`209`: 정규 ASCII `pos_str` 검증 포함), `generator.py` (`219`), `mesher.py` (`247`), `physics.py` (`197`) |
| **합계** | **39** | **12,730** | *(베이스라인 `c799600`: `32` `.py` 파일(`ko.json` 포함 `33`), `7,062` LOC)* |

## 3. 완료된 마일스톤 및 감사 이력

| 단계 | 커밋 / 범위 | 핵심 결과 | 테스트 기준 |
|---|---|---|---|
| Phase 1~4 + Turn 1 수정 | `887a4bf` | `audit_report_1.md`(`HOLD`) Critical 1 / Major 11 / Minor 6 / Conflict 2 전량 수정 | `51 passed in 90.67s` |
| Turn 2 독립 재감사 | `a153a8b` | `audit_report_2.md` **`PASS`** (Turn 1 전량 `Verified`) | `51 passed in 76.10s` |
| Minor 폴리시 | `b473db1` | `IMP-F009`(빈 슬롯 해제 무반응), `SEC-F004`(`active_hotbar`/`deltas`/`import re`) | `53 passed in 91.32s` |
| Windows 패키징 & GH Actions | `c799600` (`v0.4.0`) | `voxel_frontier.spec`, `windows-release.yml`, `sys.frozen`, 파일 로깅 | `56 passed` |
| **M1** 데이터·계약·핵심 수정 | `[Unreleased]` | `EventKind` 34종, SSoT, 구리 티어, 제단 3종, 마일스톤 8종, `bridge_plank`/`trophy` 보호, `CraftAvailability`, `get_terrain_surface_y` | `87 passed` |
| **M2** 헤드리스 모듈화·루프 | `[Unreleased]` | `simulation.py` 7개 서브모듈 분해(M2 시점 `880` LOC), 헬퍼 13종, `crop.stage`/유적 BFS/포탑 LOS/벽 HP/탈것 회수 | `107` non-E2E |
| **M3** 동적 오디오·3D FX | `[Unreleased]` | `SYNTH_VERSION=2`(`29` WAV), `ATLAS_VERSION=2`, `AudioPlayer` 채널 분리, 대기 틴트/실루엣/범위 링/FX | `13/13` 스텁 |
| **M4** 한국어 HUD/UX | `[Unreleased]` | `ko.json` `401`키, FIFO 토스트 큐, 8 제작 탭, 비율/툴팁/강화 미리보기, 페이지네이션, `백팩 모두 넣기`, 설정 | `0` 약어 충돌 |
| **M5** 앱 통합·CI·문서 | `[Unreleased]` | `app.py` 34 `EventKind`/공간 감쇠/`--no-save`/오류 비노출/`MessageBoxW`/2차 경계 방어, `pyproject.toml`, CI 스모크, 문서 10종 정합화 | `test_m5`: `24/24` |
| **E2E** 무결성·보안·스텁·티어 1~4 | `[Unreleased]` | `tests/e2e/` `11` `.py` 파일(테스트 `7`모듈 + 지원 `4`모듈, `144`개: 무결성 `8` + 계약/AST 보안 `14` + 스텁 `13` + 티어 1~4 `109`) | **`144/144 PASS`** |
| **Final (F22)** Tier 5 경계 강화 & 정합화 | `[Unreleased]` | `floor_div_mod` `divmod`, `chunk.py` 정규 ASCII 델타, `active_boss`/버프 타이머/`NaN` fail-closed, `app.py` `R1/R3/R4/R6/R7/R9`, `world_renderer.py` 예외 축소, CI `Win32Exception`, stale 픽스처 `5`건·모크 정합화, `test_tier5_hardening.py`(`9`) | **`328/328 PASS`** |
| **Turn 3 감사 보완** | `[Unreleased]` | `audit_report_3.md`(`HOLD`, `cb5faf1`): `DBG-F008`/`XPF-F003`(`--self-check` 결정론적 `.exe` 게이트), `DBG-F009`(부트스트랩 선행 stdio/로깅), `DBG-F010`(`VoxelFrontier/` ZIP & 태그-버전 일치), `SEC-F005`(Node 24 SHA 핀닝 & `RotatingFileHandler`/심링크 거부), `IMP-F010`(문서 동기화) | **`331/331 PASS`** |

## 4. Turn 3 보완 후 최종 검증 증거 (실측 명령 및 출력 요약)

1. **전체 테스트 스위트 (`331` 항목: 기존 `56` + M1~M4 `95` + M5 `24` + E2E `144` + Tier 5 `9` + Turn 3 Windows 패키징 보강 `3`)**
   - 명령: `PYTHONPATH=src pytest -v`
   - 출력: `======================= 331 passed in 175.25s (0:02:55) ========================` (종료 코드 `0`, `0 failed, 0 skipped, 0 xfailed`)
2. **바이트코드 컴파일**
   - 명령: `python3 -m compileall -q src tests packaging`
   - 출력: 종료 코드 `0` (`COMPILEALL_OK`)
3. **CI YAML, `git diff --check` 및 로컬 `--self-check` 실실행**
   - `ruby -ryaml -e '%w[.github/workflows/windows-release.yml .gitlab-ci.yml].each { |f| YAML.safe_load_file(f, permitted_classes: [], aliases: false); puts "#{f}: OK" }'` → 두 파일 모두 `OK`
   - `git diff --check` → 종료 코드 `0` (`DIFF_CHECK_OK`)
   - `env VOXEL_FRONTIER_HOME="$TMPD" PYTHONPATH=src python3 -m voxel_frontier --self-check` → 종료 코드 `0`, `self-check OK: i18n=401 wavs=29 atlas=8276 bytes frozen=False`, `saves/` 미생성 (`NO_SAVES_OK`)
4. **오프스크린 Xvfb 스모크 (`--no-save`, Final 편집 완료 후 실측 기준)**
   - 명령: `TMPD=$(mktemp -d) && xvfb-run -a env VOXEL_FRONTIER_HOME="$TMPD" PYTHONPATH=src python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --no-save --screenshot /tmp/vf_worker_smoke.png`
   - 출력: 종료 코드 `0`, `SCREENSHOT_BYTES: 996004`, `SCREENSHOT_SIZE: (1280, 720) MODE: RGBA`, `SAVES_EXISTS: False`
5. **GitHub Actions CI 검증 (커밋 `0bcc197`, 런 ID `51704816887`)**
   - `Headless Tests (Linux)`: `success` (`1m16s`)
   - `Offscreen Smoke (Linux)`: `success` (`51s`, `ci-smoke-screenshot` 업로드)
   - `Build Windows Desktop App (.exe zip)`: `success` (`1m12s`)
     - `Self-check frozen Windows executable`: `2026-12-25 01:53:54,087 [INFO] voxel_frontier: self-check OK: i18n=401 wavs=29 atlas=8221 bytes frozen=True` (`109` bytes 로그, 종료 코드 `0`, 오류/트레이스백/`saves/` 부재)
     - 아티팩트: `VoxelFrontier-v0.4.0-windows-x64.zip` (`71,439,224` bytes, `sha256sum -c` **`OK`**), 최상위 단일 폴더 `VoxelFrontier/` 확인 (`VoxelFrontier/VoxelFrontier.exe`, `CHANGELOG.md`, `LICENSE`, `README.md`, `_internal/...`)
     - Node.js 20 deprecated 경고: **`0`건** (전 액션 Node 24 40자리 SHA 핀닝 적용)

## 5. 미검증 항목 및 잔여 리스크 (정직한 공개)
- **실기기 Windows GPU / OpenAL / `malgun.ttf`**: 원격 Linux VM에는 물리 GPU·오디오 장치·Windows 환경이 없어 소프트웨어 OpenGL(`llvmpipe`) + `NullAudioManager` + `NotoSansCJK-Regular.ttc`로만 검증됨.
- **GitLab 실제 러너 미실행**: 원격 저장소는 GitHub(`origin`)이며 `.gitlab-ci.yml`은 구문·계약 테스트로만 검증됨.
- **영속성 및 보안 잔여 한계 (`SECURITY.md` §5)**: 3파일 순차 `os.replace()` OS 창, `O_NOFOLLOW`/하드링크 검사 미적용, 비보스 일반 습격자 `WorldSnapshot` v3 미저장, `world/generator.py` 직접 초대형 좌표 호출(세이브 상한 외부), `packaging/icon.ico` 미포함.
