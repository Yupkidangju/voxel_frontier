# D3D Meta Re-Audit Report #1 — Voxel Frontier (`7f0bba9` / `v0.8.1` 준비 패치 독립 재감사)

- **메타 감사 기준 문서:** `GHack/AI_META_AUDIT_STANDARD.md` (`Standard version 1.0 | 2027-01-01`), `GHack/AGENTS.md` (`D3D Protocol Template Version 1.4`, §0, §4.1, §6.4, §16), 직전 단독 메타 감사 보고서 `docs/audit/meta_audit_report_1.md` (`ddf2fbe`), `spec.md`, `DESIGN_DECISIONS.md`, `SECURITY.md`, `LESSONS_LEARNED.md`, `audit_roadmap.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `7f0bba9`, branch `main`, diff `ddf2fbe..7f0bba9`: `25 files changed, +1,518 / -306`; 현재 릴리스 태그 `v0.8.0` · `pyproject.toml: version = "0.8.0"` 유지 — `v0.8.1` 태그 보류 상태)
- **직전 정기 감사 기준선:** `docs/audit/audit_report_13.md` (Turn 13 `PASS`, `v0.8.0` 정식 릴리스 발행)
- **감사 일시:** `2027-01-01`
- **감사 유형 / 번호:** 단독 메타 재감사 #1 (`docs/audit/meta_audit_report_2.md`, Finding IDs `META-F001`~`META-F010` 보존 + 신규 유입 결함 `META-F011`)
- **정기 감사 게이트 관계 (`AI_META_AUDIT_STANDARD.md` §5):** 본 재감사는 직전 정기 감사(Turn 13 `PASS`)의 게이트 판정을 변경하지 않는 독립 메타 재감사입니다.
- **메타 재감사 최종 판정:** **`HOLD FOR 1-LINE FIX (`META-F011`) — 조건부 통과 (`v0.8.1` 태그 발행 전 `app.py:1328` 1줄 수정 필수)`**

> **핵심 결론 요약 (Impact vs Confidence 분리):**
> 1. **Meta-Audit #1 핵심 고영향 결함 `6/6`건 + 프로세스/마이그레이션 `2/2`건 전량 `Verified`:**
>    - **`META-F001` (`Verified`):** `SEA_LEVEL=14` 불변식 보존 상태에서 `30/30` 시드 실월드 설산 인접 강변 낚시로 `glacier_salmon`·`frost_cod` 포획 실증(`13/30` 시드는 설산 능선 직접 낚시도 성공; 고지대 `h=26, dy=-12` 실엔진 챔질 성공).
>    - **`META-F002` (`Verified`):** 3시드 균형 청크에서 `v0.8.0` 신규 `8`종 광석 전원 지표 노두 `surf > 0` 확인(`TIN_ORE 1,320` ~ `AETHER_ORE 16`), 설산 `SNOW` 비율 `0.08% → 23.3%`, `tin_ore`/`silver_ore`/`rune_stone_ore` 몬스터·유적 보조 드랍 확보, `verify_zero_arbitrage(hyb=0.0 & 1.0)` 아비트라지 `0`건, 거점 보호 블록 훼손 `0`건, 청크 메셔 `bad_solid=0 / bad_water=0`.
>    - **`META-F003` (`Verified`):** `app.py:1911-1913`에서 `modal_open`(`K`/`J`/`Victory`) 시 `sim.step()`·렌더러 동기화·자동저장 중단 확인. `INVENTORY → K` 전환 포함 입력 마비 사망 원천 차단.
>    - **`META-F004` (`Verified`):** `256`캠프 포화(구세이브 잔류 `rare_boss` 및 활성 쿨타임 `256`개 양쪽) 시 신규 중간보스 3일 쿨타임 보존 및 당일 즉시 재스폰 차단, `rare_boss` 처치 즉시 `pop`, `96m+` 이탈·복귀 호위 `5`체 무한 파밍 완전 차단(`respawned_escorts_on_return=0`), 적대적 세이브 `_sanitize_elite_camps` `100%` 방어.
>    - **`META-F005` (`Verified`):** `128×128` 텍스처 1장당 **`58.65 ms → 2.99 ms`**(`19.6×` 가속), `start_city` 5 NPC 클린 빌드 **`294.7 ms → 15.41 ms`**(`19.1×` 가속, 60 FPS 1프레임 `16.67 ms` 이내), NPC 시드 `f"{canonical_role}:{variant_idx}"` 통합으로 30 NPC에서 캐시 `<= 8`건 유지.
>    - **`META-F006` (`Verified`):** 순수 월클럭 기준 `mobs=24, camps=256` **`6.54 → 3.47 ms/틱`**(`-46.9%`, 256캠프 오버헤드 `+1.35 → +0.10 ms/틱`), `mobs=25, camps=256` **`7.44 → 3.87 ms/틱`**(`-48.0%`, 목표 `< 4.0 ms/틱` 달성). 정수 충돌 조회 음수·경계 `4,032`좌표 `mismatches=0`. (단 `71.73 ms` 동기 자동저장 스파이크는 비동기 이관 미실시로 잔여 리스크 유지.)
>    - **`META-F007` (`Verified`), `META-F009` (`Verified`), `META-F010` (`Deferred / Monitored`):** 실월드 도달성 E2E + 양 CI `compileall ... tools`, 레거시 `v3 Lv8 → v4` 6종 스킬 즉시 소급 해금 확인. 전체 로컬 `pytest` **`864 passed, 4 VM-missing panda3d failed, 0 warnings`**(회귀 `0`건).
> 2. **신규 유입 결함 `1`건 적발 — `META-F011` (Medium Impact / Proven, `META-F008` `Partial`):**
>    - `7f0bba9`에서 `META-F008`(`X`키 전투 시 4번 스킬 우선)을 구현한 **`src/voxel_frontier/app.py:1328`**이 존재하지 않는 메서드 `getattr(sim, "current_safe_zone", None)`을 조회해 **`in_safe`가 항상 `False`**로 평가된다(`SimulationEngine`의 실제 메서드는 `is_in_safe_zone()` / `safe_zone_at()` / `current_settlement()`).
>    - 그 결과 안전지대 **내부**에 주차된 탈것(`<= 6m`)을 `X`로 회수하려 할 때 안전지대 성벽 바깥 `16m` 이내에 추적/습격/보스 몹이 있으면 탈것 회수가 막히고 4번 공격 스킬 시전(`safe_zone_no_combat` 차단)이 가로챈다(`spec.md` §9.2 `안전지대 외곽` 명세 위반).
>    - `7f0bba9`에서 `src/`에 추가된 모든 `getattr(...)` 호출을 전수 감사한 결과 오타는 **`app.py:1328` 단 1건**이며, 1줄 수정(`is_in_safe_zone`) + 안전지대 내부 회귀 테스트 1건 추가로 즉시 해결 가능하다.

---

## 1. Scope (재감사 범위 및 변경점)

### 1.1 트리거 및 변경 기준선
- **트리거 (`AI_META_AUDIT_STANDARD.md` §5):** Meta-Audit #1(`docs/audit/meta_audit_report_1.md`, `ddf2fbe`) 후속 수정 커밋 `7f0bba9` 완료에 대한 사용자의 재감사 개시 요청 (*"구현/수정 완료 재감사 개시."*).
- **변경 범위 (`ddf2fbe..7f0bba9`, `25 files changed, +1,518 / -306`):**
  - 런타임 코드 `11`개: `app.py`, `game/{bosses,landmarks,lifestyle,persistence,simulation}.py`, `data/catalog/enemies.py`, `render/{atlas,mesh_builders}.py`, `world/{chunk,generator,physics}.py`
  - CI 워크플로 `2`개: `.github/workflows/windows-release.yml`, `.gitlab-ci.yml`
  - 테스트 `4`개: 신규 `tests/test_meta_audit_1_regressions.py`(`616 LOC`, `9`건), 확장 `tests/e2e/test_content_integrity.py`(`+108 LOC`), 기대치 갱신 `tests/test_tier5_hardening.py`·`tests/test_v080_phase1.py` (단언 약화 `0`건 확인)
  - 문서 `8`개: `spec.md`, `BUILD_GUIDE.md`, `CHANGELOG.md`, `IMPLEMENTATION_SUMMARY.md`, `LESSONS_LEARNED.md`, `README.md`, `audit_roadmap.md`
- **조사 완료 경로:** (1) `7f0bba9` 전 소스·테스트·CI·문서 hunk 정독 및 추가된 `getattr(...)` 전수 검증, (2) `META-F001`~`META-F010` 각각의 독립 라이브 프로브·벤치마크·적대적 경계 테스트, (3) 정적 검증(`compileall`, `git diff --check`, YAML, Opt-in `registry.json`), (4) 타깃 `pytest` `78/78` + 전체 로컬 `pytest` `55`모듈 `868`건 실행.
- **검증 한계 (Unverified Scope):** 본 Linux 감사 VM에는 `panda3d`/`ursina` GPU 컨텍스트와 물리 Windows 10 장치가 없으므로, `--self-check` 서브프로세스 3건 및 `panda3d.core.Filename` 직접 호출 1건(총 4건)과 실기기 Windows 10 GPU/한글 폰트/OpenAL 검증은 GitHub Actions CI 및 실기기 테스트 범위로 남는다.

---

## 2. Finding-by-Finding Re-Audit Status (`META-F001`~`META-F010` 보존 + `META-F011`)

| ID | Meta-Audit #1 요약 | 영향도 | 재감사 상태 | 핵심 실증 결과 (`7f0bba9`) |
|---|---|---:|---|---|
| **`META-F001`** | 설산 수면 `0`개 → 어종 2종·요리 3종 불가 | High | **`Verified`** | `SEA_LEVEL=14` 불변; **`30/30` 시드** 설산 경계 강변 낚시 성공(`13/30` 능선 직접 낚시); `h=26, dy=-12` 실엔진 포획 확인 |
| **`META-F002`** | 신규 `8`광석 `surf=0` · 2.5D 피킹 차폐 · `SNOW 0.08%` | High | **`Verified`** | 3시드 전 `8`광석 **`surf > 0`**, `SNOW` **`23.3%`**, `3`광석 보조 드랍 추가, 아비트라지 `0`, 메셔 `bad=0`, `corrupted_protected=0` |
| **`META-F003`** | `K`/`J` 모달 실시간 틱 및 `INVENTORY → K` 일시정지 해제 | High | **`Verified`** | `app.py:1911-1913` `modal_open` 시 `sim.step()`/렌더/자동저장 중단; `test_meta_f003` + `test_tier5_hardening` 통과 |
| **`META-F004`** | `256`캠프 포화 쿨타임 붕괴 & `96m` 호위 무한 파밍 | High | **`Verified`** | 포화(stale/활성) 양쪽 쿨타임 보존, `rare_boss` 즉시 `pop`, `115m` 이탈·복귀 `respawned_escorts=0`, 적대적 세이브 `100%` 방어 |
| **`META-F005`** | `128×128` 텍스처 `58.65 ms/장`, `start_city` `294.7 ms` 프리즈 | High | **`Verified`** | **`2.99 ms/장`** (`19.6×`), `start_city` 5 NPC 클린 **`15.41 ms`** (`19.1×`), 30 NPC 캐시 `<= 8`건, `numpy` `0`건 |
| **`META-F006`** | 60Hz 캠프 스캔 + 36몹 `sim.step` `7.44–10+ ms` | High | **`Verified`** | `24`몹+`256`캠프 **`3.47 ms/틱`**(`-46.9%`), `25`몹+`256`캠프 **`3.87 ms/틱`**(`-48.0%`, `< 4.0 ms`), 정수 충돌 `0`불일치 *(동기 자동저장 `71.7 ms`는 잔여 리스크)* |
| **`META-F007`** | 카탈로그 자가참조 사각지대 · CI `compileall tools` 누락 | Medium-High | **`Verified`** | 실월드 도달성 E2E(`+108 LOC`) 및 양 CI `compileall ... tools` 추가 *(14개 스텁 통합은 중장기 과제)* |
| **`META-F008`** | `X`키 탈것 회수↔4번 스킬 충돌 (정책·상호작용) | Medium | **`Partial`** | 안전지대 외부 전투 4번 스킬 우선은 동작하나 **`app.py:1328` 오타로 `META-F011` 유입** (안전지대 내부 탈것 회수 파손) |
| **`META-F009`** | 구버전 `v3 Lv8 → v4` 레벨 해금 스킬 미소급 | Low-Medium | **`Verified`** | `v3 Lv8` 로드 즉시 6종 스킬 소급 해금 확인; 명시적 `v4` 서브셋 보존 확인 |
| **`META-F010`** | `hud.py`/`bosses.py`/`simulation.py` 모듈 재비대화 | Medium | **`Deferred / Monitored`** | `hud.py 4,512`, `bosses.py 3,820 (+210)`, `settlements.py 3,349`, `simulation.py 1,981`; 비순환 DAG·헤드리스 격리 유지 (`v0.9.0` 추적) |
| **`META-F011`** *(NEW)* | **`app.py:1328` `current_safe_zone` 메서드명 오타 → 안전지대 내 `X` 탈것 회수 파손** | **Medium** | **`Open` (Proven)** | `hasattr(SimulationEngine, "current_safe_zone") == False` → `in_safe` 항시 `False` → 안전지대 내 주차 탈것 회수 불가(성벽 밖 `16m` 몹 존재 시) |

---

## 3. Detailed Verification Evidence & Newly Introduced Defect

### 3.1 신규 유입 결함 — `META-F011`: `app.py:1328` `current_safe_zone` 오타로 안전지대 내부 `X` 탈것 회수 계약 파손
- **분류:** `invariant violation` / `unintended interaction` | **영향도:** Medium | **확신도:** Proven (라이브 재현 + 코드 전수 `getattr` 감사)
- **의도 출처:** `spec.md` §9.2 (`X`키 규칙: *"비탑승·**안전지대 외곽**·`16m` 내 교전 몬스터 존재·4번 스킬 장착 시 4번 스킬 우선; 그 외 반경 `6.0` 내 배치·탑승 중인 `minecart`/`rowboat` 원자적 회수 우선"*), `app.py:1314` 주석.
- **불변식:** 플레이어가 거점 안전지대 **내부**에 있을 때는 성벽 밖(`<= 16m`)에 몬스터가 있더라도 `X`키가 전투 4번 스킬을 우선하지 않고 근처 탈것 회수를 정상 수행해야 한다.
- **원인 코드 (`src/voxel_frontier/app.py:1328-1330`):**
  ```python
  sz_fn = getattr(sim, "current_safe_zone", None)
  in_safe = bool(sz_fn()) if callable(sz_fn) else False
  if not in_safe:
  ```
  - `src/voxel_frontier/game/simulation.py:864-880`에 정의된 실제 안전지대 메서드는 `safe_zone_at()`, **`is_in_safe_zone()`**, `current_settlement()`뿐이며, **`current_safe_zone`은 존재하지 않는다**(`hasattr(SimulationEngine, "current_safe_zone") == False`).
  - 방어적 `getattr(..., None)`이 오타로 인한 `AttributeError`를 삼키고 `in_safe = False`를 반환함으로써, 안전지대 판정 분기가 **영구 데드코드**가 되었다.
- **최소 재현 및 기대 vs 실측:**
  - 설정: `seed=4242`, 플레이어를 `start_city` 안전지대 내부(`sim.is_in_safe_zone() == True`, 경계 내측 `2m`)에 배치하고 4번 스킬 `frost_nova` 장착, `minecart`를 `1.5m` 거리에 배치, `raider`(`is_raider=True`)를 안전지대 바깥 `6.0m` 거리에 배치 후 `app._on_input("x")` 호출.
  - **기대:** `in_safe == True` → `in_combat == False` → `reclaimed == [True]`, `app._edges.get("x") is None`.
  - **실측:** `in_safe == False` → `in_combat == True` → **`reclaimed == []`, `app._edges.get("x") is True`** → `sim.step()`에서 안전지대 내 공격 스킬 사용이 `safe_zone_no_combat`으로 차단되어, 플레이어는 성벽 밖 몹이 사라지거나 탈것에 직접 탑승하기 전까지 안전지대 안의 탈것을 `X`로 회수할 수 없다.
- **회귀 테스트 누락 원인:** `tests/test_meta_audit_1_regressions.py:509-556` `test_meta_f008_x_key_combat_prioritizes_skill4_over_vehicle_reclaim()`이 안전지대 외부 `(80.5, 80.5)` 시나리오만 검증하고 안전지대 내부 + 경계 외곽 몬스터 분기를 테스트하지 않았다.
- **반증 및 범위 한계:** `7f0bba9`에서 `src/` 전체에 신규 추가된 `47`건의 `getattr(...)` 호출을 전수 검사한 결과 존재하지 않는 속성 오타는 `app.py:1328` **단 1건**뿐이다. 또한 플레이어가 탈것에 탑승 중(`is_riding=True`)이거나 성벽 밖 `16m` 내에 추적/습격/보스 몹이 없으면 안전지대 내 회수는 정상 작동한다.
- **수정 방안 (1줄 + 회귀 테스트 1건):**
  1. `src/voxel_frontier/app.py:1328`: `sz_fn = getattr(sim, "is_in_safe_zone", None)`으로 교체(필요 시 `safe_zone_at` 폴백).
  2. `tests/test_meta_audit_1_regressions.py` `test_meta_f008...`: `start_city` 안전지대 내부(`sim.is_in_safe_zone() is True`) + 경계 밖 `<= 16m` `raider`/추적 `wolf` + `<= 6m` `minecart` 상태에서 `app._on_input("x")`가 탈것을 회수(`reclaimed == [True]`, `edges.get("x") is not True`)하는 단언 추가.

---

### 3.2 `META-F001`~`META-F010` 독립 검증 수치 요약

| 항목 | Meta-Audit #1 (`59f9ec0`) | Meta Re-Audit #1 (`7f0bba9`) | 독립 검증 세부 근거 |
|---|---:|---:|---|
| **`META-F001` 설산 어종** | `0/30` 시드 (`water_cols=0`) | **`30/30` 시드** (`bank=30/30`, `ridge=13/30`) | `SEA_LEVEL == 14` 유지; `WorldMap.get_biome()` `ensure_chunk` 미호출 확인; `seed=4242, h=26, dy=-12` 실엔진 낚시 `cast_active=True → still_active_1.5s=True → caught=['glacier_salmon']` |
| **`META-F002` 8종 광석 지표** | 8종 전원 `surf = 0`, `SNOW 0.08%` | **8종 전원 `surf > 0`**, **`SNOW 23.3%`** (`465/1993`) | 3시드 합계: `TIN 1320`, `SILVER 277`, `OBSIDIAN 253`, `AMBER 178`, `FROST_IRON 34`, `ANCIENT_GOLD 27`, `RUNE_STONE 26`, `AETHER 16`; `no_foliage_mask`/`in_sanctuary`/`sample_column` 무손상; `corrupted_protected=0`; 메셔 `25`청크(`39,664` tris) `bad_solid=0, bad_water=0`; `verify_zero_arbitrage(0.0 & 1.0)` `(1.2797, 374, 295)` 아비트라지 `0` |
| **`META-F003` 모달 일시정지** | `K`/`J` 중 `1.80s` (`36`틱) 사망 | **`0`피해 / `sim.step()` 미호출** | `app.py:1911-1913` `modal_open` 분기에서 `sim.step`, `wr.sync`, `er.sync`, 자동저장 스킵; `test_tier5_hardening.py` 정당한 의미 갱신(약화 `0`건) |
| **`META-F004` 캠프·호위** | `256` 포화 당일 재스폰 / `96m` 호위 `5`체 무한 리스폰 | **당일 재스폰 `None` / 호위 복귀 `0`체** | 256 stale `rare_boss` & 256 활성 쿨타임 포화 모두 신규 처치 보존(`len=256`); `kill_monster`에서 `mob` 제거 후 `surviving` 산출(`5→2→0`, `115m` 복귀 `0`, 3일 주기 유지); 적대적 `remaining_escorts`/`escorts_day` 세이브 정화 `100%` |
| **`META-F005` `128×128` 텍스처** | `58.65 ms/장`, `start_city` `294.7 ms` | **`2.99 ms/장`** (`max 3.35`), **`start_city` `15.41 ms`** | **`19.6×` / `19.1×` 가속**; `hero` `128×128 RGBA`, `deterministic=True`, `unique_rgba=196`; `mesh_builders.py:1659` `f"{canonical_role}:{variant_idx}"` 통합으로 30 NPC 캐시 `<= 8`건; `src/` `numpy` `0`건 |
| **`META-F006` `sim.step()`** | `24`몹+`256`캠프 `6.54 ms`, `25`몹+`256`캠프 `7.44 ms` | **`3.47 ms/틱`** (`-46.9%`), **`3.87 ms/틱`** (`-48.0%`) | `mobs=24, camps=0`: `5.19 → 3.37 ms` (`-35.1%`); 256캠프 2Hz 스로틀로 캠프 비용 `+1.35 → +0.10 ms/틱`; 정수 고체/물 조회 음수·경계 `4,032`좌표 `mismatches=0`, `is_solid_if_loaded(10**400, 10, 0) == False`; `physics._valid_aabb_args` NaN/Inf 안전 |
| **`META-F007` 검증·CI** | 카탈로그 자가참조만 존재, CI `tools` 누락 | **실월드 도달성 E2E + 양 CI `tools` 추가** | `tests/e2e/test_content_integrity.py` `+108 LOC`; `.github/workflows/windows-release.yml:42` & `.gitlab-ci.yml:23` `compileall -q src tests packaging tools` (YAML 문법 검증 OK) |
| **`META-F009` `v3→v4` 스킬** | `v3 Lv8` 로드 시 `Lv3/4/6` 잠금 | **로드 즉시 `6`종 스킬 소급 해금** | `['arrow_volley', 'frost_nova', 'ground_slam', 'piercing_lunge', 'vital_surge', 'whirlwind']`; 명시적 `v4` 세이브 서브셋은 덮어쓰지 않고 보존 |

---

## 4. Static, Security, Packaging & Full Test Suite Summary

| 검증 항목 | 명령 / 기준 | 실측 결과 |
|---|---|---|
| Git 공백/포맷 무결성 | `git diff --check` | **PASS** (exit `0`) |
| 전 디렉터리 바이트코드 컴파일 | `python3 -m compileall -q src tests packaging tools` | **PASS** (exit `0`) |
| CI YAML 문법 검증 | `.github/workflows/windows-release.yml`, `.gitlab-ci.yml` | **PASS** (Ruby `YAML.load_file` OK) |
| Opt-in `.glb` 불변식 | `src/voxel_frontier/data/models/registry.json` & `.glb` 스캔 | **PASS** (`{"schema_version": 1, "models": {}}`, 번들 `.glb` `0`건) |
| 디스크 ↔ 문서 지표 정합성 | `src/`·`tools/`·`tests/`·`ko.json` 실측 | **PASS** (`src/` `58` `.py` `44,448 LOC`, `tools/import_glb.py` `3,263 LOC`, `tests/` `55`모듈 `868`건, `ko.json` `1,280`키 — `spec.md`/`BUILD_GUIDE.md` 일치) |
| 타깃 회귀·보안·콘텐츠 `pytest` | 7개 핵심 스위트 (`test_meta_audit_1_regressions.py` 등) | **PASS** (`78 passed in 91.81s, 0 warnings`) |
| 전체 로컬 `pytest` | `55`개 모듈 `868`건 (`-W default`) | **PASS (VM 제약 제외)** — **`864 passed, 4 failed (전원 VM 미설치 panda3d), 0 warnings in 515.25s`** |

- **VM 제약 4건 (코드 결함 아님):** `tests/e2e/test_gfx_phys_tier4.py:470`, `tests/test_g5_camera_hud_smoke.py:1210`, `tests/test_glb_pipeline.py:137`, `tests/test_settlement_tier5_hardening.py:1192` — 4건 모두 `ModuleNotFoundError: No module named 'panda3d'`. GitHub Actions Linux/Windows CI에서 `panda3d`/`ursina` 설치 상태로 검증 필요.

---

## 5. Residual Risks, Trade-offs & Reopen Criteria

1. **잔여 성능 리스크 (비차단, 모니터링):** `5,000` 델타·`256` 캠프 기준 동기 자동저장(`~71.7 ms`, `export_snapshot + save_world(fsync)`)은 이번 패치에서 백그라운드 스레드로 이관되지 않았다. 60초당 1회 발생이므로 릴리스 차단 수준은 아니나, Windows 10 실기기(NTFS + 실시간 백신)에서 체감 스터터가 관측되면 백그라운드 쓰기 스레드(`join()` 보장)로 분리할 것을 권장한다.
2. **구조적 유지보수 리스크 (`META-F010`, Deferred):** `bosses.py`가 `3,610 → 3,820 LOC`로 소폭 증가했다. `v0.9.0` 확장 전에 `bosses.py`와 `hud.py`(`4,512 LOC`) 분할을 권장한다.
3. **검증 사각지대 잔여분 (`META-F007` 잔여):** `14`개 테스트 파일의 개별 렌더 스텁은 아직 공용 엄격 `__slots__` 베이스로 통합되지 않았다.
4. **최종 승인·재개 조건 (`AI_META_AUDIT_STANDARD.md` §5):**
   - **`v0.8.1` 릴리스 승인 조건:** `META-F011` (`app.py:1328` `is_in_safe_zone` 수정 + 안전지대 내부 회귀 테스트 추가) 반영, `0.8.0 → 0.8.1` 버전·문서 동기화, GitHub Actions CI(`868+ passed, 0 warnings`, Release `4/4` jobs) 통과 확인.
   - **후속 메타 감사 재개 조건:** (a) Windows 10 실기기 `v0.8.1` 플레이테스트에서 신규 프레임·입력·자동저장 병목 발견 시, (b) 첫 실제 `.glb` 에셋 등록 시, (c) `bosses.py`/`hud.py` 대규모 리팩터링 수행 시.

---

## 6. Coder Handoff Prompt

```text
First run `git pull --ff-only origin main` to fetch Meta Re-Audit #1 report at `docs/audit/meta_audit_report_2.md` (auditing `7f0bba9`).

