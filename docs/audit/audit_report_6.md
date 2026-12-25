# D3D Audit Report — Voxel Frontier (`v0.5.0+` / `[Unreleased]`, Turn 6 Re-audit)

- **감사 기준 문서:** `GHack/AI_AUDIT_DOC_STANDARD.md` (§3, §6–§12, §16 Re-audit Rules), `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_CODING_STANDARD.md`, `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `475f84e`, branch `main`, 범위 `6afa1fa..475f84e`)
- **이전 감사 리포트:** `docs/audit/audit_report_5.md` (commit `6afa1fa`, Turn 5 판정: `HOLD` — `DBG-F015`, `DBG-F016`, `DBG-F017`, `DBG-F018`, `IMP-F014`)
- **감사 일시:** `2026-12-25`
- **감사 차수:** Turn `6` (`docs/audit/audit_report_6.md`, Turn 5 `Re-audit #1`)
- **최종 판정:** **`PASS`** *(Turn 5 지적 사항 **5/5 전량 `Verified`**, Turn 5 `Info` 권장 사항 4건 모두 반영 완료, 신규 `Critical`/`Major`/`Minor`/`Cross-Pass Conflict` **전부 `0`건**, GitHub Actions Run `51787438900` **`580 passed, 0 warnings`** + Linux 오프스크린 스모크 + Windows `VoxelFrontier.exe --self-check` 전량 통과)*

> **재감사 요약:**
> - **Turn 5 재감사 (`Re-audit #1`) — 5/5 전량 `Verified`:**
>   - `DBG-F015` (`Major`): `WorldMap` 로드 전용 조회 헬퍼 4종(`is_chunk_loaded_at`, `is_solid_if_loaded`, `is_water_if_loaded`, `get_water_surface_y_if_loaded`) 도입 및 `transport.py`, `bosses.py`, `entity_renderer.py`, `vfx.py` 언로드 청크 스래싱 완전 차단.
>   - `DBG-F016` (`Major`): `bosses.py:_find_clear_boss_spawn()`으로 보스 실제 AABB(`half_w`, `height`) 기준 `collides_aabb()` 검증 및 충돌 자유 위치 탐색 적용(기본 시드 `4242` 3대 보스 + 밀집 수관 테스트 통과).
>   - `DBG-F017` (`Minor`): `entity_renderer.py`에서 `bob_offset`/`-bobber_dip`/`+hover_offset` 중복 가감 제거(시뮬레이션 위치 단일 기준 통일).
>   - `DBG-F018` (`Minor`): `entity_renderer.py:708`에서 `EventKind.HIT` `"knock_dir"` 우선 조회(레거시 `"knockback_dir"` 폴백)로 방향성 피격 스파크 연결.
>   - `IMP-F014` (`Minor`): `spec.md`, `designs.md`, `LESSONS_LEARNED.md`, `IMPLEMENTATION_SUMMARY.md`, `CHANGELOG.md`, `audit_roadmap.md`, `README.md`, `SECURITY.md` 전 문서 동기화(`42` `.py` 모듈, `22,540` LOC, `37` 테스트 모듈, `580` 테스트, `430` i18n 키, `nearest_reclaimable_vehicle` 시그니처 정확 일치).
> - **Turn 5 `Info` 권장 폴리시 4건 모두 반영 확인:** `shaders.py` GLSL 130 `pow(max(..., 1e-5), exp)` 방어, `test_gfx_phys_tier1.py:2143` Pillow 14 `get_flattened_data()` 전환(**경고 `16 → 0`건**), `SECURITY.md:68-69` `NamedTemporaryFile(..., delete=False)` (`O_CREAT | O_EXCL`) 정밀 표기, `.gitlab-ci.yml:74-75` 버전 정규식 점(`.`) 이스케이프.
> - **최종 게이트 판정:** 전 3개 Pass(구현 정합성·공학 품질·보안)에 걸쳐 미해결 `Critical`/`Major`/`Minor` 결함 **`0`건**으로 **`PASS`**를 확정합니다.

---

