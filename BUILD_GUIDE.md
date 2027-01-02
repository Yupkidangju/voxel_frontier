# 복셀 프론티어 (Voxel Frontier) — 빌드 및 실행 가이드 (`BUILD_GUIDE.md`)

> 문서 버전: `0.9.0` (도트 픽셀아트 아이콘 아틀라스 + UI 가독성/물 셰이더/전투 연출 Phase A~C 완료, Opt-in `tools/import_glb.py` & `tools/generate_icons.py` 포함) | 기준 문서: `spec.md`, `.gitlab-ci.yml`, `.github/workflows/windows-release.yml`, `voxel_frontier.spec`, `SECURITY.md`

## 1. 사전 요구 사항
- Python `3.11+` (검증 환경: `3.12.16`)
- OS: Windows 10/11, macOS 12+, Ubuntu 22.04/24.04+
- OpenGL 3.0+ (GLSL 130 인라인 지형/수면 셰이더; 미지원 구형 GPU/헤드리스 스텁 환경에서는 고정 파이프라인으로 안전 폴백) 또는 소프트웨어 OpenGL(`llvmpipe` + `xvfb-run`, Linux 헤드리스 검증용 — `DirectionalLight(shadows=True)`/`lit_with_shadows_shader` 미사용으로 `llvmpipe` 세그폴트 방지)
- 권장 한글 폰트 (자동 탐색):
  - Linux: `Noto Sans CJK KR` (`/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc`)
  - Windows: `Malgun Gothic` (`C:/Windows/Fonts/malgun.ttf`)
  - macOS: `AppleSDGothicNeo` (`/System/Library/Fonts/AppleSDGothicNeo.ttc`)

## 2. 설치 절차
```bash
# 저장소 루트 디렉터리에서 실행
python3 -m pip install -r requirements.txt
# 테스트/개발 환경
python3 -m pip install -r requirements-dev.txt
```
또는 패키지 편집 가능 모드 설치:
```bash
python3 -m pip install -e ".[dev]"
```

## 3. 진입점 및 런타임 경로
- 진입점 모듈: `src/voxel_frontier/__main__.py` → `voxel_frontier.app.main()`
- 런타임 루트 결정 순서 (`core/config.py:resolve_runtime_root()`):
  1. `VOXEL_FRONTIER_HOME` 환경변수 지정 경로
  2. 개발 체크아웃 루트 (`not getattr(sys, "frozen", False)` 이고 `spec.md` 존재 시)
  3. 휠 설치형/번들(`sys.frozen`) 실행 시 OS 사용자 데이터 디렉터리 (`%LOCALAPPDATA%/voxel_frontier`, `~/Library/Application Support/voxel_frontier`, `$XDG_DATA_HOME/voxel_frontier` 또는 `~/.local/share/voxel_frontier`)
- 세이브 경로: `<runtime_root>/saves/<slot_id>/` (`meta.json`, `player.json`, `world_delta.json`, 스키마 `v4` — `v1~v3` 무손실 자동 마이그레이션, `54`칸 배낭·`36`칸 `chest`/`large_chest`·`7`슬롯 장비·다중 보스 3페이즈/호위·`elite_camps` 보존; `--no-save` 시 미생성)
- 로그 경로: `<runtime_root>/logs/voxel_frontier.log` (UTF-8 파일 로깅; UI 토스트/오류 창에 내부 예외 원문 미노출)
- 생성 캐시 경로:
  - `<runtime_root>/.cache/audio/*.wav` (`SYNTH_VERSION=3`, `31`개 WAV + `.synth_version` 마커, 손상 시 자동 재생성)
  - `<runtime_root>/.cache/voxel_atlas.png` (`ATLAS_VERSION=5`, `8×8` 타일 `32×32×2` = `512×512` RGBA PNG + `vf_atlas_version` 메타·CRC 검증; `128×128` 캐릭터 텍스처·접지 그림자·화면 비네트는 순수 PIL 인메모리 생성)
