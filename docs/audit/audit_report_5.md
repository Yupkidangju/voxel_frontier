# D3D Audit Report — Voxel Frontier (`v0.5.0`, Turn 5 Re-audit & Graphics/Physics 3-Pass Audit)

- **감사 기준 문서:** `GHack/AI_AUDIT_DOC_STANDARD.md` (§3, §6–§12, §16 Re-audit Rules), `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_CODING_STANDARD.md`, `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `db86350`, branch `main`, 범위 `1374a58..db86350`)
- **이전 감사 리포트:** `docs/audit/audit_report_4.md` (commit `1374a58`, Turn 4 판정: `HOLD` — `IMP-F011`~`F013`, `DBG-F011`~`F014`, `SEC-F006`, `XPF-F004`)
- **감사 일시:** `2026-12-25`
- **감사 차수:** Turn `5` (`docs/audit/audit_report_5.md`, Turn 4 `Re-audit #1` + 그래픽·물리 대규모 업그레이드 3-Pass 감사)
- **최종 판정:** **`HOLD`** *(Turn 4 지적 사항 **9/9 전량 `Verified`**, Pass 3 보안 **0건(완전 통과)**, GitHub Actions Run `51778087889` **`572 passed` + `VoxelFrontier.exe --self-check` 성공**을 확인했으나, 동일 커밋 `2aa7d70`에 대규모 병합된 그래픽·물리 업그레이드(`50 files, +25,201/-1,585`)에서 실증 재현되는 Pass 2 **`Major` 런타임 결함 2건**(`DBG-F015`, `DBG-F016`)이 확인됨)*

> **감사 요약:**
> - **Turn 4 재감사 (`Re-audit #1`) — 9/9 전량 `Verified`:**
>   - `IMP-F011` + `XPF-F004`(실게임 `[X]` 키 탈것 회수 + HUD `[F] ... | [X] 회수` 프롬프트 + 라이브 입력 회귀 테스트), `IMP-F012`(Turn 4 문서 동기화), `IMP-F013`(42개 모듈 하드코딩 한국어 UI `0`건), `DBG-F011`(작물 `get_block_if_loaded` 및 렌더 청크 가드), `DBG-F012`(모달 전환 틱 사망 우회·0 HP 회복 차단), `DBG-F013`(`respawn_player` 청크 선로드), `DBG-F014`(`--self-check` 기존 `saves/` 허용·`pyinstaller_entry.py` `--smoke-frames=N`/중복 `devnull` 제거·`.gitlab-ci.yml` 패리티), `SEC-F006`(`atlas.py`/`synth.py`/`save_store.py` 심볼릭 링크 거부 + `SECURITY.md` `v0.5.0`/`SEC-F005` 동기화) 모두 해소 확인.
> - **자동 검증 및 CI 실증 확인:**
>   - GitHub Actions Run `51778087889` (`2aa7d70`): `Headless Tests (Linux)` **`572 passed, 16 warnings in 144.58s`**, `Offscreen Smoke (Linux)` `ci_smoke.png` 생성 성공(GLSL 셰이더 오류 `0`건), `Build Windows Desktop App` `VoxelFrontier.exe --self-check` 성공(`self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True`).
>   - 감사 VM 로컬 실행: `570 passed` (미설치 `panda3d` 의존 `--self-check` 서브프로세스 2건만 감사 VM `Excluded Scope`), `compileall -q src tests packaging` exit `0`, YAML 파싱 PASS, 43개 파일 AST 보안/엔진 격리 위반 **`0`건**, `EventKind` `34/34`·`PhysicsCue` `10/10`·`ko.json` `430/430`키·신규 3개 렌더 모듈(`shaders.py`, `mesh_builders.py`, `vfx.py`) 전 export 배선 일치.
> - **신규 그래픽·물리 업그레이드(`2aa7d70`) 게이트 차단 사유 (`HOLD`):**
>   1. **`DBG-F015` (`Major`):** `DBG-F011`(작물)은 해소되었으나, 신규 물리/렌더 경로의 **원거리 탈것(`rowboat`)·드랍 아이템·보스/습격자·접지 그림자(`_find_ground_y_below`)·VFX 파티클**이 `ensure_chunk()`를 호출해 언로드된 청크를 매 틱·매 프레임 무한 재생성 스래싱함 *(3종 모두 실증 재현 확인)*.
>   2. **`DBG-F016` (`Major`):** 보스 AABB 폭 확장(`half_w=0.79~0.95`) 후 `summon_boss()`가 `LEAVES`/지형 충돌 검사 없이 단일 컬럼에 소환해 보스가 나뭇잎/지형에 끼여 영구 정지됨 *(기본 시드 `4242` `crystal_lord` 40틱 이동 `0.000000` 실증 재현 확인)*.
> - 이 외 **`Minor` 3건**(`IMP-F014` 잔여 문서 수치 4건, `DBG-F017` `bobber_dip`/`hover_offset`/`bob_offset` 수직 오프셋 불일치, `DBG-F018` `knock_dir` vs `knockback_dir` 피격 스파크 미도달)을 함께 기록합니다.

---

## 1. Audit Scope

### 1.1 감사 대상 및 변경 범위 (`1374a58..db86350`)
- **프로젝트 경로:** `/home/antigravity/Yupkidangju/voxel_frontier`
- **프로젝트 유형:** Python 데스크톱 2.5D/3D 복셀 액션 RPG 게임 (`Game` + `Desktop` + Windows PyInstaller/GitHub Actions 릴리스)
- **대상 커밋 (2건, `50 files changed, +25,201 / -1,585`):**
  - `2aa7d70`: `fix: resolve Turn 4 audit findings (IMP-F011~F013, DBG-F011~F014, SEC-F006, XPF-F004) and merge graphics/physics upgrade`
  - `db86350`: `docs: record GitHub Actions run 51778087889 verification for Turn 4 fixes [skip ci]`
