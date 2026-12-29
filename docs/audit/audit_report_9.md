# D3D Audit Report — Voxel Frontier (`v0.7.0`, Turn 9 재감사 및 `v0.7.0` 거점·경제·전 기능 실실행 종합 감사)

- **감사 기준 문서:** `GHack/AI_AUDIT_DOC_STANDARD.md` (§3, §6–§12, §16 Re-audit Rules), `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_CODING_STANDARD.md`, `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `fb722ef`, branch `main`, 범위 `9423bee..fb722ef`, 릴리스 태그 `v0.7.0`)
- **이전 감사 리포트:** `docs/audit/audit_report_8.md` (commit `9423bee`, Turn 8 판정: `HOLD` — `IMP-F017..F019`, `DBG-F023..F028`, `SEC-F007`, `XPF-F006`)
- **감사 일시:** `2026-12-29`
- **감사 차수:** Turn `9` (`docs/audit/audit_report_9.md`, Turn 8 `Re-audit #1` + `v0.7.0` 절차적 거점·도로·다리·포탈·상점·안전지대 전 기능 실실행 종합 감사)
- **최종 판정:** **`HOLD`** *(Turn 8 지적 사항 **11/11 전량 `Verified`** (`fb722ef` 회귀 `0`건), GitHub Actions CI `800 passed, 0 warnings`, `v0.7.0` Windows 릴리스 번들 무결성, 상점 제로-차익거래 수학 증명, 메셔 `bad_winding=0 / 334,724` 및 보안 AST `0`건 위반을 확인; 그러나 `v0.7.0` 신규 시스템과 런타임 통합 경로의 실실행 스트레스 테스트에서 독립 재현된 신규 **`Major` 5건**(`IMP-F020`, `DBG-F029`, `DBG-F030`, `DBG-F031`, `DBG-F032`), **`Cross-Pass Conflict` 1건**(`XPF-F007`), **`Minor` 5건**(`IMP-F021`, `IMP-F022`, `DBG-F033`, `DBG-F034`, `DBG-F035`), **`Info` 1건**(`SEC-F008` + 관찰 4건)이 확인되어 `PASS` 게이트를 보류함)*

> **Turn 9 감사 핵심 요약:**
> 1. **Turn 8 재감사 (`Re-audit #1`) — 11/11 전량 `Verified` (대규모 `v0.7.0` 병합 `fb722ef` 회귀 `0`건):**
>    - `15692f2`와 `fb722ef` 양 시점에서 `IMP-F017..F019`, `DBG-F023..F028`, `SEC-F007`, `XPF-F006` 11건 모두 라이브 검증 통과(`tests/test_turn8_audit_regressions.py` `9/9 PASS`).
>    - GitHub Actions Runs `52063236755` (`v0.7.0` 태그) & `52063234457` (`main`): `Headless Tests` **`800 passed, 0 failed, 0 warnings`**, `Offscreen Smoke` 실엔진 Ursina 4방향 제로-롤 불변식 + `ci_smoke.png`(`1280×720`) 확인, `Build Windows` `VoxelFrontier.exe --self-check`(`i18n=536 wavs=29 atlas=24729 bytes frozen=True`, `saves/` 미생성), `v0.7.0` 릴리스 ZIP SHA-256 `OK` 및 `PYZ.pyz` 내 `44/44` 모듈(`settlements`, `settlements_runtime`, `economy` 포함) 번들 확인.
> 2. **`v0.7.0` 신규 핵심 영역 검증 통과 하이라이트:**
>    - **경제 제로-차익거래:** 79개 아이템 / 57개 레시피 / 구매 22 / 판매 73 / 보호 6 / 배치-채굴 기댓값 대상 정확 `Fraction` Bellman-Ford 검증 통과(최대 판매/구매비 `61/87 ≈ 0.7011 < 1.0`, 음수 제작 마진 `0`건, 사망 시 골드 보존).
>    - **월드 지오메트리·성능·문서·보안:** 웜 청크 생성 `44.74 ms/chunk` · 메싱 `30.03 ms/chunk` (Turn 7 대비 회귀 `0`), 138개 정착지/도로/다리 청크 **`bad_winding = 0 / 334,724` 삼각형**, HUD 정상 프레임 `.text` 쓰기 **`0`건**, 10개 문서 수치(`45` `src/` 모듈 / `31,530` LOC / `48` 테스트 모듈 / `800` 테스트 / `536` `ko.json` 키 / `34` `EventKind`) 100% 일치, AST 보안·엔진 격리 **`0`건 위반**.
> 3. **전 기능 실실행 신규 발견 (독립 재현 100%, 오탐 `0`건):**
>    - **Major 5건:** (1) `IMP-F020` 새벽 직전(`tod=0.8998`) 안전지대 이탈로 야간 습격 무임승차 방지 규칙 우회(`crystal_shard`·`ration`·`raids_survived` 공짜 획득), (2) `DBG-F029` 포털/웨이포인트 이동 후 언로드 청크 포탑·함정·투사체 스래싱(**30틱 30회 청크 재생성**) 및 벽 관통 원격 AFK 보스 처치, (3) `DBG-F030` 사망 틱 자동저장/재로드 및 `teleport_to_waypoint` `GameMode`/`hp<=0` 미검증으로 `0 HP` 이중 사망·2차 35% 인벤토리 손실, (4) `DBG-F031` `start_city` 진입 지선/다리(`spur:start_city:spawn`)가 강 한가운데에서 절단(`seed=42, 2, 77`) 또는 수면/절벽 종결(`9/20` 시드), (5) `DBG-F032` 인접 주행 가능 도로/다리 차선 간 `2~6`블록 수직 절벽(`19/20` 시드, `seed=1` `dy=3`, `seed=3` `dy=6`).
>    - **Minor 5건 + Info 1건(`SEC-F008`):** `IMP-F021`(여관 북서 건물의 북/서쪽 진입로 차단 + `signpost_approach` 보호 외곽 배치), `IMP-F022`(`BUILD_GUIDE.md` 잔여 `v0.6.0` 태그 명령 + `hud.py` `show_storage`/`show_waypoint` `_click_kw()` 누락), `DBG-F033`(언로드 청크 NPC 조기 활성화 및 `_cached_ground_y` 캐시 오염으로 NPC/정지 탈것 그림자 영구 소실), `DBG-F034`(미니맵 미캐시 `9,216`회 `road_cell_kind()` `9.14 ms` 스파이크 + 콜드 `build_settlement_plan()` `601–1,468 ms` 정지), `DBG-F035`(비-`PLAYING` 모달 `app.select_hotbar()` 무가드 변경 + `MAX_GOLD - 1` 판매 전량 소모/`1G` 절사), `SEC-F008`(`Info`, 변조 `world_delta.json`이 보호 정착지 블록 덮어쓰기 가능).

---

## 1. Audit Scope

### 1.1 재감사 및 `v0.7.0` 전 기능 실실행 감사 대상 (`9423bee..fb722ef`)
- **프로젝트 경로:** `/home/antigravity/Yupkidangju/voxel_frontier` (`main` @ `fb722ef`, `v0.7.0`, 총 `52 files changed, +19,406 / -420`)
- **대상 커밋 (3건):**
  - `15692f2`: `Fix Turn 8 live-execution audit findings (axe melee, pedestal cache, fishing, raids, security)` (`25 files changed, +806 / -116`)
  - `b9d8456`: `docs: record Turn 8 CI verification evidence (run 51833111394)` (`2 files changed, +24 / -4`)
  - `fb722ef`: `Release v0.7.0: procedural settlements, roads, bridges, portals, shops & safe zones` (`45 files changed, +18,647 / -371`)
- **감사 범위:**
  1. Turn 8 지적 사항 11건(`IMP-F017..F019`, `DBG-F023..F028`, `SEC-F007`, `XPF-F006`)의 `15692f2` 및 `fb722ef` 기준 회귀 부재 재감사 (`Re-audit #1`) + GitHub Actions CI(`52063236755`, `52063234457`) 및 `v0.7.0` GitHub Release 자산 무결성 검증
  2. `v0.7.0` 절차적 월드 레이어(`world/settlements.py` `3,142` LOC, `world/{generator,chunk,mesher,physics}.py`, `game/landmarks.py`)의 다중 시드 결정론, 청크 로드 순서 독립성, 도로·다리·건물 보행 가능성·지오메트리, 와인딩(`double_sided=False`), 성능 마이크로벤치마크
  3. `v0.7.0` 런타임·경제·안전지대·포탈·NPC·영속화(`game/{settlements_runtime,economy,simulation,bosses,defense,day_night,lifestyle,transport,entities,inventory,crafting,persistence,save_store}.py`)의 차익거래 증명, 14경로 안전지대 관통/우회, 포탈·웨이포인트 이동, 사망/재로드/변조 JSON 퍼징
  4. 프레젠테이션 레이어(`app.py`, `render/{hud,world_renderer,entity_renderer,mesh_builders,ui_theme,shaders,vfx,atlas,audio_player}.py`) 11개 `GameMode` 전수, Win10 dirty-check·미니맵·드로우콜 프로파일링, 10개 문서·i18n(`ko.json`)·계약 정합성(Pass 1), AST 보안·엔진 격리·`SECURITY.md`·CI 핀닝 감사(Pass 3)

### 1.2 감사 중 실행한 명령 및 결정론적 베이스라인
| 검증 항목 | 실행 명령 / 대상 | 실측 결과 |
|---|---|---|
| 구문 컴파일 | `PYTHONPYCACHEPREFIX=/tmp/vf_t9_pyc python3 -m compileall -q src tests packaging` | **PASS** (exit `0`) |
| CI YAML 검증 | `ruby -ryaml` (`.github/workflows/windows-release.yml`, `.gitlab-ci.yml`) | **PASS** (`["test", "smoke", "build-windows", "release"]`, `["stages", "variables", "cache", "test_headless", "smoke_offscreen", "build_package", "release_tag"]`) |
| 로컬 전체 테스트 | `PYTHONPATH="src:${PIL_DIR}" pytest -o cache_dir=/tmp/vf_t9_pytest -q --tb=short -W default` | **`797 passed, 3 failed`** (`800` 수집, **`0 warnings`**, `0 skipped`, `436.97s`) — 실패 3건(`test_gp_t4_scenario_headless_self_check_atlas_v3_audio_29_and_clean_logs`, `test_g5_self_check_isolated_subprocess`, `test_t5_c2_g7_hangul_path_safety_and_screenshot_resolution`)은 본 Linux 감사 VM의 `panda3d` 미설치 전용 |
| Turn 8 회귀 테스트 | `PYTHONPATH="src:${PIL_DIR}" pytest -q tests/test_turn8_audit_regressions.py` | **`9 passed in 68.38s`** (`0 failed, 0 warnings`) |
| GitHub Actions CI 실증 | Runs `52063236755` (`v0.7.0` 태그, 4/4 `success`) & `52063234457` (`main`, 3/3 `success`) | `Headless Tests`: **`800 passed, 0 failed, 0 warnings`** (`148.98s`/`221.19s`); `Offscreen Smoke`: Ursina `8.3.0` 4방향 제로-롤 불변식 통과 + `ci_smoke.png` (`1280×720`, `1,276,165 B`, `49,274`색, 시작 도시/HUD/미니맵 육안 정상); `Build Windows`: `VoxelFrontier.exe` (`13,026,669 B`) `--self-check OK: i18n=536 wavs=29 atlas=24729 bytes frozen=True` (`110 B log`, `saves/` 미생성), Node 20 경고 `0`건 |
| `v0.7.0` Release 자산 | `VoxelFrontier-v0.7.0-windows-x64.zip` (`71,823,109 B`) + `.sha256` | `sha256sum -c`: **`OK`** (`dcf59bd3...`); 단일 루트 `VoxelFrontier/`, `500`엔트리(`494`파일 `6`디렉터리), `ko.json`(`536`키)·`Config.prc`·Panda3D DLL `50`개 포함, `saves/`·`numpy`·`pytest`·`tkinter` `0`건; `PYZ.pyz` TOC(`1,539`모듈) 내 **`44/44` `voxel_frontier` 모듈 번들 확인**(`settlements`, `settlements_runtime`, `economy` 포함) |
| 월드/메셔 성능·와인딩 | `seed=4242` 49청크(`-3..3`), 138개 정착지/도로/다리 청크 | 웜 `generate_chunk_blocks`: **`44.74 ms/chunk`** (`2,192.79 ms`, Turn 7 `47.25 ms` 대비 회귀 `0`); `build_chunk_mesh`: **`30.03 ms/chunk`** (`1,471.68 ms`, Turn 7 대비 `-20.5%`); **`bad_winding = 0 / 334,724` 삼각형**; 콜드 `build_settlement_plan`: `601–1,468 ms` (`DBG-F034`) |
| AST 보안·격리 & 디스크 수치 | `tests/e2e/_ast_helpers.py` (`src/` + `packaging/`), 10개 문서 대조 | `AST_SEC_VIOLATIONS = 0`, `AST_ISO_VIOLATIONS = 0`; `src/` `45` `.py` (`31,530` LOC), `tests/` `48`모듈 `800`항목, `ko.json` `536`키(`0` 누락·`0` 고아, 하드코딩 한글 `0`건), `EventKind` `34/34`, `PhysicsCue` `10`, `GameMode` `11` |

