# 복셀 프론티어 (Voxel Frontier) — UI/UX 및 구조 설계서 (`designs.md`)

> 문서 버전: `0.4.0` (`[Unreleased]` 유기적 연결성·완성도 업그레이드 반영) | 기준 문서: `spec.md` | 언어: 한국어 (`ko`)

---

## 1. 핵심 경험 (Core Experience)
- **시각 정체성**: 밝은 초원·투명한 청록빛 강·거친 회색 암석과 새하얀 설산·빛나는 시안 수정지대가 어우러지는 **선명한 판타지 복셀(Vibrant Fantasy Voxel)** 세계. 바이옴·야간 습격·보스 P1/P2 상태에 따라 대기·안개·하늘 틴트가 동적으로 전환됩니다.
- **공간감**: 2.5D 직교(Orthographic) 쿼터뷰(`fov=22`, 피치 `38°`, 요 `45°/135°/225°/315°`)와 4단계 코너 AO 음영, 태양 각도 회전, 구조물별 독립 플리커 위상을 가진 모닥불/횃불/제단 광원이 입체감을 전달합니다.
- **손맛**: 7종 무기/도구 고유 실루엣과 스윙 궤적, 적 피격 플래시, 짧은 히트 스톱(`30~55ms`), 거리 기반 감쇠·원거리 억제 카메라 쉐이크(`80~250ms`), 데미지·획득·섭취·마일스톤 플로팅 텍스트, 스킬/보스 AoE 파동 링, 포탑 트레이서가 경쾌한 핵&슬래시 피드백을 제공합니다.

## 2. 전체 화면 흐름 및 구조 다이어그램

```mermaid
flowchart LR
    TITLE["타이틀 화면 (TITLE)"] --> WORLD_SELECT["월드 선택/생성 (WORLD_SELECT)"]
    WORLD_SELECT --> PLAYING["게임 플레이 (PLAYING)"]
    PLAYING <--> INVENTORY["인벤토리/제작/강화 (INVENTORY, I/시설 F)"]
    PLAYING <--> STORAGE["보관함 (STORAGE, F)"]
    PLAYING <--> WAYPOINT["웨이포인트 (WAYPOINT, F)"]
    PLAYING <--> MILESTONES["개척 마일스톤 오버레이 (J)"]
    PLAYING <--> PAUSED["일시정지/설정/조작키 (PAUSED, Esc)"]
    PLAYING --> VICTORY["3대 보스 승리 모달 (계속 탐험)"]
    VICTORY --> PLAYING
    PLAYING --> DEAD["사망/부활 (DEAD)"]
    DEAD --> PLAYING
    PAUSED --> TITLE
```

### 2.1 시스템 계층 구조 (UI/Core 분리)

```mermaid
flowchart TD
    subgraph UI_Render["렌더링 / UI 계층 (ursina, panda3d)"]
        APP["app.py"]
        WR["world_renderer.py"]
        ER["entity_renderer.py"]
        HUD["hud.py / ui_theme.py"]
        AP["audio_player.py"]
        AT["atlas.py (v2, 256×256)"]
    end
    subgraph Core["헤드리스 코어 계층 (순수 Python)"]
        SIM["simulation.py (코디네이터, 888 LOC)"]
        SUB["persistence / landmarks / lifestyle / defense / transport / bosses / milestones"]
        WORLD["generator / chunk / mesher / physics"]
        GAME["combat / inventory / crafting / day_night / save_store / entities"]
        CORE["config / math_utils / types / events (34 EventKind)"]
        DATA["catalog.py / i18n/ko.json (401 keys)"]
        SYNTH["audio/synth.py (v2, 29 WAV)"]
    end
    APP --> SIM
    APP --> CORE
    SIM --> SUB
    SIM --> WORLD
    SIM --> GAME
    SIM --> CORE
    SUB --> WORLD
    SUB --> GAME
    SUB --> DATA
    WORLD --> DATA
    GAME --> DATA
    APP --> WR
    APP --> ER
    APP --> HUD
    APP --> AP
    WR --> AT
    AP --> SYNTH
```

## 3. 색상·시맨틱 토큰 및 Z-레이어 (`render/ui_theme.py`, `render/hud.py`)