- **주요 신규/변경 아티팩트:**
  - **신규 렌더 모듈 (3개):** `src/voxel_frontier/render/mesh_builders.py` (`841` LOC), `src/voxel_frontier/render/shaders.py` (`762` LOC), `src/voxel_frontier/render/vfx.py` (`1,253` LOC) — 총 `42`개 `.py` 모듈 / `22,403` LOC
  - **대폭 확장 모듈:** `world/mesher.py`, `world/physics.py`, `world/chunk.py`, `render/{atlas,world_renderer,entity_renderer,hud,ui_theme}.py`, `game/{bosses,combat,defense,entities,lifestyle,persistence,save_store,simulation,transport}.py`, `audio/synth.py`, `core/{math_utils,types}.py`, `data/{catalog.py,i18n/ko.json}`, `app.py`, `packaging/pyinstaller_entry.py`, `.gitlab-ci.yml`
  - **신규 테스트 (11개 파일 추가, 총 36개 테스트 모듈 / 572개 테스트):** `tests/test_turn4_audit_regressions.py`, `tests/test_g1~g5*.py`, `tests/e2e/test_gfx_phys_tier1~4.py`, `tests/test_gfx_phys_tier5_hardening.py`
  - **갱신 문서 (10개):** `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`, `IMPLEMENTATION_SUMMARY.md`, `CHANGELOG.md`, `README.md`, `SECURITY.md`, `LESSONS_LEARNED.md`

### 1.2 감사 중 실행한 명령 및 검증 결과
| 실행 명령 | 결과 | 확인 내용 |
|---|---|---|
| `git pull --ff-only origin main` & `git log --stat 1374a58..db86350` | **완료** (`db86350`) | 2개 커밋, 50개 변경 파일 인벤토리 확보 |
| `PIL_DIR=... PYTHONPATH="src:${PIL_DIR}" pytest -q --tb=short` | **570 passed** *(2 failed: 감사 VM `panda3d` 미설치 전용 `--self-check` 서브프로세스 2건)* | `panda3d` 비의존 570개 전량 통과; `test_gfx_phys_tier1.py:2143` Pillow 14 `getdata()` deprecation 경고 16건 확인 |
| `gh run view 51778087889 --log` (`2aa7d70` CI 실증) | **PASS** (`completed/success`) | Linux `Headless Tests` **`572 passed`**, Linux `Offscreen Smoke` `ci_smoke.png` 생성(GLSL 컴파일 오류 `0`건), Windows `VoxelFrontier.exe --self-check` **`self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True`** |
| `python3 -m compileall -q src tests packaging` & `ruby -ryaml` | **PASS** (exit `0`) | 전 소스·테스트·패키징 구문 및 2개 CI YAML 정상 |
| 3-Pass AST/교차검증 (`scan_security_ast`, `scan_engine_isolation_ast`, i18n/EventKind/PhysicsCue/circular-import) | **완료** | 43개 파일 보안 AST 위반 `0`건, 엔진 격리 위반 `0`건, 순환 import `0`건, `ko.json` `430/430` 누락·고아 `0`건, `EventKind` `34/34`, `PhysicsCue` `10/10` |
| 인메모리 재현 프로브 (`DBG-F015`, `DBG-F016`, `DBG-F018`) | **재현 확인** | `DBG_F015_{rowboat,drop,boss}: before=False, after=True`; `DBG_F016_boss_stuck: moved=0.000000`; `entity_renderer.py:704` `"knockback_dir"` vs `bosses.py:1041,1092` `"knock_dir"` 확인 |

---

## 2. Excluded Scope

| 제외 대상 | 제외 사유 | 비고 |
|---|---|---|
| `.git/`, `.pytest_cache/` | VCS 메타데이터 및 테스트 런타임 캐시 | 감사 대상 제품 코드 아님 |
| 감사 VM 로컬 `panda3d`/`ursina` 실행(`--self-check` 서브프로세스 2건 및 `xvfb-run` 오프스크린 스모크) | 본 감사 VM에 `ursina`/`panda3d` 미설치 | 동일 코드 커밋 `2aa7d70`에 대한 GitHub Actions Run `51778087889` (`572 passed`, `Offscreen Smoke` `ci_smoke.png`, `Windows exe self-check OK`) 실증 로그로 대체 검증 |
| 실기기 Windows 물리 GPU(Intel/AMD/NVIDIA GLSL 1.30 드라이버) · OpenAL 오디오 · 수동 플레이 | 원격 Linux VM 및 CI 러너 환경 한계 | 사용자 실기기 Windows 최종 확인 대상 |

---

## 3. Pass 1: Implementation Compliance Findings (`Re-audit #1` + 신규)

