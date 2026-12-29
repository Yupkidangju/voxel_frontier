# D3D Audit Report — Voxel Frontier (`v0.7.0` → `v0.7.1` 후보, Turn 10 재감사)

- **감사 기준 문서:** `GHack/AI_AUDIT_DOC_STANDARD.md` (§3, §6–§12, §16 Re-audit Rules), `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_CODING_STANDARD.md`, `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `7368783`, branch `main`, 범위 `a4db2ce..7368783`, `22 files changed, +1,219 / -129`)
- **이전 감사 리포트:** `docs/audit/audit_report_9.md` (commit `a4db2ce`, Turn 9 판정: `HOLD` — `Major` 5건 `IMP-F020`, `DBG-F029`~`F032` + `Cross-Pass` `XPF-F007` + `Minor` 5건 `IMP-F021`, `IMP-F022`, `DBG-F033`~`F035` + `Info` `SEC-F008`)
- **감사 일시:** `2026-12-29`
- **감사 차수:** Turn `10` (`docs/audit/audit_report_10.md`, Turn 9 `Re-audit #1`)
- **최종 판정:** **`PASS`** *(Turn 9 지적 사항 **12/12 전량 `Verified`** — `Major` 5건 + `Cross-Pass` 1건 + `Minor` 5건 + `Info` `SEC-F008` 1건 및 보너스 `lifestyle.py` 화로 수직 경계 `Info`까지 모두 해소, 신규 `Critical`/`Major`/`Minor`/회귀 `0`건, GitHub Actions CI Runs `52433738492` & `52434616380` 전 Job `success` · `811 passed, 0 warnings` · Windows `VoxelFrontier.exe --self-check OK`, AST 보안·엔진 격리 `0`건 위반, 미공개 7개 시드 포함 20-시드 스트레스 스윕 `bad_spurs=0` / `bad_cliffs=0` / `bad_inns=0` / `unprotected_signs=0` 및 웜 청크/메셔 무회귀 확인; 비차단 `Info` 1건(`spec.md` §8 트리 주석 4줄 잔여 동기화)만 기록)*

> **Turn 10 재감사 핵심 요약:**
> 1. **Turn 9 지적 사항 12/12 전량 `Verified` (신규 `Critical`/`Major`/`Minor` 및 회귀 `0`건):**
>    - **Major 5건 + Cross-Pass 1건 (`IMP-F020`, `DBG-F029`~`F032`, `XPF-F007`):** 새벽 직전 안전지대 이탈 습격 보상 우회(`tod=0.8998` 및 야간 중 안전지대 출입 포함) 원천 차단, 포탈 이동 후 언로드 청크 포탑·함정·투사체 `reloads=0` / 보스 HP 무변동 / X-ray LOS 제거, 사망 틱 자동저장 차단 및 `0 HP` 복원 `GameMode.DEAD` + `teleport_to_waypoint`/`portal`/`shop` `hp > 0` 가드 통일, `spur:start_city:spawn` 20/20 시드 건조 접지(`seed=42, 2, 77` 물리 보행 수면 추락 `0`건), 2D 4-인접 1-Lipschitz(`|dy| <= 1`) 버킷 큐 평활화로 **20/20 시드(거점 외곽 및 경계 포함) 도로/교량 절벽 `0`건**(`Turn 9: 19/20 시드 실패 → Turn 10: 0/20`).
>    - **Minor 5건 + Info 2건 (`IMP-F021`, `IMP-F022`, `DBG-F033`~`F035`, `SEC-F008`, 지하 화로 `Y` 경계):** 여관 본채 축소·4방위 3폭 헤드룸 개방(미공개 5시드 포함 `0`건 차단) + `start_city:signpost_approach` 20/20 시드 보호, `BUILD_GUIDE.md` `v0.6.0` `0`건 + `hud.py` `show_storage`/`show_waypoint` `_click_kw()` 통일, NPC 로드 청크 가드 및 `_cached_ground_y` 미로드 캐싱 차단(`loaded_shadow=True`), 미니맵 베이스 재구축 **`11.11 ms → 4.40 ms` (`-60.4%`)** · 콜드 `build_settlement_plan()` `seed=4242` `737.8 → 656.4 ms` / `seed=42` `601.2 → 484.8 ms`(`-19.4%`), 비-`PLAYING`/오버레이 `select_hotbar()` 차단 및 `MAX_GOLD - 1` 판매 거부(`10/10` 아이템 보존), `world/chunk.py` 변조 델타 보호 블록 덮어쓰기 차단(`COBBLESTONE` 유지) 및 `lifestyle.py` 화로 수직 `|dy| <= 4.0` 가드 확인.
> 2. **로컬·CI·성능·보안 결정론적 검증 전량 통과:**
>    - `tests/test_turn9_audit_regressions.py`: **`11 passed in 52.96s` (`0 warnings`)**; 로컬 전체 `pytest`: **`808 passed, 3 failed`**(`0 warnings`, 실패 3건은 본 Linux 감사 VM의 `panda3d` 미설치 전용).
>    - **GitHub Actions CI Runs `52433738492` (`9aacac2`) & `52434616380` (`7368783`) 전 Job `success`:** `Headless Tests` **`811 passed, 0 failed, 0 warnings`**, `Offscreen Smoke` 실엔진 Ursina 4방향 제로-롤 불변식 + `ci_smoke.png` 통과, `Build Windows Desktop App` `VoxelFrontier.exe` (`13,032,972 B`) `--self-check OK: i18n=536 wavs=29 atlas=24729 bytes frozen=True` (`110 B log`, Node 20 경고 `0`건).
>    - 웜 청크 생성 `43.62 ms/chunk` · 메싱 `29.76 ms/chunk` (`seed=4242` 49청크, Turn 9 대비 회귀 `0`), AST 보안·엔진 격리 **`0`건 위반**.
> 3. **비차단 `Info` 1건:** `spec.md` §8 디렉터리 트리 주석 4줄(`L129, 134, 188, 221`)이 `spec.md` 상단(`L16, 35`)의 최신 수치(`31,856 LOC`, `49 모듈 811 항목`)로 미동기화 — `v0.7.1` 태그 전 정리 권장(게이트 비차단).

