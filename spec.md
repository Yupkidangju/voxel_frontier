# 복셀 프론티어 (Voxel Frontier) — 마스터 명세서 (`spec.md`)

> 문서 버전: `0.7.1` + `v0.8.0` `[Unreleased]` (Phases 1~4 구현 완료, `ADR-015`~`ADR-018`) | 작성일: `2026-12-21` (최신 동기화: `2026-12-29`) | 언어: 한국어 (`ko`)
> 준수 기준: `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`  
> 표기 규칙: 사용자 인터뷰로 확정된 항목은 **확정**, 에이전트가 보완한 기본값은 **[Assumption]** 으로 표기합니다.

---

## 1. 문서 운영 규칙
- 본 문서는 제품 목표, 범위, 계약(타입·데이터·수식·상태 전이), 검증 기준의 단일 기준(Source of Truth)입니다.
- 코드 변경으로 계약이나 로드맵이 달라지면 동일 작업 단위 내에서 본 문서와 `designs.md`, `DESIGN_DECISIONS.md`, `CHANGELOG.md`를 함께 갱신합니다.
- 모든 코어 게임 로직(`core/`, `world/`, `game/`, `data/`, `audio/`)은 렌더링 엔진(`ursina`, `panda3d`, `direct`)을 import 하지 않아야 합니다.

## 2. 프로젝트 식별 정보
- **프로젝트명 [Assumption]**: 복셀 프론티어 (`Voxel Frontier`)
- **패키지 경로**: `src/voxel_frontier` (`58` `.py` 모듈, `ko.json`·`registry.json` 포함 `60`, `42,244` LOC; 외부 개발 CLI `tools/import_glb.py` `2,875` LOC)
- **버전**: `0.7.1` (배포 안정판) + `v0.8.0` `[Unreleased]` (Phases 1~4 구현 완료, 독립 D3D 감사 승인 전 버전 `0.7.1` 유지)
- **런타임**: Python `3.11+` (검증 환경: `3.12.16`)
- **플랫폼**: 데스크톱 (Windows / macOS / Linux; Windows 배포판 PyInstaller `--onedir` + 원격 Linux 검증은 `xvfb-run` 오프스크린 포함)
- **기본 언어**: 한국어 (`ko`), 문자열 테이블 분리(`data/i18n/ko.json`, `1,260`키)로 다국어 확장 가능

## 3. 목표 및 성공 기준

### 3.1 최종 목표 (전체 비전)
Ursina(Panda3D) 기반 2.5D 쿼터뷰 직교 카메라와 진짜 3D 복셀 청크 메시를 이용해, 무한 절차적 월드(들판·강·숲·바위/설산·고대 수정지대)를 탐험하며 블록 채굴·건축·제작·핵&슬래시 전투·낮/밤 거점 습격·바이옴 보스 토벌·증표 제단·개척 마일스톤·농사·요리·낚시·함정·수송 장치까지 유기적으로 즐기는 싱글플레이 생존 액션 게임.

### 3.2 Phase 1~4, 유기적 연결성, 그래픽·물리, 거점 및 `v0.8.0` 5배 확장 핵심 성공 기준
1. **무한 청크 월드 & GLSL 130 표현**: 시드 기반으로 산·들·강·숲·설산·수정지대 4대 바이옴이 생성되고, 청크(`16×16×48`, `40` `BlockId`)는 노출면 컬링 + 코너 AO + 하늘/수관 그림자 + 바이옴 틴트 + 수심/해안 인코딩 + 자발광 + 약초 교차 쿼드로 메싱된다. 인라인 GLSL 130 지형/수면 셰이더(구형 GPU/스텁 자동 폴백), 선형 안개 `(56.0, 118.0)`, 2차 감쇠 점광원 `(1.0, 0.08, 0.028)`으로 렌더링된다.
2. **블록 지형 변형 & 건축**: 마우스 직교 레이캐스트로 지형 블록(`40`종)·구조물(`40`종)·작물(`6`종)·(나룻배/낚싯대 시) 수면을 정확히 피킹해 채굴/철거/배치(`Tab`/`B` 고스트 프리뷰 + 효과 범위 링)할 수 있다. 보관함 철거 시 내부 아이템은 모두 드랍된다.
3. **스프링 쿼터뷰 직교 카메라**: `Orthographic` 카메라가 지수 감쇠 추종 + 속도/탈것 룩어헤드(`snap=True` 즉시 바이패스), `Q`/`E` 90도 단위 회전, 부드러운 휠 줌(`[12.0, 38.0]`), 대시/치명타/보스 FOV 연출, 착지 수직 딥, 방향성 트라우마 제곱 쉐이크를 제공한다.
4. **핵&슬래시 전투 · 상태이상 · 3단계 리쉬 & 성장**: `7`종 무기군 + `7`슬롯 장비(`10`종 3피스 세트) + 3타 콤보, 무적 대시(`Shift`), `15`종 액티브 스킬 중 `4`슬롯(`R`/`V`/`C`/`X`, `K` 로드아웃), `9`종 공용 상태이상, `40`종 몬스터/보스(일반 `24` + 중간보스 `8` + 레어보스 `5` + 메인보스 `3`, 혼합 부하 편대·3단계 리쉬/원점복귀/원거리 디스폰·`MAX_ACTIVE_MOBS=36`), 운동학 물리·탄도·관성 수레/나룻배·`12`종 낚시가 동작한다.
5. **제작·생존·사망/부활**: `I` 또는 `7`종 제작대 `F` 연동 인벤토리/제작 패널(`8`제작대 `11`카테고리 탭·검색·페이지네이션, `285` 레시피, `7`슬롯 장비·세트 효과·확장 스탯, `54`칸 필터/정렬/병합 백팩)과 `STORAGE` 패널(`36`칸 보관함 + `54`칸 백팩 + `백팩 모두 넣기`)을 제공하며, HP/스태미나/허기 및 소프트코어 묘비 드랍·모닥불/여관 부활이 작동한다.
6. **멀티 슬롯 델타 저장 (`v4`, `v1~v3` 무손실 마이그레이션)**: 월드 생성·불러오기·자동 저장(`60s`)·수동 저장(`F5`)이 2단계 3파일 원자적 교체(`.tmp` `fsync → os.replace`), 심볼릭 링크 차단, 손상/변조 데이터 상한 검증(`elite_camps` `256` 상한·`status_effects` 정제 포함)과 함께 동작한다.
7. **절차적 에셋 · `128×128` 텍스처 · Opt-in `.glb` · 한국어 UI**: `SYNTH_VERSION=3` `29` WAV, `ATLAS_VERSION=4` (`8×8` `512×512` RGBA) + `128×128` 캐릭터/몬스터/NPC 텍스처, Opt-in `tools/import_glb.py` + `render/model_loader.py`(기본 `data/models/registry.json == {}` 번들 `.glb` `0`건), 한국어 UI(`1,260`키, 약어 충돌 `0`, 정상 프레임 `.text` 쓰기 `0`)가 연동된다.
8. **자동 검증**: 헤드리스 `pytest` 전체 테스트(`tests/test_v080_phase1.py`, `test_v080_phase2.py`, `test_glb_pipeline.py`, `test_v080_phase4_hud.py` 포함), `compileall`, `--self-check`(`models=0`), `xvfb-run --no-save` 오프스크린 스모크, 휠 패키징 검증.

## 4. 비목표 (Non-Goals)
- 멀티플레이 / LAN 협동 / 원격 서버 연동 (싱글플레이 전용)
- 전기 회로(레드스톤식 논리 게이트)·컨베이어 자동 분류 시스템
- 갈증 및 바이옴 체온 기반 하드코어 생존 페널티
- 런타임 외부 3D/음원 네트워크 다운로드 의존성 (기본 배포판은 100% 절차적 생성; `.glb`는 개발환경 CLI `tools/import_glb.py`를 통한 Opt-in 선택 등록 전용)

## 5. 확정 핵심 결정 (Frozen Decisions)

| 영역 | 결정 내용 | 출처 |
|---|---|---|
| 렌더링 엔진 | Ursina (Panda3D 기반), 3D 복셀 메시 + 조명 | 인터뷰 확정 |
| 카메라 | 쿼터뷰 직교(Orthographic) + `Q`/`E` 90° 스냅 회전 + 휠 줌 | 인터뷰 확정 |
| 월드 구조 | 청크 기반 무한 절차적 월드 (`16×16×48`, 시드 기반) | 인터뷰 확정 |
| 지형 변형 | 모든 지형 블록(`40`종) 자유 채굴/설치 + 구조물(`40`종) 배치 병행 | 인터뷰 확정 + `v0.8.0` 확장 |
| 핵심 루프 | 탐험·채집·건축 + 낮/밤 거점 습격 + 40종 몬스터(중간보스 8·레어보스 5·메인보스 3) + 증표 제단 + 개척 마일스톤 + 거점/도로/다리/포탈/상점 경제/안전지대 | 인터뷰 확정 + `v0.5.0`/`v0.7.0`/`v0.8.0` 확장 |
| 전투/성장 | `7`종 무기군·`7`슬롯 장비(`10`종 세트)·`9`상태이상 + 3타 콤보 + 무적 대시 + `15`종 스킬 중 `4`슬롯(`R/V/C/X`, `K` 모달) + 레벨업 | 인터뷰 확정 + `v0.8.0` 확장 |
| 조작 전환 | 1~9 핫바 + `Tab`/`B` 건축 고스트 프리뷰 ON/OFF + `Space` 점프 / `Shift` 대시 / `F` 상호작용 / `J` 마일스톤 / `K` 스킬 로드아웃 | 인터뷰 확정 + `v0.5.0`/`v0.8.0` 확장 |
| 생존 스탯 | `HP` + `Stamina` + `Hunger` (갈증·체온 제외) | 인터뷰 확정 |
| 아트/조명 | 선명한 판타지 복셀, `ATLAS_VERSION=4`(`8×8` `512×512`), `128×128` 캐릭터/몬스터/NPC 텍스처 통일, Opt-in `.glb` 인프라(기본 `{}`), GLSL 130 셰이더, 선형 안개 `(56, 118)`, 2차 감쇠 점광원 | 인터뷰 확정 + `v0.5.0`~`v0.8.0` 확장 |
| 바이옴/보스 | 4대 바이옴 + 일반 `24` + 중간보스 `8` + 레어보스 `5` + 메인보스 `3` + 제단 `3`종 | 인터뷰 확정 + `v0.5.0`/`v0.8.0` 확장 |
| 확장 콘텐츠 | `6`작물·`36`요리·`28`연금·`12`낚시·관성 수레/나룻배·웨이포인트·`5`함정·`4`포탑·`4`바이옴 유적·장비 강화·마일스톤 `8`종·거점/도로/다리/포탈/상점(`374`판매 제로-차익거래)·14점 안전지대 | 인터뷰 확정 + `v0.5.0`~`v0.8.0` 확장 |
| 저장 방식 | 싱글플레이 + 다중 월드 슬롯 로컬 델타 JSON 저장 (`schema_version: 4`, `v1~v3 → v4` 무손실 마이그레이션, `54`배낭/`36`상자/`7`슬롯/`elite_camps` 포함) | 인터뷰 확정 + `v0.8.0` 확장 |
| 언어/오디오 | 한국어 기본 UI(`i18n/ko.json`, `1,260`키) + 절차적 WAV `29`종(`SYNTH_VERSION=3`, `EventKind=34` 유지) | 인터뷰 확정 + `v0.5.0`~`v0.8.0` 확장 |
| 사망 페널티 | 소프트 코어 (장비·레벨·증표·`gold` 면제, `resource`/`block`/`food` 35% 묘비 드랍, 모닥불/여관/스폰 부활) | 인터뷰 확정 |
| 개발 단계 | Phase 1~4 → Turn 1~11 감사(`v0.7.1` 최종 승인) → `v0.8.0`(`[Unreleased]`) Phases 1~4 구현 완료 (`docs/design/v0.8.0_expansion_spec.md`, `ADR-015`~`ADR-018`) | 인터뷰 확정 |
| 타이틀/폰트 [Assumption] | `복셀 프론티어`, 시스템 한글 폰트 자동 탐색(`Noto Sans CJK KR` 등) | 보완 |

