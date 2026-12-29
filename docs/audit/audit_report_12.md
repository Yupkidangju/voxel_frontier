# D3D Audit Report — Voxel Frontier (`v0.8.0` Phase 1~4 구현 전수 실실행 종합 감사, Turn 12)

- **감사 기준 문서:** `GHack/AI_AUDIT_DOC_STANDARD.md` (§3, §6–§12, §16 Re-audit Rules), `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_CODING_STANDARD.md`, `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`, `docs/design/v0.8.0_expansion_spec.md`, `DESIGN_DECISIONS.md` (`ADR-015`~`ADR-018`)
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `6966722`, branch `main`, 범위 `bd32b42..6966722`, `77 files changed, +18,325 / -1,796`)
- **이전 감사 리포트:** `docs/audit/audit_report_11.md` (commit `6cbc631`, Turn 11 `v0.7.1` 판정: `PASS`)
- **감사 일시:** `2026-12-29`
- **감사 차수:** Turn `12` (`docs/audit/audit_report_12.md`, 7-에이전트 2-Wave 병렬 스웜 실실행 감사: 5 전문 도메인 감사자 + 2 독립 교차 검증자, **오탐 `0`건**)
- **최종 판정:** **`HOLD`** *(대규모 `v0.8.0` 아키텍처 기반—`data/catalog/` 분할·재수출, `40`블록/`380`아이템/`285`레시피/`15`스킬/`9`상태이상/`40`몬스터(중간보스 `8`·레어보스 `5` 혼합 부하 편대)·3단계 리쉬 AI, Opt-in `registry.json` 초기 비움 + `1,024,000`삼각형 풀리깅 `.glb` → `50.7 KB`/`1,382`삼각형/`128×128` PNG 변환 성공, 엄격 Ursina 8.3 `Button` `3,389/3,389` 통과, 60틱 HUD `.text` 쓰기 `0`건·웜 미니맵 `4.35 ms`, AST 보안/격리 `0`위반, GitHub Actions `52538992254`/`52540561566` `840 passed, 0 warnings` 및 `PYZ.pyz` `57/57` 모듈 번들—은 매우 견고하게 구현됨; 그러나 2중 독립 실실행·적대적 교차 검증에서 **`Critical` 2건**(`DBG-F036` `harvest_yield_bonus` 배치 블록 무한 복제·`34`개 골드 차익거래 루프, `DBG-F037` `large_chest` 저장/재로드 시 내용물 영구 삭제), **`Major` 17건**(`IMP-F024`~`F026`, `DBG-F038`~`F049`, `SEC-F009`~`F010`), **`Cross-Pass Conflict` 1건**(`XPF-F008`, `Critical`), **`Minor` 11건**(`IMP-F027`~`F030`, `DBG-F050`~`F053`, `SEC-F011`~`F013`), **`Info` 6건**이 100% 독립 재현되어 `v0.8.0` 태그 발행 전 `HOLD`로 판정함)*

> **Turn 12 종합 감사 핵심 요약 (2-Wave 7-Worker 독립 교차 검증, 오탐 `0`건):**
> 1. **`v0.8.0` 기반 품질 검증 통과 하이라이트:**
>    - **카탈로그·스킬·몬스터·리쉬 AI 골격:** `BLOCKS=40`, `STRUCTURES=40`, `ITEMS=380`, `RECIPES=285`(`8`제작대, DAG 순환 `0`), `SKILLS=15`(`4`슬롯), `STATUS_EFFECTS=9`, `ENEMIES=40`(`24`일반+`8`중간보스+`5`레어보스+`3`메인보스), `CROPS=6`, `FISHING_LOOT_TABLE=12`, `ko.json` `1,260`키(고아 `0`·하드코딩 한글 `0`). `15/15` 스킬, `9/9` 상태이상(DoT 처치 크레딧·보스 빙결/기절 내성·안전지대/여관 정화), `8/8` 중간보스·`5/5` 레어보스 혼합 부하 편대, 3단계 리쉬(`4.20s` 끼임 귀환, `6.15s` 귀환 텔레포트, `64/96/120m` 디스폰·`elite_camps` 재방문 복원·3일 쿨다운), Turn 9 회귀(`IMP-F020`/`DBG-F029`/`DBG-F030`/`DBG-F033`/`DBG-F035`) 모두 통과.
>    - **Opt-in `.glb` 인프라 & `128×128` 시각 통일:** `data/models/registry.json` 초기 비움(`{"schema_version": 1, "models": {}}`, 번들 `.glb` `0`건), **실측 `1,024,000`삼각형(`39.15 MB`) 풀리깅 `.glb` → `29.8s`, RSS `225.8 MB`, `1,382`삼각형(`50.7 KB`, `790×` 축소), `128×128` RGBA PNG, 정규화 높이 `1.750000m`, 가중치 오차 `2.98e-08`** 변환 성공; `ATLAS_VERSION=4`(`8×8` `512×512`) + 절차적 모델 `128×128` 텍스처(히어로+`40`몹+`5`NPC) 정상 작동.
>    - **CI·보안·성능·테스트 무결성:** AST 보안 `0`위반 · 엔진 격리 `0`위반 · `src/` `numpy` `0`건 · `11/11` SHA-핀 Actions · 기존 수정 테스트 `19/19` 약화 `0`건 · 로컬 `836/840` 통과(실패 `4`건 전부 Linux VM `panda3d` 미설치 전용, `0 warnings`) · **GitHub Actions `52538992254` & `52540561566` `840 passed, 0 warnings`**, 실엔진 Ursina 4방향 제로-롤 스모크 PASS, Windows `VoxelFrontier.exe --self-check OK: i18n=1260 wavs=29 atlas=75499 bytes models=0 frozen=True`, `PYZ.pyz` **`57/57` 모듈(`MISSING=[]`)** · 엄격 `Button` `3,389/3,389` 통과 · 60틱 HUD `.text` 쓰기 `0`건 · 웜 미니맵 `4.35 ms`.
> 2. **Gate 차단 핵심 결함 (`Critical` 2건 + `Major` 17건 + `XPF-F008`):**
>    - **Critical 2건:** (1) `DBG-F036` `harvest_yield_bonus`가 플레이어가 직접 설치한 블록에도 적용되어 `bronze_pickaxe`(+5%)부터 무한 블록·골드 복제(`34`개 차익거래 루프, `hyb=1.0` 시 `10/10` 설치 블록 확정 `1→2` 복제), (2) `DBG-F037` `persistence.py:806`이 `st.structure_type == "chest"`만 인정해 **모든 `large_chest` 내용물이 저장/재로드 시 영구 삭제**.
>    - **Major 17건 (5대 군집):**
>      - **콘텐츠·스킬 계약 (`IMP-F024`~`F026`):** 도달 불가 죽은 아이템 `13`종(`367/380`), 제작 가능하지만 사용 불가한 특수 화살 `6`종+폭탄 `3`종(`9`종), 원거리 투사체 경로에서 `hunters_mark`(+30%)·`berserk_roar`(+12% 흡혈)·`arrow_volley` 관통·`shadow_step` 확정 치명타 전부 누락.
>      - **전투·안전지대·보스·월드 (`DBG-F038`~`F044`):** 안전지대 경계 너머 디버프 주입 + 무제한 공짜 흡혈(`+168.84 HP`), DoT 치사 동일 틱 `vital_surge`/`hp_potion`/`campfire` 부활 및 `DEAD` 직접 호출 무가드, `grappling_hook` 4블록 고체 석벽 관통 텔레포트, 원거리 적/보스 `8/8`종 투사체 `on_hit_status` `0%`(`0/48`), 3페이즈 레어보스 저장 시 2페이즈 절사 + 다중 보스 스냅샷 시 소환 메인보스 소실, 신규 약초 8종 메셔 `_append_herb_cross` 와인딩 반전(`1,468/84,774` 삼각형), 신규 5작물 미성숙 채굴 시 `wheat_seed` 하드코딩 드랍.
>      - **UI·입력 (`DBG-F045`~`F046`):** 가방(`86/380`, `22.6%`) 및 상점(`32/380` 포션 전량) 카테고리 필터 누락, 제작 검색창에서 `'i'`(`ㅑ`) 입력 시 `INVENTORY` 모달 즉시 닫힘.
>      - **Opt-in `.glb` 파이프라인 & 보안 (`DBG-F047`~`F049`, `SEC-F009`~`F010`):** 실제 Panda3D `NodePath`에서 `entity_renderer.py:2283` `.color` `AttributeError` 크래시 + `Actor` 보빙/틴트 무작동, `registry.json` `sha256` 누락/`null` 시 무결성 검증 우회(`--self-check` 통과·변조 파일 로드), `import_glb.py` 높이 `0` 메쉬 `306M×` 폭주 + `--verify` 실패 시 `registry.json` 오염 잔존, `NaN`/`Inf`·범위초과 인덱스(`50/2`) 패스스루, `240B` GLB로 `2.24 GiB` OOM DoS 폭탄(`bufferView` 없는 `accessor.count`) + `IndexError`/`RecursionError`/`bool`-as-`int`.

---

## 1. Audit Scope

### 1.1 Turn 12 감사 대상 (`bd32b42..6966722`)
- **프로젝트 경로:** `/home/antigravity/Yupkidangju/voxel_frontier` (`main` @ `6966722`, `77 files changed, +18,325 / -1,796`)
- **대상 커밋 (2건):**
  - `977ca97`: `Implement v0.8.0 Phases 1-4 (5x content, leash AI, opt-in GLB pipeline, HUD overhaul)` (`77 files`)
  - `6966722`: `docs: record v0.8.0 GitHub Actions CI verification (run 52538992254)` (`4 files`)
- **2-Wave 7-Worker 스웜 구성:**
  - **Wave 1 (5 전문 감사자):** `p1-catalog-t12` (카탈로그·채집·경제·메셔·영속화·문서·테스트 변경), `p2-combat-t12` (전투·15스킬·9상태이상·40몬스터·중간/레어보스·3단계 리쉬 AI), `p2-glb-t12` (`tools/import_glb.py`·`model_loader.py`·`128×128` 텍스처·`ATLAS_VERSION=4`), `p2-hud-t12` (`hud.py`·`app.py`·모달 격리·Win10 성능), `p3-sec-ci-t12` (보안/AST·전체 로컬 `pytest`·GitHub Actions CI·Windows ZIP/PYZ 포렌식).
  - **Wave 2 (2 독립 교차 검증자):** `verifier-core-t12` (`#40`/`#41` 전수 재현·심각도 교정·신규 크로스시스템 적대 프로브), `verifier-render-t12` (`#38`/`#39`/`#43` 전수 재현·중복 통합·심각도 교정).

