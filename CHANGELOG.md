# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.9.0] - 2027-01-02

> **`v0.9.0` 도트 픽셀아트 아이콘 전수 도입 · UI 가독성/레이아웃/문구 정비 · 물 셰이더 & 전투/보스/상태이상 연출 대개편**: 자체 `32×32 px` 도트 픽셀아트 아이콘 아틀라스(`090e447`, Tier 1+2 고유 `465`종 + 별칭 `8`종 = `473` ID, `packaging/icon.ico`)와 UI 가독성·모달 분리·문구 통일(Track 1·2), 물 셰이더·다중 셀 커스틱·수중 AO(`ATLAS_VERSION=5`, Track 3), 15종 스킬/49종 무기 티어/16종 보스 테마·경고 광휘/9종 상태이상 3D 표시/전용 전투 오디오(`boss_slam`, `crit_hit`, `31`트랙, Track 4), 그리고 전체 회귀 **`888/888 PASS`**(`57` 모듈)을 묶어 발행하는 마이너 릴리스입니다.

### 자체 도트 픽셀아트 아이콘 아틀라스 & UI 연동 (`090e447`, Tier 1 + Tier 2 일괄)
- **생성 파이프라인 & 아틀라스**: `tools/generate_icons.py` + `tools/icon_art/`(순수 Python + Pillow, `numpy`/외부 Aseprite 의존성 없음)로 결정적 `32×32 px` 도트 아틀라스(`src/voxel_frontier/data/icons/atlas.png`, `1024×512 px` RGBA, `512`슬롯) + `registry.json`(고유 `465`종 + `alias_of` `8`종 = `473` ID, 여유 `47`슬롯) 및 다중 해상도 `packaging/icon.ico`(`16/32/48/256 px` RGBA PNG-in-ICO) 구축.
- **런타임 로더 (`render/icon_loader.py`) & UI 연동 (`render/hud.py`)**: 심볼릭 링크·경로 탈출·FIFO 블로킹·손상 JSON/PNG 차단 및 `color_hex` 폴백, 지연 `ursina`/`panda3d` import, `FT_nearest` + weakref 안전 캐시, 8개 UI/HUD 화면 전체 연동(정적 프레임 제로 할당 dirty-check 유지), `voxel_frontier.spec`/`pyproject.toml` `data/icons` 번들링 및 `tests/test_icon_pipeline.py` 추가.
- **콘택트 시트 프리뷰 (`docs/design/icon_previews/` 7종)** 및 규격서 `docs/design/pixel_icon_spec.md`·`BUILD_GUIDE.md` 재생성 가이드 반영.

### UI 가독성·레이아웃·문구 정비 & 물 셰이더·전투 연출 개선 (Phase A~C, 독립 `VICTORY CONFIRMED`)
- **Track 1 (`data/i18n/ko.json`, `1,280 → 1,282`키)**: `"벽정"` 오타 `13`키→`"수정"`, `item.crystal_sword` `"수정 대검"→"수정 검"` 충돌 해소, 재질·자원 용어 통일(`창공→에테르`, `빙철→서리철`, 단독 `흑요→흑요석`, `기력→스태미나`, 잔존 `0`건), 하단 조작키 바 `label.controls_hint` `154자 → 68자` 축약, `toast.boss_phase3`·`label.crit_hit` 추가.
- **Track 2 (`render/hud.py`, `render/ui_theme.py`)**: `12/12` 전 모달 `BG_MODAL_DIM` + `collider="box"` 딤 및 `play_root.enabled=False`/복원 분리, `< 0.52` 초소형 폰트 `34 → 0`개소(본문 `>= 0.54`), 하단 조작키 바 `scale=0.60`, 스킬 바 `[R][V][C][X]` 확대(`(0.214, 0.052)`, `text_size=0.58`) 및 쿨타임/준비 대비 강화, `_CRAFT_PER_PAGE = 5 → 8`(`60p → 38p`) + 2줄 제작대 상태 줄, `_short_name` 호출 `9 → 3`곳 축소.
- **Track 3 (`render/shaders.py`, `render/atlas.py`, `world/mesher.py`)**: GLSL `#version 130` 주기 연속 도메인 워핑 노이즈로 해안선 톱니 및 강 대각선 줄무늬 완화, 4방향 비평행 파동 법선 섭동, `ATLAS_VERSION=5` 토로이달 보로노이 커스틱, `v_uv` 오프셋 제거(`0.16` 믹스), 수심 코너 스무딩·`adj_is_water` 수중 AO 삼각형 완화 (`WATER_*_ALPHA`·법선 계약 보존).
- **Track 4 (`render/vfx.py`, `render/entity_renderer.py`, `game/bosses.py`, `game/combat.py`, `app.py`, `audio/synth.py`)**: 스킬 `15/15` 전용 테마 색+보조 VFX(`SKILL_CAST`당 `kind=="ring"` 1개 유지), 무기 베기 티어 `49/49`(`21/21` 접두), 보스 `16/16` 테마 `BOSS_AOE`·수직 경고 광휘·`toast.boss_phase3`, 몬스터 상태이상 `9/9` 3D 시각화(`MAX_PARTICLES=120`), `_CAM_CRIT_FOV_PUNCH = -1.4`·`COMBO_HIT_STOP = (0.032, 0.040, 0.072)`, 전용 전투 WAV `boss_slam.wav`·`crit_hit.wav` 추가(`SYNTH_VERSION=3`, `31`트랙, `EventKind=34` 유지).
- **Track 5 (`tests/test_ui_vfx_phase_abc.py`, `docs/screenshots/*`, `README.md`)**: 신규 회귀 테스트 `9`건 추가, 기존 고정 테스트 `15`개 갱신, `README.md`·`1280×720` 실엔진 OpenGL 스크린샷 `4`장 전체 최신화 (전체 `57` 모듈 **`888/888 passed`**, `0 failed, 0 skipped`).

## [0.8.1] - 2027-01-01

> **`v0.8.1` 플레이 가능성 · 프레임 안정성 하드닝 패치 (`docs/audit/meta_audit_report_1.md` → `meta_audit_report_2.md`, `META-F001`~`META-F009` + `META-F011`)**: `v0.8.0`(`59f9ec0`) 단독 Meta-Audit #1에서 실증된 6건의 고영향 결함(`META-F001`~`META-F006`)과 3건의 보완 항목(`META-F007`~`META-F009`)이 Meta Re-Audit #1(`cea53ae`)에서 독립 검증(`Verified`)되었고, 재감사에서 적발된 `META-F011`(`app.py:1328` `is_in_safe_zone()` 오타)까지 교정·회귀 테스트로 잠근 안정화 패치 릴리스입니다.

### Meta-Audit #1 & Meta Re-Audit #1 플레이 가능성 · 프레임 안정성 · 회귀 보완 (`META-F001`~`META-F009`, `META-F011`)
- **`META-F001` (설산 어종 2종·레시피 3종 100% 도달 복원)**: `SEA_LEVEL = 14` 및 거점/다리 지형 계약을 보존한 채 `game/lifestyle.py`에 `_resolve_fishing_biome()`(수면·플레이어 위치·스폰 외곽 `dist >= 24.0` 반경 12블록 설산 경계 강 감지)을 도입하고 `find_nearby_water()` 하향 탐색을 `dy = -12..0`으로 확장해 `30/30` 시드 실생성 월드에서 `glacier_salmon`·`frost_cod` 및 관련 요리 3종을 정상 획득 가능하게 수정했습니다.
- **`META-F002` (신규 8종 광석 지표 노두 노출 · 설산 `SNOW` 분포 개선 · 보조 드랍)**: `world/generator.py:_populate_features()`에 바이옴별 지표 광석 노두(`_pick_biome_surface_ore()`, `in_sanctuary`/`no_foliage_mask` 준수, `sample_column()` 비트 동일 유지)를 추가해 8종 신규 광석 전량 `surf > 0`을 보장했고, 설산 `BlockId.SNOW` 고도 임계값을 `33 → 29`로 조정(`0.08% → 23.3~24.3%`)했으며, `tin_ore`/`silver_ore`/`rune_stone_ore`에 몬스터·유적 상자 보조 획득 경로를 추가했습니다(`verify_zero_arbitrage(0.0 & 1.0)` 차익 `0`건 유지).
- **`META-F003` (`K`/`J`/`Victory` 모달 시뮬레이션 일시정지 일관화)**: `app.py:_update()`에서 `modal_open` (`_skills_open`/`_milestones_open`/`_victory_open`)이 `True`일 때 `sim.step(dt, inp)`·월드/엔티티 동기화·자동저장을 중단해(카메라/HUD 갱신만 유지) `INVENTORY → K` 전환이나 스킬/마일스톤 열람 중 피격·DoT·아사 진행을 차단했습니다.
- **`META-F004` (`MAX_ELITE_CAMPS=256` 포화 보호 & `96m` 호위 무한 파밍 차단)**: `game/bosses.py`에서 처치된 `rare_boss` 슬롯을 `sim.elite_camps`에서 즉시 정리하고, 상한 도달 시 비쿨다운(`defeated_day is None`) 최원거리 항목만 축출해 활성 3일 `mid_boss` 쿨다운 유실을 원천 차단했습니다. 또한 `elite_camps[camp_id]`에 `remaining_escorts`/`escorts_day`를 영속화(`game/persistence.py` 정제 포함)해 호위만 처치한 뒤 `96m+` 이탈·재진입으로 호위를 무한 재생성하는 악용을 막았습니다.
- **`META-F005` (`128×128` 캐릭터 텍스처 첫 도시 진입 프리즈 `-94.5%` 단축)**: `render/mesh_builders.py` NPC 텍스처 키를 `npc_id`에서 `f"{canonical_role}:{variant_idx}"`로 통합(최대 `8`종)하고, `render/atlas.py:build_character_texture_128()`을 사전 계산 `32×32` 노이즈 테이블 + `4× NEAREST` 업스케일 + 네이티브 `128×128` PIL 디테일 레이어(`numpy` 미사용)로 최적화해 텍스처당 `58.65 ms → 2.99~3.31 ms`, 첫 도시 5 NPC 생성 **`294.7 ms → 15.41~16.10 ms`**로 단축했습니다.
- **`META-F006` (`sim.step()` `24~25`몹+`256`캠프 핫스팟 `< 4.0 ms/tick` 달성)**: `game/bosses.py` `update_elite_camps()`를 60 Hz에서 2 Hz(`0.5s` 쓰로틀, `simulation.py:_elite_camp_scan_timer`)로 전환하고 `update_monsters()` 내 $O(N^2)$ `mob not in sim.monsters`를 $O(1)$ `entity_id` 집합 조회로 교체했으며, `world/chunk.py`에 정수 조회 테이블(`_SOLID_BLOCK_IDS_INT`, `_BLOCK_ID_BY_INT`)과 `world/physics.py` 고속 유한성 가드를 적용해 `24`몹+`256`캠프 `6.54 → 3.47 ms/tick` (`25`몹+`256`캠프 `7.44 → 3.87 ms/tick`)으로 단축했습니다.
- **`META-F007`~`META-F009` & `META-F011` (실월드 도달성 CI · `X` 전투/안전지대 우선 · 레거시 스킬 소급 해금)**:
  - `tests/e2e/test_content_integrity.py`에 실생성 `WorldMap` 기준 설산 어종·8종 광석 지표 노두 도달성 테스트를 추가하고 `.github/workflows/windows-release.yml`·`.gitlab-ci.yml` `compileall` 대상에 `tools`를 포함했습니다(`META-F007`).
  - `app.py:_on_input("x")`에서 비탑승·안전지대 외곽·16m 내 교전 몬스터 존재·4번 스킬 장착 시 탈것 회수보다 4번 스킬 시전을 우선하도록 정책을 개선하고(`META-F008`), Meta Re-Audit #1에서 적발된 `current_safe_zone` 메서드명 오타를 `is_in_safe_zone()`(`safe_zone_at()` 폴백)으로 수정해 안전지대 내부 주차 탈것 `X` 회수가 성벽 밖 몹에 의해 가로채이지 않도록 보장했습니다(`META-F011`).
  - `game/persistence.py:_restore_player()`에서 레거시 `v1~v3 → v4` 마이그레이션 시 `0 < unlock_level <= player.level` 조건의 레벨 해금 스킬을 자동 소급 해금합니다(`META-F009`).
  - 전 항목 전용 회귀 테스트 `tests/test_meta_audit_1_regressions.py`(`9`건, `META-F011` 안전지대 내부 회수 단언 포함) 추가 및 `tests/test_tier5_hardening.py`·`tests/test_v080_phase1.py` 정합화 (총 **`55` 모듈 `868` 테스트**).

## [0.8.0] - 2026-12-30

> **`v0.8.0` 컨텐츠 5배 확장 · 3단계 몬스터 리쉬 AI · Opt-in `.glb` 인프라 & `128×128` 텍스처 통일 · UI/HUD 전면 개편 (`ADR-015`~`ADR-018`)** — Phases 1~4 구현(`977ca97`), Turn 12 전수 실실행 종합 감사 보완(`7bad685`, `2 Critical + 17 Major + 11 Minor + XPF-F008` 전량 수정), 그리고 **Turn 13 독립 재감사 `PASS`(`docs/audit/audit_report_13.md`, `a588469` — Turn 12 `31/31` + 보너스 `5`건 전량 `Verified`, 회귀 및 잔여 결함 `0`건, CI `52595384383`/`52597132871` `858 passed, 0 warnings`, Windows `.exe --self-check OK: i18n=1280 wavs=29 atlas=75499 bytes models=0 frozen=True`, `PYZ.pyz` `57/57` 모듈)**를 확정해 발행하는 메이저 릴리스입니다.

### Turn 12~13 전수 실실행 종합 감사 보완 및 최종 승인 (`docs/audit/audit_report_12.md` → `audit_report_13.md` `PASS`)
- **`DBG-F036` (`Critical`, `harvest_yield_bonus` 배치 블록 무한 복제 & 34개 차익거래 차단)**: `game/simulation.py:_mine_block()`에서 채굴 직전 `world.deltas` 배치 셀 여부를 확인해 플레이어 배치 블록의 `harvest_yield_bonus`를 0으로 차단하고, `game/economy.py:HARVEST_YIELD_ELIGIBLE_BLOCKS`(천연 비설치 광석·약초·덤불/꽃 `22`종) 화이트리스트와 `hyb=0.0`/`1.0` 양 구간 `Fraction` Bellman-Ford `verify_zero_arbitrage()`(차익 `0`건, 중앙 마진 `1.2797`)를 강제했습니다.
- **`DBG-F037` (`Critical`, `large_chest` 저장/재로드 데이터 손실 수정)**: `game/persistence.py:restore_snapshot()`의 `valid_chest_ids`에 `_CHEST_STRUCTURE_TYPES = frozenset({"chest", "large_chest"})`를 적용해 `large_chest` 36칸 전체가 `SaveStore` 디스크 왕복 후에도 100% 보존되도록 수정했습니다.
- **`IMP-F024`~`F026` (`Major`, 도달성 380/380 · 특수 화살/폭탄 9종 · 원거리 투사체 시너지)**:
  - `data/catalog/recipes.py`에 죽은 아이템 `13`종 레시피(연금대 `7` + 룬 제단 `6`, 총 **`298` 레시피** / 비보호 `295`)를 추가하고 `economy.py` `BASE_SELL_PRICES`에서 분리해 `380/380` 전 아이템 도달성 및 엄격 DAG·제로-차익거래를 달성했습니다(`IMP-F024`).
  - `game/bosses.py`·`game/lifestyle.py`·`game/simulation.py`에 특수 화살 `6`종(활 사격 시 자동 우선 소비 + 추가 피해/상태이상/`silver_arrow` +25%)과 투척 폭탄 `3`종(`frost_bomb`/`fire_bomb`/`shock_orb`, 광역 피해·상태이상·안전지대 차단)을 연결했습니다(`IMP-F025`).
  - `game/entities.py` `ProjectileEntity`에 `piercing`/`hit_ids`/`is_crit`/`bonus_damage`/`on_hit_status`/`source_is_turret` 필드를 추가하고 `combat.py`/`bosses.py`에서 `hunters_mark`(+30%)·`berserk_roar`(+12% 실피해 흡혈)·`arrow_volley` 관통·`shadow_step` 확정 치명타를 투사체 경로에 통합했습니다(`IMP-F026`).