## 1. Audit Scope

### 1.1 재감사 대상 및 변경 범위 (`6afa1fa..475f84e`)
- **프로젝트 경로:** `/home/antigravity/Yupkidangju/voxel_frontier`
- **프로젝트 유형:** Python 데스크톱 2.5D/3D 복셀 액션 RPG 게임 (`Game` + `Desktop` + Windows PyInstaller/GitHub Actions 릴리스)
- **대상 커밋 (2건, `18 files changed, +520 / -94` — 추가 미감사 대형 기능 병합 없음):**
  - `9a311c8`: `fix: resolve Turn 5 audit findings (DBG-F015~F018, IMP-F014)`
  - `475f84e`: `docs: record GitHub Actions run 51787438900 verification for Turn 5 fixes [skip ci]`
- **변경 파일 전수 열람 (18개):**
  - **소스 (6개):** `src/voxel_frontier/world/chunk.py`, `src/voxel_frontier/game/bosses.py`, `src/voxel_frontier/game/transport.py`, `src/voxel_frontier/render/entity_renderer.py`, `src/voxel_frontier/render/shaders.py`, `src/voxel_frontier/render/vfx.py`
  - **테스트 (3개):** `tests/test_turn5_audit_regressions.py`(신규, 8개 테스트), `tests/e2e/test_gfx_phys_tier1.py`, `tests/test_g4_entities_and_vfx.py`
  - **CI (1개):** `.gitlab-ci.yml`
  - **문서 (8개):** `spec.md`, `designs.md`, `CHANGELOG.md`, `IMPLEMENTATION_SUMMARY.md`, `LESSONS_LEARNED.md`, `README.md`, `SECURITY.md`, `audit_roadmap.md`

### 1.2 재감사 중 실행한 명령 및 검증 결과
| 실행 명령 | 결과 | 확인 내용 |
|---|---|---|
| `git pull --ff-only origin main` & `git diff 6afa1fa..475f84e` | **완료** (`475f84e`) | 18개 변경 파일(`+520/-94`) 전수 라인 검토 |
| `PIL_DIR=... PYTHONPATH="src:${PIL_DIR}" pytest -q --tb=short` | **578 passed, 0 warnings** *(2 failed: 감사 VM `panda3d` 미설치 전용 `--self-check` 서브프로세스 2건)* | 신규 `test_turn5_audit_regressions.py` 8건 포함 `panda3d` 비의존 578개 전량 통과, 경고 `0`건 |
| `gh run view 51787438900 --log` (`9a311c8` CI 실증) | **PASS** (`completed/success`) | `Headless Tests (Linux)`: **`580 passed in 193.16s` (`0 warnings`)**; `Offscreen Smoke (Linux)`: `ci_smoke.png` 생성 성공; `Build Windows Desktop App`: `VoxelFrontier.exe --self-check` 성공(`self-check OK: i18n=430 wavs=29 atlas=24729 bytes frozen=True`, `110 bytes log`), Node 20 경고 `0`건 |
| `python3 -m compileall -q src tests packaging` & `ruby -ryaml` | **PASS** (exit `0`) | 전 소스·테스트·패키징 구문 및 2개 CI YAML 정상 |
| AST 보안·엔진 격리 스캔 & 디스크 정량 대조 | **PASS** | 43개 파일 `AST_SEC_VIOLATIONS=0`, `AST_ISO_VIOLATIONS=0`; `SRC_MODULES=42`, `SRC_LOC=22540`, `TEST_MODULES=37` (`spec.md`·`IMPLEMENTATION_SUMMARY.md` 100% 일치) |

---

## 2. Excluded Scope