### 1.3 `v0.7.0` 전 기능 실실행 검증 매트릭스 (Live-Execution Coverage Matrix)
| 도메인 | 실실행 검증 범위 | 검증 판정 | 연계 Finding |
|---|---|---|---|
| **1. Turn 8 회귀 (`15692f2` + `fb722ef`)** | `IMP-F017..F019`, `DBG-F023..F028`, `SEC-F007`, `XPF-F006` 11건 전수 라이브 검증 + CI/Release `v0.7.0` | **VERIFIED (11/11)** *(Info 1건)* | Info (미점화 모닥불 앵커/온기) |
| **2. 절차적 거점·도로·다리 월드젠 (`world/settlements.py`)** | 6개 기본 + 20개 스트레스 시드 결정론, 청크 로드 순서 A→B vs B→A 바이트 일치, `SPAWN_SANCTUARY` 무침범(`0` diff), 853개 랜드마크 무충돌, `world_delta` 유지, 73개 교량 수로/교각, 334,724삼각형 와인딩 `0`결함, 웜 청크/메셔 성능 | **BROKEN (Major 2, Minor 2)** | `DBG-F031`, `DBG-F032`, `IMP-F021`, `DBG-F034` |
| **3. 상점 경제 (`game/economy.py`)** | 정확 `Fraction` Bellman-Ford 79아이템/57레시피 제로-차익거래 증명(`max sell/buy = 61/87`), 3티어 거점 권한, 장비 판매 차단, 인벤토리 만석 스냅샷 롤백, 적대적 수량/골드(`bool`/`NaN`/`10**400`/`>999`), 사망 골드 보존 | **MOSTLY VERIFIED (Minor 1, Info 1)** | `DBG-F035`, Info (`dy=+3.5`), `DBG-F030` (`hp<=0` parity) |
| **4. 안전지대 14경로·보호·여관 (`settlements_runtime.py`, `bosses.py`, `lifestyle.py`)** | 주변/직접 스폰, 몹 추격/어그로/넉백, 보스 소환/추격/AoE/2페이즈/미니언, 투사체 240m/s 터널링, 근접/활/지팡이/스킬, 안전지대 외곽 포탑·함정, 보호 블록 채굴/배치/경작, 여관 휴식/아침 스킵 | **BROKEN (Major 1, Minor 1, Info 1)** | `IMP-F020`, `IMP-F021` (`signpost_approach`), Info (지하 2D 화로) |
| **5. 포탈·웨이포인트·방어 구조물 (`settlements_runtime.py`, `transport.py`, `defense.py`, `bosses.py`)** | 5시드 전 도시·마을 포탈 착지/청크 프리로드/쿨타임/탈것 하차/낚시 취소, `WAYPOINT` vs `PORTAL` 격리, 포탈 이동 후 원격 포탑·함정·투사체 언로드 청크 상호작용 | **BROKEN (Major 2)** | `DBG-F029`, `DBG-F030` |
| **6. NPC & 상호작용 (`settlements_runtime.py`, `simulation.py`)** | 5개 역할(`shopkeeper`, `innkeeper`, `portal_keeper`, `guard`, `villager`), `nearest_interactable()` vs `interact_nearest()` 100% 일치, 우선순위 체인, 모달 거점 스푸핑 차단, 공용 제작대, 청크 언로드/재로드 NPC 유지 | **VERIFIED** | 없음 |
| **7. 영속화 & `SaveStore` (`persistence.py`, `save_store.py`, `world/chunk.py`)** | `v1/v2/v3 → v3` 마이그레이션, `gold`/`discovered_settlements`/`raid_sheltered` 왕복, 15종 변조 JSON 퍼징, 안전지대 내 복원 보스 추방, 사망 틱 자동저장/재로드 | **BROKEN (Major 1, Info 1)** | `DBG-F030`, `SEC-F008` (`Info`) |
| **8. 프레젠테이션 레이어 (`app.py`, `render/*`)** | 11개 `GameMode` + 오버레이 전수, 키보드 모달 가드, HUD 정상 프레임 `.text` 쓰기 `0`, `AudioPlayer` 중복 `setVolume` `0`, 1틱 `--self-check` 모듈 로드, 엔티티 누수 `0`, NPC 그림자·미니맵·핫바 클릭·드로우콜 | **MOSTLY VERIFIED (Minor 4, Info 1)** | `DBG-F033`, `DBG-F034`, `DBG-F035`, `IMP-F022`, Info (~182 draw calls) |
| **9. 문서·i18n·보안 AST·CI (`docs`, `ko.json`, `SECURITY.md`, CI)** | 10개 문서 버전 `0.7.0` 및 수치 일치, `spec.md` §8 트리, 하드코딩 한글 `0`건, `ko.json` 536키 무결성, `scan_security_ast` `0`건, `scan_engine_isolation_ast` `0`건, `windows-release.yml` 11/11 SHA 핀 | **MOSTLY VERIFIED (Minor 1)** | `IMP-F022` (`BUILD_GUIDE.md` `v0.6.0` 태그) |

---

## 2. Excluded Scope

| 제외 대상 | 제외 사유 | 비고 |
|---|---|---|
| `.git/`, `/tmp` 일시 실행 캐시 | VCS 메타데이터 및 실행 후 즉시 삭제된 임시 파일 | 감사 대상 제품 코드 아님 (`git status --short` 클린 유지) |
| 감사 VM 로컬 `panda3d`/`ursina` 의존 테스트 3건 (`--self-check` 2건, `Filename` 직접 임포트 1건) | 본 Linux 감사 VM에 `panda3d`/`ursina` 미설치 | 동일 커밋 `fb722ef`의 GitHub Actions Runs `52063236755` · `52063234457` (`800 passed, 0 warnings`, `ci_smoke.png`, Windows `VoxelFrontier.exe --self-check OK`, `v0.7.0` 릴리스 ZIP 검증) 실증으로 대체 검증 |
| 실기기 Windows 10 물리 GPU(GLSL 1.30) · OpenAL 오디오 체감 | 원격 Linux VM 및 헤드리스 CI 러너 한계 | 코드/실엔진/프로파일링 검증 완료; 실기기 체감은 `§8 Accepted Risks` 유지 |

---

## 3. Pass 1: Implementation Compliance Findings (`Re-audit #1` + Turn 9 신규)

### 3.1 Turn 8 Pass 1 재감사 결과 (`Re-audit #1`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `IMP-F017` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/game/simulation.py`, `tests/test_turn8_audit_regressions.py` | `simulation.py:1423-1474`에서 `weapon_axe`는 `_is_axe_mine_target()` 및 `not _has_melee_target_in_arc(attack_range, 140°)` 충족 시에만 `_mine_block()` 분기. `fb722ef` 라이브 검증: `wood_axe`/`iron_axe` + 바닥 `GRASS` `target_block` 조합에서 고블린 정상 피격(`HIT=True`, 쿨다운 홀드 중에도 `mining_target=None`), 비전투 `WOOD_LOG` 정상 벌목, 비전투 `STONE` 좌클릭 스윙 유지. | 없음 |
| `IMP-F018` (`Re-audit #1`, `Minor`) | **`Verified`** | `src/voxel_frontier/game/simulation.py`, `src/voxel_frontier/render/world_renderer.py`, `spec.md`, `tests/test_turn8_audit_regressions.py` | `simulation.py:929-936,1505`: 신규 배치 모닥불 `activated=False` 초기화; 1차 `F` 시 점화(`activated=True`, `+20 HP`, `toast.campfire_healed`), 2차 `F` 시 `healed=False` (`toast.campfire_set`); `world_renderer.py:761,784-809,1687` 불꽃/광원 토글 정상. | 비차단 `Info`: `simulation.py:1510-1511` / `lifestyle.py:198`가 미점화 모닥불 배치 직후 `respawn_anchor` 지정 및 `+2.2 HP/s` 온기 회복을 즉시 부여함(`§7 Info` 기록) |
| `IMP-F019` (`Re-audit #1`, `Minor`) | **`Verified`** | `spec.md`, `designs.md`, `BUILD_GUIDE.md`, `README.md`, 외 6개 문서 | `spec.md:34,59,81,82,176`, `designs.md:9,56,190,244`, `BUILD_GUIDE.md:35`, `README.md:16`에서 활성 명세/가이드의 잔여 `SYNTH_VERSION=2` · 피치 `38°` `0`건 확인(이력성 M3 v0.5.0 로그 제외). 10개 활성 문서 상단 버전 배너 모두 `v0.7.0` 동기화. | `BUILD_GUIDE.md:94,119-120`의 릴리스 태그 예시는 `v0.6.0` 잔존(`IMP-F022`로 신규 추적) |

### 3.2 Pass 1 신규 Findings

#### [IMP-F020] 새벽 직전(`tod=0.8998`) 안전지대 이탈 시 야간 습격 무임승차 방지 규칙 우회 (`crystal_shard`·`ration`·`raids_survived` 공짜 획득)