### 3.1 기본 및 M4 시맨틱 토큰 (`render/ui_theme.py`)
| 토큰 | 값 (`ui_theme.py` / RGBA·HEX) | 용도 |
|---|---|---|
| `BG_PANEL` | `hex_color("#161B26", 0.86)` (`#161B26DB`) | HUD 패널/모달 배경 (딥 네이비 반투명) |
| `BG_PANEL_DARK` | `hex_color("#0E131D", 0.92)` (`#0E131DEB`) | 중첩 폼/리스트 어두운 배경 |
| `BORDER_PANEL` | `#5C6F91FF` | 패널 테두리 |
| `BORDER_GOLD` | `#E6B84CFF` | 선택된 핫바 슬롯 / 레벨업 / 강조 테두리 |
| `TEXT_PRIMARY` | `#F4F6FAFF` | 기본 본문 텍스트 |
| `TEXT_MUTED` | `#A7B4CCFF` | 보조 설명/단축키 |
| `TEXT_DISABLED` | `#64748BFF` | 비활성 제작/강화 사유 텍스트 |
| `TEXT_ON_GOLD` | `#0F172AFF` | 금색 강조 버튼 위 텍스트 |
| `HP_BAR` / `STAMINA_BAR` / `HUNGER_BAR` / `XP_BAR` | `#E04F5FFF` / `#39C07FFF` / `#E69F35FF` / `#4DA6FFFF` | 생존·성장 게이지 |
| `BAR_TRACK` | `#0F172AFF` | 게이지 배경 트랙 |
| `SLOT_BG` | `hex_color("#182132", 0.94)` (`#182132F0`) | 인벤토리/핫바/보관함 슬롯 배경 |
| `BOSS_BAR_P1` / `BOSS_BAR_P2` | `#A855F7FF` (보라) / `#F43F5EFF` (로즈) | 보스 1페이즈 / 2페이즈 체력 바 |
| `SKILL_READY_BG` / `SKILL_CD_BG` | `hex_color("#134E4A", 0.96)` (`#134E4AF5`, 청록) / `hex_color("#1E293B", 0.90)` (`#1E293BE6`) | 스킬 사용 가능 / 쿨타임 배경 |
| `BTN_DEFAULT` / `BTN_DISABLED` | `hex_color("#2A354B", 0.96)` (`#2A354BF5`) / `hex_color("#1E2430", 0.70)` (`#1E2430B2`) | 기본 / 비활성 버튼 배경 |
| `ACCENT_CRAFT` / `ACCENT_DANGER` | `#34A89BFF` / `#C93B4AFF` | 제작/확인 / 삭제·사망·습격 경고 |
| `ACCENT_WARNING` / `ACCENT_INFO` / `ACCENT_SUCCESS` | `#F59E0BFF` / `#38BDF8FF` / `#22C55EFF` | 경고 / 정보·프롬프트 / 완료 배지 |
| `BG_TOOLTIP` | `hex_color("#0B1220", 0.95)` (`#0B1220F2`) | 아이템/레시피 상세 툴팁 배경 |
| `BG_BANNER_RAID` | `hex_color("#7F1D1D", 0.88)` (`#7F1D1DE0`) | 야간 습격 배너 배경 |
| `BG_DEAD_OVERLAY` | `color.rgba32(70, 12, 18, 175)` (`#460C12AF`) | 사망 화면 암적색 오버레이 |
| `HURT_FLASH_RGB` | `(220, 38, 38)` (`#DC2626`) | 피격 시 화면 플래시 RGB |
| `HOTBAR_HOVER_RGBA` | `color.rgba32(255, 255, 255, 25)` | 핫바 슬롯 호버 하이라이트 |
| `MINIMAP_CHEST_RGBA` | `(226, 174, 108, 255)` | 미니맵 보관함 마커 |
| `MINIMAP_RUIN_LOOT_RGBA` | `(251, 191, 36, 255)` | 미니맵 유적 전리품 상자 마커 |
| 환경 하늘/안개 (`day_night.py`, `world_renderer.py`) | 낮 `(0.49, 0.78, 0.95)` (`#7DC7F2`) / 노을 `(0.90, 0.56, 0.37)` (`#E68F5E`) / 밤 `(0.08, 0.11, 0.21)` (`#141C36`), 초기 안개 `rgb32(126, 200, 242)` (`#7EC8F2`) | 낮/노을/밤 앰비언트·안개 (`ui_theme.py` 외부 정의) |