| 제외 대상 | 제외 사유 | 비고 |
|---|---|---|
| `.git/`, `.pytest_cache/` | VCS 메타데이터 및 테스트 런타임 캐시 | 감사 대상 제품 코드 아님 |
| 감사 VM 로컬 `panda3d`/`ursina` 실행(`--self-check` 서브프로세스 2건 및 `xvfb-run` 오프스크린 스모크) | 본 감사 VM에 `ursina`/`panda3d` 미설치 | 동일 코드 커밋 `9a311c8`의 GitHub Actions Run `51787438900` (`580 passed, 0 warnings`, `ci_smoke.png`, `Windows exe self-check OK`) 실증 로그로 대체 검증 |
| 실기기 Windows 물리 GPU(Intel/AMD/NVIDIA GLSL 1.30 드라이버) · OpenAL 오디오 · 수동 GUI 플레이 | 원격 Linux VM 및 CI 러너 환경 한계 | `§8 Accepted Risks`로 관리 |

---

## 3. Pass 1: Implementation Compliance Findings (`Re-audit #1`)

### 3.1 Turn 5 Finding 재감사 결과

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `IMP-F014` (`Re-audit #1`) | **`Verified`** | `spec.md`, `designs.md`, `LESSONS_LEARNED.md`, `IMPLEMENTATION_SUMMARY.md`, `CHANGELOG.md`, `audit_roadmap.md`, `README.md`, `SECURITY.md`, `tests/test_turn5_audit_regressions.py` | `spec.md:20,34` (`430`키), `L126` (`audit_report_5.md`), `L131` (`22,540 LOC`), `L167` (`1,403 LOC`, `헬퍼 14종`), `L182,208` (`37`모듈 `580`항목 + `test_turn5_audit_regressions.py`), `L332,339` (`nearest_reclaimable_vehicle` 및 4종 `WorldMap.*_if_loaded` 시그니처), `designs.md:46` (`1,403 LOC`), `LESSONS_LEARNED.md:19` (`1,403 LOC`) 모두 디스크 실측(`42`모듈 `22,540 LOC`, `37`테스트 모듈 `580`항목)과 정확 일치; `test_imp_f014_shaders_pow_guard_and_doc_parity` PASS | 없음 |

- **Pass 1 신규 Finding:** 없음 (`0`건).

---

## 4. Pass 2: Debug / Engineering Quality Findings (`Re-audit #1`)

### 4.1 Turn 5 Finding 재감사 결과

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `DBG-F015` (`Re-audit #1`) | **`Verified`** | `world/chunk.py`, `game/transport.py`, `game/bosses.py`, `render/entity_renderer.py`, `render/vfx.py`, `tests/test_turn5_audit_regressions.py` | `chunk.py:244-325` 로드 전용 헬퍼 4종(`is_chunk_loaded_at`, `is_solid_if_loaded`, `is_water_if_loaded`, `get_water_surface_y_if_loaded`) 추가; `transport.py:116-128,406-407,674-675`, `bosses.py:355-378,397-398,596,1458-1459,1500,1529`, `entity_renderer.py:231-251`, `vfx.py:1121-1125` 전 경로 적용; `test_dbg_f015_distant_vehicles_drops_boss_shadows_and_particles_do_not_reload_unloaded_chunks` PASS | 없음 |
| `DBG-F016` (`Re-audit #1`) | **`Verified`** | `game/bosses.py`, `tests/test_turn5_audit_regressions.py` | `bosses.py:627-690` `_find_clear_boss_spawn()`에서 실제 보스 AABB(`half_w`, `height`) 기준 `collides_aabb()` 검증 및 반경 `r<=6` 평지→단차→연안→수직 여유(`max_dy=10/12`, `max_spawn_y` 상한) 탐색 구현; `test_dbg_f016_all_three_bosses_spawn_collision_free_and_move_on_seed_4242` (3종 전원) 및 `test_dbg_f016_boss_spawn_avoids_dense_leaf_canopy` PASS | 없음 |
| `DBG-F017` (`Re-audit #1`) | **`Verified`** | `render/entity_renderer.py`, `tests/test_g4_entities_and_vfx.py`, `tests/test_turn5_audit_regressions.py` | `entity_renderer.py:1559,1562` (`vy_p`), `L1596` (`by = bpy`), `L1712,1717` (`my`) 단일 수직 오프셋 기준 통일; `test_dbg_f017_bobber_dive_hover_mob_and_rowboat_render_y_match_simulation_ssot` 및 `test_g4_detailed_vehicles_oriented_projectiles_and_dynamic_contact_shadows` PASS | 없음 |
| `DBG-F018` (`Re-audit #1`) | **`Verified`** | `render/entity_renderer.py`, `tests/test_turn5_audit_regressions.py` | `entity_renderer.py:708` `pl.get("knock_dir") if pl.get("knock_dir") is not None else pl.get("knockback_dir")` 수정; `test_dbg_f018_bosses_hit_event_knock_dir_fires_directional_sparks_in_entity_renderer` (`bosses.perform_attack` 실발행 이벤트 + 레거시 `knockback_dir` 모두 `spawn_directional_sparks` 호출 확인) PASS | 없음 |

