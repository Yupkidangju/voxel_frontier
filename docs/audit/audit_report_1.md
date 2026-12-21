# D3D Audit Report — Voxel Frontier (`v0.4.0`)

- **감사 기준 문서:** `GHack/AI_AUDIT_DOC_STANDARD.md`, `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_CODING_STANDARD.md`, `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `319835c`, branch `main`)
- **감사 일시:** `2026-12-21`
- **감사 차수:** Turn `1` (`docs/audit/audit_report_1.md`)
- **최종 판정:** **`HOLD`** (`Critical` 1건, `Major` 11건, `Minor` 6건, `Cross-Pass Conflict` 2건)

> **감사 요약:**
> 헤드리스 코어/시뮬레이션 구조(`ursina`/`panda3d` 완전 분리, 결정론적 청크 생성·컬링/AO 메싱, `pytest` 35/35 통과, 원자적 JSON 쓰기, 네트워크/동적 실행 금지)는 전반적으로 탄탄하게 설계·구현되어 있습니다. 그러나 **실제 데스크톱 UI/엔진 통합 경로와 세부 계약·보안 경계**에서 즉시 조치가 필요한 결함이 확인되었습니다:
> 1. **Pass 2 (`Critical`)**: 직교 카메라 마우스 레이캐스트 수평 오프셋에서 `window.aspect_ratio`가 이중 곱셈되어(`app.py:328`) 화면 중앙 외 영역의 클릭/조준이 `1.78×`(16:9 기준) 어긋납니다.
> 2. **Pass 2 (`Major`)**: `raycast_voxel`이 `structures`/`crops`/`WATER`를 무시해 마우스로 구조물/작물 철거가 불가능하고, 깊은 물에서 나룻배가 수면 아래에 배치됩니다.
> 3. **Pass 1 (`Major`)**: `equipment["tool"]` 고아 슬롯, 보관함 UI의 백팩 27칸 누락, `vital_surge` 이속 버프 누락, 원거리 무기의 적 방어력 무시, 초기 스폰 반경(`LOAD_RADIUS=3`) 랜드마크 생성 누락, 보관함 철거 시 내부 아이템 소실 및 고아 데이터 잔존.
> 4. **Pass 3 (`Major`)**: `SaveStore.list_slots()` / `load_world()`의 심볼릭 링크 경로 경계 우회 및 손상·변조 세이브 JSON 역직렬화 크래시/미검증.

---

## 1. Audit Scope

### 1.1 프로젝트 인벤토리
- **프로젝트 경로:** `/home/antigravity/Yupkidangju/voxel_frontier`
- **프로젝트 유형:** Python 데스크톱 2.5D/3D 복셀 액션 RPG 게임 (`Game` + `Desktop`)
- **언어 / 프레임워크 / 런타임:** Python `3.11+` (검증 환경 `3.12.16` / pytest `3.12.3`), Ursina (`>=7.0.0`), Panda3D (`>=1.10.14`), Pillow (`>=10.0.0`), NumPy (`>=1.26.0`, 선언만 존재·실제 미사용), pytest (`>=8.0.0`)
- **소스 디렉터리 (`src/voxel_frontier/`, 25개 파일):**
  - 진입점: `__init__.py`, `__main__.py`, `app.py`
  - 코어 계약: `core/types.py`, `core/events.py`, `core/math_utils.py`
  - 데이터/i18n: `data/catalog.py`, `data/i18n/ko.json`
  - 월드/물리: `world/chunk.py`, `world/generator.py`, `world/mesher.py`, `world/physics.py`
  - 게임 로직: `game/combat.py`, `game/crafting.py`, `game/day_night.py`, `game/entities.py`, `game/inventory.py`, `game/save_store.py`, `game/simulation.py`
  - 오디오: `audio/synth.py`
  - 렌더링/UI: `render/atlas.py`, `render/audio_player.py`, `render/entity_renderer.py`, `render/hud.py`, `render/ui_theme.py`, `render/world_renderer.py`
- **테스트 디렉터리 (`tests/`, 10개 모듈 / 35개 테스트):**
  - `test_world_generation.py`, `test_chunk_and_mesher.py`, `test_physics_and_raycast.py`, `test_combat_and_survival.py`, `test_inventory_and_crafting.py`, `test_save_store.py`, `test_simulation_loop.py`, `test_phase2_lifestyle_and_traps.py`, `test_phase3_transport_and_bosses.py`, `test_phase4_landmarks_and_upgrades.py`
- **설정 / 매니페스트 / CI:** `pyproject.toml`, `requirements.txt`, `.gitignore`, `.gitlab-ci.yml`, `LICENSE`

### 1.2 검사한 문서 및 누락 문서
- **검사 완료 문서:** `spec.md`, `designs.md`, `IMPLEMENTATION_SUMMARY.md`, `DESIGN_DECISIONS.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`, `CHANGELOG.md`, `README.md`
- **누락(부재) 문서 (`AI_AUDIT_DOC_STANDARD.md` §2 기준):** `SECURITY.md`(보안 정책은 `spec.md` §17에 인라인 기재), `LESSONS_LEARNED.md`, `kanban_board.md`, `.env.example`(환경변수 미사용), GitHub Actions 워크플로(저장소는 GitHub에 호스팅되나 CI 파일은 `.gitlab-ci.yml`만 존재)

### 1.3 감사 중 실행한 명령 및 검증 케이스
| 실행 명령 | 결과 | 확인 내용 |
|---|---|---|
| `PYTHONPATH=src pytest -v` | **PASS** (`35 passed in 45.07s`) | Phase 1~4 헤드리스 단위/통합 테스트 및 코어 엔진 비의존 AST 검사 |
| `python3 -m compileall -q src tests` | **PASS** (exit `0`) | 전 소스/테스트 구문 컴파일 검증 |
| `ruby -ryaml -e 'd=YAML.load_file(".gitlab-ci.yml"); p d.keys'` | **PASS** | `.gitlab-ci.yml` YAML 파싱 및 4단계 잡 키 확인 |
| `ensure_voxel_atlas(...)` (임시 디렉터리) | **PASS** (`8,258` bytes PNG 생성) | Pillow 기반 4×4 절차적 아틀라스 생성 검증 |
| 정적 교차 참조/보안 스캔 스크립트 (Python) | **완료** | 카탈로그→`ko.json` 키 누락, 하드코딩 토스트, 이벤트 송수신 커버리지, 동적 실행/네트워크/비결정 `hash()` 검출 |
| `rg -n 'numpy\|\bnp\b' src tests` | **0건** | 선언된 `numpy` 의존성이 코드/테스트에서 전혀 미사용됨을 확인 |
| `rg -n 'equipment\|interact_nearest\|...' src tests` | **완료** | `equipment["tool"]` 미소비, `interact_target` vs `interact_nearest` 등 확인 |
| 동작·보안 프로브 스크립트 10건 (임시 디렉터리, 읽기 전용) | **완료** | 초기 랜드마크 누락, `vital_surge` 이속, 원거리 방어력 무시, 수면 레이캐스트, 상자 철거 아이템 소실, 모닥불 무제한 회복, `SaveStore` 심볼릭 링크·손상 JSON 크래시 실증 |
| Ursina 공식 소스 확인 (`pokepetter/ursina/ursina/mouse.py`) | **완료** | `mouse.x`가 이미 `window.aspect_ratio`를 곱한 UI 좌표계임을 공식 소스로 교차 확인 |

---

## 2. Excluded Scope

| 제외 대상 | 제외 사유 | 영향 및 한계 |
|---|---|---|
| `.git/`, `.pytest_cache/` | VCS 메타데이터 및 테스트 런타임 캐시 | 감사 대상 제품 코드 아님 |
| `xvfb-run` 오프스크린 렌더링 스모크 실행 | 본 감사 VM Python 환경에 `ursina`, `panda3d` 미설치 (`ursina MISSING`, `panda3d MISSING`) | `app.py`, `render/*`는 정적 분석·공식 Ursina 소스 대조·`atlas.py` 실행으로 감사했으며, 실제 Panda3D 프레임 렌더링은 미재실행 |
| `python3 -m build` / `pip wheel` 실실행 | 본 감사 VM에 `build`/`setuptools` 미설치 및 감사 중 외부 패키지 설치 미수행 | `pyproject.toml`, `requirements.txt`, `.gitlab-ci.yml` 정적 분석으로 감사 |
| 실기기 GPU / OpenAL 스피커 / 수동 마우스 조작 플레이 | 원격 Linux VM 환경 한계 (`spec.md` §18, `IMPLEMENTATION_SUMMARY.md` §4) | 타격감·오디오 출력·실시간 프레임레이트는 로컬 데스크톱 환경에서 최종 확인 필요 |

---

## 3. Pass 1: Implementation Compliance Findings

### [IMP-F001] 장착 슬롯 `tool` 미소비(고아 상태) 및 장비 슬롯 UI 해제 불가

- **Pass:** Implementation
- **Pattern:** `IMP-001` (Effective System Integration / Orphan State)
- **Area:** 인벤토리·장비 장착·채굴 연동
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** 백팩에서 곡괭이를 클릭하면 `inventory.equipment["tool"]`에 장착되지만, 시뮬레이션 채굴 로직이 해당 슬롯을 전혀 참조하지 않으며 UI에서도 장비 슬롯을 클릭해 해제할 수 없습니다.
- **Evidence:**
  - `src/voxel_frontier/game/inventory.py:122-131` — `idef.kind == "tool_pickaxe"`를 `self.equipment["tool"]`에 저장.
  - `src/voxel_frontier/game/simulation.py:692-695` — 채굴 시 `active = self.active_item_stack()`(핫바)만 검사. `rg -n 'equipment' src` 결과 `equipment.get("tool")` 참조가 시뮬레이션 전체에 `0`건.
  - `src/voxel_frontier/render/hud.py:354-369` — 장비 슬롯 3칸(`weapon`/`tool`/`armor`)이 클릭 불가능한 `Text`로만 표시됨.
- **Expected:** `designs.md` §4.4("3칸 장비(무기/도구/갑옷) — 클릭으로 핫바/장비 교체") 및 `spec.md` §10/§12에 따라 장착된 도구가 채굴 시 유효하게 동작하고(예: `effective_weapon()`처럼 `effective_tool()` 폴백 제공), 장비 슬롯 클릭으로 백팩/핫바로 해제할 수 있어야 합니다.
- **Actual:** 백팩에서 곡괭이를 클릭해 `equipment["tool"]`에 장착하면 핫바에서 사라진 채 채굴 파워에 반영되지 않으며, 다른 곡괭이를 백팩에 두기 전에는 UI로 되돌릴 수도 없습니다.
- **Impact:** 핵심 채굴 도구가 장착과 동시에 기능 상실·갇힘 상태가 되는 치명적 UX/계약 결함.
- **Suggested Fix:**
  1. `SimulationEngine`에 `effective_tool()` 헬퍼를 추가해 활성 핫바가 도구가 아닐 때도 `equipment["tool"]`의 곡괭이를 채굴에 반영(또는 설계 의도를 명확히 정의).
  2. `hud.py:show_inventory`의 장비 슬롯 3칸을 `Button`으로 만들고 `InventoryState.unequip(slot_key)`를 연결해 클릭으로 해제 가능하게 수정.
- **Re-audit Method:** 백팩에서 `iron_pickaxe` 장착 → 핫바 빈 슬롯 선택 후 `stone` 채굴 시간 비교(장착 도구 반영 확인) + `unequip` 왕복 테스트.
- **Owner:** Coder
- **Notes:** `weapon` 슬롯은 `simulation.py:266`에서, `armor` 슬롯은 `inventory.py:163`에서 소비되고 있어 `tool` 슬롯만 누락된 상태입니다.

---

### [IMP-F002] 보관함 UI(`STORAGE`)에서 백팩 27슬롯 누락

- **Pass:** Implementation
- **Pattern:** `IMP-001` (Domain vs UI Layer Drift)
- **Area:** 보관함 UI (`render/hud.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** 보관함 패널(`show_storage`)이 플레이어의 핫바 9칸만 렌더링하고 백팩 27칸을 전혀 표시하지 않아, 백팩 아이템을 상자에 넣을 수 없습니다.
- **Evidence:**
  - `designs.md` §4.5: "플레이어 인벤토리와 보관함 18슬롯을 나란히 배치; 슬롯 클릭으로 상호 이동."
  - `src/voxel_frontier/render/hud.py:482-504`: `show_storage`는 상자 18칸(`CHEST_SIZE`)과 `sim.inventory.hotbar` 9칸(`HOTBAR_SIZE`)만 생성하며 `sim.inventory.backpack` 27칸이 누락됨.
- **Expected:** 보관함 화면에서 상자 18칸과 플레이어 백팩 27칸 + 핫바 9칸을 모두 표시하고 클릭으로 상호 이동할 수 있어야 합니다.
- **Actual:** 백팩에 들어있는 아이템은 인벤토리 화면에서 핫바로 옮긴 뒤 다시 상자를 열어야만 보관할 수 있습니다.
- **Impact:** `designs.md` §4.5 계약 미충족 및 자원 정리 UX 심각 저하.
- **Suggested Fix:** `hud.py:show_storage` 우측에 백팩 `27`칸(9×3)과 핫바 `9`칸을 함께 배치하고 `on_inv_click("backpack", i)` 및 `on_inv_click("hotbar", i)`를 연결하세요.
- **Re-audit Method:** `show_storage` 코드 리뷰 및 `transfer_item_to_active_chest("backpack", idx)` / `transfer_item_from_active_chest` UI 콜백 연결 검증.
- **Owner:** Coder
- **Notes:** 도메인 메서드 `transfer_to_chest`는 이미 `"backpack"`을 지원합니다(`inventory.py:194`).

---

### [IMP-F003] 전투 수식 계약 불일치: `vital_surge` 이속 버프 누락 & 원거리 무기 적 방어력 무시

- **Pass:** Implementation
- **Pattern:** `IMP-001` (Forward Sync Formula Drift)
- **Area:** 전투 시스템 (`game/simulation.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** 액티브 스킬 `vital_surge`의 이동 속도 `1.20x` 버프가 적용되지 않고, 활(`wood_bow`)·수정 지팡이(`crystal_staff`) 투사체가 적의 방어력(`target_def`)을 전혀 경감 적용하지 않습니다.
- **Evidence:**
  - `spec.md` §13: "`vital_surge` (`C`): HP `+38% max_hp`, 5초간 이동/공격 버프 `1.20x`"
  - `src/voxel_frontier/game/simulation.py:923-928`: `p.buff_attack_mult = max(p.buff_attack_mult, sdef.buff_mult)`만 설정하고 `p.buff_speed_mult`는 갱신하지 않음.
  - 프로브 2 실증: `skill_3_pressed=True` 후 `buff_attack_mult=1.2`, **`buff_speed_mult=1.0`**.
  - `spec.md` §13: "근접/원거리 데미지: `final = max(1, round(raw * 100 / (100 + target_def)))`"
  - `src/voxel_frontier/game/simulation.py:878-879`: 발사 시 `compute_damage(p.base_attack, weapon_atk, 0.0, ...)`로 `target_defense=0.0` 고정, `_update_projectiles:1170-1176`에서도 `edef.defense`를 재적용하지 않음.
  - 프로브 3 실증: `wood_bow`(ATK 13 + base 8 = 21)로 `rock_golem`(DEF 14) 공격 시 계약값 `round(21 * 100 / 114) = 18` 대신 **`21` 피해 적용**.
- **Expected:** `vital_surge` 시전 시 `buff_speed_mult`와 `buff_attack_mult` 모두 `1.20x` 적용. 원거리 투사체 명중 시 대상 몬스터의 `ENEMIES[mob.enemy_id].defense`가 데미지 수식에 적용.
- **Actual:** `vital_surge` 이동 속도 버프 누락, 원거리 공격 방어력 무시(고방어 보스/골렘 밸런스 붕괴).
- **Impact:** 명세 확정 수식(`spec.md` §13) 위반 및 근접 대비 원거리 무기 과잉 성능.
- **Suggested Fix:**
  1. `simulation.py:926`에 `p.buff_speed_mult = max(p.buff_speed_mult, sdef.buff_mult)` 추가.
  2. `ProjectileEntity`에 `raw_damage`(또는 발사 시 `base_attack + weapon_atk` × 배율)를 저장하고, `_update_projectiles` 명중 시 대상 `edef.defense`로 `compute_damage`를 계산(포탑 투사체도 방어력 적용 여부를 `spec.md`에 명시).
- **Re-audit Method:** `vital_surge` 발동 후 `buff_speed_mult == 1.2` 검증 테스트 및 `wood_bow`/`crystal_staff` → `rock_golem` 명중 데미지(`18`) 회귀 테스트 추가·실행.
- **Owner:** Coder
- **Notes:** 포탑(`arrow_turret`) 피해(`18`)는 고정 피해인지 방어력 경감 대상인지도 `spec.md` §10/§13에 명확히 정합하세요.

---

### [IMP-F004] 초기 스폰 로드 반경(`LOAD_RADIUS=3`) 내 바이옴 랜드마크 생성 누락

- **Pass:** Implementation
- **Pattern:** `IMP-001` (Forward Sync / Initialization Ordering)
- **Area:** 월드 초기화 및 Phase 4 랜드마크 (`game/simulation.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `SimulationEngine.__init__`에서 원점 주변 청크(`-3..3`)를 먼저 로드한 뒤 다시 `update_loaded_chunks`를 호출해 `added`가 빈 리스트가 되면서, 스폰 반경 `28~68`블록 내 유효 랜드마크 청크들이 최초 로드 시 전혀 생성되지 않습니다.
- **Evidence:**
  - `spec.md` §15 Phase 4: "스폰 원점으로부터 반경 `>= 28`블록 떨어진 청크 중 결정론적 해시(`hash2i(cx, cz, seed + 4099) % 10 == 0`)에 해당하는 청크가 최초 로드될 때 1회만 바이옴 유적을 배치한다."
  - `src/voxel_frontier/game/simulation.py:105`: `self.world.update_loaded_chunks(0.0, 0.0, load_radius=LOAD_RADIUS)`로 `(-3..3, -3..3)` 49개 청크 선로드.
  - `src/voxel_frontier/game/simulation.py:138-139`: 신규 월드(플레이어 `(0.5, y, 0.5)`)에서 `added, _ = self.world.update_loaded_chunks(...)` 호출 시 이미 49개 청크가 로드되어 있어 `added == []` 반환 → `_populate_chunk_landmarks([], [])` 실행.
  - 프로브 1 실증: 시드 `1`(`0,-3`, `1,-3`, `3,1`), 시드 `2`(`-2,-3`, `1,-2`, `2,3`, `3,-3`, `3,3`), 시드 `3`(`2,2`, `3,-3`)에서 초기 랜드마크 전부 누락 확인.
- **Expected:** 신규 월드 생성 시 초기 로드된 청크 중 조건(`hypot >= 28` 및 해시 조건)을 만족하는 청크에도 랜드마크가 1회 배치되어야 합니다.
- **Actual:** 초기 49개 청크의 랜드마크가 스킵되어 플레이어가 멀리 이동해 언로드 후 재진입하기 전까지 나타나지 않습니다.
- **Impact:** 스폰 인근 탐험 랜드마크(반경 28~68블록)가 계약과 달리 누락됨.
- **Suggested Fix:** `simulation.py:105`의 반환값 `init_added, _`를 보존하여 `simulation.py:139`에서 `init_added + added`에 대해 `_populate_chunk_landmarks`를 호출하세요(단, 세이브 스냅샷 로드 시에는 `claimed_landmarks` 복원 이후 호출하여 중복 방지).
- **Re-audit Method:** 시드 `1`, `2`, `3`으로 `SimulationEngine(meta)` 생성 직후 `_populate_chunk_landmarks` 수동 호출 없이도 `claimed_landmarks`와 `loot_*` 상자가 생성되는 회귀 테스트 실행.
- **Owner:** Coder
- **Notes:** 기존 `test_phase4_landmarks_and_upgrades.py:55`는 `sim._populate_chunk_landmarks(chunks, events)`를 직접 호출해 이 초기화 결함을 놓쳤습니다.

---

### [IMP-F005] 보관함(`chest`) 철거 시 내부 아이템 영구 소실 및 `chests` 고아 데이터 잔존

- **Pass:** Implementation
- **Pattern:** `IMP-001` (State Integrity / Orphan Data)
- **Area:** 구조물 철거 및 보관함 영속성 (`game/simulation.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** 아이템이 들어 있는 보관함(`chest`)을 채굴해 철거하면 상자 자체만 드랍되고, 내부 아이템은 바닥에 드랍되지 않은 채 영구 소실되며 `self.chests[struct_id]`에 고아 엔트리로 남아 세이브 파일에 영구 누적됩니다.
- **Evidence:**
  - `src/voxel_frontier/game/simulation.py:813-817`:
    ```python
    if bpos in self.structures:
        st = self.structures.pop(bpos)
        self.spawn_drop(st.structure_type, 1, Vec3(st.x + 0.5, st.y + 0.4, st.z + 0.5))
        events.append(make_event("block_broken", x=st.x, y=st.y, z=st.z, block_id=0))
        return
    ```
  - 프로브 5 실증: `crystal_shard`×10을 넣은 `chest` 채굴 후 `cpos in sim.structures == False`, `"ch_1" in sim.chests == True`, `crystal_shard` 드랍 `0`건.
- **Expected:** 보관함 철거 시 내부에 들어 있던 모든 `ItemStack`을 바닥에 드랍하고 `self.chests.pop(st.struct_id, None)`로 정리해야 합니다(또는 비어 있지 않은 상자의 철거를 차단). 또한 `active_chest_id == st.struct_id`이면 초기화해야 합니다.
- **Actual:** 보관함 내부 아이템이 영구 증발하고 고아 데이터가 `world_delta.json`에 남습니다.
- **Impact:** 플레이어 데이터(보관 아이템) 손실 및 세이브 파일 불필요 누적.
- **Suggested Fix:** `st.structure_type == "chest"`인 경우 `self.chests.pop(st.struct_id, [])`의 비어 있지 않은 슬롯을 모두 `self.spawn_drop(...)`으로 방출하세요. 추가로 `campfire` 철거 시 `respawn_anchor`가 사라진 좌표에 남는 경계도 점검하세요.
- **Re-audit Method:** 아이템을 넣은 상자 철거 후 모든 내용물이 드랍되고 `st.struct_id not in sim.chests`임을 검증하는 회귀 테스트 실행.
- **Owner:** Coder
- **Notes:** `DBG-F002` 해결 후 마우스로 상자를 철거할 수 있게 되면 즉시 노출되는 버그입니다.

---

### [IMP-F006] 한국어 i18n 키 누락(`item.alchemy_bench`) 및 코드 내 하드코딩 문자열 잔존

- **Pass:** Implementation
- **Pattern:** `IMP-001` (i18n Contract Drift)
- **Area:** 국제화 / 한국어 문자열 테이블 (`data/i18n/ko.json`, `simulation.py`, `app.py`, `hud.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** `catalog.ITEMS["alchemy_bench"]`가 참조하는 `"item.alchemy_bench"` 키가 `ko.json`에 누락되어 UI에 원시 키가 그대로 노출되며, 일부 토스트/HUD 문자열이 `ko.json` 외부에 하드코딩되어 있습니다.
- **Evidence:**
  - `src/voxel_frontier/data/catalog.py:398`: `ItemDef("alchemy_bench", "item.alchemy_bench", ...)` — `ko.json`에는 `struct.alchemy_bench`만 존재하고 `item.alchemy_bench` 부재(정적 감사 스크립트 확인).
  - 하드코딩 문자열 위치: `simulation.py:1481` (`"이미 보스전이 진행 중입니다!"`), `simulation.py:730-731` (`" (허기 +...)"`, `" 사용!"`), `app.py:210` (`{"weapon": "무기", ...}`), `hud.py:354,358,392,417,513,555`.
- **Expected:** `spec.md` §2/§5 및 `AGENTS.md` §8.1에 따라 모든 카탈로그 `name_key`와 사용자 노출 UI 문자열은 `data/i18n/ko.json`에 정의되어야 합니다.
- **Actual:** 인벤토리·제작·핫바에서 연금대 아이템 이름이 `"item.alchemy_bench"`로 표시되며 일부 안내 문구가 외부화되지 않았습니다.
- **Impact:** UI 표시 깨짐(원시 키 노출) 및 다국어 확장성 저해.
- **Suggested Fix:** `ko.json`에 `"item.alchemy_bench": "연금대"` 및 누락된 토스트/라벨 키를 추가하고, 모든 `ITEMS`/`STRUCTURES`/`ENEMIES`/`SKILLS`/`BIOMES`의 `name_key`가 `ko.json`에 존재함을 검증하는 단위 테스트를 추가하세요.
- **Re-audit Method:** `ko.json` 키 완전성 테스트 실행 및 `tr()` 누락 스캔 0건 확인.
- **Owner:** Coder
- **Notes:** None.

---

### [IMP-F007] 문서 버전·계약·이벤트·수치 드리프트 (2차 요약 및 마스터 문서 동기화 누락)

- **Pass:** Implementation
- **Pattern:** `IMP-004` (Stale Documents & Cross-Document Drift)
- **Area:** 프로젝트 문서 일관성 (`spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** Phase 2~4 구현(`v0.4.0`)이 완료되었으나 `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`의 상단 버전과 일부 섹션이 `0.1.0`(Phase 1) 상태에 머물러 있으며, API 메서드명·이벤트 페이로드·함정 반경·경로가 실제 코드와 어긋납니다.
- **Evidence:**
  - `spec.md`: 헤더·§2 버전 `0.1.0 (Phase 1)`, §4 Non-Goals에 Phase 2~3 제외 문구 잔존, §8 디렉터리 트리에 Phase 2~4 테스트 및 `.gitlab-ci.yml` 누락, §9.1/§11에 `GameMode.WAYPOINT` 및 Phase 2~3 구조물 타입 누락, §11.1에 `SimulationEngine.interact_target()` 기재(실제 코드·테스트는 `interact_nearest()`), §12에 `schema_version: 1`(실제 `3`), §15 함정 반경(`spike_trap 0.85`, `slow_trap 1.20`) vs `catalog.py:314,318`(`0.95`, `1.25`).
  - `designs.md`: 헤더 버전 `0.1.0`, §2 흐름도에 `WAYPOINT` 누락, §6에 미존재 SFX `chop` 표기, `turret_shot`/`teleport` 페이로드 키 `from,to`(실제 코드 `origin,target`), `craft_success`/`save_done` 이벤트는 `GameEvent`로 발행되지 않고 `app.py`에서 직접 처리. 반대로 `door_toggle` 이벤트는 발행되나(`simulation.py:437`) `app.py`/`entity_renderer.py`에서 미처리.
  - `DESIGN_DECISIONS.md`: 헤더 `0.1.0`(ADR-007/008은 v0.2~v0.4 내용).
  - `BUILD_GUIDE.md:16`: 작성자 환경 절대경로 `/home/antigravity/voxel_frontier` 하드코딩; `BUILD_GUIDE.md:64` & `audit_roadmap.md:52`: 이미 GitHub 저장소가 초기화되었으나 `git init`이 Phase 5 미완료 항목으로 남음.
- **Expected:** `spec.md` §1 및 `AGENTS.md` §6.5에 따라 문서 버전(`0.4.0`), API 시그니처, 이벤트 페이로드, 수치, 디렉터리 트리가 실제 구현과 양방향 일치해야 합니다.
- **Actual:** Phase 1 원문과 Phase 2~4 추가 섹션이 공존하며 세부 계약이 불일치합니다.
- **Impact:** 후속 작업자·감사자가 잘못된 API명(`interact_target`), 이벤트 키(`from/to`), 스키마 버전을 참조할 위험.
- **Suggested Fix:** `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`를 `v0.4.0` 기준으로 동기화하고, `door_toggle` 효과음 처리 및 `craft_success`/`save_done` 이벤트 정책을 일치시키세요.
- **Re-audit Method:** 문서 내 API명·이벤트 키·수치·버전 대조 재검사.
- **Owner:** Architect / Coder
- **Notes:** `AI_AUDIT_DOC_STANDARD.md` §15에 따라 `interact_nearest()`, `origin/target` 등은 코드와 복수 테스트에서 일관되게 사용되므로 `Needs Documentation Recovery` 성격도 포함합니다.

---

### [IMP-F008] 모닥불 `F` 상호작용 무제한 즉시 회복 및 사망 드랍 대상 범위 명세 불명확

- **Pass:** Implementation
- **Pattern:** `SPEC-GAP-001`
- **Area:** 생존 밸런스·사망 페널티 계약 (`spec.md`, `simulation.py`, `inventory.py`)
- **Severity:** `Minor`
- **Status:** `Needs Spec Clarification`
- **Summary:** 모닥불에 `F` 키를 누를 때마다 쿨타임 없이 즉시 HP `+20`이 회복되는 동작과, 사망 시 비장착 드랍 대상에서 물약(`potion`)·씨앗(`seed`)·구조물(`structure`)이 제외되는 규칙이 명세에 명시되지 않았습니다.
- **Evidence:**
  - `src/voxel_frontier/game/simulation.py:428-433`: 모닥불 상호작용 시 매번 `p.hp = min(p.max_hp, p.hp + 20.0)` 실행(프로브 8: 0초 내 5회 호출로 HP `10 → 100`). `spec.md` §9.2/§10에는 모닥불 리스폰 지정 및 근처 온기 회복만 언급됨.
  - `src/voxel_frontier/game/inventory.py:145`: `drop_kinds = {"resource", "block", "food"}`만 35% 드랍; `potion`, `seed`, `structure`, `vehicle`, `summon`은 보존. `spec.md` §10은 "비장착 스택 가능 자원의 35%"로만 기술.
- **Expected:** 모닥불 상호작용 회복의 쿨타임/1회성 여부와 사망 드랍 대상 `ItemDef.kind` 집합이 `spec.md`에 명시되어야 합니다.
- **Actual:** 모닥불 `F` 연타로 전투 중 즉시 만피 회복이 가능하며, 사망 드랍 대상 집합이 코드에만 암묵적으로 존재합니다.
- **Impact:** 생존/전투 난이도 우회 가능성 및 사망 페널티 기대 동작 불명확.
- **Suggested Fix:** `spec.md` §10/§13에 (1) 모닥불 상호작용 회복을 제거(온기 초당 회복만 유지)하거나 쿨타임/최초 활성화 한정으로 명시, (2) 사망 드랍 대상 `kind` 목록(`resource`, `block`, `food` 등)을 명시하고 코드를 맞추세요.
- **Re-audit Method:** `spec.md` 명문화 확인 후 관련 단위 테스트 재검증.
- **Owner:** Architect / Human
- **Notes:** 의도된 소프트코어 완화 정책이라면 `spec.md`에 명문화하는 것만으로 해결 가능합니다.

---

## 4. Pass 2: Debug / Engineering Quality Findings

### [DBG-F001] 직교 카메라 마우스 레이캐스트 수평 좌표 `window.aspect_ratio` 이중 곱셈 결함

- **Pass:** Debug
- **Pattern:** `DBG-001` (Camera/Input Projection Defect)
- **Area:** 마우스 에임 및 블록 피킹 (`src/voxel_frontier/app.py`)
- **Severity:** `Critical`
- **Status:** `Needs Fix`
- **Summary:** Ursina의 `mouse.x`는 이미 `window.aspect_ratio`가 곱해진 UI 좌표계(`[-0.5 * aspect_ratio, +0.5 * aspect_ratio]`)인데, `app.py:328`에서 `window.aspect_ratio`를 한 번 더 곱해 수평 방향 마우스 레이캐스트와 공격 조준이 `1.78×`(16:9 기준) 어긋납니다.
- **Evidence:**
  - 공식 Ursina 소스(`pokepetter/ursina/ursina/mouse.py`):
    ```python
    @property
    def x(self):
        return ((pointer.get_x() / window.size.x) - .5) * window.aspect_ratio  # same space as ui stuff
    @property
    def y(self):
        return -((pointer.get_y() / window.size.y) - .5)  # same space as ui stuff
    ```
  - `src/voxel_frontier/app.py:328`:
    ```python
    origin_np = camera.world_position + camera.right * (mx * camera.fov * window.aspect_ratio) + camera.up * (my * camera.fov)
    ```
  - 직교 카메라(`camera.fov` = 수직 가시 월드 높이)에서 `mouse.y ∈ [-0.5, +0.5]` → 수직 오프셋 `my * camera.fov`는 정확하나, `mouse.x ∈ [-0.5 * aspect, +0.5 * aspect]`에 `* window.aspect_ratio`를 추가 곱하면 수평 오프셋이 `[-0.5 * aspect^2 * fov, +0.5 * aspect^2 * fov]`가 되어 화면 우측 끝(`mx = 0.889`)에서 실제 가시 경계(`0.889 * fov`)의 `1.778`배 지점으로 광선이 발사됩니다.
- **Expected:** 직교 카메라 수평 오프셋은 `camera.right * (mx * camera.fov)`여야 하며, 커서가 가리키는 화면상 복셀 블록과 레이캐스트 적중 블록이 일치해야 합니다.
- **Actual:** 화면 중앙(`mx == 0`)을 벗어나면 좌우로 갈수록 마우스 커서와 선택/배치/공격 지점이 크게 어긋납니다.
- **Impact:** 채굴·건축·농사·전투 조준 등 모든 마우스 기반 핵심 플레이가 데스크톱에서 정상 작동하지 않음(배포 차단 수준).
- **Suggested Fix:** `app.py:328`을 `camera.world_position + camera.right * (mx * camera.fov) + camera.up * (my * camera.fov)`로 수정하고, 순수 함수(예: `compute_ortho_ray_origin(cam_pos, cam_right, cam_up, mx, my, fov)`)로 분리해 16:9/4:3 경계값 단위 테스트를 추가하세요.
- **Re-audit Method:** 직교 투영 레이 원점 계산 단위 테스트 PASS + 데스크톱/오프스크린에서 화면 좌우 끝 마우스 좌표 피킹 검증.
- **Owner:** Coder
- **Notes:** 기존 오프스크린 스모크(`--smoke-frames`)는 마우스가 `(0, 0)`에 고정되어 이 결함을 탐지하지 못했습니다.

---

### [DBG-F002] `raycast_voxel`의 구조물·작물·수면 미인식으로 실플레이 철거/배치 단절

- **Pass:** Debug
- **Pattern:** `DBG-001` (Core-Render Integration Chain Break)
- **Area:** 복셀 레이캐스트 및 상호작용 (`world/physics.py`, `app.py`, `game/simulation.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `raycast_voxel`이 `WorldMap` 블록만 검사하고 `BlockId.WATER`를 건너뛰며 `sim.structures`/`sim.crops`를 전혀 검사하지 않아, 실플레이에서 마우스로 구조물·작물을 채굴할 수 없고 2블록 이상 깊이의 강물 위에서는 나룻배가 수면 아래에 배치됩니다.
- **Evidence:**
  - `src/voxel_frontier/world/physics.py:145-147`: `bid = world.get_block(bx, by, bz)` 후 `if bid not in (BlockId.AIR, BlockId.WATER):`만 히트 처리.
  - `src/voxel_frontier/app.py:332`: `raycast_voxel(ray_orig, ray_dir, max_dist=140.0, world=self.sim.world, include_non_solid=True)` 호출 — 구조물/작물 좌표 집합이나 수면 옵션 미전달.
  - 프로브 4 실증: `y=13, 14`가 `WATER`이고 바닥 `y=12`가 `SAND`인 강을 향해 레이캐스트하면 `block_pos=(3, 12, 0)`, `place_pos=(3, 13, 0)`(수중!)을 반환 → `_try_place_vehicle("rowboat", ...)`가 수면(`14.85`)이 아닌 수중(`13.85`)에 나룻배를 배치하며, 수심이 깊으면 `REACH_DIST` 초과로 배치 자체가 실패.
  - 구조물(`workbench`, `chest`, `wood_wall`, `arrow_turret` 등)과 작물은 `WorldMap`상 `AIR`이므로 레이가 통과해 `simulation.py:802, 813`의 작물/구조물 채굴 분기에 도달 불가.
- **Expected:**
  1. 레이캐스트가 `sim.structures` 및 `sim.crops` 점유 셀도 히트 대상으로 인식해 구조물/작물 철거 및 상면 배치가 가능해야 합니다.
  2. 활성 아이템이 `rowboat`이거나 `fishing_rod`일 때는 수면(`BlockId.WATER` 중 위가 `AIR`인 셀)에 레이캐스트가 적중해야 합니다.
- **Actual:** 마우스 클릭으로 설치된 구조물/작물을 철거할 수 없고, 깊은 강물에서 나룻배 배치가 수중/실패로 동작합니다.
- **Impact:** 건축 철거, 작물 제거, 강물 나룻배 배치 등 Phase 1~3 핵심 조작이 실플레이에서 깨짐.
- **Suggested Fix:** `raycast_voxel`에 선택적 인자 `extra_targets: set[tuple[int, int, int]] | None = None` 및 `include_water: bool = False`를 추가하고, `app.py:_compute_mouse_aim_and_target`에서 `set(sim.structures.keys()) | set(sim.crops.keys())`와 활성 아이템 기반 `include_water` 플래그를 전달하세요.
- **Re-audit Method:** 구조물 셀 히트, 작물 셀 히트, 2블록 이상 수심의 수면(`y=14`) 히트 및 나룻배 배치 높이(`SEA_LEVEL` 수면) 회귀 테스트 실행.
- **Owner:** Coder
- **Notes:** `test_phase3_transport_and_bosses.py:38`이 `VehicleEntity`를 직접 삽입해 테스트했기 때문에 레이캐스트 경로 결함이 가려졌습니다.

---

### [DBG-F003] 문자열 월드 시드 변환에 프로세스 비결정적 `hash()` 사용

- **Pass:** Debug
- **Pattern:** `DBG-002` (Deterministic Reproducibility)
- **Area:** 월드 생성 UI (`src/voxel_frontier/render/hud.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** 월드 생성 폼에서 숫자가 아닌 문자열 시드를 입력할 때 Python 내장 `hash(raw_seed)`를 사용하여, 프로세스를 재시작할 때마다 동일한 시드 문자열이 서로 다른 숫자 시드로 변환됩니다.
- **Evidence:**
  - `src/voxel_frontier/render/hud.py:296`: `seed_val = abs(hash(raw_seed)) % 999999`
  - Python 3는 기본적으로 매 프로세스마다 `PYTHONHASHSEED`를 무작위화하므로 `hash("frontier")` 값이 실행마다 달라집니다.
- **Expected:** 동일 시드 문자열은 실행 세션·OS와 무관하게 항상 동일한 정수 시드로 결정론적 변환되어야 합니다(`spec.md` §3.2, §5).
- **Actual:** 문자열 시드로 만든 월드를 다른 세션에서 같은 문자열 시드로 재현할 수 없습니다.
- **Impact:** 시드 공유 및 결정론적 월드 재현성 계약 훼손.
- **Suggested Fix:** `hashlib.blake2b(raw_seed.encode("utf-8"), digest_size=4)` 또는 `zlib.crc32(raw_seed.encode("utf-8")) % 999999` 등 결정론적 해시 함수(별도 순수 헬퍼 함수로 `core/math_utils.py`에 배치)로 교체하세요.
- **Re-audit Method:** 별도 서브프로세스(`PYTHONHASHSEED=1` vs `PYTHONHASHSEED=2`)에서 동일 시드 문자열 변환 결과가 일치함을 테스트로 검증.
- **Owner:** Coder
- **Notes:** None.

---

### [DBG-F004] 미니맵 0.5초마다 신규 `Texture` 할당(GPU 리소스 누수) 및 메인 스레드 과부하

- **Pass:** Debug
- **Pattern:** `DBG-001` (Runtime Stability / Resource Management)
- **Area:** 미니맵 렌더링 (`src/voxel_frontier/render/hud.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `_refresh_minimap`이 0.5초마다 기존 텍스처를 재사용하지 않고 매번 `Texture(img)`를 새로 생성하며, 매 갱신마다 1,024회 `sample_column()`을 동기 실행합니다.
- **Evidence:**
  - `src/voxel_frontier/render/hud.py:648-656`: `32×32 = 1024`회 `sim.world.generator.sample_column(wx, wz)` 호출(각 호출당 7회 이상 다중 옥타브 fBm 노이즈 계산).
  - `src/voxel_frontier/render/hud.py:684-685`:
    ```python
    self._minimap_tex = Texture(img)
    self._minimap_ent.texture = self._minimap_tex
    ```
- **Expected:** 기존 `self._minimap_tex`에 `self._minimap_tex.apply()`(또는 Panda3D `setRamImage` 갱신)로 인플레이스 업데이트하고, 플레이어가 이동하지 않았을 때는 지형 베이스 이미지를 캐싱해 동적 마커만 덧그려야 합니다.
- **Actual:** 분당 120개의 `Texture` 객체가 생성·교체되며, 0.5초마다 메인 스레드에서 수천 회 파이썬 루프 fBm 계산이 발생합니다.
- **Impact:** 장시간 플레이 시 GPU/메모리 점유 증가 및 0.5초 주기 프레임 스터터링 유발.
- **Suggested Fix:** 플레이어 `(cx, cz)`가 변했을 때만 지형 배경 `Image`를 갱신(또는 청크별/그리드 캐시 사용)하고, `Texture`는 1회 생성 후 `self._minimap_tex.apply()`로 픽셀 버퍼만 갱신하세요.
- **Re-audit Method:** `_refresh_minimap` 반복 호출 시 `id(self._minimap_tex)` 불변 및 정지 상태에서 `sample_column` 재호출 생략 확인.
- **Owner:** Coder
- **Notes:** None.

---

### [DBG-F005] 의존성 패리티 불일치(`numpy` 미사용, `pytest` 혼재) 및 설치형 실행 시 데이터 경로 취약성

- **Pass:** Debug
- **Pattern:** `DEP-001` / `BUILD-001` / `ARCH-001`
- **Area:** 패키지 매니페스트·런타임 경로 설정 (`pyproject.toml`, `requirements.txt`, `app.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `numpy`가 런타임 의존성으로 선언되어 있으나 코드 전체에서 한 번도 import 되지 않고, `requirements.txt`와 `pyproject.toml` 간 개발 의존성(`pytest`) 분리가 어긋나며, 휠 설치 후 `voxel-frontier` CLI 실행 시 `saves/`·`.cache/`를 `Path.cwd()`에 무분별하게 생성합니다.
- **Evidence:**
  - `pyproject.toml:14`, `requirements.txt:3`: `numpy>=1.26.0` 선언, 그러나 `rg -n "numpy|\bnp\b" src tests` 결과 `0`건. `numpy` 미설치 환경에서도 `pytest` 35/35 전부 PASS.
  - `requirements.txt:5`는 `pytest>=8.0.0`을 일반 의존성에 포함, `pyproject.toml:19-21`은 `[project.optional-dependencies].dev`에 분리.
  - `src/voxel_frontier/app.py:504-506`:
    ```python
    project_root = Path(__file__).resolve().parents[2]
    if not (project_root / "spec.md").exists():
        project_root = Path.cwd()
    ```
    휠 설치 후 `voxel-frontier` 엔트리포인트 실행 시 `spec.md`가 없어 현재 작업 디렉터리(`cwd`)에 `saves/`와 `.cache/`를 생성하며, 환경변수나 사용자 데이터 디렉터리 제어점(`ARCH-001`)이 부재함.
- **Expected:** 실제 사용하는 의존성만 선언해 설치 경량화·패리티를 유지하고, 런타임 데이터 디렉터리는 단일 설정 모듈(예: `VOXEL_FRONTIER_HOME` 환경변수 → 개발 시 리포 루트 → 배포 시 OS 사용자 데이터 디렉터리)에서 일관 관리해야 합니다.
- **Actual:** 불필요한 대형 패키지(`numpy`) 강제 설치 및 읽기 전용 CWD(예: 데스크톱 바로가기)에서 실행 시 시작 실패 위험.
- **Impact:** 배포 패키지 비대화, 매니페스트 드리프트, 패키징 배포 실행 시 쓰기 권한 오류 위험.
- **Suggested Fix:**
  1. `numpy`를 실제로 사용하지 않는다면 `pyproject.toml`, `requirements.txt`, `spec.md` §6, `designs.md` §2.1에서 제거(또는 실제 청크/메싱에 활용).
  2. `requirements.txt`를 런타임 전용으로 두고 `requirements-dev.txt` 또는 `pip install -e ".[dev]"`로 일원화.
  3. 런타임 경로 해석을 전용 설정 헬퍼(예: `core/config.py`)로 중앙화하고 테스트 심(seam) 제공.
- **Re-audit Method:** `pyproject.toml`·`requirements.txt`·CI 설치 명령 대조 및 읽기 전용 CWD + `VOXEL_FRONTIER_HOME` 환경변수 테스트.
- **Owner:** Coder / Architect
- **Notes:** `.gitlab-ci.yml`의 `test_headless`는 `pip install -r requirements.txt`에 의존하므로 `pytest` 분리 시 CI의 `before_script`도 함께 갱신해야 합니다.

---

### [DBG-F006] 핵심 실패모드 회귀 테스트 누락

- **Pass:** Debug
- **Pattern:** `TEST-001` (Failure-Mode Regression Coverage)
- **Area:** 테스트 스위트 (`tests/`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** 35개 테스트가 정상 경로를 넓게 커버하지만, 이번 감사에서 발견된 핵심 경계·실패모드(손상 세이브, 심볼릭 링크, 원거리 방어력, 초기 랜드마크, 상자 철거, `vital_surge` 이속, 시드 결정성, i18n 키 완전성, 직교 레이 투영)를 고정하는 회귀 테스트가 없습니다.
- **Evidence:**
  - `tests/test_phase4_landmarks_and_upgrades.py:52-55`: `sim._populate_chunk_landmarks` 직접 호출로 `__init__` 누락 결함 미검출.
  - `tests/test_phase3_transport_and_bosses.py:38`: `VehicleEntity` 직접 주입으로 수면 레이캐스트 미검출.
  - `tests/test_save_store.py`: `../etc` 문자열만 검증하며 심볼릭 링크 및 손상 JSON 로드 미검증.
- **Expected:** 각 수정 사항 및 주요 경계 실패모드에 대해 실패 원인이 이름과 단언에 드러나는 명시적 회귀 테스트를 보유해야 합니다(`AI_AUDIT_DOC_STANDARD.md` `TEST-001`, `AI_CODING_STANDARD.md` §5).
- **Actual:** 해피패스 위주 커버리지로 통합/경계 결함이 통과됨.
- **Impact:** 향후 리팩터링/확장 시 동일 결함 재발 위험.
- **Suggested Fix:** `IMP-F001`~`IMP-F006`, `DBG-F001`~`DBG-F003`, `SEC-F001`~`SEC-F003` 수정과 함께 각각 대응하는 회귀 테스트를 추가하세요.
- **Re-audit Method:** 신규 회귀 테스트 명칭·단언 검토 및 `PYTHONPATH=src pytest -v` 전량 PASS 확인.
- **Owner:** Coder
- **Notes:** None.

---

### [DBG-F007] 청크 경계 로드 시 인접 청크 메시 미갱신 및 마우스 해제 시 `mining_needed` 미초기화

- **Pass:** Debug
- **Pattern:** `DBG-001` (Incremental State Consistency)
- **Area:** 청크 메싱 / 채굴 상태 (`world/chunk.py`, `world/mesher.py`, `game/simulation.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** 새 청크가 로드될 때 이미 메시가 생성된 인접 청크의 `dirty` 플래그를 세우지 않아 청크 경계 내부 면이 영구 잔존하며, 물 블록 측면 면이 생성되지 않아 수중 인접 굴착 시 빈 공간이 노출됩니다. 또한 채굴 중단 시 `mining_needed`가 `0.0`으로 초기화되지 않습니다.
- **Evidence:**
  - `src/voxel_frontier/world/chunk.py:59-75`: `ensure_chunk`가 새 청크를 등록할 때 인접 4개 청크(`cx±1, cz±1`)에 `dirty = True`를 설정하지 않음(`mesher.py:89`는 미로드 이웃을 `AIR`로 간주해 경계면을 생성).
  - `src/voxel_frontier/world/mesher.py:108-124`: `BlockId.WATER`는 상면(`y+1 == AIR`)만 생성하고 인접 `AIR` 방향 측면은 생략.
  - `src/voxel_frontier/game/simulation.py:704-706`: 버튼 해제 시 `p.mining_target = None; p.mining_progress = 0.0`만 초기화하고 `p.mining_needed = 0.0` 누락(현재 `hud.py:546`이 `mining_target is not None`도 함께 검사해 가려짐).
- **Expected:** 신규 청크 로드 시 기존 인접 청크 경계면이 재컬링되고, 채굴 해제 시 3개 채굴 상태 필드가 일괄 초기화되어야 합니다.
- **Actual:** 청크 경계에 불필요한 내부 삼각형이 누적되고 채굴 상태 필드가 부분 잔류합니다.
- **Impact:** 경계 폴리곤 낭비/미세 경계 아티팩트 및 상태 비일관성.
- **Suggested Fix:** `WorldMap.ensure_chunk` 완료 시 이미 존재하는 인접 청크 `(cx±1, cz)`, `(cx, cz±1)`에 `dirty = True` 설정(단, `initial_burst`에서 49개 전부 로드 후 메싱하므로 초기 프레임 비용 영향 없음), `simulation.py:706`에 `p.mining_needed = 0.0` 추가.
- **Re-audit Method:** 청크 `(0,0)` 메싱 후 `(1,0)` 로드 시 `(0,0).dirty == True` 및 경계면 감소 확인, 채굴 중단 후 `mining_needed == 0.0` 테스트.
- **Owner:** Coder
- **Notes:** 물 측면 메싱은 필요 시 개선(Minor).

---

## 5. Pass 3: Security Findings

### [SEC-F001] `SaveStore.list_slots()` 및 `load_world()`의 심볼릭 링크 경로 경계 우회

- **Pass:** Security
- **Pattern:** `SEC-004` (Path & Filesystem Boundary Control)
- **Area:** 세이브 저장소 경로 격리 (`src/voxel_frontier/game/save_store.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `SaveStore._slot_dir()`는 `Path.resolve()`로 `saves_root` 경계를 검사하지만, `list_slots()`는 `_slot_dir()`를 거치지 않고 디렉터리 심볼릭 링크를 따라가 외부 `meta.json`을 읽으며, `load_world()`도 슬롯 내부의 파일 심볼릭 링크(`meta.json`/`player.json`/`world_delta.json`)가 `saves_root` 밖을 가리키는 경우를 차단하지 못합니다.
- **Evidence:**
  - `spec.md` §17: "저장/삭제 경로는 반드시 `saves_root` 하위로 `Path.resolve()` 검증하여 디렉터리 트래버설을 차단한다."
  - `src/voxel_frontier/game/save_store.py:75-85` (`list_slots`): `child.is_dir()` 및 `SLOT_ID_RE.match(child.name)`만 확인 후 `child / "meta.json"` 직접 읽기.
  - `src/voxel_frontier/game/save_store.py:145-162` (`load_world`): `slot_dir`은 `_slot_dir()`로 검증되나, `meta_path`, `player_path`, `delta_path` 개별 파일의 `.resolve()` 경계 및 `is_symlink()` 검사가 없음.
  - 보안 프로브 실증:
    - `saves/evil_link -> outside_secret` 심볼릭 링크에 대해 `list_slots()`가 `[('evil_link', 'ESCAPED')]` 반환.
    - `saves/valid_slot/player.json -> outside_secret/leaked.json`에 대해 `load_world()`가 외부 파일 JSON을 그대로 로드.
- **Expected:** `saves/` 하위 모든 슬롯 디렉터리 및 JSON 파일 읽기/쓰기/삭제가 심볼릭 링크를 거부하거나 `.resolve()` 후 `self.root` 하위 포함 여부를 독립 검증해야 합니다.
- **Actual:** `list_slots()`와 `load_world()`에서 심볼릭 링크를 통한 `saves_root` 외부 파일 읽기가 가능합니다.
- **Impact:** 외부에서 공유/압축 해제된 세이브 슬롯에 심볼릭 링크가 포함된 경우 `saves_root` 경계가 우회되어 임의 JSON 파일 내용이 UI/게임 상태에 노출됨(`spec.md` §17 보안 경계 미달).
- **Suggested Fix:**
  1. `list_slots()`에서 `if child.is_symlink(): continue` 및 `slot_dir = self._slot_dir(child.name)` 호출.
  2. 공용 헬퍼 `_safe_slot_file(slot_dir: Path, filename: str) -> Path`를 추가해 `is_symlink()` 거부 및 `resolved.is_relative_to(slot_dir)` 검증 후 `load_world`/`list_slots`/`_atomic_write_json` 전 경로에 적용.
- **Re-audit Method:** 디렉터리 심볼릭 링크(`list_slots`), 파일 심볼릭 링크(`load_world`의 `meta.json`/`player.json`/`world_delta.json`) 차단 회귀 테스트 추가 및 PASS 확인.
- **Owner:** Coder
- **Notes:** `_slot_dir()` 자체의 `../etc` 및 디렉터리 심볼릭 링크 차단은 `save_world`/`delete_world`에서 정상 동작함을 프로브로 확인했습니다.

---

### [SEC-F002] 손상·변조 세이브 JSON 역직렬화 미방어 크래시 및 스키마 값 미검증

- **Pass:** Security
- **Pattern:** `SEC-004` (Untrusted Input / Deserialization Hardening)
- **Area:** 세이브 로딩 및 스냅샷 복원 (`game/save_store.py`, `game/simulation.py`, `world/chunk.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `SaveStore.load_world()`가 손상된 JSON이나 타입 불일치 필드를 예외 처리하지 않아 앱이 즉시 크래시하며, `_restore_snapshot()`과 `WorldMap.ensure_chunk()`가 복원된 `BlockId`, `item_id`, `structure_type`, 수량, 강화 수치, 부동소수점 유한성(`NaN`/`Inf`)을 검증하지 않습니다.
- **Evidence:**
  - `src/voxel_frontier/game/save_store.py:148,153,162`: `json.loads(...)` 및 `from_dict(...)` 주변에 `try/except` 없음. 프로브 6b 실증: 손상된 `player.json` 로드 시 `JSONDecodeError` 미처리 크래시.
  - `src/voxel_frontier/world/chunk.py:73`: `BlockId(bid)` — 미정의 정수 입력 시 `ValueError` 크래시.
  - `src/voxel_frontier/game/simulation.py:141-179`: `gear_upgrades` 음수/초과값(`+999`), `NaN`/`Inf` 좌표, 미등록 `item_id`/`structure_type`을 그대로 수용 → `hud.py:378,397`의 `ITEMS[st.item_id]`에서 `KeyError` 크래시 유발.
- **Expected:** 손상된 세이브는 안전하게 `None`(또는 `ActionResult(False, ...)`)을 반환하고 사용자 토스트로 안내해야 하며, 복원된 데이터는 유효한 카탈로그 ID·유한 좌표·허용 범위(`[0, MAX_UPGRADE_LEVEL]`, `1 <= quantity <= max_stack`)로 검증/정규화되어야 합니다.
- **Actual:** 세이브 파일 일부 손상 또는 변조 시 월드 로드/인벤토리 표시 중 미처리 예외로 즉시 종료됩니다.
- **Impact:** 로컬 세이브 손상 시 복구 불가 크래시 및 변조 세이브 공유 시 DoS/상태 오염.
- **Suggested Fix:**
  1. `load_world()`에서 `(OSError, json.JSONDecodeError, KeyError, TypeError, ValueError)`를 포착해 경고 로그 출력 후 `None` 반환(`app.py:load_and_start_world`에서 실패 토스트 표시).
  2. `_restore_snapshot()` 및 `ItemStack`/`StructureInstance`/`WorldMap.ensure_chunk`에서 미등록 ID 무시·수량 클램프·`gear_upgrades` `[0, 5]` 클램프·`math.isfinite` 좌표 검증 추가.
- **Re-audit Method:** 손상 JSON, 미등록 `item_id`/`BlockId`, `NaN` 좌표, `gear_upgrades=99`를 포함한 세이브 로드 회귀 테스트 실행.
- **Owner:** Coder
- **Notes:** `pickle`/`eval`/`exec` 미사용 및 순수 JSON 저장 원칙(`spec.md` §17)은 준수되고 있음을 확인했습니다.

---

### [SEC-F003] `catalog.load_i18n(lang)` 언어 코드 경로 검증 부재

- **Pass:** Security
- **Pattern:** `SEC-004` (Path Boundary Defense-in-Depth)
- **Area:** i18n 로더 (`src/voxel_frontier/data/catalog.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** `load_i18n(lang)`이 `lang` 파라미터 검증 없이 파일 경로를 조합합니다.
- **Evidence:**
  - `src/voxel_frontier/data/catalog.py:567-575`: `path = Path(__file__).parent / "i18n" / f"{lang}.json"` — `lang`에 `../../...` 등 경로 구분자가 들어가도 검증 없이 `read_text()` 실행.
- **Expected:** `lang`은 허용 패턴(`^[a-zA-Z0-9_-]{2,16}$`) 및 `i18n_dir` 하위 `resolve()` 경계 검증을 통과해야 합니다.
- **Actual:** 현재 호출부는 `"ko"` 리터럴만 전달하지만, 다국어 설정 확장 시 경로 트래버설 진입점이 될 수 있습니다.
- **Impact:** 현재 직접 악용 경로는 낮음(Low), 향후 설정/CLI 연동 시 임의 JSON 파일 읽기 위험.
- **Suggested Fix:** `re.fullmatch(r"[a-zA-Z0-9_-]{2,16}", lang)` 검증 및 `resolved.is_relative_to(i18n_root)` 확인 후 미일치 시 `"ko"` 폴백 또는 `ValueError` 발생.
- **Re-audit Method:** `load_i18n("../something")` 거부 단위 테스트 확인.
- **Owner:** Coder
- **Notes:** Pass 3에서 별도 확인한 **통과(Verified) 보안 통제**: `eval`/`exec`/`pickle`/`marshal`/`subprocess`/`os.system` `0`건, 네트워크 클라이언트/서버(`socket`/`urllib`/`requests`/`http`) `0`건, `_atomic_write_json`의 `.tmp` + `fsync` + `os.replace` 정상 구현.

---

## 6. Cross-Pass Conflicts

### [XPF-F001] 헤드리스 테스트 35/35 PASS vs 실플레이 핵심 상호작용(마우스 조준·레이캐스트·도구 장착) 단절

- **Related Findings:** `IMP-F001`, `IMP-F002`, `DBG-F001`, `DBG-F002`, `DBG-F006`
- **Conflict:**
  - **Implementation Pass / 기존 검증 기록:** 헤드리스 `pytest` 35/35가 통과하고 `IMPLEMENTATION_SUMMARY.md`·`audit_roadmap.md`가 Phase 1~4 완료를 보고합니다.
  - **Debug / Engineering Quality Pass:** 실제 데스크톱 입력 경로(`app.py:328`의 `aspect_ratio` 이중 곱셈, `raycast_voxel`의 구조물/작물/수면 미인식)와 UI 연결(`hud.py`의 백팩 미표시 및 `equipment["tool"]` 고아 슬롯)에서 핵심 상호작용이 동작하지 않습니다.
- **Resolution:** `AI_AUDIT_DOC_STANDARD.md` §9·§13에 따라 헤드리스 테스트 통과만으로 전체 `PASS` 또는 배포 가능 판정을 내릴 수 없습니다. UI/렌더 통합 경계 결함 수정 및 회귀 테스트 확보가 필수입니다.
- **Gate Impact:** **`HOLD`** (Phase 4 최종 릴리스 차단)
- **Required Fix Before PASS:** `DBG-F001`, `DBG-F002`, `IMP-F001`, `IMP-F002` 수정 및 대응 회귀 테스트 추가.

---

### [XPF-F002] 세이브 경로 보안 `PASS` 기록 vs 심볼릭 링크·손상 JSON 우회 확인

- **Related Findings:** `IMP-F007`, `SEC-F001`, `SEC-F002`
- **Conflict:**
  - **Implementation Pass / 기존 로드맵:** `audit_roadmap.md` §1 게이트 4가 `saves/<slot_id>/` 경로 검증 테스트 통과를 `PASS`로 기록했습니다.
  - **Security Pass:** `list_slots()` 디렉터리 심볼릭 링크, `load_world()` 파일 심볼릭 링크, 손상/변조 JSON 미처리 크래시가 실증되었습니다.
- **Resolution:** 보안 경계는 구현 문서·기존 체크리스트와 독립된 게이트 조건(`AI_AUDIT_DOC_STANDARD.md` §13)입니다. 보안 통제를 전 파일 연산 경로로 일원화해야 합니다.
- **Gate Impact:** **`HOLD`** (Pass 3 보안 게이트 미통과)
- **Required Fix Before PASS:** `SEC-F001`, `SEC-F002` 수정 및 심볼릭 링크·손상 JSON 회귀 테스트 통과.

---

## 7. Required Fixes Before PASS

전체 `PASS` 전환을 위해 반드시 수정해야 하는 `Critical` / `Major` 항목(우선순위 순):

1. **`DBG-F001` (`Critical`)**: `app.py:328` 직교 카메라 마우스 레이캐스트 `window.aspect_ratio` 이중 곱셈 제거 + 단위 테스트.
2. **`DBG-F002` (`Major`)**: `raycast_voxel`에 구조물(`structures`)·작물(`crops`)·수면(`WATER`, 나룻배/낚싯대 시) 피킹 지원 추가 및 `app.py` 연동.
3. **`IMP-F001` (`Major`)**: `equipment["tool"]`을 채굴 로직에 연결하고, `hud.py` 장비 슬롯 3칸 클릭 해제 구현.
4. **`IMP-F002` (`Major`)**: `hud.py:show_storage`에 백팩 27칸 렌더링 및 클릭 이동 연결.
5. **`IMP-F003` (`Major`)**: `vital_surge` `buff_speed_mult` 적용 + 원거리 무기 투사체 명중 시 적 `defense` 반영.
6. **`IMP-F004` (`Major`)**: `SimulationEngine.__init__`에서 초기 로드 청크(`init_added`)에도 랜드마크 생성 호출.
7. **`IMP-F005` (`Major`)**: 보관함 철거 시 내부 아이템 드랍 + `self.chests.pop(...)` 정리.
8. **`DBG-F003` (`Major`)**: `hud.py:296` 문자열 시드 변환을 결정론적 해시(`hashlib.blake2b` / `zlib.crc32`)로 교체.
9. **`DBG-F004` (`Major`)**: `hud.py:_refresh_minimap`의 `Texture` 재사용(`apply()`) 및 이동 시에만 지형 배경 재샘플링.
10. **`DBG-F005` (`Major`)**: 미사용 `numpy` 의존성 정리·`requirements.txt`/`pyproject.toml` 패리티 통일 + 데이터 디렉터리 경로 중앙화(`VOXEL_FRONTIER_HOME` 등).
11. **`SEC-F001` (`Major`)**: `SaveStore.list_slots()`·`load_world()` 심볼릭 링크 거부 및 파일 단위 `resolve()` 경계 검증.
12. **`SEC-F002` (`Major`)**: `SaveStore.load_world()` 손상 JSON 안전 복구 + `_restore_snapshot()`/`ensure_chunk()` ID·수량·범위·유한 좌표 검증.

*(권장 병행 수정 — `Minor`: `IMP-F006` `item.alchemy_bench` 등 i18n 보완, `IMP-F007` 문서 `v0.4.0` 동기화, `DBG-F006` 회귀 테스트 보강, `DBG-F007` 청크 경계 `dirty` 전파 및 `mining_needed` 초기화, `SEC-F003` `load_i18n` 검증)*

---

## 8. Accepted Risks

현재 명시적 오너·기한·재검토 조건과 함께 합의된 `Accepted Risk` 항목은 **없습니다**.
*(참고: `spec.md` §18에 기재된 원격 Linux VM 소프트웨어 OpenGL 속도 및 실기기 GPU/스피커 수동 체감 한계는 환경적 제약으로 `Excluded Scope` 및 잔여 리스크로 기록함)*

---

## 9. Needs Spec Clarification

| Finding ID | 질문 / 모호 지점 | 결정 필요 사항 |
|---|---|---|
| `IMP-F008` | 모닥불 `F` 상호작용 시 쿨타임 없는 즉시 HP `+20` 회복이 의도된 기능인지? | 온기 초당 회복만 유지할지, 쿨타임/최초 1회 회복으로 제한할지 `spec.md` §10에 확정 |
| `IMP-F008` | 사망 시 35% 드랍 대상에 `potion`·`seed`·`structure`를 제외하고 `resource`/`block`/`food`만 포함하는 것이 의도인지? | 드랍 대상 `ItemDef.kind` 집합을 `spec.md` §10에 명시 |
| `IMP-F003` (부속) | 방어 포탑(`arrow_turret`) 피해(`18`)가 적 `defense` 경감 대상인지 고정 피해인지? | `spec.md` §10/§13에 명시 |

---

## 10. Re-audit Checklist

재감사(`audit_report_2.md`) 통과 조건:

- [ ] **Pass 1 재감사:** `IMP-F001`~`IMP-F008` 수정 확인 및 `spec.md`/`designs.md`/`DESIGN_DECISIONS.md`/`BUILD_GUIDE.md`/`audit_roadmap.md` `v0.4.0` 동기화 확인
- [ ] **Pass 2 재감사:**
  - `DBG-F001`~`DBG-F007` 수정 및 신규 회귀 테스트 포함 `PYTHONPATH=src pytest -v` 전량 PASS
  - `ursina`/`panda3d` 설치 환경(또는 CI)에서 `xvfb-run` 오프스크린 스모크 종료 코드 `0` 재확인
  - 휠 빌드(`python3 -m build` 또는 `pip wheel`) 및 `voxel-frontier` 설치형 엔트리포인트 CWD 독립 실행 확인
- [ ] **Pass 3 재감사:**
  - `SEC-F001`~`SEC-F003` 수정 및 심볼릭 링크(디렉터리/파일), 손상 JSON, 변조 스냅샷, `load_i18n` 경로 트래버설 회귀 테스트 전량 PASS
  - `core/`/`world/`/`game/`/`data/`/`audio/`의 `ursina`/`panda3d` 비의존 AST 테스트 유지 확인

---

## 11. Final Decision

- **최종 판정:** **`HOLD`**
- **판정 근거:**
  - `Critical` 1건(`DBG-F001`), `Major` 11건(`IMP-F001`~`IMP-F005`, `DBG-F002`~`DBG-F005`, `SEC-F001`, `SEC-F002`), `Cross-Pass Conflict` 2건(`XPF-F001`, `XPF-F002`)이 미해결 상태입니다.
  - `AI_AUDIT_DOC_STANDARD.md` §9 Phase Gate 규칙에 따라 `Critical` 결함 또는 미해결 `Major`/보안 결함이 존재하는 상태에서는 `PASS`를 부여할 수 없습니다.
- **잔여 리스크:**
  - 본 감사 VM에 `ursina`/`panda3d`가 설치되어 있지 않아 오프스크린 렌더링 스모크 및 GPU/오디오 실동작은 재실행하지 못했습니다. 수정 후 코더 환경 또는 CI에서 오프스크린 스모크 및 휠 빌드를 반드시 재검증해야 합니다.
  - `.gitlab-ci.yml`은 GitLab Runner 기준이며 현재 원격 저장소가 GitHub인 경우 CI 자동 실행이 동작하지 않습니다(GitLab 미러링 또는 GitHub Actions 추가 여부 확인 권장).

---

## 12. Coder Handoff

```text
/home/antigravity/Yupkidangju/voxel_frontier/docs/audit/audit_report_1.md 의 최신 감사 결과를 읽어줘.
각 Finding(IMP-F001~IMP-F008, DBG-F001~DBG-F007, SEC-F001~SEC-F003, XPF-F001~XPF-F002)을 관련 프로젝트 문서(spec.md, designs.md 등) 및 실제 코드와 대조한 뒤, Critical/Major 항목을 우선으로 필요한 수정을 진행해 줘.
계약이나 명세가 보완되어야 하는 항목(IMP-F007, IMP-F008 등)은 문서를 먼저 갱신하고, 수정이 끝난 뒤 모든 기존 테스트와 신규 회귀 테스트(PYTHONPATH=src pytest -v), 오프스크린 스모크, 패키징 검증을 재실행해 IMPLEMENTATION_SUMMARY.md 에 결과를 기록해 줘.
```