- Opt-in `.glb` 모델 레지스트리 경로: `src/voxel_frontier/data/models/registry.json` (기본값 `{"schema_version": 1, "models": {}}`, 번들 `.glb` `0`건 — 미등록 시 기존 절차적 모델로 `0ms` 폴백)
- 도트 픽셀아트 아이콘 아틀라스 경로: `src/voxel_frontier/data/icons/` (`atlas.png` + `registry.json`, `32×32 px` 타일 `32×16 = 512`슬롯 `1024×512 px` RGBA, 고유 `465`종 + 별칭 `8`종 = `473` ID, 여유 `47`슬롯) 및 앱 아이콘 `packaging/icon.ico` (`16/32/48/256 px` RGBA PNG-in-ICO)

## 4. 실행 명령
### 일반 데스크톱 실행
```bash
PYTHONPATH=src python3 -m voxel_frontier
```
(편집 가능/휠 설치 시: `voxel-frontier` 또는 `python3 -m voxel_frontier`)

### 원격/헤드리스 오프스크린 스모크 실행 (Linux)
```bash
xvfb-run -a -s "-screen 0 1280x720x24" env PYTHONPATH=src LIBGL_ALWAYS_SOFTWARE=1 VOXEL_FRONTIER_HOME=/tmp/vf-smoke python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --no-save --screenshot /tmp/vf_smoke.png
```
- `--no-save` 플래그는 `SaveStore` 초기화를 건너뛰어 `saves/` 디렉터리를 생성하지 않습니다.
- CLI `main()`과 `VoxelFrontierApp.__init__()` 모두 `smoke_frames > 0`이면 `--auto-start` 여부와 무관하게 `--no-save`를 생략해도 기본값으로 저장하지 않습니다.

### Opt-in 100만+ 폴리곤 `.glb` 변환 CLI (`tools/import_glb.py`, 개발환경 전용)
기본 배포판은 `.glb`를 전혀 포함하지 않으며(`registry.json == {"schema_version": 1, "models": {}}`), 사용자가 특정 캐릭터·몬스터·NPC용 리깅 `.glb`를 선택 적용하고 싶을 때만 아래 개발 도구로 사전 경량 변환(`1,000~2,500` tris + `128×128` RGBA PNG + 크기/발바닥 `Y=0` 정규화 + 리깅/애니메이션 클립 보존, 임시 스테이징 `--verify` 통과 후 원자적 교체)을 실행합니다.
```bash
# 1) 선택 등록 및 무결성 검증(--verify): role은 player | monster | npc
PYTHONPATH=src python3 tools/import_glb.py \
  --input /path/to/highpoly_model.glb \
  --role monster --id goblin_warlord \
  --target-tris 1800 --tex-size 128 --facing-yaw 0 --verify

# 2) 등록 해제 (절차적 모델로 즉시 원복)
PYTHONPATH=src python3 tools/import_glb.py --remove --role monster --id goblin_warlord
```
- `tools/import_glb.py`는 순수 Python stdlib + `Pillow`만으로 동작하며(`numpy` 미사용), Blender가 설치된 환경에서는 `--backend auto|blender`로 QEM 가속을 선택 사용할 수 있습니다.

