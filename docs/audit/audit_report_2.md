# D3D Audit Report — Voxel Frontier (`v0.4.0`, Turn 2 Re-audit)

- **감사 기준 문서:** `GHack/AI_AUDIT_DOC_STANDARD.md` (§16 Re-audit Rules 포함), `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_CODING_STANDARD.md`, `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `887a4bf`, branch `main`)
- **이전 감사 리포트:** `docs/audit/audit_report_1.md` (commit `4879372`, Turn 1 판정: `HOLD`)
- **감사 일시:** `2026-12-21`
- **감사 차수:** Turn `2` (`docs/audit/audit_report_2.md`, `Re-audit #1`)
- **최종 판정:** **`PASS`** (기존 `Critical` 1건 / `Major` 11건 / `Minor` 6건 / `Cross-Pass Conflict` 2건 **전량 `Verified`**, 신규 발견 경미 잔여 항목 `Minor` 2건은 Known Issues / 후속 폴리시로 이관)

> **재감사 요약:**
> 커밋 `887a4bf`(`27 files changed, 1308 insertions(+), 377 deletions(-)`)를 대상으로 3개 Pass 전체 재감사 및 신규 경계 프로브를 수행했습니다.
> - Turn 1에서 지적한 **`Critical` 1건(`DBG-F001`), `Major` 11건, `Minor` 6건, `Cross-Pass Conflict` 2건이 모두 코드·문서·회귀 테스트로 해소**되었음을 확인했습니다.
> - 헤드리스 테스트 `PYTHONPATH=src pytest -v`는 신규 감사 회귀 테스트 16건을 포함해 **`51 passed in 76.10s`**(종료 코드 `0`)로 전량 통과했습니다.
> - 재감사 심층 프로브 중 새롭게 발견된 **`Minor` 2건**(`IMP-F009`: 빈 장비 슬롯 클릭 시 `toast.inv_full` 오표시, `SEC-F004`: 변조 세이브의 `active_hotbar`/`build_rotation`·비-dict `deltas` 버킷 잔여 타입 예외 및 `catalog.py:565` `__import__("re")` 정리)은 게이트 차단 사유에 해당하지 않으므로 `Known Issues` / 후속 폴리시 항목으로 명시 기록하고 최종 판정을 **`PASS`**로 확정합니다.

---

## 1. Audit Scope

### 1.1 재감사 대상 및 변경 범위 (`4879372..887a4bf`)
- **프로젝트 경로:** `/home/antigravity/Yupkidangju/voxel_frontier`
- **프로젝트 유형:** Python 데스크톱 2.5D/3D 복셀 액션 RPG 게임 (`Game` + `Desktop`)
- **변경 파일 (27개):**
  - **문서 (8개):** `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`, `IMPLEMENTATION_SUMMARY.md`, `CHANGELOG.md`, `README.md`
  - **설정/CI (4개):** `pyproject.toml`, `requirements.txt`, `requirements-dev.txt`(신규), `.gitlab-ci.yml`
  - **소스 (14개):** `app.py`, `core/config.py`(신규), `core/math_utils.py`, `core/types.py`, `data/catalog.py`, `data/i18n/ko.json`, `game/entities.py`, `game/inventory.py`, `game/save_store.py`, `game/simulation.py`, `render/hud.py`, `world/chunk.py`, `world/mesher.py`, `world/physics.py`
  - **테스트 (1개 신규):** `tests/test_audit_regressions.py` (16개 회귀 테스트)