## 6. 기술 스택 및 아키텍처 원칙
- **언어/패키지**: Python 3.12 (`>=3.11`), `ursina`, `panda3d`, `pillow` (런타임), `pytest` (`requirements-dev.txt` / `.[dev]`) — `src/` 내 `numpy` 영구 금지. `pyproject.toml`은 `license = "Apache-2.0"` 및 `requires = ["setuptools>=77.0"]`를 사용.
- **의존성 방향 (단방향 비순환 DAG)**:
  `app.py` → `render/*` → `game/simulation.py` → `game/{persistence,landmarks,lifestyle,defense,transport,bosses,milestones,economy,settlements_runtime,status}.py` (비순환 서브모듈) → `game/{combat,inventory,crafting,day_night,entities,save_store}.py` → `world/{generator,chunk,mesher,physics,settlements}.py` → `core/*` ← `data/catalog/*`, `audio/*`
- **헤드리스 불변식**: `core/`, `world/`, `game/`, `data/`, `audio/`는 `ursina`, `panda3d`, `direct`를 import 할 수 없다(AST 테스트로 강제).
- **고정 틱 시뮬레이션**: `SimulationEngine.step(dt, inp)`는 `dt`를 `[0.0, 0.05]`로 클램프하고 순수 데이터 상태를 갱신한 뒤 `GameEvent` 리스트를 반환한다.
- **단일 진실 원천**: 블록(`40`), 구조물(`40`), 아이템(`380`), 레시피(`285`), 몬스터/보스(`40`), 스킬(`15`), 상태이상(`9`), 세트(`10`), 작물(`6`), 낚시(`12`), 바이옴(`4`), `UPGRADE_COSTS`, `MAX_UPGRADE_LEVEL=5`, `MILESTONES`(`8`)는 `src/voxel_frontier/data/catalog/` 패키지(`12`모듈, `__init__.py` 100% 재수출)에만 정의한다.
- **런타임 데이터 경로**: `core/config.py:resolve_runtime_root()`가 `VOXEL_FRONTIER_HOME` 환경변수 → 개발 리포 루트(`not sys.frozen` 및 `spec.md` 존재 시) → OS 사용자 데이터 디렉터리 순으로 단일 해석한다. `logs/` 디렉터리와 `voxel_frontier.log`는 심볼릭 링크 거부 및 경로 경계 검사 후 `RotatingFileHandler(maxBytes=2_000_000, backupCount=3, encoding="utf-8")`로 기록한다.

## 7. 런타임 및 실행 파이프라인
1. 진입점: `python -m voxel_frontier` (`src/voxel_frontier/__main__.py` → `app.main()`), 설치형 `voxel-frontier`, Windows 번들 `packaging/pyinstaller_entry.py`
2. 초기화 순서:
   - Windows 번들(`packaging/pyinstaller_entry.py`)은 `from voxel_frontier.app import main`(및 `ursina`/`panda3d` import) **이전**에 `sys.frozen` stdio 보정(`os.devnull`)과 심볼릭 링크·경계 검사가 적용된 회전 로그 파일(`<runtime_root>/logs/voxel_frontier.log`) 구성을 먼저 완료해 import 단계 오류 유실을 차단한다.
   - `app.main()`도 `sys.frozen` 시 `_ensure_stdio_streams()` 호출 후 `resolve_runtime_root()`로 런타임 경로 준비 및 `RotatingFileHandler` 기반 로깅을 구성한다.
   - `--self-check` 플래그 지정 시 창 생성 없이 번들 import(`ursina`, `panda3d`, `PIL`, `pyperclip`, `screeninfo`, `voxel_frontier`), `load_i18n("ko")`, 아틀라스/오디오 생성, `SimulationEngine` 1틱 실행, `saves/` 미생성을 검증해 `self-check OK` 로그를 남기고 종료 코드 `0`을 반환한다(오류 시 대화상자 없이 `1` 반환).
   - `--no-save` 플래그(또는 `main()`/`VoxelFrontierApp.__init__()` 모두 `smoke_frames > 0` 기본값) 시 `SaveStore` 미초기화(`saves/` 미생성)
   - `data/i18n/ko.json` 로드 (언어 코드 패턴·경계 검증)
   - 절차적 텍스처 아틀라스(`ATLAS_VERSION=3`, `32×32×2` `voxel_atlas.png`) 및 절차적 WAV(`SYNTH_VERSION=3`, 멀티바 BGM `6` + SFX `23` = `29`트랙) 생성·자체 검증
   - Ursina 앱 생성(`window.fps_counter.enabled = False`) + 직교 카메라(`clip_plane_near=-80.0`, `clip_plane_far=220.0`, 제로-롤 명시 회전 `rotation=(35.2644°, cam_yaw, 0.0)`, 스프링 추종·부드러운 FOV·평행이동 전용 트라우마 쉐이크) 설정 + GLSL 130 셰이더(폴백 안전) + 한글 폰트 적용 + `HudController` `15`개 확장 콜백(`on_graphics_quality`, `on_shop_buy`, `on_shop_sell`, `on_portal_travel`, `on_inn_rest` 포함) 연결
   - 메인 메뉴 화면 표시 (`title_screen`)
3. 월드 진입 시:
   - `SaveStore`로 슬롯 메타·플레이어·델타 로드(또는 신규 생성 / `--no-save` 인메모리 `WorldMeta`, 손상/심볼릭 링크 차단 시 오류 SFX + 토스트 안내)
   - `SimulationEngine` 인스턴스화 + 초기 청크(`LOAD_RADIUS=3`) 생성 + 지형 안전 유적 랜드마크 배치
   - `_victory_shown`을 로드된 3대 보스 처치 상태로 초기화, 카메라/FX/큐 상태 초기화
   - 카메라 스냅 + `VoxelWorldRenderer.sync(sim, initial_burst=True)` + `audio.set_ambient(sim.active_ambient_track())`
4. 프레임 루프:
   - 카메라 갱신(`_update_camera(dt)`, 1프레임 지연 제거) → 입력 수집 → 직교 마우스 수평면(`y = p.y + 0.9`) 전투 조준 + 로드 전용 블록 피킹(`compute_ortho_ray_origin`, 구조물/작물/조건부 수면) → 시각 `self.cam_yaw` 기반 `InputState` 생성
   - `inp.interact_pressed` 시 `step()` 직전에 `sim.nearest_interactable()`로 예비 시설 탭(`pending_station_tab`)을 확보하고, `step()` 이후 `_station_tab_from_events(events)`가 일치하면 우선 사용(`pending_station_tab`은 폴백)
   - `SimulationEngine.step(dt, inp)` 실행 → `events` 반환 + `sim.consume_physics_cues()` 드레인(틱당 상한 `64`) → `entity_renderer.handle_events(events)` / `entity_renderer.handle_physics_cues(cues, world=sim.world)` & `app._dispatch_events(events)`(`34`종 `EventKind` 전수 처리 + 방향성 트라우마 쉐이크 + 거리 감쇠 오디오) & `app._handle_physics_cues(cues, dt)`(착지 딥 + 기존 `29` WAV 감쇠 재사용)
   - 모드 전이 시 입력 버퍼(`_edges`) 초기화, 시설 `F` 연동 `open_inventory(initial_category=..., sim=sim)`, `PLAYING` 중 동적 앰비언트 갱신(볼륨 dirty-check), `world_renderer.cam_yaw`/`hud.cam_yaw` 동기화 후 `world_renderer.sync(sim)` / `entity_renderer.sync(sim, dt, tb, pb)` / `hud.update_hud(sim, dt)`(dirty-check, 방사형 비네트, 미니맵 시야 화살표 포함)
   - `not no_save and sim.should_autosave()` 시 자동 저장(`60.0s`)
   - 스모크 종료 시 실엔진 Ursina 카메라 불변식(4방향 제로-롤, `clip_near < 0`, `clip_far >= 200`, `WASD` 일치, 구름 비차폐) 검증 + `Filename.fromOsSpecific()` 스크린샷 저장 및 반환 `bool` 검증(실패 시 종료 코드 `1`)

## 8. 디렉터리 구조