### 자체 도트 픽셀아트 아이콘 생성·검증 CLI (`tools/generate_icons.py`, 개발환경 전용)
외부 Aseprite 의존성 없이 순수 Python + `Pillow`만으로(`numpy` 미사용) 결정적(deterministic) 도트 픽셀아트 아틀라스(`32×32 px` 원본, `1024×512 px` RGBA — `465` 고유 + `8` 별칭 = `473` 레지스트리 엔트리, 여유 `47`슬롯)와 다중 해상도 앱 아이콘(`packaging/icon.ico`, `16/32/48/256 px` RGBA PNG-in-ICO)을 생성·검증합니다.
```bash
# 1) 전체 아틀라스(atlas.png/registry.json), 앱 아이콘(packaging/icon.ico) 빌드 + 콘택트 시트 프리뷰 생성
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 tools/generate_icons.py --build --preview

# 2) 무결성·누락·고아·중복·결정성 검증 (CI/리뷰 필수)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -W error::DeprecationWarning tools/generate_icons.py --check

# 3) 프리뷰 콘택트 시트만 재생성 (docs/design/icon_previews/*.png)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 tools/generate_icons.py --preview

# 4) 단일 배치만 메모리 검증 및 프리뷰 생성 (<preview-dir>/<batch>.png만 출력, 공유 atlas.png/registry.json/icon.ico 무변경; 배치: equipment | resources | consumables | world_items | skills_status | ui_tier2)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 tools/generate_icons.py --only equipment --check --preview

# 5) 임시 디렉터리 합성 파이프라인 셀프 테스트 (리포지토리 파일 무변경)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 tools/generate_icons.py --self-test-pipeline
```
- 선택 경로 오버라이드 플래그: `--icons-dir <path>`(기본 `src/voxel_frontier/data/icons`), `--ico-path <path>`(기본 `packaging/icon.ico`), `--preview-dir <path>`(기본 `docs/design/icon_previews`).
- `--only`는 `--build`와 함께 사용할 수 없으며, 공유 `atlas.png`/`registry.json`/`icon.ico`를 덮어쓰지 않습니다.
- 런타임(`src/voxel_frontier/render/icon_loader.py`)은 `atlas.png` + `registry.json`만 읽어 최근접 필터링(`filtering=None`, Panda3D `FT_nearest`) 텍스처로 캐싱하며, 아이콘·번들 누락/손상 또는 심볼릭 링크·경로 탈출 감지 시 fail-closed 방식으로 `None`을 반환해 기존 색상 스와치로 폴백합니다.

### 단위/통합 및 E2E 테스트 실행
```bash
# 전체 테스트 (총 57 모듈, 888 수집 항목: 기존 + M1~M5 + G1~G5 + S1~S4 + Turn 4~9/12 + Meta-Audit #1 회귀 + v0.8.0 Phase 1~4 + 아이콘 파이프라인 + UI/VFX Phase A~C 회귀 + tests/e2e/)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider

# 빠른 단위/통합 테스트 전용 (E2E 제외)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider --ignore=tests/e2e

# v0.8.0 확장(Phase 1~4), Turn 12 및 Meta-Audit #1 감사 회귀 스위트
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider tests/test_v080_phase1.py tests/test_v080_phase2.py tests/test_glb_pipeline.py tests/test_v080_phase4_hud.py tests/test_turn12_audit_regressions.py tests/test_meta_audit_1_regressions.py

# 그래픽·물리 업그레이드(G1~G5 + Final F18 Tier 5) 단위 및 E2E 스위트
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider tests/test_g1_physics_and_mesher.py tests/test_g2_kinetic_dynamics.py tests/test_g3_graphics_shaders.py tests/test_g4_entities_and_vfx.py tests/test_g5_camera_hud_smoke.py tests/test_gfx_phys_tier5_hardening.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider tests/e2e/test_gfx_phys_tier1.py tests/e2e/test_gfx_phys_tier2.py tests/e2e/test_gfx_phys_tier3.py tests/e2e/test_gfx_phys_tier4.py

# 거점·도로·다리·포탈·상점·안전지대(S1~S4 + Final F16 Tier 5) 단위 및 E2E 스위트
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider tests/test_s1_settlements_worldgen.py tests/test_s2_gameplay_economy_safezone.py tests/test_s3_render_settlements_npcs.py tests/test_s4_hud_modals_app_smoke.py tests/test_settlement_tier5_hardening.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider tests/e2e/test_settlement_tier1.py tests/e2e/test_settlement_tier2.py tests/e2e/test_settlement_tier3.py tests/e2e/test_settlement_tier4.py

# 정적 컴파일, 격리 자가진단(--self-check) 및 무결성/보안/스텁 검사
PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests packaging tools
VOXEL_FRONTIER_HOME=/tmp/vf-selfcheck PYTHONPATH=src python3 -m voxel_frontier --self-check
# 기대 출력: self-check OK: i18n=1282 wavs=31 atlas=76923 bytes models=0 frozen=False (saves/ 미생성)
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider tests/e2e/test_content_integrity.py tests/e2e/test_contracts_and_security.py tests/e2e/test_presentation_stubs.py
```