---

## 1. Audit Scope

### 1.1 Turn 10 재감사 대상 (`a4db2ce..7368783`)
- **프로젝트 경로:** `/home/antigravity/Yupkidangju/voxel_frontier` (`main` @ `7368783`, `22 files changed, +1,219 / -129`)
- **대상 커밋 (2건 — Turn 9 지적 수정 및 CI 실증 기록 외 비감사 기능 추가 `0`건):**
  - `9aacac2`: `Fix Turn 9 audit findings (raid freeride, unloaded defenses, 0-HP restore, spawn bridge, 2D road smoothing)` (`22 files changed`)
  - `7368783`: `Record Turn 9 GitHub Actions CI verification (run 52433738492)` (`4 files changed` 문서 CI 기록 갱신)
- **감사 범위:**
  1. Turn 9 `Major` 5건(`IMP-F020`, `DBG-F029`, `DBG-F030`, `DBG-F031`, `DBG-F032`), `Cross-Pass` 1건(`XPF-F007`), `Minor` 5건(`IMP-F021`, `IMP-F022`, `DBG-F033`, `DBG-F034`, `DBG-F035`), `Info` `SEC-F008` 및 보너스 `lifestyle.py` 화로 수직 경계 전수 코드 diff 검토 + 독립 라이브 재현 검증 (`Re-audit #1`)
  2. 코더 회귀 테스트(`tests/test_turn9_audit_regressions.py` 11건)의 단언 강도 감사 및 회귀 테스트에 포함되지 않은 **7개 미공개 시드(`256, 512, 999, 1234, 2026, 4096, 8888`)** 포함 20-시드 독립 스트레스 스윕
  3. 웜 청크 생성·메싱 성능 무회귀, AST 보안·엔진 격리, CI YAML, 7개 수정 문서 정합성, GitHub Actions CI Runs `52433738492` & `52434616380` 실증 교차 검증

### 1.2 감사 중 실행한 명령 및 결정론적 검증 결과
| 검증 항목 | 실행 명령 / 대상 | 실측 결과 |
|---|---|---|
| 구문 컴파일 | `PYTHONPYCACHEPREFIX=/tmp/vf_t10_pyc python3 -m compileall -q src tests packaging` | **PASS** (exit `0`, 임시 캐시 삭제 완료) |
| CI YAML 검증 | `ruby -ryaml` (`.github/workflows/windows-release.yml`, `.gitlab-ci.yml`) | **PASS** (양 파일 구문 정상) |
| Turn 9 회귀 스위트 | `PYTHONPATH="src:${PIL_DIR}" pytest -o cache_dir=/tmp/vf_t10_reg -q tests/test_turn9_audit_regressions.py` | **`11 passed in 52.96s`** (`0 failed, 0 warnings`) |
| 로컬 전체 테스트 | `PYTHONPATH="src:${PIL_DIR}" pytest -o cache_dir=/tmp/vf_t10_pytest -q --tb=short` | **`808 passed, 3 failed`** (`811` 수집, **`0 warnings`**, `418.65s`) — 실패 3건(`test_gfx_phys_tier4.py:470`, `test_g5_camera_hud_smoke.py:1210`, `test_settlement_tier5_hardening.py:1192`)은 본 Linux 감사 VM의 `panda3d` 미설치 전용 |
| GitHub Actions CI 실증 | `gh run view 52433738492` (`9aacac2`) & `gh run view 52434616380` (`7368783`) | **양 Run 전 Job `completed / success`**: `Headless Tests` **`811 passed, 0 failed, 0 warnings`** (`226.15s` / `284.37s`); `Offscreen Smoke` 실엔진 Ursina 4방향 제로-롤 불변식 + `ci_smoke.png` PASS; `Build Windows Desktop App` `VoxelFrontier.exe` (`13,032,972 B`) `--self-check OK: i18n=536 wavs=29 atlas=24729 bytes frozen=True` (`110 B log`, Node 20 경고 `0`건) |
| 20-시드 독립 스트레스 스윕 | `4242, 1, 2, 3, 7, 13, 17, 42, 77, 100, 101, 256, 512, 777, 999, 1234, 2026, 4096, 8888, 9999` | **`bad_spurs=[]`, `bad_cliffs_outside=[]`, `bad_cliffs_all=[]`, `bad_inns_unseen=[]`, `unprotected_signs=[]`** (20/20 전량 0결함) |
| 성능 무회귀 및 최적화 벤치마크 | `seed=42` 미니맵 20회, 20-시드 콜드 `build_settlement_plan`, `seed=4242` 49청크 웜 생성·메싱 | 미니맵 베이스 재구축: **`4.40–4.42 ms`** (`Turn 9: 11.11 ms` 대비 **`-60.4%`**); 콜드 플랜: `seed=4242` `656.4 ms` (`-11.0%`), `seed=7` `1,335.3 ms` (`-9.0%`), `seed=42` `484.8 ms` (`-19.4%`); 웜 청크 생성 **`43.62 ms/chunk`** (`Turn 9: 44.74 ms`), 메싱 **`29.76 ms/chunk`** (`Turn 9: 30.03 ms`) |
| AST 보안·격리 & 디스크 수치 | `tests/e2e/_ast_helpers.py`, `src/voxel_frontier/data/i18n/ko.json` | **`AST_SEC_VIOLATIONS = 0`**, **`AST_ISO_VIOLATIONS = 0`**; `src/` `45` `.py` (`31,856` LOC), `tests/` `49` 모듈 `811` 수집 항목, `ko.json` `536` 키 |