### 1.2 재감사 중 실행한 명령 및 검증 결과
| 실행 명령 | 결과 | 확인 내용 |
|---|---|---|
| `git pull --ff-only origin main` & `git diff 4879372..887a4bf` | **완료** (`887a4bf`) | 27개 변경 파일 전수 라인 검토 |
| `PYTHONPATH=src pytest -v` | **PASS** (`51 passed in 76.10s`) | 기존 35개 + Turn 1 감사 회귀 16개 전량 통과, 코어 엔진 비의존 AST 검사 통과 |
| `python3 -m compileall -q src tests` | **PASS** (exit `0`) | 전 소스/테스트 구문 컴파일 확인 |
| `ruby -ryaml -e 'd=YAML.load_file(".gitlab-ci.yml"); p d.keys'` | **PASS** | `.gitlab-ci.yml` 구문 및 4단계 잡 확인 |
| Turn 2 정적 교차참조 스캔 (i18n / toast / 동적실행 / 네트워크 / `hash()`) | **완료** | 누락 카탈로그 i18n `0`건, 누락 리터럴 `tr()` `0`건, 비-`tr()` 토스트 `0`건, 내장 `hash()` `0`건 (`catalog.py:565` `__import__("re")` 1건 식별 → `SEC-F004`) |
| Turn 2 보안·경계 심층 프로브 4건 (임시 디렉터리, 읽기 전용) | **완료** | `.tmp` 심볼릭 링크 쓰기 차단 및 원본 보호 확인(`ok=False`, `intact=True`); 빈 장비 슬롯 `unequip` 반환값 및 변조 세이브 잔여 2개 필드 예외 확인(`IMP-F009`, `SEC-F004`) |

---

## 2. Excluded Scope

| 제외 대상 | 제외 사유 | 비고 |
|---|---|---|
| `.git/`, `.pytest_cache/` | VCS 메타데이터 및 테스트 런타임 캐시 | 감사 대상 제품 코드 아님 |
| `xvfb-run` 오프스크린 스모크 직접 재실행 | 본 감사 VM에 `ursina`/`panda3d` 미설치 | 코더 환경 실행 증거(`IMPLEMENTATION_SUMMARY.md` §4.2, 종료 코드 `0`, `/tmp/vf_audit_fix.png` 확인 기록)와 `app.py`/`hud.py` 정적 코드 대조로 검증 |
| `pip wheel` / `python3 -m build` 직접 재실행 | 본 감사 VM에 `build`/`setuptools` 미설치 | 코더 환경 빌드 증거(`IMPLEMENTATION_SUMMARY.md` §4.3, `voxel_frontier-0.4.0-py3-none-any.whl`, `39`파일, `METADATA`에서 `numpy` 제거 확인)와 `pyproject.toml`/`requirements*.txt` 정적 대조로 검증 |
| 실기기 GPU / OpenAL 스피커 / 수동 마우스 플레이 | 원격 Linux VM 환경 한계 (`spec.md` §18) | 사용자 로컬 데스크톱 최종 체감 검증 영역 |

---

## 3. Pass 1: Implementation Compliance Findings (`Re-audit #1` + 신규)