- **`DBG-F038`~`F044` (`Major`, 전투·안전지대·보스 영속화·메셔·작물)**:
  - `damage_monster()`가 실제 적용된 피해(`float`)를 반환하도록 변경해 근접·7개 공격 스킬·지팡이 스플래시의 안전지대 경계 너머 디버프 주입 및 무제한 무료 흡혈을 차단하고 `venom_rain`/`meteor_strike`/`piercing_lunge`/`shadow_step`의 안전지대 진입을 막았습니다(`DBG-F038`).
  - `simulation.step()` 치사 DoT 직후 `_handle_player_death()` 즉시 실행 및 `execute_skill`/`use_consumable`/`perform_attack`/모닥불 치유의 `PLAYING and hp > 0.0` 가드를 추가했습니다(`DBG-F039`).
  - `combat.py:grappling_hook`에 `raycast_voxel` 시선(LOS)·안전지대 선분 교차·`0.35m` 스웹트 AABB·바닥 고체 검사를 추가해 석벽 관통 및 공허 위 텔레포트를 차단했습니다(`DBG-F040`).
  - 원거리 적/보스 `8/8`종의 `EnemyDef.on_hit_status`를 투사체로 전파해 비-안전지대 플레이어 피격 시 정상 발동하도록 수정했습니다(`DBG-F041`).
  - `boss_phase` 상한을 `3`으로 확장하고 `WorldSnapshot` `v4`에 `active_bosses`(최대 `8`체, `active_boss` 하위 호환 유지)·`active_boss_escorts`(최대 `24`체)를 저장·복원하도록 보강했습니다(`DBG-F042`, `DBG-F051`).
  - `world/mesher.py:_append_herb_cross` Quads 0 & 1의 Panda3D `y-up-left` 반전 법선을 교정해 전 40블록·49청크 `bad_winding == 0`을 복원했고(`DBG-F043`), `simulation.py` 미성숙 작물 채굴 시 `CROPS[crop.crop_id].seed_item`을 반환하도록 수정했습니다(`DBG-F044`).
- **`DBG-F045`~`F046` (`Major`, 가방/상점 필터 통합 & 검색창 입력 격리)**: `inventory.classify_item_category()`로 `380/380` 전 아이템을 `gear`(120)/`resource`(146)/`consumable`(114)으로 통일해 가방(`86`종) 및 상점 포션(`32`종) 누락과 `kind="consumable"` 정렬 버킷을 교정했고(`DBG-F045`), `hud._craft_search_field.active == True` 동안 `app._on_input()` 전역 단축키를 억제(`Enter` 제출/`Esc` 닫기)했습니다(`DBG-F046`).
- **`DBG-F047`~`F049`, `SEC-F009`~`F011`, `DBG-F053` (`Major`/`Minor`, Opt-in GLB Panda3D 실호환 · Fail-Closed 보안 · OOM/스테이징)**:
  - `GlbRigHandle.set_local_offset()`(`setPos` 우선)·`set_tint()`(`setColorScale` 우선, 텍스처 GLB 중립 `(1,1,1,1)` 틴트)를 추가하고 `entity_renderer.py`를 전환해 실제 Panda3D `NodePath`/`Actor` 크래시와 무작동을 해소했으며, `(resolved_path, mtime_ns, size)` SHA·템플릿 캐시 및 `actor is not root` 이중 `removeNode()` 방지를 적용했습니다(`DBG-F047`, `DBG-F053`).
  - `model_loader.py`에서 64-hex `sha256` 필수 Fail-Closed(`SEC-F009`), `height` 유한/`(0, 100]`/`OverflowError`/`bool` 차단(`SEC-F011`), `schema_version` 비-`bool` 검증을 `validate_model_registry()`와 `try_build_glb_rig()` 양쪽에 적용했습니다.
  - `tools/import_glb.py`에서 퇴화 메쉬(`raw_h < 1e-4`, `h2 < 1e-4`) 거부 및 임시 스테이징 `--verify` 원자적 교체/롤백(`DBG-F048`), 전 버퍼/애니메이션 `math.isfinite` 및 `0 <= idx < v_count`(`DBG-F049`), bufferless `accessor.count` 상한(`<= 4_000_000`, `<= 64 MB`)·`bool`-as-`int` 거부·`images[*].bufferView`/`WEIGHTS_0` 경계 검사·반복 스택 DFS(`depth <= 256` + 순환 탐지)(`SEC-F010`), `pure` 백엔드 중복 지오메트리 추출 제거를 적용했습니다(`registry.json` 빈 `{}` 유지).
- **`IMP-F027`~`F030`, `DBG-F050`~`F052`, `SEC-F012`~`F013` (`Minor` 11건) & `XPF-F008`**:
  - `ko.json` `1,280`키(`+20`: `status.*` `9`키, `label.shop_empty_filter`, `label.tt_*` `10`키) 및 `X`/`K` 조작키 안내 갱신, `INVENTORY` 중 `K` 전환, 툴팁 `10`종 확장 스탯 + 전 `7`슬롯 `[정보]` 버튼, `STATUS_NEG_BG`/`STATUS_POS_BG` 배경 적용, `pyproject.toml` `"data/models/*.json"` 추가, 루트 D3D 문서 10종 동기화(`IMP-F027`~`F030`).
  - `poison` DoT `3.5` SSoT 통일, `crystal_fishing_rod` 사거리 `7.5`/보너스 `0.25` 및 대시 스태미나 클램프, `venom_rain` `4.0s` 독 장판·`meteor_strike` `0.6s` 예고 장판(`IMP-F028`); 수중 캠프/안전마진 위배 스폰 차단·언로드 DoT 전 원거리 디스폰·`MAX_ACTIVE_MOBS=36` 레어 미끼 캡·안전지대 경계 `stuck_timer`·탑승 대시 하차(`DBG-F050`); 장비 해제 시 `shield` 클램프·포탑 투사체 명중 상태이상·`upgrade_gear("body")` 별칭(`DBG-F051`); HUD/여관 `effective_max_stamina()`·오버레이 `[X]` 클릭 가드·`app.craft_recipe()`/`upgrade_gear()` `INVENTORY`+생존 가드(`DBG-F052`).
  - `StatusEffectInstance` `OverflowError`/상한 및 `persistence.py` `SKILLS`/`ENEMIES` 화이트리스트·`equipped_skills` 중복 제거·복원 `shield` `50%` 클램프(`SEC-F012`), `hud.py` 전 수치 경로 `±1e308`/`NaN`/`10**5000` 정제(`SEC-F013`), 그리고 전 항목 회귀 스위트 `tests/test_turn12_audit_regressions.py` 추가(`XPF-F008`).

### Phase 1 — 내부 시스템 · 채집 기반 · 상태이상 · 7슬롯 장비 · 스키마 `v4` · 3단계 리쉬 AI (`ADR-015`, `ADR-016`)
- **모듈형 카탈로그 패키지 (`src/voxel_frontier/data/catalog/`)**: 단일 `catalog.py`를 `12`개 도메인 모듈(`__init__`, `i18n`, `blocks`, `status_effects`, `items_gathering`, `items_consumables`, `items_equipment`, `items_structures`, `recipes`, `enemies`, `skills`, `milestones`)로 분할하고 기존 공개 심볼을 100% 재수출했습니다.
- **채집 기반 & `ATLAS_VERSION=4` (`8×8`, `512×512`)**: `BlockId`를 `21 → 40`종(신규 광석 `8` + 원목 `3` + 약초 `8`, `SURFACE_MATERIALS` `40`종)으로 확장하고, `render/atlas.py`를 `ATLAS_VERSION=4`(`GRID=8`, `TILE_PX=32`, `UPSCALE=2`, `512×512` `64` 고유 타일)로, `world/mesher.py`를 `ATLAS_GRID=8` + 약초 교차 쿼드(`16v/8t`)로 업그레이드했습니다(`WorldGenerator.sample_column()` 비트 동일 유지). 작물 `6`종(`CROPS`)과 바이옴·시간대별 낚시 `12`종(`FISHING_LOOT_TABLE`, 초기 들판 주간 `raw_fish` 호환 보존)을 추가했습니다.
- **7슬롯 장비 · 세트효과 · 공용 `StatusEffect` `9`종 · `4`슬롯 스킬 로드아웃 · 스키마 `v4`**:
  - `EQUIP_SLOTS = ("weapon", "offhand", "tool", "head", "body", "boots", "accessory")` 및 `EquipmentMap`(`"armor" ↔ "body"` 투명 별칭), `INVENTORY_SIZE=54`(`sort_backpack`/`consolidate_stacks`/`filter_indices`), `CHEST_SIZE=36`, `CURRENT_SCHEMA_VERSION=4`(`v1/v2/v3 → v4` 무손실 자동 마이그레이션)을 구현했습니다.
  - 신규 `game/status.py`에 9종 공용 상태이상(`bleed`/`burn`/`chill`/`freeze`/`poison`/`stun`/`shield`/`haste`/`armor_break`, 보스 빙결/기절 면역·보호막 50% 상한·안전지대/여관 부정 상태 정화)을 추가하고, `4`슬롯 스킬(`R/V/C/X`, `app.py` `X` 탈것 회수 우선 공존)을 배선했습니다.
- **전 몬스터 3단계 리쉬 · 원점복귀 · 원거리 디스폰 · `MAX_ACTIVE_MOBS=36`**: `MonsterEntity`에 `home_pos`/`ai_state`(`idle`/`chase`/`returning`)/`tier`/`escort_leader_id`/`camp_id`를 추가해 부하 `18m` 어그로 동기화, 보스 귀환 `12%/s` HP 회복, `6s` 끼임 로드 지상 복귀(미로드 `ensure_chunk` 금지), 원거리 디스폰(`64/96/120m`) + 경량 `elite_camps`(상한 `256`, `<=52m` 재방문 복원), 전역 `MAX_ACTIVE_MOBS=36`(`24+12`) 자동 정리를 구현했습니다.

### Phase 2 — 5배 컨텐츠 확장 · 15스킬 · 40몬스터(중간보스 8 + 레어보스 5) · 380아이템 제로-차익거래 (`ADR-015`, `ADR-016`)
- **카탈로그 5배 확장**: **`ITEMS=380`**(기존 `79`+Phase 1 `40`+신규 `261`: 7슬롯 장비 `120`·`10`종 3피스 `SET_BONUSES`·음식/물약/스킬서 `9`/미끼 `5`/화살·폭탄 `100`·채집/소재 `115`·구조물/탈것/증표 `45`), **`RECIPES=285`**(Turn 12에서 `298`로 확장; `8` 제작대, 엄격 비순환 DAG · 미사용 자원 `0`), **`STRUCTURES=40`**(신규 제작대 `3` + 레어보스 트로피 + 대형 보관함/성벽/철문/가로등/포탑 `3`/함정 `3`).
- **15종 액티브 스킬 & 40종 몬스터/16보스**: `SKILLS=15`(Lv3/4/6 자동 해금 `3` + 스킬서 `9` + 기존 `3`, 7종 무기군·화살통/마도서 차별화, `is_offensive` 안전지대 분기), `ENEMIES=40`/`MOB_PHYSICS=40`(일반 `24` + 중간보스 `8` + 레어보스 `5` + 메인보스 `3`, 혼합 `escort_squad`, 보스 패턴/페이즈/골드·전리품 보상, `PEDESTAL_SPECS` `MAIN_BOSS_IDS` 격리).
- **2계층 제로-차익거래 경제 & 3D 절차적 비주얼**: `economy.py` `SELL_PRICES=374` + `PROTECTED_ITEMS=6` = `380` 및 `verify_zero_arbitrage()`(`Fraction` Bellman-Ford 중앙 마진 `1.2800`, 차익 `0`건), `world_renderer.py`/`mesh_builders.py`/`entity_renderer.py` 전 `40`종 구조물 및 `40`종 몬스터(중간보스 왕관·레어보스 신화 링) 3D 렌더링.

### Phase 3 — Opt-in 100만+ `.glb` 변환 CLI · 런타임 로더 · `128×128` 텍스처 통일 (`ADR-017`, `ADR-018`)
- **`tools/import_glb.py` (`src/` 외부 개발 도구)**: 순수 Python(`struct`/`array`/`json`) + `Pillow` 스트리밍 적응형 3D 격자 정점 클러스터링(`1,003,520 → 1,772` tris `15.88s`, `JOINTS_0`/`WEIGHTS_0` 상위 4본 합 `1.0`·`skins`/`animations` 보존, 선택 Blender 가속, `128×128` RGBA PNG/`2×2` 아틀라스 베이크, `--verify`/`--remove`, `AST_SEC=0`, `numpy` 미사용).
- **Opt-in 런타임 로더 (`render/model_loader.py`) & 빈 기본 레지스트리 (`data/models/registry.json`)**: 기본 `registry.json`은 `{"schema_version": 1, "models": {}}`(번들 `.glb` `0`건)으로 `0ms` 절차적 폴백을 보장하고, 등록 시에만 심볼릭 링크/경계/SHA-256 검증 후 지연 `direct.actor.Actor` 로드 및 `idle/walk/attack/hurt/die` 클립 매핑을 수행합니다. `voxel_frontier.spec`에 `data/models` 번들링을, `app.py --self-check`에 `validate_model_registry()`(`models=0`) 검증을 통합했습니다.
- **`128×128` 절차적 텍스처 통일 (`render/atlas.py`, `mesh_builders.py`, `entity_renderer.py`)**: 상한 `128` 캐시 기반 `build_character_texture_128()`/`load_character_texture_128()`로 히어로·`40`종 몬스터·`5`역할 NPC에 `128×128` 텍스처를 일관 적용하고 `EntityRenderer`에 Opt-in `try_build_glb_rig()` 훅을 통합했습니다.

### Phase 4 — UI/HUD 전면 개편 · `app.py` 배선 · `ko.json` `1,260`→`1,280`키 (`ADR-015`~`ADR-018`)
- **`render/hud.py`, `render/ui_theme.py`, `app.py`, `data/i18n/ko.json`**:
  - `show_inventory`: `7`슬롯 장비창 + 세트 효과 요약 + 확장 스탯(공격/방어/치명/흡혈/반사/이속), `54`칸 배낭(페이지·`4`필터 탭·`정렬`/`병합`/`스킬 (K)` 버튼), `8`제작대 `11`카테고리 탭·스테이션 필터·검색·페이지네이션.
  - `show_storage` (`36`칸 보관함 + `54`칸 배낭 + `백팩 모두 넣기`), `show_shop` (카테고리 필터 탭 + `374` 판매 품목 페이지네이션).
  - 상시 HUD: `4`슬롯 동적 스킬바(`R/V/C/X`), `9`종 활성 상태이상 표시 바, `show_skills(sim)` (`K`/`Esc`, `15`스킬 장착/해제 모달 + `_skills_open` 입력 격리), 중간/레어/메인 보스 티어 배지 + 호위 수 보스바, 미니맵 정예 캠프(주황)/레어보스(금·보라) 핍 — 전 상시 위젯 정상 프레임 `.text` 쓰기 `0`회(dirty-check) 및 전 모달 `**_click_kw(...)` 유지.
  - `data/i18n/ko.json` `1,260`키(Turn 12 보완으로 `1,280`키 확장; 중복 `0`, 미사용 `0`, `n=3,4,5` 한국어 약어 충돌 `0`, `hud.py` 하드코딩 한글 `0`).

## [0.7.1] - 2026-12-29