### 1.2 감사 중 실행한 결정론적 검증 및 실측 요약
| 검증 항목 | 실행 대상 / 명령 | 실측 결과 |
|---|---|---|
| 구문·공백·YAML | `compileall -q src tests packaging tools`, `git diff --check`, `ruby -ryaml` (2개 CI YAML) | **PASS** (전량 exit `0`) |
| 공급망 & AST 보안/격리 | `.github/workflows/windows-release.yml`, `tests/e2e/_ast_helpers.py` (`src/` + `packaging/` + `tools/`) | **11/11** 40-hex SHA 핀·최소 권한, **`AST_SEC_VIOLATIONS = 0`**, **`AST_ISO_VIOLATIONS = 0`**, **`NUMPY_IN_SRC = 0`** |
| 로컬 전체 `pytest` | `PYTHONPATH="src:${PIL_DIR}" pytest -o cache_dir=/tmp/vf_t12_sec/pytest -q --tb=short -W default` | **`836 passed, 4 failed, 0 skipped, 0 warnings`** (`840` 수집, `566.58s`) — 실패 `4`건 전부 Linux VM `panda3d` 미설치 전용(`test_gfx_phys_tier4.py:470`, `test_g5_camera_hud_smoke.py:1210`, `test_glb_pipeline.py` `--self-check`, `test_settlement_tier5_hardening.py:1192`) |
| GitHub Actions CI 실증 | Runs `52538992254` (`977ca97`) & `52540561566` (`6966722`) | **양 Run `3/3` 활성 Job `success` (`0` Node 20 경고):** `Headless Tests` **`840 passed, 0 failed, 0 warnings`** (`228.86s` / `273.72s`); `Offscreen Smoke` Ursina `8.3.0` 4방향 제로-롤 불변식 + `ci_smoke.png` PASS; `Build Windows` `VoxelFrontier.exe` (`13,267,585 B`) `--self-check OK: i18n=1260 wavs=29 atlas=75499 bytes models=0 frozen=True` (`120 B log`, `saves/` 미생성) |
| Windows CI ZIP 포렌식 | `gh run download 52540561566 -n VoxelFrontier-windows-x64` | `VoxelFrontier-v0.7.1-windows-x64.zip` (`72,080,334 B`) `sha256sum`: **`OK`** (`be01114d...`); 단일 루트 `VoxelFrontier/`, `501` 엔트리, 금지 항목(`saves/`/`logs/`/`numpy`/`pytest`/`tkinter`/`tools/`/`.glb`) **`0`건**; `ko.json` `1,260`키; `data/models/registry.json` `{"schema_version": 1, "models": {}}`; `PYZ.pyz` **`57/57` `voxel_frontier` 모듈(`MISSING=[]`, `EXTRA=[]`)** |
| 대용량 `.glb` 스트레스 | `tools/import_glb.py --backend pure --verify` (합성 `120K` & **`1,024,000`삼각형** 리깅 GLB) | `1,024,000`삼각형 (`39.15 MB`) → **`29.80s`**, Peak RSS `225.81 MB`, `output_tris=1,382`, **`50.7 KB` (`790×` 축소)**, `height=1.750000`, `min_y=0.000000`, `max_w_err=2.98e-08`, `albedo_128.png` `128×128 RGBA` PASS |
| 성능 & HUD 실측 | `seed=4242` 49청크, `seed=42` 미니맵 25회, 60틱 HUD `.text` 스파이, 엄격 `Button` | 웜 청크 생성 `57.58 ms/chunk`(Info: 2차 `hash3f`), 메싱 `33.75 ms/chunk` (`bad_winding=1,468/84,774` `DBG-F043`); 미니맵 **`4.35 ms` 중앙값** (`road_kind_calls=0`); 60틱 HUD `.text` 쓰기 **`0`건**; 엄격 `Button` **`3,389/3,389` PASS** |
| 디스크 & 수정 테스트 | `src/` `58` `.py` (`42,244` LOC), `tools/import_glb.py` (`2,875` LOC), `tests/` `53`모듈 (`840`항목) | `19/19` 수정 기존 테스트 파일 약화·삭제 단언 **`0`건**; `catalog/__init__.py` 100% 재수출 확인 |

### 1.3 `v0.8.0` 도메인별 실실행 검증 매트릭스
| 도메인 | 실실행 검증 범위 | 판정 | 연계 Finding |
|---|---|---|---|
| **1. 카탈로그·채집·경제 (`data/catalog/*`, `economy.py`, `lifestyle.py`)** | `380`아이템/`285`레시피/`8`제작대/`40`블록/`6`작물/`12`어종 도달성·Bellman-Ford(수확 보너스 포함)·문서/i18n | **BROKEN (`Critical` 1, `Major` 3, `Minor` 3)** | `DBG-F036`, `IMP-F024`, `IMP-F025`, `DBG-F044`, `IMP-F027`, `IMP-F028`, `IMP-F030` |
| **2. 월드젠·메셔 (`world/{generator,mesher,chunk}.py`)** | `BlockId 21..39` 5시드 생성·채굴, 와인딩(`double_sided=False`), 49청크 웜 성능 | **BROKEN (`Major` 1, `Info` 1)** | `DBG-F043`, Info (2차 `hash3f`) |
| **3. 인벤토리·영속화 `v4` (`inventory.py`, `persistence.py`, `types.py`)** | `7`슬롯/`10`세트/`54`칸/`36`칸/`large_chest` 왕복, `v1~v3→v4` 마이그레이션, 6종 변조 JSON 퍼징 | **BROKEN (`Critical` 1, `Major` 2, `Minor` 2)** | `DBG-F037`, `DBG-F042`, `DBG-F045`, `DBG-F051`, `SEC-F012` |
| **4. 전투·15스킬·9상태이상·40몬스터·리쉬 AI (`bosses.py`, `combat.py`, `status.py`, `defense.py`)** | `15`스킬·`9`상태이상·`8`중간보스·`5`레어보스·`3`메인보스·혼합 부하·3단계 리쉬/귀환/디스폰·Turn 9 회귀 | **BROKEN (`Major` 5, `Minor` 3, `Info` 1)** | `IMP-F026`, `DBG-F038`~`F041`, `IMP-F028`, `DBG-F050`, `DBG-F051` |
| **5. Opt-in `.glb` 인프라 & `128×128` 렌더 (`tools/import_glb.py`, `render/*`)** | 빈 `registry.json`, `120K`/`1.024M`삼각형 변환, 적대적 GLB 퍼징, Panda3D `NodePath`/`Actor` 실호환, `ATLAS_VERSION=4` | **BROKEN (`Major` 5, `Minor` 2, `Info` 1)** | `DBG-F047`~`F049`, `SEC-F009`, `SEC-F010`, `DBG-F053`, `SEC-F011` |
| **6. HUD·앱 배선·모달 격리·Win10 성능 (`hud.py`, `app.py`, `ui_theme.py`)** | 엄격 `Button` `3,389`개, 60틱 `.text=0`, 미니맵 `4.35 ms`, 검색/필터/핫키/적대 수치 퍼징 | **BROKEN (`Major` 2, `Minor` 4, `Info` 1)** | `DBG-F045`, `DBG-F046`, `IMP-F027`, `IMP-F029`, `DBG-F052`, `SEC-F013` |
| **7. AST 보안·로컬 테스트·GitHub Actions CI·Windows ZIP** | AST 보안/격리, `840` 테스트, CI Runs `52538992254`/`52540561566`, ZIP/PYZ `57/57` | **VERIFIED** *(단, 패키징 Minor 1)* | `IMP-F030` (`pyproject.toml`) |

---

## 2. Excluded Scope

| 제외 대상 | 제외 사유 | 비고 |
|---|---|---|
| `.git/`, `/tmp/vf_t12_*` 임시 캐시·합성 GLB | 감사 중 생성 후 전량 삭제 완료 (`git status -sb` 클린, `tmp_clean`) | 제품 코드 아님 |
| 본 Linux VM 로컬 `panda3d`/`ursina` 의존 테스트 `4`건 | 본 Linux 감사 VM에 `panda3d`/`ursina` 미설치 | 동일 커밋 `977ca97`/`6966722`의 GitHub Actions Runs `52538992254` & `52540561566` (`840 passed, 0 warnings`, 실엔진 `Offscreen Smoke`, Windows `VoxelFrontier.exe --self-check OK`)으로 100% 교차 실증 |
| 실기기 Windows 10 물리 GPU(GLSL 1.30)·OpenAL 오디오 체감 | 원격 Linux VM 및 헤드리스 CI 러너 한계 | `§8 Accepted Risks` 유지 |

---

## 3. Pass 1: Implementation Compliance Findings

### 3.1 Pass 1 `Major` Findings (`3`건)

#### [IMP-F024] 도달 불가능한 죽은 아이템 `13`종 (`ITEMS` `367/380`만 획득 가능)

- **Pass:** Implementation | **Pattern:** `IMP-001` (Orphan Catalog Definitions) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/data/catalog/items_equipment.py:159-161,182,184`, `src/voxel_frontier/data/catalog/items_consumables.py:80-81,87,89,118-121`, `src/voxel_frontier/data/catalog/recipes.py`
- **Summary:** 시작 장비, 상점 22종, 40블록 채굴+보너스, 6작물, 12어종 낚시, 40몬스터 드랍, 4유적 상자, 8마일스톤, 285레시피 전 경로에 대한 도달성 클로저(reachability closure) 검증 결과 `380`종 중 **`13`종 아이템이 어떤 게임플레이 경로로도 영구히 획득할 수 없는 죽은 항목**으로 남아 있습니다.
- **Evidence (독립 재현 및 교차 검증 완료):**
  - 도달 불가 `13`종: `amber_grimoire`, `amber_staff`, `bleed_blade_oil`, `crystal_grimoire`, `frost_staff`, `hunters_tonic`, `mana_draft`, `moonlight_draught`, `recall_scroll`, `sunleaf_brew`, `treant_staff`, `void_elixir`, `warding_salve` (카탈로그·판매가·`ko.json`에만 존재하고 레시피·드랍·상점·유적 어디에도 미등록).
- **Expected / Actual:** `380/380` 전 아이템이 레시피·드랍·상점·유적·낚시 중 하나 이상의 합법적 경로로 획득 가능해야 합니다. 현재 `13`종이 영구 획득 불가입니다.
- **Suggested Fix:** 13종 각각을 적절한 제작대(`alchemy_bench`/`rune_altar`/`workbench`) 레시피 또는 중간/레어보스·유적·상점 획득 경로에 편입하고(동시에 Bellman-Ford 제로-차익거래 유지), `tests/e2e/test_content_integrity.py`에 전 아이템 도달성 클로저 테스트를 추가하세요.
- **Re-audit Method:** 전 획득 경로 도달성 클로저 `len(unobtainable) == 0` 확인.

#### [IMP-F025] 제작 가능한 전투 소비품 `9`종(특수 화살 `6`종 + 폭탄 `3`종) 런타임 사용 불가

- **Pass:** Implementation | **Pattern:** `IMP-001` (Unwired Craftable Combat Items) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/data/catalog/items_consumables.py:107-116`, `src/voxel_frontier/game/simulation.py:1598-1613`, `src/voxel_frontier/game/lifestyle.py:326-336`, `src/voxel_frontier/game/bosses.py:2371-2407`
- **Summary:** `v0.8.0_expansion_spec.md` §3.1에 따라 `smithy_anvil`/`loom_tannery`에서 제작 가능한 **특수 화살 `6`종**(`iron_arrow`, `silver_arrow`, `frost_arrow`, `fire_arrow`, `venom_arrow`, `crystal_arrow`)과 **공격 투척물 `3`종**(`frost_bomb`, `fire_bomb`, `shock_orb`)이 실제 전투·소비 코드 어디에도 연결되어 있지 않습니다.
- **Evidence (2개 에이전트 + 검증자 교차 재현):**
  - `frost_bomb`, `fire_bomb`, `shock_orb`: `_is_consumable_item() == False`, `use_consumable()` → `ActionResult(False, 'toast.no_materials')`, 수량 `5→5` (오직 `smoke_bomb`만 `grant_status="haste"`로 동작).
  - `wood_bow` + `frost_arrow(10)` 사격: `mob_dmg=18.0`, **`frost_arrow_left=10`**, `mob_statuses=[]` (전역 `rg` 기준 6종 화살·3종 폭탄 ID가 `game/combat.py`·`game/bosses.py`에 0회 참조).
