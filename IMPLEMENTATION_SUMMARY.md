# 복셀 프론티어 (Voxel Frontier) — 구현 요약 (`IMPLEMENTATION_SUMMARY.md`)

> 문서 버전: `0.4.0` (Turn 1 감사 보완 반영) | 작성일: `2026-12-21` | 기준 문서: `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `docs/audit/audit_report_1.md`

## 1. 전체 런타임 흐름
1. `python3 -m voxel_frontier` (또는 설치형 `voxel-frontier`) → `voxel_frontier.app.main()` 실행
2. `core/config.py:resolve_runtime_root()`로 런타임 경로 결정(`VOXEL_FRONTIER_HOME` → 개발 루트(`spec.md` 존재 시) → OS 사용자 데이터 경로)
3. `.cache/voxel_atlas.png` (Pillow 4×4 절차적 복셀 타일 아틀라스) 및 `.cache/audio/*.wav` (순수 Python 효과음/앰비언트 루프 13종) 자동 생성
4. Ursina 8.3.0 / Panda3D 1.10.16 창(`1280×720`) 초기화, 직교 카메라(`fov=22`, 피치 `38°`, 요 `45°` 시작) 설정, 시스템 한글 폰트(`NotoSansCJK-Regular.ttc`) 적용
5. 타이틀(`TITLE`) → 월드 선택/생성(`WORLD_SELECT`, 결정론적 시드 `blake2b`) → 플레이(`PLAYING`) 진입
6. 매 프레임 직교 마우스 레이캐스트(`compute_ortho_ray_origin`, 구조물/작물/조건부 수면 피킹) → `SimulationEngine.step(dt, InputState)` 실행 → `GameEvent` 리스트 반환 → 오디오(`door_toggle` 포함, 음소거 토글 지원)/파티클/데미지 팝업/히트 스톱/카메라 쉐이크/HUD(`Texture.apply()` 미니맵·보스 HP 바·채굴 진행도·제작 필터·장비 장착/해제·강화·보관함 백팩 포함) 반영 → `60s`마다 자동 저장

## 2. 시스템 분해 및 파일 책임

| 계층 | 주요 파일 | 책임 |
|---|---|---|
| 코어 계약 | `core/config.py`, `core/types.py`, `core/events.py`, `core/math_utils.py` | 런타임 경로 해석, Enum/Dataclass 계약(`WAYPOINT` 포함) 및 유한/범위 역직렬화 검증, `make_event(kind, /, **payload)`, 결정론적 2D 노이즈/`deterministic_seed`/`compute_ortho_ray_origin`, 카메라 방향 변환 |
| 데이터/i18n | `data/catalog.py`, `data/i18n/ko.json` | Phase 1~4 블록·아이템·구조물·레시피·바이옴·몬스터/보스·스킬 단일 카탈로그, 언어 코드/경계 검증 `load_i18n`, 한국어 문자열 테이블(`item.alchemy_bench` 등 전 키 완비) |
| 월드/물리 | `world/generator.py`, `world/chunk.py`, `world/mesher.py`, `world/physics.py` | 무한 바이옴/강/산/수정/나무/광석 생성, `16×16×48` 청크 스트리밍·델타 검증·인접 `dirty` 전파, 노출면 컬링+코너 AO+물 측면 메시, AABB 충돌/물 부력/DDA 레이캐스트(`extra_targets`, `include_water`) |
| 게임 로직 | `game/entities.py`, `game/inventory.py`, `game/crafting.py`, `game/combat.py`, `game/day_night.py`, `game/save_store.py`, `game/simulation.py` | 인벤토리/핫바/장비(`unequip`·`effective_tool`)·보관함, 4스테이션 제작 검증, 3타 콤보·대시·스킬(`vital_surge` 이속/공격)·원거리 방어력 경감·포탑 고정 피해, 모닥불 최초 1회 회복, 보관함 철거 드랍, 초기 랜드마크 생성(`claimed_landmarks`), 장비 강화(`+0~+5`), 스키마 `v3` 원자적 저장(심볼릭 링크·손상 JSON 방어) |
| 오디오 합성 | `audio/synth.py` | 순수 Python(`wave`/`struct`/`math`) 16-bit 22050Hz SFX 12종 + 앰비언트 BGM 1종 생성 |
| 렌더링/UI | `render/atlas.py`, `render/ui_theme.py`, `render/world_renderer.py`, `render/entity_renderer.py`, `render/audio_player.py`, `render/hud.py` | 복셀 아틀라스, 한글 폰트·토큰, 청크/구조물/작물 4단계/태양 회전·불빛 플리커, 캐릭터/몬스터 미니 HP 바/보스 왕관/탈것/낚시 찌/파티클/고스트 프리뷰, Panda3D `loadSfx` + 음소거 토글, 제작 카테고리 필터/장비 해제·강화 UI/보관함 백팩 27칸/스킬 5자 표기/채굴 게이지/`Texture.apply()` 캐시 미니맵 |
| 진입점·CI | `app.py`, `__main__.py`, `.gitlab-ci.yml`, `pyproject.toml`, `requirements.txt`, `requirements-dev.txt` | Ursina 루프·입력·직교 레이·`door_toggle` SFX·`toast.load_failed` 조율, 미사용 `numpy` 제거 및 런타임/개발 의존성 분리, GitLab CI/CD 4단계 파이프라인 |

## 3. Turn 1 독립 감사 보완 결과 (`docs/audit/audit_report_1.md`)

| Finding ID | 심각도 | 조치 요약 | 회귀 검증 |
|---|---|---|---|
| `DBG-F001` | Critical | `compute_ortho_ray_origin()` 순수 함수 분리 및 `window.aspect_ratio` 이중 곱셈 제거 (`app.py`, `core/math_utils.py`) | `test_dbg_f001_ortho_ray_origin_no_double_aspect` |
| `DBG-F002` | Major | `raycast_voxel`에 `extra_targets`(구조물/작물) 및 `include_water`(`rowboat`/`fishing_rod`) 추가 (`world/physics.py`, `app.py`) | `test_dbg_f002_raycast_hits_structures_crops_and_water_surface` |
| `IMP-F001` | Major | `effective_tool()` 채굴 폴백 연동, `InventoryState.unequip()` 및 장비 슬롯 3칸 클릭 해제 버튼 추가 | `test_imp_f001_equipped_tool_used_for_mining_and_unequip` |
| `IMP-F002` | Major | `hud.py:show_storage`에 백팩 27칸(9×3) + 핫바 9칸(9×1) 렌더링 및 콜백 연결 | `test_imp_f002_storage_ui_renders_backpack_and_domain_transfer` |
| `IMP-F003` | Major | `vital_surge` `buff_speed_mult=1.20` 추가, 플레이어 원거리 투사체 적 `defense` 적용(`raw_damage`/`apply_defense`), 포탑 고정 피해 `18` 명문화 | `test_imp_f003_vital_surge_speed_buff_and_ranged_defense_and_turret_fixed` |
| `IMP-F004` | Major | `SimulationEngine.__init__`에서 `init_added` 보존 후 스냅샷 복원 뒤 `init_added + added` 랜드마크 생성 | `test_imp_f004_initial_spawn_landmarks_created_without_manual_call` |
| `IMP-F005` | Major | 보관함 철거 시 내부 아이템 전량 드랍 및 `chests`/`active_chest_id` 정리, 모닥불 철거 시 `respawn_anchor` 복구 | `test_imp_f005_breaking_chest_drops_items_and_clears_orphan_and_campfire_anchor` |
| `DBG-F003` | Major | `core/math_utils.py:deterministic_seed()` (`blake2b`) 적용 (`hud.py`) | `test_dbg_f003_deterministic_seed_across_hashseeds` |
| `DBG-F004` | Major | `_refresh_minimap` 지형 베이스 캐시(`_minimap_cache_key`) + `self._minimap_tex.apply()` 인플레이스 갱신 | `test_dbg_f004_minimap_uses_texture_apply_and_cache` |
| `DBG-F005` | Major | 미사용 `numpy` 제거, `requirements.txt`/`requirements-dev.txt` 분리, `.gitlab-ci.yml` 갱신, `core/config.py:resolve_runtime_root()` 도입 | `test_dbg_f005_config_path_and_dependency_parity` |
| `SEC-F001` | Major | `SaveStore` 디렉터리/파일/`.tmp` 심볼릭 링크 거부 및 `_safe_slot_file()` 경계 검증 | `test_sec_f001_save_store_rejects_dir_and_file_symlinks` |
| `SEC-F002` | Major | `SaveStore.load_world()` 손상 JSON 안전 복구(`None` + 토스트) 및 스냅샷/델타 ID·수량·범위·유한 좌표(`NaN`/`Inf`) 정규화 | `test_sec_f002_corrupt_json_and_tampered_snapshot_sanitized` |
| `IMP-F006` | Minor | `item.alchemy_bench` 및 하드코딩 UI/토스트 키 `ko.json` 외부화, 스킬 5자 표기(`회오리베기`) | `test_imp_f006_i18n_covers_all_catalog_keys` |
| `IMP-F007` | Minor | `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`(ADR-009), `BUILD_GUIDE.md`, `audit_roadmap.md` `v0.4.0` 동기화, `door_toggle` SFX 연결 | 문서 대조 확인 |
| `IMP-F008` | Minor | 모닥불 `F` 즉시 `+20 HP` 회복 최초 활성화 1회 한정 및 사망 드랍 대상 `kind` 집합 `spec.md` §10 명문화 | `test_imp_f008_campfire_instant_heal_first_activation_only` |
| `DBG-F006` | Minor | `tests/test_audit_regressions.py` 16개 회귀 테스트 추가 | 전체 `51 passed` |
| `DBG-F007` | Minor | 청크 로드 시 인접 4청크 `dirty`, 물 측면 메시 생성, 채굴 해제 시 `mining_needed=0.0` | `test_dbg_f007_chunk_neighbor_dirty_water_sides_and_mining_needed_reset` |
| `SEC-F003` | Minor | `catalog.load_i18n(lang)` 정규식·심볼릭 링크·디렉터리 경계 검증 | `test_sec_f003_load_i18n_rejects_traversal` |
| `XPF-F001`/`F002` | Conflict | `DBG-F001/F002`, `IMP-F001/F002`, `SEC-F001/F002` 수정 및 회귀 테스트 통과로 원인 해소(재감사 `audit_report_2.md` 대기) | 전체 게이트 재실행 PASS |

## 4. 검증 증거 (Turn 1 보완 후 재실행 결과)

### 4.1 헤드리스 단위/통합 테스트 (11개 모듈, 51개 테스트)
- 명령: `PYTHONPATH=src pytest -v`
- 결과: **`51 passed in 90.67s (0:01:30)`** (종료 코드 `0`)
- 정적 검사: `python3 -m compileall -q src tests` (종료 코드 `0`), `rg -n "numpy|\bnp\b|pickle|eval\(|exec\(" src/ tests/` → 제품 코드 `0`건 (`test_audit_regressions.py` 단언 문자열 2건만 존재).
- 비고: 초회 실행(`49 passed / 2 failed`)에서 `test_dbg_f002`(테스트 좌표 상부 자연 지형 미제거)와 `test_sec_f002`(시드 `55`에서 `IMP-F004` 수정 덕분에 초기 랜드마크 2개가 정상 생성된 것을 `len==0`으로 단언) 셋업 2건을 수정한 뒤 재실행하여 `51/51 PASS` 확인.

### 4.2 오프스크린 렌더링 스모크 테스트
- 명령: `xvfb-run -a -s "-screen 0 1280x720x24" env PYTHONPATH=src LIBGL_ALWAYS_SOFTWARE=1 python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --screenshot /tmp/vf_audit_fix.png`
- 결과: 종료 코드 `0`, 한글 폰트(`NotoSansCJK-Regular.ttc`) 로드 성공, OpenAL 미존재로 `NullAudioManager` 정상 폴백.
- 시각 확인(`/tmp/vf_audit_fix.png`): `[R] 회오리베기`·`[V] 대지강타`·`[C] 활력파동` 라벨 절단 해소, `Texture.apply()` 기반 미니맵 동적 마커, 수면 측면 메시, 보스 HP 바 및 Phase 2~3 쇼케이스 정상 렌더링.

### 4.3 패키징 및 CI 설정 검증
- `.gitlab-ci.yml`: `ruby -ryaml -e 'd=YAML.load_file(".gitlab-ci.yml"); puts "RUBY YAML OK: #{d.keys.inspect}"'` → **`RUBY YAML OK: ["stages", "variables", "cache", "test_headless", "smoke_offscreen", "build_package", "release_tag"]`** (종료 코드 `0`)
- 휠 빌드: `pip wheel --no-deps -w /tmp/vf_dist_audit .` → 성공 (`voxel_frontier-0.4.0-py3-none-any.whl`, `101,118` bytes, `39`파일, `ko.json` 및 `core/config.py` 포함)
- 의존성 메타데이터(`METADATA`):
  `Requires-Dist: ursina>=7.0.0`, `Requires-Dist: panda3d>=1.10.14`, `Requires-Dist: pillow>=10.0.0`, `Requires-Dist: pytest>=8.0.0; extra == "dev"` (`numpy` 제거 확인).
- 빌드/스모크 임시 산출물(`build/`, `src/voxel_frontier.egg-info/`, `/tmp/vf_dist_audit`, `saves/smokeworld*`) 정리 완료.

## 5. 미검증 항목 및 잔여 리스크
- **실제 데스크톱 GPU 및 스피커 출력**: 원격 Linux VM에는 물리 GPU와 ALSA/OpenAL 오디오 장치가 없어 소프트웨어 OpenGL(`llvmpipe`) + `NullAudioManager`로만 검증됨.
- **수동 인터랙티브 플레이**: 화면 좌우 끝 마우스 에임 피킹, 구조물/작물 철거, 깊은 강물 나룻배 배치, 보관함 백팩 27칸/장비 해제 버튼 클릭, 낚시 입질 체감, 보스전 밸런스는 로컬 데스크톱 환경에서 최종 확인 필요.
- **CI 실행 환경**: 현재 원격 저장소는 GitHub이며 CI 파일은 `.gitlab-ci.yml`만 존재(GitLab 미러링 시 `python:3.12-slim` X11 추가 라이브러리 필요 여부 및 `release_tag` 링크 확인 필요, 또는 GitHub Actions 워크플로 추가 검토 권장).
- **Turn 2 재감사**: 독립 감사 세션에서 `audit_report_2.md` 최종 판정(`PASS`) 확인 필요.
