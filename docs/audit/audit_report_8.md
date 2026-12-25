# D3D Audit Report — Voxel Frontier (`v0.6.0+` / `[Unreleased]`, Turn 8 재감사 및 전 기능 실실행 종합 감사)

- **감사 기준 문서:** `GHack/AI_AUDIT_DOC_STANDARD.md` (§3, §6–§12, §16 Re-audit Rules), `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_CODING_STANDARD.md`, `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`
- **감사 대상:** `/home/antigravity/Yupkidangju/voxel_frontier` (Git commit `bc15b3e`, branch `main`, 범위 `7e4bfb2..bc15b3e`)
- **이전 감사 리포트:** `docs/audit/audit_report_7.md` (commit `7e4bfb2`, Turn 7 판정: `HOLD` — `DBG-F019`, `XPF-F005`, `DBG-F020`, `IMP-F015`, `DBG-F021`, `DBG-F022`, `IMP-F016`)
- **감사 일시:** `2026-12-25`
- **감사 차수:** Turn `8` (`docs/audit/audit_report_8.md`, Turn 7 `Re-audit #1` + 전 기능 실실행 종합 감사)
- **최종 판정:** **`HOLD`** *(Turn 7 지적 사항 **7/7 전량 `Verified`**, 프레젠테이션 레이어·보안 AST **`0`건 결함** 확인; 그러나 전 기능 실실행(live-execution) 스트레스 테스트에서 독립 재현된 신규 **`Major` 4건**(`IMP-F017`, `DBG-F023`[Turn 7 회귀], `DBG-F024`, `DBG-F025`), **`Cross-Pass Conflict` 1건**(`XPF-F006`), **`Minor` 6건**(`IMP-F018`, `IMP-F019`, `DBG-F026`, `DBG-F027`, `DBG-F028`, `SEC-F007`)이 확인되어 `PASS` 게이트를 보류함)*

> **Turn 8 감사 핵심 요약:**
> 1. **Turn 7 Windows 10 집중 감사 재감사 (`Re-audit #1`) — 7/7 전량 `Verified`:**
>    - `DBG-F019` (`Critical`) · `XPF-F005` (`Major`): `app.py`에서 `camera.look_at` 완전 제거 및 명시적 제로-롤 `camera.rotation = (cam_pitch, self.cam_yaw, 0.0)`(`_CAM_PITCH_DEFAULT = 35.264390°`) 적용, 실엔진 Ursina CI 스모크에서 4방향 Q/E 전 구간 `abs(rotation_z) < 1e-3` · `abs(right.y) < 1e-3` · `WASD` 축 일치(`dot >= 0.999`) · `ci_smoke.png` 시각 검증 통과.
>    - `DBG-F020` (`Major`): `camera.clip_plane_near = -80.0` / `clip_plane_far = 220.0`, 시각 `self.cam_yaw` 이동 전달, 4각 하늘/구름 카메라 전방 배치(`rel_fwd > 0`), 전투 수평면(`y = p.y + 0.9`) 에임 교차 적용 확인.
>    - `IMP-F015` (`Major`): `SYNTH_VERSION = 3` 멀티바 코드 진행·멜로디 BGM 6종(`12.8–16.0s`, RMS 변화비 `1.84x–14.50x`, ZCR 변화비 `2.66x–6.66x`, 무이음 루프) 전면 개편 및 `audio_player.py` 60Hz 중복 `setVolume()` 제거 확인.
>    - `DBG-F021` (`Critical`) · `IMP-F016` (`Minor`): HUD dirty-check(미변경 프레임 `.text` 쓰기 `0`건), 미니맵 4블록 양자화+청크/바이옴 나침반 캐시(정상 갱신 `2.27–3.92 ms`, 나침반 `18.62 ms → 0.0027 ms`), `cam_yaw` 시야 화살표 4방향 렌더링, `CropState.hydrated` 캐시+`edit_version` 즉시 무효화(건조 작물 20개 `1.194 ms/frame`, 기존 `20.91 ms`).
>    - `DBG-F022` (`Major`): `raycast_voxel` 로드 전용 전환(`max_dist=140` 시 `+0`청크 `0.352 ms`), 이동 청크 생성 버짓 `max_new_chunks=2`(`393.3 ms → 93.72 ms`, `-76.2%`), 49청크 생성 `-16.2%`/메싱 `-40.8%`/총 삼각형 `-38.0%`/장식 비중 `44.7% → 10.8%`, `double_sided=False` 25청크 **53,034삼각형 `bad_winding=0`** + `ci_smoke.png` 뒷면 컬링 구멍 `0`건, `_hurt_flash` 비활성화·`shaders.py` 캐시·VFX/플로팅 텍스트 풀링·정적 구조물 `flatten_strong()` 확인.
> 2. **전 기능 실실행(Live-Execution) 신규 발견 (독립 재현 완료, 오탐 `0`건):**
>    - **Major 4건:** (1) `IMP-F017` 도끼(`wood_axe`/`iron_axe`) 좌클릭 근접 공격이 사거리 6칸 내 임의 블록 조준 시 채굴에 가로막혀 0피해, (2) `DBG-F023` **(Turn 7 `a63fcf1` 회귀)** `step()` 내 보스 제단 철거 시 `_tick_trophy_summary` 캐시 미무효화로 `player.hp > effective_max_hp()` 영구 잔존, (3) `DBG-F024` 낚시 `find_nearby_water(6.5)`(최대 `7.21`)와 동시 틱 `update_fishing` 상한(`6.8`) 불일치로 이동 없이 같은 틱 즉시 자가 취소, (4) `DBG-F025` 야간 습격 스폰 시 수면 타일 재시도 부재로 `~22%` 유실 및 `0/2` 빈 습격(`seed=13, day=1` → 공짜 `flawless_raid_clear` + `night_watch`).
>    - **Minor 6건:** `IMP-F018`(모닥불 최초 활성화 `+20 HP` 회복 도달 불가), `IMP-F019`(4개 문서 잔여 `SYNTH_VERSION=2` 및 `designs.md:9` 잔여 피치 `38°`), `DBG-F026`(유적 횃불 `100/40`·전리품 상자 `100/180` HP 불변식 위반 + 웨이포인트 텔레포트 선행 로드로 목적지 랜드마크 스킵), `DBG-F027`(`rowboat` 수면+1 고체 블록 내부 배치·석벽 관통 항해), `DBG-F028`(`execute_craft` `inv_full` 롤백 슬롯 뒤섞임 + 보스 AoE/2페이즈 충격파 수직 `Y` 미검사), `SEC-F007`(변조 세이브·인벤토리 입력 정규화 잔여 경계).
>    - **보안·프레젠테이션·테스트 무결성:** AST 보안 스캔 `0`건, 엔진 격리 위반 `0`건, `SECURITY.md` 통제 전량 일치, 프레젠테이션 전 모드(`TITLE`/`WORLD_SELECT`/`PLAYING`/`PAUSED`/`INVENTORY`/`STORAGE`/`WAYPOINT`/`DEAD` + 마일스톤·승리 오버레이) 정상 동작.

---

## 1. Audit Scope

### 1.1 재감사 및 전 기능 실실행 감사 대상 (`7e4bfb2..bc15b3e`)
- **프로젝트 경로:** `/home/antigravity/Yupkidangju/voxel_frontier` (`main` @ `bc15b3e`, `v0.6.0+` / `[Unreleased]`)
- **대상 커밋 (3건):**
  - `a63fcf1`: `Fix Turn 7 Windows 10 audit findings (zero-roll 2.5D camera, v3 musical BGM, perf)` (`31 files changed, +2612 / -720`)
  - `84ed3c2`: `Fix raycast water test chunk preload and extend session chunk data cache` (`4 files changed, +26 / -9`)
  - `bc15b3e`: `docs: record Turn 7 CI verification evidence (run 51815560108)` (`3 files changed, +32 / -19`)
- **감사 범위:**
  1. Turn 7 지적 사항 7건(`DBG-F019`, `XPF-F005`, `DBG-F020`, `IMP-F015`, `DBG-F021`, `DBG-F022`, `IMP-F016`) 코드·실측 성능·와인딩·CI 실증(`51815560108`, `51816289052`) 재감사 (`Re-audit #1`)
  2. 구현된 전 기능 실실행(live-execution) 스트레스 테스트: 월드/청크 스트리밍, 물리/이동, 전투/스킬/몬스터/3대 보스, 주야/습격/방어/사망/마일스톤 8종, 인벤토리/장비/강화(`+0~+5`), 제작 전 57종 레시피·8탭, 농사/요리/연금/낚시, 철로/수레/나룻배/웨이포인트/4바이옴 유적, `v1→v3`/`v2→v3`/`v3→v3` 영속화·`SaveStore`, 프레젠테이션 레이어 전 모드·VFX 풀링·셰이더·아틀라스
  3. 10개 활성 문서 전수 정합성 감사(Pass 1) 및 AST 보안·엔진 격리·`SECURITY.md` 감사(Pass 3)