- **Expected / Actual:** 활/석궁 사격 시 인벤토리의 특수 화살을 우선 소비해 추가 피해/상태이상을 적용하고, 폭탄 3종은 사용 시 조준/전방 광역 피해+상태이상(`freeze`/`burn`/`stun`+안전지대 차단)을 발동해야 합니다.
- **Suggested Fix:** `bosses.py`/`combat.py` 활 사격 경로에 특수 화살 소비+보너스/상태이상 연동(화살 없을 시 기본 화살 유지) 및 투척 폭탄 3종의 소비·폭발(안전지대 차단·스태미나/쿨타임) 핸들러를 구현하세요.
- **Re-audit Method:** `frost_arrow` 장착/보유 사격 시 수량 `-1` + `chill`/`freeze` 적용 및 `fire_bomb`/`frost_bomb`/`shock_orb` 투척 시 수량 `-1` + AoE 피해/상태이상 + 안전지대 차단 회귀 테스트 PASS 확인.

#### [IMP-F026] 원거리 투사체 경로에서 `hunters_mark`(+30%)·`berserk_roar`(+12% 흡혈)·`arrow_volley` 관통·`shadow_step` 확정 치명타 전부 누락

- **Pass:** Implementation | **Pattern:** `IMP-001` (Skill Contract Parity Gap on Ranged Projectiles) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/game/bosses.py:2849-2907`, `src/voxel_frontier/game/combat.py:669-701`
- **Summary:** `v0.8.0_expansion_spec.md` §3.2의 핵심 원거리·전투 시너지 4종이 근접 경로에만 구현되고 `update_projectiles()`/`arrow_volley`에서 누락되었습니다.
- **Evidence (독립 재현 및 교차 검증):**
  - `hunters_mark`(+30% 피해): 근접 `32 → 41` (`1.281×` PASS), 반면 `bow` `18 → 18`, `staff` `33 → 33`, `arrow_volley` `14 → 14` (**`1.000×` 무효과**).
  - `berserk_roar`(+12% 흡혈): 활 적중(`dmg=23.0`) 후 플레이어 HP `50.0 → 50.0` (`+0.0` 흡혈).
  - `arrow_volley` vs 일렬 배치 2마리 + `_guaranteed_crit_timer=4.0`: `m_front dmg=42.0`, **`m_back dmg=0.0`** (명세: `"부채꼴 5발 관통 화살"` 위반), `crit_timer_left=4.00` (확정 치명타 미적용·미소모).
- **Expected / Actual:** 투사체 적중 시 `hunters_mark` `+30%`, `berserk_roar` `+12%` 흡혈(단, 실제 피해가 발생한 비-안전지대 대상 한정), `arrow_volley` 관통(`pierce_count` + `hit_entity_ids`), 및 `shadow_step` 확정 치명타가 일관 적용되어야 합니다.
- **Suggested Fix:** `ProjectileEntity`에 `piercing: bool`/`hit_ids: set[str]`/`is_crit: bool` 필드를 추가하고 `update_projectiles()` 플레이어 투사체 명중 분기에 `hunters_mark` 배수 및 `berserk_roar`(+장비) 흡혈(실제 피해 발생 시 한정)을 통합하세요.
- **Re-audit Method:** `hunters_mark`+활/지팡이 `+30%`, `berserk_roar`+활 흡혈, `arrow_volley` 2체 관통 및 `shadow_step` 치명타 소모 회귀 테스트 PASS 확인.

### 3.2 Pass 1 `Minor` Findings (`4`건)

- **`[IMP-F027]` (`Minor`, `IMP-004`):** `STATUS_EFFECTS[*].name_key` `9/9`(`status.*`)가 `ko.json`에 누락되어 `tr()` 호출 시 원시 키(`'status.bleed'`) 반환(`status_effects.py`, `ko.json:1249-1257`); `ko.json:32,402` 조작키 안내(`label.controls_hint`, `label.keybinds_body`)에 신규 `X`(4번 스킬)·`K`(스킬 로드아웃) 누락; 상점 구매 탭 `장비` 0건 필터 시 빈 화면 표시(`hud.py:2718-2789`); `INVENTORY` 헤더 버튼은 `스킬 (K)`이나 `app.py:1249`에서 `INVENTORY` 중 `K` 단축키 미동작.
- **`[IMP-F028]` (`Minor`, `IMP-001`):** `crystal_fishing_rod`의 `attack_range=7.5`·`harvest_yield_bonus=0.25`가 런타임(`lifestyle.py:674` `6.5` 하드코딩, `inventory.py:42-61` 미장착)에서 무시되어 기본 낚싯대와 기능 동일; `meteor_strike`가 `0.6s` 예고 없이 즉시 폭발하고 `venom_rain`이 4초 독 장판을 남기지 않으며(`combat.py:703-729, 863-889`), `STATUS_EFFECTS['poison'].dot_per_sec=3.5` vs `status.DEFAULT_STATUS_POWER['poison']=4.0` SSoT 불일치.
- **`[IMP-F029]` (`Minor`, `IMP-001`):** `hud.py:1849-1873, 2022-2038` `_render_item_tooltip()`이 `v0.8.0` 확장 장비 스탯(`crit_chance`, `lifesteal`, `thorns`, `move_speed_mult`, `max_hp_bonus`, `max_stamina_bonus`, `on_hit_effect`, `set_id`)을 전혀 표시하지 않아 `amber_amulet`(`max_hp_bonus=25.0`)·`lucky_ring` 툴팁에 스탯 줄이 아예 없으며, 하단 4슬롯(`offhand/head/boots/accessory`)에 `[정보]` 버튼이 누락됨.
- **`[IMP-F030]` (`Minor`, `IMP-004`):** 루트 문서 잔여 `v0.7.1`/`v3` 드리프트(`spec.md:81-82,218-226,243,266-305,358-387,425,455,534`, `designs.md:137,162,179,185,252-254` `ATLAS_VERSION=3`/`536키`/`8제작탭`, `DESIGN_DECISIONS.md:3`, `IMPLEMENTATION_SUMMARY.md:92,110` 중복 `### 4.2` 및 `L173` `v3`, `SECURITY.md:107` `v3`, `audit_roadmap.md:173` `v3`), `hud.py:105-106` 미사용 `STATUS_NEG_BG`/`STATUS_POS_BG` 임포트, 및 `pyproject.toml:30` `package-data`에 `"data/models/*.json"` 누락(wheel/`pip install` 시 `registry.json` 미포함).

---

## 4. Pass 2: Debug / Engineering Quality Findings

### 4.1 Pass 2 `Critical` Findings (`2`건 — 최우선 Gate 차단)

#### [DBG-F036] `harvest_yield_bonus`가 플레이어 배치 블록에 적용되어 무한 블록 복제 & `34`개 골드 차익거래 루프 발생

- **Pass:** Debug | **Pattern:** `DBG-001` (Conservation Violation / Economy Zero-Arbitrage Break) | **Severity:** **`Critical`** | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/game/simulation.py:1831-1838`, `src/voxel_frontier/game/economy.py:388-401`
- **Summary:** `_mine_block()`(`simulation.py:1831-1838`)이 플레이어가 방금 설치한 블록(`world.deltas` 기록 셀 및 설치 가능 블록 `WOOD_LOG`/`PLANKS`/`BRIDGE_PLANK`/`COBBLESTONE`/`DIRT`/`SAND`/`SNOW` 등)을 다시 캘 때도 `harvest_yield_bonus`를 무조건 적용해 `+1` 추가 드랍을 생성합니다. 초반 장비인 `bronze_pickaxe`(`+0.05`)만 장착해도 기댓값이 `1.05 > 1.0`이 되어 무한 블록·무한 골드 복제가 성립하며, 상위 세팅(`hyb=1.00`)에서는 `10/10` 설치 가능 블록이 매 사이클 확정적으로 `1 → 2`로 2배 증식합니다.
- **Evidence (독립 재현 및 교차 검증 완료):**
  - 초반 `bronze_pickaxe`(`+0.05` `tool` 슬롯 장착): `wood_log` 배치→채굴 `200`회 실실행 → **`214`개 회수(`순이익 +14`)**.
  - 합법 상위 장비(`aether_pickaxe` +0.30, `golden_crown` +0.25, `copper_armor`+`copper_boots` +0.15, `lucky_ring` +0.30 → `hyb=1.00`): `wood_log`, `pine_log`, `frost_log`, `crystal_log`, `planks`, `cobblestone`, `bridge_plank`, `dirt`, `sand`, `snow` **`10/10` 전량 확정 `1 → 2` 복제**.
  - 정확 `Fraction` Bellman-Ford(`hyb=0.05` 기준): 상점 구매 가능 자기복제 블록 `7`종, **`34`개 골드 차익거래 루프**(`10`종 `EV > sell` 위반).
- **Expected / Actual:** `harvest_yield_bonus`는 자연 생성 광석·약초·작물(또는 `world.deltas`에 플레이어가 배치하지 않은 천연 블록)에만 적용되어, 배치→채굴 순수익은 어떤 장비 조합에서도 절대 `1.0×`를 초과할 수 없어야 합니다.
- **Suggested Fix:** `simulation.py:1831-1838`에서 (1) 플레이어가 배치한 좌표(`was_player_placed = (bx, by, bz)` in chunk `deltas` before mining)에는 `harvest_yield_bonus`를 0으로 차단하고, (2) 추가로 `harvest_yield_bonus` 적용 대상 `BlockId`를 천연 채집 전용 블록(광석 12종·약초 8종·덤불/꽃)으로 화이트리스트 제한하며, `tests/test_v080_phase2.py` Bellman-Ford 검증에 `harvest_yield_bonus=1.0` 시나리오를 포함하세요.
- **Re-audit Method:** `hyb=1.0` 장착 상태에서 `10`종 설치 가능 블록 각 `50`회 배치→채굴 시 순증 `0`개 및 `Fraction` Bellman-Ford `0` 차익거래 루프 회귀 테스트 PASS 확인.

#### [DBG-F037] `large_chest` 저장/재로드 시 모든 보관 아이템 영구 삭제 (데이터 손실)

- **Pass:** Debug | **Pattern:** `DBG-002` (Silent Save Data Loss / Corruption) | **Severity:** **`Critical`** *(독립 검증자 `verifier-core-t12`가 `AI_AUDIT_DOC_STANDARD.md` §8 "Data corruption" 기준에 따라 `Major → Critical`로 상향)* | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/game/persistence.py:805-807` (대비 `src/voxel_frontier/game/simulation.py:82`)
- **Summary:** `v0.8.0`에서 추가된 `36`칸 `large_chest` 구조물이 세이브 JSON에는 정상 저장되지만, `restore_snapshot()`(`persistence.py:805-807`)의 고아 상자 정리 로직이 `valid_chest_ids = {st.uid for st in sim.structures.values() if st.structure_type == "chest"}`로 `large_chest`를 누락합니다. 그 결과 게임을 저장 후 다시 불러오면 **`large_chest` 구조물 자체는 남아 있으나 내부에 보관된 모든 아이템(신화 무기·재료 등)이 조용히 영구 삭제**되고, `F`로 열면 빈 `36`칸 상자가 새로 할당됩니다.
- **Evidence (전체 `SaveStore.save_world → load_world → SimulationEngine` 왕복 교차 재현):**
  - `large_chest`에 `architect_aether_blade`(슬롯 0)와 `crystal_shard × 50`(슬롯 35) 보관, 인접 일반 `chest`에 `wood_log × 10` 보관 후 저장→로드:
    - JSON 스냅샷 `loaded_snap.chests`: `large_chest` 키 존재.
    - 복원 후 `sim_re.chests`: 일반 `chest` `wood_log × 10` 유지, **`large_chest` 키 삭제됨(`in sim_re.chests == False`)**; `interact_nearest()` 실행 시 빈 `36`칸 상자 열림(`slot0=None, slot35=None`).
