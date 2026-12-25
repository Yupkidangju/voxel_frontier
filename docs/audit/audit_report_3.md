# D3D Audit Report — Voxel Frontier (`v0.4.0`, Turn 3 Audit & Re-audit)

- **감사 기준 문서:** `GHack/AI_AUDIT_DOC_STANDARD.md` (§3, §6–§12, §16 Re-audit Rules), `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_CODING_STANDARD.md`, `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `c799600`, branch `main`, 범위 `a153a8b..c799600`)
- **이전 감사 리포트:** `docs/audit/audit_report_2.md` (commit `a153a8b`, Turn 2 판정: `PASS`, Known Issues `Minor` 2건: `IMP-F009`, `SEC-F004`)
- **감사 일시:** `2026-12-25`
- **감사 차수:** Turn `3` (`docs/audit/audit_report_3.md`, Turn 2 `Re-audit #1` + 신규 Windows PyInstaller/GitHub Actions 릴리스 파이프라인 3-Pass 감사)
- **최종 판정:** **`HOLD`** *(Turn 2 잔여 `Minor` 2건 `IMP-F009`·`SEC-F004`는 **전량 `Verified`**이나, 신규 커밋 `c799600`의 Windows PyInstaller 자동 릴리스 파이프라인에서 `Major` 1건(`DBG-F008`) 및 연계 `Cross-Pass Conflict` 1건(`XPF-F003`)이 확인됨)*

> **감사 요약:**
> - **Turn 2 잔여 항목 재감사 (`b473db1`):** `IMP-F009`(빈 장비 슬롯 클릭 시 무반응 가드)와 `SEC-F004`(변조 세이브 잔여 필드 `active_hotbar`/`build_rotation`·비-dict `deltas` 방어 및 `catalog.py` `__import__("re")` 제거)가 모두 코드 및 회귀 테스트(`test_imp_f009_*`, `test_sec_f004_*`)로 해소되어 **`Verified`** 판정했습니다.
> - **헤드리스/정적 검증 (`c799600`):** `PYTHONPATH=src pytest -v` **`56 passed in 76.84s`**, `python3 -m compileall -q src tests packaging` 종료 코드 `0`, `.github/workflows/windows-release.yml` 및 `.gitlab-ci.yml` YAML 파싱 통과.
> - **실제 GitHub Actions & Release 산출물 실증 확인:** 태그 `v0.4.0` 워크플로 실행(`50826948263`, `completed/success`)과 공개 릴리스 자산 `VoxelFrontier-v0.4.0-windows-x64.zip` (`71,252,207` bytes, `500`개 항목, `sha256sum -c` **OK**) 내부를 직접 내려받아 검사한 결과, `panda3d` DLL(`libpandagl.dll`, `libpandadx9.dll`, `libp3tinydisplay.dll`, `libp3openal_audio.dll` 등), `_internal/panda3d/etc/Config.prc`, `_internal/ursina/(models|models_compressed|shaders|textures)`, `_internal/gltf/*`, `_internal/voxel_frontier/data/i18n/ko.json`이 정상 동봉됨을 확인했습니다.
> - **게이트 차단 사유 (`HOLD`):** 신규 Windows 자동 릴리스 파이프라인(`windows-release.yml`)이 `VoxelFrontier.exe`의 파일 존재(`Test-Path`)만 검사하고 **단 한 번도 실행 스모크 검증을 수행하지 않은 채** GitHub Release에 자동 배포합니다(`DBG-F008`, `Major`, `XPF-F003`). 이외에 `Minor` 4건(`IMP-F010` 문서 동기화 누락, `DBG-F009` `console=False` stdio/로깅 초기화 지연, `DBG-F010` 평면 ZIP 압축 및 태그-버전 교차검증 누락, `SEC-F005` Actions 가변 태그/Node 20 deprecated 및 로그 파일 심볼릭 링크·로테이션 미적용)을 함께 기록합니다.

---

## 1. Audit Scope

### 1.1 감사 대상 및 변경 범위 (`a153a8b..c799600`)
- **프로젝트 경로:** `/home/antigravity/Yupkidangju/voxel_frontier`
- **프로젝트 유형:** Python 데스크톱 2.5D/3D 복셀 액션 RPG 게임 (`Game` + `Desktop` + Windows PyInstaller 배포 파이프라인)
- **대상 커밋 (2건):**
  - `b473db1`: `fix: polish Turn 2 minor audit items (IMP-F009, SEC-F004)`
  - `c799600`: `ci: add Windows PyInstaller desktop build and GitHub Actions release workflow`
- **언어 / 프레임워크 / 런타임:** Python `3.12`, Ursina `>=7.0.0`, Panda3D `>=1.10.14`, Pillow `>=10.0.0`, PyInstaller `>=6.10.0` (Windows `windows-latest` CI), GitHub Actions, GitLab CI
- **변경 파일 (14개 전수 열람):**
  - **신규 CI/패키징/테스트 (4개):** `.github/workflows/windows-release.yml`, `voxel_frontier.spec`, `packaging/pyinstaller_entry.py`, `tests/test_windows_packaging.py`
  - **수정 소스 (5개):** `src/voxel_frontier/app.py`, `src/voxel_frontier/core/config.py`, `src/voxel_frontier/data/catalog.py`, `src/voxel_frontier/game/simulation.py`, `src/voxel_frontier/world/chunk.py`
  - **수정 테스트/설정 (2개):** `tests/test_audit_regressions.py`, `.gitignore`
  - **수정 문서 (3개):** `README.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`