### 3.1 Turn 4 Finding 재감사 결과

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `IMP-F011` (`Re-audit #1`) | **`Verified`** | `app.py`, `game/simulation.py`, `game/transport.py`, `render/hud.py`, `data/i18n/ko.json`, `spec.md`, `README.md`, `designs.md`, `CHANGELOG.md`, `tests/test_turn4_audit_regressions.py` | `app.py:934-935` `_on_input("x")` → `reclaim_nearest_vehicle()` → `sim.reclaim_vehicle()` 실게임 입력 연결, 모달 차단 가드(`L897-906,920`), HUD 프롬프트 `[F] {label}  \|  [X] 회수`(`hud.py:2099-2100`), 키 안내(`ko.json:402`) 및 문서 반영 완료. `test_imp_f011_xpf_f004_...` PASS | 없음 |
| `IMP-F012` (`Re-audit #1`) | **`Verified`** | `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `IMPLEMENTATION_SUMMARY.md`, `CHANGELOG.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`, `README.md`, `SECURITY.md`, `LESSONS_LEARNED.md` | 전 10개 문서 헤더 `0.5.0` 통일, `0.4.0 유지`/`328 passed`/`1,117 LOC`/`vf-exe-smoke` 모순 제거, `spec.md` §8 전 파일(42개 `.py`, 25개 루트 테스트, `audit_report_1~4.md`) 및 `IMPLEMENTATION_SUMMARY.md`(`42`모듈 `22,403 LOC`, `572`테스트, Run `51778087889`) 일치 | Turn 4 이후 추가된 26키/12 LOC 일부 잔여 표기는 `IMP-F014`로 분리 |
| `IMP-F013` (`Re-audit #1`) | **`Verified`** | `app.py`, `game/{simulation,bosses,lifestyle}.py`, `render/entity_renderer.py`, `data/i18n/ko.json`, `tests/test_turn4_audit_regressions.py` | 42개 모듈 전체 AST 스캔 결과 사용자 대면 하드코딩 한국어 UI/토스트/프롬프트 `0`건(Win32 부트스트랩 폴백 제외), `toast.backpack_empty` 키 통일, `test_imp_f013_...` PASS | 없음 |

> **신규 그래픽·물리 업그레이드(`2aa7d70`) Pass 1 정합성 검증:** `render/shaders.py`(9/9), `render/mesh_builders.py`(9/9), `render/vfx.py`(14/14) 전 공개 심볼이 실사용 배선되었으며, `PhysicsCue` `10/10`, `EventKind` `34/34`, `ko.json` `430/430`키, `ATLAS_VERSION=3`, `SYNTH_VERSION=2`(29 WAV), Pause `그래픽 품질` 토글·비네트 Z-레이어 모두 문서 계약과 일치하며 고아 기능 `0`건입니다.

### 3.2 Turn 5 신규 Finding (Pass 1)

#### [IMP-F014] `spec.md`·`designs.md`·`LESSONS_LEARNED.md` 내 Turn 4 직후 갱신 누락 수치(`404키`/`1,391 LOC`) 및 `nearest_reclaimable_vehicle` 시그니처 누락

- **Pass:** Implementation
- **Pattern:** `IMP-004` (Documentation Drift) / `DOC-BACKFILL-001`
- **Area:** 기준 문서 수치/시그니처 (`spec.md`, `designs.md`, `LESSONS_LEARNED.md`)
- **Severity:** `Minor`
- **Status:** `Needs Fix` *(비차단 Minor)*
- **Summary:** Turn 4 보완 과정에서 `ko.json`이 `404 → 430`키로, `simulation.py`가 `1,391 → 1,403` LOC(헬퍼 `13 → 14`종, `nearest_reclaimable_vehicle` 추가)로 갱신되었으나 일부 문서 구절에 직전 수치가 남아 있습니다.
- **Evidence:**
  - `spec.md:20,34`: `404키`로 기재(같은 문서 `spec.md:59,144,473` 및 실제 디스크는 `430`키).
  - `spec.md:166`: `simulation.py`를 `1,391 LOC ... 읽기 전용 헬퍼 13종`으로 기재(실제 및 `IMPLEMENTATION_SUMMARY.md:23`은 `1,403 LOC`, `헬퍼 14종`).
  - `spec.md:312-333` (§11.1 `SimulationEngine` API 시그니처): `reclaim_vehicle(...)`(`L330`)는 기재했으나 신규 공개 메서드 `nearest_reclaimable_vehicle(max_dist: float = VEHICLE_RECLAIM_RANGE) -> str | None`(`simulation.py:648`) 누락.
  - `designs.md:46` & `LESSONS_LEARNED.md:19`: `simulation.py`를 `1,391 LOC`로 표기(`spec.md:17` 버전 설명에도 Turn 4 보완 표기 생략).
- **Expected:** 동일 릴리스 시점의 `spec.md`·`designs.md`·`IMPLEMENTATION_SUMMARY.md` 내 키 수·LOC·공개 API 시그니처가 서로 일치해야 합니다.
- **Actual:** `spec.md` 내부에서조차 `404키`와 `430키`가 공존하고 `nearest_reclaimable_vehicle` 시그니처가 빠져 있습니다.
- **Impact:** 경미한 문서 수치 불일치(기능 영향 없음).
- **Suggested Fix:** `spec.md:17,20,34,166,330`, `designs.md:46`, `LESSONS_LEARNED.md:19`를 `430`키·`1,403` LOC·`헬퍼 14종` 및 `nearest_reclaimable_vehicle` 시그니처로 일치시키세요.
- **Re-audit Method:** 위 라인 교차 대조 및 `404키`/`1,391 LOC` 잔여 검색 `0`건 확인.
- **Owner:** Coder
- **Notes:** `DBG-F015`~`F018` 수정 완료 후 최종 LOC 기준으로 한 번에 정리 권장.

---

## 4. Pass 2: Debug / Engineering Quality Findings (`Re-audit #1` + 신규)