## 5. 로컬 패키징 및 CI/CD 릴리스
### 로컬 휠 빌드
```bash
python3 -m pip wheel --no-deps -w dist .
# 또는 build 패키지 설치 환경에서 sdist + wheel 동시 생성
python3 -m pip install build
python3 -m build --outdir dist
```
- `pyproject.toml`은 PEP 639 `license = "Apache-2.0"` 및 `[build-system].requires = ["setuptools>=77.0"]`를 사용합니다.
- 생성된 `dist/voxel_frontier-<version>-py3-none-any.whl`에 `voxel_frontier/data/i18n/ko.json`, `voxel_frontier/data/models/registry.json`, `voxel_frontier/data/icons/atlas.png`, `voxel_frontier/data/icons/registry.json`이 함께 포함됩니다(`pyproject.toml` `[tool.setuptools.package-data]`: `"data/i18n/*.json"`, `"data/models/*.json"`, `"data/icons/*.json"`, `"data/icons/*.png"`).

### GitLab CI/CD 파이프라인 (`.gitlab-ci.yml`)
1. `test_headless` (`test`): `requirements-dev.txt` 설치 → `python -m compileall -q src tests packaging tools` → `pytest -v --junitxml=report.xml` 및 JUnit 아티팩트 업로드.
2. `smoke_offscreen` (`smoke`): `xvfb` + `fonts-noto-cjk` 설치 → `VOXEL_FRONTIER_HOME` 격리 + `--demo-phase23 --no-save` 오프스크린 렌더링 → `test -s ci_smoke.png` 검증 및 아티팩트 보관(14일).
3. `build_package` (`build`): 태그 빌드 시 `CI_COMMIT_TAG == v<pyproject.toml version>` 일치 검증 후 `python -m build`로 `dist/` 아티팩트 생성(30일).
4. `release_tag` (`release`): 시맨틱 버전 태그(`vX.Y.Z`)가 `pyproject.toml` 버전과 일치할 때 `release-cli`로 GitLab Release 자동 생성.

```bash
# 현재 저장소는 GitHub(origin)에 연결되어 있으며, GitLab 미러링 시 아래처럼 태그 푸시 가능
git tag v0.9.0
git push gitlab main --tags
```

### Windows 데스크톱 앱 빌드 (PyInstaller) & GitHub Actions CI/CD → Release
- 진입점 래퍼: `packaging/pyinstaller_entry.py` (`ursina`/`panda3d` import **이전** `sys.frozen` stdio 보정 + 심볼릭 링크 거부 회전 로그 초기화)
- 빌드 스펙: `voxel_frontier.spec` (`--onedir`, `upx=False`, `console=False`, `tkinter`/`numpy` 제외, `ursina`/`panda3d`/`gltf`/`direct`/`data/i18n`/`data/models`/`data/icons` 번들링 및 `packaging/icon.ico` 자동 연결)
- GitHub Actions 워크플로: `.github/workflows/windows-release.yml` (모든 액션 **Node 24 호환 40자리 전체 커밋 SHA 핀닝**)
  1. `test` (`ubuntu-latest`): `compileall -q src tests packaging tools` + `pytest -v` (JUnit 리포트 업로드)
  2. `smoke` (`ubuntu-latest`): `VOXEL_FRONTIER_HOME` 격리 + `xvfb-run` `--no-save` 오프스크린 스모크 + `test -s ci_smoke.png` 검증 (`ci_smoke.png` 업로드)
  3. `build-windows` (`windows-latest`): 태그 푸시 시 `REF_NAME == v<pyproject.toml version>` 일치 검증 → PyInstaller로 `dist/VoxelFrontier/` 빌드 → `VoxelFrontier.exe` 및 `ko.json` 확인 → 임시 `VOXEL_FRONTIER_HOME`에서 `VoxelFrontier.exe --self-check` 결정론적 실행 검증(종료 코드 `0`, `logs/voxel_frontier.log` `self-check OK`, `models=0`, 오류/트레이스백/`saves/` 부재) → `LICENSE`/`README.md`/`CHANGELOG.md` 동봉 → 최상위 `VoxelFrontier/` 폴더를 포함한 `VoxelFrontier-<version>-windows-x64.zip` + 엔트리 검증 + `.sha256` 생성 및 아티팩트 업로드(30일)
  4. `release` (`ubuntu-latest`): `vX.Y.Z` 태그 푸시 시 `gh release create`(또는 재실행 시 `--clobber` 업로드)로 GitHub Release 자동 발행