- **Pass 2 추가 폴리시 확인 (`Info` 해소):**
  - `render/shaders.py`: `pow(max(..., 1e-5), exp)` GLSL 130 `pow(0.0, y)` NaN 방어 적용 확인.
  - `tests/e2e/test_gfx_phys_tier1.py:2143`: `get_flattened_data()` 전환으로 pytest 경고 `16 → 0`건 확인.
- **Pass 2 신규 Finding:** 없음 (`0`건).

---

## 5. Pass 3: Security Findings (`Re-audit #1`)

- **Turn 5 Pass 3 `Info` 권장 사항 2건 반영 확인:**
  - `SECURITY.md:68-69`: `atlas.py`·`synth.py` 임시 파일 안전 메커니즘을 실제 구현(`tempfile.NamedTemporaryFile(..., delete=False)`, `O_CREAT | O_EXCL` 독점 생성 + `os.replace()`)으로 정확히 정밀 표기.
  - `.gitlab-ci.yml:74-75`: `PKG_VER_ESC=$(printf '%s' "${CI_COMMIT_TAG#v}" | sed 's/\./\\./g')`로 정규식 점(`.`) 메타문자 이스케이프 적용.
- **정적 보안 및 격리 검증:** 43개 파일(`src/` + `packaging/`) `AST_SEC_VIOLATIONS=0`, `core/`·`data/`·`world/`·`game/`·`audio/` `AST_ISO_VIOLATIONS=0`.
- **Pass 3 신규 Finding:** 없음 (`0`건).

---

## 6. Cross-Pass Conflicts

- 없음 (`0`건).

---

## 7. Required Fixes Before PASS

- **없음 (`0`건).** Turn 1~5 전체 누적 지적 사항이 모두 `Verified` 되었으며 모든 Phase Gate 조건을 충족했습니다.

---

## 8. Accepted Risks

- **실기기 Windows GPU(GLSL 1.30 드라이버)·OpenAL 오디오·수동 플레이 체감:** 원격 Linux VM 및 GitHub Actions `windows-latest` 러너에는 물리 게이밍 GPU와 스피커가 없어 Linux `llvmpipe` `xvfb-run` + Windows `VoxelFrontier.exe --self-check`로 대체 검증됨. *(Owner: Human, Review Condition: 실기기 Windows 1회 기동·셰이더·한글 폰트·오디오·마우스 피킹 검증 완료 시 종결)*
- **Windows SmartScreen / 코드 서명 미적용:** `upx=False` 및 `.sha256` 무결성 파일 동봉으로 완화 유지. *(Owner: Human, Review Condition: 공개 배포 확대 시 코드 서명 인증서 도입 검토)*
- **3파일 순차 `os.replace()` OS 창 및 `O_NOFOLLOW` 미적용 (`SECURITY.md` §5):** 로컬 싱글플레이 데스크톱 환경에서 명시적으로 수용된 한계. *(Owner: Human/Architect)*

---

## 9. Needs Spec Clarification

- 없음.

---

## 10. Re-audit Checklist