- **Expected / Actual:** `persistence.py:806`은 `simulation.py:82`와 동일하게 `st.structure_type in {"chest", "large_chest"}`를 유효 상자로 인정해 `large_chest`의 36칸 전체를 무손실 복원해야 합니다.
- **Suggested Fix:** `persistence.py:805-807`을 `if st.structure_type in _CHEST_STRUCTURE_TYPES` (`{"chest", "large_chest"}` 공용 상수)로 수정하고 `SaveStore` 디스크 왕복 회귀 테스트를 추가하세요.
- **Re-audit Method:** `large_chest` 슬롯 0·35에 아이템 저장 → `SaveStore.save_world` → `load_world` → `SimulationEngine` 복원 후 36칸 내용물 100% 보존 확인.

### 4.2 Pass 2 `Major` Findings (`12`건)

#### [DBG-F038] 안전지대 경계 너머 디버프 주입 & 무제한 공짜 흡혈 익스플로잇 (7개 공격 스킬 + 근접 + 지팡이 스플래시)

- **Pass:** Debug | **Pattern:** `DBG-001` (Safe-Zone 14-Path Contract Bypass) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/game/combat.py:605-609, 613-666, 703-729, 818-834, 863-889`, `src/voxel_frontier/game/bosses.py:2415-2500, 2837-2888`
- **Summary:** `damage_monster()`가 반환값 없이 안전지대 내 몬스터 피해를 묵살(`return`)하지만, 호출자인 근접 공격·7개 공격 스킬(`whirlwind`, `ground_slam`, `piercing_lunge`, `shield_bash`, `venom_rain`, `frost_nova`, `meteor_strike`)·지팡이 스플래시는 대상의 `_in_safe(mob.pos.x, mob.pos.z)`를 검사하지 않고 **상태이상(`bleed`/`burn`/`poison`/`chill`/`freeze`/`stun`/`armor_break`)과 흡혈 치유(`lifesteal`)를 무조건 적용**합니다.
- **Evidence (독립 재현 및 교차 검증):**
  - 플레이어가 `start_city` 외곽 `1.0m`, `rock_golem`이 안전지대 내부 `1.0m`(`obsidian_sword` + `vampire_cloak` `lifesteal=0.12`):
    - 근접 1회 스윙: `mob_dmg=0.0`, `mob_status=['burn']`, `heal=+5.64`; **25회 스윙: `mob_dmg=0.0`, `heal=+168.84` (무제한 무료 풀힐)**.
    - 7개 공격 스킬 전부: `mob_dmg=0.0`, `heal=+6.24..+52.32` + 디버프 주입(`venom_rain`/`meteor_strike`는 안전지대 `3.5~4.5m` 내부까지 투사, `piercing_lunge`는 안전지대 내부로 돌진 진입).
    - `frost_staff` 스플래시: `mob_in_dmg=0.0`, `mob_status=['freeze']`, **이중 흡혈 `+8.88`**.
- **Suggested Fix:** `damage_monster()`가 실제 적용된 유효 피해(`float` 또는 `bool`)를 반환하도록 바꾸고, 모든 공격·스킬·스플래시 루프에서 `_is_in_safe_zone(sim, mob.pos.x, mob.pos.z)`인 대상은 즉시 `continue`해 피해·디버프·흡혈을 모두 차단하세요(또한 `venom_rain`/`meteor_strike` 착탄 지점과 `piercing_lunge` 돌진도 안전지대 진입 차단).
- **Re-audit Method:** 경계 밖 1m ↔ 안 1m/4m 대상에 근접·7스킬·지팡이 스플래시 실행 시 `mob_dmg=0`, `mob_statuses=[]`, `player_heal=0.0` 회귀 테스트 PASS 확인.

#### [DBG-F039] DoT 치사 동일 틱 자가 부활 & `DEAD`/`hp <= 0` 상태 스킬·소비품·공격 가드 누락

- **Pass:** Debug | **Pattern:** `DBG-002` (Dead-State Invariant Violation / `DBG-F030` Parity Gap) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/game/simulation.py:1215-1226, 1248-1296`, `src/voxel_frontier/game/combat.py:472-520`, `src/voxel_frontier/game/bosses.py:2324-2335`, `src/voxel_frontier/game/lifestyle.py:250-352`
- **Summary:** `simulation.py:1224`에서 플레이어 상태이상 DoT(`burn`/`bleed`/`poison`)가 `p.hp`를 `0.0`으로 떨어뜨린 직후 사망 판정(`_handle_player_death`)이 `L1295`까지 지연됩니다. 그 사이 같은 틱의 스킬(`L1248`)·소비품(`L1260`)·모닥불 상호작용이 실행되어 `0.0 HP` 플레이어가 죽지 않고 부활하며, 직접 API 호출 시에도 `GameMode.DEAD`/`hp <= 0` 가드가 없습니다.
- **Evidence (교차 재현):**
  - `hp=0.2` + `burn`/`bleed`/`poison`(`power=50`) `step(0.05)`: 무조작 시 사망(`mode=dead, hp=0.0`), 반면 동일 틱 `vital_surge` → **`mode=playing, hp=43.70` (`poison` `26.22`)**, `hp_potion` → **`hp=55.00`**, 미점화 `campfire` → **`hp=20.00`**, 모두 `PLAYER_DEAD=False`.
  - `GameMode.DEAD`, `hp=0.0` 직접 호출: `cast_skill('vital_surge')` → `hp=38.0`, `use_consumable('hp_potion')` → `hp=55.0`, `perform_attack()` → `cd=0.32`.
- **Suggested Fix:** `simulation.py:1224` DoT 직후 `if p.hp <= 0.0: self._handle_player_death(events); return events`로 즉시 사망 처리하고, `execute_skill()`, `use_consumable()`, `perform_attack()`, 모닥불 치유에 `sim.mode != GameMode.PLAYING or sim.player.hp <= 0.0` 가드를 추가하세요.
- **Re-audit Method:** 치사 DoT 틱에 `vital_surge`/`hp_potion`/`campfire` 동시 입력 시 `mode == DEAD` 확정 및 `DEAD` 직접 호출 전량 거부 테스트 PASS 확인.

#### [DBG-F040] `grappling_hook`이 몬스터를 4블록 고체 석벽 관통·공허 위로 텔레포트

- **Pass:** Debug | **Pattern:** `DBG-001` (Missing LOS / Swept Collision on Forced Movement) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/game/combat.py:739-784`
- **Summary:** `grappling_hook`이 플레이어와 대상 사이의 지형 LOS/스웹트 충돌 및 착지 지면을 검사하지 않고 목적지 `cand_pos`의 `collides_aabb()`만 확인한 뒤 `mob.pos`를 직접 대입해 고체 벽 너머 몬스터를 벽을 뚫고 끌어옵니다.
- **Evidence (교차 재현):** 플레이어 `x=30.50`, `x=34..35`에 4블록 높이 고체 `STONE` 벽, `rock_golem` `x=36.50` → `cast_skill('grappling_hook')` 실행 시 **`x=36.50 → x=32.30`** 벽 관통 텔레포트; `x=31..35` 공허 구덩이 위로도 지면 확인 없이 `32.30` 공중에 배치.
- **Suggested Fix:** 훅 발사 전 `raycast_voxel` LOS + 안전지대 선분 교차 검사로 벽/안전지대 너머 대상 견인을 차단하고, 이동 시 단계적 스웹트 충돌 및 바닥 고체 확인을 적용하세요.
- **Re-audit Method:** 석벽 너머 몹 `grappling_hook` 시 벽 앞 정지 또는 견인 거부 회귀 테스트 PASS 확인.

#### [DBG-F041] 원거리 일반 몬스터·중간보스·레어보스 `8/8`종 투사체 `on_hit_status` 발동률 `0%`

- **Pass:** Debug | **Pattern:** `DBG-001` (Dropped Status Metadata in Projectile Pipeline) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/game/bosses.py:1439-1457, 1830-1860, 2908-2917`, `src/voxel_frontier/game/entities.py:502-519`
- **Summary:** `goblin_archer`(`poison`), `goblin_shaman`/`iron_crossbowman`/`ancient_rune_sentinel`/`void_architect`(`armor_break`), `frost_wisp`(`chill`), `broodmother_arachne`(`poison`), `frostwyrm_drake`(`freeze`) `8`종이 카탈로그에 `on_hit_status`를 정의하지만, `ProjectileEntity`에 상태이상 전달 필드가 없고 `update_projectiles()`가 `damage_player(..., attacker_mob=None)`을 호출해 투사체 명중 시 상태이상이 단 한 번도 발동하지 않습니다.
- **Evidence (교차 재현, `rng=0.0` 100% 확률 강제):** `8/8`종 원거리 적/보스 투사체 **`0/48` 명중(`0%`)** 상태이상 미적용.
- **Suggested Fix:** `ProjectileEntity`에 `on_hit_status: str | None`, `on_hit_duration: float`, `on_hit_chance: float`를 추가하고 발사 시 `edef`에서 복사한 뒤, `update_projectiles()` 적 투사체 명중(비-안전지대, 실피해 발생 시) 경로에서 `apply_status()`를 호출하세요.
- **Re-audit Method:** `8/8`종 원거리 적/보스 투사체 명중 시 각각의 `on_hit_status` 정상 부여(안전지대 내 0%) 회귀 테스트 PASS 확인.

#### [DBG-F042] 3페이즈 레어보스 저장 시 2페이즈 절사 & 다중 보스 스냅샷 시 소환 메인보스 소실

