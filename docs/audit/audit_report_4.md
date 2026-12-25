# D3D Audit Report — Voxel Frontier (`v0.5.0`, Turn 4 Re-audit & M1–M5 Full 3-Pass Audit)

- **감사 기준 문서:** `GHack/AI_AUDIT_DOC_STANDARD.md` (§3, §6–§12, §16 Re-audit Rules), `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_CODING_STANDARD.md`, `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `76e338d`, branch `main`, 범위 `cb5faf1..76e338d`)
- **이전 감사 리포트:** `docs/audit/audit_report_3.md` (commit `cb5faf1`, Turn 3 판정: `HOLD` — `DBG-F008`, `XPF-F003`, `DBG-F009`, `DBG-F010`, `SEC-F005`, `IMP-F010`)
- **감사 일시:** `2026-12-25`
- **감사 차수:** Turn `4` (`docs/audit/audit_report_4.md`, Turn 3 `Re-audit #1` + `v0.5.0` M1–M5 대규모 업그레이드 3-Pass 감사)
- **최종 판정:** **`HOLD`** *(Turn 3 지적 사항 **6/6 전량 `Verified`** 및 전체 테스트 **`331 passed`**·Windows CI `--self-check` 통과를 확인했으나, 동일 범위에 대규모 병합된 `v0.5.0` M1–M5 업그레이드(`62 files, +22,883/-2,804`)에서 실증 재현되는 `Major` 결함 **3건**(`IMP-F011`, `DBG-F011`, `DBG-F012`) 및 연계 `Cross-Pass Conflict` **1건**(`XPF-F004`)이 확인됨)*

> **감사 요약:**
> - **Turn 3 재감사 (`Re-audit #1`) — 전량 `Verified`:** `DBG-F008` + `XPF-F003`(`VoxelFrontier.exe --self-check` Windows CI 실실행 통과), `DBG-F009`(`packaging/pyinstaller_entry.py` 선행 stdio/회전 로그 초기화), `DBG-F010`(`VoxelFrontier/` 단일 루트 ZIP + 태그-`pyproject.toml` 버전 교차검증), `SEC-F005`(GitHub Actions 11/11 40자리 SHA 핀닝·Node 24 전환 및 로그 심볼릭 링크 거부·`RotatingFileHandler`), `IMP-F010`(Turn 3 문서 동기화) 모두 해소 확인.
> - **자동 검증 및 실제 `v0.5.0` 릴리스 산출물 실사:**
>   - 로컬 전체 테스트: **`331 passed in 119.97s`** (exit `0`), `python3 -m compileall -q src tests packaging` exit `0`, YAML 파싱 PASS, AST 보안/엔진 격리 스캔 위반 **`0`건**, `EventKind` `34/34` 발행·처리 일치, `ko.json` `401`키 누락/고아 `0`건.
>   - GitHub Actions `v0.5.0` 태그 실행(`51718255962`, `completed/success`): Linux `331 passed`, `VoxelFrontier.exe --self-check` 성공(`self-check OK: i18n=401 wavs=29 atlas=8221 bytes frozen=True`), Node.js 20 deprecation 경고 `0`건, 배포 ZIP `VoxelFrontier-v0.5.0-windows-x64.zip` (`500`항목, `SHA256 OK`, 최상위 `VoxelFrontier/` 단일 폴더 확인).
> - **신규 `v0.5.0` M1–M5 게이트 차단 사유 (`HOLD`):**
>   1. **`IMP-F011` (`Major`) + `XPF-F004` (`Major`):** 배치된 탈것 회수(`reclaim_vehicle`)가 `README.md`/`spec.md`/`CHANGELOG.md`에 완료 기능으로 기재되었으나, `VoxelFrontierApp.reclaim_vehicle()` 호출처가 `src/` 전체에 `0`건(입력 키·HUD 버튼·채굴/상호작용 어디에도 미연결)으로 실게임에서 도달 불가.
>   2. **`DBG-F011` (`Major`):** `lifestyle.py:is_crop_hydrated()`가 `sim.world.is_water()`(`ensure_chunk()` 강제 로드)를 호출해, 원거리 작물이 존재할 때 매 틱(`update_crops`)과 매 렌더 프레임(`world_renderer._sync_crops`)마다 언로드된 청크를 무한 재생성·언로드 스래싱함(실증 재현 확인).
>   3. **`DBG-F012` (`Major`):** `simulation.py:step()`에서 `interact_nearest()`가 같은 틱에 `GameMode`를 모달(`INVENTORY`/`STORAGE`/`WAYPOINT`)로 전환한 뒤 치명 피해를 받으면 `self.mode == GameMode.PLAYING` 조건이 `False`가 되어 사망 판정이 우회되고, 모달 종료 후 다음 틱 생존 회복으로 0 HP에서 부활함(실증 재현 확인).
> - 이 외 **`Minor` 5건**(`IMP-F012`, `IMP-F013`, `DBG-F013`, `DBG-F014`, `SEC-F006`)을 함께 기록합니다.

---

## 1. Audit Scope

### 1.1 감사 대상 및 변경 범위 (`cb5faf1..76e338d`)
- **프로젝트 경로:** `/home/antigravity/Yupkidangju/voxel_frontier`
- **프로젝트 유형:** Python 데스크톱 2.5D/3D 복셀 액션 RPG 게임 (`Game` + `Desktop` + Windows PyInstaller/GitHub Actions 릴리스)
- **대상 커밋 (3건, `62 files changed, +22,883 / -2,804`):**
  - `0bcc197`: `fix: resolve Turn 3 audit findings (DBG-F008~F010, XPF-F003, SEC-F005, IMP-F010) and include M1-M5 upgrade`
  - `a7c171c`: `docs: record Turn 3 CI run 51704816887 verification results [skip ci]`
  - `76e338d`: `chore(release): bump version to v0.5.0`
- **주요 신규/변경 아티팩트:**
  - **신규 거버넌스 문서 (2개):** `SECURITY.md`, `LESSONS_LEARNED.md`
  - **갱신 문서 (8개):** `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`, `IMPLEMENTATION_SUMMARY.md`, `CHANGELOG.md`, `README.md`
  - **신규 게임 서브모듈 (7개):** `game/bosses.py`, `game/defense.py`, `game/landmarks.py`, `game/lifestyle.py`, `game/milestones.py`, `game/persistence.py`, `game/transport.py` (`simulation.py` 분해 리팩터링)
  - **수정 코어/렌더/오디오/패키징/CI:** `app.py`, `packaging/pyinstaller_entry.py`, `.github/workflows/windows-release.yml`, `.gitlab-ci.yml`, `pyproject.toml`, `src/voxel_frontier/__init__.py`, `audio/synth.py`, `core/{events,math_utils,types}.py`, `data/{catalog.py,i18n/ko.json}`, `game/{combat,crafting,day_night,entities,inventory,save_store,simulation}.py`, `render/{atlas,audio_player,entity_renderer,hud,ui_theme,world_renderer}.py`, `world/chunk.py`
  - **신규/확장 테스트 (17개 파일 추가, 총 29개 파일 / 331개 테스트):** `tests/e2e/*`, `tests/test_m1~m5*.py`, `tests/test_tier5_hardening.py`, `tests/test_windows_packaging.py`