- **교차 대조한 미수정 문서/소스:** `spec.md`, `CHANGELOG.md`, `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`, `.gitlab-ci.yml`, `pyproject.toml`, `docs/audit/audit_report_2.md`, `render/ui_theme.py`, `render/world_renderer.py`, 업스트림 `pokepetter/ursina`(`__init__.py`, `main.py`, `application.py`, `window.py`, `text.py`, `texture.py`) 및 `Moguri/panda3d-gltf`(`__init__.py`, `_loader.py`, `_converter.py`)

### 1.2 감사 중 실행한 명령 및 검증 결과
| 실행 명령 | 결과 | 확인 내용 |
|---|---|---|
| `git pull --ff-only origin main` & `git log --stat a153a8b..c799600` | **완료** (`c799600`) | 2개 커밋, 14개 변경 파일 전수 검토 |
| `PYTHONPATH=src pytest -v` | **PASS** (`56 passed in 76.84s`) | 기존 51개 + Turn 2 회귀 2개 + Windows 패키징 계약 3개 전량 통과 |
| `python3 -m compileall -q src tests packaging` | **PASS** (exit `0`) | `packaging/pyinstaller_entry.py` 포함 전 파이썬 모듈 구문 검증 |
| `ruby -ryaml -e 'YAML.load_file(".github/workflows/windows-release.yml")'` / `.gitlab-ci.yml` | **PASS** (exit `0`) | 두 CI 워크플로 YAML 구문 및 잡 구조(`test`, `smoke`, `build-windows`, `release`) 정상 |
| `gh run list` / `gh run view 50826948263 --log` | **완료** (`success`) | `main` 푸시(`50825941579`, `2m19s`) 및 `v0.4.0` 태그(`50826948263`, `2m36s`) 성공 로그 확인; Linux 오프스크린 스모크 `ci_smoke.png` 생성 확인; Windows 빌드 Node.js 20 deprecated 경고 확인 |
| `gh release download v0.4.0` + `sha256sum -c` + `unzip -Z1` (임시 `/tmp/vf_audit_v040` 검사 후 즉시 삭제) | **완료** (`SHA256 OK`) | `VoxelFrontier-v0.4.0-windows-x64.zip` (`500`개 항목) 체크섬 일치, `panda3d` DLL/`Config.prc`/`ursina`/`gltf`/`ko.json` 번들 확인, 최상위 평면 압축(`VoxelFrontier/` 폴더 미존재) 실증 확인 |
| 업스트림 `pokepetter/ursina` 및 `Moguri/panda3d-gltf` 소스 대조 (`gh api`) | **완료** | `Text.font_setter`·`Texture` Windows 경로 호환 확인(오탐 배제), `panda3d-gltf` 로더의 `simplepbr` 비의존 확인(오탐 배제), `Ursina.__init__`·`window._ready` 초기화 순서 확인 |

---

## 2. Excluded Scope

| 제외 대상 | 제외 사유 | 비고 |
|---|---|---|
| `.git/`, `.pytest_cache/` | VCS 메타데이터 및 테스트 런타임 캐시 | 감사 대상 제품 코드 아님 |
| 로컬 Linux VM에서 `xvfb-run` 오프스크린 스모크 직접 실행 | 본 감사 VM에 `ursina`/`panda3d` 미설치 | 동일 커밋 `c799600`에 대해 실행된 GitHub Actions `Offscreen Smoke (Linux)`(Run `50826948263`, `ci_smoke.png` 생성, exit `0`) 실증 로그로 대체 검증 |
| 로컬에서 Windows `pyinstaller` 빌드 및 `VoxelFrontier.exe` 실행 | 본 감사 VM은 Linux 환경이며 `pyinstaller`/Windows 런타임 미존재 | GitHub Actions `windows-latest` Run `50826948263` 빌드 로그 및 실제 배포 ZIP 내부 실사로 대체 검증하되, CI 자체의 `.exe` 미실행 결함은 `DBG-F008`로 별도 지적 |
| 실기기 Windows GPU / OpenAL 오디오 / 수동 GUI 플레이 | 원격 Linux VM 환경 한계 (`audit_roadmap.md:66`) | 사용자 실기기 Windows 최종 확인 대상 |

---

## 3. Pass 1: Implementation Compliance Findings (`Re-audit #1` + 신규)

### 3.1 Turn 2 Finding 재감사 결과 (`b473db1`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `IMP-F009` (`Re-audit #1`) | **`Verified`** | `src/voxel_frontier/app.py`, `tests/test_audit_regressions.py` | `app.py:227-228`에 `if self.sim.inventory.equipment.get(slot_key) is None: return` 가드 추가; `test_imp_f009_handle_unequip_noop_on_empty_slot` PASS (빈 슬롯 no-op + 만석 장착 슬롯 `toast.inv_full` 유지 검증) | 없음 |

### 3.2 Turn 3 신규 Finding (Pass 1)

#### [IMP-F010] Windows 패키징 및 Turn 2 수정 사항의 핵심 기준 문서(`spec.md`, `CHANGELOG.md`, `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`, `audit_roadmap.md`) 동기화 누락