> `v0.7.0`(`fb722ef`)에 대한 **Turn 9 전 기능 실실행 종합 감사 보완(`9aacac2`, `7368783`)**, **Turn 10 독립 재감사 `PASS`(`1c07310`, `12/12 Verified`)**, 그리고 **Turn 11 최종 릴리스 승인 감사 `PASS`(`6cbc631`, `IMP-F023` `Verified`, GitHub Actions `52443606883` 4/4 `success` · `52443603300` 3/3 `success`, `VoxelFrontier-v0.7.1-windows-x64.zip` `71,830,831 B` SHA-256 `2cbcdf37...` 및 `PYZ.pyz` `44/44` 모듈 포렌식 검증 완료, 결함 `0`건)**을 확정한 안정화 패치 릴리스입니다.

### Turn 9~11 전 기능 실실행 종합 감사 보완 (`docs/audit/audit_report_9.md` → `audit_report_11.md` 최종 `PASS`)
- **`IMP-F020` (새벽 직전 안전지대 이탈 습격 무임승차 차단)**: `game/bosses.py:handle_day_cycle_events()`에서 야간(`NIGHT`) 안전지대 대피로 습격이 유예되거나 야간 중 안전지대에 머무른 경우 `_raid_sheltered_in_safe_zone = True`를 유지하고(유예 후 외곽 이탈 시 리셋 금지, 새벽 임박 `tod >= 0.87` 유예 스폰 생략), `game/persistence.py:restore_snapshot()`에서도 `DayPhase.NIGHT` 재로드 시 대피 플래그를 보존해 새벽 `raids_survived`/무피해 보상 우회를 원천 차단했습니다.
- **`DBG-F029` (포탈 이동 후 언로드 청크 포탑·함정·투사체 스래싱 & 원격 AFK 보스 킬 차단)**: `game/defense.py`(`has_turret_los`, `update_turrets`, `update_traps`)에 `is_chunk_loaded_at()` 가드를 추가해 언로드 청크의 벽 투시(X-ray LOS)·원격 사격·함정 발동을 차단했고, `game/bosses.py:update_projectiles()`에서 미로드 청크 진입 투사체를 즉시 정리하며 `is_water_if_loaded`/`get_water_surface_y_if_loaded`/`is_solid_if_loaded`/`get_block_if_loaded`로 전환해 `ensure_chunk()` 재생성 루프를 제거했습니다.
- **`DBG-F030` (0 HP 사망 틱 자동저장/재로드 & 웨이포인트·포탈·상점 이중 사망 방지)**: `app.py:_update()`에서 `mode == GameMode.PLAYING and sim.player.hp > 0.0`일 때만 자동저장을 허용하고, `persistence.py:restore_snapshot()`이 복원 `hp <= 0.0` 시 `GameMode.DEAD`를 유지하며(`app.py:_enter_world()` `show_dead(sim)` 연동), `transport.py:teleport_to_waypoint()`·`settlements_runtime.py:teleport_to_portal()`·`economy.py:find_nearby_shop_settlement()`에 `mode`/`hp > 0.0` 가드를 통일했습니다.
- **`DBG-F031` (`start_city` 진입 지선·다리 강 한가운데 절단 해소)**: `world/settlements.py` `spur:start_city:spawn` 종점 탐색에 스폰 보호 구역 직전 건조 강둑(`z = -6` 등 4방위 외곽 + 스폰 측 건조 보행·`|dy| <= 1` 검증)을 포함하고 `allow_wet_end=False`로 전환해 다리가 수면 위에서 끊기지 않고 건조 강둑에 완전 접지되도록 수정했습니다.
- **`DBG-F032` (도로/다리 2D 4-인접 `|dy| <= 1` 절벽 제거)**: `world/settlements.py:_prepare_deck_maps_and_finalize_piers()`에 거점 게이트·스폰 지선 상한을 보존하는 O(|V|) 버킷 큐 2D 4-인접 1-Lipschitz(`|dy| <= 1`) 완화를 추가하고 중심선·교량 셀·연석·교각 상단을 일괄 동기화해 다중 차선 및 인접 도로의 `2~6`블록 수직 절벽을 `0`건으로 제거했습니다.
- **`IMP-F021` / `IMP-F022` / `IMP-F023` / `DBG-F033` / `DBG-F034` / `DBG-F035` / `SEC-F008`**:
  - `world/settlements.py`: 도로변 여관 본채를 북서 사분면 `[-4..-2, -4..-2]`로 배치하고 4방위 3폭 중앙 십자 입구 헤드룸을 개방했으며, `start_city:signpost_approach` 받침·이정표 셀을 `SettlementPlan._facility_protected_cells`(`is_protected_block`)에 등록했습니다(`IMP-F021`).
  - `BUILD_GUIDE.md:94,119-120` 릴리스 태그 예시를 현행 버전(`v0.7.1`)으로 동기화하고 `hud.py:show_storage`/`show_waypoint` 닫기 버튼에 `**_click_kw(...)`를 통일했으며(`IMP-F022`), `spec.md` §8 디렉터리 트리 주석 4줄(`L129, 134, 188, 221`)을 최신 수치와 일치시켰습니다(`IMP-F023`).
  - `render/entity_renderer.py`: `_sync_npcs()`에 `is_chunk_loaded_at(nx, nz)` 가드를 추가하고 `_cached_ground_y()`가 미로드 청크 폴백(`y - 12.0`)을 캐시하지 않도록 수정해 NPC/정지 탈것 접지 그림자 영구 소실을 해소했습니다(`DBG-F033`).
  - `render/hud.py` `_refresh_minimap()` 도로/다리 오버레이 직접 dict 조회 + `_minimap_road_cache` 캐싱(`clear_transient_state()` 초기화, 베이스 재구축 `11.11 ms → 4.40 ms`, `-60.4%`) 및 `world/settlements.py:dilate_no_foliage()` 2-패스 분리 중복 제거로 프레임 스파이크와 콜드 플랜 생성 시간을 단축했습니다(`DBG-F034`).
  - `app.py:select_hotbar()`에 `PLAYING` 및 마일스톤/승리 오버레이 가드를 추가하고 `game/economy.py:shop_sell()`에서 `cur_gold + revenue > MAX_GOLD` 초과 판매를 아이템 미소비 `toast.gold_limit`로 거부하도록 보강했습니다(`DBG-F035`).
  - `world/chunk.py:ensure_chunk()`에서 `settlement_plan.is_protected_block()` 보호 블록에 대한 변조 `world_delta.json` 덮어쓰기를 필터링하고(`SEC-F008`), `game/lifestyle.py:_near_settlement_hearth()` 거점 중앙 화로 회복에 수직 `|dy| <= 4.0` 경계를 추가했습니다.
- **신규 회귀 테스트**: `tests/test_turn9_audit_regressions.py` (`11`건: `IMP-F020`~`F022`, `DBG-F029`~`F035`, `SEC-F008`, `XPF-F007`) 추가 (전체 `49` 모듈 `811` 테스트).

## [0.7.0] - 2026-12-27

> `v0.6.0`(`85d30a3`) 이후 수행된 **Turn 7 Windows 10 실기기 집중 감사 보완(`84ed3c2`)**, **Turn 8 전 기능 실실행 종합 감사 보완(`15692f2`)**, 그리고 **절차적 거점(도시·마을·길가 여관)·A* 도로·아치형 다리·도시↔마을 무료 포탈·상점 경제(`gold`)·14점 안전지대·우호 NPC 업그레이드(`S1~S4` + E2E + Final `F16` Tier 5 화이트박스 강화 + 독립 Victory Audit `VICTORY CONFIRMED`)**를 확정해 발행하는 릴리스입니다. 전체 테스트 스위트는 `800 passed, 0 warnings`(`48` 모듈), 한국어 i18n은 `536`키로 확장되었습니다.

### 거점·도로·다리·포탈·상점·안전지대 업그레이드 (`v0.7.0`, S1~S4 + E2E + Final F16)
- **S1 — 절차적 거점·도로망·아치형 다리·안전지대 공간 계획 (`core/types.py`, `world/settlements.py` 신규, `world/generator.py`, `world/chunk.py`)**:
  - `GameMode`에 `SHOP = "shop"`, `PORTAL = "portal"`, `INN = "inn"`을 추가했습니다(`BlockId == 21`, `EventKind == 34`, `CURRENT_SCHEMA_VERSION == 3` 계약 보존).
  - 시드 기반 결정론적 공간 계획 `SettlementPlan`(LRU-32 캐시, `world.settlement_plan` / `generator.settlement_plan`)을 도입해 **시작 도시 `start_city`**(`dist ∈ [22, 30]`, 스폰 보호 구역 `x ∈ [-12, 18], z ∈ [-5, 17]` 및 `SEED_4242_*` 8개 유적 청크 제외, 진입로·이정표로 스폰 직결) + **링 1 마을 2곳**(`dist 92..130`) + **링 2 변경 도시 1곳 · 마을 2곳**(`dist 175..235`) + **길가 여관 `2~4`곳**(도로 중심선 12블록 이내)을 밀집 방지 최소 거리(`City↔City ≥ 150`, `City/Village↔City/Village ≥ 85`, `City/Village↔Inn ≥ 45`, `Inn↔Inn ≥ 60`, 안전지대 `+6.0` 여유)로 배치했습니다.
  - 거점 등급별 오픈 안뜰 복셀 블루프린트를 기존 21종 `BlockId`만으로 구현했습니다: **도시(`25×25`, `safe_r=18`)** — 광장·포탈·상점·여관·공용 제작 구역(작업대/용광로/요리 솥/연금대)·민가 2채·성벽/성문/등불; **마을(`17×17`, `safe_r=14`)** — 광장·포탈·여관·민가 2채(상점 없음); **길가 여관(`11×11`, `safe_r=10`)** — 여관 본채·이정표(포탈/상점 없음).
  - MST + `1~2`개 루프 간선 기반 6블록 거친 A* 도로망(`|deck_y[i] - deck_y[i-1]| ≤ 1` 경사 보정, `+4` 머리 위 `AIR` 확보, 기존 도로 재사용 Y-분기 유도)과 강바닥 접지 교각·경사로·난간 및 나룻배 통항 여유(`y=15, 16`)를 보장하는 아치형 `BRIDGE_PLANK` 다리를 생성하고, `WorldGenerator.sample_column()`을 비트 동일 유지한 채 4-레이어 `ChunkOverlay`로 `generate_chunk_data()`에 통합했습니다.
- **S2 — 경제·상점·포탈·여관·우호 NPC·14점 안전지대·v3 영속성 (`game/economy.py`·`game/settlements_runtime.py` 신규, `game/{entities,day_night,transport,bosses,defense,lifestyle,landmarks,persistence,simulation}.py`)**:
  - `PlayerState.gold: int = 50`(`MAX_GOLD = 1_000_000_000`, `ITEMS` 자원 오염 없음, 사망 시 비드랍)과 `PlayerState.discovered_settlements: list[str]`를 추가했습니다.
  - **도시 상점 경제 (`game/economy.py`)**: 구매 `22`종(채집 재료 `15` + 기초 소비품 `7`), 판매 `73`종(제작품 원재료 대비 `+25~30%` 보상, 중앙값 `+29%`), 보호 `6`종(보스 증표·제단) 및 장착 장비 판매 제외를 적용하고, 정확 유리수(`fractions.Fraction`) 기준으로 모든 79아이템·57레시피·21블록 경로의 **수학적 제로-차익거래**(최대 비율 `61/87 ≈ 0.7011 < 1.0`)와 인벤토리 만석 시 핫바/배낭 원자적 롤백을 구현했습니다.
  - **포탈·여관·우호 NPC (`game/settlements_runtime.py`, `game/day_night.py`, `game/transport.py`)**: 도시·마을 전용 무료(`0G`, `1.5s` 쿨타임) 포탈 네트워크(`waypoint_obelisk`/`list_waypoints()`와 완전 분리, 공유 `_teleport_player_to()` 선로드·안전 착지), 무료(`0G`) 여관 완전 회복·귀환지 지정·`DayNightClock.advance_to_morning()` 아침 스킵(야간 습격 생존/무피격 보상 무임승차 차단), 도시 공용 제작 시설(`near_station()` 노출, `sim.structures`/`milestones` 비오염), 우호 NPC 5역할 하이드레이션 및 한국어 대사를 구현했습니다.
  - **14점 안전지대 봉쇄 & 보호**: 스폰(주변/초기/습격/보스 소환수)·야간 습격 억제·보스 소환/복원 외곽 재배치·몹 어그로 해제·경계 진입 차단 및 방사형 밀어내기·플레이어 공격/공격 스킬(`vital_surge` 허용)·피해·투사체 2D 선분-원 관통 차단·포탑/함정/습격자 공성 차단·거점/다리 보호 블록(`is_protected_block`) 채굴/배치/경작 차단·안전지대 아사 HP 클램프 및 화로 회복(`+1.2 HP/s`)·유적 6블록 회피를 전 경로에 적용했습니다.
  - **v3 하위 호환 영속성**: `CURRENT_SCHEMA_VERSION == 3`을 유지하며 `player.json`에 `gold`/`discovered_settlements`를 저장·검증하고(레거시 `v1–v3` 로드 시 `gold=0`, `discovered_settlements=[]` 폴백), 복원 시 활성 보스 안전지대 외곽 재배치 및 일시 포탈/안전지대 타이머 초기화를 수행합니다.
- **S3 — 3D 거점 시설·우호 NPC 모델·조명 (`render/{mesh_builders,world_renderer,entity_renderer}.py`)**:
  - `mesh_builders.py:build_npc_model()`(지연 import)로 상인·여관 주인·포탈 관리인·마을 주민·경비병 5역할 다부품 3D 실루엣과 부유 역할 엠블럼을 추가했습니다.
  - `world_renderer.py`에 `settlement_nodes`/`_settlement_anim`을 기존 `struct_nodes`/`crop_nodes`/`grave_nodes`와 분리 추가해 포탈 아치 소용돌이·부유 수정, 상점 천막·진열대, 여관 등불·간판, 도시 공용 제작 시설, 안전지대 경계석·지형 순응 32분할 결계 링을 렌더링하고, 인근 거점 등불을 6슬롯 `PointLight` 풀에 통합했습니다.
  - `entity_renderer.py`에 `npc_nodes`/`_npc_shadows`를 추가해 대기 호흡, 근접 시 플레이어 시선 회전, 16m 거리 제한 빌보드 이름표, 높이 감쇠 방사형 접지 그림자를 구현했습니다.
- **S4 — HUD·미니맵·상점/포탈/여관 모달·앱 배선·i18n·문서 (`render/{ui_theme,hud}.py`, `app.py`, `data/i18n/ko.json`, 루트 D3D 문서 10종)**:
  - `ui_theme.py`에 안전지대·골드·포탈·여관 시맨틱 토큰 5종 및 미니맵 도로/다리/도시/마을/여관/포탈 RGBA 토큰 6종(총 `11`종, `MINIMAP_CITY_RGBA=(255,232,110,255)` 등 기존 팔레트와 RGB 비중복)을 추가했습니다.
  - `hud.py`에 상단 중앙 안전지대 배지(`안전지대 · {name}`, 보스전 시 자동 양보), 좌상단 골드 표시(`골드 {gold}G`), 고대 수정지대 `"수정"` 힌트와 분리된 최인접 거점 나침반, 32×32 미니맵 도로/다리(델타 하단)·거점/포탈·외곽 최인접 방향 핍(`seed=42` 기존 픽셀 계약 및 `self._minimap_tex.apply()` 보존), `show_shop`/`show_portal`/`show_inn` 모달(`show_waypoint` 이후·`update_hud` 이전 배치, 신규 4종 콜백 기본값 `None`, 구매/판매 탭·`×1`/`×5`/`모두 판매` `999` 상한·장비/보호품 제외·툴팁·현재 포탈 비활성/미방문 클릭 가능·여관 1인자 콜백 폴백)을 구현했습니다.
  - `app.py`에 `shop_buy`/`shop_sell`/`teleport_portal`(카메라 스냅·`initial_burst=True`·환경음 갱신·`"waypoint"` SFX)/`rest_at_inn`(`"eat"`/`"milestone"` SFX 및 아침 환경음 갱신), `Esc` 닫기(`active_settlement_id` 초기화), 모달 단축키 격리, `_update()` `SHOP`/`PORTAL`/`INN` 동기화를 기존 `29` WAV(`SYNTH_VERSION=3`) 재사용으로 연결했습니다.
  - `data/i18n/ko.json`을 `430` → **`536`**키(S1 `+44`, S2 `+30`, S4 `+32`, 0 중복/0 미사용/0 하드코딩 한글)로 확장하고, 루트 D3D 문서 10종(`DESIGN_DECISIONS.md` `ADR-014` 포함)을 전량 동기화했습니다.