- **Pass:** Implementation
- **Pattern:** `IMP-001` (Anti-Freeride Contract Bypass / Spec Violation)
- **Area:** 야간 습격 트리거 및 안전지대 대피 판정 (`src/voxel_frontier/game/bosses.py`, `spec.md`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `spec.md:287`은 안전지대 대피 또는 여관 아침 스킵을 통한 야간 습격 무임승차(공짜 생존 횟수·무피해 보상)를 차단하도록 규정합니다. 그러나 `handle_day_cycle_events()`(`bosses.py:497-503`)는 플레이어가 `NIGHT` 진입 시점에 안전지대 안에 있으면 `raid_spawned_today = False`와 `_raid_sheltered_in_safe_zone = False`로 초기화한 채 대피 이력을 기록하지 않습니다. 따라서 플레이어가 밤 시간의 `99.8%`(`tod 0.65..0.899`)를 안전지대에서 보낸 뒤 새벽(`0.90`) 직전 `tod = 0.8998`에 안전지대 경계 밖으로 한 발만 나가면, 1틱 뒤 습격자가 14–21m 외곽에 스폰되고 바로 다음 틱(`0.90008`) 새벽이 도래해 습격자가 전투 없이 철수하면서 `raids_survived += 1`과 `grant_dawn_flawless_bonus`(`+60 XP`, `ration`, `crystal_shard`, 마일스톤)를 전부 지급합니다.
- **Evidence:**
  - `src/voxel_frontier/game/bosses.py:497-503, 545-558`:
    ```python
    if raid_trigger:
        if not _is_finite_vec3(p.pos) or _is_in_safe_zone(sim, p.pos.x, p.pos.z):
            sim.clock.raid_active = False
            sim.clock.raid_spawned_today = False
            sim._raid_sheltered_in_safe_zone = False
        else:
            sim._raid_sheltered_in_safe_zone = False
            ...
    if dawn_trigger:
        ...
        if (was_raid_active or was_raid_spawned) and not sheltered:
            p.raids_survived += 1
            if pre_raid_damage == 0.0:
                grant_dawn_flawless_bonus(sim, events)
    ```
  - **독립 재현 결과 (`seed=101`, `day=2`):**
    1. `start_city` 중앙에서 `tod=0.6499` → `sim.step(0.05)` 실행: `raid_active=False, raid_spawned_today=False, sheltered=False`.
    2. `tod=0.8998`로 진행 후 안전지대 외곽 `safe_radius + 1.5`로 1.5m 이동, `sim.step(0.05)` 3틱 실행:
       - `tick 0` (`tod=0.89994`, `NIGHT`): `events=['raid_start', 'toast']`
       - `tick 1` (`tod=0.90008`, `DAWN`): `events=['toast', 'level_up', 'toast', 'milestone_completed', 'toast']`
    3. 결과: **`raids_survived == 1`, `crystal_shard == 1`, `ration == 1`, `xp == 100`** (전투 `0`초로 무피해 보상·마일스톤 획득).
- **Expected:** 야간(`DayPhase.NIGHT`) 중 안전지대에 머물러 습격이 억제/지연되었거나, 습격이 새벽 직전 최소 교전 시간(예: 잔여 야간 시간 기준) 미만으로 발동된 경우에는 새벽 생존 횟수(`raids_survived`) 및 무피해 보상(`grant_dawn_flawless_bonus`)이 지급되어서는 안 됩니다.
- **Actual:** 밤새 안전지대에 숨어 있다가 새벽 `0.07s` 전에 경계 밖으로 나오면 매일 밤 확정적으로 무료 `crystal_shard`, `ration`, `+60 XP`, `raids_survived`를 파밍할 수 있습니다.
- **Impact:** `v0.7.0`의 핵심 밸런스 방어선(안전지대 야간 습격 무임승차 차단, `spec.md:287`)을 100% 무력화하는 확정 게임플레이 익스플로잇.
- **Suggested Fix:** (1) `DayPhase.NIGHT` 진입 시점(또는 야간 중) 안전지대 내부에 있어 습격이 유예된 경우 `_raid_sheltered_in_safe_zone = True`를 유지하고(이후 외곽으로 나가 습격이 늦게 스폰되어도 해당 야간 내 대피 플래그를 리셋하지 않음), (2) 추가로 `dawn_trigger` 보상 조건에 최소 습격 교전/유지 시간(또는 새벽 임박 시 신규 습격 스폰 자체 생략, 예: `time_of_day >= 0.87` 시 유예 습격 스폰 차단)을 적용하세요.
- **Re-audit Method:** `day=2, tod=0.6499` 안전지대 대피 → `tod=0.8998` 경계 이탈 → `DAWN` 전환 시 `raids_survived == 0`, `crystal_shard == 0`임을 검증하는 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** `XPF-F007` 연동.

---

#### [IMP-F021] 도로변 여관(`inn`) 고정 북서 건물의 북/서쪽 진입로 차단(`70%`/`65%`) 및 `start_city:signpost_approach` 보호 풋프린트 외곽 배치

- **Pass:** Implementation
- **Pattern:** `IMP-001` (Settlement Layout & Block Protection Contract Gap)
- **Area:** 거점 건축 스탬핑 및 블록 보호 경계 (`src/voxel_frontier/world/settlements.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:**
  1. **도로변 여관 입구 벽 충돌 (`world/settlements.py:2254-2263, 2269, 2952`):** `_stamp_settlement()`가 여관(`kind == "inn"`) 본채를 항상 북서(`dx in [-4..0], dz in [-4..-1]`)에 3블록 고체 뒷벽(`back_north=True` at `dz=-4`, `back_west=True` at `dx=-4`)으로 고정 배치하고 `L2269`에서 여관의 중앙 십자 도로 헤드룸 정리를 생략하는 반면, `L2952` `_settlement_gate_facing()`은 주 도로 방향에 따라 북쪽`(cx, cz-5)` 또는 서쪽`(cx-5, cz)`으로 여관 지선을 라우팅합니다. 그 결과 20개 스트레스 시드 중 **북쪽 지선 `14/20`(`70%`)**에서 도로 중앙선과 좌측 차선(2/3 폭)이 3블록 고체 `WOOD_LOG`/`PLANKS` 뒷벽에 정면 충돌하고, **서쪽 지선 `13/20`(`65%`)**에서도 북측 차선이 모서리 기둥에 막힙니다.
  2. **시작 도시 환영 이정표 보호 누락 (`world/settlements.py:284-302, 3034-3042, 3091-3096`):** `start_city:signpost_approach` 시설은 시작 도시 외곽 지선 종점 부근(중심에서 `18.4–21.1`블록)에 배치되지만, `is_protected_block()`은 `abs(ix - center_x) <= footprint_radius (12)` 및 `_bridge_protected_cells`만 보호합니다. 따라서 검증한 **5/5 전 시드(`101, 4242, 1, 7, 42`)**에서 이정표 셀과 받침 조약돌이 `is_protected_block == False` 상태이며, 플레이어가 받침을 채굴해 이정표를 공중 부양시키거나 이정표 위치에 블록을 설치해 3D 모델을 매설할 수 있습니다.
- **Evidence:**
  - **여관 입구 독립 재현 (`seed=4242`, `inn_1`, `inn_2`):**
    - `inn_1`: `center=(82, 16, -34)`, 북쪽 게이트 `(82, 16, -39)` → 진입 1칸 안쪽(`z=-38`) 중앙 `['WOOD_LOG', 'WOOD_LOG', 'WOOD_LOG']`, 좌측 `['PLANKS', 'PLANKS', 'PLANKS']`, 우측 `['AIR', 'AIR', 'AIR']`.
    - `half_width=0.31` 물리 보행 `(82.5, 17.05, -39.5) → +Z`: `z = -38.311`에서 벽에 정지(우측 1칸 틈으로 우회 필요). `inn_2`(`center=(-45, 16, -111)`) 동일 재현.
  - **이정표 보호 누락 독립 재현 (`seed=101, 4242, 1, 7, 42`):**
    - `seed=101` `start_city:signpost_approach` at `(-1, 16, -8)` (`dist=19.31 > footprint_radius=12`), `is_protected_block == False`.
    - 라이브 실행: `iron_pickaxe`로 받침 `(-1, 15, -8)` 채굴 → `COBBLESTONE → AIR`; `(-1, 16, -8)`에 `cobblestone` 배치 → `sign_cell == COBBLESTONE`.
- **Expected:** 도로변 여관 지선은 건물 뒷벽이 없는 남/동쪽 마당 입구로 연결되거나(또는 입구 방향에 맞춰 본채를 회전/개방해) 3폭 진입로가 막힘없이 마당으로 열려야 하며, `start_city:signpost_approach` 셀과 지지 받침(`sign_y`, `sign_y+1`, `sign_y+2`)은 `is_protected_block()` 보호 대상에 포함되어야 합니다.
- **Actual:** 대부분의 도로변 여관 북쪽 지선이 건물 뒷벽에 부딪히고, 시작 도시 환영 이정표는 전 시드에서 파괴/매설이 가능합니다.
- **Impact:** 랜드마크/거점 접근 동선의 시각·조작 완성도 저하 및 `spec.md:287` 거점 시설 보호 경계 누락(단, 여관은 우측 1칸 틈으로 진입 가능하여 소프트락은 아님).
- **Suggested Fix:** (1) `_stamp_settlement()` 또는 여관 지선 라우팅(`L2952`)에서 여관 지선 방향에 맞춰 본채를 반대편 모서리에 배치하거나 항상 개방된 남/동쪽 게이트로 진입하도록 정렬하고, (2) `SettlementPlan`에 시설별 보호 셀(특히 외부 `start_city:signpost_approach`의 `(sign_x, sign_y..sign_y+2, sign_z)`)을 `_bridge_protected_cells` 또는 별도 `_facility_protected_cells`에 등록해 `is_protected_block()`이 `True`를 반환하도록 보강하세요.
- **Re-audit Method:** 20개 시드 전 여관 지선 입구 3차선 헤드룸(`dy=1..3` `AIR`) 검증 및 5개 시드 전 `start_city:signpost_approach` 셀/받침 `is_protected_block == True` 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

#### [IMP-F022] `BUILD_GUIDE.md` 잔여 `v0.6.0` 릴리스 태그 명령 및 `hud.py` `show_storage`/`show_waypoint` `_click_kw()` 누락

- **Pass:** Implementation
- **Pattern:** `IMP-004` (Documentation Sync Drift & Contract Parity Gap)
- **Area:** 릴리스 문서 및 HUD 모달 버튼 바인딩 (`BUILD_GUIDE.md`, `src/voxel_frontier/render/hud.py`, `SECURITY.md`, `IMPLEMENTATION_SUMMARY.md`, `CHANGELOG.md`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:**
  1. `BUILD_GUIDE.md` 상단은 `0.7.0`으로 갱신되었으나, GitLab/GitHub 릴리스 태그 푸시 예시(`BUILD_GUIDE.md:94, 119-120`)에 여전히 `git tag v0.6.0` / `git push origin v0.6.0`이 남아 있습니다. 이를 그대로 실행하면 `.github/workflows/windows-release.yml:128` 및 `.gitlab-ci.yml:56,75`의 `pyproject.toml == 0.7.0` 버전 일치 검증에서 실패합니다.
  2. `SECURITY.md:79`, `IMPLEMENTATION_SUMMARY.md:61`, `CHANGELOG.md:38`은 "전 모달 `_click_kw()` Ursina 8.3 호환"을 명시하지만, `hud.py:1956`(`show_storage` 닫기 `X` 버튼)과 `hud.py:2035`(`show_waypoint` 닫기 `X` 버튼)은 `_click_kw(...)` 대신 원시 `on_click=self.on_resume`을 직접 전달합니다.
- **Evidence:**
  - `BUILD_GUIDE.md:94`: `git tag v0.6.0`; `BUILD_GUIDE.md:119-120`: `git tag v0.6.0` / `git push origin v0.6.0`.
  - `src/voxel_frontier/render/hud.py:1956, 2035`: `Button(..., on_click=self.on_resume)` (`show_shop`/`show_portal`/`show_inn`은 `**_click_kw(...)` 사용).
  - **독립 재현 결과 (엄격 Ursina 8.3 `Button` 스텁, `hud.on_resume = None`):** `show_shop`/`show_portal`/`show_inn` → `OK`; `show_storage` & `show_waypoint` → **`TypeError: Ursina 8.3 Button rejects on_click=None`**. (실제 `VoxelFrontierApp`에서는 `self.resume_playing`이 바인딩되므로 런타임 크래시는 없으나 문서 계약과 불일치.)
- **Expected:** `BUILD_GUIDE.md`의 릴리스 태그 예시는 현행 버전(`v0.7.0` 또는 `vX.Y.Z` 플레이스홀더)과 일치해야 하며, `hud.py`의 모든 모달 버튼은 문서 주장대로 `_click_kw()`를 일관되게 사용해야 합니다.
- **Actual:** `BUILD_GUIDE.md`에 `v0.6.0`이 잔존하고, `show_storage`/`show_waypoint` 닫기 버튼 2곳이 `_click_kw()`를 누락합니다.
- **Impact:** 가이드 명령 복사 실행 시 CI 태그 검증 실패 및 `SECURITY.md`의 "전 모달 `_click_kw()`" 주장과의 계약 불일치.
- **Suggested Fix:** `BUILD_GUIDE.md:94,119-120`을 `v0.7.0`(또는 다음 릴리스 버전에 맞춘 동기화)으로 수정하고, `hud.py:1956, 2035`를 `**_click_kw(getattr(self, "on_resume", None))`로 교체하세요.
- **Re-audit Method:** `rg "v0\.6\.0" BUILD_GUIDE.md` `0`건 확인 및 엄격 `Button`(`on_click=None` 거부) 환경에서 전 모달(`show_storage`, `show_waypoint`, `show_shop`, `show_portal`, `show_inn`, `show_dead`, `show_paused`, `show_inventory`) 무예외 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

## 4. Pass 2: Debug / Engineering Quality Findings (`Re-audit #1` + Turn 9 신규)

### 4.1 Turn 8 Pass 2 재감사 결과 (`Re-audit #1`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `DBG-F023` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/game/simulation.py`, `src/voxel_frontier/game/lifestyle.py`, `tests/test_turn8_audit_regressions.py` | `simulation.py:1507,1528,1546-1547` 구조물 배치/철거 직후 즉시 `_invalidate_step_caches()` 호출 및 `lifestyle.py:172-174` `p.hp = min(p.hp, max_hp)` 안전 클램프. `fb722ef` 라이브 검증: `step()` 내 `crystal_pedestal`(`135→120`)·`forest_pedestal`(`120→100`) 철거 시 동일 틱 클램프 및 재배치 즉시 반영. | 없음 |
| `DBG-F024` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/game/lifestyle.py`, `tests/test_turn8_audit_regressions.py` | `lifestyle.py:421-440,519-526`: `find_nearby_water(6.5)`가 실제 실수 중심 거리 `hypot(cx-p.x, cz-p.z) <= 6.5` 사용(`< 6.8` 취소 상한). 40-오프셋 경계 스윕(`31`회 투척, 자가 취소 `0`건) 및 동일 틱 유지 확인. | 없음 |
| `DBG-F025` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/game/bosses.py`, `tests/test_turn8_audit_regressions.py` | `bosses.py:497-544`: 16회 외곽 + 6반경 건조/비안전지대 재시도, 실제 `spawned_count` 기준 `RAID_START` 발행 및 `spawned_count == 0` 시 습격 취소. `seed=1..20` × `day in (1,2,3,5,8)` (`seed=13, day=1` 포함) **`560/560` (100.0%, 빈 습격 `0`건)** 및 `start_city` 외곽 5시드 `5/5` (`0` 안전지대 침범) 확인. | `v0.7.0`에서 추가된 안전지대 유예 분기가 새벽 직전 우회(`IMP-F020`)를 유발함 |
| `DBG-F026` (`Re-audit #1`, `Minor`) | **`Verified`** | `src/voxel_frontier/game/landmarks.py`, `src/voxel_frontier/game/transport.py`, `tests/test_turn8_audit_regressions.py` | `landmarks.py:121,214` 명시적 `hp=40, max_hp=40`(횃불) · `hp=180, max_hp=180`(상자) — 5개 시드 불일치 `0`건. `transport.py:763-765` 공용 `_teleport_player_to()`가 `update_loaded_chunks` + `_populate_chunk_landmarks`를 `collides_aabb` 이전에 선실행(미로드 청크 `(17,11)` 웨이포인트 및 `start_city → village_1` 포탈 모두 정상 프리로드). | 없음 |
| `DBG-F027` (`Re-audit #1`, `Minor`) | **`Verified`** | `src/voxel_frontier/game/transport.py`, `tests/test_turn8_audit_regressions.py` | `transport.py:320-345,408-436,508-522`: `_has_rowboat_clearance(water_y+1..+2)` 및 `_has_minecart_clearance(rail_y..+1)` 적용. 석벽 내부 배치 거부, `v0.7.0` `y+3` 아치형 `BRIDGE_PLANK` 하부 정상 통항, `stone_wall` 앞 정지(`x=7.87 < 8.0`) 확인. | 없음 |
| `DBG-F028` (`Re-audit #1`, `Minor`) | **`Verified`** | `src/voxel_frontier/game/crafting.py`, `src/voxel_frontier/game/bosses.py`, `tests/test_turn8_audit_regressions.py` | `crafting.py:157-167` 스냅샷 롤백(`fb722ef` 무변경, 200회 퍼징 `160`건 `inv_full`에서 슬롯 변형 `0`건); `bosses.py:1075,1084,1127,1136,1178` 3대 보스 AoE·2페이즈 충격파 `dy_p <= 3.5` 유지(`dy=3.51` 차단 확인). | 없음 |

### 4.2 Pass 2 신규 Findings

#### [DBG-F029] 포털/웨이포인트 이동 후 언로드 청크 포탑·함정·투사체 스래싱(**30틱 30회 청크 재생성**) 및 벽 관통 원격 AFK 보스 처치

- **Pass:** Debug
- **Pattern:** `DBG-001` (Unloaded-Chunk Thrashing & Frozen-Entity Combat Exploit)
- **Area:** 방어 포탑·함정 및 투사체 틱 업데이트 (`src/voxel_frontier/game/defense.py`, `src/voxel_frontier/game/bosses.py`, `src/voxel_frontier/game/simulation.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `v0.7.0` 무료 포탈(`teleport_to_portal`, 200m+ 장거리 순간이동)이나 웨이포인트 이동으로 플레이어가 전투 지역을 떠나면 해당 청크가 즉시 언로드됩니다. `update_monsters()`(`bosses.py:657`)는 언로드 청크의 몬스터/보스를 동결해 시뮬레이션에서 건너뛰지만:
  1. `update_turrets()`(`defense.py:160-213`)와 `update_traps()`(`defense.py:216-253`)는 구조물/몬스터의 `world.is_chunk_loaded_at()`을 검사하지 않고 원격 언로드 청크에서도 계속 작동합니다. 게다가 `has_turret_los()`는 로드 전용 `raycast_voxel()`(`get_block_if_loaded` → 미로드 시 `AIR`)을 호출하므로 언로드된 청크의 **4블록 두께 고체 석벽을 투시(X-ray LOS)**해 동결된 보스를 원격으로 사격·함정 처치합니다(`BOSS_DEFEATED` + `defeated_bosses` 획득).
  2. `update_projectiles()`(`bosses.py:1563-1688`)는 `L1626`(`sim.world.is_water`), `L1657`(`sim.world.is_solid`), `L1687`(`sim.world.get_block`)에서 로드 전용 메서드가 아닌 `ensure_chunk()` 트리거 메서드를 호출합니다. 포탈 이동 직후 비행 중이던 투사체나 원격 포탑 화살이 언로드 청크를 매 틱 강제 재생성하고, 같은 틱의 `simulation.py:1061` `update_loaded_chunks()`가 이를 즉시 다시 언로드하는 심각한 **청크 재생성 스래싱 루프**가 발생합니다.
- **Evidence:**
  - `src/voxel_frontier/game/defense.py:160-213, 216-253` (로드 청크 검사 부재), `src/voxel_frontier/game/bosses.py:657` (`is_chunk_loaded_at`으로 몬스터만 동결), `bosses.py:1626,1657,1687` (`is_water`/`is_solid`/`get_block` → `ensure_chunk()`).
  - **독립 재현 결과 (`seed=101`, `start_city` 외곽 → `city_1` 포탈 이동):**
    - **원격 AFK 보스 처치:** `arrow_turret` + `spike_trap` 옆에 `mountain_golem_boss`(`hp=60`) 배치 후 `city_1` 포탈 이동(`loaded_after_portal=False`) → 150틱 경과 후 `boss_alive=False`, **`defeated=['mountain_golem_boss']`**, 언로드 청크 재로드 발생.
    - **벽 관통 X-ray LOS:** 포탑과 보스 사이에 4블록 고체 `STONE` 벽 배치 시 로드 상태 `has_turret_los == False` → `city_1` 포탈 이동 직후 언로드 상태 **`has_turret_los == True`**로 반전, 150틱 동안 **`reloads=12`회** 청크 강제 재생성.
    - **비행 중 투사체 스래싱:** 플레이어 투사체 1발 비행 중 `city_1` 포탈 이동 → **30틱 동안 `reloads=30`회** (매 틱 1회 전체 청크 생성+언로드 반복, ~`45 ms/tick` 프레임 정지).
- **Expected:** 언로드 청크의 포탑과 함정은 몬스터와 동일하게 시뮬레이션을 일시 정지(또는 스킵)해야 하며, `update_projectiles()`는 `is_chunk_loaded_at()` 미충족 시 투사체를 안전하게 제거(또는 정지)하고 `get_block_if_loaded`/`is_solid_if_loaded`만 사용해 `ensure_chunk()`를 절대 호출하지 않아야 합니다.
- **Actual:** 포탈로 200m 도주하면 보스는 얼어붙은 채 벽 너머 포탑과 함정에 원격 처치되며, 비행 중이던 투사체는 소멸할 때까지 매 프레임 언로드 청크를 강제 생성·폐기합니다.
- **Impact:** 보스전 무력화(AFK 원격 보스 킬 익스플로잇) 및 `v0.7.0` 포탈 이동 직후 Windows 10에서 ~`45 ms/tick` 심각한 프레임 드랍 유발.
- **Suggested Fix:** (1) `defense.py:update_turrets()`·`update_traps()`에서 구조물 `(st.x+0.5, st.z+0.5)`과 대상 몹 `(mob.pos.x, mob.pos.z)`의 `sim.world.is_chunk_loaded_at()`이 `False`이면 스킵하고, (2) `bosses.py:update_projectiles()`에서 `not sim.world.is_chunk_loaded_at(proj.pos.x, proj.pos.z)`이면 투사체를 정리(`remove`)하고 수면/고체/재질 조회를 `*_if_loaded` 계열로 교체하며(또는 `_teleport_player_to()`에서 원거리 투사체 정리), `ensure_chunk()` 호출을 원천 차단하세요.
- **Re-audit Method:** 포탑/함정/보스 + 비행 중 투사체 상태에서 `start_city → city_1` 포탈 이동 후 150틱 동안 `ensure_chunk` 언로드 재로드 `0`회, 보스 HP 무변동, 벽 관통 LOS `False` 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** `XPF-F007` 연동.

---

#### [DBG-F030] 사망 틱 자동저장/재로드 및 `teleport_to_waypoint` `GameMode`/`hp<=0` 미검증으로 `0 HP` 이중 사망 페널티·2차 35% 드랍

- **Pass:** Debug
- **Pattern:** `DBG-002` (Dead-State Invariant Violation / Double Death Penalty)
- **Area:** 세이브 복원, 사망 틱 자동저장 및 웨이포인트/상점/포탈 사망 가드 (`src/voxel_frontier/game/persistence.py`, `src/voxel_frontier/app.py`, `src/voxel_frontier/game/transport.py`, `src/voxel_frontier/game/settlements_runtime.py`, `src/voxel_frontier/game/economy.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:**
  1. **사망 틱 자동저장 → 재로드 시 2차 사망 페널티 (`app.py:1734-1760`, `persistence.py:585, 689`):** `app.py:update()`에서 `sim.step()`이 플레이어를 사망 처리(`sim.mode = GameMode.DEAD`, `hp = 0.0`, 1차 35% 인벤토리 드랍 + 묘비 1개 생성)한 직후, 같은 프레임의 `L1759` `if not getattr(self, "no_save", True) and sim.should_autosave(): self.manual_save()`가 여전히 실행됩니다(`_autosave_timer >= 60.0`인 사망 틱에서 자연 발생). 이렇게 `hp == 0.0`으로 저장된 세이브를 다시 불러오면 `persistence.py:585` `restore_snapshot()`이 `sim.mode = GameMode.PLAYING`으로 강제 설정하고 `L689`에서 `sim.player.hp == 0.0`을 유지하므로, 로드 후 첫 `step()`에서 `_handle_player_death()`가 **두 번째로 실행되어 잔여 인벤토리의 35%를 추가로 드랍하고 두 번째 묘비를 생성**합니다.
  2. **`teleport_to_waypoint` 사망/모달 가드 부재 (`transport.py:817, 829-851`):** `teleport_to_waypoint()`에 `sim.mode` 및 `sim.player.hp <= 0` 검사가 없으며, 내부 `_teleport_player_to()`(`L817`)가 `sim.mode = GameMode.PLAYING`을 강제합니다. 따라서 `GameMode.DEAD` 상태에서 호출 시 `hp == 0.0`인 채로 `PLAYING`으로 부활해 다음 틱에 동일하게 2차 사망·2차 35% 드랍을 유발합니다.
  3. **연관 `hp <= 0` 가드 비일관성 (`Minor`):** `rest_at_inn()`(`settlements_runtime.py:513`)은 `hp <= 0.0`을 차단하지만, `teleport_to_portal()`(`settlements_runtime.py:434`) 및 `shop_buy()`/`shop_sell()`(`economy.py:304, 352`)은 `mode == PLAYING`일 때 `hp == 0.0` 호출을 허용합니다.
- **Evidence:**
  - `src/voxel_frontier/app.py:1734-1760` (`L1735` `self.mode = GameMode.DEAD` 설정 이후에도 `L1759` `sim.should_autosave()` → `manual_save()` 실행; 단, `hud.py:1656` `show_dead`는 부활 버튼만 노출하므로 UI 타이틀 복귀는 불가하나 60초 자동저장 틱 사망 시 자연 트리거됨).
  - `src/voxel_frontier/game/persistence.py:585, 689`, `src/voxel_frontier/game/transport.py:817, 829-851`.
  - **독립 재현 결과 (`seed=101`, `cobblestone=100`):**
    - 1차 사망 후: `mode=GameMode.DEAD, hp=0.0, gravestones=1, cobblestone=66`.
    - **경로 A (스냅샷 재로드):** `sim2 = SimulationEngine(meta, snapshot=sim.export_snapshot())` → `sim2.mode == GameMode.PLAYING, sim2.player.hp == 0.0` → 1틱 후 `mode=DEAD`, **`gravestones=2`, `cobblestone=44`**.
    - **경로 B (`DEAD` 중 `teleport_to_waypoint`):** `sim.teleport_to_waypoint("wp1")` → **`ok=True, mode=GameMode.PLAYING, hp=0.0`** → 1틱 후 **`gravestones=2`, `cobblestone=44`**.
    - **연관 가드 확인:** `hp=0.0, mode=PLAYING`에서 `shop_buy=True, shop_sell=True, teleport_to_portal=True`.
- **Expected:** `DEAD` 상태에서는 자동저장이 실행되지 않거나(또는 `restore_snapshot()`이 `hp <= 0.0` 복원 시 `GameMode.DEAD`로 복원해 2차 사망 처리 없이 부활 모달만 표시), `teleport_to_waypoint()`·`teleport_to_portal()`·`shop_buy()`·`shop_sell()` 모두 `sim.mode`와 `sim.player.hp > 0.0`을 일관되게 검증해야 합니다.
- **Actual:** 사망 틱 자동저장 후 재로드하거나 `DEAD` 중 `teleport_to_waypoint` 호출 시 플레이어가 이미 1차 사망 페널티를 치른 상태에서 2차 사망·2차 35% 아이템 소실을 겪습니다.
- **Impact:** 정상 플레이 중 60초 자동저장 틱과 사망이 겹친 뒤 재접속할 경우 영구적인 2중 아이템 손실 및 시뮬레이션 사망 상태 불변식 파괴.
- **Suggested Fix:** (1) `persistence.py:restore_snapshot()`에서 최종 `sim.player.hp <= 0.0`이면 `sim.mode = GameMode.DEAD`로 복원(그리고 `app.py:load_world`가 `sim.mode == GameMode.DEAD`이면 `show_dead(sim)` 표시; 또는 `app.py:1759`에서 `sim.mode == GameMode.PLAYING`일 때만 자동저장), (2) `transport.py:teleport_to_waypoint()`에 `if sim.mode not in (GameMode.PLAYING, GameMode.WAYPOINT) or not _is_finite_real(sim.player.hp) or float(sim.player.hp) <= 0.0:` 가드 추가, (3) `settlements_runtime.py:434` 및 `economy.py:304,352`에도 `hp <= 0.0` 가드를 `rest_at_inn`과 동일하게 통일하세요.
- **Re-audit Method:** 1차 사망 → 스냅샷 저장·재로드 → 10틱 진행 시 `gravestones == 1` 및 인벤토리 변동 `0` 확인, `DEAD`/`hp=0`에서 `teleport_to_waypoint`/`teleport_to_portal`/`shop_buy`/`shop_sell` 모두 `ok=False` 거부 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** `XPF-F007` 연동.

---

#### [DBG-F031] `start_city` 진입 지선/다리(`spur:start_city:spawn`)가 강 한가운데에서 절단(`seed=42, 2, 77`) 또는 수면/절벽 종결(`9/20` 시드)

- **Pass:** Debug
- **Pattern:** `DBG-001` (Broken Approach Bridge / Geometry Discontinuity)
- **Area:** 시작 도시 진입 지선 및 교량 생성 (`src/voxel_frontier/world/settlements.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `world/settlements.py:2846-2939`는 `start_city`에서 스폰 보호 구역(`SPAWN_SANCTUARY_MIN_Z = -5`, `L45`) 외곽까지 플레이어를 안내하는 `spur:start_city:spawn`을 생성합니다. 그러나 `L2850-2858`이 북쪽 진입 후보를 `tz <= SPAWN_SANCTUARY_MIN_Z - 2` (`z <= -7`)로 과도하게 제한해 건조 강둑인 `z = -6`을 후보에서 원천 배제합니다. `z <= -7` 후보가 전부 강물인 시드에서는 `L2890-2905`가 수중 좌표 `(base_tx, base_tz)`로 폴백하고 `L2938` `allow_wet_end=not picked_dry`가 `_grade_and_bridge()`(`L1341, 1386, 1396-1398`)의 끝점 교량 절단을 허용해 **`y=17` 높이의 `BRIDGE_PLANK` 다리가 강 한가운데 `z=-8`에서 허공에 뚝 끊기는 미완성 다리**가 생성됩니다.
- **Evidence:**
  - `src/voxel_frontier/world/settlements.py:2850-2858, 2890-2905, 2930-2939, 1341, 1386, 1396-1398`.
  - **독립 재현 결과:**
    - `seed=42`: `spur:start_city:spawn` 종점 `(2, 17, -8)` `kind=bridge`, `blk=BRIDGE_PLANK`, 바로 아래 `(2, 14, -8) == WATER`, 바로 앞 `(2, 14, -7) == WATER` (`surf_y=14`), 건조 강둑은 `(2, 16, -6) == GRASS`.
    - `seed=2`: 종점 `(-2, 17, -8)` `BRIDGE_PLANK` 위, `( -2, 14, -7) == WATER` (`surf_y=12`), 강둑 `z=-6` `GRASS`.
    - `seed=77`: 종점 `(5, 17, -8)` `BRIDGE_PLANK` 위, `z=-7..-6` 2칸 수면 간극.
    - `seed=9999`: 건조 도로 종점 `(1, 15, -8)` `COBBLESTONE`이 `z=-7` 강물(`WATER`) 2블록 낙차 앞에서 종결 (`20`개 스트레스 시드 중 `9/20`이 수면/절벽 종결, `3/20`이 강 한가운데 절단 다리).
    - **실제 물리 보행 (`seed=42`, `half_width=0.31`, `step_query=p.is_road_step`):** 건조 강둑 `(2.5, 17.05, -5.5)`에서 시작 도시(`-Z`) 방향으로 보행 시 `z=-7` 강물(`y=14.0`, `WATER`)로 추락해 `y=17` 다리 밑을 헤엄쳐 지나감(`end=(2.500, 14.000, -10.689)`); 물속에서 블록 설치 없이는 `y=18.0` 다리 상판으로 올라갈 수 없음.
- **Expected:** `start_city` 진입 지선은 스폰 안전 구역(`z=-5` 또는 동/서/남 건조 경계)의 건조 지면까지 끊김 없이(`|dy| <= 1`, 강을 건너면 반대편 강둑에 완전 접지) 연결되어 플레이어가 첫 60초 안에 걸어서 시작 도시로 진입할 수 있어야 합니다(`spec.md:286`).
- **Actual:** 대표 시드 `seed=42`를 포함한 15% 시드에서 다리가 강 한가운데에서 허공에 끊기고, 45%(`9/20`) 시드에서 진입로 끝이 강물/절벽에 면합니다.
- **Impact:** 신규 플레이어가 스폰 직후 마주하는 `v0.7.0` 대표 온보딩 경로(시작 도시 진입로·다리)가 시각적·물리적으로 파손되어 게임 첫인상과 보행 계약을 훼손함.
- **Suggested Fix:** `world/settlements.py:2846-2939`에서 (1) `z = SPAWN_SANCTUARY_MIN_Z - 1` (`-6`) 건조 강둑을 허용하거나 `SPAWN_SANCTUARY` 4변 외곽 전체에서 강을 완전히 건넌 건조 종점(`h >= SEA_LEVEL` 및 스폰 측 인접 1칸도 건조 지면)을 탐색하고, (2) 진입 지선에서 `allow_wet_end=True` 미완성 허공 다리 생성을 제거하며, (3) `start_city:signpost_approach`가 항상 그 건조 접지 종점 옆에 배치되도록 정렬하세요.
- **Re-audit Method:** `seed=42, 2, 77, 9999, 777` 포함 20개 시드 전수에서 `spur:start_city:spawn` 종점이 건조 지면(`not WATER`)에 접지하고, 스폰 측 인접 건조 지면에서 시작 도시 광장까지 `move_and_collide_detailed` 물리 보행이 물 추락 없이 100% 완주됨을 검증하는 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** `XPF-F007` 연동.

---

#### [DBG-F032] 인접 주행 가능 도로/다리 차선 간 `2~6`블록 수직 절벽 (`spec.md:286` `|dy| <= 1` 위반, `19/20` 시드)

- **Pass:** Debug
- **Pattern:** `DBG-001` (Missing 2D 1-Lipschitz Constraint on Multi-Lane Road/Bridge Decks)
- **Area:** 도로·다리 3폭 상판 고도 합성 (`src/voxel_frontier/world/settlements.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `spec.md:286`은 모든 도로·다리가 `|dy| <= 1` 연속 경사를 유지해 플레이어가 자동 스텝업(`is_road_step`)으로 막힘없이 주행할 수 있음을 계약합니다. 그러나 `_prepare_deck_maps_and_finalize_piers()`(`world/settlements.py:2454-2467`)는 3폭 도로의 측면 차선(`off in (-1, 1)`) 고도를 `top_deck_xz[(wx, wz)] = max(prev_y, deck_y)`로만 누적하며 2D 4-인접 셀 간 1-Lipschitz(`|dy| <= 1`) 제약을 전혀 검증·평활화하지 않습니다. 또한 `_align_intersecting_roads()`(`L2290-2377`)는 1D 중심선 교차 셀만 정렬하고 서로 다른 두 도로의 측면 차선이 4-인접하는 경우를 무시합니다. 그 결과 굽은 오르막 교량이나 교차/근접 도로에서 **높이 차 `dy = 2..6`블록의 수직 벽**이 주행 차선 한가운데 발생합니다.
- **Evidence:**
  - `src/voxel_frontier/world/settlements.py:2454-2467, 2290-2377`.
  - **독립 재현 결과 (`5/6` 기본 시드, `19/20` = `95%` 스트레스 시드 발생):**
    - `seed=1` (`road:village_2:city_1` 교량 좌측 차선): `(-73, 21, 106) == BRIDGE_PLANK` 인접 셀 `(-73, 24, 107) == BRIDGE_PLANK` (**`dy = 3` 수직 벽**, 노출 `WOOD_LOG` 교각 `y=22..23` + `BRIDGE_PLANK` `y=24`). `half_width=0.31` 물리 보행 `(-72.5, 22.05, 104.5) → +Z` 실행 시 **`z = 106.689, y = 22.000`에서 완전 정지**.
    - `seed=4242` (`road:start_city:village_2` 대각 교량 출구): `(9, 17, -94) == BRIDGE_PLANK` 인접 `(10, 15, -94) == COBBLESTONE` (**`dy = 2`**). 물리 보행 `(10.5, 16.05, -93.5) → -X` 실행 시 **`x = 10.311, y = 16.000`에서 정지** (`4242` 전역 `28`건 발생).
    - `seed=3` (인접 도로 측면 차선 충돌): `(-64, 16, -23)` (`road`, `COBBLESTONE`) ↔ `(-64, 22, -22)` (`road`, `SLATE_STONE`) — **`dy = 6` 수직 절벽**.
- **Expected:** 4-인접한 모든 도로/다리 주행 가능 셀 `(x, z)` ↔ `(nx, nz)`는 `abs(top_deck_xz[x, z] - top_deck_xz[nx, nz]) <= 1` (교량/도로 고가 교차가 아닌 동일 평면 연결 차선)을 만족해야 합니다.
- **Actual:** `95%`의 월드 시드에서 도로·교량 차선 내부 및 합류부에 2~6블록 수직 벽이 생성되어 보행이 가로막히고 교각 기둥이 상판 위로 튀어나옵니다.
- **Impact:** `spec.md:286` 도로 `|dy| <= 1` 핵심 계약을 거의 모든 시드(`19/20`)에서 위반하며, 교량 주행 중 차선 막힘 및 시각적 단절을 야기함.
- **Suggested Fix:** `_prepare_deck_maps_and_finalize_piers()`에서 `top_deck_xz` 조립 직후(교각/난간 스탬핑 이전)에 4-인접 주행 셀(`walkable_xz`) 그래프를 대상으로 반복적 2D 1-Lipschitz 완화(예: 비-거점 셀 고도를 인접 셀 `±1` 범위로 수렴시키거나, 급경사 코너·근접 도로 측면 차선을 중심선 고도와 함께 재보간하고 `is_road_step`에 반영)를 적용하고, 교량 턴 구간에서 내측 차선이 급격히 점프하지 않도록 경사 제한을 두세요.
- **Re-audit Method:** `seed=4242, 1, 3, 7, 42, 100, 9999` 포함 20개 시드에서 4-인접한 모든 동일 도로/교량 주행 셀의 `max |dy| <= 1` (전수 `0`건 위반) 및 `seed=1` 교량 좌측 차선 물리 보행 완주 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** `XPF-F007` 연동.

---

#### [DBG-F033] 언로드 청크 NPC 조기 활성화(`48–64m`) 및 `_cached_ground_y` 캐시 오염으로 NPC/정지 탈것 접지 그림자 영구 소실

- **Pass:** Debug
- **Pattern:** `DBG-001` (Missing Loaded-Chunk Guard & Uninvalidated Ground-Height Cache)
- **Area:** NPC/탈것 렌더링 및 접지 그림자 캐시 (`src/voxel_frontier/render/entity_renderer.py`)
- **Severity:** `Minor` *(실측 검토로 교정: `_CAM_FOV_DEFAULT=22.0`/`35.264°` 직교 뷰포트 반폭이 `~19.5m`여서 `48–64m` 언로드 NPC 자체는 일반 줌에서 화면 밖이며, 실질적 플레이어 체감 영향은 도착 후 영구적인 접지 그림자 소실과 불필요한 화면 밖 엔티티 생성으로 `Minor` 분류)*
- **Status:** `Needs Fix`
- **Summary:** `entity_renderer.py:45`의 `_NPC_RENDER_RADIUS = 64.0`은 `LOAD_RADIUS * CHUNK_SIZE = 48.0`을 초과하며, `_sync_npcs()`(`L1476-1479`)는 `world_renderer.py:1561-1564`(`_sync_settlements`)와 달리 `world.is_chunk_loaded_at(nx, nz)`를 검사하지 않습니다. 플레이어가 마을/변경 도시/여관으로 걸어 접근할 때 `48–64m` 구간을 통과하면 미로드 청크의 NPC가 먼저 활성화되면서 `L1519` `_cached_ground_y(("npc", nid), world, nx, ny, nz)`를 호출합니다. `_find_ground_y_below()`(`L236-242`)는 미로드 청크이므로 폴백 `ny - 12.0`을 반환하고, `_cached_ground_y()`(`L485-506`)는 이를 `(id(world), world.edit_version, nx, ny, nz)` 키로 캐시합니다. 이후 플레이어가 가까워져 청크가 로드되어도 `update_loaded_chunks()`는 `world.edit_version`을 증가시키지 않으므로, 정지 NPC(및 동일 패턴의 정지 탈것 `L1799`·드랍 `L2127`)는 플레이어가 3m 앞에 서 있어도 오염된 캐시 `ny - 12.0`을 영구 히트해 접지 그림자가 계속 `enabled = False`(`h=12 > 8.0`)로 남습니다.
- **Evidence:**
  - `src/voxel_frontier/render/entity_renderer.py:45, 236-242, 485-506, 1476-1479, 1519, 1799, 2127` (대비: `src/voxel_frontier/render/world_renderer.py:1561-1564`는 `(fcx, fcz) not in chunks` 스킵 적용).
  - **독립 재현 결과 (`seed=42`, `_render_fakes.py`):**
    - 비-`start_city` NPC에 `60m` 거리(`loaded_far=False`)에서 `er.sync()` → `npc_nodes[id].enabled == True`, `_npc_shadows[id].enabled == False`, 캐시 `gy = 5.0` (`ny - 12.0`).
    - `3m`로 접근 후 `update_loaded_chunks()` (`loaded_near=True`) → `er.sync()` 10회 반복 후에도 **`_npc_shadows[id].enabled == False`**, 캐시 `gy == 5.0` 영구 고정.
    - 정지 `VehicleEntity`(`minecart`, `L1799`) 동일 재현: `v_far=False → v_near=False` (`cache gy=5.05` 영구 고정).
- **Expected:** `_sync_npcs()`는 로드된 청크의 NPC만 생성·표시해야 하며(`world.is_chunk_loaded_at(nx, nz)` 가드), `_cached_ground_y()`는 미로드 청크에서 계산된 폴백 값을 캐시하지 않아야 합니다(또는 청크 로드 상태를 캐시 키에 포함).
- **Actual:** 걸어서 도착하는 모든 원거리 마을·도시·여관 NPC와 언로드 청크를 거친 정지 탈것의 접지 그림자가 블록 편집 전까지 영구 소실됩니다.
- **Impact:** 원거리 거점 진입 시 NPC/탈것의 접지감(접지 그림자)이 100% 결정론적으로 누락되고, `48–64m` 구간에서 불필요한 화면 밖 NPC 엔티티가 선행 생성됨.
- **Suggested Fix:** (1) `entity_renderer.py:1476-1479` `_sync_npcs()`에서 `world.is_chunk_loaded_at(nx, nz)`가 `False`인 NPC를 제외(및 언로드 시 정리)하고, (2) `_cached_ground_y()`(`L485-506`)에서 `is_loaded = getattr(world, "is_chunk_loaded_at", None)`가 `False`이면 폴백 값만 반환하고 `cache[key]`에 기록하지 않도록 수정하세요(차량·드랍 일괄 해결).
- **Re-audit Method:** NPC 및 정지 `minecart`를 `60m`(미로드) → `3m`(로드)로 접근시키며 `er.sync()` 호출 시 60m에서 NPC 미생성, 3m에서 `_npc_shadows`/`_vehicle_shadows` 모두 `enabled == True` 및 정상 지면 `gy` 회복 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

#### [DBG-F034] Windows 10 성능: `_refresh_minimap()` 미캐시 `9,216`회 `road_cell_kind()` 루프(`9.14 ms` 스파이크) 및 콜드 `build_settlement_plan()` `601–1,468 ms` 월드 초기화 정지

- **Pass:** Debug
- **Pattern:** `DBG-001` (Hot-Path Uncached Lookup & Redundant Dilation Stall — Win10 Perf)
- **Area:** 미니맵 베이스 재구축 및 절차적 거점 초기 계획 생성 (`src/voxel_frontier/render/hud.py`, `src/voxel_frontier/world/settlements.py`, `src/voxel_frontier/world/generator.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** Turn 7 대비 웜 청크 생성(`44.74 ms/chunk`)·메싱(`30.03 ms/chunk`)·정상 프레임 HUD(`.text` 쓰기 `0`건)는 회귀 없이 우수하나, `v0.7.0`에서 추가된 2개 경로가 프레임 페이싱과 월드 로딩 지연을 유발합니다:
  1. **미니맵 베이스 재구축 스파이크 (`hud.py:3132-3158`):** `_minimap_cache_key` 미스(4블록 이동마다 또는 임의의 블록 설치/파괴로 `delta_fp` 변경 시마다) 발생 시 `32×32` 픽셀 × `3×3` 오프셋 = **`9,216`회** `plan.road_cell_kind(wx+ox, wz+oz)`를 캐시 없이 `try/except` 내부에서 반복 호출합니다. 각 호출이 `_parse_strict_int()` 2회 + 딕셔너리 조회를 수행해, 이미 캐시된 지형 루프(`~0.45 ms`) 대비 **`9.14–12.47 ms`**를 단독 점유합니다(60 FPS 16.67 ms 예산의 ~67–75%).
  2. **콜드 `build_settlement_plan()` 동기 정지 (`world/settlements.py:1988-1999, 1081-1197`, `world/generator.py:25-31, 161`):** 최초 청크 #0 생성 시 동기 호출되는 `build_settlement_plan()`이 `seed=4242`에서 `737.8 ms`, `seed=7`에서 **`1,467.6 ms`** 소요됩니다(초기 49청크 콜드 생성 `2,315 ms → 2,942 ms`, `+27.1%`). 이 중 `_OverlayAccumulator.dilate_no_foliage()`(`L1988-1999`)가 `touched_xz`의 모든 셀마다 `5×5` 루프를 중복 제거 없이 돌아 `_in_sanctuary`/`floor_div_mod`를 ~40만 회 반복 호출하며 단독으로 `~22.4%` (`~162 ms`)를 소비합니다.
- **Evidence:**
  - `src/voxel_frontier/render/hud.py:3132-3158`, `src/voxel_frontier/world/settlements.py:313-319, 1988-1999, 1081-1197`.
  - **독립 재현 결과:**
    - 미니맵(`seed=42`, 20회 평균, 지형 `col_cache` 웜업 상태): `_refresh_minimap()` 베이스 재구축 **`11.11 ms`**, 이 중 `road_cell_kind()` 9,216회 루프 단독 **`9.14 ms`** (`~82%`).
    - 콜드 `build_settlement_plan()`: `seed=4242` **`737.8 ms`**, `seed=7` **`1,467.6 ms`**, `seed=42` **`601.2 ms`**.
- **Expected:** 4블록 이동 또는 블록 편집 시 미니맵 베이스 재구축은 Turn 7 기준(`< 5 ms`, 가급적 `< 2 ms`) 이내를 유지해야 하며, 콜드 `build_settlement_plan()`의 불필요한 중복 팽창 비용을 제거해 초기 월드 로딩 지연을 최소화해야 합니다.
- **Actual:** 도로/다리 미니맵 오버레이가 매 4블록 이동/블록 편집마다 `~11 ms` 스파이크를 유발하고, 시드에 따라 월드 진입 시 `~1.5s` 동기 정지가 발생합니다.
- **Impact:** Windows 10 60 FPS 환경에서 건축·이동 중 간헐적 프레임 드랍(마이크로 스터터) 및 새 월드 생성 시 체감 프리징 증가.
- **Suggested Fix:** (1) `hud.py:3132-3158`에서 `road_cell_kind` 호출 대신 `plan._road_cells_xz`(또는 `SettlementPlan`에 3×3 버킷으로 사전 색인된 `minimap_road_cells` / `(plan_seed, wx, wz)` 캐시 딕셔너리)를 직접 조회하거나 픽셀별 도로 색을 캐시(`col_cache`와 동일 TTL/크기 상한)해 9,216회 검증 오버헤드를 제거하세요. (2) `world/settlements.py:1988-1999` `dilate_no_foliage()`에서 먼저 `dilated_xz` 집합으로 `(nx, nz)`를 중복 제거(또는 행/열 2-pass 분리 팽창)한 뒤 청크별로 1회만 `_in_sanctuary`/`floor_div_mod`를 적용해 ~20× 연산을 절감하세요.
- **Re-audit Method:** `seed=42` 웜업 후 `_refresh_minimap()` 베이스 재구축 평균 `< 3.0 ms` 확인 및 `dilate_no_foliage()` 중복 제거 후 `build_settlement_plan(4242)` 콜드 시간 단축 벤치마크 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

#### [DBG-F035] 비-`PLAYING` 모달에서 `play_root` 핫바 클릭 시 `app.select_hotbar()` 무가드 변경 및 `MAX_GOLD - 1` 근접 판매 시 전량 소모·`1G` 절사

- **Pass:** Debug
- **Pattern:** `DBG-002` (Modal Input Guard Omission & Boundary Value Loss)
- **Area:** 핫바 클릭 모달 가드 및 상점 골드 상한 경계 (`src/voxel_frontier/app.py`, `src/voxel_frontier/render/hud.py`, `src/voxel_frontier/game/economy.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:**
  1. **노출된 핫바 버튼의 모달 가드 우회 (`app.py:735-737`, `hud.py:1462`):** 모든 게임플레이 모달(`SHOP`/`PORTAL`/`INN`/`PAUSED`/`DEAD`/`INVENTORY`/`STORAGE`/`WAYPOINT`)이 열려 있는 동안에도 `play_root`가 `enabled=True`로 유지되어 화면 하단(`y=-0.43`)의 9개 핫바 버튼이 중앙 모달 패널 아래로 노출됩니다. 키보드 `1..9`(`app.py:1076`)와 `use_skill()`(`app.py:417`)은 `GameMode.PLAYING`을 검사하지만, 핫바 버튼 콜백인 `app.select_hotbar()`(`L735-737`)에는 모드/오버레이 가드가 없어 사망·일시정지·상점 모달 중에도 클릭으로 `sim.player.active_hotbar`를 변경할 수 있습니다.
  2. **`MAX_GOLD` 직전 판매 시 아이템 가치 손실 (`economy.py:364-374`):** `shop_sell()`은 `cur_gold >= MAX_GOLD`이면 `toast.gold_limit`로 안전 거부하지만(`SECURITY.md:70`), `cur_gold == MAX_GOLD - 1` 상태에서 고가 아이템을 판매하면 아이템을 전량 제거한 뒤 `min(MAX_GOLD, cur_gold + revenue)`로 절사해 단 `1G`만 지급합니다.
- **Evidence:**
  - `src/voxel_frontier/app.py:735-737`: `def select_hotbar(self, index: int) -> None: if self.sim is not None: self.sim.select_hotbar(index)` (모드·오버레이 가드 부재).
  - `src/voxel_frontier/game/economy.py:364-374`: `if cur_gold >= MAX_GOLD: return ActionResult(False, "toast.gold_limit"), events` → 이후 `remove_item()` + `min(MAX_GOLD, cur_gold + revenue)`.
  - **독립 재현 결과:**
    - `app.select_hotbar(4)`: `DEAD`/`PAUSED`/`SHOP`/`PORTAL`/`INN`/`INVENTORY`/`STORAGE`/`WAYPOINT` **8개 비-`PLAYING` 모드 전수에서 `active_hotbar`가 `0 → 4`로 변경됨**.
    - `gold = MAX_GOLD - 1` (`999,999,999`)에서 `shop_sell(sim, "crystal_sigil", 10)` (총 가치 `3,380G`): **`ok=True`, `gold=1,000,000,000`, `revenue=1`, `remaining=0`** (`3,379G` 상당 아이템 손실).
- **Expected:** `app.select_hotbar()`는 `self.mode == GameMode.PLAYING`이고 마일스톤/승리 오버레이가 닫혀 있을 때만 핫바를 변경해야 하며, `shop_sell()`은 `cur_gold + revenue > MAX_GOLD`일 때 아이템을 차감하지 않고 `toast.gold_limit`로 거부(또는 초과 없는 최대 수량만 거래)해야 합니다.
- **Actual:** 모달 뒤 핫바 클릭이 사망/일시정지/상점 중 선택 슬롯을 바꾸고, `MAX_GOLD` 직전 판매가 고가 아이템을 1G에 소멸시킵니다.
- **Impact:** 키보드-마우스 모달 가드 일관성 훼손 및 `SECURITY.md:70` "골드 상한 도달 시 아이템 소실 없이 거부" 원칙의 경계 누락.
- **Suggested Fix:** `app.py:735`에 `if self.sim is None or getattr(self, "mode", None) != GameMode.PLAYING or self._is_hud_overlay_open(): return` 가드를 추가하고, `economy.py:366-368`에서 `if cur_gold >= MAX_GOLD or cur_gold + revenue > MAX_GOLD:` (또는 `revenue > MAX_GOLD - cur_gold`) 시 `ActionResult(False, "toast.gold_limit")`를 반환하도록 보강하세요.
- **Re-audit Method:** 8개 비-`PLAYING` 모드 및 마일스톤/승리 오버레이 상태에서 `app.select_hotbar()` 무변동 테스트, `gold = MAX_GOLD - 1` 판매 시 `ok=False`, `toast.gold_limit`, 아이템 수량 보존 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

## 5. Pass 3: Security Findings (`Re-audit #1` + Turn 9 신규)

### 5.1 Turn 8 Pass 3 재감사 결과 (`Re-audit #1`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `SEC-F007` (`Re-audit #1`, `Minor`) | **`Verified`** | `src/voxel_frontier/game/entities.py`, `src/voxel_frontier/game/persistence.py`, `src/voxel_frontier/game/inventory.py`, `SECURITY.md`, `tests/test_turn8_audit_regressions.py` | `entities.py:193-220,281-298,358-368`: `CropState.from_dict` `0 <= y < WORLD_HEIGHT`, 유효 `crop_id`, `stage` 정규화 및 `fb722ef`에서 좌표 상한 `10_000_000` 추가 강화; `VehicleEntity`/`GravestoneEntity` 빈·공백 ID 거부; `persistence.py:595-604` 고아/비-상자 `chests` 키 정리; `inventory.py:53-57,85-86` `bool`/`<=0`/비정수 수량 거부. 적대적 입력 라이브 검증 전량 PASS. | 없음 |

### 5.2 정적 보안·엔진 격리·`SECURITY.md`·CI/Release `v0.7.0` 검증 결과
- `scan_security_ast` (`src/` + `packaging/`): **`0`건 위반** (`eval`/`exec`/`pickle`/`subprocess`/`os.system`/`__import__` 전무).
- `scan_engine_isolation_ast` (`core/`, `data/`, `world/`, `game/`, `audio/`): **`0`건 위반** (`ursina`/`panda3d`/`direct` 임포트 전무).
- `numpy` 임포트 `0`건; `render/{shaders,mesh_builders,vfx}.py` 최상위 엔진 임포트 `0`건 및 `app.py`/`hud.py` 직접 임포트 `0`건.
- `SECURITY.md` `v0.7.0` 경계 상수 및 정책 실증: `MAX_GOLD=1_000_000_000`, `MAX_TRADE_QTY=999`, 구매 22 / 판매 73 / 보호 6, 좌표 `1e7` 상한, `MAX_PARTICLES=120`, `MAX_FLOAT_TEXTS=24`, `ATLAS_VERSION=3` (`25,110 B`), `SYNTH_VERSION=3` (`29` WAV), `type(generator) is WorldGenerator` 캐시 격리, 2D 선분-원 안전지대 투사체 터널링 차단, 15종 적대적 세이브 JSON 퍼징(`bool`/`NaN`/`Inf`/`10**400`/`10**5000`/거대 리스트/중복·미등록 `discovered_settlements`/안전지대 내 보스 강제 추방) 전량 안전 통과.
- CI & 릴리스 공급망 검증: `.github/workflows/windows-release.yml` **11/11** `uses:` 40자 전체 커밋 SHA 핀닝 및 최상위 `contents: read` 최소 권한 유지; `.gitlab-ci.yml` 태그-버전 일치 및 `--no-save` 격리 유지; `v0.7.0` GitHub Release ZIP `sha256sum -c` `OK` 및 `saves/` 미포함 확인.

### 5.3 Pass 3 신규 Observation (`Info`)

#### [SEC-F008] 변조 `world_delta.json` 로드 시 `ensure_chunk()`가 `is_protected_block()`을 필터링하지 않아 보호 정착지 블록 덮어쓰기 가능

- **Pass:** Security
- **Pattern:** `SEC-004` (Tampered Local Save Overlay Protection Gap)
- **Area:** 청크 델타 복원 (`src/voxel_frontier/world/chunk.py`)
- **Severity:** `Info`
- **Status:** `Needs Fix` *(비차단 참고 — 로컬 싱글플레이 세이브 변조 시나리오)*
- **Summary:** 런타임 `SimulationEngine`의 채굴·배치·경작 경로는 `settlement_plan.is_protected_block()`을 통해 거점 구조물과 교량 블록을 보호하지만, `WorldMap.ensure_chunk()`(`world/chunk.py:155-182`)는 디스크에서 로드한 `self.deltas`를 `ChunkOverlay` 위에 그대로 덮어쓰면서 `is_protected_block(wx, wy, wz)`를 검사하지 않습니다. 로컬 `world_delta.json`을 수동 변조하면 보호 대상인 포탈 받침·도시 건물·교량 블록을 `AIR`로 삭제할 수 있습니다.
- **Evidence:**
  - `src/voxel_frontier/world/chunk.py:155-182`: 정규 키·`BlockId`·`1 <= wy < WORLD_HEIGHT`·청크 소유권 검증 후 `chunk.set(lx, wy, lz, block_id)` 실행(보호 블록 체크 없음).
  - **독립 재현 결과 (`seed=101`):** `start_city` 포탈 받침 `(px, py-1, pz)` 정상 블록 `COBBLESTONE`(`is_protected_block == True`)에 대해 변조 `deltas={ck: {"px,py-1,pz": 0}}`로 `WorldMap(101, deltas=...)` 생성 시 `get_block(px, py-1, pz) == BlockId.AIR`.
- **Expected:** 로컬 세이브 변조 시에도 거점 보호 불변식을 보존하려면 `ensure_chunk()`(및 `sanitize_world_deltas()`/`load_world`)에서 `settlement_plan.is_protected_block(wx, wy, wz)`에 해당하는 변조 델타를 무시하는 것이 바람직합니다.
- **Actual:** 변조 `world_delta.json`으로 보호 정착지/교량 블록을 임의 삭제·교체할 수 있습니다.
- **Impact:** 원격 공격 벡터 없는 로컬 싱글플레이 세이브 수동 변조 한정 영향(`Info`).
- **Suggested Fix:** `world/chunk.py:181` 직전에 `if self.settlement_plan is not None and self.settlement_plan.is_protected_block(wx, wy, wz): continue` 필터 1줄을 추가하세요(기존 합법적 플레이 델타는 애초에 보호 셀에 기록될 수 없으므로 호환성 영향 없음).
- **Re-audit Method:** 보호 포탈 받침 좌표를 `AIR`로 변조한 `deltas`로 `WorldMap` 로드 시 `COBBLESTONE`이 유지되는 단위 테스트 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

## 6. Cross-Pass Conflicts

### 6.1 Turn 8 Cross-Pass 재감사 결과 (`Re-audit #1`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `XPF-F006` (`Re-audit #1`, `Major`) | **`Verified`** | `tests/test_turn8_audit_regressions.py`, `src/voxel_frontier/game/{simulation,lifestyle,bosses,landmarks,transport,crafting,entities,persistence,inventory}.py` | 통합 `SimulationEngine.step()` 회귀 스위트 `tests/test_turn8_audit_regressions.py` `9/9 PASS` (`fb722ef` 기준), Turn 8 `Info` 개선 `world/chunk.py:195-196` `math.floor` 유지, CI Runs `51833111394` (`595 passed`) 및 `52063236755`/`52063234457` (`800 passed, 0 warnings`) 전량 `success`. | 없음 |

### 6.2 Turn 9 신규 Cross-Pass Conflict

#### [XPF-F007] Pass 1 `v0.7.0` 계약(`spec.md:286-287`, 1회 사망 페널티, 언로드 청크 스래싱 차단) ↔ Pass 2 실동작 경로(`IMP-F020`, `DBG-F029`~`F032`) 충돌

- **Pass:** Cross-Pass (`Pass 1 Spec/Contract` ↔ `Pass 2 Live Simulation & Worldgen`)
- **Pattern:** `DBG-001` / `TEST-001` (Isolated Happy-Path Suite vs Adversarial Multi-System/Multi-Seed Live Execution Gap)
- **Area:** `v0.7.0` 통합 런타임·월드젠 경계 (`src/voxel_frontier/world/settlements.py`, `src/voxel_frontier/game/{bosses,defense,persistence,transport}.py`, `src/voxel_frontier/app.py`)
- **Severity:** `Major`
- **Status:** `Hold`
- **Summary:** `v0.7.0`에서 `205`개의 신규 테스트가 추가되어 CI `800/800 PASS`를 달성했으나, 다중 시스템 결합 경로와 다중 시드 전수 검사에서 `spec.md` 계약과 실제 동작이 정면 충돌하는 **5건의 `Major` 결함**이 드러났습니다:
  1. `spec.md:287` 안전지대 야간 습격 무임승차 차단 ↔ 새벽 직전 이탈 시 무료 무피해 보상 지급 (`IMP-F020`).
  2. Turn 7 언로드 청크 스래싱 차단 및 보스전 공정성 ↔ 포탈 이동 후 원격 포탑·함정·투사체 매 틱 청크 재생성 + 벽 관통 AFK 보스 처치 (`DBG-F029`).
  3. `spec.md:284` 사망 1회 35% 드랍 계약 ↔ 사망 틱 자동저장/재로드 및 `teleport_to_waypoint` 경유 `0 HP` 이중 사망·2차 35% 드랍 (`DBG-F030`).
  4. `spec.md:286` 시작 도시 진입로·교량 및 도로 `|dy| <= 1` 보행 계약 ↔ `seed=42` 등 강 한가운데 절단 다리(`DBG-F031`) 및 `19/20` 시드 2~6블록 수직 차선 절벽(`DBG-F032`).
- **Evidence:** `IMP-F020`, `DBG-F029`, `DBG-F030`, `DBG-F031`, `DBG-F032`의 독립 라이브 재현 결과.
- **Expected:** 5개 `v0.7.0` 핵심 계약이 단일 시드·단위 호출뿐 아니라 다중 시드(20시드) 물리 보행 및 포탈/사망/자동저장/야간-새벽 경계 통합 `step()` 시나리오에서도 100% 성립하고 회귀 스위트로 잠겨야 합니다.
- **Actual:** 기존 800개 테스트가 2D 측면 차선 `|dy|`, `seed=42` 강 종점 물리 보행, 포탈 직후 원격 방어/투사체 스래싱, 새벽 직전 안전지대 이탈, 사망 틱 자동저장/재로드 경로를 검증하지 못해 `Major` 결함 5건이 `v0.7.0`에 유입되었습니다.
- **Impact:** 실게임 중 익스플로잇(공짜 습격 보상, 원격 AFK 보스 킬), 데이터 손실(이중 사망 드랍), 성능 스래싱(30틱 30회 청크 재생성), 첫 60초 온보딩 다리 절단 및 도로 막힘이 발생합니다.
- **Suggested Fix:** `IMP-F020` 및 `DBG-F029`~`F032`를 모두 수정하고, 5개 통합 시나리오를 포함하는 회귀 스위트(`tests/test_turn9_audit_regressions.py`)를 추가해 잠그세요.
- **Re-audit Method:** `tests/test_turn9_audit_regressions.py` 전량 PASS 및 전체 테스트/CI(`test`, `smoke`, `build-windows`) 무경고 통과 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

## 7. Required Fixes Before PASS

| 우선순위 | Finding ID | Pass | 심각도 | 필수 조치 |
|---|---|---|---|---|
| **P0 (필수 — Gate 차단)** | `IMP-F020` | Pass 1 | `Major` | `bosses.py:497-503,545-558` 야간 안전지대 유예 시 `_raid_sheltered_in_safe_zone=True` 유지 및 새벽 직전(`tod` 임박) 유예 스폰/보상 우회 차단 |
| **P0 (필수 — Gate 차단)** | `DBG-F029` | Pass 2 | `Major` | `defense.py:160-253` 포탑·함정 `is_chunk_loaded_at()` 가드 추가 및 `bosses.py:1563-1688` 언로드 청크 투사체 정리·`*_if_loaded` 전환으로 스래싱 및 벽 관통 AFK 보스 킬 원천 차단 |
| **P0 (필수 — Gate 차단)** | `DBG-F030` | Pass 2 | `Major` | `persistence.py:585,689` `hp<=0` 복원 시 `GameMode.DEAD` 유지(`app.py:1759` `PLAYING` 전용 자동저장), `transport.py:829-851` `teleport_to_waypoint` `mode`/`hp<=0` 가드 + `settlements_runtime.py:434`/`economy.py:304,352` `hp<=0` 통일 |
| **P0 (필수 — Gate 차단)** | `DBG-F031` | Pass 2 | `Major` | `world/settlements.py:2846-2939` `spur:start_city:spawn`이 건조 강둑까지 완전 접지되도록 종점 탐색 확장 및 `allow_wet_end` 미완성 허공 다리 제거 |
| **P0 (필수 — Gate 차단)** | `DBG-F032` | Pass 2 | `Major` | `world/settlements.py:2454-2467,2290-2377` 3폭 도로/다리 `top_deck_xz`에 2D 4-인접 1-Lipschitz(`|dy|<=1`) 완화·정렬 적용(`seed=1` `dy=3`, `seed=3` `dy=6`, `seed=4242` `dy=2` 전량 해소) |
| **P0 (필수 — Gate 차단)** | `XPF-F007` | Cross-Pass | `Major` | 위 5건의 통합 실실행 회귀 테스트(`tests/test_turn9_audit_regressions.py`) 추가 및 전체 테스트·CI(`test`, `smoke`, `build-windows`) PASS |
| **P1 (권장 — 동시 반영)** | `IMP-F021`, `IMP-F022` | Pass 1 | `Minor` | 여관 지선-본채 방향 정렬(북/서쪽 뒷벽 차단 해소), `start_city:signpost_approach` `is_protected_block` 보호 등록, `BUILD_GUIDE.md:94,119-120` `v0.6.0` 갱신, `hud.py:1956,2035` `_click_kw()` 통일 |
| **P1 (권장 — 동시 반영)** | `DBG-F033`, `DBG-F034`, `DBG-F035` | Pass 2 | `Minor` | `entity_renderer.py` `_sync_npcs()` 로드 청크 가드 및 `_cached_ground_y` 미로드 캐싱 차단, `hud.py:3132-3158` 미니맵 도로 색인/캐시(`9.14 ms` 제거) + `dilate_no_foliage()` 중복 제거, `app.select_hotbar()` `PLAYING`/오버레이 가드 및 `economy.py:364-374` `MAX_GOLD` 초과 판매 거부 |
| **P2 (선택 — 정리 권장)** | `SEC-F008` | Pass 3 | `Info` | `world/chunk.py:181` 변조 `deltas` 적용 시 `is_protected_block()` 보호 블록 덮어쓰기 스킵 |

### 비차단 관찰 사항 (`Info` — 5건)
1. **`SEC-F008` (`world/chunk.py:155-182`):** 변조 `world_delta.json`이 `ensure_chunk()`에서 `is_protected_block()` 체크 없이 적용되어 보호 포탈 받침(`COBBLESTONE → AIR`) 등을 덮어쓸 수 있음(`§5.3` 상세).
2. **`economy.py:249` vs `settlements_runtime.py:240` (`dy=+3.5` 상점 범위 불일치):** 상점 수직 `+3.5`블록 위치에서 `nearest_interactable()`(`3D <= 4.2`)는 `SHOP` 모달을 열어 안전지대 폴백(`economy.py:285`)으로 구매를 허용하지만, `PLAYING` 상태에서 직접 `shop_buy()` 호출 시 `abs(dy) <= 3.0`으로 실패함(`SHOP_INTERACT_MAX_DY` 정렬 권장).
3. **`lifestyle.py:61-65` (지하 2D 화로 회복):** `_near_settlement_hearth()`의 거점 중앙 화로 판정이 2D XZ(`<= 6.0`)만 검사해(여관 판정 `L72`는 3D), `start_city` 지하 14블록 아래(`y=2`, `hunger=50` 격리 실측)에서도 `+1.20 HP/s` 회복이 적용됨(`abs(fpy - rec.base_y) <= 4.0` 등 수직 한계 추가 권장).
4. **`world_renderer.py:73,1200-1565` & `mesh_builders.py:865-990` (`start_city` 드로우콜 밀도):** 시작 도시 체류 시 `14`개 거점 루트(`77`개 미병합 애니메이션 파츠 + `4`개 평탄화 정적 시설; 스텁 기준 `104` drawable) + `5`명 NPC(`96`개 파츠 + `5`개 그림자 + `5`개 이름표) = 약 `182` 드로우콜 발생(프레임당 엔티티 누수/생성 `0`건으로 안정적이나, 애니메이션 시설의 정적 베이스 파츠를 사전 `combine()`하면 Win10 GPU 드로우콜을 추가 절감 가능).
5. **`simulation.py:1505,1510-1511` & `lifestyle.py:198` (미점화 모닥불 즉시 앵커/온기):** Turn 8 `IMP-F018` 수정으로 신규 모닥불이 `activated=False`로 놓여 최초 `F` `+20 HP` 회복이 정상화되었으나, 배치 직후 미점화 상태에서도 즉시 `respawn_anchor`가 갱신되고 `near_station("campfire")`가 `+2.2 HP/s` 온기 회복을 부여함(의도 유지 또는 점화 후 활성화 선택 정리 가능).

---

## 8. Accepted Risks

- **실기기 Windows 10 물리 GPU(GLSL 1.30 드라이버)·OpenAL 오디오 체감:** 원격 Linux VM 및 GitHub Actions `windows-latest` 러너 한계로 Linux `llvmpipe` `xvfb-run` (`ci_smoke.png`, `1280×720`) + Windows `VoxelFrontier.exe --self-check` + 파형/프로파일링으로 검증됨. *(Owner: Human, Review Condition: Turn 9 수정 반영 후 `v0.7.1` 패치 릴리스 Windows 10 실기기 1회 플레이 확인)*
- **Windows SmartScreen / 코드 서명 미적용:** `upx=False` 및 `.sha256` 무결성 파일 동봉으로 완화 유지. *(Owner: Human)*
- **3파일 순차 `os.replace()` OS 창 및 `O_NOFOLLOW` 미적용 (`SECURITY.md` §5):** 로컬 싱글플레이 데스크톱 환경에서 수용된 한계. *(Owner: Human/Architect)*

---

## 9. Needs Spec Clarification

- **야간 안전지대 대피 후 중도 외출 시 습격 정책 (`IMP-F020`):** 밤에 잠시라도 안전지대에 대피해 습격이 유예된 날에는 (a) 그날 밤 남은 시간 외곽에 나가도 `raids_survived`/무피해 보상을 영구 비활성화할지, 아니면 (b) 새벽까지 충분한 잔여 시간(예: `tod < 0.85`) 전에 외곽으로 나와 실제 습격을 소환·생존한 경우에만 인정하고 새벽 임박(`tod >= 0.85`) 유예 스폰 자체를 막을지 `spec.md` §10과 일치하도록 확정하세요.
- **고가 교차 도로 vs 동일 평면 도로 (`DBG-F032`):** 두 개의 서로 다른 주 도로가 근접해 측면 차선이 인접하는 경우(`seed=3` `dy=6`) `top_deck_xz`를 2D 1-Lipschitz(`|dy| <= 1`)로 강제 평활화할지, 또는 인접 교차로로 합류(접속 램프) 처리할지 일관된 규칙을 확정하세요.

---

## 10. Re-audit Checklist

### 10.1 Turn 8 → Turn 9 완료 확인 (`11/11 Verified`, 회귀 `0`건)
1. [x] `IMP-F017` (`Major`): `weapon_axe` 근접 전투 우선 분기(`simulation.py:1423-1474`) 및 비전투 `WOOD_LOG` 벌목 유지 확인.
2. [x] `IMP-F018` (`Minor`): 신규 모닥불 `activated=False` 배치 → 1차 `F` `+20 HP` (`toast.campfire_healed`) → 2차 `F` `healed=False` 확인.
3. [x] `IMP-F019` (`Minor`): 활성 명세/가이드 `SYNTH_VERSION=3` · 피치 `35.264°` · 10개 문서 `v0.7.0` 배너 동기화 확인.
4. [x] `DBG-F023` (`Major`): `step()` 내 3종 보스 제단 철거 직후 `_invalidate_step_caches()` 및 동일 틱 HP 클램프 확인.
5. [x] `DBG-F024` (`Major`): `find_nearby_water(6.5)` 실수 중심 거리 통일 및 40-오프셋 경계 스윕 자가 취소 `0`건 확인.
6. [x] `DBG-F025` (`Major`): 야간 습격 수면 재시도 + 폴백 `560/560` (100.0%, `seed=13, day=1` 포함 빈 습격 `0`건) 확인.
7. [x] `DBG-F026` (`Minor`): 유적 횃불(`40/40`)·상자(`180/180`) HP 일치 및 `_teleport_player_to()` 청크/랜드마크 선행 로드 확인.
8. [x] `DBG-F027` (`Minor`): `rowboat`/`minecart` 고체 블록·구조물 여유 검사(석벽 배치 거부·정지, `v0.7.0` 아치 교량 통항) 확인.
9. [x] `DBG-F028` (`Minor`): `execute_craft()` `inv_full` 스냅샷 롤백(`0` 슬롯 변형) 및 보스 AoE/2페이즈 `dy_p <= 3.5` 확인.
10. [x] `SEC-F007` (`Minor`): `CropState`/`VehicleEntity`/`GravestoneEntity`/`restore_snapshot` 고아 상자/`InventoryState` `bool`·음수 수량 가드 확인.
11. [x] `XPF-F006` (`Major`): `tests/test_turn8_audit_regressions.py` `9/9 PASS` 및 GitHub Actions Runs `52063236755`/`52063234457` (`800 passed, 0 warnings`) + `v0.7.0` Release ZIP 무결성 확인.

### 10.2 Turn 10 재감사(`docs/audit/audit_report_10.md`) 통과 조건
1. [ ] `IMP-F020` (`Major`): 안전지대 야간 대피 → 새벽 직전(`tod=0.8998`) 이탈 시 `raids_survived == 0` 및 무피해 보상 미지급 확인.
2. [ ] `DBG-F029` (`Major`): 포탈/웨이포인트 이동 후 원격 언로드 청크 포탑·함정·투사체가 `ensure_chunk` 재로드 `0`회, 보스 HP 무변동, 벽 관통 LOS `False` 유지 확인.
3. [ ] `DBG-F030` (`Major`): 1차 사망 → 자동저장/재로드 및 `DEAD`/`hp<=0`에서 `teleport_to_waypoint`/`teleport_to_portal`/`shop_buy`/`shop_sell` 시 2차 사망·추가 드랍 `0`건 확인.
4. [ ] `DBG-F031` (`Major`): `seed=42, 2, 77, 9999, 777` 포함 20개 시드 전수에서 `spur:start_city:spawn` 건조 접지 및 물리 보행 완주(`0`건 수면 추락/절단 다리) 확인.
5. [ ] `DBG-F032` (`Major`): `seed=4242, 1, 3, 7, 42, 100, 9999` 포함 20개 시드 전수에서 4-인접 주행 가능 도로/다리 차선 `max |dy| <= 1` (`0`건 절벽) 및 `seed=1` 교량 좌측 차선 물리 보행 통과 확인.
6. [ ] `IMP-F021`, `IMP-F022`, `DBG-F033`, `DBG-F034`, `DBG-F035` (`Minor` 5건) 및 권장 `SEC-F008` (`Info`): 여관 입구 개방, 이정표 보호, `BUILD_GUIDE.md` 태그 동기화, `hud.py` `_click_kw()`, NPC 로드 청크/그림자 캐시, 미니맵 `< 3 ms`·`dilate_no_foliage()` 최적화, `select_hotbar` 모달 가드, `MAX_GOLD` 초과 판매 거부 확인.
7. [ ] `XPF-F007`: `tests/test_turn9_audit_regressions.py` + 전체 `pytest`, `compileall -q src tests packaging`, YAML, AST 보안/격리(`0`건), GitHub Actions(`test`, `smoke`, `build-windows`) 전량 PASS.

---

## 11. Final Decision

- **최종 판정:** **`HOLD`**
- **판정 근거:**
  - Turn 8 지적 사항 **11/11 전량이 `Verified`** 되었으며, `v0.7.0`의 대규모 신규 시스템(상점 제로-차익거래 수학 증명, 334,724삼각형 `bad_winding=0`, 웜 청크/메셔 성능 무회귀, 10개 문서 수치 100% 일치, AST 보안·격리 `0`건 위반, CI `800 passed, 0 warnings`, Windows 릴리스 번들 무결성)의 기반 품질은 매우 견고합니다.
  - 그러나 `v0.7.0` 신규 기능의 다중 시드 지오메트리 및 다중 시스템 통합 실실행 검증에서 (1) 새벽 직전 안전지대 이탈 습격 보상 우회(`IMP-F020`), (2) 포탈 이동 후 언로드 청크 30틱 30회 스래싱 및 벽 관통 원격 AFK 보스 처치(`DBG-F029`), (3) 사망 틱 자동저장/재로드 및 `teleport_to_waypoint` `0 HP` 이중 사망 드랍(`DBG-F030`), (4) `seed=42` 등 강 한가운데 절단된 시작 도시 진입 다리(`DBG-F031`), (5) `19/20` 시드 도로/다리 인접 차선 `2~6`블록 수직 절벽(`DBG-F032`) 등 **5건의 독립 재현 `Major` 결함**과 통합 검증 충돌(`XPF-F007`)이 확인되어 `AI_AUDIT_DOC_STANDARD.md` §9 기준에 따라 **`HOLD`**로 판정합니다.
  - Turn 10에서 위 5건의 `Major`(및 5건의 `Minor`)를 해소하고 회귀 테스트·CI를 통과하면 **`v0.7.1` 패치 릴리스**용 **`PASS`**를 확정할 수 있습니다.

---

## 12. Coder Handoff

```text
First run `git pull --ff-only origin main` to fetch the Turn 9 full live-execution D3D audit report at `docs/audit/audit_report_9.md`, then read it carefully.
Great news first: ALL 11/11 Turn 8 findings (`IMP-F017..F019`, `DBG-F023..F028`, `SEC-F007`, `XPF-F006`) are Verified PASS with zero regressions from `v0.7.0`, Pass 3 Security/Isolation AST has 0 violations, the Bellman-Ford economy zero-arbitrage proof passes across all 79 items / 57 recipes, warm chunk gen/mesher & 334,724-tri winding (`bad_winding=0`) are clean, and `v0.7.0` CI (`800 passed, 0 warnings`) & release ZIP integrity verified cleanly!
However, deep multi-seed & cross-system live-execution auditing of `v0.7.0` uncovered 5 independently reproduced Major defects and 5 Minor issues (plus 1 Info security note) that must be resolved before PASS (`v0.7.1`):

1. Required Major Fixes (Gate Blockers — `IMP-F020`, `DBG-F029`, `DBG-F030`, `DBG-F031`, `DBG-F032`, `XPF-F007`):
   - `IMP-F020` (`bosses.py:497-503, 545-558`, violates `spec.md:287`): Sheltering in a safe zone through nightfall resets `raid_spawned_today = False` and `_raid_sheltered_in_safe_zone = False`; stepping 1.5m outside at `tod = 0.8998` (~0.07s before Dawn) triggers `RAID_START` on tick 0 and Dawn despawns untouched raiders 1 tick later, awarding free `raids_survived += 1` + `grant_dawn_flawless_bonus` (`+60 XP`, `ration`, `crystal_shard`, milestone). Persist `_raid_sheltered_in_safe_zone = True` whenever a night raid is deferred by a safe zone (and/or suppress deferred raid spawns / flawless dawn rewards near dawn).
   - `DBG-F029` (`defense.py:160-253`, `bosses.py:657, 1563-1688`): After portaling/teleporting away (~200m), `update_monsters` freezes unloaded bosses (`L657`), while `update_turrets` (gaining X-ray LOS through solid stone walls because `raycast_voxel` treats unloaded blocks as `AIR`) and `update_traps` keep attacking and kill frozen bosses remotely. Simultaneously, `update_projectiles` calls `is_water`/`is_solid`/`get_block` -> `ensure_chunk()` on unloaded chunks, causing 30 full chunk regenerations in 30 ticks for a single in-flight projectile as `simulation.py:1061` unloads them next tick. Guard turrets & traps with `sim.world.is_chunk_loaded_at()`, and in `update_projectiles` clean up projectiles entering unloaded chunks and use `*_if_loaded` queries exclusively.
   - `DBG-F030` (`persistence.py:585, 689`, `app.py:1734-1760`, `transport.py:817, 829-851`; related `settlements_runtime.py:434`, `economy.py:304, 352`): (a) `app.py:1759` `should_autosave()` still runs `manual_save()` on the death tick when `_autosave_timer >= 60s`, and `restore_snapshot()` forces `sim.mode = GameMode.PLAYING` with `hp == 0.0`, triggering a 2nd `_handle_player_death` + 2nd 35% inventory drop + 2nd gravestone on tick 1 post-load; (b) `teleport_to_waypoint()` has no `sim.mode` or `hp <= 0` guard and forces `GameMode.PLAYING`, triggering the same 2nd death penalty while `DEAD`. Restore `GameMode.DEAD` in `restore_snapshot()` when `hp <= 0.0` (and guard autosave on `sim.mode == GameMode.PLAYING`), and add consistent `mode` + `hp <= 0.0` guards to `teleport_to_waypoint`, `teleport_to_portal`, `shop_buy`, and `shop_sell`.
   - `DBG-F031` (`world/settlements.py:2846-2939, 1341, 1386, 1396-1398`): `spur:start_city:spawn` caps `tz <= SPAWN_SANCTUARY_MIN_Z - 2` (`-7`), excluding the dry bank at `z = -6` and falling back to wet coordinates with `allow_wet_end=True`. On `seed=42, 2, 77`, a `y=17` `BRIDGE_PLANK` bridge ends abruptly over open river water at `z=-8` (player walking from dry bank falls into water and swims under the bridge); `9/20` seeds end wet or facing a cliff. Extend dry-bank endpoint selection (including `z=-6` / all sanctuary edges with dry landing + dry spawn-side neighbor), remove `allow_wet_end` mid-river bridge termination, and anchor `start_city:signpost_approach` next to the dry landing.
   - `DBG-F032` (`world/settlements.py:2454-2467, 2290-2377`): `top_deck_xz` accumulates `max` on side lanes (`off in (-1, 1)`) without a 2D 4-adjacent 1-Lipschitz (`|dy| <= 1`) constraint, and `_align_intersecting_roads` ignores adjacent side lanes of separate roads — creating 2- to 6-block vertical walls on `19/20` seeds (`seed=1` `dy=3` wall mid-bridge `(-73,21,106)->(-73,24,107)`, `seed=4242` 28 `dy=2` cliffs, `seed=3` `dy=6` cliffs). Enforce 2D 4-adjacent `|dy| <= 1` smoothing/alignment across all walkable road/bridge cells before stamping piers/decks.

2. Minor Fixes & Win10 Perf (`IMP-F021`, `IMP-F022`, `DBG-F033`, `DBG-F034`, `DBG-F035`) + Info (`SEC-F008`):
   - `IMP-F021` (`world/settlements.py:2254-2263, 2269, 2952` & `284-302, 3034-3042`): Orient roadside inn buildings away from incoming North/West spur gates (or route inn spurs to open South/East gates) so 3-wide entrances aren't slammed into solid rear walls (`14/20` North / `13/20` West); include `start_city:signpost_approach` and its pedestal cells in `is_protected_block()`.
   - `IMP-F022`: Update stale `git tag v0.6.0` / `git push origin v0.6.0` in `BUILD_GUIDE.md:94,119-120`, and replace raw `on_click=self.on_resume` in `hud.py:1956, 2035` (`show_storage`/`show_waypoint`) with `**_click_kw(getattr(self, "on_resume", None))`.
   - `DBG-F033` (`entity_renderer.py:45, 236-242, 485-506, 1476-1479, 1519, 1799, 2127`): Guard `_sync_npcs()` on `world.is_chunk_loaded_at(nx, nz)` (matching `world_renderer.py:1561-1564`), and never cache unloaded-chunk fallback heights in `_cached_ground_y()` so NPCs and parked vehicles don't permanently lose contact shadows after their chunk loads.
   - `DBG-F034` (`hud.py:3132-3158`, `world/settlements.py:1988-1999`): Cache/pre-index minimap road overlay cells to eliminate the `9,216`-call `road_cell_kind()` loop (`9.14 ms` of `11.11 ms` per base rebuild), and deduplicate `(nx, nz)` before `floor_div_mod` in `dilate_no_foliage()` to cut cold `build_settlement_plan()` (`601–1,468 ms`) stall.
   - `DBG-F035`: Guard `app.py:735-737` `select_hotbar()` on `self.mode == GameMode.PLAYING` and no open HUD overlay; in `economy.py:364-374`, reject `shop_sell()` with `toast.gold_limit` when `cur_gold + revenue > MAX_GOLD` so near-cap sales don't consume high-value items for 1G.
   - `SEC-F008` (`Info`, `world/chunk.py:155-182`): Skip `is_protected_block(wx, wy, wz)` coordinates when applying loaded `self.deltas` in `ensure_chunk()`. Optional `Info` polish: align `economy.py:249` vs `settlements_runtime.py:240` `dy` bound, add Y-bound to `lifestyle.py:61-65` `_near_settlement_hearth`, and optionally combine static sub-parts of animated settlement fixtures.

Add comprehensive regression tests (`tests/test_turn9_audit_regressions.py`), update affected docs (`IMPLEMENTATION_SUMMARY.md`, `CHANGELOG.md`, `audit_roadmap.md`, `BUILD_GUIDE.md`, etc.), run `PYTHONPATH=src pytest -v`, `python3 -m compileall -q src tests packaging`, YAML & AST checks, commit and push, verify GitHub Actions (`test`, `smoke`, `build-windows`) all pass, and record the verified run ID.
```