### 4.1 Turn 4 Finding 재감사 결과

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `DBG-F011` (`Re-audit #1`) | **`Verified`** | `game/lifestyle.py`, `render/world_renderer.py`, `tests/test_turn4_audit_regressions.py` | `lifestyle.py:290-298` (`is_crop_hydrated`), `L334-360` (`find_nearby_water`) `get_block_if_loaded` 전환; `world_renderer.py:638-652` (`_sync_crops`) `loaded_chunks` 멤버십 가드 추가. `test_dbg_f011_...` PASS | 신규 병합된 `2aa7d70` 탈것·드랍·보스·접지 그림자 경로에 동일 패턴 회귀 발생 → **`DBG-F015`**로 신규 등록 |
| `DBG-F012` (`Re-audit #1`) | **`Verified`** | `game/simulation.py`, `game/lifestyle.py`, `tests/test_turn4_audit_regressions.py` | `simulation.py:853-860` 모달 전환 직후 조기 반환 및 `p.hp <= 0.0` 즉시 사망 강제, `L884-887` 틱 종료 `mode != GameMode.DEAD` 가드, `lifestyle.py:138,152` `0.0 < p.hp < max_hp` 회복 제한. `test_dbg_f012_...` PASS | 없음 |
| `DBG-F013` (`Re-audit #1`) | **`Verified`** | `game/simulation.py`, `tests/test_turn4_audit_regressions.py` | `simulation.py:670-675` `respawn_player()`에서 `update_loaded_chunks` + `_populate_chunk_landmarks` + 수면 상태 즉시 갱신. `test_dbg_f013_...` PASS | 없음 |
| `DBG-F014` (`Re-audit #1`) | **`Verified`** | `app.py`, `packaging/pyinstaller_entry.py`, `.gitlab-ci.yml`, `tests/test_turn4_audit_regressions.py` | `app.py:1686,1713-1714` `had_saves` 사전 기록; `app.py:1637-1647` `_is_usable_stderr` & `pyinstaller_entry.py:115-128` `devnull` 중복 핸들러 방지·`--smoke-frames=N` 감지; `.gitlab-ci.yml:23,55-57,73-75` `packaging` 컴파일 및 태그-`pyproject.toml` 검증 추가. `test_dbg_f014_...` PASS | 없음 |

### 4.2 Turn 5 신규 Finding (Pass 2 — 그래픽·물리 업그레이드 `2aa7d70`)

#### [DBG-F015] 원거리 탈것(`rowboat`)·드랍 아이템·보스/습격자 및 접지 그림자 프로브가 언로드 청크를 매 틱·매 프레임 무한 재생성 스래싱함