- **Final (`F16`) — Phase 1 + Phase 2 Tier 5 화이트박스 적대적 강화 (`simulation.py`, `lifestyle.py`, `settlements_runtime.py`, `persistence.py`, `entities.py`, `bosses.py`, `defense.py`, `landmarks.py`, `transport.py`, `hud.py`, `world_renderer.py`, `tests/test_settlement_tier5_hardening.py`)**:
  - **거점 보호·조회·화로·영속성·전투 경계 보완**: `can_place_active_at()`/`_try_place_active()`에서 일반 블록뿐 아니라 모든 구조물(`place_structure`)도 `is_protected_block()`으로 차단(`toast.settlement_protected`)하고 외곽 안전지대 링 배치는 유지했으며, `_in_reach()`에 엄격 정수 블록 좌표 검증(`_is_valid_block_xyz`)을 도입해 `float`/`bool`/범위초과 튜플에 의한 보호 우회 및 `Chunk.get()` `TypeError`를 차단했습니다. `near_station()`/`nearest_biome_direction()`/`active_ambient_track()`/`_in_reach()`/`nearest_interactable()`/`interact_nearest()`/`_dist_to_settlement_facility()`/`_has_melee_target_in_arc()`/`_ground_surface_material()`/`update_landmark_discovery()`(`radius` 검증 포함)/`lifestyle._near_settlement_hearth()`·`update_survival()`/`find_nearby_facility()`·`find_nearest_settlement_interactable()`(`max_dist` 검증 및 `Y` `1e7` 정합)에 유한·`1e7` 가드를 일관 적용하고, `list_settlements()`/`list_portals()`가 `±1.5e308` 좌표에서도 유한 거리를 반환하도록 수정했습니다.
  - **영속성 상한 일치 및 직접 호출 방어**: `persistence._MAX_COORD_ABS`와 `CropState.from_dict` 좌표 상한을 런타임과 동일한 `10_000_000`(`1e7`)으로 정렬하고 `restore_snapshot()`이 `sim.mode = GameMode.PLAYING`을 함께 초기화하도록 수정했습니다. `bosses.use_summon_item()`에서 비유한 플레이어 좌표 시 보스 토템 소멸을 사전 차단하고 `summon_boss()`의 초대형 `facing_x`를 `normalize_2d`로 정규화했으며, `update_ambient_spawns()`(`_clamp_dt` + `_is_finite_vec3`), `spawn_monster()`(엄격 bounded `int`), `update_monsters()`, `perform_attack()`, `damage_player()`, `handle_day_cycle_events`/`cast_skill`/`update_drops`/`defense.update_turrets`·`update_traps`·`find_blocking_defense_structure`/`_evict_monsters_from_safe_zone`(부유 몹 `NaN`/`10**400` Y 정제)/`teleport_to_waypoint()`(`_MAX_VEHICLE_COORD` 검증)의 직접 호출 좌표를 방어했습니다. `rest_at_inn()`은 문자열·`bool`·`<= 0`·`NaN` HP 부활을 거부하며 `_teleport_player_to()`는 탑승 차량 정지·`VEHICLE_TOGGLE(mounted=False)` 발행·`dash_inv_timer=0.0` 초기화를 수행하도록 통일했습니다.
  - **실엔진 Ursina 8.3 `_click_kw()`·HUD/미니맵·Panda3D float32 클램프**: `hud.py`의 `show_inventory`·`show_title`·`show_paused`·`show_dead` 내 모든 nullable `Button(on_click=...)` 10개 지점에 `_click_kw()`를 적용해 실제 Ursina 8.3.0 `TypeError` 크래시를 제거했습니다. `_safe_gold_value`(`[0, 1_000_000_000]`)·`_safe_int_value`(`>4,300`자리 `10**5000` 정수 상한)·XP 비율 나눗셈(`10**400`)·슬롯/핫바 수량·`base_attack + w_atk = inf` 공격력·미니맵 `±1e308` 뺄셈·`_cardinal_dir(NaN, NaN)`·부분 스텁 `.x`/`.z`를 방어하고, `world_renderer.py` `_sync_gravestones`/`_build_ward_ring` 좌표를 Panda3D float32 안전 범위 `[-1e6, 1e6]`으로 클램프했으며 `v0.7.0` 테스트의 미사용 import `12`건을 정리했습니다.
- **보안 · 테스트**: `gold`/`discovered_settlements`/상점 `qty`·`bool`·`MAX_TRADE_QTY=999`·`MAX_GOLD=1_000_000_000`/포탈·안전지대·영속성 좌표 경계(`1e7`)/`type(generator) is WorldGenerator` 캐시 격리/HUD·렌더러 적대적 입력 fail-closed를 적용하고, 신규 단위 테스트 4모듈(`test_s1_settlements_worldgen.py` `37`, `test_s2_gameplay_economy_safezone.py` `9`, `test_s3_render_settlements_npcs.py` `10`, `test_s4_hud_modals_app_smoke.py` `10`) + 요구사항 기반 E2E 4모듈(`tests/e2e/test_settlement_tier{1..4}.py` `114`: `48/48/12/6`) + Tier 5 적대적 강화 스위트(`tests/test_settlement_tier5_hardening.py` `25`)를 추가해 전체 **`800`개(`48` 모듈)** 테스트 스위트로 확장했습니다.

### Turn 8 전 기능 실실행 종합 감사 보완 (`docs/audit/audit_report_8.md`, `9423bee`)
- **`IMP-F017` (도끼 `weapon_axe` 근접 전투 우선화)**: `simulation.py:_handle_primary_secondary()`에 `_has_melee_target_in_arc()`·`_is_axe_mine_target()`을 도입해 `wood_axe`/`iron_axe` 좌클릭 시 전방 근접 타격 범위 내 몬스터가 존재하거나 비목재 지형 블록을 조준 중일 때 채굴 대신 근접 무기 공격(`perform_attack`)이 우선 발동하도록 수정했습니다(비전투 중 `WOOD_LOG`/`LEAVES`/`PLANKS`/구조물 벌목 유지).
- **`DBG-F023` (Turn 7 `_tick_trophy_summary` 캐시 회귀 수정)**: `simulation.py:_mine_block()` 및 `_try_place_active()`에서 구조물 제거/추가 직후(`effective_max_hp()` 클램프 이전) `self._invalidate_step_caches()`를 즉시 호출하고 `lifestyle.py:update_survival()`에도 `p.hp > max_hp` 안전 클램프를 추가해 보스 제단 철거 시 초과 HP 잔존을 원천 차단했습니다.
- **`DBG-F024` (낚시 동시 틱 자가 취소 해소)**: `lifestyle.py:find_nearby_water()`가 정수 오프셋 대신 플레이어 실수 좌표에서 타일 중심까지의 실제 2D 거리(`<= max_dist`)를 검사하도록 통일해 투척 가능 반경(`6.5`)이 `update_fishing()` 이탈 한계(`6.8`)의 엄격한 부분집합이 되도록 수정했습니다.
- **`DBG-F025` (야간 습격 수면 유실 및 0마리 빈 습격 방지)**: `bosses.py:handle_day_cycle_events()`에 외곽 반경 `[14.0, 21.0]` 16각도 재샘플링 및 다중 반경 안전 지상 폴백을 도입해 강 지형 시드(`seed=13, day=1` 포함)의 습격자 수면 유실을 해소하고, 실제 스폰 수(`spawned_count > 0`)로 `RAID_START`를 발행(0마리 시 `raid_active`/`raid_spawned_today` 초기화)하도록 수정했습니다.
- **`IMP-F018` (모닥불 최초 활성화 `+20 HP` 회복 복원)**: `simulation.py:_try_place_active()`에서 신규 배치 `campfire`를 미활성(`activated=False`)으로 초기화해 `spec.md` §10의 최초 `F` 점화·`+20 HP` 회복(`toast.campfire_healed`) 계약을 실게임과 일치시켰습니다.
- **`DBG-F026` (유적 HP 불변식 & 웨이포인트 텔레포트 선로드)**: `landmarks.py`에서 유적 횃불(`hp=40, max_hp=40`)과 전리품 상자(`hp=180, max_hp=180`) HP를 명시하고, `transport.py:teleport_to_waypoint()`에서 `collides_aabb()` 이전에 목적지 청크 로드·`_populate_chunk_landmarks()`를 선행하도록 순서를 수정했습니다.
- **`DBG-F027` (나룻배·광산 수레 고체 벽 충돌 검사)**: `transport.py`에 `_has_rowboat_clearance()`(`water_y+1..+2`)·`_has_minecart_clearance()`(`rail_y..rail_y+1`)를 추가해 고체 블록 내부 배치 및 석벽 관통 항해/주행을 차단했습니다.
- **`DBG-F028` (제작 `inv_full` 원자적 롤백 & 보스 AoE 수직 거리 제한)**: `crafting.py:execute_craft()`에 핫바/백팩 슬롯 스냅샷 복원을 적용해 `toast.inv_full` 실패 시 슬롯 배치를 100% 보존하고, `bosses.py:update_boss_special()` 3대 보스 AoE·2페이즈 충격파에 수직 `abs(p.pos.y - mob.pos.y) <= 3.5` 제한을 추가했습니다.
- **`SEC-F007` (변조 세이브·인벤토리 경계 강화 & `chunk.py` `floor` 정렬)**: `entities.py`에서 `CropState.from_dict`의 `0 <= y < WORLD_HEIGHT`·`VALID_CROP_IDS`·`growth` 기반 `stage` 정규화와 `VehicleEntity`/`GravestoneEntity` 빈 ID 거부를 강제하고, `persistence.py:restore_snapshot()`에서 대응 상자 구조물이 없는 고아 `sim.chests` 키를 정리하며, `inventory.py:add_item`/`remove_item`의 `bool`·`<= 0` 수량을 거부하도록 보강했습니다(`world/chunk.py:update_loaded_chunks()` 중심 청크 `math.floor()` 정렬 포함).
- **`IMP-F019` (문서 정합화) & `XPF-F006` 회귀 테스트**: 잔여 `SYNTH_VERSION=2`/`v2`(`spec.md`, `designs.md`, `BUILD_GUIDE.md`, `README.md`), 피치 `38°`(`designs.md`), 상단 배너 및 모듈 LOC를 동기화하고, 통합 `SimulationEngine.step()` 기반 회귀 테스트 `tests/test_turn8_audit_regressions.py`(`9`건)를 추가했습니다.

### Turn 7 Windows 10 실기기 집중 감사 보완 (`docs/audit/audit_report_7.md`, `7e4bfb2`)
- **`DBG-F019` / `XPF-F005` (2.5D 아이소메트릭 카메라 롤 제거 및 4방향 `Q`/`E`·`WASD` 정합화)**:
  - `app.py`에서 시작 시 `-16.23°` 롤과 `Q`/`E` 90° 회전 시 최대 `+177.48°` 상하 반전 롤을 누적하던 `camera.look_at()` 호출을 완전 제거하고, 제로-롤 명시 회전 `camera.rotation = (35.2644°, self.cam_yaw, 0.0)` 및 평행이동 전용 트라우마 셰이크로 교체했습니다.
  - 오프스크린 스모크(`--smoke-frames`) 종료 직전 실제 Ursina 8.3.0 / Panda3D 런타임에서 `camera.lens.get_near() < 0`, `get_far() >= 200`, 4각(`45°/135°/225°/315°`) `E` 회전 시 `abs(camera.rotation_z) < 1e-3`, `abs(camera.right.y) < 1e-3`, `WASD` 이동 벡터 정합(`dot >= 0.999`), 구름 전방 비차폐 불변식을 직접 단언하도록 추가했습니다.
- **`DBG-F020` (직교 클립 평면·시각 `cam_yaw` 입력·수평면 조준·4방향 하늘/구름 보정)**:
  - `app.py`의 무효 속성 오타 `camera.clip_near`/`clip_far`를 실제 Ursina/Panda3D 속성 `camera.clip_plane_near = -80.0`, `camera.clip_plane_far = 220.0`으로 교정했습니다.
  - `app._update()`에서 `_update_camera(dt)`를 마우스 조준/입력 계산보다 먼저 실행해 1프레임 카메라 지연을 제거하고, 목표 각도 `cam_yaw_target` 대신 현재 시각 각도 `self.cam_yaw`를 `InputState`·`world_renderer.cam_yaw`·`hud.cam_yaw`에 전달하도록 수정했습니다.
  - 전투 조준 `(ax, az)`을 직교 마우스 광선과 플레이어 수평면(`y = p.y + 0.9`) 교점으로 계산해 고지대 블록/기둥 시차 왜곡을 제거하고(블록 채굴/배치 `raycast_voxel`은 유지), `world_renderer.py:_animate_clouds_and_sky()`가 `cam_yaw` 기준으로 구름·태양·달·별을 배치해 `Q`/`E` 회전 시 구름이 카메라 앞을 가리지 않도록 수정했습니다.
- **`IMP-F015` (절차적 멀티바 음악 BGM 전면 개편 및 60Hz `setVolume()` 스팸 제거)**:
  - `audio/synth.py`를 `SYNTH_VERSION = 3`(기존 Windows 캐시 자동 재생성)으로 올리고, 3.0~3.5초 정적 사인 드론 6종(`ambient_meadow`/`forest`/`mountain`/`crystal`/`night`/`boss`)을 12.8~16.0초 8마디 화성 진행·베이스·아르페지오·멜로디·타악(보스전) 기반 무심(seamless wrap) 멀티바 루프로 전면 교체했으며, 인프로세스 결정론적 WAV 바이트 캐시와 `array("h")` 직렬화로 생성 속도를 최적화했습니다.
  - `render/audio_player.py`에 `_last_ambient_applied_vol` dirty-check를 도입해 동일 트랙/볼륨의 60Hz `set_ambient()` 호출 시 중복 `setVolume()` 호출을 차단했습니다.
- **`DBG-F021` / `IMP-F016` (Windows 10 프레임 병목 해소 & 미니맵 시야 화살표)**:
  - `render/hud.py:update_hud()`의 `24~26`개 `Text`/`Button`/게이지 속성을 전수 dirty-check(`_set_text_if_changed` 등)하여 동일 상태 프레임의 Ursina `TextNode` 메시 재빌드를 `0`회로 줄였고, 유휴 `_hurt_flash`를 `enabled=False`로 비활성화했습니다.
  - `hud.py:_refresh_minimap()`에 4블록 격자 양자화, `world.get_cached_column()` + 컬럼 캐시, 단일 패스 델타 검증을 적용하고, `simulation.py:nearest_biome_direction()`을 청크 `(px//16, pz//16)` 단위로 캐시해 0.5초 주기 212~271ms 프리징을 해소했습니다.
  - 미니맵 플레이어 마커에 현재 `cam_yaw` 정면을 가리키는 고대비 흰색 시야 화살표(`MINIMAP_ARROW_RGBA`)를 추가하고 `cam_yaw` `>= 5°` 회전 시 즉시 갱신하도록 연결했습니다.
  - `CropState.hydrated`를 `world.edit_version` + 1.5초 타이머로 캐시해 `lifestyle.py`와 `world_renderer.py:_sync_crops()`의 20개 건조 작물 매 프레임 반복 스캔(20.91ms/frame)을 제거했습니다.