- **Pass:** Debug | **Pattern:** `DBG-002` (Persistence Truncation & Single-Slot Shadowing) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/game/entities.py:288, 324`, `src/voxel_frontier/game/persistence.py:302, 673-713`
- **Summary:** (1) `MonsterEntity.to_dict()`/`from_dict()`와 `persistence.py`가 여전히 `boss_phase`를 `2 if raw_phase >= 2 else 1`로 클램프해 `v0.8.0` 3페이즈 레어보스 `4`종(`midnight_reaper`, `frostwyrm_drake`, `volcanic_behemoth`, `void_architect`)이 재로드 시 2페이즈로 강등됩니다. (2) `export_snapshot()`이 `active_boss` 단일 슬롯에 첫 `is_boss` 몹을 넣고 루프를 `break`하므로, 야생 중간보스(`goblin_warlord`)가 근처에 있을 때 제단으로 소환한 메인보스(`forest_guardian`)가 저장/재로드 시 영구 소실됩니다.
- **Evidence (교차 재현):** `4/4` 3페이즈 레어보스 `boss_phase 3 → 2`; `goblin_warlord` + 소환 `forest_guardian` 저장/재로드 → `mobs=['goblin_warlord']`(`forest_guardian` 증발).
- **Suggested Fix:** `boss_phase` 상한을 `max(1, min(3, raw_phase))`(또는 `edef.phase`)로 확장하고, `WorldSnapshot` v4에 `active_bosses: list[dict]`(최대 8체, `active_boss` 하위 호환 유지)를 저장·복원하도록 보강하세요.
- **Re-audit Method:** `void_architect` Phase 3 저장/재로드 시 `boss_phase == 3` 유지 및 `goblin_warlord` + `forest_guardian` 동시 저장/재로드 시 2체 모두 보존 확인.

#### [DBG-F043] 신규 약초 8종 메셔 `_append_herb_cross` 와인딩 반전 (`1,468/84,774` 삼각형, `double_sided=False`)

- **Pass:** Debug | **Pattern:** `DBG-001` (Inverted Panda3D `y-up-left` Triangle Winding Regression) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/world/mesher.py:831-836`
- **Summary:** Turn 7/9/10에서 `bad_winding == 0`으로 확립했던 Panda3D `y-up-left` 와인딩 불변식이 `v0.8.0` 신규 `_append_herb_cross()`에서 회귀했습니다. `Quads 0 & 1`(`(p_nw, p_se, t_se, t_nw)` 및 `(p_se, p_nw, t_nw, t_se)`)의 정점 순서와 법선 방향이 반대(`(v1-v0)×(v2-v0)·n = +0.2822 > 0`)여서 모든 신규 약초 8종(`BlockId 32..39`)의 NW-SE 교차면 절반이 뒤집힌 법선/셰이더 조명 결함을 갖습니다.
- **Evidence (교차 재현):** `STONE`/`BERRY_BUSH`/`FLOWER_PATCH` 대조군 `0/48` 반전; `_append_herb_cross(HERB_SUNLEAF)` `4/8` 반전(`+0.282240`); 8종 약초 전체 `32/64` 반전; `seed=4242` 49청크 **`solid bad=1,468/84,774`**, `water bad=0/4,070`.
- **Suggested Fix:** `mesher.py:831-836` Quads 0 & 1의 법선 부호(또는 정점 순회 순서)를 `_append_cross_plant`와 동일하게 교정해 `(v1-v0)×(v2-v0)·n < 0`을 전 삼각형에서 만족시키세요.
- **Re-audit Method:** `40`종 블록 강제 메싱 및 `seed=4242` 49청크 전수 `bad_winding == 0` 회귀 테스트 PASS 확인.

#### [DBG-F044] 신규 5종 작물 미성숙 채굴 시 심은 씨앗 파괴 및 `wheat_seed` 하드코딩 드랍

- **Pass:** Debug | **Pattern:** `DBG-001` (Hardcoded Legacy Drop ID) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/game/simulation.py:1761-1762`
- **Summary:** `simulation.py:1761-1762`가 미성숙 작물 채굴 시 `CROPS[crop.crop_id].seed_item`을 조회하지 않고 `"wheat_seed"`를 하드코딩해 `carrot`, `potato`, `pumpkin`, `frostberry`, `crystal_herb` 씨앗을 심었다가 일찍 캐면 전부 `wheat_seed`로 변질됩니다.
- **Evidence (교차 재현):** `stage=0` 채굴 결과 `wheat → wheat_seed` (PASS), 신규 `5/5`종(`carrot`/`potato`/`pumpkin`/`frostberry`/`crystal_herb`) → **전부 `[('wheat_seed', 1)]`**.
- **Suggested Fix:** `cdef = CROPS.get(crop.crop_id); seed_id = cdef.seed_item if cdef else "wheat_seed"`로 교체하세요.
- **Re-audit Method:** 6종 작물 모두 `stage=0` 채굴 시 각각의 `seed_item` 반환 회귀 테스트 PASS 확인.

#### [DBG-F045] 가방(`86/380`, `22.6%`) & 상점(`32/380` 포션 전량) 카테고리 필터 누락 및 `kind="consumable"` 오정렬

- **Pass:** Debug | **Pattern:** `DBG-001` (UI Filter / Inventory Contract Mismatch) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/render/hud.py:144, 225-240, 2113-2118, 2721, 2790`, `src/voxel_frontier/game/inventory.py:70, 81-106`
- **Summary:** (1) `hud.py:144,2118`이 가방 탭 필터로 `"resource"`를 전달하지만 `inventory.py:97`은 `"material"`/`"materials"`만 처리하고, `inventory.py:96`은 `"consumable"`과 `"seed"`를 누락해 **`86/380`종**(`structure:40`, `consumable:24`[스킬서 9·미끼 5·화살 6·폭탄 4], `block:11`, `seed:6`, `trophy:3`, `vehicle:2`)이 `전체` 외 3개 가방 필터 탭 어디에서도 사라지며 `kind="consumable"` 24종이 정렬 시 원재료 버킷(5)에 섞입니다. (2) `hud.py:225-240` `_item_matches_filter()`가 `"consumable"`에서 `"potion"`을 누락해 **`32/380`종 포션 전량**이 상점 구매·판매 필터 탭(`소비`)에서 누락됩니다.
- **Evidence (교차 재현):** 상점 구매 탭 `{'all': 22, 'gear': 0, 'resource': 13, 'consumable': 7}`(`hp_potion`/`stamina_potion` 누락, 판매 탭 `소비`에서 `hp_potion` 보유 시 빈 화면); 가방 7종 테스트에서 `조약돌`/`작업대`/`밀씨앗`/`tome_shield_bash` 전부 비-`전체` 탭 소실.
- **Suggested Fix:** `inventory.py`와 `hud.py`의 필터 분류 함수를 단일 공용 규칙으로 통합해 `380/380` 모든 `ItemDef.kind`가 반드시 `equipment`/`resource`(`material` 별칭)/`consumable` 중 정확히 하나에 매핑되고 정렬 버킷도 일치하도록 수정하세요.
- **Re-audit Method:** `380/380` 전 아이템이 `gear`/`resource`/`consumable` 합집합에 `100%` 포함됨을 검증하는 테스트 및 상점 `hp_potion` 구매/판매 `소비` 탭 노출 확인.

#### [DBG-F046] 제작 검색 `InputField`에서 `'i'`(`ㅑ`) 입력 시 `INVENTORY` 모달 즉시 닫힘

- **Pass:** Debug | **Pattern:** `DBG-001` (Missing Focused InputField Guard in Global Hotkey Handler) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/app.py:1237-1247`, `src/voxel_frontier/render/hud.py:2232-2237`
- **Summary:** 제작 검색 입력창(`InputField`)에 포커스가 있는 상태에서 영문 `'i'`(예: `"iron"`) 또는 한글 2벌식 `'ㅑ'`를 입력하면 `app._on_input("i")`가 `search_field.active`를 확인하지 않고 인벤토리 토글을 실행해 모달을 즉시 닫아 버립니다.
- **Evidence (교차 재현):** `show_inventory(sim)` → `search_field.active = True` → `app._on_input("i")` → **`app.mode == GameMode.PLAYING`, `modal_children == 0`**.
- **Suggested Fix:** `hud._craft_search_field` 참조를 유지하고 `app._on_input()` 최상단(또는 `Esc` 제외)에서 `getattr(search_field, "active", False)`일 때 단축키(`i`, `k`, `e`, `1..9` 등)를 억제하며 `Enter` 키로 검색 적용을 트리거하세요.
- **Re-audit Method:** `search_field.active=True`에서 `'i'`/`'k'`/`'e'` 입력 시 `INVENTORY` 유지 및 `Esc` 시 정상 닫힘 회귀 테스트 PASS 확인.

#### [DBG-F047] Opt-in GLB 사용 시 실제 Panda3D `NodePath` `.color` `AttributeError` 크래시 및 `Actor` 보빙·틴트 무작동

- **Pass:** Debug | **Pattern:** `DBG-001` (Panda3D `NodePath`/`Actor` vs Ursina `Entity` API Mismatch) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/render/entity_renderer.py:246-256, 677-679, 2270-2284`, `src/voxel_frontier/render/model_loader.py:470-496`
- **Summary:** 기본 빈 `registry.json`에서는 발생하지 않으나, 추후 사용자가 `.glb`를 1개라도 등록하는 즉시 실제 Panda3D 런타임에서 (1) 정적 `.glb`(`base.loader.loadModel` → C++ `NodePath`, `.color` 속성 없음) 몬스터가 `entity_renderer.py:2283`에서 **매 프레임 `AttributeError: 'NodePath' object has no attribute 'color'`로 크래시**하고, (2) 리깅 `Actor`(`NodePath` 파이썬 서브클래스)는 `.position`/`.color` 대입이 Panda3D `setPos()`/`setColorScale()`을 호출하지 않는 죽은 파이썬 속성으로 저장되어 보빙·피격/둔화 틴트가 완전히 작동하지 않습니다.
- **Evidence (엄격 `NodePath`/`Actor` 스텁 교차 재현):** 정적 `StrictPandaNodePath` → 프레임 1 `AttributeError` @ `L2283`; 리깅 `Actor` → `actor._pos=(0,0,0)` / `_color_scale=(1,1,1,1)` 불변(죽은 `__dict__['position']`/`['color']`만 기록).
- **Suggested Fix:** `GlbRigHandle`에 `set_local_offset(x, y, z)`(`setPos` 우선)와 `set_tint(rgba)`(`setColorScale` 우선, 텍스처 GLB의 정상 상태는 중립 `(1,1,1,1)` 유지해 `albedo_128.png`가 `edef.body_color`로 과착색되지 않도록 처리) 메서드를 두고 `entity_renderer.py`에서 일관 호출하세요.
- **Re-audit Method:** `__slots__` 기반 엄격 `NodePath` 및 `Actor` 스텁에서 정적/리깅 GLB 히어로·몬스터·NPC `EntityRenderer.sync()` 20틱 무크래시 및 `setPos`/`setColorScale` 실호출 검증 PASS 확인.

#### [DBG-F048] `tools/import_glb.py` 높이 `0` 퇴화 메쉬 `306M×` 폭주 & `--verify` 실패 시 `registry.json` 비원자적 오염

- **Pass:** Debug | **Pattern:** `DBG-002` (Missing Degenerate-Bound Guard & Non-Atomic Commit-Before-Verify) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `tools/import_glb.py:1941-1942, 1970-1971, 2286-2329`
- **Summary:** (1) 모든 정점의 `y`가 동일한 평면/퇴화 메쉬(`raw_h < 1e-4`)에 대해 `verify=False`로 실행하면 `scale = target_height / 1e-4`가 2중 적용되어 **XZ 좌표가 `±153,124,992` (`306.25M×` 폭주)**된 깨진 `.glb`가 정상 등록됩니다. (2) `verify=True`로 실행하면 `verify_registered_model()`이 `ValueError`를 발생시키지만 이미 파일 3개와 `registry.json`을 덮어쓴 뒤여서 **실패 후에도 `registry.json`에 깨진 엔트리와 산출물 4개가 영구 잔존**합니다.
- **Evidence (교차 재현):** `all y == 5.0` 평면 GLB: `verify=False` → `manifest.height=0.0, aabb=(-153124992..153124992)` 등록 성공; `verify=True` → `ValueError` 발생 후에도 `registry.json`에 `'player:flat_v'` 및 `model.glb`/`albedo_128.png`/`manifest.json` 잔존.
- **Suggested Fix:** Stage 2 정규화에서 `raw_h < 1e-4` 시 즉시 `ValueError`를 발생시키고, 임시 스테이징 디렉터리에서 `verify` 통과 후에만 원자적 교체·`registry.json` 갱신(실패 시 자동 롤백)하도록 수정하세요.
- **Re-audit Method:** 평면 GLB 입력 시 `verify=False`/`True` 모두 `ValueError` 거부 + `registry.json` 및 `models/` 디렉터리 무오염 검증 PASS 확인.

