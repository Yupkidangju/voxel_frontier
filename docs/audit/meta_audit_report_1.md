# D3D Meta-Audit Report — Voxel Frontier (`v0.8.0` 구조·설계·실플레이 안정성 메타 감사 #1)

- **메타 감사 기준 문서:** `GHack/AI_META_AUDIT_STANDARD.md` (`Standard version 1.0 | 2027-01-01`), `GHack/AGENTS.md` (`D3D Protocol Template Version 1.4`, §0, §4.1, §6.4, §16), `spec.md` (`v0.8.0`), `DESIGN_DECISIONS.md` (`ADR-001`~`ADR-018`), `designs.md`, `SECURITY.md`, `LESSONS_LEARNED.md`, `audit_roadmap.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `59f9ec0`, tag `v0.8.0`, branch `main`, `47,418 LOC`)
- **직전 정기 감사 기준선:** `docs/audit/audit_report_13.md` (Turn 13 `PASS`, GitHub Actions `858 passed, 0 warnings`, Turn 12 `31/31 Verified`)
- **감사 일시:** `2027-01-01`
- **감사 유형 / 번호:** 단독 메타 감사 #1 (`docs/audit/meta_audit_report_1.md`, Finding IDs `META-F001`~`META-F010`)
- **정기 감사 게이트 관계 (`AI_META_AUDIT_STANDARD.md` §5):** 본 메타 감사는 Turn 13 정기 감사의 `PASS` 판정을 변경하지 않는 **독립 메타 리뷰**입니다. 다만 *"모든 개별 기능이 명세대로 통과(`858/858 PASS`)하더라도, 누적된 구조·설계의 결합 동작이 안정적인 실플레이와 제품 약속을 깨뜨리는가?"*를 실증 검증한 결과, **실플레이 안정성 및 콘텐츠 도달성에 직접 영향을 주는 고영향 교차 결합 결함 6건(`META-F001`~`META-F006`)**과 **중간 영향 검증 사각지대·정책 트레이드오프·구조 리스크 4건(`META-F007`~`META-F010`)**을 확인했습니다.

> **핵심 결론 요약 (Impact vs Confidence 분리):**
> 1. **확정 결함 — 콘텐츠 도달성 모순 (`META-F001`, `META-F002`, High Impact / Proven):**
>    - `ROCK_SNOW_MOUNTAIN` 바이옴은 `world/generator.py:120-121, 136` 구조상 강이 배제되고 최저 고도가 `y=21` (`SEA_LEVEL=14`보다 +7블록)이므로 30시드 `3,149`컬럼 중 **수면 블록이 단 1개도 생성되지 않음(`water_cols=0`)**. 반면 `lifestyle.py:839`은 **찌(`BlockId.WATER` 타일)의 바이옴**으로 어종을 판정하므로, 설산 전용 어종 2종(`glacier_salmon`, `frost_cod`)과 이를 재료로 하는 요리 3종(**총 5개 아이템·3개 레시피**)이 모든 시드에서 **100% 영구 획득 불가**.
>    - `v0.8.0` 신규 광석 8종(`tin_ore`, `silver_ore`, `frost_iron_ore`, `obsidian_ore`, `amber_ore`, `ancient_gold_ore`, `rune_stone_ore`, `aether_ore`)은 지표 노출이 **`0%`(`surf=0`)**이며 동굴·지하 단면 투시(cutaway)도 없다. 특히 상점·드랍·유적 대체 경로가 전무한 `tin_ore`/`silver_ore`/`rune_stone_ore`에 전이 의존하는 **`38`개 아이템·`35`개 레시피**(`large_chest`, 청동/백은 풀티어, `obsidian_pickaxe`, `iron_door`, `rune_ingot` 등)가 `35.2644°` 직교 카메라의 시야·레이캐스트 차폐(`11×11` 수직 구덩이 `968`블록 굴착에서도 `y=9` 바닥 피킹 실패) 뒤에 갇혀 있다.
> 2. **확정 결함 — 실시간 전투/수명주기 안정성 (`META-F003`, `META-F004`, High Impact / Proven):**
>    - `SKILLS`(`K`)와 `MILESTONES`(`J`) 모달은 `app.py:1862-1907`에서 플레이어 입력만 마비시킨 채 `sim.step()`을 60Hz 실시간 지속한다. 특히 일시정지 상태인 `INVENTORY`(`I`)에서 `[스킬 (K)]`를 누르면 `app.py:898-900`이 `self.mode = GameMode.PLAYING`으로 **암묵적 일시정지 해제**를 수행해, 스킬 로드아웃을 고르는 동안 늑대 1마리에게 **`1.80초`(36틱) 만에 입력 마비 사망**함을 실증했다.
>    - `MAX_ELITE_CAMPS=256` 보안 상한(`bosses.py:575`)과 처치된 `rare_boss` 영구 미정리(`bosses.py:1096`)가 충돌해, 256캠프 포화 후에는 신규 중간보스 처치 시 3일 쿨타임 기록이 조용히 폐기되어 **동일 일차 즉시 무한 리스폰**이 발생한다. 또한 256캠프 이전에도 중간보스 호위 `5`체만 처치(`XP +84, Gold +58`) 후 `96m+` 이탈·복귀하면 **호위 편대가 무한 재생성**된다.
> 3. **확정 결함 — Windows 10 60 FPS 프레임 안정성 (`META-F005`, `META-F006`, High Impact / Proven):**
>    - `render/atlas.py:1176` `build_character_texture_128()`의 순수 Python `64×64` 픽셀 루프는 1장당 평균 **`58.65 ms`**(60 FPS 기준 3.5프레임)를 소비하며, `mesh_builders.py:1658`이 NPC 시드를 역할(5종) 대신 **개체별 `npc_id`(26종)**로 해싱해 스폰 `29.5m` 거리의 `start_city` 첫 진입 순간 **`294.7 ms`**(히어로 포함 `~353 ms`, ~21프레임 정지), 정예 캠프 조우 시 **`235–295 ms`** 메인 스레드 하드 프리징을 유발한다.
>    - `bosses.py:1287` `update_elite_camps()`가 8초 타이머 *바깥*에서 **60Hz 매 프레임** 실행(`256`캠프 시 `+1.35 ms/틱` 단독 소비)되고, AABB 충돌 핫 루프 내부의 반복 `BlockId(val)` Enum 생성(`92,647`회/2초) 및 `isinstance`(`1,408,889`회/2초) 방어 호출이 중첩되어 `25`몹+`256`캠프 시 순수 Python `sim.step()`만으로 **`7.44 ms/틱`**(`36`몹 외삽 **`~9.5–10.5 ms/틱`**) + 60초마다 **`71.73 ms`** 동기 자동저장 스파이크가 발생한다.
> 4. **건전성이 검증된 안전장치 (반증·정상 작동 확인 `9`건):** 청크 언로드 메모리 상한(`<= 49`), 월드 전환 렌더/HUD/GLB 정리, 다중 묘비 및 만석 묘비 부분 회수 보존, 보스 `freeze`/`stun` 무한 CC 내성, 레어보스 트로피 단일 오라 비중첩, 야간 습격 사망→여관 부활 무임승차 차단, 포탈 이동 시 낚시·채굴 정리, 야간 습격 미로드 청크 비생성, `40/40` 몬스터 스폰 경로 및 GLB 클립 대소문자 매핑은 모두 정상 작동함을 실증했다.

---

## 1. Scope (메타 감사 범위)

### 1.1 트리거 및 기준선
- **트리거 (`AGENTS.md` §4.1, `AI_META_AUDIT_STANDARD.md` §1):** 사용자의 명시적 메타 감사 요청 (*"해당 프로젝트 룰과 문서들을 사용하여 meta 감사를 개시합니다. 많은 변경/구현점이 있기 때문에 이 구조와 설계가 안정적인 플레이를 제공하는지를 감사할 필요가 있습니다."*).
- **기준선:** `v0.8.0` (`59f9ec0`, `v0.8.0` 태그, `58` `.py` + `ko.json` + `registry.json` + `tools/import_glb.py`, 총 `47,418 LOC`, 정기 감사 Turn 13 `PASS` · `858/858` 테스트 통과).
- **누적 변경으로 흔들린 핵심 전제 (`v0.1.0 → v0.8.0`):**
  1. `v0.1.0~v0.4.0`의 소규모 월드(`21`블록, `79`아이템, `8`몬스터, `27`가방, `3`스킬, `3`장비 슬롯)를 가정한 **2.5D 직교 시점·무동굴 지형·단일 `SEA_LEVEL=14`·60Hz 동기 시뮬레이션/렌더 구조** 위에,
  2. `v0.6.0` 물리·셰이더·운동학 + `Turn 7` 60 FPS 최적화 + `v0.7.0` 거점·도로·안전지대·상점 + `v0.8.0` **5배 콘텐츠 확장(`40`블록, `380`아이템, `298`레시피, `40`몬스터, `15`스킬, `7`슬롯, `128×128` 텍스처, `elite_camps` 3단계 리쉬, Opt-in `.glb`)**과 5차례 Tier 5 적대적 방어 계층이 누적 결합되었다.

### 1.2 조사 경로 및 제외·한계
- **조사 완료 경로:**
  1. 월드 생성(`world/generator.py`, `chunk.py`, `settlements.py`, `physics.py`) × 채집·낚시·제작 도달성(`lifestyle.py`, `data/catalog/*`, `economy.py`) × `2.5D` 직교 카메라 레이캐스트 기하학
  2. 입력·모달·일시정지·단축키 상태 머신(`app.py`, `render/hud.py`, `game/simulation.py`)
  3. 몬스터 스폰·3단계 리쉬·`elite_camps`·`MAX_ACTIVE_MOBS=36`·야간 습격·보스·호위 수명주기(`game/bosses.py`, `status.py`)
  4. 저장·로드(`v4`)·구버전 마이그레이션(`v3 → v4`)·월드 전환 정리·묘비·포탈 전이(`persistence.py`, `save_store.py`, `transport.py`, `world_renderer.py`, `entity_renderer.py`)
  5. 장기 세션 CPU 프로파일링(`cProfile` + 순수 월클럭), `128×128` 절차적 텍스처 생성 지연, 동기 자동저장 지연, 모듈 결합도
  6. 검증·CI·패키징 파이프라인(`tests/e2e/test_content_integrity.py`, 14개 스텁 테스트, `.github/workflows/windows-release.yml`, `voxel_frontier.spec`, `tools/import_glb.py` ↔ `render/model_loader.py`)
- **검증 한계 (Unverified Scope):** 본 Linux 감사 VM에는 `panda3d`/`ursina` GPU 컨텍스트와 물리 Windows 10 장치(실제 DirectX/OpenGL 드라이버, `malgun.ttf`, OpenAL 장치)가 없다. 따라서 GPU 드로우콜·VRAM·Windows NTFS `fsync` 실측 수치는 Linux CPU/디스크 실측치 기반 보수적 하한으로만 해석해야 하며, Windows 10 실기기 플레이테스트는 별도 미검증 범위로 남는다.

---

## 2. Recovered Intent & Core Stability Invariants

| # | 핵심 불변식 (Invariant) | 의도 출처 | 독립 검증 방법 (정기 테스트와 비공유) |
|---|---|---|---|
| **I1** | 카탈로그의 모든 비보호 아이템(`380`종)·레시피(`298`건)는 **실제 생성된 월드**에서 합법적 플레이 경로로 도달 가능해야 한다. | `spec.md` §3.2 #5, `IMP-F024` | 30시드 `WorldGenerator` 실생성 스캔 + `find_nearby_water()` / `raycast_voxel()` 기하학 프로브 |
| **I2** | 2.5D 직교 시점(`35.2644°`, 동굴·단면 절개 없음)에서 필수 채굴 자원은 시각적 발견과 마우스 피킹이 가능해야 한다. | `spec.md` §3.2 #1~#3, `ADR-013` | 3시드 `275`청크 지표 노출률(`surf`) 측정 + `raycast_voxel` 구덩이 차폐 실험 |
| **I3** | 플레이어 입력을 차단하는 풀스크린 관리 모달이 열린 동안 월드의 적대적 시뮬레이션이 플레이어를 일방 공격·사망시켜서는 안 된다. | `spec.md` §9.1, `designs.md` §4.4/§4.9 | `app.py` 모드 전이 추적 + 입력 마비 `sim.step()` 생존 틱 실험 |
| **I4** | 보스 리쉬·원거리 디스폰 및 `MAX_ELITE_CAMPS=256` 상한은 3일 리스폰 쿨타임과 전리품 경제를 무력화하지 않고 성능만 보호해야 한다. | `ADR-016`, `SECURITY.md` §3 | `256`캠프 포화 후 당일 처치 재스폰 + `96m+` 이탈·복귀 호위 재스폰 프로브 |
| **I5** | 탐험·거점 진입·전투·자동저장 중 메인 스레드는 60 FPS(`16.67 ms`) 예산을 치명적으로 위반하는 장기 프리징을 피해야 한다. | `ADR-013`, `ADR-016`, `ADR-018` | `build_character_texture_128` 실측 + `0/12/24/25`몹×`0/256`캠프 월클럭 & `cProfile` + `5k` 델타 저장 측정 |
| **I6** | 저장/로드·`v1~v3 → v4` 마이그레이션·월드 전환·포탈·사망 전이에서 진행 상태 유실·오염·상태 누수가 없어야 한다. | `ADR-004`, `ADR-015`, `spec.md` §3.2 #6 | 전 필드 `SaveStore` 왕복 비교 + 실 `v3` JSON 마이그레이션 + `clear()` 전수 점검 |
| **I7** | 자동 테스트·CI 파이프라인은 제품 코드와 동일 가정에 묶인 사각지대 없이 실제 플레이 불가 결함을 탐지할 수 있어야 한다. | `AI_META_AUDIT_STANDARD.md` §0, §3.2 | `test_content_integrity.py`, 14개 스텁 파일, `windows-release.yml` 교차 감사 |

---

## 3. Findings Summary Matrix

| ID | 분류 (`AI_META_AUDIT_STANDARD.md` §5) | 영향도 (Impact) | 확신도 (Confidence) | 교차 결합 워크플로 | 요약 |
|---|---|---:|---:|---|---|
| **`META-F001`** | `logical contradiction` | **High** | **Proven** (30/30 시드) | `generator.py` × `lifestyle.py` × `FISHING_LOOT_TABLE` | 설산 수면 `0`개 × 찌 좌표 바이옴 판정 → 어종 2종·요리 3종(**5아이템·3레시피**) 영구 획득 불가 |
| **`META-F002`** | `unintended interaction` | **High** | **Proven** (기하·실측) | `generator.py` × `2.5D` 직교 카메라 × `raycast_voxel` | 신규 `8`광석 지표 노출 `0%`, 대체원 없는 `3`광석에 **38아이템·35레시피**(`large_chest` 등) 묶임; `11×11` 구덩이도 바닥 피킹 불가 |
| **`META-F003`** | `invariant violation` | **High** | **Proven** (라이브 재현) | `app.py` (`INVENTORY → K`, `K`/`J`) × `sim.step()` | `SKILLS`(`K`)/`MILESTONES`(`J`) 실시간 틱 지속 + `INVENTORY → K` 암묵적 일시정지 해제 → 입력 마비 `1.80초` 사망 |
| **`META-F004`** | `invariant violation` / `unintended interaction` | **High** | **Proven** (라이브 재현) | `MAX_ELITE_CAMPS=256` × `rare_boss` 미정리 × `96m` 리쉬 | (A) 256캠프 포화 후 중간보스 3일 쿨타임 붕괴(당일 즉시 무한 리스폰), (B) `96m+` 이탈·복귀로 호위 5체 무한 파밍 |
| **`META-F005`** | `unintended interaction` | **High** | **Proven** (벤치마크) | `atlas.py` (`128×128`) × `mesh_builders.py` (`npc_id` 시드) | 텍스처 1장 `58.65 ms` + NPC 개체별 시드 → `start_city` 첫 진입 **`294.7 ms`**(히어로 포함 `~353 ms`), 정예 캠프 `235–295 ms` 프리징 |
| **`META-F006`** | `unintended interaction` | **High** | **Proven** (`cProfile`+실측) | `bosses.py` (60Hz 캠프 스캔 + 36몹) × Tier 5 방어 × 자동저장 | `25`몹+`256`캠프 `sim.step()` **`7.44 ms/틱`**(`36`몹 외삽 `~10 ms`) + `71.73 ms` 동기 자동저장 스파이크 |
| **`META-F007`** | `potential risk` / `drift from intent` | **Medium-High** | **Proven** | `test_content_integrity.py` × 14개 스텁 × CI `windows-release.yml` | 카탈로그 자가참조 테스트 사각지대, 느슨한 스텁 반복 실패 패턴, CI `compileall`의 `tools/` 누락 |
| **`META-F008`** | `policy decision` / `unintended interaction` | **Medium** | **Proven** | `app.py` (`X`키) × `settlements.py` × `upgrade_gear` | `X`키 탈것 회수↔4번 스킬 충돌, 거점 공용 제작대 신규 3종 부재, 7슬롯 중 3슬롯만 강화 가능 |
| **`META-F009`** | `unintended interaction` | **Low-Medium** | **Proven** (마이그레이션 실측) | `persistence.py` (`v3 → v4`) × `simulation.py` | 구버전 `Lv8` 세이브 `v4` 전환 시 `Lv3/4/6` 스킬 미소급(다음 레벨업까지 잠금); 재로드 시 장판·확정치명 소실 |
| **`META-F010`** | `potential risk` / `drift from intent` | **Medium** | **Proven** (정적 지표) | `hud.py` (`4,512 LOC`) / `bosses.py` (`3,610 LOC`) / `simulation.py` (`1,979 LOC`) | `ADR-011` 모듈화 목표 대비 핵심 3개 파일 재비대화 → 교차 결합 결함 재발 위험 상승 |

---

## 4. Detailed Meta-Audit Findings

### `META-F001`: 설산 바이옴 수면 0개 × 찌 좌표 바이옴 판정 모순 → 5개 아이템·3개 레시피 영구 획득 불가
- **분류:** `logical contradiction` | **영향도:** High | **확신도:** Proven (30개 시드 전수 검증)
- **의도 출처:** `spec.md` §3.2 #4/#5 (`12`종 바이옴별 낚시, `380/380` 전 아이템 도달 가능), `docs/design/v0.8.0_expansion_spec.md`, Turn 12 `IMP-F024`.
- **불변식 (I1):** `FISHING_LOOT_TABLE`의 모든 어종과 이를 필수 재료로 사용하는 레시피는 실제 생성된 월드에서 합법적 낚시 절차로 획득 가능해야 한다.
- **최소 재현 및 실증:**
  1. `src/voxel_frontier/world/generator.py:120-121, 136, 172-174`: `BiomeId.ROCK_SNOW_MOUNTAIN`은 `is_river` 강 생성에서 명시 제외(`biome != BiomeId.ROCK_SNOW_MOUNTAIN`)되며 `height_f = SEA_LEVEL + 6.0 + base_n * 8.0 + (mountain_ridge ** 2) * 18.0 + detail_n * 2.5`로 계산된다. 30개 시드(`seed=1..30`) `3,149`개 설산 컬럼 실측 결과 **`min_h = 21` (`SEA_LEVEL = 14`), `water_cols = 0`**. `BlockId.WATER`를 배치하는 아이템도 존재하지 않는다.
  2. `src/voxel_frontier/game/lifestyle.py:823, 839`: 챔질 시 `select_fishing_catch(sim, bpos_vec)`에 플레이어 위치가 아닌 **찌(`fs.bobber_pos`, 즉 `BlockId.WATER` 타일)의 좌표**를 전달해 `_resolve_fishing_biome(sim, bpos_vec)`를 조회한다.
  3. `src/voxel_frontier/data/catalog/items_gathering.py:168-169`: `glacier_salmon`과 `frost_cod`는 `biomes=(BiomeId.ROCK_SNOW_MOUNTAIN,)` 전용이며, 상점(`SHOP_BUY_PRICES`), 몬스터 드랍(`ENEMIES`), 유적 상자(`BIOME_LOOT_TABLES`), 타 레시피 어디에도 대체 공급원이 없다.
- **기대 vs 실측:** 기대: 설산 낚시로 `glacier_salmon`/`frost_cod`를 낚아 `seared_salmon`, `frost_cod_chowder`, `glacier_fish_stew` 제작. 실측: 어떤 시드에서도 `bobber_pos`의 바이옴이 `ROCK_SNOW_MOUNTAIN`이 될 수 없으므로 **5개 아이템(`glacier_salmon`, `frost_cod`, `seared_salmon`, `frost_cod_chowder`, `glacier_fish_stew`)과 3개 레시피(`cook_seared_salmon`, `cook_frost_cod_chowder`, `cook_glacier_fish_stew`)가 100% 영구 도달 불가**.
- **하류 영향 및 정기 테스트 누락 원인:** `tests/e2e/test_content_integrity.py:247-248`이 `FISHING_LOOT_TABLE` 항목을 실제 지형 생성 검증 없이 무조건 `reachable`에 추가했고, 단위 테스트는 합성 설산 좌표로 `select_fishing_catch()`만 직접 호출해 상호 모순을 가렸다.
- **반증 및 한계:** `ANCIENT_CRYSTAL`은 10시드 `3,261`컬럼 중 `545`개(`16.7%`) 수면 타일이 존재해 `crystal_eel`·`void_koi`는 정상 포획 가능하다.
- **제안 대안 및 트레이드오프 검증:**
  - *비권장 대안:* 설산 고지대(`y > 14`)에 고산 수면 블록을 생성 — 코드베이스 스캔 결과 `SEA_LEVEL=14`가 `world/settlements.py`(39곳)·`generator.py`(12곳)·`hud.py`(6곳)·`bosses.py`/`chunk.py`/`world_renderer.py`(각 3곳)에 강결합되어 있어, 다리 통항·미니맵·수중 스폰 필터·수면 셰이더에 연쇄 회귀 위험을 전이한다.
  - *권장 대안:* **(1)** `lifestyle.py:_resolve_fishing_biome()`이 찌 위치 바이옴에 더해 플레이어 위치(또는 반경 6블록 인접 설산 경계)가 `ROCK_SNOW_MOUNTAIN`이면 설산 어종 풀을 포함하고 `find_nearby_water()`의 수직 탐색 하한(`dy`)을 설산 언덕 경계(`-6..0`)까지 완화하거나, **(2)** `generator.py`의 `sample_column()` 시드 호환성을 깨지 않는 범위에서 설산 외곽 강변(`SEA_LEVEL` 유지) 또는 빙하 어종의 `ANCIENT_CRYSTAL`/설산 접경 강 허용 규칙을 채택. **(1)+(설산 접경 강 허용)** 조합이 기존 시드 지형과 `SEA_LEVEL` 불변식을 100% 보존한다.

---

### `META-F002`: `2.5D` 직교 카메라(`35.2644°`, 무동굴·무단면투시) × `v0.8.0` 신규 `8`종 광석 지표 노출 `0%` 충돌
- **분류:** `unintended interaction` | **영향도:** High | **확신도:** Proven (3시드 275청크 실측 + `raycast_voxel` 기하학 검증)
- **의도 출처:** `spec.md` §3.1, §3.2 #1/#2, `ADR-013` (정통 2.5D 직교 쿼터뷰), `ADR-015` (채집 기반 확충).
- **불변식 (I2):** 2.5D 고정 피치(`35.2644°`) 직교 카메라 + 동굴 및 지하 단면 투시(cutaway) 없는 복셀 게임에서, 특히 대체 획득처가 없는 핵심 진행 광석은 지표에서 시각적으로 발견하고 마우스 레이캐스트로 채굴할 수 있어야 한다.
- **최소 재현 및 실증:**
  1. `v0.1.0~v0.7.1` 기존 4종 광석(`COAL_ORE`/`COPPER_ORE`/`IRON_ORE`/`CRYSTAL_ORE`)은 `world/generator.py:356-372`에서 산악 지표 노두 및 지상 수정 첨탑으로 생성되고 `SHOP_BUY_PRICES` 구매도 가능하다.
  2. 반면 `v0.8.0` 신규 8종 광석(`TIN_ORE`, `SILVER_ORE`, `FROST_IRON_ORE`, `OBSIDIAN_ORE`, `AMBER_ORE`, `ANCIENT_GOLD_ORE`, `RUNE_STONE_ORE`, `AETHER_ORE`)은 `world/generator.py:267-306` 지하 `_pick_stone_or_ore()`에만 배치되어 3시드(`4242, 7, 1337`) 4대 바이옴 균형 `275`청크 스캔에서 **8종 전원 지표 노출 `surf = 0`**(`OBSIDIAN_ORE` `y=[1,10]`, `AETHER_ORE` `y=[1,10]`, `ANCIENT_GOLD_ORE` `y=[1,12]`, `TIN_ORE` `y=[8,15]`, `SILVER_ORE` `y=[6,18]`, `RUNE_STONE_ORE` `y=[1,17]`).
  3. 이 중 **`tin_ore`, `silver_ore`, `rune_stone_ore` 3종은 상점(`shop=None`)·몬스터 드랍(`drops=[]`)·유적 상자(`0`) 어디에도 대체 획득처가 없으며**, 전이 의존 분석 결과 **`38`개 아이템·`35`개 레시피**(`large_chest`, `iron_door`, `iron_shield`, `iron_boots`, `obsidian_pickaxe`, 청동/백은 풀티어 무기·방어구·화살, `bear_trap`, `lure_midnight_reaper`, `rune_ingot`/`rune_staff`/`rune_grimoire`)가 지하 채굴에만 단독 종속된다.
  4. `world/physics.py:raycast_voxel()` 실측(`seed=4242`, 평지 `sy=17 → y=9`, 깊이 `8`블록, 피치 `35.2644°`, 요 `45°`): $\Delta x = \Delta z = \Delta y$ 직교 투영 기하학 때문에 `1×1`, `3×3`, `5×5`, `7×7`, `9×9`, **`11×11` 정사각형 수직 구덩이(`968`블록 굴착)에서도 레이가 전면 지표 테두리 `(1, 16, 1)`에 가로막혀 바닥 `(8, 9, 8)`에 도달하지 못함(`reached_floor=False`)**.
  5. 부가 관측: `world/generator.py:226` `BlockId.SNOW` 조건(`surface_y >= 33`)은 5시드 `1,270`개 설산 컬럼 중 단 `1`칸(`0.08%`, `max_h=33`)만 충족되어 "바위·설산" 바이옴에 눈 블록이 사실상 부재하다(단 `snow` 아이템은 상점 `5G` 구매 가능).
- **하류 영향:** 플레이어가 코드를 보지 않는 한 신규 `8`종 광석의 존재 위치 자체를 알 수 없으며, 특히 초반 `tin_ore`(청동 티어·`large_chest`·`iron_door` 관문)를 얻기 위해 카메라 방향(`-x, -z`)으로 8~14블록 길이의 거대한 계단식 노천 채석장을 맹목적으로 파내려가야 하는 심각한 플레이 단절이 발생한다.
- **반증 및 한계:** 나머지 5종(`frost_iron_ore`, `obsidian_ore`, `amber_ore`, `ancient_gold_ore`, `aether_ore`)은 몬스터/중간보스/레어보스 드랍으로 우회 획득 가능하며, 플레이어가 카메라 방향으로 긴 계단식 노천 참호를 파면 `y=8..15` 채굴 자체가 수학적으로 불가능하지는 않다(단 정상 2.5D 게임플레이 UX 기준으로는 치명적 마찰).
- **제안 대안 및 트레이드오프:** `world/generator.py:_populate_features()`에 기존 `coal/copper/iron` 지표 노두 및 수정 첨탑 패턴과 동일하게 바이옴별 지표 광맥 노두(절벽/노출 바위/수정 군락 하단, `in_sanctuary` 및 `no_foliage_mask` 제외)를 배치하고, `tin_ore`/`silver_ore`/`rune_stone_ore`를 적절한 일반/정예 몬스터 드랍 및 유적 전리품 테이블에도 소량 추가한다. `sample_column()`을 건드리지 않으므로 시드 지형·거점 호환성을 100% 유지하며, 경제 검증(`verify_zero_arbitrage`)은 기존과 동일하게 자동 통과 가능하다.

---

### `META-F003`: `SKILLS`(`K`)·`MILESTONES`(`J`) 모달 실시간 틱 지속 및 `INVENTORY → K` 암묵적 일시정지 해제
- **분류:** `invariant violation` | **영향도:** High | **확신도:** Proven (라이브 실행 36틱 사망 재현)
- **의도 출처:** `spec.md` §9.1, `designs.md` §4.4 / §4.9 (인벤토리·보관함·상점·포탈·여관·웨이포인트·일시정지 전 모달은 시뮬레이션 정지 상태에서 안전 조작).
- **불변식 (I3):** 풀스크린 UI 모달이 열려 플레이어의 이동·대시·공격·스킬 입력이 차단된 동안에는 적대적 시뮬레이션 틱이 플레이어를 공격·사망시켜서는 안 된다.
- **최소 재현 및 실증:**
  1. `src/voxel_frontier/app.py:898-900`: 플레이어가 `I`(`GameMode.INVENTORY`, 시뮬레이션 정지) 상태에서 `[스킬 (K)]` 버튼 또는 `K`를 누르면 `open_skills_modal()`이 **`self.mode = GameMode.PLAYING; sim.mode = GameMode.PLAYING`**으로 전환한다.
  2. `src/voxel_frontier/app.py:1849-1907`: `mode == GameMode.PLAYING` 분기에서 `modal_open = True`(`_skills_open` 또는 `_milestones_open`)일 때 `inp = InputState(camera_yaw_deg=yaw_deg)`로 **플레이어 입력만 비운 채 매 프레임 `sim.step(dt, inp)`를 계속 호출**한다.
  3. 라이브 재현(`wolf` 1마리 인접, `HP=20`): 입력 마비 상태의 플레이어가 `36`틱(**`1.80초`**) 만에 `GameMode.DEAD`로 사망 확인. `K`로 15종 스킬 설명을 읽고 4슬롯 로드아웃을 바꾸는 행위 자체가 야외 전투 중 자살 행위가 된다.
- **반증 및 한계:** `render/hud.py:1920-1922` `show_dead()`가 `_reset_modal_flags()`를 호출하므로 사망 시 모달 플래그 고착(softlock)은 발생하지 않는다. 안전지대 내부에서는 적 공격이 차단되므로 피해가 없다.
- **제안 대안 및 트레이드오프:** `app.py:_update()`에서 `modal_open`이 참일 때 `sim.step(dt, inp)` 호출을 건너뛰고 카메라/HUD 갱신만 유지한다(기존 `GameMode` 11종 Enum 동결 계약을 100% 보존). 트레이드오프: `MILESTONES`(`J`)가 일시정지형 오버레이가 되며, 이는 `INVENTORY`/`SHOP`/`PAUSED`와 완전히 일관된다.

---

### `META-F004`: `MAX_ELITE_CAMPS=256` 보안 캡 × 영구 `rare_boss` 잔류 × `96m` 리쉬 결합 → 중간보스 쿨타임 붕괴 및 호위 무한 파밍
- **분류:** `invariant violation` + `unintended interaction` | **영향도:** High | **확신도:** Proven (양 경로 라이브 재현)
- **의도 출처:** `ADR-016` (중간보스 3일 리스폰 쿨타임, 원거리 디스폰 성능 보호, 경량 `elite_camps` 재방문 복원), `SECURITY.md` §3 (`MAX_ELITE_CAMPS=256` 세이브 상한).
- **불변식 (I4):** (a) 처치된 중간보스 캠프는 `3`일 동안 재스폰되지 않아야 하며, (b) 원거리 디스폰·재활성화는 성능 유지 장치이지 호위 편대 XP/골드/드랍 무한 리셋 수단이 되어서는 안 된다.
- **최소 재현 및 실증:**
  - **경로 A (`MAX_ELITE_CAMPS=256` 포화 시 3일 쿨타임 무력화):**
    - `src/voxel_frontier/game/bosses.py:1096`: 처치된 `rare_boss` 엔트리는 `respawn_ready=False` 상태로 `sim.elite_camps`에서 **영구 삭제되지 않고 슬롯을 계속 점유**한다.
    - `len(sim.elite_camps) == 256`에 도달하면 `_record_elite_camp()`(`bosses.py:575`)가 `if camp_id not in camps and len(camps) >= MAX_ELITE_CAMPS: return`으로 신규 캠프 기록을 조용히 버린다.
    - 라이브 재현(`mid_cell_-6_-6`, `alpha_bloodwolf`): `1`일차에 중간보스+호위 처치 직후 `kill_monster()`(`bosses.py:2394`)의 쿨타임 기록이 버려져, **동일 `1`일차 즉시 호출된 `try_activate_biome_midboss_camp()`에서 `alpha_bloodwolf`가 곧바로 재스폰**됨을 확인. 반대로 `120m` 이탈한 미처치 신규 레어보스는 영구 소실된다.
  - **경로 B (`96m+` 이탈-복귀 호위 무한 파밍):**
    - 라이브 재현(`goblin_warlord` 캠프 `mid_farm_dry`): 호위 `5`체(`goblin×2, goblin_archer×2, goblin_shaman×1`)만 처치(`XP +84, Gold +58, drops=4`)한 뒤 보스를 살려둔 채 `114m` 이탈 → 리더가 디스폰되며 `camp_meta={'defeated_day': None, 'respawn_ready': True}`로 저장 → 즉시 `<= 52m`로 복귀하자 `goblin_warlord`와 **호위 `5`체 편대가 100% 새로 리스폰**됨을 확인.
- **하류 영향:** 장기 탐험 월드에서 `elite_camps`가 256개에 도달하는 순간부터 중간보스 쿨타임 계약이 영구 붕괴되며, 그 이전에도 플레이어는 보스 처치 없이 96m 왕복만으로 고가치 정예 호위(`crystal_knight` 등 `aether_ore` 드랍 포함!)의 XP·골드·전리품을 무제한 파밍할 수 있다.
- **제안 대안 및 트레이드오프:** (1) `kill_monster()`에서 처치된 `rare_boss` 캠프는 `elite_camps`에서 즉시 `pop`하여 슬롯을 반환하고, 256 상한 도달 시 **쿨타임 비활성(`defeated_day is None`) 원거리 캠프**부터 LRU/최원거리 축출(활성 3일 쿨타임 레코드 우선 보존); (2) `elite_camps[camp_id]`에 `escorts_cleared_day` 또는 `remaining_escort_count`를 저장해 미처치 리더 재활성화 시 이미 처치된 호위 부하가 동일 일차에 무한 재생성되지 않도록 제한.

---

### `META-F005`: `128×128` 절차적 캐릭터 텍스처(`58.65 ms/장`) × 개체별 `npc_id` 시드 → 첫 거점 진입 `294.7 ms` 하드 프리징
- **분류:** `unintended interaction` | **영향도:** High | **확신도:** Proven (실코드 벤치마크 실측)
- **의도 출처:** `ADR-013` (Windows 10 60 FPS 안정화, 200ms+ 프리징 제거), `ADR-018` (`128×128` 캐릭터/몬스터/NPC 텍스처 통일).
- **불변식 (I5):** 거점 접근, 정예 캠프 조우, 장비 교체 시 메인 스레드가 수백 ms 단위로 정지해서는 안 된다.
- **최소 재현 및 실증:**
  1. `src/voxel_frontier/render/atlas.py:1176-1255`: `build_character_texture_128()`은 `64×64` (`4,096`픽셀) 순수 Python 이중 루프로 픽셀당 `_char_noise_64` 2–3회 + `_hash_unit` + `_lift_surface_rgb`를 계산한다.
  2. 실측 벤치마크(`40`종 몬스터 고유 팔레트): 총 **`2,346.2 ms`**, **1장당 평균 `58.65 ms` (최대 `60.20 ms`)** — 단 1장 생성에 60 FPS 기준 **3.5프레임**을 단독 소비.
  3. 게다가 `src/voxel_frontier/render/mesh_builders.py:1658`은 NPC 텍스처 시드를 `canonical_role`(5종) 대신 **개체별 `npc_id`**(`seed=4242` 기준 10개 거점 총 `26`명 전원 상이한 ID)로 해싱한다.
  4. 스폰 지점에서 불과 `29.5m` 떨어진 `start_city` 첫 접근 시(`5` NPC 동시 스폰, 실코드 동일 시드 공식 벤치마크): 단일 프레임에 **`294.7 ms`**(히어로 텍스처 포함 **`~353 ms`**, 약 **21프레임 연속 드랍**) 하드 프리징 실측. 신규 중간/레어보스 캠프 조우(리더+3~4종 호위) 시에도 **`235–295 ms`** 정지 발생.
  5. `_CHAR_TEX_MAX_CACHE = 128` 상한은 `40`몬스터 + `26`개체 NPC + 영웅 방어구·투구·망토 조합이 누적되는 장기 세션에서 FIFO 축출을 유발해 `58.65 ms` 재생성을 반복시킬 수 있다.
- **반증 및 한계:** 한 번 캐시된 동일 `(kind, palette, seed)`는 즉시 히트(`~0.005 ms`)되므로 동일 지역에 머무는 동안에는 재발하지 않는다.
- **제안 대안 및 트레이드오프:** (1) `mesh_builders.py:1658`의 NPC 시드를 `(canonical_role, variant_idx)`로 통일해 26+개 → ~8개로 즉시 축소; (2) `build_character_texture_128()`의 베이스 노이즈 루프를 `32×32` + `128×128` PIL 벡터 오버레이로 경량화(약 `4×` 가속, `~14 ms/장`)하고, 선택적으로 `.cache/char_tex/` 디스크 캐시 또는 초기 로딩 워밍업 적용.

---

### `META-F006`: 누적 기능·Tier 5 방어 코드의 60Hz 핫 패스 중첩 → `sim.step()` `7.44–10+ ms/틱` & `71.7 ms` 동기 자동저장 스파이크
- **분류:** `unintended interaction` | **영향도:** High | **확신도:** Proven (`cProfile` + 순수 월클럭 실측)
- **의도 출처:** `ADR-013` (Windows 10 60 FPS 예산), `ADR-016` (`MAX_ACTIVE_MOBS = 36` 성능 보호 목적).
- **불변식 (I5):** 활성 몹 상한(`36`체) 및 장기 세션(`256`캠프, `5,000` 델타)에서도 순수 Python 시뮬레이션 틱은 Ursina/Panda3D 렌더·HUD·VFX·오디오 여유를 남기는 수준(권장 `< 4 ms/틱`)이어야 한다.
- **최소 재현 및 실증 (순수 월클럭, `cProfile` 배제):**
  - `mobs= 0, camps=  0` → `avg 0.46 ms` (`p95 0.51 ms`)
  - `mobs=12, camps=  0` → `avg 2.58 ms` (`p95 2.73 ms`)
  - `mobs=24, camps=  0` → `avg 5.19 ms` (`p95 5.48 ms`)
  - `mobs=24, camps=256` → **`avg 6.54 ms`** (`+1.35 ms/틱` 증가 — `src/voxel_frontier/game/bosses.py:1287` `update_elite_camps()`가 8초 타이머 *바깥*에서 **60Hz 매 프레임** 256개 dict 순회·`Vec3` 할당·제너레이터 `all(_is_finite_real(...))` 실행!)
  - `mobs=25, camps=256` → **`avg 7.44 ms` / `p95 7.83 ms` / `max 8.01 ms`** (`MAX_ACTIVE_MOBS=36` 외삽 **`~9.5–10.5 ms/틱`**, `16.67 ms` 예산의 57–63%를 렌더 시작 전에 단독 점유)
  - `cProfile` 120틱(2초, 24몹) 호출 빈도: `builtins.isinstance` **`1,408,889`회**, `bosses._is_finite_real` `241,572`회, `floor_div_mod` `186,834`회, `chunk.get → BlockId(val)` Enum 호출 **`92,647`회**.
  - 동기 자동저장(`5,000` 델타, `256` 캠프): `export_snapshot 44.67 ms + save_world(fsync) 27.06 ms = 71.73 ms` 메인 스레드 블로킹(Windows NTFS/실시간 백신 스캔 시 추가 지연 가능).
- **실험 검증된 대안 및 트레이드오프:**
  - `world/chunk.py:327` `is_solid_if_loaded()`에서 `BlockId(val)` Enum 래핑 대신 원시 정수 `frozenset` 조회 벤치마크(`100k`회): **`85.46 ms → 18.16 ms` (`4.7×` 가속, 100% 동등 결과)**.
  - `bosses.py:1287` `update_elite_camps()`를 `0.5s`(2Hz) 간격으로 스로틀링하면 플레이어 체감 차이 없이 **`-1.35 ms/틱`** 즉시 절감.
  - 정지(`idle`) 상태 원거리 몹의 물리/부력/AABB 검사를 `2~3`틱 간격으로 낮추거나, 자동저장 파일 쓰기(`save_world`)를 스냅샷 직렬화 후 백그라운드 스레드로 이관하면(단 종료/타이틀 복귀 시 `join()` 보장) 60초 스터터를 제거할 수 있다.

---

### `META-F007`: 검증·CI 파이프라인의 구조적 사각지대 (공유 소스 테스트 · 14개 스텁 · `tools/` `compileall` 누락)
- **분류:** `potential risk` / `drift from intent` | **영향도:** Medium-High | **확신도:** Proven
- **의도 출처:** `AI_META_AUDIT_STANDARD.md` §0 & §3.2 (*"Agreement between code and tests generated from the same source may conceal a shared error"*), `LESSONS_LEARNED.md` §9–§10, §13.
- **관측 근거:**
  1. **카탈로그 자가참조 도달성 테스트 (`tests/e2e/test_content_integrity.py:241-250`):** `BLOCKS`·`FISHING_LOOT_TABLE`·`ENEMIES` 정의를 무조건 획득 가능 루트로 가정해, `META-F001`(설산 수면 0개 → 5아이템 불가)과 `META-F002`(8광석 지표 노출 0%)를 **`858/858 PASS`**로 통과시켰다.
  2. **14개 테스트 파일의 모조 Ursina/Panda3D 스텁 의존:** 저장소 내 `14`개 테스트 파일이 자체 `FakeEntity`/`sys.modules["ursina"]` 스텁을 주입한다. 과거 Turn 7(`camera.look_at` 롤 `-16.23°`/`+177.48°`), Final F16(Ursina 8.3 `Button(on_click=None)` `TypeError`), Turn 12(`GlbRigHandle` Panda3D `NodePath`/`Actor` `.position`/`.color` `AttributeError`)에서 **스텁 통과 → 실엔진 크래시** 패턴이 3회 반복되었다.
  3. **CI 범위 공백 (`.github/workflows/windows-release.yml:42`):** `python -m compileall -q src tests packaging`에 `tools`가 누락되어 있다(단 `test_glb_pipeline.py`가 `tools/import_glb.py`를 import해 간접 검증 — 반증). 또한 `windows-latest` GDI OpenGL 1.1 제약으로 `.exe`의 실렌더/한글 폰트/OpenAL 검증은 Linux `xvfb-run` + Windows `--self-check` 이원화에 의존한다(`SECURITY.md` §5 #5 기기록).
- **제안 개선:** `test_content_integrity.py`에 실제 `WorldGenerator` 멀티시드 샘플 기반 "실생성 블록 + 낚시 수면 바이옴 정합성" 독립 계약을 추가하고, `windows-release.yml:42`에 `tools`를 추가하며, 14개 스텁의 `FakeEntity`를 엄격 `__slots__` 공용 베이스로 점진 통합.

---

### `META-F008`: 누적 버전 간 조작·제작대·강화 정책 불균형 (`X`키 충돌 · 거점 공용 제작대 · 3/7슬롯 강화)
- **분류:** `policy decision` / `unintended interaction` | **영향도:** Medium | **확신도:** Proven
- **의도 출처:** `spec.md` §9.2, §10, `designs.md` §4.4 (`v0.6.0` 탈것 회수 + `v0.7.0` 거점 공용 제작대 + `v0.8.0` 4스킬·7장비·7제작대).
- **관측 근거 (정책 결정이 필요한 3건의 버전 간 불균형):**
  1. **`X` 키 이중 바인딩 (`app.py:1301-1318`):** 반경 `6.0m` 내 탈것이 있거나 탑승 중이면 `X`가 **탈것 회수를 무조건 우선**하므로, 철로/선착장 인근 전투에서 4번 스킬 슬롯(`X`)을 키보드로 시전할 수 없고 의도치 않게 탈것이 철거되거나 `toast.inv_full`이 발생한다(반증: 동일 프레임 이중 실행은 차단됨).
  2. **거점 공용 제작대 비대칭 (`world/settlements.py`):** `start_city`·`city_1`에는 `v0.7.0` 4종(`alchemy_bench`, `cooking_pot`, `furnace`, `workbench`)만 배치되어 있으며 `v0.8.0` 신규 3종(`smithy_anvil`, `loom_tannery`, `rune_altar`)은 없다.
  3. **장비 강화 슬롯 비대칭 (`simulation.py:913`):** 7슬롯 장비 중 `weapon`/`tool`/`body`(`armor`) 3슬롯만 `+0..+5` 강화를 지원한다(`designs.md` §4.4에 문서화되어 있으므로 결함이 아닌 정책 선택).
- **정책 선택안:** `X` 탈것 회수를 별도 키(예: `Shift+F` 또는 `G`/`U`)로 분리하거나, 전투 중(최근 피격/적 어그로 활성)에는 `X` 4번 스킬을 우선하는 정책 확정 권장. 거점 공용 제작대 및 7슬롯 강화 범위는 의도된 진행 곡선이라면 `spec.md`에 명시 유지.

---

### `META-F009`: 구버전(`v1~v3`) 고레벨 세이브 `v4` 마이그레이션 시 레벨 해금 스킬 미소급 및 일시 전투 상태 비보존
- **분류:** `unintended interaction` | **영향도:** Low-Medium | **확신도:** Proven (실 `v3` JSON 마이그레이션 및 `v4` 왕복 실측)
- **의도 출처:** `ADR-015` (`v1~v3 → v4` 무손실 마이그레이션), `spec.md` §3.2 #6.
- **최소 재현 및 실증:**
  - `schema_version=3`, `level=8` 구세이브를 `v0.8.0`으로 로드 시 `persistence.py:635-641`이 `unlocked_skills = set(DEFAULT_UNLOCKED_SKILLS)`(`whirlwind`, `ground_slam`, `vital_surge`)만 부여해 **`piercing_lunge`(Lv3), `arrow_volley`(Lv4), `frost_nova`(Lv6)가 잠금 상태로 남는다.**
  - 반증: 이후 `grant_xp()`로 `Lv8 → Lv9+` 레벨업이 1회 발생하면 3종이 소급 해금된다. 그러나 고레벨 구세이브 유저는 다음 레벨업까지 상당 시간 신규 기본 스킬을 사용할 수 없다.
  - `v4` 저장/재로드 전 필드 비교 결과 핵심 영속 필드(`hp`, `stamina`, `hunger`, `gold`, `buff_*`, `skill_cooldowns`, `status_effects`+`shield`, `trophy_buffs`, `raid_sheltered`, `midboss` HP·Phase·`status_effects`·호위)는 모두 100% 보존되나, 진행 중 `_hazard_zones`(`venom_rain`/`meteor_strike` 장판)와 `_guaranteed_crit_timer`(`shadow_step`)는 비직렬화되어 재로드 시 소실된다.
- **제안 개선:** `persistence.py` 역직렬화(특히 `schema_version < 4` 마이그레이션 경로)에서 `unlock_level > 0 and unlock_level <= player.level`인 스킬을 자동 소급 해금한다.

---

### `META-F010`: 핵심 모듈 재비대화(`ADR-011` 분해 목표 회귀)에 따른 교차 결합 유지보수 리스크
- **분류:** `potential risk` / `drift from intent` | **영향도:** Medium | **확신도:** Proven (정적 LOC 지표)
- **의도 출처:** `ADR-011` (`simulation.py` `1,761 → 888 LOC` 축소, 도메인 경계 분리), `LESSONS_LEARNED.md` §2.
- **관측 근거 (`47,418 LOC` 중 상위 4개 모듈 집중):**
  - `src/voxel_frontier/render/hud.py`: **`4,512 LOC`** (타이틀·상시HUD·미니맵·9개 모달 단일 파일 집중)
  - `src/voxel_frontier/game/bosses.py`: **`3,610 LOC`** (일반 스폰·습격·3단계 리쉬·엘리트 캠프·3계층 보스 AI·투사체·화살·폭탄·장판·전투 피해·드랍 단일 집중)
  - `src/voxel_frontier/world/settlements.py`: **`3,349 LOC`**
  - `src/voxel_frontier/game/simulation.py`: **`1,979 LOC`** (`v0.5.0` 분해 전 `1,761 LOC` 초과)
- **반증:** 현재 비순환 모듈 DAG와 헤드리스 AST 격리(`ursina`/`panda3d` import `0`건)는 정상 유지되고 있다.
- **제안 개선:** 즉시 리팩터링은 필수 차단 사항이 아니나, `v0.8.1`/`v0.9.0` 확장 전 `game/bosses.py`를 `spawning_leash.py`·`projectiles_hazards.py`·`boss_ai.py`로, `render/hud.py`를 `hud_play.py`·`hud_minimap.py`·`hud_modals.py`로 분할하는 것을 권장한다.

---

## 5. Verified Cross-System Safeguards (반증 및 건전성 검증 완료 항목)

`AI_META_AUDIT_STANDARD.md` §3.5에 따라 잠재 결함 가설을 적대적으로 검증했으나 **설계가 안전하게 방어함을 입증한 9개 영역**:

| # | 검증한 교차 가설 | 실증 결과 | 근거 |
|---|---|---|---|
| 1 | 장거리 탐험·포탈 이동 시 `world.chunks` 메모리 무한 누수 | **안전 (반증)** | `(800, 800)` 순간이동 후 30스텝 경과 시 `loaded chunks == 49` 엄격 유지 |
| 2 | 월드 A → 타이틀 → 월드 B 전환 시 렌더/HUD/GLB 상태 누수 | **안전 (반증)** | `world_renderer.clear()`, `entity_renderer.clear()`(`_safe_destroy` → `_glb_rig.destroy()`), `hud.clear_transient_state()` 전량 초기화 확인 |
| 3 | 연속 사망 시 기존 묘비 덮어쓰기 또는 인벤토리 만석 시 묘비 아이템 증발 | **안전 (반증)** | 연속 사망 시 묘비 `1 → 2` 공존; 만석 회수 시 `remaining` 아이템을 묘비에 보존하고 `toast.inv_full` 안내(`simulation.py:1053-1070`) |
| 4 | `shield_bash`·`frost_nova`·`frost_arrow`·`bear_trap` 조합으로 보스 무한 CC | **안전 (반증)** | `status.apply_status()`에서 보스 `freeze → chill` 치환 + `BOSS_FREEZE_IMMUNITY`, `stun` 시간 제한 + `BOSS_STUN_IMMUNITY` 강제 |
| 5 | `rare_boss_trophy` 다중 배치로 영구 스탯 오라 무한 중첩 | **안전 (반증)** | 1개 vs 3개 배치 모두 동일 단일 오라(`max_hp+10, def+2, atk+3`) 적용 |
| 6 | 야간 습격 중 사망 → 안전지대 여관 부활 → 새벽 `raids_survived` 무임승차 | **안전 (반증)** | 새벽 전환 시 안전지대 내부 판정으로 `raids_survived == 0` 및 무피격 보상 차단 |
| 7 | 낚시·채굴 도중 포탈 순간이동 시 원격 찌/채굴 상태 잔존 | **안전 (반증)** | `teleport_to_portal()` 직후 `fishing.active == False`, `mining_target is None` 즉시 정리 |
| 8 | 원거리 `respawn_anchor`(`27m`) 기준 야간 습격 시 미로드 청크 생성 스래싱 | **안전 (반증)** | `handle_day_cycle_events` 실행 전후 `chunks == 49 → 49` (`extra_unloaded_chunks == 0`) |
| 9 | 엔드게임 7슬롯+`+5` 강화 무적 붕괴 / 미스폰 몬스터 / GLB 클립 대소문자 불일치 | **안전 (반증)** | `DEF=131, HP=385`에서 `void_architect` `18 dmg`(`21.4`타)·`crystal_lord` `14 dmg`(`27.5`타); `40/40` 몬스터 전원 스폰 경로 보유(`UNSPAWNABLE=0`); `model_loader.map_animation_clips()` 대소문자 정규화(`"Idle"→"idle"`) 정상 동작 |

---

## 6. Conclusion, Trade-offs & Re-audit Reopen Criteria

### 6.1 종합 평가 (확정 결함 vs 정책 선택 분리)
- **확정 고영향 결함 (`v0.8.1` 패치 강력 권장 — 6건):** `META-F001`(설산 낚시 5아이템 불가), `META-F002`(신규 8광석 지표 노출 0%·2.5D 피킹 차폐), `META-F003`(`K`/`J` 모달 입력 마비 실시간 사망), `META-F004`(`256`캠프 포화 무한 리스폰·`96m` 호위 무한 파밍), `META-F005`(`128×128` 텍스처 `294.7 ms` 첫 거점 프리징), `META-F006`(60Hz 캠프 스캔 + 36몹 `sim.step` `7.44–10+ ms` & `71.7 ms` 자동저장 스파이크).
- **확정 프로세스·마이그레이션 개선 (2건):** `META-F007`(실월드 연동 도달성 테스트·CI `compileall tools`·엄격 스텁), `META-F009`(`v3 → v4` 고레벨 스킬 소급 해금).
- **정책 결정 사항 (1건, 버그 아님):** `META-F008`(`X`키 탈것 회수 vs 4번 스킬 우선순위, 거점 신규 제작대 배치 여부, 7슬롯 강화 범위).
- **중장기 구조 리스크 (1건):** `META-F010`(`hud.py`·`bosses.py`·`simulation.py` 점진 분할).

### 6.2 검증 기준 및 메타 재감사 재개 조건 (`AI_META_AUDIT_STANDARD.md` §5)
- **수정 완료 검증 기준 (`v0.8.1` 목표):**
  1. 30시드 실월드에서 `find_nearby_water()` → `select_fishing_catch()` 경로로 `glacier_salmon`·`frost_cod` 포획 가능 (`META-F001`).
  2. 3시드 균형 청크에서 신규 8종 광석 지표 노두 `surf > 0` 및 `tin_ore`/`silver_ore`/`rune_stone_ore` 접근성 확보, `verify_zero_arbitrage(hyb=0.0/1.0)` 유지 (`META-F002`).
  3. `K`/`J` 모달 및 `INVENTORY → K` 전환 시 `sim.step()` 미실행, `wolf` 인접 60틱 생존 (`META-F003`).
  4. `256`캠프 포화 상태에서도 처치된 중간보스 3일 쿨타임 유지, 처치된 `rare_boss` 자동 정리, `96m+` 이탈·복귀 시 기처치 호위 무한 재생성 차단 (`META-F004`).
  5. `start_city` 첫 진입 NPC 텍스처 생성 합계 `< 80 ms` (역할/바리언트 시드 통합 + 베이스 경량화), `24`몹+`256`캠프 `sim.step()` `< 4.0 ms/틱` (`update_elite_camps` 스로틀링 + 원시 정수 고체 조회) (`META-F005`, `META-F006`).
  6. 기존 `858` 테스트 전량 PASS + Opt-in `registry.json == {"schema_version": 1, "models": {}}` (번들 `.glb` `0`건) 유지.
- **메타 감사 재개 조건:** 위 `META-F001`~`META-F006` 보완 커밋 완료 후 재감사 요청 시, 또는 (a) 실기기 Windows 10 플레이테스트에서 신규 프레임/입력 병목이 관측되거나, (b) 첫 실제 `.glb` 에셋이 등록되거나, (c) `bosses.py`/`hud.py` 대규모 분할 리팩터링이 수행될 때 본 Finding ID(`META-F001`~`META-F010`)를 보존해 재검증한다.

---

## 7. Coder Handoff Prompt

```text
First run `git pull --ff-only origin main` to fetch the standalone Meta-Audit #1 report at `docs/audit/meta_audit_report_1.md` (auditing `v0.8.0` @ `59f9ec0` under `GHack/AI_META_AUDIT_STANDARD.md` v1.0 & `GHack/AGENTS.md` v1.4).

Context: Turn 13 regular audit remains **PASS** (`858/858`), but the cross-system Meta-Audit uncovered **6 High-Impact confirmed gameplay/stability defects (`META-F001`~`META-F006`)** plus **2 Medium process/migration improvements (`META-F007`, `META-F009`)** and **1 policy choice (`META-F008`)** where individually-passing features conflict in real play.

Please implement a focused **`v0.8.1` Playability & Stability Hardening** patch addressing:

### Priority 1 (Must Fix — Confirmed High-Impact Playability & Frame-Stability Defects)
1. **`META-F001` (Unobtainable Mountain Fish — 5 items / 3 recipes):** `ROCK_SNOW_MOUNTAIN` generates `0` water tiles across 30/30 seeds (`min_h=21 > SEA_LEVEL=14`), while `lifestyle.py:839` passes `bobber_pos` to `select_fishing_catch()`, making `glacier_salmon`, `frost_cod`, `seared_salmon`, `frost_cod_chowder`, and `glacier_fish_stew` 100% unobtainable. Keep `SEA_LEVEL=14` untouched (it is coupled across 39+ places in `settlements.py`/etc.); instead resolve fishing biome in `lifestyle.py` using both `bobber_pos` and `player.pos` (plus nearby mountain ridge border check within cast range, and extend `find_nearby_water()` downward `dy` search to `-6..0` so players standing on mountain banks can cast into adjacent border rivers), and/or allow mountain-edge rivers / cold-water overlap so `glacier_salmon` and `frost_cod` are genuinely catchable in real generated worlds.
2. **`META-F002` (8 New Ores `surf=0` + 2.5D Isometric Raycast Occlusion):** All 8 new `v0.8.0` ores have `0` surface exposure (`surf=0`), and `tin_ore`, `silver_ore`, `rune_stone_ore` have zero shop/mob/ruin fallback (gating 38 items & 35 recipes including `large_chest`, Bronze/Silver tiers, `iron_door`, `obsidian_pickaxe`, `rune_ingot`). Under the `35.2644°` orthographic camera without caves or cutaway, even an `11×11` pit (`968` blocks) cannot raycast `y=9`. Add biome-appropriate surface ore outcrops in `world/generator.py:_populate_features()` (respecting `in_sanctuary` and `no_foliage_mask`, without altering `sample_column()`) matching the existing `coal/copper/iron` outcrop pattern, and optionally add modest mob/ruin drops for `tin_ore`, `silver_ore`, `rune_stone_ore` (preserving `verify_zero_arbitrage` for both `hyb=0.0` and `1.0`). Also review `BlockId.SNOW` threshold (`surface_y >= 33` yields only `0.08%` snow columns in mountains; e.g. `>= 29` or `>= 30`).
3. **`META-F003` (`K`/`J` Modals Live-Ticking & `INVENTORY → K` Silent Unpause):** In `app.py:_update()` (`L1862-1907`), skip `sim.step(dt, inp)` whenever `modal_open` (`_skills_open`, `_milestones_open`, `_victory_open`) is `True` (keep camera/HUD updates only) so opening Skills (`K`), Milestones (`J`), or clicking `[스킬 (K)]` from paused `INVENTORY` never paralyzes the player while enemies/DoT/hunger kill them.
4. **`META-F004` (`MAX_ELITE_CAMPS=256` Saturation & `96m` Escort Infinite Farm):**
   - In `game/bosses.py`: remove defeated `rare_boss` entries from `sim.elite_camps` on `kill_monster()` instead of leaking slots permanently, and when `len(camps) >= MAX_ELITE_CAMPS`, evict the oldest/farthest non-cooldown (`defeated_day is None`) entry so active 3-day `mid_boss` cooldowns are NEVER silently dropped.
   - Track cleared escorts (e.g. `escorts_cleared` / `remaining_escorts` or `escorts_day`) in `elite_camps[camp_id]` so killing only escorts and walking `96m+` away and back does not infinitely respawn fresh escort squads for free XP/gold/loot.
5. **`META-F005` (`128×128` Character Texture `294.7 ms` First-City Freeze):**
   - In `render/mesh_builders.py:1658`, key NPC 128×128 texture seed by `(canonical_role, variant_idx)` instead of per-instance `npc_id` (reducing 26+ unique NPC textures to ~8).
   - Optimize `render/atlas.py:build_character_texture_128()` (currently `58.65 ms/texture` via pure-Python `64×64` nested noise loop) down to `< 15 ms/texture` (e.g., `32×32` base noise + sharp `128×128` PIL detail overlay or lightweight precomputed noise LUT, keeping `128×128` RGBA output and zero `numpy`).
6. **`META-F006` (`sim.step()` `7.44–10+ ms/tick` Hotspot):**
   - Throttle `bosses.update_elite_camps()` (`bosses.py:1287`) to `0.5s` (2 Hz) instead of 60 Hz every frame (`-1.35 ms/tick` immediately at 256 camps).
   - Optimize `world/chunk.py:is_solid_if_loaded()` / `get_block_if_loaded()` hot collision path to check raw `int` solid table (`_SOLID_BLOCK_IDS_INT`) without constructing `BlockId(val)` Enum objects `92k+` times per 2 seconds (`4.7×` speedup verified).

### Priority 2 (Targeted Improvements)
7. **`META-F007`:** Add a real-world-generation reachability test in `tests/e2e/test_content_integrity.py` (verifying mountain fish catchability on real `WorldMap` and `surf > 0` ore outcrops) and add `tools` to `compileall` in `.github/workflows/windows-release.yml:42`.
8. **`META-F009`:** In `game/persistence.py`, retroactively unlock level-gated skills (`0 < unlock_level <= player.level`) when loading legacy `v1~v3` saves into `v4`.
9. **`META-F008` (Optional UX Policy):** Consider prioritizing Skill 4 over vehicle reclaim on `X` while in combat (or adding a dedicated vehicle reclaim hint/key) if desired; keep `spec.md` synced with whichever rule you choose.

### Hard Constraints
- Keep `src/voxel_frontier/data/models/registry.json` strictly empty (`{"schema_version": 1, "models": {}}`, `0` bundled `.glb`), zero `numpy` in `src/`, AST security/isolation `0` violations, and all `858+` tests passing with `0` warnings.
- Add dedicated regression tests (`tests/test_meta_audit_1_regressions.py`) covering `META-F001`~`META-F006` and `META-F009`, sync docs, commit, push to `origin/main`, and verify GitHub Actions CI before requesting Meta Re-audit #1.
```