- **`DBG-F022` (청크/메셔/레이캐스트/VFX/드로우콜 최적화)**:
  - `world/physics.py:raycast_voxel()`을 `get_block_if_loaded()` 및 `extra_targets_2` 인자로 전환해 미로드 청크 생성 및 프레임당 `set` 합집합 할당을 제거했습니다.
  - `world/generator.py`의 중복 `fbm2d(seed+53)` 노이즈를 통합하고 `Chunk`에 `16×16` `biomes`/`surfaces` 캐시를 추가했으며, `WorldMap.update_loaded_chunks(..., max_new_chunks=2)`로 보행 중 청크 생성을 거리순 분산(프레임당 최대 2청크)했습니다.
  - `world/mesher.py`에서 Panda3D `y-up-left` 전면 와인딩 교정 후 청크 엔티티를 `double_sided=False`로 전환(실엔진 스모크 스크린샷 백페이스 홀 `0`건 육안 검증), `_block_micro_variation()`을 면 컬링 이후로 이동, 6면 매립 블록 즉시 스킵 및 `FLOWER_PATCH`/`BERRY_BUSH` 폴리곤 `-84%` 경량화를 적용했습니다.
  - `render/shaders.py` `panda3d.core` 벡터 클래스 캐시, `render/vfx.py` 엔티티 풀링(`clear_pool`), `render/entity_renderer.py` 플로팅 텍스트 풀링·영웅 무기/방어구 dirty-check·정지 엔티티 접지 그림자 캐시, `render/world_renderer.py` 비애니메이션 정적 구조물 `flatten_strong()` 병합, `simulation.py` 틱 단위 `_blocked_structure_cells()`/`trophy_buff_summary()` 캐시를 적용했습니다.
- **신규 회귀 테스트**: `tests/test_turn7_audit_regressions.py` (`6`개 테스트: `DBG-F019`~`F022`, `XPF-F005`, `IMP-F015`, `IMP-F016` 전수 검증) 추가.

## [0.6.0] - 2026-12-25

> `v0.5.0`(`76e338d`) 이후 수행된 **그래픽 및 물리효과 표현 대폭 업그레이드(G1~G5 + E2E `gfx-phys-v1` + Final `F18` Tier 5 강화)** 및 **Turn 4~5 독립 감사(`docs/audit/audit_report_4.md` `1374a58`, `docs/audit/audit_report_5.md` `6afa1fa`) 보완** 후 **Turn 6 재감사(`docs/audit/audit_report_6.md`, `a43ef8f`) `PASS`**(지적 `0`건, `580 passed, 0 warnings`)를 확정해 발행하는 릴리스입니다. 외부 에셋·`numpy` 없이 순수 절차적 Python + Pillow + Ursina/Panda3D(GLSL 130)로 3D 조명·안개·수면·그림자·다관절 모델·물리 운동학·탄도·VFX·카메라·화면 비네트·품질 설정을 전면 업그레이드하고, Turn 4(9/9 `Verified`)와 Turn 5(`Major` 2건 `DBG-F015`/`DBG-F016` + `Minor` 3건 `DBG-F017`/`DBG-F018`/`IMP-F014`)를 전량 보완했습니다.

### Turn 5 독립 감사 보완 (`docs/audit/audit_report_5.md`, `6afa1fa`)
- **`DBG-F015` (원거리 엔티티·그림자·파티클 언로드 청크 스래싱 수정)**: `world/chunk.py:WorldMap`에 청크를 생성하지 않는 조회 헬퍼(`is_chunk_loaded_at`, `is_solid_if_loaded`, `is_water_if_loaded`, `get_water_surface_y_if_loaded`)를 추가하고, `transport.py`(`update_vehicles`, `_find_water_y`, `_step_rowboat`), `bosses.py`(`update_monsters`, `update_drops`), `entity_renderer.py`(`_find_ground_y_below`), `vfx.py`(`update_particles`)에 적용해 언로드된 원거리 청크가 매 틱·매 프레임 재생성되지 않도록 차단했습니다.
- **`DBG-F016` (보스 AABB 확장 후 `summon_boss()` 나뭇잎/지형 끼임 수정)**: `bosses.py:_find_clear_boss_spawn()`을 추가해 보스 실제 AABB(`half_w=0.79~0.95`, `height=3.2~3.6`) 기준으로 `collides_aabb()`를 검사하고 평지→1블록 단차→수면→수직 여유 순으로 충돌 없는 인근 좌표를 탐색하도록 수정했습니다(기본 시드 `4242` 및 밀집 숲에서 3대 보스 전원 비충돌 소환 및 정상 이동 확인).
- **`DBG-F017` (시뮬레이션↔렌더러 수직 오프셋 단일 기준 통일)**: `entity_renderer.py`에서 이미 시뮬레이션 위치(`veh.pos.y`, `fishing.bobber_pos.y`, `mob.pos.y`)에 반영된 `bob_offset`, `-bobber_dip`, `+hover_offset`의 중복 가감을 제거해 낚시 입질 잠수·부유 몹 히트박스·나룻배 파고/탑승자 높이를 일치시켰습니다.
- **`DBG-F018` (`EventKind.HIT` 방향성 피격 스파크 연결)**: `entity_renderer.py:708`에서 `pl.get("knock_dir")` 우선 조회(레거시 `"knockback_dir"` 폴백)로 수정해 `bosses.py`가 발행하는 실전투 `EventKind.HIT` 이벤트가 `vfx.spawn_directional_sparks()`를 정상 실행하도록 연결했습니다.
- **`IMP-F014` 및 비차단 품질 폴리시**: `spec.md`, `designs.md`, `LESSONS_LEARNED.md`, `IMPLEMENTATION_SUMMARY.md`, `audit_roadmap.md`, `README.md`, `SECURITY.md`의 잔여 수치(`404키`→`430키`, `1,391 LOC`→`1,403 LOC`, `nearest_reclaimable_vehicle` 시그니처, `NamedTemporaryFile(O_CREAT | O_EXCL)` 표현)를 동기화했고, `render/shaders.py` GLSL 130 `pow(max(..., 1e-5), exp)` `0.0` 방어, `.gitlab-ci.yml` 버전 정규식 점(`.`) 이스케이프, `tests/e2e/test_gfx_phys_tier1.py` Pillow 14 `get_flattened_data()` 전환(경고 16건 제거), `tests/test_turn5_audit_regressions.py`(`8`건)를 추가했습니다.

### Turn 4 독립 감사 보완 (`docs/audit/audit_report_4.md`, `1374a58`)
- **`IMP-F011` / `XPF-F004` (배치·탑승 탈것 실시간 회수 입력/HUD 배선)**: `game/transport.py:nearest_reclaimable_vehicle()`, `SimulationEngine.nearest_reclaimable_vehicle()`, `app.py:reclaim_nearest_vehicle()` 및 `PLAYING` `X` 키(`_on_input("x")`, 모달 오픈 시 차단)를 연결하고, `render/hud.py:update_hud()`에서 탈것 근접 시 `[F] {탈것}  |  [X] 회수`(`label.interact_prompt_vehicle`) 힌트를 표시하며 `ko.json`(`label.keybinds_body`)·`spec.md` §9.2·`designs.md`·`README.md`에 안내를 반영했습니다.
- **`DBG-F011` (원거리 작물 무한 청크 스래싱 수정)**: `game/lifestyle.py:is_crop_hydrated()`와 `find_nearby_water()`를 `sim.world.get_block_if_loaded(...) == BlockId.WATER` 기반으로 전환해 언로드된 원거리 청크 재생성을 차단했고, `render/world_renderer.py:_sync_crops()`에서도 로드된 청크 범위 내 작물만 수분 상태를 재평가하도록 수정했습니다.
- **`DBG-F012` (상호작용 모달 전환 동시 틱 사망 우회 차단)**: `game/simulation.py:step()`에서 `interact_nearest()` 실행 직후 `self.mode != GameMode.PLAYING`이면 잔여 전투/투사체 처리를 중단(`p.hp <= 0.0 and self.mode != GameMode.DEAD` 안전 사망 검사 포함)하고, 틱 종료 사망 가드를 `if p.hp <= 0.0 and self.mode != GameMode.DEAD:`로 강화했으며, `lifestyle.py:update_survival()`의 HP 회복 조건에 `0.0 < p.hp` 가드를 유지했습니다.
- **`DBG-F013` (부활 지점 청크 즉시 선로드)**: `SimulationEngine.respawn_player()`에서 `p.pos = p.respawn_anchor.copy()` 직후 `self.world.update_loaded_chunks(p.pos.x, p.pos.z, load_radius=LOAD_RADIUS)` 및 `_populate_chunk_landmarks(added, [])`를 호출해 `app.py`의 `initial_burst=True`가 첫 프레임부터 부활 지형을 렌더링하도록 수정했습니다.
- **`DBG-F014` (`--self-check` 기존 `saves/` 보존 · 부트스트랩 보정 · `.gitlab-ci.yml` 패리티)**: `app.py:_run_self_check()`가 실행 전 `saves/` 존재 여부(`had_saves`)를 기록해 기존 세이브 디렉터리가 있는 환경에서도 오탐 실패하지 않도록 수정했습니다. `packaging/pyinstaller_entry.py`에서 `--smoke-frames=N`(`=` 구문) 비대화형 감지와 `closed`/`os.devnull` `stderr` 판별을 보강했고, `app.py:_is_usable_stderr()`로 `os.devnull` 대상 중복 `StreamHandler` 부착을 제거했습니다. `.gitlab-ci.yml`의 `test_headless`를 `compileall -q src tests packaging`으로 확장하고 `build_package`/`release_tag`에 `pyproject.toml` 태그-버전 일치 검증을 추가했습니다.
- **`SEC-F006` (캐시/세이브 루트 심볼릭 링크 거부 & `SECURITY.md` 정합화)**: `SaveStore.__init__`, `render/atlas.py`, `audio/synth.py`에 디렉터리/파일/`.tmp` 심볼릭 링크 거부(`is_symlink()` + `is_relative_to()`)를 강제하고 `data/catalog.py:_LANG_RE`를 `\A...\Z`로 통일했으며, `SECURITY.md`를 `SEC-F005`/`SEC-F006` 실제 구현과 100% 일치시켰습니다.
- **`IMP-F013` (잔여 하드코딩 한국어 UI 문자열 전수 외부화)**: `app.py`, `game/simulation.py`, `game/bosses.py`, `game/lifestyle.py`, `render/entity_renderer.py`의 게임플레이 토스트·프롬프트·플로팅 텍스트 26종을 `data/i18n/ko.json`(`404` → `430`키)으로 외부화하고 `deposit_all_to_chest()` 빈 백팩 사유를 `"toast.backpack_empty"` 키로 통일했습니다.
- **`IMP-F012` (문서 버전·실측 수치·워크플로 명칭 동기화)**: `CHANGELOG.md` `[0.5.0]`, `DESIGN_DECISIONS.md` `ADR-011`, `spec.md` §8/§9.2/§15/§17, `designs.md`, `README.md`, `BUILD_GUIDE.md`, `IMPLEMENTATION_SUMMARY.md`, `audit_roadmap.md`, `SECURITY.md`, `LESSONS_LEARNED.md` 전반의 구 수치·모순 표현을 일괄 정리했습니다.

### 추가 (Added)
- **고밀도 절차적 텍스처 아틀라스 & 순수 PIL 마스크 (`render/atlas.py`, `ATLAS_VERSION=3`)**:
  - 네이티브 타일 해상도를 `16×16 → 32×32` (`TILE_PX=32, GRID=4, UPSCALE=2`, 기존 `256×256` RGBA PNG 크기 계약 `100%` 보존, `25,110` bytes, 결정론적 출력)로 4배 고밀도화해 베벨 석재, 수피 주름, 잔디 오버행, 나뭇잎 음영, 모래결, 발광 광석/수정, 수면 커스틱, 룬 슬레이트 16종 타일을 순수 `PIL.Image`/`PIL.ImageDraw`로 구현했습니다.
  - 순수 PIL 인메모리 생성기 `build_radial_shadow_image(size=64)`(4면 테두리 `alpha==0`)와 `build_vignette_image(size=128)`(중앙 `alpha==0`, 외곽 불투명 림, 흰색 틴트 마스크 지원)를 추가했습니다.
- **인라인 GLSL 130 지형·수면 셰이더 (`render/shaders.py` 신규)**:
  - PyInstaller 추가 데이터 파일 없이 인라인 GLSL 130 문자열 상수로 지형/수면 셰이더(`build_terrain_shader`, `build_water_shader`, `default_input={}`로 `world_root.setShaderInput` 전파)를 구현했습니다.
  - **지형 셰이더**: 반구 하늘/지면 앰비언트, 태양 방향광 + 미세 림, 스크롤 구름 그림자(`u_cloud_strength`), 2차 감쇠 점광원 6개(`u_pl_pos0..5`/`u_pl_col0..5`), 플레이어 중심 방사형 안개, 수정 자발광 보존(`v_color.a < 0.75` 시 야간 발광, 출력 `alpha=1.0`).
  - **수면 셰이더**: `world/physics.py:WATER_WAVE_PARAMS`와 1:1 동기화된 이중 사인 파동 변위·해석 법선(측면 하단 정점 고정), `p3d_ViewMatrixInverse` 태양 스페큘러 반짝임, 수심 그라데이션, 프레넬 반사, 애니메이션 해안 포말(`v_color.a > 0.80`), 방사형 안개 및 점광원 반사.
  - 스텁·구형 OpenGL 안전 폴백 헬퍼(`init_world_shader_inputs`, `update_world_shader_inputs`, `set_shader_input_safe`, `apply_additive_blend`, `apply_alpha_transparency`, `apply_depth_write`, `set_point_light_attenuation`)를 제공하며, Mesa `llvmpipe` 세그폴트 방지를 위해 `DirectionalLight(shadows=True)`/`lit_with_shadows_shader`를 영구 배제했습니다.
- **메셔 하늘/수관 그림자 · 바이옴 틴트 · 수심/해안 인코딩 · 풍부한 식생 (`world/mesher.py`)**:
  - O(N) `18×18` 패딩 컬럼 하늘/수관 그림자 맵 + 4방향 1블록 이웃 소프트 블리드(미로드 청크 생성 없음), 정수 해시 `±4%` 블록 미세 변주, 바이옴별 잔디/나뭇잎/식생 틴트, 수심(1~4+) 얕은 청록→깊은 남색 RGB 및 해안 인접 알파(`0.72` 개방 / `0.88` 모서리 / `0.94` 변), `CRYSTAL_ORE`/`CRYSTAL_BLOCK` 자발광 알파(`0.5`), 다중 꽃잎 `FLOWER_PATCH` 및 열매 달린 다층 `BERRY_BUSH`를 구현했습니다.
- **살아있는 월드 구조물 · 바이옴 부유 입자 · 하늘 연출 (`render/world_renderer.py`)**:
  - 구조물 `sig`(7-튜플)·작물 `crop_nodes`(3-튜플)·묘비 빛 기둥(`1`개) 계약을 보존하는 별도 프레임 애니메이션 패스를 추가했습니다: 점등 모닥불/횃불/용광로/요리솥 다층 흔들림 화염 + `12`개 풀 불씨/연기, 웨이포인트 석상·3대 보스 제단 회전 부유 수정 + 가산 빛줄기, 작물 바람 흔들림 + 수분 광택, `wood_door` 부드러운 경첩 보간, `arrow_turret` 표적 추적 포탑 헤드, 구조물 방사형 접지 그림자.
  - 고정 사전 할당 풀 기반 바이옴 부유 입자(`36`개: 꽃가루/반딧불이/낙엽/눈송이/비전 입자), 고고도 복셀 구름(`10`개), 태양/달/밤하늘 별(`18`개) 및 `set_quality("high"|"medium")` 품질 제어를 추가했습니다.