```text
voxel_frontier/
├── spec.md
├── designs.md
├── DESIGN_DECISIONS.md
├── BUILD_GUIDE.md
├── audit_roadmap.md
├── IMPLEMENTATION_SUMMARY.md
├── CHANGELOG.md
├── LESSONS_LEARNED.md            # 신규: 회고 및 엔지니어링 교훈
├── SECURITY.md                   # 신규: 보안 모델·경계·잔여 리스크
├── README.md
├── LICENSE
├── voxel_frontier.spec           # PyInstaller --onedir Windows 빌드 스펙
├── .github/workflows/
│   └── windows-release.yml       # GitHub Actions (Node 24 SHA 핀닝, test → smoke → build-windows(--self-check, VoxelFrontier/ ZIP, 태그-버전 검증) → release)
├── .gitlab-ci.yml                # GitLab CI/CD (test_headless → smoke_offscreen → build_package → release_tag)
├── packaging/
│   └── pyinstaller_entry.py      # Windows 번들 진입점 (import 이전 stdio·회전 파일 로깅 부트스트랩)
├── pyproject.toml                # PEP 639 license="Apache-2.0", setuptools>=77.0
├── requirements.txt              # 런타임 의존성 전용
├── requirements-dev.txt          # 개발/테스트 의존성 (pytest)
├── tools/
│   └── import_glb.py             # 개발환경 전용 Opt-in 100만+ 폴리곤 .glb 변환 CLI (2,875 LOC, 순수 Python+Pillow, numpy 미사용)
├── docs/
│   ├── design/
│   │   └── v0.8.0_expansion_spec.md # v0.8.0 5배 확장·리쉬 AI·Opt-in .glb 마스터 설계 명세
│   └── audit/
│       ├── audit_report_1.md ~ audit_report_11.md # Turn 1~11 독립 감사 리포트 (v0.7.1 최종 승인 PASS)
├── saves/                        # 런타임 생성 월드 슬롯 (gitignore)
├── logs/                         # 런타임 회전 로그 (심볼릭 링크 거부, gitignore)
├── .cache/                       # 런타임 생성 오디오/아틀라스 캐시 (gitignore)
├── src/
│   └── voxel_frontier/           # 58개 .py 모듈 (ko.json·registry.json 포함 60, 42,244 LOC)
│       ├── __init__.py
│       ├── __main__.py
│       ├── app.py                # Ursina 엔트리포인트, 34 EventKind, 4스킬 R/V/C/X·K 모달·7슬롯 해제·7제작대 탭·--self-check models=0
│       ├── core/
│       │   ├── __init__.py
│       │   ├── config.py         # VOXEL_FRONTIER_HOME / sys.frozen / OS 사용자 데이터 경로 해석
│       │   ├── math_utils.py     # 결정론적 2D 노이즈, blake2b 시드 해시, 직교 레이 원점, 벡터/각도 헬퍼
│       │   ├── types.py          # BlockId(40), StatusEffectId(9)/StatusEffectInstance, EQUIP_SLOTS(7), INVENTORY_SIZE=54, CHEST_SIZE=36, v4, MAX_ACTIVE_MOBS=36
│       │   └── events.py         # EventKind(str, Enum) 34종 및 GameEvent / make_event
│       ├── data/
│       │   ├── __init__.py
│       │   ├── catalog/          # 단일 진실 원천 패키지 (12모듈, 기존 catalog.py 100% 재수출)
│       │   │   ├── __init__.py
│       │   │   ├── blocks.py     # 40 BlockDef, ATLAS_GRID=8 TILE_*, 40 SURFACE_MATERIALS
│       │   │   ├── enemies.py    # 40 EnemyDef (24일반/8중간/5레어/3메인보스, 리쉬/부하 편대) + 40 MOB_PHYSICS
│       │   │   ├── i18n.py       # load_i18n/tr (../i18n 경계·심링크 검증)
│       │   │   ├── items_consumables.py # 100 소비품 (31요리/24연금/9스킬서/5미끼/10화살·폭탄 등)
│       │   │   ├── items_equipment.py   # 120 7슬롯 장비 + 10종 3피스 SET_BONUSES + UPGRADE_COSTS
│       │   │   ├── items_gathering.py   # 115 채집/광석/주괴/약초/작물/어종/전리품 + CROPS(6) + FISHING_LOOT_TABLE(12)
│       │   │   ├── items_structures.py  # 40 STRUCTURES + 45 구조물·탈것·증표 아이템
│       │   │   ├── milestones.py # 4 BIOMES + 8 MILESTONES + STARTER_HOTBAR
│       │   │   ├── recipes.py    # 8 제작대 × 285 RECIPES (엄격 비순환 DAG)
│       │   │   ├── skills.py     # 15 SKILLS + DEFAULT_UNLOCKED_SKILLS/DEFAULT_EQUIPPED_SKILLS
│       │   │   └── status_effects.py # 9 StatusEffectDef (STATUS_EFFECTS)
│       │   ├── i18n/
│       │   │   └── ko.json       # 한국어 UI 문자열 테이블 (1,260키, 약어 충돌 0건)
│       │   └── models/
│       │       └── registry.json # Opt-in .glb 레지스트리 (초기 {"schema_version": 1, "models": {}}, 번들 .glb 0건)
│       ├── world/
│       │   ├── __init__.py
│       │   ├── generator.py      # 무한 바이옴/광석(8신규)/원목(3신규)/약초(8신규) + sample_column() 비트 동일 유지
│       │   ├── chunk.py          # Chunk 캐시, 4종 원목 인식, SEC-F008 보호 블록 델타 필터
│       │   ├── mesher.py         # ATLAS_GRID=8, 40블록, 약초 교차 쿼드(16v/8t), Panda3D 전면 와인딩
│       │   ├── physics.py        # 복셀 AABB 충돌, 수면 부력, 로드 전용 DDA 레이캐스트
│       │   └── settlements.py    # 결정론적 SettlementPlan(LRU-32), 거점/A* 도로/아치형 다리/안전지대
│       ├── game/
│       │   ├── __init__.py
│       │   ├── entities.py       # PlayerState(스킬 로드아웃/상태이상/보스 처치), MonsterEntity(home_pos/ai_state/tier/camp_id), CropState(6종)
│       │   ├── inventory.py      # EquipmentMap(7슬롯+"armor"↔"body"), 54배낭/36상자, 정렬/병합/필터, 10세트 보너스
│       │   ├── crafting.py       # 8 제작대 can_craft, CraftAvailability, 원자적 롤백 execute_craft
│       │   ├── combat.py         # 15스킬 execute_skill, 7무기군, 화살통/마도서, 치명/흡혈/반사
│       │   ├── day_night.py      # DayNightClock to_dict/from_dict, advance_to_morning()
│       │   ├── economy.py        # 2계층 제로-차익거래(22구매/374판매/6보호, 중앙 마진 1.2800), verify_zero_arbitrage()
│       │   ├── save_store.py     # 2단계 3파일 원자적 커밋, 심볼릭 링크·손상 JSON·meta.slot_id 방어
│       │   ├── persistence.py    # 스키마 v4 내보내기/복원, v1~v3 → v4 무손실 마이그레이션, elite_camps(256 상한)
│       │   ├── landmarks.py      # 4바이옴 유적 (4종 원목 인식)
│       │   ├── lifestyle.py      # 6작물, 12어종 낚시, 100소비품(스킬서 9·미끼 5·상태 정화)
│       │   ├── defense.py        # 4포탑, 5함정, 철문/강화성벽, 로드 청크 가드
│       │   ├── transport.py      # 공유 _teleport_player_to(), 관성 수레/나룻배, 탈것 회수, 웨이포인트
│       │   ├── bosses.py         # 40몬스터/16보스, 3단계 리쉬/부하 편대/디스폰/elite_camps, MAX_ACTIVE_MOBS=36, 14점 안전지대
│       │   ├── milestones.py     # 개척 마일스톤 8종 평가 및 보상
│       │   ├── settlements_runtime.py # 우호 NPC, 포탈, 여관 휴식(부정 상태 정화)
│       │   ├── status.py         # 9종 공용 상태이상 엔진(DoT/보스 면역/보호막/정화/직렬화 정제)
│       │   └── simulation.py     # 코디네이터 (1,927 LOC) + Lv3/4/6 자동 해금·4스킬·7슬롯 스탯 캐시
│       ├── audio/
│       │   ├── __init__.py
│       │   └── synth.py          # SYNTH_VERSION=3 순수 Python WAV 29종 (멀티바 BGM 6 + SFX 23)
│       └── render/
│           ├── __init__.py
│           ├── atlas.py          # ATLAS_VERSION=4 (8×8 512×512) + 128×128 캐릭터 텍스처 + PIL 그림자/비네트
│           ├── shaders.py        # 인라인 GLSL 130 지형·수면 셰이더 + 폴백 헬퍼
│           ├── mesh_builders.py  # 40몬스터(중간보스 왕관/레어보스 링)·영웅·5역할 NPC + 128×128 텍스처
│           ├── model_loader.py   # Opt-in .glb 지연 로더·심링크/경계/SHA-256 검증·클립 매핑·0ms 폴백
│           ├── vfx.py            # 엔티티 풀링 기반 바운스 3D 파편·슬래시·충격파·예고 링·PhysicsCue VFX
│           ├── ui_theme.py       # 시맨틱/거점/보스 티어/상태이상/미니맵 정예·레어보스 토큰 및 한글 폰트 로더
│           ├── world_renderer.py # 40구조물·settlement_nodes·6슬롯 PointLight·double_sided=False 청크·셰이더/입자
│           ├── entity_renderer.py# 40몬스터·5역할 NPC·Opt-in try_build_glb_rig() 훅·절차적 폴백·플로팅 텍스트 풀
│           ├── audio_player.py   # set_ambient/stop_ambient(60Hz setVolume dirty-check), SFX/BGM 채널
│           └── hud.py            # 7슬롯 장비·54배낭·36상자·8제작대 11탭/검색·상점 필터·4스킬바·show_skills·상태이상 바·보스 티어/호위 바·미니맵 정예 핍
└── tests/                        # 53 테스트 모듈, 840 수집 항목 (기존 + M1~M5 + G1~G5 + S1~S4 + Turn 4~9 + v0.8.0 Phase 1~4 + e2e)
    ├── test_world_generation.py ... test_turn9_audit_regressions.py
    ├── test_v080_phase1.py       # v0.8.0 Phase 1 기반·7슬롯·9상태이상·v4 마이그레이션·3단계 리쉬
    ├── test_v080_phase2.py       # v0.8.0 Phase 2 380아이템·285레시피·제로차익·15스킬·40몬스터/16보스
    ├── test_glb_pipeline.py      # v0.8.0 Phase 3 tools/import_glb.py·model_loader.py·128×128 통일·빈 레지스트리
    ├── test_v080_phase4_hud.py   # v0.8.0 Phase 4 UI/HUD 개편·K 스킬 모달·0회 dirty-check·_click_kw
    └── e2e/                      # Tier 1~4(기존 + gfx-phys-v1 + settlement), 콘텐츠 무결성, 계약/AST 보안, 렌더 스텁
```

## 9. 핵심 동작 정의 및 상태 전이

### 9.1 게임 상태 (`GameMode`) 및 오버레이
```text
TITLE <-> WORLD_SELECT (Esc / 뒤로)
WORLD_SELECT -> PLAYING (새 월드 생성 Enter / 불러오기)
PLAYING <-> PAUSED (Esc; _keybinds_open 시 Esc로 show_paused 복귀)
PLAYING <-> INVENTORY (I 또는 시설 F -> 매칭 탭 오픈)
PLAYING <-> STORAGE (F on chest)
PLAYING <-> WAYPOINT (F on waypoint_obelisk)
PLAYING <-> SHOP (F on city shop/shopkeeper; Esc 닫기)
PLAYING <-> PORTAL (F on city/village portal/portal_keeper; Esc 닫기)
PLAYING <-> INN (F on city/village/roadside inn/innkeeper; Esc 닫기)
PLAYING <-> MILESTONES 오버레이 (J; Esc로 닫기)
PLAYING -> VICTORY 모달 (3대 보스 전원 처치 1회; 계속 탐험하기)
PLAYING -> DEAD (hp <= 0) -> PLAYING (Respawn 버튼)
PAUSED -> TITLE (저장 시도 → 상태/오디오 초기화 → 타이틀)
```