### 1.2 감사 중 실행한 명령 및 검증 결과
| 실행 명령 | 결과 | 확인 내용 |
|---|---|---|
| `git pull --ff-only origin main` & `git log --stat cb5faf1..76e338d` | **완료** (`76e338d`) | 3개 커밋, 62개 변경 파일 인벤토리 확보 |
| `PIL_DIR=$(python3 -c 'import PIL, pathlib; print(pathlib.Path(PIL.__file__).resolve().parents[1])') && PYTHONPATH="src:${PIL_DIR}" pytest -q --tb=short` | **PASS** (`331 passed in 119.97s`) | 전체 단위·통합·E2E·하드닝·패키징 테스트 331건 전량 통과 *(참고: 감사 VM의 `/opt/pipx/bin/pytest` 격리 venv에 `PIL`이 없어 시스템 `PIL` 경로 주입)* |
| `python3 -m compileall -q src tests packaging` | **PASS** (exit `0`) | 전 소스·테스트·패키징 스크립트 구문 검증 |
| `ruby -ryaml` (`.github/workflows/windows-release.yml`, `.gitlab-ci.yml`) | **PASS** (exit `0`) | 두 CI 워크플로 YAML 구문 및 잡 구조 정상 |
| `gh run view 51718255962 --log` (`v0.5.0` 태그 푸시) | **완료** (`success`) | `Headless Tests` `331 passed`, `Build Windows` `VoxelFrontier.exe --self-check` 성공(`i18n=401 wavs=29 atlas=8221 bytes frozen=True`), Node.js 20 경고 `0`건 |
| `gh release download v0.5.0` + `sha256sum -c` + `unzip -Z1` (`/tmp/vf_audit_v050` 검사 후 삭제) | **완료** (`SHA256 OK`) | `VoxelFrontier-v0.5.0-windows-x64.zip` (`500`항목), 최상위 단일 `VoxelFrontier/` 루트 폴더 확인 |
| 3-Pass 정적 AST/교차검증 및 인메모리 재현 프로브 | **완료** | 보안 AST 위반 `0`, 엔진 격리 위반 `0`, `EventKind` `34/34`·`ko.json` `401`키·WAV `29`종·`39`모듈 `12,730 LOC` 일치; `REPRO1_CROP_THRASH` 및 `REPRO2_DEATH_BYPASS` 실증 재현, `reclaim_vehicle` 호출처 `0`건 확인 |

---

## 2. Excluded Scope

| 제외 대상 | 제외 사유 | 비고 |
|---|---|---|
| `.git/`, `.pytest_cache/` | VCS 메타데이터 및 테스트 런타임 캐시 | 감사 대상 제품 코드 아님 |
| 감사 VM 로컬 `xvfb-run` 오프스크린 스모크 직접 실행 | 본 감사 VM에 `ursina`/`panda3d` 미설치 | 동일 커밋 `76e338d`의 GitHub Actions `Offscreen Smoke (Linux)`(Run `51718255962`, `ci_smoke.png` 생성, exit `0`) 실증 로그로 대체 검증 |
| 감사 VM 로컬 Windows `pyinstaller` 빌드 및 `.exe` GUI 실행 | 본 감사 VM은 Linux 환경 | 동일 커밋 `76e338d`의 GitHub Actions `windows-latest` Run `51718255962` (`VoxelFrontier.exe --self-check` 통과) 및 배포 ZIP 실사로 대체 검증 |
| 실기기 Windows GPU / OpenAL 오디오 / 한글 폰트(`malgun.ttf`) 수동 플레이 | 원격 Linux VM 및 CI 러너 환경 한계 (`SECURITY.md:84`) | 사용자 실기기 Windows 최종 확인 대상 |

---

## 3. Pass 1: Implementation Compliance Findings (`Re-audit #1` + 신규)

### 3.1 Turn 3 Finding 재감사 결과

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `IMP-F010` (`Re-audit #1`) | **`Verified`** | `CHANGELOG.md`, `spec.md`, `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`, `audit_roadmap.md`, `README.md`, `BUILD_GUIDE.md` | Turn 3에서 지적한 5개 문서의 `b473db1`/`c799600`/Windows PyInstaller·`sys.frozen`·로그 정책·`ADR-010`·테스트 수 누락이 모두 보강됨 | 후속 `v0.5.0` 범프(`76e338d`) 및 M1–M5 백필에서 발생한 신규 문서 드리프트는 `IMP-F012`로 분리 |

### 3.2 Turn 4 신규 Finding (Pass 1)

#### [IMP-F011] 배치된 탈것 회수(`reclaim_vehicle`)가 플레이어 입력·HUD에 미연결되어 실게임에서 사용 불가

- **Pass:** Implementation
- **Pattern:** `IMP-001` (Unwired Feature) / `IMP-002`
- **Area:** 탈것 회수 통합 (`src/voxel_frontier/app.py`, `src/voxel_frontier/game/simulation.py`, `src/voxel_frontier/render/hud.py`, `spec.md`, `README.md`, `CHANGELOG.md`)
- **Severity:** `Major`
- **Status:** `Needs Fix` *(Gate 차단 사유 — `XPF-F004` 연계)*
- **Summary:** `transport.reclaim_vehicle()`, `SimulationEngine.reclaim_vehicle()`, `VoxelFrontierApp.reclaim_vehicle()`, `EventKind.VEHICLE_RECLAIMED` 이벤트 핸들러가 구현되었고 문서들은 이를 완료된 결함 수정으로 명시하지만, 실제 플레이어가 게임 내에서 `reclaim_vehicle()`을 호출할 수 있는 키 입력, HUD 버튼, 상호작용 또는 채굴 트리거가 전혀 연결되어 있지 않습니다.
- **Evidence:**
  - `rg -n "reclaim_vehicle" src/` 결과: 정의/래퍼 3건(`game/transport.py:104`, `game/simulation.py:478-479`, `app.py:323-326`)뿐이며 `VoxelFrontierApp.reclaim_vehicle()` 호출처는 **`0`건**.
  - `app.py:191-215` (`HudController` 콜백), `app.py:632-717` (`_on_input`), `game/simulation.py:500-593` (`interact_nearest` — `F`는 탑승/하차만 수행), `game/simulation.py:793-854` (`_mine_block` — 탈것 대상 미포함) 어디에서도 호출되지 않음.
  - 문서 계약: `README.md:20` ("배치된 탈것 회수 가능"), `CHANGELOG.md:55` ("배치된 탈것(`minecart`/`rowboat`) 회수 불가 결함을 수정했습니다"), `spec.md:254,315,433`, `designs.md:158,195`.
  - `tests/test_m5_app_integration.py:343-348`는 `app.reclaim_vehicle("v1")` 메서드를 직접 호출해 입력 미연결을 가림.
- **Expected:** 문서와 `CHANGELOG.md`가 완료 기능으로 안내한 대로, 플레이어가 게임 플레이 중(예: 근접 비탑승 탈것 대상 단축키 또는 상호작용/우클릭/채굴 분기 + 프롬프트 안내) 배치된 `minecart`/`rowboat`를 실제로 회수할 수 있어야 합니다.
- **Actual:** 실제 게임 실행 중에는 어떤 키나 UI를 눌러도 탈것을 회수할 수 없으며 `EventKind.VEHICLE_RECLAIMED`도 발생할 수 없습니다.
- **Impact:** `CHANGELOG.md:55`가 수정 완료로 공표한 사용자 대면 결함이 실게임에서 그대로 남아 있습니다.
- **Suggested Fix:** 근접 비탑승 탈것 회수 입력 경로(예: `X` 키 또는 `Shift+F` 또는 비탑승 탈것 좌클릭 채굴/회수 + 근접 프롬프트 안내)를 `app.py`/`simulation.py`에 연결하고, `spec.md` §9.2·`README.md`·`ko.json` 키 안내를 갱신한 뒤 입력 이벤트 기반 통합 회귀 테스트를 추가하세요.
- **Re-audit Method:** `src/`에서 `reclaim_vehicle` 실제 입력/UI 호출 경로 확인 및 `InputState` / `_on_input` 경유 탈것 회수 통합 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** Pass 1(`IMP-F011`)과 Pass 2(입력/아키텍처 검토)에서 독립적으로 동시 발견되어 `XPF-F004`로 연계함.