- **다관절 3D 영웅 · 몬스터 5종 · 보스 3종 · 탈것 · 투사체 & 동적 접지 그림자 (`render/mesh_builders.py` 신규, `render/entity_renderer.py`)**:
  - 영웅 다관절 팔(`_hero_arm_l`/`_hero_arm_r`, 하위 노드 `28`개), 대기 호흡, 속도 비례 달리기 기울임, 점프 스트레치 / 착지 스쿼시, 대시 런지 + 시안 잔상, 채굴 모션, 수영 스트로크를 추가했습니다(탈것 착석 `_hero_leg_l/r.rotation_x == -80.0` 유지).
  - 몬스터 5종(`slime`, `goblin`, `wolf`, `rock_golem`, `crystal_wisp`) 및 3대 보스(`forest_guardian`, `mountain_golem_boss`, `crystal_lord`) 고유 다부품 실루엣(`_body`/`_hp_bar`/`_crown`/`_p2_aura` 계약 유지), 바퀴/노가 움직이는 상세 `minecart`/`rowboat`(`pitch_deg`/`roll_deg`/`bob_offset` 반영), 진행 방향 정렬 투사체(`arrow`/`boulder`/`orb`/`bolt`) + 혜성 꼬리, 영웅·몬스터·보스·탈것·드랍 동적 높이 감쇠 방사형 접지 그림자를 추가했습니다.
- **물리 구동 VFX 시스템 (`render/vfx.py` 신규, `render/entity_renderer.py`)**:
  - 3D 회전 + 중력 + `world.is_solid` 스윕 바닥 바운스(반발 `0.42`, 마찰 `0.68`, 지지 블록 파괴 시 재낙하) 복셀 파편(`BLOCK_BROKEN` `particles[-1]` 색상 계약 유지), 무기 티어별(목/석/구리/철/수정) 가산 곡면 슬래시 호 리본, 16분할 원형 충격파(`kind=="ring"` `1`개 계약 유지 + 보조 `shockwave`), 대시 시안 잔상, 법선 정렬 투사체 스파크, 보스 AoE 펄싱 적색 예고 링(`telegraph_timer`/`telegraph_radius`), 6분절 장력 반응 현수선 낚싯줄 + 수면 파문, 점진적 채굴 균열 오버레이, `handle_physics_cues()`(10종 `PhysicsCue` 전수 처리) & `set_quality("high"|"medium")`를 구현했습니다.
- **코어 물리 · 재질 · 수면 파동 & `PhysicsCue` 버스 (`core/types.py`, `data/catalog.py`, `world/chunk.py`, `world/physics.py`, `game/simulation.py`)**:
  - `PhysicsCue`(10종: `land`, `jump`, `footstep`, `water_splash`, `water_wake`, `proj_impact`, `drop_bounce`, `rail_spark`, `mining_chip`, `telegraph`), `SurfaceMaterial`, `SURFACE_MATERIALS`(21 블록), `MOB_PHYSICS`(8 적 질량/강인도/모션 스타일), `CollisionResult`, `move_and_collide_detailed`(대시 벽 관통 방지 서브스테핑 + `wood_stairs` 전용 자동 스텝업, 1블록 `STONE` 벽 차단 유지), `compute_submersion`, `WorldMap.get_water_surface_y`(`WATER_SURFACE_OFFSET=0.84`), `sample_water_wave` / `WATER_WAVE_PARAMS`를 추가했습니다.
  - `SimulationEngine.emit_physics_cue()`(틱당 상한 `MAX_PHYSICS_CUES_PER_TICK=64`, fail-closed 정규화) 및 `consume_physics_cues()`를 추가했습니다(`EventKind` 34종 계약 유지).
- **헤드리스 운동학 · 전투 · 탄도 · 드랍 · 탈것 · 낚시 물리 업그레이드 (`game/{entities,simulation,bosses,defense,transport,lifestyle,persistence}.py`)**:
  - **플레이어 이동**: 표면 마찰 해제 감속(`STONE < SAND < SNOW < AIR`), 감쇠 `impulse_x/z` & 대시 관성 꼬리(첫 틱 `6.0 ±5%` 및 `dt=0.01` `2.0x` 버프 비율 유지), `0.12s` 점프 버퍼 + 프레임 독립 가변 점프 컷(`vel.y <= 4.2`), 아르키메데스 스프링 감쇠 수면 부력 + 해안 도약 보조 + 물보라/물결 큐, 무피해 착지 충격 텔레메트리(`land_impact`/`last_land_speed`) 및 발걸음/채굴 큐를 추가했습니다.
  - **전투/보스/함정**: 질량/강인도 비례 지수 감쇠 넉백(`kb_vel_x/z`), `HIT`/`PLAYER_HURT` 선택 페이로드 `knock_dir`/`knock_mag`, 플레이어 피격·보스 AoE 방사형 충격(`impulse_x/z`), `0.85s` 보스 AoE 예고 타이머/반경 + `"telegraph"` 큐, 아키타입별 몹 움직임(슬라임 도약, 정령/군주 부유, 몹 수면 부력/저항), `spike_trap` 상향 띄우기(`vel.y=4.2`)를 추가했습니다.
  - **탄도/드랍/탈것/낚시**: `wood_bow`·`mountain_golem_boss` 바위 포물선 중력 탄도 + 해석 고도 보정 + 정확한 DDA 표면 법선 `"proj_impact"` 큐(`arrow_turret` 고정 피해 `18` 유지); 아이템 드랍 분수 팝업·복셀 바운스(`0.42`)·수면 파동 부유·곡선 자기 유도; 관성 `minecart`(경사/코스팅/뱅킹/`rail_spark`)·`rowboat`(추력/수면 항력/드리프트/파동 부력/`water_wake`) + 무인 관성 주행(`update_vehicles`); `0.35s` 포물선 낚시 캐스팅(`phase=="waiting"` 즉시 진입 유지)·파동 출렁임·스프링 감쇠 입질 당김(`bobber_dip`/`line_tension`)을 구현했습니다.
  - 모든 신규 운동학 필드는 비직렬화(transient)로 설계해 `CURRENT_SCHEMA_VERSION=3` 및 `v1–v3` 세이브 호환성을 100% 유지합니다.
- **스프링 카메라 · 트라우마 쉐이크 · 화면 비네트 · 그래픽 품질 토글 (`app.py`, `render/ui_theme.py`, `render/hud.py`, `data/i18n/ko.json`)**:
  - 지수 감쇠 카메라 추종 + 속도/탈것 룩어헤드(`snap=True` 시 즉시 바이패스), 부드러운 `camera.fov` 줌 보간(`[12.0, 38.0]`) + 대시 FOV 킥 + 치명타 펀치 + 보스전 줌아웃, 착지 수직 딥(`player.land_impact` 및 `"land"` 큐 이중 연동), 방향성 트라우마 제곱 조화 쉐이크(`_shake_timer`/`_shake_amp`/원거리 억제/`respawn_player`/`return_to_title` 초기화 계약 유지), `PhysicsCue` 드레인·전달 브리지(기존 `29` WAV 재사용, 쿨다운·거리 감쇠 적용, 30번째 트랙 미추가)를 구현했습니다.
  - `ui_theme.py` 비네트 색상 토큰(`VIGNETTE_LOW_HP_RGB`, `VIGNETTE_WATER_RGB`, `VIGNETTE_BOSS_RGB`, `VIGNETTE_RAID_RGB`, `VIGNETTE_CALM_RGB`) 및 `hud.py` 단일 재사용 텍스처 방사형 화면 가장자리 비네트(우선순위: 저체력 `<30%` 심박 적색 펄스 > 수중 청록 틴트 > 보스 > 야간 습격 > 평온; HUD Z-순서 `_hurt_flash < toast < modal - 0.05 < play_min_z < _vignette` 엄수 및 `clear_transient_state()`/`show_title()` 초기화, 사망 시 유지)를 추가했습니다.
  - 일시정지 메뉴 `그래픽 품질` 토글(`높음`/`보통`, `HudController(..., on_graphics_quality=None)` 하위 호환 콜백, `set_graphics_quality_label()`, `app.set_graphics_quality()` → `world_renderer.set_quality()` + `entity_renderer.set_quality()` 일괄 연동) 및 `ko.json` 키 확장(총 `430`키)을 추가했습니다.

### 변경 (Changed)
- **라이브 안개 뿌연 현상 교정 & 점광원 2차 감쇠 (`render/world_renderer.py`)**: 무시되던 스칼라 `scene.fog_density = 0.0022`를 선형 범위 튜플 `(56.0, 118.0)`으로 교체하고, 6개 풀 `PointLight`에 2차 감쇠 `(1.0, 0.08, 0.028)`을 적용해 원경 가시성과 야간 국소 광원 입체감을 개선했습니다(`clear()` 기준 RGB 복원 계약 유지).
- **메싱 성능 최적화 (`world/mesher.py`)**: 256-엔트리 블록 LUT 및 지연 컬럼 바이옴 캐시 도입으로 수관 그림자·바이옴 틴트·수심/해안·풍부한 식생 추가에도 9청크 평균 메싱 시간을 단축했습니다(`~88.3ms → ~64.6ms/chunk`).

### 보안 (Security)
- **물리/셰이더/렌더/카메라/HUD 적대적 입력 Fail-Closed 방어**: `PhysicsCue` 틱당 상한 `64` 및 비유한/`bool`/`str`/`bytes`/공백 `kind` 거부, `shaders.py` 유니폼 값 타입 허용 목록(비어 있지 않은 문자열 이름 및 유한 스칼라·벡터·튜플 값 검증)·`update_world_shader_inputs` 단축/비시퀀스 폴백·`10**400` `OverflowError`·float32 `[0.0, 1e6]` 클램프, `entity_renderer`/`mesh_builders`/`vfx`/`world_renderer`/`hud`/`app`/`ui_theme`의 `NaN`/`±Inf`/`±1e308`/`10**400`/`bool`/`str`/`bytes`/언해시어블 ID 방어(`_cam_focus` float32 범위 클램프, 극단 `cam_yaw` 최단호 정규화, `_hit_stop`/`_shake_timer`/`utime.dt`/`riding_vehicle_id` 엄격 검증, `_vignette_tex is None` fail-closed 및 미니맵 `Texture`·`sim.world is None` 가드, 초경량 스텁 `setTransparency` 및 bare `object.__new__.clear()` 가드, 엄격한 `in_water`/`raid_active` 불리언 검사, `StructureInstance` 초대형 좌표 차단) 및 고정 풀 상한 유지, `export_snapshot` 비유한 스탯 폴백(`allow_nan=False`), `restore_snapshot` 일시 물리 상태·큐 초기화를 적용했습니다.
- **Final `F18` Tier 5 물리·시뮬레이션·영속성·프레젠테이션 경계 강화**: `world/physics.py` `_is_finite_num` `OverflowError` 가드, `world/chunk.py` `sanitize_world_deltas()` 및 `save_store.load_world()`/`set_block()`/`get_water_surface_y()` 좌표·델타 정제(변조 `world_delta.json`의 `NaN`/무효 `BlockId` 차단으로 재저장 깨짐 방지), `persistence.py` `max_hp`/`max_stamina`/`max_hunger` 상한(`100,000`) 클램프, `simulation.py`/`transport.py`/`lifestyle.py` 오염 탈것 강제 하차·이중 `NaN` 앵커/좌표(`>1e7`)/`NaN` HP·`play_seconds` 자가 치유·0 HP 자연/모닥불 재생 차단·사망/부활/텔레포트/탑승 시 `in_water`/`swim_submersion`/`dash_timer` 상태 리셋, `core/math_utils.py:normalize_2d` 및 `combat.py`/`bosses.py`/`transport.py`/`lifestyle.py`/`defense.py` 전수 적대적 `dt`/수치/오버플로우/`NaN` 충격량 방어, `app.py`/`hud.py` `respawn_player`/`_enter_world`/`teleport_waypoint` 비네트·플래시·히트스톱·쉐이크·`PhysicsCue` 초기화(`reset_screen_fx`)를 적용했습니다.
- **엔진 격리·보안·패키징 불변식 유지**: 헤드리스 패키지 `ursina`/`panda3d`/`direct` import `0`건, `numpy` `0`건, 금지 내장/직렬화기 `0`건, `[vX.X.X]` 코드 주석 `0`건, `shaders.py`/`mesh_builders.py`/`vfx.py` 최상위 엔진 import `0`건 및 `app.py` 직접 import `0`건을 유지했습니다.

### 테스트 (Tests)
- 신규 단위·스텁·적대적·스모크·Turn 4 감사 회귀 테스트 7개 모듈(`+147` 항목) 추가: `test_g1_physics_and_mesher.py`(`29`), `test_g2_kinetic_dynamics.py`(`37`), `test_g3_graphics_shaders.py`(`20`), `test_g4_entities_and_vfx.py`(`21`), `test_g5_camera_hud_smoke.py`(`20`), `test_gfx_phys_tier5_hardening.py`(`13`, Final F18 Tier 5 적대적 회귀), `test_turn4_audit_regressions.py`(`7`, Turn 4 감사 전 항목 회귀).
- 신규 요구사항 기반 E2E 테스트 4개 모듈(`tests/e2e/test_gfx_phys_tier{1..4}.py`, `94` 수집 항목: Tier 1 `46` / Tier 2 `32` / Tier 3 `10` / Tier 4 `6`) 추가 (전체 수집 테스트 `572` 항목, `36` 테스트 모듈).

### 문서 (Documentation)
- 전체 D3D 루트 문서 10종 동기화: `CHANGELOG.md`, `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`(`ADR-011` 정합화 및 `ADR-012` 추가), `IMPLEMENTATION_SUMMARY.md`(실측 `42` `.py` / `22,403` LOC / `430`키 / `572` 테스트 반영), `BUILD_GUIDE.md`, `README.md`, `audit_roadmap.md`, `SECURITY.md`(`SEC-F005`/`SEC-F006` 반영), `LESSONS_LEARNED.md`.

## [0.5.0] - 2026-12-25

> `v0.4.0`(`c799600`) 이후 수행된 **유기적 연결성·구조·콘텐츠·오디오/렌더·HUD/UX·보안·테스트·CI/문서 완성도 업그레이드(M1~M5 + E2E + Final F22)** 및 **Turn 3 독립 감사(`docs/audit/audit_report_3.md`, `cb5faf1`) 보완** 릴리스입니다.