### 9.2 조작 키 매핑
| 입력 | 동작 | 비고 |
|---|---|---|
| `W/A/S/D` | 카메라 기준 수평 이동 | 90° 회전에 맞춰 방향 벡터 변환 (탈것 탑승 시 주행/항해) |
| `Space` | 점프 | 지상 또는 코요테 타임(`0.10s`) 내 |
| `Shift` | 회피 대시 | 무적 `0.24s`, 스태미나 `22`, 쿨타임 `0.65s` |
| `Q` / `E` | 카메라 -90° / +90° 스냅 회전 | 보간 `0.18s` |
| `마우스 휠` | 직교 카메라 줌 | `fov ∈ [12.0, 38.0]` |
| `1`~`9` | 핫바 슬롯 선택 | 0~8 인덱스 |
| `좌클릭` | 현재 슬롯 사용 | 무기=공격(`weapon_axe`는 전방 몬스터 근접 우선·비전투 목재/구조물 벌목), 도구=채굴/경작/낚시, 씨앗=파종, 토템=소환, 탈것=배치, 블록/건물=배치(건축 모드 시) |
| `우클릭` | 보조 동작 | 블록/건물=빠른 배치, 음식/물약=섭취, 무기=강공격(스태미나 `18`, `1.55x`) |
| `Tab` / `B` | 건축 고스트 프리뷰 모드 토글 | `build_mode` ON/OFF + 범위 링 |
| `T` | 건축물 90° 회전 (`build_rotation`) | `build_mode` 시 적용 |
| `R` / `V` / `C` | 액티브 스킬 1 / 2 / 3 | `whirlwind` / `ground_slam` / `vital_surge` (HUD 버튼 클릭 가능) |
| `F` | 상호작용 | 도시 상점/상인(`SHOP`)·도시/마을 포탈/관리인(`PORTAL`)·여관/여관 주인(`INN`)·도시 공용 제작 시설·우호 NPC 대화 / 낚아올리기/하차/묘비 회수/탑승/작물 수확/모닥불(최초 점화+회복+부활 지정)/시설 **해당 제작 탭 바로 열기**/보관함/웨이포인트/제단 안치/문 토글 |
| `X` | 근처/탑승 탈것 회수 | 반경 `6.0` 내 배치·탑승 중인 `minecart`/`rowboat` 원자적 회수 (탈것 근접 시 HUD `[X] 회수` 힌트 표시) |
| `I` | 인벤토리/8탭 제작/강화 패널 토글 | |
| `J` | 개척 마일스톤 & 보스·제단 진행 패널 토글 | `PLAYING` 중 오버레이 |
| `M` | 미니맵 확장 토글 | |
| `F5` | 즉시 수동 저장 | 토스트 메시지 표시 (`--no-save` 시 건너뜀) |
| `Esc` | 열린 패널(`SHOP`/`PORTAL`/`INN`/`INVENTORY`/`STORAGE`/`WAYPOINT`)/조작키/마일스톤 닫기 또는 일시정지 | `WORLD_SELECT`에서는 `TITLE` 복귀 |

### 9.3 낮/밤 주기 및 습격 규칙
- `DAY_CYCLE_SECONDS = 360.0` (시작값 `time_of_day = 0.15`, 1일차 밝은 아침)
- 구간: `DAY [0.00, 0.55)`, `DUSK [0.55, 0.65)`, `NIGHT [0.65, 0.90)`, `DAWN [0.90, 1.00)`.
- 해질녘 경고: `DUSK` 진입 시 일차당 1회 `EventKind.DUSK_WARNING`(`dusk_warned_today` 영속화) 발생.
- 습격 트리거 플래그: `raid_pending = (phase == NIGHT and not raid_spawned_today)` (`day_night_state`에 영속화되어 야간 리로드 악용 방지)
  - 1일차 밤: `2`마리(`slime` 1, `goblin` 1)
  - `n`일차 밤(`n >= 2`): `raid_count = min(10, 2 + n)` (`goblin`, `wolf`, `n>=3` 시 `rock_golem`, **`n>=4` 시 `crystal_wisp` 합류(6일차+ 2마리)**)
  - 스폰 거리: 플레이어 또는 활성 모닥불 기준 `[14.0, 21.0]` 블록 외곽 지상 표면(수면 타일 회피 재샘플링 및 안전 지상 폴백, 실제 스폰 수 기준 `RAID_START` 발행).
  - **새벽 철수**: `NIGHT → DAWN` 전환 시 비보스 습격자를 철수시키되 소환 보스는 유지한다.

## 10. 시스템별 상세 명세
- **월드/청크**: `CHUNK_SIZE=16`, `WORLD_HEIGHT=48`, `SEA_LEVEL=14`, `LOAD_RADIUS=3`, `UNLOAD_RADIUS=4`. 신규 청크 로드 시 인접 4청크(`cx±1`, `cz±1`)를 `dirty=True`로 표시한다. `WorldMap.get_terrain_surface_y()`는 `LEAVES`/`WOOD_LOG`를 건너뛰고, `WorldMap.get_water_surface_y()`는 `WATER_SURFACE_OFFSET=0.84` 기준 수면 높이를 반환한다.
- **물리 · 운동학 & 레이캐스트**: 플레이어 충돌 박스 `width=0.62`, `height=1.75`. `move_and_collide_detailed`는 고속 대시 서브스테핑과 `wood_stairs` 전용 자동 스텝업(1블록 `STONE` 벽 차단 유지)을 지원한다. 표면 마찰 해제 감속(`SURFACE_MATERIALS`), `0.12s` 점프 버퍼, 가변 점프 컷(`vel.y <= 4.2`), 아르키메데스 스프링 감쇠 부력(`compute_submersion`, `sample_water_wave`), 무피해 착지 충격 텔레메트리(`land_impact`)를 제공하며 첫 틱 지상 이동 `6.0 ±5%` 및 `dt=0.01` `2.0x` 버프 비율 계약을 보존한다. 직교 마우스 레이 원점은 `compute_ortho_ray_origin(...)`으로 계산하며, `raycast_voxel`은 `extra_targets`(`structures | crops`) 및 `include_water=True`를 지원한다.
- **채집/채굴/보존**: 반경 `6.0` 블록 내 DDA 레이캐스트, `equipment["tool"]` 폴백(`effective_tool()`), 사거리 초과 시 잔류 `mining_*` 상태 초기화. `BRIDGE_PLANK`는 파괴 시 `bridge_plank`×1을 드랍해 `craft_bridge` 판자 무한 복사 루프를 차단한다.
- **제작**: 기본 제작 + 반경 `4.5` 블록 내 `is_station=True` 구조물(`workbench`→`gear`, `furnace`→`smelt`, `cooking_pot`→`cook`, `alchemy_bench`→`alchemy`) 연동. 공간 부족(`toast.inv_full`) 시 원본 슬롯 배치를 100% 보존한다.
- **방어 포탑·벽·문**: `arrow_turret`은 로드된 청크 내에서 반경 `9.0` 블록 내 적대 몬스터에게 `raycast_voxel` LOS 확인 후 `1.35s` 주기로 **고정 피해 `18`**(`apply_defense=False`) 사격(언로드 청크 포탑·함정 휴면 및 미로드 투사체 즉시 정리). `DESTRUCTIBLE_DEFENSE_TYPES = {"wood_door", "wood_wall", "stone_wall"}`는 실시간 `StructureInstance.hp`로 적 공격 피해를 입는다(`structure_damaged`).
- **보관함(`chest`)**: 인스턴스당 `18`슬롯(`chests[struct_id]`). `deposit_all_to_chest()`는 백팩(`hotbar`·장착 슬롯 제외)만 일괄 이동하며 결과 건수/잔여 칸/`chest_full` 상태를 반환한다. 철거 시 내부 아이템 전량 드랍 및 고아 키 정리.
- **모닥불(`campfire`)**: 신규 배치 시 미활성(`activated=False`)으로 놓이며, 최초 `F` 상호작용 시 점화(`activated=True`)·`respawn_anchor` 지정과 함께 **1회 한정 즉시 회복(`HP +20`, `toast.campfire_healed`)**을 제공한다(이후 `F`는 부활 지점 갱신 `toast.campfire_set`, 반경 `4.5` 온기 `+2.2 HP/s`). 철거 시 앵커 자동 복구.
- **사망/부활**: 장착 슬롯, 레벨/XP, `potion`/`seed`/`structure`/`vehicle`/`summon`/장비 및 **`kind == "trophy"`(보스 증표)**는 보존. `ItemDef.kind ∈ {"resource", "block", "food"}` 및 `quantity >= 2` 스택의 `floor(qty * 0.35)`(최소 `1`)만 `gravestone`에 보관하고 `respawn_anchor`로 부활한다. 사망 상태(`DEAD` 또는 `hp <= 0.0`)에서는 자동저장을 건너뛰고, `hp <= 0.0` 스냅샷 복원 시 `GameMode.DEAD`를 유지하며 웨이포인트·포탈·상점·여관 호출을 일관 거부해 2중 사망 페널티를 원천 차단한다.
- **탈것 회수**: 배치된 `minecart`/`rowboat`는 반경 `VEHICLE_RECLAIM_RANGE=6.0` 내(또는 탑승 중)에서 `reclaim_vehicle()`로 원자적 회수(`toast.inv_full` 시 엔티티 보존).
- **거점·도로·다리 (`world/settlements.py`)**: 시작 도시(`start_city`, `dist 22..30`, 스폰 보호 구역 `x ∈ [-12, 18], z ∈ [-5, 17]` 제외, 건조 강둑 완전 접지 진입로·환영 이정표 보호), 링 1 마을 2곳(`dist 92..130`), 링 2 변경 도시 1곳 + 마을 2곳(`dist 175..235`), 길가 여관 `2~4`곳(4방위 3폭 입구 개방)을 밀집 방지 최소 거리(`150/85/45/60`, 안전지대 `+6.0`)로 결정론적 배치한다. MST + 루프 6블록 A* 도로(2D 4-인접 `|dy| ≤ 1` 완화, `+4` 머리 위 여유)와 강바닥 접지 교각·나룻배 통항(`y=15, 16`) 아치형 `BRIDGE_PLANK` 다리를 생성한다.
- **포탈·상점 경제·여관·14점 안전지대**: 도시·마을 무료 포탈(`0G`, `1.5s` 쿨타임, `list_waypoints()` 분리), 도시 상점(`PlayerState.gold=50`, `MAX_GOLD=1_000_000_000`, 구매 22/판매 73/보호 6, 수학적 제로-차익거래, `cur_gold + revenue > MAX_GOLD` 초과 판매 미소비 거부, 사망 시 골드 보존), 여관 무료 회복·귀환지 지정·아침 스킵 및 야간(`NIGHT`) 안전지대 대피 시 그날 새벽 습격 생존·무피해 보상 및 새벽 임박(`tod >= 0.87`) 유예 스폰 차단, 14개 경로 안전지대 봉쇄(스폰·습격·보스·어그로·경계·공격/스킬·피해·투사체 2D 선분-원 차단·포탑·함정·공성), 거점/다리/환영 이정표 보호 블록(`is_protected_block`) 채굴·배치·경작·델타 덮어쓰기 차단, 안전지대 아사 HP 클램프 및 화로 회복(`+1.2 HP/s`, `|dy| <= 4.0`), 유적 6블록 회피를 적용한다.