### 3.2 HUD Z-레이어 규칙 (`render/hud.py`, 작은 Z 값이 앞쪽에 렌더링됨)
| 상수 | Z 값 | 용도 |
|---|---:|---|
| `_Z_SCREEN` | `0.0` | 타이틀 / 월드 선택 루트 |
| `_Z_PLAY` | `0.0` | 인게임 상시 HUD 루트 |
| `_Z_MODAL` | `-0.10` | 인벤토리/보관함/웨이포인트/일시정지/마일스톤/승리 모달 |
| `_Z_TOAST` | `-0.20` | 상단 중앙 FIFO 토스트 큐 (모달 앞쪽 표시) |
| `_Z_HURT_FLASH` | `-0.25` | 최상단 피격 붉은 플래시 오버레이 |

- **타이포그래피**: `NotoSansCJK-Regular.ttc` (Linux opentype → truetype) → `NanumGothic.ttf` (Linux) → `NotoSerifCJK-Bold.ttc` (Linux) → `C:/Windows/Fonts/malgun.ttf` (Windows) → `C:/Windows/Fonts/NanumGothic.ttf` (Windows) → `AppleSDGothicNeo.ttc` (macOS) 순 자동 탐색. 모두 실패 시 기본 폰트 폴백 + 경고 로그.
- **최소 텍스트 가독성**: `scale >= 0.42` (소형 메타·슬롯 배지), `scale >= 0.58` (일반 보조 라벨), 기본 HUD `scale >= 0.70`, 한국어 `n=3,4,5` 공백 제거 기준 약어 충돌 `0`건.

## 4. 화면별 레이아웃 및 버튼 정책 (CTAs)

### 4.1 타이틀 화면 (`TITLE`)
- 중앙 카드: 게임 타이틀(`복셀 프론티어`), 부제, 버튼 2개(`시작하기`, `종료`).

### 4.2 월드 선택/생성 (`WORLD_SELECT`)
- 좌측: 저장된 월드 슬롯 목록(`>5`개 시 `이전`/`다음` 페이지네이션 + `page / total`), 행별 메타(`updated_at`, 플레이 시간, `Lv.{lv}`, `보스 {bosses}/3`), `불러오기` 및 2단계 확인 `삭제`(`_confirm_delete_slot`, 이탈 시 초기화).
- 우측: 월드 이름(`world.default_name='새 모험 월드'`), 시드 입력(`deterministic_seed()`), `새 월드 생성` (`Enter` 키로 제출 버튼 클로저 실행), `뒤로` (`Esc` 키로 `TITLE` 복귀).

### 4.3 인게임 HUD (`PLAYING`, 1280×720 기준)
- **좌상단**: `label.{hp,stamina,hunger}` 게이지, `Lv / XP`, 현재 공격력(버프 반영 수치 포함) 및 분리형 버프 배지(`공격`, `이속`), 개척 진행 요약 트래커(`보스 X/3  목표 Y/8  [J]`) 및 제단 가호 요약.
- **우상단**: 일차/시간 배지, 바이옴 이름, 좌표 `(x, y, z)`, 미니맵(`M` 확장 토글 — `Texture.apply()` 캐시, `BIOMES.ground_color`/`SEA_LEVEL` 기반, 델타 검증 `_CANON_INT_RE`, 유적/보관함/시설/탈것/부활지/`N` 방위/수정 바이옴 거리 힌트 표시).
- **상단 중앙**:
  - 생존 중인 보스(`active_boss(60.0)`) HP 바 (`P1`/`P2` 색상 전환).
  - 야간 습격 배너 (남은 적 수 + `무피격`/`피격됨` 상태).
  - FIFO 토스트 큐 (최대 `4`개 동시 표시, 알파 페이드 아웃).
- **하단 중앙**:
  - 클릭 가능한 액티브 스킬 3슬롯 (`R` 회오리베기 / `V` 대지강타 / `C` 활력파동) — 기력 비용 및 쿨타임 표시 (`on_use_skill` 연동).
  - 핫바 `1~9` 슬롯 (전체 이름 안내, 충돌 없는 한국어 약어), 채굴 진행도 게이지, `[F] {대상}` 상호작용 프롬프트(`nearest_interactable`), 낚시/탑승/건축 배지.

