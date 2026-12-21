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
- **통과 게이트 (`v0.4.0` / Turn 2 `PASS` 및 Minor 폴리시 완료 후)**:
  1. `PYTHONPATH=src pytest -v` 전량 PASS (**`53 passed in 91.32s`**, 기존 35 + 감사 회귀 18). (PASS)
  2. `xvfb-run` 오프스크린 스모크 실행 종료 코드 `0` + `/tmp/vf_audit_fix.png` 시각 확인 (`[R] 회오리베기`·`[V] 대지강타`·`[C] 활력파동` 정상 표시, `887a4bf` 기준). (PASS)
  3. `.gitlab-ci.yml` YAML 구문 파싱 (`ruby -ryaml`) 통과 (`887a4bf` 기준). (PASS)
  4. `pip wheel --no-deps -w /tmp/vf_dist_audit .` 휠 생성 성공 (`39`파일, `ko.json`·`core/config.py` 포함, `numpy` 미포함, `887a4bf` 기준). (PASS)

### Turn 1 독립 감사 보완 (`docs/audit/audit_report_1.md` — 완료)
- [x] `Critical` 1건: `DBG-F001` 직교 카메라 마우스 레이 `aspect_ratio` 이중 곱셈 제거 (`compute_ortho_ray_origin`)
- [x] `Major` 11건: `DBG-F002` 구조물/작물/수면 레이캐스트, `DBG-F003` 결정론적 시드(`blake2b`), `DBG-F004` 미니맵 `Texture.apply()` 재사용·지형 캐시, `DBG-F005` 미사용 `numpy` 제거·`requirements-dev.txt` 분리·`resolve_runtime_root()`, `IMP-F001` `equipment["tool"]` 채굴 연동·장비 해제 버튼, `IMP-F002` 보관함 UI 백팩 27칸, `IMP-F003` `vital_surge` 이속 버프·원거리 적 방어력 적용, `IMP-F004` 초기 `LOAD_RADIUS=3` 랜드마크 생성, `IMP-F005` 보관함 철거 드랍/정리·모닥불 앵커 복구, `SEC-F001` 디렉터리/파일 심볼릭 링크 거부, `SEC-F002` 손상 JSON 안전 복구·스냅샷 값 검증
- [x] `Minor` 6건: `IMP-F006` `item.alchemy_bench` 등 i18n 보완, `IMP-F007` 문서 `v0.4.0` 동기화, `IMP-F008` 모닥불 최초 1회 회복 및 사망 드랍 범위 명문화, `DBG-F006` 회귀 테스트 16건 추가, `DBG-F007` 인접 청크 `dirty`·물 측면 메시·`mining_needed` 초기화, `SEC-F003` `load_i18n` 경로 검증
- [x] `Cross-Pass Conflict` 2건(`XPF-F001`, `XPF-F002`) 원인 해소 완료 (Turn 2 재감사 `Verified`)

### Turn 2 재감사 (`docs/audit/audit_report_2.md`, 커밋 `a153a8b` — **`PASS`**) 및 Minor 폴리시
- **최종 판정:** **`PASS`** (감사 대상 커밋 `887a4bf` — Turn 1의 `IMP-F001~F008`, `DBG-F001~F007`, `SEC-F001~F003`, `XPF-F001~F002` **전량 `Verified`**, 감사 환경 `PYTHONPATH=src pytest -v` `51 passed in 76.10s`)
- [x] `IMP-F009` (`Minor`, 비차단): `src/voxel_frontier/app.py:handle_unequip`에서 빈 장비 슬롯 클릭 시 `toast.inv_full` 대신 무반응(no-op) 가드 추가
- [x] `SEC-F004` (`Minor`, 비차단): `src/voxel_frontier/game/simulation.py`(`active_hotbar`/`build_rotation` `try/except (TypeError, ValueError)` 폴백 `0`), `src/voxel_frontier/world/chunk.py`(비-dict `deltas` 및 버킷 필터링), `src/voxel_frontier/data/catalog.py`(`__import__("re")` → 파일 상단 표준 `import re`) 정리
- [x] 회귀 테스트 2건 추가(`test_imp_f009_handle_unequip_noop_on_empty_slot`, `test_sec_f004_residual_tampered_fields_and_no_dunder_import`) 및 `PYTHONPATH=src pytest -v` **`53 passed in 91.32s`** 확인
- [x] 정적 확인: `python3 -m compileall -q src tests` 통과, `src/voxel_frontier/` 내 `__import__(` 0건 확인

### Phase 5 후보 (추후 진행 예정)
- [x] GitHub Actions Windows 데스크톱 앱 CI/CD → Release 워크플로(`.github/workflows/windows-release.yml`) 및 PyInstaller `--onedir` 스펙(`voxel_frontier.spec`) 구성
- [ ] 실기기 Windows에서 첫 릴리스 ZIP(`VoxelFrontier.exe`) 실행·한글 폰트·오디오·마우스 피킹 검증
- [ ] 필요 시 `packaging/icon.ico`, 오픈 라이선스 한글 폰트 내장, Inno Setup 설치파일 또는 GitLab 미러링(`release.assets.links`) 확장

## 2. 핵심 리스크 및 완화
| 리스크 | 심각도 | 완화 전략 |
|---|---|---|
| 무한 청크 생성/메싱 프레임 드랍 | 중 | 노출면 컬링 + 인접 청크 `dirty` 전파 + 프레임당 리빌드 `2`청크 제한 + 미니맵 캐싱 |
| Panda3D 한글 `.ttc` 폰트 로딩 실패 | 중 | 다중 후보 탐색 + 런타임 로드 검증 + `BUILD_GUIDE.md` 안내 |
| GitLab `python:3.12-slim` X11 공유 라이브러리 누락 가능성 | 중 | `smoke_offscreen`에 `xvfb`/`libgl1`/`libglu1-mesa`/`fonts-noto-cjk` 명시, 실제 러너 첫 실행 시 확인 |
| Windows PyInstaller 번들 첫 실행 누락/백신 오탐 | 중 | `--onedir` + `upx=False` + `ursina`/`panda3d`/`gltf`/`direct`/`ko.json` 번들링 + `<runtime_root>/logs/voxel_frontier.log` 기록 (`VF_BUILD_CONSOLE=1` 디버그 지원) |
| 원격 VM 소프트웨어 OpenGL 지연/실패 | 하 | 헤드리스 코어 테스트와 `xvfb-run --smoke-frames` 분리 검증 |
| 세이브 손상 및 경로 트래버설 | 하 | 정규식 `slot_id` + 심볼릭 링크 거부 + 파일 단위 `Path.resolve()` + 손상 JSON/변조 필드 검증 + 원자적 `.tmp → replace` |