## 11. 경계 타입 및 계약 (`core/types.py`, `core/events.py`)

```python
CURRENT_SCHEMA_VERSION: int = 3
MAX_DAY_NUMBER: int = 1_000_000

class GameMode(str, Enum):
    TITLE = "title"; WORLD_SELECT = "world_select"; PLAYING = "playing"
    PAUSED = "paused"; INVENTORY = "inventory"; STORAGE = "storage"
    WAYPOINT = "waypoint"; SHOP = "shop"; PORTAL = "portal"; INN = "inn"
    DEAD = "dead"

class DayPhase(str, Enum):
    DAY = "day"; DUSK = "dusk"; NIGHT = "night"; DAWN = "dawn"

class BiomeId(str, Enum):
    MEADOW_RIVER = "meadow_river"; FOREST = "forest"
    ROCK_SNOW_MOUNTAIN = "rock_snow_mountain"; ANCIENT_CRYSTAL = "ancient_crystal"

class BlockId(IntEnum):
    AIR = 0; GRASS = 1; DIRT = 2; STONE = 3; SAND = 4; WATER = 5; SNOW = 6
    WOOD_LOG = 7; LEAVES = 8; PLANKS = 9; COBBLESTONE = 10
    COAL_ORE = 11; COPPER_ORE = 12; IRON_ORE = 13; CRYSTAL_ORE = 14
    CRYSTAL_BLOCK = 15; SLATE_STONE = 16; FLOWER_PATCH = 17
    BERRY_BUSH = 18; FARMLAND = 19; BRIDGE_PLANK = 20

# StructureInstance.structure_type (20종):
# campfire, workbench, furnace, chest, torch, wood_wall, stone_wall, wood_door,
# wood_stairs, arrow_turret, alchemy_bench, farmland_plot, cooking_pot,
# spike_trap, slow_trap, rail_track, waypoint_obelisk,
# forest_pedestal, mountain_pedestal, crystal_pedestal

# EventKind(str, Enum) — 34종:
# 기존 24: attack_swing, block_broken, block_placed, boss_aoe, boss_defeated,
#          boss_spawn, crop_harvest, dash, door_toggle, fishing_bite, fishing_cast,
#          fishing_catch, hit, level_up, pickup, player_dead, player_hurt, raid_start,
#          skill_cast, teleport, toast, trap_trigger, turret_shot, vehicle_toggle
# 신규 10: consume, gravestone_recovered, starvation_warning, dusk_warning,
#          craft_done, upgrade_done, milestone_completed, trophy_placed,
#          structure_damaged, vehicle_reclaimed
```

### 11.1 주요 브리지/API 시그니처 (`simulation.py` 및 공용 모듈)
- Frozen 조회 데이터클래스: `UpgradeInfo`, `InteractPrompt`, `BossStatus`, `MilestoneStatus`, `CraftAvailability`
- `SimulationEngine` 핵심/확장 메서드:
  - `step(dt: float, inp: InputState) -> list[GameEvent]`
  - `consume_pending_events() -> list[GameEvent]`
  - `emit_physics_cue(cue: PhysicsCue) -> None` (틱당 `MAX_PHYSICS_CUES_PER_TICK=64` 상한, fail-closed 정규화)
  - `consume_physics_cues() -> list[PhysicsCue]`
  - `craft_item(recipe_id: str, count: int = 1) -> ActionResult`
  - `craft_availability(recipe: RecipeDef) -> CraftAvailability`
  - `upgrade_gear(slot_key: str) -> ActionResult`
  - `upgrade_info(slot_key: str) -> UpgradeInfo`
  - `can_place_active_at(block_pos, target_pos=None) -> bool`
  - `active_boss(max_dist: float = 60.0) -> MonsterEntity | None`
  - `nearest_interactable(max_dist: float = 4.2) -> InteractPrompt | None`
  - `nearest_biome_direction(biome_id: str | BiomeId) -> tuple[float, float, float] | None`
  - `boss_progress() -> list[BossStatus]`
  - `milestone_progress() -> list[MilestoneStatus]`
  - `trophy_buff_summary() -> dict[str, float]`
  - `effective_weapon_id() -> str | None`, `effective_tool() -> tuple[float, str]`, `effective_max_hp() -> float`
  - `deposit_all_to_chest(chest_id: str) -> ActionResult`
  - `nearest_reclaimable_vehicle(max_dist: float = VEHICLE_RECLAIM_RANGE) -> str | None`
  - `reclaim_vehicle(vehicle_id: str) -> ActionResult`
  - `teleport_to_waypoint(struct_id: str) -> tuple[ActionResult, list[GameEvent]]`
  - `respawn_player() -> ActionResult`
  - `active_ambient_track() -> str`
  - `safe_zone_at(x: float | None = None, z: float | None = None) -> SettlementRecord | None`, `is_in_safe_zone(x=None, z=None) -> bool`, `current_settlement() -> SettlementRecord | None`
  - `list_settlements() -> list[SettlementSummary]`, `nearest_settlement(kind: str | None = None) -> SettlementSummary | None`
  - `list_portals() -> list[PortalInfo]`, `teleport_to_portal(settlement_id: str) -> tuple[ActionResult, list[GameEvent]]`
  - `shop_catalog() -> list[ShopEntry]`, `shop_sell_price(item_id: str) -> int`, `shop_buy(item_id: str, qty: int = 1) -> tuple[ActionResult, list[GameEvent]]`, `shop_sell(item_id: str, qty: int = 1) -> tuple[ActionResult, list[GameEvent]]`
  - `rest_at_inn(settlement_id: str | None = None, *, advance_to_morning: bool = False) -> tuple[ActionResult, list[GameEvent]]`
- 거점·경제 데이터클래스 및 `SettlementPlan` 조회 8종: `ShopEntry`, `PortalInfo`, `SettlementSummary`, `NpcEntity`, `SettlementPlan.{safe_zone_at, is_in_safe_zone, is_protected_block, is_road_step, road_cell_kind, nearby_station_types, list_portal_settlements, nearest_settlement}`
- `InventoryState.unequip(slot_key: str) -> bool`, `swap_or_equip(source_container, index, ...) -> bool` (핫바 직접 장착 지원)
- `DayNightClock.to_dict() / from_dict(data) / advance_to_morning()`
- `WorldMap.get_terrain_surface_y(wx, wz) -> int`, `WorldMap.get_water_surface_y(wx, wy, wz) -> float | None`, `WorldMap.is_chunk_loaded_at(x, z) -> bool`, `WorldMap.is_solid_if_loaded(x, y, z) -> bool`, `WorldMap.is_water_if_loaded(x, y, z) -> bool`, `WorldMap.get_water_surface_y_if_loaded(wx, wy, wz) -> float | None`, `WorldMap.settlement_plan -> SettlementPlan`
- `move_and_collide_detailed(...) -> CollisionResult`, `compute_submersion(...) -> tuple[float, float | None]`, `sample_water_wave(wx, wz, t) -> tuple[float, float, float]`
- `build_npc_model(parent, npc, *, init_pos)`, `VoxelWorldRenderer.set_quality(level: str)`, `EntityRenderer.set_quality(level: str)`, `EntityRenderer.handle_physics_cues(cues, world=None)`, `HudController(..., on_graphics_quality=None, on_shop_buy=None, on_shop_sell=None, on_portal_travel=None, on_inn_rest=None)` / `set_graphics_quality_label(level: str)` / `show_shop(sim)` / `show_portal(sim)` / `show_inn(sim)`
- `SaveStore`: `list_slots()`, `create_world()`, `save_world()`, `load_world()`, `delete_world()`
- `resolve_runtime_root()`, `deterministic_seed()`, `compute_ortho_ray_origin()`

## 12. 영속성·설정·진행 정책
- 저장 위치: `<runtime_root>/saves/<slot_id>/` (로그: `<runtime_root>/logs/voxel_frontier.log`)
  - `meta.json` (`schema_version: 3`, `timespec="microseconds"`)
  - `player.json`: 위치, 스탯, `gold`(`0..1_000_000_000`, 신규 월드 `50` / 레거시 `v1–v3` 누락 시 `0`), `discovered_settlements`(신규 `["start_city"]` / 레거시 `[]`), 인벤토리 `27`, 핫바 `9`, 장착 `3`, 부활 앵커, `defeated_bosses`, `gear_upgrades`, 분리형 버프(`buff_attack_timer`, `buff_speed_timer`), `completed_milestones`, `discovered_landmarks`, 진행 통계 카운터 5종(`wood_gathered`, `metal_smelted`, `crops_harvested`, `fish_caught`, `raids_survived`)
  - `world_delta.json` (`schema_version: 3`): `deltas`, `structures`, `chests`, `gravestones`, `crops`, `vehicles`, `claimed_landmarks`, 확장 선택 필드(`day_night_state`, `drops`, `active_boss`, `riding_vehicle_id`) — `v1`/`v2`/기존 `v3` 로드 시 누락 필드는 안전 기본값으로 폴백. 복원 시 활성 보스가 안전지대 내부에 있으면 외곽으로 강제 재배치하고 일시 포탈/안전지대 타이머를 초기화한다.
- **2단계 3파일 원자적 커밋**: 사전 심볼릭 링크 검사(`.tmp` 포함) → `allow_nan=False` 사전 직렬화 → 3개 `.tmp` 작성/`fsync` → 순차 `os.replace()` (실패 시 미커밋 `.tmp` 정리).
- **손상/변조 복원 정책**: `persistence.py` 상한 검증(`_MAX_COORD_ABS=10_000_000`, `_MAX_DROP_TTL=180.0`, `_MAX_BUFF_MULT=5.0`, `_MAX_BUFF_TIMER=3600.0`, `_MAX_SKILL_CD=600.0`, `_MAX_STRUCT_HP=1_000_000`, `_MAX_LEVEL=1_000`, `_MAX_COUNTER=1_000_000_000`, `_MAX_BASE_STAT=100_000`, `_MAX_ID_LEN=64`).
- **잔여 한계**: 비보스 일반 습격자 개체 목록은 `WorldSnapshot` v3에 영속화하지 않습니다.