### 1.2 감사 중 실행한 명령 및 결정론적 베이스라인
| 검증 항목 | 실행 명령 / 대상 | 실측 결과 |
|---|---|---|
| 구문 컴파일 | `python3 -m compileall -q src tests packaging` (격리 `PYTHONPYCACHEPREFIX`) | **PASS** (exit `0`) |
| CI YAML 검증 | `ruby -ryaml` (`.github/workflows/windows-release.yml`, `.gitlab-ci.yml`) | **PASS** (`["test", "smoke", "build-windows", "release"]`, `["stages", "variables", "cache", "test_headless", "smoke_offscreen", "build_package", "release_tag"]`) |
| 로컬 전체 테스트 | `PYTHONPATH="src:${PIL_DIR}" pytest -q --tb=short` | **`584 passed, 2 failed`** (`586` 수집, **`0 warnings`**, `0 skipped`, `202.13s`) — 실패 2건(`test_gp_t4_scenario_headless_self_check_atlas_v3_audio_29_and_clean_logs`, `test_g5_self_check_isolated_subprocess`)은 본 Linux 감사 VM의 `panda3d` 미설치 전용(`app.py:18`) |
| GitHub Actions CI 실증 | Runs `51815560108` (`84ed3c2`) & `51816289052` (`bc15b3e`) | **전량 `success`**: `Headless Tests` **`586 passed, 0 warnings`** (`96.89s`/`100.29s`); `Offscreen Smoke` 실엔진 Ursina 4방향 제로-롤 불변식 통과 + `ci_smoke.png` (`1,205,999 bytes`) 시각 확인; `Build Windows` `VoxelFrontier.exe --self-check` 통과 (`i18n=430 wavs=29 atlas=24729 bytes frozen=True`, `110 bytes log`, `saves/` 미생성) |
| 메셔 와인딩·성능 실측 | 25청크 53,034삼각형 법선·와인딩, 49청크 생성/메싱, 20건조 작물, 미니맵, BGM 6종 파형 | `bad_winding = 0 / 53,034`; 미니맵 `2.27–3.92 ms`; 작물 20개 `1.194 ms/frame`; `raycast_voxel(140)` `+0`청크 `0.352 ms`; BGM 6종 RMS `1.84x–14.50x` |
| AST 보안·격리 & 디스크 수치 | `tests/e2e/_ast_helpers.py` (`src/` + `packaging/`) | `AST_SEC_VIOLATIONS = 0`, `AST_ISO_VIOLATIONS = 0`; `src/` `42` `.py`(`35` non-init), `23,871` LOC, `tests/` `38`모듈 `586`항목, `ko.json` `430`키, 보안·패키징 스위트 `27/27 PASS` |

### 1.3 전 기능 실실행 검증 매트릭스 (Live-Execution Feature Matrix)
| 도메인 | 실실행 검증 항목 | 검증 판정 | 연계 Finding |
|---|---|---|---|
| **1. 월드 & 청크 스트리밍** | `WorldGenerator` 결정론·4바이옴·스폰 안전 반경, `WorldMap` 로드/언로드(`max_new_chunks=2`), `84ed3c2` 세션 캐시 불변성·격리, 음수 좌표, 경계/코너 `dirty`, `record_delta`, `sanitize_world_deltas`, `build_chunk_mesh` 언로드 이웃 안전 | **VERIFIED** *(Info 1건)* | Info (`chunk.py:195-196`) |
| **2. 물리 & 이동** | `move_and_collide_detailed`, `wood_stairs` 4회전×4방향(16/16)+대각+3단 계단, 코요테(`0.10s`), 점프 버퍼(`0.12s`), 가변 점프(`0.467m` vs `1.400m`), 마찰(`SNOW` `1.036m` > `STONE` `0.284m`), 대시 `200 b/s` 서브스테핑 벽 관통 `0`, 수중 부력/수영, 4각 `camera_to_world_move`, `raycast_voxel` | **VERIFIED** | 없음 |
| **3. 전투·스킬·몬스터·3대 보스** | 9종 무기(검/도끼/활/지팡이·구리/철/수정), 3타 콤보, 강공격, 무적 대시, 액티브 스킬 3종, 레벨업/XP, 질량/강인도 넉백, 일반 몹 5종, 3대 보스(충돌 자유 소환, 바이옴 공명, 2페이즈, AoE 예고, 100% 증표 드랍, 제단 버프, 승리) | **BROKEN (Major 2, Minor 1)** | `IMP-F017`, `DBG-F023`, `DBG-F028` |
| **4. 주야·습격·방어·사망·마일스톤** | `DAY`/`DUSK`/`NIGHT`/`DAWN`, 1~10일차 습격, 새벽 철수, 무피해 보상, `arrow_turret`(고정 `18`·LOS), `spike_trap`/`slow_trap`, 벽 파괴, 사망 `35%` 드랍·증표 면제·묘비 회수·모닥불 부활, 마일스톤 8/8 | **BROKEN (Major 1, Minor 1)** | `DBG-F025`, `IMP-F018` |
| **5. 인벤토리·제작(57/57)·강화** | 핫바(9)+백팩(27)+장비(3), `equip`/`unequip`/`swap_or_equip`, `effective_tool`, 18슬롯 상자+`deposit_all`+파괴 드랍, 강화 `+0~+5`, 8탭 57/57 레시피 전수 제작·시설 반경 `4.5`·2,000회 `inv_full` 롤백 퍼징(아이템 손실 `0`) | **MOSTLY VERIFIED (Minor 2)** | `DBG-F028`, `SEC-F007` |
| **6. 농사·요리/연금·낚시** | 괭이→`FARMLAND`/`farmland_plot`, `wheat_seed`, **`CropState.hydrated` 캐시 및 물 배치/제거 즉시 무효화 + 1.5s 재평가 PASS**, 0..3단계 수확, 음식/포션 13/13 + 독립 버프, 낚시 투척/파도/입질/챔질/취소 | **BROKEN (Major 1)** | `DBG-F024` |
| **7. 탈것 & 랜드마크** | `rail_track`+`minecart`(평지 `12.5`/오르막/내리막 `15.0`/뱅킹/스파크/`[X]` 회수), `rowboat`(배치/항해/부력/`[X]` 회수), 다중 `waypoint_obelisk` 텔레포트, 4바이옴 유적·`BIOME_LOOT_TABLES`·`claimed_landmarks` 중복 방지 | **BROKEN (Minor 2)** | `DBG-F026`, `DBG-F027` |
| **8. 영속화 & `SaveStore`** | `v3→v3` 전 필드 왕복, `v1→v3`·`v2→v3` 마이그레이션, `NaN`/`Inf`/`bool`/`10**400`/중복 ID 변조 JSON, 심볼릭 링크 거부, 경로 탈출·`slot_id` 불일치 거부, `delete_world`, 8슬롯 페이지네이션 | **MOSTLY VERIFIED (Minor 1)** | `SEC-F007` |
| **9. 프레젠테이션 레이어 (`app.py`, `render/*`)** | 전 모드(`TITLE`→`WORLD_SELECT`→`PLAYING`→`PAUSED`→`INVENTORY` 8탭→`STORAGE` 56버튼→`WAYPOINT`→`DEAD` + `J` 마일스톤·승리), `F5`/`M`/`Q`/`E`/줌/`X`, HUD dirty-check, VFX/플로팅 텍스트 풀링 상태 누수 `0`, 셰이더 21/21 유니폼 일치, `ATLAS_VERSION=3` | **VERIFIED (0 Bugs)** | 없음 |
| **10. 문서 정합성 & 보안 AST** | 10개 활성 문서 수치·코드 대조, `scan_security_ast`, `scan_engine_isolation_ast`, `SECURITY.md`·`windows-release.yml`(11/11 SHA 핀)·`.gitlab-ci.yml` | **MOSTLY VERIFIED (Minor 1, Info 1)** | `IMP-F019`, Info |

---

## 2. Excluded Scope

| 제외 대상 | 제외 사유 | 비고 |
|---|---|---|
| `.git/`, `/tmp` 일시 실행 캐시 | VCS 메타데이터 및 실행 후 즉시 삭제된 임시 파일 | 감사 대상 제품 코드 아님 (`git status --short` 클린 유지) |
| 감사 VM 로컬 `panda3d`/`ursina` 서브프로세스 2건 (`--self-check`) | 본 Linux 감사 VM에 `panda3d`/`ursina` 미설치 | 동일 코드 커밋(`84ed3c2`, `bc15b3e`)의 GitHub Actions Runs `51815560108` · `51816289052` (`586 passed, 0 warnings`, `ci_smoke.png`, Windows `VoxelFrontier.exe --self-check OK`) 실증으로 대체 검증 |
| 실기기 Windows 10 물리 GPU(GLSL 1.30) · OpenAL 오디오 체감 | 원격 Linux VM 및 헤드리스 CI 러너 한계 | Turn 7 결함의 코드/실엔진/파형/프로파일링 검증은 완료; 최종 실기기 체감 확인은 `§8 Accepted Risks` 유지 |

---

## 3. Pass 1: Implementation Compliance Findings (`Re-audit #1` + Turn 8 신규)

### 3.1 Turn 7 Finding 재감사 결과 (`Re-audit #1`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `IMP-F015` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/audio/synth.py`, `src/voxel_frontier/render/audio_player.py`, `tests/test_turn7_audit_regressions.py` | `synth.py:22` `SYNTH_VERSION = 3`; 6종 `ambient_*`를 `_music_loop()` 다마디 코드 진행+멜로디/아르페지오(`12.8–16.0s`, RMS 변화비: `meadow` `3.31x`, `forest` `3.82x`, `mountain` `11.17x`, `crystal` `2.49x`, `night` `14.50x`, `boss` `1.84x`; ZCR `2.66x–6.66x`; 이음 불연속 `0.000211–0.003630`)로 개편; `audio_player.py:110-120,149-184` 동일 트랙 60회 호출 시 추가 `setVolume()` `0`회; 심볼릭 링크 차단·원자적 `os.replace` 유지 | Linux VM 콜드 29-WAV 생성 `4.962s` (`Info`, Windows CI `~3.3s`·캐시 후 `~0ms`); 4개 문서 잔여 `SYNTH_VERSION=2` 표기는 `IMP-F019`로 분리 |
| `IMP-F016` (`Re-audit #1`, `Minor`) | **`Verified`** | `src/voxel_frontier/app.py`, `src/voxel_frontier/render/hud.py`, `tests/test_turn7_audit_regressions.py` | `app.py:1595-1603` `hud.cam_yaw` 전달; `hud.py:2248-2256,2439-2465` `>=5°` 요 변화 시 즉시 갱신 및 3px 백색 방향 화살표 렌더링(`45°/135°/225°/315°` 4사분면 구분 실측 + CI `ci_smoke.png` 북동 방향 화살표 육안 확인) | 없음 |

### 3.2 Pass 1 신규 Findings

#### [IMP-F017] `weapon_axe`(`wood_axe`, `iron_axe`) 좌클릭 근접 전투가 사거리 6칸 내 임의 블록 조준 시 채굴에 가로막혀 0 피해

