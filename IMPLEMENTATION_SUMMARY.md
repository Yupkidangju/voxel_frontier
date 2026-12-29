# 복셀 프론티어 (Voxel Frontier) — 구현 요약 (`IMPLEMENTATION_SUMMARY.md`)

> 문서 버전: `0.7.1` (거점·도로·다리·포탈·상점·안전지대 업그레이드 S1~S4 + E2E + Final F16 + Turn 7~11 감사 최종 `PASS` 반영) | 최신 동기화: `2026-12-29` | 기준 문서: `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `docs/audit/audit_report_1.md`~`audit_report_11.md`, `SECURITY.md`

## 1. 전체 런타임 흐름
1. `python3 -m voxel_frontier` (또는 설치형 `voxel-frontier`, Windows 번들 `VoxelFrontier/VoxelFrontier.exe` → `packaging/pyinstaller_entry.py`) → `voxel_frontier.app.main()` 실행
2. Windows 번들은 `voxel_frontier.app`/`ursina`/`panda3d` import **이전**에 `sys.frozen` stdio 보정(`os.devnull`)과 심볼릭 링크 거부 회전 로그(`RotatingFileHandler`, `2 MB × 3`, `<runtime_root>/logs/voxel_frontier.log`)를 구성하며, `app.main()`도 `core/config.py:resolve_runtime_root()` 해석 후 동일한 로깅 경계를 적용하고 `os.devnull` 대상 중복 `StreamHandler`를 부착하지 않는다.
3. `--self-check` 플래그 시 창 생성 없이 번들 import·`load_i18n("ko")`(`536`키)·아틀라스/오디오 생성·`SimulationEngine` 1틱·실행 전 부재했던 `saves/`가 새로 생성되지 않았음을 검증해 `self-check OK` 로그를 남기고 종료 코드 `0` 반환(실패 시 대화상자 없이 `1`). `--no-save` 플래그(또는 `main()`/`VoxelFrontierApp.__init__()` 공통 `smoke_frames > 0` 기본값) 시 `SaveStore` 미초기화(`saves/` 미생성)
4. `.cache/voxel_atlas.png`(`ATLAS_VERSION=3`, `32×32×2` = `256×256` RGBA PNG, `25,110` bytes, 메타·CRC·심링크 차단 검증) 및 `.cache/audio/*.wav`(`SYNTH_VERSION=3`, `29` WAV: 멀티바 음악 BGM `6` + SFX `23`, 인프로세스 WAV 캐시·심링크 차단 검증) 자동 생성/복구; 접지 그림자·화면 비네트는 순수 PIL 인메모리 생성
5. Ursina 8.3.0 / Panda3D 1.10.16 창(`1280×720`, `window.fps_counter.enabled = False`) 초기화, 직교 카메라(`fov=22`, `clip_plane_near=-80.0`, `clip_plane_far=220.0`, 제로-롤 명시 회전 `rotation=(35.2644°, cam_yaw, 0.0)`, 스프링 추종·룩어헤드·부드러운 FOV 보간·평행이동 전용 트라우마 제곱 쉐이크) 설정, 선형 안개 `(56.0, 118.0)`·2차 감쇠 점광원 `(1.0, 0.08, 0.028)`·인라인 GLSL 130 지형/수면 셰이더(구형 GPU/스텁 자동 폴백) 초기화, 한글 폰트(`NotoSansCJK-Regular.ttc` 등) 적용, `HudController` 확장 콜백 `15`종(`on_graphics_quality`, `on_shop_buy`, `on_shop_sell`, `on_portal_travel`, `on_inn_rest` 포함) 연결
6. `TITLE` ↔ `WORLD_SELECT`(페이지네이션 `>5`, `Esc`/`Enter`) → `PLAYING` 진입(`_victory_shown` 보스 클리어 초기화, 카메라·FX 상태 초기화, 카메라 스냅, `initial_burst=True`, 동적 앰비언트 시작)
7. 매 프레임 `_update_camera(dt)` 선행 → 직교 마우스 수평면(`y = p.y + 0.9`) 전투 조준 + 로드 전용 블록 피킹(`compute_ortho_ray_origin`, `raycast_voxel`) → 시각 `self.cam_yaw` 전달 → `F` 입력 시 `step()` 직전 예비 시설 탭(`pending_station_tab`) 확보(`X` 키 입력 시 `reclaim_nearest_vehicle()`로 반경 `6.0` 탈것 회수) 후 `SimulationEngine.step(dt, InputState)` 실행 → `consume_physics_cues()` 드레인(틱당 상한 `64`) → `entity_renderer.handle_events()` / `entity_renderer.handle_physics_cues(cues, world=sim.world)` & `app._dispatch_events()`(`34`종 `EventKind` 전수 처리, 거리 감쇠 오디오, 방향성 트라우마 쉐이크, 원거리 억제) & `app._handle_physics_cues()`(착지 딥·기존 `29` WAV 감쇠 재사용) → `SHOP`/`PORTAL`/`INN`/`STORAGE`/`INVENTORY`/`WAYPOINT`/`DEAD` 모달 동기화(포탈 이동 시 카메라 스냅 + `initial_burst=True` + `"waypoint"` SFX + 환경음 갱신) → `step()` 이후 `_station_tab_from_events(events)` 우선 적용 → 동적 앰비언트 전환(`active_ambient_track()`, 볼륨 dirty-check) → `world_renderer.cam_yaw`/`hud.cam_yaw` 전파 및 `world_renderer.sync(sim)`(`settlement_nodes`·6슬롯 광원 통합 포함) / `entity_renderer.sync(sim, dt, tb, pb)`(`npc_nodes`·이름표·접지 그림자 포함) / `hud.update_hud(sim, dt)`(전수 dirty-check, 안전지대 배지·골드·최인접 거점 나침반·미니맵 도로/다리/거점/포탈 오버레이·방사형 비네트·시야 화살표·탈것 `[X] 회수` 힌트 포함) → `not no_save` 시 `60s` 자동 저장
8. `return_to_title()` 시 저장 시도(실패 사유는 로그만 기록, 토스트는 원문 비노출 안내), `stop_ambient()`, 입력/카메라/FX/승리 플래그 초기화, `clear_transient_state()`(비네트·미니맵 캐시·상점/포탈 탭·페이지 초기화 포함, 그래픽 품질 설정 유지) 선행 호출

## 2. `src/voxel_frontier/` 아키텍처 및 실측 LOC (`45` `.py` 파일 / `ko.json` 포함 `46`, `31,856` LOC)

| 패키지 | 파일 수 | 패키지 LOC | 주요 모듈 및 책임 (`파일: LOC`) |
|---|---:|---:|---|
| `(root)` | 3 | 2,145 | `__init__.py` (`3`), `__main__.py` (`6`), `app.py` (`2,136`: Ursina 루프, 34 `EventKind`, `SHOP`/`PORTAL`/`INN` 모달·콜백·포탈 카메라 스냅/환경음/오디오 배선, 제로-롤 2.5D 카메라·`clip_plane_near/far`·수평면 조준·시각 `cam_yaw`·실엔진 스모크 단언, `DEAD` 복원/자동저장 차단, `select_hotbar` 모달 가드, `X` 탈것 회수, `PhysicsCue` 브리지, 품질 연동, `--no-save`/`--self-check`, 회전·심링크 차단 로깅, Win32 `MessageBoxW`) |
| `audio` | 2 | 1,057 | `__init__.py` (`1`), `synth.py` (`1,056`: `SYNTH_VERSION=3`, 멀티바 음악 BGM 6종 + SFX 23종 = `29` WAV, 인프로세스 결정론적 WAV 캐시, 심볼릭 링크 거부) |
| `core` | 5 | 612 | `__init__.py` (`1`), `config.py` (`47`), `events.py` (`64`: `EventKind` 34종), `math_utils.py` (`169`: 정수 `divmod`·`normalize_2d` 유한 방어 포함), `types.py` (`331`: `GameMode.SHOP`/`PORTAL`/`INN` 추가, `CURRENT_SCHEMA_VERSION=3`, `MAX_DAY_NUMBER=1_000_000`, `PhysicsCue`, `SurfaceMaterial`) |
| `data` | 2 | 735 | `__init__.py` (`1`), `catalog.py` (`734`: 21 블록/20 구조물/79 아이템/57 레시피/8 적/3 스킬/4 바이옴/8 마일스톤/`UPGRADE_COSTS`/`SURFACE_MATERIALS`/`MOB_PHYSICS`, `_LANG_RE` `\A...\Z`) + `i18n/ko.json` (`536`키) |
| `game` | 17 | 9,278 | `__init__.py` (`1`), `bosses.py` (`1,952`: 14점 안전지대·야간 대피 유지/새벽 임박 유예 차단·언로드 투사체 즉시 정리/`*_if_loaded`·`_clamp_dt`/`_is_finite_vec3`·토템 보존/방향 정규화·습격 지상 재시도·보스 AoE/2페이즈 수직 `Y` 제한·보스 AABB 안전 소환), `combat.py` (`123`), `crafting.py` (`169`: 원자적 슬롯 스냅샷 롤백), `day_night.py` (`193`: `advance_to_morning()` 습격 무임승차 차단), `defense.py` (`387`: 로드 청크 포탑/LOS/함정 가드·안전지대 차단·유한 좌표 가드), `economy.py` (`389`: 제로-차익거래 22구매/73판매/6보호·원자적 롤백·`hp > 0`·`MAX_GOLD` 초과 판매 거부/`MAX_TRADE_QTY`), `entities.py` (`381`: `PlayerState.gold`/`discovered_settlements`·`NpcEntity`·`CropState` `1e7` 상한·`SEC-F007`), `inventory.py` (`313`: `bool`/비양수 수량 거부), `landmarks.py` (`273`: 안전지대/도로 6블록 회피·유한 발견/`radius` 가드·횃불/상자 HP 불변식), `lifestyle.py` (`639`: 안전지대 아사 클램프/화로 유한+수직 `|dy| <= 4.0` 회복·실거리 낚시·수분 캐시), `milestones.py` (`91`), `persistence.py` (`714`: v3 `gold`/`discovered_settlements`·`1e7` 상한·`hp <= 0` 시 `GameMode.DEAD` 복원·야간 대피 보존·복원 보스 재배치·고아 상자 정리), `save_store.py` (`354`: `saves_root` 심볼릭 링크 거부), `settlements_runtime.py` (`784`: 포탈/여관 `hp > 0` 가드·NPC/거점 발견·유한 거리/Y `1e7` 정합·부유 몹 Y 정제), `simulation.py` (`1,660`: 거점·상점·포탈·여관·안전지대·공용 제작 시설·도로 스텝업·블록/구조물 보호·`_in_reach` 엄격 정수·`PhysicsCue`), `transport.py` (`855`: 공유 `_teleport_player_to()`·`teleport_to_waypoint` `mode`/`hp > 0` 가드·나룻배/수레 고체 여유·탈것 회수) |
| `render` | 10 | 12,465 | `__init__.py` (`1`), `atlas.py` (`839`: `ATLAS_VERSION=3` `32×32×2` + 순수 PIL 그림자/비네트 + 심볼릭 링크 거부), `audio_player.py` (`224`: 60Hz `setVolume()` dirty-check 포함), `entity_renderer.py` (`2,168`: `_sync_npcs` 로드 청크 가드·`_cached_ground_y` 미로드 비캐시·5역할 NPC·다관절 모델/장비 dirty-check/정지 그림자/플로팅 텍스트 풀/`knock_dir` 스파크), `hud.py` (`3,484`: 안전지대 배지·골드·거점 나침반·미니맵 도로/다리 캐시(`_minimap_road_cache`)·`show_shop`/`show_portal`/`show_inn`·전 모달 `_click_kw()`·전수 dirty-check·방사형 비네트·Pause 품질 토글), `mesh_builders.py` (`1,116`: `build_npc_model` 5역할, 지연 import), `shaders.py` (`779`: GLSL 130 + `panda3d.core` 벡터 캐시 + `pow(..., 1e-5)`), `ui_theme.py` (`141`: 거점/안전지대/미니맵 토큰 11종), `vfx.py` (`1,414`: 엔티티 풀링·바운스 3D 파편·슬래시·충격파·예고 링·현수선 낚싯줄), `world_renderer.py` (`2,299`: `settlement_nodes`/`_settlement_anim` 9종 시설·포탈 소용돌이·결계 링·float32 클램프·6슬롯 `PointLight`·`double_sided=False`·`cam_yaw` 구름/하늘·`flatten_strong`·선형 안개·셰이더·입자) |
| `world` | 6 | 5,564 | `__init__.py` (`1`), `chunk.py` (`423`: `settlement_plan` 노출·`ensure_chunk` 보호 블록 델타 필터(`SEC-F008`)·`Chunk` `biomes`/`surfaces` 캐시·`edit_version`·`max_new_chunks` 버짓·`floor` 정렬), `generator.py` (`318`: 지연 `settlement_plan`·4-레이어 `ChunkOverlay`·`no_foliage_mask`·`sample_column()` 비트 동일 유지), `mesher.py` (`851`: Panda3D 전면 와인딩·컬링 후 미세 변주·6면 매립 스킵·경량 식생 `-84%`), `physics.py` (`622`: 로드 전용 `raycast_voxel` + `extra_targets_2`, `CollisionResult`, `compute_submersion`, `sample_water_wave`), `settlements.py` (`3,349`: 결정론적 `SettlementPlan` LRU-32·다중 링 배치·밀집 방지·건조 강둑 `start_city` 진입로·2D 4-인접 1-Lipschitz(`|dy| <= 1`) 완화·6블록 A* 도로·아치형 다리·4방위 개방 여관·`_facility_protected_cells`·2-패스 분리 `dilate_no_foliage`) |
| **합계** | **45** | **31,856** | *(v0.7.0 `fb722ef`: `45` `.py`, `31,530` LOC / Turn 8 `15692f2`: `42` `.py`, `24,010` LOC / `v0.6.0` `85d30a3`: `42` `.py`, `22,540` LOC / `v0.5.0` `76e338d`: `39` `.py`, `12,730` LOC / `v0.4.0` `c799600`: `32` `.py`, `7,062` LOC)* |

## 3. 완료된 마일스톤 및 감사 이력

| 단계 | 커밋 / 범위 | 핵심 결과 | 테스트 기준 |
|---|---|---|---|
| Phase 1~4 + Turn 1 수정 | `887a4bf` | `audit_report_1.md`(`HOLD`) Critical 1 / Major 11 / Minor 6 / Conflict 2 전량 수정 | `51 passed in 90.67s` |
| Turn 2 독립 재감사 | `a153a8b` | `audit_report_2.md` **`PASS`** (Turn 1 전량 `Verified`) | `51 passed in 76.10s` |
| Minor 폴리시 | `b473db1` | `IMP-F009`(빈 슬롯 해제 무반응), `SEC-F004`(`active_hotbar`/`deltas`/`import re`) | `53 passed in 91.32s` |
| Windows 패키징 & GH Actions | `c799600` (`v0.4.0`) | `voxel_frontier.spec`, `windows-release.yml`, `sys.frozen`, 파일 로깅 | `56 passed` |
| **M1** 데이터·계약·핵심 수정 | `v0.5.0` | `EventKind` 34종, SSoT, 구리 티어, 제단 3종, 마일스톤 8종, `bridge_plank`/`trophy` 보호, `CraftAvailability`, `get_terrain_surface_y` | `87 passed` |
| **M2** 헤드리스 모듈화·루프 | `v0.5.0` | `simulation.py` 7개 서브모듈 분해(M2 시점 `880` LOC), 헬퍼 13종, `crop.stage`/유적 BFS/포탑 LOS/벽 HP/탈것 회수 수정 | `107` non-E2E |
| **M3** 동적 오디오·3D FX | `v0.5.0` | `SYNTH_VERSION=2`(`29` WAV), `ATLAS_VERSION=2`, `AudioPlayer` 채널 분리, 대기 틴트/실루엣/범위 링/FX | `13/13` 스텁 |
| **M4** 한국어 HUD/UX | `v0.5.0` | `ko.json` `401`키, FIFO 토스트 큐, 8 제작 탭, 비율/툴팁/강화 미리보기, 페이지네이션, `백팩 모두 넣기`, 설정 | `0` 약어 충돌 |
| **M5** 앱 통합·CI·문서 | `v0.5.0` | `app.py` 34 `EventKind`/공간 감쇠/`--no-save`/오류 비노출/`MessageBoxW`/2차 경계 방어, `pyproject.toml`, CI 스모크, 문서 10종 정합화 | `test_m5`: `24/24` |
| **E2E** 무결성·보안·스텁·티어 1~4 | `v0.5.0` | `tests/e2e/` `11` `.py` 파일(테스트 `7`모듈 + 지원 `4`모듈, `144`개: 무결성 `8` + 계약/AST 보안 `14` + 스텁 `13` + 티어 1~4 `109`) | **`144/144 PASS`** |
| **Final (F22)** Tier 5 경계 강화 & 정합화 | `v0.5.0` | `floor_div_mod` `divmod`, `chunk.py` 정규 ASCII 델타, `active_boss`/버프 타이머/`NaN` fail-closed, `app.py` `R1/R3/R4/R6/R7/R9`, `world_renderer.py` 예외 축소, `test_tier5_hardening.py`(`9`) | **`328/328 PASS`** |
| **Turn 3 감사 보완** | `v0.5.0` (`76e338d`) | `audit_report_3.md`(`HOLD`, `cb5faf1`): `DBG-F008`/`XPF-F003`(`--self-check`), `DBG-F009`(부트스트랩 로깅), `DBG-F010`(`VoxelFrontier/` ZIP & 태그 일치), `SEC-F005`(Node 24 SHA 핀닝 & `RotatingFileHandler`/심링크 거부), `IMP-F010` | **`331/331 PASS`** |
| **G1** 코어 물리·재질·파동·메셔 | `v0.6.0` | `PhysicsCue`/`SurfaceMaterial`, `SURFACE_MATERIALS`/`MOB_PHYSICS`, `move_and_collide_detailed`(서브스테핑·계단 스텝업), `sample_water_wave`, 수관 그림자·바이옴 틴트·수심/해안·자발광·LUT 메셔 | `test_g1`: `29/29` |
| **G2** 헤드리스 운동학·전투·탄도·탈것·낚시 | `v0.6.0` | `PhysicsCue` 큐(`64` 상한), 마찰 감속·점프 버퍼·가변 점프·부력, 질량 넉백·보스 예고, 포물선 활/바위·DDA 법선, 바운스/부유/유도 드랍, 관성 수레/나룻배, 포물선 낚시(전부 비직렬화) | `test_g2`: `37/37` |
| **G3** `ATLAS_VERSION=3`·GLSL 130·대기·구조물 | `v0.6.0` | `32×32×2`(`256×256`) 아틀라스 + 순수 PIL 그림자/비네트, 인라인 GLSL 130 지형/수면 셰이더, 선형 안개 `(56, 118)`, 2차 감쇠 점광원, 살아있는 구조물·바이옴 입자·구름·`set_quality()` | `test_g3`: `20/20` |
| **G4** 다관절 3D 모델·접지 그림자·물리 VFX | `v0.6.0` | `mesh_builders.py` + `vfx.py` 신규, 다관절 영웅/몬스터 5/보스 3/탈것/투사체, 높이 감쇠 그림자, 복셀 바운스 파편·슬래시 호·충격파·예고 링·현수선 낚싯줄·채굴 균열·`handle_physics_cues()` | `test_g4`: `21/21` |
| **G5** 카메라·비네트·품질 토글·D3D 문서 | `v0.6.0` | 스프링 카메라/룩어헤드/부드러운 FOV/대시 킥/착지 딥/방향성 트라우마 쉐이크, `PhysicsCue` 브리지, HUD 방사형 비네트·Pause `그래픽 품질` 토글, 적대적 입력·빈 인스턴스 방어, D3D 10종 동기화 | `test_g5`: `20/20`, A7 `6/6` |
| **E2E (`gfx-phys-v1`)** 그래픽·물리 티어 1~4 | `v0.6.0` | `tests/e2e/test_gfx_phys_tier{1..4}.py` `94` 수집 항목(Tier 1 `46`, Tier 2 `32`, Tier 3 `10`, Tier 4 `6`) | **`94/94 PASS`** |
| **Final (`F18`)** Phase 1~2 Tier 5 강화 | `v0.6.0` | `physics.py` `10**400` `OverflowError`, `world_delta.json` 정제, 오염 탈것·이중 NaN·`NaN` HP/0 HP 재생·수영/대시 리셋·`app`/`hud`/`shaders`/`world_renderer` 경계 방어 + `test_gfx_phys_tier5_hardening.py`(`13`) | **`565/565 PASS`** |
| **Turn 4 감사 보완** | `2aa7d70` / `db86350` | `audit_report_4.md`(`HOLD`): 9/9 전량 수정 및 Turn 5 재감사 **`Verified`** (`IMP-F011`+`XPF-F004`, `DBG-F011`~`F014`, `SEC-F006`, `IMP-F012`~`F013`) + `test_turn4_audit_regressions.py`(`7`) | **`572/572 PASS`** |
| **Turn 5 감사 보완** | `9a311c8` / `475f84e` | `audit_report_5.md`(`HOLD`): `DBG-F015`(원거리 탈것·드랍·보스·그림자·파티클 언로드 청크 스래싱 차단), `DBG-F016`(보스 AABB 비충돌 소환 탐색), `DBG-F017`(`bobber_dip`/`hover_offset`/`bob_offset` 단일 기준), `DBG-F018`(`knock_dir` 방향성 스파크 연결), `IMP-F014`(잔여 문서 수치·`nearest_reclaimable_vehicle`·`shaders.py` `pow(..., 1e-5)`·Pillow 14 경고 제거) + `test_turn5_audit_regressions.py`(`8`) | **`580/580 PASS`** |
| **Turn 6 독립 재감사** | `a43ef8f` (`v0.6.0`) | `audit_report_6.md` **`PASS`** (Turn 5 5/5 + Info 4/4 전량 `Verified`, Pass 1~3 잔여 지적 `0`건, 릴리스 `85d30a3`) | **`580/580 PASS`** |
| **Turn 7 Windows 10 집중 감사 보완** | `a63fcf1` / `84ed3c2` / `bc15b3e` | `audit_report_7.md`(`HOLD`, `7e4bfb2`): 7/7 전량 수정 및 Turn 8 재감사 **`Verified`** (`DBG-F019`/`XPF-F005`, `DBG-F020`, `IMP-F015`, `DBG-F021`/`IMP-F016`, `DBG-F022`) + `test_turn7_audit_regressions.py`(`6`) | **`586/586 PASS`** |
| **Turn 8 전 기능 실실행 감사 보완** | `15692f2` (`v0.7.0`) | `audit_report_8.md`(`HOLD`, `9423bee`): `IMP-F017`(도끼 근접 우선), `DBG-F023`(제단 철거 즉시 캐시 무효화), `DBG-F024`(낚시 실거리 통일), `DBG-F025`(야간 습격 지상 재시도·0마리 방지), `IMP-F018`(모닥불 미활성 배치), `DBG-F026`(유적 HP·텔레포트 선로드), `DBG-F027`(탈것 고체 여유), `DBG-F028`(제작 원자적 롤백·보스 AoE 수직 Y 제한), `SEC-F007`(역직렬화/고아 상자/`bool` 수량 차단), `IMP-F019`(문서 정합화) + `test_turn8_audit_regressions.py`(`9`) | **`595/595 PASS`** |
| **S1** 거점·도로·다리·안전지대 공간 계획 | `v0.7.0` | `core/types.py`(`SHOP`/`PORTAL`/`INN`), `world/settlements.py`(LRU-32, 시작 도시+링1/링2+길가 여관, MST+루프 A* 도로, 나룻배 통항 아치형 다리, 4-레이어 `ChunkOverlay`), `world/{generator,chunk}.py`, `test_s1_settlements_worldgen.py`(`37`), 96+38 시드 스트레스 결함 0건, 감사 `CLEAN` | **`632/632 PASS`** |
| **S2** 경제·상점·포탈·여관·NPC·14점 안전지대 | `v0.7.0` | `game/{economy,settlements_runtime}.py` 신규 등 11개 `game/` 모듈: `gold`/`discovered_settlements` v3 호환, `Fraction` 제로-차익거래(22구매/73판매/6보호), 무료 포탈/여관·아침 스킵 무임승차 차단, 14점 안전지대(`1,145/1,145` 매트릭스), `test_s2_gameplay_economy_safezone.py`(`9`), 감사 `CLEAN` | **`641/641 PASS`** |
| **S3** 3D 거점 시설·우호 NPC 모델·조명 | `v0.7.0` | `render/{mesh_builders,world_renderer,entity_renderer}.py`: `build_npc_model` 5역할, `settlement_nodes`/`_settlement_anim` 9종 시설·6슬롯 `PointLight` 통합, `npc_nodes`/`_npc_shadows` 16m 이름표·접지 그림자, `test_s3_render_settlements_npcs.py`(`10`), Xvfb 스모크 PASS, 감사 `CLEAN` | **`99/99` 렌더 + `3/3` S3 E2E** |
| **E2E (`SETTLEMENT_E2E_READY: v0.7.0`)** | `v0.7.0` | `tests/e2e/test_settlement_tier{1..4}.py` `114` 수집 항목(Tier 1 `48`, Tier 2 `48`, Tier 3 `12`, Tier 4 `6`, `758` 단언), 감사 `CLEAN` | **`114/114 PASS`** |
| **S4** HUD·미니맵·모달·앱 배선·i18n·문서 | `v0.7.0` | `render/{ui_theme,hud}.py`(11토큰, 안전지대 배지·골드·거점 나침반·미니맵 도로/다리/거점/포탈/외곽 핍·`show_shop`/`show_portal`/`show_inn`), `app.py`(4콜백·Esc/단축키 격리·포탈 스냅·29 WAV 재사용), `ko.json`(`536`키), `test_s4_hud_modals_app_smoke.py`(`10`), 루트 D3D 문서 10종 동기화 | **`775/775 PASS`** |
| **Final (`F16`)** Phase 1~2 Tier 5 화이트박스 강화 | `v0.7.0` (`fb722ef`) | 21건 화이트박스 결함 전량 수정(`simulation.py` 구조물 보호·`_in_reach` 엄격 정수·조회/근접/지표 `1e7` 유한 가드, `lifestyle.py` 정착지 화로 유한 좌표 가드, `settlements_runtime.py` 유한 거리/비수치·0-HP 거부/`max_dist`·Y `1e7` 정합/부유 몹 Y 정제, `persistence.py`/`entities.py` `1e7` 상한 일치·`GameMode.PLAYING` 복원, `bosses.py`/`defense.py`/`landmarks.py`/`transport.py` 토템 보존·방향 정규화·직접 호출 `10**400` 방어·웨이포인트 좌표·하차 동기화, `hud.py` 실엔진 Ursina 8.3 `_click_kw()` 전 모달 확장·`>4,300`자리 정수/`MAX_GOLD`/XP/`±1e308`/공격력/부분 스텁 방어, `world_renderer.py` float32 `[-1e6, 1e6]` 클램프, 미사용 import `12`건 제거) + `test_settlement_tier5_hardening.py`(`25`) | **`800/800 PASS`** |
| **Turn 9 전 기능 실실행 감사 보완** | `9aacac2` (`v0.7.1`) | `audit_report_9.md`(`HOLD`, `a4db2ce`): `DBG-F029`(로드 청크 포탑/LOS/함정 가드·언로드 투사체 즉시 정리/`*_if_loaded`), `IMP-F020`(새벽 임박 안전지대 습격 무임승차 차단·야간 대피 유지), `DBG-F030`(0 HP `GameMode.DEAD` 복원·사망 자동저장 차단·포탈/웨이포인트/상점 `hp > 0` 가드), `DBG-F031`(`start_city` 진입로 건조 강둑 확장·수면 종단 제거), `DBG-F032`(2D 4-인접 1-Lipschitz `|dy| <= 1` 도로·다리 완화), `IMP-F021`(여관 4방위 3폭 개방·이정표 보호), `IMP-F022`(`BUILD_GUIDE.md` 태그·HUD `_click_kw()`), `DBG-F033`(`_sync_npcs` 로드 청크 가드·미로드 그림자 비캐시), `DBG-F034`(미니맵 도로 오버레이 캐시·2-패스 `dilate_no_foliage`), `DBG-F035`(`select_hotbar` 모달 가드·`MAX_GOLD` 초과 판매 거부), `SEC-F008`(보호 블록 변조 델타 차단·화로 수직 `Y` 경계) + `test_turn9_audit_regressions.py`(`11`) | **`811/811 PASS`** |
| **Turn 10 독립 재감사 (`PASS`)** | `1c07310` (`v0.7.1`) | `audit_report_10.md` **`PASS`**: Turn 9 `12/12` + 보너스 `Info` 전량 `Verified`, 신규 `Critical`/`Major`/`Minor` 및 회귀 `0`건, 미공개 7시드 포함 20-시드 스트레스 `0`결함, 미니맵 베이스 재구축 `-60.4%`(`11.11 → 4.40 ms`), 비차단 `IMP-F023`(`spec.md` §8 트리 4줄) 1건 권고 | **`811/811 PASS`** |
| **Turn 11 `v0.7.1` 릴리스 최종 승인 감사** | `9854cf1` / `6cbc631` (`v0.7.1`) | `audit_report_11.md` **`PASS` (최종 승인)**: `IMP-F023` **`Verified`**, `0.7.1` 6중 교차 일치, `test_turn9_dbg_f034` 결정론적 `road_kind_calls == 0` 강화, GitHub Actions `52443606883`(4/4 `success`) & `52443603300`(3/3 `success`), `VoxelFrontier-v0.7.1-windows-x64.zip` SHA-256·`PYZ.pyz` `44/44` 모듈 포렌식 검증 완료, 신규 결함 **`0`건** | **`811/811 PASS`** |

## 4. 최신 검증 증거 (실측 명령 및 출력 요약)

### 4.1 `v0.7.1` 패치 릴리스 최종 승인 검증 (Turn 9~11 `PASS`, 커밋 `9aacac2` / `9854cf1` / `6cbc631`, 태그 `v0.7.1`)
1. **전체 테스트 스위트 (총 `811` 수집 항목, `49` 모듈: `v0.7.0` `800` + Turn 9 회귀 `11`)**
   - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -p no:cacheprovider -q`: **`811 passed in 507.75s (0:08:27)`** (`0 failed, 0 errors, 0 skipped, 0 warnings`)
   - Turn 11 독립 로컬 회귀·콘텐츠·계약/AST 보안 스위트(`test_turn9_audit_regressions.py` 강화 `road_kind_calls == 0` 포함): **`33 passed in 68.48s` (`0 warnings`)**
2. **20-시드 독립 스트레스 · 성능 · 정적 · `--self-check` · `git diff --check`**
   - Turn 10 독립 20-시드 스트레스(미공개 7시드 `256, 512, 999, 1234, 2026, 4096, 8888` 포함): `bad_spurs=0`, `bad_cliffs_outside=0`, `bad_cliffs_all=0`, `bad_inns_unseen=0`, `unprotected_signs=0`
   - 성능 실측: 웜 미니맵 베이스 재구축 `11.11 ms → 4.40 ms` (`-60.4%`), 콜드 플랜 `seed=4242` `737.8 → 656.4 ms` / `seed=42` `601.2 → 484.8 ms`, 웜 49청크 생성 `43.62 ms/chunk` · 메싱 `29.76 ms/chunk` (회귀 `0`), AST 보안·격리 `0`위반
   - `PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests packaging`: 종료 코드 `0`, Ruby `YAML.safe_load_file` 2건 `OK`, 격리 `--self-check` `self-check OK: i18n=536 wavs=29 atlas=25110 bytes frozen=False` (`saves/` 미생성), `git diff --check` 종료 코드 `0`
3. **GitHub Actions CI & `v0.7.1` GitHub Release 실측 (태그 `v0.7.1` 커밋 `9854cf1` — 런 `52443606883` 4/4 `success` & `main` 런 `52443603300` 3/3 `success`; 직전 `9aacac2`/`7368783` 런 `52433738492`/`52434616380` 전량 `success`)**
   - `Headless Tests (Linux)` (`162232421258`): `success` (`2m59s`, **`811 passed, 0 failed, 0 warnings`**)
   - `Offscreen Smoke (Linux)` (`162233716830`): `success` (`22s`, 실엔진 Ursina `8.3.0` 4방향 제로-롤 불변식 + `ci_smoke.png` 업로드)
   - `Build Windows Desktop App (.exe zip)` (`162233716835`): `success` (`1m19s`, `voxel_frontier-0.7.1-py3-none-any.whl` `354,928` bytes, `VoxelFrontier.exe` `13,032,972` bytes, `self-check OK: i18n=536 wavs=29 atlas=24729 bytes frozen=True` `110` bytes 로그, Node.js 20 경고 `0`건)
   - `Publish GitHub Release` (`162234296075`): `success` (`26s`, `Voxel Frontier v0.7.1` `Latest` 발행)
4. **`VoxelFrontier-v0.7.1-windows-x64.zip` 포렌식 무결성 실증 (`audit_report_11.md`)**
   - `sha256sum -c`: **`OK`** (`2cbcdf370eafc6ba412c955f07d83f9f56ff7a8cfe50770171090bd45b8d836d`), 크기 `71,830,831` bytes (`.sha256` `104` bytes)
   - 압축 구조: 단일 루트 `VoxelFrontier/`, `500` 엔트리(`494` 파일 `6` 디렉터리), 금지 항목(`saves/`, `logs/`, `.cache/`, `numpy`, `pytest`, `tkinter`, `.env`, `token`) **`0`건**, `ko.json` `536`키 · `Config.prc` · `87` DLL(`panda3d` `37`개) 포함
   - `VoxelFrontier.exe` 내부 PyInstaller `PYZ.pyz` (`1,539` 모듈): `voxel_frontier` 모듈 **`44/44` 포함 (`MISSING=[]`)**, 내장 바이트코드 `__version__ == '0.7.1'` 일치 확인

### 4.2 `v0.7.0` 거점·도로·다리·포탈·상점·안전지대 업그레이드 실측 검증 (`fb722ef`, 태그 `v0.7.0`, CI 런 `52063236755`)
1. **전체 테스트 스위트 (총 `800` 수집 항목, `48` 모듈: 기존 `595` + S1 `37` + S2 `9` + S3 `10` + S4 `10` + Settlement E2E `114` + Tier 5 강화 `25`)**
   - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -p no:cacheprovider -v`: **`800/800 PASS`** (`0 failed, 0 errors, 0 skipped, 0 warnings`)
2. **바이트코드 컴파일 · `--self-check` · `git diff --check`**
   - `PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests packaging`: 종료 코드 `0`
   - 격리 `VOXEL_FRONTIER_HOME` `--self-check`: `self-check OK: i18n=536 wavs=29 atlas=25110 bytes frozen=False` (`saves/` 미생성)
   - `git diff --check`: 종료 코드 `0`
3. **오프스크린 Xvfb 12프레임 실엔진 스모크 & 실엔진 Ursina 8.3 모달/한글 스샷 검증**
   - `xvfb-run -a python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --no-save --screenshot <tmp>/smoke.png`: 종료 코드 `0`, `1280×720` RGBA PNG 비어 있지 않음, `STDERR=0B`, `saves/` 미생성
   - 실엔진 Ursina 8.3.0 프로브(`show_inventory` `I` 키 + `show_shop`/`show_portal`/`show_inn` + 한글 `--screenshot` 경로): 전량 종료 코드 `0`

### 4.3 `v0.7.0` 포함 Turn 8 전 기능 실실행 감사 보완 실측 검증 (`15692f2`)
1. **전체 테스트 스위트 (총 `595` 수집 항목, `39` 모듈: `v0.6.0` `580` + Turn 7 `6` + Turn 8 `9`)**
   - 로컬 `PYTHONPATH=src pytest -q` + 보정 2건 재실행: **`595/595 PASS`** (`0 failed, 0 errors, 0 skipped, 0 warnings`)
2. **바이트코드 컴파일 · YAML 파싱 · `--self-check` · `IMP-F019` · 저장소 전체 `git diff --check`**
   - `PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests packaging`: 종료 코드 `0`
   - Ruby `YAML.safe_load_file` (`.github/workflows/windows-release.yml`, `.gitlab-ci.yml`): 2건 모두 `OK`
   - `VOXEL_FRONTIER_HOME=/tmp/vf_t8_sc PYTHONPATH=src python3 -m voxel_frontier --self-check`: `self-check OK: i18n=430 wavs=29 atlas=25110 bytes frozen=False` (`saves/` 미생성)
   - `rg -n 'SYNTH_VERSION=2|피치 \`38' spec.md designs.md BUILD_GUIDE.md README.md SECURITY.md LESSONS_LEARNED.md`: `0`건 (현행 문서 전량 `SYNTH_VERSION=3`·`35.264°` 일치)
   - `git diff --check`: 종료 코드 `0`
3. **GitHub Actions CI 실측 (커밋 `15692f2`, 런 ID `51833111394`)**
   - `Headless Tests (Linux)` (`160246295433`): `success` (`2m13s`, **`595 passed in 117.98s (0:01:57)`**, 경고 `0`건)
   - `Offscreen Smoke (Linux)` (`160247238711`): `success` (`52s`, `스모크 실제 Ursina 카메라 불변식 통과 (4방향 제로-롤, clip_near=-80.0, clip_far=220.0, WASD 일치)`, `ci_smoke.png` 업로드)
   - `Build Windows Desktop App (.exe zip)` (`160247238789`): `success` (`1m16s`)
     - `Self-check frozen Windows executable`: `self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True` (`110` bytes 로그, 종료 코드 `0`, 오류/트레이스백/`saves/` 부재)
     - 아티팩트: `VoxelFrontier-v0.6.0-windows-x64.zip` (`71,673,390` bytes) + `.sha256`, 최상위 단일 폴더 `VoxelFrontier/`, Node.js 20 deprecated 경고 `0`건

### 4.4 `v0.7.0` 포함 Turn 7 Windows 10 집중 감사 보완 실측 검증 (`a63fcf1` / `84ed3c2` — Turn 8 `7/7 Verified`)
1. **전체 테스트 스위트 (총 `586` 수집 항목, `38` 모듈: `v0.6.0` `580` + Turn 7 `6`)**
   - 로컬 `PYTHONPATH=src pytest -q`: **`586 passed in 262.81s (0:04:22)`** (`0 failed, 0 errors, 0 skipped, 0 warnings`)
2. **바이트코드 컴파일 · YAML 파싱 · `--self-check` · 저장소 전체 `git diff --check`**
   - `PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests packaging`: 종료 코드 `0`
   - Ruby `YAML.safe_load_file` (`.github/workflows/windows-release.yml`, `.gitlab-ci.yml`): 2건 모두 `OK`
   - `VOXEL_FRONTIER_HOME=/tmp/vf_t7_sc PYTHONPATH=src python3 -m voxel_frontier --self-check`: 종료 코드 `0`, `logs/voxel_frontier.log` 생성, `saves/` 미생성
   - `git diff --check`: 종료 코드 `0` (트레일링 공백 및 EOF 빈 줄 `0`건)
3. **오프스크린 Xvfb 실엔진 스모크 (제로-롤 4방향 카메라 단언 + `double_sided=False` 육안 검증)**
   - `xvfb-run -a -s "-screen 0 1280x720x24" python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --no-save --screenshot /tmp/vf_t7_smoke.png`
   - 출력: 종료 코드 `0`, `스모크 실제 Ursina 카메라 불변식 통과 (4방향 제로-롤, clip_near=-80.0, clip_far=220.0, WASD 일치)`, `1.2M` RGBA PNG 육안 검증 완료(수평 지평선, 뒷면 구멍 없음, 경량 꽃/덤불 및 미니맵 시야 화살표 확인)
4. **GitHub Actions CI 실측 (커밋 `84ed3c2`, 런 ID `51815560108`)**
   - `Headless Tests (Linux)` (`160190300773`): `success` (`1m51s`, `586 passed in 96.89s (0:01:36)`, 경고 `0`건)
   - `Offscreen Smoke (Linux)` (`160191046627`): `success` (`36s`, `스모크 실제 Ursina 카메라 불변식 통과 (4방향 제로-롤, clip_near=-80.0, clip_far=220.0, WASD 일치)`, `ci_smoke.png` 업로드)
   - `Build Windows Desktop App (.exe zip)` (`160191046540`): `success` (`1m27s`)
     - `Self-check frozen Windows executable`: `self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True` (`110` bytes 로그, 종료 코드 `0`, 오류/트레이스백/`saves/` 부재)
     - 아티팩트: `VoxelFrontier-v0.6.0-windows-x64.zip` (`71,668,681` bytes) + `.sha256`, 최상위 단일 폴더 `VoxelFrontier/`, Node.js 20 deprecated 경고 `0`건

### 4.5 `v0.6.0` (그래픽·물리 업그레이드 + Turn 4~6 감사 `PASS`) 실측 이력
1. **전체 테스트 스위트 (총 `580` 수집 항목, `37` 모듈)**
   - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider`: **`580 passed in 369.43s (0:06:09)`** (`0 failed, 0 errors, 0 skipped, 0 warnings`)
2. **GitHub Actions CI 실측 (커밋 `9a311c8`, 런 ID `51787438900` / 릴리스 태그 `v0.6.0`, 커밋 `85d30a3`, 런 ID `51795618242`)**
   - `Headless Tests (Linux)`: `success` (`580 passed in 193.16s`, 경고 `0`건)
   - `Offscreen Smoke (Linux)`: `success` (`ci-smoke-screenshot` 업로드)
   - `Build Windows Desktop App (.exe zip)`: `success` (`self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True`)

### 4.6 `v0.5.0` GitHub Actions CI 실측 이력 (태그 `v0.5.0`, 커밋 `76e338d`, 런 ID `51718255962`)
- `Headless Tests (Linux)`: `success` (`331 passed`)
- `Offscreen Smoke (Linux)`: `success` (`ci-smoke-screenshot` 업로드)
- `Build Windows Desktop App (.exe zip)`: `success`
  - `Self-check frozen Windows executable`: `self-check OK: i18n=401 wavs=29 atlas=8221 bytes frozen=True` (종료 코드 `0`, 오류/트레이스백/`saves/` 부재)
  - 릴리스 에셋: `VoxelFrontier-v0.5.0-windows-x64.zip` + `.sha256`, 최상위 단일 폴더 `VoxelFrontier/`, Node.js 20 deprecated 경고 `0`건

## 5. 미검증 항목 및 잔여 리스크 (정직한 공개)
- **실기기 Windows GPU / OpenAL / `malgun.ttf` / 구형 OpenGL 드라이버**: 원격 Linux VM에는 물리 GPU·오디오 장치·Windows 환경이 없어 소프트웨어 OpenGL(`llvmpipe`, GLSL 130) + `NullAudioManager` + `NotoSansCJK-Regular.ttc`로만 검증됨. GLSL 130 미지원 GPU에서는 `shaders.py` 고정 파이프라인 폴백으로 동작하나 실기기 시각 체감 검증이 필요.
- **GitLab 실제 러너 미실행**: 원격 저장소는 GitHub(`origin`)이며 `.gitlab-ci.yml`은 구문·계약 테스트로만 검증됨.
- **영속성 및 보안 잔여 한계 (`SECURITY.md` §5)**: 3파일 순차 `os.replace()` OS 창, `O_NOFOLLOW`/하드링크 검사 미적용, 비보스 일반 습격자 `WorldSnapshot` v3 미저장, `world/generator.py` 직접 초대형 좌표 호출(세이브 상한 외부), `packaging/icon.ico` 미포함.