## 13. 확정 수식 (Formulas)
- **레벨업 필요 경험치**: `xp_to_next(lv) = 80 + (lv - 1) * 45 + (lv - 1) ** 2 * 10`
- **레벨업 성장**: `max_hp += 15`, `max_stamina += 8`, `base_attack += 2`, HP/스태미나 100% 회복
- **근접/원거리 데미지**: `raw = (base_attack + weapon_atk + trophy_atk) * combo_mult * attack_type_mult * buff_mult`; `final = max(1, round(raw * 100 / (100 + target_def)))` (플레이어 원거리 투사체는 대상 `defense` 적용; `arrow_turret`은 고정 피해 `18`)
- **3타 콤보 배율**: `combo_mult ∈ [1.0, 1.15, 1.45]`, 강공격 `attack_type_mult = 1.55`, 콤보 유지 시간 `0.65s`
- **스킬 수식**:
  - `whirlwind` (`R`): 반경 `3.2`, 배율 `1.8x`, 넉백 `4.5`, 스태미나 `25`, 쿨타임 `5.0s`
  - `ground_slam` (`V`): 반경 `3.8`, 배율 `2.3x`, 넉백 `7.5`, 스태미나 `32`, 쿨타임 `7.5s`
  - `vital_surge` (`C`): HP `+38% max_hp`, 5초간 이동/공격 버프 `1.20x`, 스태미나 `20`, 쿨타임 `12.0s`
- **증표 제단 가호 (`game/bosses.py`)**:
  - `forest_pedestal`: `max_hp +20`, `mountain_pedestal`: `defense +6`, `crystal_pedestal`: `attack +6`
  - 3종 모두 안치 시 챔피언 보너스: `max_hp +15, defense +4, attack +4` (합계 `+35 HP / +10 DEF / +10 ATK`)
- **허기 감소/회복**: 평소 `-0.22/s`, 대시 중 추가 `-0.08/s`. `hunger >= 60` 및 비전투 `5s` 시 HP `+1.0/s`. `hunger <= 0` 시 HP `-1.5/s` (하한 `5.0`, `15.0s` 간격 `starvation_warning`).
- **채굴 시간**: `mine_time = block_hardness / max(0.5, (tool_power + tool_upgrade_bonus) * affinity_mult)` (`tool_upgrade_bonus = 0.25 * lv`)
- **방어력 경감**: `damage_taken = max(1, round(enemy_atk * 100 / (100 + player_armor_def + trophy_def)))`
- **플래그 정의**: `near_workbench`/`near_furnace`/`near_cooking_pot`/`near_alchemy_bench` (`4.5` 블록), `is_invincible`, `can_jump`, `flawless_raid_clear`.

## 14. 실데이터 기준표 (`data/catalog.py` 검증 기준)

### 14.1 플레이어 기본값 및 요약 수량
`max_hp=100`, `max_stamina=100`, `max_hunger=100`, `base_attack=8`, `base_def=0`, `gold=50`, `move_speed=6.0`, `jump_velocity=8.4`, `gravity=24.0`, `dash_speed=16.5`, `dash_duration=0.20`, `dash_inv=0.24`, `dash_cost=22`, `dash_cd=0.65`, `pickup_radius=2.1`, `reach=6.0`.
시작 핫바: `wood_sword`×1, `wood_pickaxe`×1, `wood_axe`×1, `torch`×4, `berry`×6, `planks`×12, `campfire`×1.
카탈로그 총량: **블록 `21` · 구조물 `20` · 아이템 `79` · 레시피 `57` · 몬스터/보스 `8` · 스킬 `3` · 바이옴 `4` · 마일스톤 `8`**.

### 14.2 주요 블록 데이터
| ID | 이름 | solid | hardness | drop | tool |
|---|---|---:|---:|---|---|
| 1 | `grass` | True | 0.65 | `dirt` | none |
| 2 | `dirt` | True | 0.60 | `dirt` | none |
| 3 | `stone` | True | 1.40 | `cobblestone` | pickaxe |
| 4 | `sand` | True | 0.50 | `sand` | none |
| 5 | `water` | False | 999 | - | - |
| 6 | `snow` | True | 0.50 | `snow` | none |
| 7 | `wood_log` | True | 1.15 | `wood_log` | axe |
| 8 | `leaves` | True | 0.30 | `berry`(25%) / `wood_stick`(30%) | axe |
| 11 | `coal_ore` | True | 1.80 | `coal`×2 | pickaxe |
| 12 | `copper_ore` | True | 2.10 | `copper_ore`×1 | pickaxe |
| 13 | `iron_ore` | True | 2.50 | `iron_ore`×1 | pickaxe |
| 14 | `crystal_ore` | True | 3.00 | `crystal_shard`×1 | pickaxe |
| 18 | `berry_bush` | False | 0.35 | `berry`×2 + `wheat_seed`×1 (25%) | axe |
| 20 | `bridge_plank` | True | 0.70 | `bridge_plank`×1 (증식 방지) | axe |

### 14.3 주요 무기/도구·방어구·음식 밸런스
| item_id | 이름 | kind | atk/def | speed/power | 비고 |
|---|---|---|---:|---:|---|
| `wood_sword` | 목검 | `weapon_sword` | 10 | 0.32s | 시작 무기 |
| `stone_sword` | 석검 | `weapon_sword` | 16 | 0.32s | 작업대 |
| `copper_sword` | 구리 검 | `weapon_sword` | 22 | 0.31s | 중반 티어 |
| `iron_sword` | 철검 | `weapon_sword` | 28 | 0.30s | 작업대 |
| `crystal_sword` | 수정 대검 | `weapon_sword` | 42 | 0.31s | 작업대 |
| `wood_axe` | 나무 도끼 | `weapon_axe` | 12 | 0.46s | 벌목 `2.2x` |
| `wood_bow` | 목재 활 | `weapon_bow` | 13 | 0.52s | 스태미나 `8`, 방어력 적용 |
| `crystal_staff` | 수정 지팡이 | `weapon_staff` | 30 | 0.62s | 범위 `1.6`, 스태미나 `14`, 방어력 적용 |
| `wood_pickaxe` | 나무 곡괭이 | `tool_pickaxe` | 5 | 1.60 | 채굴 `2.5x` |
| `copper_pickaxe` | 구리 곡괭이 | `tool_pickaxe` | 8 | 2.75 | 중반 티어 (`copper_ingot×3, wood_stick×2`) |
| `iron_pickaxe` | 철 곡괭이 | `tool_pickaxe` | 9 | 3.20 | 채굴 `2.5x` |
| `copper_armor` | 구리 갑옷 | `armor` | DEF 17 | - | 중반 티어 (`copper_ingot×5, fiber×2`) |
| `iron_armor` | 철 갑옷 | `armor` | DEF 24 | - | 장착 슬롯 |
| `ration` | 비상 식량 | `food` | HP+24 / 허기+40 | - | `cooked_berry×1, slime_gel×1` (무버프) |

### 14.4 몬스터 데이터 (`data/catalog.py` 정확한 드랍률)
| enemy_id | 이름 | biome | HP | ATK | DEF | SPD | XP | 드랍 (`item, qty, prob`) |
|---|---|---|---:|---:|---:|---:|---:|---|
| `slime` | 초원 슬라임 | `meadow_river` | 32 | 7 | 2 | 2.8 | 18 | `slime_gel`×1 (**90%**), `berry`×1 (30%) |
| `goblin` | 숲 고블린 | `forest` | 48 | 11 | 5 | 4.2 | 28 | `wood_log`×1 (50%), `copper_ore`×1 (30%), **`coal`×1 (35%)** |
| `wolf` | 그림자 늑대 | `forest` | 42 | 13 | 4 | 5.4 | 32 | `raw_meat`×1 (**85%**), `fiber`×1 (**50%**) |
| `rock_golem` | 바위 골렘 | `rock_snow_mountain` | 95 | 18 | 14 | 2.5 | 55 | `cobblestone`×3 (100%), `iron_ore`×1 (**55%**) |
| `crystal_wisp` | 수정 정령 | `ancient_crystal` | 62 | 15 | 8 | 4.0 | 48 | `crystal_shard`×1 (**90%**) |
| `forest_guardian` | 숲의 수호자 | `forest` (보스) | 680 | 24 | 12 | 3.4 | 320 | `forest_trophy`×1 (100%), `crystal_shard`×4 (100%), `iron_ingot`×4 (100%) |
| `mountain_golem_boss` | 산악 골렘 군주 | `rock_snow_mountain` (보스) | 950 | 32 | 20 | 2.9 | 450 | `mountain_trophy`×1 (100%), `iron_ingot`×8 (100%), `crystal_shard`×5 (100%) |
| `crystal_lord` | 고대 수정 군주 | `ancient_crystal` (보스) | 1200 | 36 | 18 | 4.2 | 620 | `crystal_trophy`×1 (100%), `crystal_shard`×12 (100%) |

### 14.5 개척 마일스톤 8종 (`MILESTONES`)
| ID | 조건 카운터 | 목표 | 보상 XP | 추가 보상 |
|---|---|---:|---:|---|
| `first_timber` | `wood_gathered` | 5 | 40 | `torch`×4 |
| `base_camp` | `base_stations_placed` (`campfire`/`workbench`) | 1 | 60 | `berry`×6 |
| `metal_age` | `metal_smelted` | 3 | 90 | `coal`×6 |
| `homestead` | `max(crops_harvested, fish_caught)` | 2 | 100 | `wheat_seed`×4 |
| `night_watch` | `raids_survived` | 1 | 120 | `hp_potion`×2 |
| `ruin_seeker` | `landmarks_discovered` | 1 | 140 | `ration`×2 |
| `wayfarer` | `waypoints_placed` | 2 | 160 | `power_elixir`×1 |
| `frontier_champion` | `bosses_defeated` | 3 | 350 | `crystal_shard`×10 |

### 14.6 거점 규격 및 도시 상점 경제 요약 (`world/settlements.py`, `game/economy.py`)
| 구분 | 크기 / 안전지대 반경 | 포함 시설 및 NPC |
|---|---|---|
| 도시 (`city`, 2+) | `25×25` (`footprint_r=12`) / `safe_r=18.0` | 광장, 포탈(`has_portal=True`), 상점(`has_shop=True`), 여관(`has_inn=True`), 공용 제작 구역(4종 스테이션), 민가 2채, 성벽/성문/등불 / `shopkeeper`, `innkeeper`, `portal_keeper`, `guard`, `villager` |
| 마을 (`village`, 4+) | `17×17` (`footprint_r=8`) / `safe_r=14.0` | 광장, 포탈(`has_portal=True`), 여관(`has_inn=True`), 민가 2채 (상점 없음) / `innkeeper`, `villager` |
| 길가 여관 (`inn`, 2~4) | `11×11` (`footprint_r=5`) / `safe_r=10.0` | 여관 본채(`has_inn=True`), 이정표 (포탈·상점 없음, 도로 중심선 `<= 12`블록) / `innkeeper` |
- **상점 경제 (`game/economy.py`)**: 구매 `22`종(채집 재료 `15` + 기초 소비품 `7`), 판매 `73`종(제작품 원재료 대비 중앙값 `+29%` 수익), 보호 `6`종(보스 증표·제단) 및 장착 장비 제외, 정확 유리수 기준 전 아이템/레시피/블록 최대 차익비 `61/87 ≈ 0.7011 < 1.0` (제로-차익거래).