- **Pass:** Implementation
- **Pattern:** `IMP-004` (Documentation Drift) / `DOC-BACKFILL-001`
- **Area:** 프로젝트 거버넌스 문서 (`spec.md`, `CHANGELOG.md`, `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`, `audit_roadmap.md`)
- **Severity:** `Minor`
- **Status:** `Needs Fix` *(Known Issue 후보이나 `spec.md` §1 동기화 규칙상 차기 수정 시 함께 갱신 권장)*
- **Summary:** 커밋 `c799600`이 `README.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`(부분)만 갱신하고, `spec.md` §1이 동일 작업 단위 내 동기화를 요구하는 `spec.md`, `CHANGELOG.md`, `DESIGN_DECISIONS.md`, `IMPLEMENTATION_SUMMARY.md`를 구버전(`887a4bf`, `51 passed`, `.gitlab-ci.yml` 단독) 상태로 남겨 두었습니다.
- **Evidence:**
  - `.github/workflows/windows-release.yml:204`: GitHub Release `v0.4.0` 릴리스 노트가 `"See CHANGELOG.md for release notes."`를 안내하지만, `CHANGELOG.md:8-40`(`[0.4.0]`)에는 Turn 2 수정(`b473db1`) 및 Windows PyInstaller/GitHub Actions 릴리스 파이프라인(`c799600`)이 전혀 기재되어 있지 않고 `51 passed`·`.gitlab-ci.yml`만 기록되어 있습니다.
  - `IMPLEMENTATION_SUMMARY.md:3,23,51-53,72-73`: 여전히 `51 passed in 90.67s`, `"CI 파일은 .gitlab-ci.yml만 존재"`, `"Turn 2 재감사 대기"`로 기술되어 현재 저장소 상태(`56 passed`, Turn 2 `PASS`, `.github/workflows/windows-release.yml` 운영)와 모순됩니다.
  - `spec.md:71,92-167`: §8 디렉터리 트리에 `.github/workflows/windows-release.yml`, `voxel_frontier.spec`, `packaging/pyinstaller_entry.py`, `tests/test_windows_packaging.py`, `docs/audit/audit_report_2.md`가 누락되어 있으며, §6/§7에 `sys.frozen` 시 개발 루트 건너뛰기 및 `<runtime_root>/logs/voxel_frontier.log` 런타임 로그 정책이 반영되지 않았습니다.
  - `DESIGN_DECISIONS.md:58-66`: PyInstaller `--onedir` (`upx=False`, `console=False`), frozen 경로/파일 로깅, GitHub Actions Windows 자동 릴리스 결정에 대한 ADR(예: `ADR-010`)이 없습니다.
  - `audit_roadmap.md:46`: `c799600`에서 `tests/test_windows_packaging.py` 3건이 추가되어 `56 passed`가 되었으나 통과 게이트 수치가 `53 passed`로 남아 있습니다.
- **Expected:** `spec.md` §1 규칙에 따라 코드·CI·패키징 변경이 반영된 동일 작업 단위에서 `spec.md`, `CHANGELOG.md`, `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`, `audit_roadmap.md`가 실제 저장소 상태 및 릴리스 노트와 일치해야 합니다.
- **Actual:** 공개 릴리스(`v0.4.0`)가 참조하는 `CHANGELOG.md` 및 내부 기준 문서 4종에 Windows 데스크톱 배포·Turn 2 완료 이력이 누락·모순되어 있습니다.
- **Impact:** 릴리스 사용자 및 후속 에이전트가 `CHANGELOG.md`/`IMPLEMENTATION_SUMMARY.md`/`spec.md`를 읽을 때 실제 CI·테스트 수(`56`)·Windows 패키징 구조를 오인할 수 있습니다.
- **Suggested Fix:** `CHANGELOG.md`(`[0.4.0]` 또는 차기 버전), `spec.md`(§6/§7/§8), `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`(`ADR-010`), `audit_roadmap.md`(테스트 수 `56`+ 및 Turn 3 반영)를 최신 구현 및 수정 결과에 맞춰 동기화하세요.
- **Re-audit Method:** 위 5개 문서에서 파일 목록, 테스트 건수, CI 구성(`.github/workflows/windows-release.yml`), `sys.frozen` 경로·로그 규칙, 릴리스 노트가 실제 저장소와 일치하는지 교차 대조.
- **Owner:** Coder
- **Notes:** `DBG-F008`~`DBG-F010`, `SEC-F005` 수정 완료 후 최종 변경 사항을 한 번에 문서에 반영하는 것이 효율적입니다.

---

## 4. Pass 2: Debug / Engineering Quality Findings

> **Pass 2 사전 검증(오탐 배제 및 정상 확인 항목):**
> - **릴리스 ZIP 내부 번들 실사:** `VoxelFrontier-v0.4.0-windows-x64.zip` (`500`개 항목, `SHA256` 검증 OK)에 `_internal/panda3d/etc/Config.prc`, `libpandagl.dll`, `libpandadx9.dll`, `libp3tinydisplay.dll`, `libp3openal_audio.dll`, `_internal/ursina/(models|models_compressed|shaders|textures)`, `_internal/gltf/*`, `_internal/voxel_frontier/data/i18n/ko.json`이 모두 정상 포함됨.
> - **`simplepbr` 미포함 확인(비차단):** `panda3d-gltf`의 `gltf/__init__.py`·`_loader.py`·`_converter.py`는 `simplepbr`을 import 하지 않으며(CLI `viewer.py` 전용), 본 게임은 `.gltf` 로더를 사용하지 않아 결함 아님.
> - **Windows 폰트·아틀라스 경로 호환 확인(비차단):** 업스트림 `ursina/text.py`와 `ursina/texture.py` 대조 결과 `render/ui_theme.py:64-68`의 `FontPool.load_font` 및 `render/world_renderer.py:42`의 `Texture(str(atlas_path))`는 Windows 경로(`Filename.fromOsSpecific`)와 호환됨.

### 4.1 Turn 3 신규 Finding (Pass 2)

#### [DBG-F008] Windows PyInstaller 번들(`VoxelFrontier.exe`)이 CI에서 실행 스모크 검증 없이 GitHub Release로 자동 발행됨