#### [DBG-F049] `tools/import_glb.py`가 `NaN`/`Inf` 정점·가중치·법선·UV·애니메이션 및 범위초과 인덱스(`50/2`)를 `--verify` 포함 통과시킴

- **Pass:** Debug | **Pattern:** `DBG-001` (Missing Float-Finiteness & Index-Bounds Sanitization) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `tools/import_glb.py:432-498, 1537-1728, 2164-2182, 2368-2426`
- **Summary:** 입력 삼각형 수가 `target_tris` 이하인 패스스루 경로 및 스킨/애니메이션/검증 경로에서 비유한 부동소수(`NaN`/`Inf`)와 정점 인덱스 범위(`0 <= idx < v_count`)를 검사하지 않아, 손상된 버퍼가 `model.glb`에 그대로 기록되고 `--verify`까지 통과합니다.
- **Evidence (교차 재현 — 5종 전부 `convert_glb(..., verify=True)` 통과):** `nan_pos_v1` (`nf_pos=3`), `inf_weights` (`inf * (1/inf) = nan`, `nf_w=1`), `nan_nrm_uv` (`nf_nrm=1, nf_uv=1`), `nan_anim` (`nf_anim=1`), `oob_idx_with_nrm` (`indices=[0,1,50]`, `v_count=3`, `max_idx=50/2`); `oob_idx_no_nrm`은 미처리 `IndexError` 크래시.
- **Suggested Fix:** `_extract_bind_pose_geometry()`·`_simplify_*()`·애니메이션/스킨 리더 및 `verify_registered_model()`에서 모든 float 배열 유한성(`math.isfinite`)과 `0 <= idx < v_count`를 강제해 위반 시 `ValueError`를 발생시키세요.
- **Re-audit Method:** 위 6종 변조 GLB 모두 `convert_glb` 단계에서 `ValueError` 거부 확인.

### 4.3 Pass 2 `Minor` Findings (`4`건)

- **`[DBG-F050]` (`Minor`, `DBG-001`):** `_find_clear_loaded_pos`가 야생 중간보스 캠프를 수중(`y < SEA_LEVEL=14`)에 스폰하고 폴백이 `safe_margin`을 무시함(`bosses.py:558-589, 690-725`); 언로드 원거리(`>700m`) 몹이 far-despawn보다 먼저 DoT 틱을 받아 사망 처리(`BOSS_DEFEATED`+골드+미도달 드랍, `bosses.py:1241-1294`); 반복 레어 미끼 소환 시 `MAX_ACTIVE_MOBS=36` 초과(`37+`, `bosses.py:604-634, 830, 902, 1809`); 안전지대 경계에 가로막힌 추적 몹이 `desired_spd=0`으로 4초 `stuck_timer` 미작동 및 탈것 탑승 중 `shadow_step`/`piercing_lunge` 1틱 좌표 탈동기(`bosses.py:1516-1534`, `combat.py:628-647, 731-737`).
- **`[DBG-F051]` (`Minor`, `DBG-002`):** 최대 HP 증가 방어구(`aether` 3피스) 해제 시 `on_equipment_changed()`가 `hp`/`stamina`만 클램프하고 활성 `shield`를 누락해 `shield`가 최대 HP의 `125%`까지 유지됨(`simulation.py:420-430`); `frost_turret`/`flame_turret`이 투사체 발사 틱에 원거리 대상에게 즉시 히트스캔 상태이상 부여(`defense.py:225-249`); 활성 중간/레어보스 저장·재로드 시 살아 있던 호위 부하 `5 → 0` 소실(세이브/로드 1v1 꼼수).
- **`[DBG-F052]` (`Minor`, `DBG-001`):** 플레이 HUD와 여관 모달이 `sim.effective_max_stamina()` 대신 원시 `player.max_stamina`를 사용해 `기력 120/100` 및 게이지 고착 발생(`hud.py:3093-3096, 3693-3697`); 빈 `[X]` HUD 스킬 버튼 클릭이 `_milestones_open`/`_victory_open`/`_skills_open` 오버레이 격리를 우회(`hud.py:1280-1288`, `app.py:875-895`); `app.craft_recipe()`/`app.upgrade_gear()`에 `INVENTORY`·생존 가드 누락(`app.py:761-786`, 정상 UI에서는 `DEAD` 시 미노출이라 `Minor` 교정).
- **`[DBG-F053]` (`Minor`, `DBG-001`):** `model_loader.py`가 `(role, id)`별 검증된 SHA·템플릿 모델 캐시 없이 몹 스폰마다 `model.glb`를 디스크에서 재해싱하고 신규 `Actor`를 생성하며, `GlbRigHandle.destroy()`에서 `root is actor`일 때 `actor.removeNode()`를 2회 중복 호출함(`model_loader.py:42-44, 184-205, 217, 424-491`).

---

## 5. Pass 3: Security Findings

### 5.1 정적 보안·엔진 격리·CI/번들 통과 요약
- `scan_security_ast` (`src/`, `packaging/`, `tools/`): **`0`건 위반**.
- `scan_engine_isolation_ast` (`core/`, `data/`, `world/`, `game/`, `audio/`, `packaging/`): **`0`건 위반**; `src/` `numpy` **`0`건**.
- `.github/workflows/windows-release.yml` **11/11** 40-hex SHA 핀닝·최소 권한, Windows CI ZIP `sha256sum` 일치, 금지 항목 `0`건, `PYZ.pyz` `57/57` 모듈(`MISSING=[]`), `tools/import_glb.py` Blender 서브프로세스 `shell=False` + `--factory-startup` + `--` 인자 분리 + `timeout=300` PASS.

### 5.2 Pass 3 `Major` Findings (`2`건)

#### [SEC-F009] `registry.json`의 `sha256` 누락/`null` 시 GLB 무결성 검증 전면 우회

- **Pass:** Security | **Pattern:** `SEC-004` (Fail-Open Integrity Bypass) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `src/voxel_frontier/render/model_loader.py:317-325` (`validate_model_registry`), `424-436` (`try_build_glb_rig`)
- **Summary:** `SECURITY.md:62`는 모든 등록 `.glb`에 대해 64-hex SHA-256 검증을 강제하고 `--self-check`가 변조 레지스트리에서 종료 코드 `1`을 반환한다고 명시하지만, `model_loader.py:317,424`가 `if expected_sha is not None:` 조건으로 `sha256` 키가 생략되었거나 `null`인 엔트리의 해시 검사를 조용히 건너뜁니다.
- **Evidence (3중 교차 재현):** `sha256` 생략 또는 `null` + `model.glb`를 `b"TAMPERED_ARBITRARY_BYTES"`로 교체 시 `validate_model_registry()` → `(1, [])` (`--self-check` 통과!), `try_build_glb_rig()` → `GlbRigHandle` 반환(`loadModel_called=True`).
- **Suggested Fix:** `expected_sha`를 필수 64-hex 문자열로 강제해 누락/`null`/형식 불일치 시 `validate_model_registry`가 오류를 보고하고 `try_build_glb_rig`가 `None`으로 Fail-Closed 폴백하도록 수정하세요.
- **Re-audit Method:** `sha256` 생략/`null`/빈 문자열 엔트리에 대해 `validate_model_registry` 오류 반환 및 `try_build_glb_rig() is None` 회귀 테스트 PASS 확인.

#### [SEC-F010] `tools/import_glb.py` 240B GLB → 멀티-GB 메모리 고갈(OOM DoS) 폭탄 + `IndexError`/`RecursionError`/`bool`-as-`int`

- **Pass:** Security | **Pattern:** `SEC-003` (Unbounded Allocation DoS / Untrusted Binary Parser Hardening) | **Severity:** `Major` | **Status:** `Needs Fix`
- **Area:** `tools/import_glb.py:441-498, 635-637, 692-694, 754, 861-873, 1569`
- **Summary:** `accessor.bufferView`가 생략된 glTF 2.0 제로-초기화 접근자에 대해 `count` 상한 검사가 없어, 단 **240바이트** GLB 파일 하나로 `parse_glb()`를 통과하고 `_read_accessor_floats()`에서 **`2.24 GiB` 이상의 메모리를 할당**해 `SECURITY.md:63`의 `512 MB` 상한을 무력화합니다. 또한 `images[0].bufferView=999`·짧은 `WEIGHTS_0`에서 `IndexError`, `1,500`중첩 노드 트리에서 `RecursionError`가 발생하고, 정수 검증이 `bool`(`True`/`False`)을 허용합니다.
- **Evidence (교차 재현):** `240 B` GLB(`bufferView` 없음, `VEC3`, `count=10_000_000`) → `120,000,000 B` (`114.4 MiB`, `500,000×` 증폭); `count=200_000_000` (`2.24 GiB`) `parse_glb()` 통과; `images[0].bufferView=999` `IndexError @ L754`; `short_weights` `IndexError @ L1569`; 1,500-depth 노드 `RecursionError @ L861`; `byteOffset: true` 통과.
- **Suggested Fix:** (1) `bufferView is None` 접근자의 `count * element_bytes` 상한(예: `<= 64 MB` 또는 총 정점 상한 `<= 4_000_000`) 강제, (2) 모든 정수 필드에 `not isinstance(v, bool)` 적용, (3) `images.bufferView`·`WEIGHTS_0`/`JOINTS_0` 길이 일치 검증, (4) 노드 순회를 반복 스택 DFS + 깊이 상한(`<= 256`)으로 교체해 전 항목 `ValueError` 반환.
- **Re-audit Method:** 위 5종 적대적 GLB 전부 `ValueError` 즉시 거부 및 메모리 증가 `< 1 MB` 회귀 테스트 PASS 확인.

### 5.3 Pass 3 `Minor` Findings (`3`건)

- **`[SEC-F011]` (`Minor`, `SEC-003`):** `model_loader.py:301-344, 449-451`에서 `registry.json`의 `height: 10**400`이 `try_build_glb_rig()`에서 미처리 `OverflowError`를 발생시키고 `validate_model_registry()`가 `10**400`/`NaN`/`Inf`/`<=0` `height`를 `errs=[]`로 통과시킴 *(인게임 `entity_renderer.py:223`이 예외를 포착해 폴백하므로 `Minor`로 교정)*.
- **`[SEC-F012]` (`Minor`, `SEC-003`/`SEC-004`):** `core/types.py:182-205` `StatusEffectInstance.from_dict()`가 `remaining`/`power = 10**400`에서 `OverflowError`를 발생시키고 `stacks`/`power` 상한이 없음 *(디스크 로드 경로는 `sanitize_status_map`으로 방어되므로 심층 방어 `Minor`)*; `persistence.py:133-150, 183-185, 443-444, 473-496, 578-590, 889-896`이 `unlocked_skills`/`equipped_skills`·`defeated_midbosses`·`defeated_rare_bosses`·`elite_camps[*].enemy_id`에 `SKILLS`/`ENEMIES` 화이트리스트와 슬롯 중복 제거를 적용하지 않으며, 복원된 `shield.power`를 `effective_max_hp() * 0.50` 대신 `10_000.0`까지만 클램프함.
- **`[SEC-F013]` (`Minor`, `SEC-003`):** `hud.py:454, 521, 560, 585-594, 1378, 2054-2057, 3440, 3491, 3660, 4159`에서 `play_seconds=1e308`(`update_hud` 레어보스 펄스 `L4159`), `bonuses=1e308`(`L2054`), `_clamp_vol(1e308)`(`L594`), `_upgrade_delta_label(NaN)`(`L585`), `_cardinal_dir(10**5000)`(`L560`) 등 적대적 수치 입력 시 `OverflowError`/`ValueError`/`TypeError`/`AttributeError` 발생.