## 15. 단계별 로드맵 및 Phase 2~4 / `v0.6.0` / `v0.7.0` 상세 계약

### Phase 1 (`v0.1.0`) — 코어 플레이어블
무한 청크(`16×16×48`, 4바이옴) + 코어 물리/채굴/건축 + 쿼터뷰 직교 카메라 + 4종 무기 콤보/대시/스킬 3종 + 몬스터 5종 + 낮/밤·습격 + 제작/용광로/보관함/방어 포탑 + 다중 슬롯 델타 저장 + 절차적 오디오 + 한국어 UI.

### Phase 2 (`v0.2.0`) — 생활·방어 확장
- **농사 (`CropState`)**: `hoe` 경작 → `wheat_seed` 파종. 성장률: 수원 `3.2/s`, 비수원 `1.4/s`, 낮 `1.2x`. 단계 수식: **`crop.stage = 3 if crop.growth >= 100.0 else min(3, int(crop.growth // 33.4))`** (`growth == 100.0` 도달 보장). 농지 철거 시 부유 고아 작물 정리. `stage == 3` 수확 시 `wheat`×2 + `wheat_seed`×2.
- **요리·연금**:
  - `cooking_pot`(`cook`): `cooked_meat`(HP+30/허기+44, 공격×1.18 35s), `cooked_fish`(HP+26/허기+38, 이속×1.15 30s), `bread`(HP+22/허기+42), `berry_jam`(HP+26/허기+32, 이속×1.20 30s), `hearty_stew`(HP+52/허기+70, 공격×1.25·이속×1.15 60s).
  - `alchemy_bench`(`alchemy`): `hp_potion`(HP+55), `stamina_potion`(기력+100, 이속×1.25 15s), `power_elixir`(공격×1.35 35s), 및 **`craft_crystal_sigil`**(`gear` 카테고리, `crystal_shard×8, iron_ingot×3`).
  - 분리형 버프 타이머: `buff_attack_timer`, `buff_speed_timer` (기존 `buff_timer` 프로퍼티 호환).
- **낚시 (`FishingState`)**: `waiting(2.8~5.5s) → bite(2.6s)` → `raw_fish`×1 + `+12 XP` (+20% 보너스).
- **함정**: `spike_trap`(반경 `0.95`, `0.90s` 주기 피해 `14`), `slow_trap`(반경 `1.25`, `1.8s` `0.42x` 감속).

### Phase 3 (`v0.3.0`) — 수송·보스 토벌
- **수송**: `rail_track`/`minecart`(`12.5 blocks/s`), `rowboat`(`10.5 blocks/s`), `X` 키 `reclaim_vehicle()`(반경 `6.0` 원자적 회수 + HUD `[X] 회수` 힌트), `waypoint_obelisk`(페이지네이션/바이옴/거리 표시).
- **3대 바이옴 보스**: `forest_guardian`, `mountain_golem_boss`, `crystal_lord` — 고유 바이옴 소환 공명(`+10% ATK 20s`, `+50 XP`, `crystal_shard×1`), 전원 처치 시 `VICTORY` 모달 1회 표시, 증표 제단 3종(`forest_pedestal`, `mountain_pedestal`, `crystal_pedestal`).
- **`flawless_raid_clear`**: 무피격 야간 생존 시 `+60 XP`, `ration`×1, `(iron_ingot if day<=1 else crystal_shard)`×1.

### Phase 4 (`v0.4.0`) + CI/CD (`c799600`) + 유기적 연결성 (`v0.5.0`)
- **4바이옴 유적 랜드마크 (`game/landmarks.py`)**: `LANDMARK_MIN_SPAWN_DIST=28.0`, `get_terrain_surface_y()` + 기둥 접지 + 상공 정화, 바이옴별 분리 전리품(`BIOME_LOOT_TABLES`: `meadow_river`/`forest`/`rock_snow_mountain`/`ancient_crystal`), 근접 발견(`LANDMARK_DISCOVERY_RADIUS=18.0`), `claimed_landmarks`.
- **장비 강화 (`+0 ~ +5`, `UPGRADE_COSTS`)**: `0→1` `copper_ingot×2`, `1→2` `iron_ingot×2`, `2→3` `iron_ingot×3 + coal×2`, `3→4` `crystal_shard×3 + iron_ingot×2`, `4→5` `crystal_shard×5 + iron_ingot×4`.
- **제작 카테고리 8탭**: `all | basic | station | build | smelt | cook | alchemy | gear` (`57` 레시피: `basic:9, station:6, build:15, smelt:2, cook:5, alchemy:3, gear:17`).
- **CI/CD 이중 파이프라인**:
  - `.gitlab-ci.yml`: `test_headless`(`compileall -q src tests packaging` + `pytest`) → `smoke_offscreen`(`--no-save` + `ci_smoke.png`) → `build_package`(태그-버전 일치 검증 + `python -m build`) → `release_tag`(태그-버전 일치 검증).
  - `.github/workflows/windows-release.yml` + `voxel_frontier.spec`: Node 24 SHA 핀닝, `test`(`compileall src tests packaging` + `pytest`) → `smoke`(`--no-save` + `ci_smoke.png`) → `build-windows`(태그-버전 일치 검증 + PyInstaller `--onedir` + `VoxelFrontier.exe --self-check` 결정론적 기동/로그 검증 + `VoxelFrontier/` 루트 포함 ZIP/`.sha256`) → `release`(`v*.*.*`).

### 그래픽 및 물리 표현 업그레이드 + Turn 4~6 감사 `PASS` (`v0.6.0`, G1~G5 + Final F18 + Turn 4~6)
- **G1 (코어 물리 · 재질 · 파동 · 메셔)**: `PhysicsCue`(10종)/`SurfaceMaterial`, `SURFACE_MATERIALS`/`MOB_PHYSICS`, `move_and_collide_detailed`(대시 서브스테핑·`wood_stairs` 스텝업), `compute_submersion`, `sample_water_wave`/`WATER_WAVE_PARAMS`, 메셔 하늘/수관 그림자·바이옴 틴트·수심/해안·자발광·풍부한 식생·LUT 최적화.
- **G2 (헤드리스 운동학 · 전투 · 탄도 · 드랍 · 탈것 · 낚시)**: `PhysicsCue` 큐(`64`/tick), 마찰 해제 감속·점프 버퍼·가변 점프·수면 부력, 질량/강인도 넉백·보스 AoE 예고, 포물선 활/바위·DDA 법선, 바운스/부유/유도 드랍, 관성 수레/나룻배, 포물선 낚시(전부 비직렬화 `v1–v3` 호환).
- **G3 (`ATLAS_VERSION=3` · GLSL 130 · 대기 · 살아있는 월드)**: `32×32×2` (`256×256` RGBA) 아틀라스 + 순수 PIL 그림자/비네트, `render/shaders.py` 인라인 GLSL 130 지형/수면 셰이더(폴백 안전), 선형 안개 `(56.0, 118.0)`, 2차 감쇠 점광원 `(1.0, 0.08, 0.028)`, 살아있는 구조물·바이옴 입자·구름·`set_quality()`.
- **G4 (다관절 3D · 그림자 · 물리 VFX)**: `render/mesh_builders.py` + `render/vfx.py`, 다관절 영웅/몬스터 5/보스 3/탈것/투사체, 높이 감쇠 접지 그림자, 바운스 3D 파편·무기 티어 슬래시 호·16분할 충격파·보스 예고 링·현수선 낚싯줄·채굴 균열·`handle_physics_cues()`.
- **G5 (카메라 · 비네트 · 품질 토글 · 문서)**: 스프링 카메라/룩어헤드/부드러운 FOV/대시·치명타·보스 킥/착지 딥/방향성 트라우마 쉐이크, `PhysicsCue` 브리지, HUD 방사형 비네트, Pause `그래픽 품질`(`높음`/`보통`) 토글, D3D 문서 10종 동기화.
- **Final (`F18`, Tier 5 경계 강화)** & **Turn 4~6 감사 보완 (`audit_report_4.md`~`audit_report_6.md`, Turn 6 **`PASS`** `a43ef8f`)**:
  - `IMP-F011` / `XPF-F004`: `X` 키 입력(`reclaim_nearest_vehicle`)·HUD `[X] 회수` 프롬프트·`ko.json` 키 안내 배선 완료.
  - `DBG-F011` / `DBG-F015`: `lifestyle.is_crop_hydrated()`/`find_nearby_water()`·`world_renderer._sync_crops()`·`transport.py`·`bosses.py`·`entity_renderer.py`·`vfx.py` 언로드 청크 재생성 스래싱 완전 차단(`get_block_if_loaded` / `is_chunk_loaded_at` 계열).
  - `DBG-F012` / `DBG-F016`: `simulation.step()` 상호작용 모달 전환 직후 조기 종료(`self.mode != GameMode.PLAYING`)·틱 종료 사망 가드(`self.mode != GameMode.DEAD`)·`update_survival()` `p.hp > 0.0` 가드 및 `bosses.py:_find_clear_boss_spawn()` 보스 AABB 비충돌 소환 탐색.
  - `DBG-F013` / `DBG-F014` / `DBG-F017` / `DBG-F018`: `respawn_player()` 부활 청크 즉시 선로드, `--self-check` 기존 `saves/` 보존 체크, `pyinstaller_entry.py` `--smoke-frames=N`/`os.devnull` 보정, `.gitlab-ci.yml` `packaging`/태그 버전 패리티, `entity_renderer.py` 수직 오프셋 단일화 및 `knock_dir` 방향성 스파크 연결.
  - `SEC-F006` / `IMP-F012`~`F014`: `SaveStore.__init__`/`atlas.py`/`synth.py` 심볼릭 링크 거부, `_LANG_RE` `\A...\Z`, 잔여 하드코딩 한국어 UI 문자열 `ko.json`(`430`키) 전수 외부화, `shaders.py` `pow(max(..., 1e-5))` 방어, `tests/test_turn4_audit_regressions.py`(`7`) + `tests/test_turn5_audit_regressions.py`(`8`) 추가 및 Turn 6 재감사 **`PASS`**(지적 `0`건).