- **Pass:** Debug
- **Pattern:** `DBG-001` (Chunk Streaming Thrashing — `DBG-F011` 동일 결함 계열)
- **Area:** 원거리 엔티티 물리/렌더 청크 조회 (`src/voxel_frontier/game/transport.py`, `src/voxel_frontier/game/bosses.py`, `src/voxel_frontier/render/entity_renderer.py`, `src/voxel_frontier/render/vfx.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix` *(Gate 차단 사유)*
- **Summary:** Turn 4의 작물 스래싱(`DBG-F011`)은 수정되었으나, `2aa7d70`에서 추가된 탈것 물리(`update_vehicles`), 드랍 물리(`update_drops`), 보스/습격자 물리(`update_monsters`), 엔티티 접지 그림자(`entity_renderer._find_ground_y_below`), 바운스 파티클(`vfx.update_particles`)이 모두 `WorldMap.is_solid()`/`is_water()`/`get_block()`/`get_water_surface_y()`(`ensure_chunk()` 강제 로드)를 호출합니다. 그 결과 `simulation.py:870` `update_loaded_chunks()`가 언로드한 원거리 청크가 같은 틱 `L876-882` 및 `entity_renderer.sync()`에서 즉시 재생성·언로드 스래싱됩니다.
- **Evidence:**
  - `src/voxel_frontier/game/transport.py:116-122,333,398,656-668`: `_find_water_y()` / `_step_rowboat()`가 `sim.world.get_water_surface_y()`·`is_water()` 호출.
  - `src/voxel_frontier/game/bosses.py:372,385-393,474-487,557-577,1338-1452`: 52m 디스폰 면제 대상인 `is_boss`/`is_raider` 및 모든 `DropEntity`가 `is_solid`/`get_water_surface_y` 호출.
  - `src/voxel_frontier/render/entity_renderer.py:221-252,1554,1714,1882`: `_find_ground_y_below()`가 모든 탈것(주차된 `minecart` 포함)·몬스터·드랍에 대해 매 프레임 `world.is_solid()`·`world.get_water_surface_y()` 호출.
  - `src/voxel_frontier/render/vfx.py:1121,1194`: 웨이포인트 텔레포트 직후 잔여 바운스 파티클이 `world.is_solid()` 호출.
  - **감사 실증 재현 (seed `4242`, 플레이어 `(200.5, y, 200.5)` 이동 후 `sim.step(0.05, InputState())` 1틱):**
    - `DBG_F015_rowboat: before=False, after=True`
    - `DBG_F015_drop: before=False, after=True`
    - `DBG_F015_boss: before=False, after=True`
- **Expected:** 플레이어의 `LOAD_RADIUS`/`UNLOAD_RADIUS` 밖에 있는 탈것·드랍·보스·그림자·파티클은 언로드된 청크를 강제 생성하지 않고 물리 시뮬레이션 휴면 또는 `get_block_if_loaded()` 기반 안전 조회로 동작해야 합니다.
- **Actual:** 나룻배를 주차해 두거나 사망 드랍/보스를 남기고 웨이포인트 텔레포트·원거리 탐험을 하면 매 프레임 원거리 청크가 언로드→전체 지형 재생성→메시 재구축을 무한 반복합니다.
- **Impact:** 실제 플레이 중 강가 나룻배 주차 후 이동하거나 사망/텔레포트 시 심각한 프레임 드랍과 CPU 스파이크를 유발합니다.
- **Suggested Fix:**
  1. `transport.update_vehicles()`, `bosses.update_drops()`, `bosses.update_monsters()`에서 엔티티가 속한 청크 `(cx, cz)`가 `sim.world.chunks`에 없으면 물리 갱신을 건너뛰고(또는 `get_block_if_loaded` 전용 헬퍼 사용) 휴면 처리하세요.
  2. `entity_renderer._find_ground_y_below()`와 `vfx.update_particles()`에서 언로드 청크는 `get_block_if_loaded()`로만 조회(미로드 시 접지 그림자 숨김/폴백)하세요.
- **Re-audit Method:** 원거리 `rowboat`, `minecart`, `DropEntity`, 보스, 접지 그림자(`_find_ground_y_below`)에 대해 `sim.step()` 및 렌더러 동기화 후에도 언로드 청크 `(0, 0) not in sim.world.chunks`가 유지되는 회귀 테스트 추가 및 PASS 확인.
- **Owner:** Coder
- **Notes:** `WorldMap`에 `is_solid_if_loaded()` / `get_water_surface_y_if_loaded()` 공통 헬퍼를 두면 모든 서브시스템이 일관되게 방어할 수 있습니다.

---

#### [DBG-F016] 보스 AABB 확장 후 `summon_boss()`가 충돌 검증 없이 단일 컬럼에 소환해 나뭇잎/지형에 끼여 영구 정지됨

- **Pass:** Debug
- **Pattern:** `DBG-001` (Collision / Spawn Placement Regression)
- **Area:** 보스 소환 및 충돌 물리 (`src/voxel_frontier/game/bosses.py`, `src/voxel_frontier/world/physics.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix` *(Gate 차단 사유)*
- **Summary:** `2aa7d70`에서 보스 충돌 AABB 반폭이 `0.36`에서 `0.79~0.95`(높이 `3.2~3.6`)로 커졌으나(`bosses.py:384`), `summon_boss()`(`bosses.py:603-621`)는 여전히 나무 `LEAVES`/`WOOD_LOG`를 무시하는 단일 컬럼 `get_terrain_surface_y(bx, bz)`만 참조해 `collides_aabb()` 검사 없이 스폰합니다. `BlockId.LEAVES`는 `solid=True`이므로 나무 근처나 1블록 단차 옆에서 소환된 보스는 스폰 즉시 고체 블록과 겹쳐 `move_and_collide_detailed()`가 모든 X/Y/Z 이동을 거부하고 영구 고정됩니다.
- **Evidence:**
  - `src/voxel_frontier/game/bosses.py:384`: `half_w = min(0.95, max(0.36, edef.size[0] * 0.36))` (`crystal_lord`: `half_w=0.864, height=3.5`).
  - `src/voxel_frontier/game/bosses.py:603-621`: `sy = sim.world.get_terrain_surface_y(bx, bz)` → `pos = Vec3(bx + 0.5, float(sy) + 0.1, bz + 0.5)` (`collides_aabb` 검사 없음).
  - **감사 실증 재현 (기본 시드 `4242`, 기본 스폰 위치에서 `sim.summon_boss("crystal_lord", [])` 후 40틱/`2.0s` 진행):**
    - 스폰 위치 `(0.5, 17.1, 12.5)`에서 `(1, 20, 12)`, `(1, 20, 13)` `LEAVES` 블록과 AABB 중첩.
    - `DBG_F016_boss_stuck: start=(0.5, 17.1, 12.5), end=(0.5, 17.1, 12.5), moved=0.000000`.
- **Expected:** `summon_boss()`는 보스의 실제 `(half_w, height)` AABB가 지형·나무·구조물과 겹치지 않는 충돌 자유 위치를 탐색해 소환해야 합니다.
- **Actual:** 기본 월드 시드(`4242`)의 시작 지점에서 보스 토템을 사용해도 보스가 나무 잎사귀에 끼여 완전히 움직이지 못하는 상태가 재현됩니다.
- **Impact:** 핵심 엔드게임 콘텐츠인 보스 3종 토벌전에서 보스가 추격·패턴 이동을 전혀 하지 못하고 제자리에 고정되어 전투가 망가집니다.
- **Suggested Fix:** `summon_boss()`에서 `half_w = min(0.95, max(0.36, edef.size[0] * 0.36))`, `height = edef.size[1]`로 `collides_aabb(cand, half_w, height, is_solid)`를 검사하고, 충돌 시 주변 반경(`r=0..5`) 나선 탐색 및 수직 오프셋으로 충돌 없는 스폰 좌표를 확보하세요(부유 보스는 나무 수관 위 여유 높이 허용).
- **Re-audit Method:** 기본 시드 `4242` 및 숲 바이옴 나무 밀집 지대에서 보스 3종(`forest_guardian`, `mountain_golem_boss`, `crystal_lord`) 소환 직후 `collides_aabb(...) == False` 및 40틱 후 `moved > 0.5` 회귀 테스트 추가 및 PASS 확인.
- **Owner:** Coder
- **Notes:** 일반 몬스터 스폰(`_update_ambient_spawns` / 야간 습격 스폰)도 대형 몹(`rock_golem` 등)의 `half_w`/`height` 기준 `collides_aabb` 검사를 함께 적용하면 안전합니다.

---

#### [DBG-F017] 시뮬레이션↔렌더러 수직 오프셋 계약 불일치 (`bobber_dip` 상쇄, `hover_offset`·`bob_offset` 이중 적용)

- **Pass:** Debug
- **Pattern:** `DBG-001` (Simulation-Renderer Transform Double-Application)
- **Area:** 낚시 찌·부유 몬스터·나룻배 렌더링 (`src/voxel_frontier/game/lifestyle.py`, `src/voxel_frontier/game/bosses.py`, `src/voxel_frontier/game/transport.py`, `src/voxel_frontier/render/entity_renderer.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** 시뮬레이션 좌표(`bobber_pos.y`, `mob.pos.y`, `veh.pos.y`)가 이미 `bobber_dip`, `hover_offset`, `bob_offset`을 반영하고 있음에도, `entity_renderer.py`가 동일한 오프셋을 한 번 더 가감하여 (1) 낚시 입질 잠수(`bobber_dip`)가 대수적으로 상쇄되고, (2) 부유 몬스터(`crystal_wisp`/`crystal_lord`)가 히트박스보다 ~1블록 높게 떠 있으며, (3) 나룻배가 수면 파고 및 탑승 플레이어 대비 2배 진폭으로 흔들립니다.
- **Evidence:**
  - **낚시 찌:** `lifestyle.py:549-553` (`bobber_dip < 0`으로 잠수 표현, `fs.bobber_pos.y = anchor.y + wave_h + fs.bobber_dip`) ↔ `entity_renderer.py:1596` (`by = bpy + bob - bob_dip` → `+bobber_dip - bobber_dip = 0` 상쇄).
  - **부유 몹:** `bosses.py:473,488-490` (`mob.pos.y`가 이미 `floor_y + mob.hover_offset`) ↔ `entity_renderer.py:1713` (`my + hover_off` 이중 가산 → 지면 위 `2.12`블록 부유, 히트박스는 `1.11`).
  - **나룻배:** `transport.py:403-405,639` (`veh.pos.y`가 `surf_y + 0.02 + wave_h`이고 탑승자 `veh.pos.y + 0.35`) ↔ `entity_renderer.py:1553` (`vy_p + bob_off` 이중 가산 → 파고 2배).
- **Expected:** 수직 오프셋은 시뮬레이션 위치에 이미 반영된 단일 기준(SSoT)을 그대로 렌더링해 시각 모델·히트박스·접지 그림자·탑승 플레이어가 일치해야 합니다.
- **Actual:** 입질 잠수 효과가 상쇄되고 부유 몹·나룻배 시각 위치가 물리/히트박스와 어긋납니다.
- **Impact:** 시각적 완성도 저하 및 부유 몹 조준 체감 괴리.
- **Suggested Fix:** `entity_renderer.py:1553,1596,1713`에서 중복 `bob_off`/`-bob_dip`/`+hover_off` 가감을 제거하고 `tests/test_g4_entities_and_vfx.py:589,613`의 기대 계약을 단일 기준으로 동기화하세요.
- **Re-audit Method:** 입질 시 `bobber` 렌더 Y가 `anchor.y` 아래로 내려가고, 부유 몹 렌더 Y == `mob.pos.y`, 나룻배 렌더 Y == `veh.pos.y`임을 테스트로 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

#### [DBG-F018] `EventKind.HIT` 페이로드 키 불일치(`knock_dir` vs `knockback_dir`)로 방향성 피격 스파크 미도달

- **Pass:** Debug
- **Pattern:** `DBG-001` (Event Payload Key Mismatch)
- **Area:** 전투 VFX 이벤트 소비 (`src/voxel_frontier/game/bosses.py`, `src/voxel_frontier/render/entity_renderer.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** `bosses.py:1041,1092`는 `EventKind.HIT`에 `"knock_dir"` 키로 넉백 방향을 발행하지만(`app.py:1020`은 `("knock_dir", "knockback_dir")` 둘 다 수용), `entity_renderer.py:704`는 `"knockback_dir"`만 조회하여 실전투 중 `vfx.spawn_directional_sparks()`가 한 번도 실행되지 않습니다.
- **Evidence:**
  - `src/voxel_frontier/game/bosses.py:1041,1092`: `knock_dir=[round(kx, 4), round(kz, 4)]`
  - `src/voxel_frontier/render/entity_renderer.py:704-723`: `kb_dir = pl.get("knockback_dir")` → 항상 `None`.
- **Expected:** `entity_renderer.py`가 `"knock_dir"`(및 호환용 `"knockback_dir"`)를 읽어 명중 시 방향성 스파크를 출력해야 합니다.
- **Actual:** 실전투에서 `spawn_directional_sparks`는 도달 불가능한 사코드로 남아 일반 등방성 버스트로만 폴백됩니다.
- **Impact:** M/G4에서 추가된 방향성 타격감 VFX가 실게임에서 작동하지 않음.
- **Suggested Fix:** `entity_renderer.py:704`를 `kb_dir = pl.get("knock_dir") or pl.get("knockback_dir")`로 수정하고, 실제 `bosses.py`가 발행한 `EventKind.HIT` 이벤트를 `EntityRenderer.handle_events()`에 전달해 방향성 스파크 생성을 검증하는 테스트를 추가하세요.
- **Re-audit Method:** `bosses.py` 발행 `EventKind.HIT` → `EntityRenderer.handle_events()` 경유 시 `spawn_directional_sparks` 호출 확인.
- **Owner:** Coder
- **Notes:** Pass 2 참고(`Info`): (a) `render/shaders.py:152,280,307,315,316` `pow(max(..., 0.0), exp)`는 일부 구형 Windows Intel/AMD GLSL 1.30 드라이버의 `pow(0.0, y)` NaN 방어를 위해 `max(..., 1e-5)` 권장, (b) `tests/e2e/test_gfx_phys_tier1.py:2143` Pillow 14 `Image.getdata()` deprecation 경고 16건은 `get_flattened_data()` 전환 권장.

---

## 5. Pass 3: Security Findings (`Re-audit #1` + 신규)

### 5.1 Turn 4 Finding 재감사 결과

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `SEC-F006` (`Re-audit #1`) | **`Verified`** | `render/atlas.py`, `audio/synth.py`, `game/save_store.py`, `SECURITY.md`, `tests/test_turn4_audit_regressions.py` | `atlas.py:725-735,740,779-812` (`_reject_symlink_atlas_path` + `NamedTemporaryFile(O_EXCL)`), `synth.py:25-47,542-564` (`_reject_symlink_cache_dir`/`_file` + `NamedTemporaryFile(O_EXCL)`), `save_store.py:104-109` (`saves_root.is_symlink()` 거부) 모두 구현 및 `test_sec_f006_...` PASS; `SECURITY.md` `0.5.0` 갱신 및 `SEC-F005`·`ATLAS_VERSION=3`·`shaders.py`/`physics.py`/`simulation.py` 상한 반영 확인 | 없음 |

### 5.2 Turn 5 Pass 3 신규 검증 결과
- **신규 `Critical` / `Major` / `Minor` 보안 결함:** **`0`건 (Pass 3 완전 통과)**
- **전체 43개 파일(`src/` + `packaging/`) AST 보안 스캔:** `eval`/`exec`/`__import__`/`pickle`/`subprocess`/네트워크 import **`0`건**.
- **헤드리스 엔진 격리(`core/`, `data/`, `world/`, `game/`, `audio/`):** `ursina`/`panda3d`/`direct` import **`0`건**.
- **신규 G1–G5 보안 경계 검증:** `render/shaders.py` `set_shader_input_safe` 허용 타입·유한성 검증, `DirectionalLight(shadows=False)` 확인, `world/chunk.py:sanitize_world_deltas()` 및 `game/persistence.py` 상한(`_MAX_BASE_STAT=100_000`, `allow_nan=False`), `world/physics.py` `_MAX_PHYSICS_COORD=1e7`, `PhysicsCue` 64/tick 캡 모두 실코드 일치 확인.
- **참고(`Info` 2건, 비차단):**
  1. `SECURITY.md:68-69`: `.tmp` 파일 안전 메커니즘 설명을 실제 구현(`tempfile.NamedTemporaryFile(..., delete=False)`의 `O_CREAT | O_EXCL` 독점 생성)에 맞춰 표현 정밀화 권장(실제 구현이 문서 기술보다 더 안전함).
  2. `.gitlab-ci.yml:75`: `grep -Eq`의 `${PKG_VER}` 점(`.`) 이스케이프 권장(`needs: build_package`의 정확한 `tomllib` 검증이 선행하므로 실위험은 없음).

---

## 6. Cross-Pass Conflicts

- **Turn 4 `XPF-F004` (`Re-audit #1`):** **`Verified`** (`IMP-F011` 실게임 `[X]` 입력·HUD 프롬프트·라이브 입력 회귀 테스트 완료로 해소).
- **Turn 5 신규 Cross-Pass Conflict:** **`0`건**.

---

## 7. Required Fixes Before PASS

| 우선순위 | Finding ID | Pass | 심각도 | 필수 조치 |
|---|---|---|---|---|
| **P1 (필수 — Gate 차단)** | `DBG-F015` | Pass 2 | `Major` | 원거리 `rowboat`/탈것(`transport.py`), 드랍·보스/습격자(`bosses.py`), 접지 그림자(`entity_renderer.py:_find_ground_y_below`), 파티클(`vfx.py`)이 언로드 청크를 `ensure_chunk()`로 재생성하지 않도록 청크 로드 여부 가드 / `get_block_if_loaded()` 전환 + 회귀 테스트 추가 |
| **P1 (필수 — Gate 차단)** | `DBG-F016` | Pass 2 | `Major` | `bosses.py:summon_boss()`에서 보스 AABB(`half_w`, `height`) 기준 `collides_aabb()` 검증 및 충돌 자유 위치 탐색 추가 + 기본 시드 `4242` 보스 3종 이동 회귀 테스트 추가 |
| **P2 (권장 — 동시 반영)** | `DBG-F017` | Pass 2 | `Minor` | `entity_renderer.py:1553,1596,1713`의 `bob_offset`/`bobber_dip`/`hover_offset` 중복 가감 제거(시뮬레이션 위치 단일 기준 통일) 및 관련 테스트 갱신 |
| **P2 (권장 — 동시 반영)** | `DBG-F018` | Pass 2 | `Minor` | `entity_renderer.py:704`에서 `pl.get("knock_dir") or pl.get("knockback_dir")` 조회로 방향성 피격 스파크 연결 및 회귀 테스트 추가 |
| **P3 (권장 — 문서 마무리)** | `IMP-F014` | Pass 1 | `Minor` | `spec.md:17,20,34,166,330`, `designs.md:46`, `LESSONS_LEARNED.md:19`의 `404키`/`1,391 LOC` 잔여 표기 및 `nearest_reclaimable_vehicle` 시그니처 동기화 |

---

## 8. Accepted Risks

- **실기기 Windows GPU(GLSL 1.30 드라이버)·OpenAL 오디오·수동 플레이 체감:** 원격 Linux VM 및 GitHub Actions `windows-latest` 러너에는 물리 게이밍 GPU와 스피커가 없어 Linux `llvmpipe` `xvfb-run` + Windows `VoxelFrontier.exe --self-check`로 대체 검증됨. *(Owner: Human, Review Condition: 실기기 Windows 1회 기동·셰이더·한글 폰트·오디오·마우스 피킹 검증 시 종결)*
- **Windows SmartScreen / 코드 서명 미적용:** `upx=False` 및 `.sha256`로 완화 유지. *(Owner: Human, Review Condition: 공개 배포 확대 시 코드 서명 검토)*
- **3파일 순차 `os.replace()` OS 창 및 `O_NOFOLLOW` 미적용 (`SECURITY.md` §5):** 로컬 싱글플레이 데스크톱 환경에서 수용된 설계 한계. *(Owner: Human/Architect)*

---

## 9. Needs Spec Clarification

- 없음.

---

## 10. Re-audit Checklist

Turn 6 재감사(`docs/audit/audit_report_6.md`) 통과 조건:
1. [ ] `DBG-F015`: 원거리 `rowboat`, `minecart`, `DropEntity`, 보스, `_find_ground_y_below`, `vfx.update_particles` 실행 후 언로드 청크 `(0, 0)`이 재생성되지 않음을 검증하는 회귀 테스트 PASS.
2. [ ] `DBG-F016`: 기본 시드 `4242` 및 숲 지형에서 보스 3종 소환 직후 `collides_aabb == False` 및 40틱 후 정상 이동(`moved > 0.5`) 회귀 테스트 PASS.
3. [ ] `DBG-F017`: 낚시 입질 시 `bobber` 렌더 Y가 수면 아래로 잠기고, 부유 몹·나룻배 렌더 Y가 시뮬레이션 위치와 일치함을 테스트로 검증 PASS.
4. [ ] `DBG-F018`: `bosses.py`가 발행한 `EventKind.HIT`(`knock_dir`)가 `EntityRenderer.handle_events()`에서 `spawn_directional_sparks`를 실제로 호출함을 테스트로 검증 PASS.
5. [ ] `IMP-F014`: `spec.md`, `designs.md`, `LESSONS_LEARNED.md`, `IMPLEMENTATION_SUMMARY.md` 내 키 수·LOC·`nearest_reclaimable_vehicle` 시그니처 일치 확인.
6. [ ] 전체 `pytest`, `compileall -q src tests packaging`, YAML 검증 및 GitHub Actions(`test`, `smoke`, `build-windows`) 전량 PASS.

---

## 11. Final Decision

- **최종 판정:** **`HOLD`**
- **판정 근거:**
  - Turn 4 지적 사항 **9/9 전량 `Verified`**, Pass 3 보안 결함 **`0`건**, Pass 1 구현 정합성(고아 기능 `0`건, `ko.json` `430/430`, `EventKind` `34/34`, `PhysicsCue` `10/10`) 및 CI Run `51778087889` **`572 passed` + Windows `--self-check` 성공**으로 프로젝트 완성도가 크게 향상되었습니다.
  - 다만 동일 커밋(`2aa7d70`)에 대규모 병합된 그래픽·물리 업그레이드에서 **원거리 탈것·드랍·보스·그림자의 무한 청크 스래싱(`DBG-F015`)**과 **기본 시드 보스 소환 시 나뭇잎 끼임 영구 정지(`DBG-F016`)**라는 실증 재현되는 `Major` 런타임 결함 2건이 확인되어 `AI_AUDIT_DOC_STANDARD.md` §9 기준에 따라 **`HOLD`**로 판정합니다.
  - 두 건의 `Major` 수정(및 권장 `Minor` 3건)이 완료되고 추가 대규모 미감사 기능 병합 없이 회귀 테스트·CI가 통과하면 Turn 6 재감사에서 즉시 **`PASS`** 확정 가능합니다.
- **남은 리스크:** `§8 Accepted Risks` 항목.

---

## 12. Coder Handoff

```text
First run `git pull --ff-only origin main` to fetch the latest Turn 5 audit report, then read `docs/audit/audit_report_5.md`.
All 9 Turn 4 findings (`IMP-F011`~`F013`, `DBG-F011`~`F014`, `SEC-F006`, `XPF-F004`) are Verified and Pass 3 Security is 100% clean, while the newly merged graphics/physics upgrade (`2aa7d70`) introduced 2 Major runtime bugs (`DBG-F015`, `DBG-F016`) and 3 Minor items (`DBG-F017`, `DBG-F018`, `IMP-F014`).
Compare each finding with the relevant project documents and actual code, then make the necessary corrections (without merging additional unaudited large features so Turn 6 can close cleanly as PASS):
1. Fix unloaded-chunk reload thrashing (`DBG-F015`): guard `transport.update_vehicles()`, `bosses.update_drops()`, distant `bosses.update_monsters()`, `entity_renderer._find_ground_y_below()`, and `vfx.update_particles()` so unloaded chunks are never regenerated via `ensure_chunk()` (use `sim.world.chunks` membership / `get_block_if_loaded`-backed queries), and add regression tests for distant rowboat, drop, boss, and contact shadows.
2. Fix boss spawn stuck in `LEAVES`/terrain (`DBG-F016`): check `collides_aabb()` with the boss's actual `(half_w, height)` in `bosses.py:summon_boss()` and search a nearby/vertical collision-free position, with regression tests confirming all 3 bosses spawn collision-free and move on seed `4242`.
3. Remove vertical offset double-application/cancellation in `entity_renderer.py` (`bobber_dip`, `hover_offset`, `bob_offset`) so visuals match simulation coordinates (`DBG-F017`).
4. Fix `entity_renderer.py:704` to read `pl.get("knock_dir") or pl.get("knockback_dir")` so directional hit sparks actually fire on `EventKind.HIT` (`DBG-F018`).
5. Sync residual doc numbers (`404키` -> `430키`, `1,391 LOC` -> actual LOC, `nearest_reclaimable_vehicle` in `spec.md` §11.1) and optionally apply the minor `shaders.py` `pow(max(..., 1e-5), ...)` guard (`IMP-F014`).
After correcting the implementation, run `PYTHONPATH=src pytest -v`, `python3 -m compileall -q src tests packaging`, YAML validation, commit and push your changes, confirm GitHub Actions passes, and record the verification results.
```
