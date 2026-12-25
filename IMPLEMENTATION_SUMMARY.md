# 복셀 프론티어 (Voxel Frontier) — 구현 요약 (`IMPLEMENTATION_SUMMARY.md`)

> 문서 버전: `0.6.0` (`[Unreleased]` Turn 7·8 감사 보완 반영) | 최신 동기화: `2026-12-25` | 기준 문서: `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `docs/audit/audit_report_1.md`~`audit_report_8.md`, `SECURITY.md`

## 1. 전체 런타임 흐름
1. `python3 -m voxel_frontier` (또는 설치형 `voxel-frontier`, Windows 번들 `VoxelFrontier/VoxelFrontier.exe` → `packaging/pyinstaller_entry.py`) → `voxel_frontier.app.main()` 실행
2. Windows 번들은 `voxel_frontier.app`/`ursina`/`panda3d` import **이전**에 `sys.frozen` stdio 보정(`os.devnull`)과 심볼릭 링크 거부 회전 로그(`RotatingFileHandler`, `2 MB × 3`, `<runtime_root>/logs/voxel_frontier.log`)를 구성하며, `app.main()`도 `core/config.py:resolve_runtime_root()` 해석 후 동일한 로깅 경계를 적용하고 `os.devnull` 대상 중복 `StreamHandler`를 부착하지 않는다.
3. `--self-check` 플래그 시 창 생성 없이 번들 import·`load_i18n("ko")`(`430`키)·아틀라스/오디오 생성·`SimulationEngine` 1틱·실행 전 부재했던 `saves/`가 새로 생성되지 않았음을 검증해 `self-check OK` 로그를 남기고 종료 코드 `0` 반환(실패 시 대화상자 없이 `1`). `--no-save` 플래그(또는 `main()`/`VoxelFrontierApp.__init__()` 공통 `smoke_frames > 0` 기본값) 시 `SaveStore` 미초기화(`saves/` 미생성)
4. `.cache/voxel_atlas.png`(`ATLAS_VERSION=3`, `32×32×2` = `256×256` RGBA PNG, `25,110` bytes, 메타·CRC·심링크 차단 검증) 및 `.cache/audio/*.wav`(`SYNTH_VERSION=3`, `29` WAV: 멀티바 음악 BGM `6` + SFX `23`, 인프로세스 WAV 캐시·심링크 차단 검증) 자동 생성/복구; 접지 그림자·화면 비네트는 순수 PIL 인메모리 생성
5. Ursina 8.3.0 / Panda3D 1.10.16 창(`1280×720`, `window.fps_counter.enabled = False`) 초기화, 직교 카메라(`fov=22`, `clip_plane_near=-80.0`, `clip_plane_far=220.0`, 제로-롤 명시 회전 `rotation=(35.2644°, cam_yaw, 0.0)`, 스프링 추종·룩어헤드·부드러운 FOV 보간·평행이동 전용 트라우마 제곱 쉐이크) 설정, 선형 안개 `(56.0, 118.0)`·2차 감쇠 점광원 `(1.0, 0.08, 0.028)`·인라인 GLSL 130 지형/수면 셰이더(구형 GPU/스텁 자동 폴백) 초기화, 한글 폰트(`NotoSansCJK-Regular.ttc` 등) 적용, `HudController` 확장 콜백 `7`종(`on_graphics_quality` 포함) 연결
6. `TITLE` ↔ `WORLD_SELECT`(페이지네이션 `>5`, `Esc`/`Enter`) → `PLAYING` 진입(`_victory_shown` 보스 클리어 초기화, 카메라·FX 상태 초기화, 카메라 스냅, `initial_burst=True`, 동적 앰비언트 시작)
7. 매 프레임 `_update_camera(dt)` 선행 → 직교 마우스 수평면(`y = p.y + 0.9`) 전투 조준 + 로드 전용 블록 피킹(`compute_ortho_ray_origin`, `raycast_voxel`) → 시각 `self.cam_yaw` 전달 → `F` 입력 시 `step()` 직전 예비 시설 탭(`pending_station_tab`) 확보(`X` 키 입력 시 `reclaim_nearest_vehicle()`로 반경 `6.0` 탈것 회수) 후 `SimulationEngine.step(dt, InputState)` 실행 → `consume_physics_cues()` 드레인(틱당 상한 `64`) → `entity_renderer.handle_events()` / `entity_renderer.handle_physics_cues(cues, world=sim.world)` & `app._dispatch_events()`(`34`종 `EventKind` 전수 처리, 거리 감쇠 오디오, 방향성 트라우마 쉐이크, 원거리 억제) & `app._handle_physics_cues()`(착지 딥·기존 `29` WAV 감쇠 재사용) → `step()` 이후 `_station_tab_from_events(events)` 우선 적용 → 동적 앰비언트 전환(`active_ambient_track()`, 볼륨 dirty-check) → `world_renderer.cam_yaw`/`hud.cam_yaw` 전파 및 `world_renderer.sync(sim)` / `entity_renderer.sync(sim, dt, tb, pb)` / `hud.update_hud(sim, dt)`(전수 dirty-check, 방사형 비네트, 미니맵 시야 화살표, 탈것 `[X] 회수` 힌트 포함) → `not no_save` 시 `60s` 자동 저장
8. `return_to_title()` 시 저장 시도(실패 사유는 로그만 기록, 토스트는 원문 비노출 안내), `stop_ambient()`, 입력/카메라/FX/승리 플래그 초기화, `clear_transient_state()`(비네트·미니맵 캐시 초기화 포함, 그래픽 품질 설정 유지) 선행 호출

## 2. `src/voxel_frontier/` 아키텍처 및 실측 LOC (`42` `.py` 파일 / `ko.json` 포함 `43`, `24,010` LOC)

| 패키지 | 파일 수 | 패키지 LOC | 주요 모듈 및 책임 (`파일: LOC`) |
|---|---:|---:|---|
| `(root)` | 3 | 1,954 | `__init__.py` (`3`), `__main__.py` (`6`), `app.py` (`1,945`: Ursina 루프, 34 `EventKind`, 제로-롤 2.5D 카메라·`clip_plane_near/far`·수평면 조준·시각 `cam_yaw`·실엔진 스모크 단언, `X` 탈것 회수, `PhysicsCue` 브리지, 품질 연동, `--no-save`/`--self-check`, 회전·심링크 차단 로깅, Win32 `MessageBoxW`) |
| `audio` | 2 | 1,057 | `__init__.py` (`1`), `synth.py` (`1,056`: `SYNTH_VERSION=3`, 멀티바 음악 BGM 6종 + SFX 23종 = `29` WAV, 인프로세스 결정론적 WAV 캐시, 심볼릭 링크 거부) |
| `core` | 5 | 609 | `__init__.py` (`1`), `config.py` (`47`), `events.py` (`64`: `EventKind` 34종), `math_utils.py` (`169`: 정수 `divmod`·`normalize_2d` 유한 방어 포함), `types.py` (`328`: `CURRENT_SCHEMA_VERSION=3`, `MAX_DAY_NUMBER=1_000_000`, `PhysicsCue`, `SurfaceMaterial`) |
| `data` | 2 | 735 | `__init__.py` (`1`), `catalog.py` (`734`: 21 블록/20 구조물/79 아이템/57 레시피/8 적/3 스킬/4 바이옴/8 마일스톤/`UPGRADE_COSTS`/`SURFACE_MATERIALS`/`MOB_PHYSICS`, `_LANG_RE` `\A...\Z`) + `i18n/ko.json` (`430`키) |
| `game` | 15 | 7,212 | `__init__.py` (`1`), `bosses.py` (`1,572`: 습격 지상 재시도·보스 AoE/2페이즈 수직 `Y` 제한·보스 AABB 안전 소환·언로드 휴면), `combat.py` (`123`), `crafting.py` (`169`: 원자적 슬롯 스냅샷 롤백), `day_night.py` (`181`), `defense.py` (`298`), `entities.py` (`368`: `SEC-F007` 작물/탈것/묘비 검증·작물 수분 캐시), `inventory.py` (`313`: `bool`/비양수 수량 거부), `landmarks.py` (`222`: 횃불 `40/40`·상자 `180/180` HP 불변식), `lifestyle.py` (`580`: 실거리 낚시·`edit_version` 수분 캐시·HP 안전 클램프), `milestones.py` (`91`), `persistence.py` (`656`: 고아 `chests` 정리), `save_store.py` (`354`: `saves_root` 심볼릭 링크 거부 포함), `simulation.py` (`1,482`: `weapon_axe` 근접 우선·모닥불 미활성 배치·즉시 캐시 무효화·`PhysicsCue` 큐·헬퍼 14종), `transport.py` (`802`: 나룻배/수레 고체 여유 검사·텔레포트 청크/유적 선로드·탈것 회수) |
| `render` | 10 | 10,295 | `__init__.py` (`1`), `atlas.py` (`839`: `ATLAS_VERSION=3` `32×32×2` + 순수 PIL 그림자/비네트 + 심볼릭 링크 거부), `audio_player.py` (`224`: 60Hz `setVolume()` dirty-check 포함), `entity_renderer.py` (`1,998`: 다관절 모델/장비 dirty-check/정지 그림자 캐시/플로팅 텍스트 풀링/`knock_dir` 방향성 스파크), `hud.py` (`2,479`: 24~26개 위젯 dirty-check/유휴 `_hurt_flash` 비활성/4블록 양자화 미니맵+`cam_yaw` 시야 화살표/방사형 비네트/Pause 품질 토글), `mesh_builders.py` (`841`), `shaders.py` (`779`: GLSL 130 + `panda3d.core` 벡터 클래스 캐시 + `pow(..., 1e-5)`), `ui_theme.py` (`128`: `MINIMAP_ARROW_RGBA`·비네트 RGB 토큰), `vfx.py` (`1,414`: 엔티티 풀링·바운스 3D 파편·슬래시·충격파·예고 링·현수선 낚싯줄), `world_renderer.py` (`1,592`: `double_sided=False` 청크·`cam_yaw` 기준 구름/하늘·정적 구조물 `flatten_strong`·선형 안개·2차 감쇠 점광원·셰이더·입자) |
| `world` | 5 | 2,148 | `__init__.py` (`1`), `chunk.py` (`408`: `Chunk` `biomes`/`surfaces` 캐시·`edit_version`·`max_new_chunks` 버짓·`floor` 정렬·`get_cached_column`·델타 정제), `generator.py` (`266`: 공유 산악 노이즈·`generate_chunk_data`), `mesher.py` (`851`: Panda3D 전면 와인딩·컬링 후 미세 변주·6면 매립 스킵·경량 식생 `-84%`), `physics.py` (`622`: 로드 전용 `raycast_voxel` + `extra_targets_2`, `CollisionResult`, `compute_submersion`, `sample_water_wave`) |
| **합계** | **42** | **24,010** | *(`v0.6.0` `85d30a3`: `42` `.py`, `22,540` LOC / `v0.5.0` `76e338d`: `39` `.py`, `12,730` LOC / `v0.4.0` `c799600`: `32` `.py`, `7,062` LOC)* |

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
| **Turn 8 전 기능 실실행 감사 보완** | `15692f2` (`[Unreleased]`) | `audit_report_8.md`(`HOLD`, `9423bee`): `IMP-F017`(도끼 근접 우선), `DBG-F023`(제단 철거 즉시 캐시 무효화), `DBG-F024`(낚시 실거리 통일), `DBG-F025`(야간 습격 지상 재시도·0마리 방지), `IMP-F018`(모닥불 미활성 배치), `DBG-F026`(유적 HP·텔레포트 선로드), `DBG-F027`(탈것 고체 여유), `DBG-F028`(제작 원자적 롤백·보스 AoE 수직 Y 제한), `SEC-F007`(역직렬화/고아 상자/`bool` 수량 차단), `IMP-F019`(문서 정합화) + `test_turn8_audit_regressions.py`(`9`) | **`595/595 PASS`** |

## 4. 최신 검증 증거 (실측 명령 및 출력 요약)

### 4.1 `[Unreleased]` Turn 8 전 기능 실실행 감사 보완 실측 검증 (`15692f2`)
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

### 4.2 `[Unreleased]` Turn 7 Windows 10 집중 감사 보완 실측 검증 (`a63fcf1` / `84ed3c2` — Turn 8 `7/7 Verified`)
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

### 4.3 `v0.6.0` (그래픽·물리 업그레이드 + Turn 4~6 감사 `PASS`) 실측 이력
1. **전체 테스트 스위트 (총 `580` 수집 항목, `37` 모듈)**
   - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider`: **`580 passed in 369.43s (0:06:09)`** (`0 failed, 0 errors, 0 skipped, 0 warnings`)
2. **GitHub Actions CI 실측 (커밋 `9a311c8`, 런 ID `51787438900` / 릴리스 태그 `v0.6.0`, 커밋 `85d30a3`, 런 ID `51795618242`)**
   - `Headless Tests (Linux)`: `success` (`580 passed in 193.16s`, 경고 `0`건)
   - `Offscreen Smoke (Linux)`: `success` (`ci-smoke-screenshot` 업로드)
   - `Build Windows Desktop App (.exe zip)`: `success` (`self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True`)

### 4.4 `v0.5.0` GitHub Actions CI 실측 이력 (태그 `v0.5.0`, 커밋 `76e338d`, 런 ID `51718255962`)
- `Headless Tests (Linux)`: `success` (`331 passed`)
- `Offscreen Smoke (Linux)`: `success` (`ci-smoke-screenshot` 업로드)
- `Build Windows Desktop App (.exe zip)`: `success`
  - `Self-check frozen Windows executable`: `self-check OK: i18n=401 wavs=29 atlas=8221 bytes frozen=True` (종료 코드 `0`, 오류/트레이스백/`saves/` 부재)
  - 릴리스 에셋: `VoxelFrontier-v0.5.0-windows-x64.zip` + `.sha256`, 최상위 단일 폴더 `VoxelFrontier/`, Node.js 20 deprecated 경고 `0`건

## 5. 미검증 항목 및 잔여 리스크 (정직한 공개)
- **실기기 Windows GPU / OpenAL / `malgun.ttf` / 구형 OpenGL 드라이버**: 원격 Linux VM에는 물리 GPU·오디오 장치·Windows 환경이 없어 소프트웨어 OpenGL(`llvmpipe`, GLSL 130) + `NullAudioManager` + `NotoSansCJK-Regular.ttc`로만 검증됨. GLSL 130 미지원 GPU에서는 `shaders.py` 고정 파이프라인 폴백으로 동작하나 실기기 시각 체감 검증이 필요.
- **GitLab 실제 러너 미실행**: 원격 저장소는 GitHub(`origin`)이며 `.gitlab-ci.yml`은 구문·계약 테스트로만 검증됨.
- **영속성 및 보안 잔여 한계 (`SECURITY.md` §5)**: 3파일 순차 `os.replace()` OS 창, `O_NOFOLLOW`/하드링크 검사 미적용, 비보스 일반 습격자 `WorldSnapshot` v3 미저장, `world/generator.py` 직접 초대형 좌표 호출(세이브 상한 외부), `packaging/icon.ico` 미포함.