- **Pass:** Implementation
- **Pattern:** `IMP-001` (Core Gameplay Control Conflict / Spec Intent Gap)
- **Area:** 무기/도구 좌클릭 디스패치 (`src/voxel_frontier/game/simulation.py`, `src/voxel_frontier/app.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `spec.md` §2·§14는 `wood_axe`/`iron_axe`를 근접 무기(`weapon_axe`) 겸 벌목 도구로 규정하지만, `simulation.py:1261-1264`가 `idef.kind in ("tool_pickaxe", "weapon_axe")`이고 `inp.target_block`이 사거리(`6.0`) 내이면 몬스터 유무나 블록 재질(나무 vs 잔디/돌)과 무관하게 `perform_attack`보다 먼저 `_mine_block()`으로 분기합니다. `app.py:1011-1021`의 복셀 레이캐스트는 몬스터를 통과해 뒤/아래 지형 블록을 `inp.target_block`으로 채우므로, 평지 근접전(`2.4–2.55`칸)에서 도끼 좌클릭은 거의 항상 바닥 채굴로 흡수되어 공격이 발동하지 않습니다.
- **Evidence:**
  - `src/voxel_frontier/game/simulation.py:1261-1264`:
    ```python
    elif inp.target_block is not None and idef and idef.kind in ("tool_pickaxe", "weapon_axe") and self._in_reach(inp.target_block):
        mined_this_tick = self._mine_block(dt, inp.target_block, idef.tool_power, idef.kind, events)
    elif inp.primary_pressed or (p.attack_cooldown <= 0.0 and idef and idef.kind.startswith("weapon_")):
        bosses.perform_attack(self, is_heavy=False, events=events)
    ```
  - `src/voxel_frontier/app.py:1011-1021`: `raycast_voxel(..., max_dist=140.0)`가 몬스터가 아닌 지형 블록을 반환해 근접전 내내 `target_block`이 사거리 `6.0` 내 존재.
  - **독립 재현 결과:** 플레이어 `(px+0.5, py, pz+0.5)` 앞 2칸(`pz+2.0`)에 `goblin`(`hp=60.0`) 배치, `target_block=(px, py-1, pz+2)`(`GRASS`) 전달 후 `iron_axe` 좌클릭 → `ATTACK_SWING=False, HIT=False, gob.hp=60.0, mining_target=(0, 16, 2)`. 동일 입력에서 `iron_sword` 장착 시 `ATTACK_SWING=True, HIT=True, gob.hp=26.0`.
- **Expected:** `weapon_axe` 장착 중 전방 근접 사거리·호 안에 적 몬스터가 존재하거나(또는 대상 블록이 도끼 전용 벌목 대상 `WOOD_LOG`/`LEAVES`/`PLANKS`·목재 구조물이 아닐 때), 좌클릭 시 정상적으로 근접 무기 공격(`perform_attack`)이 발동해야 합니다.
- **Actual:** 플레이어 발밑이나 몬스터 뒤 잔디/돌 블록이 커서에 잡히면 도끼 좌클릭이 100% 바닥 채굴로 전환되어 적에게 0 피해를 줍니다.
- **Impact:** 4대 무기군 중 도끼(`wood_axe`, `iron_axe`)의 기본 좌클릭 전투가 일반 지형에서 사실상 불능화되는 주요 플레이 결함.
- **Suggested Fix:** `simulation.py:1261`에서 `idef.kind == "weapon_axe"`일 때는 (1) 전방 근접 타격 범위(`bosses` 근접 사거리)에 생존 몬스터가 있으면 `perform_attack`을 우선 실행하고, (2) 몬스터가 없을 때도 목재 계열 블록/구조물(또는 명시적 채굴 조건)만 채굴 우선 분기하도록 우선순위를 조정하세요.
- **Re-audit Method:** `iron_axe`/`wood_axe` 장착 상태로 적 앞 바닥 `GRASS`를 `target_block`으로 넘겼을 때 `ATTACK_SWING`·`HIT` 피해가 정상 적용되고, 적이 없을 때 `WOOD_LOG` 벌목은 유지되는 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** `XPF-F006` 연동.

---

#### [IMP-F018] 신규 설치 모닥불이 `activated=True`로 생성되어 `spec.md` §10 최초 활성화 `+20 HP` 회복(`toast.campfire_healed`)이 실게임에서 도달 불가

- **Pass:** Implementation
- **Pattern:** `IMP-001` (Spec-vs-Implementation Dead Code)
- **Area:** 모닥불 배치 및 상호작용 (`src/voxel_frontier/game/simulation.py`, `spec.md`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** `spec.md:244,269`는 모닥불 `F` 상호작용 시 "미활성 모닥불 최초 활성화 1회 한정 즉시 회복(`HP +20`)"을 명시하고 `simulation.py:773-780`에 해당 분기(`first_act = not best.activated`, `p.hp += 20.0`, `toast.campfire_healed`)가 구현되어 있으나, `_try_place_active()`(`simulation.py:1296`)가 신규 배치 시점부터 `activated=True`로 초기화해 정상 플레이에서는 `first_act`가 영원히 `False`입니다.
- **Evidence:**
  - `src/voxel_frontier/game/simulation.py:1296`: `activated=(idef.place_structure in ("campfire", "waypoint_obelisk"))`
  - `src/voxel_frontier/game/simulation.py:773-780`: `first_act = not best.activated` → `if first_act: p.hp = min(self.effective_max_hp(), p.hp + 20.0)`
  - **독립 재현 결과:** `player.hp = 50.0` 상태에서 `campfire` 배치 직후 `st.activated == True`; 이어 `interact_nearest()` 호출 시 `ActionResult(ok=True, data={'station': 'campfire', 'healed': False})`, `player.hp == 50.05`(온기 1틱 재생만 적용, `+20 HP` 미발생).
- **Expected:** 모닥불 설치 직후 첫 `F` 상호작용 시 `+20 HP` 회복과 `toast.campfire_healed`가 1회 발동하거나, 배치 즉시 활성화 설계가 의도라면 `spec.md` 및 죽은 분기를 일관되게 정리해야 합니다.
- **Actual:** `spec.md` 계약과 구현(`L774-779`)이 존재하지만 `L1296` 때문에 실게임에서 1회도 실행되지 않는 사문화(dead code) 상태입니다.
- **Impact:** 명세된 모닥불 최초 활성화 즉시 회복 기능 및 `toast.campfire_healed` 번역 문자열이 실게임에서 도달 불가.
- **Suggested Fix:** `simulation.py:1296`에서 `"campfire"`는 `activated=False`로 배치하되(기존 테스트가 배치 직후 `respawn_anchor` 지정이나 활성 모닥불 온기를 기대하는지 확인 후) 별도 `healed_once` 플래그를 두거나 최초 `F` 시 활성화·회복되도록 정합화하세요.
- **Re-audit Method:** 모닥불 배치 → `F` 1회차(`healed=True`, `+20 HP`, `toast.campfire_healed`) → `F` 2회차(`healed=False`, `toast.campfire_set`) 회귀 테스트 PASS 및 기존 모닥불 테스트 전량 유지 확인.
- **Owner:** Coder
- **Notes:** 기존 테스트 중 배치 직후 모닥불 온기/부활 앵커를 검증하는 케이스가 있으므로 `activated`와 최초 회복 상태를 분리하거나 테스트·명세 호환을 함께 점검하세요.

---

#### [IMP-F019] 4개 활성 문서의 잔여 `SYNTH_VERSION=2` 표기 및 `designs.md:9` 잔여 카메라 피치 `38°` 불일치

- **Pass:** Implementation
- **Pattern:** `IMP-004` (Documentation Sync Drift)
- **Area:** 프로젝트 명세·설계·빌드 문서 (`spec.md`, `designs.md`, `BUILD_GUIDE.md`, `README.md`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** Turn 7(`a63fcf1`)에서 `audio/synth.py:22`가 `SYNTH_VERSION = 3`으로, `app.py:49`가 `_CAM_PITCH_DEFAULT = 35.264°`로 변경되었으나, 4개 활성 문서에 구버전 수치(`SYNTH_VERSION=2`, `v2`, 피치 `38°`)가 잔존합니다.
- **Evidence:**
  - `SYNTH_VERSION=2` 잔존 (`audio/synth.py:22`는 `SYNTH_VERSION = 3`):
    - `spec.md:34` (`SYNTH_VERSION=2` — 동일 파일 `spec.md:81,172`의 `SYNTH_VERSION=3`과 자체 모순)
    - `designs.md:52` (`SYNTH["audio/synth.py (v2, 29 WAV)"]`), `designs.md:227` (`SYNTH_VERSION=2`)
    - `BUILD_GUIDE.md:35` (`SYNTH_VERSION=2`)
    - `README.md:16` (`SYNTH_VERSION=2`)
  - 피치 `38°` 잔존 (`app.py:49`는 `35.264°`, `spec.md:82`·`DESIGN_DECISIONS.md:105`·`IMPLEMENTATION_SUMMARY.md:10`과 불일치):
    - `designs.md:9` (`피치 38°`)
- **Expected:** 모든 활성 문서의 `SYNTH_VERSION`은 `3`, 카메라 기본 피치는 `35.264°`로 단일 진실 공급원(SSOT)을 유지해야 합니다.
- **Actual:** 일부 요약/다이어그램 문단에 Turn 6 이전 수치가 그대로 남아 있습니다.
- **Impact:** 문서-코드 및 문서 내 자체 불일치 유발.
- **Suggested Fix:** 위 5개 라인의 `SYNTH_VERSION=2`/`v2` → `SYNTH_VERSION=3`/`v3`, `designs.md:9` `38°` → `35.264°`로 동기화하세요(동시에 `Info` 항목인 6개 문서 상단 배너 `Turn 6 PASS 반영`도 갱신 권장).
- **Re-audit Method:** 전 활성 문서 `rg "SYNTH_VERSION=2|피치 \`38"` 결과 `0`건 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

## 4. Pass 2: Debug / Engineering Quality Findings (`Re-audit #1` + Turn 8 신규)

### 4.1 Turn 7 Finding 재감사 결과 (`Re-audit #1`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `DBG-F019` (`Re-audit #1`, `Critical`) | **`Verified`** | `src/voxel_frontier/app.py`, `src/voxel_frontier/core/math_utils.py`, `tests/test_turn7_audit_regressions.py` | `app.py` 내 `camera.look_at(` 호출 `0`건; `app.py:49,1335-1342` `_CAM_PITCH_DEFAULT = 35.264390°` + `camera.rotation = (cam_pitch, self.cam_yaw, 0.0)` 명시적 제로-롤 및 위치 전용 쉐이크 적용; `math_utils.py:156` `y-up-left` 주석 정정; `45°/135°/225°/315°/77.5°` WASD 내적 `1.0` (`<1e-12`); CI Runs `51815560108`/`51816289052` 실엔진 스모크 4방향 제로-롤·`ci_smoke.png` 수직 모서리 확인 | 없음 |
| `DBG-F020` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/app.py`, `src/voxel_frontier/render/world_renderer.py`, `tests/test_turn7_audit_regressions.py` | `app.py:214-215` `clip_plane_near = -80.0` / `clip_plane_far = 220.0` 실엔진 검증(`lens.get_near() == -80.0`); `app.py:1486-1489` 시각 `self.cam_yaw` 전달; `world_renderer.py:1503-1592` `cam_yaw` 기준 하늘/구름 배치(4각 전 구간 `rel_fwd > 0`); `app.py:995-1028,1480` `_update_camera(dt)` 선실행 + 전투 수평면(`y = p.y + 0.9`) 교차 에임(`err < 1e-9`) | 비카메라 `look_at` 3곳(`world_renderer.py:243,1100`, `entity_renderer.py:1693`, `vfx.py:819`)은 선택 권장(`Info`) |
| `DBG-F021` (`Re-audit #1`, `Critical`) | **`Verified`** | `src/voxel_frontier/render/hud.py`, `src/voxel_frontier/game/simulation.py`, `src/voxel_frontier/game/entities.py`, `src/voxel_frontier/game/lifestyle.py`, `src/voxel_frontier/render/world_renderer.py` | `hud.py:1960-2245` dirty-check 적용(미변경 2회차 `update_hud()` `.text` 쓰기 `0`건, 동적 변경 시 즉시 갱신 실증); `hud.py:2258-2480` + `simulation.py:531-560` 4블록 미니맵 양자화·단일 델타 파싱·청크 바이옴 나침반 캐시(`18.62 ms → 0.0027 ms`, 미니맵 정상 갱신 `2.27–3.92 ms < 5 ms`, 기존 `212–271 ms`); `entities.py:172-175` + `lifestyle.py:290-330` + `world_renderer.py:640-675` 비직렬화 `CropState.hydrated` 캐시 + `world.edit_version` 즉시 무효화 + `1.5s` 재평가(20건조 작물 `update_crops()` `0.042 ms`, `sim.step()+_sync_crops()` `1.194 ms/frame < 3 ms`, 기존 `20.91 ms`) | 없음 |
| `DBG-F022` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/world/{chunk,generator,mesher,physics}.py`, `src/voxel_frontier/game/simulation.py`, `src/voxel_frontier/render/{world_renderer,entity_renderer,hud,shaders,vfx}.py`, `src/voxel_frontier/app.py` | `physics.py:569,581-582` `raycast_voxel` 로드 전용 전환(`max_dist=140` `+0`청크 `0.352 ms`, 기존 `+5`청크 `268.16 ms`); `chunk.py:182-223` + `simulation.py:902-907` 이동 `max_new_chunks=2` (`93.72 ms` vs `393.3 ms`, `-76.2%`); `generator.py` 중복 `fbm2d` 통합 + `Chunk.{biomes,surfaces}` 캐시(49청크 생성 `2,315 ms`, `-16.2%`); `mesher.py` + `world_renderer.py:534,551` 내부 스킵·평탄 조회·꽃/덤불 18삼각형 경량화·`double_sided=False`(49청크 메싱 `1,850 ms` `-40.8%`, 총 삼각형 `86,732` `-38.0%`, 장식 `10.8% <= 15%`, 25청크 **53,034삼각형 `bad_winding=0`** + `ci_smoke.png` 구멍 `0`); `_hurt_flash` 비활성화, `shaders.py` `_P3D_VEC_CACHE`, `camera.fov` dirty-check, 정적 구조물 10종 `flatten_strong()`, `entity_renderer`/`vfx` 풀링·dirty-check 상태 누수 `0` | **주의:** `simulation.py:423-429`의 `_tick_trophy_summary` 캐시 도입이 제단 철거 HP 클램프 회귀(`DBG-F023`)를 유발함; `voxel_frontier.spec:54` `optimize=0`은 선택(`Info`) |

### 4.2 Pass 2 신규 Findings

#### [DBG-F023] `step()` 내 보스 제단(`forest`/`mountain`/`crystal_pedestal`) 철거 시 `_tick_trophy_summary` 캐시 미무효화로 `player.hp > effective_max_hp()` 영구 잔존 *(Turn 7 `a63fcf1` 회귀)*

- **Pass:** Debug
- **Pattern:** `DBG-001` (Stale Per-Tick Cache Invalidation Regression)
- **Area:** 스텝 내 제단 버프 캐시 (`src/voxel_frontier/game/simulation.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** Turn 7(`a63fcf1`)에서 성능 최적화로 추가된 `_tick_trophy_summary` 캐시(`simulation.py:423-429`)가 `step()` 내부에서 제단 철거 시점에 무효화되지 않습니다. `step()`이 `L882` `update_survival()` → `effective_max_hp()` 호출 시 이전 제단 포함 버프(`+20 HP` 등)를 캐시한 뒤, `L898` `_handle_primary_secondary()` → `_mine_block()`(`L1317`)에서 제단을 제거하고 곧바로 `L1336`에서 `self.player.hp = min(self.player.hp, self.effective_max_hp())`를 실행하지만, `_invalidate_step_caches()`는 그 이후인 `L899`에 호출되므로 캐시된 구 상한값(`120.0`)으로 클램프되어 `player.hp > effective_max_hp()` 상태가 영구히 남습니다.
- **Evidence:**
  - `src/voxel_frontier/game/simulation.py:882,898-899,1317,1335-1336`: `update_survival()`(캐시 채움) → `_mine_block()`(제단 `pop` 후 `L1336` 클램프, **캐시 미무효화**) → `L899` `_invalidate_step_caches()`.
  - **독립 재현 결과:** `forest_pedestal` 배치 후 `sim.player.hp = sim.effective_max_hp()` (`120.0`), `iron_pickaxe`로 `sim.step(0.05, InputState(primary_held=True, target_block=ped_pos))` 실행 → 철거 직후 `player.hp == 120.0`, `effective_max_hp() == 100.0`; 이후 20틱 이상 경과 후에도 `player.hp == 120.0` 영구 유지(`mountain_pedestal`, `crystal_pedestal` 3종 조합 `135.0 → 120.0 → 100.0` 동일 재현).
- **Expected:** 3종 보스 제단 중 어느 것이든 철거된 즉시 `_tick_trophy_summary` 캐시가 무효화되어 `player.hp`가 새 `effective_max_hp()` 이하로 클램프되어야 합니다.
- **Actual:** 제단 철거 후에도 이전 최대 HP 초과분(`+15~+35 HP`)이 영구 잔존합니다.
- **Impact:** Turn 7 캐시 도입으로 발생한 직접적 상태 불변식 위반 회귀(제단 배치·철거 반복으로 최대 HP 초과 유지 가능).
- **Suggested Fix:** `simulation.py:1317-1336`에서 구조물 `pop` 직후(특히 `L1336` `effective_max_hp()` 호출 이전) `self._invalidate_step_caches()`를 즉시 호출하고, `update_survival()`에서도 `p.hp = min(p.hp, max_hp)` 안전 클램프를 보장하세요.
- **Re-audit Method:** `step()` 내에서 `forest_pedestal`/`crystal_pedestal` 철거 시 같은 틱 말미에 `sim.player.hp <= sim.effective_max_hp()`가 즉시 성립함을 검증하는 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** `live-gameplay-2`(#8.2)와 `live-gameplay-1`(#10.2)가 독립적으로 동일 회귀를 포착했고 `verifier`(#14)가 재현 확정.

---

#### [DBG-F024] 낚시 `find_nearby_water(6.5)`(최대 중심 거리 `~7.21`)와 동시 틱 `update_fishing` 거리 상한(`6.8`) 불일치로 이동 없이 같은 틱 즉시 자가 취소

- **Pass:** Debug
- **Pattern:** `DBG-001` (Range Metric Mismatch / Same-Tick Self-Cancel)
- **Area:** 낚시 투척 및 거리 이탈 판정 (`src/voxel_frontier/game/lifestyle.py`, `src/voxel_frontier/game/simulation.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `find_nearby_water(sim, 6.5)`(`lifestyle.py:351-377`)는 정수 오프셋 `math.hypot(dx, dz) < 6.51`을 `floor(p.x), floor(p.z)` 기준으로 검사한 뒤 블록 중심 `(px + dx + 0.5, wy, pz + dz + 0.5)`을 반환합니다. 따라서 실수 플레이어 위치 `p.pos`에서 `cast_target`까지의 실제 2D 거리는 최대 `~7.21`블록에 달할 수 있습니다. 그런데 같은 `step()` 내 `L898`(투척) 직후 실행되는 `L912` `update_fishing()`(`lifestyle.py:456-463`)이 `target_dist <= 6.8`을 요구해, 플레이어가 한 발자국도 움직이지 않았는데 투척 이벤트·안내 토스트를 띄운 뒤 **같은 틱 말미에 `fs.reset()`으로 조용히 낚시를 취소**합니다.
- **Evidence:**
  - `src/voxel_frontier/game/lifestyle.py:362-377`: `d = math.hypot(dx, dz)` (`< 6.51`) → 반환 `Vec3(px + dx + 0.5, wy, pz + dz + 0.5)`.
  - `src/voxel_frontier/game/lifestyle.py:456-463`: `target_dist = math.hypot(p_pos.x - fs.cast_target.x, p_pos.z - fs.cast_target.z)` → `if not (dist <= 6.8): fs.reset()`.
  - `src/voxel_frontier/game/simulation.py:898,912`: 동일 틱 내 순차 호출.
  - **독립 재현 결과:** `y=15` 평지에 `(5, 15, 4)`만 `WATER`(`hypot(5,4)=6.403 <= 6.5`), 플레이어 `Vec3(0.01, 16.05, 0.01)`에서 `fishing_rod` 좌클릭 `sim.step(0.05, InputState(primary_pressed=True))` → `EventKind.FISHING_CAST` 발행(`cast_target=[5.5, 15.84, 4.5]`, 실거리 `7.092`), 그러나 틱 종료 시 `sim.fishing.active == False`, `phase == 'idle'`.
- **Expected:** `find_nearby_water()`가 투척을 허용한 모든 수면 좌표는 플레이어가 정지해 있는 한 `update_fishing()`의 거리 이탈 한계 내에서 안전하게 유지되어야 합니다.
- **Actual:** 수변 `6.8 < dist <= 7.21` 경계대에서 낚싯대를 던지면 투척 토스트·효과음 직후 같은 프레임에 찌가 사라집니다.
- **Impact:** 수변 근처 낚시 시 유령 취소 현상으로 사용자 혼란 및 낚시 루프 훼손.
- **Suggested Fix:** `find_nearby_water()`의 거리 계산을 실제 플레이어 실수 좌표와 타일 중심 간 거리 `math.hypot((px + dx + 0.5) - p.x, (pz + dz + 0.5) - p.z) <= md`로 통일하고(또는 `update_fishing` 이탈 여유를 `max_cast_dist + 1.0` 이상으로 확보해) 투척 가능 범위가 취소 범위의 엄격한 부분집합(`cast_max < cancel_max`)이 되도록 보장하세요.
- **Re-audit Method:** 위 경계 좌표(`(0.01, 16.05, 0.01)` → 물 `(5, 15, 4)`) 포함 6.0~7.2 구간 스윕에서 `FISHING_CAST` 발행 시 틱 종료 후 항상 `sim.fishing.active == True`임을 검증하는 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

#### [DBG-F025] 야간 습격 스폰 시 수면 타일 재시도 부재로 ~22%(`92/420`) 유실 및 `0/2`마리 빈 습격(`seed=13, day=1`) 발생 + 공짜 `flawless_raid_clear`

- **Pass:** Debug
- **Pattern:** `DBG-001` (Spawn Failure Without Retry / Empty Encounter)
- **Area:** 야간 습격 스폰 (`src/voxel_frontier/game/bosses.py`, `src/voxel_frontier/world/generator.py`)
- **Severity:** `Major`
- **Status:** `Needs Fix`
- **Summary:** `WorldGenerator`(`generator.py:106-107`)는 스폰 반경 `10..16` 부근으로 강이 흐르도록 지형을 생성하는 반면, `handle_day_cycle_events()`(`bosses.py:293-307`)는 각 습격자마다 반경 `14..21`의 단일 `(sx, sz)` 1회만 샘플링해 `spawn_monster()`를 호출합니다. 해당 타일이 물이면 `spawn_monster()`가 `None`을 반환하는데 재시도 로직이 전혀 없으며, 그럼에도 예정 인원 전체(`count=len(wave)`)로 `RAID_START` 이벤트와 토스트를 발행합니다.
- **Evidence:**
  - `src/voxel_frontier/game/bosses.py:293-307`: 각 `eid`당 단 1회 `(angle, radius)` 샘플링 후 `spawn_monster(...)` 반환값(`None`) 무시; `events.append(make_event(EventKind.RAID_START, day=..., count=len(wave)))`.
  - **실측 스윕 & 독립 재현 결과:** `seed=1..15`, `day in (1,2,3,5,8)` 전수 실행 시 총 `328 / 420`마리만 스폰(`92`마리 = **`21.9%` 증발**). 특히 **`seed=13, day=1`** 독립 재현 결과 `RAID_START(day=1, count=2)`가 발행되었으나 실제 스폰된 습격자는 **`0`마리**이며, 전투 없이 새벽을 맞아 무료 `flawless_raid_clear` 보상 및 `night_watch` 마일스톤을 획득할 수 있음.
- **Expected:** 야간 습격은 수면/비유효 좌표를 피해 재샘플링(예: 마리당 최대 12~16회 각도/반경 재시도 및 로드 청크 내 안전 지상 폴백)해 `spec.md` §9.3 규정 수의 습격자를 안정적으로 스폰하고, 실제 스폰된 수로 이벤트를 발행해야 합니다.
- **Actual:** 평균 `~22%`의 습격자가 물에 빠져 사라지며, 최악의 경우 1일차 밤 습격이 `0`마리로 빈 껍데기 이벤트만 발생합니다.
- **Impact:** 핵심 야간 방어 루프의 난이도·보상 공정성 훼손 및 빈 습격 발생.
- **Suggested Fix:** `bosses.py:293-307`에서 각 습격자 스폰 시 `spawn_monster()`가 `None`을 반환하면 각도 오프셋/반경을 바꿔 최대 `N`회(예: 12회) 재시도하고, 최종적으로 `spawned_count`를 집계해 `RAID_START(count=spawned_count)`에 정확히 반영하세요.
- **Re-audit Method:** `seed=1..15` × `day in (1,2,3,5,8)` 스윕 및 `seed=13, day=1`에서 습격자 스폰율이 100%(또는 `spawned > 0` 및 `event.count == actual_spawned`)임을 검증하는 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** `XPF-F006` 연동.

---

#### [DBG-F026] 유적 랜드마크 횃불(`hp=100 > max_hp=40`)·전리품 상자(`hp=100/180`) HP 불변식 위반 및 웨이포인트 텔레포트 선행 로드로 목적지 랜드마크 미생성

- **Pass:** Debug
- **Pattern:** `DBG-001` (Entity Invariant Violation & Chunk-Load Ordering Bug)
- **Area:** 바이옴 유적 랜드마크 생성 및 웨이포인트 텔레포트 (`src/voxel_frontier/game/landmarks.py`, `src/voxel_frontier/game/transport.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:**
  1. **유적 구조물 HP 불변식 위반 (`landmarks.py:100-102,193-195`):** `StructureInstance` 기본값 `hp=100`인 상태에서 유적 횃불(`max_hp=40`)과 전리품 상자(`max_hp=180`) 생성 시 `hp=` 인자를 누락해 횃불은 `hp=100 > max_hp=40`(상한 초과), 전리품 상자는 `hp=100/180`(손상 상태로 스폰)됩니다.
  2. **웨이포인트 텔레포트 청크 선행 로드 (`transport.py:709-744`):** `teleport_to_waypoint()`가 `L709` `collides_aabb()`(내부적으로 `world.get_block()` → `ensure_chunk()` 호출)를 `L743` `update_loaded_chunks()`보다 먼저 실행합니다. 이로 인해 미로드 랜드마크 청크로 텔레포트 시 해당 청크가 이미 `world.chunks`에 들어가 `added` 목록에서 누락되고 `_populate_chunk_landmarks(added, events)`가 건너뛰어집니다.
- **Evidence:**
  - `landmarks.py:100-102` (`torch`: `max_hp=40`, `hp` 생략), `L193-195` (`chest`: `max_hp=180`, `hp` 생략) — 독립 재현(`seed=42`): 초기 월드에서 `8`개 유적 구조물이 `('lt_1_-3', 'torch', 100, 40)`, `('loot_1_-3', 'chest', 100, 180)` 등 불일치 상태로 생성.
  - `transport.py:709-744` — 독립 재현(`seed=42`, 미로드 건조 랜드마크 청크 `(10, 23)`, `sy=15, is_water=False`): 텔레포트 후 `claimed=False, has_loot=False`; 동일 청크에 `populate_chunk_landmarks([(10, 23)])` 직접 호출 시 `claimed=True, has_loot=True`.
- **Expected:** 모든 랜드마크 구조물은 `hp == max_hp`로 생성되어야 하며, 웨이포인트 텔레포트 시 목적지 주변 청크가 `update_loaded_chunks()` → `_populate_chunk_landmarks()`를 먼저 거친 뒤 착지 충돌 검사를 수행해야 합니다.
- **Actual:** 유적 횃불/상자 HP가 `max_hp`와 불일치하며, 미로드 청크(또는 청크 경계 오프셋 `±1.5`로 걸친 인접 미로드 청크) 웨이포인트 텔레포트 시 랜드마크가 스킵됩니다.
- **Impact:** 구조물 내구도 불변식 훼손 및 특수 텔레포트 경로에서 유적·보물 상자 누락 가능.
- **Suggested Fix:** `landmarks.py:100,193`에 각각 `hp=40`, `hp=180`을 명시하고, `transport.py:706-744`에서 목적지 기준 `update_loaded_chunks()` + `_populate_chunk_landmarks()`를 `collides_aabb()` 착지 탐색보다 먼저 실행하세요.
- **Re-audit Method:** 초기 로드 전 구조물 `all(s.hp == s.max_hp for s in sim.structures.values())` 및 미로드 랜드마크 청크 웨이포인트 텔레포트 후 `claimed == True` · `loot` 상자 존재 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

#### [DBG-F027] `rowboat`가 수면 바로 위(`y=water+1`) 고체 블록 내부에 배치 가능하고 고체 석벽을 관통해 항해함

- **Pass:** Debug
- **Pattern:** `DBG-001` (Missing Solid Obstacle Clearance Check)
- **Area:** 탈것 배치 및 수상 항해 물리 (`src/voxel_frontier/game/transport.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** `can_place_vehicle_at(sim, "rowboat", (tx, ty, tz))`(`transport.py:476-477`)가 `(tx, ty, tz)`의 고체 여부를 검사하지 않고 수면 존재 여부만 확인해 물 위 `y=water+1`에 놓인 `STONE`/`BRIDGE_PLANK` 블록 내부에 나룻배를 배치할 수 있습니다. 또한 `_step_rowboat()`(`transport.py:376-381`)가 이동 목표 셀의 `_find_water_y()`만 검사하고 수면 위 `y=water+1..water+2`의 고체 블록·구조물 충돌을 검사하지 않아 나룻배가 2칸 높이 고체 석벽을 그대로 관통해 지나갑니다(유사하게 `_step_minecart`도 `rail_y+1` 두부 고체 블록 충돌 미검사).
- **Evidence:**
  - `src/voxel_frontier/game/transport.py:476-477`: `return sim.world.is_water(tx, ty, tz) or sim.world.is_water(tx, ty - 1, tz)` (고체 배제 없음).
  - `src/voxel_frontier/game/transport.py:376-381`: `next_wy = _find_water_y(...)`만으로 `veh.pos.x = nx; veh.pos.z = nz` 이동.
  - **독립 재현 결과:** `y=18` 수면 위 `(3, 19, 0)`·`(3, 20, 0)`에 `STONE` 벽 배치 시 `can_place_vehicle_at(sim, "rowboat", (3, 19, 0)) == True`; `(0, 19, 0)`에 나룻배 탑승 후 `+X` 80틱 항해 시 `x=3` 석벽을 통과해 `player.pos.x == 11.88` 도달.
- **Expected:** 나룻배 배치 및 항해 시 수면 위 공간(`water_y + 1`, `water_y + 2` 또는 플레이어 탑승 AABB)이 고체 블록/차단 구조물로 막혀 있으면 배치·진입을 차단해야 합니다.
- **Actual:** 물 위 다리·벽·부두 블록 내부 배치 및 석벽 관통 항해가 가능합니다.
- **Impact:** 수변 건축물·방어벽·교각을 탈것으로 관통할 수 있는 물리 충돌 허점.
- **Suggested Fix:** `can_place_vehicle_at()` / `try_place_vehicle()`에서 수면 위 셀(`water_y+1`, `water_y+2`)의 비고체 여유를 검증하고, `_step_rowboat()`(및 `_step_minecart()`) 이동 전 목표 셀의 선체/탑승자 고체 블록·차단 구조물 충돌 여부를 검사하세요.
- **Re-audit Method:** 수면 위 `STONE` 내부 나룻배 배치 거부(`False`) 및 `x=3` 2칸 석벽 앞에서 나룻배 정지(`player.pos.x < 3.0`) 회귀 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

#### [DBG-F028] `execute_craft` `toast.inv_full` 실패 롤백 시 슬롯 위치 뒤섞임(`count=1` 포함) 및 보스 AoE·2페이즈 충격파 수직(`Y`) 거리 미검사

- **Pass:** Debug
- **Pattern:** `DBG-002` (Non-Transactional Rollback & 2D-Only Combat Hitbox)
- **Area:** 제작 롤백 원자성 & 보스 광역 판정 (`src/voxel_frontier/game/crafting.py`, `src/voxel_frontier/game/bosses.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:**
  1. **`execute_craft` 실패 시 슬롯 변형 (`crafting.py:157-168`):** 공간 검증 없이 재료를 먼저 차감하고 실패 시 핫바 우선 `remove_item`/`add_item`으로 롤백합니다. 총 수량 손실은 없지만(`0/2000` 퍼징 검증), 실패한 제작이 **`count=1`에서도** 핫바/백팩 슬롯 수량과 배치를 뒤바꿉니다.
  2. **보스 AoE·2페이즈 충격파 수직(`Y`) 미검사 (`bosses.py:745,788,795,837`):** 일반 몹 근접(`L471: <=1.8`), 플레이어 근접(`L1012: <=2.2`), 스킬(`L1052: <=2.6`)은 모두 수직 거리를 제한하지만, 3대 보스의 AoE 공격과 2페이즈 충격파는 2D `dist_p <= radius`만 검사해 플레이어가 수직 `+20`블록 위 절벽/탑에 있어도 풀 피해와 넉백을 받습니다.
- **Evidence:**
  - `crafting.py:157-168` — 독립 재현: `hotbar[0]=planks×99`, `backpack[0]=planks×98`, `backpack[1]=wood_log×2`, 나머지 33칸 `stone_sword×1` 상태에서 `execute_craft('craft_planks', inv, count=1)` → `ActionResult(False, 'toast.inv_full')`, 그러나 `hotbar[0]` `99→98`, `backpack[0]` `98→99`로 변형.
  - `bosses.py:745,788,795,837` — 독립 재현: 보스 `(0.5, 17.0, 0.5)`, 플레이어 `(0.5, 37.0, 0.5)` (`dy=+20`)에서 `forest_guardian` AoE 실행 → `player.hp: 100.0 → 70.0`, `impulse=(0.0, -7.5)`; 2페이즈 전환 시 `impulse=(7.5, 0.0)`.
- **Expected:** `execute_craft()`가 `toast.inv_full`로 실패할 때 인벤토리 슬롯 배치는 호출 전과 바이트 단위로 동일해야 하며, 보스 AoE·충격파는 합리적인 수직 허용 범위(예: `abs(p.pos.y - mob.pos.y) <= 3.5`) 내에서만 타격해야 합니다.
- **Actual:** 실패한 제작이 핫바 구성을 흐트러뜨리고, 보스 광역기가 무한 높이 원기둥으로 작동합니다.
- **Impact:** 인벤토리 UI 예기치 않은 슬롯 이동 및 고지대 보스전 불합리 피격.
- **Suggested Fix:** `crafting.py:execute_craft()`에서 실패 시 원본 슬롯 스냅샷(또는 사전 수용 시뮬레이션)으로 원상 복구하고, `bosses.py:745,788,795,837`에 `abs(p.pos.y - mob.pos.y) <= 3.5` 수직 조건을 추가하세요.
- **Re-audit Method:** `count=1` 및 `count=26` `toast.inv_full` 실패 전후 전 슬롯 `(item_id, quantity)` 완전 일치 테스트 및 `dy=+20` 보스 AoE/충격파 0피해·0넉백 테스트 PASS 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

## 5. Pass 3: Security Findings (`Re-audit #1` + Turn 8 신규)

### 5.1 정적 보안·엔진 격리·`SECURITY.md` 검증 결과
- `scan_security_ast` (`src/` + `packaging/`): **`0`건 위반** (`eval`/`exec`/`pickle`/`subprocess`/`os.system` 전무).
- `scan_engine_isolation_ast` (`core/`, `data/`, `world/`, `game/`, `audio/`): **`0`건 위반** (`ursina`/`panda3d` 임포트 전무).
- `numpy` 임포트 `0`건; `render/{shaders,mesh_builders,vfx}.py` 최상위 엔진 임포트 `0`건.
- `SECURITY.md` 통제 실증: `synth.py` v3·`atlas.py` v3·`SaveStore.__init__` 심볼릭 링크 거부 및 손상 캐시 자동 재생성, `app.py`·`packaging/pyinstaller_entry.py` 회전 로그 및 `MessageBoxW`(`tkinter` 미사용), `.github/workflows/windows-release.yml` **11/11** `uses:` 40자 커밋 SHA 핀, 보안·패키징 스위트 **`27/27 PASS`**.

### 5.2 Pass 3 신규 Finding

#### [SEC-F007] 변조 세이브 역직렬화 및 `InventoryState` 입력 정규화 잔여 경계

- **Pass:** Security
- **Pattern:** `SEC-004` (Input / Deserialization Validation Gap)
- **Area:** 세이브 스냅샷 역직렬화 및 인벤토리 경계 (`src/voxel_frontier/game/entities.py`, `src/voxel_frontier/game/persistence.py`, `src/voxel_frontier/game/inventory.py`)
- **Severity:** `Minor`
- **Status:** `Needs Fix`
- **Summary:** 세이브 보안 강화가 전반적으로 잘 되어 있으나(심볼릭 링크·`NaN`/`Inf`·`10**400`·중복 ID 모두 차단), 다음 4개 경계에서 비정규·변조 입력이 필터링 없이 수용됩니다:
  1. `entities.py:188-221` (`CropState.from_dict`): `y` 범위(`0 <= y < WORLD_HEIGHT`) 미검증(`y=-500`, `99999` 수용), 임의 `crop_id` 허용, `growth=0.0`과 `stage=3` 불일치 수용.
  2. `entities.py:281-298,354-359` (`VehicleEntity.from_dict`, `GravestoneEntity.from_dict`): 빈 식별자 `vehicle_id=""`, `stone_id=""` 수용.
  3. `persistence.py:575-591` (`restore_snapshot`): `sim.structures`의 어떤 `chest` 구조물과도 대응되지 않는 고아 `sim.chests` 키를 그대로 유지.
  4. `inventory.py:51-94` (`InventoryState.add_item`/`remove_item`): Python `isinstance(True, int)` 특성상 `bool` 수량(`add_item('dirt', True)` → 1개 추가, `remove_item('dirt', True)` → 1개 제거) 및 음수 수량(`remove_item('dirt', -5)` → `True` 반환) 미거부.
- **Evidence:** 독립 재현 확인:
  - `CropState.from_dict({"x":0,"y":-500,"z":0,"crop_id":"invalid_crop_xyz","growth":0.0,"stage":3})` → 예외 없이 생성.
  - `VehicleEntity.from_dict({"vehicle_id":"","kind":"rowboat","pos":[0,18,0]})` & `GravestoneEntity.from_dict({"stone_id":"","pos":[0,18,0],"items":[]})` → 빈 ID 수용.
  - `restore_snapshot` 후 `"orphan_chest_999" in sim.chests == True`.
  - `inv.add_item("dirt", True) == 0` (1개 추가됨), `inv.remove_item("dirt", True) == True`, `inv.remove_item("dirt", -5) == True`.
- **Expected:** 변조 세이브 역직렬화 시 좌표 `y`·알려진 `crop_id`·`growth`/`stage` 일관성·비어 있지 않은 엔티티 ID·존재하는 상자 구조물과의 참조 무결성을 강제하고, `InventoryState` 수량 API는 `bool`과 `<= 0`을 명시적으로 거부해야 합니다.
- **Actual:** 위 4개 경계값이 오류나 정규화 없이 인메모리 게임 상태에 유입됩니다.
- **Impact:** 로컬 변조 세이브 로딩 시 고아 데이터·비정상 좌표/ID 잔존 및 내부 호출자 `bool`/음수 인자 방어 약화(원격 공격 벡터 없음).
- **Suggested Fix:** (1) `CropState.from_dict`에서 `0 <= cy < WORLD_HEIGHT`, 유효 `crop_id`(`"wheat"` 등 카탈로그), `stage`를 `growth` 기준으로 정규화; (2) `VehicleEntity`/`GravestoneEntity` 빈 ID 거부 또는 재생성; (3) `restore_snapshot`에서 `sim.structures`에 존재하지 않는 `chests` 키 정리; (4) `inventory.py:add_item`/`remove_item` 시작부에 `if isinstance(qty, bool) or qty <= 0:` 가드 추가(`remove_item`은 `False` 반환).
- **Re-audit Method:** 위 4개 적대적/경계 입력을 검증하는 단위 테스트 추가 및 PASS 확인.
- **Owner:** Coder
- **Notes:** 기존 `test_contracts_and_security.py` 및 `test_turn4_audit_regressions.py`와 호환 유지.

---

## 6. Cross-Pass Conflicts

### 6.1 Turn 7 Cross-Pass 재감사 결과 (`Re-audit #1`)

| Original ID | Re-audit Status | Changed Files | Passing Evidence | Remaining Risks |
|---|---|---|---|---|
| `XPF-F005` (`Re-audit #1`, `Major`) | **`Verified`** | `src/voxel_frontier/app.py`, `.github/workflows/windows-release.yml`, `tests/test_turn7_audit_regressions.py` | `app.py:1344-1433` `_verify_camera_invariants_for_smoke()`가 실제 Panda3D/Ursina `--smoke-frames`에서 `lens.get_near() < 0`, `lens.get_far() >= 200`, 4방향 `E` 회전+원위치 복귀 `abs(rotation_z) < 1e-3`, `abs(right.y) < 1e-3`, `dot_w >= 0.999`, `dot_d >= 0.999`, 구름 `rel_fwd > 0`을 직접 단언하고 CI Runs `51815560108`/`51816289052` `Offscreen Smoke (Linux)`에서 통과 | 없음 |

### 6.2 Turn 8 신규 Cross-Pass Conflict

#### [XPF-F006] Pass 1 게임플레이 계약(`spec.md` 도끼 무기·제단 HP·낚시·습격) ↔ Pass 2 실실행 런타임 경로(`IMP-F017`, `DBG-F023`, `DBG-F024`, `DBG-F025`) 간 충돌

- **Pass:** Cross-Pass (`Pass 1 Implementation/Contract` ↔ `Pass 2 Live Simulation`)
- **Pattern:** `DBG-001` / `TEST-001` (Unit-Isolated Coverage vs Integrated Gameplay Path Gap)
- **Area:** 통합 `SimulationEngine.step()` 루프 (`src/voxel_frontier/game/{simulation,lifestyle,bosses}.py`)
- **Severity:** `Major`
- **Status:** `Hold`
- **Summary:** 586개 기존 테스트가 개별 함수 단위로 대부분 통과했으나, 실제 플레이어의 통합 `step()` 실행 경로(지형 위 도끼 좌클릭 `IMP-F017`, 틱 내 제단 철거 `DBG-F023`, 수변 경계 낚시 투척+동시 틱 갱신 `DBG-F024`, 강 지형 시드의 야간 습격 스폰 `DBG-F025`)에서 4건의 `Major` 동작 불일치가 동시에 드러났습니다.
- **Evidence:** `IMP-F017`, `DBG-F023`, `DBG-F024`, `DBG-F025`의 독립 재현 결과.
- **Expected:** 4개 핵심 플레이 루프가 단위 호출뿐 아니라 실제 통합 `SimulationEngine.step()` + 실생성 지형(`WorldGenerator`) 조합에서도 계약대로 일관되게 동작하고 회귀 테스트로 잠겨야 합니다.
- **Actual:** 단위 테스트에 가려진 통합 틱 순서·레이캐스트·지형 상호작용 결함이 존재합니다.
- **Impact:** 실제 플레이 중 도끼 전투 불능, 제단 HP 상한 이탈, 낚시 즉시 취소, 빈 야간 습격이 발생합니다.
- **Suggested Fix:** `IMP-F017`, `DBG-F023`, `DBG-F024`, `DBG-F025`를 모두 수정하고 통합 `SimulationEngine.step()` 기반 회귀 테스트(`tests/test_turn8_audit_regressions.py`)를 추가하세요.
- **Re-audit Method:** 위 4건의 통합 `step()` 시나리오 회귀 테스트 전량 PASS 확인.
- **Owner:** Coder
- **Notes:** 없음.

---

## 7. Required Fixes Before PASS

| 우선순위 | Finding ID | Pass | 심각도 | 필수 조치 |
|---|---|---|---|---|
| **P0 (필수 — Gate 차단)** | `IMP-F017` | Pass 1 | `Major` | `simulation.py:1261-1264` `weapon_axe` 좌클릭 시 전방 근접 몬스터가 존재하거나 비목재 지형 블록을 조준 중일 때 채굴 대신 `perform_attack` 우선 실행 |
| **P0 (필수 — Gate 차단, Turn 7 회귀)** | `DBG-F023` | Pass 2 | `Major` | `simulation.py:1317-1336` 구조물 철거 직후(HP 클램프 이전) `_invalidate_step_caches()` 호출 및 `update_survival()` 안전 클램프 보강 |
| **P0 (필수 — Gate 차단)** | `DBG-F024` | Pass 2 | `Major` | `lifestyle.py:351-377,456-463` `find_nearby_water()` 실수 중심 거리 통일 및 `update_fishing()` 이탈 임계치 정렬(`cast_max < cancel_max`)로 동시 틱 자가 취소 차단 |
| **P0 (필수 — Gate 차단)** | `DBG-F025` | Pass 2 | `Major` | `bosses.py:293-307` 야간 습격 스폰 시 수면 타일 재시도 루프(최대 12회+안전 지상 폴백) 도입 및 실제 스폰 수 기준 `RAID_START` 발행 |
| **P0 (필수 — Gate 차단)** | `XPF-F006` | Cross-Pass | `Major` | 위 4건의 통합 `step()` 회귀 테스트(`tests/test_turn8_audit_regressions.py`) 추가 및 전량 PASS |
| **P1 (권장 — 동시 반영)** | `IMP-F018`, `IMP-F019` | Pass 1 | `Minor` | 모닥불 최초 활성화 `+20 HP` 계약/구현 정합화(`simulation.py:1296` vs `773-780`); 4개 문서 `SYNTH_VERSION=3` 및 `designs.md:9` 피치 `35.264°` 동기화 |
| **P1 (권장 — 동시 반영)** | `DBG-F026`, `DBG-F027`, `DBG-F028` | Pass 2 | `Minor` | 유적 횃불(`hp=40`)·상자(`hp=180`) 초기화, 텔레포트 청크 로드·랜드마크 선행 순서 수정, 나룻배(`rowboat`) 수면+1 고체 충돌/배치 검사, `execute_craft` `inv_full` 슬롯 보존 롤백, 보스 AoE/2페이즈 수직(`Y`) 거리 검사 |
| **P1 (권장 — 동시 반영)** | `SEC-F007` | Pass 3 | `Minor` | `CropState.from_dict` `y`/`crop_id`/`stage` 검증, `VehicleEntity`/`GravestoneEntity` 빈 ID 차단, `restore_snapshot` 고아 `chests` 정리, `InventoryState` `bool`/음수 수량 거부 |

### 비차단 관찰 사항 (`Info`)
- `world/chunk.py:195-196` vs `296-297`: `update_loaded_chunks()`는 `round()`를, `is_chunk_loaded_at()`은 `floor()`를 사용해 `-0.5 < x < 0` 및 `max_new_chunks=1` 조합에서 `(0, 0)`만 먼저 로드되고 `is_chunk_loaded_at(-0.4, -0.4)`가 일시적으로 `False`가 됨(실게임 `max_new_chunks=2`, `load_radius=3`에서는 후속 틱에 `(-1, -1)`이 로드되나 `floor()` 통일 권장).
- `audio/synth.py`: Linux VM 콜드 29-WAV 생성 `4.962s`(6개 앰비언트 `3.225s`; Windows CI 러너 전체 `--self-check`는 `~3.3s`이며 디스크 캐시 후 `~0ms`).
- 비카메라 `look_at` 3곳(`world_renderer.py:243,1100`, `entity_renderer.py:1693`, `vfx.py:819`) 및 `voxel_frontier.spec:54` `optimize=0`.
- 문서 배너 메타데이터 지연: 6개 문서(`spec.md:3`, `designs.md:3`, `DESIGN_DECISIONS.md:3`, `audit_roadmap.md:3`, `README.md:3`, `SECURITY.md:3`) 상단 배너가 여전히 `Turn 6 PASS 반영`을 표기하며, `LESSONS_LEARNED.md:19`는 Turn 4 시점 `simulation.py` `1,403` LOC를 기록(현행 디스크 `1,443` LOC).

---

## 8. Accepted Risks

- **실기기 Windows 10 물리 GPU(GLSL 1.30 드라이버)·OpenAL 오디오 체감:** 원격 Linux VM 및 GitHub Actions `windows-latest` 러너 한계로 Linux `llvmpipe` `xvfb-run` (`ci_smoke.png`) + Windows `VoxelFrontier.exe --self-check` + 파형/프로파일링으로 검증됨. *(Owner: Human, Review Condition: Turn 8 수정 반영 후 Windows 10 실기기 1회 플레이 확인)*
- **Windows SmartScreen / 코드 서명 미적용:** `upx=False` 및 `.sha256` 무결성 파일 동봉으로 완화 유지. *(Owner: Human)*
- **3파일 순차 `os.replace()` OS 창 및 `O_NOFOLLOW` 미적용 (`SECURITY.md` §5):** 로컬 싱글플레이 데스크톱 환경에서 수용된 한계. *(Owner: Human/Architect)*

---

## 9. Needs Spec Clarification

- **모닥불 최초 활성화 회복 동작 (`IMP-F018`):** 신규 배치 시점부터 `activated=True`로 두어 즉시 온기·부활 지점으로 쓰면서 첫 `F` 상호작용 시에만 `+20 HP` 회복(`healed_once` 분리)을 줄지, 아니면 배치 시 `activated=False`로 두고 첫 `F`로 점화+`+20 HP` 회복을 수행할지 구현 시 `spec.md` §10과 일치하도록 확정하세요.

---

## 10. Re-audit Checklist

### 10.1 Turn 7 → Turn 8 완료 확인 (`7/7 Verified`)
1. [x] `DBG-F019` / `XPF-F005`: `app.py` `camera.look_at` 제거, `camera.rotation = (35.264°, cam_yaw, 0.0)`, 실엔진 CI 스모크 4방향 제로-롤·`WASD` 일치·`ci_smoke.png` 통과.
2. [x] `DBG-F020`: `clip_plane_near=-80.0`/`clip_plane_far=220.0`, 시각 `self.cam_yaw` 전달, 4방향 하늘/구름 전방 배치, 전투 수평면 에임 통과.
3. [x] `IMP-F015`: `SYNTH_VERSION=3`, 6종 멀티바 BGM 개편, `audio_player.py` 60Hz 중복 `setVolume()` 제거 통과.
4. [x] `DBG-F021`: HUD dirty-check(`0` 쓰기), 미니맵 `2.27–3.92 ms` + 나침반 `0.0027 ms`, 건조 작물 20개 `1.194 ms/frame` 통과.
5. [x] `DBG-F022`: `raycast_voxel` 로드 전용, 이동 청크 생성 버짓 `max_new_chunks=2`, 메셔 `-40.8%`·장식 `10.8%`·`double_sided=False` (`53,034`삼각형 `bad_winding=0`), `_hurt_flash`·셰이더·VFX 풀링 통과.
6. [x] `IMP-F016`: 미니맵 `cam_yaw` 4방향 화살표 통과.
7. [x] GitHub Actions Runs `51815560108` / `51816289052` (`586 passed, 0 warnings`, 오프스크린 스모크, Windows `.exe --self-check`) 전량 PASS.

### 10.2 Turn 9 재감사(`docs/audit/audit_report_9.md`) 통과 조건
1. [ ] `IMP-F017` (`Major`): `wood_axe`/`iron_axe` 좌클릭 시 전방 몬스터 근접 공격 정상 타격(바닥 `target_block` 존재 시에도 `HIT=True`) 및 비전투 벌목 유지 확인.
2. [ ] `DBG-F023` (`Major`, Turn 7 회귀): `step()` 내 3종 보스 제단 철거 직후 `player.hp <= effective_max_hp()` 즉시 클램프 확인.
3. [ ] `DBG-F024` (`Major`): 수변 경계(`6.0..7.2`)에서 `FISHING_CAST` 발행 시 동일 틱 말미 `sim.fishing.active == True` 유지 확인.
4. [ ] `DBG-F025` (`Major`): `seed=1..15` × 다일차(특히 `seed=13, day=1`) 야간 습격 스폰 시 수면 재시도로 빈 습격 `0`건 및 `RAID_START.count == actual_spawned` 확인.
5. [ ] `IMP-F018`, `IMP-F019`, `DBG-F026`, `DBG-F027`, `DBG-F028`, `SEC-F007`: 모든 `Minor` 항목 수정 및 회귀 테스트·문서 동기화 완료 확인.
6. [ ] `XPF-F006`: 통합 `SimulationEngine.step()` 회귀 스위트 + 전체 `pytest`, `compileall -q src tests packaging`, YAML, AST 보안/격리(`0`건), GitHub Actions(`test`, `smoke`, `build-windows`) 전량 PASS.

---

## 11. Final Decision

- **최종 판정:** **`HOLD`**
- **판정 근거:**
  - Turn 7 Windows 10 집중 감사의 모든 지적 사항 **7/7건(`DBG-F019`, `XPF-F005`, `DBG-F020`, `IMP-F015`, `DBG-F021`, `DBG-F022`, `IMP-F016`)이 `Verified`** 되었으며, 프레젠테이션 레이어와 AST 보안/엔진 격리(`0`건 위반)도 우수하게 검증되었습니다.
  - 그러나 전 기능 실실행 스트레스 테스트에서 (1) 도끼 좌클릭 근접 전투 차단(`IMP-F017`, `Major`), (2) Turn 7 캐시 도입에 따른 제단 철거 HP 상한 미클램프 회귀(`DBG-F023`, `Major`), (3) 수변 낚시 동시 틱 자가 취소(`DBG-F024`, `Major`), (4) 야간 습격 수면 유실 및 `0`마리 빈 습격(`DBG-F025`, `Major`) 등 독립 재현된 **4건의 `Major` 실동작 결함**과 통합 검증 충돌(`XPF-F006`, `Major`)이 확인되어 `AI_AUDIT_DOC_STANDARD.md` §9 기준에 따라 **`HOLD`**로 판정합니다.
  - Turn 9에서 위 4건의 `Major`(및 6건의 `Minor`)를 해소하고 회귀 테스트·CI를 통과하면 **`v0.6.1` 패치 릴리스**용 **`PASS`**를 확정할 수 있습니다.

---

## 12. Coder Handoff

```text
First run `git pull --ff-only origin main` to fetch the Turn 8 full live-execution D3D audit report at `docs/audit/audit_report_8.md`, then read it carefully.
All 7/7 Turn 7 Windows 10 findings (`DBG-F019`, `XPF-F005`, `DBG-F020`, `IMP-F015`, `DBG-F021`, `DBG-F022`, `IMP-F016`) are Verified PASS! However, full live-execution stress testing uncovered 4 independently reproduced Major gameplay bugs (including 1 Turn 7 cache regression) and 6 Minor issues that must be resolved before PASS:

1. Required Major Fixes (Gate Blockers — `IMP-F017`, `DBG-F023`, `DBG-F024`, `DBG-F025`, `XPF-F006`):
   - `IMP-F017` (`simulation.py:1261-1264`): Left-clicking with `wood_axe`/`iron_axe` (`weapon_axe`) always enters `_mine_block()` whenever `inp.target_block` (typically the ground block behind/under a monster) is within 6-block reach, blocking melee attacks completely (`0` damage). Prioritize `perform_attack()` for `weapon_axe` whenever a hostile monster is in melee reach/arc (or when `target_block` is not an axe-preferred wood block/structure), while keeping normal tree chopping intact.
   - `DBG-F023` (`simulation.py:423-429, 882, 898-899, 1317-1336` — Turn 7 `a63fcf1` regression): Breaking `forest_pedestal`/`mountain_pedestal`/`crystal_pedestal` inside `step()` clamps `player.hp` against stale `_tick_trophy_summary` BEFORE `_invalidate_step_caches()` runs at L899, leaving `player.hp > effective_max_hp()` indefinitely. Call `self._invalidate_step_caches()` immediately after popping a structure in `_mine_block()` (before L1336) and add a safety clamp in `update_survival()`.
   - `DBG-F024` (`lifestyle.py:351-377, 456-463`): `find_nearby_water(6.5)` checks integer `(dx, dz)` from `floor(p.pos)` and returns block centers up to `~7.21` away, causing `update_fishing()` (`target_dist <= 6.8`) in the SAME `step()` tick to silently cancel fishing right after `FISHING_CAST`. Measure exact float distance from `p.pos` to block center in `find_nearby_water()` and ensure `cast_max_dist < cancel_max_dist` (e.g., `<= 6.5` cast vs `<= 7.5` cancel).
   - `DBG-F025` (`bosses.py:293-307`): Night raid spawning samples a single `(sx, sz)` per raider with zero retry when `spawn_monster()` returns `None` on river/water tiles, dropping ~22% of raiders (`92/420`) and producing `0/2`-raider empty raids (`seed=13, day=1`) with free `flawless_raid_clear` + `night_watch`. Retry multiple angles/radii per raider (with dry-land fallback) and emit `RAID_START(count=actual_spawned)`.

2. Minor Fixes & Doc Sync (`IMP-F018`, `IMP-F019`, `DBG-F026`, `DBG-F027`, `DBG-F028`, `SEC-F007`):
   - `IMP-F018` (`simulation.py:1296` vs `773-780`): Newly placed `campfire` spawns with `activated=True`, making the documented `spec.md §10` first-activation `+20 HP` heal (`toast.campfire_healed`) unreachable dead code. Align placement and first-interact heal cleanly without breaking existing campfire tests.
   - `IMP-F019`: Update stale `SYNTH_VERSION=2`/`v2` in `spec.md:34`, `designs.md:52,227`, `BUILD_GUIDE.md:35`, `README.md:16` -> `SYNTH_VERSION=3`/`v3`, and `designs.md:9` camera pitch `38°` -> `35.264°` (also refresh stale `Turn 6 PASS 반영` doc banners).
   - `DBG-F026`: Pass explicit `hp=40` / `hp=180` in `landmarks.py:100,193` so landmark torches/chests satisfy `hp == max_hp`; in `transport.py:706-744`, run `update_loaded_chunks()` + `_populate_chunk_landmarks()` BEFORE `collides_aabb()` so unloaded destination chunks are not skipped for landmark population.
   - `DBG-F027` (`transport.py:376-381,476-477`): Check non-solid clearance above water (`water_y+1..+2`) in `can_place_vehicle_at`/`try_place_vehicle` and `_step_rowboat()` (and head-clearance in `_step_minecart()`) so rowboats cannot be placed inside or sail through solid stone walls.
   - `DBG-F028`: Make `crafting.py:execute_craft()` rollback preserve exact slot layout on `toast.inv_full` (even at `count=1`), and add vertical `abs(p.pos.y - mob.pos.y) <= 3.5` checks to boss AoE & Phase-2 shockwaves in `bosses.py:745,788,795,837`.
   - `SEC-F007`: Tighten `CropState.from_dict` (`0 <= y < WORLD_HEIGHT`, valid `crop_id`, consistent `stage`), reject empty `vehicle_id`/`stone_id` in `VehicleEntity`/`GravestoneEntity`, prune orphan `chests` keys in `persistence.py:restore_snapshot`, and reject `bool` / `<= 0` quantities in `inventory.py:add_item`/`remove_item`.
   - Optional `Info` polish: align `world/chunk.py:195-196` `update_loaded_chunks()` center chunk calculation from `round()` to `math.floor()` to match `is_chunk_loaded_at()`.

Add comprehensive regression tests (e.g., `tests/test_turn8_audit_regressions.py`), update affected docs (`IMPLEMENTATION_SUMMARY.md`, `CHANGELOG.md`, `audit_roadmap.md`, etc.), run `PYTHONPATH=src pytest -v`, `python3 -m compileall -q src tests packaging`, YAML & AST checks, commit and push, confirm GitHub Actions (`test`, `smoke`, `build-windows`) all pass, and record the verified run ID.
```