---

## 2. Excluded Scope

| 제외 대상 | 제외 사유 | 비고 |
|---|---|---|
| `.git/`, `/tmp/vf_t10_*` 임시 실행 캐시 | VCS 메타데이터 및 감사 중 생성 후 즉시 삭제된 임시 캐시 | `git status -sb` 클린 확인 |
| 본 Linux VM 로컬 `panda3d`/`ursina` 의존 테스트 3건 | 감사 VM 내 `panda3d`/`ursina` 미설치 | 동일 브랜치/코드(`9aacac2`, `7368783`) GitHub Actions Runs `52433738492` & `52434616380` (`811 passed, 0 warnings`, 실엔진 `Offscreen Smoke`, Windows `VoxelFrontier.exe --self-check OK`)으로 100% 교차 실증 |
| 실기기 Windows 10 물리 GPU(GLSL 1.30)·OpenAL 오디오 체감 | 원격 Linux VM 및 헤드리스 CI 러너 한계 | `§8 Accepted Risks` 유지(`v0.7.1` 릴리스 시 인간 1회 실기기 확인 대상) |

---

## 3. Pass 1: Implementation Compliance Findings (`Re-audit #1`)

### 3.1 Turn 9 Pass 1 재감사 결과 (`3/3 Verified`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `IMP-F020` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/game/bosses.py`, `src/voxel_frontier/game/persistence.py`, `spec.md`, `tests/test_turn9_audit_regressions.py` | `bosses.py:498-550`에서 야간(`DayPhase.NIGHT`) 진입·체류 중 안전지대에 머무른 경우 `_raid_sheltered_in_safe_zone = True`를 유지하고(중도 외출로 유예 습격이 소환되어도 리셋하지 않음) `time_of_day >= 0.87` 새벽 임박 시 유예 습격 스폰 자체를 차단; `persistence.py:707-713`이 야간 스냅샷 복원 시 대피 플래그를 보존. **독립 라이브 검증 (`seed=101`, `day_number=2`):** (1) 안전지대 야간 진입 `sheltered=True, active=False`, (2) 재로드 `reload_sheltered=True`, (3) `tod=0.8998` 경계 이탈 `raids_survived=0, crystal_shard=0, active=False`, (4) `tod=0.72` 중도 이탈 시 습격 소환(`act=True`)되나 `sheltered=True` 유지로 새벽 `post_raids=0, post_shards=0`, (5) 적대적 시나리오(외곽 습격 시작 → `tod=0.75` 안전지대 회피 → `tod=0.8998` 재이탈) `post_raids=0, post_shards=0`, (6) 정상 외곽 무대피 생존은 `raids_survived=1` 및 `toast.flawless_raid` 정상 지급 확인(`test_turn9_imp_f020_dawn_edge_safe_zone_raid_anti_freeride` PASS). | 없음 |
| `IMP-F021` (`Re-audit #1`, `Minor`) | **`Verified`** | `src/voxel_frontier/world/settlements.py`, `tests/test_turn9_audit_regressions.py` | `world/settlements.py:2254-2295`가 도로변 여관 본채를 북서 코너(`dx=-4..-2, dz=-4..-2`)로 축소하고 여관에도 4방위 3폭 중앙 십자 도로 헤드룸(`dy=1..3 == AIR`) 정리를 적용; `L3299-3322`가 `facility_protected_cells`에 `start_city:signpost_approach` 셀 및 받침(`y-1..y+1`)을 등록해 `is_protected_block()`에 반영. **독립 라이브 검증:** 회귀 테스트 10시드 + **미공개 5시드(`256, 512, 1234, 2026, 8888`)** 전 여관 4방위 3폭 `bad_inns=0`, `seed=4242` `inn_1` 북쪽 게이트 물리 보행 완주, **20/20 시드** 전수 `start_city:signpost_approach` `is_protected_block == True` (`unprotected_signs=[]`). | 없음 |
| `IMP-F022` (`Re-audit #1`, `Minor`) | **`Verified`** | `BUILD_GUIDE.md`, `src/voxel_frontier/render/hud.py`, `tests/test_turn9_audit_regressions.py` | `BUILD_GUIDE.md:94,119-120` 릴리스 태그 예시를 `v0.7.0`으로 갱신(`rg "v0\.6\.0" BUILD_GUIDE.md` **`0`건**); `hud.py:1956,2035` (`show_storage` / `show_waypoint` 닫기 `X` 버튼)를 `**_click_kw(getattr(self, "on_resume", None))`로 통일. 엄격 Ursina 8.3 `Button`(`on_click=None` 거부) 스텁 하 전 모달 무예외 생성 확인(`test_turn9_imp_f022_build_guide_tags_and_hud_strict_button_click_kw` PASS). | 없음 |