---

#### [IMP-F012] `v0.5.0` 릴리스 범프(`76e338d`) 미완료 및 문서 간 버전·테스트 수·워크플로 명칭 모순

- **Pass:** Implementation
- **Pattern:** `IMP-004` (Documentation Drift) / `DOC-BACKFILL-001`
- **Area:** 거버넌스 문서 전반 (`designs.md`, `SECURITY.md`, `LESSONS_LEARNED.md`, `CHANGELOG.md`, `DESIGN_DECISIONS.md`, `spec.md`, `README.md`, `BUILD_GUIDE.md`, `IMPLEMENTATION_SUMMARY.md`, `audit_roadmap.md`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** 커밋 `76e338d`이 일부 문서 헤더만 `0.5.0`으로 갱신하면서 `designs.md`, `SECURITY.md`, `LESSONS_LEARNED.md`는 `0.4.0`으로 남았고, `CHANGELOG.md` `[0.5.0]` 및 `DESIGN_DECISIONS.md` `ADR-011` 내부에 이전 상태(`version = "0.4.0" 유지`, `328 passed`, `1,117 LOC`, `vf-exe-smoke`)와 모순되는 서술이 혼재하며 `spec.md` §8에 `tests/test_tier5_hardening.py`가 누락되었습니다.
- **Evidence:**
  - 미범프 헤더: `designs.md:3`, `SECURITY.md:3`, `LESSONS_LEARNED.md:3` 모두 `문서 버전: 0.4.0 ([Unreleased] ...)`.
  - `CHANGELOG.md` `[0.5.0]` 내부 모순: `L25` (`app.py 1,117 LOC` vs 실제 `1,198 LOC`), `L52` (`version = "0.4.0" 유지` vs 실제 `0.5.0`), `L93` (`328 passed`, `compileall -q src tests` vs 실제 `331 passed`, `src tests packaging`), `L96` (`vf-exe-smoke` 60초 스모크 vs 실제 `L15` 및 `windows-release.yml:161`의 `vf-exe-selfcheck` `--self-check`), `L98` (`version=0.4.0`), `L101` (`12,649 LOC/328 passed` vs `IMPLEMENTATION_SUMMARY.md:15,49`의 `12,730 LOC/331 passed`).
  - `DESIGN_DECISIONS.md:76,84`: `ADR-011`이 `([Unreleased])` 및 `"패키지 버전은 0.4.0을 유지한 채 변경분을 [Unreleased]에 기록한다"`로 명시해 `0.5.0` 릴리스와 정면 충돌.
  - `spec.md:177-196` (§8 디렉터리 트리): `tests/test_tier5_hardening.py` 누락; `spec.md:51-59,418,437`에 `[Unreleased]` 잔존; `spec.md:450`·`BUILD_GUIDE.md:61` `compileall` 명령에 `packaging` 누락.
  - `README.md:24,79,80` (`[Unreleased]` 표기, `CHANGELOG.md` 요약에 `[0.5.0]` 누락), `BUILD_GUIDE.md:84` (`git tag v0.4.0` 잔존), `IMPLEMENTATION_SUMMARY.md:36-43` (`[Unreleased]` 표기), `audit_roadmap.md:35` (`[Unreleased]` 표기).
- **Expected:** `v0.5.0` 기준 모든 문서 헤더, `CHANGELOG.md` 실측 수치, `ADR-011` 버전 정책, `spec.md` §8 파일 목록이 현재 코드(`0.5.0`, `331+` 테스트, `vf-exe-selfcheck`)와 일관되어야 합니다.
- **Actual:** 동일 문서(`CHANGELOG.md`) 안에서조차 `0.4.0`/`0.5.0`, `328`/`331`, `vf-exe-smoke`/`vf-exe-selfcheck`가 서로 충돌합니다.
- **Impact:** 릴리스 사용자 및 후속 에이전트가 버전 정책·실제 테스트 수·CI 검증 방식을 오인할 수 있습니다.
- **Suggested Fix:** 위 문서들의 `0.4.0`/`[Unreleased]`/`328 passed`/`vf-exe-smoke`/`1,117 LOC` 잔여 표기를 최신 실측 상태로 일괄 정리하고 `spec.md` §8에 `tests/test_tier5_hardening.py`를 추가하세요.
- **Re-audit Method:** 전 문서에서 `0.4.0`/`[Unreleased]`/`328 passed`/`vf-exe-smoke` 교차 검색 및 `spec.md` §8과 실제 `tests/` 목록 대조.
- **Owner:** Coder
- **Notes:** Turn 4 수정 완료 후 최종 테스트 수·LOC 기준으로 한 번에 동기화 권장.

---

#### [IMP-F013] `render/hud.py` 외 모듈에 하드코딩 한국어 UI/토스트/프롬프트 문자열 잔존

- **Pass:** Implementation
- **Pattern:** `IMP-002` (Partial i18n Externalization)
- **Area:** 다국어 외부화 (`src/voxel_frontier/app.py`, `src/voxel_frontier/game/simulation.py`, `src/voxel_frontier/game/bosses.py`, `src/voxel_frontier/game/lifestyle.py`, `src/voxel_frontier/render/entity_renderer.py`, `data/i18n/ko.json`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** `spec.md:20`이 `data/i18n/ko.json` 분리를 통한 다국어 확장성을 규정하고 있으나, `tests/e2e/test_content_integrity.py:394-399`가 `render/hud.py`만 검사함에 따라 `app.py`·`simulation.py`·`bosses.py`·`lifestyle.py`·`entity_renderer.py`에 다수의 하드코딩 한국어 UI 문자열이 남아 있습니다.
- **Evidence:**
  - `src/voxel_frontier/app.py:42-45` (`_SAVE_FAILURE_TOAST`, `_INVALID_SEED_TOAST`, `_STORAGE_FALLBACK_TOAST`, `_ACTION_FALLBACK_TOAST`), `306,308,313` (`res.reason == "백팩에 보관할 아이템이 없습니다."` 리터럴 비교 — 이미 `ko.json:338`에 `toast.backpack_empty` 키가 존재함에도 미사용), `331,431,490,591,1011,1014,1029-1030`.
  - `src/voxel_frontier/game/simulation.py:370,376` (`"입질! 회수"`, `"낚시 회수"`, `"묘비"`), `475` (`"백팩에 보관할 아이템이 없습니다."`), `579,584,591`.
  - `src/voxel_frontier/game/bosses.py:350`, `src/voxel_frontier/game/lifestyle.py:152`, `src/voxel_frontier/render/entity_renderer.py:418,434` (`"전투 불능"`, `"목표 달성"`).
- **Expected:** 치명적 부트스트랩 오류 폴백(`ko.json` 로드 실패 대비)을 제외한 일반 게임플레이 토스트·상호작용 프롬프트·플로팅 텍스트는 모두 `ko.json` 키(`tr(...)`)를 사용해야 합니다.
- **Actual:** `app.py` 및 게임 로직/렌더러의 신규 M1–M5 토스트·프롬프트 다수가 한국어 리터럴로 직접 작성되어 있습니다.
- **Impact:** 향후 영어 등 다국어 테이블 추가 시 부분 미번역이 발생하고, `app.py:313`처럼 한국어 문구 문자열 비교에 의존하는 취약한 분기가 남습니다.
- **Suggested Fix:** 해당 사용자 대면 문자열을 `data/i18n/ko.json` 키로 외부화하고 `simulation.py:475`/`app.py:313`은 `toast.backpack_empty` 키 기준으로 통일하세요.
- **Re-audit Method:** 해당 라인들의 `tr(...)` 전환 및 `test_content_integrity.py` 통과 확인.
- **Owner:** Coder
- **Notes:** `app.py:1136-1137`, `pyinstaller_entry.py:105-107`의 Win32 치명 오류 폴백 문자열은 `ko.json` 로드 실패 시에도 표시되어야 하므로 예외로 허용 가능.

---

## 4. Pass 2: Debug / Engineering Quality Findings (`Re-audit #1` + 신규)

### 4.1 Turn 3 Finding 재감사 결과

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `DBG-F008` (`Re-audit #1`) | **`Verified`** | `src/voxel_frontier/app.py`, `.github/workflows/windows-release.yml`, `tests/test_windows_packaging.py` | `app.py:1087-1124` `--self-check` 구현(필수 모듈 import, `ko.json`, `voxel_atlas.png`, 29 WAV, `SimulationEngine` 1틱, `saves/` 비생성 검증); `windows-release.yml:157-209`가 `Compress-Archive` 전에 `VoxelFrontier.exe --self-check` 실실행; Run `51718255962` 성공 로그(`self-check OK: i18n=401 wavs=29 atlas=8221 bytes frozen=True`) 확인 | 기존 `saves/` 존재 시 오탐 실패는 `DBG-F014`로 분리; OpenGL GPU 창은 `windows-latest` 한계로 Accepted Risk 유지 |
| `DBG-F009` (`Re-audit #1`) | **`Verified`** | `packaging/pyinstaller_entry.py`, `src/voxel_frontier/app.py`, `tests/test_windows_packaging.py` | `pyinstaller_entry.py:114-126`이 `from voxel_frontier.app import main` 전에 `_ensure_frozen_stdio()`와 `_configure_bootstrap_logging()`을 먼저 실행하고 import 예외를 `voxel_frontier.log`에 기록; 단위 테스트 PASS | 부트스트랩→`app.py` 핸들러 중복 및 `--smoke-frames=N` 감지 엣지케이스는 `DBG-F014`로 분리 |
| `DBG-F010` (`Re-audit #1`) | **`Verified`** | `.github/workflows/windows-release.yml`, `tests/test_windows_packaging.py` | `windows-release.yml:126-130` 태그-`pyproject.toml` 불일치 시 즉시 실패; `L220-230` `Compress-Archive -Path "dist/VoxelFrontier"` + `ZipFile.OpenRead` 구조 검증; `v0.5.0` ZIP 실사 결과 최상위 `VoxelFrontier/` 단일 루트 확인 | `.gitlab-ci.yml` 패리티 격차는 `DBG-F014`로 분리 |

### 4.2 Turn 4 신규 Finding (Pass 2)

#### [DBG-F011] 원거리 작물이 매 틱·매 렌더 프레임마다 언로드된 청크를 무한 재생성·언로드 스래싱함

- **Pass:** Debug
- **Pattern:** `DBG-001` (Performance / Streaming Thrashing Bug)
- **Area:** 작물 수분 검사 및 청크 스트리밍 (`src/voxel_frontier/game/lifestyle.py`, `src/voxel_frontier/render/world_renderer.py`, `src/voxel_frontier/game/simulation.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix` *(Gate 차단 사유)*
- **Summary:** `lifestyle.py:is_crop_hydrated()`가 `9×9×3=243`칸 이웃을 `sim.world.is_water()`(`WorldMap.get_block()` → `ensure_chunk()`)로 조회하기 때문에, 플레이어가 작물에서 `UNLOAD_RADIUS` 이상 멀어지거나 웨이포인트로 이동하면 매 틱 `update_loaded_chunks()`가 언로드한 원거리 청크를 4줄 뒤 `update_crops()`가 즉시 재생성합니다. 또한 `world_renderer.py:_sync_crops()`는 완숙 작물(`growth >= 100.0`)을 포함한 모든 작물에 대해 **매 프레임** `is_crop_hydrated()`를 호출해 렌더 단계에서도 언로드 청크를 강제 재생성합니다.
- **Evidence:**
  - `src/voxel_frontier/game/lifestyle.py:256-263`:
    ```python
    def is_crop_hydrated(sim: SimulationEngine, x: int, y: int, z: int) -> bool:
        for dz in range(-4, 5):
            for dx in range(-4, 5):
                for dy in (-1, 0, -2):
                    if sim.world.is_water(x + dx, y + dy, z + dz):
                        return True
        return False
    ```
  - `src/voxel_frontier/world/chunk.py:132-142,182-183`: `is_water()` → `get_block()` → `ensure_chunk(cx, cz)` (지형 전체 생성).
  - `src/voxel_frontier/game/simulation.py:659,663`: `L659` `update_loaded_chunks()` 언로드 직후 `L663` `lifestyle.update_crops()` 호출.
  - `src/voxel_frontier/render/world_renderer.py:283-284`: `_sync_crops()`가 매 프레임 모든 `crops.items()`에 대해 `is_crop_hydrated()` 호출.
  - **감사 실증 재현:** `(0, sy, 0)`에 작물 배치 후 플레이어를 `(200.5, y, 200.5)`로 이동 → `sim.step(0.05, InputState())` 실행 결과:
    `REPRO1_CROP_THRASH: unloaded_before=True, reloaded_after=True`.
- **Expected:** 이미 언로드된 원거리 청크의 작물 수분 검사는 새 청크를 강제 생성하지 않고(`get_block_if_loaded()` 사용 등) 캐시된/안전한 경로로 처리되어야 하며, 완숙 작물이나 원거리 작물 때문에 매 프레임 청크 생성/파괴가 반복되어서는 안 됩니다.
- **Actual:** 농사를 지은 뒤 거점을 벗어나 탐험·웨이포인트 텔레포트를 하면 매 프레임 원거리 청크가 언로드→재생성→메시 파괴/빌드를 무한 반복하여 심각한 프레임 드랍과 CPU 스파이크를 유발합니다.
- **Impact:** 농사 시스템 사용 이후 원거리 탐험/보스전/웨이포인트 이동 시 게임 성능이 급격히 저하됩니다.
- **Suggested Fix:**
  1. `lifestyle.py:is_crop_hydrated()`에서 `sim.world.get_block_if_loaded(x + dx, y + dy, z + dz) == BlockId.WATER`를 사용하세요(`landmarks.py:158,170,181`과 동일한 안전 패턴).
  2. `world_renderer.py:_sync_crops()`는 로드된 청크 범위 내 작물만 수분 상태를 재평가하거나 작물/지형 변경 시에만 갱신하도록 최적화하세요.
- **Re-audit Method:** 원거리 작물 배치 + 플레이어 `(200, y, 200)` 이동 후 `sim.step()` 및 `is_crop_hydrated()` 호출 시 `(0, 0) not in sim.world.chunks`가 유지되는 회귀 테스트 추가 및 PASS 확인.
- **Owner:** Coder
- **Notes:** `find_nearby_water()`(`lifestyle.py:278-293`)도 플레이어 주변이지만 안전을 위해 `get_block_if_loaded()` 사용 검토 권장.

---

#### [DBG-F012] 치명 피해와 같은 틱의 `interact_nearest()` 모달 전환 시 플레이어 사망 판정 우회 및 0 HP 생존/회복 버그

- **Pass:** Debug
- **Pattern:** `DBG-002` (State Machine Ordering / Invariant Violation)
- **Area:** 시뮬레이션 틱 상태 전이 (`src/voxel_frontier/game/simulation.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix` *(Gate 차단 사유)*
- **Summary:** `SimulationEngine.step()`에서 `interact_nearest()`(`L650`)가 작업대/상자/웨이포인트 상호작용으로 `self.mode`를 `INVENTORY`/`STORAGE`/`WAYPOINT`로 변경한 뒤에도, 같은 틱의 `L651-671` 전투·몬스터 AI·투사체가 그대로 실행되어 플레이어 HP가 `0.0`이 될 수 있습니다. 이때 `L672`가 `if p.hp <= 0.0 and self.mode == GameMode.PLAYING:`만 검사하므로 사망 처리가 완전히 누락되며, 모달을 닫고 `PLAYING`으로 돌아오면 다음 틱 `L648` `update_survival()`이 `0.0 HP` 플레이어를 회복시켜 사망을 영구 우회할 수 있습니다.
- **Evidence:**
  - `src/voxel_frontier/game/simulation.py:648-674`:
    - `L648`: `lifestyle.update_survival(self, dt, events)` (모닥불/포만감 회복 실행)
    - `L649-650`: `if inp.interact_pressed: events.extend(self.interact_nearest()[1])` (`self.mode`를 `INVENTORY`/`STORAGE`/`WAYPOINT`로 전환 가능)
    - `L668-669`: `bosses.update_monsters(...)`, `bosses.update_projectiles(...)` (`p.hp`를 `0.0`으로 감소)
    - `L672-673`: `if p.hp <= 0.0 and self.mode == GameMode.PLAYING: self._handle_player_death(events)`
  - **감사 실증 재현:** `hp=1.0`, 작업대·모닥불·적 투사체(`damage=50.0`) 조건에서 `InputState(interact_pressed=True)` 실행 후 모달 복귀:
    `REPRO2_DEATH_BYPASS: tick1=(mode=inventory, hp=0.0, dead=False), tick2=(mode=playing, hp=0.1100, dead=False)`.
- **Expected:** (1) `interact_nearest()`로 `PLAYING`을 벗어난 경우 같은 틱의 후속 전투/월드 갱신을 중단하거나, (2) 틱 종료 시 `p.hp <= 0.0 and self.mode != GameMode.DEAD`이면 모달 상태와 무관하게 즉시 `_handle_player_death()`로 전이해야 하며, `update_survival()`은 `p.hp > 0.0`일 때만 회복해야 합니다.
- **Actual:** `0.0 HP` 상태로 모달이 열리고 사망 이벤트·묘비 드랍이 발생하지 않으며, 모달을 닫으면 `0.11 HP`로 살아남습니다.
- **Impact:** 야간 습격이나 거점 전투 중 작업대·상자·웨이포인트 근처에서 `F`를 누르면 사망 페널티를 우회하거나 `0 HP` 좀비 상태에 진입하는 핵심 게임플레이 상태 머신 불변식 위반입니다.
- **Suggested Fix:**
  1. `simulation.py:672`를 `if p.hp <= 0.0 and self.mode != GameMode.DEAD:`로 변경하세요.
  2. `simulation.py:650` 직후 `if self.mode != GameMode.PLAYING: return events`로 모달 진입 틱의 잔여 전투/투사체 처리를 중단하세요.
  3. 방어적 불변식으로 `lifestyle.py:update_survival()`의 HP 회복 조건에 `p.hp > 0.0` 가드를 추가하세요.
- **Re-audit Method:** 위 재현 시나리오(치명 피해 + 같은 틱 `interact_pressed=True`) 회귀 테스트 추가 및 `tick1`에서 `mode == GameMode.DEAD` 또는 모달 진입 시 피격 무효(HP 보존) 검증 PASS 확인.
- **Owner:** Coder
- **Notes:** 3줄 수준의 수정으로 상태 머신 불변식을 완전히 잠글 수 있습니다.

---

#### [DBG-F013] 원거리 사망 후 `respawn_player()`가 부활 지점 청크를 선로드하지 않아 `world_renderer.sync(..., initial_burst=True)`가 무력화됨

- **Pass:** Debug
- **Pattern:** `DBG-001` (Chunk Streaming Sync)
- **Area:** 부활 시 청크 스트리밍 (`src/voxel_frontier/game/simulation.py`, `src/voxel_frontier/app.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** `teleport_to_waypoint()`(`game/transport.py:228-231`)는 이동 직후 `sim.world.update_loaded_chunks()`와 `_populate_chunk_landmarks()`를 호출해 `app.py`의 `initial_burst=True`가 즉시 새 지형을 렌더링하도록 보장하지만, `SimulationEngine.respawn_player()`(`simulation.py:487-495`)는 `p.pos`만 옮기고 청크를 갱신하지 않습니다.
- **Evidence:**
  - `src/voxel_frontier/game/simulation.py:487-495`: `p.pos = p.respawn_anchor.copy()`만 수행하고 `self.world.update_loaded_chunks(...)` 미호출.
  - `src/voxel_frontier/app.py:493`: `self.world_renderer.sync(self.sim, initial_burst=True)` 호출 시점에 `sim.world.chunks`에 사망 지점 청크만 존재.
  - 대조: `src/voxel_frontier/game/transport.py:230-231`에서는 정상 호출 중.
- **Expected:** 부활 직후 `respawn_anchor` 주변 청크가 즉시 로드되어 `initial_burst=True`가 첫 프레임부터 부활 지점 지형을 렌더링해야 합니다.
- **Actual:** 원거리에서 사망 후 부활하면 첫 프레임 지형이 비어 있다가 이후 프레임당 2청크씩 느리게 팝인됩니다.
- **Impact:** 원거리 사망→모닥불/스폰 부활 시 시각적 빈 공간(공중 부유) 팝인 현상 발생.
- **Suggested Fix:** `SimulationEngine.respawn_player()`에서 `p.pos = p.respawn_anchor.copy()` 직후 `added, _ = self.world.update_loaded_chunks(p.pos.x, p.pos.z, load_radius=LOAD_RADIUS)` 및 `if added: self._populate_chunk_landmarks(added, [])`를 호출하세요.
- **Re-audit Method:** 원거리 사망→부활 시 부활 지점 청크가 `sim.world.chunks`에 즉시 포함되는 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** `SimulationEngine.__init__()`(`simulation.py:131,155-164`)에서 원거리 스냅샷 로드 시 `(0, 0)` 49청크를 선생성했다가 즉시 언로드하는 비효율도 함께 정리하면(`Info`) 초기 로딩이 빨라집니다.

---

#### [DBG-F014] `--self-check` 기존 `saves/` 오탐 실패, 부트스트랩 로깅 중복·`--smoke-frames=N` 감지 누락 및 `.gitlab-ci.yml` 패리티 격차

- **Pass:** Debug
- **Pattern:** `DBG-001` / `BUILD-001`
- **Area:** CLI 자가진단·부트스트랩·보조 CI (`src/voxel_frontier/app.py`, `packaging/pyinstaller_entry.py`, `.gitlab-ci.yml`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** 세 가지 경미한 패키징/CI 경계 결함이 확인되었습니다:
  1. `app.py:1114-1115`: `_run_self_check()`가 실행 전 `saves/` 존재 여부를 기록하지 않고 `(project_root / "saves").exists()`이면 무조건 `RuntimeError`를 발생시켜, 이미 세이브가 존재하는 일반 사용자/개발자 디렉터리에서 `--self-check`를 실행하면 오탐 실패합니다.
  2. `packaging/pyinstaller_entry.py:115-126` & `app.py:1145-1150`: frozen `console=False` 환경에서 `pyinstaller_entry.py:117`이 `sys.stderr`를 `os.devnull`로 대체한 뒤 `app.py:main()`이 `has_stderr = sys.stderr is not None`을 `True`로 판별해 불필요한 `StreamHandler(devnull)`을 중복 부착하며, `pyinstaller_entry.py:121`은 `--smoke-frames=12`(`=` 구문)를 비대화형으로 인식하지 못합니다.
  3. `.gitlab-ci.yml:23,60-73`: `compileall`에 `packaging`이 누락되었고 `release_tag` 잡에 태그-`pyproject.toml` 버전 일치 검사가 누락되어 GitHub Actions(`windows-release.yml`)와 불일치합니다.
- **Evidence:** `app.py:1114-1115,1145-1150`; `packaging/pyinstaller_entry.py:115-126`; `.gitlab-ci.yml:23,60-73`.
- **Expected:** `--self-check`는 기존 `saves/` 유무와 무관하게 새로 생성되지 않았음을 검증해야 하며, 부트스트랩은 `=` 형태 플래그를 인식하고 중복 `devnull` 스트림 핸들러를 피해야 하며, `.gitlab-ci.yml`도 동일한 컴파일/태그 검증 기준을 유지해야 합니다.
- **Actual:** 위 3가지 경계 상황에서 불필요한 실패 또는 패리티 불일치가 발생합니다.
- **Impact:** CI 임시 디렉터리에서는 통과하나, 로컬 진단 실행(`--self-check`, `--smoke-frames=12`) 및 GitLab 미러 릴리스 시 오탐/누락 가능.
- **Suggested Fix:**
  1. `_run_self_check()` 시작 시 `had_saves = (project_root / "saves").exists()`를 기록해 `not had_saves and (project_root / "saves").exists()`일 때만 실패시키세요.
  2. `pyinstaller_entry.py:121`에서 `any(a == "--smoke-frames" or a.startswith("--smoke-frames=") or a == "--self-check" for a in args)`를 사용하고, `devnull` 대체 시 `app.py:main()`에 스트림 비활성 상태를 전달하거나 `getattr(sys.stderr, "name", "") != os.devnull`을 확인하세요.
  3. `.gitlab-ci.yml`에 `compileall -q src tests packaging` 및 태그-`pyproject.toml` 버전 비교를 추가하세요.
- **Re-audit Method:** 기존 `saves/` 존재 디렉터리에서의 `--self-check` 성공 테스트, `--smoke-frames=12` 비대화형 테스트, `.gitlab-ci.yml` 대조.
- **Owner:** Coder
- **Notes:** 없음.

---

## 5. Pass 3: Security Findings (`Re-audit #1` + 신규)

### 5.1 Turn 3 Finding 재감사 결과

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `SEC-F005` (`Re-audit #1`) | **`Verified`** | `.github/workflows/windows-release.yml`, `src/voxel_frontier/app.py`, `packaging/pyinstaller_entry.py`, `tests/test_windows_packaging.py` | `windows-release.yml` 11/11 `uses:` 전량 40자리 커밋 SHA 핀닝(`checkout@v7.0.1`, `setup-python@v7.1.0`, `upload-artifact@v7.0.2`, `download-artifact@v8.0.2`), Run `51718255962` Node.js 20 deprecation 경고 `0`건; `app.py:1041-1084` & `pyinstaller_entry.py:53-94`에 `logs/`·`voxel_frontier.log` 심볼릭 링크 거부·`is_relative_to()`·`RotatingFileHandler(2MB×3)` 구현 및 단위 테스트 PASS | `SECURITY.md`에 해당 통제 미반영은 `SEC-F006`으로 기록 |

### 5.2 `SECURITY.md` 대조 긍정 검증 결과
- `SECURITY.md` §1(네트워크 미사용), §2.1(`SaveStore` `SLOT_ID_RE`, 2단계 3파일 원자적 커밋, `allow_nan=False`, `fsync`, 심볼릭 링크 차단), §2.2(`resolve_runtime_root`, 토스트/Win32 `MessageBoxW` 예외 원문 비노출, `--no-save`), §2.3(`load_i18n` 심볼릭 링크/경계 검증), §3(`core/types.py`, `world/chunk.py`, `core/math_utils.py:floor_div_mod`, `game/persistence.py` 10종 `_MAX_*` 상한, `render/hud.py` 미니맵 델타 검증, `Filename.fromOsSpecific()`), §4(AST 금지 구문·엔진 격리 위반 `0`건) 모두 실제 코드와 일치함을 확인했습니다.

### 5.3 Turn 4 신규 Finding (Pass 3)

#### [SEC-F006] `SECURITY.md`의 `런타임 캐시` 심볼릭 링크 방어 과장 표기 및 `v0.5.0`/`SEC-F005` 통제 누락

- **Pass:** Security
- **Pattern:** `SEC-004` (Overstated Hard Boundary / Security Document Parity)
- **Area:** 보안 경계 명세 및 캐시/저장 루트 경로 검증 (`SECURITY.md`, `src/voxel_frontier/render/atlas.py`, `src/voxel_frontier/audio/synth.py`, `src/voxel_frontier/game/save_store.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** `SECURITY.md:11`이 `런타임 캐시`에 대해서도 심볼릭 링크 공격 및 경로 트래버설 방어를 보호 범위로 명시하지만, 실제 `render/atlas.py`와 `audio/synth.py`에는 `.cache/`·`voxel_atlas.png`·`.cache/audio/*.wav`·`.synth_version`에 대한 `is_symlink()`/`is_relative_to()` 검증이 전혀 없습니다. 또한 `SaveStore.__init__`은 `saves_root` 디렉터리 자체의 심볼릭 링크 여부를 검사하지 않으며, `SECURITY.md`가 `0.4.0` 기준에 머물러 Turn 3 `SEC-F005` 통제를 누락했습니다.
- **Evidence:**
  - `SECURITY.md:11`: `"심볼릭 링크 공격 및 경로 트래버설 (saves/, data/i18n/, 런타임 캐시)"`
  - `src/voxel_frontier/render/atlas.py:60-128`: `_is_valid_atlas()`와 `_save_png_atomic()`에서 `out.parent.is_symlink()`/`out.is_symlink()` 미검사(`.cache`가 심볼릭 링크이면 대상 디렉터리에 임시 파일 생성 및 `os.replace` 수행).
  - `src/voxel_frontier/audio/synth.py:27-41,53-80,92-95,517-535`: `ensure_audio_assets()`가 `base.is_symlink()`/`base.parent.is_symlink()` 미검사로 `.wav` 29종 및 `.synth_version` 기록.
  - `src/voxel_frontier/game/save_store.py:103-105`: `self.root = Path(saves_root).resolve()`가 `<runtime_root>/saves` 자체의 심볼릭 링크 여부를 사전 거부하지 않음(`app.py:1055`의 `logs/` 처리와 불일치).
  - `SECURITY.md:3,36-46,71-75,84`: 버전 `0.4.0` 잔존, `_configure_logging`/`_configure_bootstrap_logging` 심볼릭 링크 거부·`RotatingFileHandler`·Actions SHA 핀닝·`test_windows_packaging.py`·`--self-check` 누락.
- **Expected:** `AI_AUDIT_DOC_STANDARD.md` §12 기준에 따라 `SECURITY.md`에 기재된 모든 하드 경계는 코드에서 동일 강도로 강제되어야 하며, 미적용 영역은 §5 한계로 정확히 구분해 명시해야 합니다.
- **Actual:** `런타임 캐시`에 대한 심볼릭 링크 방어가 문서에만 존재하고 코드에는 미구현되어 있으며, 반대로 구현 완료된 `SEC-F005` 통제는 문서에 빠져 있습니다.
- **Impact:** 로컬 싱글플레이 데스크톱 위협 모델상 위험도는 `Minor`이나, 보안 문서의 경계 주장이 실제 코드보다 과장되어 있습니다.
- **Suggested Fix:**
  1. `render/atlas.py`, `audio/synth.py`, `SaveStore.__init__`에 디렉터리/파일 심볼릭 링크 거부(`is_symlink()`)를 추가하거나, 당장 구현하지 않는다면 `SECURITY.md:11`에서 `런타임 캐시`를 제외하고 §5 알려진 한계에 명시하세요.
  2. `SECURITY.md`를 `0.5.0`으로 갱신해 `SEC-F005` 로그 방어·Actions SHA 핀닝·`--self-check`·`test_windows_packaging.py`를 반영하세요.
- **Re-audit Method:** `SECURITY.md` §1/§2/§4/§5 전 항목과 실제 코드(`atlas.py`, `synth.py`, `save_store.py`, `app.py`, `pyinstaller_entry.py`, `windows-release.yml`) 1:1 대조.
- **Owner:** Coder
- **Notes:** 참고(`Info`): (a) `.gitlab-ci.yml:18,34,50,62` 가변 Docker 태그(`:latest` 포함), (b) `catalog.py:642` `_LANG_RE`를 `\A...\Z`로 통일 권장(현재 `fullmatch()`로 `\n`은 차단됨), (c) `persistence.py`/`entities.py`의 `struct_id`/`vehicle_id`/`stone_id` 길이 상한 및 `CropState.y` `[1, WORLD_HEIGHT)` 클램프는 심층 방어 개선 후보.

---

## 6. Cross-Pass Conflicts

#### [XPF-F004] Pass 1 탈것 회수 완료 문서 계약(`README.md`·`spec.md`·`CHANGELOG.md`) ↔ Pass 2 실게임 입력/HUD 미연결 및 직접 호출 테스트 맹점(`IMP-F011` ↔ `test_m5_app_integration.py:343-348`)

- **Pass:** Cross-Pass (`Pass 1 Implementation` ↔ `Pass 2 Test/Architecture`)
- **Pattern:** `IMP-001` / `TEST-001` / `ARCH-001`
- **Area:** 탈것 회수 엔드투엔드 배선 (`app.py`, `simulation.py`, `hud.py`, `tests/test_m5_app_integration.py`)
- **Severity:** `Major`
- **Status:** `Hold`
- **Summary:** 문서는 탈것 회수(`minecart`/`rowboat`)를 수정 완료된 플레이 기능으로 기술하고 `test_m5_app_integration.py:343-348`도 통과했으나, 테스트가 사용자 입력(`_on_input`/HUD)이 아닌 `app.reclaim_vehicle("v1")` 메서드를 직접 호출함으로써 실제 게임플레이에서 완전히 미연결된 고아 기능(`IMP-F011`)을 통과 처리했습니다.
- **Evidence:** `IMP-F011`, `app.py:323-332`, `tests/test_m5_app_integration.py:343-348`, `CHANGELOG.md:55`.
- **Expected:** 문서가 완료 기능으로 공표하고 테스트가 통과를 보증하는 플레이어 액션은 실제 입력/UI 진입점에서 도메인 로직까지 엔드투엔드로 연결되어 검증되어야 합니다.
- **Actual:** 입력/UI → `app.reclaim_vehicle()` 연결이 끊어져 있으며 테스트가 내부 메서드를 우회 호출해 결함을 은폐했습니다.
- **Impact:** 사용자에게 제공되는 `v0.5.0` 기능 계약과 실제 조작 가능 기능 간 불일치.
- **Suggested Fix:** `IMP-F011`의 입력/UI 배선을 구현하고, `test_m5_app_integration.py`에 실제 키 입력/상호작용 경유 탈것 회수 검증을 추가하세요.
- **Re-audit Method:** `IMP-F011` 해소 및 입력 경유 통합 테스트 PASS 시 자동 해소.
- **Owner:** Coder
- **Notes:** 없음.

---

## 7. Required Fixes Before PASS

| 우선순위 | Finding ID | Pass | 심각도 | 필수 조치 |
|---|---|---|---|---|
| **P1 (필수 — Gate 차단)** | `IMP-F011` + `XPF-F004` | Pass 1 / Cross-Pass | `Major` | 배치된 탈것 회수(`reclaim_vehicle`)를 실제 플레이어 입력/HUD에 연결하고 문서·키 안내 및 입력 경유 통합 테스트 추가 |
| **P1 (필수 — Gate 차단)** | `DBG-F011` | Pass 2 | `Major` | `lifestyle.py:is_crop_hydrated()`를 `get_block_if_loaded()` 기반으로 전환하고 `world_renderer.py:_sync_crops()`의 원거리 청크 강제 로드 차단 + 회귀 테스트 추가 |
| **P1 (필수 — Gate 차단)** | `DBG-F012` | Pass 2 | `Major` | `simulation.py:step()`에서 모달 진입 틱 전투 중단 및 `p.hp <= 0.0 and self.mode != GameMode.DEAD` 사망 가드(`update_survival` `p.hp > 0.0` 포함) + 회귀 테스트 추가 |
| **P2 (권장 — 동시 반영)** | `DBG-F013` | Pass 2 | `Minor` | `SimulationEngine.respawn_player()`에 `update_loaded_chunks()` + `_populate_chunk_landmarks()` 추가 |
| **P2 (권장 — 동시 반영)** | `DBG-F014` | Pass 2 | `Minor` | `--self-check` 기존 `saves/` 보존 체크, `pyinstaller_entry.py` `--smoke-frames=N`/중복 `devnull` 핸들러 정리, `.gitlab-ci.yml` `packaging`/태그 버전 패리티 보강 |
| **P2 (권장 — 동시 반영)** | `SEC-F006` | Pass 3 | `Minor` | `atlas.py`/`synth.py`/`SaveStore.__init__` 심볼릭 링크 거부 추가(또는 `SECURITY.md:11` 범위 축소·§5 명시) 및 `SECURITY.md` `v0.5.0`/`SEC-F005` 갱신 |
| **P3 (권장 — 문서 동기화)** | `IMP-F012`, `IMP-F013` | Pass 1 | `Minor` | 전 문서 `v0.5.0`(또는 차기 패치 버전)·테스트 수·`vf-exe-selfcheck`·`spec.md` §8(`test_tier5_hardening.py`) 동기화 및 `app.py`/`simulation.py`/`entity_renderer.py` 잔여 하드코딩 한국어 `ko.json` 외부화 |

---

## 8. Accepted Risks

- **실기기 Windows GPU/오디오 및 수동 플레이 체감 (`SECURITY.md:84`, `audit_roadmap.md`):** `windows-latest` 러너 및 원격 Linux 감사 VM에는 물리 GPU와 오디오 출력 장치가 없어 `--self-check` + Linux `xvfb-run`으로 대체 검증됨. *(Owner: Human, Review Condition: 실기기 Windows 1회 기동·한글 폰트·오디오·마우스 피킹 검증 완료 시 종결)*
- **Windows SmartScreen / 코드 서명 미적용:** `upx=False` 및 `.sha256`로 완화 유지. *(Owner: Human, Review Condition: 공개 배포 확대 시 코드 서명 도입 검토)*
- **3파일 순차 `os.replace()` OS 창 및 `O_NOFOLLOW` 미적용 (`SECURITY.md:80-81`):** 로컬 싱글플레이 데스크톱 환경에서 명시적으로 수용된 한계. *(Owner: Human/Architect, Review Condition: 차기 저장소 아키텍처 개편 시 재검토)*

---

## 9. Needs Spec Clarification

- 없음. (`IMP-F011`의 구체적 단축키/UI 형태는 `spec.md` §9.2 기존 키 배치와 충돌하지 않는 범위에서 코더가 확정 후 `spec.md`·`README.md`·`ko.json`에 반영하면 충분합니다.)

---

## 10. Re-audit Checklist

Turn 5 재감사(`docs/audit/audit_report_5.md`) 통과 조건:
1. [ ] `IMP-F011` / `XPF-F004`: 플레이어 입력 또는 HUD를 통해 배치된 탈것을 회수할 수 있으며, 입력 경유 통합 회귀 테스트 PASS.
2. [ ] `DBG-F011`: 원거리 작물 존재 시 `sim.step()` 및 `is_crop_hydrated()`/`_sync_crops()`가 언로드 청크를 재생성하지 않음을 회귀 테스트로 검증 PASS.
3. [ ] `DBG-F012`: 치명 피해 + 같은 틱 `interact_pressed=True` 시 사망 우회 및 0 HP 부활이 불가능함을 회귀 테스트로 검증 PASS.
4. [ ] `DBG-F013`: 원거리 사망 후 `respawn_player()` 호출 직후 부활 지점 청크가 즉시 로드됨을 검증 PASS.
5. [ ] `DBG-F014`: 기존 `saves/` 존재 시 `--self-check` 정상 통과, `--smoke-frames=N` 감지 및 `.gitlab-ci.yml` 패리티 확인.
6. [ ] `SEC-F006`: `SECURITY.md` §1/§2/§4/§5와 실제 코드(`atlas.py`, `synth.py`, `save_store.py`, `app.py`, `windows-release.yml`) 간 경계·버전 100% 일치 확인.
7. [ ] `IMP-F012` / `IMP-F013`: 전 문서 버전/실측 수치/`spec.md` §8 동기화 및 잔여 하드코딩 한국어 UI 문자열 `ko.json` 정리 확인.
8. [ ] 전체 `pytest`, `compileall -q src tests packaging`, YAML 검증 및 GitHub Actions(`test`, `smoke`, `build-windows`) 전량 PASS.

---

## 11. Final Decision

- **최종 판정:** **`HOLD`**
- **판정 근거:**
  - Turn 3에서 지적한 Windows PyInstaller / GitHub Actions 릴리스 파이프라인 6건(`DBG-F008`, `XPF-F003`, `DBG-F009`, `DBG-F010`, `SEC-F005`, `IMP-F010`)은 **100% `Verified`** 되었으며, 전체 테스트 `331 passed`와 실제 `v0.5.0` CI/ZIP 검증도 통과했습니다.
  - 그러나 동일 커밋(`0bcc197`)에 포함된 대규모 M1–M5 업그레이드(`+22,883` LOC)에서 **실게임 도달 불가 기능(`IMP-F011`/`XPF-F004`)**, **원거리 작물 무한 청크 스래싱(`DBG-F011`)**, **상호작용 동시 틱 사망 우회(`DBG-F012`)** 등 실증 재현되는 `Major` 결함 3건이 확인되어 `AI_AUDIT_DOC_STANDARD.md` §9 기준에 따라 **`HOLD`**로 판정합니다.
  - 3건의 `Major` 결함(및 권장 `Minor` 5건) 수정 후 회귀 테스트 및 CI 통과가 확인되면 Turn 5 재감사에서 **`PASS`** 전환이 가능합니다.
- **남은 리스크:** `§8 Accepted Risks`에 기록한 실기기 Windows GPU/오디오 체감, 코드 서명 미적용, 3파일 순차 교체 OS 창.

---

## 12. Coder Handoff

```text
Read the latest audit findings in `docs/audit/audit_report_4.md`.
All 6 Turn 3 findings (`DBG-F008`~`DBG-F010`, `XPF-F003`, `SEC-F005`, `IMP-F010`) are Verified, but the newly merged `v0.5.0` M1-M5 upgrade introduced 3 Major findings (`IMP-F011`+`XPF-F004`, `DBG-F011`, `DBG-F012`) and 5 Minor findings (`IMP-F012`, `IMP-F013`, `DBG-F013`, `DBG-F014`, `SEC-F006`).
Compare each finding with the relevant project documents and actual code, then make the necessary corrections:
1. Wire `reclaim_vehicle` to an actual live player input/UI path (with keybind/prompt docs in `spec.md`, `README.md`, `ko.json`) and add an input-driven integration test (`IMP-F011`, `XPF-F004`).
2. Fix distant crop chunk thrashing by switching `lifestyle.py:is_crop_hydrated()` to `get_block_if_loaded()` and preventing `world_renderer.py:_sync_crops()` from reloading unloaded chunks (`DBG-F011`).
3. Fix same-tick `interact_nearest()` + lethal damage death bypass in `simulation.py:step()` (`self.mode != GameMode.PLAYING` early return after interaction, `self.mode != GameMode.DEAD` death guard, and `p.hp > 0.0` guard in `update_survival`) (`DBG-F012`).
4. Reload chunks around `respawn_anchor` inside `SimulationEngine.respawn_player()` (`DBG-F013`), fix `--self-check` pre-existing `saves/` check + `pyinstaller_entry.py` `--smoke-frames=N`/devnull handler + `.gitlab-ci.yml` parity (`DBG-F014`), align `SECURITY.md` with `atlas.py`/`synth.py`/`save_store.py`/`SEC-F005` (`SEC-F006`), externalize residual hardcoded Korean UI strings (`IMP-F013`), and synchronize stale `0.4.0`/`[Unreleased]`/`328 passed`/`vf-exe-smoke`/`test_tier5_hardening.py` doc references (`IMP-F012`).
After correcting the implementation, run `PYTHONPATH=src pytest -v`, `python3 -m compileall -q src tests packaging`, YAML validation, and confirm GitHub Actions passes, then record the verification results.
```