Turn 5 → Turn 6 통과 조건 최종 확인:
1. [x] `DBG-F015`: 원거리 `rowboat`, `minecart`, `DropEntity`, 보스, `_find_ground_y_below`, `vfx.update_particles` 실행 후 언로드 청크 `(0, 0)` 비재생성 회귀 테스트 PASS.
2. [x] `DBG-F016`: 기본 시드 `4242` 3대 보스 + 밀집 수관 소환 직후 `collides_aabb == False` 및 40틱 후 `moved > 0.5` 회귀 테스트 PASS.
3. [x] `DBG-F017`: 낚시 입질 잠수, 부유 몹, 나룻배 렌더 Y가 시뮬레이션 위치와 일치함을 회귀 테스트 PASS.
4. [x] `DBG-F018`: `bosses.perform_attack` 발행 `EventKind.HIT`(`knock_dir`) → `EntityRenderer.handle_events()` `spawn_directional_sparks` 호출 회귀 테스트 PASS.
5. [x] `IMP-F014`: `spec.md`, `designs.md`, `LESSONS_LEARNED.md`, `IMPLEMENTATION_SUMMARY.md`, `SECURITY.md` 수치·시그니처 100% 동기화 확인.
6. [x] `pytest` (`580 passed, 0 warnings` CI / `578 passed` 로컬), `compileall -q src tests packaging`, YAML 파싱, AST 보안/격리(`0`건), GitHub Actions Run `51787438900` (`test`, `smoke`, `build-windows`) 전량 PASS.

---

## 11. Final Decision

- **최종 판정:** **`PASS`**
- **판정 근거:**
  - Turn 5의 `Major` 2건(`DBG-F015`, `DBG-F016`), `Minor` 3건(`DBG-F017`, `DBG-F018`, `IMP-F014`), `Info` 4건이 모두 코드·문서·회귀 테스트(`tests/test_turn5_audit_regressions.py` 8건)로 완전히 해소되었으며 추가 미감사 기능 유입이나 회귀가 없습니다.
  - GitHub Actions Run `51787438900`에서 **`580 passed, 0 warnings`**, Linux 오프스크린 스모크 `ci_smoke.png`, Windows `VoxelFrontier.exe --self-check`(`i18n=430 wavs=29 atlas=24729 bytes frozen=True`), `VoxelFrontier/` 단일 루트 ZIP 패키징이 모두 통과했습니다.
  - `AI_AUDIT_DOC_STANDARD.md` §9 기준에 따라 모든 Pass(Implementation, Debug/Engineering, Security) 게이트를 충족하므로 최종 판정을 **`PASS`**로 확정합니다.
- **남은 리스크:** `§8 Accepted Risks`에 명시된 실기기 Windows 수동 체감 및 코드 서명 미적용.
- **릴리스 참고:** 현재 `[Unreleased]`의 그래픽·물리 업그레이드(G1~G5 + Turn 4~5 보완)를 새 GitHub Release(예: `v0.6.0` 또는 `v0.5.1`)로 공개 배포하려면 `pyproject.toml`, `src/voxel_frontier/__init__.py`, `CHANGELOG.md` 및 문서 버전을 범프한 뒤 일치하는 시맨틱 버전 태그를 푸시하면 자동 릴리스 워크플로가 실행됩니다.

---

## 12. Coder Handoff

```text
First run `git pull --ff-only origin main` to fetch the Turn 6 re-audit report at `docs/audit/audit_report_6.md`.
All Turn 5 findings (`DBG-F015`~`DBG-F018`, `IMP-F014`) and Info polish items are Verified, and the Turn 6 D3D 3-Pass audit decision is PASS with zero remaining blocking or minor issues (580 passed, 0 warnings in CI run 51787438900).
No corrective code changes are required before proceeding. When ready to publish the `[Unreleased]` graphics/physics upgrade as a new GitHub Release (e.g., `v0.6.0` or `v0.5.1`), bump `pyproject.toml`, `src/voxel_frontier/__init__.py`, `CHANGELOG.md`, and doc version headers in lockstep, verify `PYTHONPATH=src pytest -v` and `compileall -q src tests packaging`, push `main`, and push the matching `vX.Y.Z` tag to trigger `.github/workflows/windows-release.yml`.
```