---

## 6. Cross-Pass Conflicts

#### [XPF-F008] Pass 1 `v0.8.0` 계약(제로-차익거래·세이브 무결성·14점 안전지대·Opt-in GLB 실엔진 호환) ↔ Pass 2/3 실동작·적대 검증 충돌

- **Pass:** Cross-Pass (`Pass 1 Spec/Contract` ↔ `Pass 2 Live Simulation/Render` ↔ `Pass 3 Security`) | **Pattern:** `DBG-001` / `TEST-001` | **Severity:** **`Critical`** | **Status:** `Hold`
- **Area:** `v0.8.0` 전역 통합 경계(`simulation.py`, `persistence.py`, `economy.py`, `combat.py`, `bosses.py`, `mesher.py`, `inventory.py`, `hud.py`, `app.py`, `model_loader.py`, `entity_renderer.py`, `tools/import_glb.py`)
- **Summary:** `840/840` 테스트가 CI를 통과했으나, 기존 테스트들이 (1) `harvest_yield_bonus=0` 상태의 경제만 검증하고, (2) 일반 `chest`만 저장/재로드 검증하며(`large_chest` 누락), (3) `FakeEntity` 스텁만 사용해 실제 Panda3D `NodePath`/`Actor` API를 검증하지 못하고, (4) 필터 `'all'`과 비-안전지대/비-적대 GLB 해피패스만 통과해 **`2`건의 `Critical`과 `17`건의 `Major` 실동작 결함**이 그대로 유입되었습니다.
- **Suggested Fix:** 본 리포트의 `Critical` 2건 + `Major` 17건(및 권장 `Minor` 11건)을 모두 수정하고, `tests/test_turn12_audit_regressions.py`에 모든 결함을 재현·차단하는 통합 회귀 스위트를 추가해 잠그세요.
- **Re-audit Method:** `tests/test_turn12_audit_regressions.py` + 전체 `pytest` + AST + GitHub Actions(`test`, `smoke`, `build-windows`) 전량 PASS 확인.

---

## 7. Required Fixes Before PASS

| 우선순위 | Finding ID | Pass | 심각도 | 필수 조치 요약 |
|---|---|---|---|---|
| **P0 (즉시 차단)** | `DBG-F036` | Pass 2 | **`Critical`** | `simulation.py:1831-1838` 배치 블록(`deltas`) 및 설치 가능 블록에 `harvest_yield_bonus` 적용 금지 + `hyb=1.0` Bellman-Ford 0-차익거래 검증 |
| **P0 (즉시 차단)** | `DBG-F037` | Pass 2 | **`Critical`** | `persistence.py:805-807` `valid_chest_ids`에 `"large_chest"` 포함 + `SaveStore` 36칸 왕복 테스트 |
| **P0 (Gate 차단)** | `IMP-F024`, `IMP-F025`, `IMP-F026` | Pass 1 | `Major` | 죽은 아이템 `13`종 획득 경로 연결(`380/380`), 특수 화살 `6`종+폭탄 `3`종 런타임 사용 구현, 투사체 경로 `hunters_mark`/`berserk_roar`/`arrow_volley` 관통/`shadow_step` 치명타 연동 |
| **P0 (Gate 차단)** | `DBG-F038`~`DBG-F044` | Pass 2 | `Major` | 안전지대 경계 디버프·무료 흡혈 차단, 치사 DoT 즉시 사망·`DEAD` 가드, `grappling_hook` LOS/벽 충돌, 원거리 적 `8/8`종 `on_hit_status` 전달, 레어보스 Phase 3 및 다중 보스 저장 보존, `_append_herb_cross` 와인딩(`bad_winding=0`), 신규 5작물 미성숙 시 고유 `seed_item` 드랍 |
| **P0 (Gate 차단)** | `DBG-F045`, `DBG-F046` | Pass 2 | `Major` | 가방(`86/380`)·상점(`32/380` 포션) 필터 및 정렬 통일, `search_field.active` 시 `app._on_input` `'i'`/`'k'`/`'e'` 억제 |
| **P0 (Gate 차단)** | `DBG-F047`~`DBG-F049`, `SEC-F009`, `SEC-F010` | Pass 2/3 | `Major` | `GlbRigHandle`/`entity_renderer.py` 실제 Panda3D `NodePath`/`Actor`(`setPos`/`setColorScale`) 호환, `model_loader.py` 필수 64-hex `sha256` Fail-Closed, `import_glb.py` 높이 `0` 거부·원자적 스테이징+`--verify` 롤백·`NaN`/`Inf`/OOB 인덱스 차단·bufferless `accessor.count` OOM 폭탄/깊이/`bool` 방어 |
| **P0 (Gate 차단)** | `XPF-F008` | Cross-Pass | **`Critical`** | 위 전 항목을 잠그는 `tests/test_turn12_audit_regressions.py` 추가 및 전체 `pytest`·CI(`test`, `smoke`, `build-windows`) 통과 |
| **P1 (권장 — 동시 반영)** | `IMP-F027`~`F030`, `DBG-F050`~`F053`, `SEC-F011`~`F013` | Pass 1/2/3 | `Minor` | `status.*` `ko.json` 키·`K`/`X` 안내·`crystal_fishing_rod`·툴팁 확장 스탯·문서/`pyproject.toml` 동기화; 수중 캠프/원거리 DoT/36캡/방패 언클램프/포탑 히트스캔/호위 재로드/HUD `effective_max_stamina`/오버레이 `[X]`/`craft_recipe` 가드/`model_loader` SHA·템플릿 캐시; `height`/`StatusEffectInstance`/`persistence` 화이트리스트/`hud.py` `1e308` 방어 |

### 비차단 관찰 사항 (`Info` — 6건)
1. **`world/generator.py:267`:** 지하 석재 ~92%에서 2차 `hash3f(seed+787)` 호출로 웜 청크 생성 `+19.6%~32%`(`57.58 ms/chunk`, 기존 `r` 비트 재활용 시 절감 가능).
2. **`game/lifestyle.py:194-195`:** `dash_timer > 0` 동안 API 직접 방어구 해제 시 스태미나 언클램프(UI `handle_unequip`은 정상 클램프).
3. **`tools/import_glb.py:1868-1908, 2051-2214` & `tests/test_glb_pipeline.py:454`:** `pure` 백엔드 중복 `_extract_bind_pose_geometry()`(제거 시 1M-tri 변환 시간/RAM 추가 단축), 비-스키닝 강체 애니메이션 미보존, 테스트 L454 `resolve_hero_texture_128(sim.inventory)` 호출 인자 오기.
4. **`enemies.py` & `bosses.py`:** 일반 몬스터 `15`종 `special_pattern` 미실행, 호위 피격 시 리더 비연동, 메인보스 `despawn_radius=128` 비적용(소환 토템 보호 의도 확인 권장), Phase 3 `toast.boss_phase2` 재사용, `bosses.py:1600` `wood_door` 하드코딩.
5. **`app.py:780` / `simulation.py:668`:** `upgrade_gear("body")` 별칭 미지원(UI는 `"armor"` 매핑으로 정상).
6. **`model_loader.py:242,287` / `import_glb.py:1817` / CI `compileall`:** `schema_version != 1`이 `bool(True)` 허용; CI `compileall`에 `tools` 추가 권장.

---

## 8. Accepted Risks

- **실기기 Windows 10 물리 GPU(GLSL 1.30)·OpenAL 오디오 체감:** `v0.8.0` 수정 후 `PASS` 및 태그 발행 시 실기기 1회 플레이 확인 대상. *(Owner: Human)*
- **Windows SmartScreen / 코드 서명 미적용:** `upx=False` + `.sha256` 동봉 유지. *(Owner: Human)*
- **3파일 순차 `os.replace()` OS 창 및 `O_NOFOLLOW` 미적용 (`SECURITY.md` §5):** 로컬 싱글플레이 환경 수용 한계. *(Owner: Human/Architect)*

---

## 9. Needs Spec Clarification

- **메인 소환 보스 원거리 디스폰 정책 (`bosses.py:1268` vs `enemies.py:526,536,546`):** `enemies.py`는 메인 보스 3종에 `despawn_radius=128.0`을 선언하지만 `bosses.py:1268`은 `tier != "main_boss"`로 디스폰을 제외합니다. 제단 소환 비용(토템) 보호를 위해 의도적으로 영구 유지한다면 `enemies.py`/`v0.8.0_expansion_spec.md` 표기를 일치시키세요.
- **죽은 아이템 `13`종 (`IMP-F024`) 및 특수 화살/폭탄 `9`종 (`IMP-F025`):** 모두 활성 레시피·전투 메커니즘으로 연결해 `380`종 완성도를 채울지(권장), 일부를 정리할지 확정하세요.

---

## 10. Re-audit Checklist (Turn 13 `PASS` 통과 조건)

1. [ ] `DBG-F036` (`Critical`): `harvest_yield_bonus=1.0` 장비로 10종 배치 블록 각 50회 배치→채굴 시 순증 `0` 및 Bellman-Ford `0` 차익거래 루프 확인.
2. [ ] `DBG-F037` (`Critical`): `large_chest` 36칸(`slot 0`·`slot 35`) `SaveStore` 디스크 저장/재로드 100% 보존 확인.
3. [ ] `IMP-F024`~`F026` (`Major` 3건): `380/380` 전 아이템 도달성, 특수 화살 `6`종+폭탄 `3`종 런타임 소비·효과, 투사체 `hunters_mark`/`berserk_roar`/`arrow_volley` 관통/`shadow_step` 치명타 확인.
4. [ ] `DBG-F038`~`F044` (`Major` 7건): 안전지대 경계 디버프·무료 흡혈 `0`, 치사 DoT 즉시 사망·`DEAD` 가드, `grappling_hook` 벽 관통 차단, `8/8` 원거리 적/보스 `on_hit_status` 발동, 3페이즈 레어보스 & 다중 보스 저장 보존, `_append_herb_cross` `bad_winding == 0`, 신규 5작물 미성숙 시 고유 씨앗 드랍 확인.
5. [ ] `DBG-F045`~`F046` (`Major` 2건): `380/380` 가방·상점 필터(포션 32종·`consumable` 24종 포함) 100% 노출 및 검색창 `'i'` 입력 시 `INVENTORY` 유지 확인.
6. [ ] `DBG-F047`~`F049`, `SEC-F009`~`F010` (`Major` 5건): 엄격 Panda3D `NodePath`/`Actor` Opt-in GLB 무크래시 + `setPos`/`setColorScale` 동작, `sha256` 누락/`null` Fail-Closed 차단, 높이 `0` 거부 & `--verify` 원자적 롤백, `NaN`/`Inf`/OOB 인덱스 및 `240B` bufferless OOM 폭탄/깊이/`bool` 전부 `ValueError` 거부 확인.
7. [ ] `Minor` 11건 (`IMP-F027`~`F030`, `DBG-F050`~`F053`, `SEC-F011`~`F013`) 및 `XPF-F008` (`tests/test_turn12_audit_regressions.py` + 전체 `pytest` + AST `0` + GitHub Actions 전 Job `success` + `registry.json` 초기 비움 유지) 확인.

---

## 11. Final Decision

