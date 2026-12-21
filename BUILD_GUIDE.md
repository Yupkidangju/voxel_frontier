# 복셀 프론티어 (Voxel Frontier) — 빌드 및 실행 가이드 (`BUILD_GUIDE.md`)

> 문서 버전: `0.4.0` | 기준 문서: `spec.md`, `.gitlab-ci.yml`

## 1. 사전 요구 사항
- Python `3.11+` (검증 환경: `3.12.16`)
- OS: Windows 10/11, macOS 12+, Ubuntu 22.04/24.04+
- OpenGL 3.0+ 호환 GPU 또는 소프트웨어 OpenGL(`llvmpipe` + `xvfb-run`, Linux 헤드리스 검증용)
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
  2. 개발 체크아웃 루트 (`spec.md` 존재 시)
  3. 휠 설치형 실행 시 OS 사용자 데이터 디렉터리 (`%LOCALAPPDATA%/voxel_frontier`, `~/Library/Application Support/voxel_frontier`, `$XDG_DATA_HOME/voxel_frontier` 또는 `~/.local/share/voxel_frontier`)
- 세이브 경로: `<runtime_root>/saves/<slot_id>/` (`meta.json`, `player.json`, `world_delta.json`, 스키마 `v3`)
- 생성 캐시 경로: `<runtime_root>/.cache/audio/*.wav`, `<runtime_root>/.cache/voxel_atlas.png`

## 4. 실행 명령
### 일반 데스크톱 실행
```bash
PYTHONPATH=src python3 -m voxel_frontier
```
(편집 가능/휠 설치 시: `voxel-frontier` 또는 `python3 -m voxel_frontier`)

### 원격/헤드리스 오프스크린 스모크 실행 (Linux)
```bash
xvfb-run -a -s "-screen 0 1280x720x24" env PYTHONPATH=src LIBGL_ALWAYS_SOFTWARE=1 python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --screenshot /tmp/vf_smoke.png
```

### 단위/통합 테스트 실행
```bash
PYTHONPATH=src pytest -v
```

## 5. 로컬 패키징 및 CI/CD 릴리스
### 로컬 휠 빌드
```bash
python3 -m pip wheel --no-deps -w dist .
# 또는 build 패키지 설치 환경에서 sdist + wheel 동시 생성
python3 -m pip install build
python3 -m build --outdir dist
```
생성된 `dist/voxel_frontier-<version>-py3-none-any.whl`에 `voxel_frontier/data/i18n/ko.json`이 포함됩니다(`pyproject.toml` `[tool.setuptools.package-data]`).

### GitLab CI/CD 파이프라인 (`.gitlab-ci.yml`)
1. `test_headless` (`test`): `requirements-dev.txt` 설치 후 `pytest -v --junitxml=report.xml` 실행 및 JUnit 리포트 아티팩트 업로드.
2. `smoke_offscreen` (`smoke`): `xvfb` + `fonts-noto-cjk` 설치 후 `--demo-phase23` 오프스크린 렌더링 및 `ci_smoke.png` 아티팩트 보관(14일).
3. `build_package` (`build`): `python -m build`로 `dist/` 아티팩트 생성(30일).
4. `release_tag` (`release`): 시맨틱 버전 태그(`vX.Y.Z`) 푸시 시 `release-cli`로 GitLab Release 자동 생성.

```bash
# 현재 저장소는 GitHub(origin)에 연결되어 있으며, GitLab 미러링 시 아래처럼 태그 푸시 가능
git tag v0.4.0
git push gitlab main --tags
```

## 6. 환경별 주의 사항
- **한글 폰트**: Panda3D/Ursina에서 `.ttc` 폰트가 환경에 따라 로딩 실패할 수 있습니다. `render/ui_theme.py`가 후보 폰트를 순차 검증하고 실패 시 콘솔에 경고 로그를 출력한 뒤 기본 폰트로 폴백합니다.
- **오디오 장치 없는 Linux VM**: `audio/synth.py`의 WAV 생성은 항상 성공하며, `audio_player.py`는 오디오 장치 초기화 실패 시 예외 없이 무음 모드로 전환합니다.
- **일시정지 음소거**: 게임 내 `Esc` 메뉴에서 오디오 음소거를 토글할 수 있습니다.
- **고해상도/DPI**: 기본 창 해상도는 `1280×720`이며, 줌은 마우스 휠(`[12.0, 38.0]`)로 조정합니다.
