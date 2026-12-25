# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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
- **`app.py` 정리 및 통합 (`592` → `1,117` LOC)**: 중복 표준 라이브러리 `import time`과 내부 지연 import(`ITEMS`, `STRUCTURES`, `StructureInstance`, `CropState`, `VehicleEntity`, `math`, `random`, `utime`)를 파일 상단으로 이동하고, `_flush_pending_events()`, `_dist_to_player()`, `_resolve_event_dist()`, `_spatial_volume_scale()`, `_slot_has_item()`, `_safe_finite_float()`, `_coord_float()`, `_safe_int()`, `_parse_seed()`, `_station_tab_from_events()`, `_finish_smoke_run()` 헬퍼로 이벤트·공간 오디오·입력 방어·스모크 종료 처리를 일원화했습니다.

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
- **저장소 위생 및 패키징 메타**: `.gitignore`에 `.agents/`를 추가하고(`*.spec` 유지), `pyproject.toml`에 PEP 639 `license = "Apache-2.0"` 및 `[build-system].requires = ["setuptools>=77.0"]`를 반영했습니다(`version = "0.4.0"` 유지).

### 수정 (Fixed)
- **증식·성장·채집·탈것 결함**: `BRIDGE_PLANK` 무한 판자 복사(`drop_item='bridge_plank'`), `crop.stage` `growth == 100.0` 미도달(`growth // 33.4`), `farmland_plot` 중복 파종 무반응(`ok=False`), 농지 철거 시 부유 고아 작물 잔류, 사거리 초과 `mining_*` 잔류 상태, 배치된 탈것(`minecart`/`rowboat`) 회수 불가 결함을 수정했습니다.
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
  - `.github/workflows/windows-release.yml`: 스모크 타임아웃 프로세스 트리 종료 시 `[System.ComponentModel.Win32Exception]` 예외 포착 추가

### 보안 (Security)
- **`SaveStore` 강화**: `SLOT_ID_RE = r"\A[a-zA-Z0-9_-]{1,40}\Z"` (`fullmatch()`), `meta.slot_id == 디렉터리명` 일치 검사, 3파일 사전 심볼릭 링크 검사(`.tmp` 포함), `allow_nan=False` 사전 직렬화, 2단계 `.tmp` `fsync → os.replace` 커밋 및 `BaseException` 롤백을 적용했습니다.
- **오류 원문 비노출**: `app.py` `manual_save()`/`return_to_title()` 실패 시 기술적 사유(`res.reason`)는 `logger.warning()`으로 `<runtime_root>/logs/voxel_frontier.log`에만 기록하고, UI 토스트는 `"월드 저장에 실패했습니다. 로그 파일을 확인하세요."`만 표시합니다. `frozen` + `win32` + `smoke_frames <= 0` 치명적 오류 대화상자(`ctypes.windll.user32.MessageBoxW`, `tkinter` 미사용) 역시 예외 클래스명과 로그 경로만 표시합니다.
- **역직렬화/캐시/경계 검증**: `persistence.py` 수치·좌표·ID·수량·강화·버프·스킬 쿨다운 상한 및 중복 `struct_id`/공백 변형 `chests` 정리, `core/types.py` `_finite_float`/`_safe_int`(`bool`/`OverflowError` 차단), `core/math_utils.py` 정확한 `divmod`, `world/chunk.py` `ensure_chunk` 정규 ASCII `pos_str`/소유권/높이/정수 검증, `hud.py` `_CANON_INT_RE` 미니맵 델타 검증, `atlas.py` `_IEND_TRAILER` CRC/`verify()`/`DecompressionBombError` 가드, `audio/synth.py` WAV 헤더/PCM 길이 손상 복구를 적용했습니다.
- **AST 기반 보안·격리 강제**: `tests/e2e/test_contracts_and_security.py`에서 `src/` 내 `__import__`/`exec`/`eval`/`pickle`/`marshal`/`shelve`/`runpy` 우회 금지 및 헤드리스 패키지(`core`, `data`, `world`, `game`, `audio`) 엔진 격리, 코드 주석 내 `[vX.X.X]` 금지 규칙을 자동 검증합니다.

