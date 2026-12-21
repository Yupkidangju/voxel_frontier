# 복셀 프론티어 (Voxel Frontier) — 감사 및 로드맵 (`audit_roadmap.md`)

> 문서 버전: `0.4.0` | 기준 문서: `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`

## 1. Phase별 목표 및 검증 포인트

### Phase 1: 핵심 플레이어블 버전 (완료 — `v0.1.0`)
- **목표**: 무한 청크 지형, 자유 채굴/건축, 쿼터뷰 직교 카메라, 핵&슬래시 콤보/대시/스킬, 낮/밤 습격, 제작/보관함/방어 포탑, 다중 슬롯 델타 저장, 절차적 오디오, 한국어 UI를 완전하게 연결한다.
- **구현 체크리스트**:
  - [x] `core/`: `types.py`, `events.py`, `math_utils.py`
  - [x] `data/`: `catalog.py`, `i18n/ko.json`
  - [x] `world/`: `generator.py`, `chunk.py`, `mesher.py`, `physics.py`
  - [x] `game/`: `entities.py`, `inventory.py`, `crafting.py`, `combat.py`, `day_night.py`, `save_store.py`, `simulation.py`
  - [x] `audio/`: `synth.py`
  - [x] `render/`: `atlas.py`, `ui_theme.py`, `world_renderer.py`, `entity_renderer.py`, `audio_player.py`, `hud.py`
  - [x] `app.py`, `__main__.py`
  - [x] `tests/` 7개 테스트 모듈
- **통과 게이트**:
  1. `core/`, `world/`, `game/`, `data/`, `audio/` 내 `ursina`/`panda3d` import `0`건. (PASS)
  2. `PYTHONPATH=src pytest -q` 전량 PASS (`22 passed`). (PASS)
  3. `xvfb-run` 오프스크린 스모크 실행 종료 코드 `0` + 스크린샷 시각 확인. (PASS)
  4. `saves/<slot_id>/` 경로 검증 테스트 통과. (PASS)

### Phase 2: 생활·방어 확장 (완료 — `v0.2.0`)
- [x] 농사(`farmland_plot`, `hoe`, `wheat_seed` 파종/수원·낮 성장/수확, `bread`)
- [x] 요리(`cooking_pot` — `cooked_fish`, `hearty_stew`, `bread`, `berry_jam`)
- [x] 연금(`alchemy_bench` — `hp_potion`, `stamina_potion`, `power_elixir`, 이동/공격 버프)
- [x] 낚시(`fishing_rod` 캐스팅/입질/낚아올리기 미니게임, `raw_fish`, XP 보상)
- [x] 함정(`spike_trap` 주기 피해, `slow_trap` 0.42x 감속)

### Phase 3: 수송·보스 토벌 (완료 — `v0.3.0`)
- [x] 철로/광산 수레(`rail_track`, `minecart`, `F` 탑승/하차, 고속 주행)
- [x] 강물 나룻배(`rowboat`, 수면 배치 및 고속 항해)
- [x] 웨이포인트 석상(`waypoint_obelisk`, `GameMode.WAYPOINT` 텔레포트 선택 모달)
- [x] 보스 3종(`forest_guardian`, `mountain_golem_boss`, `crystal_lord`) 소환 토템, 2페이즈 패턴, 보스 HP 바, 증표 드랍 및 전원 토벌 메시지
- [x] `flawless_raid_clear` 야간 무피격 습격 클리어 보상 및 저장 스키마 `v2` (`crops`, `vehicles`, `defeated_bosses`)

### Phase 4: 탐험·강화·시각 마감·CI/CD (완료 — `v0.4.0`)
- [x] 바이옴 유적 랜드마크 & 중복 방지 전리품 보관함(`claimed_landmarks`, 저장 스키마 `v3`)
- [x] 장비 강화 시스템(`weapon`/`armor`/`tool` `+0 ~ +5`, 작업대/용광로 근접 조건 및 단계별 비용)
- [x] 제작 카테고리 필터(`all`/`basic`/`station`/`build`/`smelt`/`gear`) 및 인벤토리 강화 UI
- [x] 일반 몬스터 머리 위 미니 HP 바, 채굴 진행도 게이지(`mining_needed`), 미니맵 동적 마커
- [x] 태양 회전 및 모닥불/횃불 광원 플리커, 일시정지 오디오 음소거 토글(`toggle_mute`)
- [x] GitLab CI/CD 파이프라인(`.gitlab-ci.yml`: `test_headless`, `smoke_offscreen`, `build_package`, `release_tag`) 및 `voxel-frontier` 휠 패키징 검증
- **통과 게이트 (`v0.4.0`)**:
  1. `PYTHONPATH=src pytest -q` 전량 PASS (`35 passed in 55.71s`). (PASS)
  2. `xvfb-run` 오프스크린 스모크 실행 종료 코드 `0` + `/tmp/vf_phase4.png` 시각 확인. (PASS)
  3. `.gitlab-ci.yml` YAML 구문 파싱 (`ruby -ryaml`) 통과. (PASS)
  4. `pip wheel --no-deps -w /tmp/vf_dist .` 휠 생성 성공 (`37`파일, `data/i18n/ko.json` 포함). (PASS)

### Phase 5 후보 (추후 진행 예정)
- [ ] Git 저장소 초기화(`git init`) 및 GitLab 원격 연결·`v0.4.0` 태그 릴리스 실행
- [ ] GitLab `release_tag`에 `release.assets.links` / Generic Package Registry 업로드 연결
- [ ] 스킬 버튼 한글 축약 미세 조정(`[R] 회오리베` → `[R] 회오리`) 및 PyInstaller 실행 파일 스펙 검토
- [ ] 보스 전용 투기장 구조물·업적 시스템·Google Drive(`GHack/`) 백업(요청 시)

## 2. 핵심 리스크 및 완화
| 리스크 | 심각도 | 완화 전략 |
|---|---|---|
| 무한 청크 생성/메싱 프레임 드랍 | 중 | 노출면 컬링 + 프레임당 리빌드 `2`청크 제한 + NumPy/단순 루프 경량화 |
| Panda3D 한글 `.ttc` 폰트 로딩 실패 | 중 | 다중 후보 탐색 + 런타임 로드 검증 + `BUILD_GUIDE.md` 안내 |
| GitLab `python:3.12-slim` X11 공유 라이브러리 누락 가능성 | 중 | `smoke_offscreen`에 `xvfb`/`libgl1`/`libglu1-mesa`/`fonts-noto-cjk` 명시, 실제 러너 첫 실행 시 확인 |
| 원격 VM 소프트웨어 OpenGL 지연/실패 | 하 | 헤드리스 코어 테스트와 `xvfb-run --smoke-frames` 분리 검증 |
| 세이브 손상 및 경로 트래버설 | 하 | 정규식 `slot_id` 검증 + `Path.resolve()` 경계 검사 + 원자적 `.tmp → replace` |