### 거점·도로·다리·포탈·상점·안전지대 업그레이드 (`v0.7.0`, S1~S4 + E2E + Final F16)
- **S1 (절차적 거점·도로망·아치형 다리·안전지대 공간 계획)**: `GameMode.SHOP`/`PORTAL`/`INN`, `world/settlements.py`(LRU-32 `SettlementPlan`, 시작 도시 + 링1/링2 + 길가 여관, 스폰 보호 구역 제외, 밀집 방지 최소 거리, MST+루프 6블록 A* 도로·나룻배 통항 아치형 다리, 4-레이어 `ChunkOverlay`), `world/{generator,chunk}.py`.
- **S2 (경제·상점·포탈·여관·우호 NPC·14점 안전지대·v3 영속성)**: `game/economy.py`(제로-차익거래 22구매/73판매/6보호·원자적 롤백), `game/settlements_runtime.py`(무료 포탈/여관/NPC/발견), `DayNightClock.advance_to_morning()`, 14점 안전지대 봉쇄·블록/구조물 보호·유적 6블록 회피, `player.json` `gold`/`discovered_settlements` v3 하위 호환 및 복원 보스 재배치.
- **S3 (3D 거점 시설·우호 NPC 모델·조명)**: `build_npc_model()` 5역할, `world_renderer.settlement_nodes`/`_settlement_anim` 9종 시설·포탈 소용돌이·결계 링·6슬롯 `PointLight` 통합, `entity_renderer.npc_nodes`/`_npc_shadows` 16m 이름표·접지 그림자.
- **S4 (HUD·미니맵·상점/포탈/여관 모달·앱 배선·i18n·D3D 문서)**: `ui_theme.py` 11종 토큰, `hud.py` 안전지대 배지·골드·거점 나침반·미니맵 도로/다리/거점/포탈/외곽 핍·`show_shop`/`show_portal`/`show_inn`, `app.py` 4콜백·Esc/단축키 격리·포탈 스냅·29 WAV 재사용, `ko.json`(`536`키), D3D 문서 10종 동기화, E2E `114`건 포함 `775` 테스트 달성.
- **Final (`F16`, Phase 1~2 Tier 5 화이트박스 적대적 강화)**: 21건 화이트박스 결함 전량 수정(거점 보호 셀 구조물 배치 차단 및 `_in_reach` 엄격 정수 블록 좌표 검증, 전 조회/도달/전투/방어/화로/소환/퇴거 헬퍼 `1e7` 유한 좌표·방향 정규화·토템 보존 가드, 영속성/`CropState` `1e7` 상한 정렬 및 `restore_snapshot` `GameMode.PLAYING` 초기화, `rest_at_inn` 비수치/`<= 0` HP 거부·`max_dist`/`radius`/`teleport_to_waypoint` 검증 및 `Y` `1e7` 정합, `_teleport_player_to` 탑승물 정지·하차 이벤트, `hud.py` 실엔진 Ursina 8.3 `_click_kw()` 전 모달 확대·`>4,300`자리 정수/`MAX_GOLD`/XP/`±1e308`/공격력/부분 스텁 방어, `world_renderer.py` float32 `[-1e6, 1e6]` 클램프, 미사용 import `12`건 정리) + `tests/test_settlement_tier5_hardening.py`(`25`건) 추가, 전체 `48` 모듈 `800` 테스트 통과.

### `v0.8.0` (`[Unreleased]`) 5배 컨텐츠 확장 · 3단계 리쉬 · Opt-in `.glb` · HUD 개편 (`docs/design/v0.8.0_expansion_spec.md`, `ADR-015`~`ADR-018`)
- **Phase 1 (내부 시스템·채집 기반·리쉬 AI)**: `data/catalog/` `12`모듈 분할(100% 재수출), `BlockId` `40`종·`SURFACE_MATERIALS` `40`종·`ATLAS_VERSION=4`(`8×8` `512×512`)·`mesher.py` 약초 교차 쿼드, 작물 `6`종·낚시 `12`종, `7`슬롯 장비(`EquipmentMap` `"armor"↔"body"` 별칭)·`54`배낭/`36`상자·`schema_version=4`(`v1~v3 → v4` 마이그레이션), `game/status.py` `9`종 상태이상, `4`슬롯 스킬(`R/V/C/X`), 전 몬스터 3단계 리쉬·원점복귀·원거리 디스폰·`elite_camps`(상한 `256`)·`MAX_ACTIVE_MOBS=36`.
- **Phase 2 (5배 컨텐츠 & 16보스)**: `ITEMS=380`, `RECIPES=285`(`8` 제작대, 엄격 DAG, `0` 미사용 자원), `STRUCTURES=40`(제작대 `3` + 레어보스 트로피 + 대형 보관함/성벽/철문/가로등/포탑 `3`/함정 `3`), `SKILLS=15`(Lv3/4/6 해금 + `9`스킬서), `ENEMIES=40`/`MOB_PHYSICS=40`(일반 `24` + 중간보스 `8` + 레어보스 `5` + 메인보스 `3`, 혼합 부하 편대·`5`미끼·`MAIN_BOSS_IDS` 제단 분리), `SET_BONUSES=10`, `economy.py` `SELL_PRICES=374` + `PROTECTED_ITEMS=6` (`Fraction` Bellman-Ford `verify_zero_arbitrage()` 중앙 마진 `1.2800`), 전 `40`구조물/`40`몬스터 3D 렌더링.
- **Phase 3 (Opt-in `.glb` 인프라 & `128×128` 통일)**: `tools/import_glb.py`(`src/` 외부 개발 도구, `1,003,520 → 1,772` tris 리깅 보존 + `128×128` PNG 베이크 + `--verify`/`--remove`), `data/models/registry.json`(초기 `{}` · 번들 `.glb` `0`건), `render/model_loader.py`(지연 엔진 import·심링크/경계/SHA-256 검증·클립 매핑·`0ms` 폴백), `voxel_frontier.spec` `data/models` 번들링, `--self-check` `models=0`, `render/atlas.py` `build_character_texture_128()` 기반 영웅·`40`몬스터·`5`역할 NPC `128×128` 텍스처 통일.
- **Phase 4 (UI/HUD 전면 개편 & `ko.json` `1,260`키)**: `hud.py` `7`슬롯 장비·세트/확장 스탯·`54`배낭(필터/정렬/병합)·`36`상자·`8`제작대 `11`탭/검색·상점 카테고리 필터·`4`스킬바(`R/V/C/X`)·`show_skills(sim)`(`K`/`Esc`)·상태이상 바·보스 티어/호위 바·미니맵 정예/레어보스 핍(정상 프레임 `.text` 쓰기 `0`회, 전 모달 `**_click_kw`), `app.py` 5종 신규 콜백·`K` 키·`_skills_open` 격리·`7`슬롯 해제·`7`제작대 탭, `ko.json` `1,260`키(약어 충돌 `0`건).

## 16. 명령 및 검증 기준
- 런타임 의존성 설치: `pip install -r requirements.txt`
- 개발/테스트 의존성 설치: `pip install -r requirements-dev.txt` (또는 `pip install -e ".[dev]"`)
- 전체 테스트: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider`
- 단위/통합 테스트 전용: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider --ignore=tests/e2e`
- 정적 컴파일: `PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests packaging tools`
- 게임 실행: `PYTHONPATH=src python3 -m voxel_frontier` (설치 후: `voxel-frontier`)
- 헤드리스 오프스크린 스모크: `xvfb-run -a -s "-screen 0 1280x720x24" env PYTHONPATH=src LIBGL_ALWAYS_SOFTWARE=1 VOXEL_FRONTIER_HOME=/tmp/vf-smoke python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --no-save --screenshot /tmp/vf_smoke.png`
- 패키지 빌드: `pip wheel --no-deps -w dist .` (또는 `python3 -m build`)
- Windows 번들 빌드: `pyinstaller --noconfirm --clean voxel_frontier.spec` (상세: `BUILD_GUIDE.md`)

## 17. 보안 및 구현 경계 (상세: `SECURITY.md`)
- `SLOT_ID_RE = r"\A[a-zA-Z0-9_-]{1,40}\Z"` (`fullmatch()`), `meta.slot_id == 디렉터리명` 일치 검사.
- 저장/로드/삭제(`saves_root`·슬롯·JSON·`.tmp`), 로그(`logs/`·`voxel_frontier.log`), 런타임 캐시(`.cache/`·`voxel_atlas.png`·`.cache/audio/*.wav`·`.synth_version`·`.tmp`)는 **심볼릭 링크를 거부**하고 `Path.resolve()` 경계 검증을 통과해야 한다.
- `load_i18n(lang)`의 `lang`은 `\A[a-zA-Z0-9_-]{2,16}\Z` 패턴 및 `i18n` 디렉터리 하위 `resolve()` 경계 검증을 통과해야 한다.
- `gold`(`0..1_000_000_000`, `bool`/비정수 거부)·`discovered_settlements`(시드 허용 목록·길이 `<= 64`)·상점 `qty`(`bool`/비정수/`<= 0`/`> 999` 거부, 만석 롤백)·포탈 `settlement_id` 및 안전지대 좌표 상한(`1e7`)을 엄격 검증한다.
- 외부 네트워크 호출 및 임의 코드 실행(`__import__`, `exec`, `eval`, `pickle`/`marshal`/`shelve`/`runpy`, `numpy`) 금지; `tests/e2e/test_contracts_and_security.py`, `test_gfx_phys_tier2.py`, `test_settlement_tier2.py` AST 스캔으로 강제.
- `app.py` 저장 실패 토스트 및 `win32`/`frozen` `MessageBoxW` 대화상자는 내부 예외 원문을 노출하지 않고 `<runtime_root>/logs/voxel_frontier.log`에만 기록한다.
- Panda3D 파일 I/O(`world_renderer`, `audio_player`, `app.py` 스크린샷)는 `Filename.fromOsSpecific()`으로 한글 경로를 안전하게 처리한다.

## 18. 잔여 리스크
- **OpenGL/GLSL 130 및 `llvmpipe` 폴백**: Mesa `llvmpipe`에서 `DirectionalLight(shadows=True)`/`lit_with_shadows_shader` 세그폴트를 원천 차단하고 `shaders.py` 예외 시 고정 파이프라인으로 자동 폴백하나, GLSL 130 미지원 구형 GPU에서의 실기기 시각 검증이 필요하다.
- **Panda3D 한글 `.ttc` 폰트 렌더링**: 환경에 따른 `.ttc` 인덱스 불일치 가능성 → `ui_theme.py` 로드 검증·폴백·경고 로그.
- **실기기 Windows 검증 대기**: `windows-latest` GDI Generic OpenGL 1.1 제약 및 실기기 GPU/OpenAL/`malgun.ttf`/마우스 피킹 검증 필요.
- **영속성 잔여 한계**: 3파일 순차 `os.replace()` OS 전원 차단 창, `O_NOFOLLOW`/하드링크 검사 미적용, 비보스 일반 습격자 `WorldSnapshot` v3 미저장.