### 테스트 (Tests)
- **신규 M1~M5·Final 단위/통합 테스트 `6`개 모듈 (`128`개 수집 항목)**: `test_m1_data_contracts.py`(`31`), `test_m2_gameplay_loops.py`(`20`), `test_m3_audio_render.py`(`9`), `test_m4_hud_ux.py`(`35`), `test_m5_app_integration.py`(`24`항목/`21`함수 — 모크 보관함 `CHEST_SIZE=18`/`"cobblestone"`/`"개척의 첫걸음"` 정합화 완료), `test_tier5_hardening.py`(`9`항목 — 독립 회귀 검증, `tests.e2e` 비의존).
- **신규 `tests/e2e/` 테스트 스위트 (`11` `.py` 파일: 테스트 `7`모듈 + 지원 `4`모듈 `__init__.py`/`conftest.py`/`_ast_helpers.py`/`_render_fakes.py`, `144`개 수집 항목)**: `test_content_integrity.py`(`8`), `test_contracts_and_security.py`(`14`), `test_presentation_stubs.py`(`13`, 전역 `sys.modules` 누수 0건), `test_tier1_features.py`(`49`), `test_tier2_boundaries.py`(`44`), `test_tier3_cross_feature.py`(`10`), `test_tier4_journeys.py`(`6`). Final F22에서 기존 stale 픽스처 `5`건(페데스탈 `clear_inventory`, 보관함 핫바 보호 센티넬, 새벽 습격자 건지 `(12, 0)`, 농가 백팩 이동+낚싯대 보호, 드랍 자석 반경 외 `(0.5, sy+0.3, 6.5)`)을 단언 약화 없이 정합화했습니다.
- **최종 전체 검증 실측**: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -p no:cacheprovider -v` → **`328 passed in 118.61s`** (`0 failed, 0 skipped, 0 xfailed`; 기존 `56` + M1~M4 `95` + M5 `24` + E2E `144` + Tier 5 `9`), `python3 -m compileall -q src tests` exit `0`, 격리 `xvfb-run` 스모크 `--smoke-frames 12 --auto-start --demo-phase23 --no-save` exit `0` (`996,004` bytes, `1280×720` RGBA, `saves/` 미생성).

### CI/패키징 (CI/Packaging)
- **`.github/workflows/windows-release.yml`**: `smoke` 작업에 `VOXEL_FRONTIER_HOME` 격리, `--no-save`, `test -s ci_smoke.png` 검사를 추가하고, `build-windows` 작업에 `dist/VoxelFrontier` 외부(`$env:RUNNER_TEMP\vf-exe-smoke`) 60초 제한 `VoxelFrontier.exe` 스모크 실행 단계(`$proc.Handle` 캐싱, `HasExited`/`InvalidOperationException`/`Win32Exception` 종료 경합 가드, 실패 시 `logs/voxel_frontier.log` 출력)를 추가했습니다.
- **`.gitlab-ci.yml`**: `test_headless`에 `python -m compileall -q src tests`를 추가하고, `smoke_offscreen`에 `VOXEL_FRONTIER_HOME` 격리, `--no-save`, `test -s ci_smoke.png` 검사를 추가했습니다.
- **`pyproject.toml` 검증**: `tomllib` 및 `setuptools-79.0.1`/`84.2.1` 휠 대상 `read_configuration()` 경고 0건 통과(`version=0.4.0`, `license=Apache-2.0`).

### 문서 (Documentation)
- `GHack/` D3D 표준 문서 전면 동기화 및 Final F22 최종 정합화: `spec.md`(`no_save` 통일, 사후 `_station_tab_from_events` 우선순위, `berry_bush` 보너스 드랍 `wheat_seed×1 (25%)`, 습격 스폰 `[14.0, 21.0]`, `bridge_plank` `0.70`/`axe`, `copper_sword` `0.31s`, `simulation.py` `888` LOC), `designs.md`(사후 이벤트 탭 우선순위, `simulation.py` `888` LOC, §3.1/§3.2 색상·알파·스택 순서·폰트 후보·동시 사망 `DEAD` 우선), `DESIGN_DECISIONS.md`(`ADR-010`, `ADR-011` `888` LOC), `audit_roadmap.md`, `IMPLEMENTATION_SUMMARY.md`(베이스라인 `32` `.py` 파일 표기 및 Final 실측 `12,649` LOC/`328 passed`/스모크 반영), `CHANGELOG.md`, `BUILD_GUIDE.md`(`no_save` 통일), `README.md`(`개척의 첫걸음`, `simulation.py` `888` LOC).
- 신규 문서 추가 및 Final F22 갱신: `LESSONS_LEARNED.md`(엔지니어링 회고/교훈, `no_save` 통일, `888` LOC), `SECURITY.md`(보안 모델·경계·`no_save` 통일·`floor_div_mod`/`chunk.py` 정규 ASCII 검증 반영·잔여 리스크).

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