### 3.2 Pass 1 신규 관찰 (`Info`, 비차단)

#### [IMP-F023] `spec.md` §8 디렉터리 트리 주석 4줄의 Turn 9 수치 미동기화 (비차단 `Info`)

- **Pass:** Implementation
- **Pattern:** `IMP-004` (Minor Doc Tree Comment Sync Lag)
- **Area:** 명세 문서 디렉터리 트리 (`spec.md`)
- **Severity:** `Info`
- **Status:** `Open` *(비차단 참고 — 게이트 판정에 영향 없음)*
- **Summary:** `spec.md:16`(`31,856 LOC`)과 `spec.md:35`(`49 모듈 811 수집 항목`) 및 `README.md`, `CHANGELOG.md`, `IMPLEMENTATION_SUMMARY.md`, `audit_roadmap.md`는 최신 Turn 9 수정 수치로 정상 갱신되었으나, `spec.md` §8 디렉터리 트리 주석 4줄이 이전 `v0.7.0` 기준 문자열을 유지하고 있습니다.
- **Evidence:**
  - `spec.md:129`: `docs/audit/` 트리에 `audit_report_9.md`(및 이번 `audit_report_10.md`) 미기재.
  - `spec.md:134`: `src/voxel_frontier/ # 45개 .py 모듈 (ko.json 포함 46, 31,530 LOC)` (실제 `31,856 LOC`).
  - `spec.md:188`: `tests/ # 48 테스트 모듈, 800 수집 항목` (실제 `49 테스트 모듈, 811 수집 항목`).
  - `spec.md:221`: `tests/` 목록에 `test_turn9_audit_regressions.py` 미기재.
- **Suggested Fix:** `v0.7.1` 패치 릴리스 커밋 시 `spec.md` §8 트리 주석 4줄을 상단 표(`spec.md:16,35`)와 일치시키세요.
- **Owner:** Coder

---

## 4. Pass 2: Debug / Engineering Quality Findings (`Re-audit #1`)