### Turn 3 독립 감사 보완 (`docs/audit/audit_report_3.md`, `cb5faf1`)
- **`DBG-F008` / `XPF-F003` (Windows 번들 결정론적 자가진단 게이트)**: `src/voxel_frontier/app.py`에 창 생성 없는 `--self-check` 모드를 추가해 `ursina`/`panda3d`/`PIL`/`pyperclip`/`screeninfo`/`voxel_frontier` import, `load_i18n("ko")`, 아틀라스/오디오 생성, `SimulationEngine` 1틱 실행, `saves/` 미생성을 검증하고 `self-check OK` 로그를 기록합니다. `.github/workflows/windows-release.yml`의 `build-windows` 잡이 `Compress-Archive` 전에 임시 `VOXEL_FRONTIER_HOME`으로 `dist/VoxelFrontier/VoxelFrontier.exe --self-check`를 실행해 종료 코드 `0`, `logs/voxel_frontier.log` 생성·`self-check OK` 포함, 트레이스백/오류/`saves/` 부재를 단언합니다.
- **`DBG-F009` (부트스트랩 초기화 순서)**: `packaging/pyinstaller_entry.py`에서 `from voxel_frontier.app import main`(및 `ursina`/`panda3d` import) 이전에 `sys.frozen` 표준 스트림(`os.devnull`) 보정과 심볼릭 링크·경계 검사가 적용된 `RotatingFileHandler` 로깅을 먼저 설정하고, 초기 import 실패 시 예외 스택트레이스를 로그에 기록하도록 수정했습니다.
- **`DBG-F010` (단일 루트 ZIP & 태그-버전 교차 검증)**: `.github/workflows/windows-release.yml`에서 `Compress-Archive -Path "dist/VoxelFrontier"`로 변경하고 ZIP 엔트리가 모두 `VoxelFrontier/` 아래에 위치함을 검증하며, 태그 빌드 시 `REF_NAME != "v$pkgVer"`이면 즉시 실패하도록 차단했습니다.
- **`SEC-F005` (Actions SHA 핀닝 & 로그 경계·로테이션)**: `.github/workflows/windows-release.yml`의 모든 액션을 Node 24 호환 40자리 전체 커밋 SHA(`checkout@v7.0.1`, `setup-python@v7.1.0`, `upload-artifact@v7.0.2`, `download-artifact@v8.0.2`)로 핀닝했습니다. `app.py:_configure_logging()`에 `logs/`·`voxel_frontier.log` 심볼릭 링크 거부 및 `resolve().is_relative_to()` 경계 검사와 `RotatingFileHandler(maxBytes=2_000_000, backupCount=3, encoding="utf-8")`를 적용했습니다.
- **`IMP-F010` (문서 동기화 & 테스트 보강)**: `CHANGELOG.md`, `spec.md`(§6/§7/§8/§15), `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`(`ADR-010`), `audit_roadmap.md`, `BUILD_GUIDE.md`, `README.md`를 동기화하고, `tests/test_windows_packaging.py`에 회전 로거·심볼릭 링크 거부·부트스트랩 import 실패 로깅·`--self-check`·SHA 핀닝 계약 테스트를 추가했습니다.

### 구조 개선 (Refactored)
- **`game/simulation.py` 비순환 모듈 분해 (`1,761` → `888` LOC, `-49.6%`)**: 단일 대형 모듈을 헤드리스 도메인 서브모듈 `7`종(`persistence.py` `630`, `landmarks.py` `222`, `lifestyle.py` `361`, `defense.py` `265`, `transport.py` `235`, `bosses.py` `763`, `milestones.py` `91` LOC)으로 분해하고 `if TYPE_CHECKING:` 참조로 순환 import 없는 DAG를 확립했습니다.
- **프레젠테이션 읽기 전용 쿼리·액션 계층 도입**: `SimulationEngine`에 frozen 데이터클래스 `4`종(`UpgradeInfo`, `InteractPrompt`, `BossStatus`, `MilestoneStatus`)과 헬퍼 `13`종(`can_place_active_at`, `active_boss`, `craft_availability`, `upgrade_info`, `nearest_interactable`, `nearest_biome_direction`, `boss_progress`, `milestone_progress`, `trophy_buff_summary`, `effective_weapon_id`, `reclaim_vehicle`, `deposit_all_to_chest`, `active_ambient_track`) 및 `consume_pending_events()`를 노출했습니다.
- **단일 진실 원천(SSoT) 중앙화**: `UPGRADE_COSTS`/`MAX_UPGRADE_LEVEL=5`를 `data/catalog.py`로, `CURRENT_SCHEMA_VERSION=3`/`MAX_DAY_NUMBER=1_000_000`을 `core/types.py`로 통합하고, `StructureDef.is_station`/`craft_category` 메타로 스테이션 연동·제작 카테고리·보스/제단 집합 중복을 제거했습니다.
- **`app.py` 정리 및 통합 (`592` → `1,198` LOC)**: 중복 표준 라이브러리 `import time`과 내부 지연 import(`ITEMS`, `STRUCTURES`, `StructureInstance`, `CropState`, `VehicleEntity`, `math`, `random`, `utime`)를 파일 상단으로 이동하고, `_flush_pending_events()`, `_dist_to_player()`, `_resolve_event_dist()`, `_spatial_volume_scale()`, `_slot_has_item()`, `_safe_finite_float()`, `_coord_float()`, `_safe_int()`, `_parse_seed()`, `_station_tab_from_events()`, `_finish_smoke_run()`, `_run_self_check()` 헬퍼로 이벤트·공간 오디오·입력 방어·스모크/자가진단 처리를 일원화했습니다.

### 추가 (Added)
- **`EventKind(str, Enum)` 확장 (`24` → `34`종)**: `consume`, `gravestone_recovered`, `starvation_warning`, `dusk_warning`, `craft_done`, `upgrade_done`, `milestone_completed`, `trophy_placed`, `structure_damaged`, `vehicle_reclaimed` `10`종을 추가하고 `app.py:_dispatch_events()`에서 `34/34` 전수 처리하도록 연결했습니다.
- **중반 구리 티어 장비 및 증표 제단**: `copper_pickaxe`(`atk=8, tool_power=2.75`), `copper_armor`(`DEF=17`)를 추가하고, 보스 증표 제단 `3`종(`forest_pedestal` `HP+20`, `mountain_pedestal` `DEF+6`, `crystal_pedestal` `ATK+6`, 3종 완비 시 챔피언 보너스 `HP+15 / DEF+4 / ATK+4`)을 추가했습니다(`STRUCTURES` `17 → 20`, `ITEMS` `74 → 79`, `RECIPES` `52 → 57`).
- **개척 마일스톤 시스템 (`MILESTONES` `8`종)**: `first_timber` → `base_camp` → `metal_age` → `homestead` → `night_watch` → `ruin_seeker` → `wayfarer` → `frontier_champion`을 추가해 채집·거점·제련·생활·습격·유적·이동·보스 루프를 XP/아이템 보상 및 `[J]` 오버레이·상시 요약 트래커로 연결했습니다.
- **보스 전원 토벌 승리 모달**: 3대 보스 전원 처치 시 `victory` 효과음과 함께 `show_victory_modal()`을 최초 `1`회 표시하며(`_victory_shown`, 이미 클리어된 월드 로드 시 건너뜀, 빈 `boss_progress()` 오동작 방지), `계속 탐험하기`로 자유 탐험을 이어갑니다.
- **절차적 오디오 확장 (`SYNTH_VERSION=2`, `13` → `29` WAV)**: 앰비언트 루프 `6`종(`ambient_meadow`, `ambient_forest`, `ambient_mountain`, `ambient_crystal`, `ambient_night`, `ambient_boss`)과 신규 효과음 `11`종(`eat`, `dead`, `error`, `boss_roar`, `victory`, `craft`, `upgrade`, `waypoint`, `fishing_bite`, `harvest`, `milestone`), `.synth_version` 마커 및 `AudioPlayer` `set_ambient()`/`stop_ambient()`/`set_sfx_volume()`/`set_bgm_volume()`을 추가했습니다.
- **동적 대기·3D 시각 연출 (M3)**: 바이옴/야간 습격/보스 P1·P2 하늘·안개·조명 틴트, 제단 3종 발광 렌더링, 구조물별 독립 플리커 위상, 작물 수분 틴트, 묘비 수직 빛 기둥, `sim.can_place_active_at()` 고스트 프리뷰 및 효과 범위 링(`arrow_turret=9.0`, `spike_trap=0.95`, `slow_trap=1.25`, `campfire=4.5`), 7종 무기/도구 실루엣, 갑옷 틴트/어깨패드, 탈것 착석 포즈, 낚싯줄, 감속(`slow_timer`)·보스 P2 시각 효과, 스킬/보스 AoE 파동 링·포탑 트레이서·플로팅 텍스트를 추가했습니다.
- **한국어 HUD/UX 고도화 (`ko.json` `210` → `401`키)**:
  - FIFO 토스트 큐(최대 `4`개 동시 표시 + 알파 페이드 아웃) 및 `clear_transient_state()`
  - **8개 제작 카테고리 탭**(`전체`/`기초`/`시설`/`건축`/`제련`/`요리`/`연금`/`장비`), `보유/필요` 비율 표기(`CraftAvailability`), 비활성 사유 안내
  - 장비 강화 비용/스탯 델타/스테이션 조건 미리보기, 전 `79`종 아이템/레시피 상세 툴팁
  - 야간 습격 배너(남은 적 수 + `무피격`/`피격됨`), `[F] {대상}` 상호작용 프롬프트, 클릭 가능한 스킬 버튼(`on_use_skill` + 기력 비용 표기)
  - `WORLD_SELECT`(`>5`)·`WAYPOINT`(`>6`, 바이옴 + 거리 `XXm`) 페이지네이션 및 월드 메타(`updated_at`, 플레이 시간, `Lv`, 보스)
  - 보관함 `백팩 모두 넣기`(`on_deposit_all` → `deposit_all_to_chest`), 일시정지 설정(`on_sfx_volume`, `on_bgm_volume`, `on_toggle_fullscreen`, `on_toggle_fps` 기본 `OFF`, `조작키 안내`)
  - 미니맵 유적/보관함/시설/탈것/부활지/`N` 방위/수정 바이옴 거리 힌트(`BIOMES.ground_color`, `SEA_LEVEL` 기반)
- **CLI `--no-save` 모드 및 앱 통합**: `VoxelFrontierApp(no_save=...)` 및 `--no-save` 플래그(또한 CLI `main()`과 `VoxelFrontierApp.__init__()` 모두 `smoke_frames > 0`이면 `--auto-start` 여부와 무관하게 기본 `no_save=True`)로 `SaveStore` 초기화와 `saves/` 생성을 차단하고, `app.py`에서 `HudController` 확장 콜백 `6`종과 동적 앰비언트 전환(`active_ambient_track()`), `WORLD_SELECT` `Esc`/`Enter`, `PAUSED` `_keybinds_open` `Esc`, `PLAYING` `J`/모달 `Esc`, `held_keys.get()` 안전 조회를 연결했습니다.
- **신규 도메인 계약 및 UI 테마 확장**: `core/events.py` `EventKind.__str__`(Python 3.12 `str()`/`f"{k}"` 호환), `inventory.py` 핫바 직접 장착(`swap_or_equip("hotbar", idx)` — 백팩 27/27 만석 시에도 교체 지원)·`transfer_to_chest` 부분 스택 병합, `crafting.py` `CraftAvailability`/`craft_availability()`, `world/chunk.py` `get_terrain_surface_y()`(`y=47` 고체 표면 `48` 반환 및 `y=0` 기반암 보호), `day_night.py` `to_dict()`/`from_dict()`·O(1) 롤오버(`MAX_DAY_NUMBER`)·레거시 `day_count` 폴백·`dusk_warned_today`·4일차+ `crystal_wisp` 합류(6일차+ 2마리), `entities.py` 분리형 버프 타이머·마일스톤/발견/통계 카운터, `save_store.py` v3 확장 선택 필드(`day_night_state`, `drops`, `active_boss`, `riding_vehicle_id`), `ui_theme.py` 시맨틱 토큰 및 `rgba_with_alpha()`(미사용 `Any` 제거)를 추가했습니다.

### 변경 (Changed)
- **아이템/보존/밸런스 조정**: `*_trophy` `kind`를 `"trophy"`로 분리해 사망 `35%` 드랍에서 면제하고, `craft_ration` 레시피를 `cooked_berry×1 + slime_gel×1` (`HP+24 / 허기+40`, 무버프)로 조정했습니다.
- **4바이옴 유적 차별화 및 발견 UX**: `BIOME_LOOT_TABLES`를 `meadow_river`/`forest`/`rock_snow_mountain`/`ancient_crystal` 4종으로 분리(초반 초원 철광석 스킵 제거)하고, `toast.landmark_found`를 청크 생성 시점이 아닌 근접 발견(`18.0`블록) 시점에 발생하도록 바꿨습니다.
- **전투/습격/보스 일관성**: `EnemyDef.biome` 기반 자연 스폰, 새벽 습격자 철수(소환 보스 유지), 3D 투사체 조준 및 스윕 `raycast_voxel`, 고유 바이옴 보스 소환 공명(`+10% ATK / 20s`, `+50 XP`, `crystal_shard×1`)을 연결했습니다.
- **오디오 공간 감쇠 및 중복 SFX 제거**: `craft_recipe`의 `"ui_click"`, `upgrade_gear`의 `"levelup"`, `teleport_waypoint`의 `"ui_click"` 중복 호출을 제거하고 `consume_pending_events()`로 단일 재생합니다. `HIT`, `BOSS_AOE`, `BLOCK_BROKEN`, `TURRET_SHOT`, `TRAP_TRIGGER`, `STRUCTURE_DAMAGED`에 3D 거리 기반 음량 감쇠를 적용하고, `HIT`(`dist > 12.0`)·`BOSS_AOE`(`dist > 18.0`)·원거리 구조물/함정 이벤트의 카메라 흔들림/히트스톱을 억제했습니다.
- **기본 FPS 카운터 및 화면/입력 전환**: `window.fps_counter.enabled = False`로 M4 HUD 기본값과 일치시키고, `teleport_waypoint()`/`respawn_player()`에 `world_renderer.sync(..., initial_burst=True)`·카메라 스냅·앰비언트 재동기화·실패 토스트를 적용했으며, `return_to_title()` 시 `stop_ambient()`·상태/입력 버퍼 초기화·`clear_transient_state()` 선행 호출을 적용했습니다.
- **캐시 및 경로 표준화**: `render/atlas.py`를 `ATLAS_VERSION=2`(`256×256`, `vf_atlas_version` 메타)로 상향하고, `world_renderer.py`, `audio_player.py`, `app.py`(스크린샷)에서 Panda3D `Filename.fromOsSpecific()`을 통일 사용합니다.
- **저장소 위생 및 패키징 메타**: `.gitignore`에 `.agents/`를 추가하고(`*.spec` 유지), `pyproject.toml`에 PEP 639 `license = "Apache-2.0"`, `[build-system].requires = ["setuptools>=77.0"]`, `version = "0.5.0"`을 반영했습니다.