### 3.1 Turn 1 Finding 재감사 결과

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `IMP-F001` (`Re-audit #1`) | **`Verified`** | `game/simulation.py`, `game/inventory.py`, `render/hud.py`, `app.py`, `tests/test_audit_regressions.py` | `effective_tool()` 추가 및 채굴 폴백 연결(`simulation.py:344-356,789`), `InventoryState.unequip()`(`inventory.py:142-155`), 장비 슬롯 3칸 클릭 해제 버튼(`hud.py:365-374`). `test_imp_f001_equipped_tool_used_for_mining_and_unequip` PASS | 빈 슬롯 클릭 시 토스트 오표시는 신규 `Minor`(`IMP-F009`)로 분리 |
| `IMP-F002` (`Re-audit #1`) | **`Verified`** | `render/hud.py`, `tests/test_audit_regressions.py` | `show_storage`에 상자 18칸(좌) + 백팩 27칸(우상) + 핫바 9칸(우하) 및 `on_inv_click("backpack", i)`/`on_inv_click("hotbar", i)` 연결(`hud.py:503-540`). `test_imp_f002_storage_ui_renders_backpack_and_domain_transfer` PASS | 없음 |
| `IMP-F003` (`Re-audit #1`) | **`Verified`** | `game/simulation.py`, `game/entities.py`, `spec.md`, `DESIGN_DECISIONS.md`, `tests/test_audit_regressions.py` | `vital_surge`에 `p.buff_speed_mult = max(p.buff_speed_mult, sdef.buff_mult)` 추가(`simulation.py:1043`); 플레이어 원거리 투사체에 `raw_damage`/`apply_defense=True` 도입 후 명중 시 `ENEMIES[mob.enemy_id].defense` 경감 적용(`simulation.py:992-1009,1290-1300`); 포탑 고정 피해 `18` 명문화. `test_imp_f003_...` PASS | 없음 |
| `IMP-F004` (`Re-audit #1`) | **`Verified`** | `game/simulation.py`, `spec.md`, `tests/test_audit_regressions.py` | `__init__`에서 `init_added` 보존 후 스냅샷 복원 뒤 `self._populate_chunk_landmarks(init_added + added, [])` 실행(`simulation.py:105,139`). 시드 `1,2,3` 초기 생성 및 세이브 복원 중복 방지 `test_imp_f004_...` PASS | 없음 |
| `IMP-F005` (`Re-audit #1`) | **`Verified`** | `game/simulation.py`, `spec.md`, `tests/test_audit_regressions.py` | 보관함 철거 시 `self.chests.pop(st.struct_id, [])` 전 내용물 드랍 및 `active_chest_id` 초기화; 활성 모닥불 철거 시 다른 활성 모닥불 또는 스폰으로 `respawn_anchor` 복구(`simulation.py:910-927`). `test_imp_f005_...` PASS | 없음 |
| `IMP-F006` (`Re-audit #1`) | **`Verified`** | `data/i18n/ko.json`, `game/simulation.py`, `app.py`, `render/hud.py`, `tests/test_audit_regressions.py` | `item.alchemy_bench` 및 15개 누락 UI/토스트 키 `ko.json` 외부화; 스킬 라벨 5자 표기(`hud.py:215,652`). 정적 스캔 누락 `0`건, `test_imp_f006_i18n_covers_all_catalog_keys` PASS | 없음 |
| `IMP-F007` (`Re-audit #1`) | **`Verified`** | `spec.md`, `designs.md`, `DESIGN_DECISIONS.md`, `BUILD_GUIDE.md`, `audit_roadmap.md`, `CHANGELOG.md`, `README.md`, `app.py` | 전 문서 `v0.4.0` 동기화, `WAYPOINT` 흐름도/Enum 반영, `interact_nearest()`/`origin,target`/`schema_version: 3`/함정 반경(`0.95`/`1.25`) 일치, `door_toggle` `ui_click` SFX 연결(`app.py:513`), `BUILD_GUIDE.md` 작성자 경로 제거 및 `ADR-009` 기록 | 없음 |
| `IMP-F008` (`Re-audit #1`) | **`Verified`** | `game/simulation.py`, `spec.md`, `DESIGN_DECISIONS.md`, `tests/test_audit_regressions.py` | 모닥불 `F` 즉시 `+20 HP` 회복 최초 활성화 1회 한정(`first_activation = not best.activated`), 사망 드랍 대상 `kind`(`resource`/`block`/`food`, `qty>=2`) 및 포탑 고정 피해 `18` `spec.md`·`ADR-009` 명문화. `test_imp_f008_...` PASS | 없음 |

### 3.2 Turn 2 신규 Finding (Pass 1)

#### [IMP-F009] 빈 장비 슬롯 클릭 시 `toast.inv_full`("인벤토리가 가득 찼습니다.") 오표시