### 4.4 인벤토리 및 제작 패널 (`INVENTORY`, `I` 또는 시설 `F`)
- 시설 앞에서 `F` 입력 시 `app.py`가 `step()` 직전 `nearest_interactable().station_tab`을 예비 폴백으로 확보하되, `step()` 이후 `_station_tab_from_events(events)` 결과를 우선 적용해 `hud.open_inventory(initial_category=..., sim=sim)`으로 해당 탭을 즉시 오픈(`workbench→gear`, `furnace→smelt`, `cooking_pot→cook`, `alchemy_bench→alchemy`).
- 좌측: 백팩 `27`칸 + 핫바 `9`칸(무기/도구/갑옷 직접 장착 가능) + 장비 `3`칸(클릭 해제 `unequip`, 빈 슬롯 무반응) + `강화` 영역(비용/필요 수량/스탯 델타/스테이션 충족 조건 미리보기) + 선택 아이템/레시피 상세 툴팁(전 `79`종 `desc.*`).
- 우측: **8개 제작 카테고리 탭**(`전체`/`기초`/`시설`/`건축`/`제련`/`요리`/`연금`/`장비`), 레시피별 `보유/필요` 비율 표기(`craft_availability`) 및 비활성 사유(`{station} 필요`, `재료 부족`).

### 4.5 보관함 패널 (`STORAGE`, 상자에 `F`)
- 좌측 보관함 `18`칸(6×3), 우측 백팩 `27`칸 + 핫바 `9`칸 상호 이동 + **`백팩 모두 넣기`** 버튼(`on_deposit_all` → `deposit_all_to_chest`). 만석/빈 백팩/범위 밖 상태는 오류 SFX + 토스트로 안내.

### 4.6 일시정지 (`PAUSED`, `Esc`) & 개척 마일스톤 (`J`) & 승리 모달
- `PAUSED`: `계속하기`, `지금 저장`, `음소거`, `효과음`/`배경음` 볼륨 조절(`on_sfx_volume`, `on_bgm_volume`), `전체화면` 토글(`on_toggle_fullscreen`), `FPS 표시` 토글(기본 `OFF`, `on_toggle_fps`), `조작키 안내` 오버레이(`_keybinds_open` 상태에서 `Esc`는 `show_paused()`로 복귀), `타이틀로`(저장 시도 → 실패 시 로그 기록 및 안전한 안내 토스트 → `clear_transient_state()`).
- `MILESTONES` (`J`): 3대 보스/제단 안치 상태 + 8개 개척 마일스톤 완료/진행 힌트/보상(`Esc`로 닫고 `PLAYING` 유지).
- `VICTORY`: 3대 보스 전원 처치 시 **1회만** 오픈(`_victory_shown`, 이미 클리어된 월드 로드 시 건너뜀), 일차/레벨/보스/마일스톤 요약 + `계속 탐험하기`.

### 4.7 웨이포인트 (`WAYPOINT`, 석상 `F`) & 사망 화면 (`DEAD`, `hp <= 0`)
- `WAYPOINT`: `>6`개 시 페이지네이션 지원, 각 석상의 바이옴 이름과 현재 위치로부터 거리(`XXm`) 표시.
- `DEAD`: 묘비 생성 시 좌표 안내, 드랍 자원 없음 시 `label.dead_no_gravestone` 전용 안내 분기, `부활하기`(카메라 스냅 + `initial_burst=True` + 앰비언트 재동기화).