- **Pass:** Debug
- **Pattern:** `BUILD-001` (Unverified Release Artifact) / `TEST-001`
- **Area:** Windows 빌드 및 자동 릴리스 파이프라인 (`.github/workflows/windows-release.yml`, `tests/test_windows_packaging.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix` *(Release Gate 차단 사유)*
- **Summary:** `.github/workflows/windows-release.yml`의 `build-windows` 잡이 PyInstaller 빌드 후 `VoxelFrontier.exe`와 `ko.json`의 **파일 존재 여부(`Test-Path`)만 검사**하고 실행 파일을 단 한 번도 구동하지 않은 채 ZIP으로 묶어 `release` 잡에서 공개 GitHub Release에 자동 배포합니다.
- **Evidence:**
  - `.github/workflows/windows-release.yml:137-149`: `Verify bundle layout and include legal docs` 단계는 `Test-Path $exePath` 및 `Test-Path $i18nPath`만 수행하고 종료합니다.
  - `.github/workflows/windows-release.yml:53-92`: `smoke` 잡은 `ubuntu-latest`에서 비동결 Python 소스(`python -m voxel_frontier`)로 실행하므로 PyInstaller 부트로더(`runw.exe`), `sys.frozen`, `_internal` DLL 로딩, `packaging/pyinstaller_entry.py`, Windows `LOCALAPPDATA`/`logs/voxel_frontier.log` 경로를 전혀 검증하지 않습니다.
  - `tests/test_windows_packaging.py:66-92`: `voxel_frontier.spec`과 `windows-release.yml`에 대한 문자열 포함 여부 검사만 수행합니다.
  - Run `50826948263` 로그 확인: `Bundle OK: dist/VoxelFrontier/VoxelFrontier.exe (12509221 bytes)` 직후 바로 `Compress-Archive` → `gh release create v0.4.0`으로 진행됨.
- **Expected:** `AI_AUDIT_DOC_STANDARD.md` §9·§11 기준에 따라, 자동 릴리스로 배포되는 frozen 실행 파일(`VoxelFrontier.exe`)은 패키징 전에 `windows-latest` 러너에서 최소 1회 이상 실제로 기동되어 부트로더→import→`sys.frozen` 런타임 루트→`i18n`/에셋/로그 초기화까지 오류 없이 완료됨을 결정론적으로 검증해야 합니다.
- **Actual:** `VoxelFrontier.exe`는 빌드 직후 한 번도 실행되지 않은 상태로 공개 릴리스 자산으로 발행됩니다. 누락된 hidden import, DLL 초기화 실패, `sys._MEIPASS` 경로 오류, 또는 `console=False` 기동 크래시가 존재하더라도 CI가 초록(`success`)으로 통과하고 깨진 바이너리가 배포됩니다.
- **Impact:** Windows 최종 사용자가 릴리스 ZIP을 내려받아 `VoxelFrontier.exe`를 실행했을 때 기동 즉시 실패할 위험을 CI 게이트가 전혀 탐지하지 못합니다.
- **Suggested Fix:**
  1. `app.py` (또는 `pyinstaller_entry.py`)에 경량 번들 자가진단 모드(예: `--self-check` 또는 `--smoke-frames`와 함께 Panda3D `window-type=none`/`offscreen`·`tinydisplay` 기반 비대화형 기동 검증)를 추가하여, `ursina`/`panda3d`/`PIL`/`pyperclip`/`screeninfo`/`voxel_frontier` import, `load_i18n("ko")`, `ensure_voxel_atlas`, `ensure_audio_assets`, `SimulationEngine` 1틱 실행, `logs/voxel_frontier.log` 기록까지 실제 frozen 바이너리로 검증하도록 구성하세요.
  2. `.github/workflows/windows-release.yml`의 `build-windows` 잡에서 `Compress-Archive` 전에 임시 `VOXEL_FRONTIER_HOME`을 지정해 `dist/VoxelFrontier/VoxelFrontier.exe`를 실행하고 종료 코드 `0` 및 로그 파일 생성·트레이스백 부재를 단언하세요. (가능하면 `smoke-frames` 오프스크린 실행까지 함께 확인.)
- **Re-audit Method:** 수정 후 `windows-latest` GitHub Actions 실행 로그에서 `dist/VoxelFrontier/VoxelFrontier.exe` 실제 프로세스 실행 성공(종료 코드 `0`) 및 `<VOXEL_FRONTIER_HOME>/logs/voxel_frontier.log` 생성 검증 로그 확인.
- **Owner:** Coder
- **Notes:** `windows-latest` 러너는 GPU 드라이버가 제한적이므로, OpenGL 창 생성이 불가능한 경우를 대비해 Panda3D `window-type=none` 또는 소프트웨어 `tinydisplay` 폴백을 활용하는 결정론적 `--self-check` / `--smoke-frames` 모드가 CI 안정성 면에서 권장됩니다.

---

#### [DBG-F009] PyInstaller `console=False` 환경에서 `_ensure_stdio_streams()` 및 파일 로깅이 `import ursina` 이후에 실행됨

- **Pass:** Debug
- **Pattern:** `DBG-001` (Startup Initialization Order) / `BUILD-001`
- **Area:** Windows 엔트리포인트 및 로깅 초기화 (`packaging/pyinstaller_entry.py`, `src/voxel_frontier/app.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** `packaging/pyinstaller_entry.py:5`가 `from voxel_frontier.app import main`을 먼저 실행하므로, `app.py:15`의 `from ursina import ...`와 모든 렌더러 모듈 import가 `_ensure_stdio_streams()`(`app.py:567-568`) 및 `_configure_logging()`(`app.py:570`)보다 **먼저** 실행됩니다.
- **Evidence:**
  - `packaging/pyinstaller_entry.py:5`: `from voxel_frontier.app import main`
  - `src/voxel_frontier/app.py:15-30`: 모듈 최상위에서 `ursina` 및 `voxel_frontier.render.*` 전체를 즉시 import.
  - `src/voxel_frontier/app.py:565-570`: `main()` 진입 후에야 `if getattr(sys, "frozen", False): _ensure_stdio_streams()` 및 `_configure_logging(project_root, ...)` 호출.
- **Expected:** `console=False` (`runw.exe`)에서 `sys.stdout`/`sys.stderr`가 `None`인 상태로 프로세스가 시작되므로, 서드파티 모듈(`ursina`/`panda3d`) import 전에 표준 스트림 안전화 및 초기 오류 로그 캡처가 완료되어야 합니다.
- **Actual:** import 단계에서 서드파티 경고·`print()`가 발생하거나 누락 DLL/모듈로 `ImportError`가 발생하면, `sys.stdout`/`sys.stderr`가 `None`이거나 `<runtime_root>/logs/voxel_frontier.log`가 아직 열리지 않아 로그 파일에 아무런 진단 기록도 남지 않습니다(`BUILD_GUIDE.md:96`의 오류 추적 로그 계약과 괴리).
- **Impact:** 배포 환경에서 기동 직후 발생하는 import 오류나 경고의 원인을 `voxel_frontier.log`로 진단할 수 없으며, 서드파티 import 중 `print()` 호출 시 `AttributeError` 위험이 남습니다.
- **Suggested Fix:** `packaging/pyinstaller_entry.py` 최상단(`from voxel_frontier.app import main` 이전)에서 `sys.frozen`일 때 `sys.stdout`/`sys.stderr`를 `os.devnull`로 보정하고, `from voxel_frontier.app import main` 호출부를 `try/except Exception`으로 감싸 실패 시 `resolve_runtime_root() / "logs" / "voxel_frontier.log"`에 예외 스택트레이스를 기록한 뒤 재발생시키세요.
- **Re-audit Method:** `packaging/pyinstaller_entry.py` 코드 검토 및 단위 테스트(`sys.stdout=None`, `sys.stderr=None`, `sys.frozen=True`에서 `pyinstaller_entry` 초기화 및 import 실패 로깅 검증) 통과 확인.
- **Owner:** Coder
- **Notes:** `DBG-F008`의 `VoxelFrontier.exe` CI 스모크와 함께 수정하면 기동 진단성이 크게 향상됩니다.

---

#### [DBG-F010] 배포 ZIP 평면 압축(최상위 폴더 누락) 및 릴리스 태그-`pyproject.toml` 버전 교차 검증 부재

- **Pass:** Debug
- **Pattern:** `BUILD-001` (Packaging Hygiene & Release Version Parity)
- **Area:** Windows 패키징 워크플로 (`.github/workflows/windows-release.yml`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** (1) `Compress-Archive -Path "dist/VoxelFrontier/*"`가 최상위 `VoxelFrontier/` 디렉터리를 벗겨내고 평면 ZIP을 생성합니다. (2) 태그 푸시 시 `pyproject.toml`의 `project.version`과 Git 태그(`vX.Y.Z`)의 일치 여부를 검증하지 않습니다.
- **Evidence:**
  - `.github/workflows/windows-release.yml:159`: `Compress-Archive -Path "dist/VoxelFrontier/*" -DestinationPath $zipPath -CompressionLevel Optimal`
  - 실제 공개된 `VoxelFrontier-v0.4.0-windows-x64.zip` (`unzip -Z1`) 최상위 목록: `CHANGELOG.md`, `LICENSE`, `README.md`, `VoxelFrontier.exe`, `_internal` (공통 루트 폴더 없음).
  - `.github/workflows/windows-release.yml:123-128`: `$pkgVer`를 `pyproject.toml`에서 읽지만 `if ($env:REF_TYPE -eq "tag" ...)` 분기에서 `$env:REF_NAME -eq "v$pkgVer"` 검사를 수행하지 않고 `$ver = $env:REF_NAME`만 덮어씁니다.
- **Expected:** (1) ZIP 압축 해제 시 단일 루트 디렉터리(`VoxelFrontier/`) 아래에 실행 파일과 `_internal/`이 정리되어 풀려야 합니다. (2) 태그 릴리스 시 `git tag` 버전(`vX.Y.Z`)과 `pyproject.toml` 버전(`X.Y.Z`)이 불일치하면 빌드를 즉시 실패시켜 메타데이터 불일치 릴리스를 방지해야 합니다.
- **Actual:** (1) 사용자가 다운로드 폴더 등에 바로 압축을 풀면 `_internal/`, `LICENSE`, `README.md`, `CHANGELOG.md`, `VoxelFrontier.exe` 5개 항목이 기존 파일과 섞입니다. (2) 향후 `pyproject.toml` 버전을 올리지 않고 `v0.5.0` 태그를 푸시하면 ZIP 파일명은 `v0.5.0`이나 내부 패키지 버전은 `0.4.0`인 불일치 릴리스가 발행됩니다.
- **Impact:** 사용자 압축 해제 경험 저하(zip clutter) 및 차기 릴리스 시 버전 드리프트 위험.
- **Suggested Fix:**
  1. `windows-release.yml:159`를 `Compress-Archive -Path "dist/VoxelFrontier" -DestinationPath $zipPath -CompressionLevel Optimal`로 변경해 `VoxelFrontier/` 최상위 디렉터리를 포함하세요.
  2. `windows-release.yml:124-126`에 `if ($env:REF_NAME -ne "v$pkgVer") { throw "Tag $($env:REF_NAME) does not match pyproject.toml version v$pkgVer" }` 검증을 추가하세요.
- **Re-audit Method:** `windows-release.yml` 코드 확인, `test_windows_packaging.py` 검증 추가, 차기 CI 산출물 ZIP `unzip -Z1` 최상위가 `VoxelFrontier/` 단일 루트인지 확인.
- **Owner:** Coder
- **Notes:** `README.md`와 릴리스 노트 안내도 `VoxelFrontier/` 폴더 진입 기준으로 일관되게 유지하세요.

---

## 5. Pass 3: Security Findings (`Re-audit #1` + 신규)

### 5.1 Turn 2 Finding 재감사 결과 (`b473db1`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `SEC-F004` (`Re-audit #1`) | **`Verified`** | `src/voxel_frontier/game/simulation.py`, `src/voxel_frontier/world/chunk.py`, `src/voxel_frontier/data/catalog.py`, `tests/test_audit_regressions.py` | `simulation.py:186-193`에서 `active_hotbar`·`build_rotation`을 `try/except (TypeError, ValueError)` 폴백 `0`으로 방어; `chunk.py:52-56`에서 비-dict `deltas` 및 비-dict 버킷 무시; `catalog.py:12,566`에서 `__import__("re")` 제거 및 상단 `import re` 적용. `test_sec_f004_residual_tampered_fields_and_no_dunder_import` PASS | 없음 |

### 5.2 Pass 3 신규 워크플로 긍정 검증 항목 (정상)
- **최소 권한 토큰(`GITHUB_TOKEN`):** `.github/workflows/windows-release.yml:11-12` 최상위 `permissions: contents: read` 고정, `contents: write`는 `push` + `refs/tags/v*` + semver 정규식 게이트를 통과한 `release` 잡(`windows-release.yml:174-177,194`)에만 국한됨.
- **명령 인젝션 방어:** `${{ github.ref_name }}`, `${{ github.ref_type }}`, `${{ steps.version.outputs.version }}` 등 모든 동적 컨텍스트 값이 `env:` 블록을 경유해 셸 스크립트에 전달되어 인라인 `${{ ... }}` 스크립트 인젝션 경로 없음.
- **무결성 해시 제공:** `VoxelFrontier-v0.4.0-windows-x64.zip.sha256`가 함께 생성·릴리스되며 실제 `sha256sum -c` 검증 일치(`OK`).

### 5.3 Turn 3 신규 Finding (Pass 3)

#### [SEC-F005] GitHub Actions 가변 태그(`@v4`/`@v5`, Node.js 20 deprecated) 사용 및 `app.py:_configure_logging` 로그 경로 심볼릭 링크·용량 제한 미적용

- **Pass:** Security
- **Pattern:** `SEC-006` (CI Supply-Chain Hardening) / `SEC-004` (Filesystem Boundary)
- **Area:** GitHub Actions 워크플로 (`.github/workflows/windows-release.yml`) 및 파일 로거 (`src/voxel_frontier/app.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** (1) `windows-release.yml`의 모든 액션이 커밋 SHA가 아닌 가변 메이저 태그(`@v4`/`@v5`)로 참조되며, 실실행에서 Node.js 20 deprecated 경고가 발생했습니다. (2) `app.py:_configure_logging()`이 `SaveStore`(`SEC-F001`)와 달리 `logs/` 디렉터리 및 `voxel_frontier.log`에 대한 심볼릭 링크 거부 검사를 수행하지 않고 무제한 크기의 `FileHandler`를 사용합니다.
- **Evidence:**
  - `.github/workflows/windows-release.yml:24,27,47,59,62,88,100,103,165,180,183`: `actions/checkout@v4`, `actions/setup-python@v5`, `actions/upload-artifact@v4`, `actions/download-artifact@v4` 가변 태그 사용.
  - Run `50826948263` 실제 경고: `##[warning]Node.js 20 is deprecated. The following actions target Node.js 20 but are being forced to run on Node.js 24: actions/checkout@v4, actions/setup-python@v5, actions/upload-artifact@v4.`
  - `src/voxel_frontier/app.py:548-551`:
    ```python
    log_dir = project_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "voxel_frontier.log"
    handlers.append(logging.FileHandler(log_path, encoding="utf-8"))
    ```
    `log_dir.is_symlink()`, `log_path.is_symlink()`, `resolve().is_relative_to(project_root.resolve())` 검증이 없으며 `RotatingFileHandler`가 아닌 무제한 `FileHandler` 사용.
- **Expected:** (1) 릴리스 권한(`contents: write`)이 포함된 배포 워크플로의 액션은 Node 24 지원 최신 버전의 불변 40자리 커밋 SHA로 핀닝되어야 합니다. (2) 로컬 파일 쓰기 경로인 `logs/voxel_frontier.log`도 `SaveStore`와 동일한 수준의 심볼릭 링크 거부 및 로그 용량 상한(로테이션)을 적용해야 합니다.
- **Actual:** (1) 액션 태그 변조 위험 및 향후 GitHub Actions Node 20 완전 제거 시 워크플로 중단 위험이 존재합니다. (2) 커스텀 `VOXEL_FRONTIER_HOME` 등에 심볼릭 링크가 배치된 경우 로그 쓰기가 임의 경로로 우회될 수 있으며, 장기 실행 시 로그 파일이 무제한 증가합니다.
- **Impact:** 낮음~중간 수준의 공급망/로컬 파일시스템 경계 약화 및 향후 CI 런타임 deprecation 리스크.
- **Suggested Fix:**
  1. `.github/workflows/windows-release.yml`의 공식 액션을 Node 24 지원 최신 릴리스의 전체 커밋 SHA(`uses: actions/checkout@<sha> # vX.Y.Z`)로 핀닝하세요.
  2. `src/voxel_frontier/app.py:_configure_logging()`에서 `log_dir.is_symlink()` 및 `log_path.is_symlink()`(및 `log_dir.resolve().is_relative_to(project_root.resolve())`)를 검증해 위반 시 파일 핸들러를 생략(`log_path = None`)하고, `logging.handlers.RotatingFileHandler(log_path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")`로 교체하세요.
- **Re-audit Method:** 워크플로 SHA 핀닝 및 Node 20 deprecated 경고 소멸 확인, `test_windows_packaging.py`에 `logs`/`voxel_frontier.log` 심볼릭 링크 거부 및 `RotatingFileHandler` 테스트 추가 후 PASS 확인.
- **Owner:** Coder
- **Notes:** `SaveStore`가 이미 `SEC-F001`로 심볼릭 링크 방어를 갖춘 프로젝트이므로, 신규 파일 쓰기 경로인 로그 파일에도 동일 기준을 적용하는 것이 일관적입니다.

---

## 6. Cross-Pass Conflicts

#### [XPF-F003] Pass 1 배포·진단 로그 문서 계약(`BUILD_GUIDE.md`·`README.md`·GitHub Release `v0.4.0`) ↔ Pass 2 `VoxelFrontier.exe` 미실행 스모크 및 기동 전 초기화 순서(`DBG-F008`, `DBG-F009`)

- **Pass:** Cross-Pass (`Pass 1 Implementation` ↔ `Pass 2 Debug/Build`)
- **Pattern:** `BUILD-001` / `IMP-001`
- **Area:** Windows 데스크톱 배포 게이트 (`.github/workflows/windows-release.yml`, `packaging/pyinstaller_entry.py`, `BUILD_GUIDE.md`, `README.md`)
- **Severity:** `Major`
- **Status:** `Hold`
- **Summary:** 문서(`BUILD_GUIDE.md:74-96`, `README.md`)와 공개된 GitHub Release `v0.4.0`은 검증된 Windows 실행 파일(`VoxelFrontier.exe`)과 `<runtime_root>/logs/voxel_frontier.log` 오류 추적을 보장하는 것으로 기술되어 있으나, Pass 2 감사 결과 CI는 `VoxelFrontier.exe`를 한 번도 실행하지 않고(`DBG-F008`), import 단계 오류는 stdio/파일 로그 초기화 이전에 발생하여 기록되지 않습니다(`DBG-F009`).
- **Evidence:** `DBG-F008`, `DBG-F009`, `BUILD_GUIDE.md:74-96`, `.github/workflows/windows-release.yml:137-206`.
- **Expected:** 자동 릴리스 게이트가 통과한 바이너리는 최소한의 frozen 기동 스모크 및 기동 로그 기록이 실증적으로 확인되어야 합니다.
- **Actual:** 파일 존재 검사(`Test-Path`)만으로 릴리스가 발행되어 배포 가능성(deployability) 주장이 실행 증거보다 앞서 있습니다.
- **Impact:** `AI_AUDIT_DOC_STANDARD.md` §9("If Pass 2 build/dependency problems remain, do not interpret a Pass 1 implementation-compliance PASS as deployability")에 따라 Windows 릴리스 파이프라인에 대한 `HOLD` 사유가 됩니다.
- **Suggested Fix:** `DBG-F008`과 `DBG-F009`를 함께 해소하고 `windows-latest` CI 실행 로그로 실증하세요.
- **Re-audit Method:** `DBG-F008` 및 `DBG-F009`의 재감사 조건 충족 시 자동 해소.
- **Owner:** Coder
- **Notes:** Turn 2까지 `PASS`였던 코어 게임 로직(`56 passed`, Linux `smoke` 통과) 자체의 회귀는 아니며, 신규 Windows 배포 파이프라인의 릴리스 게이트 보강이 목적입니다.

---

## 7. Required Fixes Before PASS

| 우선순위 | Finding ID | Pass | 심각도 | 필수 조치 |
|---|---|---|---|---|
| **P1 (필수 — Gate 차단)** | `DBG-F008` + `XPF-F003` | Pass 2 / Cross-Pass | `Major` | `build-windows` 잡에서 `Compress-Archive` 이전에 실제 `dist/VoxelFrontier/VoxelFrontier.exe`를 비대화형 스모크/자가진단 모드로 실행해 종료 코드 `0` 및 `<VOXEL_FRONTIER_HOME>/logs/voxel_frontier.log` 생성 검증 |
| **P2 (권장 — 동시 반영)** | `DBG-F009` | Pass 2 | `Minor` | `packaging/pyinstaller_entry.py` 최상단(`import voxel_frontier.app` 이전)에서 `sys.frozen` stdio 보정 및 초기 import 실패 파일 로깅 수행 |
| **P2 (권장 — 동시 반영)** | `DBG-F010` | Pass 2 | `Minor` | `Compress-Archive -Path "dist/VoxelFrontier"`로 루트 폴더 포함 패키징 + 태그 푸시 시 `REF_NAME == "v$pkgVer"` 불일치 차단 |
| **P2 (권장 — 동시 반영)** | `SEC-F005` | Pass 3 | `Minor` | `windows-release.yml` 액션 SHA 핀닝(Node 24 호환 버전) + `app.py:_configure_logging()` 심볼릭 링크 거부 및 `RotatingFileHandler` 전환 |
| **P3 (권장 — 문서 동기화)** | `IMP-F010` | Pass 1 | `Minor` | `CHANGELOG.md`, `spec.md`(§6/§7/§8), `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`(`ADR-010`), `audit_roadmap.md` 최신 상태 동기화 |

---

## 8. Accepted Risks

- **실기기 Windows GPU/오디오 및 수동 플레이 체감 (`audit_roadmap.md:66`):** GitHub Actions `windows-latest` 러너 및 원격 Linux 감사 VM에는 물리 게이밍 GPU와 스피커가 없으므로, 실제 Windows PC에서의 OpenGL 렌더링·한글 폰트(`malgun.ttf`)·OpenAL 사운드·마우스 에임 체감은 소유자(Human)가 첫 릴리스 다운로드 후 수동 검증하는 잔여 리스크로 유지합니다. *(Owner: Human, Review Condition: 실기기 Windows 1회 기동 검증 완료 시 종결)*
- **Windows SmartScreen / 코드 서명 미적용:** 오픈소스/개인 프로젝트 단계에서 EV/OV 코드 서명 인증서 없이 배포되므로 Windows SmartScreen 경고가 표시될 수 있습니다(`upx=False` 및 `.sha256` 동봉으로 완화). *(Owner: Human, Review Condition: 공개 배포 확대 시 코드 서명 도입 검토)*

---

## 9. Needs Spec Clarification

- 없음. (`spec.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`의 요구사항과 계약은 명확하며 추가 명세 질의가 필요하지 않습니다.)

---

## 10. Re-audit Checklist

Turn 4 재감사(`docs/audit/audit_report_4.md`) 통과 조건:
1. [ ] `DBG-F008` / `XPF-F003`: `windows-latest` GitHub Actions 실행 로그에서 `dist/VoxelFrontier/VoxelFrontier.exe` 실제 프로세스 기동 검증(종료 코드 `0`, `logs/voxel_frontier.log` 생성, 오류 없음) 확인.
2. [ ] `DBG-F009`: `packaging/pyinstaller_entry.py`에서 `import voxel_frontier.app` 이전 stdio 보정 + import 예외 로깅 구현 및 단위 테스트 PASS.
3. [ ] `DBG-F010`: `VoxelFrontier-<ver>-windows-x64.zip` 최상위가 `VoxelFrontier/` 단일 폴더이며, 태그-`pyproject.toml` 버전 불일치 시 워크플로가 실패하도록 검증 추가.
4. [ ] `SEC-F005`: `windows-release.yml` 액션 커밋 SHA 핀닝(Node 20 deprecated 경고 해소) + `app.py:_configure_logging` 심볼릭 링크 차단 및 `RotatingFileHandler` 테스트 PASS.
5. [ ] `IMP-F010`: `CHANGELOG.md`, `spec.md`, `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`, `audit_roadmap.md` 최신 동기화 확인.
6. [ ] 전체 `PYTHONPATH=src pytest -v`, `python3 -m compileall -q src tests packaging`, YAML 검증, GitHub Actions(`test`, `smoke`, `build-windows`) 전량 PASS.

---

## 11. Final Decision

- **최종 판정:** **`HOLD`**
- **판정 근거:**
  - Turn 2 잔여 항목(`IMP-F009`, `SEC-F004`)은 모두 **`Verified`** 되었으며, 기존 코어 게임 로직(`56 passed`)과 Linux 오프스크린 스모크(`Run 50826948263`)에는 회귀가 없습니다.
  - 그러나 신규 도입된 Windows PyInstaller 자동 릴리스 파이프라인(`c799600`)이 **`VoxelFrontier.exe`를 단 한 번도 실행 검증하지 않고 공개 GitHub Release에 배포**하는 `Major` 빌드/검증 결함(`DBG-F008`, 연계 `XPF-F003`)을 포함하고 있어, `AI_AUDIT_DOC_STANDARD.md` §9 Phase Gate 규칙에 따라 **`HOLD`**로 판정합니다.
  - `DBG-F008` 해소(및 함께 정리 권장되는 `Minor` 4건 반영) 후 GitHub Actions `windows-latest` 실행 증거가 확인되면 Turn 4 재감사에서 즉시 **`PASS`** 전환이 가능합니다.
- **남은 리스크:** `§8 Accepted Risks`에 기록한 실기기 Windows GPU/오디오 체감 및 코드 서명 미적용(SmartScreen).

---

## 12. Coder Handoff

```text
Read the latest audit findings in `docs/audit/audit_report_3.md`.
Compare each finding (`DBG-F008`, `XPF-F003`, `DBG-F009`, `DBG-F010`, `SEC-F005`, `IMP-F010`) with the relevant project documents and actual code, then make the necessary corrections.
In particular, ensure the `build-windows` job in `.github/workflows/windows-release.yml` runs a deterministic execution check against the built `dist/VoxelFrontier/VoxelFrontier.exe` before packaging and publishing, move `sys.frozen` stdio/logging guards before `import voxel_frontier.app` in `packaging/pyinstaller_entry.py`, fix the flat ZIP layout and tag/version parity check, harden logging & GitHub Actions SHA pinning, and synchronize `CHANGELOG.md`, `spec.md`, `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`, and `audit_roadmap.md`.
After correcting the implementation, run `PYTHONPATH=src pytest -v`, `python3 -m compileall -q src tests packaging`, YAML validation, and confirm the GitHub Actions run passes, then record the verification results.
```