- **Pass:** Implementation
- **Pattern:** `IMP-001` (UI Feedback Edge Case)
- **Area:** 인벤토리 장비 해제 UI (`src/voxel_frontier/app.py`, `src/voxel_frontier/render/hud.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix` *(Known Issue — 게이트 비차단)*
- **Summary:** 인벤토리 화면에서 아이템이 장착되지 않은 빈 장비 슬롯(`무기+0: 기본` 등)을 클릭하면 `InventoryState.unequip()`이 `False`를 반환하고, `app.py:handle_unequip()`이 이를 인벤토리 가득 참으로 간주해 `"인벤토리가 가득 찼습니다."` 토스트를 표시합니다.
- **Evidence:**
  - `src/voxel_frontier/render/hud.py:365-374`: `st is None`일 때도 `on_click=lambda k=ek: self.on_unequip and self.on_unequip(k)` 연결.
  - `src/voxel_frontier/game/inventory.py:146-148`: `if item is None: return False`.
  - `src/voxel_frontier/app.py:223-230`: `if self.sim.inventory.unequip(slot_key): ... else: self.hud.show_toast(tr("toast.inv_full"))`.
- **Expected:** 빈 장비 슬롯을 클릭한 경우에는 토스트 없이 무반응(no-op)이어야 하며, 실제 장착 아이템이 존재하나 백팩/핫바에 빈 칸이 없을 때만 `toast.inv_full`을 표시해야 합니다.
- **Actual:** 빈 장비 슬롯 클릭 시마다 `toast.inv_full` 경고 토스트가 출력됩니다.
- **Impact:** 경미한 UI 안내 오표시(기능 오작동이나 데이터 손실 없음).
- **Suggested Fix:** `app.py:handle_unequip` 초입에 `if self.sim.inventory.equipment.get(slot_key) is None: return` 가드를 추가하세요.
- **Re-audit Method:** 빈 장비 슬롯 클릭 시 `toast.inv_full` 미호출 및 백팩+핫바 가득 찬 상태에서 장착 아이템 해제 시에만 `toast.inv_full` 호출 확인.
- **Owner:** Coder
- **Notes:** Phase 5 또는 차기 패치에 함께 반영 권장.

---

## 4. Pass 2: Debug / Engineering Quality Findings (`Re-audit #1`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `DBG-F001` (`Re-audit #1`) | **`Verified`** | `core/math_utils.py`, `app.py`, `tests/test_audit_regressions.py` | `compute_ortho_ray_origin()` 순수 함수로 분리해 `mouse_x * fov`만 곱하도록 교정(`math_utils.py:38-57`, `app.py:343-350`). 16:9 및 4:3 경계값 `test_dbg_f001_ortho_ray_origin_no_double_aspect` PASS | 실기기 마우스 클릭 체감은 로컬 데스크톱 최종 확인 |
| `DBG-F002` (`Re-audit #1`) | **`Verified`** | `world/physics.py`, `app.py`, `tests/test_audit_regressions.py` | `raycast_voxel`에 `extra_targets` 및 `include_water` 추가(`physics.py:113-164`), `app.py:354-366`에서 `structures \| crops`와 `rowboat`/`fishing_rod` 시 수면 피킹 전달. `test_dbg_f002_...` PASS | 없음 |
| `DBG-F003` (`Re-audit #1`) | **`Verified`** | `core/math_utils.py`, `render/hud.py`, `tests/test_audit_regressions.py` | `deterministic_seed()` (`hashlib.blake2b`) 구현 및 `hud.py:301` 적용. `PYTHONHASHSEED=1` vs `2` 서브프로세스 교차 검증 `test_dbg_f003_...` PASS, 정적 스캔 내장 `hash()` `0`건 | 없음 |
| `DBG-F004` (`Re-audit #1`) | **`Verified`** | `render/hud.py`, `tests/test_audit_regressions.py` | `_minimap_cache_key = (cx, cz, seed)` 기반 지형 베이스 이미지 캐싱 + `self._minimap_tex._cached_image = img; self._minimap_tex.apply()` 인플레이스 갱신(`hud.py:676-730`). `test_dbg_f004_...` PASS 및 코더 오프스크린 스모크 통과 | 없음 |
| `DBG-F005` (`Re-audit #1`) | **`Verified`** | `core/config.py`, `app.py`, `pyproject.toml`, `requirements.txt`, `requirements-dev.txt`, `.gitlab-ci.yml`, `tests/test_audit_regressions.py` | `numpy` 완전 제거, `requirements.txt`(런타임) / `requirements-dev.txt`(`pytest`) 분리, `.gitlab-ci.yml` `test_headless` 반영, `core/config.py:resolve_runtime_root()` 중앙화(`VOXEL_FRONTIER_HOME` → 개발 루트 → OS 사용자 데이터 경로). `test_dbg_f005_...` PASS | 없음 |
| `DBG-F006` (`Re-audit #1`) | **`Verified`** | `tests/test_audit_regressions.py` | 16개 명시적 실패모드 회귀 테스트 추가, 전체 `51 passed in 76.10s` PASS | 없음 |
| `DBG-F007` (`Re-audit #1`) | **`Verified`** | `world/chunk.py`, `world/mesher.py`, `game/simulation.py`, `tests/test_audit_regressions.py` | `ensure_chunk` 인접 4청크 `dirty = True`(`chunk.py:83-86`), `mesher.py:126-141` 물 측면 메시 생성, 마우스 해제 시 `p.mining_needed = 0.0` 초기화(`simulation.py:795`). `test_dbg_f007_...` PASS | 없음 |

- **Pass 2 신규 Finding:** 없음 (`0`건).

---

## 5. Pass 3: Security Findings (`Re-audit #1` + 신규)

### 5.1 Turn 1 Finding 재감사 결과

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `SEC-F001` (`Re-audit #1`) | **`Verified`** | `game/save_store.py`, `tests/test_audit_regressions.py` | `_slot_dir()`, `_safe_slot_file()`, `_atomic_write_json()`, `list_slots()`, `create_world()`, `save_world()`, `load_world()`, `delete_world()` 전 경로에서 디렉터리·파일·`.tmp` 심볼릭 링크 거부 및 `is_relative_to(self.root)` 경계 검사 적용. `test_sec_f001_...` PASS + 감사 프로브 3c(`.tmp` 심볼릭 링크 쓰기 차단 및 외부 파일 보존) PASS | 없음 |
| `SEC-F002` (`Re-audit #1`) | **`Verified`** | `game/save_store.py`, `game/simulation.py`, `game/inventory.py`, `game/entities.py`, `core/types.py`, `world/chunk.py`, `app.py`, `tests/test_audit_regressions.py` | `load_world()` 손상 JSON 포착 후 `None` 반환 + `app.py:143` `toast.load_failed` 안내; `gear_upgrades` `[0, 5]` 클램프, 미등록 `item_id`/`structure_type`/`BlockId`/`vehicle.kind`/`defeated_bosses` 제거, `NaN`/`Inf` 좌표·스탯·성장치 정규화. `test_sec_f002_...` PASS | 잔여 2개 변조 필드 예외 처리는 신규 `Minor`(`SEC-F004`)로 분리 |
| `SEC-F003` (`Re-audit #1`) | **`Verified`** | `data/catalog.py`, `tests/test_audit_regressions.py` | `load_i18n(lang)`에서 `^[a-zA-Z0-9_-]{2,16}$` 정규식·심볼릭 링크 거부·`is_relative_to(i18n_root)` 검증 적용(`catalog.py:565-580`). `test_sec_f003_...` PASS | `catalog.py:565` `__import__("re")` 위생 정리는 `SEC-F004` Notes에 기록 |

### 5.2 Turn 2 신규 Finding (Pass 3)

#### [SEC-F004] 변조 세이브 잔여 필드 2건(`active_hotbar`/`build_rotation`, 비-dict `deltas` 버킷) 타입 예외 미포착 및 `catalog.py` `__import__("re")` 위생 개선

- **Pass:** Security
- **Pattern:** `SEC-004` (Deserialization Hardening Residual)
- **Area:** 스냅샷 역직렬화 및 정적 스캐너 위생 (`game/simulation.py`, `world/chunk.py`, `data/catalog.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix` *(Known Issue — 게이트 비차단)*
- **Summary:** Turn 1 `SEC-F002`의 핵심 방어는 완료되었으나, 심층 프로브에서 수동 변조된 로컬 세이브의 두 가지 잔여 엣지 케이스가 예외를 발생시키며 `catalog.py:565`에 불필요한 `__import__("re")` 표현이 사용되었습니다.
- **Evidence:**
  - `src/voxel_frontier/game/simulation.py:204-205`: `active_hotbar=int(pd.get("active_hotbar", 0)) % HOTBAR_SIZE`, `build_rotation=int(pd.get("build_rotation", 0)) % 4` — 직전 `level`/`xp`/`base_attack`/`base_defense`와 달리 `try/except (TypeError, ValueError)` 미적용. 프로브 3a 실증: `"active_hotbar": "not_int"` 시 `ValueError` 발생.
  - `src/voxel_frontier/world/chunk.py:52-54`: `self.deltas = {k: dict(v) for k, v in (deltas or {}).items()}` — `ensure_chunk`에는 `isinstance(raw_bucket, dict)` 검사가 있으나 `__init__`에서 먼저 `dict(v)`를 호출해 비-dict 값(`{"0,0": "not_dict"}` 등) 입력 시 `ValueError`/`TypeError` 발생(프로브 3b 실증).
  - `src/voxel_frontier/data/catalog.py:565`: `_LANG_RE = __import__("re").compile(...)` — 일반 정적 보안 스캐너에서 동적 임포트 경고를 유발할 수 있음.
- **Expected:** 변조된 `active_hotbar`/`build_rotation`/비-dict `deltas` 버킷도 기본값 폴백·무시로 안전 처리되어야 하며, `re`는 파일 상단 표준 `import re`로 불러와야 합니다.
- **Actual:** 위 두 필드가 비정상 타입으로 수동 변조된 경우 `SimulationEngine(meta, snap)` 생성 중 예외가 발생합니다.
- **Impact:** 로컬 싱글플레이 세이브를 사용자가 직접 비정상 타입으로 편집한 경우에 한해 발생(권한 상승·경로 탈출·원격 공격 벡터 없음 → `Minor`).
- **Suggested Fix:**
  1. `simulation.py:204-205`에 `try/except (TypeError, ValueError)` 폴백(`0`) 추가.
  2. `world/chunk.py:52-54`를 `{str(k): dict(v) for k, v in (deltas or {}).items() if isinstance(v, dict)}`로 변경.
  3. `data/catalog.py` 상단에 `import re` 추가 후 `_LANG_RE = re.compile(...)`로 교체.
- **Re-audit Method:** 프로브 3a/3b 시나리오를 `test_sec_f002_corrupt_json_and_tampered_snapshot_sanitized`에 추가해 PASS 확인, 정적 스캔 `__import__` 0건 확인.
- **Owner:** Coder
- **Notes:** None.

---

## 6. Cross-Pass Conflicts (`Re-audit #1`)

| Original ID | Re-audit Status | Related Findings | Resolution Evidence |
|---|---|---|---|
| `XPF-F001` (`Re-audit #1`) | **`Verified` (Resolved)** | `IMP-F001`, `IMP-F002`, `DBG-F001`, `DBG-F002`, `DBG-F006` | 직교 레이 `aspect_ratio` 이중 곱셈 제거, 구조물/작물/수면 피킹, `equipment["tool"]` 채굴 폴백 및 해제 버튼, 보관함 백팩 27칸 연동, 회귀 테스트 16건 추가(`51 passed`)로 헤드리스/실플레이 통합 불일치 해소 |
| `XPF-F002` (`Re-audit #1`) | **`Verified` (Resolved)** | `IMP-F007`, `SEC-F001`, `SEC-F002` | 전 저장/로드/삭제 경로 심볼릭 링크 차단 및 손상 JSON/변조 스냅샷 검증과 회귀 테스트 통과로 보안 게이트 불일치 해소 |

- **Turn 2 신규 Cross-Pass Conflict:** 없음 (`0`건).

---

## 7. Required Fixes Before PASS

- **없음 (`0`건).** (`Critical` 0건, `Major` 0건, `Cross-Pass Conflict` 0건)
- 잔여 `Minor` 2건(`IMP-F009`, `SEC-F004`)은 `AI_AUDIT_DOC_STANDARD.md` §9에 따라 **Known Issues / Phase 5 후속 폴리시**로 이관합니다.

---

## 8. Accepted Risks

- 별도 합의된 `Accepted Risk`는 없습니다.
- `spec.md` §18 및 `IMPLEMENTATION_SUMMARY.md` §5에 명시된 원격 Linux VM 소프트웨어 OpenGL 한계와 실기기 GPU/스피커/수동 마우스 조작 체감 검증은 환경적 제약(`Excluded Scope`)으로 유지되며, 로컬 데스크톱 실행 시 최종 확인이 필요합니다.

---

## 9. Needs Spec Clarification

- **없음 (`0`건).** Turn 1의 `IMP-F008`(모닥불 즉시 회복, 사망 드랍 대상 `kind`) 및 `IMP-F003` 부속(방어 포탑 고정 피해 `18`)은 `spec.md` 및 `DESIGN_DECISIONS.md` (`ADR-009`)에 명확히 확정·반영되었습니다.

---

## 10. Re-audit Checklist

- [x] **Pass 1 재감사:** `IMP-F001`~`IMP-F008` 전량 `Verified`, 문서 `v0.4.0` 동기화 확인
- [x] **Pass 2 재감사:** `DBG-F001`~`DBG-F007` 전량 `Verified`, `PYTHONPATH=src pytest -v` **`51 passed in 76.10s`**, `compileall`·YAML 파싱 PASS, 코더 오프스크린 스모크·휠 빌드 증거 확인
- [x] **Pass 3 재감사:** `SEC-F001`~`SEC-F003` 전량 `Verified`, 디렉터리·파일·`.tmp` 심볼릭 링크 차단 및 손상 JSON/스냅샷 검증 확인, 코어 `ursina`/`panda3d` 비의존 AST 테스트 PASS
- [x] **Cross-Pass 충돌 해소:** `XPF-F001`, `XPF-F002` 모두 해소
- [ ] *(선택/Phase 5 후속)* `Minor` Known Issues 2건(`IMP-F009`, `SEC-F004`) 정리 및 로컬 데스크톱 실플레이 수동 확인, GitHub Actions CI 또는 GitLab 미러링 결정

---

## 11. Final Decision

- **최종 판정:** **`PASS`**
- **판정 근거:**
  - Turn 1의 모든 차단 결함(`Critical` 1건, `Major` 11건, `Cross-Pass Conflict` 2건)과 `Minor` 6건이 전부 수정되었으며, 코드·문서·51개 자동화 테스트(`tests/test_audit_regressions.py` 포함) 및 독립 보안 프로브로 해소 근거가 확인되었습니다.
  - `AI_AUDIT_DOC_STANDARD.md` §9 Phase Gate 기준(`Critical == 0`, `Major == 0`, 보안 하드 바운더리 명확, 잔여 `Minor`는 Known Issues로 명시 이관)을 모두 충족합니다.
- **잔여 리스크 및 권장 후속 작업:**
  1. **Known Issues (`Minor` 2건):** `IMP-F009`(빈 장비 슬롯 클릭 시 `toast.inv_full` 방지) 및 `SEC-F004`(`active_hotbar`/`build_rotation`·비-dict `deltas` 버킷 방어, `catalog.py` 표준 `import re`).
  2. **실기기 데스크톱 수동 검증:** 물리 GPU·스피커 환경에서 화면 좌우 끝 마우스 에임 피킹(`DBG-F001` 수정 체감), 구조물/작물 채굴, 깊은 강물 나룻배 배치, 보관함 백팩 27칸 이동, 보스전 밸런스를 최종 확인하세요.
  3. **CI 호스팅 정합:** 현재 저장소는 GitHub(`origin`)이며 CI 파일은 `.gitlab-ci.yml`만 존재하므로, GitHub Actions 워크플로 추가 또는 GitLab 미러링 여부를 결정하세요.

---

## 12. Coder Handoff

```text
먼저 원격 저장소(origin/main)를 `git pull --ff-only origin main` 으로 동기화한 뒤, Turn 2 재감사 리포트 `docs/audit/audit_report_2.md` 를 확인해 줘.
Turn 1 감사 항목 전량 검증 완료로 최종 판정은 PASS 이며, 릴리스 전 선택적 폴리시(또는 Phase 5 첫 작업)로 기록된 Minor Known Issues 2건만 가볍게 정리해 주면 완벽해:
1. IMP-F009: `src/voxel_frontier/app.py:handle_unequip`에서 빈 장비 슬롯 클릭 시 `toast.inv_full` 대신 무반응 처리.
2. SEC-F004: `src/voxel_frontier/game/simulation.py:204-205`(`active_hotbar`/`build_rotation` `try/except`), `src/voxel_frontier/world/chunk.py:52-54`(비-dict `deltas` 버킷 필터링), `src/voxel_frontier/data/catalog.py:565`의 `__import__("re")` → 상단 `import re` 정리 + 회귀 테스트 보강.
수정 후 `PYTHONPATH=src pytest -v` 통과 확인 및 `audit_roadmap.md`에 Turn 2 PASS 기록 후 커밋·푸시해 줘.
```
