# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.4.0] - 2026-12-21
### Added
- **Phase 4 (탐험·강화·시각 마감·CI/CD)**:
  - 바이옴 유적 랜드마크 및 전리품 보관함(`loot_*`) 자동 배치(`claimed_landmarks` 중복 방지).
  - 장비 강화 시스템(`weapon`/`armor`/`tool` `+0 ~ +5`, 작업대/용광로 근접 조건, 무기 공격력 `+4/lv`, 방어력 `+4/lv`, 채굴 배율 `+0.25/lv`).
  - 제작 패널 카테고리 필터 탭(`all`, `basic`, `station`, `build`, `smelt`, `gear`) 및 인벤토리 강화 버튼/`+lv` 표기.
  - 일반 몬스터 머리 위 미니 HP 바(피해 시 표시), 채굴 진행도 게이지(`mining_needed`), 미니맵 동적 마커(플레이어/보스/몬스터/주요 구조물).
  - 태양 각도 회전, 모닥불/횃불 광원 플리커, 일시정지 화면 오디오 음소거 토글(`toggle_mute`).
  - 저장 스키마 `v3`(`claimed_landmarks`, `gear_upgrades`) 및 `v1`/`v2` 하위 호환 유지.
  - GitLab CI/CD 파이프라인(`.gitlab-ci.yml`: `test_headless`, `smoke_offscreen`, `build_package`, `release_tag`) 추가.
  - Phase 4 통합 테스트(`tests/test_phase4_landmarks_and_upgrades.py`) 추가 및 휠 패키징 검증(`voxel_frontier-0.4.0-py3-none-any.whl`).
### Changed
- **Turn 1 독립 감사(`docs/audit/audit_report_1.md`) 보완**:
  - 미사용 `numpy` 의존성 제거, `requirements.txt`(런타임)와 `requirements-dev.txt`(`pytest`) 분리, `.gitlab-ci.yml` `test_headless` 설치 명령 갱신 (`DBG-F005`).
  - `core/config.py:resolve_runtime_root()`로 `VOXEL_FRONTIER_HOME` → 개발 루트 → OS 사용자 데이터 디렉터리 경로 중앙화 (`DBG-F005`).
  - `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`를 `v0.4.0` 계약으로 동기화하고 모닥불 1회 회복/사망 드랍 범위/포탑 고정 피해 명문화 (`IMP-F007`, `IMP-F008`).
  - 회귀 테스트 스위트 `tests/test_audit_regressions.py`(16개 테스트) 추가 → 전체 **`51 passed in 90.67s`** (`DBG-F006`).
### Fixed
- 직교 카메라 마우스 레이캐스트 `window.aspect_ratio` 이중 곱셈 결함 제거 (`core/math_utils.py:compute_ortho_ray_origin`, `app.py`, `DBG-F001`).
- `raycast_voxel` 구조물/작물(`extra_targets`) 및 조건부 수면(`include_water`) 피킹 지원으로 철거·나룻배/낚싯대 조준 복구 (`DBG-F002`).
- `equipment["tool"]` 채굴 폴백 연동(`effective_tool`) 및 인벤토리 장비 슬롯 클릭 해제 버튼(`unequip`) 구현 (`IMP-F001`).
- 보관함(`STORAGE`) UI에 백팩 27칸 + 핫바 9칸 전체 렌더링 및 상호 이동 콜백 연결 (`IMP-F002`).
- `vital_surge` 이동 속도 버프(`1.20x`) 누락 수정 및 플레이어 원거리 투사체 적 방어력 경감 적용 (`IMP-F003`).
- `SimulationEngine.__init__` 초기 로드 청크(`init_added`) 랜드마크 생성 누락 수정 (`IMP-F004`).
- 보관함 철거 시 내부 아이템 전량 드랍 및 고아 `chests`/`active_chest_id` 정리, 활성 모닥불 철거 시 부활 앵커 복구 (`IMP-F005`).
- `item.alchemy_bench` 누락 i18n 키 및 하드코딩 한국어 UI/토스트 문자열 `ko.json` 외부화, 스킬 버튼 5자 표기(`회오리베기`), `door_toggle` SFX 연결 (`IMP-F006`, `IMP-F007`).
- 문자열 월드 시드 변환을 프로세스 결정론적 `blake2b`(`deterministic_seed`)로 교체 (`DBG-F003`).
- 미니맵 `Texture.apply()` 인플레이스 갱신 및 지형 배경 캐싱으로 GPU 텍스처 재할당/중복 샘플링 제거 (`DBG-F004`).
- 청크 로드 시 인접 청크 `dirty` 전파, 물 측면 메시 생성, 채굴 해제 시 `mining_needed` 초기화 (`DBG-F007`).
### Security
- `SaveStore` 전 경로(디렉터리·JSON·`.tmp`) 심볼릭 링크 거부 및 파일 단위 `Path.resolve()` 경계 검증 (`SEC-F001`).
- `SaveStore.load_world()` 손상 JSON 안전 복구(`None` + 토스트) 및 `_restore_snapshot()`/`WorldMap.ensure_chunk()` ID·수량·강화 범위·유한 좌표(`NaN`/`Inf`) 정규화 (`SEC-F002`).
- `catalog.load_i18n(lang)` 언어 코드 정규식·심볼릭 링크·디렉터리 경계 검증 (`SEC-F003`).