## 5. 타격 피드백 · 모션 · 3D FX 규칙
- **히트 스톱**: 일반 `0.03s`, 2타 `0.035s`, 3타/스킬 `0.055s`. `HIT` 이벤트가 `dist > 12.0`인 원거리(포탑 등)일 때는 히트 스톱 및 카메라 흔들림을 억제합니다.
- **카메라 쉐이크**: `0.08s ~ 0.25s`, 진폭 `[0.12, 0.32]`. `BOSS_AOE`는 `dist > 18.0`일 때 억제, `TURRET_SHOT`/`TRAP_TRIGGER`/`STRUCTURE_DAMAGED`는 진동 없음.
- **건축 고스트 프리뷰 & 범위 링**: `sim.can_place_active_at()` 기반으로 녹색(배치 가능)/적색(차단) 표시 + 설치 시 효과 범위 링(`arrow_turret=9.0`, `spike_trap=0.95`, `slow_trap=1.25`, `campfire=4.5`).
- **FIFO 토스트 큐**: 최대 `4`개 동시 표시, 알파 페이드 아웃, `clear_transient_state()` 시 즉시 비움.
- **오류/실패 피드백**: 실패한 저장·제작·강화·보관·이동·회수는 `error` SFX + 안전한 한국어 토스트를 표시(저장 실패 시 내부 예외 원문 미노출).

## 6. 데이터 연결 (`EventKind` 34종 → Render/UI/Audio 매핑)

> 모든 이벤트는 `core/events.py:EventKind(str, Enum)`이며 `app.py:_dispatch_events()`에서 34/34 전수 처리됩니다. `craft_recipe`/`upgrade_gear`/`reclaim_vehicle`의 이벤트는 `consume_pending_events()`로 플러시해 중복 효과음을 제거합니다.

| # | `EventKind` | payload | 렌더/UI/오디오 반응 (`app.py` / `entity_renderer.py`) |
|---|---|---|---|
| 1 | `attack_swing` | `weapon_kind, combo_step, is_heavy` | 무기 스윙 애니메이션, `swing` SFX |
| 2 | `block_broken` | `x, y, z, block_id` (구조물 적 파괴·수동 철거 시 `structure` 포함; 지형·미성숙 작물 파괴 시 생략) | 즉시 청크 리빌드, 블록 색 파편 파티클, 거리 감쇠 `mine` SFX (`max_dist=28.0`) |
| 3 | `block_placed` | `x, y, z` + `block_id`/`structure`/`crop`/`vehicle` | 청크/구조물 갱신, 먼지 파티클, `place` SFX |
| 4 | `boss_aoe` | `enemy_id, pos, radius` | 파동 링 FX, 거리 감쇠 `raid_horn` (`0.85`, `max_dist=34.0`), `dist <= 18.0` 쉐이크 `(0.18, 0.30)` |
| 5 | `boss_defeated` | `enemy_id, pos` | 3대 보스 전원 처치 최초 1회(동시 사망 시 `DEAD` 우선): `victory` SFX + `PAUSED` + 승리 모달 / 그 외: `levelup` SFX |
| 6 | `boss_spawn` | `enemy_id, pos, native_biome` | 보스 HP 바, 소환 파동, `boss_roar` SFX, 쉐이크 `(0.22, 0.32)` |
| 7 | `crop_harvest` | `x, y, z, qty` | 황금 수확 파티클, `harvest` SFX |
| 8 | `dash` | `pos, dir` | 대시 잔상 파티클, `dash` SFX |
| 9 | `door_toggle` | `x, y, z, is_open` | 문 개폐 회전 갱신, `ui_click` SFX |
| 10 | `fishing_bite` | `pos` | 물보라/입질 배지, `fishing_bite` SFX |
| 11 | `fishing_cast` | `pos` | 낚싯줄·찌 표시, `ui_click` SFX |
| 12 | `fishing_catch` | `pos, item_id` | 수확 물보라, `pickup` SFX |
| 13 | `hit` | `pos, damage, is_crit, hit_stop, is_enemy` | 히트 플래시·숫자 팝업, 거리 감쇠 `hit` (`max_dist=28.0`), `dist <= 12.0`일 때만 히트 스톱/쉐이크 |
| 14 | `level_up` | `level` | 금빛 파티클·플로팅 텍스트, `levelup` SFX |
| 15 | `pickup` | `item_id, qty` | 획득 플로팅 텍스트, `pickup` SFX |
| 16 | `player_dead` | `gravestone_pos` | `dead` SFX, 쉐이크 `(0.25, 0.30)`, `DEAD` 모달 |
| 17 | `player_hurt` | `damage, pos` | `flash_hurt()` 붉은 플래시, `hurt` SFX, 쉐이크 `(0.12, 0.24)` |
| 18 | `raid_start` | `day, count` | 적색 습격 경보 토스트/배너, `raid_horn` SFX |
| 19 | `skill_cast` | `skill_id, pos, radius` | 스킬 반경 링/파동 파티클, `skill` SFX |
| 20 | `teleport` | `origin, target` | 수정 순간이동 파티클, `waypoint` SFX (`resume_playing(play_sfx=False)`) |
| 21 | `toast` | `text` | 상단 중앙 FIFO 토스트 큐 추가 |
| 22 | `trap_trigger` | `x, y, z, kind` | 함정 스파크, 거리 감쇠 `hit` (`0.70`, `max_dist=24.0`), 쉐이크 없음 |
| 23 | `turret_shot` | `origin, target` | 머즐 플래시·트레이서 화살, 거리 감쇠 `turret_shot` (`0.65`, `max_dist=26.0`), 쉐이크 없음 |
| 24 | `vehicle_toggle` | `kind, mounted` | 착석 포즈·탑승 배지 갱신, `ui_click` SFX |
| 25 | `consume` | `item_id, qty, kind` | 섭취 플로팅 텍스트, `eat` SFX |
| 26 | `gravestone_recovered` | `count, pos` | 회수 이펙트, `pickup` SFX |
| 27 | `starvation_warning` | `hp` | `error` SFX (`0.6`), 허기 경고 토스트 |
| 28 | `dusk_warning` | `day` | `raid_horn` SFX (`0.35`), 해질녘 경고 토스트 |
| 29 | `craft_done` | `recipe_id, item_id, qty` | `craft` SFX (`consume_pending_events` 플러시) |
| 30 | `upgrade_done` | `slot_key, level` | `upgrade` SFX (`consume_pending_events` 플러시) |
| 31 | `milestone_completed` | `milestone_id, title, xp, item_id, qty` | 축하 플로팅 텍스트, `milestone` SFX |
| 32 | `trophy_placed` | `pedestal_id, boss_id, placed_count` | 제단 안치 이펙트, 3개 완성 시 `milestone` / 그 외 `upgrade` SFX |
| 33 | `structure_damaged` | `structure_id, structure_type, pos, hp, max_hp` | 피격 스파크, 거리 감쇠 `hit` (`0.65`, `max_dist=26.0`), 쉐이크/토스트 스팸 없음 |
| 34 | `vehicle_reclaimed` | `vehicle_type, pos` | `pickup` SFX, `"{탈것명} 회수 완료"` 토스트 |