### 4.1 Turn 9 Pass 2 재감사 결과 (`7/7 Verified`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `DBG-F029` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/game/defense.py`, `src/voxel_frontier/game/bosses.py`, `tests/test_turn9_audit_regressions.py` | `defense.py:164-256`이 `update_turrets()`·`update_traps()`의 구조물 좌표와 대상 몹 좌표 모두에 `sim.world.is_chunk_loaded_at()` 가드를 적용; `bosses.py:1564-1710`이 언로드 청크로 진입한 투사체를 즉시 제거하고 `is_water`/`is_solid`/`get_block`을 전부 `*_if_loaded` 계열로 교체해 `ensure_chunk()` 호출을 원천 차단. **독립 라이브 검증 (`seed=101`, `start_city` 외곽 포탑·함정·4블록 석벽·보스 + 비행 투사체 → `city_1` 포탈 이동):** 150틱 동안 **`reloads=0`, `boss_alive=True`, `boss_hp=60.0`, `defeated=[]`**, 벽 관통 X-ray LOS `0`건 확인(`test_turn9_dbg_f029_unloaded_turret_trap_projectile_no_thrash_no_afk_kill` PASS). | 없음 |
| `DBG-F030` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/app.py`, `src/voxel_frontier/game/persistence.py`, `src/voxel_frontier/game/transport.py`, `src/voxel_frontier/game/settlements_runtime.py`, `src/voxel_frontier/game/economy.py`, `tests/test_turn9_audit_regressions.py` | (1) `app.py:1770-1780`이 `self.mode == PLAYING and sim.mode == PLAYING and sim.player.hp > 0.0`일 때만 자동저장을 실행; (2) `persistence.py:690-692`가 `hp <= 0.0` 복원 시 `sim.mode = GameMode.DEAD`로 설정하고 `app.py:556-570` `_enter_world()`가 `DEAD` 모드를 보존해 `hud.show_dead(sim)` 호출; (3) `transport.py:832-835`(`teleport_to_waypoint`, `mode in (PLAYING, WAYPOINT)` + `hp > 0.0`), `settlements_runtime.py:436-437`(`teleport_to_portal`), `economy.py:229-230`(`shop_buy`/`shop_sell`)에 `hp > 0.0` 가드 통일. **독립 라이브 검증 (`seed=101`):** 1차 사망 → `0-HP` 스냅샷 재로드(`reload_mode=dead`) → 10틱 진행 후 **`gravestones=1`**, 인벤토리 추가 손실 `0`건; `DEAD` 및 변조 `PLAYING + hp=0.0` 상태에서 `teleport_to_waypoint`/`teleport_to_portal`/`shop_buy`/`shop_sell` **4개 경로 모두 `ok=False`** 거부 확인(`test_turn9_dbg_f030_dead_save_reload_autosave_and_hp_guards` PASS). | 없음 |
| `DBG-F031` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/world/settlements.py`, `tests/e2e/test_settlement_tier2.py`, `tests/test_turn9_audit_regressions.py` | `world/settlements.py`가 `_eval_spawn_landing()`으로 스폰 안전 구역 4변 외곽(`z = SPAWN_SANCTUARY_MIN_Z - 1 = -6` 건조 강둑 포함)에서 자체 건조(`h >= SEA_LEVEL`) + 스폰 측 건조 강둑(`|ey - h_bank| <= 1`) 종점을 탐색하고, 진입 지선에서 `allow_wet_end=False`로 강 한가운데 절단 다리를 원천 금지. **독립 라이브 검증:** **20/20 시드**(`42, 2, 77, 9999, 777` + 미공개 7시드 포함) **`bad_spurs=[]`**(전 시드 건조 접지·비교량 종점·강둑 `|dy| <= 1`), `seed=42, 2, 77` 실제 `move_and_collide_detailed` 물리 보행 수면 추락 `0`건 및 지선 정상 진입 확인(`test_turn9_dbg_f031_start_city_approach_dry_landing_and_walkability` PASS). | 없음 |
| `DBG-F032` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/world/settlements.py`, `tests/test_turn9_audit_regressions.py` | `world/settlements.py:2508-2685`가 `top_deck_xz` 조립 직후 $O(|V|)$ 버킷 큐 기반 **2D 4-인접 1-Lipschitz(`|dy| <= 1`) 완화**를 수행해 거점 게이트·스폰 지선 상한을 보존하면서 모든 측면 차선과 근접 도로 합류부를 평활화하고, 중심선·교량 상판·연석·교각을 동기 갱신. **독립 라이브 검증:** **20/20 시드**(미공개 7시드 포함)에서 거점 외곽(`bad_cliffs_outside=[]`)뿐 아니라 거점 경계를 포함한 전체 `_road_step_cells`(`bad_cliffs_all=[]`)에서도 **`|dy| > 1` 절벽 `0`건**(`Turn 9: 19/20 시드 실패, 최대 dy=6 → Turn 10: 0/20`); `seed=1` 교량 좌측 차선 `(-73, *, 104..108)` 물리 보행 막힘 없이 완주 확인(`test_turn9_dbg_f032_2d_road_and_bridge_deck_1_lipschitz_zero_cliffs` PASS). | 없음 |
| `DBG-F033` (`Re-audit #1`, `Minor`) | **`Verified`** | `src/voxel_frontier/render/entity_renderer.py`, `tests/test_turn9_audit_regressions.py` | `entity_renderer.py:1459-1488` `_sync_npcs()`가 `world.is_chunk_loaded_at(nx, nz)` 미충족 NPC를 제외하고 언로드 시 기존 노드를 정리; `L485-506` `_cached_ground_y()`가 `is_chunk_loaded_at`이 `False`이면 폴백 높이만 반환하고 캐시에 기록하지 않음. **독립 라이브 검증:** 미로드 원거리 `unloaded_rendered=False` → 청크 로드 후 `loaded_rendered=True`, **`loaded_shadow=True`** 및 정지 `minecart` 그림자 정상 회복 확인(`test_turn9_dbg_f033_npc_loaded_chunk_guard_and_ground_shadow_cache` PASS). | 없음 |
| `DBG-F034` (`Re-audit #1`, `Minor`) | **`Verified`** | `src/voxel_frontier/render/hud.py`, `src/voxel_frontier/world/settlements.py`, `tests/test_turn9_audit_regressions.py` | `hud.py:914-916,3135-3185`가 `_minimap_road_cache`(상한 관리 + `clear_transient_state()` 해제)와 직접 `_road_cells_xz.get` 조회로 `9,216`회 `road_cell_kind()` 호출을 제거; `world/settlements.py:1993-2021` `dilate_no_foliage()`가 2-pass 분리 수평·수직 중복 제거 팽창으로 개선. **독립 벤치마크 실측:** `seed=42` 웜 미니맵 베이스 재구축 **`4.40–4.42 ms`**(`min 4.26 ms`, `max 4.73 ms`, Turn 9 `11.11 ms` 대비 **`-60.4%`**, Turn 7 `< 5.0 ms` 예산 회복); 콜드 `build_settlement_plan()`은 신규 2D 1-Lipschitz 패스 추가에도 `seed=4242` `737.8 → 656.4 ms`(`-11.0%`), `seed=7` `1,467.6 → 1,335.3 ms`(`-9.0%`), `seed=42` `601.2 → 484.8 ms`(`-19.4%`) 단축; 웜 49청크 생성 `43.62 ms/chunk` · 메싱 `29.76 ms/chunk` 회귀 `0`건. | 없음 |
| `DBG-F035` (`Re-audit #1`, `Minor`) | **`Verified`** | `src/voxel_frontier/app.py`, `src/voxel_frontier/game/economy.py`, `tests/test_s2_gameplay_economy_safezone.py`, `tests/test_turn9_audit_regressions.py` | `app.py:744-751` `select_hotbar()`가 `self.mode == GameMode.PLAYING` 및 `hud._milestones_open`/`_victory_open` 비활성 상태에서만 동작하도록 가드; `economy.py:368-376` `shop_sell()`이 `cur_gold + revenue > MAX_GOLD`이면 아이템 차감 전 `ActionResult(False, "toast.gold_limit")` 반환. **독립 라이브 검증:** 8개 비-`PLAYING` 모드 + 2개 오버레이에서 `select_hotbar()` 무변동(`PLAYING` 정상 허용); `gold = MAX_GOLD - 1`에서 `crystal_sigil × 10` 판매 시 **`ok=False, reason='toast.gold_limit', gold=999,999,999, sigils=10→10`**(아이템 소실 `0`건) 확인(`test_turn9_dbg_f035_hotbar_modal_guard_and_max_gold_sale_protection` PASS). | 없음 |