Great work — all 6 High-Impact Meta-Audit #1 defects (`META-F001`~`META-F006`) plus `META-F007` and `META-F009` are **Verified** (`30/30` seeds mountain-bank fishing, all 8 new ores `surf > 0`, `SNOW` `23.3%`, `start_city` 5 NPCs `294.7 ms -> 15.41 ms`, `24` mobs + `256` camps `6.54 -> 3.47 ms/tick`, `25` mobs + `256` camps `7.44 -> 3.87 ms/tick`, `864/864` local runnable tests + `0` warnings).

However, Re-Audit #1 caught **1 newly introduced Medium defect (`META-F011`)** in `7f0bba9` that blocks tagging `v0.8.1`:

### Required Fix (`META-F011`)
1. **`src/voxel_frontier/app.py:1328`:** `sz_fn = getattr(sim, "current_safe_zone", None)` references a nonexistent method (`SimulationEngine` defines `is_in_safe_zone()` / `safe_zone_at()` / `current_settlement()`, NOT `current_safe_zone`), so `in_safe` silently evaluates to `False` every time. As a result, standing **inside** a safe zone near a parked vehicle (`<= 6m`) while a chasing/raider/boss mob is within `16m` outside the safe-zone border causes `X` to trigger Skill 4 (blocked by `safe_zone_no_combat`) instead of reclaiming the vehicle, violating `spec.md` §9.2 (`안전지대 외곽`).
   - Change `getattr(sim, "current_safe_zone", None)` to `getattr(sim, "is_in_safe_zone", None)` (optionally falling back to `safe_zone_at` if needed).