- **최종 판정:** **`HOLD`**
- **판정 근거:**
  - `v0.8.0`의 대규모 5배 컨텐츠·3단계 리쉬 AI·Opt-in 100만+ `.glb` 인프라·HUD 개편 골격은 77개 파일 규모에도 기존 `811`개 테스트 무회귀, `AST_SEC=0`/`AST_ISO=0`, `1.024M`삼각형 `.glb` 변환 성공, `57/57` Windows `PYZ.pyz` 번들링, 60틱 HUD `.text` 쓰기 `0`건 등 매우 높은 기본 완성도를 보였습니다.
  - 그러나 2중 독립 실실행 감사에서 **`Critical` 2건**(`DBG-F036` 무한 블록·골드 복제, `DBG-F037` `large_chest` 세이브 데이터 영구 삭제)과 **`Major` 17건**(`IMP-F024`~`F026`, `DBG-F038`~`F049`, `SEC-F009`~`F010`) 및 통합 검증 충돌(`XPF-F008`)이 100% 재현되어 `AI_AUDIT_DOC_STANDARD.md` §9 기준에 따라 **`HOLD`**로 판정합니다.
  - 위 차단 결함을 해소하고 회귀 스위트 및 CI를 통과하면 Turn 13에서 **`v0.8.0` 릴리스 `PASS`**를 승인할 수 있습니다.

---

## 12. Coder Handoff

```text
First run `git pull --ff-only origin main` to fetch the Turn 12 comprehensive `v0.8.0` D3D audit report at `docs/audit/audit_report_12.md`, then read it carefully.

First, great engineering progress: the 5x catalog split/re-export, 15 skills, 9 statuses, 40 monsters (8 mid-bosses + 5 rare bosses + mixed escorts), 3-zone leash/return/despawn AI, Opt-in empty `registry.json`, 1.024M-tri rigged GLB pure-Python conversion (`29.8s` -> `50.7 KB`, `1,382` tris, `128×128` PNG), strict Ursina 8.3 `Button` (`3,389/3,389`), 60-tick HUD `.text` writes (`0`), warm minimap (`4.35 ms`), AST security/isolation (`0` violations), and CI Runs `52538992254`/`52540561566` (`840 passed, 0 warnings`, `57/57` PYZ modules) are solid!

However, dual-verified live adversarial auditing (0% false positives) reproduced **2 Critical** and **17 Major** defects (plus 11 Minor) that must be fixed before `v0.8.0` PASS:

### 1. Critical Gate Blockers (2 — Fix First)
- `DBG-F036` (`game/simulation.py:1831-1838`, `game/economy.py:388-401`): `harvest_yield_bonus` applies to player-placed blocks, enabling infinite block & gold duplication (`34` arbitrage loops starting at `bronze_pickaxe` `+0.05`; `10/10` placeables deterministically double `1->2` at `hyb=1.0`). Disable `harvest_yield_bonus` on player-placed (`deltas`) cells and whitelist it to natural ore/herb/bush/crop blocks only; verify Bellman-Ford with `hyb=1.0`.
- `DBG-F037` (`game/persistence.py:805-807`): `valid_chest_ids` checks `st.structure_type == "chest"` only, permanently wiping all items stored in every `large_chest` on save/reload! Accept `{"chest", "large_chest"}` matching `simulation.py:82`.

### 2. Major Gate Blockers (17)
- **Content & Skill Contracts (`IMP-F024`~`F026`):**
  - `IMP-F024`: Wire the `13` unobtainable dead items (`amber_grimoire`, `amber_staff`, `bleed_blade_oil`, `crystal_grimoire`, `frost_staff`, `hunters_tonic`, `mana_draft`, `moonlight_draught`, `recall_scroll`, `sunleaf_brew`, `treant_staff`, `void_elixir`, `warding_salve`) into valid obtain paths (`380/380` reachable, zero arbitrage).
  - `IMP-F025`: Wire the `9` craftable combat consumables (`iron/silver/frost/fire/venom/crystal_arrow` in bow shots + `frost_bomb`/`fire_bomb`/`shock_orb` throwable AoE+status with safe-zone block).
  - `IMP-F026` (`bosses.py:2849-2907`, `combat.py:669-701`): Apply `hunters_mark` (+30%), `berserk_roar` (+12% lifesteal on real non-safe-zone hits), `arrow_volley` piercing (`piercing`/`hit_ids`), and `shadow_step` guaranteed crit in the projectile pipeline.
- **Combat, Safe-Zone, Bosses & World (`DBG-F038`~`F044`):**
  - `DBG-F038` (`combat.py:605-889`, `bosses.py:2415-2500, 2837-2888`): Make `damage_monster()` return applied damage/bool and skip `_is_in_safe_zone(mob)` targets so melee, 7 offensive skills, and staff splash cannot inject debuffs or grant unbounded free lifesteal (`+168.84 HP`) across safe-zone borders (also block `venom_rain`/`meteor_strike`/`piercing_lunge` into safe zones).
  - `DBG-F039` (`simulation.py:1215-1296`, `combat.py:472-520`, `bosses.py:2324-2335`, `lifestyle.py:250-352`): Trigger `_handle_player_death` immediately when DoT drops `hp <= 0.0` (blocking same-tick `vital_surge`/`hp_potion`/`campfire` resurrection) and guard `execute_skill`/`use_consumable`/`perform_attack`/campfire on `PLAYING` & `hp > 0.0`.
  - `DBG-F040` (`combat.py:739-784`): Add LOS (`raycast_voxel`), safe-zone segment check, swept collision, and ground check to `grappling_hook` so mobs cannot teleport through solid 4-block walls or over void pits.
  - `DBG-F041` (`bosses.py:1439-1457, 1830-1860, 2908-2917`, `entities.py:502-519`): Propagate `EnemyDef.on_hit_status` onto enemy/boss `ProjectileEntity` and apply on non-safe-zone player hit (currently `0/48` across all 8 ranged enemies/bosses).
  - `DBG-F042` (`entities.py:288,324`, `persistence.py:302,673-713`): Preserve `boss_phase` up to `3` for 3-phase rare bosses and persist multiple active bosses (`active_bosses` list with `active_boss` compat) so a nearby mid-boss never drops a summoned main boss on reload.
  - `DBG-F043` (`world/mesher.py:831-836`): Fix inverted Panda3D `y-up-left` winding/normals on Quads 0 & 1 of `_append_herb_cross` (`1,468/84,774` inverted triangles -> `0` bad winding across all 40 blocks).
  - `DBG-F044` (`game/simulation.py:1761-1762`): Drop `CROPS[crop.crop_id].seed_item` instead of hardcoded `"wheat_seed"` when mining immature new crops (`carrot`/`potato`/`pumpkin`/`frostberry`/`crystal_herb`).
- **HUD & Input (`DBG-F045`~`F046`):**
  - `DBG-F045` (`hud.py:144,225-240,2113-2118,2721,2790`, `inventory.py:70,81-106`): Unify Backpack & Shop category filters + sort buckets so all `380/380` items appear in their tabs (fixing `86/380` missing backpack items including `24` `kind="consumable"` and `32/380` missing shop potions).
  - `DBG-F046` (`app.py:1237-1247`, `hud.py:2232-2237`): Retain `hud._craft_search_field` and suppress global hotkeys (`i`, `k`, `e`, etc., except `Esc`) while `search_field.active` is `True` (plus `Enter` submits search).
- **Opt-In GLB Pipeline & Security (`DBG-F047`~`F049`, `SEC-F009`~`F010` — keep `registry.json` empty `{}` by default!):**
  - `DBG-F047` (`entity_renderer.py:246-256,677-679,2270-2284`, `model_loader.py:470-496`): Use Panda3D `setPos`/`setColorScale` helpers on `GlbRigHandle` (with neutral `(1,1,1,1)` base color on textured GLBs) so static `NodePath` doesn't crash with `AttributeError: .color` and rigged `Actor` bobbing/tint actually work.
  - `SEC-F009` (`model_loader.py:317-325,424-436`): Require valid 64-hex `sha256` on every `registry.json` entry (fail-closed in both `validate_model_registry` and `try_build_glb_rig` when omitted/`null`).
  - `DBG-F048` (`tools/import_glb.py:1941-1942,1970-1971,2286-2329`): Reject degenerate `raw_h < 1e-4` meshes with `ValueError`, and run `--verify` in a staging dir before atomically committing/updating `registry.json` (zero leftover pollution on failure).
  - `DBG-F049` & `SEC-F010` (`tools/import_glb.py:432-498,635-694,754,861-873,1537-1728,2164-2182,2368-2426`): Reject `NaN`/`Inf` in positions/weights/normals/UVs/animations, check `0 <= idx < v_count`, cap bufferless `accessor.count` (stopping the 240B -> 2.24 GiB OOM bomb), reject `bool` as `int`, bounds-check `images.bufferView` & `WEIGHTS_0` length, and replace recursive node walk with depth-capped iterative DFS.

### 3. Minor Fixes to Include Simultaneously (11 — `IMP-F027`~`F030`, `DBG-F050`~`F053`, `SEC-F011`~`F013`)
- Add `9` `status.*` keys + `K`/`X` keybind hints to `ko.json`, add Shop Buy empty-state & `K` in `INVENTORY` (`IMP-F027`); wire `crystal_fishing_rod` `7.5` range & `0.25` bonus, align `poison` DoT (`3.5` vs `4.0`) & `meteor_strike`/`venom_rain` (`IMP-F028`); render extended gear stats in `_render_item_tooltip` + `[정보]` buttons on all 7 slots (`IMP-F029`); sync stale `v0.7.1`/`v3` sections in `spec.md`/`designs.md`/`IMPLEMENTATION_SUMMARY.md`/`SECURITY.md`/`audit_roadmap.md`/`DESIGN_DECISIONS.md` and add `"data/models/*.json"` to `pyproject.toml` `package-data` (`IMP-F030`).
- Fix underwater mid-boss camp spawn/unsafe fallback, far-despawn before unloaded DoT kill, `MAX_ACTIVE_MOBS=36` boss-lure cap, safe-zone-border stuck timer & mounted dash desync (`DBG-F050`); clamp `shield` in `on_equipment_changed()`, move turret debuffs to projectile impact, and consider escort persistence on boss reload (`DBG-F051`); use `sim.effective_max_stamina()` in HUD & Inn, guard empty `[X]` click on overlays and `app.craft_recipe`/`upgrade_gear` on `INVENTORY` & alive (`DBG-F052`); cache verified SHA/template in `model_loader.py` & prevent double `removeNode()` (`DBG-F053`).
- Harden `model_loader.py` `height` finiteness/`OverflowError` (`SEC-F011`), `StatusEffectInstance.from_dict()` `OverflowError`/bounds + `persistence.py` v4 `SKILLS`/`ENEMIES` allowlists, `equipped_skills` dedup & `shield` max-HP clamp (`SEC-F012`), and `hud.py` `±1e308`/`NaN`/`10**5000` sanitizers (`L4159`, `L2054`, `L594`, `L585-589`, `L560`, `L454`, etc.) (`SEC-F013`).

Add a comprehensive `tests/test_turn12_audit_regressions.py` locking all findings above, keep `src/voxel_frontier/data/models/registry.json` empty (`models: {}`), run full `pytest`, `compileall -q src tests packaging tools`, YAML & AST checks, commit and push, verify GitHub Actions (`test`, `smoke`, `build-windows`) all pass, and record the verified run ID (do NOT tag `v0.8.0` until Turn 13 re-audit confirms `PASS`).
```