```powershell
# Windows 로컬 직접 빌드 예시
python -m pip install -r requirements.txt "pyinstaller>=6.10.0"
pyinstaller --noconfirm --clean voxel_frontier.spec
# 창 없이 번들 import/i18n/에셋/모델 레지스트리/시뮬레이션 1틱 자가진단:
.\dist\VoxelFrontier\VoxelFrontier.exe --self-check
# 실행 디버깅(콘솔 창 표시)이 필요할 때:
$env:VF_BUILD_CONSOLE="1"; pyinstaller --noconfirm --clean voxel_frontier.spec
```

```bash
# GitHub Release 발행 (pyproject.toml 버전과 일치하는 태그를 main 반영 후 푸시)
git tag -a v0.9.0 -m "Release v0.9.0"
git push origin v0.9.0
```
- **참고 (오류 로그·대화상자 폴백)**: 로그는 `<runtime_root>/logs/voxel_frontier.log`(`RotatingFileHandler`, `2 MB × 3` 백업, 심볼릭 링크 거부)에 기록됩니다. 번들 실행(`sys.frozen`, `win32`) 중 대화형 모드에서 치명적 오류 발생 시 `tkinter` 대신 `ctypes.windll.user32.MessageBoxW`로 예외 클래스명과 로그 경로만 안내하고 종료 코드 `1`을 반환하며, `--smoke-frames`/`--self-check` 실행 시에는 대화상자를 억제합니다.
- **참고 (압축 구조)**: `VoxelFrontier-<version>-windows-x64.zip`은 단일 루트 폴더 `VoxelFrontier/` 아래에 실행 파일과 `_internal/`을 담아 배포합니다.
- **참고**: `packaging/icon.ico`(`16/32/48/256 px` RGBA PNG-in-ICO)는 `tools/generate_icons.py --build`로 생성되어 저장소에 포함되어 있으며, `voxel_frontier.spec`이 자동으로 앱 아이콘으로 번들링합니다.

## 6. 환경별 주의 사항
- **한글 폰트 및 경로**: `render/ui_theme.py`가 후보 폰트를 순차 검증하고 실패 시 로그 경고 후 기본 폰트로 폴백합니다(Windows 10/11 기본 `C:/Windows/Fonts/malgun.ttf`). 텍스처/오디오/스크린샷 경로는 모두 Panda3D `Filename.fromOsSpecific()`으로 변환해 한글 경로를 안전하게 처리합니다.
- **오디오 장치 없는 Linux VM**: `audio/synth.py`의 WAV 생성은 항상 성공하며, `audio_player.py`는 오디오 장치 초기화 실패 시 예외 없이 무음 모드로 전환합니다.
- **일시정지 설정**: 게임 내 `Esc` 메뉴에서 음소거, `효과음`/`배경음` 볼륨, `그래픽 품질`(`높음`/`보통` — 구름 그림자·바이옴 부유 입자·물리 VFX 밀도 실시간 조절), `전체화면`, `FPS 표시`(기본 `OFF`), `조작키 안내`를 조정할 수 있습니다.
- **인라인 셰이더 & PyInstaller 호환**: GLSL 130 지형/수면 셰이더는 `render/shaders.py` 내부 문자열 상수로 포함되고 접지 그림자·비네트는 순수 PIL 인메모리 생성되므로 `voxel_frontier.spec`에 추가 `datas` 파일이 필요하지 않으며 `numpy` 의존성 없이 동작합니다.
- **고해상도/DPI**: 기본 창 해상도는 `1280×720`이며, 줌은 마우스 휠(`[12.0, 38.0]`)로 부드럽게 보간 조정합니다.
