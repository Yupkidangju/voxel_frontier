# 복셀 프론티어 (Voxel Frontier) — 구현 요약 (`IMPLEMENTATION_SUMMARY.md`)

> 문서 버전: `0.4.0` | 작성일: `2026-12-21` | 기준 문서: `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`

## 1. 전체 런타임 흐름
1. `python3 -m voxel_frontier` → `voxel_frontier.app.main()` 실행
2. `.cache/voxel_atlas.png` (Pillow 4×4 절차적 복셀 타일 아틀라스) 및 `.cache/audio/*.wav` (순수 Python 효과음/앰비언트 루프 13종) 자동 생성
3. Ursina 8.3.0 / Panda3D 1.10.16 창(`1280×720`) 초기화, 직교 카메라(`fov=22`, 피치 `38°`, 요 `45°` 시작) 설정, 시스템 한글 폰트(`NotoSansCJK-Regular.ttc`) 적용
4. 타이틀(`TITLE`) → 월드 선택/생성(`WORLD_SELECT`) → 플레이(`PLAYING`) 진입
5. 매 프레임 `SimulationEngine.step(dt, InputState)` 실행 → `GameEvent` 리스트 반환 → 오디오(음소거 토글 지원)/파티클/데미지 팝업/히트 스톱/카메라 쉐이크/HUD(보스 HP 바·채굴 진행도·동적 미니맵·제작 필터·장비 강화 포함) 반영 → `60s`마다 자동 저장

## 2. 시스템 분해 및 파일 책임

| 계층 | 주요 파일 | 책임 |
|---|---|---|
| 코어 계약 | `core/types.py`, `core/events.py`, `core/math_utils.py` | Enum/Dataclass 계약(`WAYPOINT` 포함), `make_event(kind, /, **payload)`, 결정론적 2D 노이즈/fBm, 카메라 방향 변환 |
| 데이터/i18n | `data/catalog.py`, `data/i18n/ko.json` | Phase 1~4 블록·아이템·구조물·레시피·바이옴·몬스터/보스·스킬 단일 카탈로그 및 한국어 문자열 테이블 |
| 월드/물리 | `world/generator.py`, `world/chunk.py`, `world/mesher.py`, `world/physics.py` | 무한 바이옴/강/산/수정/나무/광석 생성, `16×16×48` 청크 스트리밍·델타, 노출면 컬링+코너 AO 메싱, AABB 충돌/물 부력/DDA 레이캐스트 |
| 게임 로직 | `game/entities.py`, `game/inventory.py`, `game/crafting.py`, `game/combat.py`, `game/day_night.py`, `game/save_store.py`, `game/simulation.py` | 인벤토리/핫바/장비/보관함, 4스테이션 제작 검증, 3타 콤보·대시·스킬·데미지 수식, 농사·낚시·함정, 철로/수레·나룻배·웨이포인트, 3대 보스 2페이즈 AI, `flawless_raid_clear`, 유적 랜드마크(`claimed_landmarks`), 장비 강화(`+0~+5`), 채굴 진행도(`mining_needed`), 스키마 `v3` 원자적 JSON 저장 |
| 오디오 합성 | `audio/synth.py` | 순수 Python(`wave`/`struct`/`math`) 16-bit 22050Hz SFX 12종 + 앰비언트 BGM 1종 생성 |
| 렌더링/UI | `render/atlas.py`, `render/ui_theme.py`, `render/world_renderer.py`, `render/entity_renderer.py`, `render/audio_player.py`, `render/hud.py` | 복셀 아틀라스, 한글 폰트·토큰, 청크/구조물/작물 4단계/조명·태양 회전·불빛 플리커, 캐릭터/몬스터 미니 HP 바/보스 왕관/탈것/낚시 찌/파티클/고스트 프리뷰, Panda3D `loadSfx` + 음소거 토글, 제작 카테고리 필터/장비 강화 UI/채굴 게이지/동적 미니맵 마커 |
| 진입점·CI | `app.py`, `__main__.py`, `.gitlab-ci.yml`, `pyproject.toml` | Ursina 루프·입력·카메라·스모크/스크린샷/`--demo-phase23` CLI 옵션 조율, GitLab CI/CD 4단계 파이프라인(`test_headless`/`smoke_offscreen`/`build_package`/`release_tag`) |

## 3. 검증 증거 (실행 결과)

### 3.1 헤드리스 단위/통합 테스트 (Phase 1~4 전체, 10개 모듈)
- 명령: `PYTHONPATH=src pytest -q`
- 결과: **`35 passed in 55.71s`** (종료 코드 `0`)
- 테스트 모듈: `test_world_generation.py`, `test_chunk_and_mesher.py`, `test_physics_and_raycast.py`, `test_inventory_and_crafting.py`, `test_combat_and_survival.py`, `test_save_store.py`, `test_simulation_loop.py`, `test_phase2_lifestyle_and_traps.py`, `test_phase3_transport_and_bosses.py`, `test_phase4_landmarks_and_upgrades.py`
- Phase 4 추가 검증:
  - `test_gear_upgrades_station_gate_costs_and_stat_bonuses`: 작업대/용광로 근접 조건, 무기 공격력 `+4`/갑옷 방어력 `+4`, 재료 부족/최대 강화(`+5`) 차단
  - `test_landmarks_spawn_once_with_loot_chest_and_persist_v3`: `17×17` 청크 탐색 유적 및 `loot_*` 보관함 중복 방지 생성, 스키마 `v3`(`claimed_landmarks`, `gear_upgrades`) 저장/불러오기 왕복
  - `test_mining_progress_tracks_needed_time`: `mining_needed`·`mining_progress` 누적 검증
  - `test_gitlab_ci_config_has_required_stages`: `.gitlab-ci.yml` 4개 잡 및 핵심 명령 확인