## 7. 환경·비주얼·오디오 연계 요소 (M3)
- **다중 앰비언트 오디오 (`SYNTH_VERSION=2`, `29` WAV)**: `active_ambient_track()` 우선순위(`ambient_boss` > `ambient_night` > `ambient_forest`/`ambient_mountain`/`ambient_crystal`/`ambient_meadow`)에 따라 `PLAYING` 중 자동 전환(`return_to_title()` 시 `stop_ambient()`).
- **구조물·환경 동기화 (`world_renderer.py`)**: `Filename.fromOsSpecific` 한글 경로 안전화, `rotation`/`activated`를 포함한 구조물 `sig`(미활성 모닥불은 어둡게 표현), 증표 제단 3종 발광 렌더링, 구조물별 독립 플리커 위상, 작물 수분 틴트, 묘비 수직 빛 기둥.
- **영웅/엔티티 실루엣 (`entity_renderer.py`)**: 7종 무기/도구 구분 실루엣, 갑옷 틴트/어깨패드, 탈것 착석 포즈, 낚싯줄 렌더링, 감속(`slow_timer`) 푸른 틴트, 보스 P2 시각 강화, 풀 제한(`MAX_PARTICLES=120`, `MAX_FLOAT_TEXTS=24`).
- **미니맵·UI 마감 (`hud.py`)**: 8개 제작 탭(`전체`/`기초`/`시설`/`건축`/`제련`/`요리`/`연금`/`장비`), `WORLD_SELECT`/`WAYPOINT` 페이지네이션, `보유/필요` 비율과 강화 비용/스탯 미리보기, 상세 툴팁, 야간 습격 배너, 일시정지 설정(SFX/BGM/전체화면/FPS 기본 OFF/키 안내), FIFO 토스트 큐.
