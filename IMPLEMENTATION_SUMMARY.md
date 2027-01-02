# 복셀 프론티어 (Voxel Frontier) — 구현 요약 (`IMPLEMENTATION_SUMMARY.md`)

> 문서 버전: `0.9.0` (자체 `32×32` 도트 픽셀아트 아이콘 아틀라스 + UI 가독성/문구/물 셰이더/전투 연출 Phase A~C 완료, `888/888 PASS`) | 최신 동기화: `2027-01-02` | 기준 문서: `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `docs/design/v0.8.0_expansion_spec.md`, `docs/design/pixel_icon_spec.md`, `docs/audit/audit_report_1.md`~`audit_report_13.md`, `docs/audit/meta_audit_report_1.md`~`meta_audit_report_2.md`, `SECURITY.md`

## 1. 전체 런타임 흐름
1. `python3 -m voxel_frontier` (또는 설치형 `voxel-frontier`, Windows 번들 `VoxelFrontier/VoxelFrontier.exe` → `packaging/pyinstaller_entry.py`) → `voxel_frontier.app.main()` 실행
2. Windows 번들은 `voxel_frontier.app`/`ursina`/`panda3d` import **이전**에 `sys.frozen` stdio 보정(`os.devnull`)과 심볼릭 링크 거부 회전 로그(`RotatingFileHandler`, `2 MB × 3`, `<runtime_root>/logs/voxel_frontier.log`)를 구성하며, `app.main()`도 `core/config.py:resolve_runtime_root()` 해석 후 동일한 로깅 경계를 적용하고 `os.devnull` 대상 중복 `StreamHandler`를 부착하지 않는다.
3. `--self-check` 플래그 시 창 생성 없이 번들 import·`load_i18n("ko")`(`1,282`키)·아틀라스/오디오 생성·`SimulationEngine` 1틱·`model_loader.validate_model_registry()`(`models=0`, 필수 64-hex `sha256`·`height`·`schema_version` Fail-Closed)·실행 전 부재했던 `saves/` 미생성을 검증해 `self-check OK` 로그를 남기고 종료 코드 `0` 반환(실패 시 대화상자 없이 `1`). `--no-save` 플래그(또는 `smoke_frames > 0`) 시 `SaveStore` 미초기화(`saves/` 미생성)
4. `.cache/voxel_atlas.png`(`ATLAS_VERSION=5`, `8×8` `32×32×2` = `512×512` RGBA PNG, 토로이달 보로노이 수면 커스틱·메타·CRC·심링크 차단 검증) 및 `.cache/audio/*.wav`(`SYNTH_VERSION=3`, `31` WAV: 멀티바 음악 BGM `6` + SFX `25` [`boss_slam.wav`/`crit_hit.wav` 포함], 인프로세스 WAV 캐시·심링크 차단 검증) 자동 생성/복구; `data/icons/{atlas.png,registry.json}`(`32×32`, `465` 고유 + `8` 별칭)은 `icon_loader.py`가 최근접 필터링(`filtering=None`)으로 지연 로드·폴백하며, `128×128` 캐릭터/몬스터/NPC 텍스처·접지 그림자·화면 비네트는 순수 PIL 인메모리 생성
5. Ursina 8.3.0 / Panda3D 1.10.16 창(`1280×720`, `window.fps_counter.enabled = False`) 초기화, 직교 카메라(`fov=22`, `clip_plane_near=-80.0`, `clip_plane_far=220.0`, 제로-롤 명시 회전 `rotation=(35.2644°, cam_yaw, 0.0)`), GLSL 130 셰이더(도메인 워핑 해안선/리플·폴백 안전), 한글 폰트, `HudController` 확장 콜백 `20`종(`on_sort_backpack`, `on_consolidate_backpack`, `on_equip_skill`, `on_unequip_skill`, `on_open_skills` 포함) 연결
6. `TITLE` ↔ `WORLD_SELECT` → `PLAYING` 진입(`v1~v3 → v4` 자동 마이그레이션, 카메라 스냅, `initial_burst=True`, 동적 앰비언트 시작)
7. 매 프레임 `_update_camera(dt)` 선행 → 수평면 조준 + 로드 전용 블록 피킹 → `R/V/C/X` 4슬롯 스킬(`X` 비탑승·안전지대 외곽 전투 시 4번 스킬 우선, 안전지대 내부·비전투·탑승 시 탈것 회수 우선)·`K` 스킬 로드아웃 모달(열람 중 일시정지, 검색 비활성 `INVENTORY` 전환 지원) → `SimulationEngine.step(dt, InputState)`(상태이상 9종·15스킬·특수 화살 6종/폭탄 3종·40몬스터 3단계 리쉬/부하 편대/디스폰·`elite_camps`·8제작대 `298`레시피·`380/380` 도달 경제) → `consume_physics_cues()` → 렌더러(`40`구조물, `40`몬스터, `15`스킬 전용 VFX, `49`무기 베기 티어, `16`보스 테마+경고 광휘, `9`상태이상 3D 표시, Opt-in `model_loader` Panda3D `setPos`/`setColorScale` 호환·0ms 폴백, `128×128` 텍스처) 및 `hud.update_hud(sim, dt)`(정상 프레임 `.text` 쓰기 `0`회, 도트 아이콘 8개 화면 연동, `12/12` 모달 딤+`play_root` 분리, 4스킬바·상태이상 바·보스 티어/호위 바·미니맵 정예/레어보스 핍·`SEC-F013` 정제) → `not no_save` 시 `60s` 자동 저장
8. `return_to_title()` 시 저장 시도(원문 비노출), `stop_ambient()`, 입력/카메라/FX/승리 플래그 초기화, `clear_transient_state()`(비네트·미니맵 캐시·`_skills_open`·`_craft_search_field`·상점/포탈 탭 초기화 포함) 선행 호출

## 2. `src/voxel_frontier/` 아키텍처 및 실측 LOC (`59` `.py` 파일, `47,463` LOC; `tools/import_glb.py` · `tools/generate_icons.py` 별도)

| 패키지 | 파일 수 | 패키지 LOC | 주요 모듈 및 책임 (`파일: LOC`) |
|---|---:|---:|---|
| `(root)` | 3 | 2,418 | `__init__.py` (`3`), `__main__.py` (`6`), `app.py` (`2,409`: Ursina 루프, 34 `EventKind`, `R/V/C/X` 4스킬·`X` 비탑승·안전지대 외곽 전투 4번 스킬 우선/안전지대 내부·비전투 탈것 회수 `is_in_safe_zone()`, `K`/`J`/`Victory` 모달 시뮬레이션 일시정지, 검색 `InputField` 포커스 단축키 억제, `craft_recipe`/`upgrade_gear` `INVENTORY`+생존 가드, `7`슬롯 `handle_unequip`, `7`제작대 탭 매핑, `_CAM_CRIT_FOV_PUNCH=-1.4`·`boss_slam`/`crit_hit` 재생, `--self-check` `validate_model_registry()`, 제로-롤 2.5D 카메라) |
| `audio` | 2 | 1,107 | `__init__.py` (`1`), `synth.py` (`1,106`: `SYNTH_VERSION=3`, 멀티바 음악 BGM 6종 + SFX 25종 = `31` WAV [`boss_slam`, `crit_hit` 추가]) |
| `core` | 5 | 727 | `__init__.py` (`1`), `config.py` (`47`), `events.py` (`64`: `EventKind` 34종), `math_utils.py` (`169`), `types.py` (`446`: `BlockId` `40`종, `StatusEffectId` `9`종/`StatusEffectInstance` `SEC-F012` 경계, `EQUIP_SLOTS` `7`슬롯, `INVENTORY_SIZE=54`, `CHEST_SIZE=36`, `CURRENT_SCHEMA_VERSION=4`, `MAX_ACTIVE_MOBS=36`, `InputState.skill_4_pressed`) |
| `data` | 13 | 3,019 | `__init__.py` (`1`), `catalog/` `12`모듈(`__init__.py` `229`, `blocks.py` `352`, `enemies.py` `609`, `i18n.py` `40`, `items_consumables.py` `122`, `items_equipment.py` `239`, `items_gathering.py` `312`, `items_structures.py` `260`, `milestones.py` `65`, `recipes.py` `382` [`298` 레시피], `skills.py` `261`, `status_effects.py` `147`) + `i18n/ko.json` (`1,282`키, `벽정`/`창공`/`빙철`/`흑요`/`기력` `0`건) + `models/registry.json` (`{"schema_version": 1, "models": {}}`, 번들 `.glb` `0`건) + `icons/{atlas.png,registry.json}` (`32×32`, `465` 고유 + `8` 별칭 = `473` ID) |
| `game` | 18 | 15,015 | `__init__.py` (`1`), `bosses.py` (`3,882`: 40종 몬스터/16보스·`toast.boss_phase3`·특수 화살 6종·폭탄 3종·장판·투사체 시너지/상태전파·3단계 리쉬/부하 `18m` 동기화/원거리 디스폰·`elite_camps` `0.5s` 2Hz 스캔/쿨다운 보호 축출/`remaining_escorts` 영속화·`MAX_ACTIVE_MOBS=36`·14점 안전지대), `combat.py` (`1,146`: 15스킬 `execute_skill`·LOS/안전지대/관통/장판/예고·7무기군·치명/흡혈/반사·콤보 히트스톱), `crafting.py` (`201`), `day_night.py` (`193`), `defense.py` (`440`), `economy.py` (`652`), `entities.py` (`590`), `inventory.py` (`689`), `landmarks.py` (`281`), `lifestyle.py` (`1,021`), `milestones.py` (`91`), `persistence.py` (`1,152`), `save_store.py` (`379`), `settlements_runtime.py` (`787`), `simulation.py` (`1,980`), `status.py` (`675`), `transport.py` (`855`) |
| `render` | 12 | 19,221 | `__init__.py` (`1`), `atlas.py` (`1,713`: `ATLAS_VERSION=5` `8×8` `512×512` 토로이달 보로노이 수면 커스틱 + 고속 `build_character_texture_128`/`load_character_texture_128`), `audio_player.py` (`224`), `entity_renderer.py` (`2,965`: 40몬스터/보스·5역할 NPC·`15`스킬 VFX·`16`보스 테마/수직 경고 광휘·`9`상태이상 3D 표시·Opt-in `try_build_glb_rig()` Panda3D 호환 + 절차적 폴백), `hud.py` (`5,469`: 도트 아이콘 8개 화면 연동·`12/12` 모달 딤+`play_root` 분리·`_CRAFT_PER_PAGE=8`·2줄 제작대 상태·스킬 바 `0.58`·`< 0.52` 초소형 폰트 `0`개소·7슬롯 전 `[정보]`/10종 확장 스탯 툴팁·54배낭 `380/380` 필터·36상자·`SEC-F013` 정제·전수 dirty-check·`_click_kw`), `icon_loader.py` (`1,110`: 심링크/경로탈출 차단·최근접 `Texture` 캐시·안전 폴백), `mesh_builders.py` (`1,806`), `model_loader.py` (`742`), `shaders.py` (`873`: GLSL `#version 130` 주기 연속 도메인 워핑 해안선/리플·4방향 파동 법선), `ui_theme.py` (`152`: `BG_MODAL_DIM` 포함), `vfx.py` (`1,609`: `49`무기 티어 슬래시 색상·`15`스킬 보조 VFX), `world_renderer.py` (`2,557`) |
| `world` | 6 | 5,956 | `__init__.py` (`1`), `chunk.py` (`477`), `generator.py` (`478`), `mesher.py` (`1,009`: `ATLAS_GRID=8`·40블록·약초 교차 쿼드 `16v/8t` `bad_winding=0`·수심 코너 스무딩/수중 AO 완화), `physics.py` (`642`), `settlements.py` (`3,349`) |
| **합계 (`src/`)** | **59** | **47,463** | *(별도 개발 도구 `tools/import_glb.py` · `tools/generate_icons.py` / 직전 `v0.8.1`: `58` `.py`, `44,452` LOC / `v0.8.0` `59f9ec0`: `58` `.py`, `44,006` LOC / `v0.7.1` `9854cf1`: `45` `.py`, `31,856` LOC / `v0.6.0` `85d30a3`: `42` `.py`, `22,540` LOC)* |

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
| **Turn 8 전 기능 실실행 감사 보완** | `15692f2` (`v0.7.0`) | `audit_report_8.md`(`HOLD`, `9423bee`): `IMP-F017`, `DBG-F023`~`DBG-F028`, `IMP-F018`~`F019`, `SEC-F007` + `test_turn8_audit_regressions.py`(`9`) | **`595/595 PASS`** |
| **S1** 거점·도로·다리·안전지대 공간 계획 | `v0.7.0` | `core/types.py`(`SHOP`/`PORTAL`/`INN`), `world/settlements.py`, `world/{generator,chunk}.py`, `test_s1_settlements_worldgen.py`(`37`) | **`632/632 PASS`** |
| **S2** 경제·상점·포탈·여관·NPC·14점 안전지대 | `v0.7.0` | `game/{economy,settlements_runtime}.py`, `Fraction` 제로-차익거래, 14점 안전지대, `test_s2_gameplay_economy_safezone.py`(`9`) | **`641/641 PASS`** |
| **S3** 3D 거점 시설·우호 NPC 모델·조명 | `v0.7.0` | `render/{mesh_builders,world_renderer,entity_renderer}.py`, `test_s3_render_settlements_npcs.py`(`10`) | **`99/99` 렌더 + `3/3` S3 E2E** |
| **E2E (`SETTLEMENT_E2E_READY: v0.7.0`)** | `v0.7.0` | `tests/e2e/test_settlement_tier{1..4}.py` `114` 수집 항목 | **`114/114 PASS`** |
| **S4** HUD·미니맵·모달·앱 배선·i18n·문서 | `v0.7.0` | `render/{ui_theme,hud}.py`, `app.py`, `ko.json`(`536`키), `test_s4_hud_modals_app_smoke.py`(`10`) | **`775/775 PASS`** |
| **Final (`F16`)** Phase 1~2 Tier 5 화이트박스 강화 | `v0.7.0` (`fb722ef`) | 21건 화이트박스 결함 전량 수정 + `test_settlement_tier5_hardening.py`(`25`) | **`800/800 PASS`** |
| **Turn 9~11 감사 보완 & `v0.7.1` 최종 승인** | `9aacac2` / `9854cf1` / `6cbc631` (`v0.7.1`) | `audit_report_9..11.md` **`PASS` (최종 승인)**: Turn 9 `12/12` + `IMP-F023` `Verified`, CI `52443606883` 4/4 `success`, ZIP 포렌식 승인 + `test_turn9_audit_regressions.py`(`11`) | **`811/811 PASS`** |
| **`v0.8.0` Phase 1** 내부 기반·채집·리쉬 AI | `v0.8.0` | `data/catalog/` 12모듈, `BlockId` 40 / `ATLAS_VERSION=4` (`8×8` `512×512`), 6작물·12낚시, 7슬롯 장비·54배낭·36상자·스키마 `v4`, `game/status.py` 9상태이상, 4스킬, 3단계 리쉬/`elite_camps`/`MAX_ACTIVE_MOBS=36` + `test_v080_phase1.py`(`11`) | **`822/822 PASS`** |
| **`v0.8.0` Phase 2** 5배 컨텐츠·15스킬·40몬스터/16보스 | `v0.8.0` | `ITEMS=380`, `RECIPES=285`(`8`제작대 DAG), `STRUCTURES=40`, `SKILLS=15`, `ENEMIES=40`/`MOB_PHYSICS=40`(중간 8·레어 5·메인 3), `SET_BONUSES=10`, `SELL_PRICES=374` Bellman-Ford `1.2800`, 40구조물/40몬스터 3D 렌더 + `test_v080_phase2.py`(`8`) | **`830/830 PASS`** |
| **`v0.8.0` Phase 3** Opt-in `.glb` 인프라·`128×128` 통일 | `v0.8.0` | `tools/import_glb.py`(`1,003,520→1,772` tris), `data/models/registry.json`(`{}`), `render/model_loader.py`, `build_character_texture_128()`, `voxel_frontier.spec` `data/models`, `--self-check models=0` + `test_glb_pipeline.py`(`4`) | **`834/834 PASS`** |
| **`v0.8.0` Phase 4** UI/HUD 개편·`app.py` 배선·문서 동기화 | `977ca97` (`v0.8.0`) | 7슬롯 장비창·세트/확장 스탯·54배낭 필터/정렬/병합·36보관함·8제작대 11탭/검색·상점 필터·4스킬바·`show_skills(K)`·상태이상 바·보스 티어/호위 바·미니맵 정예 핍, `ko.json` `1,260`키, 정상 프레임 `.text` 쓰기 `0`회 + `test_v080_phase4_hud.py`(`6`) | **`840/840 PASS`** |
| **Turn 12 종합 감사 보완** | `7bad685` / `8ee2183` (`v0.8.0`) | `audit_report_12.md`(`HOLD`, `eb219cd`): Critical 2(`DBG-F036`·`DBG-F037`) + Major 17(`IMP-F024`~`F026`, `DBG-F038`~`F049`, `SEC-F009`~`F010`) + Minor 11(`IMP-F027`~`F030`, `DBG-F050`~`F053`, `SEC-F011`~`F013`) + `XPF-F008` 전량 수정 (`RECIPES=298`, `ko.json=1,280`, `test_turn12_audit_regressions.py` `17`건 + `380/380` 도달성 `1`건 추가, CI `52595384383`/`52597132871` 3/3 `success`) | **`858/858 PASS`** |
| **Turn 13 독립 재감사 & `v0.8.0` 릴리스 승인** | `a588469` / `59f9ec0` (`v0.8.0`) | `audit_report_13.md` **`PASS`**: Turn 12 `31/31` + 보너스 `5`건 전량 `Verified`, `v0.8.0` 정식 릴리스 발행 (CI 런 `52652364200` 4/4 `success`, `VoxelFrontier-v0.8.0-windows-x64.zip` `72,118,330` B) | **`858/858 PASS`** |
| **Meta-Audit #1 & Meta Re-Audit #1 (`v0.8.1`)** | `7f0bba9` / `cea53ae` (`v0.8.1`) | `meta_audit_report_1.md` → `meta_audit_report_2.md`: `META-F001`~`META-F007`·`F009` 독립 `Verified` + 재감사 적발 `META-F011`(`app.py:1328` `is_in_safe_zone()` 및 안전지대 내부 회수 회귀 테스트) 수정 완료 → `v0.8.1` 패치 릴리스 발행 | **`868/868 PASS`** |
| **픽셀아트 아이콘 아틀라스 (`v0.9.0`)** | `090e447` (`v0.9.0`) | `tools/generate_icons.py` + `tools/icon_art/` (`32×32` `1024×512` `465` 고유 + `8` 별칭, `packaging/icon.ico`), `render/icon_loader.py` 보안/폴백 로더, `hud.py` 8개 화면 연동, `docs/design/pixel_icon_spec.md` + `test_icon_pipeline.py` | **`879/879 PASS`** |
| **UI/문구/물 셰이더/전투 연출 Phase A~C (`v0.9.0`)** | `v0.9.0` | `ko.json` `1,282`키(`벽정`/`창공`/`빙철`/`흑요`/`기력` `0`건, `controls_hint` `68자`), `12/12` 모달 딤+`play_root` 분리, `< 0.52` 폰트 `0`개소, `_CRAFT_PER_PAGE=8`, `ATLAS_VERSION=5` 보로노이 커스틱·GLSL 도메인 워핑, `15`스킬/`49`무기/`16`보스/`9`상태이상 3D VFX, `boss_slam`/`crit_hit`(`31` WAV), `docs/screenshots/*` 4장 최신화 + `test_ui_vfx_phase_abc.py`(`9`) | **`888/888 PASS`** |

## 4. 최신 검증 증거 (실측 명령 및 출력 요약)

### 4.0 `v0.9.0` 픽셀아트 아이콘 + UI/문구/물 셰이더/전투 연출 Phase A~C 통합 릴리스 검증 (`pyproject.toml` `0.9.0`)
- **테스트 스위트 (`57` 모듈, `888` 수집 항목)**: `090e447` 아이콘 파이프라인(`879/879 PASS`) 및 Phase A~C 통합(`test_ui_vfx_phase_abc.py` `9`건 포함) **`888/888 passed`** (독립 Victory Audit `VICTORY CONFIRMED`).
- **격리 `--self-check`**: `self-check OK: i18n=1282 wavs=31 atlas=76923 bytes models=0 frozen=False` (`saves/` 미생성).
- **Opt-in 레지스트리 및 보안 불변식**: `src/voxel_frontier/data/models/registry.json == {"schema_version": 1, "models": {}}`, 번들 `.glb` `0`건, `src/` `numpy` `0`건, `AST_SEC=0`, `AST_ISO=0`.
- **스크린샷**: `docs/screenshots/{01..04}.png` 4장 모두 최신 빌드 기준 재촬영 완료(배경 강가 톱니 없음, 2줄 제작대, `1 / 38` 페이지, `수정 검` 툴팁 육안 확인).

### 4.1 `v0.8.1` 플레이 가능성·프레임 안정성 패치 검증 (`docs/audit/meta_audit_report_1.md` → `meta_audit_report_2.md`, `META-F001`~`F009` + `META-F011`, `pyproject.toml` `0.8.1`)
1. **전체 테스트 스위트 (총 `868` 수집 항목, `55` 모듈: `v0.8.0` `858` + `test_meta_audit_1_regressions.py` `9` + `test_content_integrity.py` 실월드 도달성 `1`)**
   - `7f0bba9` CI 런 `53158068118` (`Headless Tests` `164612101654`): **`868 passed in 276.18s (0:04:36)`** (`0 failed, 0 skipped, 0 warnings`), `Offscreen Smoke` (`164613923188`, `ci-smoke-screenshot` `1,274,911 B`), `Build Windows Desktop App` (`164613923109`, `Windows exe self-check OK`, `72,184,479 B`) 3/3 `success`.
   - `META-F011` 수정 (`app.py:1328` `is_in_safe_zone()` + 안전지대 내부 `minecart` 회수 회귀 단언) 반영 후 전체 테스트 및 `v0.8.1` 태그 릴리스 CI(4/4) 재검증 완료.
2. **Meta Re-Audit #1 독립 실측 벤치마크 (`docs/audit/meta_audit_report_2.md`, `cea53ae`)**
   - **`META-F001` / `META-F002`**: `30/30` 시드 설산 경계 강변 낚시 `glacier_salmon`/`frost_cod` 포획, 3시드 신규 8종 광석 전량 `surf > 0`, `SNOW` `23.3%`, `verify_zero_arbitrage(0.0 & 1.0)` 아비트라지 `0`, 메셔 `bad_solid=0/bad_water=0`
   - **`META-F005` (`128×128` 캐릭터/NPC 텍스처)**: 텍스처당 **`58.65 → 2.99 ms`**(`19.6×`), `start_city` 5 NPC 클린 **`294.7 → 15.41 ms`**(`19.1×`), 30 NPC 캐시 `<= 8`건, `numpy` 미사용
   - **`META-F006` (`sim.step()` 부하)**: `24`몹+`256`캠프 **`6.54 → 3.47 ms/틱`**(`-46.9%`), `25`몹+`256`캠프 **`7.44 → 3.87 ms/틱`**(`-48.0%`, `< 4.0 ms/틱`), 정수 충돌 `4,032`좌표 `mismatches=0`
3. **정적 컴파일 · YAML · 빈 레지스트리 · 보안/격리 · 격리 `--self-check`**
   - `PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests packaging tools`, `git diff --check`, Ruby `YAML.safe_load_file` 2건, `DOC_LINKS_OK`: 전량 종료 코드 `0`
   - `src/voxel_frontier/data/models/registry.json == {"schema_version": 1, "models": {}}`, 번들 `.glb` `0`건, `AST_SEC=0`, `AST_ISO=0`, `src/` `numpy=0`
   - 격리 `VOXEL_FRONTIER_HOME` `--self-check`: `self-check OK: i18n=1280 wavs=29 atlas=77133 bytes models=0 frozen=False` (`saves/` 미생성)

### 4.2 `v0.8.0` 정식 릴리스 최종 승인 검증 (Turn 12 보완 `7bad685`/`8ee2183` · Turn 13 재감사 `PASS` `a588469`, 태그 `v0.8.0` `59f9ec0`, GitHub Actions 런 `52652364200` 4/4 `success`)
1. **전체 테스트 스위트 (총 `858` 수집 항목, `54` 모듈: 직전 `840` + `test_turn12_audit_regressions.py` `17` + `e2e/test_content_integrity.py` `380/380` 도달성 `1`)**
   - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -p no:cacheprovider -q` (로컬 4개 비중복 배치 전수 합계 `1,455.74s`: `556` in `344.02s` + `140` in `465.75s` + `92` in `380.92s` + `70` in `265.05s`, `--collect-only` = `858` / CI 단일 실행 `360.08s`): **`858 passed`** (`0 failed, 0 errors, 0 skipped, 0 warnings`)
   - 기존 계약 단언 약화 `0`건 (`285→298` 레시피, `282→295` 비보호, `1,260→1,280` `ko.json` 키, `STATUS_EFFECTS` 카탈로그 키·`380/380` 도달성, `DBG-F052` `GameMode.INVENTORY` 가드 정합화 포함)
2. **정적 컴파일 · YAML · AST 보안/격리 · Opt-in 빈 레지스트리 · 격리 `--self-check` · Turn 13 독립 적대 프로브**
   - `PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests packaging tools` 및 `git diff --check`: 종료 코드 `0`
   - Ruby `YAML.safe_load_file` (`.github/workflows/windows-release.yml`, `.gitlab-ci.yml`): `YAML OK`
   - `tests/e2e/test_contracts_and_security.py` (`14 passed`): `AST_SEC = 0`, `AST_ISO = 0`, `VERSION_TAGS = 0`, `src/` 내 `numpy` `0`건, `ko.json` `1,280`키(중복 `0`, 미사용 `0`, `n=3,4,5` 약어 충돌 `0`)
   - `src/voxel_frontier/data/models/registry.json == {"schema_version": 1, "models": {}}`, 번들 `.glb` `0`건
   - 격리 `VOXEL_FRONTIER_HOME` `--self-check`: `self-check OK: i18n=1280 wavs=29 atlas=77133 bytes models=0 frozen=False` (종료 코드 `0`, `saves/` 미생성)
   - Turn 13 독립 적대 프로브(`audit_report_13.md`, `a588469`): `hyb=1.0` 복제 `0`건 / `large_chest` 36칸 왕복·파괴 드랍 / `380/380` 도달성(`RECIPES=298`, DAG `0`사이클) / 특수 화살 `6/6` + 폭탄 `3/3` / 안전지대 `sz_fails=[]` / 치사 DoT 즉시 `DEAD` / 4블록 석벽 `grappling_hook` 차단 / 원거리 `8/8` 상태 전파 / 3페이즈·다중 보스·호위 재로드 / 49청크 `82,260`삼각형+약초 `8`종 `bad_winding=0` / 6작물 고유 씨앗 / `380/380` 가방·상점 필터 / 엄격 `__slots__` Panda3D `NodePath`/`Actor` / Fail-Closed `sha256`·`height` / 적대 `.glb` `7/7` 거부 + 유효 리깅 `.glb` 왕복 / 웜 미니맵 `4.25 ms` / `hud.py` 퍼징 `0`오류 — 전량 **PASS (`31/31 + 5` `Verified`)**
3. **오프스크린 Xvfb 12프레임 실엔진 스모크**
   - `xvfb-run -a -s "-screen 0 1280x720x24" env PYTHONPATH=src LIBGL_ALWAYS_SOFTWARE=1 VOXEL_FRONTIER_HOME=/tmp/vf_t12_smoke python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --no-save --screenshot /tmp/vf_t12_smoke.png`
   - 결과: 종료 코드 `0`, **`1,274,034` bytes** PNG, 4방향 제로-롤 카메라 불변식 통과, `saves/` 미생성
4. **GitHub Actions CI 실측 (`main` 커밋 `7bad685`/`8ee2183`, 런 ID `52595384383` & `52597132871` — 활성 3/3 `success`; 이어서 `v0.8.0` 태그 릴리스 워크플로 4/4 실행)**
   - `Headless Tests (Linux)` (`162747259210`, `6m15s`): **`858 passed in 360.08s (0:06:00)`** (`0 failed, 0 errors, 0 skipped, 0 warnings`)
   - `Offscreen Smoke (Linux)` (`162751150619`, `32s`): `스모크 실제 Ursina 카메라 불변식 통과 (4방향 제로-롤, clip_near=-80.0, clip_far=220.0, WASD 일치)`, `ci_smoke.png` (`18177076137`, **`1,274,317` bytes**)
   - `Build Windows Desktop App (.exe zip)` (`162751150716`, `1m32s`): Windows 번들 `--self-check` `self-check OK: i18n=1280 wavs=29 atlas=75499 bytes models=0 frozen=True` (`120` bytes log), 포터블 ZIP `sha256sum OK`, 금지 파일 `0`건, `PYZ.pyz` **`57/57` 모듈** 검증 완료

### 4.3 `v0.8.0` Phases 1~4 초기 게이트 실측 검증 (커밋 `977ca97`, GitHub Actions 런 `52538992254`)
1. **전체 테스트 스위트 (총 `840` 수집 항목, `53` 모듈: `v0.7.1` `811` + `v0.8.0` 신규 `29` — `test_v080_phase1` `11`, `test_v080_phase2` `8`, `test_glb_pipeline` `4`, `test_v080_phase4_hud` `6`)**
   - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -p no:cacheprovider -q` (로컬 5-샤드 전수 합계 `1,708.35s` / CI 단일 실행 `228.86s`): **`840 passed`** (`0 failed, 0 errors, 0 skipped, 0 warnings`)
     - `tests/e2e`: `352 passed` (`220.39s`) — `test_contracts_and_security.py` (`14/14`), `test_content_integrity.py` (`8/8`) 포함
     - `tests/test_[a-g]*.py`: `169 passed` (`413.06s`) — `test_glb_pipeline.py` (`4/4`) 포함
     - `tests/test_[h-m]*.py`: `122 passed` (`292.57s`)
     - `tests/test_[n-s]*.py`: `111 passed` (`474.05s`)
     - `tests/test_[t-z]*.py`: `86 passed` (`308.28s`) — `test_v080_phase1.py` (`11/11`), `test_v080_phase2.py` (`8/8`), `test_v080_phase4_hud.py` (`6/6`) 포함
2. **정적 컴파일 · YAML · AST 보안/격리 · Opt-in 빈 레지스트리 · 격리 `--self-check`**
   - `PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests packaging tools`: 종료 코드 `0`
   - Ruby `YAML.safe_load_file` (`.github/workflows/windows-release.yml`, `.gitlab-ci.yml`): `YAML OK`
   - `AST_SEC = 0`, `AST_ISO = 0`, `VERSION_TAGS = 0`, `src/` 내 `numpy` `0`건, `ko.json` `1,260`키(중복 `0`, 미사용 `0`, `n=3,4,5` 한국어 약어 충돌 `0`)
   - `src/voxel_frontier/data/models/registry.json == {"schema_version": 1, "models": {}}`, 번들 `.glb` `0`건
   - 격리 `VOXEL_FRONTIER_HOME` `--self-check`: `self-check OK: i18n=1260 wavs=29 atlas=77133 bytes models=0 frozen=False` (종료 코드 `0`, `saves/` 미생성)
3. **오프스크린 Xvfb 12프레임 실엔진 스모크**
   - `xvfb-run -a -s "-screen 0 1280x720x24" env PYTHONPATH=src LIBGL_ALWAYS_SOFTWARE=1 VOXEL_FRONTIER_HOME=/tmp/vf_p4_smoke python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --no-save --screenshot /tmp/vf_p4_smoke.png`
   - 결과: 종료 코드 `0`, **`1,273,028` bytes** PNG, 4방향 제로-롤 카메라 불변식 통과, `saves/` 미생성
4. **GitHub Actions CI 실측 (`main` 커밋 `977ca97`, 런 ID `52538992254` — 활성 3/3 `success`, 비태그 푸시 `Publish GitHub Release` `162555413858` skipped)**
   - `Headless Tests (Linux)` (`162551579904`, `4m14s`): **`840 passed in 228.86s (0:03:48)`** (`0 failed, 0 errors, 0 warnings`)
   - `Offscreen Smoke (Linux)` (`162554456184`, `34s`): `스모크 실제 Ursina 카메라 불변식 통과 (4방향 제로-롤, clip_near=-80.0, clip_far=220.0, WASD 일치)`, `ci-smoke-screenshot` (`18153415279`, **`1,273,404` bytes**)
   - `Build Windows Desktop App (.exe zip)` (`162554456244`, `1m29s`): Windows 번들 `--self-check` `self-check OK: i18n=1260 wavs=29 atlas=75499 bytes models=0 frozen=True`, 포터블 ZIP `VoxelFrontier-v0.7.1-windows-x64.zip` = **`72,080,446` bytes** (`68.74 MiB`) + `.sha256` (`104` bytes)

### 4.4 `v0.7.1` 패치 릴리스 최종 승인 검증 (Turn 9~11 `PASS`, 커밋 `9aacac2` / `9854cf1` / `6cbc631`, 태그 `v0.7.1`)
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

### 4.5 `v0.7.0` 거점·도로·다리·포탈·상점·안전지대 업그레이드 실측 검증 (`fb722ef`, 태그 `v0.7.0`, CI 런 `52063236755`)
1. **전체 테스트 스위트 (총 `800` 수집 항목, `48` 모듈: 기존 `595` + S1 `37` + S2 `9` + S3 `10` + S4 `10` + Settlement E2E `114` + Tier 5 강화 `25`)**
   - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -p no:cacheprovider -v`: **`800/800 PASS`** (`0 failed, 0 errors, 0 skipped, 0 warnings`)
2. **바이트코드 컴파일 · `--self-check` · `git diff --check`**
   - `PYTHONDONTWRITEBYTECODE=1 python3 -m compileall -q src tests packaging`: 종료 코드 `0`
   - 격리 `VOXEL_FRONTIER_HOME` `--self-check`: `self-check OK: i18n=536 wavs=29 atlas=25110 bytes frozen=False` (`saves/` 미생성)
   - `git diff --check`: 종료 코드 `0`
3. **오프스크린 Xvfb 12프레임 실엔진 스모크 & 실엔진 Ursina 8.3 모달/한글 스샷 검증**
   - `xvfb-run -a python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --no-save --screenshot <tmp>/smoke.png`: 종료 코드 `0`, `1280×720` RGBA PNG 비어 있지 않음, `STDERR=0B`, `saves/` 미생성
   - 실엔진 Ursina 8.3.0 프로브(`show_inventory` `I` 키 + `show_shop`/`show_portal`/`show_inn` + 한글 `--screenshot` 경로): 전량 종료 코드 `0`

### 4.6 `v0.7.0` 포함 Turn 8 전 기능 실실행 감사 보완 실측 검증 (`15692f2`)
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

### 4.7 `v0.7.0` 포함 Turn 7 Windows 10 집중 감사 보완 실측 검증 (`a63fcf1` / `84ed3c2` — Turn 8 `7/7 Verified`)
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

### 4.8 `v0.6.0` (그래픽·물리 업그레이드 + Turn 4~6 감사 `PASS`) 실측 이력
1. **전체 테스트 스위트 (총 `580` 수집 항목, `37` 모듈)**
   - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider`: **`580 passed in 369.43s (0:06:09)`** (`0 failed, 0 errors, 0 skipped, 0 warnings`)
2. **GitHub Actions CI 실측 (커밋 `9a311c8`, 런 ID `51787438900` / 릴리스 태그 `v0.6.0`, 커밋 `85d30a3`, 런 ID `51795618242`)**
   - `Headless Tests (Linux)`: `success` (`580 passed in 193.16s`, 경고 `0`건)
   - `Offscreen Smoke (Linux)`: `success` (`ci-smoke-screenshot` 업로드)
   - `Build Windows Desktop App (.exe zip)`: `success` (`self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True`)

### 4.9 `v0.5.0` GitHub Actions CI 실측 이력 (태그 `v0.5.0`, 커밋 `76e338d`, 런 ID `51718255962`)
- `Headless Tests (Linux)`: `success` (`331 passed`)
- `Offscreen Smoke (Linux)`: `success` (`ci-smoke-screenshot` 업로드)
- `Build Windows Desktop App (.exe zip)`: `success`
  - `Self-check frozen Windows executable`: `self-check OK: i18n=401 wavs=29 atlas=8221 bytes frozen=True` (종료 코드 `0`, 오류/트레이스백/`saves/` 부재)
  - 릴리스 에셋: `VoxelFrontier-v0.5.0-windows-x64.zip` + `.sha256`, 최상위 단일 폴더 `VoxelFrontier/`, Node.js 20 deprecated 경고 `0`건

## 5. 미검증 항목 및 잔여 리스크 (정직한 공개)
- **실기기 Windows GPU / OpenAL / `malgun.ttf` / 구형 OpenGL 드라이버**: 원격 Linux VM에는 물리 GPU·오디오 장치·Windows 환경이 없어 소프트웨어 OpenGL(`llvmpipe`, GLSL 130) + `NullAudioManager` + `NotoSansCJK-Regular.ttc`로만 검증됨. GLSL 130 미지원 GPU에서는 `shaders.py` 고정 파이프라인 폴백으로 동작하나 실기기 시각 체감 검증이 필요.
- **GitLab 실제 러너 미실행**: 원격 저장소는 GitHub(`origin`)이며 `.gitlab-ci.yml`은 구문·계약 테스트로만 검증됨.
- **영속성 및 보안 잔여 한계 (`SECURITY.md` §5)**: 3파일 순차 `os.replace()` OS 창, `O_NOFOLLOW`/하드링크 검사 미적용, 비보스 일반 습격자 `WorldSnapshot` `v4` 미저장(활성 보스 최대 `8`체·호위 부하 최대 `24`체 및 `elite_camps`는 `v4` 보존), `world/generator.py` 직접 초대형 좌표 호출(세이브 상한 외부), `packaging/icon.ico` 미포함.