### 수정 (Fixed)
- **증식·성장·채집·탈것 결함**: `BRIDGE_PLANK` 무한 판자 복사(`drop_item='bridge_plank'`), `crop.stage` `growth == 100.0` 미도달(`growth // 33.4`), `farmland_plot` 중복 파종 무반응(`ok=False`), 농지 철거 시 부유 고아 작물 잔류, 사거리 초과 `mining_*` 잔류 상태, 배치된 탈것(`minecart`/`rowboat`) 회수 도메인 API를 구현했습니다(실시간 입력 배선은 `v0.6.0` Turn 4 `IMP-F011`에서 완료).
- **지형·유적·방어 결함**: `is_water(wx, sy-1, wz)` 오판 및 나무 위 유적 스폰(`get_terrain_surface_y` + 기둥 접지 + `5×5×8` 상공 정화/6-연결 BFS), 포탑/투사체 자기충돌·벽 관통(`raycast_voxel` LOS), 습격자의 닫힌 문/벽 실시간 HP 파괴 미연동 결함을 수정했습니다.
- **세이브/시간/버프 악용 방지**: 야간 습격/보스 중 리로드 악용(`day_night_state`, `active_boss`, `drops`, `riding_vehicle_id` 영속화), 공격/이속 버프 타이머 교차 연장, `save_store` 동일 초 정렬 역전(`timespec="microseconds"`) 및 부분 `.tmp` 잔류를 수정했습니다.
- **이벤트·오디오·렌더·UI 결함**:
  - `app.py` 누락 `player_dead` 등 `11`종 이벤트 처리 보완 및 `boss_spawn`(`boss_roar`), `fishing_bite`, `crop_harvest`(`harvest`), `teleport`(`waypoint`) 효과음 교정
  - `AudioPlayer` 공유 `Sound` 볼륨 드리프트 및 `ambient_*` 오재생 방지
  - `world_renderer` 미활성 모닥불 광원 및 회전/활성화 `sig` 누락 수정, `entity_renderer.py` 빈 무기 슬롯 `berry` 핑크 잔류 수정
  - `cat.smelt` `"제련/요"` 절단 및 한국어 `n=3,4,5` 약어 충돌 `0`건 해소, 시설 `F` 연동 탭 미오픈 및 `toast.station_ready` 문구 불일치, `waypoints[:6]` 절단, 가짜 `pickup("berry")` 묘비/섭취 이벤트, `_confirm_delete_slot` 미초기화, `show_dead` 묘비 미존재 좌표 노출, 인벤토리/보관함 슬롯 클릭 무피드백, 미니맵 강둑 색/비정규 델타 키 결함 수정
  - `saveScreenshot()` 반환 `bool` 미검사 및 부모 디렉터리 미생성 결함 수정(실패 시 `_smoke_failed=True` → 종료 코드 `1`)
  - 일반 dict 스텁에서 `held_keys["w"]` `KeyError`가 발생하지 않도록 `app.py` `held_keys.get(...)` 적용
  - **2차 경계·동시성 방어 (`app.py`)**: 같은 틱 `BOSS_DEFEATED` + `PLAYER_DEAD` 시 `DEAD` 우선(승리 모달 덮어쓰기 방지), 비정상/비유한 `hit_stop` 안전 클램프(`[0.0, 0.25]`) 및 `hit_stop` 중에도 `smoke_frames` 종료 보장, 누락/비정상 `TOAST`/`TROPHY_PLACED` 페이로드 방어, 이동 직후 `F` 상호작용 시 `step()` 이후 `_station_tab_from_events(events)` 역매핑을 우선 사용하고 `step()` 직전 `pending_station_tab`을 폴백으로 적용(`furnace→workbench`/`None→workbench` 경합 해소), `manual_save()`/`return_to_title()` 저장·스냅샷 예외 포착 및 복귀 정리 보장, 비유한/변환 불가/`bool` 좌표의 음량 `0.0`·진동/히트스톱 억제(좌표 생략 `None` 레거시 폴백 유지), 월드 생성 시드/`None` 이름 검증 및 `SaveStore.create_world` 예외 방어, `STORAGE` `active_chest_id` 누락 시 `toast.out_of_range` 안내, `_milestones_open`/`_victory_open` 모달 뒤 단축키 차단, `deposit_all`/`handle_chest_click`/`handle_unequip` 모드 가드, `respawn_player()` 흔들림/히트스톱 초기화, `craft_recipe`/`upgrade_gear` 비-`toast.`/누락 `reason` 안전 폴백, `smoke_frames` 음수 클램프 및 스모크 기본 `no_save=True` 적용
- **M1~M4 세부 정합성 보완**:
  - `inventory.py`: 로드 시 `_is_equip_compatible` 장착 호환성 검사, `consume_slot`의 엄격 양수 비-`bool` `int` 검증
  - `persistence.py`: `skill_cooldowns` 영속화, 복원 시 `_proj_ignore_cells.clear()`, 내보내기 `structures`/`chests` 깊은 복사, `_parse_seq` 상한, 중복·과장 `drop_id`/`entity_id` 재발급
  - `lifestyle.py`: `starvation_warning` 스로틀(`15.0s`, `hunger > 10.0` 재무장), `resolve_crop_plant_pos` 4분기 클릭 파종, `apply_timed_buff` 비연장 갱신, 인벤토리 만석 시 낚시 보너스 드랍 폴백
  - `defense.py`: `arrow_turret` 고정 피해 `18` 보존(`apply_defense=False`), 강한 참조 `_proj_ignore_cells`, `_segment_hits_cell_xz` 기반 방어벽 타깃 판정, 몬스터 부재 시에도 함정 쿨다운 감소
  - `transport.py`: `rail_y + 0.1` 광산 수레 스폰(`dy in (-1, 0, 1)`), `collides_aabb` 검증 웨이포인트 순간이동(`y=47` 포함) 및 상태 초기화(`riding_vehicle_id`, `mining_*`, `fishing.active`)
  - `simulation.py`: `step(dt)` 입력 가드(`bool`/비수치/비유한/`< 0.0`), 공유 `_resolve_action_probe` SSoT, 3인자 `math.hypot` 통일(`game/` 내 `math.sqrt` `0`건)
  - `hud.py`: `alchemy` 탭에서 `craft_crystal_sigil` 노출, `label.tt_tool` `{val:g}` 소수 정밀도(`copper_pickaxe` `2.75`) 교정, `clear_transient_state()` 미니맵 캐시 초기화
- **Final (F22) Tier 5 경계 강화**:
  - `core/math_utils.py`: `floor_div_mod()` 정수 입력에 정확한 `divmod()` 분기 적용(`10**400` `OverflowError` 및 `2**57 - 1` IEEE-754 경계 오차 해소)
  - `world/chunk.py`: `ensure_chunk()`에 `hud.py`와 동일한 정규 ASCII `pos_str` 검증(`_CANON_INT_RE`, `_MAX_CANON_INT_LEN=300`, `f"{wx},{wy},{wz}" == pos_str`) 추가
  - `game/bosses.py`: `active_boss()`의 `bool`/비수치/비유한/음수 한계 및 `math.hypot` `OverflowError` 방어, 원거리·근접·스킬(`perform_attack`, `cast_skill`)의 `buff_attack_timer > 0.0` 게이트 적용, `update_monsters()` `NaN` 거리 정리(`not (dist_p <= 52.0)`)
  - `game/simulation.py`: `step(dt)`의 `float(dt)` `OverflowError` 방어, `_update_player_movement()` `buff_speed_timer > 0.0` 게이트, 플레이어 구조물 철거 `BLOCK_BROKEN` 이벤트에 `structure=st.structure_type` 포함
  - `game/transport.py` / `combat.py` / `lifestyle.py`: `reclaim_vehicle()`(`OverflowError` + `not (dist <= VEHICLE_RECLAIM_RANGE)`), `in_melee_arc()`(`not (dist <= max_range)`), `update_fishing()`(`not (dist <= 6.8)`)의 `NaN` fail-closed 방어
  - `render/world_renderer.py`: `_sync_lighting()`의 `get_biome` 예외 포착을 `except (AttributeError, TypeError, ValueError, OverflowError):`로 축소
  - `app.py`: `j` 토글 시 `_edges.clear()` 및 `_milestones_open`/`_victory_open` 활성 중 `InputState` 무효화(`R1`), `reclaim_vehicle`/`respawn_player`/`teleport_waypoint` 비-문자열 `res.reason` 가드(`R3`), `mouse.x`/`y` `try:` 내부 이동 및 `utime.dt` `OverflowError` 포착(`R4`), `_update()`·`_dispatch_events(HIT)` 직전 `_hit_stop` `NaN`/음수 정규화(`R6`), `_parse_seed()` `float.is_integer()` 및 ASCII 정수 정규식·`len <= 20` 제한(`R7`), `VoxelFrontierApp.__init__()` `no_save = bool(no_save or self.smoke_frames > 0)` 통일(`R9`)
  - `.github/workflows/windows-release.yml`: 스모크/자가진단 타임아웃 프로세스 트리 종료 시 `[System.ComponentModel.Win32Exception]` 예외 포착 추가

### 보안 (Security)
- **`SaveStore` 강화**: `SLOT_ID_RE = r"\A[a-zA-Z0-9_-]{1,40}\Z"` (`fullmatch()`), `meta.slot_id == 디렉터리명` 일치 검사, 3파일 사전 심볼릭 링크 검사(`.tmp` 포함), `allow_nan=False` 사전 직렬화, 2단계 `.tmp` `fsync → os.replace` 커밋 및 `BaseException` 롤백을 적용했습니다.
- **오류 원문 비노출**: `app.py` `manual_save()`/`return_to_title()` 실패 시 기술적 사유(`res.reason`)는 `logger.warning()`으로 `<runtime_root>/logs/voxel_frontier.log`에만 기록하고, UI 토스트는 `"월드 저장에 실패했습니다. 로그 파일을 확인하세요."`만 표시합니다. `frozen` + `win32` + 비대화형 제외 치명적 오류 대화상자(`ctypes.windll.user32.MessageBoxW`, `tkinter` 미사용) 역시 예외 클래스명과 로그 경로만 표시합니다.
- **역직렬화/캐시/경계 검증**: `persistence.py` 수치·좌표·ID·수량·강화·버프·스킬 쿨다운 상한 및 중복 `struct_id`/공백 변형 `chests` 정리, `core/types.py` `_finite_float`/`_safe_int`(`bool`/`OverflowError` 차단), `core/math_utils.py` 정확한 `divmod`, `world/chunk.py` `ensure_chunk` 정규 ASCII `pos_str`/소유권/높이/정수 검증, `hud.py` `_CANON_INT_RE` 미니맵 델타 검증, `atlas.py` `_IEND_TRAILER` CRC/`verify()`/`DecompressionBombError` 가드, `audio/synth.py` WAV 헤더/PCM 길이 손상 복구를 적용했습니다.
- **AST 기반 보안·격리 강제**: `tests/e2e/test_contracts_and_security.py`에서 `src/` 내 `__import__`/`exec`/`eval`/`pickle`/`marshal`/`shelve`/`runpy` 우회 금지 및 헤드리스 패키지(`core`, `data`, `world`, `game`, `audio`) 엔진 격리, 코드 주석 내 `[vX.X.X]` 금지 규칙을 자동 검증합니다.

### 테스트 (Tests)
- **신규 M1~M5·Final 단위/통합 테스트 `6`개 모듈 (`128`개 수집 항목)**: `test_m1_data_contracts.py`(`31`), `test_m2_gameplay_loops.py`(`20`), `test_m3_audio_render.py`(`9`), `test_m4_hud_ux.py`(`35`), `test_m5_app_integration.py`(`24`항목/`21`함수 — 모크 보관함 `CHEST_SIZE=18`/`"cobblestone"`/`"개척의 첫걸음"` 정합화 완료), `test_tier5_hardening.py`(`9`항목 — 독립 회귀 검증, `tests.e2e` 비의존).
- **신규 `tests/e2e/` 테스트 스위트 (`11` `.py` 파일: 테스트 `7`모듈 + 지원 `4`모듈 `__init__.py`/`conftest.py`/`_ast_helpers.py`/`_render_fakes.py`, `144`개 수집 항목)**: `test_content_integrity.py`(`8`), `test_contracts_and_security.py`(`14`), `test_presentation_stubs.py`(`13`, 전역 `sys.modules` 누수 0건), `test_tier1_features.py`(`49`), `test_tier2_boundaries.py`(`44`), `test_tier3_cross_feature.py`(`10`), `test_tier4_journeys.py`(`6`). Final F22에서 기존 stale 픽스처 `5`건(페데스탈 `clear_inventory`, 보관함 핫바 보호 센티넬, 새벽 습격자 건지 `(12, 0)`, 농가 백팩 이동+낚싯대 보호, 드랍 자석 반경 외 `(0.5, sy+0.3, 6.5)`)을 단언 약화 없이 정합화했습니다.
- **`v0.5.0` 릴리스 최종 검증 실측 (`76e338d`)**: `PYTHONPATH=src pytest -v` → **`331 passed in 175.25s`** (`0 failed, 0 skipped, 0 xfailed`; 기존 `56` + Turn 3 `test_windows_packaging.py` `+3` + M1~M4 `95` + M5 `24` + E2E `144` + Tier 5 `9`), `python3 -m compileall -q src tests packaging` exit `0`, 격리 `xvfb-run` 스모크 `--smoke-frames 12 --auto-start --demo-phase23 --no-save` exit `0` (`saves/` 미생성).

### CI/패키징 (CI/Packaging)
- **`.github/workflows/windows-release.yml`**: `smoke` 작업에 `VOXEL_FRONTIER_HOME` 격리, `--no-save`, `test -s ci_smoke.png` 검사를 추가하고, `build-windows` 작업에 `dist/VoxelFrontier` 외부(`$env:RUNNER_TEMP\vf-exe-selfcheck`) 결정론적 `VoxelFrontier.exe --self-check` 실행 단계(종료 코드 `0`, `logs/voxel_frontier.log` `self-check OK`, 오류/트레이스백/`saves/` 부재 검증)와 `VoxelFrontier/` 단일 루트 ZIP·태그 일치 검증을 추가했습니다.
- **`.gitlab-ci.yml`**: `test_headless`에 `compileall` 검사를, `smoke_offscreen`에 `VOXEL_FRONTIER_HOME` 격리·`--no-save`·`test -s ci_smoke.png` 검사를 추가했습니다.
- **`pyproject.toml` 검증**: `tomllib` 및 `setuptools-79.0.1`/`84.2.1` 휠 대상 `read_configuration()` 경고 0건 통과(`version=0.5.0`, `license=Apache-2.0`).

### 문서 (Documentation)
- `GHack/` D3D 표준 문서 전면 동기화 및 `v0.5.0` 정합화: `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`(`ADR-010`, `ADR-011`), `audit_roadmap.md`, `IMPLEMENTATION_SUMMARY.md`(`v0.5.0` 시점 `39` `.py`, `12,730` LOC, `331 passed`), `CHANGELOG.md`, `BUILD_GUIDE.md`, `README.md`, `LESSONS_LEARNED.md`, `SECURITY.md`.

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
- **Windows 데스크톱 앱 패키징 및 GitHub Actions 릴리스 (`c799600`)**:
  - PyInstaller `--onedir` 빌드 스펙(`voxel_frontier.spec`: `upx=False`, 기본 `console=False`, 디버그 시 `VF_BUILD_CONSOLE=1`, `ursina`/`panda3d`/`gltf`/`direct`/`data/i18n` 번들링) 및 진입점(`packaging/pyinstaller_entry.py`) 추가.
  - GitHub Actions 워크플로(`.github/workflows/windows-release.yml`: `test`, `smoke`, `build-windows`, `release`) 및 `.gitignore`(`release-assets/`, `logs/`) 추가.
  - `core/config.py` `sys.frozen` 분기 및 `app.py` `_ensure_stdio_streams()` / `_configure_logging()`(`<runtime_root>/logs/voxel_frontier.log`) 추가.
  - `tests/test_windows_packaging.py`(`3`개) 추가 → 전체 **`56 passed`** (`v0.4.0` 태그 릴리스 발행 기준).
### Changed
- **Turn 1 독립 감사(`docs/audit/audit_report_1.md`) 보완 (`887a4bf`)**:
  - 미사용 `numpy` 의존성 제거, `requirements.txt`(런타임)와 `requirements-dev.txt`(`pytest`) 분리, `.gitlab-ci.yml` `test_headless` 설치 명령 갱신 (`DBG-F005`).
  - `core/config.py:resolve_runtime_root()`로 `VOXEL_FRONTIER_HOME` → 개발 루트 → OS 사용자 데이터 디렉터리 경로 중앙화 (`DBG-F005`).
  - `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`를 `v0.4.0` 계약으로 동기화하고 모닥불 1회 회복/사망 드랍 범위/포탑 고정 피해 명문화 (`IMP-F007`, `IMP-F008`).
  - 회귀 테스트 스위트 `tests/test_audit_regressions.py`(16개 테스트) 추가 → 전체 **`51 passed in 90.67s`** (`DBG-F006`).
- **Turn 2 독립 재감사 `PASS` (`a153a8b`, `docs/audit/audit_report_2.md`) 및 Minor 폴리시 (`b473db1`)**:
  - 감사 대상 `887a4bf`에서 Turn 1 `Critical 1 / Major 11 / Minor 6 / Cross-Pass Conflict 2` 전량 **`Verified`** 판정(`51 passed in 76.10s`).
  - `b473db1`: `IMP-F009`(빈 장비 슬롯 클릭 해제 무반응 가드), `SEC-F004`(`active_hotbar`/`build_rotation` 예외 폴백 `0`, 비-dict `deltas` 필터링, `catalog.py` `__import__("re")` → 상단 `import re`) 및 회귀 테스트 `2`건 추가(`test_audit_regressions.py` `18`개 → **`53 passed in 91.32s`**).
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