- **Pass 2 신규 결함:** **`0`건** (`Critical=0`, `Major=0`, `Minor=0`).

---

## 5. Pass 3: Security Findings (`Re-audit #1`)

### 5.1 Turn 9 Pass 3 재감사 결과 (`1/1 Verified` + 보너스 `Info` 해소)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `SEC-F008` (`Re-audit #1`, `Info`) | **`Verified`** | `src/voxel_frontier/world/chunk.py`, `SECURITY.md`, `tests/test_turn9_audit_regressions.py` | `world/chunk.py:182-188`이 로드된 `deltas` 적용 전 `settlement_plan.is_protected_block(wx, wy, wz)` 및 원본 비-공기 블록 여부를 검사해 변조 델타의 보호 정착지/교량 덮어쓰기를 차단. **독립 라이브 검증 (`seed=101`):** `start_city` 포탈 받침 `(-8, 16, -27)`에 변조 `AIR(0)` 델타 주입 후 `WorldMap` 로드 시 **`COBBLESTONE` 원본 유지(`preserved=True`)** 확인. | 없음 |
| *(보너스 Turn 9 `Info` #3)* | **`Verified`** | `src/voxel_frontier/game/lifestyle.py`, `tests/test_turn9_audit_regressions.py` | `lifestyle.py:60-66` `_near_settlement_hearth()`에 `abs(fpy - float(by)) <= 4.0` 수직 Y 경계 추가. 지상 `base_y + 1.0 → True`, 지하 `y = 2.0 → False` 확인. | 없음 |

### 5.2 정적 보안·엔진 격리·CI 무결성 재확인
- `scan_security_ast` (`src/` + `packaging/`): **`0`건 위반** (`eval`/`exec`/`pickle`/`subprocess`/`os.system`/`__import__` 전무).
- `scan_engine_isolation_ast` (`core/`, `data/`, `world/`, `game/`, `audio/`): **`0`건 위반** (`ursina`/`panda3d`/`direct` 임포트 전무).
- `.github/workflows/windows-release.yml` / `.gitlab-ci.yml`: YAML 구문 정상, 변경 없음(11/11 SHA 핀·최소 권한 유지), GitHub Actions Runs `52433738492` & `52434616380` 모두 Node 20 경고 `0`건.
- **Pass 3 신규 결함:** **`0`건**.

---

## 6. Cross-Pass Conflicts (`Re-audit #1`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `XPF-F007` (`Re-audit #1`, `Major`) | **`Verified`** | `tests/test_turn9_audit_regressions.py` 외 21개 파일 | Turn 9에서 Pass 1 계약과 Pass 2 실동작이 충돌했던 5건의 `Major`(`IMP-F020`, `DBG-F029`~`F032`) 및 5건의 `Minor`(`IMP-F021`, `IMP-F022`, `DBG-F033`~`F035`) + `SEC-F008`이 모두 단일 전용 회귀 스위트 `tests/test_turn9_audit_regressions.py`(`11/11 PASS`)로 잠겼으며, 로컬 전체 스위트(`808 passed, 0 warnings`, VM `panda3d` 3건 제외) 및 **GitHub Actions Runs `52433738492` & `52434616380`(`811 passed, 0 failed, 0 warnings`, 실엔진 `Offscreen Smoke`, Windows `VoxelFrontier.exe --self-check OK`)** 전량 `success`로 교차 확인됨. | 없음 |

- **신규 Cross-Pass Conflict:** **`0`건**.

---

## 7. Required Fixes Before PASS

- **없음 (0건).** Turn 9의 모든 `Major`(5건), `Cross-Pass`(1건), `Minor`(5건), `SEC-F008`(`Info`)이 전량 `Verified` 되었으며, 신규 차단 결함은 존재하지 않습니다.

### 비차단 참고 사항 (`Info` — 선택 정리, 게이트 미차단)
1. **`IMP-F023` (`spec.md` §8 트리 주석 4줄):** `spec.md:129, 134, 188, 221`을 최신 수치(`31,856 LOC`, `49 테스트 모듈, 811 수집 항목`, `audit_report_9.md`/`audit_report_10.md`, `test_turn9_audit_regressions.py`)로 동기화 권장(`v0.7.1` 패치 릴리스 커밋 시 동시 반영).
2. **Turn 9 잔여 선택 `Info` 3건 (변경 없음, 수용 가능):** `economy.py:249` vs `settlements_runtime.py:240` `dy` 상점 범위 정합성, `start_city` 애니메이션 시설 정적 베이스 파츠 사전 `combine()`(현재 프레임당 누수 `0`건으로 안정), 미점화 모닥불 배치 직후 앵커/온기 활성화 여부.

---

## 8. Accepted Risks

- **실기기 Windows 10 물리 GPU(GLSL 1.30 드라이버)·OpenAL 오디오 체감:** Linux `llvmpipe` 실엔진 `xvfb-run` (`Offscreen Smoke`, `ci_smoke.png` `1280×720`) + Windows `VoxelFrontier.exe --self-check OK` + 마이크로벤치마크(미니맵 `4.40 ms`, 웜 청크 `43.62 ms`, 메싱 `29.76 ms`)로 검증됨. *(Owner: Human, Review Condition: `v0.7.1` 태그 릴리스 배포 후 Windows 10 실기기 1회 플레이 확인)*
- **Windows SmartScreen / 코드 서명 미적용:** `upx=False` 및 `.sha256` 동봉 유지. *(Owner: Human)*
- **3파일 순차 `os.replace()` OS 창 및 `O_NOFOLLOW` 미적용 (`SECURITY.md` §5):** 로컬 싱글플레이 데스크톱 환경에서 수용된 한계. *(Owner: Human/Architect)*

---

## 9. Needs Spec Clarification

- **없음.** Turn 9 §9에 제기되었던 두 안건 모두 코드와 `spec.md`에 명확한 결정론적 규칙으로 반영·잠금 완료됨:
  1. 야간 안전지대 대피 시 `_raid_sheltered_in_safe_zone = True` 유지 + `tod >= 0.87` 새벽 임박 유예 습격 스폰 차단(`spec.md:287`, `bosses.py:498-550`).
  2. 모든 4-인접 주행 가능 도로/교량 셀에 $O(|V|)$ 버킷 큐 2D 1-Lipschitz(`|dy| <= 1`) 평활화 일괄 적용(`world/settlements.py:2508-2685`).

---

## 10. Re-audit Checklist

### Turn 9 → Turn 10 완료 확인 (`12/12 Verified`, 회귀 `0`건)
1. [x] `IMP-F020` (`Major`): 안전지대 야간 대피 → 재로드·`tod=0.8998`·`tod=0.72`·중도 대피 이탈 전 경로에서 `raids_survived == 0` 및 무피해 보상 미지급 확인(정상 외곽 생존 보상 유지).
2. [x] `DBG-F029` (`Major`): 포탈 이동 후 원격 언로드 청크 포탑·함정·투사체 `ensure_chunk` 재로드 `0`회, 보스 HP 무변동(`60.0`), 벽 관통 X-ray LOS `False` 확인.
3. [x] `DBG-F030` (`Major`): 1차 사망 → 자동저장 차단·`0-HP` 재로드 `GameMode.DEAD` 유지(`gravestones=1`, 추가 드랍 `0`건) 및 `DEAD`/`hp<=0`에서 `teleport_to_waypoint`/`teleport_to_portal`/`shop_buy`/`shop_sell` 전량 거부 확인.
4. [x] `DBG-F031` (`Major`): 미공개 7시드 포함 20/20 시드 `spur:start_city:spawn` 건조 접지(`bad_spurs=[]`) 및 `seed=42, 2, 77` 물리 보행 수면 추락 `0`건 확인.
5. [x] `DBG-F032` (`Major`): 미공개 7시드 포함 20/20 시드 4-인접 주행 가능 도로/다리 `max |dy| <= 1` (`bad_cliffs_outside=[]`, `bad_cliffs_all=[]`) 및 `seed=1` 교량 좌측 차선 물리 보행 완주 확인.
6. [x] `IMP-F021` (`Minor`): 여관 4방위 3폭 헤드룸 개방(10회귀 + 5미공개 시드 `0`건 차단, `seed=4242` 물리 보행 통과) 및 20/20 시드 `start_city:signpost_approach` 보호(`is_protected_block == True`) 확인.
7. [x] `IMP-F022` (`Minor`): `BUILD_GUIDE.md` `v0.6.0` `0`건 및 `hud.py` `show_storage`/`show_waypoint` `_click_kw()` 통일·엄격 `Button` 무예외 확인.
8. [x] `DBG-F033` (`Minor`): `_sync_npcs()` 로드 청크 가드 및 `_cached_ground_y` 미로드 캐싱 차단으로 NPC·정지 `minecart` 접지 그림자 정상 표시 확인.
9. [x] `DBG-F034` (`Minor`): `seed=42` 미니맵 베이스 재구축 `11.11 ms → 4.40 ms`(`-60.4%`) 및 `dilate_no_foliage()` 2-pass 최적화로 콜드 `build_settlement_plan()` `9–19%` 단축 확인.
10. [x] `DBG-F035` (`Minor`): 8개 비-`PLAYING` 모드 + 2개 오버레이 `select_hotbar()` 차단 및 `MAX_GOLD - 1` 판매 시 `toast.gold_limit` 거부·아이템 100% 보존 확인.
11. [x] `SEC-F008` (`Info`) + 화로 Y 경계 (`Info`): 변조 `world_delta` 보호 포탈 받침 원본 유지(`COBBLESTONE`) 및 지하 `y=2.0` 화로 회복 차단 확인.
12. [x] `XPF-F007` (`Major`): `tests/test_turn9_audit_regressions.py` `11/11 PASS`, 전체 로컬 `808 passed, 0 warnings`, GitHub Actions Runs `52433738492` & `52434616380` (`811 passed, 0 warnings`, `Offscreen Smoke`, Windows `VoxelFrontier.exe --self-check OK`) 전량 `success` 확인.

---

## 11. Final Decision

- **최종 판정:** **`PASS`**
- **판정 근거:**
  - `AI_AUDIT_DOC_STANDARD.md` §9 `PASS` 게이트 기준(`Critical = 0`, `Major = 0`, `Cross-Pass Conflict = 0`, `Minor = 0`, 검증 명령·CI 전량 통과)을 **100% 충족**합니다.
  - Turn 9에서 보고된 12건의 지적 사항(`Major` 5건, `Cross-Pass` 1건, `Minor` 5건, `SEC-F008` `Info` 1건)과 보너스 `lifestyle.py` 지하 화로 `Y` 경계 `Info`까지 모두 코드 수정 + 전용 회귀 테스트(`11/11 PASS`) + 감사 측 독립 라이브 재현 및 미공개 7시드 포함 20-시드 스트레스 스윕 + GitHub Actions CI Runs `52433738492`/`52434616380`(`811 passed, 0 warnings`, 실엔진 `Offscreen Smoke`, Windows `VoxelFrontier.exe --self-check OK`)으로 교차 검증 완료되었습니다.
  - 본 커밋(`7368783`) 기준으로 **`v0.7.1` 패치 릴리스** 진행이 승인됩니다(선택 권장: `v0.7.1` 버전 범프 커밋 시 `spec.md` §8 트리 주석 4줄 동시 정리).

---

## 12. Coder Handoff

```text
First run `git pull --ff-only origin main` to fetch the Turn 10 D3D re-audit report at `docs/audit/audit_report_10.md`.

Result: **PASS** — ALL 12/12 Turn 9 findings (`IMP-F020`, `DBG-F029`, `DBG-F030`, `DBG-F031`, `DBG-F032`, `XPF-F007`, `IMP-F021`, `IMP-F022`, `DBG-F033`, `DBG-F034`, `DBG-F035`, `SEC-F008`, plus the bonus `lifestyle.py` hearth Y-bound Info fix) are independently **Verified** with 0 regressions and 0 new Critical/Major/Minor issues!
- Independent 20-seed stress sweep (including 7 unseen seeds `256, 512, 999, 1234, 2026, 4096, 8888`): `bad_spurs=0`, `bad_cliffs_outside=0`, `bad_cliffs_all=0`, `bad_inns_unseen=0`, `unprotected_signs=0`.
- Performance: warm minimap base rebuild `11.11 ms -> 4.40 ms` (`-60.4%`), cold `build_settlement_plan` `seed=4242` `737.8 -> 656.4 ms` / `seed=42` `601.2 -> 484.8 ms`, warm 49-chunk gen `43.62 ms/chunk` & mesher `29.76 ms/chunk` (no regressions).
- Tests & CI: `tests/test_turn9_audit_regressions.py` `11/11 PASS`, local `808 passed (0 warnings, 3 VM-missing panda3d only)`, GitHub Actions Runs `52433738492` & `52434616380` all green (`811 passed, 0 warnings`, `Offscreen Smoke` PASS, `VoxelFrontier.exe --self-check OK`), AST Security/Isolation `0` violations.

No blocking fixes remain. When preparing the **`v0.7.1` patch release**, please include these optional non-blocking polish items in the version-bump commit before tagging:
1. Sync the 4 stale §8 directory-tree comment lines in `spec.md` (`L129` add `audit_report_9.md` / `audit_report_10.md`, `L134` `31,530 LOC -> 31,856 LOC`, `L188` `48 테스트 모듈, 800 수집 항목 -> 49 테스트 모듈, 811 수집 항목`, `L221` add `test_turn9_audit_regressions.py`).
2. Bump version to `0.7.1` across `pyproject.toml`, `src/voxel_frontier/__init__.py`, `BUILD_GUIDE.md` release tag examples, `CHANGELOG.md`, `README.md`, `spec.md`, `IMPLEMENTATION_SUMMARY.md`, `SECURITY.md`, and `audit_roadmap.md`, then tag & push `v0.7.1` to trigger the GitHub Actions Windows release workflow and run one quick Windows 10 physical smoke test.
```