2. **`tests/test_meta_audit_1_regressions.py` (`test_meta_f008_x_key_combat_prioritizes_skill4_over_vehicle_reclaim`):**
   - Add an assertion placing the player **inside** `start_city` safe zone (`assert sim.is_in_safe_zone() is True`), with a parked `minecart` within `6m` inside the safe zone and a chasing/raider mob within `16m` outside the border, verifying that `app._on_input("x")` reclaims the vehicle (`reclaimed == [True]`, `app._edges.get("x") is not True`) instead of firing Skill 4.

### `v0.8.1` Release Finalization
3. Once `META-F011` is fixed and verified, bump version `0.8.0 -> 0.8.1` across:
   - `pyproject.toml`, `src/voxel_frontier/__init__.py`, `CHANGELOG.md` (convert `[Unreleased]` to `## [0.8.1] - 2027-01-01` including `META-F011`), and root D3D docs (`README.md`, `BUILD_GUIDE.md`, `IMPLEMENTATION_SUMMARY.md`, `spec.md`, `audit_roadmap.md`) citing `docs/audit/meta_audit_report_2.md`.
4. Verify hard constraints before tagging:
   - `src/voxel_frontier/data/models/registry.json` remains strictly `{"schema_version": 1, "models": {}}` (`0` bundled `.glb` files).
   - `python -m compileall -q src tests packaging tools` exits `0`.
   - Full `pytest` passes (`868+ passed, 0 warnings`), AST security & headless isolation `0` violations, zero `numpy` in `src/`.
5. Commit, push to `origin/main`, push annotated tag `v0.8.1`, verify GitHub Actions Windows Release (`4/4` jobs green), and report the commit SHA and CI run ID.
```