## [0.3.0] - 2026-12-21
### Added
- **Phase 3 (수송·보스 토벌)**: 철로(`rail_track`)/광산 수레(`minecart`), 강물 나룻배(`rowboat`), 웨이포인트 석상(`waypoint_obelisk` + `GameMode.WAYPOINT` 텔레포트 모달).
- 보스 3종 소환 토템(`forest_totem`, `mountain_core`, `crystal_sigil`), 2페이즈 패턴 AI(`forest_guardian`, `mountain_golem_boss`, `crystal_lord`), 상단 중앙 보스 HP 바, 전원 토벌 메시지 및 증표 드랍.
- 야간 습격 무피격 클리어 보상(`flawless_raid_clear`) 및 `world_delta.json` 저장 스키마 `v2` (`crops`, `vehicles`, `defeated_bosses`, `v1` 하위 호환).
- Phase 2~3 통합 테스트 2개 모듈 추가(전체 `31 passed`) 및 `--demo-phase23` 오프스크린 시각 검증 완료.
### Fixed
- `make_event(kind, /, **payload)` positional-only 수정으로 `trap_trigger`/`vehicle_toggle` 이벤트의 `kind` 페이로드 키 충돌 해결.

## [0.2.0] - 2026-12-21
### Added
- **Phase 2 (생활·방어 확장)**: 농사(`hoe`, `wheat_seed`, `FARMLAND`/`farmland_plot`, 4단계 성장 시각화, 수원·낮 가속, 수확), 요리(`cooking_pot`, `bread`, `berry_jam`, `cooked_fish`, `hearty_stew`), 연금(`alchemy_bench`, `hp_potion`, `stamina_potion`, `power_elixir`), 이동/공격 버프 HUD.
- 낚시(`fishing_rod` 캐스팅/입질/낚아올리기 미니게임, 찌 애니메이션/배지) 및 방어 함정(`spike_trap`, `slow_trap`).

## [0.1.0] - 2026-12-21
### Added
- `/grill-me` 인터뷰 결과를 반영한 초기 마스터 설계 문서 세트 작성 (`spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`).
- Phase 1 핵심 플레이어블 구현: 무한 청크 월드(`16×16×48`, 4바이옴), 노출면 컬링+4단계 AO 메싱, 자유 채굴/설치, 쿼터뷰 직교 카메라(`Q`/`E` 회전·줌), 4종 무기/3타 콤보/대시/스킬 3종, 몬스터 5종, 낮/밤 주기 및 야간 습격, 제작/용광로/보관함/방어 포탑, 다중 슬롯 델타 JSON 저장, 절차적 텍스처 아틀라스 및 WAV 효과음/BGM, 한국어 UI/미니맵.
- 헤드리스 `pytest` 테스트 7개 모듈(22개 테스트) 및 `xvfb-run` 오프스크린 렌더링 검증 완료.
### Fixed
- Ursina 8.3.0 `color.rgb`/`rgba` 0~1 스케일 불일치로 인한 흰색 오버플로우를 `rgb32`/`rgba32`로 수정.
- `Text.default_font` 경로 탐색 및 `AudioPlayer` Panda3D `loadSfx` 로더 주입 수정.
- 스킬/핫바 한국어 라벨 절단 및 하단 힌트 가독성, 좌상단 XP 바 여백, 안개 농도 개선.