### 3.2 오프스크린 렌더링 스모크 테스트
- Phase 1: `xvfb-run -a -s "-screen 0 1280x720x24" env PYTHONPATH=src LIBGL_ALWAYS_SOFTWARE=1 python3 -m voxel_frontier --smoke-frames 12 --auto-start --screenshot /tmp/vf_smoke_v3.png` → 종료 코드 `0`, 경고 `0`건
- Phase 2~3 쇼케이스: `/tmp/vf_phase23.png` → 종료 코드 `0`, 경고 `0`건
- Phase 4 쇼케이스: `xvfb-run -a -s "-screen 0 1280x720x24" env PYTHONPATH=src LIBGL_ALWAYS_SOFTWARE=1 python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --screenshot /tmp/vf_phase4.png` → 종료 코드 `0`, 한글 폰트 로드 성공, OpenAL 미존재로 `NullAudioManager` 정상 폴백
- 시각 확인 요소(`/tmp/vf_phase4.png`): `숲의 수호자 [P1] 680/680` 상단 보스 HP 바, 왕관 장착 대형 보스, 철로 및 광산 수레, 밀 작물 4단계, 요리 솥, 연금대, 모닥불, 웨이포인트 석상, 우상단 동적 미니맵 마커(플레이어/보스/몬스터/주요 구조물 점). *(경미한 잔여 관찰: 스킬 버튼 라벨 `[R] 회오리베`가 4자 축약으로 표시됨)*

### 3.3 패키징 및 CI 설정 검증
- `.gitlab-ci.yml` 구문 검사: `ruby -ryaml -e 'd=YAML.load_file(".gitlab-ci.yml"); puts "RUBY YAML OK: #{d.keys.inspect}"'` → **`RUBY YAML OK: ["stages", "variables", "cache", "test_headless", "smoke_offscreen", "build_package", "release_tag"]`** (종료 코드 `0`)
- 휠 빌드 검증: `pip wheel --no-deps -w /tmp/vf_dist .` → 성공 (`voxel_frontier-0.4.0-py3-none-any.whl`, `90,617` bytes, `37`파일, `voxel_frontier/data/i18n/ko.json` 포함 확인)
- 참고: 현재 VM pyenv 환경에 `setuptools`/`build`/`pyyaml` 미설치 상태로 `--no-build-isolation` 대신 기본 격리 빌드로 성공 확인함. 빌드 잔여물(`build/`, `src/voxel_frontier.egg-info/`, `/tmp/vf_dist`, `saves/smokeworld`)은 정리 완료.

### 3.4 검증 중 발견 및 수정한 사항
1. Ursina 8.3.0 `color.rgb`/`rgba` 0~1 스케일 오버플로우 → `rgb32`/`rgba32` 교정.
2. `Text.default_font` 경로 탐색 방식(`application.fonts_folder` + 파일명) 및 `AudioPlayer` `loader.loadSfx` 주입 수정.
3. 안개 농도(`0.0065 → 0.0022`), 스킬/핫바 한글 라벨 절단, 하단 힌트 배경 가독성, 좌상단 XP 바 여백 개선.
4. `make_event(kind, /, **payload)` positional-only 수정으로 `trap_trigger`/`vehicle_toggle` 이벤트의 `kind` 페이로드 키 충돌 해결.
5. `pip wheel --no-deps --no-build-isolation`이 `setuptools` 미설치로 실패하던 문제를 격리 빌드(`pip wheel --no-deps`)로 재검증해 성공 확인.

## 4. 미검증 항목 및 잔여 리스크
- **실제 데스크톱 GPU 및 스피커 출력**: 원격 Linux VM에는 물리 GPU와 ALSA/OpenAL 오디오 장치가 없어 소프트웨어 OpenGL(`llvmpipe`) + `NullAudioManager`로만 검증됨.
- **수동 인터랙티브 플레이**: 마우스 에임 채굴/건축, 낚시 입질 체감, 레일 커브 주행, 웨이포인트 클릭, 장비 강화 클릭 흐름, 보스전 밸런스는 사용자 로컬 환경에서 최종 확인 필요.
- **실제 GitLab Runner 실행**: `.gitlab-ci.yml`은 YAML 파싱만 완료되었으며, `python:3.12-slim` 이미지에서 Panda3D/X11 추가 공유 라이브러리 필요 여부 및 `release_tag`의 Generic Package Registry 링크 연결은 실제 GitLab 푸시 후 검증 필요.
